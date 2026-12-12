# labor: braucht den echten Display-Dienst saga-raum aus saga-apps (SAGA_APPS_RAUM=<saga-apps>/raum, Stand Branch anruf-3490-raum), siehe Kopf
"""Ende zu Ende: ECHTER saga-raum-Dienst (Python-Paket saga_raum aus saga-apps, keine Attrappe) <-> ECHTER Saga-Server <-> Chromium des
Besitzers mit Chat-Schluesseln (Ticket 3490, Stufe 1, Paket 1-3). Nicht Teil des Standardlaufs (Laborreihe), weil sie saga-apps braucht.

Aufruf auf saga-test (Testumgebung, Slot 3-8, UMG_TREIBER=1 erzwingt den Lauf):
  SAGA_APPS_RAUM=<saga-apps>/raum UMG_TREIBER=1 UMG_SENV="SAGA_RAUM_POLL_S=2" \\
  UMG_PYX=<pylib mit aiohttp, segno, attrs, ... (nur Verweise)>:<Ordner mit nacl (PyNaCl)>:<Python-Playwright (suite/pylib)> \\
      tools/testumgebung/umgebung.sh lauf server <slot> browser_raum_anruf_e2e.py
UMG_SENV kuerzt den Long-Poll des Servers, damit beim Beenden keine Anfrage des Displays mehr offen ist (sonst meldet der Server beim
Herunterfahren einen abgebrochenen Task). Noetig sind aiohttp, PyNaCl, segno/qrcode (saga-raum), Python-Playwright und Chromium (Besitzer). Der Dienst laeuft im selben Prozess in einem
eigenen Thread (eigene Ereignisschleife, lokale Oberflaeche auf RAUM_E2E_UI, Standard 19881), spricht mit dem Test-Server per http (nur in
dieser Reihe; ein Zwischenspeicher wie im Betrieb: Schluessel in einer Datei 0600 im temporaeren Ordner).

Ablauf (Wegwerf-Konto rae-a, raeumt auf):
  1. Kopplung wie im Betrieb: Dienst zeigt den Code, der Besitzer loest ihn ein (POST /api/settings/raum/koppeln), Dienst holt das Token ab.
     hallo liefert die uid des Kontos (3490: noetig fuer Tag und Zertifikat).
  2. Der Dienst meldet seine Anruf-Schluessel an (Zeile am Server mit Fahigkeiten), zeigt QR-Code (/anruf_qr.svg) und Pruefsumme.
  3. Chromium mit Chat-Schluesseln des Kontos oeffnet die QR-Adresse: Pruefsumme der Seite = Pruefsumme am Display, s verlaesst den Browser
     nie; "Fuer Anrufe bestaetigen"; der Dienst holt ab, prueft MAC und Zertifikat und pinnt; Einstellungen zeigen "Fuer Anrufe bestaetigt".
  c. Chat "Neu beginnen" (neue Identitaet): Display "Konto-Schluessel geaendert", Einstellungen "neu bestaetigen", Anrufe gesperrt; neue
     Bestaetigung pinnt den neuen Schluessel.
  b. Entkoppeln am Display: Zeilen am Server weg, Schluessel/Pin am Display weg, Zustand "aus".
  a. Neu gekoppelt (neue Schluessel, neue Kennung): der Dienst startet zwischen Bestaetigen und Abholen neu (A1) - kein neuer QR-Code, die
     Bestaetigung wird abgeholt und gepinnt.
  d. Das Display verliert s (Speicher) nach der Bestaetigung: neue Schluessel, neuer Code, kein Abholen (Auflage A1/A2).
Im Journal und im Schnappschuss des Dienstes stehen nie s, bid, Link, Schluessel oder uid."""
import asyncio
import base64
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

_APPS = os.environ.get("SAGA_APPS_RAUM", "")
if not _APPS or not os.path.isdir(os.path.join(_APPS, "saga_raum")):
    print("SAGA_APPS_RAUM=<saga-apps>/raum setzen (Ordner mit saga_raum/)")
    sys.exit(2)
sys.path.insert(0, _APPS)

from aiohttp import web  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

import auth  # noqa: E402
from db import connect  # noqa: E402
import raumdisplay_anruf as RA  # noqa: E402  (ok, call, ck, Ident)
import browser_raum_anruf as BR  # noqa: E402  (kontext, inject_keys, libsodium_sk)
from saga_raum import anruf as anruf_mod  # noqa: E402
from saga_raum import geheim  # noqa: E402
from saga_raum.dienst import Dienst  # noqa: E402
from saga_raum.konfig import Einstellungen, Konfig  # noqa: E402
from saga_raum.saga_api import SagaClient  # noqa: E402
from saga_raum.web import app_bauen  # noqa: E402

BASE = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099")
A = "rae-a"
PW = "Raum-Anruf-E2E-123"
UI_PORT = int(os.environ.get("RAUM_E2E_UI", "19881"))
ok = RA.ok
UID_GEHEIM = A


class HttpClient(SagaClient):
    """Wie SagaClient, aber gegen den http-Testserver (nur in dieser Reihe)."""

    def __init__(self, adresse, version):
        super().__init__("https://platzhalter.example", version)
        self.adresse = adresse.rstrip("/")


class Display:
    """Der echte Dienst in einem eigenen Thread mit eigener Ereignisschleife (Playwright-Sync-API braucht den Hauptthread)."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="e2e-raum-")
        self.logs, self.links = [], []
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.d = self.ui = self.sp = None
        self._echt = anruf_mod.qr.svg

        def spion(text, titel=""):                   # der Link des QR-Codes (nur hier; der Dienst gibt ihn sonst nie heraus)
            if "/raum/anruf" in text:
                self.links.append(text)
            return self._echt(text, titel)
        anruf_mod.qr.svg = spion

    def run(self, coro, t=60):
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(t)

    def start(self, rng=5):
        async def a():
            k = Konfig(saga_adresse=BASE, port=UI_PORT, zustand_dir=self.tmp)
            self.sp = geheim.Speicher(self.tmp, "datei", log=self.logs.append)
            d = Dienst(k, self.sp, Einstellungen(self.tmp), "raum/9.9.9-e2e", log=self.logs.append, rng=random.Random(rng))
            cli = HttpClient(BASE, "raum/9.9.9-e2e")
            d._client = lambda: cli
            d.zustand_s = 1
            d.min_poll_s = 0.3
            x = d.anruf                              # Zeiten kuerzen (wie die Tests des Dienstes)
            x.abfrage, x.fehler, x.drossel_s, x.frist_s = (0.2, 0.5), (0.3, 1.0), 0.3, 1.0
            ui = web.AppRunner(app_bauen(d, UI_PORT), access_log=None)
            await ui.setup()
            await web.TCPSite(ui, "127.0.0.1", UI_PORT).start()
            self.d, self.ui, self.cli = d, ui, cli
            d.starten()
        self.run(a())

    def stop(self):
        async def a():
            if self.d is not None:
                await self.d.beenden()
            if self.ui is not None:
                await self.ui.cleanup()
                await self.cli.schliessen()
            self.d = self.ui = None
        self.run(a())

    def aufraeumen(self):
        try:
            self.stop()
        finally:
            anruf_mod.qr.svg = self._echt
            self.loop.call_soon_threadsafe(self.loop.stop)
            shutil.rmtree(self.tmp, ignore_errors=True)

    def blob(self):
        raw = self.sp.lesen(geheim.ANRUF)
        return json.loads(raw) if raw is not None else None

    def schnappschuss(self):
        return json.dumps(self.d.schnappschuss(), ensure_ascii=False)


def warte(fn, s=30.0, was="Bedingung"):
    end = time.monotonic() + s
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    return None


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rae-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_anruf_bestaetigung", "raum_anruf_geraet", "raum_device", "raum_pair", "chat_identity", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rae-%'")
        c.execute("DELETE FROM login_fail WHERE key LIKE 'ra:%rae-%' OR key LIKE 'rp:%rae-%'")


def geraet_zeile():
    return RA.db1("SELECT device, caps, cert, ident_pub FROM raum_anruf_geraet WHERE uid=?", (A,))


def koppeln(disp):
    """Wie im Betrieb: Code am Display, Besitzer loest ein, Dienst holt ab. -> raum_device-ID."""
    d = disp.d
    k = warte(lambda: d.kopplung if d.kopplung and d.kopplung.get("status") == "wartet" and d.kopplung.get("code") else None, 20)
    code = (k or {}).get("code", "")
    s, r, _ = RA.call("POST", "/api/settings/raum/koppeln", A, {"code": code, "name": "Kueche", "raum": "EG"})
    ok(f"Kopplung: Code am Display, Besitzer loest ein ({s})", bool(code) and s == 200 and r.get("name") == "Kueche", (code, r))
    ok("Kopplung: Dienst holt das Token ab (Ansicht gekoppelt)", warte(lambda: d.ansicht() == "gekoppelt", 30), d.ansicht())
    disp.run(d.weiter())
    ok("hallo gegen den echten Server liefert die uid des Kontos", warte(lambda: d._uid == UID_GEHEIM, 20), d._uid)
    return RA.db1("SELECT id FROM raum_device WHERE uid=?", (A,))[0]


def sicher(disp, geheimes):
    """Nie im Journal oder Schnappschuss: s, bid, Link, Schluessel, Zertifikat, uid."""
    text = "\n".join(disp.logs) + disp.schnappschuss()
    bad = [w[:6] for w in geheimes if w and w in text]
    ok("Journal und Schnappschuss ohne s, bid, Link, Schluessel, uid", not bad and A not in text, bad)


def run(b):
    disp = Display()
    geheimes = []
    ia = RA.Ident(A)
    try:
        disp.start()
        # --- 1. Kopplung ------------------------------------------------------------------------------------------------
        did = koppeln(disp)
        d = disp.d
        # --- 2. Anruf-Schluessel angemeldet, QR-Code und Pruefsumme am Display ---------------------------------------------
        ok("Display meldet Anruf-Schluessel an: Zustand 'offen' mit QR-Code",
           warte(lambda: d.anruf.status == "offen" and d.anruf.qr_svg and disp.links, 30), d.anruf.status)
        z = geraet_zeile()
        bl = disp.blob()
        ok("Zeile am Server: Kennung des Displays, Faehigkeiten (mikro_aus), noch kein Zertifikat",
           z and z[0] == bl["id"] and z[2] is None and "mikro_aus" in str(z[1]), z)
        link = disp.links[-1]
        u = urllib.parse.urlsplit(link)
        bid = urllib.parse.parse_qs(u.query).get("d", [""])[0]
        s_text = urllib.parse.parse_qs(u.fragment).get("s", [""])[0]
        s_roh = base64.urlsafe_b64decode(s_text + "==")
        geheimes += [bid, s_text, s_roh.hex(), bl["sign_sk"], bl["enc_sk"], link, u.fragment]
        ok("QR-Adresse: <Saga>/raum/anruf?d=<bid>#s=<22 Zeichen>", u.path == "/raum/anruf" and len(bid) == 32 and len(s_text) == 22
           and f"{u.scheme}://{u.netloc}" == BASE, link[:40])
        snap = d.schnappschuss()["anruf"]
        pruef = snap["pruefsumme"]
        ok(f"Zustand fuer die Oberflaeche: offen, Pruefsumme {pruef}, Marke fuer das QR-Bild", snap["status"] == "offen" and len(pruef.split()) == 4
           and snap["qr"], snap)
        with urllib.request.urlopen(f"http://127.0.0.1:{UI_PORT}/anruf_qr.svg", timeout=10) as r:
            svg = r.read().decode()
            ok("/anruf_qr.svg liefert das QR-Bild (nur lokal)", r.status == 200 and r.headers.get_content_type() == "image/svg+xml"
               and "<svg" in svg, r.status)
        # --- 3. Besitzer bestaetigt im Browser ---------------------------------------------------------------------------
        ctx = BR.kontext(b, A)
        inject = ctx.new_page()
        BR.inject_keys(inject, A, BR.libsodium_sk(ia), ia.pub)
        pg = ctx.new_page()
        seen = []
        ctx.on("request", lambda r: seen.append((r.method, r.url, json.dumps(dict(r.headers)), r.post_data or "")))
        pg.goto(link)
        pg.locator("#ra-info:not([hidden]), #ra-err:not([hidden])").first.wait_for(state="visible", timeout=15000)
        summe = BR.text(pg, "#ra-sum")
        ok(f"Pruefsumme auf der Seite = Pruefsumme am Display ({summe})", summe == pruef, (summe, pruef))
        ok("Seite zeigt Display-Name und Raum", BR.text(pg, "#ra-name") == "Kueche" and BR.text(pg, "#ra-raum") == "EG")
        pg.click("#ra-go")
        pg.wait_for_selector("#ra-done", state="visible", timeout=15000)
        ok("Browser: 'Bestaetigt' (cert und mac gesendet)", "Bestätigt" in BR.text(pg, "#ra-done"), BR.text(pg, "#ra-done"))
        ok("s in keiner Anfrage des Browsers", not any(m in json.dumps(x[1:]) for x in seen for m in (s_text, s_roh.hex())))
        ok("Display holt ab, prueft MAC und Zertifikat und pinnt: Zustand 'bestaetigt'", warte(lambda: d.anruf.status == "bestaetigt", 30), d.anruf.status)
        bl = disp.blob()
        ok("Pin = Chat-Identitaet des Kontos, s und offene Bestaetigung geloescht, Zertifikat gespeichert",
           base64.b64decode(bl["pin"]) == ia.pub and bl["offen"] is None and bl["cert"] and bl["pin_id"] == bl["id"], {k: bool(v) for k, v in bl.items()})
        ok("Journal meldet 'Anrufe bestaetigt'", any("Anrufe bestaetigt" in m for m in disp.logs))
        z = geraet_zeile()
        ok("Server: Zertifikat und Identitaet der Zeile gesetzt", z and z[2] and base64.b64decode(z[3]) == ia.pub, z)
        ok("Server: Bestaetigung abgeholt, nichts mehr offen", RA.db1("SELECT COUNT(*) FROM raum_anruf_bestaetigung WHERE uid=? AND state='offen'", (A,))[0] == 0)
        ok("Zustand am Display: bereit() und kein QR-Code mehr", d.anruf.bereit() and not d.schnappschuss()["anruf"]["qr"], d.schnappschuss()["anruf"])
        karten = einstellungen(ctx)
        ok(f"Einstellungen: 'Fuer Anrufe bestaetigt' ({karten.get('Kueche')})", "Für Anrufe bestätigt" in karten.get("Kueche", ""), karten)
        geheimes += [bl["cert"], bl["pin"]]
        sicher(disp, geheimes)

        # --- c. "Neu beginnen" (Identitaetswechsel) ---------------------------------------------------------------------------
        ia.neu()
        karten = einstellungen(ctx)
        ok(f"(c) Einstellungen sofort: 'Konto-Schluessel geaendert - neu bestaetigen' (das Display weiss es noch nicht, {d.anruf.status})",
           "neu bestätigen" in karten.get("Kueche", "") and d.anruf.status == "bestaetigt", karten)
        d.anruf.caps_geaendert()                       # frueher erneut anmelden (sonst erst nach erneut_s, im Betrieb alle 6 Stunden)
        ok("(c) Neu beginnen: Display zeigt 'Konto-Schluessel geaendert' mit neuem QR-Code",
           warte(lambda: d.anruf.status == "konto_geaendert" and d.anruf.qr_svg and len(disp.links) >= 2, 30), d.anruf.status)
        ok("(c) Anrufe gesperrt (bereit() false), alter Pin bleibt bis zur neuen Bestaetigung",
           not d.anruf.bereit() and disp.blob()["pin"] == bl["pin"] and d.anruf.hinweis == anruf_mod.TEXT_KONTO, d.anruf.hinweis)
        karten = einstellungen(ctx)
        ok("(c) Einstellungen nach der neuen Anmeldung des Displays: 'Bestaetigung offen' (die alte Bestaetigung ist verworfen)",
           "Bestätigung offen" in karten.get("Kueche", ""), karten)
        link2 = disp.links[-1]
        u2 = urllib.parse.urlsplit(link2)
        geheimes += [urllib.parse.parse_qs(u2.query)["d"][0], urllib.parse.parse_qs(u2.fragment)["s"][0], link2]
        BR.inject_keys(inject, A, BR.libsodium_sk(ia), ia.pub)
        pg = ctx.new_page()
        pg.goto(link2)
        pg.locator("#ra-info:not([hidden]), #ra-err:not([hidden])").first.wait_for(state="visible", timeout=15000)
        ok("(c) Seite mit neuer Identitaet: gleiche Pruefsumme wie am Display", BR.text(pg, "#ra-sum") == d.anruf.pruefsumme, BR.text(pg, "#ra-sum"))
        pg.click("#ra-go")
        pg.wait_for_selector("#ra-done", state="visible", timeout=15000)
        ok("(c) neue Bestaetigung: Display pinnt den neuen Konto-Schluessel", warte(lambda: d.anruf.status == "bestaetigt", 30)
           and base64.b64decode(disp.blob()["pin"]) == ia.pub, d.anruf.status)
        ok("(c) Journal nennt den Wechsel des Konto-Schluessels", any("neuer Konto-Schluessel gepinnt" in m for m in disp.logs))
        karten = einstellungen(ctx)
        ok("(c) Einstellungen wieder 'Fuer Anrufe bestaetigt'", "Für Anrufe bestätigt" in karten.get("Kueche", ""), karten)

        # --- b. Entkoppeln --------------------------------------------------------------------------------------------------
        alte_id = disp.blob()["id"]
        disp.run(d.trennen())
        ok("(b) Entkoppeln: Zeilen am Server weg (Display, Anruf-Schluessel, Bestaetigungen)",
           RA.db1("SELECT COUNT(*) FROM raum_device WHERE uid=?", (A,))[0] == 0 and RA.db1("SELECT COUNT(*) FROM raum_anruf_geraet WHERE uid=?", (A,))[0] == 0
           and RA.db1("SELECT COUNT(*) FROM raum_anruf_bestaetigung WHERE uid=?", (A,))[0] == 0)
        ok("(b) Schluessel, Pin und Zertifikat am Display geloescht (Ablage leer, Zustand 'aus')",
           disp.sp.lesen(geheim.ANRUF) is None and d.anruf.status == "aus" and not d.anruf.bereit() and d.anruf.pin() is None, d.anruf.status)

        # --- a. Neu koppeln, Neustart zwischen Bestaetigen und Abholen (A1) ----------------------------------------------
        n_links = len(disp.links)
        did2 = koppeln(disp)
        ok("(a) neue Kopplung: neue Raum-ID", did2 != did, (did, did2))
        ok("(a) neue Schluessel, neue Kennung, kein Pin, neuer QR-Code",
           warte(lambda: d.anruf.status == "offen" and len(disp.links) > n_links, 30) and disp.blob()["id"] != alte_id and disp.blob()["pin"] is None, d.anruf.status)
        link3 = disp.links[-1]
        u3 = urllib.parse.urlsplit(link3)
        geheimes += [urllib.parse.parse_qs(u3.query)["d"][0], urllib.parse.parse_qs(u3.fragment)["s"][0], link3, disp.blob()["id"]]
        d.anruf.abfrage = (30.0, 30.0)                 # der erste Prozess fragt nicht mehr ab, bevor er endet
        time.sleep(1.5)
        disp.stop()
        BR.inject_keys(inject, A, BR.libsodium_sk(ia), ia.pub)
        pg = ctx.new_page()
        pg.goto(link3)
        pg.locator("#ra-info:not([hidden]), #ra-err:not([hidden])").first.wait_for(state="visible", timeout=15000)
        pg.click("#ra-go")
        pg.wait_for_selector("#ra-done", state="visible", timeout=15000)
        ok("(a) Besitzer bestaetigt, waehrend der Dienst nicht laeuft", "Bestätigt" in BR.text(pg, "#ra-done"))
        n_links = len(disp.links)
        disp.start(rng=6)
        d = disp.d
        ok("(a) Dienst startet neu: holt die Bestaetigung ab und pinnt (Zustand 'bestaetigt')", warte(lambda: d.anruf.status == "bestaetigt", 40), d.anruf.status)
        ok("(a) ohne neuen QR-Code (A1: s gespeichert, bid weitergegeben)", len(disp.links) == n_links, disp.links[n_links:])
        ok("(a) Pin = Chat-Identitaet", base64.b64decode(disp.blob()["pin"]) == ia.pub and disp.blob()["offen"] is None)
        sicher(disp, geheimes)

        # --- d. Display verliert s nach der Bestaetigung: neue Schluessel, neuer Code ----------------------------------------
        alte_id = disp.blob()["id"]
        d.anruf.abfrage = (30.0, 30.0)
        disp.stop()
        # Pin und Zertifikat am Display vergessen (Speicher verloren), der Server kennt die Schluessel noch als bestaetigt
        bl = disp.blob()
        disp.sp.schreiben(geheim.ANRUF, json.dumps(dict(bl, pin=None, pin_id=None, cert=None, offen=None, abholung=None)))
        n_links = len(disp.links)
        disp.start(rng=7)
        d = disp.d
        ok("(d) Server sagt bestaetigt, am Display fehlt der Pin: neue Schluessel, neue Kennung, neuer QR-Code",
           warte(lambda: d.anruf.status == "offen" and len(disp.links) > n_links and disp.blob()["id"] != alte_id, 40), d.anruf.status)
        ok("(d) Hinweis 'Bestaetigung ging verloren', kein Pin", d.anruf.hinweis == anruf_mod.TEXT_VERLOREN and disp.blob()["pin"] is None, d.anruf.hinweis)
        ctx.close()
        ok("kein Traceback im Journal des Dienstes", not any("Traceback" in m for m in disp.logs), disp.logs[-3:])
    finally:
        disp.aufraeumen()


def einstellungen(ctx):
    pg = ctx.new_page()
    pg.goto(BASE + "/dashboard?settings=raumdisplay")
    pg.wait_for_selector(".hk-rd-card", timeout=15000)
    karten = {pg.locator(".hk-rd-card").nth(i).get_attribute("aria-label"): pg.locator(".hk-rd-card").nth(i).locator(".hk-rd-meta").inner_text()
              for i in range(pg.locator(".hk-rd-card").count())}
    pg.close()
    return karten


def main():
    cleanup()
    auth.create_user(A, PW, "Raum E2E")
    snap = {k: dict(auth.settings(fresh=True).get(k) or {}) if k == "raum" else auth.settings(fresh=True).get(k) for k in ("raum", "allowed_hosts")}
    auth.save_setting("raum", dict(snap["raum"] or auth.DEFAULTS["raum"], enabled=True, groups=[], api_key=""))
    auth.save_setting("allowed_hosts", ", ".join(x for x in ((snap["allowed_hosts"] or "").split(",") + ["127.0.0.1"]) if x.strip()))
    time.sleep(5.6)
    try:
        with sync_playwright() as p:
            b = p.chromium.launch()
            try:
                run(b)
            finally:
                b.close()
    finally:
        cleanup()
        auth.save_setting("raum", snap["raum"] or auth.DEFAULTS["raum"])
        auth.save_setting("allowed_hosts", snap["allowed_hosts"] or "")
    n = len(RA.res)
    print(f"{sum(RA.res)}/{n} ok")
    print("ALLES GRUEN" if all(RA.res) else "FEHLER")
    sys.exit(0 if all(RA.res) else 1)


if __name__ == "__main__":
    main()
