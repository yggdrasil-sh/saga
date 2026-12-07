"""Browser: Echo-Dots in Einstellungen > Raumdisplays (Bugs-DB 3255, static/echo.js + static/raumdisplay.js) gegen die
Attrappe tests/fakeechomuse.py (startet diese Reihe im Prozess, Loopback).

- Abschnitt "Echo-Dots" mit dem wartenden Dot (Seriennummer, Firmware), Freigeben fragt mit dem Hinweis zur Aufnahme nach;
  danach steht der Echo als Karte da (Geraet Echo-Dot, Knopf Entfernen, kein Layout-Block).
- Block "Echo": Seriennummer, "Wo bist du?" gesperrt (2.27), Einstellungen laden; Lautstaerke speichern -> beim Controller.
- Block "Assistent" ohne Bildschirm-Felder (Erscheinungsbild, Aktivierungswort des Displays).
- Name und Raum -> Label beim Controller. Entfernen mit Rueckfrage -> beim Controller wieder wartend.
- 3274: Dot beim Controller schon freigegeben -> "Übernehmen" mit Raum aus dem Label; Sendspin einschalten und speichern ->
  der Token-Knopf erscheint OHNE Neuladen, das Token kommt (und erst nach dem Speichern, vorher ein Hinweis).
- Schmale Ansicht (390 px): kein waagerechtes Scrollen. Fehlerfrei in der Konsole.
Python-Playwright (Chromium). Wegwerf-Konto ebw-a; raeumt auf.
Aufruf (Testumgebung): tools/testumgebung/umgebung.sh lauf server <slot> browser_echo.py"""
import base64
import http.client
import json
import os
import re
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakeechomuse as F  # noqa: E402
import httpx  # noqa: E402
from itsdangerous import TimestampSigner  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

import auth  # noqa: E402
from db import connect  # noqa: E402
from saga import echo, echo_geraete  # noqa: E402,F401

BASE = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099")
B_ = urllib.parse.urlparse(BASE)
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
A = "ebw-a"
D1 = "G0TESTW000000001"
D2 = "G0TESTW000000002"
FURL = f"http://127.0.0.1:{F.PORT}"
res = []


def ok(n, c, info=""):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:500], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 600, "lo": "x"}).encode())).decode()


def fake(pfad, body=None):
    if body is None:
        return httpx.get(FURL + pfad, timeout=20, trust_env=False).json()
    return httpx.post(FURL + pfad, json=body, timeout=20, trust_env=False).json()


def fdev():
    return fake("/_fake/zustand")["roh"].get(D1) or {}


def pg_rows(sql, args=()):
    with connect() as c:
        return c.execute(sql, args).fetchall()


def open_settings(pg):
    pg.goto(BASE + "/dashboard?settings=raumdisplay")
    pg.wait_for_selector(".hk-dialog-set", timeout=15000)
    pg.wait_for_selector(".hk-rd-echo", timeout=15000)
    pg.wait_for_timeout(300)


def cleanup():
    from saga.userdata import delete_user_data
    if auth.get_user(A):
        delete_user_data(A, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "echo_geraet", "echo_timer", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'ebw-%'")


def szene(pg):
    sec = pg.locator(".hk-rd-echo")
    ok("Abschnitt Echo-Dots mit Ueberschrift", "Echo-Dots" in sec.locator("h4").first.inner_text())
    karte = sec.locator(".hk-rd-card").first
    t = karte.inner_text()
    ok(f"wartender Dot: Seriennummer, Firmware, wartet auf Freigabe ({t[:200]!r})", D1 in t and "v2.19.0" in t and "wartet auf Freigabe" in t, t)
    karte.locator("input").first.fill("Küche")
    karte.get_by_role("button", name="Freigeben").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    frage = pg.locator(".hk-ask").inner_text()
    ok("Freigeben fragt nach, mit Hinweis zur Aufnahme", "Aufnahme" in frage and "Kontingent" in frage, frage)
    pg.locator(".hk-ask .btn-primary").click()
    pg.wait_for_selector(".hk-rd-card[aria-label='Küche']", timeout=10000)
    r = pg_rows("SELECT id, art FROM raum_device WHERE uid=?", (A,))
    ok(f"Saga: Raumgeraet art echo ({r})", len(r) == 1 and r[0][1] == "echo", r)
    ok("Controller: freigegeben mit Label Küche", fdev().get("approved") is True and fdev().get("label") == "Küche", fdev())
    did = r[0][0]
    c = pg.locator(".hk-rd-card[aria-label='Küche']")
    meta = c.locator(".hk-rd-meta").first.inner_text()
    ok(f"Karte: Geraet Echo-Dot, Knopf Entfernen, kein Layout ({meta!r})", "Echo-Dot" in meta
       and c.get_by_role("button", name="Entfernen").count() == 1
       and c.locator("details.hk-rd-blk > summary", has_text=re.compile(r"^Layout$")).count() == 0, meta)
    # Block Echo
    c.locator("details.hk-rd-blk > summary", has_text=re.compile(r"^Echo$")).click()
    c.locator(".hk-rd-echo-cfg h5").wait_for(timeout=10000)
    blk = c.locator("details.hk-rd-blk", has=pg.locator("summary", has_text=re.compile(r"^Echo$")))
    bt = blk.inner_text()
    wo = blk.get_by_role("button", name="Wo bist du?")
    ok(f"Block Echo: Seriennummer, 'Wo bist du?' gesperrt mit Grund ({wo.get_attribute('title')})", D1 in bt and wo.is_disabled()
       and "2.28" in (wo.get_attribute("title") or ""), bt[:300])
    rng = blk.locator("input[type=range]").first
    rng.evaluate("e => { e.value = '40'; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    blk.locator(".hk-rd-echo-cfg").get_by_role("button", name="Speichern").click()
    blk.locator(".hk-rd-echo-cfg .hk-status.ok").wait_for(timeout=10000)
    ok("Lautstaerke 40 beim Controller", fdev().get("config", {}).get("startupVolume") == 40, fdev().get("config"))
    # Assistent ohne Bildschirm-Felder
    c.locator("details.hk-rd-blk > summary", has_text=re.compile(r"^Assistent$")).click()
    asb = c.locator("details.hk-rd-blk", has=pg.locator("summary", has_text=re.compile(r"^Assistent$")))
    asb.get_by_role("button", name="Speichern").wait_for(timeout=10000)
    at = asb.inner_text()
    ok("Assistent: Name/Tonfall/Sprache, ohne Erscheinungsbild und Display-Aktivierungswort",
       "Tonfall" in at and "Sprache" in at and "Erscheinungsbild" not in at and "Hey Saga" not in at, at[:400])
    # Name und Raum
    c.locator("details.hk-rd-blk > summary", has_text=re.compile(r"^Name und Raum$")).click()
    nb = c.locator("details.hk-rd-blk", has=pg.locator("summary", has_text=re.compile(r"^Name und Raum$")))
    nb.locator(f"#hk-rd-{did}-raum").fill("Wohnzimmer")
    nb.get_by_role("button", name="Speichern").click()
    # die Karte heisst danach anders (aria-label = Name) - Block ueber das Feld finden
    pg.locator(f"#hk-rd-{did}-raum").locator("xpath=ancestor::details[1]").locator(".hk-status.ok").wait_for(timeout=10000)
    ok("Raum Wohnzimmer -> Label beim Controller", fdev().get("label") == "Wohnzimmer", fdev().get("label"))
    # Entfernen
    c = pg.locator(".hk-rd-card[aria-label='Wohnzimmer']")
    c.get_by_role("button", name="Entfernen").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    ok("Entfernen fragt nach, mit Namen", "Wohnzimmer" in pg.locator(".hk-ask").inner_text())
    pg.locator(".hk-ask .btn:not(.btn-destr)").click()
    pg.wait_for_timeout(400)
    ok("Abbrechen: Echo bleibt (Saga und Controller)", pg_rows("SELECT 1 FROM raum_device WHERE uid=?", (A,))
       and fdev().get("approved") is True)
    c.get_by_role("button", name="Entfernen").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    pg.locator(".hk-ask .btn-destr").click()
    pg.wait_for_selector(".hk-rd-card[aria-label='Wohnzimmer']", state="detached", timeout=10000)
    ok("entfernt: kein Raumgeraet, beim Controller nicht mehr freigegeben",
       not pg_rows("SELECT 1 FROM raum_device WHERE uid=?", (A,)) and fdev().get("approved") is False, fdev())


def szene_sendspin(pg):
    """3274: Uebernehmen eines beim Controller freigegebenen Dots, dann Sendspin an -> Token ohne Neuladen."""
    fake("/_fake/geraet", {"device_id": D2, "connected": True, "sendspin": True, "approved": True, "label": "Arbeitszimmer"})
    time.sleep(1.0)
    open_settings(pg)
    w = pg.locator(".hk-rd-echo .hk-rd-card").filter(has_text=D2)
    w.wait_for(timeout=10000)
    wt = w.inner_text()
    ok(f"freigegebener Dot: Uebernehmen, Raum aus dem Label ({wt[:160]!r})", "noch keinem Konto zugeordnet" in wt
       and w.locator("input").first.input_value() == "Arbeitszimmer" and w.get_by_role("button", name="Übernehmen").count() == 1, wt)
    w.get_by_role("button", name="Übernehmen").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    pg.locator(".hk-ask .btn-primary").click()
    pg.wait_for_selector(".hk-rd-card[aria-label='Arbeitszimmer']", timeout=10000)
    c = pg.locator(".hk-rd-card[aria-label='Arbeitszimmer']")
    c.locator("details.hk-rd-blk > summary", has_text=re.compile(r"^Echo$")).click()
    blk = c.locator("details.hk-rd-blk", has=pg.locator("summary", has_text=re.compile(r"^Echo$")))
    cfg = blk.locator(".hk-rd-echo-cfg")
    cfg.locator("h5").wait_for(timeout=10000)
    knopf = blk.get_by_role("button", name="Sendspin-Token anzeigen")
    ok("Sendspin aus: kein Token-Knopf", knopf.count() == 0)
    sw = cfg.get_by_role("switch", name="Sendspin-Player (Music Assistant)")
    sw.check()
    ok("Schalter an, noch nicht gespeichert: Hinweis statt Knopf", knopf.count() == 0 and "Speichern" in cfg.locator(".hk-rd-echo-ss").inner_text())
    cfg.get_by_role("button", name="Speichern").click()
    cfg.locator(".hk-status.ok").first.wait_for(timeout=10000)
    ok("Controller: sendspinEnabled", (fake("/_fake/zustand")["roh"].get(D2) or {}).get("config", {}).get("sendspinEnabled") is True,
       fake("/_fake/zustand")["roh"].get(D2))
    ok("nach dem Speichern: Token-Knopf ohne Neuladen", knopf.count() == 1)
    knopf.click()
    blk.locator(".hk-rd-echo-token code").wait_for(timeout=10000)
    ok("Token angezeigt", blk.locator(".hk-rd-echo-token code").inner_text() == "SENDSPIN-KANARIE-0002",
       blk.locator(".hk-rd-echo-token").inner_text())
    open_settings(pg)
    c = pg.locator(".hk-rd-card[aria-label='Arbeitszimmer']")
    c.locator("details.hk-rd-blk > summary", has_text=re.compile(r"^Echo$")).click()
    blk = c.locator("details.hk-rd-blk", has=pg.locator("summary", has_text=re.compile(r"^Echo$")))
    blk.locator(".hk-rd-echo-cfg h5").wait_for(timeout=10000)
    ok("nach Neuladen: genau ein Token-Knopf (beim Schalter)", blk.get_by_role("button", name="Sendspin-Token anzeigen").count() == 1)


def main():
    prev = auth.settings(fresh=True)
    pv = {k: dict(prev.get(k) or {}) for k in ("raum", "echo", "ai")}
    pv_hosts = prev.get("allowed_hosts") or ""
    cleanup()
    F.starten(F.PORT, F.ESP)
    fake("/_fake/reset", {})
    fake("/_fake/geraet", {"device_id": D1, "connected": True, "sendspin": False})
    auth.save_setting("ai", {"enabled": True, "provider": "openai", "url": "http://127.0.0.1:9/v1", "model": "fake-plan", "api_key": "",
                             "groups": [], "timeout": 10, "quota": 0, "context": 8000, "history": False,
                             "pinned": ["127.0.0.1"], "chat": False, "web": False, "caps": {}})
    auth.save_setting("raum", dict(auth.DEFAULTS["raum"], enabled=True, groups=[], api_key=""))
    auth.save_setting("allowed_hosts", ", ".join(h for h in (pv_hosts, f"127.0.0.1:{F.PORT}") if h))   # interne Adresse: Freigabe
    echo.admin_speichern(FURL, "saga", F.PASSWORT)
    auth.create_user(A, "Echo-Web-123", "Test Person A")
    time.sleep(5.6)
    errs = []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(locale="de-DE", viewport={"width": 1300, "height": 900})
            ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
            open_settings(pg)
            szene(pg)
            szene_sendspin(pg)
            ctx.close()
            ctx = b.new_context(locale="de-DE", viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                color_scheme="dark")
            ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)))
            open_settings(pg)
            pg.wait_for_selector(".hk-rd-echo .hk-rd-card", timeout=10000)
            ov = pg.evaluate("() => { const d = document.querySelector('.hk-dialog-set .hk-dlg-body'); return d.scrollWidth <= d.clientWidth + 1; }")
            ok("schmal (390 px, dunkel): kein waagerechtes Scrollen", ov)
            ctx.close()
            b.close()
        ok(f"keine Fehler in der Konsole ({errs[:3]})", not errs, errs)
    finally:
        cleanup()
        auth.save_setting("ai", pv["ai"])
        auth.save_setting("raum", pv["raum"] or dict(auth.DEFAULTS["raum"]), clear=() if pv["raum"].get("api_key") else ("api_key",))
        auth.save_setting("echo", dict(auth.DEFAULTS["echo"]), clear=("passwort",))
        auth.save_setting("allowed_hosts", pv_hosts)
    print(f"\nBROWSER-ECHO {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)


if __name__ == "__main__":
    main()
