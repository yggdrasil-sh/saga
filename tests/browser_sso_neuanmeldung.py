"""Browser: Knopf "Neu anmelden" im Token-Dialog fuer SSO-Konten (3509, static/apitokens.js) - braucht die OIDC-Attrappe (Art sso).

SSO-Konto mit alter Anmeldung -> Einstellungen > API -> "Token erzeugen" -> 403 reauth -> Bestaetigungs-Kasten mit Hinweis
(15 Minuten), "Neu anmelden" und "Abbrechen" (kein Passwortfeld). "Abbrechen" schliesst den Kasten; "Neu anmelden" fuehrt
nach /login/sso?reauth=1&next=/notes?settings=api (Rueckkehr in die Einstellungen). Den weiteren Weg (Anbieter, auth_time,
Rueckkehr) prueft tests/sso_neuanmeldung.py. Keine Fehler in der Konsole.
Python-Playwright (Chromium). Wegwerf-Konten st-bn-*, raeumt auf."""
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright

import auth
from db import connect
from sso_neuanmeldung import IDP, cookie, idp_login
from standalone import AD, PW, Client, cleanup, main_client, res, restore_settings, snapshot_settings

BASE = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099").rstrip("/")


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c or info == "" else f"-> {str(info)[:300]}", flush=True)


def main():
    cleanup()
    auth.create_user("st-bn-admin", PW, "Admin", is_admin=True)
    adm = Client(AD)
    ok("Admin-Login", adm.post("/login", {"username": "st-bn-admin", "password": PW})[0] == 303)
    adm.post("/settings/oidc", {"enabled": "1", "issuer": IDP, "client_id": "saga", "client_secret": "test-secret",
                                "scopes": "openid profile email", "username_claim": "preferred_username", "name_claim": "name",
                                "email_claim": "email", "groups_claim": "groups", "label": "Mit Test-SSO anmelden",
                                "auto_create": "1", "verify_tls": "1", "action": "save"})
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO setting (k, v) VALUES ('api', ?)", (json.dumps({"enabled": True, "webhooks": True}),))
    auth._settings_cache["v"] = None
    time.sleep(6)                                    # Einstellungen sind im Server 5 s zwischengespeichert
    s, loc, _ = idp_login(main_client(), {"preferred_username": "st-bn-sso", "name": "SSO Browser"}, "sub-bn")
    ok(f"SSO-Konto angelegt ({s})", s == 303)

    with sync_playwright() as pw:
        br = pw.chromium.launch()
        ctx = br.new_context(viewport={"width": 1280, "height": 900}, locale="de-DE")
        ctx.add_cookies([{"name": "saga", "value": cookie("st-bn-sso", login_at=int(time.time()) - 3600),
                          "domain": urllib.parse.urlparse(BASE).hostname, "path": "/"}])
        p = ctx.new_page()
        errs, hit = [], []
        p.on("pageerror", lambda e: errs.append(str(e)))
        # nur den Aufbruch festhalten - den weiteren Weg ueber den Anbieter prueft sso_neuanmeldung.py
        p.route(re.compile(r".*/login/sso.*"), lambda r: (hit.append(r.request.url),
                                                         r.fulfill(status=200, content_type="text/html", body="<p id=bye>sso</p>")))
        p.goto(BASE + "/notes?settings=api")
        p.wait_for_selector(".api-create", timeout=15000)
        p.fill(".api-name", "Browser")
        p.locator(".api-scopes .sp-seg-o:has(input[value=\"read:pages\"])").click()
        p.click(".api-create")
        p.wait_for_selector("#hk-api-tokens .mfa-confirm .api-reauth-login", timeout=10000)
        box = p.locator("#hk-api-tokens .mfa-confirm")
        txt = box.inner_text()
        ok("SSO, Anmeldung alt: Kasten mit 'Neu anmelden' und Hinweis 15 Minuten, kein Passwortfeld",
           "15 Minuten" in txt and box.locator("input[type=password]").count() == 0 and "ab- und wieder anmelden" not in txt, txt)
        box.get_by_role("button", name="Abbrechen").click()
        p.wait_for_timeout(300)
        ok("Abbrechen schliesst den Kasten, kein Token", box.is_hidden() and p.locator(".api-newtok").count() == 0)
        p.click(".api-create")
        p.wait_for_selector("#hk-api-tokens .mfa-confirm .api-reauth-login", timeout=10000)
        p.click("#hk-api-tokens .mfa-confirm .api-reauth-login")
        p.wait_for_selector("#bye", timeout=10000)
        want = BASE + "/login/sso?reauth=1&next=" + urllib.parse.quote("/notes?settings=api", safe="")
        ok("Neu anmelden -> /login/sso?reauth=1 mit Rueckkehr in die Einstellungen (API)", hit[:1] == [want], hit)
        ok("keine Fehler in der Konsole", not errs, errs)
        br.close()


if __name__ == "__main__":
    snap = snapshot_settings()
    try:
        main()
    except Exception as ex:  # noqa: BLE001
        import traceback; traceback.print_exc(); ok(f"Abbruch: {ex}", False)
    finally:
        with connect() as cn, cn:
            cn.execute("DELETE FROM user_kv WHERE k LIKE 'oidc.idt.%' AND uid LIKE 'st-bn-%'")
        cleanup()
        restore_settings(snap)
    print(f"\nBROWSER-SSO-NEUANMELDUNG {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
