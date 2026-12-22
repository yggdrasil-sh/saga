"""4330: synchronisierter Block in einem Ausklappblock bzw. in Spalten INNERHALB eines synchronisierten Blocks. Wer neben
oder in der Kopie tippt, darf weder im aeusseren noch im inneren Original Inhalt verlieren.
Konten 'si-<16 hex>', raeumt auf. Umgebung wie tests/synced_blocks.py (HK_TEST_BASE, BASE_URL, SESSION_SECRET)."""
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

ok, req, P, save, get, blocks, stored, synced_of, handle = (sb.ok, sb.req, sb.P, sb.save, sb.get, sb.blocks, sb.stored,
                                                            sb.synced_of, sb.handle)
SYNC = sb.SYNC
A, B, C = ("si-" + secrets.token_hex(8) for _ in range(3))     # A Eigentuemerin, B bearbeitet A, C nur lesend


def page(title, bl, u=A):
    s, d = req("POST", "/api/notes", u, {"title": title})
    s2, d2 = save(d["id"], bl, u, hdr=SYNC)
    assert s2 == 200, (s2, d2)
    return d["id"]


def teilen(nid, u, rolle):
    s, d = req("PUT", f"/api/notes/{nid}/shares", A, {"type": "user", "target": handle(u), "role": rolle})
    assert s == 200, (s, d)


def doc(nid):
    return stored(nid)


def alle(bl):
    for x in bl:
        yield x
        d = x.get("data") or {}
        yield from alle(d.get("blocks") or [])
        for col in d.get("cols") or []:
            yield from alle(col.get("blocks") or [])


def finde(bl, bid):
    return next((x for x in alle(bl) if x.get("id") == bid), None)


def S(bid, sid, bl=None):
    return {"id": bid, "type": "synced", "data": dict({"sid": sid}, **({} if bl is None else {"blocks": bl}))}


def sid_neu():
    return secrets.token_hex(8)


def huelle(lage, inneres):
    if lage == "Ausklappblock":
        return [{"id": "t1", "type": "toggle", "data": {"title": "Klappe", "blocks": [inneres, P("d1", "daneben")]}}]
    if lage == "zwei Ausklappbloecke":
        return [{"id": "t0", "type": "toggle", "data": {"title": "aussen", "blocks": huelle("Ausklappblock", inneres)}}]
    if lage == "Spalten":
        return [{"id": "sp", "type": "columns", "data": {"cols": [{"blocks": [inneres]}, {"blocks": [P("d1", "daneben")]}]}}]
    return [inneres, P("d1", "daneben")]


def aufbau(name, lage, heim, kopie_in=None):
    """Seite A mit innerem Block, der dann samt Huelle selbst synchronisiert wird (wie "Als synchronisierten Block kopieren").
    heim "selbe": inneres Original auf A; "dritte": auf Seite D, A hat nur den Verweis. -> (na, nd, s1, s2, nb)"""
    s1, s2 = sid_neu(), sid_neu()
    inhalt = [P("x1", "INNERER TEXT"), P("x2", "noch eine Zeile")]
    nd = page(f"4330 {name} D", [S("od", s2, inhalt)]) if heim == "dritte" else None
    innen = S("o2", s2, None if heim == "dritte" else inhalt)
    na = page(f"4330 {name} A", [P("vor", "Vorspann")] + huelle(lage, innen))
    d = get(na, A)
    bl = blocks(d)
    s, e = save(na, [bl[0], S("o1", s1, bl[1:]), P("nach", "Nachspann")], A, rev=d["rev"], hdr=SYNC)
    assert s == 200, (s, e)
    teilen(na, B, "edit")
    teilen(na, C, "view")
    k = S("k", s1)
    if kopie_in == "Spalte":
        k = {"id": "ks", "type": "columns", "data": {"cols": [{"blocks": [k]}, {"blocks": [P("r", "rechts")]}]}}
    elif kopie_in == "Ausklappblock":
        k = {"id": "kt", "type": "toggle", "data": {"title": "Kopie", "blocks": [k]}}
    nb = page(f"4330 {name} Kopie", [P("s", "Seite"), k], u=B)
    return na, nd, s1, s2, nb


def tippen(nb, s1, fn, u=B):
    """Seite mit der Kopie lesen, fn(Inhalt der Kopie, Seite), speichern wie das Web."""
    d = get(nb, u)
    bl = blocks(d)
    fn(next(x for x in alle(bl) if x["type"] == "synced" and x["data"].get("sid") == s1)["data"]["blocks"], bl)
    s, e = save(nb, bl, u, rev=d["rev"], hdr=SYNC)
    assert s == 200, (s, e)
    return (e.get("synced") or {}).get(s1)


def setze(bid, text):
    return lambda kopie, seite: finde(kopie, bid)["data"].update(text=text)


def neben(kopie, seite):
    seite[0]["data"]["text"] += " getippt"


def gleich(name, nid, vorher, aendern=None):
    """Block fuer Block: gespeicherter Stand == vorher, bis auf die Texte in aendern {id: text}."""
    soll = json.loads(json.dumps(vorher))
    for bid, text in (aendern or {}).items():
        finde(soll, bid)["data"]["text"] = text
    ist = doc(nid)
    ok(f"4330 {name}", ist == soll, {"soll": soll, "ist": ist})
    return ist


def faelle():
    # Spalten in synchronisierten Bloecken und Ausklappbloecken loest der Server beim Speichern auf - die Lage "Spalten"
    # belegt nur, dass dabei nichts verloren geht; die Kopie selbst darf in einer Spalte stehen
    lagen = [(x, None) for x in ("flach", "Ausklappblock", "zwei Ausklappbloecke", "Spalten")]
    lagen += [("Ausklappblock", "Spalte"), ("Ausklappblock", "Ausklappblock")]
    for lage, kopie_in in lagen:
        for heim in ("selbe", "dritte"):
            n = f"{lage}, inneres Original {heim}" + (f", Kopie in {kopie_in}" if kopie_in else "")
            na, nd, s1, s2, nb = aufbau(n, lage, heim, kopie_in)
            tief = lage not in ("flach", "Spalten")
            a0, d0 = doc(na), doc(nd) if nd else None
            if lage == "Spalten":
                ok(f"4330 {n}: Spalten aufgeloest", not any(x["type"] == "columns" for x in alle(a0))
                   and (heim == "dritte" or "INNERER TEXT" in json.dumps(a0)), a0)
            if tief:
                ok(f"4330 {n}: Ausgangslage mit innerem Block", finde(a0, "o2") is not None
                   and (heim == "dritte") == ("blocks" not in finde(a0, "o2")["data"]), a0)
                ok(f"4330 {n}: Text steht im Original", "INNERER TEXT" in json.dumps(a0 if heim == "selbe" else d0), a0)
            s = tippen(nb, s1, neben)
            gleich(f"{n}: neben der Kopie getippt ({s}), aeusseres Original unveraendert", na, a0)
            if nd:
                gleich(f"{n}: neben der Kopie getippt, inneres Original unveraendert", nd, d0)
            k = [x for x in alle(stored(nb)) if x["type"] == "synced"]
            ok(f"4330 {n}: in der Kopie-Seite nur der Verweis", len(k) == 1 and k[0]["data"] == {"sid": s1}, stored(nb))
            s = tippen(nb, s1, setze("d1", "daneben neu"))
            a1 = gleich(f"{n}: in der Kopie getippt ({s}), nur dieser Block neu", na, a0, {"d1": "daneben neu"})
            if nd:
                gleich(f"{n}: in der Kopie getippt, inneres Original unveraendert", nd, d0)
            if not tief:
                continue
            if heim == "selbe":
                s = tippen(nb, s1, setze("x1", "INNEN geaendert"))
                a2 = gleich(f"{n}: im inneren Block der Kopie getippt ({s}), inneres Original hat es", na, a1, {"x1": "INNEN geaendert"})
                s = tippen(nb, s1, lambda k, seite: finde(k, "o2")["data"].pop("blocks"))
                gleich(f"{n}: innerer Block ohne Inhalt geschickt ({s}), Inhalt bleibt", na, a2)
                nk = page(f"4330 {n} zweite Kopie", [S("k2", s2)])
                got = synced_of(blocks(get(nk, A)), s2)["data"].get("blocks")
                ok(f"4330 {n}: Kopie des inneren Blocks zeigt den neuen Text", got and got[0]["data"]["text"] == "INNEN geaendert", got)
            else:
                s = tippen(nb, s1, lambda k, seite: finde(k, "o2")["data"].update(blocks=[P("x1", "untergeschoben")]))
                gleich(f"{n}: Inhalt fuer den Verweis mitgeschickt ({s}), nichts davon in A", na, a1)
                gleich(f"{n}: auch nichts auf der dritten Seite", nd, d0)


def beschaedigt():
    """Schon beschaedigt (innen nur {sid}, Heimat dieselbe Seite): nichts wird schlimmer."""
    na, _, s1, s2, nb = aufbau("beschaedigt", "Ausklappblock", "selbe")
    d = {"blocks": stored(na)}
    finde(d["blocks"], "o2")["data"].pop("blocks")
    with connect() as c, c:
        c.execute("UPDATE note SET body=? WHERE id=?", (json.dumps(d), na))
    a0 = doc(na)
    s = tippen(nb, s1, neben)
    gleich(f"beschaedigtes Original, neben der Kopie getippt ({s})", na, a0)
    s = tippen(nb, s1, setze("d1", "daneben neu"))
    gleich(f"beschaedigtes Original, in der Kopie getippt ({s})", na, a0, {"d1": "daneben neu"})
    with connect() as c:
        r = c.execute("SELECT content, gone_at FROM synced_block WHERE sid=?", (s2,)).fetchone()
    ok("4330 beschaedigt: zwischengespeicherter Inhalt des inneren Blocks noch da", "INNERER TEXT" in r[0] and r[1] is None, r)


def rechte():
    geheim = "GEHEIM-" + secrets.token_hex(4)
    s3 = sid_neu()
    ne = page("4330 rechte nur A", [S("oe", s3, [P("g1", geheim)])])
    na, nd, s1, s2, nb = aufbau("rechte", "Ausklappblock", "dritte")
    a0, d0, e0 = doc(na), doc(nd), doc(ne)
    s, d = req("GET", f"/api/notes/{nb}", B)
    ok("4330 Rechte: inneres Original ohne Zugriff erscheint nicht in der Kopie", "INNERER TEXT" not in json.dumps(d), d)

    def schmuggeln(k, seite):
        finde(k, "t1")["data"]["blocks"].append(S("boese", s3))
    s = tippen(nb, s1, schmuggeln)
    ok(f"4330 Rechte: Verweis auf fremdes Original ohne Leserecht kommt nicht ins Original ({s})", s3 not in json.dumps(doc(na)), doc(na))
    gleich("Rechte: aeusseres Original sonst unveraendert", na, a0)
    gleich("Rechte: fremdes Original unveraendert", ne, e0)

    def schreiben(k, seite):
        finde(k, "o2")["data"]["blocks"] = [P("x1", "ueberschrieben")]
    tippen(nb, s1, schreiben)
    gleich("Rechte: inneres Original ohne Zugriff nicht beschreibbar", nd, d0)
    nc = page("4330 rechte lesend", [P("s", "Seite"), S("k", s1)], u=C)
    s = tippen(nc, s1, setze("d1", "von C"), u=C)
    ok(f"4330 Rechte: nur lesend -> denied ({s})", s == "denied", s)
    gleich("Rechte: nur lesend aendert nichts", na, a0)


def hineingeschnitten():
    """Ein eigenes Original aus der Kopie-Seite in den Inhalt der Kopie verschoben: sein Inhalt geht mit."""
    na, _, s1, _, nb = aufbau("geschnitten", "Ausklappblock", "selbe")
    s4 = sid_neu()
    d = get(nb, B)
    s, e = save(nb, blocks(d) + [S("o4", s4, [P("y1", "MITGENOMMEN")])], B, rev=d["rev"], hdr=SYNC)
    assert s == 200, (s, e)

    def rein(k, seite):
        x = next(b for b in seite if b["id"] == "o4")
        seite.remove(x)
        finde(k, "t1")["data"]["blocks"].append(x)
    s = tippen(nb, s1, rein)
    ok(f"4330 eigenes Original in die Kopie verschoben: Inhalt liegt im Original ({s})", "MITGENOMMEN" in json.dumps(doc(na)), doc(na))


def main():
    from saga.i18n import set_lang
    set_lang("de")
    keep = auth.settings(fresh=True).get("share_enabled")
    auth.save_setting("share_enabled", True)
    for u, n in ((A, "Ines"), (B, "Jonas"), (C, "Kira")):
        auth.create_user(u, "Innen-Pass-1234", n + " Innen")
    time.sleep(5.6)
    try:
        for teil in (faelle, beschaedigt, rechte, hineingeschnitten):
            try:
                teil()
            except Exception:
                import traceback
                traceback.print_exc()
                sb.res.append(False)
    finally:
        from saga.userdata import delete_user_data
        for u in (A, B, C):
            delete_user_data(u, drop_user=True)
            with connect() as c, c:
                c.execute("DELETE FROM note WHERE uid=?", (u,))
                c.execute("DELETE FROM synced_block WHERE owner=?", (u,))
        auth.save_setting("share_enabled", keep)


if __name__ == "__main__":
    main()
    print(f"\nSYNCED_INNEN {sum(sb.res)}/{len(sb.res)}", "- ALLES GRUEN" if sb.res and all(sb.res) else "- FEHLER")
    sys.exit(0 if sb.res and all(sb.res) else 1)
