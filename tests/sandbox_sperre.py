"""Sandbox-Modus SAGA_SANDBOX=1 (Bugs-DB 2915): jeder ausgehende Verkehr technisch gesperrt.

Laeuft in der Testumgebung (tools/testumgebung/umgebung.sh lauf server <slot> sandbox_sperre.py, root): die Senken lauschen
auf der Attrappe um0 (10.78.<slot>.1) - "aussen" aus Sicht der Sperre, aber im Netz-Namensraum, nichts verlaesst den Rechner.
Synthetische Daten, eigene Wegwerf-Datenbank.

1. Startpruefung: nur 1/0/leer, sonst Startabbruch (auch SAGA_SANDBOX_ALLOW/SAGA_SANDBOX_HORN).
2. Je Ausgangsweg eine Probe in einem Kindprozess (socket, urllib, httpx, netguard, httpx async, uvloop, UDP, ldap3,
   smtplib, IPv6): mit Sandbox kommt an der Senke nichts an und es gibt eine Log-Zeile, ohne Sandbox kommt es an;
   Erlaubnisliste (IP und Name), Namen nur aus /etc/hosts bzw. der Liste - sonst keine DNS-Anfrage.
3. Server mit Foederationspartner, Push-Abo, Webhook, CalDAV-Konto und Embedding-Dienst in der DB: mit Sandbox verlaesst
   nichts den Rechner (Ausgangskoerbe halten zurueck, Abo und Hook bleiben unberuehrt, laute Hinweise, Banner,
   /api/version, healthz); danach ohne Sandbox: nichts Altes geht von selbst hinaus, Neues schon; run.py sandbox
   freigeben stellt das Zurueckgehaltene zu.
4. Kindprozesse: nur bekannte Programme ohne eigenes Netz (Quelltext), saga-media (Go) startet keinen Knoten.
"""
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)

res = []


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c or info is None else f"-> {str(info)[:600]}", flush=True)


def skip(n):
    print("SKIP", n, flush=True)


def um0_ip():
    ip = os.environ.get("SANDBOX_SINK_IP")
    if ip:
        return ip
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", "um0"], capture_output=True, text=True, timeout=5).stdout
    except OSError:
        return None
    m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)/", out)
    return m.group(1) if m else None


IP = um0_ip()
if not IP:
    print("SKIP keine Attrappe um0 (nur in der Testumgebung: umgebung.sh lauf server <slot> sandbox_sperre.py)")
    print("\nSANDBOX 0/0 - UEBERSPRUNGEN")
    sys.exit(0)


# --- Senken ---------------------------------------------------------------------------------------------------------
class Sink:
    """HTTP-Senke auf IP:port: zaehlt Verbindungen und merkt sich Anfragen (Methode, Pfad, Kopf, Inhalt)."""

    def __init__(self, ip, port=0, fam=socket.AF_INET):
        sink = self
        self.conns, self.reqs = 0, []

        class H(BaseHTTPRequestHandler):
            timeout = 2

            def setup(self):
                sink.conns += 1
                super().setup()

            def _any(self):
                n = int(self.headers.get("content-length") or 0)
                body = self.rfile.read(n) if n else b""
                sink.reqs.append({"m": self.command, "path": self.path, "h": {k.lower(): v for k, v in self.headers.items()}, "body": body})
                out = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            do_GET = do_POST = do_PUT = do_PROPFIND = do_REPORT = do_DELETE = _any

            def log_message(self, *a):
                pass

        class S(ThreadingHTTPServer):
            address_family = fam
            daemon_threads = True
        self.srv = S((ip, port), H)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def body_has(self, s):
        return any(s.encode() in r["body"] or any(s in v for v in r["h"].values()) for r in self.reqs)


class UdpSink:
    def __init__(self, ip):
        self.n = 0
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind((ip, 0))
        self.port = self.s.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                self.s.recvfrom(2048)
                self.n += 1
            except OSError:
                return


def child_env(sandbox, allow=""):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SAGA_SANDBOX")}
    e["PYTHONPATH"] = APP
    if sandbox:
        e["SAGA_SANDBOX"] = "1"
        if allow:
            e["SAGA_SANDBOX_ALLOW"] = allow
    return e


# =====================================================================================================================
# 1. Startpruefung
# =====================================================================================================================
def run_py(env, args=("version",), timeout=60):
    return subprocess.run([sys.executable, "run.py", *args], cwd=APP, env=env, capture_output=True, text=True, timeout=timeout)


def startpruefung():
    for bad in ("true", "yes", "on", "2", "an"):
        r = run_py(dict(child_env(False), SAGA_SANDBOX=bad))
        ok(f"SAGA_SANDBOX={bad} -> Startabbruch mit klarer Meldung", r.returncode != 0 and "SAGA_SANDBOX" in r.stderr
           and "ungueltig" in r.stderr, (r.returncode, r.stderr[-300:]))
    for off in ("", "0"):
        r = run_py(dict(child_env(False), SAGA_SANDBOX=off))
        ok(f"SAGA_SANDBOX={off!r} -> aus, Start normal", r.returncode == 0 and "Sandbox-Modus AN" not in r.stderr, r.stderr[-300:])
    r = run_py(child_env(False))
    ok("SAGA_SANDBOX ungesetzt -> aus (Standard)", r.returncode == 0 and "Sandbox-Modus AN" not in r.stderr, r.stderr[-300:])
    r = run_py(child_env(True))
    ok("SAGA_SANDBOX=1 -> an, laut im Log (stderr, nicht stdout)", r.returncode == 0 and "Sandbox-Modus AN" in r.stderr
       and "sandbox" not in r.stdout.lower(), (r.stdout[-200:], r.stderr[-300:]))
    for bad in ("nur-name", "host:0", "host:70000", "a b:1", "[::1]", "host:x"):
        r = run_py(dict(child_env(True), SAGA_SANDBOX_ALLOW=bad))
        ok(f"SAGA_SANDBOX_ALLOW={bad!r} -> Startabbruch", r.returncode != 0 and "SAGA_SANDBOX_ALLOW" in r.stderr, r.stderr[-300:])
    r = run_py(dict(child_env(True), SAGA_SANDBOX_HORN="ja"))
    ok("SAGA_SANDBOX_HORN=ja -> Startabbruch", r.returncode != 0 and "SAGA_SANDBOX_HORN" in r.stderr, r.stderr[-300:])


# =====================================================================================================================
# 2. Proben je Ausgangsweg (Kindprozess, wie ein Saga-Prozess: saga.sandbox zuerst)
# =====================================================================================================================
PROBE = r'''
import asyncio, json, socket, sys
from saga import sandbox
kind, host, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
calls = {"n": 0}
if sandbox.ON:
    real = sandbox._REAL["getaddrinfo"]
    def counting(*a, **k):
        calls["n"] += 1
        return real(*a, **k)
    sandbox._REAL["getaddrinfo"] = counting
hp = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
try:
    if kind == "socket":
        socket.create_connection((host, port), 3).close()
    elif kind == "connect_ex":
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM); s.settimeout(3)
        rc = s.connect_ex((host, port)); s.close()
        if rc: raise OSError(rc, "connect_ex")
    elif kind == "urllib":
        import urllib.request
        urllib.request.urlopen(f"http://{hp}/u", timeout=3).read()
    elif kind == "httpx":
        import httpx
        httpx.get(f"http://{hp}/h", timeout=3)
    elif kind == "netguard":
        from saga import netguard
        with netguard.guarded_client(lambda ip, h, p: True, timeout=3) as cl:
            cl.get(f"http://{hp}/n")
    elif kind == "async":
        import httpx
        async def go():
            async with httpx.AsyncClient(timeout=3) as cl:
                await cl.get(f"http://{hp}/a")
        asyncio.run(go())
    elif kind == "uvloop":
        import uvloop
        async def go():
            r, w = await asyncio.wait_for(asyncio.open_connection(host, port), 3)
            w.close()
        uvloop.run(go())
    elif kind == "udp":
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.sendto(b"x", (host, port)); s.close()
    elif kind == "udp_connect":
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect((host, port)); s.send(b"x"); s.close()
    elif kind == "ldap3":
        import ldap3
        ldap3.Connection(ldap3.Server(host, port=port, connect_timeout=3), auto_bind=False).open()
    elif kind == "smtp":
        import smtplib
        smtplib.SMTP(host, port, timeout=3)
    elif kind == "name":
        socket.getaddrinfo(host, port)
    elif kind == "lookup":
        from saga import netguard
        netguard.lookup(host, port)
    r = "ok"
except Exception as e:
    r = type(e).__name__ + ": " + str(e)[:160]
print(json.dumps({"r": r, "gai": calls["n"]}))
'''


def probe(kind, host, port, sandbox=True, allow=""):
    r = subprocess.run([sys.executable, "-c", PROBE, kind, host, str(port)], cwd=APP, env=child_env(sandbox, allow),
                       capture_output=True, text=True, timeout=60)
    lines = [x for x in r.stdout.splitlines() if x.startswith("{")]
    d = json.loads(lines[-1]) if lines else {"r": "kein Ergebnis " + r.stderr[-300:], "gai": -1}
    d["log"] = r.stderr
    return d


def wait_for(pred, sec=6):
    t0 = time.time()
    while time.time() - t0 < sec:
        if pred():
            return True
        time.sleep(0.1)
    return pred()


def proben():
    tcp = Sink(IP)
    P = tcp.port
    for kind in ("socket", "connect_ex", "urllib", "httpx", "netguard", "async", "uvloop", "ldap3", "smtp"):
        if kind == "uvloop":
            import importlib.util
            if importlib.util.find_spec("uvloop") is None:
                skip("uvloop nicht installiert")
                continue
        n0 = tcp.conns
        d = probe(kind, IP, P, sandbox=True)
        time.sleep(0.3)
        ok(f"{kind}: mit Sandbox kommt nichts an, Log-Zeile mit Ziel ({d['r'][:70]})",
           tcp.conns == n0 and d["r"] != "ok" and f"sandbox: gesperrt connect {IP}:{P}" in d["log"], d)
        n0 = tcp.conns
        d = probe(kind, IP, P, sandbox=False)
        ok(f"{kind}: ohne Sandbox kommt es an", wait_for(lambda: tcp.conns > n0) and "sandbox:" not in d["log"], d)
    # Log nennt den Aufrufer (Modul:Funktion), keine Pfade/Inhalte
    d = probe("netguard", IP, P, sandbox=True)
    ok("Log ohne Pfad und Inhalt (nur Art, Ziel, Aufrufer)", "/n" not in d["log"].split("sandbox: gesperrt", 1)[-1].split("\n")[0]
       and re.search(r"sandbox: gesperrt connect \S+ \([\w.]+:[\w<>]+\)", d["log"]), d["log"][-300:])
    # UDP
    u = UdpSink(IP)
    for kind in ("udp", "udp_connect"):
        d = probe(kind, IP, u.port, sandbox=True)
        time.sleep(0.3)
        ok(f"{kind}: mit Sandbox kein Paket, Log-Zeile", u.n == 0 and f"{IP}:{u.port}" in d["log"], d)
    d = probe("udp", IP, u.port, sandbox=False)
    ok("udp: ohne Sandbox kommt das Paket an", wait_for(lambda: u.n >= 1), d)
    # Erlaubnisliste
    n0 = tcp.conns
    d = probe("httpx", IP, P, sandbox=True, allow=f"{IP}:{P}")
    ok("Erlaubnisliste IP:port -> kommt an", wait_for(lambda: tcp.conns > n0) and "gesperrt" not in d["log"], d)
    n0 = tcp.conns
    d = probe("httpx", IP, P, sandbox=True, allow=f"{IP}:{P + 1}")
    time.sleep(0.3)
    ok("Erlaubnisliste anderer Port -> gesperrt", tcp.conns == n0 and "gesperrt" in d["log"], d)
    n0 = tcp.conns
    d = probe("httpx", IP, P, sandbox=True, allow=f"{IP}:*")
    ok("Erlaubnisliste IP:* -> kommt an", wait_for(lambda: tcp.conns > n0), d)
    # Namen: /etc/hosts des Laufs um zwei Namen ergaenzen (nur im Mount-Namensraum des Laufs)
    hosts_old = None
    try:
        with open("/etc/hosts") as f:
            hosts_old = f.read()
        with open("/etc/hosts", "a") as f:
            f.write(f"\n{IP} sbx-frei.test sbx-hosts.test\n")
    except OSError as ex:
        skip(f"/etc/hosts nicht beschreibbar ({ex}) - Namensproben mit Hosts-Eintrag entfallen")
    try:
        if hosts_old is not None:
            n0 = tcp.conns
            d = probe("httpx", "sbx-frei.test", P, sandbox=True, allow=f"sbx-frei.test:{P}")
            ok("Erlaubnisliste Name:port -> aufgeloest und verbunden", wait_for(lambda: tcp.conns > n0) and "gesperrt" not in d["log"], d)
            n0 = tcp.conns
            d = probe("httpx", "sbx-hosts.test", P, sandbox=True)
            time.sleep(0.3)
            ok("Name nur in /etc/hosts: aufloesbar, Verbindung zur Adresse trotzdem gesperrt",
               tcp.conns == n0 and f"gesperrt connect {IP}:{P}" in d["log"], d)
        d = probe("name", "partner.sbx.example", 443, sandbox=True)
        ok("Fremder Name: keine DNS-Anfrage (getaddrinfo nie aufgerufen), BlockedName, Log 'dns'",
           d["gai"] == 0 and "BlockedName" in d["r"] and "gesperrt dns partner.sbx.example:443" in d["log"], d)
        d = probe("lookup", "partner.sbx.example", 443, sandbox=True)
        ok("netguard.lookup: ebenso ohne DNS, Log nennt den Aufrufer im eigenen Thread",
           d["gai"] == 0 and "BlockedName" in d["r"] and "gesperrt dns partner.sbx.example" in d["log"], d)
        d = probe("name", "localhost", 80, sandbox=True)
        ok("localhost bleibt aufloesbar", d["r"] == "ok" and d["gai"] == 1, d)
    finally:
        if hosts_old is not None:
            with open("/etc/hosts", "w") as f:
                f.write(hosts_old)
    # IPv6 (eigene Adresse auf um0, nur im Namensraum)
    v6 = "fd78:2915::1"
    r = subprocess.run(["ip", "-6", "addr", "add", v6 + "/64", "dev", "um0", "nodad"], capture_output=True, text=True)
    s6 = None
    try:
        s6 = Sink(v6, fam=socket.AF_INET6)
    except OSError as ex:
        skip(f"IPv6 auf um0 nicht moeglich ({r.stderr.strip()[:80]} {ex})")
    if s6:
        d = probe("httpx", v6, s6.port, sandbox=True)
        time.sleep(0.3)
        ok("IPv6: mit Sandbox gesperrt", s6.conns == 0 and f"{v6}:{s6.port}" in d["log"], d)
        d = probe("httpx", v6, s6.port, sandbox=False)
        ok("IPv6: ohne Sandbox kommt es an", wait_for(lambda: s6.conns > 0), d)
        d = probe("socket", "::ffff:" + IP, P, sandbox=True)
        ok("IPv4-gemappte IPv6-Adresse: gesperrt", "gesperrt" in d["log"], d)
        d = probe("socket", "::1", 9, sandbox=True)
        ok("::1 (Loopback) erlaubt (keine Sperre, nur 'connection refused')", "gesperrt" not in d["log"], d)


# =====================================================================================================================
# 2b. Datenbank per Name (Docker Compose: POSTGRES_HOST=db) - psycopg loest den Namen mit socket.getaddrinfo auf
# =====================================================================================================================
DBNAME_PROBE = r"""
import json, socket
from saga import sandbox
calls = {"n": 0}
real = sandbox._REAL["getaddrinfo"]
def counting(*a, **k):
    calls["n"] += 1
    raise socket.gaierror(socket.EAI_NONAME, "Attrappe")
sandbox._REAL["getaddrinfo"] = counting
out = {}
for h, p in (("sbx-db.example", 6543), ("sbx-db.example", 443), ("partner.sbx.example", 6543)):
    n0 = calls["n"]
    try:
        socket.getaddrinfo(h, p)
    except socket.gaierror as e:
        pass
    out[f"{h}:{p}"] = calls["n"] - n0
print(json.dumps(out))
"""


def db_name():
    """2928: der DB-Name ist nur noch aufloesbar, wenn er erlaubt ist (db, localhost oder SAGA_SANDBOX_DB_ALLOW) - ein
    fremder Name bricht den Start schon beim Import ab (Einzelheiten: tests/sandbox_db.py)."""
    def run(extra):
        e = dict(child_env(True), **extra)
        r = subprocess.run([sys.executable, "-c", DBNAME_PROBE], cwd=APP, env=e, capture_output=True, text=True, timeout=60)
        lines = [x for x in r.stdout.splitlines() if x.startswith("{")]
        return (json.loads(lines[-1]) if lines else {"fehler": r.stderr[-300:], "rc": r.returncode}), r.stderr
    d, log = run({"DATABASE_URL": "postgresql://saga@sbx-db.example:6543/saga"})
    ok("DB-Name aus DATABASE_URL ohne Freigabe: Startabbruch (2928)", d.get("rc") not in (None, 0)
       and "Datenbank-Adresse nicht freigegeben" in log, (d, log[-300:]))
    allow = {"SAGA_SANDBOX_DB_ALLOW": "sbx-db.example:6543"}
    d, log = run(dict(allow, DATABASE_URL="postgresql://saga@sbx-db.example:6543/saga"))
    ok("DB-Name aus DATABASE_URL mit SAGA_SANDBOX_DB_ALLOW: aufloesbar (nur Port der DB), andere Namen weiter ohne DNS",
       d.get("sbx-db.example:6543") == 1 and d.get("sbx-db.example:443") == 0 and d.get("partner.sbx.example:6543") == 0, (d, log[-300:]))
    e = {"POSTGRES_HOST": "sbx-db.example", "POSTGRES_PORT": "6543"}
    d, log = run(dict(e, DATABASE_URL=""))
    ok("DB-Name aus POSTGRES_HOST (ohne DATABASE_URL) ohne Freigabe: Startabbruch (2928)", d.get("rc") not in (None, 0)
       and "POSTGRES_HOST" in log, (d, log[-300:]))
    d, log = run(dict(e, DATABASE_URL="", **allow))
    ok("DB-Name aus POSTGRES_HOST/PORT mit SAGA_SANDBOX_DB_ALLOW: aufloesbar", d.get("sbx-db.example:6543") == 1
       and d.get("partner.sbx.example:6543") == 0, (d, log[-300:]))
    d, log = run({"DATABASE_URL": "postgresql://saga@/saga?host=/tmp&port=6543"})
    ok("Unix-Socket in DATABASE_URL: kein Name freigegeben", d.get("sbx-db.example:6543") == 0, (d, log[-300:]))


# =====================================================================================================================
# 3. Server mit Foederationspartner, Push-Abo, Webhook, CalDAV-Konto, Embedding-Dienst
# =====================================================================================================================
def secret():
    return os.environ.get("SECRET_KEY") or os.environ.get("SESSION_SECRET") or ""


def ck(uid):
    from itsdangerous import TimestampSigner
    s = TimestampSigner(secret())
    return s.sign(base64.b64encode(json.dumps({"uid": uid, "sec_at": int(time.time())}).encode())).decode()


def adm_ck(aid):
    from itsdangerous import TimestampSigner
    sa = TimestampSigner(hashlib.sha256(("hk-admin|" + secret()).encode()).hexdigest())
    return sa.sign(base64.b64encode(json.dumps({"aid": aid, "ep": time.time() + 5, "csrf": "x"}).encode())).decode()


def req(port, m, path, cookie=None, host=None, admin=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    h = {"Host": host or f"127.0.0.1:{port}", "Accept-Language": "de"}
    if cookie:
        h.update({"Cookie": "saga=" + cookie, "X-Saga": "1"})
    if admin:
        h["Cookie"] = "hk_admin=" + admin
    c.request(m, path, headers=h)
    r = c.getresponse()
    body = r.read().decode("utf-8", "replace")
    hd = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, body, hd


SEED = r'''
import json, sys, time
import auth, db
from cryptography.fernet import Fernet
db.init_schema()
ip, pf, ph, pn, pc, pe, mark = sys.argv[1], *map(int, sys.argv[2:7]), sys.argv[7]
auth.create_user("sbx-anna", None, "Anna Sandbox")
auth.create_user("sbx-adm", None, "Admin Sandbox", is_admin=True)
auth.save_setting("fed_enabled", True)
auth.save_setting("allow_private_hosts", True)
auth.save_setting("allowed_hosts", f"{ip}:{ph}")
auth.save_setting("api", {"enabled": True, "webhooks": True, "mcp": True, "webhook_http": True})
auth.save_setting("ai_embed", {"enabled": True, "provider": "ollama", "url": f"http://{ip}:{pe}", "model": "bge-m3", "pinned": [ip]})
from saga.calendars import _cal_fernet
now = time.time()
with db.connect() as c, c:
    c.execute("INSERT INTO fed_peer (id, host, base_url, name, public_key, fingerprint, status, created, confirmed_at, protocol, caps, caps_at) "
              "VALUES (7, ?, ?, 'Partner', 'AAAA', 'ff', 'active', ?, ?, 2, ?, ?)",
              (f"{ip}:{pf}", f"http://{ip}:{pf}", now, now, json.dumps(["v2", "express", "directory"]), now))
    # wie aus der Kopie der Produktivdaten: ein schon eingereihtes directory.changed (Kette dir)
    c.execute("INSERT INTO fed_chain_out (peer_id, chain, seq, epoch) VALUES (7, 'dir', 1, 'e1')")
    c.execute("INSERT INTO fed_outbox (peer_id, payload, created, next_try, chain, ev_id) VALUES (7, ?, ?, 0, 'dir', ?)",
              (json.dumps({"type": "directory.changed", "id": mark + "-fed", "chain": "dir", "cseq": 1, "cep": "e1"}), now, mark + "-fed"))
    c.execute("INSERT INTO push_sub (uid, kind, endpoint, name, created) VALUES ('sbx-anna', 'ntfy', ?, 'Testtelefon', ?)",
              (f"http://{ip}:{pn}/sbx-{mark}", now))
    sid = c.execute("SELECT id FROM push_sub WHERE uid='sbx-anna'").fetchone()[0]
    c.execute("INSERT INTO push_queue (uid, sub_id, kind, created, next_at) VALUES ('sbx-anna', ?, 'test', ?, 0)", (sid, now))
    c.execute("INSERT INTO webhook (uid, url, secret_enc, events, active, created, name) VALUES ('sbx-anna', ?, ?, '[\"ping\"]', 1, ?, 'Sbx')",
              (f"http://{ip}:{ph}/hook", auth._enc("whsec_" + mark), now))
    hid = c.execute("SELECT id FROM webhook WHERE uid='sbx-anna'").fetchone()[0]
    c.execute("INSERT INTO webhook_delivery (hook_id, event_id, kind, actor, created, next_try) VALUES (?, ?, 'ping', 'sbx-anna', ?, 0)",
              (hid, "evt_" + mark, now))
    c.execute("INSERT INTO cal_account (uid, label, base_url, username, secret, calendars, created) VALUES ('sbx-anna', 'Sbx', ?, 'anna', ?, ?, ?)",
              (f"http://{ip}:{pc}/", _cal_fernet().encrypt(b"nur-test").decode(),
               json.dumps([{"href": f"http://{ip}:{pc}/cal/sbx/", "name": "Sbx", "show": True}]), now))
print(json.dumps({"ok": True, "sid": sid, "hid": hid}))
'''


def server_env(dburl, state, port, sandbox):
    e = child_env(sandbox)
    e.update(DATABASE_URL=dburl, STATE_DIR=state, PORT=str(port), ADMIN_PORT=str(port + 1), HOST="127.0.0.1", ADMIN_HOST="127.0.0.1",
             BASE_URL=f"http://127.0.0.1:{port}", CANONICAL_REDIRECT="false", FED_ALLOW_HTTP="1", CALDAV_ALLOW_HTTP="1",
             SAGA_SKIP_BACKUP="1", SAGA_UPDATE_CHECK="0", SAGA_WEBHOOK_DEBOUNCE="1", FED_EXPRESS_TIMEOUT="3")
    for k in ("SAGA_PUSH_RELAY_URL", "SAGA_MEDIA_KEY", "SAGA_INTERNAL_PORT"):
        e.pop(k, None)
    return e


def start_server(env, log):
    p = subprocess.Popen([sys.executable, "run.py"], cwd=APP, env=env, stdout=log, stderr=subprocess.STDOUT)
    port = int(env["PORT"])
    up = wait_for(lambda: _health(port), 60)
    return p, up


def _health(port):
    try:
        return req(port, "GET", "/healthz")[0] == 200
    except OSError:
        return False


def stop(p):
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(15)
        except subprocess.TimeoutExpired:
            p.kill()


def q(dburl, sql, args=()):
    import psycopg
    with psycopg.connect(dburl, autocommit=True) as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else None


# 3987 (K4): neue Ereignisse direkt einreihen, ohne dass ein Server-Arbeiter laeuft - die Marke muss schon beim Einreihen
# stehen (sonst stellt ein Start ohne Sandbox zu). argv: Marke. Ausgabe: JSON mit den Zeilen, wie sie nach dem Commit stehen.
ENQ = r'''
import json, sys, time
mark = sys.argv[1]
from db import connect as _db
from saga import federation, push, sandbox, webhooks
with _db() as c, c:
    oid = federation._enqueue(c, 7, {"t": "dir.update", "probe": mark + "-k4"}, express=False)   # alter Express-Weg markiert nicht vor
    hid = c.execute("SELECT id FROM webhook WHERE uid='sbx-anna'").fetchone()[0]
    eid = webhooks._enqueue_one(c, hid, "ping", None, None, "sbx-anna", ["k4"], time.time(), debounce=False)
    eid2 = webhooks._enqueue_one(c, hid, "ping", 4242, None, "sbx-anna", ["a"], time.time())
    webhooks._enqueue_one(c, hid, "ping", 4242, None, "sbx-anna", ["b"], time.time())      # Autosave: zusammenfassen
    sid = c.execute("SELECT id FROM push_sub WHERE uid='sbx-anna'").fetchone()[0]
    routed = push._route(c, [sid], "test")
    # Buendeln (replaces): ein wartender Auftrag fuer ein gesperrtes Ziel wird nicht umgehaengt, sondern faellt weg
    c.execute("INSERT INTO push_queue (uid, sub_id, kind, ref, actor, created, next_at) VALUES ('sbx-anna', ?, 'comment.reply', ?, "
              "'sbx-bob', ?, ?)", (sid, 910001, time.time(), time.time() + 3600))
    push.enqueue(c, "sbx-anna", "comment.reply", actor="sbx-bob", ref=910002, replaces=910001)   # ref ist notification.id (BIGINT)
    # APNs ohne Weg (kein Schluessel, kein Relais): kein lokaler Weg - bleibt gesperrt (der Weg kann wiederkommen)
    aid = c.execute("INSERT INTO push_sub (uid, kind, endpoint, name, created) VALUES ('sbx-anna', 'apns', 'apns:production:k4', 'K4', ?) "
                    "RETURNING id", (time.time(),)).fetchone()[0]
    apns_keep = push._sandbox_keep(c, [aid])
    c.execute("DELETE FROM push_sub WHERE id=?", (aid,))
# Stand der neuen Zeilen OHNE start_hold (sonst bestuenden diese Pruefungen auch ohne Einreihsperre)
with _db() as c:
    fed = c.execute("SELECT last_error, next_try, attempts FROM fed_outbox WHERE id=?", (oid,)).fetchone()
    wd = c.execute("SELECT status, next_try, last_error, changed FROM webhook_delivery WHERE event_id IN (?, ?) ORDER BY id", (eid, eid2)).fetchall()
    n42 = c.execute("SELECT COUNT(*) FROM webhook_delivery WHERE note_id=4242").fetchone()[0]
    pq = c.execute("SELECT ref FROM push_queue WHERE uid='sbx-anna' AND kind='comment.reply'").fetchall()
# Altzeilen aus dem geklonten Stand (laden beim Senden den jetzigen Stand): der Sandbox-Start haelt sie zurueck bzw. verwirft
# Push - hier direkt aufgerufen (im Server: start_report vor allen Arbeitern); danach fasst Autosave in der Altzeile zusammen
with _db() as c, c:
    c.execute("INSERT INTO webhook_delivery (hook_id, event_id, kind, note_id, actor, changed, created, next_try, locked_until) "
              "VALUES (?, ?, 'ping', 4343, 'sbx-anna', '[\"alt\"]', ?, ?, ?)", (hid, "evt_alt" + mark, time.time(), time.time() + 3600,
                                                                              time.time() + 60))   # auch eine reservierte
    c.execute("INSERT INTO fed_outbox (peer_id, payload, created, next_try) VALUES (7, ?, ?, ?)",
              (json.dumps({"t": "dir.update", "probe": mark + "-alt", "id": "alt" + mark}), time.time(), time.time() + 3600))
    c.execute("INSERT INTO push_queue (uid, sub_id, kind, data, created, next_at) VALUES ('sbx-anna', ?, 'chat.message', '{}', ?, ?)",
              (sid, time.time(), time.time() + 3600))
with _db() as c, c:
    swept = sandbox.start_hold(c)
with _db() as c, c:
    webhooks._enqueue_one(c, hid, "ping", 4343, None, "sbx-anna", ["neu"], time.time())
    # verzoegerter Erzeuger: Erwaehnung aus dem Sandbox-Lauf, die noch auf ihre Wartezeit wartet (notified NULL)
    nid = c.execute("INSERT INTO note (uid, title, body, created, updated) VALUES ('sbx-anna', 'K4', '', ?, ?) RETURNING id",
                    (time.time(), time.time())).fetchone()[0]
    c.execute("INSERT INTO note_mention (note_id, person, block_id, first_by, first_at) VALUES (?, 'sbx-bob', '', 'sbx-anna', ?)",
              (nid, time.time()))
    run_k = c.execute("SELECT at FROM instanz WHERE k='sandbox_lauf'").fetchone()
    # Push-Auftrag aus dem Lauf an ein (damals) freigegebenes Ziel - nach dem Lauf neu bestimmt (Relais): verwerfen
    c.execute("INSERT INTO push_queue (uid, sub_id, kind, data, created, next_at) VALUES ('sbx-anna', ?, 'job.done', '{}', ?, ?)",
              (sid, time.time(), time.time() + 3600))
with _db() as c:
    fed_alt = c.execute("SELECT last_error FROM fed_outbox WHERE payload LIKE ?", ("%" + mark + "-alt%",)).fetchone()[0]
    pq_alt = c.execute("SELECT COUNT(*) FROM push_queue WHERE kind='chat.message'").fetchone()[0]
    w43 = c.execute("SELECT status, next_try, changed FROM webhook_delivery WHERE note_id=4343").fetchall()
print(json.dumps({"on": sandbox.ON, "fed": list(fed), "wd": [list(r) for r in wd], "n42": n42, "eid": eid, "eid2": eid2,
                  "routed": routed, "sid": sid, "pq": [r[0] for r in pq], "apns_keep": apns_keep, "w43": [list(r) for r in w43],
                  "swept": swept, "fed_alt": fed_alt, "pq_alt": pq_alt, "nid": nid, "run_k": run_k[0] if run_k else None}))
'''


def enq(env, mark):
    r = subprocess.run([sys.executable, "-W", "ignore", "-c", ENQ, mark], cwd=APP, env=env, capture_output=True, text=True, timeout=60)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1]), r
    except Exception:  # noqa: BLE001
        return None, r


def server_probe():
    import psycopg
    from psycopg.conninfo import make_conninfo
    real = os.environ.get("DATABASE_URL")
    if not real:
        import db as _dbmod
        real = _dbmod.DATABASE_URL
    name = "saga_sbx_" + secrets.token_hex(4)
    dburl = make_conninfo(real, dbname=name)
    state = tempfile.mkdtemp(prefix="sbx-state-")
    port = int(os.environ.get("SBX_PORT", "18911"))
    sinks = {k: Sink(IP) for k in ("fed", "hook", "ntfy", "cal", "embed")}
    mark = "sbx" + secrets.token_hex(5)
    with psycopg.connect(real, autocommit=True) as c:
        c.execute(f"CREATE DATABASE {name}")
    procs = []
    logs = []
    try:
        r = subprocess.run([sys.executable, "-W", "ignore", "-c", SEED, IP, *(str(sinks[k].port) for k in ("fed", "hook", "ntfy", "cal", "embed")), mark],
                           cwd=APP, env=server_env(dburl, state, port, False), capture_output=True, text=True, timeout=120)
        ok("Wegwerf-DB mit Partner, Push-Abo, Webhook, CalDAV-Konto, Embedding-Dienst (synthetisch)", r.returncode == 0 and '"ok": true' in r.stdout,
           r.stderr[-800:])
        if r.returncode != 0:
            return

        # --- Lauf 1: mit Sandbox ---------------------------------------------------------------------------------
        log1 = os.path.join(state, "server1.log")
        logs.append(log1)
        with open(log1, "w") as lf:
            p, up = start_server(server_env(dburl, state, port, True), lf)
        procs.append(p)
        ok("Lauf 1 (SAGA_SANDBOX=1): Server startet", up)
        if not up:
            print(open(log1).read()[-2000:])
            return
        st, body, hd = req(port, "GET", "/api/version")
        ok("/api/version: sandbox true", st == 200 and json.loads(body).get("sandbox") is True, body[:300])
        st, body, hd = req(port, "GET", "/healthz")
        ok("healthz: Kopf X-Saga-Sandbox: 1, Text bleibt ok", st == 200 and body == "ok" and hd.get("x-saga-sandbox") == "1", (body, hd))
        today = time.strftime("%Y-%m-%d")
        d1 = time.strftime("%Y-%m-%d", time.localtime(time.time() + 7 * 86400))
        st, body, _ = req(port, "GET", f"/api/calendar/events?start={today}&end={d1}&fresh=1", cookie=ck("sbx-anna"))
        ok("Kalender abrufen: Antwort ohne Serverfehler", st == 200, body[:300])
        time.sleep(12)                              # Arbeiter: Foederation/Push alle 5 s, Webhooks sofort
        txt = open(log1, encoding="utf-8", errors="replace").read()
        n_out = {k: s.conns for k, s in sinks.items()}
        ok("Lauf 1: nichts verlaesst den Rechner (keine Verbindung an Foederation, Webhook, ntfy, CalDAV, Embedding)",
           not any(n_out.values()), n_out)
        ok("Lauf 1: lauter Start-Hinweis (Sandbox AN, Ausgangskoerbe)", "Sandbox-Modus AN" in txt and "Ausgangskoerbe halten zurueck" in txt,
           txt[-1500:])
        ok("Lauf 1: Gedaechtnis-Warnung (Embedding nicht freigegeben -> Trigramme)", "ACHTUNG Gedaechtnis" in txt, txt[-1500:])
        for kind, k in (("federation", "fed"), ("webhook", "hook"), ("push", "ntfy")):
            ok(f"Lauf 1: Log-Zeile 'gesperrt {kind} {IP}:{sinks[k].port}'", f"sandbox: gesperrt {kind} {IP}:{sinks[k].port}" in txt, txt[-1500:])
        ok(f"Lauf 1: Kalender-Abgleich gesperrt (Log-Zeile mit {IP}:{sinks['cal'].port})", f"{IP}:{sinks['cal'].port}" in txt, txt[-1500:])
        row = q(dburl, "SELECT last_error, next_try, attempts FROM fed_outbox WHERE ev_id=?".replace("?", "%s"), (mark + "-fed",))
        ok("Foederation: alte Zeile zurueckgehalten (Marke sandbox, kein Fehlversuch)", row and row[0][0] == "sandbox" and row[0][1] > 4e9
           and row[0][2] == 0, row)
        peer = q(dburl, "SELECT status FROM fed_peer WHERE id=7")
        ok("Foederation: Partner bleibt aktiv", peer and peer[0][0] == "active", peer)
        wd = q(dburl, "SELECT status, attempts FROM webhook_delivery WHERE event_id=%s", ("evt_" + mark,))
        hk = q(dburl, "SELECT active, fail_streak FROM webhook")
        ok("Webhook: Zustellung zurueckgehalten, Hook aktiv, kein Fehlschlag gezaehlt", wd and wd[0] == ("sandbox", 0) and hk and hk[0] == (1, 0),
           (wd, hk))
        pq = q(dburl, "SELECT count(*) FROM push_queue")
        ps = q(dburl, "SELECT fails, last_err FROM push_sub")
        ok("Push: Auftrag verworfen (nicht gesendet), Abo unberuehrt (fails 0, kein Fehler)", pq[0][0] == 0 and ps and ps[0] == (0, None), (pq, ps))
        st, page, _ = req(port + 1, "GET", "/", admin=adm_ck("sbx-adm"))
        ok("Admin-Bereich: Banner Sandbox-Modus mit Zurueckgehaltenem", st == 200 and "Sandbox-Modus (SAGA_SANDBOX=1)" in page
           and "Zurückgehalten: 1 Föderation, 1 Webhooks." in page and "Embedding-Dienst ist nicht freigegeben" in page, page[:400])
        ok("Admin-Banner ist keine .adm-flash (Aktionsmeldungen bleiben die erste .adm-flash, Reihen lesen sie so)",
           'class="adm-flash' not in page and 'class="adm-sandbox"' in page, re.findall(r'class="adm-[a-z]+[^"]*"', page)[:8])
        st, page, _ = req(port + 1, "GET", "/calls", admin=adm_ck("sbx-adm"))
        ok("Admin-Bereich ohne Serverfehler (Anrufe)", st == 200, st)
        r = run_py(server_env(dburl, state, port, True), ("sandbox", "freigeben"))
        ok("run.py sandbox freigeben verweigert im Sandbox-Modus", r.returncode != 0 and "ohne SAGA_SANDBOX" in r.stderr, r.stderr[-300:])
        stop(p)

        # --- 3987 (K4): ohne laufenden Arbeiter einreihen - die Marke steht schon beim Einreihen -------------------
        k4, r = enq(server_env(dburl, state, port, True), mark)
        ok("K4: Einreihen mit Sandbox ohne Fehler", k4 is not None and k4["on"] is True, (r.stdout[-300:], r.stderr[-800:]))
        if k4:
            ok("K4: Foederation sofort zurueckgehalten (Marke sandbox, next_try weit hinten, kein Versuch)",
               k4["fed"][0] == "sandbox" and k4["fed"][1] > 4e9 and k4["fed"][2] == 0, k4["fed"])
            ok("K4: Webhook (ohne und mit Wartezeit) sofort zurueckgehalten (status sandbox, kein next_try)",
               len(k4["wd"]) == 2 and all(w[0] == "sandbox" and w[1] is None and w[2] == "sandbox" for w in k4["wd"]), k4["wd"])
            ok("K4: Autosave auf zurueckgehaltener Zeile fasst zusammen (eine Zeile, beide Aenderungen)",
               k4["n42"] == 1 and json.loads(k4["wd"][1][3]) == ["a", "b"], (k4["n42"], k4["wd"]))
            ok("K4: Push - Abo mit nicht freigegebenem Ziel bekommt gar keinen Auftrag (_route leer)", k4["routed"] == [], k4["routed"])
            ok("K4: APNs ohne Weg gilt nicht als lokal (bekommt in der Sandbox keinen Auftrag)", k4["apns_keep"] == [], k4["apns_keep"])
            ok("K4: Sandbox-Start haelt Altzeilen zurueck (Foederation, Webhook auch reserviert) und verwirft alten Push",
               k4["fed_alt"] == "sandbox" and k4["pq_alt"] == 0 and k4["swept"]["fed"] >= 1 and k4["swept"]["webhook"] >= 1
               and k4["swept"]["push"] >= 1, (k4["swept"], k4["fed_alt"], k4["pq_alt"]))
            ok("K4: Autosave fasst danach in der zurueckgehaltenen Altzeile zusammen (eine Zeile, alt+neu, kein next_try)",
               len(k4["w43"]) == 1 and k4["w43"][0][0] == "sandbox" and k4["w43"][0][1] is None
               and json.loads(k4["w43"][0][2]) == ["alt", "neu"], k4["w43"])
            ok("K4: Sandbox-Start vermerkt den Lauf in der DB (instanz sandbox_lauf)", k4["run_k"] is not None, k4["run_k"])
            ok("K4: Push-Buendeln haengt keinen Auftrag fuer ein gesperrtes Ziel auf das neue Ereignis um (alter Auftrag weg)",
               k4["pq"] == [], k4["pq"])

        # --- Lauf 2: dieselbe DB OHNE Sandbox - nichts Altes geht von selbst hinaus ----------------------------------
        log2 = os.path.join(state, "server2.log")
        logs.append(log2)
        with open(log2, "w") as lf:
            p, up = start_server(server_env(dburl, state, port, False), lf)
        procs.append(p)
        ok("Lauf 2 (ohne Sandbox): Server startet, /api/version sandbox false", up and json.loads(req(port, "GET", "/api/version")[1]).get("sandbox") is False)
        time.sleep(12)
        txt = open(log2, encoding="utf-8", errors="replace").read()
        ok("Lauf 2: Hinweis auf zurueckgehaltene Zustellungen im Log (Seed + K4)", "3 Foederations- und 4 Webhook-Zustellung(en) aus einem Sandbox-Lauf" in txt,
           txt[-1200:])
        ok("Lauf 2: das zurueckgehaltene Foederations-Ereignis ging NICHT hinaus", not sinks["fed"].body_has(mark + "-fed"),
           [r["path"] for r in sinks["fed"].reqs])
        ok("Lauf 2: die zurueckgehaltene Webhook-Zustellung ging NICHT hinaus", not sinks["hook"].body_has("evt_" + mark), len(sinks["hook"].reqs))
        if k4:
            jd = q(dburl, "SELECT count(*) FROM push_queue WHERE kind='job.done'")
            ok("Lauf 2 (K4): Push-Auftrag aus dem Sandbox-Lauf verworfen (Ziel wird beim Senden neu bestimmt)", jd[0][0] == 0, jd)
            mn = q(dburl, "SELECT notified FROM note_mention WHERE note_id=%s", (k4["nid"],))
            rk = q(dburl, "SELECT count(*) FROM instanz WHERE k='sandbox_lauf'")
            ok("Lauf 2 (K4): wartende Erwaehnung aus dem Sandbox-Lauf entfaellt (notified gesetzt, Hinweis im Log, Vermerk weg)",
               mn and mn[0][0] is not None and "1 noch wartende Erwaehnung(en) aus dem Lauf entfallen" in txt and rk[0][0] == 0,
               (mn, rk, txt[-800:]))
            ok("Lauf 2 (K4): das beim Einreihen zurueckgehaltene Foederations-Ereignis ging NICHT hinaus",
               not sinks["fed"].body_has(mark + "-k4"), [x["path"] for x in sinks["fed"].reqs])
            ok("Lauf 2 (K4): die beim Einreihen zurueckgehaltenen Webhooks gingen NICHT hinaus",
               not sinks["hook"].body_has(k4["eid"]) and not sinks["hook"].body_has(k4["eid2"]), len(sinks["hook"].reqs))
            r = subprocess.run([sys.executable, "-W", "ignore", "-c", "import json\nfrom db import connect as _db\nfrom saga import push\n"
                                "with _db() as c, c:\n    print(json.dumps(push._route(c, [%d], 'test')))" % k4["sid"]],
                               cwd=APP, env=server_env(dburl, state, port, False), capture_output=True, text=True, timeout=60)
            ok("Lauf 2 (K4): ohne Sandbox bekommt dasselbe Abo wieder Auftraege (_route unveraendert)",
               r.stdout.strip().endswith(f"[{k4['sid']}]"), (r.stdout[-200:], r.stderr[-500:]))
        st, page, _ = req(port + 1, "GET", "/", admin=adm_ck("sbx-adm"))
        ok("Lauf 2: Admin-Banner nennt Zurueckgehaltenes und die Befehle", st == 200 and "python run.py sandbox freigeben" in page, page[:300])
        n0 = sinks["ntfy"].conns
        sid = q(dburl, "SELECT id FROM push_sub")[0][0]
        q(dburl, "INSERT INTO push_queue (uid, sub_id, kind, created, next_at) VALUES ('sbx-anna', %s, 'test', %s, 0)", (sid, time.time()))
        ok("Lauf 2: neue Mitteilung ohne Sandbox kommt an (ntfy-Senke)", wait_for(lambda: sinks["ntfy"].conns > n0, 15), sinks["ntfy"].conns)
        n0 = sinks["cal"].conns
        req(port, "GET", f"/api/calendar/events?start={today}&end={d1}&fresh=1", cookie=ck("sbx-anna"))
        ok("Lauf 2: Kalender-Abgleich ohne Sandbox erreicht die CalDAV-Senke", wait_for(lambda: sinks["cal"].conns > n0, 10), sinks["cal"].conns)

        # --- Freigeben: jetzt geht das Zurueckgehaltene hinaus -------------------------------------------------------
        r = run_py(server_env(dburl, state, port, False), ("sandbox", "freigeben"))
        ok("run.py sandbox freigeben: 3 Foederation, 4 Webhook (Seed + K4)", r.returncode == 0 and "Freigegeben: 3 Foederation, 4 Webhook" in r.stdout,
           (r.stdout, r.stderr[-300:]))
        ok("Nach dem Freigeben: Foederations-Ereignis kommt an", wait_for(lambda: sinks["fed"].body_has(mark + "-fed"), 20),
           [x["path"] for x in sinks["fed"].reqs])
        ok("Nach dem Freigeben: Webhook-Zustellung kommt an (Saga-Delivery)", wait_for(lambda: sinks["hook"].body_has("evt_" + mark), 20),
           len(sinks["hook"].reqs))
        if k4:
            ok("Nach dem Freigeben (K4): das beim Einreihen zurueckgehaltene Foederations-Ereignis kommt an",
               wait_for(lambda: sinks["fed"].body_has(mark + "-k4"), 20), [x["path"] for x in sinks["fed"].reqs])
            ok("Nach dem Freigeben (K4): die zurueckgehaltene Webhook-Zustellung ohne Seite kommt an",
               wait_for(lambda: sinks["hook"].body_has(k4["eid"]), 20), len(sinks["hook"].reqs))
        r = run_py(server_env(dburl, state, port, False), ("sandbox", "status"))
        ok("run.py sandbox status: aus, nichts mehr zurueckgehalten", r.returncode == 0 and "Sandbox-Modus: aus" in r.stdout
           and "Zurueckgehalten: 0 Foederation, 0 Webhook" in r.stdout, r.stdout)
        stop(p)
        tb = sum(open(x, encoding="utf-8", errors="replace").read().count("Traceback") for x in logs)
        ok(f"Server-Logs ohne Traceback ({tb})", tb == 0, [open(x).read()[-1500:] for x in logs if "Traceback" in open(x).read()])
        print(f"Serverfehler: {tb}", flush=True)
    finally:
        for p in procs:
            stop(p)
        try:
            with psycopg.connect(real, autocommit=True) as c:
                c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        except Exception as ex:  # noqa: BLE001
            print(f"Wegwerf-DB nicht geloescht: {type(ex).__name__}", flush=True)
        shutil.rmtree(state, ignore_errors=True)


# =====================================================================================================================
# 4. Kindprozesse (Quelltext) und saga-media (Go)
# =====================================================================================================================
KNOWN = {"pg_dump", "pg_restore", "psql", "age", "age-keygen", "tar", "ionice"}


def kindprozesse():
    files = [os.path.join(APP, f) for f in ("app.py", "admin.py", "auth.py", "db.py", "hkcal.py", "run.py")]
    files += [os.path.join(APP, "saga", f) for f in sorted(os.listdir(os.path.join(APP, "saga"))) if f.endswith(".py")]
    progs, bad = set(), []
    for p in files:
        src = open(p, encoding="utf-8").read()
        rel = os.path.relpath(p, APP)
        for m in re.finditer(r"subprocess\.(?:run|Popen|call|check_call|check_output)\(\s*([^,\n]+)", src):
            arg = m.group(1).strip()
            lit = re.match(r"(?:_nice\(\)\s*\+\s*)?\[\s*['\"]([^'\"]+)['\"]", arg)
            if lit:
                progs.add(lit.group(1))
            elif not re.match(r"(?:_age_enc_cmd\(|cmd\b|\[\s*sys\.executable)", arg):
                bad.append(f"{rel}: {arg[:60]}")
        for m in re.finditer(r"cmd\s*=\s*(?:_nice\(\)\s*\+\s*)?\[\s*['\"]([^'\"]+)['\"]", src):
            progs.add(m.group(1))
        if re.search(r"\bos\.(system|popen|exec\w*|spawn\w*)\(|shell\s*=\s*True", src):
            bad.append(f"{rel}: os.system/popen/exec/shell=True")
    ok(f"Kindprozesse nur bekannte Programme ohne eigenes Netz ({', '.join(sorted(progs))})", progs <= KNOWN and not bad,
       (sorted(progs - KNOWN), bad))
    media = os.environ.get("SAGA_MEDIA_BIN") or ""
    horn = os.environ.get("GJALLARHORN_BIN") or ""
    if not (media and os.access(media, os.X_OK)):
        skip("saga-media-Binaer fehlt (SAGA_MEDIA_BIN) - Go-Proben entfallen")
        return
    env = dict(child_env(False), SAGA_SANDBOX="yes", PORT="18931", MEDIA_INTERNAL_PORT="18932", STATE_DIR=tempfile.mkdtemp(prefix="sbx-m-"))
    r = subprocess.run([media, "--", sys.executable, "-c", "import time; time.sleep(5)"], env=env, capture_output=True, text=True, timeout=30)
    ok("saga-media: SAGA_SANDBOX=yes -> Startabbruch", r.returncode == 2 and "SAGA_SANDBOX" in (r.stdout + r.stderr), (r.returncode, r.stderr[-300:]))
    env["SAGA_SANDBOX"] = "1"
    r = subprocess.run([media, "--", sys.executable, "-c", "import time; time.sleep(5)"], env=dict(env, SAGA_TLS="1", BASE_URL="https://sbx.test"), capture_output=True,
                       text=True, timeout=30)
    ok("saga-media: Sandbox mit SAGA_TLS=1 ohne SAGA_SANDBOX_HORN -> Startabbruch", r.returncode == 2 and "SAGA_SANDBOX_HORN" in (r.stdout + r.stderr),
       (r.returncode, r.stderr[-300:]))
    if horn and os.access(horn, os.X_OK):
        env["GJALLARHORN_BIN"] = horn
        p = subprocess.Popen([media, "--", sys.executable, "-c", "import time; time.sleep(6)"], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True)
        try:
            out, _ = p.communicate(timeout=30)
        except subprocess.TimeoutExpired:
            p.kill()
            out, _ = p.communicate()
        ok("saga-media: eingebauter Knoten startet im Sandbox-Modus nicht (laut im Log)",
           "eingebauter Gjallarhorn-Knoten startet nicht" in out and "SAGA_SANDBOX=1" in out, out[-600:])
    else:
        skip("gjallarhorn-Binaer fehlt (GJALLARHORN_BIN)")


try:
    startpruefung()
    proben()
    db_name()
    server_probe()
    kindprozesse()
finally:
    pass
print(f"\nSANDBOX {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
sys.exit(0 if res and all(res) else 1)
