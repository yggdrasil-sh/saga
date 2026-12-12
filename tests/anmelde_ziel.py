"""Ruecksprungziel nach der Anmeldung (Bugs-DB 2343): /notes?settings=calendar ohne Sitzung -> /login?next=... mit Query,
nach der Anmeldung zurueck auf Pfad + Query. Kein offener Redirect: fremde Hosts, //, unbekannte Pfade, Sonderzeichen in der
Query und /app/handoff mit Query fallen auf "/". Wegwerf-Konto az-*, raeumt auf.
Umgebung wie die anderen Tests (HK_TEST_BASE, BASE_URL, SESSION_SECRET, Postgres ueber db.py)."""
import html, os, re, sys, time, urllib.parse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import auth  # noqa: E402
from db import connect  # noqa: E402
from standalone import Client  # noqa: E402
from saga.web_auth import _next  # noqa: E402

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
PW = "Anmelde-Ziel-Pass-123"
res = []


def ok(n, c):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n, flush=True)


def cleanup():
    with connect() as c, c:
        c.execute("DELETE FROM users WHERE username LIKE 'az-%'")
        c.execute("DELETE FROM login_fail WHERE key LIKE '%az-%'")


def login_via(path):
    """Ohne Sitzung path oeffnen, der Umleitung zur Anmeldung folgen, anmelden -> (erste Umleitung, Ziel nach der Anmeldung)."""
    w = Client(B, HOST)
    s, loc, _ = w.req("GET", path)
    if s != 303 or not loc.startswith("/login"):
        return loc, None
    s2, loc2, _ = w.post("/login", {"username": "az-user", "password": PW}, src=loc)
    return loc, (loc2 if s2 == 303 else f"status {s2}")


cleanup()
try:
    auth.create_user("az-user", PW, "Anmelde-Ziel")
    # --- Pruefung des Ziels (Einheit) ---------------------------------------------------------------------------------
    for v, want in [("/notes", "/notes"), ("/notes?settings=calendar", "/notes?settings=calendar"),
                    ("/dashboard?a=1&b=x-y", "/dashboard?a=1&b=x-y"), ("/chats?c=%C3%A4", "/chats?c=%C3%A4"),
                    ("//boese.example/notes", "/"), ("https://boese.example/", "/"), ("/notes?x=<script>", "/"),
                    ("/notes?x=a/b", "/"), ("/notes?x=a?b", "/"), ("/notes?x=a#b", "/"), ("/notes?", "/"),
                    ("/app/handoff?x=1", "/"), ("/unbekannt?settings=1", "/"), ("/notes?" + "a" * 401, "/"),
                    ("/notes\\?x=1", "/"), (None, "/"), (["/notes"], "/")]:
        ok(f"_next({v!r:.50}) -> {want}", _next(v) == want)

    # --- Ablauf im Browser-Stil ---------------------------------------------------------------------------------------
    loc, dest = login_via("/notes?settings=calendar")
    ok(f"/notes?settings=calendar ohne Sitzung -> {loc}", loc == "/login?next=/notes%3Fsettings%3Dcalendar")
    ok(f"... nach der Anmeldung zurueck mit Query ({dest})", dest == "/notes?settings=calendar")
    loc, dest = login_via("/notes")
    ok(f"/notes ohne Query wie bisher ({loc} -> {dest})", loc == "/login?next=/notes" and dest == "/notes")
    loc, dest = login_via("/notes?x=a/b")
    ok(f"/notes mit unpassender Query -> Pfad bleibt ({loc} -> {dest})", loc == "/login?next=/notes" and dest == "/notes")
    loc, dest = login_via("/dashboard?tab=heute")
    ok(f"/dashboard?tab=heute -> {dest}", dest == "/dashboard?tab=heute")
    w = Client(B, HOST)
    s, loc, _ = w.req("GET", "/login?next=" + urllib.parse.quote("//boese.example/x", safe=""))
    s2, loc2, _ = w.post("/login", {"username": "az-user", "password": PW}, src="/login?next=%2F%2Fboese.example%2Fx")
    ok(f"fremdes Ziel -> nach der Anmeldung auf / ({loc2})", s2 == 303 and loc2 == "/")
    # Angemeldet: /login?next=... leitet direkt weiter, auch mit Query
    s, loc, _ = w.req("GET", "/login?next=" + urllib.parse.quote("/notes?settings=calendar", safe="/"))
    ok(f"mit Sitzung: /login?next=/notes?settings=calendar -> {loc}", s == 303 and loc == "/notes?settings=calendar")
    # 3490: /raum/anruf ohne Sitzung -> 401-Seite mit Anmelde-Link; nach der Anmeldung zurueck auf /raum/anruf?d=<bid>
    for v, want in [("/raum/anruf?d=" + "a" * 32, "/raum/anruf?d=" + "a" * 32), ("/raum/anruf?d=a/b", "/"), ("/raum/anrufx", "/")]:
        ok(f"_next({v!r:.50}) -> {want}", _next(v) == want)
    w4 = Client(B, HOST)
    s, _, body = w4.req("GET", "/raum/anruf?d=" + "b" * 32)
    m = re.search(r'id="ra-login" data-login="([^"]*)"', body or "")
    lg = html.unescape(m.group(1)) if m else ""
    s2, loc2, _ = w4.post("/login", {"username": "az-user", "password": PW}, src=lg) if lg else (None, None, None)
    ok(f"/raum/anruf ohne Sitzung: 401 mit Anmelde-Link {lg} -> nach der Anmeldung {loc2}",
       s == 401 and lg == "/login?next=/raum/anruf%3Fd%3D" + "b" * 32 and s2 == 303 and loc2 == "/raum/anruf?d=" + "b" * 32)
    # 3490: kaputtes d ohne Sitzung -> ebenfalls die kleine Seite (kein 303: das Fragment #s=... wuerde nach /login mitwandern)
    for dd in ("", "x", "A" * 32, "a" * 31):
        s, loc, body = Client(B, HOST).req("GET", "/raum/anruf?d=" + dd)
        m = re.search(r'id="ra-login" data-login="([^"]*)"', body or "")
        ok(f"/raum/anruf?d={dd!r:.12} ohne Sitzung: 401-Seite statt 303, Ziel /login ({s}, {loc!r})",
           s == 401 and not loc and m and html.unescape(m.group(1)) == "/login" and "ra-root" not in (body or ""))
    # Abmelden mit Ziel samt Query: next bleibt eine Angabe (kein zusaetzlicher Parameter)
    w2 = Client(B, HOST)
    s, loc, _ = w2.req("GET", "/logout?next=" + urllib.parse.quote("/notes?a=1&b=2", safe=""))
    ok(f"Abmelden ohne Sitzung: Ziel samt Query codiert ({loc})", s == 303 and loc == "/login?bye=1&next=/notes%3Fa%3D1%26b%3D2")
    # Abmelden mit Sitzung (fetch, X-Saga): Ziel samt Query ebenso codiert
    s, d = w.api("POST", "/logout?next=" + urllib.parse.quote("/notes?a=1&b=2", safe=""))
    ok(f"Abmelden mit Sitzung: Ziel samt Query codiert ({d})", s == 200 and d.get("next") == "/login?bye=1&next=/notes%3Fa%3D1%26b%3D2")

    # --- Erzwungene 2FA-Einrichtung: "Weiter" auf /security fuehrt zum Ziel samt Query (Rest von 2343) -------------------
    mfa_old = auth.settings(fresh=True).get("mfa")
    auth.save_setting("mfa", {"require": "all", "oidc_mfa": False, "oidc_acr": ""}); time.sleep(5.5)   # 5 s Zwischenspeicher
    for path, want in [("/notes?settings=calendar", "/notes?settings=calendar"), ("/dashboard?tab=heute", "/dashboard?tab=heute"),
                       ("/notes?x=a/b", "/notes")]:
        w3 = Client(B, HOST)
        s, loc, _ = w3.req("GET", path)
        s2, loc2, _ = w3.post("/login", {"username": "az-user", "password": PW}, src=loc)
        s3, _, body = w3.req("GET", "/security")
        m = re.search(r'id="sec-next" href="([^"]*)"', body)
        got = html.unescape(m.group(1)) if m else None
        ok(f"2FA verlangt: {path} -> /security, Weiter -> {got}", s2 == 303 and loc2 == "/security" and s3 == 200 and got == want)
    # 3490: /raum/anruf bei offener Pflicht-2FA: 200-Seite statt 303 /security (das Fragment wandert sonst mit), Ziel /security
    w5 = Client(B, HOST)
    w5.post("/login", {"username": "az-user", "password": PW}, src="/login?next=/raum/anruf%3Fd%3D" + "c" * 32)
    s, loc, body = w5.req("GET", "/raum/anruf?d=" + "c" * 32)
    m = re.search(r'id="ra-login" data-login="([^"]*)"', body or "")
    ok(f"/raum/anruf bei Pflicht-2FA: 200-Seite statt 303 ({s}, {loc!r}), Ziel {m and m.group(1)}",
       s == 200 and not loc and m and html.unescape(m.group(1)) == "/security" and "ra-root" not in (body or ""))
finally:
    try:
        auth.save_setting("mfa", mfa_old if isinstance(mfa_old, dict) else {"require": "none", "oidc_mfa": False, "oidc_acr": ""})
    except NameError:
        pass
    cleanup()
print(f"{sum(res)}/{len(res)} ok")
sys.exit(0 if all(res) else 1)
