"""Raumdisplay: Checklisten-Seiten als Display-Liste (Bugs-DB 3044, saga/raum_seiten.py, saga/raum_daten.py, raum_ki).

- Freigaben-API: Auswahl "seiten" nur mit Seiten, die Checklisten haben und auf die das Konto Schreibrecht hat (eigene,
  geteilt mit 'edit'); nicht: ohne Checkliste, Datenbank-Eintrag, gebundener Ich-Kern und Seiten darunter, nur
  Ansichtsrecht, fremd, unbekannt. PUT mit solchen IDs -> 400, falsche Typen/zu viele -> 400, eine Seite unter
  "listen" -> 400 (wie bisher); andere Schluessel in einstellungen bleiben.
- Zustand: Seite unter "listen" mit art "seite", flache "eintraege" (Ganzzahl-IDs, nur offene, ohne leere Punkte, ohne
  Unterseiten) fuer aeltere Displays und "gruppen" je Ueberschrift (auch Checklisten-Block alter Art, verschachtelte
  Punkte, Toggle-Ueberschrift, Text mit &).
- Abhaken/Rueckgaengig: nur der eine Punkt aendert sich (alle anderen Bloecke gleich), Revision +1, Version mit dem
  alten Stand, updated_by = Konto des Displays; doppelt -> schon_erledigt; Rueckgaengig stellt den Ausgangsstand
  byte-gleich her, zweimal -> 410.
- Konflikte: Text am Handy geaendert -> 409 raum_konflikt ohne Schreiben; anderer Punkt am Handy geaendert -> Abhaken
  aus dem alten Zustand klappt, die Handy-Aenderung bleibt; Wettlauf zwischen Lesen und Speichern (im Prozess: die Seite
  aendert sich nach dem Lesen) -> neu lesen, beide Aenderungen bleiben; Rueckgaengig nach fremder Aenderung -> 409.
- Hinzufuegen: ohne Rubrik unter "Sonstiges" (fehlt -> am Ende angelegt, Ebene wie die letzte Ueberschrift), mit
  Rubrik unter dieser (auch Checkliste alter Art), unbekannte Rubrik -> Sonstiges, HTML wird zu Text; Rueckgaengig
  entfernt Punkt und die dafuer angelegte Checkliste/Ueberschrift (Ausgangsstand byte-gleich); Grenzen (Text, Punkte
  je Seite).
- Rechte sofort: Freigabe entzogen -> 404 raum_nicht_gefunden (wie unbekannt); geteilte Seite auf 'view' gesetzt -> weg, 403
  raum_entzogen; gesperrte Seite -> bearbeiten false, 403 raum_nur_lesen; nachtraeglich als Ich-Kern gebunden -> weg;
  Papierkorb -> weg; fremdes Konto mit untergeschobener Freigabe -> nichts; gefaelschte Kennung (Punkt einer
  Unterseite) -> 409, Unterseite unveraendert.
- Sprache: Schnellweg (ohne Schluessel) "Setz ... auf die Einkaufsliste" -> Sonstiges, "Was steht auf ..." nur offene
  Punkte, "Hak ... ab"; KI-Werkzeuge im Prozess: liste_hinzufuegen mit rubrik nur bei Seiten (strict, alle Felder
  Pflicht), ohne Seiten unveraendert; Kontext mit rubriken; Rubrik waehlen, lesen nach Rubrik, abhaken per Text.
- Datenschutz: Punkttexte nicht im Server-Log.
Wegwerf-Konten rsp-*, raeumt auf. Umgebung: HK_TEST_BASE, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, copy, http.client, json, os, secrets, sys, time, urllib.parse
from itsdangerous import TimestampSigner
import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-Seiten-123"
A, BB, C = "rsp-a", "rsp-b", "rsp-c"
MARK = "rsp" + secrets.token_hex(3)          # in Punkttexten: darf nicht im Server-Log stehen
res = []


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:500]}"), flush=True)


def skip(n):
    print("SKIP", n, flush=True)


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de", "X-Saga": "1"}
    if isinstance(who, str) and who.startswith("sgr_"):
        h["Authorization"] = "Bearer " + who
    elif who:
        h["Cookie"] = "saga=" + ck(who)
    data = None
    if body is not None or m in ("POST", "PUT", "PATCH"):
        data, h["Content-Type"] = json.dumps({} if body is None else body).encode(), "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    raw = r.read().decode("utf-8", "replace")
    c.close()
    try:
        d = json.loads(raw)
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}, raw


def code(d):
    return d.get("code") if isinstance(d, dict) else None


# --- Bloecke -----------------------------------------------------------------------------------------------------------
def bid():
    return "t" + secrets.token_hex(5)


def kopf(text, lv=2):
    return {"id": bid(), "type": "header", "data": {"text": text, "level": lv}}


def absatz(text):
    return {"id": bid(), "type": "paragraph", "data": {"text": text}}


def liste(*items):
    """items: (text, erledigt) oder (text, erledigt, [unterpunkte])"""
    def it(x):
        return {"content": x[0], "meta": {"checked": x[1]}, "items": [it(y) for y in (x[2] if len(x) > 2 else [])]}
    return {"id": bid(), "type": "list", "data": {"style": "checklist", "meta": {}, "items": [it(x) for x in items]}}


def alt(*items):
    return {"id": bid(), "type": "checklist", "data": {"items": [{"text": x[0], "checked": x[1]} for x in items]}}


def toggle(title, blocks, lv=2):
    return {"id": bid(), "type": "toggle", "data": {"title": title, "level": lv, "blocks": blocks}}


def mkpage(u, title, blocks, parent=None):
    b = {"title": title}
    if parent:
        b["parent_id"] = parent
    s, d, _ = call("POST", "/api/notes", u, b)
    assert s == 200, d
    s2, d2, _ = call("PATCH", f"/api/notes/{d['id']}", u, {"body": json.dumps({"blocks": blocks}), "format": "blocks"})
    assert s2 == 200, d2
    return d["id"]


def mkdb(u, title):
    s, d, _ = call("POST", "/api/notes", u, {"kind": "database", "title": title})
    assert s == 200, d
    return d["id"]


def share(owner, nid, target, role):
    from saga.core import local_ref
    s, d, _ = call("PUT", f"/api/notes/{nid}/shares", owner, {"type": "user", "target": local_ref(target), "role": role})
    assert s == 200, d


def seite(nid):
    """-> {blocks, rev, updated_by, updated} (gespeicherter Stand)"""
    with connect() as c:
        r = c.execute("SELECT body, rev, updated_by, updated, deleted_at FROM note WHERE id=?", (nid,)).fetchone()
    return {"blocks": json.loads(r[0] or "{}").get("blocks") or [], "rev": r[1], "updated_by": r[2], "updated": r[3]}


def versionen(nid):
    with connect() as c:
        return [(r[0], r[1]) for r in c.execute("SELECT uid, body FROM note_version WHERE note_id=? ORDER BY created", (nid,)).fetchall()]


def handy(u, nid, fn):
    """Bearbeitung "am Handy": frisch lesen, fn(bloecke) aendert, mit rev speichern (wie die Apps)."""
    st = seite(nid)
    bl = copy.deepcopy(st["blocks"])
    fn(bl)
    s, d, _ = call("PATCH", f"/api/notes/{nid}", u, {"body": json.dumps({"blocks": bl}), "format": "blocks", "rev": st["rev"]})
    assert s == 200, d
    return d


def punkt_pfade(blocks):
    """{text: (block-index-pfad, item)} - zum gezielten Vergleichen."""
    out = {}

    def gehen(lst):
        for b in lst:
            d = b.get("data") or {}
            if b.get("type") == "checklist":
                for it in d.get("items") or []:
                    out.setdefault(it.get("text"), it)
            if b.get("type") == "list":
                def w(items):
                    for it in items or []:
                        out.setdefault(it.get("content"), it)
                        w(it.get("items"))
                w(d.get("items"))
            if b.get("type") == "toggle":
                gehen(d.get("blocks") or [])
    gehen(blocks)
    return out


def setze(blocks, text, an):
    it = punkt_pfade(blocks)[text]
    if "checked" in it and "content" not in it:
        it["checked"] = an
    else:
        it.setdefault("meta", {})["checked"] = an


def gleich(a, b):
    return json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)


def zustand(tok):
    return call("GET", "/api/raum/v1/zustand", tok)


def liste_in(d, lid):
    return next((x for x in d.get("listen") or [] if x.get("id") == lid), None)


def eid(d, lid, text):
    x = liste_in(d, lid)
    return next((e["id"] for e in (x or {}).get("eintraege") or [] if e["text"] == text), None)


def abhaken(tok, lid, rid):
    return call("POST", f"/api/raum/v1/liste/{lid}/abhaken", tok, {"eintrag": rid})


def eintrag(tok, lid, text, rubrik=None):
    b = {"text": text}
    if rubrik is not None:
        b["rubrik"] = rubrik
    return call("POST", f"/api/raum/v1/liste/{lid}/eintrag", tok, b)


def undo(tok, token):
    return call("POST", "/api/raum/v1/rueckgaengig", tok, {"token": token})


def fg_put(u, did, body):
    return call("PUT", f"/api/settings/raum/{did}/freigaben", u, body)


def einst_setzen(did, e):
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen=?::jsonb WHERE id=?", (json.dumps(e), did))


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rsp-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("note", "raum_device", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rsp-%'")


def settings_wait():
    time.sleep(5.6)


# --- Ablauf ------------------------------------------------------------------------------------------------------------
def einkauf_bloecke():
    return [absatz("Wochenliste"),
            kopf("Obst &amp; Gemüse"),
            liste((f"Äpfel {MARK}", False), ("Bananen", True), ("", False)),
            absatz("Notiz bleibt <b>fett</b>"),
            kopf("Backwaren"),
            alt(("Brot", False), ("Brötchen", False)),
            kopf("Kühlregal"),
            liste(("Milch", False), ("Joghurt", False, [("Natur", False)])),
            toggle("Tiefkühl", [liste(("Pizza", False))]),
            {"id": bid(), "type": "code", "data": {"code": "- [ ] kein Punkt"}}]


def teil_freigaben(did, p):
    from saga import raum_daten as RD
    s, d, _ = call("GET", f"/api/settings/raum/{did}/freigaben", A)
    ids = {x["id"]: x for x in (d.get("auswahl") or {}).get("seiten") or []}
    ok(f"GET freigaben: auswahl.seiten mit eigenen und mit Bearbeiten geteilten Checklisten-Seiten ({s}, {sorted(ids)})",
       s == 200 and d.get("seiten") == [] and {p["ein"], p["b_edit"], p["unter"]} <= set(ids), d)
    nicht = {"ohne Checkliste": p["plain"], "Datenbank-Eintrag": p["zeile"], "Ich-Kern": p["kern"], "unter dem Ich-Kern": p["unter_kern"],
             "nur Ansicht": p["b_view"], "fremd": p["fremd"], "Datenbank": p["db"]}
    ok(f"... nicht in der Auswahl: {', '.join(nicht)}", not (set(nicht.values()) & set(ids)), sorted(ids))
    ok("... eigene/geteilt", ids.get(p["ein"], {}).get("eigene") is True and ids.get(p["b_edit"], {}).get("eigene") is False
       and ids.get(p["ein"], {}).get("bearbeiten") is True, ids)
    ok("... Auswahl der Datenbank-Listen ohne Seiten (eine Seite ist keine Aufgabenquelle)",
       not ({p["ein"], p["b_edit"]} & {x["id"] for x in d["auswahl"]["listen"]}) and d.get("grenzen", {}).get("seiten") == RD.SEITEN_MAX, d)
    for name, nid in nicht.items():
        s, d, _ = fg_put(A, did, {"seiten": [nid]})
        ok(f"PUT seiten {name} -> 400 {RD.CODE_FREIGABE} ({s}, {code(d)})", s == 400 and code(d) == RD.CODE_FREIGABE, d)
    for name, body in (("ID als Text", {"seiten": [str(p["ein"])]}), ("Wahrheitswert", {"seiten": [True]}),
                       ("kein Feld", {"seiten": p["ein"]}), ("zu viele", {"seiten": list(range(1, RD.SEITEN_MAX + 2))}),
                       ("unbekannte ID", {"seiten": [987654321]}), ("Seite unter listen", {"listen": [p["ein"]]})):
        s, d, _ = fg_put(A, did, body)
        ok(f"PUT {name} -> 400 ({s})", s == 400, d)
    s, d, _ = fg_put(A, did, {"seiten": [p["ein"], p["b_edit"], p["ein"]]})
    with connect() as c:
        e = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()[0]
    ok(f"PUT seiten -> 200, Doppelte entfernt, andere Schluessel bleiben ({s})",
       s == 200 and d.get("seiten") == [p["ein"], p["b_edit"]] and e.get("seiten") == [p["ein"], p["b_edit"]]
       and e.get("assistent") == "Saga" and d.get("nicht_verfuegbar", {}).get("seiten") == [], (d, e))
    s, d, _ = fg_put(A, did, {"kalender": []})
    with connect() as c:
        e = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()[0]
    ok(f"PUT nur kalender: seiten unveraendert ({s})", s == 200 and e.get("seiten") == [p["ein"], p["b_edit"]], e)


def teil_zustand(tok, p):
    s, d, raw = zustand(tok)
    x = liste_in(d, p["ein"])
    ok(f"zustand: Seite als Liste mit art seite, bearbeiten, rev ({s})",
       s == 200 and x is not None and x.get("art") == "seite" and x.get("bearbeiten") is True and x.get("titel") == "Einkaufsliste"
       and isinstance(x.get("rev"), int) and x.get("mehr") is False, x)
    texte = [e["text"] for e in (x or {}).get("eintraege") or []]
    ok(f"... flache eintraege: nur offene, ohne leere, ohne Unterseite, verschachtelt und Toggle dabei ({texte})",
       texte == [f"Äpfel {MARK}", "Brot", "Brötchen", "Milch", "Joghurt", "Natur", "Pizza"], texte)
    ids = [e["id"] for e in (x or {}).get("eintraege") or []]
    ok("... IDs: Ganzzahlen (aeltere Displays), eindeutig, > 0",
       all(isinstance(i, int) and not isinstance(i, bool) and 0 < i < 2 ** 53 for i in ids) and len(set(ids)) == len(ids), ids)
    gr = [(g["titel"], [e["text"] for e in g["eintraege"]]) for g in (x or {}).get("gruppen") or []]
    ok(f"... gruppen je Ueberschrift (& als Text, Checkliste alter Art, Toggle-Ueberschrift) ({gr})",
       gr == [("Obst & Gemüse", [f"Äpfel {MARK}"]), ("Backwaren", ["Brot", "Brötchen"]), ("Kühlregal", ["Milch", "Joghurt", "Natur"]),
              ("Tiefkühl", ["Pizza"])], gr)
    ok("... keine Unterseiten-Punkte, kein erledigter Punkt im Zustand", "Unterseitenpunkt" not in raw and "Bananen" not in raw, raw[:300])
    y = liste_in(d, p["b_edit"])
    ok("... geteilte Seite (Bearbeiten) dabei", y is not None and [e["text"] for e in y["eintraege"]] == ["Kaffee"], y)
    return d


def teil_abhaken(tok, p, d):
    pid = p["ein"]
    with connect() as c, c:                      # Seite "eine Weile unberuehrt": die naechste Bearbeitung sichert den Stand
        c.execute("DELETE FROM note_version WHERE note_id=?", (pid,))
    vor = seite(pid)
    nv = len(versionen(pid))
    rid = eid(d, pid, "Brot")
    s, r, _ = abhaken(tok, pid, rid)
    nach = seite(pid)
    erwartet = copy.deepcopy(vor["blocks"])
    setze(erwartet, "Brot", True)
    ok(f"abhaken -> 200 mit Rueckgaengig ({s})", s == 200 and str(r.get("rueckgaengig", "")).startswith("rg_") and r.get("gueltig") == 60, r)
    ok("... nur dieser Punkt geaendert (alle anderen Bloecke gleich)", gleich(nach["blocks"], erwartet), nach["blocks"])
    ok(f"... Revision +1, updated_by = Konto ({vor['rev']} -> {nach['rev']}, {nach['updated_by']})",
       nach["rev"] == vor["rev"] + 1 and nach["updated_by"] == A and nach["updated"] > vor["updated"], nach)
    vs = versionen(pid)
    ok(f"... Version mit dem alten Stand ({nv} -> {len(vs)})", len(vs) == nv + 1 and gleich(json.loads(vs[-1][1])["blocks"], vor["blocks"]), vs[-1:])
    s2, d2, _ = zustand(tok)
    ok("... Zustand ohne Brot, ID der anderen Punkte unveraendert",
       eid(d2, pid, "Brot") is None and eid(d2, pid, "Milch") == eid(d, pid, "Milch"), liste_in(d2, pid))
    s3, r3, _ = abhaken(tok, pid, rid)
    ok(f"zweimal abhaken -> schon_erledigt, nichts geschrieben ({s3})",
       s3 == 200 and r3.get("schon_erledigt") is True and r3.get("rueckgaengig") is None and seite(pid)["rev"] == nach["rev"], r3)
    s4, r4, _ = undo(tok, r["rueckgaengig"])
    ok(f"Rueckgaengig -> wieder_offen, Ausgangsstand byte-gleich ({s4})",
       s4 == 200 and r4.get("wirkung") == "wieder_offen" and gleich(seite(pid)["blocks"], vor["blocks"]), r4)
    s5, r5, _ = undo(tok, r["rueckgaengig"])
    ok(f"Rueckgaengig zweimal -> 410 ({s5})", s5 == 410, r5)
    # Checkliste alter Art und verschachtelter Punkt
    for t_ in ("Natur", "Brötchen"):
        vor = seite(pid)
        s, r, _ = abhaken(tok, pid, eid(d, pid, t_))
        erwartet = copy.deepcopy(vor["blocks"])
        setze(erwartet, t_, True)
        ok(f"abhaken {t_} -> 200, nur dieser Punkt", s == 200 and gleich(seite(pid)["blocks"], erwartet), r)
        undo(tok, r["rueckgaengig"])
    s, r, _ = abhaken(tok, pid, "1")
    ok(f"Eintrag als Text -> 404 ({s})", s == 404, r)


def teil_konflikte(tok, p):
    from saga import raum_daten as RD
    pid = p["ein"]
    s, d, _ = zustand(tok)                       # Stand des Displays
    milch, aepfel = eid(d, pid, "Milch"), eid(d, pid, f"Äpfel {MARK}")
    handy(A, pid, lambda bl: punkt_pfade(bl)["Milch"].__setitem__("content", "Hafermilch"))
    vor = seite(pid)
    s, r, _ = abhaken(tok, pid, milch)
    ok(f"Text am Handy geaendert -> abhaken des alten Punkts 409 {RD.CODE_KONFLIKT}, nichts geschrieben ({s})",
       s == 409 and code(r) == RD.CODE_KONFLIKT and seite(pid)["rev"] == vor["rev"], r)
    handy(A, pid, lambda bl: punkt_pfade(bl)["Brot"].__setitem__("text", "Vollkornbrot"))
    vor = seite(pid)
    s, r, _ = abhaken(tok, pid, aepfel)          # ID aus dem alten Zustand, anderer Punkt am Handy geaendert
    nach = seite(pid)
    erwartet = copy.deepcopy(vor["blocks"])
    setze(erwartet, f"Äpfel {MARK}", True)
    ok(f"anderer Punkt am Handy geaendert -> abhaken aus altem Zustand klappt, Handy-Aenderung bleibt ({s})",
       s == 200 and gleich(nach["blocks"], erwartet) and "Vollkornbrot" in punkt_pfade(nach["blocks"]), r)
    tok_undo = r.get("rueckgaengig")
    handy(A, pid, lambda bl: setze(bl, f"Äpfel {MARK}", False))     # am Handy wieder geoeffnet
    vor = seite(pid)
    s, r, _ = undo(tok, tok_undo)
    ok(f"Rueckgaengig nach Aenderung am Handy -> 409, nichts geschrieben ({s})",
       s == 409 and code(r) == RD.CODE_KONFLIKT and seite(pid)["rev"] == vor["rev"], r)
    # Wettlauf im Prozess: zwischen Lesen und Speichern speichert das Handy
    from saga import raum_seiten as RS
    orig, n = RS.laden, [0]

    def laden_mit_handy(c, owner, nid):
        out = orig(c, owner, nid)
        n[0] += 1
        if n[0] == 1:
            handy(A, pid, lambda bl: bl.append(absatz(f"Handy-Notiz {MARK}")))
        return out
    s, d, _ = zustand(tok)
    k = eid(d, pid, "Pizza")
    RS.laden = laden_mit_handy
    try:
        r = RS.haken(A, A, pid, k, True, "raum:test")
    finally:
        RS.laden = orig
    st = seite(pid)
    ok(f"Wettlauf: Seite zwischen Lesen und Speichern geaendert -> neu gelesen ({n[0]} Lesevorgaenge), beide Aenderungen da",
       n[0] == 2 and punkt_pfade(st["blocks"])["Pizza"]["meta"]["checked"] is True
       and any((b.get("data") or {}).get("text") == f"Handy-Notiz {MARK}" for b in st["blocks"]), (r, n))
    handy(A, pid, lambda bl: setze(bl, "Pizza", False))
    # immer wieder geaendert: nach VERSUCHE Fehlversuchen konflikt, nichts geschrieben
    n[0] = 0

    def laden_immer(c, owner, nid):
        out = orig(c, owner, nid)
        n[0] += 1
        handy(A, pid, lambda bl: bl.append(absatz(f"x{n[0]}")))
        return out
    RS.laden = laden_immer
    try:
        try:
            RS.haken(A, A, pid, k, True, "raum:test")
            art = None
        except RS.Fehler as ex:
            art = ex.art
    finally:
        RS.laden = orig
    ok(f"Seite aendert sich bei jedem Versuch -> konflikt nach {RS.VERSUCHE} Versuchen, Pizza offen ({n[0]}, {art})",
       art == "konflikt" and n[0] == RS.VERSUCHE and punkt_pfade(seite(pid)["blocks"])["Pizza"]["meta"]["checked"] is False)
    handy(A, pid, lambda bl: bl.__setitem__(slice(None), [b for b in bl if not str((b.get("data") or {}).get("text", "")).startswith(("x", "Handy-Notiz"))]))


def teil_hinzufuegen(tok, p):
    from saga import raum_daten as RD
    pid = p["ein"]
    vor = seite(pid)
    s, r, _ = eintrag(tok, pid, f"Butter {MARK}")
    nach = seite(pid)
    neu = nach["blocks"][len(vor["blocks"]):]
    ok(f"Eintrag ohne Rubrik -> 200, Ueberschrift Sonstiges am Ende (Ebene wie die letzte) mit neuer Checkliste ({s})",
       s == 200 and r.get("rubrik") == "Sonstiges" and gleich(nach["blocks"][:len(vor["blocks"])], vor["blocks"]) and len(neu) == 2
       and neu[0]["type"] == "header" and neu[0]["data"] == {"text": "Sonstiges", "level": 2}
       and neu[1]["type"] == "list" and neu[1]["data"]["style"] == "checklist"
       and neu[1]["data"]["items"] == [{"content": f"Butter {MARK}", "meta": {"checked": False}, "items": []}], (r, neu))
    s2, d2, _ = zustand(tok)
    x = liste_in(d2, pid)
    ok("... im Zustand unter Sonstiges, ID wie in der Antwort",
       (x["gruppen"][-1]["titel"], [e["text"] for e in x["gruppen"][-1]["eintraege"]]) == ("Sonstiges", [f"Butter {MARK}"])
       and eid(d2, pid, f"Butter {MARK}") == r["eintrag"]["id"], x)
    s3, r3, _ = undo(tok, r["rueckgaengig"])
    ok(f"Rueckgaengig -> entfernt samt angelegter Checkliste und Ueberschrift, Stand byte-gleich ({s3})",
       s3 == 200 and r3.get("wirkung") == "entfernt" and gleich(seite(pid)["blocks"], vor["blocks"]), seite(pid)["blocks"][-3:])
    s, r, _ = eintrag(tok, pid, "Milch")
    s2, r2, _ = eintrag(tok, pid, "Eier")
    st = seite(pid)
    so = [b for b in st["blocks"] if b["type"] == "header" and b["data"]["text"] == "Sonstiges"]
    ok(f"zwei Eintraege -> eine Ueberschrift Sonstiges, eine Checkliste ({s}, {s2})",
       s == 200 and s2 == 200 and len(so) == 1 and [i["content"] for i in st["blocks"][-1]["data"]["items"]] == ["Milch", "Eier"], st["blocks"][-2:])
    s3, r3, _ = undo(tok, r["rueckgaengig"])
    st = seite(pid)
    ok(f"Rueckgaengig des ersten -> nur Milch weg, Sonstiges bleibt (nicht leer) ({s3})",
       s3 == 200 and [i["content"] for i in st["blocks"][-1]["data"]["items"]] == ["Eier"] and st["blocks"][-2]["data"]["text"] == "Sonstiges", st["blocks"][-2:])
    vor = seite(pid)
    s, r, _ = eintrag(tok, pid, "Baguette", "backwaren")
    erwartet = copy.deepcopy(vor["blocks"])
    for b in erwartet:
        if b["type"] == "checklist":
            b["data"]["items"].append({"text": "Baguette", "checked": False})
    ok(f"Eintrag mit Rubrik (gross/klein egal) -> in die Checkliste alter Art darunter ({s}, {r.get('rubrik')})",
       s == 200 and r.get("rubrik") == "Backwaren" and gleich(seite(pid)["blocks"], erwartet), seite(pid)["blocks"])
    s, r, _ = eintrag(tok, pid, "Kiwi", "Obst & Gemüse")
    st = seite(pid)
    ok(f"Rubrik mit & -> unter Obst & Gemuese ({s})", s == 200 and r.get("rubrik") == "Obst & Gemüse"
       and st["blocks"][2]["data"]["items"][-1]["content"] == "Kiwi", st["blocks"][2])
    s, r, _ = eintrag(tok, pid, "<b>Senf</b> & Ketchup", "Gibt es nicht")
    st = seite(pid)
    ok(f"unbekannte Rubrik -> Sonstiges; HTML als Text gespeichert ({s})",
       s == 200 and r.get("rubrik") == "Sonstiges" and st["blocks"][-1]["data"]["items"][-1]["content"] == "&lt;b&gt;Senf&lt;/b&gt; &amp; Ketchup"
       and r["eintrag"]["text"] == "<b>Senf</b> & Ketchup", (r, st["blocks"][-1]))
    s2, d2, _ = zustand(tok)
    ok("... Zustand zeigt den Text wie eingegeben", eid(d2, pid, "<b>Senf</b> & Ketchup") == r["eintrag"]["id"], liste_in(d2, pid))
    for name, txt, st_, cd in (("leer", "   ", 400, RD.CODE_TEXT), ("zu lang", "x" * 201, 400, RD.CODE_TEXT)):
        s, r, _ = eintrag(tok, pid, txt)
        ok(f"Eintrag {name} -> {st_} {cd} ({s})", s == st_ and code(r) == cd, r)
    from saga import raum_seiten as RS
    alt_max = RS.PUNKTE_MAX
    RS.PUNKTE_MAX = 3
    try:
        try:
            RS.hinzufuegen(A, A, pid, "zu viel", "", "raum:test")
            art = None
        except RS.Fehler as ex:
            art = ex.art
    finally:
        RS.PUNKTE_MAX = alt_max
    ok(f"mehr als PUNKTE_MAX Punkte -> voll ({art})", art == "voll")


def teil_rechte(did, tok, p, tok_c, did_c):
    from saga import raum_daten as RD
    pid = p["ein"]
    # geteilte Seite: abhaken mit Version beim Eigentuemer
    s, d, _ = zustand(tok)
    with connect() as c, c:
        c.execute("DELETE FROM note_version WHERE note_id=?", (p["b_edit"],))
    vor = seite(p["b_edit"])
    s, r, _ = abhaken(tok, p["b_edit"], eid(d, p["b_edit"], "Kaffee"))
    nach = seite(p["b_edit"])
    ok(f"geteilte Seite (Bearbeiten): abhaken -> 200, updated_by = Display-Konto, Version beim Eigentuemer ({s})",
       s == 200 and nach["updated_by"] == A and nach["rev"] == vor["rev"] + 1 and any(u == BB for u, _ in versionen(p["b_edit"])), r)
    share(BB, p["b_edit"], A, "view")
    s, d, _ = zustand(tok)
    s2, r2, _ = abhaken(tok, p["b_edit"], 123)
    s3, r3, _ = undo(tok, r["rueckgaengig"])
    ok(f"auf Ansicht herabgesetzt -> nicht im Zustand, abhaken/Rueckgaengig 403 {RD.CODE_ENTZOGEN} ({s2}, {s3})",
       liste_in(d, p["b_edit"]) is None and s2 == 403 and code(r2) == RD.CODE_ENTZOGEN and s3 == 403 and code(r3) == RD.CODE_ENTZOGEN, (r2, r3))
    s, d, _ = call("GET", f"/api/settings/raum/{did}/freigaben", A)
    ok("... Einstellungen: unter nicht_verfuegbar.seiten", p["b_edit"] in d.get("nicht_verfuegbar", {}).get("seiten", []), d.get("nicht_verfuegbar"))
    # gesperrte Seite
    call("PATCH", f"/api/notes/{pid}", A, {"locked": True})
    s, d, _ = zustand(tok)
    s2, r2, _ = abhaken(tok, pid, eid(d, pid, "Milch") or eid(d, pid, "Eier"))
    s3, r3, _ = eintrag(tok, pid, "X")
    ok(f"gesperrte Seite -> bearbeiten false, abhaken/eintrag 403 {RD.CODE_NUR_LESEN} ({s2}, {s3})",
       liste_in(d, pid)["bearbeiten"] is False and s2 == 403 and code(r2) == RD.CODE_NUR_LESEN and s3 == 403
       and code(r3) == RD.CODE_NUR_LESEN, (r2, r3))
    call("PATCH", f"/api/notes/{pid}", A, {"locked": False})
    # gefaelschte Kennung: Punkt der Unterseite, als waere er auf dieser Seite
    from saga import raum_seiten as RS
    vor_u = seite(p["unter"])
    fake = [x["id"] for x in RS.punkte(pid, vor_u["blocks"])]
    s, r, _ = abhaken(tok, pid, fake[0])
    ok(f"Kennung eines Unterseiten-Punkts -> 409, Unterseite unveraendert ({s})",
       s == 409 and gleich(seite(p["unter"])["blocks"], vor_u["blocks"]) and seite(p["unter"])["rev"] == vor_u["rev"], r)
    # fremdes Konto mit untergeschobener Freigabe
    einst_setzen(did_c, {"seiten": [pid]})
    s, d, _ = zustand(tok_c)
    s2, r2, _ = abhaken(tok_c, pid, fake[0])
    s3, r3, _ = eintrag(tok_c, pid, "Fremd")
    ok(f"fremdes Konto mit untergeschobener Seite -> nicht im Zustand, 403 {RD.CODE_ENTZOGEN} ({s2}, {s3})",
       liste_in(d, pid) is None and s2 == 403 and code(r2) == RD.CODE_ENTZOGEN and s3 == 403, (r2, r3))
    # nachtraeglich als Ich-Kern gebunden (Seite darueber)
    with connect() as c, c:
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.core', ?)", (A, str(p["spaet_eltern"])))
    s, d, _ = zustand(tok)
    s2, r2, _ = eintrag(tok, p["spaet"], "Y")
    ok(f"nachtraeglich unter gebundenem Ich-Kern -> weg, eintrag 403 {RD.CODE_ENTZOGEN} ({s2})",
       liste_in(d, p["spaet"]) is None and s2 == 403 and code(r2) == RD.CODE_ENTZOGEN, r2)
    # Papierkorb
    call("DELETE", f"/api/notes/{p['papier']}", A)
    s, d, _ = zustand(tok)
    s2, r2, _ = eintrag(tok, p["papier"], "Z")
    ok(f"Seite im Papierkorb -> weg, eintrag 403 ({s2})", liste_in(d, p["papier"]) is None and s2 == 403, r2)
    # Freigabe entziehen wirkt sofort
    s, d, _ = zustand(tok)
    k = eid(d, pid, f"Äpfel {MARK}") or eid(d, pid, "Eier")
    s0, d0, _ = fg_put(A, did, {"seiten": []})
    s, d, _ = zustand(tok)
    s2, r2, _ = abhaken(tok, pid, k)
    s3, r3, _ = eintrag(tok, pid, "W")
    ok(f"Freigabe entzogen -> sofort nicht im Zustand, 404 {RD.CODE_NICHT_GEFUNDEN} wie unbekannt (kein Orakel) ({s0}, {s2}, {s3})",
       s0 == 200 and liste_in(d, pid) is None and s2 == 404 and code(r2) == RD.CODE_NICHT_GEFUNDEN and s3 == 404, (r2, r3))


def teil_kaputt():
    """Unlesbarer gespeicherter Inhalt (z. B. beschaedigte Wiederherstellung): nie aus einem leeren Stand schreiben -
    weder Abhaken noch Hinzufuegen ("Sonstiges" anlegen) ersetzt die Seite; Zustand und Auswahl laufen weiter (kein 500)."""
    from saga import raum, raum_seiten as RS
    pid = mkpage(A, "Kaputt", [kopf("Obst"), liste(("Kiwi", False))])
    roh = ('{"blocks": [{"id": "k1", "type": "paragraph", "data": {"text": "Rest bleibt"}}, '
           '{"id": "k2", "type": "list", "data": {"style": "checklist", "items": [')          # abgeschnitten
    with connect() as c, c:
        c.execute("UPDATE note SET body=? WHERE id=?", (roh, pid))

    def body():
        with connect() as c:
            return c.execute("SELECT body FROM note WHERE id=?", (pid,)).fetchone()[0]
    did_k, tok_k = raum.anlegen(A, "Kaputt")
    einst_setzen(did_k, {"seiten": [pid]})
    s, d, _ = zustand(tok_k)
    s2, r2, _ = eintrag(tok_k, pid, f"Birne {MARK}")
    ok(f"unlesbarer Inhalt: Zustand ohne die Seite, Eintrag abgelehnt, Inhalt unveraendert ({s}, {s2})",
       s == 200 and liste_in(d, pid) is None and s2 != 200 and body() == roh, (s2, r2, body()[:200]))
    try:
        RS.hinzufuegen(A, A, pid, "Birne", "", "raum:test")
        art = None
    except RS.Fehler as ex:
        art = ex.art
    ok(f"... raum_seiten.hinzufuegen -> Fehler, nichts geschrieben ({art})", art is not None and body() == roh, body()[:200])
    s3, d3, _ = call("GET", f"/api/settings/raum/{did_k}/freigaben", A)
    ok(f"... Einstellungen: Auswahl ohne die Seite, kein 500 ({s3})",
       s3 == 200 and pid not in [x["id"] for x in (d3.get("auswahl") or {}).get("seiten") or []], d3)
    # 3044 Nachtrag: gespeicherter Inhalt ist gueltiges JSON, aber eine Liste statt eines Block-Dokuments
    for roh in ("[]", "[1]"):
        pid = mkpage(A, "Kaputt Liste", [kopf("Obst"), liste(("Kiwi", False))])
        with connect() as c, c:
            c.execute("UPDATE note SET body=? WHERE id=?", (roh, pid))
        einst_setzen(did_k, {"seiten": [pid]})
        s, d, _ = zustand(tok_k)
        s2, r2, _ = eintrag(tok_k, pid, f"Birne {MARK}")
        try:
            RS.hinzufuegen(A, A, pid, "Birne", "", "raum:test")
            art = None
        except RS.Fehler as ex:
            art = ex.art
        s3, d3, _ = call("GET", f"/api/settings/raum/{did_k}/freigaben", A)
        ok(f"Inhalt {roh}: Zustand ohne die Seite, Eintrag 403, hinzufuegen Fehler, nichts geschrieben, Einstellungen "
           f"kein 500 ({s}, {s2}, {art}, {s3})",
           s == 200 and liste_in(d, pid) is None and s2 == 403 and art is not None and body_von(pid) == roh and s3 == 200
           and pid not in [x["id"] for x in (d3.get("auswahl") or {}).get("seiten") or []], (s2, r2, s3, body_von(pid)[:100]))


def body_von(pid):
    with connect() as c:
        return c.execute("SELECT body FROM note WHERE id=?", (pid,)).fetchone()[0]


def teil_sprache(tok, pid):
    """Schnellweg ohne Schluessel ueber HTTP (nur diese Seite freigegeben)."""
    def sprich(text):
        s, d, _ = call("POST", "/api/raum/v1/sprache", tok, {"text": text})
        return s, d
    s, d = sprich("Setz Quark auf die Einkaufsliste")
    st = seite(pid)
    ok(f"Schnellweg 'Setz Quark auf die Einkaufsliste' -> unter Sonstiges ({s}, {d.get('sagen')})",
       s == 200 and d.get("schnellweg") is True and st["blocks"][-2]["data"]["text"] == "Sonstiges"
       and [i["content"] for i in st["blocks"][-1]["data"]["items"]][-1] == "Quark", (d, st["blocks"][-2:]))
    s, d = sprich("Was steht auf der Einkaufsliste?")
    kt = json.dumps(d.get("karten"), ensure_ascii=False)
    ok(f"Schnellweg lesen -> nur offene Punkte ({s}, {d.get('sagen')})",
       s == 200 and d.get("schnellweg") is True and "Quark" in kt and "Bananen" not in kt and "Bananen" not in (d.get("sagen") or "")
       and "Unterseitenpunkt" not in json.dumps(d, ensure_ascii=False), d)
    s, d = sprich("Hak Quark auf der Einkaufsliste ab")
    ok(f"Schnellweg abhaken ({s}, {d.get('sagen')})", s == 200 and punkt_pfade(seite(pid)["blocks"])["Quark"]["meta"]["checked"] is True, d)


def teil_ki(tok, pid, tok_db):
    """KI-Werkzeuge im Prozess (ohne Modell): Schema, Kontext, Rubrik waehlen, lesen, abhaken."""
    from saga import raum, raum_ki
    dev = raum.aufloesen(tok)[0]
    lg = raum_ki.lage(dev)
    tools = {x["name"]: x for x in raum_ki.werkzeuge(lg)}
    sch = tools.get("liste_hinzufuegen", {}).get("input_schema", {})
    ok("Werkzeug liste_hinzufuegen mit rubrik (strict, alle Felder Pflicht, additionalProperties false)",
       set(sch.get("properties", {})) == {"liste", "eintraege", "rubrik"} and sorted(sch.get("required") or []) == ["eintraege", "liste", "rubrik"]
       and sch.get("additionalProperties") is False and tools["liste_hinzufuegen"].get("strict") is True, sch)
    dev_db = raum.aufloesen(tok_db)[0]
    t_db = {x["name"]: x for x in raum_ki.werkzeuge(raum_ki.lage(dev_db))}
    ok("ohne Seite: liste_hinzufuegen unveraendert (ohne rubrik)", t_db.get("liste_hinzufuegen") == raum_ki.TOOLS["liste_hinzufuegen"], t_db.keys())
    kt = raum_ki.kontext(dev, lg, "de", "abcd1234")
    ok("Kontext: Liste mit rubriken", '"rubriken"' in kt and "Backwaren" in kt and "Obst &amp; Gemüse" not in kt, kt[:600])
    st = {"rid": "abcd1234", "text": "", "karten": [], "aktionen": [], "gelesen": False, "gelesen_je": False, "n_werkzeuge": 0}
    titel = next(x["titel"] for x in lg["listen"] if x["id"] == pid)
    r = raum_ki.w_liste_hinzufuegen(dev, lg, {"liste": titel, "eintraege": ["Mango"], "rubrik": "Obst & Gemüse"}, st)
    blk = seite(pid)["blocks"]
    ok(f"KI: Rubrik gewaehlt -> unter Obst & Gemuese ({r})", r.get("rubrik") == "Obst & Gemüse" and blk[2]["data"]["items"][-1]["content"] == "Mango", r)
    r = raum_ki.w_liste_hinzufuegen(dev, lg, {"liste": titel, "eintraege": ["Salz"], "rubrik": ""}, st)
    ok(f"KI: leere Rubrik -> Sonstiges ({r})", r.get("rubrik") == "Sonstiges" and seite(pid)["blocks"][-1]["data"]["items"][-1]["content"] == "Salz", r)
    r = raum_ki.w_liste_lesen(dev, lg, {"liste": titel}, st)
    rub = {x["rubrik"]: x["offen"] for x in r.get("nach_rubrik") or []}
    ok(f"KI lesen: nur offene, nach Rubrik ({rub})", "Mango" in rub.get("Obst & Gemüse", []) and "Bananen" not in json.dumps(r, ensure_ascii=False)
       and "Quark" not in json.dumps(r, ensure_ascii=False), r)
    r = raum_ki.w_liste_abhaken(dev, lg, {"liste": titel, "eintrag": "mango"}, st)
    ok(f"KI abhaken per Text ({r})", r.get("abgehakt") == "Mango" and punkt_pfade(seite(pid)["blocks"])["Mango"]["meta"]["checked"] is True, r)


def log_scan():
    pth = os.environ.get("SAGA_SERVER_LOG") or os.environ.get("HK_TEST_LOG")
    if not pth or not os.path.exists(pth):
        skip("Log-Scan: kein SAGA_SERVER_LOG")
        return
    with open(pth, encoding="utf-8", errors="replace") as f:
        txt = f.read()
    ok(f"Datenschutz: kein Punkttext im Server-Log ({MARK})", MARK not in txt, [x for x in txt.splitlines() if MARK in x][:3])


def run():
    from saga import raum
    p = {}
    p["ein"] = mkpage(A, "Einkaufsliste", einkauf_bloecke())
    p["unter"] = mkpage(A, "Unterseite", [liste(("Unterseitenpunkt", False))], parent=p["ein"])
    p["plain"] = mkpage(A, "Ohne Checkliste", [absatz("nur Text"), kopf("Ueberschrift")])
    p["db"] = mkdb(A, "Datenbank")
    p["zeile"] = mkpage(A, "Zeile", [liste(("Zeilenpunkt", False))], parent=p["db"])
    p["kern"] = mkpage(A, "Ich-Kern", [liste(("Kernpunkt", False))])
    p["unter_kern"] = mkpage(A, "Unter dem Kern", [liste(("Tief", False))], parent=p["kern"])
    p["spaet_eltern"] = mkpage(A, "Spaeter Kern", [absatz("x")])
    p["spaet"] = mkpage(A, "Spaet", [liste(("Spaetpunkt", False))], parent=p["spaet_eltern"])
    p["papier"] = mkpage(A, "Papier", [liste(("Papierpunkt", False))])
    p["b_edit"] = mkpage(BB, "Familie", [kopf("Getraenke"), liste(("Kaffee", False))])
    p["b_view"] = mkpage(BB, "Nur lesen", [liste(("Zucker", False))])
    p["fremd"] = mkpage(C, "Fremd", [liste(("Fremdpunkt", False))])
    share(BB, p["b_edit"], A, "edit")
    share(BB, p["b_view"], A, "view")
    with connect() as c, c:
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.core', ?)", (BB, str(p["kern"])))   # gebunden von einem anderen Konto
    did, tok = raum.anlegen(A, "Kueche")
    did_c, tok_c = raum.anlegen(C, "Fremd")
    einst_setzen(did, {"assistent": "Saga"})
    teil_freigaben(did, p)
    d = teil_zustand(tok, p)
    teil_abhaken(tok, p, d)
    teil_konflikte(tok, p)
    teil_hinzufuegen(tok, p)
    teil_kaputt()
    did_s, tok_s = raum.anlegen(A, "Sprache")
    einst_setzen(did_s, {"seiten": [p["ein"]]})
    teil_sprache(tok_s, p["ein"])
    did_db, tok_db = raum.anlegen(A, "Nur Datenbank")
    l_db = mkdb(A, "Einkauf DB")
    s, d, _ = call("PATCH", f"/api/notes/{l_db}", A, {"schema": {"props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}],
                                                               "views": [{"id": "a", "name": "A", "type": "table"}], "tasks": {"done": "ok"}}})
    assert s == 200, d
    einst_setzen(did_db, {"listen": [l_db]})
    teil_ki(tok_s, p["ein"], tok_db)
    einst_setzen(did, {"assistent": "Saga", "seiten": [p["ein"], p["b_edit"], p["spaet"], p["papier"]]})
    teil_rechte(did, tok, p, tok_c, did_c)


def main():
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    keep_share = auth.settings(fresh=True).get("share_enabled")
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    auth.save_setting("share_enabled", True)
    for u, n in ((A, "Raum Seiten A"), (BB, "Raum Seiten B"), (C, "Raum Seiten C")):
        auth.create_user(u, PW, n)
    settings_wait()
    try:
        run()
        log_scan()
    finally:
        cleanup()
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))
        if keep_share is not None:
            auth.save_setting("share_enabled", keep_share)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY-SEITEN {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
