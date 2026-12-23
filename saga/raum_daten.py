"""Raumdisplay: Daten-Endpunkte (Bugs-DB 2959, Plan "Raumdisplay Stufe 1" Abschnitte 1.5 und 3).

Freigaben je Display in raum_device.einstellungen (JSONB, andere Schluessel bleiben unberuehrt):
  {"listen": [<db-id>, ...], "seiten": [<seiten-id>, ...], "kalender": ["<zugang>-<kennung>", ...]}
  - listen: Saga-Datenbanken als Aufgabenquelle (saga.tasksrc, Zuordnung von Text = Titel und Erledigt). Nur
    Datenbanken mit Zuordnung, auf die der Besitzer beim Speichern Zugriff hat (eigene oder geteilte, ab 'view').
  - seiten (3044): Checklisten-Seiten (saga.raum_seiten: nur die Seite selbst, Schreibrecht noetig, nie in einem
    Gedaechtnis). Fuer das Display sind sie Listen wie die Datenbanken: im Zustand unter "listen" (nach den Datenbanken,
    mit art "seite" und zusaetzlich "gruppen" je Ueberschrift; "eintraege" bleibt die flache Liste fuer aeltere Displays),
    dieselben Endpunkte /liste/{id}/eintrag|abhaken und /rueckgaengig. Eintrag-IDs sind Kennungen der Punkte
    (raum_seiten._kennung). Ein Punkt, den es im frischen Stand der Seite nicht mehr gibt -> 409 raum_konflikt.
  - aufraeumen (3060): Teilmenge von seiten (nur eigene Seiten) - abgehakte Punkte wandern morgens in die Ablage
    (saga.raum_aufraeumen). seiten ohne aufraeumen im PUT kuerzt aufraeumen auf die neuen seiten.
  - kalender: Kalender der CalDAV-Zugaenge des Besitzers, Kennung wie saga.api_calendar (_cal_key: Zugang + Hash der
    Kalender-Adresse - die Adresse selbst steht nicht darin).
  Schreiben nur ueber die Einstellungen des Besitzers (Sitzung + X-Saga, /api/settings/raum/{id}/freigaben); das
  Zusammenfuehren mit anderen Schluesseln macht Postgres in EINER Anweisung (jsonb ||).

Rechte bei JEDER Display-Anfrage: Freigabe des Displays UND das aktuelle Recht des Besitzers (sharing.Access ueber
tasksrc._db_row): Lesen ab 'view', Eintrag/Abhaken/Rueckgaengig ab 'edit'. Entzieht jemand dem Besitzer eine geteilte
Liste, verliert das Display sie sofort (Zustand ohne die Liste, Schreiben 403 raum_entzogen). Antworten:
  - Liste nicht freigegeben, ist aber eine Aufgabenquelle mit Zugriff des Besitzers -> 403 raum_nicht_freigegeben
  - freigegeben, Besitzer hat keinen Zugriff mehr (bzw. keine Aufgabenquelle mehr, Papierkorb, archiviert) -> 403
    raum_entzogen
  - freigegeben, Besitzer darf nur lesen -> 403 raum_nur_lesen (Schreiben)
  - sonst nicht freigegeben (fremde/unbekannte ID, andere Seite oder Datenbank ohne Zuordnung des Besitzers), Eintrag
    nicht in dieser Liste -> 404 raum_nicht_gefunden (byte-gleiche Antwort fuer "gibt es nicht", "fremd" und "andere Seite")
Schreiben laeuft ueber die vorhandenen Wege (tasksrc.add_row / patch_row -> pages.note_create/_note_update: Versionen,
Live-Kanal, Webhooks, row_done) mit dem Besitzer als Handelndem; Herkunft "raum:<id>" (kein Client hat sie - alle
Tabs/Geraete des Besitzers bekommen die Aenderung live).

Rueckgaengig: Eintrag/Abhaken liefern ein Token (60 s, einmal, nur fuer dasselbe Display). Saga laeuft in EINEM
Prozess (run.py: Hauptseite und Admin-Bereich in einem Prozess, docker/entrypoint.sh startet ihn einmal) - die Tokens
liegen daher im Arbeitsspeicher (ein Neustart verwirft sie, nach 60 s waeren sie ohnehin weg). Vor dem Zuruecknehmen
gelten Freigabe und Recht erneut; wurde der Eintrag inzwischen geaendert -> 409 raum_konflikt (nie still
ueberschreiben). Neuer Eintrag: eigene Datenbank -> Papierkorb (pages.note_trash); geteilte Datenbank mit 'edit' -> genau diese
unveraenderte Zeile in den Papierkorb des Eigentuemers (pages.note_trash_raum_zeile, enge Ausnahme nur hierfuer; das
Web-note_trash bleibt dem Eigentuemer vorbehalten), nur wenn die Zeile aktive Unterseiten hat: als erledigt markieren.

Kalender nur lesen (Stufe 1), Termine der naechsten 7 Tage ueber saga.calendars._cal_collect (Zwischenspeicher je
Kalender und Zeitraum, 90 s frisch, bis 30 Min. sofort mit Nachladen im Hintergrund) - dazu hier ein kleiner Speicher
je Besitzer/Kalenderauswahl (KAL_CACHE_S), damit Displays, die alle 30 s fragen, CalDAV nicht treiben, auch wenn ein
Kalender gerade nicht antwortet. Fehler eines Kalenders kippen den Zustand nicht (Kalender "erreichbar": false).

Datenschutz: keine Listentexte, Termine oder Tokens in Logs (Fehler nur mit Typ). Rate-Limit je Display fuer
schreibende Aufrufe (RATE_N je Minute, RATE_H je Stunde; Schutz gegen Schleifen) -> 429 raum_zu_viele; eigenes
Lese-Limit fuer /zustand (LESEN_N je Minute, 429 mit Retry-After), Lesen zaehlt beim Schreib-Limit nicht mit."""
import contextlib
import json
import re
import secrets
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from db import clean_line, connect as _db
from saga import memory, raum_seiten, tasksrc
from saga.core import TZ, _api_guard, _bad, _body, _json_load, t
from saga.raum import Abgelehnt, freigaben_geaendert, raum_device
from saga.sharing import RANK, Access

router = APIRouter()

LISTEN_MAX, KAL_MAX = 10, 10         # Freigaben je Display
SEITEN_MAX = 10                      # Checklisten-Seiten je Display (3044)
EINTRAEGE_MAX = 50                   # offene Eintraege je Liste im Zustand (darueber: "mehr": true)
TEXT_MAX = 200                       # Eintrag: Zeichen (laenger -> 400, nicht still kuerzen)
TITEL_MAX = 120                      # Termin-/Listentitel in der Antwort
TERMINE_MAX = 40
TAGE = 7
KAL_CACHE_S = 60                     # Termine je Besitzer/Kalenderauswahl (auch Fehler) so lange wiederverwenden
KAL_CACHE_MAX = 200
UNDO_S = 60
UNDO_MAX = 2000
RATE_N, RATE_S = 60, 60.0            # schreibende Aufrufe je Display (eine Minute) ...
RATE_H, RATE_HS = 600, 3600.0       # ... und je Stunde (Schleife, die knapp unter der Minutengrenze bleibt)
LESEN_N, LESEN_S = 30, 60.0          # GET /zustand je Display (das Display fragt alle 30 s; eigenes Limit)
AUSWAHL_MAX = 200                    # moegliche Listen in der Auswahl
SEITEN_KANDIDATEN = 300              # Checklisten-Seiten: so viele Kandidaten je Konto pruefen (Inhalt lesen)

CODE_NICHT_FREIGEGEBEN = "raum_nicht_freigegeben"
CODE_ENTZOGEN = "raum_entzogen"
CODE_NUR_LESEN = "raum_nur_lesen"
CODE_NICHT_GEFUNDEN = "raum_nicht_gefunden"
CODE_TEXT = "raum_text"
DOPPEL_SUCHE = 500                    # offene Zeilen, die "steht schon drauf" je Hinzufuegen durchsucht (Datenbank-Listen)
CODE_ABGELAUFEN = "raum_rueckgaengig_abgelaufen"
CODE_KONFLIKT = "raum_konflikt"
CODE_ZU_VIELE = "raum_zu_viele"
CODE_FREIGABE = "raum_freigabe_ungueltig"
CODE_VOLL = "raum_seite_voll"         # Checklisten-Seite mit raum_seiten.PUNKTE_MAX Punkten (3044)
_NO_STORE = {"Cache-Control": "no-store"}


def _origin(dev):
    return f"raum:{dev['id']}"


def _nicht_gefunden():
    return Abgelehnt(404, CODE_NICHT_GEFUNDEN, "not found")


# --- Freigaben lesen -----------------------------------------------------------------------------------------------
def _ints(v, n=LISTEN_MAX):
    """Gespeicherte Listen-/Seiten-IDs (nur positive Ganzzahlen, ohne Doppelte, hoechstens n)."""
    out = []
    for x in v if isinstance(v, list) else []:
        if isinstance(x, int) and not isinstance(x, bool) and 0 < x < 2 ** 63 and x not in out:
            out.append(x)
    return out[:n]


def _keys(v):
    out = []
    for x in v if isinstance(v, list) else []:
        if isinstance(x, str) and 0 < len(x) <= 40 and x not in out:
            out.append(x)
    return out[:KAL_MAX]


def freigaben(dev):
    """aufraeumen (3060): Checklisten-Seiten, deren abgehakte Punkte saga.raum_aufraeumen morgens in die Ablage verschiebt -
    nur, solange sie auch unter seiten freigegeben sind."""
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    seiten = _ints(e.get("seiten"), SEITEN_MAX)
    return {"listen": _ints(e.get("listen")), "seiten": seiten, "kalender": _keys(e.get("kalender")),
            "aufraeumen": [i for i in _ints(e.get("aufraeumen"), SEITEN_MAX) if i in seiten]}


# --- Listen ----------------------------------------------------------------------------------------------------------
_GEDAECHTNIS_FELDER = ("inhalt", "wichtigkeit", "valenz", "erregung")


def gedaechtnis(c, owner, db_id, schema):
    """Ist diese Datenbank ein Gedaechtnis (nie fuer ein Display freigebbar, auch wenn sie als Aufgabenquelle taugt)?
    Ja, wenn irgendein Konto sie als memory.db gebunden hat oder sie unter einer als memory.core/memory.db gebundenen Seite
    liegt (beliebig tief; nicht nur beim Besitzer des Displays: eine geteilte Gedaechtnis-Datenbank ist es fuer den
    Empfaenger genauso) oder wenn ihre Spalten die eines Gedaechtnisses sind
    (Inhalt, Wichtigkeit, Valenz, Erregung mit den Standardnamen oder der Zuordnung ihres Besitzers) - dann auch ohne Bindung
    (z. B. ein eingespielter Sicherungsstand)."""
    # eine gebundene Seite (memory.core) oder Datenbank (memory.db) ist es selbst oder jeder Nachfahre unter ihr (z. B. die
    # Datenbank "Kern-Aenderungen" unter der Ich-Kern-Seite): von db_id aufwaerts, hoechstens UP_MAX Ebenen (eine Abfrage;
    # dieselbe Pruefung gilt fuer Checklisten-Seiten, raum_seiten.unter_gedaechtnis)
    if raum_seiten.unter_gedaechtnis(c, db_id):
        return True
    for mp in (memory.DEFAULT_MAP, memory.binding(owner, c)["map"]):
        cols, _ = memory.columns(schema, mp)
        if all(cols.get(f) is not None for f in _GEDAECHTNIS_FELDER):
            return True
    return False


def _quelle(c, acc, db_id):
    """-> (eigentuemer, rolle, titel, icon, Mapping) einer aktiven Aufgabenquelle, auf die acc Zugriff hat, sonst None.
    Gedaechtnis-Datenbanken sind nie eine Quelle fuer Displays (Auswahl, Speichern, jede Display-Anfrage)."""
    d = tasksrc._db_row(c, acc, db_id)
    if d is None:
        return None
    owner, role, title, icon, schema, active = d
    tm = tasksrc.task_map(schema)
    if not tm or not active or gedaechtnis(c, owner, db_id, schema):
        return None
    return owner, role, title, icon, tasksrc.Mapping(schema, tm)


def _liste(c, dev, lid, schreiben):
    """Freigabe des Displays + aktuelles Recht des Besitzers -> (eigentuemer, rolle, Mapping) oder Abgelehnt."""
    acc = Access(c, dev["uid"])
    if lid not in freigaben(dev)["listen"]:
        # 403 nur fuer Listen, die der Besitzer freigeben koennte (Aufgabenquelle mit Zugriff); jede andere Seite - auch
        # eine, auf die er Zugriff hat - antwortet wie fremd/unbekannt (kein Orakel ueber seine Seiten); auch eine nicht
        # freigegebene Checklisten-Seite (3044): 404 wie unbekannt
        if _quelle(c, acc, lid) is not None:
            raise Abgelehnt(403, CODE_NICHT_FREIGEGEBEN, t("Diese Liste ist für dieses Raumdisplay nicht freigegeben."))
        raise _nicht_gefunden()
    q = _quelle(c, acc, lid)
    if q is None:
        raise Abgelehnt(403, CODE_ENTZOGEN, t("Diese Liste steht dem Raumdisplay nicht mehr zur Verfügung."))
    owner, role, _, _, m = q
    if schreiben and RANK.get(role, 0) < RANK["edit"]:
        raise Abgelehnt(403, CODE_NUR_LESEN, t("Diese Liste darf das Raumdisplay nur lesen."))
    return owner, role, m


def _offen(c, owner, db_id, m, n):
    """Bis zu n offene Zeilen (id, titel) in der Reihenfolge der Datenbank - Erledigt in Postgres ausgewertet; Zeilen
    mit kaputtem JSON: dann der gewohnte Weg ueber tasksrc._rows."""
    base = ("SELECT id, title FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND archived IS NULL "
            "AND is_template=0 AND ")
    if m.kind == "checkbox":
        done, args = "COALESCE(props::jsonb -> ?, 'null'::jsonb) <> 'true'::jsonb", [m.dp["id"]]
    else:
        done, args = "COALESCE(props::jsonb ->> ?, '') <> ALL(?)", [m.dp["id"], list(m.done_ids)]
    try:
        with c.savepoint():
            return c.execute(base + done + " ORDER BY sort NULLS FIRST, created, id LIMIT ?", (owner, db_id, *args, n)).fetchall()
    except Exception:  # noqa: BLE001 - Eigenschaften ohne gueltiges JSON
        out = []
        for rid, title, raw, _ in tasksrc._rows(c, owner, db_id, m, "all", owner):
            pv = raw if isinstance(raw, dict) else _json_load(raw, {})
            if isinstance(pv, dict) and not m.is_done(pv):
                out.append((rid, title))
                if len(out) >= n:
                    break
        return out


def _luecke_ab(dev, pid, owner, c=None):
    """3063: Hatte das Display eine Luecke (einstellungen["luecke_seit"] = letztes Lebenszeichen davor, von raum.gesehen
    gemerkt) und wurde die Seite seither geaendert? -> Aenderungszeit der Seite (note.updated), sonst None. Mehr als die
    Seitenzeit gibt es nicht (kein Zeitstempel je Punkt); das verschiebt nur spaeter, nie frueher."""
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    vorher = e.get("luecke_seit")
    if isinstance(vorher, bool) or not isinstance(vorher, (int, float)) or owner is None:
        return None
    with _db() if c is None else contextlib.nullcontext(c) as c:
        r = c.execute("SELECT updated FROM note WHERE id=? AND uid=?", (pid, owner)).fetchone()
    return r[0] if r and isinstance(r[0], (int, float)) and r[0] > vorher else None


def _erledigt(dev, pid, alle, freigegeben, owner=None, c=None):
    """Abgehakte Punkte einer Seite, die das Display noch zeigt (raum_seiten, Nachtrag 3044): nie in "eintraege"/"gruppen"
    (aeltere Displays zeigen jeden Eintrag dort als offen), sondern in "erledigt" mit Restzeit. Der Zeitpunkt wird
    beobachtet und nur bei einer Aenderung gespeichert."""
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    jetzt = time.time()
    ids = [p["id"] for p in alle if p["erledigt"]]
    alt = raum_seiten.seit_lesen(e, pid)
    luecke = _luecke_ab(dev, pid, owner, c) if alt else None
    seit = raum_seiten.seit_abgleich(alt, ids, jetzt, luecke)
    stale = isinstance(e.get("erledigt_seit"), dict) and any(k not in {str(i) for i in freigegeben} for k in e["erledigt_seit"])
    # 3060: Beginn der Beobachtung fehlt (erster Blick oder Stand vor 3060) -> mit schreiben (raum_aufraeumen braucht ihn)
    beob = raum_seiten.beob_lesen(e, pid)
    if seit != alt or stale or beob is None or (luecke is not None and beob < luecke):
        seit = raum_seiten.seit_speichern(dev["id"], pid, ids, jetzt, freigegeben, luecke, c)
    return raum_seiten.erledigt_sichtbar(alle, seit, raum_seiten.erledigt_min(e), jetzt)


def _listen_zustand(dev):
    out = []
    with _db() as c:
        acc = Access(c, dev["uid"])
        for lid in freigaben(dev)["listen"]:
            q = _quelle(c, acc, lid)
            if q is None:                       # entzogen, keine Aufgabenquelle mehr, Papierkorb: nicht zeigen
                continue
            owner, role, title, icon, m = q
            rows = _offen(c, owner, lid, m, EINTRAEGE_MAX + 1)
            out.append({"id": lid, "titel": (title or "").strip()[:TITEL_MAX] or t("Unbenannt"), "icon": icon or "",
                        "bearbeiten": RANK.get(role, 0) >= RANK["edit"],
                        "eintraege": [{"id": r[0], "text": (r[1] or "").strip()[:TEXT_MAX] or t("Unbenannt")}
                                      for r in rows[:EINTRAEGE_MAX]],
                        "mehr": len(rows) > EINTRAEGE_MAX})
        fr = freigaben(dev)
        gezeigt = set()                         # Seiten mit gueltigem erledigt_seit-Eintrag (Nachtrag 3044)
        for pid in fr["seiten"]:
            try:
                q = raum_seiten.quelle(c, acc, pid)
                if q is None:                   # entzogen, nur noch lesen, Papierkorb, Gedaechtnis: nicht zeigen
                    continue
                owner, _, title, icon, gesperrt = q
                alle, rev = raum_seiten.alle(c, owner, pid)
                ps = [p for p in alle if not p["erledigt"]]
            except raum_seiten.Fehler:
                continue
            except Exception as ex:  # noqa: BLE001 - eine kaputte Seite kippt den Zustand nicht (nur Typ ins Log)
                print(f"raum: Seite im Zustand {type(ex).__name__}", flush=True)
                continue
            try:
                erl = _erledigt(dev, pid, alle, fr["seiten"], owner, c)
                gezeigt.add(str(pid))
            except Exception as ex:  # noqa: BLE001 - die Anzeige erledigter Punkte kippt die offenen Punkte nicht
                print(f"raum: erledigt im Zustand {type(ex).__name__}", flush=True)
                erl = []
            vorn = ps[:EINTRAEGE_MAX]
            sichtbar = {p["id"] for p in vorn} | {x["id"] for x in erl}
            out.append({"id": pid, "erledigt": erl, "art": "seite",
                        "rubriken_folge": raum_seiten.rubriken_folge([p for p in alle if p["id"] in sichtbar]), "titel": (title or "").strip()[:TITEL_MAX] or t("Unbenannt"), "icon": icon or "",
                        "bearbeiten": not gesperrt,
                        "eintraege": [{"id": p["id"], "text": p["text"]} for p in vorn],
                        "gruppen": raum_seiten.gruppen(vorn), "mehr": len(ps) > EINTRAEGE_MAX, "rev": rev})
    # Eintraege von Seiten, die gerade nicht gezeigt werden (Freigabe entfernt - auch die letzte -, Papierkorb, Recht
    # entzogen, unlesbar), vergessen: sonst kaemen beim spaeteren Wiederauftauchen alle inzwischen abgehakten Punkte als
    # "gerade erledigt" (Schwall). Ohne Eintrag gilt wieder der erste Blick (alles 0 = ausgeblendet).
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    if e.get("luecke_seit") is not None:     # 3063: jede gezeigte Seite ist abgeglichen, die uebrigen werden unten vergessen
        try:
            raum_seiten.luecke_loeschen(dev["id"])
        except Exception as ex:  # noqa: BLE001
            print(f"raum: Luecke {type(ex).__name__}", flush=True)
    weg = [k for k in (e.get("erledigt_seit") or {}) if k not in gezeigt] if isinstance(e.get("erledigt_seit"), dict) else []
    if isinstance(e.get("erledigt_beob"), dict):  # 3060: Beginn der Beobachtung faellt mit dem Eintrag weg
        weg += [k for k in e["erledigt_beob"] if k not in gezeigt and k not in weg]
    if weg:
        try:
            raum_seiten.seit_vergessen(dev["id"], weg)
        except Exception as ex:  # noqa: BLE001
            print(f"raum: erledigt vergessen {type(ex).__name__}", flush=True)
    return out


def _text(v):
    if not isinstance(v, str):
        raise Abgelehnt(400, CODE_TEXT, t("leere Aufgabe"))
    s = re.sub(r"\s+", " ", clean_line(v)).strip()
    if not s:
        raise Abgelehnt(400, CODE_TEXT, t("leere Aufgabe"))
    if len(s) > TEXT_MAX:
        raise Abgelehnt(400, CODE_TEXT, t("Text zu lang"))
    return s


def _zeile(c, owner, lid, rid):
    """Aktive Zeile rid der Liste lid -> (props, titel) oder None."""
    if isinstance(rid, bool) or not isinstance(rid, int) or not 0 < rid < 2 ** 63:
        return None
    r = c.execute("SELECT props, title FROM note WHERE id=? AND uid=? AND parent_id=? AND deleted_at IS NULL "
                  "AND archived IS NULL AND is_template=0", (rid, owner, lid)).fetchone()
    return (_json_load(r[0], {}), r[1] or "") if r else None


def _ok_or(res):
    """Antwort der vorhandenen Wege: 200 -> Inhalt, sonst die Antwort selbst (Rechte/Fehler wie im Web)."""
    if getattr(res, "status_code", 500) != 200:
        return None, res
    return json.loads(res.body), None


# --- Checklisten-Seiten (3044, saga.raum_seiten) --------------------------------------------------------------------
def ist_seite(dev, lid):
    return lid in freigaben(dev)["seiten"]


def _seite(c, dev, pid, schreiben):
    """Freigabe des Displays + aktuelles Recht (Schreibrecht, sonst ist die Seite entzogen) -> (eigentuemer, titel)."""
    if pid not in freigaben(dev)["seiten"]:
        raise _nicht_gefunden()
    q = raum_seiten.quelle(c, Access(c, dev["uid"]), pid)
    if q is None:
        raise Abgelehnt(403, CODE_ENTZOGEN, t("Diese Liste steht dem Raumdisplay nicht mehr zur Verfügung."))
    if schreiben and q[4]:
        raise Abgelehnt(403, CODE_NUR_LESEN, t("Diese Liste darf das Raumdisplay nur lesen."))
    return q[0], q[2]


def _seite_fehler(ex):
    if ex.art == "nur_lesen":
        return Abgelehnt(403, CODE_NUR_LESEN, t("Diese Liste darf das Raumdisplay nur lesen."))
    if ex.art == "entzogen":
        return Abgelehnt(403, CODE_ENTZOGEN, t("Diese Liste steht dem Raumdisplay nicht mehr zur Verfügung."))
    if ex.art == "voll":
        return Abgelehnt(400, CODE_VOLL, t("Diese Liste ist voll."))
    return Abgelehnt(409, CODE_KONFLIKT, t("Die Liste wurde inzwischen geändert – bitte noch einmal versuchen."))


def offene(c, dev, lid, schreiben, n):
    """Offene Eintraege einer freigegebenen Liste (Datenbank oder Checklisten-Seite) -> [(id, text, rubrik)] (rubrik
    None bei Datenbanken) oder Abgelehnt - fuer raum_ki (Vorlesen, Abhaken per Text)."""
    if ist_seite(dev, lid):
        owner, _ = _seite(c, dev, lid, schreiben)
        try:
            ps, _ = raum_seiten.offen(c, owner, lid)
        except raum_seiten.Fehler as ex:
            raise _seite_fehler(ex) from None
        return [(p["id"], p["text"], p["rubrik"]) for p in ps[:n]]
    owner, _, m = _liste(c, dev, lid, schreiben)
    return [(r[0], r[1], None) for r in _offen(c, owner, lid, m, n)]


def _rubrik(v):
    return re.sub(r"\s+", " ", clean_line(v)).strip()[:raum_seiten.RUBRIK_MAX] if isinstance(v, str) else ""


def seite_eintrag(dev, pid, b):
    text = _text(b.get("text"))
    with _db() as c:
        owner, _ = _seite(c, dev, pid, True)
    try:
        r = raum_seiten.hinzufuegen(dev["uid"], owner, pid, text, _rubrik(b.get("rubrik")), _origin(dev))
    except raum_seiten.Fehler as ex:
        raise _seite_fehler(ex) from None
    st = r.get("status", "neu")
    out = {"ok": True, "eintrag": {"id": r["id"], "text": r["text"]}, "rubrik": r["rubrik"], "status": st}
    if st == "vorhanden":                        # steht schon offen drauf: nichts geschrieben, nichts zurueckzunehmen
        return JSONResponse(dict(out, rueckgaengig=None), headers=_NO_STORE)
    if st == "wieder":                           # war abgehakt: wieder aufgehakt; Rueckgaengig hakt wieder ab
        try:
            raum_seiten.seit_entfernen(dev["id"], pid, r["id"])
        except Exception as ex:  # noqa: BLE001 - Aufhaken gelang; /zustand raeumt den Eintrag spaetestens beim naechsten Blick
            print(f"raum: Zeitpunkt entfernen {type(ex).__name__}", flush=True)
        tok = _undo_put(dev, {"art": "seite_aufhaken", "liste": pid, "kennung": r["id"]})
        return JSONResponse(dict(out, rueckgaengig=tok, gueltig=UNDO_S), headers=_NO_STORE)
    tok = _undo_put(dev, {"art": "seite_eintrag", "liste": pid, "kennung": r["id"], "block": r["block"],
                          "neu_block": r["neu_block"], "neu_kopf": r["neu_kopf"]})
    return JSONResponse(dict(out, rueckgaengig=tok, gueltig=UNDO_S), headers=_NO_STORE)


def seite_abhaken(dev, pid, b):
    rid = b.get("eintrag")
    with _db() as c:
        owner, _ = _seite(c, dev, pid, True)
    if isinstance(rid, bool) or not isinstance(rid, int) or not 0 < rid < 2 ** 63:
        raise _nicht_gefunden()
    try:
        r = raum_seiten.haken(dev["uid"], owner, pid, rid, True, _origin(dev))
    except raum_seiten.Fehler as ex:
        raise _seite_fehler(ex) from None
    if r.get("schon"):
        return JSONResponse({"ok": True, "schon_erledigt": True, "rueckgaengig": None}, headers=_NO_STORE)
    try:
        raum_seiten.haken_gemerkt(dev["id"], pid, rid, time.time())    # genauer Zeitpunkt fuer "erledigt" (Nachtrag 3044)
    except Exception as ex:  # noqa: BLE001 - Abhaken gelang; sonst beobachtet /zustand den Punkt spaeter
        print(f"raum: Zeitpunkt merken {type(ex).__name__}", flush=True)
    tok = _undo_put(dev, {"art": "seite_abhaken", "liste": pid, "kennung": rid})
    return JSONResponse({"ok": True, "rueckgaengig": tok, "gueltig": UNDO_S}, headers=_NO_STORE)


def seite_oeffnen(dev, pid, b):
    """Abgehakten Punkt am Display wieder aufhaken (Tipp auf den durchgestrichenen Punkt): sofort wieder offen."""
    rid = b.get("eintrag")
    with _db() as c:
        owner, _ = _seite(c, dev, pid, True)
    if isinstance(rid, bool) or not isinstance(rid, int) or not 0 < rid < 2 ** 63:
        raise _nicht_gefunden()
    try:
        r = raum_seiten.haken(dev["uid"], owner, pid, rid, False, _origin(dev))
    except raum_seiten.Fehler as ex:
        raise _seite_fehler(ex) from None
    return JSONResponse({"ok": True, "schon_offen": bool(r.get("schon"))}, headers=_NO_STORE)


def oeffnen(dev, lid, b):
    if not ist_seite(dev, lid):
        raise _nicht_gefunden()
    return seite_oeffnen(dev, lid, b)


def _seite_zurueck(dev, a):
    pid = a["liste"]
    with _db() as c:
        if not ist_seite(dev, pid):             # Freigabe inzwischen entfernt
            raise Abgelehnt(403, CODE_ENTZOGEN, t("Diese Liste steht dem Raumdisplay nicht mehr zur Verfügung."))
        owner, _ = _seite(c, dev, pid, True)
    try:
        if a["art"] == "seite_abhaken":
            raum_seiten.haken(dev["uid"], owner, pid, a["kennung"], False, _origin(dev), streng=True)
            wirkung = "wieder_offen"
        elif a["art"] == "seite_aufhaken":      # Rueckgaengig zu "wieder auf der Liste": den Punkt wieder abhaken
            raum_seiten.haken(dev["uid"], owner, pid, a["kennung"], True, _origin(dev), streng=True)
            try:
                raum_seiten.haken_gemerkt(dev["id"], pid, a["kennung"], time.time())
            except Exception as ex:  # noqa: BLE001
                print(f"raum: Zeitpunkt merken {type(ex).__name__}", flush=True)
            wirkung = "abgehakt"
        else:
            raum_seiten.entfernen(dev["uid"], owner, pid, a, _origin(dev))
            wirkung = "entfernt"
    except raum_seiten.Fehler as ex:
        if ex.art == "konflikt":
            raise Abgelehnt(409, CODE_KONFLIKT, t("Der Eintrag wurde inzwischen geändert – Rückgängig ist nicht mehr möglich.")) from None
        raise _seite_fehler(ex) from None
    return JSONResponse({"ok": True, "wirkung": wirkung}, headers=_NO_STORE)


def eintrag(dev, lid, b):
    if ist_seite(dev, lid):
        return seite_eintrag(dev, lid, b)
    text = _text(b.get("text"))
    with _db() as c:
        owner, _, m = _liste(c, dev, lid, True)
        da = next((r for r in _offen(c, owner, lid, m, DOPPEL_SUCHE)
                   if raum_seiten.gleich(text, r[1] or "")), None)
    if da is not None:                           # steht schon offen drauf (3044): nichts anlegen
        return JSONResponse({"ok": True, "eintrag": {"id": da[0], "text": (da[1] or "").strip()}, "status": "vorhanden",
                             "rueckgaengig": None}, headers=_NO_STORE)
    d, err = _ok_or(tasksrc.add_row(dev["uid"], lid, {"text": text}, _origin(dev)))
    if err is not None:
        return err
    rid = d["id"]
    with _db() as c:                             # Stand direkt nach dem Anlegen: Rueckgaengig nur, wenn seitdem unveraendert
        st = c.execute("SELECT rev, props_rev FROM note WHERE id=?", (rid,)).fetchone()
    tok = _undo_put(dev, {"art": "eintrag", "liste": lid, "eintrag": rid, "text": text, "stand": list(st) if st else None})
    return JSONResponse({"ok": True, "eintrag": {"id": rid, "text": text}, "status": "neu", "rueckgaengig": tok, "gueltig": UNDO_S},
                        headers=_NO_STORE)


def abhaken(dev, lid, b):
    if ist_seite(dev, lid):
        return seite_abhaken(dev, lid, b)
    rid = b.get("eintrag")
    with _db() as c:
        owner, _, m = _liste(c, dev, lid, True)
        z = _zeile(c, owner, lid, rid)
    if z is None:
        raise _nicht_gefunden()
    if m.is_done(z[0]):                         # schon erledigt (Doppel-Tipp): nichts zu tun, nichts zurueckzunehmen
        return JSONResponse({"ok": True, "schon_erledigt": True, "rueckgaengig": None}, headers=_NO_STORE)
    d, err = _ok_or(tasksrc.patch_row(dev["uid"], rid, {"done": True}, _origin(dev)))
    if err is not None:
        return err
    tok = _undo_put(dev, {"art": "abhaken", "liste": lid, "eintrag": rid, "prev": d.get("prev"), "wert": d.get("done_value")})
    return JSONResponse({"ok": True, "rueckgaengig": tok, "gueltig": UNDO_S}, headers=_NO_STORE)


# --- Rueckgaengig (Arbeitsspeicher: ein Prozess) -----------------------------------------------------------------
_undo = {}                                       # token -> (ablauf, display-id, uid, aktion)
_undo_lock = threading.Lock()


def _undo_put(dev, aktion):
    tok = "rg_" + secrets.token_urlsafe(18)
    now = time.time()
    with _undo_lock:
        for k in [k for k, v in _undo.items() if v[0] <= now]:
            del _undo[k]
        if len(_undo) >= UNDO_MAX:              # Notbremse: aelteste zuerst
            for k, _ in sorted(_undo.items(), key=lambda kv: kv[1][0])[:UNDO_MAX // 4]:
                del _undo[k]
        _undo[tok] = (now + UNDO_S, dev["id"], dev["uid"], aktion)
    return tok


def _undo_take(dev, tok):
    """Token einloesen (genau einmal, nur dasselbe Display, nur innerhalb UNDO_S) -> Aktion oder None. Ein fremdes
    Display verbraucht das Token nicht."""
    if not isinstance(tok, str) or not tok.startswith("rg_") or len(tok) > 64:
        return None
    with _undo_lock:
        v = _undo.get(tok)
        if v is None or v[1] != dev["id"] or v[2] != dev["uid"]:
            return None
        del _undo[tok]
    return v[3] if v[0] > time.time() else None


_zurueck_arten = {}


def rueckgaengig_art(art, fn):
    """2962: weitere Arten fuer Rueckgaengig anmelden - fn(dev, aktion) -> JSONResponse bzw. Abgelehnt (raum_ki: "ha",
    Gegen-Aktion in Home Assistant). Als Anmeldung, weil raum_ki dieses Modul importiert (keine zyklischen Importe)."""
    _zurueck_arten[art] = fn


def rueckgaengig(dev, b):
    a = _undo_take(dev, b.get("token"))
    if a is None:
        raise Abgelehnt(410, CODE_ABGELAUFEN, t("Rückgängig ist nicht mehr möglich."))
    if a["art"] in _zurueck_arten:
        return _zurueck_arten[a["art"]](dev, a)
    if a["art"].startswith("seite_"):
        return _seite_zurueck(dev, a)
    lid, rid = a["liste"], a["eintrag"]
    with _db() as c:
        owner, _, m = _liste(c, dev, lid, True)
        z = _zeile(c, owner, lid, rid)
    konflikt = Abgelehnt(409, CODE_KONFLIKT, t("Der Eintrag wurde inzwischen geändert – Rückgängig ist nicht mehr möglich."))
    if z is None:
        raise konflikt
    props, title = z
    if a["art"] == "abhaken":
        if props.get(m.dp["id"]) != a["wert"]:
            raise konflikt
        _, err = _ok_or(tasksrc.patch_row(dev["uid"], rid, {"done": False, "value": a.get("prev")}, _origin(dev)))
        wirkung = "wieder_offen"
    else:
        if title.strip() != a["text"] or m.is_done(props):
            raise konflikt
        if owner == dev["uid"]:
            from saga.pages import note_trash
            _, err = _ok_or(note_trash(dev["uid"], rid, _origin(dev)))
            wirkung = "entfernt"
        else:
            # fremde geteilte Liste (Bearbeitungsrecht eben geprueft): die selbst angelegte, unveraenderte Zeile darf das
            # Display innerhalb der 60 s wirklich loeschen (Papierkorb des Eigentuemers, wiederherstellbar). Nur diese eine
            # Zeile, kein allgemeiner Loeschweg. Rueckfall auf Abhaken nur, wenn das Loeschen aus anderem Grund nicht geht.
            from saga.pages import note_trash_raum_zeile
            res = note_trash_raum_zeile(dev["uid"], owner, lid, rid,
                                        lambda p, t_: t_.strip() == a["text"] and not m.is_done(p), _origin(dev),
                                        stand=a.get("stand") or [-1, -1])
            if res == "konflikt":
                raise konflikt
            if res == "ok":
                err, wirkung = None, "entfernt"
            else:
                _, err = _ok_or(tasksrc.patch_row(dev["uid"], rid, {"done": True}, _origin(dev)))
                wirkung = "abgehakt"
    if err is not None:
        return err
    return JSONResponse({"ok": True, "wirkung": wirkung}, headers=_NO_STORE)


# --- Rate-Limit (schreibende Aufrufe je Display) -------------------------------------------------------------------
_rate = {}
_rate_lock = threading.Lock()


def _bremse(dev):
    now = time.time()
    with _rate_lock:
        q = _rate.setdefault(dev["id"], deque())
        while q and q[0] <= now - RATE_HS:
            q.popleft()
        minute = sum(1 for x in reversed(q) if x > now - RATE_S) if len(q) >= RATE_N else len(q)
        if minute >= RATE_N or len(q) >= RATE_H:
            raise Abgelehnt(429, CODE_ZU_VIELE, t("Zu viele Anfragen – bitte kurz warten."))
        q.append(now)
        if len(_rate) > 5000:                   # verwaiste Displays (lange still) entfernen
            for k in [k for k, v in _rate.items() if not v or v[-1] <= now - RATE_HS]:
                _rate.pop(k, None)


_lesen = {}


def _lese_bremse(dev):
    """Lese-Limit fuer /zustand (getrennt vom Limit der schreibenden Aufrufe) -> 0 oder Sekunden bis zum naechsten Abruf."""
    now = time.time()
    with _rate_lock:
        q = _lesen.setdefault(dev["id"], deque())
        while q and q[0] <= now - LESEN_S:
            q.popleft()
        if len(q) >= LESEN_N:
            return max(1, int(q[0] + LESEN_S - now + 0.999))
        q.append(now)
        if len(_lesen) > 5000:
            for k in [k for k, v in _lesen.items() if not v or v[-1] <= now - LESEN_S]:
                _lesen.pop(k, None)
    return 0


# --- Kalender (nur lesen) ------------------------------------------------------------------------------------------
_kal_cache = {}                                  # (uid, kennungen, tag) -> (zeit, (termine, fehler))
_kal_lock = threading.Lock()


def _kalender_des(uid):
    """{kennung: (zugang, kalender, zugangsname)} aller Kalender der Zugaenge von uid (ohne Passwort)."""
    from saga import api_calendar
    out = {}
    for aid, label, cals in api_calendar._accounts(uid):
        for cal in cals:
            if isinstance(cal, dict) and cal.get("href"):
                out[api_calendar._cal_key(aid, cal["href"])] = (aid, cal, label)
    return out


def _sammeln(uid, want, today):
    from saga import calendars as C
    key = (uid, tuple(sorted(want)), today.isoformat())
    now = time.time()
    with _kal_lock:
        hit = _kal_cache.get(key)
    if hit and now - hit[0] < KAL_CACHE_S:
        return hit[1]
    only = {(aid, cal["href"]) for aid, cal, _ in want.values()}
    try:
        evs, errors = C._cal_collect(uid, today, today + timedelta(days=TAGE + 1), only=only)
    except Exception as ex:  # noqa: BLE001 - ein Kalender darf den Zustand nicht kippen
        print(f"raum: Kalender {type(ex).__name__}", flush=True)
        evs, errors = [], [{"account": aid, "error": "x"} for aid, _, _ in want.values()]
    with _kal_lock:
        if len(_kal_cache) >= KAL_CACHE_MAX:
            for k, _ in sorted(_kal_cache.items(), key=lambda kv: kv[1][0])[:KAL_CACHE_MAX // 4]:
                _kal_cache.pop(k, None)
        _kal_cache[key] = (now, (evs, errors))
    return evs, errors


def _kalender_zustand(dev):
    from saga import api_calendar
    keys = freigaben(dev)["kalender"]
    if not keys:
        return [], [], False
    alle = _kalender_des(dev["uid"])
    want = {k: alle[k] for k in keys if k in alle}     # Zugang entfernt / Kalender abgewaehlt: faellt still weg
    if not want:
        return [], [], False
    now = datetime.now(TZ)
    today = now.date()
    evs, errors = _sammeln(dev["uid"], want, today)
    kal = []
    for k, (aid, cal, _) in want.items():
        bad = any(e.get("account") == aid and (not e.get("calendar") or e.get("calendar") == cal.get("name")) for e in errors)
        kal.append({"id": k, "name": (cal.get("name") or "")[:TITEL_MAX], "farbe": cal.get("color") or "", "erreichbar": not bad})
    lo, hi = now, now + timedelta(days=TAGE)
    d0, d1 = today, today + timedelta(days=TAGE)
    out, mehr = [], False
    for e in evs:
        try:
            if e.get("allday"):
                s, en = date.fromisoformat(e["start"][:10]), date.fromisoformat(e["end"][:10])
                if not (s < d1 and en > d0):
                    continue
                start, ende = s.isoformat(), en.isoformat()
            else:
                s, en = datetime.fromisoformat(e["start"]).astimezone(TZ), datetime.fromisoformat(e["end"]).astimezone(TZ)
                if not (s < hi and en > lo):
                    continue
                start, ende = s.isoformat(), en.isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        if len(out) >= TERMINE_MAX:
            mehr = True
            break
        out.append({"titel": (e.get("summary") or "").strip()[:TITEL_MAX], "start": start, "ende": ende,
                    "ganztag": bool(e.get("allday")), "kalender": api_calendar._cal_key(e["account"], e["cal"])})
    return out, kal, mehr


_zusatz = []


def zustand_zusatz(fn):
    """fn(dev) -> dict mit weiteren Feldern fuer /zustand (Bugs-DB 3018: raum_einst traegt sprache und assistent ein).
    Als Anmeldung, weil raum_einst und raum_ki dieses Modul importieren (keine zyklischen Importe). dev["kann"] (2962):
    Faehigkeiten, die das Display mit ?kann=a,b angemeldet hat (frozenset, z. B. "ha")."""
    if fn not in _zusatz:
        _zusatz.append(fn)


KANN_MAX = 8


def _kann(v):
    """?kann=ha,nachlesen -> frozenset kurzer Namen (unbekannte stoeren nicht, Laenge begrenzt)."""
    teile = [x.strip() for x in (v if isinstance(v, str) else "")[:200].split(",")]
    return frozenset(x for x in teile[:KANN_MAX] if re.fullmatch(r"[a-z_]{1,20}", x))


def zustand(dev, kann=frozenset()):
    termine, kal, mehr = _kalender_zustand(dev)
    z = {"zeit": round(time.time(), 3), "zeitzone": str(getattr(TZ, "key", "UTC")),
         "heute": datetime.now(TZ).date().isoformat(),
         "termine": termine, "termine_mehr": mehr, "kalender": kal,
         "listen": _listen_zustand(dev),
         "ha_anzeigen": [], "aktionen": []}     # Home Assistant: nur mit ?kann=ha gefuellt (2962, saga.raum_ki)
    d = dict(dev, kann=kann)
    for fn in list(_zusatz):
        z.update(fn(d))
    return z


# --- Endpunkte fuer das Display (nur sgr_) -------------------------------------------------------------------------
@router.get("/api/raum/v1/zustand")
async def api_zustand(request: Request, dev: dict = Depends(raum_device)):
    """Alles fuer den Ruhezustand: Zeit, Termine (7 Tage, freigegebene Kalender), offene Eintraege der freigegebenen
    Listen, HA-Anzeigen und Aktions-Knoepfe (nur mit ?kann=ha, 2962), dazu sprache und assistent des Displays (raum_einst,
    3018). Mehr als LESEN_N Abrufe je Minute -> 429 raum_zu_viele mit Retry-After."""
    wait = _lese_bremse(dev)
    if wait:
        return JSONResponse({"error": t("Zu viele Anfragen – bitte kurz warten."), "code": CODE_ZU_VIELE}, status_code=429,
                            headers=dict(_NO_STORE, **{"Retry-After": str(wait)}))
    return JSONResponse(await run_in_threadpool(zustand, dev, _kann(request.query_params.get("kann"))), headers=_NO_STORE)


async def _schreiben(request, dev, fn, *args):
    _bremse(dev)
    b = await _body(request)
    if b is None:
        return JSONResponse({"error": t("ungültige Anfrage"), "code": "raum_anfrage"}, status_code=400, headers=_NO_STORE)
    return await run_in_threadpool(fn, dev, *args, b)


@router.post("/api/raum/v1/liste/{lid}/eintrag")
async def api_eintrag(lid: int, request: Request, dev: dict = Depends(raum_device)):
    """{text} -> {ok, eintrag: {id, text}, rueckgaengig, gueltig}"""
    return await _schreiben(request, dev, eintrag, lid)


@router.post("/api/raum/v1/liste/{lid}/abhaken")
async def api_abhaken(lid: int, request: Request, dev: dict = Depends(raum_device)):
    """{eintrag: <id>} -> {ok, rueckgaengig, gueltig} bzw. {ok, schon_erledigt: true, rueckgaengig: null}"""
    return await _schreiben(request, dev, abhaken, lid)


@router.post("/api/raum/v1/liste/{lid}/oeffnen")
async def api_oeffnen(lid: int, request: Request, dev: dict = Depends(raum_device)):
    """Nur Checklisten-Seiten: {eintrag: <id>} -> {ok, schon_offen} - macht einen abgehakten Punkt wieder offen."""
    return await _schreiben(request, dev, oeffnen, lid)


@router.post("/api/raum/v1/rueckgaengig")
async def api_rueckgaengig(request: Request, dev: dict = Depends(raum_device)):
    """{token} -> {ok, wirkung: wieder_offen | entfernt | abgehakt}"""
    return await _schreiben(request, dev, rueckgaengig)


# --- Einstellungen des Besitzers (Sitzung + X-Saga; Oberflaeche: Ticket 3) ----------------------------------------
def _eigenes(uid, did):
    with _db() as c:
        r = c.execute("SELECT id, uid, einstellungen FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    if not r:
        return None
    return {"id": r[0], "uid": r[1], "einstellungen": r[2] if isinstance(r[2], dict) else _json_load(r[2], {})}


def listen_auswahl(uid):
    """Moegliche Listen: aktive Datenbanken mit Aufgaben-Zuordnung, eigene und geteilte (ab 'view')."""
    out = []
    with _db() as c:
        acc = Access(c, uid)
        sql = ("SELECT id FROM note WHERE uid=? AND kind='database' AND deleted_at IS NULL AND archived IS NULL "
               "AND is_template=0 AND schema LIKE '%\"tasks\"%'")
        cand = [r[0] for r in c.execute(sql + " ORDER BY updated DESC LIMIT 1000", (uid,)).fetchall()]
        for o in acc.owners():
            ids = list(acc.tree(o))
            if ids:
                cand += [r[0] for r in c.execute(sql + " AND id = ANY(?)", (o, ids)).fetchall()]
        for i in cand:
            q = _quelle(c, acc, i)
            if q is None:
                continue
            owner, role, title, icon, _ = q
            out.append({"id": i, "titel": (title or "").strip()[:TITEL_MAX] or t("Unbenannt"), "icon": icon or "",
                        "eigene": owner == uid, "bearbeiten": RANK.get(role, 0) >= RANK["edit"]})
            if len(out) >= AUSWAHL_MAX:
                break
    return out


def seiten_auswahl(uid):
    """Moegliche Checklisten-Seiten (3044): eigene und geteilte mit Schreibrecht, die raum_seiten.quelle(auswahl=True)
    besteht. Vorauswahl in Postgres (Block-Seite, keine Vorlage, kein Datenbank-Eintrag, Inhalt nennt "checklist"),
    hoechstens SEITEN_KANDIDATEN je Konto, zuletzt geaenderte zuerst."""
    out = []
    sql = ("SELECT n.id FROM note n WHERE n.uid=? AND n.kind='page' AND n.format='blocks' AND n.deleted_at IS NULL "
           "AND n.archived IS NULL AND n.is_template=0 AND n.body LIKE '%\"checklist\"%' AND NOT EXISTS "
           "(SELECT 1 FROM note p WHERE p.id=n.parent_id AND p.kind='database')")
    with _db() as c:
        acc = Access(c, uid)
        cand = [r[0] for r in c.execute(sql + " ORDER BY n.updated DESC LIMIT ?", (uid, SEITEN_KANDIDATEN)).fetchall()]
        for o in acc.owners():
            ids = [i for i, r in acc.tree(o).items() if RANK.get(r, 0) >= RANK["edit"]]
            if ids:
                cand += [r[0] for r in c.execute(sql + " AND n.id = ANY(?) ORDER BY n.updated DESC LIMIT ?",
                                                 (o, ids, SEITEN_KANDIDATEN)).fetchall()]
        for i in cand:
            q = raum_seiten.quelle(c, acc, i, auswahl=True)
            if q is None:
                continue
            owner, _, title, icon, gesperrt = q
            # aufraeumen (3060): nur eigene Seiten (geteilte gehoeren jemand anderem - der hat es nicht eingeschaltet)
            out.append({"id": i, "titel": (title or "").strip()[:TITEL_MAX] or t("Unbenannt"), "icon": icon or "",
                        "eigene": owner == uid, "bearbeiten": not gesperrt, "aufraeumen": owner == uid})
            if len(out) >= AUSWAHL_MAX:
                break
    return out


def kalender_auswahl(uid):
    return [{"id": k, "name": (cal.get("name") or "")[:TITEL_MAX], "farbe": cal.get("color") or "", "zugang": label or ""}
            for k, (_, cal, label) in _kalender_des(uid).items()]


def _ansicht(uid, dev):
    fr = freigaben(dev)
    la, sa, ka = listen_auswahl(uid), seiten_auswahl(uid), kalender_auswahl(uid)
    lids, kids = {x["id"] for x in la}, {x["id"] for x in ka}
    # eine schon freigegebene Seite bleibt verfuegbar, solange das Display sie sieht (auch ohne Checkliste oder jenseits
    # der Kandidaten-Grenze der Auswahl)
    with _db() as c:
        acc = Access(c, uid)
        sids = {x["id"] for x in sa} | {i for i in fr["seiten"] if raum_seiten.quelle(c, acc, i) is not None}
    return {"listen": fr["listen"], "seiten": fr["seiten"], "kalender": fr["kalender"], "aufraeumen": fr["aufraeumen"],
            "aufraeumen_regel": {"uhr": raum_seiten.AUFRAEUMEN_UHR, "frist_h": raum_seiten.AUFRAEUMEN_FRIST_H},
            "auswahl": {"listen": la, "seiten": sa, "kalender": ka},
            # gespeichert, aber gerade nicht verfuegbar (Freigabe entzogen, Zugang entfernt ...) - das Display sieht sie nicht
            "nicht_verfuegbar": {"listen": [i for i in fr["listen"] if i not in lids],
                                 "seiten": [i for i in fr["seiten"] if i not in sids],
                                 "kalender": [k for k in fr["kalender"] if k not in kids]},
            "grenzen": {"listen": LISTEN_MAX, "seiten": SEITEN_MAX, "kalender": KAL_MAX}}


def _pruefen(uid, b, dev):
    """PUT-Koerper -> {schluessel: werte} (nur listen/seiten/kalender/aufraeumen) oder Fehlerantwort. Jede ID muss jetzt in
    der Auswahl des Besitzers stehen (fremde, unbekannte, ohne Aufgaben-Zuordnung, Seite ohne Schreibrecht oder Checkliste,
    Gedaechtnis -> 400). aufraeumen (3060): nur eigene Seiten, die (mit diesem PUT bzw. schon) unter seiten stehen.
    Aendert der PUT seiten ohne aufraeumen, faellt aus aufraeumen weg, was nicht mehr freigegeben ist (sonst schaltete
    eine spaetere Wiederfreigabe das Aufraeumen unbemerkt wieder ein)."""
    bad = JSONResponse({"error": t("Unbekannte oder nicht verfügbare Freigabe."), "code": CODE_FREIGABE}, status_code=400)
    if not b or any(k not in ("listen", "seiten", "kalender", "aufraeumen") for k in b):
        return None, _bad(t("ungültige Angabe"))
    teil = {}
    if "seiten" in b:
        v = b["seiten"]
        if not isinstance(v, list) or any(isinstance(x, bool) or not isinstance(x, int) for x in v):
            return None, _bad(t("ungültige Angabe"))
        v = list(dict.fromkeys(v))
        if len(v) > SEITEN_MAX:
            return None, _bad(t("Höchstens {n} Freigaben je Display.", n=SEITEN_MAX))
        with _db() as c:
            acc = Access(c, uid)
            if any(not 0 < x < 2 ** 63 or raum_seiten.quelle(c, acc, x, auswahl=True) is None for x in v):
                return None, bad
        teil["seiten"] = v
    if "listen" in b:
        v = b["listen"]
        if not isinstance(v, list) or any(isinstance(x, bool) or not isinstance(x, int) for x in v):
            return None, _bad(t("ungültige Angabe"))
        v = list(dict.fromkeys(v))
        if len(v) > LISTEN_MAX:
            return None, _bad(t("Höchstens {n} Freigaben je Display.", n=LISTEN_MAX))
        with _db() as c:                        # jede ID einzeln (die Auswahl ist auf AUSWAHL_MAX begrenzt)
            acc = Access(c, uid)
            if any(not 0 < x < 2 ** 63 or _quelle(c, acc, x) is None for x in v):
                return None, bad
        teil["listen"] = v
    if "kalender" in b:
        v = b["kalender"]
        if not isinstance(v, list) or any(not isinstance(x, str) or not 0 < len(x) <= 40 for x in v):
            return None, _bad(t("ungültige Angabe"))
        v = list(dict.fromkeys(v))
        if len(v) > KAL_MAX:
            return None, _bad(t("Höchstens {n} Freigaben je Display.", n=KAL_MAX))
        ok = set(_kalender_des(uid)) if v else set()
        if any(x not in ok for x in v):
            return None, bad
        teil["kalender"] = v
    seiten = teil["seiten"] if "seiten" in teil else freigaben(dev)["seiten"]
    if "aufraeumen" in b:
        v = b["aufraeumen"]
        if not isinstance(v, list) or any(isinstance(x, bool) or not isinstance(x, int) for x in v):
            return None, _bad(t("ungültige Angabe"))
        v = list(dict.fromkeys(v))
        if len(v) > SEITEN_MAX:
            return None, _bad(t("Höchstens {n} Freigaben je Display.", n=SEITEN_MAX))
        with _db() as c:
            acc = Access(c, uid)
            for x in v:
                q = raum_seiten.quelle(c, acc, x, auswahl=True) if 0 < x < 2 ** 63 and x in seiten else None
                if q is None or q[0] != uid:
                    return None, bad
        teil["aufraeumen"] = v
    elif "seiten" in teil:
        alt = _ints((dev.get("einstellungen") or {}).get("aufraeumen"), SEITEN_MAX)
        if alt:
            teil["aufraeumen"] = [x for x in alt if x in seiten]
    return teil, None


def freigaben_setzen(uid, did, b):
    dev0 = _eigenes(uid, did)
    if dev0 is None:
        return _bad("not found", 404)
    teil, err = _pruefen(uid, b, dev0)
    if err is not None:
        return err
    with _db() as c, c:
        # Zusammenfuehren in Postgres: andere Schluessel (Assistentenname, HA-Freigaben ...) bleiben, auch wenn sie
        # gleichzeitig jemand anderes schreibt
        n = c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                      "WHERE id=? AND uid=?", (json.dumps(teil), did, uid)).rowcount
    dev = _eigenes(uid, did) if n else None
    if dev is None:
        return _bad("not found", 404)
    # N5 (2958): ein laufender Sprach-Verlauf kennt schon gelesene Inhalte der alten Freigaben - verwerfen (Hook raum_ki)
    freigaben_geaendert(uid, did)
    return JSONResponse(_ansicht(uid, dev), headers=_NO_STORE)


@router.get("/api/settings/raum/{did}/freigaben")
def api_freigaben_get(did: int, request: Request):
    """-> {listen, seiten, kalender, aufraeumen, aufraeumen_regel: {uhr, frist_h}, auswahl: {listen: [{id, titel, icon,
    eigene, bearbeiten}], seiten: [wie listen, dazu aufraeumen: bool], kalender: [{id, name, farbe, zugang}]},
    nicht_verfuegbar: {listen, seiten, kalender}, grenzen}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    dev = _eigenes(uid, did)
    if dev is None:
        return _bad("not found", 404)
    return JSONResponse(_ansicht(uid, dev), headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/freigaben")
async def api_freigaben_put(did: int, request: Request):
    """{listen?: [db-id], seiten?: [seiten-id], kalender?: [kennung], aufraeumen?: [seiten-id]} - nur die genannten Schluessel
    werden ersetzt (seiten ohne aufraeumen kuerzt aufraeumen auf die neuen seiten) -> wie GET."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if b is None:
        return _bad(t("ungültige Anfrage"))
    if await run_in_threadpool(_eigenes, uid, did) is None:
        return _bad("not found", 404)
    return await run_in_threadpool(freigaben_setzen, uid, did, b)
