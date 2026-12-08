"""Raumdisplay: "Jetzt laeuft" - Mediensteuerung ueber Home Assistant, Sprache und Ducking (Bugs-DB 3051, saga/raum_medien.py).

Prueft (HTTP gegen HK_TEST_BASE, dazu im Prozess dieselben Module gegen dieselbe Datenbank; HA-Attrappe auf Loopback im Testprozess):
- /zustand?kann=ha,medien: Player als Anzeige ODER Aktion; Felder (Titel, Kuenstler, Serie/Staffel/Folge, App, Position, Cover-Kennung);
  funktionen aus der Bitmaske supported_features (Musik: alles, TV ohne Lautstaerke, nur Lautstaerke); aus/nicht verfuegbar;
  ohne "medien" in kann alles wie bisher; mit: Medien-Knoepfe und Player-Anzeigen entfallen, Ein/Aus-Knoepfe bleiben; nie
  entity_id, Token oder HA-Adresse in einer Antwort.
- Befehl: nur freigegebene Player DIESES Displays, nur unterstuetzte Befehle (409 sonst, kein Dienstaufruf), nie Ein/Aus,
  unbekannte/fremde id -> 404, Gruppe mit gesperrtem Mitglied nachtraeglich -> abgelehnt.
- Cover: PNG ueber Saga (Zwischenspeicher, nosniff), absolute/fremde URL, "//", fremder Pfad, Weiterleitung, HTML, SVG und zu
  grosse Antwort -> 404 ohne Abruf bzw. ohne Folgen; fremdes Display -> 404.
- Sprache: Schnellweg (Pause, weiter, lauter, leiser, naechstes/vorheriges Lied; de/en/es), Zielwahl (spielt/pausiert, Raum per HA-Bereich
  bzw. Name, sonst Rueckfrage), Kollisionen mit Timer/Theme/HA-An-Aus, Werkzeug "medien" der KI.
- Ducking: leiser beim Wake Word (30 %, Minimum), Zurueck am Ende, nicht zurueck wenn jemand selbst gedreht hat, Sicherheitsnetz
  (Zeitablauf, Erneuerung), HA tot blockiert den Aufruf nicht und stellt spaeter zurueck, Neustart-Aufholen, abschaltbar je Display.
Wegwerf-Konten rmd-*, raeumt auf, stellt allowed_hosts und raum wieder her."""
import base64
import http.client
import http.server
import json
import os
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
PW = "Raum-Medien-123"
A, BB = "rmd-anna", "rmd-bert"
TOK_ADMIN = "matest-admin-" + secrets.token_hex(24)
TOK_USER = "matest-user-" + secrets.token_hex(24)
res = []
ANTWORTEN = []                                          # alle Antworten an Displays (kein Token, keine Adresse, keine entity_id)
PAUSE_, VOL_SET, VOL_MUTE, PREV, NEXT, STEP, PLAY, STOP, TURN_ON, TURN_OFF = 1, 4, 8, 16, 32, 1024, 16384, 4096, 128, 256
MUSIK_BITS = PAUSE_ | VOL_SET | VOL_MUTE | PREV | NEXT | STEP | PLAY | STOP | TURN_ON | TURN_OFF
TV_BITS = PAUSE_ | PLAY | PREV | NEXT | TURN_ON | TURN_OFF
# 1x1-PNG
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:500]}"), flush=True)


def skip(n):
    print("SKIP", n, flush=True)


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None, xsaga=True, raw_ok=False):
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
    raw = r.read()
    hdr = dict(r.getheaders())
    c.close()
    ANTWORTEN.append(raw.decode("latin-1") if not raw.startswith(b"\x89PNG") else "")
    if raw_ok:
        return r.status, raw, hdr
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}, raw.decode("utf-8", "replace")


def code(d):
    return d.get("code") if isinstance(d, dict) else None


# --- HA-Attrappe -------------------------------------------------------------------------------------------------------
def st(eid, state="on", **attr):
    return {"entity_id": eid, "state": state, "attributes": attr, "last_changed": "2026-12-03T10:00:00+00:00"}


def mp(eid, name, state="playing", bits=MUSIK_BITS, **attr):
    a = dict(friendly_name=name, supported_features=bits)
    a.update(attr)
    return st(eid, state, **a)


STATES, CALLS = {}, []                                  # CALLS: (methode, pfad, tokenart, body)
MODUS = {"tot": False}
BILD = {}                                               # entity_id -> (status, content-type, body, extra Kopf)
BEREICHE = {"media_player.musik": "Küche", "media_player.k_laut": "Küche", "media_player.b_radio": "Bad", "media_player.p_ohne": "Küche", "media_player.p_ohnepause": "Küche",
            "media_player.p_anders": "Bad"}
FREMD_GEHOLT = []                                       # Pfade, die ausser den erlaubten Cover-Pfaden geholt wurden
JETZT = lambda: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())  # noqa: E731


def reset_states():
    STATES.clear()
    for s in (
            mp("media_player.musik", "Musik", media_title="Der Titel", media_artist="Die Band", media_album_name="Das Album",
               app_name="Spotify", volume_level=0.5, media_duration=200, media_position=50, media_position_updated_at=JETZT(),
               entity_picture="/api/media_player_proxy/media_player.musik?token=abc&cache=1"),
            mp("media_player.tv", "Fernseher", state="paused", bits=TV_BITS, media_title="Folge Eins", media_series_title="Die Serie",
               media_season=2, media_episode=5, app_name="Netflix"),
            mp("media_player.aus", "Aus-Player", state="off", bits=MUSIK_BITS),
            mp("media_player.weg", "Weg", state="unavailable", bits=0),
            mp("media_player.nurlaut", "Nur Laut", state="idle", bits=VOL_SET | PLAY | PAUSE_, volume_level=0.4),
            mp("media_player.fremd", "Fremd", volume_level=0.9),
            mp("media_player.gruppe", "Gruppe", state="idle", volume_level=0.5, entity_id=["media_player.musik"]),
            mp("media_player.k_laut", "Küche Lautsprecher", volume_level=0.6),
            mp("media_player.b_radio", "Bad Radio", volume_level=0.7),
            mp("media_player.leise", "Leise", volume_level=0.05),
            mp("media_player.ohnevol", "Ohne Lautstaerke", bits=TV_BITS),
            mp("media_player.stumm", "Stumm", volume_level=0.5, is_volume_muted=True),
            # ohne volume_level (Apple-TV-artig: VOLUME_SET gemeldet, aber kein Wert)
            mp("media_player.p_ohne", "Ohne Wert", bits=PAUSE_ | PLAY | VOL_SET | NEXT | PREV),
            mp("media_player.p_ohnepause", "Nur Play", bits=PLAY | NEXT),
            mp("media_player.p_anders", "Ohne Wert Bad", bits=PAUSE_ | PLAY),
            mp("media_player.p_unbekannt", "Ohne Bereich", bits=PAUSE_ | PLAY),
            st("lock.haustuer", "locked"), st("light.kueche", friendly_name="Küchenlicht"),
            st("sensor.temp", "21.5", friendly_name="Temperatur", unit_of_measurement="°C", device_class="temperature"),
            # Cover-Angriffe
            mp("media_player.c_ok", "C ok", entity_picture="/api/media_player_proxy/media_player.c_ok?token=t&cache=1"),
            mp("media_player.c_abs", "C abs", entity_picture="http://evil.example.test/x.png"),
            mp("media_player.c_slash", "C slash", entity_picture="//evil.example.test/x.png"),
            mp("media_player.c_pfad", "C pfad", entity_picture="/api/states/lock.haustuer"),
            mp("media_player.c_punkt", "C punkt", entity_picture="/api/media_player_proxy/../states/lock.haustuer"),
            mp("media_player.c_redirect", "C redirect", entity_picture="/api/media_player_proxy/media_player.c_redirect"),
            mp("media_player.c_html", "C html", entity_picture="/api/media_player_proxy/media_player.c_html"),
            mp("media_player.c_svg", "C svg", entity_picture="/api/media_player_proxy/media_player.c_svg"),
            mp("media_player.c_gross", "C gross", entity_picture="/api/media_player_proxy/media_player.c_gross"),
            mp("media_player.c_leer", "C leer")):
        STATES[s["entity_id"]] = s
    BILD.clear()
    BILD.update({"media_player.musik": (200, "image/png", PNG, {}), "media_player.c_ok": (200, "image/png", PNG, {}),
                 "media_player.c_redirect": (302, "text/html", b"", {"Location": "/api/states/lock.haustuer"}),
                 "media_player.c_html": (200, "image/png", b"<html><script>alert(1)</script></html>", {}),
                 "media_player.c_svg": (200, "image/svg+xml", b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>", {}),
                 "media_player.c_gross": (200, "image/png", PNG + b"\0" * (1100 * 1024), {})})


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code_, body, ctype="application/json", extra=None):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        try:
            self.send_response(code_)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _handle(self, m):
        if MODUS["tot"]:
            self.close_connection = True
            return
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        auth_h = self.headers.get("Authorization") or ""
        art = {"Bearer " + TOK_ADMIN: "admin", "Bearer " + TOK_USER: "user"}.get(auth_h, "fremd")
        CALLS.append((m, self.path, art, body.decode("utf-8", "replace")))
        if art == "fremd":
            return self._send(401, {"message": "401: Unauthorized"})
        p = self.path
        if m == "GET" and p == "/api/":
            return self._send(200, {"message": "API running."})
        if m == "GET" and p == "/api/config":
            return self._send(200, {"version": "2026.12.0", "latitude": 52.0, "location_name": "Test"})
        if m == "POST" and p == "/api/template":
            if art != "admin":
                return self._send(401, {"message": "401: Unauthorized"})
            tpl = json.loads(body or b"{}").get("template", "")
            d = {e: BEREICHE.get(e, "") for e in BEREICHE if f"'{e}'" in tpl}
            return self._send(200, json.dumps(d).encode(), "text/plain")
        if m == "GET" and p == "/api/states":
            return self._send(200, list(STATES.values()))
        if m == "GET" and p.startswith("/api/states/"):
            s = STATES.get(p[len("/api/states/"):])
            return self._send(200, s) if s else self._send(404, {"message": "Entity not found."})
        if m == "POST" and p.startswith("/api/services/"):
            dom, _, dienst = p[len("/api/services/"):].partition("/")
            d = json.loads(body or b"{}")
            s = STATES.get(d.get("entity_id"))
            if s and dom == "media_player" and dienst == "volume_set":
                s["attributes"]["volume_level"] = d["volume_level"]
            if s and dom == "media_player" and dienst == "media_pause":
                s["state"] = "paused"
            if s and dom == "media_player" and dienst == "media_play":
                s["state"] = "playing"
            return self._send(200, [])
        if m == "GET" and p.startswith("/api/media_player_proxy/"):
            eid = p[len("/api/media_player_proxy/"):].split("?")[0]
            if eid in BILD:
                code_, ct, b, extra = BILD[eid]
                return self._send(code_, b, ct, extra)
            return self._send(404, b"")
        if m == "GET":
            FREMD_GEHOLT.append(p)
        return self._send(404, {"message": "Not found"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def start_fake():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def services(since=0, dienst=None):
    out = [c for c in CALLS[since:] if c[0] == "POST" and c[1].startswith("/api/services/")]
    return [c for c in out if dienst is None or c[1].endswith("/" + dienst)]


def vol(eid):
    return STATES[eid]["attributes"].get("volume_level")


def warte(fn, s=12.0, schritt=0.15):
    ende = time.time() + s
    while time.time() < ende:
        if fn():
            return True
        time.sleep(schritt)
    return bool(fn())


# --- Hilfen ------------------------------------------------------------------------------------------------------------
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
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rmd-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rmd-%'")


RAUM_ANTWORTEN = []                                     # Antworten an Displays (kein Token, keine Adresse, keine entity_id)


def rcall(m, p, tok, body=None):
    r = call(m, p, tok, body)
    RAUM_ANTWORTEN.append(r[2])
    return r


def zustand(tok, kann="ha,medien"):
    return rcall("GET", "/api/raum/v1/zustand" + (f"?kann={kann}" if kann else ""), tok)


def medium(d, name):
    return next((x for x in d.get("medien") or [] if x["name"] == name), None)


def sprich(tok, text, sprache="de", gespraech=None):
    b = {"text": text, "sprache": sprache}
    if gespraech:
        b["gespraech"] = gespraech
    return rcall("POST", "/api/raum/v1/sprache", tok, b)


def fg_put(u, did, body):
    return call("PUT", f"/api/settings/raum/{did}/ha", u, body)


def hosts(extra):
    auth.save_setting("allowed_hosts", ", ".join([h for h in (BASE_HOSTS, extra) if h]))
    time.sleep(5.6)


def de(fn, *a):
    from saga import i18n
    tok = i18n.set_lang("de")
    try:
        return fn(*a)
    finally:
        i18n._cur.reset(tok)


# --- Ablauf ------------------------------------------------------------------------------------------------------------
def run():
    from saga import raum, raum_ha, raum_ha_display, raum_ki, raum_medien, raum_schnell
    assert raum_ha_display.router is not None                    # haengt SagaHa in raum_ki ein (im Prozess der Reihe)
    reset_states()
    f1 = start_fake()
    P1 = f1.server_port
    U1 = f"http://127.0.0.1:{P1}"
    hosts(f"127.0.0.1:{P1}")

    # --- reine Bausteine (im Prozess) ---
    ok("Funktionen aus der Bitmaske: Musik alles, TV ohne Lautstaerke, Lautstaerke allein",
       raum_ha.medien_funktionen(MUSIK_BITS) == ["abspielen", "pausieren", "naechste", "vorherige", "lauter", "leiser"]
       and raum_ha.medien_funktionen(TV_BITS) == ["abspielen", "pausieren", "naechste", "vorherige"]
       and raum_ha.medien_funktionen(VOL_SET) == ["lauter", "leiser"] and raum_ha.medien_funktionen(0) == []
       and raum_ha.medien_funktionen(None) == [] and raum_ha.medien_funktionen("7") == [] and raum_ha.medien_funktionen(True) == [])
    ok("Bitmaske: nur Lautstaerke-Schritt (ohne VOLUME_SET) erlaubt lauter/leiser", "lauter" in raum_ha.medien_funktionen(STEP))
    cp = raum_ha.cover_pfad
    ok("cover_pfad: nur relative Pfade auf bekannten Bild-Pfaden",
       cp({"entity_picture": "/api/media_player_proxy/media_player.x?token=a&cache=b"}) is not None
       and cp({"entity_picture": "/local/cover.png"}) is not None and cp({"entity_picture": "http://evil.example.test/a.png"}) is None
       and cp({"entity_picture": "https://evil.example.test/a.png"}) is None and cp({"entity_picture": "//evil.example.test/a.png"}) is None
       and cp({"entity_picture": "/api/states/lock.haustuer"}) is None and cp({"entity_picture": "/api/media_player_proxy/../states/x"}) is None
       and cp({"entity_picture": "/api/media_player_proxy/%2e%2e/x"}) is None and cp({"entity_picture": "/local/a b.png"}) is None
       and cp({"entity_picture": "/local\\\\a.png"}) is None and cp({"entity_picture": "/local/a\n.png"}) is None
       and cp({"entity_picture": "/local/ä.png"}) is None and cp({"entity_picture": ""}) is None and cp({"entity_picture": None}) is None
       and cp({"entity_picture": 5}) is None and cp({"entity_picture": "/" + "a" * 700}) is None and cp({}) is None)
    ok("bild_typ: nach den ersten Bytes (nicht SVG, nicht HTML)", raum_ha.bild_typ(PNG) == "png" and raum_ha.bild_typ(b"\xff\xd8\xff\xe0x") == "jpeg"
       and raum_ha.bild_typ(b"GIF89a....") == "gif" and raum_ha.bild_typ(b"RIFF\0\0\0\0WEBPVP8 ") == "webp"
       and raum_ha.bild_typ(b"<svg xmlns=...") is None and raum_ha.bild_typ(b"<html>") is None and raum_ha.bild_typ(b"") is None)
    # Formen echter Player: Apple-TV-artig (VOLUME_SET gemeldet, aber weder volume_level noch entity_picture, leere Strings) und ein
    # Music-Assistant-Player, der nur "unavailable" ohne Attribute meldet
    atv = raum_ha.medien_ansicht(st("media_player.x", "playing", supported_features=450487, app_name="YouTube", media_title="T", media_artist="K",
                                    media_album_name="", media_duration=100, media_position=5, media_position_updated_at=JETZT(), source_list=["a"]))
    ok("Apple-TV-Form: ohne Cover, ohne Lautstaerke, leere Texte leer, Funktionen aus der Bitmaske",
       atv["cover"] == "" and atv["lautstaerke"] is None and atv["album"] == "" and atv["app"] == "YouTube" and atv["dauer"] == 100
       and {"abspielen", "pausieren", "naechste", "vorherige", "lauter", "leiser"} <= set(atv["funktionen"]), atv)
    ma = raum_ha.medien_ansicht({"entity_id": "media_player.m", "state": "unavailable", "attributes": {}})
    ok("Music-Assistant-Form (unavailable, keine Attribute): sauber leer", ma["zustand"] == "unavailable" and ma["funktionen"] == [] and ma["cover"] == ""
       and ma["titel"] == "" and ma["lautstaerke"] is None, ma)
    ok("Ducking-Bedingung: ohne volume_level (None) wird nie gedaempft", atv["lautstaerke"] is None)
    # Schnellweg: Erkennung und Kollisionen
    er = raum_schnell.erkennen
    faelle = {"Pause": "pausieren", "Pause bitte": "pausieren", "Pausiere die Musik": "pausieren", "Musik pausieren": "pausieren",
              "Weiter": "weiter", "Weiter geht's": "weiter", "Spiel weiter": "weiter", "Mach die Musik weiter": "weiter",
              "Nächstes Lied": "naechste", "Nächster Titel": "naechste", "Spring zum nächsten Lied": "naechste", "Lied überspringen": "naechste",
              "Vorheriges Lied": "vorherige", "Zurück zum vorherigen Lied": "vorherige", "Einen Titel zurück": "vorherige",
              "Lauter": "lauter", "Mach die Musik lauter": "lauter", "Ein bisschen lauter bitte": "lauter", "Lautstärke hoch": "lauter",
              "Leiser": "leiser", "Mach es leiser": "leiser", "Dreh die Lautstärke runter": "leiser"}
    ok("Schnellweg de: " + str(len(faelle)) + " Saetze", all((er(t) or {}).get("befehl") == b and (er(t) or {}).get("art") == "medien"
                                                          for t, b in faelle.items()), [t for t, b in faelle.items() if (er(t) or {}).get("befehl") != b])
    ok("Schnellweg de: Fragen und andere Dinge bleiben bei der KI bzw. ihren Mustern",
       all(er(t) is None for t in ("Pause?", "Weiter?", "Kannst du lauter machen?", "Mach das Licht leiser", "Mach die Heizung lauter",
                                   "Stell den Timer lauter", "Pause für den Timer", "Weiter zur nächsten Liste", "Nächste Woche",
                                   "Lauter und Licht aus", "Mach hoch", "Skip und Pause", "Lied"))
       and er("Zurück auf Hell")["art"] == "theme" and er("Mach es hell")["art"] == "theme" and er("Stell einen Timer auf 5 Minuten")["art"] == "timer"
       and er("Mach das Licht in der Küche an")["art"] == "ha" and er("Setz Milch auf die Einkaufsliste")["art"] == "hinzufuegen"
       and er("Theme Sayuri")["art"] == "theme" and er("Musik aus")["art"] == "ha" and er("Wie spät ist es")["art"] == "uhrzeit")
    lw = {"Lautstärke auf 40 Prozent": 0.4, "Lautstärke 40": 0.4, "Lautstärke auf Stufe 4": 0.4, "Lautstärke 4": 0.4, "Lautstärke 0": 0.0,
          "Lautstärke 10": 1.0, "Lautstärke 100": 1.0, "Lautstärke 250": 1.0, "Stell die Lautstärke auf 30 Prozent": 0.3,
          "Mach leiser auf 30 %": 0.3, "Mach lauter auf 70 Prozent": 0.7, "Lautstärke auf vierzig Prozent": 0.4,
          "Lautstärke auf Stufe vier": 0.4, "Lautstärke fünfundzwanzig Prozent": 0.25, "Lautstärke auf hundert": 1.0,
          "Lautstärke 5 Prozent": 0.05}
    ok("Schnellweg Lautstaerke: Prozent, Stufe, Zahlwort, Begrenzung (" + str(len(lw)) + " Saetze)",
       all((er(t) or {}).get("befehl") == "lautstaerke" and (er(t) or {}).get("wert") == w for t, w in lw.items()),
       [(t, (er(t) or {}).get("wert")) for t, w in lw.items() if (er(t) or {}).get("wert") != w])
    ok("Schnellweg Lautstaerke: keine Fehlerkennung (Timer, Licht, Heizung, zwei Zahlen, Frage)",
       all((er(t) or {}).get("befehl") != "lautstaerke" for t in (
           "Stell einen Timer auf 40 Minuten", "Mach das Licht auf 40 Prozent", "Heizung auf 21 Grad", "Stell den Timer auf 5",
           "Lautstärke auf 40 oder 50", "Lautstärke", "Lautstärke auf Stufe", "Wie hoch ist die Lautstärke 40", "Stufe vier",
           "Lautstärke auf 5 Prozent und Licht aus", "Wecker auf 7 Uhr"))
       and er("Stell einen Timer auf 40 Minuten")["art"] == "timer" and er("Lautstärke auf 40 Prozent?") is None)
    pz = {"Lautstärke auf 5 %": 0.05, "Lautstärke 8%": 0.08, "Mach leiser auf 30 %": 0.3, "Lautstärke auf 5 Prozent": 0.05, "Lauter auf 2": 0.2}
    ok("Schnellweg Lautstaerke: '%' zaehlt als Prozent, nicht als Stufe", all((er(t) or {}).get("wert") == w for t, w in pz.items()),
       [(t, (er(t) or {}).get("wert")) for t in pz])
    ok("Schnellweg Lautstaerke en: 5%", (er("set the volume to 5%", "en") or {}).get("wert") == 0.05 and (er("volume 5 %", "en") or {}).get("wert") == 0.05)
    ok("Schnellweg Lautstaerke: relativ oder unsinnig -> KI (zwei mal lauter, Stufe 40, Stufe 5 %, up one)",
       all(er(t) is None for t in ("Mach zwei mal lauter", "Mach 2 mal lauter", "Lautstärke auf Stufe 40", "Lautstärke Stufe 5 %"))
       and er("turn the volume up one", "en") is None and er("turn the volume down 10 percent", "en") is None
       and (er("turn the volume up to 40 percent", "en") or {}).get("wert") == 0.4)
    ok("Schnellweg Lautstaerke en", (er("set the volume to 40 percent", "en") or {}).get("wert") == 0.4
       and (er("volume 5", "en") or {}).get("wert") == 0.5 and (er("volume forty five", "en") or {}).get("wert") == 0.45 and (er("volume level 4", "en") or {}).get("wert") == 0.4
       and er("set a timer to 40 minutes", "en") is None and er("set the lights to 40 percent", "en") is None)
    en = {"pause the music": "pausieren", "resume": "weiter", "next song": "naechste", "skip": "naechste", "previous song": "vorherige",
          "louder": "lauter", "turn the volume down": "leiser", "make it a bit quieter, please": "leiser"}
    es = {"pausa": "pausieren", "continúa": "weiter", "siguiente canción": "naechste", "canción anterior": "vorherige",
          "sube el volumen": "lauter", "baja la música": "leiser", "más bajo": "leiser"}
    ok("Schnellweg en/es", all((er(t, "en") or {}).get("befehl") == b for t, b in en.items())
       and all((er(t, "es") or {}).get("befehl") == b for t, b in es.items()), [t for t, b in {**en, **es}.items()
                                                                                if (er(t, "en") or er(t, "es") or {}).get("befehl") != b])
    ok("Schnellweg en/es/ru/th: nur Medien-Saetze, sonst KI (Timer, Uhr, Liste, Thai)",
       er("set a timer for 5 minutes", "en") is None and er("What time is it", "en") is None and er("Wie spät ist es", "es") is None
       and er("Pause", "ru") is None and er("Pause", "th") is None and er("turn it up", "en") is None and er("pause", "en")["befehl"] == "pausieren")

    # --- Konten, Anbindung ---
    s, d, _ = call("PUT", "/api/settings/ha", A, {"url": U1, "token": TOK_ADMIN})
    ok("HA-Anbindung Anna (Admin-Token)", s == 200 and d.get("eingerichtet") is True, (s, d))
    s, d, _ = call("PUT", "/api/settings/ha", BB, {"url": U1, "token": TOK_USER})
    ok("HA-Anbindung Bert (Benutzer-Token)", s == 200 and d.get("eingerichtet") is True, (s, d))

    did, dtok = raum.anlegen(A, "Kueche", "Küche")
    s, d, _ = fg_put(A, did, {"ha_anzeigen": [{"name": "Musik", "entity_id": "media_player.musik"},
                                              {"name": "Fernseher", "entity_id": "media_player.tv"},
                                              {"name": "Aus-Player", "entity_id": "media_player.aus"},
                                              {"name": "Weg", "entity_id": "media_player.weg"},
                                              {"name": "Temperatur", "entity_id": "sensor.temp"},
                                              {"name": "Gruppe", "entity_id": "media_player.gruppe"}],
                              "ha_aktionen": [{"name": "Fernseher aus", "entity_id": "media_player.tv", "dienst": "media_player.turn_off"},
                                              {"name": "Musik pause", "entity_id": "media_player.musik", "dienst": "media_player.media_pause"},
                                              {"name": "Nur Laut", "entity_id": "media_player.nurlaut", "dienst": "media_player.volume_up"},
                                              {"name": "Küchenlicht", "entity_id": "light.kueche", "dienst": "light.turn_on"}]})
    ok("Freigaben Display Küche gespeichert (Player als Anzeige und als Aktion)", s == 200 and len(d.get("ha_aktionen") or []) == 4, (s, d))
    ids = {x["name"]: x["id"] for x in (d.get("ha_anzeigen") or []) + (d.get("ha_aktionen") or [])}
    did_b, tok_b = raum.anlegen(A, "Flur", "Flur")        # ohne Freigaben

    # --- /zustand ---
    n0 = len(CALLS)
    s, alt, _ = zustand(dtok, "ha")
    ok("/zustand?kann=ha (aelteres Display): kein 'medien', Medien-Knoepfe und Player-Anzeigen wie bisher",
       s == 200 and "medien" not in alt and {a["name"] for a in alt["aktionen"]} >= {"Musik pause", "Nur Laut", "Fernseher aus"}
       and "Musik" in {a["name"] for a in alt["ha_anzeigen"]}, alt)
    s, z, raw = zustand(dtok)
    ok("/zustand?kann=ha,medien: Medien-Knoepfe und Player-Anzeigen entfallen, Ein/Aus und Licht bleiben",
       s == 200 and {a["name"] for a in z["aktionen"]} == {"Fernseher aus", "Küchenlicht"}
       and {a["name"] for a in z["ha_anzeigen"]} == {"Temperatur"}, z)
    names = [x["name"] for x in z.get("medien") or []]
    ok("medien: je Entitaet eine Kachel (Anzeigen zuerst, dann Aktionen), Reihenfolge", names == ["Musik", "Fernseher", "Aus-Player", "Weg", "Gruppe", "Nur Laut"], names)
    m = medium(z, "Musik")
    ok("Musik: Titel, Kuenstler, Album, App, Lautstaerke, Funktionen, Cover-Kennung",
       m and m["zustand"] == "playing" and m["titel"] == "Der Titel" and m["kuenstler"] == "Die Band" and m["album"] == "Das Album"
       and m["app"] == "Spotify" and m["lautstaerke"] == 0.5 and m["funktionen"] == ["abspielen", "pausieren", "naechste", "vorherige", "lauter", "leiser"]
       and m["erreichbar"] is True and len(m["cover"]) == 12 and m["id"] == ids["Musik"], m)
    ok("Musik: Fortschritt ist fortgeschrieben (spielt) und hoechstens die Dauer", m and m["dauer"] == 200 and 50 <= m["position"] <= 150, m)
    t = medium(z, "Fernseher")
    ok("Fernseher (pausiert): Serie, Staffel, Folge, App, ohne Lautstaerke-Knoepfe, ohne Cover, ohne Fortschritt",
       t and t["zustand"] == "paused" and t["serie"] == "Die Serie" and t["staffel"] == 2 and t["folge"] == 5 and t["app"] == "Netflix"
       and t["funktionen"] == ["abspielen", "pausieren", "naechste", "vorherige"] and t["cover"] == "" and t["position"] is None
       and t["lautstaerke"] is None, t)
    ok("Aus: ruhig, Name und Zustand 'off' (die Oberflaeche zeigt keine Knoepfe)", medium(z, "Aus-Player")["zustand"] == "off")
    w = medium(z, "Weg")
    ok("Nicht verfuegbar: erreichbar, Zustand 'unavailable', keine Funktionen", w and w["zustand"] == "unavailable" and w["funktionen"] == [], w)
    ok("Nur Laut (idle): Funktionen nur lauter/leiser/abspielen/pausieren",
       medium(z, "Nur Laut")["funktionen"] == ["abspielen", "pausieren", "lauter", "leiser"], medium(z, "Nur Laut"))
    ok("Nach 'Gruppe' (Mitglied freigegeben): lesbar", medium(z, "Gruppe")["erreichbar"] is True)
    ok("Zustand: nie entity_id, Token, HA-Adresse oder Cover-Pfad",
       "media_player." not in raw and TOK_ADMIN not in raw and U1 not in raw and "127.0.0.1" not in raw and "media_player_proxy" not in raw and "token=" not in raw, raw[:300])
    s, z0, _ = zustand(tok_b)
    ok("Display ohne Freigaben: medien leer, nichts von Display Küche", s == 200 and z0.get("medien") == [] and z0["aktionen"] == [], z0)
    s, z0, _ = zustand(dtok, "")
    ok("ohne kann: weder medien noch HA-Listen gefuellt", s == 200 and "medien" not in z0 and z0["aktionen"] == [], z0)
    time.sleep(LESEN_WARTEN)
    n0 = len(CALLS)
    zustand(dtok)
    ok("HA-Last: je Player ein Aufruf (Gruppe: dazu ihr Mitglied), kein Cover-Abruf durch /zustand",
       len([c for c in CALLS[n0:] if c[0] == "GET" and c[1].startswith("/api/states/")]) <= 8
       and not [c for c in CALLS[n0:] if "media_player_proxy" in c[1]], [c[1] for c in CALLS[n0:]])

    # --- Befehle ---
    n0 = len(CALLS)
    s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Musik']}/befehl", dtok, {"befehl": "pausieren"})
    sv = services(n0)
    ok("Befehl pausieren: ok, genau media_player.media_pause mit nur entity_id", s == 200 and d.get("ok") is True and len(sv) == 1
       and sv[0][1] == "/api/services/media_player/media_pause" and json.loads(sv[0][3]) == {"entity_id": "media_player.musik"}, (s, d, sv))
    STATES["media_player.musik"]["state"] = "playing"
    for bef, dienst in (("abspielen", "media_play"), ("naechste", "media_next_track"), ("vorherige", "media_previous_track"),
                        ("lauter", "volume_up"), ("leiser", "volume_down")):
        n0 = len(CALLS)
        s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Musik']}/befehl", dtok, {"befehl": bef})
        sv = services(n0)
        ok(f"Befehl {bef} -> {dienst}", s == 200 and len(sv) == 1 and sv[0][1] == "/api/services/media_player/" + dienst, (s, d, sv))
    n0 = len(CALLS)
    s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Fernseher']}/befehl", dtok, {"befehl": "lauter"})
    ok("Fernseher ohne Lautstaerke: lauter -> 409 raum_medien_nicht_unterstuetzt, kein Dienstaufruf",
       s == 409 and code(d) == "raum_medien_nicht_unterstuetzt" and not services(n0), (s, d))
    s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Nur Laut']}/befehl", dtok, {"befehl": "lauter"})
    ok("Nur Laut: lauter geht (volume_up), naechste nicht", s == 200 and services(n0)[-1][1].endswith("/volume_up"), (s, d))
    n0 = len(CALLS)
    s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Nur Laut']}/befehl", dtok, {"befehl": "naechste"})
    ok("Nur Laut: naechste -> 409", s == 409 and not services(n0), (s, d))
    for bef in ("ausschalten", "einschalten", "turn_off", "volume_set", "play_media", "", None, 5, ["lauter"], "LAUTER", "lauter "):
        n0 = len(CALLS)
        s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Musik']}/befehl", dtok, {"befehl": bef})
        ok(f"Befehl {bef!r} -> 400, kein Dienstaufruf", s == 400 and code(d) == "raum_anfrage" and not services(n0), (s, d))
    s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Musik']}/befehl", dtok, {})
    ok("Befehl ohne Angabe -> 400", s == 400, (s, d))
    for fremd in ("gibtsnicht", "media_player.musik", "media_player.fremd", ids["Temperatur"], ids["Küchenlicht"], "../x", "a" * 80):
        n0 = len(CALLS)
        s, d, _ = rcall("POST", f"/api/raum/v1/medien/{urllib.parse.quote(fremd, safe='')}/befehl", dtok, {"befehl": "pausieren"})
        ok(f"Befehl an {fremd[:24]!r} (kein Player dieses Displays) -> 404/422, kein Aufruf", s in (404, 422) and not services(n0), (s, d))
    n0 = len(CALLS)
    s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Musik']}/befehl", tok_b, {"befehl": "pausieren"})
    ok("Display Flur (ohne Freigabe): id von Display Küche -> 404, kein Aufruf", s == 404 and code(d) == "raum_nicht_gefunden" and not services(n0), (s, d))
    s, d, _ = call("POST", f"/api/raum/v1/medien/{ids['Musik']}/befehl", A, {"befehl": "pausieren"})
    ok("Sitzung statt Display-Token -> abgelehnt", s in (401, 403), (s, d))
    s, d, _ = call("POST", f"/api/raum/v1/medien/{ids['Musik']}/befehl", None, {"befehl": "pausieren"})
    ok("ohne Anmeldung -> 401", s == 401, (s, d))
    # Gruppe, die nachtraeglich ein Schloss enthaelt: lesen und steuern gesperrt (live geprueft)
    STATES["media_player.gruppe"]["attributes"]["entity_id"] = ["media_player.musik", "lock.haustuer"]
    n0 = len(CALLS)
    time.sleep(LESEN_WARTEN)
    s, z, _ = zustand(dtok)
    ok("Gruppe mit Schloss nachtraeglich: nicht lesbar (erreichbar false, ohne Funktionen)", medium(z, "Gruppe")["erreichbar"] is False
       and medium(z, "Gruppe")["funktionen"] == [], medium(z, "Gruppe"))
    s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Gruppe']}/befehl", dtok, {"befehl": "pausieren"})
    ok("... und kein Befehl", s == 502 and not services(n0), (s, d))
    STATES["media_player.gruppe"]["attributes"]["entity_id"] = ["media_player.musik"]
    # nachtraeglich aus den Freigaben genommen: sofort nicht mehr steuerbar
    set_einst(did, {"ha_anzeigen": [x for x in einst_of(did)["ha_anzeigen"] if x["entity_id"] != "media_player.tv"],
                    "ha_aktionen": [x for x in einst_of(did)["ha_aktionen"] if x["entity_id"] != "media_player.tv"]})
    n0 = len(CALLS)
    s, d, _ = rcall("POST", f"/api/raum/v1/medien/{ids['Fernseher']}/befehl", dtok, {"befehl": "pausieren"})
    ok("Freigabe entzogen: Befehl -> 404, kein Aufruf", s == 404 and not services(n0), (s, d))
    # von Hand in die Datenbank geschriebener Player, der es nicht darf (Tuer-Gruppe, Schloss als media_player-Name)
    set_einst(did, {"ha_anzeigen": einst_of(did)["ha_anzeigen"] + [{"id": "hand1", "name": "Handgemacht", "entity_id": "media_player.fremd2", "device_class": ""}]})
    n0 = len(CALLS)
    s, d, _ = rcall("POST", "/api/raum/v1/medien/hand1/befehl", dtok, {"befehl": "pausieren"})
    ok("Von Hand eingetragener Player ohne Zustand in HA: kein Dienstaufruf", not services(n0), (s, d))
    set_einst(did, {"ha_anzeigen": [x for x in einst_of(did)["ha_anzeigen"] if x["id"] != "hand1"]})

    # --- Cover ---
    ncov = len(CALLS)
    did_c, tok_c = raum.anlegen(A, "Cover", "Cover")
    cov = ["c_ok", "c_abs", "c_slash", "c_pfad", "c_punkt", "c_redirect", "c_html", "c_svg", "c_gross", "c_leer"]
    s, d, _ = fg_put(A, did_c, {"ha_anzeigen": [{"name": "Cover " + n, "entity_id": "media_player." + n} for n in cov[:7]]})
    ok("Freigaben Display Cover gespeichert", s == 200, (s, d))
    cid = {x["name"]: x["id"] for x in d["ha_anzeigen"]}
    # Spieler sind auf MEDIEN_MAX (8) begrenzt: die weiteren Angriffe auf einem zweiten Display
    did_c2, tok_c2 = raum.anlegen(A, "Cover2", "Cover2")
    s, d, _ = fg_put(A, did_c2, {"ha_anzeigen": [{"name": "Cover " + n, "entity_id": "media_player." + n} for n in cov[7:]]})
    cid.update({x["name"]: x["id"] for x in d["ha_anzeigen"]})
    s, z, _ = zustand(tok_c)
    ok("Cover-Kennung nur, wo entity_picture ein erlaubter relativer Pfad ist",
       s == 200 and medium(z, "Cover c_ok")["cover"] != "" and medium(z, "Cover c_redirect")["cover"] != ""
       and all(medium(z, "Cover " + n)["cover"] == "" for n in ("c_abs", "c_slash", "c_pfad", "c_punkt")), [(x["name"], x["cover"]) for x in z["medien"]])
    n0 = len(CALLS)
    s, bild, hdr = call("GET", f"/api/raum/v1/medien/{cid['Cover c_ok']}/cover", tok_c, raw_ok=True)
    kopf = {k.lower(): v for k, v in hdr.items()}
    ok("Cover: PNG-Bytes ueber Saga, Typ nach den Bytes, nosniff, CSP, private", s == 200 and bild == PNG and kopf.get("content-type") == "image/png"
       and kopf.get("x-content-type-options") == "nosniff" and "sandbox" in kopf.get("content-security-policy", "")
       and kopf.get("cache-control", "").startswith("private"), (s, hdr))
    geholt = [c for c in CALLS[n0:] if "media_player_proxy" in c[1]]
    ok("Cover: genau ein Abruf, mit Token von Saga, nur der eigene Pfad", len(geholt) == 1 and geholt[0][2] == "admin"
       and geholt[0][1].startswith("/api/media_player_proxy/media_player.c_ok?"), geholt)
    k = medium(z, "Cover c_ok")["cover"]
    s, bild, hdr = call("GET", f"/api/raum/v1/medien/{cid['Cover c_ok']}/cover?v={k}", tok_c, raw_ok=True)
    ok("Cover: zweiter Abruf aus dem Zwischenspeicher (kein neuer HA-Abruf)", s == 200 and bild == PNG
       and len([c for c in CALLS[n0:] if "media_player_proxy" in c[1]]) == 1)
    for n in ("c_abs", "c_slash", "c_pfad", "c_punkt", "c_redirect", "c_html"):
        n1 = len(CALLS)
        s, bild, hdr = call("GET", f"/api/raum/v1/medien/{cid['Cover ' + n]}/cover", tok_c, raw_ok=True)
        ok(f"Cover {n}: 404 raum_kein_cover", s == 404 and b"raum_kein_cover" in bild, (s, bild[:80]))
        neu = [c[1] for c in CALLS[n1:] if c[0] == "GET" and not c[1].startswith("/api/states/media_player")]
        if n in ("c_abs", "c_slash", "c_pfad", "c_punkt"):
            ok(f"Cover {n}: gar kein Abruf des Bildes", neu == [], neu)
        elif n == "c_redirect":
            ok("Cover c_redirect: Weiterleitung nicht gefolgt", all("lock.haustuer" not in p or p.startswith("/api/states/media_player") for p in neu)
               and "/api/states/lock.haustuer" not in neu, neu)
    ok("Cover: nie ein anderer Pfad geholt als der Bildpfad (kein /api/states/lock..., kein fremder Host)",
       "/api/states/lock.haustuer" not in [c[1] for c in CALLS[ncov:] if c[0] == "GET"] and not FREMD_GEHOLT, FREMD_GEHOLT)
    for n in ("c_svg", "c_gross", "c_leer"):
        s, bild, hdr = call("GET", f"/api/raum/v1/medien/{cid['Cover ' + n]}/cover", tok_c2, raw_ok=True)
        ok(f"Cover {n}: 404", s == 404 and b"<svg" not in bild, (s, bild[:60]))
    s, bild, hdr = call("GET", f"/api/raum/v1/medien/{cid['Cover c_ok']}/cover", dtok, raw_ok=True)
    ok("Cover einer anderen Display-Freigabe -> 404", s == 404, s)
    s, bild, hdr = call("GET", f"/api/raum/v1/medien/{cid['Cover c_ok']}/cover", None, raw_ok=True)
    ok("Cover ohne Anmeldung -> 401", s == 401, s)
    s, bild, hdr = call("GET", f"/api/raum/v1/medien/{cid['Cover c_ok']}/cover", A, raw_ok=True)
    ok("Cover mit Sitzung statt Display-Token -> abgelehnt", s in (401, 403), s)
    s, bild, hdr = call("GET", f"/api/raum/v1/medien/{ids['Musik']}/cover", dtok, raw_ok=True)
    ok("Cover Musik (anderes Display): ueber seine eigene id ok", s == 200 and bild == PNG, s)

    # --- Sprache: Schnellweg, Zielwahl ---
    # Display Küche: Musik spielt, Fernseher (entzogen), Nur Laut idle -> "Pause" trifft Musik
    STATES["media_player.musik"]["state"] = "playing"
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Pause")
    sv = services(n0)
    ok(f"Sprache 'Pause': Schnellweg, nur Musik spielt -> media_pause ({d.get('sagen')})", s == 200 and d.get("schnellweg") is True
       and d.get("sagen") == "Musik ist pausiert." and len(sv) == 1 and sv[0][1].endswith("/media_player/media_pause")
       and json.loads(sv[0][3]) == {"entity_id": "media_player.musik"} and d.get("ki") is False, (s, d, sv))
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Weiter")
    sv = services(n0)
    ok(f"Sprache 'Weiter': der pausierte Player spielt weiter ({d.get('sagen')})", s == 200 and d.get("sagen") == "Musik spielt weiter."
       and len(sv) == 1 and sv[0][1].endswith("/media_play"), (s, d, sv))
    time.sleep(LESEN_WARTEN)
    for text, dienst, satz in (("Lauter", "volume_up", "Musik ist lauter."), ("Mach die Musik leiser", "volume_down", "Musik ist leiser."),
                               ("Nächstes Lied", "media_next_track", "Nächster Titel auf Musik."),
                               ("Vorheriges Lied", "media_previous_track", "Vorheriger Titel auf Musik.")):
        n0 = len(CALLS)
        s, d, _ = sprich(dtok, text)
        sv = services(n0)
        ok(f"Sprache {text!r} -> {dienst} ({d.get('sagen')})", s == 200 and d.get("sagen") == satz and len(sv) == 1 and sv[0][1].endswith("/" + dienst), (s, d, sv))
    # 3344: Lautstaerke auf einen Wert (Prozent, Stufe 0-10, Zahlwort), Begrenzung, Wert-Dienst volume_set
    dtok_alt = dtok
    did_d3, dtok = raum.anlegen(A, "Kueche d3", "Küche")            # Sprach-Limit 10 je Minute und Display: eigenes Display
    set_einst(did_d3, {k: einst_of(did)[k] for k in ("ha_anzeigen", "ha_aktionen")})
    for text, pct in (("Lautstärke auf 40 Prozent", 40), ("Lautstärke 5", 50), ("Lautstärke auf Stufe vier", 40),
                      ("Mach leiser auf 30 %", 30), ("Lautstärke 150", 100)):
        n0 = len(CALLS)
        s, d, _ = sprich(dtok, text)
        sv = services(n0)
        ok(f"Sprache {text!r} -> volume_set {pct} % ({d.get('sagen')})", s == 200 and d.get("schnellweg") is True and d.get("ki") is False
           and d.get("sagen") == f"Musik steht auf {pct} %." and len(sv) == 1 and sv[0][1].endswith("/media_player/volume_set")
           and json.loads(sv[0][3]) == {"entity_id": "media_player.musik", "volume_level": pct / 100}, (s, d, sv))
        time.sleep(LESEN_WARTEN)
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Stell einen Timer auf 40 Minuten")
    ok("Timer auf 40 Minuten bleibt Timer, kein volume_set", s == 200 and any(a_.get("art") == "timer" for a_ in d.get("client_actions") or [])
       and not [x for x in services(n0) if x[1].endswith("volume_set")], (s, d))
    dtok = dtok_alt
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "pause the music", "en")
    ok(f"Sprache en 'pause the music': englische Antwort ({d.get('sagen')})", s == 200 and d.get("sagen") == "Musik is paused." and d.get("sprache") == "en"
       and len(services(n0)) == 1, (s, d))
    STATES["media_player.musik"]["state"] = "playing"
    time.sleep(LESEN_WARTEN)
    s, d, _ = sprich(dtok, "siguiente canción", "es")
    ok(f"Sprache es 'siguiente canción' ({d.get('sagen')})", s == 200 and d.get("sagen") == "Siguiente canción en Musik." and d.get("sprache") == "es", (s, d))
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Pause", "ru")
    ok("Sprache ru 'Pause': nie Schnellweg (KI, hier nicht eingerichtet -> 503)", s == 503 and not services(n0), (s, d))
    STATES["media_player.musik"]["state"] = "playing"
    did_d2, dtok2 = raum.anlegen(A, "Kueche d2", "Küche")           # Sprach-Limit 10 je Minute und Display: neues Display
    set_einst(did_d2, {k: einst_of(did)[k] for k in ("ha_anzeigen", "ha_aktionen")})
    dtok = dtok2
    # nichts spielt: "Pause"/"weiter" gehen an die KI (nicht eingerichtet -> 503), "lauter" sagt es selbst
    for e_ in ("media_player.musik",):
        STATES[e_]["state"] = "paused"
    time.sleep(LESEN_WARTEN)
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Pause")
    ok(f"Nichts spielt: 'Pause' -> ehrlich 'Gerade läuft nichts.' (nicht an die KI), kein Dienstaufruf ({d.get('sagen')})", s == 200 and d.get("sagen") == "Gerade läuft nichts."
       and not services(n0), (s, d))
    s, d, _ = sprich(dtok, "Lauter")
    ok(f"Nichts spielt: 'Lauter' -> 'Gerade läuft nichts.' ({d.get('sagen')})", s == 200 and d.get("sagen") == "Gerade läuft nichts." and not services(n0), (s, d))
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Weiter")
    ok("Musik pausiert: 'Weiter' setzt fort", s == 200 and d.get("sagen") == "Musik spielt weiter." and len(services(n0)) == 1, (s, d))
    STATES["media_player.musik"]["state"] = "playing"
    # Display ohne Player: nichts wird abgefangen
    n0 = len(CALLS)
    s, d, _ = sprich(tok_b, "Pause")
    ok("Display ohne Player: 'Pause' -> KI (503), nichts abgefangen", s == 503 and not services(n0), (s, d))
    s, d, _ = sprich(tok_b, "Stell einen Timer auf 5 Minuten")
    ok("Timer unveraendert (Schnellweg)", s == 200 and d.get("schnellweg") is True and any(a.get("art") == "timer" for a in d.get("client_actions") or []), (s, d))
    # Kollision: An/Aus-Aktion und Theme neben Player
    n0 = len(CALLS)
    s, d, _ = sprich(dtok, "Mach das Licht in der Küche an")
    ok("Licht an daneben unveraendert (Schnellweg HA)", s == 200 and d.get("sagen") == "Das Licht in der Küche ist an." and len(services(n0)) == 1, (s, d))
    s, d, _ = sprich(dtok, "Zurück auf Hell")
    # Bugs-DB 3307: seit 3236 heisst die Antwort "Design Hell ist schon an." (Design statt Theme)
    ok("Theme-Satz 'Zurück auf Hell' unveraendert", s == 200 and d.get("schnellweg") is True and "Design" in d.get("sagen", ""), (s, d))

    # Zielwahl bei mehreren: Raum per HA-Bereich (Admin-Token) bzw. Name (Benutzer-Token), sonst Rueckfrage
    freig = {"ha_anzeigen": [{"name": "Küche Lautsprecher", "entity_id": "media_player.k_laut"},
                             {"name": "Bad Radio", "entity_id": "media_player.b_radio"}]}
    did_k, tok_k = raum.anlegen(A, "Kueche zwei", "Küche")
    did_w, tok_w = raum.anlegen(A, "Wohnzimmer", "Wohnzimmer")
    did_u, tok_u = raum.anlegen(BB, "Kueche Bert", "Küche")
    for u, di in ((A, did_k), (A, did_w), (BB, did_u)):
        s, d, _ = fg_put(u, di, freig)
        ok(f"Freigaben fuer Zielwahl ({di})", s == 200, (s, d))
    for e_ in ("media_player.k_laut", "media_player.b_radio"):
        STATES[e_]["state"] = "playing"
    n0 = len(CALLS)
    s, d, _ = sprich(tok_k, "Pause")
    sv = services(n0)
    ok(f"Zwei spielen, Display in der Küche (HA-Bereich per Template, Admin-Token): nur der in der Küche ({d.get('sagen')})",
       s == 200 and d.get("sagen") == "Küche Lautsprecher ist pausiert." and len(sv) == 1 and json.loads(sv[0][3])["entity_id"] == "media_player.k_laut"
       and any(c[1] == "/api/template" and c[2] == "admin" for c in CALLS[n0:]), (s, d, sv))
    STATES["media_player.k_laut"]["state"] = "playing"
    time.sleep(LESEN_WARTEN)
    n0 = len(CALLS)
    s, d, _ = sprich(tok_u, "Pause")
    sv = services(n0)
    ok(f"Benutzer-Token (Template 401): Bereich unbekannt, kein Raten ueber den Namen -> Rueckfrage, nichts geschaltet ({d.get('sagen')})", s == 200
       and d.get("sagen") == "Welchen Player meinst du: Küche Lautsprecher oder Bad Radio?" and not sv, (s, d, sv))
    STATES["media_player.k_laut"]["state"] = "playing"
    time.sleep(LESEN_WARTEN)
    n0 = len(CALLS)
    s, d, _ = sprich(tok_w, "Leiser")
    ok(f"Zwei spielen, keiner im Raum (Wohnzimmer): Rueckfrage, nichts geschaltet ({d.get('sagen')})", s == 200
       and d.get("sagen") == "Welchen Player meinst du: Küche Lautsprecher oder Bad Radio?" and not services(n0)
       and d.get("weiter_zuhoeren") is True and d.get("ki") is True and d.get("gespraech"), (s, d))
    n0 = len(CALLS)
    s, d, _ = sprich(tok_w, "next song", "en")
    ok(f"... englisch gesagt, englische Rueckfrage ({d.get('sagen')})", s == 200 and "Which player" in d.get("sagen", "") and not services(n0), (s, d))
    STATES["media_player.b_radio"]["state"] = "paused"
    time.sleep(LESEN_WARTEN)
    n0 = len(CALLS)
    s, d, _ = sprich(tok_w, "Leiser")
    ok(f"Nur noch einer spielt, aber woanders (Bereich Küche): Rueckfrage mit Bereich ({d.get('sagen')})", s == 200
       and d.get("sagen") == "Meinst du den Küche Lautsprecher im Küche?" and not services(n0) and d.get("ki") is True, (s, d))
    s, d, _ = sprich(tok_w, "ja")
    ok(f"'ja' fuehrt den gemerkten Befehl aus ({d.get('sagen')})", s == 200 and d.get("sagen") == "Küche Lautsprecher ist leiser." and len(services(n0)) == 1
       and services(n0)[0][1].endswith("/volume_down"), (s, d))
    STATES["media_player.b_radio"]["state"] = "playing"

    # Werkzeug "medien" der KI (im Prozess, wie die Werkzeug-Schleife es ruft)
    dev = {"id": did_w, "uid": A, "name": "Wohnzimmer", "raum": "Wohnzimmer", "einstellungen": einst_of(did_w), "kann": frozenset()}
    lg = de(raum_ki.lage, dev)
    ok("KI: Werkzeug 'medien' wird angeboten, Kontext nennt die Player, kein Werkzeug ohne Player",
       "medien" in [x["name"] for x in raum_ki.werkzeuge(lg)] and "Bad Radio" in raum_ki.kontext(dev, lg, "de", "r1")
       and "medien" not in [x["name"] for x in raum_ki.werkzeuge(de(raum_ki.lage, dict(dev, einstellungen={})))])
    stt = {"rid": "r1", "text": "x", "karten": [], "aktionen": [], "gelesen": False, "gelesen_je": False, "n_werkzeuge": 0,
           "ende": time.monotonic() + 20, "sprache": "de"}
    n0 = len(CALLS)
    r = de(raum_ki.ausfuehren, dev, lg, {"medien"}, [{"id": "t1", "name": "medien", "input": {"befehl": "leiser", "player": ""}}], dict(stt))[0]
    ok("KI-Werkzeug ohne Player bei zwei spielenden: Fehler 'mehrere' mit Namen, nichts geschaltet",
       r.get("is_error") and "Mehrere Player" in r["content"] and "Bad Radio" in r["content"] and not services(n0), r)
    r = de(raum_ki.ausfuehren, dev, lg, {"medien"}, [{"id": "t2", "name": "medien", "input": {"befehl": "pausieren", "player": "bad radio"}}], dict(stt))[0]
    ok("KI-Werkzeug mit Namen: genau dieser Player", not r.get("is_error") and len(services(n0)) == 1
       and json.loads(services(n0)[0][3])["entity_id"] == "media_player.b_radio" and "ist pausiert" not in r["content"] and "Bad Radio" in r["content"], r)
    STATES["media_player.b_radio"]["state"] = "playing"
    r = de(raum_ki.ausfuehren, dev, lg, {"medien"}, [{"id": "t3", "name": "medien", "input": {"befehl": "ausschalten", "player": ""}}], dict(stt))[0]
    ok("KI-Werkzeug: unbekannter Befehl abgelehnt", r.get("is_error") and len(services(n0)) == 1, r)
    r = de(raum_ki.ausfuehren, dev, lg, {"medien"}, [{"id": "t4", "name": "medien", "input": {"befehl": "pausieren", "player": "Fremd"}}], dict(stt))[0]
    ok("KI-Werkzeug: Player ausserhalb der Freigaben -> 'gibt es hier nicht'", r.get("is_error") and "gibt es hier nicht" in r["content"] and len(services(n0)) == 1, r)
    r = de(raum_ki.ausfuehren, dev, lg, {"ha_aktion"}, [{"id": "t5", "name": "medien", "input": {"befehl": "pausieren", "player": "Bad Radio"}}], dict(stt))[0]
    ok("KI-Werkzeug nicht angeboten -> abgelehnt", r.get("is_error") and len(services(n0)) == 1, r)
    ok("Werkzeugergebnis nennt nie Titel, Texte aus HA oder entity_id", all(x not in r["content"] for x in ("media_player.", "Der Titel")))

    # --- Ducking ---
    for e_, v in (("media_player.k_laut", 0.6), ("media_player.b_radio", 0.7)):
        STATES[e_]["attributes"]["volume_level"] = v
        STATES[e_]["state"] = "playing"
    n0 = len(CALLS)
    t0 = time.time()
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": True})
    ok("Ducking an: antwortet sofort {ok, aktiv}", s == 200 and d.get("ok") is True and d.get("aktiv") is True and time.time() - t0 < 1.5, (s, d))
    ok("Ducking: nur der Player im Raum (Küche) wird auf 30 % gestellt, der andere nicht",
       warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001) and vol("media_player.b_radio") == 0.7, (vol("media_player.k_laut"), vol("media_player.b_radio")))
    sv = [c for c in services(n0, "volume_set")]
    ok("Ducking: genau ein volume_set mit entity_id und volume_level", len(sv) == 1 and json.loads(sv[0][3]) == {"entity_id": "media_player.k_laut", "volume_level": 0.18}, sv)
    n1 = len(CALLS)
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": True})        # Erneuerung waehrend der Antwort
    time.sleep(1.0)
    ok("Erneuerung: kein zweites Absenken (alter Wert bleibt gemerkt)", not services(n1, "volume_set") and abs(vol("media_player.k_laut") - 0.18) < 0.001)
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": False})
    ok("Ducking aus: alter Wert zurueck", warte(lambda: abs(vol("media_player.k_laut") - 0.6) < 0.001), vol("media_player.k_laut"))
    ok("Ducking aus: Merker in den Einstellungen weg", warte(lambda: "duck" not in (einst_of(did_k) or {})), einst_of(did_k))
    # 3051: Display von vor 3056 (nur Name 'Küche', Raum leer): Raum = Name -> Ducking und stilles 'Pause' wirken im Bereich Küche
    did_n, tok_n = raum.anlegen(A, "Küche", "")
    s, d, _ = fg_put(A, did_n, freig)
    ok("Display nur mit Namen (Raum leer): Freigaben gespeichert", s == 200, (s, d))
    ok("Display nur mit Namen: kein Raum gespeichert, wirksamer Raum = Name", raum.wirksamer_raum({"name": "Küche", "raum": ""}) == "Küche")
    time.sleep(LESEN_WARTEN)
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_n, {"an": True})
    ok("Ducking (Display ohne Raum, Name 'Küche'): nur der Player im Bereich Küche wird gesenkt",
       s == 200 and warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001) and vol("media_player.b_radio") == 0.7, (s, vol("media_player.k_laut"), vol("media_player.b_radio")))
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_n, {"an": False})
    ok("Ducking aus (Display ohne Raum): alter Wert zurueck", warte(lambda: abs(vol("media_player.k_laut") - 0.6) < 0.001), vol("media_player.k_laut"))
    warte(lambda: "duck" not in (einst_of(did_n) or {}))
    n0 = len(CALLS)
    s, d, _ = sprich(tok_n, "Pause")
    ok(f"'Pause' am Display ohne Raum (Name 'Küche'): der Player im Bereich Küche, ohne Rueckfrage ({d.get('sagen')})",
       s == 200 and d.get("sagen") == "Küche Lautsprecher ist pausiert." and len(services(n0)) == 1, (s, d))
    STATES["media_player.k_laut"]["state"] = "playing"
    time.sleep(LESEN_WARTEN)
    # Nutzer hat selbst gedreht
    n1 = len(CALLS)
    rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": True})
    warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001)
    ok("Merker in den Einstellungen waehrend des Duckings", "duck" in (einst_of(did_k) or {}), einst_of(did_k))
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.9
    rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": False})
    time.sleep(2.0)
    ok("Jemand hat selbst auf 0.9 gedreht: Saga stellt NICHT zurueck", vol("media_player.k_laut") == 0.9 and not [c for c in services(n1, "volume_set") if "0.6" in c[3]], vol("media_player.k_laut"))
    warte(lambda: "duck" not in (einst_of(did_k) or {}))
    # Sicherheitsnetz: kein Ende-Signal
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.6
    t0 = time.time()
    rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": True})
    warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001)
    ok("Ohne Ende-Signal: nach DUCK_MAX_S zurueck (Zeitablauf)", warte(lambda: abs(vol("media_player.k_laut") - 0.6) < 0.001, 20) and time.time() - t0 < 19,
       (vol("media_player.k_laut"), round(time.time() - t0, 1)))
    # Erneuerung haelt es laenger
    rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": True})
    warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001)
    t0 = time.time()
    while time.time() - t0 < DUCK_MAX * 1.8:
        time.sleep(DUCK_MAX / 3)
        rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": True})
    ok("Mit Erneuerung bleibt es leise (laenger als der Zeitablauf)", abs(vol("media_player.k_laut") - 0.18) < 0.001, vol("media_player.k_laut"))
    rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": False})
    ok("... und geht danach zurueck", warte(lambda: abs(vol("media_player.k_laut") - 0.6) < 0.001), vol("media_player.k_laut"))
    # HA tot: Aufruf blockiert nicht; Rueckstellung spaeter
    t0 = time.time()
    rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": True})
    warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001)
    MODUS["tot"] = True
    t0 = time.time()
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": False})
    ok("HA tot: POST /ducking antwortet trotzdem sofort", s == 200 and time.time() - t0 < 1.5, (s, round(time.time() - t0, 2)))
    time.sleep(DUCK_ZEIT_HA_TOT)
    ok("HA tot: Merker bleibt (Player noch leise)", "duck" in (einst_of(did_k) or {}) and abs(vol("media_player.k_laut") - 0.18) < 0.001, einst_of(did_k))
    t0 = time.time()
    s, z, _ = zustand(tok_k)
    ok("HA tot: /zustand haengt nicht (Pause je Konto)", s == 200 and time.time() - t0 < 12, (s, round(time.time() - t0, 1)))
    MODUS["tot"] = False
    ok("HA wieder da: der Waechter stellt den alten Wert zurueck", warte(lambda: abs(vol("media_player.k_laut") - 0.6) < 0.001, 40), vol("media_player.k_laut"))
    ok("... und raeumt den Merker", warte(lambda: "duck" not in (einst_of(did_k) or {}), 10), einst_of(did_k))
    time.sleep(1.0)
    # --- Ducking ohne volume_level: pausieren/fortsetzen; Raum nur exakt ---
    did_p, tok_p = raum.anlegen(A, "Pause", "kueche ")                  # "kueche " == Bereich "Küche" (normalisiert)
    s, d, _ = fg_put(A, did_p, {"ha_anzeigen": [{"name": n, "entity_id": e} for n, e in (("Ohne Wert", "media_player.p_ohne"), ("Nur Play", "media_player.p_ohnepause"),
                                                                                         ("Ohne Wert Bad", "media_player.p_anders"), ("Ohne Bereich", "media_player.p_unbekannt"))]})
    ok("Freigaben Display Pause", s == 200, (s, d))
    for e_ in ("p_ohne", "p_ohnepause", "p_anders", "p_unbekannt"):
        STATES["media_player." + e_]["state"] = "playing"
    n1 = len(CALLS)
    rcall("POST", "/api/raum/v1/ducking", tok_p, {"an": True})
    ok("Ohne volume_level: nur der Player im Raum (Bereich Küche) wird pausiert - nicht der ohne PAUSE, nicht der in Bad, nicht der ohne Bereich",
       warte(lambda: STATES["media_player.p_ohne"]["state"] == "paused") and not services(n1, "volume_set")
       and [json.loads(c[3])["entity_id"] for c in services(n1, "media_pause")] == ["media_player.p_ohne"]
       and all(STATES["media_player." + e_]["state"] == "playing" for e_ in ("p_ohnepause", "p_anders", "p_unbekannt")), [c[1:4:2] for c in services(n1)])
    ok("Merker 'pause' in den Einstellungen", (einst_of(did_p).get("duck") or {}).get("sp", {}).get("media_player.p_ohne", {}).get("art") == "pause", einst_of(did_p).get("duck"))
    n1 = len(CALLS)
    rcall("POST", "/api/raum/v1/ducking", tok_p, {"an": False})
    ok("Ende: media_play, Player spielt wieder", warte(lambda: STATES["media_player.p_ohne"]["state"] == "playing") and len(services(n1, "media_play")) == 1, services(n1))
    # jemand hat dazwischen selbst etwas getan: nicht fortsetzen
    for davor, was in (("off", "ausgeschaltet"), ("playing", "selbst fortgesetzt"), ("idle", "gestoppt")):
        STATES["media_player.p_ohne"]["state"] = "playing"
        time.sleep(0.3)
        rcall("POST", "/api/raum/v1/ducking", tok_p, {"an": True})
        warte(lambda: STATES["media_player.p_ohne"]["state"] == "paused")
        STATES["media_player.p_ohne"]["state"] = davor
        n1 = len(CALLS)
        rcall("POST", "/api/raum/v1/ducking", tok_p, {"an": False})
        time.sleep(1.5)
        ok(f"Nutzer hat dazwischen {was}: kein media_play", not services(n1, "media_play") and STATES["media_player.p_ohne"]["state"] == davor, services(n1))
        warte(lambda: "duck" not in (einst_of(did_p) or {}))
    # Schalter "ducking_pause" aus
    s, d, _ = call("PUT", f"/api/settings/raum/{did_p}/ducking_pause", A, {"ducking_pause": False})
    ok("Einstellung ducking_pause aus", s == 200 and d == {"ducking_pause": False}, (s, d))
    STATES["media_player.p_ohne"]["state"] = "playing"
    n1 = len(CALLS)
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_p, {"an": True})
    time.sleep(2.0)
    ok("ducking_pause aus: nichts pausiert (ducking an wirkt nur auf Player mit Lautstaerke)", not services(n1) and d.get("aktiv") is True, (d, services(n1)))
    rcall("POST", "/api/raum/v1/ducking", tok_p, {"an": False})
    call("PUT", f"/api/settings/raum/{did_p}/ducking_pause", A, {"ducking_pause": True})
    s, d, _ = call("GET", f"/api/settings/raum/{did_p}/ducking_pause", A)
    ok("ducking_pause GET Standard/zurueck an", d == {"ducking_pause": True}, d)
    for bad in ({"ducking_pause": "ja"}, {}, {"ducking_pause": True, "x": 1}):
        ok(f"ducking_pause {bad!r} -> 400", call("PUT", f"/api/settings/raum/{did_p}/ducking_pause", A, bad)[0] == 400)
    # beide Schalter aus: Aufruf meldet aktiv false
    call("PUT", f"/api/settings/raum/{did_p}/ducking_pause", A, {"ducking_pause": False})
    call("PUT", f"/api/settings/raum/{did_p}/ducking", A, {"ducking": False})
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_p, {"an": True})
    ok("beide Schalter aus: aktiv false", d.get("aktiv") is False, d)
    s, z, _ = zustand(tok_p)
    ok("/zustand meldet ducking und ducking_pause", z.get("ducking") is False and z.get("ducking_pause") is False, (z.get("ducking"), z.get("ducking_pause")))
    # anderer Raum: nichts; Raum nur als Teilstring: nichts; Bereich unbekannt (Benutzer-Token): nichts
    did_q, tok_q = raum.anlegen(A, "Anderer Raum", "Wohnzimmer")
    fg_put(A, did_q, {"ha_anzeigen": [{"name": "Ohne Wert", "entity_id": "media_player.p_ohne"}, {"name": "Küche Lautsprecher", "entity_id": "media_player.k_laut"}]})
    did_t, tok_t = raum.anlegen(A, "Teil", "Küchenecke")
    fg_put(A, did_t, {"ha_anzeigen": [{"name": "Ohne Wert", "entity_id": "media_player.p_ohne"}, {"name": "Küche Lautsprecher", "entity_id": "media_player.k_laut"}]})
    STATES["media_player.p_ohne"]["state"] = "playing"
    STATES["media_player.k_laut"]["state"] = "playing"
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.6
    n1 = len(CALLS)
    for tk in (tok_q, tok_t, tok_u):
        rcall("POST", "/api/raum/v1/ducking", tk, {"an": True})
    time.sleep(2.5)
    ok("Raum Wohnzimmer (anderer Bereich), Raum 'Küchenecke' (nur Teilstring), Benutzer-Token (Bereich unbekannt): nichts angefasst",
       not services(n1), services(n1))
    for tk in (tok_q, tok_t, tok_u):
        rcall("POST", "/api/raum/v1/ducking", tk, {"an": False})
    # einzelner spielender Player in einem anderen Bereich: auch nichts
    did_b, tok_bad = raum.anlegen(A, "Nur Bad", "Küche")
    fg_put(A, did_b, {"ha_anzeigen": [{"name": "Bad Radio", "entity_id": "media_player.b_radio"}]})
    STATES["media_player.b_radio"]["state"] = "playing"
    n1 = len(CALLS)
    rcall("POST", "/api/raum/v1/ducking", tok_bad, {"an": True})
    time.sleep(2.0)
    ok("Einziger spielender Player steht im Bereich Bad, Display in der Küche: nichts angefasst", not services(n1), services(n1))
    rcall("POST", "/api/raum/v1/ducking", tok_bad, {"an": False})
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.6

    # --- ausdruecklich genannt (Name oder Raum): auch ohne bekannten HA-Bereich, nur unter den Freigaben dieses Displays ---
    assert raum_schnell.erkennen("Pause im Wohnzimmer")["ort"] == "wohnzimmer" and raum_schnell.erkennen("Lauter auf dem Apple TV")["ort"] == "apple tv"
    assert raum_schnell.erkennen("pause in the kitchen", "en")["ort"] == "kitchen" and raum_schnell.erkennen("Pause")["ort"] == ""
    ok("Ortsangabe wird erkannt (de/en), ohne Ort leer; 'Pause fuer den Timer' bleibt None", raum_schnell.erkennen("Pause für den Timer") is None)
    for e_ in ("k_laut", "b_radio"):
        STATES["media_player." + e_]["state"] = "playing"
    time.sleep(LESEN_WARTEN)
    n1 = len(CALLS)
    s, d, _ = sprich(tok_u, "Pause auf Bad Radio")                      # Benutzer-Token: kein Bereich bekannt, aber der Name genuegt
    sv = services(n1)
    ok(f"Ausdruecklich per Namen (Bereich unbekannt): genau dieser Player ({d.get('sagen')})", s == 200 and d.get("sagen") == "Bad Radio ist pausiert." and len(sv) == 1
       and json.loads(sv[0][3])["entity_id"] == "media_player.b_radio", (s, d, sv))
    STATES["media_player.b_radio"]["state"] = "playing"
    n1 = len(CALLS)
    s, d, _ = sprich(tok_w, "Pause im Bad")                              # Admin: HA-Bereich Bad, Name enthaelt "Bad"
    sv = services(n1)
    ok(f"Ausdruecklich per Raum 'im Bad': Player im Bereich/Namen Bad ({d.get('sagen')})", s == 200 and d.get("sagen") == "Bad Radio ist pausiert." and len(sv) == 1
       and json.loads(sv[0][3])["entity_id"] == "media_player.b_radio", (s, d, sv))
    STATES["media_player.b_radio"]["state"] = "playing"
    n1 = len(CALLS)
    s, d, _ = sprich(tok_w, "Pause im Keller")
    ok(f"Genannter Raum ohne Player in den Freigaben: ehrliche Antwort, nichts geschaltet ({d.get('sagen')})", s == 200 and d.get("sagen") == "Keller ist hier nicht freigegeben."
       and not services(n1), (s, d))
    s, d, _ = sprich(tok_w, "Lauter auf dem Fremd")                          # existiert in HA, steht aber nicht in den Freigaben dieses Displays
    ok(f"Genannter Player, der hier nicht freigegeben ist: bleibt gesperrt ({d.get('sagen')})", s == 200 and d.get("sagen") == "Fremd ist hier nicht freigegeben."
       and not services(n1), (s, d))
    s, d, _ = sprich(tok_p, "Pause auf Ohne")                            # "Ohne Wert" und "Ohne Wert Bad" passen, beide spielen
    ok(f"Mehrdeutiger Name: kurze Nachfrage ({d.get('sagen')})", s == 200 and d.get("sagen") == "Welchen Player meinst du: Ohne Wert, Ohne Wert Bad oder Ohne Bereich?"
       and not services(n1) and d.get("weiter_zuhoeren") is True, (s, d))
    s, d, _ = sprich(tok_p, "pause on ohne wert bad", "en")
    ok(f"Genauer Name (en) trifft genau einen ({d.get('sagen')})", s == 200 and "paused" in d.get("sagen", "") and len(services(n1)) == 1
       and json.loads(services(n1)[0][3])["entity_id"] == "media_player.p_anders", (s, d))
    STATES["media_player.p_anders"]["state"] = "playing"
    stt2 = dict(stt, ende=time.monotonic() + 20)
    dev_w = dict(dev, einstellungen=einst_of(did_w), raum="Wohnzimmer")
    r = de(raum_ki.ausfuehren, dev_w, lg, {"medien"}, [{"id": "t9", "name": "medien", "input": {"befehl": "lauter", "player": "radio"}}], stt2)[0]
    ok("KI-Werkzeug mit Teilname 'radio' (kein Bereich noetig)", not r.get("is_error") and json.loads(services(n1)[-1][3])["entity_id"] == "media_player.b_radio", r)

    # --- Nachbesserungen 3051 (Pruefung): Sprachbefehl waehrend des Duckings, Zeitgrenzen, zwei Displays, Konto loeschen ---
    def aus_ausser(*bleiben):
        for e_ in ("p_ohne", "p_ohnepause", "p_anders", "p_unbekannt"):
            if e_ not in bleiben:
                STATES["media_player." + e_]["state"] = "off"
    did_v, tok_v = raum.anlegen(A, "Lautstaerke", "Küche")
    fg_put(A, did_v, {"ha_anzeigen": [{"name": "Küche Lautsprecher", "entity_id": "media_player.k_laut"}]})
    STATES["media_player.k_laut"].update(state="playing")
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.6
    rcall("POST", "/api/raum/v1/ducking", tok_v, {"an": True})
    warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001)
    s, d, _ = sprich(tok_v, "Lauter")
    ok(f"Lauter waehrend des Duckings rechnet vom alten Wert (0.6 + 0.1), nicht vom leisen ({d.get('sagen')})", s == 200 and abs(vol("media_player.k_laut") - 0.7) < 0.001, (s, d, vol("media_player.k_laut")))
    ok("... der Merker ist weg (Einstellungen)", warte(lambda: "duck" not in (einst_of(did_v) or {})), einst_of(did_v))
    rcall("POST", "/api/raum/v1/ducking", tok_v, {"an": False})
    time.sleep(2.0)
    ok("Ende des Duckings stellt NICHT auf 0.6 zurueck: der Nutzer hat entschieden, es bleibt 0.7", abs(vol("media_player.k_laut") - 0.7) < 0.001, vol("media_player.k_laut"))
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.6
    rcall("POST", "/api/raum/v1/ducking", tok_v, {"an": True})
    warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001)
    s, d, _ = sprich(tok_v, "Leiser")
    ok(f"Leiser waehrend des Duckings: 0.6 - 0.1 = 0.5 ({d.get('sagen')})", s == 200 and abs(vol("media_player.k_laut") - 0.5) < 0.001, (s, d, vol("media_player.k_laut")))
    rcall("POST", "/api/raum/v1/ducking", tok_v, {"an": False})
    time.sleep(1.5)
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.6

    # pause-geduckt: Pause/weiter/naechstes
    did_pp, tok_pp = raum.anlegen(A, "Pause Sprache", "Küche")
    fg_put(A, did_pp, {"ha_anzeigen": [{"name": "Ohne Wert", "entity_id": "media_player.p_ohne"}]})
    def pause_duck(tk):
        aus_ausser("p_ohne")
        STATES["media_player.p_ohne"]["state"] = "playing"
        time.sleep(LESEN_WARTEN)
        rcall("POST", "/api/raum/v1/ducking", tk, {"an": True})
        return warte(lambda: STATES["media_player.p_ohne"]["state"] == "paused")
    time.sleep(LESEN_WARTEN)                                                                # (ein Zwischenspeicher-Treffer verdeckt die Pause)
    warte(lambda: medium(zustand(tok_pp)[1], "Ohne Wert")["erreichbar"], 70, 3.0)          # nach dem HA-Ausfall oben haelt /zustand bis zu 60 s Pause
    ok("Vorbereitung: p_ohne fuers Ducking pausiert", pause_duck(tok_pp))
    s, z, _ = zustand(tok_pp)
    ok("/zustand: geduckt true fuer den von Saga pausierten Player", medium(z, "Ohne Wert")["geduckt"] is True and medium(z, "Ohne Wert")["zustand"] == "paused", medium(z, "Ohne Wert"))
    n1 = len(CALLS)
    s, d, _ = sprich(tok_pp, "Pause")
    ok(f"'Pause' bei pausiertem Ducking-Player: gilt als spielend, bleibt pausiert, kein neuer Befehl ({d.get('sagen')})", s == 200 and d.get("sagen") == "Ohne Wert ist pausiert."
       and not services(n1), (s, d, services(n1)))
    rcall("POST", "/api/raum/v1/ducking", tok_pp, {"an": False})
    time.sleep(1.5)
    ok("... am Ende KEIN Fortsetzen (der Nutzer wollte Pause)", STATES["media_player.p_ohne"]["state"] == "paused" and not services(n1, "media_play"), services(n1))
    ok("pause_duck 2", pause_duck(tok_pp))
    n1 = len(CALLS)
    s, d, _ = sprich(tok_pp, "Weiter")
    ok(f"'Weiter' setzt fort ({d.get('sagen')})", s == 200 and len(services(n1, "media_play")) == 1 and STATES["media_player.p_ohne"]["state"] == "playing", (s, d))
    rcall("POST", "/api/raum/v1/ducking", tok_pp, {"an": False})
    time.sleep(1.5)
    ok("... am Ende kein zweites media_play (Merker weg)", len(services(n1, "media_play")) == 1, services(n1))
    ok("pause_duck 3", pause_duck(tok_pp))
    n1 = len(CALLS)
    s, d, _ = sprich(tok_pp, "Nächstes Lied")
    ok(f"'Nächstes Lied' wirkt auf den pausierten Ducking-Player ({d.get('sagen')})", s == 200 and len(services(n1, "media_next_track")) == 1, (s, d))
    rcall("POST", "/api/raum/v1/ducking", tok_pp, {"an": False})
    ok("... Merker bleibt: am Ende Fortsetzen wie gehabt", warte(lambda: STATES["media_player.p_ohne"]["state"] == "playing"), services(n1))
    # Knopf der Kachel (z. B. an einem zweiten Display) waehrend des Pause-Duckings: wie die Sprache - Pause bleibt, kein Fortsetzen
    ok("pause_duck 4", pause_duck(tok_pp))
    mid_pp = medium(zustand(tok_pp)[1], "Ohne Wert")["id"]
    n1 = len(CALLS)
    s, d, _ = rcall("POST", f"/api/raum/v1/medien/{mid_pp}/befehl", tok_pp, {"befehl": "pausieren"})
    rcall("POST", "/api/raum/v1/ducking", tok_pp, {"an": False})
    time.sleep(1.5)
    ok("Kachel-Knopf Pause waehrend des Pause-Duckings: ok, am Ende KEIN Fortsetzen", s == 200 and STATES["media_player.p_ohne"]["state"] == "paused"
       and not services(n1, "media_play"), (s, d, services(n1)))

    # Zeitgrenzen beim Aufholen (Fortsetzen nur bis 5 min, Lautstaerke bis 1 h)
    for alter, erwartet in ((100, "playing"), (400, "paused")):
        STATES["media_player.p_ohne"]["state"] = "paused"
        set_einst(did_k, {"duck": {"am": time.time(), "sp": {"media_player.p_ohne": {"art": "pause", "name": "x", "am": time.time() - alter}}}})
        raum_medien.aufholen()
        ok(f"Aufholen: Pause-Merker {alter} s alt -> {'fortgesetzt' if erwartet == 'playing' else 'verworfen, nicht fortgesetzt'}", STATES["media_player.p_ohne"]["state"] == erwartet
           and "duck" not in einst_of(did_k), (STATES["media_player.p_ohne"]["state"], einst_of(did_k)))
    for alter, erwartet in ((1000, 0.6), (4000, 0.18)):
        STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.18
        set_einst(did_k, {"duck": {"am": time.time(), "sp": {"media_player.k_laut": {"art": "pegel", "alt": 0.6, "gesetzt": 0.18, "name": "x", "am": time.time() - alter}}}})
        raum_medien.aufholen()
        ok(f"Aufholen: Lautstaerke-Merker {alter} s alt -> {erwartet}", abs(vol("media_player.k_laut") - erwartet) < 0.001 and "duck" not in einst_of(did_k), vol("media_player.k_laut"))
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.6

    # zwei Displays im selben Raum: Player nur einmal angefasst, zurueck erst vom letzten
    did_z1, tok_z1 = raum.anlegen(A, "Zwei a", "Küche")
    did_z2, tok_z2 = raum.anlegen(A, "Zwei b", "Küche")
    for di in (did_z1, did_z2):
        fg_put(A, di, {"ha_anzeigen": [{"name": "Ohne Wert", "entity_id": "media_player.p_ohne"}]})
    aus_ausser("p_ohne")
    STATES["media_player.p_ohne"]["state"] = "playing"
    time.sleep(LESEN_WARTEN)
    n1 = len(CALLS)
    rcall("POST", "/api/raum/v1/ducking", tok_z1, {"an": True})
    rcall("POST", "/api/raum/v1/ducking", tok_z2, {"an": True})
    warte(lambda: STATES["media_player.p_ohne"]["state"] == "paused")
    time.sleep(1.5)
    ok("Zwei Displays: genau ein media_pause", len(services(n1, "media_pause")) == 1, services(n1))
    rcall("POST", "/api/raum/v1/ducking", tok_z1, {"an": False})
    time.sleep(2.0)
    ok("Erstes Display fertig: noch kein Fortsetzen (das zweite hoert zu)", STATES["media_player.p_ohne"]["state"] == "paused" and not services(n1, "media_play"), services(n1))
    rcall("POST", "/api/raum/v1/ducking", tok_z2, {"an": False})
    ok("Zweites Display fertig: genau ein media_play", warte(lambda: STATES["media_player.p_ohne"]["state"] == "playing") and len(services(n1, "media_play")) == 1, services(n1))
    # nichts gedaempft -> keine Schreibzugriffe auf den Merker
    schreib = []
    orig_schreiben = raum_medien._duck_schreiben
    raum_medien._duck_schreiben = lambda *a: schreib.append(a)
    try:
        did_leer, _t = raum.anlegen(A, "Leer", "Küche")
        dev_leer = {"id": did_leer, "uid": A, "name": "Nix", "raum": "Küche", "einstellungen": einst_of(did_leer), "kann": frozenset()}
        raum_medien.melden(dev_leer, True)
        time.sleep(1.5)
        raum_medien.melden(dev_leer, False)
        time.sleep(1.5)
    finally:
        raum_medien._duck_schreiben = orig_schreiben
    ok("Nichts gedaempft: kein UPDATE des Merkers", schreib == [], schreib)
    # Konto loeschen: Ducking wird VOR dem Loeschen der HA-Anbindung zurueckgestellt
    auth.create_user("rmd-carl", PW, "Raum Medien C")
    call("PUT", "/api/settings/ha", "rmd-carl", {"url": U1, "token": TOK_ADMIN})
    did_c3, tok_c3 = raum.anlegen("rmd-carl", "Carl", "Küche")
    fg_put("rmd-carl", did_c3, {"ha_anzeigen": [{"name": "Küche Lautsprecher", "entity_id": "media_player.k_laut"}]})
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.6
    STATES["media_player.k_laut"]["state"] = "playing"
    raum_medien.melden({"id": did_c3, "uid": "rmd-carl", "name": "Carl", "raum": "Küche", "einstellungen": einst_of(did_c3), "kann": frozenset()}, True)
    warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001)
    from saga.userdata import delete_user_data
    delete_user_data("rmd-carl", drop_user=True)
    ok("Konto loeschen: der Player ist danach wieder auf 0.6 (Hook lief vor dem Loeschen der HA-Zeile)", abs(vol("media_player.k_laut") - 0.6) < 0.001, vol("media_player.k_laut"))
    # Schnellweg: lose Ortsangabe ohne Treffer ist nicht unser Satz
    n1 = len(CALLS)
    s, d, _ = sprich(tok_u, "Weiter in 5 Minuten")
    ok("'Weiter in 5 Minuten': kein Medien-Schnellweg (KI, hier nicht eingerichtet -> 503), nichts geschaltet", s == 503 and not services(n1), (s, d))
    s, d, _ = sprich(tok_u, "Pause auf Montag")
    ok("'Pause auf Montag' (lose Ortsangabe, trifft nichts): an die KI statt 'nicht freigegeben'", s == 503 and not services(n1), (s, d))
    ok("Erkennung: 'Weiter in 5 Minuten' kein Medien-Satz, 'im Wohnzimmer' feste, 'auf Bad Radio' lose Ortsangabe",
       raum_schnell.erkennen("Weiter in 5 Minuten") is None and raum_schnell.erkennen("Pause im Wohnzimmer")["ort_fest"] is True
       and raum_schnell.erkennen("Pause auf Bad Radio")["ort_fest"] is False)

    # --- Stillschweigende Wahl (Variante B): eigener Raum, einer woanders, mehrere woanders, nichts; Rueckfrage und "ja" ---
    NAMEN = {"media_player.k_laut": "Küche Lautsprecher", "media_player.b_radio": "Bad Radio"}

    def disp(raum_n, eids, u=A):
        di, tk = raum.anlegen(u, "VB " + secrets.token_hex(2), raum_n)
        fg_put(u, di, {"ha_anzeigen": [{"name": NAMEN[e], "entity_id": e} for e in eids]})
        return di, tk

    def zust(**kw):                                                      # k_laut/b_radio -> Zustand, danach Zwischenspeicher abwarten
        for e_, v in kw.items():
            STATES["media_player." + e_]["state"] = v
        time.sleep(LESEN_WARTEN)
    zust(k_laut="playing", b_radio="off")
    di_b1, tk_b1 = disp("Wohnzimmer", list(NAMEN))
    n1 = len(CALLS)
    s, d, _ = sprich(tk_b1, "Pause")
    ok(f"Einer woanders (Küche, Display Wohnzimmer): Rueckfrage 'Meinst du den ... im Küche?', Folgemodus (ki), nichts geschaltet ({d.get('sagen')})", s == 200
       and d.get("sagen") == "Meinst du den Küche Lautsprecher im Küche?" and d.get("ki") is True and d.get("weiter_zuhoeren") is True and not services(n1), (s, d))
    s, d, _ = sprich(tk_b1, "Ja")
    ok(f"'Ja': Pause wird ausgefuehrt ({d.get('sagen')})", s == 200 and d.get("sagen") == "Küche Lautsprecher ist pausiert." and len(services(n1, "media_pause")) == 1, (s, d))
    n1 = len(CALLS)
    s, d, _ = sprich(tk_b1, "Ja")
    ok("Zweites 'Ja' ohne Rueckfrage: keine Antwort, geht an die KI (503), nichts geschaltet", s == 503 and not services(n1), (s, d))
    # nein / anderer Satz / Zeitablauf / anderes Display
    zust(k_laut="playing")
    di_b2, tk_b2 = disp("Wohnzimmer", list(NAMEN))
    di_b3, tk_b3 = disp("Wohnzimmer", list(NAMEN))
    n1 = len(CALLS)
    sprich(tk_b2, "Pause")
    s, d, _ = sprich(tk_b2, "Nein")
    ok("'Nein': Rueckfrage verworfen, 'Nein' geht normal weiter (KI, 503), nichts geschaltet", s == 503 and not services(n1), (s, d))
    s, d, _ = sprich(tk_b2, "Ja")
    ok("... ein spaeteres 'Ja' trifft nichts mehr", s == 503 and not services(n1), (s, d))
    sprich(tk_b3, "Pause")
    s, d, _ = sprich(tk_b3, "Wie spät ist es")
    ok("Anderer erkannter Satz erledigt die Rueckfrage (Uhrzeit wird beantwortet)", s == 200 and "Uhr" in d.get("sagen", ""), (s, d))
    s, d, _ = sprich(tk_b3, "Ja")
    ok("... danach trifft 'Ja' nichts", s == 503 and not services(n1), (s, d))
    di_b4, tk_b4 = disp("Wohnzimmer", list(NAMEN))
    sprich(tk_b4, "Pause")
    time.sleep(raum_medien.OFFEN_S + 0.8)
    s, d, _ = sprich(tk_b4, "Ja")
    ok("Zeitablauf: 'Ja' nach der Frist trifft nichts", s == 503 and not services(n1), (s, d))
    di_b5, tk_b5 = disp("Wohnzimmer", list(NAMEN))
    di_b6, tk_b6 = disp("Wohnzimmer", list(NAMEN))
    sprich(tk_b5, "Pause")
    s, d, _ = sprich(tk_b6, "Ja")
    ok("Anderes Display kann die Rueckfrage nicht beantworten", s == 503 and not services(n1), (s, d))
    s, d, _ = sprich(tk_b5, "Ja")
    ok("... das fragende Display schon", s == 200 and len(services(n1, "media_pause")) == 1, (s, d))
    # 3342: Echo mit eigenem Player (Sendspin, Name = Geraetename, kein HA-Bereich): Steuerung ohne Rueckfrage an diesen Player
    NAMEN2 = {"media_player.leise": "Leise", "media_player.k_laut": "Küche Lautsprecher"}
    di_e, _tk_e = raum.anlegen(A, "Leise", "Küche")
    fg_put(A, di_e, {"ha_anzeigen": [{"name": n_, "entity_id": e_} for e_, n_ in NAMEN2.items()]})

    def echo_dev(name):
        return {"id": di_e, "uid": A, "name": name, "raum": "Küche", "einstellungen": einst_of(di_e), "art": "echo", "kann": frozenset()}
    zust(leise="playing", k_laut="off")
    n1 = len(CALLS)
    r = raum_medien.steuern(echo_dev("Leise"), "pausieren")
    ok("3342 Echo: spielt nur der eigene Player (ohne Bereich), 'Pause' ohne Rueckfrage an ihn",
       r.get("status") == "ok" and r.get("player") == "Leise" and len(services(n1, "media_pause")) == 1, r)
    zust(leise="playing")                                              # die Attrappe hat nach "Pause" auf paused gestellt
    r = raum_medien.steuern(echo_dev("Leise"), "lauter")
    ok("3342 Echo: 'lauter' ohne Rueckfrage an den eigenen Player", r.get("status") == "ok" and r.get("player") == "Leise", r)
    zust(leise="playing", k_laut="playing")
    n1 = len(CALLS)
    r = raum_medien.steuern(echo_dev("Leise"), "lautstaerke", wert=0.4)
    ok("3342/3344 Echo: 'Lautstaerke auf 40 Prozent' ohne Rueckfrage an den eigenen Player (auch wenn im Raumbereich etwas spielt)",
       r.get("status") == "ok" and r.get("player") == "Leise" and abs(vol("media_player.leise") - 0.4) < 0.011 and abs(vol("media_player.k_laut") - 0.6) < 0.011, (r, vol("media_player.leise")))
    r = raum_medien.steuern(echo_dev("Leise"), "leiser")
    ok("3342 Echo: spielt auch etwas im Raumbereich, gilt der Player an diesem Geraet", r.get("status") == "ok" and r.get("player") == "Leise", r)
    r = raum_medien.steuern(echo_dev("Leis"), "leiser")
    ok("3342 Echo: Name nur enthalten (Leis/Leise) gilt nicht als eigener Player - Raumbereich bleibt", r.get("status") == "ok" and r.get("player") == "Küche Lautsprecher", r)
    zust(leise="off", k_laut="playing")
    r = raum_medien.steuern(echo_dev("Leise"), "leiser")
    ok("3342 Echo: eigener Player spielt nicht - der im Raumbereich", r.get("status") == "ok" and r.get("player") == "Küche Lautsprecher", r)

    # Freigabe zwischen Frage und Antwort entzogen: nichts geschaltet
    zust(k_laut="playing")
    di_b7, tk_b7 = disp("Wohnzimmer", list(NAMEN))
    sprich(tk_b7, "Pause")
    set_einst(di_b7, {"ha_anzeigen": []})
    n1 = len(CALLS)
    s, d, _ = sprich(tk_b7, "Ja")
    ok("Freigabe vor dem 'Ja' entzogen: nichts geschaltet", not services(n1), (s, d))
    # Benutzer-Token (kein Bereich bekannt): Rueckfrage nur mit Namen
    zust(k_laut="off", b_radio="playing")
    di_b8, tk_b8 = disp("Küche", list(NAMEN), u=BB)
    s, d, _ = sprich(tk_b8, "Leiser")
    ok(f"Bereich unbekannt: Rueckfrage nur mit dem Namen ({d.get('sagen')})", s == 200 and d.get("sagen") == "Meinst du den Bad Radio?", (s, d))
    n1 = len(CALLS)
    s, d, _ = sprich(tk_b8, "genau")
    ok("'genau' zaehlt als Ja", s == 200 and len(services(n1, "volume_down")) == 1, (s, d))
    # mehrere woanders: Name oder Raum loest aus
    zust(k_laut="playing", b_radio="playing")
    di_b9, tk_b9 = disp("Wohnzimmer", list(NAMEN))
    di_b10, tk_b10 = disp("Wohnzimmer", list(NAMEN))
    di_b11, tk_b11 = disp("Wohnzimmer", list(NAMEN))
    n1 = len(CALLS)
    s, d, _ = sprich(tk_b9, "Pause")
    ok(f"Mehrere woanders: 'Welchen Player meinst du: A oder B?' ({d.get('sagen')})", s == 200 and d.get("sagen") == "Welchen Player meinst du: Küche Lautsprecher oder Bad Radio?"
       and d.get("ki") is True and not services(n1), (s, d))
    s, d, _ = sprich(tk_b9, "Bad Radio")
    ok(f"Antwort mit dem Namen loest aus ({d.get('sagen')})", s == 200 and d.get("sagen") == "Bad Radio ist pausiert." and [json.loads(c[3])["entity_id"] for c in services(n1, "media_pause")] == ["media_player.b_radio"], (s, d))
    zust(b_radio="playing")
    sprich(tk_b10, "Pause")
    n1 = len(CALLS)
    s, d, _ = sprich(tk_b10, "im Küche")
    ok(f"Antwort mit dem Raum (HA-Bereich) loest aus ({d.get('sagen')})", s == 200 and d.get("sagen") == "Küche Lautsprecher ist pausiert.", (s, d))
    zust(k_laut="playing")
    sprich(tk_b11, "Pause")
    n1 = len(CALLS)
    s, d, _ = sprich(tk_b11, "Keller")
    ok("Antwort, die keinen der beiden trifft: keine Aktion, normal weiter (KI, 503)", s == 503 and not services(n1), (s, d))
    # nichts laeuft
    zust(k_laut="off", b_radio="off")
    di_b12, tk_b12 = disp("Wohnzimmer", list(NAMEN))
    n1 = len(CALLS)
    s, d, _ = sprich(tk_b12, "Pause")
    ok(f"Nichts laeuft: 'Gerade läuft nichts.' ({d.get('sagen')})", s == 200 and d.get("sagen") == "Gerade läuft nichts." and not services(n1), (s, d))
    s, d, _ = sprich(tk_b12, "Weiter")
    ok(f"Nichts pausiert: 'Es ist nichts pausiert.' ({d.get('sagen')})", s == 200 and d.get("sagen") == "Es ist nichts pausiert." and not services(n1), (s, d))
    s, d, _ = sprich(tk_b12, "Lauter")
    ok("Nichts laeuft, 'Lauter': 'Gerade läuft nichts.'", s == 200 and d.get("sagen") == "Gerade läuft nichts.", (s, d))
    # Gespraech/Folgemodus: nacktes Pause/weiter nur mit Player im Raum, sonst KI ohne Rueckfrage; mit Ort immer der Medienweg
    zust(k_laut="playing", b_radio="off")
    di_g1, tk_g1 = disp("Wohnzimmer", list(NAMEN))
    di_g2, tk_g2 = disp("Küche", list(NAMEN))
    s, d0, _ = sprich(tk_g1, "Wie spät ist es")
    gid1 = d0.get("gespraech")
    s, d0, _ = sprich(tk_g2, "Wie spät ist es")
    gid2 = d0.get("gespraech")
    ok("Gespraechskennungen vorhanden", bool(gid1) and bool(gid2), (gid1, gid2))
    n1 = len(CALLS)
    s, d, _ = sprich(tk_g1, "Pause", gespraech=gid1)
    ok("Folgemodus, nur ein Player woanders: nacktes 'Pause' geht an die KI (503), keine Rueckfrage, nichts geschaltet", s == 503 and not services(n1), (s, d))
    s, d, _ = sprich(tk_g1, "Pause im Küche", gespraech=gid1)
    ok(f"Folgemodus mit Ortsangabe: Medienweg ({d.get('sagen')})", s == 200 and d.get("sagen") == "Küche Lautsprecher ist pausiert." and len(services(n1, "media_pause")) == 1, (s, d))
    zust(k_laut="playing")
    n1 = len(CALLS)
    s, d, _ = sprich(tk_g2, "Pause", gespraech=gid2)
    ok(f"Folgemodus mit Player im eigenen Bereich: direkt ({d.get('sagen')})", s == 200 and d.get("sagen") == "Küche Lautsprecher ist pausiert." and len(services(n1, "media_pause")) == 1, (s, d))
    zust(k_laut="playing")
    s, d, _ = sprich(tk_g1, "Lauter", gespraech=gid1)
    ok(f"Folgemodus gilt nur fuer nacktes Pause/weiter: 'Lauter' fragt nach ({d.get('sagen')})", s == 200 and d.get("sagen") == "Meinst du den Küche Lautsprecher im Küche?", (s, d))

    # Randfaelle der Auswahl
    n1 = len(CALLS)
    did_r, tok_r = raum.anlegen(A, "Rand", "Rand")
    s, d, _ = fg_put(A, did_r, {"ha_anzeigen": [{"name": "Leise", "entity_id": "media_player.leise"}, {"name": "Stumm", "entity_id": "media_player.stumm"},
                                                {"name": "Ohne Lautstaerke", "entity_id": "media_player.ohnevol"},
                                                {"name": "Aus-Player", "entity_id": "media_player.aus"}, {"name": "Nur Laut", "entity_id": "media_player.nurlaut"}]})
    ok("Freigaben Display Rand", s == 200, (s, d))
    STATES["media_player.nurlaut"]["state"] = "paused"
    rcall("POST", "/api/raum/v1/ducking", tok_r, {"an": True})
    time.sleep(2.5)
    ok("Ducking: nicht bei Mindestlautstaerke, stumm, ohne Lautstaerke-Funktion, aus, pausiert - kein volume_set", not services(n1, "volume_set"), services(n1, "volume_set"))
    rcall("POST", "/api/raum/v1/ducking", tok_r, {"an": False})
    # nicht freigegebener Player im selben Raum bleibt unberuehrt
    n1 = len(CALLS)
    STATES["media_player.fremd"]["attributes"]["volume_level"] = 0.9
    did_x, tok_x = raum.anlegen(A, "Nix", "Küche")
    rcall("POST", "/api/raum/v1/ducking", tok_x, {"an": True})
    time.sleep(2.0)
    ok("Display ohne Freigabe: Ducking fasst keinen Player an", not services(n1) and vol("media_player.fremd") == 0.9)
    rcall("POST", "/api/raum/v1/ducking", tok_x, {"an": False})
    # zwei spielen im Raum Wohnzimmer (keiner im Raum): nichts gedaempft
    n1 = len(CALLS)
    rcall("POST", "/api/raum/v1/ducking", tok_w, {"an": True})
    time.sleep(2.5)
    ok("Raum bekannt, aber alle Player spielen woanders: nichts gedaempft", not services(n1, "volume_set"), services(n1, "volume_set"))
    rcall("POST", "/api/raum/v1/ducking", tok_w, {"an": False})
    # Einstellung
    s, d, _ = call("GET", f"/api/settings/raum/{did_k}/ducking", A)
    ok("Einstellung ducking: Standard an", s == 200 and d == {"ducking": True}, (s, d))
    call("PUT", f"/api/settings/raum/{did_k}/ducking_pause", A, {"ducking_pause": False})
    s, d, _ = call("PUT", f"/api/settings/raum/{did_k}/ducking", A, {"ducking": False})
    ok("Einstellung ducking aus", s == 200 and d == {"ducking": False}, (s, d))
    for bad in ({"ducking": "ja"}, {"ducking": 1}, {}, {"ducking": True, "x": 1}):
        s, d, _ = call("PUT", f"/api/settings/raum/{did_k}/ducking", A, bad)
        ok(f"Einstellung ducking {bad!r} -> 400", s == 400, (s, d))
    s, d, _ = call("PUT", f"/api/settings/raum/{did_k}/ducking", BB, {"ducking": True})
    ok("Einstellung eines fremden Displays -> 404", s == 404, (s, d))
    s, d, _ = call("PUT", f"/api/settings/raum/{did_k}/ducking", tok_k, {"ducking": True})
    ok("Einstellung mit Display-Token -> 403", s == 403, (s, d))
    s, z, _ = zustand(tok_k)
    s2, e, _ = rcall("GET", "/api/raum/v1/einstellungen", tok_k)
    ok("/zustand und /einstellungen melden ducking", z.get("ducking") is False and e.get("ducking") is False, (z.get("ducking"), e.get("ducking")))
    n1 = len(CALLS)
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": True})
    time.sleep(2.0)
    ok("Ducking aus: Aufruf ok (aktiv false), nichts gedaempft", s == 200 and d.get("aktiv") is False and not services(n1, "volume_set") and vol("media_player.k_laut") == 0.6, (s, d))
    call("PUT", f"/api/settings/raum/{did_k}/ducking", A, {"ducking": True})
    call("PUT", f"/api/settings/raum/{did_k}/ducking_pause", A, {"ducking_pause": True})
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_k, {"an": "ja"})
    ok("Ducking mit ungueltigem Koerper -> 400", s == 400, (s, d))
    s, d, _ = rcall("POST", "/api/raum/v1/ducking", tok_k, {})
    ok("Ducking ohne an -> 400", s == 400, (s, d))
    s, d, _ = call("POST", "/api/raum/v1/ducking", A, {"an": True})
    ok("Ducking mit Sitzung statt Display-Token -> abgelehnt", s in (401, 403), (s, d))
    # Neustart: Merker in den Einstellungen, Server-Prozess weg -> aufholen
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.18
    set_einst(did_k, {"duck": {"am": time.time(), "sp": {"media_player.k_laut": {"art": "pegel", "alt": 0.6, "gesetzt": 0.18, "name": "Küche Lautsprecher", "am": time.time()}}}})
    raum_medien.aufholen()
    ok("Aufholen nach Neustart: alter Wert zurueck, Merker weg", abs(vol("media_player.k_laut") - 0.6) < 0.001 and "duck" not in einst_of(did_k), (vol("media_player.k_laut"), einst_of(did_k)))
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.77
    set_einst(did_k, {"duck": {"am": time.time(), "sp": {"media_player.k_laut": {"art": "pegel", "alt": 0.6, "gesetzt": 0.18, "name": "x", "am": time.time()}}}})
    raum_medien.aufholen()
    ok("Aufholen: Lautstaerke weicht ab (jemand hat gedreht) -> bleibt, Merker weg", vol("media_player.k_laut") == 0.77 and "duck" not in einst_of(did_k), vol("media_player.k_laut"))
    STATES["media_player.p_ohne"]["state"] = "paused"
    set_einst(did_k, {"duck": {"am": time.time(), "sp": {"media_player.p_ohne": {"art": "pause", "name": "x", "am": time.time()}}}})
    raum_medien.aufholen()
    ok("Aufholen nach Neustart: pausierter Player wird fortgesetzt, Merker weg", STATES["media_player.p_ohne"]["state"] == "playing" and "duck" not in einst_of(did_k), einst_of(did_k))
    STATES["media_player.p_ohne"]["state"] = "off"
    set_einst(did_k, {"duck": {"am": time.time(), "sp": {"media_player.p_ohne": {"art": "pause", "name": "x", "am": time.time()}}}})
    raum_medien.aufholen()
    ok("Aufholen: Player nicht mehr 'paused' -> nicht fortgesetzt", STATES["media_player.p_ohne"]["state"] == "off" and "duck" not in einst_of(did_k))
    set_einst(did_k, {"duck": {"am": time.time(), "sp": {"lock.haustuer": {"art": "pegel", "alt": 1.0, "gesetzt": 0.0, "name": "x", "am": time.time()}, "media_player.k_laut": "kaputt"}}})
    n1 = len(CALLS)
    raum_medien.aufholen()
    ok("Aufholen: manipulierter Merker (Schloss, kaputter Eintrag) ruft nichts auf und wird geloescht", not services(n1) and "duck" not in einst_of(did_k), einst_of(did_k))

    # --- Entkoppeln/Sperren: gedaempfter Player geht sofort zurueck (Hook raum.on_forget, hier im Prozess der Reihe) ---
    STATES["media_player.k_laut"]["attributes"]["volume_level"] = 0.6
    dev_k = {"id": did_k, "uid": A, "name": "Kueche zwei", "raum": "Küche", "einstellungen": einst_of(did_k), "kann": frozenset()}
    raum_medien.melden(dev_k, True)
    warte(lambda: abs(vol("media_player.k_laut") - 0.18) < 0.001)
    raum_medien.vergessen(A, did_k, "gesperrt")
    ok("Display gesperrt/entkoppelt: gedaempfter Player geht zurueck", warte(lambda: abs(vol("media_player.k_laut") - 0.6) < 0.001), vol("media_player.k_laut"))
    raum_medien.vergessen(A, did_k, "freigaben")
    ok("Freigaben gespeichert: kein Zurueckstellen noetig (kein Merker)", "duck" not in (einst_of(did_k) or {}))

    # --- Datenschutz ---
    toks = (TOK_ADMIN, TOK_USER)
    sicher = [a for a in RAUM_ANTWORTEN if a]
    ok(f"Antworten an Displays ({len(sicher)}): kein Token, keine HA-Adresse, kein Cover-Pfad",
       sicher and not any(U1 in a or any(t in a for t in toks) or "media_player_proxy" in a for a in sicher))
    f1.shutdown()


LESEN_WARTEN = float(os.environ.get("SAGA_RAUM_MEDIEN_LESEN_S") or 4.0) + 0.3                                      # LESEN_S der Zwischenspeicher + Reserve
DUCK_MAX = float(os.environ.get("SAGA_RAUM_DUCK_MAX_S") or 6)
DUCK_ZEIT_HA_TOT = 5.0
BASE_HOSTS = ""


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
    for u, n in ((A, "Raum Medien A"), (BB, "Raum Medien B")):
        auth.create_user(u, PW, n)
    time.sleep(5.6)
    try:
        run()
    finally:
        cleanup()
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))
        auth.save_setting("allowed_hosts", snap_hosts)
        auth.save_setting("allow_private_hosts", bool(snap_priv))


if __name__ == "__main__":
    socket.setdefaulttimeout(60)
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY-MEDIEN {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
