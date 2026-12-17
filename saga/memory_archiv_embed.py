"""Gedaechtnis-Archiv: Einbetten im Hintergrund und Vorauswahl im Speicher (2675, docs/MEMORY.md 15.5).

- Worker (start/stop): Konten mit neuen bzw. geaenderten Stuecken (schedule nach dem Ablegen, beim Start alle mit Rueckstand)
  werden in Stapeln zu BATCH eingebettet, hoechstens ein Stapel je PAUSE s (teilt sich die EMBED_WORKERS Plaetze von
  saga/memory.py). Gespeichert: float16-Vektor (Laenge 1) und Vorzeichen-Bits (dim/8 Byte) fuer die Vorauswahl.
- Nur wenn der Embedding-Endpunkt im Heimnetz liegt (memory.where() == "home"): Rohprotokolle verlassen das Haus nicht.
  Sonst bleibt das Archiv bei der Stichwortsuche.
- Vorauswahl: Bits je Konto und Modell im Speicher (SAGA_ARCHIV_CACHE_MB, Standard 64; 100 000 Stuecke ~ 13 MB),
  Hamming-Abstand mit numpy.bitwise_count; die besten Kandidaten werden mit den float16-Vektoren aus der Datenbank
  exakt nachbewertet (saga/memory_archiv.suche).
Datenschutz: keine Inhalte im Log, nur Zahlen und ein Kurz-Hash des Kontos."""
import os
import threading
import time
from collections import OrderedDict

import numpy as np

from db import connect as _db

BATCH = 16
PAUSE = 2.0                        # s zwischen zwei Stapeln (die GPU bleibt fuer recall und Whisper frei)
TIMEOUT = 60.0                     # Gesamtfrist je Stapel
CACHE_MAX = max(8, int(os.environ.get("SAGA_ARCHIV_CACHE_MB", "64") or 64)) * 1024 * 1024
_pending = OrderedDict()
_plock = threading.Lock()
_wake = threading.Event()
_stop = threading.Event()
_thread = [None]
_gen = {}                          # uid -> Zaehler (steigt bei jeder Aenderung der Vektoren/Stuecke)
_bits = OrderedDict()              # uid -> (model, gen, stamp, ids, bits, sens) - sens = Stueck aus markierter Sitzung (2675 1b)
_block = threading.Lock()
_skip = {}                         # uid -> {(id, text_hash)}: 3954 vom Endpunkt abgelehnte Stuecke (nur im Speicher, nach Neustart ein neuer Versuch)
SKIP_MAX = 5000


def _uh(uid):
    from saga.memory_archiv import _uh as h
    return h(uid)


def bump(uid):
    with _block:
        _gen[uid] = _gen.get(uid, 0) + 1


def vergessen(uid=None):
    with _block:
        if uid is None:
            _bits.clear()
        else:
            _bits.pop(uid, None)
            _gen[uid] = _gen.get(uid, 0) + 1


def schedule(uid, delay=0.5):
    bump(uid)
    with _plock:
        _pending[uid] = time.time() + delay
    _wake.set()


def erlaubt(ec=None):
    """Einbetten nur mit Endpunkt im Heimnetz (Annahme 2675: Rohprotokolle verlassen das Haus nicht)."""
    from saga import memory
    ec = ec if ec is not None else memory.ecfg()
    return bool(memory.model_key(ec)) and memory.where(ec) == "home"


def to_bytes(v):
    """float32-Vektor (Laenge 1) -> (float16-Bytes, Vorzeichen-Bits)."""
    v = np.asarray(v, dtype=np.float32)
    return v.astype("<f2").tobytes(), np.packbits(v > 0).tobytes()


def einbetten(uid, n_max=None, ec=None):
    """Stuecke ohne Vektor des aktuellen Modells einbetten (synchron). -> Anzahl. EmbedError geht durch."""
    from saga import memory
    ec = ec if ec is not None else memory.ecfg()
    if not erlaubt(ec):
        return 0
    model = memory.model_key(ec)
    done = 0
    while not _stop.is_set():
        sk = _skip.get(uid) or set()
        with _db() as c:
            from saga.memory_archiv import an
            if not an(c, uid):               # Archiv ausgeschaltet: nichts einbetten (Abgelegtes bleibt ohne Vektor)
                break
            rows = c.execute("SELECT id, text, text_hash FROM mem_archiv WHERE uid=? AND (vec IS NULL OR model<>?) "
                             "AND NOT ((id::text || ':' || text_hash) = ANY(?)) ORDER BY id LIMIT ?",
                             (uid, model, [f"{k[0]}:{k[1]}" for k in sk] or ["-"], BATCH)).fetchall()
        rows = [r for r in rows if (r[0], r[2]) not in sk]
        if not rows:
            break
        # 3954: ein vom Endpunkt abgelehntes Stueck (413 ...) blockiert nicht den Stapel; Netz-/Dienstfehler gehen als EmbedError durch
        vecs, kz = memory.embed_tolerant([r[1] for r in rows], ec, timeout=TIMEOUT)
        gut = 0
        with _db() as c, c:
            for r, v in zip(rows, vecs):
                if v is None:
                    if len(sk) >= SKIP_MAX:
                        sk.clear()
                    sk.add((r[0], r[2]))
                    _skip[uid] = sk
                    continue
                vb, bb = to_bytes(v)
                # nur, wenn der Text inzwischen nicht geaendert wurde (text_hash gleich)
                c.execute("UPDATE mem_archiv SET vec=?, bits=?, model=? WHERE id=? AND uid=? AND text_hash=?", (vb, bb, model, r[0], uid, r[2]))
                gut += 1
        if kz or gut < len(rows):
            print(f"archiv: Konto {_uh(uid)}: {gut} eingebettet, {kz} gekuerzt, {len(rows) - gut} uebersprungen", flush=True)
        done += gut
        bump(uid)
        if n_max is not None and done >= n_max:
            break
        if PAUSE and n_max is None:
            _stop.wait(PAUSE)
    return done


def _loop():
    from saga import memory
    while not _stop.is_set():
        _wake.wait(30)
        _wake.clear()
        now = time.time()
        with _plock:
            due = [u for u, at in _pending.items() if at <= now]
            for u in due:
                _pending.pop(u, None)
            nxt = min(_pending.values(), default=None)
        for uid in due:
            try:
                n = einbetten(uid)
                if n:
                    print(f"archiv: Konto {_uh(uid)}: {n} Stuecke eingebettet", flush=True)
            except memory.EmbedError as ex:
                print(f"archiv: Einbetten Konto {_uh(uid)}: {ex.code}", flush=True)
                with _plock:
                    _pending.setdefault(uid, time.time() + 300)
            except Exception as ex:  # noqa: BLE001 - der Worker laeuft weiter
                print(f"archiv: Einbetten Konto {_uh(uid)}: {type(ex).__name__}", flush=True)
        if nxt is not None:
            threading.Timer(max(0.05, nxt - time.time()), _wake.set).start()


def start():
    if _thread[0] is not None:
        return
    _stop.clear()
    try:
        with _db() as c:
            for (uid,) in c.execute("SELECT DISTINCT uid FROM mem_archiv WHERE vec IS NULL").fetchall():
                with _plock:
                    _pending[uid] = time.time() + 30
    except Exception:  # noqa: BLE001 - Tabelle (noch) nicht da
        pass
    th = threading.Thread(target=_loop, name="archiv-embed", daemon=True)
    _thread[0] = th
    th.start()


def stop():
    _stop.set()
    _wake.set()
    th = _thread[0]
    _thread[0] = None
    if th is not None:
        th.join(timeout=5)


# --- Vorauswahl ------------------------------------------------------------------------------------------------------------
def bits(c, uid, model, mit_maske=False):
    """(ids int64[n], bits uint8[n, dim/8]) des Kontos fuer das Modell, im Speicher (neu geladen, wenn sich etwas aenderte).
    mit_maske: dazu sens bool[n] = Stueck aus einer Sitzung mit sitzung_sensibel (Aenderungen der Marke: bump)."""
    with _block:
        g = _gen.get(uid, 0)
    st = c.execute("SELECT count(*), COALESCE(max(id), 0) FROM mem_archiv WHERE uid=? AND model=? AND bits IS NOT NULL",
                   (uid, model)).fetchone()
    stamp = (int(st[0]), int(st[1]))
    with _block:
        hit = _bits.get(uid)
        if hit and hit[0] == model and hit[1] == g and hit[2] == stamp:
            _bits.move_to_end(uid)
            return (hit[3], hit[4], hit[5]) if mit_maske else (hit[3], hit[4])
    rows = c.execute("SELECT a.id, a.bits, COALESCE(s.sitzung_sensibel, FALSE) FROM mem_archiv a LEFT JOIN mem_archiv_sitzung s "
                     "ON s.id = a.sitzung_id WHERE a.uid=? AND a.model=? AND a.bits IS NOT NULL ORDER BY a.id", (uid, model)).fetchall()
    n = len({len(bytes(r[1])) for r in rows})
    if n > 1:                            # gemischte Laengen (anderes Modell gleichen Namens): nur die haeufigste
        best = max({len(bytes(r[1])) for r in rows}, key=lambda k: sum(1 for r in rows if len(bytes(r[1])) == k))
        rows = [r for r in rows if len(bytes(r[1])) == best]
    ids = np.array([r[0] for r in rows], dtype=np.int64)
    sens = np.array([bool(r[2]) for r in rows], dtype=bool)
    w = len(bytes(rows[0][1])) if rows else 0
    mat = np.frombuffer(b"".join(bytes(r[1]) for r in rows), dtype=np.uint8).reshape(len(rows), w) if rows else np.zeros((0, 0), np.uint8)
    with _block:
        _bits[uid] = (model, g, stamp, ids, mat, sens)
        _bits.move_to_end(uid)
        total = sum(x[4].nbytes + x[3].nbytes + x[5].nbytes for x in _bits.values())
        while total > CACHE_MAX and len(_bits) > 1:
            k, x = next(iter(_bits.items()))
            if k == uid:
                break
            _bits.pop(k)
            total -= x[4].nbytes + x[3].nbytes + x[5].nbytes
    return (ids, mat, sens) if mit_maske else (ids, mat)


def vorauswahl(ids, mat, qv, k, ohne=None):
    """Die k Stuecke mit dem kleinsten Hamming-Abstand der Vorzeichen-Bits zur Frage. ohne = bool[n]: diese Stuecke nie
    (markierte Sitzungen bei recall auto) - sie belegen keinen der k Plaetze."""
    if not len(ids) or mat.shape[1] * 8 != len(qv):
        return []
    qb = np.packbits(np.asarray(qv) > 0)
    d = np.bitwise_count(np.bitwise_xor(mat, qb)).sum(axis=1, dtype=np.int32)
    weg = ohne is not None and len(ohne) == len(ids) and bool(ohne.any())
    if weg:
        d[ohne] = np.iinfo(np.int32).max
        k = min(k, int(len(ids) - ohne.sum()))
        if k <= 0:
            return []
    if len(ids) > k:
        idx = np.argpartition(d, k)[:k]
    else:
        idx = np.arange(len(ids))
    if weg:
        idx = idx[~ohne[idx]]
    return [int(x) for x in ids[idx]]
