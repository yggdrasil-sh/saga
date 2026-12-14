"""Browser: Raumdisplay fuer Anrufe bestaetigen (Ticket 3490, Stufe 1 Paket 2; templates/raum_anruf.html, static/raum_anruf.js).

Eine Display-Attrappe (Python: Schluessel, Geheimnis s, Anmeldung mit sgr_-Token wie das echte Display) und ein Besitzer im
Playwright-Chromium (Sitzung per Cookie; Chat-Schluessel des Browsers in IndexedDB "saga-chat", Eintrag keys:<Konto>, wie static/chat.js).
Geprueft:
- Ende zu Ende: Seite /raum/anruf?d=<bid>#s=<s> zeigt Name, Raum, Pruefsumme; "Fuer Anrufe bestaetigen" -> Erfolgstext; die Attrappe holt ab,
  prueft MAC (mit s) und Zertifikat (Ed25519 gegen ident_pub des Kontos), pinnt ident_pub; Einstellungen zeigen "Fuer Anrufe bestaetigt".
- s: nach dem Laden nicht mehr in Adresszeile/Verlauf; in KEINER Anfrage des Browsers (URL, Kopfzeilen, Koerper; Hex, base64url, Base64);
  Referrer-Policy no-referrer; kein Inline-Skript (CSP, keine Seitenfehler).
- falsches s: Warnung "passt nicht zu diesem Display", kein POST, nichts in der Datenbank.
- ohne Chat-Einrichtung (leere IndexedDB) und mit falschem Schluessel: Hinweis (Link /chats), kein POST. Konto-Wechsel im selben Browser:
  Schluessel eines anderen Kontos werden nie benutzt (IndexedDB je Konto).
- abgelaufen (410), schon bestaetigt (409), fremde bid (404), ohne s (Hinweis), ungueltige bid (400), nicht angemeldet: Merken von s nur
  in sessionStorage des Tabs ueber die Anmeldung hinweg, danach geloescht.
- Einstellungen > Raumdisplays: Text je Zustand (bestaetigt, offen, Konto-Schluessel geaendert), nichts bei Displays ohne Anruf-Schluessel.
Wegwerf-Konten rba-*, raeumt auf. Python-Playwright (Chromium). Umgebung wie die anderen Tests."""
import base64, hashlib, hmac, json, os, sys, time, urllib.parse
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from playwright.sync_api import sync_playwright
import auth
from db import connect
import raumdisplay_anruf as RA          # Geraet (Display-Attrappe), Ident, call(), lp(), b64()

BASE = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099")
A, BB, C = "rba-a", "rba-b", "rba-c"
PW = "Raum-Anruf-Web-123"
SHOTS = os.environ.get("SHOTS", "")
ok = RA.ok


def b64u(x):
    return base64.urlsafe_b64encode(x).decode().rstrip("=")


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rba-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_anruf_bestaetigung", "raum_anruf_geraet", "raum_device", "chat_identity", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rba-%'")
        c.execute("DELETE FROM login_fail WHERE key LIKE 'ra:%rba-%'")


def inject_keys(pg, uid, sk, pk):
    """Chat-Schluessel dieses Browsers (wie chat.js: IndexedDB saga-chat, Store kv, Eintrag keys:<uid>)."""
    pg.goto(BASE + "/healthz")
    pg.evaluate("""([uid, sk, pk]) => new Promise((res, rej) => {
      const r = indexedDB.open('saga-chat', 1);
      r.onupgradeneeded = () => r.result.createObjectStore('kv');
      r.onsuccess = () => { const tx = r.result.transaction('kv', 'readwrite');
        tx.objectStore('kv').put({ ident_sk: new Uint8Array(sk), ident_pk: new Uint8Array(pk), device: { id: 'test' } }, 'keys:' + uid);
        tx.oncomplete = () => { r.result.close(); res(1); }; tx.onerror = () => rej(String(tx.error)); };
      r.onerror = () => rej(String(r.error)); })""", [uid, list(sk), list(pk)])


def libsodium_sk(ident):
    """Ed25519-Geheimschluessel im libsodium-Format (Seed || oeffentlicher Schluessel)."""
    from cryptography.hazmat.primitives import serialization as ser
    seed = ident.k.private_bytes(encoding=ser.Encoding.Raw, format=ser.PrivateFormat.Raw, encryption_algorithm=ser.NoEncryption())
    return seed + ident.pub


def kontext(b, uid=None, **kw):
    ctx = b.new_context(**dict(dict(locale="de-DE", viewport={"width": 420, "height": 860}), **kw))
    if uid:
        ctx.add_cookies([{"name": "saga", "value": RA.ck(uid), "url": BASE}])
    return ctx


class Mitschnitt:
    """Alle Anfragen eines Kontexts (URL, Kopfzeilen, Koerper) - fuer die Pruefung, dass s nirgends hinausgeht."""

    def __init__(self, ctx):
        self.reqs = []
        ctx.on("request", lambda r: self.reqs.append((r.method, r.url, dict(r.headers), r.post_data or "")))

    def posts(self, teil=""):
        return [r for r in self.reqs if r[0] == "POST" and teil in r[1]]

    def enthaelt(self, *muster):
        return [(r[0], r[1]) for r in self.reqs for m in muster if m in json.dumps(r[1:])]


def seite(ctx, bid, s_text, warte="#ra-info, #ra-err"):
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: ERR.append(str(e)))
    pg.on("console", lambda m: ERR.append(m.text) if m.type == "error" and "favicon" not in m.text and "Failed to load resource" not in m.text else None)   # erwartete 4xx
    pg.goto(BASE + f"/raum/anruf?d={bid}" + (f"#s={s_text}" if s_text else ""))
    pg.locator(", ".join(f"{x.strip()}:not([hidden])" for x in warte.split(","))).first.wait_for(state="visible", timeout=15000)
    return pg


def sicht(pg, sel):
    return pg.locator(sel).is_visible()


def text(pg, sel):
    return pg.locator(sel).inner_text() if pg.locator(sel).count() else ""


def anmelden(tok, g, **kw):
    s, d, _ = RA.call("POST", "/api/raum/v1/anruf/schluessel", tok, g.body(**kw))
    assert s == 200, d
    return d


ERR = []


def run(b):
    from saga import raum
    ia, ib = RA.Ident(A), RA.Ident(BB)
    da, ta = raum.anlegen(A, "Kueche", "Raum Kueche")
    da2, ta2 = raum.anlegen(A, "Flur", "Raum Flur")
    da3, ta3 = raum.anlegen(A, "Kamin", "Raum Kamin")
    da4, ta4 = raum.anlegen(A, "Alt", "Raum Alt")           # meldet nie Anruf-Schluessel (aelteres Display)
    db, tb = raum.anlegen(BB, "Fremd", "Raum B")
    g = RA.Geraet(A)
    sb = b64u(g.s)

    # --- Normalfall Ende zu Ende ------------------------------------------------------------------------------------------
    d = anmelden(ta, g)
    bid = d["bid"]
    ctx = kontext(b, A)
    ms = Mitschnitt(ctx)
    inject_keys(ctx.new_page(), A, libsodium_sk(ia), ia.pub)
    pg = seite(ctx, bid, sb)
    ok("Seite zeigt Display-Name und Raum", text(pg, "#ra-name") == "Kueche" and text(pg, "#ra-raum") == "Raum Kueche", (text(pg, "#ra-name"), text(pg, "#ra-raum")))
    erwartet = hashlib.blake2b(RA.lp("saga-raum/v1/anruf-pruefsumme", g.sign_pub, g.enc_pub), digest_size=8).hexdigest()
    erwartet = " ".join(erwartet[i:i + 4] for i in range(0, 16, 4))
    ok(f"Pruefsumme der Display-Schluessel ({erwartet})", text(pg, "#ra-sum") == erwartet, text(pg, "#ra-sum"))
    ok("Knopf 'Fuer Anrufe bestaetigen' sichtbar, keine Warnung", sicht(pg, "#ra-go") and not sicht(pg, "#ra-err"))
    ok("Adresse ohne #s nach dem Laden (auch location.hash leer)", "#" not in pg.url and pg.evaluate("location.hash") == "" and "s=" not in pg.url, pg.url)
    ok("Verlauf haelt die Seite ohne Fragment (history.length 1 je neuem Tab)", pg.evaluate("history.length") <= 2)
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        pg.screenshot(path=os.path.join(SHOTS, "raum-anruf-bestaetigen.png"))
    n_vor = len(ms.posts())
    pg.click("#ra-go")
    pg.wait_for_selector("#ra-done", state="visible", timeout=15000)
    ok("Erfolgstext", "Bestätigt" in text(pg, "#ra-done") and "wenigen Sekunden" in text(pg, "#ra-done"), text(pg, "#ra-done"))
    p = ms.posts("/api/settings/raum/anruf/bestaetigung/")
    ok(f"genau ein POST der Bestaetigung ({len(p)}), davor keiner", len(p) == 1 and n_vor == 0, ms.reqs)
    body = json.loads(p[0][3]) if p else {}
    ok("POST-Koerper: nur cert, ident_pub, mac", sorted(body) == ["cert", "ident_pub", "mac"], body)
    # s in keiner Anfrage: URL, Kopfzeilen, Koerper (hex, base64url, Base64 mit und ohne Auffuellung)
    muster = [g.s.hex(), sb, base64.b64encode(g.s).decode(), base64.b64encode(g.s).decode().rstrip("=")]
    ok(f"s steht in keiner der {len(ms.reqs)} Anfragen des Browsers", not ms.enthaelt(*muster), ms.enthaelt(*muster))
    ok("keine Anfrage an fremde Hosts", all(urllib.parse.urlparse(r[1]).netloc == urllib.parse.urlparse(BASE).netloc or r[1].startswith("data:") for r in ms.reqs),
       [r[1] for r in ms.reqs])
    ok("Referer enthaelt nie das Fragment", all("#" not in r[2].get("referer", "") for r in ms.reqs))
    # Display-Attrappe holt ab: A1 (Neustart zwischendurch), dann MAC und Zertifikat pruefen
    d1 = anmelden(ta, g)
    ok(f"A1: Display meldet sich nach der Bestaetigung neu -> dieselbe bid mit abholen ({d1})", d1.get("bid") == bid and d1.get("abholen") is True and d1["bestaetigt"] is False, d1)
    s, d, _ = RA.call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid}", ta)
    mac_ok = s == 200 and d.get("status") == "bestaetigt"
    ok(f"Attrappe holt Zertifikat und MAC ab ({s})", mac_ok, d)
    if mac_ok:
        mac = hmac.new(g.s, RA.lp("owner", base64.b64decode(d["ident_pub"]), base64.b64decode(d["cert"])), hashlib.sha256).digest()
        ok("MAC stimmt mit s ueberein (Attrappe prueft)", hmac.compare_digest(mac, base64.b64decode(d["mac"])))
        ok("ident_pub = Chat-Identitaet des Kontos (Attrappe pinnt)", base64.b64decode(d["ident_pub"]) == ia.pub)
        try:
            Ed25519PublicKey.from_public_bytes(ia.pub).verify(base64.b64decode(d["cert"]), RA.lp("saga-raum/v1/anruf-geraet", A, g.id, g.enc_pub, g.sign_pub))
            gueltig = True
        except Exception as ex:  # noqa: BLE001
            gueltig = False
            print("  Zertifikat:", ex)
        ok("Zertifikat (im Browser erzeugt) gilt fuer uid, Kennung und Schluessel des Displays", gueltig)
    s, d, _ = RA.call("POST", "/api/raum/v1/anruf/schluessel", ta, g.body())
    ok("danach wie bisher bestaetigt=true", d == {"bestaetigt": True, "bid": None}, d)
    # Erneutes Oeffnen derselben Adresse mit s: schon bestaetigt (409)
    pg2 = seite(ctx, bid, sb, "#ra-err")
    ok("zweites Oeffnen derselben Bestaetigung -> 'schon bestaetigt'", "schon bestätigt" in text(pg2, "#ra-err") and not sicht(pg2, "#ra-go"), text(pg2, "#ra-err"))
    ok("... keine zweite Bestaetigung gesendet", len(ms.posts("/api/settings/raum/anruf/bestaetigung/")) == 1)
    # Einstellungen
    pg3 = ctx.new_page()
    pg3.goto(BASE + "/dashboard?settings=raumdisplay")
    pg3.wait_for_selector(".rds-dev-card", timeout=15000)
    karten = {pg3.locator(".rds-dev-card").nth(i).get_attribute("aria-label"): " ".join(pg3.locator(".rds-dev-card").nth(i).locator(".rds-anruf").all_inner_texts())
              for i in range(pg3.locator(".rds-dev-card").count())}
    ok("Einstellungen: Kueche 'Fuer Anrufe bestaetigt'; Flur und Altgeraet (noch keine Schluessel) ohne Zeile",
       "Für Anrufe bestätigt" in karten.get("Kueche", "") and karten.get("Flur", "x") == "" and karten.get("Alt", "x") == "", karten)
    ctx.close()

    # --- falsches s ------------------------------------------------------------------------------------------------------
    g2 = RA.Geraet(A)
    bid2 = anmelden(ta2, g2)["bid"]
    ctx = kontext(b, A)
    ms = Mitschnitt(ctx)
    inject_keys(ctx.new_page(), A, libsodium_sk(ia), ia.pub)
    pg = seite(ctx, bid2, b64u(os.urandom(16)))
    ok("falsches s: deutliche Warnung 'passt nicht zu diesem Display'", "passt nicht zu diesem Display" in text(pg, "#ra-err"), text(pg, "#ra-err"))
    ok("... kein Bestaetigen-Knopf, keine Display-Daten", not sicht(pg, "#ra-go") and not sicht(pg, "#ra-info"))
    ok("... kein POST", not ms.posts())
    ok("... nichts bestaetigt", RA.db1("SELECT cert FROM raum_anruf_geraet WHERE raum_device_id=?", (da2,))[0] is None)
    # s eines anderen Displays (Verwechslung zweier QR-Codes)
    pg = seite(ctx, bid2, sb)
    ok("s eines anderen Displays: dieselbe Warnung", "passt nicht zu diesem Display" in text(pg, "#ra-err") and not ms.posts())
    pg = seite(ctx, bid2, "")
    ok("ohne s im Link: Hinweis 'Code fehlt', kein POST", "Code fehlt" in text(pg, "#ra-err") and not ms.posts(), text(pg, "#ra-err"))
    pg = seite(ctx, bid2, "kurz")
    ok("kaputtes s (zu kurz): Hinweis 'Code fehlt'", "Code fehlt" in text(pg, "#ra-err") and not ms.posts(), text(pg, "#ra-err"))

    # --- keine Chat-Einrichtung / falscher Schluessel / Kontowechsel -------------------------------------------------------------------
    ctx = kontext(b, A)
    ms = Mitschnitt(ctx)
    pg = seite(ctx, bid2, b64u(g2.s))
    ok("ohne Chat-Einrichtung: Erklaerung und Link zu /chats", "nicht eingerichtet" in text(pg, "#ra-err"), text(pg, "#ra-err"))
    ok("... Hinweis 'auf einem Geraet bestaetigen, auf dem deine Chats eingerichtet sind'", "auf dem deine Chats eingerichtet sind" in text(pg, "#ra-hint"), text(pg, "#ra-hint"))
    ok("... Link /chats sichtbar, kein Knopf, kein POST", sicht(pg, "#ra-chats") and pg.get_attribute("#ra-chats", "href") == "/chats" and not sicht(pg, "#ra-go") and not ms.posts())
    # Schluessel eines ANDEREN Kontos im selben Browser (Kontowechsel): wird nie benutzt
    inject_keys(ctx.new_page(), BB, libsodium_sk(ib), ib.pub)
    pg = seite(ctx, bid2, b64u(g2.s))
    ok("Schluessel eines anderen Kontos in IndexedDB werden nicht benutzt (keys:<Konto>) -> wie ohne Einrichtung",
       sicht(pg, "#ra-chats") and not sicht(pg, "#ra-go") and not ms.posts())
    # Schluessel mit anderem oeffentlichem Teil als die Identitaet des Servers (z. B. nach 'Neu beginnen' anderswo)
    fremd = RA.Ident(C)
    inject_keys(ctx.new_page(), A, libsodium_sk(fremd), fremd.pub)
    pg = seite(ctx, bid2, b64u(g2.s))
    ok("Schluessel passen nicht zur Identitaet des Kontos -> Hinweis, kein POST", "passen nicht zu deinem Konto" in text(pg, "#ra-err") and not ms.posts(), text(pg, "#ra-err"))
    ctx.close()
    # Sitzung wechselt im selben Browser: B oeffnet die bid von A
    ctx = kontext(b, BB)
    ms = Mitschnitt(ctx)
    inject_keys(ctx.new_page(), BB, libsodium_sk(ib), ib.pub)
    pg = seite(ctx, bid2, b64u(g2.s), "#ra-err")
    ok("anderes Konto oeffnet fremde bid -> 'gehoert zu einem anderen Konto' (404), kein POST", "anderen Konto" in text(pg, "#ra-err") and not ms.posts(), text(pg, "#ra-err"))
    ok("... und nichts bestaetigt", RA.db1("SELECT cert FROM raum_anruf_geraet WHERE raum_device_id=?", (da2,))[0] is None)
    ctx.close()

    # --- abgelaufen, ungueltige bid --------------------------------------------------------------------------------------------
    with connect() as c, c:
        c.execute("UPDATE raum_anruf_bestaetigung SET expires=? WHERE id=?", (time.time() - 5, bid2))
    ctx = kontext(b, A)
    inject_keys(ctx.new_page(), A, libsodium_sk(ia), ia.pub)
    pg = seite(ctx, bid2, b64u(g2.s), "#ra-err")
    ok("abgelaufen: 'Bestaetigung ist abgelaufen'", "abgelaufen" in text(pg, "#ra-err") and not sicht(pg, "#ra-go"), text(pg, "#ra-err"))
    pg = ctx.new_page()
    r = pg.goto(BASE + "/raum/anruf?d=nicht-gueltig#s=" + sb)
    ok(f"ungueltige bid -> 400 mit Hinweis ({r.status})", r.status == 400 and "ungültig" in pg.locator("body").inner_text(), r.status)
    r = pg.goto(BASE + "/raum/anruf")
    ok(f"ohne bid -> 400 ({r.status})", r.status == 400)
    ctx.close()

    # --- 2FA-Einrichtung noetig: POST wird abgelehnt, Seite zeigt den Hinweis -----------------------------------------------------------
    g4 = RA.Geraet(A)
    bid4 = anmelden(ta3, g4)["bid"]
    ctx = kontext(b, A)
    inject_keys(ctx.new_page(), A, libsodium_sk(ia), ia.pub)
    pg = seite(ctx, bid4, b64u(g4.s), "#ra-go")
    ctx.route("**/api/settings/raum/anruf/bestaetigung/*", lambda route: route.fulfill(
        status=403, content_type="application/json", body=json.dumps({"error": "x", "code": "mfa_setup_required", "mfa_setup": True}))
        if route.request.method == "POST" else route.continue_())
    pg.click("#ra-go")
    pg.wait_for_selector("#ra-err", state="visible", timeout=10000)
    ok("403 mfa_setup_required -> Hinweis auf den zweiten Faktor, Knopf wieder frei", "zweiten Faktor" in text(pg, "#ra-err") and pg.locator("#ra-go").is_enabled(), text(pg, "#ra-err"))
    ctx.unroute("**/api/settings/raum/anruf/bestaetigung/*")
    ctx.route("**/api/settings/raum/anruf/bestaetigung/*", lambda route: route.fulfill(
        status=429, content_type="application/json", headers={"Retry-After": "30"}, body=json.dumps({"error": "x", "code": "raum_zu_viele"}))
        if route.request.method == "POST" else route.continue_())
    pg.click("#ra-go")
    pg.wait_for_timeout(600)
    ok("429 -> 'Zu viele Versuche', Knopf wieder frei", "Zu viele" in text(pg, "#ra-err") and pg.locator("#ra-go").is_enabled(), text(pg, "#ra-err"))
    ctx.unroute("**/api/settings/raum/anruf/bestaetigung/*")
    pg.click("#ra-go")
    pg.wait_for_selector("#ra-done", state="visible", timeout=10000)
    ok("danach (ohne Sperre) klappt dieselbe Seite", "Bestätigt" in text(pg, "#ra-done"))
    ctx.close()

    # --- nicht angemeldet ----------------------------------------------------------------------------------------------------------
    g5 = RA.Geraet(A)
    bid5 = anmelden(ta2, g5)["bid"]
    ctx = kontext(b)
    ms = Mitschnitt(ctx)
    inject_keys(ctx.new_page(), A, libsodium_sk(ia), ia.pub)
    pg = ctx.new_page()
    r0 = pg.goto(BASE + f"/raum/anruf?d={bid5}#s={b64u(g5.s)}", wait_until="commit")
    ok(f"nicht angemeldet: kleine Seite mit 401 (kein Redirect, damit s gemerkt werden kann) ({r0.status})", r0.status == 401, r0.status)
    pg.wait_for_url("**/login**", timeout=15000)
    ok(f"nicht angemeldet -> Anmeldung mit next ({pg.url})", "next=" in pg.url and "raum" in urllib.parse.unquote(pg.url) and bid5 in urllib.parse.unquote(pg.url), pg.url)
    ok("... s steht nicht in der Anmelde-Adresse", b64u(g5.s) not in pg.url and "#" not in pg.url, pg.url)
    gemerkt = pg.evaluate("Object.keys(sessionStorage).filter(k => k.indexOf('saga-raum-anruf-s:') === 0).length")
    ok("... s nur in sessionStorage dieses Tabs gemerkt", gemerkt == 1, gemerkt)
    ok("... s ging nicht an den Server (Anmeldeweg)", not ms.enthaelt(g5.s.hex(), b64u(g5.s)), ms.enthaelt(g5.s.hex(), b64u(g5.s)))
    r1 = pg.goto(BASE + "/raum/anruf?d=kaputt")
    ok(f"nicht angemeldet, ungueltige bid -> Anmeldeseite, der gemerkte Eintrag bleibt ({r1.status}, {pg.url})", "/login" in pg.url, pg.url)
    ctx.add_cookies([{"name": "saga", "value": RA.ck(A), "url": BASE}])           # "Anmeldung"
    pg.goto(BASE + f"/raum/anruf?d={bid5}")
    pg.wait_for_selector("#ra-info", state="visible", timeout=15000)
    ok("nach der Anmeldung: Seite funktioniert ohne Fragment (s aus dem Tab-Speicher)", sicht(pg, "#ra-go"))
    ok("... Eintrag danach geloescht", pg.evaluate("Object.keys(sessionStorage).length") == 0)
    ok("... s auch jetzt in keiner Anfrage", not ms.enthaelt(g5.s.hex(), b64u(g5.s)), ms.enthaelt(g5.s.hex(), b64u(g5.s)))
    ctx.close()

    # --- Einstellungen: Zustaende ---------------------------------------------------------------------------------------------------
    ia.neu()                                                  # "Neu beginnen" -> Zertifikat der Kueche gehoert zur frueheren Identitaet
    s, st, _ = RA.call("GET", "/api/settings/raum", A)
    row = {x["id"]: x for x in st["displays"]}
    ok("API: Kueche und Kamin 'neu', Flur 'offen', Altgeraet ohne Feld",
       row[da].get("anruf") == "neu" and row[da3].get("anruf") == "neu" and row[da2].get("anruf") == "offen" and "anruf" not in row[da4], row)
    ctx = kontext(b, A, viewport={"width": 1300, "height": 900})
    pg = ctx.new_page()
    pg.goto(BASE + "/dashboard?settings=raumdisplay")
    pg.wait_for_selector(".rds-dev-card", timeout=15000)
    alle = [" ".join(pg.locator(".rds-dev-card").nth(i).locator(".rds-anruf").all_inner_texts()) for i in range(pg.locator(".rds-dev-card").count())]
    ok("Einstellungen: 'Konto-Schluessel geaendert - neu bestaetigen' bei der Kueche", any("Konto-Schlüssel geändert" in t for t in alle), alle)
    ok("Einstellungen: 'Bestaetigung offen' mit Hinweis QR-Code (Flur)", any("Bestätigung offen" in t and "QR-Code am Display scannen" in t for t in alle), alle)
    ok("Einstellungen: Altgeraet ohne Anruf-Zeile (3 von 4 Displays mit Zeile)", sum(bool(t) for t in alle) == 3 and len(alle) == 4, (sum(bool(t) for t in alle), len(alle)))
    if SHOTS:
        pg.screenshot(path=os.path.join(SHOTS, "raum-anruf-einstellungen.png"))
    ctx.close()
    ok("keine Seitenfehler und keine Konsolenfehler", not ERR, ERR[:5])


def main():
    cleanup()
    snap = dict(auth.settings(fresh=True).get("raum") or {})
    cur = dict(snap or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    for u, n in ((A, "Raum Anruf Web A"), (BB, "Raum Anruf Web B"), (C, "Raum Anruf Web C")):
        auth.create_user(u, PW, n)
    time.sleep(5.6)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                run(b)
            finally:
                b.close()
    except Exception:
        import traceback
        traceback.print_exc()
        RA.res.append(False)
    finally:
        cleanup()
        auth.save_setting("raum", snap or dict(auth.DEFAULTS["raum"]), clear=() if snap.get("api_key") else ("api_key",))
    n = RA.res
    print(f"\nBROWSER-RAUM-ANRUF {sum(n)}/{len(n)}", "- ALLES GRUEN" if n and all(n) else "- FEHLER")
    sys.exit(0 if n and all(n) else 1)


if __name__ == "__main__":
    main()
