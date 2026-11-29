"""Klassische Formulare und 'Origin: null' (Bugs-DB 2484): Chrome schickt bei Referrer-Policy no-referrer (SEC_HEADERS)
beim Formular-POST 'Origin: null'. Das eigene Formular darf daran nicht scheitern, 'null' allein darf aber nie reichen
(auch eine fremde Seite im sandbox-iframe sendet null). Geprueft:
- saga.core.form_site_ok (Einheit, die Regel der OAuth-Zustimmung): null nur ohne Widerspruch von Sec-Fetch-Site,
  fremde Origin und cross-site/same-site immer abgelehnt.
- Hauptseite /login und /logout (saga.web_auth, CSRF-Token der Sitzung) sowie Admin-Bereich /login (admin._form):
  null + same-origin + gueltiges Token -> ok; null ohne Token -> abgelehnt; fremde Origin ohne Token -> abgelehnt.
Die OAuth-Zustimmung selbst pruefen tests/mcp_oauth.py und tests/mcp_oauth_proben.py (part_origin).
Wegwerf-Konten fo-*, raeumt auf. Umgebung: HK_TEST_BASE, HK_TEST_ADMIN, BASE_URL, Postgres ueber db.py.
Aufruf (saga-test): PYTHONPATH=tests/pgshim:. python tests/formular_origin.py"""
import http.client
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402

db.wait_ready()
import auth  # noqa: E402
from db import connect  # noqa: E402
from saga.core import form_site_ok  # noqa: E402

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
AD = urllib.parse.urlparse(os.environ.get("HK_TEST_ADMIN", "http://127.0.0.1:8098"))
BASE = os.environ["BASE_URL"].rstrip("/")
HOST = urllib.parse.urlparse(BASE).netloc
EVIL = "https://boese.example"
PW = "Formular-Origin-Pass-123"
U, UA = "fo-user", "fo-admin"
SAME = {"Origin": "null", "Sec-Fetch-Site": "same-origin"}
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c or info == "" else f"-> {str(info)[:300]}", flush=True)


class Hdrs:
    """Attrappe fuer request.headers (Kleinbuchstaben wie bei Starlette)."""

    def __init__(self, h):
        self.headers = {k.lower(): v for k, v in h.items()}


class Browser:
    """Cookies mitfuehren, Formulare mit frei waehlbaren Koepfen (Origin, Sec-Fetch-Site) senden."""

    def __init__(self, base, host=None):
        self.base, self.host, self.ck = base, host, {}

    def req(self, m, p, form=None, headers=None, api=False):
        c = http.client.HTTPConnection(self.base.hostname, self.base.port, timeout=30)
        h = {"Host": self.host or self.base.netloc, "Accept-Language": "de"}
        if self.ck:
            h["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.ck.items())
        body = None
        if form is not None:
            body = urllib.parse.urlencode(form)
            h["Content-Type"] = "application/x-www-form-urlencoded"
        if api:
            h["X-Saga"] = "1"
        h.update(headers or {})
        c.request(m, p, body=body, headers=h)
        r = c.getresponse()
        raw = r.read()
        for sc in r.msg.get_all("set-cookie") or []:
            k, v = sc.split(";")[0].split("=", 1)
            if v in ("", '""') or "max-age=0" in sc.lower() or "expires=thu, 01 jan 1970" in sc.lower():
                self.ck.pop(k, None)
            else:
                self.ck[k] = v
        c.close()
        return r.status, r.getheader("location") or "", raw.decode("utf-8", "replace")

    def csrf(self, path):
        _, _, html = self.req("GET", path)
        m = re.search(r'name="csrf" value="([^"]+)"', html)
        return m.group(1) if m else ""


def cleanup():
    with connect() as c, c:
        c.execute("DELETE FROM users WHERE username LIKE 'fo-%'")
        c.execute("DELETE FROM login_fail WHERE key LIKE '%fo-%'")


def main_login(headers, token=True, user=U):
    """Hauptseite: /login oeffnen (Sitzung + Token), Formular mit den Koepfen senden -> (Browser, status, location)."""
    w = Browser(B, HOST)
    tok = w.csrf("/login")
    f = {"username": user, "password": PW}
    if token:
        f["csrf"] = tok
    s, loc, _ = w.req("POST", "/login", form=f, headers=headers)
    return w, s, loc


def logged_in(w):
    return w.req("GET", "/api/account", api=True)[0] == 200


def admin_login(headers, token=True):
    a = Browser(AD)
    tok = a.csrf("/login")
    f = {"username": UA, "password": PW}
    if token:
        f["csrf"] = tok
    s, loc, _ = a.req("POST", "/login", form=f, headers=headers)
    return a, s, loc


def admin_in(a):
    return a.req("GET", "/users")[0] == 200


# --- Einheit: die gemeinsame Regel ---------------------------------------------------------------------------------
for name, h, want in [
        ("ohne Koepfe (aeltere Browser, Werkzeuge)", {}, True),
        ("eigene Origin + same-origin", {"Origin": BASE, "Sec-Fetch-Site": "same-origin"}, True),
        ("eigene Origin gross + Schraegstrich", {"Origin": BASE.upper() + "/"}, True),
        ("Origin null + same-origin", SAME, True),
        ("Origin null + none (Nutzer-Navigation)", {"Origin": "null", "Sec-Fetch-Site": "none"}, True),
        ("Origin null ohne Sec-Fetch-Site (Token entscheidet)", {"Origin": "null"}, True),
        ("Origin null + cross-site (sandbox-iframe)", {"Origin": "null", "Sec-Fetch-Site": "cross-site"}, False),
        ("Origin null + same-site (Nachbar-Subdomain)", {"Origin": "null", "Sec-Fetch-Site": "same-site"}, False),
        ("fremde Origin ohne Sec-Fetch-Site", {"Origin": EVIL}, False),
        ("fremde Origin + same-origin (widerspruechlich)", {"Origin": EVIL, "Sec-Fetch-Site": "same-origin"}, False),
        ("Nachbar-Port als Origin", {"Origin": BASE + ":1"}, False),
        ("ohne Origin + cross-site", {"Sec-Fetch-Site": "cross-site"}, False)]:
    ok(f"form_site_ok: {name} -> {want}", form_site_ok(Hdrs(h)) is want)
ok("form_site_ok: anderes base (Admin-Port) wird beachtet",
   form_site_ok(Hdrs({"Origin": "http://adm.example:9"}), "http://adm.example:9")
   and not form_site_ok(Hdrs({"Origin": BASE}), "http://adm.example:9"))

cleanup()
try:
    auth.create_user(U, PW, "Formular Origin")
    auth.create_user(UA, PW, "Formular Origin Admin", is_admin=True)

    # --- Hauptseite: Anmelden -----------------------------------------------------------------------------------------
    w, s, loc = main_login(SAME)
    ok(f"/login: Origin null + same-origin + Token -> angemeldet ({s} {loc})", s == 303 and logged_in(w))
    w2, s, _ = main_login({"Origin": "null"})
    ok(f"/login: Origin null ohne Sec-Fetch-Site + Token -> angemeldet ({s})", s == 303 and logged_in(w2))
    x, s, _ = main_login(SAME, token=False)
    ok(f"/login: Origin null + same-origin ohne Token -> abgelehnt ({s})", s == 400 and not logged_in(x))
    x, s, _ = main_login({"Origin": "null", "Sec-Fetch-Site": "cross-site"}, token=False)
    ok(f"/login: Origin null + cross-site ohne Token -> abgelehnt ({s})", s == 400 and not logged_in(x))
    x, s, _ = main_login({"Origin": EVIL, "Sec-Fetch-Site": "cross-site"}, token=False)
    ok(f"/login: fremde Origin ohne Token -> abgelehnt ({s})", s == 400 and not logged_in(x))
    x, s, _ = main_login({"Origin": EVIL}, token=False)
    ok(f"/login: fremde Origin ohne Sec-Fetch-Site, ohne Token -> abgelehnt ({s})", s == 400 and not logged_in(x))

    # --- Hauptseite: Abmelden (Formular) ------------------------------------------------------------------------------
    tok = w.csrf("/logout")
    s, loc, _ = w.req("POST", "/logout", form={}, headers=SAME)
    ok(f"/logout: Origin null + same-origin ohne Token -> Rueckfrage, bleibt angemeldet ({s} {loc})",
       s == 303 and loc == "/logout" and logged_in(w))
    s, loc, _ = w.req("POST", "/logout", form={"csrf": "falsch"}, headers={"Origin": EVIL, "Sec-Fetch-Site": "cross-site"})
    ok(f"/logout: fremde Origin ohne gueltiges Token -> bleibt angemeldet ({s} {loc})", loc == "/logout" and logged_in(w))
    s, loc, _ = w.req("POST", "/logout", form={"csrf": tok}, headers=SAME)
    ok(f"/logout: Origin null + same-origin + Token -> abgemeldet ({s} {loc})",
       s == 303 and loc.startswith("/login?bye=1") and not logged_in(w))

    # --- Admin-Bereich: Anmelden --------------------------------------------------------------------------------------
    a, s, loc = admin_login(SAME)
    ok(f"Admin /login: Origin null + same-origin + Token -> angemeldet ({s} {loc})", s == 303 and admin_in(a))
    a2, s, _ = admin_login(SAME, token=False)
    ok(f"Admin /login: Origin null + same-origin ohne Token -> abgelehnt ({s})", s == 400 and not admin_in(a2))
    a3, s, _ = admin_login({"Origin": "null", "Sec-Fetch-Site": "cross-site"}, token=False)
    ok(f"Admin /login: Origin null + cross-site ohne Token -> abgelehnt ({s})", s == 400 and not admin_in(a3))
    a4, s, _ = admin_login({"Origin": EVIL, "Sec-Fetch-Site": "cross-site"}, token=False)
    ok(f"Admin /login: fremde Origin ohne Token -> abgelehnt ({s})", s == 400 and not admin_in(a4))
    # Admin-Formular nach der Anmeldung (Abmelden): ohne Token bleibt die Sitzung
    a.req("POST", "/logout", form={}, headers=SAME)
    ok("Admin /logout: Origin null ohne Token -> bleibt angemeldet", admin_in(a))
    s, loc, _ = a.req("POST", "/logout", form={"csrf": a.csrf("/")}, headers=SAME)
    ok(f"Admin /logout: Origin null + same-origin + Token -> abgemeldet ({s} {loc})", not admin_in(a))
finally:
    cleanup()
print(f"{sum(res)}/{len(res)} ok")
sys.exit(0 if all(res) else 1)
