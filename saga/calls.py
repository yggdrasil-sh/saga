"""Audio-/Video-Anrufe (2.1): 1:1 aus dem Direkt-Chat, WebRTC zwischen den Geraeten - ohne zusaetzlichen Port.

Signalisierung ueber den vorhandenen Live-Kanal (SSE, saga.live, Ereignis-Art 'direct') und normale POSTs; die Medien
laufen direkt Geraet <-> Geraet (DTLS-SRTP), bei Bedarf ueber einen TURN-Server, den der Admin eintraegt (Saga selbst
oeffnet keinen Port). Der Server vermittelt nur: wer ruft wen, welches Geraet nimmt an, Klingeldauer, Ende.

Ende-zu-Ende (Format saga-call/v1, Testvektoren tests/call_vectors.json, Gegenstueck static/chat-crypto.js):
  Jede Signalisierungs-Nachricht (SDP-Angebot/-Antwort, ICE-Kandidat, Zustand) ist ein JSON-Text `body` mit "t"
  (offer | answer | ice | state | ...). Das sendende Chat-Geraet signiert
      sig = sign_detached(LP("saga-call/v1/signal", call_id, from_uid, from_device, to_uid, to_device, body), device_sign_sk)
  und versiegelt {"v":1,"body":body,"sig":B64(sig)} mit crypto_box_seal fuer den X25519-Schluessel des ZIELgeraets.
  Der Server sieht nur Kennungen und Groessen - keine SDP, keine IP-Adressen/Kandidaten, keine DTLS-Fingerabdruecke.
  Das Zielgeraet prueft Geraete-Zertifikat (Identitaetsschluessel, TOFU wie im Chat) und Signatur; da die SDP samt
  a=fingerprint signiert ist, kann der Server keinen Man-in-the-Middle einschleusen (DTLS prueft den Fingerabdruck).

Ablauf: POST /api/calls (Angebot je Geraet des Gegenuebers) -> call.ring an das Gegenueber + Push (Art "call") ->
POST /api/calls/{id}/answer (Antwort fuer das anrufende Geraet; die anderen Geraete hoeren auf zu klingeln) ->
POST /api/calls/{id}/signal (ICE, Trickle) -> POST /api/calls/{id}/end. Ohne Annahme nach ring_s Sekunden: verpasst
(Eintrag im Chat + Benachrichtigung). Waehrend des Gespraechs melden sich beide Seiten mit /alive; bleibt das aus,
endet der Anruf ("lost"). Live-Ereignisse: call.ring {call_id, chat_id, from, from_device, media, ring_s},
call.signal {call_id, seq, from_device, to_device, sealed}, call.state {call_id, state, reason, device}.

Im Chat bleibt ein Eintrag chat_msg kind='call' mit Metadaten (unverschluesselt, nur was der Server ohnehin weiss:
Art, Ergebnis, Dauer) - Apps/Clients bekommen ihn nur mit ?calls=1 (aeltere Apps sehen ihn nicht).

2.4 (Etappe E0, "saga-call v3"): Versiegelung und Signatur bleiben v1/v2; neu sind nur Felder im (fuer den Server
undurchsichtigen) Body - pc, caps, n, Neuverhandlung (offer/answer auch waehrend des Gespraechs, "Perfect Negotiation"),
ICE-Restart, state.want, bye (Vertrag: docs/APP-API.md "Anrufe: saga-call v3"). Der Server reicht dafuer beliebig viele
Signale in beide Richtungen weiter (Budget waechst mit der Gespraechsdauer, sig_budget) und merkt sich die vom Geraet
gemeldeten Faehigkeiten nur als Hinweis (caps_a/caps_b, nicht sicherheitsrelevant - massgeblich sind die signierten caps
im Body). GET /api/calls/config meldet features und limits.

2.4 (Etappe E3, "Bildschirm v2"): features enthaelt screen2 - Bildschirm als eigene Videospur ueber die Neuverhandlung;
am Server aendert sich sonst nichts (Body bleibt undurchsichtig, keine Medien durch Python).

2.4 (Etappen E4/E5, Raum-Modell, Vertrag docs/APP-API.md "Anrufe: Mehrgeraete und Gruppen"): Jeder Anruf hat Endpunkte
je Geraet (chat_call_leg: member | companion | handover). Ein 1:1-Anruf ist der Raum mit zwei Endpunkten und laeuft genau
wie bisher; dazu kommen weitere eigene Geraete (POST /join als Begleitgeraet ohne Ton oder als Uebernahme mit replaces)
und Gruppenanrufe in Gruppen-, freien und Seiten-Chats (Mesh: je Geraete-Paar eine PeerConnection, pc = sortiertes Paar,
der Hinzukommende bietet allen an - E2E wie bisher: DTLS-SRTP je Paar, Fingerabdruecke in der signierten SDP). Grenzen:
ENDPOINTS_VIDEO/ENDPOINTS_AUDIO Endpunkte (eigene Zusatzgeraete zaehlen mit, der Admin kann nur senken). Beitreten nur,
wenn ALLE Endpunkte "multi" melden (2.1/2.3 und E0-Clients bleiben 1:1). Signale gehen sternfoermig ueber den Server,
der den Anruf fuehrt (lead; 1:1: Server der anrufenden Person wie 2.3, Gruppe: Heim des Chats) - versiegelt je Zielgeraet,
der Server liest nichts. Live: call.roster {call_id, legs}, call.invite (Gruppe klingelt), call.state wie bisher.
Medienbytes laufen nie durch Python.

2.5 (Gjallarhorn P4, Vertrag docs/HORN-E2E.md): Frame-Schluessel je sendendem Geraet gehen als Body-Typen fkey/fkey-ack
im selben versiegelten Signalweg (POST /signal, lokal saga-call/v1 bzw. v2 mit Handles, ueber Servergrenzen Auftrag
signal) - der Server sieht weder Typ noch Schluessel, nur Kennungen und Groessen, und gibt sie nie an einen Knoten.
Feature-Flag calls.horn (ab 2.6 Standard an, saga/horn.py horn_on): features + "horn", GET /api/calls/config "e2e": "saga-horn/v1".

2.5 (Gjallarhorn P3, saga/horn.py): Gruppenanrufe in Chats mit mehr Mitgliedern als die Mesh-Grenze laufen ueber einen
Knoten (topo 'horn'), wenn das Flag an ist, das anrufende Geraet "horn" meldet und ein Knoten bereit ist - sonst Mesh wie
2.4. Mit "Alle Anrufe ueber Knoten" (calls.horn_all, Grundsatz Y, L1 18.11.) gilt das fuer jede Gruppe (auch 3 und 4
Mitglieder), calls.horn_from wirkt dann nicht. Beitritt ohne Mesh-Angebote; Antworten von POST /api/calls, /join und POST /api/calls/{id}/horn tragen horn.candidates
(bis 3 Knoten mit je eigenen, 60 s gueltigen Medien-Token). Grenzen nach Weg: 12 Video / 50 Ton ueber TCP, 25 / 100 mit
UDP am Knoten. Die Teilnehmerliste traegt je Endpunkt hp (Kennung des Geraets am Knoten, fuer die Zuordnung der Spuren).
Verlassen/Ende: der Knoten beendet die Beine (kick/close ueber den Steuerkanal). Foederierte Gruppen bleiben bis P10 Mesh.

2.5 ("Alle Anrufe ueber Knoten", Admin-Einstellung calls.horn_all, Grundsatz Y: Standard an, wirkt mit calls.horn; Vertrag docs/APP-API.md "1:1 ueber Knoten"): Auch
1:1-Anrufe koennen ueber einen Knoten laufen - die Geraete sehen gegenseitig keine IP-Adressen. GET /api/calls/config
meldet dann horn_dm: true. Ein Client mit "horn" + "multi" ruft im Direkt-Chat mit {via: "horn"} OHNE signals an; der
Server legt einen Raum-Anruf an (kind 'group', topo 'horn', callee = Gegenueber - daran erkennt man den 1:1-Knoten-Anruf,
_dmh) und klingelt per call.invite {dm: true} + Push "call.group" mit dm: true (1:1-Texte, Name der anrufenden Person).
Annehmen = POST /join, Ablehnen beendet den Anruf ("declined"), Besetzt/Klingeldauer/Ende/Eintrag im Chat wie 1:1
(Eintrag ohne group/n, from/to wie 1:1). Geht es nicht (Einstellung aus, kein Knoten bereit, Geraet ohne horn/multi,
Gegenueber mit einem Geraet ohne "horn" (Grundsatz Y: jedes Geraet muss es koennen) bzw. ein Geraet erreicht den
Tunnel-Knoten nicht ("reach"), anderer Server ohne horn_dm), antwortet der Server 409 {fallback: "direct", horn_block:
off|caps|node|peer|reach|none|web|fed} - es ist nichts angelegt, der Client ruft mit derselben id wie bisher direkt an. Aeltere Clients
schicken kein via und rufen weiter direkt an; ankommende Knoten-Anrufe sehen 2.4-Geraete als Gruppenanruf (Beitritt:
"braucht Saga 2.5"). Foederierte Direkt-Chats (Faehigkeit horn_dm bei beiden Servern): Auftrag dmhorn - der Server der
anrufenden Person fuehrt den Anruf, der andere legt eine Kopie an und klingelt (saga/fed_calls.py dm_horn_start,
op_dmhorn); Ablehnen dort -> end an den fuehrenden Server (dm_ended).

Uhr (2.6, Bugs-DB 2029): Zeitstempel der Anrufe (chat_call/_leg/_invite, Lebenszeichen, Klingeldauer, Aufraeumen) und die
Anruf-Weiche rechnen mit testclock.now() - derselben Uhr wie der eigene Status (user_status) und die Push-Weiche; im
Betrieb ist das time.time(). Bewusst Echtzeit bleiben: TURN-Zugangsdaten (prueft coturn), Ratenbremsen (_rate, rate_call,
_rate_db - Missbrauchsschutz, /_test/flush leert die im Speicher) und Versionszaehler (_rv, nur Reihenfolge).

2.6 (Bugs-DB 2029-2, Anruf-Weiche, Vertrag docs/APP-API.md "Eigener Status" -> "Anrufe"): ob und wie es bei der
angerufenen Person klingelt, entscheidet allein ring_gate() ueber user_status.reachability() - lokal und in fed_calls,
vor call.ring/call.invite/Push. Nicht stoeren: Anruf angelegt (chat_call.hold 'dnd'), kein Klingeln, kein Push, nur
call.quiet an die eigenen Geraete; die anrufende Seite hoert das Freizeichen bis ring_s (auch ueber Servergrenzen ohne
neues Protokoll). Im Anruf: Anklopfen (hold 'knock', call.ring/call.invite mit waiting:true, kein Push), wenn alle aktiven
Geraete "waiting1" melden, sonst besetzt wie bisher; je Anrufer ein Klopfen je Gespraech, weitere Versuche sofort besetzt
(hold 'again', again: true), Glocke ohne Push und nach dem Gespraech ein Push je Anrufer (knock_summary). Gruppen: stille
Einladung (quiet) bei Nicht stoeren. "Im Anruf" fuer Dritte: user_status.call_changed (changed()); als "im Anruf" zaehlt
dort und in reachability nur ein angenommener Anruf (_talking) - "besetzt" zaehlt wie bisher auch klingelnde (_busy_other)."""
import asyncio
import base64
import hashlib
import hmac
import json
import math
import re
import secrets
import time
from collections import namedtuple

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

import auth
from db import connect as _db
from saga import bus, chat, clientos, horn, horn_bridge, horn_web, mfa_gate, notify
from saga.core import SECRET, _bad, _body, local_ref, t
from saga import sharing, testclock, user_status
from saga.sharing import names

router = APIRouter()

MEDIA = ("audio", "video")
SEALED_MAX = 24 * 1024                 # versiegelte Signal-Nachricht (B64) - SDP mit Video ~6 KB
# 2.6 (Bugs-DB 2434): Ziele je Signal-Anfrage im Raum (Gruppe, v3, Knoten). Ein Geraet buendelt fkey/state an alle
# anderen Endpunkte in EINER Anfrage - die Grenze folgt der groessten Anruf-Obergrenze ueber Knoten (horn.LIMITS_TOP, nicht
# doppelt gepflegt), vorher chat.DEVICES_MAX (10, Geraete je Konto): ab 11 Zielen 400 fuer alles, kein Frame-Schluessel.
# Die eigentliche Grenze ist die Liste der Endpunkte (allowed), die beim Beitreten an climit haengt; Missbrauch bremsen
# der Token-Topf je Geraet (SIG_BURST ff., 2436), SEALED_MAX und REQUEST_MAX. 1:1 (Geraete einer Person) bleibt bei chat.DEVICES_MAX.
SIG_TARGETS_MAX = horn.LIMITS_TOP                # 2263 Grenzwerte: Obergrenze des Testhakens (100), nicht LIMITS (50)
SIGNALS_MAX = 600                      # Signal-Nachrichten je Anruf (Grundbudget bis zur Annahme und in der ersten Minute)
SIG_PER_MIN = 60                       # 2.4: + so viele je angefangener Gespraechsminute (Neuverhandlung, ICE-Restart, Zustand)
SIGNALS_HARD = 6000                    # 2.4: harte Obergrenze je Anruf (auch bei sehr langen Gespraechen)
FEATURES = ("reneg", "pip_hint", "screen2", "multi", "group")   # 2.4: GET /api/calls/config -> features (E0: Neuverhandlung,
#                                        PiP-Hinweis want; E3: Bildschirm als zweite Videospur; E4: weitere eigene Geraete
#                                        (join/leave, Begleitgeraet, Uebernahme); E5: Gruppenanrufe als Mesh)
ENDPOINTS_VIDEO, ENDPOINTS_AUDIO = 4, 6  # 2.4 Mesh: Endpunkte (Geraete) je Anruf mit Video / nur Ton - eigene Zusatzgeraete
#                                        zaehlen mit; der Admin kann nur senken (Einstellung calls.endpoints_video/_audio)
ROLES = ("member", "companion", "handover")
RING_SILENT = 8                        # Gruppen mit mehr Mitgliedern: kein Klingeln, nur stiller Hinweis "Anruf laeuft"
ROSTER_EVERY = 60                      # Server, der einen Gruppenanruf fuehrt: Teilnehmerliste so oft an die anderen Server
MIRROR_GAP = 150                       # Kopie eines Gruppenanrufs ohne Nachricht vom fuehrenden Server -> beendet
CAPS_MAX, _CAP = 16, re.compile(r"[a-z0-9_]{1,16}")
SIG_RETRY_MAX = 10                     # 2437: Budget-429 nennt retry_after nur, wenn die Wartezeit so kurz ist (Sekunden)
SIG_RATE = 240                         # je Geraet und Minute (1:1 ohne Raum; der Raum hat den Topf unten)
# 2436/2449 (Entscheidung 30.11.): Signal-Grenze im Raum (v3: Gruppe, Knoten, 1:1 ueber Knoten) als Token-Topf je Geraet
# statt Gesamtbudget je Anruf und Anfragen je Minute. Gezaehlt werden ZIELE, nach Groesse gewichtet: je angefangene
# SIG_TOKEN_B Zeichen (B64) ein Token je Ziel - fkey/fkey-ack/state = 1, SDP mit Video ~2, SEALED_MAX = 6. Damit ist der Topf
# zugleich die Byte-Grenze. Fassung und Nachwachsen haengen an der Zahl der anderen aktiven Endpunkte (o):
#   Fassung = SIG_BURST + SIG_BURST_PEER * o,  Nachwachsen je Minute = SIG_FILL + SIG_FILL_PEER * o (gleichmaessig).
# Abgaenge sind gratis: jeder Abgang schreibt allen verbliebenen Endpunkten fuer SIG_LEAVE_S ein Guthaben von einem
# Schluesselwechsel gut (fkey an alle + fkey-ack an alle = 2 * o, dazu SIG_LEAVE_PAD), das zuerst verbraucht wird. Guthaben
# stapelt sich nicht (hoechstens ein Wechsel je Geraet), und hoechstens SIG_LEAVE_FREE Abgaenge je Anruf und Minute sind
# gratis - darueber kosten Wechsel normal aus dem Topf (staendiges Kommen/Gehen bleibt so begrenzt).
SIG_TOKEN_B = 4096
SIG_BURST, SIG_BURST_PEER = 240, 8
SIG_FILL, SIG_FILL_PEER = 240, 6
SIG_LEAVE_S, SIG_LEAVE_PAD, SIG_LEAVE_FREE = 30, 4, 12
# 2783: gratis ist nur ein Abgang, dem kein Beitritt desselben Geraets in diesem Anruf in den letzten SIG_LEAVE_JOIN_S s
# vorausging (Gehen-und-Kommen-Schleife erschleicht sich sonst das Guthaben); die Beitrittsrate selbst (je Geraet JOIN_RATE_DEV, je Konto JOIN_RATE,
# Uebernahmen HO_RATE) gibt es schon. Signale im laufenden Anruf werden nach SIG_KEEP_S weggeraeumt (Abholung nach `after`
# und Live-Ereignis liegen weit darunter; ein Geraet ohne Lebenszeichen verlaesst den Anruf nach ALIVE_GAP), alle SIG_CLEAN_S s.
SIG_LEAVE_JOIN_S = 60
SIG_KEEP_S, SIG_CLEAN_S, SIG_CLEAN_BATCH = 600, 30, 20000
SIG_WAIT_MAX = 60                      # retry_after im Raum hoechstens so viele Sekunden
SIG_REQ_RATE = 600                     # Sicherheitsnetz im Raum: Anfragen je Geraet und Minute (Beitrittssturm Ton 100 ~300)
CALL_RATE, CALL_RATE_H = 6, 40         # neue Anrufe je Konto: je Minute / je Stunde
# 3628: Beitritte (join, nicht Uebernahme) zaehlen je Geraet (6 je Minute: eine Gehen-und-Kommen-Schleife eines Geraets bleibt
# gebremst) und zusaetzlich je Konto (30 je Minute, Schutz gegen Missbrauch: 5 Geraete duerfen gleichzeitig voll wiederholen).
# Beides getrennt von den neuen Anrufen (CALL_RATE). Das Geraet ist das vom Server geprueft zum Konto gehoerende (_my_device),
# nie eine frei erfundene Kennung; ohne Geraet zaehlt der Beitritt wie frueher je Konto mit JOIN_RATE_DEV.
JOIN_RATE_DEV, JOIN_RATE = 6, 30
HANDOVER_S = 15                        # Uebernahme darf so lange dauern (config limits.handover_s)
HORN_RATE = 30                         # 2.5: Kandidaten-Abrufe (/horn) je Geraet und Minute (Datenbank) - Wiederaufbau mit Backoff
                                       # (1/2/4/8/15 s, je Versuch <= 2 Abrufe) und Erneuern (alle ~45 s) bleiben weit darunter
DIRECT_CONFIRM_S = 30                  # Horn-Fix: Zweitmeldung eines anderen Kontos fuer Knoten ohne eigene Probe
DIRECT_PROOF = 3                       # Horn-Fix: so viele /horn-Abrufe in der Minute, bevor direkt trotz bereiter Knoten geht
HO_RATE = 20                           # 2.5: Uebernahmen (join role handover, promote) je Konto und Minute - eigener Topf
PAIR_RATE = 3                          # an dieselbe Person je Minute
ALIVE_GAP = 45                         # so lange ohne /alive -> Verbindung gilt als verloren
MAX_S = 12 * 3600                      # laengster Anruf
KEEP_S = 600                           # beendete Anrufe (Zustand + Signale) so lange aufheben, dann weg
TICK = 2.0
_HEX32 = re.compile(r"[0-9a-f]{32}")
_URL = re.compile(r"(stuns?|turns?):[A-Za-z0-9.\-\[\]:]{1,253}(\?transport=(udp|tcp))?")
_hits = {}
_S = {"task": None}
_OWN = set()                           # Anrufe, die DIESER Prozess vermittelt (Live-Ereignisse gehen an seine Verbindungen)
ORPHAN = 30                            # fremde/verwaiste Anrufe erst so viel spaeter beenden (Neustart, zweiter Prozess)
FED = None                             # 2.3: saga.fed_calls (Anrufe ueber Servergrenzen) setzt sich hier ein
MOVE = None                            # 2.5 (L9): saga.call_move (1:1 -> Konferenz) setzt sich hier ein (Anruf-Objekt can_move)
KASKADE = horn_bridge                  # 2.5 P9: Bruecken zwischen Knoten (Abgleich startet mit dem ersten verbundenen Knoten)


# --- Einstellungen --------------------------------------------------------------------------------------------------
def cfg():
    return dict(auth.settings().get("calls") or {})


def enabled():
    return bool(cfg().get("enabled", True)) and chat.enabled()


def horn_on():
    """2.5 Gjallarhorn (Feature-Flag calls.horn, saga/horn.py horn_on mit Merker horn_on_y): Gruppenanrufe ueber Knoten
    mit Frame-E2E saga-horn/v1. Solange aus, meldet der Server die Faehigkeit nicht (features, Foederation CAPS2) und
    alles bleibt Mesh wie 2.4. Nie roh calls.horn lesen, immer hierueber."""
    return horn.horn_on(cfg())


def horn_all_on():
    """2.5 Grundsatz Y: Admin-Einstellung "Alle Anrufe ueber Knoten (auch 1:1)" (calls.horn_all), ab Werk an - ein Altwert
    von vor Y ohne Merker gilt als an (saga/horn.py horn_all_on). Nie roh calls.horn_all lesen, immer hierueber."""
    return horn.horn_all_on(cfg())


def horn_dm_on():
    """2.5: "Alle Anrufe ueber Knoten (auch 1:1)" (horn_all_on) bei eingeschaltetem Gjallarhorn."""
    return horn_on() and horn_all_on()


def _dmh(call):
    """2.5: 1:1-Anruf ueber einen Knoten (Raum-Anruf im Direkt-Chat, callee gesetzt; normale Gruppenanrufe haben callee '')."""
    return bool(call) and call.get("kind") == "group" and bool(call.get("callee"))


def _dmf(call):
    return {"dm": True} if _dmh(call) else {}


FEATURE_HO = "handover2"                # 2.5 Anruf-Uebergabe: gen, /leave by/gen (stale), handover_busy, promote, Wiedereintritt
FEATURE_ADD = "call_add"                # 2.5 (L8): POST /api/calls/{id}/add, Anruf-Objekt can_add/add_page (saga/call_add.py)
FEATURE_MOVE = "call_move"              # 2.5 (L9): /add im 1:1 -> neuer freier Gruppen-Chat, Anruf zieht um (saga/call_move.py)
FEATURE_WAIT = "waiting1"               # 2.6 (Bugs-DB 2029-2): Anklopfen (ring_gate) - Server und Geraete (caps) gleich benannt


def features():
    # horn_direct1 (Horn-Fix): 429 mit Retry-After auf /horn, POST /direct (Rueckfall auf direkt), call.topo
    # frames (2.5 B2, Vertrag S12): Browser duerfen den Rahmen-Weg ueber die Saga-Adresse nutzen (caps "frames")
    # waiting1 (2.6, Bugs-DB 2029-2): Anklopfen - call.ring/call.invite mit waiting:true, sobald alle aktiven Geraete der
    # angerufenen Person "waiting1" melden (PUT /api/calls/caps), sonst besetzt wie bisher
    return list(FEATURES) + [FEATURE_HO, FEATURE_ADD, FEATURE_MOVE, FEATURE_WAIT] + (["horn", "horn_direct1", "frames"] if horn_on() else [])


def ring_s():
    try:
        return max(3, min(120, int(cfg().get("ring_s") or 45)))
    except (TypeError, ValueError):
        return 45


def urls(s, kinds):
    """Leerzeichen-/Komma-getrennte ICE-Adressen pruefen -> (gueltige, ungueltige)."""
    good, bad = [], []
    for u in (x for x in re.split(r"[\s,]+", str(s or "")) if x):
        (good if _URL.fullmatch(u) and u.split(":", 1)[0] in kinds else bad).append(u)
    return good, bad


def ice_servers(uid, now=None):
    """RTCIceServer-Liste fuer diese Person: STUN, dazu TURN mit Zugangsdaten. REST-Variante (draft-uberti-behave-turn-rest,
    coturn use-auth-secret): username = "<ablauf>:<kennung>", credential = B64(HMAC-SHA1(secret, username)). Die Kennung
    ist ein Hash (der TURN-Server erfaehrt keinen Kontonamen)."""
    c = cfg()
    out = []
    stun, _ = urls(c.get("stun"), ("stun", "stuns"))
    if stun:
        out.append({"urls": stun})
    turn, _ = urls(c.get("turn_urls"), ("turn", "turns"))
    if turn:
        if c.get("turn_mode") == "static":
            if c.get("turn_user") and c.get("turn_password"):
                out.append({"urls": turn, "username": c["turn_user"], "credential": c["turn_password"]})
        elif c.get("turn_secret"):
            try:
                ttl = max(600, min(7 * 86400, int(c.get("turn_ttl") or 43200)))
            except (TypeError, ValueError):
                ttl = 43200
            tag = hmac.new(("saga-turn|" + SECRET).encode(), uid.encode(), hashlib.sha256).hexdigest()[:16]
            user = f"{int(now or time.time()) + ttl}:{tag}"
            cred = base64.b64encode(hmac.new(c["turn_secret"].encode(), user.encode(), hashlib.sha1).digest()).decode()
            out.append({"urls": turn, "username": user, "credential": cred})
    return out


def has_turn():
    c = cfg()
    turn, _ = urls(c.get("turn_urls"), ("turn", "turns"))
    return bool(turn and ((c.get("turn_mode") == "static" and c.get("turn_user") and c.get("turn_password"))
                          or (c.get("turn_mode") != "static" and c.get("turn_secret"))))


def limit(media):
    """Hoechstzahl Endpunkte (Geraete) je Anruf: Mesh-Grenzen, vom Admin nur zu senken (mindestens 2 = 1:1)."""
    c = cfg()
    top = ENDPOINTS_VIDEO if media == "video" else ENDPOINTS_AUDIO
    try:
        v = int(c.get("endpoints_video" if media == "video" else "endpoints_audio") or top)
    except (TypeError, ValueError):
        v = top
    return max(2, min(top, v))


def is_horn(call):
    """2.5: laeuft der Anruf ueber einen Gjallarhorn-Knoten?"""
    return bool(call) and call.get("topo") == "horn"


def climit(c, call):
    """Hoechstzahl Endpunkte dieses Anrufs: Mesh-Grenze (limit) bzw. ueber Knoten nach Weg (horn.LIMITS: TCP 16/50, UDP 25/50; 2.5: 12/50, 25/100).
    2.6 (2263-4): ueber Knoten die beim Start festgehaltene Grenze chat_call.lim (horn.fix_limit) - Umzug und Kaskade
    aendern sie nicht, der Admin kann weiter nur senken. Anrufe ohne lim (von vor Migration 40): wie bisher nach dem
    Knoten mit den meisten Endpunkten."""
    if is_horn(call):
        if call.get("lim"):
            return horn.held_limit(call["lim"], call["media"])
        v, a = horn.limits(c, call["id"])
        return v if call["media"] == "video" else a
    return limit(call["media"])


def seats(c, call, legs=None):
    """Belegte und moegliche Plaetze (Endpunkte = Geraete, auch Begleitgeraete) -> {used, limit, left, topo}. Dieselbe
    Zaehlung wie beim Beitreten (join_local: "voll")."""
    legs = _legs(c, call["id"]) if legs is None else legs
    lim = climit(c, call)
    return {"used": len(legs), "limit": lim, "left": max(0, lim - len(legs)), "topo": call.get("topo") or "mesh"}


def full_msg(s):
    return t("Der Anruf ist voll – alle {n} Plätze sind belegt (jedes Gerät zählt, auch ein zweites zum Teilen). Erst wenn jemand auflegt, kann noch jemand dazukommen.",
             n=s["limit"])


def _old_members(c, ch, starter=None, now=None):
    """L1-Nacharbeit (Regel "Gegenstelle zu alt -> direkt mit Hinweis", wie dm_peer_check im 1:1): Mitglieder dieses
    Servers (ohne die anrufende Person, nur angenommene Mitgliedschaft), deren aktive Chat-Geraete (Lebenszeichen in 30
    Tagen, sonst alle) alle weder "horn"+"multi" noch "horn_ring" koennen. Mitglieder ohne Geraet und anderer Server
    (Faehigkeiten hier unbekannt) zaehlen nicht."""
    now = testclock.now() if now is None else now
    out = []
    for u in chat.members(c, ch["id"]):
        if u == starter or sharing.is_remote(u):
            continue
        if ((chat._member(c, ch["id"], u) or {}).get("state", "ok")) != "ok":
            continue
        rows = c.execute("SELECT caps, COALESCE(last_seen, created), name FROM chat_device WHERE uid=? AND revoked_at IS NULL",
                         (u,)).fetchall()
        if not rows:
            continue
        act = [r for r in rows if (r[1] or 0) > now - DM_ACTIVE_S] or rows
        if not any(_horn_dev(r[0], r[2]) for r in act):
            out.append(u)
    return out


def horn_wanted(c, ch, media, caps, why=None, starter=None):
    """2.5: neuen Gruppenanruf ueber einen Knoten fuehren? Flag an, Geraet meldet "horn", ein Knoten ist bereit und der Chat
    ist gross genug: mit "Alle Anrufe ueber Knoten" (horn_all_on, Grundsatz Y; Entscheidung L1 vom 18.11.) jede
    Gruppe - direkt (Mesh) nur als Rueckfall wie im 1:1 -, sonst erst ab mehr Mitgliedern als die Mesh-Grenze (bzw. ab
    calls.horn_from, mindestens 3). P10: im foederierten Chat (wir sind das
    Heim) zusaetzlich alle beteiligten Server mit "horn" und je Server ein nutzbarer Knoten (geteilt oder eigener) -
    sonst Mesh; why (Liste) bekommt dann den Hinweis fuer die Clients. L1-Nacharbeit: mit horn_all und hoechstens so
    vielen Mitgliedern wie die Mesh-Grenze direkt (mit Hinweis), wenn ein Mitglied nur Geraete ohne Knoten-Faehigkeit hat
    (_old_members) - ueber der Mesh-Grenze bleibt es beim Knoten, die Person bekommt "old"."""
    if not horn_on() or not _has(caps, "horn"):
        return False
    try:
        frm = int(cfg().get("horn_from") or 0)
    except (TypeError, ValueError):
        frm = 0
    need = 2 if horn_all_on() else (max(3, frm) if frm else limit(media) + 1)   # L1: horn_from nur noch ohne horn_all
    mem = chat.members(c, ch["id"])
    if len(mem) < need or not horn.any_ready(c, ws=horn.caps_reach(caps)):   # S10/S12.5: Tunnel-Knoten nur mit "ws"/"frames"
        return False
    if horn_all_on() and len(mem) <= limit(media):
        old = _old_members(c, ch, starter)
        if old:
            if why is not None:
                nm = names(c, old)
                why.append(t("{names} hat nur eine ältere Saga-Version ohne Anrufe über Knoten. Der Anruf läuft deshalb direkt zwischen den Geräten (höchstens {v} mit Video bzw. {a} nur mit Ton).",
                             names=", ".join(sorted(nm.get(u) or u for u in old)), v=limit("video"), a=limit("audio")))
            return False
    if chat.is_fed(ch):
        if FED is None or ch["home_peer"] is not None:
            return False
        ok, msg = FED.horn_fed_ok(c, ch)
        if not ok and msg and why is not None:
            why.append(msg)
        return ok
    return True


def horn_block(c, call, dev, role="member", dev_class="desktop", avoid=()):
    """Kandidaten fuer dieses Geraet (Antwort von POST /api/calls, /join, /horn). 2.5 P5: saga/horn_web.py - faellt der
    Knoten des Anrufs aus, die besten bereiten (Live-Umschalten); avoid = vom Geraet gemiedene Knoten."""
    return {"e2e": "saga-horn/v1", "ttl": horn.TOKEN_TTL,
            "candidates": horn_web.candidates(c, call, dev, role, dev_class, avoid, no_tunnel=_fed_dmh(call))}


def _fed_dmh(call):
    """Bugs-DB 2357: 1:1 ueber Knoten mit einer Person eines anderen Servers, den wir fuehren. Ihre Geraete erreichen
    Knoten im Tunnel-Betrieb nie (nur geteilte, fed_horn.shared_nodes) - ein eigenes Geraet am Tunnel-Knoten bedeutet
    immer eine Kaskade zum Knoten des Gegenuebers, im 1:1 ohne jeden Gewinn (der Weg geht ohnehin dorthin). Die Messung
    im Geraet sieht nur die kurze Strecke zum eingebauten Knoten (LAN) und waehlte ihn trotz Bonus "hier" (Feld 24.11.)."""
    return _dmh(call) and any(u and sharing.is_remote(u) for u in (call.get("caller"), call.get("callee")))


def _dev_class(b):
    return "mobile" if (b or {}).get("dev_class") == "mobile" else "desktop"


# --- Hilfen ---------------------------------------------------------------------------------------------------------
def sig_budget(call, now=None):
    """Wie viele Signal-Nachrichten dieser Anruf insgesamt haben darf: Grundbudget, dazu SIG_PER_MIN je angefangener
    Minute seit der Annahme (Neuverhandlung, ICE-Restart bei Netzwechsel, Zustandswechsel), hoechstens SIGNALS_HARD."""
    ans = call.get("answered")
    mins = int(((now or testclock.now()) - ans) // 60) + 1 if ans else 0
    return min(SIGNALS_HARD, SIGNALS_MAX + SIG_PER_MIN * mins)


def caps_in(v):
    """Vom Geraet gemeldete Faehigkeiten (nur Hinweis) -> JSON-Text einer Liste kurzer Namen; Ungueltiges faellt weg."""
    if not isinstance(v, list):
        return "[]"
    out = []
    for x in v[:4 * CAPS_MAX]:
        if isinstance(x, str) and _CAP.fullmatch(x) and x not in out:
            out.append(x)
    return json.dumps(out[:CAPS_MAX], separators=(",", ":"))


def caps_out(s):
    try:
        v = json.loads(s or "[]")
    except ValueError:
        return []
    return v if isinstance(v, list) else []


def _rate(kind, key, n, per=60.0):
    now = time.time()
    k = (kind, key)
    h = [x for x in _hits.get(k, []) if now - x < per]
    if len(h) >= n:
        _hits[k] = h
        return False
    _hits[k] = h + [now]
    if len(_hits) > 20000:
        _hits.clear()
    return True


def _rate_peek(kind, key, n, per=60.0):
    """3628: wie _rate, zaehlt aber nicht mit (nur pruefen, ob noch Platz ist)."""
    now = time.time()
    return len([x for x in _hits.get((kind, key), []) if now - x < per]) < n


def join_wait(who, dev):
    """3628: Beitritt (role member/companion) je Geraet und je Konto zaehlen. -> None (erlaubt, beide gezaehlt) oder Wartezeit in
    Sekunden (abgelehnt, nichts gezaehlt: ein abgelehnter Beitritt belegt keinen Platz im anderen Topf)."""
    lim = [("join", who, JOIN_RATE), ("joind", f"{who}:{dev}", JOIN_RATE_DEV)] if dev else [("join", who, JOIN_RATE_DEV)]
    bad = [(k, key, n) for k, key, n in lim if not _rate_peek(k, key, n)]
    if bad:
        return max(_rate_wait(k, key, n) for k, key, n in bad)
    for k, key, n in lim:
        _rate(k, key, n)
    return None


def _rate_wait(kind, key, n, per=60.0):
    """2437: Sekunden, bis _rate(kind, key, n, per) wieder erlaubt (gleitendes Fenster; abgelehnte Aufrufe zaehlen nicht mit)."""
    now = time.time()
    h = [x for x in _hits.get((kind, key), []) if now - x < per]
    if len(h) < n:
        return 1
    return max(1, min(int(per), int(h[len(h) - n] + per - now) + 1))


def _sig_429(wait=None):
    """2437: 429 auf /signal. Mit wait (ganze Sekunden, tatsaechlich greifende Grenze) kommen retry_after im Body und der Kopf
    Retry-After wie bei /horn - die Apps/das Web senden fkey/state dann nach dieser Zeit erneut. Ohne wait (Budget erholt sich
    in diesem Anruf nicht rechtzeitig) bleibt beides weg."""
    body = {"error": t("Zu viele Signale – bitte kurz warten.")}
    if not wait:
        return JSONResponse(body, status_code=429, headers={"Cache-Control": "no-store"})
    body["retry_after"] = wait
    return JSONResponse(body, status_code=429, headers={"Retry-After": str(wait), "Cache-Control": "no-store"})


def _sig_limit(call, dev, need, budget, now):
    """2437: Signal-Budget und Rate je Geraet pruefen. budget(t) = erlaubte Gesamtzahl zum Zeitpunkt t. -> None (erlaubt, gezaehlt)
    oder die 429-Antwort. Budget: erholt sich nur ueber SIG_PER_MIN je Gespraechsminute (erst nach Annahme, bis SIGNALS_HARD);
    reicht es an einer der naechsten zwei Minutengrenzen und liegt die hoechstens SIG_RETRY_MAX s entfernt, kommt retry_after,
    sonst keins (Wiederholen waere sinnlos, z. B. harte Obergrenze). Nur 1:1 ohne Raum; der Raum hat room_sig_ok (2436)."""
    if call["nsig"] + need > budget(now):
        ans = call.get("answered")
        if ans:
            m = int((now - ans) // 60) + 1
            for k in range(1, 3):
                tk = ans + (m + k - 1) * 60
                if call["nsig"] + need <= budget(tk):
                    w = int(tk - now) + 1
                    return _sig_429(w if w <= SIG_RETRY_MAX else None)
        return _sig_429()
    if not _rate("sig", dev, SIG_RATE):
        return _sig_429(_rate_wait("sig", dev, SIG_RATE))
    return None


# --- 2436/2449: Token-Topf je Geraet im Raum ------------------------------------------------------------------------
_SIGB = {}                                             # (call_id, geraet) -> {"u": verbraucht, "t": Zeit, "c": Guthaben, "ct": Zeit}
_SIGL = {}                                             # call_id -> Zeiten der gutgeschriebenen Abgaenge (letzte Minute)


def sig_cost(sig):
    """Kosten einer Signal-Anfrage im Raum: je Ziel 1 Token je angefangene SIG_TOKEN_B Zeichen (versiegelt, B64)."""
    return sum(1 + max(0, len(v) - 1) // SIG_TOKEN_B for v in sig.values())


def sig_cap(others):
    return SIG_BURST + SIG_BURST_PEER * max(0, others)


def sig_fill(others):
    """Nachwachsen je Minute."""
    return SIG_FILL + SIG_FILL_PEER * max(0, others)


def _sigb_prune(now):
    """Nach spaetestens sig_cap/sig_fill (< 1,4 min) ist jeder Topf wieder voll und jedes Guthaben abgelaufen - Eintraege,
    die laenger ruhen, sind gleichwertig mit einem neuen und duerfen weg (verlustfrei)."""
    for k, b in list(_SIGB.items()):                  # list(): Abzug in einem Schritt (Threads der Foederation)
        if now - b["t"] > 300:
            _SIGB.pop(k, None)
    for k, v in list(_SIGL.items()):
        if not v or now - v[-1] > 60:
            _SIGL.pop(k, None)


def sig_take(key, cost, others, now, mult=1):
    """Topf key (call_id, geraet) um cost Tokens belasten. -> (True, 0) erlaubt und abgebucht; (False, s) erst in s Sekunden
    (ganze Zahl >= 1); (False, None) passt nie (mehr als die Fassung). mult: Spielraum (Ziele von einem anderen Server)."""
    cap, fill = sig_cap(others) * mult, sig_fill(others) * mult / 60.0
    b = _SIGB.get(key)
    if b is None:
        if len(_SIGB) > 5000:
            _sigb_prune(now)
        b = _SIGB[key] = {"u": 0.0, "t": now, "c": 0, "ct": 0.0}
    u = max(0.0, b["u"] - fill * max(0.0, now - b["t"]))
    c = b["c"] if 0 <= now - b["ct"] < SIG_LEAVE_S else 0
    use = min(c, cost)
    rest = cost - use
    b["u"], b["t"] = u, max(now, b["t"])
    # rest 0 (ganz aus dem Abgangs-Guthaben) passt immer: mit dem Abgang schrumpft die Fassung um SIG_BURST_PEER, ein fast
    # leerer Topf laege sonst ueber der neuen Fassung und der freie Schluesselwechsel bekaeme doch 429 (Wackler 2436)
    if rest and u + rest > cap:
        return False, (None if rest > cap else max(1, int(math.ceil((u + rest - cap) / fill))))
    b["u"], b["c"] = u + rest, c - use
    return True, 0


def sig_leave(call_id, devs, now, joined=None):
    """Abgang im Raum (calls._leave, auch foederiert): allen verbliebenen Endpunkten devs einen Schluesselwechsel gutschreiben -
    hoechstens SIG_LEAVE_FREE Abgaenge je Anruf und Minute. joined: Beitrittszeit des gehenden Geraets in diesem Anruf; liegt
    sie weniger als SIG_LEAVE_JOIN_S zurueck, gibt es nichts gratis (2783). -> True, wenn gutgeschrieben."""
    if joined and 0 <= now - joined < SIG_LEAVE_JOIN_S:
        return False
    h = [x for x in _SIGL.get(call_id, []) if 0 <= now - x < 60]
    if len(h) >= SIG_LEAVE_FREE:
        _SIGL[call_id] = h
        return False
    _SIGL[call_id] = h + [now]
    o = max(0, len(devs) - 1)
    credit = 2 * o + SIG_LEAVE_PAD
    for d in devs:
        k = (call_id, d)
        b = _SIGB.get(k)
        if b is None:
            continue                                   # noch nichts gesendet: Topf ist ohnehin voll
        c = b["c"] if 0 <= now - b["ct"] < SIG_LEAVE_S else 0
        b["c"], b["ct"] = max(c, credit), now          # kein Stapeln: hoechstens ein Wechsel gut
    return True


def room_sig_ok(call, dev, sig, others, now, mult=1):
    """Raum-Signal pruefen und abbuchen -> None (erlaubt) oder Wartezeit in s bzw. 0 (passt nie). Dazu das Sicherheitsnetz
    SIG_REQ_RATE Anfragen je Geraet und Minute (viele winzige Anfragen kosten Sperre und Transaktion je Anfrage);
    abgelehnte Anfragen zaehlen in keinem der beiden."""
    t0, k, lim = time.time(), ("sigr", dev), SIG_REQ_RATE * mult
    h = [x for x in _hits.get(k, []) if t0 - x < 60]
    if len(h) >= lim:
        _hits[k] = h
        return max(1, min(60, int(h[len(h) - lim] + 60 - t0) + 1))
    okk, wait = sig_take((call["id"], dev), sig_cost(sig), others, now, mult)
    if not okk:
        return wait or 0
    _hits[k] = h + [t0]
    if len(_hits) > 20000:
        _hits.clear()
    return None


_BACK = {}                                             # Bugs-DB 2356: Paar -> Zeit (Versuch ueber Knoten abgebucht, endete in fallback)


def rate_call(uid, peer, direct=False):
    """Bugs-DB 2356: Grenzen fuer einen neuen 1:1-Anruf (CALL_RATE, CALL_RATE_H je Konto, PAIR_RATE je Paar) - je Anrufversuch
    genau einmal. Zaehlt nur, wenn alle drei Grenzen erlauben (abgelehnte Versuche zaehlen nicht). direct: direkter Anruf;
    endete der letzte abgebuchte Versuch ueber Knoten an dieselbe Person in 409 fallback (rate_back, nichts geklingelt), ist
    dieser direkte Anruf derselbe Klick (der Web-Client nimmt dafuer eine neue id) - einmal frei. -> True erlaubt"""
    now = time.time()
    pair = uid + "|" + peer
    t0 = _BACK.pop(pair, None) if direct else None
    if t0 is not None and now - t0 < 60:
        return True
    lim = (("call", uid, CALL_RATE, 60.0), ("call-h", uid, CALL_RATE_H, 3600.0), ("pair", pair, PAIR_RATE, 60.0))
    if any(sum(1 for x in _hits.get((k, key), []) if now - x < per) >= n for k, key, n, per in lim):
        return False
    _BACK.pop(pair, None)                              # neuer abgebuchter Versuch: ein altes Guthaben verfaellt
    return all([_rate(k, key, n, per) for k, key, n, per in lim])


def rate_back(uid, peer):
    """Bugs-DB 2356: der eben abgebuchte Versuch ueber Knoten endet in 409 fallback (nichts angelegt, nichts geklingelt) -
    der folgende direkte Anruf an dieselbe Person (rate_call direct) zieht nicht erneut ab. Ein Platz je Paar: Versuche ueber
    Knoten zahlen immer selbst, ein Guthaben sammelt sich nicht an."""
    now = time.time()
    if len(_BACK) > 5000:
        for k in [k for k, v in _BACK.items() if now - v >= 60]:
            _BACK.pop(k, None)
    _BACK[uid + "|" + peer] = now


def _rate_db(c, kind, key, n, per=60.0):
    """Grenze in der Datenbank (gilt ueber alle Prozesse): festes Zeitfenster von per s je (kind, key). -> 0 (erlaubt,
    gezaehlt) bzw. Sekunden bis zum naechsten Fenster (fuer Retry-After). Abgelehnte Abrufe zaehlen mit, verlaengern das
    Fenster aber nicht."""
    now = time.time()
    r = c.execute("INSERT INTO horn_rate (k, start, n) VALUES (?, ?, 1) ON CONFLICT (k) DO UPDATE SET "
                  "start = CASE WHEN horn_rate.start <= ? THEN EXCLUDED.start ELSE horn_rate.start END, "
                  "n = CASE WHEN horn_rate.start <= ? THEN 1 ELSE horn_rate.n + 1 END RETURNING start, n",
                  (f"{kind}|{key}", now, now - per, now - per)).fetchone()
    if secrets.randbelow(200) == 0:                     # alte Zeilen gelegentlich wegraeumen
        c.execute("DELETE FROM horn_rate WHERE start < ?", (now - 3600,))
    if r[1] <= n:
        return 0
    return max(1, min(int(per), int(r[0] + per - now) + 1))


def _me(request):
    uid, err = chat._me(request)
    if err:
        return None, err
    if not enabled():
        return None, _bad(t("Anrufe sind auf diesem Server abgeschaltet."), 403)
    return uid, None


C_COLS = ("id, chat_id, caller, callee, caller_device, callee_device, media, state, reason, created, answered, ended, seen_a, seen_b, nsig, "
          "peer_id, caps_a, caps_b, kind, v, lead, topo, hold, lim")


def _row(r):
    return dict(zip([x.strip() for x in C_COLS.split(",")], r)) if r else None


def _load(c, cid, lock=False):
    if not isinstance(cid, str) or not _HEX32.fullmatch(cid):
        return None
    return _row(c.execute(f"SELECT {C_COLS} FROM chat_call WHERE id=?" + (" FOR UPDATE" if lock else ""), (cid,)).fetchone())


def _part(c, uid, call):
    """Gehoert uid zu diesem Anruf? 1:1: anrufende oder angerufene Person; Gruppe: aktuelles Mitglied des Chats."""
    if call["kind"] == "group":
        m = chat._member(c, call["chat_id"], uid)
        return bool(m) and (m.get("state") or "ok") == "ok"
    return uid in (call["caller"], call["callee"])


def _mine(c, uid, cid, lock=False):
    """Anruf, an dem uid beteiligt ist -> (anruf, fehler). Sonst 404 (den Anruf "gibt es nicht")."""
    call = _load(c, cid, lock)
    if not call or not _part(c, uid, call):
        return None, _bad("not found", 404)
    return call, None


# --- Raum-Modell (2.4 E4/E5): Endpunkte je Geraet -----------------------------------------------------------------
L_COLS = "device, who, peer_id, role, state, replaces, caps, name, joined, left_at, seen, reason, node"


def _legs(c, cid, active=True):
    """Endpunkte eines Anrufs (aktive bzw. alle) in Beitrittsreihenfolge."""
    return [dict(zip([x.strip() for x in L_COLS.split(",")], r)) for r in c.execute(
        f"SELECT {L_COLS} FROM chat_call_leg WHERE call_id=?" + (" AND state='active'" if active else "") + " ORDER BY joined NULLS FIRST, device",
        (cid,)).fetchall()]


def _leg_put(c, cid, dev, who, role="member", peer_id=None, caps="[]", replaces=None, name="", now=None):
    """Endpunkt anlegen bzw. (wieder) aktiv setzen."""
    now = now or testclock.now()
    c.execute("INSERT INTO chat_call_leg (call_id, device, who, peer_id, role, state, replaces, caps, name, joined, seen) "
              "VALUES (?,?,?,?,?,'active',?,?,?,?,?) ON CONFLICT (call_id, device) DO UPDATE SET who=EXCLUDED.who, peer_id=EXCLUDED.peer_id, "
              "role=EXCLUDED.role, state='active', replaces=EXCLUDED.replaces, caps=EXCLUDED.caps, "
              "name=CASE WHEN EXCLUDED.name<>'' THEN EXCLUDED.name ELSE chat_call_leg.name END, joined=EXCLUDED.joined, left_at=NULL, "
              "seen=EXCLUDED.seen, reason=NULL", (cid, dev, who, peer_id, role if role in ROLES else "member", replaces, caps, (name or "")[:80], now, now))


def _dev_name(c, did):
    r = c.execute("SELECT name FROM chat_device WHERE id=?", (did,)).fetchone()
    return (r[0] or "") if r else ""


def _has(caps, cap):
    return cap in (caps_out(caps) if isinstance(caps, str) else (caps or []))


def note_caps(c, uid, dev, caps):
    """Vom Geraet gemeldete Faehigkeiten merken (Hinweis: wer "multi" kann, wird zu Gruppenanrufen eingeladen)."""
    if isinstance(dev, str) and _HEX32.fullmatch(dev) and isinstance(caps, str):
        r = c.execute("SELECT caps FROM chat_device WHERE id=? AND uid=?", (dev, uid)).fetchone()
        if r and "chat3" in caps_out(r[0]) and "chat3" not in caps_out(caps):    # 2.5: Chat-Stufe meldet saga.chat (bleibt)
            caps = json.dumps(caps_out(caps) + ["chat3"], separators=(",", ":"))
        return c.execute("UPDATE chat_device SET caps=? WHERE id=? AND uid=? AND caps<>?", (caps, dev, uid, caps)).rowcount > 0
    return False


def ring_late(c, uid, now=None):
    """Bugs-DB 2174: uid hat (mit einem Geraet) Anruf-Faehigkeiten nachgemeldet (PUT /api/calls/caps). Laeuft ein
    Gruppenanruf, den dieser Server fuehrt, in dem uid beim Klingeln 'old' bekam (das frisch verbundene Geraet hatte "multi"
    bzw. "horn"/"horn_ring" noch nicht gemeldet), und klingelt er noch (Einladung + ring_s), wird die Einladung 'ringing'
    und es klingelt wie beim Start (ring_group, ueber Knoten: _can_horn). created = jetzt (das Geraet klingelt ring_s ab
    call.invite - so passt "klingelt"/"nicht angenommen" bei den anderen dazu); in grossen Gruppen (stiller Start) bleibt
    created, die Liste zeigt sie wie beim Start nicht als klingelnd. Nur einmal je Einladung (UPDATE ... WHERE
    state='old'); echte Alt-Geraete melden nichts davon - fuer sie aendert sich nichts. -> Anzahl.
    Bugs-DB 2179: eigene Transaktion NACH dem Commit der Meldung (haelt keine chat_device-Sperre); je Anruf zuerst die
    Anruf-Zeile sperren (gleiche Reihenfolge wie Beitreten/Annehmen: Anruf -> chat_device) und Zustand neu lesen - beendet
    _finish den Anruf gleichzeitig, klingelt hier nichts mehr."""
    now = now or testclock.now()
    rs = ring_s()
    n = 0
    for r in c.execute("SELECT k.id, i.created FROM chat_call k JOIN chat_call_invite i "
                       "ON i.call_id=k.id JOIN chat_member m ON m.chat_id=k.chat_id AND m.uid=i.who AND m.left_at IS NULL "
                       "WHERE i.who=? AND i.state='old' AND i.created>? AND k.kind='group' AND k.state<>'ended' AND k.lead IS NULL "
                       "AND COALESCE(m.state, 'ok')='ok' ORDER BY k.created", (uid, now - rs)).fetchall():
        call, since = _load(c, r[0], lock=True), r[1]
        if not call or call["state"] == "ended" or call["lead"] is not None:
            continue                                   # inzwischen beendet bzw. von einem anderen Server gefuehrt
        if not (_can_horn(c, uid) if is_horn(call) else _can_multi(c, uid)):
            continue                                   # z. B. Knoten-Anruf, das Geraet kann nur "multi"
        if any(x["who"] == uid for x in _legs(c, call["id"])):
            continue
        silent = len(chat.members(c, call["chat_id"])) > RING_SILENT
        if not c.execute("UPDATE chat_call_invite SET state='ringing', created=? WHERE call_id=? AND who=? AND state='old'",
                         (since if silent else max(now, call["created"] + 0.001), call["id"], uid)).rowcount:
            continue                                   # gleichzeitige Meldung eines anderen Geraets: klingelt schon
        ring_group(c, call, [uid])
        emit_invites(c, call)
        n += 1
        print(f"call: {call['id'][:8]} Faehigkeiten nachgemeldet - klingelt jetzt", flush=True)
    return n


def _can_multi(c, uid):
    """Hat uid ein aktives Chat-Geraet, das Gruppenanrufe kann (caps "multi")?"""
    return bool(c.execute("SELECT 1 FROM chat_device WHERE uid=? AND revoked_at IS NULL AND caps LIKE '%\"multi\"%' LIMIT 1",
                          (uid,)).fetchone())


def _can_horn(c, uid):
    """2.5: Hat uid ein aktives Chat-Geraet, das Anrufe ueber Knoten kann (caps "horn", bzw. "horn_ring": klingelt und tritt
    ueber den Browser bei - Linux-App)? Bugs-DB 2194: auch ein Geraet einer aktuellen App, das seine Faehigkeiten noch
    nicht gemeldet hat (_caps_pending) - sonst bekaeme das Konto beim 1:1 ueber Knoten die Einladung 'old' (kein Klingeln)."""
    return any(_has(r[0], "horn") or _has(r[0], "horn_ring") or _caps_pending(r[0], r[1])
               for r in c.execute("SELECT caps, name FROM chat_device WHERE uid=? AND revoked_at IS NULL", (uid,)).fetchall())


DM_ACTIVE_S = chat.ACTIVE_S          # Grundsatz Y (Entscheidung 17.11.): nur Geraete mit Lebenszeichen in 30 Tagen zaehlen


def _caps_pending(caps, name=""):
    """Bugs-DB 2194: Geraet einer aktuellen App, das noch keine Anruf-Faehigkeiten gemeldet hat (frisch gekoppelt, die
    Meldung kommt beim Start bzw. beim ersten Anruf). Erkennbar an caps = nur "chat3": das merkt der Server, sobald das
    Geraet mit Chat-Stufe 3 (X-Saga-Chat: 3, Saga 2.5) anfragt (chat._my_device, GET /api/chat/me?device=) - Apps vor 2.5
    bekommen es nie. Jede 2.5-App kann Anrufe ueber Knoten (Android/iOS/Mac-Huelle "horn"+"multi"+"ws", Linux "horn_ring"),
    sobald der Server "horn" meldet. Browser zaehlen nicht (ob einer es kann, haengt am Browser - ohne Meldung bleibt es
    bei "web"). Echte Alt-Geraete (caps leer oder ohne horn) aendern sich nicht: dort stimmt "Gegenstelle veraltet"."""
    cs = caps_out(caps) if isinstance(caps, str) else list(caps or [])
    return "chat3" in cs and all(x == "chat3" for x in cs) and not chat._WEB_DEV.match((name or "").strip())


def _horn_dev(caps, name=""):
    """Kann ein Geraet mit diesen (zuletzt gemeldeten) caps einen 1:1 ueber Knoten annehmen? Selbst ("horn" und "multi")
    oder ueber den Browser ("horn_ring", Linux-App: klingelt, das Gespraech laeuft im Browser mit dessen eigenen caps).
    Bugs-DB 2194: ebenso eine aktuelle App ohne Meldung (_caps_pending; wie horn_ring ohne Erreichbarkeitspruefung - sie
    tritt mit ihren eigenen caps bei)."""
    return (_has(caps, "horn") and _has(caps, "multi")) or _has(caps, "horn_ring") or _caps_pending(caps, name)


def dm_peer_check(c, peer, caps=None, now=None):
    """2.5 Grundsatz Y (1:1 ueber Knoten ist Standard): kann JEDES aktive Chat-Geraet des Gegenuebers den 1:1-Anruf ueber
    den Knoten annehmen? -> (horn_block, Knoten): (None, Knoten) ja bzw. (None, None) ohne caps; sonst Grund fuer 409
    fallback direct:
    "none" - das Gegenueber hat gar kein Chat-Geraet (direkt meldet dann den Grund; ohne Hinweis "veraltet"),
    "peer" - ein aktives App-Geraet ohne "horn"+"multi" bzw. "horn_ring" (Hinweis "Gegenstelle veraltet" - stimmt dann),
    "web" - nur Browser-Geraete koennen es nicht (Browser ohne die noetigen Funktionen - nicht veraltet, ohne Hinweis),
    "node" - kein Knoten bereit, "reach" - mit caps des anrufenden Geraets (lokal): kein bereiter Knoten, den ALLE
    aktiven Geraete erreichen (Tunnel-Knoten nur mit "ws" bzw. "frames", horn.reachable - alte App ohne "ws", Safari ohne
    "frames"; ohne Hinweis). Gibt es mehrere, nimmt der Anruf den ersten in der Reihenfolge fuer das anrufende Geraet, den
    alle erreichen (Pruefer F4: Tunnel-Knoten + normaler Knoten). "horn_ring" zaehlt ohne Erreichbarkeitspruefung (der
    Browser tritt mit eigenen caps bei; er waehlt den Knoten selbst bzw. faellt auf direkt zurueck).
    Aktiv = Lebenszeichen (last_seen, sonst angelegt) in den letzten 30 Tagen (DM_ACTIVE_S, wie chat.blocking_devices);
    aeltere Geraete halten nicht auf - es klingelt zwar auch dort (Ereignis/Push an das Konto), eine alte App scheitert
    beim Annehmen aber sauber (409 join_block old "braucht Saga 2.5"), die anderen Geraete klingeln weiter. Hat das
    Gegenueber nur alte Geraete, zaehlen diese (Pruefer pruef-yg: sonst klingelte dort gar nichts - eingeladen wird nur, wer
    ein Geraet mit horn/horn_ring hat, _can_horn -, ein direkter Anruf erreicht die alte App aber)."""
    now = testclock.now() if now is None else now
    rows = c.execute("SELECT caps, name, COALESCE(last_seen, created) FROM chat_device WHERE uid=? AND revoked_at IS NULL",
                     (peer,)).fetchall()
    if not rows:
        return "none", None
    act = [r for r in rows if (r[2] or 0) > now - DM_ACTIVE_S] or rows      # nur alte Geraete: dann zaehlen alle
    bad = [r for r in act if not _horn_dev(r[0], r[1])]
    if bad:
        return ("web" if all(chat._WEB_DEV.match((r[1] or "").strip()) for r in bad) else "peer"), None
    if caps is None:
        return None, None
    ns = horn.ready_nodes(c, ws=horn.caps_reach(caps))
    if not ns:
        return "node", None
    own = [horn.caps_reach(r[0]) for r in act if _has(r[0], "horn") and _has(r[0], "multi")]     # horn_ring: ohne Pruefung
    for n in ns:
        if all(horn.reachable(n, w) for w in own):
            return None, n
    return "reach", None


def dm_peer_block(c, peer, caps=None):
    """Nur der Grund aus dm_peer_check (None = Knoten moeglich)."""
    return dm_peer_check(c, peer, caps)[0]


def _audience(c, call):
    """Konten DIESES Servers, die Ereignisse zum Anruf bekommen: 1:1 beide Seiten, Gruppe alle Mitglieder des Chats."""
    if call["kind"] == "group":
        return [u for u in chat.members(c, call["chat_id"]) if not sharing.is_remote(u)]
    return [u for u in (call["caller"], call["callee"]) if u and not sharing.is_remote(u)]


def _who_label(c, u, nm):
    if sharing.is_remote(u) and FED is not None:
        lab = FED.FC.label_of(c, u)
        return {"name": lab["name"], "host": lab["host"], "handle": FED.FC.handle_of(u)}
    return {"name": nm.get(u) or t("Gelöschtes Konto")}


_RV_LAST = [0.0]


def _rv():
    """2.4: Stand einer Teilnehmerliste (call.roster und Anruf-Objekte) - streng steigend in diesem Prozess. Apps verwerfen
    eine Liste mit kleinerem rv als die zuletzt uebernommene. Ereignisse bekommen ihn erst nach dem Commit, Antworten vor
    dem Lesen der Endpunkte: eine Liste mit groesserem rv ist nie aelter."""
    v = max(time.time(), _RV_LAST[0] + 0.001)
    _RV_LAST[0] = v
    return round(v, 3)


def roster(c, call, uid=None, legs=None):
    """Endpunkte fuer Clients: [{who, name, device, dev_name, role, state, caps, me, joined, handle?, host?}] (nur aktive)."""
    legs = _legs(c, call["id"]) if legs is None else legs
    nm = names(c, [x["who"] for x in legs])
    fed = _fedcall(c, call)
    v3 = _v3(c, call)
    cn = horn.call_node(c, call["id"]) if is_horn(call) else None
    hn = horn_web.nodes_for(c, call["id"]) if is_horn(call) else []
    out = []
    for x in legs:
        who = _pp(c, call, x["who"], uid)                 # 2.5: andere in Stufe 3 von Anfang an als Handle
        gen = horn.gen_of(x["joined"])                 # 2.5 Uebergabe (L1): Beitrittsgeneration des Endpunkts
        d = {"who": who, "device": x["device"], "dev_name": x["name"] or "", "role": x["role"], "state": x["state"],
             "caps": caps_out(x["caps"]), "joined": x["joined"], "gen": gen, "me": x["who"] == uid}
        d.update(_who_label(c, x["who"], nm))
        if not sharing.is_remote(x["who"]):
            d["ref"] = local_ref(x["who"])                  # 2.5 (L8): wie /api/chat/contacts (Auswahl "Person hinzufuegen")
        if (fed or v3) and not sharing.is_remote(x["who"]):
            d["handle"] = who if who != x["who"] else FED.FC.my_handle(c, x["who"])
        if who != x["who"]:                            # 2.5: andere als Handle (Schluessel nur ueber v2)
            d["host"] = FED.F.SELF_HOST
        if x.get("replaces"):
            d["replaces"] = x["replaces"]
        if (cn or x.get("node")) and not (x.get("node") or "").startswith("f:"):   # 2.5: Kennung am Knoten (Spur -> Geraet);
            d["hp"] = horn.peer_ref(call["id"], x.get("node") or cn, x["device"], gen)   # Knoten anderer Server: state.hp der Geraete
        if hn:                                         # 2.5 P5: Kennung je Knoten (Wechsel zwischen Knoten, horn_web)
            d["hpn"] = horn_web.peer_refs(call["id"], x["device"], hn, gen)
        out.append(d)
    return out


def _v3(c, call):
    """2.5: Anruf in einem lokalen Chat der Stufe 3 - saga-call/v2 mit Handles (wie ueber Servergrenzen), aber ohne andere
    Server. Clients sehen v: 2 und andere Personen nur als Handle (Krypto an den Handle gebunden)."""
    if "_v3" not in call:
        r = c.execute("SELECT v FROM chat WHERE id=?", (call["chat_id"],)).fetchone()
        call["_v3"] = bool(r) and r[0] in (2, 3) and FED is not None   # 2.5: auch foederiert - lokale Mitmitglieder als Handle
    return call["_v3"]


def _pp(c, call, u, viewer):
    """Kennung einer Person fuer viewer: in Stufe 3 andere Konten als Handle, sonst unveraendert."""
    if not u or u == viewer or sharing.is_remote(u) or not _v3(c, call):
        return u
    return FED.FC.my_handle(c, u)


def _fedcall(c, call):
    """Anruf ueber Servergrenzen (saga-call/v2 mit Handles)? 1:1: Gegenstelle auf einem anderen Server; Gruppe: Chat v2."""
    if FED is None:
        return False
    if call.get("peer_id") or call.get("lead"):
        return True
    if call["kind"] == "group":
        r = c.execute("SELECT v FROM chat WHERE id=?", (call["chat_id"],)).fetchone()
        return bool(r) and r[0] == 2
    return False


def _joinable(c, call, uid, legs):
    """Kann uid (mit einem weiteren Geraet) beitreten? -> (ja, grund). Grund: ended | full | old | none."""
    if call["state"] == "ended":
        return False, "ended"
    if call["kind"] != "group" and call["state"] != "active":
        return False, "none"
    if not all(_has(x["caps"], "multi") for x in legs):
        return False, "old"
    if _fedcall(c, call) and not FED.can3(c, call):
        return False, "old"
    if is_horn(call) and uid and not _can_horn(c, uid):
        return False, "old"
    if uid and _removed(c, call["id"], uid):
        return False, "removed"
    if len(legs) >= climit(c, call):
        return False, "full"
    return True, None


def _active_devices(c, uid):
    return {r[0] for r in c.execute("SELECT id FROM chat_device WHERE uid=? AND revoked_at IS NULL", (uid,))}


def _my_device(c, uid, did):
    return isinstance(did, str) and _HEX32.fullmatch(did) and bool(
        c.execute("SELECT 1 FROM chat_device WHERE id=? AND uid=? AND revoked_at IS NULL", (did, uid)).fetchone())


def _sealed_map(m, allowed=None, most=None):
    """{geraet: versiegelt} pruefen -> dict oder None. most: hoechstens so viele Ziele - Standard chat.DEVICES_MAX (1:1:
    Geraete einer Person), Raeume SIG_TARGETS_MAX (Bugs-DB 2434)."""
    if not isinstance(m, dict) or not m or len(m) > (most or chat.DEVICES_MAX):
        return None
    for k, v in m.items():
        if not _HEX32.fullmatch(str(k)) or (allowed is not None and k not in allowed):
            return None
        raw = chat.b64d(v, maxlen=SEALED_MAX) if isinstance(v, str) else None
        if raw is None or len(raw) < 48 + 2:
            return None
    return m


def _room_sealed(m, allowed, most=None):
    """2.5 (Uebergabe ueber Knoten, foederiert): wie _sealed_map, aber Ziele, die gerade kein Endpunkt (mehr) sind, fallen
    einzeln weg statt die ganze Anfrage abzulehnen. Ein Geraet buendelt fkey/state an alle Endpunkte seiner Liste; geht
    das ersetzte Geraet in derselben Sekunde, kannte das neue es noch - vorher kam 400 und das Gegenueber bekam weder den
    Frame-Schluessel noch die Kennung am Knoten (state.hp): kein Bild, kein Ton. -> (dict, weggefallen) oder (None, [])
    bei Formfehlern bzw. ohne ein einziges gueltiges Ziel."""
    if _sealed_map(m, most=most or SIG_TARGETS_MAX) is None:
        return None, []
    if allowed is None:
        return m, []
    sig = {k: v for k, v in m.items() if k in allowed}
    return (sig or None), sorted(k for k in m if k not in allowed)


def _dict(c, call, uid, nm=None, legs=None):
    me_caller = call["caller"] == uid
    group = call["kind"] == "group"
    dmh = _dmh(call)
    peer = call["caller"] if group and not dmh else (call["callee"] if me_caller else call["caller"])
    nm = nm or names(c, [peer])
    now = testclock.now()
    pu = _pp(c, call, peer, uid)                         # 2.5: Format v2 - Gegenueber von Anfang an nur als Handle
    pd = {"username": pu, "name": nm.get(peer) or t("Gelöschtes Konto"), "avatar": nm.avatar(peer)}
    fed = _fedcall(c, call)
    v3 = _v3(c, call)
    if fed and sharing.is_remote(peer):                  # 2.3: Gegenueber auf einem anderen Server (saga-call/v2, Handles)
        pd.update(handle=FED.FC.handle_of(peer), name=FED.FC.label_of(c, peer)["name"])
    elif (fed and group) or (v3 and peer):
        pd["handle"] = pu if pu != peer else FED.FC.my_handle(c, peer)
    if pu != peer:
        pd["host"] = FED.F.SELF_HOST
    rv = _rv()                                           # vor dem Lesen der Endpunkte (siehe _rv)
    legs = _legs(c, call["id"]) if legs is None else legs
    can, why = _joinable(c, call, uid, legs)
    d = {"id": call["id"], "chat_id": call["chat_id"], "media": call["media"], "state": call["state"], "reason": call["reason"],
         "role": "member" if group else ("caller" if me_caller else "callee"), "peer": pd, **({"v": 2} if fed or v3 else {}),
         "caller_device": call["caller_device"], "callee_device": call["callee_device"], "created": call["created"],
         "answered": call["answered"], "ended": call["ended"], "ring_s": ring_s(),
         # 2.4: Faehigkeiten, die die Geraete beim Anrufen/Annehmen gemeldet haben (Hinweis fuer die Oberflaeche)
         "caps": {"caller": caps_out(call.get("caps_a")), "callee": caps_out(call.get("caps_b"))},
         "expires_in": max(0, round(call["created"] + ring_s() - now, 1)) if call["state"] == "ringing" else None,
         # 2.4 E4/E5: Raum - Art, Endpunkte je Geraet, ob (ein weiteres Geraet von) uid beitreten kann, Grenze
         "kind": call["kind"], "legs": roster(c, call, uid, legs), "joinable": can, "join_block": why, "limit": climit(c, call),
         "mine": [x["device"] for x in legs if x["who"] == uid], "rv": rv, "topo": call.get("topo") or "p2p",
         "now": round(now, 3)}                           # 2.5: Server-Uhr (Dauer ab answered, gleich fuer alle)
    # 2.5 Uebergabe (L4, E6): "Hierher uebernehmen" geht auch bei vollem Anruf (das ersetzte Geraet zaehlt nicht)
    d["takeover"] = bool(d["mine"]) and (can or why == "full")
    hold = call.get("hold")                             # 2.6 (Bugs-DB 2029-2): Anruf-Weiche
    if hold == "knock" and call["state"] == "ringing":
        d["waiting"] = True                              # Anklopfen (die angerufene Person telefoniert gerade)
    if hold == "dnd" and uid != call["caller"]:
        d["quiet"] = True                                # zurueckgehalten (Nicht stoeren): klingelt nicht
    if group and FED is not None and FED.HORN_MESH.get(call["id"]):
        d["horn_mesh"] = FED.HORN_MESH[call["id"]]      # 2.5 P10: warum ohne Knoten (anderer Server kann keinen nutzen)
    if group:
        d["from"] = dict(pd)
        if not dmh:                                      # Bughunt 3: Chatname wie in call.invite (Apps zeigten sonst
            ch = chat._load(c, call["chat_id"])          # "Gruppenanruf", wenn der Anruf per Abfrage/Push kam)
            mem = chat.members(c, call["chat_id"]) if ch else []
            d["from"]["chat"] = chat._name(c, uid, ch, mem, names(c, mem) if ch["kind"] == "dm" else {}) if ch else None
        d["host"] = me_caller                           # 2.5 P5: Gastgeber (darf stummschalten und entfernen)
        n = len(chat.members(c, call["chat_id"]))         # wie ring_group: grosse Gruppen klingeln nur still
        inv = c.execute("SELECT state, created FROM chat_call_invite WHERE call_id=? AND who=?", (call["id"], uid)).fetchone()
        # 2.5 (L7): gezielt (erneut) geklingelt (/invite, created nach dem Start) klingelt auch in grossen Chats laut
        d["members"], d["silent"] = n, n > RING_SILENT and not (inv and inv[0] == "ringing" and inv[1] != call["created"])
        if not dmh and inv and inv[0] == "ringing" and call["state"] != "ended" and uid != call["caller"] \
                and ring_gate(c, uid, call["caller"], call["id"], "group").route == "silent":
            d["silent"] = d["quiet"] = True              # 2.6: Nicht stoeren - Einladung still (wie call.invite quiet)
        if dmh and d.get("quiet"):
            d["silent"] = True
        # 2.5 (L7): "ringing" nur, solange die Klingeldauer ab dem (letzten) Klingeln laeuft, danach "missed" - aeltere Apps
        # klingelten sonst bei jeder Abfrage erneut; invite_since: Beginn des Klingelns (erneutes Klingeln spaeter im Anruf)
        d["invite"] = inv_state(inv[0], inv[1], now)[0] if inv else None
        d["invite_since"] = round(inv[1], 3) if inv and inv[0] == "ringing" else None
        d["old"] = [r[0] for r in c.execute("SELECT who FROM chat_call_invite WHERE call_id=? AND state='old'", (call["id"],)).fetchall()]
        nmo = names(c, d["old"])
        d["old"] = [dict(_who_label(c, u, nmo), who=_pp(c, call, u, uid)) for u in d["old"]]
        if not dmh:                                      # 2.5 (L7): "Nicht dabei" - Mitglieder ohne Geraet im Anruf
            d["invites"], d["invites_more"] = invites(c, call, uid, legs, now)
            add_fields(c, call, uid, d)
    if dmh:                                              # 2.5: 1:1 ueber Knoten - peer = Gegenueber, from = anrufende Person
        d["dm"] = True
        if not me_caller:
            d["from"] = dict(pd)
        else:
            nmc = names(c, [call["caller"]])
            d["from"] = {"username": _pp(c, call, call["caller"], uid), "name": nmc.get(call["caller"]) or call["caller"],
                         "avatar": nmc.avatar(call["caller"])}
    if MOVE is not None and (dmh or not group):          # 2.5 (L9): 1:1 -> Konferenz (can_move bzw. move_block/move_hint)
        MOVE.fields(c, call, uid, d)
    return d


def add_fields(c, call, uid, d):
    """2.5 (L8): darf ich Personen ausserhalb des Chats dazuholen (POST /add mit neuen Mitgliedern)? can_add wie die
    Gruppeninfo (chat.add_right); im Seiten-Chat add_page = Titel der Seite (Hinzufuegen teilt sie, der Client fragt)."""
    ch = chat._load(c, call["chat_id"])
    can = bool(ch) and chat.add_right(c, uid, ch, chat._member(c, ch["id"], uid))[0]
    d["can_add"] = can
    if can and ch["kind"] == "page":
        r = c.execute("SELECT title FROM note WHERE id=?", (ch["note_id"],)).fetchone()
        d["add_page"] = (r[0] if r else "") or t("Unbenannt")


INVITES_MAX = 50                       # 2.5 (L7): so viele Eintraege "Nicht dabei" je Anruf-Objekt/Ereignis, Rest als Zahl
INV_ORDER = {"ringing": 0, "declined": 1, "missed": 2, "left": 3, "none": 4, "removed": 5, "old": 6}


def inv_state(st, since, now=None, rs=None):
    """2.5 (L7): Zustand einer Einladung fuer Clients -> (zustand, seit). In der Tabelle bleibt "ringing" bis zum Ende
    (dann "missed" + Mitteilung "Verpasster Anruf" wie bisher); nach aussen klingelt sie nur ring_s Sekunden ab created
    (Beginn des letzten Klingelns), danach "missed" seit created + ring_s."""
    if st != "ringing" or since is None:
        return st, since
    rs = ring_s() if rs is None else rs
    return ("ringing", since) if since + rs > (now or testclock.now()) else ("missed", since + rs)


def invites(c, call, viewer=None, legs=None, now=None):
    """2.5 (L7): Mitglieder des Chats ohne aktives Geraet im Anruf (ohne viewer) -> ([{who, name, state, since, avatar?,
    handle?, host?}], weitere). state: ringing | declined | missed | left | none | removed | old. Nur Angaben, die
    Mitglieder ohnehin sehen (Mitgliederliste); Stufe 3 bzw. foederiert: andere als Handle wie in legs/old."""
    if call["kind"] != "group" or _dmh(call):
        return None, 0
    now = now or testclock.now()
    rs = ring_s()
    legs = _legs(c, call["id"]) if legs is None else legs
    inside = {x["who"] for x in legs}
    rows = c.execute("SELECT uid, state FROM chat_member WHERE chat_id=? AND left_at IS NULL", (call["chat_id"],)).fetchall()
    silent = len(rows) > RING_SILENT                   # wie ring_group: der Start klingelt in grossen Chats nur still
    mem = [r[0] for r in rows if (r[1] or "ok") == "ok" and r[0] not in inside and r[0] != viewer]
    if not mem:
        return [], 0
    inv = {r[0]: (r[1], r[2]) for r in c.execute("SELECT who, state, created FROM chat_call_invite WHERE call_id=?", (call["id"],)).fetchall()}
    left = {r[0]: r[1] for r in c.execute("SELECT who, MAX(left_at) FROM chat_call_leg WHERE call_id=? AND state='left' GROUP BY who",
                                          (call["id"],)).fetchall()}
    nm = names(c, mem)
    fed, v3 = _fedcall(c, call), _v3(c, call)
    out = []
    for u in mem:
        st, since = inv.get(u, (None, None))
        if st == "ringing" and silent and since == call["created"]:
            st, since = None, None                     # stiller Start (grosse Gruppe): nie geklingelt
        st, since = inv_state(st, since, now, rs)
        if st == "joined":
            st, since = "left", left.get(u) or since   # war dabei, hat verlassen (bzw. Verbindung weg)
        elif st not in INV_ORDER:
            st, since = "none", None
        d = {"who": _pp(c, call, u, viewer), "state": st, "since": round(since, 3) if since else None}
        d.update(_who_label(c, u, nm))
        if nm.avatar(u):
            d["avatar"] = nm.avatar(u)                 # Profilbild wie im Chat (auch Personen anderer Server)
        if not sharing.is_remote(u):
            d["ref"] = local_ref(u)                         # 2.5 (L8): wie /api/chat/contacts (Auswahl "Person hinzufuegen")
            if fed or v3:
                d["handle"] = d["who"] if d["who"] != u else FED.FC.my_handle(c, u)
            if d["who"] != u:
                d["host"] = FED.F.SELF_HOST
        out.append(d)
    out.sort(key=lambda x: (INV_ORDER[x["state"]], (x.get("name") or "").casefold(), x["who"]))
    return out[:INVITES_MAX], max(0, len(out) - INVITES_MAX)


def emit_invites(c, call, legs=None):
    """2.5 (L7): Ereignis call.invites {call_id, chat_id, invites, invites_more, ring_s, now, rv} an die Konten DIESES Servers mit
    einem Geraet im Anruf (wer nicht dabei ist, liest das Anruf-Objekt). rv wie call.roster (erst nach dem Commit)."""
    if call["kind"] != "group" or _dmh(call) or call["state"] == "ended":
        return
    legs = _legs(c, call["id"]) if legs is None else legs
    # nur Mitglieder (wie call.roster): wer den Chat verlassen hat, behaelt seinen Endpunkt bis zum naechsten tick
    aud = set(_audience(c, call))
    to = sorted({x["who"] for x in legs if not sharing.is_remote(x["who"]) and x["who"] in aud})
    if not to:
        return
    lst, more = invites(c, call, None, legs)
    data = {"call_id": call["id"], "chat_id": call["chat_id"], "invites": lst, "invites_more": more, "ring_s": ring_s(),
            "now": round(testclock.now(), 3)}
    after = getattr(c, "after_commit", None)
    after(lambda: data.__setitem__("rv", _rv())) if after is not None else data.__setitem__("rv", _rv())
    _emit(c, to, "call.invites", data)


def _emit(c, uids, typ, data):
    chat._direct(c, uids, typ, data)


def _busy(c, uid):
    """Laeuft fuer uid gerade ein Anruf (klingelt oder Gespraech)? 2.4: auch ein Gruppenanruf, in dem uid mit einem Geraet
    ausser einem Begleitgeraet ist (Gruppenanrufe sind gegenueber eigenen Begleitgeraeten nicht exklusiv). 2.6 (Bugs-DB
    2029-2): ein eingehender, wegen Nicht stoeren zurueckgehaltener Anruf (hold 'dnd') zaehlt fuer die angerufene Person
    nicht, solange er klingelt - bei ihr klingelt nichts; angenommen (active) zaehlt er wie jeder andere (Pruefer)."""
    return bool(c.execute("SELECT 1 FROM chat_call WHERE state IN ('ringing','active') AND (kind='dm' OR callee<>'') "
                          "AND (caller=? OR (callee=? AND (hold IS DISTINCT FROM 'dnd' OR state='active'))) LIMIT 1", (uid, uid)).fetchone()) or _in_group(c, uid)


def _in_group(c, uid, cid=""):
    return bool(c.execute("SELECT 1 FROM chat_call_leg l JOIN chat_call k ON k.id=l.call_id WHERE l.who=? AND l.state='active' "
                          "AND l.role<>'companion' AND k.state<>'ended' AND k.kind='group' AND k.id<>? LIMIT 1", (uid, cid)).fetchone())


def _log(c, call, status, now, end=None, extra=None):
    """Eintrag im Chat (chat_msg kind='call'): nur Metadaten, die der Server ohnehin kennt. end: Gespraechsende fuer die
    Dauer (verlorene Verbindung: letztes Lebenszeichen statt Zeitpunkt der Erkennung). 2.4 Gruppe: group und n (Zahl der
    Personen, die dabei waren). 2.5 (L9) extra: weitere Felder (moved = Chat, in den der Anruf umgezogen ist)."""
    ch = chat._load(c, call["chat_id"])
    if not ch:
        return None
    dur = max(0, int((end or now) - call["answered"])) if call["answered"] and status == "ended" else None
    d = {"v": 1, "type": "call", "call": call["id"], "media": call["media"], "status": status, "dur": dur,
         "from": call["caller"], "to": call["callee"]}
    if _v3(c, call):                                   # 2.5: Stufe 3 - Klartext-Metadaten nur mit Handles
        d.update({k: FED.FC.my_handle(c, d[k]) if d[k] and not sharing.is_remote(d[k]) else d[k] for k in ("from", "to")})
    if call["kind"] == "group" and not _dmh(call):     # 2.5: 1:1 ueber Knoten -> Eintrag wie 1:1
        d.update(group=True, n=c.execute("SELECT COUNT(DISTINCT who) FROM chat_call_leg WHERE call_id=?", (call["id"],)).fetchone()[0])
    elif call.get("hold") in HOLD_LOG:
        # 2.6 (Bugs-DB 2375): Grund der Anruf-Weiche fuer die angerufene Person ("Verpasst (Nicht stoeren)") - die anrufende
        # Person bekommt das Feld nie (chat.api_messages entfernt es fuer den Absender: Ruhezeiten sieht niemand sonst)
        d["hold"] = call["hold"]
    d.update(extra or {})
    body = json.dumps(d, separators=(",", ":"))
    eff, mx = ch["retention_s"], chat.retention_max()
    eff = min(eff, mx) if eff and mx else (eff or mx)
    mid = secrets.token_hex(16)
    seq = c.execute("INSERT INTO chat_msg (id, chat_id, kind, sender_uid, sender_device, ts, created, expires_at, body_ct, sig, reply_to, size) "
                    "VALUES (?,?,'call',?,?,?,?,?,?,'',NULL,0) RETURNING seq",
                    (mid, ch["id"], call["caller"], call["caller_device"], int(call["created"] * 1000), now, now + eff if eff else None,
                     body)).fetchone()[0]
    c.execute("UPDATE chat SET last_seq=?, last_at=? WHERE id=?", (seq, now, ch["id"]))
    chat.revive(c, ch["id"], call["caller"])        # Anruf holt den Chat aus dem Archiv (wie eine neue Nachricht)
    chat.direct_person(c, ch, chat.members(c, ch["id"]), "chat.message", {"chat_id": ch["id"], "seq": seq, "id": mid, "sender": call["caller"],
                                                                         "kind": "call"}, call["caller"], "sender")
    return seq


def _finish(c, call, reason, now, by=None, remote=False):
    """Anruf beenden (in der Transaktion, Zeile gesperrt bzw. Zustand schon geprueft): Zustand, Chat-Eintrag, verpasst,
    Ereignis an beide. reason: hangup | declined | busy | missed | cancelled | failed | lost | timeout | gone | ended."""
    n = c.execute("UPDATE chat_call SET state='ended', reason=?, ended=? WHERE id=? AND state<>'ended'", (reason, now, call["id"])).rowcount
    if not n:
        return False
    was = call["state"]
    group = call["kind"] == "group"
    inside = {call["caller"], call["callee"]} | {x["who"] for x in _legs(c, call["id"])}     # 2.6: "im Anruf" fuer diese
    if was == "ringing":
        status = "missed" if group and not _dmh(call) else {"declined": "declined", "busy": "busy"}.get(reason, "missed")
    else:
        status = "failed" if reason == "failed" and not call.get("_connected") else "ended"
    seen = [x for x in (call.get("seen_a"), call.get("seen_b")) if x]
    _log(c, call, status, now, min(seen) if reason == "lost" and seen and not group else None)
    if group:                                          # Eingeladene, die nicht dabei waren: verpasst
        if _dmh(call) and reason == "declined":
            c.execute("UPDATE chat_call_invite SET state='declined' WHERE call_id=? AND state='ringing'", (call["id"],))
        for (u,) in c.execute("SELECT who FROM chat_call_invite WHERE call_id=? AND state='ringing'", (call["id"],)).fetchall():
            if not sharing.is_remote(u):
                missed_bell(c, u, call)                # 2.6: Anklopfen (1:1 ueber Knoten) ohne Push, Sammel-Push danach
        c.execute("UPDATE chat_call_invite SET state='missed' WHERE call_id=? AND state='ringing'", (call["id"],))
    elif status in ("missed", "busy") and not call["callee"].startswith("@"):
        missed_bell(c, call["callee"], call)
    c.execute("UPDATE chat_call_leg SET state='left', left_at=?, reason=COALESCE(reason, ?) WHERE call_id=? AND state='active'",
              (now, reason, call["id"]))
    if is_horn(call):
        horn.room_close(c, call["id"])                 # 2.5: Raum am Knoten schliessen (nach dem Commit)
    if FED is not None and not remote:
        if group:
            if call.get("lead") is None and _fedcall(c, call):
                FED.group_ended(c, call, reason)       # alle anderen Server des Chats (verwerfbar)
            elif call.get("lead") is not None and _dmh(call) and was == "ringing" and reason in ("declined", "busy"):
                FED.dm_ended(c, call, reason)          # 2.5: 1:1 ueber Knoten - Ablehnen hier beendet den Anruf dort
        elif call.get("peer_id"):
            FED.ended(c, call, reason)                 # 2.3: der anderen Instanz melden (verwerfbar)
    data = {"call_id": call["id"], "chat_id": call["chat_id"], "state": "ended", "reason": reason, "status": status, "by": by,
            **({"kind": "group"} if group else {}), **_dmf(call)}
    if _v3(c, call) and by and not sharing.is_remote(by):                            # 2.5: wer aufgelegt hat - in Stufe 3 je Empfaenger als Handle
        bus.emit_after(c, "direct_each", {"items": [(u, "call.state", dict(data, by=_pp(c, call, by, u))) for u in sorted(set(_audience(c, call)))]})
    else:
        _emit(c, _audience(c, call), "call.state", data)
    _OWN.discard(call["id"])
    changed(c, inside, done=True)                      # 2.6: status.call-Haken, Sammel-Push zum Anklopfen
    print(f"call: {call['id'][:8]} beendet ({was} -> {reason}/{status})", flush=True)
    return True


GONE_REASONS = ("notaus",)                     # Abgaenge mit eigenem Hinweis im Client (call.roster "gone")


def gone(c, cid, secs=120):
    """{geraet: grund} fuer Endpunkte, die in den letzten secs Sekunden aus einem Grund in GONE_REASONS gegangen sind."""
    rows = c.execute(f"SELECT device, reason FROM chat_call_leg WHERE call_id=? AND state='left' AND left_at>? AND reason IN "
                     f"({','.join('?' * len(GONE_REASONS))}) LIMIT 64", (cid, testclock.now() - secs, *GONE_REASONS)).fetchall()
    return {r[0]: r[1] for r in rows}


def emit_roster(c, call, legs=None, fed=True):
    """Teilnehmerliste an alle Konten dieses Servers, die zum Anruf gehoeren (call.roster), und - fuehrt dieser Server den
    Anruf - an die anderen Server (Auftrag 'roster')."""
    legs = _legs(c, call["id"]) if legs is None else legs
    if is_horn(call) and call["state"] != "ended":
        horn.sync_rooms(c, call["id"])                       # 2.6 (Bugs-DB 2455): Reserve am Knoten fuer laufende Uebernahmen
    base = {"call_id": call["id"], "chat_id": call["chat_id"], "kind": call["kind"], "media": call["media"], "state": call["state"],
            "limit": climit(c, call), "topo": call.get("topo") or "p2p", **_dmf(call),
            # Bughunt W09: Beginn des Gespraechs + Server-Uhr - die Dauer laeuft bei allen ab answered (auch beim Anrufer,
            # der ueber einen Knoten schon waehrend des Klingelns verbunden ist)
            "answered": call.get("answered"), "now": round(testclock.now(), 3)}
    can, why = _joinable(c, call, None, legs)
    data = dict(base, legs=roster(c, call, None, legs), joinable=can, join_block=why)
    g = gone(c, call["id"])
    if g:
        data["gone"] = g                                      # 2.5: warum Geraete gerade weg sind (Notaus) - Clients zeigen es
    after = getattr(c, "after_commit", None)                  # rv erst nach dem Commit (vor dem Versand, siehe _rv)
    if _v3(c, call):                                          # 2.5: Stufe 3 - je Konto eigene Liste (andere als Handle)
        items = [(u, "call.roster", dict(data, legs=roster(c, call, u, legs))) for u in sorted(set(_audience(c, call)))]

        def stamp():
            rv = _rv()
            for it in items:
                it[2]["rv"] = rv
        after(stamp) if after is not None else stamp()
        bus.emit_after(c, "direct_each", {"items": items})
    else:
        after(lambda: data.__setitem__("rv", _rv())) if after is not None else data.__setitem__("rv", _rv())
        _emit(c, _audience(c, call), "call.roster", data)
    emit_invites(c, call, legs)                               # 2.5 (L7): Beitritt/Abgang aendert auch "Nicht dabei"
    if fed and FED is not None and call.get("lead") is None and _fedcall(c, call):
        FED.roster_out(c, call, legs)


# --- Endpunkte ------------------------------------------------------------------------------------------------------
@router.get("/api/calls/config")
def api_config(request: Request):
    """Fuer Browser und Apps: an/aus, ICE-Server (mit frischen TURN-Zugangsdaten), Richtlinie, Klingeldauer."""
    uid, err = chat._me(request)
    if err:
        return err
    on = enabled()
    c = cfg()
    return chat._no_store({"enabled": on, "ice_servers": ice_servers(uid) if on else [], "relay_only": bool(c.get("relay_only")) and has_turn(),
                           "turn": has_turn(), "stun": bool(urls(c.get("stun"), ("stun", "stuns"))[0]), "ring_s": ring_s(),
                           "alive_s": 15, "max_s": MAX_S, "format": "saga-call/v1",
                           # 2.4: Body-Fassung, Server-Faehigkeiten und Grenzen (E4/E5: Endpunkte je Anruf im Mesh)
                           "body_v": 3, "features": features(), **({"e2e": "saga-horn/v1", "horn_ready": _horn_ready(), "horn_ready_ws": _horn_ready(ws=True),
                                                                                   "horn_ready_frames": _horn_ready("frames"), "horn_dm": horn_dm_on(),
                                                                                   "horn_dm_fed": FED is not None} if horn_on() else {}),
                           "limits": {"endpoints_video": limit("video"), "endpoints_audio": limit("audio"), "signals_max": SIGNALS_MAX,
                                      "signals_per_min": SIG_PER_MIN, "signals_hard": SIGNALS_HARD, "sig_rate": SIG_RATE,
                                      "sig_burst": SIG_BURST, "sig_burst_peer": SIG_BURST_PEER, "sig_fill": SIG_FILL,
                                      "sig_fill_peer": SIG_FILL_PEER, "sig_token_b": SIG_TOKEN_B, "sig_req_rate": SIG_REQ_RATE,
                                      "sealed_max": SEALED_MAX, "caps_max": CAPS_MAX, "ring_silent": RING_SILENT, "handover_s": HANDOVER_S,
                                      **(_horn_limits() if horn_on() else {})}})


def _horn_ready(ws=False):
    """2.5 P5: ist gerade ein Knoten bereit? Sonst gilt fuer neue Gruppenanrufe die Mesh-Grenze (Hinweis vor dem Start).
    ws (2.5 A3, S10): fuer Geraete mit Medien-Tunnel (caps "ws", z. B. die Mac-Huelle) zaehlen auch Knoten im Tunnel-Betrieb; ws = "frames"
    (2.5 B2, S12.5): ebenso fuer Browser mit dem Rahmen-Weg (Knoten mit frames)."""
    with _db() as c:
        return horn.any_ready(c, ws=ws)


def _horn_limits():
    """2.5: Grenzen ueber Knoten nach Weg (endpoints_video/_audio bleiben die Mesh-Grenzen fuer 2.4-Clients)."""
    v, a = horn.limits(None)
    vu, au = horn.limits(None, udp=True)
    return {"horn": {"video_tcp": v, "audio_tcp": a, "video_udp": vu, "audio_udp": au}}


@router.put("/api/calls/caps")
async def api_caps(request: Request):
    """2.4: Faehigkeiten dieses Geraets melden {device, caps} (nur Hinweis: zu Gruppenanrufen eingeladen wird, wer ein Geraet
    mit "multi" hat; aeltere Apps melden nichts und sehen nur den Eintrag im Chat)."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    dev = str(b.get("device") or "")
    with _db() as c:
        with c:
            if not _my_device(c, uid, dev):
                return _bad(t("Dieses Gerät ist für Chats nicht (mehr) angemeldet."), 403)
            caps = caps_in(b.get("caps"))
            late = note_caps(c, uid, dev, caps)
            now = testclock.now()                          # 2.5 Grundsatz Y: Lebenszeichen (30-Tage-Regel, dm_peer_check)
            c.execute("UPDATE chat_device SET last_seen=? WHERE id=? AND uid=? AND COALESCE(last_seen, 0)<?", (now, dev, uid, now - 60))
        # Bugs-DB 2174: Einladung 'old' wegen spaeter Meldung -> klingeln. Bugs-DB 2185: auch bei unveraenderter Meldung eines
        # anruffaehigen Geraets (ging ein frueherer Versuch schief, holt die naechste Meldung das Klingeln nach - doppelt
        # klingelt nichts, ring_late hebt nur 'old'); ein Fehler dabei kostet die schon gespeicherte Meldung nicht (kein 500).
        if late or any(_has(caps, x) for x in ("multi", "horn", "horn_ring")):
            try:
                with c:                                # Bugs-DB 2179: eigene Transaktion, chat_device schon freigegeben
                    ring_late(c, uid)
            except Exception as e:                     # noqa: BLE001 - Meldung ist gespeichert, naechste versucht es erneut
                msg = (str(e).splitlines() or [""])[0][:120]   # nur die erste Zeile: DETAIL von Postgres kann Werte (Konten) nennen
                print(f"call: Nachklingeln nach Faehigkeiten-Meldung fehlgeschlagen ({type(e).__name__}: {msg})", flush=True)
    return chat._no_store({"ok": True})


@router.get("/api/calls/active")
def api_active(request: Request):
    """Laufende/klingelnde Anrufe der Person (nach dem Laden einer Seite, App aus dem Hintergrund). 2.4: auch Gruppenanrufe
    in Chats der Person und Anrufe, in denen ein anderes eigenes Geraet ist (Banner "Anruf laeuft auf …")."""
    uid, err = _me(request)
    if err:
        return err
    with _db() as c:
        rows = [_row(r) for r in c.execute(
            f"SELECT {C_COLS} FROM chat_call k WHERE state IN ('ringing','active') AND (caller=? OR callee=? OR (kind='group' AND EXISTS "
            "(SELECT 1 FROM chat_member m WHERE m.chat_id=k.chat_id AND m.uid=? AND m.left_at IS NULL AND m.state='ok'))) "
            "ORDER BY created DESC LIMIT 8", (uid, uid, uid)).fetchall()]
        now = testclock.now()
        rows = [r for r in rows if not (r["state"] == "ringing" and r["kind"] == "dm" and r["created"] + ring_s() < now)]
        # 2.6 (Bugs-DB 2029-2): wegen Nicht stoeren zurueckgehaltene Anrufe fehlen hier fuer die angerufene Person - aeltere
        # Apps klingelten sonst beim Laden (neuere erfahren davon ueber call.quiet bzw. GET /api/calls/{id}, quiet: true)
        rows = [r for r in rows if not (r.get("hold") == "dnd" and r["callee"] == uid and r["state"] == "ringing")]
        nm = names(c, [r["caller"] for r in rows] + [r["callee"] for r in rows])
        return chat._no_store({"calls": [_dict(c, r, uid, nm) for r in rows]})


@router.post("/api/calls")
async def api_call(request: Request):
    """Anrufen: {id, chat_id, media:'audio'|'video', device, signals:{geraet_des_gegenuebers: versiegeltes Angebot}}.
    signals muss GENAU die aktiven Chat-Geraete des Gegenuebers abdecken - sonst 409 mit {devices}.
    2.4: In Gruppen-, freien und Seiten-Chats startet das einen Gruppenanruf (kind 'group', ohne signals): die anrufende
    Person ist zuerst allein, alle anderen Mitglieder klingeln (call.invite) und treten mit POST /join bei."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request)
    if b is None:
        return _bad(t("ungültige Anfrage"))
    cid, media, dev = str(b.get("id") or ""), b.get("media"), str(b.get("device") or "")
    clientos.note_call(dev, request)                  # 2.5 Netz-Karte: nur Grobklasse des Geraets (im Speicher)
    try:
        chat_id = int(b.get("chat_id") or 0)
    except (TypeError, ValueError):
        chat_id = 0
    if not _HEX32.fullmatch(cid) or media not in MEDIA or not chat_id:
        return _bad(t("ungültige Angabe"))
    now = testclock.now()
    caps = caps_in(b.get("caps"))
    if FED is not None and horn_on() and _has(caps, "horn"):
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(FED.horn_prefetch, chat_id)   # 2.5 P10: Knoten der anderen Server (vor der Transaktion)
    with _db() as c, c:
        ch, m, mem, err = chat._chat_for(c, uid, chat_id, do_sync=False)
        if err:
            return err
        if ch["kind"] != "dm":                             # 2.4 E5: Gruppenanruf
            gr = _group_start(c, uid, ch, m, cid, media, dev, caps, now, _dev_class(b))
            if gr is not None:
                return gr
            fed = ("group", ch)
        elif b.get("via") == "horn" and not horn_dm_on() and not (chat.is_fed(ch) and horn_on()):
            return _fallback("off")
        elif b.get("via") == "horn" and chat.is_fed(ch):   # 2.5: 1:1 ueber Knoten mit einem anderen Server (Auftrag dmhorn)
            # Horn-Fix: auch ohne calls.horn_all hier - besteht der andere Server auf Knoten, fuehrt er (dm_horn_route)
            if FED is None:
                return _fallback("fed")
            if not _my_device(c, uid, dev):
                return _bad(t("Dieses Gerät ist für Chats nicht (mehr) angemeldet."), 403)
            note_caps(c, uid, dev, caps)
            fed = ("dmhorn", ch)
        elif chat.is_fed(ch):                              # 2.3: Gegenueber auf einem anderen Server
            if FED is None:
                return _bad(t("Diese Person ist nicht erreichbar."), 404)
            if not _my_device(c, uid, dev):
                return _bad(t("Dieses Gerät ist für Chats nicht (mehr) angemeldet."), 403)
            sig = _sealed_map(b.get("signals"))
            if sig is None:
                return _bad(t("ungültige Angabe"))
            note_caps(c, uid, dev, caps)
            fed = (ch, sig)
        else:
            fed = None
    from starlette.concurrency import run_in_threadpool
    if fed is not None and fed[0] == "group":
        return await run_in_threadpool(FED.group_start, uid, fed[1], cid, media, dev, caps)
    if fed is not None and fed[0] == "dmhorn":
        return await run_in_threadpool(FED.dm_horn_route, uid, fed[1], cid, media, dev, caps, _dev_class(b))
    if fed is not None:
        return await run_in_threadpool(FED.start, uid, fed[0], cid, media, dev, fed[1], caps)
    with _db() as c, c:
        ch, m, mem, err = chat._chat_for(c, uid, chat_id, do_sync=False)
        if err:
            return err
        if not _my_device(c, uid, dev):
            return _bad(t("Dieses Gerät ist für Chats nicht (mehr) angemeldet."), 403)
        a, _, z = (ch["dm_key"] or "").partition("|")
        peer = z if a == uid else a
        if peer not in mem or not chat.may_contact(c, uid, peer):
            return _bad(t("Diese Person ist nicht erreichbar."), 404)
        if b.get("via") == "horn":                         # 2.5: 1:1 ueber einen Knoten (calls.horn_all)
            return _dm_horn_start(c, uid, ch, peer, cid, media, dev, caps, now, _dev_class(b))
        devs = _active_devices(c, peer)
        if not devs:
            return _bad(t("{name} hat Chats noch auf keinem Gerät eingerichtet – Anrufe gehen erst danach.",
                          name=names(c, [peer]).get(peer) or _pp(c, {"chat_id": ch["id"]}, peer, uid)), 409)
        sig = _sealed_map(b.get("signals"))
        if sig is None:
            return _bad(t("ungültige Angabe"))
        if set(sig) != devs:
            v3c = chat.is_v3(ch)                           # 2.5: Stufe 3 - Geraete aus den Schluesseln v2 (ohne Anmeldenamen)
            keys = FED.FC.local_entry(c, FED.FC.my_handle(c, peer)) if v3c else chat._keys(c, [peer]).get(peer)
            return chat._no_store({"error": t("Die Geräte des Gegenübers haben sich geändert – bitte erneut anrufen."),
                                   "devices": [d for d in (keys or {}).get("devices", []) if not d["revoked"]]}, 409)
        if c.execute("SELECT 1 FROM chat_call WHERE id=?", (cid,)).fetchone():
            return _bad(t("Diesen Anruf gibt es schon."), 409)
        inc = c.execute("SELECT id FROM chat_call WHERE state='ringing' AND caller=? AND callee=? LIMIT 1", (peer, uid)).fetchone()
        if inc:                                            # Rueckruf, waehrend der Anruf des Gegenuebers noch klingelt
            return chat._no_store({"error": t("{name} ruft dich gerade an – nimm den Anruf an.",
                                                     name=names(c, [peer]).get(peer) or _pp(c, {"chat_id": ch["id"]}, peer, uid)),
                                   "incoming": inc[0]}, 409)
        if _busy(c, uid):
            return _bad(t("Du telefonierst gerade schon."), 409)
        if not rate_call(uid, peer, direct=True):        # Bugs-DB 2356: je Anrufversuch einmal
            return _bad(t("Zu viele Anrufe in kurzer Zeit – bitte kurz warten."), 429)
        # 2.4: v=3 (Raum: weitere Geraete koennen beitreten), wenn das anrufende Geraet "multi" meldet - sonst 1:1 wie 2.3
        c.execute("INSERT INTO chat_call (id, chat_id, caller, callee, caller_device, media, state, created, seen_a, caps_a, v) "
                  "VALUES (?,?,?,?,?,?,'ringing',?,?,?,?)", (cid, ch["id"], uid, peer, dev, media, now, now, caps, 3 if _has(caps, "multi") else 1))
        _leg_put(c, cid, dev, uid, "member", None, caps, name=_dev_name(c, dev), now=now)
        note_caps(c, uid, dev, caps)
        _OWN.add(cid)
        call = _load(c, cid)
        g = ring_gate(c, peer, uid, cid, "dm", now)       # 2.6 (Bugs-DB 2029-2): klingeln, still, anklopfen oder besetzt
        set_hold(c, call, g)
        if g.route == "busy":
            _finish(c, call, "busy", now)
            return busy_body(c, call, peer, uid, g)
        c.executemany("INSERT INTO chat_call_signal (call_id, from_device, to_device, sealed, created) VALUES (?,?,?,?,?)",
                      [(cid, dev, k, v, now) for k, v in sorted(sig.items())])
        c.execute("UPDATE chat_call SET nsig=? WHERE id=?", (len(sig), cid))
        nm = names(c, [uid])
        frm = {"username": uid, "name": nm.get(uid) or uid, "avatar": nm.avatar(uid)}
        if _v3(c, call):                               # 2.5: Stufe 3 - anrufende Person als Handle (saga-call/v2)
            frm.update(username=FED.FC.my_handle(c, uid), handle=FED.FC.my_handle(c, uid), host=FED.F.SELF_HOST)
        if g.route == "silent":                        # Nicht stoeren: angelegt, nur call.quiet an die eigenen Geraete
            quiet(c, call, peer, g, frm)
        else:
            _emit(c, [peer], "call.ring", {"call_id": cid, "chat_id": ch["id"], "media": media, "from_device": dev, "ring_s": ring_s(),
                                           "from": frm, **({"v": 2} if _v3(c, call) else {}), **({"waiting": True} if g.route == "knock" else {})})
        # Handy/Desktop: Art "call" (hohe Prioritaet, kurze Lebensdauer) - nie Inhalt; ohne Namen, wenn so eingestellt.
        # 2.6: nur, wenn es wirklich klingelt (nicht still, nicht beim Anklopfen)
        if g.route == "ring" and not chat.CP.muted_now(c, ch["id"], peer):     # 2.5: Stummschalten mit Dauer (saga.chat_prefs)
            bus.fire("push.send", c, uid=peer, kind="call", actor=uid, data={"chat": ch["id"], "call": cid})
        changed(c, [uid])
        print(f"call: {cid[:8]} {'klingelt' if g.route == 'ring' else 'klopft an' if g.route == 'knock' else 'still'} "
              f"({media}, Chat {ch['id']}, {len(sig)} Geraet(e))", flush=True)
        return chat._no_store({"ok": True, "call": _dict(c, call, uid)})


def _fallback(why, busy=False):
    """2.5: 1:1 ueber Knoten geht nicht - nichts angelegt, der Client ruft mit derselben id direkt an. 2.6 (Bugs-DB 2427)
    busy: bei "node" sind Knoten erreichbar, aber ausgelastet (horn.busy) - busy: true und eigener Text wie beim
    Beitreten (join_block node); Clients pruefen fallback vor busy (busy allein heisst beim Start "besetzt")."""
    if why == "node" and busy:
        return chat._no_store({"error": t("Anruf-Knoten ausgelastet – direkt verbunden"), "fallback": "direct",
                               "horn_block": why, "busy": True}, 409)
    msg = {"off": t("Anrufe über Knoten sind auf diesem Server nicht eingeschaltet."),
           "caps": t("Dieses Gerät kann keine Anrufe über Knoten."),
           "node": t("Gerade ist kein Knoten bereit."),
           "peer": t("Das Gegenüber hat kein Gerät, das Anrufe über Knoten kann."),
           "fed": t("Anrufe mit anderen Servern laufen direkt."),
           "reach": t("Gerade ist kein Knoten bereit."),
           "none": t("Das Gegenüber hat kein Gerät, das Anrufe über Knoten kann."),
           "web": t("Das Gegenüber hat kein Gerät, das Anrufe über Knoten kann."),
           "old": t("Gegenstelle veraltet – direkt verbunden")}.get(why, "")
    return chat._no_store({"error": msg, "fallback": "direct", "horn_block": why}, 409)


def _dm_horn_start(c, uid, ch, peer, cid, media, dev, caps, now, dev_class="desktop"):
    """2.5: POST /api/calls {via: "horn"} im lokalen Direkt-Chat -> Raum-Anruf ueber einen Knoten (kind 'group', topo
    'horn', callee = Gegenueber) oder 409 fallback (nichts angelegt)."""
    if not (_has(caps, "horn") and _has(caps, "multi")):
        return _fallback("caps")
    if not horn.any_ready(c, ws=horn.caps_reach(caps)):
        # Grundsatz Y: bereite Knoten gibt es, nur nicht fuer dieses Geraet (Tunnel-Knoten, Browser ohne "frames" bzw. App
        # ohne "ws") - kein Ausfall, also ohne Hinweis direkt ("reach"); sonst kein Knoten bereit ("node", mit Hinweis)
        if horn.any_ready(c, ws="ws"):
            return _fallback("reach")
        return _fallback("node", horn.busy(c, ws=horn.caps_reach(caps)))     # Bugs-DB 2427: ausgelastet statt weg
    why, node = dm_peer_check(c, peer, caps, now)      # Grundsatz Y: jedes aktive Geraet des Gegenuebers muss es koennen
    if why:
        return _fallback(why, why == "node" and horn.busy(c, ws=horn.caps_reach(caps)))
    if c.execute("SELECT 1 FROM chat_call WHERE id=?", (cid,)).fetchone():
        return _bad(t("Diesen Anruf gibt es schon."), 409)
    inc = c.execute("SELECT id FROM chat_call WHERE state='ringing' AND caller=? AND callee=? LIMIT 1", (peer, uid)).fetchone()
    if inc:
        return chat._no_store({"error": t("{name} ruft dich gerade an – nimm den Anruf an.",
                                          name=names(c, [peer]).get(peer) or _pp(c, {"chat_id": ch["id"]}, peer, uid)), "incoming": inc[0]}, 409)
    if _busy(c, uid):
        return _bad(t("Du telefonierst gerade schon."), 409)
    if not rate_call(uid, peer):
        return _bad(t("Zu viele Anrufe in kurzer Zeit – bitte kurz warten."), 429)
    note_caps(c, uid, dev, caps)
    g = ring_gate(c, peer, uid, cid, "dmh", now)       # 2.6 (Bugs-DB 2029-2)
    call = group_create(c, ch, cid, media, uid, dev, caps, now, name=_dev_name(c, dev), dm_peer=peer, ring=g.route != "busy", node=node,
                        gate=g)
    if g.route == "busy":
        _finish(c, call, "busy", now)
        return busy_body(c, call, peer, uid, g)
    d = _dict(c, call, uid)
    d["horn"] = horn_block(c, call, dev, "member", dev_class)
    return chat._no_store({"ok": True, "call": d})


def _group_start(c, uid, ch, m, cid, media, dev, caps, now, dev_class="desktop"):
    """POST /api/calls in einem Gruppen-/freien/Seiten-Chat. -> Antwort, oder None (foederierter Chat mit fremdem Heim:
    das Heim fuehrt den Anruf, FED.group_start nach der Transaktion)."""
    if not _my_device(c, uid, dev):
        return _bad(t("Dieses Gerät ist für Chats nicht (mehr) angemeldet."), 403)
    if (m.get("state") or "ok") != "ok":
        return _bad(t("Anrufe gehen erst, wenn du die Unterhaltung angenommen hast."), 409)
    if not _has(caps, "multi"):
        return _bad(t("Gruppenanrufe brauchen Saga 2.4 auf diesem Gerät."), 409)
    note_caps(c, uid, dev, caps)
    if chat.is_fed(ch):
        why = FED.group_block(c, ch)
        if why:
            return _bad(why, 409)
    run = c.execute("SELECT id FROM chat_call WHERE chat_id=? AND kind='group' AND state<>'ended' LIMIT 1", (ch["id"],)).fetchone()
    if run:
        return chat._no_store({"error": t("In diesem Chat läuft schon ein Anruf – tritt ihm bei."), "running": run[0]}, 409)
    if c.execute("SELECT 1 FROM chat_call WHERE id=?", (cid,)).fetchone():
        return _bad(t("Diesen Anruf gibt es schon."), 409)
    if _busy(c, uid):
        return _bad(t("Du telefonierst gerade schon."), 409)
    if not _rate("call", uid, CALL_RATE) or not _rate("call-h", uid, CALL_RATE_H, 3600):
        return _bad(t("Zu viele Anrufe in kurzer Zeit – bitte kurz warten."), 429)
    if chat.is_fed(ch) and ch["home_peer"] is not None:
        return None                                    # Heim auf einem anderen Server
    call = group_create(c, ch, cid, media, uid, dev, caps, now, name=_dev_name(c, dev))
    d = _dict(c, call, uid)
    if is_horn(call):
        d["horn"] = horn_block(c, call, dev, "member", dev_class)
    return chat._no_store({"ok": True, "call": d})


def group_create(c, ch, cid, media, starter, dev, caps, now, peer_id=None, name="", lead=None, dm_peer=None, ring=True, node=None,
                 gate=None):
    """Gruppenanruf anlegen (dieser Server fuehrt ihn, bzw. lead = fuehrender Server bei einer Kopie): Endpunkt der
    anrufenden Person, Einladungen (wer kein Geraet mit "multi" hat: 'old', "braucht Saga 2.4"), Klingeln hier, Liste an
    alle. -> Anruf. 2.5: ueber einen Knoten (topo 'horn'), wenn horn_wanted - der Endpunkt der anrufenden Person kommt auf
    den besten bereiten Knoten (bzw. node: im 1:1 der erste, den alle Geraete des Gegenuebers erreichen, dm_peer_check),
    Einladungen nur an Personen mit einem Geraet, das "horn" bzw. "horn_ring" kann (sonst 'old').
    2.6 (Bugs-DB 2029-2): gate = Entscheidung der Weiche fuer das Gegenueber eines 1:1 ueber Knoten (ring_gate "dmh", hold
    in chat_call.hold); in Gruppen entscheidet ring_group je Mitglied."""
    why = []
    hn = lead is None and (dm_peer is not None or horn_wanted(c, ch, media, caps, why, starter))   # 2.5: 1:1 ueber Knoten (geprueft)
    if not hn or peer_id is not None:
        node = None
    elif node is None:
        node = horn.ready_nodes(c, ws=horn.caps_reach(caps))[0]
    c.execute("INSERT INTO chat_call (id, chat_id, caller, callee, caller_device, media, state, created, seen_a, seen_b, caps_a, kind, v, topo, "
              "lead, peer_id, hold) VALUES (?,?,?,?,?,?,'ringing',?,?,?,?,'group',3,?,?,?,?) ON CONFLICT (id) DO NOTHING",
              (cid, ch["id"], starter, dm_peer or "", dev, media, now, now, now, caps, "horn" if hn else "mesh", lead, lead,
               gate.hold if gate is not None and dm_peer else None))
    _leg_put(c, cid, dev, starter, "member", peer_id, caps, name=name, now=now)
    if why and FED is not None:
        if len(FED.HORN_MESH) > 5000:
            FED.HORN_MESH.clear()
        FED.HORN_MESH[cid] = why[0]                    # P10: Fall c - Hinweis an alle (call.horn_mesh)
    if node:
        horn.set_leg_node(c, cid, dev, node["id"])     # 2263-4: haelt die Grenze nach dem Startknoten fest (lim), 2447: oeffnet den Raum
    _OWN.add(cid)
    call = _load(c, cid)
    rung = []
    for u in chat.members(c, ch["id"]):
        if u == starter:
            continue
        if sharing.is_remote(u):
            st = "ringing"                             # Server der Person meldet zurueck, wer 2.4 braucht (Auftrag roster)
        else:
            mm = chat._member(c, ch["id"], u)
            if (mm or {}).get("state", "ok") != "ok":
                continue                               # Nachrichtenanfrage: klingelt nie
            st = "ringing" if (_can_horn(c, u) if hn else _can_multi(c, u)) else "old"
            if st == "ringing" and ring:
                rung.append(u)
        c.execute("INSERT INTO chat_call_invite (call_id, who, state, created) VALUES (?,?,?,?) ON CONFLICT (call_id, who) DO NOTHING",
                  (cid, u, st, now))
    ring_group(c, call, rung, gate=gate if dm_peer else None)
    emit_roster(c, call)
    changed(c, [starter])
    print(f"call: {cid[:8]} {'1:1 ueber Knoten' if dm_peer else 'Gruppenanruf'} ({media}, Chat {ch['id']}, {len(rung)} klingeln hier{', Knoten ' + node['name'] if node else ''}"
          f"{', ueber Knoten' if hn and not node else ''})", flush=True)
    return call


def ring_group(c, call, uids, loud=False, gate=None):
    """Gruppenanruf klingeln lassen (call.invite + Mitteilung Art "call.group"); in grossen Chats nur still (kein Push).
    2.5 (L7) loud: gezieltes (erneutes) Klingeln per /invite klingelt auch in grossen Chats (silent false, Push).
    2.6 (Bugs-DB 2029-2): je Person die Weiche (ring_gate "group": Nicht stoeren -> stille Einladung mit quiet, kein Push);
    gate: schon entschiedene Weiche des Gegenuebers eines 1:1 ueber Knoten ("dmh": still -> nur call.quiet, Anklopfen ->
    call.invite mit waiting:true, beides ohne Push)."""
    if not uids:
        return
    n = len(chat.members(c, call["chat_id"]))
    silent = n > RING_SILENT and not loud
    st = call["caller"]
    frm = _frm(c, call)
    ch = chat._load(c, call["chat_id"])
    frm["chat"] = chat._name(c, uids[0], ch, chat.members(c, ch["id"]), names(c, chat.members(c, ch["id"]))) if ch else None
    for u in uids:
        g = gate if gate is not None else ring_gate(c, u, st, call["id"], "group")     # jetzt (auch spaeteres Klingeln)
        if g.route == "busy":
            continue
        if g.route == "silent" and _dmh(call):
            if u == call.get("callee"):
                set_hold(c, call, g)                   # auch beim spaeten Klingeln (ring_late): Wiederholungsanruf zaehlt
            quiet(c, call, u, g, {k: v for k, v in frm.items() if k != "chat"})
            continue
        _emit(c, [u], "call.invite", {"call_id": call["id"], "chat_id": call["chat_id"], "kind": "group", "media": call["media"],
                                      "from": frm, "from_device": call["caller_device"], "ring_s": ring_s(),
                                      "silent": silent or g.route == "silent", "members": n, **_dmf(call),
                                      **({"quiet": True} if g.route == "silent" else {}), **({"waiting": True} if g.route == "knock" else {})})
        if silent or g.route != "ring":
            continue
        if not chat.CP.muted_now(c, call["chat_id"], u):
            # actor auch bei fremden Anrufenden (wie 1:1 in fed_calls): die Mitteilung nennt den Namen (caller fuer CallKit)
            bus.fire("push.send", c, uid=u, kind="call.group", actor=st, data={"chat": call["chat_id"], "call": call["id"]})


def _busy_other(c, uid, cid):
    """Ist uid gerade besetzt (klingelt oder Gespraech, ohne den Anruf cid)? Wie _busy. "Im Anruf" (nur angenommen): _talking."""
    return bool(c.execute("SELECT 1 FROM chat_call WHERE state IN ('ringing','active') AND (kind='dm' OR callee<>'') "
                          "AND (caller=? OR (callee=? AND (hold IS DISTINCT FROM 'dnd' OR state='active'))) AND id<>? LIMIT 1",
                          (uid, uid, cid)).fetchone()) or _in_group(c, uid, cid)


# --- 2.6 (Bugs-DB 2029-2): Anruf-Weiche -----------------------------------------------------------------------------
Gate = namedtuple("Gate", "route hold why")
"""route: ring (wie bisher: klingeln + Push) | silent (Nicht stoeren: angelegt, kein Klingeln, kein Push, call.quiet an die
eigenen Geraete) | knock (Anklopfen: call.ring/call.invite mit waiting:true, kein Push) | busy (sofort besetzt).
hold: Wert fuer chat_call.hold (None | dnd | knock | again). why: Grund aus reachability() bzw. caps | again | remote."""
GATE_KINDS = ("dm", "dmh", "group")


def ring_gate(c, callee, caller, cid, kind, now=None):
    """EINZIGE Entscheidungsstelle, ob und wie ein Anruf bei callee klingelt (1:1 direkt "dm", 1:1 ueber Knoten "dmh",
    Einladung in einen Gruppenanruf "group"; lokal und ueber Servergrenzen). Die Entscheidung trifft
    user_status.reachability(c, callee, caller, "call", now, call=cid) - der Anruf selbst zaehlt weder als "im Anruf" noch
    als frueherer Anruf. Uhr (Bugs-DB 2029, eine Uhr): testclock.now() wie die Push-Weiche und user_status (im Betrieb
    time.time()); die Aufrufer geben now = chat_call.created des Anrufs mit, das ebenfalls aus testclock.now() stammt -
    dieselbe Uhr wie die frueheren Anrufe, die reachability fuer den Wiederholungsanruf (chat_call.hold='dnd') liest.
    - Nicht stoeren / Ruhezeit (route hold): silent, hold 'dnd' (Gruppe: stille Einladung).
    - Gruppe sonst: klingeln wie bisher (Gruppenanrufe sind nicht exklusiv).
    - 1:1 im Anruf (route knock, bzw. Ausnahme/Wiederholung waehrend Nicht stoeren, die gerade telefoniert): Anklopfen nur,
      wenn alle aktiven Geraete "waiting1" melden, sonst besetzt wie bisher; "Nicht nerven": je Anrufer ein Klopfen je
      Gespraech, jeder weitere Versuch sofort besetzt (hold 'again').
    - route busy (Einstellung in_call: busy): besetzt wie bisher."""
    if kind not in GATE_KINDS:
        raise ValueError(f"calls: unbekannte Art {kind!r}")
    if not callee or sharing.is_remote(callee):
        return Gate("ring", None, "remote")              # Personen anderer Server entscheidet deren Server
    now = testclock.now() if now is None else now
    r = user_status.reachability(c, callee, caller, "call", now, call=cid)
    if r.route == "hold":
        return Gate("silent", "dnd", r.why)
    if kind == "group":
        return Gate("ring", None, r.why)
    if r.route == "busy":
        return Gate("busy", None, r.why)
    if r.route == "normal":
        if not _busy_other(c, callee, cid):
            return Gate("ring", None, r.why)
        if not _talking(c, callee, cid):
            return Gate("busy", None, "ringing")         # es klingelt gerade (ein- oder ausgehend): besetzt wie bisher
        # Ausnahme bzw. Wiederholungsanruf waehrend Nicht stoeren - die Person telefoniert aber: wie "im Anruf"
        if user_status.call_prefs(c, callee).get("in_call") == "busy":
            return Gate("busy", None, r.why)
    if not _can_wait(c, callee, now):
        return Gate("busy", None, "caps")                # ein aktives Geraet kann kein Anklopfen: besetzt wie bisher
    if _knocked(c, callee, caller, cid):
        return Gate("busy", "again", "again")            # "Nicht nerven": schon einmal angeklopft in diesem Gespraech
    return Gate("knock", "knock", r.why)


def _talking(c, uid, cid=""):
    """Spricht uid gerade (angenommener Anruf ohne cid: 1:1 aktiv bzw. eigenes Geraet - kein Begleitgeraet - in einem
    laufenden Gruppenanruf)? Haken user_status.IN_CALL: "im Anruf" fuer reachability (Anklopfen) und die Anzeige bei
    anderen. Klingelnde Anrufe zaehlen hier nicht (anders als _busy_other: besetzt)."""
    return bool(c.execute("SELECT 1 FROM chat_call WHERE state='active' AND (kind='dm' OR callee<>'') AND (caller=? OR callee=?) "
                          "AND id<>? LIMIT 1", (uid, uid, cid)).fetchone()) or bool(c.execute(
        "SELECT 1 FROM chat_call_leg l JOIN chat_call k ON k.id=l.call_id WHERE l.who=? AND l.state='active' AND l.role<>'companion' "
        "AND k.state='active' AND k.kind='group' AND k.id<>? LIMIT 1", (uid, cid)).fetchone())


def talk_block(c, uid, call):
    """2.6 (Bugs-DB 2376): Annehmen (POST /answer, 1:1 ueber Knoten POST /join), waehrend uid schon spricht (_talking: ein
    anderes Gespraech, z. B. auf einem anderen Geraet oder in einem anderen Tab) -> 409 {busy, in_call}, der Anruf klingelt
    weiter (Ablehnen bleibt moeglich). Wie "Beenden und annehmen" im Web und in den Apps: erst das laufende Gespraech mit
    bestaetigtem Ende auflegen, dann annehmen - es laufen nie zwei Gespraeche parallel. Sonst None."""
    if not _talking(c, uid, call["id"]):
        return None
    msg = t("Du telefonierst gerade schon – beende zuerst das laufende Gespräch, dann kannst du annehmen.")
    return chat._no_store({"ok": False, "busy": True, "in_call": True, "error": msg, "call": _dict(c, call, uid)}, 409)


def _can_wait(c, uid, now=None):
    """Melden ALLE aktiven Chat-Geraete von uid "waiting1" (PUT /api/calls/caps)? Aktiv wie dm_peer_check (Lebenszeichen
    in 30 Tagen; nur alte Geraete: dann alle). Ohne Geraet: nein."""
    now = testclock.now() if now is None else now
    rows = c.execute("SELECT caps, COALESCE(last_seen, created) FROM chat_device WHERE uid=? AND revoked_at IS NULL", (uid,)).fetchall()
    act = [r for r in rows if (r[1] or 0) > now - DM_ACTIVE_S] or rows
    return bool(act) and all(_has(r[0], FEATURE_WAIT) for r in act)


def _talk_since(c, uid, cid=""):
    """Seit wann telefoniert uid (laufendes Gespraech, ohne den Anruf cid)? -> Zeit oder None."""
    a = c.execute("SELECT MIN(COALESCE(answered, created)) FROM chat_call WHERE state IN ('ringing','active') AND (kind='dm' OR callee<>'') "
                  "AND (caller=? OR (callee=? AND (hold IS DISTINCT FROM 'dnd' OR state='active'))) AND id<>?", (uid, uid, cid)).fetchone()[0]
    b = c.execute("SELECT MIN(l.joined) FROM chat_call_leg l JOIN chat_call k ON k.id=l.call_id WHERE l.who=? AND l.state='active' "
                  "AND l.role<>'companion' AND k.state<>'ended' AND k.kind='group' AND k.id<>?", (uid, cid)).fetchone()[0]
    return min([x for x in (a, b) if x is not None], default=None)


def _knocked(c, callee, caller, cid):
    """Hat caller in diesem Gespraech von callee schon angeklopft (bzw. war danach besetzt)? Aus chat_call.hold und - fuer
    lange Gespraeche (beendete Anrufe verschwinden nach KEEP_S) - der Glocke (call.missed mit hold)."""
    since = _talk_since(c, callee, cid)
    if since is None or not caller:
        return False
    if c.execute("SELECT 1 FROM chat_call WHERE callee=? AND caller=? AND hold IN ('knock','again') AND created>=? AND id<>? LIMIT 1",
                 (callee, caller, since, cid)).fetchone():
        return True
    return any((json.loads(r[0] or "{}") or {}).get("hold") in ("knock", "again") for r in c.execute(
        "SELECT data FROM notification WHERE uid=? AND kind='call.missed' AND actor_uid=? AND created>=? ORDER BY id DESC LIMIT 20",
        (callee, caller, since)).fetchall())


def _frm(c, call):
    """Anrufende Person fuer call.invite/call.quiet: {username, name, avatar, handle?, host?} (Stufe 3/foederiert als Handle)."""
    st = call["caller"]
    nm = names(c, [st])
    frm = {"username": st, "name": nm.get(st) or st, "avatar": nm.avatar(st)}
    if sharing.is_remote(st) and FED is not None:
        frm.update(handle=FED.FC.handle_of(st), name=FED.FC.label_of(c, st)["name"])
    elif _v3(c, call):                                 # 2.5: Format v2 - als Handle
        frm.update(username=FED.FC.my_handle(c, st), handle=FED.FC.my_handle(c, st), host=FED.F.SELF_HOST)
    return frm


def set_hold(c, call, g):
    """chat_call.hold aus der Weiche merken (Anruf-Zeile schon angelegt)."""
    if g.hold and call.get("hold") != g.hold:
        c.execute("UPDATE chat_call SET hold=? WHERE id=?", (g.hold, call["id"]))
        call["hold"] = g.hold


def quiet(c, call, uid, g, frm=None):
    """Zurueckgehaltener Anruf (Nicht stoeren): Ereignis call.quiet NUR an die eigenen Geraete der angerufenen Person - kein
    call.ring/call.invite, kein Push. Die anrufende Seite hoert das Freizeichen bis ring_s, dann "verpasst"."""
    _emit(c, [uid], "call.quiet", {"call_id": call["id"], "chat_id": call["chat_id"], "kind": call["kind"],
                                   "media": call["media"], "from": frm or _frm(c, call), "from_device": call["caller_device"],
                                   "ring_s": ring_s(), "why": "quiet" if g.why == "quiet" else "dnd", **_dmf(call)})
    print(f"call: {call['id'][:8]} zurueckgehalten (Nicht stoeren)", flush=True)


def busy_body(c, call, peer, viewer, g):
    """409-Antwort "besetzt" an die anrufende Person (Name des Gegenuebers wie bisher)."""
    return busy_resp(names(c, [peer]).get(peer) or _pp(c, call, peer, viewer), g is not None and g.hold == "again")


def busy_resp(name, again=False):
    """409 besetzt; nach "Nicht nerven" (schon angeklopft) mit again: true und eigenem Text."""
    if again:
        return chat._no_store({"ok": False, "busy": True, "again": True,
                               "error": t("{name} telefoniert noch – du hast schon angeklopft.", name=name)}, 409)
    return chat._no_store({"ok": False, "busy": True, "error": t("Besetzt – {name} telefoniert gerade.", name=name)}, 409)


HOLD_LOG = ("dnd", "knock", "again")                 # 2.6 (Bugs-DB 2375): Werte von chat_call.hold fuer Eintrag und Glocke


def missed_bell(c, uid, call):
    """Glocke "Verpasster Anruf" fuer uid. Anklopfen (hold knock/again): ohne Push - der kommt einmal je Anrufer nach dem
    Gespraech (knock_summary). Die Glocke merkt sich hold (Zaehlung aus chat_call.hold, auch wenn der Anruf schon weg ist);
    saga.push.enqueue sieht data.hold und legt gar keinen Auftrag an (zaehlt weder das Kontingent noch fuer die
    Sammelmeldung - das tut erst knock_summary). 2.6 (Bugs-DB 2375): auch hold 'dnd' (zurueckgehalten) - nur als Merker
    fuer die Anzeige; Push und Sammelmeldung laufen dafuer wie bisher ueber REACH (saga.push prueft nur knock/again).
    hold gilt nur fuer die angerufene Person (chat_call.callee; Gruppen-Einladungen haben kein hold je Person)."""
    hold = call.get("hold") if call.get("hold") in HOLD_LOG and uid == call.get("callee") else None
    return notify.create(c, uid, "call.missed", call["caller"], data={"chat": call["chat_id"], "call": call["id"], **({"hold": hold} if hold else {})})


def knock_summary(c, uid):
    """Nach dem Gespraech (uid telefoniert nicht mehr): je anrufender Person EIN Push zu den Anklopf-Versuchen, die noch
    ungelesen in der Glocke stehen ("3 verpasste Anrufe von Ben" - Text und Zahl macht saga.push aus der Glocke). Jeder
    Versuch zaehlt genau einmal (Merker sum in der Glocke). -> Zahl der Pushes."""
    if not uid or sharing.is_remote(uid) or _busy_other(c, uid, ""):
        return 0
    rows = []
    for nid, actor, raw in c.execute("SELECT id, actor_uid, data FROM notification WHERE uid=? AND kind='call.missed' AND read_at IS NULL "
                                     "AND data LIKE '%\"hold\"%' ORDER BY id", (uid,)).fetchall():
        d = json.loads(raw or "{}") or {}
        if d.get("hold") in ("knock", "again") and not d.get("sum"):
            rows.append((nid, actor, d))
    if not rows:
        return 0
    last, tries = {}, {}
    for nid, actor, d in rows:
        c.execute("UPDATE notification SET data=? WHERE id=?", (json.dumps(dict(d, sum=True)), nid))
        last[actor] = nid
        tries[actor] = tries.get(actor, 0) + 1
    for actor, nid in sorted(last.items(), key=lambda x: x[1]):
        # saga.push: Push (ohne hold); waehrend Nicht stoeren zaehlt er stattdessen mit attempts Versuchen fuer die
        # Sammelmeldung - jeder Versuch genau einmal (die Glocken selbst zaehlen nicht, data.hold)
        bus.fire("notification.created", c, uid=uid, id=nid, kind="call.missed", actor=actor, replaces=None,
                 data={"attempts": tries[actor]})
    print(f"call: Anklopfen - {len(rows)} Versuch(e), {len(last)} Mitteilung(en) nach dem Gespraech", flush=True)
    return len(last)


def changed(c, uids, done=False):
    """"Im Anruf" kann sich fuer uids geaendert haben: user_status.call_changed je Konto (status.call, 2029-4); done
    (Anruf beendet bzw. verlassen): Sammel-Push zum Anklopfen fuer alle, die jetzt nicht mehr telefonieren."""
    uids = sorted({u for u in uids if u and not sharing.is_remote(u)})
    for u in uids:
        user_status.call_changed(c, u)                 # 2029-4: Anzeige "im Anruf" bei Chat-Partnern (nach dem Commit)
    if done:
        for u in uids:
            knock_summary(c, u)


@router.get("/api/calls/{cid}")
def api_get(cid: str, request: Request, device: str = "", after: int = 0):
    """Zustand + Signale fuer MEIN Geraet (?device=, ?after=<seq>) - z. B. nach dem Oeffnen aus einer Mitteilung."""
    uid, err = _me(request)
    if err:
        return err
    with _db() as c:
        call, err = _mine(c, uid, cid)
        if err:
            return err
        sigs = []
        if _HEX32.fullmatch(device or "") and _my_device(c, uid, device):
            sigs = [{"seq": r[0], "from_device": r[1], "to_device": device, "sealed": r[2]} for r in c.execute(
                "SELECT seq, from_device, sealed FROM chat_call_signal WHERE call_id=? AND to_device=? AND seq>? ORDER BY seq LIMIT 400",
                (call["id"], device, max(0, min(after, 2 ** 62)))).fetchall()]
        return chat._no_store({"call": _dict(c, call, uid), "signals": sigs})


@router.post("/api/calls/{cid}/answer")
async def api_answer(cid: str, request: Request):
    """Annehmen: {device, signals:{anrufendes_geraet: versiegelte Antwort}}. Nur einmal - das erste Geraet gewinnt."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    dev = str(b.get("device") or "")
    clientos.note_call(dev, request)
    now = testclock.now()
    with _db() as c, c:
        call, err = _mine(c, uid, cid, lock=True)
        if err:
            return err
        if call["callee"] != uid or call["kind"] == "group":
            return _bad(t("ungültige Angabe"))
        if not _my_device(c, uid, dev):
            return _bad(t("Dieses Gerät ist für Chats nicht (mehr) angemeldet."), 403)
        if call["state"] != "ringing" or call["created"] + ring_s() < now:
            return chat._no_store({"error": t("Der Anruf ist schon beendet oder wurde auf einem anderen Gerät angenommen."),
                                   "call": _dict(c, call, uid)}, 409)
        err = talk_block(c, uid, call)                   # 2.6 (Bugs-DB 2376): nie zwei Gespraeche
        if err:
            return err
        sig = _sealed_map(b.get("signals"), {call["caller_device"]})
        if sig is None:
            return _bad(t("ungültige Angabe"))
        caps = caps_in(b.get("caps"))
        note_caps(c, uid, dev, caps)
        if not (call["peer_id"] and FED is not None):
            c.execute("UPDATE chat_call SET state='active', callee_device=?, answered=?, seen_a=?, seen_b=?, caps_b=? WHERE id=?",
                      (dev, now, now, now, caps, call["id"]))
            _leg_put(c, call["id"], dev, uid, "member", None, caps, name=_dev_name(c, dev), now=now)
            seq = c.execute("INSERT INTO chat_call_signal (call_id, from_device, to_device, sealed, created) VALUES (?,?,?,?,?) RETURNING seq",
                            (call["id"], dev, call["caller_device"], sig[call["caller_device"]], now)).fetchone()[0]
            c.execute("UPDATE chat_call SET nsig=nsig+1 WHERE id=?", (call["id"],))
            _emit(c, [call["caller"]], "call.signal", {"call_id": call["id"], "seq": seq, "from_device": dev, "to_device": call["caller_device"],
                                                       "sealed": sig[call["caller_device"]]})
            _emit(c, [call["caller"], call["callee"]], "call.state", {"call_id": call["id"], "chat_id": call["chat_id"], "state": "active",
                                                                       "device": dev})
            cur = _load(c, call["id"])
            if cur["v"] == 3:
                emit_roster(c, cur)                        # 2.4: andere eigene Geraete zeigen "Anruf laeuft auf …"
            changed(c, [call["caller"], call["callee"]])    # 2.6: status.call-Haken
            print(f"call: {call['id'][:8]} angenommen", flush=True)
            return chat._no_store({"ok": True, "call": _dict(c, cur, uid)})
    from starlette.concurrency import run_in_threadpool         # 2.3: der Server des Anrufers fuehrt den Zustand
    return await run_in_threadpool(FED.answer, uid, call, dev, sig, caps)


@router.post("/api/calls/{cid}/decline")
async def api_decline(cid: str, request: Request):
    """Ablehnen (nur das Gegenueber, solange es klingelt): {reason: 'declined'|'busy'}. 2.4 Gruppe: nur die eigene Einladung
    (der Anruf laeuft weiter, die anderen eigenen Geraete hoeren auf zu klingeln)."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    reason = b.get("reason") if b.get("reason") in ("declined", "busy") else "declined"
    with _db() as c, c:
        call, err = _mine(c, uid, cid, lock=True)
        if err:
            return err
        if _dmh(call) and call["callee"] == uid and call["state"] == "ringing":   # 2.5: 1:1 ueber Knoten - Ablehnen beendet
            _finish(c, call, reason, testclock.now(), by=uid)
            return chat._no_store({"ok": True})
        if call["kind"] == "group":
            # 2.5 (L7): created = seit wann abgelehnt (Liste "Nicht dabei"), Ereignis an die Teilnehmenden
            n = c.execute("UPDATE chat_call_invite SET state='declined', created=? WHERE call_id=? AND who=? AND state='ringing'",
                          (testclock.now(), call["id"], uid)).rowcount
            _emit(c, [uid], "call.state", {"call_id": call["id"], "chat_id": call["chat_id"], "state": "declined", "kind": "group"})
            if n:
                emit_invites(c, call)
            return chat._no_store({"ok": True})
        if call["callee"] != uid or call["state"] != "ringing":
            return chat._no_store({"ok": False, "call": _dict(c, call, uid)}, 409)
        _finish(c, call, reason, testclock.now(), by=uid)
    return chat._no_store({"ok": True})


@router.post("/api/calls/{cid}/end")
async def api_end(cid: str, request: Request):
    """Auflegen/Abbrechen (beide Seiten): {reason: 'hangup'|'failed', connected: bool}. Der Anrufer bricht beim Klingeln ab
    -> beim Gegenueber "verpasst". 2.4: mit {device}: Begleitgeraet bzw. Gruppenanruf -> nur dieses Geraet verlaesst den
    Anruf (wie POST /leave); ohne device im Gruppenanruf: alle eigenen Geraete."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    reason = b.get("reason") if b.get("reason") in ("hangup", "failed") else "hangup"
    dev = str(b.get("device") or "")
    with _db() as c, c:
        call, err = _mine(c, uid, cid, lock=True)
        if err:
            return err
        if call["state"] == "ended":
            return chat._no_store({"ok": True, "already": True})
        if _dmh(call) and call["state"] == "ringing" and uid == call["callee"]:   # 2.5: 1:1 ueber Knoten - wie Ablehnen
            _finish(c, call, "declined", testclock.now(), by=uid)
            return chat._no_store({"ok": True})
        legs = {x["device"]: x for x in _legs(c, call["id"])}
        mine = legs.get(dev) if dev else None
        if dev and (mine is None or mine["who"] != uid) and not (call["kind"] == "dm" and call["state"] == "ringing" and uid == call["callee"]):
            return chat._no_store({"ok": True, "left": []})      # dieses Geraet ist (nicht mehr) im Anruf - nichts zu beenden
        companion = mine is not None and mine["who"] == uid and dev not in (call["caller_device"], call["callee_device"])
        if call["kind"] == "group" or companion:
            devs = [dev] if mine is not None and mine["who"] == uid else [d for d, x in legs.items() if x["who"] == uid] if not dev else []
            fed = call if call.get("lead") is not None and FED is not None else None
            if fed is None:
                for d in devs:
                    _leave(c, call, d, testclock.now(), "hangup", by=uid)
                return chat._no_store({"ok": True, "left": devs})
        else:
            fed = None
            if call["state"] == "ringing":
                reason = "cancelled" if uid == call["caller"] else "declined"
            call["_connected"] = bool(b.get("connected"))
            _finish(c, call, reason, testclock.now(), by=uid)
            return chat._no_store({"ok": True})
    from starlette.concurrency import run_in_threadpool
    for d in devs:
        await run_in_threadpool(FED.leave, uid, fed, d)
    return chat._no_store({"ok": True, "left": devs})


@router.post("/api/calls/{cid}/signal")
async def api_signal(cid: str, request: Request):
    """Signal weiterreichen (ICE-Kandidaten, neue Angebote, Zustand): {device, signals:{zielgeraet: versiegelt}}.
    Anrufer -> alle Geraete des Gegenuebers (vor dem Annehmen) bzw. das annehmende Geraet; Gegenueber -> anrufendes Geraet.
    2.4: auch weitere offer/answer waehrend des Gespraechs (Neuverhandlung, ICE-Restart) in beide Richtungen - der Server
    sieht den Typ nicht, er begrenzt nur Menge (sig_budget), Rate je Geraet und Groesse. Raum (E4/E5): Ziele sind alle
    anderen aktiven Endpunkte des Anrufs (auch auf anderen Servern - sternfoermig ueber den Server, der den Anruf fuehrt)."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    dev = str(b.get("device") or "")
    now = testclock.now()
    with _db() as c, c:
        call, err = _mine(c, uid, cid, lock=True)
        if err:
            return err
        if call["state"] == "ended":
            return chat._no_store({"error": t("Der Anruf ist beendet."), "state": "ended"}, 409)
        if call["v"] == 3:                                 # 2.4: Raum
            if not _my_device(c, uid, dev):
                return _bad(t("Dieses Gerät ist für Chats nicht (mehr) angemeldet."), 403)
            legs = {x["device"]: x for x in _legs(c, call["id"])}
            r = _room_signal(c, call, uid, dev, b.get("signals"), legs, now)
            if not isinstance(r, dict):
                return r
            fwd = r
        else:
            fwd = None
            if uid == call["caller"]:
                if dev != call["caller_device"]:
                    return _bad(t("ungültige Angabe"), 403)
                allowed = {call["callee_device"]} if call["callee_device"] else _active_devices(c, call["callee"])
                to_uid = call["callee"]
            else:
                if call["state"] != "active" or dev != call["callee_device"]:
                    return _bad(t("ungültige Angabe"), 403)
                allowed, to_uid = {call["caller_device"]}, call["caller"]
            if not _my_device(c, uid, dev):                    # inzwischen abgemeldetes/gesperrtes Geraet
                return _bad(t("Dieses Gerät ist für Chats nicht (mehr) angemeldet."), 403)
            if call["peer_id"] and FED is not None:            # 2.3: Zielgeraete auf dem anderen Server - der prueft sie
                fsig = _sealed_map(b.get("signals"), allowed if uid != call["caller"] or call["callee_device"] else None)
                if fsig is None:
                    return _bad(t("ungültige Angabe"))
                lim = _sig_limit(call, dev, len(fsig), lambda x: sig_budget(call, x), now)
                if lim:
                    return lim
                fed = call
            else:
                fed = None
                sig = _sealed_map(b.get("signals"), allowed)
                if sig is None:
                    return _bad(t("ungültige Angabe"))
                lim = _sig_limit(call, dev, len(sig), lambda x: sig_budget(call, x), now)
                if lim:
                    return lim
            out = []
            for k, v in sorted(sig.items()) if fed is None else ():
                seq = c.execute("INSERT INTO chat_call_signal (call_id, from_device, to_device, sealed, created) VALUES (?,?,?,?,?) RETURNING seq",
                                (call["id"], dev, k, v, now)).fetchone()[0]
                out.append({"call_id": call["id"], "seq": seq, "from_device": dev, "to_device": k, "sealed": v})
            if fed is None:
                c.execute("UPDATE chat_call SET nsig=nsig+?, " + ("seen_a" if uid == call["caller"] else "seen_b") + "=? WHERE id=?",
                          (len(sig), now, call["id"]))
            for ev in out:
                _emit(c, [to_uid], "call.signal", ev)
    from starlette.concurrency import run_in_threadpool
    if fwd is not None:
        n = sum(len(x) for x in fwd["fwd"].values())
        if fwd["fwd"] and not await run_in_threadpool(FED.forward, call, uid, dev, fwd["fwd"], fwd["leg"]):
            return _bad(t("Die andere Seite ist gerade nicht erreichbar."), 502)
        return chat._no_store({"ok": True, "n": fwd["n"] + n, **({"dropped": fwd["dropped"]} if fwd.get("dropped") else {})})
    if fed is not None:
        return await run_in_threadpool(FED.signal, uid, fed, dev, fsig)
    return chat._no_store({"ok": True, "n": len(out)})


def _room_signal(c, call, who, dev, signals, legs, now, peer_id=None):
    """Signale eines Endpunkts im Raum pruefen und verteilen (lokal: speichern + Live-Ereignis; fremd: sammeln).
    -> {"n": lokal zugestellt, "fwd": {peer_id: {geraet: versiegelt}}, "leg": Endpunkt des Absenders} oder Fehler-Antwort.
    peer_id: Anfrage kam von diesem Server (Endpunkt dort)."""
    me = legs.get(dev)
    ringing_dm = call["kind"] == "dm" and call["state"] == "ringing"
    if ringing_dm:
        if dev != call["caller_device"] or (me or {}).get("who") != who:
            return _bad(t("ungültige Angabe"), 403)
        # vor dem Annehmen: an alle Geraete der angerufenen Person (auf dem anderen Server prueft der die Geraete)
        allowed = None if sharing.is_remote(call["callee"]) else _active_devices(c, call["callee"])
    else:
        if not me or me["who"] != who or me["state"] != "active":
            return _bad(t("ungültige Angabe"), 403)
        allowed = set(legs) - {dev}
    # 2434 (Pruefung a63frev A2): klingelnder 1:1-Raum zielt auf die Geraete EINER Person - dort weiter hoechstens 10
    sig, dropped = _room_sealed(signals, allowed, most=chat.DEVICES_MAX if ringing_dm else None)
    if sig is None:
        return _bad(t("ungültige Angabe"))
    # 2436/2449: Token-Topf je Geraet (Ziele, nach Groesse), kein Gesamtbudget je Anruf mehr
    wait = room_sig_ok(call, dev, sig, len(allowed) if allowed is not None else len(sig), now)
    if wait is not None:
        return _sig_429(min(wait, SIG_WAIT_MAX) or None)
    fwd, n = _route(c, call, dev, sig, legs, now)
    c.execute("UPDATE chat_call SET nsig=nsig+? WHERE id=?", (len(sig), call["id"]))
    if peer_id is None:
        _seen(c, call, who, dev, now)
    return {"n": n, "fwd": fwd, "leg": me, "dropped": dropped}


def _route(c, call, frm, sig, legs, now):
    """Zustellen: Endpunkt hier -> chat_call_signal + call.signal; Endpunkt anderswo -> {peer_id: {...}} (der Aufrufer
    schickt es nach dem Commit weiter). Vor dem Annehmen (1:1) gehen Signale an die Geraete der angerufenen Person."""
    fwd, n = {}, 0
    for k, v in sorted(sig.items()):
        x = legs.get(k)
        if x is None:
            to = call["callee"]
            pid = call["peer_id"] if sharing.is_remote(to) else None
        else:
            to, pid = x["who"], x["peer_id"]
        if pid is not None:
            fwd.setdefault(pid, {})[k] = v
            continue
        seq = c.execute("INSERT INTO chat_call_signal (call_id, from_device, to_device, sealed, created) VALUES (?,?,?,?,?) RETURNING seq",
                        (call["id"], frm, k, v, now)).fetchone()[0]
        _emit(c, [to], "call.signal", {"call_id": call["id"], "seq": seq, "from_device": frm, "to_device": k, "sealed": v})
        n += 1
    return fwd, n


def _seen(c, call, who, dev, now):
    """Lebenszeichen: Endpunkt (bzw. alle Endpunkte von who ohne Geraeteangabe) und - wie 2.3 - die Seite der Person."""
    if dev:
        c.execute("UPDATE chat_call_leg SET seen=? WHERE call_id=? AND device=? AND state='active'", (now, call["id"], dev))
    else:
        c.execute("UPDATE chat_call_leg SET seen=? WHERE call_id=? AND who=? AND state='active'", (now, call["id"], who))
    if call["kind"] == "group":
        c.execute("UPDATE chat_call SET seen_a=? WHERE id=?", (now, call["id"]))
    elif who in (call["caller"], call["callee"]):
        c.execute("UPDATE chat_call SET " + ("seen_a" if who == call["caller"] else "seen_b") + "=? WHERE id=?", (now, call["id"]))


@router.post("/api/calls/{cid}/alive")
async def api_alive(cid: str, request: Request):
    """Lebenszeichen waehrend Klingeln/Gespraech (alle ~15 s). -> Zustand (beendet: Client legt auf). 2.4: {device} -
    dann gilt es fuer diesen Endpunkt (state "left": dieses Geraet ist nicht mehr im Anruf)."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    dev = str(b.get("device") or "")
    dev = dev if _HEX32.fullmatch(dev) else ""
    clientos.note_call(dev, request)
    with _db() as c, c:
        call, err = _mine(c, uid, cid)
        if err:
            return err
        out = {"state": call["state"], "reason": call["reason"]}
        if call["state"] != "ended":
            now = testclock.now()
            leg = c.execute("SELECT state, who FROM chat_call_leg WHERE call_id=? AND device=?", (call["id"], dev)).fetchone() if dev else None
            if leg and leg[1] == uid and leg[0] != "active":
                out["leg"] = "left"
            else:
                _seen(c, call, uid, dev if leg else "", now)
            if call.get("lead") is not None and FED is not None and call["kind"] == "group":
                FED.alive(uid, call, dev, c=c)                  # Gruppe: Lebenszeichen an den fuehrenden Server
            elif call["peer_id"] and FED is not None:
                FED.alive(uid, call, dev, c=c)                  # 2.3: Lebenszeichen auch an die andere Instanz (verwerfbar)
        return chat._no_store(out)


# --- 2.4 E4/E5: Beitreten, Verlassen, Einladen -------------------------------------------------------------------
@router.post("/api/calls/{cid}/join")
async def api_join(cid: str, request: Request):
    """Weiteres Geraet bzw. weitere Person tritt bei: {device, role:'member'|'companion'|'handover', replaces?, caps,
    signals:{geraet: versiegeltes Angebot}} - je ein Angebot an JEDEN aktiven Endpunkt anderer Personen (eigene Geraete
    optional). Der Hinzukommende bietet an (kein Glare). Fehler: 409 {join_block: old|full|ended|none, legs} -
    "braucht Saga 2.4" (ein Endpunkt ohne multi), voll (Grenze), beendet; 409 {legs} = Liste veraltet, neu anbieten."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    dev = str(b.get("device") or "")
    clientos.note_call(dev, request)
    role = b.get("role") if b.get("role") in ROLES else "member"
    rep = b.get("replaces") if isinstance(b.get("replaces"), str) and _HEX32.fullmatch(b.get("replaces")) else None
    caps = caps_in(b.get("caps"))
    now = testclock.now()
    dcl = _dev_class(b)
    with _db() as c, c:
        call, err = _mine(c, uid, cid, lock=True)
        if err:
            return err
        if not _my_device(c, uid, dev):
            return _bad(t("Dieses Gerät ist für Chats nicht (mehr) angemeldet."), 403)
        if _dmh(call) and call["callee"] == uid and call["state"] == "ringing":   # Annehmen = join (Bugs-DB 2376)
            err = talk_block(c, uid, call)
            if err:
                return err
        note_caps(c, uid, dev, caps)
        if call.get("lead") is not None and FED is not None:
            sig = _sealed_map(b.get("signals"), most=SIG_TARGETS_MAX) if b.get("signals") else {}
            if sig is None:
                return _bad(t("ungültige Angabe"))
            fed = call
        else:
            r = join_local(c, call, uid, dev, role, rep, caps, b.get("signals"), now, name=_dev_name(c, dev))
            if not isinstance(r, dict):
                return r
            fed = None
    from starlette.concurrency import run_in_threadpool
    if fed is not None:
        return await run_in_threadpool(FED.join, uid, fed, dev, role, rep, caps, sig)
    if r["fwd"] and not await run_in_threadpool(FED.forward, call, uid, dev, r["fwd"], r["leg"]):
        print(f"call: {cid[:8]} Angebot an einen anderen Server nicht zugestellt", flush=True)
    with _db() as c:
        call = _load(c, cid)
        d = _dict(c, call, uid)
        if is_horn(call):
            d["horn"] = horn_block(c, call, dev, r["leg"]["role"], dcl)
        out = {"ok": True, "call": d, "gen": horn.gen_of(r["leg"]["joined"])}
        if "offer_to" in r:                            # S11: Beitritt hat den Anruf auf direkt geschaltet (wie /direct)
            out["offer_to"] = r["offer_to"]
        return chat._no_store(out)


def join_local(c, call, who, dev, role, rep, caps, signals, now, peer_id=None, name=""):
    """Beitritt pruefen und eintragen (dieser Server fuehrt den Anruf). who: Konto bzw. Prinzipal, peer_id: Server des
    Geraets (None = hier). -> {"fwd", "leg", "n"} oder Fehler-Antwort."""
    legs = _legs(c, call["id"])
    others = [x for x in legs if x["device"] != dev]
    cur = next((x for x in legs if x["device"] == dev), None)
    if call["state"] == "ended":
        return chat._no_store({"error": t("Der Anruf ist schon beendet."), "join_block": "ended"}, 409)
    # 2.5 Uebergabe (L5): "Hierher uebernehmen" eines Geraets, das noch im Anruf ist (schneller Rueckwechsel, sein eigenes
    # Verlassen ist noch unterwegs) = Wiedereintritt mit neuer Generation statt 409
    if cur is not None and not (role == "handover" and cur["who"] == who and any(x["device"] == rep and x["who"] == who for x in others)):
        return chat._no_store({"error": t("Dieses Gerät ist schon im Anruf."), "join_block": "already"}, 409)
    if call["kind"] != "group" and call["state"] != "active":
        return chat._no_store({"error": t("Der Anruf ist noch nicht angenommen."), "join_block": "none"}, 409)
    if not _has(caps, "multi"):
        return chat._no_store({"error": t("Dafür braucht dieses Gerät Saga 2.4."), "join_block": "old"}, 409)
    if _removed(c, call["id"], who):
        return chat._no_store({"error": t("Du wurdest aus diesem Anruf entfernt."), "join_block": "removed"}, 409)
    hn = is_horn(call)
    if hn and not _has(caps, "horn"):
        return chat._no_store({"error": t("Dafür braucht dieses Gerät Saga 2.5."), "join_block": "old"}, 409)
    old = [x for x in others if not _has(x["caps"], "multi")]
    if old or (_fedcall(c, call) and FED is not None and not FED.can3(c, call)):
        nm = names(c, [x["who"] for x in old])
        return chat._no_store({"error": t("Beitreten geht nicht: {names} braucht Saga 2.4.",
                                          names=", ".join(sorted({_who_label(c, x["who"], nm)["name"] for x in old})) or t("Gegenüber")),
                               "join_block": "old", "legs": roster(c, call, who, legs)}, 409)
    lim = climit(c, call)
    ho = role == "handover" and any(x["device"] == rep and x["who"] == who for x in others)
    if len(others) + (0 if ho else 1) > lim:          # L4/E6: das ersetzte Geraet zaehlt bei einer Uebernahme nicht mit
        # (am Knoten haelt horn.room_max dafuer einen Platz frei, solange beide da sind - Bugs-DB 2455)
        return chat._no_store({"error": t("Der Anruf ist voll – alle {n} Plätze sind belegt (jedes Gerät zählt, auch ein zweites zum Teilen). Erst wenn jemand auflegt, kann noch jemand dazukommen.", n=lim), "join_block": "full",
                               "limit": lim, "legs": roster(c, call, who, legs)}, 409)
    node, to_mesh = None, False
    if hn and signals:
        return _bad(t("ungültige Angabe"))             # ueber Knoten keine Mesh-Angebote
    if hn and peer_id is None:                         # 2.5: Knoten des Anrufs, sonst der beste (Geraete anderer Server
        ws = horn.caps_reach(caps)                # waehlen ueber ihren Server, saga/fed_horn.py)
        node = horn_web.pick(c, call["id"], ws=ws)
        if node is None and ws != "ws" and call.get("lead") is None and horn.tunnel_only(c, call["id"]):
            # (B2, Pruefer: auch ein Browser mit "frames", dessen Tunnel-Knoten den Rahmen-Weg nicht anbietet)
            # 2.5 A3 (Vertrag S10/S11): Anruf nur auf Tunnel-Knoten, dieses Geraet kann den Tunnel nicht (Browser) - Rueckfall
            # auf direkt wie /direct. Das Bein kommt VOR call.topo in die Liste: alle wenden "Angebot nur an groessere
            # Geraete-ID" auf dieselbe Liste an (kein Glare); das Geraet bekommt offer_to wie bei /direct. Nur fuer Geraete,
            # die das koennen (caps "meshjoin", Web) - aeltere Apps bekommen wie bisher 409 join_block node.
            act = [x for x in others if x["state"] == "active"]
            to_mesh = _has(caps, "meshjoin") and len(act) + 1 <= limit(call["media"])
        if node is None and not to_mesh:
            horn.note_full(c)
            if horn.busy(c, ws=ws):                    # 2.6 (2263-4): erreichbar, aber ausgelastet - busy (rueckwaertskompatibel)
                return chat._no_store({"error": t("Die Anruf-Knoten sind gerade ausgelastet – bitte gleich noch einmal."),
                                       "join_block": "node", "busy": True}, 409)
            return chat._no_store({"error": t("Gerade ist kein Anruf-Knoten erreichbar – bitte gleich noch einmal."),
                                   "join_block": "node"}, 409)
    mine = [x for x in others if x["who"] == who]
    if role == "handover" and not any(x["device"] == rep for x in mine):
        return _bad(t("ungültige Angabe"))
    if role == "member" and mine:
        role = "companion"                             # zweites eigenes Geraet: Begleitgeraet (ohne Ton)
    if role != "member" and not mine:
        role, rep = "member", None
    if role != "handover":
        rep = None
    if role == "handover" and any(x["role"] == "handover" and x.get("replaces") == rep and now - (x["joined"] or 0) < HANDOVER_S
                                  for x in others):
        # L2 (B5): zwei Geraete uebernehmen gleichzeitig dasselbe Geraet - das zweite wartet (sonst bliebe ein Bein mit Mikrofon)
        return chat._no_store({"error": t("Ein anderes eigenes Gerät übernimmt den Anruf gerade – bitte kurz warten."),
                               "join_block": "handover_busy", "legs": roster(c, call, who, legs)}, 409)
    need = {x["device"] for x in others if x["who"] != who} if not hn else set()
    sig = _sealed_map(signals, {x["device"] for x in others}, most=SIG_TARGETS_MAX) if signals else {}
    if sig is None:
        return _bad(t("ungültige Angabe"))
    if not need <= set(sig):
        return chat._no_store({"error": t("Die Teilnehmenden haben sich geändert – bitte erneut beitreten."), "legs": roster(c, call, who, legs)}, 409)
    if role == "handover":                             # L5: eigener Topf; 2783: 429 mit retry_after (Clients warten so lange)
        w = None if _rate("handover", who, HO_RATE) else _rate_wait("handover", who, HO_RATE)
    else:                                              # 3628: je Geraet und je Konto, nicht mehr im Topf der neuen Anrufe
        w = join_wait(who, dev)
    if w is not None:
        return JSONResponse({"error": t("Zu viele Anrufe in kurzer Zeit – bitte kurz warten."), "retry_after": w}, status_code=429,
                            headers={"Retry-After": str(w), "Cache-Control": "no-store"})
    if cur is not None:                                # L5 Wiedereintritt: altes Bein beenden (alte Generation), Liste ohne es
        c.execute("UPDATE chat_call_leg SET state='left', left_at=?, reason='rejoin' WHERE call_id=? AND device=?", (now, call["id"], dev))
        if hn:
            horn.kick(c, call["id"], dev, cur.get("node"), horn.gen_of(cur["joined"]))
        if cur["role"] == "member" or dev in (call["caller_device"], call["callee_device"]):
            role, rep = "member", None                 # war noch Hauptgeraet: bleibt es (das andere Geraet gibt wieder ab)
        now = max(now, (cur["joined"] or 0) + 0.002)  # neue Generation
        rl = _legs(c, call["id"])
        if call.get("v") == 3:                         # 2436: fuer die Clients ein Abgang (Schluesselwechsel) - gratis
            sig_leave(call["id"], [x["device"] for x in rl], now, cur["joined"])
        emit_roster(c, call, rl)                       # Clients trennen die alte Verbindung (Mesh), dann neu
    _leg_put(c, call["id"], dev, who, role, peer_id, caps, rep, name=name, now=now)
    if node is not None:
        horn.set_leg_node(c, call["id"], dev, node["id"])
    if to_mesh:                                        # S11: Bein steht in der Liste, dann erst umschalten (call.topo)
        _to_mesh(c, call, dev, "Beitritt ohne Tunnel")
        call = _load(c, call["id"])
    if call["kind"] == "group":
        c.execute("INSERT INTO chat_call_invite (call_id, who, state, created) VALUES (?,?,'joined',?) "
                  "ON CONFLICT (call_id, who) DO UPDATE SET state='joined'", (call["id"], who, now))
        if call["state"] == "ringing" and len({x["who"] for x in others} | {who}) >= 2:
            c.execute("UPDATE chat_call SET state='active', answered=? WHERE id=?", (now, call["id"]))
            call = _load(c, call["id"])
            _emit(c, _audience(c, call), "call.state", {"call_id": call["id"], "chat_id": call["chat_id"], "state": "active", "kind": "group",
                                                         **_dmf(call)})
    legs = _legs(c, call["id"])
    emit_roster(c, call, legs)                         # zuerst die Liste, dann die Angebote (Clients pruefen das neue Geraet)
    fwd, n = _route(c, call, dev, sig, {x["device"]: x for x in legs}, now)
    c.execute("UPDATE chat_call SET nsig=nsig+? WHERE id=?", (len(sig), call["id"]))
    changed(c, [who] + ([call["caller"]] if call["state"] == "active" else []))   # 2.6: status.call-Haken
    print(f"call: {call['id'][:8]} Beitritt ({role}{', wieder' if cur is not None else ''}, {len(legs)} Endpunkte)", flush=True)
    out = {"fwd": fwd, "leg": next(x for x in legs if x["device"] == dev), "n": n}
    if to_mesh:
        out["offer_to"] = _offer_to(dev, legs)
    return out


@router.post("/api/calls/{cid}/horn")
async def api_horn(cid: str, request: Request):
    """2.5 (Gjallarhorn): frische Kandidaten mit Medien-Token fuer MEIN Endpunkt {device, node?, dev_class?, avoid?} - vor
    dem Ablauf (60 s), beim Neuverbinden und nach dem Messen. node = gewaehlter Knoten (Name aus den Kandidaten): Saga
    merkt ihn am Endpunkt (ohne Kaskade nur der Knoten des Anrufs - laeuft dort nichts mehr, ein anderer bereiter).
    P5: avoid = [knotenname] - Knoten, die das Geraet nicht erreicht bzw. verlaesst (Leeren); sie fehlen in den
    Kandidaten, und der Anruf zaehlt dort fuer dieses Geraet nicht."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    dev = str(b.get("device") or "")
    with _db() as c, c:
        call, err = _mine(c, uid, cid)
        if err:
            return err
        leg = c.execute("SELECT who, state, role FROM chat_call_leg WHERE call_id=? AND device=?", (cid, dev)).fetchone() if _HEX32.fullmatch(dev) else None
        if is_horn(call) and leg and leg[0] == uid and (call["state"] == "ended" or leg[1] != "active"):
            # Bughunt 3: nach Auflegen/Verlassen bzw. Entfernen 404 wie "beendet" - Web und Apps hoeren dann auf (bei 409
            # galt das als "kein Knoten" und sie versuchten es bis zu 2 min weiter)
            return chat._no_store({"error": t("Der Anruf ist schon beendet."), "ended": True}, 404)
        if not is_horn(call) or call["state"] == "ended" or not leg or leg[0] != uid or leg[1] != "active":
            return _bad(t("ungültige Angabe"), 409)
        wait = _rate_db(c, "horn", dev, HORN_RATE)
        if wait:
            # Vertrag fuer Web und Apps: 429 + Retry-After (s) + retry_after im Body - der Client wartet so lange und
            # wertet das NICHT als "kein Knoten"
            return JSONResponse({"error": t("Zu viele Anfragen – bitte kurz warten."), "retry_after": wait}, status_code=429,
                                headers={"Retry-After": str(wait), "Cache-Control": "no-store"})
        avoid = horn_web._clean_avoid(b.get("avoid"))
        if call.get("lead") is None or FED is None:
            if isinstance(b.get("node"), str):
                n = horn.node_named(c, b["node"][:253])
                if not horn_web.may_use(c, cid, n, avoid):
                    return _bad(t("ungültige Angabe"), 409)
                horn.set_leg_node(c, cid, dev, n["id"])
            return chat._no_store({"ok": True, "horn": horn_block(c, call, dev, leg[2], _dev_class(b), avoid)})
    # 2.5 P10: Anruf, den ein anderer Server fuehrt - Kandidaten von dort (geteilte Knoten) und eigene (Kaskade)
    from starlette.concurrency import run_in_threadpool
    node = b["node"][:253] if isinstance(b.get("node"), str) else None
    blk, err = await run_in_threadpool(FED.horn_block, uid, call, dev, leg[2], _dev_class(b), avoid, node)
    if err:
        return _bad(err, 409)
    return chat._no_store({"ok": True, "horn": blk})


@router.post("/api/calls/{cid}/direct")
async def api_direct(cid: str, request: Request):
    """Horn-Fix (Vertrag docs/APP-API.md "Rueckfall auf direkt"): laufender Anruf ueber einen Knoten -> direkt (Mesh), wenn
    wirklich kein Knoten verfuegbar ist: {device, avoid?}. Der Server glaubt dem Geraet nicht allein:
    - ohne bereiten Knoten fuer dieses Geraet: erlaubt;
    - sonst muss das Geraet alle in avoid nennen und in der laufenden Minute DIRECT_PROOF Kandidaten-Abrufe gemacht haben,
      UND die eigene Probe (horn.probe: Steuerkanal, frische Lastmeldung, ping/pong) muss bei allen eigenen bereiten
      Knoten scheitern. Antwortet einer: 409 node_ready (der Anruf bleibt auf dem Knoten).
    - Knoten, ueber die der Server nichts Sicheres weiss (anderer Server, Steuerkanal nicht in diesem Prozess): zusaetzlich
      Zweitmeldung - ein aktives Geraet eines anderen Kontos hat in den letzten DIRECT_CONFIRM_S ebenfalls /direct
      gemeldet. Bis dahin 409 node_ready.
    - hoechstens so viele aktive Endpunkte wie die Mesh-Grenze, sonst 409 limit.
    -> 200 {ok, call, offer_to}; 409 horn_block node_ready (mit horn) | limit | fed; 404 beendet. Einmal direkt, bleibt der
    Anruf direkt (call.topo an alle, Liste mit topo mesh, an andere Server ueber 'roster')."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    dev = str(b.get("device") or "")
    avoid = set(horn_web._clean_avoid(b.get("avoid")))
    now = testclock.now()
    node_ready = lambda blk: chat._no_store({"error": t("Es gibt einen bereiten Anruf-Knoten – bitte darüber neu verbinden."),  # noqa: E731
                                             "horn_block": "node_ready", "horn": blk}, 409)
    with _db() as c, c:                                   # 1. pruefen und Meldung festhalten (ohne zu warten)
        call, err = _mine(c, uid, cid)
        if err:
            return err
        leg = c.execute("SELECT who, state, role FROM chat_call_leg WHERE call_id=? AND device=?", (cid, dev)).fetchone() if _HEX32.fullmatch(dev) else None
        if call["state"] == "ended" or not leg or leg[0] != uid or leg[1] != "active":
            return chat._no_store({"error": t("Der Anruf ist schon beendet."), "ended": True}, 404)
        legs = _legs(c, cid)
        if call.get("topo") == "mesh" and call["kind"] == "group":      # schon direkt (auch: Wechsel durch ein anderes Geraet)
            return chat._no_store({"ok": True, "call": _dict(c, call, uid), "offer_to": _offer_to(dev, legs)})
        if not is_horn(call):
            return _bad(t("ungültige Angabe"), 409)
        if call.get("lead") is not None:
            return chat._no_store({"error": t("Den Anruf führt ein anderer Server – direkt geht hier nicht."), "horn_block": "fed"}, 409)
        wait = _rate_db(c, "direct", dev, 10)
        if wait:
            return JSONResponse({"error": t("Zu viele Anfragen – bitte kurz warten."), "retry_after": wait}, status_code=429,
                                headers={"Retry-After": str(wait), "Cache-Control": "no-store"})
        act = [x for x in legs if x["state"] == "active"]
        if len(act) > limit(call["media"]):
            return chat._no_store({"error": t("Zu viele Geräte im Anruf, um direkt zu verbinden."), "horn_block": "limit",
                                   "limit": limit(call["media"])}, 409)
        # Meldung dieses Geraets (Zweitmeldung fuer die anderen): Zeile je Anruf und Geraet in horn_rate
        c.execute("INSERT INTO horn_rate (k, start, n) VALUES (?, ?, 1) ON CONFLICT (k) DO UPDATE SET start=EXCLUDED.start, n=horn_rate.n+1",
                  (f"dask|{cid}|{dev}", now))
        blk = horn_block(c, call, dev, leg[2], _dev_class(b), ())
        cands = {x.get("node") for x in (blk or {}).get("candidates") or []}
        own = {n["id"]: n["name"] for n in horn.ready_nodes(c, ws=horn.leg_ws(c, cid, dev))}  # alle eigenen bereiten (fuer dieses Geraet, S10)
        if not own and any(horn._welcoming(n["id"]) for n in horn.nodes(c)):
            return node_ready(blk)                        # Bugs-DB 2254: ein Knoten meldet sich gerade an - nicht auf direkt
        names_ = cands | set(own.values())
        # horn|dev schreibt _rate_db mit Echtzeit (Ratenbremse) - also auch mit Echtzeit vergleichen, nicht mit der Testuhr
        proof = c.execute("SELECT n FROM horn_rate WHERE k=? AND start > ?", (f"horn|{dev}", time.time() - 60)).fetchone()
        if names_ and not (cands <= avoid and proof and proof[0] >= DIRECT_PROOF):
            return node_ready(blk)
        others = {x["device"] for x in act if x["who"] != uid}
    from starlette.concurrency import run_in_threadpool
    healthy, unknown = await run_in_threadpool(horn.probe, list(own)) if own else (set(), set())
    if healthy:                                           # 2. eigene Probe: ein Knoten antwortet -> kein Ausfall
        print(f"call: {cid[:8]} direkt abgelehnt (Knoten antwortet: {sorted(own[x] for x in healthy)})", flush=True)
        return node_ready(blk)
    foreign = cands - set(own.values())                   # Kandidaten, die nicht unsere sind (anderer Server)
    with _db() as c, c:                                   # 3. Zweitmeldung, wo der Server nichts weiss; dann wechseln
        if (unknown or foreign) and others:
            keys = [f"dask|{cid}|{d}" for d in sorted(others)]
            ok2 = c.execute("SELECT 1 FROM horn_rate WHERE k IN (" + ",".join("?" * len(keys)) + ") AND start > ? LIMIT 1",
                            (*keys, testclock.now() - DIRECT_CONFIRM_S)).fetchone()
            if not ok2:
                return node_ready(blk)
        call = _load(c, cid, lock=True)
        if not call or call["state"] == "ended":
            return chat._no_store({"error": t("Der Anruf ist schon beendet."), "ended": True}, 404)
        if call.get("topo") == "mesh":
            return chat._no_store({"ok": True, "call": _dict(c, call, uid), "offer_to": _offer_to(dev, _legs(c, cid))})
        _to_mesh(c, call, dev, "kein Knoten erreichbar")
        call = _load(c, cid)
        return chat._no_store({"ok": True, "call": _dict(c, call, uid), "offer_to": _offer_to(dev, _legs(c, cid))})


def _to_mesh(c, call, dev, why):
    """Anruf ueber Knoten -> direkt (Mesh): Raum am Knoten schliessen, call.topo an alle, neue Liste."""
    cid = call["id"]
    horn.room_close(c, cid)
    c.execute("UPDATE chat_call SET topo='mesh' WHERE id=?", (cid,))
    c.execute("UPDATE chat_call_leg SET node=NULL WHERE call_id=?", (cid,))
    call = _load(c, cid)
    emit_roster(c, call)                               # S11: zuerst die Liste (mit allen Endpunkten), dann call.topo
    _emit(c, _audience(c, call), "call.topo", {"call_id": cid, "chat_id": call["chat_id"], "topo": "mesh", "why": "node", "by": dev})
    print(f"call: {cid[:8]} direkt ({why}, {len(_legs(c, cid))} Endpunkte)", flush=True)


def _offer_to(dev, legs):
    """Nach dem Wechsel auf direkt: an wen dieses Geraet anbietet (aktive Endpunkte mit groesserer Geraete-ID, kein Glare)."""
    return sorted(x["device"] for x in legs if x["state"] == "active" and x["device"] > dev)


def leave_cond(b):
    """2.5 Uebergabe (L2): Bedingungen eines /leave -> (by, gen). by = Geraet, das uebernommen hat (muss noch aktiv sein),
    gen = Generation des Beins, das gehen soll (muss noch dieselbe sein). Beides fehlt bei aelteren Clients."""
    by = b.get("by") if isinstance(b.get("by"), str) and _HEX32.fullmatch(b.get("by")) else None
    g = b.get("gen")
    gen = int(g) if isinstance(g, (int, float)) and not isinstance(g, bool) and 0 <= g < 2 ** 53 else None
    return by, gen


def leave_stale(c, cid, who, dev, joined, by, gen):
    """Gilt ein bedingtes /leave nicht mehr? Andere Generation (das Geraet ist inzwischen wieder beigetreten) oder das
    uebernehmende Geraet ist nicht mehr aktiv (es hat selbst wieder abgegeben) -> True (nichts austragen)."""
    if gen is not None and gen != horn.gen_of(joined):
        return True
    if by is not None:
        r = c.execute("SELECT who, state FROM chat_call_leg WHERE call_id=? AND device=?", (cid, by)).fetchone()
        if by == dev or not r or r[0] != who or r[1] != "active":
            return True
    return False


@router.post("/api/calls/{cid}/leave")
async def api_leave(cid: str, request: Request):
    """Ein eigenes Geraet verlaesst den Anruf: {device, reason?, by?, gen?}. 1:1: geht das letzte Geraet einer Seite, endet
    der Anruf; nach einer Uebernahme laeuft er mit dem neuen Geraet weiter. Gruppe: laeuft weiter, solange mindestens zwei
    Personen dabei sind. 2.5 (L2): mit by/gen nur, wenn noch dasselbe Bein dabei ist und by aktiv ist - sonst
    {ok, stale: true} (Rueckfall eines Geraets nach schnellem Rueckwechsel)."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    dev = str(b.get("device") or "")
    by, gen = leave_cond(b)
    reason = b.get("reason") if b.get("reason") in ("handover", "hangup") else "hangup"
    with _db() as c, c:
        call, err = _mine(c, uid, cid, lock=True)
        if err:
            return err
        leg = c.execute("SELECT who, state, joined FROM chat_call_leg WHERE call_id=? AND device=?", (call["id"], dev)).fetchone() if _HEX32.fullmatch(dev) else None
        if not leg or leg[0] != uid:
            return _bad(t("ungültige Angabe"))
        if leg[1] != "active" or call["state"] == "ended":
            return chat._no_store({"ok": True, "already": True})
        if leave_stale(c, call["id"], uid, dev, leg[2], by, gen):
            return chat._no_store({"ok": True, "stale": True})
        if call.get("lead") is not None and FED is not None:
            fed = call
        else:
            _leave(c, call, dev, testclock.now(), reason, by=uid)
            return chat._no_store({"ok": True})
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(FED.leave, uid, fed, dev, reason, by, gen)


def _leave(c, call, dev, now, reason="hangup", by=None):
    """Endpunkt verlaesst den Anruf (dieser Server fuehrt ihn). 1:1: war es das Hauptgeraet einer Seite, uebernimmt ein
    anderes Geraet derselben Person (Uebernahme bzw. Begleitgeraet), sonst endet der Anruf. Gruppe: weniger als zwei
    Personen -> Ende."""
    leg = next((x for x in _legs(c, call["id"]) if x["device"] == dev), None)
    if not leg:
        return False
    c.execute("UPDATE chat_call_leg SET state='left', left_at=?, reason=? WHERE call_id=? AND device=?", (now, reason, call["id"], dev))
    if is_horn(call):                                  # 2.5: Beine am Knoten sofort beenden - nur diese Generation (L1)
        horn.kick(c, call["id"], dev, leg.get("node"), horn.gen_of(leg["joined"]))
    legs = _legs(c, call["id"])
    if call.get("v") == 3:                             # 2436: Abgang gratis - der Schluesselwechsel der Verbliebenen
        sig_leave(call["id"], [x["device"] for x in legs], now, leg["joined"])
    promoted = None
    if call["kind"] == "group":
        people = {x["who"] for x in legs}
        if not legs or (call["state"] == "active" and len(people) < 2):
            call["_connected"] = call["state"] == "active"
            _finish(c, call, "ended" if call["state"] == "active" else "cancelled", now, by=by)
            return True
        own = [x for x in legs if x["who"] == leg["who"]]
        if leg["role"] != "companion" and own and all(x["role"] != "member" for x in own):
            # Hauptgeraet weg (Uebernahme bzw. "Hierher uebernehmen" am Begleitgeraet): das neue Geraet wird Mitglied
            own.sort(key=lambda x: (x["replaces"] != dev, x["role"] != "handover", -(x["joined"] or 0)))
            c.execute("UPDATE chat_call_leg SET role='member', replaces=NULL WHERE call_id=? AND device=?", (call["id"], own[0]["device"]))
            promoted = own[0]["device"]
            legs = _legs(c, call["id"])
    elif dev in (call["caller_device"], call["callee_device"]):
        side = "caller_device" if dev == call["caller_device"] else "callee_device"
        nxt = [x for x in legs if x["who"] == leg["who"]]
        nxt.sort(key=lambda x: (x["replaces"] != dev, x["role"] != "handover", -(x["joined"] or 0)))
        if not nxt:
            call["_connected"] = call["state"] == "active"
            _finish(c, call, "hangup", now, by=by)
            return True
        c.execute(f"UPDATE chat_call SET {side}=? WHERE id=?", (nxt[0]["device"], call["id"]))
        c.execute("UPDATE chat_call_leg SET role='member', replaces=NULL WHERE call_id=? AND device=?", (call["id"], nxt[0]["device"]))
        promoted = nxt[0]["device"]
        call = _load(c, call["id"])
        legs = _legs(c, call["id"])
        _emit(c, _audience(c, call), "call.state", {"call_id": call["id"], "chat_id": call["chat_id"], "state": "active", "device": nxt[0]["device"],
                                                     "moved": side.split("_")[0]})
    if _ho_leftover(c, call, leg["who"], dev, promoted, legs):
        legs = _legs(c, call["id"])
    emit_roster(c, call, legs)
    if not any(x["who"] == leg["who"] for x in legs):
        changed(c, [leg["who"]], done=True)            # 2.6: letztes Geraet der Person weg - status.call, Sammel-Push
    print(f"call: {call['id'][:8]} Endpunkt weg ({reason}, {len(legs)} uebrig)", flush=True)
    return True


def _ho_leftover(c, call, who, dev, keep, legs):
    """2.5 Uebergabe (L2, B5): weitere Geraete derselben Person, die dev uebernehmen wollten (Rolle handover), nachdem dev
    gegangen ist und ein anderes (keep) die Fuehrung hat: Begleitgeraet + call.mod (Mikrofon aus) - sonst bliebe ein
    zweites Bein mit offenem Mikrofon (Doppel-Ton/Echo). -> Zahl der Geraete."""
    rest = [x for x in legs if x["who"] == who and x["role"] == "handover" and x.get("replaces") == dev and x["device"] != keep]
    for x in rest:
        c.execute("UPDATE chat_call_leg SET role='companion', replaces=NULL WHERE call_id=? AND device=?", (call["id"], x["device"]))
        if not sharing.is_remote(who):
            _emit(c, [who], "call.mod", {"call_id": call["id"], "chat_id": call["chat_id"], "action": "mute", "device": x["device"],
                                         "by": "", "why": "handover"})
    return len(rest)


@router.post("/api/calls/{cid}/promote")
async def api_promote(cid: str, request: Request):
    """2.5 Uebergabe (L3, E4): eigenes Begleitgeraet wird Hauptgeraet {device, dev_class?} - "Hierher uebernehmen" am
    Begleitgeraet. Das bisherige Hauptgeraet derselben Person wird Begleitgeraet (1:1: caller_device/callee_device wechselt,
    call.state moved). Ueber Knoten traegt die Antwort horn (frische Token MIT Ton-Recht; ebenso danach POST /horn) - das
    Geraet baut damit sein Ton-Bein neu auf (gleiche leg_ref ersetzt das alte am Knoten) und meldet erst dann state.ready an
    das alte Geraet. -> {ok, call, horn?}; schon Hauptgeraet: {ok, already: true}."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    dev = str(b.get("device") or "")
    dcl = _dev_class(b)
    with _db() as c, c:
        call, err = _mine(c, uid, cid, lock=True)
        if err:
            return err
        leg = c.execute("SELECT who, state, role FROM chat_call_leg WHERE call_id=? AND device=?", (cid, dev)).fetchone() if _HEX32.fullmatch(dev) else None
        if not leg or leg[0] != uid or leg[1] != "active" or call["state"] == "ended":
            return _bad(t("ungültige Angabe"), 409)
        if leg[2] == "member" and (call["kind"] != "dm" or dev in (call["caller_device"], call["callee_device"])):
            return chat._no_store({"ok": True, "already": True})
        if not _rate("handover", uid, HO_RATE):
            return _bad(t("Zu viele Anrufe in kurzer Zeit – bitte kurz warten."), 429)
        if call.get("lead") is not None and FED is not None:
            fed = call
        else:
            promote_local(c, call, uid, dev)
            fed = None
    if fed is not None:
        from starlette.concurrency import run_in_threadpool
        err = await run_in_threadpool(FED.promote, uid, fed, dev)
        if err is not None:
            return err
    with _db() as c:
        call = _load(c, cid)
        out = {"ok": True, "call": _dict(c, call, uid)}
        if is_horn(call) and fed is None:
            out["horn"] = horn_block(c, call, dev, "member", dcl)
    if is_horn(call) and fed is not None:
        from starlette.concurrency import run_in_threadpool
        blk, e2 = await run_in_threadpool(FED.horn_block, uid, call, dev, "member", dcl, ())
        if not e2:
            out["horn"] = blk
    return chat._no_store(out)


def promote_local(c, call, who, dev):
    """Befoerderung eintragen (dieser Server fuehrt den Anruf): dev -> member, andere Hauptgeraete von who -> companion."""
    legs = _legs(c, call["id"])
    old = [x["device"] for x in legs if x["who"] == who and x["device"] != dev and x["role"] != "companion"]
    for d in old:
        c.execute("UPDATE chat_call_leg SET role='companion', replaces=NULL WHERE call_id=? AND device=?", (call["id"], d))
    c.execute("UPDATE chat_call_leg SET role='member', replaces=NULL WHERE call_id=? AND device=?", (call["id"], dev))
    if call["kind"] == "dm":
        side = "caller_device" if who == call["caller"] else "callee_device" if who == call["callee"] else None
        if side and call[side] != dev:
            c.execute(f"UPDATE chat_call SET {side}=? WHERE id=?", (dev, call["id"]))
            call = _load(c, call["id"])
            _emit(c, _audience(c, call), "call.state", {"call_id": call["id"], "chat_id": call["chat_id"], "state": "active", "device": dev,
                                                         "moved": side.split("_")[0]})
    emit_roster(c, call, _legs(c, call["id"]))
    print(f"call: {call['id'][:8]} Begleitgeraet befoerdert ({len(old)} abgegeben)", flush=True)


def _removed(c, cid, uid):
    """2.5 P5: hat die Gastgeberin diese Person aus dem Anruf entfernt? (bis sie erneut eingeladen wird)"""
    r = c.execute("SELECT state FROM chat_call_invite WHERE call_id=? AND who=?", (cid, uid)).fetchone()
    return bool(r) and r[0] == "removed"


@router.post("/api/calls/{cid}/moderate")
async def api_moderate(cid: str, request: Request):
    """2.5 P5: Gastgeber (wer den Gruppenanruf begonnen hat) schaltet ein anderes Geraet stumm oder entfernt es:
    {device (eigenes, aktives), target (Geraet im Anruf), action: mute | remove}.
    mute: Ereignis call.mod an die Person des Geraets - ihr Client schaltet das Mikrofon aus (sie kann es wieder
    einschalten; Ton bleibt Ende-zu-Ende verschluesselt, der Server kann nicht selbst stummschalten).
    remove: Endpunkt verlaesst den Anruf (Grund removed, am Knoten sofort beendet), call.mod an die Person; sie kann
    nicht wieder beitreten, bis sie erneut eingeladen wird (POST /invite). Die anderen wechseln wie bei jedem Abgang
    den Frame-Schluessel."""
    uid, err = _me(request)
    if err:
        return err
    if not horn_on():                                  # nur mit Feature-Flag calls.horn (Gastgeber-Funktionen des Web-Clients P5)
        return _bad("not available", 404)
    b = await _body(request) or {}
    dev, tgt, act = str(b.get("device") or ""), str(b.get("target") or ""), b.get("action")
    if act not in ("mute", "remove") or not _HEX32.fullmatch(dev) or not _HEX32.fullmatch(tgt) or dev == tgt:
        return _bad(t("ungültige Angabe"))
    with _db() as c, c:
        call, err = _mine(c, uid, cid, lock=True)
        if err:
            return err
        if call["kind"] != "group" or call["state"] == "ended" or call.get("lead") is not None:
            return _bad(t("ungültige Angabe"), 409)
        legs = {x["device"]: x for x in _legs(c, cid)}
        if (legs.get(dev) or {}).get("who") != uid:
            return _bad(t("ungültige Angabe"), 409)
        if call["caller"] != uid:
            return _bad(t("Nur wer den Anruf begonnen hat, kann andere stummschalten oder entfernen."), 403)
        x = legs.get(tgt)
        if not x or x["who"] == uid:
            return _bad(t("ungültige Angabe"), 409)
        if not _rate("moderate", uid, 30):
            return _bad(t("Zu viele Anrufe in kurzer Zeit – bitte kurz warten."), 429)
        nm = names(c, [uid])
        ev = {"call_id": cid, "chat_id": call["chat_id"], "action": act, "device": tgt, "by": nm.get(uid) or local_ref(uid)}   # nie der Anmeldename
        if act == "remove":
            c.execute("INSERT INTO chat_call_invite (call_id, who, state, created) VALUES (?,?,'removed',?) ON CONFLICT (call_id, who) "
                      "DO UPDATE SET state='removed', created=EXCLUDED.created", (cid, x["who"], testclock.now()))
            for d, y in legs.items():                   # alle Geraete der Person (auch Begleitgeraete)
                if y["who"] == x["who"]:
                    _leave(c, _load(c, cid), d, testclock.now(), "removed", by=uid)
        if not sharing.is_remote(x["who"]):
            _emit(c, [x["who"]], "call.mod", ev)
        print(f"call: {cid[:8]} Gastgeber: {act}", flush=True)
    return chat._no_store({"ok": True})


@router.post("/api/calls/{cid}/invite")
async def api_invite(cid: str, request: Request):
    """Gruppenanruf: weitere Mitglieder (noch einmal) klingeln lassen {uids: [benutzername | '@~x@host']} -> {ok, n,
    invites, invites_more, rv, now} (2.5 L7: neuer Stand "Nicht dabei" fuer mich). Entfernte Personen (Gastgeber-Aktion) darf nur
    der Gastgeber erneut klingeln lassen (sonst 403, nichts geklingelt). Klingeln ist gewollt: auch in grossen Chats laut.
    Voll (alle Plaetze belegt, jedes Geraet zaehlt, auch ein zweites zum Teilen; Bugs-DB 2154): 409 {error, full: true,
    seats} wie POST /add - nichts geklingelt (sonst nimmt jemand an und kann nicht beitreten). Uebernehmen (E6) ist ein
    Beitritt (POST /join role handover) und davon nicht betroffen."""
    uid, err = _me(request)
    if err:
        return err
    b = await _body(request) or {}
    who = [u for u in (b.get("uids") or []) if isinstance(u, str) and 0 < len(u) < 300][:chat.MEMBERS_MAX]
    with _db() as c, c:
        call, err = _mine(c, uid, cid, lock=True)
        if err:
            return err
        if call["kind"] != "group" or call["state"] == "ended":
            return _bad(t("ungültige Angabe"))
        who = _inv_who(c, call, who)
        legs = _legs(c, call["id"])
        st = seats(c, call, legs)
        inside = {x["who"] for x in legs}
        if st["left"] <= 0 and any(u not in inside for u in who):
            return chat._no_store({"error": full_msg(st), "full": True, "seats": st}, 409)
        if call["caller"] != uid and _any_removed(c, call, who):
            return chat._no_store({"error": t("Nur wer den Anruf begonnen hat, kann entfernte Personen erneut klingeln lassen."),
                                   "removed": True}, 403)
        if not _rate("invite", uid, CALL_RATE):
            return _bad(t("Zu viele Anrufe in kurzer Zeit – bitte kurz warten."), 429)
        n, remote = invite_local(c, call, who)
        rv = _rv()
        lst, more = invites(c, call, uid)
    if remote and FED is not None:
        from starlette.concurrency import run_in_threadpool
        await run_in_threadpool(FED.invite, uid, call, remote)
    return chat._no_store({"ok": True, "n": n + len(remote), "invites": lst, "invites_more": more, "rv": rv, "now": round(testclock.now(), 3)})


def _inv_who(c, call, who):
    """Kennungen aus /invite bzw. Auftrag invite -> Konten/Prinzipale (Stufe 3 nennt Mitglieder per Handle)."""
    if _v3(c, call):
        return [chat.who_in(c, call["caller"], u) if chat._FULL_H.fullmatch(u) else u for u in who]
    return list(who)


def _any_removed(c, call, who):
    """2.5 (L7): ist unter who eine Person, die der Gastgeber aus diesem Anruf entfernt hat?"""
    who = [u for u in set(who) if isinstance(u, str)]
    if not who:
        return False
    return bool(c.execute(f"SELECT 1 FROM chat_call_invite WHERE call_id=? AND state='removed' AND who IN ({','.join('?' * len(who))}) LIMIT 1",
                          (call["id"], *who)).fetchone())


def invite_local(c, call, who):
    """Mitglieder erneut klingeln lassen (nicht, wer schon dabei ist; who schon aufgeloest, _inv_who). -> (hier geklingelt,
    fremde Prinzipale). 2.5 (L7): Prinzipale anderer Server bekommen hier sofort "ringing" (der Auftrag geht nach dem
    Commit raus); Mitglieder mit offener Nachrichtenanfrage klingeln nie (wie beim Start)."""
    mem = {r[0]: r[1] for r in c.execute("SELECT uid, state FROM chat_member WHERE chat_id=? AND left_at IS NULL", (call["chat_id"],)).fetchall()}
    inside = {x["who"] for x in _legs(c, call["id"])}
    ring, remote = [], []
    now = max(testclock.now(), (call["created"] or 0) + 0.001)   # nie gleich created (daran erkennt invites() den stillen Start)
    for u in dict.fromkeys(who):
        if u not in mem or u in inside:
            continue
        if sharing.is_remote(u):
            remote.append(u)
            st = "ringing"
        elif (mem[u] or "ok") != "ok":
            if mem[u] == "request":                    # 2.5 (L8): klingelt erst, wenn die Person die Anfrage annimmt (ring_accepted)
                c.execute("INSERT INTO chat_call_invite (call_id, who, state, created) VALUES (?,?,'pending',?) ON CONFLICT (call_id, who) "
                          "DO UPDATE SET state='pending', created=EXCLUDED.created WHERE chat_call_invite.state<>'removed'", (call["id"], u, now))
            continue
        else:
            st = "ringing" if (_can_horn(c, u) if is_horn(call) else _can_multi(c, u)) else "old"
        c.execute("INSERT INTO chat_call_invite (call_id, who, state, created) VALUES (?,?,?,?) ON CONFLICT (call_id, who) DO UPDATE "
                  "SET state=EXCLUDED.state, created=EXCLUDED.created", (call["id"], u, st, now))
        if st == "ringing" and not sharing.is_remote(u):
            ring.append(u)
    ring_group(c, call, ring, loud=True)
    if ring or remote or who:
        emit_invites(c, call)
    return len(ring), remote


def members_synced(c, ch):
    """2.5 (L8, Pruefer pruef-add F3): Mitglieder eines Gruppen-/Seiten-Chats wurden angeglichen (chat.sync) - laeuft dort
    ein Gruppenanruf, bekommen die Teilnehmenden "Nicht dabei" neu (call.invites). So erscheint eine Person eines anderen
    Servers, die im Seiten-Chat hinzugefuegt wurde, dort, sobald ihr Server bestaetigt hat, und laesst sich klingeln
    (von selbst klingelt es in diesem Fall nicht)."""
    for r in c.execute(f"SELECT {C_COLS} FROM chat_call WHERE chat_id=? AND kind='group' AND state<>'ended'", (ch["id"],)).fetchall():
        emit_invites(c, _row(r))


ADD_ACCEPT_S = 600                      # 2.5 (L8): so lange nach der Einladung klingelt es noch beim Annehmen der Chat-Anfrage


def ring_accepted(c, ch, uid):
    """2.5 (L8): uid nimmt die Nachrichtenanfrage eines Gruppenchats an, in dem gerade ein Gruppenanruf laeuft, zu dem sie
    eingeladen wurde (hinzugefuegt bzw. geklingelt, solange die Anfrage offen war: 'pending' hier, 'ringing' vom
    fuehrenden Server) - jetzt klingeln (laut, wie /invite). Nur bis ADD_ACCEPT_S nach der Einladung."""
    r = c.execute("SELECT k.id FROM chat_call k JOIN chat_call_invite i ON i.call_id=k.id WHERE k.chat_id=? AND k.kind='group' AND k.callee='' "
                  "AND k.state<>'ended' AND i.who=? AND i.state IN ('pending','ringing') AND i.created>? ORDER BY k.created DESC LIMIT 1",
                  (ch["id"], uid, testclock.now() - ADD_ACCEPT_S)).fetchone()
    call = _load(c, r[0]) if r else None
    if not call or any(x["who"] == uid for x in _legs(c, call["id"])):
        return
    st = "ringing" if (_can_horn(c, uid) if is_horn(call) else _can_multi(c, uid)) else "old"
    c.execute("UPDATE chat_call_invite SET state=?, created=? WHERE call_id=? AND who=?", (st, max(testclock.now(), call["created"] + 0.001), call["id"], uid))
    if st == "ringing":
        ring_group(c, _load(c, call["id"]), [uid], loud=True)
    emit_invites(c, call)
    print(f"call: {call['id'][:8]} Chat-Anfrage angenommen - klingelt ({st})", flush=True)


# --- Hintergrund: Klingeldauer, verlorene Verbindungen, Aufraeumen -------------------------------------------------
_RLAST = {}


def tick(now=None):
    """-> Anzahl beendeter Anrufe. Klingelt zu lange (verpasst), Anrufer weg (abgebrochen), keine Lebenszeichen (lost).
    2.4: Endpunkte ohne Lebenszeichen, mit abgemeldetem Geraet oder ohne Mitgliedschaft verlassen den Anruf; Gruppenanruf,
    dem niemand beitritt, endet nach der Klingeldauer; Kopien eines Gruppenanrufs ohne Nachricht vom fuehrenden Server
    enden nach MIRROR_GAP."""
    now = now or testclock.now()
    n = 0
    rs = ring_s()
    with _db() as c, c:
        # Geraet waehrend des Anrufs abgemeldet/gesperrt (Chat "Geraete"): Anruf sofort beenden - ein entferntes Geraet
        # darf weder weiter signalisieren noch ein Gespraech offen halten (gilt fuer jeden Prozess, kein Live-Ereignis noetig:
        # die Clients erfahren es spaetestens ueber /alive)
        for call in [_row(r) for r in c.execute(
                f"SELECT {C_COLS} FROM chat_call WHERE state<>'ended' AND kind='dm' AND EXISTS (SELECT 1 FROM chat_device d "
                "WHERE d.id IN (chat_call.caller_device, chat_call.callee_device) AND d.revoked_at IS NOT NULL) FOR UPDATE SKIP LOCKED").fetchall()]:
            call["_connected"] = call["state"] == "active"
            n += bool(_finish(c, call, "gone", now))
            _OWN.discard(call["id"])
        rows = [_row(r) for r in c.execute(
            f"SELECT {C_COLS} FROM chat_call WHERE kind='dm' AND ((state='ringing' AND (created<? OR seen_a<?)) "
            "OR (state='active' AND (LEAST(seen_a, seen_b)<? OR answered<?))) FOR UPDATE SKIP LOCKED",
            (now - rs, now - ALIVE_GAP, now - ALIVE_GAP, now - MAX_S)).fetchall()]
        for call in rows:
            # Live-Ereignisse kommen nur bei Verbindungen DIESES Prozesses an: eigene Anrufe sofort, andere (Neustart,
            # zweiter Prozess an derselben Datenbank) erst ORPHAN Sekunden spaeter
            if call["id"] not in _OWN and not (call["created"] < now - rs - ORPHAN if call["state"] == "ringing"
                                               else min(call["seen_a"] or 0, call["seen_b"] or 0) < now - ALIVE_GAP - ORPHAN
                                               or call["answered"] < now - MAX_S):
                continue
            if call["state"] == "ringing":
                reason = "timeout" if call["created"] < now - rs else "cancelled"
            else:
                reason = "lost"
                call["_connected"] = True
            n += bool(_finish(c, call, reason, now))
            _OWN.discard(call["id"])
        n += _tick_rooms(c, now, rs)
        _tick_invites(c, now, rs)
        sig_clean(c, now)
        c.execute("DELETE FROM chat_call WHERE state='ended' AND ended<?", (now - KEEP_S,))
        if len(_OWN) > 5000:
            _OWN.clear()
    if mfa_gate.active():
        n += _tick_mfa(now)
    return n


def _tick_mfa(now):
    """2777 (Schalter mfa_strict): Konto ohne verlangten zweiten Faktor (Schalter eben an, Richtlinie verschaerft, Faktor
    zurueckgesetzt) - laufende und klingelnde Anrufe dieses Servers wie bei einem abgemeldeten Geraet beenden ("gone"):
    1:1 ganz, im Gruppenanruf verlassen die Endpunkte dieser Person (Knoten: horn.kick in _leave). Anrufe, die ein anderer
    Server fuehrt, enden dort ueber die fehlenden Lebenszeichen (/alive ist gesperrt). -> Anzahl beendeter Anrufe."""
    with _db() as c:
        who = {u for (u,) in c.execute(
            "SELECT caller FROM chat_call WHERE state<>'ended' AND kind='dm' UNION SELECT callee FROM chat_call WHERE state<>'ended' "
            "AND kind='dm' UNION SELECT l.who FROM chat_call_leg l JOIN chat_call k ON k.id=l.call_id WHERE l.state='active' "
            "AND k.state<>'ended' AND k.kind='group' AND k.lead IS NULL").fetchall() if u}
    bad = [u for u in who if mfa_gate.pending(u)]
    if not bad:
        return 0
    n = 0
    with _db() as c, c:
        for call in [_row(r) for r in c.execute(
                f"SELECT {C_COLS} FROM chat_call WHERE state<>'ended' AND kind='dm' AND (caller = ANY(?) OR callee = ANY(?)) "
                "FOR UPDATE SKIP LOCKED", (bad, bad)).fetchall()]:
            call["_connected"] = call["state"] == "active"
            n += bool(_finish(c, call, "gone", now))
            _OWN.discard(call["id"])
        for cid, dev in c.execute(
                "SELECT l.call_id, l.device FROM chat_call_leg l JOIN chat_call k ON k.id=l.call_id WHERE l.state='active' "
                "AND k.state<>'ended' AND k.kind='group' AND k.lead IS NULL AND l.who = ANY(?)", (bad,)).fetchall():
            call = _load(c, cid, lock=True)
            if call and call["state"] != "ended":
                n += bool(_leave(c, call, dev, now, "gone")) and _load(c, cid)["state"] == "ended"
    print(f"call: Anrufe von {len(bad)} Konto/Konten ohne verlangten zweiten Faktor beendet bzw. verlassen ({n} beendet)", flush=True)
    return n


def _tick_rooms(c, now, rs):
    """2.4: Endpunkte und Gruppenanrufe (nur Anrufe, die dieser Server fuehrt; Kopien: MIRROR_GAP)."""
    n = 0
    # Endpunkte ohne Lebenszeichen, mit abgemeldetem Geraet bzw. (Gruppe) ohne Mitgliedschaft -> verlassen
    rows = c.execute(
        "SELECT l.call_id, l.device, CASE WHEN l.peer_id IS NULL AND EXISTS (SELECT 1 FROM chat_device d WHERE d.id=l.device "
        "AND d.revoked_at IS NOT NULL) THEN 'gone' WHEN k.kind='group' AND NOT EXISTS (SELECT 1 FROM chat_member m WHERE "
        "m.chat_id=k.chat_id AND m.uid=l.who AND m.left_at IS NULL) THEN 'removed' WHEN l.seen<? THEN 'lost' END AS why "
        "FROM chat_call_leg l JOIN chat_call k ON k.id=l.call_id WHERE l.state='active' AND k.state<>'ended' AND k.lead IS NULL "
        "AND (k.v=3 OR k.kind='group')", (now - ALIVE_GAP,)).fetchall()
    for cid, dev, why in rows:
        if not why:
            continue
        call = _load(c, cid, lock=True)
        if not call or call["state"] == "ended":
            continue
        if why == "lost" and cid not in _OWN:
            seen = c.execute("SELECT seen FROM chat_call_leg WHERE call_id=? AND device=?", (cid, dev)).fetchone()
            if seen and (seen[0] or 0) >= now - ALIVE_GAP - ORPHAN:
                continue
        if call["kind"] == "dm" and dev in (call["caller_device"], call["callee_device"]) and why == "lost":
            continue                                   # 1:1: Hauptgeraete wie bisher ueber seen_a/seen_b (oben)
        n += bool(_leave(c, call, dev, now, why)) and _load(c, cid)["state"] == "ended"
    # Gruppenanruf, dem niemand beitritt
    for call in [_row(r) for r in c.execute(
            f"SELECT {C_COLS} FROM chat_call WHERE kind='group' AND state='ringing' AND lead IS NULL AND created<? FOR UPDATE SKIP LOCKED",
            (now - rs,)).fetchall()]:
        n += bool(_finish(c, call, "timeout", now))
    # Kopien von Gruppenanrufen anderer Server: ohne Nachricht vom fuehrenden Server (seen_b) -> beendet
    for call in [_row(r) for r in c.execute(
            f"SELECT {C_COLS} FROM chat_call WHERE kind='group' AND state<>'ended' AND lead IS NOT NULL AND seen_b<? FOR UPDATE SKIP LOCKED",
            (now - MIRROR_GAP,)).fetchall()]:
        n += bool(_finish(c, call, "gone", now, remote=True))
    # fuehrender Server: Teilnehmerliste regelmaessig an die anderen Server (sie halten ihre Kopie damit am Leben)
    if FED is not None:
        for call in [_row(r) for r in c.execute(
                f"SELECT {C_COLS} FROM chat_call WHERE kind='group' AND state<>'ended' AND lead IS NULL").fetchall()]:
            if now - _RLAST.get(call["id"], call["created"]) >= ROSTER_EVERY and _fedcall(c, call):
                _RLAST[call["id"]] = now
                FED.roster_out(c, call, _legs(c, call["id"]))
        if len(_RLAST) > 2000:
            _RLAST.clear()
    return n


_XLAST = [0.0]
_CLEAN = [0.0]


def sig_clean(c, now, force=False):
    """2783: Signale, die aelter als SIG_KEEP_S sind, auch im laufenden Anruf loeschen (sonst waechst chat_call_signal bei
    einem Anruf bis MAX_S ohne Grenze; beendete Anrufe raeumt KEEP_S per CASCADE). Hoechstens alle SIG_CLEAN_S s, je Lauf
    SIG_CLEAN_BATCH Zeilen (Index chat_call_signal_created); war der Lauf voll, gleich beim naechsten tick weiter (sonst
    raeumt er hoechstens 40 000 Zeilen je Minute, ein grosser Anruf kann mehr schreiben). -> Zahl geloeschter Zeilen."""
    if not force and 0 <= now - _CLEAN[0] < SIG_CLEAN_S:
        return 0
    _CLEAN[0] = now
    n = c.execute("DELETE FROM chat_call_signal WHERE seq IN (SELECT seq FROM chat_call_signal WHERE created<? LIMIT ?)",
                  (now - SIG_KEEP_S, SIG_CLEAN_BATCH)).rowcount
    if n >= SIG_CLEAN_BATCH:                           # Rueckstand (Zufluss > Batch je SIG_CLEAN_S): beim naechsten tick weiter
        _CLEAN[0] = now - SIG_CLEAN_S
    return n


def _tick_invites(c, now, rs):
    """2.5 (L7): Klingeldauer einer Einladung seit dem letzten Durchlauf vorbei ("ringing" -> "missed" nach aussen):
    call.invites an die Teilnehmenden - nur Anrufe, die dieser Prozess vermittelt (Clients rechnen since + ring_s auch
    selbst). -> Zahl der Anrufe."""
    last = _XLAST[0] if 0 < _XLAST[0] <= now else now - 2 * TICK   # Tests rufen tick() auch mit spaeterer Uhr
    _XLAST[0] = now
    if not _OWN:
        return 0
    ids = [r[0] for r in c.execute(
        "SELECT DISTINCT i.call_id FROM chat_call_invite i JOIN chat_call k ON k.id=i.call_id WHERE k.state<>'ended' AND k.kind='group' "
        "AND k.callee='' AND i.state='ringing' AND i.created<=? AND i.created>?", (now - rs, last - rs)).fetchall() if r[0] in _OWN]
    for cid in ids:
        call = _load(c, cid)
        if call:
            emit_invites(c, call)
    return len(ids)


async def _loop():
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception as ex:  # noqa: BLE001 - Datenbank kurz weg: spaeter weiter
            print(f"call: {type(ex).__name__}: {ex}", flush=True)
        await asyncio.sleep(TICK)


def start():
    if _S["task"] is None:
        _S["task"] = asyncio.create_task(_loop())


def stop():
    if _S["task"] is not None:
        _S["task"].cancel()
        _S["task"] = None


def chat_extra(c, uid, ch, d):
    """2.4: /api/chats/{cid} -> call: {group: Gruppenanruf hier moeglich, group_block: Hinweis, running: laufender Anruf
    {id, media, kind, n, joinable} oder None}. Nur beim einzelnen Chat (nicht in der Liste - keine Zusatzabfragen)."""
    if not enabled():
        d["call"] = {"group": False, "group_block": t("Anrufe sind auf diesem Server abgeschaltet."), "running": None}
        return
    ok_, why = (True, None) if ch["kind"] == "dm" else ((FED.chat_flags(c, ch) if chat.is_fed(ch) else (True, None)))
    r = c.execute(f"SELECT {C_COLS} FROM chat_call WHERE chat_id=? AND state<>'ended' AND (kind='group' OR caller=? OR callee=?) "
                  "ORDER BY created DESC LIMIT 1", (ch["id"], uid, uid)).fetchone()
    run = None
    if r:
        call = _row(r)
        legs = _legs(c, call["id"])
        can, blk = _joinable(c, call, uid, legs)
        run = {"id": call["id"], "media": call["media"], "kind": call["kind"], "state": call["state"], "n": len(legs), "joinable": can,
               "join_block": blk, "mine": [x["device"] for x in legs if x["who"] == uid], "topo": call.get("topo") or "p2p"}
    d["call"] = {"group": ch["kind"] != "dm" and ok_, "group_block": why, "running": run}


chat.CALLS = __import__("sys").modules[__name__]
user_status.IN_CALL = _talking                      # 2.6 (Bugs-DB 2029): "im Anruf" (nur angenommen) fuer reachability und Anzeige

# Benachrichtigung "Verpasster Anruf": Titel/Link wie bei Chat-Nachrichten (nur fuer aktuelle Mitglieder); Design-Runde
# (UX-30): dazu media (audio/video) - die Glocke buendelt "5 verpasste Videoanrufe" und bietet "Zurueckrufen" an
def _missed_notif(c, uid, item, d):
    chat._notif(c, uid, item, d)
    if item.get("access") and d.get("call"):
        r = c.execute("SELECT media FROM chat_call WHERE id=?", (str(d["call"]),)).fetchone()
        if r:
            item["media"] = r[0]
    if d.get("hold") in HOLD_LOG:
        item["hold"] = d["hold"]                       # 2.6 (Bugs-DB 2375): Grund - nur in der eigenen Glocke der angerufenen Person


notify.RENDER["call.missed"] = _missed_notif
