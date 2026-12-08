"""Sandbox-Modus (Bugs-DB 2915): SAGA_SANDBOX=1 sperrt jeden ausgehenden Verkehr des Saga-Prozesses technisch.

Anlass: Ein Klon mit einer Kopie der Produktivdaten hatte sofort eine Foederationsnachricht an den echten Partner
eingereiht. Die Sperre greift zentral auf Socket-Ebene, sobald dieses Modul importiert ist (run.py, app.py, db.py und
saga/netguard.py importieren es als Erstes) - fuer alle Bibliotheken, die Pythons socket-Modul nutzen (httpx/httpcore,
urllib, ldap3, smtplib, asyncio, websockets ...), auch in Hintergrund-Threads und auf der Kommandozeile.

- Erlaubt: Loopback (127.0.0.0/8, ::1, 0.0.0.0/::), Unix-Sockets und alle anderen Familien ausser IPv4/IPv6, dazu die
  Liste SAGA_SANDBOX_ALLOW=host:port,... (host = Name oder IP, IPv6 in [], port = Zahl oder *).
- Namensaufloesung: getaddrinfo/gethostbyname nur fuer erlaubte Namen, Namen aus /etc/hosts, localhost und IP-Literale -
  sonst gar keine DNS-Anfrage (sie ginge an den Resolver und verriete den Namen), sondern socket.gaierror.
- Gesperrt: connect/connect_ex/sendto/sendmsg an andere Ziele (ConnectionRefusedError bzw. ECONNREFUSED) - mit einer
  gedrosselten Log-Zeile: Art, Ziel host:port, Modul/Funktion des Aufrufers. Nie Inhalte, Pfade oder Zugangsdaten.
- Nicht erfasst (bewusst, docs/ANLEITUNG.md "Sandbox-Modus"): die Datenbank (libpq in C, pg_dump/psql) - sie ist immer
  erreichbar; Kindprozesse (age, tar, Bildverarbeitung: ohne Netz); saga-media/gjallarhorn (Go, lesen SAGA_SANDBOX
  selbst: kein eingebauter Knoten ohne SAGA_SANDBOX_HORN=1, Foederations-Downloads nur an erlaubte Ziele).
- Fachlich (saga/federation.py, saga/webhooks.py, saga/push.py): Ausgangskoerbe stellen an gesperrte Ziele nicht zu,
  sondern halten zurueck (HELD) - auch nach einem spaeteren Start ohne Sandbox geht davon nichts von selbst hinaus;
  freigeben bzw. verwerfen mit python run.py sandbox freigeben|verwerfen.

SAGA_SANDBOX: leer oder 0 = aus (Standard), 1 = an, alles andere bricht den Start ab. Keine Abhaengigkeit von anderen
Saga-Modulen beim Import (nur in den Funktionen fuer Datenbank und Startbericht).
"""
import errno
import ipaddress
import os
import socket
import sys
import threading
import time
from urllib.parse import urlsplit

HELD = "sandbox"                 # Marke zurueckgehaltener Zeilen (fed_outbox.last_error, webhook_delivery.status)
HOLD_UNTIL = 4102444800.0        # fed_outbox.next_try zurueckgehaltener Zeilen (2100-01-01): der Arbeiter waehlt sie nie
LOG_EVERY = 60.0                 # dieselbe Sperre (Art, Aufrufer, Ziel) hoechstens so oft ins Log
LOG_PER_MIN = 30                 # hoechstens so viele Sperr-Zeilen je Minute insgesamt (Rest nur gezaehlt)


def _flag(name):
    raw = os.environ.get(name)
    v = (raw or "").strip()
    if v in ("", "0"):
        return False
    if v == "1":
        return True
    raise SystemExit(f"Saga: {name}={raw!r} ist ungueltig - erlaubt sind 1 (an) oder 0/leer (aus). Saga startet nicht.")


def _parse_allow(raw):
    """'host:port, [::1]:*' -> [(host, port|None)]. Fehler -> SystemExit (Startabbruch)."""
    out = []
    for part in (raw or "").split(","):
        e = part.strip()
        if not e:
            continue
        if e.startswith("["):
            host, sep, rest = e[1:].partition("]")
            ok = bool(sep) and rest.startswith(":")
            port = rest[1:] if ok else ""
        else:
            host, sep, port = e.rpartition(":")
            ok = bool(sep) and ":" not in host
        host = host.strip().lower().rstrip(".")
        if ok and host and port == "*":
            p = None
        elif ok and host and port.isdigit() and 0 < int(port) < 65536:
            p = int(port)
        else:
            raise SystemExit(f"Saga: SAGA_SANDBOX_ALLOW: Eintrag {e[:80]!r} ungueltig - erwartet host:port oder [ipv6]:port "
                             "(port = Zahl oder *), getrennt durch Kommas. Saga startet nicht.")
        if _ip(host) is None and not all(ch.isalnum() or ch in "-._" for ch in host):
            raise SystemExit(f"Saga: SAGA_SANDBOX_ALLOW: Name {host[:80]!r} ungueltig. Saga startet nicht.")
        out.append((host, p))
    return out


def _ip(host):
    """IP-Literal -> ipaddress-Objekt (IPv4-gemappt als IPv4, ohne %zone) oder None."""
    try:
        a = ipaddress.ip_address(str(host).strip("[]").split("%")[0])
    except ValueError:
        return None
    return a.ipv4_mapped if getattr(a, "ipv4_mapped", None) else a


ON = _flag("SAGA_SANDBOX")
HORN = _flag("SAGA_SANDBOX_HORN")        # eingebauten Knoten trotz Sandbox starten (nur isolierte Netze, saga-media)
ALLOW = _parse_allow(os.environ.get("SAGA_SANDBOX_ALLOW", ""))
_ALLOW_IP = {}                           # ipaddress -> {port|None}
_ALLOW_NAME = {}                         # name -> {port|None}
for _h, _p in ALLOW:
    _a = _ip(_h)
    (_ALLOW_IP.setdefault(_a, set()) if _a is not None else _ALLOW_NAME.setdefault(_h, set())).add(_p)


def _db_names():
    """Namen der Datenbank-Hosts (DATABASE_URL bzw. POSTGRES_HOST/PORT wie db.py) -> [(name, port)]. psycopg loest sie
    selbst mit socket.getaddrinfo auf (z. B. 'db' in Docker Compose ueber den Docker-DNS) - ohne Freigabe faende Saga im
    Sandbox-Modus die Datenbank nicht. IP-Literale und Unix-Sockets brauchen keine Freigabe (libpq verbindet in C)."""
    url = os.environ.get("DATABASE_URL")
    try:
        if url:
            from psycopg.conninfo import conninfo_to_dict
            d = conninfo_to_dict(url)
            hosts = str(d.get("host") or os.environ.get("PGHOST") or "")
            ports = str(d.get("port") or os.environ.get("PGPORT") or "")
        else:
            hosts, ports = os.environ.get("POSTGRES_HOST", "db"), os.environ.get("POSTGRES_PORT", "5432")
    except Exception:  # noqa: BLE001 - unlesbare Adresse: db.py meldet den Fehler selbst
        return []
    pl = [p.strip() for p in ports.split(",")] if ports else []
    out = []
    for i, h in enumerate(x.strip() for x in hosts.split(",")):
        n = h.lower().rstrip(".")
        if not n or n.startswith("/") or n.startswith("@") or n[1:2] == ":" or _ip(n) is not None:
            continue
        p = pl[i] if i < len(pl) else (pl[0] if len(pl) == 1 else "")
        out.append((n, int(p) if p.isdigit() else 5432))
    return out


if ON:                                   # 2915 Pruefung: Datenbank per Name (Docker Compose: POSTGRES_HOST=db) erreichbar
    for _h, _p in _db_names():
        _ALLOW_NAME.setdefault(_h, set()).add(_p)
_RESOLVED = {}                           # IP eines erlaubten Namens -> {port|None} (aus getaddrinfo)
_lock = threading.Lock()
STATS = {"since": time.time(), "blocked": 0, "kinds": {}, "last": None, "suppressed": 0}


def _ports_ok(ports, port):
    return ports is not None and (None in ports or port in ports or port is None)


def ip_ok(ip, port):
    """Darf an diese Adresse verbunden werden? (Loopback, unspezifiziert, Liste, aufgeloeste erlaubte Namen)"""
    a = ip if isinstance(ip, (ipaddress.IPv4Address, ipaddress.IPv6Address)) else _ip(ip)
    if a is None:
        return False
    if a.is_loopback or a.is_unspecified:
        return True
    return _ports_ok(_ALLOW_IP.get(a), port) or _ports_ok(_RESOLVED.get(a), port)


_hosts_cache = {"mtime": None, "names": {}}


def _hosts():
    """/etc/hosts -> {name: [ip, ...]} (nach Aenderungszeit zwischengespeichert)."""
    path = os.environ.get("SAGA_SANDBOX_HOSTS_FILE", "/etc/hosts")
    try:
        mt = os.stat(path).st_mtime
    except OSError:
        return {}
    if _hosts_cache["mtime"] != mt:
        names = {}
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                for line in f:
                    w = line.split("#", 1)[0].split()
                    if len(w) >= 2 and _ip(w[0]) is not None:
                        for n in w[1:]:
                            names.setdefault(n.lower().rstrip("."), []).append(w[0])
        except OSError:
            names = {}
        _hosts_cache.update(mtime=mt, names=names)
    return _hosts_cache["names"]


def _norm_name(host):
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "replace")
    return str(host or "").strip().lower().rstrip(".")


def _local_name(n):
    return n == "localhost" or n.endswith(".localhost")


def name_ok(host, port=None):
    """Darf dieser Name aufgeloest werden? (ohne DNS: erlaubt, /etc/hosts, localhost, IP-Literal, leer)"""
    n = _norm_name(host)
    if not n or _ip(n) is not None or _local_name(n) or n in _hosts():
        return True
    return n in _ALLOW_NAME and _ports_ok(_ALLOW_NAME[n], port)


def target_ok(host, port):
    """Fachliche Vorab-Pruefung ohne DNS: geht eine Verbindung zu host:port durch die Sperre?"""
    n = _norm_name(host)
    if not n:
        return False
    a = _ip(n)
    if a is not None:
        return ip_ok(a, port)
    if _local_name(n):
        return True
    if n in _ALLOW_NAME:
        return _ports_ok(_ALLOW_NAME[n], port)
    hs = _hosts().get(n)
    return bool(hs) and all(ip_ok(x, port) for x in hs)


_DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443, "ldap": 389, "ldaps": 636, "smtp": 25, "smtps": 465}


def url_ok(url, kind=None):
    """Fachliche Pruefung einer Adresse (Ausgangskoerbe). Gesperrt und kind gesetzt: Log-Zeile wie bei der Socket-Sperre.
    Ausserhalb des Sandbox-Modus immer True."""
    if not ON:
        return True
    try:
        u = urlsplit(str(url or ""))
        host, port = u.hostname or "", u.port or _DEFAULT_PORTS.get((u.scheme or "").lower())
    except ValueError:
        host, port = "", None
    if host and port and target_ok(host, port):
        return True
    if kind:
        note(kind, host or "?", port or 0, _caller(2))
    return False


def precheck_name(host, port=None):
    """Fuer Aufloesungen in einem anderen Thread (saga/netguard.py): im Thread des Aufrufers pruefen, damit das Log den
    richtigen Aufrufer nennt. Gesperrt -> BlockedName (socket.gaierror)."""
    if ON and not name_ok(host, port):
        note("dns", _norm_name(host), port or 0, _caller(2))
        raise BlockedName(socket.EAI_NONAME, "SAGA_SANDBOX: Name nicht freigegeben")


class Blocked(ConnectionRefusedError):
    """Verbindung durch den Sandbox-Modus gesperrt."""


class BlockedName(socket.gaierror):
    """Namensaufloesung durch den Sandbox-Modus gesperrt."""


def caused(ex):
    """Steckt eine Sandbox-Sperre in der Ausnahme (auch verpackt von httpx/httpcore)?"""
    seen = 0
    while ex is not None and seen < 8:
        if isinstance(ex, (Blocked, BlockedName)) or "SAGA_SANDBOX" in str(ex):
            return True
        ex = ex.__cause__ or ex.__context__
        seen += 1
    return False


# --- Log (gedrosselt, ohne Inhalte) ----------------------------------------------------------------------------------
_SKIP = ("socket", "ssl", "selectors", "asyncio", "http.client", "httpx", "httpcore", "anyio", "urllib", "urllib3", "h11",
         "h2", "ldap3", "smtplib", "concurrent", "threading", "contextlib", "uvloop", "websockets", "saga.sandbox",
         "saga.netguard", "authlib", "requests")
_SAGA_TOP = ("app", "admin", "auth", "db", "hkcal", "run", "__main__")
_log = {"seen": {}, "minute": 0.0, "lines": 0}


def _caller(depth=1):
    """Erster Saga-Rahmen ausserhalb von Bibliotheken -> 'modul:funktion' (sonst erster fremder bzw. Thread-Name)."""
    try:
        f = sys._getframe(depth + 1)
    except ValueError:
        f = None
    other = None
    while f is not None:
        mod = str(f.f_globals.get("__name__") or "?")
        if not any(mod == s or mod.startswith(s + ".") for s in _SKIP):
            if mod.startswith("saga.") or mod in _SAGA_TOP or mod.startswith("tools") or mod.startswith("tests"):
                return f"{mod}:{f.f_code.co_name}"
            other = other or f"{mod}:{f.f_code.co_name}"
        f = f.f_back
    return other or f"thread:{threading.current_thread().name}"


def _clean(s, n=120):
    return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in str(s))[:n]


def note(kind, host, port, who=None):
    """Sperre zaehlen und gedrosselt ins Log schreiben (eine Zeile je Art/Aufrufer/Ziel und LOG_EVERY)."""
    who = who or _caller(1)
    host, kind = _clean(host), _clean(kind, 24)
    now = time.monotonic()
    with _lock:
        STATS["blocked"] += 1
        STATS["kinds"][kind] = STATS["kinds"].get(kind, 0) + 1
        STATS["last"] = {"at": time.time(), "kind": kind, "target": f"{host}:{port}", "who": who}
        key = (kind, who, host, port)
        e = _log["seen"].get(key)
        if e and now - e[0] < LOG_EVERY:
            e[1] += 1
            return
        if now - _log["minute"] >= 60:
            _log["minute"], _log["lines"] = now, 0
        if _log["lines"] >= LOG_PER_MIN:
            STATS["suppressed"] += 1
            if e:
                e[1] += 1
            else:
                _log["seen"][key] = [now - LOG_EVERY, 1]
            return
        _log["lines"] += 1
        more = e[1] if e else 0
        if len(_log["seen"]) > 4000:
            _log["seen"].clear()
        _log["seen"][key] = [now, 0]
    print(f"sandbox: gesperrt {kind} {host}:{port} ({_clean(who, 80)})" + (f" - dazu {more}x seit der letzten Meldung" if more else ""),
          file=sys.stderr, flush=True)


# --- Sperre auf Socket-Ebene -----------------------------------------------------------------------------------------
_REAL = {}
_INET = (socket.AF_INET, socket.AF_INET6)


def _addr_ok(sock, address, kind):
    """-> None (erlaubt) oder (host, port) (gesperrt; schon gezaehlt und ins Log)."""
    try:
        fam = sock.family
    except (OSError, AttributeError):
        return None
    if fam not in _INET or not isinstance(address, tuple) or len(address) < 2:
        return None
    host, port = address[0], address[1]
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = 0
    a = _ip(_norm_name(host))
    if (ip_ok(a, port) if a is not None else target_ok(host, port)):
        return None
    note(kind, _norm_name(host), port, _caller(2))
    return host, port


def _connect(self, address):
    if _addr_ok(self, address, "connect"):
        raise Blocked(errno.ECONNREFUSED, "SAGA_SANDBOX: Ziel nicht freigegeben")
    return _REAL["connect"](self, address)


def _connect_ex(self, address):
    if _addr_ok(self, address, "connect"):
        return errno.ECONNREFUSED
    return _REAL["connect_ex"](self, address)


def _sendto(self, data, *args):
    if args and _addr_ok(self, args[-1], "udp"):
        raise Blocked(errno.ECONNREFUSED, "SAGA_SANDBOX: Ziel nicht freigegeben")
    return _REAL["sendto"](self, data, *args)


def _sendmsg(self, buffers, *args, **kw):
    addr = kw.get("address", args[2] if len(args) >= 3 else None)
    if addr is not None and _addr_ok(self, addr, "udp"):
        raise Blocked(errno.ECONNREFUSED, "SAGA_SANDBOX: Ziel nicht freigegeben")
    return _REAL["sendmsg"](self, buffers, *args, **kw)


def _remember(host, res):
    n = _norm_name(host)
    ports = _ALLOW_NAME.get(n)
    if not ports:
        return
    with _lock:
        for r in res or ():
            try:
                a = _ip(r[4][0])
            except (IndexError, TypeError):
                continue
            if a is not None and len(_RESOLVED) < 4096:
                _RESOLVED.setdefault(a, set()).update(ports)


def _getaddrinfo(host, port, *args, **kw):
    if not name_ok(host, port if isinstance(port, int) else None):
        note("dns", _norm_name(host), port or 0, _caller(1))
        raise BlockedName(socket.EAI_NONAME, "SAGA_SANDBOX: Name nicht freigegeben")
    res = _REAL["getaddrinfo"](host, port, *args, **kw)
    _remember(host, res)
    return res


def _gethostbyname(host):
    if not name_ok(host):
        note("dns", _norm_name(host), 0, _caller(1))
        raise BlockedName(socket.EAI_NONAME, "SAGA_SANDBOX: Name nicht freigegeben")
    ip = _REAL["gethostbyname"](host)
    _remember(host, [(0, 0, 0, "", (ip, 0))])
    return ip


def _gethostbyname_ex(host):
    if not name_ok(host):
        note("dns", _norm_name(host), 0, _caller(1))
        raise BlockedName(socket.EAI_NONAME, "SAGA_SANDBOX: Name nicht freigegeben")
    r = _REAL["gethostbyname_ex"](host)
    _remember(host, [(0, 0, 0, "", (ip, 0)) for ip in r[2]])
    return r


def _patch_asyncio():
    """asyncio loest im Threadpool auf (socket.getaddrinfo ist schon gesperrt) - hier zusaetzlich vorab im Thread der
    Schleife pruefen, damit das Log den Aufrufer (Koroutine) nennt statt des Pool-Threads."""
    import asyncio.base_events as abe
    B = abe.BaseEventLoop
    if getattr(B, "_saga_sandbox", False):
        return
    og = B.getaddrinfo

    async def getaddrinfo(self, host, port, *a, **kw):
        precheck_name(host, port if isinstance(port, int) else None)
        return await og(self, host, port, *a, **kw)
    B.getaddrinfo = getaddrinfo
    B._saga_sandbox = True


def _patch_uvloop():
    """uvloop (uvicorn[standard]) verbindet ueber libuv, nicht ueber socket.connect: dort dieselbe Pruefung vor dem
    Aufbau. run.py nutzt die normale asyncio-Schleife; das hier gilt fuer andere Einstiege (uvicorn direkt)."""
    try:
        import uvloop
    except ImportError:
        return "nicht installiert"
    L = getattr(uvloop, "Loop", None)
    if L is None or getattr(L, "_saga_sandbox", False):
        return "ok"
    oc, od, osc, ogai = L.create_connection, L.create_datagram_endpoint, L.sock_connect, L.getaddrinfo

    async def create_connection(self, protocol_factory, host=None, port=None, *a, **kw):
        if host is not None and kw.get("sock") is None and not target_ok(host, port):
            note("connect", _norm_name(host), port or 0, _caller(1))
            raise Blocked(errno.ECONNREFUSED, "SAGA_SANDBOX: Ziel nicht freigegeben")
        return await oc(self, protocol_factory, host, port, *a, **kw)

    async def create_datagram_endpoint(self, protocol_factory, local_addr=None, remote_addr=None, **kw):
        if remote_addr and not target_ok(remote_addr[0], remote_addr[1]):
            note("udp", _norm_name(remote_addr[0]), remote_addr[1], _caller(1))
            raise Blocked(errno.ECONNREFUSED, "SAGA_SANDBOX: Ziel nicht freigegeben")
        return await od(self, protocol_factory, local_addr=local_addr, remote_addr=remote_addr, **kw)

    async def sock_connect(self, sock, address):
        if _addr_ok(sock, address, "connect"):
            raise Blocked(errno.ECONNREFUSED, "SAGA_SANDBOX: Ziel nicht freigegeben")
        return await osc(self, sock, address)

    async def getaddrinfo(self, host, port, *a, **kw):
        if not name_ok(host, port if isinstance(port, int) else None):
            note("dns", _norm_name(host), port or 0, _caller(1))
            raise BlockedName(socket.EAI_NONAME, "SAGA_SANDBOX: Name nicht freigegeben")
        res = await ogai(self, host, port, *a, **kw)
        _remember(host, res)
        return res
    L.create_connection, L.create_datagram_endpoint, L.sock_connect, L.getaddrinfo = (
        create_connection, create_datagram_endpoint, sock_connect, getaddrinfo)
    L._saga_sandbox = True
    return "ok"


def allow_list():
    """Erlaubnisliste zur Anzeige (host:port, IPv6 in [])."""
    return [(f"[{h}]" if ":" in h else h) + f":{p or '*'}" for h, p in ALLOW]


INSTALLED = {"socket": False, "uvloop": None}


def install():
    """Sperre setzen (idempotent). Nur mit SAGA_SANDBOX=1."""
    if not ON or INSTALLED["socket"]:
        return
    S = socket.socket
    _REAL.update(connect=S.connect, connect_ex=S.connect_ex, sendto=S.sendto, sendmsg=S.sendmsg,
                 getaddrinfo=socket.getaddrinfo, gethostbyname=socket.gethostbyname, gethostbyname_ex=socket.gethostbyname_ex)
    S.connect, S.connect_ex, S.sendto, S.sendmsg = _connect, _connect_ex, _sendto, _sendmsg
    socket.getaddrinfo, socket.gethostbyname, socket.gethostbyname_ex = _getaddrinfo, _gethostbyname, _gethostbyname_ex
    INSTALLED["socket"] = True
    _patch_asyncio()
    INSTALLED["uvloop"] = _patch_uvloop()
    allow = ", ".join(allow_list()) or "-"
    print("sandbox: SAGA_SANDBOX=1 - Sandbox-Modus AN: kein Verkehr nach aussen. Erlaubt: Loopback, Unix-Sockets, "
          f"Datenbank (libpq), SAGA_SANDBOX_ALLOW: {allow}", file=sys.stderr, flush=True)
    if HORN:
        print("sandbox: ACHTUNG SAGA_SANDBOX_HORN=1 - der eingebaute Gjallarhorn-Knoten (Go) startet trotz Sandbox und baut "
              "eigene Verbindungen auf (ACME, Kaskade, TURN, Update), die diese Sperre NICHT erfasst - nur in isolierten Netzen",
              file=sys.stderr, flush=True)


if not ON and (os.environ.get("SAGA_SANDBOX_ALLOW") or HORN):
    print("sandbox: SAGA_SANDBOX_ALLOW/SAGA_SANDBOX_HORN gesetzt, aber SAGA_SANDBOX ist aus - wirkungslos", file=sys.stderr, flush=True)
install()


# --- Datenbank: zurueckgehaltene Zeilen (Ausgangskoerbe) ---------------------------------------------------------------
def held_counts(c):
    """-> {"fed": n, "webhook": n} zurueckgehaltener Zeilen."""
    f = c.execute("SELECT COUNT(*) FROM fed_outbox WHERE last_error=?", (HELD,)).fetchone()[0]
    w = c.execute("SELECT COUNT(*) FROM webhook_delivery WHERE status=?", (HELD,)).fetchone()[0]
    return {"fed": int(f or 0), "webhook": int(w or 0)}


def release(c):
    """Zurueckgehaltenes wieder zustellen lassen (nur ohne Sandbox sinnvoll). -> Zahlen wie held_counts."""
    now = time.time()
    f = c.execute("UPDATE fed_outbox SET next_try=?, locked_until=0, last_error=NULL WHERE last_error=?", (now, HELD)).rowcount
    w = c.execute("UPDATE webhook_delivery SET status='pending', next_try=?, locked_until=NULL, last_error='' WHERE status=?",
                  (now, HELD)).rowcount
    return {"fed": f, "webhook": w}


def discard(c):
    """Zurueckgehaltenes verwerfen: Foederation geloescht (wie nach OUTBOX_KEEP), Webhooks als dropped im Protokoll."""
    now = time.time()
    f = c.execute("DELETE FROM fed_outbox WHERE last_error=?", (HELD,)).rowcount
    w = c.execute("UPDATE webhook_delivery SET status='dropped', last_error=?, done=?, locked_until=NULL WHERE status=?",
                  (HELD, now, HELD)).rowcount
    return {"fed": f, "webhook": w}


def info(c=None):
    """Fuer Admin-Banner und Kommandozeile: Zustand, Erlaubnisliste, Zaehler, zurueckgehaltene Zeilen (mit Cursor)."""
    d = {"on": ON, "horn": HORN, "allow": allow_list(), "blocked": STATS["blocked"],
         "last": STATS["last"], "held": None, "embed_blocked": False}
    if c is not None:
        try:
            d["held"] = held_counts(c)
        except Exception:  # noqa: BLE001 - Tabelle fehlt (frische DB) o. ae.: nur keine Zahl
            d["held"] = None
    if ON:
        d["embed_blocked"] = embed_blocked()
    return d


def embed_blocked():
    """Gedaechtnis: ist ein Embedding-Dienst eingerichtet, aber nicht freigegeben? (recall faellt dann auf Trigramme zurueck)"""
    if not ON:
        return False
    try:
        from saga import memory
        cfg = memory.ecfg()
        return bool(memory.configured(cfg)) and not url_ok(cfg.get("url"))
    except Exception:  # noqa: BLE001 - Einstellungen nicht lesbar: kein Hinweis
        return False


def start_report():
    """Beim Start (app.py lifespan): laut melden, was zurueckgehalten wird und was ohne Freigabe nicht geht. Ohne Sandbox
    nur, wenn noch Zeilen aus einem Sandbox-Lauf warten."""
    import db
    try:
        with db.connect() as c:
            held = held_counts(c)
            if ON:
                n_peer = c.execute("SELECT COUNT(*) FROM fed_peer WHERE status='active'").fetchone()[0]
                n_push = c.execute("SELECT COUNT(*) FROM push_sub WHERE kind<>'stream'").fetchone()[0]
                n_hook = c.execute("SELECT COUNT(*) FROM webhook WHERE active=1").fetchone()[0]
                n_cal = c.execute("SELECT COUNT(*) FROM cal_account").fetchone()[0]
    except Exception as ex:  # noqa: BLE001 - Startbericht darf den Start nie aufhalten
        print(f"sandbox: Startbericht nicht moeglich ({type(ex).__name__})", file=sys.stderr, flush=True)
        return
    n_held = held["fed"] + held["webhook"]
    if not ON:
        if n_held:
            print(f"sandbox: {held['fed']} Foederations- und {held['webhook']} Webhook-Zustellung(en) aus einem Sandbox-Lauf werden "
                  "zurueckgehalten und NICHT gesendet. Freigeben: python run.py sandbox freigeben - verwerfen: "
                  "python run.py sandbox verwerfen", file=sys.stderr, flush=True)
        return
    print(f"sandbox: Ausgangskoerbe halten zurueck statt zu senden: Foederation ({n_peer} Instanz(en)), Webhooks ({n_hook}); "
          f"Push verworfen ({n_push} Abo(s)); ohne Freigabe gesperrt: Kalender-Abgleich ({n_cal} Konto/Konten), KI, Backup-Ziele, Avatare, "
          f"Websuche ... - schon zurueckgehalten: {held['fed']} Foederation, {held['webhook']} Webhook", file=sys.stderr, flush=True)
    if embed_blocked():
        print("sandbox: ACHTUNG Gedaechtnis: der Embedding-Dienst (z. B. bge-m3/Ollama) steht nicht in SAGA_SANDBOX_ALLOW - "
              "recall faellt auf Trigramme zurueck, Messungen (recall_eval) sind damit nicht vergleichbar", file=sys.stderr, flush=True)
