"""Suche nach Seiten-ID (3158): "id:<zahl>" (und "#<zahl>") findet genau die eine Seite - mit denselben Rechten wie das Oeffnen.

Eigene Seite, geteilte Seite, fremde ID (leer), nicht vorhandene ID (leer, gleiche Form), Papierkorb, archivierte Seite (mit
Kennzeichen), "id:abc"/"id:" (gewoehnliche Textsuche, kein 500), sehr grosse Zahl (kein Ueberlauf), "#<zahl>" (ID-Treffer vor
Texttreffern), App-Endpunkt /api/notes/search, /api/v1/search und das MCP-Werkzeug search_pages. Wegwerf-Konten si-*."""
import base64, http.client, json, os, re, sys, time, urllib.parse
from itsdangerous import TimestampSigner
import auth
from db import connect

B_ = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Suche-Id-Pass-1234"
res = []


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n, "" if c or info is None else f"-> {str(info)[:300]}", flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5, "sec_at": int(time.time())}).encode())).decode()


def req(m, p, cookie=None, body=None, bearer=None, hdr=None):
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=30)
    h = {"Host": HOST, "Accept-Language": "de", "Accept": "application/json, text/event-stream"}
    if cookie:
        h["Cookie"] = "saga=" + cookie; h["X-Saga"] = "1"
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    raw = None
    if body is not None:
        h["Content-Type"] = "application/json"; raw = json.dumps(body)
    h.update(hdr or {})
    c.request(m, p, body=raw, headers=h)
    r = c.getresponse(); data = r.read()
    try:
        data = json.loads(data)
    except ValueError:
        data = data.decode("utf-8", "replace")
    return r.status, data


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        users = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'si-%'").fetchall()]
    for u in users:
        delete_user_data(u)
    with connect() as c, c:
        for t in ("note", "note_version", "user_kv", "file"):
            c.execute(f"DELETE FROM {t} WHERE uid LIKE 'si-%'")
        c.execute("DELETE FROM note_share WHERE owner_uid LIKE 'si-%' OR target LIKE 'si-%'")
        c.execute("DELETE FROM users WHERE username LIKE 'si-%'")
        c.execute("DELETE FROM groups WHERE name LIKE 'si-%'")


def main():
    cleanup()
    prev = auth.settings(fresh=True)
    prev_en = prev.get("share_enabled", True)
    auth.save_setting("share_enabled", True)
    auth.create_user("si-a", PW, "Anna Sucht")
    auth.create_user("si-b", PW, "Bert Fremd")
    A, Bk = ck("si-a"), ck("si-b")
    time.sleep(5.6)
    mk = lambda who, t, **k: req("POST", "/api/notes", who, dict(title=t, **k))[1]["id"]
    own = mk(A, "Eigene Seite")
    shared = mk(A, "Geteilte Seite")
    arch = mk(A, "Archivierte Seite")
    trash = mk(A, "Weg damit")
    secret = mk(A, "Nur fuer A")
    bpage = mk(Bk, "Seite von B")
    req("POST", f"/api/notes/{arch}/archive", A, {"archived": True})
    req("DELETE", f"/api/notes/{trash}", A)
    s, _ = req("PUT", f"/api/notes/{shared}/shares", A, {"type": "user", "target": "si-b", "role": "view"})
    ok(f"Freigabe angelegt ({s})", s == 200)
    # Eine Seite, in deren Text die Zahl steht: "id:<zahl>" darf sie NICHT als Volltext-Treffer liefern
    txt = mk(A, "Text mit Zahl")
    req("PATCH", f"/api/notes/{txt}", A, {"body": json.dumps({"blocks": [{"type": "paragraph", "data": {"text": f"siehe id:{own} und #{own}"}}]}), "format": "blocks"})

    srch = lambda who, q, **k: req("POST", "/api/notes/search", who, dict(q=q, **k))
    ids = lambda who, q: [h["id"] for h in srch(who, q)[1]] if srch(who, q)[0] == 200 else None

    ok("Eigene ID: genau diese Seite", ids(A, f"id:{own}") == [own], ids(A, f"id:{own}"))
    ok("Eigene ID: Gross/Klein und Leerzeichen egal", ids(A, f"  ID: {own} ") == [own])
    ok("id:<zahl> ist keine Volltextsuche (Seite mit dem Text kommt nicht)", txt not in (ids(A, f"id:{own}") or []))
    ok("Eigene ID: Felder wie bei normalen Treffern", all(k in srch(A, f"id:{own}")[1][0] for k in ("id", "title", "icon", "parent_id", "updated", "tags", "kind")))
    ok("Geteilte Seite (B, nur Lesen): gefunden, mit Rolle und Eigentuemer", [(h["id"], h.get("role"), (h.get("owner") or {}).get("me"))
       for h in srch(Bk, f"id:{shared}")[1]] == [(shared, "view", False)], srch(Bk, f"id:{shared}")[1])
    empty = srch(Bk, f"id:{secret}")
    ok("Fremde ID (B): leere Liste", empty == (200, []), empty)
    ok("Fremde Seite, die A archiviert hat (B): leer", srch(Bk, f"id:{arch}") == (200, []))
    ok("Eigene Seite von B ist fuer A leer", srch(A, f"id:{bpage}") == (200, []))
    gone = srch(Bk, "id:987654321")
    ok("Nicht vorhandene ID: gleiche Antwort wie fremde ID (Status, Form, Kopf)", gone == empty and gone[0] == 200, gone)
    ok("Papierkorb: eigene geloeschte Seite -> leer (wie Oeffnen)", srch(A, f"id:{trash}") == (200, []) and req("GET", f"/api/notes/{trash}", A)[0] == 404)
    ok("Papierkorb: fuer B leer", srch(Bk, f"id:{trash}") == (200, []))
    a = srch(A, f"id:{arch}")
    ok("Archivierte eigene Seite: gefunden mit archived=true", [(h["id"], h.get("archived")) for h in a[1]] == [(arch, True)], a)
    ok("Normale Suche findet die archivierte weiterhin nicht", arch not in (ids(A, "archivierte") or []))
    ok("Normale Treffer ohne Feld archived", "archived" not in srch(A, f"id:{own}")[1][0])
    for q in ("id:abc", "id:", "id: ", "id:12abc", "id:-5", "id:1.5", "id:#5"):
        s, d = srch(A, q)
        ok(f"{q!r}: kein Fehler, keine ID-Suche", s == 200 and isinstance(d, list) and own not in [h["id"] for h in d], (s, d))
    ok("Text 'id:abc' wird als gewoehnlicher Text gesucht", ids(A, f"id:{own}x") == [] and ids(A, "siehe id:") == [txt], ids(A, "siehe id:"))
    for q in ("id:99999999999999999999", "id:9223372036854775807", "id:9223372036854775808", "id:" + "9" * 90, "id:0", "id:00"):
        s, d = srch(A, q)
        ok(f"Grosse/leere Zahl {q[:30]!r}: 200 und leer", s == 200 and d == [], (s, d))
    ok("Fuehrende Nullen: gleiche ID", ids(A, f"id:000{own}") == [own])
    ok("Mit Tag-Filter: normale Suche (kein ID-Sprung)", srch(A, f"id:{own}", tag="gibtsnicht")[1] == [])
    h = ids(A, f"#{own}")
    ok("#<zahl>: ID-Treffer zuerst, danach Texttreffer ohne Doppel", h and h[0] == own and txt in h and len(h) == len(set(h)), h)
    ok("#<zahl> fremd: leer", ids(Bk, f"#{secret}") == [])
    ok("#abc bleibt Textsuche", srch(A, "#abc")[0] == 200)

    # API v1 (Schluessel) und MCP search_pages
    T = req("POST", "/api/account/api-tokens", A, {"name": "Suche", "scopes": ["mcp", "read:pages"]})[1]["token"]
    TB = req("POST", "/api/account/api-tokens", Bk, {"name": "Suche B", "scopes": ["mcp", "read:pages"]})[1]["token"]
    s, d = req("GET", f"/api/v1/search?q=id:{own}", bearer=T)
    ok("API v1: eigene ID", s == 200 and [x["id"] for x in d["results"]] == [own], (s, d))
    s, d = req("GET", f"/api/v1/search?q=id:{secret}", bearer=TB)
    ok("API v1: fremde ID leer", s == 200 and d["results"] == [], (s, d))

    def mcp(tok, q):
        s, d = req("POST", "/mcp", None, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "search_pages", "arguments": {"query": q}}},
                   bearer=tok, hdr={"MCP-Protocol-Version": "2025-06-18"})
        r = (d.get("result") or {}) if isinstance(d, dict) else {}
        return s, r.get("isError"), re.sub(r'saga-data id="[0-9a-f]+"', 'saga-data id="X"', "".join(c.get("text", "") for c in r.get("content") or []))
    s, e, t = mcp(T, f"id:{own}")
    ok("MCP search_pages: eigene ID", s == 200 and not e and f'"id": {own}' in t and f'"id": {txt}' not in t, t[:300])
    s, e, t = mcp(TB, f"id:{secret}")
    s2, e2, t2 = mcp(TB, "id:987654321")
    ok("MCP search_pages: fremde und nicht vorhandene ID -> gleiche leere Antwort", s == 200 and not e and f'"id": {secret}' not in t and t == t2 and not e2, (t[:200], t2[:200]))
    s, e, t = mcp(TB, f"id:{shared}")
    ok("MCP search_pages: geteilte Seite", not e and f'"id": {shared}' in t, t[:300])
    s, e, t = mcp(T, "id:99999999999999999999999")
    ok("MCP search_pages: riesige Zahl -> kein Fehler", s == 200 and not e, t[:200])
    s, e, t = mcp(T, "id:abc")
    ok("MCP search_pages: id:abc -> kein Fehler", s == 200 and not e, t[:200])
    # Schluessel mit Seitenbeschraenkung: Treffer ausserhalb bleibt leer
    TR = req("POST", "/api/account/api-tokens", A, {"name": "Suche eng", "scopes": ["mcp", "read:pages"], "roots": [shared]})
    ok(f"Schluessel mit Seitenbeschraenkung angelegt ({TR[0]})", TR[0] == 200, TR)
    if TR[0] == 200:
        s, e, t = mcp(TR[1]["token"], f"id:{own}")
        ok("MCP mit Seitenbeschraenkung: ID ausserhalb -> leer", s == 200 and f'"id": {own}' not in t, t[:200])

    # --- Pruefer (3158): Trefferbild == Oeffnen, fuer Sitzung und Schluessel ------------------------------------------
    # Fuer jede Seite und jedes Konto: "id:<n>" liefert sie genau dann, wenn GET /api/notes/<n> 200 ist; fuer Schluessel
    # (auch mit Seitenbeschraenkung) genau dann, wenn GET /api/v1/pages/<n> 200 ist. Faelle: geerbte Freigabe (Unterseite),
    # Gruppe, widerrufene Freigabe, archivierte Unterseite unter Freigabe, Vorlage unter Freigabe, geteilte Seite im
    # Papierkorb, Datenbank-Eintrag, eigene archivierte ausserhalb der Beschraenkung.
    auth.create_user("si-c", PW, "Carla Dritte")
    Ck = ck("si-c")
    with connect() as c, c:
        auth.ensure_group(c, "si-team")
    auth.set_user_groups(auth.get_user("si-a")["id"], ["si-team"])
    auth.set_user_groups(auth.get_user("si-c")["id"], ["si-team"])
    time.sleep(5.6)
    proj = mk(A, "Projekt")
    kap = mk(A, "Kapitel", parent_id=proj)
    kap_arch = mk(A, "Altes Kapitel", parent_id=proj)
    kap_tpl = mk(A, "Kapitel-Vorlage", parent_id=proj)
    grp = mk(A, "Team-Seite")
    widerruf = mk(A, "Widerrufen")
    weg_geteilt = mk(A, "Geteilt und weg")
    db = mk(A, "Liste", kind="database")
    zeile = mk(A, "Zeile 1", parent_id=db)
    req("POST", f"/api/notes/{kap_arch}/archive", A, {"archived": True})
    req("PATCH", f"/api/notes/{kap_tpl}", A, {"template": True})
    for p_, tg in ((proj, "si-b"), (widerruf, "si-b"), (weg_geteilt, "si-b"), (db, "si-b")):
        req("PUT", f"/api/notes/{p_}/shares", A, {"type": "user", "target": tg, "role": "view"})
    sg, _ = req("PUT", f"/api/notes/{grp}/shares", A, {"type": "group", "target": "si-team", "role": "comment"})
    ok(f"Gruppen-Freigabe angelegt ({sg})", sg == 200)
    req("DELETE", f"/api/notes/{widerruf}/shares?type=user&target=si-b", A)
    req("DELETE", f"/api/notes/{weg_geteilt}", A)
    alle = [own, shared, arch, trash, secret, bpage, txt, proj, kap, kap_arch, kap_tpl, grp, widerruf, weg_geteilt, db, zeile, 987654321]
    for who, cookie in (("A", A), ("B", Bk), ("C", Ck)):
        bad = []
        for n in alle:
            darf = req("GET", f"/api/notes/{n}", cookie)[0] == 200
            hat = n in (ids(cookie, f"id:{n}") or [])
            hat2 = n in (ids(cookie, f"#{n}") or [])
            if darf != hat or darf != hat2:
                bad.append((n, darf, hat, hat2))
        ok(f"Sitzung {who}: id:/# findet genau die Seiten, die sich oeffnen lassen", not bad, bad)
    ok("Erwartete Faelle fuer B: geerbt/Zeile ja; widerrufen/Papierkorb/archiviert/Vorlage nein",
       [bool(ids(Bk, f"id:{n}")) for n in (kap, zeile, widerruf, weg_geteilt, kap_arch, kap_tpl)] == [True, True, False, False, False, False])
    ok("Gruppe: C findet die Team-Seite, B nicht", ids(Ck, f"id:{grp}") == [grp] and ids(Bk, f"id:{grp}") == [])
    s, d = srch(Ck, f"id:{grp}")
    ok("Gruppe: Rolle comment, Elternseite nicht verraten", s == 200 and d and d[0].get("role") == "comment" and d[0].get("parent_id") is None, d)
    s, d = srch(Bk, f"id:{kap}")
    ok("Geerbte Freigabe: parent_id nur, wenn die Elternseite sichtbar ist", s == 200 and d and d[0].get("parent_id") == proj, d)

    # Schluessel: Treffer genau dann, wenn GET /api/v1/pages/<n> 200 (unbeschraenkt, roots=[proj], roots=[shared], fuer B)
    toks = [("A frei", T)]
    for nm_, who, roots in (("A roots=Projekt", A, [proj]), ("A roots=Geteilt", A, [shared]), ("B roots=Projekt", Bk, [proj])):
        r = req("POST", "/api/account/api-tokens", who, {"name": nm_, "scopes": ["mcp", "read:pages"], "roots": roots})
        ok(f"Schluessel {nm_} angelegt ({r[0]})", r[0] == 200, r)
        if r[0] == 200:
            toks.append((nm_, r[1]["token"]))
    toks.append(("B frei", TB))
    for nm_, tk in toks:
        bad, n_ja, st_ = [], 0, set()
        for n in alle:
            sp = req("GET", f"/api/v1/pages/{n}", bearer=tk)[0]
            darf = sp == 200
            n_ja += darf
            s1, d1 = req("GET", f"/api/v1/search?q=id:{n}", bearer=tk)
            s2, d2 = req("GET", "/api/v1/search?q=" + urllib.parse.quote(f"#{n}"), bearer=tk)
            st_ |= {sp, s1, s2}
            hat = s1 == 200 and n in [x["id"] for x in d1["results"]]
            hat2 = s2 == 200 and n in [x["id"] for x in d2["results"]]
            _, e, t = mcp(tk, f"id:{n}")
            hat3 = not e and f'"id": {n}' in t
            if not (darf == hat == hat2 == hat3):
                bad.append((n, darf, hat, hat2, hat3))
        ok(f"Schluessel {nm_}: id:/#/search_pages finden genau die Seiten, die get_page liest ({n_ja} lesbar)",
           not bad and n_ja > 0 and st_ <= {200, 404}, (bad, n_ja, st_))
    r_proj = dict(toks).get("A roots=Projekt")
    if r_proj:
        s, d = req("GET", f"/api/v1/search?q=id:{arch}", bearer=r_proj)
        ok("roots=Projekt: eigene archivierte Seite ausserhalb -> leer", s == 200 and d["results"] == [], d)
        s, d = req("GET", f"/api/v1/search?q=id:{kap_arch}", bearer=r_proj)
        ok("roots=Projekt: archivierte Unterseite (Kette unterbrochen) -> leer wie get_page",
           s == 200 and d["results"] == [] and req("GET", f"/api/v1/pages/{kap_arch}", bearer=r_proj)[0] == 404, d)
        s, d = req("GET", f"/api/v1/search?q=id:{kap}", bearer=r_proj)
        ok("roots=Projekt: Unterseite innerhalb -> gefunden", s == 200 and [x["id"] for x in d["results"]] == [kap], d)

    auth.save_setting("share_enabled", prev_en)
    cleanup()
    print(f"\nSUCHE_ID {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if all(res) else 1)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        cleanup()
        raise
