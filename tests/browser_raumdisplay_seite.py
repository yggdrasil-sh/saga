"""Browser: Raumdisplays neu geordnet (3682, UI-Rework 3/5; static/raumdisplay.js, static/raumdisplay-settings.css).

Einstellungen > Raumdisplays mit drei Displays (Kueche mit Freigaben und Home Assistant, Flur gesperrt, Gaestezimmer ohne alles)
und einer kleinen HA-Attrappe auf Loopback:
- Uebersicht: ein Eintrag je Display mit Status und Zeile "Darf: ..."; ohne Freigabe "Darf noch nichts" und "Einrichten" als
  Hauptknopf; "Display koppeln" oben; darunter "Gilt fuer alle Displays" (Sprachassistent, Stimme (ElevenLabs), Home Assistant,
  "Was passiert mit dem Gesagten?") mit Datenschutz-Texten im Wortlaut; keine aufklappbaren Bloecke je Display mehr.
- Sperren und Entsperren mit einem Klick (keine Rueckfrage), Entkoppeln mit Rueckfrage (Abbrechen aendert nichts).
- Display-Seite: Brotkrumen "Raumdisplays > Kueche", vier Reiter, kein zusaetzlicher Verlaufseintrag, Brotkrume fuehrt zurueck.
- Speicherbalken: Freigaben (Listen) und Textfelder sammeln sich; "Verwerfen" nimmt zurueck; "Speichern" schreibt; Rueckfrage beim
  Verlassen mit Ungespeichertem. Schalter und Auswahlen (Folgemodus, Erscheinungsbild) speichern sofort.
- ElevenLabs-Schluessel nur an einer Stelle (unter "Gilt fuer alle Displays"); die Display-Seite verweist dorthin.
- Home Assistant je Display: Eintrag mit "Bearbeiten"/"Entfernen", Aenderung geht in den Speicherbalken.
- SHOTS=<ordner>: 3682-<uebersicht|freigaben|assistent|schmal-uebersicht|schmal-display>-<hell|dunkel>.png (1440 px bzw. 390 px).
Python-Playwright (Chromium). Wegwerf-Konto rds-*; raeumt auf, stellt allowed_hosts und raum wieder her."""
import base64
import http.server
import json
import os
import sys
import threading
import time
import urllib.parse

from itsdangerous import TimestampSigner
from playwright.sync_api import sync_playwright

import auth
from db import connect

BASE = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099")
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
A = "rds-anna"
TOK = "rds-token-" + "x" * 40
SHOTS = os.environ.get("SHOTS", "")
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:400], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 600, "lo": "x"}).encode())).decode()


def req(m, p, body=None):
    import http.client
    c = http.client.HTTPConnection(BASE.split("//")[1].split(":")[0], int(BASE.rsplit(":", 1)[1]), timeout=30)
    h = {"Host": HOST, "Accept-Language": "de", "Cookie": "saga=" + ck(A), "X-Saga": "1"}
    raw = json.dumps(body) if body is not None else None
    if raw:
        h["Content-Type"] = "application/json"
    c.request(m, p, body=raw, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data


def st(eid, state="on", **attr):
    return {"entity_id": eid, "state": state, "attributes": attr, "last_changed": "2026-12-07T10:00:00+00:00"}


STATES = [st("light.kueche", friendly_name="Küchenlicht"), st("light.flur", friendly_name="Flurlicht"),
          st("cover.rollladen", "open", friendly_name="Rollladen", device_class="shutter"),
          st("sensor.temp", "21.5", friendly_name="Temperatur", unit_of_measurement="°C")]


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        b, code = json.dumps({}).encode(), 200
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
        elif self.path == "/api/":
            b, code = b'{"message": "API running."}', 200
        else:
            b, code = b'{"message": "Not found"}', 404
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


def einst(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen, name, raum, gesperrt FROM raum_device WHERE id=?", (did,)).fetchone()
    if r is None:
        return None
    e = r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")
    return e, r[1], r[2], bool(r[3])


def cleanup():
    from saga.userdata import delete_user_data
    if auth.get_user(A):
        delete_user_data(A, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha", "user_kv", "note"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rds-%'")


def mkdb(title):
    s, d = req("POST", "/api/notes", {"kind": "database", "title": title})
    assert s == 200, d
    s, d2 = req("PATCH", f"/api/notes/{d['id']}", {"schema": {
        "props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}], "views": [{"id": "a", "name": "A", "type": "table"}],
        "tasks": {"done": "ok"}}})
    assert s == 200, d2
    return d["id"]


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
        auth.create_user(A, "Raum-Seite-123", "Test Person A")
        raum_ha._speichern(A, url=f"http://127.0.0.1:{port}", pinned=["127.0.0.1"], token=TOK)
        time.sleep(5.6)                                  # Einstellungen-Zwischenspeicher des Servers
        run(raum)
    finally:
        srv.shutdown()
        cleanup()
        auth.save_setting("allowed_hosts", snap_hosts)
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))
    print(f"\nBROWSER-RAUMDISPLAY-SEITE {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)


def shot(pg, name, hoch=None):
    if not SHOTS:
        return
    os.makedirs(SHOTS, exist_ok=True)
    if hoch:
        pg.set_viewport_size({"width": pg.viewport_size["width"], "height": hoch})
        pg.wait_for_timeout(400)
    pg.screenshot(path=os.path.join(SHOTS, f"3682-{name}.png"))


def run(raum):
    l_ein, l_fam = mkdb("Einkaufsliste"), mkdb("Putzplan")
    did1, _ = raum.anlegen(A, "Küche", "Erdgeschoss", app_version="1.4.0")
    did2, _ = raum.anlegen(A, "Flur", "Obergeschoss", app_version="1.4.0")
    did3, _ = raum.anlegen(A, "Gästezimmer", "Dachgeschoss", app_version="1.3.2")
    now = time.time()
    with connect() as c, c:
        c.execute("UPDATE raum_device SET last_seen=? WHERE id=?", (now - 150, did1))
        c.execute("UPDATE raum_device SET last_seen=?, gesperrt=TRUE, sperrgrund='besitzer' WHERE id=?", (now - 86400 * 3, did2))
        c.execute("UPDATE raum_device SET last_seen=? WHERE id=?", (now - 600, did3))
    s, _d = req("PUT", f"/api/settings/raum/{did1}/freigaben", {"listen": [l_ein, l_fam]})
    ok("Vorbereitung: Freigaben der Kueche", s == 200, _d)
    s, _d = req("PUT", f"/api/settings/raum/{did1}/ha", {"ha_modus": "saga", "ha_aktionen": [
        {"name": "Licht Küche", "entity_id": "light.kueche", "dienste": ["light.turn_on", "light.turn_off", "light.toggle"]},
        {"name": "Rollo Küche", "entity_id": "cover.rollladen", "dienste": ["cover.open_cover", "cover.close_cover"]}],
        "ha_anzeigen": [{"name": "Temperatur außen", "entity_id": "sensor.temp"}]})
    ok("Vorbereitung: HA-Freigaben der Kueche", s == 200, _d)
    s, _d = req("PUT", f"/api/settings/raum/{did2}/freigaben", {"listen": [l_ein]})
    errs = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for scheme in ("dark", "light"):
            tag = "dunkel" if scheme == "dark" else "hell"
            ctx = b.new_context(locale="de-DE", viewport={"width": 1440, "height": 1000}, color_scheme=scheme)
            ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
            pg.goto(BASE + "/dashboard?settings=raumdisplay")
            pg.wait_for_function("() => document.querySelectorAll('.rds-dar[data-state]').length === 3", timeout=15000)
            shot(pg, f"uebersicht-{tag}", 1300)
            pg.locator(".rds-dev-card[aria-label='Küche'] button", has_text="Einrichten").click()
            pg.wait_for_selector(".rds-panel-tab:not([hidden]) .rds-ha", timeout=15000)
            shot(pg, f"freigaben-{tag}", 1500)
            pg.locator(".rds-tab", has_text="Assistent").click()
            pg.wait_for_selector(".rds-panel-tab:not([hidden]) #hk-rd-%d-an" % did1)
            pg.wait_for_selector(".rds-panel-tab:not([hidden]) #hk-rd-%d-theme" % did1)
            shot(pg, f"assistent-{tag}", 1700)
            ctx.close()
            # schmal
            ctx = b.new_context(locale="de-DE", viewport={"width": 390, "height": 844}, color_scheme=scheme, is_mobile=True, has_touch=True)
            ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.goto(BASE + "/dashboard?settings=raumdisplay")
            pg.wait_for_function("() => document.querySelectorAll('.rds-dar[data-state]').length === 3", timeout=15000)
            br = pg.evaluate("() => document.querySelector('.hk-dlg-body').scrollWidth - document.querySelector('.hk-dlg-body').clientWidth")
            ok(f"schmal {tag}: Uebersicht ohne waagerechtes Scrollen ({br})", br <= 1, br)
            kleine = pg.evaluate("() => [...document.querySelectorAll('.rds-act .btn, .rds-kop .btn')].filter(e => e.getBoundingClientRect().height < 40).length")
            ok(f"schmal {tag}: Knoepfe der Uebersicht mindestens 40 px hoch", kleine == 0, kleine)
            shot(pg, f"schmal-uebersicht-{tag}", 2000)
            pg.locator(".rds-dev-card[aria-label='Küche'] button", has_text="Einrichten").click()
            pg.wait_for_selector(".rds-panel-tab:not([hidden]) .rds-ha", timeout=10000)
            br = pg.evaluate("() => document.querySelector('.hk-dlg-body').scrollWidth - document.querySelector('.hk-dlg-body').clientWidth")
            ok(f"schmal {tag}: Display-Seite ohne waagerechtes Scrollen ({br})", br <= 1, br)
            kleine = pg.evaluate("() => [...document.querySelectorAll('.rds-tab, .rds-head .btn, .rds-crumb-b')].filter(e => e.getBoundingClientRect().height < 40).length")
            ok(f"schmal {tag}: Reiter und Knoepfe der Display-Seite mindestens 40 px hoch", kleine == 0, kleine)
            shot(pg, f"schmal-display-{tag}", 2600)
            ctx.close()
        # Verhalten (veraendert Daten): zuletzt
        ctx = b.new_context(locale="de-DE", viewport={"width": 1440, "height": 1000}, color_scheme="light")
        ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
        pg.goto(BASE + "/dashboard?settings=raumdisplay")
        pg.wait_for_function("() => document.querySelectorAll('.rds-dar[data-state]').length === 3", timeout=15000)
        uebersicht(pg, did1, did2, did3)
        seite(pg, did1, l_ein, l_fam)
        ctx.close()
        b.close()
    ok(f"keine Fehler in der Browser-Konsole ({errs[:3]})", not errs, errs)


def uebersicht(pg, did1, did2, did3):
    karten = pg.locator(".rds-dev-card")
    ok("drei Eintraege", karten.count() == 3, karten.count())
    ok("keine aufklappbaren Bloecke je Display mehr", pg.locator(".hk-set-raumdisplay details.hk-rd-blk").count() == 0)
    k1 = karten.nth(0).inner_text()
    k2 = pg.locator(".rds-dev-card[aria-label='Flur']").inner_text()
    k3 = pg.locator(".rds-dev-card[aria-label='Gästezimmer']")
    ok("Kueche: Aktiv, Raum, App-Version, zuletzt gesehen", "Küche" in k1 and "Aktiv" in k1 and "Erdgeschoss" in k1 and "1.4.0" in k1 and "vor" in k1, k1)
    ok("Kueche: Zeile Darf mit Listen und Geraeten zuhause", "Darf:" in k1 and "2 Listen" in k1 and "2 Geräte zuhause" in k1 and "1 Wert angezeigt" in k1, k1)
    ok("Flur: Gesperrt, Entsperren, 1 Liste", "Gesperrt" in k2 and "Entsperren" in k2 and "1 Liste" in k2 and "vor 3 Tagen" in k2, k2)
    ok("Gaestezimmer ohne Freigabe: 'Darf noch nichts'", "Darf noch nichts" in k3.inner_text() and k3.locator(".rds-dar").get_attribute("data-state") == "nichts", k3.inner_text())
    ok("Gaestezimmer: 'Einrichten' ist der Hauptknopf, bei der Kueche nicht",
       "btn-primary" in (k3.get_by_role("button", name="Einrichten").get_attribute("class") or "")
       and "btn-primary" not in (karten.nth(0).get_by_role("button", name="Einrichten").get_attribute("class") or ""))
    ok("Aktionen je Eintrag: Einrichten, Sperren oder Entsperren, Entkoppeln",
       all(karten.nth(0).get_by_role("button", name=n).count() == 1 for n in ("Einrichten", "Sperren", "Entkoppeln")))
    kb = pg.locator(".hk-set-raumdisplay a.btn-primary", has_text="Display koppeln")
    ok("'Display koppeln' oben, vor den Eintraegen", kb.count() == 1 and kb.get_attribute("href") == "/raum/koppeln"
       and kb.bounding_box()["y"] < karten.nth(0).bounding_box()["y"], kb.count())
    h4 = pg.locator(".hk-set-raumdisplay h4").all_inner_texts()
    ok(f"Ueberschriften 'Deine Geräte' und 'Gilt für alle Displays' ({h4})", "Deine Geräte" in h4 and "Gilt für alle Displays" in h4, h4)
    pg.wait_for_selector(".es-toc-a", timeout=5000)
    toc = pg.locator(".es-toc-a").all_inner_texts()
    ok(f"'Auf dieser Seite' zeigt beide ({toc})", "Deine Geräte" in toc and "Gilt für alle Displays" in toc, toc)
    # Gilt fuer alle Displays: Zeilen und Datenschutz im Wortlaut
    namen = pg.locator(".rds-item .es-row-n").all_inner_texts()
    ok(f"vier Zeilen unter 'Gilt für alle Displays' ({namen})", namen[:4] == ["Sprachassistent", "Stimme (ElevenLabs)", "Home Assistant", "Was passiert mit dem Gesagten?"], namen)
    pg.locator("#rds-disc-privat").click()
    dt = pg.locator("#rds-acc-privat").inner_text()
    ok("Datenschutz-Texte im Wortlaut",
       "Aufnahme bleibt dort" in dt and "Anthropic (Claude)" in dt and "Listeneinträge" in dt and "weder in der Datenbank noch im Log" in dt
       and "endet nach 90 Sekunden Pause" in dt and "Einfache deutsche Sätze" in dt and "Werten aus Home Assistant" in dt
       and "Wie lange Anthropic Eingaben aufbewahrt" in dt, dt[:300])
    pg.locator("#rds-disc-privat").click()
    nie = pg.locator(".rds-nie").inner_text()
    ok("Hinweis 'nie freigebbar' im Wortlaut", "Notizen, Datenbanken, Chats und Gedächtnis sind für Displays grundsätzlich nicht freigebbar" in nie
       and "Gedächtnis und Ich-Kern bleiben immer gesperrt." in nie, nie)
    # ElevenLabs: nur hier
    pg.locator("#rds-disc-stimme").click()
    ok("ElevenLabs-Schluessel unter 'Gilt fuer alle Displays' (genau ein Feld im Dokument)", pg.locator("#hk-rd-st-key").count() == 1 and pg.locator("#hk-rd-st-key").is_visible())
    pg.locator("#rds-disc-stimme").click()
    # Sperren/Entsperren: ein Klick, keine Rueckfrage
    kue = pg.locator(".rds-dev-card[aria-label='Küche']")
    kue.get_by_role("button", name="Sperren").click()
    pg.wait_for_function("() => [...document.querySelectorAll('.rds-dev-card')].find(c => c.getAttribute('aria-label') === 'Küche').innerText.includes('Gesperrt')", timeout=8000)
    ok("Sperren mit einem Klick: gesperrt, keine Rueckfrage", einst(did1)[3] is True and pg.locator(".hk-ask").count() == 0)
    pg.wait_for_function("() => document.querySelectorAll('.rds-dar[data-state]').length === 3", timeout=10000)
    kue = pg.locator(".rds-dev-card[aria-label='Küche']")
    kue.get_by_role("button", name="Entsperren").click()
    pg.wait_for_function("() => [...document.querySelectorAll('.rds-dev-card')].find(c => c.getAttribute('aria-label') === 'Küche').innerText.includes('Aktiv')", timeout=8000)
    ok("Entsperren mit einem Klick: wieder aktiv", einst(did1)[3] is False and pg.locator(".hk-ask").count() == 0)
    pg.wait_for_function("() => document.querySelectorAll('.rds-dar[data-state]').length === 3", timeout=10000)
    # Entkoppeln: Rueckfrage, Abbrechen aendert nichts, dann entkoppeln
    k3 = pg.locator(".rds-dev-card[aria-label='Gästezimmer']")
    k3.get_by_role("button", name="Entkoppeln").click()
    pg.wait_for_selector(".hk-ask")
    ok("Entkoppeln fragt nach", "Raumdisplay entkoppeln?" in pg.locator(".hk-ask-t").inner_text(), pg.locator(".hk-ask").inner_text())
    pg.locator(".hk-ask .btn", has_text="Abbrechen").click()
    pg.wait_for_selector(".hk-ask", state="detached")
    ok("Abbrechen aendert nichts", einst(did3) is not None and pg.locator(".rds-dev-card").count() == 3)
    k3.get_by_role("button", name="Entkoppeln").click()
    pg.wait_for_selector(".hk-ask")
    pg.locator(".hk-ask .btn-destr").click()
    pg.wait_for_function("() => document.querySelectorAll('.rds-dev-card').length === 2", timeout=8000)
    ok("Entkoppeln nach Rueckfrage: Display weg", einst(did3) is None)
    pg.wait_for_function("() => document.querySelectorAll('.rds-dar[data-state]').length === 2", timeout=10000)


def seite(pg, did, l_ein, l_fam):
    n0 = pg.evaluate("() => history.length")
    pg.locator(".rds-dev-card[aria-label='Küche'] button", has_text="Einrichten").click()
    pg.wait_for_selector(".rds-crumb")
    ok("Brotkrumen 'Raumdisplays > Küche'", pg.locator(".rds-crumb").inner_text().replace("\n", " ").split() == ["Raumdisplays", "Küche"], pg.locator(".rds-crumb").inner_text())
    ok("Seitentitel ist der Name des Displays", pg.locator(".hk-set-raumdisplay > h3").inner_text() == "Küche")
    tabs = pg.locator(".rds-tab").all_inner_texts()
    ok(f"vier Reiter ({tabs})", tabs == ["Freigaben", "Assistent & Sprache", "Layout", "Name & Raum"], tabs)
    ok("Freigaben ist offen", pg.locator(".rds-tab[aria-selected=true]").inner_text() == "Freigaben")
    for t in ("Assistent & Sprache", "Layout", "Name & Raum", "Freigaben"):
        pg.locator(".rds-tab", has_text=t).click()
    ok("Reiterwechsel und Unteransicht legen keine Verlaufseintraege an", pg.evaluate("() => history.length") == n0, (n0, pg.evaluate("() => history.length")))
    ok("Adresse bleibt ?settings=raumdisplay", pg.url.endswith("settings=raumdisplay"), pg.url)
    pg.wait_for_selector(".rds-panel-tab:not([hidden]) .rds-ha")
    ok("Freigaben: Listen als Schalter", pg.locator("input[data-kind=listen]").count() == 2 and pg.locator("input[data-kind=listen]:checked").count() == 2)
    ok("Freigaben: Home-Assistant-Eintraege mit Bearbeiten und Entfernen",
       pg.locator(".rds-ha").count() == 3 and pg.locator(".rds-ha").first.get_by_role("button", name="Bearbeiten").count() == 1
       and pg.locator(".rds-ha").first.get_by_role("button", name="Entfernen").count() == 1)
    ok("Home Assistant: Hinweis nur freigegebene Geraete, Fenster/Tore/Tueren zuerst nichts", "Ein Display sieht nur Geräte, die du hier freigibst. Fenster, Tore und Türen dürfen zuerst nichts." in pg.locator(".rds-panel-tab:not([hidden])").inner_text())
    ok("kein Speicherbalken ohne Aenderung", pg.locator(".rds-bar").is_hidden())
    # Liste ausschalten -> Balken, Verwerfen, nochmal, Speichern
    sch = pg.locator(f"#rds-f-{did}-listen-{l_fam}")
    sch.click()
    ok("Schalter aendert noch nichts in der Datenbank", set(einst(did)[0].get("listen", [])) == {l_ein, l_fam}, einst(did)[0].get("listen"))
    pg.wait_for_selector(".rds-bar:not([hidden])")
    bt = pg.locator(".rds-bar .es-savebar-t").inner_text()
    ok(f"Balken nennt Anzahl und Teil ({bt})", "1 ungespeicherte Änderung" in bt and "Listen" in bt, bt)
    pg.locator(".rds-bar").get_by_role("button", name="Verwerfen").click()
    pg.wait_for_selector(".rds-panel-tab:not([hidden]) .rds-ha")
    ok("Verwerfen: Schalter wieder an, Balken weg", pg.locator(f"#rds-f-{did}-listen-{l_fam}").is_checked() and pg.locator(".rds-bar").is_hidden())
    pg.locator(f"#rds-f-{did}-listen-{l_fam}").click()
    pg.locator(".rds-bar").get_by_role("button", name="Speichern").click()
    pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
    ok("Speichern schreibt die Freigaben", einst(did)[0].get("listen") == [l_ein], einst(did)[0].get("listen"))
    # HA: Eintrag entfernen -> Balken 'Zuhause'; Bearbeiten klappt Name und Aktionen auf
    pg.locator(".rds-ha").nth(1).get_by_role("button", name="Bearbeiten").click()
    ok("Bearbeiten zeigt Name und erlaubte Aktionen", pg.locator(".rds-ha-edit:not([hidden]) input[type=text]").count() == 1
       and pg.locator(".rds-ha-edit:not([hidden]) .hk-rd-ha-dienste input").count() >= 1)
    pg.locator(".rds-ha-edit:not([hidden]) input[type=text]").fill("Rollo links")
    pg.wait_for_selector(".rds-bar:not([hidden])")
    ok("Namensaenderung im Balken unter 'Zuhause'", "Zuhause" in pg.locator(".rds-bar .es-savebar-t").inner_text(), pg.locator(".rds-bar").inner_text())
    pg.locator(".rds-ha").nth(1).get_by_role("button", name="Entfernen").click()
    pg.locator(".rds-bar").get_by_role("button", name="Speichern").click()
    pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
    ha = einst(did)[0].get("ha_aktionen", [])
    ok("HA: nur noch die Lampe gespeichert", [x["entity_id"] for x in ha] == ["light.kueche"], ha)
    # Name & Raum: Textfelder gehen in den Balken, nichts wird sofort gespeichert
    pg.locator(".rds-tab", has_text="Name & Raum").click()
    pg.locator(f"#hk-rd-{did}-raum").fill("Wohnküche")
    pg.wait_for_selector(".rds-bar:not([hidden])")
    ok("Raum-Feld speichert nicht sofort", einst(did)[2] == "Erdgeschoss", einst(did)[2])
    # Verlassen mit Ungespeichertem fragt (Brotkrume)
    pg.locator(".rds-crumb-b").click()
    pg.wait_for_selector(".hk-ask")
    ok("Brotkrume mit Ungespeichertem: Rueckfrage 'Änderungen verwerfen?'", "Änderungen verwerfen?" in pg.locator(".hk-ask-t").inner_text())
    pg.locator(".hk-ask .btn", has_text="Weiter bearbeiten").click()
    pg.wait_for_selector(".hk-ask", state="detached")
    ok("Weiter bearbeiten: Seite bleibt, Eingabe bleibt", pg.locator(".rds-crumb").count() == 1 and pg.locator(f"#hk-rd-{did}-raum").input_value() == "Wohnküche")
    pg.locator(".rds-bar").get_by_role("button", name="Speichern").click()
    pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
    ok("Speichern: Raum in der Datenbank", einst(did)[2] == "Wohnküche", einst(did)[2])
    pg.locator(f"#hk-rd-{did}-raum").fill("Erdgeschoss")
    pg.locator(".rds-bar").get_by_role("button", name="Speichern").click()
    pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
    # Assistent & Sprache: Schalter und Auswahlen sofort, Text im Balken
    pg.locator(".rds-tab", has_text="Assistent").click()
    pg.wait_for_selector(f"#hk-rd-{did}-folge")
    pg.wait_for_selector(f"#hk-rd-{did}-theme")
    ok("kein ElevenLabs-Schluesselfeld auf der Display-Seite", pg.locator("#hk-rd-st-key").count() == 1 and not pg.locator(".rds-panel-tab:not([hidden]) #hk-rd-st-key").count()
       and pg.locator(".rds-panel-tab:not([hidden]) input[type=password]").count() == 0)
    ok("Display verweist auf 'Gilt für alle Displays'", "stehen unter „Gilt für alle Displays“" in pg.locator(".rds-panel-tab:not([hidden])").inner_text())
    pg.locator(f"#hk-rd-{did}-folge").click()
    pg.wait_for_timeout(600)
    ok("Folgemodus-Schalter speichert sofort (ohne Balken)", einst(did)[0].get("folgemodus") is False and pg.locator(".rds-bar").is_hidden(), einst(did)[0].get("folgemodus"))
    pg.select_option(f"#hk-rd-{did}-theme", "dunkel")
    pg.wait_for_timeout(600)
    ok("Erscheinungsbild speichert sofort", einst(did)[0].get("theme") == "dunkel", einst(did)[0].get("theme"))
    pg.locator(f"#hk-rd-{did}-an").fill("Hanna")
    pg.wait_for_selector(".rds-bar:not([hidden])")
    ok("Assistent-Name speichert nicht sofort", einst(did)[0].get("assistent") != "Hanna", einst(did)[0].get("assistent"))
    pg.locator(".rds-bar").get_by_role("button", name="Speichern").click()
    pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
    ok("Speichern: Assistent-Name in der Datenbank", einst(did)[0].get("assistent") == "Hanna", einst(did)[0].get("assistent"))
    # Verweis auf ElevenLabs fuehrt zur Uebersicht mit offener Stimme-Zeile
    pg.locator(".rds-panel-tab:not([hidden]) .rds-disc").click()
    pg.wait_for_selector(".rds-over:not([hidden]) #rds-acc-stimme:not([hidden])")
    pg.wait_for_selector("#hk-rd-st-key", state="visible", timeout=8000)
    ok("Verweis fuehrt zu 'Stimme (ElevenLabs)' in der Uebersicht, Feld sichtbar", pg.locator("#hk-rd-st-key").is_visible())
    ok("Zurueck zur Uebersicht: kein zusaetzlicher Verlaufseintrag", pg.evaluate("() => history.length") == n0)
    # nochmal oeffnen und Brotkrume
    pg.locator(".rds-dev-card[aria-label='Küche'] button", has_text="Einrichten").click()
    pg.wait_for_selector(".rds-crumb")
    pg.locator(".rds-crumb-b").click()
    pg.wait_for_selector(".rds-dev-card")
    ok("Brotkrume 'Raumdisplays' fuehrt zur Uebersicht", pg.locator(".rds-crumb").count() == 0 and pg.locator(".hk-set-raumdisplay > h3").inner_text() == "Raumdisplays")
    pg.locator(".rds-dev-card[aria-label='Küche'] button", has_text="Einrichten").click()
    pg.wait_for_selector(".rds-crumb")


if __name__ == "__main__":
    main()
