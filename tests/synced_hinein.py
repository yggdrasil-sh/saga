"""4341: ein Original wird ausgeschnitten und in den Inhalt einer Kopie eingefuegt - es liegt dann in einem Original
einer anderen Person. Die Eintragung geht mit; deren Eigentuemerin sieht und behaelt den Text, ohne die alte Seite zu
sehen. Niemand eignet sich mit sid und erfundenem Inhalt ein fremdes Original an.
Konten 'sh-<16 hex>', raeumt auf. Umgebung wie tests/synced_blocks.py (HK_TEST_BASE, BASE_URL, SESSION_SECRET)."""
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
A, B, C = ("sh-" + secrets.token_hex(8) for _ in range(3))     # A Eigentuemerin, B bearbeitet ihre Seite, C unbeteiligt


def page(title, bl, u):
    s, d = req("POST", "/api/notes", u, {"title": title})
    s2, d2 = save(d["id"], bl, u, hdr=SYNC)
    assert s2 == 200, (s2, d2)
    return d["id"]


def S(bid, sid, bl=None):
    return {"id": bid, "type": "synced", "data": dict({"sid": sid}, **({} if bl is None else {"blocks": bl}))}


def toggle(bid, kinder):
    return {"id": bid, "type": "toggle", "data": {"title": "Klappe", "blocks": kinder}}


def alle(bl):
    for x in bl:
        yield x
        d = x.get("data") or {}
        yield from alle(d.get("blocks") or [])
        for col in d.get("cols") or []:
            yield from alle(col.get("blocks") or [])


def finde(bl, bid):
    return next((x for x in alle(bl) if x.get("id") == bid), None)


def text(nid):
    return json.dumps(stored(nid))


def eintrag(sid):
    with connect() as c:
        r = c.execute("SELECT note_id, owner, gone_at, content FROM synced_block WHERE sid=?", (sid,)).fetchone()
    return tuple(r) if r else None


def aufbau(name):
    s1 = secrets.token_hex(8)
    na = page(f"4341 {name} A", [S("o1", s1, [toggle("t1", [P("d1", "daneben")])])], A)
    s, d = req("PUT", f"/api/notes/{na}/shares", A, {"type": "user", "target": handle(B), "role": "edit"})
    assert s == 200, (s, d)
    nb = page(f"4341 {name} B", [P("s", "Seite"), S("k", s1)], B)
    return na, s1, nb


def speichern(nid, u, fn):
    d = get(nid, u)
    bl = blocks(d)
    fn(bl)
    s, e = save(nid, bl, u, rev=d["rev"], hdr=SYNC)
    assert s == 200, (s, e)
    return e


def a_speichert(na):
    """A liest die eigene Seite und speichert, was sie bekommen hat, mit einer Kleinigkeit."""
    speichern(na, A, lambda bl: bl.append(P("a" + secrets.token_hex(3), "von A")))


def hinein():
    for wo in ("Ausklappblock", "oberste Ebene"):
        na, s1, nb = aufbau(wo)
        s4 = secrets.token_hex(8)
        speichern(nb, B, lambda bl: bl.append(S("o4", s4, [P("y1", "MITGENOMMEN")])))

        def rein(bl):
            x = next(b for b in bl if b["id"] == "o4")
            bl.remove(x)
            inhalt = synced_of(bl, s1)["data"]["blocks"]
            (finde(inhalt, "t1")["data"]["blocks"] if wo == "Ausklappblock" else inhalt).append(x)
        speichern(nb, B, rein)
        ok(f"4341 {wo}: Text liegt im Original von A", "MITGENOMMEN" in text(na), stored(na))
        d = get(na, A)
        ok(f"4341 {wo}: A sieht den Text im eigenen Original", "MITGENOMMEN" in d["body"], d["body"])
        if wo == "Ausklappblock":
            e = eintrag(s4)
            ok(f"4341 {wo}: Eintragung liegt bei A", e[:3] == (na, A, None), (e, na, nb))
        a_speichert(na)
        ok(f"4341 {wo}: nach dem Speichern von A ist der Text noch da", "MITGENOMMEN" in text(na), stored(na))


def altbestand():
    """Stand von vor dem Update: Inhalt in A, Eintragung noch auf der Seite von B und als geloescht."""
    na, s1, nb = aufbau("Altbestand")
    s4 = secrets.token_hex(8)
    speichern(nb, B, lambda bl: bl.append(S("o4", s4, [P("y1", "ALTBESTAND")])))
    d = {"blocks": stored(na)}
    finde(d["blocks"], "t1")["data"]["blocks"].append(S("o4", s4, [P("y1", "ALTBESTAND")]))
    with connect() as c, c:
        c.execute("UPDATE note SET body=? WHERE id=?", (json.dumps(d), na))
    speichern(nb, B, lambda bl: bl.remove(synced_of(bl, s4)))
    got = get(na, A)["body"]
    ok("4341 Altbestand: A sieht den fremden Block zunaechst nicht", "ALTBESTAND" not in got, got)
    a_speichert(na)
    ok("4341 Altbestand: A behaelt den Text beim Speichern", "ALTBESTAND" in text(na), stored(na))
    e, neu = eintrag(s4), synced_of(stored(na), s1)["data"]["blocks"]
    sid = [x for x in alle(neu) if x.get("type") == "synced"][0]["data"]["sid"]
    e2 = eintrag(sid)
    ok("4341 Altbestand: A fuehrt ein eigenes Original, B's Eintragung bleibt", sid != s4 and e[:2] == (nb, B) and e[2]
       and e2[:3] == (na, A, None) and "ALTBESTAND" in get(na, A)["body"], (sid, e, e2))


def aneignen():
    for weg in ("vorhanden", "ausgeschnitten"):
        s5 = secrets.token_hex(8)
        nc = page(f"4341 {weg} C", [S("o5", s5, [P("g1", "GEHEIM VON C")])], C)
        if weg == "ausgeschnitten":
            speichern(nc, C, lambda bl: bl.remove(synced_of(bl)))
        vorher = eintrag(s5)
        na, s1, nb = aufbau(f"aneignen {weg}")
        boese = S("boese", s5, [P("g1", "ERFUNDEN")])
        speichern(nb, B, lambda bl: finde(synced_of(bl, s1)["data"]["blocks"], "t1")["data"]["blocks"].append(dict(boese)))
        ok(f"4341 {weg}, ueber die Kopie: nichts Erfundenes im Original, Eintragung unveraendert",
           "ERFUNDEN" not in text(na) and eintrag(s5) == vorher, (stored(na), eintrag(s5)))
        speichern(na, B, lambda bl: bl.append(json.loads(json.dumps(boese))))
        ok(f"4341 {weg}, direkt auf der Seite: nichts Erfundenes, Eintragung unveraendert",
           "ERFUNDEN" not in text(na) and eintrag(s5) == vorher, (stored(na), eintrag(s5)))
        a_speichert(na)
        ok(f"4341 {weg}: auch nach dem Speichern von A unveraendert", eintrag(s5) == vorher, eintrag(s5))


def neu_innen():
    na, s1, nb = aufbau("neu innen")
    s6 = secrets.token_hex(8)
    speichern(nb, B, lambda bl: finde(synced_of(bl, s1)["data"]["blocks"], "t1")["data"]["blocks"].append(
        S("n6", s6, [P("z1", "NEU INNEN")])))
    e = eintrag(s6)
    ok("4341 neuer innerer Block: gleich bei A eingetragen", bool(e) and e[:3] == (na, A, None), e)
    nk = page("4341 neu innen Kopie", [S("k6", s6)], A)
    ok("4341 neuer innerer Block: eine Kopie zeigt ihn", "NEU INNEN" in get(nk, A)["body"], get(nk, A))


def main():
    from saga.i18n import set_lang
    set_lang("de")
    keep = auth.settings(fresh=True).get("share_enabled")
    try:
        auth.save_setting("share_enabled", True)
        for u, n in ((A, "Hanna"), (B, "Boris"), (C, "Cem")):
            auth.create_user(u, "Hinein-Pass-1234", n + " Hinein")
        time.sleep(5.6)
        for teil in (hinein, altbestand, aneignen, neu_innen):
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
    print(f"\nSYNCED_HINEIN {sum(sb.res)}/{len(sb.res)}", "- ALLES GRUEN" if sb.res and all(sb.res) else "- FEHLER")
    sys.exit(0 if sb.res and all(sb.res) else 1)
