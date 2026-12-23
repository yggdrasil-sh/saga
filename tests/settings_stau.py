"""Einstellungen nachladen, waehrend eine Datenbankverbindung gehalten wird (4323): auth.settings() holte dafuer eine zweite
Verbindung aus demselben Pool. Ab so vielen gleichzeitigen Pruefungen wie der Pool Plaetze hat, warteten alle 15 s
aufeinander (live._allowed -> Access.on() -> settings()). Direkt geprueft (100 Pruefungen, 20 Faeden, Pool 12), dazu:
genau einmal geladen, nie ein aelterer Stand als bisher, die Protokollzeile der Baum-Pruefung.

Braucht einen Server (HK_TEST_BASE, SESSION_SECRET) und Postgres. Konten st4-*, raeumt auf.
Aufruf (saga-test): umgebung.sh lauf server <slot> settings_stau.py"""
import asyncio
import base64
import contextlib
import http.client
import io
import json
import os
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

os.environ.setdefault("DB_POOL", "12")

from itsdangerous import TimestampSigner   # noqa: E402

import auth                                # noqa: E402
import db                                  # noqa: E402
from db import connect                     # noqa: E402

B = urllib.parse.urlparse(os.environ["HK_TEST_BASE"])
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
A, BEN = "st4-anna", "st4-ben"
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:600], flush=True)


def req(m, p, u, body=None):
    ck = S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5}).encode())).decode()
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    c.request(m, p, body=json.dumps(body) if body is not None else None,
              headers={"Host": HOST, "Cookie": "saga=" + ck, "X-Saga": "1", "Content-Type": "application/json"})
    r = c.getresponse()
    data = r.read()
    c.close()
    return r.status, json.loads(data or "null")


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        users = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'st4-%'").fetchall()]
    for u in users:
        delete_user_data(u)
    with connect() as c, c:
        c.execute("DELETE FROM note WHERE uid LIKE 'st4-%'")
        c.execute("DELETE FROM users WHERE username LIKE 'st4-%'")


def abgelaufen():
    auth.settings()                                  # Stand da, aber aelter als 5 s - wie im Betrieb
    auth._settings_cache["t"] = time.time() - 6


@contextlib.contextmanager
def laeufe():
    """Zaehlt, wie oft die Einstellungen aus der Datenbank geladen werden (je Laden einmal json.loads der Zeile 'share_marke')."""
    n, echt = [0], auth.json.loads

    def zaehl(v, *a, **k):
        if v == '"st4-marke"':
            n[0] += 1
        return echt(v, *a, **k)

    auth.json.loads = zaehl
    try:
        yield n
    finally:
        auth.json.loads = echt


def marke(wert):
    """Zeile der Einstellungen direkt schreiben (wie ein anderer Prozess): ohne den Zwischenspeicher zu leeren."""
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO setting (k, v) VALUES ('st4_marke', ?)", (json.dumps(wert),))


def main():
    from saga import live
    from saga.core import local_ref
    db.wait_ready()
    cleanup()
    for u in (A, BEN):
        auth.create_user(u, "st4-Passwort-4323!", u)
    st, d = req("POST", "/api/notes", BEN, {"title": "Stau"})
    nid = d["id"]
    st2, d2 = req("PUT", f"/api/notes/{nid}/shares", BEN, {"type": "user", "target": local_ref(A), "role": "view"})
    ok("Vorbereitung: Seite geteilt", st == 200 and st2 == 200, (st, st2, d2))
    marke("st4-marke")
    ok("Pool wie im Betrieb (12)", db.pool().max_size == 12, db.pool().max_size)

    # --- der gemeldete Fall ------------------------------------------------------------------------------------------
    def pruefen(_):
        try:
            return live._allowed(A, {nid}) == {nid}
        except Exception as ex:  # noqa: BLE001
            return type(ex).__name__

    echt_access = live.Access

    def gleichzeitig():
        """Erst halten alle 12 ihre Verbindung, DANN laufen die Einstellungen ab - der gemeldete Moment, jedes Mal."""
        schranke = threading.Barrier(12, action=lambda: auth._settings_cache.update(t=time.time() - 6), timeout=10)
        nr, lk = [0], threading.Lock()

        def access(c, uid):
            with lk:
                nr[0] += 1
                erste = nr[0] <= 12
            if erste:
                schranke.wait()
            return echt_access(c, uid)

        return access

    for schub in range(3):
        abgelaufen()
        auth._settings_cache["t"] = time.time()
        live.Access = gleichzeitig()
        try:
            with laeufe() as n, ThreadPoolExecutor(20) as ex:
                t0 = time.time()
                got = list(ex.map(pruefen, range(100)))
                dauer = time.time() - t0
        finally:
            live.Access = echt_access
        fehler = [g for g in got if g is not True]
        print(f"MESS Schub {schub}: {dauer * 1000:.0f} ms, {len(fehler)} gescheitert, {n[0]} mal geladen", flush=True)
        ok(f"Schub {schub}: 100 Pruefungen bei abgelaufenen Einstellungen ohne Stau und ohne Fehler",
           dauer < 5 and not fehler, (dauer, len(fehler), fehler[:3]))
        ok(f"Schub {schub}: genau einmal geladen", n[0] == 1, n)

    # --- Hauptpool ganz belegt ----------------------------------------------------------------------------------------
    abgelaufen()
    halter = [db.connect() for _ in range(12)]
    for h in halter:
        h.__enter__()
    try:
        out = []
        th = threading.Thread(target=lambda: out.append(auth.settings().get("st4_marke")), daemon=True)
        th.start()
        th.join(5)
        ok("Alle 12 Plaetze belegt: die Einstellungen laden trotzdem", out == ["st4-marke"], out)
    finally:
        for h in halter:
            h.__exit__(None, None, None)
    th.join(20)

    # --- nie ein aelterer Stand als bisher ----------------------------------------------------------------------------
    auth.settings(fresh=True)
    marke("neu")
    auth._settings_cache["t"] = time.time() - 4
    ok("Juenger als 5 s: der gespeicherte Stand", auth.settings().get("st4_marke") == "st4-marke")
    auth._settings_cache["t"] = time.time() - 5.1
    ok("Aelter als 5 s: frisch gelesen", auth.settings().get("st4_marke") == "neu")

    # Laedt ein anderer zwischen den beiden Lesezugriffen, darf kein alter Stand mit neuem Zeitstempel herauskommen
    echt_cache = auth._settings_cache

    class Dazwischen(dict):
        scharf = True

        def __getitem__(self, k):
            wert = dict.__getitem__(self, k)
            if self.scharf and k in ("t", "v"):
                self.scharf = False
                dict.update(self, v={"st4_marke": "vom anderen geladen"}, t=time.time())
            return wert

    auth._settings_cache = Dazwischen(t=time.time() - 3600, v={"st4_marke": "uralt"})
    try:
        got = auth.settings().get("st4_marke")
    finally:
        auth._settings_cache = echt_cache
    ok("Laden zwischen den Lesezugriffen: nie der uralte Stand", got != "uralt", got)

    # --- Wechsel der Datenbank: beide Pools schliessen ---------------------------------------------------------------
    auth.settings(fresh=True)
    with connect() as c:
        c.execute("SELECT 1")
    alt = (db._pool, db._neben)
    db.pools_schliessen()
    ok("pools_schliessen: beide zu und vergessen", all(p is not None and p.closed for p in alt)
       and db._pool is None and db._neben is None, alt)
    ok("... und der naechste Zugriff oeffnet sie neu", auth.settings(fresh=True).get("st4_marke") == "neu"
       and db._neben is not alt[1])

    # Speichern, waehrend gerade geladen wird: der alte Stand darf nicht als frisch liegen bleiben
    marke("vorher")
    auth._settings_cache["t"] = time.time() - 6
    echt, gelesen, weiter = auth._dec, threading.Event(), threading.Event()
    fortgesetzt = []

    def bremse(v):
        if threading.current_thread().name == "st4-lader":
            gelesen.set()
            fortgesetzt.append(weiter.wait(10))     # False = nach 10 s von selbst weiter: nicht ueberlappt
        return echt(v)

    auth._dec = bremse
    try:
        th = threading.Thread(target=auth.settings, name="st4-lader", daemon=True)
        th.start()
        ueberlappt = gelesen.wait(10)              # der Lader steht mitten im Laden ...
        auth.save_setting("st4_marke", "gespeichert")
        weiter.set()
        th.join(10)
    finally:
        weiter.set()
        auth._dec = echt
    ok("... dabei wirklich ueberlappt (Lader angehalten, erst nach dem Speichern weiter, danach beendet)",
       ueberlappt and fortgesetzt and all(fortgesetzt) and not th.is_alive(), (ueberlappt, fortgesetzt, th.is_alive()))
    jetzt = auth.settings().get("st4_marke")
    ok("Speichern waehrend eines Ladens: danach gilt der gespeicherte Stand", jetzt == "gespeichert", jetzt)

    # --- in db.gemeinsam() wie bisher auf der gemeinsamen Verbindung -------------------------------------------------
    try:
        with db.gemeinsam():
            marke("nur in der Transaktion")
            drin = auth.settings(fresh=True).get("st4_marke")
            raise RuntimeError("zurueck")
    except RuntimeError:
        pass
    ok("db.gemeinsam(): eigene Aenderung sichtbar, danach zurueckgerollt",
       drin == "nur in der Transaktion" and auth.settings(fresh=True).get("st4_marke") == "gespeichert", drin)

    # --- Baum-Pruefung: der Fehler steht im Protokoll, ohne Inhalte und gebremst -------------------------------------
    echt = live._allowed

    def kaputt(uid, nids):
        raise RuntimeError("geheimer Inhalt st4")

    live._allowed = kaputt
    log = io.StringIO()
    try:
        with contextlib.redirect_stdout(log):
            for _ in range(5):
                asyncio.run(live._tree_send_checked("st4-niemand", {"check": {nid}, "ids": set(), "full": False,
                                                                    "ops": {"updated"}, "skips": {None}, "own": set()}))
    finally:
        live._allowed = echt
    zeilen = [z for z in log.getvalue().splitlines() if z.strip()]
    ok("Gescheiterte Baum-Pruefung: eine Zeile fuer fuenf Fehler", len(zeilen) == 1 and "RuntimeError" in zeilen[0], zeilen)
    ok("... ohne Inhalte (kein Meldungstext, kein Konto, keine Seite)",
       bool(zeilen) and "geheim" not in zeilen[0] and "st4" not in zeilen[0], zeilen)



def aufraeumen():
    with connect() as c, c:
        c.execute("DELETE FROM setting WHERE k='st4_marke'")
    cleanup()


if __name__ == "__main__":
    try:
        main()
    finally:                                    # auch bei Abbruch: Konten und Marke nicht liegen lassen
        aufraeumen()
    print(f"\n{sum(res)}/{len(res)} " + ("ALLES GRUEN" if all(res) else "FEHLER"))
    sys.exit(0 if all(res) else 1)
