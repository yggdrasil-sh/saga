"""Raumdisplay: abgehakte Punkte markierter Checklisten-Seiten morgens wirklich von der Liste nehmen (Bugs-DB 3060).

Entscheidung (02.12. abends): Statt eines Papierkorbs fuer einzelne Punkte wandern sie in eine Unterseite der Liste
("Aus <Titel> entfernt", die Ablage), je Lauf unter einer Datumsueberschrift und den Rubriken der Liste. Wiederherstellen:
zurueckverschieben oder per Sprache ("setz X auf die Liste" legt X neu an bzw. hakt ihn wieder auf, raum_seiten.hinzufuegen).

Was aufgeraeumt wird (alles muss gelten, sonst bleibt die Seite unveraendert):
  - Eingeschaltet je Seite in der Display-Freigabe (raum_device.einstellungen["aufraeumen"], Standard aus; nur Seiten,
    die auch unter "seiten" stehen; nicht gesperrte Displays). Andere Checklisten-Seiten werden nie angefasst.
  - Nur eigene Seiten des Display-Kontos: geteilte Seiten gehoeren jemand anderem, der das Aufraeumen nicht eingeschaltet
    hat (und dessen Ablage in seinem Bereich laege). Nie unter Gedaechtnis/Ich-Kern, nie gesperrt (locked), nie im
    Papierkorb/Archiv, nie die Ablage selbst (raum_seiten.quelle prueft all das, wie fuer das Display).
  - Zeitpunkt: taeglich ab AUFRAEUMEN_UHR (5:00) Ortszeit des Kontos (Zeitzone wie die taegliche Zusammenfassung,
    tasksrc._acct_tz), einmal je Tag und Seite (Merker user_kv "raum.aufgeraeumt:<seite>" = Datum). Laeuft der Server um
    5:00 nicht, holt der naechste Takt nach dem Start den Lauf nach (Bedingung ist "ab 5:00 und heute noch nicht").
  - Frist: ein Punkt ist mindestens AUFRAEUMEN_FRIST_H (8 h) abgehakt. Den Zeitpunkt kennt nur die Beobachtung der Displays
    (einstellungen["erledigt_seit"] je Display, raum_seiten): Es zaehlen die AKTIVEN Displays des Kontos mit dieser Seite
    (zuletzt gesehen vor hoechstens AKTIV_S) - ein abgeschaltetes Display wuesste nicht, ob ein Punkt inzwischen wieder
    offen und erneut abgehakt war. Jedes aktive Display muss den Punkt als abgehakt kennen; es gilt der SPAETESTE
    beobachtete Zeitpunkt (im Zweifel spaeter aufraeumen, nie frueher). Wert 0 ("beim ersten Blick schon abgehakt"):
    der Punkt war spaetestens zu Beginn der Beobachtung abgehakt (einstellungen["erledigt_beob"]) - dieser Beginn ist die
    sichere obere Grenze fuer den Zeitpunkt des Abhakens. Er gilt also erst als 8 h alt, wenn die Seite seit 8 h beobachtet
    wird (ohne diese Regel waere ein Punkt, der eine Minute vor dem ersten Blick abgehakt wurde, sofort "alt").
    Kein aktives Display mit Beobachtung -> nichts aufraeumen (kein Merker; der naechste Takt versucht es wieder).
  - Unterpunkte: ein Punkt wandert nur mit allen Unterpunkten und nur, wenn auch jeder Unterpunkt abgehakt und alt genug
    ist (sonst verschwaenden offene Punkte mit dem Elternpunkt). Sonst bleibt er stehen; ein reifer Unterpunkt unter
    einem offenen Elternpunkt wandert allein. Punkte tiefer als MAX_NEST, leere Punkte und Punkte in synchronisierten
    Bloecken (Kopie wie Original - das Original zu aendern aenderte die Kopien auf anderen Seiten) zaehlen nie als reif. Ueberschriften und (leer gewordene) Checklisten-Bloecke bleiben stehen.

Ablauf einer Seite (erst sichern, dann entfernen):
  1. Planen: Stand lesen, reife Punkte bestimmen (Kennung, Kopie des Punkts, Signatur = Texte/Haken samt Unterpunkten).
  2. Sichern: Punkte an die Ablage anhaengen (raum_seiten._aendern: frisch lesen, mit rev speichern, 409 -> neu). Ablage
     fehlt, im Papierkorb, verschoben oder voll -> neue Unterseite (ohne Verweis-Absatz in der Liste, link: false).
     Scheitert das, wird nichts entfernt. Danach gilt der Tag als erledigt (kein zweites Sichern am selben Tag).
  3. Entfernen: Liste frisch lesen, mit rev speichern (409 -> neu, hoechstens raum_seiten.VERSUCHE). Entfernt wird ein
     Punkt nur, wenn er im frischen Stand dieselbe Kennung hat, weiterhin abgehakt ist (mit allen Unterpunkten), dieselbe
     Signatur hat UND genau so in den eben geschriebenen Bloecken der Ablage steht. Ein inzwischen wieder geoeffneter
     oder geaenderter Punkt bleibt immer stehen. Scheitert Schritt 3, steht ein Punkt hoechstens doppelt (Liste und
     Ablage) - verloren geht nichts. Der Stand vor dem Entfernen wird immer als Version gesichert (keep_version).
Beide Schritte sind normale Seitenbearbeitungen ueber pages._note_update (Rechte, Sperre, Versionen, Live-Kanal, Apps) mit
dem Konto als updated_by und der Herkunft "raum:<display>" des Displays, an dem das Aufraeumen eingeschaltet ist.

Mehrere Prozesse/Worker: ein Lauf zur Zeit (pg_try_advisory_lock LOCK_ID auf eigener Verbindung; wer ihn nicht bekommt,
laesst den Takt aus) und der Merker je Seite und Tag. Takt: saga.tasksrc (taegliche Zusammenfassung, jede Minute),
abschaltbar mit SAGA_RAUM_AUFRAEUMEN=0 (Testreihen, die den Lauf selbst ausloesen). Keine Migration: Merker und Ablage
in user_kv ("raum.ablage:<seite>" = aktuelle Ablage, "raum.ablage.<ablage>" = Kennzeichen der Ablage), Schalter und
Beobachtung in raum_device.einstellungen. Logs ohne Punkttexte (nur Seiten-IDs und Zahlen)."""
import copy
import html
import json
import os
import time
from datetime import datetime

import psycopg

import db
from db import connect as _db
from saga import blockedit, i18n, raum_daten, raum_seiten, tasksrc
from saga.core import _json_load, account_lang, t
from saga.sharing import Access

LOCK_ID = 424260                    # pg_advisory_lock: ein Aufraeum-Lauf zur Zeit je Datenbank
AKTIV_S = 600.0                     # Display gilt als aktiv, wenn es sich so kurz vorher gemeldet hat (es fragt alle 30 s)
FRIST_S = raum_seiten.AUFRAEUMEN_FRIST_H * 3600
CONNECT_TIMEOUT_S = 10                # 3063: DB weg -> der Takt (und die Zusammenfassung dahinter) haengt nicht
LOG_PAUSE_S = 3600.0                # 3063: gleiche Fehlermeldung hoechstens so oft (der Takt laeuft jede Minute)
PUNKTE_JE_LAUF = 500                # hoechstens so viele Punkte je Seite und Lauf


_log_letzt = {}


def _log_selten(schluessel, text, now=None):
    """3063: Fehlermeldung des Takts hoechstens einmal je LOG_PAUSE_S und Schluessel ins Log (sonst jede Minute dieselbe Zeile)."""
    now = time.time() if now is None else now
    if now - _log_letzt.get(schluessel, -LOG_PAUSE_S) < LOG_PAUSE_S:
        return
    _log_letzt[schluessel] = now
    print(text, flush=True)


def merker_key(pid):
    return f"raum.aufgeraeumt:{pid}"


def ablage_key(pid):
    return f"raum.ablage:{pid}"


def _kv(c, uid, k):
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (uid, k)).fetchone()
    return r[0] if r else None


def _kv_setzen(uid, k, v):
    with _db() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, k, v))


# --- Beobachtung und Plan ----------------------------------------------------------------------------------------------
def geraete(c, uid):
    """Nicht gesperrte Displays des Kontos -> [(id, einstellungen, last_seen)]."""
    out = []
    for did, e, last in c.execute("SELECT id, einstellungen, last_seen FROM raum_device WHERE uid=? AND NOT gesperrt",
                                  (uid,)).fetchall():
        out.append((did, e if isinstance(e, dict) else _json_load(e, {}) or {}, last))
    return out


def abgehakt_seit(pid, devs, now):
    """-> {kennung(str): Zeitpunkt des Abhakens (spaetester beobachteter)} oder None, wenn kein aktives Display die Seite
    vollstaendig beobachtet (dann nichts aufraeumen). Ein aktives Display mit der Seite, aber ohne Eintrag oder ohne Beginn
    der Beobachtung -> None (es hat die Seite noch nicht gesehen: warten statt raten)."""
    aktive = []
    for _did, e, last in devs:
        if not isinstance(last, (int, float)) or now - last > AKTIV_S:
            continue
        if pid not in raum_daten.freigaben({"einstellungen": e})["seiten"]:
            continue
        seit, beob = raum_seiten.seit_lesen(e, pid), raum_seiten.beob_lesen(e, pid)
        if seit is None or beob is None:
            return None
        aktive.append((seit, beob))
    if not aktive:
        return None
    out = {}
    for k in set.intersection(*(set(s) for s, _ in aktive)):
        zeiten = []
        for seit, beob in aktive:
            v = seit.get(k)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
                break
            zeiten.append(v if v > 0 else beob)
        else:
            out[k] = max(zeiten)
    return out


def _kinder(b, it):
    """Unterpunkte eines Punkts (nur Block "list"; "checklist" hat keine) -> Liste oder None (unlesbar)."""
    if b.get("type") == "checklist" or not isinstance(it, dict) or "items" not in it or it["items"] is None:
        return []
    return it["items"] if isinstance(it["items"], list) else None


def signatur(b, it, depth=0):
    """Text (normalisiert) und Haken eines Punkts samt Unterpunkten - zum Wiedererkennen in Liste und Ablage."""
    kids = _kinder(b, it) or []
    sub = tuple(signatur(b, k, depth + 1) for k in kids) if depth < raum_seiten.MAX_NEST + 2 else ("...",)
    return (blockedit.norm(blockedit._item_text(b, it)), blockedit._item_checked(b, it), sub)


def planen(pid, blocks, seit, now, frist=FRIST_S):
    """Reife Punkte -> [{id, rubrik, block, item (Kopie), sig}] in Seitenreihenfolge (je Teilbaum nur die Wurzel)."""
    # Punkte in synchronisierten Bloecken (auch im Original) bleiben: Entfernen dort aenderte die Kopien auf anderen Seiten
    im_sync = {id(b) for b, _l, _i, chain, _c in blockedit.walk(blocks) if any(a.get("type") == "synced" for a in chain + (b,))}
    ps = [p for p in raum_seiten.punkte(pid, blocks) if id(p["block"]) not in im_sync]
    nach_obj = {id(p["liste"][p["pos"]]): p for p in ps}

    def reif(p):
        ts = seit.get(str(p["id"]))
        return bool(p["erledigt"] and p["text"] and isinstance(ts, (int, float)) and now - ts >= frist)

    def ganz(b, it):
        """it und alle Unterpunkte reif (ein Unterpunkt, den punkte() nicht kennt - zu tief -, ist nie reif)."""
        p = nach_obj.get(id(it))
        if p is None or not reif(p):
            return False
        kids = _kinder(b, it)
        return kids is not None and all(ganz(b, k) for k in kids)

    def teilbaum(b, it, acc):
        acc.add(id(it))
        for k in _kinder(b, it) or []:
            teilbaum(b, k, acc)

    erfasst, out = set(), []
    for p in ps:
        it = p["liste"][p["pos"]]
        if id(it) in erfasst or not ganz(p["block"], it):
            continue
        teilbaum(p["block"], it, erfasst)
        out.append({"id": p["id"], "rubrik": p["rubrik"], "block": p["block"].get("id"), "typ": p["block"].get("type"),
                    "item": copy.deepcopy(it), "sig": signatur(p["block"], it)})
        if len(out) >= PUNKTE_JE_LAUF:
            break
    return out


def _als_listenpunkt(x):
    """Punkt fuer die Ablage (Block "list", Stil checklist): alte "checklist"-Punkte umgeformt, sonst unveraendert."""
    it = x["item"]
    if x["typ"] == "checklist":
        txt = it.get("text", "") if isinstance(it, dict) else str(it)
        return {"content": txt, "meta": {"checked": True}, "items": []}
    return copy.deepcopy(it)


# --- Ablage ------------------------------------------------------------------------------------------------------------
def _ablage_gueltig(c, uid, pid, aid):
    """Gemerkte Ablage noch brauchbar: eigene Block-Seite direkt unter der Liste, nicht im Papierkorb/Archiv, keine Vorlage,
    nicht gesperrt (3063: sonst gaebe es taeglich nur "ablage_fehler" - wie bei "voll" entsteht eine neue), nicht unter
    einem Gedaechtnis."""
    r = c.execute("SELECT 1 FROM note WHERE id=? AND uid=? AND parent_id=? AND kind='page' AND format='blocks' "
                  "AND deleted_at IS NULL AND archived IS NULL AND is_template=0 AND locked=0", (aid, uid, pid)).fetchone()
    return bool(r) and not raum_seiten.unter_gedaechtnis(c, aid)


def ablage(uid, pid, titel, origin, neu=False):
    """-> ID der Ablage der Liste pid (gemerkte, sonst neu angelegt und gemerkt) oder None (Anlegen abgelehnt)."""
    if not neu:
        with _db() as c:
            v = _kv(c, uid, ablage_key(pid))
            aid = int(v) if isinstance(v, str) and v.isdigit() else None
            if aid and _ablage_gueltig(c, uid, pid, aid):
                return aid
    from saga.pages import note_create
    tok = i18n.set_lang(account_lang(uid))
    try:
        name = t("Aus {titel} entfernt", titel=(titel or "").strip() or t("Unbenannt"))
    finally:
        i18n._cur.reset(tok)
    r = note_create(uid, {"parent_id": pid, "title": name, "cover": None, "link": False}, origin)
    if getattr(r, "status_code", 500) != 200:
        print(f"raum-aufraeumen: Ablage fuer Seite {pid} nicht angelegt ({getattr(r, 'status_code', '?')})", flush=True)
        return None
    aid = json.loads(r.body)["id"]
    with _db() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, raum_seiten.ablage_merker(aid), str(pid)))
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, ablage_key(pid), str(aid)))
    return aid


def _kopf(used, text, ebene):
    return {"id": raum_seiten._neue_id(used), "type": "header", "data": {"text": html.escape(text, quote=False), "level": ebene}}


def sichern(uid, pid, titel, plan, origin, tag):
    """Schritt 1: Punkte an die Ablage anhaengen -> (ablage, [IDs der neuen Checklisten-Bloecke]) oder (None, None)."""
    tok = i18n.set_lang(account_lang(uid))
    try:
        kopf = t("Entfernt am {datum}", datum=i18n.day_str(tag))
    finally:
        i18n._cur.reset(tok)

    def fn(blocks):
        used = blockedit.used_ids(blocks)
        blocks.append(_kopf(used, kopf, 2))
        listen, rubriken = [], []
        for x in plan:                                   # Rubriken in Seitenreihenfolge, gleichnamige zusammen
            if x["rubrik"] not in rubriken:
                rubriken.append(x["rubrik"])
        for r in rubriken:
            if r:
                blocks.append(_kopf(used, r, 3))
            b = {"id": raum_seiten._neue_id(used), "type": "list",
                 "data": {"style": "checklist", "meta": {}, "items": [_als_listenpunkt(x) for x in plan if x["rubrik"] == r]}}
            blocks.append(b)
            listen.append(b["id"])
        return {"listen": listen}

    for versuch in range(2):
        aid = ablage(uid, pid, titel, origin, neu=versuch > 0)
        if aid is None:
            return None, None
        try:
            return aid, raum_seiten._aendern(uid, uid, aid, origin, fn)["listen"]
        except raum_seiten.Fehler as ex:
            if ex.art in ("voll", "nur_lesen") and not versuch:   # Ablage voll/gesperrt: eine neue anlegen
                continue
            print(f"raum-aufraeumen: Seite {pid}: Ablage {aid} nicht geschrieben ({ex.art})", flush=True)
            return None, None
    return None, None


def _in_ablage(aid, listen, uid):
    """Signaturen der Punkte in den eben geschriebenen Bloecken der Ablage (frisch gelesen) -> {sig: Anzahl}."""
    with _db() as c:
        blocks, _, _ = raum_seiten.laden(c, uid, aid)
    out = {}
    for b, _lst, _i, _chain, _col in blockedit.walk(blocks):
        if b.get("id") in listen and blockedit.is_checklist(b):
            for it in (b.get("data") or {}).get("items") or []:
                s = signatur(b, it)
                out[s] = out.get(s, 0) + 1
    return out


def entfernen(uid, pid, plan, gesichert, origin):
    """Schritt 2: genau die gesicherten Punkte aus dem frischen Stand der Liste nehmen -> Anzahl entfernter Punkte."""
    def fn(blocks):
        vorrat = dict(gesichert)
        ps = {p["id"]: p for p in raum_seiten.punkte(pid, blocks)}
        weg = []
        for x in plan:
            p = ps.get(x["id"])
            if p is None or not p["erledigt"] or p["block"].get("id") != x["block"]:
                continue                                     # nicht mehr da, wieder offen, anderer Block: bleibt
            it = p["liste"][p["pos"]]
            s = signatur(p["block"], it)
            if s != x["sig"] or vorrat.get(s, 0) < 1:        # geaendert (auch Unterpunkte) oder nicht in der Ablage
                continue
            vorrat[s] -= 1
            weg.append(p)
        if not weg:
            return {"n": 0, "unveraendert": True}
        # je Python-Liste von hinten nach vorn (Positionen davor bleiben gueltig)
        for p in sorted(weg, key=lambda p: (id(p["liste"]), -p["pos"])):
            del p["liste"][p["pos"]]
        return {"n": len(weg)}
    try:
        return raum_seiten._aendern(uid, uid, pid, origin, fn, keep_version=True).get("n", 0)
    except raum_seiten.Fehler as ex:
        print(f"raum-aufraeumen: Seite {pid}: nichts entfernt ({ex.art}) - Punkte stehen jetzt doppelt", flush=True)
        return 0


# --- Lauf --------------------------------------------------------------------------------------------------------------
def seite(uid, pid, did, devs, now, tag):
    """Eine Seite aufraeumen -> Ergebnis (Text oder Anzahl entfernter Punkte)."""
    with _db() as c:
        if _kv(c, uid, merker_key(pid)) == tag:
            return "schon"
        q = raum_seiten.quelle(c, Access(c, uid), pid)
        if q is None:
            return "nicht_verfuegbar"
        owner, _role, titel, _icon, gesperrt = q
        if owner != uid:
            return "geteilt"
        if gesperrt:
            return "gesperrt"
    seit = abgehakt_seit(pid, devs, now)
    if seit is None:
        return "unbeobachtet"                            # 3063: vor dem Laden der Seite (Takt jede Minute, kein Lesen umsonst)
    with _db() as c:
        blocks, _rev, _ = raum_seiten.laden(c, owner, pid)
    plan = planen(pid, blocks, seit, now)
    if not plan:
        _kv_setzen(uid, merker_key(pid), tag)
        return 0
    origin = f"raum:{did}"
    aid, listen = sichern(uid, pid, titel, plan, origin, datetime.fromisoformat(tag).date())
    _kv_setzen(uid, merker_key(pid), tag)               # ab hier nie ein zweites Sichern am selben Tag
    if aid is None:
        return "ablage_fehler"
    try:
        gesichert = _in_ablage(aid, set(listen), uid)
    except raum_seiten.Fehler:
        return "ablage_fehler"
    n = entfernen(uid, pid, plan, gesichert, origin)
    print(f"raum-aufraeumen: Seite {pid}: {n} von {len(plan)} Punkt(en) nach Ablage {aid} verschoben", flush=True)
    return n


def _lauf(now):
    with _db() as c:
        rows = c.execute("SELECT id, uid, einstellungen FROM raum_device WHERE NOT gesperrt "
                         "AND jsonb_typeof(einstellungen->'aufraeumen') = 'array' "
                         "AND jsonb_array_length(einstellungen->'aufraeumen') > 0 ORDER BY id").fetchall()
    ziele = {}                                            # uid -> {seite: display (Herkunft)}
    for did, uid, e in rows:
        e = e if isinstance(e, dict) else _json_load(e, {}) or {}
        for pid in raum_daten.freigaben({"einstellungen": e})["aufraeumen"]:
            ziele.setdefault(uid, {}).setdefault(pid, did)
    out = {}
    for uid, seiten in ziele.items():
        try:
            with _db() as c:
                tz = tasksrc._acct_tz(c, uid, tasksrc.digest_cfg(c, uid))
                devs = geraete(c, uid)
        except Exception as ex:  # noqa: BLE001 - ein Konto haelt die anderen nicht auf
            _log_selten(("konto", uid), f"raum-aufraeumen: Konto: {type(ex).__name__}")
            continue
        loc = datetime.fromtimestamp(now, tz)
        if loc.hour < raum_seiten.AUFRAEUMEN_UHR:
            continue
        tag = loc.date().isoformat()
        for pid, did in seiten.items():
            try:
                out[pid] = seite(uid, pid, did, devs, now, tag)
            except Exception as ex:  # noqa: BLE001 - eine Seite haelt die anderen nicht auf (nur Typ ins Log)
                _log_selten(("seite", pid, type(ex).__name__), f"raum-aufraeumen: Seite {pid}: {type(ex).__name__}")
                out[pid] = "fehler"
    return out


def lauf(now=None):
    """Ein Takt: alle markierten Seiten pruefen -> {seite: Ergebnis}, oder None (ein anderer Lauf ist gerade dran)."""
    now = time.time() if now is None else now
    lc = psycopg.connect(db.DATABASE_URL, autocommit=True, connect_timeout=CONNECT_TIMEOUT_S)
    try:
        if not lc.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_ID,)).fetchone()[0]:
            return None
        try:
            return _lauf(now)
        finally:
            lc.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))
    finally:
        lc.close()


def _takt():
    if os.environ.get("SAGA_RAUM_AUFRAEUMEN", "1") != "0":
        lauf()


def register():
    """Am Takt von saga.tasksrc anmelden (app.py, Lebenszyklus; mehrfach aufgerufen nur einmal)."""
    if _takt not in tasksrc.TAKT:
        tasksrc.TAKT.append(_takt)
