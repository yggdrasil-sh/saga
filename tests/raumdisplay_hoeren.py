"""Raumdisplay: Spracherkennung ueber Saga als Rueckfall (Bugs-DB 2972, saga/raum_hoeren.py + Kern ai_stt.durchreichen).

Prueft (HTTP gegen HK_TEST_BASE + Fake-Diktat tests/fakewhisper.py, dazu im Prozess gegen DATABASE_URL):
- Schalter je Display, Standard aus: POST /api/raum/v1/hoeren -> 403 raum_hoeren_aus, nichts an den Dienst; an -> 200
  {text, dur, lang, cut} (Ogg und WAV), Sprache aus Query, Display-Einstellung oder Anfrage; lang ungueltig -> 400 lang.
  GET /api/raum/v1/hoeren sagt dem Display an/verfuegbar/formate.
- Zugang ueber raum.raum_device: gesperrt -> 403 raum.CODE_GESPERRT, Admin-Schalter Raumdisplays aus -> 403
  raum.CODE_NICHT_ERLAUBT (je nichts gesendet). Diktat nicht eingerichtet -> 503 raum_hoeren_nicht_eingerichtet.
  Besitzer ohne Faehigkeit ai -> 403 raum_hoeren_keine_ki, dictation=device -> 403 raum_hoeren_nur_geraet (2990; Grund in GET
  und Settings-API, auch waehrend des Hochladens, nichts an den Dienst); Einwilligung der Kollegin gilt weiter nicht.
- Settings-API GET/PUT /api/settings/raum/{id}/hoeren: {an, verfuegbar, hinweis}; fremdes Display 404, ohne Sitzung
  401, sgr_ 403 raum.CODE_SCOPE, falscher Koerper 400; andere Schluessel in einstellungen bleiben beim Umschalten.
  Schalter und Freigaben (raum_daten) gleichzeitig geschrieben: beide bleiben (jsonb || in einer Anweisung).
- sgr_ an /api/ai/transcribe -> weiterhin 403 raum.CODE_SCOPE, nichts gesendet.
- Zustimmung an das Ziel gebunden (whisper_ziel {host, net}): Admin wechselt den Dienst bzw. der Name zeigt ins Internet
  -> 403 raum_hoeren_ziel_neu ohne Aufruf beim Fake-Dienst (auch nicht beim neuen Ziel), GET meldet ziel_neu, formate
  leer, Settings zeigt den neuen Hinweis; PUT mit veraltetem ziel -> 409, nichts gespeichert; neu bestaetigt -> 200 beim
  neuen Ziel; Schalter ohne gespeichertes Ziel (Altbestand) -> neu bestaetigen; andere Schluessel bleiben.
- Grenzen (2992): jedes Display hat einen eigenen Platz neben dem Web-Platz des Besitzers (parallel 200, dasselbe Display
  doppelt 409 busy, Obergrenze DISPLAY_PER_USER je Besitzer), 30/h gemeinsam (429 rate), serverweit 2 (503 full);
  Plaetze nach Abbruch/Fehler frei; Messwert im Pool stt des Besitzers.
- Zu gross: Content-Length 2 MiB + 1 -> 413 too_big vom Endpunkt (BodyLimit-Ausnahme in app.py wie /api/ai/transcribe),
  chunked > 2 MiB -> 413; 1,6 MB WAV -> 200.
- Kein Ton und kein Text auf Platte oder im Log: Dateien in STATE_DIR/TMPDIR/DATA_DIR (auch des Servers) vorher/nachher
  ohne Kanarie, Server-Log ohne Kanarie/Base64/Text, Logzeilen nur Zahlen; im Prozess mit gesperrtem Schreiben auf die
  Platte geht der Endpunkt ohne Schreibversuch; nichts in ai_turn/ai_history/job/raum_device.
Aufruf (Testumgebung): tools/testumgebung/umgebung.sh lauf server <slot> tests/raumdisplay_hoeren.py
Wegwerf-Konten rh-*; raeumt auf, stellt die Einstellungen ai, ai_stt und raum wieder her."""
import asyncio
import base64
import builtins
import http.client
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ki as K  # noqa: E402

import auth  # noqa: E402
from db import connect  # noqa: E402
from saga import ai_saga, ai_stt, ai_units, i18n, raum, raum_hoeren  # noqa: E402

A, B, N, R, P = "rh-anna", "rh-bert", "rh-nils", "rh-rita", "rh-paul"
USERS = (A, B, N, R, P)
GROUP = "rh-ki"
W = int(os.environ.get("HK_FAKEWHISPER_PORT", "18296"))
WURL = f"http://127.0.0.1:{W}"
CANARY = "KANARIE-DIKTAT-K16"
STT0 = {"enabled": True, "url": WURL, "model": "fake", "api_key": "", "language": "", "cloud": False, "timeout": 5,
        "formats": ["ogg", "wav"], "pinned": ["127.0.0.1"], "note": ""}
HOEREN = "/api/raum/v1/hoeren"
res = K.res


def ok(n, c, info=""):
    K.ok(n if c else f"{n} -- {str(info)[:700]}", c)


def pg(sql, args=()):
    with connect() as c:
        return c.execute(sql, args).fetchall()


def urlget(u, method="GET"):
    import urllib.request
    return urllib.request.urlopen(urllib.request.Request(u, method=method, data=b"" if method == "POST" else None), timeout=10).read()


def urlget_json(u, body):
    import urllib.request
    return urllib.request.urlopen(urllib.request.Request(u, method="POST", data=json.dumps(body).encode(),
                                                         headers={"Content-Type": "application/json"}), timeout=10).read()


def wcount():
    return json.loads(urlget(WURL + "/_count"))["n"]


def wlast():
    return json.loads(urlget(WURL + "/_last"))


def want_text(lang):
    return f"{lang}: Erinner mich Freitag an den Pavillon {CANARY}"


def setstt(**kw):
    auth.save_setting("ai_stt", dict(STT0, **kw))
    auth.settings(fresh=True)


def raum_cfg(**kw):
    cur = dict(auth.settings(fresh=True).get("raum") or auth.DEFAULTS["raum"])
    cur["api_key"] = ""                        # leer = gespeicherten Schluessel behalten
    auth.save_setting("raum", dict(cur, **kw))
    auth.settings(fresh=True)


def wait():
    time.sleep(K.WAIT)                         # Einstellungen sind im Server 5 s zwischengespeichert


# --- Ton (wie tests/kollegin_diktat.py) --------------------------------------------------------------------------------
def wav(rate=16000, s=1.0, canary=False):
    n = int(rate * s) * 2
    lst = b""
    if canary:
        txt = b"INFOICMT" + len(CANARY.encode()).to_bytes(4, "little") + CANARY.encode()
        lst = b"LIST" + len(txt).to_bytes(4, "little") + txt
    fmt = ((1).to_bytes(2, "little") + (1).to_bytes(2, "little") + rate.to_bytes(4, "little") + (rate * 2).to_bytes(4, "little")
           + (2).to_bytes(2, "little") + (16).to_bytes(2, "little"))
    body = b"WAVE" + b"fmt " + (16).to_bytes(4, "little") + fmt + lst + b"data" + n.to_bytes(4, "little") + bytes(n)
    return b"RIFF" + len(body).to_bytes(4, "little") + body


def ogg(s=1.0, canary=False):
    return ai_stt.ogg_opus(s, tags=(b"COMMENT=" + CANARY.encode()) if canary else b"")


# --- HTTP (roh: gehaltene Anfragen, fruehe 413) ------------------------------------------------------------------------
def open_post(path, hdr, ctype="audio/ogg", length=0, chunked=False, lang="de"):
    s = socket.create_connection((K.B_.hostname, K.B_.port), timeout=90)
    h = {"Host": K.HOST, "Accept-Language": lang, "Content-Type": ctype, "Connection": "close"}
    if chunked:
        h["Transfer-Encoding"] = "chunked"
    else:
        h["Content-Length"] = str(length)
    h.update(hdr or {})
    s.sendall((f"POST {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in h.items()) + "\r\n").encode())
    return s


def send_part(s, data, chunked):
    try:
        s.sendall((f"{len(data):x}\r\n".encode() + data + b"\r\n") if chunked else data)
    except OSError:
        pass


def finish(s, chunked):
    try:
        if chunked:
            s.sendall(b"0\r\n\r\n")
    except OSError:
        pass
    try:
        r = http.client.HTTPResponse(s)
        r.begin()
        raw = r.read()
        hd = {k.lower(): v for k, v in r.getheaders()}
        st = r.status
    except (OSError, http.client.HTTPException) as ex:
        return -1, str(ex), {}
    finally:
        s.close()
    try:
        d = json.loads(raw)
    except ValueError:
        d = raw.decode("utf-8", "replace")
    return st, d, hd


def _answered(s):
    import select
    return bool(select.select([s], [], [], 0)[0])


def post(path, hdr, body, ctype="audio/ogg", chunked=False, lang="de"):
    s = open_post(path, hdr, ctype, len(body), chunked, lang)
    early = False
    for i in range(0, len(body), 65536):
        if _answered(s):
            early = True
            break
        send_part(s, body[i:i + 65536], chunked)
    return finish(s, chunked and not early)


def bearer(tok):
    return {"Authorization": "Bearer " + tok}


def hoeren(tok, body=None, ctype="audio/ogg", query="", **kw):
    return post(HOEREN + ("?" + query if query else ""), bearer(tok), ogg(1.0) if body is None else body, ctype, **kw)


def web(cookie, body=None, ctype="audio/ogg", query="lang=de", **kw):
    return post("/api/ai/transcribe" + ("?" + query if query else ""), {"Cookie": "saga=" + cookie, "X-Saga": "1"},
                ogg(1.0) if body is None else body, ctype, **kw)


def settings(m, did, cookie, body=None, lang="de", xsaga=True):
    c = http.client.HTTPConnection(K.B_.hostname, K.B_.port, timeout=30)
    h = {"Host": K.HOST, "Accept-Language": lang}
    if cookie:
        h["Cookie"] = "saga=" + cookie
        if xsaga:
            h["X-Saga"] = "1"
    raw = None
    if body is not None:
        h["Content-Type"] = "application/json"
        raw = json.dumps(body)
    c.request(m, f"/api/settings/raum/{did}/hoeren", body=raw, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data.decode("utf-8", "replace")


def einst(did):
    r = pg("SELECT einstellungen FROM raum_device WHERE id=?", (did,))
    v = r[0][0] if r else None
    return v if isinstance(v, dict) else json.loads(v or "{}")


def code_of(d):
    return d.get("code") if isinstance(d, dict) else None


# --- Konten -------------------------------------------------------------------------------------------------------------
def users():
    with connect() as c, c:
        auth.ensure_group(c, GROUP)
    for u in USERS:
        auth.create_user(u, K.PW, u)
        if u != N:
            auth.set_user_groups(auth.get_user(u)["id"], [GROUP])
    auth.settings(fresh=True)
    for u in (A, B, R, P):
        ai_saga.grant(u)                       # Web-Diktat braucht Faehigkeit ai + Einwilligung; N bekommt beides nicht


def cleanup():
    from saga.userdata import delete_user_data
    for u in USERS:
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)
    with connect() as c, c:
        c.execute("DELETE FROM raum_device WHERE uid LIKE 'rh-%'")
        c.execute("DELETE FROM groups WHERE name=?", (GROUP,))


# --- Teile --------------------------------------------------------------------------------------------------------------
def part_schalter(did, tok, cA):
    """Standard aus, Settings-API, andere Schluessel bleiben, dann an."""
    n0 = wcount()
    s, d, hd = hoeren(tok)
    ok(f"Standard aus: hoeren -> 403 raum_hoeren_aus, nichts gesendet ({s}, {code_of(d)})",
       s == 403 and code_of(d) == raum_hoeren.CODE_AUS and d.get("error") == "Spracherkennung über Saga ist für dieses Raumdisplay ausgeschaltet."
       and wcount() == n0 and hd.get("cache-control") == "no-store", d)
    s, d = K.req("GET", HOEREN, hdr=bearer(tok))
    ok(f"GET hoeren (Display): an false, verfuegbar true, keine Formate ({d})",
       s == 200 and d.get("an") is False and d.get("verfuegbar") is True and d.get("formate") == []
       and d.get("max_bytes") == ai_stt.MAX_BYTES and d.get("max_s") == ai_stt.MAX_S, d)
    s, d = settings("GET", did, cA)
    ok(f"Settings GET: an false, verfuegbar true, Hinweis mit Ziel ({d})",
       s == 200 and d.get("an") is False and d.get("verfuegbar") is True
       and d.get("hinweis", "").startswith("Audio verlässt dann das Tablet:") and f"127.0.0.1:{W}" in d.get("hinweis", ""), d)
    s, d = settings("GET", did, cA, lang="en")
    ok(f"Settings GET en: Hinweis auf Englisch ({d.get('hinweis') if isinstance(d, dict) else d})",
       s == 200 and d.get("hinweis", "").startswith("Audio then leaves the tablet:"), d)
    # andere Schluessel (Freigaben aus raum_daten, Sprache ...) - beim Umschalten nie ueberschreiben
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen=?::jsonb WHERE id=?",
                  (json.dumps({"listen": [7, 9], "kalender": ["k1-ab"], "sprache": "de", "assistent": "Saga"}), did))
    s, d = settings("PUT", did, cA, {"an": True})
    e = einst(did)
    ok(f"PUT an: true -> an true, andere Schluessel bleiben ({e})",
       s == 200 and d.get("an") is True and e.get("whisper_rueckfall") is True and e.get("listen") == [7, 9]
       and e.get("kalender") == ["k1-ab"] and e.get("sprache") == "de" and e.get("assistent") == "Saga", (d, e))
    for bad in ({"an": "ja"}, {"an": 1}, {"an": True, "x": 1}, {}, ["an"]):
        s, d = settings("PUT", did, cA, bad)
        ok(f"PUT {bad} -> 400, nichts geaendert ({s})", s == 400 and einst(did) == e, d)
    s, _ = settings("GET", did, None)
    s2, _ = settings("PUT", did, None, {"an": False})
    s3, _ = settings("GET", did, cA, xsaga=False)
    ok(f"Settings ohne Sitzung / ohne X-Saga -> 401 ({s}, {s2}, {s3})", (s, s2, s3) == (401, 401, 401))
    st, hd = K.req("GET", f"/api/settings/raum/{did}/hoeren", hdr=bearer(tok))
    ok(f"Settings mit sgr_ -> 403 raum_scope ({st}, {hd})", st == 403 and code_of(hd) == raum.CODE_SCOPE, hd)
    st, hd = K.req("PUT", f"/api/settings/raum/{did}/hoeren", body={"an": False}, hdr=bearer(tok))
    ok(f"Settings PUT mit sgr_ -> 403 raum_scope, Schalter bleibt an ({st})", st == 403 and code_of(hd) == raum.CODE_SCOPE
       and einst(did).get("whisper_rueckfall") is True, hd)


def part_ok(did, tok, cA):
    u0 = ai_units.used(A)["stt"]
    n0 = wcount()
    s, d, hd = hoeren(tok)
    ok(f"an: Ogg -> 200 mit Text, Sprache aus der Display-Einstellung (de), no-store ({s})",
       s == 200 and d.get("text") == want_text("de") and d.get("lang") == "de" and d.get("cut") is False and d.get("dur") == 1.0
       and hd.get("cache-control") == "no-store" and wcount() == n0 + 1, d)
    last = wlast()
    ok(f"Durchreiche wie Diktat: multipart, model fake, json, temperature 0, kein Schluessel ({last})",
       last.get("model") == "fake" and last.get("language") == "de" and last.get("response_format") == "json"
       and last.get("temperature") == "0" and last.get("filename") == "audio.ogg" and not last.get("auth"), last)
    s, d, _ = hoeren(tok, wav(16000, 2.0), "audio/wav", "lang=en")
    ok(f"WAV mit ?lang=en -> 200 en ({s})", s == 200 and d.get("text") == want_text("en") and d.get("lang") == "en", d)
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = einstellungen || ?::jsonb WHERE id=?", (json.dumps({"sprache": "es"}), did))
    s, d, _ = hoeren(tok)
    ok(f"Sprache des Displays es -> lang es ({s}, {d.get('lang') if isinstance(d, dict) else d})", s == 200 and d.get("lang") == "es", d)
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = einstellungen - 'sprache' WHERE id=?", (did,))
    s, d, _ = hoeren(tok, lang="th")
    ok(f"ohne Sprache am Display: Sprache der Anfrage (th) ({s}, {d.get('lang') if isinstance(d, dict) else d})", s == 200 and d.get("lang") == "th", d)
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = einstellungen || ?::jsonb WHERE id=?", (json.dumps({"sprache": "de"}), did))
    n0 = wcount()
    s, d, _ = hoeren(tok, query="lang=fr")
    ok(f"?lang=fr -> 400 lang, nichts gesendet ({s}, {code_of(d)})", s == 400 and code_of(d) == "lang" and wcount() == n0, d)
    s, d, _ = hoeren(tok, b"hallo", "text/plain")
    s2, d2, _ = hoeren(tok, wav(16000, 1.0), "audio/ogg")
    s3, d3, _ = hoeren(tok, b"")
    s4, d4, _ = hoeren(tok, ogg(61.0))
    ok(f"Fehler wie Diktat: Content-Type 400 format, Magie 400 format, leer 400 empty, 61 s 400 too_long ({s}, {s2}, {s3}, {s4})",
       (s, s2, s3, s4) == (400, 400, 400, 400) and (code_of(d), code_of(d2), code_of(d3), code_of(d4)) == ("format", "format", "empty", "too_long")
       and d4.get("max_s") == 60 and wcount() == n0, (d, d2, d3, d4))
    u1 = ai_units.used(A)["stt"]
    ok(f"Messwert im Pool stt des Besitzers ({u0} -> {u1})", u1["real_in"] - u0["real_in"] >= 5 and u1["units"] > u0["units"], (u0, u1))
    s, d = K.req("GET", HOEREN, hdr=bearer(tok))
    ok(f"GET hoeren (Display): an true, Formate ({d})", s == 200 and d.get("an") is True and d.get("formate") == ["ogg", "wav"], d)


def part_besitzer_ohne_ki():
    """2990: Faehigkeit ai des Besitzers gilt zusaetzlich (KI-Gruppe des Admins); Einwilligung der Kollegin weiter nicht."""
    did, tok = raum.anlegen(N, "Flur N")
    raum_hoeren.setzen(N, did, True)
    n0 = wcount()
    s, d, _ = web(K.ck(N))
    s2, d2, _ = hoeren(tok)
    ok(f"Besitzer ohne Faehigkeit ai: Web 403 ai, Display 403 raum_hoeren_keine_ki, nichts gesendet ({s}, {s2})",
       s == 403 and code_of(d) == "ai" and s2 == 403 and code_of(d2) == raum_hoeren.CODE_KEINE_KI and wcount() == n0, (d, d2))
    s, d = K.req("GET", HOEREN, hdr=bearer(tok))
    ok(f"GET hoeren (Display): an true, verfuegbar false, grund raum_hoeren_keine_ki, keine Formate ({d})",
       s == 200 and d.get("an") is True and d.get("verfuegbar") is False and d.get("grund") == raum_hoeren.CODE_KEINE_KI
       and d.get("formate") == [] and d.get("grund_hinweis"), d)
    s, d = settings("GET", did, K.ck(N))
    ok(f"Settings GET: verfuegbar false, grund und Hinweis ({d.get('grund')})", s == 200 and d.get("verfuegbar") is False
       and d.get("grund") == raum_hoeren.CODE_KEINE_KI and "KI" in (d.get("grund_hinweis") or "") and d.get("grund_einstellung") is None, d)
    s, d = settings("PUT", did, K.ck(N), {"an": True})
    ok(f"Settings PUT an: gespeichert, Antwort nennt den Grund ({s})", s == 200 and d.get("an") is True and d.get("verfuegbar") is False
       and d.get("grund") == raum_hoeren.CODE_KEINE_KI, d)
    return did, tok


def part_besitzer_grund(did, tok, cP):
    """2990: "Diktat nur auf dem Geraet" und Entzug der KI-Gruppe gelten - vor dem Lesen und waehrend des Hochladens."""
    ok_s, ok_d, _ = hoeren(tok)
    ok(f"Ausgangslage: Besitzer mit ai, dictation server -> 200 ({ok_s})", ok_s == 200, ok_d)
    s, d = K.req("GET", HOEREN, hdr=bearer(tok))
    ok(f"GET hoeren: verfuegbar true, grund null ({d.get('verfuegbar')}, {d.get('grund')})", d.get("verfuegbar") is True and d.get("grund") is None, d)

    def pref(v):
        with connect() as c, c:
            ai_saga._set_prefs(c, P, {"dictation": v})
    pref("device")
    n0 = wcount()
    s, d, _ = hoeren(tok)
    s2, d2 = K.req("GET", HOEREN, hdr=bearer(tok))
    s3, d3 = settings("GET", did, cP)
    s4, d4 = settings("PUT", did, cP, {"an": True})
    ok(f"dictation=device: Display 403 raum_hoeren_nur_geraet, nichts gesendet ({s}, {code_of(d)})",
       s == 403 and code_of(d) == raum_hoeren.CODE_NUR_GERAET and wcount() == n0, d)
    ok(f"... GET hoeren meldet den Grund, verfuegbar false, keine Formate ({d2.get('grund')})", d2.get("grund") == raum_hoeren.CODE_NUR_GERAET
       and d2.get("verfuegbar") is False and d2.get("formate") == [] and "Gerät" in (d2.get("grund_hinweis") or ""), d2)
    ok(f"... Settings-API (GET und PUT an) meldet den Grund und die Stelle der Einstellung ({s3}, {s4})",
       d3.get("grund") == raum_hoeren.CODE_NUR_GERAET and d3.get("verfuegbar") is False and d3.get("grund_einstellung") == "ai_dictation"
       and s4 == 200 and d4.get("grund") == raum_hoeren.CODE_NUR_GERAET and d4.get("an") is True, (d3, d4))
    sw, dw, _ = web(cP)
    ok(f"... Web-Diktat unveraendert: 409 device_only ({sw}, {code_of(dw)})", sw == 409 and code_of(dw) == "device_only", dw)
    # waehrend des Hochladens umschalten: device wird eingeschaltet, nachdem der Anfang angekommen ist
    pref("server")
    body = ogg(1.0)
    h = open_post(HOEREN, bearer(tok), chunked=True)
    send_part(h, body[:200], True)
    time.sleep(0.8)
    pref("device")
    n0 = wcount()
    send_part(h, body[200:], True)
    s, d, _ = finish(h, True)
    ok(f"dictation=device waehrend des Hochladens eingeschaltet -> 403 raum_hoeren_nur_geraet, nichts gesendet ({s}, {code_of(d)})",
       s == 403 and code_of(d) == raum_hoeren.CODE_NUR_GERAET and wcount() == n0, d)
    pref("server")
    s, d, _ = hoeren(tok)
    ok(f"wieder server -> 200 ({s})", s == 200, d)
    # KI-Gruppe waehrend des Hochladens entzogen
    gid = auth.get_user(P)["id"]
    h = open_post(HOEREN, bearer(tok), chunked=True)
    send_part(h, body[:200], True)
    time.sleep(0.8)
    auth.set_user_groups(gid, [])
    n0 = wcount()
    send_part(h, body[200:], True)
    s, d, _ = finish(h, True)
    s2, d2, _ = hoeren(tok)
    ok(f"KI-Gruppe waehrend des Hochladens entzogen -> 403 raum_hoeren_keine_ki, nichts gesendet ({s}, {code_of(d)}); danach auch vorab ({s2})",
       s == 403 and code_of(d) == raum_hoeren.CODE_KEINE_KI and wcount() == n0 and s2 == 403 and code_of(d2) == raum_hoeren.CODE_KEINE_KI, (d, d2))
    auth.set_user_groups(gid, [GROUP])
    s, d, _ = hoeren(tok)
    ok(f"KI-Gruppe zurueck -> 200 ({s})", s == 200, d)


def part_zugang(did, tok):
    n0 = wcount()
    raum.sperren(A, did, True)
    s, d, _ = hoeren(tok)
    ok(f"gesperrt -> 403 raum.CODE_GESPERRT, nichts gesendet ({s}, {code_of(d)})", s == 403 and code_of(d) == raum.CODE_GESPERRT
       and wcount() == n0, d)
    raum.sperren(A, did, False)
    s, d, _ = hoeren(tok)
    ok(f"entsperrt -> 200 ({s})", s == 200, d)
    raum_cfg(enabled=False)
    wait()
    n0 = wcount()
    s, d, _ = hoeren(tok)
    ok(f"Admin-Schalter Raumdisplays aus -> 403 raum.CODE_NICHT_ERLAUBT, nichts gesendet ({s}, {code_of(d)})",
       s == 403 and code_of(d) == raum.CODE_NICHT_ERLAUBT and wcount() == n0, d)
    raum_cfg(enabled=True)
    wait()
    st, hd = K.req("POST", "/api/ai/transcribe?lang=de", hdr=bearer(tok))
    s, d, _ = post("/api/ai/transcribe?lang=de", bearer(tok), ogg(1.0))
    ok(f"sgr_ an /api/ai/transcribe -> 403 raum.CODE_SCOPE, nichts gesendet ({st}, {s})",
       st == 403 and code_of(hd) == raum.CODE_SCOPE and s == 403 and code_of(d) == raum.CODE_SCOPE and wcount() == n0, (hd, d))
    cB = K.ck(B)
    s, d = settings("GET", did, cB)
    s2, d2 = settings("PUT", did, cB, {"an": False})
    ok(f"fremdes Display in der Settings-API -> 404, Schalter bleibt ({s}, {s2})", s == 404 and s2 == 404
       and einst(did).get("whisper_rueckfall") is True, (d, d2))
    s, d = settings("GET", 2 ** 40, K.ck(A))
    ok(f"unbekannte ID -> 404 ({s})", s == 404, d)


def part_nicht_eingerichtet(did, tok, cA):
    setstt(enabled=False)
    wait()
    n0 = wcount()
    s, d, _ = hoeren(tok)
    s2, d2 = K.req("GET", HOEREN, hdr=bearer(tok))
    s3, d3 = settings("GET", did, cA)
    ok(f"Diktat nicht eingerichtet -> 503 raum_hoeren_nicht_eingerichtet, nichts gesendet ({s}, {code_of(d)})",
       s == 503 and code_of(d) == raum_hoeren.CODE_NICHT_EINGERICHTET
       and d.get("error") == "Spracherkennung über Saga ist auf diesem Server nicht eingerichtet." and wcount() == n0, d)
    ok(f"... GET hoeren verfuegbar false, Settings verfuegbar false mit allgemeinem Hinweis ({d2}, {d3})",
       s2 == 200 and d2.get("verfuegbar") is False and d2.get("formate") == [] and s3 == 200 and d3.get("verfuegbar") is False
       and d3.get("an") is True and "Diktat-Dienst" in d3.get("hinweis", ""), (d2, d3))
    setstt()
    wait()
    s, d, _ = hoeren(tok)
    ok(f"wieder eingerichtet -> 200 ({s})", s == 200, d)


def wzaehler():
    d = json.loads(urlget(WURL + "/_count"))
    return d["n"], d["redirect"]


def part_ziel(did, tok, cA):
    W2 = f"127.0.0.1:{W + 1}"                    # zweiter Port des Fake-Dienstes (zaehlt dort unter "redirect")
    e0 = einst(did)
    ok(f"Einschalten speichert das Ziel ({e0.get('whisper_ziel')})", e0.get("whisper_ziel") == {"host": f"127.0.0.1:{W}", "net": "home"}, e0)
    setstt(url=f"http://{W2}")
    wait()
    z0 = wzaehler()
    s, d, _ = hoeren(tok)
    ok(f"Admin wechselt den Dienst -> 403 raum_hoeren_ziel_neu, weder alter noch neuer Dienst aufgerufen ({s}, {code_of(d)})",
       s == 403 and code_of(d) == raum_hoeren.CODE_ZIEL_NEU and wzaehler() == z0, (d, z0, wzaehler()))
    s, d = K.req("GET", HOEREN, hdr=bearer(tok))
    ok(f"GET hoeren (Display): ziel_neu true, formate leer ({d})", s == 200 and d.get("an") is True and d.get("ziel_neu") is True
       and d.get("formate") == [], d)
    s, d = settings("GET", did, cA)
    ok(f"Settings GET: ziel_neu true, neues Ziel und neuer Hinweis ({d})", s == 200 and d.get("ziel_neu") is True
       and d.get("ziel") == {"host": W2, "net": "home"} and W2 in d.get("hinweis", ""), d)
    neu = d.get("ziel")
    s, d = settings("PUT", did, cA, {"an": True, "ziel": {"host": f"127.0.0.1:{W}", "net": "home"}})
    ok(f"PUT mit veraltetem ziel -> 409 raum_hoeren_ziel_neu, nichts gespeichert ({s}, {code_of(d)})",
       s == 409 and code_of(d) == raum_hoeren.CODE_ZIEL_NEU and d.get("ziel") == neu and einst(did) == e0, (d, einst(did)))
    s, d = settings("PUT", did, cA, {"an": True, "ziel": neu})
    e = einst(did)
    ok(f"neu bestaetigt -> ziel_neu false, Ziel gespeichert, andere Schluessel bleiben ({e})",
       s == 200 and d.get("ziel_neu") is False and e.get("whisper_ziel") == neu and e.get("listen") == e0.get("listen")
       and e.get("kalender") == e0.get("kalender") and e.get("assistent") == e0.get("assistent") and e.get("sprache") == e0.get("sprache"), (d, e))
    s, d, _ = hoeren(tok)
    ok(f"danach -> 200, gesendet an das neue Ziel ({s})", s == 200 and wzaehler() == (z0[0], z0[1] + 1), (d, wzaehler()))
    setstt()                                     # zurueck zum ersten Dienst
    wait()
    s, d, _ = hoeren(tok)
    ok(f"zurueck zum alten Dienst -> wieder neu bestaetigen ({s}, {code_of(d)})", s == 403 and code_of(d) == raum_hoeren.CODE_ZIEL_NEU, d)
    s, d = settings("PUT", did, cA, {"an": True})
    s2, d2, _ = hoeren(tok)
    ok(f"PUT an: true bestaetigt das aktuelle Ziel -> 200 ({s}, {s2})", s == 200 and d.get("ziel_neu") is False and s2 == 200, (d, d2))
    # Name zeigt jetzt ins Internet (left_home, Cloud aus): net wechselt -> neu bestaetigen statt Ton lesen
    setstt(left_home={"url": WURL, "pinned": ["127.0.0.1"], "ip": "8.8.8.8", "at": time.time()})
    wait()
    z0 = wzaehler()
    s, d, _ = hoeren(tok)
    s2, d2 = settings("GET", did, cA)
    ok(f"Heimnetz -> Internet: 403 raum_hoeren_ziel_neu, nichts gesendet, Hinweis Internet ({s}, {code_of(d)})",
       s == 403 and code_of(d) == raum_hoeren.CODE_ZIEL_NEU and wzaehler() == z0 and d2.get("ziel_neu") is True
       and (d2.get("ziel") or {}).get("net") == "internet" and "übers Internet" in d2.get("hinweis", ""), (d, d2))
    setstt()
    wait()
    s, d, _ = hoeren(tok)
    ok(f"wieder im Heimnetz (gleiches Ziel wie bestaetigt) -> 200 ({s})", s == 200, d)
    # Altbestand: Schalter an, aber kein gespeichertes Ziel
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = einstellungen - 'whisper_ziel' WHERE id=?", (did,))
    z0 = wzaehler()
    s, d, _ = hoeren(tok)
    s2, d2 = settings("GET", did, cA)
    ok(f"Schalter ohne gespeichertes Ziel -> 403 raum_hoeren_ziel_neu, nichts gesendet ({s}, {d2.get('ziel_neu')})",
       s == 403 and code_of(d) == raum_hoeren.CODE_ZIEL_NEU and wzaehler() == z0 and d2.get("ziel_neu") is True, (d, d2))
    s, d = settings("PUT", did, cA, {"an": True})
    s2, d2, _ = hoeren(tok)
    ok(f"neu bestaetigt -> 200 ({s}, {s2})", s == 200 and s2 == 200, (d, d2))
    # Pruefer 2972: Admin wechselt den Dienst WAEHREND des Hochladens -> frische Pruefung vor dem Senden, kein Aufruf
    body = ogg(1.0)
    h = open_post(HOEREN, bearer(tok), chunked=True)
    send_part(h, body[:200], True)
    time.sleep(0.8)
    setstt(url=f"http://{W2}")
    wait()
    z0 = wzaehler()
    send_part(h, body[200:], True)
    s, d, _ = finish(h, True)
    ok(f"Dienst waehrend des Hochladens gewechselt -> 403 raum_hoeren_ziel_neu, weder alter noch neuer Dienst aufgerufen ({s}, {code_of(d)})",
       s == 403 and code_of(d) == raum_hoeren.CODE_ZIEL_NEU and wzaehler() == z0, (d, z0, wzaehler()))
    setstt()
    wait()
    for bad in ({"an": True, "ziel": "x"}, {"ziel": {}}):
        s, d = settings("PUT", did, cA, bad)
        ok(f"PUT {bad} -> 400 ({s})", s == 400, d)


def part_grenzen(tok_a, tok_a2, tok_b, tok_p, tok_r):
    cA = K.ck(A)
    head = ogg(1.0)[:200]
    # Web-Diktat des Besitzers haelt den Platz -> Display hat einen eigenen Platz (2992): 200, nicht busy
    h = open_post("/api/ai/transcribe?lang=de", {"Cookie": "saga=" + cA, "X-Saga": "1"}, chunked=True)
    send_part(h, head, True)
    time.sleep(0.8)
    n0 = wcount()
    s, d, _ = hoeren(tok_a)
    ok(f"Web-Diktat des Besitzers laeuft -> Display parallel 200, nicht busy ({s})", s == 200, d)
    h.close()
    time.sleep(1.5)
    # Display A haelt seinen Platz: zweites Display desselben Besitzers parallel ok, dasselbe Display doppelt -> busy,
    # Web-Diktat und serverweit: A + A2 sind 2 -> Web und fremdes Display 503 full
    h = open_post(HOEREN, bearer(tok_a), chunked=True)
    send_part(h, head, True)
    time.sleep(0.8)
    n0 = wcount()
    s, d, _ = hoeren(tok_a)
    ok(f"dasselbe Display doppelt -> 409 busy, nichts gesendet ({s}, {code_of(d)})",
       s == 409 and code_of(d) == "busy" and wcount() == n0, d)
    s, d, _ = hoeren(tok_a2)
    ok(f"Display laeuft -> zweites Display desselben Besitzers parallel 200 ({s})", s == 200, d)
    h2 = open_post(HOEREN, bearer(tok_a2), chunked=True)
    send_part(h2, head, True)
    time.sleep(0.8)
    n0 = wcount()
    s, d, hd = web(cA)
    s2, d2, hd2 = hoeren(tok_b)
    ok(f"zwei Display-Plaetze belegt = serverweit 2 -> Web des Besitzers und fremdes Display 503 full (Grenze unveraendert) "
       f"({s}, {s2})", s == 503 and code_of(d) == "full" and s2 == 503 and code_of(d2) == "full"
       and hd2.get("retry-after") == str(ai_stt.FULL_RETRY) and wcount() == n0, (d, d2))
    h.close()
    h2.close()
    time.sleep(1.5)
    s, d, _ = hoeren(tok_a)
    ok(f"abgebrochene Verbindungen geben die Plaetze frei ({s})", s == 200, d)
    # Platz wird auch nach Fehlerantworten frei (400 format/empty): danach sofort wieder 200
    sts = [hoeren(tok_a, b"", "audio/ogg")[0], hoeren(tok_a, b"xxxx", "audio/ogg")[0], hoeren(tok_a, ogg(1.0), "text/plain")[0]]
    s, d, _ = hoeren(tok_a)
    ok(f"nach Fehlerantworten ({sts}) ist der Display-Platz wieder frei ({s})", all(x >= 400 for x in sts) and s == 200, (sts, d))
    # 30/h gemeinsam: 15 Web + 15 Display, dann beides 429
    cR = K.ck(R)
    sts = []
    for i in range(ai_stt.RATE_H):
        sts.append((web(cR, wav(16000, 0.3), "audio/wav") if i % 2 else hoeren(tok_r, wav(16000, 0.3), "audio/wav"))[0])
    s, d, hd = hoeren(tok_r, wav(16000, 0.3), "audio/wav")
    s2, d2, _ = web(cR, wav(16000, 0.3), "audio/wav")
    ok(f"30 je Stunde gemeinsam (15 Web + 15 Display) -> Display und Web 429 rate ({sts.count(200)} x 200, {s}, {s2})",
       sts.count(200) == ai_stt.RATE_H and s == 429 and code_of(d) == "rate" and int(hd.get("retry-after") or 0) > 0
       and d.get("retry_after") == int(hd.get("retry-after") or -1) and s2 == 429 and code_of(d2) == "rate", (sts, d, d2))


def part_platz_einheit():
    """ai_stt.take/free im Prozess (2992): Obergrenze je Besitzer, gemeinsame Zaehler, Token-Schutz, verwaiste Plaetze."""
    u, v = "rh-unit-a", "rh-unit-b"
    old = ai_stt.SERVER_MAX
    ai_stt.reset()
    try:
        ai_stt.SERVER_MAX = 50
        toks = [ai_stt.take(u, f"d{i}") for i in range(ai_stt.DISPLAY_PER_USER)]
        w = ai_stt.take(u)
        ok(f"{ai_stt.DISPLAY_PER_USER} Displays + Web-Platz eines Besitzers parallel", all(isinstance(x, str) for x in toks + [w]), (toks, w))
        r = ai_stt.take(u, "d-extra")
        ok(f"Obergrenze je Besitzer ueberschritten -> busy ({r})", r == ("busy", None), r)
        ok("andere Person unberuehrt", isinstance(ai_stt.take(v, "x1"), str))
        ai_stt.free(u, "falsch", "d0")
        ok("free mit fremdem Token gibt den Platz nicht frei", ai_stt.take(u, "d0") == ("busy", None))
        ai_stt.free(u, toks[0], "d0")
        t2 = ai_stt.take(u, "d-extra")
        ok("nach free ist der Platz wieder da", isinstance(t2, str), t2)
        ai_stt.free(u, toks[1], "d1")
        ai_stt.free(u, toks[2], "d2")
        ai_stt.free(u, t2, "d-extra")
        ai_stt.free(u, w)
        ai_stt.free(v, ai_stt._running[(v, "x1")][1], "x1")
        ok("alles frei -> keine verwaisten Plaetze", not ai_stt._running, dict(ai_stt._running))
        old_t = ai_stt.take(u, "dz")
        ai_stt._running[(u, "dz")] = (time.monotonic() - ai_stt.STALE - 1, old_t)
        new_t = ai_stt.take(u, "dz")
        ai_stt.free(u, old_t, "dz")
        ok("verwaister Platz wird nach STALE geraeumt, alter Token gibt den neuen nicht frei",
           isinstance(new_t, str) and ai_stt.take(u, "dz") == ("busy", None))
        ai_stt.reset()
        for i in range(ai_stt.RATE_H):
            ai_stt.note_sent(u)
        ok("Stundenzaehler gilt fuer Web und jedes Display gemeinsam",
           ai_stt.take(u)[0] == "rate" and ai_stt.take(u, "d0")[0] == "rate" and ai_stt.take(u, "d1")[0] == "rate")
        ai_stt.reset()
        ai_stt.SERVER_MAX = 2
        ai_stt.take(v, "a")
        ai_stt.take(v, "b")
        ok("Serverweit-Grenze (SERVER_MAX) gilt fuer alle Plaetze", ai_stt.take(u, "c")[0] == "full")
    finally:
        ai_stt.SERVER_MAX = old
        ai_stt.reset()


def part_gross(tok):
    n0 = wcount()
    big = bytes(ai_stt.MAX_BYTES + 1)
    s, d, _ = hoeren(tok, big, "audio/wav")
    ok(f"Content-Length 2 MiB + 1 -> 413 too_big vom Endpunkt (BodyLimit-Ausnahme), nichts gesendet ({s}, {code_of(d)})",
       s == 413 and code_of(d) == "too_big" and wcount() == n0, d)
    s, d, _ = hoeren(tok, big, "audio/wav", chunked=True)
    ok(f"chunked > 2 MiB -> 413, nichts gesendet ({s}, {code_of(d)})", s == 413 and wcount() == n0, d)
    s, d, _ = hoeren(tok, bytes(ai_stt.BODY_LIMIT + 10), "audio/wav")
    ok(f"ueber der vorgeschalteten Grenze -> 413 ({s})", s == 413 and wcount() == n0, d)
    s, d, _ = hoeren(tok, wav(16000, 50.0), "audio/wav")
    ok(f"1,6 MB WAV (50 s) -> 200 ({s})", s == 200 and d.get("dur") == 50.0, d)


def _snapshot(dirs):
    out = {}
    for d in dirs:
        for root, _, files in os.walk(d):
            for f in files:
                p = os.path.join(root, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                out[p] = (st.st_size, st.st_mtime)
    return out


def _has_canary(p):
    try:
        with open(p, "rb") as f:
            data = f.read(64 * 1024 * 1024)
    except OSError:
        return False
    return CANARY.encode() in data or base64.b64encode(CANARY.encode())[:16] in data


def part_platte(did, tok):
    dirs = [x for x in {tempfile.gettempdir(), os.environ.get("TMPDIR") or "/tmp", os.environ.get("DATA_DIR") or "",
                        os.environ.get("STATE_DIR") or ""} if x and os.path.isdir(x)]
    srv = os.environ.get("SAGA_SERVER_PID")
    if srv and os.path.exists(f"/proc/{srv}/environ"):
        try:
            env = dict(x.split("=", 1) for x in open(f"/proc/{srv}/environ", "rb").read().decode("utf-8", "replace").split("\0") if "=" in x)
            dirs += [x for x in (env.get("TMPDIR"), env.get("DATA_DIR"), env.get("STATE_DIR")) if x and os.path.isdir(x) and x not in dirs]
        except OSError:
            pass
    before = _snapshot(dirs)
    s1, d1, _ = hoeren(tok, wav(16000, 50.0, canary=True), "audio/wav")
    s2, d2, _ = hoeren(tok, ogg(5.0, canary=True))
    after = _snapshot(dirs)
    new = [p for p, v in after.items() if before.get(p) != v]
    hit = [p for p in new if _has_canary(p)]
    ok(f"grosse Aufnahme mit Kanarie ueber das Display ({s1}, {s2})", s1 == 200 and s2 == 200 and d1.get("text") == want_text("de"), (d1, d2))
    ok(f"keine neue/geaenderte Datei mit Ton oder Text in {sorted(dirs)} ({len(new)} geaendert, {hit[:3]})", not hit, hit)
    logf = os.environ.get("SAGA_SERVER_LOG")
    if logf and os.path.exists(logf):
        time.sleep(0.5)
        log = open(logf, "rb").read()
        bad = [x for x in (CANARY.encode(), base64.b64encode(CANARY.encode()), want_text("de").encode(), b"Pavillon") if x in log]
        ok(f"Server- und Zugriffs-Log ohne Kanarie, Base64 und Text ({bad})", not bad, bad)
        lines = [ln for ln in log.decode("utf-8", "replace").splitlines() if ln.startswith("stt: ") and ln.endswith(" raum")]
        ok(f"Logzeilen des Displays nur mit Zahlen ({lines[-2:]})", lines and all(ln.split()[1].isdigit() for ln in lines), lines[-3:])
    else:
        ok("Server-Log vorhanden (SAGA_SERVER_LOG)", False, logf)
    flat = json.dumps(pg("SELECT * FROM ai_turn WHERE uid=?", (A,)) + pg("SELECT * FROM ai_history WHERE uid=?", (A,))
                      + pg("SELECT id, title, plan FROM job WHERE uid=?", (A,)) + pg("SELECT * FROM raum_device WHERE uid=?", (A,)),
                      default=str, ensure_ascii=False)
    ok("nichts vom Gehoerten in ai_turn/ai_history/job/raum_device", CANARY not in flat and "Pavillon" not in flat)


def part_prozess(did, tok):
    """Im Prozess: Endpunkt mit gesperrtem Schreiben auf die Platte (wie kollegin_diktat part_disk)."""
    from starlette.requests import Request
    import starlette.formparsers as sfp
    auth.settings(fresh=True)
    dev, code, _ = raum.aufloesen(tok)

    def call(body, ctype):
        chunks = [body[i:i + 65536] for i in range(0, len(body), 65536)] or [b""]
        msgs = [{"type": "http.request", "body": c, "more_body": i < len(chunks) - 1} for i, c in enumerate(chunks)]

        async def receive():
            return msgs.pop(0) if msgs else {"type": "http.disconnect"}
        scope = {"type": "http", "method": "POST", "path": HOEREN, "raw_path": HOEREN.encode(), "query_string": b"",
                 "headers": [(b"content-type", ctype.encode()), (b"content-length", str(len(body)).encode()),
                             (b"authorization", ("Bearer " + tok).encode())],
                 "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80), "scheme": "http", "root_path": "", "http_version": "1.1"}
        lt = i18n.set_lang("de")
        try:
            r = asyncio.run(raum_hoeren.api_hoeren(Request(scope, receive), dict(dev)))
        finally:
            i18n._cur.reset(lt)
        return r.status_code, json.loads(r.body)
    saved = {"open": builtins.open, "io.open": io.open, "os.open": os.open, "tf": tempfile.TemporaryFile, "ntf": tempfile.NamedTemporaryFile,
             "stf": tempfile.SpooledTemporaryFile, "mks": tempfile.mkstemp, "mkd": tempfile.mkdtemp, "sfp": getattr(sfp, "SpooledTemporaryFile", None)}
    tried = []

    def deny(name):
        def f(*a, **k):
            tried.append(name)
            raise PermissionError(f"Test: {name} gesperrt")
        return f

    def guarded_open(file, mode="r", *a, **k):
        if any(c in str(mode) for c in "wax+"):
            tried.append(f"open({file!r}, {mode!r})")
            raise PermissionError("Test: Schreiben gesperrt")
        return saved["open"](file, mode, *a, **k)

    def guarded_os_open(path, flags, *a, **k):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND):
            tried.append(f"os.open({path!r})")
            raise PermissionError("Test: Schreiben gesperrt")
        return saved["os.open"](path, flags, *a, **k)
    wav_big = wav(16000, 50.0, canary=True)
    og = ogg(3.0, canary=True)
    builtins.open = io.open = guarded_open
    os.open = guarded_os_open
    tempfile.TemporaryFile, tempfile.NamedTemporaryFile, tempfile.SpooledTemporaryFile = deny("TemporaryFile"), deny("NamedTemporaryFile"), deny("SpooledTemporaryFile")
    tempfile.mkstemp, tempfile.mkdtemp = deny("mkstemp"), deny("mkdtemp")
    if saved["sfp"] is not None:
        sfp.SpooledTemporaryFile = deny("starlette.SpooledTemporaryFile")
    try:
        s, d = call(wav_big, "audio/wav")
        s2, d2 = call(og, "audio/ogg")
    finally:
        builtins.open, io.open, os.open = saved["open"], saved["io.open"], saved["os.open"]
        tempfile.TemporaryFile, tempfile.NamedTemporaryFile, tempfile.SpooledTemporaryFile = saved["tf"], saved["ntf"], saved["stf"]
        tempfile.mkstemp, tempfile.mkdtemp = saved["mks"], saved["mkd"]
        if saved["sfp"] is not None:
            sfp.SpooledTemporaryFile = saved["sfp"]
    ok(f"im Prozess mit gesperrtem Schreiben: hoeren geht, kein Schreibversuch ({code}, {s}, {s2}, {tried[:3]})",
       code is None and s == 200 and s2 == 200 and d.get("text") == want_text("de") and not tried, (d, d2, tried))


def part_aus_wieder(did, tok, cA):
    s, d = settings("PUT", did, cA, {"an": False})
    e = einst(did)
    n0 = wcount()
    s2, d2, _ = hoeren(tok)
    ok(f"PUT an: false -> wieder 403 raum_hoeren_aus, andere Schluessel unveraendert ({e})",
       s == 200 and d.get("an") is False and e.get("whisper_rueckfall") is False and e.get("listen") == [7, 9]
       and e.get("kalender") == ["k1-ab"] and e.get("assistent") == "Saga" and s2 == 403 and code_of(d2) == raum_hoeren.CODE_AUS
       and wcount() == n0, (d, e, d2))


def zhoeren(tok):
    """GET /zustand -> Feld hoeren (3046)."""
    st, d = K.req("GET", "/api/raum/v1/zustand", hdr=bearer(tok))
    return d.get("hoeren") if st == 200 else ("zustand", st)


def part_zustand(did, tok, cA):
    """3046: /zustand traegt hoeren; es ist dieselbe Wahrheit wie POST /hoeren (an, eingerichtet, Ziel, Besitzer). Ausschalten
    wirkt sofort: naechster /zustand sagt false, POST wird abgelehnt, nichts geht an den Dienst."""
    n0 = wcount()
    s, d, _ = hoeren(tok)
    ok(f"zustand aus: hoeren false, POST 403 raum_hoeren_aus ({zhoeren(tok)}, {s})",
       zhoeren(tok) is False and s == 403 and code_of(d) == raum_hoeren.CODE_AUS and wcount() == n0, d)
    settings("PUT", did, cA, {"an": True})
    s, d, _ = hoeren(tok)
    ok(f"zustand an: hoeren true, POST 200 ({zhoeren(tok)}, {s})", zhoeren(tok) is True and s == 200, d)
    # Freigabe zurueckgenommen: sofort false, POST abgelehnt, nichts gesendet
    n1 = wcount()
    settings("PUT", did, cA, {"an": False})
    s, d, _ = hoeren(tok)
    ok(f"Freigabe zurueck: hoeren false im naechsten zustand, POST 403, nichts gesendet ({zhoeren(tok)}, {s})",
       zhoeren(tok) is False and s == 403 and code_of(d) == raum_hoeren.CODE_AUS and wcount() == n1, d)
    settings("PUT", did, cA, {"an": True})
    # Besitzer: Diktat nur auf dem Geraet -> false, POST 403
    with connect() as c, c:
        ai_saga._set_prefs(c, A, {"dictation": "device"})
    s, d, _ = hoeren(tok)
    ok(f"dictation=device: hoeren false, POST 403 ({zhoeren(tok)}, {s})", zhoeren(tok) is False and s == 403, d)
    with connect() as c, c:
        ai_saga._set_prefs(c, A, {"dictation": "server"})
    # Diktat nicht eingerichtet -> false, POST 503
    setstt(enabled=False)
    wait()
    s, d, _ = hoeren(tok)
    ok(f"Diktat nicht eingerichtet: hoeren false, POST 503 ({zhoeren(tok)}, {s})", zhoeren(tok) is False and s == 503, d)
    setstt()
    wait()
    s, d, _ = hoeren(tok)
    ok(f"wieder eingerichtet: hoeren true, POST 200 ({zhoeren(tok)}, {s})", zhoeren(tok) is True and s == 200, d)
    settings("PUT", did, cA, {"an": False})


def part_wettlauf(did):
    """Pruefer 2972: Schalter und Freigaben (saga.raum_daten) gleichzeitig schreiben - keiner verliert den anderen."""
    import threading
    from saga import raum_daten
    fehler = []

    def schalter():
        try:
            for i in range(40):
                raum_hoeren.setzen(A, did, i % 2 == 1)                  # endet mit True
        except Exception as ex:  # noqa: BLE001
            fehler.append(repr(ex))

    def freigaben():
        try:
            for _ in range(40):
                r = raum_daten.freigaben_setzen(A, did, {"listen": []})   # vorher [7, 9]
                if r.status_code != 200:
                    fehler.append(r.status_code)
        except Exception as ex:  # noqa: BLE001
            fehler.append(repr(ex))
    th = [threading.Thread(target=schalter), threading.Thread(target=freigaben)]
    for x in th:
        x.start()
    for x in th:
        x.join(60)
    e = einst(did)
    ok(f"gleichzeitig Schalter und Freigaben schreiben: beide letzten Werte bleiben, andere Schluessel unberuehrt ({e}, {fehler[:3]})",
       not fehler and e.get("whisper_rueckfall") is True and e.get("listen") == [] and e.get("kalender") == ["k1-ab"]
       and e.get("assistent") == "Saga", (e, fehler))


def part_hinweis_3109(did, tok):
    """3109: Hinweis an den Whisper-Dienst (Feld prompt): gaengige Einkaufswoerter und Eintraege der freigegebenen Listen dieses
    Displays (Dienst im eigenen Netz), nur de/en; gibt der Dienst nur den Hinweis zurueck, ist der Text leer. Display von B
    (eigener Stundenzaehler, die Teile mit A zaehlen ihre Aufrufe)."""
    cB = K.ck(B)
    from saga import raum_woerter
    CB = {"props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}], "views": [{"id": "a", "name": "A", "type": "table"}],
          "tasks": {"done": "ok"}}
    s, d = K.req("POST", "/api/notes", cB, {"kind": "database", "title": "Einkauf"})
    lid = d.get("id")
    s2, _ = K.req("PATCH", f"/api/notes/{lid}", cB, {"schema": CB})
    s3, _ = K.req("POST", "/api/notes", cB, {"parent_id": lid, "title": "Zorbix-Saft", "props": {}})
    cA = K.ck(A)
    s4, d4 = K.req("POST", "/api/notes", cA, {"kind": "database", "title": "Fremd"})
    K.req("PATCH", f"/api/notes/{d4.get('id')}", cA, {"schema": CB})
    K.req("POST", "/api/notes", cA, {"parent_id": d4.get("id"), "title": "Geheimding", "props": {}})
    e0 = einst(did)
    with connect() as c, c:                     # Freigabe: eigene Liste und (nicht erreichbar) die fremde
        c.execute("UPDATE raum_device SET einstellungen = einstellungen || ?::jsonb WHERE id=?",
                  (json.dumps({"listen": [lid, d4.get("id")]}), did))
    try:
        s5, d5, _ = hoeren(tok)
        p = wlast().get("prompt") or ""
        ok(f"Hinweis (de): gaengige Woerter und Eintrag der freigegebenen Liste, nichts aus fremden Listen, Laenge begrenzt "
           f"({(s, s2, s3, s4, s5)}, {len(p)} Zeichen: {p[:160]})",
           s5 == 200 and "Spülmittel" in p and "Zorbix-Saft" in p and "Geheimding" not in p and len(p) <= raum_woerter.HINWEIS_MAX + 1
           and d5.get("text") == want_text("de"), (d5, p))
        hoeren(tok, wav(16000, 1.0), "audio/wav", "lang=en")
        p_en = wlast().get("prompt") or ""
        hoeren(tok, query="lang=es")
        p_es = wlast().get("prompt")
        ok(f"Hinweis en: englische Woerter ({p_en[:80]}); es: kein Feld prompt ({p_es!r})",
           "dish soap" in p_en and "Spülmittel" not in p_en and p_es is None, (p_en, p_es))
        ohne = raum_woerter.whisper_hinweis({"einstellungen": {"listen": [lid]}, "uid": B, "id": did}, "de", mit_listen=False)
        ok(f"Dienst nicht im eigenen Netz: nur gaengige Woerter, keine Listeneintraege ({ohne[:80]})",
           "Spülmittel" in ohne and "Zorbix" not in ohne, ohne)
        # Whisper gibt bei Stille den Hinweis zurueck (fake-prompt): Text leer statt "Spülmittel, Milch, ..."
        setstt(model="fake-prompt")
        wait()
        s6, d6, _ = hoeren(tok)
        ok(f"Antwort besteht nur aus dem Hinweis -> leerer Text ({s6}, {d6})", s6 == 200 and d6.get("text") == "", d6)
        hw_de, hw_en = raum_woerter.whisper_hinweis({}, "de", mit_listen=False), raum_woerter.whisper_hinweis({}, "en", mit_listen=False)
        kurz = ("Milch, Butter, Quark.", "Nudeln, Kartoffeln, Zwiebeln, Karotten", "Zahnpasta, Duschgel, Shampoo")
        ok("nur_hinweis: Folgeantworten (kurze Aufzaehlungen aus Hinweiswoertern) und echte Saetze bleiben Text; langes Echo leer",
           not ai_stt.nur_hinweis("Milk, butter, eggs.", hw_en) and not any(ai_stt.nur_hinweis(x, hw_de) for x in kurz)
           and not ai_stt.nur_hinweis("Setz Spülmittel auf die Einkaufsliste", hw_de)
           and ai_stt.nur_hinweis(hw_de, hw_de) and ai_stt.nur_hinweis(" ".join(hw_de.split()[3:16]), hw_de)
           and not ai_stt.nur_hinweis(" ".join(hw_de.split()[3:16][::-1]), hw_de)
           and ai_stt.nur_hinweis(hw_en, hw_en), (hw_de, hw_en))
        # Folgeantwort ueber beide Wege: Display (durchreichen) und Echo (aus_bytes) - Text bleibt
        setstt(model="fake-text")
        wait()
        for satz, lang in (("Milch, Butter, Quark.", "de"), ("Nudeln, Kartoffeln, Zwiebeln, Karotten", "de"), ("Milk, butter, eggs.", "en")):
            urlget_json(WURL + "/_text", {"text": satz})
            s7, d7, _ = hoeren(tok, query="lang=" + lang)
            p7 = wlast().get("prompt") or ""
            st7, dd7 = asyncio.run(ai_stt.aus_bytes(B, wav(), "wav", lang, ai_stt.cfg(), tag=" test", prompt=p7))
            ok(f"Folgeantwort '{satz}' ({lang}) bleibt Text: Display {s7} {d7.get('text')!r}, Echo {st7} {dd7.get('text')!r}",
               s7 == 200 and d7.get("text") == satz and st7 == 200 and dd7.get("text") == satz and len(p7) > 50, (d7, dd7))
        urlget_json(WURL + "/_text", {"text": hw_de})
        st8, dd8 = asyncio.run(ai_stt.aus_bytes(B, wav(), "wav", "de", ai_stt.cfg(), tag=" test", prompt=hw_de))
        ok(f"Echo-Weg: Antwort = ganzer Hinweis -> leerer Text ({st8}, {dd8})", st8 == 200 and dd8.get("text") == "", dd8)
        # 4237: Hinweis mit Adresse und Token - verglichen wird mit dem, was wirklich gesendet wurde
        ph = "Liste https://intern.example/p?token=Erfunden123abc Milch Butter Quark Nudeln Reis"
        gesendet = ph.replace("Erfunden123abc", "VERBORGEN")
        urlget_json(WURL + "/_text", {"text": gesendet})
        st9, dd9 = asyncio.run(ai_stt.aus_bytes(B, wav(), "wav", "de", ai_stt.cfg(), tag=" test", prompt=ph))
        ok(f"4237 Echo eines Hinweises mit verborgenem Wert -> leerer Text ({st9}, {dd9.get('text')!r})",
           st9 == 200 and dd9.get("text") == "" and wlast().get("prompt") == gesendet, (dd9, wlast().get("prompt")))
        # Echo-Weg (aus_bytes) reicht prompt ebenso durch (im Prozess); Web-Diktat ohne Feld
        setstt()
        st, dd = asyncio.run(ai_stt.aus_bytes(B, wav(), "wav", "de", ai_stt.cfg(), tag=" test", prompt="Spülmittel, Milch."))
        p_echo = wlast().get("prompt")
        st2, _ = asyncio.run(ai_stt.aus_bytes(B, wav(), "wav", "de", ai_stt.cfg(), tag=" test"))
        p_ohne = wlast().get("prompt")
        ok(f"aus_bytes (Echo): prompt geht mit, ohne prompt kein Feld ({st}, {st2}, {p_echo!r}, {p_ohne!r})",
           st == 200 and st2 == 200 and p_echo == "Spülmittel, Milch." and p_ohne is None, dd)
    finally:
        setstt()
        with connect() as c, c:
            c.execute("UPDATE raum_device SET einstellungen = ?::jsonb WHERE id=?", (json.dumps(e0), did))
        wait()


def main():
    prev = auth.settings(fresh=True)
    pv = {"ai": dict(prev["ai"]), "ai_stt": dict(prev.get("ai_stt") or {}), "raum": dict(prev.get("raum") or {})}
    cleanup()
    proc = subprocess.Popen([sys.executable, os.path.join(K.HERE, "fakewhisper.py"), str(W)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for port in (W, W + 1):
            for _ in range(50):
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                    break
                except OSError:
                    time.sleep(0.1)
        # KI-Assistent eingerichtet (nur fuer das Web-Diktat: Faehigkeit ai) - das Modell wird hier nie aufgerufen
        auth.save_setting("ai", {"enabled": True, "provider": "openai", "url": K.FAKE + "/v1", "model": "fake-plan", "api_key": "",
                                 "groups": [GROUP], "timeout": 10, "quota": 0, "context": 8000, "history": False,
                                 "pinned": ["127.0.0.1"], "chat": False, "web": False, "caps": {}})
        K.key_raw("")
        setstt()
        users()
        raum_cfg(enabled=True, groups=[])
        urlget(WURL + "/_reset", "POST")
        did, tok = raum.anlegen(A, "Kueche A", "EG")
        did2, tok2 = raum.anlegen(A, "Bad A")
        did_b, tok_b = raum.anlegen(B, "Kueche B")
        did_r, tok_r = raum.anlegen(R, "Kueche R")
        did_p, tok_p = raum.anlegen(P, "Kueche P")
        for u, d in ((A, did2), (B, did_b), (R, did_r), (P, did_p)):
            raum_hoeren.setzen(u, d, True)
        wait()
        cA = K.ck(A)
        part_schalter(did, tok, cA)
        part_ok(did, tok, cA)
        part_hinweis_3109(did_b, tok_b)
        _, tok_n = part_besitzer_ohne_ki()
        part_besitzer_grund(did_p, tok_p, K.ck(P))
        part_zugang(did, tok)
        part_nicht_eingerichtet(did, tok, cA)
        part_ziel(did, tok, cA)
        part_grenzen(tok, tok2, tok_b, tok_p, tok_r)
        part_platz_einheit()
        part_gross(tok)
        part_platte(did, tok)
        part_prozess(did, tok)
        part_aus_wieder(did, tok, cA)
        part_zustand(did, tok, cA)
        part_wettlauf(did)
    finally:
        proc.terminate()
        auth.save_setting("ai", pv["ai"])
        K.key_raw(pv["ai"].get("api_key") or "")
        auth.save_setting("ai_stt", pv["ai_stt"] or dict(auth.DEFAULTS["ai_stt"]))
        auth.save_setting("raum", dict(pv["raum"] or auth.DEFAULTS["raum"], api_key=""))
        cleanup()
    print(f"\nRaumdisplay hoeren (2972) {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER", flush=True)
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
