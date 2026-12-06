"""Raumdisplay: Bibliothek in der Player-Vollansicht (Bugs-DB 3192, saga/raum_bibliothek.py).

Prueft (HTTP gegen HK_TEST_BASE, dazu im Prozess dieselben Module gegen dieselbe Datenbank; HA- und Music-Assistant-Attrappe auf Loopback
im Testprozess). Die HA-Attrappe liefert browse_media/search_media/play_media wie HA 2026.11 (service_response[entity_id], Wurzel mit
7 Ordnern von Music Assistant und 7 media-source://-Apps, leere Ordner, Titel bei 500 gekappt), die MA-Attrappe /imageproxy.
- /zustand?kann=...,bibliothek: "bibliothek" nur auf Wunsch und nur beim eigenen Lautsprecher mit Music-Assistant-Spiegel; ein anderer
  Player (Apple TV) hat keine Bibliothek (404 raum_keine_bibliothek).
- Wurzel: nur die nicht leeren Ordner von Music Assistant, nie media-source://, Radio/Podcasts/Hoerbuecher nicht.
- Ordner, Drill-down Kuenstler -> Alben -> Titel, Titel gekappt (gekappt), Suche (Klassen, media-source weg), Antworten ohne entity_id,
  Token, HA-Adresse, HA-ids (library://...), Bildadressen.
- Abspielen (play/next) nur mit einer Kennung, die dieses Display in einer eigenen Antwort bekam: frei gewaehlte id/URL -> 400/403, Kennung
  eines anderen Displays (auch desselben Kontos) und eines anderen Kontos -> 403, abgelaufen -> 403; nie ein Dienstaufruf ohne Erlaubnis.
- Konten getrennt: Bert sieht nur seine Bibliothek, Annas Kennungen und Bilder gehen bei ihm nicht.
- Cover: nur vom Host der Music-Assistant-Adresse des Kontos, Pfad /imageproxy, ohne Weiterleitung, nur Bilder, mit Groessengrenze und
  Zwischenspeicher; fremder Host/Schema/Pfad -> kein Bild und KEIN Abruf; die Attrappe sieht nur /imageproxy-Pfade.
- Bremse (Lesen) und Fehlercodes.
Wegwerf-Konten rbb-*, raeumt auf, stellt allowed_hosts und raum wieder her."""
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
PW = "Raum-Bibliothek-123"
A, BB = "rbb-anna", "rbb-bert"
TOK_ADMIN = "bbtest-admin-" + secrets.token_hex(24)
TOK_USER = "bbtest-user-" + secrets.token_hex(24)
res = []
ANTWORTEN = []                                           # alle Antworten an Displays
EIGEN_BITS = 152077                                      # echte supported_features des Display-Players
MA_BITS = 7796287                                        # ... des MA-Spiegels (mit PLAY_MEDIA 512 und ENQUEUE 2097152)
OHNE_PLAY_BITS = 1 | 4 | 16 | 32 | 16384                 # Pause, Lautstaerke, Titel, Play - aber kein PLAY_MEDIA
# 1x1-PNG
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:500]}"), flush=True)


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
    hdr = {k.lower(): v for k, v in r.getheaders()}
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


# --- Attrappen ---------------------------------------------------------------------------------------------------------
STATES, CALLS = {}, []                                   # CALLS: (methode, pfad, tokenart, body)
MA_ABRUFE = []                                           # (pfad mit Abfrage, Host-Kopf) am Music-Assistant-Rechner
MODUS = {"tot": False}
JETZT = lambda: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())  # noqa: E731
IMG = {"port": 0}                                        # Port des Bild-Servers (anders als der Stream-Port der ma_url)
MA = {"port": 0}


def st(eid, state="on", **attr):
    return {"entity_id": eid, "state": state, "attributes": attr, "last_changed": "2026-12-06T10:00:00+00:00"}


def eigen(eid, name, did, state="idle", vol=0.17, **kw):
    return st(eid, state, friendly_name=name, saga_display=str(did), supported_features=EIGEN_BITS, volume_level=vol, is_volume_muted=False, **kw)


def spiegel(eid, name, queue, state="playing", vol=0.17, bits=MA_BITS, **kw):
    a = dict(friendly_name=name, supported_features=bits, mass_player_type="player", active_queue=queue, app_id="music_assistant",
             source="Music Assistant Queue", volume_level=vol, is_volume_muted=False, device_class="speaker",
             media_title="Threatened", media_artist="Die Band", media_album_name="Das Album", media_duration=200,
             media_position=50, media_position_updated_at=JETZT())
    a.update(kw)
    return st(eid, state, **a)


def setze(*liste):
    STATES.clear()
    for s in liste:
        STATES[s["entity_id"]] = s


def bild(i):
    return f"http://127.0.0.1:{IMG['port']}/imageproxy?path={i}&size=300"


def kind(cid, titel, klasse, play=True, expand=False, thumb=None, typ="music", **extra):
    return dict({"title": titel, "media_class": klasse, "media_content_type": typ, "media_content_id": cid, "can_play": play,
                 "can_expand": expand, "thumbnail": thumb}, **extra)


def ordner(n, titel):
    return kind(n, titel, "directory", play=False, expand=True, typ="music_assistant")


WURZEL = [ordner("artists", "Artists"), ordner("albums", "Albums"), ordner("tracks", "Tracks"), ordner("playlists", "Playlists"),
          ordner("radio", "Radio"), ordner("podcasts", "Podcasts"), ordner("audiobooks", "Audiobooks")] \
    + [kind(f"media-source://{n}", n, "app", play=False, expand=True, typ="app") for n in
       ("camera", "tts", "image", "dlna_dms", "radio_browser", "local_media", "upload")]


def daten_anna():
    """Annas Bibliothek (Token admin). Alben: Cover ok, fremder Host, fremdes Schema, fremder Pfad, Weiterleitung, HTML, SVG, gross, Typ."""
    f = IMG["port"]
    alben = [
        kind("library://album/a1", "Album Eins", "album", expand=True, thumb=bild("a1")),
        kind("library://album/a2", "Album Fremdhost", "album", expand=True, thumb=f"http://localhost:{f}/imageproxy?path=a2"),
        kind("library://album/a3", "Album Anderer Host", "album", expand=True, thumb=f"http://127.0.0.2:{f}/imageproxy?path=a3"),
        kind("library://album/a4", "Album Https", "album", expand=True, thumb=f"https://127.0.0.1:{f}/imageproxy?path=a4"),
        kind("library://album/a5", "Album Pfad", "album", expand=True, thumb=f"http://127.0.0.1:{f}/secret?path=a5"),
        kind("library://album/a6", "Album Pfadpraefix", "album", expand=True, thumb=f"http://127.0.0.1:{f}/imageproxyevil?path=a6"),
        kind("library://album/a7", "Album Zugang", "album", expand=True, thumb=f"http://user@127.0.0.1:{f}/imageproxy?path=a7"),
        kind("library://album/a8", "Album Weiterleitung", "album", expand=True, thumb=f"http://127.0.0.1:{f}/imageproxy?redir=1"),
        kind("library://album/a9", "Album Html", "album", expand=True, thumb=f"http://127.0.0.1:{f}/imageproxy?html=1"),
        kind("library://album/a10", "Album Svg", "album", expand=True, thumb=f"http://127.0.0.1:{f}/imageproxy?svg=1"),
        kind("library://album/a11", "Album Gross", "album", expand=True, thumb=f"http://127.0.0.1:{f}/imageproxy?big=1"),
        kind("library://album/a12", "Album Text", "album", expand=True, thumb=f"http://127.0.0.1:{f}/imageproxy?ct=1"),
        kind("library://album/a13", "Album Ohne Bild", "album", expand=True),
        kind("media-source://image/x", "Soll weg", "album", expand=True),                   # media-source auch mit Musik-Klasse nie
        kind("library://album/a14", "Nichts Moeglich", "album", play=False, expand=False),   # weder spielen noch aufklappen
    ]
    tracks = [kind(f"library://track/t{i}", f"Titel {i:03d}", "track", thumb=bild("a1") if i == 0 else None) for i in range(500)]
    return {
        "playlists": [kind("library://playlist/p1", "Metal am Abend", "playlist", expand=True, thumb=bild("p1")),
                      kind("library://playlist/p2", "Zum Kochen", "playlist", expand=True)],
        "albums": alben,
        "artists": [kind("library://artist/r1", "Die Band", "artist", expand=True, thumb=bild("r1")),
                    kind("library://artist/r2", "Andere Band", "artist", expand=True)],
        "tracks": tracks, "radio": [], "podcasts": [], "audiobooks": [],
        "library://album/a1": [kind("library://track/a1t1", "Eins Lied", "track"), kind("library://track/a1t2", "Eins Zwei", "track")],
        "library://artist/r1": [kind("library://album/a1", "Album Eins", "album", expand=True, thumb=bild("a1")),
                                kind("library://album/b1", "Band Album Zwei", "album", expand=True)],
        "library://playlist/p1": [kind("library://track/p1t1", "Playlist Lied", "track")],
        "search": [kind("library://artist/r1", "Die Band", "artist", expand=True),
                   kind("library://album/a1", "Album Eins", "album", expand=True, thumb=bild("a1")),
                   kind("opensubsonic://track/s1", "Suchtreffer Titel", "track"),
                   kind("media-source://tts/x", "Sprachausgabe", "track"),
                   kind("library://radio/r1", "Ein Radiosender", "radio")],
    }


def daten_bert():
    return {"playlists": [kind("library://playlist/bert1", "Berts Geheimliste", "playlist", expand=True)],
            "albums": [kind("library://album/bert1", "Berts Album", "album", expand=True)],
            "artists": [], "tracks": [kind("library://track/bert1", "Berts Lied", "track")], "radio": [], "podcasts": [], "audiobooks": [],
            "library://playlist/bert1": [kind("library://track/bert2", "Berts Zweites", "track")],
            "search": [kind("library://track/bert1", "Berts Lied", "track")]}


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
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        auth_h = self.headers.get("Authorization") or ""
        art = {"Bearer " + TOK_ADMIN: "admin", "Bearer " + TOK_USER: "user"}.get(auth_h, "fremd")
        CALLS.append((m, self.path, art, body.decode("utf-8", "replace")))
        if MODUS["tot"]:
            return self._send(500, {"message": "kaputt"})
        if art == "fremd":
            return self._send(401, {"message": "401: Unauthorized"})
        p = self.path
        if m == "GET" and p == "/api/":
            return self._send(200, {"message": "API running."})
        if m == "GET" and p == "/api/config":
            return self._send(200, {"version": "2026.11.3", "latitude": 52.0, "location_name": "Test"})
        if m == "POST" and p == "/api/template":
            if art != "admin":
                return self._send(401, {"message": "401: Unauthorized"})
            return self._send(200, b"{}", "text/plain")
        if m == "GET" and p == "/api/states":
            return self._send(200, list(STATES.values()))
        if m == "GET" and p.startswith("/api/states/"):
            s = STATES.get(p[len("/api/states/"):])
            return self._send(200, s) if s else self._send(404, {"message": "Entity not found."})
        if m == "POST" and p.startswith("/api/services/media_player/"):
            dienst = p.split("?")[0].rsplit("/", 1)[1]
            b = json.loads(body or b"{}")
            eid = b.get("entity_id")
            daten = daten_anna() if art == "admin" else daten_bert()
            if dienst == "browse_media":
                cid = b.get("media_content_id")
                if cid is None:
                    kinder, titel = WURZEL, "Medien"
                else:
                    kinder, titel = daten.get(cid), cid
                if kinder is None:
                    return self._send(400, {"message": "unbekannte id"})
                return self._send(200, {"changed_states": [], "service_response": {eid: {
                    "title": titel, "media_class": "directory", "media_content_id": cid or "", "media_content_type": b.get("media_content_type", ""),
                    "can_play": False, "can_expand": True, "children": kinder}}})
            if dienst == "search_media":
                return self._send(200, {"changed_states": [], "service_response": {eid: {"result": daten["search"]}}})
            if dienst == "play_media":
                return self._send(200, [])
            return self._send(200, [])
        return self._send(404, {"message": "Not found"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


class MaFake(http.server.BaseHTTPRequestHandler):
    """Music-Assistant-Rechner: /imageproxy (Bilder und Fallen), alles andere wird mitgeschrieben."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        MA_ABRUFE.append((self.path, self.headers.get("Host"), self.headers.get("Authorization")))
        p = self.path

        def senden(c, b, ct, extra=None):
            try:
                self.send_response(c)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(b)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(b)
            except (BrokenPipeError, ConnectionResetError):
                pass
        if p.startswith("/imageproxy?redir=1"):
            return senden(302, b"", "text/plain", {"Location": "/secret"})
        if p.startswith("/imageproxy?html=1"):
            return senden(200, b"<html><script>alert(1)</script></html>", "text/html")
        if p.startswith("/imageproxy?svg=1"):
            return senden(200, b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "image/svg+xml")
        if p.startswith("/imageproxy?big=1"):
            return senden(200, PNG + b"\0" * (2 * 1024 * 1024), "image/png")
        if p.startswith("/imageproxy?ct=1"):
            return senden(200, PNG, "text/plain")
        if p.startswith("/imageproxy?"):
            return senden(200, PNG, "image/png")
        if p.startswith("/secret"):
            return senden(200, PNG, "image/png")
        return senden(404, b"nein", "text/plain")


def start(handler):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def services(since=0, dienst=None):
    out = [c for c in CALLS[since:] if c[0] == "POST" and c[1].startswith("/api/services/")]
    return [c for c in out if dienst is None or c[1].split("?")[0].endswith("/" + dienst)]


# --- Hilfen ------------------------------------------------------------------------------------------------------------
def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rbb-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rbb-%'")


BASE_HOSTS = ""


def hosts(extra):
    auth.save_setting("allowed_hosts", ", ".join([h for h in (BASE_HOSTS, extra) if h]))
    time.sleep(5.6)


def frisch():
    from saga import raum_ha, raum_medien
    time.sleep(1.3)
    raum_ha.eigen_vergessen()
    with raum_medien._lock:
        raum_medien._werte.clear()
        raum_medien._pause.clear()
    try:
        from saga import raum_bibliothek
    except ImportError:                                       # Stand ohne die Bibliothek (Gegenprobe): die Pruefungen sollen rot werden, nicht abbrechen
        return
    with raum_bibliothek._lock:
        raum_bibliothek._wurzel.clear()


def bib(mid="saga-eigen"):
    return f"/api/raum/v1/medien/{mid}/bibliothek"


def zustand(tok, kann="ha,medien,bibliothek"):
    s, d, _ = call("GET", f"/api/raum/v1/zustand?kann={kann}", tok)
    return s, d.get("medien") or []


def tabs(tok, mid="saga-eigen"):
    s, d, _ = call("GET", bib(mid), tok)
    return s, d


def liste(tok, k, mid="saga-eigen"):
    return call("GET", f"{bib(mid)}?k={k}", tok)[:2]


def ordner_k(tok, name, mid="saga-eigen"):
    s, d = tabs(tok, mid)
    return next((o["k"] for o in d.get("ordner", []) if o["art"] == name), None)


def eintrag(d, titel):
    return next((e for e in d.get("eintraege", []) if e["titel"] == titel), None)


# --- Ablauf ------------------------------------------------------------------------------------------------------------
def run():
    from saga import raum
    ha = start(Fake)
    ma = start(MaFake)
    img = start(MaFake)
    IMG["port"], MA["port"] = img.server_port, ma.server_port
    U1 = f"http://127.0.0.1:{ha.server_port}"
    MAURL = f"http://127.0.0.1:{ma.server_port}"
    hosts(f"127.0.0.1:{ha.server_port}, 127.0.0.1:{ma.server_port}")
    s, d, _ = call("PUT", "/api/settings/ha", A, {"url": U1, "token": TOK_ADMIN, "ma_url": MAURL})
    ok("HA-Anbindung Anna mit Music-Assistant-Adresse", s == 200 and d.get("eingerichtet") is True and d.get("ma_url") == MAURL, (s, d))
    s, d, _ = call("PUT", "/api/settings/ha", BB, {"url": U1, "token": TOK_USER, "ma_url": MAURL})
    ok("HA-Anbindung Bert (Benutzer-Token)", s == 200 and d.get("eingerichtet") is True, (s, d))

    ANTWORTEN.clear()                                    # die Antworten der Einstellungen nennen die Adressen (gehoeren dem Besitzer)
    did, dtok = raum.anlegen(A, "Kueche", "Küche")
    did_w, dtok_w = raum.anlegen(A, "Wohnzimmer", "Wohnzimmer")
    did_b, dtok_b = raum.anlegen(BB, "Kueche Bert", "Küche")
    K, KU = "media_player.kueche", "media_player.kuche"
    KB, KUB = "media_player.kueche_bert", "media_player.kuche_bert"
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K), eigen(KB, "Küche Bert", did_b), spiegel(KUB, "Küche Bert", KB),
          st("media_player.apple_tv", "playing", friendly_name="Apple TV", supported_features=MA_BITS, media_title="Film"),
          eigen("media_player.wohn", "Wohnzimmer", did_w), spiegel("media_player.wohn_ma", "Wohnzimmer", "media_player.wohn"))
    # Apple TV als Anzeige freigeben (kein eigener Lautsprecher, kein MA)
    from db import connect as _c
    with _c() as c, c:
        e = {"ha_anzeigen": [{"id": "atv1", "name": "Apple TV", "entity_id": "media_player.apple_tv"}]}
        c.execute("UPDATE raum_device SET einstellungen=? WHERE id=?", (json.dumps(e), did))
    frisch()

    # --- Zustand ------------------------------------------------------------------------------------------------------------
    s, m = zustand(dtok)
    eig = next((x for x in m if x["id"] == "saga-eigen"), {})
    atv = next((x for x in m if x["id"] == "atv1"), {})
    ok("/zustand mit kann=bibliothek: eigener Lautsprecher bibliothek=true, Apple TV false",
       s == 200 and eig.get("bibliothek") is True and atv.get("bibliothek") is False, (s, m))
    s, m = zustand(dtok, "ha,medien")
    ok("ohne bibliothek in kann: kein Feld (aelterer Stand der Antwort)", s == 200 and m and all("bibliothek" not in x for x in m), m)
    s, d = tabs(dtok, "atv1")
    ok("Player ohne Music Assistant (Apple TV): 404 raum_keine_bibliothek", s == 404 and code(d) == "raum_keine_bibliothek", (s, d))
    s, d = tabs(dtok, "gibt-es-nicht")
    ok("unbekannte Medien-id: 404 raum_nicht_gefunden", s == 404 and code(d) == "raum_nicht_gefunden", (s, d))
    s, d = tabs(dtok, "x" * 80)
    ok("Medien-id mit falscher Form: 404", s == 404, (s, d))
    s, d, _ = call("GET", bib(), None)
    ok("ohne Anmeldung: 401", s == 401, (s, d))
    s, d, _ = call("GET", bib(), A)
    ok("mit Sitzung des Besitzers statt Display-Token: abgelehnt", s in (401, 403), (s, d))

    # --- Wurzel -----------------------------------------------------------------------------------------------------------
    n0 = len(CALLS)
    s, d = tabs(dtok)
    arten = [o["art"] for o in d.get("ordner", [])]
    ok("Wurzel: nur Playlists, Alben, Kuenstler, Titel (Reihenfolge der Reiter)", s == 200 and arten == ["playlists", "albums", "artists", "tracks"], (s, d))
    ok("Wurzel: Radio, Podcasts, Hoerbuecher (leer) und alle media-source-Apps fehlen",
       not any(x in json.dumps(d) for x in ("radio", "podcasts", "audiobooks", "media-source", "camera", "tts")), d)
    ok("Wurzel: Ordner mit k (16 Hex) und deutschem Titel", all(len(o["k"]) == 16 and o["titel"] for o in d.get("ordner", [])) and d["ordner"][1]["titel"] == "Alben", d)
    sv = [json.loads(c[3]) for c in services(n0, "browse_media")]
    ok("Wurzel: browse_media an den SPIEGEL (nie an den Display-Player), mit dem Token des Kontos",
       sv and all(b["entity_id"] == KU for b in sv) and all(c[2] == "admin" for c in services(n0, "browse_media")), sv)
    n1 = len(CALLS)
    s2, d2 = tabs(dtok)
    ok("Wurzel kurz zwischengespeichert: zweiter Abruf ohne HA", s2 == 200 and d2 == d and not services(n1), (s2, len(services(n1))))

    # --- Ordner ------------------------------------------------------------------------------------------------------------
    kalben = ordner_k(dtok, "albums")
    s, d = liste(dtok, kalben)
    ok("Alben: Eintraege mit Titel, art, spielbar, oeffnen, bild", s == 200 and d.get("titel") == "Alben" and
       all(set(e) == {"k", "titel", "unter", "art", "spielbar", "oeffnen", "bild"} for e in d["eintraege"]), (s, d))
    titel = [e["titel"] for e in d.get("eintraege", [])]
    ok("Alben: media-source-Eintrag und Eintrag ohne spielen/aufklappen fehlen", "Soll weg" not in titel and "Nichts Moeglich" not in titel and len(titel) == 13, titel)
    ok("Alben: Album Eins ist spielbar und aufklappbar, mit Bild", (eintrag(d, "Album Eins") or {}).get("spielbar") is True
       and eintrag(d, "Album Eins")["oeffnen"] is True and eintrag(d, "Album Eins")["art"] == "album" and eintrag(d, "Album Eins")["bild"] is True, d)
    ok("Alben: ohne Bild -> bild false", eintrag(d, "Album Ohne Bild")["bild"] is False, d)
    fremd = ["Album Fremdhost", "Album Anderer Host", "Album Https", "Album Pfad", "Album Pfadpraefix", "Album Zugang"]
    ok("Alben: Bilder fremder Hosts/Schemas/Pfade/Zugaenge gelten gar nicht erst als Bild", all(eintrag(d, t_)["bild"] is False for t_ in fremd),
       [(t_, eintrag(d, t_)) for t_ in fremd])
    ok("Antwort ohne Adressen, HA-ids und Entitaeten", not any(x in json.dumps(d) for x in ("library://", "127.0.0.1", "imageproxy", "media_player.", "http")), d)
    s, d3 = liste(dtok, ordner_k(dtok, "tracks"))
    ok("Titel: bei 500 gekappt -> gekappt=true, hoechstens 500", s == 200 and d3.get("gekappt") is True and len(d3["eintraege"]) == 500, (s, len(d3.get("eintraege", []))))
    ok("Titel: Antwort nicht gross (unter 120 KB)", len(json.dumps(d3)) < 120 * 1024, len(json.dumps(d3)))
    s, d4 = liste(dtok, ordner_k(dtok, "playlists"))
    ok("Playlists: nicht gekappt, 2 Eintraege", s == 200 and d4.get("gekappt") is False and len(d4["eintraege"]) == 2, d4)

    # --- Drill-down ---------------------------------------------------------------------------------------------------------
    s, d5 = liste(dtok, ordner_k(dtok, "artists"))
    band = eintrag(d5, "Die Band")
    ok("Kuenstler: Eintrag aufklappbar", s == 200 and band and band["art"] == "artist" and band["oeffnen"] is True, d5)
    s, d6 = liste(dtok, band["k"])
    ok("Kuenstler -> Alben (aufklappen)", s == 200 and [e["titel"] for e in d6["eintraege"]] == ["Album Eins", "Band Album Zwei"] and d6["titel"] == "Die Band", (s, d6))
    s, d7 = liste(dtok, eintrag(d6, "Album Eins")["k"])
    ok("Album -> Titel", s == 200 and [e["titel"] for e in d7["eintraege"]] == ["Eins Lied", "Eins Zwei"] and d7["eintraege"][0]["art"] == "track"
       and d7["eintraege"][0]["oeffnen"] is False, d7)
    s, d8 = liste(dtok, d7["eintraege"][0]["k"])
    ok("Titel aufklappen: 400 (nicht aufklappbar)", s == 400 and code(d8) == "raum_anfrage", (s, d8))
    n_a = len(CALLS)
    s, d9 = liste(dtok, "library://album/a1")
    ok("HA-id statt Kennung: 400, kein HA-Aufruf", s == 400 and len(CALLS) == n_a, (s, d9))
    s, d9 = liste(dtok, "0123456789abcdef")
    ok("richtig geformte, nie ausgelieferte Kennung: 403 raum_bibliothek_unbekannt", s == 403 and code(d9) == "raum_bibliothek_unbekannt", (s, d9))

    # --- Suche --------------------------------------------------------------------------------------------------------------
    n2 = len(CALLS)
    s, d = call("GET", bib() + "/suche?q=Die%20Band", dtok)[:2]
    sv = [json.loads(c[3]) for c in services(n2, "search_media")]
    ok("Suche: HA search_media mit Text und Klassen artist/album/track/playlist, am Spiegel",
       s == 200 and len(sv) == 1 and sv[0]["entity_id"] == KU and sv[0]["search_query"] == "Die Band"
       and sorted(sv[0]["media_filter_classes"]) == ["album", "artist", "playlist", "track"], (s, sv))
    ok("Suche: Treffer gemischt, media-source und Radio fehlen", [e["art"] for e in d.get("eintraege", [])] == ["artist", "album", "track"]
       and "Sprachausgabe" not in json.dumps(d) and "Radiosender" not in json.dumps(d), d)
    ok("Suche: Treffer aus Subsonic (ausserhalb der Bibliothek) sind spielbar", eintrag(d, "Suchtreffer Titel")["spielbar"] is True, d)
    for q in ("", "a", "x" * 81, "%00"):
        s, dd, _ = call("GET", bib() + "/suche?q=" + q, dtok)
        ok(f"Suche mit ungueltigem Text ({q[:6]!r}): 400 raum_anfrage", s == 400 and code(dd) == "raum_anfrage", (s, dd))

    # --- Abspielen ----------------------------------------------------------------------------------------------------------
    s, dA = liste(dtok, kalben)
    k1 = eintrag(dA, "Album Eins")["k"]
    n3 = len(CALLS)
    s, d, _ = call("POST", bib() + "/spielen", dtok, {"k": k1, "enqueue": "play"})
    sv = services(n3, "play_media")
    b = json.loads(sv[0][3]) if sv else {}
    ok("Album spielen: play_media am Spiegel mit der id von HA, enqueue play, Token des Kontos",
       s == 200 and d.get("ok") is True and len(sv) == 1 and b.get("entity_id") == KU and b.get("enqueue") == "play"
       and b.get("media") == {"media_content_id": "library://album/a1", "media_content_type": "music"} and sv[0][2] == "admin", (s, d, sv))
    s, dT = liste(dtok, k1)
    kt = dT["eintraege"][0]["k"]
    n4 = len(CALLS)
    s, d, _ = call("POST", bib() + "/spielen", dtok, {"k": kt, "enqueue": "next"})
    sv = services(n4, "play_media")
    b = json.loads(sv[0][3]) if sv else {}
    ok("Titel als Naechstes: play_media mit enqueue next", s == 200 and len(sv) == 1 and b.get("enqueue") == "next"
       and b["media"]["media_content_id"] == "library://track/a1t1", (s, d, sv))
    for n_, body_ in (("enqueue replace", {"k": k1, "enqueue": "replace"}), ("enqueue fehlt", {"k": k1}), ("enqueue add", {"k": k1, "enqueue": "add"}),
                      ("k fehlt", {"enqueue": "play"}), ("k = HA-id", {"k": "library://album/a1", "enqueue": "play"}),
                      ("k = URL", {"k": "http://boese.example/x.mp3", "enqueue": "play"}), ("k Zahl", {"k": 5, "enqueue": "play"}),
                      ("media frei", {"k": k1, "enqueue": "play", "media_content_id": "library://album/zzz"})):
        n5 = len(CALLS)
        s, d, _ = call("POST", bib() + "/spielen", dtok, body_)
        # das letzte ist ein ueberzaehliges Feld: es wird ignoriert (spielt k1), aber nie die frei gewaehlte id
        if n_ == "media frei":
            sv = services(n5, "play_media")
            ok("zusaetzliche Felder (media_content_id) werden nie an HA gegeben", s == 200 and sv and json.loads(sv[0][3])["media"]["media_content_id"] == "library://album/a1", (s, sv))
        else:
            ok(f"Abspielen abgelehnt ({n_}): 400, kein play_media", s == 400 and code(d) == "raum_anfrage" and not services(n5, "play_media"), (s, d))
    n5 = len(CALLS)
    s, d, _ = call("POST", bib() + "/spielen", dtok, {"k": "0123456789abcdef", "enqueue": "play"})
    ok("unbekannte Kennung: 403 raum_bibliothek_unbekannt, kein play_media", s == 403 and code(d) == "raum_bibliothek_unbekannt" and not services(n5, "play_media"), (s, d))
    kk = ordner_k(dtok, "albums")
    s, d, _ = call("POST", bib() + "/spielen", dtok, {"k": kk, "enqueue": "play"})
    ok("Ordner (nicht spielbar) spielen: 400, kein play_media", s == 400 and not services(n5, "play_media"), (s, d))
    s, d, _ = call("POST", bib() + "/spielen", dtok, None, raw_ok=False)
    ok("Abspielen ohne Inhalt: 400", s == 400, (s, d))

    # --- Konto- und Display-Trennung ----------------------------------------------------------------------------------
    s, dB = tabs(dtok_b)
    ok("Bert: nur seine Ordner (Playlists, Alben, Titel; Kuenstler leer)", s == 200 and [o["art"] for o in dB.get("ordner", [])] == ["playlists", "albums", "tracks"], (s, dB))
    s, dBP = liste(dtok_b, ordner_k(dtok_b, "playlists"))
    ok("Bert sieht nur Berts Playlist", s == 200 and [e["titel"] for e in dBP["eintraege"]] == ["Berts Geheimliste"] and "Metal" not in json.dumps(dBP), dBP)
    ok("Annas Titel kommen bei Bert nie vor", "Album Eins" not in json.dumps(dBP) + json.dumps(dB), dB)
    n6 = len(CALLS)
    s, d = liste(dtok_b, k1)
    ok("Annas Kennung (Album) bei Bert: 403", s == 403 and code(d) == "raum_bibliothek_unbekannt", (s, d))
    s, d, _ = call("POST", bib() + "/spielen", dtok_b, {"k": k1, "enqueue": "play"})
    ok("Annas Kennung zum Abspielen bei Bert: 403, kein play_media", s == 403 and not services(n6, "play_media"), (s, d))
    s, d, _ = call("GET", bib() + "/bild?k=" + k1, dtok_b, raw_ok=False)
    ok("Annas Kennung fuers Bild bei Bert: 403", s == 403, (s, d))
    s, d, _ = call("GET", bib() + "/suche?q=Die%20Band", dtok_b)
    ok("Suche bei Bert liefert nur Berts Treffer", s == 200 and [e["titel"] for e in d["eintraege"]] == ["Berts Lied"], d)
    s, dW = tabs(dtok_w)
    ok("Anderes Display DESSELBEN Kontos hat eine eigene Bibliothek-Sitzung", s == 200 and dW.get("ordner"), (s, dW))
    s, d = liste(dtok_w, k1)
    ok("Anderes Display DESSELBEN Kontos: Kennung des ersten Displays 403 (jedes Display hat seine eigene Erlaubnisliste)",
       s == 403 and code(d) == "raum_bibliothek_unbekannt", (s, d))
    s, d, _ = call("POST", bib() + "/spielen", dtok_w, {"k": k1, "enqueue": "play"})
    ok("... auch zum Abspielen", s == 403, (s, d))
    s, d = liste(dtok, "x")
    ok("Kennung falscher Form: 400", s == 400, (s, d))
    # Annas Bibliothek gehoert nur zu Annas Spiegel: Bert hat KEINEN Zugriff auf mid eines fremden Players
    s, d = tabs(dtok_b, "atv1")
    ok("Bert kennt die Medien-id von Annas Apple TV nicht: 404", s == 404, (s, d))

    # --- Cover --------------------------------------------------------------------------------------------------------------
    MA_ABRUFE.clear()
    s, dA = liste(dtok, kalben)
    s, raw, hdr = call("GET", bib() + "/bild?k=" + eintrag(dA, "Album Eins")["k"], dtok, raw_ok=True)
    ok("Cover: PNG ueber Saga, nosniff, sandbox, private Zwischenspeicherung", s == 200 and raw == PNG and hdr.get("content-type") == "image/png"
       and hdr.get("x-content-type-options") == "nosniff" and "sandbox" in hdr.get("content-security-policy", "") and "private" in hdr.get("cache-control", ""), (s, hdr))
    ok("Cover: Abruf am MA-Rechner nur /imageproxy, ohne Token (Authorization)", len(MA_ABRUFE) == 1 and MA_ABRUFE[0][0].startswith("/imageproxy?") and MA_ABRUFE[0][2] is None, MA_ABRUFE)
    s, raw, hdr = call("GET", bib() + "/bild?k=" + eintrag(dA, "Album Eins")["k"], dtok, raw_ok=True)
    ok("Cover: zweiter Abruf aus dem Zwischenspeicher (kein neuer Abruf am MA-Rechner)", s == 200 and len(MA_ABRUFE) == 1, (s, MA_ABRUFE))
    ok("Cover: die Bildadresse (Port des Bild-Servers) liegt nicht im Stream-Port der ma_url - trotzdem geholt", IMG["port"] != MA["port"])
    for t_ in fremd + ["Album Ohne Bild"]:
        n7 = len(MA_ABRUFE)
        s, d, _ = call("GET", bib() + "/bild?k=" + eintrag(dA, t_)["k"], dtok)
        ok(f"Cover '{t_}': 404 raum_kein_cover, kein Abruf", s == 404 and code(d) == "raum_kein_cover" and len(MA_ABRUFE) == n7, (s, d, MA_ABRUFE[n7:]))
    for t_ in ("Album Weiterleitung", "Album Html", "Album Svg", "Album Gross", "Album Text"):
        s, d, _ = call("GET", bib() + "/bild?k=" + eintrag(dA, t_)["k"], dtok)
        ok(f"Cover '{t_}' (Weiterleitung, HTML, SVG, zu gross, kein image/*): 404 raum_kein_cover", s == 404 and code(d) == "raum_kein_cover", (s, d))
    ok("MA-Rechner sah nie etwas ausser /imageproxy (kein /secret nach Weiterleitung, kein /imageproxyevil)",
       MA_ABRUFE and all(p_.startswith("/imageproxy?") for p_, _, _ in MA_ABRUFE), MA_ABRUFE)
    ok("MA-Rechner sah nie ein Token", all(a is None for _, _, a in MA_ABRUFE))
    s, d, _ = call("GET", bib() + "/bild?k=0123456789abcdef", dtok)
    ok("Bild mit unbekannter Kennung: 403", s == 403, (s, d))
    s, d, _ = call("GET", bib() + "/bild", dtok)
    ok("Bild ohne Kennung: 400", s == 400, (s, d))

    # --- Cover ohne ma_url --------------------------------------------------------------------------------------------------
    s, d, _ = call("PUT", "/api/settings/ha", BB, {"ma_url": ""})
    ANTWORTEN.pop()
    s, dBA = liste(dtok_b, ordner_k(dtok_b, "albums"))
    ok("Ohne Music-Assistant-Adresse im Konto: kein Bild (bild false) - Bert hat keine ma_url mehr", s == 200 and all(e["bild"] is False for e in dBA["eintraege"]), dBA)

    # --- Ablauf der Erlaubnis ------------------------------------------------------------------------------------------------
    s, dA = liste(dtok, kalben)
    kx = eintrag(dA, "Album Eins")["k"]
    time.sleep(13)
    n8 = len(CALLS)
    s, d, _ = call("POST", bib() + "/spielen", dtok, {"k": kx, "enqueue": "play"})
    ok("abgelaufene Erlaubnis (Testhaken 12 s): 403, kein play_media", s == 403 and code(d) == "raum_bibliothek_unbekannt" and not services(n8, "play_media"), (s, d))
    s, d = liste(dtok, kx)
    ok("abgelaufene Erlaubnis: auch Aufklappen 403", s == 403, (s, d))
    # neu laden holt neue Kennungen
    frisch()
    s, dA = liste(dtok, ordner_k(dtok, "albums"))
    s, d, _ = call("POST", bib() + "/spielen", dtok, {"k": eintrag(dA, "Album Eins")["k"], "enqueue": "play"})
    ok("nach dem Neuladen der Liste geht es wieder", s == 200, (s, d))

    # --- Player ohne PLAY_MEDIA, HA tot, Entkoppeln ---------------------------------------------------------------------------
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, bits=OHNE_PLAY_BITS), eigen(KB, "Küche Bert", did_b), spiegel(KUB, "Küche Bert", KB))
    frisch()
    s, dA = liste(dtok, ordner_k(dtok, "albums"))
    n9 = len(CALLS)
    s, d, _ = call("POST", bib() + "/spielen", dtok, {"k": eintrag(dA, "Album Eins")["k"], "enqueue": "play"})
    ok("Player kann kein play_media (supported_features): 409 raum_medien_nicht_unterstuetzt, kein Aufruf", s == 409 and code(d) == "raum_medien_nicht_unterstuetzt" and not services(n9, "play_media"), (s, d))
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K), eigen(KB, "Küche Bert", did_b), spiegel(KUB, "Küche Bert", KB))
    frisch()
    MODUS["tot"] = True
    try:
        frisch()
        s, d = tabs(dtok)
        ok("HA antwortet mit Fehler: 502 raum_ha_fehler mit ehrlichem Satz", s == 502 and code(d) == "raum_ha_fehler" and d.get("error"), (s, d))
    finally:
        MODUS["tot"] = False
    frisch()
    s, d = tabs(dtok)
    ok("HA wieder da: Wurzel geht wieder", s == 200 and d.get("ordner"), (s, d))
    ok("Kein Antworttext enthaelt Token, entity_id, HA-Adresse oder HA-ids", not any(x in "\n".join(ANTWORTEN) for x in
       (TOK_ADMIN, TOK_USER, U1, "media_player.", "library://", "opensubsonic://", MAURL, "imageproxy")),
       [x for x in (TOK_ADMIN, TOK_USER, U1, "media_player.", "library://", "opensubsonic://", MAURL, "imageproxy") if x in "\n".join(ANTWORTEN)])

    # --- Bremse ---------------------------------------------------------------------------------------------------------------
    kp = ordner_k(dtok, "playlists")
    codes = [liste(dtok, kp)[0] for _ in range(100)]
    ok("Bremse: nach 90 Abrufen je Minute 429 raum_zu_viele (mit Retry-After)", 429 in codes and codes[:50] == [200] * 50, (codes.count(200), codes.count(429)))
    s, d, hdr = call("GET", f"{bib()}?k={kp}", dtok, raw_ok=True)
    ok("Bremse: Retry-After gesetzt", s == 429 and hdr.get("retry-after"), (s, hdr))

    # --- Entkoppeln raeumt auf --------------------------------------------------------------------------------------------------
    s, d, _ = call("POST", "/api/raum/v1/entkoppeln", dtok_w, {})
    ok("Entkoppeln eines Displays (Hook laeuft)", s == 200, (s, d))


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
    for u, n in ((A, "Raum Bibliothek A"), (BB, "Raum Bibliothek B")):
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
    print(f"\nRAUMDISPLAY-BIBLIOTHEK {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
