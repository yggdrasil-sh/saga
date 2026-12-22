"""Einbetten bei abgelehnten Stuecken (3954), Frist bei troepfelndem Endpunkt (2586), kleiner Stapel (3957): Ollama antwortet 413, wenn ein Text nicht in EINEN Batch passt (num_batch).

Prueft (alles synthetisch, Fake-Ollama tests/fakeai.py auf MEM_FAKE_PORT, Test-Konten hk-test-a/-b):
- _embed_http (Ollama) schickt options num_ctx/num_batch 8192; der OpenAI-Weg bleibt ohne options.
- Archiv: ein zu langes Stueck unter 16 normalen: alle normalen bekommen einen Vektor (je Konto, B bleibt unberuehrt), das lange
  wird gekuerzt (413x) bzw. uebersprungen (413z); ein zweiter Lauf stoesst nicht erneut an (keine Endlosschleife), ein geaendertes
  Stueck wird wieder versucht; HTTP 400 auf alles -> Fehler statt Ueberspringen.
- Endpunkt down / 500 / Zeitlimit: nichts wird uebersprungen, ein spaeterer Lauf holt alles nach.
- mem_vec (sync): ein langes Gedaechtnis-Stueck blockiert die anderen nicht.
- Log ohne Inhalte.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_einbetten_413.py"""
import base64
import contextlib
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

if os.environ.get("SAGA_SANDBOX", "").strip() == "1":
    os.environ["SAGA_SANDBOX_ALLOW"] = ",".join([x for x in [os.environ.get("SAGA_SANDBOX_ALLOW", "").strip()] if x])

import db  # noqa: E402

db.wait_ready()
import auth  # noqa: E402
from saga import api_struct, apitok, memory, memory_archiv as MA  # noqa: E402
from saga import memory_archiv_embed as E  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
B_URL = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080")
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc if "BASE_URL" in os.environ else None
FP = int(os.environ.get("MEM_FAKE_PORT", "8905"))
A, B = "hk-test-a", "hk-test-b"
res = []
NOW = time.time()
LANG = "Port 48213 Knoten 7 Schluessel 0xAB12CD34; " * 100         # ~4300 Zeichen, synthetisch
GEHEIM_WORT = "Zebrastreifenwort"


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:500], flush=True)


def pg(sql, args=()):
    with db.connect() as c, c:
        return c.execute(sql, args).fetchall()


def cookie(uid):
    from itsdangerous import TimestampSigner
    s = TimestampSigner(os.environ["SESSION_SECRET"])
    return s.sign(base64.b64encode(json.dumps({"uid": uid, "sec_at": int(time.time())}).encode())).decode()


def req(m, p, b=None, uid=None):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if HOST:
        h["Host"] = HOST
    if uid:
        h["Cookie"] = "saga=" + cookie(uid)
        h["X-Saga"] = "1"
    data = json.dumps(b).encode() if b is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(B_URL + p, data=data, method=m, headers=h), timeout=60) as r:
            body, st = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, st = e.read(), e.code
    try:
        return st, json.loads(body or b"null")
    except ValueError:
        return st, {}


def fake(path, b=None):
    m = "POST" if b is not None else "GET"
    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{FP}{path}", data=json.dumps(b).encode() if b is not None else None,
                                                       method=m), timeout=10) as r:
        return json.loads(r.read())


def cfg(model, provider="ollama", url=None, **kw):
    v = {"enabled": True, "provider": provider, "url": url or f"http://127.0.0.1:{FP}" + ("/v1" if provider == "openai" else ""),
         "model": model, "api_key": "", "keep_alive": "30m", "timeout": 5, "query_timeout_ms": 1200, "pinned": ["127.0.0.1"]}
    v.update(kw)
    return v


def lege(uid, texte, tag):
    """Stuecke ohne Vektor anlegen -> ids."""
    ids = []
    with db.connect() as c, c:
        MA.setzen(c, uid, True)
        sid = c.execute("INSERT INTO mem_archiv_sitzung (uid, kanal, sitzung, beginn, ende, angelegt, geaendert) VALUES (?,?,?,?,?,?,?) RETURNING id",
                        (uid, "claude-code", "e413-" + tag, NOW, NOW, NOW, NOW)).fetchone()[0]
        for i, t in enumerate(texte):
            ids.append(c.execute("INSERT INTO mem_archiv (uid, sitzung_id, kanal, projekt, nr, teil, zeit, paar_hash, text, text_hash, angelegt) "
                                 "VALUES (?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
                                 (uid, sid, "claude-code", "", i, 0, NOW - i, f"{tag}-{i}", t, memory.text_hash(t), NOW)).fetchone()[0])
    return ids


def offen(uid):
    return pg("SELECT count(*) FROM mem_archiv WHERE uid=? AND vec IS NULL", (uid,))[0][0]


def lauf(uid, ec):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        n = E.einbetten(uid, ec=ec)
    return n, buf.getvalue()


def aufraeumen():
    for u in (A, B):
        pg("DELETE FROM mem_archiv WHERE uid=?", (u,))
        pg("DELETE FROM mem_archiv_sitzung WHERE uid=?", (u,))
        pg("DELETE FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (u,))
    E._skip.clear()


def p_options():
    fake("/_reset", {})
    ec = cfg("fake-embed-413")
    m = memory._embed_http(["hallo welt eins"], ec, 5.0)
    last = fake("/_last")
    j = (last.get("json") or last.get("body") or last)
    opt = j.get("options") if isinstance(j, dict) else None
    ok("Ollama: options num_ctx/num_batch kommen an", m.shape == (1, 256) and opt == {"num_ctx": 8192, "num_batch": 8192}, last)
    memory._embed_http(["hallo welt eins"], cfg("fake-embed", "openai"), 5.0)
    last = fake("/_last")
    ok("OpenAI-Weg bleibt ohne options", "options" not in json.dumps(last), last)
    fake("/_reset", {})
    m = memory._embed_http(["x" * 2500 + " wort"], ec, 5.0)
    ok("langer Text (> 512 Tokens-Schaetzung) laeuft mit options durch (kein 413)", m.shape[0] == 1 and fake("/_count")["embed_413"] == 0)


def p_archiv():
    aufraeumen()
    normal = [f"Normales Stueck {i} {GEHEIM_WORT} Thema{i}" for i in range(15)]
    texte = normal[:7] + [LANG] + normal[7:]
    ids = lege(A, texte, "a")
    idsb = lege(B, ["Stueck von Konto B eins", "Stueck von Konto B zwei"], "b")
    ec = cfg("fake-embed-413x")                      # lehnt > 3000 Zeichen ab, egal welche options: kuerzen
    fake("/_reset", {})
    n, log = lauf(A, ec)
    lang_id = ids[7]
    ok("413x: 15 normale + 1 gekuerztes eingebettet", n == 16 and offen(A) == 0, (n, offen(A)))
    ok("Konto B unberuehrt (kein Vektor)", offen(B) == len(idsb))
    ok("Log nur Zahlen, ohne Inhalte", "1 gekuerzt" in log and "0 uebersprungen" in log and GEHEIM_WORT not in log and "48213" not in log, log)
    ok("gekuerztes Stueck hat Vektor des Modells", pg("SELECT model, length(vec) FROM mem_archiv WHERE id=?", (lang_id,))[0] == ("fake-embed-413x", 512))
    # Pruefer: nach dem Halbieren gehoert jeder Vektor zu seinem eigenen Text (keine Verschiebung der Reihenfolge)
    import numpy as np
    falsch = []
    for i, t in zip(ids, texte):
        v = np.frombuffer(pg("SELECT vec FROM mem_archiv WHERE id=?", (i,))[0][0], dtype="<f2").astype(np.float32)
        soll = memory.embed([t if i != lang_id else t[:memory.EMBED_KUERZ]], ec)[0]
        if float(np.dot(v, soll)) < 0.999:
            falsch.append(i)
    ok("Vektoren nach dem Halbieren den richtigen Stuecken zugeordnet (auch das gekuerzte)", not falsch, falsch)
    # nur kuerzen reicht nicht: 413z lehnt alles > 150 Zeichen ab (auch gekuerzt) -> uebersprungen
    pg("UPDATE mem_archiv SET vec=NULL, bits=NULL, model='' WHERE uid=?", (A,))
    ec = cfg("fake-embed-413z")
    fake("/_reset", {})
    n, log = lauf(A, ec)
    c1 = fake("/_count")["embed"]
    ok("413z: 15 normale eingebettet, das lange uebersprungen, Lauf endet", n == 15 and offen(A) == 1 and "1 uebersprungen" in log, (n, offen(A), log))
    ok("uebersprungenes Stueck ist das lange", pg("SELECT vec IS NULL FROM mem_archiv WHERE id=?", (lang_id,))[0][0] is True)
    n, log = lauf(A, ec)
    c2 = fake("/_count")["embed"]
    ok("zweiter Lauf: keine neuen Aufrufe, kein Stillstand", n == 0 and c2 == c1 and log == "", (n, c1, c2, log))
    # Text geaendert -> wieder versucht (kurz genug)
    kurz = "Jetzt kurz Thema9999"
    pg("UPDATE mem_archiv SET text=?, text_hash=? WHERE id=?", (kurz, memory.text_hash(kurz), lang_id))
    n, log = lauf(A, ec)
    ok("geaendertes Stueck wird wieder versucht und eingebettet", n == 1 and offen(A) == 0, (n, log))
    # Alles abgelehnt (400 auf jeden Aufruf): Fehler, nichts uebersprungen
    pg("UPDATE mem_archiv SET vec=NULL, bits=NULL, model='' WHERE uid=?", (A,))
    E._skip.clear()
    try:
        lauf(A, cfg("fake-embed-400"))
        ok("400 auf alles: EmbedError statt Ueberspringen", False)
    except memory.EmbedError as ex:
        ok("400 auf alles: EmbedError statt Ueberspringen", ex.code == "http" and not E._skip.get(A), (ex.code, E._skip))
    ok("nach 400-Fehler bleiben alle offen", offen(A) == 16)
    # Konto B mit demselben Modell: bekommt seine Vektoren, A ist nicht betroffen
    n, _ = lauf(B, cfg("fake-embed-413"))
    ok("Konto B wird eigenstaendig eingebettet", n == 2 and offen(B) == 0 and offen(A) == 16, (n, offen(A), offen(B)))


def p_ausfall():
    aufraeumen()
    E.TIMEOUT = 1.5                                  # Gesamtfrist je Stapel (sonst 60 s)
    lege(A, [f"Stueck {i} Wort{i}" for i in range(5)] + [LANG], "d")
    for modell, was in (("fake-embed-500", "HTTP 500"), ("fake-embed-slow", "Zeitlimit")):
        ec = cfg(modell, timeout=2)
        try:
            lauf(A, ec)
            ok(f"{was}: EmbedError", False)
        except memory.EmbedError as ex:
            ok(f"{was}: EmbedError ({ex.code}), nichts uebersprungen", not E._skip.get(A) and offen(A) == 6, (ex.code, E._skip))
    try:
        lauf(A, cfg("fake-embed", url="http://127.0.0.1:1"))
        ok("Endpunkt down: EmbedError", False)
    except memory.EmbedError as ex:
        ok(f"Endpunkt down: EmbedError ({ex.code}), nichts uebersprungen", not E._skip.get(A) and offen(A) == 6, (ex.code, E._skip))
    n, _ = lauf(A, cfg("fake-embed-413"))
    ok("spaeterer Lauf holt alles nach (auch das lange, dank options)", n == 6 and offen(A) == 0, (n, offen(A)))


def p_memvec():
    aufraeumen()
    TA = apitok.Tok(10 ** 9 + 3954, A, "e413", "sga_e413", apitok.SCOPES, None, None)
    auth.save_setting("ai_embed", cfg("fake-embed-413x"))
    memory.forget()
    time.sleep(5.4)
    props = [{"name": "Inhalt", "type": "text"}, {"name": "Projekt", "type": "select", "options": ["Beispiel"]},
             {"name": "Art", "type": "select", "options": ["Erkenntnis"]}, {"name": "Wichtigkeit", "type": "number"}]
    dbid = api_struct.database_create(TA, {"title": "Erinnerungen (Test 3954)", "properties": props})[1]["id"]
    st, d = req("PUT", "/api/account/memory", {"db": dbid}, uid=A)
    ok("Gedaechtnis gebunden", st == 200, (st, d))
    for i in range(5):
        memory.remember(A, {"titel": f"Kurze Erinnerung {i}", "inhalt": f"Inhalt {i} Thema{i}", "projekt": "Beispiel", "art": "Erkenntnis", "wichtigkeit": 5}, TA)
    st, d = memory.remember(A, {"titel": "Lange Erinnerung", "inhalt": "Platzhalter lang", "projekt": "Beispiel", "art": "Erkenntnis", "wichtigkeit": 5}, TA)
    pr = pg("SELECT props FROM note WHERE id=?", (d["id"],))[0][0]
    pr = pr if isinstance(pr, str) else json.dumps(pr)
    pg("UPDATE note SET props=? WHERE id=?", (pr.replace("Platzhalter lang", LANG), d["id"]))      # laenger als das Eingabelimit der API (2000)
    pg("DELETE FROM mem_vec WHERE uid=?", (A,))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r = memory.sync(A)
    n = pg("SELECT count(*) FROM mem_vec WHERE uid=?", (A,))[0][0]
    ok("mem_vec: lange Erinnerung (413x) wird gekuerzt eingebettet, alle 6 haben Vektor", n == 6 and r["embedded"] == 6 and r["failed"] == 0, (n, r, buf.getvalue()))
    ok("mem_vec: Log ohne Inhalte", "Zebra" not in buf.getvalue() and "48213" not in buf.getvalue() and "1 gekuerzt" in buf.getvalue(), buf.getvalue())
    pg("DELETE FROM mem_vec WHERE uid=?", (A,))
    auth.save_setting("ai_embed", cfg("fake-embed-413z"))
    memory.forget()
    time.sleep(5.4)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r = memory.sync(A)
    n = pg("SELECT count(*) FROM mem_vec WHERE uid=?", (A,))[0][0]
    ok("mem_vec: das lange wird uebersprungen, die 5 anderen laufen", r["embedded"] == 5 and r["failed"] == 0 and "1 uebersprungen" in buf.getvalue()
       and "Zebra" not in buf.getvalue(), (n, r, buf.getvalue()))     # n nicht gezaehlt: der Server-Abgleich im Hintergrund kann dazwischenfunken
    pg("DELETE FROM note WHERE id=?", (dbid,))


def troepfel(teil):
    """Endpunkt, der alle 0,2 s ein Byte schickt - im Antwortkopf bzw. im Antworttext. -> (port, stop)."""
    srv = socket.create_server(("127.0.0.1", 0))
    ende = threading.Event()

    def bedienen(c):
        try:
            c.recv(65536)
            if teil == "kopf":
                c.sendall(b"HTTP/1.1 200 OK\r\nX-Lang: ")
            else:
                c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: 1000\r\n\r\n")
            for _ in range(60):                      # hoechstens 12 s
                if ende.wait(0.2):
                    break
                c.sendall(b"a")
        except OSError:
            pass
        finally:
            c.close()

    def annehmen():
        while not ende.is_set():
            try:
                c, _ = srv.accept()
            except OSError:
                return
            threading.Thread(target=bedienen, args=(c,), daemon=True).start()
    threading.Thread(target=annehmen, daemon=True).start()

    def stop():
        ende.set()
        srv.close()
    return srv.getsockname()[1], stop


def p_frist():
    """2586: ein troepfelnder Endpunkt belegt einen Platz nur bis zur Frist."""
    for teil in ("kopf", "text"):
        port, stop = troepfel(teil)
        ec = cfg("fake-embed", "openai", url=f"http://127.0.0.1:{port}/v1")
        try:
            t0 = time.monotonic()
            try:
                memory._embed_http(["hallo"], ec, 1.0)
                code = "ok"
            except memory.EmbedError as ex:
                code = ex.code
            d = time.monotonic() - t0
            ok(f"troepfelnder {teil}: der Aufruf selbst endet an der Frist (timeout)", code == "timeout" and d < 2.5, (code, round(d, 2)))
            # alle 4 Plaetze belegen, danach muss ein guter Endpunkt wieder durchkommen
            fehler = []

            def einer():
                try:
                    memory.embed(["x"], ec, timeout=1.0)
                except memory.EmbedError as ex:
                    fehler.append(ex.code)
            ts = [threading.Thread(target=einer) for _ in range(memory.EMBED_WORKERS)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
            time.sleep(0.5)
            try:
                memory.embed(["x"], cfg("fake-embed", "openai"), timeout=2.0)
                frei = True
            except memory.EmbedError as ex:
                frei = ex.code
            ok(f"troepfelnder {teil}: nach der Frist sind die Plaetze wieder frei", fehler == ["timeout"] * 4 and frei is True, (fehler, frei))
        finally:
            stop()
    memory._embed_http(["hallo"], cfg("fake-embed", "openai"), 5.0)
    ok("normaler Endpunkt danach unveraendert", True)
    p_frist_verbindung()


def p_frist_verbindung():
    """4258: Namensaufloesung und Verbindungsaufbau bekommen nur die Restzeit der Gesamtfrist (netguard.frist)."""
    import httpcore
    from saga import netguard
    alt_res, alt_con = netguard.resolve, httpcore.SyncBackend.connect_tcp
    zeiten = []

    def res_(host, port, timeout=netguard.DNS_TIMEOUT):
        zeiten.append(("dns", timeout))
        time.sleep(0.4)
        return [(2, 1, 6, "", ("127.0.0.1", port)), (2, 1, 6, "", ("127.0.0.2", port))]

    def con_(self, host, port, timeout=None, **kw):
        zeiten.append(("tcp", timeout))
        time.sleep(0.4)
        raise httpcore.ConnectError("nichts da")

    def lauf():
        zeiten.clear()
        try:
            netguard.GuardBackend(lambda *a: True).connect_tcp("frist.example", 443, timeout=5.0)
        except (httpcore.ConnectError, httpcore.ConnectTimeout) as ex:
            return type(ex).__name__
    netguard.resolve, httpcore.SyncBackend.connect_tcp = res_, con_
    try:
        with netguard.frist(1.0):
            art = lauf()
        t_ = [z for _, z in zeiten]
        ok("Frist: Aufloesung und jede Adresse bekommen nur die Restzeit", len(t_) == 3 and t_[0] <= 1.0 and t_[1] <= 0.65
           and t_[2] <= 0.25, zeiten)
        with netguard.frist(0.3):
            art = lauf()
        ok("Frist abgelaufen: keine weitere Verbindung, ConnectTimeout", art == "ConnectTimeout" and [a for a, _ in zeiten] == ["dns"],
           (art, zeiten))
        lauf()
        ok("ohne Frist unveraendert: Zeitlimit des Clients je Adresse", [z for _, z in zeiten] == [netguard.DNS_TIMEOUT, 5.0, 5.0], zeiten)
    finally:
        netguard.resolve, httpcore.SyncBackend.connect_tcp = alt_res, alt_con


def p_kleiner_stapel():
    """3957: ein kleiner Stapel, der ganz abgelehnt wird, loescht keinen Fehler und meldet ihn."""
    aufraeumen()
    TA = apitok.Tok(10 ** 9 + 3957, A, "e3957", "sga_e3957", apitok.SCOPES, None, None)
    auth.save_setting("ai_embed", cfg("fake-embed"))
    memory.forget()
    time.sleep(5.4)
    props = [{"name": "Inhalt", "type": "text"}, {"name": "Art", "type": "select", "options": ["Erkenntnis"]},
             {"name": "Wichtigkeit", "type": "number"}]
    dbid = api_struct.database_create(TA, {"title": "Erinnerungen (Test 3957)", "properties": props})[1]["id"]
    st, d = req("PUT", "/api/account/memory", {"db": dbid}, uid=A)
    ok("Gedaechtnis gebunden", st == 200, (st, d))
    rid = memory.remember(A, {"titel": "Eine Zeile", "inhalt": "Inhalt", "art": "Erkenntnis", "wichtigkeit": 5}, TA)[1]["id"]
    time.sleep(6)                                    # Abgleich des Servers abwarten
    pg("DELETE FROM mem_vec WHERE uid=?", (A,))
    memory._errors.clear()
    with contextlib.redirect_stdout(io.StringIO()):
        r = memory.sync(A, ids=[rid], c_embed=cfg("fake-embed-400"))
    ok("1 Zeile, alles 400: status.error gesetzt", r["embedded"] == 0 and "400" in (memory.last_error(A) or ""), (r, memory.last_error(A)))
    ok("1 Zeile, alles 400, Probe scheitert: als gescheitert gezaehlt (4258)", r["failed"] == 1, r)
    memory._note_error(A, memory.EmbedError("unreachable"))
    with contextlib.redirect_stdout(io.StringIO()):
        memory.sync(A, ids=[rid], c_embed=cfg("fake-embed-400"))
    ok("gemeldeter Fehler wird durch einen abgelehnten Lauf nicht geloescht", memory.last_error(A) is not None)
    with contextlib.redirect_stdout(io.StringIO()):
        r = memory.sync(A, ids=[rid], c_embed=cfg("fake-embed"))
    ok("erfolgreicher Lauf loescht den Fehler", r["embedded"] == 1 and memory.last_error(A) is None, (r, memory.last_error(A)))
    # ein einzelner dauerhaft abgelehnter Text ist kein Endpunktfehler (Probetext geht durch)
    ec = cfg("fake-embed-413z")
    auth.save_setting("ai_embed", ec)
    memory.forget()
    time.sleep(5.4)
    memory._errors.clear()
    lang = memory.remember(A, {"titel": "Zu lang", "inhalt": "wort " * 80, "art": "Erkenntnis", "wichtigkeit": 5}, TA)[1]["id"]
    ok("remember mit abgelehntem Text: kein status.error", memory.last_error(A) is None, memory.last_error(A))
    fake("/_reset", {})
    with contextlib.redirect_stdout(io.StringIO()):
        r = memory.sync(A, ids=[lang], c_embed=ec)
    ok("Abgleich nur mit dem abgelehnten Text: kein status.error", r["embedded"] == 0 and r["failed"] == 0
       and memory.last_error(A) is None, (r, memory.last_error(A)))
    memory._note_error(A, memory.EmbedError("unreachable"))
    with contextlib.redirect_stdout(io.StringIO()):
        memory.sync(A, ids=[lang], c_embed=ec)
    ok("Dienst antwortet wieder (Probe gelingt): alte Stoerungsmeldung weg", memory.last_error(A) is None, memory.last_error(A))
    auth.save_setting("ai_embed", cfg("fake-embed"))
    memory.forget()
    time.sleep(5.4)
    # erst der gespeicherte Vektor loescht den Fehler: scheitert das Speichern, bleibt er
    pg("DELETE FROM mem_vec WHERE uid=?", (A,))
    memory._note_error(A, memory.EmbedError("unreachable"))
    alt = memory._upsert

    def kaputt(*a, **k):
        raise RuntimeError("Speichern scheitert")
    memory._upsert = kaputt
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            memory.sync(A, ids=[rid], c_embed=cfg("fake-embed"))
    except RuntimeError:
        pass
    finally:
        memory._upsert = alt
    ok("Speichern gescheitert: Fehler bleibt stehen", memory.last_error(A) is not None)
    pg("DELETE FROM note WHERE id=? OR parent_id=?", (dbid, dbid))


def main():
    fk = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeai.py"), str(FP)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.0)
        for p in (p_options, p_archiv, p_ausfall, p_memvec, p_frist, p_kleiner_stapel):
            try:
                p()
            except Exception as ex:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                ok(f"{p.__name__}: Ausnahme {type(ex).__name__}: {ex}", False)
    finally:
        fk.terminate()
        try:
            aufraeumen()
            auth.save_setting("ai_embed", dict(auth.DEFAULTS["ai_embed"]))
            memory.forget()
        except Exception as ex:  # noqa: BLE001
            print("Aufraeumen:", ex)
    print(f"\nEinbetten 413 {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
