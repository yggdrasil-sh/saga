"""Ticket 2373: Formeln mit vorherigem/naechstem Eintrag - prev()/next() und cumsum() Ticket 2751 (saga/formula.py, saga/dbcalc.py).

1. Sprache und Rechenkern (fill_core, ohne Server): Zaehlerstand-Beispiel (Verbrauch = HT - prev(HT, Ablesedatum)),
   next, Reihenfolge der Tabelle ohne zweites Argument, Gleichstand stabil, Zeilen ohne Sortierwert, Methoden-
   schreibweise, Verschachtelung (prev(prev()), prev auf eine Formel mit prev), Sortier-Eigenschaft Formel/Titel/
   Auswahl/Haekchen, Fehler beim Uebersetzen (Text statt prop, Liste, Selbstbezug, Kreis ueber prev), rowdep im Schema,
   Formel verwendet eine spaetere Formel (Bugs-DB 2748), 5000 Zeilen in unter 2 s.
2. HTTP gegen den Server: /rows (auch Blaettern und Filter: Nachbar ausserhalb der Seite bzw. des Filters zaehlt),
   Einzelzeile, PATCH-Antwort calc, formula/check (Namen <-> IDs, Vorschau, Fehler), Vorlage und Archiv zaehlen nicht,
   Rechte (nur eine Zeile geteilt -> Nachbar unsichtbar -> leer; API-Token mit roots = eine Zeile -> leer), Export,
   Veroeffentlichen (Tabelle und Zeilen-Seite).
Wegwerf-Konten nb-*, raeumt auf. Umgebung wie tests/formeln.py (HK_TEST_BASE, BASE_URL, SESSION_SECRET)."""
import base64, http.client, json, os, re, sys, time, urllib.parse
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from itsdangerous import TimestampSigner
import auth
from db import connect
from saga import dbcalc, formula as fx

B_ = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
A, BU = "nb-anna", "nb-bert"
NOW = datetime(2026, 11, 29, 9, 30, tzinfo=timezone.utc)
BER = ZoneInfo("Europe/Berlin")
res = []


def ok(n, c, detail=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, flush=True)
    if not c and detail is not None:
        print("     ", str(detail)[:1500], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5,
                                                  "sec_at": int(time.time())}).encode())).decode()   # sec_at: API-Token anlegen


def req(m, p, u=None, body=None):
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=60)
    h = {"Host": HOST, "Accept-Language": "de", "X-Saga": "1"}
    if u:
        h["Cookie"] = "saga=" + ck(u)
    raw = None
    if body is not None:
        h["Content-Type"] = "application/json"
        raw = json.dumps(body)
    c.request(m, p, body=raw, headers=h)
    r = c.getresponse()
    data = r.read()
    try:
        return r.status, json.loads(data)
    except ValueError:
        return r.status, data.decode("utf-8", "replace")


def qs(**kw):
    return "?" + urllib.parse.urlencode({k: (json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v) for k, v in kw.items()})


# =====================================================================================================
# 1. Sprache und Rechenkern
# =====================================================================================================
BASE = [{"id": "ht", "name": "HT", "type": "number"}, {"id": "d", "name": "Ablesedatum", "type": "date"}]


def run(fxs, rows, extra=()):
    s = {"props": BASE + list(extra) + [dict(p, type="formula") for p in fxs]}
    fx.annotate(s["props"])
    dbcalc.fill_core(s, rows, tz=BER, now=NOW)
    return {r["id"]: r for r in rows}, s


def zaehler():
    # Zeilen absichtlich nicht nach Datum angelegt; Zeile 5 ohne Ablesedatum
    return [{"id": 1, "title": "Maerz", "props": {"ht": 300, "d": "2026-03-01"}},
            {"id": 2, "title": "Januar", "props": {"ht": 100, "d": "2026-01-01"}},
            {"id": 5, "title": "ohne Datum", "props": {"ht": 50}},
            {"id": 4, "title": "Februar", "props": {"ht": 180.5, "d": "2026-02-01"}}]


def err(sch, expr, pid="f"):
    try:
        fx.check(sch, pid, expr, names=True)
    except fx.FxSyntax as e:
        return e
    return None


def core():
    by, s = run([{"id": "v", "name": "Verbrauch", "expr": 'prop("ht") - prev(prop("ht"), prop("d"))'},
                 {"id": "n", "name": "Naechster", "expr": 'next(prop("ht"), prop("d")) - prop("ht")'}], zaehler())
    vals = {i: by[i]["props"].get("v") for i in by}
    ok("Verbrauch = HT - prev(HT, Ablesedatum): sortiert nach Datum, nicht nach Anlage", vals == {1: 119.5, 2: None, 4: 80.5, 5: None}, vals)
    ok("Erste Zeile (kein Vorgaenger): leer, kein Fehler", "v" not in by[2]["props"] and "fx_err" not in by[2], by[2])
    ok("Zeile ohne Sortierwert: selbst leer und zaehlt nicht als Nachbar", "v" not in by[5]["props"] and by[1]["props"]["v"] == 119.5, by[5])
    nv = {i: by[i]["props"].get("n") for i in by}
    ok("next(): naechster Eintrag, letzte Zeile leer", nv == {1: None, 2: 80.5, 4: 119.5, 5: None}, nv)
    ok("Ergebnistyp von prev = Typ des Ausdrucks (Zahl)", next(p for p in s["props"] if p["id"] == "v")["rtype"] == "number")

    by, _ = run([{"id": "v", "name": "V", "expr": 'prop("ht") - prev(prop("ht"))'}, {"id": "t", "name": "T", "expr": 'next(prop("title"))'},
                 {"id": "i", "name": "I", "expr": 'prev(id())'}], zaehler())
    ok("Ohne zweites Argument: Reihenfolge der Tabelle ohne Sortierung (= Reihenfolge der Zeilen)",
       [by[i]["props"].get("v") for i in (1, 2, 5, 4)] == [None, -200, -50, 130.5] and by[5]["props"].get("t") == "Februar"
       and "t" not in by[4]["props"], [by[i]["props"] for i in (1, 2, 5, 4)])
    ok("Ausdruck rechnet im Nachbarn: prev(id()) = ID des Vorgaengers", by[2]["props"].get("i") == "1" and "i" not in by[1]["props"], by[2])

    rows = [{"id": 10, "title": "b", "props": {"ht": 1, "d": "2026-05-01"}}, {"id": 11, "title": "a", "props": {"ht": 2, "d": "2026-05-01"}},
            {"id": 12, "title": "c", "props": {"ht": 3, "d": "2026-04-01"}}]
    by, _ = run([{"id": "p", "name": "P", "expr": 'prev(prop("ht"), prop("d"))'}], rows)
    ok("Gleichstand im Sortierwert: Reihenfolge der Tabelle entscheidet (stabil)",
       [by[i]["props"].get("p") for i in (12, 10, 11)] == [None, 3, 1], [by[i]["props"] for i in (12, 10, 11)])

    by, _ = run([{"id": "a", "name": "A", "expr": 'prev(prop("ht"), prop("d"))'}, {"id": "b", "name": "B", "expr": 'prop("ht").prev(prop("d"))'},
                 {"id": "c", "name": "C", "expr": 'prev(prev(prop("ht"), prop("d")), prop("d"))'},
                 {"id": "v", "name": "Verbrauch", "expr": 'prop("ht") - prev(prop("ht"), prop("d"))'},
                 {"id": "dv", "name": "Mehr als vorher", "expr": 'prop("v") - prev(prop("v"), prop("d"))'}], zaehler())
    ok("Methodenschreibweise x.prev(prop(…)) = prev(x, prop(…))", all(by[i]["props"].get("a") == by[i]["props"].get("b") for i in by)
       and by[1]["props"].get("b") == 180.5, [by[i]["props"] for i in by])
    ok("Verschachtelt: prev(prev(…)) = vorvorheriger Eintrag", by[1]["props"].get("c") == 100 and "c" not in by[4]["props"], by[1]["props"])
    ok("prev auf eine Formel mit prev (Verbrauch gegen Vormonat)", by[1]["props"].get("dv") == 39 and "dv" not in by[4]["props"], by[1]["props"])

    # Sortier-Eigenschaft: Formel (Datum), Titel (Text wie die Tabelle: ohne Gross/Klein), Auswahl (Optionsreihenfolge), Haekchen
    extra = [{"id": "s", "name": "Stufe", "type": "select", "options": [{"id": "o3", "name": "hoch"}, {"id": "o1", "name": "niedrig"}]},
             {"id": "k", "name": "Ok", "type": "checkbox"}]
    rows = [{"id": 1, "title": "beta", "props": {"ht": 1, "d": "2026-01-03", "s": "o1", "k": True}},
            {"id": 2, "title": "Alpha", "props": {"ht": 2, "d": "2026-01-01", "s": "o3"}},
            {"id": 3, "title": "gamma", "props": {"ht": 3, "d": "2026-01-02"}}]
    by, _ = run([{"id": "fd", "name": "Tag danach", "expr": 'dateAdd(prop("d"), 1, "days")'},
                 {"id": "pf", "name": "nach Formel", "expr": 'prev(prop("ht"), prop("fd"))'},
                 {"id": "pt", "name": "nach Titel", "expr": 'prev(prop("ht"), prop("title"))'},
                 {"id": "ps", "name": "nach Stufe", "expr": 'prev(prop("ht"), prop("s"))'},
                 {"id": "pk", "name": "nach Ok", "expr": 'next(prop("ht"), prop("k"))'}], rows, extra)
    got = {k: [by[i]["props"].get(k) for i in (1, 2, 3)] for k in ("pf", "pt", "ps", "pk")}
    ok("Sortieren nach Formel, Titel, Auswahl, Haekchen wie die Tabelle",
       got == {"pf": [3, None, 2], "pt": [2, None, 1], "ps": [2, None, None], "pk": [None, 3, 1]}, got)

    sch = {"props": BASE + [{"id": "m", "name": "Mehrfach", "type": "multi_select"},
                            {"id": "v", "name": "Verbrauch", "type": "formula", "expr": 'prop("ht") - prev(prop("ht"), prop("d"))'},
                            {"id": "w", "name": "W", "type": "formula", "expr": "1"}]}
    e = err(sch, 'prev(prop("HT"), "Ablesedatum")')
    ok("Zweites Argument als Text -> Fehler 'arg' mit Position (Hinweis auf prop)", e is not None and e.code == "arg" and e.pos == 17 and "prop" in e.msg, e and (e.code, e.pos, e.msg))
    e = err(sch, 'prev(prop("HT"), prop("Mehrfach"))')
    ok("Sortieren nach einer Liste -> Typfehler", e is not None and e.code == "type", e and e.msg)
    e = err(sch, 'prev(prop("HT"), prop("Gibtsnicht"))')
    ok("Unbekannte Sortier-Eigenschaft -> 'ref'", e is not None and e.code == "ref", e and e.msg)
    e = err(sch, 'prev(prop("HT"), prop("d"), 1)')
    ok("Drei Argumente -> Fehler", e is not None, e)
    e = err(sch, 'prop("HT") + prev(prop("Verbrauch"), prop("Ablesedatum"))', pid="v")
    ok("Selbstbezug ueber prev (laufende Summe) -> 'cycle'", e is not None and e.code == "cycle", e and e.msg)
    cyc = {"props": BASE + [{"id": "a", "name": "A", "type": "formula", "expr": 'prev(prop("b"))'},
                            {"id": "b", "name": "B", "type": "formula", "expr": 'next(prop("a"))'}]}
    rows = [{"id": 1, "title": "", "props": {}}, {"id": 2, "title": "", "props": {}}]
    dbcalc.fill_core(cyc, rows, tz=BER, now=NOW)
    ok("Kreis ueber prev/next zweier Formeln -> beide 'cycle'", rows[0].get("fx_err") == {"a": "cycle", "b": "cycle"}, rows[0])
    e = err(sch, 'prop("HT") - prev(prop("HT"), prop("Ablesedatum"))', pid="neu")
    ok("Gueltige Formel uebersetzt (Namen -> IDs)", e is None)
    cm, ids = fx.check(sch, "neu", 'prop("HT") - prev(prop("HT"), prop("Ablesedatum"))', names=True)
    ok("IDs auch im zweiten Argument; Anzeige wieder mit Namen",
       ids == 'prop("ht") - prev(prop("ht"), prop("d"))' and fx.to_names(sch, ids) == 'prop("HT") - prev(prop("HT"), prop("Ablesedatum"))', ids)

    props = BASE + [{"id": "v", "name": "V", "type": "formula", "expr": 'prop("ht") - prev(prop("ht"))'},
                    {"id": "g", "name": "G", "type": "formula", "expr": 'prop("v") * 2'},
                    {"id": "h", "name": "H", "type": "formula", "expr": 'prop("ht") * 2'}]
    fx.annotate(props)
    rd = {p["id"]: p.get("rowdep") for p in props}
    ok("rowdep: direkt (prev) und ueber andere Formeln, sonst nicht gesetzt", rd == {"ht": None, "d": None, "v": True, "g": True, "h": None}, rd)
    ok("uses_rows nur mit prev/next", dbcalc.uses_rows({"props": props}) and not dbcalc.uses_rows({"props": props[:2] + props[4:]}))

    # Bugs-DB 2748: Formel verwendet eine im Schema weiter hinten stehende Formel
    s = {"props": [{"id": "a", "name": "A", "type": "formula", "expr": 'prop("b") + 1'}, {"id": "b", "name": "B", "type": "formula", "expr": "5"}]}
    fx.annotate(s["props"])
    rows = [{"id": 1, "title": "", "props": {}}]
    dbcalc.fill_core(s, rows, tz=BER, now=NOW)
    ok("Formel verwendet eine spaetere Formel: rechnet (Abhaengigkeits-Reihenfolge)", rows[0]["props"] == {"a": 6, "b": 5}, rows[0])

    # Ticket 2751: cumsum(wert, prop(Sortierung)) - laufende Summe
    by, cs = run([{"id": "c", "name": "Summe", "expr": 'cumsum(prop("ht"), prop("d"))'},
                  {"id": "m", "name": "Methode", "expr": 'prop("ht").cumsum(prop("d"))'},
                  {"id": "t", "name": "Tabelle", "expr": 'cumsum(prop("ht"))'},
                  {"id": "w", "name": "Verbrauch", "expr": 'prop("ht") - prev(prop("ht"), prop("d"))'},
                  {"id": "cw", "name": "Summe Verbrauch", "expr": 'cumsum(prop("w"), prop("d"))'}], zaehler())
    cv = {i: by[i]["props"].get("c") for i in by}
    ok("cumsum: sortiert nach Datum (nicht nach Anlage), bis einschliesslich der Zeile", cv == {1: 580.5, 2: 100, 4: 280.5, 5: None}, cv)
    ok("cumsum: Zeile ohne Sortierwert leer, zaehlt nicht mit, kein Fehler", "c" not in by[5]["props"] and "fx_err" not in by[5], by[5])
    ok("cumsum: Methodenschreibweise = Funktion", all(by[i]["props"].get("m") == by[i]["props"].get("c") for i in by), [by[i]["props"] for i in by])
    ok("cumsum ohne zweites Argument: Reihenfolge der Tabelle (300, 400, 450, 630.5)",
       [by[i]["props"].get("t") for i in (1, 2, 5, 4)] == [300, 400, 450, 630.5], [by[i]["props"].get("t") for i in (1, 2, 5, 4)])
    ok("cumsum auf Formel mit prev: erste Zeile leer, dann Summe der Verbrauchswerte",
       by[1]["props"].get("cw") == 119.5 + 80.5 and by[4]["props"].get("cw") == 80.5 and "cw" not in by[2]["props"], [by[i]["props"] for i in by])
    ok("cumsum: Ergebnistyp Zahl, rowdep gesetzt", next(p for p in cs["props"] if p["id"] == "c")["rtype"] == "number"
       and next(p for p in cs["props"] if p["id"] == "c").get("rowdep") is True)
    rows = [{"id": 10, "title": "b", "props": {"ht": 1, "d": "2026-05-01"}}, {"id": 11, "title": "a", "props": {"ht": 2, "d": "2026-05-01"}},
            {"id": 12, "title": "c", "props": {"ht": 3, "d": "2026-04-01"}}]
    by, _ = run([{"id": "c", "name": "C", "expr": 'cumsum(prop("ht"), prop("d"))'}], rows)
    ok("cumsum: Gleichstand stabil (Reihenfolge der Tabelle)", [by[i]["props"].get("c") for i in (12, 10, 11)] == [3, 4, 6], [by[i]["props"] for i in (12, 10, 11)])
    # leere / Nicht-Zahl-Werte wie Rollup Summe: uebersprungen, Zahl als Text zaehlt, bis zur ersten Zahl leer
    rows = [{"id": 1, "title": "x", "props": {"d": "2026-01-01"}}, {"id": 2, "title": "5", "props": {"ht": 2, "d": "2026-01-02"}},
            {"id": 3, "title": "abc", "props": {"d": "2026-01-03"}}, {"id": 4, "title": "", "props": {"ht": 4, "d": "2026-01-04"}}]
    by, _ = run([{"id": "c", "name": "C", "expr": 'cumsum(prop("ht"), prop("d"))'}, {"id": "e", "name": "E", "expr": 'cumsum(prop("title"), prop("d"))'}], rows)
    ok("cumsum: leere Werte uebersprungen, vor der ersten Zahl leer", [by[i]["props"].get("c") for i in (1, 2, 3, 4)] == [None, 2, 2, 6], [by[i]["props"] for i in by])
    ok("cumsum: Text, der eine Zahl ist, zaehlt; sonstiger Text nicht (wie Rollup Summe)", [by[i]["props"].get("e") for i in (1, 2, 3, 4)] == [None, 5, 5, 5],
       [by[i]["props"] for i in by])
    by, _ = run([{"id": "q", "name": "Q", "expr": '10 / prop("ht")'}, {"id": "c", "name": "C", "expr": 'cumsum(10 / prop("ht"), prop("d"))'},
                 {"id": "e", "name": "E", "expr": 'cumsum(prop("q"), prop("d"))'}],
                [{"id": 1, "title": "", "props": {"ht": 2, "d": "2026-01-01"}}, {"id": 2, "title": "", "props": {"ht": 0, "d": "2026-01-02"}},
                 {"id": 3, "title": "", "props": {"ht": 5, "d": "2026-01-03"}}])
    ok("cumsum: Fehler in einer Zeile setzt sich auf die folgenden fort, davor nicht",
       by[1]["props"].get("c") == 5 and by[2].get("fx_err", {}).get("c") == "num" and by[3].get("fx_err", {}).get("c") == "num", [by[i] for i in by])
    ok("cumsum auf eine Formel-Spalte mit Fehler: Fehlerzeile zaehlt wie leer (Rollup-Verhalten)", [by[i]["props"].get("e") for i in (1, 2, 3)] == [5, 5, 7], [by[i]["props"] for i in by])
    e = err(sch, 'cumsum(prop("HT"), "Ablesedatum")')
    ok("cumsum: Text als Sortierung -> Fehler 'arg'", e is not None and e.code == "arg", e)
    e = err(sch, 'prop("HT") + cumsum(prop("Verbrauch"), prop("Ablesedatum"))', pid="v")
    ok("cumsum: Selbstbezug -> 'cycle'", e is not None and e.code == "cycle", e and e.msg)
    e = err(sch, 'cumsum()')
    ok("cumsum ohne Argument -> Fehler", e is not None, e)
    n = 20000
    rows = [{"id": i, "title": "", "props": {"ht": 1, "d": datetime.fromtimestamp(1.6e9 + (n - i) * 86400, timezone.utc).strftime("%Y-%m-%d")}}
            for i in range(n)]
    t0 = time.monotonic()
    by, _ = run([{"id": "c", "name": "C", "expr": 'cumsum(prop("ht"), prop("d"))'}, {"id": "c2", "name": "C2", "expr": 'cumsum(prop("ht") * 2, prop("d"))'}], rows)
    dt = time.monotonic() - t0
    ok(f"20000 Zeilen mit cumsum in {dt:.2f} s (< 4 s, kein n^2)", by[n - 1]["props"].get("c") == 1 and by[0]["props"].get("c") == n and by[0]["props"].get("c2") == 2 * n and dt < 4.0, dt)
    # Pruefung 2751: Zeitbudget gilt auch beim Aufbau der Summen-Reihe (die erste Zeile rechnet die ganze Reihe)
    n = 50000
    s = {"props": BASE + [{"id": "c", "name": "C", "type": "formula",
                           "expr": "cumsum(" + " + ".join(['length(lower(prop("title")))'] * 60) + ', prop("d"))'}]}
    fx.annotate(s["props"])
    rows = [{"id": i, "title": "abcdefghij" * 5, "props": {"d": "2026-01-%02d" % (1 + i % 28)}} for i in range(n)]
    t0 = time.monotonic()
    dbcalc.fill_core(s, rows, tz=BER, now=NOW, deadline=time.monotonic() + 0.3)
    dt = time.monotonic() - t0
    codes = {(r.get("fx_err") or {}).get("c") for r in rows}
    ok(f"cumsum: Zeitbudget auch innerhalb der Summen-Reihe ({dt:.2f} s, Fehler 'time')", dt < 1.5 and codes <= {None, "time"} and "time" in codes,
       (dt, codes))

    # Leistung: 5000 Zeilen, Sortierung nach Datum (umgekehrt angelegt), zwei Formeln mit prev
    n = 5000
    rows = [{"id": i, "title": "", "props": {"ht": (n - i) * 10,
                                             "d": datetime.fromtimestamp(1.6e9 + (n - i) * 86400, timezone.utc).strftime("%Y-%m-%d")}}
            for i in range(n)]
    t0 = time.monotonic()
    by, _ = run([{"id": "v", "name": "V", "expr": 'prop("ht") - prev(prop("ht"), prop("d"))'},
                 {"id": "w", "name": "W", "expr": 'prop("v") + next(prop("v"), prop("d"))'}], rows)
    dt = time.monotonic() - t0
    good = all(by[i]["props"].get("v") == 10 for i in range(n - 1)) and "v" not in by[n - 1]["props"] and by[5]["props"].get("w") == 20
    ok(f"5000 Zeilen mit prev/next in {dt:.2f} s (< 2 s, je Sortierung einmal sortiert)", good and dt < 2.0, (dt, by[0]["props"], by[n - 1]["props"]))


# =====================================================================================================
# 2. HTTP
# =====================================================================================================
def mkdb(u, title, props):
    s, d = req("POST", "/api/notes", u, {"title": title, "kind": "database"})
    nid = d["id"]
    s, d = req("PATCH", f"/api/notes/{nid}", u, {"schema": {"props": props}})
    return nid, s, d


def row(u, db, title, props=None):
    return req("POST", "/api/notes", u, {"title": title, "parent_id": db, "props": props or {}})[1]["id"]


def vmap(d, pid="v"):
    return {r["id"]: r["props"].get(pid) for r in d["rows"]}


def http_part():
    props = BASE + [{"id": "v", "name": "Verbrauch", "type": "formula", "expr": 'prop("ht") - prev(prop("ht"), prop("d"))'}]
    db, s, d = mkdb(A, "Stromzaehler", props)
    ok(f"Schema mit prev gespeichert ({s})", s == 200, d)
    r_mar = row(A, db, "Maerz", {"ht": 300, "d": "2026-03-01"})
    r_jan = row(A, db, "Januar", {"ht": 100, "d": "2026-01-01"})
    r_feb = row(A, db, "Februar", {"ht": 180, "d": "2026-02-01"})
    r_apr = row(A, db, "April", {"ht": 390, "d": "2026-04-01"})
    s, d = req("GET", f"/api/notes/{db}/rows?tz=Europe/Berlin", A)
    p = next(x for x in d["schema"]["props"] if x["id"] == "v")
    ok("Schema: rtype number, rowdep true (vom Server)", p.get("rtype") == "number" and p.get("rowdep") is True, p)
    full = vmap(d)
    ok("/rows: Verbrauch je Monat", full == {r_mar: 120, r_jan: None, r_feb: 80, r_apr: 90}, full)
    s, d = req("GET", f"/api/notes/{db}/rows?limit=1&offset=2", A)
    ok("/rows blaettern: Nachbar ausserhalb der Seite zaehlt", s == 200 and vmap(d) == {r_feb: 80}, d)
    s, d = req("GET", f"/api/notes/{db}/rows" + qs(filters=[{"pid": "d", "op": "after", "value": "2026-02-15"}]), A)
    ok("/rows mit Filter: prev sieht die ganze Datenbank, nicht nur den Filter", s == 200 and vmap(d) == {r_mar: 120, r_apr: 90}, d)
    s, d = req("GET", f"/api/notes/{db}/rows" + qs(filters=[{"pid": "v", "op": "gt", "value": "85"}]), A)
    ok("/rows Filter auf die prev-Formel selbst", s == 200 and sorted(vmap(d)) == sorted([r_mar, r_apr]), d)
    s, d = req("GET", f"/api/notes/{r_feb}", A)
    ok(f"Einzelzeile: Wert mit den Nachbarn ({s})", s == 200 and d["props"].get("v") == 80, d.get("props"))
    s, d = req("PATCH", f"/api/notes/{r_jan}", A, {"props": {"ht": 150}})
    ok("PATCH-Antwort calc (eigene Zeile, erste: leer)", s == 200 and d.get("calc", {}).get("v") is None and d.get("fx_err") == {}, d)
    s, d = req("GET", f"/api/notes/{db}/rows", A)
    ok("Nach Aenderung: Nachbar-Zeile neu gerechnet", vmap(d)[r_feb] == 30, vmap(d))
    s, d = req("PATCH", f"/api/notes/{r_feb}", A, {"props": {"d": "2026-05-01"}})
    ok("PATCH Sortierwert: Zeile wandert, calc mit neuem Vorgaenger (April)", s == 200 and d.get("calc", {}).get("v") == -210, d)
    req("PATCH", f"/api/notes/{r_feb}", A, {"props": {"d": "2026-02-01"}})
    # Pruef-Endpunkt
    s, d = req("POST", f"/api/notes/{db}/formula/check", A, {"expr": 'prop("HT") - prev(prop("HT"), prop("Ablesedatum"))', "pid": "neu"})
    pv = {x["id"]: x["value"] for x in d.get("preview", [])}
    ok(f"formula/check: Namen -> IDs, Vorschau mit Nachbarn ({s})", s == 200 and d["ok"] and d["expr"] == 'prop("ht") - prev(prop("ht"), prop("d"))'
       and pv.get(r_mar) == 120 and pv.get(r_feb) == 30, d)
    s, d = req("POST", f"/api/notes/{db}/formula/check", A, {"expr": 'prev(prop("HT"), "Ablesedatum")', "pid": "neu"})
    ok("formula/check: Text als Sortierung -> Fehler 'arg' mit Position", s == 200 and d["ok"] is False and d["error"]["code"] == "arg"
       and d["error"]["pos"] == 17, d)
    s, d = req("POST", f"/api/notes/{db}/formula/check", A, {"expr": 'prop("HT") - prev(prop("Verbrauch"))', "pid": "v"})
    ok("formula/check: Selbstbezug ueber prev -> 'cycle'", s == 200 and d["ok"] is False and d["error"]["code"] == "cycle", d)
    # Vorlage und Archiv zaehlen nicht
    tpl = row(A, db, "Vorlage", {"ht": 1000, "d": "2026-03-15"})
    req("PATCH", f"/api/notes/{tpl}", A, {"template": True})
    arc = row(A, db, "Archiv", {"ht": 2000, "d": "2026-03-20"})
    with connect() as c, c:
        c.execute("UPDATE note SET archived=? WHERE id=?", (time.time(), arc))
    s, d = req("GET", f"/api/notes/{db}/rows", A)
    m = vmap(d)
    ok("Vorlage und archivierte Zeile sind keine Nachbarn", m.get(r_apr) == 90 and m.get(r_mar) == 120, m)
    s, d = req("GET", f"/api/notes/{arc}", A)
    ok("Archivierte Zeile selbst: ohne Nachbarn leer", s == 200 and "v" not in d.get("props", {}), d.get("props"))
    arc2 = row(A, db, "Archiv 2", {"ht": 2500, "d": "2026-03-25"})
    with connect() as c, c:
        c.execute("UPDATE note SET archived=? WHERE id=?", (time.time(), arc2))
    s, d = req("GET", f"/api/notes/{db}/rows", A)
    m = vmap(d)
    ok("Zwei archivierte Zeilen in /rows: auch untereinander keine Nachbarn", arc in m and arc2 in m and m[arc] is None
       and m[arc2] is None and m.get(r_apr) == 90, m)
    with connect() as c, c:                     # danach wieder heraus (Export/Teilen unten wie bisher)
        c.execute("UPDATE note SET deleted_at=? WHERE id=?", (time.time(), arc2))
    # Export
    s, md = req("GET", f"/api/notes/{db}/export", A)
    ok("Export (Markdown) mit Verbrauch", isinstance(md, str) and "120" in md and "30" in md, str(md)[:400])
    return db, r_jan, r_feb, r_mar, r_apr


def cumsum_part():
    """Ticket 2751: cumsum ueber HTTP - Summen-Reihe, Aenderung in frueherer Zeile, Blaettern/Filter, Vorlage/Archiv, Teilen."""
    props = BASE + [{"id": "s", "name": "Summe", "type": "formula", "expr": 'cumsum(prop("ht"), prop("d"))'}]
    db, st, d = mkdb(A, "Summen", props)
    ok(f"Schema mit cumsum gespeichert ({st})", st == 200, d)
    r3 = row(A, db, "Maerz", {"ht": 30, "d": "2026-03-01"})
    r1 = row(A, db, "Januar", {"ht": 10, "d": "2026-01-01"})
    r2 = row(A, db, "Februar", {"ht": 20, "d": "2026-02-01"})
    s, d = req("GET", f"/api/notes/{db}/rows", A)
    p = next(x for x in d["schema"]["props"] if x["id"] == "s")
    ok("cumsum: rtype number, rowdep true", p.get("rtype") == "number" and p.get("rowdep") is True, p)
    ok("/rows: laufende Summe nach Datum", vmap(d, "s") == {r1: 10, r2: 30, r3: 60}, vmap(d, "s"))
    s, d = req("GET", f"/api/notes/{db}/rows?limit=1&offset=2", A)
    ok("/rows blaettern: Summe enthaelt Zeilen ausserhalb der Seite", vmap(d, "s") in ({r3: 60}, {r2: 30}, {r1: 10}) and len(d["rows"]) == 1, vmap(d, "s"))
    s, d = req("GET", f"/api/notes/{db}/rows" + qs(filters=[{"pid": "d", "op": "after", "value": "2026-02-15"}]), A)
    ok("/rows mit Filter: Summe ueber die ganze Datenbank", s == 200 and vmap(d, "s") == {r3: 60}, d)
    s, d = req("PATCH", f"/api/notes/{r1}", A, {"props": {"ht": 15}})
    s, d = req("GET", f"/api/notes/{db}/rows", A)
    ok("Aenderung in frueherer Zeile zieht die spaeteren nach", vmap(d, "s") == {r1: 15, r2: 35, r3: 65}, vmap(d, "s"))
    tpl = row(A, db, "Vorlage", {"ht": 1000, "d": "2026-01-15"})
    req("PATCH", f"/api/notes/{tpl}", A, {"template": True})
    arc = row(A, db, "Archiv", {"ht": 2000, "d": "2026-01-20"})
    with connect() as c, c:
        c.execute("UPDATE note SET archived=? WHERE id=?", (time.time(), arc))
    s, d = req("GET", f"/api/notes/{db}/rows", A)
    m = vmap(d, "s")
    ok("Vorlage und Archiv zaehlen nicht in die Summe", m.get(r3) == 65 and m.get(r2) == 35, m)
    s, _ = req("PUT", f"/api/notes/{r3}/shares", A, {"type": "user", "target": BU, "role": "view"})
    s, d = req("GET", f"/api/notes/{r3}", BU)
    ok("Nur eine Zeile geteilt: Summe nur ueber sichtbare Zeilen", s == 200 and d.get("props", {}).get("s") == 30, d.get("props"))


def share_part(db, r_jan, r_feb, r_mar, r_apr):
    """Bert bekommt nur die Zeile Maerz geteilt: prev darf den (unsichtbaren) Februar nicht verraten."""
    s, _ = req("PUT", f"/api/notes/{r_mar}/shares", A, {"type": "user", "target": BU, "role": "view"})
    s, d = req("GET", f"/api/notes/{r_mar}", BU)
    ok(f"Nur eine Zeile geteilt: Verbrauch leer (Vorgaenger nicht sichtbar) ({s})", s == 200 and "v" not in d.get("props", {}), d.get("props"))
    s, _ = req("PUT", f"/api/notes/{db}/shares", A, {"type": "user", "target": BU, "role": "view"})
    s, d = req("GET", f"/api/notes/{r_mar}", BU)
    ok("Datenbank geteilt: Verbrauch wie fuer die Eigentuemerin", s == 200 and d.get("props", {}).get("v") == 120, d.get("props"))
    s, d = req("GET", f"/api/notes/{db}/rows?limit=2", BU)
    ok("Geteilt, geblaettert: gleiche Werte", s == 200 and vmap(d) == {r_mar: 120, r_jan: None}, d)


def token_part(db, r_mar):
    """API-Token mit roots = nur die Zeile Maerz: prev darf keine Werte der Zeilen ausserhalb der roots liefern."""
    s, d = req("POST", "/api/account/api-tokens", A, {"name": "nb", "scopes": ["read:pages", "read:db"], "roots": [r_mar]})
    ok(f"Token mit roots = eine Zeile ({s})", s == 200 and d.get("token"), d)
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=60)
    c.request("GET", f"/api/v1/pages/{r_mar}", headers={"Host": HOST, "Authorization": "Bearer " + d.get("token", "")})
    r = c.getresponse()
    out = json.loads(r.read() or b"{}")
    pr = out.get("properties") or {}
    ok(f"roots-Token: Zeile lesbar, prev-Formel ohne Wert (Nachbar ausserhalb der roots) ({r.status})",
       r.status == 200 and "ht" in pr and "v" not in pr, out)
    s, d = req("POST", "/api/account/api-tokens", A, {"name": "nb-db", "scopes": ["read:pages", "read:db"], "roots": [db]})
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=60)
    c.request("GET", f"/api/v1/pages/{r_mar}", headers={"Host": HOST, "Authorization": "Bearer " + d.get("token", "")})
    r = c.getresponse()
    pr = json.loads(r.read() or b"{}").get("properties") or {}
    ok(f"roots-Token auf die Datenbank: prev-Formel mit Wert ({r.status})", r.status == 200 and pr.get("v") == 120, pr)


def publish_part(db, r_mar):
    from saga import publish
    publish.set_name(A, "nb-anna-pub")
    s, d = req("PUT", f"/api/notes/{db}/publish", A, {"slug": "zaehler-nb", "children": True})
    ok(f"Zaehler veroeffentlicht ({s})", s == 200, d)
    s, html = req("GET", "/@nb-anna-pub/zaehler-nb")
    ok(f"Oeffentlich: Verbrauch in der Tabelle ({s})", s == 200 and "120" in html, str(html)[:300])
    s, html = req("GET", f"/@nb-anna-pub/zaehler-nb/{r_mar}")
    ok(f"Oeffentliche Zeilen-Seite: Verbrauch mit Nachbarn ({s})", s == 200 and "120" in html, str(html)[:300])
    ok("Ohne Filter: Februar zaehlt als Vorgaenger (Maerz 120 = 300 - 180)", pub_cells(req("GET", "/@nb-anna-pub/zaehler-nb")[1]).get("Maerz") == "120")
    # Entscheidung: oeffentliche Ansicht mit Filter - Nachbarn nur unter den gezeigten Zeilen
    s0, d0 = req("GET", f"/api/notes/{db}/rows?limit=1", A)
    sch = d0["schema"]
    sch["views"] = [{"id": "ohnefeb", "name": "Ohne Februar", "type": "table", "filters": [{"pid": "title", "op": "not_contains", "value": "Februar"}]},
                    {"id": "alle", "name": "Alle", "type": "table"}]
    s, d = req("PATCH", f"/api/notes/{db}", A, {"schema": sch})
    ok(f"Ansicht mit Filter (ohne Februar) gespeichert ({s})", s == 200, d)
    s, html = req("GET", "/@nb-anna-pub/zaehler-nb")
    cells = pub_cells(html)
    ok("Oeffentlich gefiltert: kein Wert aus der weggefilterten Zeile (Maerz 150 = 300 - Januar 150, nicht 120)",
       s == 200 and "Februar" not in cells and cells.get("Maerz") == "150" and cells.get("April") == "90" and not re.search(r">\s*120\s*<", html), cells)
    s, html = req("GET", f"/@nb-anna-pub/zaehler-nb/{r_mar}")
    ok("Oeffentliche Zeilen-Seite folgt dem Filter der ersten Ansicht (150, nicht 120)",
       s == 200 and re.search(r"<dd>\s*150\s*</dd>", html) and not re.search(r"<dd>\s*120\s*</dd>", html), re.findall(r"<dd>.*?</dd>", str(html))[:6])
    s, d = req("GET", f"/api/notes/{db}/rows" + qs(view="ohnefeb"), A)
    ok("Eigentuemerin (API) mit derselben Ansicht: Filter spielt keine Rolle (Maerz 120)", s == 200 and vmap(d).get(r_mar) == 120, vmap(d))
    # Ausnahme: Filter nach der prev-Formel selbst -> alle oeffentlichen Zeilen (sonst Kreis)
    sch["views"][0]["filters"] = [{"pid": "v", "op": "gt", "value": "85"}]
    req("PATCH", f"/api/notes/{db}", A, {"schema": sch})
    s, html = req("GET", "/@nb-anna-pub/zaehler-nb")
    cells = pub_cells(html)
    ok("Filter nach der prev-Formel: Nachbarn aus allen oeffentlichen Zeilen (Maerz 120, April 90, Februar 30 weggefiltert)",
       s == 200 and cells == {"Maerz": "120", "April": "90"}, cells)
    sch["views"][0]["filters"] = [{"pid": "title", "op": "not_contains", "value": "Februar"}]
    req("PATCH", f"/api/notes/{db}", A, {"schema": sch})
    # Oeffentliches Widget (Liste aus der gefilterten Ansicht) auf einer veroeffentlichten Seite
    from saga import page_widgets
    with connect() as c:
        got = page_widgets._rows(c, A, A, db, sch, True, "ohnefeb", None, public=True)
    wv = {r["title"]: r["props"].get("v") for r in got}
    ok("Oeffentliches Widget (gefilterte Ansicht): Nachbarn nur unter den gezeigten Zeilen", wv == {"Maerz": 150, "Januar": None, "April": 90}, wv)
    with connect() as c:
        got = page_widgets._rows(c, A, A, db, sch, True, "ohnefeb", None, public=False)
    wv = {r["title"]: r["props"].get("v") for r in got}
    ok("Gegenprobe Widget nicht oeffentlich: Filter spielt keine Rolle (Maerz 120)", wv.get("Maerz") == 120, wv)
    # Pruefung: Unteraufgaben (view.sub) brauchen auch weggefilterte Eltern - Auswahl der Zeilen wie ohne prev/next
    ids = {r["title"]: r["id"] for r in got}
    sch["props"].append({"id": "par", "name": "Oberaufgabe", "type": "relation", "target": db, "role": "parent"})
    s, d = req("PATCH", f"/api/notes/{db}", A, {"schema": sch})
    r_feb = next(x["id"] for x in req("GET", f"/api/notes/{db}/rows", A)[1]["rows"] if x["title"] == "Februar")
    s2, _ = req("PATCH", f"/api/notes/{ids['Januar']}", A, {"props": {"par": [r_feb]}})
    ok(f"Selbst-Relation Oberaufgabe, Januar unter Februar ({s}/{s2})", s == 200 and s2 == 200, d)
    sch = req("GET", f"/api/notes/{db}/rows?limit=1", A)[1]["schema"]
    sch["views"][0]["sub"] = {"parent": "par", "mode": "parents_only"}
    with connect() as c:
        got = page_widgets._rows(c, A, A, db, sch, True, "ohnefeb", None, public=True)
    wv = {r["title"]: r["props"].get("v") for r in got}
    ok("Oeffentliches Widget, nur Oberaufgaben: Januar (Eltern weggefiltert) bleibt draussen, Maerz 150", wv == {"Maerz": 150, "April": 90}, wv)
    sch["views"][0]["sub"]["mode"] = "nested"
    with connect() as c:
        got = page_widgets._rows(c, A, A, db, sch, True, "ohnefeb", None, public=True)
    ok("Oeffentliches Widget, verschachtelt: Eltern-Kette (Februar) bleibt sichtbar",
       sorted(r["title"] for r in got) == ["April", "Februar", "Januar", "Maerz"], [r["title"] for r in got])
    # Diagramm als erste Ansicht der veroeffentlichten Datenbank (publish._db_chart)
    sch["views"][0] = {"id": "ohnefeb", "name": "Ohne Februar", "type": "chart", "filters": [{"pid": "title", "op": "not_contains", "value": "Februar"}],
                       "chart": {"type": "bar", "x": "title", "agg": "sum", "y": "v"}}
    s, d = req("PATCH", f"/api/notes/{db}", A, {"schema": sch})
    s, html = req("GET", "/@nb-anna-pub/zaehler-nb")
    ok("Oeffentliches Diagramm mit Filter: Maerz 150 (nicht 120)",
       s == 200 and "pub-chart" in str(html) and re.search(r"<title>Maerz: 150</title>", str(html)) and not re.search(r"Maerz: 120<", str(html)),
       re.findall(r"<title>[^<]*</title>", str(html))[:8])
    req("DELETE", f"/api/notes/{db}/publish", A)


def pub_cells(html):
    """Oeffentliche Tabelle -> {Name: Text der letzten Spalte (Verbrauch)}."""
    out = {}
    for tr in re.findall(r"<tr>(.*?)</tr>", str(html), re.S):
        tds = [re.sub(r"<[^>]+>", "", x).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if tds:
            out[tds[0]] = tds[-1]
    return out


def cleanup():
    with connect() as c, c:
        for u in (A, BU):
            c.execute("DELETE FROM note_share WHERE owner_uid=?", (u,))
            c.execute("DELETE FROM api_token WHERE uid=?", (u,))
            for t in ("note_publish", "public_name"):
                c.execute(f"DELETE FROM {t} WHERE uid=?", (u,))
            c.execute("DELETE FROM note WHERE uid=?", (u,))
            c.execute("DELETE FROM users WHERE username=?", (u,))


def main():
    core()
    cleanup()
    for u in (A, BU):
        auth.get_user(u) or auth.create_user(u, None, u)
    try:
        db, r_jan, r_feb, r_mar, r_apr = http_part()
        cumsum_part()
        share_part(db, r_jan, r_feb, r_mar, r_apr)
        token_part(db, r_mar)
        publish_part(db, r_mar)
    finally:
        cleanup()
    n = len(res)
    print(f"\nFORMELN-NACHBARN {sum(res)}/{n} OK – " + ("ALLES GRUEN" if all(res) else "FEHLER"))
    sys.exit(0 if all(res) else 1)


if __name__ == "__main__":
    main()
