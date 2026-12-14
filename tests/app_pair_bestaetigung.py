"""QR-Kopplung mit Bestaetigung im Web (Ticket 3660): ohne "Zulassen" im Browser bekommt die App kein Token.

Ablauf: POST /app/pair {code, device, platform, confirm: true} -> 202 {poll}; das Web sieht die Anfrage (GET
/api/settings/pair/{pid}) und entscheidet (POST .../decide); POST /app/pair/poll {poll} -> 200 mit Token, einmalig.
Geprueft: alte Apps (ohne confirm) -> 426 ohne Token, Code bleibt nutzbar; Zulassen/Ablehnen; Fenster 90 s (Zeit per DB
zurueckgestellt, kein echtes Warten); zweiter Scan -> Konflikt fuer beide; fremdes Konto, ohne Sitzung, falscher Zustand;
gleichzeitige Polls -> genau ein Token; Fehlversuche je Adresse -> 429; Geraeteliste und Widerruf; Richtlinie zweiter Faktor
und gesperrtes Konto beim Abholen.
Umgebung wie die anderen Server-Reihen (HK_TEST_BASE, BASE_URL, SESSION_SECRET, Postgres ueber db.py). Wegwerf-Konto pq-*."""
import base64, http.client, json, os, sys, threading, time, urllib.parse
from itsdangerous import TimestampSigner
import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
ck = lambda u: S.sign(base64.b64encode(json.dumps({"uid": u, "name": u}).encode())).decode()  # noqa: E731
res = []


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n + ("" if c or info is None else " -> " + json.dumps(info, default=str)[:600]))


def req(m, p, cookie=None, body=None, api=False, hdr=None):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=20)
    h = {"Host": HOST, "Content-Type": "application/json"}
    if cookie:
        h["Cookie"] = "saga=" + cookie
    if api:
        h["X-Saga"] = "1"
    h.update(hdr or {})
    c.request(m, p, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse(); raw = r.read()
    sc = [x.split(";")[0].split("=", 1)[1] for x in (r.msg.get_all("set-cookie") or []) if x.startswith("saga=")]
    try:
        d = json.loads(raw)
    except ValueError:
        d = raw.decode("utf-8", "replace")
    req.last_headers = {k.lower(): v for k, v in r.getheaders()}
    return r.status, d, (sc[0] if sc else "")


def new_code(cookie):
    s, d, _ = req("POST", "/api/settings/pair", cookie, api=True)
    assert s == 200, (s, d)
    return d["id"], urllib.parse.parse_qs(urllib.parse.urlparse(d["link"]).query)["c"][0]


def scan(code, dev="pq-Pixel", plat="android", **kw):
    return req("POST", "/app/pair", body=dict({"code": code, "device": dev, "platform": plat, "confirm": True}, **kw))


def poll(p):
    return req("POST", "/app/pair/poll", body={"poll": p})


def status(cookie, pid):
    return req("GET", f"/api/settings/pair/{pid}", cookie, api=True)


def decide(cookie, pid, allow, hdr=None):
    return req("POST", f"/api/settings/pair/{pid}/decide", cookie, body={"allow": allow}, api=True, hdr=hdr)


def devices(name):
    with connect() as c:
        return c.execute("SELECT COUNT(*) FROM device_login WHERE name LIKE ?", (name + "%",)).fetchone()[0]


def sql(q, *a):
    with connect() as c, c:
        c.execute(q, a)


def clear_fails():
    sql("DELETE FROM login_fail WHERE key LIKE 'ap:%'")


A, X = ck("hk-test-a"), ck("hk-test-b")
LOCK = "pq-sperre"
mfa_before = dict(auth.settings(fresh=True).get("mfa") or {})
try:
    clear_fails()
    if not auth.get_user(LOCK):
        auth.create_user(LOCK, None, "Sperr Test")

    # --- alte App (ohne confirm): kein Token, Code bleibt nutzbar ---------------------------------------------------------
    pid, code = new_code(A)
    s, d, sess = req("POST", "/app/pair", body={"code": code, "device": "pq-Alt", "app_key": True})
    ok(f"ohne confirm -> 426 upgrade, kein Token, keine Sitzung ({s})", s == 426 and d.get("upgrade") is True
       and "device_token" not in d and not sess and "aktualisieren" in d.get("error", ""), d)
    ok("... kein Geraet angelegt", devices("pq-Alt") == 0)
    s, st, _ = status(A, pid)
    ok(f"... Code bleibt offen ({st.get('state')})", s == 200 and st.get("state") == "open" and "request" not in st, st)
    s, d, sess = req("POST", "/app/pair", body={"code": code, "device": "pq-Alt", "confirm": "ja"})
    ok(f"confirm muss true sein (nicht 'ja') -> 426 ({s})", s == 426 and "device_token" not in d, d)

    # --- confirm: 202 + poll; wartend -> 202 ------------------------------------------------------------------------------
    s, d, sess = scan(code, "pq-Pixel 8", "android", app_key=True)
    ok(f"confirm -> 202 pending + poll, ohne Token/Sitzung ({s})", s == 202 and d.get("pending") is True and len(d.get("poll", "")) >= 32
       and d.get("interval") == 2 and d.get("expires_in") == 90 and "device_token" not in d and not sess, d)
    ok("... Antwort nicht zwischenspeicherbar", req.last_headers.get("cache-control") == "no-store", req.last_headers)
    P1 = d["poll"]
    with connect() as c:
        row = c.execute("SELECT poll_hash, state FROM pair_code WHERE pid=?", (pid,)).fetchone()
    ok("... Server speichert nur den Hash des poll", row and row[0] and row[0] != P1 and P1 not in row[0] and row[1] == "waiting", row)
    s, d, sess = poll(P1)
    ok(f"Poll wartend -> 202 pending ({s})", s == 202 and d.get("pending") is True and "device_token" not in d and not sess, d)
    s, d, _ = poll(P1)
    ok(f"Poll schneller als 1/s -> 429 Retry-After 1, kein Fehlversuch ({s})", s == 429 and req.last_headers.get("retry-after") == "1"
       and d.get("pending") is True, d)
    with connect() as c:
        nf = c.execute("SELECT COUNT(*) FROM login_fail WHERE key LIKE 'ap:%'").fetchone()[0]
    ok("... (zu schnelle Polls zaehlen nicht als Fehlversuch)", nf == 0, nf)
    s, st, _ = status(A, pid)
    rq = st.get("request") or {}
    ok(f"Web sieht waiting mit Geraet, Plattform, Adresse ({st.get('state')})", s == 200 and st.get("state") == "waiting"
       and rq.get("device") == "pq-Pixel 8" and rq.get("platform") == "android" and rq.get("ip") == "127.0.0.1"
       and rq.get("same_ip") is True and rq.get("at") and 0 < st.get("expires_in", 0) <= 90 and st.get("used_by") is None
       and st.get("expired") is False and st.get("user"), st)
    sql("UPDATE pair_code SET req_ip='203.0.113.7' WHERE pid=?", pid)
    ok("... andere Adresse -> same_ip false", status(A, pid)[1].get("request", {}).get("same_ip") is False)
    sql("UPDATE pair_code SET req_ip='127.0.0.1' WHERE pid=?", pid)
    ok("Anderes Konto sieht den Status nicht (404)", status(X, pid)[0] == 404)

    # --- decide: fremdes Konto, ohne Sitzung, ohne X-Saga, fremde Seite ---------------------------------------------------
    s, d, _ = decide(X, pid, True)
    ok(f"decide durch anderes Konto -> abgelehnt ({s})", s == 404, d)
    s, d, _ = req("POST", f"/api/settings/pair/{pid}/decide", body={"allow": True}, api=True)
    ok(f"decide ohne Sitzung -> 401 ({s})", s == 401, d)
    s, d, _ = req("POST", f"/api/settings/pair/{pid}/decide", A, body={"allow": True})
    ok(f"decide ohne X-Saga (CSRF) -> 401 ({s})", s == 401, d)
    s, d, _ = decide(A, pid, True, {"Sec-Fetch-Site": "cross-site", "Origin": "https://boese.example"})
    ok(f"decide von fremder Seite -> 403 ({s})", s == 403, d)
    s, d, _ = decide(A, pid, "ja")
    ok(f"decide mit allow kein bool -> 400 ({s})", s == 400, d)
    ok("... alles davon: weiter waiting", status(A, pid)[1].get("state") == "waiting")
    time.sleep(1)
    ok("... und weiter kein Token (Poll 202)", poll(P1)[0] == 202)

    # --- allow -> genau einmal 200, danach 410 ----------------------------------------------------------------------------
    s, d, _ = decide(A, pid, True)
    ok(f"Zulassen -> ok ({s})", s == 200 and d.get("state") == "approved", d)
    ok("... Web sieht approved", status(A, pid)[1].get("state") == "approved")
    ok("... Token entsteht erst beim Abholen (noch kein Geraet)", devices("pq-Pixel 8") == 0)
    s, d, _ = decide(A, pid, False)
    ok(f"decide im falschen Zustand (schon zugelassen) -> 409 ({s})", s == 409 and d.get("state") == "approved", d)
    s, d, sess = poll(P1)
    ok(f"Poll nach Zulassen -> 200 mit device_token, app_key, server, Sitzung ({s})", s == 200 and d.get("ok") is True
       and d.get("device_token", "").startswith("hkd_") and d.get("app_key", "").startswith("hk_")
       and d.get("server") == os.environ["BASE_URL"].rstrip("/") and sess, d)
    tok = d.get("device_token", "")
    ok("... Sitzung funktioniert", req("GET", "/api/notes", sess, api=True)[0] == 200)
    ok("... Geraete-Schluessel funktioniert (/app/resume)", req("POST", "/app/resume", body={"device_token": tok})[0] == 200)
    s, d, sess = poll(P1)
    ok(f"zweites Abholen -> 410, kein Token ({s})", s == 410 and d.get("expired") is True and "device_token" not in d and not sess, d)
    s, st, _ = status(A, pid)
    ok(f"Web sieht done + used_by ({st.get('state')})", st.get("state") == "done" and st.get("used_by") == "pq-Pixel 8", st)
    ok("... genau ein Geraet", devices("pq-Pixel 8") == 1)
    ok("Code nach Abholen: neuer Scan -> 401", scan(code, "pq-Spaet")[0] == 401)
    # Geraeteliste und Widerruf
    ap = req("GET", "/api/settings/apps", A, api=True)[1]
    dv = next((x for x in ap.get("devices", []) if x["name"] == "pq-Pixel 8"), None)
    ok("Geraet steht in /api/settings/apps (mit Widget-Schluessel)", dv and dv.get("key") and dv.get("prefix") == tok[:10], ap)
    ok("Widerruf ueber DELETE /api/settings/devices/{id}", dv and req("DELETE", f"/api/settings/devices/{dv['id']}", A, api=True)[0] == 200)
    ok("... /app/resume danach ungueltig", req("POST", "/app/resume", body={"device_token": tok})[0] == 401)

    # --- deny -> 403, danach nichts mehr ----------------------------------------------------------------------------------
    pid, code = new_code(A)
    s, d, _ = scan(code, "pq-Fremd", "ios")
    P2 = d.get("poll", "")
    s, d, _ = decide(A, pid, False)
    ok(f"Ablehnen -> ok ({s})", s == 200 and d.get("state") == "denied", d)
    s, d, sess = poll(P2)
    ok(f"Poll nach Ablehnen -> 403 denied ({s})", s == 403 and d.get("denied") is True and "device_token" not in d and not sess, d)
    ok("... decide allow danach -> 409", decide(A, pid, True)[0] == 409)
    ok("... Poll bleibt 403", poll(P2)[0] == 403)
    ok("... neuer Scan -> 401", scan(code, "pq-Fremd2")[0] == 401)
    ok("... Web sieht denied", status(A, pid)[1].get("state") == "denied")
    ok("... kein Geraet", devices("pq-Fremd") == 0)

    # --- decide auf offenem (nicht gescanntem) Code -> 409 -----------------------------------------------------------------
    pid, code = new_code(A)
    s, d, _ = decide(A, pid, True)
    ok(f"decide auf offenem Code -> 409 ({s})", s == 409 and d.get("state") == "open", d)
    s, d, _ = scan(code, "pq-Danach")
    ok("... Code danach normal scannbar (202)", s == 202, d)
    sql("DELETE FROM pair_code WHERE pid=?", pid)

    # --- Ablauf: offener Code, Entscheidungsfenster, zugelassen aber nicht abgeholt ----------------------------------------
    pid, code = new_code(A)
    sql("UPDATE pair_code SET expires=? WHERE pid=?", time.time() - 1, pid)
    ok("Offener Code abgelaufen -> Scan 401", scan(code, "pq-Spaet")[0] == 401)
    ok("... Web sieht expired (auch expired=true)", (lambda s: s.get("state") == "expired" and s.get("expired") is True)(status(A, pid)[1]))
    pid, code = new_code(A)
    P3 = scan(code, "pq-Wartet")[1].get("poll", "")
    sql("UPDATE pair_code SET scanned_at=? WHERE pid=?", time.time() - 91, pid)       # Fenster 90 s vorbei (statt warten)
    s, d, sess = poll(P3)
    ok(f"Fenster 90 s vorbei -> Poll 410 expired ({s})", s == 410 and d.get("expired") is True and not sess, d)
    ok("... decide -> 409 expired", (lambda r: r[0] == 409 and r[1].get("state") == "expired")(decide(A, pid, True)))
    ok("... Web sieht expired", status(A, pid)[1].get("state") == "expired")
    pid, code = new_code(A)
    P3 = scan(code, "pq-Liegen")[1].get("poll", "")
    ok("Zulassen", decide(A, pid, True)[0] == 200)
    sql("UPDATE pair_code SET scanned_at=? WHERE pid=?", time.time() - 85, pid)        # zugelassen, App im Hintergrund
    s, d, _ = poll(P3)
    ok(f"zugelassen, kurz vor Fensterende abholbar (App pausierte) ({s})", s == 200 and d.get("device_token", "").startswith("hkd_"), d)
    pid, code = new_code(A)
    P3 = scan(code, "pq-Verpasst")[1].get("poll", "")
    ok("Zulassen", decide(A, pid, True)[0] == 200)
    sql("UPDATE pair_code SET scanned_at=? WHERE pid=?", time.time() - 91, pid)
    s, d, sess = poll(P3)
    ok(f"zugelassen, nicht abgeholt, Fenster vorbei -> Poll 410, kein Token ({s})", s == 410 and d.get("expired") is True
       and "device_token" not in d and not sess, d)
    ok("... Web sieht expired, kein Geraet", status(A, pid)[1].get("state") == "expired" and devices("pq-Verpasst") == 0)

    # --- zweiter Scan -> Konflikt fuer beide --------------------------------------------------------------------------------
    pid, code = new_code(A)
    P4 = scan(code, "pq-Erster")[1].get("poll", "")
    s, d, sess = scan(code, "pq-Zweiter", "linux")
    ok(f"zweiter Scan -> 409 conflict, kein Token ({s})", s == 409 and d.get("conflict") is True and "poll" not in d and not sess, d)
    s, d, _ = poll(P4)
    ok(f"... erster Scanner -> 409 conflict ({s})", s == 409 and d.get("conflict") is True and "device_token" not in d, d)
    ok("... Web sieht conflict", status(A, pid)[1].get("state") == "conflict")
    ok("... decide -> 409", decide(A, pid, True)[0] == 409)
    ok("... dritter Scan -> 401", scan(code, "pq-Dritter")[0] == 401)
    pid, code = new_code(A)
    P4 = scan(code, "pq-Erster2")[1].get("poll", "")
    decide(A, pid, True)
    ok("zweiter Scan nach Zulassen (vor dem Abholen) -> 409", scan(code, "pq-Zweiter2")[0] == 409)
    ok("... dann bekommt auch der erste kein Token", poll(P4)[0] == 409 and devices("pq-Erster2") == 0)

    # --- gleichzeitige Scans und Polls -------------------------------------------------------------------------------------
    pid, code = new_code(A)
    out, bar = [], threading.Barrier(6)

    def go_scan(i):
        bar.wait(); out.append(scan(code, f"pq-Gleich{i}"))
    th = [threading.Thread(target=go_scan, args=(i,)) for i in range(6)]
    [x.start() for x in th]; [x.join() for x in th]
    codes = sorted(r[0] for r in out)
    ok(f"6 gleichzeitige Scans: genau einer 202, Rest 409/401 ({codes})", codes.count(202) == 1 and all(c in (202, 409, 401) for c in codes)
       and status(A, pid)[1].get("state") == "conflict", codes)
    pid, code = new_code(A)
    P5 = scan(code, "pq-Parallel")[1].get("poll", "")
    decide(A, pid, True)
    out, bar = [], threading.Barrier(8)

    def go_poll():
        bar.wait(); out.append(poll(P5))
    th = [threading.Thread(target=go_poll) for _ in range(8)]
    [x.start() for x in th]; [x.join() for x in th]
    toks = [r[1].get("device_token") for r in out if r[0] == 200]
    ok(f"8 gleichzeitige Polls nach Zulassen -> genau ein Token ({sorted(r[0] for r in out)})", len(toks) == 1
       and all(r[0] in (200, 410) for r in out), [r[0] for r in out])
    ok("... genau ein Geraet angelegt", devices("pq-Parallel") == 1)

    # --- Richtlinie zweiter Faktor beim Abholen -----------------------------------------------------------------------------
    pid, code = new_code(A)
    P6 = scan(code, "pq-Mfa")[1].get("poll", "")
    decide(A, pid, True)
    auth.save_setting("mfa", {"require": "all", "oidc_mfa": False, "oidc_acr": ""})
    time.sleep(5.5)                                   # Einstellungen sind im Server 5 s zwischengespeichert
    s, d, sess = poll(P6)
    ok(f"zugelassen, dann Richtlinie 'alle' -> Abholen 403 mfa_setup, kein Token ({s})", s == 403 and d.get("mfa_setup") is True
       and "device_token" not in d and not sess, d)
    ok("... kein Geraet", devices("pq-Mfa") == 0)
    auth.save_setting("mfa", mfa_before or {"require": "none", "oidc_mfa": False, "oidc_acr": ""})
    time.sleep(5.5)

    # --- gesperrtes Konto beim Abholen -------------------------------------------------------------------------------------
    L = ck(LOCK)
    pid, code = new_code(L)
    P7 = scan(code, "pq-Gesperrt")[1].get("poll", "")
    ok("gesperrt: Zulassen (Konto noch aktiv)", decide(L, pid, True)[0] == 200)
    sql("UPDATE users SET disabled=1 WHERE username=?", LOCK)
    s, d, sess = poll(P7)
    ok(f"Konto inzwischen gesperrt -> Abholen 403, kein Token ({s})", s == 403 and "device_token" not in d and not sess, d)
    ok("... kein Geraet", devices("pq-Gesperrt") == 0)
    sql("UPDATE users SET disabled=0 WHERE username=?", LOCK)

    # --- Fehlversuche je Adresse -> 429 -------------------------------------------------------------------------------------
    clear_fails()
    pid, code = new_code(A)
    st = [scan("f" * 30 + f"{i:02d}", "pq-Rater")[0] for i in range(12)] + [poll("p" * 30 + f"{i:02d}")[0] for i in range(8)]
    ok(f"20 Fehlversuche (falscher Code/poll) -> 401 ({set(st)})", set(st) == {401}, st)
    s, d, _ = scan("f" * 32, "pq-Rater")
    ok(f"21. Versuch -> 429 mit Retry-After ({s})", s == 429 and int(req.last_headers.get("retry-after", "0")) > 0 and d.get("error"), d)
    s, d, _ = scan(code, "pq-Rater")
    ok(f"... gesperrte Adresse: auch der richtige Code -> 429, Code bleibt offen ({s})", s == 429 and status(A, pid)[1].get("state") == "open", d)
    ok("... Poll ebenso 429", poll("p" * 32)[0] == 429)
    clear_fails()
    ok("nach Ablauf der Sperre geht es wieder (202)", scan(code, "pq-Rater")[0] == 202)
finally:
    try:
        auth.save_setting("mfa", mfa_before or {"require": "none", "oidc_mfa": False, "oidc_acr": ""})
    except Exception as ex:  # noqa: BLE001
        print("Aufraeumen mfa:", ex)
    with connect() as c, c:
        c.execute("DELETE FROM login_fail WHERE key LIKE 'ap:%'")
        c.execute("DELETE FROM pair_code WHERE uid IN ('hk-test-a', 'hk-test-b', ?)", (LOCK,))
        for (did, uid) in c.execute("SELECT id, uid FROM device_login WHERE name LIKE 'pq-%'").fetchall():
            c.execute("DELETE FROM app_token WHERE device_id=?", (did,))
            c.execute("DELETE FROM device_login WHERE id=?", (did,))
        c.execute("UPDATE users SET disabled=0 WHERE username=?", (LOCK,))
print(f"\nAPP-PAIR-BESTAETIGUNG {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
sys.exit(0 if res and all(res) else 1)
