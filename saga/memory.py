"""Gedaechtnis (2.6, Bugs-DB 2581, Feature memory1; Vertrag docs/MEMORY.md): recall/remember ueber eine gebundene
Datenbank je Konto, Embeddings eines eigenen Endpunkts (Admin "ai_embed", getrennt vom Chat-Anbieter) oder Rueckfall
auf Trigramm-Aehnlichkeit, Ich-Kern als Markdown fuer Claude-Code-Hooks.

- Bindung je Konto in user_kv: memory.db, memory.core, memory.map (Spalten nach Namen), memory.weights. Nur EIGENE
  Datenbank/Seite (mem_vec.note_id ist eindeutig; geteilte Datenbanken gehoeren einer anderen Person). Saga legt nie
  Spalten oder Optionen an; die Datenbank bleibt die Quelle der Wahrheit.
- mem_vec (Migration 42): float32-Vektor (Laenge 1) je Zeile, text_hash des eingebetteten Texts, Modell; dazu die
  Abruf-Zaehler hits/last_hit (Wahrheit) und mirrored. Zeilen ohne Vektor (Rueckfall Trigramme) tragen die Zaehler mit
  model '' und leerem vec. Je Konto Zwischenspeicher im Prozess (numpy-Matrix), Abgleich ueber Anzahl/max(updated).
- Einbetten: Hintergrund-Thread (start/stop), entprellt (DEBOUNCE) ueber den bus (note.saved mit row, notes.tree,
  row.changed) - immer erst nach dem Commit eingereiht. Beim Binden/Modellwechsel/Start: Abgleich des ganzen Bestands
  (Stapel BATCH). recall bettet bis zu RECALL_FILL fehlende Zeilen zusammen mit der Frage ein.
- Bewertung exakt nach docs/MEMORY.md 4 (factors/score, Vektoren tests/vectors/memory_score.json).
- Spiegelung der Zaehler in die Spalten "Abrufe"/"Letzter Abruf": hoechstens alle MIRROR_GAP s je Zeile, als
  System-Schreibvorgang direkt in note.props (jsonb-Zusammenfuehrung nur dieser zwei Schluessel): kein rev, kein
  updated (Seitenbaum-Trigger und "zuletzt geaendert" bleiben still), keine note_version, kein bus.fire (keine Live-
  Ereignisse, keine Webhooks). Aendert eine Person die Spalten selbst (row.changed), gilt ihr Wert als Zaehlerstand.
- Netz wie der KI-Endpunkt (saga/netguard.py): nur der Host der Adresse, interne IPs nur festgehaltene, "im Heimnetz"
  gilt auch fuer https, keine Weiterleitungen. Ollama: native /api/embed mit keep_alive (kein Warmhalten ab Werk).
- Datenschutz: keine Fragen/Inhalte im Log (nur Zahlen und ein Kurz-Hash des Kontos).
REST /api/v1/memory/{core,recall,remember} (Bereich "memory"), Web /api/account/memory, Admin ueber admin.py
(/api/ai/embed...). MCP-Werkzeuge recall/remember in saga/tools.py.
Stufe 3 (Bugs-DB 2601/2603, Feature memory2, docs/MEMORY.md 11-13): Nickerchen (nap: Schnappschuss-Zeile mit Art-Option
"Schnappschuss", wake: Aufwachen), Ausschluss der Schnappschuesse aus recall/aehnlich (vor CAND_MAX), Spalte "Sensibel",
Schattenmodus Phase 1 (saga/memory_shadow.py: Verknuepfungen mem_link, Spuren mem_trace - recall-Antworten unveraendert)."""
import contextlib
import hashlib
import ipaddress
import json
import math
import os
import re
import threading
import time
import unicodedata
from collections import OrderedDict, deque
from contextlib import contextmanager
from datetime import datetime, timezone
from html import escape as html_escape
from urllib.parse import urlparse

import httpx
import numpy as np
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import auth
from db import connect as _db
from saga import ai_frame, api_v1, bus
from saga import memory_bezug as mb
from saga.api_v1 import Fail
from saga.core import CA_FILE, TZ, _api_guard, _body, _json_load, t

router = APIRouter()

FIELDS = ("inhalt", "schlagworte", "projekt", "art", "wichtigkeit", "valenz", "erregung", "datum", "letzter_abruf", "abrufe",
          "sensibel", "herkunft", "kanal")
# 2601: "schnappschuss" ist keine Spalte, sondern der Optionsname in "Art", der einen Schnappschuss kennzeichnet
MAP_KEYS = FIELDS + ("schnappschuss",)
DEFAULT_MAP = {"inhalt": "Inhalt", "schlagworte": "Schlagworte", "projekt": "Projekt", "art": "Art",
               "wichtigkeit": "Wichtigkeit", "valenz": "Valenz", "erregung": "Erregung", "datum": "Datum",
               "letzter_abruf": "Letzter Abruf", "abrufe": "Abrufe", "sensibel": "Sensibel", "herkunft": "Herkunft", "kanal": "Kanal",
               "schnappschuss": "Schnappschuss"}
TYPES = {"inhalt": ("text",), "schlagworte": ("multi_select", "text"), "projekt": ("select",), "art": ("select",),
         "wichtigkeit": ("number",), "valenz": ("number",), "erregung": ("number",), "datum": ("date",),
         "letzter_abruf": ("date",), "abrufe": ("number",), "sensibel": ("checkbox",), "herkunft": ("select",),
         "kanal": ("text",)}
# 2819: Herkunft je Erinnerung (Auswahl-Spalte "Herkunft", optional) und daraus abgeleitete Vertrauensstufe (nie gespeichert):
# eigen = Person/Marin/Assistent, fremd = Werkzeugausgabe/Webinhalt/Sub-Agent, sonst unbekannt (auch Zeilen ohne Wert und ohne
# Spalte). 3722: "Assistent" ist der neutrale Name fuer "Marin" (neue Gedaechtnisse legen nur ihn an); beide gelten gleich.
# Die Bewertung (score) kennt die Herkunft nicht. "Kanal" (Text-Spalte, optional) schreibt nur der Server beim Anlegen.
HERKUNFT = ("Person", "Marin", "Assistent", "Werkzeugausgabe", "Webinhalt", "Sub-Agent", "unbekannt")
HERKUNFT_EIGEN = ("Person", "Marin", "Assistent")
HERKUNFT_FREMD = ("Werkzeugausgabe", "Webinhalt", "Sub-Agent")
HERKUNFT_STD = "Marin"                           # Standard von remember: "Marin", wenn die Spalte die Option hat, sonst "Assistent"
HERKUNFT_GLEICH = {"Marin": ("Marin", "Assistent"), "Assistent": ("Assistent", "Marin")}      # 3722: gleichwertig, die vorhandene gilt
WEIGHTS = {"rel": 0.55, "fresh": 0.15, "freq": 0.10, "imp": 0.20, "proj": 0.10, "rel_min": 0.45, "rel_min_trgm": 0.25,
           "score_min": 0.35, "half_life_days": 30, "spec_min": 0.15, "spec_full": 0.25, "rel_gap": 0.10,
           "dauer_max": 0.0, "spec_abzug": 0.5, "dauer_half_life_days": 14, "dauer_ein_min": 5, "dauer_notbremse": 0.20,
           "dauer_q_frei": 3, "dauer_q_voll": 12, "dauer_notbremse_nutzen": 0.10, "dauer_rel_frei": 0.75,
           "dauer_bester_frei": 1, "enth_score": 0.0, "enth_rel": 0.52, "enth_spec": 0.0,
           "ersetzt_faktor": 0.6, "beleg_faktor": 0.7, "ablauf_bonus": 0.15, "ablauf_frisch": 1.0, "ersetzt_rel_min": 0.0}
# 3123 (docs/MEMORY.md 4.6): Beziehungen und Art "Ablauf". ersetzt_faktor: Score einer ersetzten Erinnerung (1 = keine
# Abwertung); beleg_faktor: Score eines Belegs unter einer Regel; ablauf_bonus: Zuschlag auf den Score einer Erinnerung der
# Art "Ablauf" bei einem Handlungssatz (0 = aus, dann auch kein Vorrang); ablauf_frisch: >= 0,5 = fuer Abloeufe zaehlt die
# Frische nicht (fresh = 1, kein Altersabzug), darunter wie jede andere Erinnerung; ersetzt_rel_min: Mindest-rel, die der
# Nachfolger zur Frage haben muss, damit die alte abgewertet und er eingeblendet wird (0 = rel_min bzw. rel_min_trgm der Suche;
# passt der Nachfolger nicht zur Frage, betrifft sie den nicht ersetzten Teil der alten). Ohne Kanten und ohne Art "Ablauf"
# aendert sich nichts am Ergebnis (bit-gleich).
# 3122: enth_rel 0,48 -> 0,52 - Goldsatz 2825 (bge-m3, Messung 3119): Enthaltung 0,50 -> 0,625, recall@5 0,78, MRR 0,78,
# Abruf 0,94 und Zeitlich 0,86 unveraendert; 0,55 kostet Treffer (recall@5 0,71). Eigene Werte je Konto gelten weiter.
# score_min 0,375 statt 0,50 (Spec F4): Kalibrierung mit bge-m3 (tools/evals/gedaechtnis_kalibrieren.py, 48 Fragen) -
# relevante Kosinuswerte liegen meist bei 0,54-0,62; mit 0,50 fand die Bewertung nur 41 % der erwarteten Erinnerungen
# unter den ersten 5, mit 0,375 95 % bei 0,17 Fehltreffern je Frage und keinem Treffer fuer Fragen ohne Erinnerung
# (das trennt das Relevanz-Tor rel_min 0,45, bestaetigt). Eigene Werte je Konto: memory.weights.
_W_RANGE = {"rel": (0, 2), "fresh": (0, 2), "freq": (0, 2), "imp": (0, 2), "proj": (0, 2), "rel_min": (0, 1),
            "rel_min_trgm": (0, 1), "score_min": (0, 1), "half_life_days": (1, 3650), "spec_min": (0, 1), "spec_full": (0.01, 1),
            "rel_gap": (0, 1), "dauer_max": (0, 1), "spec_abzug": (0, 1), "dauer_half_life_days": (1, 3650),
            "dauer_ein_min": (0, 10000), "dauer_notbremse": (0, 1), "dauer_q_frei": (0, 10000), "dauer_q_voll": (0, 10000),
            "dauer_notbremse_nutzen": (0, 1), "dauer_rel_frei": (0, 1),
            "dauer_bester_frei": (0, 1), "enth_score": (0, 1), "enth_rel": (0, 1), "enth_spec": (0, 1),
            "ersetzt_faktor": (0, 1), "beleg_faktor": (0, 1), "ablauf_bonus": (0, 1), "ablauf_frisch": (0, 1), "ersetzt_rel_min": (0, 1)}
# 2807 B3: frueher gueltige Schluessel ohne Wirkung - gespeichert/uebergeben still ignoriert statt 400 (dauer_frei: Ring-Abzug)
_W_ALT = ("dauer_frei",)
# 2679 (docs/MEMORY.md 4.2): Spezifitaet spec = rel - mittlere rel aller Zeilen fuer diese Frage (was "alle" teilen, z. B.
# "Saga", zaehlt nicht); Zuschlaege (Frische, Haeufigkeit, Wichtigkeit, Projekt) erst ab spec_full voll. 2715: statt des
# Tors spec >= spec_min ein Abschlag k (spec_k) unter spec_min; solche Treffer kommen nur, wenn kein spezifischer da ist.
# Kalibrierung 2715 (bge-m3, Satz B = 84 Erinnerungen, davon 44 Saga, 86 Fragen): Tor 2679 -> weich gestuft: Platz 1
# 84 -> 87 %, Fragen mit Treffer 90 -> 94 %, Trefferquote@5 0,86 -> 0,88, Fehltreffer 0,25 -> 0,26; Fragen ohne Erinnerung
# mit Treffer 1 -> 5 von 17 (Allerweltsfragen "in Saga ..."). Satz A unveraendert (Platz 1 92 %, Fehltreffer 0,14).
# rel_gap: Treffer mit rel unter (bester rel - rel_gap) fallen weg (1 = aus). Kalibrierung 2679 (tools/evals/
# gedaechtnis_kalibrieren.py, 48 Erinnerungen, 63 Fragen, davon 12 mit Projekt und breiten "Fundorten"): vorher Platz 1
# richtig 78 %, Fehltreffer 0,94 je Frage, Fundorte in 12 Fragen ungefragt dabei; mit spec_min 0,15 / spec_full 0,25 /
# score_min 0,35 / rel_gap 0,10: Platz 1 92 %, Fehltreffer 0,14, Fundorte in 3 Fragen (Trefferquote@5 0,94 -> 0,90).
# 2807 B3 (docs/MEMORY.md 4.5): dauerhafte, abklingende Zaehler je Zeile in mem_vec - ein_ew (gezeigt, je gezaehltem recall),
# gen_ew (genutzt, je neuer Meldung ueber recall_used), ew_at (letzte Fortschreibung); Halbwertszeit dauer_half_life_days.
# Dazu je Konto die abklingende Zahl der gezaehlten Abrufe (user_kv memory.abrufe_ew). Nutzlos-Malus (dauer_malus, ersetzt
# den Ring-Abzug von 2679): q = ein_ew / (gen_ew + 1), ab ein_ew >= dauer_ein_min linear von dauer_q_frei bis dauer_q_voll
# auf dauer_max; Notbremse: ein_ew / Abrufe > dauer_notbremse und gen_ew / ein_ew < dauer_notbremse_nutzen -> dauer_max;
# kein Abzug, wenn die Frage die Zeile ausdruecklich trifft (rel >= dauer_rel_frei oder Titel in der Frage; 1 = aus).
# Dauerbrenner in der Messung (recall_eval): ein_ew >= dauer_ein_min und ein_ew / Abrufe > dauer_notbremse.
# 2918 (docs/MEMORY.md 4.5): Einblendungen des UserPromptSubmit-Hooks (REST mit "einblendung": true oder User-Agent
# saga-hooks/...) zaehlen nicht als "gezeigt" - eigener Zaehler mem_vec.hook_ew bzw. user_kv memory.einblendungen_ew, ein_ew
# und memory.abrufe_ew bleiben unberuehrt. Uebergang: dauer_max 0,5 -> 0,25 (alte ein_ew enthalten noch Hook-Anteile, die
# erst mit der Halbwertszeit abklingen). 2921: Standard dauer_max 0 (Abzug aus), bis die Zaehler sauber sind - die Hook-
# Anteile lassen sich aus mem_trace nicht herausrechnen (keine Quelle je Spur, schwache Treffer ohne Spur); eigene Werte je
# Konto (memory.weights) gelten weiter, die Zaehler laufen weiter mit. Goldsatz 2825: 0,25 -> 0: recall@5 0,744 -> 0,778.
SPEC_N_MIN = 8                   # darunter ist der Mittelwert zu wackelig: MU_DEFAULT statt Mittel
MU_DEFAULT = 0.30                # Median irrelevanter Kosinuswerte (bge-m3, Kalibrierung)
RING = 50                        # letzte Abrufe je Konto im Speicher (recall_used: welcher Abruf, je Abruf und id einmal)
TITEL_FREI_MIN = 8               # 2807 B3: Titel-Treffer (Ausnahme vom Malus) erst ab so vielen Zeichen des Titels
USED_WINDOW = 7200               # recall_used: Treffer der letzten 2 h
KURZ_MAX = 160                   # Ueberschriften-Liste: Kurzfassung je Treffer
PROVIDERS = ("ollama", "openai")
LIMIT_MAX = 10                   # 2679: Ueberschriften - mehr Treffer, voller Inhalt nur mit voll bzw. get_page
LIMIT_DEF = 5
TEXT_MAX = 4000                  # Frage (recall), Rest abgeschnitten
ENVELOPE_SCAN = 16 * TEXT_MAX    # 2715: so viel Text wird nach Huellen durchsucht (danach erst auf TEXT_MAX gekappt)
SCHWACH_MAX = 2                  # 2701: kein echter Treffer -> hoechstens so viele schwache Kandidaten (spec > 0)
OLLAMA_NUM_CTX = max(512, min(131072, int(os.environ.get("SAGA_EMBED_NUM_CTX", "8192") or 8192)))   # 3954
EMBED_KUERZ = 2000               # 3954: ein Stueck, das der Endpunkt als Ganzes ablehnt (4xx), wird auf so viele Zeichen gekuerzt
EMBED_TEXT_MAX = 8000            # eingebetteter Text je Zeile
CONTENT_MAX = 2000               # Inhalt in der Antwort (Text-Spalten haben hoechstens 2000 Zeichen)
DETAILS_MAX = 50_000             # 2691: remember details (Markdown -> Seiteninhalt der Zeile)
DETAILS_OUT_MAX = 8000           # 2691: recall voll - Seiteninhalt (Markdown) je Treffer, Rest abgeschnitten
INHALT_LANG = 300                # 2691: remember-Hinweis "Kurzfassung in inhalt, Rest in details" ab so vielen Zeichen
TITEL_WORTE_MIN = 2              # 2691: remember-Hinweis "Titel zu allgemein" unter so vielen bedeutungstragenden Woertern
COMMON_N_MIN = 20                # 2691: haeufige Woerter erst ab so vielen Zeilen ...
COMMON_SHARE = 0.10              # ... ein Wort ist haeufig, wenn es in mindestens diesem Anteil der Zeilen steht
COMMON_TTL = 600                 # 2691: Wortindex fuer die Titel-Pruefung darf so alt sein (s), sonst neu
SIMILAR = 0.90                   # remember: "aehnlich"
CAND_MAX = 50                    # Kandidaten (nach Relevanz) fuer die Bewertung
BATCH = 32
RECALL_FILL = 8
DEBOUNCE = 2.0
MIRROR_GAP = 600.0
RATE = 60                        # recall je Token und Minute
TRGM_MIN = 0.5                   # Trigramm-Aehnlichkeit je Wort (darunter 0)
KW_MAX = 16
KEEP_RE = re.compile(r"(?:-1|0|\d{1,4}[smh]?)")


def _uh(uid):
    """Kurz-Hash eines Kontos fuers Log (kein Name)."""
    return hashlib.sha256(str(uid).encode()).hexdigest()[:8]


# --- Bewertung (docs/MEMORY.md 4) ----------------------------------------------------------------------------------
def ts_of(v):
    """Datumswert einer Eigenschaft -> Zeitstempel (Tag = 00:00 UTC, Zeitraum -> Ende) oder None."""
    if not isinstance(v, str) or not v.strip():
        return None
    s = v.strip().split("/")[-1].strip()
    try:
        if len(s) == 10:
            return datetime.fromisoformat(s + "T00:00:00+00:00").timestamp()
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        return None


def weights(raw=None):
    """Gespeicherte Abweichungen -> volle Gewichte/Schwellen (Unbekanntes/Ungueltiges faellt weg)."""
    w = dict(WEIGHTS)
    for k, v in (raw or {}).items() if isinstance(raw, dict) else ():
        if k in _W_RANGE and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
            lo, hi = _W_RANGE[k]
            if lo <= v <= hi:
                w[k] = float(v)
    return w


def factors(rel, now, created, hits=0, last_hit=None, letzter_abruf=None, datum=None, wichtigkeit=None,
            projekt_q=None, projekt_row=None, w=None, spec=None, dauer=0.0, art=None, handlung=False, ersetzt=False, beleg=False):
    """Faktoren einer Zeile (alle 0..1; spec = rel - Mittel der Frage, kann negativ sein; None = ohne Spezifitaet).
    3123: art "Ablauf" -> fresh 1 (ablauf_frisch); handlung + Ablauf -> "ablauf" (Zuschlag); ersetzt/beleg -> Abwertung im score."""
    w = w or WEIGHTS
    ref = [x for x in (last_hit, ts_of(letzter_abruf), ts_of(datum)) if x is not None]
    ref = max(ref) if ref else (created or now)
    dt = max(0.0, now - ref)
    fresh = 0.5 ** (dt / (float(w["half_life_days"]) * 86400))
    abl = mb.ist_ablauf(art)
    if abl and w.get("ablauf_frisch", 1.0) >= 0.5:
        fresh = 1.0                              # 3123: Abloeufe altern nicht
    freq = min(1.0, math.log(1 + max(0, int(hits or 0))) / math.log(21))
    try:
        imp = 0.5 if wichtigkeit is None else max(0.0, min(1.0, float(wichtigkeit) / 10))
    except (TypeError, ValueError):
        imp = 0.5
    pq = projekt_q.strip().casefold() if isinstance(projekt_q, str) else ""
    pr = projekt_row.strip().casefold() if isinstance(projekt_row, str) else ""
    proj = 1.0 if pq and pq == pr else 0.0
    f = {"rel": max(0.0, float(rel)), "fresh": fresh, "freq": freq, "imp": imp, "proj": proj}
    if spec is not None:
        f["spec"] = float(spec)
    if dauer:
        f["dauer"] = max(0.0, min(1.0, float(dauer)))
    if abl and handlung and w.get("ablauf_bonus", 0.0) > 0:
        f["ablauf"] = 1.0
    if ersetzt:
        f["ersetzt"] = 1.0
    if beleg:
        f["beleg"] = 1.0
    return f


def spec_k(sp, w=None):
    """2715: weicher Spezifitaets-Faktor statt Tor - 1 ab spec_min, darunter linear bis (1 - spec_abzug) bei spec <= 0."""
    w = w or WEIGHTS
    if sp is None or sp >= w["spec_min"]:
        return 1.0
    frac = max(0.0, sp) / w["spec_min"] if w["spec_min"] > 0 else 0.0
    return 1.0 - w["spec_abzug"] * (1.0 - frac)


def score(f, w=None):
    """2679/2715: score = (rel*w_rel + g*Zuschlaege) * k * (1 - dauer), g = clamp(spec / spec_full, 0, 1), k = spec_k(spec)
    (ohne spec: g = k = 1). 3123: + ablauf_bonus (Handlungssatz, Art Ablauf), dann * ersetzt_faktor / * beleg_faktor."""
    w = w or WEIGHTS
    bonus = sum(f[k] * w[k] for k in ("fresh", "freq", "imp", "proj"))
    sp = f.get("spec")
    g = 1.0 if sp is None else max(0.0, min(1.0, sp / w["spec_full"]))
    s = (f["rel"] * w["rel"] + g * bonus) * spec_k(sp, w) * (1.0 - f.get("dauer", 0.0))
    if f.get("ablauf"):                          # 3123: Handlungssatz - Zuschlag fuer Abloeufe, dann die Abwertungen
        s += w["ablauf_bonus"]
    if f.get("ersetzt"):
        s *= w["ersetzt_faktor"]
    if f.get("beleg"):
        s *= w["beleg_faktor"]
    return s


def is_hit(f, s, w=None, quelle="embeddings"):
    """2715: Relevanz- und Score-Tor; die Spezifitaet wirkt nur noch ueber den Score (kein eigenes Tor mehr)."""
    w = w or WEIGHTS
    return f["rel"] >= (w["rel_min_trgm"] if quelle == "trigramm" else w["rel_min"]) and s >= w["score_min"]


def enthaelt_sich(items, w=None):
    """2914: True, wenn kein Treffer (score, rel, id, f, ...) "wirklich passt": ueberschreitet keiner die jeweilige Schwelle
    (0 = aus) - enth_score (Score), enth_rel (rel) oder enth_spec (Spezifitaet = Abstand zum Mittel der Frage), gilt die Frage
    als ohne passende Erinnerung. Leere Liste -> False (es gibt nichts zu verwerfen)."""
    w = w or WEIGHTS
    if not items:
        return False
    best_sp = max((it[3]["spec"] for it in items if it[3].get("spec") is not None), default=None)
    return bool((w["enth_score"] and max(it[0] for it in items) < w["enth_score"])
                or (w["enth_rel"] and max(it[3]["rel"] for it in items) < w["enth_rel"])
                or (w["enth_spec"] and best_sp is not None and best_sp < w["enth_spec"]))


def rank(items, limit):
    """[(score, rel, id, ...)] -> beste limit: score ab, rel ab, id auf."""
    return sorted(items, key=lambda x: (-x[0], -x[1], x[2]))[:limit]


# --- Bindung und Spalten ---------------------------------------------------------------------------------------------
_bound = {}                      # uid -> db-ID (fuer die bus-Zuhoerer; Wahrheit bleibt user_kv)
_bound_lock = threading.Lock()
_bound_loaded = [False]


def _kv(c, uid):
    return {k: v for k, v in c.execute("SELECT k, v FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (uid,)).fetchall()}


def _int_or_none(v):
    try:
        i = int(v)
        return i if 0 < i < 2 ** 63 else None
    except (TypeError, ValueError):
        return None


def binding(uid, c=None):
    """-> {db, core, map (voll), map_raw, weights (voll), weights_raw}."""
    if c is None:
        with _db() as c2:
            return binding(uid, c2)
    kv = _kv(c, uid)
    mraw = _json_load(kv.get("memory.map"), {})
    wraw = _json_load(kv.get("memory.weights"), {})
    mp = dict(DEFAULT_MAP)
    mp.update({k: str(v)[:100] for k, v in mraw.items() if k in MAP_KEYS and isinstance(v, str) and v.strip()})
    try:
        sh = float(kv.get("memory.shadow")) if kv.get("memory.shadow") else None
    except ValueError:
        sh = None
    return {"db": _int_or_none(kv.get("memory.db")), "core": _int_or_none(kv.get("memory.core")), "map": mp, "map_raw": mraw,
            "weights": weights(wraw), "weights_raw": wraw, "shadow": sh if sh and math.isfinite(sh) else None,
            "required": required_of(_json_load(kv.get("memory.required"), []))}


def required_of(v):
    """2626: memory.required (JSON-Liste) -> Pflichtfelder fuer remember in fester Reihenfolge (REMEMBER_HINT). Fehlt der
    Schluessel oder ist er kaputt: [] = nichts Pflicht (ab Werk)."""
    if not isinstance(v, list):
        return []
    return [f for f in REMEMBER_HINT if f in v]


def _load_bound(c=None):
    if _bound_loaded[0]:
        return
    try:
        with _db() if c is None else contextlib.nullcontext(c) as c:
            rows = c.execute("SELECT uid, v FROM user_kv WHERE k='memory.db'").fetchall()
    except Exception:  # noqa: BLE001 - Datenbank (noch) nicht da
        return
    with _bound_lock:
        for uid, v in rows:
            if _int_or_none(v):
                _bound[uid] = _int_or_none(v)
        _bound_loaded[0] = True


def bound_uids():
    _load_bound()
    with _bound_lock:
        return dict(_bound)


def columns(schema, mp):
    """Schema + Zuordnung -> {feld: eigenschaft|None}, {feld: info}."""
    props = [p for p in (schema or {}).get("props") or [] if isinstance(p, dict)]
    cols, info = {}, {}
    for f in FIELDS:
        name = mp.get(f) or DEFAULT_MAP[f]
        low = name.strip().casefold()
        p = next((x for x in props if str(x.get("name") or "").strip().casefold() == low), None)
        ok = bool(p) and p.get("type") in TYPES[f]
        cols[f] = p if ok else None
        info[f] = {"name": name, "found": bool(p), "type": p.get("type") if p else None, "ok": ok}
    return cols, info


def herkunft_name(v):
    """Optionsname -> kanonischer Herkunftswert (Gross/Klein egal); alles andere (leer, fremde Option) = "unbekannt"."""
    low = str(v or "").strip().casefold()
    return next((h for h in HERKUNFT if h.casefold() == low), "unbekannt")


def vertrauen(h):
    """2819: Herkunft -> Vertrauensstufe eigen | fremd | unbekannt (abgeleitet, nie gespeichert)."""
    h = herkunft_name(h)
    return "eigen" if h in HERKUNFT_EIGEN else "fremd" if h in HERKUNFT_FREMD else "unbekannt"


def _opt_name(p, v):
    for o in p.get("options") or []:
        if isinstance(o, dict) and o.get("id") == v:
            return o.get("name") or ""
    return None


def _num(v):
    if isinstance(v, bool) or v is None:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def fields_of(cols, title, props):
    """Zeile -> Werte nach Feld (Auswahl als Optionsname)."""
    props = props if isinstance(props, dict) else {}

    def val(f):
        p = cols.get(f)
        return props.get(p["id"]) if p else None
    tags = val("schlagworte")
    if cols.get("schlagworte") and cols["schlagworte"].get("type") == "text":
        tags = [x.strip() for x in str(tags or "").split(",") if x.strip()]
    else:
        tags = [n for n in (_opt_name(cols["schlagworte"], x) for x in tags) if n] if isinstance(tags, list) and cols.get("schlagworte") else []
    out = {"titel": str(title or ""), "inhalt": str(val("inhalt") or ""), "schlagworte": tags,
           "projekt": _opt_name(cols["projekt"], val("projekt")) if cols.get("projekt") and val("projekt") else None,
           "art": _opt_name(cols["art"], val("art")) if cols.get("art") and val("art") else None}
    for f in ("wichtigkeit", "valenz", "erregung", "abrufe"):
        out[f] = _num(val(f))
    for f in ("datum", "letzter_abruf"):
        v = val(f)
        out[f] = v if isinstance(v, str) else None
    out["sensibel"] = val("sensibel") is True
    out["herkunft"] = herkunft_name(_opt_name(cols["herkunft"], val("herkunft")) if cols.get("herkunft") and val("herkunft") else None)
    out["kanal"] = str(val("kanal") or "") if cols.get("kanal") else ""
    return out


def page_text(fmt, body):
    """2691: Seiteninhalt einer Zeile als Klartext (Bloecke -> Text wie Suche/Vorschau), gekappt auf EMBED_TEXT_MAX."""
    if not body:
        return ""
    from saga.notes import _note_text
    return _note_text(fmt, body)[:EMBED_TEXT_MAX].strip()


def embed_text(f):
    """Titel, Inhalt, Schlagworte, Projekt und (2691) Seiteninhalt - leere Teile entfallen, hoechstens EMBED_TEXT_MAX."""
    parts = [f["titel"].strip(), f["inhalt"].strip(), ", ".join(f["schlagworte"]), (f["projekt"] or "").strip(),
             (f.get("seite") or "").strip()]
    return "\n".join(p for p in parts if p)[:EMBED_TEXT_MAX]


def text_hash(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def _db_state(c, uid, dbid):
    """Gebundene Datenbank -> (schema, title) oder None (weg, Papierkorb, nicht eigene)."""
    r = c.execute("SELECT schema, title FROM note WHERE id=? AND uid=? AND kind='database' AND deleted_at IS NULL", (dbid, uid)).fetchone()
    return (_json_load(r[0], {"props": []}), r[1] or "") if r else None


_ROWS_SQL = ("SELECT id, title, props, created FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND archived IS NULL "
             "AND is_template=0")
_ROWS_BODY_SQL = _ROWS_SQL.replace("props, created", "props, created, format, body", 1)     # 2691: mit Seiteninhalt


# --- Embedding-Endpunkt ------------------------------------------------------------------------------------------------
class EmbedError(Exception):
    def __init__(self, code, msg=""):
        super().__init__(msg or code)
        self.code = code


def ecfg():
    return dict(auth.DEFAULTS["ai_embed"], **(auth.settings().get("ai_embed") or {}))


def configured(c=None):
    c = c if c is not None else ecfg()
    return bool(c.get("enabled") and c.get("url") and c.get("model") and c.get("provider") in PROVIDERS)


def model_key(c=None):
    """Kennung der Vektoren (anderes Modell/Anbieter/Adresse = neu rechnen)."""
    c = c if c is not None else ecfg()
    return str(c.get("model") or "")[:200] if configured(c) else ""


def norm_url(url, provider):
    from saga import ai
    u = str(url or "").strip().rstrip("/")
    suf = ("/api/embed", "/api/embeddings", "/api", "/v1") if provider == "ollama" else ("/embeddings",)
    for s in suf:
        if u.endswith(s):
            u = u[: -len(s)]
            break
    return ai.norm_url(u, "openai")


def _ipn(ip):
    try:
        a = ipaddress.ip_address(str(ip).split("%")[0])
    except ValueError:
        return ""
    return str(a.ipv4_mapped) if getattr(a, "ipv4_mapped", None) else str(a)


def where(c=None):
    """home (alle festgehaltenen IPs privat) | internet | None."""
    from saga import ai_saga
    c = c if c is not None else ecfg()
    pins = [x for x in c.get("pinned") or [] if x]
    if not c.get("url") or not pins:
        return None
    return "home" if ai_saga.home_ips(pins) and not ai_saga.left_home(c) else "internet"


def ip_checker(c):
    """Wie saga.ai.ip_checker (Bugs-DB 2494): nur der Host der Adresse; http oder "im Heimnetz" -> nur festgehaltene,
    interne IPs; sonst oeffentliche oder festgehaltene. Loest ein Heimnetz-Name oeffentlich auf: Markierung left_home in
    der Einstellung ai_embed (ai_saga.mark_left_home) -> where() sagt "internet", bis der Admin neu speichert."""
    from saga import ai_saga
    from saga.netguard import is_public
    pu = urlparse(c.get("url") or "")
    host, plain = (pu.hostname or "").lower(), pu.scheme == "http"
    pinned = {_ipn(x) for x in c.get("pinned") or []}
    home = ai_saga.home_ips(pinned)

    def ok(ip, h, _port):
        if not host or str(h or "").lower().strip("[]") != host.strip("[]"):
            return False
        if home and not ai_saga.home_ips([_ipn(ip) or ip]):
            ai_saga.mark_left_home(c, _ipn(ip) or ip, key="ai_embed")     # Admin-Hinweis "im Internet" (wie beim KI-Endpunkt)
            return False
        if plain or home:
            return _ipn(ip) in pinned and not is_public(ip)
        return is_public(ip) or _ipn(ip) in pinned
    return ok


_clients = {}
_clients_lock = threading.Lock()


def _verify():
    import os
    import ssl
    try:
        return ssl.create_default_context(cafile=CA_FILE) if os.path.isfile(CA_FILE) else True
    except (OSError, ssl.SSLError):
        return True


def _client(c):
    from saga.netguard import guarded_client
    key = json.dumps([c.get("url"), sorted(c.get("pinned") or [])])
    with _clients_lock:
        cl = _clients.get(key)
        if cl is None:
            for old in _clients.values():
                try:
                    old.close()
                except Exception:  # noqa: BLE001
                    pass
            _clients.clear()
            cl = guarded_client(ip_checker(c), transport_kw={"verify": _verify()}, follow_redirects=False,
                                timeout=httpx.Timeout(10.0))
            _clients[key] = cl
        return cl


_EPOOL = [None]
_EPOOL_LOCK = threading.Lock()
EMBED_WORKERS = 4                # gleichzeitige Aufrufe des Endpunkts (alle Konten); wer laenger wartet, faellt unter die Frist


def embed(texts, c=None, timeout=None):
    """Texte -> float32-Matrix (n x dim, Zeilen Laenge 1). EmbedError bei jedem Problem. timeout = GESAMTFRIST in s
    (Verbindung, Senden, Antwort zusammen; httpx begrenzt nur je Lesevorgang): der Aufruf laeuft in einem eigenen Thread,
    nach der Frist -> EmbedError("timeout"); der Thread endet spaetestens eine Frist nach seinem Beginn (netguard.frist)."""
    import concurrent.futures
    c = c if c is not None else ecfg()
    if not configured(c):
        raise EmbedError("not_configured")
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    tmo = float(timeout if timeout is not None else max(2, min(120, int(c.get("timeout") or 15))))
    with _EPOOL_LOCK:
        if _EPOOL[0] is None:
            _EPOOL[0] = concurrent.futures.ThreadPoolExecutor(EMBED_WORKERS, thread_name_prefix="gedaechtnis-embed")
        pool = _EPOOL[0]
    fut = pool.submit(_embed_http, list(texts), c, tmo)
    try:
        return fut.result(timeout=tmo)
    except concurrent.futures.TimeoutError:
        fut.cancel()
        raise EmbedError("timeout")


def _embed_http(texts, c, tmo):
    c = c if c is not None else ecfg()
    base = c["url"].rstrip("/")
    h = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": "Saga"}
    if c.get("api_key"):
        h["Authorization"] = "Bearer " + c["api_key"]
    texts = [ai_frame.ohne_werte(x) for x in texts]               # 4237: Token in Adressen gehen an kein Modell
    if c.get("provider") == "ollama":
        url, body = base + "/api/embed", {"model": c["model"], "input": list(texts), "truncate": True}
        # 3954: Ollama laesst den Text sonst nicht in EINEN Batch (num_batch klein) und antwortet 413 trotz truncate;
        # num_ctx + num_batch = Kontextlaenge des Modells (bge-m3: 8192) behebt das. options kennt /api/embed seit 0.3.
        body["options"] = {"num_ctx": OLLAMA_NUM_CTX, "num_batch": OLLAMA_NUM_CTX}
        ka = str(c.get("keep_alive") or "").strip()
        if ka and KEEP_RE.fullmatch(ka):
            body["keep_alive"] = int(ka) if ka.lstrip("-").isdigit() else ka
    else:
        url, body = base + "/embeddings", {"model": c["model"], "input": list(texts)}
    from saga.netguard import frist
    try:
        with frist(tmo):             # 2586: auch ein troepfelnder Endpunkt gibt den Platz nach der Frist frei
            r = _client(c).post(url, json=body, headers=h, timeout=httpx.Timeout(tmo, connect=min(tmo, 5.0)))
    except httpx.TimeoutException:
        raise EmbedError("timeout")
    except httpx.HTTPError as ex:
        from saga.netguard import Blocked
        raise EmbedError("blocked" if isinstance(ex.__cause__, Blocked) or isinstance(ex, Blocked) else "unreachable")
    if r.status_code in (301, 302, 303, 307, 308):
        raise EmbedError("redirect")
    if r.status_code != 200:
        raise EmbedError("http", str(r.status_code))
    if len(r.content) > 256 * 1024 * 1024:
        raise EmbedError("bad_response")
    try:
        d = r.json()
        if c.get("provider") == "ollama":
            vecs = d["embeddings"]
        else:
            data = sorted(d["data"], key=lambda x: int(x.get("index", 0)))
            vecs = [x["embedding"] for x in data]
        m = np.asarray(vecs, dtype=np.float32)
    except (ValueError, KeyError, TypeError):
        raise EmbedError("bad_response")
    if m.ndim != 2 or m.shape[0] != len(texts) or not 8 <= m.shape[1] <= 8192 or not np.isfinite(m).all():
        raise EmbedError("bad_response")
    n = np.linalg.norm(m, axis=1, keepdims=True)
    n[n == 0] = 1.0
    return (m / n).astype(np.float32)


def abgelehnt_vom_endpunkt(ex):
    """HTTP 400/413/422: der Endpunkt lehnt diesen Text ab (nicht: nicht erreichbar, Zeitlimit, 5xx, 401 ...)."""
    return ex.code == "http" and str(ex) in ("400", "413", "422")


def embed_tolerant(texts, c=None, timeout=None, abgelehnt=None):
    """3954: wie embed(), aber ein einzelnes Stueck, das der Endpunkt ablehnt (HTTP 400/413/422), blockiert nicht den Stapel:
    der Stapel wird halbiert, ein einzelnes Stueck auf EMBED_KUERZ Zeichen gekuerzt, scheitert auch das -> None.
    -> (Liste: normierter Vektor oder None je Text, Anzahl gekuerzt). Netz-/Dienstfehler (unreachable, timeout, 5xx, 401 ...)
    gehen als EmbedError durch (nichts wird uebersprungen). Lehnt der Endpunkt jeden Text eines Stapels ab (>= 3), geht der
    Fehler durch: dann liegt es am Endpunkt, nicht an den Stuecken. Bleibt ein kleinerer Stapel ganz ohne Vektor, steht
    die Ablehnung in abgelehnt (3957)."""
    texts = list(texts)
    out = [None] * len(texts)
    kuerz = [0]
    first = [None]

    lokal = abgelehnt_vom_endpunkt

    def go(idx):
        try:
            m = embed([texts[i] for i in idx], c, timeout=timeout)
        except EmbedError as ex:
            if not lokal(ex):
                raise
            first[0] = first[0] or ex
            if len(idx) > 1:
                h = len(idx) // 2
                go(idx[:h])
                go(idx[h:])
                return
            t = texts[idx[0]]
            if len(t) > EMBED_KUERZ:
                try:
                    out[idx[0]] = embed([t[:EMBED_KUERZ]], c, timeout=timeout)[0]
                    kuerz[0] += 1
                except EmbedError as e2:
                    if not lokal(e2):
                        raise
            return
        for i, v in zip(idx, m):
            out[i] = v

    go(list(range(len(texts))))
    if all(v is None for v in out) and first[0] is not None:
        if len(texts) >= 3:
            raise first[0]
        if abgelehnt is not None:
            abgelehnt.append(first[0])
    return out, kuerz[0]


_qcache = OrderedDict()          # (modell, text) -> Vektor der Frage
_qlock = threading.Lock()


def _qget(key):
    with _qlock:
        v = _qcache.get(key)
        if v is not None:
            _qcache.move_to_end(key)
        return v


def _qput(key, v):
    with _qlock:
        _qcache[key] = v
        while len(_qcache) > 256:
            _qcache.popitem(last=False)


# --- Zwischenspeicher je Konto -----------------------------------------------------------------------------------------
class _Vecs:
    __slots__ = ("model", "ids", "mat", "stamp")

    def __init__(self, model, ids, mat, stamp):
        self.model, self.ids, self.mat, self.stamp = model, ids, mat, stamp

    def nbytes(self):
        return int(self.mat.nbytes + self.ids.nbytes)


_vcache = OrderedDict()          # uid -> _Vecs, zuletzt benutzt hinten (LRU)
_vlock = threading.Lock()
# Obergrenze aller Vektor-Zwischenspeicher im Prozess: SAGA_MEMORY_CACHE_MB (Standard 256). 5 000 Erinnerungen x 1024 Dim.
# = 20 MB je Konto -> etwa ein Dutzend grosse Gedaechtnisse oder eines mit ~60 000 Eintraegen. Verdraengt wird das am
# laengsten unbenutzte Konto; das kostet beim naechsten recall nur ein Nachladen (~130 ms bei 5 000). Das gerade geladene
# Konto bleibt immer (auch wenn es allein groesser ist). Trigramm-Indizes: hoechstens WCACHE_MAX Konten.
CACHE_MAX = max(16, int(__import__("os").environ.get("SAGA_MEMORY_CACHE_MB", "256") or 256)) * 1024 * 1024
WCACHE_MAX = 64


def _vput(uid, v):
    from saga import memory_shadow
    links = memory_shadow.cache_bytes()     # 2617: Links zaehlen mit; VOR _vlock (graph_of sperrt in der anderen Reihenfolge)
    with _vlock:
        _vcache[uid] = v
        _vcache.move_to_end(uid)
        total = links + sum(x.nbytes() for x in _vcache.values())
        while total > CACHE_MAX and len(_vcache) > 1:
            _old, x = _vcache.popitem(last=False)
            total -= x.nbytes()


def cache_total():
    with _vlock:
        return sum(x.nbytes() for x in _vcache.values()), set(_vcache)


def _stamp(c, uid, model):
    r = c.execute("SELECT count(*), COALESCE(max(updated), 0) FROM mem_vec WHERE uid=? AND model=? AND dim>0", (uid, model)).fetchone()
    return (int(r[0]), float(r[1]))


def vectors(c, uid, model):
    """Vektoren des Kontos (aus dem Speicher; neu geladen, wenn sich mem_vec geaendert hat)."""
    st = _stamp(c, uid, model)
    with _vlock:
        v = _vcache.get(uid)
        if v is not None and v.model == model and v.stamp == st:
            _vcache.move_to_end(uid)
            return v
    rows = c.execute("SELECT note_id, dim, vec FROM mem_vec WHERE uid=? AND model=? AND dim>0 ORDER BY note_id", (uid, model)).fetchall()
    dims = {r[1] for r in rows}
    if len(dims) > 1:                    # gemischte Dimensionen (Modell gleich benannt, aber anders): nur die haeufigste
        best = max(dims, key=lambda d: sum(1 for r in rows if r[1] == d))
        rows = [r for r in rows if r[1] == best]
    dim = rows[0][1] if rows else 0
    mat = np.empty((len(rows), dim), dtype=np.float32)
    for i, r in enumerate(rows):
        mat[i] = np.frombuffer(bytes(r[2]), dtype="<f4")
    v = _Vecs(model, np.array([r[0] for r in rows], dtype=np.int64), mat, st)
    _vput(uid, v)
    return v


def cache_bytes(uid):
    with _vlock:
        v = _vcache.get(uid)
    return v.nbytes() if v is not None else 0


def forget(uid=None):
    with _vlock:
        if uid is None:
            _vcache.clear()
        else:
            _vcache.pop(uid, None)
    with _wlock:
        if uid is None:
            _wcache.clear()
        else:
            _wcache.pop(uid, None)


# --- Trigramme (Rueckfall) -----------------------------------------------------------------------------------------
_STOP = set("""aber alle allem allen aller alles als also am an ander andere anderem anderen anderer anderes auch auf aus bei
bin bis bist da damit dann das dass dein deine dem den denn der des dessen dich die dies diese diesem diesen dieser dieses
dir doch dort du durch ein eine einem einen einer eines er es etwas euch euer für hab habe haben hat hatte hier hin ich ihm
ihn ihr ihre im in ist ja jede jedem jeden jeder jedes jetzt kann kein keine man mein meine mich mir mit muss nach nicht
nichts noch nun nur ob oder ohne sehr sein seine sich sie sind so solche soll sondern sonst über um und uns unser unter
viel vom von vor war waren warum was weil welche wenn wer werde werden wie wieder will wir wird wo wurde zu zum zur zwar
the and for with that this from have has was were are you your what which when where who how why not but can could
would should about into over than then them they their there these those its our out also just like some any all""".split())
_WORD = re.compile(r"[^\W_]+", re.U)


def words(s):
    s = unicodedata.normalize("NFKC", str(s or "")).casefold()
    return [w for w in _WORD.findall(s) if len(w) >= 3]


def trigrams(w):
    p = "  " + w + " "
    return frozenset(p[i:i + 3] for i in range(len(p) - 2))


# 3986: Schwaerzungsmarken (auch am Ende abgeschnitten: [GEHEIM:w, [GEHE, [Dat) - keine Stichworte (keywords, Archiv selten)
_GEHEIM_MARKE = re.compile(r"\[GEHEIM:[a-z]+\]|\[Daten\]|\[G(?:E(?:H(?:E(?:I(?:M(?::[a-z]*)?)?)?)?)?)?$|\[D(?:a(?:t(?:e(?:n)?)?)?)?$")


def ohne_marken(text):
    return _GEHEIM_MARKE.sub(" ", text or "")


def keywords(q):
    out = []
    for w in words(ohne_marken(q)):        # 3986: Schwaerzungsmarken sind keine Stichworte
        if w not in _STOP and w not in out:
            out.append(w)
    return out[:KW_MAX]


class _Words:
    __slots__ = ("ids", "word_rows", "tri_words", "wtri", "stamp", "pos", "built")


_wcache = OrderedDict()
_wlock = threading.Lock()


def _rows_stamp(c, uid, dbid):
    r = c.execute("SELECT count(*), COALESCE(max(updated), 0) FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL "
                  "AND archived IS NULL AND is_template=0", (uid, dbid)).fetchone()
    return (dbid, int(r[0]), float(r[1]))


def word_index(c, uid, dbid, cols, snap=None, sums=True):
    """Trigramm-Index der lebenden Zeilen - ohne Schnappschuesse (snap = Options-ID in "Art", 2601: vor CAND_MAX)."""
    st = _rows_stamp(c, uid, dbid) + (json.dumps({k: (v or {}).get("id") for k, v in cols.items()}), snap, sums)
    with _wlock:
        x = _wcache.get(uid)
        if x is not None and x.stamp == st:
            _wcache.move_to_end(uid)
            return x
    x = _Words()
    x.ids, x.word_rows, x.tri_words, x.wtri, x.stamp, x.built = [], {}, {}, {}, st, time.time()
    art = (cols.get("art") or {}).get("id") if snap else None
    for nid, title, props, _cr, fmt, body in c.execute(_ROWS_BODY_SQL, (uid, dbid)).fetchall():
        pv = _json_load(props, {})
        if art and isinstance(pv, dict) and pv.get(art) == snap:
            continue
        if sums and str(title or "").startswith(CONDENSE_TITLE + " "):      # 2807 B2: Tageszusammenfassungen
            continue
        i = len(x.ids)
        x.ids.append(nid)
        f = fields_of(cols, title, pv)
        f["seite"] = page_text(fmt, body)        # 2691: Seiteninhalt auch im Rueckfall
        for w in set(words(embed_text(f))):
            x.word_rows.setdefault(w, set()).add(i)
            if w not in x.wtri:
                x.wtri[w] = trigrams(w)
                for g in x.wtri[w]:
                    x.tri_words.setdefault(g, set()).add(w)
    x.pos = {nid: i for i, nid in enumerate(x.ids)}
    with _wlock:
        _wcache[uid] = x
        _wcache.move_to_end(uid)
        while len(_wcache) > WCACHE_MAX:
            _wcache.popitem(last=False)
    return x


# --- Ausschluss: Schnappschuesse und sensible Zeilen (2601/2603, docs/MEMORY.md 11.2/12.6) ------------------------------
_xcache = OrderedDict()          # uid -> (stempel, schnappschuss-ids, sensible ids)
_xlock = threading.Lock()


def snap_option(cols, mp):
    """Options-ID der Schnappschuss-Option in "Art" (None: Spalte oder Option fehlt)."""
    return _opt_match(cols["art"], mp.get("schnappschuss") or DEFAULT_MAP["schnappschuss"]) if cols.get("art") else None


def excluded(c, uid, dbid, cols, mp):
    """-> (schnappschuss-ids, sensible ids) als frozensets der lebenden Zeilen. Zwischengespeichert nach Zeilen-Stempel
    (Art/Sensibel aendern updated; die Zaehler-Spiegelung aendert nur Abrufe/Letzter Abruf) und Spalten/Option."""
    snap = snap_option(cols, mp)
    art, sens = (cols.get("art") or {}).get("id"), (cols.get("sensibel") or {}).get("id")
    if not snap and not sens:
        with _xlock:
            _xcache.pop(uid, None)          # 2617: sonst liefert rows_count() einen alten Stand
        return frozenset(), frozenset()
    st = _rows_stamp(c, uid, dbid) + (art, snap, sens)
    with _xlock:
        x = _xcache.get(uid)
        if x is not None and x[0] == st:
            _xcache.move_to_end(uid)
            return x[1], x[2]
    sel = ("(saga_jsonb(props)->>?) = ?" if snap else "FALSE") + ", " + ("(saga_jsonb(props)->?) = 'true'::jsonb" if sens else "FALSE")
    conds = (["(saga_jsonb(props)->>?) = ?"] if snap else []) + (["(saga_jsonb(props)->?) = 'true'::jsonb"] if sens else [])
    pa = ([art, str(snap)] if snap else []) + ([sens] if sens else [])
    rows = c.execute(f"SELECT id, {sel} FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND archived IS NULL "
                     f"AND is_template=0 AND ({' OR '.join(conds)})", tuple(pa + [uid, dbid] + pa)).fetchall()
    sn = frozenset(r[0] for r in rows if r[1])
    se = frozenset(r[0] for r in rows if r[2] and not r[1])
    with _xlock:
        _xcache[uid] = (st, sn, se)
        _xcache.move_to_end(uid)
        while len(_xcache) > WCACHE_MAX:
            _xcache.popitem(last=False)
    return sn, se


_SNAP_WORDS = re.compile(r"(?<!\w)(?:schnappsch\w*|nickerchen\w*|naps?|tageszusammenfass\w*)(?!\w)", re.I)


def day_sums(c, uid, dbid):
    """2807 B2: ids der lebenden Tageszusammenfassungen (Titel "Tageszusammenfassung JJJJ-MM-TT", s. condense_days). Kein
    Schnappschuss (wake nimmt sie nie), aber wie Schnappschuesse aus recall, Schatten und aehnlich/Vorschlaegen heraus."""
    return frozenset(r[0] for r in c.execute(
        "SELECT id FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND archived IS NULL AND is_template=0 "
        "AND title LIKE ?", (uid, dbid, CONDENSE_TITLE + " %")).fetchall())


def wants_snaps(text, mp):
    """2807 B1: zielt die Anfrage ausdruecklich auf Schnappschuesse (Stichwort Schnappschuss/Nickerchen/nap oder Optionsname)?"""
    if _SNAP_WORDS.search(text):
        return True
    oname = str(mp.get("schnappschuss") or DEFAULT_MAP["schnappschuss"]).strip().casefold()
    return bool(oname) and re.search(r"(?<!\w)" + re.escape(oname) + r"(?!\w)", text.casefold()) is not None


def rows_count(uid):
    """Lebende Zeilen (mit Schnappschuessen) aus dem Stempel von excluded() - None, wenn nicht zwischengespeichert."""
    with _xlock:
        x = _xcache.get(uid)
    return x[0][1] if x else None


def trgm_rel(x, q):
    """-> {zeilen-index: rel} (nur > 0). 2679: Schluesselwoerter nach Seltenheit gewichtet: idf = min(1, ln((N+1)/(df+0,5))
    / ln((N+1)/1,5)), df = Zeilen mit dem Wort - in hoechstens einer Zeile (oder keiner) 1, in allen nahe 0."""
    kws = keywords(q)
    if not kws:
        return {}
    n = len(x.ids)
    acc, wsum = {}, 0.0
    for kw in kws:
        a = trigrams(kw)
        cand = set()
        for g in a:
            cand |= x.tri_words.get(g, set())
        best = {}
        for w in cand:
            b = x.wtri[w]
            sim = len(a & b) / len(a | b)
            if sim >= TRGM_MIN:
                for i in x.word_rows[w]:
                    if sim > best.get(i, 0.0):
                        best[i] = sim
        idf = 1.0 if n <= 1 else min(1.0, math.log((n + 1) / (len(best) + 0.5)) / math.log((n + 1) / 1.5))
        wsum += idf
        for i, s in best.items():
            acc[i] = acc.get(i, 0.0) + idf * s
    if wsum <= 0:
        return {}
    return {i: s / wsum for i, s in acc.items() if s > 0}


# --- Schreiben in mem_vec ----------------------------------------------------------------------------------------------
def _upsert(c, uid, rows, model, mat):
    """rows [(id, hash, abrufe, letzter_abruf)], mat (n x dim) -> Vektoren speichern (Zaehler bleiben; neu: aus den Spalten)."""
    now = time.time()
    for (nid, h, ab, la), v in zip(rows, mat):
        c.execute("INSERT INTO mem_vec (note_id, uid, model, dim, vec, text_hash, hits, last_hit, updated) VALUES (?,?,?,?,?,?,?,?,?) "
                  "ON CONFLICT (note_id) DO UPDATE SET uid=EXCLUDED.uid, model=EXCLUDED.model, dim=EXCLUDED.dim, vec=EXCLUDED.vec, "
                  "text_hash=EXCLUDED.text_hash, updated=EXCLUDED.updated",
                  (nid, uid, model, int(v.shape[0]), v.astype("<f4").tobytes(), h, max(0, int(ab or 0)), ts_of(la), now))


def _drop(c, uid, ids):
    ids = [int(i) for i in ids]
    if ids:
        c.execute("DELETE FROM mem_vec WHERE uid=? AND note_id = ANY(?)", (uid, ids))


# --- Abgleich (Hintergrund, CLI) -------------------------------------------------------------------------------------
_running = {}                    # uid -> Beginn eines Abgleichs
_errors = {}                     # uid -> {"code", "at"}: letzter Fehler des Endpunkts (status.error, ohne Geheimnisse)
ERROR_TTL = 3600
PROBE_TEXT = "Saga"              # 3957: kurzer Text, den jeder funktionierende Endpunkt annimmt


def _note_error(uid, ex):
    _errors[uid] = {"code": ex.code, "detail": str(ex) if ex.code == "http" else "", "at": time.time()}


def last_error(uid):
    e = _errors.get(uid)
    if not e or time.time() - e["at"] > ERROR_TTL:
        return None
    return _embed_msg(EmbedError(e["code"], e["detail"]))


def _live_rows(c, uid, dbid, cols, ids=None):
    """-> [(id, eingebetteter Text, text_hash, felder)] - 2691: mit Seiteninhalt (f["seite"]), der Hash aendert sich mit ihm."""
    sql, args = _ROWS_BODY_SQL, [uid, dbid]
    if ids is not None:
        sql += " AND id = ANY(?)"
        args.append([int(i) for i in ids])
    out = []
    for nid, title, props, created, fmt, body in c.execute(sql, tuple(args)).fetchall():
        f = fields_of(cols, title, _json_load(props, {}))
        f["seite"] = page_text(fmt, body)
        txt = embed_text(f)
        out.append((nid, txt, text_hash(txt), f))
    return out


def sync(uid, ids=None, log=None, c_embed=None):
    """Vektoren abgleichen: ids None = ganzer Bestand (Zeilen ausserhalb weg), sonst nur diese Zeilen.
    -> {"rows", "embedded", "dropped", "failed"}."""
    ec = c_embed if c_embed is not None else ecfg()
    model = model_key(ec)
    with _db() as c:
        b = binding(uid, c)
        st = _db_state(c, uid, b["db"]) if b["db"] else None
        if st is None:
            with c:
                if ids is None:
                    c.execute("DELETE FROM mem_vec WHERE uid=?", (uid,))
                else:
                    _drop(c, uid, ids)
            forget(uid)
            return {"rows": 0, "embedded": 0, "dropped": 0, "failed": 0}
        cols, _info = columns(st[0], b["map"])
        live = _live_rows(c, uid, b["db"], cols, ids)
        have = {r[0]: (r[1], r[2]) for r in c.execute(
            "SELECT note_id, model, text_hash FROM mem_vec WHERE uid=?" + ("" if ids is None else " AND note_id = ANY(?)"),
            (uid,) if ids is None else (uid, [int(i) for i in ids])).fetchall()}
    live_ids = {r[0] for r in live}
    gone = [i for i in have if i not in live_ids]
    if ids is not None:
        gone += [int(i) for i in ids if int(i) not in live_ids and int(i) not in have]
    dropped = 0
    if gone:
        with _db() as c, c:
            _drop(c, uid, gone)
            dropped = len(gone)
    need = [r for r in live if have.get(r[0]) != (model, r[2])] if model else []
    done = failed = 0
    got_ids, abgelehnt = [], []
    if need:
        _running[uid] = time.time()
        try:
            for i in range(0, len(need), BATCH):
                part = need[i:i + BATCH]
                try:
                    # 3954: ein abgelehntes Stueck blockiert nicht den Stapel
                    vecs, kz = embed_tolerant([r[1] for r in part], ec, abgelehnt=abgelehnt)
                except EmbedError as ex:
                    _note_error(uid, ex)
                    failed += len(need) - i
                    print(f"gedaechtnis: Konto {_uh(uid)}: Einbetten gescheitert ({ex.code}) nach {done}/{len(need)}", flush=True)
                    break
                gut = [(r, v) for r, v in zip(part, vecs) if v is not None]
                if gut:
                    with _db() as c, c:
                        _upsert(c, uid, [(r[0], r[2], r[3]["abrufe"], r[3]["letzter_abruf"]) for r, _ in gut], model, np.asarray([v for _, v in gut]))
                    _errors.pop(uid, None)          # 3957: erst ein gespeicherter Vektor loescht den gemeldeten Fehler
                got_ids.extend(r[0] for r, _ in gut)
                if kz or len(gut) < len(part):
                    print(f"gedaechtnis: Konto {_uh(uid)}: {len(gut)} eingebettet, {kz} gekuerzt, {len(part) - len(gut)} uebersprungen", flush=True)
                done += len(part)
                if (log is not None or len(need) > BATCH) and (done == len(need) or done % (BATCH * 10) == 0):
                    msg = f"gedaechtnis: Konto {_uh(uid)}: {done}/{len(need)} eingebettet"
                    log(msg) if log is not None else print(msg, flush=True)
            else:
                if abgelehnt and not got_ids:       # 3957: nichts eingebettet, alles abgelehnt
                    try:                            # ein einzelner untauglicher Text ist kein Endpunktfehler: Probe
                        embed([PROBE_TEXT], ec)
                        _errors.pop(uid, None)      # der Dienst antwortet: eine aeltere Stoerung ist vorbei
                    except EmbedError as ex:
                        _note_error(uid, ex)
                        failed = len(need)          # 4258: sonst meldet die CLI "0 gescheitert"
        finally:
            _running.pop(uid, None)
    if got_ids and b.get("shadow"):                 # 2603: neue/geaenderte Vektoren -> Verknuepfungen "aehnlich"
        try:
            from saga import memory_shadow
            got = got_ids
            if len(got) > 256:
                memory_shadow.backfill(uid)
            else:
                memory_shadow.link_new(uid, got)
        except Exception as ex:  # noqa: BLE001
            print(f"gedaechtnis: Schatten {type(ex).__name__}", flush=True)
    return {"rows": len(live), "embedded": len(got_ids), "dropped": dropped, "failed": failed}


def status(uid):
    """Konto -> {source, rows, embedded, stale, running, model}."""
    ec = ecfg()
    model = model_key(ec)
    with _db() as c:
        b = binding(uid, c)
        st = _db_state(c, uid, b["db"]) if b["db"] else None
        if st is None:
            return {"source": "embeddings" if model else "trigramm", "rows": 0, "embedded": 0, "stale": 0, "running": False,
                    "model": model or None}
        cols, _ = columns(st[0], b["map"])
        live = _live_rows(c, uid, b["db"], cols)
        have = {r[0]: (r[1], r[2]) for r in c.execute("SELECT note_id, model, text_hash FROM mem_vec WHERE uid=?", (uid,)).fetchall()}
    emb = sum(1 for r in live if model and have.get(r[0]) == (model, r[2]))
    out = {"source": "embeddings" if model else "trigramm", "rows": len(live), "embedded": emb,
           "stale": (len(live) - emb) if model else 0, "running": uid in _running, "model": model or None}
    err = last_error(uid) if model else None
    if err:
        out["error"] = err                       # letzter Fehler des Endpunkts (Einbett-Lauf oder recall), kurz, ohne Geheimnisse
    return out


# --- Hintergrund: Warteschlange, entprellt ---------------------------------------------------------------------------
_pending = {}                    # uid -> {"ids": set, "all": bool, "adopt": set, "due": t}
_cv = threading.Condition()
_thread = [None]
_stop = threading.Event()


def schedule(uid, ids=(), whole=False, adopt=(), delay=DEBOUNCE, backfill=False, links=()):
    """adopt: Zeilen-IDs oder {id: geaenderte Eigenschaften} (row.changed) - nur geaenderte Zaehler-Spalten zaehlen.
    2603: backfill = Verknuepfungen nachziehen, links = Zeilen, deren Verknuepfungen "aehnlich" neu zu rechnen sind."""
    with _cv:
        p = _pending.setdefault(uid, {"ids": set(), "all": False, "adopt": {}, "due": 0})
        p.setdefault("links", set()).update(int(i) for i in links)
        p["backfill"] = p.get("backfill", False) or backfill
        p["ids"].update(int(i) for i in ids)
        for i in adopt:
            keys = adopt[i] if isinstance(adopt, dict) else None
            i = int(i)
            if i in p["adopt"] and (p["adopt"][i] is None or keys is None):
                p["adopt"][i] = None
            else:
                p["adopt"][i] = set(p["adopt"].get(i) or ()) | set(keys or ()) if keys is not None else None
        p["all"] = p["all"] or whole
        p["due"] = time.time() + delay
        _cv.notify()


def schedule_all(delay=DEBOUNCE):
    for uid in bound_uids():
        schedule(uid, whole=True, delay=delay)


def _after(c, fn):
    after = getattr(c, "after_commit", None)
    if after is None:
        fn()
    else:
        after(fn)


def _on_saved(c, note_id=None, owner=None, row=None, gone=None, **_):
    if not _bound_loaded[0] or owner not in _bound:
        return
    if row is not None and note_id == _bound.get(owner):
        _after(c, lambda: schedule(owner, [row]))
    elif note_id == _bound.get(owner) and row is None:
        _after(c, lambda: schedule(owner, whole=True))      # Datenbank selbst (Spalten umbenannt, Papierkorb ...)


def _on_tree(c, owner=None, ids=(), op=None, **_):
    if not _bound_loaded[0] or owner not in _bound or op in ("created", "updated", "shared"):
        return
    ids = list(ids or ())
    if _bound.get(owner) in ids:
        _after(c, lambda: schedule(owner, whole=True))
    elif ids:
        _after(c, lambda: schedule(owner, ids))


def _on_content(c, owner=None, note_id=None, **_):
    """2691: nur der Seiteninhalt einer Zeile geaendert (page.content; note.saved meldet dann die Zeile, nicht die
    Datenbank) -> diese Zeile neu einbetten (der Abgleich vergleicht text_hash, unveraendert = kein Aufruf)."""
    if not _bound_loaded[0] or owner not in _bound or note_id is None:
        return
    r = c.execute("SELECT parent_id FROM note WHERE id=? AND uid=?", (note_id, owner)).fetchone()
    if r and r[0] is not None and r[0] == _bound.get(owner):
        _after(c, lambda: schedule(owner, [note_id]))


def _on_row_changed(c, owner=None, note_id=None, changed=(), **_):
    """Person aendert "Abrufe"/"Letzter Abruf" selbst -> neuer Zaehlerstand (die Spiegelung feuert kein row.changed)."""
    if not _bound_loaded[0] or owner not in _bound or not changed:
        return
    keys = set(changed)
    _after(c, lambda: schedule(owner, adopt={note_id: keys}, delay=0.2))


bus.on("note.saved", _on_saved)
bus.on("notes.tree", _on_tree)
bus.on("row.changed", _on_row_changed)
bus.on("page.content", _on_content)


def _adopt(uid, ids):
    """ids: Zeilen-IDs (alle Zaehler-Spalten uebernehmen) oder {id: geaenderte Eigenschaften} - dann nur die Spalten, die die
    Person geaendert hat. Sonst setzte jede andere Aenderung der Zeile (Titel, Inhalt) die Zaehler auf den bis zu 10 min
    alten Spiegel-Stand zurueck."""
    keys_of = ids if isinstance(ids, dict) else {int(i): None for i in ids}
    with _db() as c, c:
        b = binding(uid, c)
        st = _db_state(c, uid, b["db"]) if b["db"] else None
        if st is None:
            return
        cols, _ = columns(st[0], b["map"])
        if not cols.get("abrufe") and not cols.get("letzter_abruf"):
            return
        for nid, props in c.execute("SELECT id, props FROM note WHERE uid=? AND parent_id=? AND id = ANY(?)",
                                    (uid, b["db"], [int(i) for i in keys_of])).fetchall():
            f = fields_of(cols, "", _json_load(props, {}))
            r = c.execute("SELECT hits, last_hit, mirrored FROM mem_vec WHERE note_id=? AND uid=?", (nid, uid)).fetchone()
            if not r:
                continue
            ks = keys_of.get(nid)

            def mine(fld):
                return bool(cols.get(fld)) and (ks is None or cols[fld]["id"] in ks)
            hits = int(f["abrufe"]) if mine("abrufe") and f["abrufe"] is not None else r[0]
            lh = ts_of(f["letzter_abruf"]) if mine("letzter_abruf") and f["letzter_abruf"] else r[1]
            if hits != r[0] or (lh is not None and r[1] is not None and abs(lh - r[1]) > 60):
                c.execute("UPDATE mem_vec SET hits=?, last_hit=?, mirrored=? WHERE note_id=? AND uid=?",
                          (max(0, hits), lh, time.time(), nid, uid))


def _iso(ts_):
    return datetime.fromtimestamp(ts_, TZ).isoformat(timespec="minutes")


def mirror(c, uid, rows, cols, dbid, now=None):
    """Zaehler [(note_id, hits, last_hit)] in die Spalten schreiben - System-Schreibvorgang (siehe Modul-Text)."""
    now = now or time.time()
    for nid, hits, lh in rows:
        patch = {}
        if cols.get("abrufe"):
            patch[cols["abrufe"]["id"]] = int(hits or 0)
        if cols.get("letzter_abruf") and lh:
            patch[cols["letzter_abruf"]["id"]] = _iso(lh)
        if patch:
            c.execute("UPDATE note SET props = (COALESCE(saga_jsonb(props), '{}'::jsonb) || ?::jsonb)::text "
                      "WHERE id=? AND uid=? AND parent_id=? AND deleted_at IS NULL", (json.dumps(patch), nid, uid, dbid))
        c.execute("UPDATE mem_vec SET mirrored=? WHERE note_id=? AND uid=?", (now, nid, uid))


def flush_mirror(now=None, gap=MIRROR_GAP):
    """Faellige Spiegelungen (gezaehlt nach der letzten Spiegelung, die >= gap her ist) gebuendelt schreiben -> Anzahl."""
    now = now or time.time()
    with _db() as c:
        rows = c.execute("SELECT note_id, uid, hits, last_hit FROM mem_vec WHERE last_hit IS NOT NULL AND last_hit > COALESCE(mirrored, 0) "
                         "AND COALESCE(mirrored, 0) <= ? ORDER BY uid LIMIT 2000", (now - gap,)).fetchall()
    by = {}
    for nid, uid, hits, lh in rows:
        by.setdefault(uid, []).append((nid, hits, lh))
    n = 0
    for uid, lst in by.items():
        with _db() as c, c:
            b = binding(uid, c)
            st = _db_state(c, uid, b["db"]) if b["db"] else None
            if st is None:
                continue
            cols, _ = columns(st[0], b["map"])
            mirror(c, uid, lst, cols, b["db"], now)
            n += len(lst)
    return n


def _work_one(uid, p):
    if p["adopt"]:
        _adopt(uid, p["adopt"])
    if p["all"]:
        sync(uid)
    elif p["ids"]:
        sync(uid, p["ids"])
    from saga import memory_shadow
    if p.get("backfill"):
        memory_shadow.backfill(uid)
    elif p.get("links"):
        memory_shadow.link_new(uid, p["links"])


def _loop():
    last_flush = time.time()
    last_clean, last_links = 0.0, time.time()
    while not _stop.is_set():
        job = None
        with _cv:
            now = time.time()
            due = [(p["due"], u) for u, p in _pending.items()]
            if due:
                d, u = min(due)
                if d <= now:
                    job = (u, _pending.pop(u))
                else:
                    _cv.wait(min(d - now, 30))
            else:
                _cv.wait(30)
        if job is not None:
            try:
                _work_one(*job)
            except Exception as ex:  # noqa: BLE001 - Hintergrund darf nie sterben
                print(f"gedaechtnis: Abgleich {type(ex).__name__}: {str(ex)[:200]}", flush=True)
        if time.time() - last_flush > 60:
            last_flush = time.time()
            try:
                flush_mirror()
            except Exception as ex:  # noqa: BLE001
                print(f"gedaechtnis: Spiegeln {type(ex).__name__}: {str(ex)[:200]}", flush=True)
        if time.time() - last_clean > 3600:      # 2603: Spuren > 30 Tage stuendlich, Links zu geloeschten Zeilen taeglich
            last_clean = time.time()
            daily = time.time() - last_links > 86400
            if daily:
                last_links = time.time()
            try:
                from saga import memory_shadow
                memory_shadow.cleanup(links=daily)
            except Exception as ex:  # noqa: BLE001
                print(f"gedaechtnis: Schatten aufraeumen {type(ex).__name__}", flush=True)


def start():
    _load_bound()
    if _thread[0] is not None:
        return
    _stop.clear()
    th = threading.Thread(target=_loop, name="gedaechtnis", daemon=True)
    _thread[0] = th
    th.start()
    schedule_all(delay=20)               # Bestand nach dem Start abgleichen (Modell/Texte geaendert, CLI)
    from saga import memory_archiv_embed  # 2675: Archiv einbetten (Hintergrund, Stapel mit Pause)
    memory_archiv_embed.start()


def stop():
    _stop.set()
    from saga import memory_archiv_embed  # 2675
    memory_archiv_embed.stop()
    with _cv:
        _cv.notify_all()
    th = _thread[0]
    _thread[0] = None
    if th is not None:
        th.join(timeout=5)
    try:
        flush_mirror(gap=0)
    except Exception:  # noqa: BLE001
        pass


# --- recall / remember / core ----------------------------------------------------------------------------------------
def _not_bound():
    return Fail(409, t("Kein Gedächtnis gebunden – bitte unter Einstellungen › Gedächtnis eine eigene Datenbank wählen."),
                "not_bound")


def _db_gone():
    return Fail(404, t("Die Gedächtnis-Datenbank ist nicht erreichbar (Papierkorb, gelöscht oder außerhalb der Seitenbäume dieses Tokens)."), "not_found")


def _core_gone():
    return Fail(404, t("Die Ich-Kern-Seite ist nicht erreichbar (Papierkorb, gelöscht oder außerhalb der Seitenbäume dieses Tokens)."), "not_found")


def _check(c, tok, uid, nid, minimum, gone=_db_gone):
    """Rechte des Tokens (roots, Rolle) und Eigentum -> sonst Fail (404 mit deutschem Text wie andere Saga-Endpunkte)."""
    if tok is not None:
        try:
            owner, _role = api_v1._guard(c, tok, nid, minimum)
        except Fail as f:
            if f.status == 404:
                raise gone()
            raise
        if owner != uid:
            raise gone()
    elif not c.execute("SELECT 1 FROM note WHERE id=? AND uid=? AND deleted_at IS NULL", (nid, uid)).fetchone():
        raise gone()


def _rate(tok):
    from saga import apitok
    if tok is None:
        return
    now = time.time()
    with apitok._lock:
        wait = apitok._take(("memory", tok.id), RATE, now)
    if wait:
        raise Fail(429, t("Zu viele Anfragen – bitte kurz warten."), extra={"retry_after": wait})


def _missing(c, uid, dbid, model, n):
    return [r[0] for r in c.execute(
        "SELECT n.id FROM note n LEFT JOIN mem_vec v ON v.note_id = n.id AND v.model = ? AND v.dim > 0 WHERE n.uid=? AND n.parent_id=? "
        "AND n.deleted_at IS NULL AND n.archived IS NULL AND n.is_template=0 AND v.note_id IS NULL ORDER BY n.id LIMIT ?",
        (model, uid, dbid, n)).fetchall()]


# 2715: Huellen, die Claude Code als "prompt" an den UserPromptSubmit-Hook gibt (Agenten-/Werkzeug-Meldungen,
# Systemhinweise) - vor dem recall entfernt, damit sie nicht als Frage gelten. Nur bekannte Huellen: der Block beginnt am
# Zeilenanfang und reicht bis zum passenden Ende-Tag (fehlt es, nur bis zum Zeilenende); normaler Text bleibt unveraendert.
# Gleiche Liste in tools/claude-code/saga_hooks.py (strip_envelopes).
ENVELOPE_TAGS = ("task-notification", "agent-message", "cross-session-message", "teammate-message", "system-reminder",
                 "local-command-stdout", "local-command-stderr", "local-command-caveat", "command-name", "command-message",
                 "command-args", "bash-input", "bash-stdout", "bash-stderr", "user-prompt-submit-hook")
_ENV_BLOCK = re.compile(r"^[ \t]*<(%s)(?:\s[^<>]*)?>(?:.*?</\1\s*>|[^\n]*)" % "|".join(ENVELOPE_TAGS), re.M | re.S)
_ENV_LINE = re.compile(r"^[ \t]*(?:Another Claude session sent a message:|Full transcript available at:)[^\n]*$", re.M)
_ENV_NOTE = re.compile(r"^[ \t]*\[SYSTEM NOTIFICATION - NOT USER INPUT\].*?(?:\n[ \t]*\n|\Z)", re.M | re.S)


def strip_envelopes(text):
    """2715: bekannte Claude-Code-Huellen entfernen (s. ENVELOPE_TAGS); ohne Huelle kommt der Text unveraendert zurueck."""
    if "<" not in text and "[SYSTEM NOTIFICATION" not in text and "Another Claude session" not in text \
            and "Full transcript" not in text:
        return text
    out = _ENV_NOTE.sub("", _ENV_LINE.sub("", _ENV_BLOCK.sub("", text)))
    return out.strip() if out != text else text


def kurz(s, n=KURZ_MAX):
    """Kurzfassung fuer die Ueberschriften-Liste: Leerraum zusammengefasst, hoechstens n Zeichen, an einer Wortgrenze mit „…“."""
    s = " ".join((s or "").split())
    if len(s) <= n:
        return s
    cut = s[:n - 1]
    sp = cut.rfind(" ")
    return (cut[:sp] if sp >= n // 2 else cut).rstrip(" ,;:–-") + "…"


# --- 2679: letzte Abrufe je Konto (im Speicher; nach einem Neustart leer) - 2807 B3: nur noch fuer recall_used ----------
_ring = {}                       # uid -> deque([at, (ids...), set(genutzt)])
_ring_lock = threading.Lock()


def _ring_push(uid, ids, now):
    with _ring_lock:
        d = _ring.get(uid)
        if d is None:
            d = _ring[uid] = deque(maxlen=RING)
        d.append([now, tuple(ids), set()])


def ring_used(uid, ids, now=None):
    """recall_used: ids, die in einem Abruf der letzten USED_WINDOW s standen -> {id: True wenn neu gemeldet} (je Abruf und
    id hoechstens einmal). 2807 B3: der Ring dient nur noch dieser Zuordnung (hits, gen_ew), der Abzug kommt aus den Zaehlern."""
    now = now or time.time()
    out = {}
    with _ring_lock:
        d = _ring.get(uid) or ()
        for i in ids:
            for e in reversed(d):
                if e[0] < now - USED_WINDOW:
                    break
                if i in e[1]:
                    out[i] = i not in e[2]
                    e[2].add(i)
                    break
    return out


# --- 2807 B3: dauerhafte, abklingende Zaehler (mem_vec.ein_ew/gen_ew/ew_at, user_kv memory.abrufe_ew) ------------------
EW_KV = "memory.abrufe_ew"
# 2918: Einblendungen des Hooks getrennt (mem_vec.hook_ew, user_kv memory.einblendungen_ew) - klingen mit ein_ew/gen_ew ueber
# dasselbe ew_at ab (jede Fortschreibung einer Zeile laesst alle drei auf jetzt abklingen, sonst stimmt die Zeitbasis nicht)
EINBL_KV = "memory.einblendungen_ew"
HOOK_UA = "saga-hooks/"                  # User-Agent von tools/claude-code/saga_hooks.py (alle Versionen)
# Abklingen auf "jetzt" in SQL (Parameter: now, now, Halbwertszeit in s) - ein spaeterer Zeitpunkt (Uhr, Tests) klingt nicht an
_EW_F = "power(0.5, greatest(0, ? - COALESCE(ew_at, ?)) / ?)"


def _hl_s(w):
    return max(1.0, float((w or WEIGHTS)["dauer_half_life_days"])) * 86400


def ew_decay(at, now, w=None):
    """Faktor, um einen Zaehler vom Stand at auf now abklingen zu lassen (at None -> 1, Zaehler ist dann 0)."""
    return 1.0 if at is None else 0.5 ** (max(0.0, now - float(at)) / _hl_s(w))


def _ew_kv_read(c, uid, now, w, lock=False, k=EW_KV):
    """-> (n, at) - abklingende Zahl der gezaehlten Abrufe (k = EW_KV) bzw. Einblendungen (k = EINBL_KV, 2918) des Kontos,
    auf now gerechnet (fehlt/kaputt -> (0, None))."""
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?" + (" FOR UPDATE" if lock else ""), (uid, k)).fetchone()
    d = _json_load(r[0], {}) if r else {}
    try:
        n, at = float(d.get("n") or 0), d.get("at")
        at = float(at) if at is not None else None
    except (TypeError, ValueError, AttributeError):
        return 0.0, None
    if not (math.isfinite(n) and n > 0) or (at is not None and not math.isfinite(at)):
        return 0.0, None
    return n * ew_decay(at, now, w), at


def ew_abrufe(c, uid, now, w=None):
    """Abklingende Zahl der gezaehlten Abrufe des Kontos auf now (nur lesen)."""
    return _ew_kv_read(c, uid, now, w)[0]


def ew_einblendungen(c, uid, now, w=None):
    """2918: Abklingende Zahl der Hook-Einblendungen des Kontos auf now (nur lesen)."""
    return _ew_kv_read(c, uid, now, w, k=EINBL_KV)[0]


def einblendung_of(v, ua):
    """2918: REST-recall als Hook-Einblendung? Feld "einblendung" (true/false/fehlt, anderer Typ -> 400) oder User-Agent
    saga-hooks/... (der installierte Hook bis Version 2 sendet das Feld nicht). Ausdrueckliches false gegen den Hook-UA
    gewinnt nicht: die Einblendung ist dann trotzdem eine (Vorgabe: Feld ODER UA)."""
    if v is not None and not isinstance(v, bool):
        raise Fail(400, t("ungültige Angabe") + " (einblendung)")
    return v is True or (ua or "").startswith(HOOK_UA)


def zaehlen_of(v):
    """3984: REST-recall zaehlt? Feld "zaehlen" (true/fehlt -> ja, false -> nein, anderer Typ -> 400). Nein = wie count=False:
    kein Ring (recall_used greift nicht), keine dauerhaften Zaehler (auch nicht als Einblendung), keine Schatten-Spur, kein
    Graph-Puls, Archiv-Treffer ungezaehlt - fuer Messlaeufe und Monitoring. Antwort sonst gleich."""
    if v is not None and not isinstance(v, bool):
        raise Fail(400, t("ungültige Angabe") + " (zaehlen)")
    return v is not False


def _ew_recall(c, uid, shown, now, w, einblendung=False):
    """Ein gezaehlter recall: Konto-Zaehler + 1, je gezeigter Zeile ein_ew + 1 (gen_ew, hook_ew klingen nur ab); vorher alles
    auf now abklingen lassen. 2918: einblendung (Hook) -> statt dessen memory.einblendungen_ew + 1 und hook_ew + 1, ein_ew
    und memory.abrufe_ew bleiben (bis aufs Abklingen der Zeile) unberuehrt. shown = [(id, abrufe, hat_mem_vec)] - Zeilen
    ohne mem_vec (Trigramme, noch kein Vektor) bekommen einen Platzhalter wie in count_used (hits aus "Abrufe"). Eigene
    Transaktion; Fehler nur ins Log (recall bleibt heil)."""
    hl = _hl_s(w)
    kk = EINBL_KV if einblendung else EW_KV
    pe, ph = (0, 1) if einblendung else (1, 0)           # + je Zeile: ein_ew, hook_ew
    fm = _EW_F.replace('ew_at', 'mem_vec.ew_at')
    try:
        with c:
            n, _at = _ew_kv_read(c, uid, now, w, lock=True, k=kk)
            c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)",
                      (uid, kk, json.dumps({"n": round(n + 1, 6), "at": now})))
            have = [i for i, _ab, hv in shown if hv]
            if have:
                c.execute(f"UPDATE mem_vec SET ein_ew = ein_ew * {_EW_F} + {pe}, gen_ew = gen_ew * {_EW_F}, "
                          f"hook_ew = hook_ew * {_EW_F} + {ph}, "
                          "ew_at = greatest(COALESCE(ew_at, ?), ?) WHERE uid=? AND note_id = ANY(?)",
                          (now, now, hl, now, now, hl, now, now, hl, now, now, uid, have))
            for i, ab, hv in shown:
                if not hv:
                    c.execute("INSERT INTO mem_vec (note_id, uid, model, dim, vec, text_hash, hits, last_hit, updated, ein_ew, gen_ew, "
                              f"hook_ew, ew_at) VALUES (?,?,'',0,?,'',?,NULL,?,{pe},0,{ph},?) ON CONFLICT (note_id) DO UPDATE SET "
                              f"ein_ew = mem_vec.ein_ew * {fm} + {pe}, gen_ew = mem_vec.gen_ew * {fm}, "
                              f"hook_ew = mem_vec.hook_ew * {fm} + {ph}, "
                              "ew_at = greatest(COALESCE(mem_vec.ew_at, EXCLUDED.ew_at), EXCLUDED.ew_at) WHERE mem_vec.uid = EXCLUDED.uid",
                              (i, uid, b"", max(0, int(ab or 0)), now, now, now, now, hl, now, now, hl, now, now, hl))
    except Exception as ex:  # noqa: BLE001 - Zaehler duerfen recall nie stoeren
        try:
            c.rollback()
        except Exception:  # noqa: BLE001
            pass
        print(f"gedaechtnis: Zaehler {type(ex).__name__}", flush=True)


def ew_stand(c, uid, dbid, now, w=None):
    """-> (abrufe, {id: (ein, gen, hook)}) - abklingende Zaehler auf now, nur lebende Zeilen der Gedaechtnis-Datenbank mit
    ein_ew > 0 (nur lesen; 2918: hook = hook_ew, nur zur Anzeige)."""
    rows = c.execute("SELECT v.note_id, v.ein_ew, v.gen_ew, v.ew_at, v.hook_ew FROM mem_vec v JOIN note n ON n.id = v.note_id AND n.uid = v.uid "
                     "WHERE v.uid=? AND v.ein_ew > 0 AND n.parent_id=? AND n.deleted_at IS NULL AND n.archived IS NULL "
                     "AND n.is_template=0", (uid, dbid)).fetchall()
    out = {}
    for nid, ein, gen, at, hk in rows:
        f = ew_decay(at, now, w)
        out[nid] = (float(ein or 0) * f, float(gen or 0) * f, float(hk or 0) * f)
    return ew_abrufe(c, uid, now, w), out


def _norm_titel(x):
    return " ".join(re.sub(r"[^\w]+", " ", (x or "").casefold()).split())


def titel_trifft(frage, titel):
    """2807 B3: Die Frage nennt den Titel der Zeile ausdruecklich (ohne Gross/Klein und Satzzeichen, Titel >= TITEL_FREI_MIN
    Zeichen, als ganze Woerter)."""
    t_ = _norm_titel(titel)
    return len(t_) >= TITEL_FREI_MIN and f" {t_} " in f" {_norm_titel(frage)} "


def dauer_malus(ein, gen, n, rel, w=None, titel=False, bester=False):
    """2807 B3 (docs/MEMORY.md 4.1): Nutzlos-Abzug 0..dauer_max aus den abklingenden Zaehlern einer Zeile (ein, gen) und den
    Abrufen des Kontos (n). Keiner, wenn die Frage die Zeile ausdruecklich trifft (rel >= dauer_rel_frei, titel, oder - bei
    dauer_bester_frei >= 0,5 - bester = hoechste rel unter den Kandidaten der Frage; alles aus bei dauer_rel_frei >= 1) oder
    ein < dauer_ein_min."""
    w = w or WEIGHTS
    if w["dauer_rel_frei"] < 1 and (titel or rel >= w["dauer_rel_frei"] or (bester and w["dauer_bester_frei"] >= 0.5)):
        return 0.0
    ein, gen = max(0.0, float(ein or 0)), max(0.0, float(gen or 0))
    if ein <= 0 or ein < w["dauer_ein_min"]:
        return 0.0
    q = ein / (gen + 1)
    qf, qv = w["dauer_q_frei"], w["dauer_q_voll"]
    frac = max(0.0, min(1.0, (q - qf) / (qv - qf))) if qv > qf else (1.0 if q > qf else 0.0)
    if n > 0 and ein / n > w["dauer_notbremse"] and gen / ein < w["dauer_notbremse_nutzen"]:
        frac = 1.0                               # Notbremse
    return round(w["dauer_max"] * frac, 6)


def ew_dauerbrenner(n, stand, w=None):
    """{id: (ein, gen[, hook])} + Abrufe des Kontos -> Menge der Dauerbrenner: ein >= dauer_ein_min und ein / Abrufe >
    dauer_notbremse (2918: Einblendungen des Hooks zaehlen hier nicht)."""
    w = w or WEIGHTS
    if n <= 0:
        return set()
    return {i for i, v in stand.items() if v[0] >= w["dauer_ein_min"] and v[0] / n > w["dauer_notbremse"]}


def _details_of(uid, ids):
    """2691: Seiteninhalt der Zeilen als Markdown -> {id: markdown} (nur nicht leere)."""
    with _db() as c:
        rows = c.execute("SELECT id, format, body FROM note WHERE uid=? AND id = ANY(?)", (uid, [int(i) for i in ids])).fetchall()
    out = {}
    for nid, fmt, body in rows:
        if not body:
            continue
        if fmt == "blocks":
            try:
                md = api_v1.blocks_to_markdown(json.loads(body).get("blocks", []))
            except (ValueError, AttributeError):
                md = ""
        else:
            md = body
        if md.strip():
            out[nid] = md.strip()
    return out


# 3123: Zeilen der Kandidaten mit den Zaehlern (recall: Kandidaten und eingeblendete Nachfolger/Regeln)
_BEW_SQL = ("SELECT n.id, n.title, n.props, n.created, v.hits, v.last_hit, v.ein_ew, v.gen_ew, v.ew_at FROM note n "
            "LEFT JOIN mem_vec v ON v.note_id = n.id "
            "AND v.uid = n.uid WHERE n.uid=? AND n.parent_id=? AND n.id = ANY(?) AND n.deleted_at IS NULL "
            "AND n.archived IS NULL AND n.is_template=0")


def _live_ids(c, uid, dbid, ids):
    """Lebende (nicht geloeschte, nicht archivierte) Zeilen der Gedaechtnis-Datenbank unter ids."""
    if not ids:
        return set()
    return {r[0] for r in c.execute("SELECT id FROM note WHERE uid=? AND parent_id=? AND id = ANY(?) AND deleted_at IS NULL "
                                    "AND archived IS NULL AND is_template=0", (uid, dbid, sorted(ids))).fetchall()}


def _bezug_zu(c, uid, dbid, cols, cand, text, ausser, now, rel_ok):
    """3123 (docs/MEMORY.md 4.6): Beziehungen der Kandidaten -> (Bezug|None, {alt: neuester Nachfolger}, {Beleg: Regel}, lebende IDs).
    Leer ohne Kanten (eine Abfrage je recall, bit-gleich wie vorher). Frage nach der Vergangenheit (Woerter) oder ein Datum
    vor dem Ersatz -> kein Abzug (je ersetzter Erinnerung). ausser = Schnappschuesse/Zusammenfassungen/sensible Zeilen:
    sie werden nie als Nachfolger oder Regel eingeblendet (und gelten dann als nicht ersetzt). rel_ok(id) = der Nachfolger passt
    selbst zur Frage (sonst betrifft sie den nicht ersetzten Teil der alten: kein Abzug). now = Zeit fuer Daten ohne Jahr."""
    bz = mb.Bezug(c.execute("SELECT von, nach, art FROM mem_bezug WHERE uid=?", (uid,)).fetchall())
    ids = [i for i in cand if i in bz.ers or i in bz.bel]
    if not ids or mb.vergangenheit(text):
        return bz, {}, {}, set()
    live = _live_ids(c, uid, dbid, bz.knoten(ids)) - set(ausser)
    live_rel = {n for n in live if rel_ok(n)}
    ers = {i: n for i in ids if i in bz.ers for n in [bz.nachfolger(i, live_rel)] if n is not None}
    bel = {}
    for i in ids:
        r = bz.regel(i, live) if i in bz.bel else None
        if r is not None:
            bel[i] = bz.nachfolger(r, live) or r
    dates = mb.fragedaten(text, now)
    if dates and ers:                            # Datum der Frage vor dem Ersatz: damals galt das Alte noch
        direkte = set().union(*(bz.direkte(i) & live for i in ers))
        wann = {}
        for nid, title, props, created in c.execute("SELECT id, title, props, created FROM note WHERE uid=? AND id = ANY(?)",
                                                    (uid, sorted(direkte))).fetchall():
            wann[nid] = ts_of(fields_of(cols, title, _json_load(props, {}))["datum"]) or created
        for i in list(ers):
            d = [wann[n] for n in bz.direkte(i) & live if wann.get(n) is not None]
            if d and min(dates) // 86400 <= min(d) // 86400:       # tagesgenau, der Tag des Ersatzes zaehlt noch als "damals"
                del ers[i]
    return bz, ers, bel, live


def _bezug_einblenden(c, uid, dbid, ers_map, bel_map, top, verdr, limit, bewerte, rel_of, vis0):
    """3123: Nachfolger ersetzter Treffer und Regeln von Belegen VOR den Treffer setzen - auch wenn sie selbst unter der
    Schwelle lagen; ein ersetzter Treffer (oder Beleg), den der Abzug unter die Schwelle druckt (verdr), bringt seinen Nachfolger
    bzw. seine Regel trotzdem.
    Nur wenn der Vorgaenger OHNE den Abzug sichtbar gewesen waere (vis0 = IDs der Trefferliste ohne Abzug). Insgesamt hoechstens
    limit Eintraege (Vorangestellte fallen nie weg; gekuerzt wird zuerst bei dem, was auf main nicht sichtbar waere). -> (neue top-Liste, {id: {"ersetzt_durch"|"beleg_fuer": id}})."""
    if not ers_map and not bel_map:
        return top, {}
    by_id = {it[2]: it for it in top}
    davor, marker = {}, {}
    for it in top:
        nid, vor = it[2], []
        if nid not in vis0:
            continue
        if nid in ers_map:
            vor.append(ers_map[nid])
            marker.setdefault(nid, {})["ersetzt_durch"] = ers_map[nid]
        if nid in bel_map:
            vor.append(bel_map[nid])
            marker.setdefault(nid, {})["beleg_fuer"] = bel_map[nid]
        if vor:
            davor[nid] = list(dict.fromkeys(vor))
    verd = list(dict.fromkeys((tg, k) for tg, k in verdr if tg not in by_id))
    if not davor and not verd:
        return top, {}
    need = {i for v in davor.values() for i in v} | {i for i, _k in verd}
    need -= set(by_id)
    if need:
        for row in c.execute(_BEW_SQL, (uid, dbid, sorted(need))).fetchall():
            fa, sc_, f, _cr, _h, _lh, hv, _fa0, _s0 = bewerte(row, rel_of(row[0]))
            by_id[row[0]] = (sc_, fa["rel"], row[0], fa, f, hv)
    davor = {k: [i for i in v if i in by_id] for k, v in davor.items()}
    verd = [(i, k) for i, k in verd if i in by_id]
    flagged = set(ers_map) | set(bel_map)
    order = mb.ordnen([(it[2], it[0]) for it in top], davor, verd, limit,
                      opfer=({it[2] for it in top if it[2] not in vis0}, {it[2] for it in top if it[2] in flagged}))
    return [by_id[i] for i in order if i in by_id], marker


def _wahl(items, limit, w, quelle):
    """Treffer-Auswahl nach den Toren (Abstand zum Besten, Spezifitaets-Stufe, Rangfolge, Enthaltung) -> (top, verworfene Zeilen
    der Enthaltung, die schwache Kandidaten werden). 3123: Ablauf bei Handlungssatz bleibt von Abstand, Stufe und Enthaltung
    ausgenommen."""
    basis = items                                                   # 3123: Auswahl wie ohne Ablauf-Ausnahme (fuer die Enthaltung)
    if items and quelle == "embeddings" and w["rel_gap"] < 1:      # 2679: Abstand zum besten Treffer
        best = max(it[1] for it in items)
        basis = [it for it in items if it[1] >= best - w["rel_gap"]]
        items = [it for it in items if it[1] >= best - w["rel_gap"] or it[3].get("ablauf")]
    # 2715: Treffer unter spec_min (weicher Abschlag) kommen nachrangig - nur, wenn kein spezifischer da ist

    def spez(it):
        return it[3].get("spec") is None or it[3]["spec"] >= w["spec_min"]
    if any(spez(it) for it in items):
        items = [it for it in items if spez(it) or it[3].get("ablauf")]
    if any(spez(it) for it in basis):
        basis = [it for it in basis if spez(it)]
    top = rank(items, limit)
    # 2914: Enthaltung - passt selbst der beste Treffer nicht "wirklich", gibt es keinen echten Treffer: die verworfenen Zeilen
    # (ueber dem Mittel) werden schwache Kandidaten. 3123: entschieden wird wie ohne Ablauf-Ausnahme (basis); bei Enthaltung
    # bleiben nur Ablaeufe bei Handlungssatz als Treffer, alle anderen Zeilen werden wie bisher schwache Kandidaten.
    if top and quelle == "embeddings" and enthaelt_sich(basis, w):
        return rank([it for it in items if it[3].get("ablauf")], limit), \
            [it for it in items if not it[3].get("ablauf") and (it[3].get("spec") is None or it[3]["spec"] > 0)]
    return top, []


def recall(uid, text, projekt=None, limit=None, tok=None, now=None, count=True, voll=False, allow_snaps=False,
           _w=None, _ohne_dauer=False, _lesen=False, einblendung=False, archiv="nie", archiv_filter=(None, None, None)):
    """-> dict wie docs/MEMORY.md 5 (ohne kontext). 2679: zaehlt NICHT mehr (das macht recall_used), merkt sich die Treffer
    (count) fuer Dauerbrenner und recall_used; voll=False -> Ueberschriften (kurz statt inhalt).
    2816 (nur recall_eval, docs/MEMORY.md): _w = volle Gewichte statt der des Kontos, _ohne_dauer = Dauerbrenner-Abzug mit {}
    gerechnet, _lesen = rein lesend (kein Nachholen fehlender Vektoren, kein Hintergrund-Abgleich). Ohne diese Angaben
    ist alles wie vorher. 2918: einblendung = Hook-Einblendung (nur REST, v1_recall) - schreibt statt ein_ew/abrufe_ew die
    Zaehler hook_ew/einblendungen_ew; Ring (recall_used), Schatten, Graph-Puls und Antwort bleiben gleich.
    2675: archiv = "nie" (Standard) | "auto" | "immer" - Archiv-Treffer als eigenes Feld "archiv" (saga/memory_archiv.py);
    treffer, hinweis, Zaehler, Schatten und Graph bleiben byteweise wie ohne Archiv."""
    t0 = time.perf_counter()
    if not isinstance(text, str) or not text.strip():
        raise Fail(400, t("„text“ fehlt."))
    if projekt is not None and not isinstance(projekt, str):
        raise Fail(400, t("ungültige Angabe") + " (projekt)")
    if isinstance(limit, bool):
        raise Fail(400, t("ungültige Angabe") + " (limit)")
    try:
        limit = LIMIT_DEF if limit is None else int(limit)
    except (TypeError, ValueError):
        raise Fail(400, t("ungültige Angabe") + " (limit)")
    if not 1 <= limit <= LIMIT_MAX:
        raise Fail(400, t("„limit“: 1 bis {n}.", n=LIMIT_MAX))
    big = len(text) > ENVELOPE_SCAN
    text = strip_envelopes(text[:ENVELOPE_SCAN])     # 2715: Huellen weg, auch fuer alte Hook-Versionen
    cut = big or len(text) > TEXT_MAX
    from saga import memory_geheim               # 3986: Frage geschwaerzt (vor dem Kuerzen - sonst wird ein Token an der
    text = memory_geheim.schwaerzen(text)[0]     # Kante unkenntlich), bevor sie eingebettet, zwischengespeichert,
    cut = cut or len(text) > TEXT_MAX            # Marken koennen verlaengern
    text = text[:TEXT_MAX]
    #                                              als Stichwort in die Schatten-Spur oder in die Archiv-Suche geht
    now = now or time.time()
    ec = ecfg()
    model = model_key(ec)
    ms = {"embed": 0.0, "suche": 0.0}
    hint = None
    # Schritt 1 (kurz, Verbindung danach zurueck in den Pool): Bindung, Rechte, Spalten, fehlende Vektoren
    with _db() as c:
        b = binding(uid, c)
        if not b["db"]:
            raise _not_bound()
        _check(c, tok, uid, b["db"], "view")
        st = _db_state(c, uid, b["db"])
        if st is None:
            raise _db_gone()
        cols, _info = columns(st[0], b["map"])
        snaps, sens = excluded(c, uid, b["db"], cols, b["map"])
        sums = day_sums(c, uid, b["db"])          # 2807 B2: wie Schnappschuesse, aber nicht in "snaps" (wake/Art bleiben unberuehrt)
        snap_oid = snap_option(cols, b["map"])
        # 2807 B1: Schnappschuesse sonst immer aus der Suche; nur auf ausdrueckliche Anfrage (Stichwort) sind sie Treffer.
        # Dann bleiben Schatten und Zaehler aussen vor (snaps_in): "snaps" bleibt die echte Menge, damit keine Kante entsteht.
        snaps_in = allow_snaps and bool(snaps or sums) and wants_snaps(text, b["map"])
        fill_rows, more = [], False
        if model and not _lesen:
            fill = _missing(c, uid, b["db"], model, RECALL_FILL + 1)
            more = len(fill) > RECALL_FILL
            fill_rows = _live_rows(c, uid, b["db"], cols, fill[:RECALL_FILL]) if fill else []
    if not text.strip():                 # 2715: nur Huellen - kein Abruf, keine Spur, nichts gemerkt
        gs = round((time.perf_counter() - t0) * 1000, 1)
        return {"quelle": "embeddings" if model else "trigramm", "modell": model or None, "abgeschnitten": False,
                "treffer": [], "ms": {"embed": 0.0, "suche": 0.0, "gesamt": gs}, "hinweis": "systemtext"}
    w = b["weights"] if _w is None else _w
    quelle, qv = "trigramm", None
    # Schritt 2 (ohne Datenbank-Verbindung): Frage einbetten - Gesamtfrist query_timeout_ms; danach mit der Restzeit die
    # bis zu RECALL_FILL Zeilen ohne Vektor (scheitert das, holt sie der Hintergrund)
    if model:
        tmo = max(0.2, min(10.0, int(ec.get("query_timeout_ms") or 1200) / 1000))
        te = time.perf_counter()
        qv = _qget((model, text))
        if qv is None:
            try:
                qv = embed([text], ec, timeout=tmo)[0]
                _qput((model, text), qv)
                _errors.pop(uid, None)
            except EmbedError as ex:
                hint = "embed_timeout" if ex.code == "timeout" else "embed_error"
                _note_error(uid, ex)
        rest = tmo - (time.perf_counter() - te)
        if qv is not None and fill_rows and rest >= 0.1:
            try:
                mat = embed([r[1] for r in fill_rows], ec, timeout=rest)
                with _db() as c, c:
                    _upsert(c, uid, [(r[0], r[2], r[3]["abrufe"], r[3]["letzter_abruf"]) for r in fill_rows], model, mat)
                hint = "nachgeholt"
                if b.get("shadow"):              # 3984: auch ungezaehlt - der Vektor ist gespeichert, der Abgleich
                    schedule(uid, links=[r[0] for r in fill_rows], delay=1)    # haelt ihn fuer aktuell und verknuepft nicht mehr
            except EmbedError:
                more = True
        elif fill_rows:
            more = True
        ms["embed"] = (time.perf_counter() - te) * 1000
        if more:
            schedule(uid, whole=True, delay=0.5)
    # Schritt 3: Suche, Bewertung, Zaehler
    with _db() as c:
        ts = time.perf_counter()
        cand = {}
        v = rel = x = rr = None
        mu = None                                # 2679: mittlere Relevanz aller Zeilen fuer diese Frage (nur Embeddings)
        if qv is not None:
            v = vectors(c, uid, model)
            if len(v.ids) and v.mat.shape[1] == qv.shape[0]:
                quelle = "embeddings"
                rel = v.mat @ qv
                live = np.ones(len(v.ids), dtype=bool)
                if (snaps or sums) and not snaps_in:       # 2601: Schnappschuesse (+ 2807 B2 Tageszusammenfassungen) vor CAND_MAX
                    gone = snaps | sums
                    live = ~np.isin(v.ids, np.fromiter(gone, dtype=np.int64, count=len(gone)))
                    rel[~live] = -1.0
                nl = int(live.sum())
                mu = float(rel[live].mean()) if nl >= SPEC_N_MIN else MU_DEFAULT
                idx = np.nonzero(rel >= w["rel_min"])[0]
                if len(idx) > CAND_MAX:
                    idx = idx[np.argsort(-rel[idx])[:CAND_MAX]]
                cand = {int(v.ids[i]): float(rel[i]) for i in idx}
        if quelle == "trigramm":
            x = word_index(c, uid, b["db"], cols, None if snaps_in else snap_oid, sums=not snaps_in)
            rr = trgm_rel(x, text)
            best = sorted(((s, i) for i, s in rr.items() if s >= w["rel_min_trgm"]), reverse=True)[:CAND_MAX]
            cand = {x.ids[i]: s for s, i in best}
        items, scored, weak = [], {}, []
        dz = {}                                  # 2807 B3: Nutzlos-Abzug je Kandidat (auch fuer den Schatten)
        ew_n = ew_abrufe(c, uid, now, w) if cand and not _ohne_dauer else 0.0
        # 3123: Handlungssatz (Vorrang fuer Abloeufe) und Beziehungen ersetzt/belegt der Kandidaten ({} ohne Kanten)
        rmax = 0.0

        def rel_of(nid):
            """rel einer beliebigen Zeile zur Frage (fuer Nachfolger/Regeln, die nicht unter den Kandidaten sind)."""
            if rel is not None and v is not None:
                i_ = int(np.searchsorted(v.ids, nid))
                return float(rel[i_]) if i_ < len(v.ids) and int(v.ids[i_]) == nid else 0.0
            if rr is not None and x is not None:
                return float(rr.get(x.pos.get(nid), 0.0))
            return 0.0

        handlung = bool(cand) and w["ablauf_bonus"] > 0 and mb.ist_handlung(text)
        rmin_e = w["ersetzt_rel_min"] or (w["rel_min_trgm"] if quelle == "trigramm" else w["rel_min"])
        ers_map, bel_map = _bezug_zu(c, uid, b["db"], cols, cand, text, snaps | sums | sens, now,
                                     lambda n: rel_of(n) >= rmin_e)[1:3] if cand else ({}, {})
        verdr = []                               # 3123: Treffer, die der Abzug (ersetzt/Beleg) unter die Schwelle drueckt: (Vorgaenger, Nachfolger bzw. Regel, Score ohne Abzug)
        pre = []                                 # 3123: abgewertete Zeilen, die ohne Abzug Treffer waeren (Tupel wie items, mit Score ohne Abzug)

        def bewerte(row, relv):
            """Eine Zeile bewerten -> (fa, s, f, created, h, lh, hat_vektor, fa0, s0): fa0/s0 = ohne Abzug fuer ersetzt/belegt."""
            nid, title, props, created, hits, lh, ein, gen, eat = row
            f = fields_of(cols, title, _json_load(props, {}))
            h = hits if hits is not None else int(f["abrufe"] or 0)
            if not _ohne_dauer and ein:
                k_ = ew_decay(eat, now, w)
                m_ = dauer_malus(ein * k_, (gen or 0) * k_, ew_n, relv, w, titel_trifft(text, f["titel"]), relv >= rmax)
                if m_:
                    dz[nid] = m_
            kw = dict(spec=None if mu is None else relv - mu, dauer=dz.get(nid, 0.0), art=f["art"], handlung=handlung)
            fa = factors(relv, now, created, h, lh, f["letzter_abruf"], f["datum"], f["wichtigkeit"], projekt, f["projekt"], w,
                         ersetzt=nid in ers_map, beleg=nid in bel_map, **kw)
            sc_ = score(fa, w)
            if nid in ers_map or nid in bel_map:
                fa0 = factors(relv, now, created, h, lh, f["letzter_abruf"], f["datum"], f["wichtigkeit"], projekt, f["projekt"], w, **kw)
                return fa, sc_, f, created, h, lh, hits is not None, fa0, score(fa0, w)
            return fa, sc_, f, created, h, lh, hits is not None, None, None

        if cand:
            rows_ = c.execute(_BEW_SQL, (uid, b["db"], list(cand))).fetchall()
            rmax = max((cand[r_[0]] for r_ in rows_), default=0.0)      # 2807 B3: beste rel der Frage (Ausnahme vom Abzug)
            for row in rows_:
                nid = row[0]
                fa, s, f, created, h, lh, hv, fa0, s0 = bewerte(row, cand[nid])
                scored[nid] = (s, fa, f, created, h, lh)
                if is_hit(fa, s, w, quelle):
                    items.append((s, fa["rel"], nid, fa, f, hv))
                elif fa.get("spec") is None or fa["spec"] > 0:      # 2701: ueber dem Mittel der Frage
                    weak.append((s, fa["rel"], nid, fa, f, hv))
                if fa0 is not None and is_hit(fa0, s0, w, quelle):
                    pre.append((s0, fa0["rel"], nid, fa0, f, hv))
                    if not is_hit(fa, s, w, quelle):
                        verdr += [(nid, tg, s0) for tg in (ers_map.get(nid), bel_map.get(nid)) if tg is not None]
        top, verw = _wahl(items, limit, w, quelle)
        weak += verw
        # 3123: Nachfolger ersetzter und Regeln von Belegen vorn einblenden - nur fuer Vorgaenger, die OHNE den Abzug in der
        # sichtbaren Trefferliste (nach allen Toren und Kappung) gestanden haetten; Zaehler/Ring sehen sie als gezeigt
        extra, top_basis = {}, top
        if ers_map or bel_map:
            fl_ = {it[2] for it in pre}
            top0, _v0 = _wahl([it for it in items if it[2] not in fl_] + pre, limit, w, quelle)
            vis0 = {it[2] for it in top0}
            verdr = [(tg, s0) for nid_, tg, s0 in verdr if nid_ in vis0] if top0 else []
            if top or verdr:
                top, extra = _bezug_einblenden(c, uid, b["db"], ers_map, bel_map, top, verdr, limit, bewerte, rel_of, vis0)
        # 2701 (docs/MEMORY.md 4.2): scheitern alle Kandidaten an den Toren, kommen statt einer stummen leeren Liste die
        # besten ueber dem Mittel der Frage als "schwach" - nicht im kontext (Hooks), nicht im Schatten, nicht im Graph-Puls
        shown = top or rank(weak, min(limit, SCHWACH_MAX))
        is_weak = bool(shown) and not top
        ms["suche"] = (time.perf_counter() - ts) * 1000
        if count and shown and not snaps_in:     # 2679: nur merken - gezaehlt wird erst mit recall_used (count_used)
            _ring_push(uid, [x_[2] for x_ in shown], now)
        if count and not snaps_in:               # 2807 B3: dauerhafte Zaehler (Abrufe des Kontos, gezeigte Zeilen); 2918: Hook getrennt
            _ew_recall(c, uid, [(x_[2], x_[4]["abrufe"], x_[5]) for x_ in shown], now, w, einblendung=bool(einblendung))
        # 2.6 (Bugs-DB 2603): Schattenmodus - nach dem Commit der Zaehler, eigenes try/except, Antwort unveraendert
        sh = None
        if count and b.get("shadow") and not snaps_in:
            from saga import memory_shadow
            tsh = time.perf_counter()
            sh = memory_shadow.evaluate(c, uid, {
                "w": w, "quelle": quelle, "now": now, "projekt": projekt, "lim": limit, "text": text, "db": b["db"], "cols": cols,
                "snaps": snaps | sums, "sens": sens, "cand": cand, "scored": scored, "top": top_basis, "v": v, "rel": rel, "x": x, "rr": rr,
                "n_rows": rows_count(uid), "t_shadow": tsh, "mu": mu, "dauer": dz})
            ms["schatten"] = (time.perf_counter() - tsh) * 1000
        # 2.6 (Bugs-DB 2595): offene Graph-Ansichten der Besitzerin lassen die Treffer kurz pulsieren - nach dem Commit,
        # nur an ihre eigenen Verbindungen, nur IDs (nie Titel/Inhalte; docs/MEMORY.md 10); 2603: + "schatten" (nur neu)
        if count and (top or (sh and sh["neu"])):
            data = {"ids": [x_[2] for x_ in top]}
            if sh and sh["neu"]:
                data["schatten"] = sh["neu"]
            bus.emit("direct", {"uids": [uid], "typ": "memory.recalled", "data": data})
    det = _details_of(uid, [x_[2] for x_ in shown]) if voll and shown else {}
    out = []
    for s, _r, nid, fa, f, _h in shown:
        wi = f["wichtigkeit"]
        e = {"id": nid, "titel": f["titel"]}
        if voll:
            e["inhalt"] = f["inhalt"][:CONTENT_MAX]
            if det.get(nid):                     # 2691: Seiteninhalt (Markdown), gekappt
                e["details"] = det[nid][:DETAILS_OUT_MAX]
                if len(det[nid]) > DETAILS_OUT_MAX:
                    e["details_abgeschnitten"] = True
        else:
            e["kurz"] = kurz(f["inhalt"])
        e.update({"projekt": f["projekt"], "art": f["art"], "herkunft": f["herkunft"]})
        if vertrauen(f["herkunft"]) == "fremd":          # 2819: fremde Quelle - nur Kennzeichnung, der score bleibt gleich
            e["fremd"] = True
        if voll:
            e["schlagworte"] = f["schlagworte"]
        e.update({"datum": f["datum"], "wichtigkeit": (int(wi) if wi is not None and wi == int(wi) else wi),
                  "score": round(s, 4), "gruende": {k: round(v, 4) for k, v in fa.items()}})
        if nid in extra:                         # 3123: ersetzt_durch / beleg_fuer (der Nachfolger bzw. die Regel steht davor)
            e.update(extra[nid])
        if is_weak:
            e["schwach"] = True
        out.append(e)
    ms["gesamt"] = (time.perf_counter() - t0) * 1000
    res = {"quelle": quelle, "modell": model or None, "abgeschnitten": cut, "treffer": out,
           "ms": {k: round(v, 1) for k, v in ms.items()}}
    if hint or is_weak:
        res["hinweis"] = hint or "schwach"
    if archiv != "nie" and not _lesen:          # 2675: Archiv als zweite Liste (eigenes Feld, nie in treffer)
        from saga import memory_archiv
        memory_archiv.zu_recall(uid, res, text, qv, model if qv is not None else None, archiv, tok, limit, archiv_filter, voll,
                                count and not snaps_in, now)
    return res


def graph_rows(c, uid, ids):
    """Graph (2.6, Bugs-DB 2595, docs/MEMORY.md 10): Abruf-Zaehler der Zeilen der EIGENEN gebundenen Gedaechtnis-Datenbank
    der ansehenden Person -> {"db", "now", "rows": [[id, hits, last_hit|None]]} oder None (nichts gebunden, Datenbank weg).
    ids: Knoten des Graphen (nur deren Zeilen). Live aus mem_vec (nicht aus der 10-min-Spiegelung), eine Abfrage fuer alle
    Zeilen. mem_vec gehoert immer dem Konto der Zeile (uid) - fuer freigegebene Seiten anderer gibt es hier nie Zaehler."""
    b = binding(uid, c)
    dbid = b["db"]
    st = _db_state(c, uid, dbid) if dbid else None
    if st is None:
        return None
    rows = c.execute("SELECT v.note_id, v.hits, v.last_hit FROM mem_vec v JOIN note n ON n.id = v.note_id AND n.uid = v.uid "
                     "WHERE v.uid=? AND n.parent_id=? AND (v.hits > 0 OR v.last_hit IS NOT NULL) ORDER BY v.note_id",
                     (uid, dbid)).fetchall()
    now = time.time()
    out = {"db": dbid, "now": int(now),
           "rows": [[nid, max(0, int(h or 0)), int(lh) if lh is not None else None] for nid, h, lh in rows if nid in ids]}
    # 2.6 (Bugs-DB 2601/2603, docs/MEMORY.md 10.4): Ich-Kern, Schnappschuesse, Schattenmodus (Links, Schatten-Treffer 24 h)
    cols, _ = columns(st[0], b["map"])
    snaps, _sens = excluded(c, uid, dbid, cols, b["map"])
    out["core"] = b["core"] if b["core"] in ids else None
    out["snap"] = sorted(i for i in snaps if i in ids)
    out["shadow"] = b["shadow"] is not None
    if out["shadow"]:
        from saga import memory_shadow
        out.update(memory_shadow.graph_part(c, uid, ids, now))
    return out


def _opt_match(p, v):
    low = str(v).strip().casefold()
    for o in p.get("options") or []:
        if isinstance(o, dict) and str(o.get("name") or "").strip().casefold() == low:
            return o.get("id")
    return None


def _opt_names(p):
    return [str(o.get("name") or "") for o in p.get("options") or [] if isinstance(o, dict)][:100]


def _create_row(uid, dbid, titel, props, tok=None, markdown=None, blocks=None):
    """Zeile in der gebundenen Datenbank anlegen (remember, nap) -> id. Mit Token: Bereich "memory" reicht fuer genau diese
    Zeile (Rechte/roots pruefte _check, die Zeilen-Pruefungen von row_create laufen mit write:db fuer diesen einen Aufruf).
    2691: markdown = Seiteninhalt - ueber den normalen Speicherpfad (pages._note_update: rev, Versionen, note.saved,
    page.content) wie create_row/create_page; scheitert er, kommt die halbe Zeile in den Papierkorb.
    3730: blocks = fertige Bloecke, die hinter dem Markdown stehen (nap: volle Fassung woertlich, nie als Markdown gelesen)."""
    if tok is not None:
        from saga import apitok
        wt = apitok.Tok(tok.id, tok.uid, tok.name, tok.prefix, set(tok.scopes) | {"read:db", "write:db"}, tok.roots, tok.expires,
                        grant_id=getattr(tok, "grant_id", None))
        b = {"title": titel, "properties": props}
        if blocks:
            b["blocks"] = (api_v1.md_to_blocks(markdown, api_v1.MdFiles(wt, uid)) if markdown else []) + blocks
        elif markdown:
            b["markdown"] = markdown
        _st, d2 = api_v1.row_create(wt, dbid, b)
        return d2["id"]
    from saga.pages import _note_update, _Reply, note_create, note_trash
    body = json.dumps({"blocks": (api_v1.md_to_blocks(markdown) if markdown else []) + (blocks or [])}, ensure_ascii=False) if markdown or blocks else None   # vorher pruefen
    r = note_create(uid, {"title": titel, "parent_id": dbid, "props": props})
    dd = json.loads(r.body)
    if r.status_code >= 400:
        raise Fail(r.status_code, dd.get("error") or "error")
    if body is not None:
        try:
            api_v1._relay(_note_update(uid, dd["id"], {"body": body, "format": "blocks"}))
        except (_Reply, Fail) as ex:
            note_trash(uid, dd["id"])                 # halbe Zeile nicht stehen lassen
            if isinstance(ex, Fail):
                raise
            api_v1._relay(ex.resp)
            raise Fail(500, "error")
    return dd["id"]


REMEMBER_HINT = ("projekt", "art", "schlagworte", "wichtigkeit", "valenz", "erregung")    # 2601/2603: "fehlt" bei remember
NUM_RANGE = {"wichtigkeit": (0, 10), "valenz": (-1, 1), "erregung": (0, 1)}


def _add_hint(out, h):
    out["hinweis"] = (out["hinweis"] + " " + h) if out.get("hinweis") else h


def _field_options(cols, mp, fields):
    """2601/2603/2626: gueltige Optionen der Auswahlfelder unter fields (Art ohne die Schnappschuss-Option; Schlagworte als
    Text-Spalte ohne Liste) -> {feld: [namen]}."""
    opts = {}
    so = snap_option(cols, mp) if cols.get("art") else None
    snap_name = _opt_name(cols["art"], so) if so else None
    for f in ("projekt", "art", "schlagworte"):
        if f in fields and cols.get(f) and cols[f]["type"] in ("select", "multi_select"):
            opts[f] = [n for n in _opt_names(cols[f]) if not (f == "art" and snap_name is not None and n == snap_name)]
    return opts


def _remember_hint(out, more=()):
    """Hinweis zu fehlenden Feldern an einen vorhandenen Hinweis (aehnlich) anhaengen, dann (2691) die Hinweise zu Inhalt
    und Titel (more) -> out."""
    if out.get("fehlt"):
        _add_hint(out, t("Bitte ergänzen (update_row): {felder} – gültige Werte unter „optionen“.", felder=", ".join(out["fehlt"])))
    for h in more:
        _add_hint(out, h)
    return out


OPT_SIM_MIN = 0.25               # 2807: Wortaehnlichkeit (Trigramm), ab der ein vorhandener Wert als Vorschlag gilt
TAG_GENERAL_SHARE = 0.10         # 2807: Schlagwort ist "sehr allgemein", wenn es in so vielen Zeilen steht (ab COMMON_N_MIN Zeilen)
TAG_SUGGEST_MAX = 5


def _opt_similar(v, names, n=3):
    """2807: die aehnlichsten vorhandenen Optionsnamen zu v (Trigramm-Jaccard, Enthaltensein zaehlt mindestens 0,6)."""
    a = str(v or "").strip().casefold()
    if not a:
        return []
    ta, out = trigrams(a), []
    for nm in names:
        b = str(nm).strip().casefold()
        if not b or b == a:
            continue
        tb = trigrams(b)
        r = len(ta & tb) / len(ta | tb)
        if len(a) >= 3 and len(b) >= 3 and (a in b or b in a):
            r = max(r, 0.6)
        if r >= OPT_SIM_MIN:
            out.append((-r, nm))
    return [nm for _r, nm in sorted(out)[:n]]


def _tag_suggestions(c, uid, dbid, cols, used, projekt, near_ids):
    """2807: Schlagwort-Vorschlaege fuer eine Erinnerung mit keinen oder nur sehr allgemeinen Schlagworten: die Schlagworte der
    aehnlichsten vorhandenen Erinnerungen (near_ids, beste zuerst), ohne bereits gesetzte und ohne sehr allgemeine.
    -> (allgemein?, [namen]). Nichts wird gesetzt."""
    if not cols.get("schlagworte"):
        return False, []
    rows = [fields_of(cols, ti, _json_load(pr, {})) for _i, ti, pr, _cr in c.execute(_ROWS_SQL, (uid, dbid)).fetchall()]
    cnt = {}
    for f in rows:
        for x in set(f["schlagworte"]):
            cnt[x.casefold()] = cnt.get(x.casefold(), 0) + 1
    big = len(rows) >= COMMON_N_MIN

    def general(x):
        k = x.casefold()
        return (projekt and k == str(projekt).casefold()) or (big and cnt.get(k, 0) >= TAG_GENERAL_SHARE * len(rows))
    used = [x for x in used if x.strip()]
    if used and not all(general(x) for x in used):
        return False, []
    have = {x.casefold() for x in used}
    score = {}
    for rank, i in enumerate(near_ids):
        r = next((f for _i, _t, _h, f in _live_rows(c, uid, dbid, cols, [i])), None)
        if r and vertrauen(r["herkunft"]) == "fremd":     # 2819: Schlagworte fremder Nachbarn werden nie vorgeschlagen
            continue
        for x in (r["schlagworte"] if r else []):
            if x.casefold() not in have and not general(x):
                score[x] = score.get(x, 0) + 1.0 / (rank + 1)
    return True, [x for x, _s in sorted(score.items(), key=lambda z: (-z[1], z[0]))[:TAG_SUGGEST_MAX]]


def common_words(c, uid, dbid, cols, snap=None, now=None):
    """2691: -> (N, {wort: Zeilen}) aus dem Wortindex (Titel, Inhalt, Schlagworte, Projekt, Seiteninhalt). Fuer die
    Titel-Pruefung darf er bis COMMON_TTL s alt sein (Dokumentfrequenz aendert sich mit einer Zeile kaum) - sonst neu."""
    now = now or time.time()
    with _wlock:
        x = _wcache.get(uid)
    if x is None or x.stamp[0] != dbid or now - (getattr(x, "built", None) or 0) > COMMON_TTL:
        x = word_index(c, uid, dbid, cols, snap)
    return len(x.ids), x.word_rows


def title_general(titel, n=0, df=None):
    """2691: Titel zu allgemein? -> True bei weniger als TITEL_WORTE_MIN bedeutungstragenden Woertern (ab 3 Zeichen, ohne
    Fuellwoerter) oder wenn ab COMMON_N_MIN Zeilen jedes dieser Woerter in mindestens COMMON_SHARE der Zeilen steht."""
    kws = keywords(titel)
    if len(kws) < TITEL_WORTE_MIN:
        return True
    if n < COMMON_N_MIN or not df:
        return False
    lim = COMMON_SHARE * n
    return all(len(df.get(w, ())) >= lim for w in kws)


def kanal_text(tok, weg):
    """2819: Kanal einer neuen Erinnerung - kommt nur aus dem Aufruf (Weg MCP/REST, Art und Name des Tokens), nie aus Inhalt
    oder Parametern."""
    if tok is None:
        return "intern"
    art = "OAuth" if getattr(tok, "grant_id", None) or str(tok.prefix or "").startswith("sgo_") else "Token"
    name = " ".join(str(tok.name or "").split())[:60]
    return " · ".join(x for x in (weg or "API", art, name) if x)


# --- 3123: Beziehungen ersetzt / belegt schreiben (remember, update_row) ---------------------------------------------
def _bezug_ids(a, key, vorhanden=()):
    """Parameter ersetzt / beleg_fuer -> Liste eindeutiger IDs, None = nicht angegeben ([] = leeren/keine). Hoechstens
    EDGE_MAX; mehr nur, wenn alle schon so gespeichert sind (4258: zurueckgeholte Zeilen, gelesene Liste zurueckschreiben)."""
    v = a.get(key)
    if v is None:
        return None
    if isinstance(v, int) and not isinstance(v, bool):
        v = [v]
    if not isinstance(v, list) or not all(isinstance(x, int) and not isinstance(x, bool) and 0 < x < 2 ** 63 for x in v) \
            or len(v) > mb.EDGE_MAX and not (set(v) <= set(vorhanden) and len(v) == len(set(v))):
        raise Fail(400, t("ungültige Angabe") + f" ({key})")
    return list(dict.fromkeys(v))


def _bezug_pruefen(c, uid, dbid, ids, key, eigene=None):
    """Alle ids sind lebende Erinnerungen der Gedaechtnis-Datenbank und nicht die Zeile selbst, sonst 400 (vor dem Schreiben)."""
    if not ids:
        return
    if eigene is not None and eigene in ids:
        raise Fail(400, t("ungültige Angabe") + f" ({key})")
    live = _live_ids(c, uid, dbid, ids)
    bad = [i for i in ids if i not in live]
    if bad:
        raise Fail(400, t("„{k}“: keine Erinnerung der Gedächtnis-Datenbank: {ids}", k=key, ids=", ".join(str(i) for i in bad[:5])),
                   "unknown_row")


def _bezug_schreiben(uid, nid, ersetzt, beleg, stand_db=None, now=None):
    """Kanten nid -> ids anlegen (vorhandene bleiben); None = diese Art unberuehrt. Erinnerungen selbst bleiben unveraendert.
    stand_db (update_row, ID der Gedaechtnis-Datenbank): die Liste ist der neue Stand, [] entfernt - aber nur unter dem,
    was get_page nennt (lebende Zeilen dieser Datenbank). 4258: Kanten zu archivierten, geloeschten oder verschobenen
    Zeilen bleiben (wer die gelesene Liste zurueckschreibt, verliert sie sonst still); Kanten zu endgueltig geloeschten
    Seiten fallen dabei weg. -> {art: Zahl der behaltenen verborgenen Kanten} (nur Arten mit welchen)."""
    now = now or time.time()
    behalten = {}
    with _db() as c, c:
        for art, key, ids in ((mb.EDGE_ERSETZT, "ersetzt", ersetzt), (mb.EDGE_BELEGT, "beleg_fuer", beleg)):
            if ids is None:
                continue
            if stand_db is not None:
                alt = [r[0] for r in c.execute("SELECT nach FROM mem_bezug WHERE uid=? AND von=? AND art=?", (uid, nid, art)).fetchall()]
                if alt:
                    live = _live_ids(c, uid, stand_db, alt)
                    da = {r[0] for r in c.execute("SELECT id FROM note WHERE id = ANY(?)", (alt,)).fetchall()}
                    for x in alt:
                        if x in live or x not in da:
                            c.execute("DELETE FROM mem_bezug WHERE uid=? AND von=? AND nach=? AND art=?", (uid, nid, x, art))
                    if da - live:
                        behalten[key] = len(da - live)
            for i in ids:
                c.execute("INSERT INTO mem_bezug (von, nach, art, uid, angelegt) VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING",
                          (nid, i, art, uid, now))
    return behalten


def bezug_lesen(tok, rid):
    """4066: Beziehungen einer Erinnerung fuer get_page -> {"ersetzt"?, "ersetzt_durch"?, "beleg_fuer"?} (IDs lebender Zeilen).
    Nur eigene Gedaechtnis-Zeilen und Token mit Bereich "memory", das die gebundene Datenbank lesen darf (wie recall; mit
    roots auf nur einzelne Zeilen also nie), sonst {}. Archivierte und geloeschte Zeilen fehlen; update_row laesst die
    Beziehungen zu ihnen stehen (4258, _bezug_schreiben)."""
    if not tok.has("memory"):
        return {}
    with _db() as c:
        b = binding(tok.uid, c)
        if not b["db"] or not _live_ids(c, tok.uid, b["db"], [rid]):
            return {}
        try:
            _check(c, tok, tok.uid, b["db"], "view")      # roots: ohne die Datenbank keine IDs anderer Zeilen
        except Fail:
            return {}
        rows = c.execute("SELECT von, nach, art FROM mem_bezug WHERE uid=? AND (von=? OR nach=?)", (tok.uid, rid, rid)).fetchall()
        live = _live_ids(c, tok.uid, b["db"], {x for r in rows for x in r[:2]})
    out = {}
    for von, nach, art in rows:
        if von == rid and nach in live:
            out.setdefault("ersetzt" if art == mb.EDGE_ERSETZT else "beleg_fuer", []).append(nach)
        elif nach == rid and von in live and art == mb.EDGE_ERSETZT:
            out.setdefault("ersetzt_durch", []).append(von)
    return {k: sorted(v) for k, v in out.items()}


def bezug_vorbereiten(tok, rid, a):
    """MCP update_row mit ersetzt / beleg_fuer: alles pruefen, BEVOR die Zeile geaendert wird -> (ersetzt, beleg_fuer).
    Nur fuer Zeilen der eigenen Gedaechtnis-Datenbank und Token mit Bereich "memory"."""
    if not tok.has("memory"):
        raise Fail(403, t("Dafür braucht der Token den Bereich „memory“ (Gedächtnis)."))
    with _db() as c:
        b = binding(tok.uid, c)
        if not b["db"]:
            raise _not_bound()
        _check(c, tok, tok.uid, b["db"], "edit")
        if not _live_ids(c, tok.uid, b["db"], [rid]):
            raise Fail(400, t("„id“ ist keine Erinnerung der Gedächtnis-Datenbank."))
        alt = {mb.EDGE_ERSETZT: set(), mb.EDGE_BELEGT: set()}
        for nach, art in c.execute("SELECT nach, art FROM mem_bezug WHERE uid=? AND von=?", (tok.uid, rid)).fetchall():
            alt.setdefault(art, set()).add(nach)
        ersetzt, beleg = _bezug_ids(a, "ersetzt", alt[mb.EDGE_ERSETZT]), _bezug_ids(a, "beleg_fuer", alt[mb.EDGE_BELEGT])
        _bezug_pruefen(c, tok.uid, b["db"], ersetzt, "ersetzt", rid)
        _bezug_pruefen(c, tok.uid, b["db"], beleg, "beleg_fuer", rid)
    return ersetzt, beleg


def bezug_setzen(tok, rid, ersetzt, beleg):
    """Nach dem Aendern der Zeile: die geprueften Beziehungen als neuen Stand speichern -> Antwortteil fuer update_row.
    "verborgen_behalten" (4258) nur ohne Seitenbeschraenkung: verschobene Ziele koennen ausserhalb der roots liegen."""
    with _db() as c:
        dbid = binding(tok.uid, c)["db"]
    behalten = _bezug_schreiben(tok.uid, rid, ersetzt, beleg, stand_db=dbid or 0)
    out = {}
    if ersetzt is not None:
        out["ersetzt"] = ersetzt
    if beleg is not None:
        out["beleg_fuer"] = beleg
    if behalten and tok.roots is None:
        out["verborgen_behalten"] = behalten
    return out


def remember(uid, a, tok=None, weg=None):
    """Neue Erinnerung -> (201, dict wie docs/MEMORY.md 5). weg: "MCP" | "REST" (nur fuer die Spalte Kanal)."""
    from saga.notes import clean_date
    if not isinstance(a, dict):
        raise Fail(400, t("ungültige Angabe"))
    titel = str(a.get("titel") or "").strip()[:300] if isinstance(a.get("titel"), (str, type(None))) else None
    inhalt = a.get("inhalt")
    if not titel:
        raise Fail(400, t("„titel“ fehlt."))
    if not isinstance(inhalt, str) or not inhalt.strip():
        raise Fail(400, t("„inhalt“ fehlt."))
    if len(inhalt) > CONTENT_MAX:
        raise Fail(400, t("„inhalt“: höchstens {n} Zeichen.", n=CONTENT_MAX))
    details = a.get("details")                   # 2691: voller Kontext -> Seiteninhalt der Zeile (Markdown)
    if details is not None and not isinstance(details, str):
        raise Fail(400, t("ungültige Angabe") + " (details)")
    details = (details or "").strip()
    if len(details) > DETAILS_MAX:
        raise Fail(400, t("„{k}“: höchstens {n} Zeichen.", k="details", n=DETAILS_MAX))
    if details:
        api_v1.md_to_blocks(details)             # kaputtes Markdown -> 400, bevor etwas angelegt ist
    ersetzt_ids, beleg_ids = _bezug_ids(a, "ersetzt"), _bezug_ids(a, "beleg_fuer")      # 3123
    with _db() as c:
        b = binding(uid, c)
        if not b["db"]:
            raise _not_bound()
        _check(c, tok, uid, b["db"], "edit")
        st = _db_state(c, uid, b["db"])
        if st is None:
            raise _db_gone()
        zone = _acct(c, uid)[1]
        _bezug_pruefen(c, uid, b["db"], ersetzt_ids, "ersetzt")          # 3123: vor dem Anlegen
        _bezug_pruefen(c, uid, b["db"], beleg_ids, "beleg_fuer")
    cols, _info = columns(st[0], b["map"])
    if not cols.get("inhalt"):
        raise Fail(400, t("Die Gedächtnis-Datenbank hat keine Text-Spalte „{name}“.", name=b["map"]["inhalt"]), "missing_column")
    props, ignored, unknown, options = {cols["inhalt"]["id"]: inhalt.strip()}, [], {}, {}
    for f in ("projekt", "art"):
        v = a.get(f)
        if v in (None, ""):
            continue
        if not isinstance(v, str):
            raise Fail(400, t("ungültige Angabe") + f" ({f})")
        if not cols.get(f):
            ignored.append(f)
            continue
        oid = _opt_match(cols[f], v)
        if oid is None:
            unknown[f] = [v.strip()[:100]]
            options[f] = _opt_names(cols[f])
        else:
            props[cols[f]["id"]] = oid
    tags = a.get("schlagworte")
    if isinstance(tags, str):
        tags = [x for x in (y.strip() for y in tags.split(",")) if x]
    if tags not in (None, []):
        if not isinstance(tags, list) or len(tags) > 20 or not all(isinstance(x, str) and x.strip() for x in tags):
            raise Fail(400, t("ungültige Angabe") + " (schlagworte)")
        if not cols.get("schlagworte"):
            ignored.append("schlagworte")
        elif cols["schlagworte"]["type"] == "text":
            props[cols["schlagworte"]["id"]] = ", ".join(x.strip() for x in tags)
        else:
            ids, bad = [], []
            for x in tags:
                oid = _opt_match(cols["schlagworte"], x)
                (bad.append(x.strip()[:100]) if oid is None else ids.append(oid))
            if bad:
                unknown["schlagworte"] = bad
                options["schlagworte"] = _opt_names(cols["schlagworte"])
            else:
                props[cols["schlagworte"]["id"]] = list(dict.fromkeys(ids))
    for f, (lo, hi) in NUM_RANGE.items():
        v = a.get(f)
        if v is None:
            continue
        x = _num(v)
        if x is None or not lo <= x <= hi:
            raise Fail(400, t("„{k}“: Zahl von {a} bis {b}.", k=f, a=lo, b=hi))
        if not cols.get(f):
            ignored.append(f)
        else:
            props[cols[f]["id"]] = int(x) if x == int(x) else x
    d = a.get("datum")
    if d is not None:
        try:
            d = clean_date(d) if isinstance(d, str) else None
        except ValueError:
            d = None
        if d is None:
            raise Fail(400, t("ungültiges Datum"))
    if cols.get("datum"):
        props[cols["datum"]["id"]] = d or datetime.now(zone).date().isoformat()     # Tag in der Konto-Zeitzone
    elif d is not None:
        ignored.append("datum")
    sv = a.get("sensibel")                       # 2603: Kontrollkaestchen "Sensibel"
    if sv is not None:
        if not isinstance(sv, bool):
            raise Fail(400, t("ungültige Angabe") + " (sensibel)")
        if not cols.get("sensibel"):
            ignored.append("sensibel")
        elif sv:
            props[cols["sensibel"]["id"]] = True
    hv = a.get("herkunft")                       # 2819: nur aus diesem Parameter, nie aus dem Text von titel/inhalt/details
    if hv is not None and not isinstance(hv, str):
        raise Fail(400, t("ungültige Angabe") + " (herkunft)")
    if hv is not None and hv.strip():
        hn = next((h for h in HERKUNFT if h.casefold() == hv.strip().casefold()), None)
        if hn is None:
            unknown["herkunft"] = [hv.strip()[:100]]
            options["herkunft"] = list(HERKUNFT)
        elif not cols.get("herkunft"):
            ignored.append("herkunft")
        else:
            oid = next((o for o in (_opt_match(cols["herkunft"], x) for x in HERKUNFT_GLEICH.get(hn, (hn,))) if o is not None), None)
            if oid is None:
                unknown["herkunft"] = [hn]
                options["herkunft"] = _opt_names(cols["herkunft"])
            else:
                props[cols["herkunft"]["id"]] = oid
    elif cols.get("herkunft"):                   # Standard: Marin, sonst Assistent (3722) - fehlen beide, bleibt es leer (= unbekannt)
        oid = next((o for o in (_opt_match(cols["herkunft"], x) for x in HERKUNFT_GLEICH[HERKUNFT_STD]) if o is not None), None)
        if oid is not None:
            props[cols["herkunft"]["id"]] = oid
    if cols.get("kanal"):
        props[cols["kanal"]["id"]] = kanal_text(tok, weg)
    if cols.get("abrufe"):
        props[cols["abrufe"]["id"]] = 0
    # 2626: Pflichtfelder (Einstellungen > Gedaechtnis, ab Werk keine) - nur Felder mit passender Spalte; ein unbekannter
    # Auswahl-Wert zaehlt als unbekannt, nicht als fehlend
    need = [f for f in b["required"] if cols.get(f) and cols[f]["id"] not in props and f not in unknown]
    if unknown:
        extra = {"unbekannt": unknown, "optionen": options}
        if need:
            extra["fehlt"] = need
            for f, v in _field_options(cols, b["map"], need).items():
                extra["optionen"].setdefault(f, v)
        # 2807: aehnlichster vorhandener Wert je unbekanntem Wert + Weg, ein neues Schlagwort anzulegen
        sim = {f: {v: _opt_similar(v, options.get(f) or []) for v in vs} for f, vs in unknown.items()}
        sim = {f: {v: m for v, m in d.items() if m} for f, d in sim.items()}
        sim = {f: d for f, d in sim.items() if d}
        if sim:
            extra["aehnlichste"] = sim
        msg = t("Unbekannte Auswahl-Werte – Saga legt keine neuen an. Bitte einen vorhandenen Wert nehmen oder weglassen.")
        if sim:
            msg += " " + t("Ähnlichster vorhandener Wert: {liste}.", liste="; ".join(f"{f}: {v} → {', '.join(m)}"
                                                                                   for f, d in sim.items() for v, m in d.items()))
        if "schlagworte" in unknown:
            msg += " " + t("Ein neues Schlagwort legt man vorher an: update_database_schema mit add_options für die Eigenschaft „{name}“.",
                           name=b["map"]["schlagworte"])
            extra["neu_anlegen"] = {"tool": "update_database_schema", "parameter": "add_options", "eigenschaft": b["map"]["schlagworte"]}
        raise Fail(400, msg, "unknown_option", extra=extra)
    if need:
        extra = {"fehlt": need}
        opts = _field_options(cols, b["map"], need)
        if opts:
            extra["optionen"] = opts
        rng = {f: list(NUM_RANGE[f]) for f in need if f in NUM_RANGE}
        if rng:
            extra["bereiche"] = rng
        raise Fail(400, t("Pflichtfelder fehlen: {felder} – nichts angelegt. Bitte mit diesen Feldern erneut aufrufen (gültige Werte unter „optionen“ bzw. „bereiche“).",
                          felder=", ".join(need)), "missing_fields", extra=extra)
    # 2691: Hinweise (blockieren nie) - langer inhalt ohne details, zu allgemeiner Titel (vor dem Anlegen: Woerter des
    # vorhandenen Bestands)
    more = []
    if not details and len(inhalt.strip()) > INHALT_LANG:
        more.append(t("„inhalt“ ist lang – besser eine Kurzfassung (1–2 Zeilen) in inhalt und den vollen Kontext in details."))
    try:
        if len(keywords(titel)) >= TITEL_WORTE_MIN:
            with _db() as c:
                n_rows, df = common_words(c, uid, b["db"], cols, snap_option(cols, b["map"]))
        else:
            n_rows, df = 0, None
        if title_general(titel, n_rows, df):
            more.append(t("Der Titel ist sehr allgemein – ein genauerer Titel (mindestens zwei aussagekräftige Wörter) wird besser gefunden."))
    except Exception as ex:  # noqa: BLE001 - ein Hinweis darf remember nie stoeren
        print(f"gedaechtnis: Titel-Pruefung {type(ex).__name__}", flush=True)
    nid = _create_row(uid, b["db"], titel, props, tok, details or None)
    ec = ecfg()
    model = model_key(ec)
    out = {"id": nid, "eingebettet": False, "aehnlich": []}
    if ersetzt_ids or beleg_ids:                 # 3123: Beziehungen (die alten Erinnerungen bleiben, recall wertet sie nur ab)
        try:
            _bezug_schreiben(uid, nid, ersetzt_ids, beleg_ids)
            out.update({k: v for k, v in (("ersetzt", ersetzt_ids), ("beleg_fuer", beleg_ids)) if v})
        except Exception as ex:  # noqa: BLE001 - die Erinnerung ist angelegt; die Beziehung laesst sich mit update_row nachholen
            print(f"gedaechtnis: Beziehung {type(ex).__name__}", flush=True)
            more.append(t("Die Beziehung „ersetzt“ bzw. „beleg_fuer“ konnte nicht gespeichert werden – bitte mit update_row erneut setzen."))
    # 2601/2603: Felder mit passender Spalte, die nicht angegeben wurden -> fehlt + gueltige Optionen (nichts abgelehnt)
    fehlt = [f for f in REMEMBER_HINT if cols.get(f) and cols[f]["id"] not in props]
    if fehlt:
        out["fehlt"] = fehlt
        opts = _field_options(cols, b["map"], fehlt)
        if opts:
            out["optionen"] = opts
    with _db() as c:
        row = _live_rows(c, uid, b["db"], cols, [nid])
    if not row:
        return 201, _remember_hint(out, more)
    nid_, txt, h, f = row[0]
    sims, near = [], []                          # near (2807): naechste Erinnerungen ohne Schwelle, fuer Schlagwort-Vorschlaege
    with _db() as c:
        snaps, _sens = excluded(c, uid, b["db"], cols, b["map"])
        snaps = snaps | day_sums(c, uid, b["db"])          # 2807 B2: Tageszusammenfassungen sind keine Nachbarn
    if model:
        try:
            mat = embed([txt], ec)
            with _db() as c, c:
                _upsert(c, uid, [(nid, h, f["abrufe"], f["letzter_abruf"])], model, mat)
            out["eingebettet"] = True
            with _db() as c:
                v = vectors(c, uid, model)
            if len(v.ids) and v.mat.shape[1] == mat.shape[1]:
                rel = v.mat @ mat[0]
                allr = sorted(((float(rel[i]), int(v.ids[i])) for i in range(len(v.ids))
                               if int(v.ids[i]) != nid and int(v.ids[i]) not in snaps), key=lambda z: (-z[0], z[1]))
                near = [i for r, i in allr if r >= 0.5 and i not in _sens][:TAG_SUGGEST_MAX]     # nie aus sensiblen Zeilen
                sims = [z for z in allr if z[0] >= SIMILAR]
        except EmbedError as ex:
            print(f"gedaechtnis: Konto {_uh(uid)}: Einbetten neuer Erinnerung gescheitert ({ex.code})", flush=True)
            if not abgelehnt_vom_endpunkt(ex):      # 3957: ein abgelehnter Text allein - der Abgleich prueft mit Probe
                _note_error(uid, ex)
            schedule(uid, [nid], delay=30)
    else:
        with _db() as c:
            x = word_index(c, uid, b["db"], cols, snap_option(cols, b["map"]))
        allr = sorted(((s, x.ids[i]) for i, s in trgm_rel(x, txt).items() if x.ids[i] != nid and x.ids[i] not in snaps),
                      key=lambda z: (-z[0], z[1]))
        near = [i for r, i in allr if r >= 0.2 and i not in _sens][:TAG_SUGGEST_MAX]
        sims = [z for z in allr if z[0] >= SIMILAR]
    sims = sorted(sims, key=lambda z: (-z[0], z[1]))[:5]
    if sims:
        with _db() as c:
            titles = dict(c.execute("SELECT id, title FROM note WHERE uid=? AND id = ANY(?)", (uid, [s[1] for s in sims])).fetchall())
        out["aehnlich"] = [{"id": i, "titel": titles.get(i) or "", "rel": round(s, 4)} for s, i in sims if i in titles]
        if out["aehnlich"]:
            out["hinweis"] = t("Vielleicht lieber eine dieser Erinnerungen ergänzen.")
    if ignored:
        out["ignoriert"] = ignored
    try:                                         # 2807: nur allgemeine/keine Schlagworte -> Vorschlaege (nichts wird umgetaggt)
        if cols.get("schlagworte"):
            used = [x.strip() for x in (a.get("schlagworte") if isinstance(a.get("schlagworte"), list)
                                        else str(a.get("schlagworte") or "").split(",")) if isinstance(x, str) and x.strip()]
            with _db() as c:
                allg, sug = _tag_suggestions(c, uid, b["db"], cols, used, a.get("projekt"), near)
            if allg and sug:
                out["schlagwort_vorschlaege"] = sug
                more.append(t("Wenig aussagekräftige Schlagworte – passender wären etwa: {liste} (mit update_row ergänzen).",
                              liste=", ".join(sug)))
    except Exception as ex:  # noqa: BLE001 - ein Hinweis darf remember nie stoeren
        print(f"gedaechtnis: Schlagwort-Vorschlaege {type(ex).__name__}", flush=True)
    _remember_hint(out, more)
    if b.get("shadow") and (out["eingebettet"] or not model):     # 2603: Verknuepfungen "aehnlich" zur neuen Zeile
        try:
            from saga import memory_shadow
            memory_shadow.link_new(uid, [nid])
        except Exception as ex:  # noqa: BLE001 - der Schattenteil darf remember nie stoeren
            print(f"gedaechtnis: Schatten {type(ex).__name__}", flush=True)
    return 201, out


# --- Nickerchen und Aufwachen (2601, docs/MEMORY.md 11) -----------------------------------------------------------------
NAP_LIM = {"stimmung": 40, "gedanke": 240, "ort": 100, "faden": 130, "faeden": 5, "zeichen": 1200, "zeilen": 10,
           "momente": 5, "moment": 160}      # 3159: Momente zaehlen nicht zu zeichen/zeilen (Vertrag memory_nap.json), nur zu CONTENT_MAX
_COMMA = ("de", "es", "ru")
CHANGED_MAX = 5
CHANGED_ROOTS_MAX = 2000         # Token mit roots: so viele zuletzt geaenderte Seiten werden gegen die roots gefiltert (n hoechstens so)


def _roots_of(tok):
    """roots des Tokens fuer das Lesen (None = keine Einschraenkung, auch ohne Token)."""
    return None if tok is None else getattr(tok, "read_roots", tok.roots)


def _norm_ws(v):
    return " ".join(str(v).split())


def _nap_num(v, lang, sign=False):
    r = round(float(v), 1)
    s_ = f"{abs(r):.1f}"
    if lang in _COMMA:
        s_ = s_.replace(".", ",")
    if r == 0:
        return s_
    return ("-" if r < 0 else "+" if sign else "") + s_


def _unit(v, k, lo, hi):
    """Zahl lo..hi (None bleibt None) -> int/float, sonst Fail 400 mit Feldname."""
    if v is None:
        return None
    x = _num(v)
    if x is None or not lo <= x <= hi:
        raise Fail(400, t("„{k}“: Zahl von {a} bis {b}.", k=k, a=lo, b=hi))
    return int(x) if x == int(x) else x


def _momente_in(m):
    """3159: Momente von nap -> [{"text", "valenz", "erregung"}] (valenz Pflicht, erregung optional). 3730: Anzahl und Laenge
    pruefen wir hier nicht mehr - nap_fit kuerzt das Lesezeichen (5 Momente, je 160 Zeichen), der volle Text kommt in den
    Seiteninhalt. Kommt die Liste als JSON-Text an (Connector ohne neues Schema), wird sie gelesen; sonst klarer 400 mit Feldname."""
    if m is None or m == "":
        return []
    if isinstance(m, str):
        try:
            m = json.loads(m)
        except ValueError:
            raise Fail(400, t("ungültige Angabe") + " (momente)")
    if not isinstance(m, list):
        raise Fail(400, t("ungültige Angabe") + " (momente)")
    out = []
    for x in m:
        if not isinstance(x, dict) or not isinstance(x.get("text"), str):
            raise Fail(400, t("ungültige Angabe") + " (momente)")
        tx = _norm_ws(x["text"])
        if not tx:
            continue
        if x.get("valenz") is None:
            raise Fail(400, t("„{k}“ fehlt.", k="momente.valenz"))
        out.append({"text": tx, "valenz": _unit(x["valenz"], "momente.valenz", -1, 1), "erregung": _unit(x.get("erregung"), "momente.erregung", 0, 1)})
    return out


def nap_fields(a):
    """Angaben von nap pruefen und normalisieren -> dict (Fail 400 mit Feldname bei echten Fehlern: Pflichtangabe fehlt, Typ,
    Zahl ausserhalb, unlesbare momente, details zu lang). 3730: Zu langes wird hier nicht mehr abgelehnt und nicht gekuerzt -
    das macht nap_fit fuers Lesezeichen, der volle Text bleibt in f."""
    if not isinstance(a, dict):
        raise Fail(400, t("ungültige Angabe"))
    out = {}
    for k in ("stimmung", "gedanke", "ort"):
        v = a.get(k)
        if v is not None and not isinstance(v, str):
            raise Fail(400, t("ungültige Angabe") + f" ({k})")
        v = _norm_ws(v or "")
        if k != "ort" and not v:
            raise Fail(400, t("„{k}“ fehlt.", k=k))
        out[k] = v
    fd = a.get("faeden")
    if fd is None:
        fd = []
    if not isinstance(fd, list) or not all(isinstance(x, str) for x in fd):
        raise Fail(400, t("ungültige Angabe") + " (faeden)")
    fd = [y for y in (_norm_ws(x) for x in fd) if y]
    out["faeden"] = fd
    for k, lo, hi in (("valenz", -1, 1), ("erregung", 0, 1)):
        out[k] = _unit(a.get(k), k, lo, hi)
    out["momente"] = _momente_in(a.get("momente"))
    pr = a.get("projekt")
    if pr not in (None, "") and not isinstance(pr, str):
        raise Fail(400, t("ungültige Angabe") + " (projekt)")
    out["projekt"] = pr.strip() if isinstance(pr, str) and pr.strip() else None
    det = a.get("details")                       # 3730: voller Kontext -> Seiteninhalt (wie remember, 2691)
    if det is not None and not isinstance(det, str):
        raise Fail(400, t("ungültige Angabe") + " (details)")
    det = (det or "").strip()
    if len(det) > DETAILS_MAX:
        raise Fail(400, t("„{k}“: höchstens {n} Zeichen.", k="details", n=DETAILS_MAX))
    if det:
        api_v1.md_to_blocks(det)                 # kaputtes Markdown -> 400, bevor etwas angelegt ist
    out["details"] = det
    return out


# 3730: Zu langes wird gespeichert statt abgelehnt. Das Lesezeichen (Spalte "Inhalt") bleibt in den Grenzen von NAP_LIM, gekuerzt
# an einer Wortgrenze und mit "…" am Ende (Grenze inklusive Zeichen); der volle Text steht im Seiteninhalt.
NAP_MARK = "…"
NAP_FLOOR = {"faeden": 20, "momente": 20, "ort": 20, "gedanke": 40, "stimmung": 12}   # nie kuerzer als das (inkl. Markierung)
# Reihenfolge, wenn der Text trotz Feldgrenzen zu lang bleibt (Gesamtgrenze): zuerst Faeden (letzter zuerst), dann Momente,
# Ort, Gedanke, Stimmung; ein Feld wird nur so weit gekuerzt, wie noetig. Zuletzt entfallen Faeden/Momente aus dem Lesezeichen.
NAP_SQUEEZE = ("faeden", "momente", "ort", "gedanke", "stimmung")
NAP_ORDER = ("stimmung", "ort", "faeden", "momente", "gedanke")           # Reihenfolge in gekuerzt


def _shorten(s_, lim):
    """s_ auf hoechstens lim Zeichen einschliesslich "…" kuerzen, an einer Wortgrenze (sonst hart)."""
    if len(s_) <= lim:
        return s_
    if lim <= 1:
        return NAP_MARK[:max(lim, 0)]
    cut = s_[:lim - 1]
    if s_[lim - 1] != " ":
        sp = cut.rfind(" ")
        if sp >= (lim - 1) // 3:
            cut = cut[:sp]
    return cut.rstrip(" ,;:.-–—") + NAP_MARK


def _nap_len(f, lang):
    """(Laenge, Zeilen) des Lesezeichens ohne Momente und Laenge mit Momenten."""
    base = nap_text(dict(f, momente=[]), lang)
    return len(base), base.count("\n") + 1, len(nap_text(f, lang))


def nap_fit(f, lang):
    """f (nap_fields) -> (g, gekuerzt): g = Felder fuers Lesezeichen, innerhalb der Grenzen; gekuerzt = Namen aller Felder, die
    kuerzer oder weniger sind als angegeben (feste Reihenfolge NAP_ORDER). Innerhalb der Grenzen ist g == f."""
    g = dict(f)
    cut = set()
    for k in ("stimmung", "gedanke", "ort"):
        g[k] = _shorten(f[k], NAP_LIM[k])
        if g[k] != f[k]:
            cut.add(k)
    g["faeden"] = [_shorten(x, NAP_LIM["faden"]) for x in f["faeden"][:NAP_LIM["faeden"]]]
    if g["faeden"] != f["faeden"]:
        cut.add("faeden")
    g["momente"] = [dict(m, text=_shorten(m["text"], NAP_LIM["moment"])) for m in f["momente"][:NAP_LIM["momente"]]]
    if g["momente"] != f["momente"]:
        cut.add("momente")

    def over(grp):
        b, zl, tot = _nap_len(g, lang)
        o = tot - CONTENT_MAX
        if grp != "momente":                    # Momente zaehlen nicht zur Grenze von 1 200 Zeichen / 10 Zeilen (Vertrag)
            o = max(o, b - NAP_LIM["zeichen"])
        return max(o, 1 if zl > NAP_LIM["zeilen"] else 0)

    for grp in NAP_SQUEEZE:                     # Gesamtgrenze: feste Reihenfolge, nur so viel wie noetig
        if not over(grp):
            continue
        items = g[grp] if isinstance(g[grp], list) else None
        idx = range(len(items) - 1, -1, -1) if items is not None else (None,)
        for i in idx:
            o = over(grp)
            if o <= 0:
                break
            cur = g[grp] if i is None else (items[i]["text"] if grp == "momente" else items[i])
            new = _shorten(cur, max(NAP_FLOOR[grp], len(cur) - o))
            if new == cur:
                continue
            if i is None:
                g[grp] = new
            elif grp == "momente":
                items[i] = dict(items[i], text=new)
            else:
                items[i] = new
            cut.add(grp)
    for grp in ("faeden", "momente"):           # Notbremse (mit den Untergrenzen nicht erreichbar): Eintraege aus dem Lesezeichen
        while g[grp] and over(grp):
            g[grp] = g[grp][:-1]
            cut.add(grp)
    return g, [k for k in NAP_ORDER if k in cut]


def _blk_text(s):
    """Text so, wie er kam, als Inhalt eines Blocks (Blocktext ist HTML: & < > werden maskiert, "$ref:"/"$file:" geschuetzt - wie
    md2blocks es fuer Klartext tut). Nie als Markdown gelesen."""
    from saga import md2blocks
    return md2blocks._prot(html_escape(s, quote=False))


def nap_full_blocks(f, gekuerzt, lang):
    """Volle Fassung der gekuerzten Felder (3730) -> (Bloecke, Klartext). Die Bloecke werden direkt gebaut (Ueberschrift-Bloecke,
    Absatz- und Listen-Bloecke), der Feldtext steht WOERTLICH darin - kein Markdown-Leser dazwischen (sonst: %%..%% faellt weg,
    --- wird Trennlinie, ``` ein Codeblock ...). Klartext = dieselben Zeilen wie als Markdown (fuer die Laengengrenze)."""
    n = [0]

    def bid():
        n[0] += 1
        return f"nap{n[0]}"

    def head(txt, lvl):
        return {"id": bid(), "type": "header", "data": {"text": _blk_text(txt), "level": lvl}}

    def para(txt):
        return {"id": bid(), "type": "paragraph", "data": {"text": _blk_text(txt)}}

    def lst(items):
        return {"id": bid(), "type": "list", "data": {"style": "unordered", "meta": {}, "items": [
            {"content": _blk_text(x), "meta": {}, "items": []} for x in items]}}

    blocks, plain = [], []
    with _in_lang(lang):
        h = t("Vollständige Fassung der gekürzten Angaben")
        blocks.append(head(h, 2))
        plain.append("## " + h)
        for k in gekuerzt:
            if k in ("stimmung", "ort", "gedanke"):
                h = {"stimmung": t("Stimmung"), "ort": t("Ort"), "gedanke": t("Letzter Gedanke")}[k]
                blocks += [head(h, 3), para(f[k])]
                plain += ["### " + h, f[k]]
            elif k == "faeden":
                h = t("Offene Fäden")
                blocks += [head(h, 3), lst(f["faeden"])]
                plain += ["### " + h, "\n".join("- " + x for x in f["faeden"])]
            else:
                h = t("Momente")
                ln = []
                for m in f["momente"]:
                    nums_ = _nap_num(m["valenz"], lang, True) + (" · " + _nap_num(m["erregung"], lang) if m.get("erregung") is not None else "")
                    ln.append(f"({nums_}) " + m["text"])
                blocks += [head(h, 3), lst(ln)]
                plain += ["### " + h, "\n".join("- " + x for x in ln)]
    return blocks, "\n\n".join(plain)


def _blocks_max():
    from saga.pages import NOTE_BLOCKS_MAX
    return NOTE_BLOCKS_MAX


def nap_details_md(f, gekuerzt, lang):
    """Seiteninhalt der Schnappschuss-Zeile -> (details-Markdown oder None, Bloecke der vollen Fassung oder []). details bleibt
    Markdown (md_to_blocks), die volle Fassung der gekuerzten Felder wird danach als fertige Bloecke angehaengt (nichts kann sich
    zwischen beiden paaren). Laenge wie bisher hoechstens api_v1.MD_MAX Zeichen Klartext (und das Block-JSON hoechstens
    NOTE_BLOCKS_MAX); darueber Fail 400 vor dem Anlegen - der volle Text darf nie still abgeschnitten werden."""
    det = f.get("details") or None
    blocks, plain = nap_full_blocks(f, gekuerzt, lang) if gekuerzt else ([], "")
    if not blocks:
        return det, []
    total = len(det) + 2 + len(plain) if det else len(plain)
    if total > api_v1.MD_MAX or len(json.dumps(blocks, ensure_ascii=False)) + len(det or "") * 2 > _blocks_max() - 4000:
        rest = api_v1.MD_MAX - len(plain) - 2
        if det and rest > 0 and total > api_v1.MD_MAX:   # details plus volle Fassung zu lang: details kuerzer fassen
            raise Fail(400, t("„{k}“: höchstens {n} Zeichen.", k="details", n=rest))
        k = max(gekuerzt, key=lambda x: len(json.dumps(f[x], ensure_ascii=False)))      # das laengste betroffene Feld nennen
        raise Fail(400, t("„{k}“: höchstens {n} Zeichen.", k=k, n=api_v1.MD_MAX))
    return det, blocks


@contextmanager
def _in_lang(lang):
    """t() in der Sprache lang (Kontosprache; Texte werden gespeichert bzw. an das Modell gegeben)."""
    from saga import i18n
    tok = i18n.set_lang(lang)
    try:
        yield
    finally:
        i18n._cur.reset(tok)


def nap_text(f, lang):
    """Schnappschuss-Text in der Sprache lang (docs/MEMORY.md 11.1, Vektoren tests/vectors/memory_nap.json)."""
    with _in_lang(lang):
        return _nap_text(f, lang)


def _nap_text(f, lang):
    nums = []
    if f.get("valenz") is not None:
        nums.append(t("Valenz {v}", v=_nap_num(f["valenz"], lang, True)))
    if f.get("erregung") is not None:
        nums.append(t("Erregung {v}", v=_nap_num(f["erregung"], lang)))
    lines = [t("Stimmung: {s}", s=f["stimmung"]) + (" (" + " · ".join(nums) + ")" if nums else "")]
    if f.get("ort"):
        lines.append(t("Ort: {s}", s=f["ort"]))
    if f.get("faeden"):
        lines.append(t("Offene Fäden:"))
        lines += ["- " + x for x in f["faeden"]]
    if f.get("momente"):                     # 3159: "* (Valenz · Erregung) Text" - sprachneutral lesbar (parse_nap_text)
        lines.append(t("Momente:"))
        for x in f["momente"]:
            nums_ = _nap_num(x["valenz"], lang, True) + (" · " + _nap_num(x["erregung"], lang) if x.get("erregung") is not None else "")
            lines.append(f"* ({nums_}) {x['text']}")
    lines.append(t("Letzter Gedanke: {s}", s=f["gedanke"]))
    return "\n".join(lines)


def _acct(c, uid):
    """-> (sprache, zeitzone) des Kontos (Konto > Server-Standard; Zeitzone wie "Heute")."""
    from saga import ai_today
    from saga.core import account_lang
    try:
        z = ai_today._zone(c, uid, None)
    except Exception:  # noqa: BLE001 - Zeitzone unbekannt: Server-Zeitzone
        z = TZ
    return account_lang(uid, c), z


def nap_title(oname, ts_, zone):
    """Titel eines Schnappschusses: "<Optionsname> JJJJ-MM-TT HH:MM" in der Konto-Zeitzone."""
    return f"{oname} {datetime.fromtimestamp(ts_, zone):%Y-%m-%d %H:%M}"


# 3159: Der Momente-Hinweis kommt nur bei deutlich emotionaler Runde (Schnappschuesse der Gedaechtnis-DB, 107 Stueck, Stand 08.12.):
# Erregung 0,15-0,5 (Median 0,25; >= 0,4 bei 7), Valenz 0,3-0,85 und nie negativ (>= 0,6 bei 87 %, >= 0,85 bei 2) - also liegt die
# Schwelle ueber dem ueblichen Band; schwer (negativ) zaehlt frueher als schoen. Treffer: 9 von 107 (8 %).
NAP_HINWEIS_ERREGUNG = 0.4       # Erregung ab hier: aufgewuehlte Runde
NAP_HINWEIS_VALENZ_SCHWER = -0.5   # Valenz bis hier: schwere Runde
NAP_HINWEIS_VALENZ_STARK = 0.85  # Valenz ab hier: strahlende Runde


def _nap_emotional(f):
    """Deutlich emotional? Ohne Valenz und Erregung: nein (still)."""
    e, v = f.get("erregung"), f.get("valenz")
    return bool((e is not None and e >= NAP_HINWEIS_ERREGUNG)
                or (v is not None and (v <= NAP_HINWEIS_VALENZ_SCHWER or v >= NAP_HINWEIS_VALENZ_STARK)))


def nap(uid, a, tok=None):
    """Schnappschuss anlegen -> (201, {"id", "titel", "zeilen", "zeichen", "ignoriert"?, "gekuerzt"?}). Nichts geloescht, kein
    aehnlich, keine Verknuepfung; eingebettet wird im Hintergrund. 3730: Zu langes wird im Lesezeichen gekuerzt (gekuerzt), der
    volle Text und details stehen im Seiteninhalt."""
    f = nap_fields(a)
    with _db() as c:
        b = binding(uid, c)
        if not b["db"]:
            raise _not_bound()
        _check(c, tok, uid, b["db"], "edit")
        st = _db_state(c, uid, b["db"])
        if st is None:
            raise _db_gone()
        lang, zone = _acct(c, uid)
    cols, _info = columns(st[0], b["map"])
    for k in ("art", "inhalt"):
        if not cols.get(k):
            raise Fail(400, t("Die Gedächtnis-Datenbank hat keine passende Spalte „{name}“.", name=b["map"][k]), "missing_column")
    now = time.time()                              # eine Zeitabfrage fuer "Datum" und Titel
    g, gekuerzt = nap_fit(f, lang)                 # 3730: Zu langes kuerzen statt ablehnen (Gesamtgrenze: feste Reihenfolge)
    txt = nap_text(g, lang)
    n_lines = txt.count("\n") + 1
    md, full = nap_details_md(f, gekuerzt, lang)
    unknown, options, ignored = {}, {}, []
    oname = b["map"].get("schnappschuss") or DEFAULT_MAP["schnappschuss"]
    oid = snap_option(cols, b["map"])
    if oid is None:
        unknown["art"] = [oname]
        options["art"] = _opt_names(cols["art"])
    else:
        oname = _opt_name(cols["art"], oid) or oname
    props = {cols["inhalt"]["id"]: txt}
    if oid is not None:
        props[cols["art"]["id"]] = oid
    if f["projekt"]:
        if not cols.get("projekt"):
            ignored.append("projekt")
        else:
            pid = _opt_match(cols["projekt"], f["projekt"])
            if pid is None:
                unknown["projekt"] = [f["projekt"][:100]]
                options["projekt"] = _opt_names(cols["projekt"])
            else:
                props[cols["projekt"]["id"]] = pid
    for k in ("valenz", "erregung"):
        if f[k] is None:
            continue
        if cols.get(k):
            props[cols[k]["id"]] = f[k]
        else:
            ignored.append(k)
    if cols.get("datum"):
        props[cols["datum"]["id"]] = datetime.fromtimestamp(now, zone).date().isoformat()     # 2617: Zone wie der Titel
    if cols.get("abrufe"):
        props[cols["abrufe"]["id"]] = 0
    sw = cols.get("schlagworte")               # 2627: Schlagwort "Nickerchen" nur, wenn es die Option schon gibt (nie anlegen)
    if sw and sw.get("type") == "multi_select":
        with _in_lang(lang):
            nick = t("Nickerchen")
        tid = _opt_match(sw, nick) or _opt_match(sw, "Nickerchen")
        if tid:
            props[sw["id"]] = [tid]
    if unknown:
        raise Fail(400, t("Unbekannte Auswahl-Werte – Saga legt keine neuen an. Bitte einen vorhandenen Wert nehmen oder weglassen."),
                   "unknown_option", extra={"unbekannt": unknown, "optionen": options})
    titel = nap_title(oname, now, zone)
    nid = _create_row(uid, b["db"], titel, props, tok, md, full)
    schedule(uid, [nid])
    print(f"gedaechtnis: Konto {_uh(uid)}: Nickerchen ({n_lines} Zeilen)", flush=True)
    out = {"id": nid, "titel": titel, "zeilen": n_lines, "zeichen": len(txt)}
    if ignored:
        out["ignoriert"] = ignored
    if gekuerzt:                               # 3730: alle gekuerzten Felder auf einmal (nur wenn etwas gekuerzt wurde)
        out["gekuerzt"] = gekuerzt
    if not f["momente"] and _nap_emotional(f):  # 3159: freundlicher Hinweis, kein Fehler - nur bei deutlich emotionaler Runde
        out["hinweis"] = t("Tipp: Gib beim nächsten Nickerchen gern schöne oder schwere Momente der Runde mit (Feld „momente“, je mit Gefühlston) – beides darf hinein.")
    try:                                       # 2807 B2: fruehere Tage verdichten - ein Fehler hier laesst nap nie scheitern
        condense_days(uid, tok)
    except Exception as ex:  # noqa: BLE001
        print(f"gedaechtnis: Verdichten {type(ex).__name__}", flush=True)
    return 201, out


# --- Schnappschuesse verdichten (2807 B2): je frueherem Tag eine Zusammenfassung, Originale archiviert ------------------
CONDENSE_DAYS = 7                # hoechstens so viele Tage je nap (Altbestand wird ueber mehrere nap abgebaut)
CONDENSE_FADEN = 12              # Faeden in der Zusammenfassung
CONDENSE_MOMENTE = 5             # 3159: Momente in der Zusammenfassung (die staerksten nach |Valenz|, schwere zuerst)
CONDENSE_MOOD = 6                # Stimmungen im Verlauf
CONDENSE_TITLE = "Tageszusammenfassung"      # Titel "Tageszusammenfassung JJJJ-MM-TT" = Kennung (Idempotenz), nicht uebersetzt
CONDENSE_ART = "Episode"         # vorhandene Art-Option (nie angelegt); kein Schnappschuss, damit wake sie nicht nimmt
FADEN_SIM = 0.85


def _after_colon(line):
    return line.split(": ", 1)[1].strip() if ": " in line else line.strip()


_MOMENT_RE = re.compile(r"^\* \(([+-]?\d+[.,]\d+)(?: · (\d+[.,]\d+))?\) (.+)$")


def parse_momente(lines):
    """3159: Zeilen "* (Valenz[ · Erregung]) Text" (nap_text, jede Sprache) -> ([{"text","valenz","erregung"}], Indizes der Zeilen
    inkl. der Ueberschrift davor)."""
    out, idx = [], set()
    for i, x in enumerate(lines):
        m = _MOMENT_RE.match(x)
        if not m:
            continue
        out.append({"text": m.group(3), "valenz": float(m.group(1).replace(",", ".")),
                    "erregung": float(m.group(2).replace(",", ".")) if m.group(2) else None})
        idx.add(i)
        if i > 0 and not lines[i - 1].startswith("* "):
            idx.add(i - 1)
    return out, idx


def parse_nap_text(txt):
    """Schnappschuss-Text (nap_text, jede Sprache) -> {"stimmung", "ort", "faeden", "gedanke", "momente"}. Rein nach Aufbau: erste
    Zeile Stimmung, letzte Gedanke, dazwischen optional Ort, dann Ueberschrift und "- "-Faeden, dann (3159) Ueberschrift und
    "* "-Momente."""
    lines = [x.strip() for x in str(txt or "").split("\n") if x.strip()]
    out = {"stimmung": "", "ort": "", "faeden": [], "gedanke": "", "momente": []}
    if not lines:
        return out
    out["stimmung"] = _after_colon(lines[0])
    if len(lines) < 2:
        return out
    out["gedanke"] = _after_colon(lines[-1])
    mid = lines[1:-1]
    out["momente"], skip = parse_momente(mid)
    mid = [x for i, x in enumerate(mid) if i not in skip]
    out["faeden"] = [x[2:].strip() for x in mid if x.startswith("- ") and x[2:].strip()]
    rest = [x for x in mid if not x.startswith("- ")]
    if len(rest) > (1 if out["faeden"] else 0):
        out["ort"] = _after_colon(rest[0])
    return out


def _faden_key(s_):
    return " ".join(re.sub(r"[^\w]+", " ", str(s_).casefold()).split())


def _faden_similar(a, b):
    ka, kb = _faden_key(a), _faden_key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    if re.findall(r"\d+", ka) != re.findall(r"\d+", kb):         # andere Zahl = anderer Faden (Migration 43 / 44)
        return False
    if min(len(ka), len(kb)) >= 12 and (ka in kb or kb in ka):
        return True
    from difflib import SequenceMatcher
    return SequenceMatcher(None, ka, kb).ratio() >= FADEN_SIM


def dedup_faeden(listen):
    """Faeden mehrerer Schnappschuesse (aelteste zuerst) -> Liste ohne (fast) gleiche Zeilen; die letzte Fassung gewinnt
    und steht an der Stelle ihres letzten Auftretens."""
    out = []
    for fd in listen:
        out = [x for x in out if not _faden_similar(x, fd)]
        out.append(fd)
    return out


def condense_text(parts, ids, day, lang):
    """parts: geparste Schnappschuesse (aelteste zuerst) -> Text der Tageszusammenfassung in der Sprache lang (hoechstens 2000)."""
    faeden = dedup_faeden([f for p in parts for f in p["faeden"]])
    moods = []
    for p in parts:
        m = p["stimmung"][:60]
        if m and (not moods or moods[-1] != m):
            moods.append(m)
    if len(moods) > CONDENSE_MOOD:
        moods = moods[:1] + moods[-(CONDENSE_MOOD - 1):]
    orte = []
    for p in parts:
        if p["ort"] and p["ort"] not in orte:
            orte.append(p["ort"])
    gedanke = next((p["gedanke"] for p in reversed(parts) if p["gedanke"]), "")
    alle = [m for p in parts for m in p.get("momente", [])]
    momente = sorted(sorted(alle, key=lambda m: -abs(m["valenz"]))[:CONDENSE_MOMENTE], key=lambda m: m["valenz"])
    with _in_lang(lang):
        keep = faeden[-CONDENSE_FADEN:]
        while True:
            lines = [t("Tageszusammenfassung {d} (aus {n} Nickerchen)", d=day, n=len(ids))]
            if moods:
                lines.append(t("Stimmungsverlauf: {s}", s=" → ".join(moods)))
            if orte:
                lines.append(t("Orte: {s}", s=", ".join(orte)))
            if keep:
                lines.append(t("Offene Fäden:"))
                lines += ["- " + x for x in keep]
                if len(keep) < len(faeden):
                    lines.append(t("(+{n} weitere Fäden in den Originalen)", n=len(faeden) - len(keep)))
            if momente:
                lines.append(t("Momente:"))
                lines += [f"* ({_nap_num(m['valenz'], lang, True)}"
                          + (" · " + _nap_num(m["erregung"], lang) if m["erregung"] is not None else "") + f") {m['text']}"
                          for m in momente]
            if gedanke:
                lines.append(t("Letzter Gedanke: {s}", s=gedanke))
            lines.append(t("Originale: {ids}", ids=", ".join(str(i) for i in ids)))
            txt = "\n".join(lines)
            if len(txt) <= CONTENT_MAX - 100 or not keep:
                return txt[:CONTENT_MAX]
            keep = keep[1:]


_condense_lock = threading.Lock()    # 2807 B2 Pruefung: zwei gleichzeitige nap legten je Tag zwei Zusammenfassungen an


def condense_days(uid, tok=None, now=None, max_days=CONDENSE_DAYS):
    """Nacheinander (eine Sperre je Prozess): der zweite Lauf sieht danach die Zusammenfassungen des ersten. Wartet
    hoechstens 10 s, sonst verdichtet erst das naechste nap."""
    if not _condense_lock.acquire(timeout=10):
        return 0
    try:
        return _condense_days(uid, tok, now, max_days)
    finally:
        _condense_lock.release()


def _condense_days(uid, tok=None, now=None, max_days=CONDENSE_DAYS):
    """2807 B2: Schnappschuesse frueherer Tage (Konto-Zeitzone) verdichten -> Zahl der verdichteten Tage. Je Tag mit mindestens
    zwei nicht archivierten Schnappschuessen und ohne vorhandene "Tageszusammenfassung <Tag>": Zusammenfassung anlegen (Art
    Episode, falls es die Option gibt - nie ein Schnappschuss), danach alle Originale ausser dem neuesten des Tages archivieren.
    Der neueste Schnappschuss insgesamt (wake) bleibt immer. Nichts wird geloescht; zweiter Lauf aendert nichts. Hoechstens
    max_days Tage je Aufruf (aelteste zuerst)."""
    now = time.time() if now is None else now
    with _db() as c:
        b = binding(uid, c)
        if not b["db"]:
            return 0
        st = _db_state(c, uid, b["db"])
        if st is None:
            return 0
        lang, zone = _acct(c, uid)
        cols, _info = columns(st[0], b["map"])
        if not cols.get("art") or not cols.get("inhalt"):
            return 0
        snaps, _sens = excluded(c, uid, b["db"], cols, b["map"])
        if len(snaps) < 2:
            return 0
        rows = [r for r in c.execute("SELECT id, title, props, created FROM note WHERE uid=? AND id = ANY(?) ORDER BY created, id",
                                     (uid, sorted(snaps))).fetchall()
                if not _fremd_row(cols, r[1], r[2])]      # 2819: Schnappschuesse fremder Herkunft werden nie verdichtet
        if len(rows) < 2:
            return 0
        have = {r[0] for r in c.execute("SELECT title FROM note WHERE uid=? AND parent_id=? AND title LIKE ?",
                                        (uid, b["db"], CONDENSE_TITLE + " %")).fetchall()}
    newest = rows[-1][0]
    today = datetime.fromtimestamp(now, zone).date()
    days = OrderedDict()
    for r in rows:
        d = datetime.fromtimestamp(float(r[3] or 0), zone).date()
        if d < today:
            days.setdefault(d, []).append(r)
    done = 0
    for d, day in days.items():
        if done >= max_days:
            break
        title = f"{CONDENSE_TITLE} {d.isoformat()}"
        if len(day) < 2 or title in have:
            continue
        try:
            _condense_day(uid, tok, b, cols, lang, d, title, day, newest)
            done += 1
        except Exception as ex:  # noqa: BLE001 - dieser Tag; die anderen laufen weiter
            print(f"gedaechtnis: Verdichten Tag {type(ex).__name__}", flush=True)
    return done


def _condense_day(uid, tok, b, cols, lang, d, title, day, newest):
    parts = [parse_nap_text(fields_of(cols, r[1], _json_load(r[2], {}))["inhalt"]) for r in day]
    ids = [r[0] for r in day]
    pv = [_json_load(r[2], {}) for r in day]
    props = {cols["inhalt"]["id"]: condense_text(parts, ids, d.isoformat(), lang)}
    art = _opt_match(cols["art"], CONDENSE_ART)
    if art is not None:
        props[cols["art"]["id"]] = art
    if cols.get("projekt"):
        pj = [v.get(cols["projekt"]["id"]) for v in pv if v.get(cols["projekt"]["id"])]
        if pj:                                 # haeufigster Wert, bei Gleichstand der juengste
            props[cols["projekt"]["id"]] = max(dict.fromkeys(pj), key=lambda x: (pj.count(x), len(pj) - pj[::-1].index(x)))
    sw = cols.get("schlagworte")
    if sw and sw.get("type") == "multi_select":
        tags = list(dict.fromkeys(x for v in pv for x in (v.get(sw["id"]) or []) if isinstance(v.get(sw["id"]), list)))
        if tags:
            props[sw["id"]] = tags
    elif sw:
        tags = list(dict.fromkeys(x for r in day for x in fields_of(cols, r[1], _json_load(r[2], {}))["schlagworte"]))
        if tags:
            props[sw["id"]] = ", ".join(tags)
    if cols.get("sensibel") and any(v.get(cols["sensibel"]["id"]) is True for v in pv):
        props[cols["sensibel"]["id"]] = True      # ein sensibler Schnappschuss macht die Zusammenfassung sensibel
    if cols.get("datum"):
        props[cols["datum"]["id"]] = d.isoformat()
    if cols.get("abrufe"):
        props[cols["abrufe"]["id"]] = 0
    nid = _create_row(uid, b["db"], title, props, tok)
    schedule(uid, [nid])
    from saga.pages import note_archive
    keep = day[-1][0]
    for r in day:
        if r[0] in (keep, newest):
            continue
        try:
            note_archive(uid, r[0], True)
        except Exception as ex:  # noqa: BLE001 - dieses Original bleibt sichtbar
            print(f"gedaechtnis: Verdichten Archiv {type(ex).__name__}", flush=True)
    print(f"gedaechtnis: Konto {_uh(uid)}: Tag {d.isoformat()} verdichtet ({len(day)} Schnappschuesse)", flush=True)


def ago_text(sec, lang):
    """Zeit seit dem letzten Nickerchen, abgerundet, hoechstens 2 Einheiten (docs/MEMORY.md 11.3)."""
    with _in_lang(lang):
        return _ago(sec)


def _ago(sec):
    s_ = max(0, int(sec))
    if s_ < 60:
        return t("gerade eben")
    if s_ < 3600:
        return t("vor {m} {m:Minute|Minuten}", m=s_ // 60)
    if s_ < 86400:
        h, m = s_ // 3600, (s_ % 3600) // 60
        if m:
            return t("vor {h} {h:Stunde|Stunden}, {m} {m:Minute|Minuten}", h=h, m=m)
        return t("vor {h} {h:Stunde|Stunden}", h=h)
    d, h = s_ // 86400, (s_ % 86400) // 3600
    if s_ < 7 * 86400 and h:
        return t("vor {d} {d:Tag|Tagen}, {h} {h:Stunde|Stunden}", d=d, h=h)
    return t("vor {d} {d:Tag|Tagen}", d=d)


SNAP_SCAN = 50                   # 2819: so viele neueste Schnappschuesse werden nach einem nicht fremden durchsucht


def _fremd_row(cols, title, props):
    """2819: Zeile (title, props roh) fremder Herkunft?"""
    return vertrauen(fields_of(cols, title, _json_load(props, {}))["herkunft"]) == "fremd"


def wake_text(sec, n, lang):
    with _in_lang(lang):
        if sec is None:
            return t("Noch kein Nickerchen.")
        out = t("Letztes Nickerchen: {wann}.", wann=_ago(sec))
        if n is not None:
            out += " " + t("Seitdem {n} {n:Seite|Seiten} geändert.", n=n)
        return out


WAKE_MOMENTE_FRUEHER = 3          # 3159: so viele aeltere Schnappschuesse (nach dem neuesten) liefern ihre Momente mit


def _momente_out(ms):
    """Momente fuer die Ausgabe: schwere (negative Valenz) zuerst, sonst Reihenfolge wie gespeichert."""
    return [{"text": m["text"], "valenz": m["valenz"], "erregung": m["erregung"]}
            for m in sorted(ms, key=lambda m: m["valenz"] >= 0)]


def _wake_momente(cols, rows, zone):
    """3159: rows = nicht fremde Schnappschuesse, neueste zuerst -> (Momente des neuesten, [{"id","datum","momente"}] der naechsten 3).
    Alte Schnappschuesse ohne Momente liefern []; ein Fehler macht nur diesen Teil leer. Die Erregung klingt nicht ab (es gibt
    keine Abkling-Logik fuer die Stimmung) - die Rohwerte stehen mit Datum da."""
    try:
        def momente_of(r):
            return parse_nap_text(fields_of(cols, r[1], _json_load(r[2], {}))["inhalt"] or "")["momente"]
        neu = _momente_out(momente_of(rows[0])) if rows else []
        frueher = []
        for r in rows[1:1 + WAKE_MOMENTE_FRUEHER]:
            ms = momente_of(r)
            if ms:
                frueher.append({"id": r[0], "datum": datetime.fromtimestamp(float(r[3] or 0), zone).date().isoformat(),
                                "momente": _momente_out(ms)})
        return neu, frueher
    except Exception as ex:  # noqa: BLE001 - nur dieser Teil
        print(f"gedaechtnis: Aufwachen Momente {type(ex).__name__}", flush=True)
        return [], []


def _has_body(c, uid, nid):
    """3730: Hat die Zeile Seiteninhalt (nicht leer)? Liest nur nach, ob etwas da ist."""
    r = c.execute("SELECT format, body FROM note WHERE id=? AND uid=?", (nid, uid)).fetchone()
    if not r or not r[1]:
        return False
    if r[0] == "blocks":
        try:
            return bool(json.loads(r[1]).get("blocks"))
        except (ValueError, AttributeError):
            return False
    return bool(str(r[1]).strip())


def wake(uid, tok=None, now=None):
    """Aufwachen (docs/MEMORY.md 11.3) -> dict oder None (keine gebundene/erreichbare Datenbank). Ein Fehler in einem Teil
    macht nur diesen Teil null. Wartet nie auf Kalender (ai_today nimmt nur calendars.cached)."""
    now = time.time() if now is None else now
    with _db() as c:
        b = binding(uid, c)
        if not b["db"]:
            return None
        try:
            _check(c, tok, uid, b["db"], "view")
        except Fail:
            return None
        st = _db_state(c, uid, b["db"])
        if st is None:
            return None
        lang, zone = _acct(c, uid)
        cols, _info = columns(st[0], b["map"])
        snaps, _sens = excluded(c, uid, b["db"], cols, b["map"])
        oid = snap_option(cols, b["map"])
        out = {"since": None, "seit_s": None, "text": "", "schnappschuss": None, "anzahl": len(snaps), "heute": None,
               "geaendert": None, "momente": [], "fruehere_momente": []}
        if oid is None:
            out["hinweis"] = "no_snapshot_option"
        last = None
        if snaps:
            # 2819: ein Schnappschuss fremder Herkunft (Werkzeugausgabe, Web, Sub-Agent) wird nie der "neueste" - wake geht in
            # die Hooks (Ich-Kern-Kontext), und dort gelangt Fremdes nicht ohne Review hin
            eigene = [r for r in c.execute("SELECT id, title, props, created FROM note WHERE uid=? AND id = ANY(?) "
                                           "ORDER BY created DESC, id DESC LIMIT ?", (uid, sorted(snaps), SNAP_SCAN)).fetchall()
                      if not _fremd_row(cols, r[1], r[2])]
            last = eigene[0] if eigene else None
            out["momente"], out["fruehere_momente"] = _wake_momente(cols, eigene, zone)
        if last:
            f = fields_of(cols, last[1], _json_load(last[2], {}))
            since = float(last[3] or 0)
            out["since"] = datetime.fromtimestamp(since, zone).isoformat(timespec="minutes")
            out["seit_s"] = max(0, int(now - since))
            out["schnappschuss"] = {"id": last[0], "titel": f["titel"], "inhalt": f["inhalt"][:CONTENT_MAX], "valenz": f["valenz"],
                                    "erregung": f["erregung"], "datum": f["datum"]}
            try:                                   # 3730: Seiteninhalt vorhanden? Nur ein Hinweis, der Inhalt wird nicht geladen
                if _has_body(c, uid, last[0]):
                    with _in_lang(lang):
                        out["schnappschuss"]["mehr"] = t("Mehr Inhalt auf der Seite: get_page({id}).", id=last[0])
            except Exception as ex:  # noqa: BLE001 - nur dieser Teil
                print(f"gedaechtnis: Aufwachen Seiteninhalt {type(ex).__name__}", flush=True)
            try:
                lim_roots = _roots_of(tok) is not None
                rows = c.execute(
                    "SELECT id, title, count(*) OVER () FROM note WHERE uid=? AND updated > ? AND deleted_at IS NULL AND archived IS NULL "
                    "AND is_template=0 AND id <> ? AND (parent_id IS NULL OR parent_id <> ?) ORDER BY updated DESC, id DESC LIMIT ?",
                    (uid, since, b["db"], b["db"], CHANGED_ROOTS_MAX if lim_roots else CHANGED_MAX)).fetchall()
                if lim_roots:                    # pruef-mem3: Token mit roots - nur Seiten in seinen Seitenbaeumen (docs/MEMORY.md 5)
                    from saga.apitok import visible_ids_filter
                    vis = visible_ids_filter(c, tok, uid, [r[0] for r in rows])
                    rows = [r for r in rows if r[0] in vis]
                    out["geaendert"] = {"n": len(rows), "seiten": [{"id": r[0], "titel": r[1] or ""} for r in rows[:CHANGED_MAX]]}
                else:
                    out["geaendert"] = {"n": int(rows[0][2]) if rows else 0, "seiten": [{"id": r[0], "titel": r[1] or ""} for r in rows]}
            except Exception as ex:  # noqa: BLE001 - nur dieser Teil
                print(f"gedaechtnis: Aufwachen {type(ex).__name__}", flush=True)
        try:
            # pruef-mem3: der Tagessatz nennt Aufgaben/Termine des ganzen Kontos - fuer Tokens mit roots nicht (null)
            if _roots_of(tok) is None:
                from saga import ai_today
                d = ai_today.compute(uid, tz=zone, lang=lang, conn=c)
                out["heute"] = d.get("sentence") or None if isinstance(d, dict) else None
        except Exception as ex:  # noqa: BLE001 - nur dieser Teil
            print(f"gedaechtnis: Aufwachen heute {type(ex).__name__}", flush=True)
        dp = None
        try:                                       # 3916: Doppel-Kandidaten, nur ohne Tagesmarke und mit offenen Paaren
            from saga import memory_doppel
            dp = memory_doppel.wake_teil(c, uid, b, cols, zone, now)
        except Exception as ex:  # noqa: BLE001 - nur dieser Teil (das Feld fehlt dann)
            print(f"gedaechtnis: Aufwachen Doppel {type(ex).__name__}", flush=True)
            dp = None
        if dp:
            out["doppel"] = dp
    out["text"] = wake_text(out["seit_s"], (out["geaendert"] or {}).get("n") if out["geaendert"] is not None else None, lang)
    if out.get("doppel"):
        with _in_lang(lang):
            if out["doppel"].get("mindestens"):    # Rohpaar-Grenze griff: keine scheinbar genaue Zahl
                out["text"] += " " + t("Es gibt mindestens {n} {n:mögliches Doppel|mögliche Doppel} im Gedächtnis (doppel_kandidaten).",
                                       n=out["doppel"]["neu"])
            else:
                out["text"] += " " + t("Es gibt {n} {n:mögliches Doppel|mögliche Doppel} im Gedächtnis (doppel_kandidaten).",
                                       n=out["doppel"]["neu"])
    return out


def wake_all(uid, tok=None):
    """GET /api/v1/memory/wake, MCP wake -> {"kern", "wake"}; ohne memory.db und memory.core -> 409 not_bound."""
    b = binding(uid)
    if not b["db"] and not b["core"]:
        raise _not_bound()
    kern = None
    if b["core"]:
        try:
            kern = core(uid, tok)
        except Fail:
            kern = None
    return {"kern": kern, "wake": wake(uid, tok)}


def core(uid, tok=None):
    with _db() as c:
        b = binding(uid, c)
        if not b["core"]:
            raise Fail(409, t("Kein Ich-Kern gebunden – bitte unter Einstellungen › Gedächtnis eine eigene Seite wählen."),
                       "not_bound")
        _check(c, tok, uid, b["core"], "view", _core_gone)
    if tok is not None:
        _st, d = api_v1.page_read(tok, b["core"], "markdown")
    else:
        from saga.page_tools import blocks_to_md
        with _db() as c:
            r = c.execute("SELECT id, title, body, format, updated FROM note WHERE id=? AND uid=? AND deleted_at IS NULL",
                          (b["core"], uid)).fetchone()
        if not r:
            raise _core_gone()
        md = blocks_to_md(_json_load(r[2], {}).get("blocks") or [], lambda h: h) if r[3] == "blocks" else (r[2] or "")
        d = {"id": r[0], "title": r[1], "markdown": md, "updated": r[4]}
    return {"id": d.get("id") or b["core"], "title": d.get("title") or "", "markdown": d.get("markdown") or "", "updated": d.get("updated")}


# --- Rahmen fuer Hooks / MCP -------------------------------------------------------------------------------------------
def frame(obj, label="memory"):
    from saga import tools
    return tools._data(obj, label)


def recall_context(res):
    """Treffer als kurzer Text im saga-data-Rahmen ("" ohne Treffer; 2701: schwache Kandidaten nie)."""
    if not res.get("treffer") or any(x.get("schwach") for x in res["treffer"]):
        return ""
    lines = [t("Erinnerungen aus Saga (Gedächtnis), passend zur Eingabe:")]
    for n, x in enumerate(res["treffer"], 1):
        meta = " · ".join(str(v) for v in (x.get("projekt"), x.get("art"), x.get("datum")) if v)
        lines.append(f"{n}. {x['titel']}" + (f" [{meta}]" if meta else "") + (" [fremd]" if x.get("fremd") else "")
                     + (f" [ersetzt durch id {x['ersetzt_durch']}]" if x.get("ersetzt_durch") else "")
                     + (f" [Beleg für id {x['beleg_fuer']}]" if x.get("beleg_fuer") else "")
                     + f" (id {x['id']}, score {x['score']})")
        body = x.get("inhalt") or x.get("kurz")
        if body:
            lines.append("   " + body[:800].replace("\n", "\n   "))
    return frame("\n".join(lines))


def core_context(d, wk=None):
    """Ich-Kern (+ Aufwach-Teil, 2601) im saga-data-Rahmen fuer Hooks."""
    body = f"# {d['title']}\n\n{d['markdown']}"
    if wk:
        part = [x for x in (wk.get("text"), wk.get("heute")) if x]
        snap = (wk.get("schnappschuss") or {}).get("inhalt")
        body += "\n\n## " + t("Aufwachen") + "\n\n" + "\n".join(part) + (f"\n\n{snap}" if snap else "")
    return frame(body, "memory:core")


# --- REST /api/v1/memory -----------------------------------------------------------------------------------------------
def _resp(st, d, headers=None):
    h = {"Cache-Control": "no-store"}
    h.update(headers or {})
    return JSONResponse(d, status_code=st, headers=h)


def _fail(f):
    h = {"Retry-After": str(f.extra["retry_after"])} if f.status == 429 and f.extra.get("retry_after") else None
    extra = {k: v for k, v in f.extra.items() if k != "retry_after"}
    return _resp(f.status, dict(extra, error=f.msg, code=f.code), h)


@router.get("/api/v1/memory/core")
async def v1_core(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, scope="memory")
    if err is not None:
        return err
    try:
        d = await run_in_threadpool(core, tok.uid, tok)
    except Fail as f:
        return _fail(f)
    d["wake"] = await run_in_threadpool(_wake_safe, tok.uid, tok)
    d["kontext"] = core_context(d, d["wake"])
    return _resp(200, d)


def _wake_safe(uid, tok):
    try:
        return wake(uid, tok)
    except Exception as ex:  # noqa: BLE001 - der Ich-Kern kommt auch ohne Aufwachen
        print(f"gedaechtnis: Aufwachen {type(ex).__name__}", flush=True)
        return None


@router.get("/api/v1/memory/wake")
async def v1_wake(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, scope="memory")
    if err is not None:
        return err
    try:
        d = await run_in_threadpool(wake_all, tok.uid, tok)
    except Fail as f:
        return _fail(f)
    return _resp(200, d)


@router.post("/api/v1/memory/nap")
async def v1_nap(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, write=True, scope="memory")
    if err is not None:
        return err
    b = await _body(request)
    if b is None:
        return _resp(400, {"error": t("ungültige Anfrage"), "code": "bad_request"})
    try:
        _rate(tok)
        st, d = await run_in_threadpool(nap, tok.uid, b, tok)
    except Fail as f:
        return _fail(f)
    return _resp(st, d)


@router.post("/api/v1/memory/recall_used")
async def v1_recall_used(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, write=True, scope="memory")
    if err is not None:
        return err
    b = await _body(request)
    if b is None:
        return _resp(400, {"error": t("ungültige Anfrage"), "code": "bad_request"})
    try:
        _rate(tok)
        d = await run_in_threadpool(recall_used, tok.uid, b.get("ids"), tok, b.get("archiv"))
    except Fail as f:
        return _fail(f)
    return _resp(200, d)


@router.get("/api/v1/memory/shadow")
async def v1_shadow(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, scope="memory")
    if err is not None:
        return err
    try:
        _rate_report(tok)
        q = request.query_params
        d = await run_in_threadpool(shadow_report, tok.uid, q.get("tage"), q.get("stichproben"), tok, q.get("stunden"))
    except Fail as f:
        return _fail(f)
    return _resp(200, d)


@router.post("/api/v1/memory/recall")
async def v1_recall(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, scope="memory")
    if err is not None:
        return err
    b = await _body(request)
    if b is None:
        return _resp(400, {"error": t("ungültige Anfrage"), "code": "bad_request"})
    try:
        _rate(tok)
        eb = einblendung_of(b.get("einblendung"), request.headers.get("user-agent"))      # 2918: Hook-Einblendung
        zl = zaehlen_of(b.get("zaehlen"))         # 3984: false = Messabruf, nichts merken und nichts zaehlen
        from saga import memory_archiv           # 2675: REST Standard "nie" (Hooks unveraendert)
        am = memory_archiv.modus_of(b.get("archiv"), "nie")
        af = memory_archiv.filter_of(b)
        d = await run_in_threadpool(recall, tok.uid, b.get("text"), b.get("projekt"), b.get("limit"), tok, None, zl,
                                    _voll(b.get("voll")), einblendung=eb and zl, archiv=am, archiv_filter=af)
    except Fail as f:
        return _fail(f)
    d["kontext"] = recall_context(d)
    return _resp(200, d)


@router.post("/api/v1/memory/remember")
async def v1_remember(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, write=True, scope="memory")
    if err is not None:
        return err
    b = await _body(request)
    if b is None:
        return _resp(400, {"error": t("ungültige Anfrage"), "code": "bad_request"})
    try:
        st, d = await run_in_threadpool(remember, tok.uid, b, tok, "REST")
    except Fail as f:
        return _fail(f)
    return _resp(st, d)


def _voll(v):
    if v is None:
        return False
    if not isinstance(v, bool):
        raise Fail(400, t("ungültige Angabe") + " (voll)")
    return v


# --- MCP (saga/tools.py) ---------------------------------------------------------------------------------------------
def mcp_recall(tok, a):
    _rate(tok)
    lim = a.get("limit")
    if isinstance(lim, bool):
        raise Fail(400, t("ungültige Angabe") + " (limit)")
    from saga import memory_archiv               # 2675: Archiv (MCP Standard auto)
    am = memory_archiv.modus_of(a.get("archiv"), "auto")
    af = memory_archiv.filter_of(a)
    d = recall(tok.uid, a.get("text"), a.get("projekt"), lim, tok, voll=_voll(a.get("voll")), allow_snaps=True,   # nur MCP, nie Hooks/REST
               archiv=am, archiv_filter=af)
    d.pop("ms", None)
    return frame(d)


def mcp_remember(tok, a):
    _st, d = remember(tok.uid, a, tok, "MCP")
    return frame(d)


def mcp_nap(tok, a):
    _rate(tok)
    _st, d = nap(tok.uid, a, tok)
    return frame(d)


def mcp_wake(tok, a):
    return frame(wake_all(tok.uid, tok), "memory:core")


def mcp_recall_used(tok, a):
    _rate(tok)
    return frame(recall_used(tok.uid, a.get("ids"), tok, a.get("archiv")))


def mcp_shadow_report(tok, a):
    _rate_report(tok)
    return frame(shadow_report(tok.uid, a.get("tage"), a.get("stichproben"), tok, a.get("stunden")), "memory:report")


REPORT_RATE = 6                  # Auswertung je Token und Minute


def _rate_report(tok):
    from saga import apitok
    if tok is None:
        return
    with apitok._lock:
        wait = apitok._take(("memory-report", tok.id), REPORT_RATE, time.time())
    if wait:
        raise Fail(429, t("Zu viele Anfragen – bitte kurz warten."), extra={"retry_after": wait})


def _int_arg(v, k, lo, hi, d):
    if v is None or v == "":
        return d
    if isinstance(v, bool):
        raise Fail(400, t("ungültige Angabe") + f" ({k})")
    try:
        i = int(v)
    except (TypeError, ValueError):
        raise Fail(400, t("ungültige Angabe") + f" ({k})")
    if not lo <= i <= hi:
        raise Fail(400, t("„{k}“: Zahl von {a} bis {b}.", k=k, a=lo, b=hi))
    return i


def _ids_arg(ids):
    if not isinstance(ids, list) or not 1 <= len(ids) <= 10 or any(isinstance(i, bool) or not isinstance(i, int) or not 0 < i < 2 ** 63
                                                                   for i in ids):
        raise Fail(400, t("„{k}“: 1 bis {n} ganze Zahlen.", k="ids", n=10))
    return list(dict.fromkeys(ids))


def _check_bound(uid, tok):
    """Token-Rechte (roots, Rolle) auf die gebundene Datenbank wie bei recall (docs/MEMORY.md 5) - ohne Bindung nichts."""
    if tok is None:
        return
    with _db() as c:
        b = binding(uid, c)
        if b["db"]:
            _check(c, tok, uid, b["db"], "view")


# --- 2816: Messwerkzeug recall_eval (docs/MEMORY.md) -----------------------------------------------------------------------
EVAL_MAX = 200                   # Faelle je Lauf
EVAL_KURZ = 80                   # Frage im Ergebnis gekuerzt
EVAL_DAUER_MAX = 20              # 2807 B3: Dauerbrenner (nach den Zaehlern) in der Liste hoechstens
EVAL_FAEHIGKEITEN = ("Abruf", "Sitzungsübergreifend", "Wissens-Update", "Zeitlich", "Enthaltung", "Prozess")
_EVAL_COLS = {"erwartet": ("erwartet",), "veraltet": ("veraltet",), "leer": ("leer erwartet",), "mind": ("mindestens eins",),
              "faehig": ("fähigkeit", "faehigkeit"), "projekt": ("projekt",)}
_EVAL_TYPES = {"erwartet": ("text",), "veraltet": ("text",), "leer": ("checkbox",), "mind": ("checkbox",),
               "faehig": ("select", "text"), "projekt": ("select", "text")}


def _eval_gewichte(raw, basis):
    """gewichte (Objekt) -> volle Gewichte: Basis (Gewichte des Kontos) + Abweichungen, auf _W_RANGE begrenzt.
    Unbekannter Schluessel oder keine Zahl -> 400."""
    if raw is None:
        return dict(basis)
    if not isinstance(raw, dict):
        raise Fail(400, t("ungültige Angabe") + " (gewichte)")
    w = dict(basis)
    for k, v in raw.items():
        if k in _W_ALT:                          # 2807 B3: frueher gueltig, ohne Wirkung
            continue
        if k not in _W_RANGE:
            raise Fail(400, t("Unbekanntes Gewicht: {name}", name=str(k)[:40]))
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise Fail(400, t("ungültige Angabe") + f" (gewichte.{str(k)[:40]})")
        lo, hi = _W_RANGE[k]
        w[k] = float(min(hi, max(lo, v)))
    return w


def _eval_ids(v):
    """Text mit IDs (Komma/Leerzeichen/Zeilenumbruch) -> Liste ganzer Zahlen ohne Doppelte."""
    if not isinstance(v, str):
        return []
    return list(dict.fromkeys(int(x) for x in re.findall(r"\d{1,18}", v)))


def _eval_cases(c, uid, dbid, schema):
    """Fall-Datenbank -> ([Faelle], Gesamtzahl der Zeilen). Spalten nach Namen, fehlende optionale Spalten sind erlaubt."""
    props = [p for p in (schema or {}).get("props") or [] if isinstance(p, dict)]
    col = {}
    for key, names in _EVAL_COLS.items():
        col[key] = next((p for p in props if str(p.get("name") or "").strip().casefold() in names
                         and p.get("type") in _EVAL_TYPES[key]), None)
    rows = c.execute(_ROWS_SQL + " ORDER BY id", (uid, dbid)).fetchall()

    def val(p, pr):
        return pr.get(p["id"]) if p else None

    def txt(key, pr):
        p, v = col[key], val(col[key], pr)
        if p and p.get("type") == "select":
            return _opt_name(p, v) if v else None
        return str(v).strip() if isinstance(v, str) and v.strip() else None
    out = []
    for nid, title, pr, _created in rows[:EVAL_MAX]:
        pr = _json_load(pr, {})
        pr = pr if isinstance(pr, dict) else {}
        out.append({"id": nid, "frage": str(title or "").strip(), "erwartet": _eval_ids(val(col["erwartet"], pr)),
                    "veraltet": _eval_ids(val(col["veraltet"], pr)), "leer": val(col["leer"], pr) is True,
                    "mind": val(col["mind"], pr) is True, "faehig": txt("faehig", pr) or "-", "projekt": txt("projekt", pr)})
    return out, len(rows)


def _eval_warm(ec, model, fragen):
    """Fragen in Paketen einbetten und in den Frage-Zwischenspeicher legen (nur Speicher). Eingerichtet, aber der Dienst
    scheitert -> 503 (keine gemischte Messung); ohne Embedding (model leer) laeuft die Messung mit Trigrammen."""
    if not model:
        return
    texts = []
    for q in fragen:
        from saga import memory_geheim           # 3986: wie recall() - nur die geschwaerzte Frage wird eingebettet
        x = memory_geheim.schwaerzen(strip_envelopes(q[:ENVELOPE_SCAN]))[0][:TEXT_MAX]
        if x.strip() and _qget((model, x)) is None and x not in texts:
            texts.append(x)
    for i in range(0, len(texts), BATCH):
        part = texts[i:i + BATCH]
        try:
            mat = embed(part, ec, timeout=max(2.0, min(30.0, int(ec.get("query_timeout_ms") or 1200) / 1000 * 4)))
        except EmbedError:
            raise Fail(503, t("Der Embedding-Dienst ist nicht erreichbar – Messlauf abgebrochen (keine gemischte Messung)."),
                       "embed_unavailable")
        for x, v in zip(part, mat):
            _qput((model, x), v)


def _eval_group(fl, dauer_ids):
    """Kennzahlen einer Gruppe von Fall-Ergebnissen (siehe recall_eval)."""
    n = len(fl)
    ex = [f for f in fl if f["erwartet"] and not f["leer"]]
    leer = [f for f in fl if f["leer"]]

    def rec_mrr(f, mit_schwach):
        g = f["gefunden"] if mit_schwach or not f["schwach"] else []
        rc = (1.0 if g else 0.0) if f["mind"] else len(g) / len(f["erwartet"])
        return rc, (1.0 / min(x["rang"] for x in g) if g else 0.0)
    echt, alle = [rec_mrr(f, False) for f in ex], [rec_mrr(f, True) for f in ex]
    ver = [f for f in fl if f["veraltet"]]
    vor = [f for f in ver if f["_veraltet_vor_neu"]]
    slots = sum(len(f["top"]) for f in fl)
    dslots = sum(1 for f in fl for i in f["top"] if i in dauer_ids)
    dun = sum(1 for f in fl for i in f["top"] if i in dauer_ids and i not in f["erwartet"])

    def r(x):
        return round(x, 4)
    return {"n": n, "n_erwartet": len(ex), "n_leer": len(leer),
            "recall_at_k": r(sum(x[0] for x in echt) / len(echt)) if ex else None,
            "mrr": r(sum(x[1] for x in echt) / len(echt)) if ex else None,
            "recall_at_k_mit_schwach": r(sum(x[0] for x in alle) / len(alle)) if ex else None,
            "mrr_mit_schwach": r(sum(x[1] for x in alle) / len(alle)) if ex else None,
            "enthaltung": r(sum(1 for f in leer if not f["_echt"]) / len(leer)) if leer else None,
            "enthaltung_schwach_gezeigt": r(sum(1 for f in leer if f["schwach"]) / len(leer)) if leer else None,
            "veraltet_vor_neu": len(vor), "n_veraltet": len(ver),
            "dauerbrenner_anteil": r(dslots / slots) if slots else None,
            "dauerbrenner_unerwartet_anteil": r(dun / slots) if slots else None}


def recall_eval(uid, a, tok=None):
    """2816 (docs/MEMORY.md): Messlauf ueber die Faelle einer EIGENEN Datenbank - rein lesend (count=False, _lesen: kein Ring,
    kein Schatten, kein Graph-Puls, keine Zaehler, kein Nachholen von Vektoren). -> dict (Kennzahlen, Faelle)."""
    t0 = time.perf_counter()
    _rate(tok)                                   # einmal je Aufruf
    k = _int_arg(a.get("limit"), "limit", 1, LIMIT_MAX, LIMIT_DEF)
    od = a.get("ohne_dauer")
    if od is not None and not isinstance(od, bool):
        raise Fail(400, t("ungültige Angabe") + " (ohne_dauer)")
    dbid = a.get("database_id")
    if isinstance(dbid, bool) or not isinstance(dbid, int) or not 0 < dbid < 2 ** 63:
        raise Fail(400, t("ungültige Angabe") + " (database_id)")
    ec = ecfg()
    model = model_key(ec)
    with _db() as c:
        b = binding(uid, c)
        if not b["db"]:
            raise _not_bound()
        _check(c, tok, uid, b["db"], "view")
        w = _eval_gewichte(a.get("gewichte"), b["weights"])
        if dbid == b["db"]:
            raise Fail(400, t("Die Gedächtnis-Datenbank selbst kann nicht als Fall-Datenbank dienen."))
        try:
            _check(c, tok, uid, dbid, "view")
        except Fail:
            raise Fail(400, t("Keine eigene Datenbank mit dieser ID."))
        st = _db_state(c, uid, dbid)
        if st is None:
            raise Fail(400, t("Keine eigene Datenbank mit dieser ID."))
        cases, total = _eval_cases(c, uid, dbid, st[0])
        n_miss = len(_missing(c, uid, b["db"], model, 10000)) if model else 0
        now = time.time()
        # 2807 B3: Dauerbrenner aus den dauerhaften Zaehlern (nur lesen), Schwellen aus den Gewichten dieses Laufs
        ew_n, ew = ew_stand(c, uid, b["db"], now, w)
        ew_h = ew_einblendungen(c, uid, now, w)                  # 2918: Hook-Einblendungen (nur Anzeige)
        dau = ew_dauerbrenner(ew_n, ew, w)
        dau_titel = {r[0]: r[1] or "" for r in c.execute("SELECT id, title FROM note WHERE uid=? AND id = ANY(?)",
                                                          (uid, sorted(dau)))} if dau else {}
    cases = [x for x in cases if x["frage"]]
    _eval_warm(ec, model, [x["frage"] for x in cases])
    quellen, fl = {}, []
    for cs in cases:
        try:
            r = recall(uid, cs["frage"], cs["projekt"], k, tok, now=now, count=False, allow_snaps=True,
                       _w=w, _ohne_dauer=bool(od), _lesen=True)
        except Fail as f:
            if f.status != 400:
                raise
            continue
        if r.get("hinweis") in ("embed_timeout", "embed_error"):      # Dienst faellt waehrend des Laufs aus: nicht mischen
            raise Fail(503, t("Der Embedding-Dienst ist nicht erreichbar – Messlauf abgebrochen (keine gemischte Messung)."),
                       "embed_unavailable")
        tr = r["treffer"]
        ids = [x["id"] for x in tr]
        rang = {i: n for n, i in reversed(list(enumerate(ids, 1)))}
        gef = [{"id": i, "rang": rang[i]} for i in cs["erwartet"] if i in rang]
        first = min((g["rang"] for g in gef), default=None)
        vr = [rang[i] for i in cs["veraltet"] if i in rang]
        quellen[r["quelle"]] = quellen.get(r["quelle"], 0) + 1
        weak = any(x.get("schwach") for x in tr)
        fl.append({"id": cs["id"], "frage": kurz(cs["frage"], EVAL_KURZ), "faehigkeit": cs["faehig"], "erwartet": cs["erwartet"],
                   "veraltet": cs["veraltet"], "leer": cs["leer"], "mind": cs["mind"], "gefunden": gef, "top": ids,
                   "titel": {x["id"]: x["titel"] for x in tr}, "schwach": weak, "quelle": r["quelle"],
                   "_echt": bool(tr) and not weak,
                   "_veraltet_vor_neu": bool(vr) and (first is None or min(vr) < first)})
    nf = len(fl)
    cnt = {}
    for f in fl:
        for i in set(f["top"]):
            cnt[i] = cnt.get(i, 0) + 1
    kennz = {"gesamt": _eval_group(fl, dau), "faehigkeit": {}}
    for fh in sorted({f["faehigkeit"] for f in fl}):
        kennz["faehigkeit"][fh] = _eval_group([f for f in fl if f["faehigkeit"] == fh], dau)
    un = {i: sum(1 for f in fl if i in f["top"] and i not in f["erwartet"]) for i in dau}
    # 2807 B3: alle Dauerbrenner nach den Zaehlern - anteil = Anteil der Faelle mit der Zeile unter den Top-k (auch 0),
    # anteil_abrufe = ein_ew / Abrufe des Kontos
    kennz["dauerbrenner"] = sorted(({"id": i, "titel": dau_titel.get(i, ""), "anteil": round(cnt.get(i, 0) / nf, 4) if nf else 0.0,
                                     "unerwartet": un[i], "ein_ew": round(ew[i][0], 2), "gen_ew": round(ew[i][1], 2),
                                     "hook_ew": round(ew[i][2], 2), "anteil_abrufe": round(ew[i][0] / ew_n, 4)} for i in dau),
                                   key=lambda x: (-x["anteil_abrufe"], x["id"]))[:EVAL_DAUER_MAX]
    with _ring_lock:
        ring = len(_ring.get(uid) or ())
    from version import VERSION_LABEL
    qs = set(quellen)
    return {"version": VERSION_LABEL, "k": k, "quelle": ("gemischt" if len(qs) > 1 else next(iter(qs))) if qs else None,
            "quellen": quellen, "modell": model or None, "ohne_vektor": n_miss, "ohne_dauer": bool(od), "ring": ring,
            "abrufe_ew": round(ew_n, 2), "einblendungen_ew": round(ew_h, 2),
            "gewichte": {x: w[x] for x in WEIGHTS}, "faelle_gesamt": total, "faelle_gemessen": nf,
            "abgeschnitten": total > EVAL_MAX, "kennzahlen": kennz,
            "faelle": [{x: f[x] for x in ("id", "frage", "faehigkeit", "erwartet", "gefunden", "top", "schwach", "quelle")}
                       for f in fl],
            "ms": round((time.perf_counter() - t0) * 1000, 1)}


def mcp_recall_eval(tok, a):
    return frame(recall_eval(tok.uid, a, tok), "memory:eval")


def count_used(uid, ids, now=None):
    """2679 (docs/MEMORY.md 4.3): gemeldete Treffer zaehlen - hits + 1, last_hit = jetzt (je Abruf und id einmal), faellige
    spiegeln. -> (gueltige ids, Anzahl gezaehlt)."""
    now = now or time.time()
    got = ring_used(uid, ids, now)
    new = [i for i, nw in got.items() if nw]
    n = 0
    if new:
        with _db() as c:
            b = binding(uid, c)
            st = _db_state(c, uid, b["db"]) if b["db"] else None
            if st is None:
                return set(got), 0
            cols, _info = columns(st[0], b["map"])
            rows = c.execute("SELECT n.id, n.title, n.props, v.note_id FROM note n LEFT JOIN mem_vec v ON v.note_id = n.id AND v.uid = n.uid "
                             "WHERE n.uid=? AND n.parent_id=? AND n.id = ANY(?) AND n.deleted_at IS NULL AND n.archived IS NULL "
                             "AND n.is_template=0", (uid, b["db"], new)).fetchall()
            hl = _hl_s(b["weights"])
            with c:
                for nid, title, props, has in rows:
                    # 2807 B3: gen_ew + 1, ein_ew klingt nur ab (beide vorher auf now); 2918: hook_ew klingt mit ab
                    if has is not None:
                        c.execute(f"UPDATE mem_vec SET hits=hits+1, last_hit=?, gen_ew = gen_ew * {_EW_F} + 1, "
                                  f"ein_ew = ein_ew * {_EW_F}, hook_ew = hook_ew * {_EW_F}, "
                                  "ew_at = greatest(COALESCE(ew_at, ?), ?) WHERE note_id=? AND uid=?",
                                  (now, now, now, hl, now, now, hl, now, now, hl, now, now, nid, uid))
                    else:
                        f = fields_of(cols, title, _json_load(props, {}))
                        fm = _EW_F.replace('ew_at', 'mem_vec.ew_at')
                        c.execute("INSERT INTO mem_vec (note_id, uid, model, dim, vec, text_hash, hits, last_hit, updated, ein_ew, gen_ew, ew_at) "
                                  "VALUES (?,?,'',0,?,'',?,?,?,1,1,?) ON CONFLICT (note_id) DO UPDATE SET hits=mem_vec.hits+1, "
                                  f"last_hit=EXCLUDED.last_hit, gen_ew = mem_vec.gen_ew * {fm} + 1, "
                                  f"ein_ew = mem_vec.ein_ew * {fm}, hook_ew = mem_vec.hook_ew * {fm}, "
                                  "ew_at = greatest(COALESCE(mem_vec.ew_at, EXCLUDED.ew_at), EXCLUDED.ew_at)",
                                  (nid, uid, b"", int(f["abrufe"] or 0) + 1, now, now, now, now, now, hl, now, now, hl, now, now, hl))
                    n += 1
                due = c.execute("SELECT note_id, hits, last_hit FROM mem_vec WHERE uid=? AND note_id = ANY(?) AND "
                                "(mirrored IS NULL OR mirrored <= ?)", (uid, [r[0] for r in rows], now - MIRROR_GAP)).fetchall()
                if due:
                    mirror(c, uid, due, cols, b["db"], now)
    return set(got), n


def recall_used(uid, ids, tok=None, archiv=None):
    """recall_used (2603, docs/MEMORY.md 12.4; 2679: zaehlt jetzt auch die Abrufe, 4.3) - Schattenmodus: saga/memory_shadow.py.
    2675: archiv = ids von Archiv-Stuecken (eigener Ring, eigene Zaehler); ohne ids nur diese (Antwort ok + archiv_*)."""
    if archiv is not None:
        from saga import memory_archiv
        memory_archiv.pruefen(tok)
        if ids is None or ids == []:
            return dict({"ok": True}, **memory_archiv.used(uid, archiv))
        _ids_arg(ids)
        da = memory_archiv.used(uid, archiv)
        d = recall_used(uid, ids, tok)
        d.update(da)
        return d
    ids = _ids_arg(ids)
    _check_bound(uid, tok)
    from saga import memory_shadow
    ok, n = count_used(uid, ids)
    d = memory_shadow.used(uid, ids)
    sh_ign = set(d.get("ignoriert") or ()) if d.get("schatten") else set(ids)
    d["ignoriert"] = [i for i in ids if i not in ok and i in sh_ign]
    d["gezaehlt"] = n
    return d


def shadow_report(uid, tage=None, stichproben=None, tok=None, stunden=None):
    """Auswertung (2603, docs/MEMORY.md 13); 2715: stunden (1-72) geht vor tage (kurzes Zeitfenster)."""
    tage = _int_arg(tage, "tage", 1, 30, 14)
    n = _int_arg(stichproben, "stichproben", 0, 20, 8)
    stunden = _int_arg(stunden, "stunden", 1, 72, None)
    _check_bound(uid, tok)                       # pruef-mem3: Titel/Vorschau der Zeilen nur mit Recht auf die Datenbank
    from saga import memory_shadow
    return memory_shadow.report(uid, tage, n, stunden=stunden)


# --- Web: Bindung je Konto ---------------------------------------------------------------------------------------------
def _title(c, nid):
    r = c.execute("SELECT title FROM note WHERE id=?", (nid,)).fetchone()
    return (r[0] or "") if r else ""


def account_view(uid):
    with _db() as c:
        b = binding(uid, c)
        st = _db_state(c, uid, b["db"]) if b["db"] else None
        cols, info = columns(st[0] if st else {"props": []}, b["map"])
        core_ok = b["core"] and c.execute("SELECT 1 FROM note WHERE id=? AND uid=? AND deleted_at IS NULL", (b["core"], uid)).fetchone()
        dbs = [{"id": r[0], "title": r[1] or ""} for r in c.execute(
            "SELECT id, title FROM note WHERE uid=? AND kind='database' AND deleted_at IS NULL AND archived IS NULL AND is_template=0 "
            "ORDER BY updated DESC LIMIT 200", (uid,)).fetchall()]
        out = {"db": {"id": b["db"], "title": st[1]} if st else None,
               "core": {"id": b["core"], "title": _title(c, b["core"])} if core_ok else None,
               "map": b["map"], "columns": info if st else {}, "missing_required": [] if (not st or cols.get("inhalt")) else ["inhalt"],
               "weights": b["weights"], "weights_default": dict(WEIGHTS), "databases": dbs,
               "required": b["required"], "requirable": list(REMEMBER_HINT)}
        # 2601: Nickerchen-Status (Option in "Art", Anzahl, neuester)
        oname = b["map"].get("schnappschuss") or DEFAULT_MAP["schnappschuss"]
        snap = {"option": oname, "found": False, "count": 0, "latest": None}
        if st and snap_option(cols, b["map"]) is not None:
            snaps, _se = excluded(c, uid, b["db"], cols, b["map"])
            snap["found"], snap["count"] = True, len(snaps)
            if snaps:
                r = c.execute("SELECT max(created) FROM note WHERE uid=? AND id = ANY(?)", (uid, sorted(snaps))).fetchone()
                snap["latest"] = _iso(r[0]) if r and r[0] else None
        out["snapshot"] = snap
        out["shadow"] = shadow_view(c, uid)
        from saga import memory_archiv           # 2675
        out["archiv"] = memory_archiv.ansicht(c, uid)
    out["status"] = status(uid)
    return out


def shadow_since(c, uid):
    """memory.shadow -> Einschaltzeitpunkt (Unix-Sekunden) oder None (aus)."""
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k='memory.shadow'", (uid,)).fetchone()
    try:
        v = float(r[0]) if r else None
    except (TypeError, ValueError):
        v = None
    return v if v and math.isfinite(v) else None


def shadow_view(c, uid):
    from saga import memory_shadow
    since = shadow_since(c, uid)
    nl = c.execute("SELECT count(*) FROM mem_link WHERE uid=?", (uid,)).fetchone()[0]
    nt = c.execute("SELECT count(*) FROM mem_trace WHERE uid=? AND at >= ?", (uid, time.time() - memory_shadow.TRACE_KEEP)).fetchone()[0]
    return {"on": since is not None, "since": _iso(since) if since else None, "links": int(nl), "traces": int(nt),
            "running": memory_shadow.running(uid)}


def _set_kv(c, uid, k, v):
    if v is None:
        c.execute("DELETE FROM user_kv WHERE uid=? AND k=?", (uid, k))
    else:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, k, v))


def account_put(uid, b):
    """-> (status, dict). Siehe docs/MEMORY.md 1.2."""
    from saga.sharing import Access
    if not isinstance(b, dict):
        return 400, {"error": t("ungültige Anfrage"), "code": "bad_request"}
    rebind = False
    with _db() as c, c:
        acc = Access(c, uid)
        for k in ("db", "core"):
            if k not in b or b[k] is None:
                continue
            i = _int_or_none(b[k]) if not isinstance(b[k], bool) else None
            if i is None or not acc.role(i):
                return 404, {"error": t("Datenbank oder Seite nicht gefunden."), "code": "not_found"}
            if acc.owner(i) != uid:
                return 403, {"error": t("Nur eigene Datenbanken und Seiten – geteilte gehen nicht."), "code": "forbidden"}
            r = c.execute("SELECT kind FROM note WHERE id=? AND uid=? AND deleted_at IS NULL", (i, uid)).fetchone()
            if not r:
                return 404, {"error": t("Datenbank oder Seite nicht gefunden."), "code": "not_found"}
            if k == "db" and r[0] != "database":
                return 400, {"error": t("Das ist keine Datenbank."), "code": "bad_request"}
        if "map" in b and b["map"] is not None:
            m = b["map"]
            if not isinstance(m, dict) or any(k not in MAP_KEYS or not isinstance(v, str) or not v.strip() or len(v) > 100
                                              for k, v in m.items()):
                return 400, {"error": t("ungültige Angabe") + " (map)", "code": "bad_request"}
        if "required" in b and b["required"] is not None:
            rq = b["required"]
            if not isinstance(rq, list) or len(rq) > len(REMEMBER_HINT) or any(x not in REMEMBER_HINT for x in rq):
                return 400, {"error": t("ungültige Angabe") + " (required)", "code": "bad_request"}
        for k in ("shadow", "forget_traces", "archiv"):
            if k in b and not isinstance(b[k], bool):
                return 400, {"error": t("ungültige Angabe") + f" ({k})", "code": "bad_request"}
        if "weights" in b and b["weights"] is not None:
            if isinstance(b["weights"], dict):   # 2807 B3: frueher gueltige Schluessel (_W_ALT) still weglassen
                b = dict(b, weights={k: v for k, v in b["weights"].items() if k not in _W_ALT})
            w = b["weights"]
            if not isinstance(w, dict) or any(k not in _W_RANGE or isinstance(v, bool) or not isinstance(v, (int, float))
                                              or not math.isfinite(v) or not _W_RANGE[k][0] <= v <= _W_RANGE[k][1]
                                              for k, v in w.items()):
                return 400, {"error": t("ungültige Angabe") + " (weights)", "code": "bad_request"}
        old = binding(uid, c)
        if b.get("shadow") is True and not ((b["db"] if "db" in b else old["db"])):
            f = _not_bound()
            return 409, {"error": f.msg, "code": f.code}
        if "db" in b:
            _set_kv(c, uid, "memory.db", None if b["db"] is None else str(int(b["db"])))
            rebind = (b["db"] or None) != old["db"]
            if rebind:                           # 2807 B3: Abrufe des Kontos gehoeren zur alten Datenbank (2918: Einblendungen auch)
                _set_kv(c, uid, EW_KV, None)
                _set_kv(c, uid, EINBL_KV, None)
        if "core" in b:
            _set_kv(c, uid, "memory.core", None if b["core"] is None else str(int(b["core"])))
        if "map" in b:
            m = {k: v.strip() for k, v in (b["map"] or {}).items() if v.strip() != DEFAULT_MAP[k]}
            _set_kv(c, uid, "memory.map", json.dumps(m, ensure_ascii=False) if m else None)
            rebind = rebind or {k: v for k, v in m.items() if k in FIELDS} != {k: v for k, v in old["map_raw"].items() if k in FIELDS}
        if "weights" in b:
            w = {k: float(v) for k, v in (b["weights"] or {}).items() if float(v) != WEIGHTS[k]}
            _set_kv(c, uid, "memory.weights", json.dumps(w) if w else None)
        if "required" in b:                      # 2626: leer/null = nichts Pflicht (kein Schluessel, wie ab Werk)
            rq = required_of(b["required"] or [])
            _set_kv(c, uid, "memory.required", json.dumps(rq) if rq else None)
        # 2603: Schattenmodus (an: Zeitpunkt bleibt beim erneuten Einschalten; aus: Links/Spuren bleiben)
        was_on = shadow_since(c, uid) is not None
        if b.get("shadow") is True and not was_on:
            _set_kv(c, uid, "memory.shadow", str(int(time.time())))
        elif b.get("shadow") is False:
            _set_kv(c, uid, "memory.shadow", None)
        if "archiv" in b:                        # 2675: Archiv an/aus (aus: nichts Neues, recall sucht nicht; Daten bleiben)
            from saga import memory_archiv
            memory_archiv.setzen(c, uid, b["archiv"])
        if b.get("forget_traces") is True:
            n = c.execute("DELETE FROM mem_trace WHERE uid=?", (uid,)).rowcount
            print(f"gedaechtnis: Konto {_uh(uid)}: {n} Spuren geloescht", flush=True)
        shadow_on = shadow_since(c, uid) is not None
    if b.get("archiv") is True:                  # 2675: wieder eingeschaltet -> offene Stuecke einbetten (Worker)
        from saga import memory_archiv_embed
        memory_archiv_embed.schedule(uid)
    _load_bound()
    with _bound_lock:
        nb = binding(uid)["db"]
        if nb:
            _bound[uid] = nb
        else:
            _bound.pop(uid, None)
    if rebind:
        forget(uid)
        schedule(uid, whole=True, delay=0.5)
    if shadow_on and (rebind or not was_on):
        from saga import memory_shadow
        memory_shadow.schedule_backfill(uid)
    return 200, account_view(uid)


# --- 3722: "Gedaechtnis einrichten" - Datenbank, Ich-Kern und Bindung in einem Zug ------------------------------------------
SETUP_ART = ("Fakt", "Episode", "Entscheidung", "Ablauf", "Lehre", DEFAULT_MAP["schnappschuss"])
SETUP_HERKUNFT = tuple(h for h in HERKUNFT if h != "Marin")      # neue Datenbanken: "Assistent" statt "Marin"
SETUP_COLORS = ("blue", "green", "purple", "orange", "pink", "yellow", "red", "brown", "gray")
_SETUP_OPT_ID = re.compile(r"[^a-z0-9]+")


def _setup_options(names, first=0):
    out = []
    for i, n in enumerate(names):
        oid = _SETUP_OPT_ID.sub("_", n.casefold()).strip("_") or f"o{i}"
        out.append({"id": oid[:24], "name": n, "color": SETUP_COLORS[(i + first) % len(SETUP_COLORS)]})
    return out


def _setup_schema(uid):
    """Schema der neuen Gedaechtnis-Datenbank im Format der anderen Wege (notes._clean_schema, _schema_stamp): Spalten mit den
    Standardnamen (DEFAULT_MAP, die Zuordnung laeuft nach Namen) und dem ersten Typ aus TYPES. Namen der Auswahlwerte
    (Art, Herkunft) bleiben deutsche feste Namen; nur "Persönlich" (Startwert Projekt; "Privat" hiesse in anderen Sprachen "Zuhause") wird in der Kontosprache gespeichert."""
    from saga.notes import _clean_schema, _schema_stamp
    opts = {"art": _setup_options(SETUP_ART), "herkunft": _setup_options(SETUP_HERKUNFT),
            "projekt": _setup_options([t("Persönlich")])}
    props = []
    for f in FIELDS:
        p = {"id": f, "name": DEFAULT_MAP[f], "type": TYPES[f][0]}
        if f in opts:
            p["options"] = opts[f]
        elif p["type"] == "multi_select":
            p["options"] = []
        props.append(p)
    sch = _clean_schema({"props": props, "views": [{"id": "tabelle", "name": t("Tabelle"), "type": "table"}]})
    sch["views"] = [{"id": "tabelle", "name": t("Tabelle"), "type": "table"}]
    return _schema_stamp({}, sch, uid)


def _setup_core_body():
    """Neutrales Geruest des Ich-Kerns (nichts aus anderen Konten): ein Satz und drei Ueberschriften."""
    satz = t("Diese Seite liest dein Assistent zu Beginn jeder Sitzung. Schreib hier auf, wer er ist, wie ihr zusammenarbeitet und was er sich merken soll.")
    md = satz + "\n\n## " + t("Wer ich bin") + "\n\n## " + t("Wie ich arbeite") + "\n\n## " + t("Was ich mir merke") + "\n"
    from saga.pages import clean_blocks
    return clean_blocks(json.dumps({"blocks": api_v1.md_to_blocks(md)}, ensure_ascii=False))[0]


def _setup_bound(c, uid, b):
    """Gibt es schon eine Bindung, die noch etwas Lebendes trifft? (Ein Verweis auf eine geloeschte Datenbank/Seite blockiert nicht.)"""
    for k in ("db", "core"):
        if b[k] and c.execute("SELECT 1 FROM note WHERE id=? AND uid=? AND deleted_at IS NULL", (b[k], uid)).fetchone():
            return True
    return False


def account_setup(uid):
    """POST /api/account/memory/setup -> (status, dict wie account_view). Legt Datenbank "Gedaechtnis" (alle Spalten, Auswahl-
    Optionen) und Seite "Ich-Kern" an und bindet beide - in EINER Transaktion unter einer Sperre je Konto: scheitert etwas,
    bleibt nichts zurueck (auch nicht im Papierkorb); ein zweiter, gleichzeitiger Aufruf sieht danach die Bindung (409).
    Live-Ereignisse und der Abgleich laufen erst nach dem Commit. Vorhandenes wird nie veraendert."""
    from saga import actor
    from saga.core import account_lang
    from saga.notes import note_limit_error, tree_changed
    lang = account_lang(uid)
    with _in_lang(lang):
        title_db, title_core = t("Gedächtnis"), t("Ich-Kern")
        schema, body = _setup_schema(uid), _setup_core_body()
    now = time.time()
    with _db() as c, c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext(?))", (f"memory-setup:{uid}",))
        if _setup_bound(c, uid, binding(uid, c)):
            return 409, {"error": t("Es ist schon ein Gedächtnis eingerichtet."), "code": "already_bound"}
        lim = note_limit_error(c, uid, None)
        if lim:
            return 409, {"error": lim, "code": "limit"}
        ids = []
        for title, kind, sch, bd in ((title_db, "database", schema, json.dumps({"blocks": []})), (title_core, "page", None, body)):
            cur = c.execute("INSERT INTO note (uid, title, body, format, icon, parent_id, sort, tags, kind, schema, props, cover, cover_pos, "
                            "created, updated, updated_by, created_by, updated_actor) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (uid, title, bd, "blocks", None, None, now, "[]", kind,
                             json.dumps(sch, ensure_ascii=False) if sch else None, None, None, None, now, now, uid, uid,
                             actor.note_actor()))
            ids.append(cur.lastrowid)
        _set_kv(c, uid, "memory.db", str(ids[0]))
        _set_kv(c, uid, "memory.core", str(ids[1]))
        _set_kv(c, uid, "memory.map", None)      # Standardnamen; eine Zuordnung der alten (geloeschten) Datenbank passte nicht
        _set_kv(c, uid, EW_KV, None)
        _set_kv(c, uid, EINBL_KV, None)
        tree_changed(c, uid, ids, "created")
    _load_bound()
    with _bound_lock:
        _bound[uid] = ids[0]
    forget(uid)
    schedule(uid, whole=True, delay=0.5)
    print(f"gedaechtnis: Konto {_uh(uid)}: eingerichtet", flush=True)
    return 200, account_view(uid)


def bind_restored(uid, dbid, c=None):
    """Persoenliches Backup hat eine Bindung eingespielt (saga.userbackup._import_memory): Zuhoerer + Abgleich (+ Nachziehen
    der Verknuepfungen, wenn memory.shadow mitkam - Links/Spuren selbst gehen nicht mit, 2603)."""
    _load_bound(c)
    with _bound_lock:
        _bound[uid] = dbid
    forget(uid)
    schedule(uid, whole=True, delay=1)
    with _db() if c is None else contextlib.nullcontext(c) as c, c:   # c: nach dessen Commit noch gehalten (4345)
        on = shadow_since(c, uid) is not None
    if on:
        from saga import memory_shadow
        memory_shadow.schedule_backfill(uid, delay=30)


@router.get("/api/account/memory")
def api_memory_get(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _resp(401, {"error": "unauthorized"})
    return _resp(200, account_view(uid))


@router.put("/api/account/memory")
async def api_memory_put(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _resp(401, {"error": "unauthorized"})
    b = await _body(request)
    st, d = await run_in_threadpool(account_put, uid, b)
    return _resp(st, d)


@router.post("/api/account/memory/setup")
async def api_memory_setup(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _resp(401, {"error": "unauthorized"})
    st, d = await run_in_threadpool(account_setup, uid)
    return _resp(st, d)


PROBE_S = 3.0                    # "Jetzt vorbereiten": Probe-Aufruf des Endpunkts (Gesamtfrist)
PROBE_RATE = 6                   # je Konto und Minute (jeder Aufruf belegt einen der EMBED_WORKERS Plaetze bis zu PROBE_S)


@router.post("/api/account/memory/embed")
async def api_memory_embed(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _resp(401, {"error": "unauthorized"})
    from saga import apitok                      # Pruefer 2581: sonst koennte ein Konto den Endpunkt (und die 4 Plaetze) fluten
    with apitok._lock:
        wait = apitok._take(("memory-embed", uid), PROBE_RATE, time.time())
    if wait:
        return _resp(429, {"error": t("Zu viele Anfragen – bitte kurz warten."), "code": "rate_limited"}, {"Retry-After": str(wait)})
    if not (await run_in_threadpool(binding, uid))["db"]:
        f = _not_bound()
        return _resp(409, {"error": f.msg, "code": f.code})
    ec = ecfg()
    if configured(ec):
        # Knopf "Jetzt vorbereiten": erst kurz pruefen, ob der Dienst antwortet - sonst sofort ehrlich melden (statt
        # "wird vorbereitet" und eines Hintergrundlaufs, der gleich scheitert)
        try:
            await run_in_threadpool(embed, ["Saga"], ec, PROBE_S)
            _errors.pop(uid, None)
        except EmbedError as ex:
            _note_error(uid, ex)
            return _resp(503, {"error": _embed_msg(ex), "code": "embed_unreachable", "status": await run_in_threadpool(status, uid)})
    schedule(uid, whole=True, delay=0)
    return _resp(200, {"ok": True, "queued": 1 if configured(ec) else 0, "status": await run_in_threadpool(status, uid)})


# --- Admin (admin.py: /api/ai/embed...) --------------------------------------------------------------------------------
def admin_stats():
    model = model_key()
    with _db() as c:
        n_acc = len(bound_uids())
        models = {r[0] or "-": r[1] for r in c.execute("SELECT model, count(*) FROM mem_vec WHERE dim>0 GROUP BY model").fetchall()}
        rows = 0
        for uid, dbid in bound_uids().items():
            rows += c.execute("SELECT count(*) FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND archived IS NULL "
                              "AND is_template=0", (uid, dbid)).fetchone()[0]
    emb = models.get(model, 0) if model else 0
    from saga import memory_shadow
    cb, konten = cache_total()
    cb, konten = cb + memory_shadow.cache_bytes(), konten | memory_shadow.cache_accounts()      # 2617: Vektoren und Links
    return {"accounts": n_acc, "rows": rows, "embedded": emb, "stale": max(0, rows - emb) if model else 0,
            "running": bool(_running), "models": models,
            "cache": {"mb": round(cb / 1048576, 1), "accounts": len(konten), "max_mb": CACHE_MAX // 1048576}}


def admin_view():
    c = ecfg()
    s = {k: c.get(k) for k in ("enabled", "provider", "url", "model", "keep_alive", "timeout", "query_timeout_ms")}
    s["has_key"] = bool(c.get("api_key"))
    try:
        stats = admin_stats()
    except Exception:  # noqa: BLE001 - Anzeige
        stats = None
    return {"settings": s, "configured": configured(c), "where": where(c), "stats": stats}


def admin_values(b, cur):
    """JSON des Admins -> (werte, fehler). Leerer Schluessel = bisheriger."""
    if not isinstance(b, dict):
        return None, t("ungültige Anfrage")
    prov = b.get("provider") if b.get("provider") in PROVIDERS else "ollama"
    url = str(b.get("url") or "").strip()
    if url:
        url, err = norm_url(url, prov)
        if err:
            return None, err
    ka = str(b.get("keep_alive") if b.get("keep_alive") is not None else cur.get("keep_alive") or "").strip()[:8]
    if ka and not KEEP_RE.fullmatch(ka):
        return None, t("keep_alive: z. B. 5m, 30m, 2h oder -1")

    def num(k, lo, hi, d):
        try:
            return max(lo, min(hi, int(b.get(k) if b.get(k) is not None else cur.get(k) or d)))
        except (TypeError, ValueError):
            return d
    v = {"enabled": b.get("enabled") is True, "provider": prov, "url": url or "", "model": str(b.get("model") or "").strip()[:200],
         "api_key": str(b.get("api_key") or "").strip()[:500], "keep_alive": ka, "timeout": num("timeout", 2, 120, 15),
         "query_timeout_ms": num("query_timeout_ms", 200, 10000, 1200), "pinned": list(cur.get("pinned") or [])}
    if v["enabled"] and (not v["url"] or not v["model"]):
        return None, t("Zum Einschalten Adresse und Modell angeben.")
    return v, None


def admin_save(b):
    """-> (status, dict)."""
    from saga import ai
    cur = ecfg()
    v, err = admin_values(b, cur)
    if err:
        return 400, {"error": err}
    if v["url"]:
        ips, err = ai.resolve(v["url"])
        if err:
            return 400, {"error": err}
        v["pinned"] = ips
    else:
        v["pinned"] = []
    clear = b.get("clear_key") is True
    if auth.key_moved(v["api_key"], v["url"], cur, clear):          # Bugs-DB 2632 (nach den Adressregeln)
        return 400, {"error": auth.key_moved_msg()}
    if clear:                                         # Loeschen gewinnt (wie beim KI-Endpunkt)
        v["api_key"] = ""
    auth.save_setting("ai_embed", v, clear=("api_key",) if clear else ())
    new = ecfg()
    if model_key(cur) != model_key(new) or cur.get("url") != new.get("url") or cur.get("provider") != new.get("provider"):
        forget()
        with _qlock:
            _qcache.clear()
        schedule_all(delay=1)
    return 200, admin_view()


def admin_test(b):
    """Verbindungstest mit ungespeicherten Werten -> {ok, lines, dim, ms}."""
    from saga import ai
    cur = ecfg()
    v, err = admin_values(dict(b or {}, enabled=True), cur)
    if err:
        return {"ok": False, "lines": [f"✗ {err}"]}
    held = auth.key_moved(v["api_key"], v["url"], cur)
    v["api_key"] = auth.key_for(v["api_key"], v["url"], cur)        # Bugs-DB 2632: alter Schluessel nur an alte Gegenstelle
    ips, err = ai.resolve(v["url"])
    if err:
        return {"ok": False, "lines": [f"✗ {err}"]}
    lines = [t("✓ {host} aufgelöst: {ips}", host=urlparse(v["url"]).hostname, ips=", ".join(ips[:4]))]
    if held:
        lines.append(auth.key_held_msg())
    v["pinned"] = ips
    if where(v) == "internet":
        lines.append(t("Hinweis: Der Endpunkt liegt im Internet – Erinnerungen verlassen dann den Server."))
    t0 = time.perf_counter()
    try:
        m = embed(["Saga Verbindungstest"], v)
    except EmbedError as ex:
        lines.append("✗ " + _embed_msg(ex))
        return {"ok": False, "lines": lines}
    ms = (time.perf_counter() - t0) * 1000
    lines.append(t("✓ {model}: {dim} Dimensionen in {ms} ms", model=v["model"], dim=m.shape[1], ms=int(ms)))
    return {"ok": True, "lines": lines, "dim": int(m.shape[1]), "ms": round(ms, 1)}


def _embed_msg(ex):
    return {"timeout": t("Der Embedding-Endpunkt antwortet nicht rechtzeitig."),
            "blocked": t("Verbindung zum Embedding-Endpunkt nicht erlaubt (Adresse geändert? Neu speichern)."),
            "unreachable": t("Embedding-Endpunkt nicht erreichbar."),
            "redirect": t("Der Embedding-Endpunkt leitet weiter – Weiterleitungen sind nicht erlaubt."),
            "http": t("Der Embedding-Endpunkt antwortet mit Fehler {code}.", code=str(ex)),
            "bad_response": t("Unerwartete Antwort des Embedding-Endpunkts (kein Embedding-Modell?)."),
            "not_configured": t("Kein Embedding-Endpunkt eingetragen.")}.get(ex.code, ex.code)


# --- Kommandozeile: python run.py gedaechtnis einbetten [--konto <name>] --------------------------------------------
CLI_USAGE = "Aufruf: python run.py gedaechtnis einbetten|verknuepfen|archiv-nachfiltern [--konto <name>] [--trocken]"


def cli(args):
    import sys
    if not args or args[0] not in ("einbetten", "verknuepfen", "archiv-nachfiltern"):
        sys.exit(CLI_USAGE)
    konto, rest = None, list(args[1:])          # 3986: streng - Unbekanntes bricht ab (sonst liefe es still fuer alle Konten)
    if "--konto" in rest:
        i = rest.index("--konto")
        if i + 1 >= len(rest) or not rest[i + 1].strip() or rest[i + 1].startswith("-"):
            sys.exit(CLI_USAGE)
        konto = rest[i + 1]
        del rest[i:i + 2]
    if args[0] == "archiv-nachfiltern" and "--trocken" in rest:
        rest.remove("--trocken")
    if rest:
        sys.exit(f"Unbekannte Angabe: {' '.join(rest)}\n{CLI_USAGE}")
    if args[0] == "archiv-nachfiltern":          # 3986: Bestand mit dem aktuellen Filter nachschwaerzen
        from saga import memory_archiv
        with _db() as c:
            alle = [r[0] for r in c.execute("SELECT DISTINCT uid FROM mem_archiv ORDER BY uid").fetchall()]
        for uid in ([konto] if konto else alle):
            memory_archiv.nachfiltern(uid, trocken="--trocken" in args[1:])
        return
    _load_bound()
    uids = [konto] if konto else sorted(bound_uids())
    if args[0] == "verknuepfen":                 # 2603: Verknuepfungen "aehnlich" nachziehen (nur Konten mit Schattenmodus)
        from saga import memory_shadow
        for uid in uids:
            b = binding(uid)
            if not b["db"]:
                print(f"{uid}: kein Gedaechtnis gebunden")
                continue
            if not b["shadow"]:
                print(f"{uid}: Schattenmodus aus")
                continue
            r = memory_shadow.backfill(uid, log=print)
            print(f"{uid}: {r['rows']} Zeilen, {r['links']} Verknuepfungen neu")
        return
    if not configured():
        print("Hinweis: kein Embedding-Endpunkt eingetragen (Admin › KI › Embeddings) - recall nutzt Trigramme.")
    for uid in uids:
        if not binding(uid)["db"]:
            print(f"{uid}: kein Gedaechtnis gebunden")
            continue
        r = sync(uid, log=print)
        print(f"{uid}: {r['rows']} Zeilen, {r['embedded']} neu eingebettet, {r['dropped']} entfernt, {r['failed']} gescheitert")
