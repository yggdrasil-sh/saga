"""Browser: Layout-Editor des Raumdisplays (Bugs-DB 3027, static/raumdisplay.js layoutEditor, saga/raum_layout.py).

Ein Konto mit einem Display (ohne gespeichertes Layout):
- Reiter "Layout" der Display-Seite (3682) zeigt die Vorschau 3:2 mit dem Standard (Uhr 2x1 oben links, Termine 2x2 darunter, Listen 2x2 oben rechts,
  Zuhause 2x1 darunter), Hinweis "Standard-Layout", Bausteine Timer und "Zuletzt gesagt".
- Ziehen mit der Maus: Kachel Zuhause entfernen (Entf), Baustein Timer auf das freie Feld unten rechts ziehen -> sitzt dort.
- Tastatur/Pfeil-Knoepfe: Uhr waehlen, Pfeil nach unten tauscht mit Termine (gleich breit), Pfeiltaste nach oben zurueck,
  Groesse per Auswahl; besetztes Ziel meldet "Dort ist kein Platz".
- Speichern -> in der DB und in /zustand des Displays; nach Neuladen steht das gespeicherte Layout im Editor.
- "Standard wiederherstellen" + Speichern -> Schluessel weg. Schmal (390 px): kein waagerechtes Scrollen. Konsole fehlerfrei.
- SHOTS=<ordner>: layout-editor-*.png (Editor, Ziehen, Tastaturweg, nach Speichern, schmal, dunkel).
Python-Playwright (Chromium). Wegwerf-Konten rdlw-*; raeumt auf."""
import base64, http.client, json, os, sys, time, urllib.parse
from itsdangerous import TimestampSigner
from playwright.sync_api import sync_playwright
import auth
from db import connect

BASE = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099")
B_ = urllib.parse.urlparse(BASE)
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
A = "rdlw-a"
SHOTS = os.environ.get("SHOTS", "")
res = []


def ok(n, c, info=""):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:400], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 600, "lo": "x"}).encode())).decode()


def zustand(tok):
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=30)
    c.request("GET", "/api/raum/v1/zustand", headers={"Host": HOST, "Authorization": "Bearer " + tok})
    r = c.getresponse(); d = json.loads(r.read()); c.close()
    return d


def einst(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    return r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rdlw-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("note", "raum_device", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rdlw-%'")


def shot(loc, name, wo="start"):
    """Bild des Einstellungsdialogs, Block Layout oben im sichtbaren Bereich (der Block ist hoeher als der Dialog)."""
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        loc.evaluate("(b, wo) => b.scrollIntoView({block: wo})", wo)
        loc.page.locator(".hk-dialog-set").first.screenshot(path=os.path.join(SHOTS, f"layout-editor-{name}.png"))


def kacheln(pg):
    """{typ: (spalte, zeile, w, h)} aus den echten Positionen der Kacheln in der Vorschau (Feldraster aus dem Rahmen)."""
    return pg.evaluate("""() => {
      const g = document.querySelector('.hk-rl-grid'), r = g.getBoundingClientRect(), cs = getComputedStyle(g);
      const pl = parseFloat(cs.paddingLeft), pt = parseFloat(cs.paddingTop), gap = parseFloat(cs.columnGap);
      const fw = (r.width - 2 * pl - 3 * gap) / 4, fh = (r.height - 2 * pt - 2 * parseFloat(cs.rowGap)) / 3;
      const o = {};
      g.querySelectorAll('.hk-rl-tile').forEach(t => { const b = t.getBoundingClientRect();
        o[t.dataset.typ] = [Math.round((b.left - r.left - pl) / (fw + gap)), Math.round((b.top - r.top - pt) / (fh + gap)),
                            Math.round((b.width + gap) / (fw + gap)), Math.round((b.height + gap) / (fh + gap))]; });
      return o; }""")


def oeffnen(pg):
    pg.goto(BASE + "/dashboard?settings=raumdisplay")
    pg.wait_for_selector(".rds-dev-card", timeout=15000)
    pg.locator(".rds-dev-card").first.get_by_role("button", name="Einrichten").click()
    pg.wait_for_selector(".rds-crumb", timeout=10000)
    pg.locator(".rds-tab", has_text="Layout").click()
    blk = pg.locator(".rds-panel-tab:not([hidden])")
    pg.wait_for_selector(".hk-rl-tile", timeout=10000)
    blk.scroll_into_view_if_needed()
    return blk


def ziehen(pg, quelle, ziel_x, ziel_y):
    quelle.scroll_into_view_if_needed()
    b = quelle.bounding_box()
    pg.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
    pg.mouse.down()
    for i in range(1, 11):
        pg.mouse.move(b["x"] + b["width"] / 2 + (ziel_x - b["x"] - b["width"] / 2) * i / 10,
                      b["y"] + b["height"] / 2 + (ziel_y - b["y"] - b["height"] / 2) * i / 10)
        pg.wait_for_timeout(20)


def feld_mitte(pg, x, y):
    return pg.evaluate("""([x, y]) => { const g = document.querySelector('.hk-rl-grid').getBoundingClientRect();
      return [g.left + g.width * (x + .5) / 4, g.top + g.height * (y + .5) / 3]; }""", [x, y])


def run(raum):
    did, tok = raum.anlegen(A, "Küche", "Küche")
    STD = {"uhr": [0, 0, 2, 1], "termine": [0, 1, 2, 2], "liste": [2, 0, 2, 2], "zuhause": [2, 2, 2, 1]}
    errs = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(locale="de-DE", viewport={"width": 1300, "height": 1400}, color_scheme="light")
        ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
        pg = ctx.new_page()
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
        blk = oeffnen(pg)
        g = pg.locator(".hk-rl-grid").bounding_box()
        ok(f"Vorschau 3:2 ({g['width']:.0f} x {g['height']:.0f})", abs(g["width"] / g["height"] - 1.5) < 0.02, g)
        ok("Standard ohne eigenes Zutun: Uhr/Termine links, Listen/Zuhause rechts", kacheln(pg) == STD, kacheln(pg))
        ok("Hinweis Standard-Layout, Bausteine Timer und Zuletzt gesagt",
           "Standard-Layout" in blk.locator(".hk-status").last.inner_text()
           and sorted(pg.locator(".hk-rl-baustein").evaluate_all("e => e.map(x => x.dataset.typ)")) == ["timer", "zuletzt"])
        shot(blk, "1-standard")

        # --- Maus: Zuhause entfernen, Timer ziehen ---------------------------------------------------------------------
        pg.locator(".hk-rl-tile[data-typ=zuhause]").click()
        pg.keyboard.press("Delete")
        pg.wait_for_selector(".hk-rl-baustein[data-typ=zuhause]")
        pg.locator(".hk-rl-baustein[data-typ=timer]").scroll_into_view_if_needed()
        x, y = feld_mitte(pg, 3, 2)
        ziehen(pg, pg.locator(".hk-rl-baustein[data-typ=timer]"), x, y)
        mark_ok = pg.evaluate("() => { const m = document.querySelector('.hk-rl-mark'); return !!m && !m.hidden && !m.classList.contains('bad'); }")
        ok("beim Ziehen: gruene Markierung auf dem freien Feld", mark_ok)
        shot(blk, "2-ziehen")
        pg.mouse.up()
        k = kacheln(pg)
        ok(f"Timer sitzt nach dem Loslassen unten rechts (1x1) ({k.get('timer')})", k.get("timer") == [3, 2, 1, 1], k)
        pg.locator(".hk-rl-baustein[data-typ=zuletzt]").scroll_into_view_if_needed()
        x, y = feld_mitte(pg, 0, 0)
        ziehen(pg, pg.locator(".hk-rl-baustein[data-typ=zuletzt]"), x, y)
        rot = pg.evaluate("() => { const m = document.querySelector('.hk-rl-mark'); return !!m && m.classList.contains('bad'); }")
        pg.mouse.up()
        ok("besetztes Ziel: rote Markierung, nichts eingefuegt", rot and "zuletzt" not in kacheln(pg) and "kein Platz" in blk.locator(".hk-status").last.inner_text())

        # --- Tastatur und Pfeil-Knoepfe ---------------------------------------------------------------------------------
        uhr = pg.locator(".hk-rl-tile[data-typ=uhr]")
        uhr.focus(); pg.keyboard.press("Enter")
        pg.wait_for_selector(".hk-rl-pfeil")
        pg.locator(".hk-rl-pfeil[aria-label='Nach unten']").click()
        k = kacheln(pg)
        ok(f"Pfeil nach unten tauscht Uhr und Termine ({k.get('uhr')}, {k.get('termine')})", k.get("uhr") == [0, 2, 2, 1] and k.get("termine") == [0, 0, 2, 2], k)
        foc = pg.evaluate("() => document.activeElement && document.activeElement.getAttribute('aria-label')")
        ok(f"Fokus bleibt auf dem Pfeil-Knopf ({foc})", foc == "Nach unten")
        shot(blk, "3-tastatur")
        pg.locator(".hk-rl-tile[data-typ=uhr]").focus()
        pg.keyboard.press("ArrowUp")
        k = kacheln(pg)
        ok("Pfeiltaste nach oben tauscht zurueck", k.get("uhr") == [0, 0, 2, 1] and k.get("termine") == [0, 1, 2, 2], k)
        pg.keyboard.press("ArrowRight")
        pg.wait_for_timeout(100)
        ok(f"besetzt: Uhr bleibt, Ansage ({pg.locator('.hk-rl-sr').inner_text()})", kacheln(pg).get("uhr") == [0, 0, 2, 1]
           and "kein Platz" in pg.locator(".hk-rl-sr").inner_text())
        pg.select_option(".hk-rl-gs", "1x1")
        k = kacheln(pg)
        ok(f"Groesse 1x1 ueber die Auswahl ({k.get('uhr')})", k.get("uhr") == [0, 0, 1, 1], k)
        pg.locator(".hk-rl-tile[data-typ=uhr]").focus()
        pg.keyboard.press("ArrowRight")
        ok("danach Pfeil nach rechts in das frei gewordene Feld", kacheln(pg).get("uhr") == [1, 0, 1, 1], kacheln(pg))
        pg.locator(".hk-rl-baustein[data-typ=zuletzt]").click()
        k = kacheln(pg)
        ok(f"Baustein per Klick: Zuletzt gesagt im ersten freien Feld ({k.get('zuletzt')})", k.get("zuletzt") == [0, 0, 1, 1], k)

        # --- Speichern ------------------------------------------------------------------------------------------------
        ok("Aenderung am Layout meldet sich im Speicherbalken", "Layout" in pg.locator(".rds-bar:not([hidden]) .sp-savebar-t").inner_text())
        pg.locator(".rds-bar:not([hidden])").get_by_role("button", name="Speichern").click()
        pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
        shot(blk, "4-gespeichert")
        shot(blk, "4b-gespeichert-meldung", "end")
        e = einst(did).get("layout") or {}
        erwartet = sorted([{"typ": "zuletzt", "x": 0, "y": 0, "w": 1, "h": 1}, {"typ": "uhr", "x": 1, "y": 0, "w": 1, "h": 1},
                           {"typ": "liste", "x": 2, "y": 0, "w": 2, "h": 2}, {"typ": "termine", "x": 0, "y": 1, "w": 2, "h": 2},
                           {"typ": "timer", "x": 3, "y": 2, "w": 1, "h": 1}], key=lambda x: (x["y"], x["x"]))
        ok(f"gespeichert in der DB ({e})", e == {"version": 1, "kacheln": erwartet}, e)
        z = zustand(tok)
        ok("/zustand des Displays liefert es", z.get("layout", {}).get("kacheln") == erwartet and z["layout"]["standard"] is False, z.get("layout"))
        blk = oeffnen(pg)
        k = kacheln(pg)
        ok(f"nach Neuladen steht das gespeicherte Layout im Editor ({k})", k == {x["typ"]: [x["x"], x["y"], x["w"], x["h"]] for x in erwartet}, k)

        # --- Standard wiederherstellen -------------------------------------------------------------------------------
        blk.locator("button", has_text="Standard wiederherstellen").click()
        ok("Standard wiederherstellen setzt die Vorschau zurueck", kacheln(pg) == STD, kacheln(pg))
        pg.locator(".rds-bar:not([hidden])").get_by_role("button", name="Speichern").click()
        pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)
        ok("Standard gespeichert -> Schluessel weg, /zustand Standard", "layout" not in einst(did) and zustand(tok)["layout"]["standard"] is True)
        ctx.close()

        # --- dunkel und schmal ------------------------------------------------------------------------------------------
        for scheme, vp, tag, touch in (("dark", {"width": 1300, "height": 1000}, "5-dunkel", False), ("light", {"width": 390, "height": 844}, "6-schmal", True)):
            ctx = b.new_context(locale="de-DE", viewport=vp, color_scheme=scheme, is_mobile=touch, has_touch=touch)
            ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)))
            blk = oeffnen(pg)
            pg.locator(".hk-rl-tile[data-typ=liste]").click()
            pg.wait_for_selector(".hk-rl-pfeil")
            if touch:
                breit = pg.evaluate("() => [...document.querySelectorAll('.hk-set-raumdisplay .rds-panel-tab *')].some(e => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflowX === 'auto') || document.documentElement.scrollWidth > innerWidth")
                ok("schmal: kein waagerechtes Scrollen", not breit)
                klein = pg.evaluate("() => [...document.querySelectorAll('.hk-rl-pfeil, .hk-rl-baustein')].filter(e => e.getBoundingClientRect().height < 40).length")
                ok(f"schmal: Pfeile und Bausteine mind. 40 px hoch ({klein} zu klein)", klein == 0)
                shot(blk, tag)
                # Finger (CDP-Touch): ohne langen Druck verschiebt Ziehen nichts (die Seite scrollt), mit langem Druck schon
                cdp = ctx.new_cdp_session(pg)

                def finger(von, nach, warten):
                    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": von[0], "y": von[1]}]})
                    pg.wait_for_timeout(warten)
                    for i in range(1, 9):
                        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [
                            {"x": von[0] + (nach[0] - von[0]) * i / 8, "y": von[1] + (nach[1] - von[1]) * i / 8}]})
                        pg.wait_for_timeout(25)
                    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
                    pg.wait_for_timeout(300)

                def wege():
                    pg.locator(".hk-rl-baustein[data-typ=timer]").evaluate("b => b.scrollIntoView({block: 'end'})")
                    bb = pg.locator(".hk-rl-baustein[data-typ=timer]").bounding_box()
                    return (bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2), feld_mitte(pg, 3, 2)
                pg.locator(".hk-rl-tile[data-typ=zuhause]").click()
                pg.locator(".hk-rl-steuer .btn-danger").click()
                von, nach = wege()
                finger(von, nach, 60)
                ok(f"Finger ohne langen Druck: nichts eingefuegt ({sorted(kacheln(pg))})", "timer" not in kacheln(pg))
                von, nach = wege()
                finger(von, nach, 700)
                ok(f"Finger mit langem Druck zieht Timer nach unten rechts ({kacheln(pg).get('timer')}, Ziel {nach[1]:.0f})",
                   kacheln(pg).get("timer") == [3, 2, 1, 1], kacheln(pg))
                shot(blk, tag + "-finger")
            else:
                shot(blk, tag)
            ctx.close()
        b.close()
    ok(f"Konsole fehlerfrei ({errs[:3]})", not errs)


def main():
    from saga import raum
    cleanup()
    snap = dict(auth.settings(fresh=True).get("raum") or {})
    cur = dict(snap or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    auth.create_user(A, "Raum-Web-123", "Test Person A")
    time.sleep(5.6)
    try:
        run(raum)
    finally:
        cleanup()
        auth.save_setting("raum", snap or dict(auth.DEFAULTS["raum"]), clear=() if snap.get("api_key") else ("api_key",))
    print(f"\nBROWSER-RAUM-LAYOUT {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
        print(f"\nBROWSER-RAUM-LAYOUT {sum(res)}/{len(res)} - FEHLER")
        sys.exit(1)
