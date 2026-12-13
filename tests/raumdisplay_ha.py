"""Raumdisplay: Home-Assistant-Anbindung im Konto und HA-Freigaben je Display (Bugs-DB 2960, saga/raum_ha.py).

Prueft (HTTP gegen HK_TEST_BASE, dazu im Prozess SagaHa gegen dieselbe Datenbank; HA-Attrappe auf Loopback im Testprozess,
eine zweite Attrappe leitet nur weiter):
- Adresse: nur http(s)://host[:port] ohne Pfad/Zugangsdaten; interne Adresse ohne Admin-Freigabe -> 403 ha_intern (auch
  10.x); http an eine oeffentliche Adresse -> 400 ha_http_oeffentlich (SAGA_HA_TEST_PUBLIC=127.0.0.3 gilt als oeffentlich),
  https dorthin geht; 0.0.0.0 nie; http an eine freigegebene private Adresse geht, mit einmaligem Hinweis "unverschluesselt".
- Verbindung testen: nur /api/, /api/config, /api/template (fester Inhalt) - Version, Admin-Hinweis (Admin-Token: ja,
  Benutzer-Token: nein), Hinweise quittierbar (einmal); neuer Token setzt den Admin-Hinweis zurueck.
- Weiterleitung -> 502 ha_weiterleitung, das Ziel bekommt nichts; zu grosse Antwort -> ha_zu_gross.
- Auswahl (/api/settings/ha/entitaeten): nur Freigebbares - Schloss, Alarm, Kamera, Garage/Tor (device_class und Name),
  Skript, Automation, Button, Szene mit Schloss oder ohne Mitgliederliste fehlen.
- Freigaben je Display: jede gesperrte Domaene, fremder Dienst, homeassistant.restart, unbekannte Entitaet, Szene mit
  Schloss -> 400, nichts gespeichert; gueltige werden mit device_class aus HA gespeichert.
- Ausfuehren (SagaHa): freigegebene Aktion ruft genau POST /api/services/<d>/<s> {"entity_id"}; nicht freigegebene,
  von Hand in die Datenbank geschriebene gesperrte, Szene, die nachtraeglich ein Schloss enthaelt, Abdeckung, die
  nachtraeglich Garage ist -> abgelehnt ohne Dienstaufruf; Anzeige liefert Wert und Einheit.
- Pinning: Verbindung nur an gepinnte Adressen; Admin-Freigabe entzogen -> gesperrt.
- Adresse geaendert (Schema, Host, Port) ohne neuen Token -> 400 ha_token_neu, nichts gespeichert, keine Anfrage; :80/:443
  dazu oder weg ist keine Aenderung; mit neuem Token geht es; _speichern verwirft den Token als Rueckhalt. Name, der privat und
  oeffentlich aufloest, mit http -> http_gemischt. Mitglieder: ein Client je Ausfuehrung, Gesamtbudget (sonst Grund zeit).
- Konten: ein anderes Konto sieht weder Anbindung noch Freigaben noch Entitaeten und kann nichts ausloesen.
- Token: in keiner Antwort, nicht im Klartext in der Datenbank, nicht im Server-Log (SAGA_SERVER_LOG); Token loeschen.
Wegwerf-Konten rha-*, raeumt auf, stellt allowed_hosts und raum wieder her."""
import base64
import http.client
import http.server
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.parse

from itsdangerous import TimestampSigner

import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-HA-123"
A, BB = "rha-anna", "rha-bert"
TOK_ADMIN = "hatest-admin-" + secrets.token_hex(24)
TOK_USER = "hatest-user-" + secrets.token_hex(24)
TOK_B = "hatest-bert-" + secrets.token_hex(24)
PUB = os.environ.get("SAGA_HA_TEST_PUBLIC", "").split(",")[0].strip()
res = []
ANTWORTEN = []                                          # alle Antworttexte (Token darf nirgends stehen)


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:400]}"), flush=True)


def skip(n):
    print("SKIP", n, flush=True)


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None, xsaga=True):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de"}
    if xsaga:
        h["X-Saga"] = "1"
    if isinstance(who, str) and who.startswith("sgr_"):
        h["Authorization"] = "Bearer " + who
    elif who:
        h["Cookie"] = "saga=" + ck(who)
    data = None
    if body is not None or m in ("POST", "PUT", "PATCH"):
        data, h["Content-Type"] = json.dumps({} if body is None else body).encode(), "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    raw = r.read().decode("utf-8", "replace")
    c.close()
    ANTWORTEN.append(raw)
    try:
        d = json.loads(raw)
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}, raw


def code(d):
    return d.get("code") if isinstance(d, dict) else None


# --- HA-Attrappe -------------------------------------------------------------------------------------------------------
def st(eid, state="on", **attr):
    return {"entity_id": eid, "state": state, "attributes": attr, "last_changed": "2026-12-03T10:00:00+00:00"}


STATES = {}
CALLS = []                                              # (methode, pfad, token-art, body)
BEREICHE = {}                                           # entity_id -> HA-Bereich (area_name im Template, 3356); leer: Attrappe antwortet "ok"
MODUS = {"gross": False, "langsam": {}, "tot": False, "post_langsam": 0,   # langsam: entity_id -> Sekunden Verzoegerung; tot:
         "post_fehler": {}, "post_langsam_e": {}, "get_fehler": {}}
# Attrappe antwortet nicht; post_langsam: Dienstaufruf kommt an (CALLS), die Antwort erst nach so vielen Sekunden (3080)
# 3368: post_fehler/get_fehler: entity_id -> HTTP-Status (HA-Fehler beim Dienst bzw. beim Zustand), post_langsam_e: entity_id ->
# Sekunden (nur der Dienstaufruf dieser Entitaet antwortet spaet)
UEBERSPRUNGEN = []                                      # 3368: Dienstaufrufe an Entitaeten mit Zustand "unavailable" (HA: still uebersprungen)


def reset_states():
    STATES.clear()
    for s in (st("light.kueche", friendly_name="Küchenlicht"), st("switch.kaffee", friendly_name="Kaffeemaschine"),
              st("switch.garagentor", friendly_name="Garagentor"), st("switch.hof", friendly_name="Hoftor Öffner"),
              st("cover.rollladen", "open", friendly_name="Rollladen", device_class="shutter"),
              st("cover.garage", "closed", friendly_name="Garage", device_class="garage"),
              st("cover.einfahrt", "closed", friendly_name="Einfahrt", device_class="gate"),
              st("cover.haustuer", "closed", friendly_name="Haustür", device_class="door"),
              st("lock.haustuer", "locked", friendly_name="Haustür"), st("alarm_control_panel.haus", "armed_away"),
              st("camera.flur", "idle"), st("script.alles", "off"), st("automation.morgen", "on"),
              st("button.neustart", "unknown", device_class="restart"), st("input_button.klingel", "unknown"),
              st("scene.kochen", "unknown", friendly_name="Kochen", entity_id=["light.kueche", "switch.kaffee"]),
              st("scene.nacht", "unknown", friendly_name="Nacht", entity_id=["light.kueche", "lock.haustuer"]),
              st("scene.hue", "unknown", friendly_name="Hue-Szene"),
              st("sensor.temp", "21.5", friendly_name="Temperatur", unit_of_measurement="°C", device_class="temperature"),
              st("binary_sensor.tuer", "off", device_class="door"), st("weather.home", "sunny", temperature=4, humidity=80),
              st("person.anna", "home"),
              # Gruppen (Befund 1 der Pruefung): Mitglieder werden wie bei Szenen geprueft, rekursiv bis Tiefe 2
              st("light.flur", friendly_name="Flurlicht"),
              st("light.alle", friendly_name="Alle Lichter", entity_id=["light.kueche", "light.flur"]),
              st("light.tief", friendly_name="Noch tiefer", entity_id=["light.alle"]),
              st("cover.alle", "open", friendly_name="Alle Rollos", entity_id=["cover.garage", "cover.rollladen"]),
              st("cover.rollos", "open", friendly_name="Rollo-Gruppe", entity_id=["cover.rollladen"]),
              st("switch.relais_2", friendly_name="Haustür"),
              st("switch.eingang", friendly_name="Eingang", entity_id=["switch.kaffee", "switch.relais_2"]),
              st("group.schloesser", "locked", entity_id=["lock.haustuer"]),
              st("group.licht", "on", entity_id=["light.kueche"]),
              st("scene.mitgruppe", "unknown", friendly_name="Mit Gruppe", entity_id=["light.kueche", "group.schloesser"]),
              st("scene.lichtgruppe", "unknown", friendly_name="Lichtgruppe", entity_id=["light.alle"]),
              st("scene.zutief", "unknown", friendly_name="Zu tief", entity_id=["light.tief"]),
              st("scene.unbekannt", "unknown", friendly_name="Unbekannt", entity_id=["light.kueche", "light.gibtsnicht"]),
              st("sensor.alarmanlage", "armed", friendly_name="Alarmanlage Status"),
              st("sensor.schloss_status", "locked", friendly_name="Haustür Schloss")):
        STATES[s["entity_id"]] = s


class Fake(http.server.BaseHTTPRequestHandler):
    redirect_to = None

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
        except (BrokenPipeError, ConnectionResetError):  # Saga hat wegen Zeitbudget schon aufgelegt
            pass

    def _handle(self, m):
        if MODUS["tot"]:                                # HA haengt/stirbt: Verbindung zu ohne Antwort
            self.close_connection = True
            return
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        auth_h = self.headers.get("Authorization") or ""
        art = {"Bearer " + TOK_ADMIN: "admin", "Bearer " + TOK_USER: "user", "Bearer " + TOK_B: "bert"}.get(auth_h, "fremd")
        CALLS.append((m, self.path, art, body.decode("utf-8", "replace"), self.server.server_port))
        if self.redirect_to:
            self.send_response(302)
            self.send_header("Location", self.redirect_to + self.path)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if art == "fremd":
            return self._send(401, {"message": "401: Unauthorized"})
        p = self.path
        if m == "GET" and p == "/api/":
            if MODUS["gross"]:
                return self._send(200, b'{"message": "' + b"x" * 300000 + b'"}')
            return self._send(200, {"message": "API running."})
        if m == "GET" and p == "/api/config":
            return self._send(200, {"version": "2026.12.0", "latitude": 52.0, "location_name": "Test"})
        if m == "POST" and p == "/api/template":
            if art != "admin":
                return self._send(401, {"message": "401: Unauthorized"})
            if BEREICHE and "area_name" in body.decode("utf-8", "replace"):
                eids = re.findall(r"'([a-z_]+\.[a-z0-9_]+)': area_name", json.loads(body or b"{}").get("template", ""))
                return self._send(200, json.dumps({e: BEREICHE.get(e, "") for e in eids}).encode(), "text/plain")
            return self._send(200, b"ok", "text/plain")
        if m == "GET" and p == "/api/states":
            return self._send(200, list(STATES.values()))
        if m == "GET" and p.startswith("/api/states/"):
            time.sleep(MODUS["langsam"].get(p[len("/api/states/"):], 0))
            if p[len("/api/states/"):] in MODUS["get_fehler"]:
                return self._send(MODUS["get_fehler"][p[len("/api/states/"):]], {"message": "Fehler"})
            s = STATES.get(p[len("/api/states/"):])
            return self._send(200, s) if s else self._send(404, {"message": "Entity not found."})
        if m == "POST" and p.startswith("/api/services/"):
            time.sleep(MODUS["post_langsam"])
            try:
                eid = json.loads(body or b"{}").get("entity_id")
            except (ValueError, AttributeError):
                eid = None
            eid = eid if isinstance(eid, str) else ""
            time.sleep(MODUS["post_langsam_e"].get(eid, 0))
            if eid in MODUS["post_fehler"]:             # HA: HomeAssistantError im Dienst -> 500 mit Meldung (api/__init__.py:465-467)
                return self._send(MODUS["post_fehler"][eid], {"message": "Fehler im Dienst"})
            if (STATES.get(eid) or {}).get("state") == "unavailable":
                # 3368, wie HA 2026.11.3: entity_service_call nimmt nur verfuegbare Entitaeten (helpers/service.py:743), ohne Treffer
                # still None (Z. 791-797); REST antwortet 200 mit der Liste geaenderter Zustaende - leer (api/__init__.py:476)
                UEBERSPRUNGEN.append(eid)
            return self._send(200, [])
        return self._send(404, {"message": "Not found"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def start_fake(redirect_to=None):
    cls = type("FakeR" if redirect_to else "FakeH", (Fake,), {"redirect_to": redirect_to})
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), cls)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def services(since=0):
    return [c for c in CALLS[since:] if c[0] == "POST" and c[1].startswith("/api/services/")]


# --- Hilfen ------------------------------------------------------------------------------------------------------------
def ha_put(u, body):
    return call("PUT", "/api/settings/ha", u, body)


def fg_put(u, did, body):
    return call("PUT", f"/api/settings/raum/{did}/ha", u, body)


def einst_of(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    return (r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")) if r else None


def set_einst(did, teil):
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?",
                  (json.dumps(teil), did))


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rha-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rha-%'")


def de(fn, *a):
    """fn(*a) mit deutscher Oberflaeche (Saetze aus raum_ki/raum_ha im Testprozess)."""
    from saga import i18n
    tok = i18n.set_lang("de")
    try:
        return fn(*a)
    finally:
        i18n._cur.reset(tok)


def hosts(extra):
    """allowed_hosts setzen (Ausgangswert + extra) und warten, bis der Server ihn sieht (5 s Zwischenspeicher)."""
    auth.save_setting("allowed_hosts", ", ".join([h for h in (BASE_HOSTS, extra) if h]))
    time.sleep(5.6)


# --- Ablauf ------------------------------------------------------------------------------------------------------------
def run():
    from saga import raum, raum_ha
    ha = raum_ha.SagaHa()
    reset_states()
    f1 = start_fake()
    P1 = f1.server_port
    f2 = start_fake(redirect_to=f"http://127.0.0.1:{P1}")
    P2 = f2.server_port
    f3 = start_fake()                                   # zweite echte Attrappe: neue Adresse (Token folgt nicht)
    P3 = f3.server_port
    U1 = f"http://127.0.0.1:{P1}"
    U1_LOG[0] = U1

    # --- Grundzustand, Zugang ---
    s, d, _ = call("GET", "/api/settings/ha", A)
    ok("GET ohne Anbindung: leer, nicht eingerichtet", s == 200 and d.get("url") == "" and d["token"]["gesetzt"] is False
       and d["eingerichtet"] is False and d["darf"] is True, d)
    s, _, _ = call("GET", "/api/settings/ha", A, xsaga=False)
    ok("ohne X-Saga -> 401", s == 401, s)
    did, dtok = raum.anlegen(A, "Kueche", "Kueche")
    s, d, _ = call("GET", "/api/settings/ha", dtok)
    ok("Display-Token (sgr_) an /api/settings/ha -> 403 raum_scope", s == 403 and code(d) == "raum_scope", (s, d))

    # --- Adresse: Form und Netz-Regeln ---
    for u in ("ftp://127.0.0.1", f"http://anna:geheim@127.0.0.1:{P1}", f"{U1}/api", f"{U1}/?x=1", "http://", "homeassistant",
              "http://127.0.0.1:99999", "http://ha example.test"):
        s, d, _ = ha_put(A, {"url": u, "token": TOK_ADMIN})
        ok(f"Adresse {u!r} -> 400 ha_url", s == 400 and code(d) == "ha_url", (s, d))
    s, d, _ = ha_put(A, {"url": "http://0.0.0.0:8123", "token": TOK_ADMIN})
    ok("0.0.0.0 -> 400 ha_ziel", s == 400 and code(d) == "ha_ziel", (s, d))
    s, d, _ = ha_put(A, {"url": "http://10.20.30.40", "token": TOK_ADMIN})
    ok("private Adresse ohne Admin-Freigabe (10.x) -> 403 ha_intern", s == 403 and code(d) == "ha_intern", (s, d))
    s, d, _ = ha_put(A, {"url": U1, "token": TOK_ADMIN})
    ok("Loopback ohne Admin-Freigabe -> 403 ha_intern", s == 403 and code(d) == "ha_intern", (s, d))
    with connect() as c:
        ok("abgelehnt: nichts gespeichert", c.execute("SELECT COUNT(*) FROM user_ha WHERE uid=?", (A,)).fetchone()[0] == 0)
    if PUB:
        s, d, _ = ha_put(A, {"url": f"http://{PUB}:{P1}", "token": TOK_ADMIN})
        ok("http an oeffentliche Adresse -> 400 ha_http_oeffentlich", s == 400 and code(d) == "ha_http_oeffentlich", (s, d))
        s, d, _ = ha_put(A, {"url": f"https://{PUB}:8443"})
        ok("https an oeffentliche Adresse geht (ohne Hinweis)", s == 200 and d["unverschluesselt"] is False
           and d["hinweise"]["http"] is False, (s, d))
        # Pruefung 2, Befund 2: Name loest privat UND oeffentlich auf (z. B. private IPv4 plus globale IPv6)
        lookup_orig = raum_ha.netguard.lookup
        raum_ha.netguard.lookup = lambda h, p, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", p)),
                                                     (socket.AF_INET, socket.SOCK_STREAM, 6, "", (PUB, p))]
        try:
            try:
                raum_ha.ziel_pruefen("http://ha.example.test")
                g = None
            except raum_ha.HaFehler as ex:
                g = ex.grund
        finally:
            raum_ha.netguard.lookup = lookup_orig
        ok("gemischt privat/oeffentlich mit http -> http_gemischt, eigene Meldung (400)", g == "http_gemischt"
           and "IPv4" in raum_ha._meldung(g) and raum_ha._STATUS[g] == 400, g)
    else:
        skip("http an oeffentliche Adresse (SAGA_HA_TEST_PUBLIC fehlt)")
    ok("Freigabe-Liste noch ohne Loopback", not raum_ha.admin_frei("127.0.0.1", P1))
    s, d, _ = ha_put(A, {"url": "http://10.20.30.40:8123"})
    ok("Port beliebig, aber 10.x weiter ohne Freigabe -> 403", s == 403 and code(d) == "ha_intern", (s, d))

    hosts(f"127.0.0.1:{P1}")                             # nur dieser Port freigegeben

    s, d, _ = ha_put(A, {"url": f"http://127.0.0.1:{P2}", "token": TOK_ADMIN})
    ok("anderer Port desselben Hosts nicht freigegeben -> 403", s == 403 and code(d) == "ha_intern", (s, d))
    s, d, raw = ha_put(A, {"url": U1 + "/", "token": "  " + TOK_ADMIN + "  "})
    ok("http an freigegebene private Adresse: gespeichert, normalisiert, Hinweis unverschluesselt",
       s == 200 and d["url"] == U1 and d["unverschluesselt"] and d["hinweise"]["http"] is True and d["token"]["gesetzt"]
       and d["eingerichtet"] is True, (s, d))
    ok("Antwort ohne Token", TOK_ADMIN not in raw and "token_enc" not in raw)
    s, d, _ = ha_put(A, {"token": "kurz"})
    ok("Token zu kurz -> 400", s == 400 and code(d) == "ha_token_ungueltig", (s, d))
    with connect() as c:
        r = c.execute("SELECT token_enc, pinned_ips FROM user_ha WHERE uid=?", (A,)).fetchone()
    ok("Datenbank: Token nur verschluesselt, Adresse gepinnt", r and TOK_ADMIN not in r[0] and len(r[0]) > 40
       and json.loads(r[1]) == ["127.0.0.1"], r and r[1])

    # --- Verbindung testen, Hinweise ---
    n0 = len(CALLS)
    s, d, raw = call("POST", "/api/settings/ha/test", A)
    pf = [(c[0], c[1]) for c in CALLS[n0:]]
    ok("Test: ok, Version, Admin erkannt, Admin-Hinweis", s == 200 and d.get("ok") is True and d["ha_version"] == "2026.12.0"
       and d["ist_admin"] is True and d["hinweise"]["admin"] is True, (s, d))
    ok("Test: nur feste Pfade", pf == [("GET", "/api/"), ("GET", "/api/config"), ("POST", "/api/template")], pf)
    ok("Test: Template-Inhalt fest", json.loads(CALLS[-1][3]) == {"template": "ok"}, CALLS[-1][3])
    ok("Test: Token kam als Bearer an", all(c[2] == "admin" for c in CALLS[n0:]))
    s, d, _ = call("POST", "/api/settings/ha/hinweis", A, {"art": "http"})
    ok("Hinweis http quittiert", s == 200 and d["hinweise"]["http"] is False and d["hinweise"]["admin"] is True, d)
    s, d, _ = call("POST", "/api/settings/ha/hinweis", A, {"art": "admin"})
    ok("Hinweis admin quittiert", s == 200 and d["hinweise"]["admin"] is False, d)
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    ok("erneuter Test: Hinweise bleiben quittiert (einmalig)", s == 200 and not d["hinweise"]["http"] and not d["hinweise"]["admin"], d)
    s, d, _ = call("POST", "/api/settings/ha/hinweis", A, {"art": "anders"})
    ok("Hinweis unbekannt -> 400", s == 400, s)
    s, d, _ = ha_put(A, {"token": TOK_USER})
    ok("neuer Token: Admin-Status unbekannt", s == 200 and d["ist_admin"] is None and d["hinweise"]["http"] is False, d)
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    ok("Benutzer-Token: kein Admin, kein Admin-Hinweis", s == 200 and d["ist_admin"] is False and d["hinweise"]["admin"] is False, d)
    s, d, _ = ha_put(A, {"token": TOK_ADMIN})
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    ok("wieder Admin-Token: Hinweis erscheint erneut", d.get("ist_admin") is True and d["hinweise"]["admin"] is True, d)
    s, d, _ = ha_put(A, {"token": TOK_USER})
    MODUS["gross"] = True
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    MODUS["gross"] = False
    ok("zu grosse Antwort -> 502 ha_zu_gross", s == 502 and code(d) == "ha_zu_gross" and d.get("ok") is False, (s, d))

    # --- Auswahl ---
    s, d, raw = call("GET", "/api/settings/ha/entitaeten", A)
    ids = {x["entity_id"]: x for x in d.get("entitaeten") or []}
    ok("Auswahl: Licht mit Diensten", s == 200 and ids.get("light.kueche", {}).get("aktionen") == ["light.turn_on", "light.turn_off", "light.toggle"], d)
    ok("Auswahl: Szene ohne Gesperrtes", ids.get("scene.kochen", {}).get("aktionen") == ["scene.turn_on"])
    ok("Auswahl: Rollladen (shutter) freigebbar", bool(ids.get("cover.rollladen", {}).get("aktionen")))
    ok("Auswahl: Sensor/Wetter nur Anzeige", ids.get("sensor.temp", {}).get("anzeige") is True and ids["sensor.temp"]["aktionen"] == []
       and "weather.home" in ids)
    for eid in ("lock.haustuer", "alarm_control_panel.haus", "camera.flur", "script.alles", "automation.morgen", "button.neustart",
                "input_button.klingel", "switch.garagentor", "switch.hof",
                "scene.nacht", "scene.hue", "binary_sensor.tuer", "person.anna"):
        ok(f"Auswahl ohne {eid}", eid not in ids)
    ok("Auswahl: Tore/Tueren (garage, gate, door) sind sensibel, aber anhakbar (tor, nie Standard)",
       all(ids.get(e, {}).get("tor") is True and ids[e]["sensibel"] is True and ids[e]["standard"] == [] and ids[e]["aktionen"]
           for e in ("cover.garage", "cover.einfahrt", "cover.haustuer")), [ids.get(e) for e in ("cover.garage", "cover.einfahrt")])
    ok("Auswahl: gesperrt gezaehlt", d.get("gesperrt", 0) >= 13, d.get("gesperrt"))
    for eid in ("cover.alle", "switch.eingang", "switch.relais_2", "group.schloesser", "group.licht", "scene.mitgruppe",
                "scene.zutief", "scene.unbekannt", "sensor.alarmanlage", "sensor.schloss_status"):
        ok(f"Auswahl ohne Gruppe/Name {eid} (weder Aktion noch Anzeige)", eid not in ids, ids.get(eid))
    ok("harmlose Licht-Gruppe auch als Anzeige", ids.get("light.alle", {}).get("anzeige") is True, ids.get("light.alle"))
    for eid in ("light.alle", "cover.rollos", "scene.lichtgruppe"):
        ok(f"Auswahl mit harmloser Gruppe {eid}", bool(ids.get(eid, {}).get("aktionen")), ids.get(eid))
    # Namensfilter (Befund 2): nur Sicherheitsnetz, aber diese Namen muessen sitzen
    for n in ("Haustür", "Eingangstür", "Kellertür", "Frontdoor", "Torantrieb", "Pforte", "Hoftor", "Tor-Antrieb", "Gartentor",
              "Alarmanlage", "Garage", "Türöffner", "Gate"):
        ok(f"Namensfilter sperrt {n!r}", raum_ha._tor_name("switch.x", n))
    for n in ("Projektor", "Gateway LED", "Motor", "Monitor", "Ventilator", "Outdoor Licht", "Küchenlicht", "Kaffeemaschine",
              "Temperatur"):
        ok(f"Namensfilter laesst {n!r}", not raum_ha._tor_name("switch.x", n))
    ok("Pruefmuster mit fullmatch (kein abschliessendes \\n)", raum_ha._ENT_RX.fullmatch("light.kueche\n") is None
       and raum_ha._DIENST_RX.fullmatch("light.turn_on\n") is None and raum_ha._TOKEN_RX.fullmatch("x" * 30 + "\n") is None)

    # --- Freigaben je Display ---
    s, d, _ = call("GET", f"/api/settings/raum/{did}/ha", A)
    ok("Display: leer, Modus saga", s == 200 and d["ha_modus"] == "saga" and d["ha_aktionen"] == [] and d["eingerichtet"] is True, d)
    gut = {"ha_modus": "saga",
           "ha_aktionen": [{"name": "Licht an", "entity_id": "light.kueche", "dienst": "light.turn_on"},
                           {"name": "Kochen", "entity_id": "scene.kochen", "dienst": "scene.turn_on"},
                           {"name": "Rollladen zu", "entity_id": "cover.rollladen", "dienst": "cover.close_cover", "device_class": "garage"}],
           "ha_anzeigen": [{"name": "Temperatur", "entity_id": "sensor.temp"}]}
    s, d, _ = fg_put(A, did, gut)
    akt = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
    ok("Freigaben gespeichert (id, device_class aus HA statt vom Client)", s == 200 and len(akt) == 3
       and all(x["id"] for x in akt.values()) and akt["cover.rollladen"]["device_class"] == "shutter"
       and d["ha_anzeigen"][0]["entity_id"] == "sensor.temp", (s, d))
    e = einst_of(did)
    ok("Format in einstellungen fuer raum_ki (3289): {id, name, entity_id, dienste, device_class}, altes Format je Entitaet uebernommen",
       e.get("ha_modus") == "saga" and all(set(x) == {"id", "name", "entity_id", "dienste", "device_class"} for x in e["ha_aktionen"])
       and [x["dienste"] for x in e["ha_aktionen"]] == [["light.turn_on"], ["scene.turn_on"], ["cover.close_cover"]], e)
    from saga import raum_ki
    fr = raum_ki.ha_freigaben({"einstellungen": e})
    ok("raum_ki.ha_freigaben liest alle drei", [x["name"] for x in fr] == ["Licht an", "Kochen", "Rollladen zu"], fr)
    vorher = einst_of(did)
    for eid, dienst in (("lock.haustuer", "lock.unlock"), ("alarm_control_panel.haus", "alarm_control_panel.alarm_disarm"),
                        ("camera.flur", "camera.turn_on"), ("cover.garage", "cover.open_cover"), ("cover.einfahrt", "cover.open_cover"),
                        ("cover.haustuer", "cover.open_cover"), ("switch.garagentor", "switch.turn_on"), ("switch.hof", "switch.toggle"),
                        ("script.alles", "script.turn_on"), ("automation.morgen", "automation.trigger"),
                        ("button.neustart", "button.press"), ("input_button.klingel", "input_button.press"),
                        ("scene.nacht", "scene.turn_on"), ("scene.hue", "scene.turn_on"),
                        ("light.kueche", "homeassistant.restart"), ("light.kueche", "homeassistant.turn_on"),
                        ("light.kueche", "lock.unlock"), ("light.kueche", "light.reload"), ("light.gibtsnicht", "light.turn_on"),
                        ("cover.alle", "cover.open_cover"), ("switch.eingang", "switch.turn_on"), ("group.licht", "group.turn_on"),
                        ("group.schloesser", "homeassistant.turn_on"), ("scene.mitgruppe", "scene.turn_on"),
                        ("scene.zutief", "scene.turn_on"), ("scene.unbekannt", "scene.turn_on"),
                        ("light.kueche\n", "light.turn_on"), ("light.kueche", "light.turn_on\n")):
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "X", "entity_id": eid, "dienst": dienst}]})
        ok(f"Freigabe {eid} {dienst} -> 400", s == 400 and code(d) in ("ha_gesperrt", "raum_freigabe_ungueltig"), (s, d))
    for eid in ("camera.flur", "lock.haustuer", "binary_sensor.tuer", "person.anna", "sensor.alarmanlage", "sensor.schloss_status",
                "cover.alle", "switch.eingang"):
        s, d, _ = fg_put(A, did, {"ha_anzeigen": [{"name": "X", "entity_id": eid}]})
        ok(f"Anzeige {eid} -> 400", s == 400, (s, d))
    for bad in ({"ha_aktionen": [{"name": "", "entity_id": "light.kueche", "dienst": "light.turn_on"}]},
                {"ha_aktionen": [{"name": "A", "entity_id": "light.kueche", "dienst": "light.turn_on"},
                                 {"name": "a", "entity_id": "switch.kaffee", "dienst": "switch.turn_off"}]},
                {"ha_aktionen": [{"name": "A", "entity_id": "Light.Kueche", "dienst": "light.turn_on"}]},
                {"ha_aktionen": [{"name": "A", "entity_id": "light.kueche", "dienst": "turn_on"}]},
                {"ha_aktionen": [{"name": "A", "entity_id": "light.kueche", "dienst": "light.turn_on", "data": {}}]},
                {"ha_modus": "direkt"}, {"ha_aktionen": "x"}):
        s, d, _ = fg_put(A, did, bad)
        ok(f"ungueltige Eingabe -> 400 ({json.dumps(bad)[:60]})", s == 400, (s, d))
    ok("abgelehnte Freigaben aendern nichts", einst_of(did) == vorher)

    # --- Ausfuehren (im Prozess, wie Ticket 7) ---
    a_licht = next(x for x in fr if x["entity_id"] == "light.kueche")
    a_szene = next(x for x in fr if x["entity_id"] == "scene.kochen")
    a_roll = next(x for x in fr if x["entity_id"] == "cover.rollladen")
    ok("SagaHa.eingerichtet", ha.eingerichtet(A) is True and ha.eingerichtet(BB) is False)
    n0 = len(CALLS)
    r = ha.aktion(A, dict(a_licht))
    sv = services(n0)
    ok("Aktion ausgefuehrt: genau ein Dienstaufruf mit nur entity_id", r == {"ok": True} and len(sv) == 1
       and sv[0][1] == "/api/services/light/turn_on" and json.loads(sv[0][3]) == {"entity_id": "light.kueche"}
       and sv[0][2] == "user", (r, sv))
    n0 = len(CALLS)
    r = ha.aktion(A, {"name": "Kaffee", "entity_id": "switch.kaffee", "dienst": "switch.turn_on"})
    ok("nicht freigegebene Aktion -> abgelehnt, kein Aufruf", r.get("ok") is False and not services(n0), r)
    r = ha.aktion(A, dict(a_licht, dienst="light.turn_off"))
    ok("freigegebene Entitaet mit anderem Dienst -> abgelehnt", r.get("ok") is False and not services(n0), r)
    set_einst(did, {"ha_aktionen": e["ha_aktionen"] + [{"id": "x1", "name": "Tuer", "entity_id": "lock.haustuer", "dienst": "lock.unlock", "device_class": ""},
                                                       {"id": "x2", "name": "Tor", "entity_id": "cover.garage", "dienst": "cover.open_cover", "device_class": ""},
                                                       {"id": "x3", "name": "Skript", "entity_id": "script.alles", "dienst": "script.turn_on", "device_class": ""},
                                                       {"id": "x4", "name": "Nacht", "entity_id": "scene.nacht", "dienst": "scene.turn_on", "device_class": ""}]})
    for x in ({"name": "Tuer", "entity_id": "lock.haustuer", "dienst": "lock.unlock"},
              {"name": "Tor", "entity_id": "cover.garage", "dienst": "cover.open_cover", "device_class": ""},
              {"name": "Skript", "entity_id": "script.alles", "dienst": "script.turn_on"},
              {"name": "Nacht", "entity_id": "scene.nacht", "dienst": "scene.turn_on"}):
        r = ha.aktion(A, x)
        ok(f"von Hand gespeichert, trotzdem gesperrt beim Ausfuehren: {x['entity_id']}", r.get("ok") is False and not services(n0), r)
    set_einst(did, {"ha_aktionen": e["ha_aktionen"]})
    STATES["scene.kochen"]["attributes"]["entity_id"] = ["light.kueche", "lock.haustuer"]
    r = ha.aktion(A, dict(a_szene))
    ok("Szene enthaelt nachtraeglich ein Schloss -> beim Ausfuehren gesperrt", r.get("ok") is False and r.get("grund") == "gesperrt"
       and not services(n0), r)
    STATES["scene.kochen"]["attributes"]["entity_id"] = ["light.kueche", "cover.garage"]
    r = ha.aktion(A, dict(a_szene))
    ok("Szene mit Garagentor -> gesperrt", r.get("ok") is False and not services(n0), r)
    STATES["scene.kochen"]["attributes"]["entity_id"] = ["light.kueche", "switch.kaffee"]
    r = ha.aktion(A, dict(a_szene))
    ok("Szene wieder harmlos -> ausgefuehrt", r == {"ok": True} and services(n0)[-1][1] == "/api/services/scene/turn_on", r)
    n0 = len(CALLS)
    STATES["cover.rollladen"]["attributes"]["device_class"] = "garage"
    r = ha.aktion(A, dict(a_roll))
    ok("Abdeckung ist nachtraeglich Garage -> gesperrt (device_class live aus HA)", r.get("ok") is False and not services(n0), r)
    STATES["cover.rollladen"]["attributes"]["device_class"] = "shutter"
    del STATES["light.kueche"]
    r = ha.aktion(A, dict(a_licht))
    ok("Entitaet in HA verschwunden -> abgelehnt", r.get("ok") is False and not services(n0), r)
    reset_states()
    # Gruppen live (Befund 1): harmlos freigegeben, spaeter kommt ein gesperrtes Mitglied dazu
    s, d, _ = fg_put(A, did, {"ha_aktionen": e["ha_aktionen"] + [
        {"name": "Alle Lichter", "entity_id": "light.alle", "dienst": "light.turn_on"},
        {"name": "Rollos zu", "entity_id": "cover.rollos", "dienst": "cover.close_cover"},
        {"name": "Lichtgruppe", "entity_id": "scene.lichtgruppe", "dienst": "scene.turn_on"}]})
    ok("harmlose Gruppen und Szene mit Gruppe freigegeben", s == 200 and len(d["ha_aktionen"]) == 6, (s, d))
    g_licht = {"name": "Alle Lichter", "entity_id": "light.alle", "dienst": "light.turn_on"}
    g_roll = {"name": "Rollos zu", "entity_id": "cover.rollos", "dienst": "cover.close_cover"}
    g_szene = {"name": "Lichtgruppe", "entity_id": "scene.lichtgruppe", "dienst": "scene.turn_on"}
    n0 = len(CALLS)
    r1, r2, r3 = ha.aktion(A, dict(g_licht)), ha.aktion(A, dict(g_roll)), ha.aktion(A, dict(g_szene))
    ok("Licht-Gruppe nur mit Lampen, Rollo-Gruppe, Szene mit Licht-Gruppe: ausgefuehrt", r1 == r2 == r3 == {"ok": True}
       and len(services(n0)) == 3, (r1, r2, r3))
    n0 = len(CALLS)
    STATES["light.alle"]["attributes"]["entity_id"] = ["light.kueche", "lock.haustuer"]
    r = ha.aktion(A, dict(g_licht))
    ok("Licht-Gruppe enthaelt nachtraeglich ein Schloss -> gesperrt", r.get("ok") is False and not services(n0), r)
    r = ha.aktion(A, dict(g_szene))
    ok("Szene -> Gruppe -> Schloss (live) -> gesperrt", r.get("ok") is False and not services(n0), r)
    STATES["cover.rollos"]["attributes"]["entity_id"] = ["cover.rollladen", "cover.garage"]
    r = ha.aktion(A, dict(g_roll))
    ok("Rollo-Gruppe enthaelt nachtraeglich das Garagentor -> gesperrt", r.get("ok") is False and not services(n0), r)
    STATES["cover.rollos"]["attributes"]["entity_id"] = ["cover.rollladen", "switch.relais_2"]
    r = ha.aktion(A, dict(g_roll))
    ok("Gruppe mit Haustuer-Relais -> gesperrt", r.get("ok") is False and not services(n0), r)
    STATES["light.alle"]["attributes"]["entity_id"] = ["light.tief"]
    r = ha.aktion(A, dict(g_szene))
    ok("Szene -> Gruppe -> Gruppe -> Lampe (Tiefe 3) -> gesperrt", r.get("ok") is False and not services(n0), r)
    reset_states()
    # Pruefung 2, Befund 4: ein gemeinsamer Client je Ausfuehrung, Gesamtbudget fuer die Mitglieder
    clients, client_orig = [], raum_ha._client
    raum_ha._client = lambda *a: (clients.append(a[1]), client_orig(*a))[1]
    try:
        n0 = len(CALLS)
        r = ha.aktion(A, dict(g_szene))                  # Szene -> light.alle -> light.kueche, light.flur
    finally:
        raum_ha._client = client_orig
    ok("Szene mit Gruppe: Zustand, Mitglieder und Dienst ueber EINEN Client", r == {"ok": True} and len(clients) == 1
       and len(CALLS) - n0 >= 5, (r, clients, len(CALLS) - n0))
    budget_orig = raum_ha.ZEIT_MITGLIEDER
    raum_ha.ZEIT_MITGLIEDER, MODUS["langsam"] = 0.5, {"light.kueche": 0.4, "light.flur": 0.4}
    try:
        n0 = len(CALLS)
        t0 = time.monotonic()
        r = ha.aktion(A, dict(g_licht))
        dauer = time.monotonic() - t0
    finally:
        raum_ha.ZEIT_MITGLIEDER, MODUS["langsam"] = budget_orig, {}
    ok("Mitglieder-Budget ueberschritten -> gesperrt mit Grund zeit, kein Dienstaufruf",
       r == {"ok": False, "grund": "zeit"} and not services(n0), r)
    ok("Mitglieder-Budget: bricht nach dem Budget ab (nicht erst nach Lese-Zeitgrenze)", dauer < 3, dauer)
    # Pruefung 2962, Befund 3: Frist des Sprach-Endpunkts (ende) gilt fuer alle Anfragen zusammen
    MODUS["langsam"] = {"light.kueche": 3.0}
    try:
        n0 = len(CALLS)
        t0 = time.monotonic()
        r = ha.aktion(A, dict(a_licht), ende=t0 + 1.0)
        dauer = time.monotonic() - t0
    finally:
        MODUS["langsam"] = {}
    ok(f"2962 Befund 3: langsames HA, Frist 1 s -> Grund zeit nach {dauer:.1f} s, kein Dienstaufruf",
       r == {"ok": False, "grund": "zeit"} and dauer < 2.0 and not services(n0), (r, dauer))
    ok("... ehrlicher Satz dazu", de(raum_ki.ha_fehlertext, r.get("grund")) == "Home Assistant antwortet nicht.")
    n0 = len(CALLS)
    r = ha.aktion(A, dict(a_licht), ende=time.monotonic() - 0.1)
    ok("2962 Befund 3: Frist schon vorbei -> zeit, HA nicht gefragt", r == {"ok": False, "grund": "zeit"} and len(CALLS) == n0, r)
    st_ende = {"karten": [], "aktionen": [], "ende": time.monotonic() - 0.1}
    try:
        de(raum_ki.ha_ausfuehren, {"uid": A, "id": did, "einstellungen": einst_of(did)}, dict(a_licht), st_ende)
        satz = None
    except raum_ki._Fehler as ex:
        satz = str(ex)
    ok(f"2962 Befund 3: ha_ausfuehren nach der Frist -> ehrlicher Satz ({satz})",
       satz == "Dafür reicht die Zeit gerade nicht mehr. Bitte sag es noch einmal." and len(CALLS) == n0, satz)
    r = ha.aktion(A, dict(a_licht), ende=time.monotonic() + 30)
    ok("... mit genug Frist ausgefuehrt", r == {"ok": True}, r)
    teil_3080_frist(ha, did, a_licht)
    set_einst(did, {"ha_aktionen": e["ha_aktionen"]})
    r = ha.anzeige(A, {"name": "Temperatur", "entity_id": "sensor.temp"})
    ok("Anzeige: Wert und Einheit", r.get("ok") is True and r["zustand"] == "21.5" and r["einheit"] == "°C", r)
    set_einst(did, {"ha_anzeigen": e["ha_anzeigen"] + [{"id": "y1", "name": "Rollos", "entity_id": "cover.alle", "device_class": ""},
                                                       {"id": "y2", "name": "Lichter", "entity_id": "light.alle", "device_class": ""}]})
    n0 = len(CALLS)
    r = ha.anzeige(A, {"name": "Rollos", "entity_id": "cover.alle"})
    ok("von Hand gespeicherte Anzeige einer Gruppe mit Garage -> beim Lesen gesperrt", r == {"ok": False, "grund": "gesperrt"}, r)
    r = ha.anzeige(A, {"name": "Lichter", "entity_id": "light.alle"})
    ok("Anzeige einer harmlosen Licht-Gruppe geht", r.get("ok") is True, r)
    STATES["light.alle"]["attributes"]["entity_id"] = ["light.kueche", "lock.haustuer"]
    r = ha.anzeige(A, {"name": "Lichter", "entity_id": "light.alle"})
    ok("Licht-Gruppe enthaelt live ein Schloss -> Anzeige gesperrt", r == {"ok": False, "grund": "gesperrt"} and not services(n0), r)
    reset_states()
    set_einst(did, {"ha_anzeigen": e["ha_anzeigen"]})
    r = ha.anzeige(A, {"name": "Kamera", "entity_id": "camera.flur"})
    ok("Anzeige nicht freigegeben -> abgelehnt", r.get("ok") is False, r)

    sprache_http(did, dtok, U1)
    freigabe_3289(did)
    tor_freigabe()
    tor_name_freigabe()
    licht_raum_3356()
    licht_raum_3368()
    licht_raum_3369()
    nicht_verfuegbar_3381()
    medien_nicht_verfuegbar_3401()
    tor_pruefer_zusatz()

    # --- Pinning ---
    with connect() as c, c:
        c.execute("UPDATE user_ha SET pinned_ips=? WHERE uid=?", (json.dumps(["127.0.0.2"]), A))
    n0 = len(CALLS)
    r = ha.aktion(A, dict(a_licht))
    ok("Adresse nicht gepinnt -> keine Verbindung, Grund netz_adresse (2962 Befund 1)", r.get("ok") is False
       and r.get("grund") == "netz_adresse" and len(CALLS) == n0, r)
    ok("... Satz: Token neu eintragen (nicht 'darf ich nicht schalten', nicht 'Verbindung testen')",
       "Token neu" in de(raum_ki.ha_fehlertext, "netz_adresse") and "Token neu" in de(raum_ha._meldung, "netz_adresse")
       and "Verbindung testen" not in de(raum_ki.ha_fehlertext, "netz_adresse"))
    # 3080 Punkt 4.1: bei https schuetzt das Zertifikat, "Verbindung testen" pinnt neu - kein neuer Token noetig
    z = raum_ha._zeile(A)
    _, _, h_, p_ = raum_ha.url_zerlegen(z["url"])
    g_https = raum_ha._netz_sperre(z, "https", h_, p_)
    ok(f"3080 Punkt 4.1: https, Adresse geaendert -> eigener Grund ({g_https}), Satz 'Verbindung testen' statt 'Token neu eintragen'",
       g_https == "netz_adresse_https" and raum_ha._netz_sperre(z, "http", h_, p_) == "netz_adresse"
       and "Verbindung testen" in de(raum_ki.ha_fehlertext, g_https) and "Token" not in de(raum_ki.ha_fehlertext, g_https)
       and "Verbindung testen" in de(raum_ha._meldung, g_https) and "Token" not in de(raum_ha._meldung, g_https), g_https)
    # Pruefung 3 (2960), Befund 1: bei http pinnt weder "Verbindung testen" noch PUT mit gleicher Adresse eine neue IP
    # stillschweigend - sonst ginge der Token an jedes Geraet, das den Namen im LAN uebernimmt
    def pins():
        with connect() as c:
            return json.loads(c.execute("SELECT pinned_ips FROM user_ha WHERE uid=?", (A,)).fetchone()[0])
    n0 = len(CALLS)
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    ok(f"http, IP gewechselt: Verbindung testen -> 409 ha_ip_neu mit alt und neu ({d.get('error')})", s == 409
       and code(d) == "ha_ip_neu" and "127.0.0.2 → 127.0.0.1" in d.get("error", "") and "Token neu" in d.get("error", ""), (s, d))
    ok("... die neue IP bekam keine Anfrage (kein Token), Pins unveraendert", len(CALLS) == n0 and pins() == ["127.0.0.2"],
       (CALLS[n0:], pins()))
    s, d, _ = ha_put(A, {"url": U1})
    ok("http, IP gewechselt: PUT mit gleicher Adresse ohne Token -> 409 ha_ip_neu, nichts gepinnt", s == 409
       and code(d) == "ha_ip_neu" and pins() == ["127.0.0.2"] and len(CALLS) == n0, (s, d, pins()))
    s, d, _ = ha_put(A, {"token": TOK_USER})
    ok("erst ein neuer Token pinnt neu (auch ohne Adresse im PUT)", s == 200 and pins() == ["127.0.0.1"] and len(CALLS) == n0,
       (s, d, pins()))
    n0 = len(CALLS)
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    ok("http, gleiche IP: Verbindung testen normal", s == 200 and d.get("ok") is True and len(CALLS) > n0, (s, d))
    r = ha.aktion(A, dict(a_licht))
    ok("danach wieder ausfuehrbar", r == {"ok": True}, r)
    def wechsel(scheme, alt, neu):
        try:
            raum_ha.ip_wechsel(scheme, alt, neu)
            return None
        except raum_ha.HaFehler as ex:
            return ex.grund
    ok("ip_wechsel: http neue IP -> ip_neu; http gleiche Menge, https neue IP, noch nichts gepinnt -> wie bisher",
       wechsel("http", ["192.0.2.10"], ["192.0.2.11"]) == "ip_neu" and wechsel("http", ["192.0.2.10", "192.0.2.11"],
       ["192.0.2.11", "192.0.2.10"]) is None and wechsel("https", ["192.0.2.10"], ["192.0.2.11"]) is None
       and wechsel("http", [], ["192.0.2.11"]) is None)
    # Pruefung 3 (2960), Befund 2: ein zweiter Tab speichert waehrend des Tests eine neue Adresse mit Token
    zp_orig = raum_ha.ziel_pruefen
    TOK_TAB = "hatest-tab-" + secrets.token_hex(24)

    def zp_mit_tab(url):
        erg = zp_orig(url)
        raum_ha._speichern(A, url=f"http://127.0.0.1:{P3}", pinned=["127.0.0.1"], token=TOK_TAB)
        return erg
    raum_ha.ziel_pruefen = zp_mit_tab
    try:
        try:
            raum_ha.testen(A)
            g = None
        except raum_ha.HaFehler as ex:
            g = ex.grund
    finally:
        raum_ha.ziel_pruefen = zp_orig
    z = raum_ha._zeile(A)
    ok(f"Test und zweiter Tab: neue Adresse und neuer Token bleiben, Test bricht ab ({g})", g == "url_geaendert"
       and z["url"] == f"http://127.0.0.1:{P3}" and raum_ha._token(z) == TOK_TAB, (g, z and z["url"]))
    s, d, _ = ha_put(A, {"url": U1, "token": TOK_USER})
    ok("Anbindung wiederhergestellt", s == 200 and pins() == ["127.0.0.1"], (s, d))

    # --- Konto-Vermischung ---
    s, d, raw = call("GET", "/api/settings/ha", BB)
    ok("fremdes Konto: eigene Anbindung leer", s == 200 and d["url"] == "" and d["token"]["gesetzt"] is False and U1 not in raw, d)
    s, d, _ = call("GET", f"/api/settings/raum/{did}/ha", BB)
    ok("fremdes Konto: Freigaben des Displays -> 404", s == 404, (s, d))
    s, d, _ = fg_put(BB, did, {"ha_aktionen": []})
    ok("fremdes Konto: Freigaben aendern -> 404", s == 404 and len(einst_of(did)["ha_aktionen"]) == 3, (s, d))
    s, d, _ = call("GET", "/api/settings/ha/entitaeten", BB)
    ok("fremdes Konto: keine Entitaeten (409 nicht eingerichtet)", s == 409 and code(d) == "ha_nicht_eingerichtet" and "light.kueche" not in str(d), (s, d))
    s, d, _ = call("POST", "/api/settings/ha/test", BB)
    ok("fremdes Konto: Test -> 409", s == 409, (s, d))
    n0 = len(CALLS)
    r = ha.aktion(BB, dict(a_licht))
    ok("fremdes Konto: Aktion von A -> abgelehnt, kein Aufruf", r.get("ok") is False and len(CALLS) == n0, r)
    r = ha.anzeige(BB, {"name": "T", "entity_id": "sensor.temp"})
    ok("fremdes Konto: Anzeige von A -> abgelehnt", r.get("ok") is False and len(CALLS) == n0, r)
    s, d, _ = call("DELETE", "/api/settings/ha/token", BB)
    s2, d2, _ = call("GET", "/api/settings/ha", A)
    ok("fremdes Konto: Token loeschen trifft A nicht", s == 200 and d2["token"]["gesetzt"] is True, d2)

    # --- Weiterleitung ---
    hosts(f"127.0.0.1:{P1}, 127.0.0.1:{P2}, 127.0.0.1:{P3}, 127.0.0.1:80")
    s, d, _ = ha_put(BB, {"url": f"http://127.0.0.1:{P2}", "token": TOK_B})
    ok("B: Weiterleiter gespeichert", s == 200, (s, d))
    n0 = len(CALLS)
    s, d, _ = call("POST", "/api/settings/ha/test", BB)
    ok("Weiterleitung -> 502 ha_weiterleitung", s == 502 and code(d) == "ha_weiterleitung" and d.get("ok") is False, (s, d))
    ok("Ziel der Weiterleitung bekam nichts", all(c[4] == P2 for c in CALLS[n0:]) and len(CALLS) - n0 == 1, CALLS[n0:])
    s, d, _ = call("GET", "/api/settings/ha/entitaeten", BB)
    ok("Weiterleitung auch bei der Auswahl -> 502", s == 502 and code(d) == "ha_weiterleitung", (s, d))

    # --- Adresse geaendert: der Token folgt nicht (Pruefung 2, Befund 1; Bugs-DB 2649) ---
    def tok_enc():
        with connect() as c:
            return c.execute("SELECT url, token_enc, pinned_ips FROM user_ha WHERE uid=?", (A,)).fetchone()
    vorher = tok_enc()
    for neu, art in ((f"http://127.0.0.1:{P3}", "Port"), (f"https://127.0.0.1:{P1}", "Schema"), (f"http://localhost:{P1}", "Host")):
        n0 = len(CALLS)
        s, d, _ = ha_put(A, {"url": neu})
        ok(f"andere Adresse ({art}) ohne neuen Token -> 400 ha_token_neu", s == 400 and code(d) == "ha_token_neu"
           and "Token neu" in d.get("error", ""), (s, d))
        ok(f"andere Adresse ({art}): nichts gespeichert, keine Attrappe bekam eine Anfrage", tok_enc() == vorher
           and len(CALLS) == n0, (tok_enc() == vorher, CALLS[n0:]))
    n0 = len(CALLS)
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    ok("danach testet Saga weiter nur die alte Adresse", s == 200 and CALLS[n0:] and all(c[4] == P1 for c in CALLS[n0:]),
       [(c[1], c[4]) for c in CALLS[n0:]])
    s, d, _ = ha_put(A, {"url": U1 + "/"})
    ok("gleiche Adresse (Schreibweise) ohne Token: gespeichert, Token bleibt", s == 200 and d["token"]["gesetzt"] is True
       and tok_enc()[1] == vorher[1], (s, d))
    s, d, _ = ha_put(A, {"url": "http://127.0.0.1", "token": TOK_USER})
    ok("Standardport: mit Token gespeichert", s == 200 and d["url"] == "http://127.0.0.1", (s, d))
    t80 = tok_enc()[1]
    for neu in ("http://127.0.0.1:80", "http://127.0.0.1/"):
        s, d, _ = ha_put(A, {"url": neu})
        ok(f"{neu!r} gilt nicht als Adressaenderung", s == 200 and d["token"]["gesetzt"] is True and tok_enc()[1] == t80, (s, d))
    ok("token_folgt: :80/:443 und Gross-/Kleinschreibung gleich, Port/Schema/Host verschieden",
       raum_ha.token_folgt("http://192.0.2.10", "http://192.0.2.10:80") and raum_ha.token_folgt("https://ha.example.test", "https://HA.example.test:443/")
       and not raum_ha.token_folgt("http://192.0.2.10", "http://192.0.2.10:8123")
       and not raum_ha.token_folgt("http://192.0.2.10", "https://192.0.2.10")
       and not raum_ha.token_folgt("http://192.0.2.10", "http://192.0.2.11") and raum_ha.token_folgt("", "http://192.0.2.10"))
    n0 = len(CALLS)
    s, d, raw = ha_put(A, {"url": f"http://127.0.0.1:{P3}", "token": TOK_ADMIN})
    ok("andere Adresse MIT neuem Token: gespeichert", s == 200 and d["url"] == f"http://127.0.0.1:{P3}" and d["token"]["gesetzt"], (s, d))
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    ok("Test geht nur an die neue Attrappe, mit dem neuen Token", s == 200 and d.get("ok") is True and CALLS[n0:]
       and all(c[4] == P3 and c[2] == "admin" for c in CALLS[n0:]), [(c[1], c[2], c[4]) for c in CALLS[n0:]])
    # Rueckhalt in _speichern (jeder andere Weg): anderer Endpunkt ohne Token -> der alte Token verfaellt
    raum_ha._speichern(A, url=U1, pinned=["127.0.0.1"])
    r = tok_enc()
    ok("_speichern mit anderem Endpunkt ohne Token: Token verworfen", r[0] == U1 and r[1] == "", r and r[0])
    n0 = len(CALLS)
    r = ha.aktion(A, dict(a_licht))
    ok("danach: Aktion ohne Token, keine Anfrage", r.get("ok") is False and len(CALLS) == n0, r)
    s, d, _ = ha_put(A, {"url": U1, "token": TOK_USER})
    ok("alte Adresse mit Token wiederhergestellt", s == 200 and d["eingerichtet"] is True, (s, d))

    # --- Admin-Freigabe entzogen ---
    hosts("")
    n0 = len(CALLS)
    r = ha.aktion(A, dict(a_licht))
    ok("Admin-Freigabe entzogen -> Grund netz_gesperrt (2962 Befund 1), keine Verbindung", r.get("ok") is False
       and r.get("grund") == "netz_gesperrt" and len(CALLS) == n0, r)
    ok("... Satz nennt die Freigabe im Admin-Bereich", de(raum_ki.ha_fehlertext, "netz_gesperrt")
       == "Home Assistant ist für Saga nicht freigegeben – bitte im Admin-Bereich den Host freigeben.")
    r = ha.anzeige(A, {"name": "Temperatur", "entity_id": "sensor.temp"})
    ok("... auch die Anzeige: netz_gesperrt", r == {"ok": False, "grund": "netz_gesperrt"} and len(CALLS) == n0, r)
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    ok("Test ohne Freigabe -> 403 ha_intern mit Hinweis auf 'Freigegebene interne Hosts'", s == 403 and code(d) == "ha_intern"
       and "Freigegebene interne Hosts" in (d.get("error") or ""), (s, d))
    hosts(f"127.0.0.1:{P1}")

    # --- Token loeschen ---
    s, d, _ = call("DELETE", "/api/settings/ha/token", A)
    ok("Token geloescht: Adresse bleibt, nicht eingerichtet", s == 200 and d["token"]["gesetzt"] is False and d["url"] == U1
       and d["eingerichtet"] is False, d)
    with connect() as c:
        ok("Token geloescht: Datenbank leer", c.execute("SELECT token_enc FROM user_ha WHERE uid=?", (A,)).fetchone()[0] == "")
    n0 = len(CALLS)
    r = ha.aktion(A, dict(a_licht))
    ok("ohne Token: Aktion abgelehnt, keine Verbindung", r.get("ok") is False and len(CALLS) == n0 and ha.eingerichtet(A) is False, r)
    s, d, _ = call("POST", "/api/settings/ha/test", A)
    ok("ohne Token: Test -> 409 ha_kein_token", s == 409 and code(d) == "ha_kein_token", (s, d))
    s, d, _ = fg_put(A, did, {"ha_aktionen": [x for x in einst_of(did)["ha_aktionen"] if x["entity_id"] != "scene.kochen"]})
    ok("ohne Verbindung: Entfernen von Freigaben geht (3289: zwei alte Eintraege derselben Lampe werden eine Freigabe)",
       s == 200 and [(x["entity_id"], x["dienste"]) for x in d["ha_aktionen"]] == [("light.kueche", ["light.turn_on", "light.turn_off"])], (s, d))
    s, d, _ = fg_put(A, did, {"ha_aktionen": [dict(d["ha_aktionen"][0], dienste=["light.turn_on"])]})
    ok("3289 ohne Verbindung: Aktion abwaehlen geht", s == 200 and d["ha_aktionen"][0]["dienste"] == ["light.turn_on"], (s, d))
    s, d, _ = fg_put(A, did, {"ha_aktionen": [dict(d["ha_aktionen"][0], dienste=["light.turn_on", "light.toggle"])]})
    ok("3289 ohne Verbindung: Aktion dazu -> 409 (braucht HA)", s == 409 and code(d) == "ha_kein_token", (s, d))
    s, d, _ = fg_put(A, did, {"ha_aktionen": einst_of(did)["ha_aktionen"] + [{"name": "Kaffee", "entity_id": "switch.kaffee", "dienst": "switch.turn_on"}]})
    ok("ohne Verbindung: neue Freigabe -> 409", s == 409 and code(d) == "ha_kein_token", (s, d))
    # Pruefer 3289 Nachtrag: ohne Verbindung wird ein Tor nie neu freigeschaltet - nur behalten (gleiche/weniger Aktionen)
    alt_akt = einst_of(did)["ha_aktionen"]
    set_einst(did, {"ha_aktionen": [{"id": "t1", "name": "Garagentor", "entity_id": "cover.garage", "device_class": "garage",
                                     "dienste": ["cover.open_cover", "cover.close_cover"], "tor_ok": True},
                                    {"id": "t2", "name": "Tor", "entity_id": "cover.einfahrt", "device_class": "shutter",
                                     "dienste": ["cover.open_cover"]}]})       # t2: als Rollo gespeichert, Klasse spaeter geaendert
    s, d, _ = fg_put(A, did, {"ha_aktionen": [{"id": "t1", "name": "Garagentor", "entity_id": "cover.garage", "dienste": ["cover.open_cover"]},
                                              {"id": "t2", "name": "Tor", "entity_id": "cover.einfahrt", "dienste": ["cover.open_cover"]}]})
    fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
    ok("ohne Verbindung: Tor mit weniger Aktionen behaelt tor_ok, Eintrag ohne Flag bekommt keins",
       s == 200 and fr["cover.garage"].get("tor_ok") is True and "tor_ok" not in fr["cover.einfahrt"], (s, d))
    s, d, _ = fg_put(A, did, {"ha_aktionen": [{"id": "t1", "name": "Garagentor", "entity_id": "cover.garage", "dienste": ["cover.open_cover"]},
                                              {"id": "t2", "name": "Tor", "entity_id": "cover.einfahrt", "dienste": ["cover.open_cover"],
                                               "tor_ok": True}]})
    fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
    ok("ohne Verbindung: erfundenes tor_ok im Request schaltet nichts frei (Flag verworfen)",
       s == 200 and "tor_ok" not in fr["cover.einfahrt"]
       and all("tor_ok" not in x for x in einst_of(did)["ha_aktionen"] if x["entity_id"] == "cover.einfahrt"), (s, d))
    s, d, _ = fg_put(A, did, {"ha_aktionen": [{"id": "t1", "name": "Garagentor", "entity_id": "cover.garage",
                                               "dienste": ["cover.open_cover", "cover.stop_cover"], "tor_ok": True}]})
    ok("ohne Verbindung: Tor-Aktion dazu (auch mit tor_ok) -> 409", s == 409 and code(d) == "ha_kein_token", (s, d))
    set_einst(did, {"ha_aktionen": alt_akt})
    s, d, _ = call("DELETE", "/api/settings/ha", A)
    ok("Verbindung entfernen", s == 200 and d["url"] == "" and d["token"]["gesetzt"] is False, d)

    f1.shutdown()
    f2.shutdown()
    f3.shutdown()


RAUM_ANTWORTEN = []                                     # Antworten an Displays (keine Adresse, kein Token, keine entity_id)


def teil_3080_frist(ha, did, a_licht):
    """3080 Punkt 2: Frist knapp vor dem Dienstaufruf -> nichts senden (zeit_knapp); Zeitablauf NACH dem Senden -> eigener
    Grund unbestaetigt (nicht "antwortet nicht"), und in derselben Anfrage geht fuer das Geraet nichts mehr raus."""
    from saga import raum_ha, raum_ki
    n0 = len(CALLS)
    r = ha.aktion(A, dict(a_licht), ende=time.monotonic() + 3.0)
    ok("3080: nur 3 s Rest vor dem Dienstaufruf -> zeit_knapp, Zustand gelesen, KEIN Dienstaufruf",
       r == {"ok": False, "grund": "zeit_knapp"} and not services(n0) and len(CALLS) > n0, (r, CALLS[n0:]))
    n0 = len(CALLS)
    r = ha.aktion(A, dict(a_licht), ende=time.monotonic() + 4.5)
    ok("Mindestrest: 4,5 s Rest (unter 5 s) -> zeit_knapp, kein Dienstaufruf", r == {"ok": False, "grund": "zeit_knapp"} and not services(n0), (r, CALLS[n0:]))
    n0 = len(CALLS)
    r = ha.aktion(A, dict(a_licht), ende=time.monotonic() + 8.0)
    ok("Mindestrest: 8 s Rest (ueber 5 s) -> der Dienstaufruf geht raus", r.get("ok") is True and len(services(n0)) == 1, (r, CALLS[n0:]))
    ok("... Satz: nichts geschaltet, noch einmal sagen",
       de(raum_ki.ha_fehlertext, "zeit_knapp") == "Dafür reicht die Zeit nicht mehr – ich habe nichts geschaltet. Bitte sag es noch einmal.")
    lesen_orig, ha_orig = raum_ha.ZEIT_LESEN, raum_ki.HA
    raum_ha.ZEIT_LESEN, MODUS["post_langsam"], raum_ki.HA = 1.0, 2.5, ha     # im Testprozess sonst das Standard-Backend
    try:
        n0 = len(CALLS)
        r = ha.aktion(A, dict(a_licht))
        n_post = len(services(n0))
        st = {"karten": [], "aktionen": [], "ende": None}
        dev = {"uid": A, "id": did, "einstellungen": einst_of(did)}
        n1, saetze = len(CALLS), []
        for _ in range(2):
            try:
                de(raum_ki.ha_ausfuehren, dev, dict(a_licht), st)
                saetze.append(None)
            except raum_ki._Fehler as ex:
                saetze.append(str(ex))
        n_post2 = len(services(n1))
    finally:
        raum_ha.ZEIT_LESEN, MODUS["post_langsam"], raum_ki.HA = lesen_orig, 0, ha_orig
    ok("3080: Dienstaufruf gesendet, Antwort bleibt aus -> Grund unbestaetigt (nicht zeit)",
       r == {"ok": False, "grund": "unbestaetigt"} and n_post == 1, (r, n_post))
    ok(f"3080: ha_ausfuehren: ehrlicher Satz, zweiter Versuch in derselben Anfrage geht nicht raus ({saetze})",
       saetze[0] == "Ich habe es an Home Assistant geschickt, aber keine Bestätigung bekommen. Bitte schau nach, bevor du es "
       "noch einmal versuchst." and "Nicht wiederholen" in (saetze[1] or "") and n_post2 == 1, (saetze, n_post2))
    time.sleep(2.0)                                     # die Attrappe antwortet noch ins Leere
    # 3417: Reverse Proxy vor HA (502/503/504) heisst "antwortet nicht" (nicht "hat einen Fehler gemeldet"); 504 nach dem POST = unbestaetigt
    for code, soll in ((502, "netz"), (503, "netz"), (504, "unbestaetigt")):
        MODUS["post_fehler"] = {"light.kueche": code}
        n_ = len(CALLS)
        r = ha.aktion(A, dict(a_licht))
        MODUS["post_fehler"] = {}
        ok(f"3417: HTTP {code} beim Schalten -> Grund {soll}, genau ein Dienstaufruf (keine Wiederholung)",
           r == {"ok": False, "grund": soll} and len(services(n_)) == 1, (r, services(n_)))
    ok("3417: 502 -> Satz 'antwortet nicht'", de(raum_ki.ha_fehlertext, "netz") == "Home Assistant antwortet nicht."
       and de(raum_ki.ha_fehlertext, "antwort") == "Home Assistant hat einen Fehler gemeldet.")


def licht_raum_3356():
    """3356: "Licht an/aus" ohne Raumangabe schaltet die freigegebenen Lichter im HA-Bereich gleich dem Raum des Geraets (alle,
    ohne Rueckfrage); mit genanntem Raum wie bisher; kein Licht im Raum bzw. Geraet ohne Raum -> seit 3369 ehrlicher Satz; Verneinung geht nicht in den Schnellweg; Tore/Rollos nie. Echo (Raum aus dem Feld raum) und Display."""
    from saga import raum, raum_ha, raum_ki, raum_medien, raum_schnell
    ha = raum_ha.SagaHa()
    did, _ = raum.anlegen(A, "Bad-3356", "Bad3356")
    did_e, _ = raum.anlegen(A, "Echo-3356", "Wohnen3356")
    did_k, _ = raum.anlegen(A, "Keller-3356", "Keller3356")             # Raum ohne freigegebenes Licht
    did_o, _ = raum.anlegen(A, raum.STANDARD_NAME, "")                  # ohne Raum
    for e, n, bereich in (("light.l3356_bad1", "Spiegellicht", "Bad3356"), ("light.l3356_bad2", "Deckenlicht", "Bad3356"),
                          ("light.l3356_wohn", "Stehlampe", "Wohnen3356")):
        STATES[e] = st(e, "off", friendly_name=n)
        BEREICHE[e] = bereich
    STATES["light.l3356_toggle"] = st("light.l3356_toggle", "off", friendly_name="Nachttisch")
    BEREICHE["light.l3356_toggle"] = "Schlafen3356"
    liste = [{"name": "Spiegellicht", "entity_id": "light.l3356_bad1", "dienste": ["light.turn_on", "light.turn_off"]},
             {"name": "Deckenlicht", "entity_id": "light.l3356_bad2", "dienste": ["light.turn_on", "light.turn_off"]},
             {"name": "Stehlampe", "entity_id": "light.l3356_wohn", "dienste": ["light.turn_on", "light.turn_off"]},
             {"name": "Nachttisch", "entity_id": "light.l3356_toggle", "dienste": ["light.toggle"]},
             {"name": "Garagentor", "entity_id": "cover.garage", "dienste": ["cover.open_cover", "cover.close_cover"], "tor_ok": True}]
    for d_ in (did, did_e, did_k, did_o):
        s_, d2_, _ = fg_put(A, d_, {"ha_aktionen": liste})
        ok("3356 Freigaben gespeichert", s_ == 200 and len(d2_.get("ha_aktionen") or []) == len(liste), (s_, d2_))
    s_, d2_, _ = ha_put(A, {"token": TOK_ADMIN})                        # area_name per Template braucht den Admin-Token
    ok("3356 Admin-Token gesetzt", s_ == 200, (s_, d2_))
    ha_orig, bereich_orig = raum_ki.HA, dict(raum_medien._bereich)
    raum_ki.HA = ha
    raum_medien._bereich.clear()
    raum_medien._bereich_aus.clear()

    def dev(d_, art="display"):
        with connect() as c:
            r = c.execute("SELECT name, raum FROM raum_device WHERE id=?", (d_,)).fetchone()
        return {"uid": A, "id": d_, "art": art, "name": r[0], "raum": r[1], "einstellungen": einst_of(d_), "kann": frozenset({"ha"})}

    def sag(d_, text, art="display"):
        n0 = len(CALLS)
        st_ = {"karten": [], "aktionen": [], "ende": time.monotonic() + 30}
        a = raum_schnell.erkennen(text)
        r = raum_ki.schnell_ausfuehren(dev(d_, art), a, st_) if a else "keine Absicht"
        return r, [json.loads(c[3])["entity_id"] + ":" + c[1].rsplit("/", 1)[1] for c in services(n0)]

    try:
        r, sv = sag(did, "Mach das Licht an")
        ok(f"3356 Display im Bad: 'Mach das Licht an' schaltet beide Bad-Lichter, sonst nichts ({r}, {sv})",
           r and r[1] == "ha_aktion" and r[0] == "Das Licht ist an." and sorted(sv) == ["light.l3356_bad1:turn_on", "light.l3356_bad2:turn_on"], (r, sv))
        r, sv = sag(did, "Licht aus")
        ok(f"3356 'Licht aus' -> beide aus ({sv})", r and r[1] == "ha_aktion" and sorted(sv) == ["light.l3356_bad1:turn_off", "light.l3356_bad2:turn_off"], (r, sv))
        r, sv = sag(did_e, "Schalte das Licht an", "echo")
        ok(f"3356 Echo im Wohnen-Raum: nur die Stehlampe ({sv})", r and r[1] == "ha_aktion" and sv == ["light.l3356_wohn:turn_on"], (r, sv))
        r, sv = sag(did, "Mach die Stehlampe an")
        ok(f"3356 genannter Name ('Stehlampe', anderer Raum) schaltet diese wie bisher, nicht den Raum des Geraets ({sv})", r and r[1] == "ha_aktion" and sv == ["light.l3356_wohn:turn_on"], (r, sv))
        r, sv = sag(did_k, "Mach das Licht an")
        ok(f"3356/3369 kein Licht im Raum: ehrlicher Satz statt KI, nichts geschaltet ({r}, {sv})",
           r and r[0] == "Im Raum Keller3356 kenne ich keine Lichter." and r[1] == "fehler" and not sv, (r, sv))
        r, sv = sag(did_o, "Mach das Licht an")
        ok(f"3356/3369 Geraet ohne Raum: ehrlicher Satz statt KI, nichts geschaltet ({r}, {sv})",
           r and r[0].startswith("Ich weiß nicht, in welchem Raum ich stehe.") and r[1] == "fehler" and not sv, (r, sv))
        r, sv = sag(did, "Mach das Licht nicht an")
        ok(f"3356 Verneinung: kein Schnellweg, nichts geschaltet ({r}, {sv})", r == "keine Absicht" or (r is None and not sv), (r, sv))
        r, sv = sag(did, "Licht nicht an")
        ok("3356 Verneinung 'Licht nicht an': nichts geschaltet", not sv, (r, sv))
        # Tor im selben Raum: nie ueber "Licht"
        BEREICHE["cover.garage"] = "Bad3356"
        raum_medien._bereich.clear()
        r, sv = sag(did, "Mach das Licht an")
        ok(f"3356 Tor im selben Bereich wird nicht geschaltet ({sv})", all(x.startswith("light.") for x in sv) and len(sv) == 2, (r, sv))
        # nur Umschalten freigegeben: Zustand wird gelesen, nur bei Bedarf geschaltet
        did_s, _ = raum.anlegen(A, "Schlafen-3356", "Schlafen3356")
        fg_put(A, did_s, {"ha_aktionen": liste})
        r, sv = sag(did_s, "Licht an")
        ok(f"3356 nur toggle freigegeben, Licht aus -> ein toggle ({sv})", r and r[1] == "ha_aktion" and sv == ["light.l3356_toggle:toggle"], (r, sv))
        STATES["light.l3356_toggle"]["state"] = "on"
        r, sv = sag(did_s, "Licht an")
        ok(f"3356 nur toggle, Licht schon an -> nichts geschaltet ({sv})", r and r[1] == "ha_aktion" and not sv, (r, sv))
        # mehr als drei Lichter im Raum: bisheriges Verhalten
        for i in range(3):
            e = f"light.l3356_extra{i}"
            STATES[e] = st(e, "off", friendly_name=f"Extra {i}")
            BEREICHE[e] = "Bad3356"
        fg_put(A, did, {"ha_aktionen": liste + [{"name": f"Extra {i}", "entity_id": f"light.l3356_extra{i}",
                                                 "dienste": ["light.turn_on", "light.turn_off"]} for i in range(3)]})
        raum_medien._bereich.clear()
        r, sv = sag(did, "Licht an")
        ok(f"3356 mehr als drei Lichter im Raum: nichts auf einmal geschaltet, KI ({r}, {sv})", r is None and not sv, (r, sv))
        # --- Pruefer-Zusatz 3356 ---
        fg_put(A, did, {"ha_aktionen": liste})
        raum_medien._bereich.clear()
        n0 = len(CALLS)
        r, sv = sag(did, "Licht an")
        t1 = sum(1 for c in CALLS[n0:] if c[1] == "/api/template")
        n0 = len(CALLS)
        r, sv = sag(did, "Licht aus")
        t2 = sum(1 for c in CALLS[n0:] if c[1] == "/api/template")
        ok(f"P3356 Bereiche zwischengespeichert: erste Anfrage {t1} Template, zweite {t2}", t1 == 1 and t2 == 0, (t1, t2))
        r, sv = sag(did, "Mach alle Lichter aus")
        ok(f"P3356 'alle Lichter aus' nicht ueber den Raumweg, nichts geschaltet ({r}, {sv})", not sv, (r, sv))
        r, sv = sag(did_e, "Mach das Licht im Bad an", "echo")
        ok(f"P3356 Echo Wohnen, 'Licht im Bad an': nicht das Wohnen-Licht ({r}, {sv})", "light.l3356_wohn:turn_on" not in sv, (r, sv))
        lst2 = [dict(liste[0], dienste=["light.turn_on"])] + liste[1:]
        fg_put(A, did, {"ha_aktionen": lst2})
        r, sv = sag(did, "Licht aus")
        ok(f"P3356 Spiegellicht nur 'an' freigegeben: 'Licht aus' schaltet nichts teilweise, alter Weg (KI) ({r}, {sv})", r is None and not sv, (r, sv))
        r, sv = sag(did, "Licht an")
        ok(f"P3356 ... 'Licht an' geht weiter fuer beide ({sv})", sorted(sv) == ["light.l3356_bad1:turn_on", "light.l3356_bad2:turn_on"], (r, sv))
        lst3 = [dict(liste[0], dienste=["light.turn_on"]), dict(liste[1], dienste=["light.turn_on"])] + liste[2:]
        fg_put(A, did, {"ha_aktionen": lst3})
        r, sv = sag(did, "Licht aus")
        ok(f"P3356 kein Bad-Licht darf aus: nichts geschaltet ({r}, {sv})", not sv, (r, sv))
        fg_put(A, did, {"ha_aktionen": liste})
        s_, d2_, _ = ha_put(A, {"token": TOK_USER})
        raum_medien._bereich.clear()
        raum_medien._bereich_aus.clear()
        r, sv = sag(did, "Licht an")
        ok(f"P3356 Token ohne Admin: Bereiche unbekannt -> bisheriger Weg, nichts geschaltet ({r}, {sv})", r is None and not sv, (r, sv))
        r, sv = sag(did, "Mach die Stehlampe an")
        ok(f"P3356 Token ohne Admin: genannter Name geht weiter ({sv})", sv == ["light.l3356_wohn:turn_on"], (r, sv))
        ha_put(A, {"token": TOK_ADMIN})
        raum_medien._bereich_aus.clear()
    finally:
        raum_ki.HA = ha_orig
        ha_put(A, {"token": TOK_USER})
        raum_medien._bereich.clear()
        raum_medien._bereich.update(bereich_orig)
        BEREICHE.clear()
        reset_states()
        with connect() as c, c:
            c.execute("DELETE FROM raum_device WHERE uid=? AND (name LIKE '%-3356' OR id=?)", (A, did_o))


def licht_raum_3368():
    """3368: "Licht an/aus" im Raum meldet Teilerfolg ehrlich. HA 2026.11.3 ueberspringt eine nicht verfuegbare Lampe still
    (helpers/service.py:743, 791-797) und antwortet 200 [] - die Attrappe bildet das nach (UEBERSPRUNGEN). Saga liest vorher die
    Zustaende aller Raumlichter (ein Aufruf), schaltet nur die erreichbaren und nennt den Rest; Fehler beim zweiten Licht brechen
    nicht ab und verschweigen das erste nicht; kann der Zustand gar nicht gelesen werden: ehrlicher Fehlersatz, nichts geschaltet."""
    from saga import raum, raum_ha, raum_ki, raum_medien, raum_schnell
    ha = raum_ha.SagaHa()
    did, _ = raum.anlegen(A, "Flur-3368", "Flur3368")
    did_t, _ = raum.anlegen(A, "Diele-3368", "Diele3368")              # nur Umschalten freigegeben

    def lampen():
        for e, n, z, bereich in (("light.l3368_a", "Deckenlicht", "off", "Flur3368"), ("light.l3368_b", "Wandlicht", "off", "Flur3368"),
                                 ("light.l3368_c", "Stehlampe", "unavailable", "Flur3368"),
                                 ("light.l3368_t1", "Leselampe", "off", "Diele3368"), ("light.l3368_t2", "Ecklampe", "unavailable", "Diele3368")):
            STATES[e] = st(e, z, friendly_name=n)
            BEREICHE[e] = bereich
    lampen()
    liste = [{"name": "Deckenlicht", "entity_id": "light.l3368_a", "dienste": ["light.turn_on", "light.turn_off"]},
             {"name": "Wandlicht", "entity_id": "light.l3368_b", "dienste": ["light.turn_on", "light.turn_off"]},
             {"name": "Stehlampe", "entity_id": "light.l3368_c", "dienste": ["light.turn_on", "light.turn_off"]},
             {"name": "Leselampe", "entity_id": "light.l3368_t1", "dienste": ["light.toggle"]},
             {"name": "Ecklampe", "entity_id": "light.l3368_t2", "dienste": ["light.toggle"]}]
    for d_ in (did, did_t):
        s_, d2_, _ = fg_put(A, d_, {"ha_aktionen": liste})
        ok("3368 Freigaben gespeichert", s_ == 200 and len(d2_.get("ha_aktionen") or []) == len(liste), (s_, d2_))
    s_, d2_, _ = ha_put(A, {"token": TOK_ADMIN})                        # area_name per Template braucht den Admin-Token
    ok("3368 Admin-Token gesetzt", s_ == 200, (s_, d2_))
    ha_orig, bereich_orig, lesen_orig = raum_ki.HA, dict(raum_medien._bereich), raum_ha.ZEIT_LESEN
    raum_ki.HA = ha
    raum_medien._bereich.clear()
    raum_medien._bereich_aus.clear()

    def dev(d_):
        with connect() as c:
            r = c.execute("SELECT name, raum FROM raum_device WHERE id=?", (d_,)).fetchone()
        return {"uid": A, "id": d_, "art": "display", "name": r[0], "raum": r[1], "einstellungen": einst_of(d_), "kann": frozenset({"ha"})}

    def sag(d_, text, frist=30):
        n0, u0 = len(CALLS), len(UEBERSPRUNGEN)
        st_ = {"karten": [], "aktionen": [], "ende": time.monotonic() + frist}
        a = raum_schnell.erkennen(text)
        r = raum_ki.schnell_ausfuehren(dev(d_), a, st_) if a else "keine Absicht"
        sv = sorted(json.loads(c[3])["entity_id"] + ":" + c[1].rsplit("/", 1)[1] for c in services(n0))
        print(f"     3368 '{text}' -> {r!r} | Dienste {sv} | HA uebersprungen {UEBERSPRUNGEN[u0:]} | Karten "
              f"{[k.get('name') for k in st_['karten'] if k.get('art') == 'aktion']}", flush=True)
        return r, sv, UEBERSPRUNGEN[u0:], [k["name"] for k in st_["karten"] if k.get("art") == "aktion"]

    try:
        # Nachweis (Schritt 1): eine Lampe nicht verfuegbar, turn_off freigegeben
        r, sv, ueb, ka = sag(did, "Licht aus")
        ok(f"3368 turn_off, Stehlampe nicht verfuegbar: nur die zwei erreichbaren geschaltet, Satz nennt die Stehlampe ({r})",
           r and r[0] == "2 Lichter aus, Stehlampe reagiert nicht." and r[1] == "ha_aktion"
           and sv == ["light.l3368_a:turn_off", "light.l3368_b:turn_off"] and not ueb, (r, sv, ueb))
        ok("3368 ... Ergebnis und Rueckgaengig-Karten nur fuer die geschalteten", r and r[2].get("anzahl") == 2
           and r[2].get("reagiert_nicht") == ["Stehlampe"] and sorted(ka) == ["Deckenlicht", "Wandlicht"], (r, ka))
        r, sv, ueb, ka = sag(did, "Mach das Licht an")
        ok(f"3368 turn_on, Stehlampe nicht verfuegbar ({r})", r and r[0] == "2 Lichter an, Stehlampe reagiert nicht."
           and sv == ["light.l3368_a:turn_on", "light.l3368_b:turn_on"] and not ueb, (r, sv, ueb))
        # Nachweis: nur Umschalten freigegeben, zweite Lampe nicht verfuegbar
        r, sv, ueb, ka = sag(did_t, "Licht an")
        ok(f"3368 toggle, Ecklampe nicht verfuegbar: Leselampe umgeschaltet, nicht 'nichts geschaltet' ({r})",
           r and r[0] == "1 Licht an, Ecklampe reagiert nicht." and r[1] == "ha_aktion" and sv == ["light.l3368_t1:toggle"]
           and "nichts geschaltet" not in r[0] and ka == ["Leselampe"], (r, sv))
        STATES["light.l3368_t1"]["state"] = "on"
        r, sv, ueb, ka = sag(did_t, "Licht an")
        ok(f"3368 toggle, Leselampe schon an: nichts geschaltet, ehrlich gezaehlt ({r})",
           r and r[0] == "1 Licht an, Ecklampe reagiert nicht." and not sv and not ka and r[2].get("anzahl") == 0
           and r[2].get("schon") == 1, (r, sv))
        STATES["light.l3368_t2"]["state"] = "unknown"
        STATES["light.l3368_t1"]["state"] = "off"
        r, sv, ueb, ka = sag(did_t, "Licht an")
        ok(f"3368 toggle, Zustand unknown: diese nicht geschaltet, die andere schon ({r})",
           r and r[0] == "1 Licht an, Ecklampe reagiert nicht." and sv == ["light.l3368_t1:toggle"], (r, sv))
        # Pruefer: "unknown" ist in HA verfuegbar (helpers/service.py filtert nur e.available) - bei turn_on/turn_off wie bisher schalten
        STATES["light.l3368_c"]["state"] = "unknown"
        r, sv, ueb, ka = sag(did, "Licht aus")
        ok(f"3368 turn_off, Stehlampe 'unknown': wird geschaltet wie auf main, 'Das Licht ist aus.' ({r})",
           r and r[0] == "Das Licht ist aus." and r[1] == "ha_aktion" and len(sv) == 3 and "light.l3368_c:turn_off" in sv
           and len(ka) == 3, (r, sv, ka))
        # Fehler beim zweiten Licht (HA 500): erstes bleibt genannt, drittes wird noch versucht
        STATES["light.l3368_c"]["state"] = "on"
        MODUS["post_fehler"] = {"light.l3368_b": 500}
        r, sv, ueb, ka = sag(did, "Licht aus")
        MODUS["post_fehler"] = {}
        ok(f"3368 HA-Fehler beim zweiten Licht: kein Abbruch, Teilerfolg und Fehler genannt ({r})",
           r and r[0] == "2 Lichter sind aus. Bei Wandlicht: Home Assistant hat einen Fehler gemeldet." and r[1] == "ha_aktion"
           and sv == ["light.l3368_a:turn_off", "light.l3368_b:turn_off", "light.l3368_c:turn_off"]
           and sorted(ka) == ["Deckenlicht", "Stehlampe"] and r[2].get("anzahl") == 2, (r, sv, ka))
        # Zeitablauf: Dienstaufruf des zweiten Lichts kommt an, die Antwort nicht (unbestaetigt)
        raum_ha.ZEIT_LESEN, MODUS["post_langsam_e"] = 1.0, {"light.l3368_b": 2.5}
        r, sv, ueb, ka = sag(did, "Licht an")
        raum_ha.ZEIT_LESEN, MODUS["post_langsam_e"] = lesen_orig, {}
        time.sleep(2.0)                                 # die Attrappe antwortet noch ins Leere
        ok(f"3368 Zeitablauf beim zweiten Licht: ehrlich 'keine Bestaetigung', die anderen genannt ({r})",
           r and r[0] == "2 Lichter sind an. Bei Wandlicht: Ich habe es an Home Assistant geschickt, aber keine Bestätigung bekommen. "
           "Bitte schau nach, bevor du es noch einmal versuchst." and len(sv) == 3 and sorted(ka) == ["Deckenlicht", "Stehlampe"], (r, sv, ka))
        # Frist zu knapp nach dem ersten Licht: der Rest geht nicht mehr raus, und das wird gesagt
        MODUS["post_langsam_e"] = {"light.l3368_a": 3.0}
        r, sv, ueb, ka = sag(did, "Licht aus", frist=7.5)
        MODUS["post_langsam_e"] = {}
        ok(f"3368 Frist reicht nach dem ersten Licht nicht mehr: Rest nicht gesendet, ehrlich gesagt ({r})",
           r and r[0].startswith("1 Licht ist aus. Bei Wandlicht und Stehlampe: ") and "nichts geschaltet" not in r[0]
           and sv == ["light.l3368_a:turn_off"], (r, sv))
        # Regression: alle erreichbar -> wie bisher
        r, sv, ueb, ka = sag(did, "Licht aus")
        ok(f"3368 alle erreichbar: 'Das Licht ist aus.' wie bisher ({r})", r and r[0] == "Das Licht ist aus." and r[1] == "ha_aktion"
           and len(sv) == 3 and r[2].get("anzahl") == 3 and len(ka) == 3, (r, sv))
        # alle nicht verfuegbar
        for e in ("light.l3368_a", "light.l3368_b", "light.l3368_c"):
            STATES[e]["state"] = "unavailable"
        r, sv, ueb, ka = sag(did, "Licht aus")
        ok(f"3368 alle nicht verfuegbar: 'Keins der Lichter reagiert.', nichts gesendet ({r})",
           r and r[0] == "Keins der Lichter reagiert." and r[1] == "fehler" and not sv and not ka, (r, sv))
        # Entitaet fehlt in HA (404): reagiert nicht
        lampen()
        del STATES["light.l3368_c"]
        r, sv, ueb, ka = sag(did, "Licht aus")
        ok(f"3368 Lampe fehlt in HA (404): reagiert nicht, die anderen geschaltet ({r})",
           r and r[0] == "2 Lichter aus, Stehlampe reagiert nicht." and len(sv) == 2, (r, sv))
        # Zustand nicht lesbar (HA-Fehler beim Lesen): nicht als "reagiert nicht" verdrehen, nichts schalten
        lampen()
        MODUS["get_fehler"] = {"light.l3368_b": 500}
        r, sv, ueb, ka = sag(did, "Licht aus")
        MODUS["get_fehler"] = {}
        ok(f"3368 Zustand nicht lesbar: ehrlicher Fehlersatz, nichts geschaltet ({r})",
           r and r[0] == "Home Assistant hat einen Fehler gemeldet." and r[1] == "fehler" and not sv and "reagiert" not in r[0], (r, sv))
    finally:
        raum_ki.HA = ha_orig
        raum_ha.ZEIT_LESEN = lesen_orig
        MODUS.update({"post_fehler": {}, "post_langsam_e": {}, "get_fehler": {}})
        ha_put(A, {"token": TOK_USER})
        raum_medien._bereich.clear()
        raum_medien._bereich.update(bereich_orig)
        BEREICHE.clear()
        reset_states()
        with connect() as c, c:
            c.execute("DELETE FROM raum_device WHERE uid=? AND name LIKE '%-3368'", (A,))


def nicht_verfuegbar_3381():
    """3381: Aktion an eine nicht verfuegbare Entitaet (HA ueberspringt sie still und antwortet 200 []) meldet nicht mehr Erfolg:
    Schnellweg mit genanntem Geraet, KI-Werkzeug ha_aktion, Display-Knopf und SagaHa.aktion selbst - ehrlicher Satz, KEIN POST,
    keine Rueckgaengig-Karte. "unknown" wird wie bisher geschaltet. Szene/Gruppe: alle Mitglieder unavailable -> nicht gesendet,
    einige -> gesendet, aber "N Geraete reagieren nicht" im Satz bzw. Ergebnis."""
    from saga import raum, raum_ha, raum_ha_display, raum_ki, raum_schnell
    ha = raum_ha.SagaHa()
    did, _ = raum.anlegen(A, "Wohn-3381", "Wohn3381")
    zust = {"light.l3381_stehlampe": "unavailable", "light.l3381_wand": "unknown", "light.l3381_lese": "unavailable",
            "light.l3381_ok": "off", "light.l3381_x1": "unavailable", "light.l3381_x2": "unavailable",
            "light.l3381_grp": "on", "light.l3381_grp_tot": "unavailable", "light.l3381_rest": "off"}
    for e, z in zust.items():
        STATES[e] = st(e, z, friendly_name=e.rsplit("_", 1)[1].capitalize())
    STATES["light.l3381_grp"]["attributes"]["entity_id"] = ["light.l3381_x1", "light.l3381_ok"]
    STATES["scene.l3381_alle"] = st("scene.l3381_alle", "2026-12-09T10:00:00+00:00", friendly_name="Alle",
                                    entity_id=["light.l3381_x1", "light.l3381_x2"])
    STATES["scene.l3381_teil"] = st("scene.l3381_teil", "2026-12-09T10:00:00+00:00", friendly_name="Teil",
                                    entity_id=["light.l3381_x1", "light.l3381_ok"])
    STATES["scene.l3381_grp"] = st("scene.l3381_grp", "2026-12-09T10:00:00+00:00", friendly_name="Mitgruppe",
                                   entity_id=["light.l3381_grp", "light.l3381_x2", "light.l3381_rest"])

    def fg(eid, name, *dienste):
        return {"name": name, "entity_id": eid, "dienste": list(dienste) or [f"{eid.split('.')[0]}.turn_on", f"{eid.split('.')[0]}.turn_off"]}
    liste = [fg("light.l3381_stehlampe", "Stehlampe"), fg("light.l3381_wand", "Wandlicht"),
             fg("light.l3381_lese", "Leselampe", "light.toggle"), fg("light.l3381_ok", "Deckenlicht"),
             fg("light.l3381_grp", "Lichtgruppe", "light.turn_on"), fg("light.l3381_grp_tot", "Totgruppe", "light.turn_on"),
             fg("scene.l3381_alle", "Gaestemodus", "scene.turn_on"), fg("scene.l3381_teil", "Teilszene", "scene.turn_on"),
             fg("scene.l3381_grp", "Mitgruppe", "scene.turn_on")]
    s_, d2_, _ = fg_put(A, did, {"ha_aktionen": liste})
    ok("3381 Freigaben gespeichert", s_ == 200 and len(d2_.get("ha_aktionen") or []) == len(liste), (s_, d2_))
    STATES["light.l3381_grp_tot"]["attributes"]["entity_id"] = ["light.l3381_x1", "light.l3381_x2"]
    ha_orig = raum_ki.HA
    raum_ki.HA = ha

    def dev():
        with connect() as c:
            r = c.execute("SELECT name, raum FROM raum_device WHERE id=?", (did,)).fetchone()
        return {"uid": A, "id": did, "art": "display", "name": r[0], "raum": r[1], "einstellungen": einst_of(did), "kann": frozenset({"ha"})}

    def frei(name, dienst):
        return next(x for x in raum_ki.ha_freigaben(dev()) if x["name"] == name and x["dienst"] == dienst)

    def eintrag(eid, name, dienst):
        return {"name": name, "entity_id": eid, "dienst": dienst}

    def sag(text):
        n0 = len(CALLS)
        st_ = {"karten": [], "aktionen": [], "ende": time.monotonic() + 30}
        a = raum_schnell.erkennen(text)
        r = de(raum_ki.schnell_ausfuehren, dev(), a, st_) if a else "keine Absicht"
        print(f"     3381 '{text}' -> {r!r} | Dienste {len(services(n0))} | Karten {len(st_['karten'])}", flush=True)
        return r, len(services(n0)), st_["karten"]

    def werkzeug(name, wirkung):
        n0 = len(CALLS)
        st_ = {"karten": [], "aktionen": [], "ende": time.monotonic() + 30, "gelesen_je": False, "text": f"{name} {wirkung}"}
        lg = {"aktionen": raum_ki.ha_freigaben(dev())}
        try:
            r = de(raum_ki.w_ha_aktion, dev(), lg, {"name": name, "wirkung": wirkung}, st_)
        except raum_ki._Fehler as ex:
            r = ex
        return r, len(services(n0)), st_["karten"]

    def knopf(name, dienst):
        n0 = len(CALLS)
        d_ = dev()
        d_["einstellungen"] = einst_of(did)
        r = de(raum_ha_display.knopf, d_, {"id": frei(name, dienst)["id"]})
        return r.status_code, json.loads(r.body), len(services(n0))

    try:
        # SagaHa.aktion direkt
        n0 = len(CALLS)
        r = ha.aktion(A, eintrag("light.l3381_stehlampe", "Stehlampe", "light.turn_off"))
        ok("3381 SagaHa.aktion unavailable -> nicht_verfuegbar, kein POST", r == {"ok": False, "grund": "nicht_verfuegbar"} and not services(n0), r)
        ok("3381 ha_fehlertext(nicht_verfuegbar) ehrlich", de(raum_ki.ha_fehlertext, "nicht_verfuegbar") == "Das Gerät reagiert gerade nicht.")
        # Schnellweg mit genanntem Geraet
        r, sv, ka = sag("Mach die Stehlampe aus")
        ok(f"3381 Schnellweg: 'Stehlampe reagiert gerade nicht.', kein POST, keine Karte ({r})",
           r and r[0] == "Stehlampe reagiert gerade nicht." and r[1] == "fehler" and sv == 0 and not ka, (r, sv, ka))
        r, sv, ka = sag("Mach die Stehlampe an")
        ok("3381 Schnellweg an: ebenso", r and r[0] == "Stehlampe reagiert gerade nicht." and sv == 0 and not ka, (r, sv, ka))
        # nur Umschalten freigegeben, Zustand unavailable
        r, sv, ka = sag("Mach die Leselampe an")
        ok(f"3381 Schnellweg toggle unavailable: reagiert gerade nicht, nichts gesendet ({r})",
           r and r[0] == "Leselampe reagiert gerade nicht." and sv == 0 and not ka, (r, sv, ka))
        # unknown wird weiter geschaltet
        r, sv, ka = sag("Mach das Wandlicht aus")
        ok(f"3381 unknown wird weiter gesendet ({r})", r and r[1] == "ha_aktion" and sv == 1 and len(ka) == 1 and "reagiert" not in r[0], (r, sv, ka))
        ok("3381 SagaHa.aktion unknown -> ok", ha.aktion(A, eintrag("light.l3381_wand", "Wandlicht", "light.turn_on")) == {"ok": True})
        # KI-Werkzeug
        r, sv, ka = werkzeug("Stehlampe", "aus")
        ok(f"3381 Werkzeug ha_aktion: Fehler 'reagiert gerade nicht', kein POST, keine Karte ({r})",
           isinstance(r, raum_ki._Fehler) and str(r) == "Stehlampe reagiert gerade nicht." and sv == 0 and not ka, (r, sv, ka))
        r, sv, ka = werkzeug("Leselampe", "umschalten")
        ok("3381 Werkzeug toggle unavailable: reagiert gerade nicht", isinstance(r, raum_ki._Fehler)
           and str(r) == "Leselampe reagiert gerade nicht." and sv == 0 and not ka, (r, sv, ka))
        r, sv, ka = werkzeug("Wandlicht", "an")
        ok("3381 Werkzeug unknown: geschaltet, Karte", isinstance(r, dict) and r.get("ok") is True and sv == 1 and len(ka) == 1, (r, sv, ka))
        r, sv, ka = werkzeug("Deckenlicht", "an")
        ok("3381 Werkzeug verfuegbare Lampe: ok ohne Zusatz", isinstance(r, dict) and r.get("ok") is True and "reagieren_nicht" not in r
           and sv == 1 and len(ka) == 1, (r, sv, ka))
        # Knopf
        s_, b, sv = knopf("Stehlampe", "light.turn_off")
        ok(f"3381 Knopf: 502, Satz 'reagiert gerade nicht', kein POST, kein Erfolg ({b})",
           s_ == 502 and b.get("sagen") == "Stehlampe reagiert gerade nicht." and "ok" not in b and sv == 0, (s_, b, sv))
        s_, b, sv = knopf("Wandlicht", "light.turn_off")
        ok("3381 Knopf unknown: Erfolg", s_ == 200 and b.get("ok") is True and sv == 1, (s_, b, sv))
        # Szene / Gruppe
        n0 = len(CALLS)
        r = ha.aktion(A, eintrag("scene.l3381_alle", "Gaestemodus", "scene.turn_on"))
        ok("3381 Szene, alle Mitglieder unavailable: nicht gesendet", r == {"ok": False, "grund": "nicht_verfuegbar"} and not services(n0), r)
        r = ha.aktion(A, eintrag("light.l3381_grp_tot", "Totgruppe", "light.turn_on"))
        ok("3381 Gruppe unavailable: nicht gesendet", r == {"ok": False, "grund": "nicht_verfuegbar"} and not services(n0), r)
        r = ha.aktion(A, eintrag("scene.l3381_teil", "Teilszene", "scene.turn_on"))
        ok("3381 Szene, ein Mitglied unavailable: gesendet, teilweise=1", r == {"ok": True, "teilweise": 1} and len(services(n0)) == 1, r)
        n0 = len(CALLS)
        r = ha.aktion(A, eintrag("scene.l3381_grp", "Mitgruppe", "scene.turn_on"))
        ok("3381 Szene -> Gruppe (1 von 2 tot) + Lampe (1 tot) + ok: teilweise=2", r == {"ok": True, "teilweise": 2} and len(services(n0)) == 1, r)
        r = ha.aktion(A, eintrag("light.l3381_grp", "Lichtgruppe", "light.turn_on"))
        ok("3381 Lichtgruppe mit einem toten Mitglied: teilweise=1", r == {"ok": True, "teilweise": 1}, r)
        r, sv, ka = sag("Schalte Gaestemodus an")
        ok(f"3381 Schnellweg Szene alle tot: ehrlich, kein POST ({r})", r and r[0] == "Gaestemodus reagiert gerade nicht." and sv == 0 and not ka, (r, sv, ka))
        r, sv, ka = werkzeug("Teilszene", "Szene aktivieren")
        ok("3381 Werkzeug Szene teilweise: Ergebnis nennt reagieren_nicht", isinstance(r, dict) and r.get("reagieren_nicht") == 1 and sv == 1, (r, sv))
        # Pruefer: _ha_kurz darf ein Teilergebnis nicht zur reinen Bestaetigung verkuerzen (Modellrunde sagt es)
        lg_ = {"aktionen": raum_ki.ha_freigaben(dev())}
        calls_ = [{"name": "ha_aktion", "input": {"name": "Teilszene", "wirkung": "Szene aktivieren"}}]
        kurz_teil = de(raum_ki._ha_kurz, lg_, {"art": "ha"}, calls_,
                       [{"content": raum_ki._rahmen("r1", "ha_aktion", r)}], "Teilszene an")
        kurz_voll = de(raum_ki._ha_kurz, lg_, {"art": "ha"}, calls_,
                       [{"content": raum_ki._rahmen("r1", "ha_aktion", {k: v for k, v in r.items() if k != "reagieren_nicht"})}], "Teilszene an")
        ok(f"3381 _ha_kurz: Teilergebnis nicht verkuerzt, volles schon ({kurz_teil!r}, {kurz_voll!r})",
           kurz_teil is None and isinstance(kurz_voll, str) and kurz_voll, (kurz_teil, kurz_voll))
        s_, b, sv = knopf("Teilszene", "scene.turn_on")
        ok(f"3381 Knopf Szene teilweise: Erfolg mit Zusatz ({b.get('sagen')})", s_ == 200 and b.get("ok") is True
           and b.get("sagen") == "Teilszene ist aktiviert. 1 Gerät reagiert nicht.", (s_, b))
        s_, b, sv = knopf("Gaestemodus", "scene.turn_on")
        ok("3381 Knopf Szene alle tot: 502, kein POST", s_ == 502 and b.get("sagen") == "Gaestemodus reagiert gerade nicht." and sv == 0, (s_, b, sv))
        # Zusatzsatz bei Teilerfolg (Mehrzahl, leer ohne Feld)
        ok("3381 Zusatzsatz Mehrzahl", de(raum_ki.teilweise_satz, {"reagieren_nicht": 2}) == "2 Geräte reagieren nicht."
           and de(raum_ki.teilweise_satz, {}) == "")
    finally:
        raum_ki.HA = ha_orig
        reset_states()
        with connect() as c, c:
            c.execute("DELETE FROM raum_device WHERE uid=? AND name LIKE '%-3381'", (A,))


def medien_nicht_verfuegbar_3401():
    """3401: Medien- und Music-Assistant-Aktionen an einen nicht verfuegbaren Player (Zustand unavailable; HA ueberspringt ihn beim
    Dienstaufruf still und antwortet 200 []) melden nie Erfolg. Diese Wege gehen NICHT ueber SagaHa.aktion, sondern mit eigenem
    POST an /api/services: medien_befehl (Knopf, Sprache, Ducking), musik_spielen (Sprache), bibliothek_spielen (Bibliothek am
    Display). Jeder liest vorher den Zustand: unavailable/unknown -> nicht_gefunden, KEIN POST, HA ueberspringt nichts. Dazu die
    Ebene darueber (Satz an die Person, Antwort des Knopfs) und ein Gegenstueck mit verfuegbarem Player (POST geht raus)."""
    from saga import raum, raum_ha, raum_ki, raum_medien
    ha = raum_ha.SagaHa()
    did, _ = raum.anlegen(A, "Musik-3401", "Musik3401")
    bits = (raum_ha.MF_PAUSE | raum_ha.MF_VOLUME_SET | raum_ha.MF_PLAY_MEDIA | raum_ha.MF_SHUFFLE_SET | raum_ha.MF_ENQUEUE
            | raum_ha.MF_PLAY | raum_ha.MF_NEXT)
    spieler = {"media_player.m3401_weg": ("Weg", "unavailable"), "media_player.m3401_unbek": ("Unbekannt", "unknown"),
               "media_player.m3401_da": ("Da", "paused")}
    for e, (n, z) in spieler.items():
        STATES[e] = st(e, z, friendly_name=n, supported_features=bits, volume_level=0.4)
    liste = [{"name": n, "entity_id": e, "dienste": ["media_player.media_pause"]} for e, (n, _z) in spieler.items()]
    s_, d2_, _ = fg_put(A, did, {"ha_aktionen": liste})
    ok("3401 Freigaben gespeichert", s_ == 200 and len(d2_.get("ha_aktionen") or []) == len(liste), (s_, d2_))
    ha_orig = raum_ki.HA
    raum_ki.HA = ha

    def dev():
        with connect() as c:
            r = c.execute("SELECT name, raum FROM raum_device WHERE id=?", (did,)).fetchone()
        return {"uid": A, "id": did, "art": "display", "name": r[0], "raum": r[1], "einstellungen": einst_of(did), "kann": frozenset({"ha"})}

    def ein(eid):
        return {"entity_id": eid, "name": spieler[eid][0]}

    def lauf(fn, *a, **kw):
        n0, u0 = len(CALLS), len(UEBERSPRUNGEN)
        r = fn(*a, **kw)
        return r, len(services(n0)), UEBERSPRUNGEN[u0:]

    play = [{"was": "play", "uri": "library://track/1", "art": "track", "enqueue": "replace"}]
    mischen = [{"was": "shuffle", "an": False}] + play
    try:
        for eid in ("media_player.m3401_weg", "media_player.m3401_unbek"):
            e = ein(eid)
            faelle = [("medien_befehl pausieren", lambda: ha.medien_befehl(A, e, "pausieren")),
                      ("medien_befehl lautstaerke", lambda: ha.medien_befehl(A, e, "lautstaerke", wert=0.3)),
                      ("medien_befehl pegel (Ducking)", lambda: ha.medien_befehl(A, e, "pegel", pegel=0.2)),
                      ("medien_befehl pegel zurueck (wiederher)", lambda: ha.medien_befehl(A, e, "pegel", pegel=0.2, wiederher=True)),
                      ("musik_spielen play", lambda: ha.musik_spielen(A, e, play)),
                      ("musik_spielen shuffle+play", lambda: ha.musik_spielen(A, e, mischen)),
                      ("bibliothek_spielen", lambda: ha.bibliothek_spielen(A, e, "library://track/1", "track", "play")),
                      ("bibliothek_lesen browse", lambda: ha.bibliothek_lesen(A, e, "browse_media", {}))]
            for name, f in faelle:
                r, sv, ueb = lauf(f)
                ok(f"3401 {eid.rsplit('_', 1)[1]} {name}: nicht_verfuegbar (3410), kein POST, nichts uebersprungen ({r.get('grund')})",
                   r.get("ok") is False and r.get("grund") == "nicht_verfuegbar" and sv == 0 and not ueb, (r, sv, ueb))
        # Ebene darueber: Satz bzw. Antwort an die Person ist ein Fehler, nie eine Erfolgsmeldung
        d_ = dev()
        p = next(x for x in raum_ki.medien_spieler(d_) if x["entity_id"] == "media_player.m3401_weg")
        r, sv, ueb = lauf(de, raum_medien._fertig, d_, p, "pausieren", time.monotonic() + 20)
        r_fertig = r
        ok(f"3401 Sprache/Knopf-Ebene _fertig: Fehler, kein POST ({r})", r.get("status") == "fehler" and "fehler" in r and sv == 0 and not ueb, (r, sv, ueb))
        r, sv, ueb = lauf(de, raum_medien.befehl, d_, p["id"], {"befehl": "pausieren"})
        b = json.loads(r.body) if hasattr(r, "body") else r
        ok(f"3401 Knopf (raum_medien.befehl): 502, kein ok, kein POST ({getattr(r, 'status_code', r)})",
           getattr(r, "status_code", 0) == 502 and "ok" not in b and sv == 0 and not ueb, (getattr(r, "status_code", r), b, sv, ueb))
        # Gegenstueck: verfuegbarer Player -> POST geht raus, Erfolg
        e = ein("media_player.m3401_da")
        for name, f, n_soll in (("medien_befehl pausieren", lambda: ha.medien_befehl(A, e, "pausieren"), 1),
                                ("musik_spielen shuffle+play", lambda: ha.musik_spielen(A, e, mischen), 2),
                                ("bibliothek_spielen", lambda: ha.bibliothek_spielen(A, e, "library://track/1", "track", "play"), 1)):
            r, sv, ueb = lauf(f)
            ok(f"3401 verfuegbarer Player {name}: ok, {n_soll} POST", r.get("ok") is True and sv == n_soll and not ueb, (r, sv, ueb))
        ok("3401 Saetze: nicht_gefunden ist ein Fehlersatz (kein Erfolg)",
           de(raum_ki.ha_fehlertext, "nicht_gefunden") == "Das Gerät gibt es in Home Assistant nicht mehr.")
        # 3410: getrennter Player heisst "reagiert gerade nicht" (mit Namen), nicht "gibt es nicht mehr"; ohne Namen der Allgemeinsatz
        ok("3410 Satz mit Namen", de(raum_ki.ha_fehlertext, "nicht_verfuegbar", "Küche") == "Küche reagiert gerade nicht.")
        ok("3410 Satz ohne Namen", de(raum_ki.ha_fehlertext, "nicht_verfuegbar") == "Das Gerät reagiert gerade nicht.")
        ok("3410 Fehler-Ebene _fertig nennt den Player",
           r_fertig.get("fehler") == "Weg reagiert gerade nicht." and "nicht mehr" not in r_fertig.get("fehler", ""), r_fertig)
        ok("3410 Knopf-Antwort nennt den Player", b.get("error") == "Weg reagiert gerade nicht.", b)
        from saga import raum_musik
        ok("3410 Musik-Satz nennt den Player", de(raum_musik._fehlersatz, {"status": "fehler", "grund": "nicht_verfuegbar", "player": "Weg"}, {})
           == "Weg reagiert gerade nicht.")
        from saga import raum_bibliothek
        rb = de(raum_bibliothek._ha_fehler, {"grund": "nicht_verfuegbar"}, "Weg")
        ok("3410 Bibliothek-Antwort nennt den Player", json.loads(rb.body).get("error") == "Weg reagiert gerade nicht.", rb.body)
    finally:
        raum_ki.HA = ha_orig
        reset_states()
        with connect() as c, c:
            c.execute("DELETE FROM raum_device WHERE uid=? AND name LIKE '%-3401'", (A,))


def licht_raum_3369():
    """3369: "Licht an/aus" ohne Raumangabe an einem Geraet, in dessen Raum kein freigegebenes Licht liegt (Bereich fehlt in HA
    bzw. hat keine dieser Lichter) -> "Im Raum X kenne ich keine Lichter.", nichts geschaltet, keine KI; Geraet ohne Raum ->
    eigener Satz; Bereiche unbekannt (Token ohne Admin, HA tot) -> nie dieser Satz (bisheriger Weg). Bisheriger Weg bleibt, wenn
    ein passendes Licht keinen Bereich hat, ein Schalter-Licht im Raum steht oder eine Freigabe nur "Licht" heisst.
    Raumname: Gross/Klein, Leerzeichen, Umlaute, fuehrendes "Echo"; zwei Bereiche nach dem Angleichen -> nur der genau gleiche,
    sonst nichts. Hinweis in der Verwaltung (raum_ha.licht_hinweis, GET .../ha -> licht)."""
    from saga import raum, raum_ha, raum_ki, raum_medien, raum_schnell
    ha = raum_ha.SagaHa()
    did_a, _ = raum.anlegen(A, "Echo-3369", "Arbeit3369")              # Bereich fehlt in HA
    did_b, _ = raum.anlegen(A, "Echo-b-3369", "Werk3369")              # Bereich gibt es (light.l3369_werk), aber nicht freigegeben
    did_l, _ = raum.anlegen(A, "Leer-3369", "Leer3369")                # gar keine Freigabe
    did_o, _ = raum.anlegen(A, raum.STANDARD_NAME, "")                  # ohne Raum
    did_n, _ = raum.anlegen(A, "Norm-3369", "Echo büro 3369")          # Raum mit "Echo" und Umlaut, Bereich "Buero3369"
    did_z, _ = raum.anlegen(A, "Zwei-3369", "Küche3369")                # zwei Bereiche nach dem Angleichen: Küche3369, Kueche3369
    did_y, _ = raum.anlegen(A, "Zwei-b-3369", "küche 3369")             # keiner genau gleich -> kein Raten
    did_f, _ = raum.anlegen(A, "Flur-3369", "Flur3369")                 # passendes Licht ohne Bereich -> bisheriger Weg
    did_s, _ = raum.anlegen(A, "Gang-3369", "Gang3369")                 # Schalter-Licht (switch.*) im Raum
    did_x, _ = raum.anlegen(A, "Ein-3369", "Ein3369")                   # Freigabe heisst nur "Licht"
    did_st, _ = raum.anlegen(A, "Steh-3369", "Arbeitszimmer3369")       # Pruefung: switch "Stehlampe" im Bereich des Raums
    did_df, _ = raum.anlegen(A, "Fluter-3369", "Diele3369")             # Pruefung: light "Deckenfluter" ohne Bereich
    did_ed, _ = raum.anlegen(A, "Echo Dot 3369", "")                    # Raum nur aus dem Geraetenamen
    did_lp, _ = raum.anlegen(A, "Kammer-3369", "Kammer3369")            # Pruefung 2: "Lampe" (Wohnen) + "Badlicht" (Bad)
    for e, n, bereich in (("light.l3369_wohn", "Wohnzimmerlicht", "Wohnen3369"), ("light.l3369_bad", "Badlicht", "Bad3369"),
                          ("light.l3369_werk", "Werklicht", "Werk3369"), ("light.l3369_buero", "Büro Decke", "Buero3369"),
                          ("light.l3369_k1", "Küche Decke", "Küche3369"), ("light.l3369_k2", "Küche Insel", "Kueche3369"),
                          ("light.l3369_frei", "Flurlicht", ""), ("light.l3369_nur", "Licht", "Wohnen3369")):
        STATES[e] = st(e, "off", friendly_name=n)
        BEREICHE[e] = bereich
    STATES["switch.l3369_gang"] = st("switch.l3369_gang", "off", friendly_name="Ganglicht")
    BEREICHE["switch.l3369_gang"] = "Gang3369"
    STATES["switch.l3369_steh"] = st("switch.l3369_steh", "off", friendly_name="Stehlampe")
    BEREICHE["switch.l3369_steh"] = "Arbeitszimmer3369"
    STATES["light.l3369_lampe"] = st("light.l3369_lampe", "off", friendly_name="Lampe")
    BEREICHE["light.l3369_lampe"] = "Wohnen3369"
    STATES["light.l3369_fluter"] = st("light.l3369_fluter", "off", friendly_name="Deckenfluter")
    BEREICHE["light.l3369_fluter"] = ""

    def fg(eid, name, dom="light"):
        return {"name": name, "entity_id": eid, "dienste": [f"{dom}.turn_on", f"{dom}.turn_off"]}
    zwei = [fg("light.l3369_wohn", "Wohnzimmerlicht"), fg("light.l3369_bad", "Badlicht")]
    freigaben = {did_a: zwei, did_b: zwei, did_o: zwei, did_n: zwei + [fg("light.l3369_buero", "Büro Decke")],
                 did_z: [fg("light.l3369_k1", "Küche Decke"), fg("light.l3369_k2", "Küche Insel")],
                 did_y: [fg("light.l3369_k1", "Küche Decke"), fg("light.l3369_k2", "Küche Insel")],
                 did_f: [fg("light.l3369_frei", "Flurlicht"), fg("light.l3369_bad", "Bad Spiegel")],        # Spiegel passt nicht zu "Licht"
                 did_s: [fg("switch.l3369_gang", "Ganglicht", "switch"), fg("light.l3369_bad", "Bad Spiegel")],
                 did_x: [fg("light.l3369_nur", "Licht"), fg("light.l3369_bad", "Badlicht")],
                 did_st: [fg("switch.l3369_steh", "Stehlampe", "switch"), fg("light.l3369_bad", "Badlicht")],
                 did_df: [fg("light.l3369_fluter", "Deckenfluter"), fg("light.l3369_bad", "Badlicht")],
                 did_ed: zwei,
                 did_lp: [fg("light.l3369_lampe", "Lampe"), fg("light.l3369_bad", "Badlicht")]}
    for d_, liste in freigaben.items():
        s_, d2_, _ = fg_put(A, d_, {"ha_aktionen": liste})
        ok("3369 Freigaben gespeichert", s_ == 200 and len(d2_.get("ha_aktionen") or []) == len(liste), (s_, d2_))
    s_, d2_, _ = ha_put(A, {"token": TOK_ADMIN})
    ok("3369 Admin-Token gesetzt", s_ == 200, (s_, d2_))
    ha_orig, bereich_orig = raum_ki.HA, dict(raum_medien._bereich)
    raum_ki.HA = ha
    raum_medien._bereich.clear()
    raum_medien._bereich_aus.clear()

    def dev(d_, art="echo"):
        with connect() as c:
            r = c.execute("SELECT name, raum FROM raum_device WHERE id=?", (d_,)).fetchone()
        return {"uid": A, "id": d_, "art": art, "name": r[0], "raum": r[1], "einstellungen": einst_of(d_), "kann": frozenset({"ha"})}

    def sag(d_, text, art="echo"):
        n0 = len(CALLS)
        st_ = {"karten": [], "aktionen": [], "ende": time.monotonic() + 30}
        a = raum_schnell.erkennen(text)
        r = raum_ki.schnell_ausfuehren(dev(d_, art), a, st_) if a else "keine Absicht"
        return r, sorted(json.loads(c[3])["entity_id"] + ":" + c[1].rsplit("/", 1)[1] for c in services(n0))
    kenne = "kenne ich keine Lichter"
    try:
        r, sv = sag(did_a, "Licht aus")
        ok(f"3369 Echo, Bereich fehlt in HA: 'Licht aus' -> ehrlicher Satz, nichts geschaltet, keine KI ({r}, {sv})",
           r and r[0] == "Im Raum Arbeit3369 kenne ich keine Lichter." and r[1] == "fehler" and r[2].get("fehler") == "keine_lichter"
           and not sv, (r, sv))
        r, sv = sag(did_a, "Mach das Licht an", "display")
        ok(f"3369 ... auch 'Mach das Licht an' am Display ({r})", r and r[0] == "Im Raum Arbeit3369 kenne ich keine Lichter." and not sv, (r, sv))
        r, sv = sag(did_b, "Licht an")
        ok(f"3369 Bereich gibt es, hat aber kein freigegebenes Licht: ehrlicher Satz ({r})",
           r and r[0] == "Im Raum Werk3369 kenne ich keine Lichter." and not sv, (r, sv))
        r, sv = sag(did_l, "Licht an")
        ok(f"3369 gar keine Freigabe: ehrlicher Satz statt KI ({r})", r and r[0] == "Im Raum Leer3369 kenne ich keine Lichter." and not sv, (r, sv))
        r, sv = sag(did_o, "Licht an")
        ok(f"3369 Geraet ohne Raum: eigener Satz ({r})",
           r and r[0] == "Ich weiß nicht, in welchem Raum ich stehe. Sag mir den Raum oder trag mir in Saga einen Raum ein."
           and r[2].get("fehler") == "ohne_raum" and not sv, (r, sv))
        r, sv = sag(did_a, "Mach das Licht im Bad an")
        ok(f"3369 mit Raumangabe wie bisher (ha_finden): Badlicht ({sv})", sv == ["light.l3369_bad:turn_on"], (r, sv))
        r, sv = sag(did_a, "Wohnzimmerlicht an")
        ok(f"3369 mit Namen wie bisher ({sv})", sv == ["light.l3369_wohn:turn_on"], (r, sv))
        r, sv = sag(did_n, "Licht an")
        ok(f"3369 Raum 'Echo büro 3369' trifft Bereich 'Buero3369' ({r}, {sv})", r and r[1] == "ha_aktion" and sv == ["light.l3369_buero:turn_on"], (r, sv))
        r, sv = sag(did_z, "Licht an")
        ok(f"3369 zwei Bereiche nach dem Angleichen: nur der genau gleiche ({sv})", sv == ["light.l3369_k1:turn_on"], (r, sv))
        r, sv = sag(did_y, "Licht an")
        ok(f"3369 zwei Bereiche, keiner genau gleich: kein Raten, nichts geschaltet, kein 'keine Lichter' ({r}, {sv})",
           not sv and not (r and kenne in r[0]), (r, sv))
        r, sv = sag(did_f, "Licht an")
        ok(f"3369 passendes Licht ohne HA-Bereich: kein Satz, KI, nichts geschaltet ({r}, {sv})", r is None and not sv, (r, sv))
        r, sv = sag(did_s, "Licht an")
        ok(f"3369 Schalter-Licht (switch) im Raum: kein Satz, KI, nichts geschaltet ({r}, {sv})", r is None and not sv, (r, sv))
        r, sv = sag(did_st, "Licht an")
        ok(f"P3369 switch 'Stehlampe' im Bereich des Raums, Badlicht woanders: kein Satz, Badlicht nicht geschaltet ({r}, {sv})",
           r is None and not sv, (r, sv))
        r, sv = sag(did_df, "Licht an")
        ok(f"P3369 light 'Deckenfluter' ohne Bereich: kein Satz, nichts geschaltet ({r}, {sv})", r is None and not sv, (r, sv))
        r, sv = sag(did_lp, "Licht an")
        ok(f"P2-3369 'Lampe' woanders + 'Badlicht' woanders, 'Licht an': ha_finden traefe Badlicht -> KI, nichts geschaltet ({r}, {sv})",
           r is None and not sv, (r, sv))
        r, sv = sag(did_lp, "Mach die Lampe an")
        ok(f"P2-3369 ... 'Mach die Lampe an' trifft die Freigabe 'Lampe' wie bisher ({sv})", sv == ["light.l3369_lampe:turn_on"], (r, sv))
        r, sv = sag(did_ed, "Licht an")
        ok(f"P3369 Raum nur aus dem Geraetenamen ('Echo Dot'): 'ohne Raum'-Satz statt 'Im Raum Echo Dot' ({r})",
           r and r[0].startswith("Ich weiß nicht, in welchem Raum ich stehe.") and not sv, (r, sv))
        r, sv = sag(did_x, "Licht an")
        ok(f"3369 Freigabe heisst nur 'Licht': die meint der Nutzer ({r}, {sv})", sv == ["light.l3369_nur:turn_on"], (r, sv))
        # Hinweis in der Verwaltung (im Prozess, dieselbe Pruefung wie die Sprache)
        h = {d_: raum_ki._in_sprache("de", lambda d_=d_: raum_ha.licht_hinweis(A, d_)) for d_ in (did_a, did_b, did_o, did_n, did_st, did_df, did_x, did_lp)}
        ok(f"P2-3369 Hinweis: 'Lampe' + 'Badlicht' -> unklar, nicht 'schaltet die Freigabe Lampe' ({h[did_lp]})",
           h[did_lp] and h[did_lp]["lage"] == "unklar" and "Lampe" not in h[did_lp]["text"], h[did_lp])
        ok(f"P3369 Hinweis: switch 'Stehlampe' im Raum -> nicht keine ({h[did_st]})", h[did_st] and h[did_st]["lage"] == "unklar", h[did_st])
        ok(f"P3369 Hinweis: 'Deckenfluter' ohne Bereich -> nicht keine ({h[did_df]})", h[did_df] and h[did_df]["lage"] == "unklar", h[did_df])
        ok(f"P3369 Hinweis: Freigabe 'Licht' -> name ({h[did_x]})", h[did_x] and h[did_x]["lage"] == "name"
           and h[did_x]["text"] == "„Licht an“ ohne Raumangabe schaltet hier die Freigabe „Licht“.", h[did_x])
        ok(f"3369 Hinweis: Bereich fehlt -> keine ({h[did_a]})", h[did_a] and h[did_a]["lage"] == "keine" and "Arbeit3369" in h[did_a]["text"], h)
        ok("3369 Hinweis: Bereich ohne Licht -> keine", h[did_b] and h[did_b]["lage"] == "keine", h)
        ok("3369 Hinweis: ohne Raum -> ohne_raum", h[did_o] and h[did_o]["lage"] == "ohne_raum" and h[did_o]["text"].startswith("Kein Raum eingetragen"), h)
        ok(f"3369 Hinweis: Lichter im Raum -> ok, Anzahl ({h[did_n]})", h[did_n] and h[did_n]["lage"] == "ok"
           and h[did_n]["text"] == "„Licht an“ ohne Raumangabe schaltet hier 1 Licht im Bereich „Buero3369“.", h)
        s_, d_, _ = call("GET", f"/api/settings/raum/{did_a}/ha", A)
        ok(f"3369 GET .../ha traegt den Hinweis ({s_}, {d_.get('licht')})", s_ == 200 and isinstance(d_.get("licht"), dict)
           and d_["licht"].get("lage") in ("keine", "unbekannt") and d_["licht"].get("text"), d_)
        # HA tot: Bereiche unbekannt -> nie "keine Lichter"
        raum_medien._bereich.clear()
        raum_medien._bereich_aus.clear()
        MODUS["tot"] = True
        try:
            r, sv = sag(did_a, "Licht aus")
        finally:
            MODUS["tot"] = False
        ok(f"3369 HA tot: kein 'kenne keine Lichter', nichts geschaltet ({r}, {sv})", not sv and not (r and kenne in r[0]), (r, sv))
        # Token ohne Admin: Bereiche unbekannt -> bisheriger Weg, nie "keine Lichter"
        ha_put(A, {"token": TOK_USER})
        raum_medien._bereich.clear()
        raum_medien._bereich_aus.clear()
        r, sv = sag(did_a, "Licht aus")
        ok(f"3369 Token ohne Admin: kein 'kenne keine Lichter', nichts geschaltet ({r}, {sv})", not sv and not (r and kenne in r[0]), (r, sv))
        h = raum_ki._in_sprache("de", lambda: raum_ha.licht_hinweis(A, did_a))
        ok(f"3369 Hinweis ohne Admin: unbekannt, nennt Admin ({h})", h and h["lage"] == "unbekannt" and "Admin" in h["text"]
           and "kenne" not in h["text"], h)
        r, sv = sag(did_l, "Licht an")
        ok(f"3369 ohne Admin, aber gar kein Licht freigegeben: Satz stimmt trotzdem ({r})",
           r and r[0] == "Im Raum Leer3369 kenne ich keine Lichter." and not sv, (r, sv))
    finally:
        raum_ki.HA = ha_orig
        MODUS["tot"] = False
        ha_put(A, {"token": TOK_USER})
        raum_medien._bereich.clear()
        raum_medien._bereich.update(bereich_orig)
        raum_medien._bereich_aus.clear()
        BEREICHE.clear()
        reset_states()
        with connect() as c, c:
            c.execute("DELETE FROM raum_device WHERE uid=? AND (name LIKE '%-3369' OR id IN (?, ?))", (A, did_o, did_ed))


def rcall(m, p, tok, body=None):
    s, d, raw = call(m, p, tok, body)
    RAUM_ANTWORTEN.append(raw)
    return s, d, raw


def sprich(tok, text):
    return rcall("POST", "/api/raum/v1/sprache", tok, {"text": text, "sprache": "de"})


def sprache_http(did, dtok, U1):
    """2962: Sprach-Endpunkt, Knoepfe, /zustand und Rueckgaengig gegen die HA-Attrappe (Server mit eingehaengtem SagaHa).
    Ohne KI-Schluessel: An/Aus laeuft ueber den Schnellweg; alles andere endet bei 503 raum_ki_aus (nichts geht nach aussen)."""
    from saga import raum, raum_ha
    # 3289: die Aktionen hier im alten Format (ein Eintrag je Aktion, wie vor Migration 55) direkt in die Datenbank - prueft,
    # dass Leser das alte Format weiter verstehen; das neue Format prueft freigabe_3289
    s, d, _ = fg_put(A, did, {"ha_aktionen": [], "ha_anzeigen": [{"name": "Temperatur", "entity_id": "sensor.temp"}]})
    set_einst(did, {"ha_aktionen": [
        {"id": "k1", "name": "Küchenlicht an", "entity_id": "light.kueche", "dienst": "light.turn_on", "device_class": ""},
        {"id": "k2", "name": "Küchenlicht aus", "entity_id": "light.kueche", "dienst": "light.turn_off", "device_class": ""},
        {"id": "k3", "name": "Kochen", "entity_id": "scene.kochen", "dienst": "scene.turn_on", "device_class": ""}]})
    ids = {x["name"]: x["id"] for x in einst_of(did).get("ha_aktionen") or []}
    ok("2962: Freigaben fuer den Sprachtest gespeichert", s == 200 and len(ids) == 3, (s, d))

    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Mach das Licht in der Küche an")
    sv = services(n0)
    k = (d.get("karten") or [{}])[0]
    ok(f"Sprache 'Mach das Licht in der Küche an': Schnellweg ohne KI, genau light.turn_on ({d.get('sagen')})",
       s == 200 and d.get("schnellweg") is True and d.get("sagen") == "Das Licht in der Küche ist an." and len(sv) == 1
       and sv[0][1] == "/api/services/light/turn_on" and json.loads(sv[0][3]) == {"entity_id": "light.kueche"}, (s, d, sv))
    ok("... Karte 'aktion' mit Rueckgaengig (Gegen-Aktion freigegeben)", k.get("art") == "aktion" and k.get("name") == "Küchenlicht an"
       and str(k.get("rueckgaengig") or "").startswith("rg_"), k)
    n0 = len(CALLS)
    s, d, _ = rcall("POST", "/api/raum/v1/rueckgaengig", dtok, {"token": k.get("rueckgaengig")})
    ok("Rueckgaengig schaltet aus (light.turn_off)", s == 200 and d.get("wirkung") == "ha"
       and [c[1] for c in services(n0)] == ["/api/services/light/turn_off"], (s, d, services(n0)))
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Küchenlicht aus")
    ok(f"Sprache 'Küchenlicht aus' -> light.turn_off ({d.get('sagen')})", s == 200 and d.get("sagen") == "Küchenlicht ist aus."
       and [c[1] for c in services(n0)] == ["/api/services/light/turn_off"], (s, d))
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Mach die Kaffeemaschine an")
    ok(f"nicht freigegebene Lampe: kein Schnellweg, kein Aufruf an HA ({s} {code(d)})",
       s == 503 and code(d) == "raum_ki_aus" and not services(n0), (s, d))
    # 3086: Die Sprach-Aktionen oben haben light.kueche geschaltet; so lange (raum_ha_display.FRISCH_S = 15 s) legt der
    # Server den Zustand nicht ab. Abwarten, damit die Pruefungen des Zwischenspeichers unten den Normalfall sehen.
    time.sleep(15.5)

    # /zustand: ohne kann wie bisher (keine HA-Anfrage), mit kann=ha Knoepfe und Anzeigen ohne Interna
    n0 = len(CALLS)
    s, d, _ = rcall("GET", "/api/raum/v1/zustand", dtok)
    ok("/zustand ohne kann: aktionen und ha_anzeigen leer, HA nicht gefragt (aeltere Displays)",
       s == 200 and d.get("aktionen") == [] and d.get("ha_anzeigen") == [] and len(CALLS) == n0, d)
    n1 = len(CALLS)
    s, d, raw = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    gets = [c[1] for c in CALLS[n1:] if c[0] == "GET"]
    ok(f"3086: Zustand der Knopf-Entitaet: ein HA-Aufruf fuer zwei Aktionen, keiner fuer die Szene ({gets})",
       gets.count("/api/states/light.kueche") == 1 and not any("scene" in g for g in gets), gets)
    ak = {x["name"]: x for x in d.get("aktionen") or []}
    ok("3086: Knopf mit art, zustand, erreichbar", (ak["Küchenlicht an"]["art"], ak["Küchenlicht an"]["zustand"], ak["Küchenlicht an"]["erreichbar"])
       == ("light", "on", True) and ak["Küchenlicht aus"]["zustand"] == "on", ak)
    ok("3086: Szene: art scene, kein Zustand, erreichbar", (ak["Kochen"]["art"], ak["Kochen"]["zustand"], ak["Kochen"]["erreichbar"])
       == ("scene", "", True), ak.get("Kochen"))
    ok("3086: Anzeige mit art", [x.get("art") for x in d.get("ha_anzeigen") or []] == ["sensor"], d.get("ha_anzeigen"))
    ok(f"/zustand?kann=ha: Knoepfe mit Wirkung ({d.get('aktionen')})", s == 200 and [(x["name"], x["wirkung"]) for x in d.get("aktionen") or []]
       == [("Küchenlicht an", "einschalten"), ("Küchenlicht aus", "ausschalten"), ("Kochen", "Szene aktivieren")], d)
    ok(f"/zustand?kann=ha: Anzeige mit Zustand und Einheit ({d.get('ha_anzeigen')})",
       [{k: v for k, v in x.items() if k != "id"} for x in d.get("ha_anzeigen") or []]
       == [{"name": "Temperatur", "art": "sensor", "zustand": "21.5", "einheit": "°C", "erreichbar": True}], d)
    ok("/zustand?kann=ha: keine entity_id, keine Adresse, kein Token", "light.kueche" not in raw and "sensor.temp" not in raw
       and U1 not in raw and TOK_USER not in raw, raw[:300])
    n0 = len(CALLS)
    rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    ok("/zustand?kann=ha: Wert zwischengespeichert (kein zweiter Abruf binnen Sekunden)", len(CALLS) == n0, CALLS[n0:])

    # 3086: nur lesend, nur Entitaeten freigegebener Aktionen dieses Kontos
    ha = raum_ha.SagaHa()
    r = ha.zustand_aktion(A, {"name": "x", "entity_id": "light.kueche", "dienst": "light.turn_on"})
    ok("3086: zustand_aktion liest die Entitaet einer freigegebenen Aktion (nur Zustand)", r == {"ok": True, "zustand": "on"}, r)
    n0 = len(CALLS)
    for eid, dienst in (("sensor.temp", "light.turn_on"), ("light.flur", "light.turn_on"), ("light.kueche", "light.toggle"),
                        ("lock.haustuer", "lock.unlock"), ("switch.garagentor", "switch.turn_on")):
        r = ha.zustand_aktion(A, {"name": "x", "entity_id": eid, "dienst": dienst})
        ok(f"3086: zustand_aktion {eid} ({dienst}) nicht freigegeben -> abgelehnt", r == {"ok": False, "grund": "nicht_freigegeben"}, r)
    ok("3086: ... ohne HA-Aufruf", not [c for c in CALLS[n0:] if c[1].startswith("/api/states/")], CALLS[n0:])
    r = ha.zustand_aktion(BB, {"name": "x", "entity_id": "light.kueche", "dienst": "light.turn_on"})
    ok("3086: anderes Konto liest nichts", r.get("ok") is False, r)

    # 3086: Zustand zwischengespeichert, nach einer Aktion verworfen
    STATES["light.kueche"]["state"] = "off"
    s, d, raw = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    ok("3086: Zustand aus dem Zwischenspeicher (HA schon 'off', Anzeige noch 'on')",
       {x["name"]: x["zustand"] for x in d.get("aktionen") or []}["Küchenlicht an"] == "on", d.get("aktionen"))
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Küchenlicht aus"]})
    ok(f"3086: Knopf 'aus' -> zustand_erwartet off ({d.get('zustand_erwartet')})", s == 200 and d.get("zustand_erwartet") == "off", (s, d))
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Küchenlicht an"]})
    ok("3086: Knopf 'an' -> zustand_erwartet on", s == 200 and d.get("zustand_erwartet") == "on", (s, d))
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Kochen"]})
    ok("3086: Szene -> zustand_erwartet leer", s == 200 and d.get("zustand_erwartet") == "", (s, d))
    s, d, raw = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    ok("3086: nach der Aktion liest /zustand neu (Zwischenspeicher verworfen)",
       {x["name"]: x["zustand"] for x in d.get("aktionen") or []}["Küchenlicht an"] == "off", d.get("aktionen"))
    ok("3086: keine entity_id in der Antwort", "light.kueche" not in raw and "scene.kochen" not in raw, raw[:300])
    # HA zieht den Zustand nach: der erste Abruf nach der Aktion sieht noch den alten Wert - der darf nicht haengen bleiben
    STATES["light.kueche"]["state"] = "on"
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Küchenlicht aus"]})
    s1, d1, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    STATES["light.kueche"]["state"] = "off"
    s2, d2, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    zst = lambda dd: {x["name"]: x["zustand"] for x in dd.get("aktionen") or []}["Küchenlicht an"]  # noqa: E731
    ok("3086: kurz nach der Aktion wird nicht zwischengespeichert (alter Wert, dann neuer)",
       s == 200 and zst(d1) == "on" and zst(d2) == "off", (s, d1.get("aktionen"), d2.get("aktionen")))
    # Rueckgaengig verwirft ebenfalls
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Küchenlicht an"]})
    STATES["light.kueche"]["state"] = "on"
    rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)                   # merkt "on"
    STATES["light.kueche"]["state"] = "off"
    s2, d2, _ = rcall("POST", "/api/raum/v1/rueckgaengig", dtok, {"token": d.get("rueckgaengig")})
    s3, d3, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    ok("3086: Rueckgaengig verwirft den Zustand", s2 == 200 and {x["name"]: x["zustand"] for x in d3.get("aktionen") or []}["Küchenlicht an"] == "off",
       (s2, d3))
    reset_states()

    # Knopf
    n0 = len(CALLS)
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Kochen"]})
    ok(f"Knopf 'Kochen': Szene aktiviert ({d.get('sagen')})", s == 200 and d.get("ok") is True and d.get("sagen") == "Kochen ist aktiviert."
       and [c[1] for c in services(n0)] == ["/api/services/scene/turn_on"] and d.get("rueckgaengig") is None, (s, d))
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": "gibtsnicht"})
    ok("Knopf mit unbekannter id -> 404", s == 404 and code(d) == "raum_nicht_gefunden", (s, d))

    # Display B desselben Kontos: keine Freigaben -> nichts von A nutzbar
    did_b, tok_b = raum.anlegen(A, "Flur", "Flur")
    n0 = len(CALLS)
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", tok_b, {"id": ids["Küchenlicht an"]})
    ok("Display B: Knopf-id von Display A -> 404, kein Aufruf", s == 404 and not services(n0), (s, d))
    s, d, _ = sprich(tok_b, "Mach das Licht in der Küche an")
    ok(f"Display B: Sprache 'Licht in der Küche an' schaltet nichts ({s} {code(d)})", s == 503 and not services(n0), (s, d))
    s, d, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", tok_b)
    ok("Display B: /zustand?kann=ha ohne Knoepfe und Anzeigen von A", s == 200 and d.get("aktionen") == [] and d.get("ha_anzeigen") == [], d)
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Küchenlicht an"]})
    tok_a = d.get("rueckgaengig")
    s2, d2, _ = rcall("POST", "/api/raum/v1/rueckgaengig", tok_b, {"token": tok_a})
    ok(f"Knopf 'Küchenlicht an': Satz ohne doppeltes 'an' ({d.get('sagen')})", s == 200 and d.get("sagen") == "Küchenlicht ist an.", d)
    ok("Display B: Rueckgaengig-Token von A -> 410", s == 200 and tok_a and s2 == 410, (s, d, s2, d2))
    s2, d2, _ = rcall("POST", "/api/raum/v1/rueckgaengig", dtok, {"token": tok_a})
    ok("... bei A weiter gueltig", s2 == 200, (s2, d2))

    # Von Hand manipulierte Einstellungen: Schloss (gesperrte Domaene) und Sirene (nicht in der Positivliste von raum_ha)
    e0 = einst_of(did)
    set_einst(did, {"ha_aktionen": e0["ha_aktionen"] + [
        {"id": "m1", "name": "Haustür", "entity_id": "lock.haustuer", "dienst": "lock.unlock", "device_class": ""},
        {"id": "m2", "name": "Sirene", "entity_id": "siren.alarm", "dienst": "siren.turn_on", "device_class": ""}]})
    n0 = len(CALLS)
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": "m1"})
    ok("manipuliert: Schloss-Knopf -> 404 (gesperrt, nicht einmal angeboten)", s == 404 and not services(n0), (s, d))
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": "m2"})
    ok(f"manipuliert: Sirene -> 502 'Das darf ich hier nicht schalten.' ({d.get('error')})",
       s == 502 and code(d) == "raum_ha_fehler" and d.get("error") == "Das darf ich hier nicht schalten." and not services(n0), (s, d))
    s, d, _ = sprich(dtok, "Mach die Sirene an")
    ok(f"manipuliert: Sprache 'Mach die Sirene an' -> ehrlich, kein Aufruf ({d.get('sagen')})",
       s == 200 and d.get("sagen") == "Das darf ich hier nicht schalten." and not services(n0), (s, d))
    s, d, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    ok("manipuliert: /zustand zeigt weder Schloss noch Sirene als Knopf",
       [x["name"] for x in d.get("aktionen") or []] == ["Küchenlicht an", "Küchenlicht aus", "Kochen"], d.get("aktionen"))
    set_einst(did, {"ha_aktionen": e0["ha_aktionen"]})

    # HA antwortet nicht (vorher eine Aktion: verwirft den gemerkten Zustand des Lichts)
    rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Küchenlicht aus"]})
    MODUS["tot"] = True
    try:
        n0 = len(CALLS)
        t0 = time.time()
        s, d, _ = sprich(dtok, "Mach das Licht in der Küche an")
        ok(f"HA nicht erreichbar: Sprache -> 200 'Home Assistant antwortet nicht.' ({d.get('sagen')}, {time.time() - t0:.1f} s)",
           s == 200 and d.get("sagen") == "Home Assistant antwortet nicht." and not d.get("karten"), (s, d))
        s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Kochen"]})
        ok("HA nicht erreichbar: Knopf -> 502 mit ehrlichem Satz", s == 502 and d.get("error") == "Home Assistant antwortet nicht.", (s, d))
        s, d, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
        ak = {x["name"]: x for x in d.get("aktionen") or []}
        ok("3086: HA tot: Licht-Knopf zustand '' und erreichbar false, Szene weiter erreichbar",
           s == 200 and (ak["Küchenlicht an"]["zustand"], ak["Küchenlicht an"]["erreichbar"]) == ("", False)
           and ak["Kochen"]["erreichbar"] is True, d)
    finally:
        MODUS["tot"] = False

    # Pruefung 2962, Befund 1: Admin-Freigabe des HA-Hosts fehlt -> eigener Satz, nicht "Das darf ich hier nicht schalten."
    frei = "Home Assistant ist für Saga nicht freigegeben – bitte im Admin-Bereich den Host freigeben."
    hosts("")
    try:
        n0 = len(CALLS)
        s, d, _ = sprich(dtok, "Mach das Licht in der Küche an")
        ok(f"Freigabe fehlt: Sprache -> Hinweis auf die Admin-Freigabe ({d.get('sagen')})",
           s == 200 and d.get("sagen") == frei and not d.get("karten") and len(CALLS) == n0, (s, d))
        s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": ids["Kochen"]})
        ok("Freigabe fehlt: Knopf -> 502 mit demselben Satz", s == 502 and d.get("error") == frei and len(CALLS) == n0, (s, d))
    finally:
        hosts(f"127.0.0.1:{urllib.parse.urlparse(U1).port}")


def freigabe_3289(did_alt):
    """3289: eine Freigabe je Entitaet (Name einmal) mit einer Liste erlaubter Aktionen. Standard = alle Aktionen der Domaene,
    sensible Domaenen (cover) ohne Vollzugriff; abgewaehlte Aktion abgelehnt (Schnellweg, Knopf, SagaHa); Migration 55 fasst
    alte Eintraege je Entitaet zusammen (Name des ersten, Dienste vereinigt, nie mehr Rechte), ein zweiter Lauf aendert nichts."""
    import psycopg

    import db
    from saga import raum, raum_ha, raum_ki
    ha = raum_ha.SagaHa()
    did, dtok = raum.anlegen(A, "Wohnzimmer-3289", "Wohnzimmer")       # eigenes Display (eigene Bremse fuer Sprache)

    # Auswahl: Standard und sensibel. Nachtrag: Standard je Geraeteart - Rollos/Markisen/Vorhaenge/Klappen (cover nach
    # device_class), Klima und Saugroboter normal; Fenster und cover ohne Klasse sensibel; Tore/Tueren fest gesperrt
    for x in (st("cover.dachfenster", "closed", friendly_name="Dachfenster", device_class="window"),
              st("cover.markise", "open", friendly_name="Markise", device_class="Awning"),
              st("cover.klappe", "open", friendly_name="Lüftungsklappe", device_class="damper"),
              st("cover.vorhang", "open", friendly_name="Vorhang", device_class="curtain"),
              st("cover.ohne", "open", friendly_name="Abdeckung"),
              st("climate.wohnen", "heat", friendly_name="Heizung Wohnen"), st("vacuum.robbi", "docked", friendly_name="Robbi")):
        STATES[x["entity_id"]] = x
    s, d, _ = call("GET", "/api/settings/ha/entitaeten", A)
    ents = {x["entity_id"]: x for x in d.get("entitaeten") or []}
    ok("3289 Auswahl: Lampe mit Standard an/aus/umschalten, nicht sensibel",
       s == 200 and ents["light.kueche"]["standard"] == ["light.turn_on", "light.turn_off", "light.toggle"]
       and ents["light.kueche"]["sensibel"] is False, ents.get("light.kueche"))
    for eid in ("cover.rollladen", "cover.markise", "cover.klappe", "cover.vorhang"):
        ok(f"Standard je Art: {eid} ({ents.get(eid, {}).get('device_class')}) nicht sensibel, Standard auf/zu/stopp/umschalten",
           ents.get(eid, {}).get("sensibel") is False
           and ents[eid]["standard"] == ["cover.open_cover", "cover.close_cover", "cover.stop_cover", "cover.toggle"], ents.get(eid))
    for eid, std in (("climate.wohnen", ["climate.turn_on", "climate.turn_off"]),
                     ("vacuum.robbi", ["vacuum.start", "vacuum.pause", "vacuum.stop", "vacuum.return_to_base"])):
        ok(f"Standard je Art: {eid} nicht sensibel, Standard alle Aktionen", ents.get(eid, {}).get("sensibel") is False
           and ents[eid]["standard"] == std, ents.get(eid))
    for eid in ("cover.dachfenster", "cover.ohne"):
        ok(f"Standard je Art: {eid} (Fenster bzw. ohne Klasse) sensibel, Standard leer, Aktionen waehlbar",
           ents.get(eid, {}).get("sensibel") is True and ents[eid]["standard"] == []
           and "cover.close_cover" in ents[eid]["aktionen"], ents.get(eid))
    for eid in ("cover.garage", "cover.einfahrt", "cover.haustuer"):
        ok(f"Standard je Art: {eid} (Tor/Tuer) sensibel, anhakbar (tor), Standard leer", ents.get(eid, {}).get("sensibel") is True
           and ents[eid]["tor"] is True and ents[eid]["standard"] == [] and bool(ents[eid]["aktionen"]), ents.get(eid))
    ok("Standard je Art: Fenster und Klappe sind keine Tore (tor false)", ents["cover.dachfenster"]["tor"] is False
       and ents["cover.klappe"]["tor"] is False)
    ok("Standard je Art: raum_ki.sensibel", raum_ki.sensibel("cover.x", "SHUTTER") is False and raum_ki.sensibel("cover.x", "")
       and raum_ki.sensibel("cover.x", "garage") and raum_ki.sensibel("cover.x", "window") and raum_ki.sensibel("lock.x")
       and not raum_ki.sensibel("light.x") and not raum_ki.sensibel("climate.x") and not raum_ki.sensibel("vacuum.x"))
    # Rollladen (shutter) neu ohne dienste -> Standard; eigenes Display, danach weg (SagaHa prueft alle Displays des Kontos)
    did_r, _ = raum.anlegen(A, "Rollo-Standard", "Wohnzimmer")
    s, d, _ = fg_put(A, did_r, {"ha_aktionen": [{"name": "Rollladen", "entity_id": "cover.rollladen"},
                                                {"name": "Fenster", "entity_id": "cover.dachfenster"}]})
    fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
    ok("Standard je Art: Rollladen neu mit allen Aktionen, Dachfenster ohne",
       s == 200 and fr["cover.rollladen"]["dienste"] == ["cover.open_cover", "cover.close_cover", "cover.stop_cover", "cover.toggle"]
       and fr["cover.dachfenster"]["dienste"] == [], (s, d))
    with connect() as c, c:
        c.execute("DELETE FROM raum_device WHERE id=?", (did_r,))

    # Anlegen ohne dienste = Standard
    s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Küchenlicht", "entity_id": "light.kueche"},
                                              {"name": "Dachfenster", "entity_id": "cover.dachfenster"},
                                              {"name": "Kochen", "entity_id": "scene.kochen"}]})
    fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
    ok("3289 Anlegen mit Standard: Lampe alle drei Aktionen, Szene aktivieren",
       s == 200 and fr["light.kueche"]["dienste"] == ["light.turn_on", "light.turn_off", "light.toggle"]
       and fr["scene.kochen"]["dienste"] == ["scene.turn_on"] and len(fr) == 3, (s, d))
    ok("3289 sensibles Geraet: Dachfenster ohne Standard-Vollzugriff (keine Aktion)", fr.get("cover.dachfenster", {}).get("dienste") == [], d)
    id_licht = fr["light.kueche"]["id"]
    n0 = len(CALLS)
    r = ha.aktion(A, {"name": "Dachfenster", "entity_id": "cover.dachfenster", "dienst": "cover.close_cover"})
    ok("3289 sensibles Geraet ohne Haken: SagaHa lehnt ab, kein Aufruf", r == {"ok": False, "grund": "nicht_freigegeben"} and not services(n0), r)
    s, d, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    kn = [(x["name"], x["wirkung"]) for x in d.get("aktionen") or []]
    ok(f"3289 /zustand: ein Knopf je Lampe (umschalten), keiner fuer das Dachfenster ohne Aktion ({kn})",
       s == 200 and kn == [("Küchenlicht", "umschalten"), ("Kochen", "Szene aktivieren")], d)
    kid = {x["name"]: x["id"] for x in d.get("aktionen") or []}
    n0 = len(CALLS)
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": kid.get("Küchenlicht")})
    ok("3289 Knopf schaltet um (light.toggle)", s == 200 and [c[1] for c in services(n0)] == ["/api/services/light/toggle"], (s, d))
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Küchenlicht aus")
    ok(f"3289 Sprache 'Küchenlicht aus' bei Vollzugriff -> turn_off ({d.get('sagen')})", s == 200 and d.get("sagen") == "Küchenlicht ist aus."
       and [c[1] for c in services(n0)] == ["/api/services/light/turn_off"], (s, d))

    # Erweitert: einschraenken (nur an), Dachfenster bewusst anhaken
    s, d, _ = fg_put(A, did, {"ha_aktionen": [{"id": id_licht, "name": "Küchenlicht", "entity_id": "light.kueche", "dienste": ["light.turn_on"]},
                                              {"name": "Dachfenster", "entity_id": "cover.dachfenster", "dienste": ["cover.close_cover"]},
                                              {"name": "Kochen", "entity_id": "scene.kochen", "dienste": ["scene.turn_on"]}]})
    fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
    ok("3289 Einschraenken gespeichert, Kennung bleibt", s == 200 and fr["light.kueche"]["dienste"] == ["light.turn_on"]
       and fr["light.kueche"]["id"] == id_licht and fr["cover.dachfenster"]["dienste"] == ["cover.close_cover"], (s, d))
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Küchenlicht aus")
    ok(f"3289 Schnellweg: abgewaehlte Aktion abgelehnt, klarer Satz, kein Aufruf ({d.get('sagen')})",
       s == 200 and d.get("sagen") == "Ausschalten ist für Küchenlicht nicht freigegeben." and not services(n0) and not d.get("karten"), (s, d))
    s, d, _ = sprich(dtok, "Küchenlicht an")
    ok(f"3289 Schnellweg: erlaubte Aktion geht ({d.get('sagen')})", s == 200 and [c[1] for c in services(n0)] == ["/api/services/light/turn_on"], (s, d))
    n0 = len(CALLS)
    # SagaHa prueft (Abwehr in der Tiefe) gegen die Freigaben aller Displays des Kontos - light.turn_off ist auf dem Display
    # der anderen Pruefungen freigegeben; je Display pruefen Schnellweg, Knopf und KI (oben bzw. raumdisplay_sprache)
    r2 = ha.aktion(A, {"name": "Dachfenster", "entity_id": "cover.dachfenster", "dienst": "cover.open_cover"})
    r3 = ha.aktion(A, {"name": "Dachfenster", "entity_id": "cover.dachfenster", "dienst": "cover.close_cover"})
    ok("3289 SagaHa: nicht angehakt abgelehnt, angehakt ausgefuehrt",
       r2 == {"ok": False, "grund": "nicht_freigegeben"} and r3 == {"ok": True}
       and [c[1] for c in services(n0)] == ["/api/services/cover/close_cover"], (r2, r3))
    s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": kid.get("Küchenlicht")})
    ok("3289 Knopf der abgewaehlten Aktion (umschalten) -> 404", s == 404, (s, d))
    # Pruefer: ein offener Tab mit dem alten Skript schickt bestehende Freigaben ohne dienst/dienste (JSON laesst undefined
    # weg) - sie behalten ihre Aktionen (keine Erweiterung auf den Standard, beim Dachfenster kein Verlust)
    s, d, _ = fg_put(A, did, {"ha_aktionen": [{"id": id_licht, "name": "Küchenlicht", "entity_id": "light.kueche"},
                                              {"name": "Dachfenster", "entity_id": "cover.dachfenster"},
                                              {"name": "Kochen", "entity_id": "scene.kochen"}]})
    fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
    ok("3289 bestehende Freigabe ohne dienste (alter Tab) behaelt ihre Aktionen",
       s == 200 and fr["light.kueche"]["dienste"] == ["light.turn_on"] and fr["cover.dachfenster"]["dienste"] == ["cover.close_cover"]
       and fr["scene.kochen"]["dienste"] == ["scene.turn_on"], (s, d))

    # ungueltig
    for bad, was in (([{"name": "A", "entity_id": "light.kueche", "dienste": ["lock.unlock"]}], "fremder Dienst"),
                     ([{"name": "A", "entity_id": "light.kueche", "dienste": ["light.reload"]}], "Dienst nicht in der Liste"),
                     ([{"name": "A", "entity_id": "light.kueche", "dienste": "light.turn_on"}], "dienste kein Array"),
                     ([{"name": "A", "entity_id": "light.kueche", "dienst": "light.turn_on", "dienste": ["light.turn_on"]}], "beide Felder"),
                     ([{"name": "A", "entity_id": "light.kueche"}, {"name": "B", "entity_id": "light.kueche"}], "Entitaet doppelt"),
                     ([{"name": "Tor", "entity_id": "cover.garage", "dienste": ["cover.open_cover"]}], "Garage ohne Freischaltung"),
                     ([{"name": "Tor", "entity_id": "cover.garage", "dienste": ["cover.open_cover"], "tor_ok": "ja"}], "tor_ok kein Bool"),
                     ([{"name": "Schloss", "entity_id": "lock.haustuer", "dienste": []}], "Schloss ohne Aktion")):
        vor = einst_of(did)
        s, d, _ = fg_put(A, did, {"ha_aktionen": bad})
        ok(f"3289 ungueltig ({was}) -> 400, nichts gespeichert", s == 400 and einst_of(did) == vor, (s, d))

    # Nachtrag: Media-Player - ein Eintrag je Player, Standard alle Wiedergabe-Aktionen; "Naechster Titel" und "Leiser" ohne
    # weitere Eintraege (Knopf/Aktion und der Medien-Weg der Player-Kachel, des medien-Werkzeugs und von raum_musik)
    bits = 1 | 4 | 16 | 32 | 1024 | 16384                 # pause, volume_set, previous, next, volume_step, play
    for eid, name in (("media_player.musik", "Musik"), ("media_player.tv", "Fernseher")):
        STATES[eid] = st(eid, "playing", friendly_name=name, supported_features=bits)
    s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Musik", "entity_id": "media_player.musik"}]})
    mp = (d.get("ha_aktionen") or [{}])[0]
    ok(f"3289 Player: ein Eintrag, Standard alle Wiedergabe-Aktionen ({mp.get('dienste')})",
       s == 200 and mp.get("dienste") == [f"media_player.{x}" for x in raum_ha.AKTIONEN["media_player"]], (s, d))
    s, d, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
    kid = {x["wirkung"]: x["id"] for x in d.get("aktionen") or []}
    n0 = len(CALLS)
    s1, d1, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": kid.get("nächster Titel")})
    s2, d2, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": kid.get("leiser")})
    ok(f"3289 Player mit einem Eintrag: Knoepfe 'nächster Titel' und 'leiser' ({sorted(kid)})",
       s1 == s2 == 200 and [c[1] for c in services(n0)] == ["/api/services/media_player/media_next_track",
                                                         "/api/services/media_player/volume_down"], (s1, d1, s2, d2))

    def kachel(name):
        # Player-Kachel (raum_medien, dieselbe Freigabe wie medien-Werkzeug und raum_musik: raum_ki.medien_spieler)
        _, z, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha,medien", dtok)
        mid = next((m["id"] for m in z.get("medien") or [] if m.get("name") == name), None)
        n0, out = len(CALLS), []
        for bef in ("naechste", "leiser"):
            out.append(rcall("POST", f"/api/raum/v1/medien/{mid}/befehl", dtok, {"befehl": bef})[:2])
        return mid, out, [c[1] for c in services(n0)]
    mid, out, sv = kachel("Musik")
    ok(f"3289 Player: Kachel 'naechste' und 'leiser' ({out})", mid and all(x == (200, {"ok": True}) for x in out)
       and sv == ["/api/services/media_player/media_next_track", "/api/services/media_player/volume_down"], (mid, out, sv))
    # alter Stand: der Fernseher nur mit "aus" freigegeben - Player trotzdem steuerbar (Medien-Weg prueft den Player, nicht die Aktion)
    set_einst(did, {"ha_aktionen": [{"id": "t1", "name": "Fernseher aus", "entity_id": "media_player.tv", "dienst": "media_player.turn_off",
                                     "device_class": ""}]})
    mid, out, sv = kachel("Fernseher aus")
    ok(f"3289 Player mit einer Einzel-Aktion (alt): Kachel 'naechste'/'leiser' gehen ({out})",
       mid and all(x == (200, {"ok": True}) for x in out) and len(sv) == 2, (mid, out, sv))
    reset_states()

    # GET fasst alte Daten zusammen (vor der Migration), ohne Rechte zu erweitern
    legacy = [{"id": "m1", "name": "Küchenlicht an", "entity_id": "light.kueche", "dienst": "light.turn_on", "device_class": ""},
              {"id": "m2", "name": "Licht Küche aus", "entity_id": "light.kueche", "dienst": "light.turn_off", "device_class": ""},
              {"id": "m3", "name": "Kochen", "entity_id": "scene.kochen", "dienst": "scene.turn_on", "device_class": ""},
              {"id": "m4", "name": "Küchenlicht umschalten", "entity_id": "light.kueche", "dienst": "light.toggle", "device_class": ""},
              {"id": "m5", "name": "Kaffee an", "entity_id": "switch.kaffee", "dienst": "switch.turn_on", "device_class": ""}] + \
             [{"id": f"p{i}", "name": f"Player {i}", "entity_id": "media_player.tv", "dienst": f"media_player.{x}", "device_class": "tv"}
              for i, x in enumerate(raum_ha.AKTIONEN["media_player"])]
    erwartet = [{"id": "m1", "name": "Küchenlicht an", "entity_id": "light.kueche",
                 "dienste": ["light.turn_on", "light.turn_off", "light.toggle"], "device_class": ""},
                {"id": "m3", "name": "Kochen", "entity_id": "scene.kochen", "dienste": ["scene.turn_on"], "device_class": ""},
                {"id": "m5", "name": "Kaffee an", "entity_id": "switch.kaffee", "dienste": ["switch.turn_on"], "device_class": ""},
                {"id": "p0", "name": "Player 0", "entity_id": "media_player.tv",
                 "dienste": [f"media_player.{x}" for x in raum_ha.AKTIONEN["media_player"]], "device_class": "tv"}]
    set_einst(did, {"ha_aktionen": legacy})
    s, d, _ = call("GET", f"/api/settings/raum/{did}/ha", A)
    ok("3289 GET mit alten Daten: je Entitaet eine Freigabe, Name des ersten, nur bisherige Aktionen", s == 200 and d["ha_aktionen"] == erwartet, d)
    ok("3289 zusammenfassen (Python) meldet 2 uneinheitliche Entitaeten", raum_ha.zusammenfassen(legacy) == (erwartet, 2), raum_ha.zusammenfassen(legacy))

    # Migration 55 (SQL) - dieselbe Regel; Log nur mit Anzahlen
    hinweise = []
    alt_kueche = einst_of(did_alt)["ha_aktionen"]        # das Display der anderen Pruefungen bleibt im alten Format (s. unten)

    def mig():
        with psycopg.connect(db.DATABASE_URL, autocommit=False) as c:
            c.add_notice_handler(lambda x: hinweise.append(str(x.message_primary or "")))
            c.execute(db.MIGRATIONS[55])
            c.commit()
    mig()
    e1 = einst_of(did)
    ok("3289 Migration 55: 3 alte Eintraege der Lampe -> 1, 10 des Players -> 1, Name des ersten, Dienste vereinigt (kein Vollzugriff dazu)",
       e1["ha_aktionen"] == erwartet, e1["ha_aktionen"])
    h = [x for x in hinweise if x.startswith("Migration 55")]
    ok(f"3289 Migration 55: Hinweis nur mit Anzahlen ({h})", len(h) == 1 and "uneinheitlichen Namen" in h[0]
       and not any(w in h[0] for w in ("Küche", "Kaffee", "light.", "m1")), h)
    hinweise.clear()
    mig()
    ok("3289 Migration 55: zweiter Lauf aendert nichts", einst_of(did) == e1 and not [x for x in hinweise if x.startswith("Migration 55")],
       (einst_of(did), hinweise))
    set_einst(did, {"ha_aktionen": [{"id": "n1", "name": "Nur an", "entity_id": "light.flur", "dienst": "light.turn_on", "device_class": ""}]})
    mig()
    ok("3289 Migration 55: eine Aktion bleibt eine Aktion (nie mehr Rechte)",
       einst_of(did)["ha_aktionen"] == [{"id": "n1", "name": "Nur an", "entity_id": "light.flur", "dienste": ["light.turn_on"], "device_class": ""}],
       einst_of(did)["ha_aktionen"])
    migration_altdaten(mig)
    migration_56(did, dtok)
    set_einst(did_alt, {"ha_aktionen": alt_kueche})


def _rechte_alt(e):
    """Rechte (entity_id, dienst) nach raum_ki.ha_freigaben von origin/main vor 3289 (ein Eintrag je Aktion)."""
    from saga import raum_ki
    out, namen = set(), set()
    for x in e.get("ha_aktionen") if isinstance(e.get("ha_aktionen"), list) else []:
        if not isinstance(x, dict) or not isinstance(x.get("name"), str):
            continue
        key = raum_ki._norm(raum_ki._line(x["name"], 60))
        if not key or key in namen or raum_ki.gesperrt(x):
            continue
        if str(x["dienst"]).split(".", 1)[0] != str(x["entity_id"]).split(".", 1)[0] or "." not in str(x["dienst"]):
            continue
        namen.add(key)
        out.add((x["entity_id"], x["dienst"]))
        if len(namen) >= raum_ki.HA_MAX:
            break
    return out


def _rechte_neu(e):
    from saga import raum_ki
    return {(x["entity_id"], x["dienst"]) for x in raum_ki.ha_freigaben({"einstellungen": e})}


def tor_freigabe():
    """3289 Nachtrag: garage/gate/door/window sind "sensibel, aber anhakbar" - nie Standard, nur mit bewusster Freischaltung
    (tor_ok, vom Server geprueft beim Speichern UND bei jeder Aktion: SagaHa, Sprache, Knopf, KI-Werkzeug, Rueckgaengig);
    Lampen-An/Aus abwaehlbar; Lueftungsklappe (damper) normal. Freischaltung gilt nur fuer das Display, das sie gesetzt hat."""
    from saga import raum, raum_ha, raum_ki
    ha = raum_ha.SagaHa()
    did, dtok = raum.anlegen(A, "Tor-Nachtrag", "Garage")
    did2, dtok2 = raum.anlegen(A, "Tor-Nachtrag-2", "Flur")
    for x in (st("cover.dachfenster", "closed", friendly_name="Dachfenster", device_class="window"),
              st("cover.klappe", "open", friendly_name="Lüftungsklappe", device_class="damper")):
        STATES[x["entity_id"]] = x
    try:
        GA = {"name": "Garagentor", "entity_id": "cover.garage", "dienst": "cover.open_cover"}
        # Standard: neue Freigabe ohne dienste -> leer, nichts schaltbar; Lampe und Klappe mit Vollzugriff
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.garage"},
                                                  {"name": "Tor", "entity_id": "cover.einfahrt"},
                                                  {"name": "Haustuer", "entity_id": "cover.haustuer"},
                                                  {"name": "Klappe", "entity_id": "cover.klappe"},
                                                  {"name": "Küchenlicht", "entity_id": "light.kueche"}]})
        fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
        ok("Tor-Standard: garage/gate/door neu angelegt = keine Aktion, kein tor_ok", s == 200
           and all(fr[e]["dienste"] == [] and "tor_ok" not in fr[e] for e in ("cover.garage", "cover.einfahrt", "cover.haustuer")), (s, d))
        ok("Tor-Standard: Rollo/Klappe und Lampe weiter mit allen Aktionen", len(fr["cover.klappe"]["dienste"]) == 4
           and fr["light.kueche"]["dienste"] == ["light.turn_on", "light.turn_off", "light.toggle"], d)
        n0 = len(CALLS)
        r = [ha.aktion(A, GA), ha.aktion(A, dict(GA, tor_ok=True))]
        ok("Tor ohne Freischaltung: SagaHa lehnt ab (auch mit erfundenem tor_ok im Eintrag), kein Aufruf",
           all(x.get("ok") is False for x in r) and not services(n0), r)

        # Freischalten: ohne Haken 400 (tor), mit Haken 200 und gespeichert; Bool-Pflicht
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.garage", "dienste": ["cover.open_cover"]}]})
        ok("Tor: Aktion ohne bewusste Freischaltung -> 400 grund tor", s == 400 and d.get("grund") == "tor_haken", (s, d))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.garage",
                                                   "dienste": ["cover.open_cover", "cover.close_cover"], "tor_ok": True},
                                                  {"name": "Küchenlicht", "entity_id": "light.kueche", "tor_ok": True}]})
        fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
        ok("Tor: mit Haken gespeichert (tor_ok), bei der Lampe wird tor_ok nicht uebernommen", s == 200
           and fr["cover.garage"].get("tor_ok") is True and fr["cover.garage"]["dienste"] == ["cover.open_cover", "cover.close_cover"]
           and "tor_ok" not in fr["light.kueche"], (s, d))
        ok("Tor: Freigabe in den Einstellungen mit Flag", any(x.get("tor_ok") is True for x in einst_of(did)["ha_aktionen"]))
        # alle Wege schalten jetzt: SagaHa, Knopf, Sprache, KI-Werkzeug-Pfad (ha_ausfuehren), Rueckgaengig-Gegenaktion vorhanden
        n0 = len(CALLS)
        r = ha.aktion(A, {"name": "Garagentor", "entity_id": "cover.garage", "dienst": "cover.open_cover", "device_class": "garage",
                          "tor_ok": True})
        ok("Tor frei: SagaHa schaltet", r == {"ok": True} and [c[1] for c in services(n0)] == ["/api/services/cover/open_cover"], r)
        n0 = len(CALLS)
        r = ha.aktion(A, GA)
        ok("Tor frei, aber Eintrag ohne Flag (anderes Display/alter Aufrufer): SagaHa lehnt ab", r.get("ok") is False and not services(n0), r)
        s, d, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok)
        kid = {(x["name"], x["wirkung"]): x["id"] for x in d.get("aktionen") or []}
        ok(f"Tor frei: Knoepfe auf/zu fuer das Garagentor ({sorted(kid)})", s == 200 and any(k[0] == "Garagentor" for k in kid), d)
        gid = next((v for k, v in kid.items() if k[0] == "Garagentor" and "öffnen" in k[1]), None) or next(
            (v for k, v in kid.items() if k[0] == "Garagentor"), None)
        n0 = len(CALLS)
        s, d, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok, {"id": gid})
        ok("Tor frei: Knopf am Display schaltet", s == 200 and len(services(n0)) == 1 and "/api/services/cover/" in services(n0)[0][1], (s, d))
        dev = {"id": did, "uid": A, "einstellungen": einst_of(did)}
        lg = {"aktionen": raum_ki.ha_freigaben(dev)}
        ha_orig, raum_ki.HA = raum_ki.HA, ha                  # im Testprozess sonst das Standard-Backend
        try:
            n0 = len(CALLS)
            res_ = None
            try:
                res_ = de(raum_ki.w_ha_aktion, dev, lg, {"name": "Garagentor", "wirkung": "öffnen"},
                          {"karten": [], "aktionen": [], "gelesen_je": False, "text": "Garagentor öffnen"})
            except raum_ki._Fehler as ex:
                res_ = str(ex)
            ok("Tor frei: Sprache/KI-Werkzeug (w_ha_aktion) schaltet", isinstance(res_, dict) and res_.get("ok") is True
               and [c[1] for c in services(n0)] == ["/api/services/cover/open_cover"], (res_, CALLS[n0:]))
            x = next((y for y in lg["aktionen"] if y["dienst"] == "cover.close_cover"), None)
            n0 = len(CALLS)
            try:
                res_ = de(raum_ki.ha_ausfuehren, dev, x, {"karten": [], "aktionen": []}) if x else None
            except raum_ki._Fehler as ex:
                res_ = str(ex)
            ok("Tor frei: ha_ausfuehren (Schnellweg, Rueckgaengig) schaltet", isinstance(res_, dict) and res_.get("ok") is True
               and len(services(n0)) == 1, (res_, CALLS[n0:]))
        finally:
            raum_ki.HA = ha_orig

        # Konto-/Display-Trennung: das zweite Display hat die Freischaltung nicht gesetzt -> Eintrag ohne Flag wird nie geschaltet,
        # auch wenn dieselbe Aktion beim ersten Display freigeschaltet ist
        set_einst(did2, {"ha_aktionen": [{"id": "g2", "name": "Garagentor", "entity_id": "cover.garage",
                                          "dienste": ["cover.open_cover"], "device_class": "garage"}]})
        dev2 = {"id": did2, "uid": A, "einstellungen": einst_of(did2)}
        ok("Tor Display 2 ohne eigenes Flag: Leser liefert keine Aktion", not raum_ki.ha_freigaben(dev2))
        n0 = len(CALLS)
        s, d, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", dtok2)
        s2, d2, _ = rcall("POST", "/api/raum/v1/ha/aktion", dtok2, {"id": "g2"})
        s3, d3, _ = sprich(dtok2, "Garagentor öffnen")
        ok("Tor Display 2 ohne eigenes Flag: kein Knopf, Knopf-Aufruf und Sprache schalten nichts",
           not d.get("aktionen") and s2 != 200 and not services(n0), (d, s2, d2, s3, d3))
        # Daten ohne Flag (z. B. Migration 56 / alte Daten) auf einem Display: Leser sperrt, SagaHa sperrt
        set_einst(did2, {"ha_aktionen": [{"id": "g3", "name": "Garagentor", "entity_id": "cover.garage",
                                          "dienste": ["cover.open_cover"], "device_class": "shutter"}]})
        dev2 = {"id": did2, "uid": A, "einstellungen": einst_of(did2)}
        fr2 = raum_ki.ha_freigaben(dev2)
        ok("Tor mit veralteter Klasse und ohne Flag: Leser laesst die Aktion durch (Klasse unbekannt), SagaHa prueft live", len(fr2) == 1, fr2)
        n0 = len(CALLS)
        r = ha.aktion(A, fr2[0])
        ok("Tor mit veralteter Klasse und ohne Flag: SagaHa schaltet nicht (live garage ohne Freischaltung)", r.get("ok") is False and not services(n0), r)
        # Pruefer: dasselbe beim Speichern (Klasse in HA shutter -> garage, Tab schickt die alten Aktionen ohne Haken)
        s, d, _ = fg_put(A, did2, {"ha_aktionen": [{"id": "g3", "name": "Garagentor", "entity_id": "cover.garage", "dienste": ["cover.open_cover"]}]})
        ok("Tor mit veralteter Klasse: Speichern ohne neuen Haken -> 400 tor, Flag nicht gesetzt", s == 400 and d.get("grund") == "tor_haken"
           and "tor_ok" not in einst_of(did2)["ha_aktionen"][0], (s, d))
        set_einst(did2, {"ha_aktionen": []})

        # Teilspeichern/alter Tab: gleiche Aktionen ohne tor_ok behalten die Freischaltung, mehr Aktionen nicht; Abwaehlen ok
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"id": fr["cover.garage"]["id"], "name": "Garagentor", "entity_id": "cover.garage",
                                                   "dienste": ["cover.open_cover"]}]})
        fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
        ok("Tor: Speichern ohne tor_ok mit weniger Aktionen behaelt die Freischaltung", s == 200 and fr["cover.garage"].get("tor_ok") is True
           and fr["cover.garage"]["dienste"] == ["cover.open_cover"], (s, d))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.garage",
                                                   "dienste": ["cover.open_cover", "cover.stop_cover"]}]})
        ok("Tor: mehr Aktionen ohne neuen Haken -> 400", s == 400 and d.get("grund") == "tor_haken", (s, d))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.garage", "dienste": []}]})
        fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
        ok("Tor: alles abgewaehlt -> keine Aktion, Freischaltung weg", s == 200 and fr["cover.garage"]["dienste"] == []
           and "tor_ok" not in fr["cover.garage"], (s, d))
        n0 = len(CALLS)
        ok("Tor: nach dem Abwaehlen schaltet nichts", ha.aktion(A, GA).get("ok") is False and not services(n0))

        # Szenen/Gruppen mit Tor bleiben fest gesperrt, auch bei freigeschaltetem Tor
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.garage",
                                                   "dienste": ["cover.open_cover"], "tor_ok": True}]})
        s2, d2, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Alle", "entity_id": "cover.alle", "dienste": ["cover.open_cover"], "tor_ok": True}]})
        ok("Tor: Gruppe mit Tor weiter gesperrt (nur die Entitaet selbst ist anhakbar)", s == 200 and s2 == 400, (s2, d2))
        # Name allein sperrt ein freigeschaltetes Tor nicht (Klasse zaehlt); cover ohne Klasse mit Tor-Namen: anhakbar (siehe
        # tor_name_freigabe); mit normaler Klasse (shutter) und Tor-Namen bleibt es fest gesperrt
        STATES["cover.rolltor"] = st("cover.rolltor", "closed", friendly_name="Rolltor", device_class="shutter")
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Rolltor", "entity_id": "cover.rolltor", "dienste": ["cover.open_cover"], "tor_ok": True}]})
        ok("cover mit normaler Klasse und Tor-Namen bleibt fest gesperrt, auch mit tor_ok (Grund tor, nicht anhakbar)", s == 400 and d.get("grund") == "tor", (s, d))
        del STATES["cover.rolltor"]

        # Fenster: sensibel, nie Standard, anhakbar ohne Tor-Flag; Klappe normal
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Dachfenster", "entity_id": "cover.dachfenster", "dienste": ["cover.open_cover"]}]})
        fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
        ok("Fenster: bewusst anhakbar ohne tor_ok", s == 200 and fr["cover.dachfenster"]["dienste"] == ["cover.open_cover"]
           and "tor_ok" not in fr["cover.dachfenster"], (s, d))
        ok("raum_ki: garage/gate/door sperren ohne tor_ok, window und damper nicht",
           all(raum_ki.gesperrt({"name": "x", "entity_id": "cover.x", "dienst": "cover.open_cover", "device_class": c}) for c in ("garage", "gate", "door"))
           and not any(raum_ki.gesperrt({"name": "x", "entity_id": "cover.x", "dienst": "cover.open_cover", "device_class": c})
                       for c in ("window", "damper", "shutter"))
           and not any(raum_ki.gesperrt({"name": "x", "entity_id": "cover.x", "dienst": "cover.open_cover", "device_class": c, "tor_ok": True})
                       for c in ("garage", "gate", "door"))
           and raum_ki.gesperrt({"name": "Garagentor", "entity_id": "cover.x", "dienst": "cover.open_cover"})
           and not raum_ki.gesperrt({"name": "Garagentor", "entity_id": "cover.x", "dienst": "cover.open_cover", "tor_ok": True})
           and raum_ki.gesperrt({"name": "Schloss", "entity_id": "cover.x", "dienst": "cover.open_cover", "tor_ok": True}))
        ok("Lock/Alarm: tor_ok oeffnet nichts", raum_ki.gesperrt({"entity_id": "lock.x", "dienst": "lock.unlock", "tor_ok": True})
           and raum_ki.gesperrt({"entity_id": "alarm_control_panel.x", "dienst": "alarm_control_panel.alarm_disarm", "tor_ok": True}))
    finally:
        with connect() as c, c:
            c.execute("DELETE FROM raum_device WHERE id IN (?,?)", (did, did2))



def tor_name_freigabe():
    """3289 Nachtrag (Abendlauf 08.12.): (1) cover OHNE device_class, dessen Name nach Tor/Tuer klingt, ist wie mit Klasse
    "sensibel, aber anhakbar" (nie Standard, nur mit tor_ok); Fehltreffer (Motor, Monitor, Torte, Sensor ...) bleiben normale
    Abdeckungen; Schloss/Alarm/Oeffner, lock und Kameras bleiben fest gesperrt. (2) Der Zustand eines Tors ist als reine
    Anzeige ab Werk freigebbar (ohne Haken), die Aktion nicht."""
    from saga import raum, raum_ha, raum_ki
    ha = raum_ha.SagaHa()
    did, dtok = raum.anlegen(A, "Tor-Name", "Garage")
    tore = {"cover.t1": "Garagentor", "cover.t2": "Tor", "cover.t3": "Hoftor", "cover.t4": "Tür", "cover.t5": "Haustür",
            "cover.t6": "Garagentore", "cover.t7": "TORE", "cover.t8": "Hoftoren", "cover.t9": "garage door", "cover.t10": "Main Gate",
            "cover.t11": "Kellertuer", "cover.t12": "Türen EG"}
    normal = {"cover.n1": "Motor", "cover.n2": "Monitor", "cover.n3": "Torte", "cover.n4": "Sensor", "cover.n5": "Detektor",
              "cover.n6": "Ventilator", "cover.n7": "Motoren", "cover.n8": "Projektor", "cover.n9": "Gateway", "cover.n10": "Wohnzimmer"}
    for eid, n in {**tore, **normal}.items():
        STATES[eid] = st(eid, "closed", friendly_name=n)
    STATES["cover.h1"] = st("cover.h1", "closed", friendly_name="Garagentor Öffner")
    STATES["cover.h2"] = st("cover.h2", "closed", friendly_name="Haustür Schloss")
    STATES["cover.h3"] = st("cover.h3", "closed", friendly_name="Alarm Garage")
    STATES["cover.s1"] = st("cover.s1", "closed", friendly_name="Garagentor", device_class="shutter")
    STATES["cover.neu"] = st("cover.neu", "closed", friendly_name="Cover 1")
    try:
        s, d, _ = call("GET", "/api/settings/ha/entitaeten", A)
        ents = {x["entity_id"]: x for x in d.get("entitaeten") or []}
        ok("Tor-Name: Auswahl - Tor-Namen ohne Klasse sind anhakbar (tor), sensibel, Standard leer, Aktionen waehlbar",
           s == 200 and all(ents.get(e, {}).get("tor") is True and ents[e]["sensibel"] is True and ents[e]["standard"] == []
                            and "cover.open_cover" in ents[e]["aktionen"] for e in tore), [(e, ents.get(e)) for e in tore if not ents.get(e, {}).get("tor")])
        ok("Tor-Name: Fehltreffer (Motor, Monitor, Torte, Sensor, Detektor ...) bleiben normale Abdeckungen (kein Tor, sensibel ohne Klasse)",
           all(ents.get(e, {}).get("tor") is False and ents[e]["sensibel"] is True and ents[e]["standard"] == [] for e in normal),
           [(e, ents.get(e)) for e in normal if ents.get(e, {}).get("tor") is not False])
        ok("Tor-Name: Schloss/Alarm/Oeffner im Namen bleiben fest gesperrt (nicht in der Auswahl als Aktion)",
           all(not ents.get(e, {}).get("aktionen") for e in ("cover.h1", "cover.h2", "cover.h3")), [ents.get(e) for e in ("cover.h1", "cover.h2", "cover.h3")])
        ok("Tor-Name: normale Klasse (shutter) mit Tor-Namen bleibt fest gesperrt wie bisher", not ents.get("cover.s1", {}).get("aktionen"), ents.get("cover.s1"))
        # Namensprueffung direkt
        for n in ("Garagentor", "Tor", "Hoftor", "Tür", "Haustür", "Tore", "Toren", "Hoftoren", "TOR", "garage", "Garage Door", "gate", "Door"):
            ok(f"Tor-Name: {n!r} klingt nach Tor", raum_ki.tor_art("cover.x", n) == "tor", raum_ki.tor_art("cover.x", n))
        for n in ("Motor", "Monitor", "Torte", "Sensor", "Detektor", "Ventilator", "Motoren", "Projektor", "Gateway", "Outdoor", "Rollo", "Torwart"):
            ok(f"Tor-Name: {n!r} ist kein Tor", raum_ki.tor_art("cover.x", n) is None, raum_ki.tor_art("cover.x", n))
        for n in ("Schloss", "Alarmanlage", "Türöffner", "Lock", "Garagentor Opener"):
            ok(f"Tor-Name: {n!r} ist hart gesperrt", raum_ki.tor_art("cover.x", n) == "hart", raum_ki.tor_art("cover.x", n))

        # Freigabe: neu = keine Aktion, kein tor_ok; Aktion ohne Haken -> 400 tor_haken; mit Haken gespeichert
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.t1"}, {"name": "Haustür", "entity_id": "cover.t5"},
                                                  {"name": "Motor", "entity_id": "cover.n1"}]})
        fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
        ok("Tor-Name: neu angelegt ohne Aktion und ohne tor_ok (auch der Fehltreffer: sensibel ohne Klasse, Standard leer)",
           s == 200 and all(fr[e]["dienste"] == [] and "tor_ok" not in fr[e] for e in ("cover.t1", "cover.t5", "cover.n1")), (s, d))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.t1", "dienste": ["cover.open_cover"]}]})
        ok("Tor-Name: Aktion ohne bewusste Freischaltung -> 400 tor_haken", s == 400 and d.get("grund") == "tor_haken", (s, d))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Motor", "entity_id": "cover.n1", "dienste": ["cover.open_cover"]}]})
        ok("Tor-Name: Fehltreffer 'Motor' braucht keinen Haken, wird kein Tor", s == 200 and "tor_ok" not in d["ha_aktionen"][0], (s, d))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.t1", "dienste": ["cover.open_cover"], "tor_ok": True}]})
        fr = {x["entity_id"]: x for x in d.get("ha_aktionen") or []}
        ok("Tor-Name: mit Haken gespeichert (tor_ok)", s == 200 and fr["cover.t1"].get("tor_ok") is True, (s, d))
        GA = {"name": "Garagentor", "entity_id": "cover.t1", "dienst": "cover.open_cover", "device_class": ""}
        n0 = len(CALLS)
        r1 = ha.aktion(A, dict(GA))
        r2 = ha.aktion(A, dict(GA, tor_ok=True))
        ok("Tor-Name: SagaHa lehnt ohne Flag im Eintrag ab, schaltet mit Flag", r1.get("ok") is False and r2 == {"ok": True}
           and [c[1] for c in services(n0)] == ["/api/services/cover/open_cover"], (r1, r2))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.t1", "dienste": []}]})
        n0 = len(CALLS)
        ok("Tor-Name: Haken entfernt - es schaltet nichts mehr", ha.aktion(A, dict(GA, tor_ok=True)).get("ok") is False and not services(n0))
        # hart gesperrt: auch mit tor_ok nie
        for e in ("cover.h1", "cover.h2", "cover.h3", "cover.s1"):
            s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "X", "entity_id": e, "dienste": ["cover.open_cover"], "tor_ok": True}]})
            ok(f"Tor-Name: {e} auch mit tor_ok -> 400 (fest gesperrt)", s == 400, (s, d))
        # Display-Name allein ("Garagentor" fuer 'Cover 1') braucht ebenfalls den Haken
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.neu", "dienste": ["cover.open_cover"]}]})
        ok("Tor-Name: Name der Freigabe 'Garagentor' ohne Haken -> 400", s == 400, (s, d))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.neu", "dienste": ["cover.open_cover"], "tor_ok": True}]})
        ok("Tor-Name: Name der Freigabe 'Garagentor' mit Haken geht", s == 200 and d["ha_aktionen"][0].get("tor_ok") is True, (s, d))
        # Schloss (lock), Alarm, Kamera bleiben wie bisher gesperrt
        for e, dienst in (("lock.haustuer", "lock.unlock"), ("alarm_control_panel.haus", "alarm_control_panel.alarm_disarm"),
                          ("camera.flur", "camera.turn_on")):
            s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Tor", "entity_id": e, "dienste": [dienst], "tor_ok": True}]})
            ok(f"Tor-Name: {e} auch mit tor_ok -> 400", s == 400, (s, d))
        ok("Tor-Name: raum_ki.gesperrt - Tor-Name ohne Klasse nur mit tor_ok, Schloss nie, Fehltreffer normal",
           raum_ki.gesperrt({"name": "Hoftor", "entity_id": "cover.x", "dienst": "cover.open_cover"})
           and not raum_ki.gesperrt({"name": "Hoftor", "entity_id": "cover.x", "dienst": "cover.open_cover", "tor_ok": True})
           and raum_ki.gesperrt({"name": "Tür Schloss", "entity_id": "cover.x", "dienst": "cover.open_cover", "tor_ok": True})
           and not raum_ki.gesperrt({"name": "Motor", "entity_id": "cover.x", "dienst": "cover.open_cover"})
           and not raum_ki.gesperrt({"name": "Torte", "entity_id": "cover.x", "dienst": "cover.open_cover"}))

        # Anzeige: Tor-Zustand ab Werk freigebbar (ohne Haken), mit Klasse und ohne; Gruppen mit Tor bleiben gesperrt
        STATES["cover.rolltor"] = st("cover.rolltor", "open", friendly_name="Rolltor")
        s, d, _ = call("GET", "/api/settings/ha/entitaeten", A)
        ents = {x["entity_id"]: x for x in d.get("entitaeten") or []}
        ok("Tor-Anzeige: Auswahl bietet Tor-Zustaende als Anzeige an (Klasse garage/gate/door und Tor-Name ohne Klasse)",
           all(ents.get(e, {}).get("anzeige") is True for e in ("cover.garage", "cover.einfahrt", "cover.haustuer", "cover.t1", "cover.rolltor")),
           [e for e in ("cover.garage", "cover.einfahrt", "cover.haustuer", "cover.t1", "cover.rolltor") if not ents.get(e, {}).get("anzeige")])
        ok("Tor-Anzeige: Hart gesperrte Namen (Schloss, Alarm, Oeffner) sind keine Anzeige", not any(ents.get(e, {}).get("anzeige") for e in ("cover.h1", "cover.h2", "cover.h3")))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [], "ha_anzeigen": [{"name": "Garage", "entity_id": "cover.garage"},
                                                                     {"name": "Rolltor", "entity_id": "cover.rolltor"}]})
        ok("Tor-Anzeige: ohne Haken speicherbar (ab Werk an), Aktion nicht", s == 200 and len(d["ha_anzeigen"]) == 2
           and d["ha_aktionen"] == [], (s, d))
        r = [ha.anzeige(A, {"name": "Garage", "entity_id": "cover.garage"}), ha.anzeige(A, {"name": "Rolltor", "entity_id": "cover.rolltor"})]
        ok("Tor-Anzeige: SagaHa liest den Zustand (offen/zu)", [x.get("ok") for x in r] == [True, True]
           and [x.get("zustand") for x in r] == ["closed", "open"], r)
        n0 = len(CALLS)
        ok("Tor-Anzeige: freigegebene Anzeige schaltet nichts (Aktion bleibt aus)",
           ha.aktion(A, {"name": "Garage", "entity_id": "cover.garage", "dienst": "cover.open_cover", "device_class": "garage",
                         "tor_ok": True}).get("ok") is False and not services(n0))
        s, d, _ = fg_put(A, did, {"ha_anzeigen": [{"name": "Schloss", "entity_id": "cover.h2"}]})
        ok("Tor-Anzeige: cover mit Schloss im Namen bleibt gesperrt", s == 400, (s, d))
        s, d, _ = fg_put(A, did, {"ha_anzeigen": [{"name": "Alle", "entity_id": "cover.alle"}]})
        ok("Tor-Anzeige: Gruppe mit Tor als Mitglied bleibt gesperrt", s == 400, (s, d))
        s, d, _ = fg_put(A, did, {"ha_anzeigen": [{"name": "Schloss", "entity_id": "lock.haustuer"}]})
        ok("Tor-Anzeige: lock bleibt keine Anzeige", s == 400, (s, d))
    finally:
        for e in list(tore) + list(normal) + ["cover.h1", "cover.h2", "cover.h3", "cover.s1", "cover.neu", "cover.rolltor"]:
            STATES.pop(e, None)
        with connect() as c, c:
            c.execute("DELETE FROM raum_device WHERE id=?", (did,))


def tor_pruefer_zusatz():
    """Pruefer 3289 Abendlauf: Umbenennen in HA nach der Freigabe (live geprueft), Fehltreffer Raffstore/Storen."""
    from saga import raum, raum_ha, raum_ki
    ha = raum_ha.SagaHa()
    did, dtok = raum.anlegen(A, "Tor-Pruefer", "Flur")
    STATES["cover.r1"] = st("cover.r1", "closed", friendly_name="Rollladen")
    try:
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Rollo", "entity_id": "cover.r1", "dienste": ["cover.open_cover"]}]})
        ok("Pruefer: harmloses cover ohne Klasse mit Aktion gespeichert, ohne tor_ok", s == 200 and "tor_ok" not in d["ha_aktionen"][0], (s, d))
        E = {"name": "Rollo", "entity_id": "cover.r1", "dienst": "cover.open_cover", "device_class": ""}
        n0 = len(CALLS)
        ok("Pruefer: vor dem Umbenennen schaltet es", ha.aktion(A, dict(E)) == {"ok": True} and len(services(n0)) == 1)
        STATES["cover.r1"] = st("cover.r1", "closed", friendly_name="Garagentor")
        n0 = len(CALLS)
        r1 = ha.aktion(A, dict(E))
        r2 = ha.aktion(A, dict(E, tor_ok=True))           # Flag nur im Eintrag, nicht gespeichert
        ok("Pruefer: nach Umbenennen in HA zu 'Garagentor' schaltet nichts mehr (live, auch mit Flag nur im Eintrag)",
           r1.get("ok") is False and r2.get("ok") is False and not services(n0), (r1, r2))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Rollo", "entity_id": "cover.r1", "dienste": ["cover.open_cover"]}]})
        ok("Pruefer: erneutes Speichern ohne Haken nach dem Umbenennen -> 400 tor_haken", s == 400 and d.get("grund") == "tor_haken", (s, d))
        for n in ("Raffstore Wohnzimmer", "Storen Süd", "Lamellenstoren", "Store", "Restore", "Raffstoren", "Raffstores"):
            ok(f"Pruefer: {n!r} ist kein Tor", raum_ki.tor_art("cover.x", n) is None, raum_ki.tor_art("cover.x", n))
        STATES["cover.r2"] = st("cover.r2", "closed", friendly_name="Raffstore Wohnzimmer", device_class="blind")
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Raffstore", "entity_id": "cover.r2", "dienste": ["cover.open_cover"]}]})
        ok("Pruefer: Raffstore (Klasse blind) bleibt freigebbar", s == 200, (s, d))
        # Gegentest: dasselbe war auf dem alten Stand frei (nur Haustor/Tor-Namen sperrten) und ist es wieder
        n0 = len(CALLS)
        ok("Pruefer: Raffstore (blind) schaltet", ha.aktion(A, {"name": "Raffstore", "entity_id": "cover.r2", "dienst": "cover.open_cover",
                                                              "device_class": "blind"}) == {"ok": True} and len(services(n0)) == 1)
        for n in ("Tor1", "Hoftor2", "Haustor", "Tor 3"):
            ok(f"Pruefer: {n!r} ist ein Tor (Ziffern am Ende)", raum_ki.tor_art("cover.x", n) == "tor", raum_ki.tor_art("cover.x", n))
        for n in ("Motor1", "Sensor2"):
            ok(f"Pruefer: {n!r} ist kein Tor", raum_ki.tor_art("cover.x", n) is None, raum_ki.tor_art("cover.x", n))
        # Freigabe-Name allein klingt nach Tor: Flag aus dem Dialog (auch bei nicht erkanntem Tor) genuegt, Speichern klappt
        STATES["cover.r3"] = st("cover.r3", "closed", friendly_name="Cover 3")
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Garagentor", "entity_id": "cover.r3", "dienste": ["cover.open_cover"], "tor_ok": True}]})
        ok("Pruefer: Freigabe-Name 'Garagentor' mit Haken aus dem Dialog speicherbar", s == 200 and d["ha_aktionen"][0].get("tor_ok") is True, (s, d))
        s, d, _ = fg_put(A, did, {"ha_aktionen": [{"name": "Rollo", "entity_id": "cover.r3", "dienste": ["cover.open_cover"], "tor_ok": True}]})
        ok("Pruefer: kein Tor-Name, Flag aus dem Dialog wird verworfen", s == 200 and "tor_ok" not in d["ha_aktionen"][0], (s, d))
    finally:
        STATES.pop("cover.r1", None)
        STATES.pop("cover.r2", None)
        STATES.pop("cover.r3", None)
        with connect() as c, c:
            c.execute("DELETE FROM raum_device WHERE id=?", (did,))


def migration_altdaten(mig):
    """Pruefer 3289: Migration 55 auf realistisch unordentlichen Altdaten - mehrere Displays und ein Echo, 1/3/10 Eintraege je
    Entitaet, verschiedene Namen, unbekannte und fremde Dienste, kaputte Eintraege, Grossschreibung, Entitaet nicht mehr in HA,
    gemischtes Format, andere Einstellungen. Rechte vorher (Leser von main) == nachher, nichts sonst geaendert, idempotent."""
    from saga import raum, raum_ha
    def e(i, name, eid, dienst, dc=""):
        return {"id": i, "name": name, "entity_id": eid, "dienst": dienst, "device_class": dc}
    mp = [e(f"p{i}", n, "media_player.wohnzimmer", f"media_player.{x}") for i, (x, n) in enumerate(zip(
        raum_ha.AKTIONEN["media_player"], ("WZ an", "WZ aus", "WZ spielen", "WZ Pause", "WZ Play/Pause", "WZ Stopp", "WZ weiter",
                                           "WZ zurück", "WZ lauter", "WZ leiser")))]
    daten = {
        "display1": {"layout": {"v": 1}, "stimme": "x", "ha_modus": "saga", "ha_anzeigen": [{"id": "z1", "name": "Temp", "entity_id": "sensor.t"}],
                     "ha_aktionen": [e("a1", "Licht an", "light.flur", "light.turn_on"), e("s1", "Kaffee", "switch.kaffee", "switch.turn_on"),
                                     e("a2", "Licht aus", "light.flur", "light.turn_off"), "kaputt", 42, None,
                                     e("r1", "Rollo auf", "cover.rollo", "cover.open_cover", "shutter"),
                                     e("r2", "Rollo zu", "cover.rollo", "cover.close_cover", "shutter"),
                                     e("a3", "Flur umschalten", "light.flur", "light.toggle")] + mp},
        "display2": {"ha_aktionen": [e("b1", "Blitz", "light.bad", "light.flash"), e("b2", "Bad an", "light.bad", "light.turn_on"),
                                     e("c1", "Fremd", "light.keller", "homeassistant.turn_on"), e("c2", "Keller aus", "light.keller", "light.turn_off"),
                                     e("g1", "Gross", "Light.Gross", "light.turn_on"), e("g2", "Gross klein", "light.gross", "light.turn_on"),
                                     e("w1", "Weg", "light.geloescht", "light.turn_on"),
                                     {"id": "n1", "name": "Null", "entity_id": "switch.n", "dienst": None, "device_class": ""},
                                     e("n2", "Schalter N", "switch.n", "switch.turn_off")]},
        # gemischt (neues und altes Format in einer Liste): nur ueber neue Server erreichbar - Vergleich mit dem neuen Leser
        "gemischt": {"ha_aktionen": [{"id": "q1", "name": "Gemischt", "entity_id": "fan.dach", "dienste": ["fan.turn_on"], "device_class": ""},
                                     e("q2", "Gemischt aus", "fan.dach", "fan.turn_off")]},
        "echo": {"ha_aktionen": [e("e1", "Küche Musik", "media_player.kueche", "media_player.media_pause"),
                                 e("e2", "Küche leiser", "media_player.kueche", "media_player.volume_down"),
                                 e("e3", "Garage", "cover.garage", "cover.open_cover", "garage")]},
        "neu": {"ha_aktionen": [{"id": "x1", "name": "Neu", "entity_id": "light.neu", "dienste": ["light.turn_on"], "device_class": ""}]},
        "leer": {"ha_aktionen": {"kein": "array"}},
    }
    ids = {}
    for k, v in daten.items():
        d, _ = raum.anlegen(A, f"Mig-{k}", "Mig")
        ids[k] = d
        with connect() as c, c:
            c.execute("UPDATE raum_device SET einstellungen = ?::jsonb" + (", art='echo'" if k == "echo" else "") + " WHERE id=?",
                      (json.dumps(v), d))
    vorher = {k: einst_of(d) for k, d in ids.items()}
    try:
        mig()
        nach = {k: einst_of(d) for k, d in ids.items()}
        for k in daten:
            ra, rn = _rechte_alt(vorher[k]) if k not in ("neu", "leer", "gemischt") else _rechte_neu(vorher[k]), _rechte_neu(nach[k])
            ok(f"3289 Migration Altdaten {k}: Rechte gleich (vorher {len(ra)}, nachher {len(rn)})", ra == rn, (sorted(ra ^ rn), nach[k]))
            ok(f"3289 Migration Altdaten {k}: andere Einstellungen unveraendert",
               {a: b for a, b in nach[k].items() if a != "ha_aktionen"} == {a: b for a, b in vorher[k].items() if a != "ha_aktionen"}, nach[k])
        f1 = {x["entity_id"]: x for x in nach["display1"]["ha_aktionen"]}
        ok("3289 Migration Altdaten: Flur 3->1 (Name, id des ersten), Player 10->1, Rollo behaelt auf/zu, Reihenfolge wie erstes Auftreten",
           f1["light.flur"]["name"] == "Licht an" and f1["light.flur"]["id"] == "a1"
           and f1["light.flur"]["dienste"] == ["light.turn_on", "light.turn_off", "light.toggle"]
           and len(f1["media_player.wohnzimmer"]["dienste"]) == 10 and f1["media_player.wohnzimmer"]["name"] == "WZ an"
           and f1["cover.rollo"]["dienste"] == ["cover.open_cover", "cover.close_cover"] and f1["cover.rollo"]["device_class"] == "shutter"
           and [x["entity_id"] for x in nach["display1"]["ha_aktionen"]] == ["light.flur", "switch.kaffee", "cover.rollo", "media_player.wohnzimmer"],
           nach["display1"]["ha_aktionen"])
        ok("3289 Migration Altdaten: neues Format und Nicht-Array unberuehrt", nach["neu"] == vorher["neu"] and nach["leer"] == vorher["leer"], nach)
        ok("3289 Migration Altdaten: Echo zusammengefasst", [len(x["dienste"]) for x in nach["echo"]["ha_aktionen"]] == [2, 1], nach["echo"])
        ok("3289 Migration Altdaten: kein Eintrag mehr im alten Format",
           not any(isinstance(x, dict) and "dienst" in x for v in nach.values() if isinstance(v.get("ha_aktionen"), list) for x in v["ha_aktionen"]), nach)
        for k in ("display1", "display2", "echo", "gemischt"):
            ok(f"3289 Migration Altdaten {k}: GET-Ansicht (Python) == Migration (SQL)",
               raum_ha.zusammenfassen(vorher[k]["ha_aktionen"])[0] == nach[k]["ha_aktionen"],
               (raum_ha.zusammenfassen(vorher[k]["ha_aktionen"])[0], nach[k]["ha_aktionen"]))
        mig()
        ok("3289 Migration Altdaten: zweiter Lauf aendert nichts", {k: einst_of(d) for k, d in ids.items()} == nach)
    finally:
        with connect() as c, c:
            for d in ids.values():
                c.execute("DELETE FROM raum_device WHERE id=?", (d,))


def migration_56(did, dtok):
    """3289 Nachtrag: Migration 56 zieht bestehende Freigaben auf die neuen Standards nach. Lampen bekommen an/aus/umschalten
    (auch "nur umschalten" wie auf echten Servern), Rollos (Klasse aus der Freigabe) ohne Aktion den Standard; Rollos mit
    Aktion, Fenster, cover ohne Klasse, Tore und andere Domaenen bleiben. Nie weniger Rechte, kein Tor geoeffnet, Log nur
    mit Anzahlen, zweiter Lauf aendert nichts. Danach schaltet "Küchenlicht aus" eine Lampe, die vorher nur umschalten durfte."""
    import psycopg

    import db
    from saga import raum, raum_ki
    hinweise = []

    def mig():
        with psycopg.connect(db.DATABASE_URL, autocommit=False) as c:
            c.add_notice_handler(lambda x: hinweise.append(str(x.message_primary or "")))
            c.execute(db.MIGRATIONS[56])
            c.commit()

    def f(i, eid, dienste, dc="", name=None):
        return {"id": i, "name": name or i, "entity_id": eid, "dienste": dienste, "device_class": dc}
    LICHT = ["light.turn_on", "light.turn_off", "light.toggle"]
    COVER = ["cover.open_cover", "cover.close_cover", "cover.stop_cover", "cover.toggle"]
    daten = {
        "display": {"layout": {"v": 1}, "stimme": "x", "ha_modus": "saga",
                    "ha_anzeigen": [{"id": "z1", "name": "Temp", "entity_id": "sensor.t"}],
                    "ha_aktionen": [f("l1", "light.flur", ["light.toggle"]), "kaputt", 42, None,
                                    f("l2", "light.bad", ["light.turn_on"]), f("l3", "light.voll", ["light.turn_off", "light.toggle", "light.turn_on"]),
                                    f("l4", "light.leer", []), f("l5", "light.alle", ["light.toggle", "light.toggle"]),
                                    f("r1", "cover.rollo", [], "shutter"), f("r2", "cover.markise", [], "Awning "),
                                    f("r3", "cover.rollo2", ["cover.close_cover"], "blind"), f("r4", "cover.fenster", [], "window"),
                                    f("r5", "cover.ohne", [], ""), f("r6", "cover.klappe", [], "damper"),
                                    f("t1", "cover.garage", [], "garage"), f("t2", "cover.tor", ["cover.close_cover"], "gate"),
                                    f("t3", "cover.tuer", [], "door"), f("s1", "switch.kaffee", ["switch.toggle"]),
                                    f("k1", "climate.wohnen", ["climate.turn_on"]), f("v1", "vacuum.robbi", []),
                                    f("x1", "lock.haustuer", []),
                                    {"id": "b1", "name": "Kaputt", "entity_id": "light.kaputt", "dienste": "light.toggle", "device_class": ""},
                                    {"id": "b2", "name": "Ohne", "entity_id": "light.ohne", "device_class": ""},
                                    f("b3", "light.voll_muell", [f"light.x{i}" for i in range(14)]),
                                    f("b4", "Light.Gross", ["light.toggle"]), f("b5", "cover.gross", [], "SHUTTER")]},
        "echo": {"ha_aktionen": [f("e1", "light.kueche", ["light.toggle"], name="Küche")]},
        "ohne_licht": {"ha_aktionen": [f("o1", "switch.kaffee", ["switch.toggle"]), f("o2", "cover.rollo", ["cover.open_cover"], "shutter")]},
        "leer": {"ha_aktionen": {"kein": "array"}},
        "keine": {"stimme": "y"},
    }
    ids = {}
    for k, v in daten.items():
        d, _ = raum.anlegen(A, f"Mig56-{k}", "Mig")
        ids[k] = d
        with connect() as c, c:
            c.execute("UPDATE raum_device SET einstellungen = ?::jsonb" + (", art='echo'" if k == "echo" else "") + " WHERE id=?",
                      (json.dumps(v), d))
    vorher = {k: einst_of(d) for k, d in ids.items()}
    try:
        mig()
        nach = {k: einst_of(d) for k, d in ids.items()}
        a = {x["id"]: x for x in nach["display"]["ha_aktionen"] if isinstance(x, dict)}
        ok("Mig 56: Lampe nur umschalten -> an/aus dazu (hinten angehaengt)", a["l1"]["dienste"] == ["light.toggle", "light.turn_on", "light.turn_off"], a["l1"])
        ok("Mig 56: Lampe nur an -> aus/umschalten dazu", a["l2"]["dienste"] == LICHT, a["l2"])
        ok("Mig 56: Lampe mit allen bleibt (Reihenfolge)", a["l3"]["dienste"] == ["light.turn_off", "light.toggle", "light.turn_on"], a["l3"])
        ok("Mig 56: Lampe ohne Aktion -> alle", a["l4"]["dienste"] == LICHT, a["l4"])
        ok("Mig 56: Lampen-Gruppe mit doppeltem Eintrag -> an/aus dazu", a["l5"]["dienste"] == ["light.toggle", "light.toggle", "light.turn_on", "light.turn_off"], a["l5"])
        ok("Mig 56: Rollo (shutter), Markise ('Awning ', Gross/Leerzeichen), Klappe (damper), SHUTTER ohne Aktion -> Standard",
           a["r1"]["dienste"] == a["r2"]["dienste"] == a["r6"]["dienste"] == a["b5"]["dienste"] == COVER, (a["r1"], a["r2"], a["r6"], a["b5"]))
        for i, was in (("r3", "Rollo mit bewusster Aktion"), ("r4", "Fenster"), ("r5", "cover ohne Klasse"), ("t1", "Garage"),
                       ("t2", "Tor mit Aktion"), ("t3", "Tuer"), ("s1", "Schalter nur umschalten"), ("k1", "Klima"),
                       ("v1", "Saugroboter"), ("x1", "Schloss"), ("b1", "dienste kein Array"), ("b2", "ohne dienste"),
                       ("b3", "Lampe mit 14 Diensten"), ("b4", "Grossschreibung in entity_id")):
            alt = next(x for x in daten["display"]["ha_aktionen"] if isinstance(x, dict) and x["id"] == i)
            ok(f"Mig 56: {was} unveraendert", a[i] == alt, (a[i], alt))
        ok("Mig 56: Reihenfolge, kaputte Eintraege und andere Einstellungen unveraendert",
           [x["id"] if isinstance(x, dict) else x for x in nach["display"]["ha_aktionen"]]
           == [x["id"] if isinstance(x, dict) else x for x in daten["display"]["ha_aktionen"]]
           and {k: v for k, v in nach["display"].items() if k != "ha_aktionen"} == {k: v for k, v in daten["display"].items() if k != "ha_aktionen"},
           nach["display"])
        ok("Mig 56: Echo-Lampe nur umschalten -> an/aus dazu", nach["echo"]["ha_aktionen"][0]["dienste"] == ["light.toggle", "light.turn_on", "light.turn_off"], nach["echo"])
        ok("Mig 56: Geraet ohne Lampe/leeres Rollo, Nicht-Array, ohne Freigaben unberuehrt",
           all(nach[k] == vorher[k] for k in ("ohne_licht", "leer", "keine")), {k: nach[k] for k in ("ohne_licht", "leer", "keine")})
        # nie weniger Rechte; kein Tor/keine Tuer/kein Fenster dazu (Leser raum_ki.ha_freigaben)
        for k in ids:
            ra, rn = _rechte_neu(vorher[k]), _rechte_neu(nach[k])
            ok(f"Mig 56 {k}: keine Rechte weg ({len(ra)} -> {len(rn)})", ra <= rn, sorted(ra - rn))
            neu = {e for e, _ in rn - ra}
            ok(f"Mig 56 {k}: dazu nur Lampen und Rollos ({sorted(neu)})",
               all(e.startswith("light.") or e in ("cover.rollo", "cover.markise", "cover.klappe", "cover.gross") for e in neu), sorted(neu))
        ok("Mig 56: Garage/Tor/Tuer nach dem Lauf nicht ausfuehrbar (Leser sperrt)",
           not any(e in ("cover.garage", "cover.tor", "cover.tuer") for e, _ in _rechte_neu(nach["display"])))
        h = [x for x in hinweise if x.startswith("Migration 56")]
        # die Migration laeuft ueber alle Raumgeraete der Test-Datenbank (auch das eigene Display) - mindestens diese hier
        zahlen = [int(z) for z in re.findall(r"(\d+) (?:Raumgeraete|Lampen|Rollos)", h[0])] if len(h) == 1 else []
        ok(f"Mig 56: Hinweis nur mit Anzahlen ({h})", len(zahlen) == 3 and zahlen[0] >= 2 and zahlen[1] >= 5 and zahlen[2] >= 4
           and not any(w in h[0] for w in ("Küche", "light.", "cover.", "l1")), h)
        hinweise.clear()
        mig()
        ok("Mig 56: zweiter Lauf aendert nichts", {k: einst_of(d) for k, d in ids.items()} == nach
           and not [x for x in hinweise if x.startswith("Migration 56")], hinweise)
        ok("Mig 56: raum_ki liest an/aus fuer die Lampe", {("light.kueche", "light.turn_off"), ("light.kueche", "light.turn_on")}
           <= _rechte_neu(nach["echo"]))
    finally:
        with connect() as c, c:
            for d in ids.values():
                c.execute("DELETE FROM raum_device WHERE id=?", (d,))
    # Ende zu Ende: das eigene Display mit "nur umschalten" (wie auf echten Servern) -> Migration -> "Küchenlicht aus" schaltet aus
    set_einst(did, {"ha_aktionen": [{"id": "k1", "name": "Küchenlicht", "entity_id": "light.kueche", "dienste": ["light.toggle"],
                                     "device_class": ""}]})
    STATES["light.kueche"]["state"] = "on"
    mig()
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Küchenlicht aus")
    ok(f"Mig 56 Ende zu Ende: 'Küchenlicht aus' nach der Migration -> light.turn_off ({d.get('sagen')})",
       s == 200 and [c[1] for c in services(n0)] == ["/api/services/light/turn_off"], (s, d))
    ok("Mig 56 Ende zu Ende: Freigabe hat alle drei Aktionen", einst_of(did)["ha_aktionen"][0]["dienste"]
       == ["light.toggle", "light.turn_on", "light.turn_off"] and raum_ki.ha_freigaben({"einstellungen": einst_of(did)}), einst_of(did))
    # Pruefer: gespeicherte Klasse veraltet (als shutter gespeichert, in HA heute garage) -> die Migration vertraut der
    # gespeicherten Klasse und traegt den Standard ein, aber SagaHa prueft live: kein Dienstaufruf an das Tor
    from saga import raum_ha
    d_tor, t_tor = raum.anlegen(A, "Mig56-Tor", "Mig")
    try:
        with connect() as c, c:
            c.execute("UPDATE raum_device SET einstellungen = ?::jsonb WHERE id=?",
                      (json.dumps({"ha_aktionen": [f("g1", "cover.garage", [], "shutter", name="Garage")]}), d_tor))
        mig()
        ok("Mig 56: Tor mit veralteter Klasse shutter bekommt den Standard (gespeicherte Klasse)",
           einst_of(d_tor)["ha_aktionen"][0]["dienste"] == COVER, einst_of(d_tor))
        n0 = len(CALLS)
        r = raum_ha.SagaHa().aktion(A, {"name": "Garage", "entity_id": "cover.garage", "dienst": "cover.open_cover",
                                        "device_class": "shutter"})
        ok("Mig 56: Tor (live garage) trotzdem nicht oeffenbar, kein Dienstaufruf", r.get("ok") is False and not services(n0), r)
        n0 = len(CALLS)
        s, d, _ = rcall("GET", "/api/raum/v1/zustand?kann=ha", t_tor)
        kid = [x["id"] for x in d.get("aktionen") or []]
        s2, d2, _ = rcall("POST", "/api/raum/v1/ha/aktion", t_tor, {"id": kid[0]}) if kid else (None, {}, None)
        ok(f"Mig 56: Knopf am Display schaltet das Tor nicht ({s2})", s2 != 200 and not services(n0), (s, d, s2, d2))
    finally:
        with connect() as c, c:
            c.execute("DELETE FROM raum_device WHERE id=?", (d_tor,))


def token_nirgends():
    toks = (TOK_ADMIN, TOK_USER, TOK_B)
    ok("Token in keiner Antwort", not any(tk in a for a in ANTWORTEN for tk in toks))
    ok(f"2962: Antworten an Displays ohne HA-Adresse und Token ({len(RAUM_ANTWORTEN)})", RAUM_ANTWORTEN
       and not any(U1_LOG[0] in a or any(tk in a for tk in toks) for a in RAUM_ANTWORTEN))
    log = os.environ.get("SAGA_SERVER_LOG") or os.environ.get("HK_TEST_LOG")
    if log and os.path.exists(log):
        time.sleep(0.5)
        with open(log, encoding="utf-8", errors="replace") as f:
            txt = f.read()
        ok("Token nicht im Server-Log", not any(tk in txt for tk in toks) and not any(tk[-20:] in txt for tk in toks))
        ok("2962: HA-Adresse nicht im Server-Log, kein Traceback", U1_LOG[0] not in txt and "Traceback" not in txt,
           [ln for ln in txt.splitlines() if U1_LOG[0] in ln or "Traceback" in ln][:5])
        ok("2962: Server-Log nennt HA-Fehler nur mit Konto und Grund", "raum_ha: rha-anna Aktion" in txt)
        ok("Server-Log nennt die Anbindung (ohne Inhalt)", "raum_ha: rha-anna speichert Anbindung" in txt)
    else:
        skip("Server-Log (SAGA_SERVER_LOG fehlt)")


def main():
    global BASE_HOSTS
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    snap_hosts = auth.settings(fresh=True).get("allowed_hosts") or ""
    snap_priv = auth.settings(fresh=True).get("allow_private_hosts")
    BASE_HOSTS = ", ".join(h for h in (x.strip() for x in snap_hosts.split(",")) if h and not h.startswith("127.0.0.1:")
                           and h != "127.0.0.1" and h != "localhost")
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    auth.save_setting("allow_private_hosts", False)
    auth.save_setting("allowed_hosts", BASE_HOSTS)
    for u, n in ((A, "Raum HA A"), (BB, "Raum HA B")):
        auth.create_user(u, PW, n)
    time.sleep(5.6)
    try:
        run()
        token_nirgends()
        from saga.userdata import delete_user_data
        delete_user_data(A, drop_user=True)
        with connect() as c:
            ok("Konto loeschen nimmt user_ha mit", c.execute("SELECT COUNT(*) FROM user_ha WHERE uid=?", (A,)).fetchone()[0] == 0)
    finally:
        cleanup()
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))
        auth.save_setting("allowed_hosts", snap_hosts)
        auth.save_setting("allow_private_hosts", bool(snap_priv))


BASE_HOSTS = ""
U1_LOG = ["http://127.0.0.1:0"]

if __name__ == "__main__":
    socket.setdefaulttimeout(60)
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY-HA {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
