"""Diktat-Dienst, Randfaelle (2633) - alles im Prozess, ohne Saga-Server:
- eine Antwort, die nur Byte fuer Byte kommt, endet fuer den Arbeits-Thread selbst an der Gesamtfrist; danach sind alle
  Plaetze wieder frei;
- Metadaten-Adressen auch in IPv6 eingebettet nie;
- Hostnamen mit Umlauten (IDNA) passen zur Verbindung; ein Name, den httpx anders liest als der Aufloeser, bleibt gesperrt.
Aufruf: PYTHONPATH=tests/pgshim:. python tests/diktat_dienst.py"""
import os
import socket
import sys
import threading
import time

IDN = "w\u00f6rter.example.test"
IDNA = IDN.encode("idna").decode()
SCHARF = "fa\u00df.example.test"
# Sandbox-Modus der Testumgebung: die Test-Namen loesen nur in diesem Prozess auf
if os.environ.get("SAGA_SANDBOX", "").strip() == "1":
    os.environ["SAGA_SANDBOX_ALLOW"] = ",".join([x for x in [os.environ.get("SAGA_SANDBOX_ALLOW", "").strip()] if x]
                                                + [f"{n}:*" for n in (IDN, IDNA, "fass.example.test", "xn--fa-hia.example.test")])

import httpx  # noqa: E402

from saga import ai_stt  # noqa: E402

res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c or info == "" else f"-> {str(info)[:400]}", flush=True)


def dienst(troepfeln=None):
    """Kleiner Dienst auf 127.0.0.1; troepfeln None | 'kopf' | 'text': alle 0,2 s ein Byte. -> (port, stop)."""
    srv = socket.create_server(("127.0.0.1", 0), backlog=32)
    ende = threading.Event()

    def bedienen(c):
        try:
            c.settimeout(5)
            buf = b""
            while b"\r\n\r\n" not in buf:
                buf += c.recv(65536)
            kopf, rest = buf.split(b"\r\n\r\n", 1)
            n = int(kopf.lower().split(b"content-length:", 1)[1].split(b"\r\n", 1)[0])
            while len(rest) < n:
                rest += c.recv(65536)
            if troepfeln is None:
                c.sendall(b'HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\nContent-Length: 14\r\n\r\n{"text":"gut"}')
                return
            c.sendall(b"HTTP/1.1 200 OK\r\nX-Lang: " if troepfeln == "kopf" else
                      b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 1000\r\n\r\n")
            for _ in range(60):                       # hoechstens 12 s
                if ende.wait(0.2):
                    break
                c.sendall(b"a")
        except (OSError, IndexError, ValueError):
            pass
        finally:
            c.close()

    def annehmen():
        while not ende.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=bedienen, args=(c,), daemon=True).start()
    threading.Thread(target=annehmen, daemon=True).start()

    def stop():
        ende.set()
        srv.close()
    return srv.getsockname()[1], stop


def cfg(url, **kw):
    return dict({"url": url, "model": "fake", "api_key": "", "cloud": False, "pinned": ["127.0.0.1"], "timeout": 5}, **kw)


def ruf(fn, *a):
    try:
        return fn(*a)
    except ai_stt.Fail as ex:
        return "Fail:" + ex.code


def teil_frist():
    ton = ai_stt.silence("wav", 0.2)
    gut, stop_gut = dienst()
    alt = ai_stt.TIMEOUT_MIN
    ai_stt.TIMEOUT_MIN = 1                            # kurze Frist nur fuer den Test
    try:
        for teil in ("kopf", "text"):
            port, stop = dienst(teil)
            try:
                c = cfg(f"http://127.0.0.1:{port}", timeout=1)
                t0 = time.monotonic()
                r = ruf(ai_stt._post, c, ton, "wav", "de", 1.0)
                d = time.monotonic() - t0
                ok(f"Antwort troepfelt ({teil}): der Arbeits-Thread endet selbst an der Frist", r == "Fail:timeout" and d < 2.5,
                   (r, round(d, 2)))
                got = []
                ts = [threading.Thread(target=lambda: got.append(ruf(ai_stt.send, c, ton, "wav", "de")))
                      for _ in range(ai_stt.SERVER_MAX + 2)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
                time.sleep(0.5)
                t0 = time.monotonic()
                r = ruf(ai_stt.send, cfg(f"http://127.0.0.1:{gut}", timeout=2), ton, "wav", "de")
                ok(f"Antwort troepfelt ({teil}): danach ist wieder ein Platz frei", r == "gut" and got == ["Fail:timeout"] * len(ts),
                   (r, got, round(time.monotonic() - t0, 2)))
            finally:
                stop()
    finally:
        ai_stt.TIMEOUT_MIN = alt
        stop_gut()


def teil_metadaten():
    c = cfg("https://stt.example.test", cloud=True)
    formen = ("64:ff9b::a9fe:a9fe", "::a9fe:a9fe", "2002:a9fe:a9fe::", "::ffff:169.254.169.254", "64:ff9b::6464:64c8",
              "169.254.169.254")
    for ip in formen:
        c2 = dict(c, pinned=[ai_stt._ipn(ip)])
        ok(f"Metadaten-Schreibweise {ip}: auch festgehalten nie", not ai_stt.ip_ok(c2)(ip, "stt.example.test", 443))
    ok("andere festgehaltene Adresse bleibt erlaubt", ai_stt.ip_ok(dict(c, pinned=["10.0.0.9"]))("10.0.0.9", "stt.example.test", 443))


def teil_idn():
    ton = ai_stt.silence("wav", 0.2)
    port, stop = dienst()
    echt = socket.getaddrinfo

    def attrappe(host, *a, **kw):
        h = host.decode() if isinstance(host, bytes) else host
        if h.endswith(".example.test"):
            return echt("127.0.0.1", *a, **kw)
        return echt(host, *a, **kw)
    socket.getaddrinfo = attrappe
    try:
        for schreib in (IDN, IDNA, IDN.upper()):
            r = ruf(ai_stt.send, cfg(f"http://{schreib}:{port}"), ton, "wav", "de")
            ok(f"Hostname {schreib}: Diktat kommt an", r == "gut", r)
        r = ruf(ai_stt.send, cfg(f"http://{SCHARF}:{port}"), ton, "wav", "de")
        ok("Name, den httpx und Aufloeser verschieden lesen: bleibt gesperrt", r == "Fail:blocked", r)
        c = cfg(f"http://{IDN}:{port}")
        ok("anderer Host bleibt gesperrt", not ai_stt.ip_ok(c)("127.0.0.1", "worter.example.test", port))
        try:
            ai_stt._hook(c)(httpx.Request("POST", f"http://worter.example.test:{port}/x"))
            fremd = True
        except httpx.UnsupportedProtocol:
            fremd = False
        ok("Anfrage an anderen Host bleibt gesperrt", not fremd)
    finally:
        socket.getaddrinfo = echt
        stop()


def main():
    for f in (teil_frist, teil_metadaten, teil_idn):
        try:
            f()
        except Exception as ex:  # noqa: BLE001
            ok(f"{f.__name__} ohne Ausnahme", False, repr(ex))
    print(f"\nDIKTAT_DIENST {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER", flush=True)
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
