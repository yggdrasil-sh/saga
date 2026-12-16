"""Gedaechtnis als Raum (Bugs-DB 3771, docs/MEMORY.md 16): Daten fuer die 3D-Ansicht /gedaechtnis (static/mem3d.js).
Zusaetzlich zum Graphen (saga/graph.py bleibt unveraendert). Nur die EIGENE gebundene Gedaechtnis-Datenbank der
ansehenden Person (memory.binding + _db_state: uid der Datenbank = Konto), nie Zeilen oder Zaehler anderer Konten.

GET  /api/memory/space[?sens=1] -> Knoten, Wolken, Faeden, Ich-Kern, Serverzeit, gemerkte Anordnung (Vertrag docs/MEMORY.md 16)
PUT  /api/memory/space {"layout": "projekt" | "aehnlich"} -> Anordnung je Konto merken (user_kv memory.space)
POST /api/memory/space/search {"text", "sens"?} -> Treffer der Suche (memory.recall mit count=False: zaehlt NICHT als Abruf,
     kein recall_used-Ring, kein Schatten, kein Live-Ereignis) - die Ansicht hebt nur hervor.

- Bewusstheit 0..1 (serverseitig): 0,5 * Frische + 0,32 * Haeufigkeit + 0,18 * Wichtigkeit/10; Frische = max(exp(-Tage seit
  letztem Abruf / 5), 0,55 * exp(-Alter / 3)), Haeufigkeit = min(1, ln(1 + Abrufe) / ln(30)). Abrufe und letzter Abruf live aus
  mem_vec (wie graph_rows); Zeilen ohne mem_vec-Zeile nehmen die Spalten "Abrufe"/"Letzter Abruf".
- Richtung "Nach Aehnlichkeit": Embeddings aus mem_vec (Modell wie recall). Spaerisches k-means (k 1..8, deterministisch) im
  vollen Raum ueber Erinnerungen ohne Schnappschuesse und ohne sensible; Wolken-Richtungen = Hauptachsen (PCA, 3D, geweisst)
  der Wolkenmitten, auf der Kugel auseinandergeschoben; je Wolke lokale PCA (2D) als Versatz in der Tangentialebene. Name einer
  Wolke = ihr kennzeichnendes Schlagwort (nur aus nicht sensiblen Zeilen), sonst der Titel der mittigsten Erinnerung. Ergebnis
  je Konto zwischengespeichert (Schluessel: Modell, Stand der Vektoren, Zeilenmenge). Ohne Vektor: feste Ersatzrichtung aus der
  ID, Wolke -1.
- Faeden = Schattenmodus-Verknuepfungen (mem_link, w_eff wie memory_shadow.graph_part), nur bei eingeschaltetem Modus, nur
  zwischen gelieferten Knoten, nie zu sensiblen Zeilen (12.6: werden ignoriert), hoechstens GRAPH_LINKS_MAX (die staerksten).
- Sensible Zeilen nur mit sens=1 (nie gemerkt), Schnappschuesse immer mit Merker (die Ansicht blendet sie ab Werk aus).
Keine Inhalte im Log."""
import hashlib
import math
import threading
import time
from collections import OrderedDict, deque

import numpy as np
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga import memory
from saga.api_v1 import Fail
from saga.core import _api_guard, _body, _json_load, t

router = APIRouter()

SPACE_KV = "memory.space"                 # Anordnung der 3D-Ansicht je Konto (user_kv); fehlt = "projekt"
LAYOUTS = ("projekt", "aehnlich")
NODES_MAX = 5000                          # wie der Graph: mehr zeichnet ein Browser nicht fluessig (die neuesten zuerst)
KURZ = 280                                # Kurzfassung je Knoten (die Seite selbst hat den Rest: "Seite oeffnen")
CORE_TEXT = 420
K_MAX = 8
CLOUD_SPREAD = 0.27                       # mittlerer Winkel (rad) einer Erinnerung zur Mitte ihrer Wolke
CLOUD_MAX = 0.6                           # hoechstens so weit (rad, Tangens) von der Mitte
SEARCH_RATE = 20                          # Suchen je Konto und Minute
SEARCH_LIMIT = 10
FIELDS = ("id", "titel", "kurz", "art", "projekt", "schlagworte", "wichtigkeit", "valenz", "abrufe", "letzter_abruf",
          "angelegt", "bewusstheit", "merker", "richtung", "wolke")
F_SNAP, F_SENS, F_NOVEC = 1, 2, 4         # merker (Bits): Schnappschuss, sensibel, ohne Vektor (Ersatzrichtung)


# --- Bewusstheit ------------------------------------------------------------------------------------------------------
def bewusstheit(now, created, last_hit=None, hits=0, wichtigkeit=None):
    """0..1 nach docs/MEMORY.md 16.2. Zeiten in Unix-Sekunden; Wichtigkeit 0..10 (fehlt: 5 wie imp = 0,5 in 4.1)."""
    def tage(x):
        return max(0.0, now - float(x)) / 86400
    rec = math.exp(-tage(last_hit) / 5) if last_hit else 0.0
    if created:
        rec = max(rec, 0.55 * math.exp(-tage(created) / 3))
    freq = min(1.0, math.log1p(max(0, int(hits or 0))) / math.log(30))
    try:
        w = 5.0 if wichtigkeit is None else max(0.0, min(10.0, float(wichtigkeit)))
    except (TypeError, ValueError):
        w = 5.0
    return max(0.0, min(1.0, 0.5 * rec + 0.32 * freq + 0.18 * w / 10))


# --- Anordnung je Konto -----------------------------------------------------------------------------------------------
def layout_of(c, uid):
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (uid, SPACE_KV)).fetchone()
    return r[0] if r and r[0] in LAYOUTS else LAYOUTS[0]


def set_layout(uid, v):
    with _db() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, SPACE_KV, v))


def nav_on(uid):
    """Menuepunkt "Gedaechtnis": nur mit gebundener, eigener, lebender Gedaechtnis-Datenbank. Fehler -> lieber weglassen."""
    try:
        with _db() as c:
            b = memory.binding(uid, c)
            return bool(b["db"]) and memory._db_state(c, uid, b["db"]) is not None
    except Exception:  # noqa: BLE001 - die Seite darf daran nicht scheitern
        return False


# --- Richtungen "Nach Aehnlichkeit" ------------------------------------------------------------------------------------
def _unit(x, axis=-1):
    n = np.linalg.norm(x, axis=axis, keepdims=True)
    return x / np.where(n > 1e-12, n, 1.0)


def _top(xc, r, rng):
    """Oberste r Hauptachsen (r x d) von xc (zentriert), randomisiert und deterministisch (rng mit festem Startwert)."""
    n, d = xc.shape
    r = max(1, min(r, n, d))
    if n <= 64:
        _u, _s, vt = np.linalg.svd(xc, full_matrices=False)
        vt = vt[:r]
    else:
        p = min(d, r + 8)
        y = xc @ rng.standard_normal((d, p))
        for _ in range(3):
            y, _ = np.linalg.qr(xc @ (xc.T @ y))
        _u, _s, vt = np.linalg.svd(y.T @ xc, full_matrices=False)
        vt = vt[:r]
    big = np.argmax(np.abs(vt), axis=1)                     # Vorzeichen festlegen: groesste Ladung positiv
    return vt * np.sign(vt[np.arange(len(vt)), big])[:, None]


def k_of(n):
    return 0 if n <= 0 else max(1, min(K_MAX, n, int(round(math.sqrt(n / 6)))))


def _kmeans(x, k, rng, iters=30):
    """Spaerisches k-means (x Zeilen Laenge 1) mit k-means++-Start (fester rng) -> (Mitten k x d, Zuordnung)."""
    n = len(x)
    first = int(np.argmax(x @ _unit(x.mean(axis=0))))       # mittigste Zeile zuerst (unabhaengig vom Zufall)
    cent = [x[first]]
    dist = 1.0 - x @ x[first]
    for _ in range(1, k):
        p = np.maximum(dist, 0) ** 2
        s = p.sum()
        i = int(rng.choice(n, p=p / s)) if s > 1e-12 else int(np.argmax(dist))
        cent.append(x[i])
        dist = np.minimum(dist, 1.0 - x @ x[i])
    cent = np.array(cent)
    lab = np.zeros(n, dtype=np.int64)
    for it in range(iters):
        sim = x @ cent.T
        new = np.argmax(sim, axis=1)
        if it and np.array_equal(new, lab):
            break
        lab = new
        for j in range(k):
            m = lab == j
            if m.any():
                cent[j] = _unit(x[m].sum(axis=0))
            else:                                           # leere Wolke: die am schlechtesten erklaerte Zeile
                far = int(np.argmin(sim[np.arange(n), lab]))
                cent[j] = x[far]
                lab[far] = j
    return cent, lab


def _spread(u0, iters=80):
    """Wolken-Richtungen (Einheitsvektoren) auseinanderschieben, ohne ihre Lage zueinander ganz aufzugeben."""
    u = u0.copy()
    k = len(u)
    if k < 2:
        return u
    want = min(1.9, 2.6 / math.sqrt(k))                     # Sehnenlaenge, ab der zwei Wolken getrennt wirken
    g = math.pi * (3 - math.sqrt(5))                        # deckungsgleiche Mitten: fester, kleiner Versatz (Fibonacci)
    u = _unit(u + 0.03 * np.array([[math.cos(g * i), 1 - 2 * (i + 0.5) / k, math.sin(g * i)] for i in range(k)]))
    for _ in range(iters):
        f = np.zeros_like(u)
        for i in range(k):
            dv = u[i] - u
            dd = np.linalg.norm(dv, axis=1)
            near = (dd < want) & (dd > 1e-9)
            f[i] = (dv[near] / dd[near][:, None] * (want - dd[near])[:, None]).sum(axis=0)
        u = _unit(u + 0.5 * f + 0.05 * (u0 - u))
    return u


def _tangent(u):
    a = np.array([0.0, 1.0, 0.0]) if abs(u[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e1 = _unit(np.cross(u, a))
    return e1, np.cross(u, e1)


def fallback_dir(nid):
    """Feste Ersatzrichtung (Einheitsvektor) aus der ID - fuer Erinnerungen ohne Vektor."""
    h = hashlib.sha256(f"mem3d|{nid}".encode()).digest()
    z = int.from_bytes(h[:4], "big") / 2 ** 32 * 2 - 1
    a = int.from_bytes(h[4:8], "big") / 2 ** 32 * 2 * math.pi
    r = math.sqrt(max(0.0, 1 - z * z))
    return [r * math.cos(a), z, r * math.sin(a)]


def project(ids, mat, core_mask, tags, titles):
    """ids (n), mat (n x d, Zeilen Laenge 1), core_mask (n bool: zaehlt fuer Wolken und Namen) ->
    ({id: ([x, y, z], wolke)}, [{"name", "richtung", "n"}]). Deterministisch fuer gleiche Eingaben."""
    n = len(ids)
    out, clouds = {}, []
    if n == 0:
        return out, clouds
    x = _unit(np.asarray(mat, dtype=np.float64))
    core_idx = np.flatnonzero(core_mask)
    name_idx = core_idx                                     # Namen nur aus Zeilen, die fuer Wolken zaehlen (nie sensible)
    k = k_of(len(core_idx))
    rng = np.random.default_rng(3771)
    if k == 0:                                              # nur Schnappschuesse/sensible: alle in eine Wolke ohne Namen
        core_idx = np.arange(n)
        k = 1
    xc = x[core_idx]
    cent, lab_core = _kmeans(xc, k, rng) if k > 1 else (_unit(xc.mean(axis=0))[None, :], np.zeros(len(xc), dtype=np.int64))
    lab = np.argmax(x @ cent.T, axis=1)                     # alle Zeilen (auch Schnappschuesse/sensible) zur naechsten Mitte
    lab[core_idx] = lab_core
    # Richtungen der Wolken: Hauptachsen der Mitten (3D, geweisst), dann auseinander
    if k >= 4:
        mu = cent.mean(axis=0)
        v3 = _top(cent - mu, 3, rng)
        p = (cent - mu) @ v3.T
        p = p / np.maximum(p.std(axis=0), 1e-9)
        if p.shape[1] < 3:
            p = np.hstack([p, np.zeros((k, 3 - p.shape[1]))])
        u = _unit(p)
    else:                                                   # wenige Wolken: feste, weit getrennte Richtungen
        u = np.array([[1.0, 0.15, 0.0], [-0.5, -0.1, 0.86], [-0.5, 0.05, -0.86]])[:k]
        if k == 1:
            u = np.array([[0.0, 0.0, 1.0]])
    u = _spread(_unit(u))
    # je Wolke: lokale Hauptachsen (2D) als Versatz in der Tangentialebene der Wolken-Richtung
    for j in range(k):
        m_all = np.flatnonzero(lab == j)
        m_core = np.intersect1d(m_all, core_idx)
        base = m_core if len(m_core) else m_all
        if not len(m_all):
            continue
        mu = x[base].mean(axis=0)
        if len(base) >= 3:
            v2 = _top(x[base] - mu, 2, rng)
            if len(v2) < 2:
                v2 = np.vstack([v2, np.zeros((1, x.shape[1]))])
            q = (x[m_all] - mu) @ v2.T
            rms = math.sqrt(float((((x[base] - mu) @ v2.T) ** 2).sum(axis=1).mean())) or 1.0
            q = q / rms * CLOUD_SPREAD
        else:
            q = np.zeros((len(m_all), 2))
        nq = np.linalg.norm(q, axis=1, keepdims=True)
        q = np.where(nq > CLOUD_MAX, q / np.maximum(nq, 1e-12) * CLOUD_MAX, q)
        e1, e2 = _tangent(u[j])
        d3 = _unit(u[j][None, :] + q[:, :1] * e1[None, :] + q[:, 1:2] * e2[None, :])
        for i, dv in zip(m_all, d3):
            out[int(ids[i])] = ([round(float(c_), 4) for c_ in dv], j)
    # Namen: kennzeichnendes Schlagwort (nur Zeilen, die fuer Wolken zaehlen), jedes hoechstens einmal
    all_cnt = {}
    per = [dict() for _ in range(k)]
    for i in name_idx:
        for tg in tags.get(int(ids[i]), ()):
            all_cnt[tg] = all_cnt.get(tg, 0) + 1
            per[lab[i]][tg] = per[lab[i]].get(tg, 0) + 1
    used = set()
    for j in range(k):
        m_core = [i for i in name_idx if lab[i] == j]
        cand = sorted((-(c_ * c_ / all_cnt[tg]), -c_, tg.casefold(), tg) for tg, c_ in per[j].items()
                      if tg.casefold() not in used and (c_ >= 2 or len(m_core) < 4))
        if cand:
            name = cand[0][3]
            used.add(name.casefold())
        elif m_core:
            mid = max(m_core, key=lambda i: (float(x[i] @ cent[j]), -int(ids[i])))
            name = memory.kurz(titles.get(int(ids[mid]), ""), 40)
        else:
            name = ""
        clouds.append({"name": name, "richtung": [round(float(c_), 4) for c_ in u[j]], "n": int((lab == j).sum())})
    return out, clouds


_pcache = OrderedDict()                   # uid -> (Schluessel, Ergebnis)
_plock = threading.Lock()
PCACHE_MAX = 16


def directions(c, uid, live_ids, core_ids, tags, titles):
    """-> ({id: ([x,y,z], wolke)}, wolken, ohne_vektor (set), ms, aus_speicher). Vektoren wie recall (memory.vectors)."""
    t0 = time.perf_counter()
    model = memory.model_key()
    if not model:
        return {}, [], set(live_ids), 0.0, False
    v = memory.vectors(c, uid, model)
    live = set(live_ids)
    sel = [i for i, nid in enumerate(v.ids.tolist()) if nid in live] if len(v.ids) else []
    ids = v.ids[sel] if sel else np.zeros(0, dtype=np.int64)
    core = np.array([int(nid) in core_ids for nid in ids.tolist()], dtype=bool)
    h = hashlib.sha256(ids.tobytes() + np.packbits(core).tobytes()).hexdigest()
    th = hashlib.sha256("\x1f".join(f"{nid}\x1e" + "\x1e".join(tags.get(nid, ())) + "\x1e" + titles.get(nid, "")
                                    for nid in ids.tolist() if nid in core_ids).encode()).hexdigest()
    key = (model, v.stamp, h, th)                           # Namen haengen an Schlagworten/Titeln der Zeilen
    with _plock:
        x = _pcache.get(uid)
        if x is not None and x[0] == key:
            _pcache.move_to_end(uid)
            res = x[1]
            hit = True
        else:
            res = None
            hit = False
    if res is None:
        res = project(ids, v.mat[sel] if sel else np.zeros((0, 1), dtype=np.float32), core, tags, titles)
        with _plock:
            _pcache[uid] = (key, res)
            _pcache.move_to_end(uid)
            while len(_pcache) > PCACHE_MAX:
                _pcache.popitem(last=False)
    dirs, clouds = res
    return dirs, clouds, live - set(dirs), (time.perf_counter() - t0) * 1000, hit


def forget(uid=None):
    with _plock:
        if uid is None:
            _pcache.clear()
        else:
            _pcache.pop(uid, None)


# --- Antwort --------------------------------------------------------------------------------------------------------
def _core_of(c, uid, core_id):
    if not core_id:
        return None
    r = c.execute("SELECT id, title, format, body FROM note WHERE id=? AND uid=? AND deleted_at IS NULL", (core_id, uid)).fetchone()
    if not r:
        return None
    return {"id": r[0], "titel": r[1] or "", "text": memory.kurz(memory.page_text(r[2], r[3]), CORE_TEXT)}


def _links(c, uid, ids, sens):
    from saga import memory_shadow as ms
    now = time.time()
    lst = []
    for a, b, g, u, zul, pin in c.execute("SELECT a, b, gewicht, untergrenze, zuletzt, gepinnt FROM mem_link WHERE uid=?", (uid,)).fetchall():
        if a in ids and b in ids and a not in sens and b not in sens and a != b:
            lst.append((ms.w_eff(float(g), float(u), float(zul), bool(pin), now), a, b))
    total = len(lst)
    if total > ms.GRAPH_LINKS_MAX:
        lst = sorted(lst, key=lambda z: (-z[0], z[1], z[2]))[:ms.GRAPH_LINKS_MAX]
    lst.sort(key=lambda z: (z[1], z[2]))
    return [[a, b, round(w, 3)] for w, a, b in lst], total


def space(uid, sens=False):
    """GET /api/memory/space -> dict (docs/MEMORY.md 16.1)."""
    t0 = time.perf_counter()
    now = time.time()
    with _db() as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        layout = layout_of(c, uid)
        b = memory.binding(uid, c)
        st = memory._db_state(c, uid, b["db"]) if b["db"] else None
        base = {"bound": st is not None, "layout": layout, "layouts": list(LAYOUTS), "now": int(now), "felder": list(FIELDS)}
        if st is None:
            return dict(base, db=None, nodes=[], arten=[], projekte=[], schlagworte=[], wolken=[], links=[], links_total=0,
                        shadow=False, core=None, sens=False, sens_n=0, truncated=False, ohne_vektor=0, quelle=None)
        dbid = b["db"]
        cols, _info = memory.columns(st[0], b["map"])
        snaps, sensset = memory.excluded(c, uid, dbid, cols, b["map"])
        rows = c.execute(memory._ROWS_SQL + " ORDER BY created DESC, id DESC", (uid, dbid)).fetchall()
        truncated = len(rows) > NODES_MAX
        rows = rows[:NODES_MAX]
        vec = {r[0]: r[1:] for r in c.execute("SELECT v.note_id, v.hits, v.last_hit FROM mem_vec v JOIN note n ON n.id = v.note_id "
                                              "AND n.uid = v.uid WHERE v.uid=? AND n.parent_id=?", (uid, dbid)).fetchall()}
        arten = [str(o.get("name") or "") for o in (cols["art"] or {}).get("options") or [] if isinstance(o, dict)]
        projekte = [str(o.get("name") or "") for o in (cols["projekt"] or {}).get("options") or [] if isinstance(o, dict)]
        ai, pi, ti, tags_l = {a: i for i, a in enumerate(arten)}, {p: i for i, p in enumerate(projekte)}, {}, []
        recs, tags, titles = [], {}, {}
        for nid, title, props, created in rows:
            if nid in sensset and not sens:
                continue
            f = memory.fields_of(cols, title, _json_load(props, {}))
            hv = vec.get(nid)
            if hv is not None:
                hits, last = max(0, int(hv[0] or 0)), (float(hv[1]) if hv[1] is not None else None)
            else:                                        # noch ohne mem_vec-Zeile: Spaltenwerte (Spiegel) als Startwert
                hits, last = max(0, int(f["abrufe"] or 0)), memory.ts_of(f["letzter_abruf"])
            for tg in f["schlagworte"]:
                if tg not in ti:
                    ti[tg] = len(tags_l)
                    tags_l.append(tg)
            tags[nid] = f["schlagworte"]
            titles[nid] = f["titel"]
            flags = (F_SNAP if nid in snaps else 0) | (F_SENS if nid in sensset else 0)
            recs.append([nid, f["titel"], memory.kurz(f["inhalt"], KURZ), ai.get(f["art"], -1) if f["art"] else -1,
                         pi.get(f["projekt"], -1) if f["projekt"] else -1, [ti[x] for x in f["schlagworte"]],
                         f["wichtigkeit"], f["valenz"], hits, int(last) if last else None, int(created or 0),
                         round(bewusstheit(now, created, last, hits, f["wichtigkeit"]), 4), flags])
        ids = {r[0] for r in recs}
        # Wolken nur aus nicht sensiblen, nicht Schnappschuss-Zeilen (gleiche Rechnung mit und ohne sens=1)
        all_live = [r[0] for r in rows]
        core_ids = {nid for nid in all_live if nid not in snaps and nid not in sensset}
        dirs, wolken, _novec, ms_dir, hit = directions(c, uid, all_live, core_ids,
                                                     {k: v for k, v in tags.items() if k in core_ids}, titles)
        for r in recs:
            d = dirs.get(r[0])
            if d is None:
                r[12] |= F_NOVEC
                r += [[round(x, 4) for x in fallback_dir(r[0])], -1]
            else:
                r += [d[0], d[1]]
        shadow = b["shadow"] is not None
        links, total = _links(c, uid, ids, sensset) if shadow else ([], 0)
        out = dict(base, db=dbid, nodes=recs, arten=arten, projekte=projekte, schlagworte=tags_l, wolken=wolken, links=links,
                   links_total=total, shadow=shadow, core=_core_of(c, uid, b["core"]), sens=bool(sens),
                   sens_n=len(sensset & set(all_live)), truncated=truncated, ohne_vektor=sum(1 for r in recs if r[12] & F_NOVEC),
                   quelle="embeddings" if memory.model_key() else "trigramm")
    out["ms"] = {"gesamt": round((time.perf_counter() - t0) * 1000, 1), "richtung": round(ms_dir, 1), "zwischenspeicher": hit}
    return out


# --- Suche (nur hervorheben, zaehlt nicht) ----------------------------------------------------------------------------
_srate = {}
_srate_lock = threading.Lock()


def _search_ok(uid, now=None):
    now = now or time.time()
    with _srate_lock:
        q = _srate.setdefault(uid, deque())
        while q and q[0] < now - 60:
            q.popleft()
        if len(q) >= SEARCH_RATE:
            return False
        q.append(now)
        if len(_srate) > 4096:                              # viele Konten: Alte vergessen (Grenze nur grob)
            for k in [k for k, v in _srate.items() if not v or v[-1] < now - 60]:
                _srate.pop(k, None)
        return True


def search(uid, text, sens=False):
    """-> (status, dict). memory.recall mit count=False: kein Ring fuer recall_used, keine Zaehler, kein Schatten, kein
    Live-Ereignis. Sensible Treffer nur mit sens (wie die Ansicht)."""
    if not isinstance(text, str) or not text.strip():
        return 400, {"error": "bad_request", "message": t("„text“ fehlt.")}
    if not _search_ok(uid):
        return 429, {"error": "rate_limited", "message": t("Zu viele Anfragen – bitte kurz warten.")}
    try:
        r = memory.recall(uid, text[:memory.TEXT_MAX], limit=SEARCH_LIMIT, count=False)
    except Fail as f:
        return f.status, {"error": f.code, "message": f.msg}
    hide = set()
    if not sens:
        with _db() as c:
            b = memory.binding(uid, c)
            st = memory._db_state(c, uid, b["db"]) if b["db"] else None
            if st is not None:
                cols, _ = memory.columns(st[0], b["map"])
                hide = memory.excluded(c, uid, b["db"], cols, b["map"])[1]
    hits = [[x["id"], round(float(x.get("score") or 0), 3)] + ([1] if x.get("schwach") else [])
            for x in r.get("treffer") or [] if x.get("id") not in hide]
    return 200, {"treffer": hits, "quelle": r.get("quelle"), "hinweis": r.get("hinweis")}


# --- Seite und Endpunkte ----------------------------------------------------------------------------------------------
@router.get("/gedaechtnis", response_class=HTMLResponse)
def page(request: Request):
    """Eigene Seite der 3D-Ansicht (Seitenleiste wie /saga). Ohne Anmeldung zur Anmeldung (Ruecksprung hierher); ohne
    gebundenes Gedaechtnis zeigt die Seite selbst den Hinweis (static/mem3d.js)."""
    from saga import ai_saga, avatars, chat, mfa
    from saga.core import ASSET_V, SEC_HEADERS, _session_user, remember_ui_lang, title, tmpl
    uid = _session_user(request)
    if not uid:
        return RedirectResponse("/login?next=/gedaechtnis", status_code=303)
    if (go := mfa.setup_redirect(request, uid)) is not None:
        return go
    remember_ui_lang(uid, request)
    with _db() as c:
        n_chat = chat.unread_total(c, uid)
    html = tmpl.get_template("gedaechtnis.html").render(title=title(), name=request.session.get("name", uid), uid=uid, v=ASSET_V,
                                                        chat_enabled=chat.enabled(), chat_unread=n_chat, me_avatar=avatars.my_url(uid),
                                                        side_cur="memory", saga_on=ai_saga.side_on(uid), mem_on=nav_on(uid))
    return HTMLResponse(html, headers=dict(SEC_HEADERS))


def _resp(st, d):
    return JSONResponse(d, status_code=st, headers={"Cache-Control": "no-store"})


@router.get("/api/memory/space")
async def api_space(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _resp(401, {"error": "unauthorized"})
    sens = request.query_params.get("sens") == "1"
    return _resp(200, await run_in_threadpool(space, uid, sens))


@router.put("/api/memory/space")
async def api_space_put(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _resp(401, {"error": "unauthorized"})
    b = await _body(request)
    v = b.get("layout") if isinstance(b, dict) else None
    if not isinstance(v, str) or v not in LAYOUTS:
        return _resp(400, {"error": "bad_request", "message": t("ungültige Angabe") + " (layout)"})
    await run_in_threadpool(set_layout, uid, v)
    return _resp(200, {"layout": v})


@router.post("/api/memory/space/search")
async def api_space_search(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _resp(401, {"error": "unauthorized"})
    b = await _body(request)
    if not isinstance(b, dict):
        return _resp(400, {"error": "bad_request", "message": t("ungültige Angabe")})
    st, d = await run_in_threadpool(search, uid, b.get("text"), b.get("sens") is True)
    return _resp(st, d)
