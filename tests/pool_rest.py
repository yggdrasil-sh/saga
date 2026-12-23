"""Keine zweite Datenbankverbindung auf den uebrigen Wegen (4345): wer eine Pool-Verbindung haelt und eine zweite holt,
laesst bei vollem Pool (12) alle 15 s aufeinander warten.

A) echter Server: 40 gleichzeitige Anfragen je Weg, jede von einem eigenen Konto (kalte Zwischenspeicher) - gemessen.
B) echter Server mit der Wache (SAGA_DB_WACHE=1, innen.sh setzt sie fuer diese Reihe): alle Routen einmal mit Anmeldung
   und vorhandenen Daten aufrufen - das Protokoll des Servers meldet keine zweite Verbindung.
C) im Prozess: voller Pool beim ersten eigenen Handle (er bleibt, auch wenn der Aufrufer nur liest);
   ein gescheitertes Laden der Titelbild-Galerie bleibt nicht liegen.

Braucht einen Server (HK_TEST_BASE, SESSION_SECRET) und Postgres. Konten pr-*, raeumt auf.
Aufruf (saga-test): umgebung.sh lauf server <slot> pool_rest.py"""
import base64
import contextlib
import http.client
import importlib
import json
import os
import re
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
N = int(os.environ.get("PR_GLEICH", "40"))
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:900], flush=True)


def req(m, p, u, body=None, timeout=60):
    ck = S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5}).encode())).decode()
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=timeout)
    try:
        c.request(m, p, body=json.dumps(body) if body is not None else None,
                  headers={"Host": HOST, "Cookie": "saga=" + ck, "X-Saga": "1", "Content-Type": "application/json"})
        r = c.getresponse()
        data = r.read()
    finally:
        c.close()
    try:
        return r.status, json.loads(data or "null")
    except ValueError:
        return r.status, data[:200]


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        users = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'pr-%'").fetchall()]
    for u in users:
        delete_user_data(u)
    with connect() as c, c:
        c.execute("DELETE FROM note WHERE uid LIKE 'pr-%'")
        c.execute("DELETE FROM users WHERE username LIKE 'pr-%'")


def konten(prefix, n):
    """n Konten ohne teure Passwort-Pruefsumme - angemeldet wird ueber die unterschriebene Sitzung."""
    names = [f"pr-{prefix}-{i}" for i in range(n)]
    auth.create_user(names[0], "pr-Passwort-4345!", names[0])
    with connect() as c, c:
        h = c.execute("SELECT password_hash FROM users WHERE username=?", (names[0],)).fetchone()[0]
        for u in names[1:]:
            c.execute("INSERT INTO users (username, display_name, password_hash, source, is_admin, created) "
                      "VALUES (?, ?, ?, 'local', 0, ?)", (u, u, h, time.time()))
    return names


def schub(name, aufrufe):
    """aufrufe: Liste von () -> Status; alle gleichzeitig."""
    los, out = threading.Barrier(len(aufrufe) + 1), []

    def einer(fn):
        los.wait()
        try:
            out.append(fn())
        except Exception as ex:  # noqa: BLE001
            out.append(type(ex).__name__)

    ts = [threading.Thread(target=einer, args=(f,)) for f in aufrufe]
    for th in ts:
        th.start()
    los.wait()
    t0 = time.time()
    for th in ts:
        th.join()
    dauer = time.time() - t0
    fehler = [s for s in out if s != 200]
    print(f"MESS {name}: {len(aufrufe)} gleichzeitig, {dauer:.2f} s, gescheitert {len(fehler)} {sorted(set(map(str, fehler)))}", flush=True)
    ok(f"{name}: kein Stau, keine Fehler", dauer < 8 and not fehler, (round(dauer, 2), fehler[:5]))


def last():
    """Teil A. Jeder Schub mit eigenen Konten, damit Sprache/Konto noch nicht zwischengespeichert sind."""
    u = konten("db", N)
    schub("Datenbank anlegen", [lambda u=u: req("POST", "/api/notes", u, {"kind": "database", "title": "d"})[0] for u in u])
    u = konten("cap", N)
    schub("Teilen-Ziel: als Seite (Eingang)", [lambda u=u: req("POST", "/api/capture", u, {"title": "c"})[0] for u in u])
    u, ziel = konten("sh", N), konten("shz", N)        # Empfaenger haben noch nie etwas aufgerufen
    seiten = [req("POST", "/api/notes", x, {"title": "s"})[1]["id"] for x in u]
    from saga.core import local_ref
    schub("Seite teilen (Mitteilung)", [lambda x=x, n=n, z=z: req("PUT", f"/api/notes/{n}/shares", x,
                                        {"type": "user", "target": local_ref(z), "role": "view"})[0] for x, n, z in zip(u, seiten, ziel)])
    u = konten("fs", N)
    schub("Erste Schritte anlegen", [lambda u=u: req("POST", "/api/first-steps", u, {"answer": "yes"})[0] for u in u])
    schub("Erste Schritte abrufen", [lambda u=u: req("GET", "/api/first-steps", u)[0] for u in u])
    u = konten("wi", N)
    widget = {"format": "blocks", "body": json.dumps({"blocks": [
        {"id": "w1", "type": "widget", "data": {"v": 1, "kind": "upcoming", "size": "m", "cfg": {}}}]})}
    seiten = [req("POST", "/api/notes", x, {"title": "w"})[1]["id"] for x in u]
    for x, n in zip(u, seiten):
        assert req("PATCH", f"/api/notes/{n}", x, widget)[0] == 200
    schub("Seite mit Widget 'Anstehendes'", [lambda x=x, n=n: req("GET", f"/api/notes/{n}/widgets", x)[0] for x, n in zip(u, seiten)])
    u = konten("ch", N)
    schub("Chat-Liste, erster eigener Handle", [lambda u=u: req("GET", "/api/chats", u)[0] for u in u])
    u = konten("st", N)
    schub("Eigener Status", [lambda u=u: req("PUT", "/api/account/status", u, {"state": "busy"})[0] for u in u])


def alle_routen():
    """Teil B."""
    app = importlib.import_module("app").app
    u, z = konten("rt", 2)
    from saga.core import local_ref
    nid = req("POST", "/api/notes", u, {"title": "rt"})[1]["id"]
    dbid = req("POST", "/api/notes", u, {"title": "rt-db", "kind": "database"})[1]["id"]
    zeile = req("POST", "/api/notes", u, {"title": "rt-zeile", "parent_id": dbid})[1]["id"]
    req("POST", "/api/notes", u, {"title": "rt-unter", "parent_id": nid})
    req("PUT", f"/api/notes/{nid}/shares", u, {"type": "user", "target": local_ref(z), "role": "edit"})
    req("POST", "/api/tasks", u, {"text": "rt"})
    req("POST", "/api/first-steps", u, {"answer": "yes"})
    werte = {"nid": nid, "note_id": nid, "id": nid, "pid": nid, "dbid": dbid, "db": dbid, "rid": zeile}

    def flach(routen):                                   # neuere FastAPI: eingebundene Router erst auf Nachfrage
        for r in routen:
            sub = getattr(r, "original_router", None)
            if sub is not None:
                yield from flach(sub.routes)
            else:
                yield r

    wege = []
    for r in flach(app.routes):
        for m in sorted(getattr(r, "methods", None) or ()):
            p = r.path
            if m in ("HEAD", "OPTIONS") or re.search(r"stream|events|/ws|logout|poll", p):
                continue
            p = re.sub(r"\{(\w+)(:\w+)?\}", lambda mm: str(werte.get(mm.group(1), 1)), p)
            wege.append((m, p))
    wege.sort(key=lambda w: w[0] == "DELETE")          # Loeschen zuletzt
    fehl, n = [], 0
    for m, p in wege:
        try:
            s = req(m, p, u, {} if m in ("POST", "PUT", "PATCH") else None, timeout=8)[0]
            n += 1
            if s >= 500 and s not in (502, 503):
                fehl.append((m, p, s))
        except Exception:  # noqa: BLE001 - offene Verbindungen (Long-Poll o. ae.)
            pass
    ok(f"Alle Routen aufgerufen ({n} von {len(wege)})", n > 300, (n, len(wege)))
    ok("... ohne Serverfehler", not fehl, fehl[:10])
    time.sleep(2)
    log = os.environ.get("SAGA_SERVER_LOG")
    ok("Wache im Server eingeschaltet", bool(log) and os.environ.get("SAGA_DB_WACHE") == "1", (log, os.environ.get("SAGA_DB_WACHE")))
    with open(log, encoding="utf-8", errors="replace") as f:
        funde = sorted({ln.strip() for ln in f if ln.startswith("DB-WACHE:")})
    ok("Server: nie eine zweite Verbindung (alle Schuebe und Routen)", not funde, "\n".join(funde[:8]))


@contextlib.contextmanager
def voller_pool(frei=1):
    halter = [db.connect() for _ in range(db.pool().max_size - frei)]
    for h in halter:
        h.__enter__()
    try:
        yield
    finally:
        for h in halter:
            h.__exit__(None, None, None)


def knapp(name, fn):
    """fn bei genau einem freien Platz: wer zwei braucht, haengt 15 s."""
    with voller_pool(frei=1):
        t0 = time.time()
        try:
            fn()
            fehler = ""
        except Exception as ex:  # noqa: BLE001
            fehler = f"{type(ex).__name__}: {ex}"
            traceback.print_exc()
        dauer = time.time() - t0
    print(f"MESS {name}: ein freier Platz, {dauer:.2f} s {fehler}", flush=True)
    ok(f"{name}: kommt mit einer Verbindung aus", dauer < 8 and not fehler, (round(dauer, 2), fehler))


def im_prozess():
    """Teil C."""
    from saga import bookorbit_pages, covers, federation, firststeps
    u = konten("hd", 1)[0]
    with voller_pool(frei=1):
        t0 = time.time()
        with connect() as c:                           # der letzte Platz; der Aufrufer liest nur (wie federation._proxy)
            h = federation.own_handle(c, u)
        dauer = time.time() - t0
    ok("Voller Pool, erster eigener Handle: ohne langes Warten", bool(h) and dauer < 5, (h, round(dauer, 2)))
    with connect() as c:
        r = c.execute("SELECT handle FROM fed_handle WHERE uid=?", (u,)).fetchone()
    ok("... und gespeichert, obwohl der Aufrufer nichts festschreibt", r and r[0] == h, (h, r and r[0]))

    viele, erhalten = konten("hs", 30), {}

    def lesend(x):
        try:
            with connect() as c:
                erhalten[x] = federation.own_handle(c, x)
                time.sleep(0.05)                       # haelt die Verbindung weiter, schreibt nichts fest
        except Exception as ex:  # noqa: BLE001
            erhalten[x] = type(ex).__name__
    t0 = time.time()
    faeden = [threading.Thread(target=lesend, args=(x,)) for x in viele]
    for f in faeden:
        f.start()
    for f in faeden:
        f.join()
    dauer = time.time() - t0
    with connect() as c:
        da = dict(tuple(x) for x in c.execute("SELECT uid, handle FROM fed_handle WHERE uid = ANY(?)", (viele,)).fetchall())
    falsch = [x for x in viele if da.get(x) != erhalten.get(x)]
    ok("30 erste Handles gleichzeitig, Aufrufer liest nur: alle bleiben", not falsch and dauer < 8, (len(falsch), round(dauer, 2)))

    a, b = konten("kn", 2)
    knapp("BookOrbit-Sammelseite anlegen (Sperre)", lambda: bookorbit_pages._home(a, "de"))
    knapp("Erste Schritte abhaken (Sperre)", lambda: firststeps.sync(b))
    with db.sperre("pr-aussen"), db.sperre("pr-innen"):
        pass
    with connect() as c, c:
        frei = c.execute("SELECT pg_try_advisory_xact_lock(hashtext('pr-aussen')), "
                         "pg_try_advisory_xact_lock(hashtext('pr-innen'))").fetchone()
    ok("Verschachtelte Sperren danach wieder frei", frei[0] and frei[1], tuple(frei))

    cid = covers.BUILTIN[0]["id"]
    with connect() as c, c:
        alt = c.execute("SELECT hidden FROM cover_gallery WHERE id=?", (cid,)).fetchone()
        c.execute("DELETE FROM cover_gallery WHERE id=?", (cid,))
        c.execute("INSERT INTO cover_gallery (id, builtin, hidden, deleted, title, artist, date, source, url, grp, pos, created) "
                  "VALUES (?, 1, 1, 0, '', '', '', '', '', '', NULL, ?)", (cid, time.time()))
    echt = covers.einstellungen_verbindung
    try:
        covers.invalidate()

        @contextlib.contextmanager
        def kaputt():
            raise RuntimeError("Datenbank kurz weg")
            yield

        covers.einstellungen_verbindung = kaputt
        covers._entries()
        covers.einstellungen_verbindung = echt
        ok("Galerie nach gescheitertem Laden: ausgeblendetes Bild bleibt ausgeblendet", covers._entries()[0][cid]["hidden"])
    finally:
        covers.einstellungen_verbindung = echt
        with connect() as c, c:
            c.execute("DELETE FROM cover_gallery WHERE id=?", (cid,))
            if alt:
                c.execute("INSERT INTO cover_gallery (id, builtin, hidden, deleted, created) VALUES (?, 1, ?, 0, ?)",
                          (cid, alt[0], time.time()))
        covers.invalidate()


def main():
    db.wait_ready()
    cleanup()
    try:
        for teil in (last, alle_routen, im_prozess):
            try:
                teil()
            except Exception as ex:  # noqa: BLE001
                ok(f"{teil.__name__} durchgelaufen", False, f"{type(ex).__name__}: {ex}")
    finally:                                            # auch bei Abbruch nichts liegen lassen
        cleanup()


if __name__ == "__main__":
    main()
    print(f"\n{sum(res)}/{len(res)} " + ("ALLES GRUEN" if all(res) else "FEHLER"))
    sys.exit(0 if all(res) else 1)
