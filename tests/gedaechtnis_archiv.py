"""Gedaechtnis-Archiv Stufe 1 (2675, saga/memory_archiv.py, docs/MEMORY.md 15) gegen den laufenden Test-Server.

Prueft: Migration 57 (drei Tabellen, tsvector); Schalter PUT /api/account/memory {"archiv"}; Ablegen POST
/api/v1/memory/archiv (Bereich memory, Token mit roots 403, ohne Token 401, Archiv aus 409 archiv_aus, Eingaben 400,
413 ueber 2 MB, Ratenbegrenzung 30/min): Geheimnisse geschwaerzt (Muster und bekannter Wert des Kontos), Echo-Sperre,
sensible Quellen, Kopf/Ende, lange Paare in Teilen (<= 6000 Zeichen, Bezug), erneutes Hochladen ohne Doppel, geaendertes
Paar aktualisiert (Vektor verworfen), dasselbe Paar in einer anderen Sitzung "doppelt"; Konten getrennt (Liste, Lesen,
Loeschen); Sitzungsliste (Filter), Lesen mit Nachbarn; Loeschen nach Sitzung (Grabstein, erneut) und nach Zeitraum
(Sperre), trocken, Eingabefehler; Konto loeschen; kein Inhalt im Log.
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
    for name, eing, aus in werkzeug or ():
        bl += [{"art": "werkzeug", "name": name, "text": eing}, {"art": "ergebnis", "text": aus}]
    return {"nr": nr, "zeit": zeit, "bloecke": bl}


def sitzung_a():
    lang = "\n".join(f"Protokollzeile {k:03d} des Testlaufs" for k in range(1, 301))
    return {"kanal": "claude-code", "sitzung": "sitz-a-0001", "projekt": "Beispiel", "zweig": "main", "client": "saga-archiv/1", "paare": [
        paar(0, T0, "Wie lege ich die Leuchtturm-Tabelle an?", "Mit einer Migration, Nummer 4711.",
             [("Bash", f"export GH_TOKEN={GH} && psql -c 'select 1'", "1 Zeile"),
              ("Read", "/arbeit/beispiel/.env", "DB_PASSWORD=EnvGeheim-Wert-123"),
              ("mcp__saga__recall", "{\"text\": \"Leuchtturm\"}", "ECHO-ERINNERUNG Inhalt"),
              ("Bash", "pytest -q", lang)]),
        paar(1, T0 + 60, "Und der Index auf der Leuchtturm-Tabelle?", "GIN-Index auf tsv, dann ist die Suche schnell."),
        paar(2, T0 + 120, "Was steht im Immich-Schluessel?", "Der Schluessel lautet " + S["immich"] + " und bleibt geheim."),
    ]}


# --- Teile ------------------------------------------------------------------------------------------------------------------
def p_schema():
    v = pg("SELECT max(v) FROM schema_version")[0][0]
    ok(f"Schema-Stand {v} >= 57, Code {db.SCHEMA_VERSION}", v >= 57 and db.SCHEMA_VERSION >= 57 and 57 in db.MIGRATIONS)
    tabs = {r[0] for r in pg("SELECT table_name FROM information_schema.tables WHERE table_name LIKE 'mem_archiv%'")}
    ok("Tabellen mem_archiv, mem_archiv_sitzung, mem_archiv_sperre", tabs == {"mem_archiv", "mem_archiv_sitzung", "mem_archiv_sperre"}, tabs)
    gen = pg("SELECT is_generated FROM information_schema.columns WHERE table_name='mem_archiv' AND column_name='tsv'")
    ok("tsv ist eine erzeugte Spalte (Volltext ohne Erweiterung)", gen and gen[0][0] == "ALWAYS", gen)
    from saga.userdata import USER_TABLES
    ok("Konto loeschen kennt die Tabellen (Stuecke vor Sitzungen)",
       USER_TABLES.index("mem_archiv") < USER_TABLES.index("mem_archiv_sitzung") and "mem_archiv_sperre" in USER_TABLES)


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
    for p_ in (f"/api/v1/memory/archiv/{mid}?nachbarn=9", "/api/v1/memory/archiv/abc", "/api/v1/memory/archiv/999999999"):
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
    ok("Loeschen nach Zeitraum: Stuecke des Tages weg, leere Sitzung mit Grabstein, Sperre eingetragen",
       st == 200 and d["stuecke"] >= 2 and left == 0 and pg("SELECT geloescht IS NOT NULL FROM mem_archiv_sitzung WHERE id=?", (S["sitz_a2"],))[0][0]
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
    from saga.userdata import delete_user_data
    delete_user_data(U)
    ok("Konto loeschen: Archiv, Sitzungen, Sperren weg", not pg("SELECT 1 FROM mem_archiv WHERE uid=?", (U,))
       and not pg("SELECT 1 FROM mem_archiv_sitzung WHERE uid=?", (U,)) and not pg("SELECT 1 FROM mem_archiv_sperre WHERE uid=?", (U,)))


def aufraeumen():
    for u in (A, B):
        pg("DELETE FROM mem_archiv WHERE uid=?", (u,))
        pg("DELETE FROM mem_archiv_sitzung WHERE uid=?", (u,))
        pg("DELETE FROM mem_archiv_sperre WHERE uid=?", (u,))
        pg("DELETE FROM user_kv WHERE uid=? AND k='memory.archiv'", (u,))
        pg("DELETE FROM immich_key WHERE uid=?", (u,))
        pg("DELETE FROM api_token WHERE uid=? AND name LIKE 'arch-%'", (u,))


PARTS = [p_schema, p_schalter, p_rechte, p_ablegen, p_konten, p_lesen, p_loeschen]


def main():
    fk = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeai.py"), str(FP)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        aufraeumen()
        from saga.calendars import _cal_fernet
        S["immich"] = "Imm" + secrets.token_hex(14)
        pg("INSERT INTO immich_key (uid, secret, name, created, base_url) VALUES (?,?,?,?,?)",
           (A, _cal_fernet().encrypt(S["immich"].encode()).decode(), "t", time.time(), "http://127.0.0.1:1"))
        memory_geheim.vergessen()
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
