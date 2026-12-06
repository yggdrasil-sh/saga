"""Raumdisplay: vollwertiger Player der Kachel "Jetzt laeuft" (Bugs-DB 3128, Nachtrag Vollbild-Player).

Prueft (HTTP gegen HK_TEST_BASE, dazu im Prozess dieselben Module gegen dieselbe Datenbank; HA-Attrappe auf Loopback im Testprozess).
Die Attrappe bildet die echten Attribute des Music-Assistant-Spiegels nach (HA 2026.11 / MA 2.10, supported_features 7796287) und die
Antwort von music_assistant.get_queue - in zwei Auspraegungen: HA 2026.11 (nur current_item/next_item, limit gibt 400) und
HA 2026.12 (limit/offset, ganze Liste). Ein echtes Music Assistant steht nicht dahinter: ob es seek, shuffle und repeat wirklich
ausfuehrt, belegt nur der Handtest am Geraet.
- /zustand: kann (nur was supported_features erlaubt; Spulen nur mit bekannter Position; zurueck/weiter nur mit Warteschlange),
  zufall, wiederholen, position_zeit, deckel (nachts), als_naechstes (HA 2026.11: hoechstens der naechste Titel; 2026.12: Liste; limit
  nach einem 400 eine Stunde nicht mehr versucht; nur bei spielendem/pausiertem Player; nie Token oder Adresse).
- Befehle: spulen/zufall/wiederholen/lautstaerke an den Spiegel (media_seek, shuffle_set, repeat_set, volume_set), Werte geprueft,
  Faehigkeit geprueft (409 ohne HA-Aufruf), Lautstaerke nachts gekappt (gedeckelt: true), fremde Player nie gekappt; es gibt keinen
  Sprung-Befehl.
- Sprache: "Zeig den Player", "Player schliessen", "Vollbild lassen" (de/en/es) -> Display-Aktion, kein HA-Aufruf; ohne Player an der KI.
Wegwerf-Konten rpl-*, raeumt auf, stellt allowed_hosts und raum wieder her."""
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
PW = "Raum-Player-123"
A, BB = "rpl-anna", "rpl-bert"
TOK_ADMIN = "pltest-admin-" + secrets.token_hex(24)
TOK_USER = "pltest-user-" + secrets.token_hex(24)
res = []
EIGEN_BITS = 152077                                      # echte supported_features des Display-Players (ohne Weiter/Zurueck)
MA_BITS = 7796287                                        # echte supported_features des MA-Spiegels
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
    c.close()
    if raw_ok:
        return r.status, raw, None
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}, raw.decode("utf-8", "replace")


def code(d):
    return d.get("code") if isinstance(d, dict) else None


# --- HA-Attrappe -------------------------------------------------------------------------------------------------------
STATES, CALLS = {}, []                                   # CALLS: (methode, pfad, tokenart, body)
BEREICHE = {}                                            # entity_id -> HA-Bereich (nur mit Admin-Token lesbar)
MODUS = {"tot": False, "limit": False}
QUEUE = {}                                               # entity_id -> Antwort von get_queue (alle = Titel fuer limit/offset)
JETZT = lambda: time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())  # noqa: E731


def st(eid, state="on", **attr):
    return {"entity_id": eid, "state": state, "attributes": attr, "last_changed": "2026-12-04T10:00:00+00:00"}


def eigen(eid, name, did, state="idle", vol=0.17, **kw):
    """Der Display-Player der Integration (Plattform saga)."""
    return st(eid, state, friendly_name=name, saga_display=str(did), supported_features=EIGEN_BITS, volume_level=vol, is_volume_muted=False, **kw)


def spiegel(eid, name, queue, state="playing", vol=0.17, **kw):
    """Der Music-Assistant-Spiegel (Plattform music_assistant)."""
    a = dict(friendly_name=name, supported_features=MA_BITS, mass_player_type="player", active_queue=queue, app_id="music_assistant",
             source="Music Assistant Queue", volume_level=vol, is_volume_muted=False, device_class="speaker",
             media_title="Threatened", media_artist="Michael Jackson", media_album_name="Invincible", media_duration=200,
             media_position=50, media_position_updated_at=JETZT(),
             entity_picture="https://cdn.example.test/cover/%s.jpg" % eid,      # wie im echten HA: absolut (nie geholt), dazu lokal
             entity_picture_local="/api/media_player_proxy/%s?token=abc&cache=1" % eid)
    a.update(kw)
    return st(eid, state, **a)


def setze(*liste):
    STATES.clear()
    for s in liste:
        STATES[s["entity_id"]] = s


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
            return self._send(200, {"version": "2026.11.3", "latitude": 52.0, "location_name": "Test"})
        if m == "POST" and p == "/api/template":
            if art != "admin":
                return self._send(401, {"message": "401: Unauthorized"})
            tpl = json.loads(body or b"{}").get("template", "")
            d = {e: BEREICHE.get(e, "") for e in STATES if f"'{e}'" in tpl}
            return self._send(200, json.dumps(d).encode(), "text/plain")
        if m == "GET" and p == "/api/states":
            return self._send(200, list(STATES.values()))
        if m == "GET" and p.startswith("/api/states/"):
            s = STATES.get(p[len("/api/states/"):])
            return self._send(200, s) if s else self._send(404, {"message": "Entity not found."})
        if m == "POST" and p.startswith("/api/services/music_assistant/get_queue"):
            b = json.loads(body or b"{}")
            if ("limit" in b or "offset" in b) and not MODUS.get("limit"):
                return self._send(400, {"message": "extra keys not allowed @ data['limit']"})
            q = QUEUE.get(b.get("entity_id"))
            if q is None:
                return self._send(500, {"message": "no_active_queue"})
            r = {k: v for k, v in q.items() if k != "alle"}
            if "limit" in b:
                r["queue_items"] = q["alle"][b.get("offset", 0):b.get("offset", 0) + b["limit"]]
            return self._send(200, {"changed_states": [], "service_response": {b["entity_id"]: r}})
        if m == "POST" and p.startswith("/api/services/"):
            return self._send(200, [])
        if m == "GET" and p.startswith("/api/media_player_proxy/"):
            return self._send(200, PNG, "image/png")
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


def ziele(sv):
    return [json.loads(c[3]).get("entity_id") for c in sv]


# --- Hilfen ------------------------------------------------------------------------------------------------------------
def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rpl-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rpl-%'")


def hosts(extra):
    auth.save_setting("allowed_hosts", ", ".join([h for h in (BASE_HOSTS, extra) if h]))
    time.sleep(5.6)


def frisch(server=False):
    """Alle Zwischenspeicher im Testprozess leeren (Karte der eigenen Player, gelesene Zustaende, Bereiche, Pause); server=True:
    zusaetzlich so lange warten, bis die des Servers (SAGA_RAUM_EIGEN_S, SAGA_RAUM_MEDIEN_LESEN_S) abgelaufen sind."""
    from saga import raum_ha, raum_medien
    if server:
        time.sleep(1.3)
    raum_ha.eigen_vergessen()
    with raum_medien._lock:
        raum_medien._werte.clear()
        raum_medien._pause.clear()
        raum_medien._bereich.clear()
        raum_medien._bereich_aus.clear()


def dev_von(uid, did, name="Kueche", raum="Küche"):
    return {"id": did, "uid": uid, "name": name, "raum": raum, "einstellungen": {}}


def de(fn, *a, **kw):
    from saga import i18n
    tok = i18n.set_lang("de")
    try:
        return fn(*a, **kw)
    finally:
        i18n._cur.reset(tok)


def sprich(tok, text):
    return call("POST", "/api/raum/v1/sprache", tok, {"text": text, "sprache": "de"})


def kachel(tok):
    s, d, _ = call("GET", "/api/raum/v1/zustand?kann=ha,medien", tok)
    return s, d.get("medien") or []


def stimme(dev, befehl, **kw):
    from saga import raum_medien
    frisch_lesen()
    return de(raum_medien.steuern, dev, befehl, **kw)


def frisch_lesen():
    from saga import raum_medien
    with raum_medien._lock:
        raum_medien._werte.clear()



def frisch_q():
    """Zwischenspeicher fuer "Als Naechstes" und das Limit-Merkmal leeren (im Testprozess)."""
    from saga import raum_ha, raum_medien
    frisch()
    with raum_medien._lock:
        raum_medien._queue.clear()
    raum_ha._kein_limit.clear()


def titel(n, i):
    # wie Music Assistant (QueueItem.from_media_item): der Name des Eintrags ist "Kuenstler - Titel", der Titel steht in media_item.name
    return {"queue_item_id": f"q{i}", "name": f"Band {n} - Lied {n}", "duration": 180,
            "media_item": {"media_type": "track", "uri": f"library://track/{i}", "name": f"Lied {n}", "version": "", "image": "http://ma.example.test/img",
                           "artists": [{"media_type": "artist", "uri": "library://artist/1", "name": f"Band {n}", "version": "", "image": None}]}}


def ma_queue(idx, n_gesamt, mit_alle=True):
    alle = [titel(i, i) for i in range(n_gesamt)]
    q = {"queue_id": "x", "active": True, "name": "Küche", "items": n_gesamt, "shuffle_enabled": False, "repeat_mode": "off",
         "current_index": idx, "elapsed_time": 50, "current_item": alle[idx], "next_item": alle[idx + 1] if idx + 1 < n_gesamt else None}
    if mit_alle:
        q["alle"] = alle
    return q


# --- Ablauf ------------------------------------------------------------------------------------------------------------
def run():
    from saga import raum, raum_bruecke, raum_ha, raum_ha_display, raum_ki, raum_medien, raum_schnell
    assert raum_ha_display.router is not None
    f1 = start_fake()
    U1 = f"http://127.0.0.1:{f1.server_port}"
    hosts(f"127.0.0.1:{f1.server_port}")
    s, d, _ = call("PUT", "/api/settings/ha", A, {"url": U1, "token": TOK_ADMIN})
    ok("HA-Anbindung Anna", s == 200 and d.get("eingerichtet") is True, (s, d))
    did, dtok = raum.anlegen(A, "Kueche", "Küche")
    did_w, dtok_w = raum.anlegen(A, "Wohnzimmer", "Wohnzimmer")
    dev = dict(dev_von(A, did), kann=frozenset({"ha", "medien"}))
    K, KU = "media_player.kueche", "media_player.kuche"

    # --- Kachel: Felder und Faehigkeiten --------------------------------------------------------------------------------
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, shuffle=False, repeat="all"))
    QUEUE.clear()
    QUEUE[KU] = ma_queue(3, 8)
    MODUS["limit"] = False                                   # HA 2026.11.3: get_queue kennt limit nicht
    frisch_q()
    m = raum_medien.zustand_medien(dev)["medien"]
    p = m[0] if m else {}
    ok("Kachel (MA-Spiegel): kann = alle sechs Faehigkeiten in fester Reihenfolge",
       len(m) == 1 and p["kann"] == ["zurueck", "weiter", "spulen", "zufall", "wiederholen", "lautstaerke"], m)
    ok("zufall False, wiederholen 'alle' (HA 'all'), position_zeit gesetzt, deckel None (Tag)",
       p["zufall"] is False and p["wiederholen"] == "alle" and abs(p["position_zeit"] - time.time()) < 5 and p["deckel"] is None
       and p["position"] is not None and p["dauer"] == 200, p)
    ok("HA 2026.11.3: als_naechstes hat genau den naechsten Titel (nur next_item), ohne Cover, ohne Adresse",
       p["als_naechstes"] == [{"titel": "Lied 4", "kuenstler": "Band 4", "cover": ""}], p["als_naechstes"])
    gq = [c for c in CALLS if "get_queue" in c[1]]
    mit_limit = [c for c in gq if '"limit"' in c[3]]
    ok("get_queue: einmal ohne Argumente, einmal mit limit (400), danach merkt sich Saga das Fehlen", len(gq) == 2 and len(mit_limit) == 1, [c[3] for c in gq])
    with raum_medien._lock:
        raum_medien._queue.clear()
    raum_medien.zustand_medien(dev)
    gq2 = [c for c in CALLS if "get_queue" in c[1]]
    ok("... und fragt eine Stunde lang nicht mehr mit limit", len(gq2) == 3 and len([c for c in gq2 if '"limit"' in c[3]]) == 1, [c[3] for c in gq2])
    ok("get_queue trifft nur den Spiegel, nie den Display-Player", all(json.loads(c[3])["entity_id"] == KU for c in gq2) and
       all("return_response" in c[1] for c in gq2))
    # Eintrag ohne media_item (z. B. Radio): dann ist der Name des Eintrags der Titel
    QUEUE[KU] = ma_queue(3, 8)
    QUEUE[KU]["next_item"] = {"queue_item_id": "r1", "name": "Radio Beispiel", "duration": None, "media_item": None}
    frisch_q()
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("Eintrag ohne media_item (Radio): Titel = Name des Eintrags, ohne Kuenstler",
       p["als_naechstes"] == [{"titel": "Radio Beispiel", "kuenstler": "", "cover": ""}], p["als_naechstes"])
    QUEUE[KU] = ma_queue(3, 8)

    # HA 2026.12: ganze Liste
    MODUS["limit"] = True
    frisch_q()
    n0 = len(CALLS)
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("HA 2026.12: als_naechstes ist die Liste ab dem Titel nach dem laufenden (4 Titel, Reihenfolge)",
       [x["titel"] for x in p["als_naechstes"]] == ["Lied 4", "Lied 5", "Lied 6", "Lied 7"] and p["als_naechstes"][0]["kuenstler"] == "Band 4", p["als_naechstes"])
    ok("... mit offset = current_index + 1", any(json.loads(c[3]).get("offset") == 4 and json.loads(c[3]).get("limit") == raum_ha.QUEUE_MAX for c in CALLS[n0:] if "get_queue" in c[1]))
    QUEUE[KU] = ma_queue(7, 8)
    frisch_q()
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("letzter Titel der Warteschlange: leere Liste (kein Fehler)", p["als_naechstes"] == [], p["als_naechstes"])
    QUEUE.clear()
    frisch_q()
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("keine aktive Warteschlange (HA-Fehler): leere Liste, die Kachel bleibt", p["als_naechstes"] == [] and p["titel"] == "Threatened", p)

    # Fehler: laenger leer zwischengespeichert, kein erneuter Aufruf innerhalb der Frist (haelt /zustand nicht auf)
    QUEUE.clear()
    frisch_q()
    raum_medien.zustand_medien(dev)
    n_gq = len([c for c in CALLS if "get_queue" in c[1]])
    QUEUE[KU] = ma_queue(1, 4)
    with raum_medien._lock:
        t0, werte, gut = raum_medien._queue[(A, KU)]
        raum_medien._queue[(A, KU)] = (t0 - 10.0, werte, gut)          # laenger als QUEUE_S her, aber weit unter QUEUE_FEHLER_S
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("Fehler (keine Warteschlange): 10 s spaeter noch leer aus dem Zwischenspeicher, kein neuer get_queue-Aufruf",
       p["als_naechstes"] == [] and len([c for c in CALLS if "get_queue" in c[1]]) == n_gq, p["als_naechstes"])
    ok("... die Gesamtfrist fuer die Warteschlange ist 3 s", raum_medien.QUEUE_FRIST_S == 3.0 and raum_medien.QUEUE_FEHLER_S >= 10)

    # nur bei spielendem oder pausiertem Player
    QUEUE[KU] = ma_queue(1, 4)
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, state="idle"))
    frisch_q()
    n0 = len(CALLS)
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("idle: keine Liste und keine Anfrage an die Warteschlange", p["als_naechstes"] == [] and not [c for c in CALLS[n0:] if "get_queue" in c[1]], p)
    # 3191: Karussell - der eigene Lautsprecher traegt eigen=true; im Leerlauf kommt der letzte Titel nur, wenn HA ihn noch meldet
    ok("3191: idle - eigen true, Titel/Cover so, wie HA sie im Leerlauf meldet (Saga merkt sich nichts dazu)",
       p["eigen"] is True and p["zustand"] == "idle" and p["titel"] == "Threatened" and p["cover"] != "", p)
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, state="idle", media_title=None, media_artist=None, media_album_name=None,
                                         entity_picture=None, entity_picture_local=None))
    frisch_q()
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("3191: idle ohne Titel bei HA - eigen true, Titel und Cover leer (kein erfundener Stand)",
       p["eigen"] is True and p["titel"] == "" and p["cover"] == "", p)
    ok("3191: nicht erreichbar - eigen bleibt erhalten (true beim eigenen, false sonst)",
       raum_medien._ansicht({"id": "x1", "name": "X", "eigen": True}, None)["eigen"] is True
       and raum_medien._ansicht({"id": "x2", "name": "Y"}, None)["eigen"] is False)
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, state="paused"))
    frisch_q()
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("pausiert: Liste da", len(p["als_naechstes"]) == 2, p["als_naechstes"])

    # Faehigkeiten nur aus supported_features
    SEEK, SHUF, REP, VOL = 2, 32768, 262144, 4
    for name, bits, erwartet in (("ohne Spulen", MA_BITS & ~SEEK, ["zurueck", "weiter", "zufall", "wiederholen", "lautstaerke"]),
                                 ("ohne Zufall und Wiederholen", MA_BITS & ~SHUF & ~REP, ["zurueck", "weiter", "spulen", "lautstaerke"]),
                                 ("ohne Lautstaerke", MA_BITS & ~VOL, ["zurueck", "weiter", "spulen", "zufall", "wiederholen"]),
                                 ("nur Pause", 1, [])):
        setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, supported_features=bits))
        frisch_q()
        p = raum_medien.zustand_medien(dev)["medien"][0]
        ok(f"kann {name}: {erwartet}", p["kann"] == erwartet, p["kann"])
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, media_position=None, media_position_updated_at=None))
    frisch_q()
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("ohne bekannte Position kein Spulen (und position None)", "spulen" not in p["kann"] and p["position"] is None and p["position_zeit"] is None, p)
    setze(eigen(K, "Küche", did, state="playing"))
    frisch_q()
    n0 = len(CALLS)
    p = raum_medien.zustand_medien(dev)["medien"][0]
    ok("ohne Spiegel (nur die eigene Entitaet): kein zurueck/weiter, keine Liste, keine Anfrage an die Warteschlange",
       "zurueck" not in p["kann"] and "weiter" not in p["kann"] and p["als_naechstes"] == [] and not [c for c in CALLS[n0:] if "get_queue" in c[1]], p)

    # --- Befehle ----------------------------------------------------------------------------------------------------------
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K))
    frisch_q(); frisch(True)
    MID = "saga-eigen"

    def post(cmd, body=None, tok=None):
        time.sleep(1.2)                                       # Rate-Limit der schreibenden Aufrufe je Display
        n0 = len(CALLS)
        s, d, _ = call("POST", f"/api/raum/v1/medien/{MID}/befehl", tok or dtok, dict({"befehl": cmd}, **(body or {})))
        return s, d, services(n0)

    s, d, sv = post("spulen", {"sek": 123.4})
    b = json.loads(sv[0][3]) if sv else {}
    ok("spulen {sek}: media_seek an den Spiegel mit seek_position", s == 200 and len(sv) == 1 and sv[0][1].endswith("/media_seek")
       and b == {"entity_id": KU, "seek_position": 123.4}, (s, d, sv))
    s, d, sv = post("spulen", {"sek": 99999})
    ok("spulen hinter das Ende: auf die Dauer (200 s) begrenzt", s == 200 and json.loads(sv[0][3])["seek_position"] == 200, (s, d, sv))
    s, d, sv = post("zufall", {"an": True})
    ok("zufall {an: true}: shuffle_set shuffle=true", s == 200 and sv[0][1].endswith("/shuffle_set") and json.loads(sv[0][3]) == {"entity_id": KU, "shuffle": True}, (s, d, sv))
    for modus, ha in (("aus", "off"), ("alle", "all"), ("titel", "one")):
        s, d, sv = post("wiederholen", {"modus": modus})
        ok(f"wiederholen {modus}: repeat_set repeat={ha}", s == 200 and sv[0][1].endswith("/repeat_set")
           and json.loads(sv[0][3]) == {"entity_id": KU, "repeat": ha}, (s, d, sv))
    s, d, sv = post("lautstaerke", {"wert": 0.2})
    ok("lautstaerke 0.2 am Tag: volume_set 0.2, nicht gedeckelt", s == 200 and sv[0][1].endswith("/volume_set") and json.loads(sv[0][3])["volume_level"] == 0.2
       and "gedeckelt" not in d and d.get("lautstaerke") == 0.2, (s, d, sv))
    s, d, sv = post("lautstaerke", {"wert": 1})
    ok("lautstaerke 1.0 am Tag: bleibt 1.0", s == 200 and json.loads(sv[0][3])["volume_level"] == 1.0 and "gedeckelt" not in d, (s, d, sv))
    ok("alle Befehle gingen an den Spiegel, nie an den Display-Player", K not in ziele(services()))

    # ungueltige Werte: 400 und kein HA-Aufruf
    for cmd, body in (("spulen", {}), ("spulen", {"sek": -1}), ("spulen", {"sek": "10"}), ("spulen", {"sek": True}), ("spulen", {"sek": 1e9}),
                      ("zufall", {}), ("zufall", {"an": "ja"}), ("zufall", {"an": 1}), ("wiederholen", {"modus": "immer"}), ("wiederholen", {}),
                      ("lautstaerke", {}), ("lautstaerke", {"wert": 1.5}), ("lautstaerke", {"wert": -0.1}), ("lautstaerke", {"wert": "0.5"}),
                      ("springen", {"nr": 3}), ("springen", {}), ("abspielen_ab", {})):
        s, d, sv = post(cmd, body)
        ok(f"{cmd} {body}: 400, kein HA-Aufruf", s == 400 and not sv, (s, d, sv))
    s, d, _ = call("POST", f"/api/raum/v1/medien/{MID}/befehl", dtok_w, {"befehl": "zufall", "an": True})
    ok("ein anderes Display kennt die Kennung nicht (404)", s == 404, (s, d))

    # Faehigkeit fehlt -> 409 und kein HA-Aufruf
    for cmd, body, bits in (("spulen", {"sek": 5}, MA_BITS & ~SEEK), ("zufall", {"an": True}, MA_BITS & ~SHUF),
                            ("wiederholen", {"modus": "alle"}, MA_BITS & ~REP), ("lautstaerke", {"wert": 0.3}, MA_BITS & ~VOL)):
        setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, supported_features=bits))
        frisch(True)
        s, d, sv = post(cmd, body)
        ok(f"{cmd} ohne Faehigkeit: 409 raum_medien_nicht_unterstuetzt, kein Dienst", s == 409 and code(d) == "raum_medien_nicht_unterstuetzt" and not sv, (s, d, sv))
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, media_position=None, media_position_updated_at=None))
    frisch(True)
    s, d, sv = post("spulen", {"sek": 5})
    ok("spulen ohne bekannte Position: 409, kein Dienst", s == 409 and not sv, (s, d, sv))
    setze(eigen(K, "Küche", did, state="playing"))
    frisch(True)
    s, d, sv = post("zufall", {"an": True})
    ok("ohne Spiegel: Zufall nicht moeglich (409), nie ein Aufruf", s == 409 and not sv, (s, d, sv))

    # --- Nacht: Deckel -------------------------------------------------------------------------------------------------
    orig = raum_bruecke._stunde
    try:
        setze(eigen(K, "Küche", did, vol=0.17), spiegel(KU, "Küche", K, vol=0.17))
        frisch_q(); frisch(True)
        raum_bruecke._stunde = lambda: 23
        p = raum_medien.zustand_medien(dev)["medien"][0]
        ok("nachts: /zustand nennt den Deckel 0.25", p["deckel"] == 0.25, p["deckel"])
        for wert, soll, ged in ((0.8, 0.25, True), (0.25, 0.25, False), (0.2, 0.2, False), (1.0, 0.25, True)):
            n0 = len(CALLS)
            frisch(True)
            r = de(raum_medien.befehl, dev, MID, {"befehl": "lautstaerke", "wert": wert})
            d = json.loads(r.body)
            sv = services(n0)
            ok(f"nachts lautstaerke {wert}: gesetzt {soll}, gedeckelt={ged}",
               r.status_code == 200 and json.loads(sv[0][3])["volume_level"] == soll and d.get("lautstaerke") == soll and (d.get("gedeckelt") is True) == ged,
               (r.status_code, d, sv))
        # fremder Player (nicht der eigene Lautsprecher): nie gekappt
        BEREICHE["media_player.musik"] = "Wohnzimmer"
        setze(st("media_player.musik", "playing", friendly_name="Musik", supported_features=MA_BITS, volume_level=0.5, media_title="X", media_position=5,
                 media_duration=100, media_position_updated_at=JETZT()))
        freig = {"ha_anzeigen": [{"id": "m1", "name": "Musik", "entity_id": "media_player.musik"}]}
        with connect() as c, c:
            c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?", (json.dumps(freig), did_w))
        frisch(True)
        dev_w = dict(dev_von(A, did_w, "Wohnzimmer", "Wohnzimmer"), einstellungen=freig, kann=frozenset({"ha", "medien"}))
        n0 = len(CALLS)
        r = de(raum_medien.befehl, dev_w, "m1", {"befehl": "lautstaerke", "wert": 0.9})
        sv = services(n0)
        p = raum_medien.zustand_medien(dev_w)["medien"][0]
        ok("fremder Player nachts: Lautstaerke 0.9 unveraendert, kein Deckel, kein gedeckelt, deckel None",
           r.status_code == 200 and json.loads(sv[0][3])["volume_level"] == 0.9 and "gedeckelt" not in json.loads(r.body) and p["deckel"] is None, (r.status_code, sv, p))
        ok("3191: fremder Player hat eigen false", p["eigen"] is False, p)
    finally:
        raum_bruecke._stunde = orig

    # --- 3191: eigen ueber /zustand (HTTP), eigener Lautsprecher neben einem freigegebenen Player ----------------------------
    freig = {"ha_anzeigen": [{"id": "m1", "name": "Musik", "entity_id": "media_player.musik"}]}
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?", (json.dumps(freig), did))
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K),
          st("media_player.musik", "playing", friendly_name="Musik", supported_features=MA_BITS, volume_level=0.5, media_title="X"))
    frisch(True)
    s, ms = kachel(dtok)
    ok("3191: /zustand - zwei Player, eigen genau beim eigenen Lautsprecher (bool), Reihenfolge wie bisher (Freigaben, dann eigener)",
       s == 200 and [(x["id"], x["eigen"]) for x in ms] == [("m1", False), (MID, True)], (s, ms))
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) - 'ha_anzeigen' WHERE id=?", (did,))

    # --- Sprache: Display-Aktionen ---------------------------------------------------------------------------------------
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K))
    frisch(True)
    for text, sprache, aktion, satz in (("Zeig den Player", "de", "zeigen", "Hier ist der Player."),
                                        ("Player schließen", "de", "schliessen", "Der Player ist zu."),
                                        ("Vollbild lassen", "de", "festhalten", "Ich lasse den Player offen."),
                                        ("Player anlassen", "de", "festhalten", "Ich lasse den Player offen."),
                                        ("Cover anzeigen", "de", "festhalten", "Ich lasse den Player offen."),
                                        ("Show the player", "en", "zeigen", "Here is the player."),
                                        ("Close the player", "en", "schliessen", "The player is closed."),
                                        ("Muestra el reproductor", "es", "zeigen", "Aquí está el reproductor.")):
        did_t, tok_t = raum.anlegen(A, "Kueche p " + text[:6], "Küche")
        setze(eigen(K, "Küche", did_t), spiegel(KU, "Küche", K))
        frisch(True)
        n0 = len(CALLS)
        s, d, _ = call("POST", "/api/raum/v1/sprache", tok_t, {"text": text, "sprache": sprache, "kann": ["nachlesen", "player"]})
        ok(f"Sprache {text!r}: Display-Aktion player/{aktion}, Antwort '{satz}', kein HA-Dienst, kein Modell",
           s == 200 and d.get("client_actions") == [{"art": "player", "aktion": aktion}] and d.get("sagen") == satz and not services(n0)
           and d.get("schnellweg") is True, (s, d))
    did_a, tok_a = raum.anlegen(A, "Kueche alt", "Küche")
    setze(eigen(K, "Küche", did_a), spiegel(KU, "Küche", K))
    frisch(True)
    for kk in (None, ["nachlesen"]):
        s, d, _ = call("POST", "/api/raum/v1/sprache", tok_a, {"text": "Zeig den Player", "sprache": "de", **({"kann": kk} if kk else {})})
        ok(f"altes Display (kann={kk}): keine Display-Aktion player, kein Schnellweg-Satz 'Hier ist der Player.'",
           not any(a.get("art") == "player" for a in (d.get("client_actions") or [])) and d.get("sagen") != "Hier ist der Player.", (s, d))
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K))
    frisch(True)
    ok("Erkennung: 'Zeig den Player im Wohnzimmer' und 'Zeig mir die Liste' sind kein Player-Satz",
       raum_schnell.erkennen("Zeig den Player im Wohnzimmer") is None and (raum_schnell.erkennen("Zeig mir die Liste") or {}).get("art") != "player")
    ok("Erkennung: Pause und 'Spiel Cover' bleiben, was sie waren",
       raum_schnell.erkennen("Pause")["art"] == "medien" and raum_schnell.erkennen("Spiel Cover")["art"] == "spielen")
    setze()                                                  # keine Player an diesem Display
    frisch(True)
    st_ = {"aktionen": [], "karten": [], "text": "x", "sprache": "de"}
    r = raum_ki.schnell_ausfuehren(dict(dev_von(A, did_w), kann=frozenset({"ha"}), einstellungen={}), {"art": "player", "aktion": "zeigen"}, st_)
    ok("ohne Player an diesem Display: keine Aktion, der Satz geht an die KI (None)", r is None and st_["aktionen"] == [], (r, st_))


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
    auth.create_user(A, PW, "Raum Player A")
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
    print(f"\nRAUMDISPLAY-PLAYER {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
