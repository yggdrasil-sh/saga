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
Stueck der Stimme bereit>" (Feldtest)."""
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

from saga import echo, raum_stimme, server_piper

router = APIRouter()

PFAD = "/api/echo/v1/ton/"
GUELTIG_S = 60.0
MAX_OFFEN = 200
RATE = (60, 60.0)                       # je Absender und Minute
QUELL_RATE, ZIEL_RATE = 24000, 48000
WAV_KOPF = (b"RIFF" + b"\xff\xff\xff\xff" + b"WAVE" + b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, ZIEL_RATE, ZIEL_RATE * 2, 2, 16)
            + b"data" + b"\xff\xff\xff\xff")
_NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

_lock = threading.Lock()
_offen = {}                             # token -> {did, uid, text, art, bis, runde}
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
    """Einmal-Adresse fuer eine Antwort -> URL. art "stimme" (ElevenLabs, sonst Fehlerton) oder "fehler" (nur der Ton)."""
    tok = secrets.token_urlsafe(16)
    now = time.monotonic()
    with _lock:
        for k in [k for k, v in _offen.items() if v["bis"] < now]:
            _offen.pop(k, None)
        while len(_offen) >= MAX_OFFEN:
            _offen.pop(next(iter(_offen)))
        _offen[tok] = {"did": dev["id"], "uid": dev["uid"], "text": (text or "")[:raum_stimme.TEXT_MAX], "art": art,
                       "bis": now + GUELTIG_S, "runde": runde, "sprache": sprache, "t": now}
    return f"{echo.basis_ton()}{PFAD}{tok}.wav"


def verwerfen(did, runde=None):
    """Offene Adressen eines Geraets (bzw. einer Runde) ungueltig machen - Abbruch der Runde (Barge-in)."""
    with _lock:
        for k in [k for k, v in _offen.items() if v["did"] == did and (runde is None or v["runde"] == runde)]:
            _offen.pop(k, None)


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
    try:
        pcm = await run_in_threadpool(server_piper.sprechen, text)
    except server_piper.PiperFehler as ex:
        print(f"echo-ton: geraet={did} piper nein {ex.code}", flush=True)
        _messen(e, "fehlerton")
        return _wav(FEHLERTON)
    print(f"echo-ton: geraet={did} piper ok zeichen={len(text)} ms={round((time.monotonic() - t0) * 1000)}", flush=True)
    _messen(e, "piper")
    return _wav(pcm)


async def _stimme(e):
    """ElevenLabs (Konto des Besitzers) -> WAV 48 kHz gestreamt; jeder Fehler vor dem ersten Ton -> Piper, sonst Fehlerton."""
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
    ende = t0 + raum_stimme.GESAMT_S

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
            raum_stimme._log(did, len(text), erst_ms, round((time.monotonic() - t0) * 1000), 200)
    return StreamingResponse(strom(), media_type="audio/wav", headers=_NO_STORE)
