"""Ersatzstimme Piper im Container (Bugs-DB 3261).

Fuer Echo-Dots (saga/echo_ton.py): Faellt ElevenLabs aus, spricht Piper den Antworttext auf dem Server - lokal, ohne Netz.
Ist Piper aus oder die Stimme nicht da, bleibt es beim festen Fehlerton.

Programm: im Image (piper-tts mit onnxruntime, schlank nach /opt/piper/lib, SAGA_PIPER_LIB; hinten an sys.path gehaengt, das
Haupt-venv bleibt unberuehrt; docker/piper_install.sh). Die STIMME ist nicht im Image: Admin > KI-Assistent > "Ersatzstimme
Piper (lokal)". Der Schalter (Einstellung echo_piper.enabled) startet beim Einschalten den Download der festgelegten Stimme
(feste Revision und sha256) nach STATE_DIR/piper/ - im Datenvolumen, nicht in der Container-Schicht.
Aktiv = Schalter an UND Stimme vorhanden (Datei erst nach bestandener Pruefsumme umbenannt) UND Programm ladbar.
Zustaende (status()): aus | fehlt | laedt | bereit | fehler. Ausschalten behaelt die Datei (63 MB; Wiedereinschalten ohne neuen
Download), "Stimme loeschen" im Admin entfernt sie.

Download: im Hintergrund-Thread, nie in der Anfrage. Genau ein Lauf: Prozess-Sperre (threading.Lock) und Sperrdatei (flock,
gilt auch bei mehreren Prozessen). Erst in <Datei>.teil schreiben, sha256 und Groesse pruefen, dann umbenennen; jeder Fehler
(Verbindung, Statuscode, Groesse, Pruefsumme, Zeit) raeumt .teil weg. Quelle nur huggingface.co und *.hf.co (https, Weiterleitungen
je Schritt geprueft, hoechstens 4, nur oeffentliche Adressen ueber netguard); keine Zugangsdaten. Grenzen: Groesse genau wie
festgelegt, GESAMT_S Sekunden. Nur Tests: SAGA_PIPER_TEST_URL (http, Loopback, mit Port) ersetzt die Quelle.

Sprechen: Text -> PCM 48 kHz mono S16LE (numpy, lineare Interpolation, ohne ffmpeg). Hoechstens PARALLEL_MAX Saetze gleichzeitig
(weitere warten WARTE_S, dann Fehlerton), ZEIT_S Obergrenze (zwischen den Satz-Stuecken geprueft), AUDIO_MAX_S Laenge.
Text und Ton landen nie im Log."""
import fcntl
import hashlib
import os
import sys
import threading
import time
from urllib.parse import urljoin, urlsplit

import httpx
import numpy as np

import auth
from saga import netguard
from saga.core import STATE_DIR

ZIEL_RATE = 48000
PARALLEL_MAX = 2
WARTE_S = 2.0
ZEIT_S = 10.0
AUDIO_MAX_S = 60.0
STIMME = "de_DE-thorsten-medium"
REV = "7e394cbe8861b97c4b4bccbae60f2ce57dcd916f"            # rhasspy/piper-voices, feste Revision
QUELLE = f"https://huggingface.co/rhasspy/piper-voices/resolve/{REV}/de/de_DE/thorsten/medium/{STIMME}"
DATEIEN = ((".onnx.json", "e5bb7410dcbbcc0be6f4544f6bc66612b315ab5cb3099ec44bb46d860bc7cca9", 6455),
           (".onnx", "fd270eb3d1ebf91d763f8a0f949b1b1bebdfefaea18c3aaf8577dd34536e064f", 63221984))
GESAMT_S = 900.0
MAX_SPRUENGE = 4
TEST_URL_ENV = "SAGA_PIPER_TEST_URL"
LIB_STANDARD = "/opt/piper/lib"

_sem = threading.BoundedSemaphore(PARALLEL_MAX)
_lade_lock = threading.Lock()
_stimme = {"voice": None, "fehler": None}
_lock = threading.Lock()
_dl = {"laeuft": False, "bytes": 0, "fehler": None}


class PiperFehler(Exception):
    """Piper konnte nicht sprechen (aus, keine Stimme, belegt, zu langsam, Fehler) - Aufrufer nimmt den Fehlerton."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _DlFehler(Exception):
    pass


# --- Ablage und Zustand ------------------------------------------------------------------------------------------------------
def ordner():
    return os.path.join(STATE_DIR, "piper")


def _pfad(ext, teil=False):
    return os.path.join(ordner(), STIMME + ext + (".teil" if teil else ""))


def lib_pfad():
    return os.environ.get("SAGA_PIPER_LIB") or LIB_STANDARD


def eingeschaltet():
    return bool((auth.settings().get("echo_piper") or {}).get("enabled"))


def stimme_da():
    """Beide Dateien da und in der festgelegten Groesse (umbenannt wird erst nach bestandener Pruefsumme)."""
    try:
        return all(os.path.getsize(_pfad(ext)) == groesse for ext, _sha, groesse in DATEIEN)
    except OSError:
        return False


def _sperrdatei():
    return os.path.join(ordner(), ".laedt")


def _fremd_laeuft():
    """Haelt jemand (auch ein anderer Prozess) die Sperre? flock gilt je geoeffneter Datei, daher auch im eigenen Prozess."""
    try:
        fd = os.open(_sperrdatei(), os.O_RDWR)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def _teil_bytes():
    n = 0
    for ext, _sha, _g in DATEIEN:
        try:
            n += os.path.getsize(_pfad(ext, True))
        except OSError:
            pass
    return n


def status():
    """-> {an, zustand, bytes, total, prozent, fehler, programm, name}; Zustand aus | fehlt | laedt | bereit | fehler."""
    total = sum(g for _e, _s, g in DATEIEN)
    an = eingeschaltet()
    laedt = _dl["laeuft"] or _fremd_laeuft()
    da = stimme_da()
    if laedt:
        z, n = "laedt", max(_dl["bytes"], _teil_bytes())
    elif da:
        z, n = ("bereit" if an else "aus"), total
    elif _dl["fehler"]:
        z, n = "fehler", 0
    else:
        z, n = ("fehlt" if an else "aus"), 0
    return {"an": an, "zustand": z, "bytes": min(n, total), "total": total, "prozent": min(100, int(n * 100 / total)),
            "fehler": _dl["fehler"] if z == "fehler" else None, "stimme_da": da, "programm": programm_da(), "name": STIMME}


def aktiv():
    """Schalter an, Stimme geprueft da. (Das Programm wird erst beim Sprechen geladen; fehlt es, bleibt es beim Fehlerton.)"""
    return eingeschaltet() and stimme_da()


def _lib_einhaengen():
    lib = lib_pfad()
    if os.path.isdir(lib) and lib not in sys.path:
        sys.path.append(lib)


def programm_da():
    import importlib.util
    _lib_einhaengen()
    try:
        return importlib.util.find_spec("piper_tts") is not None
    except (ImportError, ValueError):
        return False


# --- Download ------------------------------------------------------------------------------------------------------------------
def _test_basis():
    u = os.environ.get(TEST_URL_ENV, "")
    if u:
        try:
            p = urlsplit(u)
            if p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost", "::1") and p.port:
                return u.rstrip("/")
        except ValueError:
            pass
    return ""


def _quelle(ext):
    b = _test_basis()
    return f"{b}/{STIMME}{ext}" if b else QUELLE + ext


def _host_ok(host, test):
    h = (host or "").lower()
    if test:
        return h in ("127.0.0.1", "localhost", "::1")
    return h == "huggingface.co" or h.endswith(".huggingface.co") or h.endswith(".hf.co")


def _hole(url, teil, sha, groesse, ende, zaehler):
    """Eine Datei nach <teil> holen (blockierend). Wirft _DlFehler(code). Weiterleitungen werden je Schritt geprueft."""
    test = bool(_test_basis())
    for _ in range(MAX_SPRUENGE + 1):
        u = urlsplit(url)
        if u.username or u.password or u.scheme != ("http" if test else "https") or not _host_ok(u.hostname, test):
            raise _DlFehler("quelle")
        host = (u.hostname or "").lower()

        def ok(ip, h, _port, host=host):
            if str(h or "").lower().strip("[]") != host:
                return False
            return str(ip) in ("127.0.0.1", "::1") if test else netguard.is_public(ip)
        try:
            cl = netguard.guarded_client(ok, follow_redirects=False, trust_env=False,
                                         timeout=httpx.Timeout(30.0, connect=10.0), headers={"User-Agent": "Saga-Piper", "Accept-Encoding": "identity"})
        except RuntimeError:
            raise _DlFehler("verbindung") from None
        try:
            with cl, cl.stream("GET", url) as r:
                if r.status_code in (301, 302, 303, 307, 308):
                    ziel = r.headers.get("location") or ""
                    url = urljoin(url, ziel)
                    continue
                if r.status_code != 200:
                    raise _DlFehler("http")
                cl_len = r.headers.get("content-length")
                if cl_len and cl_len.isdigit() and int(cl_len) != groesse:
                    raise _DlFehler("groesse")
                h = hashlib.sha256()
                n = 0
                with open(teil, "wb") as f:
                    for ch in r.iter_raw():
                        n += len(ch)
                        if n > groesse:
                            raise _DlFehler("groesse")
                        if time.monotonic() > ende:
                            raise _DlFehler("zeit")
                        h.update(ch)
                        f.write(ch)
                        zaehler(len(ch))
                if n != groesse:
                    raise _DlFehler("groesse")
                if h.hexdigest() != sha:
                    raise _DlFehler("pruefsumme")
                return
        except _DlFehler:
            raise
        except httpx.TimeoutException:
            raise _DlFehler("zeit") from None
        except (httpx.HTTPError, netguard.Blocked, OSError):
            raise _DlFehler("verbindung") from None
    raise _DlFehler("umleitung")


def _zaehlen(k):
    _dl["bytes"] += k


def _lauf(fd):
    ende = time.monotonic() + GESAMT_S
    try:
        for ext, sha, groesse in DATEIEN:
            _hole(_quelle(ext), _pfad(ext, True), sha, groesse, ende, _zaehlen)
        for ext, _sha, _g in DATEIEN:                           # erst jetzt - nach bestandener Pruefung beider Dateien - umbenennen
            os.replace(_pfad(ext, True), _pfad(ext))
        with _lade_lock:
            _stimme.update(voice=None, fehler=None)
        print("server-piper: stimme geladen", flush=True)
    except _DlFehler as ex:
        _dl["fehler"] = str(ex)
        print(f"server-piper: download fehlgeschlagen {ex}", flush=True)
    except Exception as ex:  # noqa: BLE001 - nie Inhalte ins Log
        _dl["fehler"] = "platte" if isinstance(ex, OSError) else "fehler"
        print(f"server-piper: download fehlgeschlagen {type(ex).__name__}", flush=True)
    finally:
        for ext, _sha, _g in DATEIEN:
            try:
                os.remove(_pfad(ext, True))
            except OSError:
                pass
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
            _dl["laeuft"] = False


def starten():
    """Download der Stimme im Hintergrund starten -> "gestartet" | "laeuft" | "bereit". Doppelter Start (Doppelklick, zweiter
    Prozess) startet nichts Neues."""
    with _lock:
        if _dl["laeuft"]:
            return "laeuft"
        if stimme_da():
            return "bereit"
        os.makedirs(ordner(), exist_ok=True)
        fd = os.open(_sperrdatei(), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return "laeuft"
        _dl.update(laeuft=True, bytes=0, fehler=None)
        threading.Thread(target=_lauf, args=(fd,), daemon=True, name="piper-download").start()
    return "gestartet"


def loeschen():
    """Stimme entfernen -> True; waehrend eines Downloads False."""
    with _lock:
        if _dl["laeuft"] or _fremd_laeuft():
            return False
        for ext, _sha, _g in DATEIEN:
            for teil in (False, True):
                try:
                    os.remove(_pfad(ext, teil))
                except OSError:
                    pass
        _dl["fehler"] = None
    freigeben()
    return True


def freigeben():
    """Geladene Stimme aus dem Speicher nehmen (Ausschalten, Loeschen)."""
    with _lade_lock:
        _stimme.update(voice=None, fehler=None)


# --- Sprechen ------------------------------------------------------------------------------------------------------------------
def _laden():
    """Stimme einmal laden (erst beim ersten Satz) -> PiperVoice oder PiperFehler."""
    if not eingeschaltet():
        raise PiperFehler("aus")
    with _lade_lock:
        if _stimme["voice"] is not None and stimme_da():
            return _stimme["voice"]
        if _stimme["fehler"]:
            raise PiperFehler(_stimme["fehler"])            # einmal gescheitert: nicht bei jedem Satz neu versuchen
        try:
            if not stimme_da():
                raise PiperFehler("keine_stimme")
            _lib_einhaengen()
            try:
                from piper_tts import PiperVoice
            except ImportError as ex:
                raise PiperFehler("kein_piper") from ex
            try:                                           # onnxruntime: keine Telemetrie-Ereignisse
                import onnxruntime
                onnxruntime.disable_telemetry_events()
            except Exception:  # noqa: BLE001
                pass
            _stimme["voice"] = PiperVoice.load(_pfad(".onnx"))
        except PiperFehler as ex:
            if ex.code != "keine_stimme":
                _stimme["fehler"] = ex.code
            raise
        except Exception as ex:  # noqa: BLE001
            _stimme["fehler"] = "laden"
            print(f"server-piper: laden fehlgeschlagen {type(ex).__name__}", flush=True)
            raise PiperFehler("laden") from ex
        return _stimme["voice"]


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
        teile, sek = [], 0.0
        try:
            for ch in voice.synthesize(text):
                b = ch.audio_int16_bytes
                teile.append(auf_48k(b, ch.sample_rate))
                sek += len(b) / 2 / ch.sample_rate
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
