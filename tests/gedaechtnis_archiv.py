"""Gedaechtnis-Archiv Stufe 1 (2675, saga/memory_archiv.py, docs/MEMORY.md 15) gegen den laufenden Test-Server.

Prueft: Migration 57 (vier Tabellen, tsvector); Schalter PUT /api/account/memory {"archiv"}; Ablegen POST
/api/v1/memory/archiv (Bereich memory, Token mit roots 403, ohne Token 401, Archiv aus 409 archiv_aus, Eingaben 400,
413 ueber 2 MB, Ratenbegrenzung 30/min): Geheimnisse geschwaerzt (Muster und bekannter Wert des Kontos), Echo-Sperre,
sensible Quellen, Kopf/Ende, lange Paare in Teilen (<= 6000 Zeichen, Bezug), erneutes Hochladen ohne Doppel, geaendertes
Paar aktualisiert (Vektor verworfen), dasselbe Paar in einer anderen Sitzung "doppelt"; Konten getrennt (Liste, Lesen,
Loeschen); Sitzungsliste (Filter), Lesen mit Nachbarn; Loeschen nach Sitzung (Grabstein, erneut) und nach Zeitraum
(Sperre), trocken, Eingabefehler; geloeschte Paare kommen ueber fortgesetzte Sitzungen nicht wieder (mem_archiv_weg, erneut
hebt auf); uebergrosse Bloecke 400; Zuordnung paralleler Ergebnisse (Bezug); Konto loeschen; kein Inhalt im Log.
Alles synthetisch (erfundene Sitzungen, Test-Konten hk-test-a/-b). Fake-Embedding: tests/fakeai.py auf MEM_FAKE_PORT.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_archiv.py"""
import base64
import contextlib
import io
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

if os.environ.get("SAGA_SANDBOX", "").strip() == "1":
    os.environ["SAGA_SANDBOX_ALLOW"] = ",".join([x for x in [os.environ.get("SAGA_SANDBOX_ALLOW", "").strip()] if x])

import db  # noqa: E402

db.wait_ready()
import auth  # noqa: E402
from saga import apitok, memory, memory_archiv as MA, memory_geheim  # noqa: E402
from saga.core import TZ, _tok_hash  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
B_URL = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080")
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc if "BASE_URL" in os.environ else None
FP = int(os.environ.get("MEM_FAKE_PORT", "8905"))
A, B = "hk-test-a", "hk-test-b"
res = []
S = {}
GH = "gh" + "p_" + "Zt5k" * 9                      # synthetisch, in Teilen (Secret-Scanner)
NOW = time.time()
T0 = datetime.fromtimestamp(NOW - 10 * 86400, TZ).replace(hour=12, minute=0, second=0, microsecond=0).timestamp()   # Mittag, vor 10 Tagen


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


def req(m, p, b=None, uid=None, bearer=None, raw_body=None):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if HOST:
        h["Host"] = HOST
    if uid:
        h["Cookie"] = "saga=" + cookie(uid)
        h["X-Saga"] = "1"
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    data = raw_body if raw_body is not None else (json.dumps(b).encode() if b is not None else None)
    try:
        with urllib.request.urlopen(urllib.request.Request(B_URL + p, data=data, method=m, headers=h), timeout=60) as r:
            body, st = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, st = e.read(), e.code
    try:
        return st, json.loads(body or b"null")
    except ValueError:
        return st, {"_raw": body[:300].decode("utf-8", "replace")}


def token(uid, scopes, roots=None, name="arch-test"):
    raw = apitok.PREFIX + secrets.token_urlsafe(32)
    pg("INSERT INTO api_token (uid, name, hash, prefix, scopes, roots, created, expires) VALUES (?,?,?,?,?,?,?,?)",
       (uid, name, _tok_hash(raw), raw[:12], json.dumps(apitok.norm_scopes(scopes)), json.dumps(roots) if roots else None,
        time.time(), time.time() + 3600))
    return raw


def tag(ts_):
    return datetime.fromtimestamp(ts_, TZ).strftime("%Y-%m-%d")


def paar(nr, zeit, nutzer, antwort, werkzeug=None):
    bl = [{"art": "nutzer", "text": nutzer}, {"art": "text", "text": antwort}]
    for i, (name, eing, aus) in enumerate(werkzeug or ()):     # mit Bezug wie der Client (ohne: paarweit vorsichtig)
        bl += [{"art": "werkzeug", "name": name, "text": eing, "id": f"w{i}"}, {"art": "ergebnis", "text": aus, "bezug": f"w{i}"}]
    return {"nr": nr, "zeit": zeit, "bloecke": bl}


def sitzung_a():
    lang = "\n".join(f"Protokollzeile {k:03d} des Testlaufs" for k in range(1, 301))
    return {"kanal": "claude-code", "sitzung": "sitz-a-0001", "projekt": "Beispiel", "zweig": "main", "client": "saga-archiv/1", "paare": [
        paar(0, T0, "Wie lege ich die Leuchtturm-Tabelle an?", "Mit einer Migration, Nummer 4711.",
             [("Bash", f"export GH_TOKEN={GH} && psql -c 'select 1'", "1 Zeile"),
              ("Read", "/arbeit/beispiel/.env", "DB_PASSWORD=EnvGeheim-Wert-123"),
              ("mcp__saga__recall", "{\"text\": \"Leuchtturm\"}", "ECHO-ERINNERUNG Inhalt"),
              ("mcp__saga__archiv_lesen", "{\"archiv_id\": 7}", "SENSIBEL-ARCHIV-ZITAT Privatklinik"),   # 3986
              ("Bash", "pytest -q", lang)]),
        paar(1, T0 + 60, "Und der Index auf der Leuchtturm-Tabelle?", "GIN-Index auf tsv, dann ist die Suche schnell."),
        paar(2, T0 + 120, "Was steht im Immich-Schluessel?", "Der Schluessel lautet " + S["immich"] + " und bleibt geheim."),
    ]}


# --- Teile ------------------------------------------------------------------------------------------------------------------
def p_schema():
    v = pg("SELECT max(v) FROM schema_version")[0][0]
    ok(f"Schema-Stand {v} >= 57, Code {db.SCHEMA_VERSION}", v >= 57 and db.SCHEMA_VERSION >= 57 and 57 in db.MIGRATIONS)
    tabs = {r[0] for r in pg("SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'mem_archiv%'")}
    ok("Tabellen mem_archiv, mem_archiv_sitzung, mem_archiv_sperre, mem_archiv_weg",
       tabs == {"mem_archiv", "mem_archiv_sitzung", "mem_archiv_sperre", "mem_archiv_weg"}, tabs)
    gen = pg("SELECT is_generated FROM information_schema.columns WHERE table_name='mem_archiv' AND column_name='tsv'")
    ok("tsv ist eine erzeugte Spalte (Volltext ohne Erweiterung)", gen and gen[0][0] == "ALWAYS", gen)
    from saga.userdata import USER_TABLES
    ok("Konto loeschen kennt die Tabellen (Stuecke vor Sitzungen)",
       USER_TABLES.index("mem_archiv") < USER_TABLES.index("mem_archiv_sitzung") and "mem_archiv_sperre" in USER_TABLES
       and "mem_archiv_weg" in USER_TABLES)


def p_schalter():
    for u in (A, B):
        pg("DELETE FROM user_kv WHERE uid=? AND k='memory.archiv'", (u,))
    S["ta"] = token(A, ["memory"])
    S["tb"] = token(B, ["memory"])
    st, d = req("POST", "/api/v1/memory/archiv", sitzung_a(), bearer=S["ta"])
    ok("Archiv aus -> 409 archiv_aus, nichts abgelegt", st == 409 and d.get("code") == "archiv_aus"
       and not pg("SELECT 1 FROM mem_archiv_sitzung WHERE uid=?", (A,)), (st, d))
    st, d = req("PUT", "/api/account/memory", {"archiv": "ja"}, uid=A)
    ok("PUT archiv kein boolean -> 400", st == 400, (st, d))
    st, d = req("PUT", "/api/account/memory", {"archiv": True}, uid=A)
    ok("PUT archiv true -> 200, Ansicht an", st == 200 and d.get("archiv", {}).get("an") is True and d["archiv"]["stuecke"] == 0, d.get("archiv"))
    req("PUT", "/api/account/memory", {"archiv": True}, uid=B)
    st, d = req("GET", "/api/account/memory", uid=B)
    ok("GET zeigt Archiv-Ansicht", st == 200 and d.get("archiv") == {"an": True, "sitzungen": 0, "stuecke": 0, "offen": 0}, d.get("archiv"))


def p_rechte():
    body = sitzung_a()
    st, d = req("POST", "/api/v1/memory/archiv", body)
    ok("ohne Token -> 401", st == 401, st)
    st, d = req("POST", "/api/v1/memory/archiv", body, bearer=token(A, ["read:pages"]))
    ok("ohne Bereich memory -> 403 insufficient_scope", st == 403 and d.get("code") == "insufficient_scope", (st, d))
    st, d = req("POST", "/api/v1/memory/archiv", body, bearer=token(A, ["memory"], roots=[1]))
    ok("Token mit roots -> 403 forbidden", st == 403 and d.get("code") == "forbidden", (st, d))
    st, d = req("GET", "/api/v1/memory/archiv/sitzungen", bearer=token(A, ["memory"], roots=[1]))
    ok("Liste mit roots-Token -> 403", st == 403, (st, d))
    bad = [({**body, "kanal": "fax"}, "kanal"), ({**body, "sitzung": ""}, "sitzung"), ({**body, "paare": []}, "paare"),
           ({**body, "paare": [paar(i, T0, "x", "y") for i in range(201)]}, "201 Paare"),
           ({**body, "paare": [{"nr": 0, "zeit": T0, "bloecke": [{"art": "gedanke", "text": "x"}]}]}, "Blockart"),
           ({**body, "paare": [{"nr": 0, "zeit": NOW + 3 * 86400, "bloecke": [{"art": "nutzer", "text": "x"}]}]}, "Zeit in der Zukunft"),
           ({**body, "paare": [{"nr": -1, "zeit": T0, "bloecke": [{"art": "nutzer", "text": "x"}]}]}, "nr negativ"),
           ({**body, "erneut": "ja"}, "erneut")]
    for b, name in bad:
        st, d = req("POST", "/api/v1/memory/archiv", b, bearer=S["ta"])
        ok(f"ungueltig ({name}) -> 400", st == 400, (st, d))
    ok("nichts abgelegt", not pg("SELECT 1 FROM mem_archiv WHERE uid=?", (A,)))
    st, d = req("POST", "/api/v1/memory/archiv", raw_body=b"{" + b" " * (2 * 1024 * 1024 + 10) + b"}", bearer=S["ta"])
    ok("ueber 2 MB -> 413", st == 413, st)
    tr = token(A, ["memory"], name="arch-rate")
    sts = [req("POST", "/api/v1/memory/archiv", {}, bearer=tr)[0] for _ in range(MA.UPLOAD_RATE + 1)]
    ok(f"Ratenbegrenzung {MA.UPLOAD_RATE}/min -> 429", sts[-1] == 429 and all(s == 400 for s in sts[:-1]), sts[-3:])


def p_ablegen():
    st, d = req("POST", "/api/v1/memory/archiv", sitzung_a(), bearer=S["ta"])
    ok("Ablegen -> 200, 3 neue Paare", st == 200 and d.get("neu") == 3 and d.get("doppelt") == 0 and d.get("geschwaerzt", 0) >= 3, d)
    S["sitz_a"] = d.get("sitzung_id")
    rows = pg("SELECT nr, teil, text, sensibel, geschwaerzt, projekt, kanal, vec IS NULL FROM mem_archiv WHERE uid=? ORDER BY nr, teil", (A,))
    alles = "\n".join(r[2] for r in rows)
    ok("drei Paare, Reihenfolge nr/teil", [r[0] for r in rows] == [0, 1, 2], [(r[0], r[1]) for r in rows])
    ok("Token geschwaerzt", GH not in alles and "[GEHEIM:github]" in alles)
    ok(".env-Ausgabe ganz ersetzt", "EnvGeheim" not in alles and "[GEHEIM:datei]" in alles)
    ok("recall-Ausgabe nur als Vermerk", "ECHO-ERINNERUNG" not in alles and MA.ECHO_TEXT in alles)
    ok("3986: archiv_lesen-Ausgabe nur als Vermerk (sensible Sitzung kommt nicht ueber eine normale zurueck)",
       "SENSIBEL-ARCHIV-ZITAT" not in alles and "Privatklinik" not in alles)
    ok("bekannter Wert des Kontos (Immich-Schluessel) geschwaerzt", S["immich"] not in alles and "[GEHEIM:bekannt]" in alles)
    ok("lange Ausgabe: Kopf, Ende, Vermerk", "Protokollzeile 001" in alles and "Protokollzeile 300" in alles
       and "Protokollzeile 150" not in alles and "gekürzt" in alles)
    ok("Format: Nutzer/Antwort/Werkzeug/Ergebnis", rows[0][2].startswith("Nutzer: Wie lege ich") and "\nAntwort: Mit einer Migration" in rows[0][2]
       and "\nWerkzeug Bash: " in rows[0][2] and "\nErgebnis: 1 Zeile" in rows[0][2], rows[0][2][:300])
    ok("sensibel und Zaehler je Stueck", rows[0][3] and rows[0][4] >= 2 and not rows[1][3] and rows[2][3], [(r[3], r[4]) for r in rows])
    ok("Projekt, Kanal, noch ohne Vektor", all(r[5] == "Beispiel" and r[6] == "claude-code" and r[7] for r in rows))
    s = pg("SELECT paare, stuecke, geschwaerzt, projekt, zweig, client, beginn, ende, wegweiser_id FROM mem_archiv_sitzung WHERE id=?", (S["sitz_a"],))[0]
    ok("Sitzung: Zaehler, Projekt, Zweig, Zeitraum, Wegweiser leer", s[0] == 3 and s[1] == 3 and s[2] >= 3 and s[3] == "Beispiel" and s[4] == "main"
       and s[5] == "saga-archiv/1" and abs(s[6] - T0) < 1 and abs(s[7] - (T0 + 120)) < 1 and s[8] is None, s)
    st, d = req("POST", "/api/v1/memory/archiv", sitzung_a(), bearer=S["ta"])
    ok("erneut hochladen: unveraendert, keine Doppel", st == 200 and d.get("unveraendert") == 3 and d.get("neu") == 0
       and pg("SELECT count(*) FROM mem_archiv WHERE uid=?", (A,))[0][0] == 3, d)
    pg("UPDATE mem_archiv SET vec='\\x00'::bytea, model='x' WHERE uid=? AND nr=1", (A,))
    b = sitzung_a()
    b["paare"][1]["bloecke"][1]["text"] += " Nachtrag: auch ein Teilindex auf vec."
    st, d = req("POST", "/api/v1/memory/archiv", b, bearer=S["ta"])
    r = pg("SELECT text, vec IS NULL, model FROM mem_archiv WHERE uid=? AND nr=1", (A,))[0]
    ok("gewachsenes Paar: aktualisiert, Vektor verworfen", d.get("aktualisiert") == 1 and "Nachtrag" in r[0] and r[1] and r[2] == "", (d, r[1:]))
    # langes Paar -> Teile
    lang = "\n".join(f"Absatz {k}: " + "Erklaerung zum Leuchtturm-Schema mit vielen Worten. " * 4 for k in range(200))
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "sitz-a-0002", "projekt": "Beispiel",
                                                  "paare": [paar(0, T0 + 86400, "Erklaer mir das ganze Schema ausfuehrlich", lang)]}, bearer=S["ta"])
    teile = pg("SELECT teil, text FROM mem_archiv WHERE uid=? AND sitzung_id=? ORDER BY teil", (A, d.get("sitzung_id")))
    ok(f"langes Paar in {len(teile)} Teilen <= {MA.STUECK_MAX} Zeichen, ab Teil 2 mit Bezug",
       len(teile) >= 2 and all(len(x[1]) <= MA.STUECK_MAX for x in teile) and all(x[1].startswith("Nutzer (Bezug): Erklaer mir") for x in teile[1:])
       and [x[0] for x in teile] == list(range(len(teile))), [len(x[1]) for x in teile])
    S["sitz_a2"] = d.get("sitzung_id")
    # dasselbe Paar in einer anderen Sitzung (fortgesetzte Sitzung)
    b = sitzung_a()
    b["sitzung"] = "sitz-a-0003-fortgesetzt"
    b["paare"].append(paar(3, T0 + 2 * 86400, "Neue Frage in der fortgesetzten Sitzung zum Leuchtturm", "Neue Antwort"))
    st, d = req("POST", "/api/v1/memory/archiv", b, bearer=S["ta"])
    ok("fortgesetzte Sitzung: alte Paare doppelt, neues abgelegt", st == 200 and d.get("doppelt") == 3 and d.get("neu") == 1, d)
    S["sitz_a3"] = d.get("sitzung_id")
    # Log ohne Inhalte (direkter Aufruf im Testprozess)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        MA.ablegen(A, {"kanal": "chat", "sitzung": "chat-0001", "paare": [paar(0, T0 + 3 * 86400, "Geheime Frage Kolibri", f"Antwort {GH}")]})
    out = buf.getvalue()
    ok("Log nur Zahlen (keine Fragen, Antworten, Werte)", "archiv:" in out and "Kolibri" not in out and GH not in out and A not in out, out)
    ok("Kanal chat angenommen", pg("SELECT count(*) FROM mem_archiv WHERE uid=? AND kanal='chat'", (A,))[0][0] == 1)


def p_konten():
    b = sitzung_a()
    b["paare"] = [paar(0, T0, "Konto B fragt nach Leuchtturm", "Antwort fuer B")]
    st, d = req("POST", "/api/v1/memory/archiv", b, bearer=S["tb"])
    ok("Konto B: gleiche Sitzungs-ID, eigene Sitzung", st == 200 and d.get("neu") == 1 and d["sitzung_id"] != S["sitz_a"], d)
    S["sitz_b"] = d["sitzung_id"]
    aid_a = pg("SELECT id FROM mem_archiv WHERE uid=? ORDER BY id LIMIT 1", (A,))[0][0]
    st, d = req("GET", f"/api/v1/memory/archiv/{aid_a}", bearer=S["tb"])
    ok("B liest Stueck von A -> 404", st == 404 and d.get("code") == "not_found", (st, d))
    st, d = req("GET", "/api/v1/memory/archiv/sitzungen", bearer=S["tb"])
    ok("B sieht nur eigene Sitzungen", st == 200 and [x["id"] for x in d["sitzungen"]] == [S["sitz_b"]], d)
    st, d = req("POST", "/api/v1/memory/archiv/loeschen", {"sitzungen": [S["sitz_a"]]}, bearer=S["tb"])
    ok("B loescht Sitzung von A -> 0, nichts weg", st == 200 and d.get("sitzungen") == 0
       and pg("SELECT stuecke FROM mem_archiv_sitzung WHERE id=?", (S["sitz_a"],))[0][0] == 3, (st, d))
    st, d = req("POST", "/api/v1/memory/archiv/loeschen", {"von": tag(T0 - 86400), "bis": tag(NOW)}, bearer=S["tb"])
    ok("B loescht Zeitraum -> nur eigene Stuecke", st == 200 and d.get("stuecke") == 1 and pg("SELECT count(*) FROM mem_archiv WHERE uid=?", (A,))[0][0] >= 5, d)
    pg("DELETE FROM mem_archiv_sperre WHERE uid=?", (B,))


def p_lesen():
    st, d = req("GET", "/api/v1/memory/archiv/sitzungen", bearer=S["ta"])
    ids = [x["id"] for x in d.get("sitzungen", [])]
    ok("Liste: neueste zuerst, ohne Inhalte, mit Zaehlern", st == 200 and ids[:1] == [pg("SELECT id FROM mem_archiv_sitzung WHERE uid=? AND kanal='chat'", (A,))[0][0]]
       and S["sitz_a"] in ids and all("text" not in x for x in d["sitzungen"]) and d["gesamt"]["stuecke"] >= 5, d)
    st, d = req("GET", "/api/v1/memory/archiv/sitzungen?kanal=chat", bearer=S["ta"])
    ok("Liste Filter kanal", st == 200 and len(d["sitzungen"]) == 1 and d["sitzungen"][0]["kanal"] == "chat", d)
    st, d = req("GET", "/api/v1/memory/archiv/sitzungen?projekt=beispiel&seit=" + tag(T0 + 86400), bearer=S["ta"])
    ok("Liste Filter projekt (Gross/Klein egal) und seit", st == 200 and S["sitz_a"] not in [x["id"] for x in d["sitzungen"]]
       and S["sitz_a2"] in [x["id"] for x in d["sitzungen"]], d)
    for q in ("limit=0", "kanal=fax", "seit=gestern"):
        st, d = req("GET", "/api/v1/memory/archiv/sitzungen?" + q, bearer=S["ta"])
        ok(f"Liste ungueltig ({q}) -> 400", st == 400, (st, d))
    mid = pg("SELECT id FROM mem_archiv WHERE uid=? AND sitzung_id=? AND nr=1", (A, S["sitz_a"]))[0][0]
    st, d = req("GET", f"/api/v1/memory/archiv/{mid}?nachbarn=1", bearer=S["ta"])
    ok("Lesen mit Nachbarn: Paar 0 davor, Paar 2 danach, archiv/fremd markiert",
       st == 200 and d["nr"] == 1 and [x["nr"] for x in d["vorher"]] == [0] and [x["nr"] for x in d["nachher"]] == [2]
       and d["archiv"] is True and d["fremd"] is True and "Nachtrag" in d["text"], d)
    for p_ in (f"/api/v1/memory/archiv/{mid}?nachbarn=9", "/api/v1/memory/archiv/abc", "/api/v1/memory/archiv/999999999",
               "/api/v1/memory/archiv/%C2%B2", f"/api/v1/memory/archiv/{mid}?nachbarn=%C2%B2"):    # Pruefer: "²" ist isdigit, kein int
        st, d = req("GET", p_, bearer=S["ta"])
        ok(f"Lesen ungueltig/fehlend ({p_.rsplit('/', 1)[1]}) -> 400/404", st in (400, 404), (st, d))


def p_loeschen():
    n0 = pg("SELECT count(*) FROM mem_archiv WHERE uid=?", (A,))[0][0]
    st, d = req("POST", "/api/v1/memory/archiv/loeschen", {"sitzungen": [S["sitz_a"]], "trocken": True}, bearer=S["ta"])
    ok("trocken: zaehlt, loescht nichts", st == 200 and d == {"sitzungen": 1, "stuecke": 3, "trocken": True}
       and pg("SELECT count(*) FROM mem_archiv WHERE uid=?", (A,))[0][0] == n0, d)
    for b, name in (({}, "nichts angegeben"), ({"von": "2026-12-10", "bis": "2026-12-01"}, "von > bis"), ({"von": "10.12.2026"}, "Datum"),
                    ({"sitzungen": "1"}, "sitzungen kein Array"), ({"sitzungen": [1], "trocken": "ja"}, "trocken"), ({"von": "2026-12-01", "kanal": "fax"}, "kanal")):
        st, d = req("POST", "/api/v1/memory/archiv/loeschen", b, bearer=S["ta"])
        ok(f"Loeschen ungueltig ({name}) -> 400", st == 400, (st, d))
    st, d = req("POST", "/api/v1/memory/archiv/loeschen", {"sitzungen": [S["sitz_a"]]}, bearer=S["ta"])
    ok("Loeschen nach Sitzung: 3 Stuecke weg, Grabstein", st == 200 and d == {"sitzungen": 1, "stuecke": 3, "trocken": False}
       and not pg("SELECT 1 FROM mem_archiv WHERE sitzung_id=?", (S["sitz_a"],))
       and pg("SELECT geloescht IS NOT NULL, stuecke FROM mem_archiv_sitzung WHERE id=?", (S["sitz_a"],))[0] == (True, 0), d)
    st, d = req("POST", "/api/v1/memory/archiv", sitzung_a(), bearer=S["ta"])
    ok("erneutes Hochladen der geloeschten Sitzung: gesperrt, nichts abgelegt", st == 200 and d.get("gesperrt") is True
       and not pg("SELECT 1 FROM mem_archiv WHERE sitzung_id=?", (S["sitz_a"],)), d)
    st, d = req("GET", "/api/v1/memory/archiv/sitzungen", bearer=S["ta"])
    ok("geloeschte Sitzung nicht in der Liste", S["sitz_a"] not in [x["id"] for x in d["sitzungen"]])
    st, d = req("POST", "/api/v1/memory/archiv", {**sitzung_a(), "erneut": True}, bearer=S["ta"])
    ok("mit erneut: wieder abgelegt (die Paare waren in der fortgesetzten Sitzung doppelt -> jetzt neu)",
       st == 200 and not d.get("gesperrt") and d.get("neu") == 3, d)
    # Zeitraum: Tag der langen Sitzung (T0 + 1 Tag)
    tg = tag(T0 + 86400)
    st, d = req("POST", "/api/v1/memory/archiv/loeschen", {"von": tg, "bis": tg}, bearer=S["ta"])
    left = pg("SELECT count(*) FROM mem_archiv WHERE sitzung_id=?", (S["sitz_a2"],))[0][0]
    ok("Loeschen nach Zeitraum: Stuecke des Tages weg, leere Sitzung entfernt (kein Grabstein), Sperre eingetragen",
       st == 200 and d["stuecke"] >= 2 and left == 0 and not pg("SELECT 1 FROM mem_archiv_sitzung WHERE id=?", (S["sitz_a2"],))
       and pg("SELECT count(*) FROM mem_archiv_sperre WHERE uid=?", (A,))[0][0] == 1, d)
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "sitz-a-0009", "paare": [
        paar(0, T0 + 86400 + 300, "Frage im gesperrten Zeitraum", "Antwort"), paar(1, T0 + 5 * 86400, "Frage danach", "Antwort")]}, bearer=S["ta"])
    ok("Paare im gesperrten Zeitraum werden nicht wieder abgelegt", st == 200 and d.get("gesperrt_paare") == 1 and d.get("neu") == 1, d)
    # Konto loeschen
    U = "arch-weg-" + secrets.token_hex(3)
    with db.connect() as c, c:
        MA.setzen(c, U, True)
    MA.ablegen(U, {"kanal": "sprache", "sitzung": "s1", "paare": [paar(0, T0, "Hallo", "Welt")]})
    pg("INSERT INTO mem_archiv_sperre (uid, von, bis, angelegt) VALUES (?, 0, 1, 1)", (U,))
    pg("INSERT INTO mem_archiv_weg (uid, paar_hash, angelegt) VALUES (?, 'x', 1)", (U,))
    from saga.userdata import delete_user_data
    delete_user_data(U)
    ok("Konto loeschen: Archiv, Sitzungen, Sperren, gesperrte Paare weg", not pg("SELECT 1 FROM mem_archiv WHERE uid=?", (U,))
       and not pg("SELECT 1 FROM mem_archiv_sitzung WHERE uid=?", (U,)) and not pg("SELECT 1 FROM mem_archiv_sperre WHERE uid=?", (U,))
       and not pg("SELECT 1 FROM mem_archiv_weg WHERE uid=?", (U,)))
    loeschen_fortgesetzt()


def loeschen_fortgesetzt():
    """2675 dritte Runde (Ablauf des Pruefers): A ganz geloescht, B (fortgesetzt, kopierter Verlauf) danach hochgeladen ->
    die Paare kommen nicht wieder (paar_hash gesperrt, mem_archiv_weg); erneut hebt das auf; Teil-Loeschung ebenso."""
    T3 = T0 - 40 * 86400
    # Geloeschtes kommt ueber eine fortgesetzte Sitzung (neue ID, kopierter Verlauf) nicht wieder
    alt = [paar(0, T3 + 60, "Geheimes Thema Reiher", "Antwort Reiher"), paar(1, T3 + 120, "Noch ein Thema Reiher", "Antwort Reiher 2")]
    MA.ablegen(A, {"kanal": "claude-code", "sitzung": "weg-a", "paare": alt})
    fort = {"kanal": "claude-code", "sitzung": "weg-b", "paare": alt + [paar(2, T3 + 86400, "Neue Frage Fischreiher", "neu")]}
    d = MA.ablegen(A, fort)
    ok("Runde 3: fortgesetzte Sitzung vor dem Loeschen: alte Paare doppelt, neues abgelegt", d["doppelt"] == 2 and d["neu"] == 1, d)
    sa = pg("SELECT id FROM mem_archiv_sitzung WHERE uid=? AND sitzung='weg-a'", (A,))[0][0]
    MA.loeschen(A, {"sitzungen": [sa]})
    d = MA.ablegen(A, fort)
    n = pg("SELECT count(*) FROM mem_archiv WHERE uid=? AND text LIKE '%Thema Reiher%'", (A,))[0][0]
    ok("Runde 3: nach dem Loeschen von A kommen die Paare ueber B nicht wieder (paar_hash gesperrt)",
       n == 0 and d["gesperrt_paare"] == 2 and not d["neu"], (n, d))
    d = MA.ablegen(A, dict(fort, erneut=True))
    n = pg("SELECT count(*) FROM mem_archiv WHERE uid=? AND text LIKE '%Thema Reiher%'", (A,))[0][0]
    ok("Runde 3: erneut hebt die Sperre auf", n == 2 and d["neu"] == 2
       and pg("SELECT count(*) FROM mem_archiv_weg WHERE uid=? AND paar_hash IN (SELECT paar_hash FROM mem_archiv WHERE uid=? "
              "AND text LIKE '%Thema Reiher%')", (A, A))[0][0] == 0, (n, d))
    # Teil-Loeschung (Zeitraum einer Sitzung) sperrt die Paare auch fuer andere Sitzungen
    T4 = T3 - 3 * 86400
    MA.ablegen(A, {"kanal": "claude-code", "sitzung": "weg-c", "paare": [paar(0, T4, "Thema Stelze", "a"), paar(1, T4 + 2 * 86400, "Rest", "b")]})
    sc = pg("SELECT id FROM mem_archiv_sitzung WHERE uid=? AND sitzung='weg-c'", (A,))[0][0]
    MA.loeschen(A, {"sitzungen": [sc], "von": tag(T4), "bis": tag(T4)})
    d = MA.ablegen(A, {"kanal": "claude-code", "sitzung": "weg-d", "paare": [paar(0, T4, "Thema Stelze", "a")]})
    ok("Runde 3: Teil-Loeschung: Paar kommt auch ueber eine andere Sitzung nicht wieder", d["gesperrt_paare"] == 1 and not d["neu"]
       and pg("SELECT count(*) FROM mem_archiv WHERE uid=? AND text LIKE '%Thema Stelze%'", (A,))[0][0] == 0, d)


# --- 2675 Pruefung: parallele Aufrufe, sensible Schreibziele, Sperren, Grabstein, Orakel ------------------------------------
def p_pruefung():
    tp = token(A, ["memory"], name="arch-pruef")
    pw = "Sommer" + "2026" + "!q"
    W = lambda n, t_, i=None: dict({"art": "werkzeug", "name": n, "text": t_}, **({"id": i} if i else {}))
    E = lambda t_, r=None: dict({"art": "ergebnis", "text": t_}, **({"bezug": r} if r else {}))
    T1 = T0 - 20 * 86400                         # Mittag vor 30 Tagen (eigener Tag, nicht der von p_loeschen)
    paare = [
        {"nr": 0, "zeit": T1, "bloecke": [{"art": "nutzer", "text": "parallel ohne Bezug"}, W("Bash", "cat .env"), W("Bash", "ls"),
                                           E("SMTP_PASS=" + pw), E("liste.txt")]},
        {"nr": 1, "zeit": T1 + 60, "bloecke": [{"art": "nutzer", "text": "parallel mit Bezug"}, W("Bash", "cat .env", "a"),
                                                W("Bash", "ls", "b"), E("liste.txt", "b"), E("SMTP_PASS=" + pw, "a")]},
        {"nr": 2, "zeit": T1 + 120, "bloecke": [{"art": "nutzer", "text": "netrc schreiben"},
                                                 W("Write", "/home/x/.netrc\nmachine h login bob password " + pw), E("ok")]},
        {"nr": 3, "zeit": T1 + 180, "bloecke": [{"art": "nutzer", "text": "bw"}, W("Bash", "bw get password forge"), E(pw)]},
    ]
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "pruef-1", "projekt": "Pruef", "paare": paare}, bearer=tp)
    txt = {r[0]: r[1] for r in pg("SELECT nr, text FROM mem_archiv WHERE uid=? AND paar_hash IN (SELECT paar_hash FROM mem_archiv a "
                                     "JOIN mem_archiv_sitzung s ON s.id=a.sitzung_id WHERE s.sitzung='pruef-1')", (A,))}
    ok("2675: kein Klartext (parallel ohne/mit Bezug, Write ~/.netrc, bw get)", st == 200 and len(txt) == 4
       and not any(pw in x for x in txt.values()), (st, d, txt))
    ok("2675: ohne Bezug konservativ (beide Ergebnisse der Gruppe ersetzt), mit Bezug genau zugeordnet",
       "liste.txt" not in txt.get(0, "x") and txt[0].count("[GEHEIM:datei]") == 2 and "Ergebnis: liste.txt" in txt.get(1, "")
       and txt[1].count("[GEHEIM:datei]") == 1, txt)
    ok("2675: Write in sensible Datei: nur der Pfad", "/home/x/.netrc\n[GEHEIM:datei]" in txt.get(2, ""), txt.get(2))
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "pruef-1", "paare": [
        {"nr": 4, "zeit": T1 + 240, "bloecke": [{"art": "nutzer", "text": "x"}, {"art": "ergebnis", "text": "y", "bezug": 5}]}]}, bearer=tp)
    ok("2675: bezug kein Text -> 400", st == 400, (st, d))
    # Loeschen mit Projekt: Sperre nur fuer dieses Projekt
    tg = tag(T1)
    st, d = req("POST", "/api/v1/memory/archiv/loeschen", {"von": tg, "bis": tg, "projekt": "Pruef"}, bearer=tp)
    sp = pg("SELECT projekt, sitzung FROM mem_archiv_sperre WHERE uid=? AND projekt IS NOT NULL", (A,))
    ok("2675: Loeschen nach Zeitraum mit Projekt -> Sperre mit Projekt", st == 200 and d["stuecke"] == 4 and sp == [("Pruef", None)], (d, sp))
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "pruef-1", "projekt": "Pruef", "paare": paare[:1]}, bearer=tp)
    ok("2675: gleiches Projekt im Zeitraum: nicht wieder abgelegt", st == 200 and d.get("gesperrt_paare") == 1 and not d.get("neu"), d)
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "pruef-2", "projekt": "Anderes",
                                                  "paare": [paar(0, T1 + 30, "anderes Projekt am selben Tag", "bleibt")]}, bearer=tp)
    ok("2675: anderes Projekt am selben Tag: abgelegt", st == 200 and d.get("neu") == 1, d)
    # Loeschen einer Sitzung im Zeitraum (Reststuecke bleiben): Sperre fuer diese Sitzung
    sid2 = d["sitzung_id"]
    req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "pruef-2", "paare": [
        paar(1, T1 + 30 + 3 * 86400, "spaeter", "bleibt auch")]}, bearer=tp)
    st, d = req("POST", "/api/v1/memory/archiv/loeschen", {"sitzungen": [sid2], "von": tg, "bis": tg}, bearer=tp)
    ok("2675: Sitzung im Zeitraum geloescht, Rest bleibt, Sperre mit Sitzung", st == 200 and d["stuecke"] == 1
       and pg("SELECT count(*) FROM mem_archiv WHERE sitzung_id=?", (sid2,))[0][0] == 1
       and pg("SELECT count(*) FROM mem_archiv_sperre WHERE uid=? AND sitzung='pruef-2'", (A,))[0][0] == 1, d)
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "pruef-2", "paare": [
        paar(0, T1 + 30, "anderes Projekt am selben Tag", "bleibt")]}, bearer=tp)
    ok("2675: dasselbe Paar nach dem Loeschen: nicht wieder abgelegt", st == 200 and d.get("gesperrt_paare") == 1 and not d.get("neu"), d)
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "pruef-3",
                                                  "paare": [paar(0, T1 + 40, "andere Sitzung am selben Tag", "ok")]}, bearer=tp)
    ok("2675: andere Sitzung (ohne Projekt) am selben Tag: abgelegt", st == 200 and d.get("neu") == 1, d)
    # Grabstein blendet Reste aus (Wettlauf: Stuecke einer geloeschten Sitzung)
    aid = pg("SELECT id FROM mem_archiv WHERE sitzung_id=? LIMIT 1", (sid2,))[0][0]
    pg("UPDATE mem_archiv_sitzung SET geloescht=? WHERE id=?", (time.time(), sid2))
    st, d = req("GET", f"/api/v1/memory/archiv/{aid}", bearer=tp)
    out = MA.suche(A, "spaeter bleibt auch", None, None, 5)
    ok("2675: Stueck einer Sitzung mit Grabstein: lesen 404, Suche ohne", st == 404 and not any(x["archiv_id"] == aid for x in out or []), (st, out))



def p_runde3():
    """2675 dritte Runde: uebergrosse Bloecke -> 400; geloeschte Paare kommen ueber eine fortgesetzte Sitzung nicht wieder
    (paar_hash gesperrt, erneut hebt auf); Zuordnung der Ergebnisse (stuecke)."""
    tp = token(A, ["memory"], name="arch-runde3")
    T3 = T0 - 40 * 86400
    for art, n in (("werkzeug", MA.BLOCK_MAX["werkzeug"] + 1), ("ergebnis", MA.BLOCK_MAX["ergebnis"] + 1),
                   ("text", MA.BLOCK_MAX["text"] + 1), ("nutzer", MA.BLOCK_MAX["nutzer"] + 1)):
        st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "gross-1", "paare": [
            {"nr": 0, "zeit": T3, "bloecke": [{"art": art, "text": "x " * (n // 2 + 1)}]}]}, bearer=tp)
        ok(f"Runde 3: Block {art} ueber {MA.BLOCK_MAX[art]} Zeichen -> 400", st == 400 and d.get("max") == MA.BLOCK_MAX[art], (st, d))
    t0 = time.perf_counter()
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "gross-1", "paare": [
        {"nr": 0, "zeit": T3, "bloecke": [{"art": "nutzer", "text": "mysql x " * 12_500}, {"art": "werkzeug", "name": "Bash", "text": "gpg x " * 3333},
                                          {"art": "ergebnis", "text": "nmcli x " * 2500}]}]}, bearer=tp)
    dt = time.perf_counter() - t0
    ok(f"Runde 3: Bloecke an der Grenze (mysql/gpg/nmcli je Zeile vielfach) in {dt * 1000:.0f} ms abgelegt (< 3000)",
       st == 200 and d.get("neu") == 1 and dt < 3.0, (st, d, dt))
    # Zuordnung der Ergebnisse (stuecke, ohne Datenbank)
    roh = "Tr0ub4" + "dor&3xQ"
    W = lambda t_, i=None, name="Bash": dict({"art": "werkzeug", "name": name, "text": t_}, **({"id": i} if i else {}))
    E = lambda t_, b_=None: dict({"art": "ergebnis", "text": t_}, **({"bezug": b_} if b_ else {}))
    N, T = {"art": "nutzer", "text": "los"}, {"art": "text", "text": "ok"}
    for name, bl in (("Bezug unbekannt", [N, W("cat /run/secrets/db", "a"), W("ls", "b"), E(roh, "zzz")]),
                     ("doppelte id", [N, W("cat /run/secrets/db", "a"), W("ls", "a"), E(roh, "a")]),
                     ("ohne Bezug, Gruppe verschoben", [N, W("cat /run/secrets/db"), W("ls"), E("x"), W("pwd"), E(roh)]),
                     ("ohne Bezug, Text dazwischen", [N, W("cat /run/secrets/db"), T, E(roh)]),
                     ("Ergebnis vor seinem Aufruf", [N, E(roh, "a"), W("cat /run/secrets/db", "a")]),
                     ("Aufruf nicht im Paar", [N, E(roh, "a")]),
                     ("Write .env, Pfad in Zeile 2", [N, W("\n/x/.env\nPW " + roh, "a", "Write"), E("ok", "a")]),
                     ("Bash tee in Passwortdatei", [N, W("echo '%s' | sudo tee /etc/restic/pw" % roh, "a"), E(roh, "a")]),
                     ("Token an der Zeilenkuerzung", [N, W("cat log", "a"), E("x" * 1190 + "gh" + "p_" + "nY9f" * 9 + "\n" + "r\n" * 60, "a")])):
        texte, _ = MA.stuecke(bl)
        ok(f"Runde 3 stuecke: {name} -> kein Klartext", not any(roh in x or "nY9fnY9f" in x for x in texte), texte)
    texte, _ = MA.stuecke([N, W("cat /run/secrets/db", "a"), W("ls", "b"), E(roh, "a"), E("liste.txt", "b")])
    ok("Runde 3 stuecke: eindeutiger Bezug: ls-Ergebnis bleibt", "liste.txt" in texte[0] and roh not in texte[0], texte)


def p_orakel():
    """Server-Geheimnisse (LDAP-Bind ...) werden nur fuer Admin-Konten als bekannte Werte geschwaerzt (sonst Orakel)."""
    ldap_alt = auth.settings(fresh=True).get("ldap", {}).get("bind_password") or ""
    wert = "Wiesel" + secrets.token_hex(6)
    adm = "arch-adm-" + secrets.token_hex(3)
    try:
        auth.create_user(adm, None, "Archiv Admin", is_admin=True)
        with db.connect() as c, c:
            MA.setzen(c, adm, True)
        auth.save_setting("ldap", dict(auth.settings(fresh=True).get("ldap", {}), bind_password=wert))
        time.sleep(5.4)                      # Einstellungen sind im Server 5 s zwischengespeichert
        for u, ist_admin in ((A, False), (adm, True)):
            tk = token(u, ["memory"], name="arch-orakel")
            st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "chat", "sitzung": "orakel-" + u, "paare": [
                paar(0, T0, "Rate mal: " + wert, "keine Ahnung")]}, bearer=tk)
            t_ = (pg("SELECT text FROM mem_archiv WHERE uid=? AND sitzung_id=?", (u, d.get("sitzung_id"))) or [[""]])[0][0]
            if ist_admin:
                ok("2675 Orakel: Admin-Konto: LDAP-Bind-Passwort als [GEHEIM:bekannt] geschwaerzt",
                   st == 200 and wert not in t_ and "[GEHEIM:bekannt]" in t_ and d.get("geschwaerzt") == 1, (d, t_))
            else:
                ok("2675 Orakel: Nicht-Admin: LDAP-Bind-Passwort NICHT als bekannt erkannt, geschwaerzt zaehlt nicht",
                   st == 200 and wert in t_ and "[GEHEIM:bekannt]" not in t_ and d.get("geschwaerzt") == 0, (d, t_))
    finally:
        auth.save_setting("ldap", dict(auth.settings(fresh=True).get("ldap", {}), bind_password=ldap_alt),
                          clear=("bind_password",) if not ldap_alt else ())
        for tb in ("mem_archiv", "mem_archiv_sitzung", "user_kv", "api_token"):
            pg(f"DELETE FROM {tb} WHERE uid=?", (adm,))
        pg("DELETE FROM users WHERE username=?", (adm,))
        pg("DELETE FROM mem_archiv WHERE uid=? AND kanal='chat' AND sitzung_id IN (SELECT id FROM mem_archiv_sitzung WHERE sitzung LIKE 'orakel-%')", (A,))


# --- (f)/(g): Suche in recall, recall_used, MCP, Einbetten ---------------------------------------------------------------------
PROPS = [{"name": "Inhalt", "type": "text"}, {"name": "Projekt", "type": "select", "options": ["Beispiel", "Homelab"]},
         {"name": "Art", "type": "select", "options": ["Erkenntnis"]}, {"name": "Wichtigkeit", "type": "number"},
         {"name": "Datum", "type": "date"}, {"name": "Letzter Abruf", "type": "date"}, {"name": "Abrufe", "type": "number"}]
TA = apitok.Tok(10 ** 9 + 2675, A, "arch", "sga_arch", apitok.SCOPES, None, None)
TB = apitok.Tok(10 ** 9 + 2676, B, "arch", "sga_arch", apitok.SCOPES, None, None)


def set_embed(enabled=True):
    v = {"enabled": enabled, "provider": "openai", "url": f"http://127.0.0.1:{FP}/v1", "model": "fake-embed", "api_key": "",
         "keep_alive": "30m", "timeout": 15, "query_timeout_ms": 1200, "pinned": ["127.0.0.1"]}
    auth.save_setting("ai_embed", v)
    memory.forget()
    memory._qcache.clear()
    time.sleep(5.4)                      # Einstellungen sind im Server 5 s zwischengespeichert


def until(fn, sec=30.0, step=0.25):
    end = time.time() + sec
    v = fn()
    while not v and time.time() < end:
        time.sleep(step)
        v = fn()
    return v


def ohne(d, *keys):
    return {k: v for k, v in d.items() if k not in keys}


def p_suche_vorbereiten():
    from saga import api_struct
    set_embed()
    S["db"] = api_struct.database_create(TA, {"title": "Erinnerungen (Test 2675)", "properties": PROPS})[1]["id"]
    st, d = req("PUT", "/api/account/memory", {"db": S["db"]}, uid=A)
    ok("Gedaechtnis gebunden", st == 200, (st, d))
    for ti, inh in (("Proxmox Cluster Knoten", "Proxmox Cluster mit drei Knoten und Ceph Speicher im Keller"),
                    ("Sauerteig Gehzeit", "Sauerteig braucht bei vierundzwanzig Grad etwa zwoelf Stunden Gehzeit"),
                    ("Leuchtturm Datenbank Tabelle", "Die Leuchtturm Tabelle speichert Wartungstermine der Laterne")):
        st, d = memory.remember(A, {"titel": ti, "inhalt": inh, "projekt": "Beispiel", "art": "Erkenntnis", "wichtigkeit": 6}, TA)
        ok(f"remember {ti}", st == 201 and d["eingebettet"], d)
    pg("DELETE FROM mem_archiv WHERE uid=?", (A,))
    pg("DELETE FROM mem_archiv_sitzung WHERE uid=?", (A,))
    pg("DELETE FROM mem_archiv_sperre WHERE uid=?", (A,))
    alt = NOW - 400 * 86400
    sitz = [("such-1", "claude-code", NOW - 3 * 86400, [
                ("Welche Portnummer hat der Kranich Dienst auf kranich-07.example.test?", "Der Kranich Dienst lauscht auf Port 48213 hinter dem Proxy."),
                ("Wie starte ich den Kranich Dienst neu?", "Mit systemctl restart kranich und danach journalctl pruefen.")]),
            ("such-2", "chat", NOW - 2 * 86400, [("Wie heisst das Rezept mit Rhabarber Streuseln?", "Rhabarber Streuselkuchen nach Omas Art mit Vanille.")]),
            ("such-alt", "claude-code", alt, [("Kolibri Messreihe Auswertung Datei alt", "Die Kolibri Messreihe liegt in messung-kolibri.csv, Stand alt.")]),
            ("such-neu", "claude-code", NOW - 86400, [("Kolibri Messreihe Auswertung Datei neu", "Die Kolibri Messreihe liegt in messung-kolibri.csv, Stand neu.")])]
    for i in range(3):                    # Dauerbrenner: fast gleicher Sitzungsbeginn in jeder Sitzung
        sitz.append((f"gruss-{i}", "claude-code", NOW - (5 + i) * 86400, [("Guten Morgen, wake bitte", "Guten Morgen! Ich bin wach und bereit.")]))
    ts = token(A, ["memory"], name="arch-such")          # eigener Schluessel (Ablegen: 30 je Minute)
    for sid, kanal, zeit, paare in sitz:
        st, d = req("POST", "/api/v1/memory/archiv", {"kanal": kanal, "sitzung": sid, "projekt": "Beispiel",
                                                      "paare": [paar(n, zeit + 60 * n, q, a) for n, (q, a) in enumerate(paare)]}, bearer=ts)
        ok(f"Archiv {sid} abgelegt", st == 200 and d.get("neu", 0) + d.get("doppelt", 0) == len(paare), d)
    n = pg("SELECT count(*) FROM mem_archiv WHERE uid=?", (A,))[0][0]
    ok(f"Worker bettet alle {n} Stuecke ein (float16 + Bits)", until(lambda: pg("SELECT count(*) FROM mem_archiv WHERE uid=? AND vec IS NOT NULL "
       "AND model='fake-embed' AND length(vec)=512 AND length(bits)=32", (A,))[0][0] == n, 40), pg("SELECT count(*) FROM mem_archiv WHERE uid=? AND vec IS NULL", (A,)))


FRAGEN = ["Wie viele Knoten hat der Proxmox Cluster?", "Welche Portnummer hat der Kranich Dienst? 48213",
          "Wie lange muss der Sauerteig gehen?", "Was ist die Hauptstadt von Peru?", "Kolibri Messreihe Auswertung Datei",
          "Leuchtturm Tabelle Wartung", "Guten Morgen wake"]


def p_byte_gleich():
    """Bewusste Erinnerungen bleiben byteweise gleich: treffer/hinweis/quelle mit Archiv nie/auto/immer und mit Archiv aus."""
    with db.connect() as c, c:
        MA.setzen(c, A, False)
    aus = {q: memory.recall(A, q, "Beispiel", None, TA, count=False, archiv="auto") for q in FRAGEN}
    with db.connect() as c, c:
        MA.setzen(c, A, True)
    ok("Archiv aus: kein Feld archiv (auch bei auto)", all("archiv" not in r for r in aus.values()))
    bad = []
    for q in FRAGEN:
        for m in ("nie", "auto", "immer"):
            r = memory.recall(A, q, "Beispiel", None, TA, count=False, archiv=m)
            if json.dumps(ohne(r, "ms", "archiv"), sort_keys=True) != json.dumps(ohne(aus[q], "ms"), sort_keys=True):
                bad.append((q, m))
            if m == "nie" and "archiv" in r:
                bad.append((q, "nie mit Feld"))
            if m == "immer" and "archiv" not in r:
                bad.append((q, "immer ohne Feld"))
    ok("treffer/hinweis/quelle byteweise gleich (Archiv aus, nie, auto, immer) fuer alle Fragen", not bad, bad)
    b0 = {"text": FRAGEN[1], "projekt": "Beispiel"}
    st0, d0 = req("POST", "/api/v1/memory/recall", b0, bearer=S["tm"])
    st1, d1 = req("POST", "/api/v1/memory/recall", dict(b0, archiv="immer"), bearer=S["tm"])
    ok("REST: Standard ohne Archiv (kein Feld), immer mit Feld; treffer und kontext gleich", st0 == st1 == 200 and "archiv" not in d0
       and "archiv" in d1 and d0["treffer"] == d1["treffer"] and d0["kontext"] == d1["kontext"] and "archiv" not in d1["kontext"]
       and "48213" not in d1["kontext"], (d0.get("treffer"), d1.get("archiv")))
    st, d = req("POST", "/api/v1/memory/recall", dict(b0, archiv="vielleicht"), bearer=S["tm"])
    ok("REST: archiv ungueltig -> 400", st == 400, (st, d))


def p_suche():
    r = memory.recall(A, "Wie viele Knoten hat der Proxmox Cluster?", "Beispiel", None, TA, count=False, archiv="auto")
    ok("auto: starker Treffer -> kein Archiv", r["treffer"] and "archiv" not in r, r)
    r = memory.recall(A, "Welche Portnummer hat der Kranich Dienst? 48213", "Beispiel", None, TA, count=False, archiv="auto")
    ar = r.get("archiv") or []
    ok("auto: seltenes Stichwort nur im Archiv -> Archiv-Treffer mit Port", ar and "48213" in ar[0]["kurz"] and ar[0]["kanal"] == "claude-code"
       and ar[0]["archiv"] is True and ar[0]["fremd"] is True and set(ar[0]["gruende"]) == {"rel", "kw", "fresh"} and len(ar) <= MA.AUTO_MAX, r)
    r = memory.recall(A, "Rhabarber Streusel Rezept", None, None, TA, count=False, archiv="immer", archiv_filter=("chat", None, None))
    ok("Filter kanal chat", r.get("archiv") and all(x["kanal"] == "chat" for x in r["archiv"]), r.get("archiv"))
    r = memory.recall(A, "Rhabarber Streusel Rezept", None, None, TA, count=False, archiv="immer", archiv_filter=("claude-code", None, None))
    ok("Filter kanal claude-code: Rezept nicht dabei", not any("Rhabarber" in x["kurz"] for x in r.get("archiv") or []), r.get("archiv"))
    r = memory.recall(A, "Kolibri Messreihe Auswertung Datei", None, 10, TA, count=False, archiv="immer")
    ko = [x for x in r.get("archiv") or [] if "Kolibri" in x["kurz"]]
    ok("Verblassen: neueres Stueck vor dem 400 Tage alten, das alte bleibt auffindbar", len(ko) == 2 and "neu" in ko[0]["kurz"]
       and "alt" in ko[1]["kurz"] and ko[0]["gruende"]["fresh"] > 0.9 > 0.1 > ko[1]["gruende"]["fresh"], ko)
    r = memory.recall(A, "Guten Morgen wake", None, 10, TA, count=False, archiv="immer")
    gr = [x for x in r.get("archiv") or [] if "Guten Morgen" in x["kurz"]]
    ok("Dauerbrenner (gleicher Text in drei Sitzungen) nur einmal", len(gr) == 1, r.get("archiv"))
    r = memory.recall(A, "Was ist die Hauptstadt von Peru?", None, None, TA, count=False, archiv="auto")
    ok("Frage ohne Bezug: keine Archiv-Treffer", r.get("archiv") == [], r.get("archiv"))
    r = memory.recall(A, "Kranich Dienst neu starten", None, None, TA, count=False, archiv="immer", voll=True)
    ok("voll: Archiv-Treffer mit text statt kurz", r.get("archiv") and "text" in r["archiv"][0] and "kurz" not in r["archiv"][0], r.get("archiv"))
    res = {"treffer": []}
    MA.zu_recall(A, res, "Kranich 48213", None, None, "immer", apitok.Tok(1, A, "x", "sga_x", ["memory"], [1], None))
    ok("Token mit roots: kein Archiv", "archiv" not in res)
    out = MA.suche(A, "Kranich 48213", None, None, 5)
    ok("ohne Vektoren (Endpunkt aus): seltenes Stichwort findet das Stueck", out and "48213" in out[0]["kurz"], out)
    ok("selten(): Nummern, Hosts, Befehle", MA.selten("Port 48213 auf kranich-07.example.test mit pg_dump, nicht 'und'")
       == ["48213", "kranich-07.example.test", "pg_dump"], MA.selten("Port 48213 auf kranich-07.example.test mit pg_dump, nicht 'und'"))
    from saga import memory_archiv_embed as E
    ok("Einbetten nur im Heimnetz", E.erlaubt({"enabled": True, "provider": "openai", "url": "http://127.0.0.1:1/v1", "model": "m", "pinned": ["127.0.0.1"]})
       and not E.erlaubt({"enabled": True, "provider": "openai", "url": "https://emb.example.test/v1", "model": "m", "pinned": ["8.8.8.8"]}))
    # Konto B sieht das Archiv von A nie
    with db.connect() as c, c:
        MA.setzen(c, B, True)
    out = MA.suche(B, "Kranich 48213", None, None, 5)
    ok("Konto B: keine Archiv-Treffer aus A", out == [], out)


def rest_recall(text, archiv):
    """recall ueber den Server (der Ring fuer recall_used liegt im Server-Prozess)."""
    st, d = req("POST", "/api/v1/memory/recall", {"text": text, "projekt": "Beispiel", "archiv": archiv}, bearer=S["tm"])
    assert st == 200, (st, d)
    return d


def p_used():
    st, d = req("POST", "/api/v1/memory/recall_used", {"archiv": [pg("SELECT max(id) FROM mem_archiv WHERE uid=?", (A,))[0][0]]}, bearer=S["tm"])
    ok("recall_used archiv ohne vorherigen Abruf: ignoriert", st == 200 and d.get("archiv_gezaehlt") == 0 and len(d.get("archiv_ignoriert")) == 1, d)
    aid = rest_recall("Welche Portnummer hat der Kranich Dienst? 48213", "auto")["archiv"][0]["archiv_id"]
    st, d = req("POST", "/api/v1/memory/recall_used", {"archiv": [aid, 999999999]}, bearer=S["tm"])
    h = pg("SELECT hits, last_hit FROM mem_archiv WHERE id=?", (aid,))[0]
    ok("recall_used nur archiv: gezaehlt, Unbekanntes ignoriert, hits/last_hit", st == 200 and d.get("archiv_gezaehlt") == 1
       and d.get("archiv_ignoriert") == [999999999] and h[0] == 1 and h[1] and abs(h[1] - time.time()) < 60, (st, d, h))
    # je Abruf und id einmal: das Stueck wurde in diesem Lauf zweimal ueber den Server gezeigt (p_byte_gleich, oben)
    d2 = req("POST", "/api/v1/memory/recall_used", {"archiv": [aid]}, bearer=S["tm"])[1]
    d3 = req("POST", "/api/v1/memory/recall_used", {"archiv": [aid]}, bearer=S["tm"])[1]
    ok("recall_used archiv: je Abruf einmal, danach nicht mehr gezaehlt", d2.get("archiv_gezaehlt") == 1 and d3.get("archiv_gezaehlt") == 0
       and d3.get("archiv_ignoriert") == [] and pg("SELECT hits FROM mem_archiv WHERE id=?", (aid,))[0][0] == 2, (d2, d3))
    st, d = req("POST", "/api/v1/memory/recall_used", {"archiv": "x"}, bearer=S["tm"])
    ok("recall_used archiv ungueltig -> 400", st == 400, (st, d))
    st, d = req("POST", "/api/v1/memory/recall_used", {}, bearer=S["tm"])
    ok("recall_used ohne ids und archiv -> 400 wie bisher", st == 400, (st, d))
    mid = rest_recall("Wie viele Knoten hat der Proxmox Cluster?", "nie")["treffer"][0]["id"]
    aid2 = rest_recall("Kranich Dienst neu starten", "immer")["archiv"][0]["archiv_id"]
    st, d = req("POST", "/api/v1/memory/recall_used", {"ids": [mid], "archiv": [aid2]}, bearer=S["tm"])
    ok("recall_used ids + archiv: beide gezaehlt", st == 200 and d.get("gezaehlt") == 1 and d.get("archiv_gezaehlt") == 1, d)


def p_mcp():
    from saga import tools
    names = [x.name for x in tools.for_mcp()]
    ok("MCP: Archiv-Werkzeuge nach den Gedaechtnis-Werkzeugen (Stufe 1b: + archiv_markieren)",
       names[-6:-2] == ["archiv_lesen", "archiv_sitzungen", "archiv_loeschen", "archiv_markieren"], names[-7:])
    ok("MCP: archiv_loeschen destruktiv, nie Kollegin", tools.get("archiv_loeschen").destructive
       and not any(x.kollegin for x in tools.REGISTRY if x.name.startswith("archiv_")))
    out = tools.call(TA, "recall", {"text": "Welche Portnummer hat der Kranich Dienst? 48213", "projekt": "Beispiel"})
    ok("MCP recall: Standard auto bringt das Archiv im Rahmen", '"archiv_id"' in out and "<saga-data" in out and "48213" in out, out[-400:])
    out = tools.call(TA, "archiv_sitzungen", {"kanal": "chat"})
    ok("MCP archiv_sitzungen", '"such-2"' in out and 'source="memory:archiv"' in out, out[-300:])
    aid = pg("SELECT id FROM mem_archiv WHERE uid=? AND text LIKE '%48213%' ORDER BY id LIMIT 1", (A,))[0][0]
    out = tools.call(TA, "archiv_lesen", {"id": aid, "nachbarn": 1})
    ok("MCP archiv_lesen mit Nachbarn", "48213" in out and '"nachher"' in out, out[-300:])
    try:
        tools.call(TB, "archiv_lesen", {"id": aid})
        ok("MCP archiv_lesen fremdes Stueck -> Fehler", False)
    except Exception as ex:  # noqa: BLE001
        ok("MCP archiv_lesen fremdes Stueck -> 404", getattr(ex, "status", None) == 404, ex)
    sid = pg("SELECT id FROM mem_archiv_sitzung WHERE uid=? AND sitzung='such-2'", (A,))[0][0]
    out = tools.call(TA, "archiv_loeschen", {"sitzungen": [sid]})
    ok("MCP archiv_loeschen ohne trocken: nur gezaehlt", '"trocken": true' in out and pg("SELECT count(*) FROM mem_archiv WHERE sitzung_id=?", (sid,))[0][0] == 1, out[-200:])
    out = tools.call(TA, "archiv_loeschen", {"sitzungen": [sid], "trocken": False})
    ok("MCP archiv_loeschen trocken false: geloescht", '"trocken": false' in out and not pg("SELECT 1 FROM mem_archiv WHERE sitzung_id=?", (sid,)), out[-200:])
    r = memory.recall(A, "Rhabarber Streusel Rezept", None, None, TA, count=False, archiv="immer")
    ok("geloeschtes Stueck nicht mehr in der Suche (Cache verworfen)", not any("Rhabarber" in x["kurz"] for x in r.get("archiv") or []), r.get("archiv"))


def p_leistung():
    import numpy as np
    from saga import memory_archiv_embed as E
    U = "arch-perf-" + secrets.token_hex(3)
    N = 50000
    rng = np.random.default_rng(2675)
    try:
        with db.connect() as c, c:
            MA.setzen(c, U, True)
            sid = c.execute("INSERT INTO mem_archiv_sitzung (uid, kanal, sitzung, beginn, ende, angelegt, geaendert) VALUES (?,?,?,?,?,?,?) RETURNING id",
                            (U, "claude-code", "perf", NOW, NOW, NOW, NOW)).fetchone()[0]
            rows = []
            for i in range(N):
                v = rng.standard_normal(1024).astype(np.float32)
                v /= np.linalg.norm(v)
                vb, bb = E.to_bytes(v)
                rows.append((U, sid, "claude-code", "", i, 0, NOW - i, f"h{i}", f"Stueck {i} Wort{i % 997} Thema{i % 31}", vb, bb, "perf-1024", f"t{i}", NOW))
            for k in range(0, N, 5000):
                c.executemany("INSERT INTO mem_archiv (uid, sitzung_id, kanal, projekt, nr, teil, zeit, paar_hash, text, vec, bits, model, text_hash, angelegt) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows[k:k + 5000])
        q = rng.standard_normal(1024).astype(np.float32)
        q /= np.linalg.norm(q)
        MA.suche(U, "Thema7 Wort12", q, "perf-1024", 5)                  # laedt die Bits
        ts = []
        for _ in range(5):
            t0 = time.perf_counter()
            out = MA.suche(U, "Thema7 Wort12", q, "perf-1024", 5)
            ts.append((time.perf_counter() - t0) * 1000)
        ts.sort()
        ok(f"Leistung: Suche bei {N} Stuecken (1024 Dim.) Median {ts[2]:.0f} ms (<= 150)", ts[2] <= 150 and out is not None, ts)
        ids, mat = E.bits(db.connect().__enter__(), U, "perf-1024")
        ok(f"Bits im Speicher: {mat.nbytes // 1024} KB fuer {N} Stuecke", mat.shape == (N, 128) and mat.nbytes == N * 128)
    finally:
        pg("DELETE FROM mem_archiv WHERE uid=?", (U,))
        pg("DELETE FROM mem_archiv_sitzung WHERE uid=?", (U,))
        pg("DELETE FROM user_kv WHERE uid=?", (U,))
        E.vergessen(U)


def p_leistung_lang():
    """4007: Stuecke in echter Laenge (ausgelagerter tsvector). Frueher las die Stichwortsuche jeden tsvector (Seq-Scan und
    ts_rank_cd): Sekunden je Frage. Dazu Rang der Kandidaten, Konto- und Filtergrenze, Planer-Schalter danach wieder normal."""
    import numpy as np
    U, V, N = "arch-lang-" + secrets.token_hex(3), "arch-lang2-" + secrets.token_hex(3), 6000
    rng = np.random.default_rng(4007)
    haeufig = [f"alltag{chr(97 + i)}" for i in range(14)]                       # je Wort in rund einem Viertel der Stuecke
    vok = np.array([f"wort{i}" for i in range(20000)])
    ziel = "Kranich Kolibri Laterne Zielstueck"
    try:
        with db.connect() as c, c:
            for u in (U, V):
                MA.setzen(c, u, True)
                sid = c.execute("INSERT INTO mem_archiv_sitzung (uid, kanal, sitzung, beginn, ende, angelegt, geaendert) VALUES (?,?,?,?,?,?,?) RETURNING id",
                                (u, "claude-code", "lang", NOW, NOW, NOW, NOW)).fetchone()[0]
                rows = []
                for i in range(N if u == U else 3):
                    w = list(vok[rng.integers(0, len(vok), 420)]) + [h for h in haeufig if rng.random() < 0.25]
                    if i == 1 or u == V:                                         # das aelteste Stueck mit allen Worten der Frage
                        w += ziel.split() + haeufig[:3]
                    rows.append((u, sid, "claude-code", "", i, 0, NOW - (N - i), f"l{i}", " ".join(w), f"lt{i}", NOW))
                c.executemany("INSERT INTO mem_archiv (uid, sitzung_id, kanal, projekt, nr, teil, zeit, paar_hash, text, text_hash, angelegt) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        with db.connect() as c:                                                  # wie Autovacuum (Statistik fuer den Planer)
            c.execute("ANALYZE mem_archiv")
            c.commit()
        frage = ziel + " " + " ".join(haeufig[:12])
        # Vergleich mit dem frueheren SQL in derselben Datenbank statt fester Millisekunden (jede Maschine misst anders)
        w15 = haeufig + ["kranich"]
        tq = " || ".join(["plainto_tsquery('simple', ?)"] * len(w15))
        neu, alt = [], []
        with db.connect() as c:
            for _ in range(3):
                t0 = time.perf_counter()
                MA._stichwort_ids(c, w15, 0, w15, "uid=?", [U], NOW, False)
                t1 = time.perf_counter()
                c.execute(f"SELECT id FROM mem_archiv WHERE uid=? AND tsv @@ ({tq}) ORDER BY ts_rank_cd(tsv, ({tq}), 32) DESC, id DESC LIMIT 100",
                          [U] + w15 + w15).fetchall()
                neu.append((t1 - t0) * 1000)
                alt.append((time.perf_counter() - t1) * 1000)
        neu, alt = sorted(neu)[1], sorted(alt)[1]
        ok(f"4007 Leistung: {N} lange Stuecke, 15 Worte: {neu:.0f} ms statt {alt:.0f} ms (hoechstens die Haelfte)", neu <= alt / 2, (neu, alt))
        out = MA.suche(U, ziel + " " + " ".join(haeufig[:3]), None, None, 5)
        ok("4007 Stueck mit allen Worten steht vorn, obwohl Tausende einzelne Worte treffen", out and out[0]["nr"] == 1, out)
        with db.connect() as c:
            worte = memory.keywords(frage)
            ids = MA._stichwort_ids(c, worte, 0, worte, "uid=?", [U], NOW, False)
            wem = {r[0] for r in c.execute("SELECT DISTINCT uid FROM mem_archiv WHERE id = ANY(?)", (ids,)).fetchall()}
            ok("4007 Kandidaten: hoechstens K_KW und nur aus dem eigenen Konto", len(ids) == MA.K_KW and wem == {U}, (len(ids), wem))
            hinten = c.execute("SELECT id, nr FROM mem_archiv WHERE uid=? AND NOT id = ANY(?) AND tsv @@ plainto_tsquery('simple', ?) LIMIT 1",
                               (U, ids, worte[-1])).fetchone()           # trifft, liegt aber hinter der Grenze
            ok("4007 Kandidaten: Filter gilt vor dem Kappen",
               MA._stichwort_ids(c, worte, 0, worte, "uid=? AND nr=?", [U, hinten[1]], NOW, False) == [hinten[0]], tuple(hinten))
            an = [c.execute(f"SHOW {x}").fetchone()[0] for x in ("enable_seqscan", "enable_indexscan")]
            ok("4007 Planer-Schalter nach der Abfrage wieder an", an == ["on", "on"], an)
        # Pruefer: 120 Stuecke mit zwei von drei seltenen Worten (kein Treffer nach bewerten) duerfen den einen Treffer nicht verdraengen
        with db.connect() as c, c:
            sid = c.execute("INSERT INTO mem_archiv_sitzung (uid, kanal, sitzung, beginn, ende, angelegt, geaendert) VALUES (?,?,?,?,?,?,?) RETURNING id",
                            (V, "claude-code", "tor", NOW, NOW, NOW, NOW)).fetchone()[0]
            c.executemany("INSERT INTO mem_archiv (uid, sitzung_id, kanal, projekt, nr, teil, zeit, paar_hash, text, text_hash, angelegt) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          [(V, sid, "claude-code", "", 100 + i, 0, NOW - 60, f"n{i}", f"node1 node2 Lauf{i}", f"nt{i}", NOW) for i in range(120)]
                          + [(V, sid, "claude-code", "", 99, 0, NOW - 60, "ziel", "node3 kranich laterne", "ziel", NOW)])
        out = MA.suche(V, "node1 node2 node3 kranich laterne", None, None, 5)
        ok("4007 Nicht-Treffer verdraengen keinen Treffer aus der Vorauswahl", [x["nr"] for x in out] == [99], out)
        # Pruefer 2: der Index zerlegt pg_dump in zwei Worte - 120 Stuecke mit "pg dump" (kein Treffer) vor dem einen Treffer
        with db.connect() as c, c:
            c.executemany("INSERT INTO mem_archiv (uid, sitzung_id, kanal, projekt, nr, teil, zeit, paar_hash, text, text_hash, angelegt) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          [(V, sid, "claude-code", "", 300 + i, 0, NOW - 60, f"p{i}", f"pg dump Lauf{i}", f"pt{i}", NOW) for i in range(120)]
                          + [(V, sid, "claude-code", "", 299, 0, NOW - 60, "ziel2", "backup restore", "ziel2", NOW)])
        out = MA.suche(V, "pg_dump backup restore", None, None, 5)
        ok("4007 zerlegte Stichworte verdraengen keinen Treffer ", [x["nr"] for x in out] == [299], out)
        # Pruefer 3: gleich viele Worte im Index, aber bewerten findet im aelteren Stueck auch das Teilwort (fehlercode)
        with db.connect() as c, c:
            c.executemany("INSERT INTO mem_archiv (uid, sitzung_id, kanal, projekt, nr, teil, zeit, paar_hash, text, text_hash, angelegt) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                          [(V, sid, "claude-code", "", 500 + i, 0, NOW - 60, f"q{i}", f"server backup Lauf{i}", f"qt{i}", NOW) for i in range(120)]
                          + [(V, sid, "claude-code", "", 499, 0, NOW - 86400, "ziel3", "server backup fehlercode", "ziel3", NOW)])
        out = MA.suche(V, "server backup fehler", None, None, 3)
        ok("4007 bester Treffer steht vorn, auch wenn der Index ihn hinter 100 frischere stellt", out and out[0]["nr"] == 499, out)
        out = MA.suche(V, "node3\x00 kranich laterne", None, None, 3)          # Pruefer 4: MCP reicht NUL aus JSON durch
        ok("4007 NUL-Zeichen in der Frage: Suche laeuft weiter", out and out[0]["nr"] == 99, out)
    finally:
        for u in (U, V):
            pg("DELETE FROM mem_archiv WHERE uid=?", (u,))
            pg("DELETE FROM mem_archiv_sitzung WHERE uid=?", (u,))
            pg("DELETE FROM user_kv WHERE uid=?", (u,))


def aufraeumen():
    for u in (A, B):
        pg("DELETE FROM mem_archiv WHERE uid=?", (u,))
        pg("DELETE FROM mem_archiv_sitzung WHERE uid=?", (u,))
        pg("DELETE FROM mem_archiv_sperre WHERE uid=?", (u,))
        pg("DELETE FROM mem_archiv_weg WHERE uid=?", (u,))
        pg("DELETE FROM user_kv WHERE uid=? AND k='memory.archiv'", (u,))
        pg("DELETE FROM immich_key WHERE uid=?", (u,))
        pg("DELETE FROM api_token WHERE uid=? AND name LIKE 'arch-%'", (u,))
        pg("DELETE FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (u,))


def p_nachfiltern():
    """3986: Bestand nachfiltern - alte Stuecke (vor Filter v4) bekommen den neuen Filterstand; sonst bleibt alles, wie es ist
    (keine Echo-Erkennung im Bestand: die hat in Codex-Runde 13 harmlose Ausgaben und Antworten verschluckt)."""
    U = "arch-nf-" + secrets.token_hex(3)
    teil0 = ("Nutzer: alter Stand\nWerkzeug mcp__saga__archiv_lesen: {\"archiv_id\": 7}\nErgebnis: NF-ZITAT Privatklinik\n"
             "Antwort: weiter\nWerkzeug Bash: env | grep TOKEN\nErgebnis: TOKEN=482916\nAntwort: fertig")
    teil1 = "Nutzer (Bezug): alter Stand\nErgebnis: NF-SITZUNGSLISTE\nAntwort: danach"
    fixture = ('Nutzer: f\nWerkzeug Bash: cat fixture.json\nErgebnis: {"archiv_id":7,"status":"offen"}\nAntwort: NF-FIX-BLEIBT')
    lang = ("Nutzer: p\nAntwort: " + "x" * 5850 + "\nWerkzeug Bash: pwd\nWerkzeug mcp__saga__archiv_lesen: {}\n"
            "Ergebnis: NF-PWD-BLEIBT")
    lang1 = "Nutzer (Bezug): p\nErgebnis: " + MA.ECHO_TEXT + "\nAntwort: NF-SCHLUSS-BLEIBT"
    yaml_ = "Nutzer: dsn root:NFDSN7Birke@tcp(db:3306)/app\nAntwort: ok"
    sauber = "Nutzer: harmlos\nAntwort: nichts Geheimes"
    viel = "Nutzer: v\nErgebnis: " + "TOKEN=123456\n" * 250 + "NF-MITTE-BLEIBT\n" + "TOKEN=123456\n" * 250 + "Antwort: NF-ENDE"
    assert len(viel) < 8000
    try:
        with db.connect() as c, c:
            MA.setzen(c, U, True)
            sid = c.execute("INSERT INTO mem_archiv_sitzung (uid, kanal, sitzung, beginn, ende, angelegt, geaendert) VALUES (?,?,?,?,?,?,?) "
                            "RETURNING id", (U, "claude-code", "nf", NOW, NOW, NOW, NOW)).fetchone()[0]
            for ph, teil, txt in (("nf-a", 0, teil0), ("nf-a", 1, teil1), ("nf-b", 0, sauber), ("nf-c", 0, fixture),
                                  ("nf-d", 0, lang), ("nf-d", 1, lang1), ("nf-e", 0, yaml_), ("nf-f", 0, viel)):
                c.execute("INSERT INTO mem_archiv (uid, sitzung_id, kanal, nr, teil, zeit, paar_hash, text, text_hash, angelegt, vec, model) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,decode('00','hex'),'m')", (U, sid, "claude-code", 0, teil, NOW, ph, txt, "x", NOW))

        def stand():
            return pg("SELECT paar_hash, teil, text, sensibel, geschwaerzt, vec IS NULL, model, text_hash FROM mem_archiv WHERE uid=? "
                      "ORDER BY paar_hash, teil", (U,))
        s0 = stand()
        tr = MA.nachfiltern(U, trocken=True, log=lambda *_: None)
        ok("3986 nachfiltern trocken: zaehlt 2 geaenderte Stuecke, schreibt nichts", tr["geaendert"] == 2 and stand() == s0, tr)
        o = MA.nachfiltern(U, log=lambda *_: None)
        (a0, a1, b0, c0, d0, d1, e0, f0) = stand()
        ok("3986 nachfiltern: TOKEN-Ziffern und DSN ohne Schema geschwaerzt, sonst Wort fuer Wort wie vorher",
           a0[2] == teil0.replace("TOKEN=482916", "TOKEN=[GEHEIM:wert]") and "NFDSN7Birke" not in e0[2] and "root:[GEHEIM:url]@tcp(db:3306)/app" in e0[2]
           and "Antwort: ok" in e0[2], (a0[2], e0[2]))
        ok("3986 nachfiltern: geaenderte Stuecke sensibel, Vektor weg (neu einbetten), Hash neu; unveraendertes bleibt ganz",
           a0[3] and e0[3] and a0[5] and e0[5] and a0[6] == "" and a0[7] != "x" and o["geaendert"] == 2
           and [a1, b0, c0, d0, d1] == [s0[1], s0[2], s0[3], s0[4], s0[5]], (a0[3:], e0[3:], o))
        ok("3986 nachfiltern: wuerde ein Stueck durch Marken zu lang, bleibt es ganz unveraendert und wird mit id gemeldet (Codex 14)",
           f0 == s0[7] and len(o["zu_lang"]) == 1 and len(tr["zu_lang"]) == 1 and "NF-MITTE-BLEIBT" in f0[2], (o, f0[3:]))
        ok("3986 nachfiltern: harmlose Ausgaben (archiv_id im Fixture, pwd vor Teilgrenze) und Antworten bleiben (Codex 13 A1/A2)",
           "NF-FIX-BLEIBT" in c0[2] and '"archiv_id":7' in c0[2] and "NF-PWD-BLEIBT" in d0[2] and "NF-SCHLUSS-BLEIBT" in d1[2], (c0, d0[2][-120:], d1))
        o2 = MA.nachfiltern(U, log=lambda *_: None)
        ok("3986 nachfiltern zweimal: nichts mehr geaendert (idempotent)", o2["geaendert"] == 0, o2)
    finally:
        with db.connect() as c, c:
            c.execute("DELETE FROM mem_archiv_sitzung WHERE uid=?", (U,))
            c.execute("DELETE FROM user_kv WHERE uid=?", (U,))


def p_filterwechsel():
    """3986: paar_hash haengt am gefilterten Text. Nach einem Filter-Update (anderer Text, gleicher Zeitpunkt) kommt ein
    geloeschtes Paar trotzdem nicht zurueck (Zeit-Schluessel in mem_archiv_weg), und dieselbe Sitzung legt es nicht doppelt ab."""
    U = "arch-fw-" + secrets.token_hex(3)

    def b(sitzung, nutzer):
        return {"kanal": "claude-code", "sitzung": sitzung, "client": "saga-archiv/1",
                "paare": [{"nr": 0, "zeit": T0 + 5.123, "bloecke": [{"art": "nutzer", "text": nutzer}, {"art": "text", "text": "ok"}]}]}
    try:
        with db.connect() as c, c:
            MA.setzen(c, U, True)
        from saga import memory as M_
        fr = "Warum scheitert der Drucker mit TOKEN=[GEHEIM:wert]?"
        ok("3986 Schwaerzungsmarken der (geschwaerzten) Frage sind keine Stichworte (selten/keywords)",
           not any("geheim" in w or w == "wert" for w in MA.selten(fr) + M_.keywords(fr)), (MA.selten(fr), M_.keywords(fr)))
        d1 = MA.ablegen(U, b("fw-1", "Setz TOKEN=4829 bitte"), now=NOW)
        ph1 = pg("SELECT paar_hash FROM mem_archiv WHERE uid=?", (U,))[0][0]
        pg("UPDATE mem_archiv SET paar_hash='alter-filterstand' WHERE uid=?", (U,))      # wie unter einem frueheren Filter
        d2 = MA.ablegen(U, b("fw-1", "Setz TOKEN=4829 bitte"), now=NOW)
        rows = pg("SELECT paar_hash FROM mem_archiv WHERE uid=?", (U,))
        ok("3986 gleiche Sitzung, Paar unter altem paar_hash: uebernommen (neuer Hash), nicht doppelt abgelegt",
           d1["neu"] == 1 and d2["neu"] == 0 and rows == [(ph1,)], (d1, d2, rows))
        # Codex 31 A1: markierte Sitzung unter altem Filterstand, unmarkierte Fortsetzung mit kopiertem Verlauf -> nicht doppelt
        pg("UPDATE mem_archiv SET paar_hash='alter-filterstand-2', text=replace(text, '[GEHEIM:wert]', '4829') WHERE uid=?", (U,))   # v3 kannte TOKEN=<Ziffern> nicht
        pg("UPDATE mem_archiv_sitzung SET sitzung_sensibel=TRUE WHERE uid=? AND sitzung='fw-1'", (U,))
        df = MA.ablegen(U, b("fw-fort", "Setz TOKEN=4829 bitte"), now=NOW)
        nf = pg("SELECT count(*) FROM mem_archiv s JOIN mem_archiv_sitzung x ON x.id=s.sitzung_id WHERE s.uid=? AND x.sitzung='fw-fort'", (U,))
        ok("3986 Fortsetzung einer Sitzung nach Filterwechsel: kopiertes Paar (gleicher Zeitpunkt) gilt als doppelt, nichts neu",
           df["doppelt"] == 1 and df["neu"] == 0 and nf == [(0,)], (df, nf))
        df2 = MA.ablegen(U, b("fw-fort2", "Ganz anders geschnitten, Echo-Vermerk statt Ausgabe"), now=NOW)
        sm = pg("SELECT sitzung_sensibel FROM mem_archiv_sitzung WHERE uid=? AND sitzung='fw-fort2'", (U,))
        ok("3986 Fortsetzung, die der Vergleich nicht erkennt: neues Paar zum Zeitpunkt einer markierten Sitzung -> markiert",
           df2["neu"] == 1 and df2["sitzung_sensibel"] is True and sm == [(True,)], (df2, sm))
        # Codex 34 A1: die Kopie (fw-fort2) belegt den neuen Hash, die Ursprungssitzung waechst danach -> Nachtrag in fw-1
        gw = b("fw-1", "Setz TOKEN=4829 bitte")
        gw["paare"][0]["bloecke"].append({"art": "text", "text": "NACHTRAG-URSPRUNG"})
        pg("UPDATE mem_archiv SET paar_hash=? WHERE uid=? AND sitzung_id=(SELECT id FROM mem_archiv_sitzung WHERE uid=? AND "
           "sitzung='fw-fort2')", (MA.paar_hash("claude-code", T0 + 5.123, gw["paare"][0]["bloecke"]), U, U))
        dg = MA.ablegen(U, gw, now=NOW)
        tg = [r[0] for r in pg("SELECT s.text FROM mem_archiv s JOIN mem_archiv_sitzung x ON x.id=s.sitzung_id WHERE s.uid=? "
                                "AND x.sitzung='fw-1'", (U,))]
        ok("3986 Ursprungssitzung waechst, ihr neuer Hash gehoert schon der Kopie: eigener Hash, Nachtrag nicht verloren",
           dg["doppelt"] == 0 and dg["aktualisiert"] == 1 and any("NACHTRAG-URSPRUNG" in x for x in tg) and len(tg) == 1, (dg, tg))
        # Codex 35 A1: Kopie regulaer loeschen (Sperren fuer Basis-Hash/Zeit) - das Original waechst trotzdem weiter
        sk = pg("SELECT id FROM mem_archiv_sitzung WHERE uid=? AND sitzung='fw-fort2'", (U,))[0][0]
        MA.loeschen(U, {"sitzungen": [sk]}, now=NOW)
        gw["paare"][0]["bloecke"].append({"art": "text", "text": "NACHTRAG-ZWEI"})
        dg2 = MA.ablegen(U, gw, now=NOW)
        tg = " ".join(r[0] for r in pg("SELECT s.text FROM mem_archiv s JOIN mem_archiv_sitzung x ON x.id=s.sitzung_id WHERE s.uid=? "
                                       "AND x.sitzung='fw-1'", (U,)))
        ok("3986 nach Loeschen der Kopie: Original waechst weiter (Sperre der Kopie gilt nicht fuer die lebende Ursprungssitzung)",
           dg2["gesperrt_paare"] == 0 and dg2["aktualisiert"] == 1 and "NACHTRAG-ZWEI" in tg, (dg2, tg[-200:]))
        pg("DELETE FROM mem_archiv_sitzung WHERE uid=? AND sitzung='fw-fort2'", (U,))
        pg("DELETE FROM mem_archiv_weg WHERE uid=?", (U,))
        MA.ablegen(U, b("fw-1", "Setz TOKEN=4829 bitte"), now=NOW)
        # Codex 35 A2: Original und Kopie unmarkiert, dann nur das Original markieren -> die Kopie traegt die Marke mit
        pg("UPDATE mem_archiv_sitzung SET sitzung_sensibel=FALSE WHERE uid=? AND sitzung='fw-1'", (U,))
        MA.ablegen(U, b("fw-kopie", "Ganz andere Fassung derselben Nachricht"), now=NOW)
        s1 = pg("SELECT id FROM mem_archiv_sitzung WHERE uid=? AND sitzung='fw-1'", (U,))[0][0]
        mk = MA.markieren(U, {"sitzungen": [s1], "sensibel": True}, now=NOW)
        km = pg("SELECT sitzung_sensibel FROM mem_archiv_sitzung WHERE uid=? AND sitzung='fw-kopie'", (U,))
        ok("3986 Original nachtraeglich markiert: Sitzung mit Paar zum selben Zeitpunkt (Kopie) ebenfalls markiert",
           mk["sitzungen"] == 1 and mk["geaendert"] == 1 and mk["kopien"] == 1 and km == [(True,)], (mk, km))
        # dasselbe ueber den Upload mit Marke (Chat-Import)
        pg("UPDATE mem_archiv_sitzung SET sitzung_sensibel=FALSE WHERE uid=? AND sitzung IN ('fw-1', 'fw-kopie')", (U,))
        MA.ablegen(U, {**b("fw-1", "Setz TOKEN=4829 bitte"), "sitzung_sensibel": True}, now=NOW)
        km = pg("SELECT sitzung_sensibel FROM mem_archiv_sitzung WHERE uid=? AND sitzung='fw-kopie'", (U,))
        ok("3986 Upload mit Marke markiert vorhandene Kopie ebenfalls", km == [(True,)], km)
        pg("DELETE FROM mem_archiv_sitzung WHERE uid=? AND sitzung='fw-kopie'", (U,))
        pg("UPDATE mem_archiv_sitzung SET sitzung_sensibel=TRUE WHERE uid=? AND sitzung='fw-1'", (U,))
        pg("UPDATE mem_archiv SET paar_hash='alter-filterstand-2', text=replace(text, '[GEHEIM:wert]', '4829') WHERE uid=?", (U,))
        pg("UPDATE mem_archiv_sitzung SET sitzung_sensibel=FALSE WHERE uid=? AND sitzung='fw-1'", (U,))
        pg("UPDATE mem_archiv SET paar_hash=?, text=replace(text, '4829', '[GEHEIM:wert]') WHERE uid=?", (ph1, U))
        uu = "3f2a9c1e-1b2c-4d5e-8f90-123456789abc"
        ok("3986 _gleiches_paar: alter Filter schwaerzte mehr (UUID), verschobene Kuerzung, anderer Inhalt",
           MA._gleiches_paar("Nutzer: KeyboardInterrupt bei [GEHEIM:entropie] im Lauf\nAntwort: ok",
                             f"Nutzer: KeyboardInterrupt bei {uu} im Lauf\nAntwort: ok", ())
           and MA._gleiches_paar("Nutzer: " + "x" * 3990 + " TOKEN=4829 ende", "Nutzer: " + "x" * 3990 + " TOKEN=[GEHE", ())
           and not MA._gleiches_paar("Nutzer: Wo liegt bachstelze-8181?\nAntwort: Im Keller.",
                                     "Nutzer: Wo liegt rotkehlchen-9191?\nAntwort: Im Keller.", ()))
        t_alt = "Nutzer: lauf " + " x [GEHEIM:wert]" * 60 + " ende A"
        t_neu = "Nutzer: lauf " + " x [GEHEIM:wert]" * 60 + " ende B mit Vermerk"
        t0_ = time.time()
        ok("3986 _gleiches_paar linear (viele Marken, abweichendes Ende): schnell und False",
           MA._gleiches_paar(t_alt, t_neu, ()) is False and time.time() - t0_ < 0.5, time.time() - t0_)
        ok("3986 abgeschnittene Marke am Ende ist kein Stichwort (keywords und selten, auch [Daten)",
           all(not any("gehe" in w or "dat" == w[:3] for w in M_.keywords(q_) + MA.selten(q_))
               for q_ in ("Frage zu TOKEN=[GEHEI", "ab " * 1328 + " TOKEN=[GEHEIM:w", "Bild [Dat")),
           [(M_.keywords(q_), MA.selten(q_)) for q_ in ("Frage zu TOKEN=[GEHEI", "x TOKEN=[GEHEIM:w", "Bild [Dat")])
        dn = MA.ablegen(U, b("fw-anders", "Ganz anderer Text zur selben Zeit"), now=NOW)
        ok("3986 ... anderer Inhalt zur selben Zeit in anderer Sitzung bleibt ein eigenes Paar", dn["neu"] == 1 and dn["doppelt"] == 0, dn)
        pg("DELETE FROM mem_archiv_sitzung WHERE uid=? AND sitzung='fw-anders'", (U,))
        # zwei verschiedene Paare derselben Sitzung mit gleichem Zeitpunkt (mehrere Textbloecke einer Nachricht): nie zusammengelegt
        zwei = {"kanal": "claude-code", "sitzung": "fw-z", "client": "saga-archiv/1", "paare": [
            {"nr": 0, "zeit": T0 + 9.5, "bloecke": [{"art": "nutzer", "text": "Erster Block ZWILLING-A"}]},
            {"nr": 1, "zeit": T0 + 9.5, "bloecke": [{"art": "nutzer", "text": "Zweiter Block ZWILLING-B"}]}]}
        dz = MA.ablegen(U, zwei, now=NOW)
        pg("UPDATE mem_archiv SET paar_hash='alt-zwilling-a' WHERE uid=? AND text LIKE '%ZWILLING-A%'", (U,))
        dz2 = MA.ablegen(U, zwei, now=NOW)
        tz = sorted(r[0] for r in pg("SELECT text FROM mem_archiv s JOIN mem_archiv_sitzung x ON x.id=s.sitzung_id "
                                     "WHERE s.uid=? AND x.sitzung='fw-z'", (U,)))
        ok("3986 zwei Paare gleicher Zeit in einer Sitzung: beide bleiben, nur das mit altem Hash wird uebernommen (Nummer zaehlt)",
           dz["neu"] == 2 and dz2["neu"] == 0 and len(tz) == 2 and "ZWILLING-A" in tz[0] and "ZWILLING-B" in tz[1], (dz, dz2, tz))
        zw2 = {"kanal": "claude-code", "sitzung": "fw-t", "client": "saga-archiv/1", "paare": [
            {"nr": 0, "zeit": T0 + 11.5, "bloecke": [{"art": "nutzer", "text": "TOKEN=[GEHEIM:wert]"}, {"art": "text", "text": "eins"}]},
            {"nr": 1, "zeit": T0 + 11.5, "bloecke": [{"art": "nutzer", "text": "TOKEN=[GEHEIM:wert]"}, {"art": "text", "text": "zwei"}]}]}
        ok("Testaufbau: Zwillinge haben denselben Basis-Hash (wie vom Client schon geschwaerzt)",
           MA.paar_hash("claude-code", zw2["paare"][0]["zeit"], zw2["paare"][0]["bloecke"])
           == MA.paar_hash("claude-code", zw2["paare"][1]["zeit"], zw2["paare"][1]["bloecke"]))
        dt = MA.ablegen(U, zw2, now=NOW)
        dt2 = MA.ablegen(U, zw2, now=NOW)
        tt = sorted(r[0] for r in pg("SELECT s.text FROM mem_archiv s JOIN mem_archiv_sitzung x ON x.id=s.sitzung_id "
                                     "WHERE s.uid=? AND x.sitzung='fw-t'", (U,)))
        ok("3986 Zwillinge, die erst nach dem Schwaerzen gleich sind: zwei Paare, erneutes Hochladen unveraendert",
           dt["neu"] == 2 and dt2["unveraendert"] == 2 and len(tt) == 2 and "eins" in tt[0] and "zwei" in tt[1], (dt, dt2, tt))
        einzeln = {**zw2, "paare": [dict(zw2["paare"][1], bloecke=[{"art": "nutzer", "text": "TOKEN=[GEHEIM:wert]"}, {"art": "text", "text": "zwei, ergaenzt"}])]}
        dt3 = MA.ablegen(U, einzeln, now=NOW)          # der Client schickt das letzte Paar beim naechsten Lauf allein
        tt = sorted(r[0] for r in pg("SELECT s.text FROM mem_archiv s JOIN mem_archiv_sitzung x ON x.id=s.sitzung_id "
                                     "WHERE s.uid=? AND x.sitzung='fw-t'", (U,)))
        ok("3986 Zwilling einzeln erneut gesendet: aktualisiert nur sich selbst, der andere bleibt",
           dt3["aktualisiert"] == 1 and dt3["neu"] == 0 and len(tt) == 2 and "eins" in tt[0] and "zwei, ergaenzt" in tt[1], (dt3, tt))
        bh = MA.paar_hash("claude-code", zw2["paare"][0]["zeit"], zw2["paare"][0]["bloecke"])
        pg("INSERT INTO mem_archiv_weg (uid, paar_hash, angelegt) VALUES (?,?,?)", (U, bh, NOW))     # wie eine Loeschung vor 3986
        dv = MA.ablegen(U, {**zw2, "sitzung": "fw-t2"}, now=NOW)
        ok("3986 alte Loeschsperre ueber den Basis-Hash sperrt beide Zwillinge (auch den mit eigenem Hash)",
           dv["gesperrt_paare"] == 2 and dv["neu"] == 0, dv)
        pg("DELETE FROM mem_archiv_weg WHERE uid=? AND paar_hash=?", (U, bh))
        sid = pg("SELECT id FROM mem_archiv_sitzung WHERE uid=? AND sitzung='fw-1'", (U,))[0][0]
        MA.loeschen(U, {"sitzungen": [sid]}, now=NOW)
        weg = [r[0] for r in pg("SELECT paar_hash FROM mem_archiv_weg WHERE uid=?", (U,))]
        ok("3986 Loeschen: paar_hash und Zeit-Schluessel in mem_archiv_weg", any(w.startswith("z") for w in weg) and len(weg) == 2, weg)
        d4 = MA.ablegen(U, b("fw-3", "Mach das bitte anders"), now=NOW)       # anderer Text, gleicher Zeitpunkt
        ok("3986 geloeschtes Paar mit anderem Text (anderer paar_hash), neue Sitzung: gesperrt (Zeit-Schluessel), nichts abgelegt",
           d4["gesperrt_paare"] == 1 and d4["neu"] == 0
           and not pg("SELECT 1 FROM mem_archiv WHERE uid=? AND text LIKE '%Mach das%'", (U,)), d4)
        d5 = MA.ablegen(U, {**b("fw-3", "Mach das bitte anders"), "erneut": True}, now=NOW)
        ok("3986 mit erneut: wieder abgelegt, Zeit-Schluessel aufgehoben", d5["neu"] == 1
           and not any(w.startswith("z") for w in (r[0] for r in pg("SELECT paar_hash FROM mem_archiv_weg WHERE uid=?", (U,)))), d5)
    finally:
        with db.connect() as c, c:
            c.execute("DELETE FROM mem_archiv_sitzung WHERE uid=?", (U,))
            c.execute("DELETE FROM mem_archiv_weg WHERE uid=?", (U,))
            c.execute("DELETE FROM mem_archiv_sperre WHERE uid=?", (U,))
            c.execute("DELETE FROM user_kv WHERE uid=?", (U,))


PARTS = [p_schema, p_schalter, p_rechte, p_ablegen, p_konten, p_lesen, p_loeschen, p_pruefung, p_runde3, p_orakel, p_suche_vorbereiten, p_byte_gleich, p_suche, p_used,
         p_mcp, p_nachfiltern, p_filterwechsel, p_leistung, p_leistung_lang]


def main():
    fk = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeai.py"), str(FP)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        aufraeumen()
        from saga.calendars import _cal_fernet
        S["immich"] = "Imm" + secrets.token_hex(14)
        pg("INSERT INTO immich_key (uid, secret, name, created, base_url) VALUES (?,?,?,?,?)",
           (A, _cal_fernet().encrypt(S["immich"].encode()).decode(), "t", time.time(), "http://127.0.0.1:1"))
        memory_geheim.vergessen()
        S["tm"] = token(A, ["memory", "mcp"], name="arch-mem")
        for p in PARTS:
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
    print(f"\nGedaechtnis-Archiv {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
