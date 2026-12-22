"""4290: Speichern mit merge: 1 bei veraltetem Stand uebernimmt die Bearbeitung in der Kopie eines synchronisierten
Blocks. Konten 'sk-<16 hex>', raeumt auf.
Geprueft: Seite inzwischen geaendert (a), dazu das Original an anderer Stelle (b) bzw. im selben Block (c, Konfliktblock,
nichts still ueberschrieben), Basis "sent" nach einem zusammengefuehrten Speichern (d), "bases" je Block (e) - dabei
verschwindet kein unveraenderter Block des Originals -, Kopie inzwischen von der Seite entfernt (f).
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
SYNC = sb.SYNC
A = "sk-" + secrets.token_hex(8)


def patch(nid, bl, rev, **extra):
    b = dict({"body": json.dumps({"blocks": bl}), "format": "blocks", "rev": rev, "merge": 1}, **extra)
    return req("PATCH", f"/api/notes/{nid}", A, b, hdr=SYNC)


def page(title, bl):
    s, d = req("POST", "/api/notes", A, {"title": title})
    nid = d["id"]
    s, d = save(nid, bl, A, hdr=SYNC)
    assert s == 200, (s, d)
    return nid


def aufbau(name):
    """Original mit zwei Bloecken, Seite mit Kopie. -> (original, sid, seite, gelesene Bloecke, rev)"""
    na = page(f"4290 {name} Original", [{"id": "o", "type": "synced", "data": {"blocks": [P("i1", "eins"), P("i2", "zwei")]}}])
    sid = synced_of(stored(na))["data"]["sid"]
    nb = page(f"4290 {name} Kopie", [P("s", "Seite"), {"id": "k", "type": "synced", "data": {"sid": sid}}])
    d = get(nb, A)
    return na, sid, nb, blocks(d), d["rev"]


def woanders(nid, text="von woanders"):
    """Jemand anderes aendert die Seite (ohne die Kopie anzufassen)."""
    d = get(nid, A)
    s, x = save(nid, blocks(d) + [P("w" + secrets.token_hex(3), text)], A, rev=d["rev"], hdr=SYNC)
    assert s == 200, (s, x)


def original_aendern(na, bid, text):
    d = get(na, A)
    bl = blocks(d)
    for x in bl[0]["data"]["blocks"]:
        if x["id"] == bid:
            x["data"]["text"] = text
    s, x = save(na, bl, A, rev=d["rev"], hdr=SYNC)
    assert s == 200, (s, x)


def inhalt(na):
    return [x["data"]["text"] for x in synced_of(stored(na))["data"]["blocks"]]


def tippen(bl, i, text):
    synced_of(bl)["data"]["blocks"][i]["data"]["text"] = text


def run():
    na, sid, nb, bl, rev = aufbau("a")
    woanders(nb)
    tippen(bl, 0, "eins getippt")
    s, d = patch(nb, bl, rev)
    ok(f"4290 a: Bearbeitung in der Kopie steht im Original ({s}, {d.get('synced')})",
       s == 200 and d.get("synced") == {sid: "ok"} and inhalt(na) == ["eins getippt", "zwei"], (s, d, inhalt(na)))
    ok("4290 a: Seite zusammengefuehrt, Kopie ohne Inhalt gespeichert",
       "von woanders" in json.dumps(stored(nb)) and synced_of(stored(nb))["data"] == {"sid": sid}, stored(nb))
    ok("4290 a: Antwort traegt den neuen Inhalt der Kopie", '"eins getippt"' in d.get("body", "").replace("'", '"'), d.get("body"))

    na, sid, nb, bl, rev = aufbau("b")
    original_aendern(na, "i2", "zwei im Original")
    woanders(nb)
    tippen(bl, 0, "eins getippt")
    s, d = patch(nb, bl, rev)
    ok(f"4290 b: Original an anderer Stelle geaendert -> beides da ({s}, {d.get('synced')})",
       s == 200 and inhalt(na) == ["eins getippt", "zwei im Original"], (s, d, inhalt(na)))

    na, sid, nb, bl, rev = aufbau("c")
    original_aendern(na, "i1", "eins im Original")
    woanders(nb)
    tippen(bl, 0, "eins getippt")
    s, d = patch(nb, bl, rev)
    ok(f"4290 c: selber Block beidseitig -> beide Fassungen, gemeldet ({s}, {d.get('synced')})",
       s == 200 and d.get("synced") == {sid: "merged"} and {"eins im Original", "eins getippt", "zwei"} <= set(inhalt(na)),
       (s, d, inhalt(na)))

    for name, extra in (("d", lambda r: {"base": "sent"}), ("e", lambda r: {"base": "sent", "bases": {"i1": r, "i2": r}})):
        na, sid, nb, bl, rev = aufbau(name)
        woanders(nb)
        tippen(bl, 0, "erste Runde")
        s, d = patch(nb, bl, rev)
        r1, src = d.get("rev"), (d.get("synced_rev") or {}).get(sid)
        ok(f"4290 {name}: erstes Speichern zusammengefuehrt ({s})", s == 200 and inhalt(na) == ["erste Runde", "zwei"], (s, d, inhalt(na)))
        woanders(nb, "noch einmal woanders")
        if src is not None:
            synced_of(bl)["data"]["src"]["rev"] = src
        tippen(bl, 0, "zweite Runde")
        s, d = patch(nb, bl, r1, **extra(r1))
        ok(f"4290 {name}: {'Basis sent' if name == 'd' else 'bases je Block'}: unveraenderter Block bleibt im Original ({s}, {d.get('synced')})",
           s == 200 and inhalt(na) == ["zweite Runde", "zwei"], (s, d, inhalt(na)))
        ok(f"4290 {name}: beide Aenderungen der Seite bleiben",
           {"von woanders", "noch einmal woanders"} <= {x["data"].get("text") for x in stored(nb)}, stored(nb))

    na, sid, nb, bl, rev = aufbau("f")
    s, x = save(nb, [P("s", "Seite")], A, rev=rev, hdr=SYNC)
    tippen(bl, 0, "getippt trotz Entfernen")
    s, d = patch(nb, bl, rev)
    ok(f"4290 f: Kopie inzwischen entfernt, hier bearbeitet -> Kopie wieder da, Original vollstaendig ({s}, {d.get('synced')})",
       s == 200 and synced_of(stored(nb)) is not None and inhalt(na) == ["getippt trotz Entfernen", "zwei"], (s, d, inhalt(na)))


def tief(bl):
    """Der synced-Block, auch in einem Ausklappblock."""
    for x in bl:
        if x.get("type") == "synced":
            return x
        y = tief(x.get("data", {}).get("blocks") or [])
        if y:
            return y
    return None


def entfernt_bearbeitet():
    """N1: Kopie anderswo entfernt, hier bearbeitet - das Original behaelt auch alle nicht angefassten Bloecke."""
    for name, huelle, weg, sent in (("direkt, Basis sent", False, "k", True), ("direkt, Basis gespeichert", False, "k", False),
                                    ("Ausklappblock, Basis sent", True, "t", True), ("nur Kopie aus Ausklappblock", True, "k", True)):
        na = page(f"4290 {name} Original", [{"id": "o", "type": "synced", "data": {"blocks": [
            P("i1", "eins"), P("i2", "zwei"), {"id": "a", "type": "toggle", "data": {"title": "Titel", "blocks": [P("i3", "drei")]}}]}}])
        sid = synced_of(stored(na))["data"]["sid"]
        kopie = {"id": "k", "type": "synced", "data": {"sid": sid}}
        nb = page(f"4290 {name} Kopie", [P("s", "Seite"), {"id": "t", "type": "toggle", "data": {"title": "h", "blocks": [kopie]}}
                                        if huelle else kopie])
        d = get(nb, A)
        bl, rev = blocks(d), d["rev"]
        woanders(nb)
        tief(bl)["data"]["blocks"][0]["data"]["text"] = "erste Runde"
        s, d = patch(nb, bl, rev)
        r1, src = d.get("rev"), (d.get("synced_rev") or {}).get(sid)
        if src is not None:
            tief(bl)["data"]["src"]["rev"] = src
        d2 = get(nb, A)
        rest = blocks(d2)
        if weg == "k" and huelle:
            next(x for x in rest if x["id"] == "t")["data"]["blocks"] = []
        else:
            rest = [x for x in rest if x["id"] != weg]
        s, x = save(nb, rest, A, rev=d2["rev"], hdr=SYNC)
        assert s == 200, (s, x)
        tief(bl)["data"]["blocks"][0]["data"]["text"] = "zweite Runde"
        s, d = patch(nb, bl, r1 if sent else rev, **({"base": "sent"} if sent else {}))
        o = synced_of(stored(na))["data"]["blocks"]
        texte = json.dumps(o, ensure_ascii=False)
        ok(f"N1 {name}: Original vollstaendig, Eingabe uebernommen ({s}, {d.get('synced')})",
           s == 200 and all(w in texte for w in ('"zweite Runde"', '"zwei"', '"Titel"', '"drei"')), (s, d, o))
        ok(f"N1 {name}: Kopie steht wieder auf der Seite", tief(stored(nb)) is not None, stored(nb))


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
    auth.create_user(A, "Merge-Pass-1234", "Mia Merge")
    time.sleep(5.6)
    try:
        run()
        entfernt_bearbeitet()
    except Exception:
        import traceback
        traceback.print_exc()
        sb.res.append(False)
    finally:
        cleanup()


if __name__ == "__main__":
    main()
    print(f"\nSYNCED_MERGE_KOPIE {sum(sb.res)}/{len(sb.res)}", "- ALLES GRUEN" if sb.res and all(sb.res) else "- FEHLER")
    sys.exit(0 if sb.res and all(sb.res) else 1)
