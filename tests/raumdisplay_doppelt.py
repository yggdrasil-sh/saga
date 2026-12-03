"""Raumdisplay: Doppelte Eintraege vermeiden (Bugs-DB 3044, Befund Kuechentest; saga/raum_seiten.py gleich/hinzufuegen,
raum_daten.eintrag, raum_ki.w_liste_hinzufuegen, Schnellweg).

- Vergleich (gleich): Gross/Klein, Satzzeichen, Leerraum, Umlaut, kleine Pluralregel; Gegenbeispiele (Milch/Hafermilch,
  Ei/Eis ...) bleiben verschieden.
- Seite: schon offen -> status vorhanden, nichts geschrieben (Revision gleich, Inhalt byte-gleich, kein Rueckgaengig);
  abgehakt -> wieder aufgehakt, genau dieser Punkt geaendert (Revision +1), Zeitpunkt in einstellungen.erledigt_seit
  faellt weg; Rueckgaengig hakt wieder ab (loescht nicht) und merkt den Zeitpunkt; offen und abgehakt zugleich -> der
  offene gewinnt; Hafermilch/Eis sind neue Punkte.
- Konflikte: Handy aendert zwischen Lesen und Speichern -> neu gelesen, beide Aenderungen bleiben; Handy hakt den Punkt
  selbst auf -> vorhanden, nichts doppelt; Seite aendert sich immer -> konflikt, nichts geschrieben.
- Schnellweg und KI-Werkzeug (gleiche Funktion): mehrere Punkte in einem Satz, Antworttext, nur Doppelte -> kein Fehler.
- Datenbank-Liste: offene Zeile -> nichts angelegt; erledigte Zeile bleibt (neue Zeile), nicht wieder geoeffnet.
Wegwerf-Konten rsp-* (wie raumdisplay_seiten), raeumt auf."""
import copy, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import raumdisplay_seiten as T
from raumdisplay_seiten import ok, call, seite, liste, kopf, mkpage, mkdb, eid, undo, eintrag, abhaken, zustand, setze, gleich
from raumdisplay_seiten import punkt_pfade, handy, einst_setzen, absatz, A, connect

POS = [("Milch", "milch"), ("Milch", " Milch  "), ("Milch", "Milch."), ("Milch", "MILCH!"), ("Eier", "Ei"), ("Ei", "Eier"),
       ("Tomate", "Tomaten"), ("Tomaten", "tomate"), ("Apfel", "Aepfel"), ("Äpfel", "Apfel"), ("Äpfel", "Aepfel"),
       ("Banane", "Bananen"), ("Kartoffel", "Kartoffeln"), ("Brot", "Brote"), ("Nuss", "Nüsse"), ("Käse", "Kaese"),
       ("Kiwi", "Kiwis"), ("rote Tomaten", "Rote  Tomate"), ("Spülmittel", "spuelmittel"), ("H-Milch", "H Milch"),
       ("<b>Milch</b>", "Milch"), ("Gurke", "Gurken")]
NEG = [("Milch", "Hafermilch"), ("Milch", "Milchreis"), ("Ei", "Eis"), ("Eis", "Eier"), ("Reis", "Rei"), ("Brot", "Brötchen"),
       ("Hack", "Hackbraten"), ("Tee", "Te"), ("Milch", "Milch fettarm"), ("Butter", "Butterkeks"), ("Salz", "Salat"),
       ("Nudel", "Nudeln Penne"), ("Kiwi", "Kiwi Gold"), ("Apfel", "Apfelsaft"), ("rote Tomaten", "Tomaten"),
       ("Zucker", "Puderzucker"), ("Ofen", "Of"), ("Mais", "Mai"), ("", ""), ("Milch", ""),
       ("Kohl", "Kohle"), ("Kohl", "Kohlen"), ("Kraut", "Kräuter"), ("Kirsch", "Kirschen"), ("Korn", "Körner"),
       ("Hack", "Hacke"), ("Schal", "Schale"), ("Butt", "Butter"), ("Wien", "Wiener"), ("Weck", "Wecker"),
       ("Rahm", "Rahmen"), ("Mus", "Muse"), ("Reis", "Reise"), ("Kuchen", "Küche")]


def teil_vergleich():
    from saga import raum_seiten as RS
    falsch = [x for x in POS if not (RS.gleich(*x) and RS.gleich(x[1], x[0]))]
    ok(f"Vergleich: {len(POS)} gleiche Paare erkannt (beide Richtungen)", not falsch, falsch)
    falsch = [x for x in NEG if RS.gleich(*x) or RS.gleich(x[1], x[0])]
    ok(f"Vergleich: {len(NEG)} verschiedene Paare bleiben verschieden", not falsch, falsch)


def seit_von(did, pid):
    with connect() as c:
        e = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()[0]
    e = e if isinstance(e, dict) else json.loads(e or "{}")
    return (e.get("erledigt_seit") or {}).get(str(pid)) or {}


def teil_seite(did, tok, pid):
    from saga import raum_daten as RD
    s, d, _ = zustand(tok)                       # erster Blick legt den erledigt_seit-Eintrag an
    ok("Zustand ok", s == 200, d)
    vor = seite(pid)
    s, r, _ = eintrag(tok, pid, " milch. ")
    ok(f"schon offen: 'milch.' -> status vorhanden, kein Token ({s})",
       s == 200 and r.get("status") == "vorhanden" and r.get("rueckgaengig") is None and r["eintrag"]["text"] == "Milch", r)
    nach = seite(pid)
    ok("... nichts geschrieben (Revision gleich, Bloecke gleich)", nach["rev"] == vor["rev"] and gleich(nach["blocks"], vor["blocks"]))
    # abgehakt am Display, damit der Zeitpunkt gemerkt ist
    s, ab, _ = abhaken(tok, pid, eid(zustand(tok)[1], pid, "Tomaten"))
    ok(f"Tomaten am Display abgehakt ({s})", s == 200, ab)
    seit = seit_von(did, pid)
    ok(f"... Zeitpunkt in erledigt_seit gemerkt ({len(seit)})", any(v > 0 for v in seit.values()), seit)
    vor = seite(pid)
    nv = len(vor["blocks"])
    s, r, _ = eintrag(tok, pid, "Tomate")
    nach = seite(pid)
    erw = copy.deepcopy(vor["blocks"])
    setze(erw, "Tomaten", False)
    ok(f"abgehakt: 'Tomate' -> status wieder, Token ({s})",
       s == 200 and r.get("status") == "wieder" and str(r.get("rueckgaengig", "")).startswith("rg_") and r["eintrag"]["text"] == "Tomaten", r)
    ok("... genau dieser eine Punkt wieder offen (alle anderen Bloecke gleich, kein neuer Punkt)", gleich(nach["blocks"], erw) and len(nach["blocks"]) == nv, nach["blocks"])
    ok(f"... Revision +1 ({vor['rev']} -> {nach['rev']})", nach["rev"] == vor["rev"] + 1)
    ok("... Zeitpunkt aus erledigt_seit verschwunden", str(r["eintrag"]["id"]) not in seit_von(did, pid), seit_von(did, pid))
    s2, d2, _ = zustand(tok)
    ok("... Zustand: Tomaten offen, einmal vorhanden",
       [e["text"] for e in liste_offen(d2, pid)].count("Tomaten") == 1, liste_offen(d2, pid))
    s3, u, _ = undo(tok, r["rueckgaengig"])
    st3 = seite(pid)
    ok(f"Rueckgaengig -> wirkung abgehakt, Tomaten wieder erledigt, nicht geloescht ({s3})",
       s3 == 200 and u.get("wirkung") == "abgehakt" and gleich(st3["blocks"], vor["blocks"]) and "Tomaten" in punkt_pfade(st3["blocks"]), u)
    ok("... Zeitpunkt neu gemerkt (Punkt blass sichtbar, nicht sofort weg)", seit_von(did, pid).get(str(r["eintrag"]["id"]), 0) > 0, seit_von(did, pid))
    s4, u4, _ = undo(tok, r["rueckgaengig"])
    ok(f"Rueckgaengig zweimal -> 410 ({s4})", s4 == 410, u4)
    # Eier abgehakt (ohne Zeitpunkt): wieder aufhaken per "Ei"
    vor = seite(pid)
    s, r, _ = eintrag(tok, pid, "Ei")
    erw = copy.deepcopy(vor["blocks"])
    setze(erw, "Eier", False)
    ok(f"abgehakt ohne bekannten Zeitpunkt: 'Ei' -> wieder ({s})", s == 200 and r.get("status") == "wieder" and gleich(seite(pid)["blocks"], erw), r)
    # Rueckgaengig nach Aenderung am Handy -> 409, nichts verloren
    handy(A, pid, lambda bl: setze(bl, "Eier", True))
    vor = seite(pid)
    s, u, _ = undo(tok, r["rueckgaengig"])
    ok(f"Rueckgaengig, Handy hat den Punkt schon abgehakt -> 409 {RD.CODE_KONFLIKT}, nichts geschrieben ({s})",
       s == 409 and u.get("code") == RD.CODE_KONFLIKT and seite(pid)["rev"] == vor["rev"], u)
    # offen und abgehakt zugleich: der offene gewinnt, der abgehakte bleibt
    handy(A, pid, lambda bl: bl.append(liste(("Butter", False), ("butter", True))))
    vor = seite(pid)
    s, r, _ = eintrag(tok, pid, "Butter")
    ok(f"offen und abgehakt gleichzeitig: vorhanden, nichts geschrieben ({s})",
       s == 200 and r.get("status") == "vorhanden" and seite(pid)["rev"] == vor["rev"], r)
    # Gegenbeispiele sind neue Punkte
    for neu in ("Hafermilch", "Eis"):
        vor = seite(pid)
        s, r, _ = eintrag(tok, pid, neu)
        txt = [i.get("content") for b in seite(pid)["blocks"] for i in (b.get("data") or {}).get("items", [])]
        ok(f"'{neu}' ist ein neuer Punkt ({s}, {r.get('status')})", s == 200 and r.get("status") == "neu" and neu in txt and seite(pid)["rev"] == vor["rev"] + 1, r)
    # zweimal derselbe Satz: der zweite ist schon da
    s, r1, _ = eintrag(tok, pid, "Quark")
    s, r2, _ = eintrag(tok, pid, "quark")
    txt = [i.get("content") for b in seite(pid)["blocks"] for i in (b.get("data") or {}).get("items", [])]
    ok(f"zweimal Quark -> einmal angelegt, zweites vorhanden ({r1.get('status')}, {r2.get('status')})",
       r1.get("status") == "neu" and r2.get("status") == "vorhanden" and txt.count("Quark") == 1 and "quark" not in txt, txt)


def teil_mehrfach(tok, pid):
    """Mehrere abgehakte Treffer: genau der erste in Seitenreihenfolge wird aufgehakt; Kohl hakt Kohle nicht auf."""
    g, v = liste(("Kohle", True), ("Pesto", True)), liste(("Pesto", True))
    handy(A, pid, lambda bl: bl.extend([kopf("Grill"), g, kopf("Vorrat"), v]))
    vor = seite(pid)
    s, r, _ = eintrag(tok, pid, "Pesto")
    erw = copy.deepcopy(vor["blocks"])
    next(b for b in erw if b["id"] == g["id"])["data"]["items"][1]["meta"]["checked"] = False
    ok(f"zwei abgehakte 'Pesto' -> nur der erste (Rubrik Grill) wieder offen ({s}, {r.get('status')}, {r.get('rubrik')})",
       s == 200 and r.get("status") == "wieder" and r.get("rubrik") == "Grill" and gleich(seite(pid)["blocks"], erw), r)
    vor = seite(pid)
    s, r, _ = eintrag(tok, pid, "Kohl")
    kohle = next(b for b in seite(pid)["blocks"] if b["id"] == g["id"])["data"]["items"][0]
    ok(f"'Kohl' hakt 'Kohle' nicht auf: neuer Punkt ({s}, {r.get('status')})",
       s == 200 and r.get("status") == "neu" and kohle["meta"]["checked"] is True and seite(pid)["rev"] == vor["rev"] + 1, r)


def liste_offen(d, pid):
    x = next((x for x in d.get("listen") or [] if x.get("id") == pid), None)
    return (x or {}).get("eintraege") or []


def teil_konflikte(tok, pid):
    from saga import raum_seiten as RS
    # Handy speichert zwischen Lesen und Speichern: neu gelesen, beide Aenderungen bleiben
    handy(A, pid, lambda bl: bl.append(liste(("Sahne", True))))
    orig, n = RS.laden, [0]

    def laden_mit_handy(c, owner, nid):
        out = orig(c, owner, nid)
        n[0] += 1
        if n[0] == 1:
            handy(A, pid, lambda bl: bl.append(absatz("Handy-Notiz")))
        return out
    RS.laden = laden_mit_handy
    try:
        r = RS.hinzufuegen(A, A, pid, "Sahne", "", "raum:test")
    finally:
        RS.laden = orig
    st = seite(pid)
    ok(f"Wettlauf beim Wiederaufhaken -> neu gelesen ({n[0]}), Sahne offen, Handy-Notiz da, kein zweiter Punkt",
       n[0] == 2 and r["status"] == "wieder" and punkt_pfade(st["blocks"])["Sahne"]["meta"]["checked"] is False
       and any((b.get("data") or {}).get("text") == "Handy-Notiz" for b in st["blocks"])
       and json.dumps(st["blocks"]).count("Sahne") == 1, r)
    # Handy hakt den Punkt waehrenddessen selbst auf: vorhanden, nichts doppelt
    handy(A, pid, lambda bl: setze(bl, "Sahne", True))
    n[0] = 0

    def laden_handy_haken(c, owner, nid):
        out = orig(c, owner, nid)
        n[0] += 1
        if n[0] == 1:
            handy(A, pid, lambda bl: setze(bl, "Sahne", False))
        return out
    RS.laden = laden_handy_haken
    try:
        r = RS.hinzufuegen(A, A, pid, "Sahne", "", "raum:test")
    finally:
        RS.laden = orig
    st = seite(pid)
    ok(f"Handy hakt Sahne selbst auf -> vorhanden, nichts doppelt ({n[0]}, {r['status']})",
       r["status"] == "vorhanden" and json.dumps(st["blocks"]).count("Sahne") == 1 and punkt_pfade(st["blocks"])["Sahne"]["meta"]["checked"] is False, r)
    # Seite aendert sich bei jedem Versuch: konflikt, nichts verloren
    handy(A, pid, lambda bl: setze(bl, "Sahne", True))
    n[0] = 0

    def laden_immer(c, owner, nid):
        out = orig(c, owner, nid)
        n[0] += 1
        handy(A, pid, lambda bl: bl.append(absatz(f"x{n[0]}")))
        return out
    RS.laden = laden_immer
    try:
        try:
            RS.hinzufuegen(A, A, pid, "Sahne", "", "raum:test")
            art = None
        except RS.Fehler as ex:
            art = ex.art
    finally:
        RS.laden = orig
    ok(f"Seite aendert sich bei jedem Versuch -> konflikt ({art}), Sahne bleibt abgehakt und einmal",
       art == "konflikt" and n[0] == RS.VERSUCHE and punkt_pfade(seite(pid)["blocks"])["Sahne"]["meta"]["checked"] is True
       and json.dumps(seite(pid)["blocks"]).count("Sahne") == 1)
    handy(A, pid, lambda bl: bl.__setitem__(slice(None), [b for b in bl if not str((b.get("data") or {}).get("text", "")).startswith(("x", "Handy-Notiz"))]))


def sprich(tok, text):
    s, d, _ = call("POST", "/api/raum/v1/sprache", tok, {"text": text})
    return s, d


def teil_sprache(tok, pid):
    handy(A, pid, lambda bl: [setze(bl, "Eier", True), setze(bl, "Milch", False)])
    vor = seite(pid)
    s, d = sprich(tok, "Setz Milch und Eier auf die Einkaufsliste")
    sag = d.get("sagen") or ""
    st = seite(pid)
    ok(f"Schnellweg 'Milch und Eier': Milch schon drauf, Eier wieder ({s}, {sag})",
       s == 200 and d.get("schnellweg") is True and "Schon auf der Einkaufsliste: Milch." in sag and "Wieder auf der Einkaufsliste: Eier." in sag
       and punkt_pfade(st["blocks"])["Eier"]["meta"]["checked"] is False and json.dumps(st["blocks"]).count('"Milch"') == 1
       and st["rev"] == vor["rev"] + 1, d)
    vor = seite(pid)
    s, d = sprich(tok, "Setz Milch auf die Einkaufsliste")
    ok(f"Schnellweg nur Doppeltes: 'Schon auf der Einkaufsliste: Milch.', nichts geschrieben ({s}, {d.get('sagen')})",
       s == 200 and d.get("schnellweg") is True and (d.get("sagen") or "")== "Schon auf der Einkaufsliste: Milch." and seite(pid)["rev"] == vor["rev"], d)
    handy(A, pid, lambda bl: setze(bl, "Eier", True))
    s, d = sprich(tok, "Setz Ei auf die Einkaufsliste")
    ok(f"Schnellweg 'Ei' -> 'Wieder auf der Einkaufsliste: Eier.' ({s}, {d.get('sagen')})",
       s == 200 and "Wieder auf der Einkaufsliste: Eier." in (d.get("sagen") or "") and punkt_pfade(seite(pid)["blocks"])["Eier"]["meta"]["checked"] is False, d)
    kt = [k for k in d.get("karten") or [] if k.get("art") == "eintrag"]
    ok("... Karte mit Rueckgaengig-Token; Rueckgaengig hakt wieder ab", len(kt) == 1 and kt[0].get("rueckgaengig"), d.get("karten"))
    if kt and kt[0].get("rueckgaengig"):
        s, u, _ = undo(tok, kt[0]["rueckgaengig"])
        ok(f"... Rueckgaengig ({s})", s == 200 and punkt_pfade(seite(pid)["blocks"])["Eier"]["meta"]["checked"] is True, u)
    s, d = sprich(tok, "Setz Milch, Eier und Senf auf die Einkaufsliste")
    sag, st = d.get("sagen") or "", seite(pid)
    txt = json.dumps(st["blocks"], ensure_ascii=False)
    ok(f"Schnellweg Mischung: Senf neu, Eier wieder, Milch schon da ({s}, {sag})",
       s == 200 and "Senf steht jetzt auf" in sag and "Wieder auf der Einkaufsliste: Eier." in sag and "Schon auf der Einkaufsliste: Milch." in sag
       and txt.count('"Senf"') == 1 and txt.count('"Milch"') == 1, d)


def teil_ki(tok, pid):
    from saga import raum, raum_ki
    dev = raum.aufloesen(tok)[0]
    lg = raum_ki.lage(dev)
    titel = next(x["titel"] for x in lg["listen"] if x["id"] == pid)
    st = {"rid": "abcd1234", "text": "", "karten": [], "aktionen": [], "gelesen": False, "gelesen_je": False, "n_werkzeuge": 0}
    handy(A, pid, lambda bl: setze(bl, "Eier", True))
    vor = seite(pid)
    r = raum_ki.w_liste_hinzufuegen(dev, lg, {"liste": titel, "eintraege": ["MILCH", "Ei", "Honig"], "rubrik": ""}, st)
    ok(f"KI-Werkzeug: Milch schon_drauf, Ei wieder_aufgehakt, Honig neu ({r})",
       r.get("schon_drauf") == ["Milch"] and r.get("wieder_aufgehakt") == ["Eier"] and r.get("hinzugefuegt") == ["Honig"]
       and punkt_pfade(seite(pid)["blocks"])["Eier"]["meta"]["checked"] is False and seite(pid)["rev"] == vor["rev"] + 2, r)
    ok("... Karten: je eine fuer Eier und Honig, keine fuer Milch", sorted(k["eintrag"]["text"] for k in st["karten"]) == ["Eier", "Honig"], st["karten"])
    vor = seite(pid)
    r = raum_ki.w_liste_hinzufuegen(dev, lg, {"liste": titel, "eintraege": ["milch", "Eier"], "rubrik": ""}, st)
    ok(f"KI-Werkzeug nur Doppelte -> kein Fehler, nichts geschrieben ({r})",
       r.get("hinzugefuegt") == [] and r.get("schon_drauf") == ["Milch", "Eier"] and seite(pid)["rev"] == vor["rev"], r)


def teil_db(tok_db, l_db):
    def zeilen():
        with connect() as c:
            return [(r[0], r[1]) for r in c.execute("SELECT id, title FROM note WHERE parent_id=? AND deleted_at IS NULL ORDER BY id", (l_db,)).fetchall()]
    s, r1, _ = eintrag(tok_db, l_db, "Milch")
    ok(f"Datenbank-Liste: 'Milch' neu ({s}, {r1.get('status')})", s == 200 and r1.get("status") == "neu" and len(zeilen()) == 1, r1)
    s, r2, _ = eintrag(tok_db, l_db, " milch ")
    ok(f"... 'milch' schon offen -> vorhanden, keine zweite Zeile ({s}, {r2.get('status')})",
       s == 200 and r2.get("status") == "vorhanden" and r2.get("rueckgaengig") is None and len(zeilen()) == 1, r2)
    s, a, _ = abhaken(tok_db, l_db, r1["eintrag"]["id"])
    s, r3, _ = eintrag(tok_db, l_db, "Milch")
    ok(f"... erledigte Zeile wird nicht wieder geoeffnet: neue Zeile ({s}, {r3.get('status')})", s == 200 and r3.get("status") == "neu" and len(zeilen()) == 2, r3)
    s, r4, _ = eintrag(tok_db, l_db, "Hafermilch")
    ok(f"... 'Hafermilch' ist neu ({s})", r4.get("status") == "neu" and len(zeilen()) == 3, r4)


def run():
    from saga import raum
    teil_vergleich()
    pid = mkpage(A, "Einkaufsliste", [
        kopf("Obst"), liste(("Äpfel", False), ("Tomaten", False)),
        kopf("Kühlregal"), liste(("Milch", False), ("Eier", True), ("Joghurt", False)),
        kopf("Sonstiges"), liste(("Kaffee", False))])
    did, tok = raum.anlegen(A, "Kueche")
    einst_setzen(did, {"seiten": [pid]})
    handy(A, pid, lambda bl: setze(bl, "Eier", True))
    teil_seite(did, tok, pid)
    teil_konflikte(tok, pid)
    teil_mehrfach(tok, pid)
    did_s, tok_s = raum.anlegen(A, "Sprache")
    einst_setzen(did_s, {"seiten": [pid]})
    teil_sprache(tok_s, pid)
    teil_ki(tok_s, pid)
    did_db, tok_db = raum.anlegen(A, "Datenbank")
    l_db = mkdb(A, "Einkauf DB")
    s, d, _ = call("PATCH", f"/api/notes/{l_db}", A, {"schema": {"props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}],
                                                               "views": [{"id": "a", "name": "A", "type": "table"}], "tasks": {"done": "ok"}}})
    assert s == 200, d
    einst_setzen(did_db, {"listen": [l_db]})
    teil_db(tok_db, l_db)


if __name__ == "__main__":
    try:
        T.run = run
        T.log_scan = lambda: None
        T.main()
    except Exception:
        import traceback
        traceback.print_exc()
        T.res.append(False)
    print(f"\nRAUMDISPLAY-DOPPELT {sum(T.res)}/{len(T.res)}", "- ALLES GRUEN" if T.res and all(T.res) else "- FEHLER")
    sys.exit(0 if T.res and all(T.res) else 1)
