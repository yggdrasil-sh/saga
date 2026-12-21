"""Eigene Stimme (Ticket 4151, saga/stimme_server.py, saga/raum_stimme.py): TTS-Server im LAN als dritter Anbieter.

Die Reihe startet zwei Attrappen auf Loopback: A (HK_FAKESTIMME_PORT, Standard 18294) wie der Dienst (POST /tts-strom ->
PCM 24 kHz gestreamt, GET / -> {ok}) und B (Port A-1) als "anderes Ziel" (zaehlt nur Aufrufe). Der Server braucht
SAGA_STIMME_SERVER_TEST=1 (innen.sh setzt es fuer diese Reihe), sonst nimmt er Loopback nie an. Kein Aufruf ins Netz.

Prueft:
- Regeln (im Prozess): ip_erlaubt (nur privat; nie oeffentlich, Loopback ohne Testschalter, Link-local, Metadaten,
  Multicast, unspecified, CGNAT), norm_url (Endungen, Zugangsdaten, Pfad, Query, Port, Host), teilen (Satzgrenzen).
- Admin (Port ADMIN, Formular mit CSRF): Nicht-Admin und ohne CSRF aendern nichts; oeffentliche Adresse, Metadaten-Adresse,
  Adresse mit Zugangsdaten abgelehnt; private Adresse gespeichert und festgehalten; Verbindungstest (erster Ton in ms, Fehler
  mit Status) ohne Speichern; 6 Tests je Minute; Seite zeigt die Karte.
- Je Display: PUT/GET "server" (bereit), Konto-GET mit server.bereit, /zustand: anbieter elevenlabs, raten [22050, 24000],
  quelle server (Kompatibilitaet mit dem ausgerollten Client); ohne Adresse lokal.
- Umrechner 24000 -> 22050 (im Prozess): Sinus 440 Hz in zufaelligen Stueckgroessen (1, 3, 4097 ...) -> Laenge genau
  ceil(N*147/160), Frequenz (FFT-Spitze, Nulldurchgaenge), Amplitude, Ergebnis unabhaengig von der Stueckelung, Aliasing
  (11,5 kHz) gedaempft, kurze und ungerade Eingaben. Ueber den Endpunkt: rate 22050 -> audio/L16 22050, umgerechnet wie im
  Prozess; rate 24000 -> unveraendert.
- POST /api/raum/v1/stimme bei "server" (rate 24000): PCM unveraendert durch, Pfad /tts-strom und {"text"} an der Attrappe, kein
  Schluessel, kein Zaehler; andere Rate -> 400 anfrage ohne Aufruf; 500 / Weiterleitung (B bekommt nichts) / leer / falsche
  X-Sample-Rate -> 502 anbieter; zu langsam -> 504 zeit; Abbruch durch das Display beendet den Aufruf; serverweit 2
  gleichzeitig (drei Displays -> 429 zu_viele); keine Adresse -> 409 aus.
- netguard im Prozess: TOCTOU (Einstellung zwischen Lesen und Senden geaendert -> nur das alte Ziel, genau ein Lesen),
  Hook (anderer Port, Pfad, Zugangsdaten), Name loest anders auf als festgehalten -> blockiert, nichts gesendet.
- Logzeilen nur Zahlen und Codes mit quelle=server, ohne Text und Adresse.
Aufruf (Testumgebung): tools/testumgebung/umgebung.sh lauf server <slot> raumdisplay_stimme_server.py
Wegwerf-Konten sv-*; raeumt auf und stellt die Einstellung wieder her."""
import http.client
import http.server
import json
import os
import re
import socket
import socketserver
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ki as K  # noqa: E402

import auth  # noqa: E402
import httpx  # noqa: E402
import numpy as np  # noqa: E402
from db import connect  # noqa: E402
from saga import netguard, raum, raum_stimme, stimme_server as SS  # noqa: E402

A, ADM = "sv-anna", "sv-admin"
USERS = (A, ADM)
PORT = int(os.environ.get("HK_FAKESTIMME_PORT", "18294"))
PORT_B = PORT - 1
URL_A, URL_B = f"http://127.0.0.1:{PORT}", f"http://127.0.0.1:{PORT_B}"
PCM = bytes((i * 11) % 256 for i in range(9600))
SINUS = (10000 * np.sin(2 * np.pi * 440 * np.arange(24000) / 24000)).astype("<i2").tobytes()   # 1 s 440 Hz bei 24 kHz
SINUS_STUECKE = (1, 3, 4097, 777, 2, 12001)           # krumme Stuecke der Attrappe, Rest am Ende
STIMME = "/api/raum/v1/stimme"
MARK = "svm" + os.urandom(3).hex() + "x"           # Text-Kanarie fuers Log
res = K.res

calls, calls_b, lock = [], [], threading.Lock()
ende_gesehen = threading.Event()


def ok(n, c, info=""):
    K.ok(n if c else f"{n} -- {str(info)[:700]}", c)


# --- Attrappen -----------------------------------------------------------------------------------------------------------------
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        b = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        text = body.get("text", "")
        with lock:
            calls.append({"path": self.path, "body": body, "hdr": {k.lower(): v for k, v in self.headers.items()}})
        if "#E500" in text:
            return self.fail(500)
        if "#REDIR" in text:
            self.send_response(302)
            self.send_header("Location", f"{URL_B}/tts-strom")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if "#LANGSAM" in text:
            time.sleep(SS.ERSTES_S + 2.0)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("X-Sample-Rate", "16000" if "#RATE" in text else "24000")
        self.end_headers()
        try:
            if "#LEER" in text:
                return
            if "#ENDLOS" in text:
                for _ in range(300):
                    self.wfile.write(b"\x00" * 2000)
                    self.wfile.flush()
                    time.sleep(0.1)
                return
            if "#SINUS" in text:
                i = 0
                for g in SINUS_STUECKE + (len(SINUS),):
                    self.wfile.write(SINUS[i:i + g])
                    self.wfile.flush()
                    i += g
                    time.sleep(0.01)
                return
            pause = 1.0 if "#GLEICH" in text else 0.03
            for i in range(0, len(PCM), 3200):
                self.wfile.write(PCM[i:i + 3200])
                self.wfile.flush()
                time.sleep(pause)
        except (BrokenPipeError, ConnectionResetError, OSError):
            ende_gesehen.set()

    def fail(self, code):
        b = b"boom"
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


class HB(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _alles(self):
        n = int(self.headers.get("content-length") or 0)
        self.rfile.read(n)
        with lock:
            calls_b.append(self.path)
        self.send_response(500)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST = _alles


class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def n_a():
    with lock:
        return len(calls)


def n_b():
    with lock:
        return len(calls_b)


def letzter():
    with lock:
        return dict(calls[-1]) if calls else {}


# --- Hilfen ----------------------------------------------------------------------------------------------------------------------
def bearer(tok):
    return {"Authorization": "Bearer " + tok}


def roh(path, hdr, body=None, method="POST", timeout=40):
    c = http.client.HTTPConnection(K.B_.hostname, K.B_.port, timeout=timeout)
    h = {"Host": K.HOST}
    h.update(hdr)
    raw = None
    if body is not None:
        h["Content-Type"] = "application/json"
        raw = json.dumps(body)
    c.request(method, path, body=raw, headers=h)
    r = c.getresponse()
    data = r.read()
    hd = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, data, hd


def stimme(tok, text, rate=24000):
    st, data, hd = roh(STIMME, bearer(tok), {"text": text, "rate": rate})
    try:
        return st, json.loads(data), hd
    except ValueError:
        return st, data, hd


def dsp(m, did, body=None):
    return K.req(m, f"/api/settings/raum/{did}/stimme", K.ck(A), body)


def zustand(tok):
    return K.req("GET", "/api/raum/v1/zustand?kann=stimme", hdr=bearer(tok))[1].get("stimme")


def einstellung():
    return auth.settings(fresh=True).get(SS.SCHLUESSEL) or {}


def cleanup():
    from saga.userdata import delete_user_data
    for u in USERS:
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)
    with connect() as c, c:
        c.execute("DELETE FROM raum_device WHERE uid LIKE 'sv-%'")
        c.execute("DELETE FROM user_kv WHERE uid LIKE 'sv-%'")


def log_text():
    lg = os.environ.get("SAGA_SERVER_LOG")
    if not lg or not os.path.exists(lg):
        return None
    with open(lg, encoding="utf-8", errors="replace") as f:
        return f.read()


# --- Teile -----------------------------------------------------------------------------------------------------------------------
def part_regeln():
    test = SS.testmodus()
    ok(f"Testschalter in dieser Reihe gesetzt ({SS.TEST_ENV})", test)
    for ip, soll in (("10.0.0.5", True), ("172.16.5.4", True), ("192.168.0.10", True), ("fd12::5", True), ("::ffff:10.0.0.5", True),
                     ("1.2.3.4", False), ("169.254.169.254", False), ("169.254.1.1", False), ("100.100.100.200", False),
                     ("fd00:ec2::254", False), ("fe80::1", False), ("100.64.0.1", False), ("224.0.0.1", False), ("0.0.0.0", False),
                     ("::", False), ("198.51.100.7", False), ("2001:db8::1", False), ("172.32.0.1", False), ("unsinn", False)):
        ok(f"ip_erlaubt({ip}) = {soll}", SS.ip_erlaubt(ip, test=False) is soll)
    ok("Loopback ohne Testschalter nie", not SS.ip_erlaubt("127.0.0.1", test=False) and not SS.ip_erlaubt("::1", test=False)
       and not SS.ip_erlaubt("::ffff:127.0.0.1", test=False))
    ok("Loopback nur mit Testschalter", SS.ip_erlaubt("127.0.0.1", test=True))
    ok("Metadaten-Adresse auch mit Testschalter nie", not SS.ip_erlaubt("169.254.169.254", test=True))
    alt = os.environ.pop(SS.TEST_ENV, None)
    try:
        ips, err = SS.aufloesen(URL_A)
        ok(f"ohne Testschalter: Loopback-Adresse beim Speichern abgelehnt ({err})", bool(err), ips)
        ok("ohne Testschalter: gespeicherte Loopback-Einstellung gilt nicht (stand None)",
           SS.stand({"url": URL_A, "pinned": ["127.0.0.1"]}) is None)
        ok("ohne Testschalter: localhost abgelehnt", bool(SS.aufloesen(f"http://localhost:{PORT}")[1]))
    finally:
        if alt is not None:
            os.environ[SS.TEST_ENV] = alt
    for u, soll in (("http://10.0.0.5:8003", "http://10.0.0.5:8003"), ("http://10.0.0.5:8003/", "http://10.0.0.5:8003"),
                    ("http://10.0.0.5:8003/tts-strom", "http://10.0.0.5:8003"), ("http://10.0.0.5:8003/tts", "http://10.0.0.5:8003"),
                    ("  HTTP://Stimme.LAN:8003/  ", "http://stimme.lan:8003"), ("https://stimme.lan", "https://stimme.lan"),
                    ("http://[fd00::5]:8003", "http://[fd00::5]:8003")):
        b, err = SS.norm_url(u)
        ok(f"norm_url({u!r}) -> {soll} ({b}, {err})", b == soll and err is None)
    for u in ("ftp://10.0.0.5", "http://user:pw@10.0.0.5:8003", "http://user@10.0.0.5:8003", "http://@10.0.0.5", "http://10.0.0.5:8003/x",
              "http://10.0.0.5:8003/x/tts-strom", "http://10.0.0.5:8003/%2e%2e/tts-strom", "http://10.0.0.5:8003?a=1",
              "http://10.0.0.5:8003#f", "http://10.0.0.5:99999", "http://10.0.0.5\\@evil.example", "http:///x", "10.0.0.5:8003",
              "http://stim me.lan", "http://stimme.lan\n:8003", "http://st\u00e4mme.lan", "http://-x.lan", "http://" + "a" * 300 + ".lan",
              "javascript:alert(1)", ""):
        b, err = SS.norm_url(u)
        ok(f"norm_url({u[:60]!r}) abgelehnt ({b})", b is None and err)
    lang = " ".join(f"Satz Nummer {i} hat ein paar Woerter mehr." for i in range(80))
    teile = SS.teilen(lang, SS.TEXT_MAX)
    ok(f"teilen: so wenige Teile wie noetig, je <= {SS.TEXT_MAX}, an Satzgrenzen ({[len(x) for x in teile]})",
       len(teile) == -(-len(lang) // SS.TEXT_MAX) and all(len(x) <= SS.TEXT_MAX and x.endswith(".") for x in teile)
       and " ".join(teile) == lang, [len(x) for x in teile])
    ok("teilen: kurzer Text bleibt ein Teil", SS.teilen("Hallo. Welt.", 1500) == ["Hallo. Welt."])
    w = "x" * 40
    t2 = SS.teilen(" ".join([w] * 100), 500)
    ok("teilen: Satz ohne Satzzeichen an Leerzeichen", all(len(x) <= 500 for x in t2) and " ".join(t2) == " ".join([w] * 100), [len(x) for x in t2])


def part_admin(adm, nu):
    ad = K.AD_

    def roh_admin(cookie, body):
        c = http.client.HTTPConnection(ad.hostname, ad.port, timeout=30)
        h = {"Accept-Language": "de", "Content-Type": "application/x-www-form-urlencoded"}
        if cookie:
            h["Cookie"] = "hk_admin=" + cookie
        c.request("POST", "/settings/ai/stimme-server", body=body, headers=h)
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def seite():
        return adm.go("/settings/ai")[1]

    def flash(html):
        i = html.find('id="stimme-server"')
        m = re.search(r'<p class="adm-flash (ok|err)" role="status">([^<]*)</p>', html[i:i + 4000]) if i >= 0 else None
        return (m.group(1), m.group(2)) if m else (None, "")

    auth.save_setting(SS.SCHLUESSEL, {"url": "", "pinned": []})
    s = roh_admin(nu.cookie, "csrf=" + nu.tok + "&action=save&url=" + URL_A)
    ok(f"Nicht-Admin: keine Aenderung ({s})", s in (303, 401, 403) and not einstellung().get("url"))
    s = roh_admin(adm.cookie, "action=save&url=" + URL_A)
    ok(f"ohne CSRF: keine Aenderung ({s})", s in (303, 400, 403) and not einstellung().get("url"))
    html = seite()
    ok("Seite zeigt die Karte 'Eigene Stimme (Server im LAN)' (aus)", 'id="stimme-server"' in html and "Eigene Stimme (Server im LAN)" in html
       and 'action="/settings/ai/stimme-server"' in html)
    for name, u in (("oeffentliche Adresse", "http://1.2.3.4:8003"), ("Metadaten-Adresse", "http://169.254.169.254"),
                    ("Zugangsdaten in der Adresse", f"http://u:p@127.0.0.1:{PORT}"), ("Pfad", f"{URL_A}/anders"),
                    ("Link-local", "http://[fe80::1]:8003")):
        s, _ = adm.go("/settings/ai/stimme-server", {"action": "save", "url": u})
        art, msg = flash(seite())
        ok(f"Speichern {name}: abgelehnt, nichts gespeichert ({s}, {art}: {msg[:80]})", s == 303 and art == "err" and not einstellung().get("url"), msg)
    s, _ = adm.go("/settings/ai/stimme-server", {"action": "save", "url": "http://10.0.0.5:8003/tts-strom"})
    e = einstellung()
    ok(f"private Adresse gespeichert, Basis ohne Endung, IP festgehalten ({e})", s == 303 and e.get("url") == "http://10.0.0.5:8003"
       and e.get("pinned") == ["10.0.0.5"], e)
    html = seite()
    ok("Seite: Eingerichtet mit festgehaltener Adresse", "Eingerichtet: Saga verbindet sich nur mit 10.0.0.5." in html, flash(html))
    n0 = n_a()
    s, _ = adm.go("/settings/ai/stimme-server", {"action": "test", "url": URL_A})
    art, msg = flash(seite())
    c = letzter()
    ok(f"Verbindungstest: erster Ton in ms, ein Aufruf mit kurzem Satz ({art}: {msg})", art == "ok" and re.search(r"nach \d+ ms", msg)
       and n_a() == n0 + 1 and c.get("path") == "/tts-strom" and c.get("body") == {"text": SS.TEST_TEXT}, (msg, c))
    ok("Verbindungstest speichert nichts", einstellung().get("url") == "http://10.0.0.5:8003")
    n0b = n_b()
    adm.go("/settings/ai/stimme-server", {"action": "test", "url": URL_B})
    art, msg = flash(seite())
    ok(f"Verbindungstest gegen Fehler 500: err mit Status ({art}: {msg})", art == "err" and "500" in msg and n_b() == n0b + 1, msg)
    adm.go("/settings/ai/stimme-server", {"action": "test", "url": "http://1.2.3.4:8003"})
    art, msg = flash(seite())
    ok(f"Verbindungstest oeffentliche Adresse: abgelehnt ohne Aufruf ({art})", art == "err" and "eigenen Netz" in msg, msg)
    s, _ = adm.go("/settings/ai/stimme-server", {"action": "save", "url": URL_A})
    e = einstellung()
    ok(f"Attrappe (Loopback, Testschalter) gespeichert ({e})", e.get("url") == URL_A and e.get("pinned") == ["127.0.0.1"], e)
    gesehen = []
    for _ in range(SS.TEST_PRO_MIN):
        adm.go("/settings/ai/stimme-server", {"action": "test", "url": URL_A})
        art, msg = flash(seite())
        gesehen.append(art)
        if "Zu viele" in msg:
            break
    ok(f"Verbindungstest hoechstens {SS.TEST_PRO_MIN} je Minute ({gesehen})", "Zu viele" in msg and len(gesehen) <= SS.TEST_PRO_MIN, gesehen)
    time.sleep(K.WAIT)


def part_einstellung(did, tok):
    s, d = dsp("PUT", did, {"stimme": "server"})
    ok(f"Display auf server: bereit ({s})", s == 200 and d == {"stimme": "server", "bereit": True}, d)
    s, d = dsp("GET", did)
    ok(f"GET: server, bereit ({s})", s == 200 and d == {"stimme": "server", "bereit": True}, d)
    k = K.req("GET", "/api/settings/raum/stimme", K.ck(A))[1]
    ok(f"Konto-GET: server.bereit und elevenlabs unveraendert ({k.get('server')})", k.get("server") == {"bereit": True}
       and k["elevenlabs"]["has_key"] is False, k)
    st = zustand(tok)
    ok(f"/zustand: anbieter elevenlabs (Kompatibilitaet), raten [22050, 24000], quelle server ({st})",
       st == {"anbieter": "elevenlabs", "raten": [22050, 24000], "quelle": "server"}, st)


def part_strom(tok):
    n0 = n_a()
    text = f"Hallo {MARK}, das ist ein Satz."
    st, data, hd = stimme(tok, text)
    c = letzter()
    ok(f"Strom 200, PCM unveraendert, audio/L16 24 kHz ({st}, {len(data) if isinstance(data, bytes) else data})",
       st == 200 and data == PCM and hd.get("content-type") == "audio/L16; rate=24000; channels=1" and hd.get("cache-control") == "no-store", hd)
    ok(f"Attrappe: Pfad /tts-strom, nur {{text}}, kein Schluessel ({c.get('path')}, {c.get('body')})", n_a() == n0 + 1
       and c["path"] == "/tts-strom" and c["body"] == {"text": text} and "xi-api-key" not in c["hdr"] and "authorization" not in c["hdr"], c)
    z = K.req("GET", "/api/settings/raum/stimme", K.ck(A))[1]["elevenlabs"]["zaehler"]
    ok(f"kein Zeichenzaehler ({z})", z["tag"] == 0 and z["monat"] == 0, z)
    for rate in (16000, 44100, 22051, "22050", "24000"):
        st, d, _ = stimme(tok, "Kurz.", rate)
        ok(f"Rate {rate!r} bei server -> 400 anfrage ({st})", st == 400 and d == {"fehler": "anfrage"}, d)
    st, d, _ = stimme(tok, "a" * 601)
    ok(f"Text zu lang -> 400 ({st})", st == 400, d)
    ok("nichts davon an die Attrappe", n_a() == n0 + 1, n_a() - n0)



def _umrechnen(daten, stuecke):
    u, out, i = SS.Umrechner(), b"", 0
    for g in stuecke:
        out += u.dazu(daten[i:i + g])
        i += g
    return out + u.dazu(daten[i:]) + u.schluss()


def _spitze_hz(pcm, rate):
    y = np.frombuffer(pcm, "<i2").astype(float)
    return float(np.argmax(np.abs(np.fft.rfft(y)))) * rate / len(y)


def part_umrechnen():
    """Umrechner 24000 -> 22050 im Prozess (stimme_server.Umrechner)."""
    import random
    rnd = random.Random(4151)
    ganz = _umrechnen(SINUS, ())
    y = np.frombuffer(ganz, "<i2")
    ok(f"Umrechner: 1 s (48000 Bytes) -> 22050 Werte ({len(y)})", len(y) == 22050, len(y))
    ok(f"Umrechner: FFT-Spitze 440 Hz ({_spitze_hz(ganz, 22050)})", abs(_spitze_hz(ganz, 22050) - 440) <= 1)
    nd = int(np.sum(np.diff(np.signbit(y[100:-100]).astype(np.int8)) != 0))
    ok(f"Umrechner: Nulldurchgaenge passend zu 440 Hz ({nd})", abs(nd - 880 * (len(y) - 200) / 22050) <= 3, nd)
    amp = int(np.abs(y[1000:-1000]).max())
    ok(f"Umrechner: Amplitude erhalten ({amp})", 9800 <= amp <= 10100, amp)
    ok("Umrechner: Anfang ohne Versatz (erster Wert ~0, wie der Eingang)", abs(int(y[0])) <= 50, int(y[0]))
    for runde in range(5):
        st = [1, 3, 4097] + [rnd.randint(1, 6000) for _ in range(40)]
        rnd.shuffle(st)
        out = _umrechnen(SINUS, st)
        ok(f"Umrechner: zufaellige Stuecke (Runde {runde + 1}) -> Byte fuer Byte gleich ({len(out) // 2} Werte)", out == ganz,
           (len(out), len(ganz)))
    out = _umrechnen(SINUS, [1] * 999 + [3] * 333)
    ok("Umrechner: viele 1- und 3-Byte-Stuecke -> gleich", out == ganz)
    for n_b in (0, 1, 2, 3, 45, 47, 48, 320, 24691, 48001):
        d = bytes(rnd.randrange(256) for _ in range(n_b))
        n = n_b // 2
        soll = -(-n * 147 // 160)
        o1, o2 = _umrechnen(d, ()), _umrechnen(d, [1] * min(n_b, 400) + [7] * 50)
        ok(f"Umrechner: {n_b} Bytes -> {soll} Werte, Stueckelung egal ({len(o1) // 2}, {len(o2) // 2})",
           len(o1) == 2 * soll and o1 == o2, (len(o1), len(o2)))
    hoch = (10000 * np.sin(2 * np.pi * 11500 * np.arange(24000) / 24000)).astype("<i2").tobytes()
    yh = np.frombuffer(_umrechnen(hoch, ()), "<i2").astype(float)
    verh = float(np.sqrt((yh[1000:-1000] ** 2).mean()) / (10000 / np.sqrt(2)))
    ok(f"Umrechner: 11,5 kHz (wuerde auf 10,55 kHz falten) stark gedaempft ({verh:.4f})", verh < 0.02, verh)
    voll = (np.where(np.arange(24000) % 40 < 20, 32767, -32768)).astype("<i2").tobytes()
    yv = np.frombuffer(_umrechnen(voll, ()), "<i2")
    ok(f"Umrechner: Vollaussteuerung ohne Ueberlauf (Rechteck, {int(yv.min())}..{int(yv.max())})",
       len(yv) == 22050 and int(yv.max()) <= 32767 and int(yv.min()) >= -32768 and int(yv.max()) > 30000)
    u = SS.Umrechner()
    ok("Umrechner: nach schluss() nichts mehr", u.dazu(SINUS[:4800]) and u.schluss() is not None and u.dazu(SINUS) == b""
       and u.schluss() == b"")


def part_umrechnen_endpunkt(tok):
    n0 = n_a()
    st, data, hd = stimme(tok, "Ein Ton #SINUS.", 22050)
    ok(f"rate 22050: 200, audio/L16 22050 ({st}, {hd.get('content-type')})",
       st == 200 and hd.get("content-type") == "audio/L16; rate=22050; channels=1", hd)
    ok(f"rate 22050: 1 s Eingang -> 44100 Bytes ({len(data) if isinstance(data, bytes) else data})",
       isinstance(data, bytes) and len(data) == 44100)
    ok("rate 22050: gleich der Umrechnung im Prozess (Stueckelung der Attrappe egal)",
       isinstance(data, bytes) and data == _umrechnen(SINUS, ()))
    ok(f"rate 22050: FFT-Spitze 440 Hz ({_spitze_hz(data, 22050) if isinstance(data, bytes) and data else '-'})",
       isinstance(data, bytes) and len(data) > 0 and abs(_spitze_hz(data, 22050) - 440) <= 1)
    st, data, hd = stimme(tok, "Ein Ton #SINUS.", 24000)
    ok(f"rate 24000: unveraendert durchgereicht ({st}, {len(data) if isinstance(data, bytes) else data})",
       st == 200 and data == SINUS and hd.get("content-type") == "audio/L16; rate=24000; channels=1", hd)
    ok("je Rate genau ein Aufruf an die Attrappe, Text unveraendert", n_a() == n0 + 2
       and calls[-1]["body"] == {"text": "Ein Ton #SINUS."}, n_a() - n0)

def part_fehler(tok):
    for marke, code, fehler in (("#E500", 502, "anbieter"), ("#LEER", 502, "anbieter"), ("#RATE", 502, "anbieter")):
        n0 = n_a()
        st, d, _ = stimme(tok, "Fehler " + marke)
        ok(f"Dienst {marke} -> {code} {fehler} ({st})", st == code and d == {"fehler": fehler} and n_a() == n0 + 1, d)
    n0, nb0 = n_a(), n_b()
    st, d, _ = stimme(tok, "Weiter #REDIR")
    time.sleep(0.3)
    ok(f"Weiterleitung -> 502 anbieter, nicht verfolgt (B bekommt nichts) ({st})", st == 502 and d == {"fehler": "anbieter"}
       and n_a() == n0 + 1 and n_b() == nb0, (d, n_b() - nb0))
    t0 = time.time()
    st, d, _ = stimme(tok, "Zu langsam #LANGSAM")
    dt = time.time() - t0
    ok(f"zu langsam -> 504 zeit nach ca. {SS.ERSTES_S:g} s ({st}, {dt:.1f} s)", st == 504 and d == {"fehler": "zeit"}
       and SS.ERSTES_S - 0.5 < dt < SS.ERSTES_S + 1.8, (d, dt))
    time.sleep(2.5)
    st, d, _ = stimme(tok, "Wieder gut")
    ok(f"danach sind die Plaetze frei ({st})", st == 200, d)


def part_abbruch(tok):
    ende_gesehen.clear()
    c = http.client.HTTPConnection(K.B_.hostname, K.B_.port, timeout=30)
    c.request("POST", STIMME, body=json.dumps({"text": "Endlos #ENDLOS", "rate": 24000}),
              headers=dict(bearer(tok), **{"Host": K.HOST, "Content-Type": "application/json"}))
    r = c.getresponse()
    erst = r.read(500)
    ok(f"Abbruch: Strom beginnt ({r.status}, {len(erst)} Bytes)", r.status == 200 and len(erst) > 0)
    c.close()
    ok("Abbruch: der Aufruf an den Dienst wird beendet", ende_gesehen.wait(8), "Attrappe sah kein Trennen")
    time.sleep(1.0)
    st, d, _ = stimme(tok, "Nach dem Abbruch")
    ok(f"nach dem Abbruch Plaetze frei ({st})", st == 200, d)


def part_parallel(toks):
    out = []

    def lauf(tk):
        out.append(stimme(tk, "Gleichzeitig #GLEICH")[0])
    ts = [threading.Thread(target=lauf, args=(tk,)) for tk in toks[:2]]
    for x in ts:
        x.start()
    time.sleep(0.8)
    st, d, hd = stimme(toks[2], "Dritte")
    ok(f"serverweit {SS.PARALLEL_MAX} gleichzeitig: drittes Display 429 zu_viele mit Retry-After ({st})",
       st == 429 and d == {"fehler": "zu_viele"} and hd.get("retry-after"), d)
    for x in ts:
        x.join()
    ok(f"die beiden anderen laufen durch ({out})", out == [200, 200], out)
    st, d, _ = stimme(toks[2], "Danach")
    ok(f"danach frei ({st})", st == 200, d)


def part_netguard():
    """Im Prozess der Reihe (gleicher Code wie im Server)."""
    did = 990451
    # TOCTOU: Einstellung zwischen Lesen und Senden geaendert -> nur das gelesene Ziel, genau ein Lesen
    cfg_a, cfg_b = {"url": URL_A, "pinned": ["127.0.0.1"]}, {"url": URL_B, "pinned": ["127.0.0.1"]}
    lesen, orig = [], auth.settings

    def gefaelscht(fresh=False):
        d = dict(orig(fresh))
        lesen.append(1)
        d[SS.SCHLUESSEL] = cfg_a if len(lesen) == 1 else cfg_b
        return d
    n0, nb0 = n_a(), n_b()
    auth.settings = gefaelscht
    try:
        snap = SS.stand()
        ok("Schnappschuss zeigt auf A", snap and snap["url"] == URL_A)
        ok("Admin aendert die Adresse (jedes weitere Lesen ergaebe B)", SS.stand() and SS.stand()["url"] == URL_B)
        del lesen[1:]
        raum_stimme._belegen(did)
        offen, it, erst = raum_stimme._oeffnen_server(did, snap, "TOCTOU Satz")
        rest = b"".join(iter(lambda: raum_stimme._weiter(it), None))
        offen.schliessen()
    finally:
        auth.settings = orig
    ok(f"TOCTOU: gesendet an A, nichts an B, Einstellung beim Senden nicht neu gelesen ({n_a() - n0}, {n_b() - nb0}, {len(lesen)})",
       n_a() == n0 + 1 and n_b() == nb0 and len(lesen) == 1 and erst + rest == PCM, (n_a() - n0, n_b() - nb0, len(lesen)))
    ok("Plaetze danach frei", raum_stimme._gleich.get(did) is None and SS._laufend[0] == 0, (raum_stimme._gleich.get(did), SS._laufend))
    # Hook: nur Schema, Host, Port und Pfad des Schnappschusses, ohne Zugangsdaten
    hk = SS._hook(SS.stand({"url": URL_A, "pinned": ["127.0.0.1"]}))
    for name, u in (("anderer Port", f"{URL_B}/tts-strom"), ("anderer Pfad", f"{URL_A}/tts"), ("Zugangsdaten", f"http://u:p@127.0.0.1:{PORT}/tts-strom"),
                    ("anderer Host", f"http://localhost:{PORT}/tts-strom"), ("https statt http", f"https://127.0.0.1:{PORT}/tts-strom")):
        try:
            hk(httpx.Request("POST", u))
            ok(f"Hook lehnt ab: {name}", False)
        except httpx.UnsupportedProtocol:
            ok(f"Hook lehnt ab: {name}", True)
    try:
        hk(httpx.Request("POST", f"{URL_A}/tts-strom"))
        ok("Hook laesst das eingetragene Ziel zu", True)
    except httpx.UnsupportedProtocol:
        ok("Hook laesst das eingetragene Ziel zu", False)
    # Name loest beim Verbinden anders auf als festgehalten -> blockiert, nichts gesendet
    alt_res = netguard.resolve

    def aufl(ips):
        return lambda host, port, timeout=None: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]
    for name, pinned, jetzt in (("andere Adresse", ["127.0.0.2"], ["127.0.0.1"]), ("zusaetzliche Adresse", ["127.0.0.1"], ["127.0.0.1", "10.0.0.9"]),
                                ("jetzt oeffentlich", ["127.0.0.1"], ["1.2.3.4"])):
        snap = {"url": f"http://stimme.test:{PORT}", "scheme": "http", "host": "stimme.test", "port": PORT, "pinned": frozenset(pinned)}
        n0 = n_a()
        netguard.resolve = aufl(jetzt)
        try:
            raum_stimme._belegen(did)
            try:
                raum_stimme._oeffnen_server(did, snap, "Rebinding")
                ex = None
            except raum_stimme._Fehler as e:
                ex = e
        finally:
            netguard.resolve = alt_res
        ok(f"Rebinding ({name}): 502 anbieter, phase blockiert, nichts gesendet ({ex and (ex.code, ex.phase)})",
           ex is not None and ex.status == 502 and ex.phase == "blockiert" and n_a() == n0, ex and ex.phase)
    ok("Plaetze nach Fehlern frei", raum_stimme._gleich.get(did) is None and SS._laufend[0] == 0, (raum_stimme._gleich.get(did), SS._laufend))
    # Schnappschuss mit nicht erlaubter IP wird gar nicht erst gebildet (Handeingriff in die DB)
    ok("stand(): Metadaten-IP festgehalten -> None", SS.stand({"url": "http://169.254.169.254", "pinned": ["169.254.169.254"]}) is None)
    ok("stand(): nicht normalisierte Adresse -> None", SS.stand({"url": URL_A + "/x", "pinned": ["127.0.0.1"]}) is None)
    ok("stand(): ohne festgehaltene IP -> None", SS.stand({"url": URL_A, "pinned": []}) is None)


def part_aus(did, tok, adm):
    adm.go("/settings/ai/stimme-server", {"action": "save", "url": ""})
    ok("Adresse geleert: aus", einstellung() == {"url": "", "pinned": []} or not einstellung().get("url"), einstellung())
    time.sleep(K.WAIT)
    st = zustand(tok)
    ok(f"ohne Adresse: /zustand lokal ({st})", st and st.get("anbieter") == "lokal" and "quelle" not in st, st)
    n0 = n_a()
    s, d, _ = stimme(tok, "Hallo")
    ok(f"ohne Adresse: 409 aus ohne Aufruf ({s})", s == 409 and d == {"fehler": "aus"} and n_a() == n0, d)
    s, d = dsp("GET", did)
    ok(f"ohne Adresse: bereit false ({d})", s == 200 and d == {"stimme": "server", "bereit": False}, d)


def part_log():
    lg = log_text()
    if lg is None:
        K.ok("Server-Log geprueft (uebersprungen: SAGA_SERVER_LOG fehlt)", True)
        return
    ok("Log ohne Text (Kanarie)", MARK not in lg)
    zeilen = [x for x in lg.splitlines() if "stimme: display=" in x and "quelle=server" in x]
    rx = re.compile(r"stimme: display=(?:\d+|test) zeichen=\d+ erstes_byte_ms=\d+ gesamt_ms=\d+ status=\d+"
                    r"(?: grund=[a-z_]+)?(?: phase=[a-z]+)?(?: anbieter_status=\d+)? quelle=server$")
    ok(f"Logzeilen mit quelle=server im festen Format ({len(zeilen)})", len(zeilen) > 5 and all(rx.search(x) for x in zeilen),
       [x for x in zeilen if not rx.search(x)][:3])
    ok("Logzeilen ohne Adresse", not any(str(PORT) in x or "127.0.0.1" in x for x in zeilen))
    ok("Zeitueberschreitung im Log", any("status=504 grund=zeit" in x for x in zeilen))
    ok("Weiterleitung im Log als anbieter_status=302", any("grund=anbieter phase=kopf anbieter_status=302" in x for x in zeilen))


def main():
    prev = auth.settings(fresh=True)
    pv_raum = dict(prev.get("raum") or auth.DEFAULTS["raum"])
    pv_sts = dict(prev.get(SS.SCHLUESSEL) or auth.DEFAULTS[SS.SCHLUESSEL])
    cleanup()
    srv = Srv(("127.0.0.1", PORT), H)
    srv_b = Srv(("127.0.0.1", PORT_B), HB)
    for s in (srv, srv_b):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        auth.create_user(A, K.PW, A)
        auth.create_user(ADM, K.PW, ADM, is_admin=True)
        cur = dict(auth.settings(fresh=True).get("raum") or auth.DEFAULTS["raum"])
        cur.update(enabled=True, groups=[], api_key="")
        auth.save_setting("raum", cur)
        time.sleep(K.WAIT)
        devs = [raum.anlegen(A, f"Raum {i}") for i in range(3)]
        (did, tok), (did2, tok2), (did3, tok3) = devs
        K.test_flush()
        part_regeln()
        part_umrechnen()
        part_admin(K.Admin(ADM), K.Admin(A))
        part_einstellung(did, tok)
        for d_ in (did2, did3):
            dsp("PUT", d_, {"stimme": "server"})
        part_strom(tok)
        part_umrechnen_endpunkt(tok)
        part_fehler(tok)
        part_abbruch(tok)
        part_parallel([tok, tok2, tok3])
        part_netguard()
        part_aus(did, tok, K.Admin(ADM))
        part_log()
    finally:
        srv.shutdown()
        srv_b.shutdown()
        auth.save_setting("raum", dict(pv_raum, api_key=""))
        auth.save_setting(SS.SCHLUESSEL, pv_sts)
        cleanup()
    print(f"\nRaumdisplay eigene Stimme (4151) {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER", flush=True)
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
