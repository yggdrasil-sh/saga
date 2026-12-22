"""Tageszeile "Kurz gesagt" auf "Heute" (Saga 2.6, Bugs-DB 2271 K-D; Plan kd-plan §2, Doku docs/APP-API-KI.md §13).

Ohne Modell, ohne Netz: die Zeile nennt hoechstens drei Dinge des Tages beim Namen (naechster Termin, wichtigste
ueberfaellige bzw. heute faellige Aufgabe samt Aufgabenquellen, ab 18:00 der erste Termin von morgen, wenn heute nichts mehr
kommt) und darunter "Wartet auf dich" (Auftraege in wartet_ok/wartet_dich). Berechnet wird beim Abruf (kein Morgenlauf),
nur fuer Konten mit Faehigkeit "ai" - ohne Einwilligung, weil nichts an ein Sprachmodell geht.

    facts(c, uid, now, tz, events=None) -> [Fact]   Vorfilter ohne Modell (spaeter unveraendert von "Ideen" genutzt)
    render(facts, lang, persona, now, tz) -> (line|None, satzglieder, when)  Zeile aus Bausteinen (Zug "day")
    build(...) -> dict                               Antwort aus fertigen Fakten (rein, ohne Datenbank - Testvektoren)
    compute(uid, tz=None, lang=None) -> dict         Antwort von GET /api/ai/today (§13)
    widget(uid, tz=None, lang=None) -> dict          Teil "line" von GET /api/app/today?line=1
    changed(uid)                                     Live ai.today.changed {v} (entprellt, nach dem Commit)

Termine nur aus dem Speicher (calendars.cached): fehlt ein Kalender, kommt die Antwort sofort ohne Termine mit
pending ["calendar"], der Kalender laedt im Hintergrund nach, danach ai.today.changed. Zustand der Person: user_kv
"ai_today" = {off?, x: [<= 3 Zeitpunkte von X], asked?}; Ruhe ueber ai_saga.set_quiet/quiet_until(uid, "today") bis
05:00 Ortszeit (ai_saga.next_local). Tests: tests/kollegin_ideen.py, Vektoren tests/today_vectors.json
(tools/today_vectors.py gen|check), Messung tools/perf/kollegin_heute.py."""
import asyncio
import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from db import connect as _db
from saga import bus, caps, testclock
from saga.core import TZ, _api_guard, _bad, _body, t

router = APIRouter()

KV = "ai_today"
QUIET_WHERE = "today"
QUIET_HOUR = 5                       # Ruhe "bis morgen" endet um 05:00 Ortszeit
ASK_AFTER = 3                        # nach 3x X ...
ASK_DAYS = 14                        # ... in 14 Tagen einmal fragen
PARTS_MAX = 3
LINE_MAX = 160                       # Grapheme (P1)
TITLE_MAX = 40                       # Grapheme, sonst mit "…"
SENTENCE_MAX = 2                     # Dinge im Satz (sentence)
EVENING_HOUR = 18                    # ab hier: erster Termin von morgen, wenn heute nichts mehr kommt
KINDS = ("event", "over", "due", "tomorrow")           # Reihenfolge = Prioritaet
TARGETS = ("task", "row", "tasks", "events", "jobs")
WAITING_STATES = ("wartet_ok", "wartet_dich")
WIDGET_KEYS = ("enabled", "on", "line", "waiting", "counts", "quiet", "v")
DEBOUNCE = 0.3                       # s: ai.today.changed je Person zusammenfassen
RETRY_PAUSES = (2.0, 10.0, 60.0)     # s: Pausen, wenn die Pruefung nach Zugriffsende an der Datenbank scheitert (4252)


@dataclass
class Fact:
    kind: str                        # event | over | due | tomorrow
    key: str                         # eindeutig (t:<id>, r:<id>, e:<n>)
    prio: int                        # 1 Termin, 2 ueberfaellig, 3 heute, 4 morgen
    fields: dict = field(default_factory=dict)        # title, time?, allday?
    target: dict = field(default_factory=dict)


# --- Zustand der Person -------------------------------------------------------------------------------------------
def _state(c, uid):
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (uid, KV)).fetchone()
    try:
        d = json.loads(r[0]) if r and r[0] else {}
    except (TypeError, ValueError):
        d = {}
    return d if isinstance(d, dict) else {}


def _save(c, uid, d):
    d = {k: v for k, v in d.items() if k in ("off", "x", "asked") and v not in (None, False, [], "")}
    if d:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, KV, json.dumps(d, sort_keys=True)))
    else:
        c.execute("DELETE FROM user_kv WHERE uid=? AND k=?", (uid, KV))


def _recent_x(d, now):
    try:
        return [float(x) for x in d.get("x") or () if float(x) > now - ASK_DAYS * 86400][-ASK_AFTER:]
    except (TypeError, ValueError):
        return []


# --- Zeit ---------------------------------------------------------------------------------------------------------
def _zone(c, uid, tz):
    from saga import tasksrc
    if isinstance(tz, ZoneInfo):
        return tz
    if isinstance(tz, str) and tz in tasksrc._zones():
        return ZoneInfo(tz)
    return tasksrc._acct_tz(c, uid, tasksrc.digest_cfg(c, uid))


def _zname(z):
    return getattr(z, "key", None) or str(z)


def _hm(dt):
    return dt.strftime("%H:%M")


def fmt_time(hm, lang):
    """"HH:MM" -> Uhrzeit wie im Kalender (static/calendar.js: Intl.DateTimeFormat(SAGA_LOCALE, {hour: '2-digit', minute:
    '2-digit'})): en-US "07:30 PM" (schmales Leerzeichen wie ICU), sonst 24 h "19:30"."""
    if not hm:
        return None
    if lang != "en":
        return hm
    try:
        h, m = (int(x) for x in str(hm).split(":")[:2])
    except ValueError:
        return hm
    return f"{(h % 12) or 12:02d}:{m:02d}\u202f{'AM' if h < 12 else 'PM'}"


def _daypart(h):
    return "morning" if 5 <= h < 11 else ("day" if 11 <= h < 18 else "evening")


# --- Fakten -------------------------------------------------------------------------------------------------------
def _dt(s, tz):
    try:
        d = datetime.fromisoformat(str(s))
    except (TypeError, ValueError):
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=TZ)
    return d.astimezone(tz)


def _day(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _event_facts(events, loc):
    """Termine (calendars.cached, Serverzeit) -> Fakten auf dem Tag der Person: event (heute, nicht vorbei; ganztaegig mit
    allday) und tomorrow (Termine von morgen - render nimmt sie nur ab 18:00, wenn heute nichts mehr kommt)."""
    tz, D = loc.tzinfo, loc.date()
    out = []
    for i, e in enumerate(events or ()):
        title = " ".join(str(e.get("summary") or "").split()) or t("(ohne Titel)")
        if e.get("allday"):
            a, b = _day(e.get("start")), _day(e.get("end"))
            if a is None:
                continue
            b = b if b and b > a else a + timedelta(days=1)       # Ende exklusiv
            for kind, day in (("event", D), ("tomorrow", D + timedelta(days=1))):
                if a <= day < b:
                    out.append(Fact(kind, f"e:{i}:{kind}", 1 if kind == "event" else 4,
                                    {"title": title, "allday": True, "sort": ""}, {"type": "events", "date": day.isoformat()}))
            continue
        s, en = _dt(e.get("start"), tz), _dt(e.get("end"), tz)
        if s is None:
            continue
        end = en or s
        if s.date() == D and end.timestamp() > loc.timestamp():
            out.append(Fact("event", f"e:{i}", 1, {"title": title, "time": _hm(s), "sort": s.isoformat()},
                            {"type": "events", "date": D.isoformat()}))
        elif s.date() == D + timedelta(days=1):
            out.append(Fact("tomorrow", f"e:{i}", 4, {"title": title, "time": _hm(s), "sort": s.isoformat()},
                            {"type": "events", "date": s.date().isoformat()}))
    out.sort(key=lambda f: (f.kind, bool(f.fields.get("allday")), f.fields.get("sort") or "", f.key))
    return out


def _task_facts(c, uid, D, tz):
    """Offene Aufgaben (Eingang + Aufgabenquellen, Rechte wie die Aufgabenliste) -> over / due."""
    from saga import tasksrc
    items, _src, _ppl = tasksrc.collect(c, uid, D, tz, clean=False, until=(D + timedelta(days=1)).isoformat())   # schlanker Weg
    d0 = D.isoformat()
    out = []
    for it in items:
        due = it.get("due")
        if not due:
            continue
        if it.get("overdue"):
            kind = "over"
        elif due <= d0 <= (it.get("due_end") or due):
            kind = "due"
        else:
            continue
        tgt = {"type": "task", "id": it["id"]} if it.get("kind") == "task" else {"type": "row", "id": it["id"]}
        out.append(Fact(kind, it["key"], 2 if kind == "over" else 3,
                        {"title": it.get("text") or t("Unbenannt"), "prio": it.get("prio") or 2,
                         "due": due, "time": it.get("time") or ""}, tgt))
    out.sort(key=lambda f: (f.kind, f.fields["prio"], f.fields["due"], f.fields["time"], f.fields["title"].lower(), f.key))
    return out                           # Titel ungekuerzt; render/_short glaettet Leerraum


def facts(c, uid, now, tz, events=None):
    """Vorfilter ohne Modell: Fakten des Tages der Person (Zone tz) - Termine nur, wenn events (aus dem Speicher) da sind."""
    loc = datetime.fromtimestamp(now, tz)
    return (_event_facts(events, loc) if events is not None else []) + _task_facts(c, uid, loc.date(), tz)


# --- Text ---------------------------------------------------------------------------------------------------------
def _short(s, n=TITLE_MAX):
    from saga.ai_say import graphemes
    s = " ".join(str(s or "").split())[:400]
    if graphemes(s) <= n:
        return s
    out = ""
    for ch in s:
        if graphemes(out + ch) > n - 1:
            break
        out += ch
    return out.rstrip() + "…"


def _pick(fs, loc):
    """Fakten -> [(kind, erster Fakt, weitere)] in Prioritaet; Termine mit Uhrzeit vor ganztaegigen, "morgen" nur ab 18:00
    ohne weiteren Termin mit Uhrzeit heute (dann statt eines ganztaegigen von heute)."""
    by = {k: [f for f in fs if f.kind == k] for k in KINDS}
    timed = [f for f in by["event"] if not f.fields.get("allday")]
    evening = loc.hour >= EVENING_HOUR and not timed and by["tomorrow"]
    out = []
    if timed:
        out.append(("event", timed[0], len(timed) - 1))
    elif by["event"] and not evening:
        out.append(("event", by["event"][0], 0))
    for k in ("over", "due"):
        if by[k]:
            out.append((k, by[k][0], len(by[k]) - 1))
    if evening:
        tm = [f for f in by["tomorrow"] if not f.fields.get("allday")] or by["tomorrow"]
        out.append(("tomorrow", tm[0], 0))
    return out


def _say(lang, persona, **f):
    from saga import ai_say
    return ai_say.say("day", f, lang, persona)


def render(fs, lang, persona, now, tz):
    """-> (line | None, satzglieder fuer sentence, when). Hoechstens 3 Teile und 160 Grapheme - Ueberlauf nach Prioritaet weg."""
    from saga.ai_say import graphemes
    loc = datetime.fromtimestamp(now, tz)
    parts = []
    for kind, f, more in _pick(fs, loc)[:PARTS_MAX]:
        part = kind + (".allday" if f.fields.get("allday") else "")
        title, tm = _short(f.fields.get("title")), fmt_time(f.fields.get("time"), lang)
        base = _say(lang, persona, part=part, title=title, time=tm)
        if not base:
            continue
        p = {"kind": kind, "text": _say(lang, persona, part=part, title=title, time=tm, more=more) if more else base,
             "target": dict(f.target)}
        a11y = base
        if more:
            p["n"] = more + 1
            a11y = base + ", " + _say(lang, persona, part="a11y.more", more=more)
        parts.append((p, a11y, _say(lang, persona, part="s." + part, title=title, time=tm)))
    while len(parts) > 1 and graphemes(" · ".join(p["text"] for p, _, _ in parts)) > LINE_MAX:
        parts.pop()
    if not parts:
        return None, [], "today"
    today = [g for p, _, g in parts if p["kind"] != "tomorrow" and g]
    when = "today" if today else "tomorrow"
    items = (today or [g for _, _, g in parts if g])[:SENTENCE_MAX]
    line = {"text": " · ".join(p["text"] for p, _, _ in parts), "a11y": t("Kurz gesagt") + ": " + ", ".join(a for _, a, _ in parts),
            "parts": [p for p, _, _ in parts]}
    return line, items, when


def _waiting(n, lang, persona):
    if not n:
        return None
    return {"n": n, "text": _say(lang, persona, part="waiting", n=n), "target": {"type": "jobs", "group": "wartet_auf_dich"}}


def _info(lang, persona):
    from saga import ai_say
    return (ai_say.formal("day.info", lang, persona)
            or t("Ohne KI berechnet – aus deinen Aufgaben, Terminen und Aufträgen. Nichts davon geht an ein Sprachmodell."))


def _v(d):
    return hashlib.sha256(json.dumps({k: v for k, v in d.items() if k != "v"}, sort_keys=True,
                                     ensure_ascii=False).encode()).hexdigest()[:12]


def build(fs, *, now, tz, lang, persona, name, st=None, quiet_until=None, waiting_n=0, pending=(), events_n=0):
    """Antwort aus fertigen Fakten - rein (ohne Datenbank), auch fuer tools/today_vectors.py. events_n None = Kalender
    noch unbekannt. Texte in lang (Systemtexte ueber t(), Saetze ueber Zug "day")."""
    from saga import ai_say, i18n
    lang = ai_say.lang_of(lang)
    tok = i18n.set_lang(lang)
    try:
        st = st or {}
        loc = datetime.fromtimestamp(now, tz)
        on = not st.get("off")
        line, items, when = render(fs, lang, persona, now, tz)
        quiet = ({"until": datetime.fromtimestamp(quiet_until, tz).isoformat(timespec="seconds"), "text": t("Ruhe bis morgen"),
                  "undo": t("Wieder an")} if quiet_until and on else None)
        ask = None
        if quiet and not st.get("asked") and len(_recent_x(st, now)) >= ASK_AFTER:
            ask = {"text": t("Tageszeile ausblenden?"), "yes": t("Ja, ausblenden"), "no": t("Nein, passt")}
        day = _say(lang, persona, part="list", items=items, when=when)
        sentence = ai_say.say("greet", {"person": name, "daypart": _daypart(loc.hour), "day": day}, lang, persona) or None
        waiting = _waiting(waiting_n, lang, persona)
        counts = {"events": events_n, "over": sum(1 for f in fs if f.kind == "over"),
                  "due": sum(1 for f in fs if f.kind == "due"), "waiting": waiting_n or 0}
        out = {"enabled": True, "on": on, "day": loc.date().isoformat(), "tz": _zname(tz), "label": t("Kurz gesagt"),
               "line": line if on and not quiet else None, "sentence": sentence, "waiting": waiting, "counts": counts,
               "quiet": quiet, "ask": ask, "pending": list(pending), "info": _info(lang, persona)}
        out["v"] = _v(out)
        return out
    finally:
        i18n._cur.reset(tok)


# --- Antwort ------------------------------------------------------------------------------------------------------
_PENDING = {}                        # uid -> Zeitpunkt: Antwort ohne Kalender geliefert, Nachladen laeuft


def _name(uid, c=None):
    import auth
    return (str((auth.user_info(uid, c=c) or {}).get("name") or uid).split() or [uid])[0]


def _n_waiting(c, uid):
    return c.execute("SELECT count(*) FROM job WHERE uid=? AND state IN (?, ?)", (uid, *WAITING_STATES)).fetchone()[0] or 0


def _events(uid, now, tz, c=None):
    """-> (events | None, n_heute | None). Schluessel wie Heute-Leiste und Widget: (heute, heute+2) in Serverzeit."""
    from saga import calendars
    d0 = datetime.fromtimestamp(now, TZ).date()
    evs, cold = calendars.cached(uid, d0, d0 + timedelta(days=2), conn=c)
    if cold:
        _PENDING[uid] = now
        return None, None
    _PENDING.pop(uid, None)
    return evs, sum(1 for f in _event_facts(evs, datetime.fromtimestamp(now, tz)) if f.kind == "event")


def compute(uid, tz=None, lang=None, now=None, conn=None):
    """Antwort von GET /api/ai/today (§13). Ohne Faehigkeit "ai": {"enabled": false}."""
    if conn is None:
        with _db() as c:
            return compute(uid, tz, lang, now, c)
    c = conn
    if not caps.can(uid, "ai", c):
        return {"enabled": False}
    _AI.add(uid)
    from saga import ai_saga, ai_say, i18n
    now = testclock.now() if now is None else now
    z = _zone(c, uid, tz)
    evs, n_ev = _events(uid, now, z, c)
    fs = facts(c, uid, now, z, evs)
    return build(fs, now=now, tz=z, lang=lang or i18n.get_lang(), persona=ai_say.persona_for(uid, c), name=_name(uid, c),
                 st=_state(c, uid), quiet_until=ai_saga.quiet_until(uid, QUIET_WHERE, c), waiting_n=_n_waiting(c, uid),
                 pending=() if evs is not None else ("calendar",), events_n=n_ev)


def widget(uid, tz=None, lang=None):
    """Teil "line" fuer GET /api/app/today?line=1 (ohne sentence/ask/info)."""
    d = compute(uid, tz, lang)
    return {k: d[k] for k in WIDGET_KEYS if k in d}


def export(uid, conn=None):
    """Fuer "Meine Daten" (ai_saga.export): Schalter, Zeitpunkte von X, Frage beantwortet, Ruhe."""
    if conn is None:
        with _db() as c:
            return export(uid, c)
    from saga import ai_saga
    st = _state(conn, uid)
    return {"on": not st.get("off"), "dismissed": st.get("x") or [], "asked": bool(st.get("asked")),
            "quiet_until": ai_saga.quiet_until(uid, QUIET_WHERE, conn)}


# --- Live ---------------------------------------------------------------------------------------------------------
_CH, _CH_LOCK = {}, threading.Lock()


def changed(uid):
    """ai.today.changed {v} an die Person - je Person zusammengefasst (DEBOUNCE), in Konto-Sprache und -Zone gerechnet;
    Clients laden neu, wenn v vom eigenen abweicht."""
    if not uid:
        return
    with _CH_LOCK:
        if uid in _CH:
            return
        tm = threading.Timer(DEBOUNCE, _send, (uid,))
        tm.daemon = True
        _CH[uid] = tm
    tm.start()


def _send(uid):
    with _CH_LOCK:
        _CH.pop(uid, None)
    try:
        from saga.core import account_lang
        d = compute(uid, None, account_lang(uid))
        if d.get("enabled"):
            bus.emit("direct", {"uids": [uid], "typ": "ai.today.changed", "data": {"v": d["v"]}})
    except Exception as ex:  # noqa: BLE001 - ein Live-Hinweis darf nie stoeren
        print(f"ai_today: changed {type(ex).__name__}: {ex}", flush=True)


def _after(c, uid, widget=False):
    if not uid:
        return
    if widget:
        from saga import widget_push
        widget_push.mark(c, uid, today=True)
    after = getattr(c, "after_commit", None)
    if after is None:
        changed(uid)
    else:
        after(lambda: changed(uid))


def _on_task(c, uid=None, **_):
    _after(c, uid)


def _on_note_saved(c, note_id=None, row=None, updated=None, by=None, **_):
    if row is None or note_id is None:
        return
    from saga import tasksrc
    after = getattr(c, "after_commit", None)
    for u in tasksrc.subscribers(c, note_id, (row, updated) if updated is not None else None):
        if u == by:                      # eigene Aenderung: sofort wie bisher
            _after(c, u)
        elif after is None:              # alle uebrigen nacheinander (4303: ein Faden je Konto leert den Pool)
            _queue(u)
        else:
            after(lambda u=u: _queue(u))


def _on_job_state(c, uid=None, old=None, new=None, **_):
    if (old in WAITING_STATES) != (new in WAITING_STATES):              # in/aus "Wartet auf dich"
        _after(c, uid, widget=True)


def _on_job_created(c, uid=None, **_):
    """jobs.create legt jeden Auftrag in wartet_ok an (kein job.state) - er steht damit sofort in "Wartet auf dich"."""
    _after(c, uid, widget=True)


def _on_cal_loaded(uid):
    if _PENDING.pop(uid, None) is not None:
        changed(uid)


bus.on("task.created", _on_task)
bus.on("task.completed", _on_task)
bus.on("task.changed", _on_task)
bus.on("note.saved", _on_note_saved)
bus.on("job.state", _on_job_state)
bus.on("job.created", _on_job_created)              # Anlegen feuert job.created (2270), kein job.state


def _hook_calendar():
    from saga import calendars
    calendars.on_loaded(_on_cal_loaded)


_hook_calendar()


# --- Zugriff endet (4252), kommt zurueck, "ai" endet (4307) -------------------------------------------------------
# Eine offene "Heute"-Seite zeigt die Zeile, die sie zuletzt geholt hat. Endet der Zugriff auf eine fremde Quelle (Freigabe
# entfernt, Gruppe verlassen oder geloescht, verschoben, Papierkorb, Archiv, Vorlage, Konto des Eigentuemers geloescht,
# Teilen abgeschaltet), bekommt die Person EINMAL ai.today.changed und das Heute-Widget einen stillen Push. Statt je Weg
# eine Meldung: jedes Signal "Rechte koennen sich geaendert haben" (saga.live) laesst im Hintergrund pruefen, ob von den
# zuletzt sichtbaren Quellen eine fehlt. Gemerkt nur im Speicher dieses Prozesses (nach einem Neustart: seed(); offene
# Seiten laden beim Wiederverbinden ohnehin neu). Eigene Quellen zaehlen nicht.
_SEEN = {}                           # uid -> {Datenbank: Eigentuemer}
_DUE = {"owners": set(), "uids": set(), "all": False}
_DUE_LOCK, _DUE_WAKE = threading.Lock(), threading.Event()
_GEN, _WORKER = 0, None
_TRIES = {}                          # uid -> gescheiterte Pruefungen in Folge
_AGAIN, _TIMER = set(), None         # warten auf die Wiederholung; hoechstens EIN Zeitgeber
_GONE = {}                           # (uid, Datenbank) -> Stand beim Abbestellen
_LOST = {}                           # uid -> {Datenbank: Eigentuemer}: als weg gemeldet - kommt sie zurueck, einmal melden
_AI = set()                          # Konten, die eine Zeile bekommen haben - endet "ai", einmal melden (4307)
_SAVED = {}                          # uid -> None: wartet auf die Zeile nach fremdem Speichern (der Reihe nach, je einmal)
_SAVED_WAKE, _SENDER = threading.Event(), None    # eigener Faden: eine haengende Rechnung haelt die Pruefung nicht auf


def _remember(uid, seen, gen):
    """Nur ergaenzen - entfernt wird allein nach der Meldung (sonst verschluckt das Neuladen in EINEM Tab die Meldung an
    die anderen). gen: kam waehrend des Rechnens ein Signal, wird die Person gleich noch einmal geprueft; was seitdem
    abbestellt wurde, kommt nicht wieder hinein."""
    with _DUE_LOCK:
        seen = {d: o for d, o in seen.items() if _GONE.get((uid, d), 0) <= gen}
        if not seen:
            return
        _SEEN.setdefault(uid, {}).update(seen)
        late = gen != _GEN
    if late:
        _later(uids={uid})


def _forget(uid, db_id):
    """Abbestellt (nach dem Commit): vergessen, ein spaeterer Entzug geht die Person nichts mehr an - darum jetzt einmal
    Bescheid geben, ein anderes Geraet zeigt die Zeile noch."""
    global _GEN
    from saga import widget_push
    with _DUE_LOCK:
        _GEN += 1
        _GONE[uid, db_id] = _GEN
        gemeldet = _LOST.get(uid, {}).pop(db_id, None) is not None
        left = _SEEN.get(uid, {})
        sichtbar = left.pop(db_id, None) is not None
        if not left:
            _SEEN.pop(uid, None)
    if gemeldet and not sichtbar:        # der Entzug wurde schon gemeldet - kein zweites Mal
        return
    try:
        with _db() as c, c:
            widget_push.mark(c, uid, today=True)
    except Exception as ex:  # noqa: BLE001 - das Abbestellen ist schon gespeichert
        print(f"ai_today: forget {type(ex).__name__}: {ex}", flush=True)
    _tell(uid)


def _tell(uid):
    """ai.today.changed ohne Inhalt: ohne zu rechnen und ohne v - endet mit dem Zugriff auch die Faehigkeit "ai" (dieselbe
    Gruppe gab beides), haette compute() nichts mehr zu melden; der Client laedt neu und raeumt die Zeile weg."""
    bus.emit("direct", {"uids": [uid], "typ": "ai.today.changed", "data": {"v": ""}})


def _later(owners=(), uids=(), all_=False):
    global _GEN, _WORKER
    with _DUE_LOCK:
        _GEN += 1
        _DUE["owners"].update(owners)
        _DUE["uids"].update(uids)
        _DUE["all"] = _DUE["all"] or all_
        if _WORKER is None:
            _WORKER = threading.Thread(target=_work, name="ai-today-access", daemon=True)
            _WORKER.start()
    _DUE_WAKE.set()


def _queue(uid):
    """Nach dem Speichern eines anderen: die Zeile im Hintergrund rechnen; wer schon wartet, wartet nur einmal."""
    global _SENDER
    with _DUE_LOCK:
        _SAVED[uid] = None
        if _SENDER is None:
            _SENDER = threading.Thread(target=_work_saved, name="ai-today-save", daemon=True)
            _SENDER.start()
    _SAVED_WAKE.set()


def _work_saved():
    while True:
        _SAVED_WAKE.wait()
        time.sleep(DEBOUNCE)                 # schnelle Speicherfolgen zusammenfassen
        while True:
            with _DUE_LOCK:
                uid = next(iter(_SAVED), None)
                if uid is None:
                    _SAVED_WAKE.clear()
                    break
                del _SAVED[uid]
            _send(uid)                       # faengt eigene Fehler


def _access_signal(kind, p):
    """saga.live.ACCESS_HOOK (Event-Schleife, nach dem Commit): nur vormerken."""
    if kind in ("groups.changed", "access.groups"):
        _later(uids=p.get("uids") or ())
    elif kind == "account.deleted":
        with _DUE_LOCK:
            _SEEN.pop(p.get("uid"), None)
            _LOST.pop(p.get("uid"), None)
            _AI.discard(p.get("uid"))
        _later(owners=[p.get("uid")])
    elif kind == "access.changed":
        _later(all_=True)
    elif kind == "shared.changed" or (kind == "notes.tree" and p.get("op") != "created"):
        _later(owners=[p.get("owner")])


def _work():
    while True:
        _DUE_WAKE.wait()
        time.sleep(DEBOUNCE)                 # die Signale eines Vorgangs sammeln
        with _DUE_LOCK:
            owners, uids, all_ = _DUE["owners"], _DUE["uids"], _DUE["all"]
            _DUE.update(owners=set(), uids=set(), all=False)
            _DUE_WAKE.clear()
        try:
            recheck(owners, uids, all_)
        except Exception as ex:  # noqa: BLE001 - der Faden darf nie sterben
            print(f"ai_today: recheck {type(ex).__name__}: {ex}", flush=True)


def recheck(owners=(), uids=(), all_=False):
    """Gemerkte Quellen der betroffenen Personen neu pruefen; wem eine fehlt oder wieder da ist oder wer "ai" verloren
    hat, der erfaehrt es genau einmal. Nacheinander in einem Faden (auch bei grossen Gruppen keine Flut von Rechnungen
    gleichzeitig). -> benachrichtigte Konten."""
    from saga import tasksrc, widget_push
    from saga.sharing import Access
    owners, uids = set(owners), set(uids)
    with _DUE_LOCK:
        todo = {u for m in (_SEEN, _LOST) for u, s in m.items() if all_ or u in uids or not owners.isdisjoint(s.values())}
        todo |= set(_AI) if all_ else uids & _AI
    told, failed = [], set()
    for uid in sorted(todo):
        try:
            with _DUE_LOCK:
                dbs, gone = list(_SEEN.get(uid, {})), dict(_LOST.get(uid, {}))
            with _db() as c, c:
                aus = uid in _AI and not caps.can(uid, "ai", c)
                acc = Access(c, uid)
                da = {d: tasksrc._db_row(c, acc, d) is not None for d in {*dbs, *gone}}
                lost = [d for d in dbs if not da[d]]
                abos = {r[0] for r in c.execute("SELECT db_id FROM task_source WHERE uid=?", (uid,)).fetchall()} if gone else ()
                weg_ab = [d for d in gone if d not in abos]         # Abo inzwischen aufgeraeumt: nicht weiter merken
                back = [d for d in gone if da[d] and d in abos]
                if lost or back or aus:
                    widget_push.mark(c, uid, today=True)
            _TRIES.pop(uid, None)
            if not (lost or back or aus or weg_ab):
                continue
            with _DUE_LOCK:
                seen, weg = _SEEN.setdefault(uid, {}), _LOST.setdefault(uid, {})
                for d in lost:
                    if d in seen:
                        weg[d] = seen.pop(d)
                for d in weg_ab:
                    weg.pop(d, None)
                for d in back:
                    if d in weg:
                        seen[d] = weg.pop(d)
                for m in (_SEEN, _LOST):
                    if not m[uid]:
                        del m[uid]
                if aus:
                    _AI.discard(uid)
            if lost or back or aus:
                told.append(uid)
                _tell(uid)
        except Exception as ex:  # noqa: BLE001 - ein Konto darf die uebrigen nicht aufhalten
            print(f"ai_today: recheck {type(ex).__name__}: {ex}", flush=True)
            failed.add(uid)
    _retry(failed)
    return told


def _retry(failed):
    """Gescheiterte Konten nach einer Pause erneut vormerken - hoechstens len(RETRY_PAUSES) Mal, danach erst wieder beim
    naechsten Signal. Insgesamt hoechstens ein Zeitgeber; wer schon wartet, verbraucht keinen weiteren Versuch."""
    global _TIMER
    with _DUE_LOCK:
        pause = 0.0
        for uid in set(failed) - _AGAIN:
            n = _TRIES.get(uid, 0)
            if n < len(RETRY_PAUSES):
                _TRIES[uid] = n + 1
                _AGAIN.add(uid)
                pause = max(pause, RETRY_PAUSES[n])
            else:
                _TRIES.pop(uid, None)
        if _AGAIN and _TIMER is None:
            _TIMER = threading.Timer(pause, _again)
            _TIMER.daemon = True
            _TIMER.start()


def _again():
    global _TIMER
    with _DUE_LOCK:
        uids = set(_AGAIN)
        _AGAIN.clear()
        _TIMER = None
    _later(uids=uids)


def seed():
    """Nach einem Neustart: die fremden Quellen, die gerade sichtbar sind, gelten als gesehen (Widgets fragen selten)."""
    from saga import tasksrc
    from saga.sharing import Access
    try:
        gen = _GEN                       # vor dem Lesen der Abos (Abbestellen dazwischen)
        with _db() as c:
            rows = c.execute("SELECT s.uid, s.db_id, n.uid FROM task_source s JOIN note n ON n.id=s.db_id "
                             "WHERE n.uid<>s.uid ORDER BY s.uid").fetchall()
        by = {}
        for uid, db_id, owner in rows:
            by.setdefault(uid, {})[db_id] = owner
        for uid, dbs in by.items():
            with _db() as c:
                acc = Access(c, uid)
                seen = {d: o for d, o in dbs.items() if tasksrc._db_row(c, acc, d) is not None}
            _remember(uid, seen, gen)
    except Exception as ex:  # noqa: BLE001 - nur ein Hinweis-Dienst
        print(f"ai_today: seed {type(ex).__name__}: {ex}", flush=True)


def start():
    threading.Thread(target=seed, name="ai-today-seed", daemon=True).start()


def _hooks():
    from saga import live, tasksrc
    live.ACCESS_HOOK = _access_signal
    tasksrc.WATCH = (lambda: _GEN, _remember, _forget)


_hooks()


# --- Schreiben ----------------------------------------------------------------------------------------------------
def set_prefs(uid, b):
    """PUT {on?, asked?} -> None oder Fehlertext. Falsche Werte vor jedem Schreiben."""
    if not isinstance(b, dict) or not b or set(b) - {"on", "asked"} or any(not isinstance(v, bool) for v in b.values()):
        return t("ungültige Angabe")
    from saga import ai_saga
    with _db() as c, c:
        st = _state(c, uid)
        if "on" in b:
            st["off"] = not b["on"]
            if b["on"]:
                ai_saga.set_quiet(uid, QUIET_WHERE, None, c)
        if b.get("asked"):
            st["asked"] = True
        _save(c, uid, st)
        _after(c, uid, widget=True)
    return None


def quiet(uid, on, tz=None, now=None):
    """X an der Zeile (on=True): Ruhe bis morgen 05:00 Ortszeit, Zeitpunkt merken; "Wieder an" (on=False)."""
    from saga import ai_saga
    now = testclock.now() if now is None else now
    with _db() as c, c:
        if on:
            st = _state(c, uid)
            ai_saga.set_quiet(uid, QUIET_WHERE, ai_saga.next_local(QUIET_HOUR, _zname(_zone(c, uid, tz)), now), c)
            st["x"] = (_recent_x(st, now) + [round(now, 3)])[-ASK_AFTER:]
            _save(c, uid, st)
        else:
            ai_saga.set_quiet(uid, QUIET_WHERE, None, c)
        _after(c, uid, widget=True)


# --- Schluessel und Endpunkte -------------------------------------------------------------------------------------
def _who(request):
    """-> (uid, fehlerantwort). Nur Sitzung bzw. Geraete-Anmeldung mit X-Saga; jeder Bearer (sga_, OAuth, hk_) 403."""
    if (request.headers.get("authorization") or "").strip():
        return None, _bad(t("Die Tageszeile gibt es nur in Saga selbst – nicht über API-Schlüssel."), 403)
    uid = _api_guard(request)
    return (uid, None) if uid else (None, _bad("unauthorized", 401))


def _answer(request, d):
    v = d.get("v")
    hdr = {"Cache-Control": "private, no-cache"}
    if v:
        hdr["ETag"] = f'"{v}"'
        inm = (request.headers.get("if-none-match") or "").strip()
        if inm and v in {x.strip().removeprefix("W/").strip('"') for x in inm.split(",")}:
            return Response(status_code=304, headers=hdr)
    return JSONResponse(d, headers=hdr)


def _tzq(request):
    return request.query_params.get("tz") or None


def _noai():
    return _bad(t("Der KI-Assistent ist für dich nicht eingeschaltet."), 403)


@router.get("/api/ai/today")
async def api_today(request: Request):
    uid, err = _who(request)
    if err:
        return err
    d = await asyncio.to_thread(compute, uid, _tzq(request))
    return _answer(request, d)


@router.put("/api/ai/today")
async def api_today_put(request: Request):
    uid, err = _who(request)
    if err:
        return err
    b = await _body(request)

    def run():
        if not caps.can(uid, "ai"):
            return _noai()
        e = set_prefs(uid, b)
        if e:
            return _bad(e)
        return JSONResponse(compute(uid, _tzq(request)), headers={"Cache-Control": "no-store"})
    return await asyncio.to_thread(run)


async def _quiet(request, on):
    uid, err = _who(request)
    if err:
        return err

    def run():
        if not caps.can(uid, "ai"):
            return _noai()
        quiet(uid, on, _tzq(request))
        return JSONResponse(compute(uid, _tzq(request)), headers={"Cache-Control": "no-store"})
    return await asyncio.to_thread(run)


@router.post("/api/ai/today/quiet")
async def api_today_quiet(request: Request):
    return await _quiet(request, True)


@router.delete("/api/ai/today/quiet")
async def api_today_quiet_off(request: Request):
    return await _quiet(request, False)
