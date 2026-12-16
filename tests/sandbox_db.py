"""Sandbox-Modus und Datenbank (Bugs-DB 2928): Erlaubnisliste fuer die Datenbank, Produktiv-Marke, entschaerfen, Waechter.

Laeuft in der Testumgebung (tools/testumgebung/umgebung.sh lauf server <slot> sandbox_db.py, root): die Attrappe um0
(10.78.<slot>.1) gilt als "fremde" Datenbank - ein Postgres-Lauscher dort zaehlt Verbindungsversuche, nichts verlaesst den
Rechner. Ohne um0 laufen die Abbruch-Proben mit 192.0.2.x (TEST-NET, nie erreicht) und ohne Lauscher. Synthetische
Daten, eigene Wegwerf-Datenbanken auf demselben Postgres-Server; die Datenbank des Laufs bleibt unberuehrt.

1. Erlaubnisliste: fremde IP, fremder Name, host=a,b mit einem fremden Host, hostaddr=, PGHOST, PGHOSTADDR, service=,
   PGSERVICE, POSTGRES_HOST, Netzfreigabe ohne DB-Freigabe -> Startabbruch vor jeder Verbindung (Exit != 0, Lauscher und
   getaddrinfo zaehlen 0). Erlaubt: Unix-Socket, localhost, 127.0.0.1, db (per /etc/hosts des Laufs),
   SAGA_SANDBOX_DB_ALLOW (Name und IP). Ohne Sandbox unveraendert (auch fremde Adresse wie in Compose). Laufzeit:
   psycopg.connect/Connection/AsyncConnection/Pool, db.DATABASE_URL geaendert, pg_dump-Umgebung -> gesperrt.
2. Produktiv-Marke: Migration 61 (leer und bestehend, idempotent), markieren (zweimal), Warnung in Log und Admin nur ohne
   Sandbox und ohne Marke, Serverstart mit Sandbox auf markierter DB bricht ab, init_schema laeuft, Schreibbefehle
   verweigert, backup erlaubt; Marke wandert mit Backup/restore.
3. entschaerfen: verweigert ohne Sandbox, mit falschem Namen, ohne Bestaetigung; Abbruch mitten drin (Testhaken) aendert
   nichts; danach kein einziger Geheimwert mehr im Dump, alle normalen Werte unveraendert, Sitzungen beendet, Marke weg,
   Sandbox-Server startet.
4. Waechter: jede Spalte mit Geheimnis-Namen (echtes Schema), auth.SECRET_FIELDS, auth.DEFAULTS und die setting-/user_kv-
   Schluessel im Quelltext stehen im Verzeichnis saga/geheimnisse.py - mit Gegenprobe.
"""
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)

import psycopg  # noqa: E402
from psycopg.conninfo import conninfo_to_dict, make_conninfo  # noqa: E402

res = []


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c or info is None else f"-> {str(info)[:700]}", flush=True)


def skip(n):
    print("SKIP", n, flush=True)


def um0_ip():
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", "um0"], capture_output=True, text=True, timeout=5).stdout
    except OSError:
        return None
    m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)/", out)
    return m.group(1) if m else None


REAL = os.environ.get("DATABASE_URL") or "postgresql://saga@/saga?host=/tmp&port=55432"
IP = um0_ip()
FREMD = IP or "192.0.2.7"
PORT = int(os.environ.get("SBXDB_PORT", "18951"))
_PG = [k for k in os.environ if k.startswith("PG") and k not in ("PGPASSFILE",)]


def child_env(sandbox, **extra):
    e = {k: v for k, v in os.environ.items() if not k.startswith("SAGA_SANDBOX") and k not in _PG}
    e.update(PYTHONPATH=APP, SAGA_SKIP_BACKUP="1", SAGA_UPDATE_CHECK="0")
    for k in ("SAGA_PUSH_RELAY_URL", "SAGA_MEDIA_KEY", "SAGA_INTERNAL_PORT", "SAGA_TEST_HOOKS", "SAGA_TEST_ENTSCHAERFEN_ABBRUCH"):
        e.pop(k, None)
    if sandbox:
        e["SAGA_SANDBOX"] = "1"
    for k, v in extra.items():
        if v is None:
            e.pop(k, None)
        else:
            e[k] = v
    return e


def py(code, env, args=(), timeout=90, stdin=None):
    return subprocess.run([sys.executable, "-c", code, *args], cwd=APP, env=env, capture_output=True, text=True, timeout=timeout,
                          input=stdin)


def run_py(env, args, timeout=120, stdin=None):
    return subprocess.run([sys.executable, "run.py", *args], cwd=APP, env=env, capture_output=True, text=True, timeout=timeout,
                          input=stdin)


def last_json(out):
    lines = [x for x in out.splitlines() if x.startswith("{")]
    return json.loads(lines[-1]) if lines else None


class PgSink:
    """Postgres-Attrappe: nimmt TCP-Verbindungen an, zaehlt sie und schliesst sofort."""

    def __init__(self, ip):
        self.n = 0
        self.s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.s.bind((ip, 0))
        self.s.listen(16)
        self.port = self.s.getsockname()[1]
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            self.n += 1
            c.close()


def newdb(tag):
    name = f"saga_sbd_{tag}_{secrets.token_hex(3)}"
    with psycopg.connect(REAL, autocommit=True) as c:
        c.execute(f"CREATE DATABASE {name}")
    return name, make_conninfo(REAL, dbname=name)


def dropdb(name):
    try:
        with psycopg.connect(REAL, autocommit=True) as c:
            c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
    except psycopg.Error as ex:
        print(f"(Aufraeumen {name}: {ex})")


def q(url, sql, args=()):
    with psycopg.connect(url, autocommit=True) as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else None


# =====================================================================================================================
# 1. Erlaubnisliste
# =====================================================================================================================
PROBE = r"""
import json, os, socket
calls = {"dns": 0}
_real = socket.getaddrinfo
def _counting(*a, **k):
    calls["dns"] += 1
    return _real(*a, **k)
socket.getaddrinfo = _counting
out = {}
try:
    import db
    out["imported"] = True
    try:
        db.wait_ready(int(os.environ.get("PROBE_WAIT", "2")))
        out["ready"] = True
    except SystemExit as e:
        out["exit"] = str(e)[:300]
    except Exception as e:
        out["err"] = type(e).__name__ + ": " + str(e)[:300]
except SystemExit as e:
    out["abort"] = str(e)[:700]
out["dns"] = calls["dns"]
print(json.dumps(out), flush=True)
if out.get("abort"):
    raise SystemExit(out["abort"])
"""


def probe(sandbox, sink=None, **extra):
    n0 = sink.n if sink else 0
    r = py(PROBE, child_env(sandbox, **extra), timeout=60)
    d = last_json(r.stdout) or {"stderr": r.stderr[-400:]}
    d["rc"] = r.returncode
    d["conns"] = (sink.n - n0) if sink else None
    time.sleep(0.05)
    if sink:
        d["conns"] = sink.n - n0
    return d


def aborted(d, *words):
    return bool(d.get("abort")) and not d.get("imported") and d.get("dns") == 0 and d.get("conns") in (0, None) \
        and all(w in d["abort"] for w in words) and "Saga startet nicht" in d["abort"]


def erlaubnisliste():
    sink = PgSink(IP) if IP else None
    sp = sink.port if sink else 6543
    dbn = conninfo_to_dict(REAL).get("dbname") or "saga"
    fremd_url = f"postgresql://saga@{FREMD}:{sp}/{dbn}"
    if not sink:
        skip("keine Attrappe um0 - Lauscher-Proben entfallen (Abbruch-Proben mit TEST-NET-Adresse)")
    # Gegenprobe: ohne Sandbox erreicht der Versuch den Lauscher (beweist, dass der Lauscher zaehlt)
    if sink:
        d = probe(False, sink, DATABASE_URL=fremd_url, PROBE_WAIT="1")
        ok("Ohne Sandbox: fremde Adresse wie bisher (Import ok, Verbindungsversuch kommt an) - Gegenprobe Lauscher",
           d.get("imported") and d["conns"] >= 1, d)
        d = probe(False, sink, DATABASE_URL=f"host=localhost hostaddr={FREMD} port={sp} dbname={dbn} user=saga", PROBE_WAIT="1")
        ok("Ohne Sandbox: hostaddr= umgeht host (Verbindung geht an hostaddr) - Gegenprobe", d["conns"] >= 1, d)
    else:
        d = probe(False, None, DATABASE_URL=fremd_url, PROBE_WAIT="1")
        ok("Ohne Sandbox: fremde Adresse wie bisher (Import ok, kein Abbruch)", d.get("imported") and not d.get("abort"), d)
    cases = [
        ("fremde IP in DATABASE_URL", dict(DATABASE_URL=fremd_url), (FREMD,)),
        ("fremder Name in DATABASE_URL", dict(DATABASE_URL=f"postgresql://saga@prod-db.sbx.example:{sp}/{dbn}"), ("prod-db.sbx.example",)),
        ("host=/tmp,<fremd> (einer von mehreren Hosts fremd)",
         dict(DATABASE_URL=f"host=/tmp,{FREMD} port=55432,{sp} dbname={dbn} user=saga"), (FREMD,)),
        ("URL mit zwei Hosts, zweiter fremd", dict(DATABASE_URL=f"postgresql://saga@localhost:55432,{FREMD}:{sp}/{dbn}"), (FREMD,)),
        ("hostaddr= neben erlaubtem host", dict(DATABASE_URL=f"host=localhost hostaddr={FREMD} port={sp} dbname={dbn} user=saga"),
         ("hostaddr",)),
        ("PGHOST aus der Umgebung (Adresse ohne Host)", dict(DATABASE_URL=f"postgresql://saga@/{dbn}", PGHOST=FREMD, PGPORT=str(sp)),
         ("PGHOST",)),
        ("PGHOST neben Socket-Adresse", dict(DATABASE_URL=REAL, PGHOST=FREMD), ("PGHOST",)),
        ("PGHOSTADDR aus der Umgebung", dict(DATABASE_URL=REAL, PGHOSTADDR=FREMD), ("PGHOSTADDR",)),
        ("service= in der Adresse", dict(DATABASE_URL=f"service=prod dbname={dbn}"), ("service",)),
        ("PGSERVICE aus der Umgebung", dict(DATABASE_URL=REAL, PGSERVICE="prod"), ("PGSERVICE",)),
        ("POSTGRES_HOST ohne DATABASE_URL", dict(DATABASE_URL=None, POSTGRES_HOST=FREMD, POSTGRES_PORT=str(sp)), ("POSTGRES_HOST",)),
        ("Netzfreigabe SAGA_SANDBOX_ALLOW gibt keine Datenbank frei", dict(DATABASE_URL=fremd_url, SAGA_SANDBOX_ALLOW=f"{FREMD}:{sp}"),
         (FREMD,)),
        ("SAGA_SANDBOX_DB_ALLOW mit anderem Port", dict(DATABASE_URL=fremd_url, SAGA_SANDBOX_DB_ALLOW=f"{FREMD}:{sp + 1}"), (FREMD,)),
        ("0.0.0.0 ist kein Loopback", dict(DATABASE_URL=f"postgresql://saga@0.0.0.0:{sp}/{dbn}"), ("0.0.0.0",)),
    ]
    for name, env, words in cases:
        d = probe(True, sink, **env)
        ok(f"Sandbox, {name}: Startabbruch vor jeder Verbindung (Exit != 0, kein DNS, Lauscher 0)",
           d["rc"] != 0 and aborted(d, *words), d)
        if name == "fremde IP in DATABASE_URL":
            ok("Meldung nennt die Erlaubnisliste und keine Zugangsdaten", "SAGA_SANDBOX_DB_ALLOW" in d.get("abort", "")
               and "postgresql://" not in d.get("abort", ""), d.get("abort"))
    r = run_py(child_env(True, DATABASE_URL=fremd_url), ("version",))
    ok("run.py version (importiert db) bricht mit fremder Adresse ab", r.returncode != 0 and "nicht freigegeben" in r.stderr, r.stderr[-300:])
    r = run_py(child_env(True, DATABASE_URL=fremd_url), ("sandbox", "status"))
    ok("run.py sandbox status bricht mit fremder Adresse ab", r.returncode != 0 and "nicht freigegeben" in r.stderr, r.stderr[-300:])
    r = run_py(child_env(True, SAGA_SANDBOX_DB_ALLOW="a b"), ("version",))
    ok("SAGA_SANDBOX_DB_ALLOW ungueltig -> Startabbruch", r.returncode != 0 and "SAGA_SANDBOX_DB_ALLOW" in r.stderr, r.stderr[-300:])
    r = run_py(child_env(False, SAGA_SANDBOX_DB_ALLOW="x"), ("version",))
    ok("SAGA_SANDBOX_DB_ALLOW ohne Sandbox: Hinweis wirkungslos, Start normal", r.returncode == 0 and "wirkungslos" in r.stderr, r.stderr[-300:])

    # --- erlaubt ---------------------------------------------------------------------------------------------------
    d = probe(True, sink, DATABASE_URL=REAL)
    ok("Sandbox, Unix-Socket (host=/tmp&port=55432 wie innen.sh): Start wie bisher", d.get("ready") and d["conns"] in (0, None), d)
    tcp = False
    try:
        socket.create_connection(("127.0.0.1", 55432), 1).close()
        tcp = True
    except OSError:
        skip("kein TCP-Weg 127.0.0.1:55432 (pgfwd der Testumgebung) - localhost/127.0.0.1/db entfallen")
    if tcp:
        for h in ("localhost", "127.0.0.1"):
            d = probe(True, sink, DATABASE_URL=f"postgresql://saga@{h}:55432/{dbn}")
            ok(f"Sandbox, {h}: Start wie bisher", d.get("ready"), d)
        hosts_ok = os.access("/etc/hosts", os.W_OK) and IP is not None      # nur im Mount-Namensraum des Laufs
        if hosts_ok:
            with open("/etc/hosts", encoding="utf-8") as f:
                old = f.read()
            try:
                with open("/etc/hosts", "a", encoding="utf-8") as f:
                    f.write("\n127.0.0.1 db sbxdb.test\n")
                d = probe(True, sink, DATABASE_URL=f"postgresql://saga@db:55432/{dbn}")
                ok("Sandbox, Compose-Name db (per /etc/hosts): Start wie bisher (Name aufloesbar)", d.get("ready") and d["dns"] >= 1, d)
                d = probe(True, sink, DATABASE_URL=None, POSTGRES_HOST="db", POSTGRES_PORT="55432", POSTGRES_DB=dbn, POSTGRES_USER="saga")
                ok("Sandbox, POSTGRES_HOST=db (Compose ohne DATABASE_URL): Start wie bisher", d.get("ready"), d)
                d = probe(True, sink, DATABASE_URL=f"postgresql://saga@sbxdb.test:55432/{dbn}")
                ok("Sandbox, Name nur in /etc/hosts (nicht auf der Liste): Startabbruch", aborted(d, "sbxdb.test"), d)
                d = probe(True, sink, DATABASE_URL=f"postgresql://saga@sbxdb.test:55432/{dbn}", SAGA_SANDBOX_DB_ALLOW="sbxdb.test:55432")
                ok("Sandbox, Name aus SAGA_SANDBOX_DB_ALLOW: Start wie bisher", d.get("ready"), d)
            finally:
                with open("/etc/hosts", "w", encoding="utf-8") as f:
                    f.write(old)
        else:
            skip("/etc/hosts nicht beschreibbar (nur in der Testumgebung) - db/Listennamen entfallen")
    if sink:
        d = probe(True, sink, DATABASE_URL=fremd_url, SAGA_SANDBOX_DB_ALLOW=f"{FREMD}:{sp}", PROBE_WAIT="1")
        ok("Sandbox, IP aus SAGA_SANDBOX_DB_ALLOW: kein Abbruch, Verbindung geht hinaus (Lauscher zaehlt)",
           d.get("imported") and d["conns"] >= 1, d)
        d = probe(True, sink, DATABASE_URL=fremd_url, SAGA_SANDBOX_DB_ALLOW=f"{FREMD}", PROBE_WAIT="1")
        ok("Sandbox, IP ohne Port in SAGA_SANDBOX_DB_ALLOW: jeder Port", d.get("imported") and d["conns"] >= 1, d)

    # --- Laufzeit: geaenderte Adressen --------------------------------------------------------------------------------
    RUNTIME = r"""
import asyncio, json, os, sys
import db, psycopg
from saga import sandbox
fremd, ip, real = sys.argv[1], sys.argv[2], sys.argv[3]
out = {}
def t(name, f):
    try:
        f()
        out[name] = "ok"
    except sandbox.DBBlocked:
        out[name] = "blocked"
    except BaseException as e:
        out[name] = type(e).__name__
t("psycopg.connect", lambda: psycopg.connect(fremd, connect_timeout=2).close())
t("Connection.connect", lambda: psycopg.Connection.connect(fremd, connect_timeout=2).close())
t("hostaddr als Schluesselwort", lambda: psycopg.connect(real, hostaddr=ip, connect_timeout=2).close())
async def a():
    c = await psycopg.AsyncConnection.connect(fremd, connect_timeout=2)
    await c.close()
t("AsyncConnection.connect", lambda: asyncio.run(a()))
def pool():
    from psycopg_pool import ConnectionPool
    p = ConnectionPool(fremd, min_size=1, open=False, timeout=2)
    try:
        p.open(wait=True, timeout=2)
    finally:
        p.close(timeout=1)
t("psycopg_pool", pool)
db.DATABASE_URL = fremd
t("db.wait_ready mit geaenderter Adresse", lambda: db.wait_ready(2))
t("db.schema_version", lambda: db.schema_version())
db.DATABASE_URL = real
os.environ["PGHOSTADDR"] = ip
t("db._pg_env (pg_dump/psql) mit PGHOSTADDR", db._pg_env)
del os.environ["PGHOSTADDR"]
t("erlaubte Adresse", lambda: psycopg.connect(real).close())
print(json.dumps(out))
"""
    n0 = sink.n if sink else 0
    r = py(RUNTIME, child_env(True), (fremd_url, FREMD, REAL), timeout=90)
    d = last_json(r.stdout) or {}
    exp_block = ("psycopg.connect", "Connection.connect", "hostaddr als Schluesselwort", "AsyncConnection.connect",
                 "db.wait_ready mit geaenderter Adresse", "db.schema_version", "db._pg_env (pg_dump/psql) mit PGHOSTADDR")
    ok("Laufzeit: jede Verbindung an eine fremde Adresse gesperrt (DBBlocked), erlaubte Adresse geht",
       all(d.get(k) == "blocked" for k in exp_block) and d.get("psycopg_pool") not in (None, "ok") and d.get("erlaubte Adresse") == "ok",
       (d, r.stderr[-400:]))
    if sink:
        ok("Laufzeit: Lauscher sah keinen Versuch", sink.n - n0 == 0, sink.n - n0)
    ok("Laufzeit: gedrosselte Log-Zeile 'sandbox: gesperrt db'", "sandbox: gesperrt db" in r.stderr, r.stderr[-300:])


# =====================================================================================================================
# 2. Produktiv-Marke
# =====================================================================================================================
def secret():
    return os.environ.get("SECRET_KEY") or os.environ.get("SESSION_SECRET") or ""


def adm_ck(aid):
    from itsdangerous import TimestampSigner
    sa = TimestampSigner(hashlib.sha256(("hk-admin|" + secret()).encode()).hexdigest())
    return sa.sign(base64.b64encode(json.dumps({"aid": aid, "ep": time.time() + 5, "csrf": "x"}).encode())).decode()


def req(port, path, admin=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    h = {"Host": f"127.0.0.1:{port}", "Accept-Language": "de"}
    if admin:
        h["Cookie"] = "hk_admin=" + admin
    c.request("GET", path, headers=h)
    r = c.getresponse()
    body = r.read().decode("utf-8", "replace")
    c.close()
    return r.status, body


def server_env(url, state, sandbox):
    return child_env(sandbox, DATABASE_URL=url, STATE_DIR=state, PORT=str(PORT), ADMIN_PORT=str(PORT + 1), HOST="127.0.0.1",
                     ADMIN_HOST="127.0.0.1", BASE_URL=f"http://127.0.0.1:{PORT}", CANONICAL_REDIRECT="false")


def server(url, state, sandbox, tag, argv=("run.py",)):
    """Server starten -> (laeuft?, log, proc). Laeuft er, beendet ihn stop(). argv: anderer Einstieg (z. B. uvicorn app:app)."""
    log = os.path.join(state, f"server-{tag}.log")
    lf = open(log, "w")
    p = subprocess.Popen([sys.executable, *argv], cwd=APP, env=server_env(url, state, sandbox), stdout=lf, stderr=subprocess.STDOUT)
    t0 = time.time()
    up = False
    while time.time() - t0 < 60 and p.poll() is None:
        try:
            if req(PORT, "/healthz")[0] == 200:
                up = True
                break
        except OSError:
            pass
        time.sleep(0.2)
    lf.close()
    return up, log, p


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(15)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


ADMIN_SEED = r"""
import auth, db
db.init_schema()
auth.create_user("sbd-adm", None, "Admin Sandbox", is_admin=True)
print("{}")
"""


def marke():
    name, url = newdb("marke")
    state = tempfile.mkdtemp(prefix="sbd-state-")
    try:
        r = py("import db; db.init_schema(); db.init_schema(); print('{}')", child_env(False, DATABASE_URL=url, STATE_DIR=state))
        v = q(url, "SELECT max(v) FROM schema_version")[0][0]
        t = q(url, "SELECT to_regclass('public.instanz')")[0][0]
        ok("Migration 61 auf leerer DB, zweimal (idempotent): Tabelle instanz da", r.returncode == 0 and v >= 61 and t, (r.stderr[-300:], v))
        q(url, "DROP TABLE instanz")
        q(url, "DELETE FROM schema_version WHERE v >= 61")
        r = py("import db; db.init_schema(); print('{}')", child_env(False, DATABASE_URL=url, STATE_DIR=state))
        ok("Migration 61 auf bestehender DB (Stand 60): Tabelle neu, Stand 61",
           r.returncode == 0 and q(url, "SELECT to_regclass('public.instanz')")[0][0] and q(url, "SELECT max(v) FROM schema_version")[0][0] >= 61,
           r.stderr[-300:])
        r = py(ADMIN_SEED, child_env(False, DATABASE_URL=url, STATE_DIR=state))
        ok("Admin-Konto angelegt", r.returncode == 0, r.stderr[-300:])

        # --- unmarkiert -----------------------------------------------------------------------------------------------
        r = run_py(child_env(False, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "status"))
        ok("status ohne Marke: 'nicht gesetzt' mit Befehl", r.returncode == 0 and "Produktiv-Marke: nicht gesetzt" in r.stdout
           and "sandbox markieren" in r.stdout, r.stdout + r.stderr[-200:])
        up, log, p = server(url, state, False, "ohne-ohne")
        try:
            st, page = req(PORT + 1, "/", admin=adm_ck("sbd-adm")) if up else (0, "")
            ok("Ohne Sandbox, ohne Marke: Server startet, Warnung im Log", up and "Produktiv-Marke fehlt" in text(log), text(log)[-500:])
            ok("Ohne Sandbox, ohne Marke: Banner im Admin-Bereich mit dem Befehl (keine .adm-flash)",
               st == 200 and "Produktiv-Marke fehlt." in page and "python run.py sandbox markieren" in page
               and 'class="adm-flash' not in page, page[:300])
        finally:
            stop(p)
        up, log, p = server(url, state, True, "mit-ohne")
        try:
            st, page = req(PORT + 1, "/", admin=adm_ck("sbd-adm")) if up else (0, "")
            ok("Mit Sandbox, ohne Marke: Server startet, keine Warnung (Log, Admin)", up and "Produktiv-Marke fehlt" not in text(log)
               and st == 200 and "Produktiv-Marke fehlt" not in page and "Sandbox-Modus (SAGA_SANDBOX=1)" in page, text(log)[-400:])
        finally:
            stop(p)

        # --- markieren --------------------------------------------------------------------------------------------------
        r = run_py(child_env(False, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "markieren"))
        ok("markieren: Marke gesetzt, Ausgabe sagt es", r.returncode == 0 and "Produktiv-Marke gesetzt" in r.stdout
           and q(url, "SELECT count(*) FROM instanz WHERE k='produktiv'")[0][0] == 1, r.stdout + r.stderr[-300:])
        at = q(url, "SELECT at FROM instanz WHERE k='produktiv'")[0][0]
        r = run_py(child_env(False, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "markieren"))
        ok("markieren zum zweiten Mal: 'schon markiert', nichts geaendert", r.returncode == 0 and "schon markiert" in r.stdout
           and q(url, "SELECT at FROM instanz WHERE k='produktiv'")[0][0] == at, r.stdout)
        up, log, p = server(url, state, False, "ohne-mit")
        try:
            st, page = req(PORT + 1, "/", admin=adm_ck("sbd-adm")) if up else (0, "")
            ok("Ohne Sandbox, mit Marke (Produktion): Start wie bisher, keine Warnung (Log, Admin)",
               up and "Produktiv-Marke fehlt" not in text(log) and st == 200 and "Produktiv-Marke fehlt" not in page, text(log)[-400:])
        finally:
            stop(p)
        up, log, p = server(url, state, True, "mit-mit")
        try:
            rc = p.wait(30) if not up else None
        except subprocess.TimeoutExpired:
            rc = None
        finally:
            stop(p)
        lg = text(log)
        ok("Mit Sandbox, mit Marke: Serverstart bricht ab (Exit != 0, Meldung nennt sandbox entschaerfen)",
           not up and rc not in (None, 0) and "Produktiv-Marke" in lg and "sandbox entschaerfen" in lg, (rc, lg[-500:]))
        # Pruefer 2928: anderer Einstieg ohne run.py - uvicorn app:app direkt (Waechter im lifespan von app.py)
        up, log, p = server(url, state, True, "mit-mit-uvicorn",
                            argv=("-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", str(PORT)))
        try:
            rc = p.wait(30) if not up else None
        except subprocess.TimeoutExpired:
            rc = None
        finally:
            stop(p)
        lg = text(log)
        ok("Mit Sandbox, mit Marke: auch uvicorn app:app direkt bricht ab (lifespan, Exit != 0)",
           not up and rc not in (None, 0) and "Produktiv-Marke" in lg, (rc, lg[-500:]))
        r = py("import db; db.init_schema(); print('{}')", child_env(True, DATABASE_URL=url, STATE_DIR=state))
        ok("Mit Sandbox, mit Marke: init_schema (Migrationen ohne Server) laeuft", r.returncode == 0, r.stderr[-300:])
        n_users = q(url, "SELECT count(*) FROM users")[0][0]
        for args, what, stdin in ((("einstellen", "chat_v3=1"), "einstellen", None),
                                  (("benutzer-anlegen", "sbd-neu"), "benutzer-anlegen", "Test-Pw-123456\n"),
                                  (("admin-passwort", "sbd-adm"), "admin-passwort", None),
                                  (("sandbox", "verwerfen"), "sandbox verwerfen", None),
                                  (("restore", "/nicht/da.dump"), "restore", None)):
            r = run_py(child_env(True, DATABASE_URL=url, STATE_DIR=state), args, stdin=stdin)
            ok(f"Mit Sandbox, mit Marke: run.py {what} verweigert (nichts geaendert)",
               r.returncode != 0 and "Produktiv-Marke" in r.stderr and "Nichts geaendert" in r.stderr, (r.returncode, r.stderr[-300:]))
        ok("... kein Konto angelegt", q(url, "SELECT count(*) FROM users")[0][0] == n_users)
        r = run_py(child_env(True, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "status"))
        ok("Mit Sandbox, mit Marke: status erlaubt (zeigt Marke)", r.returncode == 0 and "Produktiv-Marke: gesetzt" in r.stdout, r.stdout)
        r = run_py(child_env(True, DATABASE_URL=url, STATE_DIR=state), ("backup",))
        m = re.search(r"Backup: (\S+\.dump)", r.stdout)
        ok("Mit Sandbox, mit Marke: backup (nur lesen) erlaubt", r.returncode == 0 and m, r.stdout + r.stderr[-300:])

        # --- Marke wandert mit: Backup -> restore in eine leere DB -----------------------------------------------------
        if m:
            name2, url2 = newdb("rest")
            try:
                r = run_py(child_env(False, DATABASE_URL=url2, STATE_DIR=state), ("restore", m.group(1)), timeout=300)
                ok("Backup einer markierten DB, in leere DB zurueckgespielt: Marke ist mit dabei",
                   r.returncode == 0 and q(url2, "SELECT count(*) FROM instanz WHERE k='produktiv'")[0][0] == 1, r.stderr[-300:])
                up, log, p = server(url2, state, True, "kopie")
                stop(p)
                ok("... und die Kopie startet mit Sandbox nicht als Server", not up and "sandbox entschaerfen" in text(log), text(log)[-300:])
            finally:
                dropdb(name2)
    finally:
        dropdb(name)


# =====================================================================================================================
# 3. entschaerfen
# =====================================================================================================================
SEED = r'''
import json, sys, time
import auth, db
from saga import geheimnisse as G
mark, norm = sys.argv[1], sys.argv[2]
db.init_schema()
auth.create_user("sbd-anna", None, "Anna " + norm)
auth.create_user("sbd-adm", None, "Admin " + norm, is_admin=True)
cnt = [0]
def g():
    cnt[0] += 1
    return f"{mark}-{cnt[0]}"
with db.connect() as c, c:
    cols = {}
    for t, col, typ, nul, dflt in c.execute("SELECT table_name, column_name, data_type, is_nullable, column_default FROM "
                                             "information_schema.columns WHERE table_schema='public' ORDER BY ordinal_position").fetchall():
        cols.setdefault(t, []).append((col, typ, nul, dflt))
    def fill(t, fixed=None, geheim=True):
        vals = dict(fixed or {})
        for col, typ, nul, dflt in cols[t]:
            if col in vals or str(dflt or "").startswith("nextval("):
                continue
            if typ in ("text", "character varying"):
                vals[col] = g() if geheim else f"{norm}-{t}-{col}"
            elif typ == "jsonb":
                vals[col] = json.dumps({"x": g() if geheim else norm})
            elif typ == "bytea":
                vals[col] = (g() if geheim else norm).encode()
            elif nul == "NO" and dflt is None:
                vals[col] = {"double precision": time.time(), "boolean": False}.get(typ, 1)
        ks = list(vals)
        typ = {col: ty for col, ty, _, _ in cols[t]}
        ph = ["?::boolean" if typ.get(k) == "boolean" else "?" for k in ks]        # db.Conn macht aus bool eine Zahl
        args = [("true" if vals[k] else "false") if typ.get(k) == "boolean" else vals[k] for k in ks]
        r = c.execute(f"INSERT INTO {t} ({', '.join(ks)}) VALUES ({', '.join(ph)})", tuple(args))
        return getattr(r, "lastrowid", None)
    # normale Daten (bleiben)
    now = time.time()
    job = fill("job", {"uid": "sbd-anna", "kind": "ai.task", "state": "done", "ended_at": now, "plan": "{}"}, geheim=False)
    hook = fill("webhook", {"secret_enc": g(), "token_id": 1, "uid": "sbd-anna", "url": "http://127.0.0.1:9/hook", "events": '["ping"]',
                            "roots": None, "active": 0, "last_error": ""}, geheim=False)
    for i in (901, 902):
        fill("raum_device", {"token_hash": g(), "id": i, "uid": "sbd-anna", "prefix": f"{norm}-{i}", "gesperrt": True,
                             "einstellungen": "{}"}, geheim=False)
    fill("user_backup", {"secret": g(), "uid": "sbd-anna", "cfg": json.dumps({"n": norm}), "state": ""}, geheim=False)
    fill("user_ha", {"token_enc": g(), "uid": "sbd-anna", "url": "http://127.0.0.1:9", "pinned_ips": "", "hinweise": "{}"}, geheim=False)
    fill("fed_peer", {"id": 7, "status": "pending", "host": "127.0.0.1:9", "base_url": "http://127.0.0.1:9", "caps": "[]", "opts": "{}",
                      "dir_cfg": "{}", "protocol": 2}, geheim=False)
    # Geheimes: jede Tabelle aus G.TABELLEN mit einer Zeile voller Geheimwerte (Eltern zuerst)
    fixed = {"oauth_client": {"id": mark + "-cl"}, "pair_code": {"state": "open"}, "fed_self": {"id": 1}}
    done = set()
    fill("oauth_client", fixed["oauth_client"]); done.add("oauth_client")
    grant = fill("oauth_grant", {"client_id": mark + "-cl"}); done.add("oauth_grant")
    sub = fill("push_sub"); done.add("push_sub")
    for t in G.TABELLEN:
        if t in done:
            continue
        f = dict(fixed.get(t) or {})
        names = [x[0] for x in cols[t]]
        if "grant_id" in names:
            f["grant_id"] = grant
        if "sub_id" in names:
            f["sub_id"] = sub
        if "job_id" in names:
            f["job_id"] = job
        if "hook_id" in names:
            f["hook_id"] = hook
        if "peer_id" in names:
            f["peer_id"] = 7
        fill(t, f)
    for k, art in G.EINSTELLUNGEN.items():
        if not G.geheim(art):
            continue
        v = {"priv": g()} if art == G.ALLES else dict({f: g() for f in art}, normal_feld=norm)
        c.execute("INSERT INTO setting (k, v) VALUES (?, ?) ON CONFLICT (k) DO UPDATE SET v=EXCLUDED.v", (k, json.dumps(v)))
    for k, art in G.KONTO_KV.items():
        if not G.geheim(art):
            continue
        kk = k[:-1] + "x" if k.endswith("*") else k
        v = g() if art == G.ALLES else json.dumps(dict({f: g() for f in art}, voice_id=norm))
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES ('sbd-anna', ?, ?)", (kk, v))
    c.execute("INSERT INTO user_kv (uid, k, v) VALUES ('sbd-anna', 'lang', ?)", (norm,))
    c.execute("UPDATE users SET logout_at=1")
print(json.dumps({"n": cnt[0]}))
'''


def dump_counts(url, *marks):
    d = conninfo_to_dict(url)
    env = {k: v for k, v in os.environ.items() if k not in _PG}
    for k, e in (("host", "PGHOST"), ("port", "PGPORT"), ("user", "PGUSER"), ("password", "PGPASSWORD"), ("dbname", "PGDATABASE")):
        if d.get(k):
            env[e] = str(d[k])
    r = subprocess.run(["pg_dump", "--data-only", "--no-owner"], env=env, capture_output=True, text=True, timeout=300)
    if r.returncode:
        return None
    return [r.stdout.count(m) for m in marks]


def entschaerfen():
    from saga import geheimnisse as G
    name, url = newdb("ent")
    state = tempfile.mkdtemp(prefix="sbd-ent-")
    mark, norm = "GEHEIM" + secrets.token_hex(4), "NORMAL" + secrets.token_hex(4)
    try:
        r = py(SEED, child_env(False, DATABASE_URL=url, STATE_DIR=state), (mark, norm))
        ok("Wegwerf-DB mit Geheimnissen in jeder Tabelle/Spalte/Einstellung/user_kv des Verzeichnisses (synthetisch)",
           r.returncode == 0, r.stderr[-1500:])
        if r.returncode:
            return
        run_py(child_env(False, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "markieren"))
        before = dump_counts(url, mark, norm)
        ok("Vorher: Geheimwerte und normale Werte im Dump", before and before[0] > 30 and before[1] > 5, before)
        steps = len(G.TABELLEN) + sum(1 for a in G.SPALTEN.values() if a == G.LEEREN) \
            + sum(1 for a in G.EINSTELLUNGEN.values() if G.geheim(a)) + sum(1 for a in G.KONTO_KV.values() if G.geheim(a)) + 1

        def unchanged(what, r):
            ok(f"{what}: verweigert/abgebrochen, nichts geaendert, Marke bleibt",
               r.returncode != 0 and dump_counts(url, mark, norm) == before
               and q(url, "SELECT count(*) FROM instanz WHERE k='produktiv'")[0][0] == 1, (r.returncode, r.stdout[-300:], r.stderr[-400:]))
        r = run_py(child_env(False, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "entschaerfen", "--ja", name))
        unchanged("entschaerfen ohne Sandbox", r)
        ok("... Meldung nennt SAGA_SANDBOX=1", "SAGA_SANDBOX=1" in r.stderr, r.stderr[-200:])
        r = run_py(child_env(True, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "entschaerfen", "--ja", "saga"))
        unchanged("entschaerfen mit falschem DB-Namen", r)
        r = run_py(child_env(True, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "entschaerfen"), stdin="")
        unchanged("entschaerfen ohne Bestaetigung (kein Terminal)", r)
        ok("... Liste vorher: Anzahlen, keine Inhalte", "api_token" in r.stdout and "fed_self" in r.stdout and "oidc.client_secret" in r.stdout
           and mark not in r.stdout and mark not in r.stderr, r.stdout[-600:])
        for n in (3, steps):
            r = run_py(child_env(True, DATABASE_URL=url, STATE_DIR=state, SAGA_TEST_HOOKS="1", SAGA_TEST_ENTSCHAERFEN_ABBRUCH=str(n)),
                       ("sandbox", "entschaerfen", "--ja", name))
            unchanged(f"Fehler mitten drin (Testhaken nach Schritt {n} von {steps})", r)
        r = run_py(child_env(True, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "entschaerfen", "--ja", name))
        after = dump_counts(url, mark, norm)
        ok("entschaerfen mit Sandbox und richtigem Namen: Erfolg, Marke entfernt", r.returncode == 0 and "Produktiv-Marke entfernt" in r.stdout
           and q(url, "SELECT count(*) FROM instanz")[0][0] == 0, r.stdout[-500:] + r.stderr[-500:])
        ok("Danach: kein einziger Geheimwert mehr in der Datenbank (Dump)", after and after[0] == 0, after)
        ok("Danach: alle normalen Werte unveraendert (Konten, Hook, Raumdisplays, Einstellungen, user_kv)", after and after[1] == before[1],
           (before, after))
        ok("Ausgabe ohne Inhalte", mark not in r.stdout + r.stderr)
        rows = {t: q(url, f"SELECT count(*) FROM {t}")[0][0] for t in G.TABELLEN}
        ok("Tabellen des Verzeichnisses (Tokens, Abos, Zugaenge, Ausgangskoerbe) leer", not any(rows.values()), rows)
        ok("Sitzungen beendet (logout_at aller Konten jetzt)", q(url, "SELECT min(logout_at) FROM users")[0][0] > time.time() - 600)
        ok("Konten, Hook, Raumdisplays (Tokens ungueltig, eindeutig), Partner bleiben",
           q(url, "SELECT count(*) FROM users")[0][0] == 2 and q(url, "SELECT count(*) FROM webhook WHERE secret_enc=''")[0][0] == 1
           and q(url, "SELECT count(*) FROM raum_device WHERE token_hash LIKE 'entschaerft-%%'")[0][0] == 2
           and q(url, "SELECT count(*) FROM fed_peer")[0][0] == 1)
        st = json.loads(q(url, "SELECT v FROM setting WHERE k='oidc'")[0][0])
        ok("Einstellungen: Geheimfeld leer, uebrige Felder bleiben", st.get("client_secret") == "" and st.get("normal_feld") == norm, st)
        r = run_py(child_env(True, DATABASE_URL=url, STATE_DIR=state), ("sandbox", "entschaerfen", "--ja", name))
        ok("entschaerfen zum zweiten Mal: laeuft, nichts mehr zu tun", r.returncode == 0 and "Produktiv-Marke entfernt" not in r.stdout,
           r.stdout[-300:] + r.stderr[-300:])
        up, log, p = server(url, state, True, "entschaerft")
        try:
            st, _ = req(PORT, "/healthz") if up else (0, "")
        finally:
            stop(p)
        lg = text(log)
        ok("Entschaerfte Kopie: Sandbox-Server startet (ohne Serverfehler)", up and st == 200 and "Traceback" not in lg, lg[-600:])
    finally:
        dropdb(name)


# =====================================================================================================================
# 4. Waechter
# =====================================================================================================================
WAECHTER = r'''
import glob, json, os, re, sys
import auth, db
from saga import geheimnisse as G
db.init_schema()
with db.connect() as c:
    cols = [f"{t}.{s}" for t, s in c.execute("SELECT table_name, column_name FROM information_schema.columns WHERE "
                                             "table_schema='public' ORDER BY 1, 2").fetchall()]
    tables = {r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall()}
extra = sys.argv[1:]
cols += [x for x in extra if "." in x and not x.startswith("kv:") and not x.startswith("set:")]
probs = []
for col in cols:
    if G.NAME_RX.search(col.split(".", 1)[1]) and col not in G.SPALTEN:
        probs.append(f"Spalte ohne Eintrag: {col}")
for col, art in G.SPALTEN.items():
    if col not in cols:
        probs.append(f"Eintrag ohne Spalte: {col}")
    t = col.split(".")[0]
    if art == G.ZEILE and t not in G.TABELLEN:
        probs.append(f"ZEILE, aber Tabelle nicht in TABELLEN: {col}")
    if art == G.LEEREN and t in G.TABELLEN:
        probs.append(f"LEEREN in einer Tabelle, die ganz geht: {col}")
    if art not in (G.ZEILE, G.LEEREN) and not (isinstance(art, str) and art.startswith("kein Geheimnis: ") and len(art) > 20):
        probs.append(f"Eintrag ohne Begruendung: {col}")
for t in G.TABELLEN:
    if t not in tables:
        probs.append(f"Tabelle fehlt: {t}")
for sec, f in auth.SECRET_FIELDS:
    a = G.EINSTELLUNGEN.get(sec)
    if not (isinstance(a, tuple) and f in a):
        probs.append(f"auth.SECRET_FIELDS nicht im Verzeichnis: {sec}.{f}")
for k, v in auth.DEFAULTS.items():
    if G.NAME_RX.search(k) and k not in G.FELDER_KEIN and k not in G.EINSTELLUNGEN:
        probs.append(f"Einstellung mit Geheimnis-Namen ohne Eintrag: {k}")
    if isinstance(v, dict):
        a = G.EINSTELLUNGEN.get(k)
        for f in v:
            if G.NAME_RX.search(f) and not (isinstance(a, tuple) and f in a) and f"{k}.{f}" not in G.FELDER_KEIN:
                probs.append(f"Feld mit Geheimnis-Namen ohne Eintrag: {k}.{f}")
# Schluessel im Quelltext: setting (ausserhalb auth.DEFAULTS) und user_kv
files = [os.path.join(".", f) for f in ("app.py", "admin.py", "auth.py", "hkcal.py", "run.py")] + sorted(glob.glob("saga/*.py"))
skeys, kkeys = set(), set()
for p in files:
    s = open(p, encoding="utf-8").read()
    for m in re.finditer(r"save_setting\(\s*[\"']([\w.:-]+)[\"']", s):
        skeys.add(m.group(1))
    for m in re.finditer(r"\bsetting\b[^\n]{0,80}?\bk\s*=\s*'([\w.:-]+)'", s):
        skeys.add(m.group(1))
    for m in re.finditer(r"INTO setting \(k, v\) VALUES \('([\w.:-]+)'", s):
        skeys.add(m.group(1))
    if re.search(r"setting WHERE k=\?|INTO setting \(k, v\) VALUES \(\?", s):     # Schluessel als Konstante
        for m in re.finditer(r"^\s*([A-Z_]*(?:_K|_KEY|KEY_K|STATE_K))\s*(?:,\s*\w+\s*)?=\s*[\"']([\w.:-]+)[\"'](?:\s*,\s*[\"']([\w.:-]+)[\"'])?", s, re.M):
            skeys.update(x for x in m.groups()[1:] if x)
    for m in re.finditer(r"user_kv[^\n]*?\bk\s*=\s*'([\w.:%-]+)'", s):
        kkeys.add(m.group(1).rstrip("%"))
    for m in re.finditer(r"user_kv \(uid, k, v\) VALUES \(\?,\s*'([\w.:-]+)'", s):
        kkeys.add(m.group(1))
    if "user_kv" in s:
        for m in re.finditer(r"^\s*((?:_?KV\w*|\w+_KV|KEY|IDT_PREFIX|[A-Z_]+_K)(?:\s*,\s*\w+)*)\s*=\s*((?:[\"'][^\"']+[\"']\s*,?\s*)+)(?:#.*)?$", s, re.M):
            for v in re.findall(r"[\"']([^\"']+)[\"']", m.group(2)):
                kkeys.add(v + ("*" if v.endswith((".", ":")) else ""))
        for m in re.finditer(r"return f[\"']([\w.:]+)\{", s):     # Schluessel mit Kennung: raum.ablage:<id> (nur mit Punkt)
            if "." in m.group(1):
                kkeys.add(m.group(1) + "*")
        for m in re.finditer(r"^\s*KV_KEYS\s*=\s*\(([^)]*)\)", s, re.M):            # Liste (saga/userbackup.py)
            kkeys.update(re.findall(r"[\"']([^\"']+)[\"']", m.group(1)))
skeys |= {x[4:] for x in extra if x.startswith("set:")}
kkeys |= {x[3:] for x in extra if x.startswith("kv:")}
def kv_known(k):
    return k in G.KONTO_KV or any(p.endswith("*") and k.startswith(p[:-1]) for p in G.KONTO_KV) or k.endswith("*") and k in G.KONTO_KV
for k in sorted(skeys):
    if k not in auth.DEFAULTS and k not in G.EINSTELLUNGEN:
        probs.append(f"setting-Schluessel ohne Eintrag: {k}")
for k in sorted(kkeys):
    if not kv_known(k):
        probs.append(f"user_kv-Schluessel ohne Eintrag: {k}")
print(json.dumps({"probs": probs, "n_cols": len(cols), "n_hits": sum(1 for x in cols if G.NAME_RX.search(x.split('.', 1)[1])),
                  "skeys": len(skeys), "kkeys": sorted(kkeys)}))
'''


def waechter():
    name, url = newdb("w")
    try:
        env = child_env(False, DATABASE_URL=url)
        r = py(WAECHTER, env, timeout=120)
        d = last_json(r.stdout) or {}
        ok(f"Waechter: echtes Schema ({d.get('n_cols')} Spalten, {d.get('n_hits')} mit Geheimnis-Namen), auth.SECRET_FIELDS, "
           f"auth.DEFAULTS, {d.get('skeys')} setting- und {len(d.get('kkeys') or [])} user_kv-Schluessel: alle im Verzeichnis",
           r.returncode == 0 and d.get("probs") == [] and (d.get("n_hits") or 0) > 60, (d.get("probs"), r.stderr[-600:]))
        r = py(WAECHTER, env, ("foo.api_secret", "foo.private_key", "set:neu_dienst", "kv:konto.token"), timeout=120)
        d = last_json(r.stdout) or {}
        ok("Waechter Gegenprobe: unbekannte Spalten/Schluessel mit Geheimnis-Namen lassen ihn fehlschlagen",
           sorted(d.get("probs") or []) == sorted(["Spalte ohne Eintrag: foo.api_secret", "Spalte ohne Eintrag: foo.private_key",
                                                   "setting-Schluessel ohne Eintrag: neu_dienst",
                                                   "user_kv-Schluessel ohne Eintrag: konto.token"]), d.get("probs"))
    finally:
        dropdb(name)


try:
    erlaubnisliste()
    waechter()
    marke()
    entschaerfen()
finally:
    pass
print(f"\nSANDBOX-DB {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
sys.exit(0 if res and all(res) else 1)
