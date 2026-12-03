"""Raumdisplay: "Jetzt laeuft" - Mediensteuerung ueber Home Assistant, Sprache und Ducking (Bugs-DB 3051).

Welche Player: jede media_player-Entitaet, die bei DIESEM Display als Anzeige ODER als Aktion freigegeben ist (raum_ki.medien_spieler).
Die Freigabe-Logik selbst (Erlaubnis-/Sperrliste) bleibt unveraendert; wer einen Player fuer ein Display freigibt, gibt damit
auch die Wiedergabe-Steuerung frei (Medien-Steuerung gilt als harmlos). Erlaubt sind nur: abspielen, pausieren, naechster/vorheriger
Titel, lauter/leiser (und fuers Ducking volume_set mit einem Pegel, den Saga selbst berechnet) - nie Ein/Aus, play_media, select_source.
Jeder Befehl wird gegen supported_features (Bitmaske aus HA) und live gegen den Zustand (Gruppen, gesperrte Namen: raum_ha.anzeige_grund)
geprueft, nie gegen das, was das Display behauptet.

GET /api/raum/v1/zustand?kann=ha,medien (nur mit "medien" in kann; aeltere Displays bekommen nichts Neues):
  medien  [{id, name, erreichbar, zustand, titel, kuenstler, album, serie, staffel, folge, app, funktionen, lautstaerke, stumm,
            position, dauer, cover}]
          id = Kennung einer Freigabe (nie die Entitaet), funktionen = Teilmenge von abspielen/pausieren/naechste/vorherige/lauter/
          leiser (aus supported_features), position = Sekunden zum Zeitpunkt der Antwort (bei "playing" schon fortgeschrieben),
          cover = kurze Kennung des Bildes ("" = keins) fuer GET .../cover?v=<kennung>. Nie Token, Adresse oder entity_id.
  Mit "medien" entfallen in "aktionen" die Medien-Knoepfe (play/pause/weiter/zurueck/lauter/leiser/stop) und in "ha_anzeigen" die
  Player - die Kachel uebernimmt sie; Ein/Aus-Knoepfe bleiben.
GET  /api/raum/v1/medien/{id}/cover?v=  Bild (jpeg/png/webp/gif) - Saga holt entity_picture von HA (nur relative Pfade auf dem eigenen
          HA, keine Weiterleitung, hoechstens COVER_MAX Bytes, Typ nach den ersten Bytes), merkt es COVER_S Sekunden. 404 raum_kein_cover.
POST /api/raum/v1/medien/{id}/befehl {befehl: abspielen|pausieren|naechste|vorherige|lauter|leiser} -> {ok}; Rate-Limit der schreibenden
          Display-Aufrufe. 404 raum_nicht_gefunden (id nicht freigegeben), 409 raum_ha_aus, 409 raum_medien_nicht_unterstuetzt,
          502 raum_ha_fehler.
POST /api/raum/v1/ducking {an: bool} -> {ok, aktiv}  Wake Word/Mikro-Tipp (an) und Ende der Antwort (aus). Antwortet sofort, die
          Arbeit macht ein Hintergrund-Faden mit kurzer Zeitgrenze (der Wake-Word-Weg wartet nie auf HA).

Sprache: raum_schnell ("Pause", "weiter", "lauter", "leiser", "naechstes/vorheriges Lied", auch en/es) und das Werkzeug "medien" (Haiku)
rufen steuern(): Ziel ist der Player, der gerade spielt (bei "weiter" der pausierte); mehrere -> der im Raum des Displays (HA-Bereich per
POST /api/template mit area_name(), nur mit Admin-Token; exakter Abgleich mit dem Raumnamen, kein Teilstring); sonst {"status": "mehrere"} und
eine kurze Rueckfrage.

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
import threading
import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga import raum, raum_daten, raum_ha, raum_ki
from saga.core import _body, _json_load, t
from saga.raum import Abgelehnt, raum_device

router = APIRouter()

LESEN_S = 4.0                               # Zustand je (Konto, Entitaet) so lange wiederverwenden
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
_BEFEHLE = tuple(raum_ha.MEDIEN_BEFEHLE)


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


def _ansicht(p, r):
    if r is None:
        return {"id": p["id"], "name": p["name"], "erreichbar": False, "zustand": "", "titel": "", "kuenstler": "", "album": "",
                "serie": "", "staffel": None, "folge": None, "app": "", "funktionen": [], "lautstaerke": None, "stumm": False,
                "position": None, "dauer": None, "cover": ""}
    pos, dau = _position(r, None)
    return {"id": p["id"], "name": p["name"], "erreichbar": True, "zustand": r["zustand"], "titel": r["titel"],
            "kuenstler": r["kuenstler"], "album": r["album"], "serie": r["serie"], "staffel": r["staffel"], "folge": r["folge"],
            "app": r["app"], "funktionen": r["funktionen"], "lautstaerke": r["lautstaerke"], "stumm": r["stumm"],
            "position": pos, "dauer": dau, "cover": r["cover"]}


def zustand_medien(dev):
    if "medien" not in (dev.get("kann") or ()) or "ha" not in (dev.get("kann") or ()):
        return {}
    e = raum_ki._einst(dev)
    if not (e.get("ha_aktionen") or e.get("ha_anzeigen")) or not raum_ki._ha_an(dev["uid"]):
        return {"medien": []}
    return {"medien": [_ansicht(p, lesen(dev, p)) for p in raum_ki.medien_spieler(dev)]}


raum_daten.zustand_zusatz(zustand_medien)


# --- Spieler waehlen (Sprache, Ducking) --------------------------------------------------------------------------------------
def _bereiche(dev, ps, ende=None):
    """{entity_id: Bereichsname} der Player oder None, wenn HA keine liefert (Template nur mit Admin-Token)."""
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


def im_raum(dev, ps, ende=None):
    """Welche der Player stehen im Raum des Displays? Nur exakt: HA-Bereich des Players (area_name per Template, braucht einen
    Admin-Token) gleich dem Raumnamen des Displays (normalisiert), kein Teilstring, kein Name des Players. Ist der Raum des Displays
    oder der Bereich eines Players unbekannt, zaehlt dieser Player nicht. -> (Liste, sicher); sicher False = Raum oder Bereiche
    insgesamt unbekannt (dann darf nichts angefasst werden)."""
    raum_n = _flach(dev.get("raum"))
    if not raum_n:
        return [], False
    bereiche = _bereiche(dev, ps, ende)
    if bereiche is None:
        return [], False
    return [p for p in ps if _flach(bereiche.get(p["entity_id"])) == raum_n], True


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


def steuern(dev, befehl, name=None, ende=None):
    """Sprache (Schnellweg und Werkzeug): Wiedergabe steuern -> {"status", ...}
      ok       {player, satz}   ausgefuehrt
      nichts   -               kein passender Player (spielt/pausiert nichts)
      mehrere  {namen}         mehrere passen, keiner im Raum eindeutig: nachfragen
      unbekannt                name (ausdruecklich genannter Player oder Raum) steht nicht in den Freigaben dieses Displays
      fehler   {fehler}        HA nicht erreichbar, Befehl nicht unterstuetzt ...
    Ziel ohne Namen (stillschweigende Wahl): Player im Zustand playing (bei "weiter": paused); mehrere -> der im Raum (exakter
    HA-Bereich); bei lauter/leiser/naechste/vorherige zaehlt nur "playing". Mit Namen oder Raum (ausdruecklich): jeder Player dieses
    Displays, dessen Name oder HA-Bereich dazu passt - auch ohne bekannten Bereich; mehrdeutig -> der spielende, sonst Rueckfrage."""
    ende = ende if ende is not None else time.monotonic() + FRIST_S
    if befehl not in ("pausieren", "weiter", "naechste", "vorherige", "lauter", "leiser"):
        return {"status": "fehler", "fehler": t("Das hat gerade nicht geklappt.")}
    ps = raum_ki.medien_spieler(dev)
    if not ps:
        return {"status": "nichts"}
    werte = {}
    if name:
        ziele = _passende(dev, ps, name, ende)
        if not ziele:
            return {"status": "unbekannt"}
        if len(ziele) > 1:                      # mehrdeutig: unter den spielenden (bei "weiter" pausierten), sonst nachfragen
            gesucht = ("paused",) if befehl == "weiter" else ("playing", "buffering")
            aktiv = []
            for p in ziele:
                r = lesen(dev, p, ende=ende, pause=False)
                if r is not None and r["zustand"] in gesucht:
                    aktiv.append(p)
            if len(aktiv) == 1:
                ziele = aktiv
            else:
                return {"status": "mehrere", "namen": [p["name"] for p in (aktiv or ziele)][:4]}
    else:
        gesucht = ("paused",) if befehl == "weiter" else ("playing", "buffering")
        ziele = []
        for p in ps:
            if time.monotonic() >= ende:
                break
            r = lesen(dev, p, ende=ende, pause=False)
            if r is not None and r["zustand"] in gesucht:
                werte[p["id"]] = r
                ziele.append(p)
        if len(ziele) > 1:
            raum_ps, sicher = im_raum(dev, ziele, ende)
            if sicher and len(raum_ps) == 1:
                ziele = raum_ps
            elif sicher and raum_ps:
                ziele = raum_ps            # mehrere im Raum: unter denen nachfragen
        if not ziele:
            return {"status": "nichts"}
        if len(ziele) > 1:
            return {"status": "mehrere", "namen": [p["name"] for p in ziele][:4]}
    p = ziele[0]
    cmd = "abspielen" if befehl == "weiter" else befehl
    r = _rufen(dev, "medien_befehl", {"entity_id": p["entity_id"], "name": p["name"]}, cmd, ende=ende)
    if r.get("ok") is not True:
        if r.get("grund") == "nicht_unterstuetzt":
            return {"status": "fehler", "fehler": t("Das kann {name} nicht.", name=p["name"])}
        return {"status": "fehler", "fehler": raum_ki.ha_fehlertext(r.get("grund"))}
    verwerfen(dev["uid"], p["entity_id"])
    return {"status": "ok", "player": p["name"], "satz": _satz(befehl, p["name"])}


raum_ki.MEDIEN = type("Medien", (), {"steuern": staticmethod(steuern)})()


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


def befehl(dev, mid, b):
    dev, p = _spieler_von(dev, mid)
    cmd = b.get("befehl")
    if cmd not in _BEFEHLE:
        return JSONResponse({"error": t("ungültige Anfrage"), "code": "raum_anfrage"}, status_code=400, headers=_NO_STORE)
    if not raum_ki._ha_an(dev["uid"]):
        raise Abgelehnt(409, "raum_ha_aus", t("Home Assistant ist nicht eingerichtet."))
    r = _rufen(dev, "medien_befehl", {"entity_id": p["entity_id"], "name": p["name"]}, cmd,
               ende=time.monotonic() + FRIST_S)
    if r.get("ok") is not True:
        if r.get("grund") == "nicht_unterstuetzt":
            raise Abgelehnt(409, "raum_medien_nicht_unterstuetzt", t("Das kann dieser Player nicht."))
        txt = raum_ki.ha_fehlertext(r.get("grund"))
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
_duck = {}                                  # did -> {uid, soll, bis, sp: {eid: {alt, gesetzt, name}}, angewandt, arbeit}
_gedaempft = {}                             # (uid, eid) -> did - ein Player wird nur von einem Display gedaempft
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


_NETZ = ("netz", "zeit", "netz_gesperrt", "netz_adresse", "antwort")


def _zurueckstellen(uid, sp):
    """Gemerkte Aenderungen zurueck, nur wo sie noch von Saga stammen: Lautstaerke nur, wenn sie noch der gesetzte Wert ist; ein
    pausierter Player ("pause") nur, wenn er noch "paused" ist (sonst hat jemand etwas getan). -> Rest, der nicht erreichbar war."""
    rest = {}
    for eid, d in sp.items():
        dev = {"uid": uid, "id": 0}
        x = _eintrag(eid, d.get("name", ""))
        r = _rufen(dev, "medien", x, ende=time.monotonic() + DUCK_FRIST_S, wiederher=True)
        if r.get("ok") is not True:
            if r.get("grund") in _NETZ:
                rest[eid] = d
            continue                                    # Player weg/gesperrt: nichts zu tun
        if d.get("pause"):
            if r.get("zustand") != "paused":
                continue                                # jemand hat selbst gespielt, ausgeschaltet ...: nicht eingreifen
            r2 = _rufen(dev, "medien_befehl", x, "abspielen", ende=time.monotonic() + DUCK_FRIST_S, wiederher=True)
        else:
            aktuell = r.get("lautstaerke")
            if aktuell is None or abs(aktuell - d["gesetzt"]) > DUCK_TOL:
                continue                                # jemand hat selbst gedreht (oder der Player hat den Wert verloren)
            r2 = _rufen(dev, "medien_befehl", x, "pegel", ende=time.monotonic() + DUCK_FRIST_S, pegel=d["alt"], wiederher=True)
        if r2.get("ok") is not True and r2.get("grund") in _NETZ:
            rest[eid] = d
    return rest


def _absenken(did, uid, dev):
    """Spielende Player des Displays IM RAUM (exakter HA-Bereich) leiser stellen bzw. pausieren -> {eid: Merker}. Raum oder Bereich
    unbekannt: nichts. Mit volume_level und VOLUME_SET: volume_set auf DUCK_FAKTOR (alter Wert gemerkt). Ohne volume_level und mit
    PAUSE und PLAY (und Schalter "ducking_pause"): media_pause, spaeter media_play. Nie schrittweise volume_up/down."""
    if not raum_ki._ha_an(uid):
        return {}
    e = dev.get("einstellungen") or {}
    pausieren, leiser = ducking_pause_an(e), ducking_an(e)
    ps = raum_ki.medien_spieler(dev)
    spielend = []
    for p in ps:
        r = lesen(dev, p, frisch=True, ende=time.monotonic() + DUCK_FRIST_S)
        if r and r["zustand"] in ("playing", "buffering"):
            spielend.append((p, r))
    if not spielend:
        return {}
    raum_ps, sicher = im_raum(dev, [p for p, _ in spielend], time.monotonic() + DUCK_FRIST_S)
    if not sicher:
        return {}
    ids = {p["id"] for p in raum_ps}
    sp = {}
    for p, r in spielend:
        if p["id"] not in ids or r["stumm"]:
            continue
        x = {"entity_id": p["entity_id"], "name": p["name"]}
        if r["lautstaerke"] is not None:
            if not leiser or not r["bits"] & raum_ha.MF_VOLUME_SET:
                continue
            alt = r["lautstaerke"]
            neu = round(max(alt * DUCK_FAKTOR, DUCK_MIN), 2)
            if neu >= alt - 0.02:
                continue
            art, merker = ("pegel", {"alt": alt, "gesetzt": neu, "name": p["name"]})
        else:
            need = raum_ha.MF_PAUSE | raum_ha.MF_PLAY
            if not pausieren or r["bits"] & need != need or r["zustand"] != "playing":
                continue
            art, merker = ("pausieren", {"pause": True, "name": p["name"]})
        with _dlock:
            if _gedaempft.get((uid, p["entity_id"]), did) != did:
                continue                                # ein anderes Display hat ihn schon angefasst
            _gedaempft[(uid, p["entity_id"])] = did
        res = _rufen(dev, "medien_befehl", x, art, ende=time.monotonic() + DUCK_FRIST_S, **({"pegel": merker["gesetzt"]} if art == "pegel" else {}))
        if res.get("ok") is True:
            sp[p["entity_id"]] = merker
            verwerfen(uid, p["entity_id"])
        else:
            with _dlock:
                _gedaempft.pop((uid, p["entity_id"]), None)
    return sp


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
            sp = _absenken(did, uid, dev) if e is not None and (ducking_an(e) or ducking_pause_an(e)) else {}
            with _dlock:
                d["sp"], d["angewandt"] = sp, True
            if sp:
                _duck_schreiben(did, uid, sp)
        else:
            sp = dict(d["sp"])
            rest = _zurueckstellen(uid, sp) if sp else {}
            with _dlock:
                for eid in sp:
                    if eid not in rest:
                        _gedaempft.pop((uid, eid), None)
                d["sp"] = rest
                if rest:                                 # HA nicht erreichbar: der Waechter versucht es spaeter noch einmal
                    d["wartet"], d["retry"], d["seit"] = True, time.monotonic() + DUCK_RETRY_S, d["seit"] or time.monotonic()
                else:
                    d["angewandt"], d["wartet"], d["seit"] = False, False, 0.0
            _duck_schreiben(did, uid, rest)


def melden(dev, an):
    """Wake Word / Mikro-Tipp (an=True, auch als Erneuerung waehrend der Antwort) bzw. Ende der Antwort (an=False)."""
    did = dev["id"]
    with _dlock:
        d = _duck.setdefault(did, {"uid": dev["uid"], "soll": False, "bis": 0.0, "sp": {}, "angewandt": False, "arbeit": False,
                                   "wartet": False, "retry": 0.0, "raum": "", "seit": 0.0})
        d["uid"], d["raum"] = dev["uid"], dev.get("raum") or d["raum"]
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
                        _gedaempft.pop((d["uid"], eid), None)
                    d.update(sp={}, angewandt=False, wartet=False, seit=0.0)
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
    """Beim Start von Saga: Lautstaerken, die ein frueherer Lauf noch gedaempft hatte (Display-Einstellung "duck"), zurueckstellen."""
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
        sp = {k: v for k, v in sp.items() if isinstance(v, dict) and (v.get("pause") is True or all(isinstance(v.get(x), (int, float)) for x in ("alt", "gesetzt")))}
        rest = _zurueckstellen(uid, sp) if sp else {}
        if rest:
            with _dlock:
                _duck[did] = {"uid": uid, "soll": False, "bis": 0.0, "sp": rest, "angewandt": True, "arbeit": False,
                              "wartet": True, "retry": time.monotonic() + DUCK_RETRY_S, "raum": "", "seit": time.monotonic()}
                for eid in rest:
                    _gedaempft[(uid, eid)] = did
            _waechter_starten()
        else:
            _duck_schreiben(did, uid, {})


def start():
    """Lebenszyklus: nach dem Start im Hintergrund aufholen (blockiert den Start nie)."""
    threading.Thread(target=aufholen, daemon=True, name="duck-aufholen").start()


def vergessen(uid, did, grund=None):
    """Display entkoppelt/gesperrt/Konto weg: ein gedaempfter Player geht sofort zurueck; Zwischenspeicher des Kontos weg."""
    if grund not in ("konto", "abgemeldet", "gesperrt", "entkoppelt"):
        return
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
