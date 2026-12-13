"""Raumdisplay: abgehakte Punkte markierter Checklisten-Seiten morgens in die Ablage (Bugs-DB 3060, saga/raum_aufraeumen.py).

Der Lauf wird im Testprozess ausgeloest (raum_aufraeumen.lauf(now) mit gestellter Uhr; der Takt im Server ist fuer diese
Reihe aus: SAGA_RAUM_AUFRAEUMEN=0 ueber tools/testumgebung/innen.sh). Zeitzone des Kontos: Europe/Berlin (task_due.tz).
- Schalter: GET/PUT /api/settings/raum/{id}/freigaben mit aufraeumen (nur eigene, freigegebene Seiten; geteilte,
  Gedaechtnis, nicht freigegebene -> 400; seiten ohne aufraeumen kuerzt aufraeumen); nur markierte Seiten werden angefasst.
- Frist knapp unter/ueber 8 h, Zeitpunkt 0 (Beginn der Beobachtung zaehlt), ohne Beobachtung/inaktives Display nichts,
  mehrere Displays (spaetester Zeitpunkt, jedes aktive muss den Punkt kennen).
- Wieder aufgehakt zwischen Planen und Schreiben, Konflikt mit dem Handy in beiden Schritten (409 -> neu, Handy-Aenderung
  bleibt), Abbruch nach Schritt 1 (doppelt, nichts verloren, am selben Tag nicht noch einmal), Schritt 2 scheitert
  dauerhaft (doppelt).
- Zwei Laeufe gleichzeitig (Sperre), fremd gehaltene Sperre, verpasster Lauf (nachgeholt), vor 5:00 nichts, einmal je Tag.
- Geteilte, gesperrte, Gedaechtnis- und Papierkorb-Seiten nie; Unterpunkte; leere Rubriken bleiben; Ablage angelegt,
  wiederverwendet, nach Papierkorb neu; Ablage nie als Liste; Versionen und updated_by; uebrige Bloecke byte-gleich.
- /zustand legt erledigt_beob an (auch fuer Eintraege von vor 3060) und schreibt danach nicht erneut.
Wegwerf-Konten rsa-*, raeumt auf. Umgebung: HK_TEST_BASE, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, contextlib, copy, http.client, io, json, os, secrets, sys, threading, time, urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo
from itsdangerous import TimestampSigner
import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-Aufraeumen-123"
A, BB = "rsa-a", "rsa-b"
MARK = "rsa" + secrets.token_hex(3)          # in Punkttexten: darf nicht im Log stehen
BER = ZoneInfo("Europe/Berlin")
H8 = 8 * 3600
res = []


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:600]}"), flush=True)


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


# --- Bloecke -----------------------------------------------------------------------------------------------------------
def bid():
    return "t" + secrets.token_hex(5)


def kopf(text, lv=2):
    return {"id": bid(), "type": "header", "data": {"text": text, "level": lv}}


def absatz(text):
    return {"id": bid(), "type": "paragraph", "data": {"text": text}}


def it(x):
    return {"content": x[0], "meta": {"checked": x[1]}, "items": [it(y) for y in (x[2] if len(x) > 2 else [])]}


def liste(*items):
    """items: (text, erledigt) oder (text, erledigt, [unterpunkte])"""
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


def share(owner, nid, target, role):
    from saga.core import local_ref
    s, d, _ = call("PUT", f"/api/notes/{nid}/shares", owner, {"type": "user", "target": local_ref(target), "role": role})
    assert s == 200, d


def seite(nid):
    """-> {blocks, rev, updated_by, deleted, title, parent} (gespeicherter Stand)"""
    with connect() as c:
        r = c.execute("SELECT body, rev, updated_by, deleted_at, title, parent_id FROM note WHERE id=?", (nid,)).fetchone()
    return {"blocks": json.loads(r[0] or "{}").get("blocks") or [], "rev": r[1], "updated_by": r[2], "deleted": r[3],
            "title": r[4], "parent": r[5]}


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


def texte(blocks, erledigt=None):
    """Alle Punkttexte (auch verschachtelt, auch in Toggles) in Lesereihenfolge; erledigt: nur abgehakte/offene."""
    out = []

    def items(b, lst):
        for x in lst or []:
            t_, c_ = (x.get("text"), x.get("checked")) if b.get("type") == "checklist" else (x.get("content"), (x.get("meta") or {}).get("checked"))
            if erledigt is None or bool(c_) == erledigt:
                out.append(t_)
            if b.get("type") == "list":
                items(b, x.get("items"))

    def gehen(lst):
        for b in lst:
            d = b.get("data") or {}
            if b.get("type") in ("checklist", "list"):
                items(b, d.get("items"))
            if b.get("type") == "toggle":
                gehen(d.get("blocks") or [])
    gehen(blocks)
    return out


def finde(blocks, text):
    out = []

    def items(b, lst):
        for x in lst or []:
            if (x.get("text") if b.get("type") == "checklist" else x.get("content")) == text:
                out.append((b, x))
            if b.get("type") == "list":
                items(b, x.get("items"))

    def gehen(lst):
        for b in lst:
            d = b.get("data") or {}
            if b.get("type") in ("checklist", "list"):
                items(b, d.get("items"))
            if b.get("type") == "toggle":
                gehen(d.get("blocks") or [])
    gehen(blocks)
    return out


def setze(blocks, text, an):
    b, x = finde(blocks, text)[0]
    if b.get("type") == "checklist":
        x["checked"] = an
    else:
        x.setdefault("meta", {})["checked"] = an


def ohne(blocks, weg):
    """Erwarteter Stand: Kopie von blocks ohne die Punkte mit diesen Texten (samt Unterpunkten)."""
    bl = copy.deepcopy(blocks)

    def items(b, lst):
        lst[:] = [x for x in lst if (x.get("text") if b.get("type") == "checklist" else x.get("content")) not in weg]
        if b.get("type") == "list":
            for x in lst:
                items(b, x.get("items") or [])

    def gehen(lst):
        for b in lst:
            d = b.get("data") or {}
            if b.get("type") in ("checklist", "list"):
                items(b, d.get("items"))
            if b.get("type") == "toggle":
                gehen(d.get("blocks") or [])
    gehen(bl)
    return bl


def js(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False)


def einst_of(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    return r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")


def einst_setzen(did, e, last_seen=None):
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen=?::jsonb WHERE id=?", (json.dumps(e), did))
        if last_seen is not None:
            c.execute("UPDATE raum_device SET last_seen=? WHERE id=?", (last_seen, did))


def kennung(pid, text):
    from saga import raum_seiten as RS
    return next(p["id"] for p in RS.punkte(pid, seite(pid)["blocks"]) if p["text"] == text)


def kv(u, k):
    with connect() as c:
        r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (u, k)).fetchone()
    return r[0] if r else None


def ber(y, mo, d, h, mi=0, s=0):
    return datetime(y, mo, d, h, mi, s, tzinfo=BER).timestamp()


class Fall:
    """Ein Display des Kontos mit genau einer markierten Seite; alle anderen Displays der Testkonten ohne aufraeumen."""

    def __init__(self, did, pid, now, seit=None, beob=None, extra=None, aufraeumen=True):
        self.did, self.pid = did, pid
        with connect() as c, c:
            c.execute("UPDATE raum_device SET einstellungen = einstellungen - 'aufraeumen' WHERE uid LIKE 'rsa-%'")
        alle = {}
        for text, ts in (seit or {}).items():
            alle[str(kennung(pid, text))] = ts
        e = {"seiten": [pid], "assistent": "Saga", "erledigt_seit": {str(pid): alle},
             "erledigt_beob": {str(pid): beob if beob is not None else now - 30 * 3600}}
        if aufraeumen:
            e["aufraeumen"] = [pid]
        e.update(extra or {})
        einst_setzen(did, e, last_seen=now)


def lauf(now):
    from saga import raum_aufraeumen as RA
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        r = RA.lauf(now)
    lauf.log += buf.getvalue()
    return r


lauf.log = ""


def ablage_von(pid):
    v = kv(A, f"raum.ablage:{pid}")
    return int(v) if v else None


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rsa-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("note", "raum_device", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rsa-%'")


def standard(titel="Einkaufsliste"):
    return mkpage(A, titel, [
        absatz(f"Liste {MARK}"),
        kopf("Obst"), liste((f"Apfel {MARK}", True), ("Banane", False), ("Birne", True, [("Kern", True)]),
                            ("Kiwi", True, [("Schale", False)]), ("Traube", False, [("Stiel", True)])),
        kopf("Backwaren"), alt(("Brot", True), ("Broetchen", False)),
        kopf("Leer"), liste(("Milch", True)),
        toggle("Kuehl", [liste(("Joghurt", True))]),
    ])


# --- Faelle ------------------------------------------------------------------------------------------------------------
def fall_grund(did):
    """Grundfall: reife Punkte wandern, alles andere bleibt byte-gleich; Ablage, Versionen, updated_by."""
    from saga import raum_seiten as RS
    pid = standard()
    now = ber(2026, 12, 3, 5, 0, 30)
    alt_ = now - H8 - 60
    Fall(did, pid, now, seit={f"Apfel {MARK}": alt_, "Birne": alt_, "Kern": alt_, "Kiwi": alt_, "Stiel": alt_, "Brot": alt_,
                              "Milch": alt_, "Joghurt": alt_})
    vor = seite(pid)
    nv = len(versionen(pid))
    r = lauf(now)
    ok(f"Grundfall: 6 Punkte verschoben, Kern mit Birne ({r})", isinstance(r, dict) and r.get(pid) == 6, r)
    nach = seite(pid)
    weg = {f"Apfel {MARK}", "Birne", "Stiel", "Brot", "Milch", "Joghurt"}     # Kern wandert mit Birne
    ok("... uebrige Bloecke byte-gleich (nur die verschobenen Punkte fehlen)", js(nach["blocks"]) == js(ohne(vor["blocks"], weg)),
       {"nach": nach["blocks"], "erwartet": ohne(vor["blocks"], weg)})
    ok(f"... offene Punkte und Kiwi mit offenem Unterpunkt bleiben ({texte(nach['blocks'])})",
       texte(nach["blocks"]) == ["Banane", "Kiwi", "Schale", "Traube", "Broetchen"], texte(nach["blocks"]))
    koepfe = [b["data"]["text"] for b in nach["blocks"] if b["type"] == "header"]
    leer = [b for b in nach["blocks"] if b["type"] == "list" and not b["data"]["items"]]
    ok(f"... Ueberschriften bleiben, auch die leere Rubrik ({koepfe}, leere Liste {len(leer)})",
       koepfe == ["Obst", "Backwaren", "Leer"] and len(leer) == 1)
    ok(f"... Revision +1, updated_by = Konto ({vor['rev']} -> {nach['rev']}, {nach['updated_by']})",
       nach["rev"] == vor["rev"] + 1 and nach["updated_by"] == A)
    vs = versionen(pid)
    ok(f"... Stand davor als Version gesichert ({nv} -> {len(vs)})", len(vs) == nv + 1 and f"Apfel {MARK}" in vs[-1][1]
       and js(json.loads(vs[-1][1])["blocks"]) == js(vor["blocks"]), len(vs))
    aid = ablage_von(pid)
    ab = seite(aid) if aid else None
    ok(f"... Ablage angelegt: Unterseite der Liste, Titel ({ab and ab['title']})", ab is not None and ab["parent"] == pid
       and ab["title"] == "Aus Einkaufsliste entfernt" and ab["updated_by"] == A and kv(A, f"raum.ablage.{aid}") == str(pid))
    abk = [(b["type"], b["data"].get("text"), b["data"].get("level")) for b in ab["blocks"] if b["type"] == "header"]
    ok(f"... Ablage: Datumsueberschrift und Rubriken ({abk})", abk == [("header", "Entfernt am 03.12.2026", 2), ("header", "Obst", 3),
                                                                      ("header", "Backwaren", 3), ("header", "Leer", 3), ("header", "Kuehl", 3)], abk)
    ok(f"... Ablage: alle Punkte abgehakt, Kern unter Birne, Joghurt aus dem Toggle ({texte(ab['blocks'])})",
       texte(ab["blocks"], erledigt=True) == [f"Apfel {MARK}", "Birne", "Kern", "Stiel", "Brot", "Milch", "Joghurt"]
       and texte(ab["blocks"], erledigt=False) == []
       and [x["content"] for x in finde(ab["blocks"], "Birne")[0][1]["items"]] == ["Kern"], ab["blocks"])
    ok("... kein Verweis-Absatz in der Liste (Bloecke wie vorher ohne Punkte)", not any(
        b["type"] == "paragraph" and f"/notes#{aid}" in json.dumps(b) for b in nach["blocks"]))
    ok("... Merker fuer heute gesetzt", kv(A, f"raum.aufgeraeumt:{pid}") == "2026-12-03")
    r2 = lauf(now + 3600)
    ok(f"... zweiter Lauf am selben Tag: nichts ({r2.get(pid)})", r2.get(pid) == "schon" and seite(pid)["rev"] == nach["rev"])
    # Ablage nie als Liste
    s, d, _ = call("GET", f"/api/settings/raum/{did}/freigaben", A)
    ok("Ablage nie als Display-Liste angeboten", s == 200 and aid not in [x["id"] for x in d["auswahl"]["seiten"]]
       and pid in [x["id"] for x in d["auswahl"]["seiten"]], d.get("auswahl"))
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"seiten": [aid]})
    ok(f"... PUT mit der Ablage -> 400 ({s})", s == 400 and d.get("code") == "raum_freigabe_ungueltig", d)
    with connect() as c:
        from saga.sharing import Access
        ok("... quelle(Ablage) = None", RS.quelle(c, Access(c, A), aid) is None and RS.quelle(c, Access(c, A), pid) is not None)
    # untergeschoben: Ablage in seiten + aufraeumen -> nie aufgeraeumt, nie gezeigt
    hand = seite(aid)
    Fall(did, aid, now + 86400, seit={f"Apfel {MARK}": alt_})
    r3 = lauf(now + 86400)
    ok(f"... untergeschobene Ablage wird nicht aufgeraeumt ({r3.get(aid)})", r3.get(aid) == "nicht_verfuegbar" and seite(aid)["rev"] == hand["rev"])
    return pid, aid


def fall_wiederverwenden(did, pid, aid):
    """Am naechsten Tag dieselbe Ablage; nach Papierkorb eine neue."""
    tag2 = ber(2026, 12, 4, 6, 0)
    handy(A, pid, lambda bl: setze(bl, "Banane", True))
    Fall(did, pid, tag2, seit={"Banane": tag2 - H8 - 5})
    r = lauf(tag2)
    ab = seite(aid)
    ok(f"Ablage wiederverwendet: zweite Datumsueberschrift ({r.get(pid)})", r.get(pid) == 1 and ablage_von(pid) == aid
       and [b["data"]["text"] for b in ab["blocks"] if b["type"] == "header" and b["data"]["level"] == 2]
       == ["Entfernt am 03.12.2026", "Entfernt am 04.12.2026"] and texte(ab["blocks"])[-1] == "Banane", ab["blocks"])
    ok("... Banane nicht mehr auf der Liste", "Banane" not in texte(seite(pid)["blocks"]))
    s, _, _ = call("DELETE", f"/api/notes/{aid}", A)
    tag3 = ber(2026, 12, 5, 7, 0)
    handy(A, pid, lambda bl: setze(bl, "Broetchen", True))
    Fall(did, pid, tag3, seit={"Broetchen": tag3 - H8 - 5})
    r = lauf(tag3)
    neu = ablage_von(pid)
    ok(f"Ablage im Papierkorb ({s}) -> neue Ablage ({aid} -> {neu}), alte unveraendert", r.get(pid) == 1 and neu and neu != aid
       and texte(seite(neu)["blocks"]) == ["Broetchen"] and seite(aid)["deleted"] is not None and "Broetchen" not in texte(seite(aid)["blocks"]))


def fall_frist(did):
    pid = mkpage(A, "Frist", [kopf("A"), liste(("Unter", True), ("Ueber", True), ("Genau", True), ("Ohne", True))])
    now = ber(2026, 12, 3, 5, 10)
    Fall(did, pid, now, seit={"Unter": now - H8 + 60, "Ueber": now - H8 - 60, "Genau": now - H8})      # "Ohne": nicht gemerkt
    r = lauf(now)
    ok(f"Frist: knapp ueber und genau 8 h wandern, knapp unter und ungemerkt bleiben ({r.get(pid)})",
       r.get(pid) == 2 and texte(seite(pid)["blocks"]) == ["Unter", "Ohne"], texte(seite(pid)["blocks"]))


def fall_null(did):
    pid = mkpage(A, "Null", [kopf("A"), liste(("Erster Blick", True), ("Spaeter", True))])
    now = ber(2026, 12, 3, 5, 10)
    Fall(did, pid, now, seit={"Erster Blick": 0, "Spaeter": now - 10 * 3600}, beob=now - 7 * 3600)
    r = lauf(now)
    ok(f"Zeitpunkt 0, Seite erst 7 h beobachtet: bleibt; spaeter beobachtet + 10 h: wandert ({r.get(pid)})",
       r.get(pid) == 1 and texte(seite(pid)["blocks"]) == ["Erster Blick"])
    now2 = ber(2026, 12, 4, 5, 10)
    Fall(did, pid, now2, seit={"Erster Blick": 0}, beob=now2 - H8 - 60)
    r = lauf(now2)
    ok(f"Zeitpunkt 0, Seite seit 8 h beobachtet: wandert ({r.get(pid)})", r.get(pid) == 1 and texte(seite(pid)["blocks"]) == [])
    pid2 = mkpage(A, "Ohne Beob", [kopf("A"), liste(("X", True))])
    Fall(did, pid2, now2, seit={"X": now2 - 20 * H8})
    e = einst_of(did); e["erledigt_beob"] = {}; einst_setzen(did, e)
    r = lauf(now2)
    ok(f"ohne Beginn der Beobachtung: nichts, kein Merker ({r.get(pid2)})", r.get(pid2) == "unbeobachtet"
       and texte(seite(pid2)["blocks"]) == ["X"] and kv(A, f"raum.aufgeraeumt:{pid2}") is None)
    Fall(did, pid2, now2, seit={"X": now2 - 20 * H8})
    with connect() as c, c:
        c.execute("UPDATE raum_device SET last_seen=? WHERE id=?", (now2 - 3600, did))
    r = lauf(now2)
    ok(f"Display seit 1 h nicht gemeldet: nichts ({r.get(pid2)})", r.get(pid2) == "unbeobachtet" and texte(seite(pid2)["blocks"]) == ["X"])
    with connect() as c, c:
        c.execute("UPDATE raum_device SET last_seen=? WHERE id=?", (now2, did))
    r = lauf(now2)
    ok(f"... wieder aktiv: nachgeholt ({r.get(pid2)})", r.get(pid2) == 1)


def fall_mehrere(did, did2):
    pid = mkpage(A, "Zwei Displays", [kopf("A"), liste(("Beide alt", True), ("Eins frisch", True), ("Eins unbekannt", True))])
    now = ber(2026, 12, 3, 5, 10)
    Fall(did, pid, now, seit={"Beide alt": now - 20 * 3600, "Eins frisch": now - 20 * 3600, "Eins unbekannt": now - 20 * 3600})
    e2 = {"seiten": [pid], "erledigt_seit": {str(pid): {str(kennung(pid, "Beide alt")): now - 9 * 3600,
                                                        str(kennung(pid, "Eins frisch")): now - 3600}},
          "erledigt_beob": {str(pid): now - 30 * 3600}}
    einst_setzen(did2, e2, last_seen=now)
    r = lauf(now)
    ok(f"zwei aktive Displays: spaetester Zeitpunkt zaehlt, unbekannt bleibt ({r.get(pid)})",
       r.get(pid) == 1 and texte(seite(pid)["blocks"]) == ["Eins frisch", "Eins unbekannt"], texte(seite(pid)["blocks"]))
    now2 = ber(2026, 12, 4, 5, 10)
    Fall(did, pid, now2, seit={"Eins frisch": now2 - 20 * 3600, "Eins unbekannt": now2 - 20 * 3600})
    e2["erledigt_seit"][str(pid)] = {str(kennung(pid, "Eins frisch")): now2 - 3600}
    einst_setzen(did2, e2, last_seen=now2 - 2 * 3600)          # zweites Display seit 2 h aus
    r = lauf(now2)
    ok(f"... zweites Display inaktiv: nur das aktive zaehlt ({r.get(pid)})", r.get(pid) == 2 and texte(seite(pid)["blocks"]) == [])
    e2["seiten"] = []
    einst_setzen(did2, {"seiten": []})


def fall_markiert(did):
    pm = mkpage(A, "Markiert", [kopf("A"), liste(("M", True))])
    po = mkpage(A, "Nur freigegeben", [kopf("A"), liste(("F", True))])
    pn = mkpage(A, "Gar nicht", [kopf("A"), liste(("N", True))])
    now = ber(2026, 12, 3, 5, 10)
    old = now - 20 * 3600
    Fall(did, pm, now, seit={"M": old})
    e = einst_of(did)
    e["seiten"] = [pm, po]
    e["erledigt_seit"][str(po)] = {str(kennung(po, "F")): old}
    e["erledigt_beob"][str(po)] = old
    einst_setzen(did, e)
    revs = (seite(po)["rev"], seite(pn)["rev"])
    r = lauf(now)
    ok(f"nur markierte Seiten: markierte aufgeraeumt, nur freigegebene und andere unveraendert ({r})",
       r.get(pm) == 1 and po not in r and pn not in r and (seite(po)["rev"], seite(pn)["rev"]) == revs
       and texte(seite(po)["blocks"]) == ["F"] and texte(seite(pn)["blocks"]) == ["N"])
    # aufraeumen ohne seiten (untergeschoben) zaehlt nicht
    pz = mkpage(A, "Nicht in seiten", [kopf("A"), liste(("Z", True))])
    e = einst_of(did); e["aufraeumen"] = [pz]; e["seiten"] = [pm]; einst_setzen(did, e)
    r = lauf(now + 86400)
    ok(f"... aufraeumen ohne Freigabe unter seiten: nicht angefasst ({r})", pz not in r and texte(seite(pz)["blocks"]) == ["Z"])
    # gesperrtes Display zaehlt nicht
    Fall(did, pz, now, seit={"Z": old})
    with connect() as c, c:
        c.execute("UPDATE raum_device SET gesperrt=TRUE, sperrgrund='besitzer' WHERE id=?", (did,))
    r = lauf(now)
    with connect() as c, c:
        c.execute("UPDATE raum_device SET gesperrt=FALSE, sperrgrund='' WHERE id=?", (did,))
    ok(f"... gesperrtes Display: nichts ({r})", pz not in r and texte(seite(pz)["blocks"]) == ["Z"])


def fall_grenzen(did, did_b):
    now = ber(2026, 12, 3, 5, 10)
    old = now - 20 * 3600
    # geteilt: Seite von B, mit A geteilt (edit)
    pb = mkpage(BB, "Geteilt", [kopf("A"), liste(("G", True))])
    share(BB, pb, A, "edit")
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"seiten": [pb], "aufraeumen": [pb]})
    ok(f"geteilte Seite: aufraeumen per PUT abgelehnt ({s})", s == 400 and d.get("code") == "raum_freigabe_ungueltig", d)
    s, d, _ = call("GET", f"/api/settings/raum/{did}/freigaben", A)
    x = next((x for x in d["auswahl"]["seiten"] if x["id"] == pb), None)
    ok("... in der Auswahl ohne aufraeumen-Moeglichkeit", x is not None and x["aufraeumen"] is False and not x["eigene"], x)
    Fall(did, pb, now, seit={"G": old})
    rb = seite(pb)["rev"]
    r = lauf(now)
    ok(f"... untergeschoben: nie aufgeraeumt ({r.get(pb)})", r.get(pb) == "geteilt" and seite(pb)["rev"] == rb)
    # gesperrt (locked)
    pl = mkpage(A, "Gesperrt", [kopf("A"), liste(("L", True))])
    call("PATCH", f"/api/notes/{pl}", A, {"locked": True})
    Fall(did, pl, now, seit={"L": old})
    rl = seite(pl)["rev"]
    r = lauf(now)
    ok(f"gesperrte Seite: nichts ({r.get(pl)})", r.get(pl) == "gesperrt" and seite(pl)["rev"] == rl and ablage_von(pl) is None)
    call("PATCH", f"/api/notes/{pl}", A, {"locked": False})
    # Gedaechtnis
    mem = mkpage(A, "Erinnerungen", [absatz("x")])
    pg = mkpage(A, "Unter Gedaechtnis", [kopf("A"), liste(("Gd", True))], parent=mem)
    Fall(did, pg, now, seit={"Gd": old})
    with connect() as c, c:
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.db', ?)", (A, str(mem)))
    rg = seite(pg)["rev"]
    r = lauf(now)
    ok(f"Seite unter Gedaechtnis: nichts ({r.get(pg)})", r.get(pg) == "nicht_verfuegbar" and seite(pg)["rev"] == rg and ablage_von(pg) is None)
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"seiten": [pg], "aufraeumen": [pg]})
    ok(f"... PUT abgelehnt ({s})", s == 400)
    with connect() as c, c:
        c.execute("DELETE FROM user_kv WHERE uid=? AND k='memory.db'", (A,))
    # Papierkorb
    pt = mkpage(A, "Papierkorb", [kopf("A"), liste(("T", True))])
    Fall(did, pt, now, seit={"T": old})
    call("DELETE", f"/api/notes/{pt}", A)
    r = lauf(now)
    ok(f"Seite im Papierkorb: nichts ({r.get(pt)})", r.get(pt) == "nicht_verfuegbar" and texte(seite(pt)["blocks"]) == ["T"])
    # Display eines anderen Kontos mit untergeschobener Seite von A
    pf = mkpage(A, "Fremd", [kopf("A"), liste(("F", True))])
    Fall(did_b, pf, now, seit={"F": old})
    rf = seite(pf)["rev"]
    r = lauf(now)
    ok(f"fremdes Display mit untergeschobener Seite: nichts ({r.get(pf)})", r.get(pf) == "nicht_verfuegbar" and seite(pf)["rev"] == rf)
    einst_setzen(did_b, {})


def fall_api(did):
    p1 = mkpage(A, "Api Eins", [kopf("A"), liste(("a", True))])
    p2 = mkpage(A, "Api Zwei", [kopf("A"), liste(("b", True))])
    einst_setzen(did, {"theme": "saga"})
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"seiten": [p1, p2], "aufraeumen": [p1]})
    e = einst_of(did)
    ok(f"PUT seiten + aufraeumen ({s}, {e.get('aufraeumen')})", s == 200 and e.get("aufraeumen") == [p1] and d.get("aufraeumen") == [p1]
       and d.get("aufraeumen_regel") == {"uhr": 5, "frist_h": 8} and e.get("theme") == "saga", d)
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"aufraeumen": [p1, p2]})
    ok(f"... nur aufraeumen (beide freigegeben) ({s})", s == 200 and einst_of(did).get("aufraeumen") == [p1, p2])
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"seiten": [p2]})
    ok(f"... seiten ohne aufraeumen kuerzt aufraeumen ({einst_of(did).get('aufraeumen')})", s == 200 and einst_of(did).get("aufraeumen") == [p2])
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"seiten": [p1, p2]})
    ok("... Wiederfreigabe schaltet aufraeumen nicht still wieder ein", einst_of(did).get("aufraeumen") == [p2])
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"seiten": [p2], "aufraeumen": [p1]})
    ok(f"... aufraeumen fuer nicht freigegebene Seite -> 400 ({s})", s == 400 and einst_of(did).get("aufraeumen") == [p2])
    for bad in ([True], ["1"], 5, [p2] * 1 + [0]):
        s, _, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"aufraeumen": bad})
        ok(f"... ungueltig {bad!r} -> 400 ({s})", s == 400)
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/freigaben", A, {"aufraeumen": []})
    ok("... ausschalten", s == 200 and einst_of(did).get("aufraeumen") == [] and d.get("aufraeumen") == [])
    s, d, _ = call("GET", f"/api/settings/raum/{did}/freigaben", A)
    x = next((x for x in d["auswahl"]["seiten"] if x["id"] == p1), None)
    ok("GET: Auswahl mit aufraeumen (eigene Seite)", s == 200 and x and x["aufraeumen"] is True)


def fall_wieder_offen(did):
    """Wieder aufgehakt zwischen Planen und Sichern bzw. zwischen Sichern und Entfernen: bleibt immer stehen."""
    from saga import raum_aufraeumen as RA
    pid = mkpage(A, "Wieder offen", [kopf("A"), liste(("Eins", True), ("Zwei", True), ("Drei", True))])
    now = ber(2026, 12, 3, 5, 10)
    old = now - 20 * 3600
    Fall(did, pid, now, seit={"Eins": old, "Zwei": old, "Drei": old})
    orig_planen, orig_sichern = RA.planen, RA.sichern

    def planen(*a, **k):
        r = orig_planen(*a, **k)
        handy(A, pid, lambda bl: setze(bl, "Eins", False))          # nach dem Planen, vor dem Sichern
        return r

    def sichern(*a, **k):
        r = orig_sichern(*a, **k)
        handy(A, pid, lambda bl: setze(bl, "Zwei", False))          # nach dem Sichern, vor dem Entfernen
        return r
    RA.planen, RA.sichern = planen, sichern
    try:
        r = lauf(now)
    finally:
        RA.planen, RA.sichern = orig_planen, orig_sichern
    st = seite(pid)
    ok(f"wieder aufgehakt vor Schritt 1 und vor Schritt 2: beide bleiben offen stehen ({r.get(pid)}, {texte(st['blocks'])})",
       r.get(pid) == 1 and texte(st["blocks"], erledigt=False) == ["Eins", "Zwei"] and texte(st["blocks"]) == ["Eins", "Zwei"])
    ab = seite(ablage_von(pid))
    ok(f"... in der Ablage stehen sie zusaetzlich (doppelt, nichts verloren) ({texte(ab['blocks'])})",
       texte(ab["blocks"]) == ["Eins", "Zwei", "Drei"])
    # Text am Handy geaendert zwischen Planen und Entfernen: bleibt
    pid2 = mkpage(A, "Text geaendert", [kopf("A"), liste(("Alt", True), ("Unter", True, [("Kind", True)]))])
    Fall(did, pid2, now, seit={"Alt": old, "Unter": old, "Kind": old})

    def sichern2(*a, **k):
        r = orig_sichern(*a, **k)

        def f(bl):
            b, x = finde(bl, "Kind")[0]
            x["content"] = "Kind neu"
        handy(A, pid2, f)
        return r
    RA.sichern = sichern2
    try:
        r = lauf(now)
    finally:
        RA.sichern = orig_sichern
    ok(f"Unterpunkt am Handy geaendert zwischen den Schritten: Elternpunkt bleibt ({r.get(pid2)}, {texte(seite(pid2)['blocks'])})",
       r.get(pid2) == 1 and texte(seite(pid2)["blocks"]) == ["Unter", "Kind neu"])


def fall_konflikt(did):
    """Handy speichert genau zwischen Lesen und Speichern - in Schritt 1 (Ablage) und Schritt 2 (Liste)."""
    from saga import pages, raum_aufraeumen as RA
    pid = mkpage(A, "Konflikt", [kopf("A"), liste(("K1", True), ("K2", False))])
    now = ber(2026, 12, 3, 5, 10)
    old = now - 20 * 3600
    Fall(did, pid, now, seit={"K1": old})
    RA.ablage(A, pid, "Konflikt", f"raum:{did}")            # Ablage vorab anlegen (damit Schritt 1 sie bearbeitet)
    aid = ablage_von(pid)
    handy(A, aid, lambda bl: bl.append(absatz("Notiz in der Ablage")))
    orig = pages._note_update
    stoer = {aid: 1, pid: 1}

    def upd(uid, nid, b, *a, **k):
        if stoer.get(nid, 0) > 0 and "body" in b:
            stoer[nid] -= 1
            if nid == aid:
                handy(A, aid, lambda bl: bl.append(absatz("Handy in der Ablage")))
            else:
                handy(A, pid, lambda bl: bl[1]["data"]["items"].append(it(("Vom Handy", False))))
        return orig(uid, nid, b, *a, **k)
    pages._note_update = upd
    try:
        r = lauf(now)
    finally:
        pages._note_update = orig
    st, ab = seite(pid), seite(aid)
    ok(f"Konflikt in beiden Schritten: neu gelesen, aufgeraeumt ({r.get(pid)}, {stoer})", r.get(pid) == 1 and stoer == {aid: 0, pid: 0})
    ok(f"... Handy-Aenderungen bleiben ({texte(st['blocks'])})", texte(st["blocks"]) == ["K2", "Vom Handy"]
       and any(b["type"] == "paragraph" and b["data"]["text"] == "Handy in der Ablage" for b in ab["blocks"])
       and any(b["type"] == "paragraph" and b["data"]["text"] == "Notiz in der Ablage" for b in ab["blocks"]))
    ok("... K1 in der Ablage", texte(ab["blocks"]) == ["K1"])
    # Schritt 2 scheitert dauerhaft (Handy jedes Mal schneller): doppelt, nichts verloren
    pid2 = mkpage(A, "Dauerkonflikt", [kopf("A"), liste(("D1", True), ("D2", False))])
    Fall(did, pid2, now, seit={"D1": old})
    n = {"x": 0}

    def upd2(uid, nid, b, *a, **k):
        if nid == pid2 and "body" in b:
            n["x"] += 1
            handy(A, pid2, lambda bl: bl.append(absatz(f"Handy {n['x']}")))
        return orig(uid, nid, b, *a, **k)
    pages._note_update = upd2
    try:
        r = lauf(now)
    finally:
        pages._note_update = orig
    ok(f"Schritt 2 scheitert dauerhaft: nichts entfernt, Punkt doppelt ({r.get(pid2)}, Versuche {n['x']})",
       r.get(pid2) == 0 and texte(seite(pid2)["blocks"]) == ["D1", "D2"] and texte(seite(ablage_von(pid2))["blocks"]) == ["D1"]
       and kv(A, f"raum.aufgeraeumt:{pid2}") == "2026-12-03")
    r = lauf(now + 600)
    ok(f"... am selben Tag kein zweites Sichern ({r.get(pid2)})", r.get(pid2) == "schon" and texte(seite(ablage_von(pid2))["blocks"]) == ["D1"])


def fall_abbruch(did):
    """Abbruch nach Schritt 1 (Prozess stirbt): doppelt, nichts verloren; am selben Tag nicht noch einmal."""
    from saga import raum_aufraeumen as RA
    pid = mkpage(A, "Abbruch", [kopf("A"), liste(("Ab1", True), ("Ab2", True), ("Offen", False))])
    now = ber(2026, 12, 3, 5, 10)
    old = now - 20 * 3600
    Fall(did, pid, now, seit={"Ab1": old, "Ab2": old})
    vor = seite(pid)
    orig = RA.entfernen

    def kaputt(*a, **k):
        raise RuntimeError("Abbruch nach Schritt 1 (Test)")
    RA.entfernen = kaputt
    try:
        r = lauf(now)
    finally:
        RA.entfernen = orig
    aid = ablage_von(pid)
    ok(f"Abbruch nach Schritt 1: Liste unveraendert, Punkte in der Ablage ({r.get(pid)})", r.get(pid) == "fehler"
       and js(seite(pid)["blocks"]) == js(vor["blocks"]) and seite(pid)["rev"] == vor["rev"] and texte(seite(aid)["blocks"]) == ["Ab1", "Ab2"])
    r = lauf(now + 600)
    ok(f"... selber Tag: kein zweites Sichern ({r.get(pid)})", r.get(pid) == "schon" and texte(seite(aid)["blocks"]) == ["Ab1", "Ab2"])
    now2 = ber(2026, 12, 4, 5, 10)
    Fall(did, pid, now2, seit={"Ab1": old, "Ab2": old})
    r = lauf(now2)
    alle = texte(seite(pid)["blocks"]) + texte(seite(aid)["blocks"])
    ok(f"... naechster Tag: entfernt, nichts verloren ({r.get(pid)}, {alle})", r.get(pid) == 2 and texte(seite(pid)["blocks"]) == ["Offen"]
       and alle.count("Ab1") >= 1 and alle.count("Ab2") >= 1)


def fall_zwei_worker(did):
    from saga import raum_aufraeumen as RA
    import psycopg, db
    pid = mkpage(A, "Zwei Worker", [kopf("A"), liste(*[(f"W{i}", True) for i in range(6)], ("Bleibt", False))])
    now = ber(2026, 12, 3, 5, 10)
    old = now - 20 * 3600
    # fremd gehaltene Sperre: Lauf laesst aus
    Fall(did, pid, now, seit={f"W{i}": old for i in range(6)})
    lk = psycopg.connect(db.DATABASE_URL, autocommit=True)
    lk.execute("SELECT pg_advisory_lock(%s)", (RA.LOCK_ID,))
    try:
        r = lauf(now)
    finally:
        lk.execute("SELECT pg_advisory_unlock(%s)", (RA.LOCK_ID,))
        lk.close()
    ok(f"Sperre von einem anderen Worker gehalten: Lauf laesst aus ({r})", r is None and len(texte(seite(pid)["blocks"])) == 7)
    # zwei gleichzeitig (Startschuss), der langsame Schritt 1 haelt die Sperre lange genug
    orig = RA.sichern

    def langsam(*a, **k):
        time.sleep(1.0)
        return orig(*a, **k)
    RA.sichern = langsam
    bar, out = threading.Barrier(2), []

    def w():
        bar.wait()
        out.append(RA.lauf(now))
    th = [threading.Thread(target=w) for _ in range(2)]
    try:
        [x.start() for x in th]
        [x.join(120) for x in th]
    finally:
        RA.sichern = orig
    erg = sorted(str(x.get(pid) if isinstance(x, dict) else x) for x in out)
    ab = seite(ablage_von(pid))
    ok(f"zwei Worker gleichzeitig: genau einer raeumt auf ({erg})", erg in (["6", "None"], ["6", "schon"]), out)
    ok(f"... jeder Punkt genau einmal in der Ablage ({texte(ab['blocks'])})", texte(ab["blocks"]) == [f"W{i}" for i in range(6)]
       and texte(seite(pid)["blocks"]) == ["Bleibt"])
    # nacheinander am selben Tag: Merker
    r = lauf(now + 5)
    ok(f"... danach noch ein Lauf: schon ({r.get(pid)})", r.get(pid) == "schon")


def fall_uhr(did):
    pid = mkpage(A, "Uhr", [kopf("A"), liste(("U1", True), ("U2", True))])
    old = ber(2026, 12, 1, 12, 0)
    vor5 = ber(2026, 12, 3, 4, 59, 30)
    Fall(did, pid, vor5, seit={"U1": old})
    r = lauf(vor5)
    ok(f"vor 5:00 Ortszeit: nichts ({r})", pid not in r and texte(seite(pid)["blocks"]) == ["U1", "U2"])
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (A, f"raum.aufgeraeumt:{pid}", "2026-12-01"))
    spaet = ber(2026, 12, 3, 11, 30)                       # Server war um 5:00 aus: Start um 11:30
    Fall(did, pid, spaet, seit={"U1": old})
    r = lauf(spaet)
    ok(f"verpasster Lauf (Merker von vorgestern) wird um 11:30 nachgeholt ({r.get(pid)})", r.get(pid) == 1
       and texte(seite(pid)["blocks"]) == ["U2"] and kv(A, f"raum.aufgeraeumt:{pid}") == "2026-12-03")
    # andere Zeitzone des Kontos: 5:00 in Tokio
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'task_due', ?)",
                  (A, json.dumps({"on": False, "time": "07:30", "tz": "Asia/Tokyo"})))
    tok = datetime(2026, 12, 5, 5, 0, 10, tzinfo=ZoneInfo("Asia/Tokyo")).timestamp()     # Berlin: 21:00 am Vortag
    Fall(did, pid, tok, seit={"U2": old})
    r = lauf(tok)
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'task_due', ?)",
                  (A, json.dumps({"on": False, "time": "07:30", "tz": "Europe/Berlin"})))
    ok(f"Ortszeit des Kontos (Asia/Tokyo 5:00) ({r.get(pid)})", r.get(pid) == 1 and kv(A, f"raum.aufgeraeumt:{pid}") == "2026-12-05")


def fall_zustand(did, tok):
    """/zustand legt erledigt_beob an (erster Blick und Eintraege von vor 3060), danach keine weiteren Schreibvorgaenge;
    echter Ablauf mit Zeitpunkten aus /zustand."""
    from saga import raum_aufraeumen as RA
    pid = mkpage(A, "Echt", [kopf("A"), liste(("Schon da", True), ("Spaeter", False), ("Bleibt", False))])
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = einstellungen - 'aufraeumen' WHERE uid LIKE 'rsa-%'")
    einst_setzen(did, {"seiten": [pid], "aufraeumen": [pid]}, last_seen=time.time())
    t0 = time.time()
    s, d, _ = call("GET", "/api/raum/v1/zustand", tok)
    e = einst_of(did)
    beob = (e.get("erledigt_beob") or {}).get(str(pid))
    ok(f"/zustand erster Blick: erledigt_beob gesetzt ({beob})", s == 200 and isinstance(beob, int) and abs(beob - t0) < 30
       and e["erledigt_seit"][str(pid)] == {str(kennung(pid, "Schon da")): 0}, e)
    b1 = js(einst_of(did))
    call("GET", "/api/raum/v1/zustand", tok)
    ok("... weiterer /zustand schreibt nichts", js(einst_of(did)) == b1)
    # Stand vor 3060: Eintrag ohne erledigt_beob -> beim naechsten /zustand "ab jetzt"
    e = einst_of(did); e.pop("erledigt_beob"); einst_setzen(did, e)
    t1 = time.time()
    call("GET", "/api/raum/v1/zustand", tok)
    beob2 = (einst_of(did).get("erledigt_beob") or {}).get(str(pid))
    ok(f"... Eintrag von vor 3060: Beginn ab jetzt ({beob2})", isinstance(beob2, int) and beob2 >= int(t1) - 1
       and einst_of(did)["erledigt_seit"][str(pid)] == {str(kennung(pid, "Schon da")): 0})
    handy(A, pid, lambda bl: setze(bl, "Spaeter", True))
    call("GET", "/api/raum/v1/zustand", tok)
    seit = einst_of(did)["erledigt_seit"][str(pid)]
    ts = seit.get(str(kennung(pid, "Spaeter")))
    ok(f"... am Handy abgehakt: Zeitpunkt gemerkt ({ts})", isinstance(ts, int) and ts > 0)
    # Zeitzone so waehlen, dass jetzt dort 6 bis 20 Uhr ist
    zone = next(z for z in [f"Etc/GMT{'+' if o < 0 else '-'}{abs(o)}" for o in range(-11, 14) if o]
                if 6 <= datetime.now(ZoneInfo(z)).hour <= 20)
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'task_due', ?)", (A, json.dumps({"on": False, "time": "07:30", "tz": zone})))
    now = time.time()
    r = RA.lauf(now)
    ok(f"... echt: frisch abgehakt und erst kurz beobachtet -> nichts ({r.get(pid)})", r.get(pid) == 0 and texte(seite(pid)["blocks"]) == ["Schon da", "Spaeter", "Bleibt"])
    with connect() as c, c:
        c.execute("DELETE FROM user_kv WHERE uid=? AND k=?", (A, f"raum.aufgeraeumt:{pid}"))
    e = einst_of(did)
    e["erledigt_beob"][str(pid)] -= H8 + 60                       # Beobachtung 8 h frueher begonnen
    einst_setzen(did, e)
    r = RA.lauf(now)
    ok(f"... Beobachtung seit 8 h gespeichert: 'Schon da' wandert, 'Spaeter' (frisch) bleibt ({r.get(pid)})",
       r.get(pid) == 1 and texte(seite(pid)["blocks"]) == ["Spaeter", "Bleibt"])
    s, d, _ = call("GET", "/api/raum/v1/zustand", tok)
    x = next((x for x in d.get("listen") or [] if x.get("id") == pid), None)
    ok(f"... /zustand danach: offene Punkte unveraendert, verschwundener Punkt vergessen ({x and [e_['text'] for e_ in x['eintraege']]})",
       x is not None and [e_["text"] for e_ in x["eintraege"]] == ["Bleibt"]
       and str(kennung(pid, "Spaeter")) in einst_of(did)["erledigt_seit"][str(pid)] and len(einst_of(did)["erledigt_seit"][str(pid)]) == 1)
    ab = ablage_von(pid)
    ok("... Ablage nicht in /zustand", ab and all(x_.get("id") != ab for x_ in d.get("listen") or []))
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'task_due', ?)",
                  (A, json.dumps({"on": False, "time": "07:30", "tz": "Europe/Berlin"})))


def fall_takt():
    from saga import raum_aufraeumen as RA, tasksrc
    n0 = tasksrc.TAKT.count(RA._takt)
    RA.register(); RA.register()
    ok(f"Takt: einmal angemeldet ({n0} -> {tasksrc.TAKT.count(RA._takt)})", tasksrc.TAKT.count(RA._takt) == 1)
    orig, gerufen = RA.lauf, []
    RA.lauf = lambda now=None: gerufen.append(1)
    try:
        old = os.environ.get("SAGA_RAUM_AUFRAEUMEN")
        os.environ["SAGA_RAUM_AUFRAEUMEN"] = "0"
        RA._takt()
        aus = len(gerufen)
        os.environ["SAGA_RAUM_AUFRAEUMEN"] = "1"
        RA._takt()
        an = len(gerufen)
    finally:
        RA.lauf = orig
        if old is None:
            os.environ.pop("SAGA_RAUM_AUFRAEUMEN", None)
        else:
            os.environ["SAGA_RAUM_AUFRAEUMEN"] = old
    ok(f"... SAGA_RAUM_AUFRAEUMEN=0 schaltet den Takt ab ({aus}, {an})", aus == 0 and an == 1)


def fall_takt_echt(did):
    """Ende zu Ende ueber den echten Takt (saga.tasksrc-Thread im Testprozess, kurzer TICK, echte Uhr)."""
    from saga import raum_aufraeumen as RA, tasksrc
    pid = mkpage(A, "Takt echt", [kopf("A"), liste(("E1", True), ("E2", False))])
    zone = next(z for z in [f"Etc/GMT{'+' if o < 0 else '-'}{abs(o)}" for o in range(-11, 14) if o]
                if 6 <= datetime.now(ZoneInfo(z)).hour <= 20)
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'task_due', ?)", (A, json.dumps({"on": False, "time": "07:30", "tz": zone})))
    now = time.time()
    Fall(did, pid, now, seit={"E1": now - H8 - 120})
    RA.register()
    alt_env, alt_tick = os.environ.get("SAGA_RAUM_AUFRAEUMEN"), tasksrc.TICK
    os.environ["SAGA_RAUM_AUFRAEUMEN"] = "1"
    tasksrc.TICK = 0.3
    t0 = time.time()
    tasksrc.start()
    try:
        for _ in range(150):
            if texte(seite(pid)["blocks"]) == ["E2"]:
                break
            time.sleep(0.2)
    finally:
        tasksrc.stop()
        tasksrc.TICK = alt_tick
        if alt_env is None:
            os.environ.pop("SAGA_RAUM_AUFRAEUMEN", None)
        else:
            os.environ["SAGA_RAUM_AUFRAEUMEN"] = alt_env
    ok(f"echter Takt (tasksrc-Thread): aufgeraeumt nach {time.time() - t0:.1f} s ({zone})", texte(seite(pid)["blocks"]) == ["E2"]
       and texte(seite(ablage_von(pid))["blocks"]) == ["E1"], texte(seite(pid)["blocks"]))
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'task_due', ?)",
                  (A, json.dumps({"on": False, "time": "07:30", "tz": "Europe/Berlin"})))


def fall_planen_rein():
    """planen() ohne Datenbank: synchronisierte Bloecke (Original und Kopie) und zu tief verschachtelte Unterpunkte bleiben."""
    from saga import raum_aufraeumen as RA, raum_seiten as RS
    from saga.notes import MAX_NEST
    sync = {"id": bid(), "type": "synced", "data": {"sid": "s1", "src": {"original": True}, "blocks": [liste(("Im Original", True))]}}
    tief = ("Oben", True)
    for i in range(MAX_NEST + 3):
        tief = (f"Ebene {i}", True, [tief])
    blocks = [kopf("A"), sync, liste(("Normal", True)), liste(tief), liste(("Flach", True, [("Kind", True)]))]
    seit = {str(p["id"]): 1 for p in RS.punkte(4242, blocks)}
    plan = RA.planen(4242, blocks, seit, 10 * H8)
    namen = [p["item"]["content"] for p in plan]
    ok(f"planen: synchronisierter Block und zu tiefe Unterpunkte bleiben, Teilbaum nur als Wurzel ({namen})",
       namen == ["Normal", "Flach"] and [x["content"] for x in plan[1]["item"]["items"]] == ["Kind"], namen)


def fall_angriff(did):
    """Pruefer (3060): Handy aendert Liste oder Ablage genau zwischen Sichern und Entfernen (Kennungen verschoben,
    offener Unterpunkt unter einen reifen Punkt, Kopie in der Ablage geaendert, Ablage im Papierkorb, Ablage gesperrt).
    Nie verschwindet ein offener Punkt, nie einer, der nicht in der Ablage steht."""
    from saga import raum_aufraeumen as RA, raum_seiten as RS
    now = ber(2026, 12, 3, 5, 20)
    old = now - 20 * 3600
    orig_sichern = RA.sichern

    def nach_sichern(fn):
        def s(*a, **k):
            r = orig_sichern(*a, **k)
            fn(r)
            return r
        return s

    # 1) zwei reife "Milch" (Kennung n=1/n=2): offenes "Milch" ganz vorn eingefuegt (n=1 zeigt jetzt darauf), das zweite
    #    reife "Milch" wieder geoeffnet, offener Unterpunkt unter das reife "Eier" eingerueckt
    pid = mkpage(A, "Angriff", [kopf("A"), liste(("Milch", True), ("Milch", True), ("Eier", True), ("Brot", True))])
    Fall(did, pid, now)
    e = einst_of(did)
    e["erledigt_seit"][str(pid)] = {str(p["id"]): old for p in RS.punkte(pid, seite(pid)["blocks"]) if p["erledigt"]}
    einst_setzen(did, e, last_seen=now)

    def f1(_r):
        def g(bl):
            items = bl[1]["data"]["items"]
            items[1]["meta"]["checked"] = False
            items.insert(0, it(("Milch", False)))
            next(x for x in items if x["content"] == "Eier")["items"].append(it(("Bio", False)))
        handy(A, pid, g)
    RA.sichern = nach_sichern(f1)
    try:
        r = lauf(now)
    finally:
        RA.sichern = orig_sichern
    st = seite(pid)
    ab = texte(seite(ablage_von(pid))["blocks"])
    ok(f"Angriff Kennungen: offene Punkte bleiben, nur reife abgehakte weg ({r.get(pid)}, {texte(st['blocks'])}, Ablage {ab})",
       r.get(pid) == 2 and texte(st["blocks"]) == ["Milch", "Milch", "Eier", "Bio"]
       and texte(st["blocks"], erledigt=False) == ["Milch", "Milch", "Bio"] and sorted(ab) == ["Brot", "Eier", "Milch", "Milch"])
    # 2) Kopie in der Ablage zwischen den Schritten geaendert: der Punkt bleibt auf der Liste
    pid4 = mkpage(A, "Angriff Ablage geaendert", [kopf("A"), liste(("L1", True), ("L2", True))])
    Fall(did, pid4, now, seit={"L1": old, "L2": old})
    RA.sichern = nach_sichern(lambda r: handy(A, r[0], lambda bl: setze(bl, "L1", False)))
    try:
        r = lauf(now)
    finally:
        RA.sichern = orig_sichern
    ok(f"Kopie in der Ablage zwischen den Schritten geaendert: Punkt bleibt ({r.get(pid4)}, {texte(seite(pid4)['blocks'])})",
       r.get(pid4) == 1 and texte(seite(pid4)["blocks"]) == ["L1"])
    # 3) Ablage zwischen den Schritten in den Papierkorb: nichts entfernt
    pid2 = mkpage(A, "Angriff Papierkorb", [kopf("A"), liste(("P1", True), ("P2", False))])
    Fall(did, pid2, now, seit={"P1": old})
    vor = seite(pid2)

    def f2(r):
        with connect() as c, c:
            c.execute("UPDATE note SET deleted_at=? WHERE id=?", (time.time(), r[0]))
    RA.sichern = nach_sichern(f2)
    try:
        r = lauf(now)
    finally:
        RA.sichern = orig_sichern
    ok(f"Ablage zwischen den Schritten im Papierkorb: Liste unveraendert ({r.get(pid2)})",
       r.get(pid2) == "ablage_fehler" and js(seite(pid2)["blocks"]) == js(vor["blocks"]) and seite(pid2)["rev"] == vor["rev"])
    # 4) gesperrte Ablage (3063): wie bei "voll" entsteht eine neue Ablage, die gesperrte bleibt unberuehrt
    pid3 = mkpage(A, "Angriff gesperrt", [kopf("A"), liste(("G1", True))])
    Fall(did, pid3, now, seit={"G1": old})
    RA.ablage(A, pid3, "Angriff gesperrt", f"raum:{did}")
    gesperrt_id = ablage_von(pid3)
    with connect() as c, c:
        c.execute("UPDATE note SET locked=1 WHERE id=?", (gesperrt_id,))
    vor_a = seite(gesperrt_id)
    r = lauf(now)
    neu_id = ablage_von(pid3)
    ok(f"gesperrte Ablage: neue Ablage angelegt, Punkt verschoben ({r.get(pid3)})", r.get(pid3) == 1
       and neu_id and neu_id != gesperrt_id and texte(seite(pid3)["blocks"]) == [] and "G1" in texte(seite(neu_id)["blocks"]))
    ok("... gesperrte Ablage unveraendert", js(seite(gesperrt_id)["blocks"]) == js(vor_a["blocks"]) and seite(gesperrt_id)["rev"] == vor_a["rev"])


def fall_3063(did, tok):
    """Nacharbeiten 3063: Luecke in der Beobachtung, Takt-Kosten (connect_timeout, Logdrosselung, unbeobachtet ohne Laden)."""
    from saga import raum_aufraeumen as RA, raum_seiten as RS
    # a) seit_abgleich: Luecke -> gemerkter Zeitpunkt davor gilt ab luecke_ab; 0 bleibt 0; neuere bleiben
    n = RS.seit_abgleich({"1": 100, "2": 0, "3": 900}, [1, 2, 3], 1000, 500)
    ok(f"seit_abgleich mit Luecke: 100 -> 500, 0 bleibt, 900 bleibt ({n})", n == {"1": 500, "2": 0, "3": 900})
    n = RS.seit_abgleich({"1": 100}, [1], 1000, 5000)
    ok(f"... nie spaeter als jetzt ({n})", n == {"1": 1000})
    n = RS.seit_abgleich({"1": 100}, [1], 1000)
    ok(f"... ohne Luecke wie bisher ({n})", n == {"1": 100})
    # b) /zustand nach Display-Pause: Seite zwischenzeitlich geaendert -> Zeitpunkt = Aenderungszeit der Seite
    now = time.time()
    old = int(now - 20 * 3600)
    pid = mkpage(A, "Luecke", [kopf("A"), liste(("Wieder", True), ("Frei", False))])
    k = str(kennung(pid, "Wieder"))
    base = {"seiten": [pid], "erledigt_seit": {str(pid): {k: old}}, "erledigt_beob": {str(pid): old - 3600}}
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = einstellungen - 'aufraeumen' WHERE uid LIKE 'rsa-%'")
    einst_setzen(did, base, last_seen=now - 3600)
    handy(A, pid, lambda bl: setze(bl, "Wieder", False))
    handy(A, pid, lambda bl: setze(bl, "Wieder", True))          # zwischenzeitlich offen und wieder abgehakt, Display aus
    t0 = time.time()
    s, d, _ = call("GET", "/api/raum/v1/zustand", tok)
    ts = (einst_of(did)["erledigt_seit"].get(str(pid)) or {}).get(k)
    ok(f"Display war 1 h aus, Seite geaendert: Zeitpunkt = Aenderungszeit, nicht der alte ({ts}, alt {old})",
       s == 200 and isinstance(ts, int) and ts >= int(t0) - 60, einst_of(did))
    # c) Gegenprobe: Display war nicht weg (last_seen frisch) -> alter Zeitpunkt bleibt
    einst_setzen(did, base, last_seen=time.time() - 5)
    handy(A, pid, lambda bl: setze(bl, "Frei", True))
    s, d, _ = call("GET", "/api/raum/v1/zustand", tok)
    ts2 = (einst_of(did)["erledigt_seit"].get(str(pid)) or {}).get(k)
    ok(f"Display ohne Pause, Seite geaendert: alter Zeitpunkt bleibt ({ts2})", s == 200 and ts2 == old, einst_of(did))
    # d) Pause, Seite aber NICHT seit dem gemerkten Zeitpunkt geaendert -> alter Zeitpunkt bleibt
    with connect() as c, c:
        c.execute("UPDATE note SET updated=? WHERE id=?", (old - 7200, pid))
    einst_setzen(did, base, last_seen=time.time() - 3600)
    s, d, _ = call("GET", "/api/raum/v1/zustand", tok)
    ts3 = (einst_of(did)["erledigt_seit"].get(str(pid)) or {}).get(k)
    ok(f"Display-Pause, Seite unveraendert: alter Zeitpunkt bleibt ({ts3})", s == 200 and ts3 == old, einst_of(did))
    # d2) echter Ablauf nach einem Neustart: zuerst POST /hallo, dann /zustand (die Luecke steht dauerhaft am Geraet)
    einst_setzen(did, base, last_seen=time.time() - 3600)
    handy(A, pid, lambda bl: setze(bl, "Wieder", False))
    handy(A, pid, lambda bl: setze(bl, "Wieder", True))
    t0 = time.time()
    sh, _, _ = call("POST", "/api/raum/v1/hallo", tok, {"app_version": "t3063"})
    ls = einst_of(did).get("luecke_seit")
    ok(f"hallo nach 1 h Pause: luecke_seit am Geraet gemerkt ({sh}, {ls})", sh == 200 and isinstance(ls, int) and abs(ls - (t0 - 3600)) < 30)
    s, d, _ = call("GET", "/api/raum/v1/zustand", tok)
    ts4 = (einst_of(did)["erledigt_seit"].get(str(pid)) or {}).get(k)
    ok(f"... danach /zustand: Zeitpunkt = Aenderungszeit ({ts4}, alt {old})", s == 200 and isinstance(ts4, int) and ts4 >= int(t0) - 60, einst_of(did))
    ok("... luecke_seit nach dem Abgleich geloescht", "luecke_seit" not in einst_of(did), einst_of(did))
    # d3) Long-Poll /medien/befehle vor /zustand (schreibt last_seen ebenfalls), zwei Seiten
    pid_b = mkpage(A, "Luecke B", [kopf("A"), liste(("Wieder B", True), ("Frei B", False))])
    kb = str(kennung(pid_b, "Wieder B"))
    zwei = {"seiten": [pid, pid_b], "erledigt_seit": {str(pid): {k: old}, str(pid_b): {kb: old}},
            "erledigt_beob": {str(pid): old - 3600, str(pid_b): old - 3600}}
    einst_setzen(did, zwei, last_seen=time.time() - 3600)
    for nid, txt in ((pid, "Wieder"), (pid_b, "Wieder B")):
        handy(A, nid, lambda bl, txt=txt: setze(bl, txt, False))
        handy(A, nid, lambda bl, txt=txt: setze(bl, txt, True))
    t0 = time.time()
    sb, _, _ = call("GET", "/api/raum/v1/medien/befehle?nach=0&epoche=x", tok)
    s, d, _ = call("GET", "/api/raum/v1/zustand", tok)
    e2 = einst_of(did)
    ta, tb = e2["erledigt_seit"][str(pid)].get(k), e2["erledigt_seit"][str(pid_b)].get(kb)
    ok(f"Long-Poll vor /zustand, zwei Seiten: beide Zeitpunkte = Aenderungszeit ({sb}, {ta}, {tb})",
       s == 200 and all(isinstance(x, int) and x >= int(t0) - 120 for x in (ta, tb)) and "luecke_seit" not in e2, e2)
    # d4) Wert 0 (beim ersten Blick abgehakt) in der Luecke auf- und wieder abgehakt: erledigt_beob rueckt nach hinten,
    # die Anzeige (Wert 0) bleibt unveraendert
    base0 = {"seiten": [pid], "erledigt_seit": {str(pid): {k: 0}}, "erledigt_beob": {str(pid): old}}
    einst_setzen(did, base0, last_seen=time.time() - 3600)
    handy(A, pid, lambda bl: setze(bl, "Wieder", False))
    handy(A, pid, lambda bl: setze(bl, "Wieder", True))
    t0 = time.time()
    call("POST", "/api/raum/v1/hallo", tok, {"app_version": "t3063"})
    s, d, _ = call("GET", "/api/raum/v1/zustand", tok)
    with connect() as c:
        devs = RA.geraete(c, A)
    sa = (RA.abgehakt_seit(pid, devs, time.time()) or {}).get(k)
    e3 = einst_of(did)
    ok(f"Wert 0 + Luecke: Abhakzeit fuer das Aufraeumen nicht vor der Aenderung ({sa}, beob {old})",
       isinstance(sa, (int, float)) and sa >= int(t0) - 60 and e3["erledigt_seit"][str(pid)][k] == 0, e3)
    # d5) Uhrsprung: seit_abgleich zieht nie nach vorn
    ok("seit_abgleich: kein Zeitpunkt wandert nach vorn", RS.seit_abgleich({"1": 900}, [1], 100, 5000) == {"1": 900}
       or RS.seit_abgleich({"1": 900}, [1], 100, 950) == {"1": 900})
    # e) connect_timeout fuer die Sperr-Verbindung des Takts
    orig, kw = RA.psycopg.connect, []

    def spion(*a, **k_):
        kw.append(k_)
        return orig(*a, **k_)
    RA.psycopg.connect = spion
    try:
        with connect() as c, c:
            c.execute("UPDATE raum_device SET einstellungen = einstellungen - 'aufraeumen' WHERE uid LIKE 'rsa-%'")
        lauf(time.time())
    finally:
        RA.psycopg.connect = orig
    ok(f"Takt: psycopg.connect mit connect_timeout ({kw})", kw and kw[0].get("connect_timeout") == RA.CONNECT_TIMEOUT_S and 0 < RA.CONNECT_TIMEOUT_S <= 30)
    # f) Logdrosselung: gleiche Fehlzeile hoechstens einmal je LOG_PAUSE_S
    buf = io.StringIO()
    RA._log_letzt.clear()
    with contextlib.redirect_stdout(buf):
        for i in range(5):
            RA._log_selten(("t", 1), "zeile-a", now=1000.0 + i * 60)
        RA._log_selten(("t", 2), "zeile-b", now=1000.0)
        RA._log_selten(("t", 1), "zeile-a", now=1000.0 + RA.LOG_PAUSE_S + 1)
    ok(f"Logzeile 'fehler' gedrosselt: je Schluessel einmal je Pause ({buf.getvalue().split()})",
       buf.getvalue().split() == ["zeile-a", "zeile-b", "zeile-a"])
    # g) im Lauf: wirft eine Seite jede Minute, steht die Zeile nur einmal im Log - das Ergebnis bleibt "fehler"
    fn = ber(2026, 12, 6, 6, 0)                                  # nach 5:00 Ortszeit (sonst laeuft der Takt nicht)
    pid2 = mkpage(A, "Fehlerseite", [kopf("A"), liste(("F1", True))])
    Fall(did, pid2, fn, seit={"F1": fn - 20 * 3600})
    orig_seite, RA._log_letzt = RA.seite, {}

    def kaputt(*a, **k_):
        raise ValueError("x")
    RA.seite = kaputt
    try:
        r1 = lauf(fn)
        n1 = lauf.log.count(f"Seite {pid2}: ValueError")
        r2 = lauf(fn + 60)
        n2 = lauf.log.count(f"Seite {pid2}: ValueError")
    finally:
        RA.seite = orig_seite
    ok(f"Lauf: Fehler jede Minute, Logzeile nur einmal ({r1.get(pid2)}, {r2.get(pid2)}, {n1}, {n2})",
       r1.get(pid2) == "fehler" and r2.get(pid2) == "fehler" and n1 == 1 and n2 == 1)
    # h) "unbeobachtet": die Seite wird gar nicht erst geladen
    Fall(did, pid2, fn, seit={"F1": fn - 20 * 3600})
    with connect() as c, c:
        c.execute("UPDATE raum_device SET last_seen=? WHERE id=?", (fn - 3600, did))
    orig_laden, geladen = RA.raum_seiten.laden, []
    RA.raum_seiten.laden = lambda c, o, p: (geladen.append(p), orig_laden(c, o, p))[1]
    try:
        r = lauf(fn)
    finally:
        RA.raum_seiten.laden = orig_laden
    ok(f"unbeobachtet: Seite nicht geladen ({r.get(pid2)}, {geladen})", r.get(pid2) == "unbeobachtet" and pid2 not in geladen)


def run():
    from saga import raum
    did, tok = raum.anlegen(A, "Kueche")
    did2, _ = raum.anlegen(A, "Flur")
    did_b, _ = raum.anlegen(BB, "Fremd")
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'task_due', ?)",
                  (A, json.dumps({"on": False, "time": "07:30", "tz": "Europe/Berlin"})))
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'lang', 'de')", (A,))     # Namen der Ablage
    fall_planen_rein()
    fall_api(did)
    pid, aid = fall_grund(did)
    fall_wiederverwenden(did, pid, aid)
    fall_frist(did)
    fall_null(did)
    fall_mehrere(did, did2)
    fall_markiert(did)
    fall_grenzen(did, did_b)
    fall_wieder_offen(did)
    fall_konflikt(did)
    fall_abbruch(did)
    fall_angriff(did)
    fall_zwei_worker(did)
    fall_uhr(did)
    fall_zustand(did, tok)
    fall_3063(did, tok)
    fall_takt()
    fall_takt_echt(did)
    ok(f"Datenschutz: keine Punkttexte in den Logzeilen des Laufs ({len(lauf.log)} Zeichen)", MARK not in lauf.log and "Apfel" not in lauf.log,
       [x for x in lauf.log.splitlines() if MARK in x or "Apfel" in x][:3])
    pth = os.environ.get("SAGA_SERVER_LOG") or os.environ.get("HK_TEST_LOG")
    if pth and os.path.exists(pth):
        txt = open(pth, encoding="utf-8", errors="replace").read()
        ok(f"Datenschutz: kein Punkttext im Server-Log ({MARK})", MARK not in txt, [x for x in txt.splitlines() if MARK in x][:3])


def settings_wait():
    time.sleep(5.6)


def main():
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    for u, n in ((A, "Raum Aufraeumen A"), (BB, "Raum Aufraeumen B")):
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
    print(f"\nRAUMDISPLAY-AUFRAEUMEN {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
