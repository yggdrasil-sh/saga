"""Raumdisplay: erledigte Punkte einer Checklisten-Seite blenden aus (Bugs-DB 3044, Nachtrag; saga/raum_seiten.py, raum_daten).

- Erster Blick auf eine Seite: schon abgehakte Punkte sind "Zeitpunkt unbekannt" (Wert 0) und sofort ausgeblendet.
- Neu abgehakt (am Handy/Web): beim naechsten /zustand sichtbar im neuen Feld "erledigt" (id, text, rubrik, rest_s), NIE in
  "eintraege" oder "gruppen" (aeltere Displays zeigten jeden Eintrag dort als offen); nach Ablauf weg; wieder aufgehakt -> sofort
  in "eintraege", Eintrag gestrichen; neu abgehakt -> neuer Zeitpunkt.
- Die Seite wird durch /zustand nie geschrieben (Revision, Version bleiben); /zustand ohne Aenderung schreibt auch die Einstellungen nicht.
- Dauer je Display (GET/PUT /api/settings/raum/{id}/erledigt, 0 = sofort, Standard 60, hoechstens 1440; ungueltig 400, fremd 404).
- Abhaken am Display: genauer Zeitpunkt; POST /liste/{id}/oeffnen macht den Punkt wieder offen (nicht fuer Datenbank-Listen).
- Speicher: nur abgehakte Punkte der freigegebenen Seiten, hoechstens SEIT_MAX je Seite, andere Schluessel bleiben.
Wegwerf-Konten rse-*, raeumt auf. Umgebung: HK_TEST_BASE, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, copy, http.client, json, os, secrets, sys, time, urllib.parse
from itsdangerous import TimestampSigner
import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-Erledigt-123"
A, BB = "rse-a", "rse-b"
MARK = "rse" + secrets.token_hex(3)          # in Punkttexten: darf nicht im Server-Log stehen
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


def einst_of(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    return r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")


def einst_setzen(did, e):
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen=?::jsonb WHERE id=?", (json.dumps(e), did))


def kennung(pid, text):
    from saga import raum_seiten as RS
    return next(p["id"] for p in RS.punkte(pid, seite(pid)["blocks"]) if p["text"] == text)


def erl(d, pid):
    return {e["text"]: e for e in (liste_in(d, pid) or {}).get("erledigt") or []}


def offen(d, pid):
    return [e["text"] for e in (liste_in(d, pid) or {}).get("eintraege") or []]


def gr_texte(d, pid):
    return [e["text"] for g in (liste_in(d, pid) or {}).get("gruppen") or [] for e in g["eintraege"]]


def zurueck(did, pid, text, sek):
    """Den gemerkten Zeitpunkt eines Punkts um sek Sekunden in die Vergangenheit schieben (statt zu warten)."""
    e = einst_of(did)
    k = str(kennung(pid, text))
    e["erledigt_seit"][str(pid)][k] -= sek
    einst_setzen(did, e)


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rse-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("note", "raum_device", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rse-%'")


def settings_wait():
    time.sleep(5.6)


def run():
    from saga import raum, raum_seiten as RS
    pid = mkpage(A, "Einkaufsliste", [kopf("Obst"), liste((f"Apfel {MARK}", False), ("Banane", True), ("Birne", False)),
                                      kopf("Backwaren"), alt(("Brot", False), ("Broetchen", True))])
    dbl = mkdb(A, "Aufgaben")
    s, d, _ = call("PATCH", f"/api/notes/{dbl}", A, {"schema": {"props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}],
                                                              "views": [{"id": "a", "name": "A", "type": "table"}], "tasks": {"done": "ok"}}})
    assert s == 200, d
    did, tok = raum.anlegen(A, "Kueche")
    did_b, tok_b = raum.anlegen(BB, "Fremd")
    einst_setzen(did, {"seiten": [pid], "listen": [dbl], "assistent": "Saga", "theme": "sayuri"})
    # --- erster Blick ----------------------------------------------------------------------------------------------------
    nv = len(versionen(pid))
    s, d, raw = zustand(tok)
    x = liste_in(d, pid)
    ok(f"erster Blick: schon abgehakte Punkte ausgeblendet, erledigt leer ({s})", s == 200 and x is not None and x.get("erledigt") == [], x)
    ok(f"... eintraege/gruppen nur offene ({offen(d, pid)})", offen(d, pid) == [f"Apfel {MARK}", "Birne", "Brot"]
       and gr_texte(d, pid) == offen(d, pid), x)
    sk = (einst_of(did).get("erledigt_seit") or {}).get(str(pid))
    ok(f"... gemerkt als unbekannt (0): {sk}", sk == {str(kennung(pid, "Banane")): 0, str(kennung(pid, "Broetchen")): 0}, sk)
    ok("... andere Schluessel bleiben", einst_of(did).get("theme") == "sayuri" and einst_of(did).get("seiten") == [pid])
    ok("... rubriken_folge in Seitenreihenfolge", x.get("rubriken_folge") == ["Obst", "Backwaren"], x.get("rubriken_folge"))
    b1 = json.dumps(einst_of(did), sort_keys=True)
    zustand(tok); zustand(tok)
    ok("... weitere /zustand schreiben nichts (Einstellungen gleich)", json.dumps(einst_of(did), sort_keys=True) == b1)
    # --- am Handy abgehakt -----------------------------------------------------------------------------------------------
    handy(A, pid, lambda bl: setze(bl, f"Apfel {MARK}", True))
    t0 = time.time()
    s, d, raw = zustand(tok)
    e = erl(d, pid)
    ok(f"neu abgehakt (Handy): sichtbar in erledigt mit Rubrik und Restzeit ({list(e)})",
       list(e) == [f"Apfel {MARK}"] and e[f"Apfel {MARK}"]["rubrik"] == "Obst" and 3590 <= e[f"Apfel {MARK}"]["rest_s"] <= 3600
       and isinstance(e[f"Apfel {MARK}"]["id"], int), e)
    ok(f"... NIE in eintraege/gruppen (alte Displays: alles dort ist offen) ({offen(d, pid)})",
       offen(d, pid) == ["Birne", "Brot"] and gr_texte(d, pid) == ["Birne", "Brot"] and "Banane" not in raw, offen(d, pid))
    st = seite(pid)
    rev_mit_handy = st["rev"]
    for _ in range(3):
        zustand(tok)
    ok(f"die Seite wird durch /zustand nie geschrieben (rev {rev_mit_handy} -> {seite(pid)['rev']}, Versionen {len(versionen(pid))})",
       seite(pid)["rev"] == rev_mit_handy and len(versionen(pid)) <= nv + 1)
    ts = einst_of(did)["erledigt_seit"][str(pid)][str(kennung(pid, f"Apfel {MARK}"))]
    ok(f"... Zeitpunkt ~ erster Blick ({ts - t0:.1f} s)", abs(ts - t0) < 5, ts)
    # --- Ablauf ----------------------------------------------------------------------------------------------------------
    zurueck(did, pid, f"Apfel {MARK}", 3500)
    s, d, _ = zustand(tok)
    r = erl(d, pid).get(f"Apfel {MARK}", {}).get("rest_s")
    ok(f"nach 3500 s: noch sichtbar, Restzeit ~100 s ({r})", r is not None and 90 <= r <= 105, r)
    zurueck(did, pid, f"Apfel {MARK}", 200)
    s, d, _ = zustand(tok)
    ok("nach Ablauf (60 min): weg, auch nicht als offen", erl(d, pid) == {} and f"Apfel {MARK}" not in offen(d, pid), liste_in(d, pid))
    # --- wieder aufgehakt ------------------------------------------------------------------------------------------------
    handy(A, pid, lambda bl: setze(bl, f"Apfel {MARK}", False))
    s, d, _ = zustand(tok)
    ok("wieder aufgehakt: sofort normal offen, kein Eintrag mehr", f"Apfel {MARK}" in offen(d, pid) and erl(d, pid) == {}
       and str(kennung(pid, f"Apfel {MARK}")) not in einst_of(did)["erledigt_seit"][str(pid)], liste_in(d, pid))
    handy(A, pid, lambda bl: setze(bl, f"Apfel {MARK}", True))
    s, d, _ = zustand(tok)
    ok("... erneut abgehakt -> neuer Zeitpunkt, wieder sichtbar", erl(d, pid).get(f"Apfel {MARK}", {}).get("rest_s", 0) >= 3590, erl(d, pid))
    # Text geaendert (abgehakt) -> fuer das Display neu abgehakt
    def umbenennen(bl):
        it = punkt_pfade(bl)[f"Apfel {MARK}"]
        it["content"] = f"Apfel {MARK} gruen"
    handy(A, pid, umbenennen)
    s, d, _ = zustand(tok)
    ok(f"Text eines abgehakten Punkts geaendert -> gilt als neu abgehakt, erscheint noch einmal ({list(erl(d, pid))})",
       list(erl(d, pid)) == [f"Apfel {MARK} gruen"], erl(d, pid))
    # --- Dauer je Display ------------------------------------------------------------------------------------------------
    s, d, _ = call("GET", f"/api/settings/raum/{did}/erledigt", A)
    ok(f"Dauer: Standard 60 ({s}, {d})", s == 200 and d == {"erledigt_min": 60, "max": 1440}, d)
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/erledigt", A, {"erledigt_min": 15})
    s2, z, _ = zustand(tok)
    r = list(erl(z, pid).values())[0]["rest_s"]
    ok(f"Dauer 15 min -> Restzeit <= 900 ({s}, {r}), andere Schluessel bleiben ({einst_of(did).get('theme')})",
       s == 200 and d.get("erledigt_min") == 15 and r <= 900 and einst_of(did).get("theme") == "sayuri" and einst_of(did).get("seiten") == [pid], d)
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/erledigt", A, {"erledigt_min": 0})
    s2, z, _ = zustand(tok)
    ok(f"Dauer 0 -> sofort ausgeblendet ({s})", s == 200 and erl(z, pid) == {} and f"Apfel {MARK} gruen" not in offen(z, pid), liste_in(z, pid))
    call("PUT", f"/api/settings/raum/{did}/erledigt", A, {"erledigt_min": 1440})
    s2, z, _ = zustand(tok)
    ok("Dauer 1440 -> sichtbar", list(erl(z, pid).values())[0]["rest_s"] > 86300, erl(z, pid))
    bad = [call("PUT", f"/api/settings/raum/{did}/erledigt", A, b)[0] for b in
           ({"erledigt_min": -1}, {"erledigt_min": 1441}, {"erledigt_min": "60"}, {"erledigt_min": True}, {"erledigt_min": 1.5}, {"erledigt_min": 5, "x": 1}, {})]
    ok(f"Dauer ungueltig -> 400, Wert bleibt ({bad})", bad == [400] * 7 and einst_of(did).get("erledigt_min") == 1440, bad)
    s1, _, _ = call("GET", f"/api/settings/raum/{did}/erledigt", BB)
    s2, _, _ = call("PUT", f"/api/settings/raum/{did}/erledigt", BB, {"erledigt_min": 5})
    ok(f"Dauer: fremdes Display 404 ({s1}, {s2}), Wert unveraendert", s1 == 404 and s2 == 404 and einst_of(did).get("erledigt_min") == 1440)
    s3, _, _ = call("PUT", f"/api/settings/raum/{did}/erledigt", None, {"erledigt_min": 5})
    ok(f"Dauer: ohne Anmeldung 401 ({s3})", s3 == 401)
    call("PUT", f"/api/settings/raum/{did}/erledigt", A, {"erledigt_min": 60})
    # --- am Display abhaken / wieder aufhaken ----------------------------------------------------------------------------
    s, d, _ = zustand(tok)
    rid = next(e["id"] for e in liste_in(d, pid)["eintraege"] if e["text"] == "Birne")
    t1 = time.time()
    s, r, _ = call("POST", f"/api/raum/v1/liste/{pid}/abhaken", tok, {"eintrag": rid})
    ts = einst_of(did)["erledigt_seit"][str(pid)].get(str(rid))
    ok(f"Abhaken am Display: genauer Zeitpunkt sofort gemerkt ({s}, {ts and ts - t1:.1f} s)", s == 200 and ts and abs(ts - t1) < 3, r)
    s, d, _ = zustand(tok)
    ok("... im naechsten /zustand sichtbar als erledigt", erl(d, pid).get("Birne", {}).get("rest_s", 0) >= 3590 and "Birne" not in offen(d, pid), liste_in(d, pid))
    rev = seite(pid)["rev"]
    s, r, _ = call("POST", f"/api/raum/v1/liste/{pid}/oeffnen", tok, {"eintrag": rid})
    s2, d, _ = zustand(tok)
    ok(f"Tipp auf erledigten Punkt: oeffnen -> sofort wieder offen ({s}, {r})",
       s == 200 and r.get("ok") is True and "Birne" in offen(d, pid) and "Birne" not in erl(d, pid) and seite(pid)["rev"] == rev + 1, r)
    s, r, _ = call("POST", f"/api/raum/v1/liste/{pid}/oeffnen", tok, {"eintrag": rid})
    ok(f"oeffnen eines offenen Punkts -> schon_offen, nichts geschrieben ({s})", s == 200 and r.get("schon_offen") is True and seite(pid)["rev"] == rev + 1, r)
    s, r, _ = call("POST", f"/api/raum/v1/liste/{dbl}/oeffnen", tok, {"eintrag": 1})
    s2, r2, _ = call("POST", f"/api/raum/v1/liste/{pid}/oeffnen", tok, {"eintrag": "x"})
    s3, r3, _ = call("POST", f"/api/raum/v1/liste/{pid}/oeffnen", tok_b, {"eintrag": rid})
    s4, r4, _ = call("POST", f"/api/raum/v1/liste/{pid}/oeffnen", tok, {"eintrag": 123})
    ok(f"oeffnen: Datenbank-Liste 404, Text 404, fremdes Display 404, unbekannter Punkt 409 ({s}, {s2}, {s3}, {s4})",
       (s, s2, s3, s4) == (404, 404, 404, 409), (r, r2, r3, r4))
    # --- Speicher begrenzt -----------------------------------------------------------------------------------------------
    ids = list(range(1, 601))
    n = RS.seit_abgleich({"1": 5}, ids, 1000)
    ok(f"Speicher: hoechstens SEIT_MAX Punkte je Seite ({len(n)}), schon gemerkte bleiben", len(n) == RS.SEIT_MAX and n["1"] == 5, len(n))
    n = RS.seit_abgleich(None, ids, 1000)
    ok("... erster Blick: alle 0, ebenfalls begrenzt", len(n) == RS.SEIT_MAX and all(v == 0 for v in n.values()), len(n))
    n = RS.seit_abgleich({"1": 5, "2": 6, "99": 7}, [2, 3], 1000)
    ok(f"... nicht mehr abgehakte/verschwundene fallen weg, neue = jetzt ({n})", n == {"2": 6, "3": 1000}, n)
    e = einst_of(did)
    e["erledigt_seit"]["4242"] = {"1": 1}
    einst_setzen(did, e)
    zustand(tok)
    ok("... Eintraege von Seiten ohne Freigabe werden entfernt", list(einst_of(did)["erledigt_seit"]) == [str(pid)], einst_of(did).get("erledigt_seit"))
    sz = len(json.dumps(einst_of(did)))
    ok(f"... Einstellungen klein ({sz} Byte)", sz < 2000, sz)
    # Kein Punkttext im Log (Gemerkt werden nur Kennungen)
    ok("... gemerkt werden nur Kennungen und Zeiten, kein Text", MARK not in json.dumps(einst_of(did)))
    # --- Pruefung: Rubrik nur mit erledigten Punkten bleibt an ihrem Platz ----------------------------------------------
    p2 = mkpage(A, "Zweite Liste", [kopf("Obst"), liste(("Kiwi", False)), kopf("Backwaren"), liste(("Mehl", False), ("Hefe", False))])
    e = einst_of(did)
    e["seiten"] = [pid, p2]
    einst_setzen(did, e)
    zustand(tok)
    handy(A, p2, lambda bl: setze(bl, "Kiwi", True))
    s, d, _ = zustand(tok)
    x = liste_in(d, p2)
    ok(f"Rubrik nur noch mit erledigten Punkten: rubriken_folge in Seitenreihenfolge ({x.get('rubriken_folge')})",
       x.get("rubriken_folge") == ["Obst", "Backwaren"] and list(erl(d, p2)) == ["Kiwi"], x)
    # --- Pruefung: kein Schwall nach Entzug der (letzten) Freigabe ------------------------------------------------------
    e = einst_of(did)
    e["seiten"] = []
    einst_setzen(did, e)
    zustand(tok)
    ok(f"letzte Seiten-Freigabe entzogen -> Eintraege vergessen ({einst_of(did).get('erledigt_seit')})",
       not (einst_of(did).get("erledigt_seit") or {}), einst_of(did).get("erledigt_seit"))
    handy(A, p2, lambda bl: setze(bl, "Mehl", True))
    e = einst_of(did)
    e["seiten"] = [p2]
    einst_setzen(did, e)
    s, d, _ = zustand(tok)
    ok(f"... spaeter wieder freigegeben: inzwischen Abgehaktes nicht als 'gerade erledigt' ({list(erl(d, p2))})",
       erl(d, p2) == {} and offen(d, p2) == ["Hefe"], liste_in(d, p2))
    # --- Pruefung: kein Schwall nach Papierkorb + Wiederherstellen; oeffnen dort 403 ----------------------------------------
    kiwi = kennung(p2, "Kiwi")
    call("DELETE", f"/api/notes/{p2}", A)
    s, d, _ = zustand(tok)
    s2, r2, _ = call("POST", f"/api/raum/v1/liste/{p2}/oeffnen", tok, {"eintrag": kiwi})
    ok(f"Papierkorb: nicht im Zustand, Eintrag vergessen, oeffnen 403 ({s2}, {code(r2)})",
       liste_in(d, p2) is None and str(p2) not in (einst_of(did).get("erledigt_seit") or {}) and s2 == 403, r2)
    st = seite(p2)
    bl = copy.deepcopy(st["blocks"])
    setze(bl, "Hefe", True)
    with connect() as c, c:
        c.execute("UPDATE note SET body=?, deleted_at=NULL WHERE id=?", (json.dumps({"blocks": bl}), p2))
    s, d, _ = zustand(tok)
    ok(f"... wiederhergestellt: waehrenddessen Abgehaktes nicht als 'gerade erledigt' ({list(erl(d, p2))})",
       liste_in(d, p2) is not None and erl(d, p2) == {} and offen(d, p2) == [], liste_in(d, p2))
    # --- Pruefung: oeffnen auf gesperrter Seite und mit Leserecht -------------------------------------------------------
    call("PATCH", f"/api/notes/{p2}", A, {"locked": True})
    rev = seite(p2)["rev"]
    s2, r2, _ = call("POST", f"/api/raum/v1/liste/{p2}/oeffnen", tok, {"eintrag": kiwi})
    ok(f"gesperrte Seite: oeffnen 403 nur_lesen, Seite unveraendert ({s2}, {code(r2)})",
       s2 == 403 and code(r2) == "raum_nur_lesen" and seite(p2)["rev"] == rev, r2)
    call("PATCH", f"/api/notes/{p2}", A, {"locked": False})
    pb = mkpage(BB, "Fremde Liste", [liste(("Salz", True))])
    share(BB, pb, A, "view")
    e = einst_of(did)
    e["seiten"] = [p2, pb]
    einst_setzen(did, e)
    salz = kennung(pb, "Salz")
    rev = seite(pb)["rev"]
    s2, r2, _ = call("POST", f"/api/raum/v1/liste/{pb}/oeffnen", tok, {"eintrag": salz})
    ok(f"nur Leserecht: oeffnen 403 entzogen, Seite unveraendert ({s2}, {code(r2)})",
       s2 == 403 and code(r2) == "raum_entzogen" and seite(pb)["rev"] == rev and punkt_pfade(seite(pb)["blocks"])["Salz"]["meta"]["checked"] is True, r2)
    # --- Pruefung: gleichzeitige Schreiber auf einstellungen verlieren nichts ---------------------------------------------
    import threading
    fehler = []
    zustand(tok)

    def merken():
        try:
            for i in range(40):
                RS.seit_speichern(did, p2, [1000 + i, 2000 + (i % 3)], time.time(), [p2, pb])
                RS.haken_gemerkt(did, p2, 3000 + i, time.time())
        except Exception as ex:  # noqa: BLE001
            fehler.append(repr(ex))

    def besitzer():
        try:
            for i in range(40):
                with connect() as c, c:
                    c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?",
                              (json.dumps({"theme": ("hell", "dunkel")[i % 2], "zaehler": i}), did))
        except Exception as ex:  # noqa: BLE001
            fehler.append(repr(ex))
    th = [threading.Thread(target=f) for f in (merken, merken, besitzer)]
    [x.start() for x in th]
    [x.join(120) for x in th]
    e = einst_of(did)
    ok(f"gleichzeitig /zustand-Speicher und Besitzer-PUT: kein Wert verloren ({fehler}, {e.get('zaehler')}, {e.get('theme')})",
       not fehler and e.get("zaehler") == 39 and e.get("theme") == "dunkel" and e.get("seiten") == [p2, pb]
       and isinstance(e.get("erledigt_seit", {}).get(str(p2)), dict) and e.get("erledigt_min") == 60, e)


def main():
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    for u, n in ((A, "Raum Erledigt A"), (BB, "Raum Erledigt B")):
        auth.create_user(u, PW, n)
    settings_wait()
    try:
        run()
    finally:
        cleanup()
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY-ERLEDIGT {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
