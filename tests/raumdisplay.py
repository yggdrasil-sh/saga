"""Raumdisplay (Bugs-DB 2956): Geraetetyp mit sgr_-Token und zentraler 403-Sperre (saga/raum.py).

- Routen-Durchlauf wie tests/zweifaktor_sperre.py: JEDE registrierte Route (FastAPI app.routes, eingebundene Router
  aufgeloest) mit einem gueltigen sgr_-Token - als Bearer, X-API-Key, X-Saga-Token, ?access_token=, Sitzung + Bearer,
  Authorization ohne Schema - antwortet 403 raum_scope, ausser den Raum-Routen unter /api/raum/v1/. Ausdruecklich benannt:
  Gedaechtnis (REST /api/v1/memory/* und MCP tools/call recall/remember), /mcp, Seiten lesen, Chats, /api/ai/ask,
  /api/ai/transcribe, /api/settings/*, /api/v1/*, /app/resume; Routen, die sonst Bearer-Tokens annehmen (Live-Kanal,
  /api/push/stream, /api/collab, Profilbilder, Auftraege der Kollegin); WebSockets, /static, unbekannte Pfade,
  Adress-Tricks, Admin-Bereich.
- Zweite Linie (im Prozess): jede Route traegt raum.gate; die Abhaengigkeit sperrt sgr_ an jeder Nicht-Raum-Route.
- Positivfall POST /api/raum/v1/hallo, gesperrt -> 403 raum_gesperrt, entkoppelt -> 401, Besitzerkonto gesperrt oder
  geloescht -> 401, strenge 2FA-Sperre -> 403 mfa_setup_required, Einstellungen des Besitzers (fremdes Display 404),
  Hooks (on_forget), darf_koppeln, Admin-Einstellung "raum" (Schluessel verschluesselt, nie in der Seite).
- Migration 48 (Bugs-DB 2976, Wegwerf-Datenbanken, nur init_schema in eigenem Prozess, Sandbox an): frische Datenbank,
  Stand 47 ohne Tabelle (87fc576a), Stand 47 mit Tabelle (89af3d04, Zeile bleibt) -> aktueller Stand mit Tabelle und
  Index; Migration beliebig oft ausfuehrbar; eine Version mit Stand 47 startet auf der neuen Datenbank nicht
  (SchemaTooNew); raum_device steht in der Liste fuer das Zurueckspielen.
Wegwerf-Konten rd-*, raeumt auf. Umgebung: HK_TEST_BASE, HK_TEST_ADMIN, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import asyncio, base64, hashlib, http.client, json, os, re, secrets, socket, struct, subprocess, sys, time, urllib.parse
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
        return c.execute("SELECT name, raum, last_seen, app_version, gesperrt FROM raum_device WHERE id=?", (did,)).fetchone()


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
    ok(f"hallo mit Sitzung des Besitzers (ohne sgr_) -> 401 raum_ungueltig ({s})", s == 401 and d.get("code") == "raum_ungueltig", d)
    s, d, _ = api("POST", "/api/raum/v1/hallo", {})
    ok(f"hallo ohne alles -> 401 ({s})", s == 401 and d.get("code") == "raum_ungueltig", d)
    s, d, _ = api("POST", "/api/raum/v1/hallo", {"X-API-Key": tok})
    ok(f"hallo mit sgr_ nur als X-API-Key -> 401 (nur Bearer zaehlt) ({s})", s == 401, d)
    s, d, _ = hallo("sgr_" + secrets.token_urlsafe(32))
    ok(f"hallo mit unbekanntem sgr_ -> 401 ({s})", s == 401 and d.get("code") == "raum_ungueltig", d)
    with connect() as c:
        hkd = "hkd_" + secrets.token_urlsafe(32)
        c.execute("INSERT INTO device_login (uid, uname, name, hash, prefix, created) VALUES (?,?,?,?,?,?)",
                  ("rd-a", "rd-a", "rd-geraet", hashlib.sha256(hkd.encode()).hexdigest(), hkd[:10], time.time()))
    s, d, _ = hallo(hkd)
    ok(f"hallo mit hkd_ des Besitzers -> 401 (kein Raumdisplay) ({s})", s == 401, d)
    # Einstellungen des Besitzers
    s, d, raw = api("GET", "/api/settings/raum", {"Cookie": "saga=" + ca})
    ds = d.get("displays") or []
    ok(f"GET /api/settings/raum: eigene Displays ohne token_hash/uid ({[x.get('name') for x in ds]})",
       s == 200 and [x["id"] for x in ds] == [did] and all("token_hash" not in x and "uid" not in x for x in ds)
       and tok not in raw and hashlib.sha256(tok.encode()).hexdigest() not in raw and ds[0]["prefix"] == tok[:10]
       and ds[0]["gesperrt"] is False and ds[0]["app_version"] == "1.2.3-test" and d.get("darf_koppeln") is False, d)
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
    ok(f"PATCH leerer Name -> 400 ({s})", s == 400, d)
    s, d, _ = hallo(tok)
    ok(f"hallo zeigt neuen Namen ({d.get('name')}, {d.get('raum')})", s == 200 and d.get("name") == "Kueche Nord" and d.get("raum") == "OG", d)
    # Sperren / Entsperren
    s, d, _ = api("POST", f"/api/settings/raum/{did}/sperren", {"Cookie": "saga=" + ca})
    ok(f"Sperren -> 200 ({s})", s == 200 and d.get("ok") is True, d)
    s, d, _ = hallo(tok)
    ok(f"Gesperrt: hallo -> 403 raum_gesperrt ({s}, {d.get('code')})", s == 403 and d.get("code") == "raum_gesperrt", d)
    s, d, _ = api("GET", "/api/notes", bearer(tok))
    ok(f"Gesperrt: ausserhalb weiter 403 raum_scope ({s})", scoped(s, d), d)
    s, d, _ = api("GET", "/api/settings/raum", {"Cookie": "saga=" + ca})
    ok("Einstellungen zeigen gesperrt", s == 200 and d["displays"][0]["gesperrt"] is True, d)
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
    ok(f"Entkoppeln -> 200, danach hallo 401 raum_ungueltig ({s}, {s2})", s == 200 and s2 == 401 and d2.get("code") == "raum_ungueltig", (d, d2))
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
    ok(f"... hallo danach 401 ({s})", s == 401, d)
    # Besitzerkonto gesperrt bzw. ohne Konto (frisches Konto, der Server hat es noch nie zwischengespeichert)
    auth.create_user("rd-gesp", PW, "Raum Gesperrt")
    _, tok4 = raum.anlegen("rd-gesp", "Wohnzimmer")
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=1 WHERE username='rd-gesp'")
    s, d, _ = hallo(tok4)
    ok(f"Besitzerkonto gesperrt -> 401 raum_ungueltig ({s})", s == 401 and d.get("code") == "raum_ungueltig", d)
    _, tok5 = raum.anlegen("rd-niemand", "Dachboden")
    s, d, _ = hallo(tok5)
    ok(f"Besitzerkonto gibt es nicht -> 401 ({s})", s == 401 and d.get("code") == "raum_ungueltig", d)
    return hkd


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
    ok("Standard 'raum': aus, alle Gruppen, claude-haiku-5-5, 200/Tag, keine Monatsgrenze, Schluessel geheim",
       auth.DEFAULTS["raum"] == {"enabled": False, "groups": [], "model": "claude-haiku-5-5", "api_key": "", "quota_day": 200,
                                 "quota_month_tokens": 0} and ("raum", "api_key") in auth.SECRET_FIELDS)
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
                                       "api_key": "rd-geheimer-test-schluessel", "quota_day": "150", "quota_month_tokens": "500000"})
        s, hd, _ = req("POST", "/settings/ai/raum", {"Cookie": acook, "Content-Type": "application/x-www-form-urlencoded"}, form, base=AD)
        cur = auth.settings(fresh=True)["raum"]
        ok(f"Admin speichert 'raum' ({s}, {hd.get('location')})", s == 303 and cur["enabled"] is True and cur["groups"] == ["rd-kueche", "rd-flur"]
           and cur["quota_day"] == 150 and cur["quota_month_tokens"] == 500000 and cur["api_key"] == "rd-geheimer-test-schluessel", cur)
        with connect() as c:
            rawv = c.execute("SELECT v FROM setting WHERE k='raum'").fetchone()[0]
        ok("... Schluessel in der DB verschluesselt", "rd-geheimer-test-schluessel" not in rawv and '"enc:' in rawv)
        s, _, html = req("GET", "/settings/ai", {"Cookie": acook}, base=AD)
        ok("... Schluessel nie in der Seite, nur 'gespeichert'", s == 200 and "rd-geheimer-test-schluessel" not in html and "gespeichert ✓" in html)
        form = urllib.parse.urlencode({"csrf": csrf, "enabled": "1", "groups": "", "model": "", "api_key": "", "quota_day": "", "quota_month_tokens": "x"})
        req("POST", "/settings/ai/raum", {"Cookie": acook, "Content-Type": "application/x-www-form-urlencoded"}, form, base=AD)
        cur = auth.settings(fresh=True)["raum"]
        ok(f"... leeres Schluesselfeld behaelt, leere Zahlen behalten, leeres Modell = Standard ({cur['quota_day']}, {cur['model']})",
           cur["api_key"] == "rd-geheimer-test-schluessel" and cur["quota_day"] == 150 and cur["quota_month_tokens"] == 500000
           and cur["model"] == "claude-haiku-5-5" and cur["groups"] == [], cur)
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
RAUM_COLS = ["id", "uid", "name", "raum", "pubkey", "token_hash", "prefix", "created", "last_seen", "app_version", "gesperrt",
             "einstellungen"]
RAUM_IDX = ["raum_device_pkey", "raum_device_token_hash_key", "raum_device_uid"]
_MIG_CODE = """import json, sys, db
if len(sys.argv) > 1:
    db.SCHEMA_VERSION = int(sys.argv[1])          # aeltere Version vortaeuschen (nur fuer SchemaTooNew)
try:
    db.init_schema()
except db.SchemaTooNew:
    print(json.dumps("SchemaTooNew")); sys.exit(0)
c = db.psycopg.connect(db.DATABASE_URL)
cols = [r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' "
                                "AND table_name='raum_device' ORDER BY ordinal_position")]
idx = sorted(r[0] for r in c.execute("SELECT indexname FROM pg_indexes WHERE schemaname='public' AND tablename='raum_device'"))
rows = [list(r) for r in c.execute("SELECT uid, name FROM raum_device ORDER BY id")] if cols else None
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
    ok(f"Migration 48 legt raum_device an, SCHEMA nicht mehr (Stand {db.SCHEMA_VERSION})",
       db.SCHEMA_VERSION >= 48 and "raum_device" in db.MIGRATIONS[48] and "raum_device (" not in db.SCHEMA)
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
                if k == "mit":          # Stand 47 mit Tabelle (89af3d04) und einer Zeile
                    c.execute(RAUM_47_DDL)
                    c.execute("INSERT INTO raum_device (uid, name, token_hash, prefix, created) VALUES "
                              "('rd-mig', 'Kueche', 'h-rd-mig', 'sgr_x', 1)")
                v = c.execute("SELECT max(v) FROM schema_version").fetchone()[0]
                have = c.execute("SELECT to_regclass('public.raum_device') IS NOT NULL").fetchone()[0]
            ok(f"Stand 47 {k} Tabelle nachgebaut ({v}, Tabelle {have})", v == 47 and have == (k == "mit"))
            out, err = _mig_run(url[k])
            ok(f"Stand 47 {k} Tabelle -> {db.SCHEMA_VERSION} ohne Fehler ({out} {err if not out else ''})",
               out is not None and out[:3] == want and out[3] == ([["rd-mig", "Kueche"]] if k == "mit" else []), (out, err))
        with psycopg.connect(url["mit"], autocommit=True) as c:
            c.execute(db.MIGRATIONS[48])
            c.execute(db.MIGRATIONS[48])
            n = c.execute("SELECT count(*) FROM schema_version WHERE v = 48").fetchone()[0]
            rows = c.execute("SELECT count(*) FROM raum_device").fetchone()[0]
        ok(f"Migration 48 beliebig oft ausfuehrbar, genau einmal eingetragen, Zeile bleibt ({n}, {rows})", n == 1 and rows == 1)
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
    auth.create_user("rd-a", PW, "Raum A")
    auth.create_user("rd-b", PW, "Raum B", groups=["rd-kueche"])
    auth.create_user("rd-adm", PW, "Raum Admin", is_admin=True)
    auth.create_user("rd-w", PW, "Raum Durchlauf")
    from saga import raum
    _, tok = raum.anlegen("rd-w", "Walk")
    try:
        gate_inproc(tok)
        hkd = flows()
        named(tok, ck("rd-w"), hkd)
        walk(tok, ck("rd-w"))
        mfa_strict(tok)
        admin_cfg()
        migration()
    finally:
        cleanup()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
