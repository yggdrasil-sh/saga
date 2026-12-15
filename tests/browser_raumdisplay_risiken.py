"""Browser: Raumdisplays (3682) - Risikofaelle der Display-Seite (Pruefer-Nachtrag zu browser_raumdisplay_seite.py).

Zwei Displays (Kueche mit Listen, HA-Freigaben und freiem Aktivierungswort, Flur gesperrt), HA-Attrappe auf Loopback:
- T1 Layout: eine Aenderung bleibt beim Reiterwechsel erhalten (Balken bleibt), "Verwerfen" stellt das Layout wieder her.
- T2 Sprache (Auswahl, sofort) ueberschreibt das Aktivierungswort nicht, auch nicht bei offenem Wort im Speicherbalken.
- T3 Zwei Tabs: Listen aus Tab A ueberschreiben die in Tab B gespeicherten HA-Freigaben nicht (Teil-PUT je Bereich).
- T4 Sperren/Entsperren auf der Display-Seite trifft genau dieses Display.
- T5 Entkoppeln auf der Display-Seite fragt nach, Abbrechen aendert nichts.
- T6/T7 Zurueck im Browser bzw. Escape mit Ungespeichertem fragt, "Weiter bearbeiten" behaelt Seite und Eingabe.
Python-Playwright (Chromium). Wegwerf-Konto rds-rvx; raeumt auf, stellt allowed_hosts und raum wieder her."""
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
A = "rds-rvx"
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
    print(f"\nBROWSER-RAUMDISPLAY-RISIKEN {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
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
    with connect() as c, c:
        c.execute("UPDATE raum_device SET gesperrt=TRUE, sperrgrund='besitzer' WHERE id=?", (did2,))
    req("PUT", f"/api/settings/raum/{did1}/freigaben", {"listen": [l_ein, l_fam]})
    req("PUT", f"/api/settings/raum/{did1}/ha", {"ha_modus": "saga", "ha_aktionen": [
        {"name": "Licht Küche", "entity_id": "light.kueche", "dienste": ["light.turn_on", "light.turn_off", "light.toggle"]},
        {"name": "Rollo Küche", "entity_id": "cover.rollladen", "dienste": ["cover.open_cover", "cover.close_cover"]}]})
    s, d = req("PUT", f"/api/settings/raum/{did1}/sprache", {"wake_word": "Computer"})
    ok("Vorbereitung: Aktivierungswort", s == 200, d)
    errs = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(locale="de-DE", viewport={"width": 1440, "height": 1000})
        ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)))
        def auf(pg, name, tab=None):
            pg.goto(BASE + "/dashboard?settings=raumdisplay")
            pg.wait_for_function("() => document.querySelectorAll('.rds-dar[data-state]').length === 2", timeout=15000)
            pg.locator(f".rds-dev-card[aria-label='{name}'] button", has_text="Einrichten").click()
            pg.wait_for_selector(".rds-crumb")
            if tab:
                pg.locator(".rds-tab", has_text=tab).click()
        # T1 Layout: Aenderung ueberlebt Reiterwechsel, Verwerfen nimmt sie zurueck
        auf(pg, "Küche", "Layout")
        pg.wait_for_selector(".hk-rl-tile[data-typ=zuhause]")
        pg.locator(".hk-rl-tile[data-typ=zuhause]").focus()
        pg.keyboard.press("Delete")
        pg.wait_for_selector(".rds-bar:not([hidden])")
        ok("T1 Layout: Entfernen meldet sich im Balken", "Layout" in pg.locator(".rds-bar .es-savebar-t").inner_text())
        pg.locator(".rds-tab", has_text="Freigaben").click()
        pg.wait_for_selector(".rds-panel-tab:not([hidden]) .rds-ha")
        pg.locator(".rds-tab", has_text="Layout").click()
        pg.wait_for_selector(".rds-panel-tab:not([hidden]) .hk-rl-tile", timeout=8000)
        pg.wait_for_timeout(500)
        ok("T1 Layout: nach Reiterwechsel weiter ohne Zuhause, Balken bleibt",
           pg.locator(".hk-rl-tile[data-typ=zuhause]").count() == 0 and pg.locator(".rds-bar").is_visible())
        ok("T1 Layout: nichts gespeichert", "layout" not in einst(did1)[0])
        pg.locator(".rds-bar").get_by_role("button", name="Verwerfen").click()
        pg.wait_for_selector(".hk-rl-tile[data-typ=zuhause]", timeout=8000)
        ok("T1 Verwerfen: Layout wieder vollstaendig, gleicher Reiter, Balken weg",
           pg.locator(".rds-tab[aria-selected=true]").inner_text() == "Layout" and pg.locator(".rds-bar").is_hidden())
        # T2 Sprache sofort: Aktivierungswort bleibt
        pg.locator(".rds-tab", has_text="Assistent").click()
        pg.wait_for_selector(f"#hk-rd-{did1}-sp")
        ok("T2 Aktivierungswort als Freitext geladen", pg.locator(f"#hk-rd-{did1}-wake").input_value() == "Computer")
        pg.select_option(f"#hk-rd-{did1}-sp", "th")
        pg.wait_for_timeout(800)
        e = einst(did1)[0]
        ok(f"T2 Sprache sofort gespeichert, Aktivierungswort unveraendert ({e.get('sprache')}, {e.get('wake_word')})",
           e.get("sprache") == "th" and e.get("wake_word") == "Computer", e)
        pg.locator(f"#hk-rd-{did1}-wake").fill("Jarvis")
        pg.wait_for_selector(".rds-bar:not([hidden])")
        pg.select_option(f"#hk-rd-{did1}-sp", "")
        pg.wait_for_timeout(800)
        e = einst(did1)[0]
        ok("T2 Sprache sofort bei offenem Wort im Balken: Wort noch alt, Balken bleibt",
           e.get("sprache") == "" and e.get("wake_word") == "Computer" and pg.locator(".rds-bar").is_visible(), e)
        pg.locator(".rds-bar").get_by_role("button", name="Speichern").click()
        pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
        e = einst(did1)[0]
        ok("T2 Speichern: Wort neu, Sprache bleibt", e.get("wake_word") == "Jarvis" and e.get("sprache") == "", e)
        # T3 zwei Tabs: Listen aus Tab A ueberschreiben HA aus Tab B nicht
        pgB = ctx.new_page()
        auf(pg, "Küche")
        pg.wait_for_selector(".rds-panel-tab:not([hidden]) .rds-ha")
        auf(pgB, "Küche")
        pgB.wait_for_selector(".rds-panel-tab:not([hidden]) .rds-ha")
        pgB.locator(".rds-ha").nth(1).get_by_role("button", name="Entfernen").click()
        pgB.locator(".rds-bar").get_by_role("button", name="Speichern").click()
        pgB.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
        pg.locator(f"#rds-f-{did1}-listen-{l_fam}").click()
        pg.locator(".rds-bar").get_by_role("button", name="Speichern").click()
        pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
        e = einst(did1)[0]
        ok("T3 zwei Tabs: Listen aus A gespeichert, HA aus B bleibt",
           e.get("listen") == [l_ein] and [x["entity_id"] for x in e.get("ha_aktionen", [])] == ["light.kueche"], e)
        pgB.close()
        # T4 Sperren auf der Display-Seite trifft das richtige Geraet
        auf(pg, "Flur")
        pg.locator(".rds-head").get_by_role("button", name="Entsperren").click()
        pg.wait_for_function("() => document.querySelector('.rds-head .btn').textContent === 'Sperren'", timeout=8000)
        ok("T4 Display-Seite Entsperren: Flur frei, Kueche unveraendert", einst(did2)[3] is False and einst(did1)[3] is False)
        pg.locator(".rds-head").get_by_role("button", name="Sperren").click()
        pg.wait_for_function("() => document.querySelector('.rds-head .btn').textContent === 'Entsperren'", timeout=8000)
        ok("T4 Display-Seite Sperren: Flur gesperrt, Kueche frei", einst(did2)[3] is True and einst(did1)[3] is False)
        # T5 Entkoppeln von der Display-Seite fragt, Abbrechen aendert nichts
        pg.locator(".rds-head").get_by_role("button", name="Entkoppeln").click()
        pg.wait_for_selector(".hk-ask")
        ok("T5 Entkoppeln auf der Display-Seite fragt nach (mit Namen)", "Flur" in pg.locator(".hk-ask").inner_text())
        pg.locator(".hk-ask .btn", has_text="Abbrechen").click()
        pg.wait_for_selector(".hk-ask", state="detached")
        ok("T5 Abbrechen: Flur bleibt", einst(did2) is not None and pg.locator(".rds-crumb").count() == 1)
        # T6 Zurueck im Browser mit Ungespeichertem fragt
        pg.locator(".rds-tab", has_text="Name & Raum").click()
        pg.locator(f"#hk-rd-{did2}-raum").fill("Diele")
        pg.wait_for_selector(".rds-bar:not([hidden])")
        pg.go_back()
        pg.wait_for_selector(".hk-ask", timeout=5000)
        ok("T6 Zurueck im Browser mit Ungespeichertem: Rueckfrage", "verwerfen" in pg.locator(".hk-ask").inner_text())
        pg.locator(".hk-ask .btn", has_text="Weiter bearbeiten").click()
        pg.wait_for_selector(".hk-ask", state="detached")
        ok("T6 Weiter bearbeiten: Display-Seite und Eingabe bleiben",
           pg.locator(".rds-crumb").count() == 1 and pg.locator(f"#hk-rd-{did2}-raum").input_value() == "Diele")
        # T7 Escape (Einstellungen schliessen) mit Ungespeichertem fragt
        pg.keyboard.press("Escape")
        pg.wait_for_selector(".hk-ask", timeout=5000)
        ok("T7 Schliessen mit Ungespeichertem: Rueckfrage", pg.locator(".hk-ask").count() == 1)
        pg.locator(".hk-ask .btn", has_text="Weiter bearbeiten").click()
        pg.wait_for_selector(".hk-ask", state="detached")
        ok("T7 danach: nichts gespeichert", einst(did2)[2] == "Obergeschoss", einst(did2)[2])
        ctx.close()
        b.close()
    ok(f"keine Seitenfehler ({errs[:3]})", not errs, errs)


if __name__ == "__main__":
    main()
