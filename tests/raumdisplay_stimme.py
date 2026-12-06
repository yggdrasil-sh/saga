"""Raumdisplay: ElevenLabs-Stimme (Ticket 3172, saga/raum_stimme.py) gegen eine Attrappe der ElevenLabs-API.

Die Reihe startet die Attrappe selbst auf Loopback (HK_FAKEELEVEN_PORT, Standard 18299); der Server muss sie als Basis kennen:
SAGA_ELEVENLABS_URL=http://127.0.0.1:18299 (tools/testumgebung/innen.sh setzt es fuer diese Reihe). Kein Aufruf an api.elevenlabs.io.

Prueft:
- Konto-Einstellung GET/PUT /api/settings/raum/stimme: Standard (kein Schluessel, Voice-ID, Modell, Zaehler 0), Pruefung der
  Eingaben (400), ohne Sitzung/X-Saga 401, sgr_ 403; Schluessel nur verschluesselt in user_kv ("enc:"), nie in einer Antwort
  (auch nicht gekuerzt) und nie im Log; "" loescht, fehlend laesst unveraendert; Grenzen 0/null = keine.
- Je Display GET/PUT /api/settings/raum/{id}/stimme (Standard lokal, bereit), fremdes Display 404, andere Schluessel bleiben.
- /zustand: Feld stimme NUR mit kann=stimme; elevenlabs nur eingestellt UND Schluessel UND Grenze nicht erreicht, sonst lokal.
- POST /api/raum/v1/stimme: 409 aus / kein_schluessel, 400 (Text 1-600, Rate), Stream kommt unveraendert durch (Pfad, Query
  output_format, xi-api-key, model_id an der Attrappe), Zaehler Tag/Monat und Rueckstellung beim Wechsel, Grenze -> 429 kontingent
  OHNE Aufruf der Attrappe, Fehlerabbildung (401/403 -> 502 schluessel, 429/quota_exceeded -> 429 kontingent, 500/Weiterleitung/leer
  -> 502 anbieter, zu langsam -> 504 zeit; Fehler zaehlen nicht), 2 gleichzeitige je Display, 120 je Minute, 10 MB Obergrenze,
  Abbruch durch das Display beendet den Aufruf an die Attrappe, Logzeile ohne Text und Schluessel.
- 3172b: 404/voice_not_found -> 502 stimme_unbekannt SOFORT (kein Warten bis zur Frist); Logzeile mit grund, phase und
  Status/Code des Anbieters; letzter Fehler/Erfolg je Konto in GET (letzter_fehler, letzter_erfolg); POST
  /api/settings/raum/stimme/test (ohne X-Saga 401, Erfolg mit ms und gezaehlten Zeichen, unbekannte Stimme, zu langsam,
  ohne Schluessel und ueber der Grenze ohne Aufruf, 6 je Minute).
Aufruf (Testumgebung): tools/testumgebung/umgebung.sh lauf server <slot> raumdisplay_stimme.py
Wegwerf-Konten st-*; raeumt auf."""
import http.client
import http.server
import json
import os
import socketserver
import sys
import threading
import time
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ki as K  # noqa: E402

import auth  # noqa: E402
from db import connect  # noqa: E402
from saga import raum, raum_stimme  # noqa: E402
from saga.core import TZ  # noqa: E402

A, B = "st-anna", "st-bert"
USERS = (A, B)
PORT = int(os.environ.get("HK_FAKEELEVEN_PORT", "18299"))
KEY = "xi-TESTSCHLUESSEL-KANARIE-3172"
KEY2 = "xi-ZWEITER-KANARIE-3172"
VOICE = "AbCdEfGhIjKlMnOpQrSt"
PCM = bytes((i * 7) % 256 for i in range(12000))
STIMME = "/api/raum/v1/stimme"
KONTO = "/api/settings/raum/stimme"
res = K.res

# --- Attrappe ---------------------------------------------------------------------------------------------------------------
calls, lock = [], threading.Lock()
ende_gesehen = threading.Event()          # ENDLOS: die Verbindung wurde vom Server getrennt


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        u = urlsplit(self.path)
        text = body.get("text", "")
        with lock:
            calls.append({"path": u.path, "q": parse_qs(u.query), "key": self.headers.get("xi-api-key"), "body": body})
        if "#E404" in text or "Unbekannt" in u.path:      # 3172b: ElevenLabs kennt die Stimme nicht (sofort, mit Body)
            return self.fail(404, b'{"detail":{"status":"voice_not_found","message":"A voice with the voice_id was not found."}}')
        if "#E401" in text:
            return self.fail(401, b'{"detail":{"status":"invalid_api_key"}}')
        if "#E400KEY" in text:                            # echtes Format von ElevenLabs bei falsch langem Schluessel
            return self.fail(400, b'{"detail":{"type":"authentication_error","code":"invalid_api_key",'
                                  b'"status":"invalid_api_key_length","message":"x"}}')
        if "#E403" in text:
            return self.fail(403, b"{}")
        if "#E429" in text:
            return self.fail(429, b"{}")
        if "#QUOTA" in text:
            return self.fail(401, b'{"detail":{"status":"quota_exceeded","message":"x"}}')
        if "#E500" in text:
            return self.fail(500, b"boom")
        if "#REDIR" in text:
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:%d/anderswo" % PORT)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if "#LANGSAM" in text:
            time.sleep(6.5)
        self.send_response(200)
        self.send_header("Content-Type", "audio/pcm")
        self.end_headers()
        try:
            if "#LEER" in text:
                return
            if "#GROSS" in text:
                blk = b"\x01\x02" * 32768
                for _ in range(176):                       # 11 MB
                    self.wfile.write(blk)
                return
            if "#ENDLOS" in text:
                for _ in range(300):
                    self.wfile.write(b"\x00" * 2000)
                    self.wfile.flush()
                    time.sleep(0.1)
                return
            pause = 1.0 if "#GLEICH" in text else 0.05
            for i in range(0, len(PCM), 4000):
                self.wfile.write(PCM[i:i + 4000])
                self.wfile.flush()
                time.sleep(pause)
        except (BrokenPipeError, ConnectionResetError, OSError):
            ende_gesehen.set()

    def fail(self, code, body):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def ncalls():
    with lock:
        return len(calls)


def letzter():
    with lock:
        return dict(calls[-1]) if calls else {}


# --- Hilfen -----------------------------------------------------------------------------------------------------------------
def ok(n, c, info=""):
    K.ok(n if c else f"{n} -- {str(info)[:700]}", c)


def pg(sql, args=()):
    with connect() as c:
        return c.execute(sql, args).fetchall()


def bearer(tok):
    return {"Authorization": "Bearer " + tok}


def roh(path, hdr, body=None, method="POST", lesen=True, timeout=30):
    """Rohe Anfrage -> (Status, Koerper-Bytes, Kopfzeilen)."""
    c = http.client.HTTPConnection(K.B_.hostname, K.B_.port, timeout=timeout)
    h = {"Host": K.HOST}
    h.update(hdr)
    raw = None
    if body is not None:
        h["Content-Type"] = "application/json"
        raw = json.dumps(body)
    c.request(method, path, body=raw, headers=h)
    r = c.getresponse()
    data = r.read() if lesen else b""
    hd = {k.lower(): v for k, v in r.getheaders()}
    st = r.status
    c.close()
    return st, data, hd


def stimme(tok, text, rate=24000, **kw):
    st, data, hd = roh(STIMME, bearer(tok), {"text": text, "rate": rate}, **kw)
    try:
        return st, json.loads(data), hd
    except ValueError:
        return st, data, hd


def konto_put(uid, body, hdr=None):
    return K.req("PUT", KONTO, K.ck(uid), body, hdr)


def konto_get(uid):
    return K.req("GET", KONTO, K.ck(uid))[1]["elevenlabs"]


def dsp(m, did, cookie, body=None, xsaga=True):
    c = http.client.HTTPConnection(K.B_.hostname, K.B_.port, timeout=30)
    h = {"Host": K.HOST}
    if cookie:
        h["Cookie"] = "saga=" + cookie
        if xsaga:
            h["X-Saga"] = "1"
    raw = None
    if body is not None:
        h["Content-Type"] = "application/json"
        raw = json.dumps(body)
    c.request(m, f"/api/settings/raum/{did}/stimme", body=raw, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data.decode("utf-8", "replace")


def zustand(tok, kann=None):
    q = "?kann=" + kann if kann else ""
    return K.req("GET", "/api/raum/v1/zustand" + q, hdr=bearer(tok))


def kv(uid, k):
    r = pg("SELECT v FROM user_kv WHERE uid=? AND k=?", (uid, k))
    return r[0][0] if r else None


def kv_setzen(uid, k, d):
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, k, json.dumps(d)))


def einst(did):
    r = pg("SELECT einstellungen FROM raum_device WHERE id=?", (did,))
    v = r[0][0] if r else None
    return v if isinstance(v, dict) else json.loads(v or "{}")


def cleanup():
    from saga.userdata import delete_user_data
    for u in USERS:
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)
    with connect() as c, c:
        c.execute("DELETE FROM raum_device WHERE uid LIKE 'st-%'")
        c.execute("DELETE FROM user_kv WHERE uid LIKE 'st-%'")


def log_text():
    lg = os.environ.get("SAGA_SERVER_LOG")
    if not lg or not os.path.exists(lg):
        return None
    with open(lg, encoding="utf-8", errors="replace") as f:
        return f.read()


# --- Teile ------------------------------------------------------------------------------------------------------------------
def part_konto():
    k = konto_get(A)
    ok(f"Konto Standard: kein Schluessel, Standard-Voice, Modell, keine Grenzen, Zaehler 0 ({k})",
       k["has_key"] is False and k["voice_id"] == raum_stimme.STANDARD_VOICE and k["model"] == "eleven_flash_v2_5"
       and k["limit_tag"] is None and k["limit_monat"] is None and k["zaehler"]["tag"] == 0 and k["zaehler"]["monat"] == 0
       and k["zaehler"]["tag_datum"] == datetime.now(TZ).strftime("%Y-%m-%d") and k["zaehler"]["monat_id"] == datetime.now(TZ).strftime("%Y-%m"), k)
    s, _ = K.req("GET", KONTO)
    ok(f"Konto ohne Sitzung 401 ({s})", s == 401)
    s, _ = K.req("PUT", KONTO, K.ck(A), {"api_key": KEY}, hdr={"X-Saga": "0"})
    ok(f"Konto PUT ohne X-Saga 401 ({s})", s == 401)
    for name, b in (("leer", {}), ("unbekanntes Feld", {"x": 1}), ("Schluessel keine Zeichenkette", {"api_key": 5}),
                    ("Schluessel mit Leerzeichen", {"api_key": "a b"}), ("Schluessel zu lang", {"api_key": "k" * 201}),
                    ("Voice zu kurz", {"voice_id": "abc"}), ("Voice mit Sonderzeichen", {"voice_id": "abc/../defghij"}),
                    ("Voice zu lang", {"voice_id": "a" * 41}), ("Grenze negativ", {"limit_tag": -1}),
                    ("Grenze Zeichenkette", {"limit_monat": "5"}), ("Grenze bool", {"limit_tag": True}), ("Grenze Kommazahl", {"limit_tag": 1.5})):
        s, d = konto_put(A, b)
        ok(f"Konto PUT ungueltig ({name}) -> 400 ({s})", s == 400, d)
    ok("nach ungueltigen Anfragen unveraendert", konto_get(A)["has_key"] is False)
    # Schluessel setzen: verschluesselt, nie zurueck
    s, d = konto_put(A, {"api_key": KEY})
    raw = json.dumps(d)
    ok(f"Schluessel gesetzt: has_key, Antwort ohne Schluessel ({s})", s == 200 and d["elevenlabs"]["has_key"] is True and KEY not in raw and KEY[:6] not in raw, d)
    v = kv(A, "raum.stimme") or ""
    ok("in user_kv nur enc:..., kein Klartext", '"enc:' in v and KEY not in v and "KANARIE" not in v, v[:200])
    ok("auth._dec gibt den Schluessel zurueck", auth._dec(json.loads(v)["key"]) == KEY)
    ok("GET ohne Schluessel in der Antwort", KEY not in json.dumps(K.req("GET", KONTO, K.ck(A))[1]))
    # fehlender Schluessel bleibt, Voice und Grenzen
    s, d = konto_put(A, {"voice_id": VOICE, "limit_tag": 1000, "limit_monat": 5000})
    e = d["elevenlabs"]
    ok(f"Voice und Grenzen gesetzt, Schluessel bleibt ({s})", s == 200 and e["has_key"] and e["voice_id"] == VOICE and e["limit_tag"] == 1000 and e["limit_monat"] == 5000, d)
    s, d = konto_put(A, {"limit_tag": 0, "limit_monat": None})
    e = d["elevenlabs"]
    ok("Grenze 0 und null = keine Grenze", e["limit_tag"] is None and e["limit_monat"] is None and e["voice_id"] == VOICE, d)
    # fremdes Konto sieht nichts davon
    eb = konto_get(B)
    ok("anderes Konto: eigener Zustand (kein Schluessel, Standard-Voice)", eb["has_key"] is False and eb["voice_id"] == raum_stimme.STANDARD_VOICE
       and eb["voice_standard"] is True, eb)
    # Rollout-Auflage: Standard ist eine allgemeine premade-Stimme (fuer alle Konten), keine persoenliche Voice-ID im Code
    ok("Standard-Voice ist die allgemeine premade-Stimme, keine persoenliche im Code",
       raum_stimme.STANDARD_VOICE == "JBFqnCBsd6RMkjVDRZzb")
    ok("eigene Voice: voice_standard false", konto_get(A)["voice_standard"] is False)
    s, d = konto_put(A, {"voice_id": "  "})
    e = d["elevenlabs"]
    ok(f"Voice leer -> wieder die Standardstimme, Grenzen und Schluessel bleiben ({s})",
       s == 200 and e["voice_id"] == raum_stimme.STANDARD_VOICE and e["voice_standard"] is True and e["has_key"]
       and "voice_id" not in json.loads(kv(A, "raum.stimme")), d)
    s, d = konto_put(A, {"voice_id": VOICE})
    ok(f"Voice wieder eigene ({s})", s == 200 and d["elevenlabs"]["voice_id"] == VOICE)


def part_display(did, tok, did_b, tok_b):
    cA, cB = K.ck(A), K.ck(B)
    s, d = dsp("GET", did, cA)
    ok(f"Display Standard lokal, bereit mit Schluessel ({s})", s == 200 and d == {"stimme": "lokal", "bereit": True}, d)
    s, d = K.req("PUT", f"/api/settings/raum/{did}/theme", cA, {"theme": "dunkel"})
    for name, b in (("leer", {}), ("unbekannter Wert", {"stimme": "azure"}), ("Zahl", {"stimme": 1}), ("Zusatzfeld", {"stimme": "lokal", "x": 1})):
        s, d = dsp("PUT", did, cA, b)
        ok(f"Display PUT ungueltig ({name}) -> 400 ({s})", s == 400, d)
    s, d = dsp("PUT", did, cA, {"stimme": "elevenlabs"})
    ok(f"Display auf elevenlabs ({s})", s == 200 and d == {"stimme": "elevenlabs", "bereit": True}, d)
    e = einst(did)
    ok("einstellungen.stimme gesetzt, theme bleibt", e.get("stimme") == "elevenlabs" and e.get("theme") == "dunkel", e)
    s, d = dsp("GET", did, cB)
    ok(f"fremdes Display GET 404 ({s})", s == 404)
    s, d = dsp("PUT", did, cB, {"stimme": "lokal"})
    ok(f"fremdes Display PUT 404, unveraendert ({s})", s == 404 and einst(did).get("stimme") == "elevenlabs")
    s, _ = dsp("GET", did, None)
    ok(f"ohne Sitzung 401 ({s})", s == 401)
    s, _ = dsp("PUT", did, cA, {"stimme": "lokal"}, xsaga=False)
    ok(f"PUT ohne X-Saga 401 ({s})", s == 401 and einst(did).get("stimme") == "elevenlabs")
    s2, _, _ = roh(KONTO, bearer(tok), method="GET")
    ok(f"sgr_ an der Konto-Einstellung abgelehnt ({s2})", s2 in (401, 403))
    s2, _, _ = roh(f"/api/settings/raum/{did}/stimme", bearer(tok), method="GET")
    ok(f"sgr_ an der Display-Einstellung abgelehnt ({s2})", s2 in (401, 403))
    # Bert: Display auf elevenlabs, aber kein Schluessel -> nicht bereit
    s, d = dsp("PUT", did_b, cB, {"stimme": "elevenlabs"})
    ok(f"ohne Schluessel: gespeichert, aber nicht bereit ({s})", s == 200 and d == {"stimme": "elevenlabs", "bereit": False}, d)


def part_zustand(did, tok, tok_b):
    s, d = zustand(tok, "ha,stimme")
    ok(f"zustand mit kann=stimme: elevenlabs + Raten ({s})", s == 200 and d.get("stimme") == {"anbieter": "elevenlabs", "raten": [16000, 22050, 24000, 44100]}, d.get("stimme"))
    s, d = zustand(tok)
    ok("zustand ohne kann: kein Feld stimme", s == 200 and "stimme" not in d)
    s, d = zustand(tok, "ha")
    ok("zustand mit kann=ha: kein Feld stimme", s == 200 and "stimme" not in d)
    s, d = zustand(tok_b, "stimme")
    ok("Display ohne Schluessel: lokal", s == 200 and d.get("stimme", {}).get("anbieter") == "lokal" and d["stimme"]["raten"], d.get("stimme"))
    s, d = dsp("PUT", did, K.ck(A), {"stimme": "lokal"})
    s, d = zustand(tok, "stimme")
    ok("Display auf lokal: lokal", d.get("stimme", {}).get("anbieter") == "lokal", d.get("stimme"))
    dsp("PUT", did, K.ck(A), {"stimme": "elevenlabs"})


def part_pruefung(did, tok, did2, tok2, tok_b):
    n0 = ncalls()
    s, d, _ = stimme(tok2, "Hallo")
    ok(f"Display ohne Einstellung: 409 aus ({s})", s == 409 and d == {"fehler": "aus"}, d)
    s, d, _ = stimme(tok_b, "Hallo")
    ok(f"ohne Schluessel: 409 kein_schluessel ({s})", s == 409 and d == {"fehler": "kein_schluessel"}, d)
    s = roh(STIMME, {}, {"text": "x", "rate": 24000})[0]
    ok(f"ohne Token 401 ({s})", s == 401)
    for name, b in (("Text leer", {"text": "", "rate": 24000}), ("nur Leerzeichen", {"text": "   ", "rate": 24000}),
                    ("Text fehlt", {"rate": 24000}), ("Text zu lang", {"text": "a" * 601, "rate": 24000}),
                    ("Text keine Zeichenkette", {"text": 5, "rate": 24000}), ("Rate fehlt", {"text": "Hallo"}),
                    ("Rate nicht erlaubt", {"text": "Hallo", "rate": 8000}), ("Rate Zeichenkette", {"text": "Hallo", "rate": "24000"}),
                    ("Rate bool", {"text": "Hallo", "rate": True})):
        st, data, _ = roh(STIMME, bearer(tok), b)
        ok(f"POST ungueltig ({name}) -> 400 anfrage ({st})", st == 400 and json.loads(data) == {"fehler": "anfrage"}, data)
    st, data, _ = roh(STIMME, dict(bearer(tok), **{"Content-Type": "text/plain"}), None)
    ok(f"POST ohne Koerper -> 400 ({st})", st == 400)
    ok("nichts an die Attrappe gegangen", ncalls() == n0, ncalls() - n0)
    s, d, _ = stimme(tok, "a" * 600, 16000)
    ok(f"genau 600 Zeichen sind erlaubt ({s})", s == 200, d)


def part_strom(did, tok):
    n0 = ncalls()
    z0 = konto_get(A)["zaehler"]
    text = "Hallo Welt, das ist ein Satz."
    t0 = time.time()
    st, data, hd = stimme(tok, text, 24000)
    ok(f"Stream 200, PCM unveraendert, Content-Type ({st}, {len(data)} Bytes, {hd.get('content-type')})",
       st == 200 and data == PCM and hd.get("content-type") == "audio/L16; rate=24000; channels=1", (st, hd))
    ok("Cache-Control no-store", hd.get("cache-control") == "no-store")
    c = letzter()
    ok(f"Attrappe: Pfad, output_format, Schluessel, Modell, Text ({c.get('path')}, {c.get('q')})",
       ncalls() == n0 + 1 and c["path"] == f"/v1/text-to-speech/{VOICE}/stream" and c["q"] == {"output_format": ["pcm_24000"]}
       and c["key"] == KEY and c["body"] == {"text": text, "model_id": "eleven_flash_v2_5"}, c)
    z1 = konto_get(A)["zaehler"]
    ok(f"Zaehler Tag und Monat wachsen um die Textlaenge ({z0['tag']} -> {z1['tag']})",
       z1["tag"] == z0["tag"] + len(text) and z1["monat"] == z0["monat"] + len(text), z1)
    for rate in (16000, 22050, 44100):
        st, data, hd = stimme(tok, "Kurz.", rate)
        ok(f"Rate {rate}: output_format und Content-Type ({st})", st == 200 and letzter()["q"] == {"output_format": [f"pcm_{rate}"]}
           and hd.get("content-type") == f"audio/L16; rate={rate}; channels=1", hd)
    z2 = konto_get(A)["zaehler"]
    ok("Zaehler addiert", z2["tag"] == z1["tag"] + 15, z2)
    # anderer Schluessel -> geht am Kopf an die Attrappe
    konto_put(A, {"api_key": KEY2})
    stimme(tok, "Wechsel")
    ok("neuer Schluessel wird benutzt", letzter()["key"] == KEY2)
    konto_put(A, {"api_key": KEY})
    # Tag/Monat zuruecksetzen beim Wechsel
    z = konto_get(A)["zaehler"]
    kv_setzen(A, "raum.stimme_zaehler", {"tag_datum": "2000-01-01", "tag": 777, "monat_id": datetime.now(TZ).strftime("%Y-%m"), "monat": z["monat"]})
    z3 = konto_get(A)["zaehler"]
    ok(f"anderer Tag: Tageszaehler 0, Monat bleibt ({z3})", z3["tag"] == 0 and z3["monat"] == z["monat"], z3)
    kv_setzen(A, "raum.stimme_zaehler", {"tag_datum": "2000-01-01", "tag": 777, "monat_id": "2000-01", "monat": 9999})
    z4 = konto_get(A)["zaehler"]
    ok(f"anderer Monat: beide 0 ({z4})", z4["tag"] == 0 and z4["monat"] == 0, z4)
    stimme(tok, "Nach dem Wechsel")
    z5 = konto_get(A)["zaehler"]
    ok("nach dem Wechsel zaehlt es bei 0 neu", z5["tag"] == 16 and z5["monat"] == 16, z5)
    _ = t0


def part_grenze(did, tok):
    kv_setzen(A, "raum.stimme_zaehler", {"tag_datum": datetime.now(TZ).strftime("%Y-%m-%d"), "tag": 90, "monat_id": datetime.now(TZ).strftime("%Y-%m"), "monat": 90})
    konto_put(A, {"limit_tag": 100, "limit_monat": 5000})
    n0 = ncalls()
    st, d, _ = stimme(tok, "12345678901")           # 11 Zeichen: 90 + 11 > 100
    ok(f"ueber der Tagesgrenze: 429 kontingent ohne Aufruf ({st})", st == 429 and d == {"fehler": "kontingent"} and ncalls() == n0, d)
    ok("Zaehler unveraendert", konto_get(A)["zaehler"]["tag"] == 90)
    st, d, _ = stimme(tok, "1234567890")             # genau 100
    ok(f"genau bis zur Grenze: 200 ({st})", st == 200 and ncalls() == n0 + 1, d)
    ok("Zaehler = Grenze", konto_get(A)["zaehler"]["tag"] == 100)
    s, d = zustand(tok, "stimme")
    ok("Grenze erreicht: zustand sagt lokal", d.get("stimme", {}).get("anbieter") == "lokal", d.get("stimme"))
    s, d = dsp("GET", did, K.ck(A))
    ok("Grenze erreicht: bereit false", d == {"stimme": "elevenlabs", "bereit": False}, d)
    st, d, _ = stimme(tok, "x")
    ok(f"jede weitere Anfrage 429 kontingent, ohne Aufruf ({st})", st == 429 and d == {"fehler": "kontingent"} and ncalls() == n0 + 1, d)
    # Monatsgrenze
    konto_put(A, {"limit_tag": None, "limit_monat": 95})
    st, d, _ = stimme(tok, "123456")                 # monat 100 + 6 > 95
    ok(f"Monatsgrenze: 429 kontingent ({st})", st == 429 and d == {"fehler": "kontingent"} and ncalls() == n0 + 1, d)
    s, d = zustand(tok, "stimme")
    ok("Monatsgrenze erreicht: lokal", d.get("stimme", {}).get("anbieter") == "lokal")
    konto_put(A, {"limit_tag": None, "limit_monat": None})
    s, d = zustand(tok, "stimme")
    ok("Grenzen entfernt: wieder elevenlabs", d.get("stimme", {}).get("anbieter") == "elevenlabs")
    st, d, _ = stimme(tok, "Frei")
    ok(f"ohne Grenze wieder 200 ({st})", st == 200)


def part_fehler(tok):
    z0 = konto_get(A)["zaehler"]
    for marke, code, fehler in (("#E401", 502, "schluessel"), ("#E400KEY", 502, "schluessel"), ("#E403", 502, "schluessel"), ("#E429", 429, "kontingent"),
                                ("#QUOTA", 429, "kontingent"), ("#E500", 502, "anbieter"), ("#REDIR", 502, "anbieter"), ("#LEER", 502, "anbieter")):
        n0 = ncalls()
        st, d, _ = stimme(tok, "Fehler " + marke)
        ok(f"Anbieter {marke} -> {code} {fehler} ({st})", st == code and d == {"fehler": fehler} and ncalls() == n0 + 1, d)
    ok("Fehler zaehlen nicht", konto_get(A)["zaehler"]["tag"] == z0["tag"], konto_get(A)["zaehler"])
    # 3172b: unbekannte Stimme kommt sofort als eigener Grund durch und steht als letzter Fehler beim Konto
    n0, t0 = ncalls(), time.time()
    st, d, _ = stimme(tok, "Unbekannte Stimme #E404")
    dt = time.time() - t0
    ok(f"Anbieter 404 voice_not_found -> 502 stimme_unbekannt sofort ({st}, {dt:.2f} s)",
       st == 502 and d == {"fehler": "stimme_unbekannt"} and ncalls() == n0 + 1 and dt < 1.0, (d, dt))
    lf = konto_get(A)["letzter_fehler"]
    ok("letzter Fehler beim Konto: stimme_unbekannt mit Zeit", isinstance(lf, dict) and lf["code"] == "stimme_unbekannt"
       and abs(lf["zeit"] - time.time()) < 30, lf)
    n0 = ncalls()
    t0 = time.time()
    st, d, _ = stimme(tok, "Zu langsam #LANGSAM")
    dt = time.time() - t0
    ok(f"zu langsam -> 504 zeit nach ca. 5 s ({st}, {dt:.1f} s)", st == 504 and d == {"fehler": "zeit"} and 4.5 < dt < 6.4, (d, dt))
    time.sleep(2.5)                                  # die Attrappe schlaeft noch
    ok("Zeitueberschreitung zaehlt nicht", konto_get(A)["zaehler"]["tag"] == z0["tag"])
    # nach Fehlern sind die Plaetze frei
    st, d, _ = stimme(tok, "Wieder gut")
    ok(f"danach geht es wieder ({st})", st == 200, d)
    e = konto_get(A)
    ok("nach Erfolg: letzter_erfolg >= Zeit des letzten Fehlers", isinstance(e["letzter_erfolg"], int)
       and e["letzter_erfolg"] >= e["letzter_fehler"]["zeit"] and e["letzter_fehler"]["code"] == "zeit", e)


def part_test():
    """3172b: Knopf "Stimme testen" (POST /api/settings/raum/stimme/test)."""
    T_ = KONTO + "/test"
    s, _ = K.req("POST", T_, K.ck(A), {}, {"X-Saga": "0"})
    ok(f"Test ohne X-Saga 401 ({s})", s == 401)
    z0, n0 = konto_get(A)["zaehler"]["tag"], ncalls()
    s, d = K.req("POST", T_, K.ck(A), {})
    c = letzter()
    ok(f"Test mit eigener Stimme: ok, ms, ein Aufruf mit kurzem Satz ({s})", s == 200 and d.get("ok") is True and isinstance(d.get("ms"), int)
       and ncalls() == n0 + 1 and c["path"] == f"/v1/text-to-speech/{VOICE}/stream" and c["body"]["text"] == raum_stimme.TEST_TEXT
       and c["key"] == KEY, (d, c))
    e = konto_get(A)
    ok("Test zaehlt die Zeichen und setzt letzter_erfolg", e["zaehler"]["tag"] == z0 + len(raum_stimme.TEST_TEXT)
       and abs(e["letzter_erfolg"] - time.time()) < 30, e)
    konto_put(A, {"voice_id": "UnbekannteStimme0001"})
    t0 = time.time()
    s, d = K.req("POST", T_, K.ck(A), {})
    dt = time.time() - t0
    ok(f"Test mit unbekannter Stimme: ok false, stimme_unbekannt, sofort ({s}, {dt:.2f} s)",
       s == 200 and d.get("ok") is False and d.get("fehler") == "stimme_unbekannt" and dt < 1.5, (d, dt))
    ok("letzter Fehler jetzt stimme_unbekannt", konto_get(A)["letzter_fehler"]["code"] == "stimme_unbekannt")
    konto_put(A, {"voice_id": VOICE})
    n0 = ncalls()
    s, d = K.req("POST", T_, K.ck(B), {})
    ok(f"Test ohne Schluessel: kein_schluessel, ohne Aufruf ({s})", s == 200 and d == {"ok": False, "fehler": "kein_schluessel"} and ncalls() == n0, d)
    konto_put(A, {"limit_tag": konto_get(A)["zaehler"]["tag"] + 1})
    s, d = K.req("POST", T_, K.ck(A), {})
    ok(f"Test ueber der Grenze: grenze, ohne Aufruf ({s})", s == 200 and d == {"ok": False, "fehler": "grenze"} and ncalls() == n0
       and konto_get(A)["letzter_fehler"]["code"] == "grenze", d)
    konto_put(A, {"limit_tag": None})
    gesehen = []
    for _ in range(raum_stimme.TEST_PRO_MIN):
        s, d = K.req("POST", T_, K.ck(A), {})
        gesehen.append(s)
        if s == 429:
            break
    ok(f"Test hoechstens {raum_stimme.TEST_PRO_MIN} je Minute -> 429 ({gesehen})", gesehen[-1] == 429 and len(gesehen) <= raum_stimme.TEST_PRO_MIN, gesehen)


def part_gleichzeitig(tok):
    out = []

    def lauf():
        out.append(stimme(tok, "Gleichzeitig #GLEICH")[0])
    ts = [threading.Thread(target=lauf) for _ in range(2)]
    for x in ts:
        x.start()
    time.sleep(0.6)
    st, d, hd = stimme(tok, "Dritte")
    ok(f"3. gleichzeitige Anfrage: 429 zu_viele mit Retry-After ({st}, {hd.get('retry-after')})", st == 429 and d == {"fehler": "zu_viele"} and hd.get("retry-after"), d)
    for x in ts:
        x.join()
    ok(f"die beiden anderen laufen durch ({out})", out == [200, 200], out)
    st, d, _ = stimme(tok, "Danach")
    ok(f"danach sind die Plaetze frei ({st})", st == 200, d)


def part_gross(tok):
    st, data, hd = stimme(tok, "Sehr gross #GROSS")
    ok(f"Antwort hoechstens 10 MB ({st}, {len(data)} Bytes)", st == 200 and 0 < len(data) <= 10 * 1024 * 1024 and len(data) > 8 * 1024 * 1024, len(data))


def part_abbruch(tok):
    ende_gesehen.clear()
    s = http.client.HTTPConnection(K.B_.hostname, K.B_.port, timeout=30)
    s.request("POST", STIMME, body=json.dumps({"text": "Endlos #ENDLOS", "rate": 16000}),
              headers=dict(bearer(tok), **{"Host": K.HOST, "Content-Type": "application/json"}))
    r = s.getresponse()
    erst = r.read(500)
    ok(f"Abbruch: Strom beginnt ({r.status}, {len(erst)} Bytes)", r.status == 200 and len(erst) > 0)
    s.close()                                         # Display trennt
    ok("Abbruch: der Aufruf an die Attrappe wird beendet", ende_gesehen.wait(8), "Attrappe sah kein Trennen")
    # zwei abgebrochene Abrufe belegen keine Plaetze mehr: sofort ein dritter und vierter gleichzeitig
    for _ in range(2):
        c = http.client.HTTPConnection(K.B_.hostname, K.B_.port, timeout=30)
        c.request("POST", STIMME, body=json.dumps({"text": "Endlos #ENDLOS", "rate": 16000}),
                  headers=dict(bearer(tok), **{"Host": K.HOST, "Content-Type": "application/json"}))
        c.getresponse().read(500)
        c.close()
    time.sleep(1.0)
    st, d, _ = stimme(tok, "Nach dem Abbruch")
    ok(f"nach zwei Abbruechen sofort 200, Plaetze frei ({st})", st == 200, d)


def part_rate(tok_r):
    codes = []
    for _ in range(125):
        codes.append(roh(STIMME, bearer(tok_r), {"text": "", "rate": 24000})[0])
    ok(f"120 je Minute: danach 429 ({codes.count(400)}x 400, {codes.count(429)}x 429)", codes.count(400) == 120 and codes.count(429) == 5, codes[-8:])
    st, data, hd = roh(STIMME, bearer(tok_r), {"text": "x", "rate": 24000})
    ok("429 mit Retry-After und fehler zu_viele", st == 429 and json.loads(data) == {"fehler": "zu_viele"} and hd.get("retry-after"), data)


def part_schluessel_weg(did, tok):
    s, d = konto_put(A, {"api_key": ""})
    ok(f"Schluessel geloescht: has_key false ({s})", s == 200 and d["elevenlabs"]["has_key"] is False, d)
    v = kv(A, "raum.stimme") or ""
    ok("in user_kv kein Schluessel mehr", "enc:" not in v, v)
    n0 = ncalls()
    st, d, _ = stimme(tok, "Hallo")
    ok(f"ohne Schluessel 409 kein_schluessel, ohne Aufruf ({st})", st == 409 and d == {"fehler": "kein_schluessel"} and ncalls() == n0, d)
    s, d = zustand(tok, "stimme")
    ok("ohne Schluessel lokal", d.get("stimme", {}).get("anbieter") == "lokal")
    s, d = dsp("GET", did, K.ck(A))
    ok("bereit false", d == {"stimme": "elevenlabs", "bereit": False}, d)


def part_log():
    lg = log_text()
    if lg is None:
        K.ok("Server-Log geprueft (uebersprungen: SAGA_SERVER_LOG fehlt)", True)
        return
    ok("Log ohne Schluessel", KEY not in lg and KEY2 not in lg and "KANARIE" not in lg)
    ok("Log ohne Texte", "Hallo Welt" not in lg and "Gleichzeitig" not in lg and "Endlos" not in lg)
    import re
    zeilen = [x for x in lg.splitlines() if "stimme: display=" in x]
    rx = re.compile(r"stimme: display=(?:\d+|test) zeichen=\d+ erstes_byte_ms=\d+ gesamt_ms=\d+ status=\d+"
                    r"(?: grund=[a-z_]+)?(?: phase=[a-z]+)?(?: anbieter_status=\d+)?(?: anbieter_code=[a-z0-9_]+)?$")
    ok(f"Logzeilen im festen Format ({len(zeilen)})", len(zeilen) > 5 and all(rx.search(x) for x in zeilen), [x for x in zeilen if not rx.search(x)][:3])
    ok("3172b: unbekannte Stimme im Log mit Grund, Phase und Code des Anbieters",
       any("status=502 grund=stimme_unbekannt phase=kopf anbieter_status=404 anbieter_code=voice_not_found" in x for x in zeilen))
    ok("3172b: Zeitueberschreitung im Log als phase=kopf (ElevenLabs hat nichts geschickt)",
       any("status=504 grund=zeit phase=kopf" in x for x in zeilen))
    ok("3172b: Test-Knopf im Log (display=test)", any("display=test" in x for x in zeilen))


def part_aufraeumen():
    from saga.userdata import delete_user_data
    kv_setzen(B, "raum.stimme", {"key": auth._enc(KEY)})
    kv_setzen(B, "raum.stimme_zaehler", {"tag": 1})
    delete_user_data(B, drop_user=True)
    ok("Konto loeschen entfernt Schluessel und Zaehler", not pg("SELECT 1 FROM user_kv WHERE uid=? AND k LIKE 'raum.stimme%'", (B,)))


def main():
    prev = auth.settings(fresh=True)
    pv_raum = dict(prev.get("raum") or auth.DEFAULTS["raum"])
    cleanup()
    srv = Srv(("127.0.0.1", PORT), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for u in USERS:
            auth.create_user(u, K.PW, u)
        cur = dict(auth.settings(fresh=True).get("raum") or auth.DEFAULTS["raum"])
        cur.update(enabled=True, groups=[], api_key="")
        auth.save_setting("raum", cur)
        auth.settings(fresh=True)
        time.sleep(K.WAIT)
        did, tok = raum.anlegen(A, "Kueche A", "EG")
        did2, tok2 = raum.anlegen(A, "Bad A")
        did3, tok3 = raum.anlegen(A, "Flur A")
        did_b, tok_b = raum.anlegen(B, "Kueche B")
        K.test_flush()
        part_konto()
        part_display(did, tok, did_b, tok_b)
        part_zustand(did, tok, tok_b)
        part_pruefung(did, tok, did2, tok2, tok_b)
        part_strom(did, tok)
        part_grenze(did, tok)
        part_fehler(tok)
        part_test()
        part_gleichzeitig(tok)
        part_gross(tok)
        part_abbruch(tok)
        dsp("PUT", did3, K.ck(A), {"stimme": "elevenlabs"})
        part_rate(tok3)
        part_log()
        part_schluessel_weg(did, tok)
        part_aufraeumen()
    finally:
        srv.shutdown()
        auth.save_setting("raum", dict(pv_raum, api_key=""))
        cleanup()
    print(f"\nRaumdisplay Stimme (3172) {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER", flush=True)
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
