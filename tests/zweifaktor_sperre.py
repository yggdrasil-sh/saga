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
- Server-Schalter mfa_strict (Entscheidung 30.11. abends, Standard AUS): erst AUS - dann gilt nichts davon (alle
  GET-Routen offen, /app/resume, WebSockets, Admin-Sitzung, Antworten ohne code, kein mfagate1), dann AN.
- Schon offene Verbindungen beim Einschalten (Schalter an, Richtlinie verschaerft, Faktor zurueckgesetzt): Live-Kanal
  bye mfa, /api/collab 4430, laufender Anruf endet (gone).
- Hintergrund (Bugs-DB 2787): Webhook-Zustellung zurueckgehalten (nicht verworfen), Push an alte Abos verworfen ohne
  Versand, Auftrag der Kollegin ruht ohne Fehlversuch - nach der Einrichtung geht es weiter. 2794: zurueckgehaltene
  Webhooks verfallen nach 7 Tagen (dropped mfa_hold_expired), je Hook hoechstens N (aelteste: mfa_hold_overflow).
Wegwerf-Konten zs-*, raeumt auf. Umgebung: HK_TEST_BASE, HK_TEST_ADMIN, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, hashlib, hmac, http.client, json, os, re, secrets, socket, struct, sys, threading, time, urllib.parse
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
KP = {}


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:300]}"))


def ck(u, **extra):
    d = dict({"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}, **extra)
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def req(m, p, headers=None, body=None, base=B, timeout=30):
    """Rohe Anfrage (Pfad unveraendert, keine Normalisierung) -> (status, kopfzeilen, text)."""
    c = http.client.HTTPConnection(base.hostname, base.port, timeout=timeout)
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


def strict(on):
    auth.save_setting("mfa_strict", bool(on))
    settings_wait()


def cleanup():
    with connect() as c, c:
        for t in ("device_login", "app_token", "api_token", "user_kv", "app_code", "mfa_passkey", "mfa_totp", "mfa_recovery",
                  "mfa_challenge", "note", "notification", "pair_code", "push_queue", "push_sub", "webhook", "job"):
            try:
                c.execute(f"DELETE FROM {t} WHERE uid LIKE 'zs-%'")
            except Exception as ex:  # noqa: BLE001 - Tabelle fehlt (aeltere DB)
                print("cleanup", t, type(ex).__name__)
        c.execute("DELETE FROM chat WHERE dm_key LIKE 'zs-%'")
        c.execute("DELETE FROM raum_device WHERE uid LIKE 'zs-%'")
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


def walk_off(who_sets):
    """Schalter AUS: keine GET-Route (ohne /logout) ist gesperrt, keine Antwort traegt den Code (wie vor 2777). Nur GET -
    andere Methoden wirken ohne Sperre wirklich (Loeschen, Abmelden ...). Ausgang offen (Stream) = nicht gesperrt."""
    from fastapi.routing import APIRoute
    rs = [r for r, _ in all_routes() if isinstance(r, APIRoute) and "GET" in r.methods and r.path not in ("/logout", "/api/events")]
    for name, who in who_sets:
        bad, n = [], 0
        for r in rs:
            p = fill(r.path)
            n += 1
            try:
                st, hd, raw = req("GET", p, dict({"X-Saga": "1"}, **who), timeout=5)
            except (socket.timeout, TimeoutError, OSError):
                continue                           # Stream o. ae. - offen, also nicht gesperrt
            d = jget(raw)
            if blocked(st, d) or (isinstance(d, dict) and d.get("code") == CODE) or (st == 303 and hd.get("location") == "/security"):
                bad.append(f"GET {p} -> {st}")
        ok(f"AUS: alle {n} GET-Routen mit {name} ohne Sperre ({len(bad)} gesperrt)", not bad, bad[:10])


def raum_trennen():
    """Bugs-DB 2991: Ein Raumdisplay darf sich bei strenger Sperre selbst trennen (nur POST /api/raum/v1/entkoppeln mit sgr_),
    alle anderen Raum-Routen bleiben gesperrt, Abwandlungen der Adresse bekommen die Ausnahme nicht."""
    from saga import raum
    from fastapi.routing import APIRoute
    # Hooks laufen im Server-Prozess - ihr Feuern prueft raumdisplay_koppeln.py; hier die Wirkung in der Datenbank
    def gone(did):
        with connect() as c:
            return c.execute("SELECT COUNT(*) FROM raum_device WHERE id=?", (did,)).fetchone()[0] == 0

    def tr(tok, m="POST", p="/api/raum/v1/entkoppeln", extra=None):
        return req(m, p, dict({"Authorization": "Bearer " + tok}, **(extra or {})), "{}" if m in ("POST", "PUT", "PATCH") else None)

    did, tok = raum.anlegen("zs-plain", "Sperre-Raum")
    # alle anderen Raum-Routen mit sgr_: gesperrt
    routes = [r for r, _ in all_routes() if isinstance(r, APIRoute) and r.path.startswith("/api/raum/v1/") and r.path != "/api/raum/v1/entkoppeln"]
    leak = []
    for r in routes:
        for m in sorted(r.methods - {"HEAD"}):
            st, hd, raw = tr(tok, m, r.path)
            if not blocked(st, jget(raw)):
                leak.append(f"{m} {r.path} {st}")
    ok(f"2991: alle {len(routes)} anderen Raum-Routen mit sgr_ bei strenger Sperre gesperrt ({len(leak)} offen)", routes and not leak, leak)
    # Abwandlungen der Route: je Variante ein frisches Display. Geprueft wird die Route, die der Router waehlt (nicht die
    # rohe Adresse): was der Server zur selben Route aufloest (%2F, %6e = dekodiert), ist genau diese Route und darf trennen;
    # alles andere (Schraegstrich am Ende, //, ., Gross/Klein, andere Methode, anderes Token) darf es nicht.
    bad = []
    same = ("%2f im Pfad", "Prozent-kodiert")
    for name, m, p, extra in (("Schraegstrich am Ende", "POST", "/api/raum/v1/entkoppeln/", None),
                              ("Grossbuchstaben", "POST", "/api/RAUM/v1/entkoppeln", None),
                              ("%2F am Ende", "POST", "/api/raum/v1/entkoppeln%2F", None),
                              ("%2f im Pfad", "POST", "/api/raum%2Fv1/entkoppeln", None),
                              ("doppelter Schraegstrich", "POST", "/api/raum/v1//entkoppeln", None),
                              ("doppelter Schraegstrich vorn", "POST", "//api/raum/v1/entkoppeln", None),
                              ("Punkt-Segment", "POST", "/api/raum/v1/./entkoppeln", None),
                              ("Prozent-kodiert", "POST", "/api/raum/v1/entkoppel%6e", None),
                              ("Semikolon", "POST", "/api/raum/v1/entkoppeln;x=1", None),
                              ("GET", "GET", "/api/raum/v1/entkoppeln", None), ("HEAD", "HEAD", "/api/raum/v1/entkoppeln", None),
                              ("PUT", "PUT", "/api/raum/v1/entkoppeln", None), ("DELETE", "DELETE", "/api/raum/v1/entkoppeln", None),
                              ("OPTIONS", "OPTIONS", "/api/raum/v1/entkoppeln", None),
                              ("ohne sgr_ (hkd_)", "POST", "/api/raum/v1/entkoppeln", "hkd"),
                              ("Sitzung statt Token", "POST", "/api/raum/v1/entkoppeln", "ses")):
        vd, vt = raum.anlegen("zs-plain", "Sperre-Variante")
        if extra == "hkd":
            st, hd, raw = req("POST", p, {"Authorization": "Bearer " + KP["hkd"], "Content-Type": "application/json"}, "{}")
        elif extra == "ses":
            st, hd, raw = req("POST", p, {"Cookie": "saga=" + ck("zs-plain"), "X-Saga": "1", "Content-Type": "application/json"}, "{}")
        else:
            st, hd, raw = tr(vt, m, p)
        weg = gone(vd)
        if name in same:
            if not (st == 200 and weg):
                bad.append(f"{name}: {m} {p} {st} (soll dieselbe Route sein)")
        elif st == 200 or weg:
            bad.append(f"{name}: {m} {p} {st} geloescht={weg}")
        if not weg:
            raum.entkoppeln("zs-plain", vd)
    ok(f"2991: Abwandlungen (Pfad, Methode, Kennung) bekommen die Ausnahme nicht, Display bleibt ({len(bad)} Abweichungen)", not bad, bad)
    # Selbst-Trennen geht (Query = dieselbe Route, ist erlaubt)
    st, hd, raw = tr(tok, "POST", "/api/raum/v1/entkoppeln?x=1")
    ok(f"2991: POST /api/raum/v1/entkoppeln mit sgr_ ohne zweiten Faktor -> 200, Eintrag weg ({st})", st == 200 and jget(raw) == {"ok": True} and gone(did), raw)
    st, hd, raw = tr(tok)
    ok(f"... nochmal: Token weg -> 401 raum_entkoppelt, nicht gesperrt ({st})", st == 401 and jget(raw).get("code") == "raum_entkoppelt", raw)
    # Pruefung 2991: sgr_ zusammen mit der Sitzung des gesperrten Kontos passiert die Sperre - geloescht wird nur das
    # Display dieses Tokens, die Sitzung bleibt unberuehrt (kein Set-Cookie) und weiter gesperrt
    da, ta = raum.anlegen("zs-plain", "Sperre-Ses-A")
    db_, tb = raum.anlegen("zs-plain", "Sperre-Ses-B")
    ses = {"Cookie": "saga=" + ck("zs-plain"), "X-Saga": "1"}
    st, hd, raw = tr(ta, extra=ses)

    def ses_of(cookies):
        """Inhalt der zurueckgesetzten Sitzung (SessionMiddleware signiert sie bei jeder Antwort neu) oder None."""
        for v in cookies:
            if v.startswith("saga="):
                return json.loads(base64.b64decode(S.unsign(v[5:].split(";")[0])))
        return None
    sd = ses_of(hd["_cookies"])
    ok(f"2991: sgr_ + gesperrte Sitzung -> 200, nur dieses Display weg, Sitzung unveraendert ({st})", st == 200 and gone(da)
       and not gone(db_) and (sd is None or (sd.get("uid") == "zs-plain" and not {"mfa_setup", "mfa_next"} & set(sd))),
       (raw, sd))
    st, hd, raw = tr("sgr_" + secrets.token_urlsafe(32), extra=ses)
    ok(f"... unbekanntes sgr_ + gesperrte Sitzung -> 401 raum_entkoppelt, anderes Display bleibt ({st})", st == 401
       and jget(raw).get("code") == "raum_entkoppelt" and not gone(db_), raw)
    st, hd, raw = req("GET", "/api/raum/v1/zustand", dict(ses, Authorization="Bearer " + tb))
    ok(f"... andere Raum-Route mit sgr_ + gesperrter Sitzung weiter gesperrt ({st})", blocked(st, jget(raw)), raw)
    raum.entkoppeln("zs-plain", db_)
    # gesperrtes Display, gesperrtes Konto, Admin-Schalter aus: trotzdem
    did2, tok2 = raum.anlegen("zs-plain", "Sperre-Raum2")
    raum.sperren("zs-plain", did2, True)
    st, hd, raw = tr(tok2)
    ok(f"2991: gesperrtes Display kann sich trennen ({st})", st == 200 and gone(did2), raw)
    did3, tok3 = raum.anlegen("zs-plain", "Sperre-Raum3")
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=1 WHERE username='zs-plain'")
    time.sleep(0.2)
    st, hd, raw = tr(tok3)
    ok(f"2991: Konto gesperrt: Display kann sich trennen ({st})", st == 200 and gone(did3), raw)
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=0 WHERE username='zs-plain'")
    did4, tok4 = raum.anlegen("zs-plain", "Sperre-Raum4")
    cur = dict(auth.settings(fresh=True).get("raum") or auth.DEFAULTS["raum"])
    snap = dict(cur)
    try:
        cur["api_key"] = ""
        auth.save_setting("raum", dict(cur, enabled=False))
        settings_wait()
        st, hd, raw = tr(tok4)
        ok(f"2991: Admin-Schalter aus: Display kann sich trennen ({st})", st == 200 and gone(did4), raw)
    finally:
        snap["api_key"] = ""
        auth.save_setting("raum", snap)
        settings_wait()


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


# --- Schon offene Verbindungen -------------------------------------------------------------------------------------
class Sse:
    """GET /api/events im Hintergrund lesen (roh) -> .hello, .bye (Daten des bye-Ereignisses) bzw. .status."""

    def __init__(self, cookie):
        self.hello, self.bye, self.status, self.err = False, None, None, None
        self.sk = socket.create_connection((B.hostname, B.port), timeout=90)
        self.sk.sendall((f"GET /api/events HTTP/1.1\r\nHost: {B.netloc}\r\nCookie: {cookie}\r\nAccept: text/event-stream\r\n\r\n").encode())
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        buf, ev = b"", None
        try:
            while True:
                x = self.sk.recv(4096)
                if not x:
                    return
                buf += x
                if self.status is None and b"\r\n" in buf:
                    try:
                        self.status = int(buf.split(b" ", 2)[1])
                    except (IndexError, ValueError):
                        self.status = 0
                while b"\n" in buf:
                    line, _, buf = buf.partition(b"\n")
                    line = line.strip().decode("utf-8", "replace")
                    if line.startswith("event:"):
                        ev = line[6:].strip()
                        self.hello = self.hello or ev == "hello"
                    elif line.startswith("data:") and ev == "bye":
                        self.bye = jget(line[5:].strip()) or {"raw": line}
                        return
        except OSError as ex:
            self.err = type(ex).__name__

    def wait(self, what, secs):
        end = time.time() + secs
        while time.time() < end and not getattr(self, what):
            time.sleep(0.25)
        return getattr(self, what)

    def close(self):
        try:
            self.sk.close()
        except OSError:
            pass


class Ws:
    """WebSocket im Hintergrund offen halten -> .code (Schliesscode des Servers) bzw. .status (HTTP beim Aufbau)."""

    def __init__(self, path, headers):
        self.status, self.code = None, None
        self.sk = socket.create_connection((B.hostname, B.port), timeout=90)
        key = base64.b64encode(os.urandom(16)).decode()
        lines = [f"GET {path} HTTP/1.1", f"Host: {B.netloc}", "Upgrade: websocket", "Connection: Upgrade",
                 f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"] + [f"{k}: {v}" for k, v in headers.items()]
        self.sk.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        buf = b""
        try:
            while b"\r\n\r\n" not in buf:
                x = self.sk.recv(4096)
                if not x:
                    return
                buf += x
            head, _, buf = buf.partition(b"\r\n\r\n")
            self.status = int(head.split(b" ", 2)[1])
            while True:                            # Rahmen des Servers (unmaskiert) lesen, bis Close kommt
                while len(buf) < 2:
                    x = self.sk.recv(4096)
                    if not x:
                        return
                    buf += x
                op, ln, off = buf[0] & 0x0F, buf[1] & 0x7F, 2
                if ln == 126:
                    ln, off = None, 4
                elif ln == 127:
                    ln, off = None, 10
                while len(buf) < off:
                    buf += self.sk.recv(4096)
                if ln is None:
                    ln = int.from_bytes(buf[2:off], "big")
                while len(buf) < off + ln:
                    x = self.sk.recv(65536)
                    if not x:
                        return
                    buf += x
                pl, buf = buf[off:off + ln], buf[off + ln:]
                if op == 8:
                    self.code = struct.unpack(">H", pl[:2])[0] if len(pl) >= 2 else 1005
                    return
        except (OSError, ValueError, IndexError):
            return

    def wait(self, secs):
        end = time.time() + secs
        while time.time() < end and self.code is None:
            time.sleep(0.25)
        return self.code

    def close(self):
        try:
            self.sk.close()
        except OSError:
            pass


def fake_call(a, b):
    """Laufender 1:1-Anruf a -> b direkt in der DB (der Takt des Servers entscheidet) -> call_id."""
    cid, now = secrets.token_hex(16), time.time()
    with connect() as c, c:
        ch = c.execute("INSERT INTO chat (kind, dm_key, created_by, created) VALUES ('dm', ?, ?, ?) RETURNING id",
                       ("|".join(sorted((a, b))), a, now)).fetchone()[0]
        for u in (a, b):
            c.execute("INSERT INTO chat_member (chat_id, uid, joined) VALUES (?,?,?)", (ch, u, now))
        c.execute("INSERT INTO chat_call (id, chat_id, caller, callee, caller_device, callee_device, media, state, created, answered, "
                  "seen_a, seen_b) VALUES (?,?,?,?,?,?,'audio','active',?,?,?,?)", (cid, ch, a, b, "a" * 32, "b" * 32, now, now, now, now))
    return cid


def call_state(cid):
    with connect() as c:
        r = c.execute("SELECT state, reason FROM chat_call WHERE id=?", (cid,)).fetchone()
    return tuple(r) if r else (None, None)


def keep_call(cid):
    """Lebenszeichen beider Seiten (sonst beendet der Takt den Anruf nach 45 s als "lost")."""
    with connect() as c, c:
        c.execute("UPDATE chat_call SET seen_a=?, seen_b=? WHERE id=?", (time.time(), time.time(), cid))


def open_connections(kp):
    """Schalter AUS, Richtlinie alle: Live-Kanal, /api/collab und ein Anruf laufen ungestoert. -> (sse, ws, call_id)"""
    cookie = "saga=" + ck("zs-plain")
    sse = Sse(cookie)
    ws = Ws("/api/collab", {"Cookie": cookie, "Origin": BASE})
    cid = fake_call("zs-plain", "zs-ok")
    ok(f"AUS: Live-Kanal steht ({sse.status})", sse.wait("hello", 15) and sse.status == 200, (sse.status, sse.err))
    time.sleep(6)
    keep_call(cid)
    ok(f"AUS: /api/collab steht, laufender Anruf bleibt ({ws.status}, {ws.code}, {call_state(cid)})",
       ws.status == 101 and ws.code is None and call_state(cid)[0] == "active", (ws.status, ws.code, call_state(cid)))
    return sse, ws, cid


def check_closed(sse, ws, cid):
    """Nach dem Einschalten: offene Verbindungen enden mit dem eigenen Grund, der Anruf endet (gone)."""
    t0 = time.time()
    bye = sse.wait("bye", 40)
    ok(f"AN: offener Live-Kanal endet mit bye mfa + Code ({bye}, {time.time() - t0:.0f} s)",
       isinstance(bye, dict) and bye.get("reason") == "mfa" and bye.get("code") == CODE, bye)
    st = None
    for _ in range(40):
        st = call_state(cid)
        if st[0] == "ended":
            break
        keep_call(cid)
        time.sleep(0.5)
    ok(f"AN: laufender Anruf endet (Takt, {st})", st == ("ended", "gone"), st)
    code = ws.wait(40)
    ok(f"AN: offenes /api/collab endet mit 4430 ({code}, {time.time() - t0:.0f} s)", code == 4430, code)
    sse.close()
    ws.close()


def trigger_sse(uid, act, label):
    """Weitere Ausloeser bei eingeschaltetem Schalter: Live-Kanal von uid steht, act() -> bye mfa."""
    sse = Sse("saga=" + ck(uid))
    up = sse.wait("hello", 15)
    act()
    bye = sse.wait("bye", 45)
    ok(f"AN, {label}: offener Live-Kanal endet mit bye mfa ({up}, {bye})", up and isinstance(bye, dict) and bye.get("reason") == "mfa", (sse.status, bye))
    sse.close()


# --- Hintergrund (Bugs-DB 2787) -----------------------------------------------------------------------------------
def bg_setup():
    """Webhook-Zustellung, Push-Auftrag und Auftrag der Kollegin fuer zs-plain direkt in der DB (faellig erst in einer
    Stunde, damit nur dieser Prozess sie anfasst) -> ids."""
    now = time.time()
    with connect() as c, c:
        hid = c.execute("INSERT INTO webhook (uid, url, secret_enc, events, created) VALUES ('zs-plain', 'https://zs-ziel.invalid/hook', ?, "
                        "'[\"page.updated\"]', ?) RETURNING id", (auth._enc("zs-geheim"), now)).fetchone()[0]
        did = c.execute("INSERT INTO webhook_delivery (hook_id, event_id, kind, created, next_try) VALUES (?,?, 'ping', ?, ?) RETURNING id",
                        (hid, "evt_zs" + secrets.token_hex(8), now, now + 3600)).fetchone()[0]
        sid = c.execute("INSERT INTO push_sub (uid, kind, endpoint, name, created) VALUES ('zs-plain', 'webpush', ?, 'zs', ?) RETURNING id",
                        ("https://zs-push.invalid/" + secrets.token_hex(8), now)).fetchone()[0]
        qid = c.execute("INSERT INTO push_queue (uid, sub_id, kind, data, created, next_at) VALUES ('zs-plain', ?, 'chat.message', "
                        "'{\"chat\": 1}', ?, ?) RETURNING id", (sid, now, now + 3600)).fetchone()[0]
        jid = c.execute("INSERT INTO job (uid, kind, state, title, next_at, created, updated) VALUES ('zs-plain', 'zs.probe', 'laeuft', "
                        "'zs', ?, ?, ?) RETURNING id", (now + 3600, now, now)).fetchone()[0]
        c.execute("INSERT INTO job_step (job_id, n, tool, klass) VALUES (?, 0, 'zs.tool', 'read')", (jid,))
    return {"hook": hid, "delivery": did, "sub": sid, "queue": qid, "job": jid}


RUNS = []


def _run_job(jid):
    from saga import jobs
    jobs.register("zs.probe", lambda ctx, job, step: (RUNS.append(step["n"]), jobs.Outcome.done({}))[1])
    t = jobs.now()
    with connect() as c, c:
        r = c.execute(f"UPDATE job SET lease_until=?, next_at=?, tries=tries+1, retries=retries+1 WHERE id=? RETURNING {jobs._JOB_COLS}",
                      (t + 60, t + 60, jid)).fetchone()
    jobs._run_job(jobs._Job(*r))
    with connect() as c:
        return c.execute("SELECT state, next_at, retries, reason FROM job WHERE id=?", (jid,)).fetchone()


def bg_held(ids):
    """Konto gesperrt (Schalter an, Richtlinie alle, kein Faktor): alles ruht, nichts wird verworfen bzw. gesendet."""
    from saga import push, webhooks
    snap = dict(auth.settings(fresh=True).get("api") or {})
    auth.save_setting("api", dict(snap, enabled=True, webhooks=True, group=""))
    try:
        t0 = time.time()
        webhooks.deliver(ids["delivery"])
        with connect() as c:
            d = c.execute("SELECT status, attempts, next_try, last_error FROM webhook_delivery WHERE id=?", (ids["delivery"],)).fetchone()
            fs = c.execute("SELECT fail_streak FROM webhook WHERE id=?", (ids["hook"],)).fetchone()[0]
        ok(f"2787: Webhook-Zustellung zurueckgehalten, nicht verworfen, kein Fehlversuch ({d}, streak {fs})",
           d and d[0] == "pending" and d[1] == 0 and d[2] >= t0 + 50 and not d[3] and fs == 0, (d, fs))
    finally:
        auth.save_setting("api", snap)
    with connect() as c, c:
        c.execute("UPDATE push_queue SET next_at=? WHERE id=?", (time.time() - 1, ids["queue"]))
    push.run_once()
    with connect() as c:
        q = c.execute("SELECT COUNT(*) FROM push_queue WHERE id=?", (ids["queue"],)).fetchone()[0]
        sb = c.execute("SELECT last_ok, last_err, fails FROM push_sub WHERE id=?", (ids["sub"],)).fetchone()
    ok(f"2787: Push an altes Abo verworfen, ohne Versand ({q}, {sb})", q == 0 and tuple(sb) == (None, None, 0), (q, sb))
    st = _run_job(ids["job"])
    ok(f"2787: Auftrag der Kollegin ruht (laeuft, spaeter erneut, kein Fehlversuch, Runner nicht gerufen) ({st}, {RUNS})",
       st[0] == "laeuft" and st[1] >= time.time() + 50 and st[2] == 0 and not RUNS, st)


def bg_limits_setup():
    """2794: eigener Hook mit einer abgelaufenen und fuenf frischen Zustellungen (alle erst in einer Stunde faellig)."""
    now = time.time()
    with connect() as c, c:
        hid = c.execute("INSERT INTO webhook (uid, url, secret_enc, events, created) VALUES ('zs-plain', 'https://zs-ziel.invalid/limit', ?, "
                        "'[\"page.updated\"]', ?) RETURNING id", (auth._enc("zs-geheim"), now)).fetchone()[0]

        def add(created):
            return c.execute("INSERT INTO webhook_delivery (hook_id, event_id, kind, created, next_try) VALUES (?,?, 'ping', ?, ?) RETURNING id",
                             (hid, "evt_zl" + secrets.token_hex(8), created, now + 3600)).fetchone()[0]
        old = add(now - 8 * 86400)
        fresh = [add(now - 50 + i) for i in range(5)]
    return {"hook": hid, "old": old, "fresh": fresh}


def _dl(i):
    with connect() as c:
        return tuple(c.execute("SELECT status, attempts, last_error FROM webhook_delivery WHERE id=?", (i,)).fetchone())


def bg_limits_held(lim):
    """2794: Frist und Obergrenze beim Zurueckhalten."""
    from saga import webhooks
    snap = dict(auth.settings(fresh=True).get("api") or {})
    auth.save_setting("api", dict(snap, enabled=True, webhooks=True, group=""))
    webhooks.MFA_HOLD_MAX_PER_HOOK = 3
    try:
        webhooks.deliver(lim["old"])
        d = _dl(lim["old"])
        ok(f"2794: nach 7 Tagen zurueckgehaltene Zustellung -> dropped mfa_hold_expired ({d})", d == ("dropped", 0, "mfa_hold_expired"), d)
        webhooks.deliver(lim["fresh"][4])
        st = [_dl(i) for i in lim["fresh"]]
        ok(f"2794: ueber der Obergrenze (3) die aeltesten verworfen: mfa_hold_overflow ({st})",
           st[0] == ("dropped", 0, "mfa_hold_overflow") and st[1] == ("dropped", 0, "mfa_hold_overflow")
           and all(x[0] == "pending" and x[1] == 0 and not x[2] for x in st[2:]), st)
        # Protokoll bleibt kurz, auch ohne Versand: eigener Hook mit alten verworfenen Eintraegen, LOG_KEEP klein
        now = time.time()
        with connect() as c, c:
            h2 = c.execute("INSERT INTO webhook (uid, url, secret_enc, events, created) VALUES ('zs-plain', 'https://zs-ziel.invalid/trim', ?, "
                           "'[\"page.updated\"]', ?) RETURNING id", (auth._enc("zs-geheim"), now)).fetchone()[0]
            for _ in range(3):
                c.execute("INSERT INTO webhook_delivery (hook_id, event_id, kind, created, next_try, status, done) VALUES (?,?, 'ping', ?, ?, "
                          "'dropped', ?)", (h2, "evt_zt" + secrets.token_hex(8), now - 100, now - 100, now - 100))
            exp = c.execute("INSERT INTO webhook_delivery (hook_id, event_id, kind, created, next_try) VALUES (?,?, 'ping', ?, ?) RETURNING id",
                            (h2, "evt_zt" + secrets.token_hex(8), now - 8 * 86400, now + 3600)).fetchone()[0]
            keep = c.execute("INSERT INTO webhook_delivery (hook_id, event_id, kind, created, next_try) VALUES (?,?, 'ping', ?, ?) RETURNING id",
                             (h2, "evt_zt" + secrets.token_hex(8), now, now + 3600)).fetchone()[0]
        lk, webhooks.LOG_KEEP = webhooks.LOG_KEEP, 2
        try:
            webhooks.deliver(exp)
        finally:
            webhooks.LOG_KEEP = lk
        with connect() as c:
            left = [tuple(r) for r in c.execute("SELECT id, status FROM webhook_delivery WHERE hook_id=? ORDER BY id", (h2,)).fetchall()]
        ok(f"2794: Protokoll wird auch beim Verwerfen im Zurueckhalten gekuerzt ({left})",
           left == [(exp, "dropped"), (keep, "pending")], left)
    finally:
        auth.save_setting("api", snap)


def bg_limits_resumed(lim):
    """2794: nach der Einrichtung gehen nur die juengeren hinaus, die verworfenen bleiben verworfen."""
    from saga import webhooks
    snap = dict(auth.settings(fresh=True).get("api") or {})
    auth.save_setting("api", dict(snap, enabled=True, webhooks=True, group=""))
    try:
        for i in lim["fresh"]:
            if _dl(i)[0] == "pending":
                webhooks.deliver(i)
        st = [_dl(i) for i in lim["fresh"]]
        # 2925: im Sandbox-Modus (Testumgebung ab Werk) haelt deliver die juengeren mit der Marke sandbox zurueck statt zu senden
        from saga import sandbox
        sent = (lambda x: x[0] == sandbox.HELD and x[2] == sandbox.HELD) if sandbox.ON else (lambda x: x[1] >= 1)
        ok(f"2794: nach der Einrichtung nur die 3 juengeren zugestellt (versucht{', Sandbox: zurueckgehalten' if sandbox.ON else ''}), "
           f"die aelteren bleiben dropped ({st})", [x[0] for x in st[:2]] == ["dropped", "dropped"] and all(sent(x) for x in st[2:]), st)
    finally:
        auth.save_setting("api", snap)


def bg_resumed(ids):
    """Nach der Einrichtung laeuft es wieder an."""
    from saga import mfa_gate, webhooks
    mfa_gate._ok.clear()
    snap = dict(auth.settings(fresh=True).get("api") or {})
    auth.save_setting("api", dict(snap, enabled=True, webhooks=True, group=""))
    try:
        webhooks.deliver(ids["delivery"])
        with connect() as c:
            d = c.execute("SELECT status, attempts, last_error FROM webhook_delivery WHERE id=?", (ids["delivery"],)).fetchone()
        ok(f"2787: nach der Einrichtung geht die Webhook-Zustellung hinaus ({d})", d and not (d[0] == "pending" and d[1] == 0), d)
    finally:
        auth.save_setting("api", snap)
    st = _run_job(ids["job"])
    ok(f"2787: nach der Einrichtung laeuft der Auftrag weiter ({st}, Runner {RUNS})", st[0] != "laeuft" or RUNS, st)


def off_phase(kp, ka):
    """Schalter AUS bei Richtlinie "alle": alles wie vor 2777 (alte Erwartungen aus tests/zweifaktor.py)."""
    cp = {"Cookie": "saga=" + ck("zs-plain")}
    s, d, _ = api("GET", "/api/version", {})
    ok(f"AUS: /api/version ohne mfagate1 ({s})", s == 200 and "mfagate1" not in d.get("features", []))
    s, d, _ = api("GET", "/api/notes", cp)
    s2, d2, _ = api("GET", "/api/notes", {"Authorization": "Bearer " + ka["hkd"]})
    ok(f"AUS: bestehende Sitzung und Admin-Geraet ohne Faktor wie bisher ({s}, {s2})", s == 200 and not blocked(s2, d2), (d, d2))
    s, d, _ = api("POST", "/app/resume", {}, {"device_token": kp["hkd"]})
    ok(f"AUS: /app/resume ohne Faktor wie bisher ({s})", s == 200, d)
    s, d, _ = api("POST", "/api/settings/pair", cp)
    ok(f"AUS: QR-Kopplung ohne Faktor -> 403 wie bisher, ohne code ({s}, {sorted(d)})",
       s == 403 and d.get("mfa_setup") is True and "code" not in d, d)
    st, code = ws_open("/api/collab", {"Cookie": cp["Cookie"], "Origin": BASE})
    ok(f"AUS: /api/collab ohne 4430 ({st}, {code})", st == 101 and code != 4430, (st, code))
    st, code = ws_open("/api/push/stream", {"Authorization": "Bearer " + kp["hkd"]})
    ok(f"AUS: /api/push/stream ohne 4430 ({st}, {code})", code != 4430, (st, code))
    st, code = ws_open("/api/horn/ctl", {"Cookie": cp["Cookie"]})
    ok(f"AUS: /api/horn/ctl nicht von der Sperre abgelehnt ({st}, {code})", code != 4430, (st, code))
    acook = {"Cookie": "hk_admin=" + SA.sign(base64.b64encode(json.dumps({"aid": "zs-adm", "ep": time.time() + 5}).encode())).decode()}
    s, hd, _ = req("GET", "/users", acook, base=AD)
    ok(f"AUS: bestehende Admin-Sitzung ohne Faktor bleibt ({s})", s == 200, hd.get("location"))
    nav = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "none", "Accept": "text/html"}
    s, hd, _ = req("GET", "/notes", dict(nav, **cp))
    ok(f"AUS: Browser ohne Umweg zur Einrichtung ({s} {hd.get('location')})", hd.get("location") != "/security", s)
    walk_off([("Sitzung", cp), ("hkd_", {"Authorization": "Bearer " + kp["hkd"]}), ("sgo_", {"Authorization": "Bearer " + kp["sgo"]})])


def gate_offline():
    """Einstellungen nicht lesbar (Datenbank weg, Zwischenspeicher leer): die Erlaubnisliste (/healthz fuer den
    Docker-HEALTHCHECK) kommt trotzdem durch - wie vor 2777; alles andere scheitert wie bisher am Lesen."""
    import asyncio
    from saga import mfa_gate
    rs = [r for r, _ in all_routes()]
    route = next(r for r in rs if getattr(r, "path", "") == "/healthz")
    other = next(r for r in rs if getattr(r, "path", "") == "/api/notes" and "GET" in getattr(r, "methods", ()))

    class _C:
        def __init__(self, r):
            self.scope = {"type": "http", "method": "GET", "route": r, "query_string": b"", "headers": []}

    def boom():
        raise RuntimeError("db weg")
    saved = mfa_gate._active_now, mfa_gate.active
    mfa_gate._active_now, mfa_gate.active = (lambda: None), boom
    try:
        try:
            asyncio.run(mfa_gate.gate(_C(route)))
            h = True
        except Exception:  # noqa: BLE001
            h = False
        try:
            asyncio.run(mfa_gate.gate(_C(other)))
            o = False
        except RuntimeError:
            o = True
    finally:
        mfa_gate._active_now, mfa_gate.active = saved
    ok(f"Einstellungen nicht lesbar: /healthz kommt durch ({h}), andere Routen scheitern wie bisher am Lesen ({o})", h and o)


def main():
    gate_offline()
    cleanup()
    auth.create_user("zs-plain", PW, "Sperre ohne Faktor")
    auth.create_user("zs-adm", PW, "Sperre Admin", is_admin=True)
    auth.create_user("zs-ok", PW, "Sperre mit Faktor")
    auth.create_user("zs-sso", None, "Sperre SSO", source="oidc")
    give_totp("zs-ok")
    kp, ka, ko = keys_for("zs-plain"), keys_for("zs-adm"), keys_for("zs-ok")
    snap_notes = dict(auth.settings(fresh=True).get("notes") or {})
    snap_strict = auth.settings(fresh=True).get("mfa_strict") is True
    try:
        ok("Schalter mfa_strict: Standard aus", auth.DEFAULTS.get("mfa_strict") is False)
        auth.save_setting("notes", {**snap_notes, "live": True})
        # --- Schalter AUS: alles wie vor 2777 -----------------------------------------------------------------------
        strict(False)
        policy("all")
        off_phase(kp, ka)
        ids = bg_setup()
        sse, ws, cid = open_connections(kp)
        # --- Schalter AN ----------------------------------------------------------------------------------------------
        strict(True)
        check_closed(sse, ws, cid)
        s, d, _ = api("GET", "/api/version", {})
        ok(f"AN: /api/version meldet mfagate1 ({s})", s == 200 and "mfagate1" in d.get("features", []))
        bg_held(ids)
        lim = bg_limits_setup()
        bg_limits_held(lim)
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
        KP.update(kp)
        raum_trennen()
        flows(kp)
        bg_resumed(ids)
        bg_limits_resumed(lim)
        # weitere Ausloeser bei eingeschaltetem Schalter: Richtlinie verschaerft, Faktor vom Admin zurueckgesetzt
        policy("none")
        trigger_sse("zs-adm", lambda: auth.save_setting("mfa", {"require": "admins", "oidc_mfa": False, "oidc_acr": ""}), "Richtlinie verschaerft")
        policy("all")
        trigger_sse("zs-ok", lambda: auth.clear_mfa("zs-ok", "zs-test"), "Faktor zurueckgesetzt")
    finally:
        auth.save_setting("notes", snap_notes)
        auth.save_setting("mfa_strict", snap_strict)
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
