"""2.5 P6-6: Synchronisierte Bloecke (saga/synced.py, synced_block, synced_ref). Konten mit Markern ('sy-<16 hex>').
Geprueft:
1. Original anlegen (sid vom Server bzw. vom Client), Kopie auf Seite B: gespeichert nur {sid}, gelesen mit Inhalt und src
   (note, block, role, rev, refs); Original mit src.original + refs; synced_ref/synced_block gepflegt.
2. Rechte/Marker-Leck: Kopie auf einer Seite, die jemand ohne Zugriff auf A sieht -> Platzhalter src.noaccess, weder Titel
   noch Inhalt noch Seiten-ID von A (Marker-Technik, auch Export/Markdown, Kommentar-/Versions-Endpunkte nicht noetig);
   neue Kopie ohne Lesezugriff auf A -> faellt weg; nur Lesen auf A -> role view, Durchschreiben ignoriert ("denied").
3. Durchschreiben: Bearbeiten in B mit sync1 -> Original in A geaendert (rev+1, Version, Live), Antwort synced {sid: ok};
   gleichzeitige Aenderung in A und B an derselben Stelle -> Konfliktblock im Original (Merge Stufe 1), verschiedene
   Bloecke -> beide Aenderungen; Client ohne sync1 (alte App) -> Inhalt ignoriert, Block bleibt.
4. Original geloescht -> Kopien zeigen den letzten Inhalt mit src.gone (nur lesend); Original verschoben (blocks/move) ->
   synced_block.note_id nachgefuehrt, Kopien zeigen weiter den Inhalt; Papierkorb + endgueltig loeschen.
5. Veroeffentlichen: Kopie mit Original desselben Kontos -> Inhalt; Original eines anderen (nicht veroeffentlicht) -> leer.
6. Suche zaehlt den Inhalt nur fuer A; Markdown-Export von B mit Inhalt (Rechte des Exports).
Wegwerf-Konten sy-*, raeumt auf. Umgebung wie die anderen Tests (HK_TEST_BASE, BASE_URL, SESSION_SECRET)."""
import base64
import http.client
import json
import os
import secrets
import sys
import time
import urllib.parse
from itsdangerous import TimestampSigner

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import auth  # noqa: E402
from db import connect  # noqa: E402

B_ = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
res, SEEN = [], []
MK = lambda: "sy-" + secrets.token_hex(8)        # noqa: E731
A, B, C = MK(), MK(), MK()                        # Anna (Eigentuemerin), Bert (Bearbeiten auf A und eigene Seite), Cora (nur Seite B)
NAMES = {A: "Anna Sechs", B: "Bert Sechs", C: "Cora Sechs"}
SECRET_TITLE = "Geheimplan-" + secrets.token_hex(4)
SECRET_TEXT = "Tresorcode-" + secrets.token_hex(4)
SYNC = {"X-Saga-Caps": "inline2,cols6,merge1,sync1"}
OLD = {"X-Saga-Caps": "inline2,cols6"}


def ok(n, c, detail=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, flush=True)
    if not c and detail is not None:
        print("     ", str(detail)[:1500], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5, "sec_at": int(time.time())}).encode())).decode()


def req(m, p, u=A, body=None, hdr=None, raw=False):
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=60)
    h = {"Host": HOST, "Accept-Language": "de"}
    if u:
        h.update({"X-Saga": "1", "Cookie": "saga=" + ck(u)})
    h.update(hdr or {})
    data = None
    if body is not None:
        data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    out = r.read()
    SEEN.append((u, f"{m} {p}", out.decode("utf-8", "replace")))
    if raw:
        return r.status, out.decode("utf-8", "replace")
    try:
        return r.status, json.loads(out) if out[:1] in (b"[", b"{") else out
    except ValueError:
        return r.status, out


def handle(u):
    from saga.core import local_ref
    return local_ref(u)


def P(i, text):
    return {"id": i, "type": "paragraph", "data": {"text": text}}


def page(u, title, blocks):
    s, d = req("POST", "/api/notes", u, {"title": title})
    nid = d["id"]
    s, d = save(nid, blocks, u)
    assert s == 200, (s, d)
    return nid


def save(nid, blocks, u=A, rev=None, hdr=None, merge=False):
    b = {"body": json.dumps({"blocks": blocks}), "format": "blocks"}
    if rev is not None:
        b["rev"] = rev
    if merge:
        b["merge"] = 1
    return req("PATCH", f"/api/notes/{nid}", u, b, hdr=hdr)


def get(nid, u=A):
    s, d = req("GET", f"/api/notes/{nid}", u)
    return d if s == 200 else {}


def blocks(d):
    return json.loads(d.get("body") or '{"blocks": []}')["blocks"]


def stored(nid):
    with connect() as c:
        r = c.execute("SELECT body FROM note WHERE id=?", (nid,)).fetchone()
    return json.loads(r[0])["blocks"] if r else []


def synced_of(bl, sid=None):
    for b in bl:
        if b.get("type") == "synced" and (sid is None or b["data"].get("sid") == sid):
            return b
    return None


def run():
    # --- 1. Original und Kopie ------------------------------------------------------------------------------------------
    na = page(A, SECRET_TITLE, [P("a0", "Vorne"), {"id": "s1", "type": "synced", "data": {"blocks": [P("i1", SECRET_TEXT), P("i2", "Zweiter")]}}])
    orig = synced_of(stored(na))
    sid = (orig or {}).get("data", {}).get("sid", "")
    ok("Original: sid vom Server vergeben (16 Zeichen)", len(sid) == 16 and orig["data"]["blocks"][0]["data"]["text"] == SECRET_TEXT, orig)
    with connect() as c:
        r = c.execute("SELECT owner, note_id, block_id, rev FROM synced_block WHERE sid=?", (sid,)).fetchone()
    ok("synced_block: Eigentuemerin, Seite, Block", r and r[0] == A and r[1] == na and r[2] == "s1", r)
    nb = page(A, "Anna B", [P("b0", "Kopie folgt"), {"id": "k1", "type": "synced", "data": {"sid": sid, "blocks": [P("zz", "egal")]}}])
    st = synced_of(stored(nb))
    ok("Kopie gespeichert nur mit sid (kein Inhalt im body)", st and st["data"] == {"sid": sid}, st)
    d = get(nb)
    k = synced_of(blocks(d))
    ok("Kopie gelesen: Inhalt des Originals + src", k and k["data"]["blocks"][0]["data"]["text"] == SECRET_TEXT
       and k["data"]["src"].get("note") == na and k["data"]["src"].get("block") == "s1" and k["data"]["src"].get("role") == "owner"
       and k["data"]["src"].get("refs") == 1, k)
    o = synced_of(blocks(get(na)))
    ok("Original gelesen: src.original, refs 1", o and o["data"]["src"] == {"original": True, "refs": 1}, o)
    with connect() as c:
        rr = c.execute("SELECT note_id FROM synced_ref WHERE sid=?", (sid,)).fetchall()
    ok("synced_ref: Seite B", [x[0] for x in rr] == [nb], rr)
    time.sleep(3)
    s, d = req("POST", "/api/notes/search", A, {"q": SECRET_TEXT})
    items = d if isinstance(d, list) else (d.get("results") or d.get("notes") or [])
    hits = [x.get("id") for x in items if isinstance(x, dict)]
    ok("Suche: Inhalt nur fuer A (kein Doppeltreffer in B)", na in hits and nb not in hits, d)

    # --- 2. Rechte, Marker ---------------------------------------------------------------------------------------------
    nc = page(A, "Fuer Cora", [{"id": "k2", "type": "synced", "data": {"sid": sid}}, P("c1", "Sichtbar")])
    req("PUT", f"/api/notes/{nc}/shares", A, {"type": "user", "target": handle(C), "role": "edit"})
    d = get(nc, C)
    k = synced_of(blocks(d))
    raw = json.dumps(d, ensure_ascii=False)
    ok("Cora ohne Zugriff auf A: Platzhalter noaccess", k and k["data"] == {"sid": sid, "src": {"noaccess": True}}, k)
    ok("Marker: weder Titel noch Inhalt noch Seiten-ID von A", SECRET_TITLE not in raw and SECRET_TEXT not in raw and f'"note": {na}' not in raw, raw[:500])
    s, md = req("GET", f"/api/notes/{nc}/export", C, raw=True)
    ok("Marker: Markdown-Export fuer Cora ohne Inhalt", s == 200 and SECRET_TEXT not in md and SECRET_TITLE not in md, md[:300])
    # Cora speichert Seite C zurueck, mit Fantasie-Inhalt im Platzhalter -> ignoriert, Original unveraendert
    bl = blocks(d)
    synced_of(bl)["data"]["blocks"] = [P("i1", "von Cora")]
    s, d2 = save(nc, bl, C, rev=d["rev"], hdr=SYNC)
    ok(f"Cora speichert (Platzhalter mit Inhalt) ({s})", s == 200 and (d2.get("synced") or {}).get(sid) == "denied", d2)
    ok("Original unveraendert", synced_of(stored(na))["data"]["blocks"][0]["data"]["text"] == SECRET_TEXT)
    ok("Kopie in C weiter nur sid", synced_of(stored(nc))["data"] == {"sid": sid})
    # Cora legt auf eigener Seite eine neue Kopie an -> faellt weg (kein Lesezugriff auf A)
    ncc = page(C, "Coras", [P("x", "x"), {"id": "k9", "type": "synced", "data": {"sid": sid}}])
    ok("Neue Kopie ohne Lesezugriff auf A: faellt weg", synced_of(stored(ncc)) is None, stored(ncc))
    # Nur Lesen auf A -> role view, Durchschreiben verweigert
    req("PUT", f"/api/notes/{na}/shares", A, {"type": "user", "target": handle(C), "role": "view"})
    d = get(nc, C)
    k = synced_of(blocks(d))
    ok("Cora mit Lesen auf A: Inhalt, role view", k and k["data"]["src"].get("role") == "view" and k["data"]["blocks"][0]["data"]["text"] == SECRET_TEXT, k)
    bl = blocks(d)
    synced_of(bl)["data"]["blocks"][0]["data"]["text"] = "Cora aendert"
    s, d2 = save(nc, bl, C, rev=d["rev"], hdr=SYNC)
    ok(f"Lesen auf A: Durchschreiben verweigert ({s})", s == 200 and (d2.get("synced") or {}).get(sid) == "denied"
       and synced_of(stored(na))["data"]["blocks"][0]["data"]["text"] == SECRET_TEXT, d2)
    req("DELETE", f"/api/notes/{na}/shares", A, {"type": "user", "target": handle(C)})

    # --- 3. Durchschreiben ---------------------------------------------------------------------------------------------
    req("PUT", f"/api/notes/{na}/shares", A, {"type": "user", "target": handle(B), "role": "edit"})
    nbb = page(B, "Berts Seite", [P("q", "Bert"), {"id": "kb", "type": "synced", "data": {"sid": sid}}])
    d = get(nbb, B)
    k = synced_of(blocks(d))
    ok("Bert (Bearbeiten auf A): Kopie mit role edit", k and k["data"]["src"].get("role") == "edit", k)
    rev_a = get(na)["rev"]
    bl = blocks(d)
    synced_of(bl)["data"]["blocks"][1]["data"]["text"] = "Zweiter von Bert"
    s, d2 = save(nbb, bl, B, rev=d["rev"], hdr=SYNC)
    ok(f"Durchschreiben -> ok ({s})", s == 200 and (d2.get("synced") or {}).get(sid) == "ok", d2)
    o = synced_of(stored(na))
    ok("Original in A geaendert", o["data"]["blocks"][1]["data"]["text"] == "Zweiter von Bert", o)
    da = get(na)
    ok("A: rev+1, updated_by Bert", da["rev"] == rev_a + 1 and (da.get("updated_by") or {}).get("name") == "Bert Sechs", (da["rev"], rev_a, da.get("updated_by")))
    ok("Kopie in Berts Seite weiter nur sid", synced_of(stored(nbb))["data"] == {"sid": sid})
    k = synced_of(blocks(get(nb)))
    ok("Andere Kopie (Seite B) zeigt die Aenderung", k["data"]["blocks"][1]["data"]["text"] == "Zweiter von Bert", k)
    with connect() as c:
        wh = c.execute("SELECT 1 FROM synced_ref WHERE sid=? AND note_id=?", (sid, nbb)).fetchone()
    ok("synced_ref: Berts Seite", bool(wh))
    # Alte App (ohne sync1): Inhalt ignoriert
    d = get(nbb, B)
    bl = blocks(d)
    synced_of(bl)["data"]["blocks"][0]["data"]["text"] = "alte App"
    s, d2 = save(nbb, bl, B, rev=d["rev"], hdr=OLD)
    ok(f"Ohne sync1: Inhalt ignoriert ({s})", s == 200 and "synced" not in d2 and synced_of(stored(na))["data"]["blocks"][0]["data"]["text"] == SECRET_TEXT, d2)
    # Gleichzeitig: Bert liest, Anna aendert i1, Bert aendert i1 anders -> Konfliktblock; i2 parallel -> beide
    d = get(nbb, B)
    bl_b = blocks(d)
    da = get(na)
    bl_a = blocks(da)
    synced_of(bl_a)["data"]["blocks"][0]["data"]["text"] = "Anna schreibt alles neu"
    s, _ = save(na, bl_a, A, rev=da["rev"])
    ok(f"Anna aendert das Original ({s})", s == 200)
    synced_of(bl_b)["data"]["blocks"][0]["data"]["text"] = "Bert ganz anders"
    s, d2 = save(nbb, bl_b, B, rev=d["rev"], hdr=SYNC)
    o = synced_of(stored(na))
    texts = [x["data"].get("text") for x in o["data"]["blocks"]]
    conf = [x for x in o["data"]["blocks"] if (x.get("tunes") or {}).get("hkconflict")]
    ok(f"Konflikt: Annas Text bleibt, Berts als Konfliktblock ({s}, {(d2.get('synced') or {}).get(sid)})",
       s == 200 and (d2.get("synced") or {}).get(sid) == "merged" and "Anna schreibt alles neu" in texts and len(conf) == 1
       and conf[0]["data"]["text"] == "Bert ganz anders", (texts, d2))
    d = get(nbb, B)
    bl_b = blocks(d)
    da = get(na)
    bl_a = blocks(da)
    synced_of(bl_a)["data"]["blocks"][-1]["data"]["text"] = "Ende von Anna"
    save(na, bl_a, A, rev=da["rev"])
    synced_of(bl_b)["data"]["blocks"][0]["data"]["text"] = "Anfang von Bert"
    s, d2 = save(nbb, bl_b, B, rev=d["rev"], hdr=SYNC)
    texts = [x["data"].get("text") for x in synced_of(stored(na))["data"]["blocks"]]
    ok("Verschiedene Bloecke gleichzeitig: beide Aenderungen", "Anfang von Bert" in texts and "Ende von Anna" in texts, texts)
    with connect() as c:
        n_v = c.execute("SELECT COUNT(*) FROM note_version WHERE note_id=?", (na,)).fetchone()[0]
    ok("Versionen von A angelegt", n_v >= 1, n_v)
    # Gesperrtes Original
    req("PATCH", f"/api/notes/{na}", A, {"locked": True})
    d = get(nbb, B)
    k = synced_of(blocks(d))
    ok("Original gesperrt: Kopie role view", k["data"]["src"].get("role") == "view", k)
    bl = blocks(d)
    synced_of(bl)["data"]["blocks"][0]["data"]["text"] = "trotz Sperre"
    s, d2 = save(nbb, bl, B, rev=d["rev"], hdr=SYNC)
    ok("Gesperrt: Durchschreiben -> locked", (d2.get("synced") or {}).get(sid) == "locked", d2)
    req("PATCH", f"/api/notes/{na}", A, {"locked": False})

    # --- 7. API v1 (roots), MCP, Webhook page.updated fuer A -----------------------------------------------------------
    word = "Anfang von Bert"
    keep_api = auth.settings(fresh=True).get("api")
    keep_hosts = auth.settings(fresh=True).get("allowed_hosts")
    auth.save_setting("api", {"enabled": True, "webhooks": True, "mcp": True, "webhook_http": True, "rate": 1000, "rate_write": 1000})
    auth.save_setting("allowed_hosts", "127.0.0.1:9")                     # Ziel des Webhooks (zugestellt wird nicht - nur vorgemerkt)
    time.sleep(5.6)
    s, d = req("POST", "/api/account/api-tokens", A, {"name": "sy-all", "scopes": ["read:pages"]})
    tok_all = d.get("token") if isinstance(d, dict) else None
    s, d = req("POST", "/api/account/api-tokens", A, {"name": "sy-root", "scopes": ["read:pages", "mcp"], "roots": [nb]})
    tok_root = d.get("token") if isinstance(d, dict) else None
    ok(f"API-Tokens (alles / nur Baum B) ({s})", bool(tok_all and tok_root), d)
    bearer = lambda tk: {"Authorization": "Bearer " + tk}                 # noqa: E731
    s, d = req("GET", f"/api/v1/pages/{nb}", None, hdr=bearer(tok_all))
    k = synced_of(d.get("blocks") or []) if isinstance(d, dict) else None
    ok(f"API v1: Kopie mit Inhalt und src ({s})", s == 200 and k and word in json.dumps(k) and k["data"]["src"].get("note") == na, k)
    s, d = req("GET", f"/api/v1/pages/{nb}", None, hdr=bearer(tok_root))
    k = synced_of(d.get("blocks") or []) if isinstance(d, dict) else None
    raw = json.dumps(d, ensure_ascii=False)
    ok(f"API v1 mit roots (Original ausserhalb): nur noaccess ({s})", s == 200 and k and k["data"] == {"sid": sid, "src": {"noaccess": True}}
       and word not in raw and SECRET_TITLE not in raw, k)
    s, d = req("GET", f"/api/v1/pages/{nb}?format=markdown", None, hdr=bearer(tok_root))
    ok(f"API v1 Markdown mit roots: ohne Inhalt des Originals ({s})", s == 200 and word not in json.dumps(d, ensure_ascii=False), d)
    s, d = req("POST", "/mcp", None, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "get_page", "arguments": {"id": nb}}},
               hdr=dict(bearer(tok_root), **{"MCP-Protocol-Version": "2025-06-18", "Accept": "application/json, text/event-stream"}))
    txt = json.dumps(d, ensure_ascii=False)
    ok(f"MCP get_page mit roots: ohne Inhalt des Originals ({s})", s == 200 and "Kopie folgt" in txt and word not in txt, txt[:300])
    s, d = req("POST", "/api/account/webhooks", A, {"url": "http://127.0.0.1:9/sy", "events": ["page.updated"]})
    hid = (d.get("webhook") or d).get("id") if isinstance(d, dict) else None
    ok(f"Webhook page.updated angelegt ({s})", s == 200 and hid, d)
    time.sleep(0.5)
    with connect() as c, c:
        c.execute("DELETE FROM webhook_delivery WHERE hook_id=?", (hid,))
    d = get(nbb, B)
    bl = blocks(d)
    synced_of(bl)["data"]["blocks"][0]["data"]["text"] = word + " (Webhook)"
    s, d2 = save(nbb, bl, B, rev=d["rev"], hdr=SYNC)
    with connect() as c:
        kinds = c.execute("SELECT kind, note_id FROM webhook_delivery WHERE hook_id=?", (hid,)).fetchall()
    ok(f"Durchschreiben aus der Kopie: page.updated fuer das Original ({s})", ("page.updated", na) in [tuple(x) for x in kinds], kinds)
    req("DELETE", f"/api/account/webhooks/{hid}", A)
    auth.save_setting("api", keep_api or {})
    auth.save_setting("allowed_hosts", keep_hosts or "")


    # --- 5. Veroeffentlichen -------------------------------------------------------------------------------------------
    req("PUT", "/api/account/public-name", A, {"name": "sy" + secrets.token_hex(3)})
    s, d = req("PUT", f"/api/notes/{nb}/publish", A, {})
    path = urllib.parse.urlparse(d.get("url") or "").path
    s, html = req("GET", path, None, raw=True)
    ok(f"Veroeffentlicht (gleiches Konto): Inhalt der Kopie ({s})", s == 200 and "Anfang von Bert" in html, html[-500:])
    req("DELETE", f"/api/notes/{nb}/publish", A)
    req("PUT", "/api/account/public-name", B, {"name": "sy" + secrets.token_hex(3)})
    s, d = req("PUT", f"/api/notes/{nbb}/publish", B, {})
    path = urllib.parse.urlparse(d.get("url") or "").path
    s, html = req("GET", path, None, raw=True)
    ok(f"Veroeffentlicht (Original eines anderen, nicht oeffentlich): ohne Inhalt ({s})", s == 200 and "Anfang von Bert" not in html
       and SECRET_TITLE not in html and "Bert" in html, html[-500:])
    req("DELETE", f"/api/notes/{nbb}/publish", B)

    # --- 4. Verschieben, Loeschen --------------------------------------------------------------------------------------
    nz = page(A, "Neue Heimat", [P("z0", "Ziel")])
    da = get(na)
    s, d = req("POST", f"/api/notes/{na}/blocks/move", A, {"ids": ["s1"], "to": nz, "rev_a": da["rev"]})
    ok(f"Original verschoben ({s})", s == 200, d)
    with connect() as c:
        r = c.execute("SELECT note_id FROM synced_block WHERE sid=?", (sid,)).fetchone()
    ok("synced_block.note_id nachgefuehrt", r and r[0] == nz, r)
    k = synced_of(blocks(get(nb)))
    ok("Kopie zeigt weiter den Inhalt, src.note = neue Seite", k["data"]["src"].get("note") == nz and "Anfang von Bert" in json.dumps(k), k)
    k = synced_of(blocks(get(nbb, B)))
    ok("Bert (kein Zugriff auf die neue Heimat): Platzhalter", k["data"]["src"] == {"noaccess": True}, k)
    dz = get(nz)
    bl = [x for x in blocks(dz) if x.get("type") != "synced"]
    s, _ = save(nz, bl, A, rev=dz["rev"])
    with connect() as c:
        r = c.execute("SELECT gone_at FROM synced_block WHERE sid=?", (sid,)).fetchone()
    ok(f"Original aus der Seite geloescht -> gone_at ({s})", r and r[0] is not None, r)
    k = synced_of(blocks(get(nb)))
    ok("Kopie: letzter Inhalt mit src.gone, nur lesend", k["data"]["src"].get("gone") is True and k["data"]["src"].get("role") == "view"
       and "Anfang von Bert" in json.dumps(k), k)
    # Wiederherstellen: Original wieder einfuegen (gleiche sid) -> wieder aktiv
    dz = get(nz)
    s, _ = save(nz, blocks(dz) + [{"id": "s1", "type": "synced", "data": {"sid": sid, "blocks": [P("i1", "zurueck")]}}], A, rev=dz["rev"])
    with connect() as c:
        r = c.execute("SELECT gone_at, note_id FROM synced_block WHERE sid=?", (sid,)).fetchone()
    ok("Original wieder eingefuegt -> aktiv", r and r[0] is None and r[1] == nz, r)
    req("DELETE", f"/api/notes/{nz}", A)
    with connect() as c, c:
        from saga.notes import _purge_ids
        _purge_ids(c, A, [nz])
        r = c.execute("SELECT gone_at FROM synced_block WHERE sid=?", (sid,)).fetchone()
    ok("Seite endgueltig geloescht -> Original gone", r and r[0] is not None, r)
    k = synced_of(blocks(get(nb)))
    ok("Kopie nach endgueltigem Loeschen: letzter Inhalt, gone", k["data"]["src"].get("gone") is True and "zurueck" in json.dumps(k), k)

    # --- Verschachtelt / doppelt ---------------------------------------------------------------------------------------
    nn = page(A, "Verschachtelt", [{"id": "o1", "type": "synced", "data": {"blocks": [P("n1", "aussen"),
                                    {"id": "o2", "type": "synced", "data": {"blocks": [P("n2", "innen")]}}]}}])
    o = synced_of(stored(nn))
    ok("synced in synced: Inhalt rueckt nach oben", [x["type"] for x in o["data"]["blocks"]] == ["paragraph", "paragraph"], o)
    sid2 = o["data"]["sid"]
    nd = page(A, "Doppelt", [{"id": "d1", "type": "synced", "data": {"sid": sid2}}, {"id": "d2", "type": "synced", "data": {"sid": sid2}}])
    ok("Gleiche sid zweimal: nur eine Kopie", len([x for x in stored(nd) if x["type"] == "synced"]) == 1, stored(nd))
    # Kopie VOR dem Original auf derselben Seite (Original in eigener Seite eingefuegt): das Original bleibt
    do = get(nn)
    s, _ = save(nn, [{"id": "k0", "type": "synced", "data": {"sid": sid2}}] + blocks(do), A, rev=do["rev"], hdr=SYNC)
    st = stored(nn)
    with connect() as c:
        r = c.execute("SELECT gone_at FROM synced_block WHERE sid=?", (sid2,)).fetchone()
    ok(f"Kopie vor dem Original auf derselben Seite: Original bleibt ({s})", "aussen" in json.dumps(st)
       and len([x for x in st if x["type"] == "synced"]) == 1 and r and r[0] is None, (st, r))


def roots_schreiben():
    """4219: Schluessel mit roots schreiben nur ins Original durch, wenn dessen Seite in den roots liegt (PATCH, POST, MCP);
    sie koennen ein Original ausserhalb weder uebernehmen noch neu auf eine eigene Seite kopieren."""
    keep_api = auth.settings(fresh=True).get("api")
    auth.save_setting("api", {"enabled": True, "mcp": True, "rate": 1000, "rate_write": 1000})
    time.sleep(5.6)                                                       # der Server liest Einstellungen hoechstens alle 5 s neu (sonst 429)
    try:
        wort = "Aussenwort-" + secrets.token_hex(4)
        no = page(A, "4219 aussen", [{"id": "o1", "type": "synced", "data": {"blocks": [P("p1", wort)]}}])
        sid = synced_of(stored(no))["data"]["sid"]
        nr = page(A, "4219 Wurzel", [P("r", "Wurzel")])
        kind = lambda t, bl: _kind(nr, t, bl)                              # noqa: E731
        nk = kind("4219 Kopie", [{"id": "k1", "type": "synced", "data": {"sid": sid}}, {"id": "t1", "type": "paragraph", "data": {"text": "daneben"}}])
        nk2 = kind("4219 leer", [P("l", "leer")])
        ni = kind("4219 innen", [{"id": "i1", "type": "synced", "data": {"blocks": [P("q1", "Innen")]}}])
        sid_in = synced_of(stored(ni))["data"]["sid"]
        nki = kind("4219 Kopie innen", [{"id": "k3", "type": "synced", "data": {"sid": sid_in}}])
        s, d = req("POST", "/api/account/api-tokens", A, {"name": "sy-4219", "scopes": ["read:pages", "write:pages", "mcp"], "roots": [nr]})
        tr = {"Authorization": "Bearer " + d["token"]}
        s, d = req("POST", "/api/account/api-tokens", A, {"name": "sy-4219-alles", "scopes": ["read:pages", "write:pages"]})
        ta = {"Authorization": "Bearer " + d["token"]}

        def orig(n=no):
            return json.dumps(stored(n), ensure_ascii=False)

        def reg():
            with connect() as c:
                return tuple(c.execute("SELECT note_id, gone_at IS NULL, content FROM synced_block WHERE sid=?", (sid,)).fetchone())

        def refs():
            with connect() as c:
                return sorted(r[0] for r in c.execute("SELECT note_id FROM synced_ref WHERE sid=?", (sid,)).fetchall())

        def kopie(text):
            return {"id": "k1", "type": "synced", "data": {"sid": sid, "src": {"rev": 10 ** 9}, "blocks": [P("p1", text)]}}

        def patch(n, bl, hdr=tr):
            s, g = req("GET", f"/api/v1/pages/{n}", None, hdr=hdr)
            return req("PATCH", f"/api/v1/pages/{n}", None, {"rev": g["rev"], "blocks": bl}, hdr=hdr)

        o0, r0, ref0 = orig(), reg(), refs()
        rest = {"id": "t1", "type": "paragraph", "data": {"text": "daneben"}}
        s, d = patch(nk, [kopie("UEBERSCHRIEBEN"), rest])
        ok(f"4219 PATCH: Original ausserhalb der roots bleibt ({s})", s == 200 and orig() == o0 and reg() == r0, (s, d, orig()))
        ok("4219 PATCH: Antwort synced denied, ohne Inhalt und Seiten-ID", d.get("synced") == {sid: "denied"} and wort not in json.dumps(d), d)
        ok("4219 PATCH: Kopie bleibt als {sid} mit Verweis, Rest der Seite gespeichert", synced_of(stored(nk))["data"] == {"sid": sid}
           and "daneben" in orig(nk) and refs() == ref0, stored(nk))
        s2, d2 = patch(nk, [kopie(wort), rest])
        ok("4219 PATCH mit richtig geratenem Inhalt: dieselbe Antwort (kein Vergleichs-Orakel)", s2 == s and d2.get("synced") == d.get("synced"), d2)

        # Fund B: eine sid, deren Original ausserhalb liegt, darf nur dort stehen bleiben, wo sie schon stand - sonst wuerde
        # eine veroeffentlichte Seite im Baum des Schluessels den verborgenen Inhalt zeigen
        falsch = "Z" * 16
        ref = lambda x, bid="n1": {"id": bid, "type": "synced", "data": {"sid": x}}                  # noqa: E731
        req("PUT", "/api/account/public-name", A, {"name": "sy" + secrets.token_hex(3)})
        s, d = req("PUT", f"/api/notes/{nk2}/publish", A, {})
        pfad = urllib.parse.urlparse(d.get("url") or "").path
        oeffentlich = lambda: req("GET", pfad, None, raw=True)                                       # noqa: E731
        ok("4219 Vorbereitung: Seite in den roots veroeffentlicht", oeffentlich()[0] == 200 and wort not in oeffentlich()[1], d)
        n0 = orig(nk2)

        def abgelehnt(name, bl_ok, bl_no):
            a1 = patch(nk2, bl_ok + [P("l", "leer")])
            a2 = patch(nk2, bl_no + [P("l", "leer")])
            ok(f"4219 {name}: 403, nichts gespeichert, nichts oeffentlich", a1[0] == 403 and orig(nk2) == n0 and refs() == ref0
               and wort not in oeffentlich()[1], (a1, orig(nk2)))
            ok(f"4219 {name}: richtig und falsch geraten gleich", a1 == a2 and sid not in json.dumps(a1), (a1, a2))

        abgelehnt("neue Kopie", [ref(sid)], [ref(falsch)])
        abgelehnt("sid mit Markup", [ref("<div></div>" + sid)], [ref("<div></div>" + falsch)])     # Markup, das beim Speichern wegfaellt
        abgelehnt("Kopie mit Inhalt", [{"id": "n1", "type": "synced", "data": {"sid": sid, "blocks": [P("p1", "x")]}}],
                  [{"id": "n1", "type": "synced", "data": {"sid": falsch, "blocks": [P("p1", "x")]}}])
        abgelehnt("Kopie in Ausklappblock", [{"id": "tg", "type": "toggle", "data": {"title": "t", "blocks": [ref(sid)]}}],
                  [{"id": "tg", "type": "toggle", "data": {"title": "t", "blocks": [ref(falsch)]}}])
        a1 = req("POST", "/api/v1/pages", None, {"parent_id": nr, "title": "4219 neu", "blocks": [kopie("PER POST")]}, hdr=tr)
        a2 = req("POST", "/api/v1/pages", None, {"parent_id": nr, "title": "4219 neu", "blocks": [ref(falsch, "k1")]}, hdr=tr)
        ok("4219 POST: 403, Original bleibt, richtig und falsch geraten gleich", a1[0] == 403 and a1 == a2 and orig() == o0
           and reg() == r0 and refs() == ref0, (a1, a2, orig()))
        s, d = patch(nk, [ref(sid, "anders"), rest])
        ok(f"4219 PATCH: dieselbe sid an anderem Block -> 403 ({s})", s == 403 and synced_of(stored(nk))["id"] == "k1", (s, d))
        s, d = patch(nk, [{"id": "tg", "type": "toggle", "data": {"title": "t", "blocks": [ref(sid, "k1")]}}, rest])
        ok(f"4219 PATCH: vorhandene Kopie in einen Ausklappblock schieben bleibt erlaubt ({s})", s == 200 and sid in orig(nk), (s, d))
        patch(nk, [ref(sid, "k1"), rest])
        s, d = patch(nk2, [{"id": "n2", "type": "synced", "data": {"blocks": [P("e", "eigenes Original")]}}, P("l", "leer")])
        ok(f"4219 PATCH: neues Original ohne sid anlegen bleibt erlaubt ({s})", s == 200 and len(synced_of(stored(nk2))["data"]["sid"]) == 16, (s, d))
        s, d = patch(nk2, [ref(sid_in), P("l", "leer")])
        ok(f"4219 PATCH: Kopie eines Originals in den roots bleibt erlaubt ({s})", s == 200 and synced_of(stored(nk2))["data"] == {"sid": sid_in}, (s, d))
        patch(nk2, [P("l", "leer")])

        # Pruefer: type mit Markup wird beim Speichern bereinigt - die Pruefung muss dasselbe sehen
        for typ, dat in (("synced", {"sid": sid}), ("database", {"db": no}), ("widget", {"kind": "metric", "cfg": {"db": no, "agg": "count"}})):
            n0 = orig(nk2)
            for huelle in ({"id": "tm", "type": "toggle", "data": {"title": "t", "blocks": [{"id": "nm", "type": "<div></div>" + typ, "data": dat}]}},
                           {"id": "tm", "type": "columns", "data": {"cols": [{"blocks": [{"id": "nm", "type": typ + "<div></div>", "data": dat}]}, {"blocks": []}]}}):
                s, d = patch(nk2, [huelle])
                ok(f"4219 PATCH: {typ} mit Markup im type ({huelle['type']}) -> 400, nichts gespeichert", s == 400 and orig(nk2) == n0, (s, d))
        s, d = req("POST", "/api/v1/pages", None, {"title": "4219 Markup", "parent_id": nr, "blocks": [
            {"id": "tm", "type": "toggle", "data": {"title": "t", "blocks": [{"id": "nm", "type": "<div></div>database", "data": {"db": no}}]}}]}, hdr=tr)
        ok(f"4219 POST: Markup im type -> 400 ({s})", s == 400, (s, d))
        tief = [P("x", "unten")]
        for i in range(12):
            tief = [{"id": f"tt{i}", "type": "toggle", "data": {"title": "t", "blocks": tief}}]
        s, d = patch(nk2, tief)
        ok(f"4219 PATCH: zu tief verschachtelt -> 400 wie ohne roots ({s})", s == 400, (s, d))
        # 4262: Block einfuegen, der die Schachtelung zu tief macht -> 400 mit und ohne roots
        tief = [P("x", "unten")]
        for i in range(8):
            tief = [{"id": f"tt{i}", "type": "toggle", "data": {"title": "t", "blocks": tief}}]
        s, d = patch(nk2, tief)
        ok(f"4262: acht Ebenen sind erlaubt ({s})", s == 200, (s, d))
        n0, antw = orig(nk2), []
        for h in (tr, ta):
            antw.append(req("POST", f"/api/v1/pages/{nk2}/blocks", None, {
                "block_id": "x", "mode": "insert_after", "markdown": "<details><summary>neu</summary>\n\nText\n\n</details>"}, hdr=h))
        ok(f"4262: zu tief eingefuegt -> 400, mit und ohne roots gleich, nichts gespeichert ({antw[0][0]}, {antw[1][0]})",
           antw[0][0] == 400 and antw[0] == antw[1] and orig(nk2) == n0, antw)
        s, d = patch(nk2, [{"id": "zt", "type": "toggle", "data": {"title": "t", "blocks": [
            {"id": "zn", "type": "&#" + "9" * 5000 + ";", "data": {}}]}}])
        ok(f"4219 PATCH: unlesbarer Blocktyp -> 400 ohne interne Meldung ({s})", s == 400 and "digits" not in json.dumps(d), (s, str(d)[:200]))
        # Pruefer: Kopie im Web entfernt, der Schluessel schreibt mit alter rev -> 409 (neu lesen), nicht 403
        s, g = req("GET", f"/api/v1/pages/{nk}", None, hdr=tr)
        s, d = req("PATCH", f"/api/v1/pages/{nk}", None, {"rev": g["rev"] - 1, "blocks": [ref(sid, "k9"), rest]}, hdr=tr)
        s2, d2 = req("PATCH", f"/api/v1/pages/{nk}", None, {"rev": g["rev"] - 1, "blocks": [ref("A" * 16, "k9"), rest]}, hdr=tr)
        ok(f"4219 PATCH: veraltete rev -> 409, richtig und falsch geraten gleich ({s})", s == s2 == 409 and d == d2, (s, d, s2, d2))

        mcp = {"MCP-Protocol-Version": "2025-06-18", "Accept": "application/json, text/event-stream"}
        for name, args in (("append_to_page", {"id": nk, "markdown": "angehaengt"}),
                           ("update_block", {"id": nk, "block_id": "t1", "markdown": "geaendert"})):
            o0, r0 = orig(), reg()                                        # je Aufruf neu: MCP allein betrachtet
            s, d = req("POST", "/mcp", None, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
                       hdr=dict(tr, **mcp))
            ok(f"4219 MCP {name}: Original bleibt, Kopie bleibt, Antwort ohne Inhalt ({s})", s == 200 and "error" not in d and "result" in d
               and not d["result"].get("isError") and args["markdown"] in orig(nk)
               and orig() == o0 and reg() == r0 and synced_of(stored(nk))["data"] == {"sid": sid} and wort not in json.dumps(d), (s, d))

        # Original in den roots und Schluessel ohne roots: wie bisher
        bl = [{"id": "k3", "type": "synced", "data": {"sid": sid_in, "src": {"rev": get(ni, A)["rev"]}, "blocks": [P("q1", "Innen geaendert")]}}]
        s, d = patch(nki, bl)
        ok(f"4219 Original in den roots: Durchschreiben ok ({s})", s == 200 and "Innen geaendert" in orig(ni) and "synced" not in d, (s, d))
        # Ausschneiden und Einfuegen innerhalb der roots: die neue Seite wird Heimat
        patch(ni, [P("w", "weg")])
        s, d = patch(nk2, [{"id": "m1", "type": "synced", "data": {"sid": sid_in, "blocks": [P("q1", "umgezogen")]}}])
        with connect() as c:
            r = c.execute("SELECT note_id, gone_at FROM synced_block WHERE sid=?", (sid_in,)).fetchone()
        ok(f"4219 Original innerhalb der roots umziehen ({s})", r[0] == nk2 and r[1] is None and "umgezogen" in orig(nk2), (tuple(r), orig(nk2)))

        # Original ausserhalb ist weg (ausgeschnitten): der Schluessel mit roots uebernimmt es nicht
        s, g = req("GET", f"/api/notes/{no}", A)
        save(no, [P("o", "leer")], A, rev=g["rev"], hdr=SYNC)
        r0 = reg()
        ok("4219 Vorbereitung: Original ausserhalb als weg vermerkt", r0[0] == no and not r0[1], r0)
        s, d = patch(nk, [kopie("UEBERNOMMEN"), rest])
        ok(f"4219 PATCH: weggefallenes Original ausserhalb wird nicht uebernommen ({s})", s == 200 and reg() == r0
           and synced_of(stored(nk))["data"] == {"sid": sid} and wort not in json.dumps(d), (s, d, reg()))
        s, d = req("POST", "/api/v1/pages", None, {"parent_id": nr, "title": "4219 neu 2", "blocks": [kopie("PER POST")]}, hdr=tr)
        ok(f"4219 POST: weggefallenes Original ausserhalb wird nicht uebernommen ({s})", s == 403 and reg() == r0, (s, d, reg()))

        # Gegenprobe: ein Schluessel ohne roots schreibt weiter durch
        no2 = page(A, "4219 aussen 2", [{"id": "o2", "type": "synced", "data": {"blocks": [P("p2", "alt")]}}])
        sid2 = synced_of(stored(no2))["data"]["sid"]
        nk3 = kind("4219 Kopie 2", [{"id": "k4", "type": "synced", "data": {"sid": sid2}}])
        s, d = patch(nk3, [{"id": "k4", "type": "synced", "data": {"sid": sid2, "src": {"rev": get(no2, A)["rev"]}, "blocks": [P("p2", "neu ohne roots")]}}], ta)
        ok(f"4219 Schluessel ohne roots: Durchschreiben wie bisher ({s})", s == 200 and "neu ohne roots" in orig(no2), (s, d))
    finally:
        auth.save_setting("api", keep_api or {})


def _kind(parent, title, bl):
    n = page(A, title, bl)
    s, d = req("POST", f"/api/notes/{n}/move", A, {"parent_id": parent})
    assert s == 200, (s, d)
    return n


def scan():
    hits = []
    for who, what, txt in SEEN:
        for u in (A, B, C):
            if u != who and u in txt:
                hits.append((who, what, u))
        if who == C and (SECRET_TITLE in txt) and "/publish" not in what:
            hits.append((who, what, "Titel von A"))
    ok(f"Marker-Scan: {len(SEEN)} Antworten ohne Anmeldenamen anderer, Cora nie Titel von A", not hits, hits[:3])


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'sy-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        c.execute("DELETE FROM note WHERE uid LIKE 'sy-%'")
        c.execute("DELETE FROM synced_block WHERE owner LIKE 'sy-%'")


def main():
    from saga.i18n import set_lang
    set_lang("de")
    cleanup()
    keep = auth.settings(fresh=True).get("share_enabled")
    auth.save_setting("share_enabled", True)
    for u in (A, B, C):
        auth.create_user(u, "Sync-Pass-1234", NAMES[u])
    time.sleep(5.6)
    try:
        run()
        roots_schreiben()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    finally:
        scan()
        cleanup()
        auth.save_setting("share_enabled", keep)


if __name__ == "__main__":
    main()
    print(f"\nSYNCED {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
