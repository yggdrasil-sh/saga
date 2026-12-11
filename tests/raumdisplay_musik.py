"""Raumdisplay: "Spiel ..." ueber Home Assistant und Music Assistant (Bugs-DB 3051 Schritt 2, saga/raum_musik.py).

Prueft (HTTP gegen HK_TEST_BASE, dazu im Prozess dieselben Module gegen dieselbe Datenbank; HA-Attrappe mit Music-Assistant-Antworten
im echten Format auf Loopback im Testprozess; alle Namen erfunden):
- Erkennen: "Spiel X", "Spiel das Album X von Y", "Spiel die Playlist X", "Spiel (eine Folge von) X", mit "im <Raum>"/"auf <Player>" (de/en/es);
  Kollisionen mit weiter/naechstes Lied/Timer/Theme/Licht, vage Bitten gehen an die KI.
- Suche: Deduplizieren (library:// vor opensubsonic--...://), Rangfolge (Name genau vor Teiltreffer, genannte Art), kein Treffer -> nichts spielen.
- Hoerspiel-Folgen: Erkennung aus echten Namen (Schwelle 3 Alben/60 %, "1989"/"21" bleibt Musik), natuerliche Zahlenfolge, zufaellige Folge N
  plus N+1... angehaengt (enqueue add), shuffle_set nur bei SHUFFLE_SET, anhaengen nur bei MEDIA_ENQUEUE, Musik-Kuenstler ganz normal.
- Ziel-Player: nur freigegebene Music-Assistant-Player mit PLAY_MEDIA; ausdruecklich genannt (auch ohne Bereich) erlaubt, nicht freigegeben
  verboten, ohne Ort der im Raum (HA-Bereich), sonst Rueckfrage; kein MA-Player, nicht erreichbar, kein Admin-Token.
- Werkzeug "spielen" der KI, Absicherung von SagaHa (nur search/get_library lesend, play_media nur mit URI), Trockenlauf (nie schreibend).
Wegwerf-Konten rmu-*, raeumt auf, stellt allowed_hosts und raum wieder her."""
import base64
import http.client
import http.server
import json
import os
import random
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
PW = "Raum-Musik-123"
A, BB = "rmu-anna", "rmu-bert"
TOK_ADMIN = "mutest-admin-" + secrets.token_hex(24)
TOK_USER = "mutest-user-" + secrets.token_hex(24)
res = []
ANTWORTEN = []
PAUSE_, VOL_SET, PREV, NEXT, PLAY_MEDIA, STEP, PLAY, SHUFFLE, ENQUEUE = 1, 4, 16, 32, 512, 1024, 16384, 32768, 2097152
MA_BITS = PAUSE_ | VOL_SET | PREV | NEXT | PLAY_MEDIA | STEP | PLAY | SHUFFLE | ENQUEUE
CE = "ma01CEtest"


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:600]}"), flush=True)


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de", "X-Saga": "1"}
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
    c.close()
    if isinstance(who, str) and who.startswith("sgr_"):
        ANTWORTEN.append(raw.decode("latin-1"))             # nur Antworten an Displays
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}, raw.decode("utf-8", "replace")


# --- HA-Attrappe mit Music-Assistant-Antworten ---------------------------------------------------------------------------
def st(eid, state="idle", bits=MA_BITS, **attr):
    a = dict(friendly_name=eid, supported_features=bits)
    a.update(attr)
    return {"entity_id": eid, "state": state, "attributes": a, "last_changed": "2026-12-03T10:00:00+00:00"}


STATES, CALLS = {}, []
MODUS = {"tot": False, "artist_400": False, "such_tot": False, "leer": set(), "play_fehler": False, "such_langsam": 0.0, "play_weg": False, "play_status": 0, "leer_de": False}
MA = {"media_player.kueche_ma", "media_player.kueche2_ma", "media_player.wohnzimmer_ma", "media_player.bad_ma", "media_player.schlaf_ma",
      "media_player.weg_ma", "media_player.alt_ma", "media_player.schlicht_ma"}
BEREICHE = {"media_player.kueche_ma": "Küche", "media_player.kueche2_ma": "Küche", "media_player.wohnzimmer_ma": "Wohnzimmer",
            "media_player.atv": "Wohnzimmer", "media_player.bad_ma": "", "media_player.schlaf_ma": "Schlafzimmer",
            "media_player.weg_ma": "Flur", "media_player.alt_ma": "Küche", "media_player.schlicht_ma": "Büro"}
LIB = []                                                # {art, name, uri, artists[], lib}


def reset_states():
    STATES.clear()
    for e in sorted(MA):
        STATES[e] = st(e)
    STATES["media_player.weg_ma"] = st("media_player.weg_ma", "unavailable", 0)
    STATES["media_player.alt_ma"] = st("media_player.alt_ma", "idle", MA_BITS & ~PLAY_MEDIA)
    STATES["media_player.schlicht_ma"] = st("media_player.schlicht_ma", "idle", PLAY_MEDIA | PLAY | PAUSE_)
    STATES["media_player.atv"] = st("media_player.atv", "playing", PAUSE_ | PLAY | NEXT | PREV | PLAY_MEDIA | VOL_SET)
    for e, n in (("kueche_ma", "Küche Lautsprecher"), ("kueche2_ma", "Küche Regal"), ("wohnzimmer_ma", "Wohnzimmer"), ("bad_ma", "Bad Radio"),
                 ("schlaf_ma", "Schlafzimmer"), ("weg_ma", "Weg Box"), ("alt_ma", "Alt Box"), ("schlicht_ma", "Schlichter Player"), ("atv", "Apple TV")):
        STATES["media_player." + e]["attributes"]["friendly_name"] = n


def bauen():
    LIB.clear()
    n = [1000]

    def add(art, name, artists=(), lib=True, dup=True):
        """Eintrag mit library://-URI und (dup) einem Duplikat opensubsonic--...://, das in der Suche ZUERST kommt."""
        n[0] += 1
        u_lib = f"library://{art}/{n[0]}"
        u_prov = f"opensubsonic--AbCd://{art}/prov{n[0]}"
        if dup:
            LIB.append({"art": art, "name": name, "uri": u_prov, "artists": list(artists), "lib": False})
        LIB.append({"art": art, "name": name, "uri": u_lib, "artists": list(artists), "lib": True})
        return u_lib

    add("artist", "Wolkenfuss Hörspiele")
    zufall = random.Random(3)
    nrn = list(range(1, 13))
    zufall.shuffle(nrn)                                 # Antwort nicht in Zahlenreihenfolge (Text- und Zufallsreihenfolge)
    for k in nrn:
        add("album", f"Abenteuer {k}", ["Wolkenfuss Hörspiele"])
    add("album", "Weihnachtsspecial", ["Wolkenfuss Hörspiele"])
    add("playlist", "Wolkenfuss")
    add("artist", "Die Testband")
    for a in ("Erstes Licht", "1989", "21", "Zwei Mal Alles"):
        add("album", a, ["Die Testband"])
    add("album", "Mondlied Sonate", ["Die Kammerrunde"])
    add("track", "Mondlied", ["Die Testband"])
    add("track", "Allein in der Nacht", ["Die Testband"])
    add("playlist", "Abendmusik")
    add("artist", "Reihe Fuenf")
    for a in ("Band 1", "Band 2", "Band 3", "Einzelstück", "Sonderling"):
        add("album", a, ["Reihe Fuenf"])
    add("artist", "Reihe Sechs")
    for a in ("Band 1", "Band 2", "Band 3", "Alpha", "Beta", "Gamma"):
        add("album", a, ["Reihe Sechs"])
    add("artist", "Zwei Alben")
    for a in ("Teil 1", "Teil 2"):
        add("album", a, ["Zwei Alben"])
    add("artist", "Metal", dup=False)                    # 3417: Genre-Wunsch: der Kuenstler "Metal" hat nichts zum Abspielen (HA: 500)
    add("playlist", "Metal Klassiker", dup=False)
    add("radio", "Metal Radio", dup=False)
    add("artist", "Totenstille", dup=False)              # nur dieser eine Treffer
    add("artist", "Nur Provider", lib=False, dup=False)
    LIB.append({"art": "artist", "name": "Nur Provider", "uri": "opensubsonic--AbCd://artist/solo", "artists": [], "lib": False})
    LIB[:] = [x for x in LIB if not (x["name"] == "Nur Provider" and x["uri"].startswith("library://"))]


def norm(s):
    return re.sub(r"[^a-z0-9]+", "", str(s).casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue"))


def item(x):
    d = {"name": x["name"], "uri": x["uri"], "media_type": x["art"]}
    if x["art"] in ("album", "track"):
        d["artists"] = [{"name": a, "uri": "library://artist/x"} for a in x["artists"]]
    return d


class Fake(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code_, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        try:
            self.send_response(code_)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(b)))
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
            if "integration_entities" in tpl:
                es = re.findall(r"'(media_player\.[a-z0-9_]+)': \{'ma'", tpl)
                return self._send(200, json.dumps({e: {"ma": e in MA, "ce": CE if e in MA else ""} for e in es}).encode(), "text/plain")
            d = {e: BEREICHE.get(e, "") for e in BEREICHE if f"'{e}'" in tpl}
            return self._send(200, json.dumps(d).encode(), "text/plain")
        if m == "GET" and p == "/api/states":
            return self._send(200, list(STATES.values()))
        if m == "GET" and p.startswith("/api/states/"):
            s = STATES.get(p[len("/api/states/"):])
            return self._send(200, s) if s else self._send(404, {"message": "Entity not found."})
        if m == "POST" and p.startswith("/api/services/"):
            pfad, _, query = p.partition("?")
            dom, _, dienst = pfad[len("/api/services/"):].partition("/")
            d = json.loads(body or b"{}")
            if dom == "music_assistant" and dienst in ("search", "get_library"):
                if "return_response" not in query or d.get("config_entry_id") != CE:
                    return self._send(400, {"message": "bad"})
                if MODUS["such_tot"]:
                    return self._send(500, {"message": "kaputt"})
                if dienst == "search":
                    if MODUS["artist_400"] and "artist" in d:
                        return self._send(400, {"message": "extra keys not allowed"})
                    q = norm(d.get("name"))
                    arten = d.get("media_type") or ["artist", "album", "playlist", "radio", "track"]
                    arten = [arten] if isinstance(arten, str) else arten
                    out = {"artists": [], "albums": [], "playlists": [], "radio": [], "tracks": []}
                    if MODUS["such_langsam"]:
                        time.sleep(MODUS["such_langsam"])
                    for x in LIB:
                        zum_kuenstler = bool(d.get("artist")) and q == norm(d["artist"]) and q in [norm(a) for a in x["artists"]]
                        if x["art"] not in arten or not (q in norm(x["name"]) or zum_kuenstler) or (d.get("library_only") and not x["lib"]):
                            continue
                        if d.get("artist") and norm(d["artist"]) not in [norm(a) for a in x["artists"]] and norm(d["artist"]) != norm(x["name"]):
                            continue
                        out["radio" if x["art"] == "radio" else x["art"] + "s"].append(item(x))
                    lim = d.get("limit") or 25
                    return self._send(200, {"changed_states": [], "service_response": {k: v[:lim] for k, v in out.items()}})
                q = norm(d.get("search"))
                its = [item(x) for x in LIB if x["art"] == d.get("media_type") and (q in norm(x["name"]) or q in norm("".join(x["artists"])))]
                return self._send(200, {"changed_states": [], "service_response": {"items": its[:d.get("limit") or 25]}})
            if dom == "music_assistant" and dienst == "play_media":
                if d.get("entity_id") not in MA:
                    return self._send(400, {"message": "not MA"})
                if MODUS["play_weg"]:                   # Pruefung 3417: Anfrage angekommen, Verbindung ohne Antwort zu (HA koennte spielen)
                    self.close_connection = True
                    return
                if MODUS["play_status"]:                # 3417: Reverse Proxy vor HA (502/503/504)
                    return self._send(MODUS["play_status"], {"message": "Service Unavailable"})
                if MODUS["play_fehler"]:                # HA meldet einen Fehler mit Text, den Saga nie vorlesen darf
                    return self._send(500, {"message": "Geheimer Fehlertext von MA"})
                x = next((x for x in LIB if x["uri"] == d.get("media_id")), None)
                if x and x["name"] in MODUS["leer"]:     # Music Assistant: Container ohne Titel
                    return self._send(500, {"message": "Hier gibt es nichts abzuspielen." if MODUS["leer_de"] else "There is nothing to play here."})
                return self._send(200, [])
            if dom == "media_player" and dienst == "shuffle_set":
                return self._send(200, [])
            return self._send(200, [])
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


SCHREIBEND = ("play_media", "shuffle_set")


def schreibend(since=0):
    """Schreibende Dienste seit CALLS[since] -> [(dienst, body)]. Alles ausser GET, Template und search/get_library zaehlt als schreibend."""
    out = []
    for m, p, _, b in CALLS[since:]:
        if m == "POST" and p.startswith("/api/services/"):
            d = p[len("/api/services/"):].split("?")[0]
            if d in ("music_assistant/search", "music_assistant/get_library"):
                continue
            out.append((d.split("/")[1], json.loads(b or "{}")))
    return out


def plays(since=0):
    return [(d, b) for d, b in schreibend(since) if d in SCHREIBEND]


def fremde_posts(since=0):
    """Alles, was nicht GET /api/states, POST /api/template oder search/get_library ist."""
    return [(m, p) for m, p, _, _ in CALLS[since:] if not (m == "GET" and p.startswith("/api/states/"))
            and not (m == "POST" and p in ("/api/template", "/api/services/music_assistant/search?return_response",
                                           "/api/services/music_assistant/get_library?return_response"))]


# --- Hilfen ------------------------------------------------------------------------------------------------------------
def einst_of(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    return (r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")) if r else None


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rmu-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rmu-%'")


def fg_put(u, did, body):
    return call("PUT", f"/api/settings/raum/{did}/ha", u, body)


def hosts(extra):
    auth.save_setting("allowed_hosts", ", ".join([h for h in (BASE_HOSTS, extra) if h]))
    time.sleep(5.6)


class Fest:
    """Zufall mit festem Ergebnis: choice() nimmt das Element mit der Nummer n (Folgenummer)."""

    def __init__(self, nr):
        self.nr = nr

    def choice(self, seq):
        return next((x for x in seq if x[0] == self.nr), seq[0])


def dev_of(uid, did, raum):
    return {"id": did, "uid": uid, "name": "d" + str(did), "raum": raum, "einstellungen": einst_of(did)}


def anf(was, typ="", kuenstler="", folge=False, ort="", roh=None):
    """roh = der ganze Rest nach "spiel" wie in raum_schnell (mit der Ortsangabe)."""
    return {"was": was, "typ": typ, "kuenstler": kuenstler, "folge": folge, "ort": ort,
            "roh": roh if roh is not None else (f"{was} im {ort}" if ort else was)}


# --- Ablauf ------------------------------------------------------------------------------------------------------------
def run():
    from saga import raum, raum_ha_display, raum_ki, raum_medien, raum_musik, raum_schnell
    assert raum_ha_display.router is not None
    from saga import i18n
    i18n.set_lang("de")                                 # Antworten im Prozess der Reihe auf Deutsch (wie ein deutsches Display)
    reset_states()
    bauen()
    f1 = start_fake()
    P1 = f1.server_port
    U1 = f"http://127.0.0.1:{P1}"
    hosts(f"127.0.0.1:{P1}")
    mu = raum_musik

    # --- reine Bausteine ---
    k = mu.kandidaten({"artists": [{"name": "A", "uri": "library://artist/1"}], "albums": [{"name": "B", "uri": "kein-uri"}, {"uri": "library://album/2"},
                                                                                      {"name": "C", "uri": "library://album/3\n"}, 5, None],
                       "tracks": [{"name": "T", "uri": "opensubsonic--x://track/9", "artists": [{"name": "K"}, {"name": 4}, "x"]}]})
    ok("kandidaten: nur Eintraege mit Namen und URI mit ://, Kuenstler nur mit Namen",
       [(c["art"], c["name"], c["lib"], c["kuenstler"]) for c in k] == [("artist", "A", True, []), ("track", "T", False, ["K"])], k)
    d = mu.entdoppeln([{"art": "album", "name": "Folge 1", "uri": "opensubsonic--a://album/x", "kuenstler": ["Wolke"], "lib": False},
                       {"art": "album", "name": "folge  1", "uri": "library://album/94", "kuenstler": ["WOLKE"], "lib": True},
                       {"art": "album", "name": "Folge 1", "uri": "library://album/95", "kuenstler": ["Anderer"], "lib": True},
                       {"art": "track", "name": "Folge 1", "uri": "opensubsonic--a://track/1", "kuenstler": [], "lib": False}])
    ok("entdoppeln: gleicher Name+Kuenstler (Gross/Klein, Leerzeichen egal) -> library:// gewinnt; anderer Kuenstler/Art bleibt getrennt",
       [c["uri"] for c in d] == ["library://album/94", "library://album/95", "opensubsonic--a://track/1"], d)
    d2 = mu.entdoppeln([{"art": "artist", "name": "X", "uri": "library://artist/1", "kuenstler": [], "lib": True},
                        {"art": "artist", "name": "X", "uri": "opensubsonic--a://artist/1", "kuenstler": [], "lib": False}])
    ok("entdoppeln: library:// bleibt auch, wenn es zuerst kommt", [c["uri"] for c in d2] == ["library://artist/1"])
    q = mu.qualitaet
    ok("qualitaet: genau 3, Wortanfang 2 (auch Seestern Bob = SeesternBob), alle Woerter 1, sonst 0",
       q("SeesternBob", "seesternbob") == 3 and q("SeesternBob Wackelkopf", "SeesternBob") == 2 and q("Seestern Bob Wackelkopf", "seesternbob") == 2
       and q("Das große Abenteuer", "Abenteuer große") == 1 and q("Das Abenteuer", "Abenteurer") == 0 and q("Ärzte", "aerzte") == 3
       and q("", "x") == 0 and q("x", "") == 0)
    alben = lambda *namen: [{"name": x} for x in namen]  # noqa: E731
    s1 = mu.serie(alben(*[f"Folge {n}" for n in (10, 2, 1, 9, 11, 3)]))
    ok("serie: natuerliche Zahlenfolge (nach 9 kommt 10)", [n for n, _ in s1] == [1, 2, 3, 9, 10, 11], s1)
    ok("serie: Schwelle 3 Alben und 60 % (3 von 5 ja, 3 von 6 nein, 2 von 2 nein)",
       mu.serie(alben("Band 1", "Band 2", "Band 3", "X", "Y")) is not None and mu.serie(alben("Band 1", "Band 2", "Band 3", "X", "Y", "Z")) is None
       and mu.serie(alben("Teil 1", "Teil 2")) is None)
    ok("serie: Musik-Kuenstler bleibt Musik (19/21/25/30, 1989, Jahreszahlen, ohne Anfang)",
       mu.serie(alben("19", "21", "25", "30")) is None and mu.serie(alben("1989", "Fearless", "Red", "Lover")) is None
       and mu.serie(alben("Album 2019", "Album 2020", "Album 2021")) is not None  # frei stehende 4-stellige Zahl zaehlt als Nummer (Anfang "Album")
       and mu.serie(alben("Hits", "Mehr Hits", "Noch mehr")) is None and mu.serie([]) is None)
    ok("serie: andere Namen als 'Folge' (Episode, Band, Teil) und gemischte Anfaenge",
       mu.serie(alben("Episode 1: Start", "Episode 2: Mitte", "Episode 3: Ende")) is not None
       and mu.serie(alben("Eins 1", "Zwei 2", "Drei 3")) is None, mu.serie(alben("Eins 1", "Zwei 2", "Drei 3")))
    ok("serie: gleiche Nummer doppelt zaehlt nur einmal", len(mu.serie(alben("Folge 1", "Folge 1 (neu)", "Folge 2", "Folge 3"))) == 3)
    klein = [("Teil 2", "library://album/k2"), ("Teil 05", "library://album/k5"), ("Teil 5", "library://album/k5b"), ("Teil 9", "library://album/k9"),
             ("Teil 7", "library://album/k7"), ("Teil 7", "opensubsonic--a://album/k7")]

    def lese_klein(dienst, d):
        if dienst == "search" and d.get("media_type") == ["artist"]:
            return {"artists": [{"name": "Kleine Serie", "uri": "library://artist/k"}]}
        if dienst == "search":
            return {"albums": [{"name": n, "uri": u, "artists": [{"name": "Kleine Serie"}]} for n, u in klein]}
        return None
    wk = [mu.waehlen(lese_klein, anf("Kleine Serie", folge=True), Fest(nr)) for nr in (7, 2, 9)]
    ok("Umlauf bei weniger als 11 Folgen (Luecken, doppelte Nummer 5/05, Doppelte nach Dedup): jede Folge genau einmal",
       [[n for n, _ in w.get("folgen", [])] for w in wk] == [[7, 9, 2, 5], [2, 5, 7, 9], [9, 2, 5, 7]]
       and all(len({a["uri"] for _, a in w["folgen"]}) == 4 and w["nr"] == w["folgen"][0][0] for w in wk), wk)

    # --- Erkennen ---
    er = raum_schnell.erkennen

    def e(t_, sp="de"):
        return er(t_, sp)
    ok("erkennen: Spiel X / Album von Y / Playlist / Folge von X / Ort", (
        e("Spiel Die Testband") == {"art": "spielen", "was": "Die Testband", "typ": "", "kuenstler": "", "folge": False, "ort": "", "ort_fest": False, "roh": "Die Testband"}
        and e("Spiel das Album Abenteuer 3 von Wolkenfuss Hörspiele")["typ"] == "album" and e("Spiel das Album Abenteuer 3 von Wolkenfuss Hörspiele")["kuenstler"] == "Wolkenfuss Hörspiele"
        and e("Spiel die Playlist Abendmusik")["typ"] == "playlist" and e("Spiel das Lied Mondlied von Die Testband im Bad")["ort"] == "Bad"
        and e("Spiel eine Folge von Wolkenfuss Hörspiele")["folge"] is True and e("Spiel eine Folge von Wolkenfuss Hörspiele")["was"] == "Wolkenfuss Hörspiele"
        and e("Spiel ein Hörspiel von Wolkenfuss Hörspiele auf dem Wohnzimmer")["ort"] == "Wohnzimmer"
        and e("Spiel mir Mondlied vor")["was"] == "Mondlied" and e("Spiel Mondlied ab")["was"] == "Mondlied"
        and e("Spiele Musik von Die Testband")["typ"] == "kuenstler" and e("Bitte spiel Mondlied")["was"] == "Mondlied"))
    ok("erkennen: en/es", (e("play the album Abbey Road by The Band", "en")["kuenstler"] == "The Band"
                           and e("play an episode of Zeppelin in the kitchen", "en")["folge"] is True
                           and e("play an episode of Zeppelin in the kitchen", "en")["ort"] == "kitchen"
                           and e("pon el album Luna de La Banda", "es")["typ"] == "album" and e("pon un episodio de Hormiga", "es")["folge"] is True
                           and e("pon Mondlied en la cocina", "es")["ort"] == "cocina" and e("play the playlist Evening", "en")["typ"] == "playlist"))
    ok("erkennen: Kollisionen - weiter/naechstes Lied/Pause/Timer/Theme/Licht bleiben wie bisher", (
        e("Spiel weiter")["art"] == "medien" and e("Spiel das nächste Lied") is None and e("Spiel zurück") is None and e("Spiel vorheriges Lied")["art"] == "medien"
        and e("Mach das Licht an")["art"] == "ha" and e("Stell einen Timer auf 5 Minuten")["art"] == "timer" and e("Setz das Theme auf Sayuri")["art"] == "theme"
        and e("Pause")["art"] == "medien" and e("play", "en")["art"] == "medien" and e("pon play", "es")["art"] == "medien"
        and e("play next song", "en")["art"] == "medien" and e("Setz Milch auf die Einkaufsliste")["art"] == "hinzufuegen"))
    ok("erkennen: vage Bitten, Fragen, Nebensaetze -> KI", all(e(t_) is None for t_ in (
        "Spiel Musik", "Spiel etwas Ruhiges", "Spiel mir ein Lied", "Spiel irgendwas", "Spiel was von Queen und mach das Licht aus", "Spiel Mondlied?",
        "Spiel", "Spiel Mondlied, weil ich traurig bin", "Spiel noch einmal")) and e("play something", "en") is None and e("pon algo", "es") is None
       and e("Spiel Mondlied", "ru") is None and e("Spiel Mondlied", "th") is None)

    # --- Konten, Anbindung, Displays ---
    s, d, _ = call("PUT", "/api/settings/ha", A, {"url": U1, "token": TOK_ADMIN})
    ok("HA-Anbindung Anna (Admin-Token)", s == 200 and d.get("eingerichtet") is True, (s, d))
    s, d, _ = call("PUT", "/api/settings/ha", BB, {"url": U1, "token": TOK_USER})
    ok("HA-Anbindung Bert (Benutzer-Token, ohne Template)", s == 200 and d.get("eingerichtet") is True, (s, d))

    def anz(*namen_eids):
        return {"ha_anzeigen": [{"name": n, "entity_id": e_} for n, e_ in namen_eids]}
    D = {}
    voll = (("Küche Lautsprecher", "media_player.kueche_ma"), ("Wohnzimmer", "media_player.wohnzimmer_ma"), ("Bad Radio", "media_player.bad_ma"),
            ("Apple TV", "media_player.atv"), ("Weg Box", "media_player.weg_ma"), ("Alt Box", "media_player.alt_ma"),
            ("Schlichter Player", "media_player.schlicht_ma"))
    for key, raum_, fg in (("kueche", "Küche", voll), ("garten", "Garten", voll), ("kueche2", "Küche", (("Küche Lautsprecher", "media_player.kueche_ma"),
                                                                                                          ("Küche Regal", "media_player.kueche2_ma"))),
                           ("buero", "Büro", (("Schlichter Player", "media_player.schlicht_ma"),)), ("flur", "Flur", (("Apple TV", "media_player.atv"),)),
                           ("leer", "Leer", ()), ("einer", "Garten", (("Bad Radio", "media_player.bad_ma"),)), ("wahl", "Garten", voll), ("http1", "Küche", voll), ("http2", "Garten", voll), ("http3", "Küche", voll)):
        did, tok = raum.anlegen(A, key, raum_)
        s, d, _ = fg_put(A, did, anz(*fg))
        D[key] = (did, tok, raum_)
        if fg:
            ok(f"Freigaben Display {key} gespeichert ({len(fg)} Player als Anzeige)", s == 200 and len(d.get("ha_anzeigen") or []) == len(fg), (s, d))
    did_b, tok_b = raum.anlegen(BB, "bert", "Küche")
    s, d, _ = fg_put(BB, did_b, anz(("Küche Lautsprecher", "media_player.kueche_ma")))
    ok("Freigabe Bert", s == 200, (s, d))

    def dev(key):
        did, _, raum_ = D[key]
        return dev_of(A, did, raum_)

    def lauf(key, a, rng=None, **kw):
        n0 = len(CALLS)
        r = mu.spielen(dev(key), a, rng=rng or random.Random(1), **kw)
        return r, n0

    # --- Ziel-Player ---
    r, n0 = lauf("kueche", anf("Die Testband"))
    pl = plays(n0)
    ok("Ziel ohne Ort: der Music-Assistant-Player im HA-Bereich des Displays (Küche Lautsprecher), Kuenstler, replace, kein shuffle_set",
       r["status"] == "ok" and r["player"] == "Küche Lautsprecher" and len(pl) == 1 and pl[0][0] == "play_media"
       and pl[0][1]["entity_id"] == "media_player.kueche_ma" and pl[0][1]["enqueue"] == "replace" and pl[0][1]["media_type"] == "artist"
       and pl[0][1]["media_id"].startswith("library://artist/") and "Die Testband" in r["satz"] and "Küche Lautsprecher" in r["satz"], (r, pl))
    ok("Antwort nennt Player und Treffer", r["satz"] == "Ich spiele Die Testband auf Küche Lautsprecher.", r["satz"])
    # 3342: Echo-Dot ohne Ortsangabe -> eigener Player (Name = Geraetename), ohne Rueckfrage; mit Ort der genannte
    echo = lambda name: dict(dev("garten"), art="echo", name=name)  # noqa: E731
    n0 = len(CALLS)
    r = mu.spielen(echo("Bad Radio"), anf("Die Testband"), rng=random.Random(1))
    pl = plays(n0)
    ok("3342 Echo ohne Ort: spielt auf dem Player mit dem Namen des Geraets, keine Rueckfrage", r["status"] == "ok" and r["player"] == "Bad Radio"
       and len(pl) == 1 and pl[0][1]["entity_id"] == "media_player.bad_ma", (r, pl))
    n0 = len(CALLS)
    r = mu.spielen(echo("Bad Radio"), anf("Die Testband", ort="Wohnzimmer"), rng=random.Random(1))
    pl = plays(n0)
    ok("3342 Echo mit Ort: der genannte Raum gewinnt", r["status"] == "ok" and r["player"] == "Wohnzimmer" and len(pl) == 1, (r, pl))
    n0 = len(CALLS)
    r = mu.spielen(echo("Echo Flur"), anf("Die Testband"), rng=random.Random(1))
    ok("3342 Echo ohne passenden Player: wie bisher Rueckfrage, nichts gespielt", r["status"] == "mehrere" and not plays(n0), r)
    r, n0 = lauf("garten", anf("Die Testband"))
    ok("3342 Display ohne eigenen Player und nicht im Raum: unveraendert Rueckfrage", r["status"] == "mehrere" and not plays(n0), r)
    ps_ = [{"name": "Bad Radio", "entity_id": "a"}, {"name": "Eigen", "entity_id": "b", "eigen": True}]
    ok("3342 eigener_player: Display-Lautsprecher (eigen) zuerst; zwei eigene oder Display ohne eigenen -> keiner",
       raum_medien.eigener_player({"art": "display", "name": "x"}, ps_)["entity_id"] == "b"
       and raum_medien.eigener_player({"art": "display", "name": "Bad Radio"}, ps_[:1]) is None
       and raum_medien.eigener_player({"art": "echo", "name": "x"}, [dict(ps_[1]), dict(ps_[1], entity_id="c")]) is None)
    n0 = len(CALLS)
    r = mu.spielen(dict(dev("kueche"), art="echo", name="Bad"), anf("Die Testband"), rng=random.Random(1))
    ok("3342 Echo 'Bad' + Player 'Bad Radio' (ohne Bereich): kein Teiltreffer, es gilt der Player im Bereich Küche", r["status"] == "ok" and r["player"] == "Küche Lautsprecher", r)
    r = mu.spielen(dict(dev("kueche"), art="echo", name="Küche"), anf("Die Testband"), rng=random.Random(1))
    ok("3342 Echo 'Küche' vs 'Küche Lautsprecher'/'Küche Regal': keine Fehlzuordnung, Bereich entscheidet", r["status"] == "ok" and r["player"] == "Küche Lautsprecher", r)
    r, n0 = lauf("garten", anf("Die Testband"))
    ok("Ziel ohne Ort, kein Player im Raum: Rueckfrage mit den spielfaehigen Playern (nicht Apple TV, nicht Weg/Alt Box), nichts gespielt",
       r["status"] == "mehrere" and sorted(r["namen"]) == ["Bad Radio", "Küche Lautsprecher", "Schlichter Player", "Wohnzimmer"]
       and r["satz"].startswith("Wo soll ich spielen: ") and not plays(n0) and not any("search" in p for _, p, _, _ in CALLS[n0:]), (r, plays(n0)))
    r, n0 = lauf("kueche2", anf("Die Testband"))
    ok("Ziel ohne Ort, zwei Player im Raum: Rueckfrage zwischen den beiden", r["status"] == "mehrere" and sorted(r["namen"]) == ["Küche Lautsprecher", "Küche Regal"]
       and not plays(n0), r)
    r, n0 = lauf("flur", anf("Die Testband"))
    ok("Nur ein Nicht-MA-Player (Apple TV): ehrliche Antwort, nichts gespielt", r["status"] == "kein_ma" and r["satz"] == "Auf Apple TV kann ich keine Musik abspielen."
       and not plays(n0), r)
    r, n0 = lauf("leer", anf("Die Testband"))
    ok("Keine freigegebenen Player: kein_player", r["status"] == "kein_player" and not plays(n0), r)
    r, n0 = lauf("kueche", anf("Die Testband", ort="Wohnzimmer"))
    pl = plays(n0)
    ok("Ort genannt (Name = Raum): Wohnzimmer-Player, Apple TV im selben Bereich bleibt aussen (kein MA)",
       r["status"] == "ok" and pl[0][1]["entity_id"] == "media_player.wohnzimmer_ma" and len(pl) == 1, (r, pl))
    r, n0 = lauf("kueche", anf("Die Testband", ort="Bad Radio"))
    pl = plays(n0)
    ok("Ort genannt, Player ohne HA-Bereich: erlaubt, weil ausdruecklich genannt und freigegeben", r["status"] == "ok" and pl[0][1]["entity_id"] == "media_player.bad_ma", (r, pl))
    r, n0 = lauf("kueche", anf("Die Testband", ort="Schlafzimmer"))
    ok("Ort genannt, MA-Player existiert, ist aber nicht fuer DIESES Display freigegeben: verboten, ehrliche Antwort, nichts gespielt, "
       "kein Dienst an diesen Player", r["status"] == "unbekannt" and r["satz"] == "Schlafzimmer ist hier nicht freigegeben." and not plays(n0)
       and not any("schlaf_ma" in b or "schlaf_ma" in p for _, p, _, b in CALLS[n0:] if p.startswith("/api/services")), (r, plays(n0)))
    r, n0 = lauf("kueche", anf("Die Testband", ort="Weg Box"))
    ok("Ort genannt, Player nicht erreichbar (unavailable): ehrliche Antwort", r["status"] == "nicht_erreichbar" and r["satz"] == "Weg Box ist gerade nicht erreichbar." and not plays(n0), r)
    r, n0 = lauf("kueche", anf("Die Testband", ort="Apple TV"))
    ok("Ort genannt, aber kein Music-Assistant-Player: kein_ma, nichts gespielt", r["status"] == "kein_ma" and not plays(n0), r)
    r, n0 = lauf("kueche", anf("Die Testband", ort="Alt Box"))
    ok("Ort genannt, MA-Player ohne PLAY_MEDIA: kein_ma, nichts gespielt", r["status"] == "kein_ma" and not plays(n0), r)
    r, n0 = lauf("kueche", anf("Die Testband", ort="Küche"))
    ok("Ort = Bereich Küche: nur Küche Lautsprecher spielfaehig (Alt Box im selben Bereich ohne PLAY_MEDIA bleibt aussen)",
       r["status"] == "ok" and plays(n0)[0][1]["entity_id"] == "media_player.kueche_ma", r)
    r, n0 = lauf("kueche2", anf("Die Testband", ort="Küche"))
    ok("Ort = Bereich mit zwei spielfaehigen Playern: Rueckfrage", r["status"] == "mehrere" and not plays(n0), r)
    r, n0 = lauf("kueche", anf("Allein in der Nacht", ort="Nacht", roh="Allein in der Nacht"))
    pl = plays(n0)
    ok("Titel mit 'in der ...': kein Ort, sondern ganzer Satz als Name (strikter Treffer), Raum-Player",
       r["status"] == "ok" and pl and pl[0][1]["media_id"].startswith("library://track/") and pl[0][1]["media_type"] == "track", (r, pl))
    r, n0 = lauf("kueche", anf("Die Testband", ort="Keller", roh="Die Testband im Keller"))
    ok("Unbekannter Ort und der ganze Satz ist kein guter Treffer: 'nicht freigegeben', nichts gespielt",
       r["status"] == "unbekannt" and r["satz"] == "Keller ist hier nicht freigegeben." and not plays(n0), r)

    # --- Suche, Rangfolge, Deduplizieren ---
    r, n0 = lauf("kueche", anf("Mondlied"))
    pl = plays(n0)
    ok("Rangfolge: genauer Titel 'Mondlied' vor dem Teiltreffer-Album 'Mondlied Sonate'; library:// vor opensubsonic--",
       r["status"] == "ok" and pl[0][1]["media_type"] == "track" and pl[0][1]["media_id"].startswith("library://track/"), (r, pl))
    ok("Suche liefert Duplikate (Anbieter zuerst), gespielt wird nur ein Eintrag", len(pl) == 1 and "opensubsonic" not in json.dumps(pl))
    r, n0 = lauf("kueche", anf("Mondlied", typ="album"))
    pl = plays(n0)
    ok("Genannte Art hat Vorrang: 'das Album Mondlied' -> Album 'Mondlied Sonate' (nicht der Titel)",
       r["status"] == "ok" and pl[0][1]["media_type"] == "album" and r["titel"] == "Mondlied Sonate", (r, pl))
    r, n0 = lauf("kueche", anf("Abendmusik", typ="playlist"))
    pl = plays(n0)
    ok("Playlist", r["status"] == "ok" and pl[0][1]["media_type"] == "playlist" and r["satz"] == "Ich spiele die Playlist Abendmusik auf Küche Lautsprecher.", (r, pl))
    r, n0 = lauf("kueche", anf("Abenteuer 3", typ="album", kuenstler="Wolkenfuss Hörspiele"))
    pl = plays(n0)
    ok("Album von Kuenstler: genau dieses Album, kein Folgen-Ablauf (kein shuffle_set, nichts angehaengt)",
       r["status"] == "ok" and len(pl) == 1 and pl[0][1]["media_type"] == "album" and r["titel"] == "Abenteuer 3"
       and pl[0][1]["enqueue"] == "replace" and r["satz"] == "Ich spiele das Album Abenteuer 3 auf Küche Lautsprecher.", (r, pl))
    r, n0 = lauf("kueche", anf("Abenteuer 3", typ="album", kuenstler="Die Testband", roh="das Album Abenteuer 3 von Die Testband"))
    ok("'X von Y' mit falschem Kuenstler: kein Treffer, nichts gespielt", r["status"] == "kein_treffer" and not plays(n0), r)
    r, n0 = lauf("kueche", anf("Mondlied", typ="titel", kuenstler="Die Testband"))
    ok("Titel von Kuenstler", r["status"] == "ok" and plays(n0)[0][1]["media_type"] == "track", r)
    r, n0 = lauf("kueche", anf("Nichtvorhandenes Zeug"))
    ok("Kein Treffer: ehrlich, nichts gespielt, keine Rueckfrage", r["status"] == "kein_treffer" and r["satz"] == "Dazu habe ich nichts in der Musikbibliothek gefunden."
       and not plays(n0), r)
    r, n0 = lauf("kueche", anf("Nur Provider"))
    pl = plays(n0)
    ok("Nur beim Anbieter vorhanden (opensubsonic--): wird mit dieser URI gespielt", r["status"] == "ok" and pl[0][1]["media_id"] == "opensubsonic--AbCd://artist/solo", (r, pl))
    MODUS["such_tot"] = True
    r, n0 = lauf("kueche", anf("Die Testband"))
    MODUS["such_tot"] = False
    ok("Suche scheitert in HA (HTTP 500): ehrliche Antwort OHNE 'antwortet nicht', nichts gespielt", r["status"] == "fehler"
       and r["satz"] == "Home Assistant hat einen Fehler gemeldet." and not plays(n0), r)

    # --- 3417: Genre-Wunsch "spiel Metal": leere Treffer ueberspringen, ehrlich ansagen, Timeout bleibt "antwortet nicht" ---
    def plays_namen(n0):
        return [next(x["name"] for x in LIB if x["uri"] == b["media_id"]) for d, b in plays(n0) if d == "play_media"]
    MODUS["leer"] = {"Metal"}
    r, n0 = lauf("kueche", anf("Metal"))
    ok("3417 Genre: Treffer ohne Titel (Kuenstler 'Metal', HA 500 'nothing to play') -> naechster Treffer (Playlist), gespielt",
       r["status"] == "ok" and plays_namen(n0) == ["Metal", "Metal Klassiker"] and r["titel"] == "Metal Klassiker" and r["art"] == "playlist"
       and r["satz"] == "Ich spiele die Playlist Metal Klassiker auf Küche Lautsprecher.", (r, plays_namen(n0)))
    MODUS["leer"] = {"Metal", "Metal Klassiker"}
    r, n0 = lauf("kueche", anf("Metal"))
    ok("3417 Genre: erste zwei leer -> dritter Versuch Radiosender 'Metal Radio'", r["status"] == "ok"
       and plays_namen(n0) == ["Metal", "Metal Klassiker", "Metal Radio"] and r["art"] == "radio"
       and plays(n0)[2][1]["media_type"] == "radio" and r["satz"] == "Ich spiele den Sender Metal Radio auf Küche Lautsprecher.", (r, plays_namen(n0)))
    MODUS["leer"] = {"Metal", "Metal Klassiker", "Metal Radio"}
    r, n0 = lauf("kueche", anf("Metal"))
    ok("3417 Genre: alles leer -> hoechstens 3 Versuche, ehrliche Ansage, nie 'antwortet nicht'", r["status"] == "kein_treffer"
       and len(plays_namen(n0)) == 3 and r["satz"].startswith("Zu „Metal“ habe ich nichts Abspielbares gefunden.")
       and "antwortet nicht" not in r["satz"] and "nothing" not in r["satz"], (r, plays_namen(n0)))
    MODUS["leer"] = {"Totenstille"}
    r, n0 = lauf("kueche", anf("Totenstille"))
    ok("3417 Ein einziger, leerer Treffer: ehrliche Ansage, ein Versuch", r["status"] == "kein_treffer" and plays_namen(n0) == ["Totenstille"]
       and r["satz"].startswith("Zu „Totenstille“ habe ich nichts Abspielbares gefunden."), (r, plays_namen(n0)))
    MODUS["leer"] = set()
    MODUS["play_fehler"] = True
    import contextlib
    import io
    n0 = len(CALLS)
    puffer = io.StringIO()
    with contextlib.redirect_stdout(puffer):
        r = mu.spielen(dev("kueche"), anf("Metal"), rng=random.Random(1))
    MODUS["play_fehler"] = False
    ok("3417 HA-500 mit unbekanntem Text: allgemeine Meldung, kein 'antwortet nicht', Text von HA weder gesprochen noch im Log",
       r["status"] == "fehler" and r["satz"] == "Home Assistant hat einen Fehler gemeldet." and "Geheimer" not in json.dumps(r, ensure_ascii=False)
       and "Geheimer" not in puffer.getvalue(), (r, puffer.getvalue()))
    MODUS["such_langsam"] = 3.0
    n0 = len(CALLS)
    r = mu.spielen(dev("kueche"), anf("Metal"), ende=time.monotonic() + 1.0, rng=random.Random(1))
    MODUS["such_langsam"] = 0.0
    ok("3417 Echter Timeout (Suche antwortet nicht rechtzeitig): 'antwortet nicht', nichts gespielt",
       r["status"] == "fehler" and r["satz"] == "Home Assistant antwortet nicht." and not plays(n0), r)
    r, n0 = lauf("kueche", anf("Metal"))
    ok("3417 Genre 'Metal' ohne Fehler: erster Treffer (Kuenstler) wie bisher, ein Aufruf", r["status"] == "ok" and plays_namen(n0) == ["Metal"], (r, plays_namen(n0)))
    # Pruefung 3417: nie ein zweiter Treffer, wenn der erste vielleicht schon spielt (Verbindung nach dem Senden ohne Antwort)
    MODUS["leer"] = {"Metal"}
    MODUS["play_weg"] = True
    r, n0 = lauf("kueche", anf("Metal"))
    MODUS["play_weg"] = False
    ok("3417 play_media ohne Antwort (unbestaetigt): kein Ersatztreffer, genau ein Versuch", r["status"] == "fehler"
       and plays_namen(n0) == ["Metal"] and "Fehler gemeldet" not in r["satz"], (r, plays_namen(n0)))
    for code in (502, 503, 504):
        MODUS["play_status"] = code
        r, n0 = lauf("kueche", anf("Metal"))
        MODUS["play_status"] = 0
        ok(f"3417 play_media: HTTP {code} vom Proxy -> genau ein Versuch, 'antwortet nicht'", r["status"] == "fehler"
           and plays_namen(n0) == ["Metal"] and r["satz"] == "Home Assistant antwortet nicht.", (r, plays_namen(n0)))
    MODUS["leer"] = {"Metal"}
    MODUS["play_fehler"] = False
    MODUS["leer"] = {"Totenstille"}
    MODUS["leer_de"] = True
    r, n0 = lauf("kueche", anf("Totenstille"))
    MODUS["leer_de"] = False
    ok("3417 deutscher MA-Text 'nichts abzuspielen' wird als leerer Treffer erkannt", r["status"] == "kein_treffer"
       and r["satz"].startswith("Zu „Totenstille“ habe ich nichts Abspielbares gefunden."), r)
    MODUS["leer"] = {"Metal"}
    # Pruefung 3417: reicht die Frist nicht mehr fuer einen weiteren Versuch, ehrliche Ansage nach dem ersten
    min_alt = mu.VERSUCH_MIN_S
    mu.VERSUCH_MIN_S = 1e6
    try:
        r, n0 = lauf("kueche", anf("Metal"))
    finally:
        mu.VERSUCH_MIN_S = min_alt
    MODUS["leer"] = set()
    ok("3417 Frist zu knapp: kein zweiter Versuch, ehrliche Ansage", r["status"] == "kein_treffer" and plays_namen(n0) == ["Metal"]
       and r["satz"].startswith("Zu „Metal“ habe ich nichts Abspielbares gefunden."), (r, plays_namen(n0)))

    # --- Hoerspiel-Folgen ---
    for nr in (1, 8, 12):
        r, n0 = lauf("kueche", anf("Wolkenfuss Hörspiele", folge=True), Fest(nr))
        pl = plays(n0)
        erw = (list(range(nr, 13)) + list(range(1, nr)))[:11]
        gespielt = [int(re.search(r"(\d+)$", next(x["name"] for x in LIB if x["uri"] == b["media_id"])).group(1)) for d, b in pl if d == "play_media"]
        ok(f"Folge {nr}: shuffle_set aus, replace Folge {nr}, danach add in Zahlenfolge bis hoechstens 10 weitere, nach der letzten weiter bei 1",
           r["status"] == "ok" and pl[0][0] == "shuffle_set" and pl[0][1] == {"entity_id": "media_player.kueche_ma", "shuffle": False}
           and [b["enqueue"] for d, b in pl[1:]] == ["replace"] + ["add"] * (len(erw) - 1) and gespielt == erw
           and all(b["media_id"].startswith("library://album/") and b["media_type"] == "album" for d, b in pl[1:])
           and r["satz"] == f"Ich spiele Folge {nr} von Wolkenfuss Hörspiele auf Küche Lautsprecher." and r["angehaengt"] == len(erw) - 1, (r["satz"], gespielt, erw))
    r, n0 = lauf("kueche", anf("Wolkenfuss Hörspiele", folge=True), Fest(8))
    ok("Natuerliche Reihenfolge: nach 9 kommt 10 (nicht 1x), nach 12 weiter bei 1, jede Folge einmal",
       [int(re.search(r"(\d+)$", n).group(1)) for _, n, _ in r["folgen"]] == [8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6], r["folgen"])
    r, n0 = lauf("kueche", anf("Wolkenfuss Hörspiele", folge=True), Fest(2))
    ok("Folgen: 12 erkannt, Nummern 1-12", r["nummern"] == list(range(1, 13)) and len(r["folgen"]) == 11, r["nummern"])
    r, n0 = lauf("kueche", anf("Wolkenfuss"))
    pl = plays(n0)
    ok("'Spiel Wolkenfuss': Folgen-Kuenstler (Wortanfang) schlaegt die Playlist 'Wolkenfuss' (genauer Name)", r["status"] == "ok" and r["modus"] == "folge"
       and pl[0][0] == "shuffle_set" and "Folge" in r["satz"], (r["modus"], r["satz"]))
    r, n0 = lauf("kueche", anf("Wolkenfuss", typ="playlist"))
    ok("'die Playlist Wolkenfuss' bleibt die Playlist", r["modus"] == "einzel" and plays(n0)[0][1]["media_type"] == "playlist", r)
    zufaellig = set()
    for i in range(12):
        r, n0 = lauf("kueche", anf("Wolkenfuss Hörspiele", folge=True), random.Random(i))
        zufaellig.add(r["nr"])
    ok("Zufaellige Folge: ueber 12 Laeufe mehrere verschiedene Folgen", len(zufaellig) >= 4, zufaellig)
    r, n0 = lauf("kueche", anf("Reihe Fuenf"))
    ok("Schwelle: 3 von 5 Alben nummeriert (60 %) -> Folgen-Kuenstler", r["modus"] == "folge" and r["nummern"] == [1, 2, 3], r.get("nummern"))
    r, n0 = lauf("kueche", anf("Reihe Sechs"))
    pl = plays(n0)
    ok("Schwelle: 3 von 6 (50 %) -> Musik-Kuenstler, ganz normal, ohne shuffle_set", r["modus"] == "einzel" and [d for d, _ in pl] == ["play_media"]
       and pl[0][1]["media_type"] == "artist", (r.get("modus"), pl))
    r, n0 = lauf("kueche", anf("Zwei Alben"))
    ok("Nur 2 Alben -> Musik-Kuenstler", r["modus"] == "einzel", r.get("modus"))
    r, n0 = lauf("kueche", anf("Die Testband"))
    ok("Musik-Kuenstler (1989, 21 ...): ganz normal abgespielt, kein shuffle_set, nichts angehaengt",
       r["modus"] == "einzel" and [d for d, _ in plays(n0)] == ["play_media"], plays(n0))
    r, n0 = lauf("kueche", anf("Die Testband", folge=True))
    ok("'eine Folge von' bei einem Musik-Kuenstler: der Kuenstler wird normal gespielt", r["status"] == "ok" and r["modus"] == "einzel" and
       plays(n0)[0][1]["media_type"] == "artist", r)
    r, n0 = lauf("kueche", anf("Abendmusik", folge=True))
    ok("'eine Folge von' ohne Kuenstler-Treffer: kein Treffer, nichts gespielt", r["status"] == "kein_treffer" and not plays(n0), r)
    MODUS["artist_400"] = True
    r, n0 = lauf("kueche", anf("Wolkenfuss Hörspiele", folge=True), Fest(5))
    MODUS["artist_400"] = False
    ok("search lehnt 'artist' ab (HA 400): get_library liefert die Alben, gleiche Folgen-Logik", r["status"] == "ok" and r["modus"] == "folge" and r["nr"] == 5
       and any("get_library" in p for _, p, _, _ in CALLS[n0:]), r.get("status"))
    # Player ohne SHUFFLE_SET/MEDIA_ENQUEUE
    r, n0 = lauf("buero", anf("Wolkenfuss Hörspiele", folge=True), Fest(4))
    pl = plays(n0)
    ok("Player ohne SHUFFLE_SET und MEDIA_ENQUEUE: nur play_media replace Folge 4, kein shuffle_set, nichts angehaengt",
       r["status"] == "ok" and [d for d, _ in pl] == ["play_media"] and pl[0][1]["enqueue"] == "replace" and r["angehaengt"] == 0
       and r["satz"].startswith("Ich spiele Folge 4 von"), (r["status"], pl))
    STATES["media_player.kueche_ma"]["attributes"]["supported_features"] = MA_BITS & ~SHUFFLE
    r, n0 = lauf("kueche", anf("Wolkenfuss Hörspiele", folge=True), Fest(10))
    pl = plays(n0)
    ok("Nur MEDIA_ENQUEUE (ohne SHUFFLE_SET): kein shuffle_set, aber angehaengt (10, 11, 12, dann weiter bei 1)", [d for d, _ in pl] == ["play_media"] * 11 and [b["enqueue"] for _, b in pl] == ["replace"] + ["add"] * 10, pl)
    STATES["media_player.kueche_ma"]["attributes"]["supported_features"] = MA_BITS & ~ENQUEUE
    r, n0 = lauf("kueche", anf("Wolkenfuss Hörspiele", folge=True), Fest(10))
    pl = plays(n0)
    ok("Nur SHUFFLE_SET (ohne MEDIA_ENQUEUE): shuffle_set aus, replace, nichts angehaengt", [d for d, _ in pl] == ["shuffle_set", "play_media"], pl)
    STATES["media_player.kueche_ma"]["attributes"]["supported_features"] = MA_BITS

    # --- Kein Admin-Token / HA tot ---
    devb = dev_of(BB, did_b, "Küche")
    n0 = len(CALLS)
    r = mu.spielen(devb, anf("Die Testband"))
    ok("Benutzer-Token ohne Template: ehrliche Antwort (kein Admin), nichts gespielt, kein Raten", r["status"] == "fehler" and r["grund"] == "kein_admin"
       and r["satz"] == "Home Assistant sagt mir nicht, welche Player Musik abspielen können." and not plays(n0), r)
    MODUS["tot"] = True
    n0 = len(CALLS)
    r = mu.spielen(dev("kueche"), anf("Die Testband"))
    MODUS["tot"] = False
    ok("HA tot: ehrlicher Satz, nichts gespielt", r["status"] == "fehler" and r["satz"] in ("Home Assistant antwortet nicht.",), r)

    # --- SagaHa-Absicherung ---
    ha = raum_ki.HA
    e_ok = {"entity_id": "media_player.kueche_ma", "name": "Küche Lautsprecher"}
    e_fremd = {"entity_id": "media_player.schlaf_ma", "name": "Schlafzimmer"}
    n0 = len(CALLS)
    x1 = ha.musik_spielen(A, e_fremd, [{"was": "play", "uri": "library://album/1", "art": "album", "enqueue": "replace"}])
    x2 = ha.musik_spielen(A, e_ok, [{"was": "play", "uri": "frei gesagter Text", "art": "album", "enqueue": "replace"}])
    x3 = ha.musik_spielen(A, e_ok, [{"was": "play", "uri": "library://album/1", "art": "album", "enqueue": "replace; drop"}])
    x4 = ha.musik_spielen(A, e_ok, [{"was": "play", "uri": "library://album/1", "art": "podcast", "enqueue": "replace"}])
    x5 = ha.musik_spielen(A, e_ok, [{"was": "shuffle", "an": True}])
    x6 = ha.musik_spielen(A, e_ok, [{"was": "dienst", "dienst": "media_player.turn_off"}])
    x7 = ha.musik_spielen(A, e_ok, [])
    x8 = ha.musik_spielen(A, {"entity_id": "light.kueche"}, [{"was": "play", "uri": "library://album/1", "art": "album", "enqueue": "replace"}])
    x9 = ha.musik_spielen(A, e_ok, [{"was": "play", "uri": "library://album/1" + "x" * 500, "art": "album", "enqueue": "replace"}])
    ok("musik_spielen: nicht freigegebener Player, Freitext statt URI, fremder enqueue/Art, shuffle an, fremder Dienst, leer, Licht, zu lange URI -> abgelehnt, nichts gesendet",
       all(x["ok"] is False for x in (x1, x2, x3, x4, x5, x6, x7, x8, x9)) and not plays(n0) and not schreibend(n0), (x1, x2, x3, x4, x5, x6, x7, x8, x9))
    n0 = len(CALLS)
    l1 = ha.musik_lesen(A, e_ok, CE, "play_media", {"name": "x"})
    l2 = ha.musik_lesen(A, e_ok, CE, "search", {"name": "x", "media_id": "library://x"})
    l3 = ha.musik_lesen(A, e_fremd, CE, "search", {"name": "x"})
    l4 = ha.musik_lesen(A, e_ok, "../ce", "search", {"name": "x"})
    l5 = ha.musik_lesen(A, e_ok, CE, "search", {"name": "x", "media_type": ["podcast"]})
    l6 = ha.musik_lesen(A, e_ok, CE, "search", {"name": "x", "limit": 100000})
    ok("musik_lesen: nur search/get_library, nur bekannte Felder und Arten, nur freigegebene Player, geprueftes config_entry",
       all(x["ok"] is False for x in (l1, l2, l3, l4, l5, l6)) and not [c for c in CALLS[n0:] if c[0] == "POST"], (l1, l2, l3, l4, l5, l6))
    l7 = ha.musik_lesen(A, e_ok, CE, "search", {"name": "Mondlied", "media_type": ["track"], "limit": 3})
    ok("musik_lesen: gueltige Suche liefert die Antwort", l7["ok"] is True and l7["antwort"]["tracks"], l7)
    i1 = ha.musik_info(A, [e_ok, e_fremd, {"entity_id": "media_player.atv"}])
    ok("musik_info: nur freigegebene Player (Schlafzimmer fehlt), ma/ce/Bits; Apple TV ist kein MA-Player", i1["ok"] and i1["ma_bekannt"]
       and "media_player.schlaf_ma" not in i1["spieler"] and i1["spieler"]["media_player.kueche_ma"]["ma"] is True
       and i1["spieler"]["media_player.kueche_ma"]["ce"] == CE and i1["spieler"]["media_player.atv"]["ma"] is False, i1)

    # --- Werkzeug "spielen" der KI ---
    lg = raum_ki.lage(dev("kueche"))
    tools = [x["name"] for x in raum_ki.werkzeuge(lg)]
    lg0 = raum_ki.lage(dev("leer"))
    ok("Werkzeug 'spielen' wird mit Playern angeboten, ohne nicht", "spielen" in tools and "medien" in tools and "spielen" not in [x["name"] for x in raum_ki.werkzeuge(lg0)], tools)
    sch = raum_ki.TOOLS["spielen"]["input_schema"]
    ok("Werkzeug 'spielen': strict, alle Felder Pflicht, keine zusaetzlichen", sch["additionalProperties"] is False and set(sch["required"]) == set(sch["properties"])
       == {"suche", "art", "kuenstler", "folge", "player"})
    st_ = {"ende": time.monotonic() + 40, "sprache": "de", "rid": "x", "n_werkzeuge": 0}
    n0 = len(CALLS)
    w = raum_ki.w_spielen(dev("kueche"), lg, {"suche": "Wolkenfuss Hörspiele", "art": "egal", "kuenstler": "", "folge": True, "player": ""}, st_)
    ok("w_spielen: Folge -> {ok, player, art, folge}; kein Titel aus HA in der Antwort ans Modell",
       w["ok"] is True and w["art"] == "folge" and isinstance(w["folge"], int) and w["player"] == "Küche Lautsprecher"
       and "Abenteuer" not in json.dumps(w) and plays(n0), w)

    def fehler(inp, dev_key="kueche"):
        try:
            raum_ki.w_spielen(dev(dev_key), raum_ki.lage(dev(dev_key)), dict({"suche": "Die Testband", "art": "egal", "kuenstler": "", "folge": False, "player": ""}, **inp), st_)
        except raum_ki._Fehler as ex:
            return str(ex)
        return None
    n0 = len(CALLS)
    ok("w_spielen: Fehler fuer das Modell ohne HA-Texte (kein Treffer, nicht freigegeben, mehrere, leer)",
       fehler({"suche": "Nichtvorhandenes Zeug"}) == "Dazu gibt es nichts in der Musikbibliothek." and fehler({"player": "Schlafzimmer"}) == "Diesen Player gibt es hier nicht."
       and (fehler({}, "garten") or "").startswith("Mehrere Player kommen infrage:") and fehler({"suche": " "}) == "Was soll ich spielen?"
       and not plays(n0), fehler({}, "garten"))
    w = raum_ki.w_spielen(dev("garten"), raum_ki.lage(dev("garten")), {"suche": "Die Testband", "art": "kuenstler", "kuenstler": "", "folge": False, "player": "Bad Radio"}, st_)
    ok("w_spielen: mit player (Antwort auf die Rueckfrage) wird gespielt", w["ok"] is True and w["player"] == "Bad Radio", w)
    # Pruefung: der Satz des Schnellwegs nennt Titel aus Music Assistant und landet im Verlauf -> zaehlt als gelesene Daten (wie ha_anzeige)
    st_g = {"ende": time.monotonic() + 40, "sprache": "de", "gelesen": False}
    rg = raum_ki._spielen_schnell(dev("kueche"), anf("Abendmusik", "playlist"), st_g)
    ok("Schnellweg 'Spiel ...' ok -> gelesen (Titel aus HA im Verlauf)", rg and rg[1] == "spielen" and "Abendmusik" in rg[0] and st_g["gelesen"] is True, (rg, st_g))

    # --- Schnellweg ueber HTTP (Display-Token) ---
    def sprich(tok, text, sprache="de"):
        return call("POST", "/api/raum/v1/sprache", tok, {"text": text, "sprache": sprache})
    n0 = len(CALLS)
    s, d, _ = sprich(D["http1"][1], "Spiel eine Folge von Wolkenfuss Hörspiele")
    pl = plays(n0)
    m = re.fullmatch(r"Ich spiele Folge (\d+) von Wolkenfuss Hörspiele auf Küche Lautsprecher\.", d.get("sagen") or "")
    nr = int(m.group(1)) if m else 0
    nums = [int(re.search(r"(\d+)$", next(x["name"] for x in LIB if x["uri"] == b["media_id"])).group(1)) for dd, b in pl if dd == "play_media"]
    ok("HTTP Schnellweg: 'Spiel eine Folge von X' -> Folge N, shuffle_set, N, N+1... in Zahlenfolge (nach 12 weiter bei 1), library://",
       s == 200 and d.get("schnellweg") is True and m and pl[0][0] == "shuffle_set" and nums == (list(range(nr, 13)) + list(range(1, nr)))[:11]
       and all(b["media_id"].startswith("library://") for _, b in pl[1:]) and d.get("weiter_zuhoeren") is False, (s, d, nums))
    n0 = len(CALLS)
    s, d, _ = sprich(D["http2"][1], "Spiel die Playlist Abendmusik")
    ok("HTTP Schnellweg: Display im Garten (kein Player im Raum) -> Rueckfrage, das Display hoert zu, nichts gespielt",
       s == 200 and d.get("sagen", "").startswith("Wo soll ich spielen: ") and d.get("weiter_zuhoeren") is True and not plays(n0), (s, d))
    n0 = len(CALLS)
    s, d, _ = sprich(D["http2"][1], "Spiel Die Testband im Bad Radio")
    ok("HTTP Schnellweg: 'im Bad Radio' (Name, kein Bereich) -> gespielt", s == 200 and d.get("sagen") == "Ich spiele Die Testband auf Bad Radio." and len(plays(n0)) == 1, (s, d))
    n0 = len(CALLS)
    s, d, _ = sprich(D["http3"][1], "Spiel Mondlied im Schlafzimmer")
    ok("HTTP Schnellweg: nicht freigegebener Player -> 'nicht freigegeben', nichts gespielt", s == 200 and d.get("sagen") == "Schlafzimmer ist hier nicht freigegeben."
       and not plays(n0), (s, d))
    n0 = len(CALLS)
    s, d, _ = sprich(D["http3"][1], "Spiel Nichtvorhandenes Zeug")
    ok("HTTP Schnellweg: kein Treffer -> ehrlich", s == 200 and d.get("sagen") == "Dazu habe ich nichts in der Musikbibliothek gefunden." and not plays(n0), (s, d))
    s, d, _ = sprich(D["http3"][1], "Play the playlist Abendmusik on Bad Radio", "en")
    ok("HTTP Schnellweg en: gespielt, Antwort englisch", s == 200 and d.get("schnellweg") is True and d.get("sagen") == "I'm playing the playlist Abendmusik on Bad Radio.", (s, d))
    s, d, _ = sprich(D["http3"][1], "Pon la lista Abendmusik", "es")
    ok("HTTP Schnellweg es: erkannt (Schnellweg)", s == 200 and d.get("schnellweg") is True, (s, d))

    # --- Rueckfrage: derselbe Merker wie "Meinst du den X im Y?" (je Display, nur "ja" bzw. Name, Freigabe erneut geprueft) ---
    n0 = len(CALLS)
    s, d, _ = sprich(D["einer"][1], "Spiel die Playlist Abendmusik")
    ok("Rueckfrage einzelner Player ausserhalb des Raums: 'Soll ich auf Bad Radio spielen?', Display hoert zu (ki), nichts gespielt",
       s == 200 and d.get("sagen") == "Soll ich auf Bad Radio spielen?" and d.get("weiter_zuhoeren") is True and d.get("ki") is True and not plays(n0), (s, d))
    s, d, _ = sprich(D["wahl"][1], "Ja")
    ok("'Ja' an einem ANDEREN Display loest nichts aus (Merker je Display)", not plays(n0) and d.get("schnellweg") is not True, (s, d))
    s, d, _ = sprich(D["einer"][1], "Ja, bitte")
    pl = plays(n0)
    ok("'Ja' loest aus: Playlist auf Bad Radio, Antwort ohne Rueckfrage", s == 200 and d.get("sagen") == "Ich spiele die Playlist Abendmusik auf Bad Radio."
       and len(pl) == 1 and pl[0][1]["entity_id"] == "media_player.bad_ma" and d.get("weiter_zuhoeren") is False, (s, d, pl))
    n0 = len(CALLS)
    s, d, _ = sprich(D["einer"][1], "Ja")
    ok("Die Rueckfrage gilt nur einmal: ein zweites 'Ja' spielt nichts", not plays(n0), (s, d))
    s, d, _ = sprich(D["wahl"][1], "Spiel eine Folge von Wolkenfuss Hörspiele")
    n0 = len(CALLS)
    ok("Rueckfrage mehrere: 'Wo soll ich spielen: ...?'", d.get("sagen", "").startswith("Wo soll ich spielen: ") and d.get("ki") is True, (s, d))
    s, d, _ = sprich(D["wahl"][1], "Küche Lautsprecher")
    pl = plays(n0)
    m = re.fullmatch(r"Ich spiele Folge (\d+) von Wolkenfuss Hörspiele auf Küche Lautsprecher\.", d.get("sagen") or "")
    ok("Antwort mit dem Namen loest aus: Folge auf dem genannten Player (shuffle_set, replace, add ...)",
       s == 200 and m and pl and pl[0][0] == "shuffle_set" and all(b["entity_id"] == "media_player.kueche_ma" for _, b in pl), (s, d, pl[:2]))
    s, d, _ = sprich(D["wahl"][1], "Spiel die Playlist Abendmusik")
    n0 = len(CALLS)
    # Freigabe entzogen, bevor geantwortet wird: der Player zaehlt nicht mehr
    fg_put(A, D["wahl"][0], anz(("Wohnzimmer", "media_player.wohnzimmer_ma")))
    s, d, _ = sprich(D["wahl"][1], "Bad Radio")
    ok("Freigabe zwischen Frage und Antwort entzogen: nichts gespielt", not plays(n0), (s, d))
    # strenge Ortsangabe wie bei Pause/weiter
    ok("erkennen: Ortsangabe streng - 'im/am' und 'in/auf/bei + Artikel' fest, ohne Artikel lose, Zahl-/Zeitwoerter nie ein Ort", (
        e("Spiel Mondlied im Keller")["ort_fest"] is True and e("Spiel Mondlied auf dem Küchenradio")["ort_fest"] is True
        and e("Spiel Mondlied auf Bad Radio")["ort"] == "Bad Radio" and e("Spiel Mondlied auf Bad Radio")["ort_fest"] is False
        and e("Spiel Mondlied in 5 Minuten")["ort"] == "" and e("Spiel Mondlied in 5 Minuten")["was"] == "Mondlied in 5 Minuten"
        and e("Spiel Alone in the Dark")["ort_fest"] is False and e("Spiel Mondlied bei 3")["ort"] == ""))
    r, n0 = lauf("kueche", anf("Die Testband", ort="Dachboden Lampe", roh="Die Testband auf Dachboden Lampe") | {"ort_fest": False})
    ok("Lose Ortsangabe ohne Treffer: 'nichts gefunden' statt 'nicht freigegeben', nichts gespielt", r["status"] == "kein_treffer" and not plays(n0), r)

    # 3355: Ort vorn im Satz, fuehrende Artikel vor Namen
    ok("erkennen (3355): Ort vorn - 'im Wohnzimmer die Testband', 'in der Kueche Mondlied', fest; hinten wie bisher", (
        e("spiel im Wohnzimmer die Testband")["ort"] == "Wohnzimmer" and e("spiel im Wohnzimmer die Testband")["was"] == "die Testband"
        and e("spiel im Wohnzimmer die Testband")["ort_fest"] is False and e("spiel im Wohnzimmer die Testband")["roh"] == "im Wohnzimmer die Testband"
        and e("spiel in der Küche Mondlied")["ort"] == "Küche" and e("spiel in der Küche Mondlied")["was"] == "Mondlied"
        and e("spiel im Wohnzimmer was von der Testband")["ort"] == "Wohnzimmer" and e("spiel im Wohnzimmer was von der Testband")["was"] == "Testband"
        and e("spiel die Testband im Wohnzimmer")["ort"] == "Wohnzimmer" and e("spiel die Testband im Wohnzimmer")["was"] == "die Testband"))
    ok("erkennen (3355): Ort vorn nur mit im/am bzw. in/auf/bei + Artikel (lose) - ohne Artikel, Zahl/Zeit, ohne Name dahinter kein Ort; vage Bitte mit Ort -> KI", (
        e("spiel in Küche Mondlied")["ort"] == "" and e("spiel in 5 Minuten Musik")["ort"] == ""
        and e("spiel im Wohnzimmer")["ort"] == "" and e("spiel im Wohnzimmer Musik") is None and e("spiel im Wohnzimmer etwas Ruhiges") is None
        and e("Spiel weiter")["art"] == "medien" and e("Spiel im Rausch der Zeit")["roh"] == "im Rausch der Zeit"))
    ok("erkennen (3355): Artikel vor Kuenstler abgestreift, voller Text als Rueckfall (Die Aerzte)", (
        e("spiel was von der Testband")["was"] == "Testband" and e("spiel was von der Testband")["was_voll"] == "der Testband"
        and e("Spiel Mondlied von der Testband")["kuenstler"] == "Testband" and e("Spiel Mondlied von der Testband")["was"] == "Mondlied"
        and e("Spiel Mondlied von der Testband")["kuenstler_voll"] == "der Testband"
        and e("spiel was von Die Ärzte")["was"] == "Ärzte" and e("spiel was von Die Ärzte")["was_voll"] == "Die Ärzte"
        and e("spiel Musik von den Toten Hosen")["was"] == "Toten Hosen" and "was_voll" not in e("spiel Musik von Nordwind")
        and e("Spiel die Testband")["was"] == "die Testband" and "was_voll" not in e("Spiel die Testband")))
    for satz_, soll_ in (("spiel im Wohnzimmer die Testband", "Die Testband"), ("spiel was von der Testband", "Die Testband"),
                         ("Spiel Mondlied von der Testband", "Mondlied")):
        a_ = e(satz_)
        r, n0 = lauf("kueche", dict(a_, ort=""))
        ok(f"3355: '{satz_}' findet {soll_} (Attrappe sucht Teilwort)", r["status"] == "ok" and r.get("titel") == soll_ and len(plays(n0)) == 1, (a_, r))
    # Ort vorn zaehlt nur, wenn er einen Player/Raum dieses Geraets trifft
    r, n0 = lauf("kueche", e("Spiel im Rausch der Zeit"))
    ok("3355: 'Spiel im Rausch der Zeit' (kein solcher Raum): kein 'nicht freigegeben', ehrlich nichts gefunden, nichts gespielt",
       r["status"] == "kein_treffer" and not plays(n0), r)
    r, n0 = lauf("garten", e("spiel im Wohnzimmer die Testband"))
    ok("3355: Ort vorn trifft einen Player des Geraets -> dort gespielt", r["status"] == "ok" and r["player"] == "Wohnzimmer" and len(plays(n0)) == 1, r)
    # Rueckfrage bei mehreren Playern merkt den Volltext-Rueckfall
    gemerkt = []
    raum_ki.MEDIEN.musik_merken = lambda dev_, a_, z_: gemerkt.append(a_)
    try:
        st_m = {"ende": time.monotonic() + 40, "sprache": "de", "gelesen": False}
        rm = raum_ki._spielen_schnell(dev("garten"), dict(anf("Testband", typ="kuenstler"), was_voll="der Testband", kuenstler_voll="der Die"), st_m)
    finally:
        del raum_ki.MEDIEN.musik_merken
    ok("3355: Rueckfrage 'Wo soll ich spielen' merkt was_voll/kuenstler_voll", len(gemerkt) == 1 and gemerkt[0].get("was_voll") == "der Testband"
       and gemerkt[0].get("kuenstler_voll") == "der Die", (rm, gemerkt))
    # haeufiges Restwort: die Band faellt bei der Suche nach dem abgestreiften Wort aus den ersten Treffern
    def lese_ich(dienst, d):
        if dienst != "search":
            return None
        if d["name"] == "Ich":
            return {"artists": [{"name": f"Ich Plus {i}", "uri": f"library://artist/{i}"} for i in range(8)]}
        if d["name"] == "Das Ich":
            return {"artists": [{"name": "Das Ich", "uri": "library://artist/ich"}]}
        return {}
    w_ = mu.waehlen(lese_ich, {"was": "Ich", "was_voll": "Das Ich", "typ": "kuenstler", "kuenstler": "", "folge": False})
    ok("3355: haeufiges Restwort ('Das Ich'): die Band wird trotzdem gefunden (zusaetzliche Suche mit vollem Text)",
       w_["status"] == "ok" and w_["c"]["name"] == "Das Ich", w_)
    w_ = mu.waehlen(lambda dienst, d: {"tracks": [{"name": "Mondlied", "uri": "library://track/1", "artists": [{"name": "!!!"}]}]} if dienst == "search" else None,
                    {"was": "Mondlied", "kuenstler": "Testband", "typ": "titel", "roh": "Mondlied von Testband"})
    ok("3355: Kuenstler-Filter 'X von Y': ein Kuenstlername ohne Buchstaben ('!!!') passt nicht auf alles", w_["status"] == "kein_treffer", w_)
    # Rueckfall: Name mit Artikel, Suche nach dem abgestreiften Wort findet nichts (Attrappe: Teilwort) -> voller Text
    r, n0 = lauf("kueche", anf("Ärzte", typ="kuenstler") | {"was_voll": "Die Testband"})
    ok("3355: Rueckfall auf den vollen Text, wenn der abgestreifte Name nichts findet", r["status"] == "ok" and r.get("titel") == "Die Testband" and len(plays(n0)) == 1, r)

    # --- Trockenlauf ---
    n0 = len(CALLS)
    ausg = []
    echt_spielen = raum_ki.HA.musik_spielen

    def verboten(*a, **kw):
        raise AssertionError("Trockenlauf darf nichts abspielen")
    raum_ki.HA.musik_spielen = verboten
    try:
        r = mu.trockenlauf(A, "Spiel eine Folge von Wolkenfuss Hörspiele", D["kueche"][0], rng=Fest(8), ausgabe=ausg.append)
    finally:
        raum_ki.HA.musik_spielen = echt_spielen
    text = "\n".join(ausg)
    ok("Trockenlauf: ruft keinen schreibenden Dienst (kein play_media, kein shuffle_set), nur Lesen/Template/Suche",
       r and r["status"] == "ok" and not schreibend(n0) and not fremde_posts(n0) and any("search" in p for _, p, _, _ in CALLS[n0:]), (fremde_posts(n0), schreibend(n0)))
    ok("Trockenlauf: Ausgabe mit Ziel-Player, Folgennummern und URIs in Reihenfolge, 'NICHT ausgefuehrt'",
       "Ziel-Player: Küche Lautsprecher" in text and "gewaehlt: Folge 8" in text and "Folgen in dieser Reihenfolge: 8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6" in text
       and text.count("play_media") == 11 and "shuffle_set aus (NICHT ausgefuehrt)" in text and "replace" in text and "add" in text
       and text.index("library://album/") < text.rindex("library://album/") and "es wurde nichts abgespielt" in text and "opensubsonic" not in text, text)
    uris_in = re.findall(r"library://album/\d+", text)
    erw_u = [next(x["uri"] for x in LIB if x["lib"] and x["name"] == f"Abenteuer {k}") for k in (8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6)]
    ok("Trockenlauf: URIs genau in der Reihenfolge der Folgen (8 bis 12, dann 1 bis 6)", uris_in == erw_u, (uris_in, erw_u))
    ok("Trockenlauf: nie Token, HA-Adresse oder entity_id in der Ausgabe", TOK_ADMIN not in text and TOK_USER not in text and U1 not in text and "media_player." not in text
       and str(P1) not in text, text[:300])
    ok("Trockenlauf stellt raum_ki.HA wieder her", raum_ki.HA.__class__.__name__ == "SagaHa")
    nur = mu._NurLesen(raum_ki.HA)
    bad = []
    for name in ("musik_spielen", "medien_befehl", "aktion", "medien", "zustand_aktion", "anzeige"):
        try:
            getattr(nur, name)
            bad.append(name)
        except RuntimeError:
            pass
    ok("_NurLesen: nur eingerichtet/musik_info/musik_lesen/bereiche; alles andere ist ein Fehler", not bad and callable(nur.musik_info) and callable(nur.musik_lesen), bad)
    for satz, erw in (("Spiel Mondlied", "Treffer: track"), ("Spiel Die Testband im Schlafzimmer", "Ergebnis: unbekannt"), ("Spiel Die Testband", "Ziel-Player: Küche Lautsprecher"),
                      ("Spiel Nichtvorhandenes Zeug", "Ergebnis: kein_treffer"), ("Mach das Licht an", "nicht als")):
        ausg = []
        n0 = len(CALLS)
        mu.trockenlauf(A, satz, D["kueche"][0], ausgabe=ausg.append)
        ok(f"Trockenlauf '{satz}': {erw}, nichts Schreibendes", erw in "\n".join(ausg) and not schreibend(n0), "\n".join(ausg)[:400])
    ausg = []
    n0 = len(CALLS)
    try:
        mu.trockenlauf(A, "Lautstärke 40", D["kueche"][0], ausgabe=ausg.append)
        fehler = None
    except Exception as ex:  # noqa: BLE001
        fehler = repr(ex)
    ok("Trockenlauf 'Lautstärke 40': kein Absturz, Ausgabe nennt volume_set bzw. Ergebnis, nichts Schreibendes",
       fehler is None and any("Erkannt: Medienbefehl \"lautstaerke\"" in x for x in ausg) and not schreibend(n0), (fehler, "\n".join(ausg)[:500]))
    ausg = []
    mu.trockenlauf(A, "Spiel Mondlied", None, ausgabe=ausg.append)
    ok("Trockenlauf: mehrere Displays ohne Angabe -> Liste zur Auswahl, nichts gerufen", any("Bitte ein Display waehlen" in x for x in ausg))

    # --- 3051 Befund 1: Raum = Name, wenn der Raum nicht getrennt gesetzt ist (Displays von vor 3056) ---
    wr = raum.wirksamer_raum
    ok("wirksamer_raum: Raum, sonst Name; der alte Standardname 'Raumdisplay' ist kein Raum (auch nicht mit Leerraum), mit Raum gilt der Raum",
       wr({"name": "Küche", "raum": ""}) == "Küche" and wr({"name": "Küche", "raum": "Bad"}) == "Bad" and wr({"name": raum.STANDARD_NAME, "raum": ""}) == ""
       and wr({"name": raum.STANDARD_NAME, "raum": "Bad"}) == "Bad" and wr(("  Küche  ", None)) == "Küche" and wr({"name": "", "raum": ""}) == ""
       and wr({}) == "" and wr({"name": "raumdisplay", "raum": ""}) == "raumdisplay", (wr({"name": "Küche", "raum": ""}), wr({"name": raum.STANDARD_NAME, "raum": ""})))
    alt = {"id": D["kueche"][0], "uid": A, "name": "Küche", "raum": "", "einstellungen": einst_of(D["kueche"][0])}
    n0 = len(CALLS)
    ps_alt, sicher_alt = raum_medien.im_raum(alt, raum_ki.medien_spieler(alt))
    ok("Display mit leerem Raum und Name 'Küche': im_raum findet die Player im Bereich Küche", sicher_alt and sorted(p["name"] for p in ps_alt) == ["Alt Box", "Küche Lautsprecher"],
       (ps_alt, sicher_alt))
    r = mu.spielen(alt, anf("Die Testband"))
    ok("Display ohne Raum, Name 'Küche': 'Spiel ...' waehlt ohne Rueckfrage den Player im Bereich Küche",
       r["status"] == "ok" and r["player"] == "Küche Lautsprecher" and len(plays(n0)) == 1, r)
    std = dict(alt, name=raum.STANDARD_NAME)
    ps_std, sicher_std = raum_medien.im_raum(std, raum_ki.medien_spieler(std))
    r = mu.spielen(std, anf("Die Testband"))
    ok("Standardname ohne Raum: kein Raum - im_raum unsicher und leer, 'Spiel ...' fragt nach statt zu raten", not sicher_std and ps_std == [] and r["status"] == "mehrere", (ps_std, r["status"]))
    ok("Kontext an das Modell nennt den wirksamen Raum (Name, wenn kein Raum gesetzt ist); Display-Feld bleibt der Name",
       '"raum": "Küche"' in raum_ki.kontext(alt, raum_ki.lage(alt), "de", "rid1") and '"raum": ""' in raum_ki.kontext(std, raum_ki.lage(std), "de", "rid2")
       and '"display": "Küche"' in raum_ki.kontext(alt, raum_ki.lage(alt), "de", "rid3"))
    ok("anzeigename bleibt unveraendert (Anzeige 'Name · Raum' nimmt den Namen NICHT als Raum)", raum.anzeigename("Küche", "") == "Küche" and raum.anzeigename("Küche", "Küche") == "")

    # --- 3051 Befund 2: Sprache - im echten Weg und im Trockenlauf ---
    def einst_setzen(did, **kv):
        e_ = dict(einst_of(did) or {})
        for k_, v_ in kv.items():
            if v_ is None:
                e_.pop(k_, None)
            else:
                e_[k_] = v_
        with connect() as c, c:
            c.execute("UPDATE raum_device SET einstellungen=? WHERE id=?", (json.dumps(e_), did))

    did_flur = D["flur"][0]
    i18n.set_lang("en")                                  # Kontext Englisch, wie im Trockenlauf ohne Anfrage
    try:
        for sp_, erw_ in (("de", "Antwort an die Person: Auf Apple TV kann ich keine Musik abspielen."), ("en", "Antwort an die Person: I can't play music on Apple TV.")):
            einst_setzen(did_flur, sprache=sp_)
            ausg = []
            mu.trockenlauf(A, "Spiel Die Testband" if sp_ == "de" else "Play Die Testband", did_flur, ausgabe=ausg.append)
            ok(f"Trockenlauf nimmt die Sprache des Displays ({sp_}), nicht die des Kontexts", erw_ in "\n".join(ausg) and f"Sprache {sp_}" in "\n".join(ausg), "\n".join(ausg))
        ok("Trockenlauf stellt die Sprache des Kontexts wieder her", i18n.get_lang() == "en")
        einst_setzen(did_flur, sprache=None)
        with connect() as c, c:
            c.execute("DELETE FROM user_kv WHERE uid=? AND k='lang'", (A,))
            c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?,?,?)", (A, "lang", "de"))
        from saga import core as _core
        _core._lang_cache.pop(A, None)
        ausg = []
        mu.trockenlauf(A, "Spiel Die Testband", did_flur, ausgabe=ausg.append)
        ok("Trockenlauf ohne Sprache am Display: Sprache des Kontos (de)", "Antwort an die Person: Auf Apple TV kann ich keine Musik abspielen." in "\n".join(ausg), "\n".join(ausg))
        ausg = []
        mu.trockenlauf(A, "Play Die Testband", did_flur, sprache="en", ausgabe=ausg.append)
        ok("Trockenlauf: ausdrueckliche sprache gilt auch fuer t()", "Antwort an die Person: I can't play music on Apple TV." in "\n".join(ausg), "\n".join(ausg))
        ausg = []
        ok("Trockenlauf: unbekannte Sprache -> Hinweis, nichts gerufen", mu.trockenlauf(A, "Spiel Die Testband", did_flur, sprache="xx", ausgabe=ausg.append) is None
           and any("Sprache unbekannt" in x for x in ausg))
    finally:
        i18n.set_lang("de")
        with connect() as c, c:
            c.execute("DELETE FROM user_kv WHERE uid=? AND k='lang'", (A,))
        _core._lang_cache.pop(A, None)
    # echter Weg: Sprache des Displays (Einstellung) gilt fuer Antwort und Rueckfrage, auch wenn die Anfrage deutsch kommt (Accept-Language de)
    einst_setzen(D["einer"][0], sprache="en")
    n0 = len(CALLS)
    s, d, _ = call("POST", "/api/raum/v1/sprache", D["einer"][1], {"text": "Play the playlist Abendmusik"})
    ok("Echter Weg (Display-Sprache en, Accept-Language de): Rueckfrage 'Soll ich ...' auf Englisch", s == 200 and d.get("sprache") == "en" and d.get("sagen") == "Should I play on Bad Radio?"
       and not plays(n0), (s, d))
    s, d, _ = call("POST", "/api/raum/v1/sprache", D["einer"][1], {"text": "Yes"})
    ok("Echter Weg: Antwort 'Yes' auf die Rueckfrage -> gespielt, Antwort englisch (raum_medien.antwort)", s == 200 and d.get("sagen") == "I'm playing the playlist Abendmusik on Bad Radio."
       and len(plays(n0)) == 1, (s, d))
    s, d, _ = call("POST", "/api/raum/v1/sprache", D["einer"][1], {"text": "Play Nichtvorhandenes Zeug"})
    ok("Echter Weg englisch: kein Treffer auf Englisch", s == 200 and "Dazu" not in (d.get("sagen") or "") and d.get("sprache") == "en" and d.get("sagen"), (s, d))
    einst_setzen(D["einer"][0], sprache=None)
    s, d, _ = call("POST", "/api/raum/v1/sprache", D["einer"][1], {"text": "Spiel die Playlist Abendmusik"})
    ok("Echter Weg: Display ohne Sprache -> Deutsch wie bisher", s == 200 and d.get("sagen") == "Soll ich auf Bad Radio spielen?", (s, d))

    # --- 3051 Befund 3: --ma (Annahme, nur im Trockenlauf) ---
    n0 = len(CALLS)
    ausg = []
    r = mu.trockenlauf(A, "Spiel eine Folge von Wolkenfuss Hörspiele", did_flur, rng=Fest(8), ausgabe=ausg.append)
    ok("Trockenlauf ohne --ma: Display mit nur Apple TV endet bei kein_ma (keine Suche)", r["status"] == "kein_ma" and not any("search" in p for _, p, _, _ in CALLS[n0:]), r)
    n0 = len(CALLS)
    ausg = []
    echt_spielen = raum_ki.HA.musik_spielen
    raum_ki.HA.musik_spielen = verboten
    try:
        r = mu.trockenlauf(A, "Spiel eine Folge von Wolkenfuss Hörspiele", did_flur, rng=Fest(8), ausgabe=ausg.append, ma=CE)
    finally:
        raum_ki.HA.musik_spielen = echt_spielen
    text = "\n".join(ausg)
    erw_u = [next(x["uri"] for x in LIB if x["lib"] and x["name"] == f"Abenteuer {k}") for k in (8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6)]
    ok("--ma: Annahme steht klar in der Ausgabe, Suche, Folgen-Erkennung und Reihenfolge (8 bis 12, dann 1 bis 6) werden gezeigt",
       r and r["status"] == "ok" and "Annahme: Apple TV ist KEIN Music-Assistant-Player" in text and "erkannte Folgen: 12" in text
       and "Folgen in dieser Reihenfolge: 8, 9, 10, 11, 12, 1, 2, 3, 4, 5, 6" in text and re.findall(r"library://album/\d+", text) == erw_u and "(NICHT ausgefuehrt)" in text
       and any("search" in p for _, p, _, _ in CALLS[n0:]), text)
    ok("--ma: nie play_media, shuffle_set oder ein anderer schreibender Dienst; nur GET/Template/Suche; keine Kennung in der Ausgabe",
       not schreibend(n0) and not fremde_posts(n0) and CE not in text and "media_player." not in text and TOK_ADMIN not in text, (schreibend(n0), fremde_posts(n0)))
    ok("--ma: ziel_waehlen und raum_ki.HA sind danach wieder die echten (die Annahme gibt es nur im Trockenlauf)",
       mu.ziel_waehlen.__name__ == "ziel_waehlen" and raum_ki.HA.__class__.__name__ == "SagaHa")
    r, n0 = lauf("flur", anf("Die Testband"))
    ok("Echter Weg unveraendert: Display mit nur Apple TV -> kein_ma, nichts gesucht, nichts gespielt", r["status"] == "kein_ma" and not plays(n0)
       and not any("search" in p for _, p, _, _ in CALLS[n0:]), r)
    ausg = []
    ok("--ma mit ungueltigem Wert (Player-Name statt config_entry_id) -> Hinweis, nichts gerufen",
       mu.trockenlauf(A, "Spiel Die Testband", did_flur, ma="media_player.x y", ausgabe=ausg.append) is None and any("--ma erwartet" in x for x in ausg))
    ausg = []
    r = mu.trockenlauf(A, "Spiel Die Testband", D["kueche"][0], ma=CE, ausgabe=ausg.append)
    ok("--ma mit echtem MA-Player im Raum: keine Annahme noetig, nichts davon in der Ausgabe", r["status"] == "ok" and "Annahme" not in "\n".join(ausg), ausg)
    # Pruefung 3051: --ma nimmt auch die entity_id eines Music-Assistant-Players (nur im Trockenlauf lesend per Template aufgeloest)
    n0 = len(CALLS)
    ausg = []
    echt_spielen = raum_ki.HA.musik_spielen
    raum_ki.HA.musik_spielen = verboten
    try:
        r = mu.trockenlauf(A, "Spiel eine Folge von Wolkenfuss Hörspiele", did_flur, rng=Fest(8), ausgabe=ausg.append, ma="media_player.kueche_ma")
    finally:
        raum_ki.HA.musik_spielen = echt_spielen
    text = "\n".join(ausg)
    ok("--ma mit entity_id eines MA-Players: per Template aufgeloest, dieselbe Annahme und Reihenfolge; nur lesend; keine Kennung in der Ausgabe",
       r and r["status"] == "ok" and "Annahme:" in text and "Folgen in dieser Reihenfolge: 8, 9, 10, 11, 12" in text
       and not schreibend(n0) and not fremde_posts(n0) and CE not in text and "media_player." not in text and TOK_ADMIN not in text
       and any(p == "/api/template" and "config_entry_id('media_player.kueche_ma')" in b for _, p, _, b in CALLS[n0:]), text)
    for eid_ in ("media_player.atv", "media_player.gibtsnicht"):
        n0 = len(CALLS)
        ausg = []
        ok(f"--ma mit entity_id ohne Music Assistant ({eid_}) -> Hinweis, keine Suche, nichts geschrieben",
           mu.trockenlauf(A, "Spiel Die Testband", did_flur, ma=eid_, ausgabe=ausg.append) is None
           and any("gehoert nicht zu Music Assistant" in x for x in ausg) and not any("search" in p for _, p, _, _ in CALLS[n0:])
           and not fremde_posts(n0) and not any("media_player." in x for x in ausg), ausg)
    n0 = len(CALLS)
    ausg = []
    ok("--ma: entity_id mit Template-Zeichen wird abgewiesen, bevor HA gefragt wird",
       mu.trockenlauf(A, "Spiel Die Testband", did_flur, ma="media_player.x') }}{{ states('y", ausgabe=ausg.append) is None
       and any("--ma erwartet" in x for x in ausg) and len(CALLS) == n0, ausg)

    # --- Datenschutz ---
    sicher = [a for a in ANTWORTEN if a]
    ok(f"Antworten an Displays ({len(sicher)}): kein Token, keine HA-Adresse, keine entity_id",
       sicher and not any(U1 in a or TOK_ADMIN in a or TOK_USER in a or "media_player." in a for a in sicher))
    f1.shutdown()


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
    for u, n in ((A, "Raum Musik A"), (BB, "Raum Musik B")):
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
    print(f"\nRAUMDISPLAY-MUSIK {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
