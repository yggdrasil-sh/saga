"""Erzeugt tests/vectors/memory_score.json (Bugs-DB 2581, docs/MEMORY.md 4) - Referenz direkt aus der Formel, unabhaengig
von saga/memory.py. Aufruf: python3 tools/memory_score_vectors.py > tests/vectors/memory_score.json"""
import json, math
from datetime import datetime
W = {"rel": 0.55, "fresh": 0.15, "freq": 0.10, "imp": 0.20, "proj": 0.10, "rel_min": 0.45, "rel_min_trgm": 0.25,
     "score_min": 0.35, "half_life_days": 30, "spec_min": 0.15, "spec_full": 0.25, "rel_gap": 0.10,
     "dauer_max": 0.0, "spec_abzug": 0.5, "dauer_half_life_days": 14, "dauer_ein_min": 5, "dauer_notbremse": 0.20,
     "dauer_q_frei": 3, "dauer_q_voll": 12, "dauer_notbremse_nutzen": 0.10, "dauer_rel_frei": 0.75,
     "dauer_bester_frei": 1, "enth_score": 0.0, "enth_rel": 0.52, "enth_spec": 0.0,
     "ersetzt_faktor": 0.6, "beleg_faktor": 0.7, "ablauf_bonus": 0.15, "ablauf_frisch": 1.0, "ersetzt_rel_min": 0.0}
# 2679: spec (rel - Mittel der Frage) und dauer (Abzug) kommen als Eingabe; ohne spec gilt die Formel wie bisher
NOW = 1795000000.0          # 2026-11-17T...Z
def ts(s):
    if s is None: return None
    s = s.split("/")[-1]
    if len(s) == 10:
        return datetime.fromisoformat(s + "T00:00:00+00:00").timestamp()
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
def calc(c, w):
    ref = [x for x in (c.get("last_hit"), ts(c.get("letzter_abruf")), ts(c.get("datum"))) if x is not None]
    ref = max(ref) if ref else c["created"]
    dt = max(0.0, c["now"] - ref)
    fresh = 0.5 ** (dt / (w["half_life_days"] * 86400))
    # 3123: Art "Ablauf" altert nicht (ablauf_frisch >= 0,5); Handlungssatz + Ablauf: Zuschlag; ersetzt/Beleg: Faktor auf den Score
    abl = isinstance(c.get("art"), str) and c["art"].strip().casefold() == "ablauf"
    if abl and w["ablauf_frisch"] >= 0.5:
        fresh = 1.0
    freq = min(1.0, math.log(1 + c.get("hits", 0)) / math.log(21))
    imp = 0.5 if c.get("wichtigkeit") is None else max(0.0, min(1.0, c["wichtigkeit"] / 10))
    pq, pr = c.get("projekt_q"), c.get("projekt_row")
    proj = 1.0 if pq and pr and pq.strip().casefold() == pr.strip().casefold() else 0.0
    rel = max(0.0, c["rel"])
    sp = c.get("spec")
    g = 1.0 if sp is None else max(0.0, min(1.0, sp / w["spec_full"]))
    dauer = max(0.0, min(1.0, c.get("dauer", 0.0)))
    # 2715: Spezifitaet weich - unter spec_min Abschlag k (linear bis 1 - spec_abzug bei spec <= 0), kein Tor mehr
    k = 1.0 if sp is None or sp >= w["spec_min"] else 1.0 - w["spec_abzug"] * (1.0 - max(0.0, sp) / w["spec_min"])
    score = (w["rel"]*rel + g * (w["fresh"]*fresh + w["freq"]*freq + w["imp"]*imp + w["proj"]*proj)) * k * (1 - dauer)
    if abl and c.get("handlung") and w["ablauf_bonus"] > 0:
        score += w["ablauf_bonus"]
    if c.get("ersetzt"):
        score *= w["ersetzt_faktor"]
    if c.get("beleg"):
        score *= w["beleg_faktor"]
    rmin = w["rel_min_trgm"] if c.get("quelle") == "trigramm" else w["rel_min"]
    hit = rel >= rmin and score >= w["score_min"]
    return {"rel": round(rel, 6), "fresh": round(fresh, 6), "freq": round(freq, 6), "imp": round(imp, 6), "proj": proj,
            "score": round(score, 6), "hit": hit}, score
D = 86400
base = {"now": NOW, "created": NOW - 400 * D, "hits": 0}
cases = [
 ("neu, sehr relevant, wichtig", dict(rel=0.9, last_hit=None, datum="2026-11-17", wichtigkeit=8)),
 ("alles fehlt: Anlage vor 400 Tagen, imp neutral", dict(rel=0.7)),
 ("Halbwertszeit genau 30 Tage ueber last_hit", dict(rel=0.6, last_hit=NOW - 30 * D, wichtigkeit=5)),
 ("Letzter Abruf (Spalte) juenger als last_hit zaehlt", dict(rel=0.6, last_hit=NOW - 60 * D, letzter_abruf="2026-11-16T10:00+01:00")),
 ("Datum als Zeitraum: Ende zaehlt", dict(rel=0.6, datum="2026-10-01/2026-11-10")),
 ("Datum in der Zukunft: fresh 1", dict(rel=0.5, datum="2027-01-01", wichtigkeit=6)),
 ("20 Abrufe = freq voll", dict(rel=0.5, hits=20, last_hit=NOW - 2 * D, wichtigkeit=4)),
 ("100 Abrufe begrenzt auf 1", dict(rel=0.5, hits=100, last_hit=NOW - 2 * D)),
 ("3 Abrufe", dict(rel=0.55, hits=3, last_hit=NOW - 10 * D, wichtigkeit=3)),
 ("Projekt-Bonus (Gross/Klein, Leerraum egal)", dict(rel=0.5, projekt_q=" saga ", projekt_row="Saga", wichtigkeit=3, datum="2026-11-01")),
 ("Projekt verschieden: kein Bonus", dict(rel=0.5, projekt_q="Homelab", projekt_row="Saga", wichtigkeit=3, datum="2026-11-01")),
 ("Relevanz-Tor: wichtig+frisch, aber rel 0,44", dict(rel=0.44, wichtigkeit=10, last_hit=NOW - 60, hits=20, datum="2026-11-17")),
 ("Relevanz-Tor genau 0,45: Treffer", dict(rel=0.45, wichtigkeit=10, last_hit=NOW - 60, datum="2026-11-17")),
 ("Score-Tor: rel 0,5, alt, unwichtig", dict(rel=0.5, wichtigkeit=0, datum="2025-01-01")),
 ("Score-Tor knapp darunter (0,35)", dict(rel=0.5, wichtigkeit=3, datum="2026-08-01")),
 ("Score-Tor knapp darueber (0,35)", dict(rel=0.5, wichtigkeit=3, datum="2026-08-15")),
 ("negativer Kosinus -> 0", dict(rel=-0.3, wichtigkeit=10)),
 ("Wichtigkeit > 10 begrenzt", dict(rel=0.6, wichtigkeit=14, datum="2026-11-17")),
 ("Trigramm: 0,3 ueber dem Tor 0,25", dict(rel=0.3, quelle="trigramm", wichtigkeit=10, datum="2026-11-17", hits=5)),
 ("Trigramm: 0,24 unter dem Tor", dict(rel=0.24, quelle="trigramm", wichtigkeit=10, datum="2026-11-17")),
 # 2679: Spezifitaet und Dauerbrenner
 ("spec voll (>= spec_full): Zuschlaege ganz", dict(rel=0.7, spec=0.3, wichtigkeit=8, datum="2026-11-17")),
 ("spec 0,2: Zuschlaege zu 80 %", dict(rel=0.6, spec=0.2, wichtigkeit=8, datum="2026-11-17", hits=10, projekt_q="Saga", projekt_row="Saga")),
 ("spec 0,14 knapp unter spec_min: kleiner Abschlag, bleibt Treffer (2715, vorher Tor)", dict(rel=0.5, spec=0.14, wichtigkeit=10, datum="2026-11-17", hits=20)),
 ("spec genau 0,15: kein Abschlag", dict(rel=0.6, spec=0.15, wichtigkeit=8, datum="2026-11-17")),
 ("spec negativ: keine Zuschlaege, halber Score, kein Treffer", dict(rel=0.46, spec=-0.05, wichtigkeit=10, datum="2026-11-17")),
 # 2715: weicher Faktor unter spec_min
 ("spec 0,10: Abschlag k = 0,833, Treffer", dict(rel=0.55, spec=0.10, wichtigkeit=8, datum="2026-11-17", hits=5, projekt_q="Saga", projekt_row="Saga")),
 ("spec 0,05: Abschlag k = 0,667 drueckt unter das Score-Tor", dict(rel=0.55, spec=0.05, wichtigkeit=8, datum="2026-11-17", hits=5, projekt_q="Saga", projekt_row="Saga")),
 ("spec 0: nur rel, halbiert (rel 0,9 -> 0,2475), kein Treffer", dict(rel=0.9, spec=0.0, wichtigkeit=10, datum="2026-11-17", hits=20)),
 ("Dauerbrenner-Abzug 0,3", dict(rel=0.7, spec=0.3, wichtigkeit=8, datum="2026-11-17", dauer=0.3)),
 ("Dauerbrenner-Abzug 0,5 drueckt unter das Score-Tor", dict(rel=0.5, spec=0.2, wichtigkeit=5, datum="2026-11-17", dauer=0.5)),
 # 3123: Art Ablauf (keine Frische-Abzug), Handlungssatz (Zuschlag), ersetzt / Beleg (Faktor)
 ("Ablauf, 400 Tage alt: fresh 1 (kein Altersabzug), ohne Handlungssatz kein Zuschlag", dict(rel=0.6, spec=0.2, wichtigkeit=5, art="Ablauf")),
 ("Ablauf bei Handlungssatz: Zuschlag 0,15", dict(rel=0.6, spec=0.2, wichtigkeit=5, art="Ablauf", handlung=True)),
 ("Handlungssatz, aber keine Art Ablauf: wie gewohnt (Frische zaehlt, kein Zuschlag)", dict(rel=0.6, spec=0.2, wichtigkeit=5, art="Erkenntnis", handlung=True)),
 ("Art ohne Gross/Klein und mit Leerraum: ' ablauf ' ist Ablauf", dict(rel=0.6, spec=0.2, wichtigkeit=5, art=" ablauf ", handlung=True)),
 ("Ablauf bei Handlungssatz knapp unter dem Relevanz-Tor: kein Treffer", dict(rel=0.44, spec=0.2, wichtigkeit=5, art="Ablauf", handlung=True)),
 ("ersetzt: Score mal 0,6 (aus einem Treffer wird keiner)", dict(rel=0.6, spec=0.2, wichtigkeit=8, datum="2026-11-17", ersetzt=True)),
 ("ersetzt, sehr relevant: bleibt Treffer", dict(rel=0.9, spec=0.4, wichtigkeit=10, datum="2026-11-17", hits=20, ersetzt=True)),
 ("Beleg: Score mal 0,7", dict(rel=0.7, spec=0.3, wichtigkeit=8, datum="2026-11-17", beleg=True)),
 ("ersetzt und Beleg: beide Faktoren", dict(rel=0.9, spec=0.4, wichtigkeit=10, datum="2026-11-17", hits=20, ersetzt=True, beleg=True)),
 ("ersetzter Ablauf bei Handlungssatz: Zuschlag, dann Abwertung", dict(rel=0.7, spec=0.3, wichtigkeit=5, art="Ablauf", handlung=True, ersetzt=True)),
]
out = {"note": "Bewertung Gedaechtnis (Bugs-DB 2581, docs/MEMORY.md 4) - Referenz unabhaengig von saga/memory.py; Zahlen auf 6 Stellen",
       "weights": W, "now": NOW, "cases": [], "custom": [], "rank": []}
for name, c in cases:
    cc = dict(base, **c)
    exp, _ = calc(cc, W)
    out["cases"].append({"name": name, "in": cc, "out": exp})
# eigene Gewichte
W2 = dict(W, rel=0.8, imp=0.0, half_life_days=7, score_min=0.4)
for name, c in [("eigene Gewichte: H 7 Tage, imp 0", dict(rel=0.6, last_hit=NOW - 7 * D, wichtigkeit=10))]:
    cc = dict(base, **c); exp, _ = calc(cc, W2)
    out["custom"].append({"name": name, "weights": W2, "in": cc, "out": exp})
# 3123: eigene Werte je Konto fuer die neuen Gewichte
for name, c, w3 in [
 ("eigene Gewichte: ersetzt_faktor 1 = keine Abwertung", dict(rel=0.6, spec=0.2, wichtigkeit=8, datum="2026-11-17", ersetzt=True), dict(W, ersetzt_faktor=1.0)),
 ("eigene Gewichte: ersetzt_faktor 0,3, beleg_faktor 0,5", dict(rel=0.9, spec=0.4, wichtigkeit=10, datum="2026-11-17", hits=20, ersetzt=True, beleg=True), dict(W, ersetzt_faktor=0.3, beleg_faktor=0.5)),
 ("eigene Gewichte: ablauf_bonus 0,3", dict(rel=0.6, spec=0.2, wichtigkeit=5, art="Ablauf", handlung=True), dict(W, ablauf_bonus=0.3)),
 ("eigene Gewichte: ablauf_bonus 0 = aus (kein Zuschlag)", dict(rel=0.6, spec=0.2, wichtigkeit=5, art="Ablauf", handlung=True), dict(W, ablauf_bonus=0.0)),
 ("eigene Gewichte: ablauf_frisch 0 = Ablauf altert wie jede", dict(rel=0.6, spec=0.2, wichtigkeit=5, art="Ablauf"), dict(W, ablauf_frisch=0.0)),
]:
    cc = dict(base, **c); exp, _ = calc(cc, w3)
    out["custom"].append({"name": name, "weights": w3, "in": cc, "out": exp})
# Reihenfolge, Begrenzung, Gleichstand
items = [
 dict(id=1, rel=0.80, wichtigkeit=5, datum="2026-11-10"), dict(id=2, rel=0.70, wichtigkeit=9, datum="2026-11-16"),
 dict(id=3, rel=0.95, wichtigkeit=2, datum="2025-06-01"), dict(id=4, rel=0.46, wichtigkeit=10, datum="2026-11-17", hits=20, last_hit=NOW),
 dict(id=5, rel=0.44, wichtigkeit=10, datum="2026-11-17", hits=20, last_hit=NOW), dict(id=7, rel=0.85, wichtigkeit=8, datum="2026-11-15"),
 dict(id=6, rel=0.85, wichtigkeit=8, datum="2026-11-15"), dict(id=8, rel=0.50, wichtigkeit=1, datum="2024-01-01"),
 dict(id=9, rel=0.65, wichtigkeit=6, datum="2026-11-12", projekt_row="Saga"),
]
for lim, pq in ((5, None), (3, None), (5, "Saga"), (1, None)):
    sc = []
    for it in items:
        cc = dict(base, **{k: v for k, v in it.items() if k != "id"}, projekt_q=pq)
        e, s = calc(cc, W)
        if e["hit"]: sc.append((-s, -cc["rel"], it["id"]))
    order = [x[2] for x in sorted(sc)][:lim]
    out["rank"].append({"limit": lim, "projekt": pq, "items": [dict(base, **it) for it in items], "order": order})
# 2807 B3: Nutzlos-Abzug (dauer) aus abklingenden Zaehlern ein/gen und den Abrufen des Kontos n
def malus(ein, gen, n, rel, w, titel=False, bester=False):
    if w["dauer_rel_frei"] < 1 and (titel or rel >= w["dauer_rel_frei"] or (bester and w["dauer_bester_frei"] >= 0.5)):
        return 0.0
    if ein <= 0 or ein < w["dauer_ein_min"]:
        return 0.0
    q = ein / (gen + 1)
    if w["dauer_q_voll"] > w["dauer_q_frei"]:
        fr = min(1.0, max(0.0, (q - w["dauer_q_frei"]) / (w["dauer_q_voll"] - w["dauer_q_frei"])))
    else:
        fr = 1.0 if q > w["dauer_q_frei"] else 0.0
    if n > 0 and ein / n > w["dauer_notbremse"] and gen / ein < w["dauer_notbremse_nutzen"]:
        fr = 1.0
    return round(w["dauer_max"] * fr, 6)
out["malus"] = []
WM = dict(W, dauer_max=0.25)    # 2921: Standard dauer_max 0 (aus) - die Mechanik mit eigenem dauer_max wie bis 2918
for name, c, w in [
 ("Standard dauer_max 0 (2921): kein Abzug trotz q >= q_voll", dict(ein=24, gen=1, n=1000, rel=0.6), W),
 ("unter ein_min: kein Abzug", dict(ein=4.9, gen=0, n=1000, rel=0.6), WM),
 ("q = 3 (q_frei): kein Abzug", dict(ein=9, gen=2, n=1000, rel=0.6), WM),
 ("q = 7,5: halber Weg -> dauer_max / 2", dict(ein=15, gen=1, n=1000, rel=0.6), WM),
 ("q >= q_voll: dauer_max", dict(ein=24, gen=1, n=1000, rel=0.6), WM),
 ("oft genutzt: q 1 -> kein Abzug", dict(ein=40, gen=39, n=100, rel=0.6), WM),
 ("Notbremse: 40 % der Abrufe, gen/ein 0,0625 < 0,1 -> dauer_max trotz q 5,3", dict(ein=8, gen=0.5, n=20, rel=0.6), WM),
 ("keine Notbremse (dauer_notbremse_nutzen 0,05): nur q 5,3", dict(ein=8, gen=0.5, n=20, rel=0.6), dict(WM, dauer_notbremse_nutzen=0.05)),
 ("keine Notbremse: 15 % der Abrufe -> nur q 10", dict(ein=15, gen=0.5, n=100, rel=0.6), WM),
 ("rel >= dauer_rel_frei: kein Abzug", dict(ein=80, gen=0, n=100, rel=0.75), WM),
 ("Titel-Treffer: kein Abzug", dict(ein=80, gen=0, n=100, rel=0.5, titel=True), WM),
 ("dauer_rel_frei 1: Ausnahmen aus (auch Titel)", dict(ein=80, gen=0, n=100, rel=0.99, titel=True), dict(WM, dauer_rel_frei=1)),
 ("beste rel der Frage: kein Abzug", dict(ein=80, gen=0, n=100, rel=0.5, bester=True), WM),
 ("beste rel, dauer_bester_frei 0: Abzug", dict(ein=80, gen=0, n=100, rel=0.5, bester=True), dict(WM, dauer_bester_frei=0)),
 ("beste rel, dauer_rel_frei 1: Abzug", dict(ein=80, gen=0, n=100, rel=0.5, bester=True), dict(WM, dauer_rel_frei=1)),
 ("q_voll <= q_frei: Stufe", dict(ein=10, gen=1, n=1000, rel=0.6), dict(WM, dauer_q_voll=3)),
 ("eigene Werte: dauer_max 0,3, q 4..8", dict(ein=12, gen=1, n=1000, rel=0.6), dict(WM, dauer_max=0.3, dauer_q_frei=4, dauer_q_voll=8)),
]:
    out["malus"].append({"name": name, "in": c, "weights": w, "out": malus(c["ein"], c["gen"], c["n"], c["rel"], w, c.get("titel", False),
                                                                                   c.get("bester", False))})
print(json.dumps(out, ensure_ascii=False, indent=1))
