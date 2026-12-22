"""4288: Seite mit tief sitzender Kopie eines synchronisierten Blocks speichern. Der eingesetzte Inhalt einer Kopie
gehoert nicht zur Seite: Er zaehlt nicht zu ihrer Schachtelungstiefe. Konten 'sv-<16 hex>', raeumt auf.
Geprueft:
1. Kopie in 1..7 Ausklappbloecken, Original mit 1..7: Lesen -> Zurueckschreiben 200, Seite und Bearbeitung der Kopie
   (Durchschreiben) gespeichert; ohne sync1 ebenso 200, Original bleibt.
2. Durchschreiben haelt die Grenze am Original ein: waere es dort zu tief, 400 mit Meldung, nichts gespeichert.
3. Echte Verschachtelung der Seite (auch Inhalt eines Originals) bleibt begrenzt; riesige/extrem tiefe Kopien: 400/413.
4. Zusammenfuehren (merge: 1) verliert im tiefen Kopie-Inhalt nichts.
5. Ohne sync1/Kopie-Kontext bleiben die Pruefungen der Schluessel (roots) vollstaendig: auch tief in der Kopie 403.
Umgebung wie tests/synced_blocks.py (HK_TEST_BASE, BASE_URL, SESSION_SECRET)."""
import json
import os
import secrets
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import auth  # noqa: E402
import synced_blocks as sb  # noqa: E402
from db import connect  # noqa: E402

ok, req, P, save, get, blocks, stored, synced_of = sb.ok, sb.req, sb.P, sb.save, sb.get, sb.blocks, sb.stored, sb.synced_of
SYNC, OLD = sb.SYNC, sb.OLD
A = "sv-" + secrets.token_hex(8)


def tog(n, inner, pre="t"):
    """inner (Blockliste) in n Ausklappbloecke."""
    for i in range(n):
        inner = [{"id": f"{pre}{i}", "type": "toggle", "data": {"title": "t", "blocks": inner}}]
    return inner


def leaf(bl):
    """Erster Absatz ganz innen (durch Ausklappbloecke und synchronisierte Bloecke)."""
    for b in bl:
        if b.get("type") == "paragraph":
            return b
        x = leaf(b.get("data", {}).get("blocks") or [])
        if x:
            return x
    return None


def page(title, bl):
    s, d = req("POST", "/api/notes", A, {"title": title})
    nid = d["id"]
    s, d = save(nid, bl, A, hdr=SYNC)
    assert s == 200, (s, d)
    return nid


def row(nid):
    with connect() as c:
        return tuple(c.execute("SELECT rev, body FROM note WHERE id=?", (nid,)).fetchone())


def original(m, p=0, name="o"):
    """Seite mit Original (in p Ausklappbloecken), dessen Inhalt m Ausklappbloecke tief ist. -> (seite, sid)"""
    na = page(f"4288 Original {p}/{m}", tog(p, [{"id": name + "s", "type": "synced", "data": {
        "blocks": tog(m, [P(name + "x", "innen")], name)}}], "a"))
    with connect() as c:
        sid = c.execute("SELECT sid FROM synced_block WHERE note_id=?", (na,)).fetchone()[0]
    return na, sid


def kopie_seite(sid, n):
    return page(f"4288 Kopie {n}", [P("o0", "oben")] + tog(n, [{"id": "k", "type": "synced", "data": {"sid": sid}}]))


def gelesen(nid):
    d = get(nid, A)
    return blocks(d), d.get("rev")


def speichern():
    for n, m in ((1, 1), (3, 1), (4, 4), (5, 4), (7, 1), (7, 7)):
        na, sid = original(m, name=f"m{n}{m}")
        nb = kopie_seite(sid, n)
        bl, rev = gelesen(nb)
        bl[0]["data"]["text"] = "oben getippt"
        s, d = save(nb, bl, A, rev=rev, hdr=SYNC)
        ok(f"4288 {n}+{m}: nur die Seite geaendert -> 200, Original unveraendert ({s})",
           s == 200 and stored(nb)[0]["data"]["text"] == "oben getippt" and leaf(stored(na))["data"]["text"] == "innen"
           and d.get("synced") == {sid: "ok"}, (s, d))
        ok(f"4288 {n}+{m}: Seite speichert die Kopie ohne Inhalt", '"innen"' not in row(nb)[1] and sid in row(nb)[1], row(nb)[1])
        bl, rev = gelesen(nb)
        leaf([bl[1]])["data"]["text"] = "in der Kopie getippt"
        s, d = save(nb, bl, A, rev=rev, hdr=SYNC)
        ok(f"4288 {n}+{m}: Bearbeiten in der Kopie schreibt ins Original ({s})",
           s == 200 and d.get("synced") == {sid: "ok"} and leaf(stored(na))["data"]["text"] == "in der Kopie getippt"
           and leaf(blocks(get(nb, A))[1:])["data"]["text"] == "in der Kopie getippt", (s, d))
        bl, rev = gelesen(nb)
        leaf([bl[1]])["data"]["text"] = "alte App"
        bl[0]["data"]["text"] = "von alter App"
        s, d = save(nb, bl, A, rev=rev, hdr=OLD)
        ok(f"4288 {n}+{m}: ohne sync1 -> 200, Seite gespeichert, Original bleibt ({s})",
           s == 200 and stored(nb)[0]["data"]["text"] == "von alter App"
           and leaf(stored(na))["data"]["text"] == "in der Kopie getippt" and '"alte App"' not in row(nb)[1], (s, d))
        # 4. Zusammenfuehren mit veraltetem Stand
        bl, rev = gelesen(nb)
        s0, d0 = save(nb, bl + [P("neu", "von woanders")], A, rev=rev, hdr=SYNC)
        leaf([bl[1]])["data"]["text"] = "nach dem Zusammenfuehren"
        s, d = save(nb, bl + [P("meins", "meins")], A, rev=rev, hdr=SYNC, merge=True)
        ok(f"4288 {n}+{m}: merge: 1 -> 200, beide Bloecke, Kopie-Bearbeitung im Original ({s0}/{s})",
           s0 == 200 and s == 200 and {"neu", "meins"} <= {b["id"] for b in stored(nb)} and '"nach dem' not in row(nb)[1]
           and d.get("synced") == {sid: "ok"} and leaf(stored(na))["data"]["text"] == "nach dem Zusammenfuehren",
           (s, d.get("synced"), stored(na)))

def original_grenze():
    # Original selbst tief (p Ebenen), Kopie oben: in der Kopie weitere Ausklappbloecke anlegen
    na, sid = original(0, p=5, name="g")
    nb = kopie_seite(sid, 0)
    for extra, gut in ((2, True), (3, False), (8, False)):
        bl, rev = gelesen(nb)
        bl[0]["data"]["text"] = f"oben {extra}"
        bl[1]["data"]["blocks"] = tog(extra, [P("gx", f"tiefe {extra}")], f"z{extra}")
        a0, b0 = row(na), row(nb)
        s, d = save(nb, bl, A, rev=rev, hdr=SYNC)
        if gut:
            ok(f"4288 Original in 5 Ebenen, {extra} dazu in der Kopie -> gespeichert ({s})",
               s == 200 and leaf(stored(na))["data"]["text"] == f"tiefe {extra}", (s, d))
        else:
            ok(f"4288 Original in 5 Ebenen, {extra} dazu in der Kopie -> 400 mit Meldung, nichts gespeichert ({s})",
               s == 400 and "tief" in d.get("error", "") and row(na) == a0 and row(nb) == b0, (s, d))
    s, d = req("GET", f"/api/notes/{na}", A)
    ok(f"4288 Originalseite bleibt lesbar und speicherbar ({s})",
       s == 200 and save(na, blocks(d), A, rev=d["rev"], hdr=SYNC)[0] == 200, (s, d))


def echte_tiefe():
    nb = page("4288 echt", [P("l", "leer")])
    for name, bl in (("9 Ausklappbloecke", tog(9, [P("x", "x")])),
                     ("Original mit zu tiefem Inhalt", [{"id": "s", "type": "synced", "data": {"blocks": tog(8, [P("x", "x")])}}]),
                     ("Original in Ausklappbloecken", tog(4, [{"id": "s", "type": "synced", "data": {"blocks": tog(4, [P("x", "x")])}}], "u")),
                     ("Original mit tiefen Rohdaten", [{"id": "s", "type": "synced", "data": {"blocks": [
                         {"id": "u", "type": "unbekannt", "data": {"v": json.loads("[" * 60 + "]" * 60)}}]}}])):
        b0 = row(nb)
        s, d = save(nb, bl, A, hdr=SYNC)
        ok(f"4288 echte Tiefe: {name} -> 400, nichts gespeichert ({s})", s == 400 and row(nb) == b0, (s, d))
    na, sid = original(1, name="e")
    k = lambda inhalt: [{"id": "k", "type": "synced", "data": {"sid": sid, "src": {"rev": 10 ** 9}, "blocks": inhalt}}]  # noqa: E731
    nest = [P("x", "x")]
    for i in range(40):
        nest = [{"id": f"s{i}", "type": "synced", "data": {"sid": sid, "blocks": tog(7, nest, f"s{i}t")}}]
    for name, bl in (("Kopie-Inhalt 30 tief", k(tog(30, [P("x", "x")]))),
                     ("Kopie-Inhalt mit 3000 Klammern", k([{"id": "u", "type": "unbekannt", "data": {"v": json.loads("[" * 900 + "]" * 900)}}])),
                     ("synchronisiert in synchronisiert", k(nest)),
                     ("Kopie in 9 Ausklappbloecken", tog(9, k([P("x", "x")])))):
        b0, a0 = row(nb), row(na)
        s, d = save(nb, bl, A, hdr=SYNC)
        ok(f"4288 boese Eingabe: {name} -> 400, nichts gespeichert ({s})", s == 400 and row(nb) == b0 and row(na) == a0, (s, str(d)[:300]))
    b0 = row(nb)
    s, d = save(nb, tog(4, k([P("x", "y" * 2_100_000)])), A, hdr=SYNC)
    ok(f"4288 boese Eingabe: riesiger Kopie-Inhalt -> 413, nichts gespeichert ({s})", s == 413 and row(nb) == b0, (s, str(d)[:300]))


def schluessel():
    keep = auth.settings(fresh=True).get("api")
    auth.save_setting("api", {"enabled": True, "mcp": True, "rate": 1000, "rate_write": 1000})
    time.sleep(5.6)
    try:
        s, d = req("POST", "/api/notes", A, {"title": "4288 Wurzel"})
        nr = d["id"]
        na, sid = original(4, name="r")
        nb = kopie_seite(sid, 5)
        for n in (na, nb):
            s, d = req("POST", f"/api/notes/{n}/move", A, {"parent_id": nr})
        s, d = req("POST", "/api/notes", A, {"title": "4288 aussen", "kind": "database"})
        aussen = d["id"]
        hdr = {}
        for name, extra in (("mit roots", {"roots": [nr]}), ("ohne roots", {})):
            s, d = req("POST", "/api/account/api-tokens", A, dict({"name": "sv-" + name, "scopes": ["read:pages", "write:pages"]}, **extra))
            hdr[name] = {"Authorization": "Bearer " + d["token"]}
        for name, h in hdr.items():
            s, g = req("GET", f"/api/v1/pages/{nb}", None, hdr=h)
            bl = g["blocks"]
            leaf([bl[1]])["data"]["text"] = "Schluessel " + name
            s, d = req("PATCH", f"/api/v1/pages/{nb}", None, {"rev": g["rev"], "blocks": bl}, hdr=h)
            ok(f"4288 Schluessel {name}: Seite mit tiefer Kopie zurueckschreiben ({s})",
               s == 200 and leaf(stored(na))["data"]["text"] == "Schluessel " + name, (s, d))
        # Widget mit fremder Quelle tief im Kopie-Inhalt: nichts ungeprueft
        s, g = req("GET", f"/api/v1/pages/{nb}", None, hdr=hdr["mit roots"])
        bl = g["blocks"]
        x = leaf([bl[1]])
        x.clear()
        x.update({"id": "rx", "type": "widget", "data": {"kind": "metric", "cfg": {"db": aussen, "agg": "count"}}})
        a0, b0 = row(na), row(nb)
        s, d = req("PATCH", f"/api/v1/pages/{nb}", None, {"rev": g["rev"], "blocks": bl}, hdr=hdr["mit roots"])
        ok(f"4288 roots: fremde Widget-Quelle tief in der Kopie -> 403, nichts gespeichert ({s})",
           s == 403 and row(na) == a0 and row(nb) == b0, (s, d))
    finally:
        auth.save_setting("api", keep or {})


def merge_tiefe():
    """Die Zusammenfuehrung schneidet nichts still ab."""
    from saga import merge

    def doc(n, text):
        return {"blocks": tog(n, [{"id": "m", "type": "paragraph", "data": {"text": text}}])}
    out, _ = merge.merge_doc(doc(16, "a"), doc(16, "b"), doc(16, "a"))
    ok("4288 merge: 16 Ebenen bleiben vollstaendig", leaf(out["blocks"])["data"]["text"] == "b", out)
    try:
        merge.merge_doc(doc(20, "a"), doc(20, "b"), doc(20, "a"))
        zu = False
    except ValueError:
        zu = True
    ok("4288 merge: tiefer als erlaubt -> Fehler statt still abschneiden", zu)


def kopie_im_original():
    """Kopie in einem tiefen Original, ihr eigenes Original ist ebenfalls tief: speichern und im Verbund lesen."""
    from saga import federation
    liste = {"id": "li", "type": "list", "data": {"style": "unordered", "items": [
        {"content": "punkt-eins", "items": [{"content": "punkt-zwei", "items": []}]}]}}
    for aussen, innen in ((5, 7), (6, 6), (6, 7)):
        name = f"4288 Kopie im Original {aussen}/{innen}"
        ni = page(name + " innen", [{"id": "is", "type": "synced", "data": {"blocks": tog(innen, [liste], "i")}}])
        with connect() as c:
            sid = c.execute("SELECT sid FROM synced_block WHERE note_id=?", (ni,)).fetchone()[0]
        na = page(name + " aussen", [P("w", "wichtig"), {"id": "as", "type": "synced", "data": {
            "blocks": tog(aussen, [{"id": "k", "type": "synced", "data": {"sid": sid}}], "a")}}])
        body, vorher, orig = get(na, A)["body"], row(na)[1], row(ni)[1]
        s, d = save(na, blocks(get(na, A)), A, hdr=SYNC)
        ok(f"{name}: unveraendert zurueckspeichern geht ({s}), nichts geht verloren", s == 200 and row(ni)[1] == orig
           and "wichtig" in row(na)[1] and sid in row(na)[1] and len(row(na)[1]) >= len(vorher) - 40, (s, d))
        out = federation._clean_remote_body(body, "blocks")
        ok(f"{name}: im Verbund nicht leer", "wichtig" in out and "punkt-zwei" in out, out[:200])
    from saga import pages
    try:
        pages.clean_blocks('{"blocks":' + "[" * 60000 + "]" * 60000 + "}", kopien=True)
        got = "angenommen"
    except Exception as ex:  # noqa: BLE001
        got = type(ex).__name__
    ok("4288 60000 Klammern: abgelehnt statt Serverfehler", got == "ValueError", got)


def lesewege():
    """Veroeffentlichen, Foederation und Zusammenfuehren lassen den Inhalt tiefer Kopien nicht still weg."""
    from saga import federation
    na, sid = original(4, name="p")
    nb = kopie_seite(sid, 5)
    req("PUT", "/api/account/public-name", A, {"name": "sv" + secrets.token_hex(3)})
    s, d = req("PUT", f"/api/notes/{nb}/publish", A, {})
    s2, html = req("GET", sb.urllib.parse.urlparse(d.get("url") or "").path, None, raw=True)
    ok(f"4288 veroeffentlicht: Inhalt der tiefen Kopie erscheint ({s}/{s2})", s2 == 200 and "innen" in html, (s, d))
    punkte = {"id": "li", "type": "list", "data": {"style": "unordered", "items": [
        {"content": "punkt-eins", "items": [{"content": "punkt-zwei", "items": []}]}]}}
    ln = page("4302 Liste Original", [{"id": "ls", "type": "synced", "data": {"blocks": tog(7, [punkte], "l")}}])
    with connect() as c:
        lsid = c.execute("SELECT sid FROM synced_block WHERE note_id=?", (ln,)).fetchone()[0]
    lk = kopie_seite(lsid, 5)
    s, d = req("PUT", f"/api/notes/{lk}/publish", A, {})
    s2, html = req("GET", sb.urllib.parse.urlparse(d.get("url") or "").path, None, raw=True)
    ok(f"4302 veroeffentlicht: Listenpunkte in der tiefen Kopie erscheinen ({s}/{s2})",
       s2 == 200 and "punkt-eins" in html and "punkt-zwei" in html, (s, s2))
    body = get(nb, A)["body"]
    out = federation._clean_remote_body(body, "blocks")
    ok("4288 Foederation: Bereinigung fremder Seiten behaelt die tiefe Kopie", '"innen"' in out, out[:300])
    out = federation._synced_in(out, 1, federation._synced_src(body))
    ok("4288 Foederation: data.src der tiefen Kopie bleibt", '"src"' in body and '"src"' in out, out[:600])
    # Gegenstelle ohne sync1: der eingesetzte Inhalt geht auch tief unten nicht mit
    d = {"body": body, "format": "blocks"}
    with connect() as c:
        federation._ext_content(c, d, {})
    ok("4288 Foederation: ohne sync1 kein Inhalt der tiefen Kopie", '"innen"' not in d["body"] and sid in d["body"], d["body"][:600])
    tief_db = json.dumps({"blocks": tog(8, [{"id": "k", "type": "synced", "data": {"sid": sid, "blocks": tog(
        6, [{"id": "db", "type": "database", "data": {"db": 5}}], "u")}}])})
    out = federation._db_blocks(tief_db, 1, True)
    ok("4288 Foederation: Datenbank-ID tief in einer Kopie wird umgesetzt", f'"db": {federation.ref(1, 5)}' in out, out[-300:])



def merge_tiefe():
    """Die Zusammenfuehrung schneidet nichts still ab."""
    from saga import merge

    def doc(n, text):
        return {"blocks": tog(n, [{"id": "m", "type": "paragraph", "data": {"text": text}}])}
    out, _ = merge.merge_doc(doc(16, "a"), doc(16, "b"), doc(16, "a"))
    ok("4288 merge: 16 Ebenen bleiben vollstaendig", leaf(out["blocks"])["data"]["text"] == "b", out)
    try:
        merge.merge_doc(doc(20, "a"), doc(20, "b"), doc(20, "a"))
        zu = False
    except ValueError:
        zu = True
    ok("4288 merge: tiefer als erlaubt -> Fehler statt still abschneiden", zu)


def cleanup():
    """Nur die in diesem Lauf angelegten Konten."""
    from saga.userdata import delete_user_data
    for u in (A,):
        delete_user_data(u, drop_user=True)
        with connect() as c, c:
            c.execute("DELETE FROM note WHERE uid=?", (u,))
            c.execute("DELETE FROM synced_block WHERE owner=?", (u,))


def main():
    from saga.i18n import set_lang
    set_lang("de")
    auth.create_user(A, "Tief-Pass-1234", "Tina Tief")
    time.sleep(5.6)
    try:
        for teil in (speichern, original_grenze, echte_tiefe, schluessel, merge_tiefe, kopie_im_original, lesewege):
            try:
                teil()
            except Exception:
                import traceback
                traceback.print_exc()
                sb.res.append(False)
    finally:
        cleanup()


if __name__ == "__main__":
    main()
    print(f"\nSYNCED_TIEF {sum(sb.res)}/{len(sb.res)}", "- ALLES GRUEN" if sb.res and all(sb.res) else "- FEHLER")
    sys.exit(0 if sb.res and all(sb.res) else 1)
