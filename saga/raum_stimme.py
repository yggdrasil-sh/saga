"""Raumdisplay: Stimme von ElevenLabs statt der lokalen Stimme (Ticket 3172, Server-Teil).

Das Display (Sprach-Rechner ohne Netz, Gastnetz) erreicht nur Saga. Deshalb halten Schluessel, ElevenLabs-Aufruf,
Zaehler und Obergrenze der Server; Zeitgrenze (1,5 s bis zum ersten Ton) und Rueckfall auf die lokale Stimme (Piper)
entscheidet das Display. Standard bleibt "lokal".

Je Konto (user_kv, keine Migration; Schluessel gehoert der Person, nicht dem Display):
  raum.stimme          {"key": "enc:...", "voice_id", "limit_tag", "limit_monat"} - Schluessel mit auth._enc, wird nie
                       zurueckgegeben (nur has_key), steht nie im Log.
  raum.stimme_zaehler  {"tag_datum", "tag", "monat_id", "monat"} - gezaehlte Zeichen; Wechsel von Tag/Monat (Zeitzone des
                       Servers, core.TZ) setzt zurueck.
  GET/PUT /api/settings/raum/stimme (Sitzung + X-Saga): {elevenlabs: {has_key, voice_id, voice_standard, model, limit_tag,
  limit_monat, zaehler}}; PUT {api_key?, voice_id?, limit_tag?, limit_monat?} (api_key "" loescht den Schluessel, voice_id ""
  = allgemeine Standardstimme STANDARD_VOICE, fehlend = unveraendert; Grenze null oder 0 = keine). Eigene Sätze des
  Displays (Timer, Fehler, "nicht verstanden") spricht immer die lokale Stimme - das entscheidet das Display.
Je Display (einstellungen["stimme"] = "lokal"|"elevenlabs", keine Migration):
  GET/PUT /api/settings/raum/{id}/stimme -> {stimme, bereit} (bereit = Schluessel da und Grenze nicht erreicht).
Display (nur sgr_):
  GET /api/raum/v1/zustand?kann=...,stimme traegt "stimme": {anbieter, raten} - elevenlabs nur eingestellt UND bereit.
  POST /api/raum/v1/stimme {text (1-600 Zeichen), rate} -> PCM S16LE mono, durchgereicht ("audio/L16; rate=N; channels=1").
  Fehler als {"fehler": code}: 409 aus | kein_schluessel, 400 anfrage, 429 kontingent | zu_viele, 502 schluessel |
  stimme_unbekannt (ElevenLabs 404 / voice_not_found) | anbieter, 504 zeit. Antwortet ElevenLabs mit einem Fehler, geht er
  sofort durch (kein Warten, kein zweiter Versuch); 504 nur, wenn der Verbindungsaufbau nicht rechtzeitig klappt oder
  ElevenLabs innerhalb der Frist nichts (bzw. nach 200 keinen Ton) schickt.
  Logzeile mit grund, Phase und Status/Code von ElevenLabs (nur Zahlen/Codes). Phase: verbindung = Aufbau (DNS/TCP/TLS) nicht
  rechtzeitig oder gescheitert; kopf = Fehler vor dem Ton (mit anbieter_status: Fehlerantwort von ElevenLabs, ohne: keine
  Antwort innerhalb der Frist); ton = 200, aber kein oder zu spaet Ton.
  Letzter Fehler und letzter Erfolg je Konto (user_kv raum.stimme_status {fehler: {zeit, code}, ok}) stehen in GET
  /api/settings/raum/stimme (letzter_fehler, letzter_erfolg).
  POST /api/settings/raum/stimme/test (Sitzung + X-Saga, 6 je Minute) holt einen kurzen Satz mit Schluessel und Stimme des
  Kontos, liest nur den ersten Ton und spielt nichts ab -> {ok, ms, fehler?}; zaehlt die Zeichen wie sonst. Zaehlen: len(text) einmal, sobald ElevenLabs mit 200 antwortet; ueber der Grenze 429 OHNE Aufruf.
Grenzen: 2 gleichzeitige Anfragen und 120 je Minute je Display, Antwort hoechstens 10 MB, erstes Byte nach 5 s /
gesamt 30 s -> 504. Bricht das Display ab, wird der Aufruf an ElevenLabs beendet.
Ausgehend nur an die feste Basis https://api.elevenlabs.io (netguard: nur oeffentliche Adressen, keine Weiterleitung);
nur Tests: SAGA_ELEVENLABS_URL, wenn sie auf Loopback (http, mit Port) zeigt.

Dritter Anbieter "server" (Ticket 4151): eigene Stimme auf einem TTS-Server im eigenen Netz (Admin > KI-Assistent > "Eigene
Stimme (Server im LAN)", serverweit; Einstellung, netguard und Aufruf in saga/stimme_server.py). Je Display waehlbar
(einstellungen["stimme"] = "server"); Echo-Dots: "elevenlabs" (Standard) oder "server", "lokal" -> 409 raum_echo_stimme.
  KOMPATIBILITAET mit dem ausgerollten Display-Client (saga-raum kennt nur anbieter "elevenlabs" = "Ton bei Saga holen"
  und "lokal"): Steht ein Display auf "server" und ist die Adresse eingetragen, meldet /zustand
  {"anbieter": "elevenlabs", "raten": [22050, 24000], "quelle": "server"} - das Feld anbieter heisst aus
  Kompatibilitaetsgruenden so und bedeutet hier "Ton von Saga holen"; quelle nennt den wirklichen Anbieter. Ohne Adresse:
  anbieter "lokal". Der Display-Rechner holt Ton von Saga nur in der Rate seiner lokalen Stimme (rechner.py: st.rate in
  raten; Piper 22050 Hz) - deshalb rechnet Saga bei rate 22050 den 24-kHz-Strom beim Durchreichen gestreamt um
  (stimme_server.Umrechner); bei 24000 reines Durchreichen. Das Display holt je Satz einzeln.
  POST /api/raum/v1/stimme verzweigt nach der Einstellung des Displays: bei "server" rate 22050 oder 24000 (sonst 400 anfrage),
  Text wie oben 1-600 Zeichen; 409 aus (keine Adresse), 429 zu_viele (2 je Display, dazu serverweit
  stimme_server.PARALLEL_MAX), 502 anbieter (Status != 200, Weiterleitung, Verbindung, netguard), 504 zeit. Kein
  Zeichenkontingent, kein Zaehler, kein "letzter Fehler" beim Konto. Fristen und Groesse: stimme_server.ERSTES_S /
  GESAMT_S, ANTWORT_MAX wie oben. Logzeile wie oben mit quelle=server (nur Zahlen und Codes).
  GET /api/settings/raum/{id}/stimme: bereit je nach gewaehlter Quelle (server: Adresse eingetragen); beim Echo die
  wirksame Quelle (elevenlabs, wenn nichts gesetzt ist). GET /api/settings/raum/stimme traegt dazu {"server": {"bereit"}}."""
import asyncio
import json
import os
import re
import threading
import time
from collections import deque
from datetime import datetime
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

import auth
from db import connect as _db
from saga import netguard, raum_daten, stimme_server
from saga.core import TZ, _api_guard, _bad, _body, _json_load, t
from saga.raum import raum_device

router = APIRouter()

BASIS = "https://api.elevenlabs.io"
TEST_URL_ENV = "SAGA_ELEVENLABS_URL"
MODEL = "eleven_v4_turbo"                   # 3226: v4 Turbo (statt Flash v2.5) - ausdrucksstaerker, gemessen
                                            # 0,32 s bis zum ersten Ton (Flash 0,46 s) am selben Stream-Endpunkt
STANDARD_VOICE = "JBFqnCBsd6RMkjVDRZzb"     # allgemeine Stimme aus der ElevenLabs-Bibliothek (premade "George"), fuer alle Konten;
                                            # eine eigene Voice-ID stellt jede Person in ihren Einstellungen ein
RATEN = (16000, 22050, 24000, 44100)
TEXT_MAX = 600
KEY_MAX = 200
LIMIT_MAX = 100_000_000
ERSTES_S, GESAMT_S, VERBINDEN_S = 5.0, 30.0, 3.0
ANTWORT_MAX = 10 * 1024 * 1024
PARALLEL_MAX = 2
RATE = (120, 60.0)
KV_KONTO, KV_ZAEHLER, KV_STATUS = "raum.stimme", "raum.stimme_zaehler", "raum.stimme_status"
MELDEN = ("schluessel", "stimme_unbekannt", "kontingent", "grenze", "anbieter", "zeit")   # landen als "letzter Fehler" beim Konto
TEST_TEXT, TEST_RATE, TEST_PRO_MIN = "Hallo.", 24000, 6
_ANB_CODE_RX = re.compile(r"[a-z][a-z0-9_]{0,39}")
SCHLUESSEL = "stimme"                       # in raum_device.einstellungen
ANBIETER = ("lokal", "elevenlabs", "server")
ECHO_ANBIETER = ("elevenlabs", "server")       # 4151: ein Echo hat keine Stimme auf dem Geraet
_VOICE_RX = re.compile(r"[A-Za-z0-9]{10,40}")
_KEY_RX = re.compile(r"[\x21-\x7e]{1,200}")
_NO_STORE = {"Cache-Control": "no-store"}

_lock = threading.Lock()                    # Zaehler lesen-aendern-schreiben
_gleich = {}                                # Display -> laufende Anfragen
_rate = {}                                  # Display -> Zeitpunkte
_glock = threading.Lock()


# --- Konto: Schluessel, Voice-ID, Grenzen, Zaehler (user_kv) --------------------------------------------------------
def _kv_lesen(c, uid, k):
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (uid, k)).fetchone()
    d = _json_load(r[0], {}) if r and r[0] else {}
    return d if isinstance(d, dict) else {}


def _kv_schreiben(c, uid, k, d):
    c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, k, json.dumps(d, sort_keys=True)))


def _grenze(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v <= LIMIT_MAX else None


def konto(uid):
    """-> {key (entschluesselt, nur intern), voice_id, limit_tag, limit_monat}"""
    with _db() as c:
        d = _kv_lesen(c, uid, KV_KONTO)
    v = d.get("voice_id")
    return {"key": auth._dec(d.get("key")) if d.get("key") else "",
            "voice_id": v if isinstance(v, str) and _VOICE_RX.fullmatch(v) else STANDARD_VOICE,
            "limit_tag": _grenze(d.get("limit_tag")), "limit_monat": _grenze(d.get("limit_monat"))}


def _heute():
    n = datetime.now(TZ)
    return n.strftime("%Y-%m-%d"), n.strftime("%Y-%m")


def _zahl(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


def _zaehler_aus(d):
    tag, monat = _heute()
    return {"tag": _zahl(d.get("tag")) if d.get("tag_datum") == tag else 0, "monat": _zahl(d.get("monat")) if d.get("monat_id") == monat else 0,
            "tag_datum": tag, "monat_id": monat}


def zaehler(uid):
    with _db() as c:
        return _zaehler_aus(_kv_lesen(c, uid, KV_ZAEHLER))


def _zaehlen(uid, n):
    """n Zeichen zaehlen und den Erfolg festhalten (eine Transaktion)."""
    with _lock, _db() as c, c:
        z = _zaehler_aus(_kv_lesen(c, uid, KV_ZAEHLER))
        z["tag"] += n
        z["monat"] += n
        _kv_schreiben(c, uid, KV_ZAEHLER, z)
        s = _kv_lesen(c, uid, KV_STATUS)
        s["ok"] = round(time.time())
        _kv_schreiben(c, uid, KV_STATUS, s)


def _fehler_merken(uid, code):
    """Letzten Fehler der Cloud-Stimme beim Konto festhalten (nur Codes aus MELDEN, nie Text)."""
    if code not in MELDEN:
        return
    try:
        with _lock, _db() as c, c:
            s = _kv_lesen(c, uid, KV_STATUS)
            s["fehler"] = {"zeit": round(time.time()), "code": code}
            _kv_schreiben(c, uid, KV_STATUS, s)
    except Exception:  # noqa: BLE001 - Festhalten darf die Antwort nie kippen
        print("stimme: status schreiben fehlgeschlagen", flush=True)


def status(uid):
    """-> (letzter_fehler {zeit, code} | None, letzter_erfolg zeit | None)"""
    with _db() as c:
        s = _kv_lesen(c, uid, KV_STATUS)
    f, ok = s.get("fehler"), s.get("ok")
    f = f if isinstance(f, dict) and f.get("code") in MELDEN and isinstance(f.get("zeit"), int) else None
    return f, ok if isinstance(ok, int) and not isinstance(ok, bool) else None


def _voll(k, z, n=0):
    """Wuerde n weitere Zeichen die Tages- oder Monatsgrenze ueberschreiten? (n=0: ist eine Grenze erreicht?)"""
    if k["limit_tag"] and (z["tag"] + n > k["limit_tag"] or (n == 0 and z["tag"] >= k["limit_tag"])):
        return True
    return bool(k["limit_monat"] and (z["monat"] + n > k["limit_monat"] or (n == 0 and z["monat"] >= k["limit_monat"])))


def bereit(uid):
    k = konto(uid)
    return bool(k["key"]) and not _voll(k, zaehler(uid))


def anbieter(e):
    return e.get(SCHLUESSEL) if isinstance(e, dict) and e.get(SCHLUESSEL) in ANBIETER else "lokal"


def echo_quelle(e):
    """4151: Stimme eines Echo-Dots -> "server" (eigene Stimme) oder "elevenlabs" (Standard, auch wenn nichts gesetzt ist)."""
    return "server" if isinstance(e, dict) and e.get(SCHLUESSEL) == "server" else "elevenlabs"


def _bereit_fuer(uid, quelle):
    return stimme_server.bereit() if quelle == "server" else bereit(uid)


def _ansicht(uid):
    k = konto(uid)
    f, ok = status(uid)
    return {"elevenlabs": {"has_key": bool(k["key"]), "voice_id": k["voice_id"], "voice_standard": k["voice_id"] == STANDARD_VOICE, "model": MODEL,
                           "limit_tag": k["limit_tag"], "limit_monat": k["limit_monat"], "zaehler": zaehler(uid),
                           "letzter_fehler": f, "letzter_erfolg": ok},
            "server": {"bereit": stimme_server.bereit()}}           # 4151: eigene Stimme (Admin-Einstellung, serverweit)


@router.get("/api/settings/raum/stimme")
def api_konto_get(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return JSONResponse(_ansicht(uid), headers=_NO_STORE)


@router.put("/api/settings/raum/stimme")
async def api_konto_put(request: Request):
    """{api_key?: Text ("" loescht), voice_id?, limit_tag?, limit_monat?: Zahl >= 0 | null} -> wie GET. Der Schluessel kommt nie zurueck."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not b or not set(b) <= {"api_key", "voice_id", "limit_tag", "limit_monat"}:
        return _bad(t("ungültige Anfrage"))
    if "api_key" in b and not (isinstance(b["api_key"], str) and (b["api_key"] == "" or _KEY_RX.fullmatch(b["api_key"].strip()))):
        return _bad(t("ungültige Anfrage"))
    if "voice_id" in b and not (isinstance(b["voice_id"], str) and (b["voice_id"].strip() == "" or _VOICE_RX.fullmatch(b["voice_id"].strip()))):
        return _bad(t("ungültige Anfrage"))
    for k in ("limit_tag", "limit_monat"):
        v = b.get(k)
        if k in b and v is not None and not (isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= LIMIT_MAX):
            return _bad(t("ungültige Anfrage"))

    def schreiben():
        with _lock, _db() as c, c:
            d = _kv_lesen(c, uid, KV_KONTO)
            if "api_key" in b:
                if b["api_key"]:
                    d["key"] = auth._enc(b["api_key"].strip())
                else:
                    d.pop("key", None)
            if "voice_id" in b:
                if b["voice_id"].strip():
                    d["voice_id"] = b["voice_id"].strip()
                else:
                    d.pop("voice_id", None)          # leer = wieder die allgemeine Standardstimme
            for k in ("limit_tag", "limit_monat"):
                if k in b:
                    d[k] = b[k] or None
            _kv_schreiben(c, uid, KV_KONTO, d)
    await run_in_threadpool(schreiben)
    return JSONResponse(await run_in_threadpool(_ansicht, uid), headers=_NO_STORE)


# --- Je Display -----------------------------------------------------------------------------------------------------
def _einst(uid, did):
    with _db() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    if not r:
        return None
    return r[0] if isinstance(r[0], dict) else (_json_load(r[0], {}) or {})


@router.get("/api/settings/raum/{did}/stimme")
def api_display_get(did: int, request: Request):
    """-> {stimme: lokal|elevenlabs|server, bereit} (bereit fuer die gewaehlte Quelle; Echo: wirksame Quelle, 4151)"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    from saga import raum
    st = echo_quelle(e) if raum.ist_echo(uid, did) else anbieter(e)
    return JSONResponse({"stimme": st, "bereit": _bereit_fuer(uid, st)}, headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/stimme")
async def api_display_put(did: int, request: Request):
    """{stimme: "lokal"|"elevenlabs"|"server"} -> wie GET. Nur dieser Schluessel (jsonb ||). Echo: nur elevenlabs|server."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not b or set(b) != {"stimme"} or b["stimme"] not in ANBIETER:
        return _bad(t("ungültige Anfrage"))
    from saga import raum
    if b["stimme"] not in ECHO_ANBIETER and await run_in_threadpool(raum.ist_echo, uid, did):   # Echo: keine Stimme auf dem Geraet
        return JSONResponse({"error": t("Ein Echo hat keine Stimme auf dem Gerät: Wähle ElevenLabs oder die eigene Stimme (Server)."),
                             "code": "raum_echo_stimme"}, status_code=409, headers=_NO_STORE)

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps({SCHLUESSEL: b["stimme"]}), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _bad("not found", 404)
    return JSONResponse({"stimme": b["stimme"], "bereit": await run_in_threadpool(_bereit_fuer, uid, b["stimme"])}, headers=_NO_STORE)


def _zustand(dev):
    """Feld fuer /zustand: nur mit ?kann=stimme. 4151: "server" meldet sich als anbieter "elevenlabs" (siehe Kopf)."""
    if "stimme" not in (dev.get("kann") or ()):
        return {}
    a = anbieter(dev.get("einstellungen"))
    if a == "server" and stimme_server.bereit():
        return {"stimme": {"anbieter": "elevenlabs", "raten": [stimme_server.DISPLAY_RATE, stimme_server.RATE], "quelle": "server"}}
    ok = a == "elevenlabs" and bereit(dev["uid"])
    return {"stimme": {"anbieter": "elevenlabs" if ok else "lokal", "raten": list(RATEN)}}


raum_daten.zustand_zusatz(_zustand)


# --- Synthese -------------------------------------------------------------------------------------------------------
def basis_url():
    """Produktiv BASIS; nur Tests: SAGA_ELEVENLABS_URL, wenn sie auf eine Loopback-Adresse (http, mit Port) zeigt."""
    u = os.environ.get(TEST_URL_ENV, "")
    if u:
        try:
            p = urlsplit(u)
            if p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost", "::1") and p.port:
                return u.rstrip("/")
        except ValueError:
            pass
    return BASIS


class _Fehler(Exception):
    def __init__(self, status, code, anbieter=0, anbieter_code="", phase=""):
        super().__init__(code)
        self.status, self.code = status, code
        self.anbieter, self.anbieter_code, self.phase = anbieter, anbieter_code, phase


def _einordnen(status, koerper):
    """Fehlerantwort von ElevenLabs (Status, hoechstens 4 KB Body) -> _Fehler. Der Code aus detail.status/detail.code
    (z. B. voice_not_found, invalid_api_key, quota_exceeded) entscheidet vor dem Status; nur [a-z0-9_] geht ins Log."""
    codes = []                                   # ElevenLabs schickt beide, z. B. 400 {code: invalid_api_key, status: invalid_api_key_length}
    try:
        d = json.loads(koerper.decode("utf-8", "replace")) if koerper else None
    except (ValueError, RecursionError):
        d = None
    det = d.get("detail") if isinstance(d, dict) else None
    if isinstance(det, dict):
        for k in ("status", "code"):
            v = det.get(k)
            if isinstance(v, str) and _ANB_CODE_RX.fullmatch(v):
                codes.append(v)
    code = codes[0] if codes else ""
    kw = {"anbieter": status, "anbieter_code": code, "phase": "kopf"}
    if {"quota_exceeded", "too_many_concurrent_requests"} & set(codes) or status == 429 or b"quota_exceeded" in koerper:
        return _Fehler(429, "kontingent", **kw)
    if "voice_not_found" in codes or status == 404:
        return _Fehler(502, "stimme_unbekannt", **kw)
    if {"invalid_api_key", "missing_permissions", "unauthorized"} & set(codes) or status in (401, 403):
        return _Fehler(502, "schluessel", **kw)
    return _Fehler(502, "anbieter", **kw)


class _Offen:
    """Verbindung zu ElevenLabs samt Platz im Zaehler des Displays - wird genau einmal freigegeben."""

    def __init__(self, cl, r, did, nachher=None):
        self.cl, self.r, self.did, self.zu, self._l = cl, r, did, False, threading.Lock()
        self.nachher = nachher                       # 4151: zusaetzlicher Platz (serverweit, eigene Stimme)

    def schliessen(self):
        with self._l:
            if self.zu:
                return
            self.zu = True
        try:
            try:
                if self.r is not None:
                    self.r.close()
            finally:
                if self.cl is not None:
                    self.cl.close()
        except Exception:  # noqa: BLE001 - Aufraeumen darf nie werfen
            pass
        finally:
            _frei(self.did)
            if self.nachher is not None:
                self.nachher()

    def __del__(self):
        try:
            self.schliessen()
        except Exception:  # noqa: BLE001
            pass


def _belegen(did):
    with _glock:
        if _gleich.get(did, 0) >= PARALLEL_MAX:
            return False
        _gleich[did] = _gleich.get(did, 0) + 1
        return True


def _frei(did):
    with _glock:
        n = _gleich.get(did, 0) - 1
        if n > 0:
            _gleich[did] = n
        else:
            _gleich.pop(did, None)


def _bremse(did):
    n, s = RATE
    now = time.monotonic()
    with _glock:
        q = _rate.setdefault(did, deque())
        while q and q[0] <= now - s:
            q.popleft()
        if len(q) >= n:
            return False
        q.append(now)
        if len(_rate) > 2000:
            for k in [k for k, v in _rate.items() if not v or v[-1] <= now - 300]:
                _rate.pop(k, None)
    return True


def _ip_ok(host):
    """Nur der Host der Basis; produktiv nur oeffentliche Adressen, im Test (Loopback-Basis) die Loopback-Adresse."""
    test = basis_url() != BASIS

    def ok(ip, h, _port):
        if str(h or "").lower().strip("[]") != host:
            return False
        return str(ip) in ("127.0.0.1", "::1") if test else netguard.is_public(ip)
    return ok


def _hook(basis):
    u = urlsplit(basis)
    key = (u.scheme, (u.hostname or "").lower(), u.port or (443 if u.scheme == "https" else 80))

    def pruefen(req):                                # jede Anfrage nur an genau diese Basis, ohne Zugangsdaten in der URL
        x = req.url
        if (x.scheme, (x.host or "").lower(), x.port or (443 if x.scheme == "https" else 80)) != key or x.userinfo:
            raise httpx.UnsupportedProtocol("nicht erlaubt")
    return pruefen


def _oeffnen(did, key, voice, text, rate):
    """Anfrage an ElevenLabs (blockierend, im Threadpool) -> (_Offen, Iterator der Bytes, erstes Stueck). Wirft _Fehler.
    Der Schluessel steht nur im Kopf der Anfrage; Meldungen und Log nennen nie Ausnahmetexte."""
    basis = basis_url()
    host = (urlsplit(basis).hostname or "").lower()
    try:
        cl = netguard.guarded_client(_ip_ok(host), follow_redirects=False, trust_env=False,
                                     event_hooks={"request": [_hook(basis)]},
                                     timeout=httpx.Timeout(ERSTES_S, connect=VERBINDEN_S, write=ERSTES_S, pool=ERSTES_S))
    except RuntimeError:
        _frei(did)
        raise _Fehler(502, "anbieter") from None
    offen = _Offen(cl, None, did)
    try:
        try:
            req = cl.build_request("POST", f"{basis}/v1/text-to-speech/{voice}/stream", params={"output_format": f"pcm_{rate}"},
                                   headers={"xi-api-key": key, "Accept": "audio/*", "Accept-Encoding": "identity", "User-Agent": "Saga-Raum"},
                                   json={"text": text, "model_id": MODEL})
            offen.r = r = cl.send(req, stream=True)
        except (httpx.ConnectTimeout, httpx.PoolTimeout):
            raise _Fehler(504, "zeit", phase="verbindung") from None  # DNS/TCP/TLS nicht rechtzeitig (connect-Frist)
        except httpx.TimeoutException:
            raise _Fehler(504, "zeit", phase="kopf") from None      # ElevenLabs hat innerhalb der Frist nichts geschickt
        except (httpx.HTTPError, netguard.Blocked):
            raise _Fehler(502, "anbieter", phase="verbindung") from None
        if r.status_code != 200:
            koerper = b""
            try:
                for ch in r.iter_raw():
                    koerper += ch
                    if len(koerper) > 4096:
                        break
            except (httpx.HTTPError, OSError):
                pass
            raise _einordnen(r.status_code, koerper[:4096])
        it = r.iter_raw()
        try:
            erst = b""
            while not erst:
                erst = next(it, None)
                if erst is None:
                    raise _Fehler(502, "anbieter", anbieter=200, phase="ton")
        except httpx.TimeoutException:
            raise _Fehler(504, "zeit", anbieter=200, phase="ton") from None
        except (httpx.HTTPError, OSError):
            raise _Fehler(502, "anbieter", anbieter=200, phase="ton") from None
        return offen, it, erst
    except BaseException:
        offen.schliessen()
        raise


def _weiter(it):
    """Naechstes nicht leere Stueck oder None (Ende)."""
    for ch in it:
        if ch:
            return ch
    return None


def _oeffnen_server(did, snap, text):
    """4151: Anfrage an die eigene Stimme (blockierend, im Threadpool) -> (_Offen, Iterator der Bytes, erstes Stueck). Wirft
    _Fehler. Der Platz je Display (did) ist schon belegt; hier kommt der serverweite dazu - beide gibt _Offen genau einmal
    frei. snap = stimme_server.stand(), vom Aufrufer GENAU EINMAL gelesen: er allein bestimmt Ziel, ip_ok und Hook."""
    if snap is None:
        _frei(did)
        raise _Fehler(409, "aus")
    if not stimme_server.belegen():
        _frei(did)
        raise _Fehler(429, "zu_viele")
    offen = _Offen(None, None, did, nachher=stimme_server.frei)
    try:
        try:
            it, erst = stimme_server.oeffnen(snap, text, offen)
        except stimme_server.Fehler as ex:
            raise _Fehler(ex.status, ex.code, anbieter=ex.anbieter, phase=ex.phase) from None
        return offen, it, erst
    except BaseException:
        offen.schliessen()
        raise


def _log(did, n, erst_ms, ges_ms, status, ex=None, quelle=""):
    """Eine Zeile je Aufruf: nur Zahlen und Codes (nie Text, Schluessel oder Antwort von ElevenLabs). quelle: "server" (4151)."""
    zusatz = ""
    if ex is not None:
        zusatz = f" grund={ex.code}" + (f" phase={ex.phase}" if ex.phase else "") \
            + (f" anbieter_status={ex.anbieter}" if ex.anbieter else "") + (f" anbieter_code={ex.anbieter_code}" if ex.anbieter_code else "")
    if quelle:
        zusatz += f" quelle={quelle}"
    print(f"stimme: display={did} zeichen={n} erstes_byte_ms={erst_ms} gesamt_ms={ges_ms} status={status}{zusatz}", flush=True)


def _fehler(status, code, **kw):
    return JSONResponse({"fehler": code}, status_code=status, headers=dict(_NO_STORE, **kw))


@router.post("/api/raum/v1/stimme")
async def api_stimme(request: Request, dev: dict = Depends(raum_device)):
    """{text, rate} -> PCM (audio/L16) - siehe Kopf der Datei."""
    did, uid = dev["id"], dev["uid"]
    if not _bremse(did):
        return _fehler(429, "zu_viele", **{"Retry-After": "10"})
    a = anbieter(dev.get("einstellungen"))
    if a == "server":
        return await _api_stimme_server(request, did)
    if a != "elevenlabs":
        return _fehler(409, "aus")
    k = await run_in_threadpool(konto, uid)
    if not k["key"]:
        return _fehler(409, "kein_schluessel")
    b = await _body(request)
    text = b.get("text") if b else None
    rate = b.get("rate") if b else None
    if (not isinstance(text, str) or not 1 <= len(text) <= TEXT_MAX or not text.strip()
            or not isinstance(rate, int) or isinstance(rate, bool) or rate not in RATEN):
        return _fehler(400, "anfrage")
    z = await run_in_threadpool(zaehler, uid)
    if _voll(k, z, len(text)):
        await run_in_threadpool(_fehler_merken, uid, "grenze")
        return _fehler(429, "kontingent")                   # ohne Aufruf von ElevenLabs
    if not _belegen(did):
        return _fehler(429, "zu_viele", **{"Retry-After": "2"})
    t0 = time.monotonic()
    try:
        offen, it, erst = await run_in_threadpool(_oeffnen, did, k["key"], k["voice_id"], text, rate)
    except _Fehler as ex:                                   # _oeffnen hat den Platz schon freigegeben
        ms = round((time.monotonic() - t0) * 1000)
        _log(did, len(text), ms, ms, ex.status, ex)
        await run_in_threadpool(_fehler_merken, uid, ex.code)
        return _fehler(ex.status, ex.code)
    # bei Erfolg gehoert der Platz jetzt dem Strom (offen.schliessen; sonst gibt _Offen.__del__ ihn frei)
    erst_ms = round((time.monotonic() - t0) * 1000)
    try:
        await run_in_threadpool(_zaehlen, uid, len(text))
    except Exception:  # noqa: BLE001 - Zaehlen darf die Antwort nicht kippen
        print(f"stimme: display={did} zaehlen fehlgeschlagen", flush=True)
    return _durchreichen(request, did, len(text), rate, offen, it, erst, t0, erst_ms, t0 + GESAMT_S)


async def _api_stimme_server(request, did):
    """4151: wie oben mit der eigenen Stimme. Die Einstellung wird fuer diesen Aufruf genau einmal gelesen (snap)."""
    snap = await run_in_threadpool(stimme_server.stand)
    if snap is None:
        return _fehler(409, "aus")
    b = await _body(request)
    text = b.get("text") if b else None
    rate = b.get("rate") if b else None
    if (not isinstance(text, str) or not 1 <= len(text) <= TEXT_MAX or not text.strip()
            or not isinstance(rate, int) or isinstance(rate, bool) or rate not in (stimme_server.DISPLAY_RATE, stimme_server.RATE)):
        return _fehler(400, "anfrage")
    if not _belegen(did):
        return _fehler(429, "zu_viele", **{"Retry-After": "2"})
    t0 = time.monotonic()
    try:
        offen, it, erst = await run_in_threadpool(_oeffnen_server, did, snap, text)
    except _Fehler as ex:                                   # _oeffnen_server hat die Plaetze schon freigegeben
        ms = round((time.monotonic() - t0) * 1000)
        _log(did, len(text), ms, ms, ex.status, ex, quelle="server")
        return _fehler(ex.status, ex.code, **({"Retry-After": "2"} if ex.code == "zu_viele" else {}))
    erst_ms = round((time.monotonic() - t0) * 1000)
    wandler = stimme_server.Umrechner() if rate == stimme_server.DISPLAY_RATE else None
    return _durchreichen(request, did, len(text), rate, offen, it, erst, t0, erst_ms, t0 + stimme_server.GESAMT_S, quelle="server",
                         wandler=wandler)


def _durchreichen(request, did, n, rate, offen, it, erst, t0, erst_ms, ende, quelle="", wandler=None):
    """PCM als Strom ans Display; Trennung durch das Display beendet den Aufruf beim Anbieter (ElevenLabs und eigene Stimme).
    wandler (nur eigene Stimme bei rate 22050): stimme_server.Umrechner, Stueck fuer Stueck; ANTWORT_MAX zaehlt den Eingang."""

    async def lauschen():
        """Starlette hoert (ASGI >= 2.4) nicht mehr selbst auf http.disconnect: hier warten, bei Trennung den Aufruf schliessen."""
        try:
            while True:
                m = await request.receive()
                if m.get("type") == "http.disconnect":
                    break
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            pass
        offen.schliessen()                           # der Leser im Threadpool bricht damit ab

    async def strom():
        gesamt = len(erst)
        wache = asyncio.ensure_future(lauschen())
        try:
            aus = wandler.dazu(erst) if wandler else erst
            if aus or not wandler:                   # ElevenLabs wie bisher: erstes Stueck immer
                yield aus
            while time.monotonic() < ende and not offen.zu:
                ch = await run_in_threadpool(_weiter, it)
                if ch is None:
                    break
                gesamt += len(ch)
                if gesamt > ANTWORT_MAX:
                    break
                aus = wandler.dazu(ch) if wandler else ch
                if aus or not wandler:
                    yield aus
            if wandler and not offen.zu:
                aus = wandler.schluss()
                if aus:
                    yield aus
        except (httpx.HTTPError, OSError):
            pass
        finally:                                     # auch bei Abbruch durch das Display (Task abgebrochen)
            wache.cancel()
            offen.schliessen()
            _log(did, n, erst_ms, round((time.monotonic() - t0) * 1000), 200, quelle=quelle)
    return StreamingResponse(strom(), media_type=f"audio/L16; rate={rate}; channels=1",
                             headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


_test_rate = {}


@router.post("/api/settings/raum/stimme/test")
async def api_test(request: Request):
    """Stimme testen (Einstellungen): einen kurzen Satz mit Schluessel und Stimme des Kontos holen, nur den ersten Ton lesen,
    nichts abspielen -> {ok, ms, fehler?}. Grenzen wie beim Display (eigene Grenze -> fehler "grenze" ohne Aufruf)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    now = time.monotonic()
    with _glock:
        q = _test_rate.setdefault(uid, deque())
        while q and q[0] <= now - 60.0:
            q.popleft()
        if len(q) >= TEST_PRO_MIN:
            return _fehler(429, "zu_viele", **{"Retry-After": "20"})
        q.append(now)
    k = await run_in_threadpool(konto, uid)
    if not k["key"]:
        return JSONResponse({"ok": False, "fehler": "kein_schluessel"}, headers=_NO_STORE)
    if _voll(k, await run_in_threadpool(zaehler, uid), len(TEST_TEXT)):
        await run_in_threadpool(_fehler_merken, uid, "grenze")
        return JSONResponse({"ok": False, "fehler": "grenze"}, headers=_NO_STORE)
    platz = f"test:{uid}"
    if not _belegen(platz):
        return _fehler(429, "zu_viele", **{"Retry-After": "2"})
    t0 = time.monotonic()
    try:
        offen, _it, _erst = await run_in_threadpool(_oeffnen, platz, k["key"], k["voice_id"], TEST_TEXT, TEST_RATE)
    except _Fehler as ex:
        ms = round((time.monotonic() - t0) * 1000)
        _log("test", len(TEST_TEXT), ms, ms, ex.status, ex)
        await run_in_threadpool(_fehler_merken, uid, ex.code)
        return JSONResponse({"ok": False, "fehler": ex.code, "ms": ms}, headers=_NO_STORE)
    ms = round((time.monotonic() - t0) * 1000)
    await run_in_threadpool(offen.schliessen)
    try:
        await run_in_threadpool(_zaehlen, uid, len(TEST_TEXT))
    except Exception:  # noqa: BLE001
        print("stimme: display=test zaehlen fehlgeschlagen", flush=True)
    _log("test", len(TEST_TEXT), ms, ms, 200)
    return JSONResponse({"ok": True, "ms": ms}, headers=_NO_STORE)
