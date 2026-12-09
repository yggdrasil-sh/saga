"""Browser: HA-Freigaben je Geraet (Bugs-DB 3289, static/raumdisplay.js, saga/raum_ha.py).

Einstellungen > Raumdisplays > Display > Home Assistant > Aktionen, mit einer kleinen HA-Attrappe auf Loopback (nur /api/states):
- Anlegen mit Standard: Lampe waehlen -> eine Zeile, Name einmal, "Alle Aktionen erlaubt", "Erweitert" zu; dieselbe Lampe steht
  danach nicht mehr in der Auswahl.
- Rollladen (cover, device_class shutter): Standard wie bei Lampen - "Alle Aktionen erlaubt", ohne Hinweis "sensibel";
  danach wieder entfernt.
- Sensibles Geraet: Dachfenster (cover, device_class window) -> "Keine Aktion erlaubt ...", "Erweitert" offen mit Hinweis,
  kein Haken gesetzt.
- Erweitert einschraenken: bei der Lampe Ausschalten und Umschalten abwaehlen -> Zusammenfassung "Einschalten"; beim
  Dachfenster Schliessen bewusst anhaken.
- Speichern -> in der Datenbank genau diese Listen (dienste); Neuladen -> Haken und Zusammenfassung wie gespeichert.
- Hell/dunkel, breit/schmal (390 px): kein waagerechtes Scrollen; keine Fehler in der Konsole.
- 3369: Hinweis "Licht an" ohne Raumangabe: Raum "Erdgeschoss" ohne Licht im Bereich -> Warnung (lage keine); Raum "Küche"
  (Bereich der Lampe) -> "schaltet hier 1 Licht" (lage ok). Die Attrappe beantwortet dafuer POST /api/template (area_name).
- SHOTS=<ordner>: ha-freigabe-<breit|schmal>-<hell|dunkel>.png (Block Home Assistant), ha-licht-<keine|ok>.png.
Python-Playwright (Chromium). Wegwerf-Konto hfw-*; raeumt auf, stellt allowed_hosts und raum wieder her."""
import base64
import http.server
import json
import os
import re
import sys
import threading
import time

from itsdangerous import TimestampSigner
from playwright.sync_api import sync_playwright

import auth
from db import connect

BASE = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099")
S = TimestampSigner(os.environ["SESSION_SECRET"])
A = "hfw-anna"
TOK = "hfw-token-" + "x" * 40
SHOTS = os.environ.get("SHOTS", "")
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:400], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 600, "lo": "x"}).encode())).decode()


def st(eid, state="on", **attr):
    return {"entity_id": eid, "state": state, "attributes": attr, "last_changed": "2026-12-07T10:00:00+00:00"}


STATES = [st("light.kueche", friendly_name="Küchenlicht"), st("light.flur", friendly_name="Flurlicht"),
          st("cover.rollladen", "open", friendly_name="Rollladen", device_class="shutter"),
          st("cover.dachfenster", "closed", friendly_name="Dachfenster", device_class="window"),
          st("cover.klappe", "open", friendly_name="Lüftungsklappe", device_class="damper"),
          st("cover.garage", "closed", friendly_name="Garagentor", device_class="garage"),
          st("sensor.temp", "21.5", friendly_name="Temperatur", unit_of_measurement="°C")]


BEREICHE = {"light.kueche": "Küche", "light.flur": "Flur"}


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):                                   # 3369: area_name je Entitaet (Licht-Hinweis)
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        if self.headers.get("Authorization") != "Bearer " + TOK or self.path != "/api/template":
            b, code = b'{"message": "401"}', 401
        else:
            eids = re.findall(r"'([a-z_]+\.[a-z0-9_]+)': area_name", json.loads(body or b"{}").get("template", ""))
            b, code = json.dumps({e: BEREICHE.get(e, "") for e in eids}).encode(), 200
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer " + TOK:
            b, code = b'{"message": "401"}', 401
        elif self.path == "/api/states":
            b, code = json.dumps(STATES).encode(), 200
        else:
            b, code = b'{"message": "Not found"}', 404
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


def einst(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    return r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")


def cleanup():
    from saga.userdata import delete_user_data
    if auth.get_user(A):
        delete_user_data(A, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'hfw-%'")


def ha_block(pg):
    blk = pg.locator(".hk-rd-card").first.locator("details.hk-rd-blk").filter(
        has=pg.locator("summary", has_text=re.compile(r"^Home Assistant$"))).first
    blk.evaluate("e => e.open = true")
    blk.locator(".hk-rd-ha-add select").first.wait_for(timeout=15000)
    return blk


def zeile(blk, eid):
    return blk.locator(".hk-rd-opt.hk-rd-ha").filter(has_text=eid).first


def oeffnen(pg):
    pg.goto(BASE + "/dashboard?settings=raumdisplay")
    pg.wait_for_selector(".hk-rd-card", timeout=15000)
    return ha_block(pg)


def main():
    from saga import raum, raum_ha
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    snap_hosts = auth.settings(fresh=True).get("allowed_hosts") or ""
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_port
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    try:
        auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
        auth.save_setting("allowed_hosts", ", ".join(h for h in (snap_hosts, f"127.0.0.1:{port}") if h))
        auth.create_user(A, "Raum-HA-Web-123", "Test Person A")
        raum_ha._speichern(A, url=f"http://127.0.0.1:{port}", pinned=["127.0.0.1"], token=TOK)
        did, _ = raum.anlegen(A, "Küche", "Erdgeschoss", app_version="2.6.0")
        time.sleep(5.6)                                  # Einstellungen-Zwischenspeicher des Servers
        run(did)
    finally:
        srv.shutdown()
        cleanup()
        auth.save_setting("allowed_hosts", snap_hosts)
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))
    print(f"\nBROWSER-HA-FREIGABE {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)


def run(did):
    errs = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(locale="de-DE", viewport={"width": 1300, "height": 1000})
        ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
        blk = oeffnen(pg)
        lh = blk.locator("p.hk-rd-licht").first
        ok(f"3369 Hinweis: Raum Erdgeschoss ohne Licht -> Warnung ({lh.inner_text() if lh.count() else '-'})",
           lh.count() == 1 and lh.get_attribute("data-lage") == "keine" and "hk-rd-warn" in (lh.get_attribute("class") or "")
           and "„Erdgeschoss“" in lh.inner_text())
        add = blk.locator(".hk-rd-ha-add").first
        ok("Aktion hinzufuegen: nur Geraet und Name, keine Aktionsauswahl mehr", add.locator("select").count() == 1, add.inner_html()[:300])

        # Lampe mit Standard
        add.locator("select").select_option("light.kueche")
        ok("Name aus HA vorbelegt", add.locator("input").input_value() == "Küchenlicht", add.locator("input").input_value())
        add.locator("button", has_text="Hinzufügen").click()
        z = zeile(blk, "light.kueche")
        z.wait_for(timeout=5000)
        ok(f"Lampe: eine Zeile, 'Alle Aktionen erlaubt' ({z.locator('small').first.inner_text()})",
           "Alle Aktionen erlaubt" in z.locator("small").first.inner_text() and blk.locator(".hk-rd-opt.hk-rd-ha").count() == 1)
        erw = z.locator("details.hk-rd-ha-erw")
        ok("Lampe: 'Erweitert' zu, alle drei Aktionen angehakt",
           erw.evaluate("e => e.open") is False and erw.locator("input[type=checkbox]:checked").count() == 3
           and erw.locator("input[type=checkbox]").count() == 3)
        add = blk.locator(".hk-rd-ha-add").first
        opts = add.locator("select option").evaluate_all("os => os.map(o => o.value)")
        ok(f"dieselbe Lampe nicht noch einmal waehlbar ({opts})", "light.kueche" not in opts and "light.flur" in opts, opts)

        # Rollladen (shutter): nicht sensibel, Standard alle Aktionen; danach wieder entfernen
        add.locator("select").select_option("cover.rollladen")
        add.locator("button", has_text="Hinzufügen").click()
        r = zeile(blk, "cover.rollladen")
        r.wait_for(timeout=5000)
        rerw = r.locator("details.hk-rd-ha-erw")
        ok(f"Rollladen (shutter): 'Alle Aktionen erlaubt' ({r.locator('small').first.inner_text()})",
           "Alle Aktionen erlaubt" in r.locator("small").first.inner_text())
        ok("Rollladen (shutter): 'Erweitert' zu, kein Hinweis sensibel, alle vier Haken",
           rerw.evaluate("e => e.open") is False and "Sensibles Gerät" not in rerw.inner_text()
           and rerw.locator("input[type=checkbox]:checked").count() == 4 == rerw.locator("input[type=checkbox]").count())
        r.locator("button", has_text="Entfernen").click()
        ok("Rollladen wieder entfernt", zeile(blk, "cover.rollladen").count() == 0)
        add = blk.locator(".hk-rd-ha-add").first

        # Sensibles Geraet
        add.locator("select").select_option("cover.dachfenster")
        add.locator("button", has_text="Hinzufügen").click()
        r = zeile(blk, "cover.dachfenster")
        r.wait_for(timeout=5000)
        rerw = r.locator("details.hk-rd-ha-erw")
        ok(f"Dachfenster: keine Aktion, Warnung ({r.locator('small').first.inner_text()})",
           "Keine Aktion erlaubt" in r.locator("small").first.inner_text())
        ok("Dachfenster: 'Erweitert' offen, Hinweis sensibel, kein Haken",
           rerw.evaluate("e => e.open") is True and "Sensibles Gerät" in rerw.inner_text()
           and rerw.locator("input[type=checkbox]:checked").count() == 0 and rerw.locator("input[type=checkbox]").count() >= 2)

        ok("Dachfenster: Hinweis auf echte Bewegung", "echte Türen, Tore und Fenster" in rerw.inner_text(), rerw.inner_text()[:200])
        add = blk.locator(".hk-rd-ha-add").first
        # Lueftungsklappe (damper): normales Geraet, Standard alle Aktionen
        add.locator("select").select_option("cover.klappe")
        add.locator("button", has_text="Hinzufügen").click()
        k = zeile(blk, "cover.klappe")
        k.wait_for(timeout=5000)
        ok(f"Klappe (damper): 'Alle Aktionen erlaubt', 'Erweitert' zu, kein Hinweis ({k.locator('small').first.inner_text()})",
           "Alle Aktionen erlaubt" in k.locator("small").first.inner_text()
           and k.locator("details.hk-rd-ha-erw").evaluate("e => e.open") is False
           and "Sensibles Gerät" not in k.inner_text())
        k.locator("button", has_text="Entfernen").click()
        add = blk.locator(".hk-rd-ha-add").first
        # Garagentor: sensibel, aber anhakbar - keine Aktion vorgewaehlt, Hinweis, Haken erst durch die Person
        add.locator("select").select_option("cover.garage")
        add.locator("button", has_text="Hinzufügen").click()
        g = zeile(blk, "cover.garage")
        g.wait_for(timeout=5000)
        gerw = g.locator("details.hk-rd-ha-erw")
        ok(f"Garagentor: keine Aktion, 'Erweitert' offen, Hinweis sensibel und echte Bewegung, kein Haken ({g.locator('small').first.inner_text()})",
           "Keine Aktion erlaubt" in g.locator("small").first.inner_text() and gerw.evaluate("e => e.open") is True
           and "Sensibles Gerät" in gerw.inner_text() and "echte Türen, Tore und Fenster" in gerw.inner_text()
           and gerw.locator("input[type=checkbox]:checked").count() == 0 and gerw.locator("input[type=checkbox]").count() >= 2)
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True)
            g.screenshot(path=os.path.join(SHOTS, "ha-freigabe-tor-hinweis.png"))
        blk.locator(".hk-rd-act button", has_text="Speichern").first.click()
        blk.locator(".hk-status", has_text="Gespeichert").first.wait_for(timeout=10000)
        akt = {x["entity_id"]: x for x in einst(did).get("ha_aktionen") or []}
        ok(f"Garagentor ungehakt gespeichert: keine Aktion, kein tor_ok ({akt.get('cover.garage')})",
           akt.get("cover.garage", {}).get("dienste") == [] and "tor_ok" not in akt["cover.garage"], akt)
        g = zeile(blk, "cover.garage")
        if not g.locator("details.hk-rd-ha-erw").evaluate("e => e.open"):
            g.locator("details.hk-rd-ha-erw > summary").click()
        g.locator("label", has_text="Öffnen").click()
        ok(f"Garagentor: 'Öffnen' angehakt ({g.locator('small').first.inner_text()})", g.locator("small").first.inner_text().endswith("· Öffnen"))

        # Erweitert: einschraenken bzw. bewusst anhaken
        z = zeile(blk, "light.kueche")
        z.locator("details.hk-rd-ha-erw > summary").click()
        z.locator("label", has_text="Ausschalten").click()
        z.locator("label", has_text="Umschalten").click()
        ok(f"Lampe eingeschraenkt: Zusammenfassung 'Einschalten' ({z.locator('small').first.inner_text()})",
           z.locator("small").first.inner_text().endswith("· Einschalten"))
        r = zeile(blk, "cover.dachfenster")
        r.locator("label", has_text="Schließen").click()
        ok(f"Dachfenster: 'Schließen' angehakt ({r.locator('small').first.inner_text()})",
           r.locator("small").first.inner_text().endswith("· Schließen"))
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True)
            blk.screenshot(path=os.path.join(SHOTS, "ha-freigabe-vor-speichern.png"))
        blk.locator(".hk-rd-act button", has_text="Speichern").first.click()
        blk.locator(".hk-status", has_text="Gespeichert").first.wait_for(timeout=10000)
        akt = {x["entity_id"]: x for x in einst(did).get("ha_aktionen") or []}
        ok(f"gespeichert: Garagentor nur oeffnen mit tor_ok, Dachfenster ohne tor_ok ({akt})",
           akt["cover.garage"]["dienste"] == ["cover.open_cover"] and akt["cover.garage"].get("tor_ok") is True
           and "tor_ok" not in akt["cover.dachfenster"], akt)
        ok(f"gespeichert: Lampe nur an, Dachfenster nur schliessen, je ein Eintrag ({akt})",
           set(akt) == {"light.kueche", "cover.dachfenster", "cover.garage"} and akt["light.kueche"]["dienste"] == ["light.turn_on"]
           and akt["cover.dachfenster"]["dienste"] == ["cover.close_cover"] and akt["light.kueche"]["name"] == "Küchenlicht", akt)

        # Neuladen
        blk = oeffnen(pg)
        z, r = zeile(blk, "light.kueche"), zeile(blk, "cover.dachfenster")
        z.wait_for(timeout=10000)
        ok("nach Neuladen: Lampe 'Einschalten', nur dieser Haken",
           z.locator("small").first.inner_text().endswith("· Einschalten")
           and z.locator("input[type=checkbox]:checked").evaluate_all("cs => cs.map(c => c.value)") == ["light.turn_on"])
        ok("nach Neuladen: Dachfenster 'Schließen', nur dieser Haken",
           r.locator("input[type=checkbox]:checked").evaluate_all("cs => cs.map(c => c.value)") == ["cover.close_cover"])
        g = zeile(blk, "cover.garage")
        ok("nach Neuladen: Garagentor 'Öffnen' angehakt (tor_ok bleibt erhalten)",
           g.locator("input[type=checkbox]:checked").evaluate_all("cs => cs.map(c => c.value)") == ["cover.open_cover"])
        if not g.locator("details.hk-rd-ha-erw").evaluate("e => e.open"):
            g.locator("details.hk-rd-ha-erw > summary").click()
        g.locator("label", has_text="Öffnen").click()
        blk.locator(".hk-rd-act button", has_text="Speichern").first.click()
        blk.locator(".hk-status", has_text="Gespeichert").first.wait_for(timeout=10000)
        akt = {x["entity_id"]: x for x in einst(did).get("ha_aktionen") or []}
        ok(f"Garagentor wieder abgehakt: keine Aktion, Freischaltung weg ({akt.get('cover.garage')})",
           akt["cover.garage"]["dienste"] == [] and "tor_ok" not in akt["cover.garage"], akt)
        # 3369: Hinweis mit Lampe im Bereich des Raums
        lh = blk.locator("p.hk-rd-licht").first
        ok(f"3369 Hinweis nach Speichern: Lampe liegt in Kueche, Raum Erdgeschoss -> weiter Warnung ({lh.inner_text()})",
           lh.get_attribute("data-lage") == "keine")
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True)
            lh.evaluate("e => e.scrollIntoView({block: 'center'})")
            pg.screenshot(path=os.path.join(SHOTS, "ha-licht-keine.png"))
        with connect() as c, c:
            c.execute("UPDATE raum_device SET raum='Küche' WHERE id=?", (did,))
        blk = oeffnen(pg)
        lh = blk.locator("p.hk-rd-licht").first
        lh.wait_for(timeout=10000)
        ok(f"3369 Hinweis: Raum Kueche -> 'schaltet hier 1 Licht', keine Warnung ({lh.inner_text()})",
           lh.get_attribute("data-lage") == "ok" and "hk-rd-warn" not in (lh.get_attribute("class") or "")
           and lh.inner_text() == "„Licht an“ ohne Raumangabe schaltet hier 1 Licht im Bereich „Küche“.")
        if SHOTS:
            lh.evaluate("e => e.scrollIntoView({block: 'center'})")
            pg.screenshot(path=os.path.join(SHOTS, "ha-licht-ok.png"))
        with connect() as c, c:
            c.execute("UPDATE raum_device SET raum='Erdgeschoss' WHERE id=?", (did,))
        ctx.close()

        # Bilder und schmale Ansicht, hell und dunkel
        for scheme in ("light", "dark"):
            for wide in (True, False):
                vp = {"width": 1300, "height": 1000} if wide else {"width": 390, "height": 844}
                ctx = b.new_context(locale="de-DE", viewport=vp, color_scheme=scheme, is_mobile=not wide, has_touch=not wide)
                ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
                pg = ctx.new_page()
                pg.on("pageerror", lambda e: errs.append(str(e)))
                pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
                blk = oeffnen(pg)
                z = zeile(blk, "light.kueche")
                z.wait_for(timeout=10000)
                z.locator("details.hk-rd-ha-erw > summary").click()
                tag = f"{'breit' if wide else 'schmal'}-{'hell' if scheme == 'light' else 'dunkel'}"
                sw = pg.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                ok(f"{tag}: kein waagerechtes Scrollen ({sw})", sw <= 1, sw)
                if not wide:
                    hs = z.locator(".hk-rd-ha-dienste label").evaluate_all("ls => ls.map(l => l.getBoundingClientRect().height)")
                    hs.append(z.locator("details.hk-rd-ha-erw > summary").evaluate("e => e.getBoundingClientRect().height"))
                    ok(f"{tag}: Haken-Zeilen und 'Erweitert' mindestens 40 px hoch ({hs})", min(hs) >= 40, hs)
                if SHOTS:
                    os.makedirs(SHOTS, exist_ok=True)
                    blk.scroll_into_view_if_needed()
                    blk.screenshot(path=os.path.join(SHOTS, f"ha-freigabe-{tag}.png"))
                ctx.close()
        b.close()
    ok(f"keine Fehler in der Browser-Konsole ({errs[:3]})", not errs, errs)


if __name__ == "__main__":
    main()
