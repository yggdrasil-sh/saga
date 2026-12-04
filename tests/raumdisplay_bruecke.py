"""Raumdisplay als eigener Lautsprecher: Bruecke fuer die HA-Integration und Stream-Proxy (Bugs-DB 3128, saga/raum_bruecke.py).

Prueft (HTTP gegen HK_TEST_BASE; Attrappen fuer HA, Music Assistant und ein "boeses" Ziel auf Loopback im Testprozess):
- Bereich raum_medien: ohne ihn 403, ein sgr_-Token an /api/v1/raum/displays -> raum_scope, ein sga_-Token an den Display-Routen
  -> 401; der Bereich steht in der Token-Anlage. Nur Displays des Token-Kontos (fremdes und unbekanntes Display: gleiche 404).
- Liste: Name, wirksamer Raum, Zustand (unavailable ohne Kontakt, danach idle), Lautstaerke; nie eine Adresse oder Strom-ID.
- Befehle: Validierung (play_media, volume_set, volume_mute), Rate-Limit, offline -> 409. Long-Poll: sofort bei einem Befehl,
  sonst nach POLL_S leer; fortlaufende Nummern, "nach" quittiert, anderer "epoche" beginnt von vorn; ein play_media ersetzt noch nicht
  abgeholte Transportbefehle (stop davor stoert nicht), Stopp danach verwirft den Strom; Befehle verfallen (BEFEHL_TTL_S).
- Zustandsmeldung: Grenzen, Zustand und Position in der Liste, veraltete Strom-ID wird ignoriert.
- Nachts (SAGA_RAUM_NACHT_STUNDE=23): volume_set und play_media gekappt, Deckel in Liste und Long-Poll; am Tag kein Deckel.
- Stream-Proxy gegen Attrappen: nur Schema+Host+Port von HA oder Music Assistant (anderer Host, anderer Port, userinfo,
  Dezimal-/Hex-/IPv6-Schreibweisen, Schema-Wechsel, "//", Backslash, Leerzeichen, Fragment), keine Weiterleitung, HA-Token nie
  im Upstream, nur audio/*, Byte-Deckel, Leerlauf, Gesamtzeit, abgelaufene ID, zweiter Strom ersetzt den ersten, fremdes Display,
  Range, DNS-Rebinding (netguard) im Testprozess.
- Eigener Lautsprecher: Attribut saga_display gibt frei (nur Displays des Kontos), der Music-Assistant-Spiegel nur bei eindeutiger
  active_queue (mass_player_type), Entitaeten mit saga_display und mass_player_type nie, Ducking ueber HA nie. Display-Player und
  Spiegel sind EIN Player (Ausfuehrliches in raumdisplay_spiegel.py).
- Music-Assistant-Adresse im Konto: Form, Netz-Regeln, Entfernen, nur im eigenen Konto sichtbar.
Wegwerf-Konten rbr-*, raeumt auf, stellt allowed_hosts, api und raum wieder her."""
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
from saga.core import _tok_hash

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-Bruecke-123"
A, BB = "rbr-anna", "rbr-bert"
TOK_HA = "hatest-" + secrets.token_hex(24)               # Token von Anna in "Home Assistant" (darf nie an einen Upstream gehen)
res = []
BASE_HOSTS = ""


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:400]}"), flush=True)


def skip(n):
    print("SKIP", n, flush=True)


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None, xsaga=True, headers=None, timeout=60, raw_body=None):
    """who: Benutzername (Sitzung), sga_/sgr_-Token (Bearer) oder None."""
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=timeout)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de"}
    if xsaga:
        h["X-Saga"] = "1"
    if isinstance(who, str) and who[:4] in ("sgr_", "sga_"):
        h["Authorization"] = "Bearer " + who
    elif who:
        h["Cookie"] = "saga=" + ck(who)
    h.update(headers or {})
    data = None
    if body is not None or m in ("POST", "PUT", "PATCH"):
        data, h["Content-Type"] = json.dumps({} if body is None else body).encode(), "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    raw = r.read().decode("utf-8", "replace")
    c.close()
    try:
        d = json.loads(raw)
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}, raw


def code(d):
    return d.get("code") if isinstance(d, dict) else None


def stream(did_tok, sid, headers=None, limit=10 ** 7, timeout=40):
    """GET /api/raum/v1/medien/strom/<sid> -> (status, Kopf-dict, Bytes, Dauer)."""
    t0 = time.monotonic()
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=timeout)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Authorization": "Bearer " + did_tok}
    h.update(headers or {})
    c.request("GET", "/api/raum/v1/medien/strom/" + sid, headers=h)
    r = c.getresponse()
    buf = bytearray()
    try:
        while len(buf) < limit:
            x = r.read(8192)
            if not x:
                break
            buf += x
    except (http.client.IncompleteRead, ConnectionError, socket.timeout):
        pass
    heads = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, heads, bytes(buf), time.monotonic() - t0


# --- Attrappen: HA (P1), Music Assistant (P2), boeses Ziel (P3) ---------------------------------------------------------------
CALLS = []                                               # (port, pfad, Authorization, Range)
STATES = {}
MP3 = (b"ID3" + bytes(range(256)) * 40)[:10000]


def st(eid, state="idle", **attr):
    return {"entity_id": eid, "state": state, "attributes": attr, "last_changed": "2026-12-04T10:00:00+00:00"}


class Fake(http.server.BaseHTTPRequestHandler):
    redirect_to = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def handle(self):                                   # Saga legt mitten im Strom auf: kein Traceback im Testlog
        try:
            super().handle()
        except (ConnectionError, BrokenPipeError, socket.timeout):
            self.close_connection = True

    def _kopf(self, code_, ctype, n=None, extra=None):
        self.send_response(code_)
        self.send_header("Content-Type", ctype)
        if n is not None:
            self.send_header("Content-Length", str(n))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n) if n else b""
        CALLS.append((self.server.server_port, "POST " + self.path, self.headers.get("Authorization"), None))
        self._kopf(200, "application/json", 2)
        self.wfile.write(b"[]")

    def do_GET(self):
        port = self.server.server_port
        p = self.path
        CALLS.append((port, p, self.headers.get("Authorization"), self.headers.get("Range")))
        try:
            if p == "/api/states":
                b = json.dumps(list(STATES.values())).encode()
                self._kopf(200, "application/json", len(b))
                self.wfile.write(b)
            elif p.startswith("/api/states/"):
                x = STATES.get(p[len("/api/states/"):])
                b = json.dumps(x or {"message": "Entity not found."}).encode()
                self._kopf(200 if x else 404, "application/json", len(b))
                self.wfile.write(b)
            elif p.startswith("/flow/ok") or p.startswith("/media/ok"):
                self._kopf(200, "audio/mpeg", len(MP3))
                self.wfile.write(MP3)
            elif p.startswith("/flow/ogg"):
                self._kopf(200, "application/ogg", 100)
                self.wfile.write(b"O" * 100)
            elif p.startswith("/flow/html"):
                self._kopf(200, "text/html", 5)
                self.wfile.write(b"<hi/>")
            elif p.startswith("/flow/video"):
                self._kopf(200, "video/mp4", 5)
                self.wfile.write(b"vvvvv")
            elif p.startswith("/flow/gzip"):
                self._kopf(200, "audio/mpeg", 5, {"Content-Encoding": "gzip"})
                self.wfile.write(b"zzzzz")
            elif p.startswith("/flow/redir"):
                self._kopf(302, "text/plain", 0, {"Location": f"http://127.0.0.1:{self.server.boese}/geheim"})
            elif p.startswith("/flow/404"):
                self._kopf(404, "text/plain", 3)
                self.wfile.write(b"nix")
            elif p.startswith("/flow/endlos"):                # schneller Strom ohne Ende
                self._kopf(200, "audio/mpeg")
                blk = b"A" * 16384
                while True:
                    self.wfile.write(blk)
            elif p.startswith("/flow/langsam"):               # langsamer Strom ohne Ende (Gesamtzeit, Ersetzen)
                self._kopf(200, "audio/mpeg")
                for _ in range(400):
                    self.wfile.write(b"B" * 512)
                    self.wfile.flush()
                    time.sleep(0.1)
            elif p.startswith("/flow/stumm"):                 # ein paar Bytes, dann nichts mehr (Leerlauf)
                self._kopf(200, "audio/mpeg")
                self.wfile.write(b"C" * 1000)
                self.wfile.flush()
                time.sleep(12)
            elif p.startswith("/flow/range"):
                rg = self.headers.get("Range")
                if rg:
                    self._kopf(206, "audio/mpeg", 10, {"Content-Range": "bytes 5-14/100", "Accept-Ranges": "bytes"})
                    self.wfile.write(b"R" * 10)
                else:
                    self._kopf(200, "audio/mpeg", 3, {"Accept-Ranges": "bytes"})
                    self.wfile.write(b"RRR")
            else:
                self._kopf(404, "text/plain", 0)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            self.close_connection = True


class _Srv(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):    # Verbindung von Saga mitten im Strom beendet: kein Traceback
        pass


def start_fake(boese=0):
    srv = _Srv(("127.0.0.1", 0), Fake)
    srv.daemon_threads = True
    srv.boese = boese
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def n_calls(port, prefix="/"):
    return sum(1 for c in CALLS if c[0] == port and c[1].startswith(prefix))


# --- Hilfen ------------------------------------------------------------------------------------------------------------------
def api_token(uid, scopes):
    from saga import apitok
    raw = apitok.PREFIX + secrets.token_urlsafe(32)
    with connect() as c, c:
        c.execute("INSERT INTO api_token (uid, name, hash, prefix, scopes, created, expires) VALUES (?,?,?,?,?,?,?)",
                  (uid, "rbr-test", _tok_hash(raw), raw[:12], json.dumps(scopes), time.time(), time.time() + 3600))
    return raw


def hosts(extra):
    auth.save_setting("allowed_hosts", ", ".join([h for h in (BASE_HOSTS, extra) if h]))
    time.sleep(5.6)


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rbr-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha", "api_token"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rbr-%'")


def poll(dtok, nach=0, epoche=None, timeout=30):
    q = f"/api/raum/v1/medien/befehle?nach={nach}" + (f"&epoche={epoche}" if epoche is not None else "")
    t0 = time.monotonic()
    s, d, raw = call("GET", q, dtok, timeout=timeout)
    return s, d, time.monotonic() - t0


def befehl(tok, did, body):
    return call("POST", f"/api/v1/raum/displays/{did}/befehl", tok, body, xsaga=False)


def melde(dtok, **kw):
    return call("POST", "/api/raum/v1/medien/meldung", dtok, kw, xsaga=False)


def liste(tok):
    s, d, raw = call("GET", "/api/v1/raum/displays", tok, xsaga=False)
    return s, d, raw


def zeile(tok, did):
    s, d, _ = liste(tok)
    return next((x for x in d.get("displays", []) if x["id"] == did), None)


# --- Ablauf ------------------------------------------------------------------------------------------------------------------
def run():
    from saga import raum, raum_bruecke, raum_ha
    srv_b = start_fake()
    PB = srv_b.server_port                               # boeses Ziel
    srv_ha = start_fake(PB)
    P1 = srv_ha.server_port
    srv_ma = start_fake(PB)
    P2 = srv_ma.server_port
    srv_o = start_fake(PB)
    P3 = srv_o.server_port                               # dritter Port auf demselben Host (nicht eingetragen)
    U1, U2 = f"http://127.0.0.1:{P1}", f"http://127.0.0.1:{P2}"

    did1, d1 = raum.anlegen(A, "Kueche", "Küche")        # Display 1 (Anna), Raum Küche
    did2, d2 = raum.anlegen(A, "Wohnzimmer", "Wohnzimmer")
    didb, db_ = raum.anlegen(BB, "Bad", "Bad")           # Display von Bert
    did3, d3 = raum.anlegen(A, "Flur", "Flur")           # Display 3: Pruefstand fuer ungueltige Befehle (eigene Bremse)
    tok = api_token(A, ["raum_medien"])
    tok_ohne = api_token(A, ["read:pages"])
    tok_b = api_token(BB, ["raum_medien"])

    # --- Zugang -------------------------------------------------------------------------------------------------------------
    s, d, _ = liste(None)
    ok("ohne Token -> 401", s == 401, (s, d))
    s, d, _ = liste(tok_ohne)
    ok("Token ohne Bereich raum_medien -> 403 insufficient_scope", s == 403 and code(d) == "insufficient_scope", (s, d))
    s, d, _ = liste(d1)
    ok("Display-Token (sgr_) an /api/v1/raum/displays -> 403 raum_scope", s == 403 and code(d) == "raum_scope", (s, d))
    s, d, _ = poll(tok, timeout=10)
    ok("sga_-Token an den Display-Routen -> 401 raum_anmeldung_fehlt", s == 401 and code(d) == "raum_anmeldung_fehlt", (s, d))
    s, d, _ = call("GET", "/api/account/api-tokens", A)
    ok("Token-Anlage bietet den Bereich raum_medien an", s == 200 and "raum_medien" in d.get("scopes", []), d.get("scopes"))

    # --- Music-Assistant-Adresse im Konto ----------------------------------------------------------------------------------
    s, d, _ = call("PUT", "/api/settings/ha", A, {"ma_url": U2})
    ok("MA-Adresse ohne Admin-Freigabe (Loopback) -> 403 ha_intern", s == 403 and code(d) == "ha_intern", (s, d))
    hosts("127.0.0.1")                                   # Host frei, alle Ports (die Bruecke prueft den Port selbst)
    for u in ("ftp://127.0.0.1:8097", f"http://u:p@127.0.0.1:{P2}", f"{U2}/pfad", f"{U2}/?x=1", "http://", "ma-server"):
        s, d, _ = call("PUT", "/api/settings/ha", A, {"ma_url": u})
        ok(f"MA-Adresse {u!r} -> 400 ha_url", s == 400 and code(d) == "ha_url", (s, d))
    s, d, _ = call("PUT", "/api/settings/ha", A, {"ma_url": 5})
    ok("MA-Adresse kein Text -> 400", s == 400, (s, d))
    s, d, _ = call("PUT", "/api/settings/ha", A, {"url": U1, "token": TOK_HA, "ma_url": U2 + "/"})
    ok("HA-Anbindung und MA-Adresse zusammen gespeichert, normalisiert",
       s == 200 and d.get("ma_url") == U2 and d.get("url") == U1 and TOK_HA not in json.dumps(d), (s, d))
    s, d, _ = call("GET", "/api/settings/ha", BB)
    ok("anderes Konto sieht die MA-Adresse nicht", s == 200 and d.get("ma_url") == "" and d.get("url") == "", d)
    s, d, _ = call("PUT", "/api/settings/ha", A, {"ma_url": ""})
    ok("MA-Adresse entfernen: leer, HA bleibt", s == 200 and d.get("ma_url") == "" and d.get("url") == U1, (s, d))
    s, d, _ = call("PUT", "/api/settings/ha", A, {"ma_url": U2})
    ok("MA-Adresse allein setzen", s == 200 and d.get("ma_url") == U2, (s, d))

    # --- Liste, Konten ----------------------------------------------------------------------------------------------------
    s, d, raw = liste(tok)
    z1 = next((x for x in d.get("displays", []) if x["id"] == did1), None)
    ok("Liste: die drei Displays von Anna, nicht das von Bert", s == 200 and {x["id"] for x in d["displays"]} == {did1, did2, did3}, d)
    ok("Liste: wirksamer Raum, ohne Kontakt unavailable und offline", z1 and z1["raum"] == "Küche" and z1["zustand"] == "unavailable"
       and z1["online"] is False, z1)
    ok("Liste: keine Adresse, kein Token, keine Strom-ID", "127.0.0.1" not in raw and TOK_HA not in raw and "http" not in raw, raw[:300])
    s, d, _ = liste(tok_b)
    ok("Bert sieht nur sein Display", s == 200 and [x["id"] for x in d["displays"]] == [didb], d)
    s1, d1_, _ = befehl(tok_b, did1, {"befehl": "play"})
    s2, d2_, _ = befehl(tok_b, 999999999, {"befehl": "play"})
    ok("fremdes und unbekanntes Display: gleiche 404", s1 == s2 == 404 and d1_ == d2_ and code(d1_) == "raum_nicht_gefunden", (s1, d1_, s2, d2_))

    # --- Befehle: Validierung, offline ------------------------------------------------------------------------------------
    s, d, _ = befehl(tok, did1, {"befehl": "play"})
    ok("Befehl an ein Display ohne Kontakt -> 409 raum_offline", s == 409 and code(d) == "raum_offline", (s, d))
    s, p, dt = poll(d1)
    ok("Long-Poll ohne Befehl: leer nach ca. POLL_S, epoche und jetzt", s == 200 and p["befehle"] == [] and p["epoche"] and 1.0 < dt < 6.0
       and "jetzt" in p, (s, p, dt))
    EP = p["epoche"]
    z1 = zeile(tok, did1)
    ok("nach Kontakt: online, idle, Lautstaerke 0..1", z1 and z1["online"] is True and z1["zustand"] == "idle" and 0 <= z1["lautstaerke"] <= 1, z1)
    poll(d3, 0, EP)                                      # Display 3 online
    for body in ({}, {"befehl": "x"}, {"befehl": "volume_set"}, {"befehl": "volume_set", "level": 2}, {"befehl": "volume_set", "level": -0.1},
                 {"befehl": "volume_set", "level": "laut"}, {"befehl": "volume_set", "level": True}, {"befehl": "volume_mute", "muted": "ja"},
                 {"befehl": "volume_mute"}, {"befehl": "play_media"}, {"befehl": "play_media", "url": 5}):
        s, d, _ = befehl(tok, did3, body)
        ok(f"ungueltiger Befehl {body!r} -> 400", s == 400 and code(d) in ("raum_anfrage", "raum_url"), (s, d))
    s, d, _ = befehl(tok, did3, {"befehl": "play_media", "url": f"{U2}/flow/ok", "media_type": "x" * 50})
    ok("media_type zu lang -> 400", s == 400, (s, d))

    # --- Long-Poll: sofort, Nummern, Quittung, Ersetzen -------------------------------------------------------------------
    out = {}
    th = threading.Thread(target=lambda: out.update(zip(("s", "p", "dt"), poll(d1, 0, EP))))
    th.start()
    time.sleep(0.6)
    s, d, _ = befehl(tok, did1, {"befehl": "volume_set", "level": 0.3})
    th.join(15)
    ok("Long-Poll antwortet sofort auf einen Befehl (nicht erst nach POLL_S)", out.get("s") == 200 and out["dt"] < 1.8
       and [b["art"] for b in out["p"]["befehle"]] == ["volume_set"] and out["p"]["befehle"][0]["n"] == 1, out)
    n1 = out["p"]["befehle"][0]["n"] if out else 0
    s, p, dt = poll(d1, n1, EP)
    ok("nach Quittung (nach=n) nichts Neues", p["befehle"] == [], p)
    befehl(tok, did1, {"befehl": "stop"})
    s, p, _ = poll(d1, n1, EP)
    ok("stop kommt mit der naechsten Nummer", [b["art"] for b in p["befehle"]] == ["stop"] and p["befehle"][0]["n"] == n1 + 1, p)
    stop_n = p["befehle"][0]["n"]
    s, d, _ = befehl(tok, did1, {"befehl": "play_media", "url": f"{U2}/flow/ok", "media_type": "music",
                                  "metadata": {"title": "Titel " + "x" * 300, "artist": "K", "album": "A", "duration": 200,
                                               "imageUrl": "https://cover.example/a.jpg"}})
    ok("play_media angenommen (Nummer, Kennung, keine Adresse)", s == 200 and d.get("ok") is True and d.get("n") == stop_n + 1
       and len(d.get("medien", "")) == 12 and "127.0.0.1" not in json.dumps(d), (s, d))
    s, p, _ = poll(d1, stop_n, EP)
    pm = p["befehle"][0] if p["befehle"] else {}
    SID = pm.get("strom", "")
    ok("play_media im Long-Poll: Strom-ID zufaellig und lang, Metadaten gekuerzt, Lautstaerke, gueltig_s",
       pm.get("art") == "play_media" and len(SID) >= 30 and pm["titel"].startswith("Titel") and len(pm["titel"]) <= 120
       and pm["kuenstler"] == "K" and pm["dauer"] == 200 and 0 <= pm["lautstaerke"] <= 1 and 0 < pm["gueltig_s"] <= 60
       and "url" not in pm and "127.0.0.1" not in json.dumps(p), p)
    z1 = zeile(tok, did1)
    ok("Liste direkt nach play_media: playing (vorlaeufig), Titel, Bild aus den Metadaten, Kennung",
       z1 and z1["zustand"] == "playing" and z1["titel"].startswith("Titel") and z1["bild"] == "https://cover.example/a.jpg"
       and len(z1["medien"]) == 12, z1)
    # stop, dann play_media ohne Abholen dazwischen: nur das play_media kommt (Reihenfolge, der Stopp wuergt nichts ab)
    base = pm["n"]
    befehl(tok, did1, {"befehl": "stop"})
    s, d, _ = befehl(tok, did1, {"befehl": "play_media", "url": f"{U2}/flow/ok"})
    s, p, _ = poll(d1, base, EP)
    arten = [b["art"] for b in p["befehle"]]
    ok("stop + play_media ohne Abholen dazwischen: nur play_media", arten == ["play_media"], p)
    SID = p["befehle"][0]["strom"] if arten else ""
    base = p["befehle"][0]["n"]
    befehl(tok, did1, {"befehl": "pause"})
    befehl(tok, did1, {"befehl": "play"})
    s, p, _ = poll(d1, base, EP)
    ok("pause + play: nur der letzte Wechsel (play)", [b["art"] for b in p["befehle"]] == ["play"], p)
    base = p["befehle"][0]["n"]
    befehl(tok, did1, {"befehl": "volume_mute", "muted": True})
    s, p, _ = poll(d1, base, EP)
    ok("volume_mute -> Befehl mit muted", p["befehle"] and p["befehle"][0]["art"] == "volume_mute" and p["befehle"][0]["muted"] is True, p)
    base = p["befehle"][0]["n"]
    s, p, _ = poll(d1, 99999, EP)
    ok("unsinnige Nummer: Display bekommt, was offen ist, nie einen Fehler", s == 200, (s, p))
    s, p, _ = poll(d1, 5, "andere-epoche")
    ok("anderer epoche: Zaehlung beginnt von vorn (alles noch Offene)", s == 200 and p["epoche"] == EP, p)

    # --- Strom-Proxy: Normalfall -------------------------------------------------------------------------------------------
    s, hd, body, dt = stream(d1, SID)
    ok("Strom: 200, audio/mpeg, Bytes unveraendert, nosniff, no-store", s == 200 and hd.get("content-type") == "audio/mpeg" and body == MP3
       and hd.get("x-content-type-options") == "nosniff" and hd.get("cache-control") == "no-store", (s, hd, len(body)))
    ok("Upstream sah weder Token noch Authorization (Stromabrufe)", all(c[2] is None for c in CALLS if c[1].startswith(("/flow", "/media"))),
       [c for c in CALLS if c[2]])
    s, hd, body, _ = stream(d1, SID)
    ok("zweite Verbindung zur selben ID (neu verbinden) geht", s == 200 and body == MP3, s)
    for falsch in ("x" * 32, SID[:-1] + ("A" if SID[-1] != "A" else "B"), "kurz", SID.upper()):
        s, hd, body, _ = stream(d1, falsch)
        ok(f"falsche ID {falsch[:12]!r} -> 404 raum_strom_unbekannt", s == 404 and b"raum_strom_unbekannt" in body, (s, body[:80]))
    s, hd, body, _ = stream(d1, "a/b")
    ok("ID mit Schraegstrich -> 404 (keine Route)", s == 404, s)
    s, hd, body, _ = stream(d2, SID)
    ok("Strom-ID mit dem Token eines anderen Displays desselben Kontos -> 404", s == 404, s)
    s, hd, body, _ = stream(db_, SID)
    ok("Strom-ID mit dem Token eines Displays eines anderen Kontos -> 404", s == 404, s)
    # relative HA-Adresse wird gegen die HA-Adresse aufgeloest
    n_ha = n_calls(P1, "/media/ok")
    s, d, _ = befehl(tok, did1, {"befehl": "play_media", "url": "/media/ok?authSig=abc", "media_type": "music"})
    s, p, _ = poll(d1, 0, EP)
    sid_rel = p["befehle"][-1]["strom"] if p["befehle"] else ""
    s, hd, body, _ = stream(d1, sid_rel)
    ok("relativer HA-Pfad: kommt von HA, nie mit dem HA-Token", s == 200 and body == MP3 and n_calls(P1, "/media/ok") == n_ha + 1
       and all(c[2] is None for c in CALLS if c[1].startswith("/media/ok")), (s, [c for c in CALLS if c[1].startswith("/media/ok")]))

    # --- Adressen: alles ausser genau HA oder MA wird abgelehnt (schon beim Befehl) ----------------------------------------
    vorher = len(CALLS)
    bos = [
        (f"http://127.0.0.2:{P2}/flow/ok", 403, "anderer Host (127.0.0.2)"),
        (f"http://localhost:{P2}/flow/ok", 403, "anderer Name desselben Rechners"),
        (f"http://127.0.0.1:{P3}/flow/ok", 403, "gleicher Host, anderer Port"),
        ("http://127.0.0.1/flow/ok", 403, "gleicher Host, Standardport"),
        (f"http://127.0.0.1:{PB}/geheim", 403, "boeses Ziel auf dem Host"),
        (f"https://127.0.0.1:{P2}/flow/ok", 403, "anderes Schema (https statt http)"),
        (f"http://2130706433:{P2}/flow/ok", 403, "Dezimal-IP"),
        (f"http://0x7f000001:{P2}/flow/ok", 403, "Hex-IP"),
        (f"http://0177.0.0.1:{P2}/flow/ok", 403, "Oktal-IP"),
        (f"http://127.1:{P2}/flow/ok", 403, "gekuerzte IP"),
        (f"http://[::1]:{P2}/flow/ok", 403, "IPv6-Loopback"),
        (f"http://[::ffff:127.0.0.1]:{P2}/flow/ok", 403, "IPv4-in-IPv6"),
        (f"http://127.0.0.1.:{P2}/flow/ok", 403, "Punkt am Ende"),
        (f"http://127.0.0.1:{P2}@127.0.0.2:{P2}/flow/ok", 400, "userinfo (Host hinter dem @)"),
        (f"http://127.0.0.1:{P2}@evil.test/flow/ok", 400, "userinfo-Trick mit Port als Passwort"),
        (f"http://anna:geheim@127.0.0.1:{P2}/flow/ok", 400, "Zugangsdaten in der Adresse"),
        (f"http://127.0.0.1:{P2}\\@127.0.0.2/flow/ok", 400, "Backslash"),
        (f"http://127.0.0.1:{P2}/flow/ok#x", 400, "Fragment"),
        (f"http://127.0.0.1:{P2}/flow ok", 400, "Leerzeichen"),
        (f"http://127.0.0.1:{P2}/flow/ok\r\nX: y", 400, "Zeilenumbruch"),
        ("//127.0.0.2/x", 400, "schemalos (//)"),
        ("/\\127.0.0.2/x", 400, "Backslash im Pfad"),
        (f"ftp://127.0.0.1:{P2}/x", 400, "ftp"), ("file:///etc/passwd", 400, "file"), ("javascript:alert(1)", 400, "javascript"),
        ("gopher://127.0.0.1:70/", 400, "gopher"), ("", 400, "leer"), ("x" * 2500, 400, "zu lang"),
        ("media-source://media_source/local/x.mp3", 400, "media-source (das loest die Integration auf)"),
    ]
    for u, soll, was in bos:
        s, d, _ = befehl(tok, did3, {"befehl": "play_media", "url": u})
        ok(f"play_media {was} -> {soll}", s == soll, (s, d))
    ok("keine dieser Adressen wurde abgerufen", len(CALLS) == vorher, CALLS[vorher:])
    befehl(tok, did1, {"befehl": "play_media", "url": bos[0][0]})
    # Ablehnen laesst die laufende Wiedergabe unberuehrt (die vorige ID gilt weiter)
    s, hd, body, _ = stream(d1, sid_rel)
    ok("ein abgelehnter Befehl aendert den laufenden Strom nicht", s == 200 and body == MP3, s)

    # --- Proxy: Upstream-Verhalten -----------------------------------------------------------------------------------------
    def spielen(pfad, port_url=U2, dtok=d1, did=did1):
        s, d, _ = befehl(tok, did, {"befehl": "play_media", "url": port_url + pfad})
        if s != 200:
            return None
        s, p, _ = poll(dtok, 0, EP)
        return p["befehle"][-1]["strom"]

    sid = spielen("/flow/redir")
    s, hd, body, _ = stream(d1, sid)
    ok("Weiterleitung des Upstreams -> 502 raum_strom_weiterleitung, Ziel bekommt nichts", s == 502 and b"raum_strom_weiterleitung" in body
       and n_calls(PB, "/geheim") == 0, (s, body[:100]))
    sid = spielen("/flow/html")
    s, hd, body, _ = stream(d1, sid)
    ok("text/html -> 502 raum_strom_typ, nichts durchgereicht", s == 502 and b"raum_strom_typ" in body and b"<hi/>" not in body, (s, body[:100]))
    sid = spielen("/flow/video")
    s, hd, body, _ = stream(d1, sid)
    ok("video/mp4 -> 502 raum_strom_typ", s == 502 and b"raum_strom_typ" in body, (s, body[:100]))
    sid = spielen("/flow/gzip")
    s, hd, body, _ = stream(d1, sid)
    ok("Content-Encoding gzip -> 502 raum_strom_typ", s == 502 and b"raum_strom_typ" in body, (s, body[:100]))
    sid = spielen("/flow/404")
    s, hd, body, _ = stream(d1, sid)
    ok("Upstream 404 -> 502 raum_strom_upstream", s == 502 and b"raum_strom_upstream" in body and b"nix" not in body, (s, body[:100]))
    sid = spielen("/flow/ogg")
    s, hd, body, _ = stream(d1, sid)
    ok("application/ogg geht", s == 200 and hd.get("content-type") == "application/ogg" and body == b"O" * 100, (s, hd))
    sid = spielen("/flow/range")
    s, hd, body, _ = stream(d1, sid, {"Range": "bytes=5-14"})
    ok("Range (einfacher Bytebereich) wird durchgereicht: 206 mit Content-Range",
       s == 206 and body == b"R" * 10 and hd.get("content-range") == "bytes 5-14/100"
       and any(c[3] == "bytes=5-14" for c in CALLS if c[1].startswith("/flow/range")), (s, hd, body))
    s, hd, body, _ = stream(d1, sid, {"Range": "bytes=0-1,5-9"})
    ok("Range mit mehreren Bereichen / Muell wird nicht durchgereicht", s == 200 and body == b"RRR"
       and not any(c[3] == "bytes=0-1,5-9" for c in CALLS), (s, hd, body))
    sid = spielen("/flow/endlos")
    s, hd, body, dt = stream(d1, sid, limit=3 * 10 ** 6, timeout=30)
    ok("Byte-Deckel: der Strom endet bei SAGA_RAUM_STROM_BYTES", s == 200 and 0 < len(body) <= int(os.environ.get("SAGA_RAUM_STROM_BYTES", 2 * 1024 ** 3)) + 1
       and len(body) < 3 * 10 ** 6, (s, len(body)))
    sid = spielen("/flow/stumm")
    s, hd, body, dt = stream(d1, sid, timeout=30)
    ok("Leerlauf: ohne Daten endet der Strom nach ca. STROM_IDLE_S (nicht erst nach 12 s)", s == 200 and body == b"C" * 1000 and dt < 8.0, (s, len(body), dt))

    # --- Zweiter Strom ersetzt den ersten ----------------------------------------------------------------------------------
    sid_a = spielen("/flow/langsam")
    out = {}
    th = threading.Thread(target=lambda: out.update(zip(("s", "hd", "body", "dt"), stream(d1, sid_a, timeout=40))))
    th.start()
    time.sleep(1.5)
    sid_b = spielen("/flow/ok")
    th.join(20)
    ok("zweiter Strom ersetzt den ersten: laufende Verbindung endet sofort (nicht erst nach der Gesamtzeit)",
       out.get("s") == 200 and 0 < len(out["body"]) < 40000 and out["dt"] < 6.0, (out.get("s"), len(out.get("body", b"")), out.get("dt")))
    s, hd, body, _ = stream(d1, sid_a)
    ok("alte ID nach dem Ersetzen -> 404", s == 404, s)
    s, hd, body, _ = stream(d1, sid_b)
    ok("neue ID geht", s == 200 and body == MP3, s)
    # stop verwirft den Strom
    befehl(tok, did1, {"befehl": "stop"})
    s, hd, body, _ = stream(d1, sid_b)
    ok("nach stop ist die ID ungueltig", s == 404, s)

    # --- Zustandsmeldung ---------------------------------------------------------------------------------------------------
    sid = spielen("/flow/ok")
    for kw in ({"state": "x"}, {}, {"state": "playing", "volume": 3}, ):
        s, d, _ = melde(d1, **kw)
        if kw.get("volume") == 3:
            ok("volume > 1 wird verworfen (kein Absturz, Wert ignoriert)", s == 200, (s, d))
        else:
            ok(f"Meldung {kw!r} -> 400", s == 400, (s, d))
    s, d, _ = melde(d1, state="playing", position=12.5, duration=200, volume=0.35, muted=False, fehler="x" * 500, strom=sid)
    ok("Meldung playing -> ok", s == 200 and d.get("ok") is True, (s, d))
    z1 = zeile(tok, did1)
    ok("Liste: playing, Position mit Zeitstempel, Dauer, Lautstaerke, Kennung",
       z1 and z1["zustand"] == "playing" and z1["position"] == 12.5 and z1["dauer"] == 200 and abs(z1["lautstaerke"] - 0.35) < 0.01
       and isinstance(z1["position_aktualisiert"], float) and abs(z1["position_aktualisiert"] - time.time()) < 10 and z1["medien"], z1)
    s, d, _ = melde(d1, state="paused", position=13, strom="gibtsnicht" * 3)
    z1 = zeile(tok, did1)
    ok("Meldung eines fremden/alten Stroms wird ignoriert", d.get("veraltet") is True and z1["zustand"] == "playing", (d, z1))
    melde(d1, state="paused", position=14, strom=sid)
    ok("paused uebernommen", zeile(tok, did1)["zustand"] == "paused")
    melde(d1, state="idle", strom=sid)
    z1 = zeile(tok, did1)
    s, hd, body, _ = stream(d1, sid)
    ok("idle ohne Fehler: Zustand idle, Strom-ID ungueltig, Titel weg", z1["zustand"] == "idle" and z1["medien"] == "" and z1["titel"] == ""
       and s == 404, (z1, s))
    s, d, _ = melde(d1, state="paused", strom="ü" * 20)
    ok("Meldung mit nicht-ASCII-Strom-ID: kein Absturz, ignoriert", s == 200 and d.get("veraltet") is True, (s, d))
    sid = spielen("/flow/ok")
    melde(d1, state="idle", fehler="stream_abgerissen", strom=sid)
    s, hd, body, _ = stream(d1, sid)
    ok("idle MIT Fehler: die ID bleibt zum Neuverbinden gueltig", s == 200, s)

    # --- Befehle verfallen -------------------------------------------------------------------------------------------------
    s, d, _ = befehl(tok, did1, {"befehl": "play_media", "url": f"{U2}/flow/ok"})
    time.sleep(float(os.environ.get("SAGA_RAUM_BEFEHL_TTL_S", 60)) + 1.5)
    s, p, _ = poll(d1, int(d.get("n", 1)) - 1, EP)
    ok("ein zu spaet abgeholtes play_media wird verworfen, nie verspaetet gestartet", s == 200 and p["befehle"] == [], p)

    # --- Abgelaufene ID / Gesamtzeit ---------------------------------------------------------------------------------------
    sid = spielen("/flow/langsam")
    s, hd, body, dt = stream(d1, sid, timeout=40)
    mx = float(os.environ.get("SAGA_RAUM_STROM_MAX_S", 6 * 3600))
    ok("Gesamtzeit: der Strom endet spaetestens nach SAGA_RAUM_STROM_MAX_S", s == 200 and dt < mx + 3.0, (s, dt, mx))
    s, hd, body, _ = stream(d1, sid)
    ok("abgelaufene ID -> 404", s == 404, s)

    # --- Nacht: Deckel -----------------------------------------------------------------------------------------------------
    if os.environ.get("SAGA_RAUM_NACHT_STUNDE") == "23":
        s, d, _ = befehl(tok, did1, {"befehl": "volume_set", "level": 0.9})
        s, p, _ = poll(d1, 0, EP)
        vs = [b for b in p["befehle"] if b["art"] == "volume_set"]
        ok("Nacht: volume_set 0.9 wird auf den Deckel gekappt", vs and vs[-1]["level"] == raum_bruecke.NACHT_MAX, p)
        ok("Nacht: Deckel in Long-Poll und Liste", p["deckel"] == raum_bruecke.NACHT_MAX and zeile(tok, did1)["deckel"] == raum_bruecke.NACHT_MAX, p)
        befehl(tok, did1, {"befehl": "volume_set", "level": 0.9})
        sid = spielen("/flow/ok")
        s, p, _ = poll(d1, 0, EP)
        pm = [b for b in p["befehle"] if b["art"] == "play_media"]
        ok("Nacht: play_media startet nie lauter als der Deckel", pm and pm[-1]["lautstaerke"] <= raum_bruecke.NACHT_MAX, p)
        s, d, _ = befehl(tok, did1, {"befehl": "volume_set", "level": 0.1})
        s, p, _ = poll(d1, 0, EP)
        ok("Nacht: leiser als der Deckel bleibt unveraendert", [b["level"] for b in p["befehle"] if b["art"] == "volume_set"][-1] == 0.1, p)
    else:
        skip("Nacht-Deckel mit festem Server (SAGA_RAUM_NACHT_STUNDE=23 fehlt)")
    orig = raum_bruecke._stunde
    try:
        for h, soll in ((12, None), (6, raum_bruecke.NACHT_MAX), (7, None), (21, None), (22, raum_bruecke.NACHT_MAX), (0, raum_bruecke.NACHT_MAX)):
            raum_bruecke._stunde = lambda h=h: h
            ok(f"Ruhezeit-Grenzen: {h} Uhr -> Deckel {soll}", raum_bruecke.deckel() == soll and raum_bruecke._gekappt(0.9) == (soll or 0.9))
    finally:
        raum_bruecke._stunde = orig

    # --- Eigener Lautsprecher (saga_display) -------------------------------------------------------------------------------
    STATES.clear()
    for x in (st("media_player.saga_kueche", "idle", friendly_name="Küche", saga_display=str(did1), supported_features=1),
              st("media_player.kueche_ma", "idle", friendly_name="Küche (MA)", mass_player_type="player", active_queue="media_player.saga_kueche",
                 supported_features=7796287),
              st("media_player.saga_wz", "idle", friendly_name="Wohnzimmer", saga_display=str(did2)),
              st("media_player.wz_ma1", "idle", friendly_name="WZ MA 1", mass_player_type="player", active_queue="media_player.saga_wz"),
              st("media_player.wz_ma2", "idle", friendly_name="WZ MA 2", mass_player_type="player", active_queue="media_player.saga_wz"),
              st("media_player.fremd", "idle", friendly_name="Fremd", saga_display=str(didb)),
              st("media_player.mass_eigen", "idle", friendly_name="MA eigen", saga_display=str(did1), mass_player_type="player"),
              st("media_player.spoof_str", "idle", friendly_name="Spoof", saga_display="abc"),
              st("media_player.spoof_neg", "idle", friendly_name="Spoof2", saga_display="-1"),
              st("light.saga", "on", friendly_name="Licht", saga_display=str(did1))):
        STATES[x["entity_id"]] = x
    raum_ha.eigen_vergessen()
    dev1 = {"id": did1, "uid": A, "raum": "Küche", "name": "Kueche", "einstellungen": {}}
    ps = raum_ha.eigene_player(A, did1)
    ok("eigener Lautsprecher + eindeutiger MA-Zwilling freigegeben", [(p["entity_id"], p["zwilling"]) for p in ps]
       == [("media_player.saga_kueche", False), ("media_player.kueche_ma", True)], ps)
    ok("Entitaet mit mass_player_type nie, Nicht-media_player nie, Muell-Kennungen nie",
       all(p["entity_id"] not in ("media_player.mass_eigen", "light.saga", "media_player.spoof_str") for p in ps))
    ps2 = raum_ha.eigene_player(A, did2)
    ok("zwei Zwillinge (mehrdeutig) -> kein Zwilling, nur der eigene Player", [p["entity_id"] for p in ps2] == ["media_player.saga_wz"], ps2)
    ok("fremdes Display (Bert) bekommt im Konto von Anna nichts, auch wenn HA seine Kennung traegt",
       raum_ha.eigene_player(A, didb) == [] and raum_ha.eigene_player(A, 424242) == [], raum_ha.eigene_player(A, didb))
    from saga import raum_ki, raum_medien
    sp = raum_ki.medien_spieler(dev1)
    ok("medien_spieler nennt den eigenen Lautsprecher samt Spiegel als EINEN Player (eigen=True) mit stabiler Kennung, Ziel ist der Spiegel",
       [p["id"] for p in sp] == ["saga-eigen"] and all(p["eigen"] for p in sp) and sp[0]["entity_id"] == "media_player.kueche_ma" and sp[0]["spiegel"], sp)
    ok("ist_medien: eigene Entitaeten ja, fremde nein", raum_ha.ist_medien(A, "media_player.saga_kueche") and raum_ha.ist_medien(A, "media_player.kueche_ma")
       and not raum_ha.ist_medien(A, "media_player.fremd"))
    raum_medien._absenken(did1, A, dev1)
    ok("Ducking: der eigene Lautsprecher und sein Zwilling bekommen nie volume_set ueber HA",
       not any("volume_set" in c[1] for c in CALLS), [c for c in CALLS if "volume_set" in c[1]])
    ok("Ducking ueber HA nimmt eigene Player aus der Auswahl", [p for p in raum_ki.medien_spieler(dev1) if not p.get("eigen")] == [])
    # Sperrliste: gesperrte Anzeige-Domaene nie (z. B. eine Entitaet mit der Kennung, aber Domaene lock)
    # (nur media_player wird ueberhaupt betrachtet)
    ok("Zustand-Karte beachtet nur media_player", all(k.startswith("media_player.") for p in ps for k in [p["entity_id"]]))
    # Gesperrtes Display bekommt nichts
    with connect() as c, c:
        c.execute("UPDATE raum_device SET gesperrt=TRUE WHERE id=?", (did2,))
    raum_ha.eigen_vergessen()
    ok("gesperrtes Display: eigener Lautsprecher nicht freigegeben", raum_ha.eigene_player(A, did2) == [])
    s, d, _ = liste(tok)
    ok("gesperrtes Display fehlt in der Liste", {x["id"] for x in d["displays"]} == {did1, did3}, d)
    s, d, _ = befehl(tok, did2, {"befehl": "play"})
    ok("Befehl an ein gesperrtes Display -> 404", s == 404, (s, d))
    with connect() as c, c:
        c.execute("UPDATE raum_device SET gesperrt=FALSE WHERE id=?", (did2,))
    # /zustand des Displays zeigt den eigenen Lautsprecher als Kachel (ohne Handgriff, ohne Freigabe im Konto)
    raum_ha.eigen_vergessen()
    s, d, _ = call("GET", "/api/raum/v1/zustand?kann=ha,medien", d1, xsaga=False)
    ok("/zustand: eine Kachel fuer den eigenen Lautsprecher (ohne Freigabe im Konto), Display-Player und Spiegel stehen nicht doppelt dort",
       s == 200 and [m["id"] for m in d.get("medien", [])] == ["saga-eigen"], (s, d.get("medien")))
    s, d, _ = call("POST", "/api/raum/v1/medien/saga-eigen-ma/befehl", d1, {"befehl": "pausieren"}, xsaga=False)
    ok("die alte Kennung des Zwillings gibt es nicht mehr (404), er steckt im einen Player", s == 404, (s, d))
    ok("... fuer Sprache/Spiel nennt medien_spieler einen Player", [p["id"] for p in raum_ki.medien_spieler(dev1)] == ["saga-eigen"])
    s, d, _ = call("POST", "/api/raum/v1/medien/saga-eigen/befehl", d1, {"befehl": "pausieren"}, xsaga=False)
    ok("Befehl der Kachel an den eigenen Lautsprecher (Ziel: sein Spiegel) wird ausgefuehrt (media_pause an HA)", s == 200
       and any(c[1] == "POST /api/services/media_player/media_pause" for c in CALLS), (s, d))

    # --- DNS-Rebinding und Pinnen (netguard, im Testprozess) ----------------------------------------------------------------
    from saga import netguard
    with connect() as c, c:
        c.execute("UPDATE user_ha SET ma_url=? WHERE uid=?", (f"http://ma.example.test:{P2}", A))
    hosts("127.0.0.1, ma.example.test")
    lookup0, resolve0 = netguard.lookup, netguard.resolve
    try:
        ip1 = lambda ip, p: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, p))]
        netguard.lookup = lambda h, p=None, **k: ip1("127.0.0.1", p)
        netguard.resolve = lambda h, p, timeout=3.0: ip1("127.0.0.1", p)
        cl, r, ct = raum_bruecke._oeffnen(A, f"http://ma.example.test:{P2}/flow/ok", "")
        data = r.read()
        r.close()
        cl.close()
        ok("Name (MA) mit gepruefter Aufloesung: Verbindung geht, genau mit der gepruefften IP", data == MP3 and ct == "audio/mpeg", (len(data), ct))
        netguard.resolve = lambda h, p, timeout=3.0: ip1("127.0.0.9", p)             # DNS-Rebinding: zweite Aufloesung anders
        try:
            raum_bruecke._oeffnen(A, f"http://ma.example.test:{P2}/flow/ok", "")
            g = None
        except raum_bruecke._StromFehler as ex:
            g = ex.code
        ok("DNS-Rebinding (zweite Aufloesung = andere IP) -> abgelehnt, keine Verbindung", g == "raum_strom_ziel", g)
        netguard.resolve = lambda h, p, timeout=3.0: ip1("127.0.0.1", p) + ip1("10.9.9.9", p)    # eine zusaetzliche, nicht gepruefte IP
        try:
            raum_bruecke._oeffnen(A, f"http://ma.example.test:{P2}/flow/ok", "")
            g = None
        except raum_bruecke._StromFehler as ex:
            g = ex.code
        ok("zusaetzliche, nicht gepruefte IP in der Aufloesung -> abgelehnt", g == "raum_strom_ziel", g)
        netguard.lookup = lambda h, p=None, **k: ip1("0.0.0.0", p)
        try:
            raum_bruecke._oeffnen(A, f"http://ma.example.test:{P2}/flow/ok", "")
            g = None
        except raum_bruecke._StromFehler as ex:
            g = ex.code
        ok("MA-Name loest auf 0.0.0.0 -> abgelehnt", g == "raum_strom_ziel", g)
        # Host in der Adresse, der nicht der eingetragene ist (obwohl gleiche IP) -> abgelehnt
        netguard.lookup = lambda h, p=None, **k: ip1("127.0.0.1", p)
        netguard.resolve = lambda h, p, timeout=3.0: ip1("127.0.0.1", p)
        try:
            raum_bruecke._oeffnen(A, f"http://andere.example.test:{P2}/flow/ok", "")
            g = None
        except raum_bruecke._StromFehler as ex:
            g = ex.code
        ok("anderer Name mit derselben IP -> abgelehnt (Host muss exakt stimmen)", g == "raum_strom_ziel" or g == "raum_url_ziel", g)
        # Admin-Freigabe entzogen -> Verbindung gesperrt
        hosts("")
        try:
            raum_bruecke._oeffnen(A, f"http://ma.example.test:{P2}/flow/ok", "")
            g = None
        except raum_bruecke._StromFehler as ex:
            g = ex.code
        ok("Admin-Freigabe entzogen -> kein Abruf mehr", g in ("raum_strom_ziel", "raum_url_ziel"), g)
    finally:
        netguard.lookup, netguard.resolve = lookup0, resolve0
        with connect() as c, c:
            c.execute("UPDATE user_ha SET ma_url=? WHERE uid=?", (U2, A))
    hosts("127.0.0.1")

    # --- Rate-Limit --------------------------------------------------------------------------------------------------------
    poll(d2, 0, EP, timeout=10)
    # ein fremdes Konto (Bert) kann die Bremse von Annas Display nicht leeren (sonst saehe Anna 429 ohne eigenen Befehl)
    fremd = [befehl(tok_b, did2, {"befehl": "volume_set", "level": 0.2})[0] for _ in range(70)]
    s_a = befehl(tok, did2, {"befehl": "volume_set", "level": 0.2})[0]
    ok("fremdes Konto leert die Befehls-Bremse eines fremden Displays nicht", 429 in fremd and set(fremd) <= {404, 429} and s_a == 200,
       (sorted(set(fremd)), s_a))
    codes = [befehl(tok, did2, {"befehl": "volume_set", "level": 0.2})[0] for _ in range(75)]
    ok("Befehle je Display begrenzt (429 ab etwa 60 je Minute)", 200 in codes and 429 in codes and codes.index(429) <= 65, codes[:70])

    # --- Server-Log ohne Adressen und IDs ------------------------------------------------------------------------------------
    lg = os.environ.get("SAGA_SERVER_LOG")
    if lg and os.path.exists(lg):
        txt = open(lg, errors="replace").read()
        ok("Server-Log: keine Strom-ID, keine Upstream-Adresse, kein HA-Token", SID not in txt and sid not in txt and TOK_HA not in txt
           and "/flow/" not in txt and "Traceback" not in txt, [ln for ln in txt.splitlines() if "/flow/" in ln or "Traceback" in ln][:5])
    else:
        skip("Server-Log (SAGA_SERVER_LOG fehlt)")


def main():
    global BASE_HOSTS
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    snap_hosts = auth.settings(fresh=True).get("allowed_hosts") or ""
    snap_priv = auth.settings(fresh=True).get("allow_private_hosts")
    snap_api = dict(auth.settings(fresh=True).get("api") or {})
    BASE_HOSTS = ", ".join(h for h in (x.strip() for x in snap_hosts.split(",")) if h and not h.startswith("127.0.0.1:")
                           and h != "127.0.0.1" and h != "localhost")
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    auth.save_setting("api", {**(auth.DEFAULTS.get("api") or {}), **snap_api, "enabled": True, "group": ""})
    auth.save_setting("allow_private_hosts", False)
    auth.save_setting("allowed_hosts", BASE_HOSTS)
    for u, n in ((A, "Raum Bruecke A"), (BB, "Raum Bruecke B")):
        auth.create_user(u, PW, n)
    time.sleep(5.6)
    try:
        run()
    finally:
        cleanup()
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))
        auth.save_setting("allowed_hosts", snap_hosts)
        auth.save_setting("allow_private_hosts", bool(snap_priv))
        auth.save_setting("api", snap_api or dict(auth.DEFAULTS.get("api") or {}))


if __name__ == "__main__":
    socket.setdefaulttimeout(60)
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY-BRUECKE {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
