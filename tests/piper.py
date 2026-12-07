"""Ersatzstimme Piper (Bugs-DB 3261): Download der Stimme, Sperre, Admin-Schalter.

Die Reihe startet eine Attrappe der Quelle (HuggingFace) auf Loopback (SAGA_PIPER_TEST_URL=http://127.0.0.1:18297, innen.sh setzt
es auch fuer den Server). Der Download im Prozess der Reihe (saga/server_piper.py) wird mit kleinen Dateien und passenden
Pruefsummen geprueft; der Server selbst bekommt in den Admin-Tests die echte (viel groessere) Festlegung und scheitert deshalb
an der Groesse bzw. Pruefsumme - genau das wird dort geprueft (nie Netz nach aussen).

Prueft:
- Download mit richtiger Pruefsumme -> bereit, beide Dateien da, kein .teil; Weiterleitung auf denselben Host (relativ) geht.
- falsche Pruefsumme -> Fehler "pruefsumme", keine Datei, kein .teil; Abbruch mitten im Inhalt -> Fehler, keine halbe Datei;
  404 -> "http"; zu grosse Datei -> "groesse"; Weiterleitung auf fremden Host -> "quelle".
- Sperre: zweiter Start waehrend des Laufs -> "laeuft", genau ein Abruf bei der Quelle (Doppelklick); gehaltene Sperrdatei
  (anderer Prozess) -> "laeuft", Zustand "laedt"; Loeschen waehrend des Laufs verweigert, danach moeglich.
- Zustaende aus | fehlt | laedt | bereit | fehler und Fortschritt in Prozent.
- Admin-Routen (Port ADMIN): Status ohne Anmeldung 401, Nicht-Admin 401; POST ohne CSRF aendert nichts; Einschalten speichert
  echo_piper.enabled, startet den Download (im Server: scheitert an der Festlegung -> Fehler sichtbar, nichts auf der Platte);
  Ausschalten; Loeschen; Seite zeigt Zustand und Fehler.
Aufruf (Testumgebung): tools/testumgebung/umgebung.sh lauf server <slot> piper.py"""
import hashlib
import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ki as K  # noqa: E402

import auth  # noqa: E402
from saga import server_piper as sp  # noqa: E402

PORT = 18297
ADM, NU = "pi-admin", "pi-nutzer"
res = K.res
INHALT = {".onnx": os.urandom(5000), ".onnx.json": b'{"audio": {"sample_rate": 22050}}'}
modus = {"m": "ok", "pause": 0.0}
abrufe = []
abruf_lock = threading.Lock()


def ok(n, c, info=""):
    K.ok(n if c else f"{n} -- {str(info)[:600]}", c)


class Q(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _senden(self, body, laenge=None, cut=False):
        self.send_response(200)
        self.send_header("Content-Length", str(len(body) if laenge is None else laenge))
        self.end_headers()
        self.wfile.write(body[:len(body) // 2] if cut else body)
        self.wfile.flush()
        if cut:
            self.close_connection = True

    def do_GET(self):
        pfad = urllib.parse.urlsplit(self.path).path
        with abruf_lock:
            abrufe.append(pfad)
        if pfad.startswith("/real/"):
            pfad = pfad[5:]
        ext = next((e for e in (".onnx.json", ".onnx") if pfad.endswith(e)), None)
        m = modus["m"]
        if ext is None or not pfad.startswith("/" + sp.STIMME):
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
        if modus["pause"]:
            time.sleep(modus["pause"])
        body = INHALT[ext]
        if m == "404":
            self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers()
        elif m == "falsch":
            self._senden(bytes([body[0] ^ 1]) + body[1:])
        elif m == "abbruch":
            self._senden(body, cut=True)
        elif m == "gross":
            self._senden(body + b"x")
        elif m == "fremd":
            self.send_response(302); self.send_header("Location", "http://example.org/x"); self.send_header("Content-Length", "0"); self.end_headers()
        elif m == "weiter" and not self.path.startswith("/real/"):
            self.send_response(302); self.send_header("Location", "/real" + pfad); self.send_header("Content-Length", "0"); self.end_headers()
        else:
            self._senden(body)


class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def warte(fn, frist=15.0):
    t0 = time.time()
    while time.time() - t0 < frist:
        r = fn()
        if r:
            return r
        time.sleep(0.05)
    return None


def fertig():
    return warte(lambda: not sp._dl["laeuft"] and not sp._fremd_laeuft(), 15)


def dateien(ordner):
    return sorted(os.listdir(ordner)) if os.path.isdir(ordner) else []


def lauf(m, pause=0.0):
    """Download mit Modus m abwarten -> status()."""
    modus.update(m=m, pause=pause)
    sp._dl.update(fehler=None)
    r = sp.starten()
    fertig()
    return r, sp.status()


def teil_download(ordner):
    sp.STATE_DIR = ordner
    sp.DATEIEN = tuple((e, hashlib.sha256(b).hexdigest(), len(b)) for e, b in sorted(INHALT.items(), key=lambda x: len(x[1])))
    auth.save_setting("echo_piper", {"enabled": True})
    pdir = sp.ordner()
    ok("ohne Download: Zustand 'fehlt' (an, keine Stimme), nicht aktiv", sp.status()["zustand"] == "fehlt" and not sp.aktiv(), sp.status())
    auth.save_setting("echo_piper", {"enabled": False})
    ok("aus und keine Stimme: Zustand 'aus'", sp.status()["zustand"] == "aus")
    auth.save_setting("echo_piper", {"enabled": True})
    # richtige Pruefsumme
    r, st = lauf("ok")
    ok(f"Download mit richtiger Pruefsumme: gestartet, danach bereit ({r}, {st['zustand']})", r == "gestartet" and st["zustand"] == "bereit"
       and st["prozent"] == 100, st)
    ok(f"beide Dateien da, kein .teil, kein halbes ({dateien(pdir)})", sorted(x for x in dateien(pdir) if not x.startswith(".")) ==
       sorted(sp.STIMME + e for e in INHALT), dateien(pdir))
    ok("Dateien haben den Inhalt der Quelle", all(open(os.path.join(pdir, sp.STIMME + e), "rb").read() == b for e, b in INHALT.items()))
    ok("aktiv() = Schalter an + Stimme da", sp.aktiv() is True)
    ok("erneuter Start bei vorhandener Stimme: 'bereit', kein Abruf mehr", (lambda n: sp.starten() == "bereit" and len(abrufe) == n)(len(abrufe)))
    auth.save_setting("echo_piper", {"enabled": False})
    ok("Schalter aus: nicht aktiv, Datei bleibt (Zustand 'aus')", not sp.aktiv() and sp.status()["zustand"] == "aus" and sp.stimme_da())
    auth.save_setting("echo_piper", {"enabled": True})
    ok("Loeschen: Dateien weg, Zustand 'fehlt'", sp.loeschen() and sp.status()["zustand"] == "fehlt"
       and not [x for x in dateien(pdir) if not x.startswith(".")])
    # Weiterleitung auf denselben Host
    r, st = lauf("weiter")
    ok(f"Weiterleitung (relativ, gleicher Host) wird gefolgt: bereit ({st['zustand']}, {st['fehler']})", st["zustand"] == "bereit", st)
    sp.loeschen()
    # falsche Pruefsumme
    r, st = lauf("falsch")
    ok(f"falsche Pruefsumme: Fehler 'pruefsumme' ({st['zustand']}, {st['fehler']})", st["zustand"] == "fehler" and st["fehler"] == "pruefsumme", st)
    ok(f"... keine Datei und kein .teil ({dateien(pdir)})", not [x for x in dateien(pdir) if not x.startswith(".")], dateien(pdir))
    ok("... nicht aktiv", not sp.aktiv())
    # Abbruch mitten im Inhalt
    r, st = lauf("abbruch")
    ok(f"Abbruch mitten im Inhalt: Fehler ({st['fehler']}), keine halbe Datei ({dateien(pdir)})",
       st["zustand"] == "fehler" and st["fehler"] in ("verbindung", "groesse") and not [x for x in dateien(pdir) if not x.startswith(".")], st)
    r, st = lauf("404")
    ok(f"404 bei der Quelle: Fehler 'http' ({st['fehler']})", st["fehler"] == "http", st)
    r, st = lauf("gross")
    ok(f"zu grosse Datei: Fehler 'groesse' ({st['fehler']})", st["fehler"] == "groesse" and not [x for x in dateien(pdir) if not x.startswith(".")], st)
    r, st = lauf("fremd")
    ok(f"Weiterleitung auf fremden Host: Fehler 'quelle' ({st['fehler']})", st["fehler"] == "quelle", st)
    # Sperre gegen doppelten Start
    n0 = len(abrufe)
    modus.update(m="ok", pause=0.6)
    sp._dl.update(fehler=None)
    a, b = sp.starten(), sp.starten()
    z = sp.status()
    ok(f"Doppelstart: erster 'gestartet', zweiter 'laeuft' ({a}, {b}), Zustand laedt ({z['zustand']})", (a, b) == ("gestartet", "laeuft") and z["zustand"] == "laedt", z)
    ok("Loeschen waehrend des Laufs verweigert", sp.loeschen() is False)
    fertig()
    ok(f"genau ein Abruf je Datei trotz zwei Starts ({len(abrufe) - n0})", len(abrufe) - n0 == len(INHALT), abrufe[n0:])
    ok("... danach bereit", sp.status()["zustand"] == "bereit")
    sp.loeschen()
    # Sperrdatei von einem anderen Prozess gehalten
    import fcntl
    os.makedirs(pdir, exist_ok=True)
    fd = os.open(sp._sperrdatei(), os.O_CREAT | os.O_RDWR)
    fcntl.flock(fd, fcntl.LOCK_EX)
    n0 = len(abrufe)
    a = sp.starten()
    ok(f"Sperrdatei gehalten (anderer Prozess): Start -> 'laeuft', Zustand 'laedt', kein Abruf ({a}, {sp.status()['zustand']})",
       a == "laeuft" and sp.status()["zustand"] == "laedt" and len(abrufe) == n0, sp.status())
    fcntl.flock(fd, fcntl.LOCK_UN)
    os.close(fd)
    modus.update(m="ok", pause=0.0)
    ok("Sperre frei: Start moeglich", sp.starten() == "gestartet")
    fertig()
    sp.loeschen()


def admin_teil(adm_ok, adm_nu):
    import http.client
    ad = K.AD_

    def roh(m, p, cookie=None, body=None):
        c = http.client.HTTPConnection(ad.hostname, ad.port, timeout=30)
        h = {"Accept-Language": "de", "Content-Type": "application/x-www-form-urlencoded"}
        if cookie:
            h["Cookie"] = "hk_admin=" + cookie
        c.request(m, p, body=body, headers=h)
        r = c.getresponse()
        d = r.read().decode("utf-8", "replace")
        c.close()
        return r.status, d

    st, _ = roh("GET", "/settings/ai/piper/status")
    ok(f"Status ohne Anmeldung -> 401 ({st})", st == 401)
    st, _ = roh("GET", "/settings/ai/piper/status", adm_nu.cookie)
    ok(f"Status mit Nicht-Admin -> 401 ({st})", st == 401)
    st, _ = roh("POST", "/settings/ai/piper", adm_nu.cookie, "csrf=" + adm_nu.tok + "&action=save&enabled=1")
    ok(f"Schalten als Nicht-Admin: keine Aenderung ({st})", st in (303, 401, 403) and not auth.settings(fresh=True)["echo_piper"]["enabled"])
    # ohne CSRF
    st, _ = roh("POST", "/settings/ai/piper", adm_ok.cookie, "action=save&enabled=1")
    ok(f"ohne CSRF-Token: keine Aenderung ({st})", st in (303, 400, 403) and not auth.settings(fresh=True)["echo_piper"]["enabled"])
    st, _ = roh("POST", "/settings/ai/piper", adm_ok.cookie, "csrf=falsch&action=save&enabled=1")
    ok("falsches CSRF-Token: keine Aenderung", not auth.settings(fresh=True)["echo_piper"]["enabled"])
    s, j = adm_ok.go("/settings/ai/piper/status")
    d = json.loads(j)
    ok(f"Status als Admin: JSON mit Zustand, Fortschritt, Programmfeld ({d.get('zustand')})", s == 200 and d.get("zustand") == "aus"
       and "prozent" in d and "programm" in d and d.get("name") == sp.STIMME, j[:300])
    s, html = adm_ok.go("/settings/ai")
    ok("Seite zeigt die Karte 'Ersatzstimme Piper (lokal)' mit Haken, ohne Stimme-loeschen-Knopf", 'id="piper"' in html and "Ersatzstimme Piper einschalten" in html
       and 'value="loeschen"' not in html)
    # Einschalten: speichert, startet den Download; der Server hat die echte Festlegung (63 MB) -> Attrappe liefert kleine Datei
    modus.update(m="ok", pause=0.0)
    s, _ = adm_ok.go("/settings/ai/piper", {"action": "save", "enabled": "1"})
    ok(f"Einschalten (mit CSRF): 303 ({s})", s == 303)
    ok("echo_piper.enabled gespeichert", auth.settings(fresh=True)["echo_piper"]["enabled"] is True)

    def zustand():
        d = json.loads(adm_ok.go("/settings/ai/piper/status")[1])
        return d if d["zustand"] != "laedt" else None
    d = warte(zustand, 25)
    ok(f"Download im Server scheitert an der Festlegung, Fehler sichtbar im Status ({d and d.get('zustand')}, {d and d.get('fehler')})",
       bool(d) and d["zustand"] == "fehler" and d["fehler"] in ("groesse", "pruefsumme", "http", "verbindung"), d)
    s, html = adm_ok.go("/settings/ai")
    ok("Seite zeigt 'Download gescheitert' mit Grund und den Knopf 'Stimme laden'", "Download gescheitert" in html and 'value="laden"' in html, html[html.find('id="piper"'):][:900])
    ok("Meldung 'Gespeichert. Die Stimme wird geladen' erschien nach dem Einschalten (Sitzung)", "Die Stimme wird geladen" in html or "Gespeichert" in html)
    pd = os.path.join(os.environ.get("STATE_DIR", "/var/lib/saga"), "piper")
    ok(f"auf der Platte nichts Halbes ({dateien(pd)})", not [x for x in dateien(pd) if not x.startswith(".")], dateien(pd))
    # erneut laden ('laden')
    s, _ = adm_ok.go("/settings/ai/piper", {"action": "laden"})
    ok(f"'Stimme laden' erneut: 303 ({s})", s == 303)
    warte(zustand, 25)
    # Ausschalten
    s, _ = adm_ok.go("/settings/ai/piper", {"action": "save"})
    ok("Ausschalten (Haken weg): enabled False", s == 303 and auth.settings(fresh=True)["echo_piper"]["enabled"] is False)
    # Loeschen ohne Stimme: ok, Meldung
    s, _ = adm_ok.go("/settings/ai/piper", {"action": "loeschen"})
    s2, html = adm_ok.go("/settings/ai")
    ok("Loeschen ohne Stimme: keine Fehlerseite", s == 303 and s2 == 200)


def main():
    pv = auth.settings(fresh=True).get("echo_piper") or {}
    ordner0 = sp.STATE_DIR, sp.DATEIEN
    srv = Srv(("127.0.0.1", PORT), Q)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp(prefix="piper-test-")
    try:
        for u in (ADM, NU):
            if auth.get_user(u):
                from saga.userdata import delete_user_data
                delete_user_data(u, drop_user=True)
            auth.create_user(u, K.PW, u, is_admin=(u == ADM))
        auth.save_setting("echo_piper", {"enabled": False})
        time.sleep(K.WAIT)
        os.environ[sp.TEST_URL_ENV] = f"http://127.0.0.1:{PORT}"
        teil_download(tmp)
        sp.STATE_DIR, sp.DATEIEN = ordner0
        auth.save_setting("echo_piper", {"enabled": False})
        time.sleep(K.WAIT)
        admin_teil(K.Admin(ADM), K.Admin(NU))
    finally:
        sp.STATE_DIR, sp.DATEIEN = ordner0
        srv.shutdown()
        auth.save_setting("echo_piper", {"enabled": bool(pv.get("enabled"))})
        from saga.userdata import delete_user_data
        for u in (ADM, NU):
            if auth.get_user(u):
                delete_user_data(u, drop_user=True)
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\nErsatzstimme Piper (3261) {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER", flush=True)
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
