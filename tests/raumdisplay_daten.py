"""Raumdisplay: Daten-Endpunkte (Bugs-DB 2959, saga/raum_daten.py).

- Freigaben-API des Besitzers (/api/settings/raum/{id}/freigaben, Sitzung + X-Saga): Auswahl nur mit Aufgabenquellen,
  auf die der Besitzer Zugriff hat (eigene und geteilte, ab 'view'); keine Datenbank ohne Zuordnung, keine fremde oder
  unbekannte ID, falsche Typen, zu viele, unbekannte Schluessel -> 400; fremdes Display -> 404; andere Schluessel in
  raum_device.einstellungen bleiben; ohne X-Saga 401; sgr_ -> 403 raum_scope.
- GET /api/raum/v1/zustand: offene Eintraege der freigegebenen Listen (erledigte fehlen), bearbeiten je Rolle, Felder
  fuer HA (leer), Zeitzone; nicht freigegebene und entzogene Listen fehlen.
- Eintrag/Abhaken wirken in der Datenbank (Besitzer als Handelnder, Live-Kanal ueber die normalen Wege); Text-Grenzen;
  nicht freigegeben -> 403 raum_nicht_freigegeben; fremde/unbekannte Liste, fremder Eintrag -> 404 (gleiche Antwort);
  nur Ansichtsrecht -> 403 raum_nur_lesen; Freigabe dem Besitzer entzogen -> 403 raum_entzogen.
- Rueckgaengig: innerhalb 60 s (Abhaken -> vorheriger Wert, eigener Eintrag -> Papierkorb, selbst angelegter Eintrag in fremder geteilter
  Liste -> ebenfalls Papierkorb des Eigentuemers, nur ohne Unterseiten, sonst abgehakt), zweimal, von einem anderen Display (verbraucht nichts), abgelaufen, Konflikt nach fremder Aenderung,
  Rechte zur Zeit des Zuruecknehmens.
- Gesperrtes Display -> 403 raum.CODE_GESPERRT; Rate-Limit schreibender Aufrufe -> 429 raum_zu_viele.
- Kalender (Radicale der Testumgebung, HK_TEST_CALDAV): nur freigegebene Kalender erscheinen (auch ein in Saga
  ausgeblendeter), ein nicht erreichbarer Kalender kippt den Zustand nicht (erreichbar: false).
- Datenschutz: Listentexte und Termintitel nicht im Server-Log (SAGA_SERVER_LOG, wenn gesetzt).
Wegwerf-Konten rdd-*, raeumt auf. Umgebung: HK_TEST_BASE, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, http.client, json, os, secrets, sys, time, urllib.parse
from datetime import datetime, timedelta, timezone
from itsdangerous import TimestampSigner
import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-Daten-123"
A, BB, C = "rdd-a", "rdd-b", "rdd-c"
MARK = "rdd" + secrets.token_hex(3)          # in Texten: darf nicht im Server-Log stehen
RAD = os.environ.get("HK_TEST_CALDAV", "")
RAD_AUTH = ("test", "geheim-app-pw-123")
res = []


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:400]}"), flush=True)


def skip(n):
    print("SKIP", n, flush=True)


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None, xsaga=True):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de"}
    if xsaga:
        h["X-Saga"] = "1"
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


def req_hdr(m, p, tok):
    """Wie call, aber -> (status, kopfzeilen klein, text)."""
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    c.request(m, p, headers={"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de",
                             "X-Saga": "1", "Authorization": "Bearer " + tok})
    r = c.getresponse()
    raw = r.read().decode("utf-8", "replace")
    hd = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, hd, raw


def code(d):
    return d.get("code") if isinstance(d, dict) else None


def mkdb(u, title, schema):
    s, d, _ = call("POST", "/api/notes", u, {"kind": "database", "title": title})
    assert s == 200, d
    s2, d2, _ = call("PATCH", f"/api/notes/{d['id']}", u, {"schema": schema})
    assert s2 == 200, d2
    return d["id"]


def mkrow(u, db, title, props=None):
    s, d, _ = call("POST", "/api/notes", u, {"parent_id": db, "title": title, "props": props or {}})
    assert s == 200, d
    return d["id"]


def share(owner, nid, target, role):
    from saga.core import local_ref
    s, d, _ = call("PUT", f"/api/notes/{nid}/shares", owner, {"type": "user", "target": local_ref(target), "role": role})
    assert s == 200, d


def unshare(owner, nid, target):
    from saga.core import local_ref
    s, d, _ = call("DELETE", f"/api/notes/{nid}/shares", owner, {"type": "user", "target": local_ref(target)})
    assert s == 200, d


def note(nid):
    with connect() as c:
        r = c.execute("SELECT title, props, deleted_at, uid, parent_id, created_by, updated_by FROM note WHERE id=?", (nid,)).fetchone()
    if not r:
        return None
    p = r[1] if isinstance(r[1], dict) else json.loads(r[1] or "{}")
    return {"title": r[0], "props": p, "deleted": r[2] is not None, "uid": r[3], "parent": r[4], "created_by": r[5], "updated_by": r[6]}


def rows_of(db):
    with connect() as c:
        return {r[1]: r[0] for r in c.execute("SELECT id, title FROM note WHERE parent_id=? AND deleted_at IS NULL", (db,)).fetchall()}


def zustand(tok):
    return call("GET", "/api/raum/v1/zustand", tok)


def liste_in(d, lid):
    return next((x for x in d.get("listen") or [] if x.get("id") == lid), None)


def texte(d, lid):
    x = liste_in(d, lid)
    return [e["text"] for e in x["eintraege"]] if x else None


def eintrag(tok, lid, text):
    return call("POST", f"/api/raum/v1/liste/{lid}/eintrag", tok, {"text": text})


def abhaken(tok, lid, rid):
    return call("POST", f"/api/raum/v1/liste/{lid}/abhaken", tok, {"eintrag": rid})


def undo(tok, token):
    return call("POST", "/api/raum/v1/rueckgaengig", tok, {"token": token})


def fg_put(u, did, body):
    return call("PUT", f"/api/settings/raum/{did}/freigaben", u, body)


CB = {"props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}], "views": [{"id": "a", "name": "A", "type": "table"}],
      "tasks": {"done": "ok"}}
STATUS = {"props": [{"id": "st", "name": "Status", "type": "select", "status": True, "options": [
    {"id": "neu", "name": "Neu", "group": "todo"}, {"id": "lauf", "name": "Läuft", "group": "doing"},
    {"id": "fertig", "name": "Fertig", "group": "done"}]}], "views": [{"id": "a", "name": "A", "type": "table"}],
    "tasks": {"done": "st", "open_value": "neu"}}
PLAIN = {"props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}], "views": [{"id": "a", "name": "A", "type": "table"}]}


def settings_wait():
    time.sleep(5.6)


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rdd-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("note", "raum_device", "cal_account", "task_source"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rdd-%'")


def run():
    from saga import raum
    from saga import raum_daten as RD
    l_ein = mkdb(A, "Einkauf", CB)
    l_putz = mkdb(A, "Putzplan", STATUS)
    l_plain = mkdb(A, "Ohne Zuordnung", PLAIN)
    l_nf = mkdb(A, "Nicht freigegeben", CB)
    l_fam = mkdb(BB, "Familie", CB)
    l_lesen = mkdb(BB, "Nur lesen", CB)
    l_fremd = mkdb(C, "Fremd", CB)
    share(BB, l_fam, A, "edit")
    share(BB, l_lesen, A, "view")
    r_milch = mkrow(A, l_ein, f"Milch {MARK}")
    mkrow(A, l_ein, f"Brot {MARK}", {"ok": True})
    r_bad = mkrow(A, l_putz, "Bad", {"st": "lauf"})
    r_fremd = mkrow(C, l_fremd, "Fremder Eintrag")
    r_lesen = mkrow(BB, l_lesen, "Zucker")
    mkrow(BB, l_fam, "Kaffee")
    did1, t1 = raum.anlegen(A, "Kueche")
    did2, t2 = raum.anlegen(A, "Flur")
    _, t3 = raum.anlegen(A, "Bremse")
    did4, t4 = raum.anlegen(A, "Gesperrt")
    didc, tc = raum.anlegen(C, "Fremdes Display")
    with connect() as c, c:                      # anderer Schluessel in einstellungen (z. B. Ticket 5/6) muss bleiben
        c.execute("UPDATE raum_device SET einstellungen=?::jsonb WHERE id=?", (json.dumps({"assistent": "Saga", "wake": "hey saga"}), did1))

    # --- Freigaben-API --------------------------------------------------------------------------------------------
    s, d, _ = call("GET", f"/api/settings/raum/{did1}/freigaben", A)
    ids = {x["id"]: x for x in (d.get("auswahl") or {}).get("listen") or []}
    ok(f"GET freigaben: leer, Auswahl mit eigenen und geteilten Aufgabenquellen ({s}, {sorted(ids)})",
       s == 200 and d.get("listen") == [] and d.get("kalender") == [] and {l_ein, l_putz, l_nf, l_fam, l_lesen} <= set(ids)
       and l_plain not in ids and l_fremd not in ids, d)
    ok("... Auswahl: eigene/bearbeiten je Rolle", ids.get(l_ein, {}).get("eigene") is True and ids.get(l_fam, {}).get("eigene") is False
       and ids.get(l_fam, {}).get("bearbeiten") is True and ids.get(l_lesen, {}).get("bearbeiten") is False, ids)
    for who, did, name in ((C, did1, "fremdes Display (anderes Konto)"), (A, didc, "Display eines anderen Kontos"), (A, 999999999, "unbekannte ID")):
        s, d, _ = call("GET", f"/api/settings/raum/{did}/freigaben", who)
        s2, d2, _ = fg_put(who, did, {"listen": []})
        ok(f"{name}: GET/PUT -> 404 ({s}, {s2})", s == 404 and s2 == 404, (d, d2))
    s, _, _ = call("GET", f"/api/settings/raum/{did1}/freigaben", A, xsaga=False)
    ok(f"ohne X-Saga -> 401 ({s})", s == 401)
    for m, body in (("GET", None), ("PUT", {"listen": [l_ein]})):
        s, d, _ = call(m, f"/api/settings/raum/{did1}/freigaben", t1, body)
        ok(f"sgr_ an der Freigaben-API ({m}) -> 403 {raum.CODE_SCOPE} ({s})", s == 403 and code(d) == raum.CODE_SCOPE, d)
    bad = [("ohne Aufgaben-Zuordnung", {"listen": [l_plain]}, 400, RD.CODE_FREIGABE),
           ("fremde Liste (kein Zugriff)", {"listen": [l_fremd]}, 400, RD.CODE_FREIGABE),
           ("unbekannte ID", {"listen": [987654321]}, 400, RD.CODE_FREIGABE),
           ("negative ID", {"listen": [-5]}, 400, RD.CODE_FREIGABE),
           ("normale Seite statt Datenbank", {"listen": [r_milch]}, 400, RD.CODE_FREIGABE),
           ("ID als Text", {"listen": [str(l_ein)]}, 400, None),
           ("Wahrheitswert", {"listen": [True]}, 400, None),
           ("kein Feld", {"listen": l_ein}, 400, None),
           ("zu viele", {"listen": list(range(1, RD.LISTEN_MAX + 2))}, 400, None),
           ("unbekannter Schluessel", {"listen": [l_ein], "aktionen": []}, 400, None),
           ("leerer Koerper", {}, 400, None),
           ("fremder Kalender", {"kalender": ["1-abcdef0123"]}, 400, RD.CODE_FREIGABE),
           ("Kalender zu lang", {"kalender": ["x" * 41]}, 400, None)]
    for name, body, st, cd in bad:
        s, d, _ = fg_put(A, did1, body)
        ok(f"PUT {name} -> {st}{' ' + cd if cd else ''} ({s}, {code(d)})", s == st and (cd is None or code(d) == cd), d)
    s, d, _ = fg_put(A, did1, {"listen": [l_ein, l_putz, l_fam, l_lesen, l_ein]})
    with connect() as c:
        e = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did1,)).fetchone()[0]
    ok(f"PUT listen -> 200, Doppelte entfernt, andere Schluessel bleiben ({s}, {e})",
       s == 200 and d.get("listen") == [l_ein, l_putz, l_fam, l_lesen] and e.get("assistent") == "Saga"
       and e.get("wake") == "hey saga" and e.get("listen") == [l_ein, l_putz, l_fam, l_lesen], (d, e))
    s, d, _ = fg_put(A, did1, {"kalender": []})
    with connect() as c:
        e = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did1,)).fetchone()[0]
    ok(f"PUT nur kalender: listen unveraendert ({s})", s == 200 and e.get("listen") == [l_ein, l_putz, l_fam, l_lesen]
       and e.get("kalender") == [] and e.get("assistent") == "Saga", e)
    fg_put(A, did2, {"listen": [l_ein]})
    fg_put(A, did4, {"listen": [l_ein]})

    # --- Zustand --------------------------------------------------------------------------------------------------
    s, d, raw = zustand(t1)
    ok(f"zustand -> 200 mit Zeit, Zeitzone, HA-Platzhaltern ({s})", s == 200 and isinstance(d.get("zeit"), (int, float))
       and d.get("zeitzone") and d.get("heute") and d.get("ha_anzeigen") == [] and d.get("aktionen") == []
       and d.get("termine") == [] and d.get("kalender") == [], d)
    ok(f"zustand: genau die freigegebenen Listen in Reihenfolge ({[x['id'] for x in d.get('listen') or []]})",
       [x["id"] for x in d.get("listen") or []] == [l_ein, l_putz, l_fam, l_lesen], d.get("listen"))
    ok(f"zustand: nur offene Eintraege ({texte(d, l_ein)})", texte(d, l_ein) == [f"Milch {MARK}"], texte(d, l_ein))
    ok("zustand: bearbeiten je Recht (geteilt mit Ansicht -> false)", liste_in(d, l_ein)["bearbeiten"] is True
       and liste_in(d, l_fam)["bearbeiten"] is True and liste_in(d, l_lesen)["bearbeiten"] is False
       and texte(d, l_lesen) == ["Zucker"] and texte(d, l_putz) == ["Bad"], d.get("listen"))
    ok("zustand: Eintrag-IDs dabei, keine Konten-/Eigentuemer-Namen", liste_in(d, l_ein)["eintraege"][0]["id"] == r_milch
       and BB not in raw and C not in raw, raw[:300])
    s, d, _ = call("GET", "/api/raum/v1/zustand", A)
    ok(f"zustand mit Sitzung statt sgr_ -> 401 ({s})", s == 401, d)
    t_exp_start = time.time()

    # --- Eintrag --------------------------------------------------------------------------------------------------
    s, d, _ = eintrag(t1, l_ein, f"  Butter\n {MARK} ")
    rid = (d.get("eintrag") or {}).get("id")
    n = note(rid) if rid else None
    ok(f"Eintrag -> 200 mit rueckgaengig-Token ({s})", s == 200 and str(d.get("rueckgaengig", "")).startswith("rg_")
       and d.get("gueltig") == 60 and d["eintrag"]["text"] == f"Butter {MARK}", d)
    ok("... wirkt in der Datenbank: Zeile in der Liste, offen, Besitzer als Handelnder", n and n["parent"] == l_ein and n["uid"] == A
       and n["title"] == f"Butter {MARK}" and not n["deleted"] and n["props"].get("ok") is not True and n["created_by"] == A, n)
    tok_butter = d.get("rueckgaengig")
    s, d, _ = zustand(t1)
    ok("... erscheint im Zustand", f"Butter {MARK}" in (texte(d, l_ein) or []), texte(d, l_ein))
    s, d, _ = eintrag(t1, l_ein, "x" * 200)
    tok_200 = d.get("rueckgaengig")
    ok(f"Eintrag mit 200 Zeichen -> 200 ({s})", s == 200, d)
    for name, body in (("201 Zeichen", {"text": "x" * 201}), ("leer", {"text": "  \n "}), ("kein Text", {"text": 5}), ("fehlt", {})):
        s, d, _ = call("POST", f"/api/raum/v1/liste/{l_ein}/eintrag", t2, body)
        ok(f"Eintrag {name} -> 400 {RD.CODE_TEXT} ({s})", s == 400 and code(d) == RD.CODE_TEXT, d)
    s, d, _ = eintrag(t1, l_nf, "Nein")
    ok(f"nicht freigegebene eigene Liste -> 403 {RD.CODE_NICHT_FREIGEGEBEN} ({s})", s == 403 and code(d) == RD.CODE_NICHT_FREIGEGEBEN, d)
    s, d, raw1 = eintrag(t2, l_fremd, "Nein")
    s2, d2, raw2 = eintrag(t2, 987654321, "Nein")
    ok(f"fremde Liste und unbekannte ID -> 404 {RD.CODE_NICHT_GEFUNDEN}, gleiche Antwort ({s}, {s2})",
       s == 404 and s2 == 404 and code(d) == RD.CODE_NICHT_GEFUNDEN and raw1 == raw2, (raw1, raw2))
    ok("... fremde Liste unveraendert", rows_of(l_fremd) == {"Fremder Eintrag": r_fremd}, rows_of(l_fremd))
    # Kein Orakel ueber die Seiten des Besitzers: nur eine freigebbare Liste (Aufgabenquelle mit Zugriff) bekommt 403,
    # jede andere Seite (normale Seite, Datenbank ohne Zuordnung) dieselbe 404 wie eine unbekannte ID - byte-gleich
    s, d, _ = call("POST", "/api/notes", A, {"title": "Tagebuch"})
    p_a = d.get("id")
    for name, lid in (("normale Seite des Besitzers", p_a), ("eigene Datenbank ohne Zuordnung", l_plain), ("Zeile des Besitzers", r_milch)):
        s, d, raw = eintrag(t2, lid, "Nein")
        ok(f"Eintrag: {name} -> 404, byte-gleich zu unbekannt ({s})", s == 404 and raw == raw2, (raw, raw2))
        s, d, raw = abhaken(t2, lid, r_milch)
        s9, _, raw9 = abhaken(t2, 987654321, r_milch)
        ok(f"Abhaken: {name} -> 404, byte-gleich zu unbekannt ({s})", s == 404 and s9 == 404 and raw == raw9 == raw2, (raw, raw9))
    ok("... Milch unveraendert offen", note(r_milch)["props"].get("ok") is not True)
    l_x = mkdb(A, "Wird abgewaehlt", CB)
    fg_put(A, did2, {"listen": [l_ein, l_x]})
    s, d, _ = eintrag(t2, l_x, "Wird bleiben")
    tok_x, r_x = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    call("PATCH", f"/api/notes/{l_x}", A, {"schema": dict(CB, tasks=None)})
    fg_put(A, did2, {"listen": [l_ein]})
    s, d, raw = undo(t2, tok_x)
    ok(f"Rueckgaengig: Liste abgewaehlt und keine Aufgabenquelle mehr -> 404, byte-gleich zu unbekannt ({s})",
       s == 404 and raw == raw2 and r_x and not note(r_x)["deleted"], (raw, raw2))
    s, d, _ = eintrag(t1, l_lesen, "Nein")
    ok(f"nur Ansichtsrecht -> Eintrag 403 {RD.CODE_NUR_LESEN} ({s})", s == 403 and code(d) == RD.CODE_NUR_LESEN, d)
    ok("... nichts angelegt", set(rows_of(l_lesen)) == {"Zucker"}, rows_of(l_lesen))
    s, d, _ = eintrag(t1, l_fam, f"Tee {MARK}")
    fam_rid = (d.get("eintrag") or {}).get("id")
    n = note(fam_rid) if fam_rid else None
    ok(f"geteilte Liste mit Bearbeiten: Eintrag -> 200, Zeile gehoert der Eigentuemerin der Datenbank ({s})",
       s == 200 and n and n["uid"] == BB and n["parent"] == l_fam and n["created_by"] == A, (d, n))
    tok_fam = d.get("rueckgaengig")

    # --- Abhaken --------------------------------------------------------------------------------------------------
    s, d, _ = abhaken(t1, l_ein, r_milch)
    tok_milch = d.get("rueckgaengig")
    ok(f"Abhaken -> 200 mit Token, in der Datenbank erledigt ({s})", s == 200 and str(tok_milch).startswith("rg_")
       and note(r_milch)["props"].get("ok") is True and note(r_milch)["updated_by"] == A, (d, note(r_milch)))
    s, d, _ = zustand(t1)
    ok("... fehlt im Zustand", f"Milch {MARK}" not in (texte(d, l_ein) or []), texte(d, l_ein))
    s, d, _ = abhaken(t1, l_ein, r_milch)
    ok(f"nochmal abhaken -> 200 schon_erledigt ohne Token ({s})", s == 200 and d.get("schon_erledigt") is True and d.get("rueckgaengig") is None, d)
    for name, lid, row_ in (("Eintrag einer anderen Liste", l_ein, r_bad), ("fremder Eintrag", l_ein, r_fremd),
                            ("unbekannter Eintrag", l_ein, 987654321), ("Eintrag als Text", l_ein, str(r_milch))):
        s, d, _ = abhaken(t2, lid, row_)
        ok(f"Abhaken {name} -> 404 ({s})", s == 404 and code(d) == RD.CODE_NICHT_GEFUNDEN, d)
    ok("... anderer/fremder Eintrag unveraendert", note(r_bad)["props"].get("st") == "lauf" and note(r_fremd)["props"].get("ok") is not True)
    s, d, _ = abhaken(t1, l_lesen, r_lesen)
    ok(f"nur Ansichtsrecht -> Abhaken 403 {RD.CODE_NUR_LESEN} ({s})", s == 403 and code(d) == RD.CODE_NUR_LESEN
       and note(r_lesen)["props"].get("ok") is not True, d)
    s, d, _ = abhaken(t1, l_putz, r_bad)
    tok_bad = d.get("rueckgaengig")
    ok(f"Status-Liste abhaken -> Gruppe Erledigt ({s}, {note(r_bad)['props']})", s == 200 and note(r_bad)["props"].get("st") == "fertig", d)

    # --- Rueckgaengig ---------------------------------------------------------------------------------------------
    s, d, _ = undo(t2, tok_milch)
    ok(f"Rueckgaengig von einem anderen Display (gleiches Konto) -> 410 {RD.CODE_ABGELAUFEN} ({s})", s == 410 and code(d) == RD.CODE_ABGELAUFEN
       and note(r_milch)["props"].get("ok") is True, d)
    s, d, _ = undo(tc, tok_milch)
    ok(f"Rueckgaengig von einem fremden Display -> 410 ({s})", s == 410, d)
    s, d, _ = undo(t1, tok_milch)
    ok(f"Rueckgaengig Abhaken -> 200 wieder offen (Token nicht verbraucht) ({s})", s == 200 and d.get("wirkung") == "wieder_offen"
       and note(r_milch)["props"].get("ok") is not True, (d, note(r_milch)))
    s, d, _ = undo(t1, tok_milch)
    ok(f"... zweites Mal -> 410 ({s})", s == 410 and code(d) == RD.CODE_ABGELAUFEN, d)
    s, d, _ = undo(t1, tok_bad)
    ok(f"Rueckgaengig Status -> vorheriger Wert 'lauf' ({s}, {note(r_bad)['props']})", s == 200 and note(r_bad)["props"].get("st") == "lauf", d)
    s, d, _ = undo(t1, tok_butter)
    ok(f"Rueckgaengig eigener Eintrag -> Papierkorb ({s}, {d.get('wirkung')})", s == 200 and d.get("wirkung") == "entfernt" and note(rid)["deleted"], d)
    s, d, _ = zustand(t1)
    ok("... fehlt im Zustand", f"Butter {MARK}" not in (texte(d, l_ein) or []), texte(d, l_ein))
    s, d, _ = undo(t1, tok_fam)
    ok(f"Rueckgaengig Eintrag in geteilter Liste (nur Bearbeiten) -> wirklich entfernt ({s}, {d.get('wirkung')})",
       s == 200 and d.get("wirkung") == "entfernt" and note(fam_rid)["deleted"] and note(fam_rid)["props"].get("ok") is not True, d)
    s, d, raw = call("GET", "/api/trash", BB)
    ok(f"... liegt im Papierkorb der Eigentuemerin (wiederherstellbar), nicht im Papierkorb des Displays-Besitzers ({s})",
       s == 200 and fam_rid in [x.get("id") for x in d.get("_") or []] and call("GET", "/api/trash", A)[1].get("_") is not None
       and fam_rid not in [x.get("id") for x in call("GET", "/api/trash", A)[1].get("_") or []], raw[:300])
    s, d, _ = call("POST", f"/api/trash/{fam_rid}/restore", BB)
    ok(f"... Eigentuemerin kann die Zeile wiederherstellen ({s})", s == 200 and not note(fam_rid)["deleted"], d)
    for name, body in (("unbekanntes Token", {"token": "rg_" + secrets.token_urlsafe(18)}), ("kein Token", {}), ("Zahl", {"token": 5})):
        s, d, _ = call("POST", "/api/raum/v1/rueckgaengig", t2, body)
        ok(f"Rueckgaengig {name} -> 410 ({s})", s == 410 and code(d) == RD.CODE_ABGELAUFEN, d)
    # Konflikt: nach dem Abhaken hat jemand im Web wieder geoeffnet und umbenannt
    r_k = mkrow(A, l_ein, "Konflikt")
    s, d, _ = abhaken(t1, l_ein, r_k)
    tok_k = d.get("rueckgaengig")
    call("PATCH", f"/api/notes/{r_k}", A, {"props": {"ok": False}})
    s, d, _ = undo(t1, tok_k)
    ok(f"Rueckgaengig nach fremder Aenderung -> 409 {RD.CODE_KONFLIKT} ({s})", s == 409 and code(d) == RD.CODE_KONFLIKT, d)
    s, d, _ = eintrag(t1, l_ein, "Umbenannt")
    tok_u, r_u = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    call("PATCH", f"/api/notes/{r_u}", A, {"title": "Anders"})
    s, d, _ = undo(t1, tok_u)
    ok(f"Rueckgaengig Eintrag nach Umbenennen -> 409, Zeile bleibt ({s})", s == 409 and not note(r_u)["deleted"], d)

    # --- Rueckgaengig in fremder geteilter Liste: enge Bedingungen -------------------------------------------------
    s, d, _ = eintrag(t1, l_fam, "Geaendert")
    tok_g, r_g = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    call("PATCH", f"/api/notes/{r_g}", BB, {"title": "Anders (BB)"})
    s, d, _ = undo(t1, tok_g)
    ok(f"fremde Liste: Zeile geaendert -> 409 {RD.CODE_KONFLIKT}, nicht geloescht, nicht abgehakt ({s})",
       s == 409 and code(d) == RD.CODE_KONFLIKT and not note(r_g)["deleted"] and note(r_g)["props"].get("ok") is not True, d)
    # Pruefung 2989: "unveraendert" heisst auch Inhalt und Eigenschaften (nicht nur Titel/Erledigt)
    s, d, _ = eintrag(t1, l_fam, "Mit Notiz")
    tok_n2, r_n2 = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    s0, d0, _ = call("PATCH", f"/api/notes/{r_n2}", BB, {"format": "blocks", "body": json.dumps(
        {"blocks": [{"type": "paragraph", "data": {"text": "Notiz der Eigentuemerin"}}]})})
    s, d, _ = undo(t1, tok_n2)
    ok(f"fremde Liste: Inhalt von der Eigentuemerin ergaenzt (Titel gleich) -> 409, nicht geloescht ({s0}, {s})",
       s0 == 200 and s == 409 and code(d) == RD.CODE_KONFLIKT and not note(r_n2)["deleted"], d)
    s, d, _ = eintrag(t1, l_fam, "Mit Eigenschaft")
    tok_p2, r_p2 = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    call("PATCH", f"/api/notes/{l_fam}", BB, {"schema": dict(CB, props=CB["props"] + [{"id": "wo", "name": "Wo", "type": "text"}])})
    s0, d0, _ = call("PATCH", f"/api/notes/{r_p2}", BB, {"props": {"wo": "Markt"}})
    s, d, _ = undo(t1, tok_p2)
    ok(f"fremde Liste: Eigenschaft von der Eigentuemerin gesetzt (nicht erledigt) -> 409, nicht geloescht ({s0}, {s})",
       s0 == 200 and s == 409 and not note(r_p2)["deleted"] and note(r_p2)["props"].get("wo") == "Markt", d)
    call("PATCH", f"/api/notes/{l_fam}", BB, {"schema": CB})
    s, d, _ = eintrag(t1, l_fam, "Schon erledigt")
    tok_e, r_e = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    call("PATCH", f"/api/notes/{r_e}", BB, {"props": {"ok": True}})
    s, d, _ = undo(t1, tok_e)
    ok(f"fremde Liste: Zeile inzwischen erledigt -> 409, nicht geloescht ({s})", s == 409 and not note(r_e)["deleted"], d)
    s, d, _ = eintrag(t1, l_fam, "Herabgestuft")
    tok_h, r_h = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    share(BB, l_fam, A, "view")
    s, d, _ = undo(t1, tok_h)
    ok(f"fremde Liste: Recht auf 'nur lesen' herabgestuft -> 403 {RD.CODE_NUR_LESEN}, nichts geloescht ({s})",
       s == 403 and code(d) == RD.CODE_NUR_LESEN and not note(r_h)["deleted"] and note(r_h)["props"].get("ok") is not True, d)
    s, d, _ = call("DELETE", f"/api/notes/{r_h}", A)
    ok(f"fremde Liste: Web-Loeschen (note_trash) durch Nicht-Eigentuemer bleibt verboten ({s})", s in (403, 404) and not note(r_h)["deleted"], d)
    share(BB, l_fam, A, "edit")
    s, d, _ = call("DELETE", f"/api/notes/{r_h}", A)
    ok(f"... auch mit Bearbeitungsrecht ({s})", s in (403, 404) and not note(r_h)["deleted"], d)
    s, d, _ = eintrag(t1, l_fam, "Anderes Display")
    tok_o, r_o = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    s, d, _ = undo(t2, tok_o)
    ok(f"fremde Liste: Rueckgaengig von einem anderen Display -> 410, nichts geloescht ({s})",
       s == 410 and not note(r_o)["deleted"], d)
    s, d, _ = abhaken(t1, l_fam, r_o)
    s2, d2, _ = undo(t1, tok_o)
    ok(f"fremde Liste: zwischenzeitlich abgehakt -> Rueckgaengig 409, nicht geloescht ({s}, {s2})",
       s2 == 409 and not note(r_o)["deleted"], d2)
    s, d, _ = eintrag(t1, l_fam, "Mit Unterseite")
    tok_u2, r_u2 = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    # ohne Verweis im Inhalt (link: false) bleibt die Zeile selbst unveraendert - nur die Unterseite haelt das Loeschen auf
    s, d, _ = call("POST", "/api/notes", BB, {"parent_id": r_u2, "title": "Unterseite der Eigentuemerin", "link": False})
    sub = d.get("id")
    s, d, _ = undo(t1, tok_u2)
    ok(f"fremde Liste: Zeile hat aktive Unterseite (ohne Verweis) -> Rueckfall auf Abhaken, nichts geloescht ({s}, {d.get('wirkung')})",
       s == 200 and d.get("wirkung") == "abgehakt" and not note(r_u2)["deleted"] and not note(sub)["deleted"]
       and note(r_u2)["props"].get("ok") is True, d)
    s, d, _ = eintrag(t1, l_fam, "Mit verlinkter Unterseite")
    tok_u3, r_u3 = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    s, d, _ = call("POST", "/api/notes", BB, {"parent_id": r_u3, "title": "Unterseite mit Verweis"})
    sub3 = d.get("id")
    s, d, _ = undo(t1, tok_u3)
    ok(f"fremde Liste: Unterseite mit Verweis im Inhalt (Zeile geaendert) -> 409, nichts geloescht, nicht abgehakt ({s})",
       s == 409 and code(d) == RD.CODE_KONFLIKT and not note(r_u3)["deleted"] and not note(sub3)["deleted"]
       and note(r_u3)["props"].get("ok") is not True, d)
    s, d, _ = eintrag(t1, l_fam, f"Frisch {MARK}")
    tok_fr, r_fr = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    t_fr = time.time()

    # --- Freigabe dem Besitzer entzogen -----------------------------------------------------------------------------
    s, d, _ = eintrag(t1, l_fam, "Vor dem Entzug")
    tok_vor = d.get("rueckgaengig")
    unshare(BB, l_fam, A)
    s, d, _ = zustand(t1)
    ok(f"Entzug: Liste fehlt sofort im Zustand ({[x['id'] for x in d.get('listen') or []]})", s == 200 and liste_in(d, l_fam) is None, d)
    s, d, _ = eintrag(t1, l_fam, "Nach dem Entzug")
    ok(f"Entzug: Eintrag -> 403 {RD.CODE_ENTZOGEN} ({s})", s == 403 and code(d) == RD.CODE_ENTZOGEN, d)
    s, d, _ = abhaken(t1, l_fam, fam_rid)
    ok(f"Entzug: Abhaken -> 403 {RD.CODE_ENTZOGEN} ({s})", s == 403 and code(d) == RD.CODE_ENTZOGEN, d)
    s, d, _ = undo(t1, tok_vor)
    ok(f"Entzug: Rueckgaengig (Recht zur Zeit des Zuruecknehmens) -> 403 ({s})", s == 403 and code(d) == RD.CODE_ENTZOGEN, d)
    ok("... nichts in der Datenbank der anderen Person", "Nach dem Entzug" not in rows_of(l_fam) and "Vor dem Entzug" in rows_of(l_fam))
    s, d, _ = call("GET", f"/api/settings/raum/{did1}/freigaben", A)
    ok(f"Entzug: Einstellungen nennen die Liste als nicht verfuegbar ({d.get('nicht_verfuegbar')})",
       s == 200 and d["nicht_verfuegbar"]["listen"] == [l_fam] and l_fam in d["listen"]
       and l_fam not in [x["id"] for x in d["auswahl"]["listen"]], d)
    s, d, _ = fg_put(A, did1, {"listen": [l_ein, l_fam]})
    ok(f"Entzug: entzogene Liste neu freigeben -> 400 ({s})", s == 400 and code(d) == RD.CODE_FREIGABE, d)
    # Aufgaben-Zuordnung entfernt: Liste weg
    call("PATCH", f"/api/notes/{l_putz}", A, {"schema": dict(STATUS, tasks=None)})
    s, d, _ = zustand(t1)
    s2, d2, _ = abhaken(t1, l_putz, r_bad)
    ok(f"Zuordnung entfernt: fehlt im Zustand, Abhaken 403 ({s2})", liste_in(d, l_putz) is None and s2 == 403 and code(d2) == RD.CODE_ENTZOGEN, d2)

    # --- Papierkorb, Archiv, Herabstufung auf Ansicht, Freigabe am Display entzogen (Pruefung 2959) ---------------------
    l_tr = mkdb(A, "Papierkorb-Liste", CB)
    r_tr = mkrow(A, l_tr, "Im Papierkorb")
    l_ar = mkdb(A, "Archiv-Liste", CB)
    mkrow(A, l_ar, "Im Archiv")
    l_dn = mkdb(BB, "Herabgestuft", CB)
    r_dn = mkrow(BB, l_dn, "Salz")
    share(BB, l_dn, A, "edit")
    did5, t5 = raum.anlegen(A, "Pruefung")
    s, d, _ = fg_put(A, did5, {"listen": [l_ein, l_tr, l_ar, l_dn]})
    ok(f"Pruefung: vier Listen freigegeben ({s})", s == 200 and d.get("listen") == [l_ein, l_tr, l_ar, l_dn], d)
    s, d, _ = eintrag(t5, l_ein, "Vor dem Abwaehlen")
    tok5, r5 = d.get("rueckgaengig"), (d.get("eintrag") or {}).get("id")
    s, d, _ = abhaken(t5, l_dn, r_dn)
    tok_dn = d.get("rueckgaengig")
    s1, _, _ = call("DELETE", f"/api/notes/{l_tr}", A)
    s2, _, _ = call("POST", f"/api/notes/{l_ar}/archive", A, {"archived": True})
    share(BB, l_dn, A, "view")
    s, d, _ = zustand(t5)
    ok(f"Papierkorb/Archiv: Listen fehlen im Zustand, herabgestufte Liste nur lesen ({s1}, {s2}, {[x['id'] for x in d.get('listen') or []]})",
       s1 == 200 and s2 == 200 and s == 200 and liste_in(d, l_tr) is None and liste_in(d, l_ar) is None
       and liste_in(d, l_dn) is not None and liste_in(d, l_dn)["bearbeiten"] is False, d.get("listen"))
    for name, lid, cd in (("Papierkorb", l_tr, RD.CODE_ENTZOGEN), ("Archiv", l_ar, RD.CODE_ENTZOGEN), ("herabgestuft", l_dn, RD.CODE_NUR_LESEN)):
        s, d, _ = eintrag(t5, lid, "Nein")
        ok(f"{name}: Eintrag -> 403 {cd} ({s}, {code(d)})", s == 403 and code(d) == cd, d)
    s, d, _ = abhaken(t5, l_tr, r_tr)
    ok(f"Papierkorb: Abhaken -> 403 ({s})", s == 403 and note(r_tr)["props"].get("ok") is not True, d)
    s, d, _ = undo(t5, tok_dn)
    ok(f"herabgestuft: Rueckgaengig -> 403 {RD.CODE_NUR_LESEN}, bleibt erledigt ({s})", s == 403 and code(d) == RD.CODE_NUR_LESEN
       and note(r_dn)["props"].get("ok") is True, d)
    fg_put(A, did5, {"listen": [l_dn]})
    s, d, _ = undo(t5, tok5)
    ok(f"Liste am Display abgewaehlt: Rueckgaengig -> 403 {RD.CODE_NICHT_FREIGEGEBEN}, Eintrag bleibt ({s})",
       s == 403 and code(d) == RD.CODE_NICHT_FREIGEGEBEN and r5 and not note(r5)["deleted"], d)
    ok("... Liste weg im Zustand", liste_in(zustand(t5)[1], l_ein) is None)

    # --- Gesperrt, Rate-Limit -------------------------------------------------------------------------------------
    raum.sperren(A, did4, True)
    s, d, _ = zustand(t4)
    s2, d2, _ = eintrag(t4, l_ein, "Gesperrt")
    s3, d3, _ = undo(t4, "rg_x")
    ok(f"gesperrtes Display: zustand/eintrag/rueckgaengig -> 403 {raum.CODE_GESPERRT} ({s}, {s2}, {s3})",
       s == s2 == s3 == 403 and code(d) == code(d2) == code(d3) == raum.CODE_GESPERRT, (d, d2, d3))
    ok("... nichts angelegt", "Gesperrt" not in rows_of(l_ein))
    codes = [eintrag(t3, l_nf, "x")[0] for _ in range(RD.RATE_N)]
    s, d, _ = eintrag(t3, l_nf, "x")
    ok(f"Rate-Limit: {RD.RATE_N} schreibende Aufrufe gehen, der naechste -> 429 {RD.CODE_ZU_VIELE} ({set(codes)}, {s})",
       set(codes) == {403} and s == 429 and code(d) == RD.CODE_ZU_VIELE, d)
    s, d, _ = zustand(t3)
    s2, _, _ = eintrag(t1, l_ein, "Andere Bremse")
    ok(f"... Lesen und andere Displays nicht betroffen ({s}, {s2})", s == 200 and s2 == 200)
    _, t6 = raum.anlegen(A, "Lesebremse")
    codes = [zustand(t6)[0] for _ in range(RD.LESEN_N)]
    s, hd, raw = req_hdr("GET", "/api/raum/v1/zustand", t6)
    ra = hd.get("retry-after") or ""
    ok(f"Lese-Limit: {RD.LESEN_N} Abrufe von zustand gehen, der naechste -> 429 {RD.CODE_ZU_VIELE} mit Retry-After ({set(codes)}, {s}, {ra})",
       set(codes) == {200} and s == 429 and code(json.loads(raw or "{}")) == RD.CODE_ZU_VIELE and ra.isdigit() and 1 <= int(ra) <= 60, raw)
    s, d, _ = eintrag(t6, l_nf, "x")
    s2, _, _ = zustand(t2)
    ok(f"... Schreiben (eigenes Limit) und andere Displays nicht betroffen ({s}, {s2})", s == 403 and code(d) == RD.CODE_NICHT_FREIGEGEBEN
       and s2 == 200, d)

    # --- Abgelaufen (60 s) ----------------------------------------------------------------------------------------
    wait = 61.5 - (time.time() - t_exp_start)
    if wait > 0:
        print(f"... warte {wait:.0f} s auf das Ablaufen des Rueckgaengig-Tokens", flush=True)
        time.sleep(wait)
    w2 = 61.5 - (time.time() - t_fr)
    if w2 > 0:
        time.sleep(w2)
    n_fr = note(r_fr)
    s, d, _ = undo(t1, tok_fr)
    ok(f"fremde Liste: Rueckgaengig nach 60 s -> 410, Zeile bleibt ({s})", s == 410 and code(d) == RD.CODE_ABGELAUFEN
       and n_fr and not note(r_fr)["deleted"] and note(r_fr)["props"].get("ok") is not True, d)
    n_before = note(rows_of(l_ein).get("x" * 200, 0) or 0)
    s, d, _ = undo(t1, tok_200)
    ok(f"Rueckgaengig nach 60 s -> 410 {RD.CODE_ABGELAUFEN}, Eintrag bleibt ({s})", s == 410 and code(d) == RD.CODE_ABGELAUFEN
       and n_before and not n_before["deleted"] and "x" * 200 in rows_of(l_ein), d)
    return l_ein, did1, t1


# --- Kalender ----------------------------------------------------------------------------------------------------
MKCAL = ('<?xml version="1.0"?><c:mkcalendar xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"><d:set><d:prop>'
         '<d:displayname>{}</d:displayname></d:prop></d:set></c:mkcalendar>')


def ics(uid, summary, start):
    st = start.strftime("%Y%m%dT%H%M%SZ")
    en = (start + timedelta(hours=1)).strftime("%Y%m%dT%H%M%SZ")
    return (f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:rdd\r\nBEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:20261001T000000Z\r\n"
            f"DTSTART:{st}\r\nDTEND:{en}\r\nSUMMARY:{summary}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")


def kalender(did1, t1):
    if not RAD:
        skip("Kalender: kein HK_TEST_CALDAV (Radicale der Testumgebung)")
        return
    import httpx
    hp = urllib.parse.urlparse(RAD).netloc
    old_ah = auth.settings(fresh=True).get("allowed_hosts") or ""
    if hp not in old_ah:
        auth.save_setting("allowed_hosts", (old_ah + "," + hp).strip(","))
        settings_wait()
    try:
        names = {"rddfamilie": "RDD Familie", "rddprivat": "RDD Privat"}
        soon = datetime.now().astimezone() + timedelta(days=1)
        soon = soon.replace(minute=0, second=0, microsecond=0)
        for cn, label in names.items():
            httpx.request("DELETE", f"{RAD}test/{cn}/", auth=RAD_AUTH)
            r = httpx.request("MKCALENDAR", f"{RAD}test/{cn}/", auth=RAD_AUTH, content=MKCAL.format(label))
            assert r.status_code in (200, 201), r.status_code
            r = httpx.put(f"{RAD}test/{cn}/ev.ics", auth=RAD_AUTH, headers={"Content-Type": "text/calendar"},
                          content=ics(f"{cn}-1", f"Termin {label} {MARK}", soon.astimezone(timezone.utc)))
            assert r.status_code in (200, 201, 204), r.status_code
        httpx.put(f"{RAD}test/rddfamilie/alt.ics", auth=RAD_AUTH, headers={"Content-Type": "text/calendar"},
                      content=ics("rddfamilie-alt", f"Vorbei {MARK}", (datetime.now(timezone.utc) - timedelta(days=3))))
        s, d, _ = call("POST", "/api/settings/calendars/test", A, {"base_url": RAD, "username": RAD_AUTH[0], "password": RAD_AUTH[1]})
        found = [x for x in d.get("calendars") or [] if "rdd" in x.get("href", "")]
        ok(f"Radicale: zwei Kalender gefunden ({s}, {len(found)})", s == 200 and len(found) == 2, d)
        # Familie in Saga ausgeblendet (show false): fuers Display trotzdem freigebbar
        sel = [dict(x, show="rddprivat" in x["href"]) for x in found]
        s, d, _ = call("POST", "/api/settings/calendars", A, {"base_url": RAD, "username": RAD_AUTH[0], "password": RAD_AUTH[1],
                                                               "label": "Zuhause", "calendars": sel})
        ok(f"Kalender-Zugang angelegt ({s})", s == 200 and d.get("id"), d)
        s, d, raw = call("GET", f"/api/settings/raum/{did1}/freigaben", A)
        ka = {x["name"]: x for x in d["auswahl"]["kalender"]}
        ok(f"Auswahl: beide Kalender mit Kennung, ohne Adresse/Benutzer/Passwort ({sorted(ka)})",
           set(ka) >= set(names.values()) and hp not in raw and RAD_AUTH[1] not in raw and "/test/" not in raw, raw[:400])
        fam, priv = ka["RDD Familie"]["id"], ka["RDD Privat"]["id"]
        s, d, _ = fg_put(C, did1, {"kalender": [fam]})
        ok(f"Kalender-Freigabe auf fremdem Display -> 404 ({s})", s == 404, d)
        s, d, _ = fg_put(A, did1, {"kalender": [fam]})
        ok(f"PUT kalender [Familie] -> 200 ({s})", s == 200 and d.get("kalender") == [fam], d)
        s, d, raw = zustand(t1)
        tt = [x["titel"] for x in d.get("termine") or []]
        ok(f"zustand: nur Termine des freigegebenen Kalenders, nichts Vergangenes ({tt})", s == 200 and tt == [f"Termin RDD Familie {MARK}"]
           and d["termine"][0]["kalender"] == fam and d["termine"][0]["ganztag"] is False, d)
        ok(f"zustand: Kalender erreichbar ({d.get('kalender')})", d.get("kalender") == [{"id": fam, "name": "RDD Familie",
           "farbe": ka["RDD Familie"]["farbe"], "erreichbar": True}], d.get("kalender"))
        ok("zustand: keine Adresse, kein Benutzername im Kalenderteil", hp not in raw and "/test/" not in raw, raw[:300])
        # nicht erreichbar: ein Kalender, den es auf dem Server nicht (mehr) gibt - der Zustand bleibt 200
        with connect() as c, c:
            row = c.execute("SELECT id, calendars FROM cal_account WHERE uid=?", (A,)).fetchone()
            cl = row[1] if isinstance(row[1], list) else json.loads(row[1])
            cl.append({"href": RAD.rstrip("/") + "/test/rddweg/", "name": "RDD Weg", "color": "#123456", "show": True, "writable": True})
            c.execute("UPDATE cal_account SET calendars=? WHERE id=?", (json.dumps(cl), row[0]))
        s, d, _ = call("GET", f"/api/settings/raum/{did1}/freigaben", A)
        weg = next((x["id"] for x in d["auswahl"]["kalender"] if x["name"] == "RDD Weg"), None)
        s, d, _ = fg_put(A, did1, {"kalender": [fam, priv, weg]})
        ok(f"PUT drei Kalender (einer weg) -> 200 ({s})", s == 200, d)
        s, d, _ = zustand(t1)
        er = {x["name"]: x["erreichbar"] for x in d.get("kalender") or []}
        tt = sorted(x["titel"] for x in d.get("termine") or [])
        ok(f"nicht erreichbarer Kalender kippt den Zustand nicht ({s}, {er}, {tt})", s == 200 and er == {"RDD Familie": True, "RDD Privat": True,
           "RDD Weg": False} and tt == sorted([f"Termin RDD Familie {MARK}", f"Termin RDD Privat {MARK}"]) and d.get("listen"), d)
        t0 = time.time()
        s2, d2, _ = zustand(t1)
        ok(f"zweiter Abruf aus dem Zwischenspeicher ({time.time() - t0:.2f} s, gleiche Termine)",
           s2 == 200 and d2.get("termine") == d.get("termine") and d2.get("kalender") == d.get("kalender"), d2)
        s, d, _ = fg_put(A, did1, {"kalender": []})
        s, d, _ = zustand(t1)
        ok(f"Kalender-Freigabe zurueckgenommen -> keine Termine ({s})", s == 200 and d.get("termine") == [] and d.get("kalender") == [], d)
    finally:
        for cn in ("rddfamilie", "rddprivat"):
            try:
                httpx.request("DELETE", f"{RAD}test/{cn}/", auth=RAD_AUTH)
            except Exception:  # noqa: BLE001
                pass
        if hp not in old_ah:
            auth.save_setting("allowed_hosts", old_ah)


def log_scan():
    p = os.environ.get("SAGA_SERVER_LOG") or os.environ.get("HK_TEST_LOG")
    if not p or not os.path.exists(p):
        skip("Log-Scan: kein SAGA_SERVER_LOG")
        return
    with open(p, encoding="utf-8", errors="replace") as f:
        txt = f.read()
    ok(f"Datenschutz: kein Listentext/Termintitel im Server-Log ({MARK})", MARK not in txt, [x for x in txt.splitlines() if MARK in x][:3])


def main():
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    keep_share = auth.settings(fresh=True).get("share_enabled")
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    auth.save_setting("share_enabled", True)
    for u, n in ((A, "Raum Daten A"), (BB, "Raum Daten B"), (C, "Raum Daten C")):
        auth.create_user(u, PW, n)
    settings_wait()
    try:
        _, did1, t1 = run()
        kalender(did1, t1)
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
    print(f"\nRAUMDISPLAY-DATEN {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
