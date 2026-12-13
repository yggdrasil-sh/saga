"""3509: SSO-Konten und heikle Aktionen (Token, Webhook, OAuth-Zustimmung) - braucht die OIDC-Attrappe (Art sso).

(e) Abmelden meldet immer beim Anbieter ab: auch bei einem id_token ueber 2500 Zeichen (Cookie-Grenze) geht der Weg ueber
    end_session mit id_token_hint; das Token liegt nur verschluesselt serverseitig, nie im Cookie, und verschwindet beim
    Abmelden; aeltere Sitzungen mit dem Token im Cookie melden weiter ab; andere Sitzungen desselben Kontos bleiben unberuehrt.
(a) "Neu anmelden" (/login/sso?reauth=1): prompt=login + max_age=0; zaehlt nur mit auth_time nach dem Start (fehlt es, ist es
    alt oder in der Zukunft: abgewiesen, Sitzung bleibt unfrisch); Rueckkehrziel nur ein erlaubter eigener Pfad;
    OAuth-Zustimmung findet ihre Anfrage nach der Rueckkehr wieder.
(d) Bestaetigung gilt 15 Minuten (14 ok, 16 -> 403 reauth) - SSO- und lokale Konten, Token und Webhook.
Wegwerf-Konten st-nr-*, raeumt auf. Umgebung wie sso_ldap.py (Admin-Bereich, mockoidc)."""
import base64, json, os, re, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auth
from db import connect
from itsdangerous import TimestampSigner
from standalone import AD, PW, Client, cleanup, main_client, res, restore_settings, snapshot_settings


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c or info == "" else f"-> {str(info)[:300]}", flush=True)

SIGN = TimestampSigner(os.environ["SESSION_SECRET"])
IDP = "http://mockoidc:8080/default"
RU = "http://127.0.0.1:9/cb"


def cookie(uid, **kw):
    """Sitzungs-Cookie wie nach der Anmeldung (pwc = Passwort-Stand, sonst verwirft Saga die Sitzung)."""
    d = {"uid": uid, "pwc": (auth.user_info(uid, fresh=True) or {}).get("epoch") or 0, "lo": "t" + os.urandom(4).hex()}
    d.update(kw)
    return SIGN.sign(base64.b64encode(json.dumps(d).encode())).decode()


def client(uid, **kw):
    c = main_client()
    c.ck["saga"] = cookie(uid, **kw)
    return c


def session_of(c):
    """Inhalt des Sitzungs-Cookies (ohne Pruefung der Signatur - nur zum Hinsehen)."""
    raw = c.ck.get("saga", "").split(".")[0]
    return json.loads(base64.b64decode(raw + "=" * (-len(raw) % 4)) or b"{}")


def idp_login(c, claims, user, path="/login/sso"):
    """/login/sso (mit Query) -> Anbieter-Formular -> Callback. -> (status, location|html, Query der Anbieter-Anfrage)."""
    s, loc, _ = c.req("GET", path)
    if s not in (302, 303, 307):
        return s, loc, {}
    idp = urllib.parse.urlparse(loc)
    q = dict(urllib.parse.parse_qsl(idp.query))
    ic = Client(idp)
    ic.req("GET", idp.path + "?" + idp.query)
    s, back, _ = ic.req("POST", idp.path + "?" + idp.query, form={"username": user, "claims": json.dumps(claims)})
    cb = urllib.parse.urlparse(back)
    s, loc, html = c.req("GET", cb.path + "?" + cb.query)
    return s, (loc if s == 303 else html), q


def rows(uid=None):
    with connect() as c:
        if uid:
            return c.execute("SELECT k, v FROM user_kv WHERE uid=? AND k LIKE 'oidc.idt.%'", (uid,)).fetchall()
        return c.execute("SELECT k, v FROM user_kv WHERE k LIKE 'oidc.idt.%'").fetchall()


def hint(loc):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(loc).query)).get("id_token_hint", "")


def main():
    cleanup()
    auth.create_user("st-nr-admin", PW, "Admin", is_admin=True)
    auth.create_user("st-nr-loc", PW, "Lokal")
    adm = Client(AD)
    ok("Admin-Login", adm.post("/login", {"username": "st-nr-admin", "password": PW})[0] == 303)
    oidc = {"enabled": "1", "issuer": IDP, "client_id": "saga", "client_secret": "test-secret", "scopes": "openid profile email",
            "username_claim": "preferred_username", "name_claim": "name", "email_claim": "email", "groups_claim": "groups",
            "label": "Mit Test-SSO anmelden", "auto_create": "1", "verify_tls": "1"}
    adm.post("/settings/oidc", dict(oidc, action="save"))
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO setting (k, v) VALUES ('api', ?)", (json.dumps({"enabled": True, "webhooks": True, "webhook_http": True,
                                                                                         "rate": 1000, "rate_write": 1000}),))
    auth._settings_cache["v"] = None
    time.sleep(6)                                    # Einstellungen sind im Server 5 s zwischengespeichert

    # --- (e) Abmelden ------------------------------------------------------------------------------------------------
    pad = "x" * 3000
    c1, s1, loc = None, None, None
    c1 = main_client()
    s1, loc, _ = idp_login(c1, {"preferred_username": "st-nr-big", "name": "Gross", "pad": pad}, "sub-big")
    ok(f"SSO-Anmeldung mit grossem id_token ({s1} {str(loc)[:40]})", s1 == 303 and loc == "/")
    ss = session_of(c1)
    ok("Sitzungs-Cookie traegt das id_token nicht (klein, kein id_token)", "id_token" not in ss and len(c1.ck["saga"]) < 1500 and ss.get("idt") == 1, (len(c1.ck["saga"]), list(ss)))
    r = rows("st-nr-big")
    ok("id_token liegt serverseitig, verschluesselt (kein Klartext, kein JWT-Kopf)", len(r) == 1 and r[0][0] == "oidc.idt." + ss["lo"]
       and "enc:" in r[0][1] and "eyJ" not in r[0][1] and pad not in r[0][1], r)
    c1b = main_client()                              # zweite Sitzung desselben Kontos
    s, loc, _ = idp_login(c1b, {"preferred_username": "st-nr-big", "pad": pad}, "sub-big")
    ok("zweite Sitzung desselben Kontos: eigene Zeile", s == 303 and len(rows("st-nr-big")) == 2, rows("st-nr-big"))
    s, loc, _ = c1.post("/logout", {}, src="/logout")
    h = hint(loc)
    ok(f"Abmelden (id_token > 2500 Zeichen) -> Anbieter mit id_token_hint ({loc[:40]})", s == 303 and loc.startswith(IDP + "/endsession")
       and h.count(".") == 2 and len(h) > 2500, (s, loc[:80]))
    ok("... Sitzung beendet, Zeile geloescht, die andere Sitzung unberuehrt",
       c1.api("GET", "/api/account")[0] == 401 and len(rows("st-nr-big")) == 1 and c1b.api("GET", "/api/account")[0] == 200)
    seg = (h.split(".") + ["", ""])[1]
    ok("... id_token_hint ist das echte id_token (Anbieter-Claim pad)", bool(seg) and json.loads(base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))).get("pad") == pad)
    s, _, body = c1b.req("POST", "/logout", js={})   # Abmelden wie settings.js (X-Saga, Antwort JSON)
    ok("andere Sitzung meldet ebenfalls ab (fetch-Weg, Antwort mit next)", s == 200 and "id_token_hint=" in body and not rows("st-nr-big"), body[:120])

    # kleines id_token, riesiges id_token (ueber 20 KB)
    c2 = main_client()
    s, loc, _ = idp_login(c2, {"preferred_username": "st-nr-small", "name": "Klein"}, "sub-small")
    s2, loc2, _ = c2.post("/logout", {}, src="/logout")
    ok("kleines id_token: Abmelden wie bisher beim Anbieter", s == 303 and s2 == 303 and "id_token_hint=" in loc2 and not rows("st-nr-small"))
    c3 = main_client()
    s, loc, _ = idp_login(c3, {"preferred_username": "st-nr-huge", "pad": "y" * 20000}, "sub-huge")
    s2, loc2, _ = c3.post("/logout", {}, src="/logout")
    ok("sehr grosses id_token (> 20 KB): Abmelden beim Anbieter", s == 303 and s2 == 303 and "id_token_hint=" in loc2 and not rows("st-nr-huge"))

    # aeltere Sitzung (Token noch im Cookie)
    c4 = client("st-nr-small", id_token="alt.im.cookie")
    s, loc, _ = c4.post("/logout", {}, src="/logout")
    ok("Sitzung von vorher (id_token im Cookie): Abmelden mit id_token_hint", s == 303 and hint(loc) == "alt.im.cookie", loc[:100])
    c5 = client("st-nr-small")                       # lokale/aeltere Sitzung ohne id_token: nur /login?bye=1
    s, loc, _ = c5.post("/logout", {}, src="/logout")
    ok("Sitzung ohne id_token: Abmelden -> /login?bye=1 (wie bisher)", s == 303 and loc.startswith("/login?bye=1"), loc)

    # neue Anmeldung im selben Browser (Neu anmelden) ersetzt die alte Zeile
    c6 = main_client()
    idp_login(c6, {"preferred_username": "st-nr-small"}, "sub-small")
    first = rows("st-nr-small")
    s, loc, _ = idp_login(c6, {"preferred_username": "st-nr-small", "auth_time": int(time.time())}, "sub-small",
                          "/login/sso?reauth=1&next=%2Fnotes")
    ok("Neu anmelden im selben Browser: alte Zeile weg, neue da (genau eine)", s == 303 and len(rows("st-nr-small")) == 1
       and bool(first) and rows("st-nr-small")[0][0] != first[0][0], (first, rows("st-nr-small")))
    c6.post("/logout", {}, src="/logout")
    ok("... und nach dem Abmelden bleibt nichts liegen", not rows("st-nr-small"))

    # Pruefer: "ueberall abmelden" (userdata.revoke_user_logins) nimmt die Zeilen des Kontos mit, fremde bleiben
    from saga import userdata
    c7, c8 = main_client(), main_client()
    idp_login(c7, {"preferred_username": "st-nr-small"}, "sub-small")
    idp_login(c8, {"preferred_username": "st-nr-big"}, "sub-big")
    n7, n8 = len(rows("st-nr-small")), len(rows("st-nr-big"))
    userdata.revoke_user_logins("st-nr-small")
    ok("ueberall abmelden: Zeilen des Kontos weg, die eines anderen Kontos bleiben",
       n7 == 1 and n8 == 1 and not rows("st-nr-small") and len(rows("st-nr-big")) == 1, (n7, n8, rows("st-nr-small"), rows("st-nr-big")))
    c8.post("/logout", {}, src="/logout")
    # Pruefer: verwaiste Zeilen aelter als 30 Tage raeumt das naechste Speichern ab, juengere bleiben
    with connect() as cn, cn:
        for u, k, age in (("st-nr-alt", "oidc.idt.talt", 31 * 86400), ("st-nr-jung", "oidc.idt.tjung", 29 * 86400)):
            cn.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (u, k, json.dumps({"at": time.time() - age, "t": "enc:x"})))
    c9 = main_client()
    idp_login(c9, {"preferred_username": "st-nr-small"}, "sub-small")
    ok("naechste SSO-Anmeldung raeumt Zeilen > 30 Tage ab, juengere bleiben", not rows("st-nr-alt") and len(rows("st-nr-jung")) == 1,
       (rows("st-nr-alt"), rows("st-nr-jung")))
    c9.post("/logout", {}, src="/logout")

    # --- (a) Neu anmelden --------------------------------------------------------------------------------------------
    old = int(time.time()) - 3600
    c = client("st-nr-small", login_at=old)          # Konto gibt es seit der Anmeldung oben
    ok("Ausgangslage: alte Anmeldung -> Token anlegen 403 reauth (sso)",
       (lambda sd: sd[0] == 403 and sd[1].get("reauth") is True and sd[1].get("sso") is True)(c.api("POST", "/api/account/api-tokens", {"name": "x", "scopes": ["read:pages"]})))
    s, loc, _ = c.req("GET", "/login/sso")
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(loc).query))
    ok("normale SSO-Anmeldung: kein prompt, kein max_age", s in (302, 303, 307) and "prompt" not in q and "max_age" not in q, q)
    s, loc, _ = c.req("GET", "/login/sso?reauth=1&next=%2Fnotes%3Fsettings%3Dapi")
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(loc).query))
    ok("Neu anmelden: prompt=login und max_age=0", q.get("prompt") == "login" and q.get("max_age") == "0", q)
    ok("... der Start allein macht die Sitzung nicht frisch",
       c.api("POST", "/api/account/api-tokens", {"name": "x", "scopes": ["read:pages"]})[0] == 403)

    for name, claims in (("ohne auth_time (stille Anmeldung)", {}), ("auth_time eine Stunde alt", {"auth_time": old}),
                         ("auth_time in der Zukunft", {"auth_time": int(time.time()) + 3600}), ("auth_time als Text", {"auth_time": "jetzt"}),
                         ("auth_time null", {"auth_time": None}), ("auth_time Wahrheitswert", {"auth_time": True})):
        c = client("st-nr-small", login_at=old)
        s, html, _ = idp_login(c, dict({"preferred_username": "st-nr-small"}, **claims), "sub-small", "/login/sso?reauth=1&next=%2Fnotes")
        # auth_time als Text lehnt schon authlib ab (400, id_token ungueltig); alles andere Saga selbst (403, Hinweis auf auth_time)
        ok(f"Neu anmelden {name}: abgewiesen, bleibt unfrisch", ((s == 403 and "auth_time" in html) or (s == 400 and name == "auth_time als Text"))
           and c.api("POST", "/api/account/api-tokens", {"name": "x", "scopes": ["read:pages"]})[0] == 403, (s, html[:100]))
    c = client("st-nr-small", login_at=old)
    s, loc, _ = idp_login(c, {"preferred_username": "st-nr-small", "auth_time": int(time.time())}, "sub-small", "/login/sso?reauth=1&next=%2Fnotes%3Fsettings%3Dapi")
    ok(f"Neu anmelden mit frischem auth_time: zurueck in die Einstellungen ({s} {str(loc)[:40]})", s == 303 and loc == "/notes?settings=api")
    s, d = c.api("POST", "/api/account/api-tokens", {"name": "x", "scopes": ["read:pages"]})
    ok(f"... Token anlegen klappt ({s})", s == 200 and str(d.get("token", "")).startswith("sga_"), d)
    s, d = c.api("POST", "/api/account/webhooks", {"url": "https://example.org/hook", "events": ["page.created"]})
    ok(f"... Webhook anlegen: keine Bestaetigung mehr verlangt ({s})", not (s == 403 and isinstance(d, dict) and d.get("reauth")), d)

    # abgebrochene Neuanmeldung, danach normale Anmeldung (ohne auth_time) zaehlt wie bisher
    c = client("st-nr-small", login_at=old)
    c.req("GET", "/login/sso?reauth=1&next=%2Fnotes")
    s, loc, _ = idp_login(c, {"preferred_username": "st-nr-small"}, "sub-small")
    ok("abgebrochene Neuanmeldung vergiftet die naechste normale Anmeldung nicht (Anmeldung klappt ohne auth_time)", s == 303 and loc in ("/", "/notes"), (s, str(loc)[:80]))

    # Rueckkehrziel: nur eigene, erlaubte Pfade
    for bad in ("https://boese.example/", "//boese.example/x", "/unbekannt", "/notes?x=<s>", "javascript:alert(1)"):
        c = client("st-nr-small", login_at=old)
        s, loc, _ = idp_login(c, {"preferred_username": "st-nr-small", "auth_time": int(time.time())}, "sub-small",
                              "/login/sso?reauth=1&next=" + urllib.parse.quote(bad, safe=""))
        ok(f"Rueckkehrziel {bad!r} -> /", s == 303 and loc == "/", (s, loc))

    # OAuth-Zustimmung: Anfrage ueberlebt die Neuanmeldung
    c = client("st-nr-small", login_at=old)
    s, d = c.api("POST", "/oauth/register", {"client_name": "Testclient", "redirect_uris": [RU], "token_endpoint_auth_method": "none",
                                              "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"]})
    cid = d.get("client_id") if isinstance(d, dict) else None
    ok(f"OAuth: Testclient angelegt ({s})", s in (200, 201) and cid, d)
    base = os.environ["BASE_URL"].rstrip("/")
    q = urllib.parse.urlencode({"response_type": "code", "client_id": cid, "redirect_uri": RU, "state": "st-1", "resource": base + "/mcp",
                                "code_challenge": "A" * 43, "code_challenge_method": "S256"})
    s, loc, _ = c.req("GET", "/oauth/authorize?" + q)
    s, _, page = c.req("GET", loc)
    m = re.search(r'href="(/login/sso\?reauth=1&amp;next=[^"]+)"', page)
    ok("OAuth-Seite (SSO, Anmeldung alt): Knopf 'Neu anmelden' statt Abmelden", s == 200 and m and 'action="/logout"' not in page and 'name="scope"' not in page, page[:200])
    href = m.group(1).replace("&amp;", "&") if m else "/login/sso?reauth=1"
    s, back, _ = idp_login(c, {"preferred_username": "st-nr-small", "auth_time": int(time.time())}, "sub-small", href)
    ok(f"... nach der Neuanmeldung zurueck zur Zustimmung ({str(back)[:50]})", s == 303 and back.startswith("/oauth/authorize?r="), (s, back))
    s, _, page = c.req("GET", back)
    ok("... die Anfrage ist noch da: Rechte zur Auswahl", s == 200 and 'name="scope"' in page, page[:200])
    # Anfrage abgelaufen (nach 10 Minuten aus dem Speicher): klare Meldung statt Schleife
    s, _, page = c.req("GET", "/oauth/authorize?r=" + "Z" * 24)
    ok("OAuth: unbekannte/abgelaufene Anfrage -> Meldung 'abgelaufen'", "abgelaufen" in page, page[:200])

    # --- (d) 15 Minuten ----------------------------------------------------------------------------------------------
    now = int(time.time())
    for label, uid, kw in (("SSO-Konto, Anmeldung", "st-nr-small", "login_at"), ("lokales Konto, Bestaetigung", "st-nr-loc", "sec_at")):
        for mins, want in ((4, 200), (14, 200), (16, 403)):
            c = client(uid, **{kw: now - mins * 60})
            s, d = c.api("POST", "/api/account/api-tokens", {"name": f"t{mins}", "scopes": ["read:pages"]})
            ok(f"{label} {mins} Min. alt -> Token {'ok' if want == 200 else '403 reauth'} ({s})",
               s == want and (want == 200 or d.get("reauth") is True), d)
            s, d = c.api("POST", "/api/account/webhooks", {"url": "https://example.org/hook", "events": ["page.created"]})
            ok(f"{label} {mins} Min. alt -> Webhook {'nicht abgewiesen' if want == 200 else '403 reauth'} ({s})",
               (s == 403 and isinstance(d, dict) and d.get("reauth") is True) == (want == 403), d)
    # Anmeldung allein zaehlt fuer lokale Konten weiter nicht (nur ausdrueckliche Bestaetigung)
    c = client("st-nr-loc", login_at=now)
    ok("lokales Konto: frische Anmeldung allein reicht weiter nicht", c.api("POST", "/api/account/api-tokens", {"name": "x", "scopes": ["read:pages"]})[0] == 403)
    # Faktoren: bleiben bei 5 Minuten (mfa.FRESH_SEC)
    c = client("st-nr-loc", sec_at=now - 10 * 60)
    s, d = c.api("POST", "/api/account/passkeys/options")
    ok(f"Passkey anlegen: 10 Min. alte Bestaetigung reicht weiter nicht ({s})", s == 403 and isinstance(d, dict) and d.get("reauth") is True, d)


if __name__ == "__main__":
    snap = snapshot_settings()
    try:
        main()
    except Exception as ex:  # noqa: BLE001
        import traceback; traceback.print_exc(); ok(f"Abbruch: {ex}", False)
    finally:
        with connect() as cn, cn:
            cn.execute("DELETE FROM user_kv WHERE k LIKE 'oidc.idt.%' AND uid LIKE 'st-nr-%'")
        cleanup()
        restore_settings(snap)
    print(f"\nSSO-NEUANMELDUNG {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
