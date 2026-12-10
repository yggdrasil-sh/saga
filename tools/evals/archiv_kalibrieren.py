#!/usr/bin/env python3
"""Kalibrierung der Archiv-Suche (2675, docs/MEMORY.md 15.5) mit einem ECHTEN Embedding-Modell - nicht im CI.

Erfundener Satz im Format der Archiv-Stuecke ("Nutzer: ...\\nAntwort: ..."), keine echten Personen, Hosts oder Adressen:
  - THEMEN: Stuecke mit Inhalt (Fehlersuche, Ports, Befehle, Rezepte, Entscheidungen), dazu FRAGEN mit erwarteten Stuecken
    (bewusst anders formuliert; einige mit seltenen Stichworten wie Ticketnummer, Port, Hostname)
  - ROUTINE: viele Alltagsstuecke wie in echten Protokollen (Begruessung, "weiter", Tests laufen lassen, Commit, Push) -
    sie machen den groessten Teil eines echten Archivs aus und duerfen nicht nach oben rutschen (Dauerbrenner)
  - LEER: Fragen ohne passendes Stueck (erwartet: nichts)
Gemessen (Bewertung = saga.memory_archiv.bewerten, Vektoren wie gespeichert als float16):
  - Kosinus relevant/irrelevant (Perzentile)
  - Vorauswahl: Anteil der Fragen, bei denen die Bit-Vorauswahl (K Kandidaten) das beste Stueck nach Kosinus enthaelt
  - trefferquote@3 (alle erwarteten unter den ersten 3), fehltreffer_leer (LEER-Fragen mit Treffer),
    routine_anteil (Anteil der gezeigten Plaetze mit Routine-Stuecken), je Raster rel_min x score_min
Endpunkt NUR aus der Umgebung UMG_EMBED_URL (Basis, z. B. http://<host>:11434; nie im Repo), Modell --model (Standard bge-m3).
Prueft vorher GET <basis>/api/tags (Ollama) - fehlt das Modell, Abbruch ohne Laden (kein pull).
Aufruf (saga-test): PYTHONPATH=. python tools/evals/archiv_kalibrieren.py [--model bge-m3] [--json /tmp/archiv-kal.json]"""
import argparse
import json
import os
import sys
import time
import urllib.request

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from saga import memory as M  # noqa: E402
from saga import memory_archiv as MA  # noqa: E402

TAG = 86400
# (id, alter_tage, text)
THEMEN = [
    (1, 3, "Nutzer: Der Kranich-Dienst startet nicht, journalctl zeigt 'address already in use'.\nAntwort: Port 48213 war noch von "
           "einer alten Instanz belegt. Mit ss -ltnp gefunden, Prozess beendet, danach startete der Dienst sauber."),
    (2, 12, "Nutzer: Warum braucht das Backup jede Nacht drei Stunden?\nAntwort: restic las wegen geaenderter Inode-Nummern nach "
            "dem Umzug alles neu ein. Mit --ignore-inode laeuft es wieder in zwanzig Minuten."),
    (3, 40, "Nutzer: Welche Variante nehmen wir fuer die Suche im Wiki?\nAntwort: Entschieden: Volltext mit tsvector 'simple' statt "
            "Trigramm, weil die Texte gemischtsprachig sind; Trigramm bleibt nur fuer Titel."),
    (4, 2, "Nutzer: Der Build auf dem Mac scheitert mit 'codesign wants to access key'.\nAntwort: Der Schluesselbund war gesperrt; "
           "security unlock-keychain vor dem Build behebt es, im CI ueber eine eigene Keychain."),
    (5, 90, "Nutzer: Rezept fuer den Rhabarberkuchen von letztem Fruehling?\nAntwort: Muerbeteig, 600 g Rhabarber, Streusel mit "
            "Zimt, 45 Minuten bei 180 Grad Umluft, vorher den Rhabarber zuckern und abtropfen lassen."),
    (6, 7, "Nutzer: Ticket 4711: Die Kalender-Synchronisierung verdoppelt Serientermine.\nAntwort: Ursache war die RECURRENCE-ID "
           "in UTC gegen lokale Zeit; Vergleich auf UTC umgestellt, Test kalender_serien ergaenzt."),
    (7, 25, "Nutzer: Wie hiess nochmal der Trick mit dem Proxy und den Websockets?\nAntwort: Im Caddyfile fehlte nichts, aber der "
            "Upstream brauchte 'flush_interval -1', sonst puffert der Proxy die Ereignisse."),
    (8, 200, "Nutzer: Wie viel Speicher hat die alte Testmaschine?\nAntwort: 16 GB RAM, eine 512-GB-SSD, die zweite Platte ist "
             "seit dem Umbau ausgebaut."),
    (9, 5, "Nutzer: Die Android-App stuerzt beim Teilen von Bildern ab.\nAntwort: FileProvider-Pfad fehlte in file_paths.xml fuer "
           "den Cache-Ordner; nach dem Eintrag klappt Teilen auch fuer grosse Bilder."),
    (10, 60, "Nutzer: Wieso ist die Migration so langsam?\nAntwort: Der Index auf note(parent_id) fehlte waehrend des Kopierens; "
             "erst Daten kopieren, dann Index anlegen spart neunzig Prozent der Zeit."),
    (11, 15, "Nutzer: Welche Lautstaerke soll der Wecker morgens haben?\nAntwort: Wir haben 35 Prozent festgelegt, am Wochenende "
             "leiser mit 20 Prozent und langsamem Anstieg ueber eine Minute."),
    (12, 30, "Nutzer: Der Zertifikatswechsel auf mondlicht.example.test ist fehlgeschlagen.\nAntwort: Die DNS-Challenge scheiterte, "
             "weil der API-Schluessel nur Lesrechte hatte. Neuer Schluessel mit Schreibrecht auf die Zone, danach ging es."),
    (13, 400, "Nutzer: Wo lagen die Messdaten vom Kolibri-Projekt?\nAntwort: In messung-kolibri.csv im Ordner daten/alt, Spalten "
              "Zeit, Temperatur, Feuchte."),
    (14, 1, "Nutzer: Wo liegen die Messdaten vom Kolibri-Projekt jetzt?\nAntwort: Umgezogen nach daten/kolibri/2026 als Parquet, "
            "die CSV ist nur noch Archiv."),
    (15, 45, "Nutzer: Was war das Problem mit den Umlauten im Export?\nAntwort: Die CSV wurde als Latin-1 geschrieben; jetzt UTF-8 "
             "mit BOM, damit die Tabellenkalkulation sie richtig oeffnet."),
]
# (frage, erwartete ids)
FRAGEN = [
    ("Welcher Port hat den Kranich-Dienst blockiert?", [1]),
    ("48213 belegt", [1]),
    ("Warum dauerte die naechtliche Sicherung so lange?", [2]),
    ("Weshalb haben wir uns gegen Trigramm fuer die Wiki-Suche entschieden?", [3]),
    ("codesign Fehler beim Bauen auf macOS", [4]),
    ("Wie backe ich den Rhabarberkuchen?", [5]),
    ("Ticket 4711", [6]),
    ("Serientermine doppelt im Kalender", [6]),
    ("Websockets hinter dem Reverse Proxy kommen verzoegert an", [7]),
    ("Absturz beim Teilen eines Fotos in der Android-App", [9]),
    ("Migration langsam, was hat geholfen?", [10]),
    ("Wecker Lautstaerke am Wochenende", [11]),
    ("mondlicht.example.test Zertifikat", [12]),
    ("Wo sind die Kolibri-Messdaten?", [14]),
    ("Umlaute kaputt im CSV-Export", [15]),
]
LEER = ["Wie heisst die Hauptstadt von Peru?", "Wann wurde der Eiffelturm gebaut?", "Was ist ein guter Name fuer eine Katze?",
        "Wie funktioniert Photosynthese?", "Empfiehl mir einen Science-Fiction-Roman", "Wie hoch ist der Mount Everest?",
        "Was kostet ein Flug nach Lissabon?", "Erklaer mir Quantenverschraenkung einfach"]
ROUTINE_MUSTER = [
    "Nutzer: Guten Morgen! wake bitte.\nAntwort: Guten Morgen! Ich bin wach, die offenen Faeden von gestern sind {x}.",
    "Nutzer: weiter\nAntwort: Mache weiter mit {x}. Die naechste Pruefung laeuft.",
    "Nutzer: Lass die Tests laufen.\nAntwort: Testreihe {x}: ALLES GRUEN, Serverfehler: 0.",
    "Nutzer: commit und push bitte\nAntwort: Commit fuer {x} angelegt, Identitaet geprueft, gepusht.",
    "Nutzer: Danke, passt so.\nAntwort: Gern! Dann ist {x} erledigt.",
    "Nutzer: Was ist der Stand?\nAntwort: Stand: {x} fertig, Pruefer laeuft noch, danach Push.",
    "Nutzer: Bitte nap, ich mache Feierabend.\nAntwort: Nickerchen gespeichert: Stimmung gut, offen ist noch {x}.",
]
ROUTINE_X = ["die Kalender-Tests", "das Logo im Lesezeichen", "die Uebersetzungen", "der Umbau der Suche", "die Android-Freigabe",
             "der Raumdisplay-Fehler", "die Doku", "das Backup-Skript", "die Migration", "das Release"]


def post(url, body, timeout=120):
    rq = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=timeout) as r:
        return json.loads(r.read())


def embed(base, model, texts):
    out = []
    for i in range(0, len(texts), 32):
        d = post(base + "/api/embed", {"model": model, "input": texts[i:i + 32], "keep_alive": "10m"})
        out.extend(d["embeddings"])
    m = np.array(out, dtype=np.float32)
    return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-9)


def pct(a, ps=(5, 25, 50, 75, 95, 99)):
    return {p: round(float(np.percentile(a, p)), 3) for p in ps} if len(a) else {}


def suche(qtext, qv, stuecke, mat16, bits, now, w, k_bin):
    """Wie saga.memory_archiv.suche, ohne Datenbank: Vorauswahl (Bits + Volltext ueber die Stichworte), Bewertung,
    Doppel (gleicher Text) und je Sitzung hoechstens 2 (hier: jedes Stueck eine Sitzung) -> ids der ersten 3."""
    from saga import memory_archiv_embed as E
    kws = M.keywords(qtext)
    rare = MA.selten(qtext)
    worte = list(dict.fromkeys(rare + kws))
    cand = set(E.vorauswahl(np.arange(len(stuecke)), bits, qv, k_bin))
    for i, (_sid, _alt, txt, _r) in enumerate(stuecke):
        low = txt.casefold()
        if any(x in low for x in worte):           # Volltext-Naeherung (tsvector 'simple' trifft ganze Woerter)
            cand.add(i)
    items = []
    for i in cand:
        sid, alt, txt, _r = stuecke[i]
        rel = float(mat16[i] @ qv)
        tor, s, g = MA.bewerten(txt, rel, rare, kws, now - alt * TAG, now, True, w)
        if tor:
            items.append((s, rel, i))
    items.sort(key=lambda x: (-x[0], -x[1], x[2]))
    out, seen = [], set()
    for s, _rel, i in items:
        if stuecke[i][2] in seen:
            continue
        seen.add(stuecke[i][2])
        out.append(i)
        if len(out) >= MA.AUTO_MAX:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="bge-m3")
    ap.add_argument("--json")
    ap.add_argument("--routine", type=int, default=300, help="Anzahl Routine-Stuecke (Standard 300 = 20 je Thema)")
    a = ap.parse_args()
    url = os.environ.get("UMG_EMBED_URL", "").strip().rstrip("/")
    if not url:
        sys.exit("UMG_EMBED_URL fehlt (Basis des Embedding-Endpunkts, nur aus der Umgebung)")
    base = url[:-3] if url.endswith("/v1") else url
    with urllib.request.urlopen(base + "/api/tags", timeout=10) as r:
        tags = [m.get("name") or m.get("model") for m in json.loads(r.read()).get("models", [])]
    if not any(t == a.model or t.split(":")[0] == a.model for t in tags):
        print(f"Modell {a.model} ist am Endpunkt nicht geladen - Kalibrierung ausgelassen (kein pull).")
        return 2
    now = time.time()
    rng = np.random.default_rng(2675)
    stuecke = [(i, alt, txt, False) for i, alt, txt in THEMEN]
    for n in range(a.routine):                     # Routine: wiederkehrend, viele fast gleich (Dauerbrenner)
        m = ROUTINE_MUSTER[n % len(ROUTINE_MUSTER)]
        x = ROUTINE_X[int(rng.integers(len(ROUTINE_X)))]
        stuecke.append((1000 + n, int(rng.integers(0, 120)), m.format(x=x), True))
    t0 = time.time()
    mat = embed(base, a.model, [s[2] for s in stuecke])
    t_s = time.time() - t0
    qs = [f for f, _e in FRAGEN] + LEER
    qm = embed(base, a.model, qs)
    mat16 = mat.astype("<f2").astype(np.float32)   # wie gespeichert
    bits = np.packbits(mat > 0, axis=1)
    out = {"modell": a.model, "dim": int(mat.shape[1]), "stuecke": len(stuecke), "routine": a.routine,
           "zeit_s": {"stuecke": round(t_s, 2)}, "start_gewichte": dict(MA.A_W)}
    idx_of = {s[0]: i for i, s in enumerate(stuecke)}
    rel_pos, rel_neg, rel_routine = [], [], []
    vor = []
    for qi, (f, exp) in enumerate(FRAGEN):
        cs = mat16 @ qm[qi]
        e_idx = [idx_of[e] for e in exp]
        rel_pos += [float(cs[i]) for i in e_idx]
        rel_neg += [float(cs[i]) for i in range(len(THEMEN)) if i not in e_idx]
        rel_routine += [float(cs[i]) for i in range(len(THEMEN), len(stuecke))]
        from saga import memory_archiv_embed as E
        best = int(np.argmax(cs))
        vor.append(best in E.vorauswahl(np.arange(len(stuecke)), bits, qm[qi], min(MA.K_BIN, max(8, len(stuecke) // 10))))
    leer_cs = [float(x) for qi in range(len(FRAGEN), len(qs)) for x in mat16 @ qm[qi]]
    out["kosinus"] = {"relevant": pct(rel_pos), "irrelevant_thema": pct(rel_neg), "routine": pct(rel_routine), "leer_fragen": pct(leer_cs)}
    out["vorauswahl_bestes_enthalten"] = round(sum(vor) / len(vor), 3)
    out["vorauswahl_k"] = min(MA.K_BIN, max(8, len(stuecke) // 10))

    def lauf(w):
        hit, mrr, leer_hits, plaetze, routine = 0, 0.0, 0, 0, 0
        for qi, (f, exp) in enumerate(FRAGEN):
            res = suche(f, qm[qi], stuecke, mat16, bits, now, w, MA.K_BIN)
            e_idx = [idx_of[e] for e in exp]
            hit += all(i in res for i in e_idx)
            mrr += next((1 / (r + 1) for r, i in enumerate(res) if i in e_idx), 0.0)
            plaetze += len(res)
            routine += sum(1 for i in res if stuecke[i][3])
        for qi in range(len(FRAGEN), len(qs)):
            res = suche(qs[qi], qm[qi], stuecke, mat16, bits, now, w, MA.K_BIN)
            leer_hits += bool(res)
            plaetze += len(res)
            routine += sum(1 for i in res if stuecke[i][3])
        return {"trefferquote_at3": round(hit / len(FRAGEN), 3), "mrr": round(mrr / len(FRAGEN), 3),
                "fehltreffer_leer": f"{leer_hits}/{len(LEER)}", "routine_anteil": round(routine / max(1, plaetze), 3)}

    out["start"] = lauf(dict(MA.A_W))
    raster = []
    for rm in (0.40, 0.45, 0.50, 0.55, 0.60, 0.65):
        for sm in (0.30, 0.35, 0.40, 0.45, 0.50):
            w = dict(MA.A_W, rel_min=rm, score_min=sm)
            raster.append(dict({"rel_min": rm, "score_min": sm}, **lauf(w)))
    out["raster"] = raster
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
