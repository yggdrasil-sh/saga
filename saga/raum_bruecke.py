"""Raumdisplay als eigener Lautsprecher: die Saga-Bruecke (Bugs-DB 3128, Teil von 3051 Schritt 3).

Music Assistant (HA-App) -> HA-Integration "saga" (ein media_player je Display) -> Saga -> Display-Dienst saga-raum ->
Firefox-Kiosk (<audio>). Das Display (Gastnetz) spricht nur mit Saga. Saga laeuft als EIN Prozess (run.py: ein uvicorn-Server je
Port, keine Arbeiter) - Befehle, Zustand und Strom-IDs liegen deshalb im Speicher (kein Eintrag in der Datenbank; ein Neustart von
Saga verwirft offene Befehle, das Display meldet sich neu, die Integration liest den Zustand beim naechsten Abruf).

HA-Seite (API-Token sga_ mit dem engen Bereich "raum_medien", nur Displays des Token-Kontos):
  GET  /api/v1/raum/displays                 -> {displays: [{id, name, raum, zustand, lautstaerke, stumm, position,
                                                  position_aktualisiert, dauer, medien, titel, kuenstler, album, bild, online,
                                                  letzter_kontakt, deckel}]}
       zustand: idle | playing | paused | off | unavailable (nicht erreichbar); raum = wirksamer Raum (suggested_area);
       medien = kurze Kennung des laufenden Stroms (nie die Upstream-Adresse); position + position_aktualisiert (Unix-Zeit des
       Meldezeitpunkts) fuer media_position_updated_at; bild = Cover-Adresse aus den Metadaten (Saga ruft sie nie ab - die
       Integration gibt sie HA als media_image_url, HA holt sie selbst); deckel = Lautstaerke-Deckel der Ruhezeit oder null.
  POST /api/v1/raum/displays/{id}/befehl     {befehl: play_media|play|pause|stop|volume_set|volume_mute, ...}
       play_media {url, media_type, metadata?: {title, artist, album, duration, imageUrl}}; volume_set {level 0..1};
       volume_mute {muted}. Fehler: 400 raum_anfrage/raum_url, 403 raum_url_ziel, 404 raum_nicht_gefunden (fremdes oder unbekanntes
       Display - gleiche Antwort), 409 raum_offline, 429 raum_zu_viele.
Display-Seite (sgr_, unter /api/raum/v1/medien/):
  GET  befehle?nach=<n>&epoche=<e>   Long-Poll bis POLL_S (25 s), antwortet sofort bei einem neuen Befehl:
       {epoche, befehle: [{n, art, ...}], deckel, jetzt}. Befehle haben fortlaufende Nummern (je Display); "nach" quittiert alle bis n.
       Ein anderer "epoche" (Saga neu gestartet) heisst: Nummern fangen von vorn an. Befehle verfallen nach BEFEHL_TTL_S (60 s) -
       ein zu spaet abgeholtes play_media startet nie verspaetet laut. play_media {strom, typ, titel, kuenstler, album, dauer,
       lautstaerke, gueltig_s}: ein neues play_media ersetzt aeltere, noch nicht abgeholte Transportbefehle (stop/play/pause).
  POST meldung  {state: idle|playing|paused|buffering|off, position, duration, volume, muted, fehler, strom} -> {ok}
  GET  strom/{id}   der Strom selbst (Proxy, siehe unten)

Stream-Proxy: play_media legt eine zufaellige Strom-ID an (secrets, an genau dieses Display gebunden, hoechstens ein Strom je
Display - ein neuer ersetzt den alten sofort, laufende Verbindungen des alten enden). Das Display ruft GET .../strom/<id>; Saga holt
die Adresse und reicht durch. Schutz: nur http/https; Schema, Host UND Port muessen genau der HA-Adresse des Kontos oder der
eingestellten Music-Assistant-Adresse entsprechen (relative HA-Pfade werden gegen die HA-Adresse aufgeloest), keine Zugangsdaten in
der Adresse; verbunden wird nur mit den aufgeloesten Adressen dieser beiden Endpunkte (netguard, kein DNS-Rebinding); keine
Weiterleitungen; das HA-Token wird NIE mitgeschickt; nur audio/* und application/ogg ohne Content-Encoding; Verbindungs-, Leerlauf-
(30 s ohne Daten), Gesamtzeit (6 h) und Byte-Grenze (2 GB); Range nur als einfacher Bytebereich. Adresse und ID stehen nie im Log.

Ruhezeit: von NACHT_VON bis NACHT_BIS Uhr (Serverzeit, saga.core.TZ) gilt ein Lautstaerke-Deckel NACHT_MAX (0..1): volume_set darueber
wird gekappt, play_media startet nie lauter, das Display bekommt "deckel" mit jeder Antwort und stellt sich selbst darauf zurueck.
Ducking des eigenen Lautsprechers (Wake Word) macht das Display lokal; Saga ruft dafuer nie volume_set in HA (raum_medien)."""
import asyncio
import hashlib
import os
import re
import secrets
import threading
import time
from collections import deque
from datetime import datetime
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from db import clean_line, connect as _db
from saga import apitok, netguard, raum, raum_ha
from saga.core import TZ, _body, t
from saga.raum import Abgelehnt, raum_device

router = APIRouter()

SCOPE_API = "raum_medien"
_NO_STORE = {"Cache-Control": "no-store"}

EPOCHE = secrets.token_hex(4)                       # aendert sich mit jedem Start von Saga
POLL_S = float(os.environ.get("SAGA_RAUM_POLL_S") or 25.0)           # Testhaken (kurze Zeiten), im Betrieb nicht setzen
BEFEHL_TTL_S = float(os.environ.get("SAGA_RAUM_BEFEHL_TTL_S") or 60.0)
ONLINE_S = 90.0                                     # so lange gilt ein Display nach dem letzten Kontakt als erreichbar
MELDUNG_S = 90.0                                    # eine Zustandsmeldung "playing/paused" ohne Erneuerung gilt so lange
BEFEHLE_MAX = 20                                    # offene Befehle je Display
POLLER_MAX = 3                                      # gleichzeitige Long-Polls je Display
URL_MAX = 2000
TEXT_MAX = 120
STROM_MAX_S = float(os.environ.get("SAGA_RAUM_STROM_MAX_S") or 6 * 3600.0)     # Gesamtzeit eines Stroms (und der ID)
STROM_BYTES = int(os.environ.get("SAGA_RAUM_STROM_BYTES") or 2 * 1024 ** 3)   # Byte-Deckel je Verbindung
STROM_IDLE_S = float(os.environ.get("SAGA_RAUM_STROM_IDLE_S") or 30.0)        # ohne Daten -> Ende
STROM_CONNECT_S = 10.0
STROM_OEFFNEN_MAX = 30                              # Verbindungen je Strom-ID (neu verbinden, Range-Anfragen)
STROM_PARALLEL = 6                                  # gleichzeitige Strom-Verbindungen im ganzen Server
AUDIO_TYPEN = ("application/ogg",)
RATE_BEFEHL = (60, 60.0)                            # Befehle der Integration je Display: n je Sekunden
RATE_MELDUNG = (120, 60.0)
RATE_STROM = (30, 60.0)
NACHT_VON, NACHT_BIS, NACHT_MAX = 22, 7, 0.25       # Ruhezeit (Uhr, Serverzeit) und Lautstaerke-Deckel darin
LAUTSTAERKE_START = 0.4
STAENDE = frozenset({"idle", "playing", "paused", "buffering", "off"})
_RANGE_RX = re.compile(r"bytes=(\d{1,15})-(\d{0,15})")
_SID_RX = re.compile(r"[A-Za-z0-9_-]{16,64}")

_lock = threading.Lock()
_disp = {}                                          # display-id -> _D
_rate, _rate_lock = {}, threading.Lock()
_parallel = threading.BoundedSemaphore(STROM_PARALLEL)


class _D:
    """Zustand eines Displays im Speicher."""

    def __init__(self, did, uid):
        self.did, self.uid = did, uid
        self.seq = 0
        self.befehle = []                           # [{n, art, t (monotonic), ...}]
        self.soll = LAUTSTAERKE_START               # Lautstaerke (Basis, ohne Ducking), 0..1
        self.stumm = False
        self.meld = None                            # letzte Zustandsmeldung {state, position, dauer, vol, muted, fehler, am, mono}
        self.strom = None                           # {id, url, art, bis, oeffnungen, verb, kennung}
        self.meta = {}
        self.kontakt = 0.0                          # monotonic: letzter Kontakt (Long-Poll, Meldung, Strom)
        self.kontakt_zeit = 0.0                     # time.time() dazu
        self.pollers = 0
        self.ev = None                              # asyncio.Event (nur in der Event-Schleife anfassen)


def _holen(did, uid):
    with _lock:
        d = _disp.get(did)
        if d is None or d.uid != uid:
            d = _disp[did] = _D(did, uid)
        return d


def _kontakt(d):
    d.kontakt, d.kontakt_zeit = time.monotonic(), time.time()


def _bremse(key, grenze):
    n, s = grenze
    now = time.monotonic()
    with _rate_lock:
        q = _rate.setdefault(key, deque())
        while q and q[0] <= now - s:
            q.popleft()
        if len(q) >= n:
            return False
        q.append(now)
        if len(_rate) > 5000:
            for k in [k for k, v in _rate.items() if not v or v[-1] <= now - 300]:
                _rate.pop(k, None)
    return True


def _zu_viele():
    return Abgelehnt(429, "raum_zu_viele", t("Zu viele Anfragen – bitte kurz warten."))


def _anfrage_fehler(code="raum_anfrage", msg=None, status=400):
    return Abgelehnt(status, code, msg or t("ungültige Anfrage"))


def _fehler_json(ex):
    return JSONResponse({"error": str(ex.msg), "code": ex.code}, status_code=ex.status, headers=_NO_STORE)


# --- Ruhezeit ------------------------------------------------------------------------------------------------------------
def _stunde():
    v = os.environ.get("SAGA_RAUM_NACHT_STUNDE")        # Testhaken: feste Uhrzeit, im Betrieb nicht setzen
    if v and v.isdigit() and int(v) < 24:
        return int(v)
    return datetime.now(TZ).hour


def deckel():
    """Lautstaerke-Deckel der Ruhezeit (0..1) oder None."""
    h = _stunde()
    nacht = (h >= NACHT_VON or h < NACHT_BIS) if NACHT_VON > NACHT_BIS else (NACHT_VON <= h < NACHT_BIS)
    return NACHT_MAX if nacht else None


def _gekappt(level):
    c = deckel()
    return level if c is None else min(level, c)


# --- Befehle -------------------------------------------------------------------------------------------------------------
_TRANSPORT = ("play_media", "play", "pause", "stop")


def _aufraeumen(d, now=None):
    now = time.monotonic() if now is None else now
    d.befehle = [b for b in d.befehle if now - b["t"] < BEFEHL_TTL_S][-BEFEHLE_MAX:]


def _strom_beenden(d):
    """Strom und Metadaten des Displays verwerfen (ID wird ungueltig, laufende Verbindungen enden)."""
    d.strom = None
    d.meta = {}


def _einreihen(d, art, ersetzt=(), **daten):
    """Befehl mit der naechsten Nummer anhaengen (ersetzt noch nicht abgeholte Befehle der Arten in ersetzt), Display wecken."""
    _aufraeumen(d)
    if ersetzt:
        d.befehle = [b for b in d.befehle if b["art"] not in ersetzt]
    d.seq += 1
    d.befehle.append(dict(daten, n=d.seq, art=art, t=time.monotonic()))
    d.befehle = d.befehle[-BEFEHLE_MAX:]
    if d.ev is not None:
        d.ev.set()
    return d.seq


def _befehl_aus(b, now):
    """Befehl -> Form fuers Display (nie interne Felder)."""
    rest = max(0, int(BEFEHL_TTL_S - (now - b["t"])))
    out = {"n": b["n"], "art": b["art"], "gueltig_s": rest}
    for k in ("strom", "typ", "titel", "kuenstler", "album", "dauer", "lautstaerke", "level", "muted"):
        if k in b:
            out[k] = b[k]
    return out


def _faellig(d, nach):
    now = time.monotonic()
    if nach > d.seq:
        nach = 0                                  # Nummer aus einer fremden Zaehlung: alles noch offene liefern
    _aufraeumen(d, now)
    d.befehle = [b for b in d.befehle if b["n"] > nach or nach > d.seq]   # quittierte weg (nach > seq: Display kennt eine alte Epoche)
    neu = [b for b in d.befehle if b["n"] > nach]
    return [_befehl_aus(b, now) for b in neu]


def _antwort(d, befehle):
    c = deckel()
    return {"epoche": EPOCHE, "befehle": befehle, "deckel": c, "jetzt": round(time.time(), 1)}


def _int(v, lo=0, hi=2 ** 53):
    try:
        n = int(v)
    except (TypeError, ValueError):
        return lo
    return n if lo <= n <= hi else lo


@router.get("/api/raum/v1/medien/befehle")
async def api_befehle(request: Request, dev: dict = Depends(raum_device)):
    """Long-Poll des Displays: antwortet sofort bei einem Befehl mit Nummer > nach, sonst nach POLL_S mit einer leeren Liste."""
    nach = _int(request.query_params.get("nach"))
    if request.query_params.get("epoche", "") != EPOCHE:
        nach = 0
    d = _holen(dev["id"], dev["uid"])
    if d.pollers >= POLLER_MAX:
        return _fehler_json(_zu_viele())
    d.pollers += 1
    try:
        ende = time.monotonic() + POLL_S
        if d.ev is None:
            d.ev = asyncio.Event()
        while True:
            _kontakt(d)
            d.ev.clear()                              # erst loeschen, dann pruefen: ein Befehl dazwischen setzt es wieder
            neu = _faellig(d, nach)
            if neu:
                return JSONResponse(_antwort(d, neu), headers=_NO_STORE)
            rest = ende - time.monotonic()
            if rest <= 0:
                return JSONResponse(_antwort(d, []), headers=_NO_STORE)
            try:
                await asyncio.wait_for(d.ev.wait(), min(rest, 5.0))
            except asyncio.TimeoutError:
                pass
    finally:
        d.pollers -= 1
        _kontakt(d)


# --- Zustandsmeldung des Displays ------------------------------------------------------------------------------------------
def _zahl(v, lo, hi):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and lo <= v <= hi else None


def _meldung(dev, b):
    if not _bremse(("m", dev["id"]), RATE_MELDUNG):
        raise _zu_viele()
    state = b.get("state")
    if state not in STAENDE:
        raise _anfrage_fehler()
    fehler = clean_line(b["fehler"])[:80].strip() if isinstance(b.get("fehler"), str) else ""
    vol, pos, dau = _zahl(b.get("volume"), 0, 1), _zahl(b.get("position"), 0, 1e7), _zahl(b.get("duration"), 0, 1e7)
    sid = b.get("strom") if isinstance(b.get("strom"), str) else ""
    d = _holen(dev["id"], dev["uid"])
    _kontakt(d)
    with _lock:
        st = d.strom
        if sid and (st is None or not secrets.compare_digest(sid.encode("utf-8", "replace"), st["id"].encode())):
            return {"ok": True, "veraltet": True}     # Meldung eines ersetzten/beendeten Stroms: ignorieren
        d.meld = {"state": state, "position": pos, "dauer": dau, "vol": vol, "muted": b.get("muted") is True,
                  "fehler": fehler, "am": time.time(), "mono": time.monotonic()}
        if vol is not None:
            d.soll = vol
        d.stumm = b.get("muted") is True
        if state in ("idle", "off") and not fehler:    # sauber zu Ende (oder gestoppt): ID gilt nicht mehr
            _strom_beenden(d)
    return {"ok": True}


@router.post("/api/raum/v1/medien/meldung")
async def api_meldung(request: Request, dev: dict = Depends(raum_device)):
    b = await _body(request)
    if b is None:
        return _fehler_json(_anfrage_fehler())
    try:
        return JSONResponse(await run_in_threadpool(_meldung, dev, b), headers=_NO_STORE)
    except Abgelehnt as ex:
        return _fehler_json(ex)


# --- HA-Seite --------------------------------------------------------------------------------------------------------------
def _online(d):
    return d is not None and (d.pollers > 0 or time.monotonic() - d.kontakt < ONLINE_S)


def _ansicht(dev, d):
    dauer_meta = (d.meta or {}).get("dauer") if d else None
    online = _online(d)
    if not online and dev.get("last_seen") and time.time() - dev["last_seen"] < ONLINE_S:
        online = True                                 # nach einem Neustart von Saga: DB-Kontakt (zaehlt auch /zustand)
    m = d.meld if d else None
    zustand = "idle"
    if not online:
        zustand = "unavailable"
    elif m and time.monotonic() - m["mono"] < MELDUNG_S:
        zustand = {"buffering": "playing"}.get(m["state"], m["state"])
    elif m and m["state"] == "off":
        zustand = "off"
    laeuft = zustand in ("playing", "paused")
    vol = m["vol"] if m and m["vol"] is not None else (d.soll if d else LAUTSTAERKE_START)
    meta = (d.meta if d and laeuft else {}) or {}
    st = d.strom if d else None
    return {"id": dev["id"], "name": raum.anzeigename(dev["name"], dev["raum"]) or raum.wirksamer_raum(dev) or dev["name"],
            "raum": raum.wirksamer_raum(dev), "zustand": zustand,
            "lautstaerke": round(vol, 2), "stumm": bool(m["muted"]) if m else bool(d.stumm if d else False),
            "position": m["position"] if m and laeuft else None, "position_aktualisiert": round(m["am"], 1) if m and laeuft else None,
            "dauer": (m["dauer"] if m and m["dauer"] else dauer_meta) if laeuft else None,
            "medien": st["kennung"] if st and laeuft else "", "titel": meta.get("titel", ""), "kuenstler": meta.get("kuenstler", ""),
            "album": meta.get("album", ""), "bild": meta.get("bild", ""), "online": online,
            "letzter_kontakt": round(d.kontakt_zeit, 1) if d and d.kontakt_zeit else dev.get("last_seen"), "deckel": deckel()}


def _displays(uid):
    with _db() as c:
        # 3255: nur Displays - ein Echo-Dot (art 'echo') ist kein Lautsprecher dieser Bruecke (Musik dort ueber Sendspin)
        rows = c.execute(f"SELECT {raum._COLS} FROM raum_device WHERE uid=? AND NOT gesperrt AND art='display' ORDER BY id",
                         (uid,)).fetchall()
    return [raum._row(r) for r in rows]


def _liste(uid):
    if not raum.darf_koppeln(uid):
        raise Abgelehnt(403, raum.CODE_NICHT_ERLAUBT, t("Raumdisplays sind für dein Konto nicht freigegeben."))
    devs = _displays(uid)
    with _lock:
        ds = {x["id"]: _disp.get(x["id"]) for x in devs}
    return [_ansicht(x, ds[x["id"]]) for x in devs]


async def _ha_tok(request):
    tok, err = await run_in_threadpool(apitok.authed, request, False, SCOPE_API)
    return tok, err


@router.get("/api/v1/raum/displays")
async def api_ha_liste(request: Request):
    tok, err = await _ha_tok(request)
    if err is not None:
        return err
    try:
        return JSONResponse({"displays": await run_in_threadpool(_liste, tok.uid)}, headers=_NO_STORE)
    except Abgelehnt as ex:
        return _fehler_json(ex)


def _text(v, n=TEXT_MAX):
    return clean_line(v)[:n].strip() if isinstance(v, str) else ""


def _metadaten(m):
    m = m if isinstance(m, dict) else {}
    bild = m.get("imageUrl") if isinstance(m.get("imageUrl"), str) else ""
    if not re.fullmatch(r"https?://[!-~]{1,490}", bild):
        bild = ""
    return {"titel": _text(m.get("title")), "kuenstler": _text(m.get("artist")), "album": _text(m.get("album")),
            "dauer": _zahl(m.get("duration"), 1, 1e7), "bild": bild}


def url_pruefen(uid, raw):
    """Adresse eines play_media -> absolute, normalisierte Adresse. Nur Schema, Host UND Port der HA-Adresse des Kontos oder der
    Music-Assistant-Adresse (exakt); ein Pfad mit "/" am Anfang gilt gegen die HA-Adresse; keine Zugangsdaten. Wirft Abgelehnt."""
    if not isinstance(raw, str) or not raw or len(raw) > URL_MAX or "\\" in raw or "#" in raw or \
            any(ord(c) <= 32 or ord(c) == 127 for c in raw):
        raise _anfrage_fehler("raum_url", t("Ungültige Adresse."))
    z = raum_ha._zeile(uid)
    if not z or not (z["url"] or z["ma_url"]):
        raise Abgelehnt(409, "raum_ha_aus", t("Home Assistant ist nicht eingerichtet."))
    if raw.startswith("/"):
        if raw.startswith("//") or not z["url"]:
            raise _anfrage_fehler("raum_url", t("Ungültige Adresse."))
        raw = z["url"] + raw
    try:
        u = urlsplit(raw)
        port = u.port
    except ValueError:
        raise _anfrage_fehler("raum_url", t("Ungültige Adresse.")) from None
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host or u.username is not None or u.password is not None or "@" in u.netloc:
        raise _anfrage_fehler("raum_url", t("Ungültige Adresse."))
    ziel = (u.scheme, host, port or (443 if u.scheme == "https" else 80))
    erlaubt = {e for e in (raum_ha.endpunkt(z["url"]), raum_ha.endpunkt(z["ma_url"])) if e}
    if ziel not in erlaubt:
        raise Abgelehnt(403, "raum_url_ziel", t("Diese Adresse ist nicht freigegeben: nur Home Assistant und Music Assistant."))
    hp = f"[{host}]" if ":" in host else host
    std = 443 if u.scheme == "https" else 80
    return f"{u.scheme}://{hp}" + ("" if ziel[2] == std else f":{ziel[2]}") + (u.path or "/") + (("?" + u.query) if u.query else "")


async def _befehl_ha(tok, did, b):
    if not _bremse(("b", tok.uid, did), RATE_BEFEHL):     # je Konto: fremde Tokens leeren nie die Bremse eines fremden Displays
        raise _zu_viele()
    art = b.get("befehl")
    if art not in ("play_media", "play", "pause", "stop", "volume_set", "volume_mute"):
        raise _anfrage_fehler()
    devs = await run_in_threadpool(_displays, tok.uid)
    dev = next((x for x in devs if x["id"] == did), None)
    if dev is None or not await run_in_threadpool(raum.darf_koppeln, tok.uid):
        raise Abgelehnt(404, "raum_nicht_gefunden", "not found")           # fremdes, gesperrtes und unbekanntes Display: gleiche Antwort
    d = _holen(did, tok.uid)
    online = _online(d) or bool(dev["last_seen"] and time.time() - dev["last_seen"] < ONLINE_S)
    if not online:
        raise Abgelehnt(409, "raum_offline", t("Das Display ist gerade nicht erreichbar."))
    if art == "play_media":
        url = await run_in_threadpool(url_pruefen, tok.uid, b.get("url"))
        meta = _metadaten(b.get("metadata"))
        if b.get("media_type") is not None and (not isinstance(b["media_type"], str) or len(b["media_type"]) > 40):
            raise _anfrage_fehler()
        sid = secrets.token_urlsafe(24)
        with _lock:
            d.strom = {"id": sid, "url": url, "bis": time.monotonic() + STROM_MAX_S, "oeffnungen": 0, "verb": 0,
                       "kennung": hashlib.sha256(url.encode()).hexdigest()[:12]}
            d.meta = meta
            # Zustand des alten Stroms gilt nicht mehr; bis das Display meldet (hoechstens 20 s) steht "playing" bei Position 0 -
            # sonst saehe Music Assistant kurz "idle" und hielte den Titel fuer beendet
            jetzt = time.monotonic()
            d.meld = {"state": "buffering", "position": 0.0, "dauer": None, "vol": None, "muted": d.stumm, "fehler": "",
                      "am": time.time(), "mono": jetzt - MELDUNG_S + 20.0}
            lvl = round(_gekappt(d.soll), 2)
            n = _einreihen(d, "play_media", ersetzt=_TRANSPORT, strom=sid, typ="music", titel=meta["titel"],
                           kuenstler=meta["kuenstler"], album=meta["album"], dauer=meta["dauer"], lautstaerke=lvl)
        return {"ok": True, "n": n, "medien": d.strom["kennung"]}
    with _lock:
        if art == "stop":
            _strom_beenden(d)
            d.meld = None
            n = _einreihen(d, "stop", ersetzt=_TRANSPORT)
        elif art in ("play", "pause"):
            n = _einreihen(d, art, ersetzt=("play", "pause"))
        elif art == "volume_set":
            lv = _zahl(b.get("level"), 0, 1)
            if lv is None:
                raise _anfrage_fehler()
            lv = round(_gekappt(lv), 2)
            d.soll = lv
            n = _einreihen(d, "volume_set", ersetzt=("volume_set",), level=lv)
        else:
            if not isinstance(b.get("muted"), bool):
                raise _anfrage_fehler()
            d.stumm = b["muted"]
            n = _einreihen(d, "volume_mute", ersetzt=("volume_mute",), muted=b["muted"])
    return {"ok": True, "n": n}


@router.post("/api/v1/raum/displays/{did}/befehl")
async def api_ha_befehl(did: int, request: Request):
    tok, err = await _ha_tok(request)
    if err is not None:
        return err
    b = await _body(request)
    if b is None:
        return _fehler_json(_anfrage_fehler())
    try:
        return JSONResponse(await _befehl_ha(tok, did, b), headers=_NO_STORE)
    except Abgelehnt as ex:
        return _fehler_json(ex)


# --- Stream-Proxy ----------------------------------------------------------------------------------------------------------
class _StromFehler(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


def _typ_ok(ct):
    base = (ct or "").split(";", 1)[0].strip().lower()
    return base.startswith("audio/") and len(base) > 6 or base in AUDIO_TYPEN


def _ziele(z):
    """Erlaubte Endpunkte des Kontos -> {(scheme, host, port): {ip, ...}} (HA: gepinnte Adressen, MA: jetzt aufgeloest)."""
    out = {}
    if z["url"] and z["pinned"]:
        _, sc, h, p = raum_ha.url_zerlegen(z["url"])
        out[(sc, h, p)] = {str(raum_ha._ip(x)) for x in z["pinned"] if raum_ha._ip(x) is not None}
    if z["ma_url"]:
        try:
            sc, h, p, ips = raum_ha.ziel_pruefen(z["ma_url"])
        except raum_ha.HaFehler:
            raise _StromFehler(502, "raum_strom_ziel") from None
        out.setdefault((sc, h, p), set()).update(str(raum_ha._ip(x)) for x in ips)
    return out


def _oeffnen(uid, url, rng):
    """Verbindung zum Upstream aufbauen -> (client, antwort, Content-Type). Wirft _StromFehler. Das HA-Token geht nie mit."""
    z = raum_ha._zeile(uid)
    if not z:
        raise _StromFehler(409, "raum_ha_aus")
    ziele = _ziele(z)
    try:
        u = urlsplit(url)
        key = (u.scheme, (u.hostname or "").lower(), u.port or (443 if u.scheme == "https" else 80))
    except ValueError:
        raise _StromFehler(400, "raum_url") from None
    if key not in ziele or u.username is not None or u.password is not None or not ziele[key]:
        raise _StromFehler(403, "raum_url_ziel")
    scheme, host, port = key
    ips = ziele[key]

    def ip_ok(ip, h, p):
        a = raum_ha._ip(ip)
        return a is not None and str(a) in ips and str(h).lower().strip("[]") == host and int(p) == port and \
            raum_ha._ziel_ok(scheme, host, port, str(a)) is None

    def nur_ziel(req):                               # jede Anfrage nur an genau diesen Endpunkt, ohne Zugangsdaten
        x = req.url
        if x.scheme != scheme or (x.host or "").lower() != host or (x.port or (443 if x.scheme == "https" else 80)) != port or x.userinfo:
            raise httpx.UnsupportedProtocol("nicht erlaubt")

    cl = netguard.guarded_client(ip_ok, follow_redirects=False, trust_env=False,
                                 timeout=httpx.Timeout(STROM_IDLE_S, connect=STROM_CONNECT_S),
                                 event_hooks={"request": [nur_ziel]})
    try:
        h = {"Accept": "audio/*", "Accept-Encoding": "identity", "User-Agent": "Saga-Raum"}     # nie Authorization
        if rng:
            h["Range"] = rng
        r = cl.send(cl.build_request("GET", url, headers=h), stream=True)
    except netguard.Blocked:
        cl.close()
        raise _StromFehler(502, "raum_strom_ziel") from None
    except httpx.TimeoutException:
        cl.close()
        raise _StromFehler(504, "raum_strom_zeit") from None
    except httpx.HTTPError as ex:
        cl.close()
        if isinstance(ex.__cause__, netguard.Blocked) or isinstance(ex.__context__, netguard.Blocked) or "nicht freigegeben" in str(ex):
            raise _StromFehler(502, "raum_strom_ziel") from None
        raise _StromFehler(502, "raum_strom_netz") from None
    try:
        if 300 <= r.status_code < 400:
            raise _StromFehler(502, "raum_strom_weiterleitung")
        if r.status_code not in (200, 206):
            raise _StromFehler(502, "raum_strom_upstream")
        ct = r.headers.get("content-type", "")
        if not _typ_ok(ct):
            raise _StromFehler(502, "raum_strom_typ")
        if r.headers.get("content-encoding", "identity").strip().lower() not in ("", "identity"):
            raise _StromFehler(502, "raum_strom_typ")
    except _StromFehler:
        r.close()
        cl.close()
        raise
    return cl, r, ct


class _Offen:
    """Upstream-Verbindung samt Platz im Parallel-Zaehler - wird genau einmal freigegeben (Ende des Stroms, Abbruch des Displays,
    oder der Antwortkoerper wurde nie gelesen: dann beim Aufraeumen des Objekts)."""

    def __init__(self, cl, r):
        self.cl, self.r, self.zu, self._l = cl, r, False, threading.Lock()

    def schliessen(self):
        with self._l:
            if self.zu:
                return
            self.zu = True
        try:
            self.r.close()
        finally:
            try:
                self.cl.close()
            finally:
                _parallel.release()

    def __del__(self):
        try:
            self.schliessen()
        except Exception:  # noqa: BLE001 - beim Beenden des Prozesses egal
            pass


def _strom_gen(offen, d, st, verb, ende):
    """Daten durchreichen, bis Upstream endet, der Strom ersetzt/gestoppt wird, die Zeit/Byte-Grenze erreicht ist oder
    STROM_IDLE_S lang nichts kommt (httpx-Lesezeitgrenze)."""
    total = 0
    try:
        for chunk in offen.r.iter_raw():
            if not chunk:
                continue
            if time.monotonic() > ende or d.strom is not st or st["verb"] != verb:
                break
            total += len(chunk)
            if total > STROM_BYTES:
                break
            yield chunk
    except (httpx.HTTPError, OSError):
        pass
    finally:
        offen.schliessen()


@router.get("/api/raum/v1/medien/strom/{sid}")
async def api_strom(sid: str, request: Request, dev: dict = Depends(raum_device)):
    """Der Strom des Displays (Proxy). 404 raum_strom_unbekannt (unbekannt, abgelaufen, ersetzt, fremdes Display)."""
    if not _bremse(("s", dev["id"]), RATE_STROM):
        return _fehler_json(_zu_viele())
    d = _disp.get(dev["id"])
    with _lock:
        st = d.strom if d else None
        gueltig = st is not None and _SID_RX.fullmatch(sid) and secrets.compare_digest(sid, st["id"]) and \
            time.monotonic() < st["bis"] and st["oeffnungen"] < STROM_OEFFNEN_MAX
        if not gueltig:
            return _fehler_json(Abgelehnt(404, "raum_strom_unbekannt", "not found"))
        st["oeffnungen"] += 1
        st["verb"] += 1                               # neuere Verbindung: aeltere des Displays enden
        verb, url = st["verb"], st["url"]
    rng = request.headers.get("range", "")
    if rng and not _RANGE_RX.fullmatch(rng.strip()):
        rng = ""                                      # nur ein einfacher Bytebereich wird durchgereicht
    if not _parallel.acquire(blocking=False):
        return _fehler_json(Abgelehnt(503, "raum_strom_voll", t("Zu viele Anfragen – bitte kurz warten.")))
    try:
        cl, r, ct = await run_in_threadpool(_oeffnen, dev["uid"], url, rng.strip())
    except _StromFehler as ex:
        _parallel.release()
        print(f"raum_bruecke: Display {dev['id']} Strom {ex.code}", flush=True)
        return _fehler_json(Abgelehnt(ex.status, ex.code, t("Der Strom ist nicht erreichbar.")))
    except Exception:
        _parallel.release()
        raise
    with _lock:
        if d.strom is not st or st["verb"] != verb:   # waehrenddessen ersetzt/gestoppt
            _Offen(cl, r).schliessen()
            return _fehler_json(Abgelehnt(404, "raum_strom_unbekannt", "not found"))
    _kontakt(d)
    h = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    for k in ("content-range", "accept-ranges", "content-length"):
        v = r.headers.get(k)
        if v and re.fullmatch(r"[0-9a-z /*-]{1,60}", v.lower()):
            h[k.title()] = v
    try:
        if int(h.get("Content-Length", "0")) > STROM_BYTES:
            raise ValueError
    except ValueError:
        h.pop("Content-Length", None)
    ende = min(st["bis"], time.monotonic() + STROM_MAX_S)
    return StreamingResponse(_strom_gen(_Offen(cl, r), d, st, verb, ende), status_code=r.status_code, media_type=ct, headers=h)


# --- Aufraeumen ------------------------------------------------------------------------------------------------------------
def vergessen(uid, did, grund=None):
    """Display entkoppelt/gesperrt/abgemeldet oder Konto weg: Befehle, Zustand und Strom verwerfen."""
    if grund not in ("konto", "konto_vorher", "abgemeldet", "gesperrt", "entkoppelt"):
        return
    with _lock:
        for k in [k for k, d in _disp.items() if d.uid == uid and (did is None or k == did)]:
            d = _disp.pop(k)
            d.strom, d.befehle = None, []


raum.on_forget(vergessen)
