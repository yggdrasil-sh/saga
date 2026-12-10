"""Gedaechtnis-Archiv: Client-Zerleger (2675, tools/claude-code/saga_archiv.py, docs/MEMORY.md 15.2).

Nur synthetische Sitzungen (hier erzeugt, Format wie Claude-Code-JSONL, Inhalte erfunden). Prueft: Austauschpaare (Nutzer-
Eingabe + Antwort, Werkzeugaufrufe, Ausgaben bis zur naechsten Eingabe), uebersprungen werden thinking, isSidechain, isMeta,
attachment, api-request-blob, data-flow-records, system und reine Huellen (system-reminder, task-notification); lange
Ausgaben auf Kopf und Ende; Ausgaben der Gedaechtnis-Werkzeuge nur als Vermerk; sensible Quellen (.env) ganz ersetzt;
Geheimnisse im Befehl geschwaerzt; Anfragen geteilt (Paare, Bytes); datei(): Koerper (kanal, sitzung, projekt aus
hooks.json, zweig, client), Umleitung/tee in Passwortdateien, grosse einzeilige Ausgaben (grob
kuerzen, dann filtern), Bloecke unter der Grenze des Servers, Groesse wie gesendet (UTF-8), Bloecke und Bytes je Paar
begrenzt, abgelehnte Paare uebersprungen (Stapel halbieren, Ratenlimit mit Retry-After), Hook gibt die Pipes sofort frei, Stand-Datei (unveraendert -> nichts, gewachsen -> letztes Paar + neue), --trocken ohne Senden und
ohne Inhalte in der Ausgabe; hook: nur Hauptsitzungen unter ~/.claude/projects, ungueltig -> sofort exit 0; nur
Standardbibliothek. Kein Server noetig.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_archiv_zerlegen.py"""
import ast
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CDIR = os.path.join(HERE, "..", "tools", "claude-code")
CLIENT = os.path.join(CDIR, "saga_archiv.py")
res = []
SID = "0f0e0d0c-0000-4000-8000-00000000a001"
GEHEIM = "ghp_" + "Q7r2" * 9


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:400], flush=True)


def modul():
    sys.path.insert(0, CDIR)
    sp = importlib.util.spec_from_file_location("saga_archiv_t", CLIENT)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def ts(i):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(1796000000 + i * 60)) + ".000Z"


def L(typ, i, **kw):
    d = {"type": typ, "sessionId": SID, "uuid": f"u-{i}", "timestamp": ts(i), "cwd": "/arbeit/beispiel/projekt-a",
         "gitBranch": "main", "isSidechain": False}
    d.update(kw)
    return json.dumps(d, ensure_ascii=False)


def U(i, content, **kw):
    return L("user", i, message={"role": "user", "content": content}, **kw)


def A(i, blocks, **kw):
    return L("assistant", i, message={"role": "assistant", "content": blocks}, **kw)


def sitzung():
    lang = "\n".join(f"Ausgabezeile {k:03d} vom Testlauf" for k in range(1, 201))
    return [
        json.dumps({"type": "permission-mode", "sessionId": SID, "permissionMode": "default"}),
        U(0, "<system-reminder>\nNur Systemtext fuer das Modell\n</system-reminder>"),
        U(1, "Wie viele Tabellen legt die Migration an?"),
        A(2, [{"type": "thinking", "thinking": "GEDANKE-NICHT-ARCHIVIEREN", "signature": "x"},
              {"type": "text", "text": "Ich schaue nach."},
              {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": f"export GH_TOKEN={GEHEIM} && grep -c CREATE db.py"}}]),
        U(3, [{"type": "tool_result", "tool_use_id": "t1", "content": lang}]),
        A(4, [{"type": "tool_use", "id": "t2", "name": "Read", "input": {"file_path": "/arbeit/beispiel/projekt-a/.env"}}]),
        U(5, [{"type": "tool_result", "tool_use_id": "t2", "content": "DB_PASSWORD=ENV-INHALT-GEHEIM\n"}]),
        A(6, [{"type": "tool_use", "id": "t3", "name": "mcp__saga__recall", "input": {"text": "Migration"}}]),
        U(7, [{"type": "tool_result", "tool_use_id": "t3", "content": [{"type": "text", "text": "ERINNERUNG-ECHO Inhalt"}]}]),
        A(8, [{"type": "text", "text": "Drei Tabellen."}]),
        L("attachment", 9, attachment={"type": "hook", "content": "ANHANG-INHALT"}),
        L("api-request-blob", 10, message={"content": [{"type": "text", "text": "BLOB-INHALT"}]}),
        L("data-flow-records", 11, records=["FLUSS-INHALT"]),
        L("system", 12, content="SYSTEM-INHALT"),
        U(13, "Meta-Zeile", isMeta=True),
        A(14, [{"type": "text", "text": "SUBAGENT-INHALT"}], isSidechain=True),
        U(15, "<task-notification>\n<task-id>abc</task-id>\n<status>completed</status>\n</task-notification>"),
        U(16, [{"type": "text", "text": "<system-reminder>\nx\n</system-reminder>\nUnd wie heisst die dritte?"}]),
        A(17, [{"type": "tool_use", "id": "t4", "name": "Edit", "input": {"file_path": "db.py", "old_string": "alt", "new_string": "neu"}},
               {"type": "tool_use", "id": "t5", "name": "Grep", "input": {"pattern": "mem_archiv", "path": "saga"}}]),
        U(18, [{"type": "tool_result", "tool_use_id": "t4", "content": "ok"},
               {"type": "tool_result", "tool_use_id": "t5", "is_error": True, "content": [{"type": "image", "source": {}}]}]),
        A(19, [{"type": "text", "text": "mem_archiv_sperre."}]),
        "kein json {",
    ]


def pruefung_2675(cl):
    """2675 Pruefung: parallele Aufrufe mit Bezug, Schreiben in sensible Dateien, Passwort-Werkzeuge, filtern vor dem Kuerzen."""
    pw = "Sommer" + "2026" + "!x"
    zl = [
        U(0, "Bitte einrichten"),
        A(1, [{"type": "tool_use", "id": "p1", "name": "Bash", "input": {"command": "cat .env"}},
              {"type": "tool_use", "id": "p2", "name": "Bash", "input": {"command": "ls"}},
              {"type": "tool_use", "id": "p3", "name": "Write", "input": {"file_path": "/home/x/.netrc",
                                                                          "content": f"machine h login bob password {pw}\n"}},
              {"type": "tool_use", "id": "p4", "name": "Bash", "input": {"command": "bw get password forge"}},
              {"type": "tool_use", "id": "p5", "name": "Edit", "input": {"file_path": "/arbeit/app/.env.local", "old_string": "A=1",
                                                                         "new_string": f"SMTP_PASS={pw}"}},
              {"type": "tool_use", "id": "p6", "name": "mcp__x__speichern", "input": {"payload": json.dumps({"password": pw})}}]),
        U(2, [{"type": "tool_result", "tool_use_id": "p2", "content": "a.txt"},
              {"type": "tool_result", "tool_use_id": "p1", "content": f"SMTP_PASS={pw}"},
              {"type": "tool_result", "tool_use_id": "p3", "content": "ok"},
              {"type": "tool_result", "tool_use_id": "p4", "content": pw},
              {"type": "tool_result", "tool_use_id": "p5", "content": "ok"},
              {"type": "tool_result", "tool_use_id": "p6", "content": "gespeichert"}]),
    ]
    meta, paare = cl.zerlegen(zl)
    bl = paare[0]["bloecke"]
    alles = json.dumps(paare, ensure_ascii=False)
    ok("2675: kein Klartext-Passwort aus parallelen Aufrufen, Write/Edit auf sensible Dateien, bw get, JSON in JSON",
       pw not in alles, alles[:300])
    w = [b for b in bl if b["art"] == "werkzeug"]
    e = [b for b in bl if b["art"] == "ergebnis"]
    ok("2675: Werkzeugaufrufe mit id, Ergebnisse mit bezug (tool_use_id)", [b.get("id") for b in w] == ["p1", "p2", "p3", "p4", "p5", "p6"]
       and [b.get("bezug") for b in e] == ["p2", "p1", "p3", "p4", "p5", "p6"], (w, e))
    ok("2675: Ergebnis von ls bleibt, das von cat .env und bw get ist ersetzt", e[0]["text"] == "a.txt" and e[1]["text"] == "[GEHEIM:datei]"
       and e[3]["text"] == "[GEHEIM:datei]", e)
    ok("2675: Write ~/.netrc und Edit .env.local nur mit Pfad", w[2]["text"] == "/home/x/.netrc\n[GEHEIM:datei]"
       and w[4]["text"] == "/arbeit/app/.env.local\n[GEHEIM:datei]", (w[2], w[4]))
    gh = "gh" + "p_" + "Kc9d" * 9
    t = cl.werkzeug_text("Bash", {"command": "echo " + "x" * 960 + " " + gh})
    ok("2675: Bash-Befehl erst gefiltert, dann gekuerzt (Token an der Kuerzung)", gh[:8] not in t and "[GEHEIM:" in t, t[-60:])
    t = cl.werkzeug_text("Bash", {"command": "x" * 975 + " --token=" + "Zk81jdQ" * 6})
    ok("2675: --token an der Kuerzung", "Zk81jdQ" not in t, t[-40:])
    t = cl.werkzeug_text("mcp__x__y", {"a": "x" * 470, "api_key": "pLIix6ME" * 5})
    ok("2675: JSON an der Kuerzung, keine halbe Marke", "pLIix6ME" not in t and t.endswith("[GEHEIM:wert] […]"), t[-60:])
    eing = [{"type": "tool_use", "id": "q1", "name": "Bash", "input": {"command": "x" * 2000 + " && security find-generic-password -s s -w"}}]
    m2, p2 = cl.zerlegen([U(0, "a"), A(1, eing), U(2, [{"type": "tool_result", "tool_use_id": "q1", "content": pw}])])
    ok("2675: sensibler Befehl hinter der Kuerzung erkannt (Pruefung an der ganzen Eingabe)", pw not in json.dumps(p2), p2)



def pruefung_runde3(cl):
    """2675 dritte Runde: Schreiben in Passwortdateien per Bash, grosse einzeilige Ausgaben (grob kuerzen vor dem Filtern),
    Bloecke weit unter der Grenze des Servers."""
    pw = "Sommer" + "2026" + "!y"
    zl = [U(0, "Passwort ablegen"),
          A(1, [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": f"echo '{pw}' | sudo tee /etc/restic/pw"}},
                {"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": f"cat > ~/.netrc <<EOF\nmachine h login b password {pw}\nEOF"}}]),
          U(2, [{"type": "tool_result", "tool_use_id": "t1", "content": pw}, {"type": "tool_result", "tool_use_id": "t2", "content": ""}])]
    meta, paare = cl.zerlegen(zl)
    w = [b for b in paare[0]["bloecke"] if b["art"] == "werkzeug"]
    ok("Runde 3: tee/Umleitung in Passwortdatei -> nur das Ziel, Ausgabe ersetzt", pw not in json.dumps(paare)
       and w[0]["text"] == "/etc/restic/pw\n[GEHEIM:datei]" and w[1]["text"] == "~/.netrc\n[GEHEIM:datei]", w)
    gross = "mysql x " * 400_000 + " -p" + pw                 # 3,2 MB in einer Zeile (Hook darf nicht haengen)
    zl = [U(0, "gross"), A(1, [{"type": "tool_use", "id": "g1", "name": "Bash", "input": {"command": "cat log"}}]),
          U(2, [{"type": "tool_result", "tool_use_id": "g1", "content": gross}])]
    t0 = time.perf_counter()
    meta, paare = cl.zerlegen(zl)
    dt = time.perf_counter() - t0
    erg = [b for b in paare[0]["bloecke"] if b["art"] == "ergebnis"][0]["text"]
    ok(f"Runde 3: 3,2 MB einzeilige Ausgabe in {dt * 1000:.0f} ms (< 2000), gekuerzt, Passwort am Ende weg",
       dt < 2.0 and len(erg) <= cl.VOR["ergebnis"] + 100 and pw not in erg and "gekürzt" in erg, (dt, len(erg), erg[-80:]))
    grenze = {"nutzer": 100_000, "text": 100_000, "werkzeug": 20_000, "ergebnis": 20_000}   # BLOCK_MAX des Servers
    zl = [U(0, "n" * 300_000), A(1, [{"type": "text", "text": "t" * 300_000},
                                     {"type": "tool_use", "id": "h1", "name": "Write", "input": {"file_path": "/x/a.txt", "content": "w" * 300_000}}]),
          U(2, [{"type": "tool_result", "tool_use_id": "h1", "content": "e" * 300_000}])]
    meta, paare = cl.zerlegen(zl)
    ok("Runde 3: jeder Block weit unter der Grenze des Servers (Referenz-Client)",
       all(len(b["text"]) <= grenze[b["art"]] // 2 for b in paare[0]["bloecke"]), [(b["art"], len(b["text"])) for b in paare[0]["bloecke"]])


def pruefung_runde4(cl, tmp):
    """2675 vierte Runde: Groesse wie gesendet (UTF-8), Bloecke und Bytes je Paar unter den Grenzen des Servers, abgelehnte
    Paare blockieren die Datei nicht."""
    import urllib.error
    satz = "\u042d\u0442\u043e \u043f\u0440\u0438\u043c\u0435\u0440 \u043e\u0442\u0432\u0435\u0442\u0430 \u043e \u0441\u0435\u0440\u0432\u0435\u0440\u0435. "
    zl = []
    for i in range(200):
        zl += [U(2 * i, f"\u0412\u043e\u043f\u0440\u043e\u0441 {i}"), A(2 * i + 1, [{"type": "text", "text": satz * 1300}])]
    meta, paare = cl.zerlegen(zl)
    pfad = os.path.join(tmp, "kyrillisch.jsonl")
    with open(pfad, "w") as f:
        f.write("\n".join(zl) + "\n")
    koerper = []
    z = cl.datei(pfad, sender=lambda b: koerper.append(b) or {"ok": True})
    gr = [len(cl._bytes(b)) for b in koerper]
    ok("Runde 4: kyrillische Sitzung - jeder Koerper (wie gesendet) <= BATCH_BYTES + 4 KB und < 2 MB",
       len(koerper) >= 2 and max(gr) <= cl.BATCH_BYTES + 4096 and max(gr) < 2 * 1024 * 1024 and z.get("paare") == 200
       and sum(len(b["paare"]) for b in koerper) == 200, (gr, z))
    ok("Runde 4: _post sendet dieselbe Form wie gemessen (ensure_ascii=False)",
       "_bytes(body)" in open(cl.__file__, encoding="utf-8").read() and cl._bytes({"a": "\u044f"}) == '{"a": "\u044f"}'.encode())
    # 250 Werkzeugaufrufe in einem Paar -> 501 Bloecke; Grenze des Servers 400
    teile = [{"type": "tool_use", "id": f"w{i}", "name": "Bash", "input": {"command": f"echo {i}"}} for i in range(250)]
    erg = [{"type": "tool_result", "tool_use_id": f"w{i}", "content": f"ausgabe {i}"} for i in range(250)]
    meta, paare = cl.zerlegen([U(0, "viele Aufrufe"), A(1, teile), U(2, erg)])
    bl = paare[0]["bloecke"]
    vermerk = [b for b in bl if "Blöcke ausgelassen" in b["text"]]
    ok("Runde 4: 501 Bloecke -> hoechstens 400 (Kopf 200, Vermerk, Ende 199)",
       len(bl) == 400 and bl[0] == {"art": "nutzer", "text": "viele Aufrufe"} and len(vermerk) == 1 and bl[200] is vermerk[0]
       and "102 Blöcke ausgelassen" in vermerk[0]["text"] and bl[-1]["text"] == "ausgabe 249" and meta["ausgelassen"] == 102,
       (len(bl), vermerk, meta.get("ausgelassen")))
    # ein Paar mit vielen grossen Bloecken (ueber 2 MB) -> unter PAAR_BYTES
    dicke = [{"type": "text", "text": f"{i} " + "\u0436" * 39000} for i in range(60)]
    meta, paare = cl.zerlegen([U(0, "dick"), A(1, dicke)])
    n = len(cl._bytes(paare[0]))
    ok("Runde 4: Paar mit 4,7 MB -> unter PAAR_BYTES, Anfang und Ende bleiben",
       n <= cl.PAAR_BYTES + 1024 and paare[0]["bloecke"][0]["art"] == "nutzer" and paare[0]["bloecke"][-1]["text"].startswith("59 ")
       and any("Blöcke ausgelassen" in b["text"] for b in paare[0]["bloecke"]), n)
    # Server lehnt ein Paar ab (413): einzeln nachsenden, das eine ueberspringen, Stand speichern
    pfad = os.path.join(tmp, "abgelehnt.jsonl")
    with open(pfad, "w") as f:
        f.write("\n".join(U(2 * i, f"Frage {i}") + "\n" + A(2 * i + 1, [{"type": "text", "text": f"Antwort {i}"}]) for i in range(5)) + "\n")
    angekommen, versuche = [], [0]

    def sender(b):
        versuche[0] += 1
        if any(p["nr"] == 2 for p in b["paare"]):
            raise urllib.error.HTTPError("http://x", 413, "zu gross", {}, None)
        angekommen.extend(p["nr"] for p in b["paare"])
        return {"ok": True}
    stand = {}
    z = cl.datei(pfad, stand=stand, sender=sender)
    ok("Runde 4: abgelehntes Paar uebersprungen und gemeldet, die anderen angekommen, Stand gespeichert",
       sorted(angekommen) == [0, 1, 3, 4] and z.get("uebersprungen") == 1 and os.path.realpath(pfad) in stand
       and "1 Paare abgelehnt" in open(cl.LOG, encoding="utf-8").read(), (angekommen, z))
    ok("Runde 4: Log nennt nur Nummern, keine Inhalte", "Frage 2" not in open(cl.LOG, encoding="utf-8").read())
    stand = {}
    try:
        cl.datei(pfad, stand=stand, sender=lambda b: (_ for _ in ()).throw(urllib.error.HTTPError("http://x", 400, "x", {}, None)))
        fehler = None
    except RuntimeError as ex:
        fehler = ex
    ok("Runde 4: alle abgelehnt -> Fehler, Stand bleibt (naechster Lauf versucht es erneut)", fehler is not None and not stand, (fehler, stand))
    stand = {}
    try:
        cl.datei(pfad, stand=stand, sender=lambda b: (_ for _ in ()).throw(urllib.error.HTTPError("http://x", 503, "x", {}, None)))
        fehler = None
    except urllib.error.HTTPError as ex:
        fehler = ex
    ok("Runde 4: 503 (voruebergehend) -> Fehler, Stand bleibt", fehler is not None and fehler.code == 503 and not stand)
    # Runde 5: 60 Paare, eines abgelehnt, Ratenlimit 30/min wie der Server: halbieren statt einzeln, 429 einmal abwarten
    pfad = os.path.join(tmp, "rate.jsonl")
    with open(pfad, "w") as f:
        f.write("\n".join(U(2 * i, f"Frage {i}") + "\n" + A(2 * i + 1, [{"type": "text", "text": f"Antwort {i}"}]) for i in range(60)) + "\n")
    uhr = [0.0]
    geschlafen = []

    class Server:
        def __init__(self, erst429=0):
            self.t, self.abgelegt, self.anfragen, self.erst429 = [], set(), 0, erst429

        def __call__(self, b):
            self.anfragen += 1
            self.t = [x for x in self.t if uhr[0] - x < 60]
            if self.erst429 > 0 or len(self.t) >= 30:
                self.erst429 -= 1
                raise urllib.error.HTTPError("http://x", 429, "rate", {"Retry-After": "7"}, None)
            self.t.append(uhr[0])
            if any(p["nr"] == 45 for p in b["paare"]):
                raise urllib.error.HTTPError("http://x", 400, "bad", {}, None)
            self.abgelegt.update(p["nr"] for p in b["paare"])
            return {"neu": len(b["paare"])}

    def schlafen(sek):
        geschlafen.append(sek)
        uhr[0] += sek
    alt = cl._schlafen
    cl._schlafen = schlafen
    try:
        srv, stand = Server(erst429=1), {}
        z = cl.datei(pfad, stand=stand, sender=srv)
        ok("Runde 5: 60 Paare, eines abgelehnt, Ratenlimit 30/min -> Stand gespeichert, genau 1 uebersprungen, 59 abgelegt, "
           "einmal Retry-After (7 s) abgewartet, wenige Anfragen (halbieren)",
           z.get("uebersprungen") == 1 and os.path.realpath(pfad) in stand and len(srv.abgelegt) == 59 and geschlafen == [7.0]
           and srv.anfragen <= 16, (z, len(srv.abgelegt), geschlafen, srv.anfragen))
        srv, stand = Server(erst429=2), {}
        try:
            cl.datei(pfad, stand=stand, sender=srv)
            fehler = None
        except urllib.error.HTTPError as ex:
            fehler = ex
        ok("Runde 5: zweites 429 hintereinander -> Fehler, Stand bleibt", fehler is not None and fehler.code == 429 and not stand)
        ok("Runde 5: Retry-After begrenzt (fehlt -> 60 s, 3600 -> 60 s, 0 -> 1 s)",
           cl._warten(urllib.error.HTTPError("u", 429, "r", {}, None)) == 60
           and cl._warten(urllib.error.HTTPError("u", 429, "r", {"Retry-After": "3600"}, None)) == 60
           and cl._warten(urllib.error.HTTPError("u", 429, "r", {"Retry-After": "0"}, None)) == 1)
    finally:
        cl._schlafen = alt
    src = open(cl.__file__, encoding="utf-8").read()
    ok("Runde 5: Hook-Logzeile nennt uebersprungen und ausgelassen", "uebersprungen, " in src and "Bloecke ausgelassen" in src)
    # 5b: das abgekoppelte Hook-Kind gibt die Pipes sofort frei (stdin/stdout/stderr auf /dev/null), auch wenn der Server
    # langsam antwortet; eigenes HOME im Temp-Ordner (nie das echte ~/.claude)
    import http.server
    import threading

    class Langsam(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            time.sleep(3)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Langsam)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    home = tempfile.mkdtemp(prefix="hook-home-")
    proj = os.path.join(home, ".claude", "projects", "x")
    os.makedirs(proj)
    os.makedirs(os.path.join(home, ".config", "saga"))
    url = f"http://127.0.0.1:{srv.server_port}"
    with open(os.path.join(home, ".config", "saga", "hooks.json"), "w") as f:
        json.dump({"url": url, "token": "sga_" + "x" * 40}, f)
    tp = os.path.join(proj, "s.jsonl")
    with open(tp, "w") as f:
        f.write(U(0, "Hallo Frage") + "\n" + A(1, [{"type": "text", "text": "Antwort"}]) + "\n")
    tf = os.path.join(home, "tok")
    with open(tf, "w") as f:
        f.write("sga_" + "x" * 40)
    os.chmod(tf, 0o600)
    env = dict(os.environ, HOME=home, SAGA_URL=url, SAGA_TOKEN_FILE=tf)
    t0 = time.monotonic()
    p = subprocess.Popen([sys.executable, cl.__file__, "hook"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, env=env)
    p.stdin.write(json.dumps({"transcript_path": tp}).encode())
    p.stdin.close()
    p.wait(timeout=10)
    p.stdout.read()
    p.stderr.read()
    dt = time.monotonic() - t0
    for _ in range(50):                                   # der Upload kam an (der langsame Weg wurde wirklich genommen)
        if os.path.exists(os.path.join(home, ".cache", "saga-archiv.log")):
            break
        time.sleep(0.1)
    log_ = os.path.join(home, ".cache", "saga-archiv.log")
    ok(f"Runde 5b: Hook gibt die Pipes sofort frei (EOF nach {dt:.2f} s < 0,5 s, Server antwortet erst nach 3 s), Upload kam an",
       dt < 0.5 and os.path.exists(log_) and "hook: 1 Paare" in open(log_, encoding="utf-8").read(), dt)
    srv.shutdown()


def main():
    cl = modul()
    import saga_hooks
    tmp = tempfile.mkdtemp(prefix="archiv-zerl-")
    cl.STAND, cl.LOG = os.path.join(tmp, "stand.json"), os.path.join(tmp, "archiv.log")
    cl.PROJEKTE = os.path.join(tmp, "projects")
    saga_hooks.CONFIG = os.path.join(tmp, "hooks.json")
    with open(saga_hooks.CONFIG, "w") as f:
        json.dump({"url": "http://127.0.0.1:9", "projects": {"/arbeit/beispiel": "Beispiel"}}, f)
    meta, paare = cl.zerlegen(sitzung())
    alles = json.dumps(paare, ensure_ascii=False)
    ok("Meta: Sitzung, Ordner, Zweig", meta["sitzung"] == SID and meta["cwd"] == "/arbeit/beispiel/projekt-a" and meta["zweig"] == "main", meta)
    ok("zwei Austauschpaare (Huellen, Meta, Sub-Agent beginnen keins)", len(paare) == 2, [p["bloecke"][0] for p in paare])
    p1, p2 = paare[0], paare[1]
    ok("Paar 1 beginnt mit der Nutzer-Eingabe", p1["bloecke"][0] == {"art": "nutzer", "text": "Wie viele Tabellen legt die Migration an?"})
    ok("Paar 2: Huelle vor der Eingabe entfernt", p2["bloecke"][0] == {"art": "nutzer", "text": "Und wie heisst die dritte?"}, p2["bloecke"][0])
    ok("Reihenfolge und Zeit", p1["nr"] < p2["nr"] and p1["zeit"] < p2["zeit"] and abs(p1["zeit"] - (1796000000 + 60)) < 1)
    for s in ("GEDANKE-NICHT-ARCHIVIEREN", "ANHANG-INHALT", "BLOB-INHALT", "FLUSS-INHALT", "SYSTEM-INHALT", "Meta-Zeile",
              "SUBAGENT-INHALT", "Nur Systemtext", "task-id"):
        ok(f"uebersprungen: {s}", s not in alles)
    arten = [b["art"] for b in p1["bloecke"]]
    ok("Paar 1: nutzer, text, werkzeug, ergebnis, werkzeug, ergebnis, werkzeug, ergebnis, text",
       arten == ["nutzer", "text", "werkzeug", "ergebnis", "werkzeug", "ergebnis", "werkzeug", "ergebnis", "text"], arten)
    bash = p1["bloecke"][2]
    ok("Werkzeug mit Name, Befehl, Geheimnis geschwaerzt", bash.get("name") == "Bash" and GEHEIM not in bash["text"]
       and "[GEHEIM:github]" in bash["text"] and "grep -c CREATE db.py" in bash["text"], bash)
    aus = p1["bloecke"][3]["text"]
    ok("lange Ausgabe: Kopf, Vermerk, Ende; Mitte weg", "Ausgabezeile 001" in aus and "Ausgabezeile 200" in aus and "gekürzt" in aus
       and "Ausgabezeile 100" not in aus and len(aus) <= cl.VOR["ergebnis"] + 80, len(aus))
    ok(".env gelesen -> Ausgabe ganz ersetzt", p1["bloecke"][5]["text"] == "[GEHEIM:datei]" and "ENV-INHALT" not in alles)
    ok("recall-Ausgabe nur als Vermerk", p1["bloecke"][7]["text"] == cl.ECHO_TEXT and "ERINNERUNG-ECHO" not in alles)
    ok("Schwaerzungen gezaehlt", meta["geschwaerzt"] >= 2, meta["geschwaerzt"])
    a2 = {b.get("name"): b["text"] for b in p2["bloecke"] if b["art"] == "werkzeug"}
    ok("Edit und Grep als kurzer Text", a2.get("Edit") == "db.py\n- alt\n+ neu" and a2.get("Grep") == "mem_archiv saga", a2)
    erg = [b["text"] for b in p2["bloecke"] if b["art"] == "ergebnis"]
    ok("Fehler-Ausgabe mit Bild", erg == ["ok", "Fehler: [Bild]"], erg)
    ok("ist_echo", cl.ist_echo("mcp__saga__wake") and cl.ist_echo("mcp__anderer__recall") and not cl.ist_echo("mcp__saga__get_page")
       and not cl.ist_echo("recall"))
    # --- kopf_ende, stapel ----------------------------------------------------------------------------------------------------
    s = "x" * 10000
    k = cl.kopf_ende(s, 1000)
    ok("kopf_ende ohne Zeilen: Zeichengrenzen", len(k) < 1100 and k.startswith("x" * 600) and "gekürzt" in k, len(k))
    ok("kopf_ende kurz: unveraendert", cl.kopf_ende("abc", 10) == "abc")
    viele = [{"nr": i, "zeit": 1.0, "bloecke": [{"art": "nutzer", "text": "a"}]} for i in range(450)]
    st = cl.stapel(viele)
    ok("stapel: hoechstens 200 Paare je Anfrage", [len(x) for x in st] == [200, 200, 50])
    dick = [{"nr": i, "zeit": 1.0, "bloecke": [{"art": "text", "text": "y" * 40000}]} for i in range(80)]
    st = cl.stapel(dick)
    ok("stapel: unter 1,5 MB je Anfrage", len(st) >= 3 and all(len(json.dumps(x).encode()) <= cl.BATCH_BYTES for x in st), [len(x) for x in st])
    # --- datei(), Stand, trocken --------------------------------------------------------------------------------------------
    pdir = os.path.join(cl.PROJEKTE, "-arbeit-beispiel-projekt-a")
    os.makedirs(os.path.join(pdir, SID, "subagents"))
    pfad = os.path.join(pdir, SID + ".jsonl")
    with open(pfad, "w") as f:
        f.write("\n".join(sitzung()) + "\n")
    gesendet = []

    def sender(b):
        gesendet.append(b)
        return {"ok": True}
    z = cl.datei(pfad, sender=sender)
    ok("datei: ein Koerper mit kanal, sitzung, projekt (hooks.json), zweig, client",
       len(gesendet) == 1 and gesendet[0]["kanal"] == "claude-code" and gesendet[0]["sitzung"] == SID and gesendet[0]["projekt"] == "Beispiel"
       and gesendet[0]["zweig"] == "main" and gesendet[0]["client"] == cl.CLIENT and len(gesendet[0]["paare"]) == 2, gesendet[:1] and
       {k: v for k, v in gesendet[0].items() if k != "paare"})
    ok("datei: Zahlen", z.get("paare") == 2 and z.get("antworten") == 1, z)
    gesendet.clear()
    z = cl.datei(pfad, sender=sender)
    ok("datei unveraendert: nichts gesendet", z == {"datei": "unveraendert"} and not gesendet, z)
    with open(pfad, "a") as f:
        f.write(U(30, "Dritte Frage zum Archiv") + "\n" + A(31, [{"type": "text", "text": "Antwort drei"}]) + "\n")
    z = cl.datei(pfad, sender=sender)
    nrs = [p["nr"] for p in gesendet[0]["paare"]] if gesendet else []
    ok("datei gewachsen: letztes Paar erneut + neues", nrs == [p2["nr"], p2["nr"] + 1], nrs)
    gesendet.clear()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cl.main(["datei", pfad, "--trocken"])
    out = buf.getvalue()
    d = json.loads(out)
    ok("--trocken: nichts gesendet, nur Zahlen", rc == 0 and not gesendet and d.get("paare") == 3 and set(d) <= {"paare", "bloecke", "zeichen", "geschwaerzt"}
       and "Tabellen" not in out, out)
    ok("Log ohne Inhalte", not os.path.exists(cl.LOG) or "Tabellen" not in open(cl.LOG).read())
    # --- hook-Pfade -----------------------------------------------------------------------------------------------------------
    sub = os.path.join(pdir, SID, "subagents", "agent-1.jsonl")
    open(sub, "w").close()
    ok("hook: Hauptsitzung erlaubt", cl._pfad_ok(pfad))
    ok("hook: Sub-Agent, anderer Ort, keine .jsonl abgelehnt", not cl._pfad_ok(sub) and not cl._pfad_ok("/tmp/x.jsonl")
       and not cl._pfad_ok(pfad[:-6] + ".txt") and not cl._pfad_ok(None) and not cl._pfad_ok(os.path.join(cl.PROJEKTE, "..", "x.jsonl")))
    e = {k: v for k, v in os.environ.items() if not k.startswith("SAGA_")}
    e.update(HOME=tmp, PATH="/usr/bin:/bin")
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, "-I", CLIENT, "hook"], input=json.dumps({"transcript_path": "/etc/passwd"}), capture_output=True,
                       text=True, timeout=20, env=e)
    ok("hook mit ungueltigem Pfad: exit 0, keine Ausgabe, schnell", p.returncode == 0 and not p.stdout and time.monotonic() - t0 < 5, (p.returncode, p.stdout, p.stderr))
    src = open(CLIENT).read()
    mods = {n.names[0].name.split(".")[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import)}
    mods |= {n.module.split(".")[0] for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom) and n.module}
    ok("nur Standardbibliothek (+ saga_hooks)", mods - {"saga_hooks"} <= set(sys.stdlib_module_names), mods - set(sys.stdlib_module_names))
    ok("richtet keinen Hook ein (schreibt nie settings.json)", "settings.json" not in src.replace("~/.claude/settings", ""))
    pruefung_2675(cl)
    pruefung_runde3(cl)
    pruefung_runde4(cl, tmp)
    print(f"\nArchiv-Zerleger {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
