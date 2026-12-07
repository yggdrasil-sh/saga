"""Ersatzstimme Piper im Saga-Container (Bugs-DB 3261; nur Vorbereitung, Branch piper-3261, nicht gemergt).

Fuer Echo-Dots (saga/echo_ton.py): Faellt ElevenLabs aus, spricht Piper den Antworttext auf dem Server - lokal, ohne
Netz. Ist Piper nicht eingerichtet, bleibt es beim festen Fehlerton.
Einschalten: Umgebungsvariable SAGA_PIPER_STIMME=<Stimme>, z. B. de_DE-thorsten-medium. Ohne die Variable ist alles aus
(verfuegbar() -> False, nichts wird importiert, kein Speicher belegt). Das Image enthaelt Piper und die Stimme nur, wenn es
mit --build-arg SAGA_PIPER=1 gebaut wurde (Dockerfile); sonst findet sich die Stimmendatei nicht und es bleibt beim Fehlerton.
Ablage (SAGA_PIPER_PFAD, Standard /opt/piper): lib/ (Python-Pakete, hinten an sys.path gehaengt - das Haupt-venv wird nie
veraendert), stimmen/<Stimme>.onnx und .onnx.json.
Ausgabe: PCM 48 kHz mono S16LE (wie echo_ton.FEHLERTON). Die Stimme liefert meist 22,05 kHz; umgerechnet wird mit numpy
(lineare Interpolation, fuer Sprache ausreichend, ohne ffmpeg).
Grenzen: hoechstens PARALLEL_MAX Synthesen gleichzeitig je Server (weitere warten WARTE_S, dann Fehlerton), ZEIT_S Obergrenze je
Satz (zwischen den Satz-Stuecken geprueft), AUDIO_MAX_S Obergrenze der Laenge. Text und Ton landen nie im Log."""
import os
import re
import sys
import threading
import time

import numpy as np

ZIEL_RATE = 48000
PARALLEL_MAX = 2
WARTE_S = 2.0
ZEIT_S = 10.0
AUDIO_MAX_S = 60.0
PFAD_STANDARD = "/opt/piper"
_NAME_RX = re.compile(r"[A-Za-z0-9_\-]{1,60}")

_sem = threading.BoundedSemaphore(PARALLEL_MAX)
_lade_lock = threading.Lock()
_stimme = {"name": None, "voice": None, "fehler": None}


class PiperFehler(Exception):
    """Piper konnte nicht sprechen (nicht eingerichtet, belegt, zu langsam, Fehler) - Aufrufer nimmt den Fehlerton."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def name():
    n = (os.environ.get("SAGA_PIPER_STIMME") or "").strip()
    return n if _NAME_RX.fullmatch(n) else ""


def pfad():
    return (os.environ.get("SAGA_PIPER_PFAD") or PFAD_STANDARD).rstrip("/") or PFAD_STANDARD


def _laden():
    """Stimme einmal laden (Faulheit: erst beim ersten Satz) -> PiperVoice oder PiperFehler."""
    n = name()
    if not n:
        raise PiperFehler("aus")
    with _lade_lock:
        if _stimme["name"] == n and _stimme["voice"] is not None:
            return _stimme["voice"]
        if _stimme["name"] == n and _stimme["fehler"]:
            raise PiperFehler(_stimme["fehler"])           # einmal gescheitert: nicht bei jedem Satz neu versuchen
        _stimme.update(name=n, voice=None, fehler=None)
        try:
            lib = os.path.join(pfad(), "lib")
            if os.path.isdir(lib) and lib not in sys.path:
                sys.path.append(lib)
            modell = os.path.join(pfad(), "stimmen", n + ".onnx")
            if not os.path.isfile(modell):
                raise PiperFehler("keine_stimme")
            try:
                from piper_tts import PiperVoice
            except ImportError as ex:
                raise PiperFehler("kein_piper") from ex
            try:                                           # onnxruntime: keine Telemetrie-Ereignisse
                import onnxruntime
                onnxruntime.disable_telemetry_events()
            except Exception:  # noqa: BLE001
                pass
            _stimme["voice"] = PiperVoice.load(modell)
        except PiperFehler as ex:
            _stimme["fehler"] = ex.code
            raise
        except Exception as ex:  # noqa: BLE001
            _stimme["fehler"] = "laden"
            print(f"server-piper: laden fehlgeschlagen {type(ex).__name__}", flush=True)
            raise PiperFehler("laden") from ex
        return _stimme["voice"]


def verfuegbar():
    """True, wenn SAGA_PIPER_STIMME gesetzt ist und die Stimme (samt Piper) sich laden laesst. Laedt beim ersten Aufruf."""
    if not name():
        return False
    try:
        _laden()
    except PiperFehler:
        return False
    return True


def auf_48k(pcm, rate):
    """PCM S16LE mono von <rate> auf 48 kHz (lineare Interpolation, numpy) -> bytes."""
    n = len(pcm) // 2
    if n == 0:
        return b""
    x = np.frombuffer(pcm[:n * 2], dtype="<i2")
    if rate == ZIEL_RATE:
        return x.tobytes()
    m = int(n * ZIEL_RATE / rate)
    pos = np.arange(m) * (rate / ZIEL_RATE)
    y = np.interp(pos, np.arange(n), x.astype(np.float32))
    return np.clip(np.rint(y), -32768, 32767).astype("<i2").tobytes()


def sprechen(text):
    """Text -> PCM 48 kHz mono S16LE (bytes). Blockiert (im Thread-Pool aufrufen). Wirft PiperFehler."""
    if not (text or "").strip():
        raise PiperFehler("leer")
    voice = _laden()
    if not _sem.acquire(timeout=WARTE_S):
        raise PiperFehler("belegt")
    try:
        ende = time.monotonic() + ZEIT_S
        teile, rate, sek = [], None, 0.0
        try:
            for ch in voice.synthesize(text):
                rate = ch.sample_rate
                b = ch.audio_int16_bytes
                teile.append(auf_48k(b, rate))
                sek += len(b) / 2 / rate
                if sek > AUDIO_MAX_S:
                    break
                if time.monotonic() > ende:
                    raise PiperFehler("zeit")
        except PiperFehler:
            raise
        except Exception as ex:  # noqa: BLE001
            print(f"server-piper: sprechen fehlgeschlagen {type(ex).__name__}", flush=True)
            raise PiperFehler("fehler") from ex
        pcm = b"".join(teile)
        if not pcm:
            raise PiperFehler("leer")
        return pcm
    finally:
        _sem.release()
