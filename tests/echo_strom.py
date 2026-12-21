"""Echo-Dots: Antwort Satz fuer Satz (3260, Latenz) gegen tests/fakeechomuse.py (holt den Ton wie der Controller schon
bei TTS_END), tests/fakeanthropic.py (Strom mit Zeiten), tests/fakewhisper.py (fake-text) und eine eigene ElevenLabs-
Attrappe mit Zeiten (erstes Byte nach EL_ERST_S, Ton schneller als Echtzeit).

Prueft:
- Erster Satz vor dem Ende der KI: TTS_END und der erste Ton-Block kommen, waehrend die KI noch schreibt; Ereignisfolge
  STT_END, INTENT_START, TTS_START{erster Satz}, TTS_END, INTENT_END, RUN_END; ElevenLabs bekommt zwei Abschnitte (erster
  Satz, Rest), der Zeichen-Zaehler zaehlt beide; der Ton enthaelt beide.
- Vorspann vor einem Werkzeugaufruf wird nicht gesprochen; Rueckfrage -> continue_conversation 1 (nach TTS_END).
- Fehler mitten im Strom (Abbruch der KI nach dem ersten Satz): erster Satz, dann der Fehlersatz als Abschluss, kein
  Fehlerton; refusal nach dem ersten Satz: Standardsatz als Abschluss.
- ElevenLabs scheitert beim ersten Abschnitt -> Fehlerton; erst beim zweiten -> kein Fehlerton, Ton endet nach Satz 1
  (Piper aus). Piper an (3261, im Prozess): Piper spricht die Abschnitte ohne ElevenLabs.
- Fehler vor dem ersten Satz: alter Weg (eine Adresse, Ereignisfolge wie bisher).
- Router (schwere_frage): Fuellsatz als erster Abschnitt, dann die Antwort des starken Modells.
- Messzeilen ohne Text (raum_ki Runde, echo-ton strom, echo-sprache zeiten).
- 4151 eigene Stimme (Attrappe des TTS-Servers auf Loopback, SV_PORT; SAGA_STIMME_SERVER_TEST=1 fuer Server und Reihe):
  Stimme je Echo (lokal 409, server/elevenlabs 200); Echo auf "server": erster Satz sofort, Rest als EIN Aufruf, kein
  ElevenLabs-Aufruf und kein Zeichenzaehler; Router: Fuellsatz, dann Antwort als ein Abschnitt; alter Weg (Fehler vor
  dem ersten Satz) ueber die eigene Stimme; Dienst scheitert beim ersten Abschnitt -> Fehlerton, erst beim zweiten -> Ton
  endet nach Satz 1; im Prozess: Rest laenger als 1500 Zeichen -> so wenige Teile wie noetig, Rest kommt waehrend Satz 1
  noch laeuft und geht nicht verloren, Abbruch verwirft auch Gesammeltes, ohne Adresse spricht Piper (Stuecke bis 600).
Messung (MESSUNG-Zeilen, Feldtest-nahe Zeiten: erstes Token 0,6 s, 100 Tokens/s, ElevenLabs 0,35 s bis zum ersten Byte):
"Ende STT -> erster Ton-Block" je Szenario (Median aus 3 Runden). ECHO_STROM_NUR_MESSEN=1: nur die Messung - laeuft so
auch gegen einen Stand ohne Satz-Streaming (Vorher-Zahlen).
Aufruf (Testumgebung): tools/testumgebung/umgebung.sh lauf server <slot> echo_strom.py"""
import base64
import http.server
import json
import os
import re
import socket
import socketserver
import statistics
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import echo as E  # noqa: E402  (tests/echo.py: Konten, Attrappen, Hilfen)
import fakeechomuse as F  # noqa: E402
import ki as K  # noqa: E402

import auth  # noqa: E402
import httpx  # noqa: E402
from saga import echo, echo_proto as P, echo_ton, raum_stimme, stimme_server  # noqa: E402

A, GROUP = E.A, E.GROUP
D1, D2 = "G0TESTS000000011", "G0TESTS000000012"
D3 = "G0TESTS000000013"                     # 4151: eigener Dot (Bremse 10 Runden je Minute und Geraet)
EL_ERST_S = 0.35                       # ElevenLabs: Zeit bis zum ersten Byte
NUR_MESSEN = os.environ.get("ECHO_STROM_NUR_MESSEN") == "1"
MARK = "esm" + os.urandom(3).hex() + "x"   # Antworttexte - nicht ins Log (Buchstabe am Ende: "7." waere kein Satzende)
res = K.res


def ok(n, c, info=""):
    K.ok(n if c else f"{n} -- {str(info)[:900]}", c)


# --- ElevenLabs-Attrappe mit Zeiten ------------------------------------------------------------------------------------------
EL = {"calls": [], "fehler_ab": None}         # fehler_ab: ab diesem Aufruf (1-basiert) 401
el_lock = threading.Lock()


def el_pcm(text):
    """Ton zum Text: 24 kHz, ~14 Zeichen je Sekunde Sprache, Werte aus dem Text (nicht der Fehlerton)."""
    n = max(2400, int(len(text) / 14 * 24000))
    return bytes(((i * 7) + len(text)) % 200 + 20 for i in range(n * 2))


class ElH(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        with el_lock:
            EL["calls"].append({"text": body.get("text"), "t": time.monotonic(), "path": urlsplit(self.path).path})
            nr = len(EL["calls"])
            kaputt = EL["fehler_ab"] is not None and nr >= EL["fehler_ab"]
        time.sleep(EL_ERST_S)
        if kaputt:
            b = json.dumps({"detail": {"status": "invalid_api_key"}}).encode()
            self.send_response(401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/pcm")
        self.end_headers()
        pcm = el_pcm(body.get("text") or "")
        for i in range(0, len(pcm), 4800):              # 0,1 s Ton je Stueck, viermal schneller als Echtzeit
            self.wfile.write(pcm[i:i + 4800])
            self.wfile.flush()
            time.sleep(0.025)


SV_PORT = 18294                               # 4151: Attrappe der eigenen Stimme (TTS-Server im LAN)
SV = {"calls": [], "fehler_ab": None}
sv_lock = threading.Lock()


class SvH(http.server.BaseHTTPRequestHandler):
    """4151: POST /tts-strom {text} -> PCM 24 kHz wie el_pcm (gleiche Laenge je Text), erstes Byte nach EL_ERST_S."""

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        with sv_lock:
            SV["calls"].append({"text": body.get("text"), "path": urlsplit(self.path).path, "keys": sorted(body)})
            nr = len(SV["calls"])
            kaputt = SV["fehler_ab"] is not None and nr >= SV["fehler_ab"]
        time.sleep(EL_ERST_S)
        if kaputt:
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("X-Sample-Rate", "24000")
        self.end_headers()
        pcm = el_pcm(body.get("text") or "")
        try:
            for i in range(0, len(pcm), 4800):
                self.wfile.write(pcm[i:i + 4800])
                self.wfile.flush()
                time.sleep(0.025)
        except OSError:
            pass


def sv_calls():
    with sv_lock:
        return [x["text"] for x in SV["calls"]]


class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# --- Hilfen ------------------------------------------------------------------------------------------------------------------
def ant(m, pfad, body=None):
    r = httpx.request(m, f"http://127.0.0.1:{E.AN_PORT}{pfad}", json=body, timeout=10, trust_env=False)
    return r.json() if r.content else None


def antwort(txt, stop="end_turn", **zeiten):
    return dict({"content": [{"type": "text", "text": txt}], "stop_reason": stop, "erstes_s": 0.6, "tokens_s": 100}, **zeiten)


def runde(did, text, *skript, el_fehler_ab=None, sv_fehler_ab=None):
    """Eine Sprachrunde am Dot did mit Diktat text und KI-Skript -> (Ergebnis der Attrappe, ElevenLabs-Aufrufe).
    4151: die Aufrufe der eigenen Stimme stehen danach in sv_calls()."""
    ant("POST", "/_reset", {})
    ant("POST", "/_skript", {"antworten": list(skript)})
    E.whisper("/_text", {"text": text})
    with el_lock:
        EL["calls"].clear()
        EL["fehler_ab"] = el_fehler_ab
    with sv_lock:
        SV["calls"].clear()
        SV["fehler_ab"] = sv_fehler_ab
    r = E.fake("/_fake/runde", {"device_id": did, "ms": 400, "ton": True, "warte_s": 30}, timeout=90)
    time.sleep(0.3)
    with el_lock:
        c = [x["text"] for x in EL["calls"]]
        EL["fehler_ab"] = None
    with sv_lock:
        SV["fehler_ab"] = None
    return r, c


def typen(r):
    return [e["typ"] for e in r.get("events") or [] if e["typ"] != "response"]


def pcm_von(r):
    return base64.b64decode((r.get("ton") or {}).get("pcm_b64") or "")


def stt_ms(did_saga):
    """stt=<ms> aus der letzten Messzeile dieses Raumgeraets im Server-Log (Ende des Diktats, nicht Ende der Aeusserung)."""
    lg = E.log_text() or ""
    z = re.findall(rf"echo-sprache: geraet={did_saga} zeiten .*?stt=(\d+)", lg)
    return int(z[-1]) if z else 0


def dot(did, raum):
    F_ = E.fake
    F_("/_fake/geraet", {"device_id": did, "connected": True, "approved": True, "label": raum})
    time.sleep(1.0)
    E.liste(A)
    s, x = E.api("POST", "/api/settings/echo/freigeben", A, {"controller_id": did, "raum": raum})
    ok(f"A uebernimmt {did} ({s})", s == 200, x)
    v = E.warte(lambda: E.verbunden(did), 25)
    ok(f"{did} verbunden", bool(v), E.fake("/_fake/zustand")["satelliten"])
    return x.get("id")


# --- Pruefungen ----------------------------------------------------------------------------------------------------------------
S1 = f"Morgen wird es sonnig {MARK}."
S2 = "Am Nachmittag ziehen dann von Westen her Wolken auf, und am Abend kann es in einigen Gegenden leicht regnen."


def part_strom():
    zaehler0 = raum_stimme.zaehler(A)["tag"]
    r, c = runde(D1, "Wie wird das Wetter morgen?", antwort(f"{S1} {S2}", tokens_s=15))
    z = r.get("zeiten") or {}
    ty = typen(r)
    ok(f"Ereignisfolge im Strom: ... TTS_START, TTS_END vor INTENT_END, RUN_END ({ty})",
       ty == [P.EV_RUN_START, P.EV_STT_START, P.EV_STT_END, P.EV_INTENT_START, P.EV_TTS_START, P.EV_TTS_END,
              P.EV_INTENT_END, P.EV_RUN_END], r)
    ok(f"TTS_START traegt nur den ersten Satz ({E.ev(r, P.EV_TTS_START)})", (E.ev(r, P.EV_TTS_START) or {}).get("text") == S1)
    ok(f"STT_END traegt den erkannten Text ({E.ev(r, P.EV_STT_END)})", (E.ev(r, P.EV_STT_END) or {}).get("text") == "Wie wird das Wetter morgen?")
    ok(f"TTS_END und erster Ton-Block vor dem Ende der KI (RUN_END) ({z})", z.get("tts_end") is not None
       and z.get("erstes_pcm") is not None and z["erstes_pcm"] < z.get("run_end", 0) - 500, z)
    ok(f"ElevenLabs: zwei Abschnitte, erster Satz sofort, Rest danach ({c})", c == [S1, S2], c)
    t = r.get("ton") or {}
    soll = (len(el_pcm(S1)) + len(el_pcm(S2))) // 2 * 4
    ok(f"Ton: WAV 48 kHz mit beiden Abschnitten ({t.get('pcm')} Bytes, erwartet {soll})", t.get("status") == 200
       and t.get("rate") == 48000 and t.get("kopf_platzhalter") is True and t.get("pcm") == soll, t)
    n = raum_stimme.zaehler(A)["tag"] - zaehler0
    ok(f"Zeichen-Zaehler zaehlt beide Abschnitte ({n})", n == len(S1) + len(S2), n)
    ie = E.ev(r, P.EV_INTENT_END) or {}
    ok(f"keine Rueckfrage: continue_conversation 0 ({ie})", ie.get("continue_conversation") == "0", ie)


def part_werkzeug():
    r, c = runde(D1, "Welche Timer laufen?",
                 dict(antwort("Ich schaue nach."), content=[{"type": "text", "text": "Ich schaue nach."},
                                                           {"type": "tool_use", "name": "timer_liste", "input": {}}],
                      stop_reason="tool_use"),
                 antwort("Es läuft gerade kein Timer."))
    ok(f"Vorspann vor dem Werkzeugaufruf wird nicht gesprochen ({c})", c == ["Es läuft gerade kein Timer."], c)
    ok(f"TTS_START = Antwort ({E.ev(r, P.EV_TTS_START)})", (E.ev(r, P.EV_TTS_START) or {}).get("text") == "Es läuft gerade kein Timer.")
    r, c = runde(D1, "Stell einen Wecker.", antwort("Für wann genau?"))
    ie = E.ev(r, P.EV_INTENT_END) or {}
    ty = typen(r)
    ok(f"Rueckfrage im Strom: continue_conversation 1 nach TTS_END ({ie}, {ty})", ie.get("continue_conversation") == "1"
       and ty.index(P.EV_TTS_END) < ty.index(P.EV_INTENT_END) and c == ["Für wann genau?"], (ie, ty, c))


def part_fehler():
    fehl = "Das hat gerade nicht geklappt. Bitte versuch es gleich noch einmal."
    r, c = runde(D1, "Erzähl mir was.", antwort(f"{S1} {S2}", abbruch_nach=len(S1) + 12))
    ok(f"Fehler mitten im Strom: erster Satz, dann der Fehlersatz als Abschluss ({c})", c == [S1, fehl], c)
    roh = pcm_von(r)
    ok("... kein Fehlerton (Ton beginnt mit der Stimme)", roh and not roh.startswith(echo_ton.FEHLERTON[:len(roh)]), len(roh))
    ok(f"... Ereignisfolge des Stroms bis RUN_END ({typen(r)})", typen(r)[-2:] == [P.EV_INTENT_END, P.EV_RUN_END], typen(r))
    r, c = runde(D1, "Erklär mir das.", antwort("Gerne erkläre ich das. Und dann", stop="refusal"))
    ok(f"refusal nach dem ersten Satz: Standardsatz als Abschluss ({c})", c == ["Gerne erkläre ich das.",
                                                                                "Dabei kann ich leider nicht helfen."], c)
    r, c = runde(D1, "Hallo du.", {"status": 529, "nicht_wiederholen": True})
    ty = typen(r)
    ok(f"Fehler vor dem ersten Satz: alter Weg, INTENT_END vor TTS_START, ein Abschnitt ({ty}, {c})",
       ty.index(P.EV_INTENT_END) < ty.index(P.EV_TTS_START) and c == [fehl], (ty, c))
    r, c = runde(D1, "Wie wird das Wetter?", antwort(f"{S1} {S2}"), el_fehler_ab=1)
    roh = pcm_von(r)
    ok(f"ElevenLabs scheitert beim ersten Abschnitt -> Fehlerton ({c})", roh and roh == echo_ton.FEHLERTON[:len(roh)], len(roh))
    r, c = runde(D1, "Wie wird das Wetter?", antwort(f"{S1} {S2}", tokens_s=25), el_fehler_ab=2)
    t = r.get("ton") or {}
    soll = len(el_pcm(S1)) // 2 * 4
    ok(f"ElevenLabs scheitert erst beim zweiten -> kein Fehlerton, Ton endet nach Satz 1 ({t.get('pcm')} / {soll})",
       t.get("pcm") == soll and not pcm_von(r).startswith(echo_ton.FEHLERTON[:100]), (t, c))


def part_schwer():
    """3260 Router am Echo: Fuellsatz sofort (TTS_START), dann die Antwort des starken Modells im selben Ton."""
    fuell = "Moment, da denk ich kurz nach."
    r, c = runde(D1, "Wie viel Zinsen zahle ich?", dict(antwort(""), content=[{"type": "tool_use", "name": "schwere_frage", "input": {}}],
                                                       stop_reason="tool_use"), dict(antwort(f"{S1} {S2}"), erstes_s=1.5))
    z = r.get("zeiten") or {}
    ok(f"Router am Echo: TTS_START = Fuellsatz ({E.ev(r, P.EV_TTS_START)})", (E.ev(r, P.EV_TTS_START) or {}).get("text") == fuell)
    ok(f"... ElevenLabs: Fuellsatz, erster Satz, Rest ({c})", c == [fuell, S1, S2], c)
    ok(f"... Fuellsatz klingt, bevor das starke Modell fertig ist ({z})", z.get("erstes_pcm") is not None
       and z["erstes_pcm"] < z.get("run_end", 0) - 1000, z)
    t = r.get("ton") or {}
    soll = sum(len(el_pcm(x)) for x in (fuell, S1, S2)) // 2 * 4
    ok(f"... Ton mit allen drei Abschnitten ({t.get('pcm')} / {soll})", t.get("pcm") == soll, t)


def part_piper():
    """3261 im Strom (im Prozess, Attrappen fuer Konto und Piper): ohne ElevenLabs spricht Piper jeden Abschnitt; Piper aus
    oder kaputt -> Fehlerton."""
    import asyncio
    from saga import server_piper
    alt = (raum_stimme.konto, server_piper.aktiv, server_piper.sprechen)
    rufe = []

    def lauf(piper_an, piper_ok=True):
        rufe.clear()
        server_piper.aktiv = lambda: piper_an

        def spr(t):
            rufe.append(t)
            if not piper_ok:
                raise server_piper.PiperFehler("kaputt")
            return b"\x05\x00" * 100

        server_piper.sprechen = spr

        async def go():
            st = echo_ton.Strom({"id": 999001, "uid": "esp-piper"}, "r1")
            st.dazu(S1)
            st.dazu(S2)
            st.ende()
            out = []
            while (ch := await asyncio.wait_for(st.ton.get(), 10)) is not None:
                out.append(ch)
            st.abbrechen()
            return b"".join(out)
        return asyncio.run(go())
    try:
        raum_stimme.konto = lambda uid: {"key": "", "voice_id": ""}
        ton = lauf(True)
        ok(f"Strom ohne ElevenLabs, Piper an: Piper spricht beide Abschnitte ({len(rufe)}, {len(ton)})", rufe == [S1, S2]
           and ton == b"\x05\x00" * 200, rufe)
        ton = lauf(False)
        ok(f"Strom ohne ElevenLabs, Piper aus: Fehlerton ({len(ton)})", rufe == [] and ton == echo_ton.FEHLERTON)
        ton = lauf(True, piper_ok=False)
        ok(f"Strom, Piper scheitert: Fehlerton, kein zweiter Versuch ({rufe})", rufe == [S1] and ton == echo_ton.FEHLERTON, rufe)
    finally:
        raum_stimme.konto, server_piper.aktiv, server_piper.sprechen = alt


def part_server(did3):
    """4151: Echo auf der eigenen Stimme (Server-Prozess, Attrappe SV_PORT) am eigenen Dot D3."""
    fehl = "Das hat gerade nicht geklappt. Bitte versuch es gleich noch einmal."
    fuell = "Moment, da denk ich kurz nach."
    ok_, msg = stimme_server.admin_speichern(f"http://127.0.0.1:{SV_PORT}")
    ok(f"eigene Stimme eingetragen (Attrappe, Testschalter) ({msg})", ok_, msg)
    time.sleep(K.WAIT)
    pfad = f"/api/settings/raum/{did3}/stimme"
    s, x = E.api("GET", pfad, A)
    ok(f"Echo ohne Auswahl: GET elevenlabs ({x})", s == 200 and x.get("stimme") == "elevenlabs", x)
    s, x = E.api("PUT", pfad, A, {"stimme": "lokal"})
    ok(f"Echo: lokal -> 409 raum_echo_stimme ({s})", s == 409 and x.get("code") == "raum_echo_stimme", x)
    s, x = E.api("PUT", pfad, A, {"stimme": "server"})
    ok(f"Echo: server -> 200, bereit ({x})", s == 200 and x == {"stimme": "server", "bereit": True}, x)
    s, x = E.api("GET", pfad, A)
    ok(f"Echo: GET server ({x})", s == 200 and x == {"stimme": "server", "bereit": True}, x)
    zaehler0 = raum_stimme.zaehler(A)["tag"]
    r, c = runde(D3, "Wie wird das Wetter morgen?", antwort(f"{S1} {S2}", tokens_s=15))
    sv = sv_calls()
    ok(f"server: erster Satz sofort, Rest als ein Aufruf, kein ElevenLabs ({sv}, {c})", sv == [S1, S2] and c == [], (sv, c))
    with sv_lock:
        pf = {(x["path"], tuple(x["keys"])) for x in SV["calls"]}
    ok(f"server: Pfad /tts-strom, nur text ({pf})", pf == {("/tts-strom", ("text",))}, pf)
    t = r.get("ton") or {}
    soll = (len(el_pcm(S1)) + len(el_pcm(S2))) // 2 * 4
    ok(f"server: Ton WAV 48 kHz mit beiden Abschnitten ({t.get('pcm')} / {soll})", t.get("status") == 200 and t.get("rate") == 48000
       and t.get("pcm") == soll, t)
    ok("server: kein Zeichenzaehler", raum_stimme.zaehler(A)["tag"] == zaehler0, raum_stimme.zaehler(A))
    r, c = runde(D3, "Wie viel Zinsen zahle ich?", dict(antwort(""), content=[{"type": "tool_use", "name": "schwere_frage", "input": {}}],
                                                       stop_reason="tool_use"), dict(antwort(f"{S1} {S2}"), erstes_s=1.5))
    sv = sv_calls()
    ok(f"server, Router: Fuellsatz, dann die Antwort als EIN Abschnitt ({sv})", sv == [fuell, f"{S1} {S2}"], sv)
    t = r.get("ton") or {}
    soll = (len(el_pcm(fuell)) + len(el_pcm(f"{S1} {S2}"))) // 2 * 4
    ok(f"server, Router: Ton mit beiden ({t.get('pcm')} / {soll})", t.get("pcm") == soll, t)
    r, c = runde(D3, "Hallo du.", {"status": 529, "nicht_wiederholen": True})
    ok(f"server, Fehler vor dem ersten Satz (alter Weg): eine Anfrage an die eigene Stimme ({sv_calls()}, {c})",
       sv_calls() == [fehl] and c == [], (sv_calls(), c))
    t = r.get("ton") or {}
    ok(f"... Ton ({t.get('pcm')})", t.get("pcm") == len(el_pcm(fehl)) // 2 * 4, t)
    r, c = runde(D3, "Wie wird das Wetter?", antwort(f"{S1} {S2}"), sv_fehler_ab=1)
    roh = pcm_von(r)
    ok(f"server scheitert beim ersten Abschnitt (Piper aus) -> Fehlerton ({sv_calls()})", roh and roh == echo_ton.FEHLERTON[:len(roh)]
       and c == [], len(roh))
    r, c = runde(D3, "Wie wird das Wetter?", antwort(f"{S1} {S2}", tokens_s=25), sv_fehler_ab=2)
    t = r.get("ton") or {}
    soll = len(el_pcm(S1)) // 2 * 4
    ok(f"server scheitert beim zweiten -> kein Fehlerton, Ton endet nach Satz 1 ({t.get('pcm')} / {soll})",
       t.get("pcm") == soll and not pcm_von(r).startswith(echo_ton.FEHLERTON[:100]) and c == [], (t, sv_calls()))
    s, x = E.api("PUT", pfad, A, {"stimme": "elevenlabs"})
    r, c = runde(D3, "Wie wird das Wetter morgen?", antwort(f"{S1} {S2}", tokens_s=15))
    ok(f"zurueck auf elevenlabs: ElevenLabs je Abschnitt, eigene Stimme nicht ({c}, {sv_calls()})", s == 200 and c == [S1, S2]
       and sv_calls() == [], (c, sv_calls()))


def part_server_prozess():
    """4151 im Prozess: Strom mit der eigenen Stimme (Attrappe SV_PORT) - Teilen, Sammeln waehrend Satz 1, Abbruch, Piper."""
    import asyncio
    from saga import server_piper
    dev = {"id": 999451, "uid": "esp-server", "einstellungen": {"stimme": "server"}}
    lang = " ".join(f"Dann kommt noch Satz Nummer {i} mit ein paar Worten." for i in range(45))

    async def strom(texte, warte_s=0.0, abbrechen=False):
        st = echo_ton.Strom(dev, "r1")
        st.dazu(texte[0])
        if warte_s:
            await asyncio.sleep(warte_s)
        for x in texte[1:]:
            st.dazu(x)
        if abbrechen:
            st.abbrechen()
            await asyncio.sleep(1.5)
            return b""
        st.ende()
        out = []
        while (ch := await asyncio.wait_for(st.ton.get(), 30)) is not None:
            out.append(ch)
        st.abbrechen()
        return b"".join(out)
    with sv_lock:
        SV["calls"].clear()
    ton = asyncio.run(strom([S1, lang]))
    sv = sv_calls()
    teile = stimme_server.teilen(lang, stimme_server.TEXT_MAX)
    ok(f"Rest laenger als {stimme_server.TEXT_MAX}: Satz 1, dann so wenige Teile wie noetig ({[len(x) for x in sv]})",
       sv[:1] == [S1] and sv[1:] == teile and len(teile) == -(-len(lang) // stimme_server.TEXT_MAX)
       and all(len(x) <= stimme_server.TEXT_MAX for x in sv), [len(x) for x in sv])
    ok("... Ton fuer alle Teile", len(ton) == sum(len(el_pcm(x)) for x in sv) // 2 * 4, len(ton))
    with sv_lock:
        SV["calls"].clear()
    asyncio.run(strom([S1, "Zweiter Satz.", "Dritter Satz."], warte_s=0.15))
    ok(f"Rest kommt, waehrend Satz 1 noch laeuft: nichts verloren, ein Aufruf ({sv_calls()})",
       sv_calls() == [S1, "Zweiter Satz. Dritter Satz."], sv_calls())
    with sv_lock:
        SV["calls"].clear()
    asyncio.run(strom([S1, "Zweiter Satz."], warte_s=0.1, abbrechen=True))
    ok(f"Abbruch: Gesammeltes wird verworfen, kein weiterer Aufruf ({sv_calls()})", sv_calls() == [S1], sv_calls())
    alt = (stimme_server.stand, server_piper.aktiv, server_piper.sprechen)
    rufe = []

    def spr(t):
        rufe.append(t)
        return b"\x05\x00" * 100
    try:
        stimme_server.stand = lambda c=None: None
        server_piper.aktiv = lambda: True
        server_piper.sprechen = spr
        with sv_lock:
            SV["calls"].clear()
        ton = asyncio.run(strom([S1, lang]))
        ok(f"ohne Adresse: Piper spricht, Rest in Stuecken bis {raum_stimme.TEXT_MAX} ({[len(x) for x in rufe]})",
           rufe[0] == S1 and len(rufe) > 2 and all(len(x) <= raum_stimme.TEXT_MAX for x in rufe[1:])
           and " ".join(rufe[1:]) == lang and sv_calls() == [] and ton == b"\x05\x00" * 100 * len(rufe), [len(x) for x in rufe])
    finally:
        stimme_server.stand, server_piper.aktiv, server_piper.sprechen = alt


def part_log():
    lg = E.log_text()
    if lg is None:
        ok("Server-Log nicht verfuegbar (SAGA_SERVER_LOG) - uebersprungen", True)
        return
    ok("Log ohne Antworttext (Kanarie)", MARK not in lg)
    ok("Log ohne ElevenLabs-Schluessel", E.XI not in lg)
    z = re.findall(r"raum_ki: Display \d+ Runde \d+ (.*)", lg)
    rx = (r"modell=[a-z0-9.-]+ ms=\d+ erstes_ms=(\d+|-) text_ms=(\d+|-) ein=\d+ aus=\d+ cache_lesen=\d+ cache_schreiben=\d+ "
          r"versuche=\d+ status=[\d,-]+ stop=[a-z_]+ denken=\d+ zeichen=\d+")
    ok(f"Messzeile je Modellrunde nur mit Zahlen ({len(z)})", z and all(re.fullmatch(rx, x) for x in z),
       [x for x in z if not re.fullmatch(rx, x)][:3])
    t = re.findall(r"echo-ton: geraet=\d+ strom abruf_ms=\d+ erstes_byte_ms=\d+$", lg, re.M)
    ok(f"Messzeile je Strom-Abruf ({len(t)})", len(t) >= 3, len(t))


# --- Messung -------------------------------------------------------------------------------------------------------------------
def messen(did_saga):
    szen = {
        "eine Runde, zwei Saetze": lambda: [antwort(f"{S1} {S2}")],
        "Werkzeug + Antwort": lambda: [dict(antwort(""), content=[{"type": "tool_use", "name": "timer_liste", "input": {}}],
                                            stop_reason="tool_use"), antwort(f"{S1} {S2}")],
    }
    for name, sk in szen.items():
        werte, ende = [], []
        for _ in range(3):
            r, _c = runde(D2, "Wie wird das Wetter morgen?", *sk())
            z = r.get("zeiten") or {}
            st = stt_ms(did_saga)
            if z.get("erstes_pcm") is not None:
                werte.append(z["erstes_pcm"] - z["audio_ende"] - st)
                ende.append(z.get("run_end", 0) - z["audio_ende"] - st)
            time.sleep(0.5)
        if werte:
            print(f"MESSUNG szenario={name!r} stt_ende_bis_erster_ton_ms={int(statistics.median(werte))} "
                  f"stt_ende_bis_ki_fertig_ms={int(statistics.median(ende))} einzeln={werte}", flush=True)
        ok(f"Messung {name}: drei Runden mit Ton ({werte})", len(werte) == 3, werte)


def main():
    prev = auth.settings(fresh=True)
    pv = {k: dict(prev.get(k) or {}) for k in ("ai", "ai_stt", "raum", "echo")}
    pv_eh = prev.get(echo.FREIGABE) or ""        # eigene Freigabe-Liste des Controllers (echo_hosts)
    E.cleanup()
    F.starten(E.FPORT, E.FESP)
    E.fake("/_fake/reset", {})
    proc = subprocess.Popen([sys.executable, os.path.join(K.HERE, "fakewhisper.py"), str(E.W)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    proc_an = subprocess.Popen([sys.executable, os.path.join(K.HERE, "fakeanthropic.py"), str(E.AN_PORT), E.AN_KEY],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    el = Srv(("127.0.0.1", E.EL_PORT), ElH)
    threading.Thread(target=el.serve_forever, daemon=True).start()
    sv = Srv(("127.0.0.1", SV_PORT), SvH)
    threading.Thread(target=sv.serve_forever, daemon=True).start()
    pv_sts = dict(prev.get(stimme_server.SCHLUESSEL) or auth.DEFAULTS[stimme_server.SCHLUESSEL])
    try:
        for port in (E.W, E.FPORT, E.AN_PORT):
            for _ in range(50):
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                    break
                except OSError:
                    time.sleep(0.1)
        auth.save_setting("ai", {"enabled": True, "provider": "openai", "url": K.FAKE + "/v1", "model": "fake-plan", "api_key": "",
                                 "groups": [GROUP], "timeout": 10, "quota": 0, "context": 8000, "history": False,
                                 "pinned": ["127.0.0.1"], "chat": False, "web": False, "caps": {}})
        auth.save_setting("ai_stt", dict(E.STT0))
        E.users()
        auth.save_setting("raum", dict(auth.DEFAULTS["raum"], enabled=True, groups=[GROUP], api_key=E.AN_KEY,
                                       model="claude-haiku-5-5", model_schwer="claude-opus-5-5"))  # Router ab Werk aus
        E.ehosts(E.HOSTS)
        echo.admin_speichern(E.FURL, "saga", E.PW)
        time.sleep(K.WAIT)
        did1 = dot(D1, "Küche")
        did2 = dot(D2, "Flur")
        K.req("PUT", "/api/settings/raum/stimme", K.ck(A), {"api_key": E.XI})
        if not NUR_MESSEN:
            part_strom()
            part_werkzeug()
            part_fehler()
            part_schwer()
            part_piper()
            part_server(dot(D3, "Bad"))
            part_server_prozess()
        messen(did2)
        if not NUR_MESSEN:
            part_log()
            f = ant("GET", "/_fehler")
            ok(f"Anfragen an die Attrappe regelgerecht ({f})", not f, f)
        _ = did1
    finally:
        proc.terminate()
        proc_an.terminate()
        el.shutdown()
        sv.shutdown()
        auth.save_setting(stimme_server.SCHLUESSEL, pv_sts)
        auth.save_setting("ai", pv["ai"])
        K.key_raw(pv["ai"].get("api_key") or "")
        auth.save_setting("ai_stt", pv["ai_stt"] or dict(auth.DEFAULTS["ai_stt"]))
        auth.save_setting("raum", dict(pv["raum"] or auth.DEFAULTS["raum"], api_key=""),
                          clear=() if (pv["raum"] or {}).get("api_key") else ("api_key",))
        auth.save_setting("echo", dict(auth.DEFAULTS["echo"]), clear=("passwort",))
        E.ehosts(pv_eh)
        E.cleanup()
    print(f"\nEcho-Dots Satz-Streaming (3260) {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER", flush=True)
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
