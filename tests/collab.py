"""Saga 2.5 P3 Stufe 2: gleichzeitig bearbeiten ueber WS /api/collab (saga/collab.py) gegen einen laufenden Server.

Braucht HK_TEST_BASE, SESSION_SECRET, BASE_URL, DATABASE_URL (Konten hk-test-a/b), Server mit kurzen Fristen
(COLLAB_MAT_DELAY=0.5 COLLAB_COMPACT_IDLE=3). Optional SAGA_RESTART_CMD: Shell-Befehl, der den Server neu startet
(fuer den Neustart mitten im Fuzzing; ohne: dieser Teil entfaellt mit Hinweis).

Geprueft: Schalter aus (WS 4403, features ohne live1, PATCH wie Stufe 1); Anmeldung (ohne -> 4401, fremder Origin ->
4400, Geraete-Schluessel); sub/sync/update/ack, Awareness (Name/Farbe vom Server, nie Anmeldename); Konvergenz-Fuzzing
mit 3 Clients (zufaellige Operationen, Verzoegerung, Umordnung, Duplikate, Server-Neustart) -> gleiche Zustaende, gleiche
Materialisierung, clean_blocks-fest; Ablehnung (Script-Tag/unerlaubtes Element, fremde Schaltflaechen-Signatur,
Uebergroesse, unbekannter Knotentyp, fremde client_id, Luecke); nur lesen (Rolle view, gesperrte Seite, anderes Schema);
Rechte-Entzug waehrend der Sitzung (bye); Titel-Leck (Verweis auf Seite ohne Zugriff: kein Titel im Zustand);
JSON-Schreiber waehrend Live (App-PATCH ohne merge, PATCH mit merge, Version wiederherstellen, blocks/move) kommen als
Update bei allen an; Verdichtung; Materialisierung (rev+1, note.saved). Wegwerf-Seiten; raeumt auf."""
import base64, http.client, json, os, random, secrets, subprocess, sys, time, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tests"))
from itsdangerous import TimestampSigner  # noqa: E402
from pycrdt import Doc, XmlElement, XmlFragment, XmlText  # noqa: E402
import auth  # noqa: E402
from db import connect  # noqa: E402
from collab_client import Client  # noqa: E402
from saga import collab_model as M  # noqa: E402
from saga.pages import clean_blocks  # noqa: E402

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
WS = f"ws://{B.hostname}:{B.port}/api/collab"
S = TimestampSigner(os.environ["SESSION_SECRET"])
A, BB = "hk-test-a", "hk-test-b"
res = []
made = []


def ok(n, c):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n, flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5}).encode())).decode()


def req(m, p, u=A, body=None, hdr=None):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=30)
    h = {"Cookie": "saga=" + ck(u), "X-Saga": "1", "Content-Type": "application/json"}
    h.update(hdr or {})
    c.request(m, p, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse(); d = r.read(); c.close()
    try:
        d = json.loads(d)
    except ValueError:
        pass
    return r.status, d


def live(on):
    auth.save_setting("notes", {"live": bool(on)})
    time.sleep(5.2)                      # Einstellungen sind 5 s zwischengespeichert


def page(blocks, title="Live-Test", u=A):
    st, d = req("POST", "/api/notes", u, {"title": title})
    nid = d["id"]; made.append((u, nid))
    st, d = req("PATCH", f"/api/notes/{nid}", u, {"body": json.dumps({"blocks": blocks}), "format": "blocks"})
    assert st == 200, d
    return nid


def body_of(nid, u=A):
    st, d = req("GET", f"/api/notes/{nid}", u)
    return json.loads(d["body"])["blocks"] if st == 200 else None, d


def client(u=A, **kw):
    return Client(WS, {"Cookie": "saga=" + ck(u)}, **kw)


def subscribe(c, nid, **kw):
    c.sub(nid, **kw)
    h = c.wait("HELLO", nid)
    s2 = c.wait("SYNC2", nid)
    return (json.loads(h[2][0]) if h and h[0] == "HELLO" else None), s2


def frag(d):
    return d.get("prosemirror", type=XmlFragment)


def text_of(d, i):
    el = list(frag(d).children)[i]
    return next(x for x in el.children if isinstance(x, XmlText))


def wait_for(pred, t=6.0):
    end = time.time() + t
    while time.time() < end:
        try:
            if pred():
                return True
        except Exception:  # noqa: BLE001 - Zustand gerade im Umbau
            pass
        time.sleep(0.1)
    return False


def settle(cs, nid, t=4.0):
    """Warten, bis alle Clients denselben Zustand haben."""
    end = time.time() + t
    while time.time() < end:
        st = [json.dumps(M.read_pm(c.docs[nid]), sort_keys=True) for c in cs]
        if len(set(st)) == 1:
            return True
        time.sleep(0.1)
    return False


def same(a, b):
    return json.dumps(M._num(a), sort_keys=True) == json.dumps(M._num(b), sort_keys=True)


P = lambda i, t: {"id": i, "type": "paragraph", "data": {"text": t}}   # noqa: E731


def _put(d, pm_node, index=None):
    """PM-Knoten (Schema v1) als Block ins Doc einfuegen (wie ein Editor es taete)."""
    f = frag(d)
    M._put_node(f, pm_node, len(f.children) if index is None else index)

try:
    # --- Schalter aus -------------------------------------------------------------------------------------------------
    live(False)
    st, v = req("GET", "/api/version")
    ok("Schalter aus: features ohne live1", "live1" not in v["features"])
    c0 = client()
    m = c0.wait(("CLOSED", "HELLO"), timeout=5)
    ok(f"Schalter aus: WS schliesst mit 4403 ({m})", m and m[0] == "CLOSED" and m[2][0] == 4403)
    nid0 = page([P("a", "x")])
    st, d = req("PATCH", f"/api/notes/{nid0}", A, {"body": json.dumps({"blocks": [P("a", "y")]}), "format": "blocks", "rev": 0})
    ok("Schalter aus: PATCH mit alter rev ohne merge -> 409 wie bisher", st == 409)
    with connect() as c:
        ok("Schalter aus: kein CRDT-Zustand angelegt", not c.execute("SELECT 1 FROM note_crdt WHERE note_id=?", (nid0,)).fetchone())

    live(True)
    st, v = req("GET", "/api/version")
    ok("Schalter an: features mit live1", "live1" in v["features"])

    # --- Anmeldung -----------------------------------------------------------------------------------------------------
    c0 = Client(WS, {})
    m = c0.wait(("CLOSED", "HELLO"), timeout=5)
    ok("ohne Anmeldung -> 4401", m and m[0] == "CLOSED" and m[2][0] == 4401)
    c0 = Client(WS, {"Cookie": "saga=" + ck(A)}, origin="https://boese.example")
    m = c0.wait(("CLOSED", "HELLO"), timeout=5)
    ok("fremder Origin -> 4400", m and m[0] == "CLOSED" and m[2][0] == 4400)
    c0 = Client(WS, {"Cookie": "saga=" + ck(A)}, origin=os.environ["BASE_URL"])
    m = c0.wait("HELLO", 0, timeout=5)
    ok("eigener Origin -> hello", m is not None and m[0] == "HELLO" and json.loads(m[2][0])["schema"]["hash"] == M.SCHEMA_HASH)
    c0.close()
    # App mit Geraete-Schluessel (ohne Origin); Geraet abgemeldet -> bye auth bzw. Schliessen 4401
    import secrets as _sec
    from saga.core import _tok_hash
    tok = "hkd_" + _sec.token_urlsafe(32)
    with connect() as c, c:
        did = c.execute("INSERT INTO device_login (uid, uname, name, hash, prefix, created) VALUES (?,?,?,?,?,?)",
                        (A, A, "collab-test", _tok_hash(tok), tok[:8], time.time())).lastrowid
    capp = Client(WS, {"Authorization": "Bearer " + tok})
    m = capp.wait("HELLO", 0, timeout=5)
    ok("Geraete-Schluessel: hello", m is not None and m[0] == "HELLO")
    with connect() as c, c:
        c.execute("DELETE FROM device_login WHERE id=?", (did,))
    m = capp.wait("CLOSED", timeout=float(os.environ.get("COLLAB_CHECK", "25")) + 8)
    ok(f"Geraet abgemeldet -> Verbindung zu (4401) ({m and m[2]})", m and m[0] == "CLOSED" and m[2][0] == 4401)

    # --- Grundablauf ---------------------------------------------------------------------------------------------------
    nid = page([P("a", "Hallo"), P("b", "Zweiter")], "Grund")
    a, b = client(A), client(A)
    ha, _ = subscribe(a, nid)
    hb, _ = subscribe(b, nid)
    ok("sub: hello mit Rolle owner, schreibbar, gen", ha and ha["role"] == "owner" and not ha["ro"] and ha["gen"])
    ok("sync2: Zustand = Inhalt der Seite", same(a.blocks(nid)[0]["blocks"], [P("a", "Hallo"), P("b", "Zweiter")]) and a.blocks(nid)[1] == "Grund")
    a.edit(nid, lambda d: text_of(d, 0).insert(5, " Welt"), "r1")
    cid_a = a.docs[nid].client_id             # Kennung, unter der a geschrieben hat
    m = a.wait(("ACK", "REJECT"), nid)
    ok("update: ack mit ref", m and m[0] == "ACK" and m[2][0] == b"r1")
    ok("update kommt beim anderen an", wait_for(lambda: b.blocks(nid)[0]["blocks"][0]["data"]["text"] == "Hallo Welt"))
    time.sleep(1.5)
    bl, d = body_of(nid)
    ok(f"Materialisierung: note.body (rev {d['rev']})", bl and bl[0]["data"]["text"] == "Hallo Welt" and d["rev"] >= 2)
    # Awareness
    cur = {"anchor": {"type": {"client": 7, "clock": 3}, "tname": None, "item": {"client": 7, "clock": 4}, "assoc": 0},
           "head": {"type": None, "tname": "prosemirror", "item": None, "assoc": -1}}
    a.send("AW", nid, {"cursor": cur, "block": "b1", "typing": True, "name": "Fake", "username": "hk-test-a"})
    m = b.wait("AW", nid)
    st_ = json.loads(m[2][0])["state"] if m else {}
    ok(f"Awareness: Name/Farbe vom Server, kein Anmeldename ({st_})", st_ and st_["name"] != "Fake" and "username" not in st_
       and st_["cursor"] == {"anchor": {"type": {"client": 7, "clock": 3}, "item": {"client": 7, "clock": 4}, "assoc": 0},
                             "head": {"tname": "prosemirror", "assoc": -1}}
       and st_.get("block") == "b1" and st_.get("typing") is True and st_["color"] and "hk-test-a" not in json.dumps(st_))
    # 2.5 (Sicherheit): kaputte Awareness (wirft sonst in y-prosemirror bei allen anderen) faellt weg
    for bad in ({"anchor": "nonsense", "head": "x"}, {"anchor": {}, "head": {}}, {"anchor": {"item": {"client": -1, "clock": 0}}, "head": {"tname": "x"}},
                {"anchor": {"item": {"client": 1, "clock": 0}, "evil": 1}, "head": {"tname": "x"}}, {"x": 1}, [1, 2], 5):
        time.sleep(0.06)
        a.send("AW", nid, {"cursor": bad, "sel": bad, "block": "<img>", "typing": "ja"})
        m = b.wait("AW", nid)
        st_ = json.loads(m[2][0])["state"] if m else None
        ok(f"Awareness: ungueltig verworfen ({json.dumps(bad)[:60]} -> {st_})", m and (st_ is None or not {"cursor", "sel", "block", "typing"} & set(st_)))
    # Testlabor 2.11.: ohne Anzeigenamen sprachneutral die pseudonyme Kennung (der Client zeigt "Unbekannte Person (…)"
    # in SEINER Sprache), nie ein fest uebersetzter Text und nie der Anmeldename
    from saga.collab import _display
    from saga.core import local_ref as _lref
    with connect() as c_:
        was_dn = c_.execute("SELECT display_name FROM users WHERE username=?", (A,)).fetchone()[0]
        c_.execute("UPDATE users SET display_name='' WHERE username=?", (A,)); c_.commit()
    try:
        nm_, _col = _display(A)
        ok(f"Awareness ohne Anzeigenamen: Kennung statt uebersetztem Text ({nm_})", nm_ == _lref(A) and A not in nm_)
    finally:
        with connect() as c_:
            c_.execute("UPDATE users SET display_name=? WHERE username=?", (was_dn, A)); c_.commit()
    # Titel live
    a.edit(nid, lambda d: d.get("title", type=__import__("pycrdt").Text).insert(5, "!"))
    time.sleep(1.5)
    ok("Titel live -> note.title", body_of(nid)[1]["title"] == "Grund!")

    # --- Ablehnung -----------------------------------------------------------------------------------------------------
    def rejected(c, fn, what, code=None):
        c.edit(nid, fn, "x")
        m = c.wait(("ACK", "REJECT"), nid)
        info = json.loads(m[2][0]) if m and m[0] == "REJECT" else {}
        good = m and m[0] == "REJECT" and (code is None or info.get("code") == code)
        time.sleep(0.3)
        ok(f"reject: {what} ({info.get('code')})", good and same(c.blocks(nid)[0]["blocks"], b.blocks(nid)[0]["blocks"]))
    rejected(a, lambda d: frag(d).children.append(XmlElement("script", {"id": "evil"})), "unbekannter Knotentyp", "type")
    rejected(a, lambda d: list(frag(d).children)[0].attributes.__setitem__("onclick", "alert(1)"), "unbekanntes Attribut", "type")
    rejected(a, lambda d: text_of(d, 0).format(0, 2, {"script": {}}), "unbekannte Marke (Script)", "type")
    rejected(a, lambda d: _put(d, {"type": "paragraph", "attrs": {"id": "l1"}, "content": [
        {"type": "text", "text": "x", "marks": [{"type": "link", "attrs": {"href": "javascript:alert(1)"}}]}]}), "javascript:-Verweis", "sanitize")
    rejected(a, lambda d: _put(d, {"type": "buttons", "attrs": {"id": "bt", "data": {"buttons": [
        {"label": "x", "action": "db", "tpl": 5, "target": 6, "sig": "0" * 32}]}}}), "fremde Schaltflaechen-Signatur", "signature")
    rejected(a, lambda d: _put(d, {"type": "paragraph", "attrs": {"id": "big"}, "content": [{"type": "text", "text": "x" * 210000}]}),
             "Uebergroesse", "size")
    # Luecke: Update, das an einem nicht gesendeten haengt
    dd = Doc(); dd.apply_update(b.docs[nid].get_update()); s1 = dd.get_state(); text_of(dd, 1).insert(0, "1"); s2 = dd.get_state()
    text_of(dd, 1).insert(1, "2"); b.send("UPDATE", nid, dd.get_update(s2), b"z")
    m = b.wait(("ACK", "REJECT"), nid)
    ok("reject: Luecke (haengt an Unbekanntem) -> pending", m and m[0] == "REJECT" and json.loads(m[2][0])["code"] == "pending")
    b.docs[nid] = Doc(); b.docs[nid].apply_update(m[2][1])
    ok("nach reject: Zustand unveraendert, Seite unveraendert", body_of(nid)[0][0]["data"]["text"] == "Hallo Welt")

    # eigene Schaltflaeche mit Vorlage: Server signiert selbst (Korrektur-Update an alle)
    st, dbn = req("POST", "/api/notes", A, {"title": "DB", "kind": "database"}); made.append((A, dbn["id"]))
    st, tp = req("POST", "/api/notes", A, {"title": "Vorlage", "parent_id": dbn["id"], "template": True}); made.append((A, tp["id"]))
    a.edit(nid, lambda d: _put(d, {"type": "buttons", "attrs": {"id": "bt2", "data": {"buttons": [
        {"label": "Neu", "action": "db", "tpl": tp["id"], "target": dbn["id"]}]}}}), "s")
    m = a.wait(("ACK", "REJECT"), nid)
    time.sleep(0.5)
    bt = [x for x in b.blocks(nid)[0]["blocks"] if x["id"] == "bt2"]
    ok(f"eigene Vorlagen-Schaltflaeche: angenommen, Server-Signatur bei allen ({m and m[0]})",
       m and m[0] == "ACK" and bt and len(bt[0]["data"]["buttons"][0].get("sig") or "") == 32)

    # --- Nur lesen: Rolle view, Sperre, anderes Schema -------------------------------------------------------------------
    st, _ = req("PUT", f"/api/notes/{nid}/shares", A, {"type": "user", "target": BB, "role": "view"})
    v = client(BB)
    hv, _ = subscribe(v, nid)
    ok("Rolle view: hello ro", hv and hv["ro"] and hv["role"] == "view")
    v.edit(nid, lambda d: text_of(d, 0).insert(0, "V"), "v")
    m = v.wait(("ACK", "REJECT"), nid)
    ok("Rolle view: Update abgelehnt (readonly)", m and m[0] == "REJECT" and json.loads(m[2][0])["code"] == "readonly")
    st, _ = req("PUT", f"/api/notes/{nid}/shares", A, {"type": "user", "target": BB, "role": "edit"})
    m = v.wait("HELLO", nid, timeout=8)
    ok("Freigabe auf edit hochgestuft -> hello mit ro false", m and not json.loads(m[2][0])["ro"])
    v.docs[nid] = Doc(); v.docs[nid].apply_update(a.docs[nid].get_update())
    v.edit(nid, lambda d: text_of(d, 1).insert(0, "B:"), "v2")
    m = v.wait(("ACK", "REJECT"), nid)
    ok("Rolle edit: Update angenommen", m and m[0] == "ACK")
    ok("... bei a angekommen", wait_for(lambda: same(a.blocks(nid)[0]["blocks"], v.blocks(nid)[0]["blocks"])))
    # Erwaehnung einer Person ohne Zugriff (P6-E3: nur mit Zugriff) -> forbidden
    from saga.core import local_ref
    auth.get_user("collab-c") or auth.create_user("collab-c", None, "collab-c")     # Konto ohne Zugriff auf die Seite
    rejected(a, lambda d: _put(d, {"type": "paragraph", "attrs": {"id": "men"}, "content": [
        {"type": "text", "text": "Hallo "}, {"type": "mention", "attrs": {"u": local_ref("collab-c")}}]}), "Erwaehnung ohne Zugriff", "forbidden")
    # Datei eines anderen Kontos im Bild-Block -> forbidden
    rejected(a, lambda d: _put(d, {"type": "image", "attrs": {"id": "img", "file": {"url": "/files/" + "ab" * 12}},
                                   "content": [{"type": "icap"}]}), "fremde Datei im Bild", "forbidden")
    # fremde client_id: b (anderes Konto) schreibt unter der Kennung von a
    d2 = Doc(client_id=cid_a); d2.apply_update(v.docs[nid].get_update()); s0 = d2.get_state()
    text_of(d2, 1).insert(0, "Q"); v.send("UPDATE", nid, d2.get_update(s0), b"y")
    m = v.wait(("ACK", "REJECT"), nid)
    ok("reject: fremde client_id (Kennung eines anderen Kontos)", m and m[0] == "REJECT" and json.loads(m[2][0])["code"] == "client")
    v.docs[nid] = Doc(); v.docs[nid].apply_update(m[2][1])
    st, _ = req("PATCH", f"/api/notes/{nid}", A, {"locked": True})
    m = v.wait("HELLO", nid, timeout=8)
    ok("Seite gesperrt -> hello ro (locked)", m and json.loads(m[2][0])["ro"])
    v.edit(nid, lambda d: text_of(d, 1).insert(0, "Z"), "v3")
    m = v.wait(("ACK", "REJECT"), nid)
    ok("gesperrt: Update abgelehnt", m and m[0] == "REJECT")
    req("PATCH", f"/api/notes/{nid}", A, {"locked": False})
    sc = client(BB)
    hs, _ = subscribe(sc, nid, schema={"model": M.MODEL, "ver": 99, "hash": "x"})
    ok("anderes Schema (R1): nur lesen, why=schema", hs and hs["ro"] and hs["why"] == "schema")
    sc.close()
    # Rechte-Entzug
    st, _ = req("DELETE", f"/api/notes/{nid}/shares?type=user&target={BB}", A)
    if st != 200:
        st, _ = req("DELETE", f"/api/notes/{nid}/shares", A, {"type": "user", "target": BB})
    m = v.wait("BYE", nid, timeout=8)
    ok(f"Freigabe entzogen -> bye access ({st})", m and json.loads(m[2][0])["reason"] == "access")
    v.close()
    # Rechte-Entzug ueber eine Gruppe (Mitgliedschaft entfernt; regelmaessige Neupruefung, COLLAB_CHECK)
    GRP = "collab-test-grp"
    with connect() as c, c:
        gid = c.execute("SELECT id FROM groups WHERE name=?", (GRP,)).fetchone()
        gid = gid[0] if gid else c.execute("INSERT INTO groups (name, description, created) VALUES (?, '', ?)", (GRP, time.time())).lastrowid
        ub = c.execute("SELECT id FROM users WHERE username=?", (BB,)).fetchone()[0]
        ua = c.execute("SELECT id FROM users WHERE username=?", (A,)).fetchone()[0]
        for u_ in (ua, ub):                          # teilen geht nur mit Gruppen, in denen man selbst ist
            c.execute("INSERT INTO user_group (user_id, group_id) VALUES (?, ?) ON CONFLICT DO NOTHING", (u_, gid))
    st, _ = req("PUT", f"/api/notes/{nid}/shares", A, {"type": "group", "target": GRP, "role": "edit"})
    auth._ui_cache.clear()
    gv = client(BB)
    hg, _ = subscribe(gv, nid)
    ok(f"Freigabe ueber Gruppe: Abo mit Rolle edit ({st}, {hg and hg.get('role')})", hg and hg["role"] == "edit")
    with connect() as c, c:
        c.execute("DELETE FROM user_group WHERE user_id=? AND group_id=?", (ub, gid))
    m = gv.wait("BYE", nid, timeout=float(os.environ.get("COLLAB_CHECK", "25")) + 8)
    ok("Gruppe verlassen -> bye access (spaetestens nach der Neupruefung)", m and json.loads(m[2][0])["reason"] == "access")
    gv.close()
    req("DELETE", f"/api/notes/{nid}/shares", A, {"type": "group", "target": GRP})
    with connect() as c, c:
        c.execute("DELETE FROM groups WHERE name=?", (GRP,))

    # --- Titel-Leck --------------------------------------------------------------------------------------------------------
    secret = page([P("s", "geheim")], "Geheimprojekt Zebra")
    leak = page([P("l", f'Siehe <a href="/notes#{secret}">Geheimprojekt Zebra</a> und mehr')], "Leck")
    req("PUT", f"/api/notes/{leak}/shares", A, {"type": "user", "target": BB, "role": "edit"})
    lb = client(BB)
    hl, s2 = subscribe(lb, leak)
    raw = s2[2][0] if s2 else b""
    ok("Titel-Leck: Zustand fuer Nicht-Eigentuemer ohne Titel der verdeckten Seite", raw and b"Zebra" not in raw and b"Geheim" not in raw)
    lb.edit(leak, lambda d: text_of(d, 0).insert(0, "B "), "l")
    lb.wait(("ACK", "REJECT"), leak)
    time.sleep(1.5)
    bl, _ = body_of(leak)
    ok("... Materialisierung behaelt den Verweistext (Eigentuemer-Sicht)", bl and 'Geheimprojekt Zebra</a>' in bl[0]["data"]["text"]
       and bl[0]["data"]["text"].startswith("B Siehe"))
    blb, _ = body_of(leak, BB)
    ok("... und GET fuer b maskiert weiter", blb and "Zebra" not in blb[0]["data"]["text"])
    lb.close()
    # Verweis in einem undurchsichtigen Block (Beschriftung einer Einbettung = JSON-Wert im Zustand)
    emb = {"id": "e", "type": "embed", "data": {"service": "youtube", "source": "https://www.youtube.com/watch?v=abc",
                                                "embed": "https://www.youtube.com/embed/abc",
                                                "caption": f'c <a href="/notes#{secret}">Geheimprojekt Zebra</a>'}}
    leak2 = page([emb, P("q", "x")], "Leck2")
    req("PUT", f"/api/notes/{leak2}/shares", A, {"type": "user", "target": BB, "role": "edit"})
    lb = client(BB)
    _, s2 = subscribe(lb, leak2)
    raw = s2[2][0] if s2 else b""
    ok("Titel-Leck: undurchsichtiger Block ohne Verweistext im Zustand", raw and b"Zebra" not in raw)
    lb.edit(leak2, lambda d: text_of(d, 1).insert(0, "B "), "l2")
    m = lb.wait(("ACK", "REJECT"), leak2)
    time.sleep(1.5)
    bl, _ = body_of(leak2)
    ok("... angenommen, Materialisierung behaelt den Verweistext", m and m[0] == "ACK" and bl
       and bl[0]["data"]["caption"].endswith("Geheimprojekt Zebra</a>") and bl[1]["data"]["text"] == "B x")
    lb.close()

    # --- JSON-Schreiber waehrend Live -----------------------------------------------------------------------------------
    jn = page([P("a", "Eins"), P("b", "Zwei"), P("c", "Drei")], "JSON")
    j1, j2 = client(A), client(A)
    subscribe(j1, jn); subscribe(j2, jn)
    cur = body_of(jn)[1]
    st, d = req("PATCH", f"/api/notes/{jn}", A, {"body": json.dumps({"blocks": [P("a", "Eins"), P("b", "Zwei (App)"), P("c", "Drei")]}),
                                                 "format": "blocks"}, hdr={"Authorization": ""})
    ok("App-PATCH ohne rev waehrend Live: 200", st == 200)
    ok("... kommt als Update bei allen an", wait_for(lambda: all(c.blocks(jn)[0]["blocks"][1]["data"]["text"] == "Zwei (App)" for c in (j1, j2))))
    # gleichzeitig: live in a, JSON-Merge in c
    j1.edit(jn, lambda d: text_of(d, 0).insert(4, " live"), "m")
    j1.wait("ACK", jn)
    r = body_of(jn)[1]["rev"]
    st, d = req("PATCH", f"/api/notes/{jn}", A, {"body": json.dumps({"blocks": [P("a", "Eins"), P("b", "Zwei (App)"), P("c", "Drei (merge)")]}),
                                                 "format": "blocks", "rev": r - 1 if r > 1 else r, "merge": 1})
    ok(f"PATCH mit merge waehrend Live: {st}", st == 200)
    want = ["Eins live", "Zwei (App)", "Drei (merge)"]
    ok("... Live-Text und Merge-Text beide erhalten (CRDT und body)",
       wait_for(lambda: all([x["data"]["text"] for x in c.blocks(jn)[0]["blocks"]] == want for c in (j1, j2)))
       and wait_for(lambda: [x["data"]["text"] for x in body_of(jn)[0]] == want))
    # Bug 2173: JSON-Schreiber aendert denselben Block wie eine noch nicht materialisierte Live-Eingabe -> Konfliktblock
    # beim Uebernehmen (ingest). Danach muessen Live-Updates weiter angenommen werden (vorher: jedes folgende Update
    # "sanitize" abgelehnt, weil der Konflikt-Stempel nicht bereinigt im Doc stand; Raum materialisierte nicht mehr)
    kn = page([P("a", "Start"), P("b", "Zwei")], "Konflikt live")
    k1 = client(A); subscribe(k1, kn)
    rk = body_of(kn)[1]["rev"]
    k1.edit(kn, lambda d: text_of(d, 0).insert(5, " eins"), "k1")
    mk = k1.wait(("ACK", "REJECT"), kn)
    st, _ = req("PATCH", f"/api/notes/{kn}", A, {"body": json.dumps({"blocks": [P("a", "Start fremd"), P("b", "Zwei")]}),
                                                 "format": "blocks", "rev": rk, "merge": 1})
    ok(f"2173: Live-Eingabe angenommen, PATCH mit merge am selben Block: {st}", mk and mk[0] == "ACK" and st == 200)
    ok("2173: Konfliktblock kommt live an", wait_for(lambda: len(k1.blocks(kn)[0]["blocks"]) == 3))
    k1.edit(kn, lambda d: text_of(d, 0).insert(len(str(text_of(d, 0))), " weiter"), "k2")
    mk = k1.wait(("ACK", "REJECT"), kn)
    ok(f"2173: Update nach dem Konflikt angenommen ({mk[0] if mk else None} {mk[2][0][:60] if mk and mk[0] == 'REJECT' else ''})",
       mk and mk[0] == "ACK")
    def k_ok():
        bl = body_of(kn)[0]
        cf = [x for x in bl if (x.get("tunes") or {}).get("hkconflict")]
        return len(bl) == 3 and len(cf) == 1 and any(x["data"]["text"].endswith(" weiter") for x in bl) \
            and json.loads(clean_blocks(json.dumps({"blocks": bl}))[0])["blocks"] == bl
    ok("2173: materialisiert (Konfliktblock, Weitergetipptes, clean_blocks-fest)", wait_for(k_ok, 8.0))
    # Bugs-DB 2176: der Konfliktblock behaelt Zeitpunkt (at, Unix-Sekunden ~1,8e9 - vorher von _num_ok < 1e9 verworfen) und
    # Urheber (by/name: wer live geschrieben hat - vorher by "")
    cf = next((x["tunes"]["hkconflict"] for x in body_of(kn)[0] if (x.get("tunes") or {}).get("hkconflict")), {})
    cl = next((x.get("tunes", {}).get("hkconflict") for x in k1.blocks(kn)[0]["blocks"] if (x.get("tunes") or {}).get("hkconflict")), {})
    ok(f"2176: Konfliktblock mit at (jetzt) und Urheber (by = Handle von A, name) ({cf})",
       abs((cf.get("at") or 0) - time.time()) < 60 and cf.get("by") == local_ref(A) and bool(cf.get("name")))
    ok(f"2176: ... ebenso live im Doc ({cl})", cl.get("by") == local_ref(A) and abs((cl.get("at") or 0) - time.time()) < 60)
    k1.close()
    # Pruefung 2173: Konfliktblock macht das Merge-Ergebnis zu gross fuer clean_blocks (TooLarge) -> die noch nicht
    # materialisierte Live-Eingabe darf NICHT durch den Rueckfall auf den fremden Stand aus dem Doc verschwinden.
    # Tabelle (~100k Zeichen, je Seite < 200k): Zelle [0][0] live und per PATCH geaendert -> Konfliktkopie > 200k
    def tab(extra):
        rows = [[f"z{r}a " + " ".join(f"q{r}x{k}" for k in range(25)), f"z{r}b"] for r in range(500)]
        rows[0][0] += extra
        return {"id": "g", "type": "table", "data": {"withHeadings": False, "content": rows}}
    gn = page([P("a", "Kopf"), tab("")], "Konflikt gross")
    g1 = client(A); subscribe(g1, gn)
    rg = body_of(gn)[1]["rev"]
    g1.edit(gn, lambda d: M.write(d, {"blocks": [P("a", "Kopf"), tab(" LIVE")]}), "g1")
    mg = g1.wait(("ACK", "REJECT"), gn)
    st, _ = req("PATCH", f"/api/notes/{gn}", A, {"body": json.dumps({"blocks": [P("a", "Kopf"), tab(" fremd")]}),
                                                 "format": "blocks", "rev": rg, "merge": 1})
    ok(f"2173/gross: Live-Eingabe angenommen, PATCH mit merge: {mg and mg[0]} {st}", mg and mg[0] == "ACK" and st == 200)
    gj = lambda: json.dumps(g1.blocks(gn)[0]["blocks"], ensure_ascii=False)
    ok("2173/gross: fremde Aenderung kommt live an", wait_for(lambda: "fremd" in gj(), 8.0))
    ok("2173/gross: Live-Eingabe bleibt im Doc (kein Rueckfall auf den fremden Stand)", "LIVE" in gj())
    g1.close()
    # Version wiederherstellen: eine Version des jetzigen Stands anlegen (wie der Editor nach einer Pause), weiterschreiben,
    # dann diese Version zurueckholen
    with connect() as c, c:
        cur_ = c.execute("SELECT title, body, format FROM note WHERE id=?", (jn,)).fetchone()
        vid = c.execute("INSERT INTO note_version (note_id, uid, title, body, format, created, author) VALUES (?,?,?,?,?,?,?)",
                        (jn, A, cur_[0], cur_[1], cur_[2], time.time() - 3600, A)).lastrowid
    j2.edit(jn, lambda d: text_of(d, 2).insert(0, "spaeter "), "w")
    j2.wait("ACK", jn)
    wait_for(lambda: body_of(jn)[0][2]["data"]["text"].startswith("spaeter"))
    st = 200
    if True:
        st, d = req("POST", f"/api/notes/{jn}/versions/{vid}/restore")
        ok(f"Version wiederherstellen waehrend Live -> Update bei allen ({st})",
           st == 200 and wait_for(lambda: all(same(c.blocks(jn)[0]["blocks"], body_of(jn)[0]) for c in (j1, j2)))
           and not body_of(jn)[0][2]["data"]["text"].startswith("spaeter"))
    # blocks/move nach einer anderen Seite
    tgt = page([P("t1", "Ziel")], "Ziel")
    r = body_of(jn)[1]["rev"]
    st, d = req("POST", f"/api/notes/{jn}/blocks/move", A, {"ids": [body_of(jn)[0][0]["id"]], "to": tgt, "rev_a": r})
    ok(f"blocks/move waehrend Live -> Block verschwindet bei allen ({st})",
       st == 200 and wait_for(lambda: all(same(c.blocks(jn)[0]["blocks"], body_of(jn)[0]) for c in (j1, j2)))
       and len(body_of(jn)[0]) == 2)
    j1.close(); j2.close()

    # --- Alter Zustand (anderes Schema) mit nicht uebernommenen Live-Aenderungen (T5 Schritt 0) ----------------------------
    import pycrdt
    on = page([P("a", "Alt <code class=\"inline-code\">x</code>"), P("b", "Zwei")], "Altschema")
    st0, d0 = body_of(on)
    od = Doc(); od.apply_update(M.build({"blocks": st0}, "Altschema"))
    with od.transaction():                            # so sah ein Schema-1-Zustand aus: meta 1, Marke "code"
        od.get("meta", type=pycrdt.Map)["schema_ver"] = 1
        text_of(od, 0).format(4, 5, {"icode": None, "code": {}})
    text_of(od, 1).insert(4, " live")               # Live-Aenderung im Zustand selbst
    sv2 = od.get_state()
    text_of(od, 0).insert(0, "Neu: ")                 # ... und eine im Log
    upd_log = od.get_update(sv2)                     # (steht auch im Zustand - doppelt anwenden ist ein Leerlauf)
    now_ = time.time()
    with connect() as c, c:
        c.execute("INSERT INTO note_crdt (note_id, model, schema_ver, gen, state, sv, rev, base, base_title, updated, mat, used, owners) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (on, M.MODEL, 1, "altgen", od.get_update(), od.get_state(), d0["rev"], json.dumps({"blocks": st0}), "Altschema",
                   now_, 0, now_, "{}"))
        c.execute("INSERT INTO note_crdt_log (note_id, seq, upd, uid, at) VALUES (?,?,?,?,?)", (on, 1, upd_log, A, now_))
    ro_ = client(A); ho, _ = subscribe(ro_, on)
    want_ = ["Neu: Alt <code class=\"inline-code\">x</code>", "Zwei live"]
    ok("Altschema mit Live-Aenderungen: neuer Raum enthaelt sie (statt Neubau aus altem body)",
       ho and ho["gen"] != "altgen" and [x["data"]["text"] for x in ro_.blocks(on)[0]["blocks"]] == want_)
    bo, do_ = body_of(on)
    ok(f"... und note.body ueber den Schreibpfad (rev {d0['rev']} -> {do_['rev']})",
       [x["data"]["text"] for x in bo] == want_ and do_["rev"] > d0["rev"])
    with connect() as c:
        stn = c.execute("SELECT schema_ver, gen FROM note_crdt WHERE note_id=?", (on,)).fetchone()
    ok(f"... Zustand neu gebaut mit Schema {M.SCHEMA_VER} ({stn})", stn and stn[0] == M.SCHEMA_VER)
    ro_.close()
    # anderes Schema OHNE offene Aenderungen (updated <= mat): einfacher Neubau aus body, body bleibt
    on2 = page([P("a", "Ruhig")], "Altschema2")
    st2, d2 = body_of(on2)
    o2 = Doc(); o2.apply_update(M.build({"blocks": st2}, "Altschema2"))
    text_of(o2, 0).insert(0, "VERALTET ")
    with connect() as c, c:
        c.execute("INSERT INTO note_crdt (note_id, model, schema_ver, gen, state, sv, rev, base, base_title, updated, mat, used, owners) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (on2, M.MODEL, 1, "altgen2", o2.get_update(), o2.get_state(), d2["rev"], json.dumps({"blocks": st2}), "Altschema2",
                   now_ - 10, now_, now_, "{}"))
    r2 = client(A); h2_, _ = subscribe(r2, on2)
    ok("Altschema ohne offene Aenderungen: Neubau aus note.body",
       [x["data"]["text"] for x in r2.blocks(on2)[0]["blocks"]] == ["Ruhig"] and body_of(on2)[1]["rev"] == d2["rev"])
    r2.close()
    # Bugs-DB 2181: anderes Schema mit offenen Live-Aenderungen UND seither geaendertem body (drei Wege) - derselbe Block
    # live und im body geaendert -> Konfliktblock (Live-Fassung) mit Urheber = letzter Live-Schreiber laut Log (vorher by "")
    from saga.core import local_ref as _lr
    on3 = page([P("a", "Eins"), P("b", "Zwei")], "Altschema3")
    st3, d3 = body_of(on3)
    st_, _ = req("PATCH", f"/api/notes/{on3}", A, {"body": json.dumps({"blocks": [P("a", "Eins"), P("b", "Zwei fremd")]}),
                                                  "format": "blocks", "rev": d3["rev"]})
    o3 = Doc(); o3.apply_update(M.build({"blocks": st3}, "Altschema3"))
    with o3.transaction():
        o3.get("meta", type=pycrdt.Map)["schema_ver"] = 1
    sv3 = o3.get_state()
    text_of(o3, 1).insert(4, " live")
    with connect() as c, c:
        c.execute("INSERT INTO note_crdt (note_id, model, schema_ver, gen, state, sv, rev, base, base_title, updated, mat, used, owners) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (on3, M.MODEL, 1, "altgen3", o3.get_update(), o3.get_state(), d3["rev"], json.dumps({"blocks": st3}), "Altschema3",
                   now_, 0, now_, "{}"))
        c.execute("INSERT INTO note_crdt_log (note_id, seq, upd, uid, at) VALUES (?,?,?,?,?)", (on3, 1, o3.get_update(sv3), BB, now_))
        c.execute("INSERT INTO note_crdt_log (note_id, seq, upd, uid, at) VALUES (?,?,?,?,?)", (on3, 2, o3.get_update(o3.get_state()), "", now_))   # Server-Korrektur ohne uid
    r3 = client(A); subscribe(r3, on3)
    b3 = body_of(on3)[0]
    cf3 = next((x["tunes"]["hkconflict"] for x in b3 if (x.get("tunes") or {}).get("hkconflict")), {})
    ok(f"2181: Altschema + body geaendert: Konfliktblock aus der Live-Fassung ({st_}, {[x['data']['text'] for x in b3]})",
       st_ == 200 and any(x["data"]["text"] == "Zwei live" for x in b3) and any(x["data"]["text"] == "Zwei fremd" for x in b3))
    ok(f"2181: ... mit Urheber = letzter Live-Schreiber (by = Handle von B, name) und at ({cf3})",
       cf3.get("by") == _lr(BB) and bool(cf3.get("name")) and abs((cf3.get("at") or 0) - time.time()) < 60)
    r3.close()

    # --- Formel mit Vorschaubild live bearbeiten: render.stale setzt nur clean_blocks - kein reject sanitize ------------
    fid = secrets.token_hex(12)
    with connect() as c, c:
        c.execute("INSERT INTO file (id, uid, name, mime, size, is_image, created) VALUES (?,?,?,?,?,?,?)",
                  (fid, A, "formel.png", "image/png", 10, 1, time.time()))
    from saga.pages import src_hash
    mb = {"id": "m1", "type": "math", "data": {"tex": "x^2", "render": {"png": "/files/" + fid, "h": src_hash("x^2"), "w": 40, "hgt": 30}}}
    nm_ = page([mb, P("b", "Text")], "Formel")
    fm = client(A); subscribe(fm, nm_)
    fm.edit(nm_, lambda d: list(frag(d).children)[0].attributes.__setitem__("tex", "x^2+1"), "fm1")
    m = fm.wait(("ACK", "REJECT"), nm_)
    ok(f"Formel mit Vorschaubild live geaendert: angenommen ({m and m[0]})", m and m[0] == "ACK")
    wait_for(lambda: body_of(nm_)[0][0]["data"]["tex"] == "x^2+1")
    r_ = body_of(nm_)[0][0]["data"]
    ok("... materialisiert, Vorschaubild als veraltet markiert (stale)", r_["tex"] == "x^2+1" and r_.get("render", {}).get("stale") is True)
    fm.close()

    # --- Konvergenz-Fuzzing ------------------------------------------------------------------------------------------------
    rnd = random.Random(int(os.environ.get("SEED", "11")))
    fz = page([P(f"p{i}", f"Absatz {i}") for i in range(4)] + [
        {"id": "L", "type": "list", "data": {"style": "unordered", "meta": {}, "items": [{"content": "eins", "meta": {}, "items": []}]}}], "Fuzz")
    cs = [client(A), client(A), client(A)]
    for c in cs:
        subscribe(c, fz)
    WORDS = ["Haus", "Baum", " ", "กิน", "\U0001F44D", "é", "x", "<b>", "&"]

    def rnd_op(d):
        f = frag(d)
        kids = list(f.children)
        k = rnd.random()
        if k < 0.55 and kids:
            el = rnd.choice([x for x in kids if x.tag in ("paragraph", "header")] or kids)
            ts = [x for x in el.children if isinstance(x, XmlText)]
            if not ts:
                return
            t = ts[0]
            s = "".join(x for x, _ in t.diff() if isinstance(x, str))     # Klartext (str(XmlText) waere XML)
            n = len(s.encode("utf-8"))
            pos = len(s[:rnd.randint(0, len(s))].encode("utf-8"))
            if rnd.random() < 0.7 or n == 0:
                t.insert(pos, rnd.choice(WORDS), rnd.choice([None, None, {"b": {}}, {"i": {}}, {"color": {"c": "red"}}]))
            else:
                i = rnd.randint(0, len(s) - 1)          # 1-3 Zeichen ab Zeichen i (Laenge in UTF-8-Bytes, pycrdt)
                p1 = len(s[:i].encode("utf-8")); p2 = p1 + len(s[i:i + rnd.randint(1, 3)].encode("utf-8"))
                if p2 > p1:
                    del t[p1:p2]
        elif k < 0.7:
            _put(d, {"type": "paragraph", "attrs": {"id": "n" + str(rnd.randint(0, 10 ** 9))}, "content": [{"type": "text", "text": "neu"}]},
                 rnd.randint(0, len(kids)))
        elif k < 0.8 and len(kids) > 2:
            del f.children[rnd.randint(0, len(kids) - 1)]
        elif k < 0.9 and kids:
            el = rnd.choice(kids)
            if el.tag == "paragraph":
                el.attributes["style"] = {"c": rnd.choice(["red", "blue", "green"])}
        elif kids:
            el = rnd.choice(kids)
            if el.tag == "header":
                el.attributes["level"] = rnd.randint(1, 4)

    restart = os.environ.get("SAGA_RESTART_CMD")
    rounds = 6
    for rd in range(rounds):
        for c in cs:
            c.hold = rnd.random() < 0.5             # verzoegert: fremde Updates sammeln
        for _ in range(12):
            c = rnd.choice(cs)
            c.edit(fz, rnd_op)
            time.sleep(rnd.random() * 0.03)
        time.sleep(0.6)
        for c in cs:
            if c.hold:
                c.hold = False
                n = len(c.held)
                order = list(range(n)); rnd.shuffle(order)
                c.release(fz, order=order, dup=rnd.random() < 0.5)       # umgeordnet, teils doppelt
            c.send("SYNC1", fz, c.docs[fz].get_state())                    # Abgleich (wie nach jeder Luecke)
        if restart and rd == rounds // 2:
            for c in cs:
                c.close()
            subprocess.run(restart, shell=True, check=False)
            for _ in range(60):
                try:
                    if req("GET", "/healthz")[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(0.5)
            old = cs
            cs = []
            for o in old:
                n_ = client(A); n_.docs[fz] = o.docs[fz]; n_.gen = getattr(o, "gen", None)
                n_.sub(fz, keep=True)
                n_.wait("SYNC2", fz)
                # eigene, beim Server evtl. nicht angekommene Aenderungen nachreichen
                n_.send("UPDATE", fz, n_.docs[fz].get_update())
                cs.append(n_)
        time.sleep(0.8)
    for c in cs:
        c.send("SYNC1", fz, c.docs[fz].get_state())
    conv = settle(cs, fz, 8)
    ok(f"Fuzzing: {len(cs)} Clients, {rounds} Runden ({'mit' if restart else 'OHNE'} Server-Neustart) -> gleiche Zustaende", conv)
    time.sleep(2.0)
    mat, _ = body_of(fz)
    mine = cs[0].blocks(fz)[0]["blocks"]
    ok("Fuzzing: Materialisierung = Zustand der Clients", mat is not None and same(mat, mine))
    ok("Fuzzing: Materialisierung clean_blocks-fest", same(json.loads(clean_blocks(json.dumps({"blocks": mat}))[0])["blocks"], mat))
    if not restart:
        print("     Hinweis: SAGA_RESTART_CMD fehlt - Neustart mitten im Fuzzing nicht geprueft", flush=True)
    for c in cs:
        c.close()

    # --- Verdichtung, Log ------------------------------------------------------------------------------------------------
    time.sleep(4.5)
    with connect() as c:
        n_log = c.execute("SELECT COUNT(*) FROM note_crdt_log WHERE note_id=?", (fz,)).fetchone()[0]
        st_ = c.execute("SELECT model, schema_ver, length(state), updated <= mat FROM note_crdt WHERE note_id=?", (fz,)).fetchone()
    ok(f"Verdichtung: Log leer nach Ruhe/Schliessen ({n_log}), Zustand mit Modell-Kennung {st_[:2]}",
       n_log == 0 and st_[0] == M.MODEL and st_[1] == M.SCHEMA_VER and st_[3])
    # Wiederoeffnen: gleicher Zustand (gen bleibt)
    r1 = client(A); h1, _ = subscribe(r1, fz)
    ok("Wiederoeffnen: Zustand aus note_crdt (gleiche gen, gleicher Inhalt)", same(r1.blocks(fz)[0]["blocks"], mat))
    r1.close()
    # --- 3481: Alt-Titel mit Zeichen, die clean_line jetzt entfernt, blockieren das Live-Bearbeiten nicht ------------------------
    tg_ = lambda t: "".join(chr(0xE0000 + ord(x)) for x in t)  # noqa: E731
    for nm_, alt_ in (("doppeltes FE0F", "Herz \u2764\ufe0f\ufe0f"), ("FE0F an Buchstabe", "Ca\ufe0fe"), ("Tag-Text", "Ton" + tg_("geheim") + "fall"),
                      ("England", "A \U0001F3F4" + tg_("gbeng") + "\U000E007F")):
        n3481 = page([{"id": "p1", "type": "paragraph", "data": {"text": "Hallo"}}], title="Platzhalter")
        with connect() as c, c:
            c.execute("UPDATE note SET title=? WHERE id=?", (alt_, n3481))
        c3481 = client(A); subscribe(c3481, n3481)
        def _txt3481(dd):
            el = list(frag(dd).children)[0]
            next(x for x in el.children if isinstance(x, XmlText)).insert(5, " Welt")
        c3481.edit(n3481, _txt3481, "x")
        m3481 = c3481.wait(("ACK", "REJECT"), n3481)
        c3481.close()
        wait_for(lambda: (body_of(n3481)[0] or [{}])[0].get("data", {}).get("text") == "Hallo Welt", 6)
        ok(f"3481: Text-Edit bei Alt-Titel ({nm_}) live angenommen ({m3481[0] if m3481 else None})",
           m3481 and m3481[0] == "ACK" and (body_of(n3481)[0] or [{}])[0].get("data", {}).get("text") == "Hallo Welt")
finally:
    try:
        live(False)
    except Exception:  # noqa: BLE001
        pass
    for u, n in made:
        try:
            req("DELETE", f"/api/notes/{n}", u)
        except Exception:  # noqa: BLE001
            pass
    try:
        from saga import userdata
        if auth.get_user("collab-c"):
            userdata.delete_user_data("collab-c", drop_user=True)
    except Exception:  # noqa: BLE001
        pass


print(f"{sum(res)}/{len(res)}", "ALLES GRUEN" if all(res) else "FEHLER")
sys.exit(0 if all(res) else 1)
