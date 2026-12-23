"""Keine zweite Datenbankverbindung auf den Speicherwegen (4326): notes._check_file_refs holte fuer Seiten mit Bild- oder
Datei-Bloecken eine zweite Verbindung aus demselben Pool, waehrend der Speichervorgang schon eine hielt. Bei so vielen
gleichzeitigen Speichervorgaengen wie der Pool Plaetze hat (12), warteten alle 15 s aufeinander.

A) echter Server: viele gleichzeitige Speichervorgaenge (dieselbe Seite, verschiedene Seiten) - nur gleichzeitig
   abgeschickt, sonst keine Nachhilfe.
B) im Prozess: die ueblichen Speicherwege holen nie eine zweite Verbindung (Wache am Pool).
C) Datei-Pruefung auf der Verbindung des Aufrufers: nicht lockerer als vorher.

Braucht einen Server (HK_TEST_BASE, SESSION_SECRET) und Postgres. Konten pz-*, raeumt auf.
Aufruf (saga-test): umgebung.sh lauf server <slot> pool_zweitverbindung.py"""
import base64
import contextlib
import http.client
import importlib
import json
import os
import sys
import threading
import time
import traceback
import urllib.parse

from itsdangerous import TimestampSigner

import auth
import db
from db import connect

B = urllib.parse.urlparse(os.environ["HK_TEST_BASE"])
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
BEN, ANNA = "pz-ben", "pz-anna"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + os.sep
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:600], flush=True)


def req(m, p, u, body=None, raw=None, ctype="application/json"):
    ck = S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5}).encode())).decode()
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=90)
    c.request(m, p, body=raw if raw is not None else (json.dumps(body) if body is not None else None),
              headers={"Host": HOST, "Cookie": "saga=" + ck, "X-Saga": "1", "Content-Type": ctype})
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        return r.status, json.loads(data or "null")
    except ValueError:
        return r.status, data[:200]


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        users = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'pz-%'").fetchall()]
    for u in users:
        delete_user_data(u)
    with connect() as c, c:
        c.execute("DELETE FROM note WHERE uid LIKE 'pz-%'")
        c.execute("DELETE FROM file WHERE uid LIKE 'pz-%'")
        c.execute("DELETE FROM users WHERE username LIKE 'pz-%'")


def hochladen(u):
    g = "pzGRENZE4326"
    raw = (f"--{g}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"p.png\"\r\nContent-Type: image/png\r\n\r\n").encode() \
        + PNG + f"\r\n--{g}--\r\n".encode()
    st, d = req("POST", "/api/files", u, raw=raw, ctype=f"multipart/form-data; boundary={g}")
    assert st == 200 and d.get("success"), (st, d)
    return d["file"]["url"]


def blocks(text, url):
    return [{"id": "abs1", "type": "paragraph", "data": {"text": text}},
            {"id": "bild1", "type": "image", "data": {"file": {"url": url}}}]


def speichern(u, nid, text, url):
    return req("PATCH", f"/api/notes/{nid}", u, {"format": "blocks", "body": json.dumps({"blocks": blocks(text, url)})})


def schub(u, seiten, url, marke):
    """Alle gleichzeitig abschicken -> (dauer s, Statuscodes ausser 200)."""
    los, out = threading.Barrier(len(seiten) + 1), []

    def einer(i, nid):
        los.wait()
        try:
            out.append(speichern(u, nid, f"{marke}-{i}", url)[0])
        except Exception as ex:  # noqa: BLE001
            out.append(type(ex).__name__)

    ts = [threading.Thread(target=einer, args=(i, n)) for i, n in enumerate(seiten)]
    for th in ts:
        th.start()
    los.wait()
    t0 = time.time()
    for th in ts:
        th.join()
    return time.time() - t0, [s for s in out if s != 200]


def echter_server(url):
    seiten = [req("POST", "/api/notes", BEN, {"title": f"pz {i}"})[1]["id"] for i in range(40)]
    for nid in seiten:
        assert speichern(BEN, nid, "start", url)[0] == 200
    for n in (12, 20, 40):
        for art, ziele in (("dieselbe Seite", [seiten[0]] * n), ("verschiedene Seiten", seiten[:n])):
            laeufe = []
            for w in range(int(os.environ.get("PZ_SCHUEBE", "3"))):
                time.sleep(0.3)
                laeufe.append(schub(BEN, ziele, url, f"{art}-{n}-{w}"))
            haengt = sum(1 for d, _ in laeufe if d >= 5)
            fehler = [f for _, fs in laeufe for f in fs]
            print(f"MESS {n} gleichzeitig, {art}: {[round(d, 2) for d, _ in laeufe]} s, haengende Schuebe {haengt}/{len(laeufe)}, "
                  f"gescheitert {len(fehler)}/{n * len(laeufe)} {sorted(set(map(str, fehler)))}", flush=True)
            ok(f"{n} gleichzeitige Speichervorgaenge, {art}: kein Stau, keine Fehler", not haengt and not fehler, (haengt, fehler[:5]))


@contextlib.contextmanager
def wache():
    """Jede Pool-Verbindung, die ein Faden holt, waehrend er schon eine haelt -> Aufrufweg in der Liste."""
    p, stand, funde = db.pool(), threading.local(), []
    get, put = p.getconn, p.putconn

    def getconn(*a, **k):
        c = get(*a, **k)
        n = getattr(stand, "n", 0)
        if n:
            weg = [f"{os.path.basename(f.filename)}:{f.name}:{f.lineno}" for f in traceback.extract_stack()[:-1]
                   if f.filename.startswith(ROOT) and os.path.basename(f.filename) not in ("db.py", os.path.basename(__file__))]
            funde.append(" > ".join(weg[-4:]) or "Test")
        stand.n = n + 1
        return c

    def putconn(c):
        stand.n -= 1
        put(c)

    p.getconn, p.putconn = getconn, putconn
    try:
        yield funde
    finally:
        p.getconn, p.putconn = get, put


def speicherwege(url):
    """Die ueblichen Speicherwege im Prozess (app: alle Zuhoerer wie im Server angemeldet)."""
    importlib.import_module("app")
    from saga import gallery, import_common, pages
    from saga.core import local_ref
    from saga.sharing import Access
    with wache() as funde:
        with connect(), connect():
            pass
    ok("Wache schlaegt bei einer zweiten Verbindung an", len(funde) == 1, funde)

    nid = req("POST", "/api/notes", BEN, {"title": "pz wege"})[1]["id"]
    assert req("PUT", f"/api/notes/{nid}/shares", BEN, {"type": "user", "target": local_ref(ANNA), "role": "edit"})[0] == 200

    def weg(name, fn):
        try:
            with wache() as funde:
                fn()
        except Exception as ex:  # noqa: BLE001
            ok(f"{name}: keine zweite Verbindung", False, f"{type(ex).__name__}: {ex}")
            return
        ok(f"{name}: keine zweite Verbindung", not funde, sorted(set(funde)))

    def speichert(uid, text):
        def fn():
            out = pages._note_update(uid, nid, {"format": "blocks", "body": json.dumps({"blocks": blocks(text, url)})})
            assert getattr(out, "status_code", 200) == 200, out.body
        return fn

    weg("Speichern durch den Eigentuemer", speichert(BEN, "eins"))
    weg("Speichern durch eine Person mit Bearbeiten", speichert(ANNA, "zwei"))

    def pruefung(trusted):
        def fn():
            with connect() as c, c:
                pages.body_checks(c, BEN, nid, BEN, "", "blocks", json.dumps({"blocks": blocks("drei", url)}),
                                  pages.CLIENT_CAPS, Access(c, BEN), trusted)
        return fn

    weg("Gleichzeitiges Bearbeiten: Pruefung je Aenderung (body_checks)", pruefung(False))
    weg("Gleichzeitiges Bearbeiten: Festschreiben (body_checks trusted)", pruefung(True))

    def einspielen():
        with connect() as c, c:
            import_common.clean_body(c, BEN, blocks("vier", url), import_common.Report(), "")

    weg("Import: Inhalt pruefen", einspielen)

    def vorlage():
        with connect() as c, c:
            gallery._body_json(c, BEN, nid, blocks("fuenf", url), {})

    weg("Galerie-Vorlage: Inhalt pruefen", vorlage)

    # Bild in einem synchronisierten Block, ueber eine KOPIE geaendert: die Pruefung laeuft beim Durchschreiben (synced.py)
    def seite(titel, bloecke):
        n = req("POST", "/api/notes", BEN, {"title": titel})[1]["id"]
        st, d = req("PATCH", f"/api/notes/{n}", BEN, {"format": "blocks", "body": json.dumps({"blocks": bloecke})})
        assert st == 200, (st, d)
        return n

    quelle = seite("pz quelle", [{"id": "s1", "type": "synced", "data": {"blocks": blocks("orig", url)}}])
    with connect() as c:
        sid = json.loads(c.execute("SELECT body FROM note WHERE id=?", (quelle,)).fetchone()[0])["blocks"][0]["data"]["sid"]
    kopie = seite("pz kopie", [{"id": "k1", "type": "synced", "data": {"sid": sid}}])

    gelesen = req("GET", f"/api/notes/{kopie}", BEN)[1]
    inhalt = json.loads(gelesen["body"])["blocks"]                 # Kopie mit Inhalt und src.rev des Originals
    inhalt[0]["data"]["blocks"] = blocks("ueber die Kopie", url)

    def durchschreiben():
        out = pages._note_update(BEN, kopie, {"format": "blocks", "body": json.dumps({"blocks": inhalt})})
        assert getattr(out, "status_code", 200) == 200, out.body

    weg("Bild ueber eine synchronisierte Kopie speichern", durchschreiben)
    with connect() as c:
        neu = c.execute("SELECT body FROM note WHERE id=?", (quelle,)).fetchone()[0]
    ok("... und wirklich ins Original durchgeschrieben", "ueber die Kopie" in neu, neu[:200])


def datei_regel(url):
    """Die Pruefung sieht jetzt auch die offene Transaktion des Aufrufers - lockerer darf sie dadurch nicht sein."""
    from saga.notes import _check_file_refs
    fid, neu = url.rsplit("/", 1)[1], "ab" * 12

    def erlaubt(c, uid, f):
        try:
            _check_file_refs(c, uid, blocks("x", "/files/" + f))
            return True
        except ValueError:
            return False

    with connect() as c:
        ok("Eigene Datei erlaubt, fremde nicht", erlaubt(c, BEN, fid) and not erlaubt(c, ANNA, fid))
        c.execute("INSERT INTO file (id, uid, name, mime, size, is_image, created) VALUES (?, ?, 'n.png', 'image/png', 1, 1, ?)",
                  (neu, BEN, time.time()))
        ok("Offen eingetragene EIGENE Datei zaehlt (wird mit demselben Speichern fest)", erlaubt(c, BEN, neu))
        ok("Offen eingetragene Datei eines anderen bleibt verboten", not erlaubt(c, ANNA, neu))
        c.rollback()
        ok("Nach dem Zuruecknehmen ist sie wieder unbekannt", not erlaubt(c, BEN, neu))
        c.execute("DELETE FROM file WHERE id=?", (fid,))
        ok("In derselben Transaktion geloeschte Datei ist sofort unbekannt", not erlaubt(c, BEN, fid))
        c.rollback()
    nid = req("POST", "/api/notes", ANNA, {"title": "pz fremd"})[1]["id"]
    st = speichern(ANNA, nid, "fremd", url)[0]
    ok("Server: Datei einer anderen Person wird beim Speichern abgelehnt", st == 400, st)


def main():
    db.wait_ready()
    cleanup()
    try:
        for u in (BEN, ANNA):
            auth.create_user(u, "pz-Passwort-4326!", u)
        url = hochladen(BEN)
        echter_server(url)
        speicherwege(url)
        try:
            datei_regel(url)
        except Exception as ex:  # noqa: BLE001
            ok("Datei-Regel geprueft", False, f"{type(ex).__name__}: {ex}")
    finally:                                    # auch bei Abbruch: nichts liegen lassen
        cleanup()


if __name__ == "__main__":
    main()
    print(f"\n{sum(res)}/{len(res)} " + ("ALLES GRUEN" if all(res) else "FEHLER"))
    sys.exit(0 if all(res) else 1)
