"""4283/4269: API-Schluessel mit Seitenbeschraenkung (roots) gegen einen laufenden Test-Server.

4283: Eine Seite mit tief sitzender Kopie eines synchronisierten Blocks ist gueltig - lesen und bearbeiten geht; die
Pruefungen fuer Schluessel mit roots sehen dabei jeden Block. Zu tiefe EINGABEN bleiben 400.
4269: unter Vorlagen legt ein solcher Schluessel nichts an; Titel aendern bzw. Unterseite anlegen, waehrend die
Elternseite gleichzeitig gespeichert wird; Vorlagen mit Datei-Adresse im Titel bzw. geloeschter Datei.
get_widgets: ein Wert steht nur bei genau dem Widget, aus dessen Einstellungen er berechnet wurde.
4269: Archiviertes zurueckholen innerhalb der roots; Zeilen von Vorlagen-Datenbanken nur lesen."""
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
from saga.notes import FILES_DIR                   # noqa: E402

B = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080")
BASE = os.environ["BASE_URL"].rstrip("/")
HOST = urllib.parse.urlparse(BASE).netloc
STATE = os.environ["STATE_DIR"]
UA, UB = "hk-test-a", "hk-test-b"
TAG = secrets.token_hex(3)
NONE = "a" * 24                                  # gibt es nicht
res = []
NOTES, TOKENS, DATEIEN = [], [], []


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
    DATEIEN.append(d["file"]["url"][7:])
    return DATEIEN[-1]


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


def widget(bid, db_id):
    return {"id": bid, "type": "widget", "data": {"kind": "upcoming", "cfg": {"dbs": [{"db": db_id, "date": "dat"}]}}}


def quellen(blocks, bid):
    return [x.get("db") for b in alle(blocks) if b.get("id") == bid for x in (b.get("data", b).get("cfg") or {}).get("dbs") or []]


def part_tief():
    R, R2 = page(f"Wurzel {TAG}"), page(f"Aussen {TAG}")
    DBOUT = page("DB aussen", R2, kind="database")
    call("PATCH", f"/api/notes/{DBOUT}", {"schema": {"props": [{"id": "dat", "name": "Datum", "type": "date"}]}}, uid=UA)
    geheim = "Geheim-" + secrets.token_hex(4)
    KOUT = page("Original aussen", R2)
    sid_out = original(KOUT, [para(geheim, "g1")], "o9")
    wort = "Innen-" + secrets.token_hex(4)
    ich = f'<span class="hk-mention" data-u="{local_ref(UA)}">@A</span>'
    T, TF = token("4283 roots", SCOPES, [R]), token("4283 frei", SCOPES)

    # (Toggles um die Kopie, Toggles im Original): 3 = schon bisher in der Grenze, 7/1 = Fall aus der Meldung, 8/7 = Hoechstfall
    for aussen, innen in ((3, 1), (7, 1), (TIEFE_MAX - 1, TIEFE_MAX - 1)):     # hoechstens: ein Container zaehlt seine Ebene mit
        name = f"Kopie {aussen}+{innen}"
        K = page(f"Original {aussen}", R)
        sid = original(K, in_toggles([para(wort + " " + ich, "i1"), widget("w1", DBOUT)], innen, "a"), "o1")
        P = page(name, R)
        basis = in_toggles([synced_block("c1", sid)], aussen, "p") + [synced_block("c2", sid_out), para("ende", "e1")]
        st, d = web_save(P, basis)
        ok(f"{name}: Web speichert", st == 200, (st, d))
        vorher_k = body_of(K)
        st, d = call("GET", f"/api/notes/{P}", uid=UA)
        ok(f"{name}: Web liest, Erwaehnung mit Name", st == 200 and local_ref(UA) in (d.get("people") or {}), (st, d.get("people")))
        for wer, tk in (("roots", T), ("frei", TF)):
            st, d = call("GET", f"/api/v1/pages/{P}", bearer=tk)
            txt = json.dumps(d)
            ok(f"{name} {wer}: GET mit Inhalt der Kopie", st == 200 and wort in txt, (st, txt[:200]))
            st2, m = call("GET", f"/api/v1/pages/{P}?format=markdown", bearer=tk)
            ok(f"{name} {wer}: GET Markdown", st2 == 200 and wort in str(m.get("markdown")), (st2, m))
            err, m = tool(tk, "get_page", id=P, blocks=True)
            ok(f"{name} {wer}: MCP get_page", not err and wort in m, m[:200])
            err, w = tool(tk, "get_widgets", page_id=P)
            ws = json.loads(w[w.index("{"):w.rindex("}") + 1])["widgets"] if not err else []      # MCP rahmt die Antwort
            ok(f"{name} {wer}: MCP get_widgets nennt das Widget der Kopie", [x["block_id"] for x in ws] == ["w1"], w[:200])
            if wer == "roots":
                ok(f"{name} roots: Quelle ausserhalb verborgen (GET und get_widgets)", st == 200 and quellen(d["blocks"], "w1") == [None]
                   and quellen([{"id": x["block_id"], "cfg": x["cfg"]} for x in ws], "w1") == [None]
                   and (ws[0].get("value") or {"error": "no_access"}).get("error") == "no_access", (quellen(d["blocks"], "w1"), ws))
                ok(f"{name} roots: Original ausserhalb bleibt Platzhalter", geheim not in txt + w + m + str(st2)
                   and [b["data"].get("src") for b in d["blocks"] if b.get("id") == "c2"] == [{"noaccess": True}], txt[:300])

            # zurueckschreiben wie gelesen: der eingesetzte Inhalt zaehlt nicht zur Tiefe der Seite (4288), auch tief
            # unten aendert sich weder die Seite noch das Original (verborgene Quellen bleiben dort erhalten)
            alt, alt_k = body_of(P), body_of(K)
            st, d2 = v1(tk, P, d["blocks"])
            ok(f"{name} {wer}: PATCH mit eingesetztem Inhalt -> 200, Seite und Original unveraendert",
               st == 200 and body_of(P) == alt and body_of(K) == alt_k, (st, d2))
            st, d2 = v1(tk, P, basis[:-1] + [para("neu " + wer, "e1")])
            ok(f"{name} {wer}: PATCH (Kopie nur mit sid)", st == 200 and "neu " + wer in body_of(P), (st, d2))
            st, d2 = call("POST", f"/api/v1/pages/{P}/blocks", {"block_id": "e1", "mode": "insert_after", "markdown": "dazu " + wer}, bearer=tk)
            ok(f"{name} {wer}: Block einfuegen", st == 200 and "dazu " + wer in body_of(P), (st, d2))
            st, d2 = v1(tk, P, append_markdown="an " + wer)
            ok(f"{name} {wer}: append_markdown", st == 200 and "an " + wer in body_of(P), (st, d2))
            err, m = tool(tk, "append_to_page", id=P, markdown="mcp " + wer)
            ok(f"{name} {wer}: MCP append_to_page", not err and "mcp " + wer in body_of(P), m[:200])
            st, d2 = v1(tk, P, title=f"{name} {wer}")
            ok(f"{name} {wer}: Titel", st == 200, (st, d2))
        kopien = [b["data"] for b in alle(blocks_of(P)) if b.get("type") == "synced"]
        ok(f"{name}: gespeichert bleiben Kopien ohne Inhalt, Original unveraendert",
           len(kopien) == 2 and all(set(k) == {"sid"} for k in kopien) and body_of(K) == vorher_k, kopien)

        # die Pruefungen fuer roots laufen auf solchen Seiten genauso
        stand = body_of(P)
        st, d = v1(T, P, basis[:-1] + [widget("w9", DBOUT), para("x", "e1")])
        ok(f"{name}: neue Quelle ausserhalb -> 403, nichts gespeichert", st == 403 and body_of(P) == stand, (st, d))
        err, m = tool(T, "add_widget", page_id=P, kind="upcoming", cfg={"dbs": [{"db": DBOUT, "date": "dat"}]})
        ok(f"{name}: MCP add_widget mit Quelle ausserhalb -> wie unbekannt, nichts gespeichert",
           mcp_nein(err, m, "not_found") and body_of(P) == stand, m)

    # Original ausserhalb neu einsetzen (auf der tiefen Seite)
    stand = body_of(P)
    Q = page("Ohne Kopie aussen", R)
    web_save(Q, basis[:-2] + [para("ende", "e1")])
    st, d = v1(T, Q, basis)
    ok("tiefe Seite: neue Kopie eines Originals ausserhalb -> 403", st == 403 and sid_out not in body_of(Q) and body_of(P) == stand, (st, d))
    # zu tiefe Eingaben bleiben 400
    for wer, tk in (("roots", T), ("frei", TF)):
        for n in (TIEFE_MAX + 1, 2 * TIEFE_MAX + 4):
            alt = body_of(Q)
            st, d = v1(tk, Q, in_toggles([para("z")], n, "z"))
            ok(f"{wer}: PATCH mit {n} Ebenen -> 400", nein(st, d) and body_of(Q) == alt, (st, d))
            st, d = call("POST", "/api/v1/pages", {"title": "z", "parent_id": R, "blocks": in_toggles([para("z")], n, "z")}, bearer=tk)
            ok(f"{wer}: anlegen mit {n} Ebenen -> 400", nein(st, d), (st, d))


def vorlage(db_id, title, blocks=None, kind=None):
    n = page(title, db_id, **({"kind": kind} if kind else {}))
    if blocks is not None:
        web_save(n, blocks)
    st, d = call("PATCH", f"/api/notes/{n}", {"template": True}, uid=UA)
    assert st == 200, (st, d)
    return n


def zeile(tok, db_id, **b):
    st, d = call("POST", f"/api/v1/databases/{db_id}/rows", b, bearer=tok)
    if st == 201:
        NOTES.append((UA, d["id"]))
    return st, d


def part_vorlagen():
    R, O = page(f"Wurzel V {TAG}"), page(f"Aussen V {TAG}")
    D = page("Datenbank", R, kind="database")
    T, TF = token("4269 roots", SCOPES, [R]), token("4269 frei", SCOPES)

    # Vorlage, die selbst eine Datenbank ist: darunter legt ein Schluessel mit roots nichts an
    VDB = vorlage(D, "Vorlage als Datenbank", kind="database")
    innen = vorlage(VDB, "innere Vorlage", [para("x")])
    n0 = q("SELECT count(*) FROM note WHERE parent_id=?", (VDB,))[0][0]
    st, d = zeile(T, VDB, title="ohne")
    ok("unter einer Vorlage ohne innere Vorlage -> 404", st == 404, (st, d))
    st, d = zeile(T, VDB, title="mit", template=innen)
    ok("unter einer Vorlage aus innerer Vorlage -> 404, nichts angelegt",
       st == 404 and q("SELECT count(*) FROM note WHERE parent_id=?", (VDB,))[0][0] == n0, (st, d))
    err, m = tool(T, "create_row", database_id=VDB, title="mcp", template=innen)
    ok("... MCP create_row ebenso", mcp_nein(err, m, "not_found"), m)
    st, d = zeile(TF, VDB, title="frei", template=innen)
    ok("ohne roots wie bisher", st == 201, (st, d))

    # Datei-Adresse nur im Titel der Vorlage gehoert nicht zu dem, was mitkommen darf
    OUT, BILD = upload(UA, O, (9, 1, 1)), upload(UA, O, (1, 9, 1))
    web_save(O, [img(OUT), img(BILD)])
    V = vorlage(D, f"siehe /files/{OUT}", [img(BILD, "b1")])
    st, d = zeile(T, D, template=V, title=f"siehe /files/{OUT}")
    ok("Datei-Adresse aus dem Vorlagen-Titel -> 400", nein(st, d) and not q(
        "SELECT 1 FROM note WHERE parent_id=? AND is_template=0 AND title LIKE ? AND deleted_at IS NULL", (D, f"%{OUT}%")), (st, d))
    st, d = zeile(T, D, template=V, title="normal")
    ok("Bild im Inhalt der Vorlage kommt weiter mit", st == 201 and BILD in body_of(d.get("id")), (st, d))

    # Vorlage mit geloeschter Datei: der Block kommt nicht mit, die Zeile bleibt speicherbar
    W1, W2, W3, DA = (upload(UA, O, (i, i, 9)) for i in (1, 2, 3, 4))
    web_save(O, [img(W1), img(W2), img(W3), img(DA)])
    bl = [img(W1, "b1"), toggle([img(W2, "b2", "attaches"), para("bleibt", "p1")], "t1"),
          {"id": "k1", "type": "columns", "data": {"cols": [{"blocks": [img(W3, "b3")]}, {"blocks": [img(DA, "b4")]}]}},
          {"id": "m1", "type": "math", "data": {"tex": "a", "render": {"png": f"/files/{W1}", "h": "0" * 16, "w": 10, "hgt": 10}}}]
    V2 = vorlage(D, "mit Dateien", bl)
    for f in (W1, W2, W3):
        q("DELETE FROM file WHERE id=?", (f,))
    for wer, fn in (("roots", lambda: zeile(T, D, template=V2)), ("frei", lambda: zeile(TF, D, template=V2)),
                    ("Web", lambda: call("POST", f"/api/notes/{V2}/duplicate", {"parent_id": D}, uid=UA))):
        st, d = fn()
        nid = d.get("id") if isinstance(d, dict) else None
        b = body_of(nid) if nid else ""
        ok(f"{wer}: Zeile ohne die geloeschten Dateien, der Rest bleibt", st in (200, 201) and not any(f in b for f in (W1, W2, W3))
           and DA in b and "bleibt" in b and '"m1"' in b, (st, d, b))
        st, d = web_save(nid, blocks_of(nid) + [para("spaeter")])
        ok(f"{wer}: spaeteres Speichern geht", st == 200, (st, d))
    ok("die Vorlage selbst bleibt unveraendert", W1 in body_of(V2) and W2 in body_of(V2))


def waehrend_web_speichert(nid, blocks, fn):
    """Die Seite nid wird gerade gespeichert (Transaktion offen), waehrend fn() laeuft; danach wird sie bestaetigt."""
    return waehrend("UPDATE note SET body=?, rev=rev+1 WHERE id=?", (json.dumps({"blocks": blocks}), nid), fn)


def waehrend(sql, args, fn):
    """fn() laeuft, waehrend sql in einer offenen Transaktion steht; bestaetigt wird, sobald fn() an der Zeilensperre wartet."""
    out = {}
    with db.connect() as c:
        c.execute(sql, args)
        t = threading.Thread(target=lambda: out.setdefault("r", fn()))
        t.start()
        wartet, bis = False, time.time() + 30
        while not wartet and t.is_alive() and time.time() < bis:      # bis die Anfrage wirklich an der Zeilensperre steht
            time.sleep(0.05)
            wartet = q("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND wait_event_type='Lock'")[0][0] > 0
        c.commit()
    t.join(60)
    return wartet, out.get("r")


def aelter(color):
    """Vor Tagen hochgeladen und noch an keiner Seite - zaehlt nicht als "eben hochgeladen"."""
    f = upload(UA, "", color)
    q("UPDATE file SET created=? WHERE id=?", (time.time() - 3 * 86400, f))
    return f


def arch(tok, nid, on=True):
    return call("POST", f"/api/v1/pages/{nid}/archive", {"archived": on}, bearer=tok)


def web_arch(nid, on=True, uid=UA):
    st, d = call("POST", f"/api/notes/{nid}/archive", {"archived": on}, uid=uid)
    assert st == 200, (st, d)


def stand(nid):
    """(archiviert, Elternseite, im Papierkorb)"""
    r = q("SELECT archived, parent_id, deleted_at FROM note WHERE id=?", (nid,))[0]
    return r[0] is not None, r[1], r[2] is not None


def part_zurueck():
    """4269: ein Schluessel mit roots holt Archiviertes zurueck - nur innerhalb seiner Seitenbaeume."""
    R, O = page(f"Wurzel A {TAG}"), page(f"Aussen A {TAG}")
    T, TF = token("4269 archiv", SCOPES, [R]), token("4269 archiv frei", SCOPES)

    A = page("A", R)
    A1, A2 = page("A1", A), page("A2", A)
    web_arch(A2)
    st, d = arch(T, A)
    ok("archivieren wie bisher", st == 200 and stand(A)[0] and stand(A1)[0], (st, d))
    st, d = arch(T, A, False)
    ok("zurueckholen in den roots -> 200 samt Unterseite",
       st == 200 and d.get("count") == 2 and stand(A) == (False, R, False) and stand(A1) == (False, A, False), (st, d))
    ok("die frueher einzeln archivierte Unterseite bleibt archiviert", stand(A2)[0])
    st, d = arch(T, A2, False)
    ok("... und laesst sich einzeln zurueckholen", st == 200 and stand(A2) == (False, A, False), (st, d))
    st, d = arch(T, A, False)
    ok("nicht archiviert -> 200, nichts zu tun", st == 200 and d.get("count") == 0, (st, d))
    web_arch(A)
    err, m = tool(T, "archive_page", id=A, archived=False)
    ok("MCP archive_page archived=false ebenso", not err and not stand(A)[0] and not stand(A1)[0], m)

    X = page("X", O)
    web_arch(X)
    st, d = arch(T, X, False)
    st2, d2 = arch(T, 10 ** 12, False)
    ok("ausserhalb der roots -> 404, bleibt archiviert, wie eine erfundene ID",
       st == 404 and (st2, d2) == (st, d) and stand(X) == (True, O, False), (st, d, st2, d2))
    err, m = tool(T, "archive_page", id=X, archived=False)
    ok("... MCP ebenso", mcp_nein(err, m, "not_found") and stand(X)[0], m)
    st, d = arch(TF, X, False)
    ok("ohne roots wie bisher", st == 200 and not stand(X)[0], (st, d))

    W = page("verschoben", R)
    web_arch(W)
    q("UPDATE note SET parent_id=? WHERE id=?", (O, W))
    st, d = arch(T, W, False)
    ok("inzwischen hinausverschoben -> 404", st == 404 and stand(W) == (True, O, False), (st, d))

    P = page("geloescht", R)
    web_arch(P)
    st, d = call("DELETE", f"/api/notes/{P}", uid=UA)
    assert st == 200, (st, d)
    st, d = arch(T, P, False)
    ok("im Papierkorb -> 404, Papierkorb unveraendert", st == 404 and stand(P) == (True, R, True), (st, d))

    E = page("Eltern", R)
    K = page("Kind", E)
    K1 = page("Enkel", K)
    web_arch(E)
    st, d = arch(T, K, False)
    ok("Elternseite noch archiviert -> 409, nichts nach oben gehaengt",
       nein(st, d, 409, "conflict") and stand(K) == (True, E, False) and stand(K1)[0], (st, d))
    st, d = arch(T, K1, False)
    ok("... auch zwei Ebenen darunter", st == 409 and stand(K1) == (True, K, False), (st, d))
    err, m = tool(T, "archive_page", id=K, archived=False)
    ok("... MCP ebenso", err is True and stand(K) == (True, E, False), m)
    st, d = arch(T, E, False)
    ok("erst die Elternseite: alles wieder da", st == 200 and d.get("count") == 3 and not stand(K1)[0], (st, d))

    E2 = page("Eltern gleichzeitig", R)
    K2 = page("Kind gleichzeitig", E2)
    wartet, r = waehrend("UPDATE note SET archived=? WHERE id IN (?, ?)", (time.time(), E2, K2), lambda: arch(T, K2, False))
    ok("Elternseite wird waehrend des Zurueckholens archiviert -> 409, nichts nach oben gehaengt",
       wartet and r and r[0] == 409 and stand(K2) == (True, E2, False), (wartet, r, stand(K2)))
    W2 = page("gleichzeitig verschoben", R)
    web_arch(W2)
    wartet, r = waehrend("UPDATE note SET parent_id=? WHERE id=?", (O, W2), lambda: arch(T, W2, False))
    ok("waehrend des Zurueckholens hinausverschoben -> 404, bleibt archiviert",
       wartet and r and r[0] == 404 and stand(W2) == (True, O, False), (wartet, r, stand(W2)))

    OP = page("oben aussen", O)
    RR = page("eigene Wurzel", OP)
    T2 = token("4269 archiv tief", SCOPES, [RR])
    web_arch(OP)
    st, d = arch(T2, RR, False)
    ok("Wurzel mit archivierter Elternseite ausserhalb -> 409, haengt weiter dort",
       st == 409 and stand(RR) == (True, OP, False), (st, d))
    web_arch(OP, False)
    web_arch(RR)
    st, d = arch(T2, RR, False)
    ok("Wurzel allein archiviert -> 200", st == 200 and stand(RR) == (False, OP, False), (st, d))

    D = page("Datenbank", R, kind="database")
    Z = page("Zeile", D)
    st, d = arch(T, Z)
    st2, d2 = arch(T, Z, False)
    ok("Zeile archivieren und zurueckholen", st == 200 and st2 == 200 and stand(Z) == (False, D, False), (st, d, st2, d2))
    web_arch(D)
    st, d = arch(T, Z, False)
    ok("Zeile einer archivierten Datenbank -> 409", st == 409 and stand(Z) == (True, D, False), (st, d))
    web_arch(D, False)

    V = vorlage(D, "Eintrags-Vorlage")
    st, d = arch(T, V)
    st2, d2 = arch(T, V, False)
    ok("Eintrags-Vorlage archivieren und zurueckholen", st == 200 and st2 == 200 and not stand(V)[0], (st, d, st2, d2))

    FR = page("fremd", uid=UB)
    FA = page("fremd Kind", FR, uid=UB)
    st, d = call("PUT", f"/api/notes/{FR}/shares", {"type": "user", "target": UA, "role": "edit"}, uid=UB)
    assert st == 200, (st, d)
    T3 = token("4269 archiv geteilt", SCOPES, [FR])
    web_arch(FA, uid=UB)
    st, d = arch(T3, FA, False)
    ok("geteilte Seite: Zurueckholen bleibt dem Eigentuemer", st in (403, 404) and stand(FA)[0], (st, d))
    web_arch(FA, False, uid=UB)
    st, d = arch(T3, FA)
    ok("... Archivieren ebenso", st == 403 and not stand(FA)[0], (st, d))

    web_arch(A)
    nur = token("4269 archiv lesen", ["read:pages"], [R])
    st, d = arch(nur, A, False)
    ok("ohne write:pages -> 403", st == 403 and stand(A)[0], (st, d))


def part_zeilen():
    """4269: Zeilen einer Vorlagen-Datenbank oeffnen, nur lesend."""
    R, O = page(f"Wurzel Z {TAG}"), page(f"Aussen Z {TAG}")
    D = page("Datenbank", R, kind="database")
    VDB = vorlage(D, "Vorlage als Datenbank", kind="database")
    wort = "Zeilenwort" + secrets.token_hex(3)
    Z = page(wort, VDB)
    F = upload(UA, Z, (3, 9, 3))
    web_save(Z, [para("Inhalt der Zeile", "p1"), img(F, "b1"),
                 {"id": "c1", "type": "checklist", "data": {"items": [{"text": "eins", "checked": False}]}}])
    st, d = call("POST", f"/api/notes/{Z}/comments", {"body": "Hinweis", "block_id": "p1"}, uid=UA)
    assert st in (200, 201), (st, d)
    T = token("4269 zeilen", SCOPES + ["read:files", "write:files", "write:comments", "read:comments"], [R])
    TO = token("4269 zeilen aussen", SCOPES + ["read:comments"], [O])

    st, d = call("POST", f"/api/v1/databases/{VDB}/query", {}, bearer=T)
    ok("Abfrage zeigt die Zeile (wie bisher)", st == 200 and Z in [x["id"] for x in d["rows"]], (st, d))
    st, d = call("GET", f"/api/v1/pages/{Z}", bearer=T)
    ok("Zeile oeffnen -> 200", st == 200 and "Inhalt der Zeile" in json.dumps(d.get("blocks")), (st, d))
    ok("... ohne die ID der Vorlage als Elternseite", st == 200 and d.get("parent_id") is None, d)
    err, m = tool(T, "get_page", id=Z)
    ok("MCP get_page", not err and "Inhalt der Zeile" in m, m[:200])
    st, d = call("GET", f"/api/v1/pages/{Z}/comments", bearer=T)
    ok("Kommentare lesen", st == 200 and "Hinweis" in json.dumps(d), (st, d))
    st, d = call("GET", f"/api/v1/files/{F}?page={Z}", bearer=T)
    ok("Anhang lesen", st == 200, st)
    st, d = call("GET", "/api/v1/search?q=" + wort, bearer=T)
    ok("Suche zeigt die Zeile weiter nicht", st == 200 and Z not in [x["id"] for x in d["results"]], d)
    for wer in (TO,):
        st, d = call("GET", f"/api/v1/pages/{Z}", bearer=wer)
        ok("Schluessel mit anderen roots -> 404", st == 404, (st, d))

    def bild():
        return (q("SELECT title, body, props, icon, archived, deleted_at, parent_id, rev, props_rev FROM note WHERE id=?", (Z,)),
                q("SELECT count(*) FROM note_comment WHERE note_id=?", (Z,)), q("SELECT count(*) FROM note WHERE parent_id=?", (Z,)))
    vorher = bild()
    for name, fn in (
            ("Titel", lambda: v1(T, Z, title="neu")),
            ("Inhalt", lambda: v1(T, Z, [para("neu")])),
            ("append_markdown", lambda: v1(T, Z, append_markdown="mehr")),
            ("Block", lambda: call("POST", f"/api/v1/pages/{Z}/blocks", {"block_id": "p1", "markdown": "x", "mode": "insert_after"}, bearer=T)),
            ("Kaestchen", lambda: call("POST", f"/api/v1/pages/{Z}/checkbox", {"text": "eins", "checked": True}, bearer=T)),
            ("Zeile", lambda: call("PATCH", f"/api/v1/rows/{Z}", {"title": "neu"}, bearer=T)),
            ("Kommentar", lambda: call("POST", f"/api/v1/pages/{Z}/comments", {"text": "x"}, bearer=T)),
            ("Archivieren", lambda: arch(T, Z)),
            ("Loeschen", lambda: call("DELETE", f"/api/v1/pages/{Z}", bearer=T)),
            ("Unterseite", lambda: call("POST", "/api/v1/pages", {"title": "u", "parent_id": Z}, bearer=T))):
        st, d = fn()
        ok(f"nur lesend: {name} -> 404, nichts geaendert", st == 404 and bild() == vorher, (st, d))
    for name, args in (("update_page_title", {"id": Z, "title": "neu"}), ("append_to_page", {"id": Z, "markdown": "x"}),
                       ("replace_page_content", {"id": Z, "markdown": "x", "rev": q("SELECT rev FROM note WHERE id=?", (Z,))[0][0]}), ("set_checkbox", {"id": Z, "text": "eins", "checked": True}),
                       ("update_row", {"id": Z, "title": "neu"}), ("add_comment", {"page_id": Z, "text": "x"}),
                       ("archive_page", {"id": Z}), ("trash_page", {"id": Z})):
        err, m = tool(T, name, **args)
        ok(f"nur lesend: MCP {name} -> not_found, nichts geaendert", mcp_nein(err, m, "not_found") and bild() == vorher, m)
    TV = token("4269 zeilen vorlage", SCOPES, [VDB])
    st, d = call("GET", f"/api/v1/pages/{Z}", bearer=TV)
    st2, d2 = v1(TV, Z, title="neu")
    ok("Vorlagen-Datenbank selbst als root: Zeile lesbar, nicht aenderbar", (st, st2) == (200, 404) and bild() == vorher, (st, st2, d2))
    TZ = token("4269 zeilen selbst", SCOPES, [Z])
    st, d = v1(TZ, Z, title=wort + " neu")
    ok("genau diese Zeile als root: ausdruecklich freigegeben, aenderbar", st == 200 and bild()[0][0][0] == wort + " neu", (st, d))
    web_arch(Z)
    st, d = arch(T, Z, False)
    ok("archivierte Vorlagen-Zeile: Zurueckholen -> 404 (nur lesend)", st == 404 and stand(Z)[0], (st, d))
    st, d = call("GET", f"/api/v1/pages/{Z}", bearer=T)
    ok("... und archiviert auch nicht zu oeffnen", st == 404, (st, d))
    web_arch(Z, False)
    st, d = call("DELETE", f"/api/notes/{Z}", uid=UA)
    st, d = call("GET", f"/api/v1/pages/{Z}", bearer=T)
    ok("geloeschte Vorlagen-Zeile -> 404", st == 404, (st, d))


def part_gleichzeitig():
    R = page(f"Wurzel G {TAG}")
    T = token("4269 gleichzeitig", SCOPES, [R])
    PAR = page("Eltern", R)
    st, d = call("POST", "/api/v1/pages", {"title": "", "parent_id": PAR}, bearer=T)
    KIND = d["id"]
    NOTES.append((UA, KIND))
    auto = blocks_of(PAR)
    ok("Ausgang: Verweis auf die unbenannte Unterseite", st == 201 and f"/notes#{KIND}" in body_of(PAR), (st, d))
    F = aelter((7, 7, 7))
    wartet, r = waehrend_web_speichert(PAR, auto + [img(F, "neu1")], lambda: v1(T, KIND, title="Neuer Titel"))
    ok("Titel aendern, waehrend die Elternseite mit neuem Bild gespeichert wird -> 200",
       wartet and r and r[0] == 200 and F in body_of(PAR) and "Neuer Titel" in body_of(PAR), (wartet, r, body_of(PAR)))
    F2 = aelter((8, 8, 8))
    wartet, r = waehrend_web_speichert(PAR, blocks_of(PAR) + [img(F2, "neu2")],
                                       lambda: call("POST", "/api/v1/pages", {"title": "zwei", "parent_id": PAR}, bearer=T))
    ok("Unterseite anlegen unter denselben Umstaenden -> 201",
       wartet and r and r[0] == 201 and F2 in body_of(PAR) and f"/notes#{(r[1] or {}).get('id')}" in body_of(PAR), (wartet, r))
    if r and r[0] == 201:
        NOTES.append((UA, r[1]["id"]))
    F3 = aelter((6, 6, 6))
    wartet, r = waehrend_web_speichert(KIND, [img(F3, "neu3")], lambda: v1(T, KIND, title="Noch ein Titel"))
    ok("dieselbe Seite: Titel aendern -> 200, das Bild bleibt", wartet and r and r[0] == 200 and F3 in body_of(KIND), (wartet, r))


def wd(bid, kind, cfg):
    return {"id": bid, "type": "widget", "data": {"kind": kind, "cfg": cfg}}


def werte(tk, nid):
    """get_widgets -> [(block_id, kind, value)] in Seitenreihenfolge."""
    err, m = tool(tk, "get_widgets", page_id=nid)
    assert not err, m
    return [(x["block_id"], x["kind"], x.get("value") or {}) for x in json.loads(m[m.index("{"):m.rindex("}") + 1])["widgets"]]


def part_werte():
    R, O = page(f"Wurzel W {TAG}"), page(f"Aussen W {TAG}")
    DB, DIN = page("aussen", O, kind="database"), page("innen", R, kind="database")
    for i in range(7):
        page(f"a{i}", DB)
    for i in range(3):
        page(f"i{i}", DIN)
    voll = token("4283 voll", SCOPES + ["write:tasks"])
    aufgabe = "Aufgabe-" + secrets.token_hex(4)
    st, d = call("POST", "/api/v1/tasks", {"text": aufgabe, "due": time.strftime("%Y-%m-%d")}, bearer=voll)
    assert st == 201, (st, d)
    try:
        schmal = ["mcp", "read:pages", "write:pages", "read:db"]
        T, TS = token("4283 werte roots", schmal, [R]), token("4283 werte schmal", schmal)
        fest = {"src": "fixed", "value": 1, "max": 2}
        eigen = {"value": 1, "max": 2}

        def kurz(v):
            return {k: v.get(k) for k in ("value", "max")}
        K = page("Original W", R)
        sid = original(K, [wd(b, "progress", fest) for b in ("w1", "w2", "w3")], "o1")
        P = page("Seite W", R)
        st, d = web_save(P, [wd("w1", "metric", {"db": DB, "agg": "count"}), wd("w2", "upcoming", {"days": 7, "tasks": True, "cal": False}),
                             wd("w3", "metric", {"src": "tasks", "agg": "open"}), synced_block("c1", sid)])
        assert st == 200, (st, d)
        for wer, tk in (("roots", T), ("schmal", TS)):
            ws = werte(tk, P)
            # ohne roots, aber mit read:db bekommt der Schluessel die Datenbank-Kennzahl; die Aufgaben-Bereiche fehlen beiden
            erste = [ws[0][2].get("error"), ws[0][2].get("value")]
            ok(f"{wer}: Widgets der Seite nach den Rechten des Schluessels", erste == (["no_access", None] if wer == "roots" else [None, 7])
               and [v.get("error") for _b, _k, v in ws[1:3]] == ["no_access"] * 2 and aufgabe not in json.dumps(ws[:3]), ws)
            ok(f"{wer}: Widgets in eingesetzten Inhalten tragen ihren eigenen Wert", [(b, kurz(v)) for b, _k, v in ws[3:]]
               == [(b, eigen) for b in ("w1", "w2", "w3")] and aufgabe not in json.dumps(ws), ws)
        ws = werte(voll, P)
        ok("voller Schluessel: Widgets der Seite mit ihren Werten", ws[0][2].get("value") == 7 and aufgabe in json.dumps(ws[1][2])
           and (ws[2][2].get("value") or 0) >= 1, ws)
        ok("voller Schluessel: eingesetzte Widgets tragen ihren eigenen Wert", [kurz(v) for _b, _k, v in ws[3:]] == [eigen] * 3, ws)

        # umgekehrt: Quelle der Seite in den roots, die des eingesetzten Widgets ausserhalb
        K2 = page("Original W2", R)
        sid2 = original(K2, [wd("w5", "metric", {"db": DB, "agg": "count"})], "o5")
        P2 = page("Seite W2", R)
        web_save(P2, [wd("w5", "metric", {"db": DIN, "agg": "count"}), synced_block("c5", sid2)])
        ws = werte(T, P2)
        ok("roots: Wert nur beim Widget der Seite", len(ws) == 2 and ws[0][2].get("value") == 3 and ws[1][2].get("value") is None, ws)

        # berechtigte Schluessel bekommen ihre Werte weiter, auch in Spalten, Ausklappblock und eigenem Original
        P3 = page("Seite W3", R)
        st, d = web_save(P3, [
            {"id": "sp", "type": "columns", "data": {"cols": [{"blocks": [wd("m1", "metric", {"db": DIN, "agg": "count"})]},
                                                              {"blocks": [wd("q1", "quote", {"src": "fixed", "items": ["Satz"]})]}]}},
            toggle([wd("f1", "progress", fest)], "t1"),
            synced_block("s1", blocks=[wd("p1", "progress", {"src": "db", "db": DIN, "mode": "checked", "prop": "x"}),
                                       wd("m2", "metric", {"db": DIN, "agg": "count"})])])
        assert st == 200, (st, d)
        for wer, tk in (("roots", T), ("voll", voll)):
            v = {b: x for b, _k, x in werte(tk, P3)}
            web = call("GET", f"/api/notes/{P3}/widgets", uid=UA)[1]["widgets"]
            ok(f"{wer}: Werte wie im Web", v["m1"].get("value") == 3 and v["m2"].get("value") == 3 and v["f1"].get("value") == 1
               and v["q1"].get("text") == web["q1"]["text"] == "Satz" and v["p1"].get("max") == web["p1"]["max"], (v, web))
        # Zurueckschreiben: die Quelle eines Blocks kommt nur aus demselben Block, nicht aus eingesetztem Inhalt mit gleicher ID
        K3 = page("Original W4", R)
        sid3 = original(K3, [wd("w9", "metric", {"db": DB, "agg": "count"})], "o9")
        P4 = page("Seite W4", R)
        st, d = web_save(P4, [wd("w9", "metric", {"db": DIN, "agg": "count"}), synced_block("c9", sid3)])
        assert st == 200, (st, d)
        gelesen = call("GET", f"/api/v1/pages/{P4}", bearer=T)[1]["blocks"]
        vorher = blocks_of(P4)[0]["data"]["cfg"]
        gelesen[0]["data"]["cfg"]["db"] = None
        st, d = v1(T, P4, gelesen)
        jetzt = blocks_of(P4)[0]["data"]["cfg"]
        ok("roots: leere Quelle wird nicht aus eingesetztem Inhalt ergaenzt",
           st == 200 and jetzt.get("db") is None and dict(jetzt, db=DIN) == vorher, (st, d, vorher, jetzt))
        vorher = [b["data"].get("cfg") for b in blocks_of(P4)]
        st, d = v1(T, P4, call("GET", f"/api/v1/pages/{P4}", bearer=T)[1]["blocks"])
        ok("roots: gelesene Seite mit eingesetztem Inhalt unveraendert zurueckschreiben geht",
           st == 200 and [b["data"].get("cfg") for b in blocks_of(P4)] == vorher, (st, d, vorher))
        ws = werte(token("4283 aufgaben", schmal + ["read:tasks"]), P)
        ok("mit read:tasks ohne roots: Aufgaben-Kennzahl wie bisher", (ws[2][2].get("value") or 0) >= 1, ws)
    finally:
        q("DELETE FROM task WHERE text=?", (aufgabe,))


ALT = [tuple(r) for r in q("SELECT k, v FROM setting WHERE k='api'")]
try:
    auth.save_setting("api", {"rate": 3000, "rate_write": 1000, "max_tokens": 50})
    time.sleep(5.6)
    for part in (part_tief, part_werte, part_vorlagen, part_zurueck, part_zeilen, part_gleichzeitig):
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
    for tid in TOKENS:
        call("DELETE", f"/api/account/api-tokens/{tid}", uid=UA)
    for uid, nid in reversed(NOTES):
        call("DELETE", f"/api/notes/{nid}", uid=uid)
    for f in DATEIEN:                                            # hochgeladene Testdateien wieder entfernen
        q("DELETE FROM file WHERE id=?", (f,))
        if os.path.isfile(os.path.join(FILES_DIR, f)):
            os.remove(os.path.join(FILES_DIR, f))
print(f"\nAPI_ROOTS_RESTE {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
sys.exit(0 if res and all(res) else 1)
