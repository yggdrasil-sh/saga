"""4311: Weitertippen in der Kopie eines synchronisierten Blocks, waehrend sich das Original anderswo aendert. Der Client
uebernimmt wie Web und Apps nur die Zahl synced_rev und zeigt weiter seinen Inhalt - Fremdes darf trotzdem nie still
zuruecksetzen, eigenes Weiterschreiben erzeugt keine Konfliktbloecke am laufenden Band.
Konten 'sw-<16 hex>', raeumt auf. Umgebung wie tests/synced_blocks.py (HK_TEST_BASE, BASE_URL, SESSION_SECRET)."""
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
A, B = "sw-" + secrets.token_hex(8), "sw-" + secrets.token_hex(8)


def page(title, bl, u=A):
    s, d = req("POST", "/api/notes", u, {"title": title})
    nid = d["id"]
    s, d = save(nid, bl, u, hdr=SYNC)
    assert s == 200, (s, d)
    return nid


class Reiter:
    """Ein offener Reiter mit der Kopie: behaelt seinen Inhalt, uebernimmt nur rev und synced_rev."""

    def __init__(self, nid, sid, u=A):
        d = get(nid, u)
        self.nid, self.sid, self.u, self.bl, self.rev, self.d = nid, sid, u, blocks(d), d["rev"], {}

    def kopie(self):
        return synced_of(self.bl, self.sid)["data"]

    def tippen(self, bid, text):
        for x in self.kopie()["blocks"]:
            if x["id"] == bid:
                x["data"]["text"] = text
        return self.speichern()

    def speichern(self):
        s, d = req("PATCH", f"/api/notes/{self.nid}", self.u,
                   {"body": json.dumps({"blocks": self.bl}), "format": "blocks", "rev": self.rev, "merge": 1}, hdr=SYNC)
        self.d = d
        if s != 200:
            return (s, None)
        self.rev = d["rev"]
        r = (d.get("synced_rev") or {}).get(self.sid)
        if r is not None:
            self.kopie()["src"]["rev"] = r
        return (s, (d.get("synced") or {}).get(self.sid))

    def marke(self):
        return self.kopie()["src"]["rev"]


def inhalt(na):
    return synced_of(stored(na))["data"]["blocks"]


def texte(na):
    return [x["data"]["text"] for x in inhalt(na)]


def konflikte(na):
    return [x for x in inhalt(na) if (x.get("tunes") or {}).get("hkconflict")]


def original_aendern(na, bid, text):
    d = get(na, A)
    bl = blocks(d)
    for x in bl[0]["data"]["blocks"]:
        if x["id"] == bid:
            x["data"]["text"] = text
    s, x = save(na, bl, A, rev=d["rev"], hdr=SYNC)
    assert s == 200, (s, x)


def woanders(nid):
    d = get(nid, A)
    s, x = save(nid, blocks(d) + [P("w" + secrets.token_hex(3), "Seite woanders")], A, rev=d["rev"], hdr=SYNC)
    assert s == 200, (s, x)


def aufbau(name):
    na = page(f"4311 {name} Original", [{"id": "o", "type": "synced", "data": {"blocks": [P("i1", "eins"), P("i2", "zwei")]}}])
    sid = synced_of(stored(na))["data"]["sid"]
    nb = page(f"4311 {name} Kopie", [P("s", "Seite"), {"id": "k", "type": "synced", "data": {"sid": sid}}])
    return na, sid, nb


def anderer_absatz():
    for name, seite in (("nur Original", False), ("Seite und Original", True)):
        na, sid, nb = aufbau(name)
        t = Reiter(nb, sid)
        original_aendern(na, "i2", "fremd 0")
        for i in (1, 2, 3):
            if seite:
                woanders(nb)
            s = t.tippen("i1", "eins " + "x" * i)
            ok(f"4311 {name}, Speichern {i}: eigenes da, fremdes bleibt ({s})",
               s == (200, "ok") and texte(na) == ["eins " + "x" * i, f"fremd {i - 1}"], (s, texte(na)))
            original_aendern(na, "i2", f"fremd {i}")
        s = t.tippen("i1", "eins fertig")
        ok(f"4311 {name}, danach: fremder Stand steht, keine Konfliktbloecke ({s})",
           texte(na) == ["eins fertig", "fremd 3"] and not konflikte(na), (s, texte(na)))
        ok(f"4311 {name}: Zahl passt in 32 Bit", 0 <= t.marke() < 2 ** 31, t.marke())

    na, sid, nb = aufbau("erst spaeter")
    t = Reiter(nb, sid)
    s = t.tippen("i1", "eins a")
    original_aendern(na, "i2", "fremd")
    s2 = t.tippen("i1", "eins ab")
    s3 = t.tippen("i1", "eins abc")
    ok(f"4311 fremde Aenderung zwischen zwei Speichern ({s} {s2} {s3})", texte(na) == ["eins abc", "fremd"], texte(na))

    na, sid, nb = aufbau("unveraendert")
    t = Reiter(nb, sid)
    original_aendern(na, "i2", "fremd")
    t.tippen("i1", "eins a")
    original_aendern(na, "i1", "fremd auch im eigenen Absatz, nach dem eigenen Speichern")
    rev = get(na, A)["rev"]
    s = t.speichern()
    ok(f"4311 nichts getippt: nichts zurueckgesetzt, keine neue Revision des Originals ({s})",
       s == (200, "ok") and get(na, A)["rev"] == rev and texte(na)[1] == "fremd" and texte(na)[0].startswith("fremd auch"), (s, texte(na)))


def selber_absatz():
    na, sid, nb = aufbau("selber Absatz")
    t = Reiter(nb, sid)
    original_aendern(na, "i1", "eins von B")
    s = t.tippen("i1", "eins von mir")
    ok(f"4311 selber Absatz: ein Konfliktblock ({s})",
       s == (200, "merged") and texte(na) == ["eins von B", "eins von mir", "zwei"] and len(konflikte(na)) == 1, (s, texte(na)))
    for i in (1, 2, 3):
        s = t.tippen("i1", "eins von mir" + " weiter" * i)
        ok(f"4311 selber Absatz, weitergetippt {i}: derselbe Konfliktblock waechst mit ({s})",
           s == (200, "ok") and texte(na) == ["eins von B", "eins von mir" + " weiter" * i, "zwei"] and len(konflikte(na)) == 1,
           (s, texte(na)))
    original_aendern(na, "i2", "zwei von B")
    s = t.tippen("i1", "eins von mir zuletzt")
    ok(f"4311 Konfliktblock steht, B aendert anderswo: bleibt ({s})",
       texte(na) == ["eins von B", "eins von mir zuletzt", "zwei von B"] and len(konflikte(na)) == 1, (s, texte(na)))
    kid = konflikte(na)[0]["id"]
    original_aendern(na, kid, "von B in der Konfliktfassung")
    s = t.tippen("i1", "eins nach Bs Eingriff")
    s2 = t.tippen("i1", "eins nach Bs Eingriff und weiter")
    ok(f"4311 B aendert den Konfliktblock: hoechstens ein weiterer, nichts weg ({s} {s2})",
       {"eins von B", "von B in der Konfliktfassung", "eins nach Bs Eingriff und weiter", "zwei von B"} == set(texte(na))
       and len(texte(na)) == 4, texte(na))

    na, sid, nb = aufbau("loeschen")
    t = Reiter(nb, sid)
    original_aendern(na, "i1", "eins von B")
    t.tippen("i1", "eins von mir")
    t.kopie()["blocks"] = [x for x in t.kopie()["blocks"] if x["id"] != "i1"]
    s = t.speichern()
    ok(f"4311 eigenen Absatz nach dem Konflikt geloescht: fremde Fassung bleibt ({s})", "eins von B" in texte(na), texte(na))


def zwei_reiter():
    na, sid, nb = aufbau("zwei Reiter")
    t1, t2 = Reiter(nb, sid), Reiter(nb, sid)
    for i in (1, 2, 3):
        t1.tippen("i1", "eins " + "a" * i)
        t2.tippen("i2", "zwei " + "b" * i)
    ok("4311 zwei Reiter, verschiedene Absaetze: beide Stande da, keine Konfliktbloecke",
       texte(na) == ["eins aaa", "zwei bbb"] and not konflikte(na), texte(na))
    na, sid, nb = aufbau("zwei Reiter gleich")
    t1, t2 = Reiter(nb, sid), Reiter(nb, sid)
    for i in (1, 2, 3, 4):
        t1.tippen("i1", "rot " + "a" * i)
        t2.tippen("i1", "blau " + "b" * i)
    t = texte(na)
    ok("4311 zwei Reiter, selber Absatz: beide letzten Stande da, Zahl der Bloecke bleibt klein",
       "rot aaaa" in t and "blau bbbb" in t and len(t) <= 4, t)


def alle(bl):
    """Alle Bloecke, auch in Ausklappbloecken und Spalten."""
    for x in bl:
        yield x
        d = x.get("data") or {}
        yield from alle(d.get("blocks") or [])
        for col in d.get("cols") or []:
            yield from alle(col.get("blocks") or [])


def T_(bid, titel, kinder):
    return {"id": bid, "type": "toggle", "data": {"title": titel, "blocks": kinder}}


def pruefen(name, na, erwartet, anzahl=None):
    """Jeder erwartete Text ist sichtbar, kein Block ohne Kinder traegt data.blocks, IDs eindeutig."""
    bl = list(alle(inhalt(na)))
    da = {v for x in bl for v in ((x["data"].get("text"), x["data"].get("title")))}
    falsch = [x for x in bl if x["type"] != "toggle" and "blocks" in x["data"]]
    ids = [x["id"] for x in bl]
    ok(f"4311 {name}", set(erwartet) <= da and not falsch and len(ids) == len(set(ids)) and (anzahl is None or len(bl) == anzahl),
       (sorted(set(erwartet) - da), falsch, len(bl), inhalt(na)))


def wandeln(t, bid, neu):
    bl = t.kopie()["blocks"]
    bl[[x["id"] for x in bl].index(bid)] = neu
    return t.speichern()


def original_wandeln(na, bid, neu):
    d = get(na, A)
    bl = blocks(d)
    innen = bl[0]["data"]["blocks"]
    innen[[x["id"] for x in innen].index(bid)] = neu
    s, x = save(na, bl, A, rev=d["rev"], hdr=SYNC)
    assert s == 200, (s, x)


def block(na, bid):
    return next((x for x in alle(inhalt(na)) if x["id"] == bid), None)


def umwandeln():
    # eigener Absatz wird Ausklappblock mit Inhalt, fremd geaendert
    na, sid, nb = aufbau("wird Ausklappblock")
    t = Reiter(nb, sid)
    original_aendern(na, "i1", "eins von B")
    kind = P("c1", "Kind")
    s = wandeln(t, "i1", T_("i1", "Titel", [kind]))
    pruefen(f"Absatz zu Ausklappblock: beides sichtbar ({s})", na, ["eins von B", "Titel", "Kind", "zwei"], 4)
    ok("4311 Absatz zu Ausklappblock: fremder Absatz unveraendert", s == (200, "merged") and block(na, "i1")["type"] == "paragraph"
       and block(na, "i1")["data"] == {"text": "eins von B"} and len(konflikte(na)) == 1, inhalt(na))
    for i in (1, 2):
        kind["data"]["text"] = "Kind" + "!" * i
        s = t.speichern()
        pruefen(f"Absatz zu Ausklappblock, weiter {i}: dieselbe Fassung ({s})", na, ["eins von B", "Titel", "Kind" + "!" * i, "zwei"], 4)
    t.kopie()["blocks"] = [x for x in t.kopie()["blocks"] if x["id"] != "i1"]
    s = t.speichern()
    pruefen(f"eigene Fassung geloescht: nur sie geht ({s})", na, ["eins von B", "zwei"], 2)

    # Gegenrichtung: der fremde Block ist der Container
    na, sid, nb = aufbau("fremder Container")
    t = Reiter(nb, sid)
    original_wandeln(na, "i1", T_("i1", "Titel B", [P("b1", "Kind B")]))
    s = t.tippen("i1", "eins mein")
    pruefen(f"fremder Ausklappblock, eigener Absatz ({s})", na, ["Titel B", "Kind B", "eins mein", "zwei"], 4)
    ok("4311 fremder Ausklappblock bleibt, wie er ist", block(na, "i1") == T_("i1", "Titel B", [P("b1", "Kind B")]), inhalt(na))
    s = t.tippen("i1", "eins mein weiter")
    pruefen(f"fremder Ausklappblock, weitergetippt ({s})", na, ["Titel B", "Kind B", "eins mein weiter", "zwei"], 4)

    # eigener Ausklappblock wird Absatz, waehrend nur das Kind fremd geaendert wird: kein zweiter Block, das Kind bleibt
    na, sid, nb = aufbau("wird Absatz")
    original_wandeln(na, "i1", T_("i1", "Titel", [P("c1", "Kind")]))
    t = Reiter(nb, sid)
    original_wandeln(na, "i1", T_("i1", "Titel", [P("c1", "Kind von B")]))
    s = wandeln(t, "i1", P("i1", "nur noch Text"))
    pruefen(f"Ausklappblock zu Absatz, Kind fremd geaendert ({s})", na, ["Kind von B", "nur noch Text", "zwei"], 3)

    # niemand sonst aendert: Umwandeln bleibt ein Umwandeln
    na, sid, nb = aufbau("ohne Fremde")
    t = Reiter(nb, sid)
    s = wandeln(t, "i1", T_("i1", "eins", [P("c1", "Kind")]))
    pruefen(f"Umwandeln ohne fremde Aenderung: keine Konfliktfassung ({s})", na, ["eins", "Kind", "zwei"], 3)

    # Spalten
    na, sid, nb = aufbau("Spalten")
    t = Reiter(nb, sid)
    original_aendern(na, "i1", "eins von B")
    sp = {"id": "i1", "type": "columns", "data": {"cols": [{"blocks": [P("l1", "links")]}, {"blocks": [P("r1", "rechts")]}]}}
    s = wandeln(t, "i1", sp)
    pruefen(f"Absatz zu Spalten ({s})", na, ["eins von B", "links", "rechts", "zwei"])
    sp["data"]["cols"][0]["blocks"][0]["data"]["text"] = "links weiter"
    n = len(list(alle(inhalt(na))))
    s = t.speichern()
    pruefen(f"Absatz zu Spalten, weitergetippt: keine neue Fassung ({s})", na, ["eins von B", "links weiter", "rechts", "zwei"], n)

    # erst Textkonflikt, dann wird der eigene Absatz zum Ausklappblock
    na, sid, nb = aufbau("erst Konflikt")
    t = Reiter(nb, sid)
    original_aendern(na, "i1", "eins von B")
    t.tippen("i1", "eins mein")
    s = wandeln(t, "i1", T_("i1", "Titel", [P("c1", "Kind")]))
    pruefen(f"nach Konfliktblock umgewandelt: dieselbe Fassung ({s})", na, ["eins von B", "Titel", "Kind", "zwei"], 4)

    # Titel eines Ausklappblocks beidseitig: ganze eigene Fassung daneben, danach keine weiteren
    na, sid, nb = aufbau("Titel")
    original_wandeln(na, "i1", T_("i1", "Titel", [P("c1", "Kind")]))
    t = Reiter(nb, sid)
    original_wandeln(na, "i1", T_("i1", "Anders", [P("c1", "Kind")]))
    for i in (1, 2, 3):
        k = [x for x in t.kopie()["blocks"] if x["id"] == "i1"][0]
        k["data"]["title"] = "Mein" + "!" * i
        s = t.speichern()
        pruefen(f"Titel beidseitig, Speichern {i}: eine eigene Fassung ({s})", na, ["Anders", "Mein" + "!" * i, "Kind", "zwei"], 5)


def seiten_ids(na):
    return [x["id"] for x in alle(stored(na))]


def aufgeloest_mit_fremdem_kind():
    """Original: ein Kind wird umgewandelt; alte Kopie: Ausklappblock aufgeloest, die Kinder ruecken daneben."""
    arten = (("Ausklappblock", "toggle", {"title": "FREMDTEXT", "blocks": [P("n1", "FREMDKIND")]}),
             ("Code", "code", {"code": "FREMDTEXT"}),
             ("Aufgabe", "checklist", {"items": [{"text": "FREMDTEXT", "checked": True}]}))
    for name, typ, daten in arten:
        na, sid, nb = aufbau(f"aufgeloest {name}")
        original_wandeln(na, "i1", T_("i1", "Titel", [P("c1", "Kind eins"), P("c2", "Kind zwei")]))
        t = Reiter(nb, sid)
        original_wandeln(na, "i1", T_("i1", "Titel", [{"id": "c1", "type": typ, "data": daten}, P("c2", "Kind zwei")]))
        bl = t.kopie()["blocks"]
        bl[0:1] = [P("i1", "Titel")] + bl[0]["data"]["blocks"]
        s = t.speichern()
        c1 = block(na, "c1")
        ok(f"4311 aufgeloest, Kind fremd zu {name}: Art und Inhalt bleiben ({s})",
           c1 is not None and c1["type"] == typ and c1["data"] == daten and block(na, "i1")["type"] == "paragraph", inhalt(na))


def zurueckgeholt():
    """Eigene Konfliktfassung loeschen, speichern, rueckgaengig: die fremde Fassung wird nie mit der eigenen vermischt."""
    for name in ("Absatz", "Ausklappblock"):
        na, sid, nb = aufbau(f"rueckgaengig {name}")
        t = Reiter(nb, sid)
        original_aendern(na, "i1", "fremd")
        eigen = T_("i1", "mein", [P("c1", "Kind")]) if name == "Ausklappblock" else P("i1", "mein")
        wandeln(t, "i1", eigen)
        weg = t.kopie()["blocks"].pop(0)
        t.speichern()
        t.kopie()["blocks"].insert(0, weg)
        s = t.speichern()
        pruefen(f"{name} geloescht und zurueckgeholt: beide Fassungen ({s})", na, ["fremd", "mein", "zwei"])
        fremd = [x for x in inhalt(na) if x["data"].get("text") == "fremd"]
        ok(f"4311 {name} zurueckgeholt: fremder Absatz bleibt ein Absatz", len(fremd) == 1 and fremd[0]["type"] == "paragraph"
           and fremd[0]["data"] == {"text": "fremd"}, inhalt(na))


def herausgezogen():
    """Im Original aus dem Bereich auf die Seite gezogen, die Kopie bearbeitet den Block weiter: nichts doppelt, kein
    Wachstum."""
    for name, vorn in (("davor", True), ("dahinter", False)):
        for art in ("Absatz", "Ausklappblock", "Konfliktfassung"):
            na, sid, nb = aufbau(f"raus {name} {art}")
            if art == "Ausklappblock":
                original_wandeln(na, "i2", T_("i2", "zwei", [P("c1", "Kind")]))
            t = Reiter(nb, sid)
            raus = "i2"
            if art == "Konfliktfassung":
                original_aendern(na, "i1", "eins von B")
                t.tippen("i1", "eins mein")
                raus = konflikte(na)[0]["id"]
            d = get(na, A)
            bl = blocks(d)
            innen = bl[0]["data"]["blocks"]
            x = innen.pop([b["id"] for b in innen].index(raus))
            s, e = save(na, [x] + bl if vorn else bl + [x], A, rev=d["rev"], hdr=SYNC)
            assert s == 200, (s, e)
            mein = "i1" if art == "Konfliktfassung" else "i2"
            zahl, doppelt, b = [], 0, None
            for i in range(6):
                b = next(y for y in t.kopie()["blocks"] if y["id"] == mein)
                b["data"]["title" if b["type"] == "toggle" else "text"] = "getippt " + "x" * i
                s = t.speichern()
                ids = seiten_ids(na)
                doppelt += len(ids) != len(set(ids))
                zahl.append(len(ids))
            pruefen(f"{art} {name} herausgezogen: letzte Eingabe da ({s})", na, ["getippt xxxxx"])
            ok(f"4311 {art} {name} herausgezogen: waechst nicht, IDs der Seite eindeutig", zahl[-1] == zahl[0] and not doppelt,
               (zahl, doppelt, stored(na)))


def basis_weg_und_fremde_zahl():
    na, sid, nb = aufbau("Basis weg")
    t = Reiter(nb, sid)
    original_aendern(na, "i2", "fremd")
    t.tippen("i1", "eins a")
    marke = t.marke()
    ok("4311 markierte Zahl", marke >= 1 << 30, marke)
    # Seite des Originals selbst mit base "sent" auf dieser Revision: bekommt den gespeicherten Stand, nicht die Kopie-Fassung
    from saga.notes import base_of
    d = get(na, A)
    with connect() as c:
        got = base_of(c, na, d["rev"], sent=True)
        roh = c.execute("SELECT sent FROM note_base WHERE note_id=? AND rev=?", (na, d["rev"])).fetchone()[0]
    ok("4311 base sent am Original: gespeicherter Stand", bool(roh) and "fremd" in got[1] and "hk_kopie" not in got[1], (got, roh))
    for name, wert in (("geratene Zahl", marke - 1 if marke > 1 << 30 else marke + 1), ("kleinste", 1 << 30), ("groesste", 2 ** 31 - 1)):
        t.kopie()["src"]["rev"] = wert
        vorher = texte(na)
        s = t.tippen("i1", "eins geraten")
        ok(f"4311 {name}: stale, nichts ueberschrieben ({s})", s == (200, "stale") and texte(na) == vorher, (s, texte(na)))
    # andere Person mit Bearbeiten-Recht schickt dieselbe Zahl
    req("PUT", f"/api/notes/{na}/shares", A, {"type": "user", "target": handle(B), "role": "edit"})
    req("PUT", f"/api/notes/{nb}/shares", A, {"type": "user", "target": handle(B), "role": "edit"})
    tb = Reiter(nb, sid, u=B)
    tb.kopie()["src"]["rev"] = marke
    vorher = texte(na)
    s = tb.tippen("i1", "von der zweiten Person")
    ok(f"4311 andere Person mit derselben Zahl: stale, nichts ueberschrieben, nichts von der Fassung sichtbar ({s})",
       s == (200, "stale") and texte(na) == vorher and "hk_kopie" not in json.dumps(tb.d), (s, texte(na), tb.d))
    for name, sql in (("Fassung geleert", "UPDATE note_base SET sent=NULL WHERE note_id=?"),
                      ("Basisstaende weg", "DELETE FROM note_base WHERE note_id=?")):
        na, sid, nb = aufbau(name)
        t = Reiter(nb, sid)
        original_aendern(na, "i2", "fremd")
        t.tippen("i1", "eins a")
        with connect() as c, c:
            c.execute(sql, (na,))
        s = t.tippen("i1", "eins ab")
        ok(f"4311 {name}: stale, nichts ueberschrieben ({s})", s == (200, "stale") and texte(na) == ["eins a", "fremd"], (s, texte(na)))


def markiert_nach_umzug():
    """Die markierte Zahl gilt nur auf der Seite, auf der sie vergeben wurde - nach einem Umzug wird nicht gesucht."""
    na, sid, nb = aufbau("Umzug")
    nc = page("4311 Umzug Ziel", [P("z", "Ziel")])
    t = Reiter(nb, sid)
    original_aendern(na, "i2", "fremd")
    t.tippen("i1", "eins a")
    ok("4311 Umzug: markierte Zahl", t.marke() >= 1 << 30, t.marke())
    s, d = req("POST", f"/api/notes/{na}/blocks/move", A,
               {"ids": [synced_of(stored(na))["id"]], "to": nc, "rev_a": get(na, A)["rev"]})
    assert s == 200, (s, d)
    vorher = texte(nc)
    s = t.tippen("i1", "eins ab")
    ok(f"4311 Umzug, markierte Zahl: stale, nichts ueberschrieben ({s})", s == (200, "stale") and texte(nc) == vorher, (s, texte(nc)))
    s = Reiter(nb, sid).tippen("i1", "eins ab")
    ok(f"4311 Umzug: neu geladen geht es weiter ({s})", s == (200, "ok") and texte(nc) == ["eins ab", "fremd"], (s, texte(nc)))


def cleanup():
    """Nur die in diesem Lauf angelegten Konten."""
    from saga.userdata import delete_user_data
    for u in (A, B):
        delete_user_data(u, drop_user=True)
        with connect() as c, c:
            c.execute("DELETE FROM note WHERE uid=?", (u,))
            c.execute("DELETE FROM synced_block WHERE owner=?", (u,))


def main():
    from saga.i18n import set_lang
    set_lang("de")
    keep = auth.settings(fresh=True).get("share_enabled")
    auth.save_setting("share_enabled", True)
    auth.create_user(A, "Weiter-Pass-1234", "Willi Weiter")
    auth.create_user(B, "Weiter-Pass-1234", "Berta Weiter")
    time.sleep(5.6)
    try:
        for teil in (anderer_absatz, selber_absatz, umwandeln, zwei_reiter, basis_weg_und_fremde_zahl,
                     aufgeloest_mit_fremdem_kind, zurueckgeholt, herausgezogen, markiert_nach_umzug):
            try:
                teil()
            except Exception:
                import traceback
                traceback.print_exc()
                sb.res.append(False)
    finally:
        cleanup()
        auth.save_setting("share_enabled", keep)


if __name__ == "__main__":
    main()
    print(f"\nSYNCED_WEITER {sum(sb.res)}/{len(sb.res)}", "- ALLES GRUEN" if sb.res and all(sb.res) else "- FEHLER")
    sys.exit(0 if sb.res and all(sb.res) else 1)
