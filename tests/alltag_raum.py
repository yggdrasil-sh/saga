"""Alltagstester Raumgeraete (Bugs-DB 3345): natuerliche deutsche Saetze gegen Echo-Dot und Raumdisplay, Bewertung nach
festen Regeln (welche Aktion wurde wirklich ausgeloest?) - nicht nach dem Antworttext.

Fallkatalog: tests/alltag/faelle.yaml (Grundlage: Fallkatalog im Ticket 3345, Erwartungen vom Maintainer abgesegnet; die Saetze
stehen fest in der Datei, kein Zufall). Doku: tests/alltag/README.md.

Ablauf (Testumgebung: tools/testumgebung/umgebung.sh lauf server <slot> alltag_raum.py):
- Einrichtung ueber HTTP gegen HK_TEST_BASE wie in den raumdisplay_*-Reihen: Konto alt-anna, HA-Anbindung an die
  Attrappe (Home Assistant + Music Assistant, Loopback im Prozess der Reihe), ein Raumdisplay "Küche" und ein Echo-Dot
  "Arbeitszimmer" (art echo), Freigaben (Lichter, Player, Garagentor, Anzeigen), Einkaufsliste.
- Jeder Satz geht im Prozess direkt an saga.raum_ki.sprechen (derselbe Kern wie POST /api/raum/v1/sprache und die
  Echo-Runde in saga/echo_sprache.py, ohne Mikrofon, ohne Bremse je Minute). Der KI-Weg ist ersetzt: es gibt in der
  Testumgebung keinen Modell-Schluessel, ein Satz, den der Schnellweg nicht nimmt, zaehlt als "an die KI" (nicht bewertet,
  aber als Abdeckung gezaehlt). Kein Modellaufruf, keine Kosten.
- Beobachtet wird: Dienstaufrufe an der HA-Attrappe (Licht, Player, Music Assistant), client_actions der Antwort (Timer,
  Player-Anzeige), Echo-Timer (saga/echo_timer.py, wie echo_sprache sie stellt), Design des Geraets (Datenbank), Zeilen der
  Einkaufsliste (Datenbank), das Werkzeug des Schnellwegs (lesend: Uhrzeit, Liste lesen) und ob eine Rueckfrage kam.
- Bewertung je Satz: treffer / falsch (mit Muster) / ki (Schnellweg nahm ihn nicht) / luecke (bekannte Luecke, zaehlt nicht
  als Fehler, solange nichts geschaltet wird) / fehler (Ausnahme, 5xx). Hat der Schnellweg bei "ki" oder "luecke" etwas
  geschaltet, ist das falsch. Musik: das gespielte Medium muss zum Satz passen (medien im Katalog).

Aufruf: python tests/alltag_raum.py [--schnell|--voll] [--fall ID,...] [--max-saetze N] [--bericht DIR] [--basis-schreiben]
  ohne Angabe = --schnell (Teilmenge fuer jeden Push); ALLTAG_MODUS=voll, ALLTAG_FALL, ALLTAG_BERICHT gehen auch (umgebung.sh
  reicht keine Argumente durch).
Ergebnis: Bericht als Markdown und JSON (bericht.md, bericht.json) im Berichtsordner; FAIL nur fuer NEUE Fehlgriffe
(nicht in tests/alltag/bekannt.json oder dort mit anderem Muster) und fuer Serverfehler - bekannte stehen im Bericht, brechen den
Lauf aber nicht.
Wegwerf-Konto alt-*, raeumt auf, stellt allowed_hosts, allow_private_hosts und raum wieder her."""
import argparse
import asyncio
import base64
import http.client
import http.server
import json
import os
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse

# vor dem Import der saga-Module (lesen die Werte beim Import): jeder Satz liest die Player frisch (sonst sieht ein Satz den
# Zustand des vorigen), offene Rueckfragen raeumt die Reihe selbst weg
os.environ["SAGA_RAUM_MEDIEN_LESEN_S"] = "0.001"

import yaml  # noqa: E402 - kommt mit uvicorn[standard]
from itsdangerous import TimestampSigner  # noqa: E402

import auth  # noqa: E402
from db import connect  # noqa: E402

HIER = os.path.dirname(os.path.abspath(__file__))
FAELLE = os.path.join(HIER, "alltag", "faelle.yaml")
BEKANNT = os.environ.get("ALLTAG_BEKANNT") or os.path.join(HIER, "alltag", "bekannt.json")     # ALLTAG_BEKANNT: Gegenprobe
B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
U = "alt-anna"
PW = "Alltag-Raum-" + secrets.token_hex(6)
TOK = "alltag-ha-" + secrets.token_hex(24)
CE = "ma01CEalltag"
BASE_HOSTS = ""
PAUSE_, VOL_SET, VOL_MUTE, PREV, NEXT, PLAY_MEDIA, STEP, PLAY, STOP, SHUFFLE, ENQUEUE = 1, 4, 8, 16, 32, 512, 1024, 16384, 4096, 32768, 2097152
TURN_ON, TURN_OFF = 128, 256
MA_BITS = PAUSE_ | VOL_SET | VOL_MUTE | PREV | NEXT | PLAY_MEDIA | STEP | PLAY | STOP | SHUFFLE | ENQUEUE
EIGEN_BITS = 152077                                     # echte supported_features des Display-Players (wie raumdisplay_player.py)
KONTEXT_STANDARD = {"musik": "keine", "timer": "nein", "tageszeit": "tag", "liste": "ohne_milch"}
SCHNELL_SAETZE, SCHNELL_DIALOGE = 3, 2                  # --schnell: je Fall die ersten Saetze im ersten Kontext
JA_NEIN = {True: "ja", False: "nein"}


# --- HTTP (Einrichtung) ----------------------------------------------------------------------------------------------------
def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de", "X-Saga": "1"}
    if who:
        h["Cookie"] = "saga=" + ck(who)
    data = None
    if body is not None or m in ("POST", "PUT", "PATCH"):
        data, h["Content-Type"] = json.dumps({} if body is None else body).encode(), "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    raw = r.read()
    c.close()
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}


def muss(name, cond, info=None):
    if not cond:
        raise RuntimeError(f"Einrichtung: {name} -> {str(info)[:400]}")
    print("OK   Einrichtung:", name, flush=True)


# --- Attrappe: Home Assistant mit Music Assistant ----------------------------------------------------------------------
class Welt:
    """Zustaende, Bereiche, Bibliothek und alle Aufrufe der Attrappe."""
    lock = threading.Lock()
    states, calls, bereiche, ma, lib = {}, [], {}, set(), []
    abgelehnt = set()                       # 3417: Index in calls, dessen play_media HA mit 500 abgelehnt hat (nichts gespielt)


def _st(eid, state, **attr):
    return {"entity_id": eid, "state": state, "attributes": attr, "last_changed": "2026-12-08T18:00:00+00:00"}


def welt_bauen(did_display):
    """Feste Welt (alle Namen erfunden). did_display: ID des Raumdisplays (sein eigener Player traegt saga_display)."""
    s = {}
    s["media_player.kueche_display"] = _st("media_player.kueche_display", "idle", friendly_name="Küche Display",
                                           saga_display=str(did_display), supported_features=EIGEN_BITS, volume_level=0.3,
                                           is_volume_muted=False)
    s["media_player.kueche_display_ma"] = _st("media_player.kueche_display_ma", "idle", friendly_name="Küche Display MA",
                                              supported_features=MA_BITS, mass_player_type="player",
                                              active_queue="media_player.kueche_display", app_id="music_assistant",
                                              volume_level=0.3, is_volume_muted=False, device_class="speaker")
    for eid, name in (("media_player.arbeitszimmer", "Arbeitszimmer"), ("media_player.wohnzimmer", "Wohnzimmer")):
        s[eid] = _st(eid, "idle", friendly_name=name, supported_features=MA_BITS, mass_player_type="player", app_id="music_assistant",
                     volume_level=0.3, is_volume_muted=False, device_class="speaker")
    for eid, name in (("light.kueche", "Küchenlicht"), ("light.arbeitszimmer", "Licht Arbeitszimmer"), ("light.wohnzimmer", "Wohnzimmerlicht")):
        s[eid] = _st(eid, "off", friendly_name=name, supported_features=0)
    s["cover.garage"] = _st("cover.garage", "closed", friendly_name="Garagentor", device_class="garage", supported_features=3)
    s["sensor.aussen"] = _st("sensor.aussen", "4.5", friendly_name="Außentemperatur", unit_of_measurement="°C", device_class="temperature")
    s["weather.zuhause"] = _st("weather.zuhause", "rainy", friendly_name="Wetter", temperature=4.5, temperature_unit="°C", humidity=88)
    with Welt.lock:
        Welt.states.clear()
        Welt.states.update(s)
        Welt.bereiche.clear()
        Welt.bereiche.update({"media_player.kueche_display": "Küche", "media_player.kueche_display_ma": "Küche",
                              "media_player.arbeitszimmer": "Arbeitszimmer", "media_player.wohnzimmer": "Wohnzimmer",
                              "light.kueche": "Küche", "light.arbeitszimmer": "Arbeitszimmer", "light.wohnzimmer": "Wohnzimmer",
                              "cover.garage": "Garage", "sensor.aussen": "Garten", "weather.zuhause": ""})
        Welt.ma.clear()
        Welt.ma.update({"media_player.kueche_display_ma", "media_player.arbeitszimmer", "media_player.wohnzimmer"})
    Welt.lib[:] = [dict(x, artists=list(x["artists"])) for x in BIBLIOTHEK]


# Bibliothek der Music-Assistant-Attrappe (erfundene Namen). Der Katalog nennt das erwartete Medium beim Namen (medien:);
# gespielt wird per URI - medium_passt() loest die URI hier auf.
BIBLIOTHEK = []


def _bib(art, name, artists=()):
    BIBLIOTHEK.append({"art": art, "name": name, "uri": f"library://{art}/{101 + len(BIBLIOTHEK)}", "artists": list(artists)})


_bib("artist", "Die Testband")
for _a in ("Erstes Licht", "Zweites Licht"):
    _bib("album", _a, ["Die Testband"])
_bib("track", "Mondlied", ["Die Testband"])
_bib("artist", "Nordwind")
_bib("album", "Sturmzeit", ["Nordwind"])
_bib("track", "Flaute", ["Nordwind"])
for _a in ("Abendmusik", "Ruhige Musik", "Gute Laune", "Zum Einschlafen"):
    _bib("playlist", _a)
# 3417: Genre-Wunsch "Metal": der Kuenstler "Metal" ist in MA leer (play_media -> HTTP 500 "There is nothing to play here."),
# eine Playlist und ein Radiosender mit dem Begriff spielen. Fuer "spiel Metal" ist nur Playlist/Radio ein Treffer.
LEER = {"Metal"}
_bib("artist", "Metal")
_bib("playlist", "Metal Klassiker")
_bib("radio", "Metal Radio")
MEDIEN_ARTEN = {"playlist"}                             # medien: playlist = irgendeine Playlist (vager Wunsch)


def medium_von_uri(uri):
    return next((x for x in BIBLIOTHEK if x["uri"] == uri), None)


def medium_passt(soll, uri):
    """soll: Name aus BIBLIOTHEK (das Werk selbst oder, bei einem Kuenstler, eines seiner Werke), eine Art (playlist) oder
    eine Liste davon (eines muss passen)."""
    if isinstance(soll, list):
        return any(medium_passt(x, uri) for x in soll)
    x = medium_von_uri(uri)
    if not x:
        return False
    if soll in MEDIEN_ARTEN:
        return x["art"] == soll
    return x["name"] == soll or soll in x["artists"]


def _norm(s):
    s = str(s or "").casefold()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "", s)


def _item(x):
    d = {"name": x["name"], "uri": x["uri"], "media_type": x["art"]}
    if x["art"] in ("album", "track"):
        d["artists"] = [{"name": a, "uri": "library://artist/x"} for a in x["artists"]]
    return d


class Attrappe(http.server.BaseHTTPRequestHandler):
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
        if (self.headers.get("Authorization") or "") != "Bearer " + TOK:
            return self._send(401, {"message": "401: Unauthorized"})
        p = self.path
        with Welt.lock:
            Welt.calls.append((m, p, body.decode("utf-8", "replace")))
        if m == "GET" and p == "/api/":
            return self._send(200, {"message": "API running."})
        if m == "GET" and p == "/api/config":
            return self._send(200, {"version": "2026.12.0", "latitude": 52.0, "location_name": "Test"})
        if m == "POST" and p == "/api/template":
            tpl = json.loads(body or b"{}").get("template", "")
            if "integration_entities" in tpl:
                es = re.findall(r"'(media_player\.[a-z0-9_]+)': \{'ma'", tpl)
                return self._send(200, json.dumps({e: {"ma": e in Welt.ma, "ce": CE if e in Welt.ma else ""} for e in es}).encode(), "text/plain")
            with Welt.lock:
                d = {e: Welt.bereiche.get(e, "") for e in Welt.bereiche if f"'{e}'" in tpl}
            return self._send(200, json.dumps(d).encode(), "text/plain")
        if m == "GET" and p == "/api/states":
            with Welt.lock:
                return self._send(200, json.loads(json.dumps(list(Welt.states.values()))))
        if m == "GET" and p.startswith("/api/states/"):
            with Welt.lock:
                s = Welt.states.get(p[len("/api/states/"):])
                s = json.loads(json.dumps(s)) if s else None
            return self._send(200, s) if s else self._send(404, {"message": "Entity not found."})
        if m == "POST" and p.startswith("/api/services/"):
            pfad, _, query = p.partition("?")
            dom, _, dienst = pfad[len("/api/services/"):].partition("/")
            d = json.loads(body or b"{}")
            if dom == "music_assistant" and dienst in ("search", "get_library"):
                if "return_response" not in query or d.get("config_entry_id") != CE:
                    return self._send(400, {"message": "bad"})
                if dienst == "search":
                    q = _norm(d.get("name"))
                    arten = d.get("media_type") or ["artist", "album", "playlist", "radio", "track"]
                    arten = [arten] if isinstance(arten, str) else arten
                    out = {"artists": [], "albums": [], "playlists": [], "radio": [], "tracks": []}
                    for x in Welt.lib:
                        if x["art"] not in arten or not q or not (q in _norm(x["name"]) or _norm(x["name"]) in q):
                            continue
                        if d.get("artist") and _norm(d["artist"]) not in [_norm(a) for a in x["artists"]] and _norm(d["artist"]) != _norm(x["name"]):
                            continue
                        out["radio" if x["art"] == "radio" else x["art"] + "s"].append(_item(x))
                    lim = d.get("limit") or 25
                    return self._send(200, {"changed_states": [], "service_response": {k: v[:lim] for k, v in out.items()}})
                q = _norm(d.get("search"))
                its = [_item(x) for x in Welt.lib if x["art"] == d.get("media_type") and (q in _norm(x["name"]) or q in _norm("".join(x["artists"])))]
                return self._send(200, {"changed_states": [], "service_response": {"items": its[:d.get("limit") or 25]}})
            with Welt.lock:
                s = Welt.states.get(d.get("entity_id")) if isinstance(d.get("entity_id"), str) else None
                if dom == "music_assistant" and dienst == "play_media":
                    if d.get("entity_id") not in Welt.ma:
                        return self._send(400, {"message": "not MA"})
                    if (medium_von_uri(d.get("media_id")) or {}).get("name") in LEER:
                        Welt.abgelehnt.add(len(Welt.calls) - 1)
                        return self._send(500, {"message": "There is nothing to play here."})
                    s["state"] = "playing"
                    q = s["attributes"].get("active_queue")
                    if q in Welt.states:
                        Welt.states[q]["state"] = "playing"
                elif s and dom == "media_player":
                    a = s["attributes"]
                    if dienst == "volume_set":
                        a["volume_level"] = d.get("volume_level")
                    elif dienst in ("volume_up", "volume_down"):
                        a["volume_level"] = round(min(1.0, max(0.0, (a.get("volume_level") or 0) + (0.1 if dienst == "volume_up" else -0.1))), 2)
                    elif dienst in ("media_pause", "media_stop"):
                        s["state"] = "paused"
                    elif dienst == "media_play":
                        s["state"] = "playing"
                elif s and dom == "light":
                    s["state"] = "on" if dienst == "turn_on" else "off" if dienst == "turn_off" else s["state"]
                elif s and dom == "cover":
                    s["state"] = "open" if dienst == "open_cover" else "closed" if dienst == "close_cover" else s["state"]
            return self._send(200, [])
        return self._send(404, {"message": "Not found"})

    def do_GET(self):
        self._handle("GET")

    def do_POST(self):
        self._handle("POST")


def attrappe_starten():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Attrappe)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


# --- Katalog -------------------------------------------------------------------------------------------------------------
def katalog_laden(pfad=FAELLE):
    with open(pfad, encoding="utf-8") as f:
        k = yaml.safe_load(f)
    faelle = k.get("faelle") or []
    ids = set()
    for f in faelle:
        assert f.get("id") and f["id"] not in ids, f"Fall-ID fehlt oder doppelt: {f.get('id')}"
        ids.add(f["id"])
        assert f.get("funktion"), f["id"]
        assert f.get("kontexte"), f["id"] + ": kontexte fehlen"
        for c in f["kontexte"]:
            assert c.get("geraet") in ("echo", "display"), f["id"]
        if f.get("runden"):
            for k, r in enumerate(f["runden"]):
                assert r.get("saetze"), f["id"] + ": Runde ohne Saetze"
                ovs = [c["runden"][k] for c in f["kontexte"] if isinstance(c.get("runden"), list) and k < len(c["runden"])]
                _medien_pruefen(f["id"] + f" Runde {k + 1}", [r] + [o for o in ovs if isinstance(o, dict)], r["saetze"], k > 0)
        else:
            assert 15 <= len(f.get("saetze") or []) <= 30, f"{f['id']}: {len(f.get('saetze') or [])} Saetze (15-30 erwartet)"
            _medien_pruefen(f["id"], [f] + f["kontexte"], f["saetze"], False)
    return faelle


def satz_text(x):
    """Satz im Katalog: Text oder {s: Text, medien: Name aus der Bibliothek}."""
    return x["s"] if isinstance(x, dict) else x


def _spielen(e):
    return [a for a in ((e or {}).get("aktionen") or []) if a.get("was") == "spielen"]


def _medien_pruefen(wo, quellen, saetze, folgerunde):
    """Jede erwartete spielen-Aktion braucht ein Medium: am Satz (medien:) oder an der Aktion (Art, wie_vorrunde)."""
    namen = {x["name"] for x in BIBLIOTHEK} | MEDIEN_ARTEN

    def gueltig(m):
        return all(y in namen for y in m) if isinstance(m, list) and m else m in namen
    for x in saetze:
        if isinstance(x, dict):
            assert set(x) <= {"s", "medien"} and x.get("s"), f"{wo}: Satz {x}"
            assert gueltig(x.get("medien")), f"{wo}: Medium '{x.get('medien')}' nicht in der Bibliothek"
    for q in quellen:
        for a in _spielen(q.get("erwartet")):
            m = a.get("medien")
            if m == "wie_vorrunde":
                assert folgerunde, f"{wo}: medien: wie_vorrunde nur in einer Folgerunde"
            elif m is not None:
                assert gueltig(m), f"{wo}: Medium '{m}' nicht in der Bibliothek"
            else:
                ohne = [satz_text(x) for x in saetze if not (isinstance(x, dict) and x.get("medien"))]
                assert not ohne, f"{wo}: spielen erwartet, aber kein Medium bei '{ohne[0]}'"


def _mit_medium(e, satz, vorrunde=None):
    """Erwartung fuer genau diesen Satz: spielen-Aktionen bekommen das Medium des Satzes (vor dem der Aktion) bzw. der Vorrunde."""
    if not _spielen(e):
        return e
    e = dict(e, aktionen=[dict(a) for a in e["aktionen"]])
    for a in e["aktionen"]:
        if a.get("was") != "spielen":
            continue
        if a.get("medien") == "wie_vorrunde":
            a["medien"] = vorrunde
        elif isinstance(satz, dict):
            a["medien"] = satz["medien"]
    return e


def _erwartung(basis, ctx):
    """Erwartung eines Satzes: Fall bzw. Runde, ueberschrieben durch den Kontext (erwartet/erlaubt je Kontext)."""
    e = dict(basis.get("erwartet") or {})
    erlaubt = list(basis.get("erlaubt") or (["aktion"] if e else []))
    if ctx.get("erwartet") is not None:
        e = dict(ctx["erwartet"])
    if ctx.get("erlaubt") is not None:
        erlaubt = list(ctx["erlaubt"])
    return e, erlaubt


def ctx_key(ctx):
    c = dict(KONTEXT_STANDARD, **{k: v for k, v in ctx.items() if k in ("geraet", "musik", "timer", "tageszeit", "liste")})
    return f"{c['geraet']}|musik={c['musik']}|timer={c['timer']}|{c['tageszeit']}|liste={c['liste']}"


def einheiten(faelle, schnell, nur=None, max_saetze=None):
    """-> Liste von Durchlaeufen {fall, ctx, runden: [{satz, erwartet, erlaubt}], variante}. Einzelfall: eine Runde."""
    out = []
    for f in faelle:
        if nur and f["id"] not in nur:
            continue
        kontexte = f["kontexte"][:1] if schnell else f["kontexte"]
        if f.get("runden"):
            n = f.get("varianten") or max(len(r["saetze"]) for r in f["runden"])     # Satz i je Runde: i modulo Anzahl
            if schnell:
                n = min(n, SCHNELL_DIALOGE)
            if max_saetze:
                n = min(n, max_saetze)
            for ctx in kontexte:
                for i in range(n):
                    runden = []
                    ov = ctx.get("runden") if isinstance(ctx.get("runden"), list) else []
                    vorrunde = None             # Medium der letzten Runde, die etwas spielen sollte ("nee, im Wohnzimmer")
                    for k, r in enumerate(f["runden"]):
                        e, erl = _erwartung(r, ov[k] if k < len(ov) and isinstance(ov[k], dict) else {})
                        x = r["saetze"][i % len(r["saetze"])]
                        e = _mit_medium(e, x, vorrunde)
                        vorrunde = next((a["medien"] for a in _spielen(e)), vorrunde)
                        runden.append({"satz": satz_text(x), "erwartet": e, "erlaubt": erl})
                    out.append({"fall": f, "ctx": ctx, "runden": runden, "variante": i})
        else:
            saetze = f["saetze"][:SCHNELL_SAETZE] if schnell else f["saetze"]
            if max_saetze:
                saetze = saetze[:max_saetze]
            e, erl = _erwartung(f, {})
            for ctx in kontexte:
                e2, erl2 = _erwartung({"erwartet": e, "erlaubt": erl}, ctx)
                for i, x in enumerate(saetze):
                    out.append({"fall": f, "ctx": ctx, "runden": [{"satz": satz_text(x), "erwartet": _mit_medium(e2, x), "erlaubt": erl2}],
                                "variante": i})
    return out


# --- Beobachten ----------------------------------------------------------------------------------------------------------
ENT_KEY = {"media_player.kueche_display": "eigen@display", "media_player.kueche_display_ma": "eigen@display",
           "media_player.arbeitszimmer": "eigen@echo", "media_player.wohnzimmer": "wohnzimmer",
           "light.kueche": "licht_raum@display", "light.arbeitszimmer": "licht_raum@echo", "light.wohnzimmer": "licht_wohnzimmer",
           "cover.garage": "garagentor"}
MEDIEN_WAS = {"media_pause": "pausieren", "media_stop": "pausieren", "media_play": "weiter", "media_play_pause": "weiter",
              "media_next_track": "naechste", "media_previous_track": "vorherige", "volume_up": "lauter", "volume_down": "leiser"}


def ziel_von(eid, geraet):
    k = ENT_KEY.get(eid, eid)
    return k[:-len("@" + geraet)] if k.endswith("@" + geraet) else k


def ha_aktionen(seit, vorher_vol, geraet):
    """Schreibende Dienstaufrufe seit Welt.calls[seit] -> kanonische Aktionen."""
    out = []
    with Welt.lock:
        neu = list(Welt.calls[seit:])
    for i, (m, p, body) in enumerate(neu):
        if m != "POST" or not p.startswith("/api/services/") or (seit + i) in Welt.abgelehnt:
            continue
        dom, _, dienst = p[len("/api/services/"):].split("?")[0].partition("/")
        if (dom, dienst) in (("music_assistant", "search"), ("music_assistant", "get_library"), ("media_player", "shuffle_set")):
            continue
        try:
            d = json.loads(body or "{}")
        except ValueError:
            d = {}
        eid = d.get("entity_id") if isinstance(d.get("entity_id"), str) else str(d.get("entity_id"))
        z = ziel_von(eid, geraet)
        if dom == "music_assistant" and dienst == "play_media":
            out.append({"was": "spielen", "ziel": z, "medien": d.get("media_id")})
        elif dom == "media_player" and dienst == "volume_set":
            v = d.get("volume_level")
            alt = vorher_vol.get(eid)
            out.append({"was": "lautstaerke", "ziel": z, "wert": v,
                        "richtung": None if alt is None or v is None else ("lauter" if v > alt else "leiser" if v < alt else "gleich")})
        elif dom == "media_player" and dienst in MEDIEN_WAS:
            out.append({"was": MEDIEN_WAS[dienst], "ziel": z})
        elif dom in ("light", "switch") and dienst in ("turn_on", "turn_off"):
            out.append({"was": "licht_an" if dienst == "turn_on" else "licht_aus", "ziel": z})
        elif dom == "cover":
            out.append({"was": {"open_cover": "tor_auf", "close_cover": "tor_zu"}.get(dienst, "cover_" + dienst), "ziel": z})
        else:
            out.append({"was": f"ha:{dom}.{dienst}", "ziel": z})
    return out


def _einst(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    v = r[0] if r else None
    return v if isinstance(v, dict) else json.loads(v or "{}")


def _zeilen(lid):
    with connect() as c:
        rows = c.execute("SELECT id, title, props FROM note WHERE parent_id=? AND deleted_at IS NULL", (lid,)).fetchall()
    out = {}
    for r in rows:
        p = r[2] if isinstance(r[2], dict) else json.loads(r[2] or "{}")
        out[r[0]] = ((r[1] or "").strip(), p.get("ok") is True)
    return out


def _timer_ids(did):
    from saga import echo_timer
    echo_timer._laden()
    with echo_timer._lock:
        return {k for k, x in echo_timer._laufend.items() if x["did"] == did and x["ende"] > time.time()}


# --- Bewerten ------------------------------------------------------------------------------------------------------------
def _passt(e, a, geraet):
    for k, v in e.items():
        if k in ("mehrfach",):
            continue
        if k == "was":
            if v in ("lauter", "leiser") and a.get("was") == "lautstaerke" and a.get("richtung") == v:
                continue                        # relativ per volume_set (vom alten Wert aus) zaehlt wie volume_up/down
            if a.get("was") != v:
                return False
        elif k == "wert" and isinstance(v, (int, float)) and not isinstance(v, bool):
            if not isinstance(a.get("wert"), (int, float)) or abs(float(a["wert"]) - float(v)) > 0.006:
                return False
        elif k == "eintraege":
            if sorted(_norm(x) for x in a.get("eintraege") or []) != sorted(_norm(x) for x in v):
                return False
        elif k == "eintrag":
            if _norm(a.get("eintrag")) != _norm(v):
                return False
        elif k == "medien":
            if not medium_passt(v, a.get("medien")):
                return False
        elif a.get(k) != v:
            return False
    return True


def _abgleich(erwartet, optional, ist, geraet):
    """Erwartete Aktionen gegen beobachtete -> (fehlend, zuviel). mehrfach: true = eine oder mehrere gleiche Aktionen."""
    rest = list(ist)
    fehlend = []
    for e in erwartet:
        treffer = [a for a in rest if _passt(e, a, geraet)]
        if not treffer:
            fehlend.append(e)
            continue
        for a in (treffer if e.get("mehrfach") else treffer[:1]):
            rest.remove(a)
    for o in optional or []:
        for a in [a for a in rest if _passt(o, a, geraet)]:
            rest.remove(a)
    return fehlend, rest


def _kurz(a):
    if not isinstance(a, dict):
        return str(a)
    t = a.get("was", "?")
    if a.get("ziel"):
        t += " @" + str(a["ziel"])
    if a.get("wert") is not None:
        t += f" {a['wert']}"
    if a.get("sekunden") is not None:
        t += f" {a['sekunden']}s"
    if a.get("eintraege"):
        t += " " + "+".join(a["eintraege"])
    if a.get("eintrag"):
        t += " " + a["eintrag"]
    if a.get("medien"):
        m = a["medien"]
        x = medium_von_uri(m) if isinstance(m, str) else None
        t += " " + (x["name"] if x else m if isinstance(m, str) else "/".join(str(y) for y in m))
    return t


def _satz_muster(sagen):
    """Antwortsatz -> Vorlage (Namen und Zahlen raus), damit gleiche Antworten ein Muster ergeben."""
    s = re.sub(r"\d+", "N", sagen or "")
    s = re.sub(r"„[^“]*“", "„…“", s)
    return s[:80]


def bewerten(beob, erwartet, erlaubt, satz, luecke, geraet):
    """-> (ergebnis, muster). ergebnis: treffer | falsch | ki | luecke | fehler."""
    if beob["weg"] == "fehler":
        return "fehler", "Serverfehler: " + beob.get("fehler", "")[:80]
    ist = beob["aktionen"]
    rf = beob["rueckfrage"]
    if beob["weg"] == "ki" and ist:             # der Schnellweg hat geschaltet und den Satz trotzdem an die KI gegeben
        return "falsch", "schaltet und gibt trotzdem an die KI (" + ", ".join(sorted({a["was"] for a in ist})) + ")"
    if luecke:
        if ist:                                 # Luecke heisst: nichts tun (z. B. kein Geister-Timer aus "weck mich um 7")
            return "falsch", "Aktion ohne Auftrag (" + ", ".join(sorted({a["was"] for a in ist})) + ")"
        return "luecke", "an die KI" if beob["weg"] == "ki" else ("Rueckfrage" if rf else "Antwort: " + _satz_muster(beob["sagen"]))
    if beob["weg"] == "ki":
        return "ki", ""
    soll = erwartet.get("aktionen") or []
    lesen = erwartet.get("lesen") or []
    if "aktion" in erlaubt and (soll or lesen):
        fehlend, zuviel = _abgleich(soll, erwartet.get("optional"), ist, geraet)
        lese_ok = not lesen or beob.get("werkzeug") in lesen
        if not fehlend and not zuviel and lese_ok and (not rf or erwartet.get("rueckfrage_ok")):
            return "treffer", ""
    if "rueckfrage" in erlaubt and rf and not ist:
        return "treffer", ""
    if not ist and not rf:
        if "kein_timer" in erlaubt and re.search(r"\bkein(en)?\s+(laufenden\s+)?Timer\b", beob["sagen"] or "", re.I):
            return "treffer", ""
        if any(x in erlaubt for x in ("ablehnung", "keine_aktion", "antwort")):
            return "treffer", ""
    # --- falsch: Muster bestimmen ---
    if not soll and ist:
        return "falsch", "Aktion ohne Auftrag (" + ", ".join(sorted({a["was"] for a in ist})) + ")"
    if rf and not ist:
        if "kein_timer" in erlaubt:
            return "falsch", "Geister-Timer: Rueckfrage, obwohl kein Timer laeuft"
        s = beob["sagen"] or ""
        if re.search(r"meinst du|welche[nr]? |wo soll", s, re.I):
            return "falsch", "fragt nach Player/Raum statt zu handeln"
        return "falsch", "unnoetige Rueckfrage (" + _satz_muster(s) + ")"
    if soll and not ist:
        if beob.get("suche") and any(e.get("was") == "spielen" for e in soll):
            return "falsch", "findet die Musik nicht (Suchwort aus dem Satz passt nicht)"
        if lesen:
            return "falsch", f"liest nicht ({beob.get('werkzeug') or 'kein Werkzeug'}: {_satz_muster(beob['sagen'])})"
        return "falsch", "tut nichts: " + _satz_muster(beob["sagen"])
    if lesen and not soll and not ist and not rf:
        return "falsch", f"liest nicht ({beob.get('werkzeug') or 'kein Werkzeug'} statt {'/'.join(lesen)}: {_satz_muster(beob['sagen'])})"
    if soll and ist:
        e0, a0 = soll[0], ist[0]
        gleiche = [a for a in ist if a.get("was") == e0.get("was") or (e0.get("was") in ("lauter", "leiser") and a.get("was") == "lautstaerke")]
        if gleiche:
            a0 = gleiche[0]
            if e0.get("ziel") and a0.get("ziel") != e0.get("ziel"):
                return "falsch", f"falsches Ziel ({e0['ziel']} erwartet, {a0.get('ziel')} bekommen)"
            if e0.get("medien") and not medium_passt(e0["medien"], a0.get("medien")):
                return "falsch", "spielt das Falsche (Medium aus dem Satz nicht getroffen)"
            if "wert" in e0 and not _passt({"wert": e0["wert"]}, a0, geraet):
                if re.search(r"%|prozent", satz, re.I):
                    return "falsch", "versteht Prozent nicht"
                return "falsch", "falscher Wert"
            if "sekunden" in e0 and a0.get("sekunden") != e0["sekunden"]:
                return "falsch", "falsche Timer-Dauer"
            if e0.get("was") in ("lauter", "leiser") and a0.get("was") == "lautstaerke":
                return "falsch", "falsche Richtung"
            if len(ist) > len(soll):
                return "falsch", "zusaetzliche Aktion (" + ", ".join(_kurz(a) for a in ist if a is not a0) + ")"
            if rf:
                return "falsch", "Aktion und trotzdem Rueckfrage"
            return "falsch", "Aktion weicht ab (" + _kurz(a0) + ")"
        return "falsch", f"falsche Aktion ({', '.join(sorted({a['was'] for a in ist}))} statt {e0.get('was')})"
    if not soll and not ist and not rf:
        return "falsch", "Antwort passt nicht (" + "/".join(erlaubt) + " erwartet): " + _satz_muster(beob["sagen"])
    return "falsch", "weicht ab"


# --- Lauf ------------------------------------------------------------------------------------------------------------------
class Lauf:
    def __init__(self):
        self.dev = {}                       # geraet -> did
        self.liste = None
        self.ki = []

    # -- Einrichtung --
    def einrichten(self):
        from saga import raum
        srv = attrappe_starten()
        url = f"http://127.0.0.1:{srv.server_port}"
        auth.save_setting("allowed_hosts", ", ".join(h for h in (BASE_HOSTS, f"127.0.0.1:{srv.server_port}") if h))
        auth.settings(fresh=True)
        time.sleep(5.6)                     # Einstellungen sind im Server 5 s zwischengespeichert
        did_d, _ = raum.anlegen(U, "Küche", "Küche")
        did_e, _ = raum.anlegen(U, "Arbeitszimmer", "Arbeitszimmer")
        with connect() as c, c:
            c.execute("UPDATE raum_device SET art='echo' WHERE id=?", (did_e,))
        self.dev = {"display": did_d, "echo": did_e}
        welt_bauen(did_d)
        s, d = call("PUT", "/api/settings/ha", U, {"url": url, "token": TOK})
        muss("HA-Anbindung", s == 200 and d.get("eingerichtet") is True, (s, d))
        licht = lambda n, e: {"name": n, "entity_id": e, "dienste": ["light.turn_on", "light.turn_off"]}  # noqa: E731
        anz = lambda n, e: {"name": n, "entity_id": e}  # noqa: E731
        gemeinsam = [anz("Garagentor", "cover.garage"), anz("Außentemperatur", "sensor.aussen"), anz("Wetter", "weather.zuhause"),
                     anz("Wohnzimmer", "media_player.wohnzimmer")]
        s, d = call("PUT", f"/api/settings/raum/{did_d}/ha", U, {
            "ha_anzeigen": gemeinsam,
            "ha_aktionen": [licht("Küchenlicht", "light.kueche"), licht("Wohnzimmerlicht", "light.wohnzimmer"),
                            {"name": "Garagentor", "entity_id": "cover.garage", "dienste": ["cover.open_cover", "cover.close_cover"],
                             "tor_ok": True}]})
        muss("Freigaben Display Küche (2 Lichter, Garagentor mit Haken, 4 Anzeigen)", s == 200 and len(d.get("ha_aktionen") or []) >= 3, (s, d))
        s, d = call("PUT", f"/api/settings/raum/{did_e}/ha", U, {
            "ha_anzeigen": gemeinsam + [anz("Arbeitszimmer", "media_player.arbeitszimmer")],
            "ha_aktionen": [licht("Licht Arbeitszimmer", "light.arbeitszimmer"), licht("Wohnzimmerlicht", "light.wohnzimmer")]})
        muss("Freigaben Echo Arbeitszimmer (2 Lichter, kein Tor, 5 Anzeigen)", s == 200 and len(d.get("ha_aktionen") or []) >= 2, (s, d))
        s, d = call("POST", "/api/notes", U, {"kind": "database", "title": "Einkaufsliste"})
        muss("Einkaufsliste angelegt", s == 200, (s, d))
        self.liste = d["id"]
        s, d = call("PATCH", f"/api/notes/{self.liste}", U, {"schema": {
            "props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}], "views": [{"id": "a", "name": "A", "type": "table"}],
            "tasks": {"done": "ok"}}})
        muss("Einkaufsliste: Spalte Erledigt", s == 200, (s, d))
        for did in (did_d, did_e):
            s, d = call("PUT", f"/api/settings/raum/{did}/freigaben", U, {"listen": [self.liste]})
            muss(f"Einkaufsliste freigegeben ({did})", s == 200, (s, d))
        self.liste_setzen("ohne_milch")
        # Pruefen, dass die Welt steht: eigener Player des Displays erkannt, Echo-Player freigegeben
        from saga import raum_ki
        ps_d = [p["name"] for p in raum_ki.medien_spieler(self.dev_von("display"))]
        ps_e = [p["name"] for p in raum_ki.medien_spieler(self.dev_von("echo"))]
        muss(f"Player Display {ps_d}, Echo {ps_e}", "Küche Display" in ps_d and "Arbeitszimmer" in ps_e and "Wohnzimmer" in ps_d, (ps_d, ps_e))

    def dev_von(self, geraet):
        from saga import raum
        with connect() as c:
            r = c.execute(f"SELECT {raum._COLS} FROM raum_device WHERE id=?", (self.dev[geraet],)).fetchone()
        return raum._row(r)

    def liste_setzen(self, art):
        """Einkaufsliste: genau "Brot" (offen) und bei mit_milch "Milch" (offen)."""
        with connect() as c, c:
            c.execute("UPDATE note SET deleted_at=? WHERE parent_id=? AND deleted_at IS NULL", (time.time(), self.liste))
        for t in ["Brot"] + (["Milch"] if art == "mit_milch" else []):
            s, d = call("POST", "/api/notes", U, {"parent_id": self.liste, "title": t, "props": {}})
            if s != 200:
                raise RuntimeError(f"Listenzeile {t}: {s} {d}")
        self._liste_stand = art

    # -- je Durchlauf --
    def welt_setzen(self, ctx):
        from saga import echo_timer, raum_daten, raum_ki, raum_medien
        c = dict(KONTEXT_STANDARD, **ctx)
        g = c["geraet"]
        welt_bauen(self.dev["display"])
        with Welt.lock:
            eigen = ["media_player.kueche_display", "media_player.kueche_display_ma"] if g == "display" else ["media_player.arbeitszimmer"]
            ziel = {"eigen": eigen, "eigen_pausiert": eigen, "wohnzimmer": ["media_player.wohnzimmer"]}.get(c["musik"], [])
            for eid in ziel:
                Welt.states[eid]["state"] = "paused" if c["musik"] == "eigen_pausiert" else "playing"
                Welt.states[eid]["attributes"].update(media_title="Ein Lied", media_artist="Die Testband")
        os.environ["SAGA_RAUM_NACHT_STUNDE"] = "23" if c["tageszeit"] == "nacht" else "12"
        for did in self.dev.values():
            raum_ki.vergessen(U, did)
            raum_medien.verwerfen_offen(did)
        raum_daten._rate.clear()
        # Echo-Timer: alle weg, bei timer=ja einer (ohne Namen, noch 400 s)
        did_e = self.dev["echo"]
        echo_timer._laden()
        with echo_timer._lock:
            for k in [k for k, x in echo_timer._laufend.items() if x["did"] == did_e]:
                echo_timer._laufend.pop(k, None)
        with connect() as cn, cn:
            cn.execute("DELETE FROM echo_timer WHERE raum_device_id=?", (did_e,))
        if c["timer"] == "ja" and g == "echo":
            with echo_timer._lock:
                echo_timer._laufend["t_alltag" + secrets.token_hex(4)] = {"did": did_e, "uid": U, "name": "", "sekunden": 600, "ende": time.time() + 400}
        # Design zurueck auf Hell (ohne Vorher), Liste wie im Kontext
        with connect() as cn, cn:
            for did in self.dev.values():
                cn.execute("UPDATE raum_device SET einstellungen = (COALESCE(einstellungen, '{}'::jsonb) - 'theme_vorher') || ?::jsonb WHERE id=?",
                           (json.dumps({"theme": "hell"}), did))
        if c["liste"] != self._liste_stand or self._liste_schmutzig:
            self.liste_setzen(c["liste"])
            self._liste_schmutzig = False

    _liste_schmutzig = False
    _liste_stand = None

    async def satz(self, geraet, text, gid):
        from saga import echo_timer, raum_ki
        dev = self.dev_von(geraet)
        did = dev["id"]
        with Welt.lock:
            seit = len(Welt.calls)
            vol = {e: s["attributes"].get("volume_level") for e, s in Welt.states.items() if e.startswith("media_player.")}
        th0 = _einst(did).get("theme")
        z0 = _zeilen(self.liste)
        t0 = _timer_ids(did) if geraet == "echo" else set()
        REC.clear()
        n_ki = len(self.ki)
        b = {"text": text, "sprache": "de", "kann": ["player"] if geraet == "display" else []}
        if gid:
            b["gespraech"] = gid
        beob = {"weg": "schnell", "aktionen": [], "rueckfrage": False, "sagen": "", "werkzeug": None, "status": None}
        t_an = time.monotonic()
        try:
            resp = await raum_ki.sprechen(dev, b)
            d = json.loads(bytes(resp.body))
            beob["status"] = resp.status_code
        except Exception as ex:  # noqa: BLE001 - jeder Absturz ist ein Befund
            beob.update(weg="fehler", fehler=f"{type(ex).__name__}: {ex}", trace=traceback.format_exc()[-1500:])
            return beob, None
        beob["ms"] = int((time.monotonic() - t_an) * 1000)
        beob["sagen"] = d.get("sagen") or ""
        ki = len(self.ki) > n_ki or (d.get("code") in ("raum_ki_aus", "alltag_an_ki") and not d.get("schnellweg"))
        if ki:
            beob["weg"] = "ki"                  # trotzdem weiter beobachten: hat der Schnellweg vorher schon geschaltet?
        elif resp.status_code >= 500:
            beob.update(weg="fehler", fehler=f"HTTP {resp.status_code} {d.get('code')}")
            return beob, None
        elif not d.get("schnellweg"):
            beob.update(weg="fehler", fehler=f"unerwartete Antwort {resp.status_code} {d.get('code')}")
            return beob, None
        if REC and not ki:
            absicht, r = REC[-1]
            beob["absicht"] = absicht.get("art")
            if r:
                beob["werkzeug"] = r[1]
                beob["ergebnis"] = r[2] if isinstance(r[2], dict) else {}
        beob["rueckfrage"] = bool(d.get("weiter_zuhoeren")) and not ki
        with Welt.lock:
            neu_calls = list(Welt.calls[seit:])
        beob["suche"] = [json.loads(b or "{}").get("name") or "" for m, p, b in neu_calls if p.startswith("/api/services/music_assistant/search")]
        akt = ha_aktionen(seit, vol, geraet)
        for a in d.get("client_actions") or []:
            if not isinstance(a, dict):
                continue
            if a.get("art") == "timer":
                akt.append({"was": "timer", "sekunden": a.get("sekunden"), "name": a.get("name") or ""})
                if geraet == "echo":                 # wie saga/echo_sprache.py: Timer aus der Antwort stellt Saga beim Dot
                    await asyncio.to_thread(echo_timer.starten, dev, a.get("name") or "", a.get("sekunden"))
            elif a.get("art") == "player":
                akt.append({"was": "player_anzeige", "wert": a.get("aktion")})
            else:
                akt.append({"was": "client:" + str(a.get("art"))})
        if geraet == "echo":
            weg = t0 - _timer_ids(did)
            if weg:
                akt.append({"was": "timer_stopp", "anzahl": len(weg)})
        th1 = _einst(did).get("theme")
        if th1 != th0:
            akt.append({"was": "design", "wert": th1})
        z1 = _zeilen(self.liste)
        neu = [z1[k][0] for k in z1 if k not in z0]
        if neu:
            akt.append({"was": "liste_hinzufuegen", "eintraege": neu})
            self._liste_schmutzig = True
        for k in z1:
            if k in z0 and z1[k][1] and not z0[k][1]:
                akt.append({"was": "liste_abhaken", "eintrag": z1[k][0]})
                self._liste_schmutzig = True
        weg_z = [z0[k][0] for k in z0 if k not in z1]
        if weg_z:
            akt.append({"was": "liste_geloescht", "eintraege": weg_z})
            self._liste_schmutzig = True
        beob["aktionen"] = akt
        return beob, (None if ki else d.get("gespraech"))


REC = []


def _einhaengen(lauf):
    """Schnellweg mitschreiben, KI-Weg ersetzen (kein Modellaufruf, keine Kosten)."""
    from saga import echo_timer, raum_ha, raum_ha_display, raum_ki, raum_medien, raum_musik  # haengen sich in raum_ki ein
    assert echo_timer and raum_ha and raum_medien and raum_musik
    assert raum_ha_display.router is not None and raum_ki.TIMER is not None and raum_ki.MEDIEN is not None and raum_ki.MUSIK is not None
    orig = raum_ki.schnell_ausfuehren

    def mit(dev, absicht, st):
        r = orig(dev, absicht, st)
        REC.append((dict(absicht), r))
        return r
    raum_ki.schnell_ausfuehren = mit

    async def an_ki(dev, text, *a, **kw):
        lauf.ki.append(text)
        return raum_ki._antwort(503, {"code": "alltag_an_ki", "error": "an die KI (im Alltagstester ersetzt)", "sagen": ""})
    raum_ki._sprechen = an_ki

    async def ki_da(dev, text, sprache, gid_in, absicht, resp, belegt=False):
        return resp                             # 3109: die KI gilt hier als erreichbar - kein ungeprueftes Eintragen ohne Schluessel
    raum_ki._ohne_ki = ki_da


async def ablauf(lauf, liste):
    res = []
    for i, u in enumerate(liste):
        f, ctx = u["fall"], u["ctx"]
        g = ctx["geraet"]
        lauf.welt_setzen(ctx)
        gid = None
        vorrunde_offen = False                  # eine Vorrunde ging an die KI: der Zusammenhang fehlt, Folgerunden nicht bewerten
        for k, r in enumerate(u["runden"]):
            beob, gid_neu = await lauf.satz(g, r["satz"], gid)
            # Gespraech: Display im Folgemodus (immer weiter), Echo nur nach einer Rueckfrage (wie echo_sprache)
            gid = gid_neu if (g == "display" or beob.get("rueckfrage")) else None
            erg, muster = bewerten(beob, r["erwartet"], r["erlaubt"], r["satz"], f.get("luecke"), g)
            if vorrunde_offen and erg == "falsch" and beob["weg"] != "ki":
                erg, muster = "ki", "Vorrunde an die KI (ohne KI-Weg nicht bewertbar)"
            vorrunde_offen = vorrunde_offen or beob["weg"] in ("ki", "fehler")
            res.append({"fall": f["id"], "funktion": f["funktion"], "kontext": ctx_key(ctx), "geraet": g, "runde": k + 1,
                        "runden": len(u["runden"]), "variante": u["variante"], "satz": r["satz"], "ergebnis": erg, "muster": muster,
                        "erwartet": {"aktionen": [_kurz(a) for a in (r["erwartet"].get("aktionen") or [])],
                                     "lesen": r["erwartet"].get("lesen") or [], "erlaubt": r["erlaubt"]},
                        "beob": {"weg": beob["weg"], "aktionen": [_kurz(a) for a in beob["aktionen"]], "rueckfrage": beob["rueckfrage"],
                                 "werkzeug": beob.get("werkzeug"), "sagen": beob["sagen"][:200], "ms": beob.get("ms"),
                                 **({"suche": beob["suche"]} if beob.get("suche") else {}),
                                 **({"fehler": beob["fehler"]} if beob.get("fehler") else {})},
                        "luecke": f.get("luecke") or ""})
            if beob.get("trace"):
                print(beob["trace"], flush=True)
        if (i + 1) % 100 == 0:
            print(f"... {i + 1}/{len(liste)} Durchlaeufe", flush=True)
    return res


# --- Bericht ---------------------------------------------------------------------------------------------------------------
def schluessel(r):
    return f"{r['fall']}|{r['kontext']}|{r['runde']}|{r['satz']}"


def ist_neu(r, bekannt):
    """Bekannt ist ein Fehlgriff nur mit demselben Muster: scheitert ein bekannter Satz anders (schlimmer), ist das neu."""
    return bekannt.get(schluessel(r)) != r["muster"]


def bekannt_laden():
    try:
        with open(BEKANNT, encoding="utf-8") as f:
            return (json.load(f) or {}).get("eintraege") or {}
    except FileNotFoundError:
        return {}


def bericht(res, modus, dauer, bekannt, ordner):
    funktionen = {}
    for r in res:
        if r["funktion"] == "Folgefragen" and r["runde"] == 1:
            key = "Folgefragen (Runde 1)"
        else:
            key = r["funktion"]
        x = funktionen.setdefault(key, {"saetze": 0, "treffer": 0, "falsch": 0, "ki": 0, "luecke": 0, "fehler": 0})
        x["saetze"] += 1
        x[r["ergebnis"]] += 1
    muster = {}
    for r in res:
        if r["ergebnis"] in ("falsch", "fehler"):
            m = muster.setdefault(r["muster"], {"anzahl": 0, "funktionen": set(), "beispiele": [], "neu": 0})
            m["anzahl"] += 1
            m["funktionen"].add(r["funktion"])
            if ist_neu(r, bekannt):
                m["neu"] += 1
            if len(m["beispiele"]) < 4:
                m["beispiele"].append(r)
    luecken = {}
    for r in res:
        if r["ergebnis"] == "luecke":
            luecken.setdefault(r["luecke"], {}).setdefault(r["muster"], []).append(r)
    summe = {k: sum(x[k] for x in funktionen.values()) for k in ("saetze", "treffer", "falsch", "ki", "luecke", "fehler")}
    zeilen = [f"# Alltagstester Raumgeraete ({modus})", "",
              f"Stand: {time.strftime('%Y-%m-%d %H:%M')}, Dauer {dauer:.0f} s, {summe['saetze']} Saetze "
              f"({len({(r['fall'], r['kontext'], r['variante']) for r in res})} Durchlaeufe). Nur Schnellweg + feste Regeln "
              "(kein Modell-Schluessel in der Testumgebung): \"an KI\" = der Schnellweg nahm den Satz nicht, nicht bewertet.", "",
              "## Trefferquote je Funktion", "",
              "| Funktion | Saetze | Treffer | Falsch | an KI | Luecke | Fehler | Quote (Schnellweg) | Abdeckung |",
              "|---|---|---|---|---|---|---|---|---|"]
    for k, x in funktionen.items():
        bew = x["treffer"] + x["falsch"]
        quote = f"{100 * x['treffer'] / bew:.0f} %" if bew else "-"
        abd = f"{100 * bew / x['saetze']:.0f} %" if x["saetze"] - x["luecke"] else "-"
        zeilen.append(f"| {k} | {x['saetze']} | {x['treffer']} | {x['falsch']} | {x['ki']} | {x['luecke']} | {x['fehler']} | {quote} | {abd} |")
    bew = summe["treffer"] + summe["falsch"]
    zeilen.append(f"| **Summe** | {summe['saetze']} | {summe['treffer']} | {summe['falsch']} | {summe['ki']} | {summe['luecke']} | "
                  f"{summe['fehler']} | {(100 * summe['treffer'] / bew) if bew else 0:.0f} % | {(100 * bew / summe['saetze']) if summe['saetze'] else 0:.0f} % |")
    zeilen += ["", "Quote = Treffer / (Treffer + Falsch); Abdeckung = Anteil, den der Schnellweg selbst beantwortet.", "",
               "## Fehlermuster (schlimmste zuerst)", ""]
    if not muster:
        zeilen.append("Keine.")
    for name, m in sorted(muster.items(), key=lambda kv: -kv[1]["anzahl"]):
        zeilen.append(f"### {name} - {m['anzahl']}x ({', '.join(sorted(m['funktionen']))}){' - NEU: ' + str(m['neu']) if m['neu'] else ''}")
        for r in m["beispiele"]:
            zeilen.append(f"- `{r['satz']}` ({r['geraet']}, {r['kontext'].split('|', 1)[1]}, Runde {r['runde']}): erwartet "
                          f"{', '.join(r['erwartet']['aktionen'] or r['erwartet']['lesen']) or '/'.join(r['erwartet']['erlaubt'])}; bekommen "
                          f"{', '.join(r['beob']['aktionen']) or ('Rueckfrage' if r['beob']['rueckfrage'] else 'keine Aktion')}"
                          f"{' + Rueckfrage' if r['beob']['rueckfrage'] and r['beob']['aktionen'] else ''} - \"{r['beob']['sagen'][:90]}\""
                          + (f" (Suche: {', '.join(repr(x) for x in r['beob']['suche'][:3])})" if r["beob"].get("suche") else ""))
        zeilen.append("")
    zeilen += ["## Bekannte Luecken (nicht als Fehler gezaehlt)", ""]
    if not luecken:
        zeilen.append("Keine im Lauf.")
    for name, ms in luecken.items():
        zeilen.append(f"### {name}")
        for mname, rs in sorted(ms.items(), key=lambda kv: -len(kv[1])):
            zeilen.append(f"- {mname}: {len(rs)}x, z. B. `{rs[0]['satz']}`")
        zeilen.append("")
    ki = [r for r in res if r["ergebnis"] == "ki"]
    zeilen += ["## An die KI (Schnellweg nahm sie nicht) - Beispiele je Funktion", ""]
    je = {}
    for r in ki:
        je.setdefault(r["funktion"], []).append(r["satz"])
    for k, xs in je.items():
        zeilen.append(f"- {k} ({len(xs)}): " + ", ".join(f"`{x}`" for x in list(dict.fromkeys(xs))[:5]))
    md = "\n".join(zeilen) + "\n"
    os.makedirs(ordner, exist_ok=True)
    with open(os.path.join(ordner, "bericht.md"), "w", encoding="utf-8") as f:
        f.write(md)
    with open(os.path.join(ordner, "bericht.json"), "w", encoding="utf-8") as f:
        json.dump({"modus": modus, "dauer_s": round(dauer, 1), "summe": summe, "funktionen": funktionen,
                   "muster": {k: {"anzahl": v["anzahl"], "neu": v["neu"], "funktionen": sorted(v["funktionen"]),
                                  "beispiele": [r["satz"] for r in v["beispiele"]]} for k, v in muster.items()},
                   "saetze": res}, f, ensure_ascii=False, indent=1)
    return md, summe


# --- Hauptteil ---------------------------------------------------------------------------------------------------------------
def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'alt-%'").fetchall()]
        dids = [r[0] for r in c.execute("SELECT id FROM raum_device WHERE uid LIKE 'alt-%'").fetchall()]
    with connect() as c, c:
        for did in dids:
            c.execute("DELETE FROM echo_timer WHERE raum_device_id=?", (did,))
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "user_ha"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'alt-%'")


def main():
    global BASE_HOSTS
    ap = argparse.ArgumentParser(description="Alltagstester Raumgeraete (Bugs-DB 3345)")
    ap.add_argument("--schnell", action="store_true", help="Teilmenge fuer jeden Push (Standard)")
    ap.add_argument("--voll", action="store_true", help="alle Saetze in allen Kontexten (nachts)")
    ap.add_argument("--fall", default=os.environ.get("ALLTAG_FALL", ""), help="nur diese Fall-IDs (Komma)")
    ap.add_argument("--max-saetze", type=int, default=int(os.environ.get("ALLTAG_MAX_SAETZE") or 0), help="hoechstens N Saetze je Fall und Kontext")
    ap.add_argument("--bericht", default=os.environ.get("ALLTAG_BERICHT", ""), help="Ordner fuer bericht.md/bericht.json")
    ap.add_argument("--basis-schreiben", action="store_true", default=os.environ.get("ALLTAG_BASIS") == "1",
                    help="tests/alltag/bekannt.json aus diesem Lauf neu schreiben (auch ALLTAG_BASIS=1)")
    a = ap.parse_args()
    voll = a.voll or (os.environ.get("ALLTAG_MODUS") == "voll" and not a.schnell)
    modus = "voll" if voll else "schnell"
    nur = {x.strip() for x in a.fall.split(",") if x.strip()} or None
    ordner = a.bericht or tempfile.mkdtemp(prefix=f"saga-alltag-{modus}-")
    faelle = katalog_laden()
    liste = einheiten(faelle, not voll, nur, a.max_saetze or None)
    print(f"Alltagstester: {len(faelle)} Faelle, {sum(len(u['runden']) for u in liste)} Saetze in {len(liste)} Durchlaeufen ({modus})", flush=True)
    from saga import i18n
    i18n.set_lang("de")
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    snap_hosts = auth.settings(fresh=True).get("allowed_hosts") or ""
    snap_priv = auth.settings(fresh=True).get("allow_private_hosts")
    BASE_HOSTS = ", ".join(h for h in (x.strip() for x in snap_hosts.split(",")) if h and not h.startswith("127.0.0.1:")
                           and h != "127.0.0.1" and h != "localhost")
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""                         # leer = gespeicherten Schluessel behalten (die Reihe ruft nie ein Modell)
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    auth.save_setting("allow_private_hosts", False)
    auth.create_user(U, PW, "Alltag Anna")
    lauf = Lauf()
    rc = 1
    t0 = time.monotonic()
    try:
        _einhaengen(lauf)                   # vor der Einrichtung: erst dann kennt raum_ki die eigenen Lautsprecher (raum_ha)
        lauf.einrichten()
        res = asyncio.run(ablauf(lauf, liste))
        dauer = time.monotonic() - t0
        bekannt = bekannt_laden()
        md, summe = bericht(res, modus, dauer, bekannt, ordner)
        print("\n" + md, flush=True)
        neu_falsch = [r for r in res if r["ergebnis"] == "falsch" and ist_neu(r, bekannt)]
        fehler = [r for r in res if r["ergebnis"] == "fehler"]
        behoben = [r for r in res if r["ergebnis"] in ("treffer", "ki") and schluessel(r) in bekannt]
        je_fall = {}
        for r in res:
            je_fall.setdefault(r["fall"], []).append(r)
        for fid, rs in je_fall.items():
            n = {k: sum(1 for r in rs if r["ergebnis"] == k) for k in ("treffer", "falsch", "ki", "luecke", "fehler")}
            nf = [r for r in rs if r in neu_falsch or r in fehler]
            zeile = f"{fid}: treffer {n['treffer']}, falsch {n['falsch']} (neu {len(nf)}), an KI {n['ki']}, luecke {n['luecke']}, fehler {n['fehler']}"
            print(("FAIL " if nf else "OK   ") + zeile + (f" -> z. B. '{nf[0]['satz']}': {nf[0]['muster']}" if nf else ""), flush=True)
            for r in nf:
                if r in neu_falsch and schluessel(r) in bekannt:
                    print(f"     '{r['satz']}' war bekannt mit '{bekannt[schluessel(r)]}', jetzt '{r['muster']}'", flush=True)
        if behoben:
            print(f"Hinweis: {len(behoben)} bekannte Fehlgriffe gehen jetzt (aus tests/alltag/bekannt.json streichen, --basis-schreiben im vollen Lauf):",
                  ", ".join(f"'{r['satz']}'" for r in behoben[:5]), flush=True)
        if a.basis_schreiben:
            if not voll or nur or a.max_saetze:
                print("--basis-schreiben nur im vollen Lauf ohne --fall/--max-saetze - nichts geschrieben", flush=True)
            else:
                eintraege = {schluessel(r): r["muster"] for r in res if r["ergebnis"] == "falsch"}
                with open(BEKANNT, "w", encoding="utf-8") as f:
                    json.dump({"stand": time.strftime("%Y-%m-%d"), "hinweis": "Bekannte Fehlgriffe des Schnellwegs (Bugs-DB 3345). Neu "
                               "erzeugen: python tests/alltag_raum.py --voll --basis-schreiben. Behobene Eintraege fallen dabei weg.",
                               "eintraege": dict(sorted(eintraege.items()))}, f, ensure_ascii=False, indent=1)
                    f.write("\n")
                print(f"bekannt.json geschrieben ({len(eintraege)} Eintraege)", flush=True)
        print(f"Bericht: {ordner}/bericht.md", flush=True)
        print(f"Serverfehler: {len(fehler)}", flush=True)
        gut = not neu_falsch and not fehler
        bew = summe["treffer"] + summe["falsch"]
        print(f"\nALLTAG-RAUM {modus} {len(je_fall) - len({r['fall'] for r in neu_falsch + fehler})}/{len(je_fall)} Faelle, "
              f"{summe['saetze']} Saetze, Quote {summe['treffer']}/{bew} (nur Schnellweg), Abdeckung "
              f"{(100 * bew / summe['saetze']) if summe['saetze'] else 0:.0f} %, {summe['ki']} an KI (nicht bewertet), "
              f"{summe['luecke']} Luecke", "- ALLES GRUEN" if gut else "- FEHLER", flush=True)
        rc = 0 if gut else 1
    finally:
        cleanup()
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))
        auth.save_setting("allowed_hosts", snap_hosts)
        auth.save_setting("allow_private_hosts", bool(snap_priv))
    return rc


if __name__ == "__main__":
    socket.setdefaulttimeout(60)
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        print("\nALLTAG-RAUM - FEHLER (Abbruch)", flush=True)
        sys.exit(1)
