"""Echo-Dots am EchoMuse-Controller (Bugs-DB 3254 E1, 3255 E2, 3256 E3, 3257 E4, 3258 E5) gegen die Attrappe
tests/fakeechomuse.py (startet diese Reihe im Prozess, Loopback) - dazu Diktat-Attrappe (tests/fakewhisper.py, Modell
fake-text) und eine kleine ElevenLabs-Attrappe (SAGA_ELEVENLABS_URL=http://127.0.0.1:18299, innen.sh setzt es).

Prueft:
- E1 Einrichtung (im Prozess): Passwort nur verschluesselt (enc:), nie im Log; http zu oeffentlicher Adresse abgelehnt;
  neue Adresse ohne neues Passwort loescht es; falsches Passwort -> anmeldung; Test zaehlt Geraete; Konto readonly -> rolle.
- E2 Verwaltung (HTTP, Sitzung + X-Saga): wartende Dots nur fuer darf_koppeln; Freigeben (approve beim Controller, Label),
  Uebernehmen eines schon freigegebenen Dots ohne approve, doppelt 409, fremd 404, ungueltige ID 400; Umbenennen schreibt das
  Label (duplicate_label 409); Einstellungen mit vollem Abschnitt (kein would_drop_keys, andere Werte bleiben), Pruefung der
  Werte, Sendspin ohne Faehigkeit 409; Kopplung nur nach Bitte; Entfernen loescht beim Controller und in Saga.
- E3 Sprache: Saga verbindet sich (Hello "Saga", Abo mit API_AUDIO), Runde mit Ereignisfolge RUN_START .. RUN_END, Text aus dem
  Diktat, Antwort aus dem Schnellweg; kein Text -> ERROR stt-no-text-recognized; Abbruch (start=False) -> keine Antwort-Adresse;
  gesperrter Dot -> Fehlerton ohne Aufruf des Diktats; Trennung durch den Controller -> Saga verbindet sich neu.
- E4 Antwort-Ton: Einmal-Adresse (zweiter Abruf 404, unbekannt 404), WAV 48 kHz mono 16 Bit mit Platzhalter-Laengen,
  Inhalt = ElevenLabs pcm_24000 verdoppelt; ohne Schluessel Fehlerton.
- E5 Timer: "Stell einen Timer auf 3 Sekunden" -> STARTED beim Dot, nach Ablauf FINISHED; hoechstens drei; nach Trennung
  Neuanmeldung mit Restzeit; Entfernen loescht die Timer.
- Nachtrag: interne Controller-Adresse nur mit der eigenen Liste echo_hosts (allowed_hosts/allow_private_hosts reichen nicht,
  auch Sprachports; Uebergang uebernahme in beiden Faellen, einmalig); Benutzer-Verbindungen (HA, Music Assistant, Kalender,
  netguard allgemein, auch ueber Namen, IPv4-in-IPv6, Weiterleitung) zum Controller gesperrt, anderer Port derselben IP frei; "Timer stopp" ohne KI (Schnellweg, nur Echo) und Bremse je Echo wie beim Display (eigener Dot D3).
- Piper (3261, im Prozess, Attrappe statt Piper): Rueckfall ElevenLabs -> Piper -> Fehlerton, WAV 48 kHz mono, Lastgrenze,
  Zeitgrenze, Schalter aus -> unveraendert (Fehlerton, Piper nie aufgerufen); Download/Admin: tests/piper.py.
- Konto loeschen loest die Zuordnung (Dot bleibt beim Controller freigegeben, steht wieder als nicht zugeordnet).
- Log ohne Passwort, ohne Diktat-Text und ohne Schluessel.
Aufruf (Testumgebung): tools/testumgebung/umgebung.sh lauf server <slot> echo.py
Wegwerf-Konten ec-*; raeumt auf, stellt die Einstellungen ai, ai_stt, raum und echo wieder her."""
import asyncio
import contextlib
import http.server
import io
import json
import os
import socket
import socketserver
import struct
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fakeechomuse as F  # noqa: E402
import ki as K  # noqa: E402

import auth  # noqa: E402
import httpx  # noqa: E402
from db import connect  # noqa: E402
from saga import echo, echo_geraete, echo_proto as P, echo_ton, raum, raum_stimme, server_piper  # noqa: E402,F401

A, B, N = "ec-anna", "ec-bert", "ec-nils"
ADM = "ec-admin"                                            # Admin-Bereich (Formular Echo-Dots)
USERS = (A, B, N, ADM)
GROUP = "ec-raum"
W = int(os.environ.get("HK_FAKEWHISPER_PORT", "18296"))
WURL = f"http://127.0.0.1:{W}"
EL_PORT = 18299
AN_PORT = 18298                                             # Anthropic-Attrappe (SAGA_RAUM_KI_TEST_URL, innen.sh)
AN_KEY = "sk-ant-echo-3258"
FPORT, FESP = F.PORT, F.ESP
FURL = f"http://127.0.0.1:{FPORT}"
PW = F.PASSWORT
XI = "xi-ECHO-KANARIE-3257"
SATZ_KANARIE = "Kanarie-Echo-Text-3256"
D1, D2, D3 = "G0TESTA000000001", "G0TESTB000000002", "G0TESTC000000003"
STT0 = {"enabled": True, "url": WURL, "model": "fake-text", "api_key": "", "language": "", "cloud": False, "timeout": 5,
        "formats": ["ogg", "wav"], "pinned": ["127.0.0.1"], "note": ""}
res = K.res
PCM_EL = bytes((i * 13) % 256 for i in range(9600))       # 0,2 s bei 24 kHz


def ok(n, c, info=""):
    K.ok(n if c else f"{n} -- {str(info)[:900]}", c)


def pg(sql, args=()):
    with connect() as c:
        return c.execute(sql, args).fetchall()


# --- ElevenLabs-Attrappe ---------------------------------------------------------------------------------------------------
el_calls, el_lock = [], threading.Lock()


class EL(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        u = urlsplit(self.path)
        with el_lock:
            el_calls.append({"path": u.path, "q": parse_qs(u.query), "key": self.headers.get("xi-api-key"), "body": body})
        self.send_response(200)
        self.send_header("Content-Type", "audio/pcm")
        self.end_headers()
        for i in range(0, len(PCM_EL), 1001):                  # ungerade Stuecke: das uebrige Byte muss mitwandern
            self.wfile.write(PCM_EL[i:i + 1001])
            self.wfile.flush()


class Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


# --- Hilfen ------------------------------------------------------------------------------------------------------------------
def fake(pfad, body=None, timeout=60):
    if body is None and pfad.endswith("zustand"):
        return httpx.get(FURL + pfad, timeout=timeout, trust_env=False).json()
    return httpx.post(FURL + pfad, json=body or {}, timeout=timeout, trust_env=False).json()


def whisper(pfad, body=None):
    if body is None:
        return httpx.get(WURL + pfad, timeout=10, trust_env=False).json()
    return httpx.post(WURL + pfad, json=body, timeout=10, trust_env=False).json()


def api(m, pfad, uid, body=None):
    return K.req(m, pfad, K.ck(uid) if uid else None, body)


def warte(fn, frist=20.0, schritt=0.25):
    ende = time.monotonic() + frist
    while time.monotonic() < ende:
        try:
            v = fn()
        except Exception:  # noqa: BLE001
            v = None
        if v:
            return v
        time.sleep(schritt)
    return None


def liste(uid):
    s, d = api("GET", "/api/settings/echo", uid)
    return d if s == 200 else {"_status": s, "_d": d}


def fdev(did):
    return fake("/_fake/zustand")["roh"].get(did) or {}


def log_text():
    lg = os.environ.get("SAGA_SERVER_LOG")
    if not lg or not os.path.exists(lg):
        return None
    with open(lg, encoding="utf-8", errors="replace") as f:
        return f.read()


def verbunden(did):
    s = fake("/_fake/zustand")["satelliten"].get(did) or {}
    return s.get("verbunden") and s.get("abonniert") and s.get("hello")


def users():
    with connect() as c, c:
        auth.ensure_group(c, GROUP)
    for u in USERS:
        auth.create_user(u, K.PW, u, is_admin=u == ADM)
        if u not in (N, ADM):
            auth.set_user_groups(auth.get_user(u)["id"], [GROUP])
    with connect() as c, c:              # Konto-Sprache "automatisch", Weboberflaeche zuletzt deutsch (core.remember_ui_lang)
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, 'lang_seen', 'de') ON CONFLICT (uid, k) DO UPDATE SET v='de'", (A,))
    auth.settings(fresh=True)


def cleanup():
    from saga.userdata import delete_user_data
    for u in USERS:
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)
    with connect() as c, c:
        c.execute("DELETE FROM raum_device WHERE uid LIKE 'ec-%'")
        c.execute("DELETE FROM echo_geraet WHERE uid LIKE 'ec-%'")
        c.execute("DELETE FROM echo_timer WHERE uid LIKE 'ec-%'")
        c.execute("DELETE FROM user_kv WHERE uid LIKE 'ec-%'")
        c.execute("DELETE FROM user_ha WHERE uid LIKE 'ec-%'")
        c.execute("DELETE FROM groups WHERE name=?", (GROUP,))


def ev_typen(r):
    return [e["typ"] for e in r.get("events") or [] if e["typ"] != "response"]


def ev(r, typ):
    return next((e["data"] for e in r.get("events") or [] if e["typ"] == typ), None)


def holen(url):
    try:
        r = httpx.get(url, timeout=20, trust_env=False)
        return r.status_code, r.content
    except httpx.HTTPError as ex:
        return 0, type(ex).__name__.encode()


# --- Freigabe interner Adressen: eigene Liste echo_hosts (Nachtrag 3254) ----------------------------------------------------
HOSTS = f"127.0.0.1:{FPORT}, localhost:{FPORT}"            # Freigabe fuer die Reihe (Adresse + Name des Controllers)


def hosts(h, priv=False):
    """Freigaben der BENUTZER-Verbindungen (allowed_hosts, allow_private_hosts) - geben den Controller nicht frei."""
    auth.save_setting("allowed_hosts", h)
    auth.save_setting("allow_private_hosts", priv)


def ehosts(h):
    """Eigene Freigabe-Liste des Controllers (echo_hosts)."""
    auth.save_setting(echo.FREIGABE, h)


def fehler_von(fn, *a):
    try:
        fn(*a)
    except echo.EchoFehler as ex:
        return ex
    return None


def part_freigabe():
    from saga import echo_sprache, i18n
    i18n.set_lang("de")
    hosts("", False)
    ehosts("")
    ex = fehler_von(echo.admin_speichern, FURL, "saga", PW)
    ok(f"interne Adresse ohne Freigabe: Speichern abgelehnt (intern, {ex and ex.grund})", ex is not None and ex.grund == "intern", ex)
    m = echo.meldung(ex) if ex else ""
    ok(f"Meldung nennt die eigene Liste und host:port ({m})", "Freigegebene Controller-Adressen" in m and f"127.0.0.1:{FPORT}" in m
       and "Freigegebene interne Hosts" not in m, m)
    ok("nichts gespeichert", not (auth.settings(fresh=True).get("echo") or {}).get("url"))
    # allowed_hosts / allow_private_hosts allein geben den Controller NICHT frei
    for h, priv in ((f"127.0.0.1:{FPORT}", False), ("127.0.0.1", False), ("", True), (f"127.0.0.1:{FPORT}", True)):
        hosts(h, priv)
        ex = fehler_von(echo.admin_speichern, FURL, "saga", PW)
        ok(f"nur allowed_hosts='{h}' allow_private_hosts={priv}: Controller gesperrt ({ex and ex.grund})", ex is not None and ex.grund == "intern", ex)
    hosts("", False)
    for h in ("127.0.0.1", f"127.0.0.1:{FPORT}"):
        ehosts(h)
        ex = fehler_von(echo.admin_speichern, FURL, "saga", PW)
        ok(f"echo_hosts '{h}': Speichern geht ({ex and ex.grund})", ex is None, ex)
        ex = fehler_von(echo.admin_testen)
        ok(f"echo_hosts '{h}': Test geht ({ex and ex.grund})", ex is None, ex)
    ehosts(f"127.0.0.1:{FPORT + 1}")
    ex = fehler_von(echo.admin_speichern, FURL, "saga", PW)
    ok(f"echo_hosts fuer einen anderen Port reicht nicht ({ex and ex.grund})", ex is not None and ex.grund == "intern", ex)
    # Formular-Weg: neue Liste und Adresse zusammen (nichts halb gespeichert)
    ehosts("")
    ex = fehler_von(echo.admin_speichern, FURL, "saga", PW, False, "", "gut.lan, böse/pfad")
    ok(f"ungueltiger Eintrag in der Liste -> freigaben, nichts gespeichert ({ex and ex.grund})", ex is not None and ex.grund == "freigaben"
       and auth.settings(fresh=True).get(echo.FREIGABE) == "", ex)
    ex = fehler_von(echo.admin_speichern, FURL, "saga", PW, False, "", f"nas.lan, 127.0.0.1:{FPORT + 1}")
    ok(f"Liste ohne die Adresse -> intern, Liste nicht gespeichert ({ex and ex.grund})", ex is not None and ex.grund == "intern"
       and auth.settings(fresh=True).get(echo.FREIGABE) == "", ex)
    ex = fehler_von(echo.admin_speichern, FURL, "saga", PW, False, "", f" NAS.lan,127.0.0.1:{FPORT}  [::1]:{FPORT}")
    ok(f"Liste mit der Adresse: gespeichert, normalisiert ({ex and ex.grund}, {auth.settings(fresh=True).get(echo.FREIGABE)})", ex is None
       and auth.settings(fresh=True).get(echo.FREIGABE) == f"nas.lan, 127.0.0.1:{FPORT}, [::1]:{FPORT}", ex)
    # Freigabe entzogen (echo_hosts leer), allow_private_hosts an: Test, jede Verbindung, Ereignisse und Sprachports gesperrt
    ehosts("")
    hosts(f"127.0.0.1:{FPORT}", True)
    ex = fehler_von(echo.admin_testen)
    ok(f"entzogen: Test -> intern ({ex and ex.grund})", ex is not None and ex.grund == "intern", ex)
    echo.abmelden()
    ex = fehler_von(echo.anfrage, "GET", "/api/devices")
    ok(f"entzogen: Verbindung (netguard) -> netz_gesperrt ({ex and ex.grund})", ex is not None and ex.grund == "netz_gesperrt", ex)
    m = echo.meldung(ex) if ex else ""
    ok(f"Meldung beim Verbinden nennt die eigene Liste ({m})", "Freigegebene Controller-Adressen" in m, m)
    ok("entzogen: frei() false", echo.frei() is False)
    ok(f"entzogen: ESPHome-Port gesperrt ({echo_sprache._ziel_ip(echo.cfg())})", echo_sprache._ziel_ip(echo.cfg()) == (None, "nicht_frei"))
    hosts("", False)
    ehosts(f"127.0.0.1:{FPORT}")
    ok(f"host:port der Adresse in echo_hosts gibt auch die ESPHome-Ports frei ({echo_sprache._ziel_ip(echo.cfg())})",
       echo_sprache._ziel_ip(echo.cfg()) == ("127.0.0.1", "") and echo.frei())
    part_uebernahme()
    hosts("", False)
    ehosts(HOSTS)
    echo.reset()


def _netz():
    st = auth.settings(fresh=True)
    return st.get("allowed_hosts"), st.get(echo.FREIGABE), st.get(echo.MERKER), bool(st.get("allow_private_hosts"))


def part_uebernahme():
    """Uebergang auf echo_hosts: (A) Server, auf dem die erste Uebernahme lief (host:port in allowed_hosts), (B) Sprung von
    davor (Freigabe ueber allow_private_hosts bzw. nackten Host), Idempotenz, nichts anderes angefasst, ohne Controller nichts."""
    hp = f"127.0.0.1:{FPORT}"
    echo.admin_speichern(FURL, "saga", PW)                  # echo_hosts steht noch (part_freigabe): Adresse speichern
    # (A) wie Produktion nach der ersten Uebernahme: Eintrag in allowed_hosts, Merker alt gesetzt, echo_hosts leer
    hosts(f"nas.test, {hp}1, {hp.upper()}, 127.0.0.1", False)
    ehosts("")
    auth.save_setting(echo.MERKER_ALT, True)
    auth.save_setting(echo.MERKER, False)
    ok("(A) vorher: Controller ueber allowed_hosts nicht frei", echo.frei() is False)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r = echo.uebernahme()
    ok(f"(A) Logzeile 'echo: Uebernahme Controller-Freigabe' (suchbar, nennt beide Listen) ({buf.getvalue()[:300]})",
       "echo: Uebernahme Controller-Freigabe" in buf.getvalue() and "echo_hosts" in buf.getvalue() and "allowed_hosts" in buf.getvalue())
    ah, eh, mk, priv = _netz()
    ok(f"(A) host:port nach echo_hosts, genau dieser Eintrag aus allowed_hosts weg, Rest bleibt ({r}; {ah!r}; {eh!r})",
       r == {"echo_hosts": hp, "allowed_hosts": hp} and eh == hp and ah == f"nas.test, {hp}1, 127.0.0.1" and mk is True, (r, ah, eh))
    ok("(A) danach frei, Test geht", echo.frei() and fehler_von(echo.admin_testen) is None)
    hosts(f"nas.test, {hp}", False)
    ehosts("")
    r = echo.uebernahme()
    ah, eh, mk, priv = _netz()
    ok(f"(A) zweiter Lauf: nichts mehr ({r}; {ah!r}; {eh!r})", r is None and ah == f"nas.test, {hp}" and eh == "", (r, ah, eh))
    # (B) Sprung von vor der ersten Uebernahme: Freigabe nur ueber allow_private_hosts - bleibt an, echo_hosts bekommt host:port
    hosts("nas.test", True)
    ehosts("andere.lan")
    auth.save_setting(echo.MERKER_ALT, False)
    auth.save_setting(echo.MERKER, False)
    r = echo.uebernahme()
    ah, eh, mk, priv = _netz()
    ok(f"(B) allow_private_hosts: host:port angehaengt, allowed_hosts/allow_private_hosts unveraendert ({r}; {ah!r}; {eh!r})",
       r == {"echo_hosts": hp, "allowed_hosts": None} and eh == f"andere.lan, {hp}" and ah == "nas.test" and priv is True and mk is True
       and auth.settings(fresh=True).get(echo.MERKER_ALT) is True, (r, ah, eh))
    # (B2) nackter Host in allowed_hosts (Benutzer brauchen ihn evtl. fuer HA auf demselben Host): bleibt
    hosts("127.0.0.1", False)
    ehosts("")
    auth.save_setting(echo.MERKER, False)
    r = echo.uebernahme()
    ah, eh, mk, priv = _netz()
    ok(f"(B2) nackter Host bleibt in allowed_hosts, host:port nach echo_hosts ({r}; {ah!r}; {eh!r})",
       r == {"echo_hosts": hp, "allowed_hosts": None} and ah == "127.0.0.1" and eh == hp, (r, ah, eh))
    # (C) schon in echo_hosts: kein Doppel, Merker gesetzt
    hosts("", False)
    ehosts("127.0.0.1")
    auth.save_setting(echo.MERKER, False)
    r = echo.uebernahme()
    ah, eh, mk, priv = _netz()
    ok(f"(C) schon freigegeben: nichts eingetragen, keine Logzeile noetig ({r}; {eh!r})",
       r == {"echo_hosts": None, "allowed_hosts": None} and eh == "127.0.0.1" and mk is True, (r, eh))
    # (D) ohne Controller: nichts, Merker gesetzt
    auth.save_setting("echo", dict(auth.DEFAULTS["echo"]), clear=("passwort",))
    hosts(f"nas.test, {hp}", False)
    ehosts("")
    auth.save_setting(echo.MERKER, False)
    r = echo.uebernahme()
    ah, eh, mk, priv = _netz()
    ok(f"(D) ohne Einrichtung: nichts angefasst, Merker gesetzt ({r}; {ah!r}; {eh!r})",
       r == {"echo_hosts": None, "allowed_hosts": None} and ah == f"nas.test, {hp}" and eh == "" and mk is True, (r, ah, eh))


def _redirect_server(ziel):
    class R(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", ziel)
            self.send_header("Content-Length", "0")
            self.end_headers()
    srv = Srv(("127.0.0.1", 0), R)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def part_sperre(did1):
    """Benutzer-Verbindungen (HA, Music Assistant, Kalender, netguard allgemein) auf die Controller-Adresse: abgelehnt, auch
    mit allow_private_hosts und mit host:port in allowed_hosts; ueber DNS-Namen, IPv4-in-IPv6, Weiterleitung. Ein anderer
    Port auf derselben IP (HA-Attrappe!) bleibt erlaubt."""
    from saga import netguard
    esp = (pg("SELECT esphome_port FROM echo_geraet WHERE raum_device_id=?", (did1,)) or [[None]])[0][0]
    ok(f"Sprachport von D1 bekannt ({esp})", isinstance(esp, int) and esp > 0, esp)
    hosts(f"127.0.0.1:{FPORT}, 127.0.0.1:{esp}, localhost", True)
    time.sleep(K.WAIT)
    reserviert_txt = "für einen Dienst von Saga reserviert"
    for url in (FURL, f"http://localhost:{FPORT}", f"http://127.0.0.1:{esp}"):
        s, x = api("PUT", "/api/settings/ha", A, {"url": url, "token": "eyJ" + "a" * 60})
        ok(f"HA-Anbindung auf {url}: 403 ha_reserviert, Meldung ohne Adresse ({s}, {x})", s == 403 and x.get("code") == "ha_reserviert"
           and reserviert_txt in (x.get("error") or "") and "127.0.0.1" not in (x.get("error") or ""), x)
    s, x = api("PUT", "/api/settings/ha", A, {"url": f"http://[::ffff:127.0.0.1]:{FPORT}", "token": "eyJ" + "a" * 60})
    ok(f"HA-Anbindung als IPv4-in-IPv6: abgelehnt ({s}, {x.get('code')})", s in (400, 403) and x.get("code") in ("ha_url", "ha_reserviert"), x)
    s, x = api("PUT", "/api/settings/ha", A, {"ma_url": f"http://localhost:{esp}"})
    ok(f"Music-Assistant-Adresse auf einen Sprachport: abgelehnt ({s}, {x.get('code')})", s == 403 and x.get("code") == "ha_reserviert", x)
    s, x = api("PUT", "/api/settings/ha", A, {"url": f"http://127.0.0.1:{FPORT + 7}", "token": "eyJ" + "a" * 60})
    ok(f"anderer Port auf derselben IP (allow_private_hosts): erlaubt ({s}, {x.get('code')})", s == 200, x)
    api("DELETE", "/api/settings/ha", A)
    for url in (FURL + "/", f"http://localhost:{FPORT}/", f"http://[::ffff:127.0.0.1]:{FPORT}/"):
        s, x = api("POST", "/api/settings/calendars/test", A, {"base_url": url, "username": "ec", "password": "x"})
        ok(f"Kalender auf {url}: abgelehnt, klare Meldung ({s}, {x})", s == 400 and reserviert_txt in str(x.get("error") or x), x)
    # netguard direkt (alle Benutzer-Wege laufen dort durch): Sperre vor ip_ok, auch bei ip_ok = immer ja
    def blockiert(url, **kw):
        try:
            with netguard.guarded_client(lambda *a: True, timeout=5, **kw) as cl:
                cl.get(url)
        except httpx.ConnectError as ex:
            return isinstance(ex.__cause__, netguard.Reserviert)
        return False
    ok("netguard: Controller-API gesperrt (ip_ok egal)", blockiert(FURL + "/api/devices"))
    ok("netguard: Sprachport gesperrt", blockiert(f"http://127.0.0.1:{esp}/"))
    ok("netguard: IPv4-in-IPv6-Schreibweise gesperrt", blockiert(f"http://[::ffff:127.0.0.1]:{FPORT}/"))
    ok("netguard: Name localhost gesperrt", blockiert(f"http://localhost:{FPORT}/"))
    srv = _redirect_server(FURL + "/api/devices")
    try:
        ok("netguard: Weiterleitung auf den Controller gesperrt", blockiert(f"http://127.0.0.1:{srv.server_address[1]}/", follow_redirects=True))
    finally:
        srv.shutdown()
    try:
        with netguard.guarded_client(lambda *a: True, timeout=5, reserviert_ok=True) as cl:
            st = cl.get(FURL + "/api/devices").status_code
    except httpx.HTTPError as ex:
        st = type(ex).__name__
    ok(f"netguard: nur der Controller-Client (reserviert_ok) kommt hin ({st})", st in (200, 401), st)
    ok("netguard: anderer Port auf derselben IP nicht reserviert", not netguard.reserviert("127.0.0.1", FPORT + 7)
       and netguard.reserviert("127.0.0.1", FPORT) and netguard.reserviert("::ffff:127.0.0.1", esp))
    hosts("", False)


def part_adressen():
    """Sperre erfasst alle Schreibweisen und Adressen eines Hosts (nur Dokumentationsbereiche 192.0.2.0/24, 2001:db8::/32):
    gemapptes v4, v6 in Kurz-/Langform und Grossschreibung, Zonen-Index, Port, Name mit v4 und v6 (Aufloesung per Attrappe),
    DNS-Fehler (letzter Stand bleibt), Name ohne v6 deckt ein v6 nicht ab (bekannte Grenze)."""
    alt = auth.settings(fresh=True).get(echo.FREIGABE) or ""
    alt_aufl = echo._aufloesen
    try:
        t, schlecht = echo.freigaben_text("[2001:DB8::1]:8768, 2001:0db8:0:0:0:0:0:2, [fe80::1%eth0], ::FFFF:192.0.2.5, "
                                          "192.0.2.6:8768, Ctrl.Example, [::ffff:192.0.2.7]:8768, bad host!, 1.2.3.4:x, nas.lan:\u00b2")
        ok(f"freigaben_text: Normalform ({t!r}; {schlecht})",
           t == "[2001:db8::1]:8768, [2001:db8::2], [fe80::1], 192.0.2.5, 192.0.2.6:8768, ctrl.example, 192.0.2.7:8768, bad"
           and schlecht == ["host!", "1.2.3.4:x", "nas.lan:\u00b2"], (t, schlecht))
        ok("admin_frei: gemapptes v6 und v4 sind dieselbe Adresse",
           echo.admin_frei("::ffff:192.0.2.5", 8768, {"192.0.2.5"}) and echo.admin_frei("192.0.2.5", 8768, echo.freigaben("[::ffff:192.0.2.5]")))
        ok("admin_frei: v6 Lang-/Kurzform und Port", echo.admin_frei("2001:0db8::1", 8768, {"[2001:db8::1]:8768"})
           and not echo.admin_frei("2001:db8::1", 8769, {"[2001:db8::1]:8768"}))
        ehosts("[::ffff:192.0.2.5], 2001:0DB8:0:0:0:0:0:1")
        ok("reserviert: Eintrag gemapptes v4 sperrt v4 und gemappte Form, nur auf dem Controller-Port",
           echo.reserviert("192.0.2.5", FPORT) and echo.reserviert("::ffff:192.0.2.5", FPORT) and not echo.reserviert("192.0.2.5", FPORT + 7))
        ok("reserviert: v6 in Langform/Grossschreibung gespeichert sperrt die Kurzform",
           echo.reserviert("2001:db8::1", FPORT) and echo.reserviert("2001:DB8:0::1%eth0", FPORT) and not echo.reserviert("2001:db8::3", FPORT))
        # Name mit v4 und v6 (Attrappe statt DNS)
        echo._dns.update({"ips": {}, "neu": {}, "lauf": set()})
        echo._aufloesen = lambda n: {"192.0.2.9", "2001:db8::9"} if n == "ctrl.example" else {"192.0.2.20"}
        ehosts("ctrl.example:8768")
        echo.reserviert("192.0.2.9", FPORT)                  # loest die Aufloesung im Hintergrund aus
        warte(lambda: echo.reserviert("192.0.2.9", FPORT) or None, 5)
        ok("Name in der Liste: v4 und v6 sind gesperrt", echo.reserviert("192.0.2.9", FPORT) and echo.reserviert("2001:db8::9", FPORT)
           and not echo.reserviert("192.0.2.10", FPORT))
        ok("Admin-Anzeige: Name mit seinen Adressen", ("ctrl.example", ["192.0.2.9", "2001:db8::9"]) in echo.namen_stand(), echo.namen_stand())
        ok("Admin-Anzeige: in admin_ansicht", ("ctrl.example", ["192.0.2.9", "2001:db8::9"]) in echo.admin_ansicht()["namen"])

        def kaputt(n):
            raise OSError("dns weg")
        echo._aufloesen = kaputt
        echo._dns["neu"]["ctrl.example"] = 0.0
        echo.namen_auffrischen(["ctrl.example"])
        ok("DNS weg: letzter Stand bleibt gesperrt, Neuversuch erst spaeter",
           echo.reserviert("2001:db8::9", FPORT) and echo._dns["neu"]["ctrl.example"] > time.monotonic())
        echo._aufloesen = lambda n: {"192.0.2.9"}            # Name loest nur noch v4: die alte v6 faellt nach der Erneuerung weg
        echo.namen_auffrischen(["ctrl.example"])
        ok("Name nur v4: ein anderes v6 des Hosts ist NICHT erfasst (Grenze, im Admin-Hinweis genannt)",
           echo.reserviert("192.0.2.9", FPORT) and not echo.reserviert("2001:db8::7", FPORT))
    finally:
        echo._aufloesen = alt_aufl
        echo._dns.update({"ips": {}, "neu": {}, "lauf": set()})
        ehosts(alt)


def part_entzug(did1):
    """Server: Freigabe entzogen -> Abgleich netz_gesperrt (Meldung mit Ort der Freigabe), Sprachverbindung getrennt; wieder
    freigegeben -> verbunden."""
    ehosts("")
    hosts(HOSTS, True)                                      # Benutzer-Freigaben helfen dem Controller nicht
    time.sleep(K.WAIT)
    d = warte(lambda: (lambda x: x if (x.get("fehler") or {}).get("grund") == "netz_gesperrt" else None)(liste(A)), 15)
    ok(f"Server: Abgleich -> netz_gesperrt, Meldung mit Ort der Freigabe ({d and d.get('fehler')})", d is not None
       and "Freigegebene Controller-Adressen" in (d["fehler"].get("meldung") or ""), liste(A))
    weg = warte(lambda: not verbunden(D1), 20)
    ok("Server: Sprachverbindung nach Entzug getrennt (auch mit allow_private_hosts)", bool(weg), fake("/_fake/zustand")["satelliten"])
    hosts("", False)
    ehosts(HOSTS)
    time.sleep(K.WAIT)
    liste(A)
    v = warte(lambda: verbunden(D1), 30)
    ok("Server: wieder freigegeben -> Sprachverbindung steht wieder", bool(v), fake("/_fake/zustand")["satelliten"])


# --- E1 Einrichtung ----------------------------------------------------------------------------------------------------------
def part_einrichtung():
    d = liste(A)
    ok(f"ohne Einrichtung: eingerichtet false, keine Geraete ({d})", d.get("eingerichtet") is False and d.get("geraete") == [], d)
    try:
        echo.admin_speichern("http://8.8.8.8:8768", "saga", PW)
        ok("http zu oeffentlicher Adresse abgelehnt", False, "gespeichert")
    except echo.EchoFehler as ex:
        ok(f"http zu oeffentlicher Adresse abgelehnt ({ex.grund})", ex.grund == "http_oeffentlich")
    try:
        echo.admin_speichern(FURL, "saga", PW, ton_basis="http://127.0.0.1:1")
        ok("Ton-Adresse nur https", False, "gespeichert")
    except echo.EchoFehler as ex:
        ok(f"Ton-Adresse nur https ({ex.grund})", ex.grund == "ton_basis")
    echo.admin_speichern(FURL, "saga", PW)
    roh = json.loads(pg("SELECT v FROM setting WHERE k='echo'")[0][0])
    ok("Passwort verschluesselt gespeichert (enc:), pinned 127.0.0.1",
       str(roh.get("passwort", "")).startswith("enc:") and PW not in json.dumps(roh) and roh.get("pinned") == ["127.0.0.1"], roh.get("pinned"))
    r = echo.admin_testen()
    ok(f"Test: verbunden, 0 Geraete, rolle admin ({r})", r["ok"] and r["anzahl"] == 0 and r["rolle"] == "admin", r)
    verschoben = echo.admin_speichern(f"http://localhost:{FPORT}", "saga", "")
    ok("neue Adresse ohne neues Passwort -> Passwort geloescht", verschoben is True
       and not (auth.settings(fresh=True).get("echo") or {}).get("passwort"))
    echo.admin_speichern(FURL, "saga", "falsch-" + PW)
    try:
        echo.admin_testen()
        ok("falsches Passwort -> anmeldung", False, "kein Fehler")
    except echo.EchoFehler as ex:
        ok(f"falsches Passwort -> anmeldung ({ex.grund})", ex.grund == "anmeldung")
    echo.admin_speichern(FURL, "leser", PW)
    r = echo.admin_testen()
    ok(f"Konto readonly: Test geht, rolle readonly ({r.get('rolle')})", r["rolle"] == "readonly")
    echo.admin_speichern(FURL, "saga", PW)
    r = echo.admin_testen()
    ok("wieder Konto saga (admin)", r["rolle"] == "admin")


def admin_seite(adm):
    """GET /settings/ai -> (html des Echo-Formulars, ganze Seite)."""
    st, html = adm.go("/settings/ai")
    i = html.find('id="echo"')
    j = html.find("</form>", i)
    return (html[i:j] if i >= 0 else ""), html


def part_admin_formular():
    """Rueckmeldung von Speichern/Test steht im Echo-Formular selbst (nicht nur oben im Seitenkopf)."""
    adm = K.Admin(ADM)
    st, _ = adm.go("/settings/ai/echo", {"action": "test"})
    form, html = admin_seite(adm)
    ok(f"Test im Admin: Meldung steht im Echo-Formular ({st})", 'id="echo-meldung"' in form and "Verbunden" in form, form[:600])
    ok("... und nicht zusaetzlich oben im Seitenkopf", html.count("Verbunden:") == form.count("Verbunden:") == 1, html[:300])
    # (B) Konto ohne Rolle admin: Test verbindet sich, meldet aber deutlich, dass Freigeben usw. nicht gehen
    echo.admin_speichern(FURL, "leser", PW)
    adm.go("/settings/ai/echo", {"action": "test"})
    form, _ = admin_seite(adm)
    ok("Test mit Konto ohne Admin-Rolle: Warnung im Formular, kein gruenes Verbunden",
       'adm-flash warn' in form and "keine Admin-Rechte" in form and "Verbunden:" not in form, form[:800])
    echo.admin_speichern(FURL, "saga", PW)
    # (C) ganze Saetze, Speichern prueft gleich mit, Sprungmarke zum Formular
    adm.go("/settings/ai/echo", {"action": "test"})
    form, html = admin_seite(adm)
    ok("Satz ohne 'Echo(s)': 0 Echos, 0 warten auf Freigabe", "0 Echos beim Controller, davon 0 warten auf Freigabe" in form
       and "Echo(s)" not in html, form[:600])
    ok("Sprungmarke zum Echo-Formular oben auf der Seite", 'href="#echo"' in html)
    adm.go("/settings/ai/echo", {"action": "save", "url": FURL, "konto": "saga", "passwort": "falsch-" + PW, "ton_basis": ""})
    form, _ = admin_seite(adm)
    ok("Speichern mit falschem Passwort: gespeichert, aber Warnung mit Grund (Test gleich mit)",
       'adm-flash warn' in form and "Gespeichert, aber die Verbindung klappt noch nicht" in form and "Passwort stimmt nicht" in form, form[:800])
    adm.go("/settings/ai/echo", {"action": "save", "url": FURL, "konto": "saga", "passwort": PW, "ton_basis": ""})
    form, _ = admin_seite(adm)
    ok("Speichern mit richtigem Passwort: Gespeichert. Verbunden: ...", 'adm-flash ok' in form and "Gespeichert. Verbunden: 0 Echos" in form, form[:800])
    # (D) eigene Freigabe-Liste im Formular: Feld mit Liste; neue interne Adresse ohne Eintrag -> Satz mit genauem Eintrag,
    # Eingaben bleiben stehen (Passwort nie), nichts gespeichert; mit Eintrag im selben Formular -> gespeichert
    ok("Feld 'Freigegebene Controller-Adressen' zeigt die Liste", 'name="echo_hosts"' in form and f"127.0.0.1:{FPORT}" in form
       and "Freigegebene Controller-Adressen" in form, form[:1500])
    neu = f"http://127.0.0.2:{FPORT}"
    adm.go("/settings/ai/echo", {"action": "save", "url": neu, "konto": "saga", "passwort": "", "ton_basis": "", "echo_hosts": HOSTS})
    form, _ = admin_seite(adm)
    ok("neue interne Adresse ohne Eintrag: Fehler im Formular mit genauem Eintrag, Adresse bleibt eingetragen",
       'adm-flash err' in form and f"„127.0.0.2:{FPORT}“" in form and f'value="{neu}"' in form, form[:1500])
    c = echo.cfg()
    ok("... nichts gespeichert (Adresse, Passwort, Liste)", c.get("url") == FURL and c.get("passwort")
       and auth.settings(fresh=True).get(echo.FREIGABE) == HOSTS, (c.get("url"), auth.settings(fresh=True).get(echo.FREIGABE)))
    form, _ = admin_seite(adm)
    ok("Entwurf nur einmal: danach wieder die gespeicherte Adresse", f'value="{FURL}"' in form and f'value="{neu}"' not in form, form[:1200])
    adm.go("/settings/ai/echo", {"action": "save", "url": FURL, "konto": "saga", "passwort": PW, "ton_basis": "",
                                 "echo_hosts": HOSTS + f", 127.0.0.2:{FPORT}"})
    form, _ = admin_seite(adm)
    ok("Liste und Adresse in einem Schritt gespeichert", 'adm-flash ok' in form
       and auth.settings(fresh=True).get(echo.FREIGABE) == HOSTS + f", 127.0.0.2:{FPORT}", form[:800])
    adm.go("/settings/ai/echo", {"action": "save", "url": FURL, "konto": "saga", "passwort": PW, "ton_basis": "", "echo_hosts": HOSTS})
    return adm


# --- E2 Verwaltung -----------------------------------------------------------------------------------------------------------
def part_wartend():
    fake("/_fake/geraet", {"device_id": D1, "connected": True, "sendspin": False})
    fake("/_fake/geraet", {"device_id": D2, "connected": True, "approved": True, "label": "Bad"})
    time.sleep(K.WAIT)                                                    # Server: Einstellung echo (5 s zwischengespeichert)
    d = warte(lambda: (lambda x: x if len(x.get("wartend") or []) == 2 else None)(liste(A)), 15)
    ok(f"A sieht zwei wartende Dots (einer nur nicht zugeordnet) ({d})", d is not None
       and {w["controller_id"]: w["freigegeben"] for w in d["wartend"]} == {D1: False, D2: True}, d)
    ok("Hinweis zur Aufnahme vorhanden", bool(d and d.get("hinweis")), d and d.get("hinweis"))
    dn = liste(N)
    ok(f"N (ohne Gruppe): darf false, keine wartenden ({dn})", dn.get("darf") is False and dn.get("wartend") == [], dn)
    s, _ = api("POST", "/api/settings/echo/freigeben", N, {"controller_id": D1, "raum": "Kueche"})
    ok(f"N darf nicht freigeben ({s})", s == 403)
    s, _ = K.req("POST", "/api/settings/echo/freigeben", None, {"controller_id": D1, "raum": "Kueche"})
    ok(f"ohne Sitzung 401 ({s})", s == 401)
    s, x = api("POST", "/api/settings/echo/freigeben", A, {"controller_id": "../etc", "raum": "Kueche"})
    ok(f"ungueltige ID 400 ({s})", s == 400, x)
    s, x = api("POST", "/api/settings/echo/freigeben", A, {"controller_id": "G0UNBEKANNT00009", "raum": "Kueche"})
    ok(f"unbekannter Dot 404 ({s})", s == 404, x)
    s, x = api("POST", "/api/settings/echo/freigeben", A, {"controller_id": D1, "raum": ""})
    ok(f"ohne Raum und Name 400 ({s})", s == 400, x)
    s, x = api("POST", "/api/settings/echo/freigeben", A, {"controller_id": D1, "raum": "Küche"})
    ok(f"A gibt D1 frei ({s} {x})", s == 200 and isinstance(x.get("id"), int), x)
    did1 = x.get("id")
    fd = fdev(D1)
    ok(f"Controller: D1 freigegeben, Label Küche ({fd.get('approved')}, {fd.get('label')})", fd.get("approved") is True and fd.get("label") == "Küche")
    r = pg("SELECT r.uid, r.art, r.raum, r.einstellungen, e.uid FROM raum_device r JOIN echo_geraet e ON e.raum_device_id=r.id "
           "WHERE r.id=?", (did1,))
    e = r[0][3] if r else {}
    e = e if isinstance(e, dict) else json.loads(e or "{}")
    ok(f"Saga: Raumgeraet art echo von A, Raum, Zuordnung, Spracherkennung an ({r})", r and r[0][0] == A and r[0][1] == "echo"
       and r[0][2] == "Küche" and r[0][4] == A and e.get("whisper_rueckfall") is True and isinstance(e.get("whisper_ziel"), dict), r)
    tok = pg("SELECT prefix FROM raum_device WHERE id=?", (did1,))[0][0]
    ok("kein sgr_-Token fuer den Echo (prefix echo)", tok == "echo", tok)
    s, x = api("POST", "/api/settings/echo/freigeben", B, {"controller_id": D1, "raum": "Flur"})
    ok(f"B: schon zugeordnet 409 ({s} {x.get('code') if isinstance(x, dict) else x})", s == 409, x)
    n_approve = sum(1 for m, p in fake("/_fake/zustand")["anfragen"] if p.endswith("/approve"))
    s, x = api("POST", "/api/settings/echo/freigeben", B, {"controller_id": D2, "raum": "Bad"})
    ok(f"B uebernimmt den schon freigegebenen D2 ({s})", s == 200, x)
    did2 = x.get("id")
    n2 = sum(1 for m, p in fake("/_fake/zustand")["anfragen"] if p.endswith("/approve"))
    ok(f"Uebernehmen ruft approve nicht auf ({n_approve} -> {n2})", n2 == n_approve)
    da, db_ = liste(A), liste(B)
    ok("A sieht nur D1, B nur D2, keine wartenden mehr",
       [g["controller_id"] for g in da["geraete"]] == [D1] and [g["controller_id"] for g in db_["geraete"]] == [D2]
       and da["wartend"] == [] and db_["wartend"] == [], (da, db_))
    lst = K.req("GET", "/api/settings/raum", K.ck(A))[1]
    ok("der Echo steht auch unter Meine Raumdisplays (art echo)",
       any(x.get("id") == did1 and x.get("art") == "echo" for x in lst.get("displays") or []), lst)
    return did1, did2


def part_verwalten(did1, did2):
    s, _ = api("PATCH", f"/api/settings/echo/{did2}", A, {"raum": "Keller"})
    ok(f"fremder Dot: PATCH 404 ({s})", s == 404)
    s, _ = api("DELETE", f"/api/settings/echo/{did2}", A)
    ok(f"fremder Dot: DELETE 404 ({s})", s == 404)
    s, _ = api("GET", f"/api/settings/echo/{did2}/config", A)
    ok(f"fremder Dot: config 404 ({s})", s == 404)
    s, x = api("PATCH", f"/api/settings/echo/{did1}", A, {"raum": "Wohnzimmer"})
    ok(f"Umbenennen: Raum Wohnzimmer ({s} {x})", s == 200 and fdev(D1).get("label") == "Wohnzimmer", (x, fdev(D1).get("label")))
    s, x = api("PATCH", f"/api/settings/echo/{did1}", A, {"raum": "bad"})
    ok(f"Label schon vergeben (Bad, Gross/klein egal) -> 409 ({s} {x})", s == 409 and fdev(D1).get("label") == "Wohnzimmer", x)
    r = pg("SELECT raum FROM raum_device WHERE id=?", (did1,))
    ok("abgelehntes Label aendert Saga nicht", r[0][0] == "Wohnzimmer", r)
    s, x = api("GET", f"/api/settings/echo/{did1}/config", A)
    ok(f"Einstellungen lesen: Lautstaerke 85, Hey Jarvis ({x})", s == 200 and x["werte"].get("lautstaerke") == 85
       and x["werte"].get("wakeword") == "hey_jarvis_v0.1" and x["kann"]["sendspin"] is False, x)
    s, x = api("PUT", f"/api/settings/echo/{did1}/config", A, {"lautstaerke": 40})
    fd = fdev(D1)
    ok(f"Lautstaerke 40 (Zustand, kein Abschnitt) ({s})", s == 200 and fd["config"].get("startupVolume") == 40 and fd["sections"] == [],
       (x, fd.get("config"), fd.get("sections")))
    s, x = api("PUT", f"/api/settings/echo/{did1}/config", A, {"wakeword": "alexa_v0.1"})
    fd = fdev(D1)
    ok(f"Weckwort Alexa: Abschnitt wakeword, Rest des Abschnitts wie vorher ({s})", s == 200 and fd["sections"] == ["wakeword"]
       and fd["config"].get("owwModel") == "alexa_v0.1" and fd["config"].get("owwThreshold") == 0.5
       and fd["config"].get("bargeInEnabled") is True and fd["config"].get("startupVolume") == 40, (x, fd))
    s, x = api("PUT", f"/api/settings/echo/{did1}/config", A, {"ducking": -10})
    fd = fdev(D1)
    ok(f"Ducking -10: zweiter Abschnitt, Weckwort bleibt Alexa ({s})", s == 200 and set(fd["sections"]) == {"wakeword", "playback"}
       and fd["config"].get("duckDb") == -10.0 and fd["config"].get("owwModel") == "alexa_v0.1"
       and fd["config"].get("startupVolume") == 40, (x, fd))
    for name, b in (("Weckwort unbekannt", {"wakeword": "hey_saga"}), ("Weckwort als Liste", {"wakeword": ["alexa_v0.1"]}),
                    ("Lautstaerke 101", {"lautstaerke": 101}),
                    ("Lautstaerke true", {"lautstaerke": True}), ("Empfindlichkeit 0.95", {"empfindlichkeit": 0.95}),
                    ("unbekanntes Feld", {"eq": 1}), ("leer", {})):
        s, x = api("PUT", f"/api/settings/echo/{did1}/config", A, b)
        ok(f"Einstellung {name} -> 400 ({s})", s == 400, x)
    s, x = api("PUT", f"/api/settings/echo/{did1}/config", A, {"sendspin": True})
    ok(f"Sendspin ohne Faehigkeit -> 409 ({s})", s == 409 and x.get("code") == "echo_kann_nicht", x)
    s, x = api("POST", f"/api/settings/echo/{did1}/sendspin/token", A)
    ok(f"Sendspin-Token ohne Faehigkeit -> 409 vom Controller ({s} {x.get('controller_code')})", s == 409
       and x.get("controller_code") == "unsupported" and x.get("token") is None, x)
    s, x = api("POST", f"/api/settings/echo/{did1}/koppeln", A)
    ok(f"Koppeln ohne Bitte des Dots -> 409 no_pair_request ({s})", s == 409 and x.get("controller_code") == "no_pair_request", x)
    fake("/_fake/kopplung", {"device_id": D1})
    s, x = api("POST", f"/api/settings/echo/{did1}/koppeln", A)
    fd = fdev(D1)
    ok(f"Koppeln nach Bitte -> 200, Bitte erledigt ({s} {x})", s == 200 and x.get("ok") is True and not fd.get("pair")
       and fd.get("gekoppelt") is True, (x, fd))


# --- E3/E4 Sprache und Ton -----------------------------------------------------------------------------------------------
ERSTE_RUNDE = [0.0]          # erste Runde von D1: die Bremse je Echo (raum_ki.RATE_N je Minute) zaehlt alle Runden des Dots
def part_sprache(did1, did2):
    v = warte(lambda: verbunden(D1) and verbunden(D2), 25)
    sats = fake("/_fake/zustand")["satelliten"]
    ok(f"Saga hat sich mit beiden Dots verbunden (Hello, Abo API_AUDIO) ({sats})", bool(v), sats)
    d = warte(lambda: (lambda g: g if g and g[0]["sprache"]["zustand"] == "verbunden" else None)(liste(A)["geraete"]), 10)
    ok(f"Status in den Einstellungen: verbunden ({d})", d is not None, liste(A))
    K.req("PUT", "/api/settings/raum/stimme", K.ck(A), {"api_key": XI})
    whisper("/_reset", {})
    whisper("/_text", {"text": "Wie spät ist es?"})
    with el_lock:
        el_calls.clear()
    ERSTE_RUNDE[0] = time.monotonic()
    r = fake("/_fake/runde", {"device_id": D1, "ms": 1200, "ton": True, "warte_s": 25})
    typen = ev_typen(r)
    ok(f"Ereignisfolge RUN_START, STT_START, STT_END, INTENT_START, INTENT_END, TTS_START, TTS_END, RUN_END ({typen})",
       typen == [P.EV_RUN_START, P.EV_STT_START, P.EV_STT_END, P.EV_INTENT_START, P.EV_INTENT_END, P.EV_TTS_START,
                 P.EV_TTS_END, P.EV_RUN_END], r)
    ok(f"VoiceAssistantResponse mit port 0 ({[e for e in r['events'] if e['typ'] == 'response']})",
       any(e["typ"] == "response" and e["data"].get("port") == 0 for e in r["events"]))
    ok("STT_END traegt den erkannten Text", (ev(r, P.EV_STT_END) or {}).get("text") == "Wie spät ist es?", ev(r, P.EV_STT_END))
    sagen = (ev(r, P.EV_TTS_START) or {}).get("text") or ""
    ok(f"Antwort aus dem Schnellweg (Uhrzeit) ({sagen})", ":" in sagen or "Uhr" in sagen, sagen)
    url = r.get("url") or ""
    ok(f"TTS_END: Einmal-Adresse unter /api/echo/v1/ton/ ({url})", url.startswith(os.environ["BASE_URL"] + echo_ton.PFAD)
       and url.endswith(".wav") and len(url.rsplit("/", 1)[1]) >= 20, url)
    t = r.get("ton") or {}
    ok(f"Ton: 200, WAV 48 kHz mono 16 Bit, Laengen als Platzhalter ({ {k: t.get(k) for k in ('status', 'rate', 'kanaele', 'bits', 'kopf_platzhalter', 'pcm')} })",
       t.get("status") == 200 and t.get("rate") == 48000 and t.get("kanaele") == 1 and t.get("bits") == 16
       and t.get("kopf_platzhalter") is True, t)
    with el_lock:
        c = list(el_calls)
    ok(f"ElevenLabs: ein Aufruf, Schluessel des Besitzers, pcm_24000, gesagter Text ({len(c)})", len(c) == 1 and c[0]["key"] == XI
       and c[0]["q"].get("output_format") == ["pcm_24000"] and c[0]["body"].get("text") == sagen, c)
    n_in = len(PCM_EL) // 2
    ok(f"Ton: doppelt so viele Abtastwerte wie ElevenLabs lieferte ({t.get('pcm')} Bytes fuer {n_in} Werte)",
       t.get("pcm") == n_in * 4, t.get("pcm"))
    import base64
    roh = base64.b64decode(t.get("pcm_b64") or "")
    w = struct.unpack(f"<{len(roh) // 2}h", roh)
    q = struct.unpack(f"<{min(n_in, len(roh) // 4)}h", PCM_EL[:min(n_in, len(roh) // 4) * 2])
    ok("Ton: gerade Werte = Werte von ElevenLabs, ungerade = Mittelwerte",
       all(w[2 * i] == q[i] for i in range(len(q) - 1)) and all(w[2 * i + 1] == (q[i] + q[i + 1]) // 2 for i in range(len(q) - 1)))
    st, _ = holen(url)
    ok(f"zweiter Abruf derselben Adresse -> 404 ({st})", st == 404)
    st, _ = holen(os.environ["BASE_URL"] + echo_ton.PFAD + "AAAAAAAAAAAAAAAAAAAAAA.wav")
    ok(f"unbekannte Adresse -> 404 ({st})", st == 404)
    wl = whisper("/_last")
    ok(f"Diktat: WAV, Sprache de ({wl.get('ctype')}, {wl.get('language')}, {wl.get('head')})", wl.get("head") == "52494646"
       and wl.get("language") == "de", wl)
    # kein Text
    whisper("/_text", {"text": ""})
    r = fake("/_fake/runde", {"device_id": D1, "ms": 800, "ton": True, "warte_s": 15})
    typen = ev_typen(r)
    err = ev(r, P.EV_ERROR) or {}
    ok(f"kein Text -> ERROR stt-no-text-recognized, keine Adresse ({typen})", typen[-1:] == [P.EV_ERROR]
       and err.get("code") == "stt-no-text-recognized" and not r.get("url"), r)
    # Abbruch
    whisper("/_text", {"text": "Wie spät ist es?"})
    r = fake("/_fake/runde", {"device_id": D1, "ms": 2000, "ton": True, "abbrechen_nach_ms": 400, "warte_s": 5})
    ok(f"Abbruch (start=False): keine Antwort-Adresse ({ev_typen(r)})", P.EV_TTS_END not in ev_typen(r), r)
    # B ohne ElevenLabs-Schluessel -> Fehlerton
    with el_lock:
        el_calls.clear()
    r = fake("/_fake/runde", {"device_id": D2, "ms": 1000, "ton": True, "warte_s": 25})
    t = r.get("ton") or {}
    ok(f"ohne Schluessel: Fehlerton (48 kHz, {len(echo_ton.FEHLERTON)} Bytes) ohne Aufruf von ElevenLabs ({t.get('pcm')})",
       t.get("status") == 200 and t.get("rate") == 48000 and t.get("pcm") == len(echo_ton.FEHLERTON) and not el_calls, t)
    # gesperrt
    n0 = whisper("/_count")["n"]
    raum.sperren(A, did1)
    r = fake("/_fake/runde", {"device_id": D1, "ms": 800, "ton": True, "warte_s": 20})
    t = r.get("ton") or {}
    ok(f"gesperrter Dot: Fehlerton, Diktat nicht aufgerufen ({whisper('/_count')['n'] - n0})",
       whisper("/_count")["n"] == n0 and t.get("pcm") == len(echo_ton.FEHLERTON), r)
    raum.sperren(A, did1, False)
    # Trennung durch den Controller -> neu verbinden
    fake("/_fake/trennen", {"device_id": D1})
    v = warte(lambda: verbunden(D1), 20)
    ok("nach Trennung durch den Controller verbindet Saga sich neu", bool(v), fake("/_fake/zustand")["satelliten"])
    # Kanarie im Log?
    whisper("/_text", {"text": f"Wie spät ist es {SATZ_KANARIE}"})
    fake("/_fake/runde", {"device_id": D1, "ms": 600, "ton": True, "warte_s": 20})


# --- E5 Timer ------------------------------------------------------------------------------------------------------------------
def part_timer(did1):
    vor = len(fake("/_fake/zustand")["timer"])
    whisper("/_text", {"text": "Stell einen Timer auf 3 Sekunden"})
    r = fake("/_fake/runde", {"device_id": D1, "ms": 800, "ton": True, "warte_s": 20})
    ok(f"Timer-Satz: Antwort mit Adresse ({ev_typen(r)})", bool(r.get("url")), r)
    tm = warte(lambda: [x for x in fake("/_fake/zustand")["timer"][vor:] if x["event_type"] == P.TIMER_STARTED], 5)
    ok(f"STARTED beim Dot: 3 s, aktiv ({tm})", bool(tm) and tm[0]["total_seconds"] == 3 and tm[0]["is_active"] is True
       and tm[0]["device_id"] == D1, tm)
    fin = warte(lambda: [x for x in fake("/_fake/zustand")["timer"][vor:] if x["event_type"] == P.TIMER_FINISHED], 8)
    ok(f"FINISHED nach Ablauf ({fin})", bool(fin) and tm and fin[0]["timer_id"] == tm[0]["timer_id"], fin)
    rows = pg("SELECT status FROM echo_timer WHERE raum_device_id=? ORDER BY angelegt", (did1,))
    ok(f"Datenbank: Timer fertig ({rows})", rows and rows[-1][0] == "fertig", rows)
    # drei lange Timer, ein vierter geht nicht
    whisper("/_text", {"text": "Stell einen Timer auf 10 Minuten"})
    for _ in range(3):
        fake("/_fake/runde", {"device_id": D1, "ms": 600, "ton": True, "warte_s": 20})
    n = pg("SELECT count(*) FROM echo_timer WHERE raum_device_id=? AND status='laeuft'", (did1,))[0][0]
    ok(f"drei laufende Timer ({n})", n == 3, n)
    r = fake("/_fake/runde", {"device_id": D1, "ms": 600, "ton": True, "warte_s": 20})
    n = pg("SELECT count(*) FROM echo_timer WHERE raum_device_id=? AND status='laeuft'", (did1,))[0][0]
    sagen = (ev(r, P.EV_TTS_START) or {}).get("text") or ""
    ok(f"vierter Timer nicht gestellt, Antwort sagt es ({n}, {sagen})", n == 3 and "drei" in sagen.lower(), (n, sagen))
    # Neuanmeldung mit Restzeit
    vor = len(fake("/_fake/zustand")["timer"])
    fake("/_fake/trennen", {"device_id": D1})
    warte(lambda: verbunden(D1), 20)
    neu = warte(lambda: [x for x in fake("/_fake/zustand")["timer"][vor:] if x["event_type"] == P.TIMER_STARTED
                         and x["device_id"] == D1], 8)
    ok(f"nach Neuverbindung: drei Timer neu gemeldet mit Restzeit ({len(neu or [])})", neu and len(neu) == 3
       and all(0 < x["seconds_left"] <= 600 and x["total_seconds"] == 600 for x in neu), neu)
    nach = [x for x in fake("/_fake/zustand")["timer"][vor:] if x["event_type"] == P.TIMER_FINISHED]
    ok(f"nach Neuverbindung: FINISHED des eben abgelaufenen Timers noch einmal (Zustellung unsicher, {len(nach)})",
       len(nach) == 1 and tm and nach[0]["timer_id"] == tm[0]["timer_id"], nach)


def part_timer_abgelaufen():
    """3343: ein abgelaufener, noch nicht zugestellter Timer zaehlt weder in aktiv() noch in liste() - im Prozess."""
    from saga import echo_timer
    did = -3343
    echo_timer._laden()
    with echo_timer._lock:
        echo_timer._laufend["t_abgelaufen-3343"] = {"did": did, "uid": "ec-niemand", "name": "", "sekunden": 60, "ende": time.time() - 30}
    try:
        ok("3343 abgelaufener Timer: aktiv() False, liste() leer", not echo_timer.aktiv(did) and echo_timer.liste(did) == [])
        with echo_timer._lock:
            echo_timer._laufend["t_laeuft-3343"] = {"did": did, "uid": "ec-niemand", "name": "", "sekunden": 60, "ende": time.time() + 60}
        ok("3343 laufender Timer: aktiv() True, liste() hat genau ihn", echo_timer.aktiv(did) and len(echo_timer.liste(did)) == 1)
    finally:
        with echo_timer._lock:
            echo_timer._laufend.pop("t_abgelaufen-3343", None)
            echo_timer._laufend.pop("t_laeuft-3343", None)


def part_timer_werkzeuge():
    """3343: ohne laufenden Timer bietet Saga der KI am Echo weder timer_liste noch timer_stopp an (keine Timer-Rueckfrage);
    mit laufendem Timer wie bisher (e2e: part_ki_timer, drei Timer). Im Prozess, ohne Runde (die Bremse je Dot zaehlt sonst mit)."""
    from saga import raum_ki
    lg = {"listen": [], "kalender": [], "aktionen": [], "medien": []}
    namen = lambda **kw: [x["name"] for x in raum_ki.werkzeuge(lg, echo=True, **kw)]  # noqa: E731
    k, m = namen(timer_aktiv=False), namen(timer_aktiv=True)
    ok(f"3343 kein Timer: nur timer, kein timer_liste/timer_stopp ({k})",
       "timer" in k and "timer_liste" not in k and "timer_stopp" not in k, k)
    ok(f"3343 laufender Timer: timer_liste und timer_stopp wie bisher ({m})", {"timer", "timer_liste", "timer_stopp"} <= set(m), m)
    ok("3343 Werkzeug-Gate: Echo ohne Timer -> False, Display immer True",
       raum_ki._echo_timer_aktiv({"art": "echo", "id": -3343}) is False and raum_ki._echo_timer_aktiv({"art": "display", "id": -3343}) is True)


def part_timer_gespraech():
    """3343: die Werkzeugliste bleibt innerhalb eines Gespraechs stabil (thinking-Bloecke im Verlauf, Prompt-Cache): timer_aktiv
    wird beim Start bestimmt und im Gespraech gemerkt; ein neues Gespraech bestimmt es neu. Im Prozess, ohne Runde."""
    from saga import echo_timer, raum_ki
    did = -33430
    dev = {"id": did, "uid": "ec-niemand", "art": "echo"}
    lg = {"listen": [], "kalender": [], "aktionen": [], "medien": []}
    namen = lambda ta: [x["name"] for x in raum_ki.werkzeuge(lg, echo=True, timer_aktiv=ta)]  # noqa: E731
    echo_timer._laden()
    ta1 = raum_ki._echo_timer_aktiv(dev)
    gid = raum_ki.gespraech_speichern(dev, None, [{"role": "user", "content": "x"}], False, None, timer_aktiv=ta1)
    liste1 = namen(ta1)
    with echo_timer._lock:
        echo_timer._laufend["t_gespraech-3343"] = {"did": did, "uid": "ec-niemand", "name": "", "sekunden": 60, "ende": time.time() + 60}
    try:
        gid = raum_ki.gespraech_speichern(dev, gid, [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}], False)
        ta2 = raum_ki.gespraech_timer(dev, gid)             # Runde 2 desselben Gespraechs
        ok(f"3343 Runde 1 ohne Timer, dazwischen startet einer: Runde 2 behaelt die Werkzeugliste ({ta1}, {ta2})",
           ta1 is False and ta2 is False and namen(ta2) == liste1, (ta1, ta2))
        ok("3343 neues Gespraech: Timer wird neu bestimmt, Timer-Werkzeuge da",
           raum_ki.gespraech_timer(dev, None) is None and raum_ki._echo_timer_aktiv(dev) is True
           and "timer_stopp" in namen(raum_ki._echo_timer_aktiv(dev)))
        ok("3343 fremdes Display bekommt den Wert des Gespraechs nicht", raum_ki.gespraech_timer(dict(dev, id=-33431), gid) is None)
    finally:
        with echo_timer._lock:
            echo_timer._laufend.pop("t_gespraech-3343", None)
        raum_ki.vergessen("ec-niemand", did)


def part_timer_speicher():
    """faellig raeumt _gemeldet (FINISHED mit unsicherer Zustellung) nach ZUSTELLUNG_S auf - im Prozess, ohne Verbindung."""
    from saga import echo_timer
    x = {"did": -1, "uid": "ec-niemand", "name": "", "sekunden": 1, "ende": 0}
    mono = time.monotonic()
    with echo_timer._lock:
        echo_timer._gemeldet["t_alt-test"] = (x, mono - echo_timer.ZUSTELLUNG_S - 1)
        echo_timer._gemeldet["t_neu-test"] = (x, mono)
    echo_timer.faellig()
    with echo_timer._lock:
        rest = set(echo_timer._gemeldet)
        echo_timer._gemeldet.pop("t_neu-test", None)
    ok(f"faellig raeumt alte _gemeldet-Eintraege, junge bleiben ({sorted(rest)})", "t_alt-test" not in rest and "t_neu-test" in rest, rest)


def ant(m, pfad, body=None):
    r = httpx.request(m, f"http://127.0.0.1:{AN_PORT}{pfad}", json=body, timeout=10, trust_env=False)
    return r.json() if r.content else None


def part_ki_timer(did1):
    """3258: timer_liste/timer_stopp ueber die KI (nur Echo), Kontext bildschirm false - Attrappe tests/fakeanthropic.py."""
    ant("POST", "/_reset", {})
    whisper("/_text", {"text": "Welche Timer laufen gerade?"})
    ant("POST", "/_skript", {"antworten": [
        {"content": [{"type": "tool_use", "name": "timer_liste", "input": {}}], "stop_reason": "tool_use"},
        {"content": [{"type": "text", "text": "Es laufen drei Timer."}], "stop_reason": "end_turn"}]})
    r = fake("/_fake/runde", {"device_id": D1, "ms": 600, "ton": True, "warte_s": 25})
    sagen = (ev(r, P.EV_TTS_START) or {}).get("text") or ""
    ok(f"KI-Antwort kommt beim Dot an ({sagen})", sagen == "Es laufen drei Timer.", r)
    an = ant("GET", "/_anfragen") or []
    erst = an[0]["body"] if an else {}
    namen = [x["name"] for x in erst.get("tools") or []]
    ok(f"Werkzeuge fuer den Echo: timer, timer_liste, timer_stopp, kein nachlesen, kein display_einstellen (3236) ({namen})",
       {"timer", "timer_liste", "timer_stopp"} <= set(namen) and "nachlesen" not in namen and "display_einstellen" not in namen, namen)
    kontext = json.dumps(erst.get("messages", [{}])[-1].get("content", []), ensure_ascii=False)
    ok("Kontext sagt: kein Bildschirm", '\\"bildschirm\\": false' in kontext or '"bildschirm": false' in kontext, kontext[:600])
    zweit = json.dumps(an[1]["body"]["messages"][-1], ensure_ascii=False) if len(an) > 1 else ""
    ok("Ergebnis von timer_liste: drei Timer mit Restzeit", ('"anzahl": 3' in zweit or '\\"anzahl\\": 3' in zweit)
       and "rest_sekunden" in zweit, zweit[:600])
    ok("neues Weckwort = neues Gespraech (kein alter Verlauf aus den Timer-Runden)", len(erst.get("messages") or []) == 1,
       len(erst.get("messages") or []))
    vor = len(fake("/_fake/zustand")["timer"])
    whisper("/_text", {"text": "Ich brauche die Timer nicht mehr."})        # kein Schnellweg-Satz: die KI ruft timer_stopp
    ant("POST", "/_skript", {"antworten": [
        {"content": [{"type": "tool_use", "name": "timer_stopp", "input": {"name": ""}}], "stop_reason": "tool_use"},
        {"content": [{"type": "text", "text": "Alle Timer sind aus."}], "stop_reason": "end_turn"}]})
    fake("/_fake/runde", {"device_id": D1, "ms": 600, "ton": True, "warte_s": 25})
    weg = warte(lambda: [x for x in fake("/_fake/zustand")["timer"][vor:] if x["event_type"] == P.TIMER_CANCELLED], 5)
    ok(f"timer_stopp: CANCELLED fuer alle drei beim Dot ({len(weg or [])})", weg and len(weg) == 3, weg)
    n = pg("SELECT count(*) FROM echo_timer WHERE raum_device_id=? AND status='abgebrochen'", (did1,))[0][0]
    ok(f"Datenbank: drei abgebrochen ({n})", n == 3, n)
    # Rueckfrage -> continue_conversation 1, die naechste Runde fuehrt das Gespraech weiter
    ant("POST", "/_reset", {})
    whisper("/_text", {"text": "Stell einen Wecker."})
    ant("POST", "/_skript", {"antworten": [{"content": [{"type": "text", "text": "Für wann?"}], "stop_reason": "end_turn"},
                                           {"content": [{"type": "text", "text": "Das kann ich hier nicht."}], "stop_reason": "end_turn"}]})
    r = fake("/_fake/runde", {"device_id": D1, "ms": 600, "ton": True, "warte_s": 25})
    ie = ev(r, P.EV_INTENT_END) or {}
    ok(f"Rueckfrage: INTENT_END continue_conversation 1, conversation_id gesetzt ({ie})", ie.get("continue_conversation") == "1"
       and str(ie.get("conversation_id") or "").startswith("gs_"), ie)
    whisper("/_text", {"text": "Morgen um sieben."})
    r = fake("/_fake/runde", {"device_id": D1, "ms": 600, "ton": True, "warte_s": 25})
    an = ant("GET", "/_anfragen") or []
    n = len(an[-1]["body"]["messages"]) if an else 0
    ie = ev(r, P.EV_INTENT_END) or {}
    ok(f"Folgerunde: Verlauf mit Frage und Rueckfrage (3 Nachrichten: {n}), danach continue_conversation 0", n == 3
       and ie.get("continue_conversation") == "0", (n, ie))
    f = ant("GET", "/_fehler")
    ok(f"Anfragen an die Attrappe regelgerecht ({f})", not f, f)


def part_d3():
    """Eigener Dot D3 fuer Schnellweg-Stopp und Bremse (die Runden der anderen Teile zaehlen dort nicht mit)."""
    fake("/_fake/geraet", {"device_id": D3, "connected": True, "approved": True, "label": "Flur"})
    time.sleep(1.0)
    liste(A)
    s, x = api("POST", "/api/settings/echo/freigeben", A, {"controller_id": D3, "raum": "Flur"})
    ok(f"A uebernimmt D3 ({s})", s == 200, x)
    v = warte(lambda: verbunden(D3), 25)
    ok("D3 verbunden", bool(v), fake("/_fake/zustand")["satelliten"])
    return x.get("id")


def part_timer_schnell(did3):
    """Nachtrag 3258: "Timer stopp" ohne KI (Schnellweg) - nur Echo-Dots; mehrdeutig -> KI. -> Anzahl Runden."""
    from saga import echo_timer, raum_ki, raum_schnell
    er = raum_schnell.erkennen
    treffer = {"Timer stopp.": ("", False), "Stopp den Timer": ("", False), "Brich alle Timer ab": ("", True),
               "Timer für Nudeln abbrechen": ("Nudeln", False), "Mach den Timer für die Pizza aus": ("Pizza", False),
               "Bitte Timer abbrechen": ("", False), "Lösche alle Timer": ("", True)}
    falsch = [x for x, (n, a) in treffer.items() if er(x) != {"art": "timer_stopp", "name": n, "alle": a}]
    ok(f"Schnellweg erkennt Timer-Stopp-Saetze ({falsch})", not falsch, [(x, er(x)) for x in falsch])
    kein = ["Stopp den Timer wenn es klingelt", "Stopp alle Timer für Nudeln", "Timer stopp und Licht aus", "Pause für den Timer",
            "Wie lange läuft der Timer noch?", "Ich brauche die Timer nicht mehr."]
    falsch = [x for x in kein if er(x) is not None]
    ok(f"Nebensaetze, Fragen, zwei Bitten -> KI ({falsch})", not falsch, [(x, er(x)) for x in falsch])
    ok("Display (Timer haelt es selbst): Schnellweg gibt den Satz an die KI",
       raum_ki.schnell_ausfuehren({"id": -5, "uid": A, "art": "display"}, er("Timer stopp"), {"aktionen": []}) is None)
    ok("3236 Pruefung: vages 'Mach es dunkel' auf dem Echo -> KI (kein Design, eher Licht)",
       er("Mach es dunkel").get("vage") is True
       and raum_ki.schnell_ausfuehren({"id": did3, "uid": A, "art": "echo"}, er("Mach es dunkel"), {"aktionen": []}) is None)
    ant("POST", "/_reset", {})
    n_runden = 0

    def runde(text):
        nonlocal n_runden
        whisper("/_text", {"text": text})
        n_runden += 1
        r = fake("/_fake/runde", {"device_id": D3, "ms": 400, "ton": True, "warte_s": 20})
        return (ev(r, P.EV_TTS_START) or {}).get("text") or ""
    runde("Stell einen Timer auf 10 Minuten für Nudeln")
    runde("Stell einen Timer auf 5 Minuten")
    lauf = pg("SELECT name FROM echo_timer WHERE raum_device_id=? AND status='laeuft' ORDER BY name", (did3,))
    ok(f"D3: zwei Timer laufen ({lauf})", [x[0] for x in lauf] == ["", "Nudeln"], lauf)
    echo_timer.reset()                                       # Stand im Testprozess frisch aus der Datenbank (nur lesen)
    ok("zwei laufende, 'Stopp den Timer' ohne Namen -> KI (mehrdeutig)",
       raum_ki.schnell_ausfuehren({"id": did3, "uid": A, "art": "echo"}, er("Stopp den Timer"), {"aktionen": []}) is None)
    vor = len(fake("/_fake/zustand")["timer"])
    sagen = runde("Stopp den Timer für Nudeln")
    weg = warte(lambda: [x for x in fake("/_fake/zustand")["timer"][vor:] if x["event_type"] == P.TIMER_CANCELLED], 5) or []
    lauf = pg("SELECT name, status FROM echo_timer WHERE raum_device_id=? ORDER BY name", (did3,))
    ok(f"per Name: nur Nudeln gestoppt, CANCELLED beim Dot ({sagen}, {lauf})", sagen == "Timer für Nudeln gestoppt."
       and len(weg) == 1 and weg[0]["name"] == "Nudeln" and sorted(lauf) == [("", "laeuft"), ("Nudeln", "abgebrochen")], (sagen, weg, lauf))
    sagen = runde("Brich den Timer ab")
    lauf = pg("SELECT count(*) FROM echo_timer WHERE raum_device_id=? AND status='laeuft'", (did3,))[0][0]
    ok(f"einer laufend: 'Brich den Timer ab' stoppt ihn ({sagen}, {lauf})", sagen == "Timer gestoppt." and lauf == 0, sagen)
    sagen = runde("Timer stopp")
    ok(f"keiner laufend: kurzer Satz ({sagen})", sagen == "Es läuft gerade kein Timer.", sagen)
    sagen = runde("Aktiviere das Design Sayuri")
    th = pg("SELECT einstellungen->>'theme' FROM raum_device WHERE id=?", (did3,))[0][0]
    ok(f"3236: Design auf dem Echo -> 'Das geht nur auf einem Display.', nichts gespeichert ({sagen}, {th})",
       sagen == "Das geht nur auf einem Display." and th is None, sagen)
    an = ant("GET", "/_anfragen") or []
    ok(f"kein Aufruf der KI fuer Stellen und Stoppen ({len(an)})", len(an) == 0, an)
    return n_runden


def part_ha_3289(did3):
    """3289: HA-Freigaben eines Echo-Dots - dieselbe Freigabe je Entitaet mit Aktionsliste und dieselbe Pruefung wie am Display
    (echo_sprache -> raum_ki.sprechen). Echte Runde ueber den Controller: "Flurlicht aus" bei nur "an" erlaubt -> klarer Satz
    ohne KI und ohne HA; "Flurlicht an" kommt an der Pruefung vorbei bis zu HA (Anbindung zeigt ins Leere: Fehlersatz von HA).
    -> Anzahl Runden (zaehlen fuer die Bremse mit)."""
    from saga import raum_ha
    raum_ha._speichern(A, url="http://127.0.0.1:9", pinned=["127.0.0.1"], token="echo-3289-" + "x" * 30)
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?",
                  (json.dumps({"ha_modus": "saga", "ha_aktionen": [
                      {"id": "e1", "name": "Flurlicht", "entity_id": "light.flur", "dienste": ["light.turn_on"], "device_class": ""}]}), did3))
    ant("POST", "/_reset", {})
    try:
        texte = []
        for satz in ("Flurlicht aus", "Flurlicht an"):
            whisper("/_text", {"text": satz})
            r = fake("/_fake/runde", {"device_id": D3, "ms": 400, "ton": True, "warte_s": 25})
            texte.append((ev(r, P.EV_TTS_START) or {}).get("text") or "")
        ok(f"3289 Echo: 'Flurlicht aus' (nur an erlaubt) -> klarer Satz ({texte[0]!r})",
           texte[0] == "Ausschalten ist für Flurlicht nicht freigegeben.", texte)
        ok(f"3289 Echo: 'Flurlicht an' (erlaubt) -> an der Pruefung vorbei bis zu HA ({texte[1]!r})",
           texte[1] in ("Home Assistant antwortet nicht.", "Home Assistant ist für Saga nicht freigegeben – bitte im Admin-Bereich den Host freigeben.",
                        "Das hat gerade nicht geklappt."), texte)
        an = ant("GET", "/_anfragen") or []
        ok(f"3289 Echo: beides ohne KI ({len(an)})", len(an) == 0, an)
    finally:
        with connect() as c, c:
            c.execute("DELETE FROM user_ha WHERE uid=?", (A,))
            c.execute("UPDATE raum_device SET einstellungen = einstellungen - 'ha_aktionen' - 'ha_modus' WHERE id=?", (did3,))
    return 2


def part_bremse(vorher):
    """N3: dieselbe Bremse je Raumgeraet wie POST /api/raum/v1/sprache (raum_ki.RATE_N je Minute) - auf D3 (vorher Runden
    aus part_timer_schnell zaehlen mit). Zu viele -> Fehlerton, die Verbindung bleibt."""
    from saga import raum_ki
    whisper("/_text", {"text": "Wie spät ist es?"})
    texte = []
    for _ in range(raum_ki.RATE_N - vorher + 1):
        r = fake("/_fake/runde", {"device_id": D3, "ms": 400, "ton": True, "warte_s": 20})
        texte.append(((ev(r, P.EV_TTS_START) or {}).get("text") or "", (r.get("ton") or {}).get("pcm")))
    normal = [x for x in texte[:-1] if x[0]]
    ok(f"Bremse: insgesamt {raum_ki.RATE_N} Runden mit Antwort ({vorher} + {len(normal)})", vorher + len(normal) == raum_ki.RATE_N, texte)
    letzt = texte[-1]
    ok(f"Bremse: Runde {raum_ki.RATE_N + 1} -> Fehlerton ohne Antworttext ({letzt[0]!r}, {letzt[1]})",
       letzt[0] == "" and letzt[1] == len(echo_ton.FEHLERTON), texte)
    ok("Bremse: Verbindung bleibt bestehen", bool(verbunden(D3)), fake("/_fake/zustand")["satelliten"])
    lg = log_text()
    ok("Bremse: Logzeile echo-sprache ... bremse", lg is None or "bremse" in lg)


def part_erneut(did1):
    """Echo-UI-Nachbesserung: beim Controller geloescht (Dot kommt wartend zurueck), in Saga noch zugeordnet -> Erneut freigeben;
    Controller nicht erreichbar -> controller_ok false (nicht 'dort geloescht'); Stimme/Spracherkennung beim Echo nicht abschaltbar."""
    d0 = liste(A)
    ok(f"Uebersicht: controller_ok true, Anzeigename des Kontos ({d0.get('controller_ok')}, {d0.get('konto_name')})",
       d0.get("controller_ok") is True and d0.get("konto_name") == A and all(g["controller_ok"] for g in d0["geraete"]), d0)
    st, _ = echo.anfrage("DELETE", echo.geraete_pfad(D1))
    ok(f"Controller loescht D1 ({st})", st == 200 and not fdev(D1).get("approved"), fdev(D1))
    d = warte(lambda: (lambda x: x if [g for g in x.get("geraete") or [] if g["controller_id"] == D1 and g.get("approved") is False]
                       else None)(liste(A)), 15)
    ok(f"A: D1 bekannt, nicht freigegeben, Controller ok ({[(g['bekannt'], g.get('approved')) for g in (d or {}).get('geraete', [])]})",
       d is not None and d["controller_ok"] is True, d)
    dbb = liste(B)
    ok("B: der zugeordnete, dort wartende D1 steht nicht in der Wartend-Liste",
       D1 not in [w["controller_id"] for w in dbb.get("wartend") or []] and all(g["controller_id"] != D1 for g in dbb["geraete"]), dbb)
    s, x = api("POST", f"/api/settings/echo/{did1}/freigeben", B)
    ok(f"B: Erneut freigeben fremder Dot -> 404 ({s})", s == 404, x)
    s, x = K.req("POST", f"/api/settings/echo/{did1}/freigeben", None)
    ok(f"ohne Sitzung 401 ({s})", s == 401)
    s, x = api("POST", "/api/settings/echo/99999999/freigeben", A)
    ok(f"unbekannte ID 404 ({s})", s == 404, x)
    einst = pg("SELECT einstellungen, raum, name FROM raum_device WHERE id=?", (did1,))
    s, x = api("POST", f"/api/settings/echo/{did1}/freigeben", A)
    fd = fdev(D1)
    ok(f"Erneut freigeben: Controller approved mit bisherigem Label ({s} {fd.get('label')})", s == 200 and fd.get("approved") is True
       and fd.get("label") == "Wohnzimmer", (x, fd.get("label")))
    ok("Saga: Raumgeraet, Name, Raum, Einstellungen unveraendert, eine Zuordnung",
       pg("SELECT einstellungen, raum, name FROM raum_device WHERE id=?", (did1,)) == einst
       and len(pg("SELECT 1 FROM echo_geraet WHERE controller_id=?", (D1,))) == 1)
    n = sum(1 for m, p in fake("/_fake/zustand")["anfragen"] if p.endswith("/approve"))
    s, x = api("POST", f"/api/settings/echo/{did1}/freigeben", A)
    n2 = sum(1 for m, p in fake("/_fake/zustand")["anfragen"] if p.endswith("/approve"))
    ok(f"zweites Erneut freigeben ist harmlos, kein weiteres approve ({s}, {n}->{n2})", s == 200 and n2 == n, x)
    s, x = api("PUT", f"/api/settings/raum/{did1}/stimme", A, {"stimme": "lokal"})
    ok(f"Geraete-Stimme beim Echo -> 409 echo_stimme ({s})", s == 409 and x.get("code") == "raum_echo_stimme", x)
    s, x = api("PUT", f"/api/settings/raum/{did1}/hoeren", A, {"an": False})
    ok(f"Spracherkennung aus beim Echo -> 409 ({s})", s == 409 and x.get("code") == "raum_echo_hoeren", x)
    s, x = api("PUT", f"/api/settings/raum/{did1}/hoeren", A, {"an": True})
    ok(f"Spracherkennung an beim Echo bleibt erlaubt ({s})", s == 200 and x.get("an") is True, x)
    # Controller nicht erreichbar: controller_ok false, bekannt false heisst dann NICHT "dort geloescht"
    ehosts(HOSTS + ", 127.0.0.1:9")                         # Ausfall: freigegebene Adresse ohne Dienst (sonst "intern")
    echo.admin_speichern("http://127.0.0.1:9", "saga", PW)
    time.sleep(K.WAIT + 1)
    d = warte(lambda: (lambda x: x if x.get("fehler") else None)(liste(A)), 15)
    ok(f"Ausfall: fehler gesetzt, controller_ok false, Karte controller_ok false ({d and d.get('fehler')})",
       d is not None and d["controller_ok"] is False and d["geraete"] and all(g["controller_ok"] is False and g["bekannt"] is False for g in d["geraete"]), d)
    s, x = api("POST", f"/api/settings/echo/{did1}/freigeben", A)
    ok(f"Ausfall: Erneut freigeben -> 5xx mit Meldung, nichts geaendert ({s})", s in (502, 404, 503) and bool(x.get("error")), x)
    echo.admin_speichern(FURL, "saga", PW)
    ehosts(HOSTS)
    time.sleep(K.WAIT + 1)
    d = warte(lambda: (lambda x: x if x.get("controller_ok") else None)(liste(A)), 15)
    ok("Controller wieder da: controller_ok true", d is not None, d)


def part_entfernen(did1, did2):
    s, x = api("DELETE", f"/api/settings/echo/{did1}", A)
    ok(f"A entfernt D1 ({s})", s == 200, x)
    ok("Controller: D1 geloescht (kommt wartend zurueck)", not fdev(D1).get("approved"), fdev(D1))
    ok("Saga: Raumgeraet, Zuordnung und Timer weg",
       not pg("SELECT 1 FROM raum_device WHERE id=?", (did1,)) and not pg("SELECT 1 FROM echo_geraet WHERE raum_device_id=?", (did1,))
       and not pg("SELECT 1 FROM echo_timer WHERE raum_device_id=?", (did1,)))
    # Konto loeschen: Zuordnung weg, Dot bleibt beim Controller freigegeben
    from saga.userdata import delete_user_data
    delete_user_data(B, drop_user=True)
    ok("Konto B geloescht: Zuordnung D2 weg", not pg("SELECT 1 FROM echo_geraet WHERE controller_id=?", (D2,)))
    ok("D2 bleibt beim Controller freigegeben", fdev(D2).get("approved") is True)
    d = warte(lambda: (lambda x: x if any(w["controller_id"] == D2 for w in x.get("wartend") or []) else None)(liste(A)), 10)
    ok("D2 steht fuer A wieder als nicht zugeordnet in der Liste", d is not None, liste(A))
    weg = warte(lambda: not verbunden(D2), 15)
    ok("Sprachverbindung zu D2 beendet", bool(weg), fake("/_fake/zustand")["satelliten"])


def part_log():
    lg = log_text()
    if lg is None:
        ok("Server-Log nicht verfuegbar (SAGA_SERVER_LOG) - uebersprungen", True)
        return
    ok("Log ohne Passwort des Controllers", PW not in lg)
    ok("Log ohne ElevenLabs-Schluessel", XI not in lg)
    ok("Log ohne Diktat-Text (Kanarie)", SATZ_KANARIE not in lg)
    ok("Log nennt Sprachrunden nur mit Zahlen", "echo-sprache: geraet=" in lg)
    import re
    z = re.findall(r"echo-sprache: geraet=\d+ zeiten (.*)", lg)
    voll = [x for x in z if re.fullmatch(r"audio_ende=\d+ stt=\d+ ki=\d+ ton_url=\d+", x)]
    ok(f"Messzeile je Runde: zeiten audio_ende stt ki ton_url, nur Zahlen ({len(z)} Zeilen, {len(voll)} vollstaendig)",
       z and voll and all(re.fullmatch(r"(?:(?:audio_ende|stt|ki|ton_url)=\d+ ?)*", x) for x in z), z[:5])
    t = re.findall(r"echo-ton: geraet=\d+ (stimme|fehlerton) abruf_ms=(\d+) erstes_byte_ms=(\d+)$", lg, re.M)
    ok(f"Messzeile je Ton-Abruf: abruf_ms, erstes_byte_ms ({len(t)}; Stimme {sum(1 for x in t if x[0] == 'stimme')})",
       any(x[0] == "stimme" for x in t) and any(x[0] == "fehlerton" for x in t), t[:5])


# --- 3261 Piper (im Prozess, Attrappe) ------------------------------------------------------------------------------------------
class _Chunk:
    def __init__(self, b, rate):
        self.audio_int16_bytes, self.sample_rate = b, rate


class _FakeVoice:
    """Attrappe fuer PiperVoice: zwei Satz-Stuecke je 0,1 s bei 22,05 kHz; optional Wartezeit je Stueck / Sperre."""
    def __init__(self, pause=0.0, sperre=None):
        self.pause, self.sperre, self.n, self.gleichzeitig, self.max_gleichzeitig = pause, sperre, 0, 0, 0
        self.lock = threading.Lock()

    def synthesize(self, text):
        with self.lock:
            self.n += 1
            self.gleichzeitig += 1
            self.max_gleichzeitig = max(self.max_gleichzeitig, self.gleichzeitig)
        try:
            for _ in range(2):
                if self.sperre is not None:
                    self.sperre.wait(5)
                if self.pause:
                    time.sleep(self.pause)
                yield _Chunk(struct.pack("<2205h", *[(i * 7) % 2000 - 1000 for i in range(2205)]), 22050)
        finally:
            with self.lock:
                self.gleichzeitig -= 1


def _antwort(resp):
    async def _lesen():
        if hasattr(resp, "body_iterator"):
            return b"".join([c async for c in resp.body_iterator])
        return resp.body
    return asyncio.run(_lesen())


def part_piper():
    jetzt = time.monotonic()
    e = {"did": "G0PIPER", "uid": "ec-piper", "text": "Das ist ein Satz.", "art": "stimme", "t": jetzt, "t_abruf": jetzt}
    kopf = echo_ton.WAV_KOPF
    orig = {k: getattr(raum_stimme, k) for k in ("konto", "zaehler", "_voll", "_belegen", "_oeffnen", "_fehler_merken", "_zaehlen", "_log")}
    an0 = dict(auth.settings(fresh=True).get("echo_piper") or {})
    da0 = server_piper.stimme_da
    server_piper.stimme_da = lambda: True
    auth.save_setting("echo_piper", {"enabled": False})
    ori_sem, ori_warte, ori_zeit = server_piper._sem, server_piper.WARTE_S, server_piper.ZEIT_S
    try:
        raum_stimme.konto = lambda uid: {"key": "", "voice_id": "x"}
        raum_stimme.zaehler = lambda uid: {}
        raum_stimme._fehler_merken = lambda *a: None
        raum_stimme._zaehlen = lambda *a: None
        raum_stimme._log = lambda *a, **k: None
        fv = _FakeVoice()
        server_piper._stimme.update(voice=fv, fehler=None)
        # 1) ohne Variable: unveraendert -> Fehlerton, Piper nie aufgerufen
        b = _antwort(asyncio.run(echo_ton._stimme(dict(e))))
        ok("Piper aus (Schalter aus, Stimme da): Fehlerton, Piper nicht aufgerufen", b == kopf + echo_ton.FEHLERTON and fv.n == 0, fv.n)
        ok("Piper aus: aktiv() ist False", server_piper.aktiv() is False)
        # 2) kein Schluessel + Piper -> Piper, WAV 48 kHz mono
        auth.save_setting("echo_piper", {"enabled": True})
        b = _antwort(asyncio.run(echo_ton._stimme(dict(e))))
        n = int(4410 * 48000 / 22050)
        ok(f"kein Schluessel -> Piper spricht: WAV-Kopf 48 kHz mono 16 Bit + {n} Werte ({(len(b) - len(kopf)) // 2})",
           b[:len(kopf)] == kopf and len(b) - len(kopf) == n * 2 and fv.n == 1, len(b))
        ok("WAV-Kopf: 48000 Hz, 1 Kanal, 16 Bit", struct.unpack("<IHHIIHH", b[16:36]) == (16, 1, 1, 48000, 96000, 2, 16))
        w = struct.unpack(f"<{n}h", b[len(kopf):])
        ok("Piper-Ton nicht stumm und im Bereich", max(w) > 500 and min(w) < -500 and all(-32768 <= x <= 32767 for x in w))
        r1 = server_piper.auf_48k(struct.pack("<4h", 0, 1000, 0, -1000), 24000)
        ok("Umrechnung 24 -> 48 kHz: doppelte Laenge, Stuetzstellen bleiben", len(r1) == 16 and struct.unpack("<8h", r1)[::2] == (0, 1000, 0, -1000), r1)
        ok("Umrechnung 48 kHz bleibt unveraendert, leer -> leer", server_piper.auf_48k(b"\x01\x00\x02\x00", 48000) == b"\x01\x00\x02\x00"
           and server_piper.auf_48k(b"", 22050) == b"")
        # 3) Fehler von ElevenLabs -> Piper; Reihenfolge ElevenLabs zuerst
        raum_stimme.konto = lambda uid: {"key": "k", "voice_id": "x"}
        raum_stimme._voll = lambda *a: False
        raum_stimme._belegen = lambda did: True
        aufrufe = []

        def oeffnen_fehler(*a):
            aufrufe.append("el")
            raise raum_stimme._Fehler(502, "anbieter")
        raum_stimme._oeffnen = oeffnen_fehler
        fv.n = 0
        b = _antwort(asyncio.run(echo_ton._stimme(dict(e))))
        ok(f"ElevenLabs-Fehler -> Piper (erst ElevenLabs, dann Piper: {aufrufe}, {fv.n})",
           aufrufe == ["el"] and fv.n == 1 and len(b) - len(kopf) == n * 2, len(b))

        class _Offen:
            zu = False

            def schliessen(self):
                self.zu = True
        raum_stimme._oeffnen = lambda *a: (aufrufe.append("el2") or (_Offen(), iter(()), b"\x01\x00\x02\x00"))
        fv.n = 0
        b = _antwort(asyncio.run(echo_ton._stimme(dict(e))))
        ok(f"ElevenLabs liefert -> Piper wird nicht gebraucht ({fv.n} Aufrufe, {len(b) - len(kopf)} Bytes)", fv.n == 0 and len(b) > len(kopf))
        raum_stimme._oeffnen = oeffnen_fehler
        raum_stimme._voll = lambda *a: True
        fv.n = 0
        b = _antwort(asyncio.run(echo_ton._stimme(dict(e))))
        ok("Konto-Grenze erreicht -> Piper (kostet nichts)", fv.n == 1 and len(b) - len(kopf) == n * 2)
        raum_stimme._voll = lambda *a: False
        # 4) auch Piper scheitert -> Fehlerton
        server_piper._stimme.update(voice=_FakeVoice(pause=0.0), fehler=None)
        server_piper._stimme["voice"].synthesize = lambda text: (_ for _ in ()).throw(RuntimeError("kaputt"))
        b = _antwort(asyncio.run(echo_ton._stimme(dict(e))))
        ok("Piper-Fehler -> Fehlerton", b == kopf + echo_ton.FEHLERTON)
        server_piper._stimme.update(voice=None, fehler=None)
        server_piper.stimme_da = lambda: False
        b = _antwort(asyncio.run(echo_ton._stimme(dict(e))))
        ok("Schalter an, Stimme nicht da (laedt noch/fehlt) -> Fehlerton, kein Absturz", b == kopf + echo_ton.FEHLERTON)
        try:
            server_piper.sprechen("Hallo")
            code = None
        except server_piper.PiperFehler as ex:
            code = ex.code
        ok(f"sprechen ohne Stimme -> 'keine_stimme' ({code})", code == "keine_stimme")
        server_piper.stimme_da = lambda: True
        # 5) Lastgrenze: hoechstens 2 gleichzeitig, der dritte wartet WARTE_S und bekommt Fehlerton
        sperre = threading.Event()
        fv = _FakeVoice(sperre=sperre)
        server_piper._stimme.update(voice=fv, fehler=None)
        server_piper._sem = threading.BoundedSemaphore(server_piper.PARALLEL_MAX)
        server_piper.WARTE_S = 0.4
        out = []

        def lauf():
            try:
                out.append(len(server_piper.sprechen("Hallo")))
            except server_piper.PiperFehler as ex:
                out.append(ex.code)
        th = [threading.Thread(target=lauf) for _ in range(3)]
        for x in th:
            x.start()
        time.sleep(1.0)
        ok(f"Lastgrenze: dritter Satz -> 'belegt' nach der Wartezeit, zwei laufen ({out}, {fv.gleichzeitig})",
           out == ["belegt"] and fv.gleichzeitig == 2, out)
        sperre.set()
        for x in th:
            x.join(10)
        ok(f"Lastgrenze: nie mehr als {server_piper.PARALLEL_MAX} gleichzeitig ({fv.max_gleichzeitig})", fv.max_gleichzeitig == 2 and sorted(map(str, out)) == sorted(map(str, [n * 2, n * 2, "belegt"])), out)
        ok("Lastgrenze: Platz wieder frei", len(server_piper.sprechen("Nochmal")) == n * 2)
        # 6) Zeitgrenze
        server_piper.ZEIT_S = 0.15
        fv2 = _FakeVoice(pause=0.2)
        server_piper._stimme.update(voice=fv2)
        try:
            server_piper.sprechen("Langsam")
            code = None
        except server_piper.PiperFehler as ex:
            code = ex.code
        ok(f"Zeitgrenze: zu langsam -> 'zeit' ({code}), Platz frei ({server_piper._sem._value})", code == "zeit" and server_piper._sem._value == 2)
    finally:
        for k, v in orig.items():
            setattr(raum_stimme, k, v)
        server_piper._sem, server_piper.WARTE_S, server_piper.ZEIT_S = ori_sem, ori_warte, ori_zeit
        server_piper._stimme.update(voice=None, fehler=None)
        server_piper.stimme_da = da0
        auth.save_setting("echo_piper", {"enabled": bool(an0.get("enabled"))})


def main():
    prev = auth.settings(fresh=True)
    pv = {k: dict(prev.get(k) or {}) for k in ("ai", "ai_stt", "raum", "echo")}
    pv_netz = (prev.get("allowed_hosts") or "", bool(prev.get("allow_private_hosts")), bool(prev.get(echo.MERKER)),
               prev.get(echo.FREIGABE) or "", bool(prev.get(echo.MERKER_ALT)))
    ok(f"Server-Start hat den Uebergang erledigt (Merker {pv_netz[2]})", pv_netz[2] is True)
    cleanup()
    F.starten(FPORT, FESP)
    fake("/_fake/reset", {})
    proc = subprocess.Popen([sys.executable, os.path.join(K.HERE, "fakewhisper.py"), str(W)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    proc_an = subprocess.Popen([sys.executable, os.path.join(K.HERE, "fakeanthropic.py"), str(AN_PORT), AN_KEY],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    el = Srv(("127.0.0.1", EL_PORT), EL)
    threading.Thread(target=el.serve_forever, daemon=True).start()
    try:
        for port in (W, FPORT, AN_PORT):
            for _ in range(50):
                try:
                    socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                    break
                except OSError:
                    time.sleep(0.1)
        auth.save_setting("ai", {"enabled": True, "provider": "openai", "url": K.FAKE + "/v1", "model": "fake-plan", "api_key": "",
                                 "groups": [GROUP], "timeout": 10, "quota": 0, "context": 8000, "history": False,
                                 "pinned": ["127.0.0.1"], "chat": False, "web": False, "caps": {}})
        auth.save_setting("ai_stt", dict(STT0))
        users()
        cur = dict(auth.DEFAULTS["raum"])
        auth.save_setting("raum", dict(cur, enabled=True, groups=[GROUP], api_key=AN_KEY, model="claude-haiku-5-5"))
        auth.save_setting("echo", dict(auth.DEFAULTS["echo"]), clear=("passwort",))
        part_freigabe()
        time.sleep(K.WAIT)
        part_einrichtung()
        part_admin_formular()
        did1, did2 = part_wartend()
        part_verwalten(did1, did2)
        part_sprache(did1, did2)
        part_sperre(did1)
        part_adressen()
        part_timer(did1)
        part_timer_speicher()
        part_timer_abgelaufen()
        part_timer_werkzeuge()
        part_timer_gespraech()
        time.sleep(max(0.0, ERSTE_RUNDE[0] + 61 - time.monotonic()))   # sonst waere die 11. Runde von D1 in einer Minute gebremst
        part_ki_timer(did1)
        did3 = part_d3()
        n3 = part_timer_schnell(did3)
        part_bremse(n3 + part_ha_3289(did3))
        part_erneut(did1)
        part_entzug(did1)
        part_piper()
        part_entfernen(did1, did2)
        part_log()
    finally:
        proc.terminate()
        proc_an.terminate()
        el.shutdown()
        auth.save_setting("ai", pv["ai"])
        K.key_raw(pv["ai"].get("api_key") or "")
        auth.save_setting("ai_stt", pv["ai_stt"] or dict(auth.DEFAULTS["ai_stt"]))
        auth.save_setting("raum", dict(pv["raum"] or auth.DEFAULTS["raum"], api_key=""),
                          clear=() if (pv["raum"] or {}).get("api_key") else ("api_key",))
        auth.save_setting("echo", dict(auth.DEFAULTS["echo"]), clear=("passwort",))
        hosts(pv_netz[0], pv_netz[1])
        auth.save_setting(echo.MERKER, pv_netz[2])
        ehosts(pv_netz[3])
        auth.save_setting(echo.MERKER_ALT, pv_netz[4])
        cleanup()
    print(f"\nEcho-Dots (3254-3258) {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER", flush=True)
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
