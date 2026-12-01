"""Gjallarhorn-Steuerung (Saga 2.5, Paket P3; Konzept v2 §2.1-2.4, §2.6, §2.10): Knotenregister, Saga-Signaturschluessel,
Medien-Token, Kandidaten im Beitritt und Steuerkanal horn-ctl/1 (WebSocket /api/horn/ctl).

Python bleibt die Instanz fuer Rechte und Signale (saga/calls.py). Medienbytes laufen nie durch Python: Geraete senden
Ton und Bild direkt an einen Knoten (gjallarhorn/, Go), Python stellt nur kurzlebige, signierte Medien-Token aus.

Medien-Token (Gegenstueck gjallarhorn/horntoken.go):
    h1.<payload>.<sig>   payload = B64URL(JSON), sig = B64URL(Ed25519(horn_sign, "saga-horn-token/1." + payload))
    JSON {v:1, node, call_ref, peer_ref, leg_ref, role: audio|video|both, pub: [a,v,s], max_kbit, udp_ok,
          dev_class: desktop|mobile, exp: jetzt + 60 s, jti}
  call_ref/peer_ref/leg_ref leitet Saga je (Anruf, Knoten[, Geraet[, Rolle]]) mit HMAC aus einem Geheimnis ab - je Knoten
  andere, zufaellig aussehende Kennungen, keine Konto- oder Geraetenamen. Der Knoten prueft lokal (kein Rueckruf), nimmt
  jedes Token nur einmal (jti) und nur fuer sich selbst (node). Ein Bein je leg_ref; ein zweites ersetzt das erste.
  horn_sign: Ed25519, liegt verschluesselt in den Einstellungen (Bereich "horn", Fernet "enc:" wie alle Geheimnisse).

Steuerkanal horn-ctl/1 (der Knoten verbindet sich AUSGEHEND, gjallarhorn/ctl.go): challenge -> hello (vom Knoten
signiert) -> welcome {node_id, saga_pub, origin, rooms, want, solo, drain, cert}; danach Folgenummern je Richtung.
Saga -> Knoten: open, close, kick, ping, drain, peers, version, cert, acme_txt (Antwort), remove (signiert).
Knoten -> Saga: load (alle 5 s), closed, pong, addr, cert, update, acme_txt (DNS-01, nur der eigene Name).
Zugang: eingebauter Knoten mit dem gemeinsamen Geheimnis SAGA_HORN_KEY von saga-media; gekoppelte Knoten (P6,
"Erweitern", saga/horn_ops.py) nur mit dem beim Koppeln registrierten Knotenschluessel (hello-Signatur ueber die
Challenge) - gesperrte Schluessel (Entfernen) bekommen 4410.

P9 (Kaskade, saga/horn_bridge.py): Saga -> Knoten zusaetzlich cascade {bridge, url, peer, peer_pub, token, mine},
uncascade {bridge}, quota_off {q, secs}; Knoten -> Saga in der Lastmeldung bridges {id: {st, peer, why}} und quotas.
Kaskaden-Token (Gegenstueck gjallarhorn/bifrost.go):
    c1.<payload>.<sig>   sig = B64URL(Ed25519(horn_sign, "saga-horn-cascade/1." + payload))
    JSON {v:1, bridge, node, room, role: accept|dial, peer_node, peer_pub, q?, q_legs?, q_kbit?, exp: jetzt + 60 s, jti}
P10 (Teilen, saga/fed_horn.py): Medien-Token fuer Teilnehmende verbundener Server tragen q (zufaellige Kennung je
Server), q_legs und q_kbit - der Knoten setzt das Kontingent durch."""
import asyncio
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from urllib.parse import urlparse
from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import JSONResponse

import auth
from db import connect as _db
from saga import bus, testclock
from saga.core import BASE_URL, E, MEDIA_KEY, SECRET
from version import VERSION, parse as _vparse

router = APIRouter()

HORN_KEY = E.pop("SAGA_HORN_KEY", "")   # von saga-media (eingebauter Knoten); nicht an Kindprozesse weitergeben
PROTO = "horn-ctl/1"
TOKEN_TTL = 60                          # Medien-Token gelten 60 s
READY_S = 30                            # Knoten gilt als bereit, solange seine letzte Lastmeldung juenger ist
GRACE_S = 15                            # ... bei getrennter Steuerung (Neuverbindung laeuft) nur so lange
SEEN_EVERY = 10                         # Lastmeldung hoechstens so oft in die Datenbank (Bereitschaft fuer alle Prozesse)
CANDIDATES = 3                          # Kandidaten im Beitritt (§2.6)
CASCADE = True                          # P9: Kaskade zwischen Knoten - Kandidaten auch auf anderen Knoten (Bonus "schon hier")
MAX_KBIT = 4000                         # Eingang je Bein (§3.4)
FULL, PENALTY = 0.9, 0.7                # Auslastung: ab 90 % voll, ab 70 % Abzug bei der Wahl
# Endpunkte je Anruf (Video, nur Ton) nach Weg (§1.4, Entscheidung 4). 2.6 (2263-9, tools/perf/horn-2263.json; Entscheidung 26.11.
# Fragen A/B): Tunnel/TCP Video 16 (vorher 12), UDP Ton 50 (vorher 100 - 100 war in der Messung rot, Bugs-DB 2449/2451);
# Ton 50 freigegeben trotz Python-Last beim Beitritt (Folgearbeit 2451).
LIMITS = {"tcp": (16, 50), "udp": (25, 50)}
PUB = {"audio": ["a"], "video": ["v", "s"], "both": ["a", "v", "s"]}
LEGS_PER_DEV = 2                        # 2263-4: ueber TCP/Tunnel je Geraet zwei Beine (Ton + Bild, auch im Tonanruf, NODE.md)
# 2263-4 "geschaetzte Kapazitaet" (Admin, Plan 2263 Frage 7): Rechenkosten je Geraet in Kernen und Upload je Geraet in
# Mbit/s aus der Messreihe 2263-9 (tools/perf/horn-2263.json "kapazitaet", i7-10875H, hoechste freie Stufe). CAP_* gilt fuer
# Knoten mit eigenem Namen (UDP/TCP), CAP_TUNNEL fuer den eingebauten im Tunnel-Betrieb (inkl. saga-media, das den Tunnel
# traegt). None = kein Messwert: die Zeile erscheint dann nicht (capacity).
CAP_CORE = {"video": 0.016, "audio": 0.0046}
CAP_MBIT = {"video": 2.1, "audio": 0.13}
CAP_TUNNEL = {"core": {"video": 0.017, "audio": 0.0058}, "mbit": {"video": 1.1, "audio": 0.12}}

_SK = {"k": None, "pub": ""}
_LOCK = threading.Lock()
_LIVE = {}                              # node_id -> {"load": {...}, "at": t, "db": t}  (nur dieser Prozess)
_CONNS = {}                             # node_id -> _Conn (Steuerverbindung in diesem Prozess)
HOOKS = {}                              # saga/horn_ops.py: acme_txt, addr (gekoppelte Knoten, P6/P7)
_GEN = {}                               # node_id -> Generation der juengsten Steuerverbindung (Abbau vs. Neuverbindung)
_GEN_LOCK = threading.Lock()


def _b64u(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


HORN_ON_Y = "horn_on_y"                 # Merker: calls.horn wurde ab 2.6 bewusst gesetzt (Admin-Formular, run.py einstellen)
HORN_DEFAULT = True                     # 2263-4 "Standard an" (Frage 3, nach der Messreihe 2263-9): Gjallarhorn ab Werk an


def horn_flag(cfg=None):
    """Gespeicherte Entscheidung "Gjallarhorn" (calls.horn) mit Merker wie horn_all_on: mit Merker horn_on_y gilt der
    gespeicherte Wert (auch aus). Ohne Merker (nie gesetzt bzw. Altwert von vor 2.6 - das Admin-Formular schrieb bei jedem
    Speichern horn mit, auch "aus") gilt der Standard HORN_DEFAULT: ab 2.6 an, also auch ein Altwert "aus" = an.
    cfg: das calls-Dict (Standard: aktuelle Einstellungen)."""
    c = (auth.settings().get("calls") or {}) if cfg is None else cfg
    if not c.get(HORN_ON_Y):
        return HORN_DEFAULT or bool(c.get("horn"))
    return bool(c.get("horn", HORN_DEFAULT))


def horn_on(cfg=None):
    """2.5 Gjallarhorn (Feature-Flag calls.horn): Gruppenanrufe ueber Knoten mit Frame-E2E saga-horn/v1. Einzige
    Lesestelle (2263-4) - saga/calls.py, die Foederation (CAPS2), Admin und run.py fragen hierueber; nie roh calls.horn
    lesen. Wirkt nur mit eingeschalteten Anrufen (calls.enabled). cfg: das calls-Dict (Standard: aktuelle Einstellungen)."""
    c = (auth.settings().get("calls") or {}) if cfg is None else cfg
    return horn_flag(c) and bool(c.get("enabled", True))


def einport():
    """2.5 "Ein Name, ein Port" (saga-media mit SAGA_TLS=1, media/einport.go): Saga, TURN-TLS und ICE-TCP teilen sich
    einen Port; der eingebaute Knoten laeuft dann immer (Zertifikat fuer den Saga-Namen), Anrufe nur mit calls.horn."""
    return os.environ.get("SAGA_EINPORT") == "1"


def einport_port():
    """Port nach aussen (aus BASE_URL, Standard 443): Adresse und Kandidaten des eingebauten Knotens."""
    from urllib.parse import urlsplit
    try:
        return urlsplit(os.environ.get("BASE_URL", "")).port or 443
    except ValueError:
        return 443


def builtin_on():
    """Admin-Schalter "Eingebauten Knoten fuer Anrufe nutzen" (calls.horn_builtin, Standard an). Aus: saga-media startet
    ihn nicht, Anrufe laufen nur ueber gekoppelte Knoten (keiner bereit: Mesh 2.4)."""
    return bool((auth.settings().get("calls") or {}).get("horn_builtin", True))


HORN_ALL_Y = "horn_all_y"               # Merker: calls.horn_all wurde unter Grundsatz Y bewusst gesetzt (Admin/einstellen)


def horn_all_on(cfg=None):
    """2.5 Grundsatz Y: "Alle Anrufe ueber Knoten (auch 1:1)" (calls.horn_all) ist ab Werk AN. Ein gespeichertes horn_all
    von vor Y (ohne Merker horn_all_y - das alte Admin-Formular schrieb bei jedem Speichern horn_all: false mit) gilt als
    nicht gesetzt, also an. Erst ein Speichern unter Y (Admin-Formular, run.py einstellen) setzt den Merker - dann gilt der
    gespeicherte Wert, auch aus. Wirkt nur bei eingeschaltetem Gjallarhorn (calls.horn, siehe calls.horn_dm_on).
    cfg: das calls-Dict (Standard: aktuelle Einstellungen)."""
    c = (auth.settings().get("calls") or {}) if cfg is None else cfg
    if not c.get(HORN_ALL_Y):
        return True
    return bool(c.get("horn_all", True))


def version_ok(v):
    """horn-ctl/1: Knoten der eigenen und der vorigen Minor-Version (neuere auch - sie folgen der Zielversion)."""
    a, b = _vparse(v), _vparse(VERSION)
    return a[0] == b[0] and a[1] >= b[1] - 1


# --- Saga-Signaturschluessel horn_sign ------------------------------------------------------------------------------
def _signer():
    """Ed25519-Schluessel von Saga (einmal erzeugt, verschluesselt in den Einstellungen). Mehrere Prozesse an derselben
    Datenbank: wer zuerst schreibt, gewinnt; alle lesen danach dasselbe."""
    if _SK["k"] is not None:
        return _SK["k"]
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    with _LOCK:
        if _SK["k"] is not None:
            return _SK["k"]
        for _ in range(2):
            seed = _seed(auth.settings(fresh=True).get("horn") or {})
            if seed:
                k = Ed25519PrivateKey.from_private_bytes(seed)
                _SK.update(k=k, pub=base64.b64encode(k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode())
                return k
            seed = secrets.token_bytes(32)
            pub = base64.b64encode(Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
            v = json.dumps({"sign_sk": auth._enc(base64.b64encode(seed).decode()), "sign_pk": pub})
            with _db() as c, c:
                row = c.execute("SELECT v FROM setting WHERE k='horn'").fetchone()
                if row is None:
                    c.execute("INSERT INTO setting (k, v) VALUES ('horn', ?) ON CONFLICT (k) DO NOTHING", (v,))
                elif not _seed(_dec_horn(row[0])):          # unlesbar (SECRET_KEY gewechselt): neu
                    c.execute("UPDATE setting SET v=? WHERE k='horn' AND v=?", (v, row[0]))
                _rekey_note(c)
            auth._settings_cache["v"] = None
        raise RuntimeError("horn_sign nicht lesbar")


def _rekey_note(c):
    """Neuer Signaturschluessel, obwohl schon Knoten gekoppelt sind (SECRET_KEY gewechselt, Wiederherstellung ohne die
    Einstellung horn): die Knoten haben den alten Schluessel angeheftet und lehnen Saga ab (sicher, aber still). Fuer den
    Hinweis im Admin-Bereich (Anrufe) merken, ab wann - aeltere gekoppelte Knoten muessen neu gekoppelt werden."""
    if c.execute("SELECT 1 FROM horn_node WHERE builtin=0 AND removed IS NULL LIMIT 1").fetchone():
        c.execute("INSERT INTO setting (k, v) VALUES ('horn_rekey', ?) ON CONFLICT (k) DO UPDATE SET v=EXCLUDED.v",
                  (json.dumps({"at": time.time()}),))
        print("horn: neuer Saga-Signaturschluessel - gekoppelte Knoten muessen neu gekoppelt werden", flush=True)


def rekey_nodes(c):
    """Gekoppelte Knoten von vor dem letzten Schluesselwechsel, die nicht verbunden sind (Admin-Hinweis)."""
    rk = auth.settings().get("horn_rekey")
    at = rk.get("at") if isinstance(rk, dict) else None
    if not isinstance(at, (int, float)):
        return []
    return sorted(r[1] for r in c.execute("SELECT id, name FROM horn_node WHERE builtin=0 AND removed IS NULL AND created < ?",
                                           (at,)).fetchall() if r[0] not in _CONNS)


def _dec_horn(raw):
    try:
        d = json.loads(raw)
    except ValueError:
        return {}
    return {"sign_sk": auth._dec(d.get("sign_sk"))} if isinstance(d, dict) else {}


def _seed(h):
    try:
        s = base64.b64decode(h.get("sign_sk") or "", validate=True)
    except ValueError:
        return None
    return s if len(s) == 32 else None


def saga_pub():
    _signer()
    return _SK["pub"]


# --- Kennungen und Medien-Token -------------------------------------------------------------------------------------
_REFK = hashlib.sha256(("saga-horn-ref|" + SECRET).encode()).digest()


def _ref(*parts):
    return _b64u(hmac.new(_REFK, "|".join(parts).encode(), hashlib.sha256).digest()[:16])


def call_ref(cid, node_id):
    return _ref("call", cid, node_id)


def peer_ref(cid, node_id, dev, gen=0):
    """Kennung eines Geraets am Knoten. 2.5 (Anruf-Uebergabe L1): gen = Beitrittsgeneration des Endpunkts (gen_of) - jeder
    (Wieder-)Beitritt bekommt eine neue Kennung, damit die Sperre nach kick (Knoten: 3 min je Raum und Kennung) nur das
    alte Bein trifft und ein Geraet sofort zurueckkehren kann (Hin- und Herwechseln). gen 0 = Kennung wie vor 2.5."""
    return _ref("peer", cid, node_id, dev, str(int(gen))) if gen else _ref("peer", cid, node_id, dev)


def gen_of(joined):
    """Beitrittsgeneration aus dem Beitrittszeitpunkt eines Endpunkts (ms; 0 ohne Zeitpunkt). Geht ueber Servergrenzen
    als legs[].gen mit (der Server, der den Anruf fuehrt, legt sie fest; Kopien uebernehmen sie)."""
    try:
        return int(round(float(joined) * 1000)) if joined else 0
    except (TypeError, ValueError):
        return 0


def leg_gen(c, cid, dev):
    r = c.execute("SELECT joined FROM chat_call_leg WHERE call_id=? AND device=?", (cid, dev)).fetchone()
    return gen_of(r[0]) if r else 0


def leg_ref(cid, node_id, dev, role):
    return _ref("leg", cid, node_id, dev, role)


def token(node, cid, dev, role, udp_ok=False, dev_class="desktop", pub=None, max_kbit=MAX_KBIT, now=None, quota=None, gen=0):
    """Medien-Token fuer ein Bein (role audio | video | both) dieses Geraets auf dem Knoten. quota (P10, geteilter Knoten):
    {q, legs, kbit} des verbundenen Servers. gen: Beitrittsgeneration (peer_ref). leg_ref bleibt je (Anruf, Knoten, Geraet,
    Rolle) gleich - ein neues Bein ersetzt das alte (Ton-Recht nach promote, Wiedereintritt)."""
    body = {"v": 1, "node": node["name"], "call_ref": call_ref(cid, node["id"]), "peer_ref": peer_ref(cid, node["id"], dev, gen),
            "leg_ref": leg_ref(cid, node["id"], dev, role), "role": role, "pub": PUB[role] if pub is None else pub,
            "max_kbit": int(max_kbit), "udp_ok": bool(udp_ok), "dev_class": "mobile" if dev_class == "mobile" else "desktop",
            "exp": int(now or time.time()) + TOKEN_TTL, "jti": _b64u(secrets.token_bytes(12))}
    if quota:
        body.update(q=quota["q"], q_legs=int(quota["legs"]), q_kbit=int(quota["kbit"]))
    p = _b64u(json.dumps(body, separators=(",", ":")).encode())
    return "h1." + p + "." + _b64u(_signer().sign(("saga-horn-token/1." + p).encode()))


def bridge_id(cid, a, b):
    """Kennung der Bruecke zwischen zwei Knoten-Schluesseln eines Anrufs (a waehlt, b nimmt an)."""
    return _ref("bridge", cid, a, b)


def quota_key(pid):
    """Kontingent-Kennung eines verbundenen Servers an unseren Knoten (zufaellig aussehend, je Saga anders)."""
    return _ref("quota", str(pid))


def ctoken(role, bridge, node, room, peer_node, peer_pub, quota=None, now=None):
    """Kaskaden-Token (P9) fuer den Knoten node (Name): role accept (die Gegenseite waehlt) bzw. dial (er selbst)."""
    body = {"v": 1, "bridge": bridge, "node": node, "room": room, "role": role, "peer_node": peer_node, "peer_pub": peer_pub,
            "exp": int(now or time.time()) + TOKEN_TTL, "jti": _b64u(secrets.token_bytes(12))}
    if quota:
        body.update(q=quota["q"], q_legs=int(quota["legs"]), q_kbit=int(quota["kbit"]))
    p = _b64u(json.dumps(body, separators=(",", ":")).encode())
    return "c1." + p + "." + _b64u(_signer().sign(("saga-horn-cascade/1." + p).encode()))


# --- Knotenregister -------------------------------------------------------------------------------------------------
N_COLS = "id, name, pub, builtin, url, udp, share, version, state, load, seen, v4, v6, port, cert, upd, drain, link_mbit"


def _nrow(r):
    return dict(zip([x.strip() for x in N_COLS.split(",")], r)) if r else None


def nodes(c):
    return [_nrow(r) for r in c.execute(f"SELECT {N_COLS} FROM horn_node WHERE removed IS NULL ORDER BY builtin DESC, name").fetchall()]


def node_by_id(c, nid):
    return _nrow(c.execute(f"SELECT {N_COLS} FROM horn_node WHERE id=? AND removed IS NULL", (nid,)).fetchone()) if nid else None


def util(n):
    """Auslastung = max(cpu, Upload / link_mbit, Beine / max_legs) aus der letzten Lastmeldung (§2.6)."""
    ld = (_LIVE.get(n["id"]) or {}).get("load") or n.get("load") or {}
    try:
        u = max(float(ld.get("cpu") or 0), float(ld.get("legs") or 0) / max(1, int(ld.get("max_legs") or 48)))
        if n.get("link_mbit"):
            u = max(u, float(ld.get("up") or 0) / max(1, int(n["link_mbit"])))
    except (TypeError, ValueError):
        u = 0.0
    return 1.0 if ld.get("state") in ("voll", "draining", "update", "fehler") or n.get("drain") else u


def cert_ok(n, now=None):
    """Jeder Knoten braucht ein gemeldetes, gueltiges Zertifikat (Browser pruefen es): "ok" (Datei, DNS-01, TLS-ALPN-01)
    bzw. "self" nur mit HORN_TLS_SELF (Tests). 2.5 (horn-admin): auch der eingebaute - vorher galt er immer als bereit und
    wurde ohne Zertifikat als erster angeboten (Anrufe scheiterten erst am TLS). 2.5 (einport, Pruefer-Fund pruef-horn):
    mit gemeldetem Ablauf (not_after) nur bis dahin - vorher blieb ein Knoten mit abgelaufenem Zertifikat "bereit"; die
    Knoten melden ihr Zertifikat inzwischen alle 12 h und bei jeder Aenderung."""
    ce = n.get("cert") or {}
    if ce.get("state") == "tunnel":                    # 2.5 A3: Tunnel-Betrieb - TLS endet am Reverse Proxy vor Saga
        return bool(n.get("builtin"))
    if ce.get("state") not in ("ok", "self"):
        return False
    try:
        na = int(ce.get("not_after") or 0)
    except (TypeError, ValueError):
        na = 0
    return not na or na > (now or time.time())


def _welcoming(nid):
    """Bugs-DB 2254: Steuerverbindung schon eingetragen, aber _welcome hat die Wege (ws/tunnel/ice_tcp in _LIVE) noch
    nicht gesetzt - in diesem Fenster nimmt der Knoten keine neuen Beine an (sonst bekaeme ein Anruf Vorgabe-Wege).
    Nur, solange es noch gar keine Wege gibt (erstes Verbinden nach dem Start von Saga): beim Wiederverbinden gelten die
    bisherigen Wege weiter, so zieht kein laufender Anruf unnoetig um (Pruefer 2254)."""
    k = _CONNS.get(nid)
    return k is not None and not getattr(k, "welcomed", True) and "ws" not in (_LIVE.get(nid) or {})


def ready(n, now=None):
    """Knoten nimmt neue Beine an: verbunden (Lastmeldung juenger als READY_S), Zustand ok, nicht voll, nicht im Leeren,
    passende Version, Zertifikat da, Anmeldung fertig (_welcome); der eingebaute nur mit dem Admin-Schalter."""
    now = now or time.time()
    if _welcoming(n["id"]):
        return False
    live = _LIVE.get(n["id"])
    seen = max(n.get("seen") or 0, (live or {}).get("at") or 0)
    if n.get("builtin") and not (builtin_on() and horn_on()):   # einport: laeuft auch ohne calls.horn (nur Zertifikat)
        return False
    win = READY_S if n["state"] == "ok" else GRACE_S       # Steuerung kurz weg: hoechstens GRACE_S seit der letzten Meldung
    return (n["state"] in ("ok", "getrennt") and now - seen < win and util(n) < FULL and bool(n.get("url")) and not n.get("drain")
            and version_ok(n.get("version")) and cert_ok(n, now))


def alive(n, now=None):
    """Knoten laeuft und behaelt seine Anrufe: verbunden, Zustand ok bzw. voll, nicht im Leeren/Update/Fehler, passende
    Version, Zertifikat da - anders als ready() auch ueber der Lastgrenze (Kaskade: bestehende Bruecken bleiben, nur neue
    Beine meiden einen vollen Knoten). Bewusst OHNE die Pruefung auf _welcome (Bugs-DB 2254): ein Wiederverbinden darf
    laufende Anrufe nicht fuer Millisekunden als verloren erscheinen lassen."""
    now = now or time.time()
    live = _LIVE.get(n["id"])
    seen = max(n.get("seen") or 0, (live or {}).get("at") or 0)
    if n.get("builtin") and not (builtin_on() and horn_on()):
        return False
    ld = (live or {}).get("load") or n.get("load") or {}
    win = READY_S if n["state"] == "ok" else GRACE_S
    return (n["state"] in ("ok", "getrennt") and now - seen < win and bool(n.get("url")) and not n.get("drain")
            and ld.get("state") not in ("draining", "update", "fehler") and version_ok(n.get("version")) and cert_ok(n, now))


def ready_nodes(c, now=None, ws=False):
    """Bereite Knoten, beste zuerst (kleine Auslastung; ab PENALTY Abzug). ws (2.5 A3, Vertrag S10): das Geraet kann den
    Medien-Tunnel (caps "ws", True bzw. "ws") - nur dann zaehlen Knoten im Tunnel-Betrieb (sonst fuer Browser und aeltere
    Apps unerreichbar: kein TURN-TLS, kein ICE-TCP; UDP aus dem Selbsttest ist fuer den Browser kein sicherer Beleg).
    ws = "frames" (2.5 B2, Vertrag S12.5): Browser mit dem Rahmen-Weg - Tunnel-Knoten nur, wenn sie ihn anbieten.
    2.6 (Bugs-DB 2447, Entscheidung 26.11., Frage D): unter der Abzugsgrenze PENALTY kommen Knoten mit UDP vor Knoten ohne - ein
    neuer Anruf startet so auf einem UDP-faehigen Knoten, sobald einer bereit ist (vorher gewann bei gleicher Last immer
    der eingebaute im Tunnel-Betrieb, und die beim Start festgehaltene Grenze war die TCP-Grenze, auch wenn alle Geraete
    ueber UDP auf horn-1 liefen). Innerhalb gleicher UDP-Faehigkeit wie bisher: kleine Auslastung, dann der eingebaute.
    Ab PENALTY zaehlt die UDP-Faehigkeit nicht mehr (ein stark belasteter UDP-Knoten verdraengt keinen freien)."""
    ns = [n for n in nodes(c) if ready(n, now) and reachable(n, ws)]
    ns.sort(key=lambda n: (last_resort(n, ws), util(n) >= PENALTY, not n.get("udp"), util(n), not n["builtin"], n["name"]))
    return ns


def last_resort(n, ws):
    """2.5 B2 (Pruefer): Fuer Browser mit dem Rahmen-Weg ist ein Tunnel-Knoten ohne UDP nur der letzte Weg (Rahmen ueber
    TCP, mehr Rechenlast im Browser) - gibt es einen anderen bereiten Knoten (z. B. horn-1 mit UDP), kommt der zuerst,
    unabhaengig von der Last. Sonst (Geraete mit "ws", Tunnel-Knoten mit UDP, nur Tunnel-Knoten) wie bisher."""
    return ws == "frames" and tunnel_mode(n) and not n.get("udp")


def busy(c, ws=False, now=None, share=False):
    """2.6 (2263-4): kein Knoten bereit, aber nur weil sie ausgelastet sind - mindestens ein Knoten laeuft (alive), ist fuer
    dieses Geraet erreichbar und hat util >= FULL (bzw. meldet "voll"). Dann ist er erreichbar, nimmt aber gerade keine
    neuen Beine an (join_block "node" mit busy: true, docs/APP-API.md; Bugs-DB 2427 auch beim 1:1-Start, fallback "node").
    share: nur mit anderen Servern geteilte Knoten (fed_horn.shared_nodes)."""
    now = now or time.time()
    return any(alive(n, now) and reachable(n, ws) and util(n) >= FULL and (not share or n.get("share")) for n in nodes(c))


def any_ready(c, ws=False):
    return horn_on() and bool(ready_nodes(c, ws=ws))


def reachable(n, ws):
    """Erreicht ein Geraet mit diesem Weg (caps_reach) den Knoten? Tunnel-Knoten nur mit "ws" bzw. "frames" (S10/S12.5)."""
    if not tunnel_mode(n):
        return True
    return ws is True or ws == "ws" or (ws == "frames" and frames_ok(n))


def caps_reach(caps):
    """Weg eines Geraets zu Knoten im Tunnel-Betrieb aus seinen caps: "ws" (Medien-Tunnel der Apps/Huelle, Vertrag S10),
    "frames" (Rahmen-Weg der Browser, B2, S12.5) oder False. caps als Liste oder JSON-Text (calls.caps_in)."""
    if isinstance(caps, str):
        try:
            caps = json.loads(caps)
        except ValueError:
            return False
    if not isinstance(caps, (list, tuple, set)):
        return False
    if "ws" in caps:
        return "ws"
    if "frames" in caps:
        return "frames"
    return False


def caps_ws(caps):
    """Geraet erreicht Tunnel-Knoten (caps "ws" bzw. "frames")."""
    return bool(caps_reach(caps))


def leg_ws(c, cid, dev):
    """Weg zu Tunnel-Knoten (caps_reach) am Endpunkt dieses Geraets im Anruf (Saga merkt sich die caps je Endpunkt)."""
    r = c.execute("SELECT caps FROM chat_call_leg WHERE call_id=? AND device=?", (cid, dev)).fetchone()
    return caps_reach(r[0] if r else None)


def tunnel_only(c, cid, now=None):
    """Der Anruf laeuft nur auf eigenen Knoten im Tunnel-Betrieb (aktive Endpunkte) - Geraete ohne "ws" erreichen ihn nicht."""
    rows = c.execute("SELECT DISTINCT node FROM chat_call_leg WHERE call_id=? AND state='active' AND node IS NOT NULL "
                     "AND node NOT LIKE 'f:%'", (cid,)).fetchall()
    if not rows:
        return False
    ns = {n["id"]: n for n in nodes(c)}
    return all(r[0] in ns and tunnel_mode(ns[r[0]]) for r in rows)


def call_node(c, cid):
    """Eigener Knoten, auf dem der Anruf laeuft (die meisten aktiven Endpunkte), oder None. Knoten anderer Server (P10:
    node = 'f:<server>:<name>') zaehlen nicht."""
    r = c.execute("SELECT node FROM chat_call_leg WHERE call_id=? AND state='active' AND node IS NOT NULL AND node NOT LIKE 'f:%' "
                  "GROUP BY node ORDER BY COUNT(*) DESC, node LIMIT 1", (cid,)).fetchone()
    return r[0] if r else None


def call_node_ready(c, cid, ns=None):
    """Bereiter Knoten des Anrufs mit den meisten Endpunkten - None, wenn keiner bereit ist (Leeren, Entfernen, weg).
    Beim Umzug folgen so alle dem ersten, der schon auf dem neuen Knoten ist."""
    rows = c.execute("SELECT node FROM chat_call_leg WHERE call_id=? AND state='active' AND node IS NOT NULL AND node NOT LIKE 'f:%' "
                     "GROUP BY node ORDER BY COUNT(*) DESC, node", (cid,)).fetchall()
    if not rows:
        return None
    ok = {n["id"] for n in (ready_nodes(c) if ns is None else ns)}
    return next((r[0] for r in rows if r[0] in ok), None)


def legs_need(udp=False):
    """2263-4: Beine, die ein Anruf an der wirksamen Grenze am Knoten braucht - ueber TCP/Tunnel LEGS_PER_DEV je Geraet
    (TCP-Grenze), mit UDP ein Bein je Geraet (UDP-Grenze), dazu Reserve bis zur Lastgrenze FULL (ab 90 % gilt ein Knoten
    als voll). Admin-Warnung, wenn max_legs eines Knotens darunter liegt (horn_ops.admin_state)."""
    vt, at = limits(None, udp=False)
    need = LEGS_PER_DEV * max(vt, at)
    if udp:
        vu, au = limits(None, udp=True)
        need = max(need, max(vu, au))
    return -(-need * 10 // int(FULL * 10))            # aufgerundet need / FULL (ganzzahlig)


def capacity(n, cores, max_legs=0):
    """2263-4 Geruest: "reicht fuer etwa N mit Video / M nur Ton gleichzeitig" je Knoten aus den gemessenen Kosten je
    Geraet (CAP_CORE bzw. CAP_TUNNEL im Tunnel-Betrieb), den Kernen des Knotens (hello cores - ab Knoten 2.6 mit CPU-Quote der
    cgroup, Bugs-DB 2450; aeltere melden die Kerne des Rechners), max_legs und - nur wenn bekannt - link_mbit.
    Ohne Messwerte (None) oder ohne Kerne: None (keine Anzeige)."""
    try:
        cores = int(cores or 0)
    except (TypeError, ValueError):
        cores = 0
    tun = bool(n.get("id")) and tunnel_mode(n)
    core, mbit = (CAP_TUNNEL["core"], CAP_TUNNEL["mbit"]) if tun else (CAP_CORE, CAP_MBIT)
    if cores <= 0 or any(core.get(k) is None for k in ("video", "audio")):
        return None
    out = {}
    for k in ("video", "audio"):
        m = int(cores * FULL / core[k])
        if max_legs:
            m = min(m, int(max_legs * FULL) // LEGS_PER_DEV)
        if n.get("link_mbit") and mbit.get(k):
            m = min(m, int(n["link_mbit"] * FULL / mbit[k]))
        out[k] = max(0, m)
    return out


def note_full(c):
    """Ein Anruf wurde begrenzt, weil kein Knoten frei war (Erweitern-Hinweis im Admin-Bereich)."""
    try:
        c.execute("UPDATE horn_node SET stats=jsonb_set(COALESCE(stats, '{}'::jsonb), '{full}', to_jsonb(?::double precision)) "
                  "WHERE removed IS NULL", (time.time(),))
    except Exception as ex:  # noqa: BLE001 - nur ein Hinweis
        print(f"horn: note_full: {type(ex).__name__}", flush=True)


# --- Testhaken fuer das Messwerkzeug (2263-9, Bugs-DB 2438) ---------------------------------------------------------
# Nur mit SAGA_TEST_HOOKS=1 UND gueltigem SAGA_TEST_TOKEN (testclock.enabled, dieselbe Pruefung wie /_test/*); sonst, bei
# leerem Wert oder Unsinn genau wie ohne. Werte kommen aus der Umgebung des Server-Prozesses (nicht ueber HTTP setzbar):
#   SAGA_TEST_HORN_LIMITS='{"tcp":[16,50],"udp":[25,100]}'   Obergrenzen je Weg statt LIMITS (2 <= Video <= Ton <=
#       LIMITS_TOP, je Weg optional); der Admin kann weiter nur senken (tools/perf/horn_last.py: M2/M5/M4 mit 16 Video)
#   SAGA_TEST_HORN_PIN='{"<konto>":"<knotenname>|@builtin"}'  Kandidaten der Geraete dieses Kontos nur auf diesem Knoten
#       (horn_web.candidates; Browser fest je Knoten fuer die Latenz "gleicher Knoten" / "ueber Bruecke")
# Obergrenze des Testhakens (Messreihen ueber den Grenzen, z. B. Ton 100 fuer 2449) - fest, seit LIMITS darunter liegt
# (2263 Grenzwerte: Ton UDP 50). calls.SIG_TARGETS_MAX folgt LIMITS_TOP, damit der Haken auch signalisieren kann.
LIMITS_TOP = max(100, max(n for va in LIMITS.values() for n in va))
_TEST = {}                              # Name -> (Rohwert, geprueft)


def _test_env(name, check):
    """Geprueften Testwert name (check(json) -> Wert oder None) - None ohne Testhaken, ohne Wert oder bei Unsinn."""
    if not testclock.enabled():
        return None
    raw = os.environ.get(name) or ""
    if not raw.strip():
        return None
    hit = _TEST.get(name)
    if hit and hit[0] == raw:
        return hit[1]
    try:
        v = check(json.loads(raw))
    except (ValueError, TypeError, RecursionError):     # RecursionError: tief verschachtelt ("[[[[..."), sonst 500 je Aufruf
        v = None
    _TEST[name] = (raw, v)
    print(f"horn: TESTHAKEN {name} " + ("aktiv: " + json.dumps(v, sort_keys=True) if v is not None else "ungueltig - ignoriert"), flush=True)
    return v


def _chk_limits(v):
    if not isinstance(v, dict) or not v or set(v) - set(LIMITS):
        return None
    out = {}
    for k, x in v.items():
        if not (isinstance(x, list) and len(x) == 2 and all(type(i) is int for i in x) and 2 <= x[0] <= x[1] <= LIMITS_TOP):
            return None
        out[k] = (x[0], x[1])
    return out


def _chk_pin(v):
    if not isinstance(v, dict) or not v or len(v) > 64:
        return None
    if not all(isinstance(k, str) and isinstance(x, str) and 0 < len(k) < 300 and 0 < len(x) < 254 for k, x in v.items()):
        return None
    return {k: x.strip().lower() for k, x in v.items()}


def test_limits():
    """Testhaken SAGA_TEST_HORN_LIMITS -> {"tcp": (v, a), ...} oder None."""
    return _test_env("SAGA_TEST_HORN_LIMITS", _chk_limits)


def test_pins():
    """Testhaken SAGA_TEST_HORN_PIN -> {konto: knotenname | "@builtin"} oder None."""
    return _test_env("SAGA_TEST_HORN_PIN", _chk_pin)


def limits(c, cid=None, node=None, udp=None):
    """(Video, nur Ton) Endpunkte je Anruf ueber Knoten (LIMITS): TCP 16/50, mit UDP am Knoten des Anrufs 25/50. Der Admin kann
    nur senken (calls.horn_video / calls.horn_audio). Nur in Tests: Obergrenzen aus test_limits (Testhaken)."""
    if udp is None:
        n = node or (node_by_id(c, call_node(c, cid)) if cid else None)
        udp = bool(n and n["udp"])
    w = "udp" if udp else "tcp"
    v, a = (test_limits() or {}).get(w) or LIMITS[w]
    cf = auth.settings().get("calls") or {}
    try:
        v = max(2, min(v, int(cf.get("horn_video") or v)))
        a = max(2, min(a, int(cf.get("horn_audio") or a)))
    except (TypeError, ValueError):
        pass
    return v, a


def candidates(c, call, dev, role="member", dev_class="desktop", now=None):
    """Bis zu CANDIDATES Knoten fuer dieses Geraet, je mit eigenen Medien-Token (Ton- und Bild-Leitung fuer TCP-Wege,
    dazu 'both' fuer den UDP-Weg). Laeuft der Anruf schon auf einem Knoten, kommt dieser zuerst (ohne Kaskade: nur er).
    Begleitgeraet: ohne Ton senden."""
    now = now or time.time()
    gen = leg_gen(c, call["id"], dev)
    ns = ready_nodes(c, now)
    cur = call_node_ready(c, call["id"], ns)              # Knoten im Leeren/entfernt: neuer Knoten (Umzug, P5 schaltet)
    if cur:
        ns = [n for n in ns if n["id"] == cur] if not CASCADE else sorted(ns, key=lambda n: n["id"] != cur)
    out = []
    for n in ns[:CANDIDATES]:
        udp = bool(n["udp"])
        toks = {}
        for r in ("audio", "video") + (("both",) if udp else ()):
            pub = [x for x in PUB[r] if not (role == "companion" and x == "a")]
            toks[r] = token(n, call["id"], dev, r, udp, dev_class, pub, now=now, gen=gen)
        # tcp (2.5, einport/Pruefer-Fund 5a): False = der Knoten bietet kein rohes ICE-TCP (TLS-Durchreiche) - Geraete gehen
        # gleich auf TURN-TLS statt bis zu 4 s auf ICE-TCP zu warten; aeltere Geraete ignorieren das Feld (der Knoten lehnt
        # ein Bein "tcp" dann sofort ab, sie fallen ohne Wartezeit auf TLS zurueck)
        # tls/ws (2.5 A3, Vertrag S5): Tunnel-Betrieb (eingebauter Knoten hinter einem TLS-beendenden Proxy) ohne TCP/TLS,
        # mit ws; sonst ws zusaetzlich als letzter Weg. Aeltere Apps ignorieren beide Felder.
        out.append({"node": n["name"], "url": n["url"], "udp": udp, "tcp": ice_tcp(n), "tls": tls_ok(n), "ws": ws_ok(n),
                    "frames": frames_ok(n), "here": n["id"] == cur, "load": round(util(n), 3),
                    "peer": peer_ref(call["id"], n["id"], dev, gen), "gen": gen, "tokens": toks, "exp": int(now) + TOKEN_TTL})
    return out


def ice_tcp(n):
    """Knoten bietet rohes ICE-TCP (hello ice_tcp; aeltere Knoten ohne das Feld: ja)."""
    v = (_LIVE.get(n["id"]) or {}).get("ice_tcp")
    return True if v is None else bool(v)


def tunnel_mode(n):
    """2.5 A3: eingebauter Knoten im Tunnel-Betrieb (hinter einem TLS-beendenden Reverse Proxy, ohne eigenen Namen und
    ohne Zertifikat): Geraete erreichen ihn nur unter der Saga-Adresse - Medien ueber den Tunnel /api/sfu/ws bzw. UDP."""
    return bool(n.get("builtin")) and bool((_LIVE.get(n["id"]) or {}).get("tunnel"))


def tls_ok(n):
    """Knoten bietet TURN-TLS (alle ausser im Tunnel-Betrieb)."""
    return not tunnel_mode(n)


def ws_ok(n):
    """Knoten bietet den Medien-Tunnel /api/sfu/ws (hello ws; aeltere Knoten: nein)."""
    return bool((_LIVE.get(n["id"]) or {}).get("ws"))


def frames_ok(n):
    """Knoten bietet den Rahmen-Weg der Browser (saga-frames.1, hello frames; aeltere Knoten: nein)."""
    return bool((_LIVE.get(n["id"]) or {}).get("frames"))


PATHS = ("udp", "tcp", "turn", "ws", "frames")   # Beine je Weg in der Lastmeldung (ws = A3-Tunnel, frames = B2)


def path_report(n):
    """Beine je Weg des Knotens (Lastmeldung load.paths) oder None (aelterer Knoten)."""
    p = (_LIVE.get(n["id"]) or {}).get("paths")
    return dict(p) if isinstance(p, dict) else None


def _clean_tunnels(d):
    """Zaehler des Medien-Tunnels aus der Lastmeldung (gjallarhorn tunnel.go tunnelStats) - nur Zahlen."""
    keys = ("open", "total", "auth_fail", "limited", "no_upgrade", "last_open", "last_no_upgrade", "win_kib", "rtt_ms",
            "rtt_max_ms", "blocked_ms", "frames", "frames_total")
    return {k: _num(d.get(k), 0, 2 ** 53) for k in keys}


def tunnel_report(n):
    """Zaehler des Medien-Tunnels (Admin -> Anrufe) oder None (aelterer Knoten / keine Lastmeldung)."""
    t = (_LIVE.get(n["id"]) or {}).get("tunnels")
    return dict(t) if isinstance(t, dict) else None


def node_named(c, name):
    r = c.execute(f"SELECT {N_COLS} FROM horn_node WHERE name=? AND removed IS NULL", (name,)).fetchone()
    return _nrow(r)


def set_leg_node(c, cid, dev, node_id):
    """Endpunkt kommt auf einen Knoten. 2.6 (Bugs-DB 2447): ist es das erste Bein des Anrufs auf diesem eigenen Knoten
    (Start, Umzug, Kaskade/Ueberlauf), oeffnet Saga dort den Raum mit max_peers = Grenze des Anrufs (room_max) - vorher
    nur am Startknoten; ein Folgeknoten legte den Raum beim ersten Bein selbst mit seinem Standard (50) an. Knoten ab 2.6
    uebernehmen max_peers auch fuer einen schon offenen Raum (Bein schneller als die Nachricht)."""
    fix_limit(c, cid, dev, node_id)
    first = bool(node_id) and not str(node_id).startswith("f:") and not c.execute(
        "SELECT 1 FROM chat_call_leg WHERE call_id=? AND node=? AND state='active' LIMIT 1", (cid, node_id)).fetchone()
    c.execute("UPDATE chat_call_leg SET node=? WHERE call_id=? AND device=? AND state='active'", (node_id, cid, dev))
    if first:
        room_open(c, cid, node_id, room_max(c, cid))


def call_max(c, cid):
    """Grenze eines Anrufs ueber Knoten (wie calls.climit fuer topo 'horn'): festgehaltene chat_call.lim (der Admin kann
    senken), sonst nach dem Weg des Knotens des Anrufs. None ohne Anruf."""
    r = c.execute("SELECT lim, media FROM chat_call WHERE id=?", (cid,)).fetchone()
    if not r:
        return None
    if r[0]:
        return held_limit(r[0], r[1])
    v, a = limits(c, cid)
    return v if r[1] == "video" else a


def room_max(c, cid):
    """2.6 (Bugs-DB 2455): max_peers fuer den Raum eines Anrufs an einem eigenen Knoten. Grundsatz: die Grenze des Anrufs
    (call_max). Laeuft gerade eine Uebernahme ("Hierher uebernehmen", Rolle handover, das ersetzte Geraet ist noch im
    Anruf) und ist der Anruf dadurch ueber der Grenze, einen Platz mehr - das alte Geraet bleibt am Knoten, bis das neue
    steht (calls.join_local L4/E6: das ersetzte Geraet zaehlt nicht mit), sonst bekam das neue dort ErrFull. Mehr als einen
    Platz braucht es nie: Saga laesst hoechstens Grenze + 1 Endpunkte zu (Beitritt: andere + 1 <= Grenze, Uebernahme:
    andere <= Grenze), die sichtbare Grenze bleibt dieselbe; ohne Uebernahme gilt am Knoten wieder genau die Grenze.
    Fuehrt calls.emit_roster bei jeder Aenderung der Teilnehmerliste nach (sync_rooms). None ohne Anruf."""
    lim = call_max(c, cid)
    if not lim:
        return lim
    n = c.execute("SELECT COUNT(*) FROM chat_call_leg WHERE call_id=? AND state='active'", (cid,)).fetchone()[0]
    if n <= lim:
        return lim
    ho = c.execute("SELECT 1 FROM chat_call_leg h WHERE h.call_id=? AND h.state='active' AND h.role='handover' AND EXISTS "
                   "(SELECT 1 FROM chat_call_leg o WHERE o.call_id=h.call_id AND o.device=h.replaces AND o.state='active') LIMIT 1",
                   (cid,)).fetchone()
    return lim + 1 if ho else lim


def sync_rooms(c, cid):
    """2.6 (Bugs-DB 2455): max_peers (room_max) an alle eigenen Knoten mit Endpunkten des Anrufs - nach jeder Aenderung
    der Teilnehmerliste (Uebernahme beginnt: Grenze + 1, das alte Geraet geht bzw. die Uebernahme endet: wieder die
    Grenze). "open" ist am Knoten idempotent und setzt die Grenze auch fuer einen offenen Raum (ab 2.6); laufende Geraete
    bleiben, die Grenze gilt fuer neue. Nur der fuehrende Server (lead NULL) - Kopien foederierter Anrufe kennen die
    festgehaltene Grenze nicht und bleiben wie bisher beim Standard des Knotens."""
    if not c.execute("SELECT 1 FROM chat_call WHERE id=? AND lead IS NULL", (cid,)).fetchone():
        return
    mp = room_max(c, cid)
    if not mp:
        return
    ids = [r[0] for r in c.execute("SELECT DISTINCT node FROM chat_call_leg WHERE call_id=? AND state='active' AND node IS NOT NULL "
                                   "AND node NOT LIKE 'f:%'", (cid,)).fetchall()]
    for nid in ids:
        room_open(c, cid, nid, mp)


def fix_limit(c, cid, dev, node_id):
    """2.6 (2263-4, Migration 40): Grenze eines Anrufs ueber Knoten beim Start festhalten - wenn das erste Geraet auf einen
    eigenen Knoten kommt (noch kein Endpunkt des Anrufs hatte einen Knoten), nach dessen Weg (limits: TCP bzw. UDP, Admin
    gesenkt). Danach aendern Umzug und Kaskade sie nicht mehr. Anrufe, die schon vorher auf Knoten liefen (von vor
    Migration 40), bleiben ohne lim (bisheriges Verhalten). Nur der fuehrende Server (lead NULL)."""
    if not node_id or str(node_id).startswith("f:"):
        return
    r = c.execute("SELECT media FROM chat_call k WHERE id=? AND topo='horn' AND lead IS NULL AND lim IS NULL AND NOT EXISTS "
                  "(SELECT 1 FROM chat_call_leg l WHERE l.call_id=k.id AND l.node IS NOT NULL AND l.device<>?)", (cid, dev)).fetchone()
    if not r:
        return
    n = node_by_id(c, node_id)
    if not n:
        return
    v, a = limits(c, node=n)
    c.execute("UPDATE chat_call SET lim=? WHERE id=? AND lim IS NULL", (v if r[0] == "video" else a, cid))


def held_limit(lim, media):
    """Festgehaltene Grenze (chat_call.lim) - der Admin kann sie weiter senken (calls.horn_video / calls.horn_audio)."""
    lim = int(lim)
    try:
        top = int((auth.settings().get("calls") or {}).get("horn_video" if media == "video" else "horn_audio") or lim)
    except (TypeError, ValueError):
        top = lim
    return max(2, min(lim, top))


def leg_node(c, cid, dev):
    r = c.execute("SELECT node FROM chat_call_leg WHERE call_id=? AND device=?", (cid, dev)).fetchone()
    return r[0] if r else None


# --- Befehle an Knoten (nach dem Commit) ----------------------------------------------------------------------------
def _later(c, fn):
    after = getattr(c, "after_commit", None)
    after(fn) if after is not None else fn()


def send(node_id, msg):
    """Nachricht an einen verbundenen Knoten (aus jedem Thread). Ohne Verbindung in diesem Prozess: verworfen - der
    Knoten raeumt leere Raeume selbst ab und gleicht beim Verbinden ab (welcome.rooms)."""
    k = _CONNS.get(node_id)
    if k is None:
        return False
    try:
        k.loop.call_soon_threadsafe(k.q.put_nowait, msg)
    except RuntimeError:
        return False
    return True


PROBE_S = 2.0                           # Horn-Fix: so lange auf pong warten
PROBE_LOAD_S = 12                       # ... und die letzte Lastmeldung (alle 5 s) darf hoechstens so alt sein


def probe(node_ids, timeout=PROBE_S):
    """Horn-Fix: eigene Probe der Knoten ueber den Steuerkanal (aus einem Thread, blockiert bis timeout). -> (gesund,
    unbekannt): gesund = Steuerverbindung in diesem Prozess, Lastmeldung juenger als PROBE_LOAD_S und pong auf ein
    frisches ping; unbekannt = keine Steuerverbindung in diesem Prozess (anderer Prozess bzw. Knoten ohne Steuerkanal) -
    darueber weiss der Server nichts Sicheres. Alles andere gilt als ausgefallen."""
    now = time.time()
    sent, unknown, healthy = {}, set(), set()
    for nid in set(node_ids):
        if nid not in _CONNS:
            unknown.add(nid)
            continue
        if now - ((_LIVE.get(nid) or {}).get("at") or 0) > PROBE_LOAD_S:
            continue                                   # keine frische Lastmeldung: ausgefallen (kein ping noetig)
        if send(nid, {"t": "ping"}):
            sent[nid] = now
    end = now + timeout
    while sent and time.time() < end:
        for nid in list(sent):
            if ((_LIVE.get(nid) or {}).get("pong") or 0) >= sent[nid]:
                healthy.add(nid)
                sent.pop(nid)
        if sent:
            time.sleep(0.05)
    return healthy, unknown


def room_open(c, cid, node_id, max_peers=None):
    _later(c, lambda: send(node_id, {"t": "open", "call_ref": call_ref(cid, node_id), **({"max_peers": max_peers} if max_peers else {})}))


def room_close(c, cid):
    """Anruf vorbei: Raum auf allen Knoten des Anrufs schliessen."""
    ids = [r[0] for r in c.execute("SELECT DISTINCT node FROM chat_call_leg WHERE call_id=? AND node IS NOT NULL AND node NOT LIKE 'f:%'",
                                   (cid,)).fetchall()]
    for nid in ids:
        _later(c, lambda nid=nid: send(nid, {"t": "close", "call_ref": call_ref(cid, nid)}))
    if HOOKS.get("ended"):
        _later(c, lambda: HOOKS["ended"](cid))


def kick(c, cid, dev, node_id, gen=0):
    """Endpunkt hat den Anruf verlassen bzw. wurde entfernt: Beine am Knoten sofort beenden (keine neuen mit alten Token).
    gen: Generation des verlassenen Beins - die Sperre am Knoten trifft nur diese Kennung (L1)."""
    if node_id and not node_id.startswith("f:"):
        _later(c, lambda: send(node_id, {"t": "kick", "call_ref": call_ref(cid, node_id), "peer_ref": peer_ref(cid, node_id, dev, gen)}))


def _active_rooms(node_id):
    with _db() as c:
        rows = c.execute("SELECT DISTINCT l.call_id FROM chat_call_leg l JOIN chat_call k ON k.id=l.call_id WHERE l.node=? "
                         "AND l.state='active' AND k.state<>'ended'", (node_id,)).fetchall()
    return [call_ref(r[0], node_id) for r in rows]


def _room_limits(node_id):
    """2.6 (Bugs-DB 2455): "open" mit max_peers (room_max) fuer jeden laufenden Anruf mit Endpunkten an diesem Knoten -
    nach dem (Neu-)Verbinden: ein neu gestarteter Knoten legte die Raeume sonst beim ersten Bein mit seinem Standard (50)
    wieder an. Wie sync_rooms nur Anrufe, die dieser Server fuehrt."""
    with _db() as c:
        rows = c.execute("SELECT DISTINCT l.call_id FROM chat_call_leg l JOIN chat_call k ON k.id=l.call_id WHERE l.node=? "
                         "AND l.state='active' AND k.state<>'ended' AND k.topo='horn' AND k.lead IS NULL", (node_id,)).fetchall()
        out = []
        for (cid,) in rows:
            mp = room_max(c, cid)
            if mp:
                out.append({"t": "open", "call_ref": call_ref(cid, node_id), "max_peers": mp})
    return out


# --- Steuerkanal horn-ctl/1 -----------------------------------------------------------------------------------------
class _Conn:
    def __init__(self, ws, node_id):
        self.ws, self.node_id = ws, node_id
        self.loop = asyncio.get_running_loop()
        self.q = asyncio.Queue(maxsize=10000)
        self.n = 0
        self.builtin, self.name, self.close_code, self.gen = True, "", 0, None
        self.welcomed = False                          # Bugs-DB 2254: erst nach _welcome (Wege in _LIVE gesetzt) bereit


def _origin():
    u = urlparse(BASE_URL)
    return f"{u.scheme}://{u.netloc}"


def _verify_hello(h, nonce):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        pub = base64.b64decode(h.get("pub") or "", validate=True)
        sig = base64.b64decode(h.get("sig") or "", validate=True)
        Ed25519PublicKey.from_public_bytes(pub).verify(sig, (PROTO + " hello\n" + nonce).encode())
    except (ValueError, InvalidSignature):
        return False
    return len(pub) == 32


def _ip(v, fam):
    import ipaddress
    try:
        a = ipaddress.ip_address(str(v or "").strip())
    except ValueError:
        return ""
    return str(a) if a.version == fam and not (a.is_multicast or a.is_unspecified) else ""


_ORIGIN = re.compile(r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*"
                     r"|\[[0-9a-f:.]{2,45}\])(?::([0-9]{1,5}))?", re.I | re.A)


def https_origin(u):
    """u, wenn es genau ein Ursprung https://host[:port] ist (Hostzeichen, IPv6 in Klammern), sonst None: keine Wildcards,
    kein Leer-/Steuerzeichen, kein Pfad, keine Anfrage, keine Zugangsdaten. Landet in der CSP (connect-src) und in Kopfzeilen."""
    if not isinstance(u, str) or len(u) > 300:
        return None
    m = _ORIGIN.fullmatch(u)
    if not m or (m.group(1) and not 0 < int(m.group(1)) < 65536):
        return None
    return u


# Ergebnis des UDP-Selbsttests im hello (gjallarhorn server.go udpSelfTest): ok, aus (HORN_UDP=0 bzw. kein UDP-Socket),
# fehlt (keine Antwort auf das STUN-Binding an die oeffentliche Adresse), unbekannt (Test laeuft noch)
UDP_CHECKS = ("ok", "aus", "fehlt", "unbekannt")


def udp_port(n):
    """UDP-Port, den der Knoten als Kandidat anbietet: der lokale UDP-Port (pion, ohne Port-Umschreibung). Eingebauter
    Knoten: HORN_UDP_LISTEN bzw. HORN_PORT (Standard 8443) - NICHT der Port der TLS-Durchreiche am Reverse Proxy; bei
    Docker muss deshalb derselbe Port auf dem Host freigegeben sein (8443:8443/udp). Gekoppelte Knoten: ihr Port (443)."""
    if not n.get("builtin"):
        return int(n.get("port") or 443)
    if einport():                                      # 2.5: UDP auf dem Port des TLS-Eingangs (443), HORN_LISTEN gilt dort nicht
        v = os.environ.get("HORN_UDP_LISTEN", "").rsplit(":", 1)[-1]
        return int(v) if v.isdigit() and 0 < int(v) < 65536 else einport_port()
    for k in ("HORN_UDP_LISTEN", "HORN_LISTEN"):
        v = os.environ.get(k, "").rsplit(":", 1)[-1]
        if v.isdigit() and 0 < int(v) < 65536:
            return int(v)
    v = os.environ.get("HORN_PORT", "")
    return int(v) if v.isdigit() and 0 < int(v) < 65536 else 8443


def _clean_hello(h):
    name = str(h.get("name") or "").strip().lower()[:253]
    url = str(h.get("url") or "").strip().rstrip("/")[:300]
    if not name or not https_origin(url):
        return None
    cert = h.get("cert") if isinstance(h.get("cert"), dict) else {}
    upd = h.get("upd") if isinstance(h.get("upd"), dict) else {}
    uc = str(h.get("udp_check") or "")
    return {"name": name, "url": url, "pub": str(h.get("pub")), "udp": bool(h.get("udp")), "version": str(h.get("version") or "")[:40],
            "ice_tcp": h.get("ice_tcp") is not False, "einport": h.get("einport") is True,
            "ws": h.get("ws") is True, "tunnel": h.get("tunnel") is True, "frames": h.get("frames") is True,
            "udp_check": uc if uc in UDP_CHECKS else "",
            "max_legs": int(h.get("max_legs") or 0) if str(h.get("max_legs") or "0").isdigit() else 0,
            "cores": min(4096, int(h.get("cores") or 0)) if str(h.get("cores") or "0").isdigit() else 0,
            "v4": _ip(h.get("v4"), 4), "v6": _ip(h.get("v6"), 6), "cert": _clean_cert(cert), "upd": _clean_upd(upd)}


def _clean_cert(d):
    st = str(d.get("state") or "")[:16]
    out = {"mode": str(d.get("mode") or "")[:16], "state": st}
    try:
        if d.get("not_after"):
            out["not_after"] = int(d["not_after"])
    except (TypeError, ValueError):
        pass
    if d.get("err"):
        out["err"] = clean_detail(d["err"])        # 2.5: ohne Pfade/Kennungen (Admin-Bereich, /api/calls/state)
    return out


def _clean_upd(d):
    out = {"state": str(d.get("state") or "")[:16], "want": str(d.get("want") or "")[:40], "have": str(d.get("have") or "")[:40]}
    if str(d.get("code") or "") in ("nokey", "nowatch", "sig", "download", "wait24"):
        out["code"] = d["code"]
    if d.get("err"):
        out["err"] = str(d["err"])[:300]
    return out


def register_builtin(h, now=None):
    """Eingebauten Knoten eintragen bzw. aktualisieren (genau einer; Name und Schluessel duerfen sich aendern)."""
    now = now or time.time()
    with _db() as c, c:
        r = c.execute("SELECT id FROM horn_node WHERE builtin=1 AND removed IS NULL").fetchone()
        clash = c.execute("SELECT id FROM horn_node WHERE name=? AND builtin=0 AND removed IS NULL", (h["name"],)).fetchone()
        if clash:
            return None
        if r:
            nid = r[0]
            c.execute("UPDATE horn_node SET name=?, pub=?, url=?, udp=?, version=?, state='ok', seen=?, cert=CAST(? AS JSONB) WHERE id=?",
                      (h["name"], h["pub"], h["url"], h["udp"], h["version"], now, json.dumps(h["cert"]), nid))
        else:
            nid = secrets.token_hex(8)
            c.execute("DELETE FROM horn_node WHERE name=? AND removed IS NOT NULL", (h["name"],))
            c.execute("INSERT INTO horn_node (id, name, pub, builtin, url, udp, version, state, created, seen, cert) "
                      "VALUES (?,?,?,1,?,?,?,'ok',?,?,CAST(? AS JSONB))",
                      (nid, h["name"], h["pub"], h["url"], h["udp"], h["version"], now, now, json.dumps(h["cert"])))
    print(f"horn: eingebauter Knoten {h['name']} verbunden ({h['url']}, UDP {'ja' if h['udp'] else 'nein'})", flush=True)
    return nid


def register_paired(h, now=None):
    """Gekoppelten Knoten am Schluessel erkennen -> (node_id, None) oder (None, Schliesscode). Gesperrt: 4410."""
    now = now or time.time()
    with _db() as c, c:
        if c.execute("SELECT 1 FROM horn_ban WHERE pub=?", (h["pub"],)).fetchone():
            return None, 4410
        r = c.execute("SELECT id, name, v4, v6 FROM horn_node WHERE pub=? AND builtin=0 AND removed IS NULL", (h["pub"],)).fetchone()
        if not r:
            return None, 4401
        if r[1] != h["name"]:
            return None, 4409
        c.execute("UPDATE horn_node SET url=?, udp=?, version=?, state='ok', seen=?, cert=CAST(? AS JSONB), upd=CAST(? AS JSONB) "
                  "WHERE id=?", (h["url"], h["udp"], h["version"], now, json.dumps(h["cert"]), json.dumps(h["upd"]), r[0]))
    if (h["v4"] or h["v6"]) and (h["v4"], h["v6"]) != (r[2] or "", r[3] or "") and HOOKS.get("addr"):
        threading.Thread(target=HOOKS["addr"], args=(r[0], h["v4"], h["v6"]), daemon=True).start()
    print(f"horn: Knoten {h['name']} verbunden ({h['url']}, Version {h['version']}, UDP {'ja' if h['udp'] else 'nein'})", flush=True)
    return r[0], None


def _claim(fn, h):
    """Anmelden (register_builtin/register_paired) und bei Erfolg eine neue Generation fuer den Knoten ziehen ->
    (Ergebnis von fn, Generation oder None). Eintrag in die DB und Generation unter einer Sperre: ein Abbau (_gone) der
    alten Verbindung schreibt danach nicht mehr 'getrennt' ueber die neue (Rennen finally <-> Neuverbindung)."""
    with _GEN_LOCK:
        r = fn(h)
        nid = r[0] if isinstance(r, tuple) else r
        if nid is None:
            return r, None
        g = _GEN[nid] = _GEN.get(nid, 0) + 1
        return r, g


def _gone(nid, gen=None):
    """Knoten als getrennt eintragen - mit gen nur, wenn das noch die juengste Steuerverbindung ist (False: eine neuere
    hat sich inzwischen angemeldet, Zustand bleibt)."""
    with _GEN_LOCK:
        if gen is not None and _GEN.get(nid) != gen:
            return False
        with _db() as c, c:
            c.execute("UPDATE horn_node SET state='getrennt' WHERE id=? AND removed IS NULL AND state<>'getrennt'", (nid,))
        return True


def _day(now):
    return time.strftime("%Y-%m-%d", time.gmtime(now))


def _store_load(nid, ld, now, stats=None):
    with _db() as c, c:
        st = "ok" if ld.get("state") in (None, "ok", "voll") else str(ld.get("state"))[:16]
        if stats is not None:
            c.execute("UPDATE horn_node SET load=CAST(? AS JSONB), seen=?, state=?, stats=CAST(? AS JSONB) WHERE id=? AND removed IS NULL",
                      (json.dumps(ld), now, st, json.dumps(stats), nid))
        else:
            c.execute("UPDATE horn_node SET load=CAST(? AS JSONB), seen=?, state=? WHERE id=? AND removed IS NULL",
                      (json.dumps(ld), now, st, nid))


def _set_udp(nid, udp):
    with _db() as c, c:
        c.execute("UPDATE horn_node SET udp=? WHERE id=?", (bool(udp), nid))


def _set_json(nid, col, v):
    with _db() as c, c:
        c.execute(f"UPDATE horn_node SET {col}=CAST(? AS JSONB) WHERE id=?", (json.dumps(v), nid))


def _load_stats(nid):
    with _db() as c:
        r = c.execute("SELECT stats FROM horn_node WHERE id=?", (nid,)).fetchone()
    return (r[0] if r and isinstance(r[0], dict) else {}) or {}


def _stats_add(st, ld, n, now):
    """Auslastung je Tag zaehlen (busy = ueber PENALTY), hoechstens 8 Tage. -> st (geaendert)."""
    d = st.setdefault("d", {})
    k = _day(now)
    v = d.get(k) or [0, 0]
    v = [int(v[0]) + (1 if util(dict(n, load=ld)) >= PENALTY else 0), int(v[1]) + 1]
    d[k] = v
    for old in sorted(d)[:-8]:
        d.pop(old, None)
    return st


_LOAD_KEYS = ("cpu", "mem", "up", "down", "legs", "calls", "peers", "udp_share", "fwd_p95_us", "drops", "down_kbit", "max_legs", "state")


def solo():
    """Genau ein gekoppelter oder eingebauter Knoten bereit bzw. verbunden? (Update: auf anruffreie Zeit warten)"""
    with _db() as c:
        ns = [n for n in nodes(c) if n["id"] in _CONNS and not n.get("drain")]
    return len(ns) <= 1


def broadcast_peers():
    """Nach jeder Verbindungsaenderung: allen gekoppelten Knoten sagen, ob sie allein sind."""
    s1 = solo()
    for nid, k in list(_CONNS.items()):
        if not k.builtin:
            send(nid, {"t": "peers", "solo": s1})


def emit_move(c, node_id, why):
    """Anrufe auf diesem Knoten: allen Personen mit Endpunkt dort sagen, dass sie umziehen sollen (Leeren, Entfernen,
    Update). Die Geraete holen mit POST /api/calls/{id}/horn neue Kandidaten (Umschalten: Web-Client P5, Apps)."""
    rows = c.execute("SELECT l.call_id, k.chat_id, l.who FROM chat_call_leg l JOIN chat_call k ON k.id=l.call_id "
                     "WHERE l.node=? AND l.state='active' AND k.state<>'ended' AND l.peer_id IS NULL", (node_id,)).fetchall()
    by = {}
    for cid, chat_id, who in rows:
        by.setdefault((cid, chat_id), set()).add(who)
    name = (c.execute("SELECT name FROM horn_node WHERE id=?", (node_id,)).fetchone() or [""])[0]
    for (cid, chat_id), uids in by.items():
        bus.emit_after(c, "direct", {"uids": sorted(u for u in uids if u and not u.startswith("@")), "typ": "call.horn_move",
                                     "data": {"call_id": cid, "chat_id": chat_id, "node": name, "why": why}})
    return len(by)


def _move_later(nid, why):
    try:
        with _db() as c, c:
            n = emit_move(c, nid, why)
        if n:
            print(f"horn: Knoten {nid}: {n} Anruf(e) ziehen um ({why})", flush=True)
    except Exception as ex:  # noqa: BLE001
        print(f"horn: Umzug {nid}: {type(ex).__name__}: {ex}", flush=True)


def _acme_mode():
    try:
        from saga import cloudflare
        return "dns01" if cloudflare.configured() else "alpn"
    except Exception:  # noqa: BLE001
        return "alpn"


def _node_drain(nid):
    with _db() as c:
        r = c.execute("SELECT drain FROM horn_node WHERE id=?", (nid,)).fetchone()
    return bool(r and r[0])


async def _welcome(ws, k, nid, hh, builtin):
    """Register-Eintrag (Last, Wege) und welcome (n=0) fuer eine neue Steuerverbindung; danach Peers/Bruecken anstossen."""
    pub = await asyncio.to_thread(saga_pub)
    rooms = await asyncio.to_thread(_active_rooms, nid)
    stats = {} if builtin else await asyncio.to_thread(_load_stats, nid)
    _LIVE[nid] = {"load": {"max_legs": hh["max_legs"], "legs": 0, "state": "ok"}, "at": time.time(), "db": time.time(), "stats": stats,
                  "drain_ev": False, "udp_check": hh["udp_check"], "ice_tcp": hh["ice_tcp"],
                  "ws": hh["ws"], "tunnel": hh["tunnel"] and builtin, "frames": hh["frames"], "cores": hh["cores"]}
    k.welcomed = True                                  # Bugs-DB 2254: Wege stehen - ab jetzt bereit
    welcome = {"t": "welcome", "n": 0, "node_id": nid, "saga_pub": pub, "origin": _origin(), "rooms": rooms, "proto": PROTO}
    if HOOKS.get("origins"):                           # P10: Herkunft verbundener Server, mit denen wir teilen (CORS)
        welcome["origins"] = await asyncio.to_thread(HOOKS["origins"])
    # cert (2.5, horn-admin: auch der eingebaute): dns01 mit Cloudflare-Token in Saga, sonst alpn. Eigene Zertifikatsdateien
    # und HORN_TLS_SELF fasst der Knoten dabei nie an (gjallarhorn acmedns.go certMode).
    welcome["cert"] = await asyncio.to_thread(_acme_mode)
    if not builtin:
        drain = await asyncio.to_thread(_node_drain, nid)
        welcome.update(want=VERSION, solo=await asyncio.to_thread(solo), drain=drain)
    await ws.send_json(welcome)
    for m in await asyncio.to_thread(_room_limits, nid):   # 2.6 (Bugs-DB 2455): Grenzen der laufenden Raeume nachtragen
        k.q.put_nowait(m)                              # (der Schreiber startet nach dem welcome, Folgenummern ab 1)
    if not builtin:
        await asyncio.to_thread(broadcast_peers)
    if HOOKS.get("connected"):
        HOOKS["connected"]()                           # P9: Abgleich der Bruecken starten (saga/horn_bridge.py)


async def _writer(ws, k):
    while True:
        m = await k.q.get()
        if m is None:
            return
        k.n += 1
        m["n"] = k.n
        await ws.send_json(m)


async def _pinger(k):
    while True:
        await asyncio.sleep(20)
        k.q.put_nowait({"t": "ping"})


@router.websocket("/api/horn/ctl")
async def ctl(ws: WebSocket):
    """Steuerverbindung eines Knotens: eingebauter Knoten (X-Saga-Horn-Key von saga-media, nur mit Feature-Flag) oder
    gekoppelter Knoten (registrierter Knotenschluessel, P6)."""
    key = ws.headers.get("x-saga-horn-key", "")
    builtin = bool(key)
    # einport (2.5): der eingebaute Knoten laeuft dort immer (Zertifikat fuer den Saga-Namen per DNS-01 ueber Saga) - der
    # Steuerkanal gilt dann auch ohne calls.horn; Anrufe bekommt er nur mit Flag (ready/alive)
    if builtin and (not HORN_KEY or not hmac.compare_digest(key.encode(), HORN_KEY.encode()) or not (horn_on() or einport())):
        await ws.close(code=4403)
        return
    await ws.accept()
    nonce = _b64u(secrets.token_bytes(24))
    try:
        await ws.send_json({"t": "challenge", "nonce": nonce, "proto": PROTO})
        h = await asyncio.wait_for(ws.receive_json(), 10)
    except Exception:  # noqa: BLE001 - Verbindung weg / kein JSON
        await _close(ws, 4400)
        return
    hh = _clean_hello(h) if isinstance(h, dict) and h.get("t") == "hello" and h.get("proto") == PROTO else None
    if hh is None or not _verify_hello(h, nonce):
        await _close(ws, 4401)
        return
    if builtin:
        (nid, gen), code = await asyncio.to_thread(_claim, register_builtin, hh), 4409
    else:
        (nid, code), gen = await asyncio.to_thread(_claim, register_paired, hh)
    if nid is None:
        await _close(ws, code)
        return
    k = _Conn(ws, nid)
    k.builtin, k.name, k.gen = builtin, hh["name"], gen
    old = _CONNS.get(nid)
    _CONNS[nid] = k
    if old is not None:
        old.q.put_nowait(None)
    wt = pt = None
    last = 0
    acme_n = []
    # ab hier gehoert die Verbindung ins Register: jeder Abbruch (auch beim welcome, Knoten nach hello weg -> ClientDisconnected)
    # endet im finally unten (Abmelden, getrennt) statt in einem Traceback mit haengendem _CONNS-Eintrag
    try:
        await _welcome(ws, k, nid, hh, builtin)
        wt, pt = asyncio.create_task(_writer(ws, k)), asyncio.create_task(_pinger(k))
        while not wt.done():
            m = await asyncio.wait_for(ws.receive_json(), 60)
            if not isinstance(m, dict) or m.get("n") != last + 1:
                break                                  # Luecke oder Wiederholung: Verbindung zu (der Knoten verbindet neu)
            last = m["n"]
            t = m.get("t")
            if t == "load" and isinstance(m.get("load"), dict):
                ld = {x: m["load"].get(x) for x in _LOAD_KEYS if x in m["load"]}
                now = time.time()
                live = _LIVE.setdefault(nid, {"db": 0})
                live.update(load=ld, at=now)
                if isinstance(m["load"].get("bridges"), dict):       # P9: Stand der Bruecken (nur im Speicher)
                    live["bridges"] = {str(k)[:64]: v for k, v in list(m["load"]["bridges"].items())[:200] if isinstance(v, dict)}
                if isinstance(m["load"].get("tunnels"), dict):       # 2.5 A3: Zaehler des Medien-Tunnels (Admin)
                    live["tunnels"] = _clean_tunnels(m["load"]["tunnels"])
                if isinstance(m["load"].get("paths"), dict):         # 2.5 B2: Beine je Weg (Admin, Anteil)
                    live["paths"] = {k: _num(m["load"]["paths"].get(k), 0, 100000) for k in PATHS}
                if isinstance(m["load"].get("quotas"), dict):
                    live["quotas"] = {str(k)[:64]: v for k, v in list(m["load"]["quotas"].items())[:200] if isinstance(v, dict)}
                if ld.get("state") == "draining" and not live.get("drain_ev"):
                    live["drain_ev"] = True
                    asyncio.get_running_loop().run_in_executor(None, _move_later, nid, "update" if not builtin else "drain")
                elif ld.get("state") != "draining":
                    live["drain_ev"] = False
                if now - live.get("db", 0) >= SEEN_EVERY:
                    live["db"] = now
                    st = None
                    if not builtin:
                        st = _stats_add(live.setdefault("stats", {}), ld, {"id": nid, "link_mbit": None}, now)
                    await asyncio.to_thread(_store_load, nid, ld, now, st)
            elif t == "closed":
                pass                                   # Knoten hat einen leeren Raum selbst geschlossen
            elif t == "pong":                          # Horn-Fix: Antwort auf ping (Probe vor dem Wechsel auf direkt)
                _LIVE.setdefault(nid, {"db": 0})["pong"] = time.time()
            elif t == "bridge" and isinstance(m.get("bridge"), str):   # P9: Kaskade abgelehnt (Grund)
                live = _LIVE.setdefault(nid, {"db": 0})
                live.setdefault("bridges", {})[m["bridge"][:64]] = {"st": "err", "why": str(m.get("why") or "")[:200]}
            elif t == "udp":                           # 2.5: Ergebnis eines (wiederholten) UDP-Selbsttests
                uc = str(m.get("udp_check") or "")
                live = _LIVE.setdefault(nid, {"db": 0})
                live["udp_check"] = uc if uc in UDP_CHECKS else ""
                await asyncio.to_thread(_set_udp, nid, bool(m.get("udp")) and uc == "ok")
            elif t == "cert":                          # 2.5: auch der eingebaute (Bereitschaft haengt am Zertifikat)
                await asyncio.to_thread(_set_json, nid, "cert", _clean_cert(m))
            elif t == "acme_txt":
                now = time.time()
                acme_n[:] = [x for x in acme_n if now - x < 3600] + [now]
                rid = str(m.get("rid") or "")[:20]
                if len(acme_n) > 20 or not HOOKS.get("acme_txt"):
                    ok, err = False, "rate" if len(acme_n) > 20 else "nicht verfügbar"
                else:
                    ok, err = await asyncio.to_thread(HOOKS["acme_txt"], nid, str(m.get("op") or ""), str(m.get("name") or "")[:300],
                                                      str(m.get("value") or "")[:100])
                k.q.put_nowait({"t": "acme_txt", "rid": rid, "ok": ok, **({"err": err} if err else {})})
            elif builtin:
                continue
            elif t == "update":
                await asyncio.to_thread(_set_json, nid, "upd", _clean_upd(m))
            elif t == "addr" and HOOKS.get("addr"):
                v4, v6 = _ip(m.get("v4"), 4), _ip(m.get("v6"), 6)
                if v4 or v6:
                    asyncio.get_running_loop().run_in_executor(None, HOOKS["addr"], nid, v4, v6)
    except Exception:  # noqa: BLE001 - Verbindung weg, Zeitueberschreitung, kein JSON
        pass
    finally:
        for x in (wt, pt):
            if x is not None:
                x.cancel()
        if _CONNS.get(nid) is k:
            _CONNS.pop(nid, None)
            # _LIVE bleibt: ein kurzer Abriss der Steuerung (Neuverbindung nach 1 s) macht den Knoten nicht sofort
            # unbereit - Medien laufen ohne Steuerung weiter, Token prueft er selbst. ready() laesst READY_S Kulanz.
            # Generation: hat sich der Knoten inzwischen neu angemeldet (register in einem Thread, _CONNS noch nicht
            # umgestellt), bleibt sein Zustand 'ok' (pruef-klein-web2 Fund 1)
            if await asyncio.to_thread(_gone, nid, k.gen):
                print(f"horn: Knoten {hh['name']} getrennt", flush=True)
            if not builtin:
                await asyncio.to_thread(broadcast_peers)
        await _close(ws, k.close_code or 1000)


def close_conn(nid, code=4410, delay=0.5):
    """Steuerverbindung eines Knotens beenden (Entfernen); vorher eingereihte Nachrichten gehen noch hinaus."""
    k = _CONNS.get(nid)
    if k is None:
        return False
    k.close_code = code

    def later():
        k.q.put_nowait(None)
        asyncio.ensure_future(_close(k.ws, code))
    try:
        k.loop.call_soon_threadsafe(k.loop.call_later, delay, later)
    except RuntimeError:
        return False
    return True


def sign_remove(node_id, name):
    """Signiertes "remove" (der Knoten loescht dann seine Schluessel)."""
    return base64.b64encode(_signer().sign(f"saga-horn-remove/1\n{node_id}\n{name}".encode())).decode()


async def _close(ws, code):
    try:
        await ws.close(code=code)
    except Exception:  # noqa: BLE001 - schon zu
        pass


@router.get("/internal/horn/conf")
def internal_conf(request: Request):
    """Fuer saga-media: soll der eingebaute Knoten laufen? (Feature-Flag calls.horn und Admin-Schalter horn_builtin)"""
    if not MEDIA_KEY or not hmac.compare_digest(request.headers.get("x-saga-media-key", "").encode(), MEDIA_KEY.encode()):
        return JSONResponse({"error": "not found"}, status_code=404)
    # rev (2.5, horn-admin): aendert sich bei jedem Speichern unter Admin -> Anrufe -> saga-media startet einen wartenden
    # Knoten dann sofort (statt nach dem Backoff von bis zu 10 min)
    rev = str((auth.settings().get("calls") or {}).get("horn_rev") or 0)
    return JSONResponse({"on": horn_on() and builtin_on(), "rev": rev}, headers={"Cache-Control": "no-store"})


# --- Zustand des eingebauten Knotens (2.5, horn-admin) ----------------------------------------------------------------
# saga-media meldet per POST /internal/horn/state, ob der eingebaute Knoten laeuft bzw. warum nicht (media/horn.go):
# state run | wait | off | none, reason nocert | port | portperm | exit | start (none: disabled | nobin | portcfg),
# detail (nur bei exit: letzte Fehlerzeile ohne Pfade), fails, next, since, port, name. Nur dieser Prozess, kein Speicher.
BUILTIN_STALE = 90                      # aelter = saga-media meldet sich nicht mehr (Meldung sonst alle 30 s)
_BI = {}
_BI_STATES = ("run", "wait", "off", "none")
_BI_REASONS = ("nocert", "port", "portperm", "exit", "start", "disabled", "nobin", "portcfg", "sandbox")   # 2915: sandbox
_BI_PATH = re.compile(r"(^|[\s\"'(=\[])(?:/[^\s/:,;()'\"\[\]]+)+/?")      # Pfad am Wortanfang (URLs bleiben)
_BI_TOKEN = re.compile(r"[A-Za-z0-9+/_=-]{24,}")
_BI_NAME = re.compile(r"[A-Za-z0-9.-]{1,253}")


def clean_detail(s):
    """Fehlerzeile fuer den Admin-Bereich: ohne Pfade, lange Kennungen und Steuerzeichen, hoechstens 160 Zeichen
    (saga-media kuerzt schon genauso - hier noch einmal, die Zeile landet im HTML und in /api/calls/state)."""
    s = "".join(" " if ord(ch) < 32 or ord(ch) == 127 else ch for ch in str(s or "")[:1000])
    s = _BI_PATH.sub(lambda m: m.group(1) + "…", s)
    s = _BI_TOKEN.sub("…", s).strip()
    return s if len(s) <= 160 else s[:159] + "…"


def _num(v, lo, hi):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return 0
    return v if lo <= v <= hi else 0


@router.post("/internal/horn/state")
async def internal_state(request: Request):
    """Von saga-media: Zustand des eingebauten Knotens (nur mit dem gemeinsamen Geheimnis, sonst 404)."""
    if not MEDIA_KEY or not hmac.compare_digest(request.headers.get("x-saga-media-key", "").encode(), MEDIA_KEY.encode()):
        return JSONResponse({"error": "not found"}, status_code=404)
    raw = await request.body()
    try:
        b = json.loads(raw) if len(raw) <= 4096 else None
    except ValueError:
        b = None
    if not isinstance(b, dict) or b.get("state") not in _BI_STATES:
        return JSONResponse({"error": "bad request"}, status_code=400)
    reason = b.get("reason") if b.get("reason") in _BI_REASONS else ""
    name = str(b.get("name") or "")
    _BI.clear()
    _BI["einport"] = _clean_einport(b.get("einport"))
    _BI.update(state=b["state"], reason=reason, detail=clean_detail(b.get("detail")) if reason == "exit" else "",
               fails=_num(b.get("fails"), 0, 10 ** 6), next=_num(b.get("next"), 0, 2 ** 40) or None,
               since=_num(b.get("since"), 0, 2 ** 40) or None, port=_num(b.get("port"), 1, 65535) or None,
               name=name if _BI_NAME.fullmatch(name) and name.lower() != "localhost" else "", at=time.time())
    return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})


_EP_CERT = ("ok", "fehlt", "name", "abgelaufen", "fehler")
_EP_SRC = ("own", "dns01", "alpn", "file")


def _clean_einport(d):
    """Zustand des TLS-Eingangs von saga-media (2.5 einport) - nur bekannte Felder, keine Adressen/Pfade."""
    if not isinstance(d, dict):
        return None
    name = str(d.get("name") or "")
    return {"name": name if _BI_NAME.fullmatch(name) and name.lower() != "localhost" else "",
            "port": _num(d.get("port"), 1, 65535) or 443, "proxy": d.get("proxy") is True, "node": d.get("node") is True,
            "proxy_seen": _num(d.get("proxy_seen"), 0, 2 ** 40) or None, "proxy_bad": _num(d.get("proxy_bad"), 0, 2 ** 40) or None,
            "proxy_miss": d.get("proxy_miss") is True,
            "cert": d.get("cert") if d.get("cert") in _EP_CERT else "fehlt", "cert_src": d.get("cert_src") if d.get("cert_src") in _EP_SRC else "",
            "not_after": _num(d.get("not_after"), 0, 2 ** 40) or None, "h2": d.get("h2") is True}


def builtin_report(now=None):
    """Letzte frische Meldung von saga-media (dict) oder None (keine/zu alt)."""
    now = now or time.time()
    return dict(_BI) if _BI and now - _BI.get("at", 0) <= BUILTIN_STALE else None


def horn_port():
    """HORN_PORT des eingebauten Knotens (Standard 8443) - TCP; UDP siehe udp_port. einport: Port des TLS-Eingangs."""
    if einport():
        return einport_port()
    v = os.environ.get("HORN_PORT", "")
    return int(v) if v.isdigit() and 0 < int(v) < 65536 else 8443


def tunnel_possible():
    """2.5 A3: saga-media gibt dem eingebauten Knoten die Saga-Adresse fuer den Tunnel-Betrieb (BASE_URL https mit
    DNS-Namen, media/config.go httpsOrigin) - ohne eigenen Namen/Zertifikat startet er dann trotzdem."""
    from urllib.parse import urlsplit
    try:
        u = urlsplit((os.environ.get("BASE_URL") or "").strip())
        host = (u.hostname or "").lower()
    except ValueError:
        return False
    if u.scheme != "https" or not host or host == "localhost" or "." not in host or u.username:
        return False
    return not _IPLIKE.fullmatch(host) and ":" not in host


_IPLIKE = re.compile(r"[0-9.]+")


def builtin_precheck():
    """"nocert", wenn der eingebaute Knoten mit dieser Umgebung sicher nicht startet - dieselbe Reihenfolge wie
    gjallarhorn (internal/netx/certs.go NewCerts): Zertifikatsdateien (HORN_TLS_CERT/HORN_TLS_KEY, sonst
    HORN_DATA/tls/fullchain.pem + privkey.pem; HORN_DATA = STATE_DIR/horn) > HORN_TLS_SELF=1 > HORN_NAME (nicht localhost,
    ACME TLS-ALPN-01). Sonst ""."""
    from saga.core import STATE_DIR
    if einport():                                      # Name aus BASE_URL, Zertifikat per DNS-01/TLS-ALPN-01 bzw. eigene Dateien
        return ""
    if tunnel_possible():                              # 2.5 A3: startet ohne Zertifikat im Tunnel-Betrieb
        return ""
    e = os.environ
    data = (e.get("HORN_DATA") or "").strip() or os.path.join(STATE_DIR, "horn")
    cert = (e.get("HORN_TLS_CERT") or "").strip() or os.path.join(data, "tls", "fullchain.pem")
    key = (e.get("HORN_TLS_KEY") or "").strip() or os.path.join(data, "tls", "privkey.pem")
    if os.path.isfile(cert) and os.path.isfile(key):
        return ""
    if (e.get("HORN_TLS_SELF") or "").strip() == "1":
        return ""
    if (e.get("HORN_NAME") or "").strip().lower() not in ("", "localhost"):
        return ""
    return "nocert"


def status():
    """Diagnose (Tests, spaeter Admin-Seite P8): Knoten mit Bereitschaft und Last."""
    with _db() as c:
        return [{"id": n["id"], "name": n["name"], "builtin": n["builtin"], "url": n["url"], "udp": n["udp"], "state": n["state"],
                 "ready": ready(n), "util": round(util(n), 3), "connected": n["id"] in _CONNS, "drain": bool(n.get("drain")),
                 "version": n["version"], "cert": n["cert"], "upd": n["upd"],
                 "load": (_LIVE.get(n["id"]) or {}).get("load") or n["load"]} for n in nodes(c)]


# --- CSP: Geraete sprechen die Knoten direkt an (Leg-Aufbau, spaeter Probe) ------------------------------------------
_CSP = {"t": 0.0, "v": ""}


def _csp_extra():
    now = time.time()
    if now - _CSP["t"] < 10:
        return _CSP["v"]
    v = ""
    try:
        if horn_on():
            with _db() as c:
                us = sorted({n["url"] for n in nodes(c) if n.get("url")})
            if HOOKS.get("csp"):                        # P10: geteilte Knoten verbundener Server (Teilen an)
                us = sorted(set(us) | set(HOOKS["csp"]()))
            v = "".join(f" {u} {'wss' + u[5:]}" for u in sorted({o for o in map(https_origin, us) if o}))
    except Exception:  # noqa: BLE001 - Datenbank kurz weg: ohne Zusatz
        v = _CSP["v"]
    _CSP.update(t=now, v=v)
    return v


class NodeCsp:
    """ASGI: ergaenzt connect-src der HTML-Seiten um die Adressen der Knoten (nur mit Feature-Flag; sonst unveraendert)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path", "").startswith(("/api/", "/static/", "/fed/", "/internal/")):
            return await self.app(scope, receive, send)

        async def snd(m):
            if m["type"] == "http.response.start":
                hs = m.get("headers") or []
                for i, (k, v) in enumerate(hs):
                    if k.lower() == b"content-security-policy" and b"connect-src 'self'" in v:
                        extra = await asyncio.to_thread(_csp_extra) if time.time() - _CSP["t"] >= 10 else _CSP["v"]
                        if extra:
                            hs = list(hs)
                            hs[i] = (k, v.replace(b"connect-src 'self'", b"connect-src 'self'" + extra.encode(), 1))
                            m = dict(m, headers=hs)
                        break
            await send(m)
        return await self.app(scope, receive, snd)
