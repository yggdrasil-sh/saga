"""Gedaechtnis - Nickerchen mit Momenten (Bugs-DB 3159, docs/MEMORY.md 11.1/11.3).

Prueft: nap mit Momenten (gemischte Valenz, Abschnitt "Momente:" im Inhalt, Grenzen 5/160/Valenz/Erregung -> 400 mit Feldname,
nichts angelegt), Momente als JSON-Text (MCP-Connector ohne neues Schema) und Unlesbares, Hinweis ohne Momente, wake (neuester
Schnappschuss mit schweren zuerst, die 3 davor mit Datum, aelterer nicht, alter Schnappschuss ohne Momente, Konto en), Parser
(de/en, mit Ort und Faeden), Tageszusammenfassung behaelt Momente, Momente stehen nur im Schnappschuss (Sichtbarkeit wie inhalt).
Wegwerf-Konten gm-*, erfundene Testdaten.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_momente.py"""
import json
import secrets
import sys
import time
from datetime import datetime, timedelta

import db

db.wait_ready()
import auth  # noqa: E402
from saga import api_struct, apitok, core as score_, memory  # noqa: E402
from saga.api_v1 import Fail  # noqa: E402

SUF = secrets.token_hex(3)
A, B = f"gm-anna-{SUF}", f"gm-bert-{SUF}"
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:500], flush=True)


def pg(sql, args=()):
    with db.connect() as c, c:
        return c.execute(sql, args).fetchall()


def tok_obj(uid):
    return apitok.Tok(10 ** 9 + 31590, uid, "gm", "sga_gm", apitok.SCOPES, None, None)


PROPS = [{"name": "Inhalt", "type": "text"}, {"name": "Projekt", "type": "select", "options": ["Saga"]},
         {"name": "Art", "type": "select", "options": ["Fakt", "Episode", "Schnappschuss"]}, {"name": "Wichtigkeit", "type": "number"},
         {"name": "Valenz", "type": "number"}, {"name": "Erregung", "type": "number"}, {"name": "Datum", "type": "date"},
         {"name": "Abrufe", "type": "number"}, {"name": "Sensibel", "type": "checkbox"}]


def bind(uid):
    dbid = api_struct.database_create(tok_obj(uid), {"title": "Erinnerungen (Momente-Test)", "properties": PROPS})[1]["id"]
    memory.account_put(uid, {"db": dbid, "core": None})
    return dbid


def nap(uid, a):
    return memory.nap(uid, a, tok_obj(uid))


def fail_of(fn, *a):
    try:
        fn(*a)
        return None
    except Fail as f:
        return f


def inhalt(nid):
    props = json.loads(pg("SELECT props FROM note WHERE id=?", (nid,))[0][0])
    return next(v for v in props.values() if isinstance(v, str) and v.startswith(("Stimmung:", "Mood:")))


MIX = [{"text": "Der Test lief endlich durch.", "valenz": 0.8, "erregung": 0.6},
       {"text": "Beinahe Daten verloren, knapp gerettet.", "valenz": -0.7, "erregung": 0.9},
       {"text": "Ruhiges Aufraeumen.", "valenz": 0.2}]


def part_nap():
    dbid = bind(A)
    cnt = lambda: pg("SELECT count(*) FROM note WHERE parent_id=?", (dbid,))[0][0]  # noqa: E731
    st, d = nap(A, {"stimmung": "froh", "gedanke": "Gut gelaufen.", "faeden": ["eins"], "ort": "Kueche", "momente": MIX})
    txt = inhalt(d["id"])
    ok("nap mit Momenten: 201, kein Hinweis, Zeilen/Zeichen gezaehlt", st == 201 and "hinweis" not in d and d["zeilen"] == 9, (st, d))
    ok("Inhalt: Abschnitt Momente vor dem letzten Gedanken, Ton mit Vorzeichen, Erregung nur wenn da",
       txt.splitlines()[-1].startswith("Letzter Gedanke") and "Momente:\n* (+0,8 · 0,6) Der Test lief endlich durch." in txt
       and "* (-0,7 · 0,9) Beinahe Daten verloren, knapp gerettet." in txt and "* (+0,2) Ruhiges Aufraeumen." in txt, txt)
    n1 = cnt()
    bad = {"6 Momente": [{"text": "a", "valenz": 0}] * 6, "Moment 161": [{"text": "m" * 161, "valenz": 0}],
           "ohne Valenz": [{"text": "a"}], "Valenz 2": [{"text": "a", "valenz": 2}], "Valenz true": [{"text": "a", "valenz": True}],
           "Erregung 1,5": [{"text": "a", "valenz": 0, "erregung": 1.5}], "Erregung -0,1": [{"text": "a", "valenz": 0, "erregung": -0.1}],
           "kein Objekt": ["a"], "keine Liste": {"text": "a"}, "Text kein String": [{"text": 5, "valenz": 0}],
           "kein JSON": "das sind Momente"}
    for name, m in bad.items():
        f = fail_of(nap, A, {"stimmung": "x", "gedanke": "y", "momente": m})
        ok(f"Grenze {name}: 400 mit Feldname", f is not None and f.status == 400 and ("momente" in f.msg or "valenz" in f.msg
                                                                                     or "erregung" in f.msg), f and (f.status, f.msg))
    ok("Fehler legen nichts an", cnt() == n1, (n1, cnt()))
    st, d = nap(A, {"stimmung": "x", "gedanke": "y", "momente": [{"text": "m" * 160, "valenz": -1, "erregung": 1}] * 5})
    ok("Grenzen genau (5 x 160, Valenz -1, Erregung 1): angelegt, nichts gekuerzt", st == 201 and inhalt(d["id"]).count("m" * 160) == 5, d)
    st, d = nap(A, {"stimmung": "x", "gedanke": "y", "momente": json.dumps([{"text": "als Text gekommen", "valenz": -0.4}])})
    ok("momente als JSON-Text: freundlich gelesen", st == 201 and "* (-0,4) als Text gekommen" in inhalt(d["id"]), d)
    st, d = nap(A, {"stimmung": "x", "gedanke": "y", "momente": [{"text": "  ", "valenz": 0}, {"text": " ein \n Moment ", "valenz": 0}]})
    ok("leerer Text faellt weg, Leerraum zusammengefasst, Valenz 0 ohne Vorzeichen", st == 201 and "* (0,0) ein Moment" in inhalt(d["id"])
       and inhalt(d["id"]).count("* (") == 1, d)
    hin = lambda d: "momente" in d.get("hinweis", "")  # noqa: E731
    for m in (None, [], ""):
        st, d = nap(A, {"stimmung": "x", "gedanke": "y", "momente": m, "valenz": 0.9, "erregung": 0.2})
        ok(f"momente {m!r}, starke Valenz: 201 mit freundlichem Hinweis (kein Fehler)", st == 201 and hin(d)
           and "Momente:" not in inhalt(d["id"]), d)
    # Hinweis nur bei deutlich emotionaler Runde: Erregung >= 0,4 / Valenz <= -0,5 / >= 0,85 (NAP_HINWEIS_*)
    for name, w in (("ohne Werte", {}), ("ruhig 0,6/0,25", {"valenz": 0.6, "erregung": 0.25}), ("nur Valenz 0,6", {"valenz": 0.6}),
                    ("Valenz 0,8 / Erregung 0,39", {"valenz": 0.8, "erregung": 0.39}), ("Valenz -0,4", {"valenz": -0.4}),
                    ("Valenz 0, Erregung 0", {"valenz": 0, "erregung": 0})):
        st, d = nap(A, {"stimmung": "x", "gedanke": "y", **w})
        ok(f"ruhig/ohne Werte ({name}): still, kein Hinweis", st == 201 and "hinweis" not in d, d)
    for name, w in (("Erregung 0,4", {"erregung": 0.4}), ("Erregung 0,9", {"valenz": 0.1, "erregung": 0.9}), ("Valenz -0,5", {"valenz": -0.5}),
                    ("Valenz 0,85", {"valenz": 0.85}), ("Valenz -1", {"valenz": -1, "erregung": 0.1})):
        st, d = nap(A, {"stimmung": "x", "gedanke": "y", **w})
        ok(f"emotional ({name}): Hinweis", st == 201 and hin(d), d)
    st, d = nap(A, {"stimmung": "x", "gedanke": "y", "valenz": -0.9, "erregung": 0.9, "momente": MIX})
    ok("emotional, aber mit Momenten: kein Hinweis", st == 201 and "hinweis" not in d, d)
    f = fail_of(nap, A, {"stimmung": "x" * 41, "gedanke": "y", "momente": MIX})
    ok("Vertragsgrenzen gelten weiter (Stimmung 41 -> 400)", f is not None and f.status == 400 and "stimmung" in f.msg)
    mt = memory.mcp_nap(tok_obj(A), {"stimmung": "x", "gedanke": "y", "momente": MIX})
    ok("MCP nap: Rahmen, Titel", 'source="memory"' in mt and '"titel"' in mt and "hinweis" not in mt, mt[:200])


def part_wake():
    uid = B
    score_.set_user_lang(uid, "de")
    dbid = bind(uid)
    now = time.time()
    ids = []
    spec = [None,                                             # aeltester: alter Schnappschuss ohne Momente
            [{"text": "Vier alt, schoen.", "valenz": 0.9}],   # faellt aus den 3 heraus
            [{"text": "Drei: schoen.", "valenz": 0.5}, {"text": "Drei: schwer.", "valenz": -0.6, "erregung": 0.7}],
            None,
            [{"text": "Eins: schoen.", "valenz": 0.4}],
            [{"text": "Neu: schoen A", "valenz": 0.8}, {"text": "Neu: schwer", "valenz": -0.9, "erregung": 1}, {"text": "Neu: schoen B", "valenz": 0.1}]]
    for i, m in enumerate(spec):
        a = {"stimmung": f"s{i}", "gedanke": f"g{i}"}
        if m is not None:
            a["momente"] = m
        st, d = nap(uid, a)
        ids.append(d["id"])
    for i, nid in enumerate(ids):                              # nur Minuten-Abstaende innerhalb des heutigen Tages
        pg("UPDATE note SET created=? WHERE id=?", (now - (len(ids) - i) * 20, nid))
    w = memory.wake(uid, tok_obj(uid))
    ok("wake: neuester Schnappschuss, Momente schwere zuerst, dann die schoenen in Eingabereihenfolge",
       w["schnappschuss"]["id"] == ids[5] and [m["text"] for m in w["momente"]] == ["Neu: schwer", "Neu: schoen A", "Neu: schoen B"], w["momente"])
    ok("wake: Gefuehlston und Erregung mitgeliefert", w["momente"][0]["valenz"] == -0.9 and w["momente"][0]["erregung"] == 1
       and w["momente"][1]["erregung"] is None, w["momente"])
    fm = w["fruehere_momente"]
    ok("wake: fruehere = die 3 davor, die welche haben (ohne leeren), neueste zuerst, mit Datum", [x["id"] for x in fm] == [ids[4], ids[2]]
       and all(x["datum"] == datetime.fromtimestamp(now - 20, score_.TZ).date().isoformat() for x in fm), fm)
    ok("wake: schwere zuerst auch bei frueheren", [m["text"] for m in fm[1]["momente"]] == ["Drei: schwer.", "Drei: schoen."], fm)
    ok("wake: der vierte aeltere (ids[1]) kommt nicht vor", all(ids[1] != x["id"] for x in fm) and "Vier alt" not in json.dumps(fm), fm)
    ok("wake: schnappschuss.inhalt enthaelt die Momente lesbar", "Neu: schwer" in w["schnappschuss"]["inhalt"])
    # alter Schnappschuss ohne Momente ist der neueste
    pg("UPDATE note SET created=? WHERE id=?", (now + 5, ids[0]))
    w = memory.wake(uid, tok_obj(uid))
    ok("Rueckwaertskompatibel: neuester ohne Momente -> leere Liste, fruehere nennen die davor",
       w["schnappschuss"]["id"] == ids[0] and w["momente"] == [] and [x["id"] for x in w["fruehere_momente"]] == [ids[5], ids[4]],
       (w["momente"], w["fruehere_momente"]))
    # Schnappschuss, der vor der Aenderung angelegt wurde (Text ohne Abschnitt, nicht ueber nap): wake laeuft
    sch = {q["name"]: q for q in json.loads(pg("SELECT schema FROM note WHERE id=?", (dbid,))[0][0])["props"]}
    snap = next(o["id"] for o in sch["Art"]["options"] if o["name"] == "Schnappschuss")
    old = memory._create_row(uid, dbid, "Schnappschuss alt", {sch["Inhalt"]["id"]: "Stimmung: alt\nLetzter Gedanke: damals",
                                                             sch["Art"]["id"]: snap}, tok_obj(uid))
    pg("UPDATE note SET created=? WHERE id=?", (now + 9, old))
    w = memory.wake(uid, tok_obj(uid))
    ok("alter Schnappschuss ohne Abschnitt (vor der Aenderung): wake geht, Momente leer", w["schnappschuss"]["id"] == old and w["momente"] == [], w["momente"])
    dd = memory.wake_all(uid, tok_obj(uid))
    ok("wake_all liefert momente/fruehere_momente mit", "momente" in dd["wake"] and "fruehere_momente" in dd["wake"])
    mt = memory.mcp_wake(tok_obj(uid), {})
    ok("MCP wake: Momente im Rahmen memory:core", 'source="memory:core"' in mt and "fruehere_momente" in mt, mt[:200])
    return dbid


def part_parse():
    f = memory.nap_fields({"stimmung": "calm", "gedanke": "end", "ort": "Home", "faeden": ["a thing", "b thing"], "momente": MIX})
    for lang in ("de", "en", "es"):
        pr = memory.parse_nap_text(memory.nap_text(f, lang))
        ok(f"parse_nap_text {lang}: Momente, Ort und Faeden getrennt", pr["ort"] == "Home" and pr["faeden"] == ["a thing", "b thing"]
           and pr["gedanke"] == "end" and [m["text"] for m in pr["momente"]] == [m["text"] for m in MIX]
           and [m["valenz"] for m in pr["momente"]] == [0.8, -0.7, 0.2]
           and [m["erregung"] for m in pr["momente"]] == [0.6, 0.9, None], pr)
    pr = memory.parse_nap_text(memory.nap_text(memory.nap_fields({"stimmung": "s", "gedanke": "g", "momente": MIX}), "en"))
    ok("parse_nap_text: nur Momente (ohne Ort/Faeden) -> Ort leer, Faeden leer", pr["ort"] == "" and pr["faeden"] == [] and len(pr["momente"]) == 3, pr)
    ok("parse_nap_text: ohne Momente -> momente []", memory.parse_nap_text("Stimmung: a\nLetzter Gedanke: b")["momente"] == [])
    pr = memory.parse_nap_text("Stimmung: a\nOrt: x\nOffene Fäden:\n- f1\nLetzter Gedanke: b")
    ok("parse_nap_text: alter Text mit Faeden ohne Momente unveraendert", pr == {"stimmung": "a", "ort": "x", "faeden": ["f1"], "gedanke": "b", "momente": []}, pr)


def part_verdichten():
    uid = f"gm-cara-{SUF}"
    auth.create_user(uid, "Gm-Pass-12345", uid)
    score_.set_user_lang(uid, "de")
    S["cara"] = uid
    dbid = bind(uid)
    day = datetime.now(score_.TZ).date() - timedelta(days=2)
    base = datetime(day.year, day.month, day.day, 10, 0, tzinfo=score_.TZ).timestamp()
    ids = []
    for i, m in enumerate(([{"text": "Morgens schoen", "valenz": 0.7}], [{"text": "Mittags schwer", "valenz": -0.8, "erregung": 0.9}], None)):
        a = {"stimmung": f"t{i}", "gedanke": f"g{i}"}
        if m:
            a["momente"] = m
        ids.append(nap(uid, a)[1]["id"])
        pg("UPDATE note SET created=? WHERE id=?", (base + i * 600, ids[-1]))
    nap(uid, {"stimmung": "heute", "gedanke": "heute eins"})           # verdichtet die frueheren Tage
    sm = pg("SELECT props FROM note WHERE parent_id=? AND title=?", (dbid, f"Tageszusammenfassung {day.isoformat()}"))
    txt = next(v for v in json.loads(sm[0][0]).values() if isinstance(v, str) and "Tageszusammenfassung" in v) if sm else ""
    ok("Tageszusammenfassung enthaelt die Momente (schwere zuerst)", "Momente:" in txt and txt.index("Mittags schwer") < txt.index("Morgens schoen")
       and "* (-0,8 · 0,9) Mittags schwer" in txt, txt)
    fw = json.dumps(memory.wake(uid, tok_obj(uid))["fruehere_momente"])
    ok("wake: archiviertes Original (Morgens) nicht mehr, der neueste des Tages (Mittags) weiter; die Zusammenfassung zaehlt nicht",
       "Morgens" not in fw and "Mittags schwer" in fw and fw.count("Mittags schwer") == 1, fw)


S = {}


def cleanup():
    from saga.userdata import delete_user_data
    for u in (A, B, S.get("cara")):
        if u and auth.get_user(u):
            delete_user_data(u, drop_user=True)


def main():
    try:
        for u in (A, B):
            auth.create_user(u, "Gm-Pass-12345", u)
        score_.set_user_lang(A, "de")
        for p in (part_nap, part_wake, part_parse, part_verdichten):
            try:
                p()
            except Exception as ex:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                ok(f"{p.__name__}: Ausnahme {type(ex).__name__}: {ex}", False)
    finally:
        try:
            cleanup()
        except Exception as ex:  # noqa: BLE001
            print("Aufraeumen:", ex)
    print(f"\nGedaechtnis-Momente {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
