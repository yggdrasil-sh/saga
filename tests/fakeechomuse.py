"""Attrappe des EchoMuse-Controllers (Bugs-DB 3259, E6) fuer die Echo-Reihen (tests/echo_*.py).

Bildet nach, was Saga vom Controller benutzt - Formen aus EchoMuse 2.27.2 (Image echomuse-controller:2.27.2,
em_routes_devices.py, em_routes_link.py, em_routes_auth.py, em_routes_events.py, em_device_view.merge_device,
em_esphome.py, esphome/satellite_server.py). Ein Update des Controllers wird zuerst gegen diese Datei geprueft.
Nur erfundene Geraete-IDs und Loopback-Adressen.

HTTP-API (127.0.0.1:PORT, Standard 18310):
  POST /api/auth/login {username, password} -> {token, role}; 401 invalid_credentials; 400 missing_field/invalid_json
  GET  /api/devices, /api/devices/pending, /api/devices/{id} (auth)          404 device_not_found
  PATCH /api/devices/{id} {label} (admin)                                     400 invalid_label, 409 duplicate_label
  DELETE /api/devices/{id} (admin)                                            Geraet kommt beim naechsten Verbinden wartend zurueck
  POST /api/devices/{id}/approve {label} (admin)                              409 already_approved
  GET/POST /api/devices/{id}/config (POST admin)                              Abschnitte wie 2.27.2, 409 would_drop_keys,
                                                                              400 bad_config_value (nur Typen) / bad_request
  GET  /api/devices/{id}/sendspin/token (admin)                               409 device_offline / unsupported / sendspin_off
  POST /api/devices/{id}/pair (admin)                                         409 no_pair_request
  (kein /identify: kommt erst mit 2.28 - 404 wie beim echten 2.27.2)
  WS   /api/events?token=...                                                  {"type":"snapshot","devices":[...]}, dann Ereignisse
  401 not_authenticated ohne gueltiges Token, 403 forbidden fuer Rolle readonly an Admin-Routen.
Konten: saga/<PASSWORT> (admin), leser/<PASSWORT> (readonly); PASSWORT = HK_FAKEECHO_PW (Standard "fake-pw-3259").

ESPHome je freigegebenem Geraet: 127.0.0.1:ESP+n (Standard 18320+), Klartext, nur ein Client: ein zweiter bekommt auf seine
erste Nachricht DisconnectResponse und wird getrennt (wie DeviceESPhomeServer._RejectProtocol). Ablauf wie em_esphome:
Hello/Ping/Disconnect, DeviceInfo, ListEntities (ein media_player, Done), SubscribeVoiceAssistant, Ereignisse und Timer.

Steuerung fuer die Reihen (/_fake/..., JSON):
  POST /_fake/reset                         alles leeren (Konten bleiben)
  POST /_fake/geraet {device_id, ip?, firmware_ver?, approved?, label?, connected?, sendspin?, pairing?}  -> device_pending
  POST /_fake/kopplung {device_id}          Taste 7 s gehalten -> pairRequest + device_pair_request
  POST /_fake/online {device_id, connected}
  POST /_fake/runde {device_id, ms?, ton?, abbrechen_nach_ms?, warte_s?}   Sprachrunde wie der Controller: Request(start),
         Ton (16 kHz S16 mono, ms Millisekunden, Sinus wenn ton) in 20-ms-Bloecken, Audio(end=True); wartet auf TTS_END/ERROR/
         RUN_END, holt die Adresse (wie em_tts_audio: Kopf pruefen, 48 kHz mono S16 = Durchreichen), AnnounceFinished.
         -> {events:[{typ, data}], url, ton:{status, rate, kanaele, bits, bytes, kopf_platzhalter}, fehler, dauer_ms,
             zeiten:{audio_ende, tts_end, run_end, erstes_pcm, ton_ende} (ms ab Rundenbeginn)}
         3260: wie em_esphome holt die Attrappe die Adresse SOFORT bei TTS_END (nicht erst nach RUN_END) und sammelt die
         Ereignisse dabei weiter; erstes_pcm = erstes Ton-Byte nach dem WAV-Kopf (= erster Block an den Dot).
  POST /_fake/trennen {device_id?}          Sprachverbindung(en) schliessen (Neustart des Controllers)
  POST /_fake/sitzungen_weg                 alle Sitzungs-Tokens ungueltig
  GET  /_fake/zustand                       {devices (wie GET /api/devices), roh: {id: interner Stand (config, sections,
                                             pair, ...)}, logins, satelliten:{id: {verbunden, abonniert, hello}}, timer:[...],
                                             abgelehnt, events_clients, anfragen:[(methode, pfad)]}
Start: python tests/fakeechomuse.py [port] [esp_basis]  oder  starten(port, esp) im Prozess (eigener Thread)."""
import asyncio
import base64
import json
import math
import os
import struct
import sys
import threading
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import httpx  # noqa: E402
import uvicorn  # noqa: E402
from starlette.applications import Starlette  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402
from starlette.routing import Route, WebSocketRoute  # noqa: E402
from starlette.websockets import WebSocket, WebSocketDisconnect  # noqa: E402

from saga import echo_proto as P  # noqa: E402

PORT = int(os.environ.get("HK_FAKEECHO_PORT", "18310"))
ESP = int(os.environ.get("HK_FAKEECHO_ESP", "18320"))
PASSWORT = os.environ.get("HK_FAKEECHO_PW", "fake-pw-3259")

# Abschnitte wie em_config_sections 2.27.2 (Auszug: was Saga schreibt, plus je ein Nachbar zum Pruefen von would_drop_keys)
SECTIONS = {"playback": ["duckDb", "responseLevel", "streamReply"],
            "wakeword": ["owwModel", "owwThreshold", "wakeSound", "bargeInEnabled"],
            "sendspin": ["sendspinEnabled", "sendspinUnpaired"]}
STATE_KEYS = {"startupVolume"}
FLEET = {"duckDb": -18.0, "responseLevel": "low", "streamReply": True, "owwModel": "hey_jarvis_v0.1", "owwThreshold": 0.5,
         "wakeSound": False, "bargeInEnabled": True, "sendspinEnabled": False, "sendspinUnpaired": False, "startupVolume": 85}
KINDS = {"duckDb": float, "responseLevel": str, "streamReply": bool, "owwModel": str, "owwThreshold": float, "wakeSound": bool,
         "bargeInEnabled": bool, "sendspinEnabled": bool, "sendspinUnpaired": bool, "startupVolume": int}

S = {}                     # Zustand (unter dem Ereignis-Loop der Attrappe, keine Sperre noetig)
LOOP = None


def _reset():
    for sat in list(S.get("sats", {}).values()):
        sat.schliessen()
    for srv in list(S.get("servers", {}).values()):
        srv.close()
    S.update(devices={}, sessions={}, logins=0, sats={}, servers={}, timer=[], abgelehnt=0, clients=set(), next_port=ESP,
             anfragen=[], runde={})


def _ok(d, st=200):
    return JSONResponse(d, status_code=st)


def _err(code, msg, st):
    return JSONResponse({"error": msg, "code": code}, status_code=st)


def _view(d):
    """Form wie em_device_view.merge_device (die Felder, die Saga liest, plus einige mehr)."""
    sat = S["sats"].get(d["device_id"])
    return {"device_id": d["device_id"], "label": d["label"], "approved": d["approved"], "ip": d["ip"],
            "firmware_ver": d["firmware_ver"], "firmware_previous": None, "firmware_update": False,
            "first_seen": d["first_seen"], "last_seen": d["last_seen"], "config": dict(d["config"]),
            "config_sections": list(d["sections"]), "use_global_config": not d["sections"],
            "esphome_port": d["port"], "ble_proxy_port": None, "connected": d["connected"], "speaking": False, "muted": False,
            "wake_word": True, "listening": False, "thinking": False, "stats": None, "rttMs": 12 if d["connected"] else None,
            "linkQuality": None, "volume": d["config"].get("startupVolume", 85), "bleProxy": None,
            "voiceSatellite": ({"port": d["port"], "listening": True, "haConnected": bool(sat and sat.hello)}
                               if d["port"] else None),
            "linkTokenIssued": d["approved"], "linkTls": d["connected"] and d["approved"], "linkRefused": None,
            "pairRequest": d["pair"], "pairingCapable": d["pairing"] and d["connected"],
            "sendspinCapable": d["sendspin"] and d["connected"], "sendspin": ({"state": "idle"} if d["connected"] else None),
            "identifyCapable": False}


async def _push(ev):
    for ws in list(S["clients"]):
        try:
            await ws.send_text(json.dumps(ev))
        except Exception:  # noqa: BLE001
            S["clients"].discard(ws)


def _user(req):
    S["anfragen"].append((req.method, req.url.path))
    h = req.headers.get("authorization") or ""
    tok = h[7:].strip() if h[:7].lower() == "bearer " else ""
    return S["sessions"].get(tok)


def _auth(admin=False):
    def deco(fn):
        async def inner(req):
            u = _user(req)
            if u is None:
                return _err("not_authenticated", "Authentication required", 401)
            if admin and u["role"] != "admin":
                return _err("forbidden", "Admin access required", 403)
            return await fn(req)
        return inner
    return deco


async def _json(req):
    try:
        b = await req.json()
    except Exception:  # noqa: BLE001
        return None
    return b if isinstance(b, dict) else None


def _label(b):
    v = b.get("label")
    if not isinstance(v, str) or not v.strip():
        return None, _err("invalid_label", "Label cannot be empty.", 400)
    v = v.strip()
    if len(v) > 32:
        return None, _err("invalid_label", f"Label is {len(v)} characters; the maximum is 32.", 400)
    if any(ord(c) < 32 for c in v) or not any(c.isalnum() for c in v):
        return None, _err("invalid_label", "Label needs at least one letter or number.", 400)
    return v, None


def _unique(label, did):
    for d in S["devices"].values():
        if d["device_id"] != did and d["label"] and d["label"].casefold() == label.casefold():
            return _err("duplicate_label", f'Another Echo is already called "{d["label"]}".', 409)
    return None


# --- HTTP-Routen -------------------------------------------------------------------------------------------------------
async def login(req):
    S["anfragen"].append((req.method, req.url.path))
    b = await _json(req)
    if b is None:
        return _err("invalid_json", "Request body must be valid JSON", 400)
    for k in ("username", "password"):
        if not isinstance(b.get(k), str) or not b[k].strip():
            return _err("missing_field", f"Missing or empty required field: {k}", 400)
    role = {"saga": "admin", "leser": "readonly"}.get(b["username"].strip())
    await asyncio.sleep(0.05)                     # bcrypt
    if role is None or b["password"].strip() != PASSWORT:
        return _err("invalid_credentials", "Invalid username or password", 401)
    tok = os.urandom(32).hex()
    S["sessions"][tok] = {"username": b["username"].strip(), "role": role}
    S["logins"] += 1
    return _ok({"token": tok, "role": role})


@_auth()
async def devices(req):
    return _ok([_view(d) for d in S["devices"].values()])


@_auth()
async def pending(req):
    return _ok([_view(d) for d in S["devices"].values() if not d["approved"]])


async def device(req):
    did = req.path_params["id"]
    if req.method == "GET":
        if _user(req) is None:
            return _err("not_authenticated", "Authentication required", 401)
    else:
        u = _user(req)
        if u is None:
            return _err("not_authenticated", "Authentication required", 401)
        if u["role"] != "admin":
            return _err("forbidden", "Admin access required", 403)
    d = S["devices"].get(did)
    if req.method == "PATCH":
        b = await _json(req)
        if b is None:
            return _err("invalid_json", "Request body must be valid JSON", 400)
        label, e = _label(b)
        if e:
            return e
        e = _unique(label, did)
        if e:
            return e
        if d is None:
            return _err("device_not_found", f"No device: {did}", 404)
        d["label"] = label
        await _push({"type": "device_update", "device_id": did, "state": {"label": label}})
        return _ok({"device_id": did, "label": label})
    if d is None:
        return _err("device_not_found", f"No device: {did}", 404)
    if req.method == "DELETE":
        del S["devices"][did]
        sat = S["sats"].pop(did, None)
        if sat:
            sat.schliessen()
        srv = S["servers"].pop(did, None)
        if srv:
            srv.close()
        await _push({"type": "device_deleted", "device_id": did})
        if d["connected"]:                       # der Dot waehlt neu und kommt wartend zurueck (Regel 3)
            _neu(did, d["ip"], d["firmware_ver"], d["sendspin"], d["pairing"], True)
            await _push({"type": "device_pending", "device": _view(S["devices"][did])})
        return _ok({})
    return _ok(_view(d))


@_auth(admin=True)
async def approve(req):
    did = req.path_params["id"]
    b = await _json(req)
    if b is None:
        return _err("invalid_json", "Request body must be valid JSON", 400)
    label, e = _label(b)
    if e:
        return e
    e = _unique(label, did)
    if e:
        return e
    d = S["devices"].get(did)
    if d is None:
        return _err("device_not_found", f"No device: {did}", 404)
    if d["approved"]:
        return _err("already_approved", "Device is already approved", 409)
    d.update(approved=True, label=label)
    if not d["port"]:
        d["port"] = S["next_port"]
        S["next_port"] += 1
    await _esp_start(did)
    await _push({"type": "device_approved", "device_id": did, "label": label})
    return _ok({"device_id": did, "label": label})


async def config(req):
    did = req.path_params["id"]
    u = _user(req)
    if u is None:
        return _err("not_authenticated", "Authentication required", 401)
    if req.method == "POST" and u["role"] != "admin":
        return _err("forbidden", "Admin access required", 403)
    d = S["devices"].get(did)
    if d is None:
        return _err("device_not_found", f"No device: {did}", 404)
    if req.method == "GET":
        return _ok({"config": _effektiv(d), "config_sections": list(d["sections"]), "use_global_config": not d["sections"]})
    b = await _json(req)
    if b is None:
        return _err("invalid_json", "Request body must be valid JSON", 400)
    secs = b.pop("config_sections", None)
    b.pop("use_global_config", None)
    replace = bool(b.pop("replace", False))
    if secs is not None:
        if not isinstance(secs, list):
            return _err("bad_request", "config_sections must be a list", 400)
        bad = [s for s in secs if s not in SECTIONS]
        if bad:
            return _err("bad_request", f"Unknown config section(s): {', '.join(map(str, bad))}.", 400)
        neu = [s for s in SECTIONS if s in secs]
    else:
        neu = list(d["sections"])
    scope = {k for s in neu for k in SECTIONS[s]} | STATE_KEYS
    stored_in = {k: v for k, v in d["config"].items() if k in scope}
    dropped = sorted(k for k in stored_in if k not in b)
    if dropped and not replace:
        return _err("would_drop_keys", f"This body would delete {len(dropped)} existing setting(s): {', '.join(dropped)}.", 409)
    bad = [f"{k} must be {KINDS[k].__name__}, got {v!r}" for k, v in b.items()
           if k in scope and k in KINDS and not (type(v) is KINDS[k] or (KINDS[k] is float and type(v) is int))]
    if bad:
        return _err("bad_config_value", "; ".join(bad), 400)
    d["sections"] = neu
    d["config"] = {k: v for k, v in d["config"].items() if k in scope}       # Abschnitte ohne Ueberschreiben: Werte weg
    d["config"].update({k: v for k, v in b.items() if k in scope})
    eff = _effektiv(d)
    await _push({"type": "device_update", "device_id": did, "state": {"config": eff, "config_sections": neu}})
    return _ok({"device_id": did, "config": eff, "config_sections": neu, "use_global_config": not neu,
                "pushed": d["connected"]})


def _effektiv(d):
    return {**FLEET, **d["config"]}


@_auth(admin=True)
async def sendspin_token(req):
    d = S["devices"].get(req.path_params["id"])
    if d is None or not d["connected"]:
        return _err("device_offline", "The Echo is offline", 409)
    if not d["sendspin"]:
        return _err("unsupported", "This Echo's firmware has no Sendspin player", 409)
    if not _effektiv(d).get("sendspinEnabled"):
        return _err("sendspin_off", "Turn Sendspin on for this Echo first", 409)
    return _ok({"token": "SENDSPIN-KANARIE-" + d["device_id"][-4:], "clientId": "fake-" + d["device_id"][-4:]})


@_auth(admin=True)
async def pair(req):
    did = req.path_params["id"]
    d = S["devices"].get(did)
    if d is None or not d["pair"]:
        return _err("no_pair_request", "This Echo has not asked to pair. Hold its action button for 5 seconds, then approve "
                                       "it here.", 409)
    d["pair"] = None
    d["gekoppelt"] = True
    return _ok({"approved": True, "connected": d["connected"]})


async def events(ws: WebSocket):
    tok = ws.query_params.get("token", "")
    S["anfragen"].append(("WS", "/api/events"))
    if tok not in S["sessions"]:
        await ws.close(code=4401)              # aiohttp: HTTPUnauthorized vor dem Aufbau; Saga sieht "abgelehnt"
        return
    await ws.accept()
    S["clients"].add(ws)
    try:
        await ws.send_text(json.dumps({"type": "snapshot", "devices": [_view(d) for d in S["devices"].values()]}))
        while True:
            await ws.receive_text()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        S["clients"].discard(ws)


# --- Steuerung -----------------------------------------------------------------------------------------------------------
def _neu(did, ip, fw, sendspin, pairing, connected):
    now = time.time()
    S["devices"][did] = {"device_id": did, "label": None, "approved": False, "ip": ip, "firmware_ver": fw,
                         "first_seen": now, "last_seen": now, "config": {}, "sections": [], "port": None,
                         "connected": connected, "pair": None, "sendspin": sendspin, "pairing": pairing, "gekoppelt": False}


async def f_reset(req):
    _reset()
    return _ok({"ok": True})


async def f_geraet(req):
    b = await req.json()
    did = b["device_id"]
    _neu(did, b.get("ip", "127.0.0.9"), b.get("firmware_ver", "v2.19.0"), b.get("sendspin", True), b.get("pairing", True),
         b.get("connected", True))
    d = S["devices"][did]
    if b.get("approved"):
        d.update(approved=True, label=b.get("label") or did[-4:], port=S["next_port"])
        S["next_port"] += 1
        await _esp_start(did)
    else:
        await _push({"type": "device_pending", "device": _view(d)})
    return _ok(_view(d))


async def f_kopplung(req):
    b = await req.json()
    d = S["devices"][b["device_id"]]
    d["pair"] = {"since": time.time()}
    await _push({"type": "device_pair_request", "device_id": d["device_id"]})
    return _ok({"ok": True})


async def f_online(req):
    b = await req.json()
    d = S["devices"][b["device_id"]]
    d["connected"] = bool(b.get("connected"))
    await _push({"type": "device_update", "device_id": d["device_id"], "state": {"connected": d["connected"]}})
    return _ok(_view(d))


async def f_trennen(req):
    b = await req.json() if (await req.body()) else {}
    for did, sat in list(S["sats"].items()):
        if not b.get("device_id") or b["device_id"] == did:
            sat.schliessen()
    return _ok({"ok": True})


async def f_sitzungen_weg(req):
    S["sessions"].clear()
    return _ok({"ok": True})


async def f_zustand(req):
    return _ok({"devices": [_view(d) for d in S["devices"].values()], "logins": S["logins"],
                "roh": {k: {x: v for x, v in d.items() if isinstance(v, (str, int, float, bool, list, dict, type(None)))}
                        for k, d in S["devices"].items()},
                "satelliten": {k: {"verbunden": not s.zu, "abonniert": s.abonniert, "hello": s.hello, "client": s.client_info}
                               for k, s in S["sats"].items()},
                "timer": list(S["timer"]), "abgelehnt": S["abgelehnt"], "events_clients": len(S["clients"]),
                "anfragen": list(S["anfragen"]), "sitzungen": len(S["sessions"])})


async def f_runde(req):
    b = await req.json()
    sat = S["sats"].get(b["device_id"])
    if sat is None or sat.zu or not sat.abonniert:
        return _err("kein_client", "Kein Sprach-Client verbunden", 409)
    r = await sat.runde(int(b.get("ms", 1200)), bool(b.get("ton", True)), b.get("abbrechen_nach_ms"),
                        float(b.get("warte_s", 30)))
    return _ok(r)


# --- ESPHome-Seite -------------------------------------------------------------------------------------------------------
class Satellit(asyncio.Protocol):
    """Eine angenommene Client-Verbindung (wie EchoMuseSatellite, nur das Noetige)."""

    def __init__(self, did, abweisen=False):
        self.did, self.abweisen = did, abweisen
        self.leser = P.Leser()
        self.t = None
        self.zu = False
        self.hello = False
        self.abonniert = False
        self.client_info = ""
        self.ev = asyncio.Queue()
        self.finished = []

    def connection_made(self, t):
        self.t = t

    def connection_lost(self, exc):
        self.zu = True
        if not self.abweisen and S["sats"].get(self.did) is self:
            S["sats"].pop(self.did, None)
        self.ev.put_nowait(("_zu", {}))

    def schliessen(self):
        if self.t and not self.t.is_closing():
            self.t.close()

    def senden(self, nachricht, /, **f):              # positional-only: Felder heissen auch "name"
        if self.t and not self.t.is_closing():
            self.t.write(P.encode(nachricht, **f))

    def data_received(self, data):
        try:
            msgs = self.leser.feed(data)
        except P.ProtoFehler:
            self.schliessen()
            return
        for name, mid, f in msgs:
            if self.abweisen:
                S["abgelehnt"] += 1
                self.senden("DisconnectResponse")
                self.schliessen()
                return
            self.nachricht(name, f)

    def nachricht(self, name, f):
        if name == "HelloRequest":
            self.hello = True
            self.client_info = f["client_info"]
            self.senden("HelloResponse", api_version_major=1, api_version_minor=10, server_info="echomuse-fake",
                        name="echomuse-" + self.did[-6:].lower())
        elif name == "PingRequest":
            self.senden("PingResponse")
        elif name == "DisconnectRequest":
            self.senden("DisconnectResponse")
            self.schliessen()
        elif name == "DeviceInfoRequest":
            d = S["devices"].get(self.did) or {}
            self.senden("DeviceInfoResponse", name="echomuse-" + self.did[-6:].lower(), mac_address="02:00:00:00:00:01",
                        model="Echo Dot (2nd Gen)", project_name="EchoMuse.Dot", project_version="2.27.2",
                        manufacturer="EchoMuse", friendly_name=f"{d.get('label') or ''} Voice Assistant",
                        voice_assistant_feature_flags=P.FEAT_VOICE_ASSISTANT | P.FEAT_SPEAKER | P.FEAT_API_AUDIO |
                        P.FEAT_TIMERS | P.FEAT_ANNOUNCE)
        elif name == "ListEntitiesRequest":
            # ein media_player (Typ 63, hier roh: Saga muss unbekannte Typen ueberlesen), dann Done
            body = b"\x0a\x05media\x15\x7b\x00\x00\x00\x1a\x05Media"
            self.t.write(b"\x00" + bytes([len(body)]) + bytes([63]) + body)
            self.senden("ListEntitiesDoneResponse")
        elif name == "SubscribeVoiceAssistantRequest":
            self.abonniert = bool(f["subscribe"]) and bool(f["flags"] & P.SUBSCRIBE_API_AUDIO)
        elif name == "VoiceAssistantTimerEventResponse":
            S["timer"].append(dict(f, t=time.time(), device_id=self.did))
        elif name in ("VoiceAssistantEventResponse", "VoiceAssistantResponse"):
            self.ev.put_nowait((name, f))

    async def runde(self, ms, ton, abbrechen_nach_ms, warte_s):
        t0 = time.monotonic()
        while not self.ev.empty():
            self.ev.get_nowait()
        cid = str(uuid.uuid4())
        self.senden("VoiceAssistantRequest", start=True, conversation_id=cid, flags=0, wake_word_phrase="Hey Jarvis",
                    audio_settings={"volume_multiplier": 1.0})
        out = {"events": [], "url": "", "ton": None, "fehler": "", "conversation_id": cid}
        n = ms * 16                                       # 16 kHz = 16 Abtastwerte je Millisekunde
        pcm = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / 16000)) if ton else 0)
                       for i in range(n))
        gesendet = 0
        for i in range(0, len(pcm), 640):
            if self.zu:
                break
            self.senden("VoiceAssistantAudio", data=pcm[i:i + 640])
            gesendet += 20
            if abbrechen_nach_ms is not None and gesendet >= abbrechen_nach_ms:
                self.senden("VoiceAssistantRequest", start=False)          # Barge-in: Abbruch beim Server
                out["abgebrochen"] = True
                await asyncio.sleep(0.5)
                out["events"] = self._sammeln()
                out["dauer_ms"] = int((time.monotonic() - t0) * 1000)
                return out
            await asyncio.sleep(0)
        self.senden("VoiceAssistantAudio", data=b"", end=True)
        ms = lambda: int((time.monotonic() - t0) * 1000)  # noqa: E731
        zeiten = out["zeiten"] = {"audio_ende": ms()}
        ende = time.monotonic() + warte_s
        tts, holen = None, None
        while time.monotonic() < ende:
            try:
                name, f = await asyncio.wait_for(self.ev.get(), max(0.05, ende - time.monotonic()))
            except asyncio.TimeoutError:
                break
            if name == "_zu":
                out["fehler"] = "getrennt"
                break
            if name != "VoiceAssistantEventResponse":
                out["events"].append({"typ": "response", "data": f})
                continue
            data = {x["name"]: x["value"] for x in f["data"]}
            out["events"].append({"typ": f["event_type"], "data": data})
            if f["event_type"] == P.EV_TTS_END:
                tts = data.get("url", "")
                zeiten["tts_end"] = ms()
                if tts and holen is None:
                    holen = asyncio.ensure_future(_holen(tts, t0))
            if f["event_type"] in (P.EV_RUN_END, P.EV_ERROR):
                zeiten["run_end"] = ms()
                break
        if tts:
            out["url"] = tts
            out["ton"] = await holen
            for k in ("erstes_pcm", "ton_ende"):
                if out["ton"].get(k) is not None:
                    zeiten[k] = out["ton"][k]
        if not self.zu:
            self.senden("VoiceAssistantAnnounceFinished", success=True)
        out["dauer_ms"] = int((time.monotonic() - t0) * 1000)
        return out

    def _sammeln(self):
        ev = []
        while not self.ev.empty():
            name, f = self.ev.get_nowait()
            if name == "VoiceAssistantEventResponse":
                ev.append({"typ": f["event_type"], "data": {x["name"]: x["value"] for x in f["data"]}})
        return ev


async def _holen(url, t0=None):
    """Wie em_tts_audio._stream_once: GET, Kopf lesen; 48 kHz mono S16 = Durchreichen, sonst haette der Controller ffmpeg.
    t0 (3260): Rundenbeginn - erstes_pcm/ton_ende in ms ab t0."""
    try:
        erstes = None
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=10), trust_env=False) as c:
            async with c.stream("GET", url) as r:
                buf = bytearray()
                async for teil in r.aiter_bytes():
                    buf += teil
                    if erstes is None and len(buf) > 44:
                        erstes = time.monotonic()
                    if len(buf) > 50_000_000:
                        break
        d = {"status": r.status_code, "bytes": len(buf), "ctype": r.headers.get("content-type", "")}
        if t0 is not None:
            d["erstes_pcm"] = int((erstes - t0) * 1000) if erstes is not None else None
            d["ton_ende"] = int((time.monotonic() - t0) * 1000)
        if len(buf) >= 44 and buf[:4] == b"RIFF" and buf[8:12] == b"WAVE":
            kan, rate = struct.unpack("<HI", bytes(buf[22:28]))
            bits = struct.unpack("<H", bytes(buf[34:36]))[0]
            d.update(rate=rate, kanaele=kan, bits=bits, riff_len=struct.unpack("<I", bytes(buf[4:8]))[0],
                     data_len=struct.unpack("<I", bytes(buf[40:44]))[0], pcm=len(buf) - 44,
                     kopf_platzhalter=buf[4:8] == b"\xff\xff\xff\xff" and buf[40:44] == b"\xff\xff\xff\xff",
                     pcm_b64=base64.b64encode(bytes(buf[44:44 + 4800])).decode())
        return d
    except Exception as ex:  # noqa: BLE001
        return {"status": 0, "fehler": type(ex).__name__}


async def _esp_start(did):
    if did in S["servers"]:
        return
    port = S["devices"][did]["port"]

    def fabrik():
        cur = S["sats"].get(did)
        if cur is not None and not cur.zu:
            return Satellit(did, abweisen=True)
        s = Satellit(did)
        S["sats"][did] = s
        return s
    S["servers"][did] = await asyncio.get_running_loop().create_server(fabrik, "127.0.0.1", port)


ROUTES = [Route("/api/auth/login", login, methods=["POST"]),
          Route("/api/devices", devices), Route("/api/devices/pending", pending),
          Route("/api/devices/{id}", device, methods=["GET", "PATCH", "DELETE"]),
          Route("/api/devices/{id}/approve", approve, methods=["POST"]),
          Route("/api/devices/{id}/config", config, methods=["GET", "POST"]),
          Route("/api/devices/{id}/sendspin/token", sendspin_token),
          Route("/api/devices/{id}/pair", pair, methods=["POST"]),
          WebSocketRoute("/api/events", events),
          Route("/_fake/reset", f_reset, methods=["POST"]), Route("/_fake/geraet", f_geraet, methods=["POST"]),
          Route("/_fake/kopplung", f_kopplung, methods=["POST"]), Route("/_fake/online", f_online, methods=["POST"]),
          Route("/_fake/runde", f_runde, methods=["POST"]), Route("/_fake/trennen", f_trennen, methods=["POST"]),
          Route("/_fake/sitzungen_weg", f_sitzungen_weg, methods=["POST"]), Route("/_fake/zustand", f_zustand)]


def app():
    return Starlette(routes=ROUTES)


async def _main(port):
    global LOOP
    LOOP = asyncio.get_running_loop()
    _reset()
    srv = uvicorn.Server(uvicorn.Config(app(), host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    await srv.serve()


def starten(port=PORT, esp=ESP):
    """Im Prozess der Reihe starten (eigener Thread mit eigenem Loop). Wartet, bis der Port antwortet."""
    global ESP
    ESP = esp
    th = threading.Thread(target=lambda: asyncio.run(_main(port)), daemon=True)
    th.start()
    for _ in range(100):
        try:
            httpx.get(f"http://127.0.0.1:{port}/_fake/zustand", timeout=1, trust_env=False)
            return th
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError("fakeechomuse startet nicht")


if __name__ == "__main__":
    if len(sys.argv) > 2:
        ESP = int(sys.argv[2])
    asyncio.run(_main(int(sys.argv[1]) if len(sys.argv) > 1 else PORT))
