"""Schluessel mit Seitenbeschraenkung (roots): die Regel fuer Bezuege an der Schreibstelle, gegen einen laufenden Test-Server.

Ein Bezug auf etwas, das der Schluessel nicht lesen darf (Widget-Quelle, eingebettete Datenbank, Knopf-Ziel, sid eines
Originals), steht nach einem Schreiben nur dort, wo er vorher schon stand. Lesen und unveraendertes Zurueckschreiben,
Verschieben, Kopien erlaubter Originale und Vorlagen gehen weiter. Dazu: Personen nur aus dem sichtbaren Inhalt, und
gleichzeitiges Schreiben an Eltern- und Unterseite ohne Verklemmung."""
import base64
import io
import json
import os
import secrets
import sys
import time
import threading
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
os.environ.setdefault("SAGA_SKIP_BACKUP", "1")
from itsdangerous import TimestampSigner        # noqa: E402
from PIL import Image                            # noqa: E402

import auth                                      # noqa: E402
import db                                        # noqa: E402
from saga.core import local_ref                  # noqa: E402

B = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080")
BASE = os.environ["BASE_URL"].rstrip("/")
HOST = urllib.parse.urlparse(BASE).netloc
STATE = os.environ["STATE_DIR"]
UA, UB = "hk-test-a", "hk-test-b"
TAG = secrets.token_hex(3)
NONE = "a" * 24                                  # gibt es nicht
res = []
NOTES, TOKENS = [], []


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c or info is None else f"-> {str(info)[:400]}", flush=True)


def cookie(uid):
    return "saga=" + TimestampSigner(os.environ["SESSION_SECRET"]).sign(
        base64.b64encode(json.dumps({"uid": uid, "sec_at": int(time.time())}).encode())).decode()


def call(m, p, b=None, uid=None, bearer=None, raw=None, ctype=None, headers=None):
    h = {"Host": HOST, "Accept": "application/json, text/event-stream"}
    if uid:
        h["Cookie"] = cookie(uid)
        h["X-Saga"] = "1"
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    h.update(headers or {})
    data = raw
    if b is not None:
        data, h["Content-Type"] = json.dumps(b).encode(), "application/json"
    elif ctype:
        h["Content-Type"] = ctype
    try:
        with urllib.request.urlopen(urllib.request.Request(B + p, data=data, method=m, headers=h), timeout=60) as r:
            body, st = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, st = e.read(), e.code
    try:
        return st, json.loads(body)
    except ValueError:
        return st, body.decode("utf-8", "replace")


def q(sql, args=()):
    with db.connect() as c, c:
        cur = c.execute(sql, args)
        try:
            return cur.fetchall()
        except Exception:  # noqa: BLE001
            return None


N = [0]


def tool(tok, name, **args):
    N[0] += 1
    st, d = call("POST", "/mcp", {"jsonrpc": "2.0", "id": N[0], "method": "tools/call", "params": {"name": name, "arguments": args}},
                 bearer=tok, headers={"MCP-Protocol-Version": "2025-06-18"})
    r = (d.get("result") or {}) if isinstance(d, dict) else {}
    return r.get("isError"), "".join(c.get("text", "") for c in r.get("content") or [])


def png(color):
    b = io.BytesIO()
    Image.new("RGB", (64, 40), color).save(b, "PNG")
    return b.getvalue()


def upload(uid, note, color=(10, 20, 30)):
    bd = "----apirootsreste"
    mp = (f"--{bd}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"b.png\"\r\nContent-Type: image/png\r\n\r\n").encode() \
        + png(color) + f"\r\n--{bd}--\r\n".encode()
    st, d = call("POST", "/api/files", uid=uid, raw=mp, ctype=f"multipart/form-data; boundary={bd}",
                 headers={"X-Saga-Note": str(note)} if note else None)
    return d["file"]["url"][7:]


def page(title, parent=None, uid=UA, **kw):
    b = dict({"title": title}, **kw)
    if parent:
        b["parent_id"] = parent
    st, d = call("POST", "/api/notes", b, uid=uid)
    NOTES.append((uid, d["id"]))
    return d["id"]


def img(f, bid=None, typ="image"):
    b = {"type": typ, "data": {"file": {"url": f"/files/{f}"}, "caption": "", "title": "x"}}
    if bid:
        b["id"] = bid
    return b


def para(text, bid=None):
    b = {"type": "paragraph", "data": {"text": text}}
    if bid:
        b["id"] = bid
    return b


def web_save(nid, blocks, uid=UA):
    return call("PATCH", f"/api/notes/{nid}", {"body": json.dumps({"blocks": blocks}), "format": "blocks"}, uid=uid)


def body_of(nid):
    return q("SELECT body FROM note WHERE id=?", (nid,))[0][0] or ""


def blocks_of(nid):
    return json.loads(body_of(nid) or "{}").get("blocks") or []


def v1(tok, nid, blocks=None, **kw):
    if blocks is not None:
        kw["blocks"] = blocks
    return call("PATCH", f"/api/v1/pages/{nid}", kw, bearer=tok)


def stored(nid, fid):
    r = q("SELECT body, props, icon, cover, title FROM note WHERE id=?", (nid,))[0]
    return any(f"/files/{fid}" in str(x or "") for x in r)


def nein(st, d, status=400, code="bad_request"):
    """Abgelehnt mit genau diesem Status UND Fehlercode (ein 500 zaehlt nicht als bestanden)."""
    return st == status and isinstance(d, dict) and d.get("code") == code


def mcp_nein(err, txt, code="bad_request"):
    return err is True and txt.startswith(code + ":")


def refused(name, nid, fid, fn):
    """fn(file_id) -> (status, antwort): muss 400 sein, nichts speichern und fuer eine erfundene ID genau gleich aussehen."""
    st, d = fn(fid)
    ok(f"{name}: fremd liegende Datei -> 400, nichts gespeichert", nein(st, d) and not (nid and stored(nid, fid)), (st, d))
    st2, d2 = fn(NONE)
    ok(f"{name}: erfundene ID -> gleiche Antwort (kein Orakel)", (st2, d2) == (st, d), (st, d, st2, d2))


def token(name, scopes, roots=None):
    b = {"name": name, "scopes": scopes}
    if roots is not None:
        b["roots"] = roots
    st, d = call("POST", "/api/account/api-tokens", b, uid=UA)
    TOKENS.append(d["id"])
    return d["token"]


SCOPES = ["mcp", "read:pages", "write:pages", "read:files", "write:files", "read:db", "write:db", "read:tasks", "read:calendar"]
TIEFE_MAX = 8                                     # = notes.MAX_NEST


def toggle(inner, bid):
    return {"id": bid, "type": "toggle", "data": {"title": "t", "blocks": inner}}


def in_toggles(blocks, n, p):
    for i in range(n):
        blocks = [toggle(blocks, f"{p}{i}")]
    return blocks


def synced_block(bid, sid=None, blocks=None):
    d = {}
    if sid:
        d["sid"] = sid
    if blocks is not None:
        d["blocks"] = blocks
    return {"id": bid, "type": "synced", "data": d}


def alle(blocks):
    """Alle Bloecke eines Baums, ohne Tiefengrenze."""
    for b in blocks or []:
        yield b
        d = b.get("data") or {}
        yield from alle(d.get("blocks"))
        for col in d.get("cols") or []:
            yield from alle(col.get("blocks"))


def original(nid, inner, bid):
    st, d = web_save(nid, [synced_block(bid, blocks=inner)])
    assert st == 200, (st, d)
    return blocks_of(nid)[0]["data"]["sid"]


def ref(kind, bid, db_id):
    if kind == "kennzahl":
        d = {"type": "widget", "data": {"kind": "metric", "cfg": {"db": db_id, "agg": "count"}}}
    elif kind == "zitat":
        d = {"type": "widget", "data": {"kind": "quote", "cfg": {"src": "db", "db": db_id}}}
    elif kind == "datenbank":
        d = {"type": "database", "data": {"db": db_id}}
    else:
        d = {"type": "buttons", "data": {"buttons": [{"label": "L", "action": "db", "target": db_id}]}}
    return dict(d, id=bid)


ARTEN = ("kennzahl", "zitat", "datenbank", "knopf")


def traegt(nid, db_id):
    """Steht db_id als Quelle bzw. Ziel im gespeicherten Inhalt der Seite?"""
    for b in alle(blocks_of(nid)):
        d = b.get("data") or {}
        werte = [d.get("db") if b.get("type") == "database" else None, (d.get("cfg") or {}).get("db")]
        werte += [x.get("target") for x in d.get("buttons") or []]
        if any(str(v) == str(db_id) for v in werte if v):
            return True
    return False


def sid_auf(nid, sid):
    return any(b.get("type") == "synced" and (b.get("data") or {}).get("sid") == sid for b in alle(blocks_of(nid)))


def rev(nid):
    return q("SELECT rev FROM note WHERE id=?", (nid,))[0][0]


def seite(title, parent, blocks):
    n = page(title, parent)
    st, d = web_save(n, blocks)
    assert st == 200, (st, d)
    return n


def lesen(tk, nid):
    st, d = call("GET", f"/api/v1/pages/{nid}", bearer=tk)
    assert st == 200, (st, d)
    return d["blocks"]


def kinder(nid):
    return q("SELECT count(*) FROM note WHERE parent_id=? AND deleted_at IS NULL", (nid,))[0][0]


def verboten(st, d):
    return nein(st, d, 403, "forbidden")


def aufbau():
    R, O = page(f"Wurzel B {TAG}"), page(f"Aussen B {TAG}")
    aus, innen = page("aussen", O, kind="database"), page("innen", R, kind="database")
    geheim = "Geheim-" + secrets.token_hex(4)
    page(geheim, aus)
    page("offen", innen)
    return R, O, aus, innen, geheim


def vorlage_seite(db_id, blocks):
    n = seite("Vorlage", db_id, blocks)
    st, d = call("PATCH", f"/api/notes/{n}", {"template": True}, uid=UA)
    assert st == 200, (st, d)
    return n


def waehrend_web_speichert(nid, blocks, fn):
    """Die Seite nid wird gerade gespeichert (Transaktion offen), waehrend fn() laeuft; danach wird sie bestaetigt."""
    out = {}
    with db.connect() as c:
        c.execute("UPDATE note SET body=?, rev=rev+1 WHERE id=?", (json.dumps({"blocks": blocks}), nid))
        t = threading.Thread(target=lambda: out.setdefault("r", fn()))
        t.start()
        wartet, bis = False, time.time() + 30
        while not wartet and t.is_alive() and time.time() < bis:
            time.sleep(0.05)
            wartet = q("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'")[0][0] > 0
        c.commit()
    t.join(60)
    return wartet, out.get("r")


def part_bezuege():
    R, O, AUS, IN, geheim = aufbau()
    T = token("bezuege roots", SCOPES, [R])
    PUB = page("oeffentlich", R)
    for art in ARTEN:
        x = ref(art, "x" + art, AUS)
        # neue Kopie eines erlaubten Originals mit einem Block, dessen ID die Seite schon hat
        KA = page(f"Original {art}", R)
        sid = original(KA, [para("frei", "g1")], "o1")
        P = seite(f"Seite {art}", R, [x, para("e", "e1")])
        neu = dict(synced_block("c1", sid, [para("frei", "g1"), x]))
        neu["data"]["src"] = {"rev": rev(KA)}            # wie beim Lesen geliefert: Basis fuers Durchschreiben
        st, d = v1(T, P, lesen(T, P) + [neu])
        ok(f"{art}: Bezug der Seite gelangt nicht ueber eine neue Kopie in ein anderes Original", not traegt(KA, AUS)
           and (verboten(st, d) or st == 200), (st, d, body_of(KA)))
        if art.startswith(("kennzahl", "zitat")):
            leer = json.loads(json.dumps(x))
            leer["data"]["cfg"]["db"] = None
            neu = synced_block("c2", sid, [para("frei", "g1"), leer])
            neu["data"]["src"] = {"rev": rev(KA)}            # wie beim Lesen geliefert: Basis fuers Durchschreiben
            st, d = v1(T, P, [b for b in lesen(T, P) if b["type"] != "synced"] + [neu])
            ok(f"{art}: leere Quelle in einer neuen Kopie wird nicht ergaenzt", not traegt(KA, AUS), (st, d, body_of(KA)))
        # Original mit verborgenem Bezug: kopieren auf eine Seite
        KH = page(f"Original verborgen {art}", R)
        sh = original(KH, [ref(art, "h1", AUS)], "oh")
        vorher = body_of(PUB)
        st, d = v1(T, PUB, lesen(T, PUB) + [synced_block("k" + art, sh)])
        ok(f"{art}: Kopie eines Originals mit verborgenem Bezug -> 403, nichts gespeichert",
           verboten(st, d) and not sid_auf(PUB, sh) and body_of(PUB) == vorher, (st, d))
        st2, d2 = v1(T, PUB, lesen(T, PUB) + [synced_block("k" + art, "Z" * 16)])
        ok(f"{art}: unbekannte sid -> gleiche Antwort", (st2, d2) == (st, d), (st, d, st2, d2))
        # ... auch eine Ebene tiefer
        n0 = kinder(PUB)
        st, d = call("POST", "/api/v1/pages", {"title": "unter", "parent_id": PUB, "blocks": [synced_block("k1", sh)]}, bearer=T)
        ok(f"{art}: neue Unterseite mit solcher Kopie -> 403, keine Seite", verboten(st, d) and kinder(PUB) == n0
           and f"/notes#" not in body_of(PUB), (st, d))
        # Block der Seite in ein neues Original huellen
        P2 = seite(f"Huelle {art}", R, [ref(art, "y1", AUS), para("e", "e1")])
        vorher = body_of(P2)
        st, d = v1(T, P2, [synced_block("s1", blocks=lesen(T, P2)[:1]), para("e", "e1")])
        ok(f"{art}: Block mit verborgenem Bezug in ein neues Original -> 403, Seite unveraendert",
           verboten(st, d) and body_of(P2) == vorher, (st, d))
        # ... bzw. in ein vorhandenes, das anderswo schon als Kopie steht
        P3 = seite(f"Vorhanden {art}", R, [ref(art, "y2", AUS), synced_block("s2", blocks=[para("leer", "l1")])])
        s3 = blocks_of(P3)[1]["data"]["sid"]
        st, d = v1(T, PUB, lesen(T, PUB) + [synced_block("v" + art, s3)])
        assert st == 200, (st, d)
        gelesen = lesen(T, P3)
        gelesen[1]["data"]["blocks"].append(gelesen.pop(0))
        vorher = body_of(P3)
        st, d = v1(T, P3, gelesen)
        ok(f"{art}: Block mit verborgenem Bezug in ein vorhandenes Original -> 403, Seite unveraendert",
           verboten(st, d) and body_of(P3) == vorher, (st, d))
        # verschachtelte Kopie in einem neuen Original (rueckt beim Speichern auf die Seite)
        KO = page(f"Original aussen {art}", O)
        so = original(KO, [para("z", "z1")], "oo")
        P4 = seite(f"Geschachtelt {art}", R, [ref(art, "y3", AUS), synced_block("s5", so), para("e", "e1")])
        g = lesen(T, P4)
        st, d = v1(T, P4, [g[0], g[2], synced_block("s4", blocks=[synced_block("s6", blocks=[ref(art, "y3", AUS)])])])
        ok(f"{art}: geschachtelte Kopie in neuem Original bringt keinen zweiten Bezug", verboten(st, d)
           and len([b for b in alle(blocks_of(P4)) if b.get("type") not in ("synced", "paragraph")]) == 1, (st, d))
        P4 = seite(f"Doppelt {art}", R, [ref(art, "y3", AUS), para("e", "e1")])
        # ein bisheriger Bezug deckt genau einen Block
        zwei = lesen(T, P4)
        if art in ("kennzahl", "zitat"):
            zwei[0]["data"]["cfg"]["db"] = None
        st, d = v1(T, P4, [zwei[0], json.loads(json.dumps(zwei[0])), zwei[1]])
        n = sum(1 for b in blocks_of(P4) if str(AUS) in json.dumps(b.get("data")))
        ok(f"{art}: doppelt geschickter Block traegt den Bezug hoechstens einmal", n <= 1, (st, d, body_of(P4)))
        # auf eine andere Seite uebernehmen bzw. innerhalb der Seite verschieben
        ZIEL = seite(f"Ziel {art}", R, [para("z")])
        P5 = seite(f"Quelle {art}", R, [ref(art, "y4", AUS), ref(art, "y5", IN), para("e", "e1")])
        vorher = body_of(ZIEL)
        st, d = v1(T, ZIEL, lesen(T, ZIEL) + [ref(art, "y4", AUS)])
        ok(f"{art}: verborgenen Bezug auf eine andere Seite uebernehmen -> 403", verboten(st, d) and body_of(ZIEL) == vorher, (st, d))
        g = lesen(T, P5)
        st, d = v1(T, P5, [toggle([g[0]], "tv"), g[2], g[1]])
        ok(f"{art}: innerhalb der Seite verschieben geht", st == 200 and len(blocks_of(P5)) == 3
           and str(AUS) in json.dumps(blocks_of(P5)[0]), (st, d, body_of(P5)))
        st, d = v1(T, ZIEL, lesen(T, ZIEL) + [ref(art, "y5", IN)])
        ok(f"{art}: erlaubten Bezug auf eine andere Seite uebernehmen geht", st == 200 and traegt(ZIEL, IN), (st, d))
        # Gegenrichtung: lesen und unveraendert zurueckschreiben, Text daneben und im Original aendern
        P6 = seite(f"Alles {art}", R, [ref(art, "y6", AUS), synced_block("s6", blocks=[ref(art, "y7", AUS), para("alt", "t1")]),
                                       toggle([ref(art, "y8", AUS)], "tg"), para("e", "e1")])
        st, d = v1(T, P6, lesen(T, P6))
        ok(f"{art}: unveraendertes Zurueckschreiben geht, die Bezuege bleiben", st == 200
           and json.dumps(blocks_of(P6)).count(str(AUS)) >= 1 and len([b for b in alle(blocks_of(P6)) if b.get("id") in ("y6", "y7", "y8")]) == 3,
           (st, d))
        g = lesen(T, P6)
        g[1]["data"]["blocks"][1]["data"]["text"] = "neu"
        g[3]["data"]["text"] = "auch neu"
        st, d = v1(T, P6, g)
        ok(f"{art}: Text daneben und im Original aendern geht", st == 200 and "auch neu" in body_of(P6) and '"neu"' in body_of(P6),
           (st, d))
        g = lesen(T, P6)
        g[1:2] = g[1]["data"]["blocks"]
        st, d = v1(T, P6, g)
        ok(f"{art}: Original wieder in die Seite aufloesen geht", st == 200 and not any(b["type"] == "synced" for b in blocks_of(P6)),
           (st, d, body_of(P6)))
        # gleiche Block-ID auf der Seite und im eingesetzten Original
        KG = page(f"Original gleich {art}", R)
        sg = original(KG, [ref(art, "gl", AUS)], "og")
        P7 = seite(f"Gleich {art}", R, [para("seite", "gl"), synced_block("s7", sg)])
        st, d = v1(T, P7, lesen(T, P7))
        ok(f"{art}: zurueckschreiben bei gleicher Block-ID auf Seite und im Original geht", st == 200 and traegt(KG, AUS), (st, d))
        # Kopie eines Originals mit erlaubtem Bezug
        KE = page(f"Original erlaubt {art}", R)
        se = original(KE, [ref(art, "i1", IN)], "oe")
        st, d = v1(T, PUB, lesen(T, PUB) + [synced_block("e" + art, se)])
        ok(f"{art}: Kopie eines Originals mit erlaubtem Bezug geht", st == 200 and sid_auf(PUB, se), (st, d))

    KW = page("Original schreiben", R)
    sw = original(KW, [para("alt", "w1")], "ow")
    PW = seite("Kopie schreiben", R, [synced_block("cw", sw)])
    g = lesen(T, PW)
    g[0]["data"]["blocks"][0]["data"]["text"] = "durchgeschrieben"
    st, d = v1(T, PW, g)
    ok("Aendern in der Kopie eines erlaubten Originals kommt dort an", st == 200 and "durchgeschrieben" in body_of(KW), (st, d))

    # veroeffentlichte Seite: nach allen Versuchen steht nichts Verborgenes darauf
    st, d = call("GET", "/api/account/public-name", uid=UA)
    if not (d or {}).get("name"):
        call("PUT", "/api/account/public-name", {"name": f"bz-{TAG}"}, uid=UA)
    st, d = call("PUT", f"/api/notes/{PUB}/publish", {}, uid=UA)
    assert st == 200, (st, d)
    st, html = call("GET", urllib.parse.urlparse(d["url"]).path)
    ok("veroeffentlichte Seite zeigt nichts aus der Datenbank ausserhalb", st == 200 and geheim not in str(html), (st, str(html)[:300]))
    call("DELETE", f"/api/notes/{PUB}/publish", uid=UA)


def part_vorlagen():
    R, O, AUS, IN, _g = aufbau()
    T = token("bezuege vorlagen", SCOPES, [R])
    D = page("Datenbank V", R, kind="database")
    KH = page("Original V", R)
    sh = original(KH, [ref("kennzahl", "h1", AUS)], "oh")
    for name, inhalt, geht in (("erlaubte Quelle", [ref("kennzahl", "v1", IN)], True),
                               ("verborgene Quelle", [ref("kennzahl", "v2", AUS)], False),
                               ("verborgene eingebettete Datenbank", [ref("datenbank", "v3", AUS)], False),
                               ("Kopie mit verborgener Quelle", [synced_block("v4", sh)], False)):
        V = seite(name, D, inhalt)
        st, d = call("PATCH", f"/api/notes/{V}", {"template": True}, uid=UA)
        assert st == 200, (st, d)
        n0 = kinder(D)
        st, d = call("POST", f"/api/v1/databases/{D}/rows", {"template": V, "title": "z"}, bearer=T)
        if geht:
            ok(f"Zeile aus Vorlage ({name}) -> 201", st == 201 and traegt(d["id"], IN), (st, d))
        else:
            ok(f"Zeile aus Vorlage ({name}) -> 403, keine Zeile", verboten(st, d) and kinder(D) == n0, (st, d))


def part_personen():
    R, O = page(f"Wurzel P {TAG}"), page(f"Aussen P {TAG}")
    ich = f'<span class="hk-mention" data-u="{local_ref(UA)}">@A</span>'
    er = f'<span class="hk-mention" data-u="{local_ref(UB)}">@B</span>'
    KO = page("Original Personen", O)
    so = original(KO, [para(er, "m1")], "o1")
    T = token("bezuege personen", SCOPES, [R])
    # die Erwaehnung einer Person ohne Zugriff liesse das Speichern nicht durch: Stand direkt setzen (wie nach Teilen/Entzug)
    q("UPDATE note SET body=? WHERE id=?", (json.dumps({"blocks": [synced_block("o1", so, [para(er, "m1")])]}), KO))
    for name, huelle in (("flach", 0), ("tief", TIEFE_MAX - 1)):
        P = seite(f"Personen {name}", R, [para(ich, "a1")] + in_toggles([synced_block("c1", so)], huelle, "p"))
        web = call("GET", f"/api/notes/{P}", uid=UA)[1].get("people") or {}
        ok(f"{name}: Ausgang: im Web beide Personen", set(web) == {local_ref(UA), local_ref(UB)}, web)
        err, m = tool(T, "get_page", id=P)
        st, d = call("GET", f"/api/v1/pages/{P}", bearer=T)
        ok(f"{name}: Personen nur aus dem sichtbaren Inhalt", st == 200 and not err and set(d.get("people") or {}) == {local_ref(UA)}
           and local_ref(UB) not in m, (st, d.get("people"), m[:300]))


def ohne_id(st, d):
    """403, und die Meldung nennt keine Zahl (alle IDs hier sind Zahlen)."""
    return verboten(st, d) and not any(ch.isdigit() for ch in d.get("error", ""))


def part_meldung():
    R, O, AUS, IN, _g = aufbau()
    T = token("bezuege meldung", SCOPES, [R])
    for art in ("kennzahl", "zitat"):
        P = seite(f"Meldung {art}", R, [ref(art, "y2", AUS), synced_block("s2", blocks=[para("leer", "l1")])])
        g = lesen(T, P)
        ok(f"{art}: Ausgang: Quelle beim Lesen leer", g[0]["data"]["cfg"]["db"] is None, g[0])
        g[1]["data"]["blocks"].append(g.pop(0))
        st, d = v1(T, P, g)
        ok(f"{art}: Ablehnung nennt keine ID, die nicht geschickt wurde", ohne_id(st, d), (st, d))


def part_reihenfolge():
    R, O, AUS, IN, _g = aufbau()
    T = token("bezuege reihenfolge", SCOPES, [R])
    for art in ARTEN:
        for was, inhalt in (("Text", [para("frei", "gl")]), ("Bezug", [ref(art, "gl", AUS)])):
            K = page(f"Original {art} {was}", R)
            sid = original(K, inhalt, "og")
            P = seite(f"Davor {art} {was}", R, [synced_block("s8", sid), ref(art, "gl", AUS), para("e", "e1")])
            st, d = v1(T, P, lesen(T, P))
            ids = [b.get("id") for b in blocks_of(P)]
            ok(f"{art}: Kopie ({was}) vor Block mit gleicher ID: unveraendert zurueckschreiben geht, die Seite behaelt ihre ID",
               st == 200 and ids == ["s8", "gl", "e1"] and traegt(P, AUS), (st, d, ids))


def part_vorlage_original():
    R, O, AUS, IN, _g = aufbau()
    T = token("bezuege eintragsvorlage", SCOPES, [R])
    D = page("Datenbank E", R, kind="database")
    V = vorlage_seite(D, [para("kopf", "k1")])
    st, d = v1(T, V, lesen(T, V) + [synced_block("sv", blocks=[para("nur Text", "v1")])])
    ok("Eintragsvorlage: neues Original mit reinem Text geht", st == 200 and "nur Text" in body_of(V), (st, d))
    st, d = v1(T, V, lesen(T, V))
    ok("Eintragsvorlage: danach unveraendert zurueckschreiben geht", st == 200, (st, d))
    V2 = vorlage_seite(D, [ref("datenbank", "h1", AUS)])
    vorher = body_of(V2)
    st, d = v1(T, V2, [synced_block("sw", blocks=lesen(T, V2))])
    ok("Eintragsvorlage: verborgener Bezug wandert auch dort nicht in ein neues Original",
       verboten(st, d) and body_of(V2) == vorher, (st, d))


def part_ohne_inhalt():
    R, O, AUS, IN, _g = aufbau()
    T = token("bezuege kopfdaten", SCOPES, [R])
    for was, kw in (("Tags", {"tags": ["a"]}), ("Symbol", {"icon": "x"})):
        P = seite(f"Kopfdaten {was}", R, [para("x", "p1")])
        wartet, r = waehrend_web_speichert(P, [para("x", "p1"), ref("kennzahl", "n1", AUS)], lambda: v1(T, P, **kw))
        ok(f"{was} aendern, waehrend die Seite im Web eine Quelle bekommt -> 200, beides bleibt",
           wartet and r and r[0] == 200 and traegt(P, AUS), (wartet, r))


def part_altbestand():
    R, O, AUS, IN, _g = aufbau()
    T = token("bezuege altbestand", SCOPES, [R])
    P = seite("Altbestand", R, [para("x", "p1")])
    alt = {"id": "d1", "type": "database", "data": {"db": AUS, "notiz": "<script>a</script>b"}}       # nicht bereinigt
    q("UPDATE note SET body=? WHERE id=?", (json.dumps({"blocks": [alt, para("x", "p1")]}), P))
    g = lesen(T, P)
    g[1]["data"]["text"] = "neu"
    st, d = v1(T, P, g)
    ok("nicht bereinigter Datenbank-Block: Text daneben aendern geht", st == 200 and "neu" in body_of(P) and traegt(P, AUS), (st, d))


def part_block_id():
    R, O, AUS, IN, _g = aufbau()
    T, TF = token("bezuege block id", SCOPES, [R]), token("bezuege block id frei", SCOPES)
    for art in ("Text", "kennzahl"):
        for wert in (["a"], {"a": 1}):
            b = para("x") if art == "Text" else ref("kennzahl", "w", IN)
            b["id"] = wert
            P = seite("Block-ID", R, [para("alt", "p1")])
            frei = v1(TF, P, [b])[0]
            st, d = v1(T, P, [b])
            ok(f"{art} mit {type(wert).__name__} als Block-ID: wie ohne roots, kein Serverfehler", st < 500 and st == frei, (st, d, frei))


def part_viele():
    R, O, AUS, IN, _g = aufbau()
    T = token("bezuege viele", SCOPES, [R])
    K = page("Viele Originale", R)
    st, d = web_save(K, [synced_block(f"s{i}", blocks=[ref("kennzahl", f"w{i}", IN), para("t " * 150, f"t{i}")]) for i in range(300)])
    assert st == 200, (st, d)
    sids = [b["data"]["sid"] for b in blocks_of(K)]
    P = seite("Viele Kopien", R, [para("x", "p1")])
    t0 = time.time()
    st, d = v1(T, P, [synced_block(f"c{i}", s) for i, s in enumerate(sids)])
    dauer = time.time() - t0
    print(f"INFO {len(sids)} Kopien einsetzen: {dauer:.2f} s", flush=True)
    ok("viele Kopien erlaubter Originale einsetzen geht", st == 200 and len(blocks_of(P)) == len(sids), (st, d))


def part_dauer():
    R = page(f"Wurzel D {TAG}")
    T = token("bezuege dauer", SCOPES, [R])
    PAR = page("Eltern D", R)
    kids = []
    for i in range(3):
        st, d = call("POST", "/api/v1/pages", {"title": "", "parent_id": PAR}, bearer=T)
        assert st == 201, (st, d)
        NOTES.append((UA, d["id"]))
        kids.append(d["id"])
    for k in kids:
        web_save(k, [synced_block("o" + str(k), blocks=[para("kind", "t" + str(k))]), para("m", "m" + str(k))])
    sids = [blocks_of(k)[0]["data"]["sid"] for k in kids]
    q("UPDATE note SET created=? WHERE id=?", (time.time() - 3600, kids[2]))       # eine aeltere Unterseite
    web_save(PAR, blocks_of(PAR) + [synced_block(f"c{i}", s) for i, s in enumerate(sids)] + [para("wandert", "w1")])
    ende = time.time() + 20
    stati, zaehler = [], [0, 0, 0]

    def titel(k):
        n = 0
        while time.time() < ende:
            n += 1
            stati.append(v1(T, k, title=f"Titel {n}")[0])
            zaehler[0] += 1

    def schieben():                                              # wie im Web: Block zwischen Eltern- und Unterseite
        wo, hin = PAR, kids[0]
        while time.time() < ende:
            st = call("POST", f"/api/notes/{wo}/blocks/move", {"ids": ["w1"], "to": hin, "rev_a": rev(wo)}, uid=UA)[0]
            stati.append(st)
            if st == 200:
                zaehler[1] += 1
                wo, hin = hin, wo

    def eltern():
        n = 0
        while time.time() < ende:
            n += 1
            i = n % 3
            bl = call("GET", f"/api/v1/pages/{PAR}", bearer=T)[1]["blocks"]
            for b in bl:
                if b["type"] == "synced" and b["data"].get("sid") == sids[i] and b["data"].get("blocks"):
                    b["data"]["blocks"][0]["data"]["text"] = f"kind {n}"
            stati.append(v1(T, PAR, bl)[0])
            zaehler[2] += 1
    ts = [threading.Thread(target=titel, args=(k,)) for k in kids] + [threading.Thread(target=schieben), threading.Thread(target=eltern)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(90)
    schlecht = sorted({s for s in stati if s >= 500})
    ok(f"gleichzeitig Titel/Verschieben/Elternseite ({zaehler}): kein Serverfehler", not schlecht and min(zaehler) > 0,
       (len([s for s in stati if s >= 500]), schlecht))


ALT = [tuple(r) for r in q("SELECT k, v FROM setting WHERE k='api'")]
try:
    auth.save_setting("api", {"rate": 100000, "rate_write": 100000, "max_tokens": 50})
    time.sleep(5.6)
    for part in (part_bezuege, part_vorlagen, part_personen, part_meldung, part_reihenfolge, part_vorlage_original,
                 part_ohne_inhalt, part_altbestand, part_block_id, part_viele, part_dauer):
        try:
            part()
        except Exception as ex:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            ok(f"{part.__name__} ohne Ausnahme", False, ex)
finally:
    q("DELETE FROM setting WHERE k='api'")
    for k, v in ALT:
        q("INSERT INTO setting (k, v) VALUES (?,?)", (k, v))
    q("DELETE FROM public_name WHERE name=?", (f"bz-{TAG}",))
    for tid in TOKENS:
        call("DELETE", f"/api/account/api-tokens/{tid}", uid=UA)
    for uid, nid in reversed(NOTES):
        call("DELETE", f"/api/notes/{nid}", uid=uid)
print(f"\nAPI_ROOTS_BEZUEGE {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
sys.exit(0 if res and all(res) else 1)
