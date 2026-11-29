"""Gjallarhorn P5 (Web-Client, Konzept v2 §1.2, §2.6, §3.2, §4): Knotenwahl und Live-Umschalten auf Server-Seite,
Gastgeber-Rechte, Ereigniskanal am Knoten - mit echtem saga-media, eingebautem Knoten und einem zweiten, lokal
gestarteten Knoten-Prozess (127.0.0.1:8464 mit UDP, Saga-Schluessel fest per HORN_SAGA_PUB, Registereintrag wie nach
dem Koppeln). Danach der Browser-Test tests/browser_horn_web.js (6 Personen, Last-N, Sprecherwechsel, Bildschirm, Live-
Umschalten zwischen beiden Knoten, Abgang mit neuem Schluessel, Gastgeber, Screenshots; HORN_PERF=1: zusaetzlich 10
Personen mit 9 Kacheln, CPU und Speicher ueber 10 min).

Geprueft (ohne Browser): config.horn_ready; Teilnehmerliste mit hpn (Kennung je Knoten, hpn[Knoten des Anrufs] = hp);
P9 (Kaskade): der Knoten des Anrufs zuerst ("hier", Bonus bei der Wahl), dazu andere bereite Knoten; Wechsel bei Ausfall
des Knotens des Anrufs (Leeren per
SIGUSR1 -> Lastmeldung draining) oder das Geraet ihn meidet (avoid); danach ist der neue Knoten der des Anrufs (Mehrheit
unter den bereiten); Beitritt waehrend des Leerens landet auf dem anderen Knoten; Knoten B prueft Saga-Token ohne
Steuerkanal; Ereigniskanal ueber den Knoten (hello mit peers).
2.6 (Bugs-DB 2447/2725): Knoten mit UDP zuerst - der Anruf ohne Browser startet auf Knoten B (UDP, ohne Steuerkanal), der
eingebaute ist der andere Knoten (avoid, Leeren von B per Lastmeldung im Register, danach Leeren des eingebauten per
SIGUSR1); fuer den Browser-Teil meldet B eine Last ueber PENALTY, dort zaehlt UDP nicht mehr (Start am eingebauten). Gastgeber: nur wer begonnen hat (403 sonst), mute -> call.mod
an die Person, remove -> Endpunkt weg (Grund removed), Beitritt gesperrt (join_block removed) bis zur neuen Einladung.
2.6 (Bugs-DB 2263, Teil t2263): Knoten-Anruf mit 16 Teilnehmenden im Web (Admin-Grenze 16; 15 Attrappen ueber die API, der
Browser tests/browser_horn_16.js ist die 16.) und Einschleus-Fall: reservierte dtmf/svc-join aus
tests/call_signal_reserved.json, versiegelt mit seal_for, an den Browser - still ignoriert (kein Zustand, keine Quittung,
keine Anzeige, kein bye); Kontrollfaelle state/fkey/fkey-ack wirken. HORN_WEB_NUR=2263: nur dieser Teil, Knoten mit UDP
(Grenze Video 25 -> Admin 16); im ganzen Lauf seit 2447 ebenso ueber Knoten B (UDP zuerst), geprueft: Grenze 16 und Start auf dem Knoten mit UDP. BR=firefox, HX_VORHER=1 (nur Bilder),
HX_PREFIX, SHOTS wie im Browser-Skript.
Wegwerf-Konten ca-w*, ca-x*."""
import base64
import http.client
import json
import os
import secrets
import shutil
import signal
import ssl
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import anrufe_horn_knoten as K  # noqa: E402  (setzt HK_TEST_BASE auf die eigene Instanz)
import anrufe as A_  # noqa: E402
import testkonten as TK  # noqa: E402
import auth  # noqa: E402
from db import connect  # noqa: E402
from saga import horn as HN  # noqa: E402

req, res, ok = A_.req, K.res, K.ok
APP = K.APP
B_PORT, B_NAME = int(os.environ.get("HORN_TEST_B", "8464")), "127.0.0.1"     # Adresse statt Name: STUN (UDP-Probe) loest .localhost nicht auf; 127.0.0.2 antwortet ueber UDP von 127.0.0.1
B_STATE = tempfile.mkdtemp(prefix="horn-b-")
PW = K.PW
USERS = [("ca-w1", "Wanda Gastgeberin"), ("ca-w2", "Wim Zwei"), ("ca-w3", "Wera Drei"), ("ca-w4", "Wolf Vier"), ("ca-w5", "Wiebke Fuenf")]
BUSERS = [("ca-wb1", "Ada Web"), ("ca-wb2", "Ben Web"), ("ca-wb3", "Cleo Web"), ("ca-wb4", "Dirk Web"), ("ca-wb5", "Eva Web"), ("ca-wb6", "Finn Mobil")]
PUSERS = [("ca-wp1", "Gina Last"), ("ca-wp2", "Hugo Last"), ("ca-wp3", "Ida Last"), ("ca-wp4", "Jan Last")]
CAPS = K.CAPS
XUSERS = [(f"ca-x{i:02d}", n) for i, n in enumerate(("Gerda Gastgeberin", "Hans Zwei", "Ina Drei", "Jonas Vier", "Karla Fuenf", "Lars Sechs",
          "Mira Sieben", "Nils Acht", "Olga Neun", "Paul Zehn", "Quirin Elf", "Rosa Zwoelf", "Sami Dreizehn", "Tilda Vierzehn",
          "Bartholomaeus-Maximilian Fuenfzehn"), 1)]
XB = ("ca-xb1", "Uta Sechzehn")
PERF = {}
NB = {"proc": None, "id": None, "alive": False, "log": None}


# --- zweiter Knoten ---------------------------------------------------------------------------------------------------
def b_row(state="ok", load=0.2):
    """Registereintrag fuer Knoten B wie nach dem Koppeln (P6) - Lastmeldung haelt der Test frisch (alive_b)."""
    nid = NB["id"] or secrets.token_hex(8)
    NB["id"] = nid
    with connect() as c, c:
        c.execute("DELETE FROM horn_node WHERE name=?", (B_NAME,))
        # P6: bereit nur mit passender Version und Zertifikat ("self" = Test-Zertifikat, wie in horn_erweitern)
        c.execute("INSERT INTO horn_node (id, name, pub, builtin, url, udp, version, state, load, created, seen, cert) "
                  "VALUES (?,?,?,0,?,?,?,?,CAST(? AS JSONB),?,?,CAST(? AS JSONB))",
                  (nid, B_NAME, "dGVzdC1rbm90ZW4tYi0wMDAwMDAwMDAwMDAwMDAwMDA=", f"https://{B_NAME}:{B_PORT}", True, HN.VERSION, state,
                   json.dumps({"cpu": load, "legs": 0, "max_legs": 48, "state": state}), time.time(), time.time(),
                   json.dumps({"mode": "alpn", "state": "self"})))
    return nid


def alive_b():
    """Solange Knoten B laeuft: Lastmeldung (seen) frisch halten - wie es der Steuerkanal (P6) taete."""
    while NB["alive"]:
        if NB["proc"] is not None and NB["proc"].poll() is not None:
            NB["alive"] = False
            with connect() as c, c:
                c.execute("UPDATE horn_node SET state='getrennt' WHERE id=?", (NB["id"],))
            break
        with connect() as c, c:
            c.execute("UPDATE horn_node SET seen=? WHERE id=? AND state='ok'", (time.time(), NB["id"]))
        time.sleep(2)


def b_load(cpu, state="ok"):
    """Lastmeldung von Knoten B im Register setzen, wie sie der Steuerkanal (P6) eintruege - B hat in dieser Reihe keinen,
    alive_b haelt nur seen frisch. state "draining" = Leeren (util 1.0, nicht bereit); cpu >= horn.PENALTY = stark belastet
    (Bugs-DB 2447: dann zaehlt UDP bei der Reihenfolge nicht mehr)."""
    with connect() as c, c:                            # wie horn._store_load: Zustand auch in der Spalte state
        c.execute("UPDATE horn_node SET load=CAST(? AS JSONB), state=?, seen=? WHERE id=?",
                  (json.dumps({"cpu": cpu, "legs": 0, "max_legs": 48, "state": state}), state, time.time(), NB["id"]))


def order():
    """Namen der bereiten Knoten in der Reihenfolge von horn.ready_nodes (wie der Server, aus dem Register)."""
    with connect() as c:
        return [n["name"] for n in HN.ready_nodes(c)]


def b_ready():
    with connect() as c:
        return any(n["id"] == NB["id"] for n in HN.ready_nodes(c))


def start_b(node):
    env = {k: v for k, v in os.environ.items() if not k.startswith("HORN_") and k not in ("PYTHONPATH",)}
    env.update(HORN_MODE="node", HORN_LISTEN=f":{B_PORT}", HORN_NAME=B_NAME, HORN_TLS_SELF="1", HORN_UDP="1", HORN_ICE_IPS="127.0.0.1",
               HORN_DATA=B_STATE, HORN_SAGA_PUB=HN.saga_pub(), HORN_SAGA_ORIGIN=f"http://127.0.0.1:{K.PORT}", HORN_MAX_LEGS="48")
    NB["log"] = open(os.path.join(B_STATE, "node.log"), "a")
    NB["proc"] = subprocess.Popen([node, "node"], env=env, stdout=NB["log"], stderr=subprocess.STDOUT)
    up = K.wait(lambda: K.port_open(B_PORT), 15, 0.1)
    print("Knoten B: Saga-Schluessel", env["HORN_SAGA_PUB"][:12], flush=True)
    NB["alive"] = bool(up)
    threading.Thread(target=alive_b, daemon=True).start()
    return up


def stop_b():
    NB["alive"] = False
    p = NB["proc"]
    if p and p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
    if NB["log"]:
        NB["log"].close()
        NB["log"] = None


def b_req(m, p, body=None):
    c = http.client.HTTPSConnection("127.0.0.1", B_PORT, timeout=15, context=ssl._create_unverified_context())
    c.request(m, p, body=json.dumps(body) if body is not None else None, headers={"Content-Type": "application/json", "Host": B_NAME})
    r = c.getresponse()
    out = r.read()
    c.close()
    try:
        return r.status, json.loads(out)
    except ValueError:
        return r.status, out


def node_pid():
    return K.pids().get("node")


def drain_a(on):
    """Eingebauten Knoten leeren (SIGUSR1) bzw. wieder freigeben (SIGUSR2); Saga merkt es an der Lastmeldung (<= 5 s)."""
    pid = node_pid()
    os.kill(pid, signal.SIGUSR1 if on else signal.SIGUSR2)
    want = "draining" if on else "ok"

    def seen():
        st = HN.status()
        a = next((x for x in st if x["builtin"]), None)
        return a and (a.get("load") or {}).get("state") == want and a
    return K.wait(seen, 25, 0.2)


def cands_of(d):
    return [c["node"] for c in ((d.get("horn") or (d.get("call") or {}).get("horn") or {}).get("candidates") or [])]


# --- Ablauf -----------------------------------------------------------------------------------------------------------
def horn_raw(cid, p, body):
    """POST /horn mit Kopfzeilen -> (Status, {kopf: wert}, Body)."""
    import urllib.parse
    b = urllib.parse.urlparse(os.environ["HK_TEST_BASE"])
    c = http.client.HTTPConnection(b.hostname, b.port, timeout=30)
    c.request("POST", f"/api/calls/{cid}/horn", body=json.dumps(body), headers={"Host": A_.HOST, "Accept-Language": "de",
              "Cookie": "saga=" + p.k, "X-Saga": "1", "Content-Type": "application/json"})
    r = c.getresponse()
    raw = r.read()
    c.close()
    try:
        d = json.loads(raw)
    except ValueError:
        d = {}
    return r.status, {k.lower(): v for k, v in r.getheaders()}, d if isinstance(d, dict) else {}


def main():
    A_.cleanup()
    prev = auth.settings(fresh=True)
    keep = {k: prev.get(k) for k in ("chat_enabled", "share_group_scope", "calls")}
    auth.save_setting("chat_enabled", True)
    auth.save_setting("share_group_scope", False)
    K.flag(False)
    for u, n in USERS + BUSERS + PUSERS + XUSERS + [XB]:
        auth.create_user(u, PW, n)
    TK.ohne_einfuehrung(None, [u for u, _ in USERS + BUSERS + PUSERS + XUSERS + [XB]])   # Erste Schritte (Bugs-DB 2428)
    media, node = K.build("saga-media", "media", "SAGA_MEDIA_BIN"), K.build("gjallarhorn", "gjallarhorn", "GJALLARHORN_BIN")
    ok(f"saga-media und gjallarhorn gebaut ({bool(media)}, {bool(node)})", media and node)
    try:
        if media and node:
            run(media, node)
    finally:
        for x in A_.STREAMS:
            x.close()
        stop_b()
        K.stop()
        errs = K.log_text().count("Traceback")
        ok(f"Instanz: Serverfehler {errs}", errs == 0)
        if errs:
            print(K.log_text()[-6000:])
        for k, v in keep.items():
            if v is not None:
                auth.save_setting(k, v)
        auth._settings_cache["v"] = None
        A_.cleanup()
        with connect() as c, c:
            c.execute("DELETE FROM horn_node WHERE (builtin=1 AND name='localhost') OR name=?", (B_NAME,))
        if not all(res) and os.environ.get("STATE_DIR"):    # Protokolle fuer die Fehlersuche behalten
            for f, n in ((os.path.join(K.STATE, "server.log"), "horn-web-server.log"), (os.path.join(B_STATE, "node.log"), "horn-web-knoten-b.log")):
                if os.path.exists(f):
                    shutil.copy(f, os.path.join(os.environ["STATE_DIR"], n))
        shutil.rmtree(K.STATE, ignore_errors=True)
        shutil.rmtree(B_STATE, ignore_errors=True)
    print("PERF " + json.dumps(PERF))
    print(f"\nANRUFE-HORN-WEB {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if all(res) else 1)


def run(media, node):
    # alle Browser kommen von 127.0.0.1: mit 10 Personen (HORN_PERF) mehr als 12 Beine je Adresse
    nur = os.environ.get("HORN_WEB_NUR") == "2263"
    extra = {"HORN_MAX_PER_IP": "40"} if os.environ.get("HORN_PERF") == "1" else {}
    if nur:
        extra["HORN_UDP"] = "1"                        # 2263: Knoten mit UDP (seit 2263-4 TCP 16, UDP 25)
    t = K.start(media, node, extra or None)
    ok(f"Instanz laeuft ({t and round(t, 2)} s)", t is not None)
    # Flag calls.horn aus (frisch gestartete Instanz): Gastgeber-Funktionen gibt es nicht
    s, d = req("POST", f"/api/calls/{'0' * 32}/moderate", A_.ck(USERS[0][0]),
               {"device": "1" * 32, "target": "2" * 32, "action": "mute"})
    ok(f"moderate ohne Flag calls.horn -> 404 not available ({s}, {d})", s == 404 and isinstance(d, dict) and d.get("error") == "not available")
    K.flag(True)
    n = K.wait(K.node_ready, 25)
    ok("eingebauter Knoten bereit", n is not None)
    if not n:
        print(K.log_text()[-4000:])
        return
    if nur:
        t2263()
        return
    b_row()
    ok(f"Knoten B ({B_NAME}:{B_PORT}) gestartet, Saga-Schluessel fest (ohne Steuerkanal)", start_b(node))
    s, h = b_req("GET", "/api/session")
    ok(f"Knoten B antwortet (mode node, {s})", s == 200 and h.get("mode") == "node" and h.get("name") == B_NAME)
    server_tests()
    if os.environ.get("HORN_BROWSER") != "0":
        t2263()
        browser()
    else:
        print("SKIP Browser-Test (HORN_BROWSER=0)")


def server_tests():
    people = {u: A_.Person(u) for u, _ in USERS}
    for p in people.values():
        req("PUT", "/api/calls/caps", p.k, {"device": p.dev["id"], "caps": CAPS})
    A, B, Cc, D, E = (people[u] for u, _ in USERS)
    s, cf = req("GET", "/api/calls/config", A.k)
    ok(f"config: horn_ready ({cf.get('horn_ready')})", s == 200 and cf.get("horn_ready") is True)
    # CSP der Chat-Seite: Geraete duerfen beide Knoten ansprechen (Beine, Ereigniskanal, Messung); der Browser-Test
    # umgeht die CSP nur fuer seinen Messpunkt (AudioWorklet) - hier wird sie selbst geprueft
    time.sleep(10.5)                                   # CSP-Zusatz wird hoechstens alle 10 s neu gebaut
    c = http.client.HTTPConnection("127.0.0.1", K.PORT, timeout=15)
    c.request("GET", "/chats", headers={"Cookie": "saga=" + A.k, "Host": f"127.0.0.1:{K.PORT}"})
    r = c.getresponse()
    csp = r.getheader("Content-Security-Policy") or ""
    r.read()
    c.close()
    cs = next((x for x in csp.split(";") if x.strip().startswith("connect-src")), "")
    ok("CSP connect-src der Chat-Seite: beide Knoten (https und wss)", all(u in cs for u in (
        f"https://localhost:{K.HORN_PORT}", f"wss://localhost:{K.HORN_PORT}", f"https://{B_NAME}:{B_PORT}", f"wss://{B_NAME}:{B_PORT}")), cs)
    s, d = req("POST", "/api/chats", A.k, {"kind": "free", "members": [u for u, _ in USERS[1:]]})
    gid, cid = d["chat"]["id"], secrets.token_hex(16)
    sa = A_.Stream(A.k)
    sd = A_.Stream(D.k)
    # Bugs-DB 2447 (Entscheidung 26.11., Frage D): unter PENALTY kommen bereite Knoten mit UDP vor Knoten ohne. Hier hat
    # Knoten B UDP, der eingebaute (Tunnel-/TCP-Betrieb der Reihe) nicht - ein neuer Anruf startet also auf Knoten B.
    o = order()
    ok(f"Reihenfolge der bereiten Knoten: Knoten mit UDP zuerst (2447) ({o})", o == [B_NAME, "localhost"], o)
    s, d = req("POST", "/api/calls", A.k, {"id": cid, "chat_id": gid, "media": "video", "device": A.dev["id"], "caps": CAPS})
    k = d.get("call") or {}
    # Knoten B hat hier keinen Steuerkanal (fester Saga-Schluessel) - keine Kaskade moeglich, also nur der Knoten des Anrufs
    ok(f"Start: topo horn, auf Knoten B (UDP zuerst), nur der Knoten des Anrufs (Knoten B ohne Steuerkanal: keine Kaskade) ({cands_of(d)}), Gastgeberin host",
       s == 200 and k.get("topo") == "horn" and cands_of(d) == [B_NAME] and k.get("host") is True and k["horn"]["candidates"][0]["here"] is True)
    for p in (B, Cc):
        s, d = req("POST", f"/api/calls/{cid}/join", p.k, {"device": p.dev["id"], "role": "member", "caps": CAPS})
        ok(f"{p.uid}: Beitritt, Knoten des Anrufs zuerst ({cands_of(d)}), nicht Gastgeber", s == 200 and cands_of(d)[:1] == [B_NAME]
           and d["call"].get("host") is False)
    legs = d["call"]["legs"]
    cb = d["call"]["horn"]["candidates"][0]               # Kandidat Knoten B fuer Cc (Token fuer den UDP-Weg, TURN bei B)
    hpn_ok = all(set(x.get("hpn") or {}) == {"localhost", B_NAME} and x["hpn"][B_NAME] == x["hp"] and x["hpn"]["localhost"] != x["hp"] for x in legs)
    ok("Teilnehmerliste: hpn je Knoten (Knoten des Anrufs B = hp, eingebauter eigene Kennung)", hpn_ok, legs[0])
    tok = cb["peer"]
    ok("eigene Kennung im Kandidaten = hpn des eigenen Endpunkts", tok == next(x for x in legs if x["device"] == Cc.dev["id"])["hpn"][B_NAME])
    pu = K.payload(cb["tokens"].get("both") or "x.e30.x")
    ok("Knoten B meldet UDP: Kandidat udp, Token fuer den UDP-Weg (both, udp_ok)", cb["udp"] is True and pu.get("role") == "both" and pu.get("udp_ok") is True, pu)
    s, x = b_req("POST", "/api/sfu/turn", {"token": cb["tokens"]["video"]})
    ok(f"Knoten B prueft das Saga-Token ohne Steuerkanal (TURN-Zugang {s})", s == 200 and x.get("username"), x)
    # P9: ein anderer Knoten nur, wenn eine Kaskade moeglich ist (beide mit Steuerkanal) - Knoten B hat hier keinen
    s, d = req("POST", f"/api/calls/{cid}/horn", B.k, {"device": B.dev["id"], "node": "localhost"})
    ok(f"Wechsel auf den eingebauten Knoten (Knoten des Anrufs B ohne Steuerkanal, keine Kaskade), solange B bereit ist -> 409 ({s})", s == 409)
    s, d = req("POST", f"/api/calls/{cid}/horn", B.k, {"device": B.dev["id"], "avoid": [B_NAME]})
    c0 = (d.get("horn") or {}).get("candidates") or []
    ok(f"avoid=[Knoten B]: Kandidat der eingebaute, noch nicht 'hier' ({[(c['node'], c['here']) for c in c0]})",
       s == 200 and [c["node"] for c in c0] == ["localhost"] and c0[0]["here"] is False and c0[0]["url"] == f"https://localhost:{K.HORN_PORT}")
    pb = K.payload(c0[0]["tokens"]["audio"])
    ok("eingebauter ohne UDP: Kandidat ohne udp, kein Token fuer den UDP-Weg", c0[0]["udp"] is False and "both" not in c0[0]["tokens"], c0[0]["tokens"].keys())
    ok("Token fuer den eingebauten: anderer Knoten, eigene Kennungen", pb["node"] == "localhost" and pb["peer_ref"] == c0[0]["peer"]
       and pb["peer_ref"] == next(x for x in legs if x["device"] == B.dev["id"])["hpn"]["localhost"])
    s, d = req("POST", f"/api/calls/{cid}/horn", B.k, {"device": B.dev["id"], "node": "localhost", "avoid": [B_NAME]})
    ok(f"mit avoid: Endpunkt auf dem eingebauten eingetragen ({s})", s == 200 and cands_of(d) == ["localhost"])
    with connect() as c:
        nodes = dict(c.execute("SELECT device, node FROM chat_call_leg WHERE call_id=? AND state='active'", (cid,)).fetchall())
    ok("Register: B auf dem eingebauten, die anderen auf Knoten B", nodes[B.dev["id"]] != NB["id"] and nodes[B.dev["id"]]
       and nodes[A.dev["id"]] == NB["id"] and nodes[Cc.dev["id"]] == NB["id"], nodes)
    s, d = req("POST", f"/api/calls/{cid}/horn", Cc.k, {"device": Cc.dev["id"]})
    ok(f"ein Geraet gewechselt: Knoten des Anrufs bleibt der mit den meisten ({cands_of(d)})", cands_of(d)[:1] == [B_NAME])
    # Leeren des Knotens des Anrufs (B): Saga bietet den eingebauten an (dort ist schon jemand -> 'hier'). B hat keinen
    # Steuerkanal - der Test traegt die Lastmeldung draining ein, wie sie der Steuerkanal eintruege (b_load)
    b_load(0.2, "draining")
    ok("Knoten B (Knoten des Anrufs) meldet draining (Register), nicht mehr bereit", not b_ready(), order())
    s, d = req("POST", f"/api/calls/{cid}/horn", Cc.k, {"device": Cc.dev["id"]})
    c1 = (d.get("horn") or {}).get("candidates") or []
    ok(f"waehrend des Leerens: Kandidat der eingebaute, 'hier' ({[(c['node'], c['here']) for c in c1]})",
       [c["node"] for c in c1] == ["localhost"] and c1[0]["here"] is True)
    s, d = req("POST", f"/api/calls/{cid}/horn", Cc.k, {"device": Cc.dev["id"], "node": "localhost"})
    ok(f"Wechsel auf den eingebauten erlaubt ({s})", s == 200)
    s, d = req("POST", f"/api/calls/{cid}/join", D.k, {"device": D.dev["id"], "role": "member", "caps": CAPS})
    ok(f"Beitritt waehrend des Leerens: eingebauter Knoten ({cands_of(d)})", s == 200 and cands_of(d) == ["localhost"])
    s, d = req("POST", f"/api/calls/{cid}/horn", D.k, {"device": D.dev["id"], "node": B_NAME})
    ok(f"zurueck auf den geleerten Knoten -> 409 ({s})", s == 409)
    b_load(0.2)
    ok("Knoten B wieder bereit (Lastmeldung ok)", b_ready(), order())
    s, d = req("POST", f"/api/calls/{cid}/horn", A.k, {"device": A.dev["id"]})
    ok(f"nach dem Leeren: Knoten des Anrufs ist jetzt der mit den meisten bereiten Endpunkten (eingebauter: 3 von 4) -> {cands_of(d)}",
       cands_of(d)[:1] == ["localhost"])
    # Leeren des eingebauten Knotens (jetzt der des Anrufs) ueber den echten Weg: SIGUSR1 -> Lastmeldung draining im Register
    t0 = time.time()
    a = drain_a(True)
    PERF["leeren_bis_register_ms"] = round((time.time() - t0) * 1000)   # Datenbank (hoechstens alle 10 s); Saga selbst: naechste Lastmeldung
    ok(f"SIGUSR1: eingebauter Knoten meldet draining (im Register nach {PERF['leeren_bis_register_ms']} ms), nicht mehr bereit", a and not a["ready"], a)
    s, d = req("POST", f"/api/calls/{cid}/horn", Cc.k, {"device": Cc.dev["id"]})
    c2 = (d.get("horn") or {}).get("candidates") or []
    ok(f"waehrend des Leerens des eingebauten: Kandidat Knoten B, 'hier' (A ist dort) ({[(c['node'], c['here']) for c in c2]})",
       [c["node"] for c in c2] == [B_NAME] and c2[0]["here"] is True)
    a = drain_a(False)
    ok("SIGUSR2: eingebauter Knoten wieder bereit", a and a["ready"], a)
    # Horn-Fix: Grenze fuer /horn je Geraet -> 429 mit Retry-After (Header) und retry_after (Body), Vertrag fuer Web/Apps
    n200, st, hdr, body = 0, 0, {}, {}
    for _ in range(40):
        st, hdr, body = horn_raw(cid, A, {"device": A.dev["id"]})
        if st != 200:
            break
        n200 += 1
    ra = hdr.get("retry-after", "")
    ok(f"/horn: nach {n200} Abrufen in der Minute 429 ({st}), Retry-After {ra!r}, retry_after {body.get('retry_after')!r}",
       st == 429 and 25 <= n200 <= 30 and ra.isdigit() and 1 <= int(ra) <= 60 and body.get("retry_after") == int(ra)
       and isinstance(body.get("error"), str) and "no-store" in hdr.get("cache-control", ""), body)
    from saga import calls as CL
    with connect() as c, c:                                  # zweiter Prozess (dieser Test) sieht denselben Zaehler
        w2 = CL._rate_db(c, "horn", A.dev["id"], CL.HORN_RATE)
        w3 = CL._rate_db(c, "horn-test", secrets.token_hex(16), 2)
        w4 = CL._rate_db(c, "horn-test", "x" * 32, 1)
        c.execute("DELETE FROM horn_rate WHERE k LIKE 'horn-test|%'")
    ok(f"Grenze in der Datenbank: gilt auch fuer einen anderen Prozess (wartet {w2} s), frischer Topf frei ({w3}, {w4})",
       1 <= w2 <= 60 and w3 == 0 and w4 == 0)
    # Ereigniskanal am Knoten B (Saga-Token): Bein anlegen geht hier nicht ohne Browser - hello eines unbekannten Beins 404
    s, _ = b_req("GET", "/api/sfu/leg/0000000000000000/events")
    ok(f"Ereigniskanal: unbekanntes Bein -> 404 ({s})", s == 404)
    # --- Gastgeber: stummschalten, entfernen --------------------------------------------------------------------------
    s, d = req("POST", f"/api/calls/{cid}/moderate", B.k, {"device": B.dev["id"], "target": Cc.dev["id"], "action": "mute"})
    ok(f"stummschalten durch Nicht-Gastgeber -> 403 ({s})", s == 403)
    s, d = req("POST", f"/api/calls/{'0' * 32}/moderate", A.k, {"device": A.dev["id"], "target": D.dev["id"], "action": "mute"})
    ok(f"mit Flag: unbekannter Anruf -> 404 not found ({s})", s == 404 and isinstance(d, dict) and d.get("error") == "not found")
    s, d = req("POST", f"/api/calls/{cid}/moderate", A.k, {"device": A.dev["id"], "target": A.dev["id"], "action": "mute"})
    ok(f"sich selbst -> 400 ({s})", s == 400)
    s, d = req("POST", f"/api/calls/{cid}/moderate", A.k, {"device": A.dev["id"], "target": D.dev["id"], "action": "kick"})
    ok(f"unbekannte Aktion -> 400 ({s})", s == 400)
    m0 = sd.mark()
    s, d = req("POST", f"/api/calls/{cid}/moderate", A.k, {"device": A.dev["id"], "target": D.dev["id"], "action": "mute"})
    ev = sd.wait("call.mod", lambda x: x.get("call_id") == cid, since=m0)
    ok(f"Gastgeberin schaltet D stumm ({s}): call.mod an D mit Name", s == 200 and ev and ev["action"] == "mute" and ev["device"] == D.dev["id"]
       and ev["by"] == "Wanda Gastgeberin", ev)
    ma = sa.mark()
    s, d = req("POST", f"/api/calls/{cid}/moderate", A.k, {"device": A.dev["id"], "target": D.dev["id"], "action": "remove"})
    ev = sd.wait("call.mod", lambda x: x.get("action") == "remove", since=m0)
    ros = sa.wait("call.roster", lambda x: x.get("call_id") == cid and D.dev["id"] not in [y["device"] for y in x.get("legs") or []], since=ma)
    ok(f"Gastgeberin entfernt D ({s}): call.mod remove, Teilnehmerliste ohne D", s == 200 and ev and ros)
    with connect() as c:
        r = c.execute("SELECT state, reason FROM chat_call_leg WHERE call_id=? AND device=?", (cid, D.dev["id"])).fetchone()
    ok(f"Endpunkt von D: left/removed ({r})", tuple(r) == ("left", "removed"))
    s, d = req("POST", f"/api/calls/{cid}/join", D.k, {"device": D.dev["id"], "role": "member", "caps": CAPS})
    ok(f"D kann nicht wieder beitreten (409 removed: {s}, {d.get('join_block')})", s == 409 and d.get("join_block") == "removed")
    s, d = req("GET", f"/api/calls/{cid}", D.k)
    ok(f"Anruf-Objekt fuer D: joinable false, removed ({d['call'].get('join_block')})", not d["call"]["joinable"] and d["call"]["join_block"] == "removed")
    s, d = req("POST", f"/api/calls/{cid}/invite", A.k, {"uids": [D.uid]})
    s2, d2 = req("POST", f"/api/calls/{cid}/join", D.k, {"device": D.dev["id"], "role": "member", "caps": CAPS})
    ok(f"nach erneuter Einladung darf D wieder beitreten ({s}, {s2})", s == 200 and s2 == 200)
    req("POST", f"/api/calls/{cid}/end", A.k, {"device": A.dev["id"]})
    for p in (B, Cc, D):
        req("POST", f"/api/calls/{cid}/leave", p.k, {"device": p.dev["id"]})
    sa.close()
    sd.close()
    direct_tests(people, gid)


def direct_tests(people, gid):
    """Horn-Fix: laufender Anruf ueber Knoten -> direkt (POST /direct). Nur, wenn wirklich kein Knoten geht: bereite Knoten
    -> 409 node_ready (mit Kandidaten); alle gemieden, aber ohne Nachweis (>= 3 /horn in der Minute) -> 409; mit Nachweis
    -> 200 topo mesh, offer_to (groessere Geraete-IDs), call.topo an alle, Liste mit topo mesh, idempotent; danach kein /horn
    mehr. Mehr Geraete als die Mesh-Grenze -> 409 limit."""
    A, B, Cc, D, E = (people[u] for u, _ in USERS)
    allx = ["localhost", B_NAME]
    cid = secrets.token_hex(16)
    sa = A_.Stream(A.k)
    s, d = req("POST", "/api/calls", A.k, {"id": cid, "chat_id": gid, "media": "video", "device": A.dev["id"], "caps": CAPS})
    s2, _ = req("POST", f"/api/calls/{cid}/join", E.k, {"device": E.dev["id"], "role": "member", "caps": CAPS})
    ok(f"direkt: Anruf ueber Knoten mit 2 Geraeten ({s}, {s2}, {(d.get('call') or {}).get('topo')})", s == 200 and s2 == 200
       and d["call"]["topo"] == "horn")
    s, d = req("POST", f"/api/calls/{cid}/direct", E.k, {"device": E.dev["id"]})
    ok(f"direkt: bereite Knoten, nichts gemieden -> 409 node_ready mit Kandidaten ({s}, {d.get('horn_block')})",
       s == 409 and d.get("horn_block") == "node_ready" and cands_of({"horn": d.get("horn")}))
    s, d = req("POST", f"/api/calls/{cid}/direct", E.k, {"device": E.dev["id"], "avoid": allx})
    ok(f"direkt: alle gemieden, aber kein Nachweis des Wiederaufbaus -> 409 ({s}, {d.get('horn_block')})", s == 409 and d.get("horn_block") == "node_ready")
    for _ in range(3):
        req("POST", f"/api/calls/{cid}/horn", E.k, {"device": E.dev["id"], "avoid": allx})
    s, d = req("POST", f"/api/calls/{cid}/direct", E.k, {"device": E.dev["id"], "avoid": allx})
    with connect() as c:
        tp = c.execute("SELECT topo FROM chat_call WHERE id=?", (cid,)).fetchone()[0]
    ok(f"direkt: gefaelscht (Nachweis + alles gemieden, Knoten gesund) -> 409 node_ready, bleibt horn ({s}, {d.get('horn_block')}, {tp})",
       s == 409 and d.get("horn_block") == "node_ready" and tp == "horn")
    # echter Ausfall: eingebauter Knoten angehalten (Probe ohne pong); Knoten B hat keinen Steuerkanal (unbekannt) ->
    # zusaetzlich Zweitmeldung eines anderen Kontos noetig
    pa = node_pid()
    os.kill(pa, signal.SIGSTOP)
    try:
        s, d = req("POST", f"/api/calls/{cid}/direct", E.k, {"device": E.dev["id"], "avoid": allx})
        ok(f"direkt: Knoten A tot, Knoten B unbekannt, nur eine Meldung -> 409 node_ready ({s}, {d.get('horn_block')})",
           s == 409 and d.get("horn_block") == "node_ready")
        for _ in range(3):
            req("POST", f"/api/calls/{cid}/horn", A.k, {"device": A.dev["id"], "avoid": allx})
        m0 = sa.mark()
        s, d = req("POST", f"/api/calls/{cid}/direct", A.k, {"device": A.dev["id"], "avoid": allx})
    finally:
        os.kill(pa, signal.SIGCONT)
    want = sorted(x for x in (A.dev["id"], E.dev["id"]) if x > A.dev["id"])
    ok(f"direkt: Zweitmeldung (anderes Konto) bei totem Knoten -> 200, topo mesh, offer_to = groessere IDs ({s}, {(d.get('call') or {}).get('topo')}, {d.get('offer_to')})",
       s == 200 and d["call"]["topo"] == "mesh" and d.get("offer_to") == want, d)
    ev = sa.wait("call.topo", lambda x: x.get("call_id") == cid, since=m0)
    ros = sa.wait("call.roster", lambda x: x.get("call_id") == cid and x.get("topo") == "mesh", since=m0)
    ok(f"direkt: call.topo (why node, by A) und Liste mit topo mesh ({ev})", ev and ev.get("topo") == "mesh"
       and ev.get("why") == "node" and ev.get("by") == A.dev["id"] and ros)
    with connect() as c:
        r = c.execute("SELECT topo FROM chat_call WHERE id=?", (cid,)).fetchone()
        nn = c.execute("SELECT COUNT(*) FROM chat_call_leg WHERE call_id=? AND node IS NOT NULL", (cid,)).fetchone()[0]
    ok(f"direkt: Datenbank topo mesh, keine Knoten an den Endpunkten ({r}, {nn})", r and r[0] == "mesh" and nn == 0)
    s, d = req("POST", f"/api/calls/{cid}/direct", E.k, {"device": E.dev["id"]})
    ok(f"direkt: zweite Anfrage (anderes Geraet) idempotent 200 ({s}, offer_to {d.get('offer_to')})", s == 200 and d["call"]["topo"] == "mesh"
       and d.get("offer_to") == sorted(x for x in (A.dev["id"], E.dev["id"]) if x > E.dev["id"]))
    s, d = req("POST", f"/api/calls/{cid}/horn", E.k, {"device": E.dev["id"]})
    ok(f"direkt: danach kein /horn mehr (409, {s})", s == 409)
    req("POST", f"/api/calls/{cid}/end", A.k, {"device": A.dev["id"]})
    req("POST", f"/api/calls/{cid}/leave", E.k, {"device": E.dev["id"]})
    # Grenze: 5 Geraete mit Video (Mesh hoechstens 4)
    cid = secrets.token_hex(16)
    s, d = req("POST", "/api/calls", A.k, {"id": cid, "chat_id": gid, "media": "video", "device": A.dev["id"], "caps": CAPS})
    js = [req("POST", f"/api/calls/{cid}/join", p.k, {"device": p.dev["id"], "role": "member", "caps": CAPS})[0] for p in (B, Cc, D, E)]
    for _ in range(3):
        req("POST", f"/api/calls/{cid}/horn", D.k, {"device": D.dev["id"], "avoid": allx})
    s, d = req("POST", f"/api/calls/{cid}/direct", D.k, {"device": D.dev["id"], "avoid": allx})
    ok(f"direkt: 5 Geraete mit Video (Mesh-Grenze 4) -> 409 limit ({js}, {s}, {d.get('horn_block')}, {d.get('limit')})",
       js == [200] * 4 and s == 409 and d.get("horn_block") == "limit" and d.get("limit") == 4)
    req("POST", f"/api/calls/{cid}/end", A.k, {"device": A.dev["id"]})
    for p in (B, Cc, D, E):
        req("POST", f"/api/calls/{cid}/leave", p.k, {"device": p.dev["id"]})
    sa.close()


# --- 2.6 (Bugs-DB 2263): 16 Teilnehmende im Web, reservierte Signal-Typen ---------------------------------------------
def t2263():
    """Attrappen (Personen ohne Medien, Beitritt ueber die API) bis zur Grenze, der Browser als letzte Person; danach
    reservierte dtmf/svc-join (Vektoren tests/call_signal_reserved.json, versiegelt mit seal_for) an den Browser und die
    Kontrollfaelle - Absprache mit tests/browser_horn_16.js ueber stdin/stdout."""
    import queue
    js = os.path.join(APP, "tests", "browser_horn_16.js")
    pw = os.environ.get("PLAYWRIGHT") or "/opt/npm-tools/node_modules/playwright"
    if not shutil.which("node") or not os.path.exists(pw):
        ok("2263: node und Playwright vorhanden", False)
        return
    vorher = os.environ.get("HX_VORHER") == "1"
    V = json.load(open(os.path.join(APP, "tests", "call_signal_reserved.json"), encoding="utf-8"))
    xs = [A_.Person(u) for u, _ in XUSERS]
    for p in xs:
        req("PUT", "/api/calls/caps", p.k, {"device": p.dev["id"], "caps": CAPS})
    K.flag(True, horn_video=16, horn_audio=16)         # Admin senkt die Grenze auf 16 (UDP 25, TCP 12 bleibt 12)
    env = dict(os.environ, SAGA_BASE=f"http://127.0.0.1:{K.PORT}", SAGA_USER=XB[0], SAGA_PASS=PW, PLAYWRIGHT=pw,
               PLAYWRIGHT_BROWSERS_PATH=os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"), PW_CHANNEL="chromium",
               SHOTS=os.environ.get("SHOTS") or os.path.join(os.environ.get("STATE_DIR") or K.STATE, "shots"))
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        env.pop(k, None)
    pr = subprocess.Popen(["node", js], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    q, out = queue.Queue(), []

    def pump():
        for ln in pr.stdout:
            ln = ln.rstrip("\n")
            out.append(ln)
            print("  [16] " + ln, flush=True)
            q.put(ln)
        q.put(None)
    threading.Thread(target=pump, daemon=True).start()

    def wait_for(word, t=240):
        end = time.time() + t
        while time.time() < end:
            try:
                ln = q.get(timeout=max(0.1, end - time.time()))
            except queue.Empty:
                break
            if ln is None:
                return None
            if ln.split(" ")[0] == word:
                return ln.split(" ")[1:]
        return None

    def tell(ln):
        try:
            pr.stdin.write(ln + "\n")
            pr.stdin.flush()
        except (BrokenPipeError, OSError):
            pass

    def from_browser(cid, dev, to, after):
        """Signale des Browsers an die Attrappe to (Klartext-Bodys) seit seq after."""
        with connect() as c:
            rows = c.execute("SELECT seq, sealed FROM chat_call_signal WHERE call_id=? AND from_device=? AND to_device=? AND seq>? ORDER BY seq",
                             (cid, dev, to.dev["id"], after)).fetchall()
        got = []
        for _, sealed in rows:
            for fn in (A_.C.open_signal, getattr(A_.C, "open_signal_v2", None)):
                try:
                    got.append(json.loads(fn(sealed, to.dev["enc_pk"], to.dev["enc_sk"])[0]))
                    break
                except Exception:  # noqa: BLE001 - andere Fassung probieren
                    continue
        return got

    cid = None

    def seq_now(cid):
        with connect() as c:
            return c.execute("SELECT COALESCE(MAX(seq), 0) FROM chat_call_signal WHERE call_id=?", (cid,)).fetchone()[0]

    try:
        r = wait_for("BEREIT", 180)
        ok("2263: Browser angemeldet, Chat-Geraet da", bool(r and r[0]), r)
        if not (r and r[0]):
            return
        bdev = r[0]
        with connect() as c:
            enc = c.execute("SELECT enc_pub FROM chat_device WHERE id=?", (bdev,)).fetchone()
        bw = type("BW", (), {"uid": XB[0]})()
        bdevs = [{"id": bdev, "enc_pk": A_.C.unb64(enc[0], 32)}] if enc else []
        s, d = req("POST", "/api/chats", xs[0].k, {"kind": "free", "members": [u for u, _ in XUSERS[1:]] + [XB[0]]})
        gid, cid = d["chat"]["id"], secrets.token_hex(16)
        s, d = req("POST", "/api/calls", xs[0].k, {"id": cid, "chat_id": gid, "media": "video", "device": xs[0].dev["id"], "caps": CAPS})
        k = d.get("call") or {}
        lim = int(k.get("limit") or 0)
        # 2447: Knoten mit UDP zuerst - im ganzen Lauf Knoten B, mit HORN_WEB_NUR=2263 der eingebaute (dort HORN_UDP=1).
        # Die Grenze unterscheidet die Wege nicht mehr (seit 2263-4 TCP 16 und UDP 25, Admin 16), deshalb der Knoten selbst
        want = "localhost" if NB["proc"] is None else B_NAME
        cu = (((d.get("call") or {}).get("horn") or {}).get("candidates") or [{}])[0]
        ok(f"2263: Gruppenanruf ueber den Knoten mit UDP ({cu.get('node')}, udp {cu.get('udp')}), Grenze vom Server {lim} (Admin 16)",
           s == 200 and k.get("topo") == "horn" and lim == 16 and cu.get("node") == want and cu.get("udp") is True,
           {"s": s, "topo": k.get("topo"), "limit": lim, "nodes": cands_of(d)})
        bad = []
        for p in xs[1:lim - 1]:
            s, d = req("POST", f"/api/calls/{cid}/join", p.k, {"device": p.dev["id"], "role": "member", "caps": CAPS})
            if s != 200:
                bad.append((p.uid, s, d.get("join_block")))
        with connect() as c:
            n = c.execute("SELECT COUNT(*) FROM chat_call_leg WHERE call_id=? AND state='active'", (cid,)).fetchone()[0]
        ok(f"2263: {lim - 1} Attrappen im Anruf ({n})", not bad and n == lim - 1, bad)
        people = xs[:lim - 1]
        tell(f"CALL {cid} {lim}")
        if wait_for("DRIN", 180) is None:
            ok("2263: Browser beigetreten (DRIN)", False)
            return
        with connect() as c:
            legs = {x[0]: x[1] for x in c.execute("SELECT device, state FROM chat_call_leg WHERE call_id=?", (cid,)).fetchall()}
        ok(f"2263: Browser als {lim}. Endpunkt aktiv ({sum(1 for v in legs.values() if v == 'active')} aktiv)",
           legs.get(bdev) == "active" and sum(1 for v in legs.values() if v == "active") == lim)
        # --- reservierte Typen: alle 'ignore'-Faelle (Mesh- und Knoten-Bodys) von zwei Attrappen; dazu ein svc-join, der
        # wie eine Uebernahme dieses Browsers aussieht (ready + replaces = Browser-Geraet, mic/cam aus)
        x1, x2, x3 = people[1], people[2], people[3]
        ign = [c["body"] for c in V["cases"] if c["expect"] == "ignore"]
        ign.append({"t": "svc-join", "svc": "bridge", "label": "Telefon", "ready": True, "replaces": bdev, "mic": False, "cam": False,
                    "hp": ["p-00000000000000ff"], "ask_mute": True})
        mark = seq_now(cid)
        sent = []
        for i, b in enumerate(ign):
            frm = x1 if i % 2 == 0 else x2
            s, d = req("POST", f"/api/calls/{cid}/signal", frm.k, {"device": frm.dev["id"], "signals":
                       A_.seal_for(frm, frm.dev, cid, bw, bdevs, json.dumps(b, separators=(",", ":"), ensure_ascii=False))})
            sent.append(s)
        ok(f"2263: {len(ign)} reservierte Signale (dtmf/svc-join, auch mit Zusatzfeldern) versiegelt zugestellt ({set(sent)})",
           len(ign) >= 9 and all(x == 200 for x in sent), sent)
        tell(f"STILL {x1.dev['id']} {x2.dev['id']}")
        if wait_for("GEPRUEFT", 60) is None:
            ok("2263: Browser hat die stille Runde geprueft", False)
            return
        back = from_browser(cid, bdev, x1, mark) + from_browser(cid, bdev, x2, mark)
        ok("2263: keine Antwort auf dtmf/svc-join (keine fkey-ack fuer die fkey-aehnlichen Felder, kein bye)",
           not any(b.get("t") == "fkey-ack" and b.get("s") == "0123456789abcdef" for b in back) and not any(b.get("t") == "bye" for b in back),
           [b.get("t") for b in back])
        with connect() as c:
            st = c.execute("SELECT state FROM chat_call_leg WHERE call_id=? AND device=?", (cid, bdev)).fetchone()
            cs = c.execute("SELECT state FROM chat_call WHERE id=?", (cid,)).fetchone()
        ok(f"2263: Browser bleibt im Anruf ({st and st[0]}), Anruf laeuft ({cs and cs[0]})", st and st[0] == "active" and cs and cs[0] != "ended")
        # --- Kontrollfaelle: state mic:false (x1), state-Vektor (x3), echter fkey mit denselben Feldern wie dtmf-zusatzfeld (x1),
        # fkey-ack-Vektor ok:true (nichts) und ok:false (Nachforderung -> der Browser schickt seinen neuesten Schluessel)
        mark2 = seq_now(cid)
        ctl = {c["name"]: c["body"] for c in V["cases"] if c["expect"] == "handle" and c["ctx"] == "horn"}
        key = base64.b64encode(secrets.token_bytes(32)).decode()
        plan = [(x1, {"t": "state", "mic": False, "cam": False, "screen": False}), (x3, ctl["horn-state-kontrolle"]),
                (x1, {"t": "fkey", "n": 3, "kid": 3, "key": key, "s": "0123456789abcdef"}), (x1, ctl["horn-fkey-ack-kontrolle"]),
                (x2, {"t": "fkey-ack", "n": 0, "s": "00000000000000aa", "ok": False})]
        for frm, b in plan:
            req("POST", f"/api/calls/{cid}/signal", frm.k, {"device": frm.dev["id"], "signals":
                A_.seal_for(frm, frm.dev, cid, bw, bdevs, json.dumps(b, separators=(",", ":")))})
        tell(f"KONTROLLE {x1.dev['id']} {x3.dev['id']}")
        got1 = got2 = []
        end = time.time() + 12
        while time.time() < end:
            got1, got2 = from_browser(cid, bdev, x1, mark2), from_browser(cid, bdev, x2, mark2)
            if any(b.get("t") == "fkey-ack" and b.get("s") == "0123456789abcdef" and b.get("ok") is True for b in got1) and any(b.get("t") == "fkey" for b in got2):
                break
            time.sleep(0.5)
        ok("2263 Kontrolle: echter fkey (gleiche Felder wie im dtmf) -> fkey-ack ok:true an den Absender",
           any(b.get("t") == "fkey-ack" and b.get("s") == "0123456789abcdef" and b.get("ok") is True for b in got1), [b.get("t") for b in got1])
        ok("2263 Kontrolle: fkey-ack ok:false -> Browser schickt seinen neuesten Schluessel nach",
           any(b.get("t") == "fkey" for b in got2), [b.get("t") for b in got2])
        wait_for("FERTIG", 120)
    finally:
        try:
            pr.wait(timeout=60)
        except subprocess.TimeoutExpired:
            pr.kill()
        for ln in out:
            if not vorher and (ln.startswith("OK  ") or ln.startswith("FAIL")):
                res.append(ln.startswith("OK"))
        ok(f"2263: Browser-Skript lief durch (rc {pr.returncode})", pr.returncode == 0)
        K.flag(True)                                   # Grenze wieder ab Werk
        if cid:
            req("POST", f"/api/calls/{cid}/end", xs[0].k, {"device": xs[0].dev["id"]})


def browser():
    js = os.path.join(APP, "tests", "browser_horn_web.js")
    pw = os.environ.get("PLAYWRIGHT") or "/opt/npm-tools/node_modules/playwright"
    if not shutil.which("node") or not os.path.exists(pw):
        ok("Browser-Test: node und Playwright vorhanden", False)
        return
    users = BUSERS + (PUSERS if os.environ.get("HORN_PERF") == "1" else [])
    # Der Browser-Teil prueft Start ueber ICE-TCP am eingebauten und make-before-break beim Leeren auf Knoten B ueber UDP.
    # Bugs-DB 2447: ab PENALTY zaehlt UDP bei der Reihenfolge nicht mehr - Knoten B meldet dafuer eine hohe Last (unter
    # FULL, also bereit), so startet der Anruf auf dem freien eingebauten Knoten
    b_load(round(HN.PENALTY + 0.05, 2))
    o = order()
    ok(f"Reihenfolge: Knoten B ueber PENALTY ({HN.PENALTY}) -> eingebauter zuerst, B bleibt bereit ({o})", o == ["localhost", B_NAME], o)
    env = dict(os.environ, SAGA_BASE=f"http://127.0.0.1:{K.PORT}", SAGA_USERS=",".join(u for u, _ in users), SAGA_PASS=PW,
               NODE_A_PID=str(node_pid() or ""), NODE_B_PID=str(NB["proc"].pid), NODE_B=B_NAME, PLAYWRIGHT=pw,
               PLAYWRIGHT_BROWSERS_PATH=os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"), PW_CHANNEL="chromium",
               SHOTS=os.environ.get("SHOTS") or os.path.join(os.environ.get("STATE_DIR") or K.STATE, "shots"))
    for k in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
        env.pop(k, None)
    logf = os.path.join(os.environ.get("STATE_DIR") or K.STATE, "browser_horn_web.log")
    with open(logf, "w") as lf:                        # laufend mitschreiben (bricht der Lauf ab, bleibt das Protokoll)
        try:
            rc = subprocess.run(["node", js], env=env, stdout=lf, stderr=subprocess.STDOUT, timeout=int(os.environ.get("HORN_WEB_TIMEOUT") or 1300)).returncode
        except subprocess.TimeoutExpired:
            rc = -1
    out = open(logf, encoding="utf-8", errors="replace").read()
    print(out[-20000:], flush=True)
    for ln in out.splitlines():
        if ln.startswith("OK  ") or ln.startswith("FAIL"):
            res.append(ln.startswith("OK"))
        if ln.startswith("PERF "):
            try:
                PERF["browser"] = json.loads(ln[5:])
            except ValueError:
                pass
    ok(f"Browser-Test lief durch (rc {rc})", rc == 0)
    a = node_pid()
    ok(f"eingebauter Knoten laeuft noch bzw. wieder (PID {a})", a is not None)


if __name__ == "__main__":
    main()
