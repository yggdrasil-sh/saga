"""Raumdisplay: "Jetzt laeuft" - Mediensteuerung ueber Home Assistant, Sprache und Ducking (Bugs-DB 3051).

Welche Player: jede media_player-Entitaet, die bei DIESEM Display als Anzeige ODER als Aktion freigegeben ist (raum_ki.medien_spieler).
Die Freigabe-Logik selbst (Erlaubnis-/Sperrliste) bleibt unveraendert; wer einen Player fuer ein Display freigibt, gibt damit
auch die Wiedergabe-Steuerung frei (Medien-Steuerung gilt als harmlos). Erlaubt sind nur: abspielen, pausieren, naechster/vorheriger
Titel, lauter/leiser (und fuers Ducking volume_set mit einem Pegel, den Saga selbst berechnet) - nie Ein/Aus, select_source;
play_media nur ueber "Spiel ..." (saga.raum_musik, Schritt 2, mit derselben Freigabe).
Jeder Befehl wird gegen supported_features (Bitmaske aus HA) und live gegen den Zustand (Gruppen, gesperrte Namen: raum_ha.anzeige_grund)
geprueft, nie gegen das, was das Display behauptet.

GET /api/raum/v1/zustand?kann=ha,medien (nur mit "medien" in kann; aeltere Displays bekommen nichts Neues):
  medien  [{id, name, erreichbar, zustand, titel, kuenstler, album, serie, staffel, folge, app, funktionen, lautstaerke, stumm,
            position, dauer, cover}]
          id = Kennung einer Freigabe (nie die Entitaet), funktionen = Teilmenge von abspielen/pausieren/naechste/vorherige/lauter/
          leiser (aus supported_features), position = Sekunden zum Zeitpunkt der Antwort (bei "playing" schon fortgeschrieben),
          geduckt = Saga hat ihn fuers Ducking pausiert (die Kachel behandelt ihn wie spielend); cover = kurze Kennung des Bildes ("" = keins) fuer GET .../cover?v=<kennung>. Nie Token, Adresse oder entity_id.
  Mit "medien" entfallen in "aktionen" die Medien-Knoepfe (play/pause/weiter/zurueck/lauter/leiser/stop) und in "ha_anzeigen" die
  Player - die Kachel uebernimmt sie; Ein/Aus-Knoepfe bleiben.
GET  /api/raum/v1/medien/{id}/cover?v=  Bild (jpeg/png/webp/gif) - Saga holt entity_picture von HA (nur relative Pfade auf dem eigenen
          HA, keine Weiterleitung, hoechstens COVER_MAX Bytes, Typ nach den ersten Bytes), merkt es COVER_S Sekunden. 404 raum_kein_cover.
          3128 (vollwertiger Player): dazu kann = ["zurueck","weiter","spulen","zufall","wiederholen","lautstaerke"] (nur, was
          supported_features erlaubt und auch durchgeht; zurueck/weiter nur mit Music-Assistant-Warteschlange), zufall (bool|null),
          wiederholen (aus|alle|titel|null), position_zeit (Unix-Zeit, zu der position gilt), deckel (0..1, nur in der Ruhezeit beim eigenen
          Lautsprecher, sonst null) und als_naechstes [{titel, kuenstler, cover}] (cover immer "": fuer Titel der Warteschlange gibt es
          keinen Bildpfad auf HA; HA 2026.11 liefert nur den naechsten Titel, ab 2026.12 die Liste; einen Sprung zu einem Titel gibt es
          ueber HA in keiner Release - darum auch keinen Befehl dafuer).
          3191 (Karussell): eigen (bool) - true genau beim eigenen Lautsprecher dieses Displays (raum_ki.medien_spieler, samt
          Music-Assistant-Spiegel), sonst false. Das Display stellt ihn vorne an und gibt ihm Vorrang; aeltere Displays ignorieren
          das Feld. Einen "letzten Stand" merkt sich Saga nicht: Titel/Cover im Leerlauf kommen nur, wenn HA sie dann noch meldet.
          3192 (Bibliothek): mit "bibliothek" in kann dazu bibliothek (bool) - true genau beim eigenen Lautsprecher mit Music-Assistant-
          Spiegel; die Endpunkte stehen in saga/raum_bibliothek.py. Ohne das Feld (aelterer Server) zeigt das Display keine Bibliothek.
POST /api/raum/v1/medien/{id}/befehl {befehl: abspielen|pausieren|naechste|vorherige|lauter|leiser} -> {ok}; Rate-Limit der schreibenden
          Display-Aufrufe. 404 raum_nicht_gefunden (id nicht freigegeben), 409 raum_ha_aus, 409 raum_medien_nicht_unterstuetzt,
          502 raum_ha_fehler.
          3128, weitere Befehle mit Wert: {befehl: "spulen", sek} | {befehl: "zufall", an: bool} | {befehl: "wiederholen", modus:
          aus|alle|titel} | {befehl: "lautstaerke", wert: 0..1} -> {ok}; nur, was supported_features erlaubt (sonst 409
          raum_medien_nicht_unterstuetzt). Die Lautstaerke wird in der Ruhezeit beim eigenen Lautsprecher auf den Deckel gekappt:
          {ok, lautstaerke, gedeckelt: true}.
POST /api/raum/v1/ducking {an: bool} -> {ok, aktiv}  Wake Word/Mikro-Tipp (an) und Ende der Antwort (aus). Antwortet sofort, die
          Arbeit macht ein Hintergrund-Faden mit kurzer Zeitgrenze (der Wake-Word-Weg wartet nie auf HA).

Sprache: raum_schnell ("Pause", "weiter", "lauter", "leiser", "naechstes/vorheriges Lied", auch en/es) und das Werkzeug "medien" (Haiku)
rufen steuern(): Ziel ist der Player, der gerade spielt (bei "weiter" der pausierte); mehrere -> der im Raum des Displays (HA-Bereich per
POST /api/template mit area_name(), nur mit Admin-Token; exakter Abgleich mit dem Raumnamen, kein Teilstring); sonst {"status": "mehrere"} und
eine kurze Rueckfrage.

3128, eigener Lautsprecher (raum_ki.medien_spieler): Display-Player und sein Music-Assistant-Spiegel sind EIN Player (eine Kachel, eine
Wahl, keine Rueckfrage "Kueche oder Kueche?"). Alle Befehle - Weiter/Zurueck (Warteschlange von Music Assistant), Pause, Play, Lauter,
Leiser - gehen an den Spiegel, nie an den Strom des Displays; Music Assistant reicht Pause/Lautstaerke an den Display-Player weiter, dort
kappt raum_bruecke nachts. Ohne Spiegel gehen Pause/Play/Lautstaerke an die eigene Entitaet, Weiter/Zurueck gibt es nicht (klare
Antwort statt Stopp). Sein Bereich ist der Raum des Displays (auch ohne HA-Bereich, ohne Template). "Lauter" in der Ruhezeit am Deckel
antwortet "Nachts ist bei 25 % Schluss." Das Ducking des eigenen Lautsprechers macht das Display lokal (nie ueber HA).

Ducking: Beim Wake Word (und beim Antippen des Mikros) beruehrt Saga NUR spielende, fuer dieses Display freigegebene Player im selben
HA-Bereich wie das Display (Bereich des Players per POST /api/template area_name(), Raumname des Displays exakt gleich, normalisiert;
Bereich oder Raum unbekannt -> nichts). Mit volume_level (und VOLUME_SET): volume_set auf DUCK_FAKTOR (30 %), mindestens DUCK_MIN, nie
lauter als vorher, alten Wert merken. Ohne volume_level und mit PAUSE und PLAY: media_pause. Nie schrittweise volume_up/down. Zurueck
nach dem Ende der Antwort - nur, wenn die Lautstaerke noch der gesetzte Wert ist bzw. der Player noch "paused" ist (sonst hat jemand
selbst etwas getan). Sicherheitsnetz: spaetestens DUCK_MAX_S nach der letzten Meldung (das Display erneuert sie waehrend der Antwort)
geht es zurueck, auch ohne Ende-Signal; die Merker stehen zusaetzlich in den Display-Einstellungen ("duck"), so holt ein Neustart von
Saga sie nach. Zwei Schalter je Display (Standard an): "ducking" (leiser stellen) und "ducking_pause" (Player ohne Lautstaerke pausieren)"""
import json
import os
import re
import threading
import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga import raum, raum_bruecke, raum_daten, raum_ha, raum_ki, raum_schnell
from saga.core import _body, _json_load, t
from saga.raum import Abgelehnt, raum_device, wirksamer_raum

router = APIRouter()

LESEN_S = float(os.environ.get("SAGA_RAUM_MEDIEN_LESEN_S") or 4.0)                              # Zustand je (Konto, Entitaet) so lange wiederverwenden
PAUSE_S = 60.0                              # HA antwortet nicht: so lange nicht mehr fragen (je Konto)
COVER_S = 300.0                             # Bild so lange merken
COVER_N = 24                                # ... hoechstens so viele Bilder
COVER_RATE_N, COVER_RATE_S = 30, 60.0       # Bilder je Display und Minute
AREA_S = 600.0                              # Bereich eines Players so lange merken
FRIST_S = 8.0                               # Gesamtzeit fuer HA bei Sprache/Befehl
DUCK_FAKTOR, DUCK_MIN = 0.3, 0.05
DUCK_MAX_S = float(os.environ.get("SAGA_RAUM_DUCK_MAX_S") or 45.0)   # Tests kuerzen die Zeiten (Testhaken, im Betrieb nicht setzen)
DUCK_TOL = 0.03                             # Lautstaerke gilt als "noch von Saga gesetzt" bis zu dieser Abweichung
DUCK_FRIST_S = 4.0                          # Zeitgrenze fuer HA beim Ducking
DUCK_RETRY_S = float(os.environ.get("SAGA_RAUM_DUCK_RETRY_S") or 30.0)                        # HA nicht erreichbar beim Zurueckstellen: so oft neu versuchen ...
DUCK_AUFGEBEN_S = 3600.0                    # ... und nach so langer Zeit aufgeben
_NO_STORE = {"Cache-Control": "no-store"}
_BEFEHLE = tuple(raum_ha.MEDIEN_BEFEHLE) + tuple(raum_ha.MEDIEN_STELL)
QUEUE_S = float(os.environ.get("SAGA_RAUM_QUEUE_S") or 6.0)   # "Als Naechstes" so lange wiederverwenden (Testhaken, im Betrieb nicht setzen)
_queue = {}                                 # (uid, eid) -> (monotonic, ergebnis, gut)
QUEUE_FEHLER_S = float(os.environ.get("SAGA_RAUM_QUEUE_FEHLER_S") or 60.0)   # nicht lesbar: so lange leer zwischenspeichern (Testhaken)
QUEUE_FRIST_S = 3.0                         # Gesamtfrist fuer "Als Naechstes" (haelt /zustand nie laenger auf)


def _satz(befehl, name):
    return {"pausieren": t("{name} ist pausiert.", name=name), "weiter": t("{name} spielt weiter.", name=name),
            "naechste": t("Nächster Titel auf {name}.", name=name), "vorherige": t("Vorheriger Titel auf {name}.", name=name),
            "lauter": t("{name} ist lauter.", name=name), "leiser": t("{name} ist leiser.", name=name)}[befehl]


def _norm(s):
    return raum_ki._norm(s)


# --- Lesen (kurz zwischengespeichert, Pause bei Netzfehlern) ----------------------------------------------------------------
_lock = threading.Lock()
_werte, _pause = {}, {}                     # (uid, eid) -> (zeit, ergebnis) | uid -> Zeitpunkt
_bereich = {}                               # (uid, eid) -> (zeit, name)
_bereich_aus = {}                           # uid -> Zeitpunkt, bis zu dem keine Bereiche mehr gefragt werden (HA kann es nicht)
CACHE_MAX = 500


def _rufen(dev, name, *a, **kw):
    try:
        r = getattr(raum_ki.HA, name)(dev["uid"], *a, **kw)
    except Exception as ex:  # noqa: BLE001 - Backend kaputt: nur Typ ins Log
        print(f"raum_medien: Display {dev['id']} HA {raum_ki._fehlerort(ex)}", flush=True)
        r = None
    return r if isinstance(r, dict) else {"ok": False}


def lesen(dev, p, frisch=False, ende=None, pause=True):
    """Zustand eines Players dieses Displays -> Ergebnis von HA.medien oder None (nicht lesbar). frisch: nicht aus dem
    Zwischenspeicher und ohne Pause; pause=False (Sprache): Zwischenspeicher ja, aber auch nach einem Netzfehler gleich wieder fragen -
    nur /zustand haelt die Pause ein (damit es nicht an Zeitgrenzen haengt)."""
    key = (dev["uid"], p["entity_id"])
    now = time.monotonic()
    with _lock:
        hit = _werte.get(key)
        if hit and not frisch and now - hit[0] < LESEN_S:
            return hit[1]
        if pause and not frisch and now - _pause.get(dev["uid"], -1e9) < PAUSE_S:
            return None
    r = _rufen(dev, "medien", {"entity_id": p["entity_id"], "name": p["name"]}, ende=ende)
    if r.get("ok") is not True:
        if r.get("grund") in ("netz", "zeit"):
            with _lock:
                _pause[dev["uid"]] = time.monotonic()
        return None
    with _lock:
        if len(_werte) >= CACHE_MAX:
            for k, _ in sorted(_werte.items(), key=lambda kv: kv[1][0])[:CACHE_MAX // 4]:
                _werte.pop(k, None)
        _werte[key] = (time.monotonic(), r, time.time())
    return r


def verwerfen(uid, eid):
    with _lock:
        _werte.pop((uid, eid), None)


def _position(r, gelesen_am):
    """Position zum Zeitpunkt der Antwort: bei "playing" von stand (HA) bis jetzt fortgeschrieben, nie ueber die Dauer."""
    if "position" not in r:
        return None, None
    pos = r["position"]
    if r["zustand"] == "playing":
        pos += max(0.0, time.time() - r["stand"])
    return round(min(pos, r["dauer"]), 1), round(r["dauer"], 1)


_OHNE_SPIEGEL = ("naechste", "vorherige")


def kann_warteschlange(p):
    """Gibt es fuer diesen Player naechster/vorheriger Titel? Der eigene Lautsprecher kennt nur einen durchgehenden Strom: die
    Warteschlange liegt bei Music Assistant, also nur ueber den Spiegel (3128). Andere Player wie bisher."""
    return not p.get("eigen") or bool(p.get("spiegel"))


def warteschlange(dev, p, ende=None):
    """"Als Naechstes" (3128): die naechsten Titel aus der Music-Assistant-Warteschlange des Spiegels -> [{titel, kuenstler, cover}].
    Nur fuer den eigenen Lautsprecher mit Spiegel (nur der hat eine MA-Warteschlange). HA 2026.11 liefert nur den naechsten Titel (siehe
    raum_ha.medien_warteschlange); nicht lesbar -> leere Liste. Das Cover bleibt leer: fuer Titel der Warteschlange gibt es keinen
    relativen HA-Bildpfad (nur die Adresse des Anbieters), und Saga holt keine fremden Adressen."""
    if not (p.get("eigen") and p.get("spiegel")) or not hasattr(raum_ki.HA, "medien_warteschlange"):
        return []
    key, now = (dev["uid"], p["entity_id"]), time.monotonic()
    with _lock:
        hit = _queue.get(key)
        if hit and now - hit[0] < (QUEUE_S if hit[2] else QUEUE_FEHLER_S):
            return hit[1]
        if now - _pause.get(dev["uid"], -1e9) < PAUSE_S:     # HA antwortet nicht: /zustand wartet nicht darauf
            return hit[1] if hit else []
    # eigene Gesamtfrist: "Als Naechstes" haelt /zustand nie laenger als QUEUE_FRIST_S auf
    frist = time.monotonic() + QUEUE_FRIST_S
    r = _rufen(dev, "medien_warteschlange", {"entity_id": p["entity_id"], "name": p["name"]}, ende=min(ende, frist) if ende else frist)
    gut = r.get("ok") is True
    out = [dict(x, cover="") for x in r.get("titel", [])] if gut else []
    with _lock:
        if len(_queue) >= CACHE_MAX:
            _queue.clear()
        _queue[key] = (time.monotonic(), out, gut)       # Fehler: laenger leer zwischenspeichern (QUEUE_FEHLER_S)
        if not gut and r.get("grund") in ("netz", "zeit"):
            _pause[dev["uid"]] = time.monotonic()
    return out


def _deckel(p):
    """Lautstaerke-Deckel der Ruhezeit - nur beim eigenen Lautsprecher (die Bruecke kappt dort), sonst None."""
    return raum_bruecke.deckel() if p.get("eigen") else None


def _ansicht(p, r, geduckt=False, dev=None):
    d = _ansicht_roh(p, r, geduckt, dev)
    if dev is not None and "bibliothek" in (dev.get("kann") or ()):      # 3192: nur auf Wunsch (kann=...,bibliothek), sonst wie bisher
        d["bibliothek"] = bool(p.get("eigen") and p.get("spiegel"))
    return d


def _ansicht_roh(p, r, geduckt=False, dev=None):
    if r is None:
        return {"id": p["id"], "name": p["name"], "erreichbar": False, "zustand": "", "titel": "", "kuenstler": "", "album": "",
                "serie": "", "staffel": None, "folge": None, "app": "", "funktionen": [], "lautstaerke": None, "stumm": False,
                "position": None, "dauer": None, "cover": "", "geduckt": False, "kann": [], "zufall": None, "wiederholen": None,
                "position_zeit": None, "deckel": None, "als_naechstes": [], "eigen": bool(p.get("eigen"))}
    pos, dau = _position(r, None)
    wq = kann_warteschlange(p)
    aktiv = r["zustand"] in ("playing", "paused", "buffering")
    return {"id": p["id"], "name": p["name"], "erreichbar": True, "zustand": r["zustand"], "titel": r["titel"],
            "kuenstler": r["kuenstler"], "album": r["album"], "serie": r["serie"], "staffel": r["staffel"], "folge": r["folge"],
            "app": r["app"], "funktionen": [f for f in r["funktionen"] if f not in _OHNE_SPIEGEL or wq],
            "lautstaerke": r["lautstaerke"], "stumm": r["stumm"], "position": pos, "dauer": dau, "cover": r["cover"], "geduckt": geduckt,
            # 3128: Player in der Kachel (nur Faehigkeiten, die auch durchgehen: zurueck/weiter nur mit Warteschlange)
            "kann": [k for k in r["kann"] if k not in ("zurueck", "weiter") or wq], "zufall": r["zufall"], "wiederholen": r["wiederholen"],
            "position_zeit": round(time.time(), 1) if pos is not None else None, "deckel": _deckel(p),
            "als_naechstes": warteschlange(dev, p) if dev is not None and aktiv else [],
            # 3191: der eigene Lautsprecher dieses Displays (Vorrang und Platz vorne im Karussell)
            "eigen": bool(p.get("eigen"))}


def zustand_medien(dev):
    if "medien" not in (dev.get("kann") or ()) or "ha" not in (dev.get("kann") or ()):
        return {}
    if not raum_ki._ha_an(dev["uid"]):
        return {"medien": []}
    # 3128: der eigene Lautsprecher und sein Music-Assistant-Spiegel sind in medien_spieler schon ein Player (eine Kachel, Titel,
    # Cover, Position und Zustand aus dem Spiegel)
    return {"medien": [_ansicht(p, lesen(dev, p), pause_geduckt(dev["uid"], p["entity_id"]), dev) for p in raum_ki.medien_spieler(dev)]}


raum_daten.zustand_zusatz(zustand_medien)


# --- Spieler waehlen (Sprache, Ducking) --------------------------------------------------------------------------------------
def _bereiche(dev, ps, ende=None):
    """{entity_id: Bereichsname} der Player oder None, wenn HA keine liefert (Template nur mit Admin-Token).
    3128: Der eigene Lautsprecher des Displays (samt Spiegel) steht im Raum des Displays - auch ohne Bereich in HA und ohne Template
    (Saga schreibt dafuer nichts nach HA); nur wenn HA die uebrigen nicht liefert und es eigene gibt, kommt der Raum allein zurueck."""
    eig = {p["entity_id"]: wirksamer_raum(dev) or "" for p in ps if p.get("eigen")}
    if eig:
        rest = [p for p in ps if not p.get("eigen")]
        b = _bereiche(dev, rest, ende) if rest else {}
        return {**(b or {p["entity_id"]: "" for p in rest}), **eig}
    uid, now = dev["uid"], time.monotonic()
    with _lock:
        if now < _bereich_aus.get(uid, 0):
            return None
        fehlt = [p["entity_id"] for p in ps if now - _bereich.get((uid, p["entity_id"]), (-1e9, ""))[0] >= AREA_S]
    if fehlt:
        r = raum_ki.HA.bereiche(uid, fehlt, ende=ende)
        with _lock:
            if r is None:
                _bereich_aus[uid] = time.monotonic() + AREA_S
                return None
            for eid in fehlt:
                _bereich[(uid, eid)] = (time.monotonic(), r.get(eid, ""))
    with _lock:
        return {p["entity_id"]: _bereich.get((uid, p["entity_id"]), (0, ""))[1] for p in ps}


def _flach(s):
    """Raum- bzw. Bereichsname zum Vergleichen: Gross/Klein, Umlaute (ae/oe/ue/ss), nur Buchstaben und Ziffern."""
    s = str(s or "").casefold()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return "".join(c for c in s if c.isalnum())


# 3369: "Echo Kueche" bzw. "Display Bad" als Raum meint die Kueche bzw. das Bad
_VORSILBE = re.compile(r"^(?:echo|display|raumdisplay)(?=[\s\-_:.]|$)[\s\-_:.]*", re.I)


def raum_schluessel(s):
    """3369: Raum- bzw. Bereichsname zum Vergleichen: wie _flach (Gross/Klein, Leerzeichen, Umlaute ae/oe/ue/ss), dazu ohne
    fuehrendes "Echo"/"Display"/"Raumdisplay", solange danach noch etwas bleibt ("Display" allein bleibt "display")."""
    s = str(s or "").strip()
    return _flach(_VORSILBE.sub("", s)) or _flach(s)


def im_raum(dev, ps, ende=None):
    """Welche der Player stehen im Raum des Displays? HA-Bereich des Players (area_name per Template, braucht einen Admin-Token)
    gleich dem Raumnamen des Displays (raum_schluessel), kein Teilstring, kein Name des Players. Ist der Raum des Displays
    oder der Bereich eines Players unbekannt, zaehlt dieser Player nicht. -> (Liste, sicher); sicher False = Raum oder Bereiche
    insgesamt unbekannt bzw. nicht eindeutig (dann darf nichts angefasst werden).
    3369: Passen nach dem Angleichen mehrere VERSCHIEDENE Bereiche ("Büro" und "Buero"), zaehlt nur der genau gleich geschriebene
    (ohne Gross/Klein); gibt es den nicht, kein Raten (sicher False)."""
    raum = wirksamer_raum(dev) or ""            # 3051: ohne Raum zaehlt der Name (Displays von vor 3056)
    raum_n = raum_schluessel(raum)
    if not raum_n:
        return [], False
    bereiche = _bereiche(dev, ps, ende)
    if bereiche is None:
        return [], False
    treffer = {b for b in bereiche.values() if b and raum_schluessel(b) == raum_n}
    if len(treffer) > 1:
        exakt = {b for b in treffer if b.strip().casefold() == raum.strip().casefold()}
        if len(exakt) != 1:
            return [], False
        treffer = exakt
    return [p for p in ps if bereiche.get(p["entity_id"]) in treffer], True


def eigener_player(dev, ps):
    """3342: Der Player, der zu diesem Geraet gehoert -> Eintrag aus ps oder None. Gemeinsame Player-Wahl fuer "Spiel ..."
    (raum_musik) und die Mediensteuerung (steuern). Display: sein eigener Lautsprecher (eigen=True, 3128; genau einer). Echo-Dot:
    sein Sendspin-Player traegt den Namen des Geraets (HA setzt dort kein saga_display) - nur der normalisiert GLEICHE Name, genau einer
    (kein "enthaelt": "Bad" ist nicht "Bad Oben")."""
    eig = [p for p in ps if p.get("eigen")]
    if len(eig) == 1:
        return eig[0]
    if eig or dev.get("art") != "echo":
        return None
    n = _flach(dev.get("name"))
    gleich = [p for p in ps if n and _flach(p["name"]) == n]
    return gleich[0] if len(gleich) == 1 else None


def _passende(dev, ps, was, ende=None):
    """Player, die der Nutzer ausdruecklich meint (Name oder Raum): Name gleich, sonst Name enthaelt den genannten Text (oder umgekehrt),
    sonst HA-Bereich gleich dem genannten Raum. Nur unter den Freigaben DIESES Displays; ein Bereich muss hier nicht bekannt sein."""
    w = _flach(was)
    if not w:
        return []
    gleich = [p for p in ps if _flach(p["name"]) == w]
    if gleich:
        return gleich[:1] if len(gleich) == 1 else gleich
    teil = [p for p in ps if w in _flach(p["name"]) or (len(_flach(p["name"])) >= 3 and _flach(p["name"]) in w)]
    bereiche = _bereiche(dev, ps, ende) or {}
    bereich = [p for p in ps if _flach(bereiche.get(p["entity_id"])) == w]
    out = list(teil) + [p for p in bereich if p not in teil]
    return out


def _zaehlt(dev, p, r, befehl, gesucht):
    """Zaehlt der Player fuer diesen Befehl als Ziel? Zustand passt - oder Saga hat ihn gerade fuers Ducking pausiert: dann gilt er
    fuer alles ausser "weiter" als spielend (der Nutzer meint die Musik, die eben noch lief)."""
    return r["zustand"] in gesucht or (befehl != "weiter" and r["zustand"] == "paused" and pause_geduckt(dev["uid"], p["entity_id"]))


def _ausfuehren(dev, p, befehl, ende, wert=None):
    """Befehl an den gewaehlten Player. Ist er gerade gedaempft, entscheidet der Nutzer damit selbst:
    lauter/leiser rechnen vom gemerkten ALTEN Wert (nicht vom leisen) und verwerfen den Merker (bleibt dann so);
    "Pause" bei einem von Saga pausierten Player: bleibt pausiert, kein Fortsetzen am Ende; "weiter": fortsetzen, Merker weg;
    naechster/vorheriger Titel und alles andere: normal, der Merker bleibt (Lautstaerke bzw. Fortsetzen am Ende wie gehabt)."""
    uid, eid = dev["uid"], p["entity_id"]
    if befehl in _OHNE_SPIEGEL and not kann_warteschlange(p):      # 3128: nie an den Strom des Displays (er stoppte)
        return {"ok": False, "grund": "nicht_unterstuetzt"}
    x = {"entity_id": eid, "name": p["name"]}
    if befehl == "lautstaerke":                 # 3344: absoluter Wert (0..1); der Nutzer hat entschieden: kein Zurueckstellen durch das Ducking
        res = _rufen(dev, "medien_befehl", x, "lautstaerke", ende=ende, wert=wert)
        m = (_claim(uid, eid) or {}).get("merker")
        if res.get("ok") is True and m and m["art"] == "pegel":
            merker_verwerfen(uid, eid)          # ein fuers Ducking pausierter Player bleibt unberuehrt (Fortsetzen am Ende)
        return res
    c = _claim(uid, eid)
    m = c["merker"] if c else None
    if m and m["art"] == "pause" and befehl == "pausieren":
        merker_verwerfen(uid, eid)
        return {"ok": True}
    if m and m["art"] == "pegel" and befehl in ("lauter", "leiser"):
        r = lesen(dev, p, frisch=True, ende=ende, pause=False)
        if r and r["bits"] & raum_ha.MF_VOLUME_SET:
            neu = round(min(1.0, max(0.0, m["alt"] + (0.1 if befehl == "lauter" else -0.1))), 2)
            res = _rufen(dev, "medien_befehl", x, "pegel", ende=ende, pegel=neu)
            if res.get("ok") is True:
                merker_verwerfen(uid, eid)
            return res
    cmd = "abspielen" if befehl == "weiter" else befehl
    res = _rufen(dev, "medien_befehl", x, cmd, ende=ende)
    if res.get("ok") is True and befehl == "weiter" and m and m["art"] == "pause":
        merker_verwerfen(uid, eid)
    return res


_offen = {}                                 # did -> offene Rueckfrage {befehl, art: "einer"|"welcher", eids, bis} (nur dieses Display, OFFEN_S lang)
OFFEN_S = float(os.environ.get("SAGA_RAUM_OFFEN_S") or 30.0)        # Testhaken (kurze Zeiten), im Betrieb nicht setzen
_JA = frozenset("ja jo jap jep genau klar jawohl gerne gern ok okay yes yeah yep sure si claro vale".split())
_JA_FUELL = frozenset("bitte mach das doch mal dann please do it hazlo por favor".split())


def hat_offen(did):
    with _lock:
        o = _offen.get(did)
        return bool(o and time.monotonic() < o["bis"])


def verwerfen_offen(did):
    with _lock:
        _offen.pop(did, None)


def _merken(did, befehl, art, ziele, anf=None, wert=None):
    """anf: bei einer Musik-Rueckfrage ("Spiel ...", saga.raum_musik) die Anfrage statt eines Medien-Befehls."""
    with _lock:
        if len(_offen) > 2000:
            for k in [k for k, v in _offen.items() if v["bis"] < time.monotonic()]:
                _offen.pop(k, None)
        _offen[did] = {"befehl": befehl, "art": art, "eids": [p["entity_id"] for p in ziele], "bis": time.monotonic() + OFFEN_S,
                      "anf": anf, "wert": wert}


def nacht_voll(dev, p, ende=None):
    """Greift fuer "lauter" die Nachtgrenze (eigenes Display bzw. Spiegel, Ruhezeit), und steht der Player schon dort? Dann wuerde der
    Befehl nichts aendern: das Display sagt es, statt still nichts zu tun (3128). Andere Player und der Tag: nie."""
    cap = raum_bruecke.deckel() if p.get("eigen") else None
    if cap is None:
        return False
    r = lesen(dev, p, frisch=True, ende=ende, pause=False)
    return bool(r and r["lautstaerke"] is not None and r["lautstaerke"] >= cap - 0.01)


def _fertig(dev, p, befehl, ende, wert=None):
    """Befehl an den gewaehlten Player ausfuehren (Freigabe und Features prueft HA.medien_befehl erneut) -> Ergebnis wie steuern.
    wert (nur "lautstaerke", 0..1): wird nachts beim eigenen Lautsprecher auf den Deckel gekappt (wie /medien/{id}/befehl)."""
    gedeckelt = False
    if befehl == "lautstaerke":
        wert = round(min(1.0, max(0.0, float(wert))), 2)
        cap = _deckel(p)
        if cap is not None and wert > cap:
            wert, gedeckelt = round(cap, 2), True
    if befehl == "lauter" and nacht_voll(dev, p, ende):
        return {"status": "ok", "player": p["name"], "satz": t("Nachts ist bei {prozent} % Schluss.", prozent=round(raum_bruecke.NACHT_MAX * 100))}
    r = _ausfuehren(dev, p, befehl, ende, wert)
    if r.get("ok") is not True:
        if r.get("grund") == "nicht_unterstuetzt" and befehl in _OHNE_SPIEGEL and not kann_warteschlange(p):
            return {"status": "fehler", "fehler": t("{name} kennt kein nächstes oder vorheriges Lied.", name=p["name"])}
        if r.get("grund") == "nicht_unterstuetzt":
            return {"status": "fehler", "fehler": t("Das kann {name} nicht.", name=p["name"])}
        return {"status": "fehler", "fehler": raum_ki.ha_fehlertext(r.get("grund"), p["name"])}
    verwerfen(dev["uid"], p["entity_id"])
    if befehl == "lautstaerke":
        satz = t("Nachts ist bei {prozent} % Schluss.", prozent=round(wert * 100)) if gedeckelt else \
            t("{name} steht auf {prozent} %.", name=p["name"], prozent=round(wert * 100))
        return {"status": "ok", "player": p["name"], "satz": satz}
    return {"status": "ok", "player": p["name"], "satz": _satz(befehl, p["name"])}


def antwort(dev, text, ende=None):
    """Antwort auf eine offene Rueckfrage dieses Displays ("ja" bzw. Name/Raum des gemeinten Players) -> Ergebnis wie steuern oder None
    (keine Antwort: die Rueckfrage ist verworfen, der Satz wird normal verarbeitet). Die Rueckfrage gilt nur einmal und nur kurz."""
    with _lock:
        o = _offen.pop(dev["id"], None)
    if not o or time.monotonic() > o["bis"]:
        return None
    ende = ende if ende is not None else time.monotonic() + FRIST_S
    frei = {p["entity_id"]: p for p in raum_ki.medien_spieler(dev)}            # Freigaben frisch: was entzogen wurde, zaehlt nicht mehr
    ziele = [frei[e] for e in o["eids"] if e in frei]
    if not ziele:
        return None
    w = raum_schnell._m_woerter(text)
    if o["art"] == "einer":
        if not w or not set(w) & _JA or not set(w) <= (_JA | _JA_FUELL):
            return None
        p = ziele[0]
    else:
        art = set(raum_schnell._M_ART["de"].split()) | {"im", "in", "auf", "am", "bei", "den", "die", "das"}
        was = " ".join(x for x in w if x not in art)
        hits = _passende(dev, ziele, was, ende) if was else []
        if len(hits) != 1:
            return None
        p = hits[0]
    if o.get("anf") is not None:                # Rueckfrage zu "Spiel ...": dieselbe Antwort-Logik, anderes Ziel
        return raum_ki.MUSIK.antwort(dev, p, o["anf"], ende)
    return _fertig(dev, p, o["befehl"], ende, o.get("wert"))


def musik_merken(dev, anf, ziele):
    """Rueckfrage zu "Spiel ..." merken (je Display, OFFEN_S, wie "Meinst du den X im Y?"): ein Ziel -> "ja", mehrere -> Name/Raum."""
    _merken(dev["id"], None, "einer" if len(ziele) == 1 else "welcher", ziele, anf)


def steuern(dev, befehl, name=None, ende=None, frage=False, gespraech=False, wert=None):
    """Sprache (Schnellweg und Werkzeug): Wiedergabe steuern -> {"status", ...}
      ok            {player, satz}   ausgefuehrt
      nichts        -                nichts spielt (bei "weiter": nichts pausiert)
      mehrere       {namen}          mehrere passen: nachfragen
      frage_einer   {player, bereich} genau ein passender Player, aber nicht im Raum des Displays (oder Bereich unbekannt): nachfragen
      unbekannt                      name (ausdruecklich genannter Player oder Raum) steht nicht in den Freigaben dieses Displays
      ki                             nacktes "weiter"/"Pause" mitten im Gespraech ohne passenden Player im Raum: gehoert nicht uns
      fehler        {fehler}         HA nicht erreichbar, Befehl nicht unterstuetzt ...
    Stillschweigende Wahl (ohne Namen): zaehlende Player = spielend (bei "weiter": pausiert; von Saga fuers Ducking pausierte gelten als
    spielend). Einer im Raum (exakter HA-Bereich) -> sofort; mehrere im Raum -> nachfragen; keiner im Raum: genau einer woanders ->
    Rueckfrage "Meinst du den ...?", mehrere -> "Welchen ...?", keiner -> "nichts". Mit frage=True merkt sich Saga die Rueckfrage kurz
    (OFFEN_S) fuer dieses Display, die Antwort kommt ueber antwort(). Mit Namen oder Raum (ausdruecklich): jeder Player dieses
    Displays, dessen Name oder HA-Bereich dazu passt - auch ohne bekannten Bereich; mehrdeutig -> der spielende, sonst Rueckfrage.
    gespraech: laeuft gerade ein Gespraech/Folgemodus - dann gilt ein nacktes "weiter"/"Pause" nur mit Player im Raum."""
    ende = ende if ende is not None else time.monotonic() + FRIST_S
    if befehl not in ("pausieren", "weiter", "naechste", "vorherige", "lauter", "leiser", "lautstaerke"):
        return {"status": "fehler", "fehler": t("Das hat gerade nicht geklappt.")}
    ps = raum_ki.medien_spieler(dev)
    if not ps:
        return {"status": "nichts"}
    gesucht = ("paused",) if befehl == "weiter" else ("playing", "buffering")
    if name:
        ziele = _passende(dev, ps, name, ende)
        if not ziele:
            return {"status": "unbekannt"}
        if len(ziele) > 1:                      # mehrdeutig: unter den spielenden (bei "weiter" pausierten), sonst nachfragen
            aktiv = []
            for p in ziele:
                r = lesen(dev, p, ende=ende, pause=False)
                if r is not None and _zaehlt(dev, p, r, befehl, gesucht):
                    aktiv.append(p)
            if len(aktiv) == 1:
                ziele = aktiv
            else:
                namen = [p["name"] for p in (aktiv or ziele)][:4]
                if frage:
                    _merken(dev["id"], befehl, "welcher", aktiv or ziele, wert=wert)
                return {"status": "mehrere", "namen": namen}
    else:
        cand = []
        for p in ps:
            if time.monotonic() >= ende:
                break
            r = lesen(dev, p, ende=ende, pause=False)
            if r is not None and _zaehlt(dev, p, r, befehl, gesucht):
                cand.append(p)
        eigen = eigener_player(dev, ps)         # 3342: der Player dieses Geraets, wenn er gerade zaehlt, geht vor dem Raumbereich
        raum_ps, sicher = im_raum(dev, cand, ende) if cand else ([], False)
        hier = [eigen] if eigen is not None and any(c["entity_id"] == eigen["entity_id"] for c in cand) else (raum_ps if sicher else [])
        if hier:
            ziele = hier
            if len(ziele) > 1:
                if frage:
                    _merken(dev["id"], befehl, "welcher", ziele, wert=wert)
                return {"status": "mehrere", "namen": [p["name"] for p in ziele][:4]}
        else:
            if gespraech and befehl in ("pausieren", "weiter"):
                return {"status": "ki"}
            if not cand:
                return {"status": "nichts"}
            if len(cand) == 1:
                bereich = ((_bereiche(dev, cand, ende) or {}).get(cand[0]["entity_id"]) or "")
                if frage:
                    _merken(dev["id"], befehl, "einer", cand, wert=wert)
                return {"status": "frage_einer", "player": cand[0]["name"], "bereich": bereich}
            if frage:
                _merken(dev["id"], befehl, "welcher", cand, wert=wert)
            return {"status": "mehrere", "namen": [p["name"] for p in cand][:4]}
    return _fertig(dev, ziele[0], befehl, ende, wert)


raum_ki.MEDIEN = type("Medien", (), {"steuern": staticmethod(steuern), "antwort": staticmethod(antwort), "hat_offen": staticmethod(hat_offen), "musik_merken": staticmethod(musik_merken),
                                     "verwerfen_offen": staticmethod(verwerfen_offen), "im_raum": staticmethod(im_raum),
                                     "raum_schluessel": staticmethod(raum_schluessel),
                                     # 3369: {entity_id: Bereichsname} aus dem Zwischenspeicher (AREA_S) bzw. None
                                     "bereiche": staticmethod(lambda dev, eids, ende=None: _bereiche(dev, [{"entity_id": e} for e in eids], ende))})()


# --- Endpunkte ------------------------------------------------------------------------------------------------------------
def _spieler_von(dev, mid):
    e = raum_ki._eigene_einst(dev["uid"], dev["id"])
    if e is None or not isinstance(mid, str):
        raise raum_daten._nicht_gefunden()
    d = dict(dev, einstellungen=e)
    p = next((x for x in raum_ki.medien_spieler(d) if x["id"] == mid), None)
    if p is None:
        raise raum_daten._nicht_gefunden()
    return d, p


def _wert(cmd, b):
    """Wert eines Stell-Befehls aus dem Body (3128) -> Wert oder None (ungueltig): spulen {sek} Sekunden >= 0, zufall {an} bool,
    wiederholen {modus} aus|alle|titel, lautstaerke {wert} 0..1."""
    def zahl(v, hi):
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and 0 <= v <= hi else None
    if cmd == "spulen":
        return zahl(b.get("sek"), 1e7)
    if cmd == "zufall":
        return b.get("an") if isinstance(b.get("an"), bool) else None
    if cmd == "wiederholen":
        return b.get("modus") if b.get("modus") in ("aus", "alle", "titel") else None
    return zahl(b.get("wert"), 1.0)


def _stellen(dev, p, cmd, b):
    """Spulen, Zufall, Wiederholen, Lautstaerke (3128) an den Player (beim eigenen Lautsprecher der Spiegel). Die Faehigkeit prueft
    HA.medien_befehl gegen supported_features erneut. Die Lautstaerke wird nachts beim eigenen Lautsprecher auf den Deckel gekappt
    (gedeckelt: true, lautstaerke: gesetzter Wert)."""
    wert = _wert(cmd, b)
    if wert is None:
        return JSONResponse({"error": t("ungültige Anfrage"), "code": "raum_anfrage"}, status_code=400, headers=_NO_STORE)
    antwort_zu = {}
    ende = time.monotonic() + FRIST_S
    if cmd == "lautstaerke":
        cap = _deckel(p)
        if cap is not None and wert > cap:
            wert, antwort_zu = cap, {"gedeckelt": True}
        wert = round(wert, 2)
        antwort_zu["lautstaerke"] = wert
    elif cmd == "spulen":
        r = lesen(dev, p, frisch=True, ende=ende, pause=False)
        if r is None or "spulen" not in r["kann"]:
            raise Abgelehnt(409, "raum_medien_nicht_unterstuetzt", t("Das kann dieser Player nicht."))
        wert = round(min(wert, r["dauer"]), 1)
    x = {"entity_id": p["entity_id"], "name": p["name"]}
    r = _rufen(dev, "medien_befehl", x, cmd, ende=ende, wert=wert)
    if r.get("ok") is not True:
        if r.get("grund") == "nicht_unterstuetzt":
            raise Abgelehnt(409, "raum_medien_nicht_unterstuetzt", t("Das kann dieser Player nicht."))
        txt = raum_ki.ha_fehlertext(r.get("grund"), p["name"])
        return JSONResponse({"error": txt, "code": raum_ki.CODE_HA, "sagen": txt}, status_code=502, headers=_NO_STORE)
    if cmd == "lautstaerke":
        merker_verwerfen(dev["uid"], p["entity_id"])            # der Nutzer hat entschieden: kein Zurueckstellen durch das Ducking
    verwerfen(dev["uid"], p["entity_id"])
    return JSONResponse(dict(antwort_zu, ok=True), headers=_NO_STORE)


def befehl(dev, mid, b):
    dev, p = _spieler_von(dev, mid)
    cmd = b.get("befehl")
    if cmd not in _BEFEHLE:
        return JSONResponse({"error": t("ungültige Anfrage"), "code": "raum_anfrage"}, status_code=400, headers=_NO_STORE)
    if not raum_ki._ha_an(dev["uid"]):
        raise Abgelehnt(409, "raum_ha_aus", t("Home Assistant ist nicht eingerichtet."))
    if cmd in raum_ha.MEDIEN_STELL:
        return _stellen(dev, p, cmd, b)
    # wie die Sprache (_ausfuehren): ein Knopf an einem gerade gedaempften Player ist die Entscheidung des Nutzers (z. B. Pause am
    # zweiten Display, waehrend das erste zuhoert: kein Fortsetzen am Ende; lauter/leiser vom alten Wert)
    r = _ausfuehren(dev, p, "weiter" if cmd == "abspielen" else cmd, time.monotonic() + FRIST_S)
    if r.get("ok") is not True:
        if r.get("grund") == "nicht_unterstuetzt":
            raise Abgelehnt(409, "raum_medien_nicht_unterstuetzt", t("Das kann dieser Player nicht."))
        txt = raum_ki.ha_fehlertext(r.get("grund"), p["name"])
        return JSONResponse({"error": txt, "code": raum_ki.CODE_HA, "sagen": txt}, status_code=502, headers=_NO_STORE)
    verwerfen(dev["uid"], p["entity_id"])
    return JSONResponse({"ok": True}, headers=_NO_STORE)


@router.post("/api/raum/v1/medien/{mid}/befehl")
async def api_befehl(mid: str, request: Request, dev: dict = Depends(raum_device)):
    """{befehl} -> {ok} - Wiedergabe eines freigegebenen Players dieses Displays steuern (nur, was supported_features erlaubt)."""
    return await raum_daten._schreiben(request, dev, befehl, mid)


_bilder = {}                                # (uid, eid) -> (zeit, kennung, bytes, typ)
_bild_rate = {}


def _bild_bremse(dev):
    now = time.monotonic()
    with _lock:
        q = [x for x in _bild_rate.get(dev["id"], []) if now - x < COVER_RATE_S]
        if len(q) >= COVER_RATE_N:
            _bild_rate[dev["id"]] = q
            return False
        q.append(now)
        _bild_rate[dev["id"]] = q
        if len(_bild_rate) > 2000:
            for k in [k for k, v in list(_bild_rate.items()) if not v or now - v[-1] > COVER_RATE_S][:1000]:
                _bild_rate.pop(k, None)
    return True


def cover(dev, mid, v):
    """-> (typ, bytes, kennung) oder None. Bild aus dem Zwischenspeicher, wenn es frisch ist und zur gefragten Kennung passt."""
    dev, p = _spieler_von(dev, mid)
    key, now = (dev["uid"], p["entity_id"]), time.monotonic()
    with _lock:
        hit = _bilder.get(key)
    if hit and now - hit[0] < COVER_S and (not v or v == hit[1]):
        return hit[3], hit[2], hit[1]
    if not raum_ki._ha_an(dev["uid"]):
        return None
    r = _rufen(dev, "medien_cover", {"entity_id": p["entity_id"], "name": p["name"]}, ende=time.monotonic() + FRIST_S)
    if r.get("ok") is not True:
        return None
    with _lock:
        if len(_bilder) >= COVER_N:
            for k, _ in sorted(_bilder.items(), key=lambda kv: kv[1][0])[:COVER_N // 4]:
                _bilder.pop(k, None)
        _bilder[key] = (time.monotonic(), r["hash"], r["bytes"], r["typ"])
    return r["typ"], r["bytes"], r["hash"]


@router.get("/api/raum/v1/medien/{mid}/cover")
async def api_cover(mid: str, request: Request, dev: dict = Depends(raum_device)):
    """Cover des Players (entity_picture ueber Saga) -> Bild; ?v=<kennung aus /zustand>. 404 raum_kein_cover."""
    if not _bild_bremse(dev):
        return JSONResponse({"error": t("Zu viele Anfragen – bitte kurz warten."), "code": raum_daten.CODE_ZU_VIELE},
                            status_code=429, headers=dict(_NO_STORE, **{"Retry-After": "10"}))
    v = request.query_params.get("v", "")[:20]
    try:
        r = await run_in_threadpool(cover, dev, mid, v)
    except Abgelehnt as ex:
        return JSONResponse({"error": str(ex), "code": ex.code}, status_code=ex.status, headers=_NO_STORE)
    if r is None:
        return JSONResponse({"error": t("Kein Bild."), "code": "raum_kein_cover"}, status_code=404, headers=_NO_STORE)
    typ, daten, kennung = r
    return Response(daten, media_type="image/" + typ,
                    headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff",
                             "Content-Security-Policy": "default-src 'none'; sandbox", "ETag": '"' + kennung + '"'})


# --- Ducking ----------------------------------------------------------------------------------------------------------------
_duck = {}                                  # did -> {uid, soll, bis, sp: {eid, ...} (gehaltene Player), angewandt, arbeit}
# Ein Player wird nur einmal angefasst, auch wenn mehrere Displays zuhoeren: (uid, eid) -> {"halter": {did}, "merker": ...}.
# merker = {"art": "pegel"|"pause", "alt", "gesetzt", "name", "am"} (None, solange nichts geaendert wurde oder der Nutzer
# selbst entschieden hat). Zurueckgestellt wird erst, wenn der LETZTE Halter fertig ist.
_claims = {}
PAUSE_FORTSETZEN_S = 300.0                  # ein pausierter Player wird nur fortgesetzt, wenn das Ducking hoechstens so lange zurueckliegt:
#                                             danach hat vermutlich jemand anderes den Zustand bestimmt (eine Stunde spaeter ploetzlich Musik)
PEGEL_ZURUECK_S = 3600.0                    # die Lautstaerke wird bis zu einer Stunde spaeter noch zurueckgestellt: das fuehrt nur auf den
#                                             Wert zurueck, den der Nutzer vorher selbst hatte (und nur, wenn niemand inzwischen gedreht hat)
_dlock = threading.Lock()
_sweeper = []


def ducking_an(e):
    """Einstellung "ducking" (Standard an; fehlt/ungueltig -> an)."""
    v = e.get("ducking") if isinstance(e, dict) else None
    return v if isinstance(v, bool) else True


def ducking_pause_an(e):
    """Einstellung "ducking_pause" (Player ohne Lautstaerke pausieren; Standard an; fehlt/ungueltig -> an)."""
    v = e.get("ducking_pause") if isinstance(e, dict) else None
    return v if isinstance(v, bool) else True


def _eintrag(eid, name=""):
    return {"entity_id": eid, "name": name or eid}


def _duck_schreiben(did, uid, sp):
    """Gesetzte Werte in den Display-Einstellungen merken (Neustart-Sicherheit) bzw. loeschen."""
    try:
        with _db() as c, c:
            if sp:
                c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                          "WHERE id=? AND uid=?", (json.dumps({"duck": {"am": time.time(), "sp": sp}}), did, uid))
            else:
                c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) - 'duck' "
                          "WHERE id=? AND uid=?", (did, uid))
    except Exception as ex:  # noqa: BLE001 - nie das Ducking kippen
        print(f"raum_medien: Display {did} Ducking-Merker {raum_ki._fehlerort(ex)}", flush=True)


_NETZ = ("netz", "zeit", "netz_gesperrt", "netz_adresse", "netz_adresse_https", "antwort")


def _claim(uid, eid):
    with _dlock:
        return _claims.get((uid, eid))


def pause_geduckt(uid, eid):
    """Hat Saga diesen Player gerade fuer ein Ducking pausiert (Merker da)?"""
    c = _claim(uid, eid)
    return bool(c and c["merker"] and c["merker"]["art"] == "pause")


def _persist(did, uid):
    """Merker der von diesem Display gehaltenen Player in die Display-Einstellungen (Neustart-Sicherheit); nur schreiben, wenn es etwas zu
    merken gibt oder ein frueherer Merker zu loeschen ist."""
    with _dlock:
        d = _duck.get(did)
        sp = {eid: dict(c["merker"]) for eid in (d["sp"] if d else ()) for c in [_claims.get((uid, eid))] if c and c["merker"]}
        vorher = bool(d and d.get("geschrieben"))
        if d is not None:
            d["geschrieben"] = bool(sp)
    if sp or vorher:
        _duck_schreiben(did, uid, sp)


def merker_verwerfen(uid, eid):
    """Der Nutzer hat selbst entschieden (Sprachbefehl): nichts mehr zurueckstellen. Auch in den Einstellungen der Halter."""
    with _dlock:
        c = _claims.get((uid, eid))
        halter = list(c["halter"]) if c and c["merker"] else []
        if c:
            c["merker"] = None
    for h in halter:
        _persist(h, uid)


def _stelle_zurueck(uid, eid, m):
    """Eine gemerkte Aenderung zurueck, nur wo sie noch von Saga stammt -> "ok" | "weg" (nichts zu tun) | "netz" (spaeter erneut).
    Lautstaerke nur, wenn sie noch der gesetzte Wert ist (hoechstens PEGEL_ZURUECK_S spaeter); ein pausierter Player nur, wenn er noch
    "paused" ist und das Ducking hoechstens PAUSE_FORTSETZEN_S zurueckliegt (sonst hat jemand anderes den Zustand bestimmt)."""
    dev = {"uid": uid, "id": 0}
    x = _eintrag(eid, m.get("name", ""))
    alter = time.time() - m.get("am", 0)
    if alter > (PAUSE_FORTSETZEN_S if m["art"] == "pause" else PEGEL_ZURUECK_S):
        return "weg"
    r = _rufen(dev, "medien", x, ende=time.monotonic() + DUCK_FRIST_S, wiederher=True)
    if r.get("ok") is not True:
        return "netz" if r.get("grund") in _NETZ else "weg"           # Player weg/gesperrt: nichts zu tun
    if m["art"] == "pause":
        if r.get("zustand") != "paused":
            return "weg"                                # jemand hat selbst gespielt, ausgeschaltet ...: nicht eingreifen
        r2 = _rufen(dev, "medien_befehl", x, "abspielen", ende=time.monotonic() + DUCK_FRIST_S, wiederher=True)
    else:
        aktuell = r.get("lautstaerke")
        if aktuell is None or abs(aktuell - m["gesetzt"]) > DUCK_TOL:
            return "weg"                                # jemand hat selbst gedreht (oder der Player hat den Wert verloren)
        r2 = _rufen(dev, "medien_befehl", x, "pegel", ende=time.monotonic() + DUCK_FRIST_S, pegel=m["alt"], wiederher=True)
    return "netz" if r2.get("ok") is not True and r2.get("grund") in _NETZ else "ok"


def _rueck(did, uid, eids):
    """Dieses Display gibt die gehaltenen Player frei; zurueckgestellt wird nur, wo es der letzte Halter ist -> Rest (nicht erreichbar)."""
    rest = set()
    for eid in eids:
        with _dlock:
            c = _claims.get((uid, eid))
            if c is None:
                continue
            c["halter"].discard(did)
            if c["halter"]:
                continue                                # ein anderes Display hoert noch zu: das stellt zurueck
            m = c["merker"]
            _claims.pop((uid, eid), None)
        if m is None:
            continue
        if _stelle_zurueck(uid, eid, m) == "netz":
            with _dlock:
                _claims[(uid, eid)] = {"halter": {did}, "merker": m}
            rest.add(eid)
    return rest


def _absenken(did, uid, dev):
    """Spielende Player des Displays IM RAUM (exakter HA-Bereich) leiser stellen bzw. pausieren -> Menge der gehaltenen Player. Raum oder
    Bereich unbekannt: nichts. Jeder Player wird ZUERST beansprucht, dann gelesen; ist er schon von einem anderen Display beansprucht,
    zaehlt dieses nur als weiterer Halter (nicht erneut ducken). Mit volume_level und VOLUME_SET: volume_set auf DUCK_FAKTOR (alter Wert
    gemerkt). Ohne volume_level und mit PAUSE und PLAY (und Schalter "ducking_pause"): media_pause, spaeter media_play. Nie schrittweise
    volume_up/down."""
    if not raum_ki._ha_an(uid):
        return set()
    e = dev.get("einstellungen") or {}
    pausieren, leiser = ducking_pause_an(e), ducking_an(e)
    # 3128: der eigene Lautsprecher des Displays (und sein Music-Assistant-Zwilling) wird nie ueber HA geduckt - das Display
    # senkt ihn lokal ab (kein volume_set ueber die Runde HA -> Saga -> Display)
    ps = [p for p in raum_ki.medien_spieler(dev) if not p.get("eigen")]
    raum_ps, sicher = im_raum(dev, ps, time.monotonic() + DUCK_FRIST_S) if ps else ([], False)
    if not sicher:
        return set()
    gehalten = set()
    for p in raum_ps:
        eid, key = p["entity_id"], (uid, p["entity_id"])
        with _dlock:
            c = _claims.get(key)
            if c is not None:                           # schon beansprucht: nur mitzaehlen
                c["halter"].add(did)
                gehalten.add(eid)
                continue
            _claims[key] = {"halter": {did}, "merker": None}
            gehalten.add(eid)
        merker = None
        try:
            r = lesen(dev, p, frisch=True, ende=time.monotonic() + DUCK_FRIST_S)
            if r and r["zustand"] in ("playing", "buffering") and not r["stumm"]:
                x = {"entity_id": eid, "name": p["name"]}
                if r["lautstaerke"] is not None:
                    alt = r["lautstaerke"]
                    neu = round(max(alt * DUCK_FAKTOR, DUCK_MIN), 2)
                    if leiser and r["bits"] & raum_ha.MF_VOLUME_SET and neu < alt - 0.02:
                        res = _rufen(dev, "medien_befehl", x, "pegel", ende=time.monotonic() + DUCK_FRIST_S, pegel=neu)
                        if res.get("ok") is True:
                            merker = {"art": "pegel", "alt": alt, "gesetzt": neu, "name": p["name"], "am": time.time()}
                else:
                    need = raum_ha.MF_PAUSE | raum_ha.MF_PLAY
                    if pausieren and r["bits"] & need == need and r["zustand"] == "playing":
                        res = _rufen(dev, "medien_befehl", x, "pausieren", ende=time.monotonic() + DUCK_FRIST_S)
                        if res.get("ok") is True:
                            merker = {"art": "pause", "name": p["name"], "am": time.time()}
        finally:
            with _dlock:
                c = _claims.get(key)
                if merker is not None and c is not None:
                    c["merker"] = merker
                elif c is not None:                     # nichts geaendert: Anspruch wieder loesen (Mithalter bleiben)
                    c["halter"].discard(did)
                    gehalten.discard(eid)
                    if not c["halter"]:
                        _claims.pop(key, None)
        if merker is not None:
            verwerfen(uid, eid)
    return gehalten


def _arbeiten(did):
    """Faden je Display: bringt "gedaempft ja/nein" auf das, was soll sagt - in Reihenfolge, nie zwei Faeden gleichzeitig."""
    while True:
        with _dlock:
            d = _duck.get(did)
            if d is None:
                return
            soll = d["soll"] and time.monotonic() < d["bis"]
            if soll and not d["angewandt"]:
                tun = "duck"
            elif not soll and d["angewandt"] and not d["wartet"]:
                tun = "rueck"
            else:
                d["arbeit"] = False
                if not d["soll"] and not d["angewandt"]:
                    _duck.pop(did, None)
                return
            uid, raum_name = d["uid"], d["raum"]
        if tun == "duck":
            e = raum_ki._eigene_einst(uid, did)
            dev = {"id": did, "uid": uid, "raum": raum_name, "name": "", "einstellungen": e or {}}
            sp = _absenken(did, uid, dev) if e is not None and (ducking_an(e) or ducking_pause_an(e)) else set()
            with _dlock:
                d["sp"], d["angewandt"] = sp, True
            _persist(did, uid)
        else:
            sp = set(d["sp"])
            rest = _rueck(did, uid, sp) if sp else set()
            with _dlock:
                d["sp"] = rest
                if rest:                                 # HA nicht erreichbar: der Waechter versucht es spaeter noch einmal
                    d["wartet"], d["retry"], d["seit"] = True, time.monotonic() + DUCK_RETRY_S, d["seit"] or time.monotonic()
                else:
                    d["angewandt"], d["wartet"], d["seit"] = False, False, 0.0
            _persist(did, uid)


def melden(dev, an):
    """Wake Word / Mikro-Tipp (an=True, auch als Erneuerung waehrend der Antwort) bzw. Ende der Antwort (an=False)."""
    did = dev["id"]
    with _dlock:
        d = _duck.setdefault(did, {"uid": dev["uid"], "soll": False, "bis": 0.0, "sp": set(), "angewandt": False, "arbeit": False,
                                   "wartet": False, "retry": 0.0, "raum": "", "seit": 0.0})
        d["uid"], d["raum"] = dev["uid"], wirksamer_raum(dev) or d["raum"]
        d["soll"], d["wartet"] = bool(an), False
        if an:
            d["bis"] = time.monotonic() + DUCK_MAX_S
        start = not d["arbeit"] and d["soll"] != d["angewandt"]
        if start:
            d["arbeit"] = True
    _waechter_starten()
    if start:
        threading.Thread(target=_arbeiten, args=(did,), daemon=True, name=f"duck-{did}").start()


def _waechter_starten():
    with _dlock:
        if _sweeper and _sweeper[0].is_alive():
            return
        th = threading.Thread(target=_waechter, daemon=True, name="duck-waechter")
        _sweeper[:] = [th]
    th.start()


def _waechter():
    """Sicherheitsnetz: Ablauf von DUCK_MAX_S ohne Erneuerung -> zurueck; gescheiterte Rueckstellungen erneut versuchen."""
    while True:
        time.sleep(2.0)
        jetzt, los = time.monotonic(), []
        with _dlock:
            for did, d in list(_duck.items()):
                if d["soll"] and jetzt >= d["bis"]:
                    d["soll"] = False
                if d["soll"] or not d["angewandt"] or d["arbeit"]:
                    continue
                if d["wartet"] and jetzt - (d["seit"] or jetzt) > DUCK_AUFGEBEN_S:       # HA seit Stunden weg: aufgeben
                    for eid in d["sp"]:
                        c = _claims.get((d["uid"], eid))
                        if c:
                            c["halter"].discard(did)
                            if not c["halter"]:
                                _claims.pop((d["uid"], eid), None)
                    d.update(sp=set(), angewandt=False, wartet=False, seit=0.0, geschrieben=True)
                    los.append((did, d["uid"], True))
                elif not d["wartet"] or jetzt >= d["retry"]:
                    d["arbeit"], d["wartet"] = True, False
                    los.append((did, d["uid"], False))
        for did, uid, aufgeben in los:
            if aufgeben:
                _duck_schreiben(did, uid, {})
            else:
                threading.Thread(target=_arbeiten, args=(did,), daemon=True, name=f"duck-{did}").start()


def aufholen():
    """Beim Start von Saga: Aenderungen, die ein frueherer Lauf noch gedaempft hatte (Display-Einstellung "duck"), zurueckstellen
    (mit denselben Zeitgrenzen: Fortsetzen nur bis PAUSE_FORTSETZEN_S, Lautstaerke bis PEGEL_ZURUECK_S nach dem Ducking)."""
    try:
        with _db() as c:
            rows = c.execute("SELECT id, uid, einstellungen FROM raum_device WHERE einstellungen->'duck' IS NOT NULL").fetchall()
    except Exception as ex:  # noqa: BLE001
        print(f"raum_medien: Ducking aufholen {raum_ki._fehlerort(ex)}", flush=True)
        return
    for did, uid, e in rows:
        e = e if isinstance(e, dict) else _json_load(e, {})
        d = e.get("duck") if isinstance(e, dict) else None
        sp = d.get("sp") if isinstance(d, dict) and isinstance(d.get("sp"), dict) else {}
        gut = {}
        for k, v in sp.items():
            if isinstance(v, dict) and isinstance(v.get("am"), (int, float)) and (
                    (v.get("art") == "pause") or (v.get("art") == "pegel" and all(isinstance(v.get(x), (int, float)) for x in ("alt", "gesetzt")))):
                gut[k] = v
        with _dlock:
            for k, v in gut.items():
                c = _claims.setdefault((uid, k), {"halter": set(), "merker": v})
                c["halter"].add(did)
                if c["merker"] is None:
                    c["merker"] = v
            _duck[did] = {"uid": uid, "soll": False, "bis": 0.0, "sp": set(gut), "angewandt": bool(gut), "arbeit": False,
                          "wartet": False, "retry": 0.0, "raum": "", "seit": 0.0, "geschrieben": True}
        rest = _rueck(did, uid, set(gut)) if gut else set()
        with _dlock:
            _duck[did]["sp"] = rest
            if rest:
                _duck[did].update(wartet=True, retry=time.monotonic() + DUCK_RETRY_S, seit=time.monotonic())
            else:
                _duck[did].update(angewandt=False)
        _persist(did, uid)
        if rest:
            _waechter_starten()


def start():
    """Lebenszyklus: nach dem Start im Hintergrund aufholen (blockiert den Start nie)."""
    threading.Thread(target=aufholen, daemon=True, name="duck-aufholen").start()


def vergessen(uid, did, grund=None):
    """Display entkoppelt/gesperrt/Konto weg: gedaempfte Player gehen zurueck; Zwischenspeicher des Kontos weg. "konto_vorher" laeuft VOR
    dem Loeschen der HA-Anbindung des Kontos und wartet kurz, bis das Zurueckstellen fertig ist (danach waere HA nicht mehr erreichbar)."""
    if grund not in ("konto", "konto_vorher", "abgemeldet", "gesperrt", "entkoppelt"):
        return
    if grund != "konto_vorher":
        with _lock:
            for k in [k for k in _werte if k[0] == uid]:
                _werte.pop(k, None)
            for k in [k for k in _bilder if k[0] == uid]:
                _bilder.pop(k, None)
            _pause.pop(uid, None)
    with _dlock:
        ziele = [(i, d["uid"]) for i, d in _duck.items() if d["uid"] == uid and (did is None or i == did)]
    for i, u in ziele:
        melden({"id": i, "uid": u}, False)
    if grund == "konto_vorher":
        ende = time.monotonic() + 10.0
        while time.monotonic() < ende:
            with _dlock:
                offen = any(d["uid"] == uid and (d["arbeit"] or d["angewandt"]) for d in _duck.values())
            if not offen:
                break
            time.sleep(0.1)


raum.on_forget(vergessen)


@router.post("/api/raum/v1/ducking")
async def api_ducking(request: Request, dev: dict = Depends(raum_device)):
    """{an: bool} -> {ok, aktiv} - Wake Word/Mikro-Tipp (an) bzw. Ende der Antwort (aus); antwortet sofort."""
    raum_daten._bremse(dev)
    b = await _body(request)
    if not isinstance(b, dict) or not isinstance(b.get("an"), bool):
        return JSONResponse({"error": t("ungültige Anfrage"), "code": "raum_anfrage"}, status_code=400, headers=_NO_STORE)
    aktiv = ducking_an(dev.get("einstellungen")) or ducking_pause_an(dev.get("einstellungen"))
    if b["an"] and not aktiv:
        return JSONResponse({"ok": True, "aktiv": False}, headers=_NO_STORE)
    melden(dev, b["an"])
    return JSONResponse({"ok": True, "aktiv": aktiv}, headers=_NO_STORE)
