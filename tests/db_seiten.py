"""Ticket 2686: Datenbank-Ansichten blaettern - Einstellung view.page_size ("Eintraege pro Seite").

a) Der Server haelt nur 10/25/50/100 (ganze Zahl) je Ansicht; alles andere faellt weg; ohne Angabe bleibt die Ansicht wie
   bisher (kein stilles Setzen); Schema-Antwort (/rows und Einzel-Abruf) und API v1 (get_database_schema) liefern den Wert.
b) /rows liefert weiter ALLE Zeilen (der Browser blaettert), Formeln mit prev()/next() sind ueber die ganze Zeilenmenge
   gerechnet (rowdep gesetzt); limit/offset (Apps, MCP) liefert dieselben Werte wie der Ausschnitt der Vollabfrage.
c) query_database bleibt unveraendert (die Einstellung ist dort KEIN Standard-limit).
Wegwerf-Konten pgs-*, raeumt auf. Umgebung wie tests/tabellenoptionen.py."""
import base64
import http.client
import json
import os
import sys
import time
import urllib.parse

from itsdangerous import TimestampSigner

import auth
from db import connect

B_ = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
LOG = os.path.join(os.environ.get("STATE_DIR", "/tmp"), "server.log")
A = "pgs-a"
res = []


def ok(n, c, detail=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, flush=True)
    if not c and detail is not None:
        print("     ", str(detail)[:1500], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5, "sec_at": int(time.time())}).encode())).decode()


def req(m, p, body=None, bearer=None):
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=60)
    h = {"Host": HOST, "Accept-Language": "de", "X-Saga": "1"}
    h.update({"Authorization": "Bearer " + bearer} if bearer else {"Cookie": "saga=" + ck(A)})
    data = None
    if body is not None:
        data, h["Content-Type"] = json.dumps(body).encode(), "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    b = r.read()
    try:
        return r.status, json.loads(b) if b[:1] in (b"[", b"{") else b
    except ValueError:
        return r.status, b


def errs():
    try:
        with open(LOG, encoding="utf-8", errors="replace") as f:
            return f.read().count("Traceback")
    except OSError:
        return 0


N = 25
PROPS = [{"id": "ht", "name": "HT", "type": "number"}, {"id": "d", "name": "Datum", "type": "date"},
         {"id": "v", "name": "Verbrauch", "type": "formula", "expr": 'prop("ht") - prev(prop("ht"), prop("d"))'},
         {"id": "n", "name": "Naechster", "type": "formula", "expr": 'next(prop("ht"), prop("d"))'}]


def run():
    s, d = req("POST", "/api/notes", {"kind": "database", "title": "Seiten"})
    db = d["id"]
    views = [{"id": "t10", "name": "T", "type": "table", "page_size": 10},
             {"id": "l25", "name": "L", "type": "list", "page_size": 25},
             {"id": "g50", "name": "G", "type": "gallery", "page_size": 50},
             {"id": "b100", "name": "B", "type": "board", "group_by": "x", "page_size": 100},
             {"id": "bad7", "name": "7", "type": "table", "page_size": 7},
             {"id": "badt", "name": "T", "type": "table", "page_size": "10"},
             {"id": "badb", "name": "B", "type": "table", "page_size": True},
             {"id": "bad0", "name": "0", "type": "table", "page_size": 0},
             {"id": "alt", "name": "Alt", "type": "table"}]
    s, d = req("PATCH", f"/api/notes/{db}", {"schema": {"props": PROPS, "views": views[:9]}})
    ok(f"Schema mit page_size gespeichert ({s})", s == 200, d)
    s, g = req("GET", f"/api/notes/{db}/rows")
    vs = {v["id"]: v for v in g["schema"]["views"]}
    ok("10/25/50/100 bleiben (Tabelle, Liste, Galerie)", [vs[i].get("page_size") for i in ("t10", "l25", "g50")] == [10, 25, 50], vs)
    ok("ungueltig faellt weg (7, Text, Bool, 0)", all("page_size" not in vs[i] for i in ("bad7", "badt", "badb", "bad0")), vs)
    ok("Ansicht ohne Angabe bleibt ohne (kein stilles Setzen)", "page_size" not in vs["alt"], vs["alt"])
    s, g1 = req("GET", f"/api/notes/{db}")
    ok("Einzel-Abruf liefert die Einstellung", {v["id"]: v.get("page_size") for v in g1["schema"]["views"]}.get("t10") == 10, g1["schema"]["views"])
    # alte Clients: Schema ohne page_size zurueckschicken -> Einstellung weg (wie jedes unbekannte Feld), kein Fehler
    sch = g["schema"]
    for v in sch["views"]:
        v.pop("page_size", None)
    s, d = req("PATCH", f"/api/notes/{db}", {"schema": sch})
    ok(f"Schema ohne page_size speichern geht ({s})", s == 200, d)
    sch["views"][0]["page_size"] = 10
    req("PATCH", f"/api/notes/{db}", {"schema": sch})

    # Zeilen: 25 Zaehlerstaende, bewusst nicht in Datumsreihenfolge angelegt
    vals = {}
    for i in range(N):
        day = (i * 7) % N + 1
        ht = day * 10 + (day * day) % 7
        s, d = req("POST", "/api/notes", {"title": f"Z{day:02d}", "parent_id": db, "props": {"ht": ht, "d": f"2026-01-{day:02d}"}})
        vals[d["id"]] = (day, ht)
    exp = {}
    order = sorted(vals, key=lambda i: vals[i][0])
    for k, i in enumerate(order):
        exp[i] = {"v": vals[i][1] - vals[order[k - 1]][1] if k else None, "n": vals[order[k + 1]][1] if k < N - 1 else None}
    s, full = req("GET", "/api/notes/%d/rows?tz=Europe/Berlin" % db)
    got = {r["id"]: {"v": r["props"].get("v"), "n": r["props"].get("n")} for r in full["rows"]}
    ok("/rows liefert alle 25 Zeilen trotz page_size", len(full["rows"]) == N, len(full["rows"]))
    ok("prev/next ueber die ganze Menge (jede Zeile, auch Seitengrenzen)", got == exp, [(i, got[i], exp[i]) for i in got if got[i] != exp[i]][:3])
    pr = {p["id"]: p.get("rowdep") for p in full["schema"]["props"]}
    ok("rowdep an den Formeln mit prev/next", pr["v"] is True and pr["n"] is True and not pr["ht"], pr)
    for off in (0, 10, 20):
        s, part = req("GET", "/api/notes/%d/rows?tz=Europe/Berlin&view=t10&limit=10&offset=%d" % (db, off))
        ids = [r["id"] for r in part["rows"]]
        same = all({"v": r["props"].get("v"), "n": r["props"].get("n")} == exp[r["id"]] for r in part["rows"])
        ok(f"limit/offset {off}: {len(ids)} Zeilen, Werte wie in der Vollabfrage", same and len(ids) == min(10, N - off) and part.get("matched") == N, part.get("matched"))
    # Zeile aendern: Nachbar der anderen Seite rechnet neu
    s, d = req("PATCH", f"/api/notes/{order[10]}", {"props": {"ht": 9999}})
    s, full2 = req("GET", "/api/notes/%d/rows" % db)
    g2 = {r["id"]: r["props"].get("v") for r in full2["rows"]}
    ok("Aenderung auf Seite 2 wirkt auf den Nachfolger (Seite 2) und die Folgezeile", g2[order[10]] == 9999 - vals[order[9]][1]
       and g2[order[11]] == vals[order[11]][1] - 9999, (g2[order[10]], g2[order[11]]))

    # API v1: Schema (Bearer-Token)
    s, d = req("POST", "/api/account/api-tokens", {"name": "pgs", "scopes": ["read:db"], "days": 1})
    tok = d.get("token") if isinstance(d, dict) else None
    print("     Token-Antwort:", s, str(d)[:200] if not tok else "ok")
    s, g3 = req("GET", f"/api/v1/databases/{db}", bearer=tok) if tok else (0, {})
    vv = {v["id"]: v for v in json.loads(json.dumps(g3)).get("views", (g3.get("schema") or {}).get("views", []))} if s == 200 else {}
    ok(f"API v1: Ansicht nennt page_size ({s})", vv.get("t10", {}).get("page_size") == 10 and "page_size" not in vv.get("alt", {}), g3)


def main():
    from saga.i18n import set_lang
    set_lang("de")
    cleanup()
    if not auth.get_user(A):
        auth.create_user(A, "Seiten-Pass-1234", A.upper())
    e0 = errs()
    try:
        run()
    finally:
        cleanup()
    n = errs() - e0
    ok(f"Serverfehler: {n}", n == 0)


def cleanup():
    from saga.userdata import delete_user_data
    if auth.get_user(A):
        delete_user_data(A)
    with connect() as c, c:
        c.execute("DELETE FROM note WHERE uid LIKE 'pgs-%'")
        c.execute("DELETE FROM users WHERE username LIKE 'pgs-%'")


if __name__ == "__main__":
    main()
    print(f"\nDB-SEITEN {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
