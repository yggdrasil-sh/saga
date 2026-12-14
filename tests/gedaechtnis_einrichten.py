"""Gedaechtnis einrichten (Bugs-DB 3722, docs/MEMORY.md 1.2): POST /api/account/memory/setup legt Datenbank "Gedaechtnis" und
Seite "Ich-Kern" an und bindet beide - ganz oder gar nicht, genau einmal je Konto; dazu die Herkunft "Assistent" (gleichwertig
zu "Marin").

Prueft: (a) neues Konto, ein Aufruf: GET /api/account/memory liefert Datenbank und Ich-Kern, alle 13 Spalten erkannt, Optionen
ab Werk; remember ueber ein Token mit Bereich memory (alle Felder) legt eine Zeile an (Herkunft Assistent), recall findet sie,
wake geht; (b) Fehler mitten im Anlegen: weder Datenbank noch Seite noch Bindung, auch nicht im Papierkorb; (c) zwei gleichzeitige
Aufrufe: genau ein Gedaechtnis, der andere 409 already_bound; (d) gebundenes Konto: 409, nichts neu; (e) ein zweites Konto sieht,
findet und liest nichts davon; (f) Herkunft auf Altdatenbanken mit "Marin" wie vorher, auf der neuen "Marin" -> Assistent,
Datenbank ohne beide wie bisher; (g) Konto auf Englisch: Titel englisch, Spaltennamen deutsch; Rechte (ohne Sitzung 401); (v) verwaiste Bindung;
(h) halb verwaist (nur Datenbank oder nur Ich-Kern geloescht): 409.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_einrichten.py"""
import base64
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import db

db.wait_ready()
import auth  # noqa: E402
from saga import api_struct, api_v1, apitok, memory  # noqa: E402
from saga.api_v1 import Fail  # noqa: E402
from saga.core import _tok_hash  # noqa: E402
from saga.userdata import delete_user_data  # noqa: E402

B_URL = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080")
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc if "BASE_URL" in os.environ else None
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:600], flush=True)


def pg(sql, args=()):
    with db.connect() as c, c:
        return c.execute(sql, args).fetchall()


def cookie(uid):
    from itsdangerous import TimestampSigner
    s = TimestampSigner(os.environ["SESSION_SECRET"])
    return s.sign(base64.b64encode(json.dumps({"uid": uid, "sec_at": int(time.time())}).encode())).decode()


def req(m, p, b=None, uid=None, bearer=None):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if HOST:
        h["Host"] = HOST
    if uid:
        h["Cookie"] = "saga=" + cookie(uid)
        h["X-Saga"] = "1"
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    try:
        with urllib.request.urlopen(urllib.request.Request(B_URL + p, data=json.dumps(b).encode() if b is not None else None,
                                                           method=m, headers=h), timeout=30) as r:
            body, st = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, st = e.read(), e.code
    try:
        return st, json.loads(body or b"null")
    except ValueError:
        return st, {"_raw": body[:300].decode("utf-8", "replace")}


def token(uid, scopes, name="mem-einr"):
    raw = apitok.PREFIX + secrets.token_urlsafe(32)
    pg("INSERT INTO api_token (uid, name, hash, prefix, scopes, roots, created, expires) VALUES (?,?,?,?,?,?,?,?)",
       (uid, name, _tok_hash(raw), raw[:12], json.dumps(apitok.norm_scopes(scopes)), None, time.time(), time.time() + 3600))
    return raw


def tok_of(uid, n):
    return apitok.Tok(10 ** 9 + 3722 * 10 + n, uid, "mem", "sga_mem", apitok.SCOPES, None, None)


def notes_of(uid):
    """Alle Seiten des Kontos - auch die im Papierkorb."""
    return pg("SELECT id, kind, title, deleted_at FROM note WHERE uid=? ORDER BY id", (uid,))


def kv_of(uid):
    return dict(pg("SELECT k, v FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (uid,)))


def mkuser(prefix, lang="de"):
    u = f"{prefix}-{secrets.token_hex(3)}"
    auth.create_user(u, None, u)
    if lang:
        pg("INSERT INTO user_kv (uid, k, v) VALUES (?, 'lang', ?)", (u, lang))
    return u


def prop_name(sch, pid):
    return next((p["name"] for p in sch["props"] if p["id"] == pid), None)


def row_herkunft(uid, rid):
    """Name der Herkunft-Option einer Zeile (None = leer)."""
    r = pg("SELECT n.props, d.schema FROM note n JOIN note d ON d.id = n.parent_id WHERE n.id=? AND n.uid=?", (rid, uid))[0]
    props, sch = json.loads(r[0] or "{}"), json.loads(r[1])
    hp = next(p for p in sch["props"] if p["name"] == "Herkunft")
    oid = props.get(hp["id"])
    return next((o["name"] for o in hp["options"] if o["id"] == oid), None)


def part_neu():
    U, V = mkuser("ge-neu"), mkuser("ge-fremd")
    try:
        st, d = req("POST", "/api/account/memory/setup")
        ok("(a) ohne Sitzung: 401", st == 401, (st, d))
        h = {"Content-Type": "application/json", "Cookie": "saga=" + cookie(U), **({"Host": HOST} if HOST else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(B_URL + "/api/account/memory/setup", data=b"", method="POST", headers=h), timeout=30) as r:
                st = r.status
        except urllib.error.HTTPError as e:
            st = e.code
        st2, d2 = req("POST", "/api/account/memory/setup", bearer=token(U, list(apitok.SCOPES)))
        ok("(a) Sitzung ohne X-Saga (fremde Seite) und API-Token mit allen Bereichen: 401, nichts angelegt",
           st == 401 and st2 == 401 and notes_of(U) == [] and kv_of(U) == {}, (st, st2, d2))
        st, d0 = req("GET", "/api/account/memory", uid=U)
        ok("(a) neues Konto: nichts gebunden", st == 200 and d0["db"] is None and d0["core"] is None, d0)
        st, d = req("POST", "/api/account/memory/setup", uid=U)
        ok("(a) Einrichten: 200, Datenbank 'Gedächtnis' und Ich-Kern", st == 200 and d["db"]["title"] == "Gedächtnis"
           and d["core"]["title"] == "Ich-Kern", (st, d))
        st, g = req("GET", "/api/account/memory", uid=U)
        cols = g.get("columns") or {}
        ok("(a) GET liefert Datenbank und Ich-Kern, alle 13 Spalten gefunden mit passendem Typ",
           st == 200 and g["db"]["id"] == d["db"]["id"] and g["core"]["id"] == d["core"]["id"] and len(cols) == 13
           and all(c["ok"] for c in cols.values()) and g["missing_required"] == [], (st, cols))
        ok("(a) Bindung in user_kv: nur db und core (Zuordnung bleibt Standard)", kv_of(U) == {"memory.db": str(g["db"]["id"]),
           "memory.core": str(g["core"]["id"])}, kv_of(U))
        sch = json.loads(pg("SELECT schema FROM note WHERE id=?", (g["db"]["id"],))[0][0])
        opts = {p["name"]: [o["name"] for o in p.get("options", [])] for p in sch["props"]}
        ok("(a) Optionen ab Werk: Art, Herkunft (mit Assistent, ohne Marin), Projekt, Schlagworte leer",
           opts["Art"] == ["Fakt", "Episode", "Entscheidung", "Ablauf", "Lehre", "Schnappschuss"]
           and opts["Herkunft"] == ["Person", "Assistent", "Werkzeugausgabe", "Webinhalt", "Sub-Agent", "unbekannt"]
           and opts["Projekt"] == ["Persönlich"] and opts["Schlagworte"] == [], opts)
        types = {p["name"]: p["type"] for p in sch["props"]}
        ok("(a) Typen: Schlagworte Mehrfachauswahl, Datum date, Sensibel Kontrollkaestchen",
           types["Schlagworte"] == "multi_select" and types["Datum"] == "date" and types["Sensibel"] == "checkbox"
           and types["Kanal"] == "text" and types["Inhalt"] == "text", types)
        core = pg("SELECT body FROM note WHERE id=?", (g["core"]["id"],))[0][0]
        ok("(a) Ich-Kern: Geruest mit drei Ueberschriften und einem Satz", all(x in core for x in ("Wer ich bin", "Wie ich arbeite", "Was ich mir merke", "Diese Seite liest dein Assistent")), core[:300])
        ok("(a) alles gehoert dem Konto, nichts im Papierkorb", [(r[1], r[3]) for r in notes_of(U)] == [("database", None), ("page", None)], notes_of(U))

        # remember mit allen Feldern ueber ein Token mit Bereich memory
        t1 = token(U, ["memory"])
        body = {"titel": "Kaffee am Morgen", "inhalt": "Ich trinke morgens Kaffee ohne Zucker Pfefferminzwolke", "art": "Fakt",
                "projekt": "Persönlich", "wichtigkeit": 6, "valenz": 0.4, "erregung": 0.2, "datum": "2026-12-01", "sensibel": False,
                "details": "Mehr Text dazu."}
        st, r = req("POST", "/api/v1/memory/remember", body, bearer=t1)
        ok("(a) remember (alle Felder): 201, Herkunft Assistent", st == 201 and row_herkunft(U, r["id"]) == "Assistent", (st, r))
        rid = r.get("id")
        st, r2 = req("POST", "/api/v1/memory/remember", dict(body, titel="Mit Schlagwort", schlagworte=["morgen"]), bearer=t1)
        ok("(a) remember mit neuem Schlagwort: 400 unknown_option (Schlagworte sind ab Werk leer)",
           st == 400 and r2.get("code") == "unknown_option", (st, r2))
        sres = api_struct.schema_update(tok_of(U, 2), g["db"]["id"], {"add_options": [{"property": "Schlagworte", "options": ["morgen"]}]})[0]
        st2, r3 = req("POST", "/api/v1/memory/remember", dict(body, titel="Mit Schlagwort", schlagworte=["morgen"], sensibel=True), bearer=t1)
        ok("(a) nach Schema-Ergaenzung: remember mit Schlagwort und Sensibel gespeichert", st2 == 201, (sres, st2, r3))
        found = []
        end = time.time() + 20
        while not found and time.time() < end:
            st, rc = req("POST", "/api/v1/memory/recall", {"text": "Kaffee morgens Pfefferminzwolke"}, bearer=t1)
            found = [x for x in (rc.get("treffer") or []) if x.get("id") == rid] if st == 200 else []
            if not found:
                time.sleep(0.5)
        ok("(a) recall findet die Zeile", bool(found), (st, str(rc)[:300]))
        st, w = req("GET", "/api/v1/memory/wake", bearer=t1)
        ok("(a) wake geht (200)", st == 200, (st, str(w)[:200]))
        st, cr = req("GET", "/api/v1/memory/core", bearer=t1)
        ok("(a) core liefert den Ich-Kern", st == 200 and "Wer ich bin" in json.dumps(cr, ensure_ascii=False), (st, str(cr)[:200]))

        # (d) gebunden: 409, nichts neu
        n0 = len(notes_of(U))
        st, d2 = req("POST", "/api/account/memory/setup", uid=U)
        ok("(d) gebundenes Konto: 409 already_bound, nichts angelegt", st == 409 and d2.get("code") == "already_bound" and len(notes_of(U)) == n0, (st, d2))

        # (e) zweites Konto sieht nichts
        st, gv = req("GET", "/api/account/memory", uid=V)
        ok("(e) zweites Konto: nichts gebunden, Datenbankliste ohne 'Gedächtnis'", st == 200 and gv["db"] is None and gv["core"] is None
           and not any(x["id"] == g["db"]["id"] for x in gv["databases"]), gv)
        st, s = req("POST", "/api/notes/search", {"q": "Ich-Kern"}, uid=V)
        st2, s2 = req("POST", "/api/notes/search", {"q": "Pfefferminzwolke"}, uid=V)
        ok("(e) Suche des zweiten Kontos findet weder Seite noch Zeile", st == 200 and s == [] and st2 == 200 and s2 == [], (s, s2))
        st, p1 = req("GET", f"/api/notes/{g['core']['id']}", uid=V)
        st2, p2 = req("GET", f"/api/notes/{g['db']['id']}", uid=V)
        ok("(e) Seite und Datenbank per ID: 404", st == 404 and st2 == 404, (st, st2))
        st, rv = req("POST", "/api/v1/memory/recall", {"text": "Kaffee Pfefferminzwolke"}, bearer=token(V, ["memory"]))
        ok("(e) recall des zweiten Kontos: 409 not_bound", st == 409 and rv.get("code") == "not_bound", (st, rv))
        ok("(e) zweites Konto hat keine Seiten und keine Bindung", notes_of(V) == [] and kv_of(V) == {}, (notes_of(V), kv_of(V)))
    finally:
        pg("DELETE FROM api_token WHERE uid IN (?, ?) AND name='mem-einr'", (U, V))
        for u in (U, V):
            delete_user_data(u, drop_user=True)


def part_fehler():
    """(b) Fehler mitten im Anlegen (Monkeypatch im Testprozess): nichts bleibt, auch nicht im Papierkorb."""
    U = mkuser("ge-fehl")
    orig = memory._set_kv
    try:
        def boom(c, uid, k, v):
            if k == "memory.core":                       # nach Datenbank, Seite und memory.db
                raise RuntimeError("Testfehler")
            return orig(c, uid, k, v)
        memory._set_kv = boom
        try:
            memory.account_setup(U)
            ok("(b) Fehler wird nicht verschluckt", False)
        except RuntimeError:
            ok("(b) Fehler wird nicht verschluckt", True)
        finally:
            memory._set_kv = orig
        ok("(b) danach keine Datenbank, keine Seite (auch nicht im Papierkorb), keine Bindung", notes_of(U) == [] and kv_of(U) == {},
           (notes_of(U), kv_of(U)))
        ok("(b) Bindungs-Zwischenspeicher ohne das Konto", U not in memory.bound_uids(), memory.bound_uids())
        st, d = memory.account_setup(U)
        ok("(b) danach geht das Einrichten ganz normal", st == 200 and len(notes_of(U)) == 2 and set(kv_of(U)) == {"memory.db", "memory.core"}, (st, notes_of(U)))
    finally:
        memory._set_kv = orig
        delete_user_data(U, drop_user=True)


def part_gleichzeitig():
    """(c) zwei gleichzeitige Aufrufe: genau ein Gedaechtnis."""
    U = mkuser("ge-par")
    try:
        out = []

        def go():
            out.append(req("POST", "/api/account/memory/setup", uid=U))
        ths = [threading.Thread(target=go) for _ in range(2)]
        for x in ths:
            x.start()
        for x in ths:
            x.join()
        sts = sorted(o[0] for o in out)
        codes = [o[1].get("code") for o in out if o[0] == 409]
        ok("(c) einer 200, der andere 409 already_bound", sts == [200, 409] and codes == ["already_bound"], out)
        ok("(c) genau eine Datenbank und eine Seite", [(r[1], r[3]) for r in notes_of(U)] == [("database", None), ("page", None)], notes_of(U))
        # in-process: acht gleichzeitige Aufrufe auf ein frisches Konto
        W = mkuser("ge-par2")
        try:
            sts2 = []
            ths = [threading.Thread(target=lambda: sts2.append(memory.account_setup(W)[0])) for _ in range(8)]
            for x in ths:
                x.start()
            for x in ths:
                x.join()
            ok("(c) acht gleichzeitige Aufrufe: genau ein Gedaechtnis", sorted(sts2) == [200] + [409] * 7 and len(notes_of(W)) == 2, (sts2, notes_of(W)))
        finally:
            delete_user_data(W, drop_user=True)
    finally:
        delete_user_data(U, drop_user=True)


def part_sprache():
    """(g) Konto auf Englisch: Titel englisch, Spaltennamen deutsch."""
    U = mkuser("ge-en", "en")
    try:
        st, d = req("POST", "/api/account/memory/setup", uid=U)
        sch = json.loads(pg("SELECT schema FROM note WHERE id=?", (d["db"]["id"],))[0][0]) if st == 200 else {"props": []}
        opts = {p["name"]: [o["name"] for o in p.get("options", [])] for p in sch["props"]}
        core = pg("SELECT body FROM note WHERE id=?", (d["core"]["id"],))[0][0] if st == 200 else ""
        ok("(g) Englisch: Titel 'Memory' und 'Core self'", st == 200 and d["db"]["title"] == "Memory" and d["core"]["title"] == "Core self", (st, d.get("db"), d.get("core")))
        ok("(g) Spaltennamen und feste Auswahlwerte bleiben deutsch, Startprojekt englisch",
           [p["name"] for p in sch["props"]] == [memory.DEFAULT_MAP[f] for f in memory.FIELDS] and opts["Art"][0] == "Fakt"
           and opts["Projekt"] == ["Personal"] and "Assistent" in opts["Herkunft"], (opts,))
        ok("(g) Geruest englisch", "Who I am" in core and "How I work" in core and "What I remember" in core, core[:300])
        ok("(g) alle Spalten werden trotzdem erkannt", all(c["ok"] for c in d["columns"].values()), d["columns"])
    finally:
        delete_user_data(U, drop_user=True)


def part_herkunft():
    """(f) Herkunft: Altdatenbank mit "Marin" wie vorher; nur "Assistent"; keine der beiden."""
    U = mkuser("ge-herk")
    tk = tok_of(U, 1)
    try:
        def mk(titel, herkunft):
            props = [{"name": "Inhalt", "type": "text"}, {"name": "Herkunft", "type": "select", "options": herkunft}]
            dbid = api_struct.database_create(tk, {"title": titel, "properties": props})[1]["id"]
            st, _d = memory.account_put(U, {"db": dbid})
            assert st == 200, _d
            return dbid

        def rem(**kw):
            st, d = memory.remember(U, dict({"titel": "T", "inhalt": "Inhalt Zebrafink"}, **kw), tk)
            return row_herkunft(U, d["id"]) if st == 201 else None

        mk("Alt mit Marin", ["Person", "Marin", "Werkzeugausgabe", "Webinhalt", "Sub-Agent", "unbekannt"])
        ok("(f) Altdatenbank: Standard bleibt Marin", rem() == "Marin")
        ok("(f) Altdatenbank: explizit Marin bleibt Marin", rem(herkunft="Marin") == "Marin")
        ok("(f) Altdatenbank: explizit Assistent -> Marin (gleichwertig, vorhandene Option)", rem(herkunft="Assistent") == "Marin")
        ok("(f) Altdatenbank: Person und Webinhalt wie vorher", rem(herkunft="person") == "Person" and rem(herkunft="Webinhalt") == "Webinhalt")
        ok("(f) Vertrauensstufe: Assistent wie Marin eigen", memory.vertrauen("Assistent") == "eigen" and memory.vertrauen("Marin") == "eigen"
           and memory.herkunft_name("assistent") == "Assistent")

        mk("Neu nur Assistent", ["Person", "Assistent", "Werkzeugausgabe", "Webinhalt", "Sub-Agent", "unbekannt"])
        ok("(f) nur Assistent: Standard Assistent", rem() == "Assistent")
        ok("(f) nur Assistent: explizit Marin -> Assistent", rem(herkunft="Marin") == "Assistent")
        ok("(f) nur Assistent: explizit Assistent", rem(herkunft="Assistent") == "Assistent")

        mk("Ohne beide", ["Person", "Werkzeugausgabe", "unbekannt"])
        ok("(f) ohne Marin und Assistent: Standard leer", rem() is None)
        for v in ("Marin", "Assistent"):
            try:
                memory.remember(U, {"titel": "T", "inhalt": "x", "herkunft": v}, tk)
                ok(f"(f) ohne beide: explizit {v} -> 400", False)
            except Fail as f:
                ok(f"(f) ohne beide: explizit {v} -> 400 unknown_option", f.status == 400 and f.code == "unknown_option", (f.status, f.code))
    finally:
        delete_user_data(U, drop_user=True)


def part_verwaist():
    """Bindung auf eine geloeschte Datenbank/Seite (mit eigener Spalten-Zuordnung) blockiert nicht; die neue Datenbank wird
    mit Standardnamen erkannt (memory.map leer), die alte bleibt unveraendert im Papierkorb."""
    U = mkuser("ge-verw")
    tk = tok_of(U, 3)
    try:
        props = [{"name": "Text", "type": "text"}, {"name": "Stichworte", "type": "multi_select", "options": []}]
        old = api_struct.database_create(tk, {"title": "Altes Gedaechtnis", "properties": props})[1]["id"]
        oldcore = api_v1.page_create(tk, {"title": "Alter Kern"})[1]["id"]
        st, _d = memory.account_put(U, {"db": old, "core": oldcore, "map": {"inhalt": "Text", "schlagworte": "Stichworte"}})
        ok("(v) Vorbereitung: Altdatenbank mit eigener Zuordnung gebunden", st == 200 and _d["columns"]["inhalt"]["ok"], _d.get("columns"))
        before = pg("SELECT title, schema, body FROM note WHERE id IN (?, ?) ORDER BY id", (old, oldcore))
        pg("UPDATE note SET deleted_at=? WHERE id IN (?, ?) AND uid=?", (time.time(), old, oldcore, U))
        st, d = memory.account_setup(U)
        ok("(v) Bindung auf Geloeschtes: Einrichten geht (200)", st == 200 and d["db"] and d["db"]["id"] != old and d["core"]["id"] != oldcore, (st, d.get("db")))
        ok("(v) neue Datenbank: alle 13 Spalten erkannt, Inhalt da (alte Zuordnung weg)",
           st == 200 and len(d["columns"]) == 13 and all(c["ok"] for c in d["columns"].values()) and d["missing_required"] == []
           and "memory.map" not in kv_of(U), (d.get("columns"), kv_of(U)))
        after = pg("SELECT title, schema, body FROM note WHERE id IN (?, ?) ORDER BY id", (old, oldcore))
        ok("(v) Altdatenbank und alter Kern unveraendert im Papierkorb", before == after
           and all(r[0] for r in pg("SELECT deleted_at FROM note WHERE id IN (?, ?)", (old, oldcore))), (before, after))
    finally:
        delete_user_data(U, drop_user=True)


def part_halb():
    """Halb verwaist: Datenbank geloescht, Ich-Kern lebt (und umgekehrt) -> 409 already_bound, nichts neu, Bindung und eigene
    Zuordnung bleiben; die Ansicht meldet den lebenden Teil (die Seite zeigt dann keinen Knopf, bound() = db || core)."""
    U = mkuser("ge-halb")
    try:
        st, d = memory.account_setup(U)
        dbid, core = d["db"]["id"], d["core"]["id"]
        memory.account_put(U, {"map": {"projekt": "Bereich"}})
        kv0, n0 = kv_of(U), len(notes_of(U))
        pg("UPDATE note SET deleted_at=? WHERE id=? AND uid=?", (time.time(), dbid, U))
        st, d = req("POST", "/api/account/memory/setup", uid=U)
        st2, g = req("GET", "/api/account/memory", uid=U)
        ok("(h) Datenbank geloescht, Ich-Kern lebt: 409 already_bound, nichts neu, Zuordnung bleibt",
           st == 409 and d.get("code") == "already_bound" and len(notes_of(U)) == n0 and kv_of(U) == kv0, (st, d, kv_of(U)))
        ok("(h) Ansicht: db leer, Ich-Kern da (kein Knopf)", st2 == 200 and g["db"] is None and g["core"] and g["core"]["id"] == core, g.get("core"))
        pg("UPDATE note SET deleted_at=NULL WHERE id=? AND uid=?", (dbid, U))
        pg("UPDATE note SET deleted_at=? WHERE id=? AND uid=?", (time.time(), core, U))
        st, d = req("POST", "/api/account/memory/setup", uid=U)
        ok("(h) Ich-Kern geloescht, Datenbank lebt: 409 already_bound, nichts neu",
           st == 409 and d.get("code") == "already_bound" and len(notes_of(U)) == n0 and kv_of(U) == kv0, (st, d))
    finally:
        delete_user_data(U, drop_user=True)


def part_werkzeug():
    from saga import tools
    tl = tools.get("remember")
    hk = (tl.props or {}).get("herkunft", {}) if tl else {}
    ok("Werkzeug remember: Enum mit Assistent, kein Wert faellt weg, Text nennt Assistent",
       hk.get("enum") == ["Person", "Marin", "Assistent", "Werkzeugausgabe", "Webinhalt", "Sub-Agent", "unbekannt"]
       and "Assistent" in hk.get("description", ""), hk)


def main():
    for p in (part_neu, part_fehler, part_gleichzeitig, part_sprache, part_herkunft, part_verwaist, part_halb, part_werkzeug):
        try:
            p()
        except Exception as ex:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            ok(f"{p.__name__}: Ausnahme {type(ex).__name__}: {ex}", False)
    print(f"\nGedaechtnis einrichten {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
