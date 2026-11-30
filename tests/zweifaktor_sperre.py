"""Strenge 2FA-Sperre als Erlaubnisliste (Bugs-DB 2777): Ein Konto, dem die Richtlinie einen zweiten Faktor vorschreibt
und das noch keinen hat, erreicht nur die Einrichtung, Abmelden/Anmelden und das Noetigste (saga/mfa_gate.py).

- Alle Routen: geht JEDE registrierte Route der App durch (FastAPI app.routes, auch eingebundene Router) - mit Sitzung,
  Geraete-Schluessel (hkd_), App-Schluessel (hk_), API-Token (sga_, auch X-API-Key), OAuth-Zugriffstoken (sgo_) und
  Medien-Token. Nur die Erlaubnisliste kommt durch, alles andere 403 mfa_setup_required. Jede Route traegt die
  Abhaengigkeit; Routen ohne FastAPI-Abhaengigkeit sind genau die bekannten. So faellt jeder kuenftige Endpunkt auf.
- Browser: Weiterleitung zur Einrichtung mit sicherem Ziel (2343), WebSockets (/api/horn/ctl, /api/collab,
  /api/push/stream), Adress-Tricks (//, %xx, Schraegstrich, HEAD, OPTIONS), Umgehungswege aus 2710 (OAuth-Zustimmung,
  /app/handoff, /app/device, App-Schluessel, /app/resume), Admin-Bereich, Richtlinie "niemand"/"Admins", SSO-Konto,
  Einrichtung und sofortige Freigabe danach.
Wegwerf-Konten zs-*, raeumt auf. Umgebung: HK_TEST_BASE, HK_TEST_ADMIN, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, hashlib, hmac, http.client, json, os, re, secrets, socket, struct, sys, time, urllib.parse
from itsdangerous import TimestampSigner
import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
AD = urllib.parse.urlparse(os.environ.get("HK_TEST_ADMIN", "http://127.0.0.1:8098"))
BASE = os.environ["BASE_URL"].rstrip("/")
SECRET = os.environ["SESSION_SECRET"]
S = TimestampSigner(SECRET)
SA = TimestampSigner(hashlib.sha256(("hk-admin|" + SECRET).encode()).hexdigest())
PW = "Sperre-Pass-123"
CODE = "mfa_setup_required"
res = []


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:300]}"))


def ck(u, **extra):
    d = dict({"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}, **extra)
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def req(m, p, headers=None, body=None, base=B):
    """Rohe Anfrage (Pfad unveraendert, keine Normalisierung) -> (status, kopfzeilen, text)."""
    c = http.client.HTTPConnection(base.hostname, base.port, timeout=30)
    h = {"Host": base.netloc, "Accept-Language": "de"}
    h.update(headers or {})
    c.request(m, p, body=body, headers=h)
    r = c.getresponse()
    raw = r.read().decode("utf-8", "replace")
    hd = {k.lower(): v for k, v in r.getheaders()}
    hd["_cookies"] = r.msg.get_all("set-cookie") or []
    c.close()
    return r.status, hd, raw


def jget(raw):
    try:
        return json.loads(raw)
    except ValueError:
        return {}


def api(m, p, who, body=None):
    h = {"X-Saga": "1"}
    h.update(who)
    if body is not None or m in ("POST", "PUT", "PATCH", "DELETE"):
        h["Content-Type"] = "application/json"
        body = json.dumps({} if body is None else body)
    s, hd, raw = req(m, p, h, body)
    return s, jget(raw), hd


def blocked(s, d):
    return s == 403 and isinstance(d, dict) and d.get("code") == CODE and d.get("mfa_setup") is True and "/security" in d.get("url", "")


def settings_wait():
    time.sleep(5.5)          # Einstellungen werden im Server 5 s zwischengespeichert


def policy(v):
    auth.save_setting("mfa", {"require": v, "oidc_mfa": False, "oidc_acr": ""})
    settings_wait()


def cleanup():
    with connect() as c, c:
        for t in ("device_login", "app_token", "api_token", "user_kv", "app_code", "mfa_passkey", "mfa_totp", "mfa_recovery",
                  "mfa_challenge", "note", "notification", "pair_code", "push_sub"):
            try:
                c.execute(f"DELETE FROM {t} WHERE uid LIKE 'zs-%'")
            except Exception as ex:  # noqa: BLE001 - Tabelle fehlt (aeltere DB)
                print("cleanup", t, type(ex).__name__)
        c.execute("DELETE FROM users WHERE username LIKE 'zs-%'")
        c.execute("DELETE FROM login_fail WHERE key LIKE '%zs-%'")
    auth.save_setting("mfa", {"require": "none", "oidc_mfa": False, "oidc_acr": ""})


def tok(prefix):
    return prefix + secrets.token_urlsafe(32)


def keys_for(uid):
    """Wegwerf-Schluessel aller Arten fuer uid direkt in der DB -> {art: klartext}."""
    k = {"hkd": tok("hkd_"), "hk": tok("hk_"), "sga": tok("sga_"), "sgo": tok("sgo_")}
    h = lambda s: hashlib.sha256(s.encode()).hexdigest()  # noqa: E731
    now = time.time()
    with connect() as c, c:
        c.execute("INSERT INTO device_login (uid, uname, name, hash, prefix, created) VALUES (?,?,?,?,?,?)",
                  (uid, uid, "zs-geraet", h(k["hkd"]), k["hkd"][:10], now))
        c.execute("INSERT INTO app_token (uid, name, hash, prefix, created) VALUES (?,?,?,?,?)", (uid, "zs-app", h(k["hk"]), k["hk"][:9], now))
        for art in ("sga", "sgo"):
            c.execute("INSERT INTO api_token (uid, name, hash, prefix, scopes, created) VALUES (?,?,?,?,?,?)",
                      (uid, "zs-" + art, h(k[art]), k[art][:8], json.dumps(["mcp", "read:pages", "write:pages"]), now))
    from saga import chat_files

    class _R:
        session = {"pwc": time.time() + 5, "lo": "x", "did": None}
    k["media"] = chat_files.make_token(_R(), uid, "f" * 32)[0]
    return k


# --- Routen der App ------------------------------------------------------------------------------------------------
def all_routes():
    """Alle Routen wie der Router sie kennt -> [(route, dependencies)] (eingebundene Router aufgeloest)."""
    import app
    from fastapi.routing import _IncludedRouter
    out = []
    for r in app.app.router.routes:
        if isinstance(r, _IncludedRouter):
            for cx in r.effective_route_contexts():
                # WebSocket-Routen: die Abhaengigkeiten haengen an der effektiven Starlette-Route (FastAPI 0.16x)
                deps = list(getattr(cx, "dependencies", []) or []) + list(getattr(getattr(cx, "starlette_route", None), "dependencies", []) or [])
                out.append((cx.original_route, deps))
        else:
            out.append((r, list(getattr(r, "dependencies", []) or [])))
    return out


def fill(path):
    """Pfad-Schablone -> Beispieladresse (Platzhalter passend zum Umwandler)."""
    def one(m):
        conv = m.group(2) or "str"
        return {"int": "1", "float": "1.0", "path": "x1", "uuid": "00000000-0000-4000-8000-000000000001",
                "fedid": "-1"}.get(conv, "1")                       # fedid: Seiten anderer Server (negative ID, saga.fed_pages)
    return re.sub(r"\{(\w+)(?::(\w+))?\}", one, path)


def walk(who_sets):
    from fastapi.routing import APIRoute, APIWebSocketRoute
    from starlette.routing import Mount
    from saga import mfa_gate
    rs = all_routes()
    api_routes = [(r, d) for r, d in rs if isinstance(r, APIRoute)]
    others = sorted(f"{type(r).__name__} {getattr(r, 'path', '?')}" for r, _ in rs if not isinstance(r, APIRoute))
    ok(f"Routen: {len(api_routes)} API-Routen, ausserdem genau die bekannten ohne Sperre ({others})",
       len(api_routes) > 300 and others == ["APIWebSocketRoute /api/horn/ctl", "Mount /static", "Route /_test/{rest:path}"], others)
    nodep = [r.path for r, d in api_routes if not any(getattr(x, "dependency", None) is mfa_gate.gate for x in d)]
    ws = [(r, d) for r, d in rs if isinstance(r, APIWebSocketRoute)]
    nodep += [r.path for r, d in ws if not any(getattr(x, "dependency", None) is mfa_gate.gate for x in d)]
    ok(f"Jede FastAPI-Route (auch WebSocket) traegt die Sperre als Abhaengigkeit ({len(nodep)} ohne)", not nodep, nodep[:10])
    # Erlaubnisliste: jeder Eintrag gehoert zu genau einer Route im erwarteten Modul (kein Tippfehler, keine Doppelung)
    found = {}
    for r, _ in api_routes:
        for m in r.methods:
            key = (m, r.path_format)
            if key in mfa_gate.ALLOW:
                found.setdefault(key, []).append(r.endpoint.__module__)
    bad = {k: v for k, v in found.items() if v != [mfa_gate.ALLOW[k][0]]}
    miss = [k for k in mfa_gate.ALLOW if k not in found]
    ok(f"Erlaubnisliste: {len(mfa_gate.ALLOW)} Eintraege, jeder genau eine Route im erwarteten Modul", not bad and not miss, (bad, miss))
    ok("Keine Mount-Route ausser /static (statische Dateien)", [r.path for r, _ in rs if isinstance(r, Mount)] == ["/static"])
    for name, who in who_sets:
        leak, wrong, n = [], [], 0
        for r, _ in api_routes:
            for m in sorted(r.methods):
                if m == "HEAD":
                    continue
                p = fill(r.path)                 # r.path mit Umwandlern (path_format ohne)
                n += 1
                s, d, _ = api(m, p, who)
                key = (m, r.path_format)
                ent = mfa_gate.ALLOW.get(key)
                if ent and (ent[1] is None or ent[1]({"query_string": b""})):
                    if blocked(s, d):
                        wrong.append(f"{m} {p} {s}")
                elif not blocked(s, d):
                    leak.append(f"{m} {p} -> {s} {str(d)[:80]}")
        ok(f"Alle Routen mit {name}: {n} Anfragen, nur die Erlaubnisliste kommt durch ({len(leak)} durchgelassen)", not leak, leak[:12])
        ok(f"... Erlaubnisliste mit {name} nicht gesperrt ({len(wrong)})", not wrong, wrong[:8])


# --- WebSocket (roh, ohne Bibliothek) ------------------------------------------------------------------------------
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


# --- Ablaeufe ------------------------------------------------------------------------------------------------------
def totp(secret, step):
    hm = hmac.new(secret, struct.pack(">Q", step), hashlib.sha1).digest()
    o = hm[-1] & 15
    return str((struct.unpack(">I", hm[o:o + 4])[0] & 0x7FFFFFFF) % 10 ** 6).zfill(6)


def give_totp(uid):
    from saga import mfa
    info = mfa.totp_begin(uid)
    sec = base64.b32decode(info["secret"].replace(" ", ""))
    mfa.totp_finish(uid, mfa.totp_at(sec, int(time.time() // mfa.TOTP_STEP)))


def flows(kp):
    cp = {"Cookie": "saga=" + ck("zs-plain")}
    nav = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "none", "Accept": "text/html"}

    # Browser: Weiterleitung mit sicherem Ziel
    for path, want in (("/notes?settings=calendar", "/notes?settings=calendar"), ("/chats", "/chats"), ("/", "/"),
                       ("/app/handoff?go=abcdefghijklmnopqrstuvwx", "/app/handoff"),
                       ("/oauth/authorize?r=" + "a" * 24, "/oauth/authorize?r=" + "a" * 24),
                       ("/notes?next=//boese.example/x", "/notes"), ("/saga", "/saga")):
        s, hd, _ = req("GET", path, dict(nav, **cp))
        sc = next((c.split(";")[0].split("=", 1)[1] for c in hd["_cookies"] if c.startswith("saga=")), "")
        try:
            ses = json.loads(base64.b64decode(S.unsign(sc, max_age=3600))) if sc else {}
        except Exception:  # noqa: BLE001
            ses = {}
        ok(f"Browser {path} -> Einrichtung, Ziel {want}", s == 303 and hd.get("location") == "/security" and ses.get("mfa_next") == want
           and ses.get("mfa_setup") == 1, (s, hd.get("location"), ses.get("mfa_next")))
    s, hd, html = req("GET", "/security", dict(nav, Cookie="saga=" + ck("zs-plain", mfa_setup=1, mfa_next="/notes?settings=calendar")))
    ok("Einrichtungsseite erreichbar, Hinweis + Weiter zum Ziel", s == 200 and 'data-need="1"' in html and 'href="/notes?settings=calendar"' in html, s)
    s, hd, _ = req("GET", "/oauth/authorize?client_id=zs-unbekannt&response_type=code", dict(nav, **cp))
    ok(f"OAuth: erster Schritt (Parameter des Clients) ist keine Freigabe und laeuft durch ({s})", s != 303 or hd.get("location") != "/security")
    from saga import mfa_gate
    st = [q for q in (b"r=x", b"%72=x", b"a=1&%72=x", b"r", b"r=x&r=y", b"x=1&r=") if mfa_gate._oauth_start({"query_string": q})]
    ok(f"OAuth: Zustimmung (r=, auch kodiert %72=) zaehlt nie als erster Schritt ({st})", not st and mfa_gate._oauth_start({"query_string": b"client_id=a&R=1"}))
    s, hd, _ = req("POST", "/oauth/authorize", dict(nav, **cp, **{"Content-Type": "application/x-www-form-urlencoded"}), "r=x&action=allow")
    ok(f"OAuth: Zustimmung (Formular) -> Einrichtung, kein Code ({s})", s == 303 and hd.get("location") == "/security", (s, hd.get("location")))

    # Umgehungswege aus 2710 und Apps
    s, d, _ = api("POST", "/app/device", cp, {"device": "zs-neu", "app_key": True})
    ok("2710: /app/device -> 403 mfa_setup_required, kein Schluessel", blocked(s, d) and "device_token" not in d, (s, d))
    s, d, _ = api("POST", "/api/settings/tokens", cp, {"name": "x"})
    ok("2710: App-Schluessel (hk_) -> 403", blocked(s, d) and "token" not in d, (s, d))
    s, d, _ = api("POST", "/api/account/api-tokens", cp, {"name": "x", "scopes": ["read:pages"]})
    ok("API-Token (sga_) anlegen -> 403", blocked(s, d), (s, d))
    s, d, _ = api("POST", "/app/resume", {}, {"device_token": kp["hkd"]})
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM device_login WHERE uid='zs-plain'").fetchone()[0]
    ok("/app/resume mit Geraete-Schluessel -> 403 mfa_setup_required, Geraet bleibt angemeldet", blocked(s, d) and n == 1, (s, d, n))
    s, d, _ = api("POST", "/app/forget", cp, {})
    ok(f"Abmelden in der App (/app/forget) geht ({s})", s == 200 and d.get("ok") is True)
    s, hd, raw = req("POST", "/logout", dict(cp, **{"X-Saga": "1"}))
    ok(f"Abmelden im Web (/logout) geht ({s})", s == 200 and jget(raw).get("ok") is True, raw[:200])
    s, d, _ = api("GET", "/api/events", cp)
    ok("Live-Kanal (SSE /api/events) -> 403", blocked(s, d), (s, d))
    s, d, _ = api("POST", "/mcp", {"Authorization": "Bearer " + kp["sgo"]}, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    ok("MCP mit OAuth-Zugriffstoken (sgo_) -> 403", blocked(s, d), (s, d))
    s, d, _ = api("GET", "/api/v1/me", {"X-API-Key": kp["sga"]})
    ok("API v1 mit X-API-Key -> 403", blocked(s, d), (s, d))
    s, d, _ = api("GET", "/api/chat/files/" + "f" * 32, {"X-Saga-Media-Token": kp["media"]})
    ok("Medien-Token (X-Saga-Media-Token) -> 403", blocked(s, d), (s, d))

    # Adress-Tricks: nie 2xx an der Sperre vorbei
    tricks = [("GET", "//api/notes"), ("GET", "/api/notes/"), ("GET", "/api/%6eotes"), ("GET", "/api/notes%2f"),
              ("GET", "/security/../api/notes"), ("GET", "/security/%2e%2e/api/notes"), ("GET", "/SECURITY"),
              ("GET", "/security/"), ("HEAD", "/api/notes"), ("OPTIONS", "/api/notes"), ("GET", "/api/notes?x=/security"),
              ("GET", "/api/account/security/../../notes"), ("POST", "/api/account/totp/setup/../../../notes")]
    bad = []
    for m, p in tricks:
        s, d, hd = api(m, p, cp)
        if 200 <= s < 300 or (s in (301, 302, 307, 308) and hd.get("location", "").rstrip("/") not in ("/security", BASE + "/security")
                             and not hd.get("location", "").endswith("/api/notes")):
            bad.append(f"{m} {p} -> {s} {hd.get('location', '')}")
    ok(f"Adress-Tricks ({len(tricks)}: //, %xx, /../, Gross, Schraegstrich, HEAD, OPTIONS) kommen nicht vorbei", not bad, bad)

    # WebSockets
    st, code = ws_open("/api/horn/ctl", {"Cookie": cp["Cookie"]})
    ok(f"WebSocket /api/horn/ctl (Route) mit Sitzung -> vor dem Aufbau abgelehnt ({st}, {code})", st == 403 or code == 4430, (st, code))
    auth.save_setting("notes", {**(auth.settings(fresh=True).get("notes") or {}), "live": True}); settings_wait()
    st, code = ws_open("/api/collab", {"Cookie": cp["Cookie"], "Origin": BASE})
    ok(f"WebSocket /api/collab mit Sitzung -> 4430 ({st}, {code})", st == 101 and code == 4430, (st, code))
    st, code = ws_open("/api/collab", {"Authorization": "Bearer " + kp["hkd"]})
    ok(f"WebSocket /api/collab mit hkd_ -> 4430 ({st}, {code})", st == 101 and code == 4430, (st, code))
    st, code = ws_open("/api/push/stream", {"Authorization": "Bearer " + kp["hkd"]})
    ok(f"WebSocket /api/push/stream mit hkd_ -> 4430 ({st}, {code})", st == 101 and code == 4430, (st, code))

    # Admin-Bereich: bestehende Admin-Sitzung ohne Faktor -> Einrichtung dort
    acook = {"Cookie": "hk_admin=" + SA.sign(base64.b64encode(json.dumps({"aid": "zs-adm", "ep": time.time() + 5}).encode())).decode()}
    s, hd, _ = req("GET", "/users", acook, base=AD)
    nc = next((c.split(";")[0] for c in hd["_cookies"] if c.startswith("hk_admin=")), "")
    s2, hd2, _ = req("GET", "/login", {"Cookie": nc}, base=AD) if nc else (0, {}, "")
    s3, _, html3 = req("GET", "/login/2fa/setup", {"Cookie": nc}, base=AD) if nc else (0, {}, "")
    ok(f"Admin-Bereich: alte Admin-Sitzung ohne Faktor -> Anmeldung -> Einrichtung ({s} {hd.get('location')}, {s2} {hd2.get('location')}, {s3})",
       s == 303 and hd.get("location") == "/login" and s2 == 303 and hd2.get("location") == "/login/2fa/setup" and s3 == 200
       and "data:image/svg+xml" in html3)
    s, hd, _ = req("GET", "/users", {"Cookie": nc}, base=AD)
    ok("... der Einrichtungs-Schritt ist keine Admin-Sitzung", s == 303 and hd.get("location") == "/login")

    # SSO-Konto: Faktor regelt der Anbieter - nie gesperrt
    s, d, _ = api("GET", "/api/notes", {"Cookie": "saga=" + ck("zs-sso")})
    ok(f"SSO-Konto bei 'alle' -> nicht gesperrt ({s})", s == 200, (s, d))

    # Einrichtung ueber die Erlaubnisliste, danach sofort frei
    fresh = {"Cookie": "saga=" + ck("zs-plain", login_at=int(time.time()))}
    s, d, _ = api("GET", "/api/account/security", fresh)
    ok("Stand der Einrichtung lesbar (required, nicht enabled)", s == 200 and d.get("required") is True and d.get("enabled") is False, (s, d))
    s, d, _ = api("POST", "/api/account/totp/setup", fresh)
    sec = base64.b32decode(d.get("secret", "").replace(" ", "")) if s == 200 else b""
    ok("Authenticator-App einrichten: Geheimnis + QR", s == 200 and len(sec) == 20, (s, d))
    from saga import mfa
    s, d, _ = api("POST", "/api/account/totp/confirm", fresh, {"code": totp(sec, int(time.time() // mfa.TOTP_STEP))})
    ok("... bestaetigen -> Wiederherstellungscodes", s == 200 and len(d.get("recovery") or []) == 10, (s, d))
    s, d, _ = api("GET", "/api/notes", cp)
    s2, d2, _ = api("GET", "/api/account", {"Authorization": "Bearer " + kp["hk"]})
    s3, d3, _ = api("POST", "/app/resume", {}, {"device_token": kp["hkd"]})
    ok(f"Danach sofort frei: Sitzung, hk_, /app/resume ({s}, {s2}, {s3})", s == 200 and not blocked(s2, d2) and s3 == 200, (s, s2, d2, s3))
    st, code = ws_open("/api/collab", {"Cookie": cp["Cookie"], "Origin": BASE})
    ok(f"... /api/collab ohne 4430 ({st}, {code})", st == 101 and code != 4430, (st, code))


def main():
    cleanup()
    auth.create_user("zs-plain", PW, "Sperre ohne Faktor")
    auth.create_user("zs-adm", PW, "Sperre Admin", is_admin=True)
    auth.create_user("zs-ok", PW, "Sperre mit Faktor")
    auth.create_user("zs-sso", None, "Sperre SSO", source="oidc")
    give_totp("zs-ok")
    kp, ka, ko = keys_for("zs-plain"), keys_for("zs-adm"), keys_for("zs-ok")
    snap_notes = dict(auth.settings(fresh=True).get("notes") or {})
    try:
        # Standard "niemand": nichts gesperrt
        policy("none")
        s, d, _ = api("GET", "/api/notes", {"Cookie": "saga=" + ck("zs-plain")})
        ok(f"Richtlinie niemand: Konto ohne Faktor wie bisher ({s})", s == 200)
        # "nur Admins"
        policy("admins")
        s, d, _ = api("GET", "/api/notes", {"Cookie": "saga=" + ck("zs-plain")})
        s2, d2, _ = api("GET", "/api/notes", {"Cookie": "saga=" + ck("zs-adm")})
        s3, d3, _ = api("GET", "/api/notes", {"Authorization": "Bearer " + ka["hkd"]})
        ok(f"Admins: Nicht-Admin frei ({s}), Admin ohne Faktor gesperrt (Sitzung {s2}, hkd_ {s3})", s == 200 and blocked(s2, d2) and blocked(s3, d3))
        # "alle"
        policy("all")
        s, d, _ = api("GET", "/api/notes", {"Cookie": "saga=" + ck("zs-ok")})
        s2, d2, _ = api("GET", "/api/notes", {"Authorization": "Bearer " + ko["hkd"]})
        s3, d3, _ = api("GET", "/api/account", {"Authorization": "Bearer " + ko["hk"]})
        ok(f"Alle: Konto mit Faktor frei (Sitzung {s}, hkd_ {s2}, hk_ {s3})", s == 200 and not blocked(s2, d2) and not blocked(s3, d3), (d, d2, d3))
        s, d, _ = api("GET", "/api/notes", {"Cookie": "saga=" + ck("zs-plain", pwc=0)})
        ok(f"Alle: ungueltige alte Sitzung (Passwort seitdem geaendert) -> wie abgemeldet, nicht 'Einrichtung' ({s})", s == 401 or not blocked(s, d))
        walk([("Sitzung", {"Cookie": "saga=" + ck("zs-plain")}), ("hkd_", {"Authorization": "Bearer " + kp["hkd"]}),
              ("hk_", {"Authorization": "Bearer " + kp["hk"]}), ("sga_", {"Authorization": "Bearer " + kp["sga"]}),
              ("X-API-Key sga_", {"X-API-Key": kp["sga"]}), ("sgo_", {"Authorization": "Bearer " + kp["sgo"]}),
              ("Admin-Sitzung", {"Cookie": "saga=" + ck("zs-adm")})])
        flows(kp)
    finally:
        auth.save_setting("notes", snap_notes)
        cleanup()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nZWEIFAKTOR-SPERRE {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
