"""Raumdisplay (Bugs-DB 2956): Geraetetyp mit sgr_-Token und zentraler 403-Sperre (saga/raum.py).

- Routen-Durchlauf wie tests/zweifaktor_sperre.py: JEDE registrierte Route (FastAPI app.routes, eingebundene Router
  aufgeloest) mit einem gueltigen sgr_-Token - als Bearer, X-API-Key, X-Saga-Token, ?access_token=, Sitzung + Bearer,
  Authorization ohne Schema - antwortet 403 raum_scope, ausser den Raum-Routen unter /api/raum/v1/. Ausdruecklich benannt:
  Gedaechtnis (REST /api/v1/memory/* und MCP tools/call recall/remember), /mcp, Seiten lesen, Chats, /api/ai/ask,
  /api/ai/transcribe, /api/settings/*, /api/v1/*, /app/resume; Routen, die sonst Bearer-Tokens annehmen (Live-Kanal,
  /api/push/stream, /api/collab, Profilbilder, Auftraege der Kollegin); WebSockets, /static, unbekannte Pfade,
  Adress-Tricks, Admin-Bereich.
- Zweite Linie (im Prozess): jede Route traegt raum.gate; die Abhaengigkeit sperrt sgr_ an jeder Nicht-Raum-Route.
- Positivfall POST /api/raum/v1/hallo, gesperrt -> 403 raum_gesperrt, entkoppelt -> 401 raum_entkoppelt, ohne sgr_ -> 401
  raum_anmeldung_fehlt, Besitzerkonto gesperrt -> 403 raum_konto_gesperrt (entsperrt wieder 200 mit demselben Token),
  geloescht bzw. nie da -> 401 raum_entkoppelt (Fehlercodes Bugs-DB 2957), strenge 2FA-Sperre -> 403 mfa_setup_required, Einstellungen des Besitzers (fremdes Display 404),
  Hooks (on_forget), darf_koppeln, Admin-Einstellung "raum" (Schluessel verschluesselt, nie in der Seite).
- Sperren statt loeschen (Bugs-DB 2975): eigener Passwortwechsel, Admin "ueberall abmelden", Admin setzt Passwort mit
  Abmelden -> 403 raum_gesperrt (Grund "abgemeldet", Display bleibt gekoppelt); Admin sperrt das Konto -> 403
  raum_konto_gesperrt, danach raum_gesperrt (abgemeldet); Entsperren in den
  Einstellungen -> 200 mit demselben Token; schon selbst gesperrte behalten ihren Grund; andere Konten unberuehrt.
  Admin-Schalter aus bzw. Gruppe entzogen -> 403 raum_nicht_erlaubt, wieder erlaubt -> 200 ohne neue Einrichtung, eine
  eigene Sperre bleibt dabei bestehen. Meldungen und Endpunkt in der Sprache des Besitzerkontos (async Abhaengigkeit);
  hallo schreibt last_seen genau einmal.
- Migrationen 48/49 (Bugs-DB 2976/2975, Wegwerf-Datenbanken, nur init_schema in eigenem Prozess, Sandbox an): frische
  Datenbank, Stand 47 ohne Tabelle (87fc576a), Stand 47 mit Tabelle (89af3d04, Zeilen bleiben, gesperrte bekommen den
  Grund "besitzer"), Stand 48 ohne sperrgrund -> aktueller Stand mit Tabelle und Index; Migrationen beliebig oft
  ausfuehrbar; eine Version mit Stand 47 startet auf der neuen Datenbank nicht (SchemaTooNew); raum_device steht in der
  Liste fuer das Zurueckspielen.
- 3077: alter Standardname "Raumdisplay" mit Raum -> nur der Raum (genau dieser Wert); Wettlauf zweier PATCHes (Raum-PATCH
  wartet auf die offene Transaktion eines Namens-PATCH und behaelt dessen Namen; FOR UPDATE in umbenennen).
Wegwerf-Konten rd-*, raeumt auf. Umgebung: HK_TEST_BASE, HK_TEST_ADMIN, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import asyncio, base64, hashlib, http.client, json, os, re, secrets, socket, struct, subprocess, sys, threading, time, urllib.parse
from itsdangerous import TimestampSigner
import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
import auth
import db
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
AD = urllib.parse.urlparse(os.environ.get("HK_TEST_ADMIN", "http://127.0.0.1:8098"))
BASE = os.environ["BASE_URL"].rstrip("/")
SECRET = os.environ["SESSION_SECRET"]
S = TimestampSigner(SECRET)
SA = TimestampSigner(hashlib.sha256(("hk-admin|" + SECRET).encode()).hexdigest())
PW = "Raum-Pass-123"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCOPE = "raum_scope"
res = []


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:300]}"))


def ck(u, **extra):
    d = dict({"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}, **extra)
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def req(m, p, headers=None, body=None, base=B, timeout=30):
    """Rohe Anfrage (Pfad unveraendert) -> (status, kopfzeilen, text)."""
    c = http.client.HTTPConnection(base.hostname, base.port, timeout=timeout)
    h = {"Host": base.netloc, "Accept-Language": "de"}
    h.update(headers or {})
    c.request(m, p, body=body, headers=h)
    r = c.getresponse()
    raw = r.read().decode("utf-8", "replace")
    hd = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, hd, raw


def jget(raw):
    try:
        return json.loads(raw)
    except ValueError:
        return {}


def api(m, p, who, body=None, base=B):
    h = {"X-Saga": "1"}
    h.update(who)
    if body is not None or m in ("POST", "PUT", "PATCH", "DELETE"):
        h["Content-Type"] = "application/json"
        body = json.dumps({} if body is None else body)
    s, hd, raw = req(m, p, h, body, base=base)
    return s, jget(raw), raw


def scoped(s, d):
    return s == 403 and isinstance(d, dict) and d.get("code") == SCOPE


def bearer(tok):
    return {"Authorization": "Bearer " + tok}


def settings_wait():
    time.sleep(5.5)          # Einstellungen werden im Server 5 s zwischengespeichert


def admin_cookie():
    csrf = secrets.token_hex(8)
    return "hk_admin=" + SA.sign(base64.b64encode(json.dumps({"aid": "rd-adm", "ep": time.time() + 5, "csrf": csrf}).encode())).decode(), csrf


def admin_form(path, fields):
    """Formular im Admin-Bereich (CSRF wie im Browser) -> Status (303 = gespeichert/weitergeleitet)."""
    acook, csrf = admin_cookie()
    body = urllib.parse.urlencode(dict(fields, csrf=csrf), doseq=True)
    s, _, _ = req("POST", path, {"Cookie": acook, "Content-Type": "application/x-www-form-urlencoded"}, body, base=AD)
    return s


def raum_cfg(**kw):
    """Admin-Einstellung "raum" setzen (Schluessel unberuehrt) und warten, bis der Server sie sieht."""
    cur = dict(auth.settings(fresh=True).get("raum") or auth.DEFAULTS["raum"])
    cur["api_key"] = ""                        # leer = gespeicherten Schluessel behalten
    auth.save_setting("raum", dict(cur, **kw))
    auth.settings(fresh=True)
    settings_wait()


def cleanup():
    with connect() as c, c:
        for t in ("raum_device", "device_login", "app_token", "api_token", "user_kv", "mfa_totp", "note", "notification"):
            try:
                c.execute(f"DELETE FROM {t} WHERE uid LIKE 'rd-%'")
            except Exception as ex:  # noqa: BLE001 - Tabelle fehlt (aeltere DB)
                print("cleanup", t, type(ex).__name__)
        c.execute("DELETE FROM users WHERE username LIKE 'rd-%'")
        c.execute("DELETE FROM groups WHERE name LIKE 'rd-%'")


# --- Routen der App (wie tests/zweifaktor_sperre.py) ---------------------------------------------------------------
def all_routes():
    import app
    from fastapi.routing import _IncludedRouter
    out = []
    for r in app.app.router.routes:
        if isinstance(r, _IncludedRouter):
            for cx in r.effective_route_contexts():
                deps = list(getattr(cx, "dependencies", []) or []) + list(getattr(getattr(cx, "starlette_route", None), "dependencies", []) or [])
                out.append((cx.original_route, deps))
        else:
            out.append((r, list(getattr(r, "dependencies", []) or [])))
    return out


def fill(path):
    def one(m):
        conv = m.group(2) or "str"
        return {"int": "1", "float": "1.0", "path": "x1", "uuid": "00000000-0000-4000-8000-000000000001", "fedid": "-1"}.get(conv, "1")
    return re.sub(r"\{(\w+)(?::(\w+))?\}", one, path)


def is_raum(r):
    return (getattr(r, "path_format", "") or "").startswith("/api/raum/v1/")


def walk(tok, cookie):
    from fastapi.routing import APIRoute, APIWebSocketRoute
    from saga import raum
    rs = all_routes()
    api_routes = [(r, d) for r, d in rs if isinstance(r, APIRoute)]
    ws = [(r, d) for r, d in rs if isinstance(r, APIWebSocketRoute)]
    nodep = [r.path for r, d in api_routes + ws if not any(getattr(x, "dependency", None) is raum.gate for x in d)]
    ok(f"Jede FastAPI-Route (auch WebSocket) traegt raum.gate ({len(api_routes)} API, {len(ws)} WebSocket, {len(nodep)} ohne)",
       len(api_routes) > 300 and not nodep, nodep[:10])
    rr = sorted(f"{m} {r.path}" for r, _ in api_routes if is_raum(r) for m in r.methods)
    ok(f"Raum-Routen nur aus saga.raum ({rr})", rr and all(r.endpoint.__module__.startswith("saga.raum") for r, _ in api_routes if is_raum(r)))
    sets = [("Bearer", bearer(tok)), ("X-API-Key", {"X-API-Key": tok}), ("X-Saga-Token", {"X-Saga-Token": tok}),
            ("Authorization ohne Schema", {"Authorization": tok}), ("Sitzung + Bearer", dict(bearer(tok), Cookie="saga=" + cookie)),
            ("?access_token=", None)]
    for name, who in sets:
        leak, wrong, n = [], [], 0
        for r, _ in api_routes:
            if r.path == "/api/raum/v1/entkoppeln":
                continue            # 2957: entkoppelt das Display des Durchlaufs (eigene Faelle in tests/raumdisplay_koppeln.py)
            for m in sorted(r.methods):
                if m == "HEAD":
                    continue
                p = fill(r.path)
                if who is None:
                    p, h = p + ("&" if "?" in p else "?") + "access_token=" + tok, {}
                else:
                    h = who
                n += 1
                s, d, _ = api(m, p, h)
                if is_raum(r):
                    if scoped(s, d):
                        wrong.append(f"{m} {p} {s}")
                elif not scoped(s, d):
                    leak.append(f"{m} {p} -> {s} {str(d)[:80]}")
        ok(f"Alle Routen mit sgr_ ({name}): {n} Anfragen, nur /api/raum/v1/ kommt durch ({len(leak)} durchgelassen)", not leak, leak[:12])
        ok(f"... Raum-Routen mit sgr_ ({name}) nicht raum_scope ({len(wrong)})", not wrong, wrong)


def gate_inproc(tok):
    """Zweite Linie: raum.gate sperrt sgr_ an jeder Nicht-Raum-Route (auch wenn die Middleware fehlte)."""
    from fastapi.routing import APIRoute, APIWebSocketRoute
    from starlette.requests import HTTPConnection
    from saga import raum
    hdrs = [[(b"authorization", ("Bearer " + tok).encode())], [(b"x-api-key", tok.encode())], [(b"x-something-new", tok.encode())]]
    bad, n = [], 0
    for r, _ in all_routes():
        if not isinstance(r, (APIRoute, APIWebSocketRoute)):
            continue
        for h in hdrs:
            n += 1
            sc = {"type": "websocket" if isinstance(r, APIWebSocketRoute) else "http", "headers": h, "route": r,
                  "path": "/api/raum/v1/x", "query_string": b""}
            try:
                asyncio.run(raum.gate(HTTPConnection(sc)))
                if not is_raum(r):
                    bad.append(r.path)
            except raum.Abgelehnt as ex:
                if is_raum(r) or ex.code != SCOPE:
                    bad.append(f"{r.path} {ex.code}")
    ok(f"raum.gate (Abhaengigkeit) im Prozess: {n} Faelle, sgr_ nur an Raum-Routen ({len(bad)} falsch)", not bad, bad[:10])
    sc = {"type": "http", "headers": [(b"referer", b"https://x.example/@a/notiz-sgr_" + b"a" * 30)], "query_string": b"q=raum"}
    ok("Kein Fehlalarm: 'sgr_' mitten in einem Wert (Referer-Pfad) zaehlt nicht als Token", not raum.carries(sc))
    sc = {"type": "http", "headers": [(b"cookie", ("x=" + tok).encode())], "query_string": b""}
    ok("Cookie wird nicht gelesen (Saga liest dort nie Schluessel)", not raum.carries(sc))
    sc = {"type": "http", "headers": [], "query_string": ("t=%73gr_" + tok[4:]).encode()}
    ok("Abfrage dekodiert wie Starlette (%73gr_ ... zaehlt)", raum.carries(sc))


# --- WebSocket (roh) -----------------------------------------------------------------------------------------------
def ws_open(path, headers):
    """-> (http_status, close_code oder None)."""
    sk = socket.create_connection((B.hostname, B.port), timeout=10)
    key = base64.b64encode(os.urandom(16)).decode()
    lines = [f"GET {path} HTTP/1.1", f"Host: {B.netloc}", "Upgrade: websocket", "Connection: Upgrade",
             f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"] + [f"{k}: {v}" for k, v in headers.items()]
    sk.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        x = sk.recv(4096)
        if not x:
            break
        buf += x
    head, _, rest = buf.partition(b"\r\n\r\n")
    try:
        st = int(head.split(b" ", 2)[1])
    except (IndexError, ValueError):
        st = 0
    code = None
    if st == 101:
        sk.settimeout(3)
        deadline = time.time() + 6
        while len(rest) < 4 and time.time() < deadline:
            try:
                x = sk.recv(4096)
            except (socket.timeout, OSError):
                break
            if not x:
                break
            rest += x
        if len(rest) >= 4 and rest[0] & 0x0F == 8:
            code = struct.unpack(">H", rest[2:4])[0]
    sk.close()
    return st, code


def named(tok, cookie, hkd):
    """Ausdruecklich benannte Wege (alle auch im Durchlauf - hier mit passendem Koerper und eigener Zeile)."""
    who = bearer(tok)
    rpc = lambda name, args: {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}  # noqa: E731
    cases = [
        ("Gedaechtnis REST recall", "POST", "/api/v1/memory/recall", {"query": "Kueche"}),
        ("Gedaechtnis REST remember", "POST", "/api/v1/memory/remember", {"text": "rd-test"}),
        ("Gedaechtnis REST wake", "GET", "/api/v1/memory/wake", None),
        ("Gedaechtnis Konto", "GET", "/api/account/memory", None),
        ("MCP initialize", "POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        ("MCP recall", "POST", "/mcp", rpc("recall", {"query": "Kueche"})),
        ("MCP remember", "POST", "/mcp", rpc("remember", {"text": "rd-test"})),
        ("MCP get_page", "POST", "/mcp", rpc("get_page", {"id": 1})),
        ("Seiten-Liste", "GET", "/api/notes", None),
        ("Seite lesen", "GET", "/api/notes/1", None),
        ("Chats", "GET", "/api/chats", None),
        ("KI fragen", "POST", "/api/ai/ask", {"question": "Hallo"}),
        ("Diktat", "POST", "/api/ai/transcribe", None),
        ("Auftraege der Kollegin", "GET", "/api/ai/jobs", None),
        ("Einstellungen Raumdisplays", "GET", "/api/settings/raum", None),
        ("Einstellungen Geraete", "GET", "/api/settings/devices", None),
        ("Einstellungen Kopplung", "POST", "/api/settings/pair", None),
        ("API v1 me", "GET", "/api/v1/me", None),
        ("API v1 Seite", "GET", "/api/v1/pages/1", None),
        ("App erneuern", "POST", "/app/resume", {"device_token": hkd}),
        ("Live-Kanal (SSE, nimmt sonst hkd_)", "GET", "/api/events", None),
        ("Profilbild (nimmt sonst Bearer)", "GET", "/api/avatar/x", None),
        ("Konto", "GET", "/api/account", None),
        ("unbekannter Pfad", "GET", "/api/gibt-es-nicht", None),
        ("statische Datei (Mount)", "GET", "/static/app.js", None),
        ("Test-Route", "GET", "/_test/x", None),
        ("Startseite", "GET", "/", None),
        ("Adress-Trick //", "GET", "//api/notes", None),
        ("Adress-Trick Grossschreibung", "POST", "/API/raum/v1/hallo", None),
    ]
    for name, m, p, body in cases:
        s, d, _ = api(m, p, who, body)
        ok(f"sgr_ an {name} ({m} {p}) -> 403 raum_scope ({s})", scoped(s, d), (s, d))
    s, d, _ = api("POST", "/app/resume", {}, {"device_token": tok})
    ok(f"/app/resume mit sgr_ im Koerper -> kein Geraet ({s}, keine Sitzung)", s == 401 and "ok" not in d, (s, d))
    s, d, _ = api("POST", "/app/forget", {}, {"device_token": tok})
    with connect() as c:
        still = c.execute("SELECT COUNT(*) FROM raum_device WHERE token_hash=?", (hashlib.sha256(tok.encode()).hexdigest(),)).fetchone()[0]
    ok(f"/app/forget mit sgr_ im Koerper entkoppelt nichts ({s}, Display noch da)", still == 1, (s, still))
    # Adress-Tricks innerhalb des Bereichs: keine fremde Route erreichbar (hoechstens 404)
    for p in ("/api/raum/v1/../notes", "/api/raum/v1/%2e%2e/notes", "/api/raum/v1/..%2fnotes", "/api/raum/v1/gibt-es-nicht"):
        s, d, raw = api("GET", p, who)
        ok(f"{p} mit sgr_ -> keine Daten ({s})", s in (403, 404, 405) and "notes" not in d, (s, raw[:120]))
    # WebSockets: vor dem Aufbau abgelehnt (HTTP 403), auch die eigenen ASGI-Wege ausserhalb des Routings
    for p, h in (("/api/push/stream", who), ("/api/collab", dict(who, Origin=BASE)), ("/api/horn/ctl", who),
                 ("/api/collab?access_token=" + tok, {"Origin": BASE, "Cookie": "saga=" + cookie}),
                 ("/api/push/stream", {"X-API-Key": tok})):
        st, code = ws_open(p, h)
        ok(f"WebSocket {p.split('?')[0]} mit sgr_ ({'/'.join(h)}) -> vor dem Aufbau abgelehnt ({st}, {code})", st == 403, (st, code))
    # Admin-Bereich: sgr_ nie, auch nicht mit Admin-Sitzung
    acook = "hk_admin=" + SA.sign(base64.b64encode(json.dumps({"aid": "rd-adm", "ep": time.time() + 5}).encode())).decode()
    for p in ("/", "/settings/ai", "/api/raum/v1/hallo"):
        s, d, _ = api("GET", p, dict(who, Cookie=acook), base=AD)
        ok(f"Admin-Bereich {p} mit sgr_ -> 403 raum_scope ({s})", scoped(s, d), (s, d))
    s, _, _ = api("GET", "/settings/ai", {"Cookie": acook}, base=AD)
    ok(f"Admin-Bereich ohne sgr_ unveraendert ({s})", s == 200, s)


def hallo(tok, ver=None, extra=None):
    h = dict(bearer(tok), **(extra or {}))
    return api("POST", "/api/raum/v1/hallo", h, {"app_version": ver} if ver else {})


def row(did):
    with connect() as c:
        return c.execute("SELECT name, raum, last_seen, app_version, gesperrt, sperrgrund FROM raum_device WHERE id=?", (did,)).fetchone()


def flows():
    from saga import raum
    did, tok = raum.anlegen("rd-a", "Kueche", "Erdgeschoss", pubkey="dGVzdA==", app_version="0.1")
    did_b, tok_b = raum.anlegen("rd-b", "Flur")
    ca, cb = ck("rd-a"), ck("rd-b")
    ok(f"Token: Praefix sgr_, 256 Bit, nur Hash gespeichert ({tok[:4]}, {len(tok)} Zeichen)", tok.startswith("sgr_") and len(tok) == 47)
    with connect() as c:
        r = c.execute("SELECT token_hash, prefix FROM raum_device WHERE id=?", (did,)).fetchone()
    ok("DB: token_hash = SHA-256, prefix = Anfang, kein Klartext", r[0] == hashlib.sha256(tok.encode()).hexdigest() and r[1] == tok[:10] and tok not in r)
    from saga import mfa_gate
    ok("mfa_gate erkennt sgr_ als Zugang des Besitzers", mfa_gate._token_uid(tok) == "rd-a" and mfa_gate._token_uid("sgr_" + "x" * 43) is None)
    # Positivfall
    s, d, _ = hallo(tok, "1.2.3-test")
    ok(f"POST /api/raum/v1/hallo -> 200 {{name, raum, besitzer_name}} ({s}, {d})",
       s == 200 and d == {"name": "Kueche", "raum": "Erdgeschoss", "besitzer_name": "Raum A"}, d)
    r = row(did)
    ok(f"hallo schreibt last_seen und app_version ({r[3]})", r[2] and time.time() - r[2] < 30 and r[3] == "1.2.3-test", r)
    s, d, _ = api("POST", "/api/raum/v1/hallo", {"Cookie": "saga=" + ca})
    ok(f"hallo mit Sitzung des Besitzers (ohne sgr_) -> 401 raum_anmeldung_fehlt ({s})", s == 401
       and d.get("code") == "raum_anmeldung_fehlt", d)
    s, d, _ = api("POST", "/api/raum/v1/hallo", {})
    ok(f"hallo ohne alles -> 401 raum_anmeldung_fehlt ({s})", s == 401 and d.get("code") == "raum_anmeldung_fehlt", d)
    s, d, _ = api("POST", "/api/raum/v1/hallo", {"X-API-Key": tok})
    ok(f"hallo mit sgr_ nur als X-API-Key -> 401 raum_anmeldung_fehlt (nur Bearer zaehlt) ({s})", s == 401
       and d.get("code") == "raum_anmeldung_fehlt", d)
    s, d, _ = hallo("sgr_" + secrets.token_urlsafe(32))
    ok(f"hallo mit unbekanntem sgr_ -> 401 raum_entkoppelt ({s})", s == 401 and d.get("code") == "raum_entkoppelt", d)
    with connect() as c:
        hkd = "hkd_" + secrets.token_urlsafe(32)
        c.execute("INSERT INTO device_login (uid, uname, name, hash, prefix, created) VALUES (?,?,?,?,?,?)",
                  ("rd-a", "rd-a", "rd-geraet", hashlib.sha256(hkd.encode()).hexdigest(), hkd[:10], time.time()))
    s, d, _ = hallo(hkd)
    ok(f"hallo mit hkd_ des Besitzers -> 401 raum_anmeldung_fehlt (kein Raumdisplay) ({s})", s == 401
       and d.get("code") == "raum_anmeldung_fehlt", d)
    # Einstellungen des Besitzers
    s, d, raw = api("GET", "/api/settings/raum", {"Cookie": "saga=" + ca})
    ds = d.get("displays") or []
    ok(f"GET /api/settings/raum: eigene Displays ohne token_hash/uid ({[x.get('name') for x in ds]})",
       s == 200 and [x["id"] for x in ds] == [did] and all("token_hash" not in x and "uid" not in x for x in ds)
       and tok not in raw and hashlib.sha256(tok.encode()).hexdigest() not in raw and ds[0]["prefix"] == tok[:10]
       and ds[0]["gesperrt"] is False and ds[0]["sperrgrund"] == "" and ds[0]["app_version"] == "1.2.3-test"
       and d.get("darf_koppeln") is True, d)
    s, d, _ = api("GET", "/api/settings/raum", {"Cookie": "saga=" + cb})
    ok(f"Andere Person sieht nur ihr Display ({s})", s == 200 and [x["id"] for x in d.get("displays") or []] == [did_b], d)
    s, _, _ = req("GET", "/api/settings/raum", {"Cookie": "saga=" + ca})
    ok(f"Ohne X-Saga (CSRF-Schutz) -> 401 ({s})", s == 401)
    for m, p, body in (("POST", f"/api/settings/raum/{did}/sperren", None), ("POST", f"/api/settings/raum/{did}/entsperren", None),
                       ("PATCH", f"/api/settings/raum/{did}", {"name": "Fremd"}), ("DELETE", f"/api/settings/raum/{did}", None)):
        s, d, _ = api(m, p, {"Cookie": "saga=" + cb}, body)
        ok(f"Fremdes Display: {m} {p.replace(str(did), '{id}')} -> 404 ({s})", s == 404, d)
    r = row(did)
    ok("... fremdes Display unveraendert", r and r[0] == "Kueche" and r[4] is False, r)
    s, d, _ = api("PATCH", f"/api/settings/raum/{did}", {"Cookie": "saga=" + ca}, {"name": "  Kueche\n Nord ", "raum": "OG"})
    ok(f"PATCH name/raum -> 200, Zeilen bereinigt ({d.get('name')}, {d.get('raum')})", s == 200 and d.get("name") == "Kueche Nord" and d.get("raum") == "OG", d)
    s, d, _ = api("PATCH", f"/api/settings/raum/{did}", {"Cookie": "saga=" + ca}, {"name": "  "})
    ok(f"PATCH leerer Name -> 200, der Name wird der Raum (3056) ({s}, {d.get('name')})", s == 200 and d.get("name") == "OG", d)
    s, d, _ = api("PATCH", f"/api/settings/raum/{did}", {"Cookie": "saga=" + ca}, {"name": "Kueche Nord"})
    ok(f"... eigener Name wieder gesetzt ({s}, {d.get('name')})", s == 200 and d.get("name") == "Kueche Nord", d)
    s, d, _ = hallo(tok)
    ok(f"hallo zeigt neuen Namen ({d.get('name')}, {d.get('raum')})", s == 200 and d.get("name") == "Kueche Nord" and d.get("raum") == "OG", d)
    # 3056: Name folgt dem Raum
    pb = lambda b: api("PATCH", f"/api/settings/raum/{did_b}", {"Cookie": "saga=" + cb}, b)   # noqa: E731
    s, d, _ = pb({"raum": "Bad"})
    ok(f"3056 Eigener Name bleibt, wenn nur der Raum geaendert wird ({s}, {d.get('name')}, {d.get('raum')})", s == 200 and d.get("name") == "Flur" and d.get("raum") == "Bad", d)
    s, d, _ = hallo(tok_b)
    ok(f"... hallo: abweichender Name bleibt ({d})", s == 200 and d.get("name") == "Flur" and d.get("raum") == "Bad", d)
    s, d, _ = pb({"name": " ", "raum": "Bad"})
    ok(f"3056 PATCH leerer Name mit Raum -> Name = Raum ({s}, {d.get('name')})", s == 200 and d.get("name") == "Bad" and d.get("raum") == "Bad", d)
    s, d, _ = hallo(tok_b)
    ok(f"... hallo: Name leer, Raum Bad (nur einmal anzeigen) ({d})", s == 200 and d.get("name") == "" and d.get("raum") == "Bad", d)
    s, d, _ = pb({"name": "BAD ", "raum": "Bad"})
    s2, d2, _ = hallo(tok_b)
    ok(f"3056 Gleich ohne Gross-/Kleinschreibung und Raender -> auch leer ({d2})", s == 200 and d2.get("name") == "", d2)
    s, d, _ = pb({"raum": "Gaeste-Bad"})
    ok(f"3056 Der Name folgte dem Raum, folgt weiter ({s}, {d.get('name')})", s == 200 and d.get("name") == "Gaeste-Bad", d)
    s, d, _ = pb({"name": "Eigen"})
    s2, d2, _ = pb({"raum": "Keller"})
    ok(f"3056 Eigener Name bleibt bei spaeterem Raumwechsel ({d2.get('name')}, {d2.get('raum')})", s2 == 200 and d2.get("name") == "Eigen" and d2.get("raum") == "Keller", d2)
    s, d, _ = pb({"name": ""})
    ok(f"3056 Nur Name geleert -> der vorhandene Raum ({s}, {d.get('name')})", s == 200 and d.get("name") == "Keller", d)
    s, d, _ = pb({"name": "", "raum": ""})
    ok(f"3056 Weder Name noch Raum -> 400 ({s})", s == 400, d)
    s, d, _ = pb({"name": "Flur", "raum": ""})
    ok(f"3056 ... und zurueck auf Flur ohne Raum ({s}, {d.get('name')}, {d.get('raum')!r})", s == 200 and d.get("name") == "Flur" and d.get("raum") == "", d)
    ok("3056 anzeigename: leer bei Gleichheit, sonst der Name", raum.anzeigename("Küche", " küche ") == "" and raum.anzeigename("", "Küche") == ""
       and raum.anzeigename("Küche 2", "Küche") == "Küche 2" and raum.anzeigename("Raumdisplay", "") == "Raumdisplay" and raum.anzeigename("Küche", "") == "Küche")
    # 3077: frueherer Standardname "Raumdisplay" (vor 3056 bei leerem Namen vergeben) gilt mit Raum wie ein leerer Name
    ok("3077 anzeigename: genau der alte Standardname mit Raum -> leer, aehnliche Namen bleiben",
       raum.anzeigename("Raumdisplay", "Küche") == "" and raum.anzeigename(" Raumdisplay ", "Küche") == ""
       and raum.anzeigename("raumdisplay", "Küche") == "raumdisplay" and raum.anzeigename("Raumdisplay 2", "Küche") == "Raumdisplay 2"
       and raum.anzeigename("Room display", "Küche") == "Room display" and raum.anzeigename("Raumdisplay", "") == "Raumdisplay")
    with connect() as c, c:
        c.execute("UPDATE raum_device SET name=?, raum=? WHERE id=?", ("Raumdisplay", "Bad", did_b))    # Stand vor 3056
    s, d, _ = hallo(tok_b)
    ok(f"3077 hallo: altes Display \"Raumdisplay\" im Bad zeigt nur den Raum ({d})", s == 200 and d.get("name") == "" and d.get("raum") == "Bad", d)
    s, d, _ = pb({"raum": "Keller"})
    s2, d2, _ = hallo(tok_b)
    ok(f"3077 ... nach Raumwechsel weiter nur der Raum ({d.get('name')}, {d2})", s == 200 and s2 == 200 and d2.get("name") == "" and d2.get("raum") == "Keller", (d, d2))
    # 3077: Wettlauf zweier PATCHes. Der Raum-PATCH liest den alten Stand unter FOR UPDATE in seiner Schreib-Transaktion;
    # der andere PATCH (eigener Name) haelt die Zeile hier in einer zweiten Verbindung offen. Frueher las umbenennen den
    # Stand vorher ohne Sperre ("Name folgt dem Raum") und schrieb danach den Raum auch in den Namen - "Eigen" ging verloren.
    s, d, _ = pb({"name": "", "raum": "Bad"})
    ok(f"3077 Vorbereitung: Name folgt dem Raum ({d.get('name')}, {d.get('raum')})", s == 200 and d.get("name") == "Bad" and d.get("raum") == "Bad", d)
    out = {}
    th = threading.Thread(target=lambda: out.update(r=raum.umbenennen("rd-b", did_b, {"raum": "Keller"})), daemon=True)
    with psycopg.connect(db.DATABASE_URL) as x:
        x.execute("SELECT name FROM raum_device WHERE id=%s FOR UPDATE", (did_b,))
        x.execute("UPDATE raum_device SET name=%s WHERE id=%s", ("Eigen", did_b))
        th.start()
        th.join(1.5)
        wartet = th.is_alive()
        x.commit()
    th.join(20)
    dev, err = out.get("r") or (None, None)
    ok("3077 Wettlauf: der Raum-PATCH wartet, solange der andere seine Transaktion offen hat", wartet and not th.is_alive())
    ok(f"3077 ... und behaelt danach den eigenen Namen ({(dev or {}).get('name')}, {(dev or {}).get('raum')})",
       err is None and dev and dev.get("name") == "Eigen" and dev.get("raum") == "Keller" and row(did_b)[:2] == ("Eigen", "Keller"), (dev, row(did_b)))
    s, d, _ = pb({"name": "Bad 2"})
    ok(f"3077 Gegenrichtung: eigener Name bleibt, Raum bleibt ({d.get('name')}, {d.get('raum')})", s == 200 and d.get("name") == "Bad 2" and d.get("raum") == "Keller", d)
    s, d, _ = api("PATCH", "/api/settings/raum/999999999", {"Cookie": "saga=" + cb}, {"raum": "X"})
    ok(f"3077 PATCH unbekanntes Display -> 404 ({s})", s == 404, d)
    # Sperren / Entsperren
    s, d, _ = api("POST", f"/api/settings/raum/{did}/sperren", {"Cookie": "saga=" + ca})
    ok(f"Sperren -> 200 ({s})", s == 200 and d.get("ok") is True, d)
    s, d, _ = hallo(tok)
    ok(f"Gesperrt: hallo -> 403 raum_gesperrt ({s}, {d.get('code')})", s == 403 and d.get("code") == "raum_gesperrt", d)
    s, d, _ = api("GET", "/api/notes", bearer(tok))
    ok(f"Gesperrt: ausserhalb weiter 403 raum_scope ({s})", scoped(s, d), d)
    s, d, _ = api("GET", "/api/settings/raum", {"Cookie": "saga=" + ca})
    ok("Einstellungen zeigen gesperrt, Grund besitzer", s == 200 and d["displays"][0]["gesperrt"] is True
       and d["displays"][0]["sperrgrund"] == "besitzer", d)
    s, d, _ = api("POST", f"/api/settings/raum/{did}/entsperren", {"Cookie": "saga=" + ca})
    s2, d2, _ = hallo(tok)
    ok(f"Entsperren -> hallo wieder 200 ({s}, {s2})", s == 200 and s2 == 200, (d, d2))
    # Hooks (Mechanismus im Prozess): Sperren, Entkoppeln, Konto loeschen
    seen = []
    raum.on_forget(lambda u, i, g: seen.append((u, i, g)))
    raum.sperren("rd-a", did, True)
    raum.sperren("rd-a", did, False)
    raum.sperren("rd-b", did, True)                 # fremd: nichts
    ok(f"on_forget: Sperren ruft den Hook, Entsperren und fremdes Display nicht ({seen})", seen == [("rd-a", did, "gesperrt")], seen)
    # Entkoppeln
    s, d, _ = api("DELETE", f"/api/settings/raum/{did}", {"Cookie": "saga=" + ca})
    s2, d2, _ = hallo(tok)
    ok(f"Entkoppeln -> 200, danach hallo 401 raum_entkoppelt ({s}, {s2})", s == 200 and s2 == 401 and d2.get("code") == "raum_entkoppelt", (d, d2))
    s, d, _ = api("DELETE", f"/api/settings/raum/{did}", {"Cookie": "saga=" + ca})
    ok(f"... zweites Entkoppeln -> 404 ({s})", s == 404)
    s, d, _ = api("GET", "/api/notes", bearer(tok))
    ok(f"Entkoppeltes sgr_ ausserhalb weiter 403 raum_scope ({s})", scoped(s, d), d)
    did2, tok2 = raum.anlegen("rd-a", "Bad")
    ok("on_forget: Entkoppeln im Prozess ruft den Hook", raum.entkoppeln("rd-a", did2) and seen[-1] == ("rd-a", did2, "entkoppelt"), seen)
    # Konto geloescht (saga.userdata): Displays weg, Hook fuer alle
    auth.create_user("rd-del", PW, "Raum Del")
    did3, tok3 = raum.anlegen("rd-del", "Keller")
    from saga import userdata
    ok("raum_device in USER_TABLES", "raum_device" in userdata.USER_TABLES)
    userdata.delete_user_data("rd-del", drop_user=True)
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM raum_device WHERE uid='rd-del'").fetchone()[0]
    ok(f"Konto loeschen: Displays weg, Hook (uid, None, konto) ({n}, {seen[-1]})", n == 0 and seen[-1] == ("rd-del", None, "konto"), seen)
    s, d, _ = hallo(tok3)
    ok(f"... hallo danach 401 raum_entkoppelt ({s})", s == 401 and d.get("code") == "raum_entkoppelt", d)
    # Besitzerkonto gesperrt bzw. ohne Konto (frisches Konto, der Server hat es noch nie zwischengespeichert)
    auth.create_user("rd-gesp", PW, "Raum Gesperrt")
    _, tok4 = raum.anlegen("rd-gesp", "Wohnzimmer")
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=1 WHERE username='rd-gesp'")
    s, d, _ = hallo(tok4)
    ok(f"Besitzerkonto gesperrt -> 403 raum_konto_gesperrt ({s}, {d.get('code')})", s == 403 and d.get("code") == "raum_konto_gesperrt", d)
    s, d, _ = api("GET", "/api/notes", bearer(tok4))
    ok(f"... ausserhalb weiter raum_scope ({s})", scoped(s, d), d)
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=0 WHERE username='rd-gesp'")
    s, d, _ = hallo(tok4)
    ok(f"Besitzerkonto entsperrt -> hallo 200 mit demselben Token, ohne neue Kopplung ({s})", s == 200, d)
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=1 WHERE username='rd-gesp'")     # fuer admin_cfg (darf_koppeln: gesperrt nein)
    _, tok5 = raum.anlegen("rd-niemand", "Dachboden")
    s, d, _ = hallo(tok5)
    ok(f"Besitzerkonto gibt es nicht -> 401 raum_entkoppelt ({s})", s == 401 and d.get("code") == "raum_entkoppelt", d)
    return hkd


# --- Sperren statt loeschen (Bugs-DB 2975) -------------------------------------------------------------------------
def disp(uid, did):
    """Display aus GET /api/settings/raum des Besitzers (frische Sitzung) oder None."""
    s, d, _ = api("GET", "/api/settings/raum", {"Cookie": "saga=" + ck(uid)})
    return next((x for x in d.get("displays") or [] if x.get("id") == did), None) if s == 200 else None


def locked_as(tok, uid, did, grund, name):
    s, d, _ = hallo(tok)
    x = disp(uid, did) or {}
    ok(f"{name}: hallo -> 403 raum_gesperrt, Display noch gekoppelt, Grund {grund} ({s}, {d.get('code')}, {x.get('sperrgrund')})",
       s == 403 and d.get("code") == "raum_gesperrt" and x.get("gesperrt") is True and x.get("sperrgrund") == grund, (s, d, x))


def unlock_ok(tok, uid, did, name):
    s, d, _ = api("POST", f"/api/settings/raum/{did}/entsperren", {"Cookie": "saga=" + ck(uid)})
    s2, d2, _ = hallo(tok)
    x = disp(uid, did) or {}
    ok(f"{name}: Entsperren per Tipp -> hallo 200 mit demselben Token, Grund leer ({s}, {s2})",
       s == 200 and s2 == 200 and x.get("gesperrt") is False and x.get("sperrgrund") == "", (d, d2, x))


def widerruf():
    """Alle Wege, die alle Zugaenge eines Kontos widerrufen (userdata.revoke_user_logins): Displays gesperrt, nicht weg."""
    from saga import raum, userdata
    for u, n in (("rd-p", "Raum P"), ("rd-q", "Raum Q"), ("rd-o", "Raum O")):
        auth.create_user(u, PW, n)
    did_o, tok_o = raum.anlegen("rd-o", "Andere")
    # (1) eigener Passwortwechsel (Standard: Apps und Geraete abmelden)
    did_p, tok_p = raum.anlegen("rd-p", "Kueche P")
    s, d, _ = hallo(tok_p)
    ok(f"Vorher: hallo 200 ({s})", s == 200, d)
    s, d, _ = api("POST", "/api/account/password", {"Cookie": "saga=" + ck("rd-p")}, {"old": PW, "new": "Raum-Pass-456"})
    ok(f"Passwortwechsel -> 200 ({s}, {d})", s == 200 and d.get("ok") is True, d)
    locked_as(tok_p, "rd-p", did_p, "abgemeldet", "Passwortwechsel")
    unlock_ok(tok_p, "rd-p", did_p, "Passwortwechsel")
    s, d, _ = api("POST", "/api/account/password", {"Cookie": "saga=" + ck("rd-p")},
                  {"old": "Raum-Pass-456", "new": "Raum-Pass-789", "logout_devices": False})
    s2, d2, _ = hallo(tok_p)
    ok(f"Passwortwechsel mit logout_devices false -> Display laeuft weiter wie die Apps ({s}, {s2})", s == 200 and s2 == 200, (d, d2))
    # (2) Admin: "ueberall abmelden"; ein schon selbst gesperrtes Display behaelt seinen Grund
    did_q, tok_q = raum.anlegen("rd-q", "Kueche Q")
    did_q2, tok_q2 = raum.anlegen("rd-q", "Bad Q")
    raum.sperren("rd-q", did_q2, True)
    qid = auth.get_user("rd-q")["id"]
    s = admin_form(f"/users/{qid}", {"action": "logout"})
    ok(f"Admin: ueberall abmelden -> 303 ({s})", s == 303)
    locked_as(tok_q, "rd-q", did_q, "abgemeldet", "Admin ueberall abmelden")
    x = disp("rd-q", did_q2) or {}
    ok(f"... schon selbst gesperrtes Display behaelt Grund besitzer ({x.get('sperrgrund')})", x.get("gesperrt") is True
       and x.get("sperrgrund") == "besitzer", x)
    unlock_ok(tok_q, "rd-q", did_q, "Admin ueberall abmelden")
    # (3) Admin setzt ein Passwort: mit Abmelden gesperrt, ohne (Apps bleiben) nicht
    s = admin_form(f"/users/{qid}", {"action": "password", "password": "Raum-Pass-Adm-1"})
    s2, d2, _ = hallo(tok_q)
    ok(f"Admin setzt Passwort ohne Abmelden -> Display laeuft weiter wie die Apps ({s}, {s2})", s == 303 and s2 == 200, d2)
    s = admin_form(f"/users/{qid}", {"action": "password", "password": "Raum-Pass-Adm-2", "revoke": "1"})
    ok(f"Admin setzt Passwort mit Abmelden -> 303 ({s})", s == 303)
    locked_as(tok_q, "rd-q", did_q, "abgemeldet", "Admin Passwort mit Abmelden")
    unlock_ok(tok_q, "rd-q", did_q, "Admin Passwort mit Abmelden")
    # (4) Admin sperrt das Konto: solange gesperrt 403 raum_konto_gesperrt (Token behalten), danach gesperrt (abgemeldet)
    # bis zum Entsperren
    s = admin_form(f"/users/{qid}", {"action": "save", "name": "Raum Q", "disabled": "1"})
    s2, d2, _ = hallo(tok_q)
    ok(f"Admin sperrt das Konto -> hallo 403 raum_konto_gesperrt ({s}, {s2}, {d2.get('code')})", s == 303 and s2 == 403
       and d2.get("code") == "raum_konto_gesperrt", d2)
    with connect() as c:
        r = c.execute("SELECT gesperrt, sperrgrund FROM raum_device WHERE id=?", (did_q,)).fetchone()
    ok(f"... Display bleibt gekoppelt, gesperrt mit Grund abgemeldet ({r})", r is not None and r[0] is True and r[1] == "abgemeldet", r)
    s = admin_form(f"/users/{qid}", {"action": "save", "name": "Raum Q"})
    ok(f"Admin entsperrt das Konto -> 303 ({s})", s == 303)
    locked_as(tok_q, "rd-q", did_q, "abgemeldet", "Konto wieder entsperrt")
    unlock_ok(tok_q, "rd-q", did_q, "Konto wieder entsperrt")
    # Andere Konten unberuehrt
    s, d, _ = hallo(tok_o)
    r = row(did_o)
    ok(f"Andere Konten: Display laeuft weiter, nie gesperrt ({s}, {r[4]}, {r[5]!r})", s == 200 and r[4] is False and r[5] == "", (d, r))
    # Hooks und keep_device (im Prozess): revoke_user_logins sperrt auch mit keep_device, Hook (uid, None, abgemeldet)
    seen = []
    raum.on_forget(lambda u, i, g: seen.append((u, i, g)))
    n = userdata.revoke_user_logins("rd-p", keep_device=999999999)
    r = row(did_p)
    ok(f"revoke_user_logins(keep_device=...) sperrt die Displays, Hook (uid, None, abgemeldet), Zaehler ohne Displays ({n}, {seen})",
       r[4] is True and r[5] == "abgemeldet" and seen == [("rd-p", None, "abgemeldet")] and n == 0, (r, seen, n))
    userdata.revoke_user_logins("rd-p")
    ok(f"... nichts mehr offen -> kein weiterer Hook ({seen})", seen == [("rd-p", None, "abgemeldet")], seen)
    raum.sperren("rd-p", did_p, False)


def erlaubt():
    """Admin-Schalter und Gruppen: berechnet bei jeder Anfrage, gesperrt bleibt unveraendert."""
    from saga import raum
    auth.create_user("rd-g", PW, "Raum G", groups=["rd-kueche"])
    did_g, tok_g = raum.anlegen("rd-g", "Kueche G")
    did_s, tok_s = raum.anlegen("rd-g", "Flur G")
    raum.sperren("rd-g", did_s, True)                       # eigene Sperre
    s, d, _ = hallo(tok_g)
    ok(f"Raumdisplays an: hallo 200 ({s})", s == 200, d)
    # Admin aus -> 403 raum_nicht_erlaubt, gesperrt bleibt in der Datenbank wie es war
    raum_cfg(enabled=False)
    s, d, _ = hallo(tok_g)
    s2, d2, _ = hallo(tok_s)
    rg, rs = row(did_g), row(did_s)
    ok(f"Admin aus: hallo -> 403 raum_nicht_erlaubt (auch das selbst gesperrte) ({s} {d.get('code')}, {s2} {d2.get('code')})",
       s == 403 and d.get("code") == "raum_nicht_erlaubt" and s2 == 403 and d2.get("code") == "raum_nicht_erlaubt", (d, d2))
    ok(f"... gesperrt unveraendert (offen bleibt offen, eigene Sperre bleibt) ({rg[4]}, {rs[4]} {rs[5]})",
       rg[4] is False and rg[5] == "" and rs[4] is True and rs[5] == "besitzer", (rg, rs))
    s, d, _ = api("GET", "/api/settings/raum", {"Cookie": "saga=" + ck("rd-g")})
    ok(f"... Einstellungen: darf_koppeln false, Displays noch da ({d.get('darf_koppeln')})",
       s == 200 and d.get("darf_koppeln") is False and len(d.get("displays") or []) == 2, d)
    s, d, _ = api("GET", "/api/notes", bearer(tok_g))
    ok(f"... ausserhalb weiter raum_scope ({s})", scoped(s, d), d)
    # Wieder an -> laeuft ohne neue Einrichtung; die eigene Sperre bleibt
    raum_cfg(enabled=True)
    s, d, _ = hallo(tok_g)
    s2, d2, _ = hallo(tok_s)
    ok(f"Admin wieder an: hallo 200 ohne neue Einrichtung ({s})", s == 200, d)
    ok(f"... eigene Sperre bleibt bestehen: 403 raum_gesperrt ({s2}, {d2.get('code')})", s2 == 403 and d2.get("code") == "raum_gesperrt", d2)
    # Gruppe entzogen (Admin-Formular, wirkt sofort) -> 403, zurueck -> 200
    raum_cfg(groups=["rd-kueche"])
    s, d, _ = hallo(tok_g)
    ok(f"Nur Gruppe rd-kueche, rd-g ist Mitglied: hallo 200 ({s})", s == 200, d)
    gid = auth.get_user("rd-g")["id"]
    s0 = admin_form(f"/users/{gid}", {"action": "save", "name": "Raum G"})
    s, d, _ = hallo(tok_g)
    ok(f"Gruppe entzogen: hallo -> 403 raum_nicht_erlaubt ({s0}, {s}, {d.get('code')})", s0 == 303 and s == 403
       and d.get("code") == "raum_nicht_erlaubt", d)
    s0 = admin_form(f"/users/{gid}", {"action": "save", "name": "Raum G", "groups": ["rd-kueche"]})
    s, d, _ = hallo(tok_g)
    ok(f"Gruppe zurueck: hallo 200 ohne neue Einrichtung ({s0}, {s})", s0 == 303 and s == 200, d)
    s2, d2, _ = hallo(tok_s)
    ok(f"... eigene Sperre bleibt auch hier ({s2}, {d2.get('code')})", s2 == 403 and d2.get("code") == "raum_gesperrt", d2)
    raum_cfg(groups=[])


def sprache():
    """Meldungen und Endpunkt in der Sprache des Besitzerkontos (async Abhaengigkeit statt Threadpool)."""
    from saga import i18n, raum
    auth.create_user("rd-l", PW, "Raum L")
    with connect() as c, c:
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES ('rd-l', 'lang', 'es')")
    did, tok = raum.anlegen("rd-l", "Cocina")
    raum.sperren("rd-l", did, True)
    s, d, _ = hallo(tok)
    ok(f"Gesperrt, Konto auf Spanisch, Anfrage auf Deutsch: Meldung spanisch ({s}, {d.get('error')})",
       s == 403 and d.get("code") == "raum_gesperrt" and d.get("error") == i18n.t_lang("es", "Dieses Raumdisplay ist gesperrt.")
       and d.get("error") != "Dieses Raumdisplay ist gesperrt.", d)
    raum.sperren("rd-l", did, False)
    s, d, _ = hallo("sgr_" + secrets.token_urlsafe(32))
    ok(f"Unbekanntes Token: Sprache der Anfrage (deutsch) ({d.get('error')})", s == 401 and d.get("error") == "Dieses Raumdisplay ist nicht mehr gekoppelt.", d)
    # Im Prozess: die Sprache kommt bis in den Endpunkt (sync im Threadpool und async), hallo schreibt genau einmal
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    mini = FastAPI()

    @mini.get("/api/raum/v1/sync")
    def ep_sync(dev: dict = Depends(raum.raum_device)):
        return {"lang": i18n.get_lang(), "t": t_es()}

    @mini.get("/api/raum/v1/async")
    async def ep_async(dev: dict = Depends(raum.raum_device)):
        return {"lang": i18n.get_lang(), "t": t_es()}

    def t_es():
        return i18n.t("Dieses Raumdisplay ist gesperrt.")
    mini.include_router(raum.router)
    calls = []
    orig = raum.gesehen
    raum.gesehen = lambda *a, **k: (calls.append(a[1:] if len(a) > 1 else ()), orig(*a, **k))[1]
    try:
        with TestClient(mini) as tc:
            want = i18n.t_lang("es", "Dieses Raumdisplay ist gesperrt.")
            for p in ("/api/raum/v1/sync", "/api/raum/v1/async"):
                r = tc.get(p, headers=bearer(tok))
                ok(f"Endpunkt {p.rsplit('/', 1)[1]}: Sprache des Kontos im Endpunkt ({r.status_code}, {r.text[:80]})",
                   r.status_code == 200 and r.json() == {"lang": "es", "t": want}, r.text)
            calls.clear()
            r = tc.post("/api/raum/v1/hallo", headers=bearer(tok), json={"app_version": "9.9-rd"})
            ok(f"hallo: gesehen genau einmal, mit app_version ({r.status_code}, {calls})", r.status_code == 200 and calls == [("9.9-rd", True)]
               and row(did)[3] == "9.9-rd", (r.text, calls))
    finally:
        raum.gesehen = orig


def mfa_strict(tok_owner):
    """Strenge 2FA-Sperre an + Richtlinie alle + Besitzer ohne Faktor -> auch das Display gesperrt."""
    snap_strict = auth.settings(fresh=True).get("mfa_strict") is True
    snap_mfa = dict(auth.settings(fresh=True).get("mfa") or {})
    try:
        auth.save_setting("mfa_strict", True)
        auth.save_setting("mfa", {"require": "all", "oidc_mfa": False, "oidc_acr": ""})
        settings_wait()
        s, d, _ = hallo(tok_owner)
        ok(f"Strenge 2FA-Sperre, Besitzer ohne Faktor: hallo -> 403 mfa_setup_required ({s}, {d.get('code')})",
           s == 403 and d.get("code") == "mfa_setup_required", d)
        s, d, _ = api("GET", "/api/notes", bearer(tok_owner))
        ok(f"... ausserhalb weiter raum_scope ({s})", scoped(s, d), d)
    finally:
        auth.save_setting("mfa", snap_mfa or {"require": "none", "oidc_mfa": False, "oidc_acr": ""})
        auth.save_setting("mfa_strict", snap_strict)
        settings_wait()
    s, d, _ = hallo(tok_owner)
    ok(f"Sperre wieder aus: hallo -> 200 ({s})", s == 200, d)


def admin_cfg():
    from saga import raum
    ok("Standard 'raum': aus, alle Gruppen, claude-haiku-5-5 (schwere Fragen: claude-opus-5-5, 3260), 200/Tag, keine Monatsgrenze, Schluessel geheim",
       auth.DEFAULTS["raum"] == {"enabled": False, "groups": [], "model": "claude-haiku-5-5", "model_schwer": "claude-opus-5-5",
                                 "api_key": "", "quota_day": 200, "quota_month_tokens": 0} and ("raum", "api_key") in auth.SECRET_FIELDS)
    snap = dict(auth.settings(fresh=True).get("raum") or {})
    try:
        auth.save_setting("raum", dict(auth.DEFAULTS["raum"]), clear=("api_key",))
        auth.settings(fresh=True)
        ok("darf_koppeln: aus -> nein", raum.darf_koppeln("rd-a") is False)
        auth.save_setting("raum", dict(auth.DEFAULTS["raum"], enabled=True))
        auth.settings(fresh=True)
        ok("darf_koppeln: an, Gruppen leer -> ja (ungesperrtes Konto), gesperrtes Konto nein",
           raum.darf_koppeln("rd-a") is True and raum.darf_koppeln("rd-gesp") is False and raum.darf_koppeln("rd-niemand") is False)
        auth.save_setting("raum", dict(auth.DEFAULTS["raum"], enabled=True, groups=["rd-kueche"]))
        auth.settings(fresh=True)
        ok("darf_koppeln: Gruppe rd-kueche -> nur Mitglieder (rd-a nein, rd-b ja)",
           raum.darf_koppeln("rd-a") is False and raum.darf_koppeln("rd-b") is True)
        # Admin-Formular
        csrf = secrets.token_hex(8)
        acook = "hk_admin=" + SA.sign(base64.b64encode(json.dumps({"aid": "rd-adm", "ep": time.time() + 5, "csrf": csrf}).encode())).decode()
        s, _, html = req("GET", "/settings/ai", {"Cookie": acook}, base=AD)
        ok(f"Admin: Abschnitt Raumdisplay-KI in KI-Assistent ({s})", s == 200 and 'id="raumdisplay"' in html and "Raumdisplay-KI" in html)
        form = urllib.parse.urlencode({"csrf": csrf, "enabled": "1", "groups": "rd-kueche, rd-flur", "model": "claude-haiku-5-5",
                                       "api_key": "rd-geheimer-test-schluessel", "quota_day": "150", "quota_month_tokens": "500000",
                                       "model_schwer": "mein-starkes-modell"})
        s, hd, _ = req("POST", "/settings/ai/raum", {"Cookie": acook, "Content-Type": "application/x-www-form-urlencoded"}, form, base=AD)
        cur = auth.settings(fresh=True)["raum"]
        ok(f"Admin speichert 'raum' ({s}, {hd.get('location')})", s == 303 and cur["enabled"] is True and cur["groups"] == ["rd-kueche", "rd-flur"]
           and cur["quota_day"] == 150 and cur["quota_month_tokens"] == 500000 and cur["api_key"] == "rd-geheimer-test-schluessel"
           and cur["model_schwer"] == "mein-starkes-modell", cur)
        with connect() as c:
            rawv = c.execute("SELECT v FROM setting WHERE k='raum'").fetchone()[0]
        ok("... Schluessel in der DB verschluesselt", "rd-geheimer-test-schluessel" not in rawv and '"enc:' in rawv)
        s, _, html = req("GET", "/settings/ai", {"Cookie": acook}, base=AD)
        ok("... Schluessel nie in der Seite, nur 'gespeichert'", s == 200 and "rd-geheimer-test-schluessel" not in html and "gespeichert ✓" in html)
        ok("... Feld 'Modell für schwere Fragen' mit dem gespeicherten Wert (3260)", 'name="model_schwer"' in html and "mein-starkes-modell" in html)
        form = urllib.parse.urlencode({"csrf": csrf, "enabled": "1", "groups": "", "model": "", "api_key": "", "quota_day": "", "quota_month_tokens": "x"})
        req("POST", "/settings/ai/raum", {"Cookie": acook, "Content-Type": "application/x-www-form-urlencoded"}, form, base=AD)
        cur = auth.settings(fresh=True)["raum"]
        ok(f"... leeres Schluesselfeld behaelt, leere Zahlen behalten, leeres Modell = Standard, leeres Modell für schwere Fragen = aus ({cur['quota_day']}, {cur['model']})",
           cur["api_key"] == "rd-geheimer-test-schluessel" and cur["quota_day"] == 150 and cur["quota_month_tokens"] == 500000
           and cur["model"] == "claude-haiku-5-5" and cur["groups"] == [] and cur["model_schwer"] == "", cur)
        form = urllib.parse.urlencode({"csrf": csrf, "clear_key": "1", "api_key": "neu"})
        req("POST", "/settings/ai/raum", {"Cookie": acook, "Content-Type": "application/x-www-form-urlencoded"}, form, base=AD)
        cur = auth.settings(fresh=True)["raum"]
        ok("... Schluessel loeschen gewinnt, ohne Haken aus", cur["api_key"] == "" and cur["enabled"] is False, cur)
        form = urllib.parse.urlencode({"csrf": "falsch", "enabled": "1"})
        req("POST", "/settings/ai/raum", {"Cookie": acook, "Content-Type": "application/x-www-form-urlencoded"}, form, base=AD)
        ok("... falsches CSRF-Token speichert nichts", auth.settings(fresh=True)["raum"]["enabled"] is False)
    finally:
        auth.save_setting("raum", snap or dict(auth.DEFAULTS["raum"]), clear=() if snap.get("api_key") else ("api_key",))


# --- Migration 48 (Bugs-DB 2976): eigene Wegwerf-Datenbanken, nur init_schema in einem eigenen Prozess (Sandbox an) ---
# raum_device so, wie 89af3d04 sie per SCHEMA angelegt hat (Schema 47 mit Tabelle) - wortgleich, nicht aus db.py
RAUM_47_DDL = """CREATE TABLE IF NOT EXISTS raum_device (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, name TEXT NOT NULL, raum TEXT NOT NULL DEFAULT '',
    pubkey TEXT NOT NULL DEFAULT '', token_hash TEXT NOT NULL UNIQUE, prefix TEXT NOT NULL,
    created DOUBLE PRECISION NOT NULL, last_seen DOUBLE PRECISION, app_version TEXT NOT NULL DEFAULT '',
    gesperrt BOOLEAN NOT NULL DEFAULT FALSE, einstellungen JSONB NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS raum_device_uid ON raum_device (uid);"""
RAUM_COLS = sorted(["id", "uid", "name", "raum", "pubkey", "token_hash", "prefix", "created", "last_seen", "app_version",
                    "gesperrt", "einstellungen", "sperrgrund",
                    "art"])                           # 3255 (Migration 54): Echo-Dots; Reihenfolge je nach Weg verschieden -> sortiert
RAUM_IDX = ["raum_device_pkey", "raum_device_token_hash_key", "raum_device_uid"]
_MIG_CODE = """import json, sys, db
if len(sys.argv) > 1:
    db.SCHEMA_VERSION = int(sys.argv[1])          # aeltere Version vortaeuschen (nur fuer SchemaTooNew)
try:
    db.init_schema()
except db.SchemaTooNew:
    print(json.dumps("SchemaTooNew")); sys.exit(0)
c = db.psycopg.connect(db.DATABASE_URL)
cols = sorted(r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' "
                                      "AND table_name='raum_device'"))
idx = sorted(r[0] for r in c.execute("SELECT indexname FROM pg_indexes WHERE schemaname='public' AND tablename='raum_device'"))
rows = [list(r) for r in c.execute("SELECT uid, name, gesperrt, sperrgrund FROM raum_device ORDER BY id")] if cols else None
print(json.dumps([db.schema_version(c), cols, idx, rows]))
"""


def _mig_run(url, *args):
    """init_schema gegen url in einem eigenen Prozess (Pool dieses Prozesses bleibt bei der Test-Datenbank) -> (json, stderr)."""
    env = dict(os.environ, DATABASE_URL=url, SAGA_SKIP_BACKUP="1", SAGA_SANDBOX="1", PYTHONPATH=HERE)
    r = subprocess.run([sys.executable, "-c", _MIG_CODE, *args], cwd=HERE, env=env, capture_output=True, text=True, timeout=300)
    try:
        return json.loads((r.stdout.strip().splitlines() or ["null"])[-1]), r.stderr[-400:]
    except ValueError:
        return None, (r.stdout[-200:] + r.stderr[-400:])


def migration():
    real = db.DATABASE_URL
    base = conninfo_to_dict(real).get("dbname") or "saga"
    rid = secrets.token_hex(3)
    names = {k: f"{base}_rd48{k}_{rid}" for k in ("neu", "ohne", "mit")}
    url = {k: make_conninfo(real, dbname=n) for k, n in names.items()}
    want = [db.SCHEMA_VERSION, RAUM_COLS, RAUM_IDX]
    ok(f"Migration 48 legt raum_device an, SCHEMA nicht mehr, 49 die Spalte sperrgrund (Stand {db.SCHEMA_VERSION})",
       db.SCHEMA_VERSION >= 49 and "raum_device" in db.MIGRATIONS[48] and "raum_device (" not in db.SCHEMA
       and "sperrgrund" in db.MIGRATIONS[49])
    ok("raum_device in der Liste fuer das Zurueckspielen (aus MIGRATIONS)", "raum_device" in db._restore_tables())
    try:
        with psycopg.connect(real, autocommit=True) as c:
            for n in names.values():
                c.execute(f'DROP DATABASE IF EXISTS "{n}"')
                c.execute(f'CREATE DATABASE "{n}"')
        out, err = _mig_run(url["neu"])
        ok(f"Frische Datenbank -> Stand {db.SCHEMA_VERSION}, raum_device mit Spalten und Indizes ({out} {err if not out else ''})",
           out is not None and out[:3] == want and out[3] == [], (out, err))
        # Stand 47 ohne Tabelle (87fc576a): aktueller Aufbau ohne raum_device und ohne die Nummern ab 48
        for k in ("ohne", "mit"):
            _mig_run(url[k])
            with psycopg.connect(url[k], autocommit=True) as c:
                c.execute("DROP TABLE raum_device")
                c.execute("DELETE FROM schema_version WHERE v >= 48")
                if k == "mit":          # Stand 47 mit Tabelle (89af3d04), eine offene und eine gesperrte Zeile
                    c.execute(RAUM_47_DDL)
                    c.execute("INSERT INTO raum_device (uid, name, token_hash, prefix, created) VALUES "
                              "('rd-mig', 'Kueche', 'h-rd-mig', 'sgr_x', 1)")
                    c.execute("INSERT INTO raum_device (uid, name, token_hash, prefix, created, gesperrt) VALUES "
                              "('rd-mig', 'Bad', 'h-rd-mig2', 'sgr_y', 2, TRUE)")
                v = c.execute("SELECT max(v) FROM schema_version").fetchone()[0]
                have = c.execute("SELECT to_regclass('public.raum_device') IS NOT NULL").fetchone()[0]
            ok(f"Stand 47 {k} Tabelle nachgebaut ({v}, Tabelle {have})", v == 47 and have == (k == "mit"))
            out, err = _mig_run(url[k])
            ok(f"Stand 47 {k} Tabelle -> {db.SCHEMA_VERSION} ohne Fehler ({out} {err if not out else ''})",
               out is not None and out[:3] == want
               and out[3] == ([["rd-mig", "Kueche", False, ""], ["rd-mig", "Bad", True, "besitzer"]] if k == "mit" else []), (out, err))
        with psycopg.connect(url["mit"], autocommit=True) as c:
            for v in (48, 49, 48, 49):
                c.execute(db.MIGRATIONS[v])
            n = [c.execute("SELECT count(*) FROM schema_version WHERE v = %s", (v,)).fetchone()[0] for v in (48, 49)]
            rows = c.execute("SELECT count(*) FROM raum_device").fetchone()[0]
        ok(f"Migrationen 48/49 beliebig oft ausfuehrbar, je genau einmal eingetragen, Zeilen bleiben ({n}, {rows})", n == [1, 1] and rows == 2)
        # Stand 48 ohne Spalte (nur die Tabelle aus 2976)
        with psycopg.connect(url["mit"], autocommit=True) as c:
            c.execute("ALTER TABLE raum_device DROP COLUMN sperrgrund")
            c.execute("DELETE FROM schema_version WHERE v >= 49")
        out, err = _mig_run(url["mit"])
        ok(f"Stand 48 ohne sperrgrund -> {db.SCHEMA_VERSION}, gesperrte Zeile Grund besitzer ({out} {err if not out else ''})",
           out is not None and out[:3] == want and out[3] == [["rd-mig", "Kueche", False, ""], ["rd-mig", "Bad", True, "besitzer"]], (out, err))
        out, err = _mig_run(url["mit"])
        ok(f"Zweiter Start: nichts mehr zu tun ({out})", out is not None and out[:3] == want, (out, err))
        out, err = _mig_run(url["neu"], "47")
        ok(f"Version mit Stand 47 startet auf der neuen Datenbank nicht (SchemaTooNew) ({out})", out == "SchemaTooNew", (out, err))
    finally:
        with psycopg.connect(real, autocommit=True) as c:
            for n in names.values():
                c.execute(f'DROP DATABASE IF EXISTS "{n}"')


def main():
    cleanup()
    snap = dict(auth.settings(fresh=True).get("raum") or {})
    raum_cfg(enabled=True, groups=[])          # 2975: ohne Freigabe des Admins antwortet jedes Display 403 raum_nicht_erlaubt
    auth.create_user("rd-a", PW, "Raum A")
    auth.create_user("rd-b", PW, "Raum B", groups=["rd-kueche"])
    auth.create_user("rd-adm", PW, "Raum Admin", is_admin=True)
    auth.create_user("rd-w", PW, "Raum Durchlauf")
    from saga import raum
    _, tok = raum.anlegen("rd-w", "Walk")
    try:
        gate_inproc(tok)
        hkd = flows()
        widerruf()
        erlaubt()
        sprache()
        named(tok, ck("rd-w"), hkd)
        walk(tok, ck("rd-w"))
        mfa_strict(tok)
        admin_cfg()
        migration()
    finally:
        cleanup()
        auth.save_setting("raum", snap or dict(auth.DEFAULTS["raum"]), clear=() if snap.get("api_key") else ("api_key",))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
