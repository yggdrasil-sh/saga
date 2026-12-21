"""Eigene Stimme: TTS-Server im eigenen Netz als dritter Anbieter fuer Raumdisplays und Echo-Dots (Ticket 4151).

Einstellung serverweit (Admin > KI-Assistent > "Eigene Stimme (Server im LAN)"), keine Migration: setting "stimme_server"
{url, pinned}. url leer = aus. Die Auswahl je Geraet steht in raum_device.einstellungen["stimme"] = "server"
(saga/raum_stimme.py). Der Dienst bietet POST <url>/tts-strom {"text"} -> rohes PCM S16LE mono 24 kHz, gestreamt
(Kopf X-Sample-Rate: 24000); er erzeugt nur eine Anfrage gleichzeitig, weitere warten bei ihm. Kein Schluessel, kein Login.

Adresse (norm_url): nur http/https, ohne Zugangsdaten, Query und Fragment, Port erlaubt, Host nur ASCII (Name oder
IP-Literal). Pfad: nur leer - Saga haengt /tts-strom selbst an; eine eingefuegte Adresse mit /tts-strom oder /tts am Ende
wird auf die Basis gekuerzt. Ein Praefix (z. B. /stimme/) geht bewusst nicht: weniger Spielraum fuer Pfad-Tricks
(%2e%2e, //, Backslash), und der Dienst laeuft an der Wurzel.

netguard (die Sicherheitsgrenze dieser Funktion):
- Beim Speichern wird der Name aufgeloest und die IPs werden festgehalten (pinned). Erlaubt sind NUR private Adressen im
  eigenen Netz: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16 und IPv6 ULA fc00::/7 (ip_erlaubt). Nie: oeffentliche Adressen,
  Loopback, Link-local (169.254/16, fe80::/10), Metadaten-Adressen (ai_stt.METADATA), Multicast, unspecified, CGNAT,
  Doku-Netze und reservierte Ziele des EchoMuse-Controllers (netguard.reserviert; reserviert_ok wird nie gesetzt).
  Loest der Name in eine nicht erlaubte Adresse auf (auch nur eine von mehreren), wird nicht gespeichert.
- Je Aufruf wird die Einstellung GENAU EINMAL gelesen (stand() -> Schnappschuss). Genau dieser Schnappschuss bestimmt
  Ziel-URL, ip_ok und den Anfrage-Hook - kein zweites Lesen zwischen Pruefung und Senden (Lehre TOCTOU aus Ticket 16).
  Aendert der Admin die Adresse, gilt sie ab dem naechsten Aufruf.
- Verbunden wird nur ueber netguard.GuardBackend: Name einmal aufloesen, JEDE Adresse muss festgehalten UND erlaubt sein
  (sonst netguard.Blocked, es geht nichts raus), verbunden wird genau mit der geprueften IP. Port und Host muessen dem
  Schnappschuss entsprechen.
- Keine Weiterleitungen (follow_redirects=False; 3xx ist ein Fehler des Anbieters), Hook je Anfrage: Schema, Host, Port
  wie eingetragen, Pfad genau /tts-strom, ohne Zugangsdaten. trust_env=False (kein Proxy aus der Umgebung).
- Nur Tests: SAGA_STIMME_SERVER_TEST=1 laesst zusaetzlich Loopback (127.0.0.0/8, ::1) zu - fuer die Attrappe der Testreihen.
  Produktiv ist die Variable nie gesetzt; ohne sie geht Loopback nie (auch nicht festgehalten).

Grenzen: hoechstens PARALLEL_MAX Aufrufe gleichzeitig serverweit (einer laeuft, einer wartet beim Dienst), dazu die Plaetze
je Display in raum_stimme. TEXT_MAX Zeichen je Anfrage (Grenze des Dienstes). Fristen: Verbindung VERBINDEN_S, erstes Byte
ERSTES_S (der Dienst laesst eine zweite Anfrage warten), gesamt GESAMT_S. Logzeilen nur mit Zahlen und Codes (raum_stimme._log
mit quelle=server), nie Text oder Adresse.

Umrechnung fuer Raumdisplays (Umrechner): Der ausgerollte Display-Client holt Ton von Saga nur in der Rate seiner lokalen
Stimme (Piper, 22050 Hz). Fuer rate 22050 rechnet Saga den 24-kHz-Strom des Dienstes beim Durchreichen um, gestreamt:
Stueck fuer Stueck, Zustand (ungerades Byte, Filter-Gedaechtnis, Phase) ueber Stueckgrenzen, nie der ganze Ton im Speicher.
Verfahren: FIR-Tiefpass (UM_TAPS Taps, Blackman-gefensterter sinc, Grenze UM_FC; bis 9 kHz flach, 11-12 kHz -24 bis -74 dB)
gegen Aliasing - die neue Nyquist-Grenze 11025 Hz liegt unter der alten 12000 Hz -, mittig ausgerichtet (Gruppenlaufzeit
wird verworfen, am Ende mit Nullen nachgeschoben), danach lineare Interpolation mit festem ganzzahligem Phasenzaehler
(Ausgabe k liegt bei Eingang k*160/147). N Eingangswerte ergeben genau ceil(N*147/160) Ausgangswerte, unabhaengig von der
Stueckelung (48000 Bytes -> 22050 Werte); das Ergebnis ist Byte fuer Byte gleich, egal wie der Strom zerteilt ankommt."""
import ipaddress
import os
import re
import socket
import threading
import time
from collections import deque
from urllib.parse import urlsplit

import httpx
import numpy as np

import auth
from saga import netguard
from saga.ai_stt import METADATA
from saga.core import t

SCHLUESSEL = "stimme_server"                 # setting
TEST_ENV = "SAGA_STIMME_SERVER_TEST"
PFAD = "/tts-strom"
RATE = 24000
TEXT_MAX = 1500                              # Zeichen je Anfrage (Grenze des Dienstes)
URL_MAX = 300
ERSTES_S, GESAMT_S, VERBINDEN_S = 8.0, 120.0, 3.0
PARALLEL_MAX = 2                             # serverweit: einer laeuft, einer wartet beim Dienst
TEST_TEXT, TEST_PRO_MIN = "Hallo.", 6
DISPLAY_RATE = 22050                         # Rate der lokalen Display-Stimme (Piper): Umrechner
UM_AUF, UM_AB = 147, 160                     # 22050 / 24000 = 147 / 160
UM_TAPS, UM_FC = 47, 10300.0                 # Tiefpass vor der Umrechnung (ungerade Tap-Zahl: ganzzahlige Laufzeit)
_LAN = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7"))
_LOOP = tuple(ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128"))
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOST_RX = re.compile(rf"{_LABEL}(?:\.{_LABEL})*")
_ENDUNGEN = (PFAD, "/tts")

_lock = threading.Lock()
_laufend = [0]
_test_rate = deque()


class Fehler(Exception):
    """Aufruf gescheitert: status (HTTP fuer den Aufrufer), code, phase, anbieter (Status des Dienstes)."""

    def __init__(self, status, code, anbieter=0, phase=""):
        super().__init__(code)
        self.status, self.code, self.anbieter, self.phase = status, code, anbieter, phase


def testmodus():
    return os.environ.get(TEST_ENV, "").strip() == "1"


def _ip(ip):
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0].strip("[]"))
    except ValueError:
        return None
    if a.version == 6 and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a


def _ipn(ip):
    a = _ip(ip)
    return str(a) if a is not None else ""


def ip_erlaubt(ip, test=None):
    """Nur private Adressen im eigenen Netz (siehe Kopf); im Testmodus zusaetzlich Loopback."""
    a = _ip(ip)
    if a is None or str(a) in METADATA:
        return False
    if (testmodus() if test is None else test) and any(a.version == n.version and a in n for n in _LOOP):
        return True
    if a.is_loopback or a.is_link_local or a.is_multicast or a.is_unspecified or netguard.is_public(a):
        return False
    return any(a.version == n.version and a in n for n in _LAN)


def norm_url(url):
    """Adresse vereinheitlichen -> (basis, fehler). Basis = schema://host[:port] ohne Pfad (siehe Kopf)."""
    u = str(url or "").strip()
    if len(u) > URL_MAX:
        return None, t("Adresse zu lang")
    if any(not 0x21 <= ord(ch) <= 0x7e for ch in u) or "\\" in u:
        return None, t("Adresse ungültig (z. B. http://stimme.lan:8003)")
    u = u.rstrip("/")
    for e in _ENDUNGEN:
        if u.endswith(e):
            u = u[: -len(e)].rstrip("/")
            break
    try:
        p = urlsplit(u)
        port = p.port                                     # wirft bei ungueltigem Port
    except ValueError:
        return None, t("Adresse ungültig (z. B. http://stimme.lan:8003)")
    host = (p.hostname or "").lower()
    if (p.scheme not in ("http", "https") or not host or p.username is not None or p.password is not None or "@" in p.netloc
            or p.query or p.fragment or "?" in u or "#" in u or p.path not in ("", "/")):
        return None, t("Adresse ungültig (z. B. http://stimme.lan:8003)")
    lit = _ip(host)
    if lit is None and not _HOST_RX.fullmatch(host):
        return None, t("Adresse ungültig (z. B. http://stimme.lan:8003)")
    h = f"[{lit}]" if lit is not None and lit.version == 6 else (str(lit) if lit is not None else host)
    return f"{p.scheme}://{h}" + (f":{port}" if port else ""), None


def _teile(basis):
    p = urlsplit(basis)
    return p.scheme, (p.hostname or "").lower(), p.port or (443 if p.scheme == "https" else 80)


def aufloesen(basis):
    """Name aufloesen und pruefen -> (ips, fehler). Alle Adressen muessen erlaubt sein."""
    _s, host, port = _teile(basis)
    try:
        infos = netguard.lookup(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        return [], t("Host „{host}“ nicht auflösbar", host=host)
    ips = []
    for i in infos:
        ip = _ipn(i[4][0])
        if ip and ip not in ips:
            ips.append(ip)
    if not ips:
        return [], t("Host „{host}“ nicht auflösbar", host=host)
    if any(not ip_erlaubt(ip) or netguard.reserviert(ip, port) for ip in ips):
        return ips, t("Nur Adressen im eigenen Netz (privat, z. B. 192.168.x.x oder 10.x.x.x). Öffentliche, Loopback-, Link-local- und Metadaten-Adressen gehen nicht.")
    return ips, None


def stand(c=None):
    """Schnappschuss der Einstellung fuer GENAU EINEN Aufruf -> {url, scheme, host, port, pinned} oder None (aus/ungueltig).
    Wird je Aufruf einmal gelesen und fuer Ziel, ip_ok und Hook benutzt (siehe Kopf)."""
    if c is None:
        c = auth.settings().get(SCHLUESSEL) or {}
    url = c.get("url") if isinstance(c, dict) else None
    if not url or not isinstance(url, str):
        return None
    basis, err = norm_url(url)
    if err or basis != url:
        return None
    pinned = tuple(_ipn(x) for x in (c.get("pinned") or []) if _ipn(x))
    if not pinned or not all(ip_erlaubt(x) for x in pinned):
        return None
    scheme, host, port = _teile(basis)
    return {"url": basis, "scheme": scheme, "host": host, "port": port, "pinned": frozenset(pinned)}


def bereit():
    return stand() is not None


def _ip_ok(snap):
    """ip_ok(ip, host, port) fuer netguard.GuardBackend: nur Host und Port des Schnappschusses, nur festgehaltene und
    erlaubte IPs."""
    host, port, pinned = snap["host"].strip("[]"), snap["port"], snap["pinned"]

    def ok(ip, h, p):
        if str(h or "").lower().strip("[]") != host:
            return False
        try:
            if int(p) != port:
                return False
        except (TypeError, ValueError):
            return False
        return _ipn(ip) in pinned and ip_erlaubt(ip)
    return ok


def _hook(snap):
    """event_hook: jede Anfrage nur an Schema, Host, Port und Pfad des Schnappschusses, ohne Zugangsdaten."""
    key = (snap["scheme"], snap["host"].strip("[]"), snap["port"])

    def pruefen(req):
        x = req.url
        if ((x.scheme, (x.host or "").lower().strip("[]"), x.port or (443 if x.scheme == "https" else 80)) != key
                or x.userinfo or x.path != PFAD):
            raise httpx.UnsupportedProtocol("nicht erlaubt")
    return pruefen


def belegen():
    """Serverweiten Platz belegen -> True/False."""
    with _lock:
        if _laufend[0] >= PARALLEL_MAX:
            return False
        _laufend[0] += 1
        return True


def frei():
    with _lock:
        _laufend[0] = max(0, _laufend[0] - 1)


def _blockiert(ex):
    seen = 0
    while ex is not None and seen < 8:
        if isinstance(ex, (netguard.Blocked, httpx.UnsupportedProtocol)):
            return True
        ex = ex.__cause__ or ex.__context__
        seen += 1
    return False


def oeffnen(snap, text, offen):
    """POST <url>/tts-strom {"text"} (blockierend, im Threadpool) -> (Iterator der Bytes, erstes Stueck). offen bekommt cl und r
    (raum_stimme._Offen bzw. ein Objekt mit diesen Feldern), damit der Aufrufer genau einmal schliesst. Wirft Fehler;
    Meldungen und Log nennen nie Text, Adresse oder Ausnahmetexte."""
    try:
        cl = netguard.guarded_client(_ip_ok(snap), follow_redirects=False, trust_env=False,
                                     event_hooks={"request": [_hook(snap)]},
                                     timeout=httpx.Timeout(ERSTES_S, connect=VERBINDEN_S, write=ERSTES_S, pool=ERSTES_S))
    except RuntimeError:
        raise Fehler(502, "anbieter") from None
    offen.cl = cl
    try:
        req = cl.build_request("POST", snap["url"] + PFAD, json={"text": text},
                               headers={"Accept": "audio/*", "Accept-Encoding": "identity", "User-Agent": "Saga-Raum"})
        offen.r = r = cl.send(req, stream=True)
    except (httpx.ConnectTimeout, httpx.PoolTimeout):
        raise Fehler(504, "zeit", phase="verbindung") from None
    except httpx.TimeoutException:
        raise Fehler(504, "zeit", phase="kopf") from None
    except (httpx.HTTPError, netguard.Blocked) as ex:
        raise Fehler(502, "anbieter", phase="blockiert" if _blockiert(ex) else "verbindung") from None
    if r.status_code != 200:
        raise Fehler(502, "anbieter", anbieter=r.status_code, phase="kopf")
    sr = (r.headers.get("x-sample-rate") or "").strip()
    if sr and sr != str(RATE):
        raise Fehler(502, "anbieter", anbieter=200, phase="format")
    it = r.iter_raw()
    try:
        erst = b""
        while not erst:
            erst = next(it, None)
            if erst is None:
                raise Fehler(502, "anbieter", anbieter=200, phase="ton")
    except httpx.TimeoutException:
        raise Fehler(504, "zeit", anbieter=200, phase="ton") from None
    except (httpx.HTTPError, OSError):
        raise Fehler(502, "anbieter", anbieter=200, phase="ton") from None
    return it, erst


class _Zu:
    """Halter fuer cl/r beim Verbindungstest (ohne Plaetze je Display)."""
    cl = r = None

    def schliessen(self):
        for x in (self.r, self.cl):
            try:
                if x is not None:
                    x.close()
            except Exception:  # noqa: BLE001 - Aufraeumen darf nie werfen
                pass


# --- Admin (admin.py /settings/ai/stimme-server) -----------------------------------------------------------------------------
def admin_view():
    c = auth.settings().get(SCHLUESSEL) or {}
    return {"url": c.get("url") or "", "pinned": list(c.get("pinned") or []), "bereit": stand(c) is not None}


def admin_speichern(url):
    """-> (ok, Meldung). Leer = aus. Sonst normalisieren, aufloesen, nur private Adressen festhalten."""
    url = str(url or "").strip()
    if not url:
        auth.save_setting(SCHLUESSEL, {"url": "", "pinned": []})
        return True, t("Gespeichert. Die eigene Stimme ist aus.")
    basis, err = norm_url(url)
    if err:
        return False, err
    ips, err = aufloesen(basis)
    if err:
        return False, err
    auth.save_setting(SCHLUESSEL, {"url": basis, "pinned": ips})
    return True, t("Gespeichert. Saga verbindet sich nur mit {ips}.", ips=", ".join(ips[:4]))


def admin_testen(url):
    """Verbindungstest mit der Adresse aus dem Formular (ungespeichert, gleiche Regeln): kurzer Satz an /tts-strom, nur das
    erste Ton-Stueck lesen, Verbindung schliessen -> (ok, Meldung). TEST_PRO_MIN je Minute, serverweiter Platz."""
    now = time.monotonic()
    with _lock:
        while _test_rate and _test_rate[0] <= now - 60.0:
            _test_rate.popleft()
        if len(_test_rate) >= TEST_PRO_MIN:
            return False, t("Zu viele Versuche – bitte kurz warten.")
        _test_rate.append(now)
    url = str(url or "").strip()
    if not url:
        return False, t("Keine Adresse eingetragen.")
    basis, err = norm_url(url)
    if err:
        return False, err
    ips, err = aufloesen(basis)
    if err:
        return False, err
    _s, host, port = _teile(basis)
    snap = {"url": basis, "scheme": _s, "host": host, "port": port, "pinned": frozenset(ips)}
    if not belegen():
        return False, t("Die eigene Stimme ist gerade belegt – bitte gleich noch einmal.")
    zu = _Zu()
    t0 = time.monotonic()
    try:
        oeffnen(snap, TEST_TEXT, zu)
    except Fehler as ex:
        ms = round((time.monotonic() - t0) * 1000)
        print(f"stimme: display=test zeichen={len(TEST_TEXT)} erstes_byte_ms={ms} gesamt_ms={ms} status={ex.status} grund={ex.code}"
              + (f" phase={ex.phase}" if ex.phase else "") + (f" anbieter_status={ex.anbieter}" if ex.anbieter else "")
              + " quelle=server", flush=True)
        if ex.code == "zeit":
            return False, t("✗ Keine Antwort in der Frist ({ms} ms).", ms=ms)
        if ex.phase == "blockiert":
            return False, t("✗ Verbindung nicht erlaubt – Adresse prüfen und neu speichern.")
        if ex.anbieter and ex.anbieter != 200:
            return False, t("✗ Der Dienst antwortet mit Fehler {code}.", code=ex.anbieter)
        return False, t("✗ Nicht erreichbar oder unerwartete Antwort.")
    finally:
        zu.schliessen()
        frei()
    ms = round((time.monotonic() - t0) * 1000)
    print(f"stimme: display=test zeichen={len(TEST_TEXT)} erstes_byte_ms={ms} gesamt_ms={ms} status=200 quelle=server", flush=True)
    return True, t("✓ Verbunden: erster Ton nach {ms} ms.", ms=ms)


def teilen(text, n):
    """Text in so wenige Teile wie noetig, je hoechstens n Zeichen, moeglichst an Satzgrenzen (sonst an Leerzeichen)."""
    text = " ".join(str(text or "").split())
    if len(text) <= n:
        return [text] if text else []
    saetze = re.split(r"(?<=[.!?…])\s+", text)
    out, cur = [], ""
    for s in saetze:
        while len(s) > n:                                  # ein Satz laenger als n: am letzten Leerzeichen davor teilen
            cut = s.rfind(" ", 0, n + 1)
            cut = cut if cut > 0 else n
            if cur:
                out.append(cur)
                cur = ""
            out.append(s[:cut].strip())
            s = s[cut:].strip()
        if not s:
            continue
        if cur and len(cur) + 1 + len(s) > n:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}" if cur else s
    if cur:
        out.append(cur)
    return [x for x in out if x]


def _fir():
    k = np.arange(UM_TAPS) - (UM_TAPS - 1) / 2
    h = np.sinc(2 * UM_FC / RATE * k) * np.blackman(UM_TAPS)
    return h / h.sum()


_FIR = _fir()


class Umrechner:
    """PCM S16LE mono 24000 -> 22050 Hz, gestreamt (siehe Kopf). dazu(stueck) -> bytes (auch b""), schluss() -> Rest."""

    def __init__(self):
        self.ueber = b""                                # ungerades Byte aus dem vorigen Stueck
        self.gedaechtnis = np.zeros(UM_TAPS - 1)        # letzte Eingangswerte fuer den Filter (anfangs Stille)
        self.verwerfen = (UM_TAPS - 1) // 2             # Gruppenlaufzeit: so viele gefilterte Werte am Anfang weglassen
        self.y = np.zeros(0)                            # gefilterte Werte ab Index self.basis (nur der noch noetige Rest)
        self.basis = 0
        self.ny = 0                                     # gefilterte Werte insgesamt (mittig ausgerichtet)
        self.n_ein = 0                                  # Eingangswerte insgesamt
        self.k = 0                                      # naechster Ausgangswert
        self.fertig = False

    def _filtern(self, x):
        buf = np.concatenate((self.gedaechtnis, x))
        z = np.convolve(buf, _FIR, mode="valid")        # len(x) Werte, kausal
        self.gedaechtnis = buf[len(buf) - (UM_TAPS - 1):]
        if self.verwerfen:
            weg = min(self.verwerfen, len(z))
            z = z[weg:]
            self.verwerfen -= weg
        if len(z):
            self.y = np.concatenate((self.y, z))
            self.ny += len(z)

    def _ausgeben(self, kend):
        if kend <= self.k:
            return b""
        p = np.arange(self.k, kend, dtype=np.int64) * UM_AB
        i = p // UM_AUF
        fr = (p % UM_AUF) / UM_AUF
        j = np.minimum(i + 1, self.ny - 1)
        a, b = self.y[i - self.basis], self.y[j - self.basis]
        out = a + (b - a) * fr
        self.k = kend
        neu = (kend * UM_AB) // UM_AUF                  # erster Eingangswert, den der naechste Ausgangswert braucht
        if neu > self.basis:
            self.y = self.y[neu - self.basis:]
            self.basis = neu
        return np.clip(np.rint(out), -32768, 32767).astype("<i2").tobytes()

    def dazu(self, stueck):
        if self.fertig or not stueck:
            return b""
        daten = self.ueber + bytes(stueck)
        n = len(daten) // 2
        self.ueber = daten[n * 2:]
        if n == 0:
            return b""
        self.n_ein += n
        self._filtern(np.frombuffer(daten[:n * 2], dtype="<i2").astype(np.float64))
        if self.ny < 2:
            return b""
        return self._ausgeben(-(-(self.ny - 1) * UM_AUF // UM_AB))   # alle k mit k*160 < (ny-1)*147: Nachbarwert da

    def schluss(self):
        if self.fertig:
            return b""
        self.fertig = True
        if self.n_ein == 0:
            return b""
        self._filtern(np.zeros((UM_TAPS - 1) // 2))     # Laufzeit nachschieben (Stille): danach ny == n_ein
        return self._ausgeben(-(-self.n_ein * UM_AUF // UM_AB))     # alle k mit k*160 < N*147
