"""4341: Das Original eines synchronisierten Blocks zieht auf eine andere Seite, eine Kopie ist noch offen. Revisionen
sind je Seite gezaehlt - der gemerkte Stand (src.rev) darf an der neuen Seite nie als aktuell gelten.
Konten 'su-<16 hex>', raeumt auf. Umgebung wie tests/synced_blocks.py (HK_TEST_BASE, BASE_URL, SESSION_SECRET)."""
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
A = "su-" + secrets.token_hex(8)


def page(title, bl):
    s, d = req("POST", "/api/notes", A, {"title": title})
    s2, d2 = save(d["id"], bl, A, hdr=SYNC)
    assert s2 == 200, (s2, d2)
    return d["id"]


def rev(nid):
    with connect() as c:
        return c.execute("SELECT rev FROM note WHERE id=?", (nid,)).fetchone()[0]


def speichern(nid, fn, n=1):
    """Seite n-mal mit einer Aenderung speichern (Revision hochzaehlen bzw. fn auf die Bloecke anwenden)."""
    for i in range(n):
        d = get(nid, A)
        bl = blocks(d)
        fn(bl, i)
        s, e = save(nid, bl, A, rev=d["rev"], hdr=SYNC)
        assert s == 200, (s, e)
    return e


def fuellen(nid, n):
    speichern(nid, lambda bl, i: bl.append(P(f"f{secrets.token_hex(3)}", "Fuelltext")), n)


def aendern(nid, bid, text):
    def f(bl, _):
        next(x for x in synced_of(bl)["data"]["blocks"] if x["id"] == bid)["data"]["text"] = text
    speichern(nid, f)


class Reiter:
    """Offener Reiter mit der Kopie. art "nur rev": schickt wie der klassische Editor nur src.rev zurueck."""

    def __init__(self, nid, sid, art):
        d = get(nid, A)
        self.nid, self.sid, self.bl, self.rev = nid, sid, blocks(d), d["rev"]
        if art == "nur rev":
            k = self.kopie()
            k["src"] = {"rev": k["src"]["rev"]}

    def kopie(self):
        return synced_of(self.bl, self.sid)["data"]

    def tippen(self, bid, text):
        next(x for x in self.kopie()["blocks"] if x["id"] == bid)["data"]["text"] = text
        s, d = req("PATCH", f"/api/notes/{self.nid}", A,
                   {"body": json.dumps({"blocks": self.bl}), "format": "blocks", "rev": self.rev, "merge": 1}, hdr=SYNC)
        assert s == 200, (s, d)
        self.rev = d["rev"]
        r = (d.get("synced_rev") or {}).get(self.sid)
        if r is not None:
            self.kopie()["src"]["rev"] = r
        return (d.get("synced") or {}).get(self.sid)


def aufbau(name, hoehe_a=6, hoehe_b=1):
    na = page(f"4341 {name} A", [{"id": "o", "type": "synced", "data": {"blocks": [P("i1", "eins"), P("i2", "zwei")]}}, P("u", "unten")])
    fuellen(na, hoehe_a)
    nb = page(f"4341 {name} B", [P("z", "Ziel")])
    fuellen(nb, hoehe_b)
    sid = synced_of(stored(na))["data"]["sid"]
    nk = page(f"4341 {name} Kopie", [P("s", "Seite"), {"id": "k", "type": "synced", "data": {"sid": sid}}])
    return na, nb, nk, sid


def verschieben(von, nach):
    bid = synced_of(stored(von))["id"]
    s, d = req("POST", f"/api/notes/{von}/blocks/move", A, {"ids": [bid], "to": nach, "rev_a": rev(von)})
    assert s == 200, (s, d)
    ok("4341 Verschieben: gemeldete Revisionen stimmen", d["rev_a"] == rev(von) and d["rev_b"] == rev(nach), (d, rev(von), rev(nach)))


def ausschneiden(von, nach):
    """Wie Ausschneiden und Einfuegen: hier weg speichern, dort mit Inhalt speichern (ohne blocks/move)."""
    x = synced_of(stored(von))
    speichern(von, lambda bl, _: bl.remove(synced_of(bl)))
    e = speichern(nach, lambda bl, _: bl.append(json.loads(json.dumps(x))))
    ok("4341 Einfuegen: gemeldete Revision ist die gespeicherte", e["rev"] == rev(nach), (e["rev"], rev(nach)))
    speichern(nach, lambda bl, _: bl.append(P("n" + secrets.token_hex(3), "danach")))     # mit dieser Revision geht es weiter


def texte(nid):
    return [x["data"].get("text") for x in synced_of(stored(nid))["data"]["blocks"]]


def pruefen(name, t, wo, fremd, basis=False):
    """Stand von vor dem Umzug: gemeldet, nichts ueberschrieben; neu geladen geht es weiter. basis: das Original liegt
    wieder auf der Seite, von der der Stand stammt - dort gibt es seine Basis, es wird zusammengefuehrt."""
    s = t.tippen("i1", "eins von mir")
    if basis:
        ok(f"4341 {name}: zurueck am alten Ort zusammengefuehrt ({s})", s == "ok" and texte(wo) == ["eins von mir", fremd], (s, texte(wo)))
        return
    ist = texte(wo)
    ok(f"4341 {name}: stale, fremde Aenderung bleibt ({s})", s == "stale" and ist == ["eins", fremd], (s, ist))
    s = Reiter(t.nid, t.sid, "nur rev").tippen("i1", "eins von mir")
    ist = texte(wo)
    ok(f"4341 {name}: neu geladen kommt die Eingabe an ({s})", s == "ok" and ist == ["eins von mir", fremd], (s, ist))


def faelle():
    for weg, umziehen in (("blocks/move", verschieben), ("ausschneiden", ausschneiden)):
        for art in ("nur rev", "ganzes src"):
            for name, ha, hb in (("Ziel aelter", 6, 1), ("Ziel juenger", 1, 8), ("gleich alt", 3, 3)):
                n = f"{weg}, {art}, {name}"
                na, nb, nk, sid = aufbau(n, ha, hb)
                t = Reiter(nk, sid, art)
                gemerkt = t.kopie()["src"]["rev"]
                umziehen(na, nb)
                ok(f"4341 {n}: Ziel liegt ueber der gemerkten Zahl", rev(nb) > gemerkt, (gemerkt, rev(nb)))
                # fremde Aenderungen am neuen Ort, bis die Zahl auch zufaellig nicht mehr passt
                aendern(nb, "i2", "zwei fremd")
                pruefen(n, t, nb, "zwei fremd")

            # zurueck: Staende aus der ersten und der zweiten Heimat
            n = f"{weg}, {art}, hin und zurueck"
            na, nb, nk, sid = aufbau(n, 2, 5)
            erster = Reiter(nk, sid, art)
            umziehen(na, nb)
            aendern(nb, "i2", "zwei in B")
            zweiter = Reiter(nk, sid, art)
            umziehen(nb, na)
            aendern(na, "i2", "zwei zurueck")
            pruefen(n + ", Stand aus B", zweiter, na, "zwei zurueck")
            na, nb, nk, sid = aufbau(n + " b", 7, 1)
            erster = Reiter(nk, sid, art)
            umziehen(na, nb)
            aendern(nb, "i2", "zwei in B")
            umziehen(nb, na)
            aendern(na, "i2", "zwei zurueck")
            pruefen(n + ", Stand von vor dem Umzug", erster, na, "zwei zurueck", basis=True)

        # derselbe Block
        n = f"{weg}, derselbe Block"
        na, nb, nk, sid = aufbau(n)
        t = Reiter(nk, sid, "nur rev")
        umziehen(na, nb)
        aendern(nb, "i1", "fremd")
        s = t.tippen("i1", "meins")
        ok(f"4341 {n}: stale, fremder Text bleibt ({s})", s == "stale" and texte(nb) == ["fremd", "zwei"], (s, texte(nb)))

    # Basis nicht mehr da: nichts ueberschreiben
    na, nb, nk, sid = aufbau("Basis weg")
    t = Reiter(nk, sid, "nur rev")
    verschieben(na, nb)
    aendern(nb, "i2", "zwei fremd")
    with connect() as c, c:
        c.execute("DELETE FROM note_base WHERE note_id IN (?,?)", (na, nb))
    s = t.tippen("i1", "eins von mir")
    ok(f"4341 Basis weg: stale, nichts ueberschrieben ({s})", s == "stale" and texte(nb) == ["eins", "zwei fremd"], (s, texte(nb)))

    # ohne Original zaehlt die Zielseite wie bisher
    na, nb, _, _ = aufbau("ohne Original", 6, 1)
    vorher = rev(nb)
    s, d = req("POST", f"/api/notes/{na}/blocks/move", A, {"ids": ["u"], "to": nb, "rev_a": rev(na)})
    ok("4341 anderer Block: Zielseite zaehlt um eins", s == 200 and d["rev_b"] == vorher + 1 == rev(nb), (s, d, vorher))


def duplikat():
    """Der Text liegt noch auf einer anderen Seite: dort wird er ein eigener Block, Original und Kopien bleiben."""
    na, nb, nk, sid = aufbau("Duplikat")
    s, d = req("POST", f"/api/notes/{na}/duplicate", A, {})
    nd = d["id"]
    ok("4341 Duplikat: traegt sid mit Inhalt", s == 200 and synced_of(stored(nd))["data"].get("sid") == sid, stored(nd))
    alter_reiter = get(nd, A)
    speichern(na, lambda bl, _: synced_of(bl)["data"]["blocks"].append(P("i3", "spaeter")))
    weg = json.loads(json.dumps(synced_of(stored(na))))
    speichern(na, lambda bl, _: bl.remove(synced_of(bl)))
    speichern(nd, lambda bl, _: bl.append(P("z", "weiter")))
    neu = synced_of(stored(nd))["data"]["sid"]
    ok("4341 Duplikat: eigener Block mit dem Text", neu != sid and texte(nd) == ["eins", "zwei", "spaeter"], (neu, texte(nd)))
    with connect() as c:
        r = c.execute("SELECT note_id, gone_at FROM synced_block WHERE sid=?", (sid,)).fetchone()
    ok("4341 Duplikat: Original bleibt bei seiner Seite, Kopie zeigt den letzten Inhalt", r[0] == na and r[1] is not None
       and "spaeter" in get(nk, A)["body"], tuple(r))
    bl = blocks(alter_reiter)                                    # Reiter von vor der Umbenennung speichert nochmal
    synced_of(bl)["data"]["blocks"][0]["data"]["text"] = "eins im Duplikat"
    s, d = save(nd, bl, A, rev=alter_reiter["rev"], hdr=SYNC, merge=True)
    sids = [x["data"]["sid"] for x in stored(nd) if x["type"] == "synced"]
    ok(f"4341 Duplikat, alter Reiter: derselbe eigene Block, nichts doppelt ({s})", s == 200 and sids == [neu]
       and "eins im Duplikat" in json.dumps(stored(nd)), (s, sids, stored(nd)))
    speichern(na, lambda bl, _: bl.append(weg))
    ok("4341 Duplikat: wieder eingefuegt ist es das alte Original", texte(na) == ["eins", "zwei", "spaeter"]
       and synced_of(stored(na))["data"]["sid"] == sid, stored(na))


def duplikat_gesperrt():
    """Offener Reiter mit einem Duplikat, dessen Original gerade ausgeschnitten ist: der Block ist gesperrt, der Editor
    schickt ihn ohne Inhalt, aber mit src.rev. Kommt das Original zurueck, darf der alte Inhalt nicht hinein."""
    for zwischen in ("Titel", "Absatz", None):
        name = f"gesperrtes Duplikat, dazwischen {zwischen}"
        na, nb, nk, sid = aufbau(name)
        nd = req("POST", f"/api/notes/{na}/duplicate", A, {})[1]["id"]
        speichern(na, lambda bl, _: synced_of(bl)["data"]["blocks"].append(P("i3", "SPAETER")))
        weg = json.loads(json.dumps(synced_of(stored(na))))
        speichern(na, lambda bl, _: bl.remove(synced_of(bl)))
        t = Reiter(nd, sid, "nur rev")
        t.kopie().pop("blocks", None)
        speichern(na, lambda bl, _: bl.append(weg))
        if zwischen == "Titel":
            s, d = req("PATCH", f"/api/notes/{nd}", A, {"title": "Neuer Titel", "rev": rev(nd)}, hdr=SYNC)
            assert s == 200, (s, d)
        elif zwischen:
            speichern(nd, lambda bl, _: bl.append(P("x9", "anderswo")))
        t.bl.append(P("x8", "von mir"))
        s, d = req("PATCH", f"/api/notes/{nd}", A, {"body": json.dumps({"blocks": t.bl}), "format": "blocks", "rev": t.rev,
                                                   "merge": 1}, hdr=SYNC)
        ok(f"4341 {name}: Original behaelt den neueren Text", s == 200 and texte(na) == ["eins", "zwei", "SPAETER"], (s, d, texte(na)))
        ok(f"4341 {name}: die Eingabe daneben ist da", "von mir" in json.dumps(stored(nd)), stored(nd))


def duplikat_neu_eingefuegt():
    """Wie oben, aber das Original bleibt weg und im Duplikat steht derselbe Block inzwischen als neue Kopie (andere ID)."""
    na, nb, nk, sid = aufbau("neu eingefuegt")
    nd = req("POST", f"/api/notes/{na}/duplicate", A, {})[1]["id"]
    speichern(na, lambda bl, _: synced_of(bl)["data"]["blocks"].append(P("i3", "SPAETER")))
    speichern(na, lambda bl, _: bl.remove(synced_of(bl)))
    t = Reiter(nd, sid, "nur rev")
    t.kopie().pop("blocks", None)
    speichern(nd, lambda bl, _: bl.remove(synced_of(bl)))         # erst weg, dann als Kopie neu eingefuegt
    speichern(nd, lambda bl, _: bl.append({"id": "k2", "type": "synced", "data": {"sid": sid}}))
    t.bl.append(P("x8", "von mir"))
    s, e = req("PATCH", f"/api/notes/{nd}", A, {"body": json.dumps({"blocks": t.bl}), "format": "blocks", "rev": t.rev,
                                               "merge": 1}, hdr=SYNC)
    ist = [x for x in stored(nd) if x["type"] == "synced"]
    with connect() as c:
        r = c.execute("SELECT note_id, gone_at, content FROM synced_block WHERE sid=?", (sid,)).fetchone()
    ok("4341 neu eingefuegte Kopie: alter Inhalt wird nicht zum Original", s == 200 and [x["id"] for x in ist] == ["k2"]
       and "blocks" not in ist[0]["data"] and r[0] == na and r[1] is not None and "SPAETER" in r[2], (s, e, ist, tuple(r)))
    ok("4341 neu eingefuegte Kopie: die Eingabe daneben ist da", "von mir" in json.dumps(stored(nd)), stored(nd))


def duplikat_abgetrennt():
    """Der Block des Duplikats ist inzwischen ein eigenes Original (gleiche ID, neue sid), daneben steht eine neue Kopie
    der alten sid: der alte Reiter macht seinen Stand nicht zum Original."""
    na, nb, nk, sid = aufbau("abgetrennt")
    nd = req("POST", f"/api/notes/{na}/duplicate", A, {})[1]["id"]
    weg = json.loads(json.dumps(synced_of(stored(na))))
    speichern(na, lambda bl, _: bl.remove(synced_of(bl)))
    t = Reiter(nd, sid, "nur rev")
    t.kopie().pop("blocks", None)
    speichern(nd, lambda bl, _: bl.append(P("x7", "trennt ab")))
    neu = synced_of(stored(nd))
    ok("4341 abgetrennt: gleiche ID, neue sid", neu["id"] == weg["id"] and neu["data"]["sid"] != sid, (neu, weg))
    speichern(na, lambda bl, _: bl.append(weg))
    speichern(na, lambda bl, _: synced_of(bl)["data"]["blocks"].append(P("i3", "SPAETER")))
    speichern(nd, lambda bl, _: bl.append({"id": "k2", "type": "synced", "data": {"sid": sid}}))
    speichern(na, lambda bl, _: bl.remove(synced_of(bl)))
    t.bl.append(P("x8", "von mir"))
    s, e = req("PATCH", f"/api/notes/{nd}", A, {"body": json.dumps({"blocks": t.bl}), "format": "blocks", "rev": t.rev,
                                               "merge": 1}, hdr=SYNC)
    with connect() as c:
        r = c.execute("SELECT note_id, gone_at, content FROM synced_block WHERE sid=?", (sid,)).fetchone()
    ok("4341 abgetrennt: der neuere Text bleibt der Stand des Originals", s == 200 and r[0] == na and r[1] is not None
       and "SPAETER" in r[2], (s, e, tuple(r), stored(nd)))
    ok("4341 abgetrennt: die Eingabe daneben ist da", "von mir" in json.dumps(stored(nd)), stored(nd))


def innen_nur_noch_kopie():
    """Gesperrter aeusserer Block mit einem synchronisierten Block darin; der innere ist inzwischen nur noch eine Kopie."""
    from saga import pages
    innen = {"id": "in", "type": "synced", "data": {"sid": "b" * 16, "blocks": [P("y1", "ALT")]}}

    def doc(kind, rest):
        return {"blocks": [{"id": "au", "type": "synced", "data": {"sid": "a" * 16, "blocks": [
            {"id": "kl", "type": "toggle", "data": {"title": "x", "blocks": [kind]}}]}}, P("p1", rest)]}
    base = doc(json.loads(json.dumps(innen)), "eins")
    theirs = doc({"id": "in", "type": "synced", "data": {"sid": "b" * 16}}, "eins")
    mine = {"blocks": [{"id": "au", "type": "synced", "data": {"sid": "a" * 16, "srev": 3}}, P("p1", "eins neu")]}
    beiseite = pages._kopien_beiseite(mine, base, theirs, {})
    ok("4341 innerer Block nur noch Kopie: sein alter Inhalt kommt nicht zurueck, der aeussere bleibt", not beiseite
       and "ALT" not in json.dumps(mine) and mine["blocks"][0] == base["blocks"][0] == theirs["blocks"][0], (beiseite, mine, base))
    base = doc(json.loads(json.dumps(innen)), "eins")
    theirs = doc({"id": "in", "type": "synced", "data": {"sid": "c" * 16, "blocks": [P("y1", "NEU")]}}, "eins")
    mine = {"blocks": [{"id": "au", "type": "synced", "data": {"sid": "a" * 16, "srev": 3}}, P("p1", "eins neu")]}
    pages._kopien_beiseite(mine, base, theirs, {})
    ok("4341 innerer Block mit neuer sid: sein alter Inhalt kommt nicht zurueck", "ALT" not in json.dumps([mine, base])
       and mine["blocks"][0] == base["blocks"][0], (mine, base))


def main():
    from saga.i18n import set_lang
    set_lang("de")
    try:
        auth.create_user(A, "Umzug-Pass-1234", "Ulla Umzug")
        time.sleep(5.6)
        faelle()
        duplikat()
        duplikat_gesperrt()
        duplikat_neu_eingefuegt()
        duplikat_abgetrennt()
        innen_nur_noch_kopie()
    except Exception:
        import traceback
        traceback.print_exc()
        sb.res.append(False)
    finally:
        from saga.userdata import delete_user_data
        delete_user_data(A, drop_user=True)
        with connect() as c, c:
            c.execute("DELETE FROM note WHERE uid=?", (A,))
            c.execute("DELETE FROM synced_block WHERE owner=?", (A,))


if __name__ == "__main__":
    main()
    print(f"\nSYNCED_UMZUG {sum(sb.res)}/{len(sb.res)}", "- ALLES GRUEN" if sb.res and all(sb.res) else "- FEHLER")
    sys.exit(0 if sb.res and all(sb.res) else 1)
