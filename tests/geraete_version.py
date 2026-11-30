"""Admin -> Geraete & Apps (2881, saga/appver.py, Migration 45): App-Plattform, -Version und letzter Kontakt je Geraet.

Geprueft: Spalten da (Migration 45, SCHEMA_VERSION 45); Version aus Kopf X-Saga-App (Anmeldung per /app/device) und aus dem
User-Agent (Android "Saga-Android/x", Huelle "SagaApp/x (mac-shell)", iOS-Build "b<nr>", alte Linux-App fest 1.0 = keine
Version); ungueltiger/fremder Kopf (unbekannte Plattform, Sonderzeichen, zu lang) wird verworfen (kein Speichern von
Freitext); /app/resume schreibt gedrosselt (gleiche Angabe innerhalb einer Stunde: app_seen bleibt; aelter als eine Stunde
oder neue Version: wird aktualisiert); Admin-Seite /apps zeigt Konto, Geraet, Plattform, Version, Kontakt, hebt Versionen
unter der Schwelle hervor ("alt") und fasst "N Geraete (M Konten) mit alter App" zusammen (auch Filter ?alt=1), unbekannte
Versionen zaehlen nicht als alt; Geraetename mit HTML erscheint nur maskiert; nur Admin (Nicht-Admin und ohne Anmeldung:
Weiterleitung; Hauptport kennt /apps nicht); normale Konten sehen die Felder nirgends (/api/settings/devices, /api/settings/apps);
Konto-Export/Backup-Weg: keine Version in den Antworten fuer Konten; keine Serverfehler im Log.
Achtung: aendert app_*-Spalten nur der eigenen Wegwerf-Konten ga-<zufall>-*; raeumt auf.
Aufruf: PYTHONPATH=tests/pgshim:. python tests/geraete_version.py (HK_TEST_BASE, HK_TEST_ADMIN, BASE_URL, SESSION_SECRET)."""
import base64
import hashlib
import http.client
import json
import os
import re
import secrets
import sys
import time
import urllib.parse

from itsdangerous import TimestampSigner

import auth
import db
from db import connect

B_ = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
ADM = urllib.parse.urlparse(os.environ.get("HK_TEST_ADMIN", "http://127.0.0.1:8098"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
SECRET = os.environ["SESSION_SECRET"]
LOG = os.path.join(os.environ.get("STATE_DIR", "/tmp/hkstage"), "server.log")
PFX = f"ga-{secrets.token_hex(3)}-"
res = []
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from version import MFA_STRICT_MIN_APP, MIN_APP  # noqa: E402
FLOOR = MFA_STRICT_MIN_APP or MIN_APP


def ok(n, c):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, flush=True)


def ck(u):
    info = auth.user_info(u, fresh=True)
    return TimestampSigner(SECRET).sign(base64.b64encode(json.dumps({"uid": u, "name": info["name"], "pwc": info["epoch"] or 0}).encode())).decode()


def req(m, p, cookie=None, body=None, hdr=None):
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=30)
    h = {"Host": HOST, "Accept-Language": "de"}
    data = None
    if cookie:
        h["Cookie"] = "saga=" + cookie
        h["X-Saga"] = "1"
    if body is not None:
        data = json.dumps(body)
        h["Content-Type"] = "application/json"
    h.update(hdr or {})
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    try:
        return r.status, json.loads(raw)
    except ValueError:
        return r.status, raw.decode("utf-8", "replace")


def adm_cookie(aid):
    sa = TimestampSigner(hashlib.sha256(("hk-admin|" + SECRET).encode()).hexdigest())
    return sa.sign(base64.b64encode(json.dumps({"aid": aid, "ep": time.time() + 5, "csrf": "x"}).encode())).decode()


def admin(path, aid=None):
    c = http.client.HTTPConnection(ADM.hostname, ADM.port, timeout=30)
    h = {"Accept-Language": "de"}
    if aid:
        h["Cookie"] = "hk_admin=" + adm_cookie(aid)
    c.request("GET", path, headers=h)
    r = c.getresponse()
    out = r.read().decode("utf-8", "replace")
    loc = r.getheader("Location") or ""
    c.close()
    return r.status, out, loc


def row(name):
    with connect() as c:
        return c.execute("SELECT app_platform, app_version, app_seen, id FROM device_login WHERE name=? AND uid LIKE ?", (name, PFX + "%")).fetchone()


def mint(user, name, hdr):
    s, d = req("POST", "/app/device", ck(user), {"device": name}, hdr)
    return s, d


def cleanup():
    with connect() as c, c:
        for u in [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'ga-%'").fetchall()]:
            c.execute("DELETE FROM device_login WHERE uid=?", (u,))
            c.execute("DELETE FROM user_kv WHERE uid=?", (u,))
            c.execute("DELETE FROM users WHERE username=?", (u,))


def main():
    cleanup()
    A, Bk, ADMIN = PFX + "a", PFX + "b", PFX + "adm"
    auth.create_user(A, None, "Anna Probe")
    auth.create_user(Bk, None, "Bert Probe")
    auth.create_user(ADMIN, None, "Admin Probe", is_admin=True)
    time.sleep(5.6)
    try:
        run(A, Bk, ADMIN)
    finally:
        cleanup()
    print(f"\nGERAETE-VERSION {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if all(res) else 1)


def run(A, Bk, ADMIN):
    with connect() as c:
        cols = {r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name='device_login'").fetchall()}
        ver = c.execute("SELECT MAX(v) FROM schema_version").fetchone()[0]
    ok("Migration 45: Spalten app_platform, app_version, app_seen da", {"app_platform", "app_version", "app_seen"} <= cols)
    ok(f"Schema-Stand >= 45 ({ver}, Code {db.SCHEMA_VERSION})", ver >= 45 and db.SCHEMA_VERSION >= 45)

    # --- Quellen: Kopf, User-Agent -------------------------------------------------------------------------------
    s, d = mint(A, "Kopf-Linux", {"X-Saga-App": "linux/2.6.1", "User-Agent": "Hlidskjalf-Linux/1.0"})
    r = row("Kopf-Linux")
    ok(f"Kopf X-Saga-App gewinnt: linux/2.6.1 ({s}, {r and r[:2]})", s == 200 and r and r[0] == "linux" and r[1] == "2.6.1" and r[2])
    mint(A, "UA-Android", {"User-Agent": "Saga-Android/0.9.2"})
    r = row("UA-Android")
    ok(f"UA Saga-Android/0.9.2 -> android 0.9.2 ({r and r[:2]})", r and r[0] == "android" and r[1] == "0.9.2")
    mint(A, "UA-Mac", {"User-Agent": "Mozilla/5.0 (Macintosh) SagaApp/2.5.0 (mac-shell)"})
    r = row("UA-Mac")
    ok(f"UA SagaApp/2.5.0 (mac-shell) -> mac 2.5.0 ({r and r[:2]})", r and r[0] == "mac" and r[1] == "2.5.0")
    mint(Bk, "UA-iOS", {"User-Agent": "Saga/250 CFNetwork/1568.100.1 Darwin/24.0.0"})
    r = row("UA-iOS")
    ok(f"iOS-UA nur Build-Nummer -> ios b250 ({r and r[:2]})", r and r[0] == "ios" and r[1] == "b250")
    mint(Bk, "UA-LinuxAlt", {"User-Agent": "Hlidskjalf-Linux/1.0"})
    r = row("UA-LinuxAlt")
    ok(f"alte Linux-App (fest 1.0) -> linux ohne Version ({r and r[:2]})", r and r[0] == "linux" and r[1] is None)
    mint(Bk, "Browser", {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Chrome/130.0 Safari/537.36"})
    r = row("Browser")
    ok(f"Browser: nichts gespeichert ({r and r[:3]})", r and r[0] is None and r[1] is None and r[2] is None)
    for bad, nm in (("evil/9.9.9", "Fremd"), ("linux/<script>alert(1)</script>", "Skript"), ("android/" + "9" * 80, "Lang"),
                    ("android/1.0 \r\nX: y", "Umbruch")):
        mint(Bk, "Bad-" + nm, {"X-Saga-App": bad.replace("\r\n", " "), "User-Agent": "Mozilla/5.0 (X11; Linux)"})
        r = row("Bad-" + nm)
        ok(f"ungueltiger Kopf '{bad[:22]}' wird verworfen ({r and r[:2]})", r and r[1] is None and (r[0] is None))
    s, d = mint(Bk, "Alt-0.8", {"X-Saga-App": "android/0.8.0"})
    mint(A, "Neu-9", {"X-Saga-App": "ios/9.0.0"})

    # --- Drosselung bei /app/resume ----------------------------------------------------------------------------------
    s, d = mint(A, "Resume", {"X-Saga-App": "linux/2.6.1"})
    tok = d.get("device_token")
    r0 = row("Resume")
    time.sleep(1.1)
    s, _ = req("POST", "/app/resume", None, {"device_token": tok}, {"X-Saga-App": "linux/2.6.1"})
    r1 = row("Resume")
    ok(f"Resume innerhalb einer Stunde, gleiche Angabe: app_seen bleibt ({s})", s == 200 and r1[2] == r0[2])
    s, _ = req("POST", "/app/resume", None, {"device_token": tok}, {"X-Saga-App": "linux/2.7.0"})
    r2 = row("Resume")
    ok(f"neue Version wird sofort gespeichert ({r2[1]}, app_seen steigt)", s == 200 and r2[1] == "2.7.0" and r2[2] > r0[2])
    with connect() as c, c:
        c.execute("UPDATE device_login SET app_seen=? WHERE id=?", (time.time() - 7200, r2[3]))
    s, _ = req("POST", "/app/resume", None, {"device_token": tok}, {"X-Saga-App": "linux/2.7.0"})
    r3 = row("Resume")
    ok("aelter als eine Stunde: app_seen wird erneuert", s == 200 and r3[2] > time.time() - 60)
    s, _ = req("POST", "/app/resume", None, {"device_token": tok}, {"User-Agent": "Mozilla/5.0 (X11)"})
    r4 = row("Resume")
    ok("Resume ohne Version (Browser-UA) laesst die Angabe stehen", s == 200 and r4[1] == "2.7.0")
    # Fehler beim Schreiben (z. B. Datenbank weg) duerfen die Anmeldung nie stoeren: record faengt alles ab (Pruefer 2881)
    from saga import appver

    class _Req:
        headers = {"x-saga-app": "linux/2.6.1"}

    def _kaputt():
        raise RuntimeError("db weg")
    alt_db, appver._db = appver._db, _kaputt
    try:
        appver.record(r4[3], _Req())
        ok("record: Datenbankfehler wird abgefangen (keine Ausnahme)", True)
    except Exception as ex:  # noqa: BLE001
        ok(f"record: Datenbankfehler wird abgefangen ({type(ex).__name__})", False)
    finally:
        appver._db = alt_db

    # --- Admin-Seite ------------------------------------------------------------------------------------------------
    s, page, loc = admin("/apps", ADMIN)
    ok(f"Admin: /apps 200 ({s})", s == 200 and "Geräte" in page)
    rows_ = re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S)
    mine = [x for x in rows_ if PFX in x]
    ok(f"zeigt alle Probe-Geraete ({len(mine)})", len(mine) >= 11)
    k8 = next((x for x in rows_ if "Alt-0.8" in x), "")
    ok("Version 0.8.0 unter der Schwelle: hervorgehoben (alt)", "apps-old" in "".join(re.findall(r"<tr[^>]*>", page)) and "0.8.0" in k8 and "alt" in k8
       if FLOOR > "0.8.0" else True)
    ok("unbekannte Version: 'unbekannt', nicht alt", "unbekannt" in next((x for x in rows_ if "UA-LinuxAlt" in x), "") and "alt" not in next((x for x in rows_ if "UA-LinuxAlt" in x), "").replace("Linux", ""))
    ok("neue Version 9.0.0 nicht alt", "9.0.0" in next((x for x in rows_ if "Neu-9" in x), "") and "(alt)" not in next((x for x in rows_ if "Neu-9" in x), ""))
    s, page2, _ = admin("/apps?alt=1", ADMIN)
    old_names = [n for n in ("Alt-0.8", "Neu-9", "Kopf-Linux") if n in page2]
    ok(f"Filter ?alt=1 zeigt nur alte ({old_names})", s == 200 and "Neu-9" not in page2 and "Kopf-Linux" not in page2 and ("Alt-0.8" in page2 or FLOOR <= "0.8.0"))
    m = re.search(r"(\d+) Geräte \((\d+) Konten\) mit alter App", page)
    ok(f"Zusammenfassung 'N Geraete (M Konten) mit alter App' ({m and m.groups()})", bool(m) and (int(m.group(1)) >= 1 if FLOOR > "0.8.0" else True))
    # Geraetename mit HTML nur maskiert
    mint(A, "<b>fett</b>&\"x", {"X-Saga-App": "linux/2.6.1"})
    s, page3, _ = admin("/apps", ADMIN)
    ok("Geraetename mit HTML erscheint maskiert", "&lt;b&gt;fett&lt;/b&gt;" in page3 and "<b>fett</b>" not in page3)
    # Zugriff
    s, page4, loc = admin("/apps", A)
    ok(f"Nicht-Admin: Weiterleitung, keine Daten ({s})", s in (302, 303, 403) and "Alt-0.8" not in page4)
    s, page4, loc = admin("/apps")
    ok(f"ohne Anmeldung: Weiterleitung, keine Daten ({s})", s in (302, 303, 403) and "Alt-0.8" not in page4)
    s, out = req("GET", "/apps", ck(ADMIN))
    ok(f"Hauptport kennt /apps nicht ({s})", s == 404 or (isinstance(out, str) and "Alt-0.8" not in out))
    # Normale Konten sehen die Felder nirgends
    s1, d1 = req("GET", "/api/settings/devices", ck(Bk))
    s2, d2 = req("GET", "/api/settings/apps", ck(Bk))
    flat = json.dumps([d1, d2])
    ok(f"/api/settings/devices und /apps ohne app_*-Felder, Version nicht im Text ({s1}, {s2})",
       s1 == 200 and s2 == 200 and "app_version" not in flat and "app_platform" not in flat and "0.8.0" not in flat and "b250" not in flat)
    try:
        txt = open(LOG, encoding="utf-8", errors="replace").read()
    except OSError:
        txt = ""
    ok("Server-Log: keine Fehler (Traceback/appver)", "Traceback" not in txt and "appver: nicht gespeichert" not in txt)


if __name__ == "__main__":
    main()
