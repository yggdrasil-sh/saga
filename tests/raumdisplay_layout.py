"""Raumdisplay: Layout des Ruhezustands je Display (Bugs-DB 3027 Layout-Editor, 3089; saga/raum_layout.py, saga/raum_einst.py).

Prueft (HTTP gegen HK_TEST_BASE, dazu im Prozess gegen DATABASE_URL):
- Regeln im Prozess: Standard besteht die Pruefung und belegt alle 12 Felder, jede erlaubte Groesse passt ins Raster.
- Ohne gespeichertes Layout: GET .../layout und /zustand liefern genau den Standard (standard true), dazu typen/standard_kacheln.
- PUT gueltig speichert (geordnet nach Zeile/Spalte), /zustand liefert es sofort, andere Schluessel (theme) bleiben.
- PUT ungueltig -> 400 raum_layout_ungueltig mit grund (unbekannter Typ inkl. widget, doppelt, ausserhalb, Ueberlappung,
  Groesse nicht erlaubt, Typen/bool, fehlende/zusaetzliche Schluessel, leer, zu viele, falscher Koerper); gespeicherter Wert bleibt.
- Standard bzw. null speichern -> Schluessel weg (kuenftiger Standard gilt).
- Kaputter/aelterer gespeicherter Wert -> Standard in GET und /zustand, in der DB bleibt er stehen (kein Datenverlust).
- Rechte: fremdes Konto 404, ohne X-Saga 401, sgr_ an der Settings-Route 403 raum_scope, Display-Token kann nichts setzen.
- Gesperrtes Display: Besitzer kann das Layout aendern, das Display bekommt 403 raum_gesperrt; nach Entsperren das neue Layout.
- Gleichzeitiges Speichern von Layout und Theme geht nicht verloren (jsonb || in einer Anweisung).
Wegwerf-Konten rdl-*, raeumt auf. Umgebung: HK_TEST_BASE, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, http.client, json, os, secrets, sys, threading, time, urllib.parse
from itsdangerous import TimestampSigner
import auth
from db import connect
from saga import raum_layout as RL

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-Layout-123"
A, BB = "rdl-a", "rdl-b"
res = []


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:400]}"), flush=True)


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


def einst_of(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    return (r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")) if r else None


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rdl-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("note", "raum_device", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rdl-%'")


def k(typ, x, y, w, h):
    return {"typ": typ, "x": x, "y": y, "w": w, "h": h}


STD = [k("uhr", 0, 0, 2, 1), k("liste", 2, 0, 2, 2), k("termine", 0, 1, 2, 2), k("zuhause", 2, 2, 2, 1)]   # nach Zeile/Spalte
EIGEN = [k("termine", 0, 0, 1, 3), k("uhr", 1, 0, 3, 1), k("liste", 1, 1, 2, 2), k("timer", 3, 1, 1, 1), k("zuletzt", 3, 2, 1, 1)]


def regeln():
    std, g = RL.pruefen([dict(x) for x in RL.STANDARD])
    felder = {(x["x"] + i, x["y"] + j) for x in RL.STANDARD for i in range(x["w"]) for j in range(x["h"])}
    ok(f"Standard besteht die Pruefung, belegt alle 12 Felder, geordnet ({g})", std == STD and len(felder) == 12 and RL.ist_standard(std), std)
    zu_gross = [(t, gr) for t, gs in RL.GROESSEN.items() for gr in gs if gr[0] > RL.SPALTEN or gr[1] > RL.ZEILEN]
    ok(f"jede erlaubte Groesse passt ins Raster ({zu_gross})", not zu_gross)
    ok("Standard je Typ eine erlaubte Groesse", all((x["w"], x["h"]) in RL.GROESSEN[x["typ"]] for x in RL.STANDARD))


def run():
    from saga import raum
    did1, t1 = raum.anlegen(A, "Kueche", "Kueche")
    did2, t2 = raum.anlegen(A, "Flur", "Flur")
    regeln()

    # --- Standard ohne eigenes Zutun --------------------------------------------------------------------------------
    s, d, _ = call("GET", f"/api/settings/raum/{did1}/layout", A)
    ok(f"GET ohne gespeichertes Layout: Standard ({s})", s == 200 and d.get("layout") == {"version": 1, "spalten": 4, "zeilen": 3,
       "standard": True, "kacheln": STD} and d.get("standard_kacheln") == STD
       and set(d.get("typen") or {}) == {"uhr", "termine", "liste", "zuhause", "timer", "zuletzt"}, d)
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok(f"/zustand ohne gespeichertes Layout: Standard ({s})", s == 200 and z.get("layout", {}).get("kacheln") == STD
       and z["layout"].get("standard") is True, z.get("layout"))

    # --- speichern ---------------------------------------------------------------------------------------------------
    call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "sayuri"})
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": list(reversed(EIGEN))})
    erwartet = sorted(EIGEN, key=lambda x: (x["y"], x["x"]))
    e = einst_of(did1)
    ok(f"PUT gueltig speichert geordnet, theme bleibt ({s})", s == 200 and d["layout"]["kacheln"] == erwartet and d["layout"]["standard"] is False
       and e.get("layout") == {"version": 1, "kacheln": erwartet} and e.get("theme") == "sayuri", (d, e))
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok(f"/zustand liefert das neue Layout sofort ({s})", z.get("layout", {}).get("kacheln") == erwartet and z["layout"]["standard"] is False
       and z.get("theme") == "sayuri", z.get("layout"))
    s, z2, _ = call("GET", "/api/raum/v1/zustand", t2)
    ok("anderes Display desselben Kontos bleibt beim Standard", z2.get("layout", {}).get("kacheln") == STD, z2.get("layout"))

    # --- ungueltig ---------------------------------------------------------------------------------------------------
    schlecht = [
        ("unbekannter Typ", [k("wetter", 0, 0, 1, 1)], "typ"),
        ("Widget (noch nicht)", [k("widget", 0, 0, 1, 1)], "typ"),
        ("doppelt", [k("uhr", 0, 0, 1, 1), k("uhr", 1, 0, 1, 1)], "doppelt"),
        ("rechts hinaus", [k("uhr", 3, 0, 2, 1)], "raster"),
        ("unten hinaus", [k("termine", 0, 1, 1, 3)], "raster"),
        ("negativ", [k("uhr", -1, 0, 1, 1)], "raster"),
        ("Ueberlappung", [k("uhr", 0, 0, 2, 1), k("liste", 1, 0, 2, 2)], "ueberlappung"),
        ("Groesse nicht erlaubt", [k("timer", 0, 0, 2, 2)], "groesse"),
        ("Groesse 0", [k("uhr", 0, 0, 0, 1)], "groesse"),
        ("bool statt Zahl", [k("uhr", True, 0, 1, 1)], "format"),
        ("Text statt Zahl", [k("uhr", "0", 0, 1, 1)], "format"),
        ("Kommazahl", [k("uhr", 0.0, 0, 1, 1)], "format"),
        ("fehlender Schluessel", [{"typ": "uhr", "x": 0, "y": 0, "w": 1}], "format"),
        ("zusaetzlicher Schluessel", [dict(k("uhr", 0, 0, 1, 1), widget=5)], "format"),
        ("keine Kachel", [], "leer"),
        ("kein Objekt", ["uhr"], "format"),
        ("zu viele", [k("uhr", 0, 0, 1, 1)] * 7, "zu_viele"),
    ]
    falsch = []
    for n, kl, grund in schlecht:
        s, d, _ = call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": kl})
        if not (s == 400 and d.get("code") == "raum_layout_ungueltig" and d.get("grund") == grund):
            falsch.append((n, s, d))
    ok(f"PUT ungueltig -> 400 raum_layout_ungueltig mit Grund ({len(schlecht) - len(falsch)}/{len(schlecht)})", not falsch, falsch)
    koerper = [{"kacheln": "uhr"}, {"kacheln": EIGEN, "x": 1}, {}, {"layout": EIGEN}]
    st = [call("PUT", f"/api/settings/raum/{did1}/layout", A, b)[0] for b in koerper]
    ok(f"falscher Koerper -> 400 ({st})", st == [400] * len(koerper), st)
    ok("nach allen Fehlversuchen steht das gespeicherte Layout unveraendert", einst_of(did1).get("layout") == {"version": 1, "kacheln": erwartet},
       einst_of(did1))

    # --- Standard / null -----------------------------------------------------------------------------------------------
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": list(reversed(STD))})
    ok(f"Standard speichern -> Schluessel weg, standard true ({s})", s == 200 and d["layout"]["standard"] is True and "layout" not in einst_of(did1)
       and einst_of(did1).get("theme") == "sayuri", (d, einst_of(did1)))
    call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": EIGEN})
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": None})
    ok(f"null -> Schluessel weg ({s})", s == 200 and d["layout"]["kacheln"] == STD and "layout" not in einst_of(did1), d)

    # --- kaputter / aelterer Wert in der DB --------------------------------------------------------------------------
    kaputt = [{"version": 1, "kacheln": [k("uhr", 0, 0, 2, 1), k("liste", 1, 0, 2, 2)]},     # Ueberlappung
              {"version": 2, "kacheln": EIGEN},                                                # kuenftige Version
              {"version": 1, "kacheln": [k("widget", 0, 0, 1, 1)]}, ["uhr"], "x", None]
    fehl = []
    for w in kaputt:
        with connect() as c, c:
            c.execute("UPDATE raum_device SET einstellungen = einstellungen || ?::jsonb WHERE id=?", (json.dumps({"layout": w}), did1))
        s, d, _ = call("GET", f"/api/settings/raum/{did1}/layout", A)
        s2, z, _ = call("GET", "/api/raum/v1/zustand", t1)
        if not (s == 200 and d["layout"]["kacheln"] == STD and d["layout"]["standard"] is True and s2 == 200
                and z["layout"]["kacheln"] == STD and einst_of(did1).get("layout") == w):
            fehl.append((w, d.get("layout"), z.get("layout")))
    ok(f"kaputter/aelterer gespeicherter Wert -> Standard, bleibt in der DB stehen ({len(kaputt) - len(fehl)}/{len(kaputt)})", not fehl, fehl)
    call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": None})

    # --- Rechte -------------------------------------------------------------------------------------------------------
    call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": EIGEN})
    s, _, _ = call("GET", f"/api/settings/raum/{did1}/layout", BB)
    s2, _, _ = call("PUT", f"/api/settings/raum/{did1}/layout", BB, {"kacheln": None})
    s3, _, _ = call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": None}, xsaga=False)
    s4, d4, _ = call("PUT", f"/api/settings/raum/{did1}/layout", t1, {"kacheln": None})
    s5, d5, _ = call("GET", f"/api/settings/raum/{did1}/layout", t1)
    s6, _, _ = call("GET", f"/api/settings/raum/{did1}/layout")
    ok(f"fremd 404, ohne X-Saga 401, Display-Token 403 raum_scope, ohne Anmeldung 401 ({s}, {s2}, {s3}, {s4}, {s5}, {s6}); Wert unveraendert",
       s == 404 and s2 == 404 and s3 == 401 and s4 == 403 and s5 == 403 and d4.get("code") == d5.get("code") == raum.CODE_SCOPE and s6 == 401
       and (einst_of(did1).get("layout") or {}).get("kacheln") == erwartet, (d4, d5, einst_of(did1)))

    # --- gesperrtes Display --------------------------------------------------------------------------------------------
    s, _, _ = call("POST", f"/api/settings/raum/{did2}/sperren", A, {})
    s2, d2, _ = call("PUT", f"/api/settings/raum/{did2}/layout", A, {"kacheln": EIGEN})
    s3, d3, _ = call("GET", "/api/raum/v1/zustand", t2)
    ok(f"gesperrt: Besitzer speichert ({s2}), Display bekommt 403 raum_gesperrt ({s3}) und damit auch kein Layout",
       s == 200 and s2 == 200 and s3 == 403 and d3.get("code") == raum.CODE_GESPERRT and "layout" not in d3, d3)
    call("POST", f"/api/settings/raum/{did2}/entsperren", A, {})
    s, z, _ = call("GET", "/api/raum/v1/zustand", t2)
    ok(f"entsperrt: Display bekommt das gespeicherte Layout ({s})", s == 200 and z.get("layout", {}).get("kacheln") == erwartet, z.get("layout"))

    # --- gleichzeitig: Layout und Theme --------------------------------------------------------------------------------
    call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": None})
    call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "hell"})
    out = []
    th = [threading.Thread(target=lambda: out.append(call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": EIGEN})[0])),
          threading.Thread(target=lambda: out.append(call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "pergament"})[0]))]
    for x in th:
        x.start()
    for x in th:
        x.join()
    e = einst_of(did1)
    ok(f"gleichzeitig Layout und Theme: beides gespeichert ({out})", out == [200, 200] and e.get("theme") == "pergament"
       and (e.get("layout") or {}).get("kacheln") == erwartet, e)

    # --- andere Schluessel bleiben (Pruefung 3027): Freigaben, Helligkeit, Assistent, unbekannte Schluessel -----------
    andere = {"ha": {"aktionen": [{"id": "a1"}]}, "helligkeit": {"an": True, "min": 20, "max": 90}, "assistent": "Testname",
              "kuenftig": {"x": [1, 2]}}
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = einstellungen || ?::jsonb WHERE id=?", (json.dumps(andere), did1))
    s1 = call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": list(reversed(EIGEN))})[0]
    e1 = einst_of(did1)
    s2 = call("PUT", f"/api/settings/raum/{did1}/layout", A, {"kacheln": None})[0]
    e2 = einst_of(did1)
    ok(f"Layout speichern/entfernen laesst andere Schluessel stehen ({s1}, {s2})", s1 == s2 == 200
       and all(e1.get(n) == v and e2.get(n) == v for n, v in andere.items()) and e1.get("theme") == e2.get("theme") == "pergament"
       and "layout" in e1 and "layout" not in e2, (e1, e2))


def main():
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    for u, n in ((A, "Raum Layout A"), (BB, "Raum Layout B")):
        auth.create_user(u, PW, n)
    time.sleep(5.6)                              # Einstellungen sind 5 s zwischengespeichert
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
    print(f"\nRAUMDISPLAY-LAYOUT {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
