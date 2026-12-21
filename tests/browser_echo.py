"""Browser: Echo-Dots in Einstellungen > Raumdisplays (Bugs-DB 3255, static/echo.js + static/raumdisplay.js) gegen die
Attrappe tests/fakeechomuse.py (startet diese Reihe im Prozess, Loopback).

- Abschnitt "Echo-Dots" mit dem wartenden Dot (Seriennummer, Firmware), Freigeben fragt mit dem Hinweis zur Aufnahme nach;
  danach steht der Echo als Karte da (Geraet Echo-Dot, Knopf Entfernen, kein Layout-Block).
- Block "Echo": Seriennummer, "Wo bist du?" gesperrt (2.27), Einstellungen laden; Lautstaerke speichern -> beim Controller.
- Block "Assistent" ohne Bildschirm-Felder (Erscheinungsbild, Aktivierungswort des Displays).
- Name und Raum -> Label beim Controller. Entfernen mit Rueckfrage -> beim Controller wieder wartend.
- 3274: Dot beim Controller schon freigegeben -> "Übernehmen" mit Raum aus dem Label; Sendspin einschalten und speichern ->
  der Token-Knopf erscheint OHNE Neuladen, das Token kommt (und erst nach dem Speichern, vorher ein Hinweis).
- Echo-UI-Nachbesserung: Anleitung in 3 Schritten, Wartende mit Seit-wann/Firmware, Freigeben-Dialog nennt Konto und Raum;
  Bloecke ohne Display-Texte (Stimme und Spracherkennung beim Echo nicht schaltbar, mit Begruendung; Sperren erklaert);
  beim Controller geloescht -> "wartet auf Freigabe" + "Erneut freigeben" (Raumgeraet und Einstellungen bleiben, anderes Konto
  sieht ihn nicht als wartend); Controller nicht erreichbar -> ein Banner oben, keine "geloescht"-Aussage.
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
B = "ebw-b"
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


def hreq(m, pfad, uid, body=None):
    """HTTP gegen Saga als Konto uid (Sitzung + X-Saga) -> (status, json)"""
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=30)
    h = {"Host": HOST, "Cookie": "saga=" + ck(uid), "X-Saga": "1", "Accept-Language": "de"}
    raw = None
    if body is not None:
        h["Content-Type"] = "application/json"; raw = json.dumps(body)
    c.request(m, pfad, body=raw, headers=h)
    r = c.getresponse(); data = r.read(); c.close()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data.decode("utf-8", "replace")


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
    for u in (A, B):
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "echo_geraet", "echo_timer", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'ebw-%'")


# --- Hilfen fuer die neue Oberflaeche (3682): Karte in der Uebersicht, Display-Seite mit Reitern, Speicherbalken ----------------
def karte_von(pg, name):
    return pg.locator(f".rds-dev-card[aria-label='{name}']")


def reiter(pg, name):
    pg.locator(".rds-tab", has_text=re.compile("^" + re.escape(name) + "$")).click()
    pg.wait_for_function("""() => { const p = document.querySelector('.rds-panel-tab:not([hidden])');
        return !!p && !!p.querySelector('.es-card') && !p.textContent.includes('Lädt'); }""", timeout=15000)
    return pg.locator(".rds-panel-tab:not([hidden])")


def display(pg, name, tab):
    """Unteransicht des Geraets ueber 'Einrichten', dann der Reiter; liefert das Feld des Reiters."""
    karte_von(pg, name).get_by_role("button", name="Einrichten").click()
    pg.wait_for_selector(".rds-crumb", timeout=10000)
    return reiter(pg, tab)


def balken_speichern(pg):
    pg.locator(".rds-bar:not([hidden])").get_by_role("button", name="Speichern").click()
    pg.wait_for_function("() => document.querySelector('.rds-bar').hidden", timeout=10000)


def szene(pg):
    sec = pg.locator(".hk-rd-echo")
    ok("Abschnitt Echo-Dots mit Ueberschrift", "Echo-Dots" in sec.locator("h4").first.inner_text())
    st = sec.locator(".hk-rd-echo-steps").inner_text()
    ok(f"Anleitung in 3 Schritten ({st[:80]!r})", sec.locator(".hk-rd-echo-steps li").count() == 3 and "EchoMuse-Controller" in st and "Aktivierungswort" in st, st)
    karte = sec.locator(".hk-rd-card").first
    t = karte.inner_text()
    ok(f"wartender Dot: Seriennummer, Firmware, wartet auf Freigabe ({t[:200]!r})", D1 in t and "v2.19.0" in t and "wartet auf Freigabe" in t, t)
    ok("wartender Dot: Titel mit Kurz-Seriennummer, 'Wartet seit'", "Neuer Echo G0…0001" in t and "Wartet seit" in t, t)
    karte.locator("input").first.fill("Küche")
    karte.get_by_role("button", name="Freigeben").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    frage = pg.locator(".hk-ask").inner_text()
    ok("Freigeben fragt nach, mit Hinweis zur Aufnahme", "Aufnahme" in frage and "Kontingent" in frage, frage)
    ok(f"Freigeben-Dialog nennt Konto und Raum ({frage[:120]!r})", "Test Person A" in frage and "Raum „Küche“" in frage and "G0…0001" in frage, frage)
    pg.locator(".hk-ask .btn-primary").click()
    pg.wait_for_selector(".rds-dev-card[aria-label='Küche']", timeout=10000)
    r = pg_rows("SELECT id, art FROM raum_device WHERE uid=?", (A,))
    ok(f"Saga: Raumgeraet art echo ({r})", len(r) == 1 and r[0][1] == "echo", r)
    ok("Controller: freigegeben mit Label Küche", fdev().get("approved") is True and fdev().get("label") == "Küche", fdev())
    did = r[0][0]
    c = karte_von(pg, "Küche")
    meta = c.locator(".rds-meta").first.inner_text()
    ok(f"Karte: Geraet Echo-Dot, Knopf Entfernen ({meta!r})", "Echo-Dot" in meta and c.get_by_role("button", name="Entfernen").count() == 1, meta)
    display(pg, "Küche", "Freigaben")
    tabs = pg.locator(".rds-tab").all_inner_texts()
    ok(f"Reiter: Freigaben, Assistent & Sprache, Echo, Name & Raum - kein Layout ({tabs})",
       tabs == ["Freigaben", "Assistent & Sprache", "Echo", "Name & Raum"], tabs)
    # Reiter Echo
    blk = reiter(pg, "Echo")
    blk.locator(".hk-rd-echo-cfg h5").wait_for(timeout=10000)
    bt = blk.inner_text()
    wo = blk.get_by_role("button", name="Wo bist du?")
    ok(f"Reiter Echo: Seriennummer, 'Wo bist du?' gesperrt mit Grund ({wo.get_attribute('title')})", D1 in bt and wo.is_disabled()
       and "2.28" in (wo.get_attribute("title") or ""), bt[:300])
    ok("Reiter Echo: Grund fuer 'Wo bist du?' auch als sichtbarer Text, Schwelle erklaert",
       blk.locator("p.hk-hint", has_text="Kommt mit EchoMuse 2.28").count() == 1 and "ohne Einheit" in bt, bt[-500:])
    rng = blk.locator("input[type=range]").first
    rng.evaluate("e => { e.value = '40'; e.dispatchEvent(new Event('input', {bubbles: true})); }")
    blk.locator(".hk-rd-echo-cfg").get_by_role("button", name="Speichern").click()
    blk.locator(".hk-rd-echo-cfg .hk-status.ok").wait_for(timeout=10000)
    ok("Lautstaerke 40 beim Controller", fdev().get("config", {}).get("startupVolume") == 40, fdev().get("config"))
    # Assistent ohne Bildschirm-Felder
    asb = reiter(pg, "Assistent & Sprache")
    asb.locator(f"#hk-rd-{did}-ton").wait_for(timeout=10000)
    at = asb.inner_text()
    ok("Assistent: Name/Tonfall/Sprache, ohne Erscheinungsbild und Display-Aktivierungswort",
       "Tonfall" in at and "Sprache" in at and "Erscheinungsbild" not in at and "Hey Saga" not in at, at[:400])
    # Name und Raum (Textfeld: sammelt sich im Speicherbalken)
    reiter(pg, "Name & Raum")
    pg.locator(f"#hk-rd-{did}-raum").fill("Wohnzimmer")
    balken_speichern(pg)
    ok("Raum Wohnzimmer -> Label beim Controller", fdev().get("label") == "Wohnzimmer", fdev().get("label"))
    # Entfernen (Knopf im Kopf der Display-Seite)
    kopf = pg.locator(".rds-head")
    kopf.get_by_role("button", name="Entfernen").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    ok("Entfernen fragt nach, mit Namen", "Wohnzimmer" in pg.locator(".hk-ask").inner_text())
    pg.locator(".hk-ask .btn:not(.btn-destr)").click()
    pg.wait_for_timeout(400)
    ok("Abbrechen: Echo bleibt (Saga und Controller)", pg_rows("SELECT 1 FROM raum_device WHERE uid=?", (A,))
       and fdev().get("approved") is True)
    kopf.get_by_role("button", name="Entfernen").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    pg.locator(".hk-ask .btn-destr").click()
    pg.wait_for_selector(".rds-crumb", state="detached", timeout=10000)
    ok("entfernt: zurueck in der Uebersicht, kein Raumgeraet, beim Controller nicht mehr freigegeben",
       karte_von(pg, "Wohnzimmer").count() == 0 and not pg_rows("SELECT 1 FROM raum_device WHERE uid=?", (A,)) and fdev().get("approved") is False, fdev())


def szene_sendspin(pg):
    """3274: Uebernehmen eines beim Controller freigegebenen Dots, dann Sendspin an -> Token ohne Neuladen."""
    fake("/_fake/geraet", {"device_id": D2, "connected": True, "sendspin": True, "approved": True, "label": "Arbeitszimmer"})
    time.sleep(1.0)
    open_settings(pg)
    w = pg.locator(".hk-rd-echo .hk-rd-card").filter(has_text=D2)
    w.wait_for(timeout=10000)
    wt = w.inner_text()
    ok(f"freigegebener Dot: Uebernehmen, Raum aus dem Label ({wt[:160]!r})", "noch keinem Saga-Konto zugeordnet" in wt
       and w.locator("input").first.input_value() == "Arbeitszimmer" and w.get_by_role("button", name="Übernehmen").count() == 1, wt)
    w.get_by_role("button", name="Übernehmen").click()
    pg.wait_for_selector(".hk-ask", timeout=5000)
    pg.locator(".hk-ask .btn-primary").click()
    pg.wait_for_selector(".rds-dev-card[aria-label='Arbeitszimmer']", timeout=10000)
    blk = display(pg, "Arbeitszimmer", "Echo")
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
    blk = display(pg, "Arbeitszimmer", "Echo")
    blk.locator(".hk-rd-echo-cfg h5").wait_for(timeout=10000)
    ok("nach Neuladen: genau ein Token-Knopf (beim Schalter)", blk.get_by_role("button", name="Sendspin-Token anzeigen").count() == 1)


def echo_did():
    return pg_rows("SELECT id FROM raum_device WHERE uid=? AND art='echo' ORDER BY id DESC LIMIT 1", (A,))[0][0]


def szene_blocke(pg):
    """Echo (D2, Arbeitszimmer): Reiter ohne Display-Texte, nichts Wirkungsloses schaltbar."""
    open_settings(pg)
    did = echo_did()
    asb = display(pg, "Arbeitszimmer", "Freigaben")
    kt = pg.locator(".rds-lock-hint").inner_text()
    ok("Sperren erklaert (Echo antwortet nicht mehr)", "beantwortet dann keine Fragen mehr" in kt, kt)
    fb = pg.locator(".rds-panel-tab:not([hidden])")
    fb.locator("h4").first.wait_for(timeout=10000)
    ft = fb.inner_text()
    ok("Freigaben: Echo-Texte, kein 'Display'", "Der Echo" in ft and "Display" not in ft, ft[:300])
    ha = fb.locator(".es-card", has=pg.locator("h4", has_text=re.compile("^Zuhause$")))
    htx = ha.inner_text()
    ok("Home Assistant: keine Anzeigen, kein 'Display'", "Display" not in htx and "Anzeigen" not in htx, htx[:300])
    fh = ha.locator(".es-card-fh").inner_text()       # 3788: Fusszeile der Karte "Zuhause" mit Echo-Text
    ok("Zuhause: Fusszeile mit Echo-Text", fh.strip() == "Der Echo kennt nur Geräte, die du hier freigibst. Fenster, Tore und Türen kann er erst steuern, wenn du es ausdrücklich erlaubst.", fh)
    # Reiter Assistent & Sprache: Stimme und Spracherkennung
    asb = reiter(pg, "Assistent & Sprache")
    sel = pg.locator(f"#hk-rd-{did}-st-an")
    sel.wait_for(timeout=10000)
    st = asb.locator(".es-card", has=pg.locator("h4", has_text=re.compile("^Stimme$")))
    t = st.inner_text()
    opts = sel.locator("option").evaluate_all("os => os.map(o => o.value)")
    ok(f"Stimme (4151): Auswahl ElevenLabs oder eigene Stimme, ohne 'lokal', kein 'lokale Stimme' ({opts}, {t[:100]!r})",
       sel.is_enabled() and opts == ["elevenlabs", "server"] and sel.input_value() == "elevenlabs"
       and "Hinweiston" in t and "lokale Stimme" not in t, (opts, t))
    hs = pg.locator(f"#hk-rd-{did}-hoeren")
    ho = asb.locator(".es-card", has=hs)
    ht = ho.inner_text()
    ok(f"Spracherkennung: Schalter an und gesperrt, Echo-Text statt 'Tablet' ({ht[:90]!r})", hs.is_checked() and hs.is_disabled()
       and "Tablet" not in ht and "versteht ein Echo nichts" in ht, ht)
    at = asb.locator(".es-card", has=pg.locator("h4", has_text=re.compile("^Assistent$"))).inner_text() + ht
    ok("Assistent: Echo-Text beim Leiserstellen, kein 'Display', kein 'Tablet'", "Hört der Echo zu" in at and "Display" not in at and "Tablet" not in at, at[-400:])
    nb = reiter(pg, "Name & Raum")
    ok("Name und Raum: 'Geraeten' statt 'Displays'", "mehreren Geräten" in nb.inner_text() and "Displays" not in nb.inner_text(), nb.inner_text())
    # Pruefer: gespeicherte (ausgeblendete) Anzeigen bleiben beim Speichern der HA-Freigaben erhalten
    anz = [{"id": "z1", "name": "Temperatur", "entity_id": "sensor.ebw_temp", "device_class": ""}]
    akt = [{"id": "a1", "name": "Lampe", "entity_id": "light.ebw", "dienste": ["light.turn_on"]}]
    with connect() as cx, cx:
        cx.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?",
                   (json.dumps({"ha_anzeigen": anz, "ha_aktionen": akt}), did))
    open_settings(pg)
    display(pg, "Arbeitszimmer", "Freigaben")
    pg.locator(".rds-ha").first.get_by_role("button", name="Bearbeiten").click()
    pg.locator(f"#hk-rd-ha-{did}-a0").fill("Lampe 2")
    balken_speichern(pg)
    e = pg_rows("SELECT einstellungen FROM raum_device WHERE id=?", (did,))[0][0]
    ok("Home Assistant speichern: ausgeblendete Anzeigen bleiben erhalten", e.get("ha_anzeigen") == anz and e.get("ha_aktionen", [{}])[0].get("name") == "Lampe 2", (e.get("ha_anzeigen"), e.get("ha_aktionen")))
    # Schluessel und Voice-ID (ElevenLabs) gelten fuers Konto: nur einmal, unter "Gilt fuer alle Displays", bedienbar
    pg.locator(".rds-crumb-b").click()
    pg.wait_for_selector("#rds-disc-stimme", timeout=10000)
    pg.locator("#rds-disc-stimme").click()
    pg.locator("#hk-rd-st-key").wait_for(timeout=10000)
    ok("Stimme (Konto): Schluessel und Voice-ID bleiben bedienbar", pg.locator("#hk-rd-st-key").is_enabled() and pg.locator("#hk-rd-st-voice").is_enabled())
    # Server: Geraete-Stimme und Ausschalten der Spracherkennung beim Echo abgelehnt (nie still ins Leere)
    s1, d1 = hreq("PUT", f"/api/settings/raum/{did}/stimme", A, {"stimme": "lokal"})
    s2, d2 = hreq("PUT", f"/api/settings/raum/{did}/hoeren", A, {"an": False})
    ok(f"Server lehnt Geraete-Stimme und Spracherkennung-aus beim Echo ab ({s1}/{s2})",
       s1 == 409 and d1.get("code") == "raum_echo_stimme" and s2 == 409 and d2.get("code") == "raum_echo_hoeren", (d1, d2))
    e = pg_rows("SELECT einstellungen FROM raum_device WHERE id=?", (did,))[0][0]
    ok("Einstellungen unveraendert (Stimme nicht gesetzt, Spracherkennung an)", "stimme" not in e and e.get("whisper_rueckfall") is True, e)


def szene_zurueck(pg):
    """Dot beim Controller geloescht (kommt wartend zurueck), in Saga noch zugeordnet -> Erneut freigeben."""
    did = echo_did()
    vorher = pg_rows("SELECT einstellungen FROM raum_device WHERE id=?", (did,))[0][0]
    echo.anfrage("DELETE", echo.geraete_pfad(D2))                       # beim Controller geloescht, der Dot waehlt neu
    time.sleep(6)
    open_settings(pg)
    blk = display(pg, "Arbeitszimmer", "Echo")
    blk.get_by_role("button", name="Erneut freigeben").wait_for(timeout=10000)
    t = blk.inner_text()
    ok(f"Karte: 'wartet auf Freigabe (dort geloescht oder zurueckgesetzt)', kein Widerspruch ({t[:140]!r})",
       "wartet auf Freigabe (dort gelöscht oder zurückgesetzt)" in t and "Keine Verbindung" not in t and "Echo-Einstellungen" not in t, t)
    # anderes Konto: der zugeordnete, dort wartende Dot steht NICHT in seiner Wartend-Liste
    s_, u = hreq("GET", "/api/settings/echo", B)
    ok(f"anderes Konto: zugeordneter Dot nicht in der Wartend-Liste ({[w['controller_id'] for w in u.get('wartend', [])]})",
       s_ == 200 and D2 not in [w["controller_id"] for w in u.get("wartend", [])] and u.get("geraete") == [], u)
    sf, _ = hreq("POST", f"/api/settings/echo/{did}/freigeben", B)
    ok(f"anderes Konto: Erneut freigeben -> 404 ({sf})", sf == 404)
    blk.get_by_role("button", name="Erneut freigeben").click()
    blk.get_by_text("Echo-Einstellungen").wait_for(timeout=10000)
    roh = fake("/_fake/zustand")["roh"].get(D2) or {}
    ok("Controller: wieder freigegeben mit bisherigem Namen", roh.get("approved") is True and roh.get("label") == "Arbeitszimmer", roh.get("label"))
    nachher = pg_rows("SELECT einstellungen FROM raum_device WHERE id=?", (did,))[0][0]
    ok("Saga: Raumgeraet und Einstellungen unveraendert, eine Zuordnung",
       nachher == vorher and len(pg_rows("SELECT 1 FROM echo_geraet WHERE controller_id=?", (D2,))) == 1, (vorher, nachher))
    t2 = blk.inner_text()
    ok("Karte danach: online, Einstellungen da, kein Erneut-Knopf", "online" in t2 and blk.get_by_role("button", name="Erneut freigeben").count() == 0, t2[:200])
    s3, d3 = hreq("POST", f"/api/settings/echo/{did}/freigeben", A)
    ok(f"Erneut freigeben bei schon freigegebenem Dot ist harmlos ({s3})", s3 == 200 and d3.get("ok") is True, d3)


def szene_ausfall(pg):
    """Controller nicht erreichbar: ein Banner oben, keine 'geloescht'-Aussage, nichts doppelt."""
    echo.admin_speichern("http://127.0.0.1:9", "saga", F.PASSWORT)
    time.sleep(6.5)
    open_settings(pg)
    pg.wait_for_timeout(500)
    box = pg.locator(".hk-set-raumdisplay .hk-rd").first
    ban = box.locator(".hk-rd-echo-banner")
    bt = ban.inner_text() if ban.count() else ""
    ok(f"Banner oben: Controller nicht erreichbar, genau einmal ({bt[:100]!r})", ban.count() == 1 and bt.count("nicht erreichbar") == 1, bt)
    erste = box.locator(".hk-rd-echo-banner, .rds-dev-card").first.get_attribute("class") or ""
    ok("Banner steht vor der ersten Karte", "banner" in erste, erste)
    sec = pg.locator(".hk-rd-echo").inner_text()
    ok("Abschnitt: kein 'Kein Echo wartet'", "Kein Echo wartet" not in sec and "lässt sich gerade nicht sagen" in sec, sec)
    blk = display(pg, "Arbeitszimmer", "Echo")
    blk.get_by_text("nicht erreichbar – Stand unbekannt").wait_for(timeout=10000)
    t = blk.inner_text()
    ok("Karte: 'nicht erreichbar', nicht 'geloescht', keine Einstellungen", "gelöscht" not in t and "Echo-Einstellungen" not in t and "Keine Verbindung" not in t, t)
    echo.admin_speichern(FURL, "saga", F.PASSWORT)
    time.sleep(6.5)


def main():
    prev = auth.settings(fresh=True)
    pv = {k: dict(prev.get(k) or {}) for k in ("raum", "echo", "ai")}
    pv_hosts = prev.get("echo_hosts") or ""
    cleanup()
    F.starten(F.PORT, F.ESP)
    fake("/_fake/reset", {})
    fake("/_fake/geraet", {"device_id": D1, "connected": True, "sendspin": False})
    auth.save_setting("ai", {"enabled": True, "provider": "openai", "url": "http://127.0.0.1:9/v1", "model": "fake-plan", "api_key": "",
                             "groups": [], "timeout": 10, "quota": 0, "context": 8000, "history": False,
                             "pinned": ["127.0.0.1"], "chat": False, "web": False, "caps": {}})
    auth.save_setting("raum", dict(auth.DEFAULTS["raum"], enabled=True, groups=[], api_key=""))
    auth.save_setting("echo_hosts", ", ".join(h for h in (pv_hosts, f"127.0.0.1:{F.PORT}", "127.0.0.1:9") if h))   # eigene Controller-Freigabe (:9 = Ausfall-Szene)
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
            auth.create_user(B, "Echo-Web-123", "Test Person B")
            szene_blocke(pg)
            szene_zurueck(pg)
            szene_ausfall(pg)
            ctx.close()
            ctx = b.new_context(locale="de-DE", viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
                                color_scheme="dark")
            ctx.add_cookies([{"name": "saga", "value": ck(A), "url": BASE}])
            pg = ctx.new_page()
            pg.on("pageerror", lambda e: errs.append(str(e)))
            open_settings(pg)
            pg.wait_for_selector(".rds-dev-card", timeout=10000)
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
        auth.save_setting("echo_hosts", pv_hosts)
    print(f"\nBROWSER-ECHO {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)


if __name__ == "__main__":
    main()
