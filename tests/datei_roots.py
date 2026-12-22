"""4220/4225: API-Schluessel mit roots und Dateibezuege (REST /api/v1 und MCP) gegen einen laufenden Test-Server.

Prueft: ein Schluessel mit roots setzt /files/<id> nur neu, wenn er die Datei selbst lesen darf (Bild, Anhang, Mermaid- und
Mathe-Vorschau, Text/Link, Symbol, Titel, Datei-Eigenschaft, Vorlage, synchronisierter Block) - sonst 400 wie bei einer
unbekannten Datei (kein Orakel). Unveraendert Vorhandenes, frisch Hochgeladenes, lesbare Dateien, Web-Sitzungen und
Schluessel ohne roots bleiben wie bisher. Nextcloud: kein neues Signieren/Freigeben durch Schluessel mit roots.
4225: mehr als fuenf Quellen im Widget "Anstehendes" werden abgelehnt statt still gekuerzt."""
import base64
import io
import json
import os
import secrets
import sys
import time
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
import fakedav                                   # noqa: E402
from saga.core import local_ref                  # noqa: E402

B = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080")
BASE = os.environ["BASE_URL"].rstrip("/")
HOST = urllib.parse.urlparse(BASE).netloc
STATE = os.environ["STATE_DIR"]
UA, UB = "hk-test-a", "hk-test-b"
TAG = secrets.token_hex(3)
NC_PORT = 18351
NC = fakedav.start(NC_PORT, True)
NCU = f"http://127.0.0.1:{NC_PORT}"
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
    bd = "----dateiroots"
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


def part_dateien():
    R = page(f"Wurzel {TAG}")
    K = page("Ziel", R)
    Q = page("Quelle in roots", R)
    O = page(f"Ausserhalb {TAG}")
    OUT = upload(UA, O, (200, 0, 0))
    web_save(O, [img(OUT)])
    INSIDE = upload(UA, Q, (0, 200, 0))
    web_save(Q, [img(INSIDE)])
    OLD = upload(UA, "", (0, 0, 200))                                     # an keiner Seite, aber alt
    q("UPDATE file SET created=? WHERE id=?", (time.time() - 3 * 86400, OLD))
    GONE = upload(UA, O, (5, 5, 5))                                       # nur noch in einer Version bzw. im Papierkorb
    T0 = page("Muell", O)
    web_save(T0, [img(GONE)])
    call("DELETE", f"/api/notes/{T0}", uid=UA)
    scopes = ["mcp", "read:pages", "write:pages", "read:files", "write:files", "read:db", "write:db"]
    T = token("4220 roots", scopes, [R])
    TF = token("4220 frei", scopes)
    ok("Ausgang: der Schluessel darf die Datei nicht lesen", tool(T, "get_image", file=OUT)[0] is True)

    # --- neu setzen ------------------------------------------------------------------------------------------------
    refused("REST Bild", K, OUT, lambda f: v1(T, K, [img(f)]))
    refused("REST Anhang", K, OUT, lambda f: v1(T, K, [img(f, typ="attaches")]))
    refused("REST Mermaid-Vorschau", K, OUT, lambda f: v1(T, K, [{"type": "code", "data": {
        "code": "graph TD; a-->b", "language": "mermaid", "render": {"png": f"/files/{f}", "h": "0" * 16, "w": 10, "hgt": 10}}}]))
    refused("REST Mathe-Vorschau", K, OUT, lambda f: v1(T, K, [{"type": "math", "data": {
        "tex": "a", "render": {"png": f"/files/{f}", "h": "0" * 16, "w": 10, "hgt": 10}}}]))
    refused("REST Text mit Datei-Adresse", K, OUT, lambda f: v1(T, K, [para(f"siehe /files/{f}")]))
    refused("REST fremde Adresse mit /files/", K, OUT, lambda f: v1(T, K, [para(f'<a href="https://example.org/files/{f}">x</a>')]))
    refused("REST Bild in Spalten", K, OUT, lambda f: v1(T, K, [{"type": "columns", "data": {"cols": [{"blocks": [img(f)]}, {"blocks": []}]}}]))
    ok("Ausgang: nach den Versuchen weiter nicht lesbar (am Leserecht hat sich nichts geaendert)",
       tool(T, "get_image", file=OUT)[0] is True and call("GET", f"/api/v1/files/{OUT}?page={K}", bearer=T)[0] == 404)
    refused("REST Symbol", K, OUT, lambda f: v1(T, K, icon=f"/files/{f}"))
    refused("REST Titel", K, OUT, lambda f: v1(T, K, title=f"/files/{f}"))
    refused("REST anlegen mit Symbol", None, OUT, lambda f: call("POST", "/api/v1/pages", {"title": "n", "parent_id": R, "icon": f"/files/{f}"}, bearer=T))
    st, d = call("POST", "/api/v1/pages", {"title": "neu mit Bild", "parent_id": R, "blocks": [img(OUT)]}, bearer=T)
    ok("REST anlegen mit Bild-Block -> 400, keine lebende Seite mit der Datei", nein(st, d) and not q(
        "SELECT 1 FROM note WHERE uid=? AND deleted_at IS NULL AND parent_id=? AND body LIKE ?", (UA, R, f"%{OUT}%")), (st, d))
    web_save(K, [para("Anfang", "p1")])
    err, txt = tool(T, "update_block", id=K, block_id="p1", mode="replace_block", markdown=f"/files/{OUT}")
    ok("MCP update_block Text mit Datei-Adresse -> isError, nichts gespeichert", mcp_nein(err, txt) and not stored(K, OUT), txt)
    for f in (f"/files/{OUT}", f"{BASE}/files/{OUT}", f"https://example.org/files/{OUT}"):
        tool(T, "append_to_page", id=K, markdown=f"[x]({f}) ![y]({f})")
        tool(T, "replace_page_content", id=K, markdown=f"[x]({f})", rev=q("SELECT rev FROM note WHERE id=?", (K,))[0][0])
        ok(f"MCP Markdown-Link/Bild {f[:14]}: fremde Datei nicht gespeichert", not stored(K, OUT), body_of(K))
    for f, was in ((OLD, "alte Datei an keiner Seite"), (GONE, "Datei nur im Papierkorb")):
        st, d = v1(T, K, [img(f)])
        ok(f"REST Bild: {was} -> 400", nein(st, d) and not stored(K, f), (st, d))

    # Datenbank: Datei-Eigenschaft (Zeile, Vorlage)
    D = page("Datenbank", R, kind="database")
    call("PATCH", f"/api/notes/{D}", {"schema": {"props": [{"id": "anh", "name": "Anhang", "type": "files", "max": 3}]}}, uid=UA)
    ROW = page("Zeile", D)
    refused("REST Datei-Eigenschaft", ROW, OUT, lambda f: call("PATCH", f"/api/v1/rows/{ROW}", {"properties": {"Anhang": [{"url": f"/files/{f}"}]}}, bearer=T))
    refused("REST neue Zeile mit Datei", None, OUT, lambda f: call("POST", f"/api/v1/databases/{D}/rows",
                                                                    {"title": "z", "properties": {"Anhang": [{"url": f"/files/{f}"}]}}, bearer=T))
    ok("neue Zeile mit fremder Datei: keine Zeile behalten", not q(
        "SELECT 1 FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND props LIKE ?", (UA, D, f"%{OUT}%")))
    err, txt = tool(T, "update_database_schema", id=D, add_templates=[{"name": "V", "markdown": f"[x](/files/{OUT})"}])
    # Markdown-Verweise auf nicht lesbare Dateien bleiben Alternativtext (mit Hinweis), wie auf jeder Seite
    ok("MCP Vorlage mit Datei-Link -> fremde Datei nicht gespeichert", not err and not q(
        "SELECT 1 FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND body LIKE ?", (UA, D, f"%{OUT}%")), txt)

    # synchronisierter Block: Durchschreiben ins Original
    ORIG = page("Original", R)
    web_save(ORIG, [{"type": "synced", "data": {"blocks": [para("innen", "i1")]}, "id": "s1"}])
    sid = blocks_of(ORIG)[0]["data"].get("sid")
    COPY = page("Kopie", R)
    web_save(COPY, [{"type": "synced", "data": {"sid": sid}, "id": "c1"}])
    st, d = call("GET", f"/api/v1/pages/{COPY}", bearer=T)
    cp = (d.get("blocks") or [{}])[0] if isinstance(d, dict) else {}
    def durch(f):
        cpd = json.loads(json.dumps(cp.get("data") or {}))
        cpd["blocks"] = [para("innen", "i1"), img(f, "i2")]
        cpd.setdefault("src", {})["rev"] = q("SELECT rev FROM note WHERE id=?", (ORIG,))[0][0]
        return v1(T, COPY, [{"id": "c1", "type": "synced", "data": cpd}])
    st, d = durch(OUT)
    ok("Kopie schreibt keine fremde Datei ins Original", nein(st, d) and OUT not in body_of(ORIG) and OUT not in body_of(COPY),
       (st, d, body_of(ORIG)))
    st, d = durch(INSIDE)
    ok("Kopie schreibt eine lesbare Datei weiter ins Original", st == 200 and INSIDE in body_of(ORIG), (st, d, body_of(ORIG)))

    # --- erlaubt bleibt ---------------------------------------------------------------------------------------------
    web_save(K, [img(OUT, "o1"), para("x", "p1")])                        # der Eigentuemer setzt die Datei selbst
    st, d = v1(T, K, [para("y", "p1"), {"id": "sp", "type": "columns", "data": {"cols": [{"blocks": [img(OUT, "o1")]}, {"blocks": []}]}}])
    ok("unveraendert Vorhandenes bleibt, auch verschoben", st == 200 and OUT in body_of(K), (st, d))
    OTHER = upload(UB, page("B", uid=UB), (9, 9, 9))
    web_save(K, [para(f"/files/{OTHER}", "t1")])                          # Text mit Datei eines anderen Kontos
    st, d = v1(T, K, [para(f"/files/{OTHER}", "t1"), para("mehr", "t2")])
    ok("vorhandene Text-Adresse (anderes Konto) sperrt das Speichern nicht", st == 200 and len(blocks_of(K)) == 2, (st, d))
    st, d = v1(T, K, [img(INSIDE)])
    ok("lesbare Datei von anderer Seite in den roots -> erlaubt", st == 200 and INSIDE in body_of(K), (st, d))
    err, txt = tool(T, "upload_image", filename="f.png", mime="image/png", data=base64.b64encode(png((1, 2, 3))).decode(), page_id=K)
    FRESH = json.loads(txt[txt.index("{"):txt.rindex("}") + 1]).get("file") if not err and "{" in txt else ""
    st, d = v1(T, K, [img(FRESH)])
    ok("frisch hochgeladene Datei (noch an keiner Seite) -> erlaubt", bool(FRESH) and st == 200 and FRESH in body_of(K), (txt, st, d))
    err, txt = tool(T, "append_to_page", id=K, markdown=f"![d](data:image/png;base64,{base64.b64encode(png((4, 5, 6))).decode()})")
    ok("data:-Bild im Markdown -> erlaubt", not err and len([b for b in blocks_of(K) if b["type"] == "image"]) == 2, txt)
    st, d = v1(TF, K, [img(OUT), img(OLD)])
    ok("Schluessel ohne roots: wie bisher", st == 200 and OUT in body_of(K) and OLD in body_of(K), (st, d))
    st, d = web_save(K, [img(OLD)])
    ok("Web-Sitzung: wie bisher", st == 200 and OLD in body_of(K), (st, d))

    # veroeffentlichte Seite
    old_pub = auth.settings(fresh=True).get("publish_enabled", True)
    setting("publish_enabled", True)
    named = q("SELECT 1 FROM public_name WHERE uid=?", (UA,))
    if not named:
        q("INSERT INTO public_name (uid, name, created) VALUES (?,?,0)", (UA, "dr-" + TAG))
    PUB = page("Oeffentlich", R)
    st, d = call("PUT", f"/api/notes/{PUB}/publish", {}, uid=UA)
    url = d.get("url", "") if isinstance(d, dict) else ""
    web_save(PUB, [img(INSIDE)])
    v1(T, PUB, [img(INSIDE), img(OUT)])
    st, html = call("GET", urllib.parse.urlparse(url).path or "/fehlt")
    ok("veroeffentlichte Seite in den roots zeigt die fremde Datei nicht",
       st == 200 and f"/f/{INSIDE}" in str(html) and f"/f/{OUT}" not in str(html), (st, url, d))
    call("DELETE", f"/api/notes/{PUB}/publish", uid=UA)
    auth.save_setting("publish_enabled", old_pub)
    if not named:
        q("DELETE FROM public_name WHERE uid=?", (UA,))


def zeigen(fid, ausser):
    """Lebende oder geloeschte Seiten (ausser den genannten), die die Datei abrufbar machten bzw. ihre Adresse tragen."""
    return [r[0] for r in q("SELECT id FROM note WHERE uid=? AND strpos(concat_ws(' ', title, body, props, icon, cover, schema), ?) > 0",
                            (UA, f"/files/{fid}")) if r[0] not in ausser]


def kinder(pid):
    return q("SELECT count(*) FROM note WHERE uid=? AND parent_id=?", (UA, pid))[0][0]


def part_schreibwege():
    """Die Datei-Regel auf weiteren Schreibwegen; eine Ablehnung hinterlaesst nichts."""
    R = page(f"SW Wurzel {TAG}")
    O = page(f"SW aussen {TAG}")
    OUT = upload(UA, O, (201, 0, 0))
    web_save(O, [img(OUT)])
    scopes = ["mcp", "read:pages", "write:pages", "read:files", "write:files", "read:db", "write:db", "memory"]
    T = token("4220 schreibwege", scopes, [R])
    titel = f"/files/\u200b{OUT}"                          # Sonderform eines Titels
    K = page("Eltern", R)

    def nichts(name, antwort):
        ok(f"{name}: abgelehnt, Adresse nirgends gespeichert, Datei nicht lesbar", not zeigen(OUT, {O})
           and tool(T, "get_image", file=OUT)[0] is True, (antwort, zeigen(OUT, {O}), body_of(K)))

    n, b = kinder(K), body_of(K)
    nichts("REST neue Unterseite, Titel in Sonderform", call("POST", "/api/v1/pages", {"title": titel, "parent_id": K}, bearer=T))
    nichts("MCP create_page Titel", tool(T, "create_page", title=titel, parent_id=K))
    nichts("MCP create_database Titel", tool(T, "create_database", title=titel, parent_id=K, embed_in_page=True))
    ok("... keine Restseite und kein Verweis in der Elternseite", kinder(K) == n and body_of(K) == b, (kinder(K), n, body_of(K)))
    st, d = call("POST", "/api/v1/pages", {"title": "", "parent_id": K}, bearer=T)
    nichts("MCP update_page_title (unbenannte Unterseite)", tool(T, "update_page_title", id=d.get("id"), title=titel))
    for name, req in (("Bild-Block", {"title": "leer?", "parent_id": K, "blocks": [img(OUT)]}),
                      ("Text", {"title": "leer?", "parent_id": K, "markdown": f"/files/{OUT}"}),
                      ("Titel", {"title": titel, "parent_id": K, "markdown": "harmlos"})):
        n, b = kinder(K), body_of(K)
        st, d = call("POST", "/api/v1/pages", req, bearer=T)
        ok(f"REST anlegen abgelehnt ({name}): keine Seite, auch nicht im Papierkorb, kein Verweis in der Elternseite",
           nein(st, d) and kinder(K) == n and body_of(K) == b and not zeigen(OUT, {O}), (st, d, kinder(K), n))
    D = page("SW DB", R, kind="database")
    n = kinder(D)
    st, d = call("POST", f"/api/v1/databases/{D}/rows", {"title": "z", "markdown": f"/files/{OUT}"}, bearer=T)
    ok("REST neue Zeile abgelehnt: keine Zeile, auch nicht im Papierkorb", nein(st, d) and kinder(D) == n, (st, d))
    n = kinder(K)
    err, txt = tool(T, "create_page", title="harmlos", parent_id=K, markdown="ohne Datei")
    ok("MCP create_page ohne Datei geht weiter (mit Verweis in der Elternseite)", not err and kinder(K) == n + 1
       and "harmlos" in body_of(K), (txt, body_of(K)))

    # Laufzeit: dieselbe neue ID viele Male kostet nicht viel mehr als derselbe Inhalt, wenn sie schon auf der Seite steht
    x = upload(UA, "", (1, 1, 1))
    zeit = []
    for zusatz in ("neu", "vorhanden"):
        t0 = time.time()
        st, d = v1(T, K, [para(f"/files/{x} " * 2000), para(zusatz)])
        zeit.append(time.time() - t0)
        ok(f"2000-mal dieselbe Datei-ID ({zusatz}) wird gespeichert", st == 200, (st, d))
    ok("2000-mal dieselbe neue Datei-ID: einmal geprueft (Vergleich im selben Lauf)", zeit[0] < 4 * zeit[1] + 1, zeit)

    # synchronisierter Block mit formatiertem Text
    old_share = auth.settings(fresh=True).get("share_enabled")
    setting("share_enabled", True)
    try:
        ORIG, COPY = page("SW Original", R), page("SW Kopie", R)
        call("PUT", f"/api/notes/{COPY}/shares", {"type": "user", "target": local_ref(UB), "role": "view"}, uid=UA)
        web_save(ORIG, [{"type": "synced", "data": {"blocks": [para("innen", "i1")]}, "id": "s1"}])
        sid = blocks_of(ORIG)[0]["data"].get("sid")
        web_save(COPY, [{"type": "synced", "data": {"sid": sid}, "id": "c1"}])
        data = call("GET", f"/api/v1/pages/{COPY}", bearer=T)[1]["blocks"][0]["data"]
        data["blocks"] = [para("innen", "i1"), para(f'/files/<span class="hk-mention" data-u="{local_ref(UB)}"></span>{OUT}', "i2")]
        nichts("Kopie -> Original, formatierter Text", v1(T, COPY, [{"id": "c1", "type": "synced", "data": data}]))
    finally:
        auth.save_setting("share_enabled", old_share)

    # Gedaechtnis ueber REST und MCP
    kv = q("SELECT k, v FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (UA,))
    q("DELETE FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (UA,))
    try:
        st, d = call("POST", "/api/account/memory/setup", {}, uid=UA)
        dbid = int(q("SELECT v FROM user_kv WHERE uid=? AND k='memory.db'", (UA,))[0][0])
        NOTES.append((UA, dbid))
        TM = token("4220 gedaechtnis", ["mcp", "memory", "read:pages"], [dbid])
        for name, fn in (("REST remember", lambda s: call("POST", "/api/v1/memory/remember", {"titel": "x", "inhalt": "y", "details": s},
                                                          bearer=TM)),
                         ("REST nap", lambda s: call("POST", "/api/v1/memory/nap", {"stimmung": "gut", "gedanke": "g", "details": s},
                                                     bearer=TM)),
                         ("MCP remember", lambda s: tool(TM, "remember", titel="x", inhalt="y", details=s)),
                         ("MCP nap", lambda s: tool(TM, "nap", stimmung="gut", gedanke="g", details=s))):
            n = kinder(dbid)
            r = fn(f"siehe /files/{OUT}")
            ok(f"{name} mit fremder Datei: nichts gespeichert, keine Restzeile", not zeigen(OUT, {O}) and kinder(dbid) == n, (r, n, kinder(dbid)))
            r = fn("siehe nichts")
            ok(f"{name} ohne Datei geht weiter", kinder(dbid) == n + 1, r)
    finally:
        q("DELETE FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (UA,))
        for k, v in kv:
            q("INSERT INTO user_kv (uid, k, v) VALUES (?,?,?)", (UA, k, v))


def dateien():
    d = os.path.join(STATE, "files")
    return {f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f))}


def ohne_zeile(vorher):
    """(neue Dateien auf der Platte, davon ohne file-Zeile)."""
    neu = dateien() - vorher
    da = {r[0] for r in q("SELECT id FROM file WHERE id = ANY(?)", (list(neu),))} if neu else set()
    return len(neu), len(neu - da)


def belegt():
    return q("SELECT COALESCE(SUM(size),0) FROM file WHERE uid=?", (UA,))[0][0]


def part_vorlagen():
    """4256: Eintrags-Vorlagen gehoeren zum Baum ihrer Datenbank; Dateien auf dem Vorlagenweg."""
    R = page(f"V Wurzel {TAG}")
    O = page(f"V aussen {TAG}")
    D = page("V DB", R, kind="database")
    call("PATCH", f"/api/notes/{D}", {"schema": {"props": [{"id": "txt", "name": "Text", "type": "text"}]}}, uid=UA)
    DX = page("V DB aussen", O, kind="database")
    OUT = upload(UA, O, (210, 0, 0))
    web_save(O, [img(OUT)])
    scopes = ["mcp", "read:pages", "write:pages", "read:files", "write:files", "read:db", "write:db"]
    T = token("4256 roots", scopes, [R])

    def vorlage(dbid, name, blocks, archiviert=False):
        v = page(name, dbid)
        call("PATCH", f"/api/notes/{v}", {"template": True}, uid=UA)
        web_save(v, blocks)
        if archiviert:
            call("POST", f"/api/notes/{v}/archive", {"archived": True}, uid=UA)
        return v

    def zeilen():
        return q("SELECT count(*) FROM note WHERE uid=? AND parent_id=? AND is_template=0", (UA, D))[0][0]

    for was, alt in (("altes", True), ("frisches", False)):
        f = upload(UA, D, (20 if alt else 30, 0, 0))
        if alt:
            q("UPDATE file SET created=? WHERE id=?", (time.time() - 5 * 86400, f))
        v = vorlage(D, f"Vorlage {was} {TAG}", [img(f)])
        for name, extra in (("", {}), (" + Markdown", {"markdown": "mehr"})):
            st, d = call("POST", f"/api/v1/databases/{D}/rows", dict({"title": "z", "template": v}, **extra), bearer=T)
            ok(f"REST Zeile aus Vorlage, {was} Bild{name}", st == 201 and f in body_of(d.get("id")), (st, d))
            err, txt = tool(T, "create_row", database_id=D, title="m", template=str(v), **extra)
            ok(f"MCP create_row aus Vorlage, {was} Bild{name}", not err, txt[:300])

    # Vorlage fuellen und aendern
    q_ = page("V Quelle", R)
    INSIDE = upload(UA, q_, (0, 210, 0))
    web_save(q_, [img(INSIDE)])
    name = "Gefuellt " + TAG
    err, txt = tool(T, "update_database_schema", id=D, add_templates=[{"name": name, "markdown": "Geruest"}])
    r = q("SELECT id, body FROM note WHERE uid=? AND parent_id=? AND title=? AND is_template=1 AND deleted_at IS NULL", (UA, D, name))
    ok("Vorlage anlegen und fuellen (MCP)", not err and r and "Geruest" in r[0][1], (txt[:300], r))
    v = r[0][0] if r else 0
    err, txt = tool(T, "update_database_schema", id=D, update_templates=[{"template": name, "markdown": f"![a](/files/{INSIDE})"}])
    ok("Vorlage aendern, lesbare Datei", not err and INSIDE in body_of(v), (txt[:300], body_of(v)))
    st, d = call("GET", f"/api/v1/pages/{v}", bearer=T)
    ok("Vorlage lesen (REST)", st == 200, (st, d))
    st, d = v1(T, v, [img(INSIDE), para("dazu")])
    ok("Vorlage aendern (REST)", st == 200 and "dazu" in body_of(v), (st, d))

    # Dateien von ausserhalb ueber den Vorlagenweg
    err, txt = tool(T, "update_database_schema", id=D, update_templates=[{"template": name, "markdown": f"![x](/files/{OUT})"}])
    ok("Vorlage aendern mit fremder Datei im Markdown -> nicht gespeichert", not err and OUT not in body_of(v), txt[:300])
    vorher = body_of(v)
    st, d = v1(T, v, [img(OUT)])
    ok("Vorlage PATCH mit fremder Datei -> abgelehnt", nein(st, d) and body_of(v) == vorher, (st, d))
    n = zeilen()
    st, d = call("POST", f"/api/v1/databases/{D}/rows", {"title": "z", "template": v, "markdown": f"/files/{OUT}"}, bearer=T)
    ok("Zeile aus Vorlage + fremde Datei im Markdown -> abgelehnt, keine Zeile", nein(st, d) and zeilen() == n, (st, d))
    ok("... weiter nicht lesbar", tool(T, "get_image", file=OUT)[0] is True and not zeigen(OUT, {O}))

    # ausserhalb bleibt ausserhalb
    VX = vorlage(DX, "Vorlage aussen " + TAG, [img(OUT)])
    VS = vorlage(R, "Vorlage ohne DB " + TAG, [para("x")])
    VA = vorlage(D, "Vorlage archiviert " + TAG, [para("x")], archiviert=True)
    for was, nid in (("ausserhalb der roots", VX), ("ohne Datenbank", VS), ("archiviert", VA)):
        st, d = call("GET", f"/api/v1/pages/{nid}", bearer=T)
        ok(f"Vorlage {was}: lesen -> 404", nein(st, d, 404, "not_found"), (st, d))
        st, d = v1(T, nid, [para("neu")])
        ok(f"Vorlage {was}: schreiben -> 404", nein(st, d, 404, "not_found"), (st, d))
    n = zeilen()
    st, d = call("POST", f"/api/v1/databases/{D}/rows", {"title": "z", "template": VX}, bearer=T)
    ok("Zeile aus Vorlage ausserhalb -> 404, keine Zeile", nein(st, d, 404, "not_found") and zeilen() == n, (st, d))
    n = kinder(v)
    st, d = call("POST", "/api/v1/pages", {"title": "u", "parent_id": v}, bearer=T)
    ok("Unter einer Vorlage nichts anlegen (wie bisher 404)", nein(st, d, 404, "not_found") and kinder(v) == n, (st, d))
    st, d = call("GET", "/api/v1/search?q=" + TAG, bearer=T)
    ids = {h["id"] for h in d.get("results", [])} if st == 200 else set()
    ok("Suche unveraendert: keine Vorlagen fuer den Schluessel mit roots", st == 200 and ids and v not in ids and R in ids, (st, sorted(ids)))

    # Dateien vor der gemeinsamen Transaktion: kein Rest ohne file-Zeile, Kontingent zaehlt
    bild = "data:image/png;base64," + base64.b64encode(png((11, 12, 13))).decode()
    for was, fn in (("Zeile aus Vorlage", lambda: call("POST", f"/api/v1/databases/{D}/rows",
                                                       {"title": "z", "template": v, "markdown": f"![d]({bild})", "icon": "<x>"}, bearer=T)),
                    ("Vorlage anlegen", lambda: tool(T, "update_database_schema", id=D,
                                                     add_templates=[{"name": "Bild " + TAG, "markdown": f"![d]({bild})", "icon": "<x>"}]))):
        vor, n, size = dateien(), zeilen(), belegt()
        r = fn()
        neu, waisen = ohne_zeile(vor)
        abgelehnt = mcp_nein(*r) if isinstance(r[0], bool) else nein(*r)
        ok(f"{was}: data:-Bild, dann kaputtes Symbol -> abgelehnt, keine Datei ohne file-Zeile, Kontingent zaehlt",
           abgelehnt and neu == 1 and waisen == 0 and belegt() > size and zeilen() == n, (r, neu, waisen))
    from saga.files import store_upload
    vor = dateien()
    try:
        with db.gemeinsam():
            store_upload(UA, "x.png", png((1, 1, 1)), "image/png")
        laut = False
    except RuntimeError:
        laut = True
    ok("store_upload in db.gemeinsam() scheitert laut, keine Datei", laut and dateien() == vor)

    # Bild umziehen: erst auf B setzen, dann auf A entfernen
    a, b = page("V A", R), page("V B", R)
    m = upload(UA, a, (0, 0, 210))
    q("UPDATE file SET created=? WHERE id=?", (time.time() - 5 * 86400, m))
    web_save(a, [img(m)])
    st1, _ = v1(T, b, [img(m)])
    st2, _ = v1(T, a, [para("weg")])
    ok("Bild umziehen (erst setzen, dann entfernen)", st1 == 200 and st2 == 200 and m in body_of(b), (st1, st2))


def part_geteilt():
    """Datenbank eines anderen Kontos mit Rolle "edit": Zeilen aus Vorlagen behalten die Dateien der Vorlage."""
    old_share = auth.settings(fresh=True).get("share_enabled")
    setting("share_enabled", True)
    try:
        W = page(f"G Wurzel {TAG}", uid=UB)
        DB = page("G DB", W, uid=UB, kind="database")
        call("PATCH", f"/api/notes/{DB}", {"schema": {"props": [{"id": "anh", "name": "Anhang", "type": "files", "max": 3}]}}, uid=UB)
        EIGEN = page(f"G eigen {TAG}")
        scopes = ["mcp", "read:pages", "write:pages", "read:files", "write:files", "read:db", "write:db"]

        def vorlage(art):
            v = page(f"G {art} {secrets.token_hex(2)}", DB, uid=UB)
            call("PATCH", f"/api/notes/{v}", {"template": True}, uid=UB)
            f = upload(UB, None, (9, 99, len(NOTES) % 250))
            if art != "frisches Bild":
                q("UPDATE file SET created=? WHERE id=?", (time.time() - 5 * 86400, f))
            if art == "Titelbild":
                r = call("PATCH", f"/api/notes/{v}", {"cover": f"/files/{f}"}, uid=UB)
            elif art == "Datei-Eigenschaft":
                r = call("PATCH", f"/api/notes/{v}", {"props": {"anh": [{"url": f"/files/{f}", "name": "b.png"}]}}, uid=UB)
            else:
                r = web_save(v, [img(f)], uid=UB)
            assert r[0] == 200, r
            return v, f

        def traegt(nid, f):
            r = q("SELECT uid, concat_ws(' ', body, props, cover) FROM note WHERE id=?", (nid,))
            return bool(r) and r[0][0] == UB and f"/files/{f}" in r[0][1]

        def zeilen():
            return q("SELECT count(*) FROM note WHERE uid=? AND parent_id=? AND is_template=0", (UB, DB))[0][0]

        for teil, ziel in (("Datenbank", DB), ("Elternseite", W)):
            call("PUT", f"/api/notes/{ziel}/shares", {"type": "user", "target": local_ref(UA), "role": "edit"}, uid=UB)
            T = token("4220 geteilt " + teil, scopes, [ziel])
            for art in ("altes Bild", "frisches Bild", "Titelbild", "Datei-Eigenschaft"):
                v, f = vorlage(art)
                ok(f"{teil}, {art}: Vorlage selbst bleibt fuer den Schluessel unsichtbar",
                   nein(*call("GET", f"/api/v1/pages/{v}", bearer=T), 404, "not_found") and tool(T, "get_image", file=f)[0] is True)
                st, d = call("POST", f"/api/v1/databases/{DB}/rows", {"title": "z", "template": v}, bearer=T)
                ok(f"{teil}, {art}: REST Zeile aus Vorlage mit Datei", st == 201 and traegt(d.get("id"), f), (st, d))
                nid = d.get("id") if st == 201 else 0
                st, d = call("PATCH", f"/api/v1/pages/{nid}", {"title": "weiter", "append_markdown": "mehr"}, bearer=T)
                ok(f"{teil}, {art}: Zeile danach bearbeiten", st == 200 and traegt(nid, f), (st, d))
                n = zeilen()
                err, txt = tool(T, "create_row", database_id=DB, title="m", template=str(v), markdown="dazu")
                ok(f"{teil}, {art}: MCP create_row aus Vorlage mit Datei", not err and zeilen() == n + 1, txt[:200])
            call("DELETE", f"/api/notes/{ziel}/shares", {"type": "user", "target": local_ref(UA)}, uid=UB)

        v, f = vorlage("altes Bild")
        call("PUT", f"/api/notes/{DB}/shares", {"type": "user", "target": local_ref(UA), "role": "edit"}, uid=UB)
        T = token("4220 geteilt eng", scopes, [DB, EIGEN])
        for was, anfrage in (("auf eigene Seite", lambda: v1(T, EIGEN, [img(f)])),
                             ("als Zeile ohne Vorlage", lambda: call("POST", f"/api/v1/databases/{DB}/rows",
                                                                     {"title": "z", "markdown": f"/files/{f}"}, bearer=T))):
            n = zeilen()
            r = anfrage()
            ok(f"Datei nur aus der Vorlage {was} -> abgelehnt", nein(*r) and zeilen() == n and f not in body_of(EIGEN), r)
        TA = token("4220 geteilt aussen", scopes, [EIGEN])
        n = zeilen()
        r = call("POST", f"/api/v1/databases/{DB}/rows", {"title": "z", "template": v}, bearer=TA)
        ok("Datenbank ausserhalb der roots -> 404, keine Zeile", nein(*r, 404, "not_found") and zeilen() == n, r)
        call("PUT", f"/api/notes/{DB}/shares", {"type": "user", "target": local_ref(UA), "role": "view"}, uid=UB)
        r = call("POST", f"/api/v1/databases/{DB}/rows", {"title": "z", "template": v}, bearer=T)
        ok("Rolle 'ansehen' -> 403, keine Zeile", nein(*r, 403, "forbidden") and zeilen() == n, r)
        call("DELETE", f"/api/notes/{DB}/shares", {"type": "user", "target": local_ref(UA)}, uid=UB)

        # Vorlage mit Verweis auf eine geloeschte Datei (eigene Datenbank): die Zeile entsteht wie bisher
        D2 = page("G eigene DB", EIGEN, kind="database")
        v = page("G tot", D2)
        call("PATCH", f"/api/notes/{v}", {"template": True}, uid=UA)
        web_save(v, [para(f"/files/{NONE}")])
        r = call("POST", f"/api/v1/databases/{D2}/rows", {"title": "z", "template": v}, bearer=token("4220 tot", scopes, [D2]))
        ok("Vorlage mit Verweis auf eine geloeschte Datei: Zeile entsteht", r[0] == 201, r)
    finally:
        auth.save_setting("share_enabled", old_share)


def put_nc(path, data):
    req = urllib.request.Request(NCU + "/_put?" + urllib.parse.urlencode({"f": path}), data=data, method="POST")
    return str(json.loads(urllib.request.urlopen(req, timeout=10).read())["fileid"])


def setting(k, v):
    auth.save_setting(k, v)
    time.sleep(5.5)


def ncb(fid, bid, **kw):
    d = dict({"inst": NCU, "fileid": str(fid), "kind": "file", "name": "d.txt", "mime": "", "size": 1, "mtime": 1,
              "public": False, "fed": False}, **kw)
    return {"id": bid, "type": "nextcloud", "data": d}


def ncdata(nid):
    out = []

    def walk(bs):
        for b in bs:
            d = b.get("data") or {}
            if b.get("type") == "nextcloud":
                out.append(d)
            walk(d.get("blocks") or [])
            for c in d.get("cols") or []:
                walk(c.get("blocks") or [])
    walk(blocks_of(nid))
    return out


def part_nextcloud():
    old_hosts = auth.settings(fresh=True).get("allowed_hosts") or ""
    setting("allowed_hosts", old_hosts + f", 127.0.0.1:{NC_PORT}")
    setting("nc_files", True)
    try:
        call("POST", "/api/settings/nextcloud", {"url": NCU}, uid=UA)
        urllib.request.urlopen(NCU + "/_grant", timeout=10).read()
        connected = False
        for _ in range(30):
            time.sleep(0.5)
            connected = (call("GET", "/api/settings/nextcloud", uid=UA)[1] or {}).get("connected")
            if connected:
                break
        ok("Nextcloud verbunden", connected)
        f1, f2 = put_nc("eins.txt", b"eins"), put_nc("geheim.txt", b"geheim")
        R = page(f"NC Wurzel {TAG}")
        K, K2 = page("NC Ziel", R), page("NC zwei", R)
        scopes = ["mcp", "read:pages", "write:pages"]
        T = token("4220 nc roots", scopes, [R])
        TF = token("4220 nc frei", scopes)
        st, d = v1(T, K, [ncb(f2, "n1", public=True)])
        ok("Schluessel mit roots: neuer Nextcloud-Block wird nicht signiert", nein(st, d, 403, "forbidden") and not ncdata(K), (st, d))
        st2, d2 = v1(T, K, [ncb("999999", "n1", public=True)])
        ok("... erfundene Datei-ID: gleiche Antwort", (st2, d2) == (st, d), (st, d, st2, d2))
        st, d = v1(T, K, [ncb(f2, "n1", inst="http://example.org", public=True)])
        ok("... andere Instanz: gleiche Antwort", nein(st, d, 403, "forbidden"), (st, d))
        st, d = call("POST", "/api/v1/pages", {"title": "n", "parent_id": R, "blocks": [ncb(f2, "n1")]}, bearer=T)
        ok("... auch nicht beim Anlegen", nein(st, d, 403, "forbidden") and not q(
            "SELECT 1 FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND body LIKE ?", (UA, R, "%nextcloud%")), (st, d))
        st, d = web_save(K, [ncb(f1, "n1"), para("x", "p1")])
        ok("Eigentuemer fuegt im Web ein (nicht oeffentlich)", st == 200 and len(ncdata(K)) == 1, (st, d))
        sig = ncdata(K)[0]
        st, d = v1(T, K, [para("x", "p1"), {"id": "sp", "type": "columns", "data": {"cols": [
            {"blocks": [{"id": "n1", "type": "nextcloud", "data": sig}]}, {"blocks": []}]}}])
        ok("bestehender Block bleibt beim Verschieben", st == 200 and ncdata(K) == [sig], (st, d))
        st, d = v1(T, K, [{"id": "n1", "type": "nextcloud", "data": dict(sig, public=True)}])
        ok("Schalter 'oeffentlich' oeffnet der Schluessel nicht", nein(st, d, 403, "forbidden") and ncdata(K)[0]["public"] is False, (st, d))
        st, d = v1(T, K2, [{"id": "n1", "type": "nextcloud", "data": sig}])
        ok("Kopie auf eine andere Seite wird nicht neu signiert", nein(st, d, 403, "forbidden") and not ncdata(K2), (st, d))
        web_save(K, [ncb(f1, "n1", public=True, author=UA)])
        pub = ncdata(K)[0]
        st, d = v1(T, K, [{"id": "n1", "type": "nextcloud", "data": dict(pub, public=False)}])
        ok("Schalter schliessen bleibt erlaubt", st == 200 and ncdata(K)[0]["public"] is False, (st, d))
        closed = ncdata(K)[0]
        v1(T, K, [para("weg", "p1")])
        st, d = v1(T, K, [{"id": "n1", "type": "nextcloud", "data": pub}])
        ok("frueher oeffentlich signierter Block wieder eingefuegt: nicht oeffentlich",
           not any(x.get("public") for x in ncdata(K)), (st, d, ncdata(K), closed))
        st, d = v1(TF, K2, [ncb(f1, "n2", public=True)])
        ok("Schluessel ohne roots: wie bisher", st == 200 and ncdata(K2) and ncdata(K2)[0]["public"] is True, (st, d))
    finally:
        call("DELETE", "/api/settings/nextcloud", uid=UA)
        setting("allowed_hosts", old_hosts)


def part_widget():
    R = page(f"Widget Wurzel {TAG}")
    O = page(f"Widget aussen {TAG}")
    dbs = []
    for i in range(6):
        d = page(f"db{i}", O if i == 4 else R, kind="database")
        call("PATCH", f"/api/notes/{d}", {"schema": {"props": [{"id": "dat", "name": "Datum", "type": "date"}]}}, uid=UA)
        dbs.append(d)
    W = page("Widgets", R)
    wid = {"id": "w1", "type": "widget", "data": {"kind": "upcoming", "cfg": {"dbs": [{"db": d, "date": "dat"} for d in dbs[:5]]}}}
    web_save(W, [wid])
    scopes = ["mcp", "read:pages", "write:pages", "read:db"]
    T = token("4225 roots", scopes, [R])
    TF = token("4225 frei", scopes)

    def srcs():
        return [x["db"] for x in blocks_of(W)[0]["data"]["cfg"]["dbs"]]
    st, pg = call("GET", f"/api/v1/pages/{W}", bearer=T)
    six = json.loads(json.dumps(pg["blocks"]))
    six[0]["data"]["cfg"]["dbs"].insert(0, {"db": dbs[5], "date": "dat"})
    st, d = v1(T, W, six)
    ok("REST: sechste Quelle -> 400, Quellen unveraendert", nein(st, d) and srcs() == dbs[:5], (st, d, srcs()))
    st, d = v1(TF, W, [dict(wid, data={"kind": "upcoming", "cfg": {"dbs": [{"db": x, "date": "dat"} for x in dbs]}})])
    ok("REST ohne roots: sechs Quellen -> 400 statt still gekuerzt", nein(st, d) and srcs() == dbs[:5], (st, d))
    st, d = call("POST", "/api/v1/pages", {"title": "n", "parent_id": R, "blocks": [
        {"type": "widget", "data": {"kind": "upcoming", "cfg": {"dbs": [{"db": dbs[0], "date": "dat"}] * 6}}}]}, bearer=TF)
    ok("REST anlegen: sechs Quellen -> 400", nein(st, d), (st, d))
    # MCP: Schluessel mit allen Bereichen, die "Anstehendes" braucht - die Ablehnung muss von der Hoechstzahl kommen
    alles = ["mcp", "read:pages", "write:pages", "read:db", "read:tasks", "read:calendar"]
    inn = page("db6", R, kind="database")
    call("PATCH", f"/api/notes/{inn}", {"schema": {"props": [{"id": "dat", "name": "Datum", "type": "date"}]}}, uid=UA)
    sicht = [d for i, d in enumerate(dbs) if i != 4]                     # fuenf sichtbare, mit inn sechs
    W2 = page("Widgets sichtbar", R)
    web_save(W2, [dict(wid, data={"kind": "upcoming", "cfg": {"dbs": [{"db": d, "date": "dat"} for d in sicht]}})])

    def quellen(nid):
        return [[x["db"] for x in b["data"]["cfg"]["dbs"]] for b in blocks_of(nid)]
    sechs = {"dbs": [{"db": x, "date": "dat"} for x in [inn] + sicht]}
    for name, tk, mit_add in (("ohne roots", token("4225 mcp frei", alles), True), ("mit roots", token("4225 mcp", alles, [R]), False)):
        err, txt = tool(tk, "update_widget", page_id=W2, block_id="w1", cfg=sechs)
        ok(f"MCP update_widget {name}: sechs Quellen -> Fehler zur Hoechstzahl", mcp_nein(err, txt) and ("per widget" in txt or "je Widget" in txt)
           and quellen(W2) == [sicht], (txt, quellen(W2)))
        if mit_add:
            err, txt = tool(tk, "add_widget", page_id=W2, kind="upcoming", cfg=sechs)
            ok(f"MCP add_widget {name}: sechs Quellen -> Fehler zur Hoechstzahl", mcp_nein(err, txt) and ("per widget" in txt or "je Widget" in txt)
               and quellen(W2) == [sicht], (txt, quellen(W2)))
        err, txt = tool(tk, "update_widget", page_id=W2, block_id="w1", title="Neu " + name)
        ok(f"MCP update_widget {name}: ohne neue Quellen geht weiter", not err and quellen(W2) == [sicht], txt)
    st, d = v1(TF, W, [dict(wid, data={"kind": "upcoming", "cfg": {"dbs": [{"db": x, "date": "dat"} for x in dbs[:2]]}})])
    ok("REST: zwei Quellen wie bisher", st == 200 and srcs() == dbs[:2], (st, d))


EINST = ("api", "publish_enabled", "share_enabled", "nc_files", "allowed_hosts")          # am Ende wie vorher
ALT = [tuple(r) for r in q("SELECT k, v FROM setting WHERE k IN (?,?,?,?,?)", EINST)]
try:
    setting("api", {"rate": 3000, "rate_write": 1000, "max_tokens": 50})        # viele Schreibaufrufe in dieser Reihe
    for part in (part_dateien, part_schreibwege, part_vorlagen, part_geteilt, part_nextcloud, part_widget):
        try:
            part()
        except Exception as ex:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            ok(f"{part.__name__} ohne Ausnahme", False, ex)
finally:
    q("DELETE FROM setting WHERE k IN (?,?,?,?,?)", EINST)
    for k, v in ALT:
        q("INSERT INTO setting (k, v) VALUES (?,?)", (k, v))
    for tid in TOKENS:
        call("DELETE", f"/api/account/api-tokens/{tid}", uid=UA)
    for uid, nid in reversed(NOTES):
        call("DELETE", f"/api/notes/{nid}", uid=uid)
print(f"\nDATEI_ROOTS {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
sys.exit(0 if res and all(res) else 1)
