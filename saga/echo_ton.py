"""Echo-Dots: Antwort-Ton als Einmal-Adresse (Bugs-DB 3257, E4; Konzept Abschnitt 13.3).

Der EchoMuse-Controller holt die Antwort einer Runde als Adresse (VoiceAssistantEvent TTS_END {url}) - wie bei Home
Assistant. Saga gibt dafuer je Antwort eine Einmal-Adresse aus:
  GET /api/echo/v1/ton/<zufall>.wav   128 Bit Zufall (token_urlsafe(16)), GUELTIG_S gueltig, genau einmal abrufbar, an
                                      Geraet und Runde gebunden (verwerfen() bei Abbruch). Kein Anmeldekopf - der Controller
                                      kann keinen schicken; der Zufall ist der Schluessel. Unbekannt, abgelaufen oder schon
                                      abgerufen: 404, immer dieselbe Antwort. Rate-Limit je Absender (404 zaehlen doppelt).
Inhalt: WAV-Kopf mit Platzhalter-Laengen (0xFFFFFFFF - wie ffmpeg in einer Pipe; der Controller liest sie nicht), danach
PCM 48 kHz mono S16LE - genau das Format, das der Controller ohne ffmpeg durchreicht (em_tts_audio: WAV-Durchreichen).
Quelle: ElevenLabs pcm_24000 ueber saga/raum_stimme.py (Schluessel, Stimme, Zaehler und Grenzen des Besitzerkontos), beim
Durchreichen auf 48 kHz verdoppelt (lineare Zwischenwerte) - der Ton beginnt, waehrend ElevenLabs noch liefert.
Fehlerton (Ersatzstimme v1, Entscheidung 07.12.): kein Schluessel, Grenze erreicht, Zeitueberschreitung oder Fehler von ElevenLabs ->
fester, hier im Code erzeugter Ton (zwei fallende Toene, 48 kHz). Kein fremder Ton.
Ersatzstimme Piper (3261, saga/server_piper.py, Admin-Schalter "Ersatzstimme Piper (lokal)" unter KI-Assistent): an denselben Stellen
spricht zuerst Piper auf dem Server den Antworttext (22,05 kHz -> 48 kHz); scheitert auch das (oder ist Piper aus bzw. die Stimme noch
nicht geladen), bleibt der Fehlerton. Reihenfolge: ElevenLabs -> Piper -> Fehlerton. Leerer Text und art "fehler" bleiben beim
Fehlerton (kein Text).
Ton und Text landen nie im Log oder auf der Platte; die Logzeile von raum_stimme nennt nur Zahlen und Codes. Dazu je Abruf
eine Messzeile "echo-ton: geraet=<id> stimme|fehlerton abruf_ms=<Adresse ausgegeben -> Abruf> erstes_byte_ms=<Abruf -> erstes
Stueck der Stimme bereit>" (Feldtest).
Antwort als Strom (3260, Latenz, nur Echo): adresse_strom() gibt die Adresse schon beim ersten fertigen Satz der KI aus;
die Saetze kommen danach als Abschnitte (Strom.dazu, Strom.ende). Ein Erzeuger holt je Abschnitt ElevenLabs (Schluessel,
Zaehler je Abschnitt, Grenze und Platz wie _stimme) und legt den Ton in eine Schlange - er startet sofort, also parallel
zum Abruf durch den Controller. Der Abruf liefert WAV_KOPF und dann den Ton, sobald er da ist; zwischen zwei Abschnitten
stockt der Strom. Das haelt der Controller aus (em_esphome._stream_tts_audio_once: sock_read 60 s, ein Lautsprecher-Strom
je Antwort; laeuft der Puffer des Dots leer, spielt er Stille und zaehlt einen Unterlauf, die Antwort geht weiter - so
wie bei Home Assistant zwischen zwei Saetzen, em_earlytts). Keine Stille-Bloecke: sie wuerden echten Ton nach hinten
schieben. Liefert ElevenLabs fuer einen Abschnitt keinen Ton, spricht Piper (3261) diesen und alle weiteren Abschnitte
(Strom._ersatz; der Inhalt geht vor der einheitlichen Stimme). Scheitert auch Piper: Fehlerton nur, wenn noch nichts
gesprochen wurde, sonst endet der Ton still.
Eigene Stimme (4151, Auswahl je Echo: raum_device.einstellungen["stimme"] = "server", sonst ElevenLabs; raum_stimme.echo_quelle,
gelesen beim Ausgeben der Adresse): Ton vom eigenen TTS-Server im LAN (saga/stimme_server.py, PCM 24 kHz wie ElevenLabs ->
verdoppeln). Reihenfolge eigene Stimme -> Piper -> Fehlerton wie oben; kein Schluessel, kein Zaehler. Text bis
stimme_server.TEXT_MAX (1500) je Anfrage statt raum_stimme.TEXT_MAX. Moeglichst wenige Abschnitte, denn der Dienst erzeugt
nur eine Anfrage gleichzeitig und jeder Abschnitt kostet einen Anlauf: Im Strom geht der erste Abschnitt sofort raus
(schneller Start); alles Weitere sammelt der Erzeuger (auch waehrend Abschnitt 1 noch laeuft, nichts geht verloren) und
erzeugt es nach ende() als EINEN Abschnitt - laenger als TEXT_MAX: an Satzgrenzen in so wenige Teile wie noetig
(stimme_server.teilen), gesammelt hoechstens SERVER_REST_MAX Zeichen. Strom hoechstens STROM_MAX_S_SERVER (laengere
Abschnitte). Piper bekommt beim Rueckfall Stuecke bis raum_stimme.TEXT_MAX. Die Einstellung (Adresse, festgehaltene IPs)
wird je Abschnitt genau einmal gelesen (stimme_server.stand)."""
import asyncio
import math
import secrets
import struct
import threading
import time
from collections import deque

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool

from saga import echo, raum_stimme, server_piper, stimme_server

router = APIRouter()

PFAD = "/api/echo/v1/ton/"
GUELTIG_S = 60.0
MAX_OFFEN = 200
RATE = (60, 60.0)                       # je Absender und Minute
QUELL_RATE, ZIEL_RATE = 24000, 48000
WAV_KOPF = (b"RIFF" + b"\xff\xff\xff\xff" + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, ZIEL_RATE, ZIEL_RATE * 2, 2, 16)
            + b"data" + b"\xff\xff\xff\xff")
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

STROM_MAX_S = 75.0                      # 3260: Strom hoechstens so lange offen (KI raum_ki.GESAMT_S + Ton)
STROM_MAX_S_SERVER = 150.0              # 4151: eigene Stimme - der Rest kommt als ein langer Abschnitt
SERVER_REST_MAX = 3 * stimme_server.TEXT_MAX   # 4151: so viele Zeichen sammelt der Strom hoechstens nach dem ersten Abschnitt

_lock = threading.Lock()
_offen = {}                             # token -> {did, uid, text, art, bis, runde} (art "strom": dazu "strom")
_stroeme = {}                           # 3260: (did, runde) -> Strom, bis der Erzeuger fertig ist (verwerfen bricht ab)
_rate = {}


def _fehlerton_pcm():
    """Zwei kurze, fallende Toene (660 Hz, dann 440 Hz) mit weichen Flanken - 48 kHz mono S16LE."""
    out = bytearray()
    for f, dauer in ((660.0, 0.16), (0.0, 0.06), (440.0, 0.22)):
        n = int(ZIEL_RATE * dauer)
        rampe = int(ZIEL_RATE * 0.01)
        for i in range(n):
            if f == 0.0:
                v = 0.0
            else:
                h = min(1.0, i / rampe, (n - 1 - i) / rampe)
                v = 0.35 * h * math.sin(2 * math.pi * f * i / ZIEL_RATE)
            out += struct.pack("<h", int(v * 32767))
    return bytes(out)


FEHLERTON = _fehlerton_pcm()


def adresse(dev, text, runde, sprache="de", art="stimme"):
    """Einmal-Adresse fuer eine Antwort -> URL. art "stimme" (ElevenLabs bzw. eigene Stimme, sonst Fehlerton) oder "fehler"
    (nur der Ton)."""
    tok = secrets.token_urlsafe(16)
    now = time.monotonic()
    quelle = raum_stimme.echo_quelle(dev.get("einstellungen"))
    n = stimme_server.TEXT_MAX if quelle == "server" else raum_stimme.TEXT_MAX
    with _lock:
        for k in [k for k, v in _offen.items() if v["bis"] < now]:
            _offen.pop(k, None)
        while len(_offen) >= MAX_OFFEN:
            _offen.pop(next(iter(_offen)))
        _offen[tok] = {"did": dev["id"], "uid": dev["uid"], "text": (text or "")[:n], "art": art,
                       "bis": now + GUELTIG_S, "runde": runde, "sprache": sprache, "t": now, "quelle": quelle}
    return f"{echo.basis_ton()}{PFAD}{tok}.wav"


def verwerfen(did, runde=None):
    """Offene Adressen eines Geraets (bzw. einer Runde) ungueltig machen - Abbruch der Runde (Barge-in). 3260: laufende
    Stroeme dieser Runde enden (auch schon abgerufene: der Ton bricht ab)."""
    with _lock:
        for k in [k for k, v in _offen.items() if v["did"] == did and (runde is None or v["runde"] == runde)]:
            _offen.pop(k, None)
        weg = [v for (d, r), v in _stroeme.items() if d == did and (runde is None or r == runde)]
    for st in weg:
        st.abbrechen()


def _nehmen(tok):
    with _lock:
        e = _offen.pop(tok, None)
    if e is None or e["bis"] < time.monotonic():
        return None
    return e


def _bremse(ip, gewicht=1):
    n, s = RATE
    now = time.monotonic()
    with _lock:
        q = _rate.setdefault(ip, deque())
        while q and q[0] <= now - s:
            q.popleft()
        if len(q) >= n:
            return False
        for _ in range(gewicht):
            q.append(now)
        if len(_rate) > 1000:
            for k in [k for k, v in _rate.items() if not v or v[-1] <= now - 300]:
                _rate.pop(k, None)
    return True


def verdoppeln(pcm, rest):
    """24 kHz -> 48 kHz (S16LE mono): je Abtastwert der Wert und der Mittelwert zum naechsten. rest = (letzter Wert|None,
    uebriges Byte) aus dem vorigen Stueck -> (bytes, neuer rest)."""
    letzter, ueber = rest
    daten = ueber + pcm
    n = len(daten) // 2
    ueber = daten[n * 2:]
    if n == 0:
        return b"", (letzter, ueber)
    werte = struct.unpack(f"<{n}h", daten[:n * 2])
    out = []
    if letzter is not None:
        out.append(letzter)
        out.append((letzter + werte[0]) // 2)
    for i in range(n - 1):
        out.append(werte[i])
        out.append((werte[i] + werte[i + 1]) // 2)
    return struct.pack(f"<{len(out)}h", *out), (werte[-1], ueber)


def _wav(pcm):
    return Response(WAV_KOPF + pcm, media_type="audio/wav", headers=_NO_STORE)


def _nicht_gefunden():
    return JSONResponse({"error": "not found"}, status_code=404, headers=_NO_STORE)


@router.get(PFAD + "{name}")
async def api_ton(name: str, request: Request):
    ip = request.client.host if request.client else "?"
    if not name.endswith(".wav") or not 16 <= len(name) <= 40:
        _bremse(ip, 2)
        return _nicht_gefunden()
    e = _nehmen(name[:-4])
    if e is None:
        if not _bremse(ip, 2):
            return JSONResponse({"error": "too many"}, status_code=429, headers=dict(_NO_STORE, **{"Retry-After": "30"}))
        return _nicht_gefunden()
    _bremse(ip)                                    # gezaehlt, aber nie abgewiesen: das Token ist schon verbraucht (Pruefung N2)
    e["t_abruf"] = time.monotonic()
    if e["art"] == "strom":
        return _strom_antwort(e)
    if e["art"] != "stimme" or not e["text"].strip():
        _messen(e, "fehlerton")
        return _wav(FEHLERTON)
    return await _stimme(e)


def _messen(e, art):
    """Messzeile je Abruf (Feldtest): abruf_ms = Adresse ausgegeben -> Controller holt; erstes_byte_ms = Abruf -> erstes Byte
    der Antwort steht bereit (Stimme: erstes Stueck von ElevenLabs da; Fehlerton: sofort bzw. nach dem Fehler). Nur Zahlen."""
    jetzt = time.monotonic()
    print(f"echo-ton: geraet={e['did']} {art} abruf_ms={int((e['t_abruf'] - e['t']) * 1000)} "
          f"erstes_byte_ms={int((jetzt - e['t_abruf']) * 1000)}", flush=True)


async def _ersatz(e):
    """Ersatzstimme: Piper (falls eingeschaltet und die Stimme geladen ist) -> WAV 48 kHz am Stueck, sonst der Fehlerton."""
    did, text = e["did"], e["text"]
    try:
        an = await run_in_threadpool(server_piper.aktiv)
    except Exception:  # noqa: BLE001 - Einstellungen nicht lesbar: wie aus
        an = False
    if not an:
        _messen(e, "fehlerton")
        return _wav(FEHLERTON)
    t0 = time.monotonic()
    pcm = b""
    for stueck in _piper_stuecke(text):                # ElevenLabs-Texte sind ein Stueck (bis TEXT_MAX), eigene Stimme bis 1500
        try:
            pcm += await run_in_threadpool(server_piper.sprechen, stueck)
        except server_piper.PiperFehler as ex:
            print(f"echo-ton: geraet={did} piper nein {ex.code}", flush=True)
            if not pcm:
                _messen(e, "fehlerton")
                return _wav(FEHLERTON)
            break
    print(f"echo-ton: geraet={did} piper ok zeichen={len(text)} ms={round((time.monotonic() - t0) * 1000)}", flush=True)
    _messen(e, "piper")
    return _wav(pcm)


def _piper_stuecke(text):
    """Text fuer Piper: bis raum_stimme.TEXT_MAX ein Stueck (wie bisher), laenger (eigene Stimme) an Satzgrenzen geteilt."""
    return [text] if len(text) <= raum_stimme.TEXT_MAX else stimme_server.teilen(text, raum_stimme.TEXT_MAX)


async def _stimme(e):
    """ElevenLabs (Konto des Besitzers) -> WAV 48 kHz gestreamt; jeder Fehler vor dem ersten Ton -> Piper, sonst Fehlerton.
    4151: Echo auf "server" -> eigene Stimme statt ElevenLabs."""
    if e.get("quelle") == "server":
        return await _stimme_server(e)
    did, uid, text = e["did"], e["uid"], e["text"]
    k = await run_in_threadpool(raum_stimme.konto, uid)
    if not k["key"]:
        return await _ersatz(e)
    z = await run_in_threadpool(raum_stimme.zaehler, uid)
    if raum_stimme._voll(k, z, len(text)):
        await run_in_threadpool(raum_stimme._fehler_merken, uid, "grenze")
        return await _ersatz(e)
    if not raum_stimme._belegen(did):
        return await _ersatz(e)
    t0 = time.monotonic()
    try:
        offen, it, erst = await run_in_threadpool(raum_stimme._oeffnen, did, k["key"], k["voice_id"], text, QUELL_RATE)
    except raum_stimme._Fehler as ex:                    # _oeffnen hat den Platz schon freigegeben
        ms = round((time.monotonic() - t0) * 1000)
        raum_stimme._log(did, len(text), ms, ms, ex.status, ex)
        await run_in_threadpool(raum_stimme._fehler_merken, uid, ex.code)
        return await _ersatz(e)
    erst_ms = round((time.monotonic() - t0) * 1000)
    _messen(e, "stimme")
    try:
        await run_in_threadpool(raum_stimme._zaehlen, uid, len(text))
    except Exception:  # noqa: BLE001
        print(f"echo-ton: geraet={did} zaehlen fehlgeschlagen", flush=True)
    return _wav_strom(did, len(text), offen, it, erst, t0, erst_ms, t0 + raum_stimme.GESAMT_S)


async def _stimme_server(e):
    """4151: eigene Stimme -> WAV 48 kHz gestreamt; jeder Fehler vor dem ersten Ton (auch keine Adresse) -> Piper, sonst
    Fehlerton. Die Einstellung wird fuer diesen Aufruf genau einmal gelesen."""
    did, text = e["did"], e["text"]
    snap = await run_in_threadpool(stimme_server.stand)
    if snap is None or not raum_stimme._belegen(did):
        return await _ersatz(e)
    t0 = time.monotonic()
    try:
        offen, it, erst = await run_in_threadpool(raum_stimme._oeffnen_server, did, snap, text)
    except raum_stimme._Fehler as ex:                    # _oeffnen_server hat die Plaetze schon freigegeben
        ms = round((time.monotonic() - t0) * 1000)
        raum_stimme._log(did, len(text), ms, ms, ex.status, ex, quelle="server")
        return await _ersatz(e)
    erst_ms = round((time.monotonic() - t0) * 1000)
    _messen(e, "stimme")
    return _wav_strom(did, len(text), offen, it, erst, t0, erst_ms, t0 + stimme_server.GESAMT_S, quelle="server")


def _wav_strom(did, n, offen, it, erst, t0, erst_ms, ende, quelle=""):
    """PCM 24 kHz vom Anbieter -> WAV 48 kHz als Strom (ElevenLabs und eigene Stimme)."""

    async def strom():
        gesamt = len(erst)
        rest = (None, b"")
        try:
            yield WAV_KOPF
            teil, rest = verdoppeln(erst, rest)
            yield teil
            while time.monotonic() < ende and not offen.zu:
                ch = await run_in_threadpool(raum_stimme._weiter, it)
                if ch is None:
                    break
                gesamt += len(ch)
                if gesamt > raum_stimme.ANTWORT_MAX:
                    break
                teil, rest = verdoppeln(ch, rest)
                if teil:
                    yield teil
            if rest[0] is not None:
                yield struct.pack("<hh", rest[0], rest[0])
        except (OSError, asyncio.CancelledError):
            raise
        except Exception:  # noqa: BLE001 - Abbruch mitten im Ton: das Gesagte bleibt kurz
            pass
        finally:
            offen.schliessen()
            raum_stimme._log(did, n, erst_ms, round((time.monotonic() - t0) * 1000), 200, quelle=quelle)
    return StreamingResponse(strom(), media_type="audio/wav", headers=_NO_STORE)


# --- 3260: Antwort als Strom (Satz fuer Satz, nur Echo) -----------------------------------------------------------------------
def adresse_strom(dev, runde):
    """Einmal-Adresse fuer eine Antwort, die noch entsteht -> (url, Strom). Der Strom erzeugt sofort; ohne Abruf innerhalb
    GUELTIG_S bricht er ab."""
    st = Strom(dev, runde)
    tok = secrets.token_urlsafe(16)
    now = time.monotonic()
    with _lock:
        for k in [k for k, v in _offen.items() if v["bis"] < now]:
            v = _offen.pop(k, None)
            if v and v.get("strom") is not None:
                v["strom"].abbrechen()
        while len(_offen) >= MAX_OFFEN:
            v = _offen.pop(next(iter(_offen)))
            if v.get("strom") is not None:
                v["strom"].abbrechen()
        _offen[tok] = {"did": dev["id"], "uid": dev["uid"], "text": "", "art": "strom", "strom": st, "bis": now + GUELTIG_S,
                       "runde": runde, "t": now}
        _stroeme[(dev["id"], runde)] = st
    return f"{echo.basis_ton()}{PFAD}{tok}.wav", st


class Strom:
    """Antwort-Ton in Abschnitten, waehrend die KI noch schreibt (siehe Kopf der Datei). dazu(text) haengt einen Abschnitt
    an, ende() schliesst ab, abbrechen() beendet alles sofort. ton: Schlange mit PCM 48 kHz (bytes), None = Ende."""

    def __init__(self, dev, runde):
        self.did, self.uid, self.runde = dev["id"], dev["uid"], runde
        self.texte, self.ton = asyncio.Queue(), asyncio.Queue()
        self.t = time.monotonic()
        self.gesprochen = False
        self.abgeholt = False
        self.piper = False                  # ElevenLabs hat versagt - ab da spricht Piper
        self.quelle = raum_stimme.echo_quelle(dev.get("einstellungen"))    # 4151: "server" = eigene Stimme
        self.task = asyncio.ensure_future(self._erzeugen())
        self._verfall = asyncio.get_running_loop().call_later(GUELTIG_S, self._verfallen)

    def dazu(self, text):
        if isinstance(text, str) and text.strip():
            n = SERVER_REST_MAX if self.quelle == "server" else raum_stimme.TEXT_MAX
            self.texte.put_nowait(text.strip()[:n])

    def ende(self):
        self.texte.put_nowait(None)

    def abbrechen(self):
        self._verfall.cancel()
        if not self.task.done():
            self.task.cancel()

    def _verfallen(self):
        if not self.abgeholt:
            self.abbrechen()

    def _legen(self, pcm):
        if pcm:
            self.gesprochen = True
            self.ton.put_nowait(pcm)

    async def _erzeugen(self):
        ende = self.t + (STROM_MAX_S_SERVER if self.quelle == "server" else STROM_MAX_S)
        try:
            if self.quelle == "server":
                await self._erzeugen_server(ende)
            else:
                await self._erzeugen_el(ende)
        except asyncio.CancelledError:
            raise
        except Exception as ex:  # noqa: BLE001 - nie Inhalte ins Log
            print(f"echo-ton: geraet={self.did} strom {type(ex).__name__}", flush=True)
        finally:
            self.ton.put_nowait(None)
            with _lock:
                if _stroeme.get((self.did, self.runde)) is self:
                    _stroeme.pop((self.did, self.runde), None)

    async def _naechster(self, ende):
        """Naechster Text aus der Schlange, None = ende(); False = Frist abgelaufen."""
        try:
            return await asyncio.wait_for(self.texte.get(), max(0.1, ende - time.monotonic()))
        except asyncio.TimeoutError:
            print(f"echo-ton: geraet={self.did} strom ohne Ende", flush=True)
            return False

    async def _erzeugen_el(self, ende):
        """ElevenLabs: jeder Abschnitt einzeln, sobald er da ist."""
        while True:
            text = await self._naechster(ende)
            if not text:
                break
            if self.piper or not await self._abschnitt(text, ende):
                self.piper = True
                if not await self._ersatz(text):
                    break

    async def _erzeugen_server(self, ende):
        """4151: eigene Stimme - erster Abschnitt sofort, alles Weitere gesammelt und nach ende() als ein Abschnitt (bzw.
        so wenige Teile bis stimme_server.TEXT_MAX wie noetig). Kommt ende() nicht in der Frist, endet der Strom (wie oben)."""
        text = await self._naechster(ende)
        if not text:
            return
        for teil in stimme_server.teilen(text, stimme_server.TEXT_MAX):     # ein ueberlanger erster "Satz" ohne Satzzeichen
            if not await self._server_oder_ersatz(teil, ende):
                return
        rest, n = [], 0
        while True:
            text = await self._naechster(ende)
            if text is False:
                return
            if text is None:
                break
            if n < SERVER_REST_MAX:
                rest.append(text[:SERVER_REST_MAX - n])
                n += len(rest[-1]) + 1
        for teil in stimme_server.teilen(" ".join(rest), stimme_server.TEXT_MAX):
            if not await self._server_oder_ersatz(teil, ende):
                return

    async def _server_oder_ersatz(self, text, ende):
        """Ein Abschnitt ueber die eigene Stimme; ohne Ton Piper (dieser und alle weiteren Abschnitte, in Stuecken bis
        raum_stimme.TEXT_MAX) -> False, wenn auch das scheitert (der Strom endet)."""
        if not self.piper and await self._abschnitt_server(text, ende):
            return True
        self.piper = True
        for stueck in _piper_stuecke(text):
            if not await self._ersatz(stueck):
                return False
        return True

    async def _ersatz(self, text):
        """Abschnitt ohne ElevenLabs: Piper (falls an und die Stimme geladen ist) -> True; sonst Fehlerton, aber nur, wenn
        noch nichts gesprochen wurde -> False (der Strom endet)."""
        try:
            an = await run_in_threadpool(server_piper.aktiv)
        except Exception:  # noqa: BLE001 - Einstellungen nicht lesbar: wie aus
            an = False
        if an:
            t0 = time.monotonic()
            try:
                pcm = await run_in_threadpool(server_piper.sprechen, text)
            except server_piper.PiperFehler as ex:
                print(f"echo-ton: geraet={self.did} piper nein {ex.code}", flush=True)
            else:
                print(f"echo-ton: geraet={self.did} piper ok zeichen={len(text)} ms={round((time.monotonic() - t0) * 1000)}",
                      flush=True)
                self._legen(pcm)
                return True
        if not self.gesprochen:
            self._legen(FEHLERTON)
        return False

    async def _abschnitt(self, text, ende):
        """Einen Abschnitt ueber ElevenLabs holen und als 48 kHz in die Schlange legen -> True, wenn Ton kam."""
        did, uid = self.did, self.uid
        k = await run_in_threadpool(raum_stimme.konto, uid)
        if not k["key"]:
            return False
        z = await run_in_threadpool(raum_stimme.zaehler, uid)
        if raum_stimme._voll(k, z, len(text)):
            await run_in_threadpool(raum_stimme._fehler_merken, uid, "grenze")
            return False
        if not raum_stimme._belegen(did):
            return False
        t0 = time.monotonic()
        try:
            offen, it, erst = await run_in_threadpool(raum_stimme._oeffnen, did, k["key"], k["voice_id"], text, QUELL_RATE)
        except raum_stimme._Fehler as ex:                    # _oeffnen hat den Platz schon freigegeben
            ms = round((time.monotonic() - t0) * 1000)
            raum_stimme._log(did, len(text), ms, ms, ex.status, ex)
            await run_in_threadpool(raum_stimme._fehler_merken, uid, ex.code)
            return False
        erst_ms = round((time.monotonic() - t0) * 1000)
        try:
            await run_in_threadpool(raum_stimme._zaehlen, uid, len(text))   # je Abschnitt, sobald ElevenLabs liefert
        except Exception:  # noqa: BLE001
            print(f"echo-ton: geraet={did} zaehlen fehlgeschlagen", flush=True)
        await self._einlegen(offen, it, erst, ende, len(text), t0, erst_ms)
        return True

    async def _abschnitt_server(self, text, ende):
        """4151: einen Abschnitt ueber die eigene Stimme holen -> True, wenn Ton kam. Einstellung genau einmal gelesen."""
        did = self.did
        snap = await run_in_threadpool(stimme_server.stand)
        if snap is None or not raum_stimme._belegen(did):
            return False
        t0 = time.monotonic()
        try:
            offen, it, erst = await run_in_threadpool(raum_stimme._oeffnen_server, did, snap, text)
        except raum_stimme._Fehler as ex:                    # _oeffnen_server hat die Plaetze schon freigegeben
            ms = round((time.monotonic() - t0) * 1000)
            raum_stimme._log(did, len(text), ms, ms, ex.status, ex, quelle="server")
            return False
        erst_ms = round((time.monotonic() - t0) * 1000)
        await self._einlegen(offen, it, erst, ende, len(text), t0, erst_ms, quelle="server")
        return True

    async def _einlegen(self, offen, it, erst, ende, n, t0, erst_ms, quelle=""):
        """Ton eines Abschnitts (24 kHz) als 48 kHz in die Schlange legen, bis Ende, Frist oder Obergrenze."""
        did = self.did
        gesamt, rest = len(erst), (None, b"")
        try:
            teil, rest = verdoppeln(erst, rest)
            self._legen(teil)
            while time.monotonic() < ende and not offen.zu:
                ch = await run_in_threadpool(raum_stimme._weiter, it)
                if ch is None:
                    break
                gesamt += len(ch)
                if gesamt > raum_stimme.ANTWORT_MAX:
                    break
                teil, rest = verdoppeln(ch, rest)
                self._legen(teil)
            if rest[0] is not None:
                self._legen(struct.pack("<hh", rest[0], rest[0]))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - Abbruch mitten im Ton: das Gesagte bleibt kurz
            pass
        finally:
            offen.schliessen()
            raum_stimme._log(did, n, erst_ms, round((time.monotonic() - t0) * 1000), 200, quelle=quelle)


def _strom_antwort(e):
    """Abruf einer Strom-Adresse: WAV-Kopf sofort, dann der Ton, sobald er da ist. Messzeile beim ersten Ton
    (erstes_byte_ms = Abruf -> erstes Stueck; 0, wenn es schon vor dem Abruf bereitlag)."""
    st = e["strom"]
    st.abgeholt = True
    st._verfall.cancel()

    async def gen():
        erst = True
        try:
            yield WAV_KOPF
            while True:
                ch = await st.ton.get()
                if ch is None:
                    break
                if erst:
                    erst = False
                    _messen(e, "strom")
                yield ch
            if erst:
                _messen(e, "strom_leer")
        finally:
            st.abbrechen()
    return StreamingResponse(gen(), media_type="audio/wav", headers=_NO_STORE)
