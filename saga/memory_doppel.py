"""Gedaechtnis - Unterbewusstsein Stufe 1 (Bugs-DB 3916, docs/MEMORY.md 17): Doppel-Kandidaten aus den gespeicherten
Embeddings (mem_vec) der EIGENEN gebundenen Gedaechtnis-Datenbank, Urteile und Tagesmarke je Konto. Kein Nachtjob, kein
Sprachmodell, kein Aufruf des Embedding-Endpunkts: die Suche rechnet nur mit den Vektoren, die schon da sind.

GET  /api/v1/memory/doppel[?doppel_min=0.8&limit=40&details=1] -> Paare (aehnlichste zuerst), Zahlen, Tagesmarke
POST /api/v1/memory/doppel/urteil {"urteile": [{"a","b","urteil"}] | "a","b","urteil", "fertig"?} -> nur der Urteilsspeicher
POST /api/v1/memory/doppel/erledigt -> Tagesmarke "heute geprueft" (Konto-Zeitzone wie wake)
MCP doppel_kandidaten / doppel_urteil (saga/tools.py, Bereich memory, nie fuer die Kollegin).

- Zusammengefuehrt, geloescht oder geaendert wird hier NIE etwas an Erinnerungen. Zusammenfuehren macht Claude nach dem
  ausdruecklichen Ja der Person ueber update_row bzw. remember mit "ersetzt" (danach filtert die mem_bezug-Kante das Paar).
- Kandidaten: Kosinus >= doppel_min (Standard 0,80) zwischen lebenden Zeilen der gebundenen Datenbank (nicht archiviert,
  nicht im Papierkorb, keine Vorlage) mit Vektor des aktuellen Modells (haeufigste Dimension, wie recall). Heraus: Schnapp-
  schuesse, Tageszusammenfassungen (memory.day_sums: Titel "Tageszusammenfassung JJJJ-MM-TT"), sensible Zeilen (auch als
  Partner; sie zaehlen nirgends mit), zwei Episoden (Art "Episode") bzw. zwei Tagesberichte (Titel "Tag <Ziffer>...")
  verschiedener Tage, Paare mit einer mem_bezug-Kante (ersetzt/belegt, beide Richtungen), endgueltig beurteilte Paare
  (kein_doppel, ergaenzung). "spaeter" gilt nur fuer den Tag des Urteils.
- Speicher ohne Migration: user_kv "memory.doppel" (JSON {"v": 1, "p": {"<a>-<b>": [urteil, tag, zeit]}, "erledigt": tag}).
  Beim Schreiben fallen Urteile zu Zeilen weg, die es in der gebundenen Datenbank nicht mehr gibt (Papierkorb oder
  geloescht), und abgelaufene "spaeter"; hoechstens URTEILE_MAX (die aeltesten fallen weg).
- Rechnen: Matrixprodukt in Bloecken (BLOCK Zeilen x n), nur das obere Dreieck - Speicher BLOCK * n statt n^2.
  Zwischenspeicher je Konto: Paare nach den festen Filtern, Schluessel = Modell, Stand von mem_vec, Zeilen-Stempel, Stand
  von mem_bezug, Spalten, Zeitzone, Schwelle. Urteile und Tagesmarke werden bei jedem Aufruf frisch angewandt.
Keine Inhalte im Log."""
import json
import re
import threading
import time
from collections import OrderedDict
from datetime import datetime

import numpy as np
from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga import memory
from saga.api_v1 import Fail
from saga.core import _body, _json_load, t

router = APIRouter()

KV = "memory.doppel"
URTEILE = ("kein_doppel", "ergaenzung", "spaeter")
ENDGUELTIG = ("kein_doppel", "ergaenzung")
MIN_DEF, MIN_LO, MIN_HI = 0.80, 0.70, 0.99       # Kosinus-Schwelle (darunter zu viel Rauschen, bge-m3)
LIMIT_DEF, LIMIT_MAX = 40, 200
URTEIL_BATCH = 50                # Urteile je Aufruf
URTEILE_MAX = 5000               # gespeicherte Urteile je Konto (darueber fallen die aeltesten weg)
TREFFER_MAX = 20000              # rohe Paare je Suche (die aehnlichsten); die Antwort zeigt hoechstens LIMIT_MAX
BLOCK = 512                      # Zeilen je Matrix-Block
INHALT_DETAILS = 2000
SEITE_DETAILS = 1500
CACHE_KONTEN = 16
ART_EPISODE = "Episode"
_TAGESBERICHT = re.compile(r"^\s*Tag\s+\d")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}")

_cache = OrderedDict()           # uid -> (schluessel, paare [(a, b, aehnlichkeit)], zeilen {id: (titel, felder, tag)})
_lock = threading.Lock()


# --- Urteilsspeicher ------------------------------------------------------------------------------------------------
def _key(a, b):
    a, b = (a, b) if a < b else (b, a)
    return f"{a}-{b}"


def _store(raw):
    """user_kv-Wert -> {"p": {key: [urteil, tag, zeit]}, "erledigt": tag|None}; Kaputtes zaehlt als leer."""
    d = _json_load(raw, {})
    p = d.get("p") if isinstance(d.get("p"), dict) else {}
    out = {}
    for k, v in p.items():
        if (isinstance(k, str) and re.fullmatch(r"\d{1,19}-\d{1,19}", k) and isinstance(v, list) and len(v) >= 2
                and v[0] in URTEILE and isinstance(v[1], str)):
            out[k] = [v[0], v[1][:10], v[2] if len(v) > 2 and isinstance(v[2], (int, float)) else 0]
    e = d.get("erledigt")
    return {"p": out, "erledigt": e[:10] if isinstance(e, str) else None}


def _read(c, uid, lock=False):
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?" + (" FOR UPDATE" if lock else ""), (uid, KV)).fetchone()
    return _store(r[0] if r else None)


def heute(zone, now=None):
    return datetime.fromtimestamp(time.time() if now is None else now, zone).date().isoformat()


def _gilt(u, tag):
    """Urteil [urteil, tag, zeit] wirkt heute? kein_doppel/ergaenzung immer, spaeter nur am Tag des Urteils."""
    return u is not None and (u[0] in ENDGUELTIG or (u[0] == "spaeter" and u[1] == tag))


# --- Suche ----------------------------------------------------------------------------------------------------------
def _bezug_stamp(c, uid):
    r = c.execute("SELECT count(*), COALESCE(max(angelegt), 0), COALESCE(sum(von * 3 + nach), 0) FROM mem_bezug WHERE uid=?",
                  (uid,)).fetchone()
    return (int(r[0]), float(r[1]), int(r[2]))


def _tag_of(f, created, zone):
    d = f.get("datum")
    if isinstance(d, str) and _ISO.match(d):
        return d[:10]
    return datetime.fromtimestamp(float(created or 0), zone).date().isoformat()


def _tagesart(f):
    """Episode oder Tagesbericht (Titel "Tag <Ziffer>...") -> zwei solche Zeilen verschiedener Tage sind nie Doppel."""
    return (isinstance(f.get("art"), str) and f["art"].strip().casefold() == ART_EPISODE.casefold()) or bool(_TAGESBERICHT.match(f["titel"]))


def paare_roh(mat, thr, cap=TREFFER_MAX, block=BLOCK):
    """Zeilen (normiert) -> [(i, j, s)] mit i < j und s >= thr, aehnlichste zuerst, hoechstens cap. Speicher block * n."""
    n = mat.shape[0]
    ii, jj, ss = [], [], []
    held = 0
    for s0 in range(0, n, block):
        blk = mat[s0:s0 + block] @ mat[s0:].T
        r, cc = np.nonzero(blk >= thr)
        keep = cc > r
        r, cc = r[keep], cc[keep]
        if r.size:
            ii.append(r + s0)
            jj.append(cc + s0)
            ss.append(blk[r, cc])
            held += r.size
            if held > 2 * cap:                   # zwischendurch auf die staerksten kuerzen
                i_, j_, s_ = np.concatenate(ii), np.concatenate(jj), np.concatenate(ss)
                o = np.argsort(-s_, kind="stable")[:cap]
                ii, jj, ss, held = [i_[o]], [j_[o]], [s_[o]], cap
    if not ii:
        return []
    i_, j_, s_ = np.concatenate(ii), np.concatenate(jj), np.concatenate(ss)
    o = np.lexsort((j_, i_, -s_))[:cap]
    return [(int(i_[k]), int(j_[k]), float(s_[k])) for k in o]


def _basis(c, uid, b, cols, zone, thr):
    """-> (paare [(a, b, s)] nach den festen Filtern, zeilen {id: (felder, tag)}) - zwischengespeichert je Konto."""
    model = memory.model_key()
    if not model:
        return None
    colkey = tuple((f, (cols.get(f) or {}).get("id")) for f in ("art", "sensibel", "datum", "inhalt", "projekt"))
    key = (b["db"], model, memory._stamp(c, uid, model), memory._rows_stamp(c, uid, b["db"]), _bezug_stamp(c, uid), colkey,
           memory.snap_option(cols, b["map"]), str(zone), thr)
    with _lock:
        x = _cache.get(uid)
        if x is not None and x[0] == key:
            _cache.move_to_end(uid)
            return x[1], x[2]
    snaps, sens = memory.excluded(c, uid, b["db"], cols, b["map"])
    weg = set(snaps) | set(sens) | set(memory.day_sums(c, uid, b["db"]))
    zeilen = {}
    for nid, title, props, created in c.execute(memory._ROWS_SQL, (uid, b["db"])).fetchall():
        if nid in weg:
            continue
        f = memory.fields_of(cols, title, _json_load(props, {}))
        if f["sensibel"]:
            continue
        zeilen[nid] = (f, _tag_of(f, created, zone))
    v = memory.vectors(c, uid, model)
    idx = [k for k, nid in enumerate(v.ids.tolist()) if nid in zeilen]
    paare = []
    if len(idx) >= 2:
        mat = v.mat[idx].astype(np.float32, copy=True)       # nie den geteilten Zwischenspeicher von recall aendern
        nrm = np.linalg.norm(mat, axis=1, keepdims=True)
        mat /= np.where(nrm > 0, nrm, 1.0)
        ids = v.ids[idx].tolist()
        kanten = {(min(a, b_), max(a, b_)) for a, b_ in c.execute("SELECT von, nach FROM mem_bezug WHERE uid=?", (uid,)).fetchall()}
        for i, j, s in paare_roh(mat, thr):
            a, b_ = ids[i], ids[j]
            a, b_ = (a, b_) if a < b_ else (b_, a)
            if (a, b_) in kanten:
                continue
            fa, fb = zeilen[a], zeilen[b_]
            if _tagesart(fa[0]) and _tagesart(fb[0]) and fa[1] != fb[1]:
                continue
            paare.append((a, b_, round(min(1.0, s), 4)))
    with _lock:
        _cache[uid] = (key, paare, zeilen)
        _cache.move_to_end(uid)
        while len(_cache) > CACHE_KONTEN:
            _cache.popitem(last=False)
    return paare, zeilen


def forget(uid=None):
    with _lock:
        if uid is None:
            _cache.clear()
        else:
            _cache.pop(uid, None)


def _bound(c, uid, tok):
    b = memory.binding(uid, c)
    if not b["db"]:
        raise memory._not_bound()
    memory._check(c, tok, uid, b["db"], "view")
    st = memory._db_state(c, uid, b["db"])
    if st is None:
        raise memory._db_gone()
    cols, _info = memory.columns(st[0], b["map"])
    return b, cols


def _float_arg(v, k, lo, hi, d):
    if v is None or v == "":
        return d
    if isinstance(v, bool):
        raise Fail(400, t("ungültige Angabe") + f" ({k})")
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise Fail(400, t("ungültige Angabe") + f" ({k})")
    if not lo <= x <= hi:                      # auch nan
        raise Fail(400, t("„{k}“: Zahl von {a} bis {b}.", k=k, a=lo, b=hi))
    return round(x, 4)


def _bool_arg(v, k):
    if v is None or v == "":
        return False
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v in ("0", "1", "true", "false"):
        return v in ("1", "true")
    raise Fail(400, t("ungültige Angabe") + f" ({k})")


def _zeile(nid, f, tag, details, body=None):
    out = {"id": nid, "titel": f["titel"], "kurz": memory.kurz(f["inhalt"]), "art": f["art"], "projekt": f["projekt"], "datum": tag}
    if details:
        out["inhalt"] = f["inhalt"][:INHALT_DETAILS]
        out["schlagworte"] = f["schlagworte"]
        out["wichtigkeit"] = f["wichtigkeit"]
        if body:
            out["seite"] = memory.page_text(body[0], body[1])[:SEITE_DETAILS]
    return out


def _zaehlen(paare, st, tag):
    """-> (offen [(a, b, s)], gesamt, spaeter_heute): endgueltig beurteilte fallen weg, spaeter von heute zaehlt getrennt."""
    offen, spaeter, gesamt = [], 0, 0
    for a, b_, s in paare:
        u = st["p"].get(f"{a}-{b_}")
        if u is not None and u[0] in ENDGUELTIG:
            continue
        gesamt += 1
        if _gilt(u, tag):
            spaeter += 1
        else:
            offen.append((a, b_, s))
    return offen, gesamt, spaeter


def kandidaten(uid, a=None, tok=None, now=None):
    """doppel_kandidaten / GET /api/v1/memory/doppel -> dict (docs/MEMORY.md 17.1). Aendert nichts."""
    a = a if isinstance(a, dict) else {}
    thr = _float_arg(a.get("doppel_min"), "doppel_min", MIN_LO, MIN_HI, MIN_DEF)
    lim = memory._int_arg(a.get("limit"), "limit", 1, LIMIT_MAX, LIMIT_DEF)
    details = _bool_arg(a.get("details"), "details")
    with _db() as c:
        b, cols = _bound(c, uid, tok)
        zone = memory._acct(c, uid)[1]
        tag = heute(zone, now)
        st = _read(c, uid)
        out = {"paare": [], "gesamt": 0, "unbeurteilt": 0, "spaeter_heute": 0, "doppel_min": thr, "limit": lim, "heute": tag,
               "heute_erledigt": st["erledigt"] == tag}
        bas = _basis(c, uid, b, cols, zone, thr)
        if bas is None:
            out["hinweis"] = "no_embeddings"
            return out
        paare, zeilen = bas
        offen, out["gesamt"], out["spaeter_heute"] = _zaehlen(paare, st, tag)
        out["unbeurteilt"] = len(offen)
        zeig = offen[:lim]
        bodies = {}
        if details and zeig:
            ids = sorted({x for p in zeig for x in p[:2]})
            bodies = {r[0]: (r[1], r[2]) for r in c.execute("SELECT id, format, body FROM note WHERE uid=? AND id = ANY(?)",
                                                              (uid, ids)).fetchall()}
        for a_, b_, s in zeig:
            out["paare"].append({"a": _zeile(a_, *zeilen[a_], details, bodies.get(a_)),
                                 "b": _zeile(b_, *zeilen[b_], details, bodies.get(b_)), "aehnlichkeit": s})
    return out


def wake_teil(c, uid, b, cols, zone, now=None):
    """Fuer wake: {"neu": n, "heute_erledigt": False} nur ohne Tagesmarke fuer heute und mit mindestens einem offenen
    Kandidaten (Standard-Schwelle), sonst None. Fehler fangt wake ab."""
    tag = heute(zone, now)
    st = _read(c, uid)
    if st["erledigt"] == tag:
        return None
    bas = _basis(c, uid, b, cols, zone, MIN_DEF)
    if bas is None:
        return None
    offen, _g, _s = _zaehlen(bas[0], st, tag)
    return {"neu": len(offen), "heute_erledigt": False} if offen else None


# --- Urteile --------------------------------------------------------------------------------------------------------
def _id_arg(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v < 2 ** 63 else None


def urteil(uid, a, tok=None, now=None):
    """doppel_urteil / POST /api/v1/memory/doppel/urteil -> dict. Schreibt NUR den eigenen Urteilsspeicher (user_kv).
    Urteile ueber Zeilen ausserhalb der eigenen gebundenen Datenbank werden ignoriert (ignoriert, grund fremd)."""
    if not isinstance(a, dict):
        raise Fail(400, t("ungültige Anfrage"))
    liste = a.get("urteile")
    if liste is None and any(a.get(k) is not None for k in ("a", "b", "urteil")):
        liste = [{"a": a.get("a"), "b": a.get("b"), "urteil": a.get("urteil")}]
    liste = [] if liste is None else liste
    fertig = _bool_arg(a.get("fertig"), "fertig")
    if not isinstance(liste, list) or len(liste) > URTEIL_BATCH or not (liste or fertig):
        raise Fail(400, t("„{k}“: Zahl von {a} bis {b}.", k="urteile", a=1, b=URTEIL_BATCH))
    neu, ign = [], []
    for x in liste:
        if not isinstance(x, dict) or x.get("urteil") not in URTEILE or _id_arg(x.get("a")) is None or _id_arg(x.get("b")) is None:
            raise Fail(400, t("ungültige Angabe") + " (urteile: a, b, urteil = kein_doppel | ergaenzung | spaeter)")
        if x["a"] == x["b"]:
            ign.append({"a": x["a"], "b": x["b"], "grund": "gleich"})
            continue
        neu.append((min(x["a"], x["b"]), max(x["a"], x["b"]), x["urteil"]))
    with _db() as c:
        b, _cols = _bound(c, uid, tok)
        zone = memory._acct(c, uid)[1]
        tag = heute(zone, now)
        ids = sorted({i for p in neu for i in p[:2]})
        eigen = {r[0] for r in c.execute("SELECT id FROM note WHERE uid=? AND parent_id=? AND id = ANY(?) AND deleted_at IS NULL "
                                         "AND is_template=0", (uid, b["db"], ids)).fetchall()} if ids else set()
        gut = []
        for p in neu:
            if p[0] in eigen and p[1] in eigen:
                gut.append(p)
            else:
                ign.append({"a": p[0], "b": p[1], "grund": "fremd"})
        if not gut and not fertig:               # nichts Gueltiges: Speicher bleibt byteweise, wie er ist
            st = _read(c, uid)
            return {"gespeichert": 0, "ignoriert": ign, "heute": tag, "heute_erledigt": st["erledigt"] == tag,
                    "urteile_gesamt": len(st["p"])}
        ts = time.time() if now is None else now
        with c:
            c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, ?, ?) ON CONFLICT (uid, k) DO NOTHING", (uid, KV, "{}"))
            st = _read(c, uid, lock=True)
            for x, y, u in gut:
                st["p"][f"{x}-{y}"] = [u, tag, ts]
            if fertig:
                st["erledigt"] = tag
            # aufraeumen: abgelaufene "spaeter", Zeilen, die es in der gebundenen Datenbank nicht mehr gibt, Obergrenze
            p = {k: v for k, v in st["p"].items() if v[0] in ENDGUELTIG or v[1] >= tag}
            alle = sorted({int(i) for k in p for i in k.split("-")})
            da = {r[0] for r in c.execute("SELECT id FROM note WHERE uid=? AND parent_id=? AND id = ANY(?) AND deleted_at IS NULL",
                                          (uid, b["db"], alle)).fetchall()} if alle else set()
            p = {k: v for k, v in p.items() if all(int(i) in da for i in k.split("-"))}
            if len(p) > URTEILE_MAX:
                p = dict(sorted(p.items(), key=lambda kv: (kv[1][2], kv[0]))[-URTEILE_MAX:])
            st["p"] = p
            c.execute("UPDATE user_kv SET v=? WHERE uid=? AND k=?",
                      (json.dumps({"v": 1, "p": p, "erledigt": st["erledigt"]}, separators=(",", ":")), uid, KV))
    return {"gespeichert": len(gut), "ignoriert": ign, "heute": tag, "heute_erledigt": st["erledigt"] == tag, "urteile_gesamt": len(p)}


def erledigt(uid, tok=None, now=None):
    return urteil(uid, {"fertig": True}, tok, now)


# --- REST -----------------------------------------------------------------------------------------------------------
@router.get("/api/v1/memory/doppel")
async def v1_doppel(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, scope="memory")
    if err is not None:
        return err
    try:
        memory._rate(tok)
        d = await run_in_threadpool(kandidaten, tok.uid, dict(request.query_params), tok)
    except Fail as f:
        return memory._fail(f)
    return memory._resp(200, d)


async def _post(request, fn, leer_ok=False):
    from saga.apitok import authed
    tok, err = authed(request, write=True, scope="memory")
    if err is not None:
        return err
    raw = await request.body()
    b = {} if leer_ok and not raw.strip() else await _body(request)
    if b is None:
        return memory._resp(400, {"error": t("ungültige Anfrage"), "code": "bad_request"})
    try:
        memory._rate(tok)
        d = await run_in_threadpool(fn, tok.uid, b, tok)
    except Fail as f:
        return memory._fail(f)
    return memory._resp(200, d)


@router.post("/api/v1/memory/doppel/urteil")
async def v1_urteil(request: Request):
    return await _post(request, urteil)


@router.post("/api/v1/memory/doppel/erledigt")
async def v1_erledigt(request: Request):
    return await _post(request, lambda uid, _b, tok: erledigt(uid, tok), leer_ok=True)


# --- MCP (saga/tools.py) --------------------------------------------------------------------------------------------
def mcp_doppel_kandidaten(tok, a):
    memory._rate(tok)
    return memory.frame(kandidaten(tok.uid, a, tok))


def mcp_doppel_urteil(tok, a):
    memory._rate(tok)
    return memory.frame(urteil(tok.uid, a, tok))
