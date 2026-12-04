"""Raumdisplay als eigener Lautsprecher: Display-Player und sein Music-Assistant-Spiegel sind EIN Geraet (Bugs-DB 3128).

Prueft (HTTP gegen HK_TEST_BASE, dazu im Prozess dieselben Module gegen dieselbe Datenbank; HA-Attrappe auf Loopback im Testprozess).
Die Attrappe bildet die echten Attribute nach (HA 2026.11 / Music Assistant 2.10): eigene Entitaet mit saga_display, Spiegel mit
mass_player_type und active_queue = entity_id des Display-Players (Plattform music_assistant); ein echtes Music Assistant steht nicht
dahinter - ob MA Pause/Lautstaerke wirklich an den Display-Player weiterreicht, belegt nur der Handtest.
- Erkennung: ueber active_queue (Integration 0.1.0) und ueber saga_ma_spiegel (0.1.1); zwei Kandidaten -> kein Spiegel; gesperrter
  Spiegel nie; Spiegel mit saga_display, ohne mass_player_type, mit Verweis auf ein anderes Display oder ein fremdes Konto nie;
  ein Spiegel, den zwei Displays beanspruchen, keinem; Umbenennen folgt, Loeschen -> wieder die eigene Entitaet.
- Eine Kachel (Titel, Cover, Position, Zustand aus dem Spiegel; Cover auch ueber entity_picture_local), auch bei einer von Hand erteilten
  Freigabe des Spiegels; ohne Spiegel die eigene Entitaet ohne Weiter/Zurueck.
- Sprache und Kachel: keine Rueckfrage, Weiter/Zurueck/Pause/Play/Lauter/Leiser gehen an den Spiegel, nie ein Befehl an den Display-Player;
  ohne Spiegel Pause/Lautstaerke an die eigene Entitaet, Weiter/Zurueck mit klarer Antwort ohne HA-Aufruf; Nachtgrenze wird angesagt.
- Bereich: der Spiegel steht im Raum des Displays (auch ohne HA-Bereich und mit Benutzer-Token ohne Template).
- Ducking ueber HA beruehrt weder den Display-Player noch den Spiegel.
Wegwerf-Konten rsp-*, raeumt auf, stellt allowed_hosts und raum wieder her."""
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
PW = "Raum-Spiegel-123"
A, BB = "rsp-anna", "rsp-bert"
TOK_ADMIN = "sptest-admin-" + secrets.token_hex(24)
TOK_USER = "sptest-user-" + secrets.token_hex(24)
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
MODUS = {"tot": False}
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
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rsp-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rsp-%'")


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


# --- Ablauf ------------------------------------------------------------------------------------------------------------
def run():
    from saga import raum, raum_bruecke, raum_ha, raum_ha_display, raum_ki, raum_medien
    assert raum_ha_display.router is not None
    f1 = start_fake()
    U1 = f"http://127.0.0.1:{f1.server_port}"
    hosts(f"127.0.0.1:{f1.server_port}")
    s, d, _ = call("PUT", "/api/settings/ha", A, {"url": U1, "token": TOK_ADMIN})
    ok("HA-Anbindung Anna (Admin-Token)", s == 200 and d.get("eingerichtet") is True, (s, d))
    s, d, _ = call("PUT", "/api/settings/ha", BB, {"url": U1, "token": TOK_USER})
    ok("HA-Anbindung Bert (Benutzer-Token, kein Template)", s == 200 and d.get("eingerichtet") is True, (s, d))

    did, dtok = raum.anlegen(A, "Kueche", "Küche")
    did_w, dtok_w = raum.anlegen(A, "Wohnzimmer", "Wohnzimmer")
    did_b, dtok_b = raum.anlegen(BB, "Kueche Bert", "Küche")
    dev = dev_von(A, did)
    dev_b = dev_von(BB, did_b)
    K, KU = "media_player.kueche", "media_player.kuche"       # Display-Player und Spiegel wie im echten HA

    # --- Erkennung -------------------------------------------------------------------------------------------------------
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K))
    frisch()
    ps = raum_ha.eigene_player(A, did)
    ok("Rueckfall (Integration 0.1.0): genau ein Spiegel mit mass_player_type und active_queue = unsere entity_id",
       [(p["entity_id"], p["zwilling"]) for p in ps] == [(K, False), (KU, True)] and ps[0]["spiegel"] == KU, ps)
    sp = raum_ki.medien_spieler(dev)
    ok("medien_spieler: EIN Player 'Küche', Ziel ist der Spiegel (spiegel=True)",
       len(sp) == 1 and sp[0]["entity_id"] == KU and sp[0]["name"] == "Küche" and sp[0]["eigen"] and sp[0]["spiegel"] and sp[0]["id"] == "saga-eigen", sp)
    ok("ist_medien: beide Entitaeten freigegeben", raum_ha.ist_medien(A, K) and raum_ha.ist_medien(A, KU))

    setze(eigen(K, "Küche", did, saga_ma_spiegel=KU), spiegel(KU, "Küche", "media_player.anderer_player"))
    frisch()
    ok("saga_ma_spiegel (Integration 0.1.1) gilt auch, wenn active_queue woanders hinzeigt (Gruppe/Warteschlange)",
       [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K, KU])
    setze(eigen(K, "Küche", did, saga_ma_spiegel="media_player.gibt_es_nicht"), spiegel(KU, "Küche", K))
    frisch()
    ok("saga_ma_spiegel nennt etwas Unbekanntes -> kein Spiegel (nicht auf active_queue ausweichen)",
       [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K])
    setze(eigen(K, "Küche", did, saga_ma_spiegel=""), spiegel(KU, "Küche", K))
    frisch()
    ok("saga_ma_spiegel leer (Integration ohne Spiegel) -> Rueckfall ueber active_queue",
       [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K, KU])

    # zwei Kandidaten
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K), spiegel("media_player.kuche_2", "Küche 2", K))
    frisch()
    ok("zwei Kandidaten mit active_queue = unsere entity_id -> kein Spiegel (nicht raten)",
       [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K] and raum_ki.medien_spieler(dev)[0]["entity_id"] == K
       and raum_ki.medien_spieler(dev)[0]["spiegel"] is False)
    # nicht tauglich
    for n, sp_ in (("mit saga_display (ein anderer Display-Player)", st(KU, "playing", friendly_name="X", supported_features=MA_BITS, mass_player_type="player",
                                                                      active_queue=K, saga_display="999")),
                   ("ohne mass_player_type", st(KU, "playing", friendly_name="X", supported_features=MA_BITS, active_queue=K))):
        setze(eigen(K, "Küche", did), sp_)
        frisch()
        ok(f"Spiegel {n} -> nicht erkannt", [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K])
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K, entity_id=["lock.haustuer"]), st("lock.haustuer", "locked"))
    frisch()
    ok("gesperrter Spiegel (Gruppe mit gesperrtem Mitglied) -> nicht benutzt, nur die eigene Entitaet",
       [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K] and not raum_ha.ist_medien(A, KU))
    # fremdes Display / fremdes Konto
    setze(eigen(K, "Küche", did), eigen("media_player.bert", "Bert", did_b), eigen("media_player.dritte", "Dritte", 987654321),
          spiegel("media_player.m_bert", "Bert MA", "media_player.bert"), spiegel("media_player.m_dritte", "Dritte MA", "media_player.dritte"))
    frisch()
    ok("fremdes Konto (Bert) und unbekanntes Display: in Annas Konto weder Player noch Spiegel",
       raum_ha.eigene_player(A, did_b) == [] and raum_ha.eigene_player(A, 987654321) == []
       and not raum_ha.ist_medien(A, "media_player.m_bert") and not raum_ha.ist_medien(A, "media_player.m_dritte"))
    ok("... Annas Display bekommt keinen fremden Spiegel", [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K])
    setze(eigen(K, "Küche", did, saga_ma_spiegel="media_player.m_bert"), eigen("media_player.bert", "Bert", did_b),
          spiegel("media_player.m_bert", "Bert MA", "media_player.bert"))
    frisch()
    ok("saga_ma_spiegel zeigt auf den Spiegel eines ANDEREN Displays -> abgelehnt",
       [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K] and not raum_ha.ist_medien(A, "media_player.m_bert"))
    setze(eigen(K, "Küche", did, saga_ma_spiegel="media_player.fernseher"), st("media_player.fernseher", "playing", friendly_name="TV", supported_features=MA_BITS))
    frisch()
    ok("saga_ma_spiegel zeigt auf einen fremden Player ohne mass_player_type -> abgelehnt",
       [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K] and not raum_ha.ist_medien(A, "media_player.fernseher"))
    setze(eigen(K, "Küche", did, saga_ma_spiegel=KU), eigen("media_player.zweit", "Zweit", did_w, saga_ma_spiegel=KU),
          spiegel(KU, "Küche", "media_player.sonstwas"))
    frisch()
    ok("derselbe Spiegel bei zwei Displays beansprucht -> keinem von beiden",
       [p["entity_id"] for p in raum_ha.eigene_player(A, did)] == [K] and [p["entity_id"] for p in raum_ha.eigene_player(A, did_w)] == ["media_player.zweit"])
    ok("cover_pfad: entity_picture_local wird wie entity_picture geprueft",
       raum_ha.cover_pfad({"entity_picture_local": "/api/media_player_proxy/media_player.x?token=a"}) is not None
       and raum_ha.cover_pfad({"entity_picture_local": "http://evil.example.test/a.png"}) is None
       and raum_ha.cover_pfad({"entity_picture": "/local/a.png", "entity_picture_local": "/media/b.png"}) == "/local/a.png"
       and raum_ha.cover_pfad({"entity_picture": "https://cdn.example.test/a.jpg", "entity_picture_local": "/api/media_player_proxy/x?token=a"})
       == "/api/media_player_proxy/x?token=a"
       and raum_ha.cover_pfad({"entity_picture": "https://cdn.example.test/a.jpg"}) is None)

    # --- Eine Kachel -----------------------------------------------------------------------------------------------------
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K))
    frisch(True)
    s, m = kachel(dtok)
    ok("/zustand: genau EINE Kachel mit Titel, Kuenstler, Position, Zustand und Cover aus dem Spiegel",
       s == 200 and len(m) == 1 and m[0]["name"] == "Küche" and m[0]["titel"] == "Threatened" and m[0]["kuenstler"] == "Michael Jackson"
       and m[0]["zustand"] == "playing" and m[0]["position"] is not None and m[0]["dauer"] == 200 and m[0]["cover"] != ""
       and {"naechste", "vorherige", "pausieren", "lauter"} <= set(m[0]["funktionen"]) and m[0]["erreichbar"], (s, m))
    s, bild, _ = call("GET", f"/api/raum/v1/medien/{m[0]['id']}/cover?v={m[0]['cover']}", dtok, raw_ok=True)
    ok("Cover des Spiegels (entity_picture_local) kommt ueber Saga", s == 200 and bild == PNG, s)
    # von Hand erteilte Freigabe des Spiegels und des Display-Players: weiter nur eine Kachel
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?",
                  (json.dumps({"ha_anzeigen": [{"id": "hand1", "name": "Küche", "entity_id": KU}, {"id": "hand2", "name": "Küche Display", "entity_id": K}]}), did))
    frisch(True)
    s, m = kachel(dtok)
    ok("von Hand freigegebener Spiegel und Display-Player: trotzdem nur eine Kachel", s == 200 and len(m) == 1 and m[0]["titel"] == "Threatened", (s, m))
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) - 'ha_anzeigen' WHERE id=?", (did,))
    frisch()
    # Spiegel ohne Bereich in HA: Bereich des Display-Players
    BEREICHE.clear()
    BEREICHE[K] = "Küche"
    dd = dict(dev, einstellungen={})
    ps = raum_ki.medien_spieler(dd)
    im, sicher = raum_medien.im_raum(dd, ps)
    ok("Spiegel ohne Bereich in HA: er steht fuer Saga im Raum des Displays (nichts nach HA geschrieben)",
       sicher and [p["entity_id"] for p in im] == [KU] and not any(c[0] == "POST" and "area" in c[1] for c in CALLS), (im, sicher))
    ok("... auch fuer 'auf Küche' (Raumname) und den Namen", [p["entity_id"] for p in raum_medien._passende(dd, ps, "Küche")] == [KU])

    # --- Sprache: keine Rueckfrage, alles an den Spiegel ----------------------------------------------------------------
    for text, dienst, satz in (("Nächstes Lied", "media_next_track", "Nächster Titel auf Küche."),
                               ("Vorheriges Lied", "media_previous_track", "Vorheriger Titel auf Küche."),
                               ("Pause", "media_pause", "Küche ist pausiert."), ("Lauter", "volume_up", "Küche ist lauter."),
                               ("Leiser", "volume_down", "Küche ist leiser.")):
        did_t, tok_t = raum.anlegen(A, "Kueche " + dienst, "Küche")            # Sprach-Limit je Minute und Display: je Satz ein Display
        setze(eigen(K, "Küche", did_t), spiegel(KU, "Küche", K))
        frisch(True)
        n0 = len(CALLS)
        s, d, _ = sprich(tok_t, text)
        sv = services(n0)
        ok(f"Sprache {text!r}: keine Rueckfrage, genau ein Dienst ({dienst}) an den Spiegel ({d.get('sagen')})",
           s == 200 and d.get("sagen") == satz and len(sv) == 1 and sv[0][1].endswith("/" + dienst) and ziele(sv) == [KU], (s, d, sv))
    did_t, tok_t = raum.anlegen(A, "Kueche weiter", "Küche")
    setze(eigen(K, "Küche", did_t), spiegel(KU, "Küche", K, state="paused"))
    frisch(True)
    n0 = len(CALLS)
    s, d, _ = sprich(tok_t, "Weiter")
    sv = services(n0)
    ok(f"Sprache 'Weiter' (pausiert): media_play an den Spiegel ({d.get('sagen')})", s == 200 and d.get("sagen") == "Küche spielt weiter."
       and ziele(sv) == [KU] and sv[0][1].endswith("/media_play"), (s, d, sv))
    # In-Prozess: auch mit Benutzer-Token ohne Template (Bert) und ohne HA-Bereich keine Rueckfrage
    setze(eigen(K, "Küche", did_b), spiegel(KU, "Küche", K))
    frisch()
    n0 = len(CALLS)
    r = stimme(dev_b, "naechste")
    sv = services(n0)
    ok("ohne Template (Benutzer-Token): 'naechste' ohne Rueckfrage an den Spiegel", r.get("status") == "ok" and ziele(sv) == [KU]
       and sv[0][1].endswith("/media_next_track"), (r, sv))
    ok("... und es gab keine Anfrage an den Display-Player", K not in ziele(sv))

    # --- Kachel: Befehle an den Spiegel, nie ein Stopp am Display-Player ---------------------------------------------------
    setze(eigen(K, "Küche", did), spiegel(KU, "Küche", K))
    frisch(True)
    for cmd, dienst in (("naechste", "media_next_track"), ("vorherige", "media_previous_track"), ("pausieren", "media_pause"),
                        ("abspielen", "media_play"), ("lauter", "volume_up"), ("leiser", "volume_down")):
        time.sleep(1.2)
        n0 = len(CALLS)
        s, d, _ = call("POST", "/api/raum/v1/medien/saga-eigen/befehl", dtok, {"befehl": cmd})
        sv = services(n0)
        ok(f"Kachel {cmd}: {dienst} an den Spiegel", s == 200 and ziele(sv) == [KU] and sv[0][1].endswith("/" + dienst), (s, d, sv))
    ok("Kein Stopp-Befehl und kein Befehl ueberhaupt an den Display-Player", K not in ziele(services()) and not services(dienst="media_stop"))
    s, d, _ = call("POST", "/api/raum/v1/medien/saga-eigen-ma/befehl", dtok, {"befehl": "pausieren"})
    ok("die alte Kennung des Zwillings gibt es nicht mehr (404)", s == 404, (s, d))

    # --- Nachtgrenze -------------------------------------------------------------------------------------------------------
    orig = raum_bruecke._stunde
    try:
        setze(eigen(K, "Küche", did, vol=0.25), spiegel(KU, "Küche", K, vol=0.25))
        raum_bruecke._stunde = lambda: 23
        n0 = len(CALLS)
        r = stimme(dev, "lauter")
        ok("Nachts, Lautstaerke am Deckel: das Display sagt 'Nachts ist bei 25 % Schluss.' und stellt nichts",
           r.get("status") == "ok" and r.get("satz") == "Nachts ist bei 25 % Schluss." and not services(n0), (r, services(n0)))
        n0 = len(CALLS)
        r = stimme(dev, "leiser")
        ok("Nachts: 'leiser' geht normal an den Spiegel", r.get("status") == "ok" and ziele(services(n0)) == [KU], (r, services(n0)))
        setze(eigen(K, "Küche", did, vol=0.17), spiegel(KU, "Küche", K, vol=0.17))
        n0 = len(CALLS)
        r = stimme(dev, "lauter")
        ok("Nachts, unter dem Deckel (0,17): 'lauter' geht an den Spiegel", r.get("status") == "ok" and r.get("satz") == "Küche ist lauter."
           and ziele(services(n0)) == [KU], (r, services(n0)))
        time.sleep(1.2)
        s, d, _ = call("POST", "/api/raum/v1/medien/saga-eigen/befehl", dtok, {"befehl": "lauter"})
        ok("Kachel nachts: der Knopf bleibt ein normaler Befehl (der Deckel kappt in der Bruecke)", s == 200, (s, d))
        raum_bruecke._stunde = lambda: 12
        setze(eigen(K, "Küche", did, vol=0.25), spiegel(KU, "Küche", K, vol=0.25))
        n0 = len(CALLS)
        r = stimme(dev, "lauter")
        ok("Tagsueber bei 0,25: 'lauter' geht an den Spiegel, keine Ansage", r.get("status") == "ok" and r.get("satz") == "Küche ist lauter."
           and ziele(services(n0)) == [KU], (r, services(n0)))
        raum_bruecke._stunde = lambda: 23
        setze(eigen(K, "Küche", did, vol=0.25), spiegel(KU, "Küche", K, vol=0.25))
        from saga import i18n
        tok = i18n.set_lang("en")
        try:
            raum_medien.lesen(dev, raum_ki.medien_spieler(dev)[0], frisch=True)
            r = raum_medien._fertig(dev, raum_ki.medien_spieler(dev)[0], "lauter", time.monotonic() + 8)
        finally:
            i18n._cur.reset(tok)
        ok("Nachtgrenze auf Englisch", r.get("satz") == "At night, 25 % is the limit.", r)
        # fremde (nicht eigene) Player: keine Ansage
        BEREICHE["media_player.musik"] = "Wohnzimmer"
        setze(st("media_player.musik", "playing", friendly_name="Musik", supported_features=MA_BITS, volume_level=0.25))
        frisch()
        freig = {"ha_anzeigen": [{"id": "m1", "name": "Musik", "entity_id": "media_player.musik"}]}
        with connect() as c, c:                                                 # die Freigabe prueft HA.medien gegen die Datenbank
            c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?", (json.dumps(freig), did_w))
        r = stimme(dict(dev_von(A, did_w, "Wohnzimmer", "Wohnzimmer"), einstellungen=freig), "lauter")
        ok("ein anderer Player (nicht der eigene Lautsprecher): nachts keine Ansage, Befehl geht raus", r.get("satz") == "Musik ist lauter.", r)
    finally:
        raum_bruecke._stunde = orig

    # --- Ohne Spiegel -----------------------------------------------------------------------------------------------------
    setze(eigen(K, "Küche", did, state="playing", vol=0.17))
    frisch(True)
    sp = raum_ki.medien_spieler(dev)
    ok("ohne Spiegel: die eigene Entitaet (spiegel=False)", len(sp) == 1 and sp[0]["entity_id"] == K and sp[0]["spiegel"] is False, sp)
    s, m = kachel(dtok)
    ok("ohne Spiegel: eine Kachel ohne Weiter/Zurueck-Knoepfe, mit Pause und Lautstaerke",
       len(m) == 1 and "naechste" not in m[0]["funktionen"] and "vorherige" not in m[0]["funktionen"]
       and {"pausieren", "lauter", "leiser"} <= set(m[0]["funktionen"]), (s, m))
    for befehl in ("naechste", "vorherige"):
        n0 = len(CALLS)
        r = stimme(dev, befehl)
        ok(f"ohne Spiegel: Sprache {befehl} -> klare Antwort, kein HA-Dienst (kein Stopp)",
           r.get("status") == "fehler" and r.get("fehler") == "Küche kennt kein nächstes oder vorheriges Lied." and not services(n0), (r, services(n0)))
        s, d, _ = call("POST", "/api/raum/v1/medien/saga-eigen/befehl", dtok, {"befehl": befehl})
        ok(f"ohne Spiegel: Kachel {befehl} -> 409, kein HA-Dienst", s == 409 and code(d) == "raum_medien_nicht_unterstuetzt" and not services(n0), (s, d))
    for befehl, dienst in (("pausieren", "media_pause"), ("lauter", "volume_up"), ("leiser", "volume_down")):
        n0 = len(CALLS)
        r = stimme(dev, befehl)
        sv = services(n0)
        ok(f"ohne Spiegel: Sprache {befehl} geht wie bisher an die eigene Entitaet", r.get("status") == "ok" and ziele(sv) == [K]
           and sv[0][1].endswith("/" + dienst), (r, sv))
    # MA loescht den Spiegel (vorher: da)
    setze(eigen(K, "Küche", did, state="playing"), spiegel(KU, "Küche", K))
    frisch()
    ok("vorher: Spiegel da", raum_ki.medien_spieler(dev)[0]["entity_id"] == KU)
    del STATES[KU]
    frisch()
    r = stimme(dev, "naechste")
    ok("MA loescht den Spiegel: wieder die eigene Entitaet, 'naechste' mit klarer Antwort", raum_ki.medien_spieler(dev)[0]["entity_id"] == K
       and r.get("status") == "fehler", r)
    # MA benennt den Spiegel um (neue entity_id), die Integration aktualisiert saga_ma_spiegel
    setze(eigen(K, "Küche", did, state="playing"), spiegel("media_player.kuche_neu", "Küche", K))
    frisch()
    n0 = len(CALLS)
    r = stimme(dev, "naechste")
    ok("MA benennt den Spiegel um (Rueckfall ueber active_queue): Saga folgt, Befehl an die neue entity_id",
       r.get("status") == "ok" and ziele(services(n0)) == ["media_player.kuche_neu"], (r, services(n0)))
    setze(eigen(K, "Küche", did, state="playing", saga_ma_spiegel="media_player.kuche_neu2"), spiegel("media_player.kuche_neu2", "Küche", K))
    frisch()
    n0 = len(CALLS)
    r = stimme(dev, "naechste")
    ok("... und ueber saga_ma_spiegel (Integration 0.1.1)", r.get("status") == "ok" and ziele(services(n0)) == ["media_player.kuche_neu2"], (r, services(n0)))
    # gesperrter Spiegel: nie benutzt
    setze(eigen(K, "Küche", did, state="playing"), spiegel(KU, "Küche", K, entity_id=["lock.haustuer"]), st("lock.haustuer", "locked"))
    frisch()
    n0 = len(CALLS)
    r = stimme(dev, "naechste")
    ok("gesperrter Spiegel: 'naechste' erreicht ihn nicht", KU not in ziele(services(n0)) and r.get("status") == "fehler", (r, services(n0)))
    r = stimme(dev, "pausieren")
    ok("gesperrter Spiegel: 'Pause' geht an die eigene Entitaet", r.get("status") == "ok" and K in ziele(services(n0)) and KU not in ziele(services(n0)), r)

    # --- Ducking ueber HA beruehrt beide nicht -----------------------------------------------------------------------------
    setze(eigen(K, "Küche", did, state="playing", vol=0.6), spiegel(KU, "Küche", K, vol=0.6))
    frisch()
    n0 = len(CALLS)
    raum_medien._absenken(did, A, dev)
    ok("Ducking: weder der Display-Player noch der Spiegel bekommen volume_set oder media_pause ueber HA",
       not services(n0), services(n0))

    # --- Trockenlauf (nur lesend) -------------------------------------------------------------------------------------------
    from saga import raum_musik
    setze(eigen(K, "Küche", did, state="playing", vol=0.25), spiegel(KU, "Küche", K, vol=0.25))
    frisch()
    for text, dienst in (("Nächstes Lied", "media_next_track"), ("Pause", "media_pause"), ("Lauter", "volume_up")):
        z = []
        n0 = len(CALLS)
        orig = raum_bruecke._stunde
        raum_bruecke._stunde = lambda: 12
        try:
            r = raum_musik.trockenlauf(A, text, did, sprache="de", ausgabe=z.append)
        finally:
            raum_bruecke._stunde = orig
        txt = "\n".join(z)
        ok(f"Trockenlauf {text!r}: Spiegel erkannt, Dienst {dienst} an den Spiegel notiert, nichts ausgefuehrt",
           r and r["status"] == "ok" and "Music-Assistant-Spiegel: ja" in txt and f"media_player.{dienst}" in txt and KU in txt
           and "NICHT ausgefuehrt" in txt and not services(n0), txt)
    z = []
    raum_bruecke._stunde = lambda: 23
    try:
        n0 = len(CALLS)
        r = raum_musik.trockenlauf(A, "Lauter", did, sprache="de", ausgabe=z.append)
    finally:
        raum_bruecke._stunde = orig
    txt = "\n".join(z)
    ok("Trockenlauf 'Lauter' nachts am Deckel: kein Dienst, Nachtgrenze und Ansage genannt", "JA, Lautstaerke-Deckel 25 %" in txt
       and "KEIN HA-Dienst" in txt and "Nachts ist bei 25 % Schluss." in txt and not services(n0), txt)
    setze(eigen(K, "Küche", did, state="playing"))
    frisch()
    z = []
    r = raum_musik.trockenlauf(A, "Nächstes Lied", did, sprache="de", ausgabe=z.append)
    txt = "\n".join(z)
    ok("Trockenlauf ohne Spiegel: das sagt er, Weiter/Zurueck gibt es nicht, kein Dienst", "Music-Assistant-Spiegel: nein" in txt
       and "kennt kein nächstes oder vorheriges Lied" in txt and "HA-Dienst" not in txt.replace("KEIN HA-Dienst", ""), txt)

    # --- Zwei Kandidaten: keine Rueckfrage 'Küche oder Küche?' gibt es nur MIT erkanntem Spiegel; ohne bleibt es ehrlich --------
    setze(eigen(K, "Küche", did, state="playing"), spiegel(KU, "Küche", K), spiegel("media_player.kuche_2", "Küche zwei", K))
    frisch()
    n0 = len(CALLS)
    r = stimme(dev, "pausieren")
    ok("zwei Kandidaten (kein Spiegel): nur die eigene Entitaet ist freigegeben, kein Raten an die MA-Spieler", ziele(services(n0)) == [K] and r.get("status") == "ok", (r, services(n0)))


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
    for u, n in ((A, "Raum Spiegel A"), (BB, "Raum Spiegel B")):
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
    print(f"\nRAUMDISPLAY-SPIEGEL {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
