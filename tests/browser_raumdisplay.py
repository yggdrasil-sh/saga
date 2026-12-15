"""Browser: Einstellungen > Verbindungen > Raumdisplays (Bugs-DB 2958, static/raumdisplay.js).

Ein Konto mit zwei Raumdisplays (eins gesperrt), drei Listen (eigene, geteilt mit Bearbeiten, geteilt nur lesen), einer als
Gedaechtnis gebundenen Datenbank (darf nicht erscheinen) und gesetztem "Diktat nur auf dem Geraet":
- Eintrag in der Gruppe Verbindungen, Hinweistext (Notizen/Datenbanken/Chats/Gedaechtnis nie freigebbar), je Display Status,
  zuletzt gesehen, App-Version, Raum; Gedaechtnis-Datenbank fehlt in der Auswahl; "nur lesen" und "geteilt" stehen dabei.
- Checklisten-Seiten (3044): nur die Seite mit Checkliste in der Auswahl, die ohne fehlt; mit den Listen gespeichert.
  Schalter "Abgehakte Punkte morgens aufraeumen" (3060): aus und gesperrt, bis die Seite freigegeben ist; gespeichert.
- Freigaben speichern (Haken, Speichern -> in der Datenbank), Name/Raum, Assistent mit Aktivierungswort und Sprache (Thai),
  Aktivierungswort (3188): alte App = Freitext ohne Platzhalter mit Hinweis; gemeldete Modelle = Auswahl, gespeichertes
  Wort ohne Modell als Warnung, Auswahl speichert die Kennung,
  Sperren/Entsperren, Entkoppeln mit Rueckfrage (Abbrechen aendert nichts), Schalter Spracherkennung ueber Saga: Rueckfrage mit
  Hinweis, grund_hinweis mit Knopf zu Einstellungen > Assistent (Fokus auf #hk-saga-dict).
- Sprachassistent fuers Konto (2963): Verbrauch, eigener Schluessel speichern (Feld danach leer, Wert nie auf der Seite)
  und loeschen mit Rueckfrage.
- Design per Sprache (3236): "Aktiviere das Design X" (alle fuenf) -> Feld Erscheinungsbild zeigt X; "Nimm wieder das alte
  Design" -> das vorherige; Speichern ohne Aenderung laesst Design und Vorher stehen. SHOTS: raumdisplay-design-<id>.png.
- Schmale Ansicht (390 px): kein waagerechtes Scrollen, Ziele mindestens 40 px hoch. Fehlerfrei in der Konsole.
- SHOTS=<ordner>: Bilder hell/dunkel, breit/schmal (raumdisplay-<breit|schmal>-<hell|dunkel>-<nachher|vorher>.png);
  VORHER=1: nur die Einstellungsseite ohne den neuen Bereich (Stand vor 2958) fuer die Vorher-Bilder.
Python-Playwright (Chromium). Wegwerf-Konten rdw-*; raeumt auf. Umgebung wie die anderen Tests."""
import base64, http.client, json, os, re, sys, time, urllib.parse
from itsdangerous import TimestampSigner
from playwright.sync_api import sync_playwright
import auth
from db import connect

BASE = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099")
B_ = urllib.parse.urlparse(BASE)
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
A, BB = "rdw-a", "rdw-b"
SHOTS = os.environ.get("SHOTS", "")
VORHER = bool(os.environ.get("VORHER"))
res = []
TOK1 = ""


def hallo(tok, body):
    """Wie das Display: POST /api/raum/v1/hallo mit Bearer sgr_ (3188: Wake-Word-Modelle melden)."""
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=30)
    c.request("POST", "/api/raum/v1/hallo", body=json.dumps(body),
              headers={"Host": HOST, "Authorization": "Bearer " + tok, "Content-Type": "application/json", "X-Saga": "1"})
    r = c.getresponse(); r.read(); c.close()
    return r.status


def ok(n, c, info=""):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:400], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 600, "lo": "x"}).encode())).decode()


def req(m, p, who=A, body=None):
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=30)
    h = {"Host": HOST, "Accept-Language": "de", "Cookie": "saga=" + ck(who), "X-Saga": "1"}
    raw = json.dumps(body) if body is not None else None
    if raw:
        h["Content-Type"] = "application/json"
    c.request(m, p, body=raw, headers=h)
    r = c.getresponse(); data = r.read(); c.close()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data


def mkdb(who, title):
    s, d = req("POST", "/api/notes", who, {"kind": "database", "title": title})
    assert s == 200, d
    s, d2 = req("PATCH", f"/api/notes/{d['id']}", who, {"schema": {
        "props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}], "views": [{"id": "a", "name": "A", "type": "table"}],
        "tasks": {"done": "ok"}}})
    assert s == 200, d2
    return d["id"]


def mkpage(who, title, blocks):
    s, d = req("POST", "/api/notes", who, {"title": title})
    assert s == 200, d
    s, d2 = req("PATCH", f"/api/notes/{d['id']}", who, {"body": json.dumps({"blocks": blocks}), "format": "blocks"})
    assert s == 200, d2
    return d["id"]


def share(owner, nid, target, role):
    from saga.core import local_ref
    s, d = req("PUT", f"/api/notes/{nid}/shares", owner, {"type": "user", "target": local_ref(target), "role": role})
    assert s == 200, d


def einst(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen, name, raum, gesperrt FROM raum_device WHERE id=?", (did,)).fetchone()
    e = r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")
    return e, r[1], r[2], bool(r[3])


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rdw-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("note", "raum_device", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rdw-%'")


def shot(pg, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, f"raumdisplay-{name}.png"))


def open_settings(pg, key):
    pg.goto(BASE + f"/dashboard?settings={key}")
    pg.wait_for_selector(".hk-dialog-set", timeout=15000)
    pg.wait_for_timeout(500)


def main():
    from saga import raum
    cleanup()
    snap = dict(auth.settings(fresh=True).get("raum") or {})
    keep_share = auth.settings(fresh=True).get("share_enabled")
    cur = dict(snap or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    auth.save_setting("share_enabled", True)
    prev_ai = dict(auth.settings(fresh=True)["ai"])
    # KI-Assistent eingerichtet (Faehigkeit ai fuer den Besitzer; das Modell wird hier nie aufgerufen) - sonst ist der Grund
    # "keine KI" und es gibt keinen Weg zu Einstellungen > Assistent
    auth.save_setting("ai", {"enabled": True, "provider": "openai", "url": "http://127.0.0.1:9/v1", "model": "fake-plan", "api_key": "",
                             "groups": [], "timeout": 10, "quota": 0, "context": 8000, "history": False,
                             "pinned": ["127.0.0.1"], "chat": False, "web": False, "caps": {}})
    auth.create_user(A, "Raum-Web-123", "Test Person A")
    auth.create_user(BB, "Raum-Web-123", "Test Person B")
    time.sleep(5.6)
    try:
        run(raum)
    finally:
        cleanup()
        auth.save_setting("ai", prev_ai)
        auth.save_setting("raum", snap or dict(auth.DEFAULTS["raum"]), clear=() if snap.get("api_key") else ("api_key",))
        if keep_share is not None:
            auth.save_setting("share_enabled", keep_share)
    print(f"\nBROWSER-RAUMDISPLAY {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)


def run(raum):
    l_ein = mkdb(A, "Einkaufsliste")
    l_fam = mkdb(BB, "Familienliste")
    l_lesen = mkdb(BB, "Vorratsliste")
    l_mem = mkdb(A, "Erinnerungen")
    p_zettel = mkpage(A, "Einkaufszettel", [{"id": "k1", "type": "header", "data": {"text": "Obst", "level": 2}},
                                            {"id": "c1", "type": "list", "data": {"style": "checklist", "meta": {}, "items": [
                                                {"content": "Äpfel", "meta": {"checked": False}, "items": []}]}}])
    mkpage(A, "Ohne Haken", [{"id": "p1", "type": "paragraph", "data": {"text": "nur Text"}}])
    share(BB, l_fam, A, "edit")
    share(BB, l_lesen, A, "view")
    with connect() as c, c:
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?,?,?)", (A, "memory.db", str(l_mem)))
    global TOK1
    did1, TOK1 = raum.anlegen(A, "Küche", "Erdgeschoss", app_version="0.3.1")
    did2, _ = raum.anlegen(A, "Flur", "Obergeschoss", app_version="0.3.0")
    with connect() as c, c:                             # 3081: eine freigegebene HA-Aktion und -Anzeige fuers Namensfeld
        c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?",
                  (json.dumps({"ha_aktionen": [{"id": "a1", "name": "Licht Kueche", "entity_id": "light.kueche", "dienst": "light.turn_on", "device_class": ""}],
                               "ha_anzeigen": [{"id": "z1", "name": "Temperatur", "entity_id": "sensor.temp", "device_class": ""}]}), did1))
    now = time.time()
    with connect() as c, c:
        c.execute("UPDATE raum_device SET last_seen=? WHERE id=?", (now - 150, did1))
        c.execute("UPDATE raum_device SET last_seen=?, gesperrt=TRUE, sperrgrund='besitzer' WHERE id=?", (now - 86400 * 3, did2))
    from saga import ai_saga
    with connect() as c, c:
        ai_saga._set_prefs(c, A, {"dictation": "device"})
    errs = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        for scheme in ("light", "dark"):
            for wide in (True, False):
                vp = {"width": 1300, "height": 900} if wide else {"width": 390, "height": 844}
                ctx = b.new_context(locale="de-DE", viewport=vp, color_scheme=scheme, is_mobile=not wide, has_touch=not wide)
                ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
                pg = ctx.new_page()
                pg.on("pageerror", lambda e: errs.append(str(e)))
                pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "favicon" not in m.text else None)
                tag = f"{'breit' if wide else 'schmal'}-{'hell' if scheme == 'light' else 'dunkel'}"
                if VORHER:
                    open_settings(pg, "apps")
                    shot(pg, f"{tag}-vorher")
                    if wide:
                        ok("Vorher: kein Eintrag Raumdisplays", pg.locator("#hk-tab-raumdisplay").count() == 0)
                    ctx.close()
                    continue
                open_settings(pg, "raumdisplay")
                uebersicht_warten(pg)
                if scheme == "light" and wide:                  # die ganze Szene einmal (sie veraendert die Daten)
                    szene_breit(raum, pg, did1, did2, l_ein, l_fam, l_lesen, l_mem, p_zettel)
                elif not wide and scheme == "light":
                    szene_schmal(pg)
                display_oeffnen(pg, 0, "Freigaben")
                pg.locator(".rds-ha").first.get_by_role("button", name="Bearbeiten").click()
                zl = pg.locator(".rds-ha-edit:not([hidden])").first
                zl.wait_for(timeout=10000)
                ni = zl.locator("input[type=text]")
                bx = ni.bounding_box()
                lb = zl.locator("label.hk-rd-ha-l")
                ok(f"3081 HA-Namensfeld {tag}: Breite >= 120 px ({bx and round(bx['width'])})", bool(bx) and bx["width"] >= 120, bx)
                ok(f"3081 HA-Namensfeld {tag}: sichtbares Label, mit dem Feld verknuepft",
                   lb.is_visible() and lb.inner_text() == "Name auf dem Display" and lb.get_attribute("for") == ni.get_attribute("id"), lb.inner_text())
                ok(f"3081 HA-Zeile {tag}: kein Checkbox-Quadrat mehr (Hoehe < 60 px)", ni.bounding_box()["height"] < 60)
                if SHOTS:
                    os.makedirs(SHOTS, exist_ok=True)
                    zl.scroll_into_view_if_needed()
                    zl.screenshot(path=os.path.join(SHOTS, f"ha-zeile-{tag}.png"))
                shot(pg, f"{tag}-nachher")
                ctx.close()
        b.close()
    ok(f"keine Fehler in der Browser-Konsole ({errs[:3]})", not errs, errs)


# --- Hilfen fuer die neue Oberflaeche (3682): Uebersicht, Display-Seite mit Reitern, Speicherbalken ---------------------------
def uebersicht_warten(pg):
    pg.wait_for_selector(".rds-dev-card", timeout=15000)
    pg.wait_for_function("() => document.querySelectorAll('.rds-dar[data-state]').length === document.querySelectorAll('.rds-dev-card').length", timeout=10000)


def warten_geladen(pg):
    pg.wait_for_function("""() => { const p = document.querySelector('.rds-panel-tab:not([hidden])');
        return !!p && !!p.querySelector('.es-card') && !p.textContent.includes('Lädt'); }""", timeout=15000)


def display_oeffnen(pg, nr, tab=None):
    """Unteransicht des nr-ten Displays (Zaehlung ab 0) ueber 'Einrichten'; optional gleich ein Reiter."""
    pg.locator(".rds-dev-card").nth(nr).get_by_role("button", name="Einrichten").click()
    pg.wait_for_selector(".rds-crumb", timeout=10000)
    reiter(pg, tab or "Freigaben")


def reiter(pg, name):
    pg.locator(".rds-tab", has_text=re.compile("^" + re.escape(name))).click()
    warten_geladen(pg)
    return pg.locator(".rds-panel-tab:not([hidden])")


def balken_speichern(pg):
    pg.locator(".rds-bar:not([hidden])").get_by_role("button", name="Speichern").click()
    pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=8000)


def zur_uebersicht(pg):
    pg.locator(".rds-crumb-b").click()
    uebersicht_warten(pg)


def warte_db(did, fn, sek=8):
    """Sofort gespeicherte Schalter: kurz auf die Datenbank warten."""
    ende = time.time() + sek
    while time.time() < ende:
        if fn(einst(did)[0]):
            return True
        time.sleep(0.2)
    return False


def szene_breit(raum, pg, did1, did2, l_ein, l_fam, l_lesen, l_mem, p_zettel):
    nav = pg.evaluate("() => { const b = document.querySelector('#hk-tab-raumdisplay'); const g = b && b.closest('.hk-setnav-g');"
                      " return { has: !!b, group: g && g.querySelector('.hk-setnav-h').textContent, cur: b && b.getAttribute('aria-current'), label: b && b.textContent }; }")
    ok(f"Eintrag 'Raumdisplays' in der Gruppe Geraete & Verbindungen, geoeffnet ({nav})", nav["has"] and nav["group"] == "Geräte & Verbindungen" and nav["cur"] == "page", nav)
    txt = pg.locator(".hk-set-raumdisplay").inner_text()
    ok("fester Hinweis: Notizen, Datenbanken, Chats und Gedaechtnis nie freigebbar", "Notizen, Datenbanken, Chats und Gedächtnis sind für Displays grundsätzlich nicht freigebbar" in txt, txt[:300])
    pg.locator("#rds-disc-privat").click()                              # 2969: Hinweis 'Was passiert mit dem Gesagten?', aufklappbar
    dp = pg.locator("#rds-acc-privat")
    ok("2969 Hinweis 'Was passiert mit dem Gesagten?': Titel stimmt", pg.locator("#rds-disc-privat .es-row-n").inner_text() == "Was passiert mit dem Gesagten?")
    dt = dp.inner_text()
    ok("2969 Hinweis aufgeklappt: Ton bleibt am Display, Text an Saga und Anthropic, gespeichert nur Eintraege",
       "Aufnahme bleibt dort" in dt and "Anthropic (Claude)" in dt and "Listeneinträge" in dt and "weder in der Datenbank noch im Log" in dt
       and "endet nach 90 Sekunden Pause" in dt and "Einfache deutsche Sätze" in dt and "Werten aus Home Assistant" in dt, dt[:600])
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        dp.scroll_into_view_if_needed()
        dp.screenshot(path=os.path.join(SHOTS, "raumdisplay-hinweis-gesagtes.png"))
    pg.locator("#rds-disc-privat").click()
    cards = pg.locator(".rds-dev-card")
    ok("zwei Displays", cards.count() == 2, cards.count())
    c1, c2 = cards.nth(0).inner_text(), cards.nth(1).inner_text()
    ok("Display 1: Name, Raum, Aktiv, zuletzt gesehen, App-Version", "Küche" in c1 and "Erdgeschoss" in c1 and "Aktiv" in c1 and "0.3.1" in c1 and "vor" in c1, c1)
    ok("Display 2: Gesperrt, Entsperren-Knopf, vor 3 Tagen", "Gesperrt" in c2 and "Entsperren" in c2 and "Flur" in c2 and "vor 3 Tagen" in c2, c2)
    ok("Display 1: Zeile Darf nennt die HA-Freigaben", "Darf:" in c1 and "1 Gerät zuhause" in c1 and "1 Wert angezeigt" in c1, c1)
    display_oeffnen(pg, 0, "Freigaben")
    pn = pg.locator(".rds-panel-tab:not([hidden])")
    opts = pn.locator("label.es-row:has(input[data-kind=listen])")
    names = [o.inner_text() for o in opts.all()]
    ok(f"Auswahl: drei Listen, Gedaechtnis-Datenbank fehlt ({names})", len(names) == 3 and not any("Erinnerungen" in n for n in names)
       and any("Einkaufsliste" in n for n in names) and any("Familienliste" in n and "geteilt" in n for n in names)
       and any("Vorratsliste" in n and "nur lesen" in n for n in names), names)
    ok("kein Kalender verbunden: Hinweis", "Kein Kalender verbunden" in pn.inner_text(), pn.inner_text()[-300:])
    # Freigaben speichern: Schalter sammeln sich im Speicherbalken
    opts.filter(has_text="Einkaufsliste").locator("input").check()
    opts.filter(has_text="Familienliste").locator("input").check()
    sopts = pn.locator("label.es-row:has(input[data-kind=seiten])")
    snames = [o.inner_text() for o in sopts.all()]
    ok(f"Checklisten-Seiten: nur die Seite mit Checkliste ({snames})", len(snames) == 1 and "Einkaufszettel" in snames[0], snames)
    # 3060: Schalter "morgens aufraeumen" je eigener Seite - erst nach dem Haken bei der Seite bedienbar, Standard aus
    auf = pn.locator("input[data-kind=aufraeumen]")
    ok(f"Aufraeumen-Schalter: einer, aus und gesperrt, solange die Seite nicht freigegeben ist ({auf.count()})",
       auf.count() == 1 and not auf.is_checked() and auf.is_disabled())
    hinweis = pn.locator(".rds-sub").inner_text()
    ok("... Hinweis nennt 5 Uhr und die Ablage", "um 5 Uhr" in hinweis and "„Aus Einkaufszettel entfernt“" in hinweis, hinweis)
    sopts.locator("input").check()
    ok("... nach dem Haken bei der Seite bedienbar", auf.is_enabled() and not auf.is_checked())
    auf.check()
    balken_speichern(pg)
    e, *_ = einst(did1)
    ok(f"Freigaben gespeichert (Listen {e.get('listen')}, Seiten {e.get('seiten')}, aufraeumen {e.get('aufraeumen')})",
       sorted(e.get("listen") or []) == sorted([l_ein, l_fam]) and l_mem not in (e.get("listen") or []) and e.get("seiten") == [p_zettel]
       and e.get("aufraeumen") == [p_zettel], e)
    pn = pg.locator(".rds-panel-tab:not([hidden])")
    auf = pn.locator("input[data-kind=aufraeumen]")
    ok("... nach dem Speichern weiter eingeschaltet", auf.is_checked() and auf.is_enabled())
    # Name und Raum
    pn = reiter(pg, "Name & Raum")
    nm, rm = pg.locator(f"#hk-rd-{did1}-name"), pg.locator(f"#hk-rd-{did1}-raum")
    nm.fill("Küche unten")
    rm.fill("Wohnküche")
    balken_speichern(pg)
    pg.wait_for_function("() => document.querySelector('.hk-set-raumdisplay > h3').textContent === 'Küche unten'", timeout=8000)
    _, name, raum_, _ = einst(did1)
    ok(f"Name und Raum gespeichert, Titel aktualisiert ({name}, {raum_})", name == "Küche unten" and raum_ == "Wohnküche")
    nm.fill("")                                                  # 3056: leer = der Name folgt dem Raum
    balken_speichern(pg)
    pg.wait_for_function("() => document.querySelector('.hk-set-raumdisplay > h3').textContent === 'Wohnküche'", timeout=8000)
    ok("leerer Name: gespeichert als Raum", einst(did1)[1] == "Wohnküche" and einst(did1)[2] == "Wohnküche")
    ok("... Namensfeld bleibt leer (Platzhalter = Raum), Hinweis steht da",
       nm.input_value() == "" and nm.get_attribute("placeholder") == "Wohnküche"
       and "nur nötig bei mehreren displays im selben raum" in pn.inner_text().lower(),
       (nm.input_value(), nm.get_attribute("placeholder"), pn.inner_text()))
    rm.fill("")
    pg.locator(".rds-bar:not([hidden])").get_by_role("button", name="Speichern").click()
    pg.wait_for_selector(".rds-bar-err:not(:empty)", timeout=5000)
    ok("weder Raum noch Name: Meldung, nichts geaendert", "Bitte einen Raum angeben" in pg.locator(".rds-bar-err").inner_text() and einst(did1)[1] == "Wohnküche")
    rm.fill("Wohnküche")
    pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=5000)
    # Assistent & Sprache
    pn = reiter(pg, "Assistent")
    pre = f"#hk-rd-{did1}-"
    ww = pg.locator(pre + "wake")
    pg.locator(pre + "an").fill("Marin")
    bt = pn.inner_text()
    # 3188: Display ohne gemeldete Modelle (alte App): Freitext ohne Platzhalter "Hey <Name>", Hinweis zum Aktualisieren
    ok(f"3188 alte App: Freitext ohne Platzhalter, Hinweis 'meldet keine Aktivierungswörter' ({ww.get_attribute('placeholder')!r})",
       ww.evaluate("e => e.tagName") == "INPUT" and not ww.get_attribute("placeholder")
       and "Dieses Display meldet keine Aktivierungswörter (App aktualisieren). Es hört auf sein Standardwort." in bt
       and "Eigene Aktivierungswörter brauchen ein trainiertes Modell." in bt and "Hey Marin" not in bt
       and pn.locator("p.hk-hint.hk-rd-warn:visible").count() == 0, bt[:600])
    ton = pg.locator(pre + "ton")
    ton.fill("freundlich und kurz")
    # 3187: Zaehler "n / Grenze" (Grenze vom Server), Kostenhinweis, mehrzeilig, Absaetze bleiben im Feld
    zl = pn.locator(".hk-rd-zaehler")
    ok(f"3187 Tonfall: Zaehler '19 / 2000' und Kostenhinweis ({zl.inner_text()!r})",
       zl.inner_text().strip() == "19 / 2000" and "Ein langer Tonfall macht jede Anfrage etwas teurer." in pn.inner_text()
       and ton.get_attribute("maxlength") == "2000" and int(ton.get_attribute("rows")) >= 5)
    ton.fill("Zeile eins\n\nZeile zwei")
    ok(f"3187 Tonfall: Zaehler folgt der Eingabe, Umbrueche bleiben ({zl.inner_text()!r})",
       zl.inner_text().strip() == "22 / 2000" and ton.input_value() == "Zeile eins\n\nZeile zwei")
    ton.fill("freundlich und kurz")
    ww.fill("Hey Marin")
    pg.locator(pre + "sp").select_option("th")                           # Auswahl: speichert sofort
    ok("Sprache Thai speichert sofort", warte_db(did1, lambda e: e.get("sprache") == "th"), einst(did1)[0])
    fsw = pg.locator(pre + "folge")                                      # 3045: Folgemodus, Standard an
    ok("Folgemodus-Schalter: Standard an", fsw.is_checked())
    fsw.uncheck()
    rsw = pg.locator(pre + "ruhig")                                      # 3039: Schalter je Display, Standard aus
    ok("Bewegung-reduzieren-Schalter: Standard aus, Feld heisst Erscheinungsbild", not rsw.is_checked() and pn.get_by_label("Erscheinungsbild").count() == 1)
    rsw.check()
    hsw = pg.locator(pre + "hell")                                       # 3054: Standard aus, Felder erst sichtbar, wenn an
    ok("Helligkeit-Schalter: Standard aus, Felder verborgen", not hsw.is_checked() and not pg.locator(pre + "hell-min").is_visible())
    hsw.check()
    pg.locator(pre + "hell-min").fill("20")
    pg.locator(pre + "hell-von").fill("23:15")
    esel = pg.locator(pre + "erledigt")                                  # 3044 (Nachtrag): Dauer abgehakter Punkte, Standard 1 Stunde
    ok("Erledigt-Auswahl: Standard 1 Stunde", esel.input_value() == "60", esel.input_value())
    esel.select_option("120")
    bn = pg.locator(".rds-bar .es-savebar-t").inner_text()
    ok(f"Textfelder und Helligkeit sammeln sich im Speicherbalken ({bn})", "ungespeicherte" in bn and "Assistent" in bn and "Helligkeit" in bn and "Aktivierungswort" in bn, bn)
    if SHOTS:
        pn.screenshot(path=os.path.join(SHOTS, "raumdisplay-erledigt-einstellung.png"))
    balken_speichern(pg)
    ok("Folgemodus, Bewegung und Erledigt-Dauer sind schon vorher gespeichert", warte_db(did1, lambda e: e.get("folgemodus") is False and e.get("ruhig") is True and e.get("erledigt_min") == 120), einst(did1)[0])
    e, *_ = einst(did1)
    ok(f"Folgemodus aus gespeichert ({e.get('folgemodus')})", e.get("folgemodus") is False, e)
    ok(f"Bewegung reduzieren gespeichert ({e.get('ruhig')})", e.get("ruhig") is True, e)
    ok(f"Helligkeit gespeichert ({e.get('helligkeit')})",
       e.get("helligkeit") == {"an": True, "min": 20, "max": 100, "nacht_von": "23:15", "nacht_bis": "06:30"}, e)
    ok(f"Erledigt-Dauer 2 Stunden gespeichert ({e.get('erledigt_min')})", e.get("erledigt_min") == 120, e)
    ok(f"Assistent gespeichert (Name, Tonfall, Aktivierungswort, Sprache Thai) ({e})",
       e.get("assistent") == "Marin" and e.get("tonfall") == "freundlich und kurz" and e.get("wake_word") == "Hey Marin" and e.get("sprache") == "th"
       and sorted(e.get("listen") or []) == sorted([l_ein, l_fam]), e)
    wachwort_auswahl(pg, did1)
    design_per_sprache(pg, did1)
    # Spracherkennung ueber Saga (Reiter Assistent & Sprache, Karte Zuhoeren)
    open_settings(pg, "raumdisplay")
    uebersicht_warten(pg)
    display_oeffnen(pg, 0, "Assistent")
    pn = pg.locator(".rds-panel-tab:not([hidden])")
    sw = pn.locator(f"#hk-rd-{did1}-hoeren")
    t2 = pn.inner_text()
    ok("Schalter aus (Standard), grund_hinweis 'Diktat nur auf dem Gerät' und Knopf zu Einstellungen > Assistent",
       not sw.is_checked() and "Diktat nur auf dem Gerät" in t2 and "Einstellungen › Assistent öffnen" in t2, t2)
    sw.check()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    ask = pg.locator(".hk-ask").inner_text()
    ok("Einschalten fragt mit dem Hinweis nach (Audio verlaesst das Tablet)", "Audio verlässt dann das Tablet" in ask, ask)
    pg.locator(".hk-ask .btn:not(.btn-primary)").click()
    pg.wait_for_timeout(400)
    ok("Abbrechen: bleibt aus", not pg.locator(f"#hk-rd-{did1}-hoeren").is_checked() and einst(did1)[0].get("whisper_rueckfall") is not True)
    pg.locator(f"#hk-rd-{did1}-hoeren").check()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    pg.locator(".hk-ask .btn-primary").click()
    ok("Bestaetigen: an, Zustimmung gespeichert, andere Schluessel bleiben", warte_db(did1, lambda e: e.get("whisper_rueckfall") is True and e.get("assistent") == "Marin"
       and sorted(e.get("listen") or []) == sorted([l_ein, l_fam])), einst(did1)[0])
    shot(pg, "breit-zwischen")
    zur_uebersicht(pg)
    # Sperren / Entsperren (ein Klick in der Uebersicht)
    cards = pg.locator(".rds-dev-card")
    cards.first.get_by_role("button", name="Sperren", exact=True).click()
    pg.wait_for_function("() => document.querySelector('.rds-dev-card .rds-state').textContent === 'Gesperrt'", timeout=8000)
    ok("Sperren: Status Gesperrt, in der Datenbank", einst(did1)[3] is True)
    pg.locator(".rds-dev-card").first.get_by_role("button", name="Entsperren").click()
    pg.wait_for_function("() => document.querySelector('.rds-dev-card .rds-state').textContent === 'Aktiv'", timeout=8000)
    ok("Entsperren: wieder Aktiv", einst(did1)[3] is False)
    uebersicht_warten(pg)
    # Entkoppeln mit Rueckfrage
    cards = pg.locator(".rds-dev-card")
    cards.nth(1).get_by_role("button", name="Entkoppeln").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    ok("Entkoppeln fragt nach, mit Namen des Displays", "Flur" in pg.locator(".hk-ask").inner_text())
    pg.locator(".hk-ask .btn:not(.btn-destr)").click()
    pg.wait_for_timeout(400)
    ok("Abbrechen: Display bleibt", pg.locator(".rds-dev-card").count() == 2 and einst(did2) is not None)
    cards.nth(1).get_by_role("button", name="Entkoppeln").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    pg.locator(".hk-ask .btn-destr").click()
    pg.wait_for_function("() => document.querySelectorAll('.rds-dev-card').length === 1", timeout=8000)
    with connect() as c:
        n = c.execute("SELECT count(*) FROM raum_device WHERE id=?", (did2,)).fetchone()[0]
    ok("Bestaetigen: Display entkoppelt (Eintrag weg)", n == 0)
    ok("Koppeln-Knopf fuehrt zum vorhandenen Weg /raum/koppeln", pg.locator("a.btn-primary[href='/raum/koppeln']").count() == 1)
    # Weg zu Einstellungen > Assistent
    display_oeffnen(pg, 0, "Assistent")
    pg.get_by_role("button", name="Einstellungen › Assistent öffnen").click()
    pg.wait_for_function("() => document.activeElement && document.activeElement.id === 'hk-saga-dict'", timeout=8000)
    ok("grund_hinweis-Knopf: Einstellungen > Assistent offen, Fokus auf 'Diktat nur auf dem Gerät' (#hk-saga-dict)", True)
    # fuer die Bilder wieder den alten Stand herstellen: ein zweites Display, Freigaben und Aktivierungswort bleiben
    raum.anlegen(A, "Flur", "Obergeschoss", app_version="0.3.0")
    with connect() as c, c:
        c.execute("UPDATE raum_device SET last_seen=?, gesperrt=TRUE, sperrgrund='besitzer' WHERE uid=? AND name='Flur'", (time.time() - 86400 * 3, A))
    open_settings(pg, "raumdisplay")
    uebersicht_warten(pg)
    # 2963: Sprachassistent fuers Konto (unter "Gilt fuer alle Displays") - Verbrauch und eigener Schluessel (nur schreibbar), Loeschen mit Rueckfrage
    from saga import raum_konto
    pg.locator("#rds-disc-ki").click()
    ki = pg.locator("#rds-acc-ki")
    pg.wait_for_selector("#rds-acc-ki h5", timeout=8000)
    kt = ki.inner_text()
    ok("Sprachassistent: Verbrauch diesen Monat und eigener Schluessel, ohne Schluessel", "Verbrauch diesen Monat" in kt
       and "Eigener Anthropic-Schlüssel" in kt and "Kein eigener Schlüssel hinterlegt" in kt and ki.count() == 1, kt[:400])
    # 3076: einmaliger Praxis-Hinweis (eigener Workspace mit Ausgabelimit) mit "Verstanden", Quittung im Konto
    ok("Praxis-Hinweis sichtbar, solange nicht quittiert", "Tipp: Lege in der Anthropic-Konsole einen eigenen Workspace" in kt, kt[:400])
    ki.locator(".hk-rd-note").get_by_role("button", name="Verstanden").click()
    pg.wait_for_function("() => !document.querySelector('#rds-acc-ki').textContent.includes('Tipp: Lege in der Anthropic-Konsole')", timeout=8000)
    with connect() as c:
        q = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (A, raum_konto.KV_HINWEISE)).fetchone()
    ok("... 'Verstanden' blendet ihn aus und speichert die Quittung im Konto", q is not None and "praxis" in q[0], q)
    probe = "sk-ant-api03-browsertest-0123456789abcdef"
    pg.fill("#hk-rd-ki-key", probe)
    ki.get_by_role("button", name="Speichern").click()
    pg.wait_for_selector("#rds-acc-ki .hk-status.ok", timeout=8000)
    kt = ki.inner_text()
    ok("eigener Schluessel gespeichert: Feld leer, nur 'Hinterlegt am', Wert nirgends auf der Seite, keine Warnung",
       raum_konto.lesen(A)[:2] == ("ok", probe) and pg.input_value("#hk-rd-ki-key") == "" and "Hinterlegt am" in kt
       and probe not in pg.content() and probe[-4:] not in kt and ki.locator(".hk-rd-warn").count() == 0, kt[:300])
    # falscher Typ (400) prueft raumdisplay_kontingent.py ueber die API - hier wuerde er als Konsolenfehler zaehlen
    probe2 = "sk-ant-api09-browsertest-0123456789abcdef"
    pg.fill("#hk-rd-ki-key", probe2)
    ki.get_by_role("button", name="Speichern").click()
    pg.wait_for_selector("#rds-acc-ki .hk-status.ok", timeout=8000)
    kt = ki.inner_text()
    ok("unbekanntes Praefix: gespeichert, Warnung sichtbar, Wert nirgends auf der Seite",
       raum_konto.lesen(A)[:2] == ("ok", probe2) and "nicht die übliche Form" in kt and probe2 not in pg.content(), kt[:400])
    open_settings(pg, "raumdisplay")
    uebersicht_warten(pg)
    pg.locator("#rds-disc-ki").click()
    ki = pg.locator("#rds-acc-ki")
    pg.wait_for_function("() => { const k = document.querySelector('#rds-acc-ki'); return k && k.textContent.includes('Hinterlegt am'); }", timeout=8000)
    kt = ki.inner_text()
    ok("nach dem Neuladen: kein Praxis-Hinweis mehr, keine Warnung", "Tipp: Lege in der Anthropic-Konsole" not in kt
       and "nicht die übliche Form" not in kt, kt[:400])
    ki.get_by_role("button", name="Schlüssel löschen").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    pg.locator(".hk-ask .btn-destr").click()
    pg.wait_for_function("() => document.querySelector('#rds-acc-ki').textContent.includes('Kein eigener Schlüssel hinterlegt')", timeout=8000)
    ok("Loeschen mit Rueckfrage: Schluessel weg", raum_konto.lesen(A)[0] == "keiner")
    # 3079: Zahlen und Datum in der Saga-Sprache (de), auch wenn der Browser Englisch (en-US) meldet: "60.277", nicht "60,277"
    from saga import ai_units
    with connect() as c, c:
        c.execute("DELETE FROM ai_units WHERE uid=? AND pool=? AND day=?", (A, raum_konto.POOL, ai_units.today()))
        c.execute("INSERT INTO ai_units (uid, day, pool, units, real_in, real_out) VALUES (?, ?, ?, 3, 50000, 10277)",
                  (A, ai_units.today(), raum_konto.POOL))
    from saga import i18n
    ctx2 = pg.context.browser.new_context(locale="en-US", viewport={"width": 1300, "height": 900})
    ctx2.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}, {"name": i18n.COOKIE, "value": "de", "url": BASE}])
    p2 = ctx2.new_page()
    open_settings(p2, "raumdisplay")
    p2.wait_for_selector("#rds-disc-ki", timeout=8000)
    p2.locator("#rds-disc-ki").click()
    p2.wait_for_selector("#rds-acc-ki h5", timeout=8000)
    kt2 = p2.locator("#rds-acc-ki").inner_text()
    ctx2.close()
    ok("Verbrauch in Saga-Sprache: 60.277 Tokens bei Browser en-US", "60.277" in kt2 and "60,277" not in kt2, kt2[:300])


def sprich(tok, text):
    """Wie das Display: POST /api/raum/v1/sprache (3236: Design per Sprache, Schnellweg ohne KI)."""
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=30)
    c.request("POST", "/api/raum/v1/sprache", body=json.dumps({"text": text, "sprache": "de"}),
              headers={"Host": HOST, "Authorization": "Bearer " + tok, "Content-Type": "application/json", "X-Saga": "1"})
    r = c.getresponse(); data = r.read(); c.close()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, {}


def design_per_sprache(pg, did1):
    """3236: Design per Sprache gesetzt -> die Einstellungsseite zeigt es (Feld Erscheinungsbild); "Nimm wieder das alte Design"
    -> das vorherige. SHOTS: je Design ein Bild des Feldes (raumdisplay-design-<id>.png)."""
    namen = {"hell": "Hell", "dunkel": "Dunkel", "saga": "Saga", "sayuri": "Sayuri", "pergament": "Pergament"}

    def feld():
        open_settings(pg, "raumdisplay")
        uebersicht_warten(pg)
        display_oeffnen(pg, 0, "Assistent")
        sel = pg.locator(f"#hk-rd-{did1}-theme")
        sel.wait_for(timeout=8000)
        return sel
    falsch = []
    for th, name in namen.items():
        st, d = sprich(TOK1, f"Aktiviere das Design {name}")
        sel = feld()
        if not (st == 200 and d.get("sagen") in (f"Design {name} ist an.", f"Design {name} ist schon an.") and sel.input_value() == th):
            falsch.append((th, st, d.get("sagen"), sel.input_value()))
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True)
            sel.locator("xpath=ancestor::label[1]").screenshot(path=os.path.join(SHOTS, f"raumdisplay-design-{th}.png"))
    ok(f"3236 'Aktiviere das Design X' fuer alle fuenf: Einstellungsseite zeigt danach X ({falsch})", not falsch, falsch)
    st, d = sprich(TOK1, "Nimm wieder das alte Design")
    sel = feld()
    e, *_ = einst(did1)
    ok(f"3236 'Nimm wieder das alte Design' -> Sayuri, Einstellungsseite zeigt es ({st}, {d.get('sagen')}, {sel.input_value()})",
       st == 200 and d.get("sagen") == "Design Sayuri ist an." and sel.input_value() == "sayuri" and e.get("theme_vorher") == "pergament", (d, e))
    pg.locator(f"#hk-rd-{did1}-an").fill("Marin2")                   # Speichern anderer Felder laesst Design und Vorher stehen
    balken_speichern(pg)
    e, *_ = einst(did1)
    ok(f"3236 Speichern auf der Einstellungsseite laesst Design und Vorher stehen ({e.get('theme')}, {e.get('theme_vorher')})",
       e.get("theme") == "sayuri" and e.get("theme_vorher") == "pergament" and e.get("assistent") == "Marin2", e)
    pg.locator(f"#hk-rd-{did1}-an").fill("Marin")
    balken_speichern(pg)


def wachwort_auswahl(pg, did1):
    """3188: meldet das Display Modelle (hallo), steht statt Freitext eine Auswahl da; das gespeicherte "Hey Marin" hat kein
    Modell -> bleibt waehlbar, Warnung "es hoert auf Hey Jarvis"; Auswahl eines Modells speichert die Kennung (sofort)."""
    st = hallo(TOK1, {"app_version": "0.3.2", "wachwoerter": [{"id": "hey_jarvis", "name": "Hey Jarvis"}], "wachwort": "hey_jarvis"})
    open_settings(pg, "raumdisplay")
    uebersicht_warten(pg)
    display_oeffnen(pg, 0, "Assistent")
    pn = pg.locator(".rds-panel-tab:not([hidden])")
    sel = pg.locator(f"#hk-rd-{did1}-wake")
    sel.wait_for(timeout=8000)
    opts = sel.evaluate("e => [...e.options].map(o => [o.value, o.textContent])")
    warn = pn.locator("p.hk-hint.hk-rd-warn")
    bt = pn.inner_text()
    ok(f"3188 Modelle gemeldet ({st}): Auswahl Standard / Hey Jarvis / gespeichertes Wort ohne Modell ({opts}, {sel.input_value()!r})",
       st == 200 and sel.evaluate("e => e.tagName") == "SELECT"
       and opts == [["", "Standard des Displays"], ["hey_jarvis", "Hey Jarvis"], ["Hey Marin", "Hey Marin (kein Modell)"]]
       and sel.input_value() == "Hey Marin", opts)
    ok(f"3188 Warnung statt still: '{warn.inner_text() if warn.count() else ''}'",
       warn.count() == 1 and warn.is_visible() and warn.inner_text() == "„Hey Marin“ gibt es auf diesem Display nicht – es hört auf „Hey Jarvis“."
       and "meldet keine Aktivierungswörter" not in bt and "Eigene Aktivierungswörter brauchen ein trainiertes Modell." in bt, bt[:600])
    row = sel.locator("xpath=ancestor::label[1]")
    if SHOTS:
        row.screenshot(path=os.path.join(SHOTS, "raumdisplay-wachwort-warnung.png"))
    sel.select_option("hey_jarvis")
    ok("3188 Modell gewaehlt: Warnung weg, sofort gespeichert (Kennung)", not warn.is_visible()
       and warte_db(did1, lambda e: e.get("wake_word") == "hey_jarvis"), einst(did1)[0])
    if SHOTS:
        row.screenshot(path=os.path.join(SHOTS, "raumdisplay-wachwort-auswahl.png"))
    e, *_ = einst(did1)
    ok(f"3188 gespeichert als Kennung, Rest unveraendert ({e.get('wake_word')!r})", e.get("wake_word") == "hey_jarvis"
       and e.get("assistent") == "Marin" and e.get("sprache") == "th" and e.get("wach", {}).get("aktiv") == "hey_jarvis", e)
    open_settings(pg, "raumdisplay")
    uebersicht_warten(pg)
    display_oeffnen(pg, 0, "Assistent")
    sel = pg.locator(f"#hk-rd-{did1}-wake")
    sel.wait_for(timeout=8000)
    opts = sel.evaluate("e => [...e.options].map(o => o.value)")
    ok(f"3188 nach dem Neuladen: Hey Jarvis gewaehlt, kein Eintrag ohne Modell, keine Warnung ({opts})",
       sel.input_value() == "hey_jarvis" and opts == ["", "hey_jarvis"] and not pg.locator("p.hk-hint.hk-rd-warn").first.is_visible(), opts)
    # "Standard des Displays" ist die Voreinstellung: Auswahl speichert leer, danach steht sie wieder dort (wie bei einem neuen Display)
    sel.select_option("")
    warte_db(did1, lambda e: not e.get("wake_word"))
    e, *_ = einst(did1)
    open_settings(pg, "raumdisplay")
    uebersicht_warten(pg)
    display_oeffnen(pg, 0, "Assistent")
    sel = pg.locator(f"#hk-rd-{did1}-wake")
    sel.wait_for(timeout=8000)
    ok(f"3188 Standard des Displays ist die Voreinstellung: leer gespeichert, nach dem Neuladen gewaehlt, keine Warnung ({e.get('wake_word')!r}, {sel.input_value()!r})",
       not e.get("wake_word") and sel.input_value() == "" and sel.evaluate("e => e.options[e.selectedIndex].textContent") == "Standard des Displays"
       and not pg.locator("p.hk-hint.hk-rd-warn").first.is_visible(), e)


def szene_schmal(pg):
    ok("schmal: Bereich Raumdisplays offen", pg.locator(".hk-set-raumdisplay:not([hidden])").count() == 1)
    ov = pg.evaluate("() => { const d = document.querySelector('.hk-dialog-set .hk-dlg-body'); return { sw: d.scrollWidth, cw: d.clientWidth, doc: document.documentElement.scrollWidth, vw: innerWidth }; }")
    ok(f"schmal: kein waagerechtes Scrollen ({ov})", ov["sw"] <= ov["cw"] + 1 and ov["doc"] <= ov["vw"] + 1, ov)
    small = pg.evaluate("""() => [...document.querySelectorAll('.hk-set-raumdisplay .rds-act .btn, .hk-set-raumdisplay .rds-disc')]
        .map(e => [e.textContent.trim().slice(0, 20), Math.round(e.getBoundingClientRect().height)]).filter(x => x[1] < 40)""")
    ok(f"schmal: Knoepfe und Zeilen der Uebersicht mindestens 40 px hoch ({small})", not small, small)
    display_oeffnen(pg, 0, "Assistent")
    pg.wait_for_selector(".rds-panel-tab:not([hidden]) input[type=text]", timeout=8000)
    ov = pg.evaluate("() => { const d = document.querySelector('.hk-dialog-set .hk-dlg-body'); return d.scrollWidth <= d.clientWidth + 1; }")
    ok("schmal: auch auf der Display-Seite (Assistent & Sprache) kein waagerechtes Scrollen", ov)
    zur_uebersicht(pg)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        print("\nBROWSER-RAUMDISPLAY FEHLER")
        sys.exit(1)
