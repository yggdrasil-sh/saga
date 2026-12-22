"""Gedaechtnis - Unterbewusstsein Stufe 1 (Bugs-DB 3916, docs/MEMORY.md 17): Doppel-Kandidaten (GET /api/v1/memory/doppel,
MCP doppel_kandidaten), Urteile und Tagesmarke (POST /api/v1/memory/doppel/urteil und .../erledigt, MCP doppel_urteil),
Feld "doppel" und Satz in wake.
Prueft mit ZWEI Konten (je eigenes gebundenes Gedaechtnis, erfundene, aehnliche Erinnerungen): Kontotrennung (Paare, Titel,
Urteile ueber fremde IDs, Tagesmarke), jeden Filter einzeln (Schnappschuss, Tageszusammenfassung, sensibel auch als Partner,
Episoden und Tagesberichte verschiedener Tage - gleicher Tag bleibt, mem_bezug ersetzt/belegt in beiden Richtungen, archiviert,
Papierkorb, verwaiste und veraltete Vektoren), kein_doppel/ergaenzung kommen nie wieder, spaeter am Folgetag wieder (Zeit
ueber den Parameter now der Modul-Funktionen), Schwelle/limit/Sortierung, wake mit Feld und Satz nur ohne Tagesmarke, wake
bei kaputtem Speicher und bei einer Ausnahme der Suche, MCP tools/list und tools/call nur mit Bereich memory, nie Kollegin,
keine Aenderung an Erinnerungen, kein Aufruf des Embedding-Endpunkts durch die Suche. Leistung bei ~700 und ~3000 Zeilen
(1024 Dim., erfundene Vektoren) und wake mit/ohne Doppel-Teil.
Vektoren: die Zeilen werden ueber remember angelegt (Fake-Embeddings tests/fakeai.py), danach setzt die Reihe eigene
Testvektoren mit vorgegebenem Kosinus (text_hash bleibt, nichts wird neu eingebettet). Wegwerf-Konten gd-*.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_doppel.py"""
import base64, http.client, json, os, subprocess, sys, time, urllib.parse

import db

db.wait_ready()
import auth  # noqa: E402
import numpy as np  # noqa: E402
from itsdangerous import TimestampSigner  # noqa: E402
from saga import api_struct, api_v1, apitok, memory, memory_doppel, tools  # noqa: E402
from saga.api_v1 import Fail  # noqa: E402
from saga.core import _tok_hash  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
B_ = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
FP = int(os.environ.get("MEM_FAKE_PORT", "8909"))
A, B, C, D = "gd-anna", "gd-bert", "gd-cara", "gd-dora"
DAY = 86400
res, INFO = [], []
PROPS = [{"name": "Inhalt", "type": "text"},
         {"name": "Schlagworte", "type": "multi_select", "options": ["Garten", "Reisen", "Kueche"]},
         {"name": "Projekt", "type": "select", "options": ["Gartenbau", "Fernweh", "Backstube"]},
         {"name": "Art", "type": "select", "options": ["Fakt", "Episode", "Entscheidung", "Lehre", "Schnappschuss"]},
         {"name": "Wichtigkeit", "type": "number"}, {"name": "Valenz", "type": "number"}, {"name": "Erregung", "type": "number"},
         {"name": "Datum", "type": "date"}, {"name": "Sensibel", "type": "checkbox"},
         {"name": "Abrufe", "type": "number"}, {"name": "Letzter Abruf", "type": "date"}]
SATZ = "(doppel_kandidaten)"              # der Satz steht in der Kontosprache (Testserver: Englisch)


def ok(n, c, info=""):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:900], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5, "sec_at": int(time.time())}).encode())).decode()


def req(m, p, body=None, cookie=None, bearer=None, raw_body=None):
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=120)
    h = {"Host": HOST, "Content-Type": "application/json", "Accept": "application/json"}
    if cookie:
        h["Cookie"] = "saga=" + cookie
        h["X-Saga"] = "1"
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    c.request(m, p, body=raw_body if raw_body is not None else (json.dumps(body) if body is not None else None), headers=h)
    r = c.getresponse(); d = r.read()
    c.close()
    try:
        d = json.loads(d)
    except ValueError:
        pass
    return r.status, d


def pg(sql, args=()):
    with db.connect() as c, c:
        return c.execute(sql, args).fetchall()


def tok_obj(uid):
    return apitok.Tok(10 ** 9 + 39160 + {A: 0, B: 1, C: 2, D: 3}[uid], uid, "gd", "sga_gd", apitok.SCOPES, None, None)


def token(uid, scopes, roots=None):
    import secrets
    raw = apitok.PREFIX + secrets.token_urlsafe(32)
    pg("INSERT INTO api_token (uid, name, hash, prefix, scopes, roots, created, expires) VALUES (?,?,?,?,?,?,?,?)",
       (uid, "gd-test", _tok_hash(raw), raw[:12], json.dumps(apitok.norm_scopes(scopes)), json.dumps(roots) if roots else None, time.time(), time.time() + 3600))
    return raw


def set_embed(model="fake-embed"):
    auth.save_setting("ai_embed", {"enabled": True, "provider": "openai", "url": f"http://127.0.0.1:{FP}/v1", "model": model, "api_key": "",
                                   "keep_alive": "30m", "timeout": 15, "query_timeout_ms": 3000, "pinned": ["127.0.0.1"]},
                      clear=("api_key",))      # nie einen vorhandenen Schluessel an den Fake-Endpunkt schicken (/_last)
    memory.forget()
    memory_doppel.forget()
    time.sleep(5.4)                       # Einstellungen sind im Server 5 s zwischengespeichert


def until(fn, sec=30.0, step=0.25):
    end = time.time() + sec
    v = fn()
    while not v and time.time() < end:
        time.sleep(step)
        v = fn()
    return v


def fake_count():
    c = http.client.HTTPConnection("127.0.0.1", FP, timeout=10)
    c.request("GET", "/_count")
    d = json.loads(c.getresponse().read())
    c.close()
    return d["embed"]


def cleanup():
    from saga.userdata import delete_user_data
    for u in (A, B, C, D):
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)


def unframe(txt):
    s = txt.index(">", txt.index('" source="')) + 1          # der Hinweis davor nennt den Rahmen auch
    return json.loads(txt[s:txt.rindex("</saga-data")].strip())


def mcp(tok, method, params=None):
    st, d = req("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, bearer=tok)
    return st, d


# --- Testvektoren mit vorgegebenem Kosinus --------------------------------------------------------------------------
RNG = np.random.default_rng(3916)
DIM = 256


def unit(v):
    return v / np.linalg.norm(v)


def pair_vecs(cos):
    u = unit(RNG.standard_normal(DIM))
    w = RNG.standard_normal(DIM)
    w = unit(w - (w @ u) * u)
    return u, cos * u + np.sqrt(1 - cos * cos) * w


def set_vec(nid, v, model=None):
    v = unit(np.asarray(v, dtype=np.float64)).astype("<f4")
    if model:
        pg("UPDATE mem_vec SET vec=?, dim=?, model=?, updated=? WHERE note_id=?", (v.tobytes(), len(v), model, time.time(), nid))
    else:
        pg("UPDATE mem_vec SET vec=?, dim=?, updated=? WHERE note_id=?", (v.tobytes(), len(v), time.time(), nid))


def remember(uid, titel, inhalt, **kw):
    kw.setdefault("projekt", "Gartenbau")
    kw.setdefault("art", "Fakt")
    st, d = memory.remember(uid, dict(kw, titel=titel, inhalt=inhalt), tok_obj(uid))
    if st not in (200, 201) or "id" not in d:
        raise RuntimeError(f"remember {st} {d}")
    return d["id"]


def bind(uid, title):
    tk = tok_obj(uid)
    mem = api_struct.database_create(tk, {"title": title, "properties": PROPS})[1]["id"]
    core = api_v1.page_create(tk, {"title": "Ich-Kern " + title, "markdown": "Erfundener Testkern."})[1]["id"]
    st, r = req("PUT", "/api/account/memory", {"db": mem, "core": core}, cookie=ck(uid))
    return mem, st


def pairs_of(d):
    return [(p["a"]["id"], p["b"]["id"]) for p in d["paare"]]


def kand(uid, now=None, **a):
    return memory_doppel.kandidaten(uid, a, tok_obj(uid), now=now)


def snapshot(uid, dbid):
    """Erinnerungen samt Vektoren und Beziehungen - vorher/nachher gleich?"""
    return (pg("SELECT id, title, props, body, updated, archived, deleted_at, rev FROM note WHERE uid=? AND (parent_id=? OR id=?) ORDER BY id",
               (uid, dbid, dbid)),
            pg("SELECT note_id, model, dim, vec, text_hash FROM mem_vec WHERE uid=? ORDER BY note_id", (uid,)),
            pg("SELECT von, nach, art FROM mem_bezug WHERE uid=? ORDER BY von, nach, art", (uid,)))


def ids_in(obj):
    """alle Werte unter "id" (rekursiv) aus geparstem JSON - fuer echte ID-Vergleiche statt Teilstrings."""
    out = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "id" and isinstance(v, int):
                out.add(v)
            else:
                out |= ids_in(v)
    elif isinstance(obj, list):
        for v in obj:
            out |= ids_in(v)
    return out


def store_ids(uid):
    r = kv(uid)
    return {int(i) for k in (json.loads(r).get("p") or {}) for i in k.split("-")} if r else set()


def cols_of(uid, dbid):
    with db.connect() as c:
        st_ = memory._db_state(c, uid, dbid)
        return memory.columns(st_[0], memory.binding(uid, c)["map"])[0]


def opt_id(col, name):
    return next(o["id"] for o in col["options"] if o.get("name") == name)


def server_ruhig(uid, n):
    """bis der Einbett-Abgleich des Servers fuer das Konto durch ist: kein Lauf aktiv (status.running), keine Auftraege in
    der Warteschlange des Servers (memory._pending, hier im selben Prozess nicht sichtbar -> ueber mem_vec): genau n
    lebende Zeilen, alle mit aktuellem text_hash und Modell (embedded == rows == n, stale 0), zweimal hintereinander."""
    def frei():
        st_, d_ = req("GET", "/api/account/memory", cookie=ck(uid))
        s_ = d_.get("status") or {} if st_ == 200 else {}
        n_vec = pg("SELECT count(*) FROM mem_vec WHERE uid=?", (uid,))[0][0]
        return (st_ == 200 and s_.get("running") is False and s_.get("rows") == n and s_.get("embedded") == n
                and s_.get("stale") == 0 and n_vec == n)
    return until(lambda: frei() and (time.sleep(0.5) or frei()), 60, 0.3)


def mittag(uid, tage, ab=None):
    """12:00 Ortszeit des Kontos, tage Kalendertage nach dem Tag von ab (Standard jetzt) - fester Kalenderzeitpunkt statt
    + n * 86 400 s (Sommerzeit: ein Tag hat 23 oder 25 Stunden)."""
    from datetime import datetime, timedelta
    with db.connect() as c:
        zone = memory._acct(c, uid)[1]
    d_ = datetime.fromtimestamp(time.time() if ab is None else ab, zone).date() + timedelta(days=tage)
    return datetime(d_.year, d_.month, d_.day, 12, tzinfo=zone).timestamp()


def zaehler_ruhig():
    """bis der Zaehler des Fake-Endpunkts zwischen zwei Abfragen gleich bleibt."""
    last = [fake_count()]

    def same():
        time.sleep(0.4)
        n = fake_count()
        ok_ = n == last[0]
        last[0] = n
        return ok_
    until(same, 15, 0)
    return last[0]


def rows_direct(uid, dbid, rows):
    """Zeilen direkt anlegen: rows = [(titel, props)] -> ids; Vektor danach mit set_vec (text_hash stimmt, nichts wird neu eingebettet)."""
    tn = time.time()
    with db.connect() as c, c:
        ids = [c.execute("INSERT INTO note (uid, title, body, parent_id, created, updated, props) VALUES (?,?,?,?,?,?,?) RETURNING id",
                         (uid, t_, "", dbid, tn, tn, json.dumps(pr))).fetchone()[0] for t_, pr in rows]
        cols = memory.columns(memory._db_state(c, uid, dbid)[0], memory.binding(uid, c)["map"])[0]
        for nid, _txt, h, _f in memory._live_rows(c, uid, dbid, cols, ids):
            c.execute("INSERT INTO mem_vec (note_id, uid, model, dim, vec, text_hash, updated) VALUES (?,?,'fake-embed',?,?,?,?)",
                      (nid, uid, DIM, unit(RNG.standard_normal(DIM)).astype("<f4").tobytes(), h, tn))
    return ids


def kv(uid):
    r = pg("SELECT v FROM user_kv WHERE uid=? AND k='memory.doppel'", (uid,))
    return r[0][0] if r else None


def main():
    cleanup()
    prev_emb = auth.settings(fresh=True).get("ai_embed")
    fk = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeai.py"), str(FP)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for u, n in ((A, "Anna Doppel"), (B, "Bert Doppel"), (C, "Cara Doppel")):
        auth.create_user(u, "Gd-Mem-Pass-12345", n)
    try:
        set_embed()
        # --- ohne Bindung -------------------------------------------------------------------------------------------
        ta0 = token(A, ["memory"])
        st, d = req("GET", "/api/v1/memory/doppel", bearer=ta0)
        ok("ohne Bindung: 409 not_bound", st == 409 and d.get("code") == "not_bound", (st, d))
        ok("ohne Token: 401", req("GET", "/api/v1/memory/doppel")[0] == 401 and req("POST", "/api/v1/memory/doppel/urteil", {})[0] == 401)
        tnm = token(A, ["read:pages", "read:db"])
        ok("Token ohne Bereich memory: 403 (GET, urteil, erledigt)", req("GET", "/api/v1/memory/doppel", bearer=tnm)[0] == 403
           and req("POST", "/api/v1/memory/doppel/urteil", {"fertig": True}, bearer=tnm)[0] == 403
           and req("POST", "/api/v1/memory/doppel/erledigt", bearer=tnm)[0] == 403)

        mem_a, st_a = bind(A, "Erinnerungen Anna (Doppel-Test)")
        mem_b, st_b = bind(B, "Erinnerungen Bert (Doppel-Test)")
        ok("Anna und Bert binden je ein eigenes Gedaechtnis", st_a == 200 and st_b == 200, (st_a, st_b))

        # --- Anna: erfundene Erinnerungen -----------------------------------------------------------------------------
        R = {}

        def mk(key, titel, inhalt, **kw):
            R[key] = remember(A, titel, inhalt, **kw)
        for k in ("p1", "p2", "p3", "p4", "near", "j1", "j2", "j3", "bz1", "bz2", "bz3", "bz4"):
            mk(k + "a", f"Tomatenbeet Notiz {k} eins", f"Tomaten im Hochbeet giessen ({k}, erste Fassung)")
            mk(k + "b", f"Tomatenbeet Notiz {k} zwei", f"Tomaten im Hochbeet giessen ({k}, zweite Fassung)")
        mk("snap_p", "Partner des Schnappschusses", "Ruhige Runde im Garten")
        R["snap"] = memory.nap(A, {"stimmung": "ruhig", "gedanke": "Erfundener Schnappschuss fuer den Doppel-Test."}, tok_obj(A))[1]["id"]
        mk("sum", "Tageszusammenfassung 2026-12-01", "Erfundene Tageszusammenfassung", art="Episode", datum="2026-12-01")
        mk("sum_p", "Partner der Tageszusammenfassung", "Ein Tag im Garten", art="Episode", datum="2026-12-01")
        mk("sens", "Fahrradschloss Zahlenfolge GEHEIMMARKE", "Erfundene sensible Testnotiz", sensibel=True)
        mk("sens_p", "Partner der sensiblen Zeile", "Fahrradschloss am Gartentor")
        mk("epi1", "Gartentag Montag", "Episode am ersten Tag", art="Episode", datum="2026-12-01")
        mk("epi2", "Gartentag Dienstag", "Episode am zweiten Tag", art="Episode", datum="2026-12-02")
        mk("epis1", "Gartentag Mittwoch frueh", "Episode am Mittwoch, morgens", art="Episode", datum="2026-12-03")
        mk("epis2", "Gartentag Mittwoch spaet", "Episode am Mittwoch, abends", art="Episode", datum="2026-12-03")
        mk("tag1", "Tag 12 im Garten", "Tagesbericht eins", art="Fakt", datum="2026-12-04")
        mk("tag2", "Tag 13 im Garten", "Tagesbericht zwei", art="Fakt", datum="2026-12-05")
        mk("arch", "Archivierte Gartennotiz", "wird archiviert")
        mk("arch_p", "Partner der archivierten", "Gartennotiz bleibt")
        mk("trash", "Papierkorb Gartennotiz", "kommt in den Papierkorb")
        mk("trash_p", "Partner der Papierkorb-Zeile", "Gartennotiz bleibt auch")
        mk("alt", "Veraltetes Modell Notiz", "Vektor eines alten Modells")
        mk("alt_p", "Partner des veralteten Vektors", "Gartennotiz mit aktuellem Vektor")
        for i in range(6):
            mk(f"x{i}", f"Einzelne Gartennotiz {i}", f"Ganz eigene Notiz Nummer {i}")
        memory.sync(A)
        ok("Anna: alle Zeilen eingebettet (Fake-Embeddings)", until(lambda: (memory.status(A).get("embedded") or 0) >= len(R), 60),
           (memory.status(A), len(R)))

        # Bert: aehnliche Texte, eigene Paare; ein Vektor identisch mit Annas p1a
        RB = {}
        for k in ("q1", "q2"):
            RB[k + "a"] = remember(B, f"Tomatenbeet BERTMARKE {k} eins", f"Tomaten im Hochbeet giessen ({k}, Bert)")
            RB[k + "b"] = remember(B, f"Tomatenbeet BERTMARKE {k} zwei", f"Tomaten im Hochbeet giessen ({k}, Bert, zweite)")
        RB["kopie"] = remember(B, "Tomatenbeet BERTMARKE Kopie", "Wie bei Anna")
        memory.sync(B)
        ok("Bert: alle Zeilen eingebettet", until(lambda: (memory.status(B).get("embedded") or 0) >= len(RB), 60), memory.status(B))

        ok("Abgleich des Servers nach dem Binden ist durch (status.running false)", server_ruhig(A, len(R)) and server_ruhig(B, len(RB)),
           [(memory.status(u), pg("SELECT count(*) FROM mem_vec WHERE uid=?", (u,))[0][0]) for u in (A, B)])
        # --- Vektoren setzen ------------------------------------------------------------------------------------------
        COS = {"p1": 0.97, "p2": 0.93, "p3": 0.88, "p4": 0.82, "near": 0.75, "j1": 0.95, "j2": 0.94, "j3": 0.91,
               "bz1": 0.96, "bz2": 0.96, "bz3": 0.96, "bz4": 0.96}
        V = {}
        for k, cs in COS.items():
            V[k + "a"], V[k + "b"] = pair_vecs(cs)
        for k, kp, cs in (("snap", "snap_p", 0.97), ("sum", "sum_p", 0.97), ("sens", "sens_p", 0.98), ("epi1", "epi2", 0.96),
                          ("epis1", "epis2", 0.92), ("tag1", "tag2", 0.95), ("arch", "arch_p", 0.97), ("trash", "trash_p", 0.97),
                          ("alt", "alt_p", 0.99)):
            V[k], V[kp] = pair_vecs(cs)
        for i in range(6):
            V[f"x{i}"] = unit(RNG.standard_normal(DIM))
        for k, v in V.items():
            set_vec(R[k], v)
        VB = {}
        for k, cs in (("q1", 0.96), ("q2", 0.84)):
            VB[k + "a"], VB[k + "b"] = pair_vecs(cs)
        VB["kopie"] = V["p1a"]
        for k, v in VB.items():
            set_vec(RB[k], v)
        set_vec(R["alt"], V["alt"], model="alt-modell")       # veraltetes Modell
        # verwaiste mem_vec-Zeile (keine Notiz) mit Vektor wie p1a
        orphan = 9_100_000_000_000 + 3916
        pg("INSERT INTO mem_vec (note_id, uid, model, dim, vec, text_hash, updated) VALUES (?,?,'fake-embed',?,?, 'x', ?)",
           (orphan, A, DIM, unit(V["p1a"]).astype("<f4").tobytes(), time.time()))
        from saga.pages import note_archive
        note_archive(A, R["arch"], True)
        pg("UPDATE note SET deleted_at=? WHERE id=?", (time.time(), R["trash"]))
        # Beziehungen in allen Richtungen
        pg("INSERT INTO mem_bezug (von, nach, art, uid, angelegt) VALUES (?,?,'ersetzt',?,?), (?,?,'ersetzt',?,?), (?,?,'belegt',?,?), "
           "(?,?,'belegt',?,?)", (R["bz1b"], R["bz1a"], A, time.time(), R["bz2a"], R["bz2b"], A, time.time(),
                                  R["bz3b"], R["bz3a"], A, time.time(), R["bz4a"], R["bz4b"], A, time.time()))

        def P(k1, k2):
            return tuple(sorted((R[k1], R[k2])))
        WANT = [P("p1a", "p1b"), P("j1a", "j1b"), P("j2a", "j2b"), P("p2a", "p2b"), P("epis1", "epis2"), P("j3a", "j3b"),
                P("p3a", "p3b"), P("p4a", "p4b")]
        before = snapshot(A, mem_a)
        bsnap = snapshot(B, mem_b)
        e0 = zaehler_ruhig()

        # --- Kandidaten (Anna) ----------------------------------------------------------------------------------------
        d = kand(A)
        got = pairs_of(d)
        ok("Anna: genau die erwarteten Paare, aehnlichste zuerst", got == WANT, (got, WANT))
        ok("Zahlen: gesamt 8, unbeurteilt 8, spaeter_heute 0, Tagesmarke nicht gesetzt",
           (d["gesamt"], d["unbeurteilt"], d["spaeter_heute"], d["heute_erledigt"]) == (8, 8, 0, False), d)
        sims = [p["aehnlichkeit"] for p in d["paare"]]
        ok("Sortierung: aehnlichkeit absteigend, Werte passen zum Kosinus", sims == sorted(sims, reverse=True)
           and abs(sims[0] - 0.97) < 0.002 and abs(sims[-1] - 0.82) < 0.002, sims)
        p0 = d["paare"][0]
        ok("Paar: a < b, Felder id/titel/kurz/art/projekt/datum, ohne details kein inhalt",
           p0["a"]["id"] < p0["b"]["id"] and set(p0["a"]) == {"id", "titel", "kurz", "art", "projekt", "datum"}
           and p0["a"]["titel"] == "Tomatenbeet Notiz p1 eins" and p0["a"]["projekt"] == "Gartenbau" and p0["a"]["art"] == "Fakt", p0)
        alle = set(R.values())
        ok("Filter Schnappschuss: Paar fehlt", all(R["snap"] not in x for x in got))
        ok("Filter Tageszusammenfassung: Paar fehlt", all(R["sum"] not in x for x in got))
        ok("Filter Episoden verschiedener Tage: fehlt; gleicher Tag bleibt", P("epi1", "epi2") not in got and P("epis1", "epis2") in got)
        ok("Filter Tagesberichte (Titel 'Tag <Zahl>') verschiedener Tage: fehlt", P("tag1", "tag2") not in got)
        ok("Filter mem_bezug: ersetzt und belegt in beiden Richtungen fehlen",
           not {P("bz1a", "bz1b"), P("bz2a", "bz2b"), P("bz3a", "bz3b"), P("bz4a", "bz4b")} & set(got))
        ok("Filter archiviert, Papierkorb, veraltetes Modell, verwaiste mem_vec-Zeile", all(R[k] not in x for x in got for k in ("arch", "trash", "alt"))
           and all(orphan not in x for x in got))
        d70 = kand(A, doppel_min=0.70, limit=200, details=True)
        js = json.dumps(d70, ensure_ascii=False)
        ok("Filter sensibel: auch als Partner nie, auch nicht mit details und Schwelle 0,70 (kein Titel, keine id)",
           "GEHEIMMARKE" not in js and not {R["sens"], R["sens_p"]} & ids_in(d70), js[:400])
        ok("Kontotrennung: Anna sieht nichts von Bert (keine BERTMARKE, keine Bert-id)", "BERTMARKE" not in js
           and not set(RB.values()) & ids_in(d70) and ids_in(d70) <= alle, js[:300])
        ok("doppel_min 0,70: Paar mit 0,75 kommt dazu", P("neara", "nearb") in pairs_of(d70) and d70["gesamt"] == 9, pairs_of(d70))
        ok("details: inhalt, schlagworte, wichtigkeit", "inhalt" in d70["paare"][0]["a"] and "schlagworte" in d70["paare"][0]["a"],
           d70["paare"][0]["a"])
        d83 = kand(A, doppel_min=0.83)
        ok("doppel_min 0,83: Paar mit 0,82 faellt weg", P("p4a", "p4b") not in pairs_of(d83) and d83["gesamt"] == 7, pairs_of(d83))
        d2 = kand(A, limit=2)
        ok("limit 2: zwei Paare, Zahlen weiter 8", pairs_of(d2) == WANT[:2] and d2["gesamt"] == 8 and d2["unbeurteilt"] == 8, d2)
        for bad in ({"doppel_min": 0.5}, {"doppel_min": 1.5}, {"doppel_min": "nan"}, {"doppel_min": True}, {"limit": 0}, {"limit": 201},
                    {"limit": "x"}, {"details": "vielleicht"}):
            try:
                kand(A, **bad)
                ok(f"ungueltig {bad}: 400", False)
            except Fail as f:
                ok(f"ungueltig {bad}: 400", f.status == 400, f.status)
        db_ = kand(B)
        jb = json.dumps(db_, ensure_ascii=False)
        ok("Bert: nur seine Paare (q1, q2), nie Annas Titel/ids, auch nicht der identische Vektor",
           pairs_of(db_) == [tuple(sorted((RB["q1a"], RB["q1b"]))), tuple(sorted((RB["q2a"], RB["q2b"])))]
           and "Tomatenbeet Notiz" not in jb and not alle & {i for x in pairs_of(db_) for i in x}, jb[:400])

        # --- 4066: abgeloeste Zeilen -----------------------------------------------------------------------------------
        def kante(von, nach):
            pg("INSERT INTO mem_bezug (von, nach, art, uid, angelegt) VALUES (?,?,'ersetzt',?,?)", (von, nach, A, time.time()))

        def weg(von, nach):
            pg("DELETE FROM mem_bezug WHERE uid=? AND von=? AND nach=?", (A, von, nach))
        for ziel in ("p2a", "p2b"):
            kante(R["x0"], R[ziel])
            d = kand(A)
            ok(f"4066: {ziel} von Dritter ersetzt - Paar faellt weg", P("p2a", "p2b") not in pairs_of(d) and d["gesamt"] == 7, pairs_of(d))
            weg(R["x0"], R[ziel])
        kante(R["trash"], R["p2a"])
        ok("4066: Nachfolger im Papierkorb - Paar bleibt", P("p2a", "p2b") in pairs_of(kand(A)))
        weg(R["trash"], R["p2a"])
        kante(R["sens"], R["p2a"])
        ok("4066: sensibler Nachfolger - Paar bleibt (wie recall)", P("p2a", "p2b") in pairs_of(kand(A)))
        weg(R["sens"], R["p2a"])
        ok("4066: ohne die Kanten wieder alle acht", pairs_of(kand(A)) == WANT)

        def seite(t_, nid):
            txt = mcp(t_, "tools/call", {"name": "get_page", "arguments": {"id": nid}})[1]["result"]["content"][0]["text"]
            i = txt.index("\n{") + 1
            return json.JSONDecoder().raw_decode(txt[i:])[0]
        tg = token(A, ["mcp", "memory", "read:pages"])
        neu, alt_ = seite(tg, R["bz1b"]), seite(tg, R["bz1a"])
        ok("4066: get_page nennt ersetzt bzw. ersetzt_durch", neu.get("ersetzt") == [R["bz1a"]] and "ersetzt_durch" not in neu
           and alt_.get("ersetzt_durch") == [R["bz1b"]] and "ersetzt" not in alt_, (neu, alt_))
        bel = seite(tg, R["bz3b"])
        ok("4066: get_page nennt beleg_fuer", bel.get("beleg_fuer") == [R["bz3a"]], bel)
        ohne = seite(token(A, ["mcp", "read:pages"]), R["bz1b"])
        ok("4066: ohne Bereich memory keine Beziehungen", "ersetzt" not in ohne and ohne.get("id") == R["bz1b"], ohne)

        # roots und Sichtbarkeit: sensibel, Papierkorb, archiviert - in beiden Richtungen
        felder = ("ersetzt", "ersetzt_durch", "beleg_fuer")
        for ziel in ("sens", "trash", "arch"):
            kante(R["bz1b"], R[ziel])
        kante(R["sens"], R["bz1a"])
        kante(R["trash"], R["bz1a"])
        kante(R["arch"], R["bz1a"])
        sc = ["mcp", "memory", "read:pages"]
        for name, roots in (("eine Zeile", [R["bz1b"]]), ("beide Zeilen", [R["bz1b"], R["bz1a"]])):
            tr_ = token(A, sc, roots)
            for k in ("bz1b", "bz1a"):
                if R[k] not in roots:
                    continue
                s_ = seite(tr_, R[k])
                ok(f"4066: roots auf {name}: {k} ohne Beziehungsfelder", s_.get("id") == R[k] and not set(felder) & set(s_), s_)
        tdb = token(A, sc, [mem_a])
        for name, t_ in (("roots auf die Datenbank", tdb), ("ohne roots", tg)):
            a_, b_ = seite(t_, R["bz1b"]), seite(t_, R["bz1a"])
            ok(f"4066: {name}: nur lebende IDs (sensibel ja, geloescht und archiviert nie)",
               a_.get("ersetzt") == sorted([R["bz1a"], R["sens"]]) and b_.get("ersetzt_durch") == sorted([R["bz1b"], R["sens"]]), (a_, b_))
        ok("4066: jede genannte ID laesst sich mit demselben Schluessel oeffnen", seite(tdb, R["sens"]).get("id") == R["sens"])
        for von, nach in (("bz1b", "sens"), ("bz1b", "trash"), ("bz1b", "arch"), ("sens", "bz1a"), ("trash", "bz1a"), ("arch", "bz1a")):
            weg(R[von], R[nach])

        # --- 4258: get_page lesen und mit update_row zurueckschreiben - verborgene Beziehungen bleiben -----------------
        def kanten_von(k, art):
            return {r[0] for r in pg("SELECT nach FROM mem_bezug WHERE uid=? AND von=? AND art=?", (A, R[k], art))}

        def aendern(t_, nid, **felder_):
            r_ = mcp(t_, "tools/call", {"name": "update_row", "arguments": {"id": nid, **felder_}})[1]["result"]
            return (r_["isError"], json.loads(r_["content"][0]["text"]) if not r_["isError"] else r_["content"][0]["text"])
        sw = ["mcp", "memory", "read:pages", "read:db", "write:db"]
        verborgen = {R["arch"], R["trash"]}
        for wer, roots in (("ohne roots", None), ("roots auf die Datenbank", [mem_a])):
            tw = token(A, sw, roots)
            pg("DELETE FROM mem_bezug WHERE uid=? AND von=?", (A, R["bz1b"]))
            for art, ziele in (("ersetzt", ("bz1a", "arch", "trash")), ("belegt", ("bz3a", "arch"))):
                for ziel in ziele:
                    pg("INSERT INTO mem_bezug (von, nach, art, uid, angelegt) VALUES (?,?,?,?,?)", (R["bz1b"], R[ziel], art, A, time.time()))
            pg("INSERT INTO mem_bezug (von, nach, art, uid, angelegt) VALUES (?,?,'ersetzt',?,?)", (R["bz1b"], orphan, A, time.time()))
            gelesen = seite(tw, R["bz1b"])
            err, r_ = aendern(tw, R["bz1b"], ersetzt=gelesen.get("ersetzt"))
            ok(f"4258: {wer}: gelesene Liste zurueckschreiben - archivierte und geloeschte Ziele bleiben, endgueltig geloeschte fallen weg",
               not err and kanten_von("bz1b", "ersetzt") == {R["bz1a"]} | verborgen, (err, r_, kanten_von("bz1b", "ersetzt")))
            ok(f"4258: {wer}: nicht angegebene Art unberuehrt", kanten_von("bz1b", "belegt") == {R["bz3a"], R["arch"]},
               kanten_von("bz1b", "belegt"))
            if roots:
                ok(f"4258: {wer}: Antwort verraet nichts ueber Verborgenes", not err and set(r_) <= {"ok", "ersetzt", "props_rev"}, r_)
            else:
                ok(f"4258: {wer}: Antwort nennt die Zahl der behaltenen", not err and r_.get("verborgen_behalten") == {"ersetzt": 2}, r_)
            err, r_ = aendern(tw, R["bz1b"], ersetzt=[], beleg_fuer=[])
            ok(f"4258: {wer}: [] entfernt alle sichtbaren, verborgene bleiben",
               not err and kanten_von("bz1b", "ersetzt") == verborgen and kanten_von("bz1b", "belegt") == {R["arch"]},
               (err, r_, kanten_von("bz1b", "ersetzt"), kanten_von("bz1b", "belegt")))
            if not roots:
                ok("4258: [] nennt die behaltenen je Art", not err and r_.get("verborgen_behalten") == {"ersetzt": 2, "beleg_fuer": 1}, r_)
        viele = [R[k + x] for k in ("p1", "p2", "p3", "p4", "near", "j1", "j2", "j3", "bz2", "bz3", "bz4") for x in "ab"]
        pg("DELETE FROM mem_bezug WHERE uid=? AND von=?", (A, R["bz1b"]))
        for x in viele[:21]:
            pg("INSERT INTO mem_bezug (von, nach, art, uid, angelegt) VALUES (?,?,'ersetzt',?,?)", (R["bz1b"], x, A, time.time()))
        gelesen = seite(token(A, sw), R["bz1b"]).get("ersetzt")
        err, r_ = aendern(token(A, sw), R["bz1b"], ersetzt=gelesen)
        ok("4258: mehr als 20 gespeicherte Beziehungen lassen sich unveraendert zurueckschreiben",
           not err and len(gelesen) == 21 and kanten_von("bz1b", "ersetzt") == set(viele[:21]), (err, r_, len(gelesen)))
        for liste, was in ((gelesen[:20] + [viele[21]], "eine neue ID"), (gelesen + gelesen, "doppelte IDs"), (gelesen + ["x"], "Text")):
            err, r_ = aendern(token(A, sw), R["bz1b"], ersetzt=liste)
            ok(f"4258: mehr als 20 mit {was}: abgelehnt, Stand bleibt",
               err and kanten_von("bz1b", "ersetzt") == set(viele[:21]), (err, r_))
        err, r_ = aendern(token(A, sw), R["bz1b"], beleg_fuer=gelesen)
        ok("4258: 21 IDs der anderen Art: abgelehnt", err and not kanten_von("bz1b", "belegt"), (err, r_))
        err, r_ = aendern(token(A, sw), R["bz3b"], ersetzt=[])
        ok("4258: ohne Verborgenes kein Hinweisfeld", not err and "verborgen_behalten" not in r_, r_)
        pg("DELETE FROM mem_bezug WHERE uid=? AND von=?", (A, R["bz1b"]))
        kante(R["bz1b"], R["bz1a"])            # Ausgangsstand fuer die folgenden Faelle wiederherstellen

        # --- REST und MCP ---------------------------------------------------------------------------------------------
        ta = token(A, ["memory"])
        st, r = req("GET", "/api/v1/memory/doppel?limit=3", bearer=ta)
        ok("REST GET: 200, drei Paare, gleiche Reihenfolge", st == 200 and pairs_of(r) == WANT[:3] and r["gesamt"] == 8, (st, r))
        st, r = req("GET", "/api/v1/memory/doppel?doppel_min=0.5", bearer=ta)
        ok("REST GET doppel_min 0,5: 400", st == 400, (st, r))
        st, r = req("GET", "/api/v1/memory/doppel?details=1&limit=1", bearer=ta)
        ok("REST GET details=1: inhalt dabei", st == 200 and "inhalt" in r["paare"][0]["a"], (st, r))
        tm = token(A, ["mcp", "memory"])
        tmn = token(A, ["mcp", "read:db", "write:db", "read:pages"])
        st, r = mcp(tm, "tools/list")
        names = [x["name"] for x in r["result"]["tools"]]
        ok("MCP tools/list mit memory: doppel_kandidaten und doppel_urteil am Ende", names[-2:] == ["doppel_kandidaten", "doppel_urteil"], names[-4:])
        st, r = mcp(tmn, "tools/list")
        names_n = [x["name"] for x in r["result"]["tools"]]
        ok("MCP tools/list ohne memory: keine Doppel-Werkzeuge", "doppel_kandidaten" not in names_n and "doppel_urteil" not in names_n, names_n[-3:])
        st, r = mcp(tmn, "tools/call", {"name": "doppel_kandidaten", "arguments": {}})
        ok("MCP tools/call ohne memory: Unknown tool", "error" in r and "Unknown tool" in r["error"]["message"], r)
        st, r = mcp(tmn, "tools/call", {"name": "doppel_urteil", "arguments": {"fertig": True}})
        ok("MCP doppel_urteil ohne memory: Unknown tool, keine Tagesmarke", "error" in r and kv(A) is None, (r, kv(A)))
        st, r = mcp(tm, "tools/call", {"name": "doppel_kandidaten", "arguments": {"limit": 2}})
        txt = r["result"]["content"][0]["text"]
        ok("MCP doppel_kandidaten: im Daten-Rahmen, zwei Paare", r["result"]["isError"] is False and 'source="memory"' in txt
           and pairs_of(unframe(txt)) == WANT[:2], txt[:300])
        tk_ = {x.name: x for x in tools.for_mcp()}
        ok("Registry: Bereich memory, nicht destruktiv, nie Kollegin; kandidaten read, urteil own/final",
           all(tk_[n].scope == "memory" and not tk_[n].kollegin and not tk_[n].destructive for n in ("doppel_kandidaten", "doppel_urteil"))
           and (tk_["doppel_kandidaten"].klass, tk_["doppel_urteil"].klass, tk_["doppel_urteil"].undo) == ("read", "own", "final")
           and not {"doppel_kandidaten", "doppel_urteil"} & {x.name for x in tools.for_kollegin()})
        for nm in ("doppel_kandidaten", "doppel_urteil"):
            try:
                tools.job_tok(A, 991916, [nm])
                ok(f"Kollegin: job_tok mit {nm} -> ValueError", False)
            except ValueError:
                ok(f"Kollegin: job_tok mit {nm} -> ValueError", True)
        ok("Beschreibung nennt update_row, ersetzt und das ausdrueckliche Ja", all("update_row" in tk_[n].desc and "ersetzt" in tk_[n].desc
                                                                                   and "ausdrückliche" in tk_[n].desc for n in ("doppel_kandidaten", "doppel_urteil")))

        ok("4258: Beschreibungen nennen ersetzt_durch und get_page", "ersetzt_durch" in {x.name: x for x in tools.for_mcp()}["get_page"].desc
           and all(w in {x.name: x for x in tools.for_mcp()}["update_row"].desc for w in ("get_page", "ersetzt_durch", "bleiben")))

        # --- frische Pruefung bei warmem Zwischenspeicher (Zeilen-Stempel unveraendert) -------------------------------
        CA_ = cols_of(A, mem_a)
        kand(A, details=True); req("GET", "/api/v1/memory/doppel?details=1", bearer=ta)      # beide Zwischenspeicher warm
        x_id = R["p2a"]
        props0, upd0 = pg("SELECT props, updated FROM note WHERE id=?", (x_id,))[0]
        pr = json.loads(props0) if isinstance(props0, str) else dict(props0)
        pr[CA_["sensibel"]["id"]] = True
        pr[CA_["inhalt"]["id"]] = "NEUGEHEIM Inhalt nach dem Umschalten"
        pg("UPDATE note SET props=?, updated=? WHERE id=?", (json.dumps(pr), upd0, x_id))
        ok("Test-Aufbau: Zeilen-Stempel unveraendert (updated gleich)", pg("SELECT updated FROM note WHERE id=?", (x_id,))[0][0] == upd0)

        def nie(d_, x):
            return x not in ids_in(d_) and "NEUGEHEIM" not in json.dumps(d_, ensure_ascii=False)
        st, rr = req("GET", "/api/v1/memory/doppel?details=1", bearer=ta)
        st2, rr2 = req("GET", "/api/v1/memory/doppel", bearer=ta)
        st3, r3 = mcp(tm, "tools/call", {"name": "doppel_kandidaten", "arguments": {"details": True}})
        wk_ = memory.wake(A, tok_obj(A))
        ok("frisch sensibel (Zwischenspeicher warm): Zeile nie, auch nicht als Partner, mit/ohne details, REST, MCP; wake zaehlt sie nicht",
           nie(kand(A), x_id) and nie(kand(A, details=True), x_id) and st == 200 and nie(rr, x_id) and st2 == 200 and nie(rr2, x_id)
           and nie(unframe(r3["result"]["content"][0]["text"]), x_id) and wk_["doppel"]["neu"] == 7 and rr["unbeurteilt"] == 7,
           (pairs_of(kand(A)), wk_.get("doppel"), rr.get("unbeurteilt")))
        pg("UPDATE note SET props=?, updated=? WHERE id=?", (props0 if isinstance(props0, str) else json.dumps(props0), upd0, x_id))
        # X (p3a) in den Papierkorb und gleichzeitig Y (trash) wiederherstellen; X2 (p1b) archivieren und das Archivierte zurueck
        x3, y3, x4, y4 = R["p3a"], R["trash"], R["p1b"], R["arch"]
        dy3, ay4 = pg("SELECT deleted_at FROM note WHERE id=?", (y3,))[0][0], pg("SELECT archived FROM note WHERE id=?", (y4,))[0][0]
        with db.connect() as c, c:
            c.execute("UPDATE note SET deleted_at=? WHERE id=?", (dy3, x3))
            c.execute("UPDATE note SET deleted_at=NULL WHERE id=?", (y3,))
            c.execute("UPDATE note SET archived=? WHERE id=?", (ay4, x4))
            c.execute("UPDATE note SET archived=NULL WHERE id=?", (y4,))
        st, rr = req("GET", "/api/v1/memory/doppel?details=1&limit=200", bearer=ta)
        dd = kand(A, details=True, limit=200)
        ok("Papierkorb/Archiv bei warmem Zwischenspeicher: X im Papierkorb und X2 archiviert erscheinen nie (REST, Modul, wake)",
           st == 200 and not {x3, x4} & ids_in(rr) and not {x3, x4} & ids_in(dd) and dd["unbeurteilt"] >= 6
           and memory.wake(A, tok_obj(A))["doppel"]["neu"] == dd["unbeurteilt"] and P("p3a", "p3b") not in pairs_of(dd),
           (pairs_of(rr), pairs_of(dd)))
        with db.connect() as c, c:
            c.execute("UPDATE note SET deleted_at=NULL WHERE id=?", (x3,))
            c.execute("UPDATE note SET deleted_at=? WHERE id=?", (dy3, y3))
            c.execute("UPDATE note SET archived=NULL WHERE id=?", (x4,))
            c.execute("UPDATE note SET archived=? WHERE id=?", (ay4, y4))
        ok("danach wieder alle 8 Paare", pairs_of(kand(A)) == WANT, pairs_of(kand(A)))
        # Wettlauf: zwischen der Zaehl-Pruefung und dem Lesen des Inhalts (details) wird eine gezeigte Zeile sensibel und
        # bekommt neuen Inhalt - der Inhalt muss aus derselben Abfrage kommen wie die Pruefung
        x_id = R["p1a"]
        props0, upd0 = pg("SELECT props, updated FROM note WHERE id=?", (x_id,))[0]
        pr = json.loads(props0) if isinstance(props0, str) else dict(props0)
        pr[CA_["sensibel"]["id"]] = True
        pr[CA_["inhalt"]["id"]] = "NEUGEHEIM2 Inhalt im Wettlauf"
        orig_frisch, calls = memory_doppel.frisch, []

        def frisch_dazwischen(*a_, **k_):
            out_ = orig_frisch(*a_, **k_)
            calls.append(k_.get("body", False))
            if len(calls) == 1:                   # nach der ersten Pruefung, vor dem Lesen des Inhalts
                pg("UPDATE note SET props=?, updated=? WHERE id=?", (json.dumps(pr), upd0, x_id))
            return out_
        memory_doppel.frisch = frisch_dazwischen
        try:
            dw = kand(A, details=True)
        finally:
            memory_doppel.frisch = orig_frisch
            pg("UPDATE note SET props=?, updated=? WHERE id=?", (props0 if isinstance(props0, str) else json.dumps(props0), upd0, x_id))
        ok("Wettlauf zwischen Pruefung und Inhalt: Zeile weder mit Inhalt noch als Partner, Zahlen ohne sie",
           calls == [False, True] and x_id not in ids_in(dw) and "NEUGEHEIM2" not in json.dumps(dw, ensure_ascii=False)
           and dw["unbeurteilt"] == 7 and dw["gesamt"] == 7 and len(dw["paare"]) == 7, (calls, pairs_of(dw), dw["gesamt"]))

        # --- wake -----------------------------------------------------------------------------------------------------
        st, w = req("GET", "/api/v1/memory/wake", bearer=ta)
        wk = (w or {}).get("wake") or {}
        ok("wake (REST): doppel {neu: 8, heute_erledigt: false} und Satz im Text", st == 200 and wk.get("doppel") == {"neu": 8, "heute_erledigt": False}
           and " 8 " in wk.get("text", "") and SATZ in wk.get("text", ""), (st, wk.get("doppel"), wk.get("text")))
        st, w = req("GET", "/api/v1/memory/core", bearer=ta)
        ok("Ich-Kern-Kontext (Hooks) enthaelt den Satz", st == 200 and SATZ in w.get("kontext", ""), (st, (w or {}).get("kontext", "")[-300:]))
        ok("wake Bert: doppel neu 2", (memory.wake(B, tok_obj(B)) or {}).get("doppel") == {"neu": 2, "heute_erledigt": False})
        ok("Embedding-Endpunkt: Suche, REST, MCP und wake haben ihn nicht aufgerufen", fake_count() == e0, (fake_count(), e0))

        # --- Urteile --------------------------------------------------------------------------------------------------
        kv_b0 = kv(B)
        st, r = req("POST", "/api/v1/memory/doppel/urteil", {"a": RB["q1a"], "b": RB["q1b"], "urteil": "kein_doppel"}, bearer=ta)
        ok("Urteil ueber Berts ids (Anna): ignoriert grund fremd, Annas Speicher nicht angelegt, Berts unveraendert",
           st == 200 and r["gespeichert"] == 0 and r["ignoriert"] and r["ignoriert"][0]["grund"] == "fremd" and kv(A) is None and kv(B) == kv_b0,
           (st, r, kv(A)))
        st, r = req("POST", "/api/v1/memory/doppel/urteil", {"urteile": [{"a": R["j1b"], "b": R["j1a"], "urteil": "kein_doppel"},
                                                                          {"a": R["j2a"], "b": R["j2b"], "urteil": "ergaenzung"},
                                                                          {"a": R["j3a"], "b": R["j3b"], "urteil": "spaeter"},
                                                                          {"a": R["p1a"], "b": RB["q1a"], "urteil": "kein_doppel"}]}, bearer=ta)
        ok("Urteile (Anna): drei gespeichert, gemischtes Paar mit Bert-id ignoriert", st == 200 and r["gespeichert"] == 3
           and [x["grund"] for x in r["ignoriert"]] == ["fremd"], (st, r))
        raw = json.loads(kv(A))
        ok("Speicher: Paar normalisiert (a < b), nur drei Eintraege, kein Bert", sorted(raw["p"]) == sorted(
            f"{min(R[k + 'a'], R[k + 'b'])}-{max(R[k + 'a'], R[k + 'b'])}" for k in ("j1", "j2", "j3")) and not set(RB.values()) & store_ids(A), raw)
        k0 = kv(A)
        st, r = req("POST", "/api/v1/memory/doppel/urteil", {"urteile": [{"a": RB["q2a"], "b": RB["q2b"], "urteil": "ergaenzung"}]}, bearer=ta)
        ok("Urteil nur ueber fremde ids bei vorhandenem Speicher: Speicher byteweise gleich", st == 200 and r["gespeichert"] == 0 and kv(A) == k0, (r, kv(A)))
        for bad in ({"a": R["p1a"], "b": R["p1b"], "urteil": "doppel"}, {"a": "x", "b": R["p1b"], "urteil": "spaeter"}, {"urteile": []},
                    {"urteile": [{"a": 1, "b": 2, "urteil": "spaeter"}] * 51}, {}):
            st, r = req("POST", "/api/v1/memory/doppel/urteil", bad, bearer=ta)
            ok(f"Urteil ungueltig -> 400 ({str(bad)[:40]})", st == 400 and kv(A) == k0, (st, r))
        st, r = req("POST", "/api/v1/memory/doppel/urteil", raw_body="[1,2]", bearer=ta)
        ok("Urteil: Liste statt Objekt -> 400", st == 400, (st, r))
        d = kand(A)
        ok("nach Urteilen: kein_doppel/ergaenzung weg, spaeter heute nicht gezeigt (gesamt 6, unbeurteilt 5, spaeter_heute 1)",
           (d["gesamt"], d["unbeurteilt"], d["spaeter_heute"]) == (6, 5, 1)
           and not {P("j1a", "j1b"), P("j2a", "j2b"), P("j3a", "j3b")} & set(pairs_of(d)), (d["gesamt"], d["unbeurteilt"], d["spaeter_heute"], pairs_of(d), WANT, kv(A)))
        now = time.time()
        d1 = kand(A, now=mittag(A, 1, now))
        ok("Folgetag: spaeter kommt wieder, kein_doppel/ergaenzung nie (unbeurteilt 6)", P("j3a", "j3b") in pairs_of(d1)
           and d1["unbeurteilt"] == 6 and d1["spaeter_heute"] == 0 and not {P("j1a", "j1b"), P("j2a", "j2b")} & set(pairs_of(d1)), d1)
        d9 = kand(A, now=mittag(A, 30, now))
        ok("nach 30 Tagen: kein_doppel/ergaenzung kommen weiter nie", not {P("j1a", "j1b"), P("j2a", "j2b")} & set(pairs_of(d9)), pairs_of(d9))
        ok("Bert unberuehrt von Annas Urteilen", pairs_of(kand(B)) == pairs_of(db_) and kv(B) == kv_b0)
        st, r = mcp(tm, "tools/call", {"name": "doppel_urteil", "arguments": {"urteile": [{"a": R["p4a"], "b": R["p4b"], "urteil": "spaeter"}]}})
        txt = r["result"]["content"][0]["text"]
        ok("MCP doppel_urteil: gespeichert 1 (im Rahmen)", r["result"]["isError"] is False and unframe(txt)["gespeichert"] == 1, txt[:300])

        # --- Tagesmarke -----------------------------------------------------------------------------------------------
        ok("wake vor der Tagesmarke: neu 4 (spaeter von heute zaehlt nicht)", (memory.wake(A, tok_obj(A)) or {}).get("doppel", {}).get("neu") == 4,
           (memory.wake(A, tok_obj(A)) or {}).get("doppel"))
        st, r = req("POST", "/api/v1/memory/doppel/erledigt", bearer=ta)
        ok("erledigt (leerer Koerper): 200, heute_erledigt true", st == 200 and r.get("heute_erledigt") is True, (st, r))
        st, w = req("GET", "/api/v1/memory/wake", bearer=ta)
        wk = w["wake"]
        ok("wake nach erledigt: kein Feld doppel, kein Satz", "doppel" not in wk and SATZ not in wk["text"], wk)
        ok("Kandidaten nach erledigt: heute_erledigt true, Liste weiter abrufbar", kand(A)["heute_erledigt"] is True and kand(A)["unbeurteilt"] == 4)
        ok("Tagesmarke von Anna beeinflusst Bert nicht", (memory.wake(B, tok_obj(B)) or {}).get("doppel") == {"neu": 2, "heute_erledigt": False}
           and kand(B)["heute_erledigt"] is False and kv(B) == kv_b0)
        w1 = memory.wake(A, tok_obj(A), now=mittag(A, 1, now))
        ok("Folgetag: doppel wieder da (neu 6 = mit den beiden spaeter), Satz im Text", w1.get("doppel") == {"neu": 6, "heute_erledigt": False}
           and " 6 " in w1["text"] and SATZ in w1["text"], (w1.get("doppel"), w1.get("text")))
        rest = [{"a": a_, "b": b_, "urteil": "kein_doppel"} for a_, b_ in pairs_of(kand(A, now=mittag(A, 1, now)))]
        r = memory_doppel.urteil(A, {"urteile": rest}, tok_obj(A), now=mittag(A, 1, now))
        ok("Folgetag: alle uebrigen als kein_doppel beurteilt", r["gespeichert"] == 6, r)
        w2 = memory.wake(A, tok_obj(A), now=mittag(A, 2, now))
        ok("danach ohne unbeurteilte Kandidaten: kein Feld doppel, kein Satz (auch ohne Tagesmarke)", "doppel" not in w2
           and SATZ not in w2["text"], (w2.get("doppel"), w2.get("text")))
        ok("Urteil mit fertig: Tagesmarke an dem Tag gesetzt", memory_doppel.urteil(A, {"fertig": True}, tok_obj(A), now=mittag(A, 2, now))["heute_erledigt"] is True)

        # --- keine Aenderung an Erinnerungen, kein Embedding-Aufruf --------------------------------------------------------
        ok("Werkzeuge aendern keine Erinnerung, keinen Vektor, keine Beziehung (Anna und Bert)", snapshot(A, mem_a) == before
           and snapshot(B, mem_b) == bsnap)
        ok("Embedding-Endpunkt bis hier nicht aufgerufen", fake_count() == e0, (fake_count(), e0))

        # --- Aufraeumen beim Schreiben -------------------------------------------------------------------------------
        pg("UPDATE note SET deleted_at=? WHERE id=?", (time.time(), R["j1a"]))
        memory_doppel.urteil(A, {"urteile": [{"a": R["p1a"], "b": R["p1b"], "urteil": "spaeter"}]}, tok_obj(A), now=mittag(A, 3, now))
        raw = json.loads(kv(A))
        with db.connect() as c:
            tag3 = memory_doppel.heute(memory._acct(c, A)[1], mittag(A, 3, now))
        ok("Aufraeumen: Urteil zur geloeschten Zeile weg, abgelaufene spaeter weg, neues spaeter da",
           f"{min(R['j1a'], R['j1b'])}-{max(R['j1a'], R['j1b'])}" not in raw["p"]
           and all(v[0] != "spaeter" or v[1] >= tag3 for v in raw["p"].values())
           and f"{min(R['p1a'], R['p1b'])}-{max(R['p1a'], R['p1b'])}" in raw["p"], raw)
        pg("UPDATE note SET deleted_at=NULL WHERE id=?", (R["j1a"],))

        # --- wake ist robust -----------------------------------------------------------------------------------------------
        pg("UPDATE user_kv SET v='{kaputt' WHERE uid=? AND k='memory.doppel'", (A,))
        st, w = req("GET", "/api/v1/memory/wake", bearer=ta)
        ok("kaputter Speicher: wake 200 (Speicher gilt als leer), Kandidaten 200", st == 200 and isinstance(w.get("wake"), dict)
           and req("GET", "/api/v1/memory/doppel", bearer=ta)[0] == 200, (st, w))
        orig = memory_doppel.wake_teil

        def boom(*a, **k):
            raise RuntimeError("absichtlich")
        memory_doppel.wake_teil = boom
        try:
            w3 = memory.wake(A, tok_obj(A))
        finally:
            memory_doppel.wake_teil = orig
        ok("Ausnahme in der Doppel-Suche: wake liefert den Rest, ohne Feld doppel", isinstance(w3, dict) and "doppel" not in w3
           and w3.get("text") and w3.get("anzahl") == 1, w3)
        memory_doppel.urteil(A, {"fertig": True}, tok_obj(A))      # Speicher wieder heil

        # --- Rohpaar-Grenze: Filter vor der Grenze (Bert) -----------------------------------------------------------------
        CB_ = cols_of(B, mem_b)
        epi_o, art_c, dat_c, inh_c = opt_id(CB_["art"], "Episode"), CB_["art"]["id"], CB_["datum"]["id"], CB_["inhalt"]["id"]
        from datetime import date, timedelta
        d0 = date(2025, 1, 1)
        epis = rows_direct(B, mem_b, [(f"Gartentag Nummer {i}", {art_c: epi_o, dat_c: (d0 + timedelta(days=i)).isoformat(), inh_c: "Gleiche Episode"})
                                      for i in range(201)])
        gleich = unit(RNG.standard_normal(DIM))
        for nid in epis:
            set_vec(nid, gleich)
        echt = rows_direct(B, mem_b, [("Echtes Paar eins", {inh_c: "echt"}), ("Echtes Paar zwei", {inh_c: "echt auch"})])
        va, vb = pair_vecs(0.9)
        set_vec(echt[0], va); set_vec(echt[1], vb)
        ok("Aufbau: 201 gleiche Episoden verschiedener Tage = 20 100 Rohpaare > Grenze", 201 * 200 // 2 > memory_doppel.TREFFER_MAX)
        dbx = kand(B, limit=200)
        wb = memory.wake(B, tok_obj(B))
        ok("201 Episoden verschiedener Tage verdraengen das echte Paar nicht (gesamt 3, wake neu 3)",
           tuple(sorted(echt)) in pairs_of(dbx) and dbx["gesamt"] == 3 and dbx["unbeurteilt"] == 3 and not set(epis) & ids_in(dbx)
           and wb["doppel"]["neu"] == 3, (pairs_of(dbx), dbx["gesamt"], wb.get("doppel")))

        # --- lange Inhalte: MCP-Antwort bleibt gueltiges JSON (Bert) --------------------------------------------------------
        lang = ('Ein „langer" Absatz mit "Anfuehrungszeichen" und\nZeilenumbruechen. ' * 40)[:1990]
        langs = rows_direct(B, mem_b, [(f"Langer Eintrag {i:02d} {'xy' * 40}", {inh_c: lang}) for i in range(80)])
        for i in range(40):
            u_, w_ = pair_vecs(0.95)
            set_vec(langs[2 * i], u_); set_vec(langs[2 * i + 1], w_)
        tmb = token(B, ["mcp", "memory"])
        st, r = mcp(tmb, "tools/call", {"name": "doppel_kandidaten", "arguments": {"details": True, "limit": 200}})
        txt = r["result"]["content"][0]["text"]
        try:
            dl = unframe(txt)
        except ValueError:
            dl = None
        ok("MCP details mit 40 langen Paaren: gueltiges JSON unter 100 000 Zeichen, Zahlen vollstaendig, abgeschnitten/weitere stimmen",
           dl is not None and len(txt) < 100_000 and dl["gesamt"] == 43 and dl["unbeurteilt"] == 43 and dl.get("abgeschnitten") is True
           and 0 < len(dl["paare"]) < 43 and dl["weitere"] == 43 - len(dl["paare"]) and "gekürzt" not in txt,
           (len(txt), None if dl is None else (dl["gesamt"], len(dl["paare"]), dl.get("weitere"), dl.get("abgeschnitten"))))
        st, r = req("GET", "/api/v1/memory/doppel?limit=3", bearer=token(B, ["memory"]))
        ok("ohne Kuerzung: weitere = unbeurteilt - gezeigt, kein abgeschnitten", st == 200 and r["weitere"] == 40 and r["abgeschnitten"] is False
           and r["gekappt"] is False, r)

        # --- Endgueltige Urteile gehen nie verloren (Bert, Grenze klein) ---------------------------------------------------
        tb = tok_obj(B)
        q1, q2 = (RB["q1a"], RB["q1b"]), (RB["q2a"], RB["q2b"])
        memory_doppel.urteil(B, {"a": q1[0], "b": q1[1], "urteil": "kein_doppel"}, tb)
        r = memory_doppel.urteil(B, {"a": q1[1], "b": q1[0], "urteil": "spaeter"}, tb)
        ok("spaeter ueberschreibt kein kein_doppel (ignoriert, grund endgueltig)", r["gespeichert"] == 0
           and [x["grund"] for x in r["ignoriert"]] == ["endgueltig"] and json.loads(kv(B))["p"][f"{min(q1)}-{max(q1)}"][0] == "kein_doppel", (r, kv(B)))
        r = memory_doppel.urteil(B, {"a": q1[0], "b": q1[1], "urteil": "ergaenzung"}, tb)
        ok("endgueltig darf endgueltig aendern (kein_doppel -> ergaenzung)", r["gespeichert"] == 1
           and json.loads(kv(B))["p"][f"{min(q1)}-{max(q1)}"][0] == "ergaenzung", kv(B))
        old_max = memory_doppel.URTEILE_MAX
        memory_doppel.URTEILE_MAX = 3
        try:
            tn = time.time()
            kp = RB["kopie"]
            memory_doppel.urteil(B, {"a": q2[0], "b": q2[1], "urteil": "spaeter"}, tb, now=tn)
            memory_doppel.urteil(B, {"a": q1[0], "b": kp, "urteil": "spaeter"}, tb, now=tn + 0.01)
            r1 = memory_doppel.urteil(B, {"a": q2[0], "b": kp, "urteil": "kein_doppel"}, tb, now=tn + 0.02)
            p1 = json.loads(kv(B))["p"]
            r2 = memory_doppel.urteil(B, {"a": q1[1], "b": kp, "urteil": "kein_doppel"}, tb, now=tn + 0.03)
            p2 = json.loads(kv(B))["p"]
            r3_ = memory_doppel.urteil(B, {"a": q2[1], "b": kp, "urteil": "ergaenzung"}, tb, now=tn + 0.04)
            p3 = json.loads(kv(B))["p"]
            ok("Speicher voll: zuerst weicht das aelteste spaeter, dann das naechste",
               r1["gespeichert"] == 1 and f"{min(q2)}-{max(q2)}" not in p1 and len(p1) == 3
               and r2["gespeichert"] == 1 and all(v[0] in ("kein_doppel", "ergaenzung") for v in p2.values()) and len(p2) == 3, (p1, p2))
            ok("Speicher voll nur mit Endgueltigem: neues Urteil abgelehnt (grund voll), nichts Endgueltiges verdraengt",
               r3_["gespeichert"] == 0 and [x["grund"] for x in r3_["ignoriert"]] == ["voll"] and p3 == p2, (r3_, p3))
        finally:
            memory_doppel.URTEILE_MAX = old_max

        # --- Konto Dora: Folgetag ueber die Sommerzeitumstellung (Europe/Berlin) ------------------------------------------
        auth.create_user(D, "Gd-Mem-Pass-12345", "Dora Doppel")
        mem_d, st_d = bind(D, "Erinnerungen Dora (Doppel-Test)")
        pg("INSERT INTO user_kv (uid, k, v) VALUES (?, 'task_due', ?) ON CONFLICT (uid, k) DO UPDATE SET v=EXCLUDED.v",
           (D, json.dumps({"tz": "Europe/Berlin"})))
        CD_ = cols_of(D, mem_d)
        dp = rows_direct(D, mem_d, [("Dora Paar eins", {CD_["inhalt"]["id"]: "eins"}), ("Dora Paar zwei", {CD_["inhalt"]["id"]: "zwei"})])
        va, vb = pair_vecs(0.93)
        set_vec(dp[0], va); set_vec(dp[1], vb)
        from datetime import datetime as _dt, timedelta
        from zoneinfo import ZoneInfo
        BER = ZoneInfo("Europe/Berlin")
        td = tok_obj(D)
        with db.connect() as c:
            ok("Dora: Kontozeitzone Europe/Berlin", str(memory._acct(c, D)[1]) == "Europe/Berlin", memory._acct(c, D)[1])
        def spaeter_bei(t_):
            return memory_doppel.urteil(D, {"a": dp[0], "b": dp[1], "urteil": "spaeter"}, td, now=t_.timestamp())

        def offen_bei(t_):
            k_ = memory_doppel.kandidaten(D, {}, td, now=t_.timestamp())
            return k_["heute"], k_["unbeurteilt"], k_["spaeter_heute"]
        # Umstellung 28.03.2027 02:00 -> 03:00 (Tag mit 23 h) und 31.10.2027 03:00 -> 02:00 (Tag mit 25 h)
        for name, tg in (("Fruehling", 28), ("Herbst", 31)):
            mo = 3 if name == "Fruehling" else 10
            vor, um, nach = f"2027-{mo:02d}-{tg - 1:02d}", f"2027-{mo:02d}-{tg:02d}", "2027-03-29" if mo == 3 else "2027-11-01"
            r0 = spaeter_bei(_dt(2027, mo, tg - 1, 23, 30, tzinfo=BER))
            a1 = offen_bei(_dt(2027, mo, tg - 1, 23, 59, tzinfo=BER))
            a2 = offen_bei(_dt(2027, mo, tg, 4, 0, tzinfo=BER))                      # nach der Umstellung
            wn = memory.wake(D, td, now=_dt(2027, mo, tg, 4, 0, tzinfo=BER).timestamp())
            r1 = spaeter_bei(_dt(2027, mo, tg, 0, 30, tzinfo=BER))                   # vor der Umstellung
            a3 = offen_bei(_dt(2027, mo, tg, 23, 30, tzinfo=BER))                    # nach der Umstellung, derselbe Tag
            a4 = offen_bei(_dt(2027, mo, tg, 0, 30, tzinfo=BER) + timedelta(days=1))
            ok(f"Sommerzeit ({name}): Tagesgrenze ueber die Umstellung - spaeter vom Vortag 23:30 gilt um 23:59, ab 4:00 offen; "
               f"spaeter von 0:30 gilt nach der Umstellung bis 23:30, am Folgetag 0:30 offen",
               r0["gespeichert"] == 1 and r0["heute"] == vor and a1 == (vor, 0, 1) and a2 == (um, 1, 0)
               and (wn.get("doppel") or {}).get("neu") == 1 and r1["gespeichert"] == 1 and r1["heute"] == um
               and a3 == (um, 0, 1) and a4 == (nach, 1, 0), (r0["heute"], a1, a2, wn.get("doppel"), r1["heute"], a3, a4))
        # das simulierte spaeter vom 31.10.2027 wieder entfernen - die Folgepruefungen laufen mit der echten Uhrzeit
        st_dst = json.loads(kv(D))
        st_dst["p"].pop(f"{min(dp)}-{max(dp)}", None)
        pg("UPDATE user_kv SET v=? WHERE uid=? AND k='memory.doppel'", (json.dumps(st_dst), D))

        # --- Wettlauf: Zeile wird sensibel zwischen Zaehlung und Inhalt; A-B gezeigt (limit 1), A-C nicht --------------
        q_, _r = np.linalg.qr(RNG.standard_normal((DIM, 3)))
        e1, e2 = q_[:, 0], q_[:, 1]
        tri = rows_direct(D, mem_d, [(f"Dora Dreieck {k}", {CD_["inhalt"]["id"]: k}) for k in ("A", "B", "C")])
        set_vec(tri[0], e1)
        set_vec(tri[1], 0.97 * e1 + np.sqrt(1 - 0.97 ** 2) * e2)
        set_vec(tri[2], 0.97 * e1 - np.sqrt(1 - 0.97 ** 2) * e2)   # B-C: 0.97^2 - 0.0591 = 0.88 > 0.8 -> nur mit hoeherer Schwelle
        vorher = memory_doppel.kandidaten(D, {"doppel_min": 0.9}, td)
        ok("Aufbau Dreieck: A-B und A-C (0.97), B-C unter 0.9, dazu das Dora-Paar (0.93)",
           sorted(pairs_of(vorher)) == sorted([tuple(sorted((tri[0], tri[1]))), tuple(sorted((tri[0], tri[2]))), tuple(sorted(dp))])
           and vorher["gesamt"] == 3, (pairs_of(vorher), tri, dp))
        props_a, upd_a = pg("SELECT props, updated FROM note WHERE id=?", (tri[0],))[0]
        pa = json.loads(props_a) if isinstance(props_a, str) else dict(props_a)
        pa[CD_["sensibel"]["id"]] = True
        orig_frisch, calls = memory_doppel.frisch, []

        def frisch_sens(*a_, **k_):
            out_ = orig_frisch(*a_, **k_)
            calls.append(k_.get("body", False))
            if len(calls) == 1:
                pg("UPDATE note SET props=?, updated=? WHERE id=?", (json.dumps(pa), upd_a, tri[0]))
            return out_
        memory_doppel.frisch = frisch_sens
        try:
            dw = memory_doppel.kandidaten(D, {"doppel_min": 0.9, "limit": 1, "details": True}, td)
        finally:
            memory_doppel.frisch = orig_frisch
        ok("Wettlauf mit limit 1: A-B nicht gezeigt, A-C (nicht gezeigt) auch nicht mitgezaehlt - nur das Dora-Paar bleibt",
           calls == [False, True] and dw["paare"] == [] and dw["gesamt"] == 1 and dw["unbeurteilt"] == 1 and dw["weitere"] == 1
           and dw["spaeter_heute"] == 0 and tri[0] not in ids_in(dw), (calls, dw))
        pg("UPDATE note SET deleted_at=? WHERE id = ANY(?)", (time.time(), tri))

        # --- Umbindung waehrend der Abfrage: Zuordnung der Spalten veraltet -> hinweis geaendert -------------------------
        map0 = pg("SELECT v FROM user_kv WHERE uid=? AND k='memory.map'", (D,))
        calls = []

        def frisch_umbinden(*a_, **k_):
            out_ = orig_frisch(*a_, **k_)
            calls.append(k_.get("body", False))
            if len(calls) == 1:                   # eine andere Spalte wird zu "Sensibel"
                pg("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.map', ?) ON CONFLICT (uid, k) DO UPDATE SET v=EXCLUDED.v",
                   (D, json.dumps({"sensibel": "Projekt"})))
            return out_
        memory_doppel.frisch = frisch_umbinden
        try:
            dg = memory_doppel.kandidaten(D, {"details": True}, td)
        finally:
            memory_doppel.frisch = orig_frisch
            if map0:
                pg("UPDATE user_kv SET v=? WHERE uid=? AND k='memory.map'", (map0[0][0], D))
            else:
                pg("DELETE FROM user_kv WHERE uid=? AND k='memory.map'", (D,))
        dg2 = memory_doppel.kandidaten(D, {"details": True}, td)
        ok("Zuordnung waehrend der Abfrage geaendert: keine Paare, Zahlen 0, hinweis geaendert; danach wieder normal",
           calls == [False, True] and dg["paare"] == [] and dg["gesamt"] == 0 and dg["unbeurteilt"] == 0 and dg["weitere"] == 0
           and dg.get("hinweis") == "geaendert" and dg2.get("hinweis") is None and dg2["gesamt"] == 1, (dg, dg2.get("hinweis"), dg2["gesamt"]))

        # Umbindung zwischen dem ersten Stand und dem Lesen von Bindung/Spalten (kandidaten: _bound; wake: _basis) - der
        # Ausgangsstand muss VOR dem Lesen genommen sein, sonst sehen beide Vergleiche schon die neue Zuordnung
        def umbinden():
            pg("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.map', ?) ON CONFLICT (uid, k) DO UPDATE SET v=EXCLUDED.v",
               (D, json.dumps({"sensibel": "Projekt"})))

        def map_zurueck():
            if map0:
                pg("UPDATE user_kv SET v=? WHERE uid=? AND k='memory.map'", (map0[0][0], D))
            else:
                pg("DELETE FROM user_kv WHERE uid=? AND k='memory.map'", (D,))
        orig_bound = memory_doppel._bound

        def bound_umbinden(*a_, **k_):
            umbinden()
            return orig_bound(*a_, **k_)
        memory_doppel._bound = bound_umbinden
        try:
            dg3 = memory_doppel.kandidaten(D, {"details": True}, td)
        finally:
            memory_doppel._bound = orig_bound
            map_zurueck()
        ok("Umbindung direkt vor _bound: hinweis geaendert, keine Paare",
           dg3["paare"] == [] and dg3["gesamt"] == 0 and dg3.get("hinweis") == "geaendert", dg3)

        def bound_hin_und_zurueck(*a_, **k_):    # S1 -> S2 (gelesen von _bound) -> wieder S1: beide _stand sehen S1
            umbinden()
            try:
                return orig_bound(*a_, **k_)
            finally:
                map_zurueck()
        memory_doppel._bound = bound_hin_und_zurueck
        try:
            dg4 = memory_doppel.kandidaten(D, {"details": True}, td)
        finally:
            memory_doppel._bound = orig_bound
            map_zurueck()
        ok("Umbindung hin und zurueck waehrend _bound: verwendeter Stand weicht ab -> hinweis geaendert",
           dg4["paare"] == [] and dg4["gesamt"] == 0 and dg4.get("hinweis") == "geaendert", dg4)
        # wake_teil zaehlt nur fuer die Datenbank, fuer die wake das Token geprueft hat (Umbindung VOR wake_teil)
        with db.connect() as c:
            b_ok = memory.binding(D, c)
            dst_ = memory._db_state(c, D, b_ok["db"])
            cols_ = memory.columns(dst_[0], b_ok["map"])[0]
            zone_ = memory._acct(c, D)[1]
            wt_ok = memory_doppel.wake_teil(c, D, b_ok, cols_, zone_)
            wt_alt = memory_doppel.wake_teil(c, D, dict(b_ok, db=b_ok["db"] + 987654), cols_, zone_)
        ok("wake_teil: andere Datenbank als die von wake gepruefte -> nichts; gleiche Datenbank -> Zahl",
           bool(wt_ok) and wt_alt is None, (wt_ok, wt_alt))
        orig_basis = memory_doppel._basis
        w_vor = (memory.wake(D, td) or {}).get("doppel")

        def basis_umbinden(*a_, **k_):
            umbinden()
            return orig_basis(*a_, **k_)
        memory_doppel._basis = basis_umbinden
        try:
            w_um = memory.wake(D, td)
        finally:
            memory_doppel._basis = orig_basis
            map_zurueck()
        w_nach = (memory.wake(D, td) or {}).get("doppel")
        ok("wake: Umbindung waehrend des Doppel-Teils -> kein doppel-Feld; davor und danach normal",
           bool(w_vor) and w_um is not None and "doppel" not in w_um and w_nach == w_vor, (w_vor, (w_um or {}).get("doppel"), w_nach))

        # --- Urteil bei paralleler Umbindung: Bindung nach der Sperre, Urteile anderer Bindungen bleiben -------------------
        mem_e = api_struct.database_create(td, {"title": "Erinnerungen Dora zweite (Doppel-Test)", "properties": PROPS})[1]["id"]
        CE_ = cols_of(D, mem_e)
        ep = rows_direct(D, mem_e, [("Dora E eins", {CE_["inhalt"]["id"]: "e1"}), ("Dora E zwei", {CE_["inhalt"]["id"]: "e2"})])

        def set_db(x):
            pg("UPDATE user_kv SET v=? WHERE uid=? AND k='memory.db'", (str(x), D))
        set_db(mem_e)
        re_ = memory_doppel.urteil(D, {"a": ep[0], "b": ep[1], "urteil": "kein_doppel"}, td)
        set_db(mem_d)
        rd_ = memory_doppel.urteil(D, {"a": dp[0], "b": dp[1], "urteil": "ergaenzung"}, td)
        k_e, k_d = f"{min(ep)}-{max(ep)}", f"{min(dp)}-{max(dp)}"
        p0 = json.loads(kv(D))["p"]
        ok("Urteile tragen ihre Datenbank; ein Urteil in E bleibt beim Urteilen in D erhalten",
           re_["gespeichert"] == 1 and rd_["gespeichert"] == 1 and p0[k_e][0] == "kein_doppel" and p0[k_e][3] == mem_e
           and p0[k_d][0] == "ergaenzung" and p0[k_d][3] == mem_d, p0)
        orig_read = memory_doppel._read

        def read_umbinden(c_, uid_, lock=False):
            if lock:                              # die Anfrage hat D gesehen, beim Sperren ist schon E gebunden
                c_.execute("UPDATE user_kv SET v=? WHERE uid=? AND k='memory.db'", (str(mem_e), uid_))
            return orig_read(c_, uid_, lock)
        tri_vor = rows_direct(D, mem_d, [("Dora spaet eins", {}), ("Dora spaet zwei", {})])
        memory_doppel._read = read_umbinden
        try:
            rs = memory_doppel.urteil(D, {"a": tri_vor[0], "b": tri_vor[1], "urteil": "kein_doppel"}, td)
        finally:
            memory_doppel._read = orig_read
            set_db(mem_d)
        p1_ = json.loads(kv(D))["p"]
        ok("Verzoegerte Anfrage aus der alten Bindung: Zeilen fremd, nichts gespeichert, Urteile beider Datenbanken bleiben",
           rs["gespeichert"] == 0 and [x["grund"] for x in rs["ignoriert"]] == ["fremd"] and p1_.get(k_e) == p0[k_e]
           and p1_.get(k_d) == p0[k_d] and f"{min(tri_vor)}-{max(tri_vor)}" not in p1_, (rs, p1_))
        pg("UPDATE note SET deleted_at=? WHERE id = ANY(?)", (time.time(), tri_vor))
        # Dora-Paar fuer die folgenden Tests wieder offen: das endgueltige Urteil direkt aus dem Speicher nehmen
        pk = json.loads(kv(D))
        pk["p"].pop(k_d, None)
        pg("UPDATE user_kv SET v=? WHERE uid=? AND k='memory.doppel'", (json.dumps(pk), D))

        # --- Rohpaar-Grenze mit endgueltigen Urteilen (Dora) -----------------------------------------------------------
        viele = rows_direct(D, mem_d, [(f"Gleiche Notiz {i:03d}", {CD_["inhalt"]["id"]: "gleich"}) for i in range(201)])
        gl = unit(RNG.standard_normal(DIM))
        for nid in viele:
            set_vec(nid, gl)
        roh = 201 * 200 // 2 + 1                  # dazu das Paar von oben
        dk = memory_doppel.kandidaten(D, {}, td)
        wd = memory.wake(D, td)
        ok("Grenze greift (20 101 Paare > 20 000): gekappt true, wake neu als Mindestzahl gekennzeichnet",
           roh > memory_doppel.TREFFER_MAX and dk["gekappt"] is True and dk["gesamt"] == memory_doppel.TREFFER_MAX
           and wd["doppel"].get("mindestens") is True and ("mindestens" in wd["text"] or "at least" in wd["text"]),
           (dk["gekappt"], dk["gesamt"], wd.get("doppel"), wd.get("text")))
        weg_ = [{"a": viele[0], "b": viele[k], "urteil": "kein_doppel"} for k in range(1, 161)]
        for i in range(0, 160, 50):
            memory_doppel.urteil(D, {"urteile": weg_[i:i + 50]}, td)
        dk2 = memory_doppel.kandidaten(D, {}, td)
        wd2 = memory.wake(D, td)
        ok("160 endgueltige Urteile zaehlen nicht gegen die Grenze: Zahl exakt (20 101 - 160), nicht gekappt, wake ohne mindestens",
           dk2["gekappt"] is False and dk2["gesamt"] == roh - 160 and dk2["unbeurteilt"] == roh - 160
           and wd2["doppel"] == {"neu": roh - 160, "heute_erledigt": False} and "mindestens" not in wd2["text"]
           and "at least" not in wd2["text"] and not set(map(tuple, (sorted((x["a"], x["b"])) for x in weg_))) & set(pairs_of(dk2)),
           (dk2["gekappt"], dk2["gesamt"], wd2.get("doppel")))

        # --- Leistung: wake mit/ohne Doppel-Teil (Anna) ------------------------------------------------------------------
        pg("DELETE FROM user_kv WHERE uid=? AND k='memory.doppel'", (A,))

        def wake_ms(n=5):
            ts = []
            for _ in range(n):
                t0 = time.perf_counter(); memory.wake(A, tok_obj(A)); ts.append((time.perf_counter() - t0) * 1000)
            return sorted(ts)[n // 2]
        memory_doppel.wake_teil = lambda *a, **k: None
        try:
            ohne = wake_ms()
        finally:
            memory_doppel.wake_teil = orig
        memory_doppel.forget()
        t0 = time.perf_counter(); memory.wake(A, tok_obj(A)); kalt = (time.perf_counter() - t0) * 1000
        mit = wake_ms()
        INFO.append(f"wake Anna ({len(R)} Zeilen): ohne Doppel-Teil {ohne:.1f} ms, mit (warm) {mit:.1f} ms, mit (kalt) {kalt:.1f} ms")

        # --- Leistung: ~700 und ~3000 Zeilen mit 1024 Dimensionen (Konto Cara) ------------------------------------------
        set_embed("fake-embed-1024")
        mem_c, st_c = bind(C, "Erinnerungen Cara (Leistung)")
        ok("Cara bindet ihr Gedaechtnis", st_c == 200, st_c)
        rng = np.random.default_rng(39160)

        def fill(n0, n1):
            tn, prev = time.time(), None
            with db.connect() as c, c:
                c.executemany("INSERT INTO note (uid, title, body, parent_id, created, updated) VALUES (?,?,?,?,?,?)",
                              [(C, f"Erfundene Erinnerung {i:05d}", "", mem_c, tn - 3600 * (i % 500), tn) for i in range(n0, n1)])
                nids = [r[0] for r in c.execute("SELECT id FROM note WHERE uid=? AND parent_id=? AND title >= ? AND title < ? ORDER BY id",
                                                (C, mem_c, f"Erfundene Erinnerung {n0:05d}", f"Erfundene Erinnerung {n1:05d}")).fetchall()]
                rows = []
                for k, nid in enumerate(nids):
                    i = n0 + k
                    if i % 50 == 1:                       # jede 50. Zeile ein Fast-Doppel der vorigen
                        v = prev + 0.15 * rng.standard_normal(1024) / 32
                    else:
                        v = rng.standard_normal(1024)
                    v = unit(v)
                    prev = v
                    # text_hash wie der Server (eingebetteter Text = Titel): sein Abgleich nach dem Binden bettet nichts neu ein
                    rows.append((nid, C, v.astype("<f4").tobytes(), memory.text_hash(f"Erfundene Erinnerung {i:05d}"), tn))
                c.executemany("INSERT INTO mem_vec (note_id, uid, model, dim, vec, text_hash, updated) VALUES (?,?,'fake-embed-1024',1024,?,?,?)", rows)
        tc = tok_obj(C)
        for n0, n1 in ((0, 700), (700, 3000)):
            fill(n0, n1)
            memory.forget(C); memory_doppel.forget(C)
            t0 = time.perf_counter(); dk = memory_doppel.kandidaten(C, {}, tc); kalt = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter(); memory_doppel.kandidaten(C, {}, tc); warm = (time.perf_counter() - t0) * 1000
            memory.forget(C); memory_doppel.forget(C)
            t0 = time.perf_counter(); wc = memory.wake(C, tc); wkalt = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter(); memory.wake(C, tc); wwarm = (time.perf_counter() - t0) * 1000
            t0 = time.perf_counter(); st, rr = req("GET", "/api/v1/memory/doppel", bearer=token(C, ["memory"])); rest_ms = (time.perf_counter() - t0) * 1000
            INFO.append(f"Leistung {n1} Zeilen (1024 Dim.): Suche kalt {kalt:.0f} ms, warm {warm:.1f} ms; wake kalt {wkalt:.0f} ms, "
                        f"warm {wwarm:.1f} ms; REST (Server, erster Aufruf) {rest_ms:.0f} ms; Kandidaten {dk['gesamt']}")
            ok(f"Leistung {n1}: Fast-Doppel gefunden ({n1 // 50}), kalt <= 5 s, warm <= 0,5 s, wake neu = gesamt",
               dk["gesamt"] == n1 // 50 and kalt <= 5000 and warm <= 500 and (wc.get("doppel") or {}).get("neu") == n1 // 50 and st == 200,
               (dk["gesamt"], kalt, warm, wc.get("doppel"), st))
        auth.save_setting("ai_embed", dict(auth.DEFAULTS["ai_embed"]))
        memory.forget(); memory_doppel.forget()
        dn = memory_doppel.kandidaten(C, {}, tc)
        ok("ohne Embedding-Dienst: hinweis no_embeddings, gleiches Format (weitere 0, abgeschnitten/gekappt false)",
           dn.get("hinweis") == "no_embeddings" and dn["paare"] == [] and dn["weitere"] == 0 and dn["abgeschnitten"] is False
           and dn["gekappt"] is False, dn)
        big = np.asarray(RNG.standard_normal((1200, 64)), dtype=np.float32)
        big /= np.linalg.norm(big, axis=1, keepdims=True)
        big[600:] = big[:600]                            # 600 echte Doppel, dazu Schwelle tief: viele rohe Paare
        rp, gk = memory_doppel.paare_roh(big, 0.0, cap=500, block=128)
        ok("paare_roh: Obergrenze greift, die aehnlichsten bleiben, nur i < j", len(rp) == 500 and all(i < j for i, j, _s in rp)
           and rp[0][2] > 0.999 and [x[2] for x in rp] == sorted((x[2] for x in rp), reverse=True) and gk is True, rp[:3])
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        ok("Ablauf ohne Ausnahme", False, repr(ex))
    finally:
        fk.terminate()
        cleanup()
        if prev_emb is not None:
            auth.save_setting("ai_embed", prev_emb)
    for s in INFO:
        print("INFO", s, flush=True)
    print()
    print("GEDAECHTNIS-DOPPEL %d/%d - %s" % (sum(res), len(res), "ALLES GRUEN" if res and all(res) else "FEHLER"))
    sys.exit(0 if res and all(res) else 1)


main()
