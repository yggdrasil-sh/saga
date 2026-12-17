"""Gedaechtnis: Messwerkzeug recall_eval (2.6, Bugs-DB 2816, docs/MEMORY.md "Messlauf").

Prueft an einem kleinen, erfundenen Satz mit bekannten Ergebnissen (Trigramm-Modus, kein Embedding-Endpunkt noetig):
Kennzahlen gesamt und je Faehigkeit (Rang 1/2/fehlend, Leer-Fall mit und ohne Treffer, Veraltet vor neu, Mindestens eins,
Dauerbrenner); KEINE Nebenwirkung (Ring, abrufe/letzter_abruf, mem_vec-Zaehler, Schatten-Spuren/-Links, Graph-Puls) auch bei
eingeschaltetem Schattenmodus - mit Gegenprobe (ein echter recall veraendert das alles); 400 bei Gedaechtnis-DB als Quelle,
fremder/unbekannter DB, unbekanntem Gewicht, falschen Typen; ohne_dauer wirkt; gewichte wirkt nur im Lauf; recall ohne die
neuen Parameter liefert dasselbe; Ratenbegrenzung einmal je Aufruf; MCP-Werkzeug nur mit Bereich "memory".
Wegwerf-Konten ev-*, erfundene Daten.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_eval.py"""
import json
import re
import secrets
import sys
import time

import db

db.wait_ready()
import auth  # noqa: E402
from saga import api_struct, api_v1, apitok, bus, mcp, memory  # noqa: E402
from saga.api_v1 import Fail  # noqa: E402
from saga.core import set_user_lang  # noqa: E402

res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:700], flush=True)


def pg(sql, args=()):
    with db.connect() as c, c:
        return c.execute(sql, args).fetchall()


def fail_of(fn, *a, **kw):
    try:
        fn(*a, **kw)
        return None
    except Fail as f:
        return f


def tok_of(uid, n, scopes=None):
    return apitok.Tok(10 ** 9 + 2816 + n, uid, "mem", "sga_mem", scopes or apitok.SCOPES, None, None)


MEM_PROPS = [{"name": "Inhalt", "type": "text"}, {"name": "Projekt", "type": "select", "options": ["Saga", "Garten"]},
             {"name": "Art", "type": "select", "options": ["Fakt", "Schnappschuss"]}, {"name": "Wichtigkeit", "type": "number"},
             {"name": "Datum", "type": "date"}, {"name": "Letzter Abruf", "type": "date"}, {"name": "Abrufe", "type": "number"}]
FAEHIG = ["Abruf", "Sitzungsübergreifend", "Wissens-Update", "Zeitlich", "Enthaltung", "Prozess"]
CASE_PROPS = [{"name": "Erwartet", "type": "text"}, {"name": "Veraltet", "type": "text"},
              {"name": "Leer erwartet", "type": "checkbox"}, {"name": "Mindestens eins", "type": "checkbox"},
              {"name": "Fähigkeit", "type": "select", "options": FAEHIG}, {"name": "Projekt", "type": "text"}]


def snapshot(uid, ids):
    """Alles, was recall (count) sonst verandert: Ring, Zaehler in Spalten und mem_vec, Schatten, Seiten-Stand."""
    with memory._ring_lock:
        ring = [(e[0], e[1], sorted(e[2])) for e in (memory._ring.get(uid) or ())]
    return {"ring": ring,
            "props": pg("SELECT id, props, updated, rev FROM note WHERE uid=? AND id = ANY(?) ORDER BY id", (uid, ids)),
            "vec": pg("SELECT note_id, hits, last_hit, updated, ein_ew, gen_ew, ew_at, hook_ew FROM mem_vec WHERE uid=? ORDER BY note_id", (uid,)),
            "trace": pg("SELECT count(*) FROM mem_trace WHERE uid=?", (uid,)),
            "link": pg("SELECT a, b, gewicht, treffer, zuletzt FROM mem_link WHERE uid=? ORDER BY a, b", (uid,)),
            "kv": pg("SELECT k, v FROM user_kv WHERE uid=? AND k LIKE 'memory.%' ORDER BY k", (uid,))}


def main():
    U, V = "ev-uli-" + secrets.token_hex(3), "ev-vera-" + secrets.token_hex(3)
    for u in (U, V):
        auth.create_user(u, None, u)
        set_user_lang(u, "de")
    tu, tv = tok_of(U, 1), tok_of(V, 2)
    ev = []
    sink_set = False
    try:
        auth.save_setting("ai_embed", dict(auth.DEFAULTS["ai_embed"]))          # Trigramme
        dbm = api_struct.database_create(tu, {"title": "Eval-Gedaechtnis", "properties": MEM_PROPS})[1]["id"]
        memory.account_put(U, {"db": dbm})
        mem = {}
        for key, ti, inh in (("m1", "Leuchtturm Wartung", "Leuchtturm Wartung Laterne Fresnel Linse"),
                             ("m2", "Kompost Anlage", "Kompost Anlage Garten Beet Mulch Schicht"),
                             ("m3", "Teeanbau Hochland alt", "Teeanbau Hochland Ernte Pfluecken Blatt alte Regel"),
                             ("m4", "Teeanbau Hochland neu", "Teeanbau Hochland Ernte Pfluecken Blatt neue Regel"),
                             ("m5", "Segelboot Winterlager", "Segelboot Winterlager Persenning Mast")):
            mem[key] = memory.remember(U, {"titel": ti, "inhalt": inh, "wichtigkeit": 5}, tu)[1]["id"]
        ids = list(mem.values())
        dbc = api_struct.database_create(tu, {"title": "Eval-Faelle", "properties": CASE_PROPS})[1]["id"]
        S = lambda *k: ", ".join(str(mem[x]) for x in k)             # noqa: E731
        CASES = [  # Frage, Erwartet, Veraltet, leer, mind, Faehigkeit
            ("Leuchtturm Wartung Laterne", S("m1"), "", False, False, "Abruf"),
            ("Teeanbau Hochland Ernte Pfluecken Blatt alte Regel", S("m4"), S("m3"), False, False, "Wissens-Update"),
            ("Kompost Beet Mulch Anlage", S("m5", "m2"), "", False, False, "Abruf"),
            ("Kompost Beet Mulch Anlage", S("m5", "m2"), "", False, True, "Prozess"),
            ("Leuchtturm Laterne", S("m2"), "", False, False, "Prozess"),
            ("Quantenchromodynamik Teilchenbeschleuniger Detektor", "", "", True, False, "Enthaltung"),
            ("Leuchtturm Wartung Laterne Fresnel", "", "", True, False, "Enthaltung"),
        ]
        cid = []
        for fr, er, ve, le, mi, fa in CASES:
            pr = {"Erwartet": er, "Veraltet": ve, "Leer erwartet": le, "Mindestens eins": mi, "Fähigkeit": fa}
            cid.append(api_v1.row_create(tu, dbc, {"title": fr, "properties": pr})[1]["id"])
        # archivierte Zeile: darf nicht zaehlen
        arch = api_v1.row_create(tu, dbc, {"title": "Archivierte Frage Leuchtturm", "properties": {"Erwartet": S("m1")}})[1]["id"]
        pg("UPDATE note SET archived=? WHERE id=?", (time.time(), arch))
        W = {"score_min": 0.0, "rel_min_trgm": 0.05, "rel_gap": 1, "spec_min": 0.0, "dauer_max": 0.0}
        rate_n = [0]
        orig_rate = memory._rate
        memory._rate = lambda tok: (rate_n.__setitem__(0, rate_n[0] + 1), orig_rate(tok))[1]
        try:
            d = memory.recall_eval(U, {"database_id": dbc, "limit": 5, "gewichte": W}, tu)
            mcp_out = memory.mcp_recall_eval(tu, {"database_id": dbc, "limit": 5, "gewichte": W})
        finally:
            memory._rate = orig_rate
        ok("Ratenbegrenzung: einmal je Aufruf", rate_n[0] == 2, rate_n)
        ok("Faelle: 7 gemessen (archivierte Zeile uebersprungen), Reihenfolge nach Zeilen-ID",
           d["faelle_gemessen"] == 7 and d["faelle_gesamt"] == 7 and [f["id"] for f in d["faelle"]] == cid, d["faelle_gemessen"])
        rk = {f["id"]: {g["id"]: g["rang"] for g in f["gefunden"]} for f in d["faelle"]}
        ok("Rang 1 (A), Veraltet auf 1 und Neu auf 2 (B), Teil gefunden (C), fehlend (E)",
           rk[cid[0]] == {mem["m1"]: 1} and rk[cid[1]] == {mem["m4"]: 2} and rk[cid[2]] == {mem["m2"]: 1}
           and rk[cid[4]] == {}, {c: rk[c] for c in cid})
        kg = d["kennzahlen"]["gesamt"]
        ok("Gesamt: recall_at_k 0,7 und mrr 0,7 (Mindestens eins zaehlt 1)", kg["recall_at_k"] == 0.7 and kg["mrr"] == 0.7
           and kg["n"] == 7 and kg["n_erwartet"] == 5 and kg["n_leer"] == 2, kg)
        ok("ohne schwache Kandidaten: recall_at_k/mrr = ..._mit_schwach", kg["recall_at_k_mit_schwach"] == 0.7
           and kg["mrr_mit_schwach"] == 0.7 and not any(f["schwach"] for f in d["faelle"]), kg)
        ok("Veraltet vor neu: genau ein Fall (B)", kg["veraltet_vor_neu"] == 1 and kg["n_veraltet"] == 1, kg)
        kf = d["kennzahlen"]["faehigkeit"]
        ok("je Faehigkeit: Abruf 0,75/1, Wissens-Update 1/0,5, Prozess 0,5/0,5, Enthaltung n 2",
           (kf["Abruf"]["recall_at_k"], kf["Abruf"]["mrr"]) == (0.75, 1.0)
           and (kf["Wissens-Update"]["recall_at_k"], kf["Wissens-Update"]["mrr"], kf["Wissens-Update"]["veraltet_vor_neu"]) == (1.0, 0.5, 1)
           and (kf["Prozess"]["recall_at_k"], kf["Prozess"]["mrr"]) == (0.5, 0.5) and kf["Enthaltung"]["n"] == 2
           and kf["Abruf"]["veraltet_vor_neu"] == 0 and kf["Abruf"]["enthaltung"] is None, kf)
        ok("Enthaltung: Leer-Fall ohne Treffer ja, mit Treffer nein -> 0,5; schwach_gezeigt 0",
           kf["Enthaltung"]["enthaltung"] == 0.5 and kf["Enthaltung"]["enthaltung_schwach_gezeigt"] == 0.0
           and kg["enthaltung"] == 0.5, kf["Enthaltung"])
        # 2914: Enthaltungs-Schwellen sind Gewichte (gewichte=...), mit Trigrammen ohne Wirkung; Wertebereich 0..1 (darueber begrenzt)
        d2 = memory.recall_eval(U, {"database_id": dbc, "limit": 5, "gewichte": dict(W, enth_rel=0.99, enth_score=0.99, enth_spec=0.99)}, tu)
        d3 = memory.recall_eval(U, {"database_id": dbc, "limit": 5, "gewichte": dict(W, enth_rel=7)}, tu)
        ok("2914: gewichte enth_rel/enth_score/enth_spec angenommen (Trigramm: Kennzahlen unveraendert), Wert ueber 1 -> 1, Standard 0,52 (3122) in gewichte",
           d2["kennzahlen"]["gesamt"] == kg and d2["gewichte"]["enth_rel"] == 0.99 and d3["gewichte"]["enth_rel"] == 1.0
           and d["gewichte"]["enth_rel"] == 0.52 and d["gewichte"]["enth_score"] == 0.0 and d["gewichte"]["enth_spec"] == 0.0,
           (d2["gewichte"], d["gewichte"]))
        # 2807 B3: Dauerbrenner nach den dauerhaften Zaehlern - noch kein gezaehlter Abruf -> keiner
        ok("dauerbrenner ohne gezaehlte Abrufe: Anteil 0, Liste leer, abrufe_ew 0, einblendungen_ew 0 (2918)",
           kg["dauerbrenner_anteil"] == 0.0 and kg["dauerbrenner_unerwartet_anteil"] == 0.0 and d["kennzahlen"]["dauerbrenner"] == []
           and d["abrufe_ew"] == 0 and d["einblendungen_ew"] == 0, (kg, d["kennzahlen"]["dauerbrenner"]))
        ok("Kopf: quelle trigramm, k, ohne_dauer, ring, Gewichte (mit Ueberschreibung), version, ms",
           d["quelle"] == "trigramm" and d["quellen"] == {"trigramm": 7} and d["k"] == 5 and d["ohne_dauer"] is False
           and d["ring"] == 0 and d["gewichte"]["score_min"] == 0.0 and d["gewichte"]["rel"] == memory.WEIGHTS["rel"]
           and isinstance(d["version"], str) and d["version"] and d["ms"] >= 0 and d["abgeschnitten"] is False, {k: d[k] for k in d if k != "faelle"})
        ok("Faelle: Frage gekuerzt, top-IDs, schwach-Flag", all(len(f["frage"]) <= 80 and isinstance(f["top"], list)
                                                           and isinstance(f["schwach"], bool) for f in d["faelle"]), d["faelle"][0])
        ok("MCP-Ausgabe im Daten-Rahmen memory:eval", 'source="memory:eval"' in mcp_out and "recall_at_k" in mcp_out, mcp_out[:200])

        # --- keine Nebenwirkung, Schattenmodus an -----------------------------------------------------------------
        pg("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.shadow', ?)", (U, str(int(time.time()))))
        memory.sync(U)
        from saga import memory_shadow
        memory_shadow.backfill(U)
        for q in ("Leuchtturm Wartung Laterne", "Kompost Beet Mulch", "Teeanbau Hochland Ernte"):    # echte Abrufe: Ring, Spuren
            for _ in range(4):
                memory.recall(U, q, now=time.time())
        bus.set_sink(lambda kind, payload: ev.append((kind, payload)))
        sink_set = True
        s0 = snapshot(U, ids)
        ok("Vorbedingung: Ring gefuellt, Schatten an (Spuren da)", len(s0["ring"]) == 12 and s0["trace"][0][0] > 0, (len(s0["ring"]), s0["trace"]))
        ev.clear()
        for kw in ({}, {"ohne_dauer": True}, {"gewichte": W}, {"limit": 10}):
            memory.recall_eval(U, dict({"database_id": dbc}, **kw), tu)
        memory.mcp_recall_eval(tu, {"database_id": dbc})
        s1 = snapshot(U, ids)
        bad = [k for k in s0 if s0[k] != s1[k]]
        ok("recall_eval (5 Laeufe, Schatten an): Ring, Spalten, Zaehler, Spuren, Links, Einstellungen unveraendert", not bad, bad)
        ok("recall_eval: kein Graph-Puls (kein bus-Ereignis memory.recalled)", not [e for e in ev if e[0] == "direct"], ev[:2])
        memory.recall(U, "Leuchtturm Wartung Laterne", now=time.time())
        s2 = snapshot(U, ids)
        ok("Gegenprobe: ein echter recall veraendert Ring, Spuren und sendet den Puls (die Pruefung ist empfindlich)",
           len(s2["ring"]) == 13 and s2["trace"] != s1["trace"] and any(e[0] == "direct" for e in ev), (len(s2["ring"]), s1["trace"], s2["trace"], ev[:1]))
        ev.clear()
        memory.recall(U, "Leuchtturm Wartung Laterne", count=False)
        s3 = snapshot(U, ids)
        ok("recall count=False: Ring, Spuren, Zaehler, Puls unveraendert", s3 == snapshot(U, ids) and s3["ring"] == s2["ring"]
           and s3["trace"] == s2["trace"] and s3["props"] == s2["props"] and s3["vec"] == s2["vec"] and not ev, (len(s3["ring"]), ev[:1]))

        # --- ohne_dauer / gewichte -------------------------------------------------------------------------------
        for _ in range(45):                    # Dauerbrenner: Leuchtturm-Zeile steht immer ohne Meldung in den Zaehlern
            memory.recall(U, "Leuchtturm Wartung Laterne", now=time.time())
        # 2807 B3: dauer_rel_frei 1 = keine Ausnahme (Titel/Trigramm-rel trifft die Leuchtturm-Zeile sonst ausdruecklich)
        wd = {"dauer_max": 1.0, "score_min": 0.2, "rel_min_trgm": 0.05, "dauer_rel_frei": 1}
        sn = snapshot(U, ids)
        a1 = memory.recall_eval(U, {"database_id": dbc, "gewichte": wd}, tu)
        a2 = memory.recall_eval(U, {"database_id": dbc, "gewichte": wd, "ohne_dauer": True}, tu)
        ok("ohne_dauer wirkt: mit Abzug wird die Dauerbrenner-Zeile zum schwachen Kandidaten, ohne Abzug ein echter Treffer",
           a1["faelle"][0]["schwach"] is True and a2["faelle"][0]["schwach"] is False and a2["ohne_dauer"] is True
           and a1["faelle"][0]["top"][0] == a2["faelle"][0]["top"][0] == mem["m1"], (a1["faelle"][0], a2["faelle"][0]))
        # 2807 B3: dauerbrenner_anteil ueber die dauerhaften Zaehler (ein_ew >= dauer_ein_min, ein_ew / Abrufe > dauer_notbremse)
        nk = json.loads(pg("SELECT v FROM user_kv WHERE uid=? AND k='memory.abrufe_ew'", (U,))[0][0])["n"]
        ein = dict(pg("SELECT note_id, ein_ew FROM mem_vec WHERE uid=? AND ein_ew > 0", (U,)))
        dau = {i for i, e in ein.items() if e >= 5 and e / nk > 0.2}
        dl = a1["kennzahlen"]["dauerbrenner"]
        ok("dauerbrenner nach Zaehlern: Leuchtturm-Zeile dabei, Liste = Zaehler-Auswahl mit ein_ew/gen_ew/anteil_abrufe/Titel",
           mem["m1"] in dau and {x["id"] for x in dl} == dau and abs(a1["abrufe_ew"] - nk) < 0.05
           and all(x["titel"] and x["ein_ew"] >= 5 and x["gen_ew"] == 0 and 0.2 < x["anteil_abrufe"] <= 1 for x in dl), (dl, ein, nk))
        slots = sum(len(f["top"]) for f in a1["faelle"])
        want = round(sum(1 for f in a1["faelle"] for i in f["top"] if i in dau) / slots, 4)
        want_un = round(sum(1 for f in a1["faelle"] for i in f["top"] if i in dau and i not in f["erwartet"]) / slots, 4)
        g1_ = a1["kennzahlen"]["gesamt"]
        ok("dauerbrenner_anteil/_unerwartet_anteil nachgerechnet (Plaetze der Zaehler-Dauerbrenner in den Top-k)",
           g1_["dauerbrenner_anteil"] == want and g1_["dauerbrenner_unerwartet_anteil"] == want_un and want > 0
           and {x["id"]: x["unerwartet"] for x in dl} == {i: sum(1 for f in a1["faelle"] if i in f["top"] and i not in f["erwartet"]) for i in dau},
           (g1_, want, want_un))
        ok("dauerbrenner: Schwellen aus den Gewichten des Laufs (dauer_notbremse 0,99 -> keiner)",
           memory.recall_eval(U, {"database_id": dbc, "gewichte": dict(wd, dauer_notbremse=0.99)}, tu)["kennzahlen"]["dauerbrenner"] == [])

        def nachrechnen(e, mit_schwach):
            rc, mr = [], []
            for f in e["faelle"]:
                if not f["erwartet"] or f["id"] in (cid[5], cid[6]):
                    continue
                g = f["gefunden"] if mit_schwach or not f["schwach"] else []
                rc.append((1.0 if g else 0.0) if f["id"] == cid[3] else len(g) / len(f["erwartet"]))
                mr.append(1.0 / min(x["rang"] for x in g) if g else 0.0)
            return round(sum(rc) / len(rc), 4), round(sum(mr) / len(mr), 4)
        g1, g2 = a1["kennzahlen"]["gesamt"], a2["kennzahlen"]["gesamt"]
        ok("schwache Kandidaten: recall_at_k/mrr nur echte Treffer, ..._mit_schwach auch schwache (nachgerechnet)",
           (g1["recall_at_k"], g1["mrr"]) == nachrechnen(a1, False)
           and (g1["recall_at_k_mit_schwach"], g1["mrr_mit_schwach"]) == nachrechnen(a1, True)
           and g1["recall_at_k"] < g1["recall_at_k_mit_schwach"] and g1["mrr"] < g1["mrr_mit_schwach"]
           and (g2["recall_at_k"], g2["mrr"]) == nachrechnen(a2, False), (g1, g2))
        ok("Ring bleibt im Bericht und ungeaendert", a1["ring"] == a2["ring"] == len(snapshot(U, ids)["ring"]) == len(sn["ring"]), a1["ring"])
        # 2918: Einblendungen des Hooks - in der Liste je Dauerbrenner hook_ew, im Kopf einblendungen_ew; die Auswahl bleibt
        # ein-basiert (Einblendungen machen keinen Dauerbrenner und aendern ein_ew/abrufe_ew/anteil_abrufe nicht)
        for _ in range(6):
            memory.recall(U, "Leuchtturm Wartung Laterne", now=time.time(), einblendung=True)
        b1 = memory.recall_eval(U, {"database_id": dbc, "gewichte": wd}, tu)
        hk = dict(pg("SELECT note_id, hook_ew FROM mem_vec WHERE uid=? AND hook_ew > 0", (U,)))
        dl2 = {x["id"]: x for x in b1["kennzahlen"]["dauerbrenner"]}
        ok("2918: recall_eval zeigt hook_ew je Dauerbrenner und einblendungen_ew gesamt; Auswahl, ein_ew, abrufe_ew, anteil_abrufe wie ohne",
           set(dl2) == {x["id"] for x in dl} and mem["m1"] in dl2 and abs(dl2[mem["m1"]]["hook_ew"] - 6) < 0.05
           and abs(hk.get(mem["m1"], 0) - 6) < 0.05 and abs(b1["einblendungen_ew"] - 6) < 0.05 and abs(b1["abrufe_ew"] - a1["abrufe_ew"]) < 0.05
           and all(abs(dl2[x["id"]]["ein_ew"] - x["ein_ew"]) < 0.05 and abs(dl2[x["id"]]["anteil_abrufe"] - x["anteil_abrufe"]) < 0.01
                   and "hook_ew" in x for x in dl), (dl, b1["kennzahlen"]["dauerbrenner"], hk, b1["einblendungen_ew"]))
        r_def = memory.recall(U, "Kompost Beet Mulch Anlage", count=False)
        ok("gewichte gilt nur im Lauf: danach gleiche Antwort wie vorher, Konto-Gewichte unveraendert",
           memory.binding(U)["weights_raw"] == {} and memory.recall(U, "Kompost Beet Mulch Anlage", count=False)["treffer"] == r_def["treffer"], r_def)
        ok("gewichte: Werte werden begrenzt (dauer_max 5 -> 1, rel_min -3 -> 0), Basis = Konto-Gewichte",
           memory.recall_eval(U, {"database_id": dbc, "gewichte": {"dauer_max": 5, "rel_min": -3}}, tu)["gewichte"]["dauer_max"] == 1.0
           and memory.recall_eval(U, {"database_id": dbc, "gewichte": {"rel_min": -3}}, tu)["gewichte"]["rel_min"] == 0.0)

        # --- recall ohne neue Parameter: wie vorher ----------------------------------------------------------------
        for q in ("Leuchtturm Wartung Laterne", "Kompost Beet", "Segelboot Winterlager Mast", "Quantenchromodynamik"):
            x = memory.recall(U, q, count=False, voll=True)
            y = memory.recall(U, q, count=False, voll=True, _w=None, _ohne_dauer=False, _lesen=False)
            z = memory.recall(U, q, count=False, voll=True, _w=memory.binding(U)["weights"])
            for r in (x, y, z):
                r.pop("ms")
            ok(f"recall ohne/mit leeren neuen Parametern und mit Konto-Gewichten gleich ({q[:12]})", x == y == z, (x, y))

        # --- robustes Lesen der Fall-Zeilen (fehlende/leere Eigenschaften, ID-Schreibweisen) --------------------------
        ok("IDs lesen: Komma, Leerzeichen, Schraegstrich, #, Zeilenumbruch, Doppelte; leer/None/Zahl -> keine",
           memory._eval_ids("2573/2587") == [2573, 2587] and memory._eval_ids("#12, 13  14\n15;12") == [12, 13, 14, 15]
           and memory._eval_ids("") == [] and memory._eval_ids(None) == [] and memory._eval_ids(5) == [] and memory._eval_ids("kein id") == [],
           memory._eval_ids("2573/2587"))
        dbr = api_struct.database_create(tu, {"title": "Eval-Faelle roh", "properties": CASE_PROPS})[1]["id"]
        r1 = api_v1.row_create(tu, dbr, {"title": "Leuchtturm Wartung Laterne"})[1]["id"]       # keine Eigenschaft gesetzt
        r2 = api_v1.row_create(tu, dbr, {"title": "Kompost Beet Mulch Anlage", "properties": {
            "Erwartet": f"{mem['m2']}/{mem['m5']}", "Veraltet": "", "Leer erwartet": False, "Mindestens eins": True,
            "Fähigkeit": "Zeitlich", "Projekt": ""}})[1]["id"]
        with db.connect() as c, c:                       # false-Kaestchen fehlen in der Praxis ganz (Schluessel entfernt)
            c.execute("UPDATE note SET props='{}' WHERE id=?", (r1,))
        e = memory.recall_eval(U, {"database_id": dbr, "gewichte": W}, tu)
        f1, f2 = {f["id"]: f for f in e["faelle"]}[r1], {f["id"]: f for f in e["faelle"]}[r2]
        ok("Zeile ganz ohne Eigenschaften: gemessen, keine IDs, Kaestchen false, Faehigkeit '-', kein Absturz",
           e["faelle_gemessen"] == 2 and f1["erwartet"] == [] and f1["faehigkeit"] == "-" and f1["gefunden"] == []
           and e["kennzahlen"]["gesamt"]["n_leer"] == 0 and e["kennzahlen"]["gesamt"]["n_erwartet"] == 1, e["kennzahlen"]["gesamt"])
        ok("2573/2587-Schreibweise = zwei IDs; leere Texte/false-Kaestchen = nichts; Mindestens eins gilt",
           f2["erwartet"] == [mem["m2"], mem["m5"]] and f2["faehigkeit"] == "Zeitlich" and f2["gefunden"] == [{"id": mem["m2"], "rang": 1}]
           and e["kennzahlen"]["gesamt"]["recall_at_k"] == 1.0, f2)

        # --- Embedding eingerichtet, aber weg -> 503; nicht eingerichtet -> Trigramme ---------------------------------
        auth.save_setting("ai_embed", {"enabled": True, "provider": "openai", "url": "http://127.0.0.1:8909/v1", "model": "fake-embed",
                                       "api_key": "", "keep_alive": "30m", "timeout": 5, "query_timeout_ms": 500, "pinned": ["127.0.0.1"]})
        memory.forget()
        memory._qcache.clear()
        time.sleep(5.4)
        sn_e = snapshot(U, ids)
        f = fail_of(memory.recall_eval, U, {"database_id": dbc}, tu)
        ok("Embedding eingerichtet, Dienst weg: 503 mit klarer Meldung, keine gemischte Messung",
           f is not None and f.status == 503 and "mbedding" in str(f) and getattr(f, "code", None) == "embed_unavailable",
           f and (f.status, str(f)))
        ok("nach dem 503: nichts veraendert", snapshot(U, ids) == sn_e)
        auth.save_setting("ai_embed", dict(auth.DEFAULTS["ai_embed"]))          # nicht eingerichtet
        memory.forget()
        memory._qcache.clear()
        time.sleep(5.4)
        e0 = memory.recall_eval(U, {"database_id": dbc}, tu)
        ok("Embedding nicht eingerichtet: Messung laeuft mit quelle trigramm (kein 503)",
           e0["quelle"] == "trigramm" and e0["quellen"] == {"trigramm": 7} and e0["modell"] is None, {k: e0[k] for k in ("quelle", "quellen", "modell")})

        # --- 400er -----------------------------------------------------------------------------------------------
        for name, a, st in (("Gedaechtnis-DB als Quelle", {"database_id": dbm}, 400),
                            ("unbekannte DB", {"database_id": 999999999}, 400),
                            ("ID fehlt", {}, 400), ("ID bool", {"database_id": True}, 400), ("ID Text", {"database_id": "x"}, 400),
                            ("unbekanntes Gewicht", {"database_id": dbc, "gewichte": {"quatsch": 1}}, 400),
                            ("Gewicht kein Zahlenwert", {"database_id": dbc, "gewichte": {"rel": "hoch"}}, 400),
                            ("Gewicht bool", {"database_id": dbc, "gewichte": {"rel": True}}, 400),
                            ("Gewicht NaN", {"database_id": dbc, "gewichte": {"rel": float("nan")}}, 400),
                            ("gewichte kein Objekt", {"database_id": dbc, "gewichte": [1]}, 400),
                            ("limit 0", {"database_id": dbc, "limit": 0}, 400), ("limit 11", {"database_id": dbc, "limit": 11}, 400),
                            ("ohne_dauer kein bool", {"database_id": dbc, "ohne_dauer": "ja"}, 400)):
            f = fail_of(memory.recall_eval, U, a, tu)
            ok(f"400: {name}", f is not None and f.status == st, f and (f.status, str(f)))
        dbf = api_struct.database_create(tv, {"title": "Fremde Faelle", "properties": CASE_PROPS})[1]["id"]
        f = fail_of(memory.recall_eval, U, {"database_id": dbf}, tu)
        ok("400: fremde Datenbank (kein Hinweis auf ihre Existenz)", f is not None and f.status == 400, f and f.status)
        f = fail_of(memory.recall_eval, V, {"database_id": dbf}, tv)
        ok("Konto ohne Gedaechtnis-Bindung: 409", f is not None and f.status == 409, f and f.status)
        ok("nach allen Fehlern weiter unveraendert (Ring/Zaehler)", snapshot(U, ids)["props"] == sn["props"], None)

        # --- MCP-Anbindung ---------------------------------------------------------------------------------------
        def tools_of(scopes):
            tk = apitok.Tok(1, U, "x", "sga_x", scopes, None, None)
            r = mcp.handle(tk, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
            return [x["name"] for x in r["result"]["tools"]]
        _mem = tools_of(["mcp", "memory"])
        _nach = _mem[_mem.index("recall_eval") + 1:] if "recall_eval" in _mem else None
        ok("tools/list: recall_eval nur mit Bereich memory, am Ende (2675: danach nur archiv_*, 3916: doppel_*)",
           "recall_eval" not in tools_of(["mcp", "read:pages"]) and _nach is not None and len(_nach) >= 1
           and all(n.startswith(("archiv_", "doppel_")) for n in _nach), _mem)
        tk = apitok.Tok(3, U, "x", "sga_x", ["mcp", "memory"], None, None)
        r = mcp.handle(tk, {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                            "params": {"name": "recall_eval", "arguments": {"database_id": dbc, "gewichte": W}}})
        txt = r["result"]["content"][0]["text"]
        m = re.search(r">\s*(\{.*\})\s*<", txt, re.S)
        ok("tools/call recall_eval: Rahmen und gleiche Kennzahlen", not r["result"].get("isError") and m
           and json.loads(m.group(1))["kennzahlen"]["gesamt"]["recall_at_k"] == 0.7, txt[:300])
        r = mcp.handle(tk, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                            "params": {"name": "recall_eval", "arguments": {"database_id": dbm}}})
        ok("tools/call mit Gedaechtnis-DB: Fehler", r["result"].get("isError") is True or "error" in r, r)
    finally:
        if sink_set:
            bus.set_sink(None)
        from saga.userdata import delete_user_data
        for u in (U, V):
            try:
                delete_user_data(u, drop_user=True)
            except Exception as ex:  # noqa: BLE001
                print("Aufraeumen:", ex)
    print(f"\nGedaechtnis-Eval {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
