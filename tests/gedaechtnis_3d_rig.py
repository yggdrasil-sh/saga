"""Vorbereitung fuer tests/browser_gedaechtnis_3d.js (Bugs-DB 3771): erfundenes Gedaechtnis fuer ein Konto - Datenbank
"Sternenarchiv (Raum-Test)" mit n Zeilen (Fantasie-Titel, sieben erfundene Projekte, Arten, Schlagworte, ein paar sensible
Zeilen und Schnappschuesse), gebunden als memory.db, Ich-Kern-Seite, Schattenmodus an mit Faeden (mem_link), Abruf-Zaehler
in mem_vec (einige in den letzten 24 h: Nachleuchten). Vektoren: Fake-Embedding des eingebetteten Textes (tests/fakeai.py,
Modell fake-embed) plus Themen-Richtung, damit "Nach Aehnlichkeit" Wolken zeigt; der text_hash stimmt, der Server bettet also
nichts neu ein. Die Embeddings zeigen auf tests/fakeai.py an Port <fake> (startet die Browser-Reihe). Ein API-Token mit
Bereich memory (recall ueber REST fuer den Live-Puls). Keine echten Daten.
  PYTHONPATH=tests/pgshim:. python tests/gedaechtnis_3d_rig.py setup <konto> <n> <fake-port>   -> JSON {db, core, ids, token}
  PYTHONPATH=tests/pgshim:. python tests/gedaechtnis_3d_rig.py hits <konto> <id>               -> JSON {hits, last}
  PYTHONPATH=tests/pgshim:. python tests/gedaechtnis_3d_rig.py clean <konto>
Zustand in G3_STATE (Standard <STATE_DIR bzw. /tmp>/gedaechtnis-3d-<konto>.json; STATE_DIR ist je Slot eigen, 3901)."""
import contextlib
import json
import os
import random
import secrets
import sys
import time

import auth
import db

PROJ = ["Sternwarte", "Drachenpost", "Nebelgarten", "Kristallbahn", "Mondbäckerei", "Wolkenwerft", "Leuchtturm-Archiv"]
ARTS = ["Fakt", "Episode", "Entscheidung", "Ablauf", "Lehre"]
THEMES = [("Laternen", ["Laterne", "Docht", "Glimmer", "Funkenglas"]), ("Karten", ["Sternkarte", "Kompassrose", "Meridian", "Atlas"]),
          ("Tränke", ["Elixier", "Mondtau", "Kräuterbrand", "Phiole"]), ("Maschinen", ["Zahnrad", "Dampfkessel", "Uhrwerk", "Pleuel"]),
          ("Wetter", ["Nebelbank", "Wolkenbruch", "Polarlicht", "Hagelkorn"]), ("Bücher", ["Folio", "Pergament", "Siegel", "Register"]),
          ("Gärten", ["Mondrose", "Farnhain", "Glockenmoos", "Silberdorn"]), ("Reisen", ["Luftschiff", "Fährhafen", "Karawane", "Brückenzoll"])]
ADJ = ["Silberne", "Vergessene", "Leise", "Gläserne", "Alte", "Schwebende", "Kupferne", "Verborgene", "Blaue", "Neunte", "Wandernde", "Stille"]
ORT = ["am Nordtor", "im Turm", "hinter dem Wasserfall", "unter der Brücke", "im Ostflügel", "am Kai", "im Gewölbe", "über den Dächern",
       "im Uhrenhof", "am Sternenpass"]
PROPS = [{"name": "Inhalt", "type": "text"}, {"name": "Schlagworte", "type": "multi_select", "options": [t for t, _w in THEMES] + ["Merkzettel", "Rätsel"]},
         {"name": "Projekt", "type": "select", "options": PROJ}, {"name": "Art", "type": "select", "options": ARTS + ["Schnappschuss"]},
         {"name": "Wichtigkeit", "type": "number"}, {"name": "Valenz", "type": "number"}, {"name": "Sensibel", "type": "checkbox"},
         {"name": "Abrufe", "type": "number"}, {"name": "Letzter Abruf", "type": "date"}]


def _state(uid):
    return os.environ.get("G3_STATE") or os.path.join(os.environ.get("STATE_DIR") or "/tmp", f"gedaechtnis-3d-{uid}.json")


def _tok(uid):
    from saga import apitok
    return apitok.Tok(10 ** 9 + 37711, uid, "g3", "sga_g3", apitok.SCOPES, None, None)


def setup(uid, n="1000", port="8908"):
    db.wait_ready()
    import numpy as np
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import fakeai
    from saga import api_struct, api_v1, apitok, memory
    from saga.core import _tok_hash
    clean(uid, quiet=True)
    if not auth.get_user(uid):
        sys.exit(f"Konto {uid} fehlt")
    n = int(n)
    auth.save_setting("ai_embed", {"enabled": True, "provider": "openai", "url": f"http://127.0.0.1:{port}/v1", "model": "fake-embed",
                                   "api_key": "", "keep_alive": "30m", "timeout": 15, "query_timeout_ms": 3000, "pinned": ["127.0.0.1"]})
    tk = _tok(uid)
    mem = api_struct.database_create(tk, {"title": "Sternenarchiv (Raum-Test)", "properties": PROPS})[1]["id"]
    core = api_v1.page_create(tk, {"title": "Ich-Kern der Sternwarte", "markdown":
                                   "Ich bin eine erfundene Archivarin der Sternwarte. Ich sammle Karten, Laternen und Wetterzeichen, "
                                   "verknüpfe, was zusammengehört, und vergesse nichts ganz."})[1]["id"]
    rr = random.Random(3771)
    now = time.time()
    rows, theme_of, ids = [], {}, {}
    for i in range(n):
        th = rr.randrange(len(THEMES))
        tname, words = THEMES[th]
        proj = PROJ[(th + (0 if rr.random() < 0.55 else rr.randrange(len(PROJ)))) % len(PROJ)]
        w = rr.choice(words)
        title = f"{rr.choice(ADJ)} {w} {rr.choice(ORT)}"
        if title in ids:
            title += f" ({i})"
        art = ARTS[rr.randrange(len(ARTS))]
        sens = i % 97 == 13
        text = f"{w} und {rr.choice(words)}: {rr.choice(['erprobt', 'notiert', 'beobachtet', 'verworfen', 'beschlossen'])} " \
               f"im Projekt {proj}, Eintrag {i}."
        tags = [tname] + (["Merkzettel"] if rr.random() < 0.2 else []) + (["Rätsel"] if rr.random() < 0.1 else [])
        props = {"Inhalt": text, "Projekt": proj, "Art": art, "Schlagworte": tags, "Wichtigkeit": rr.randrange(1, 11),
                 "Valenz": round(rr.uniform(-1, 1), 2)}
        if sens:
            props["Sensibel"] = True
        rid = api_v1.row_create(tk, mem, {"title": title, "properties": props})[1]["id"]
        ids[title] = rid
        theme_of[rid] = th
        rows.append(rid)
    with db.connect() as c, c:
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.db', ?) ON CONFLICT (uid, k) DO UPDATE SET v=EXCLUDED.v", (uid, str(mem)))
    # zwei unverwechselbare Zeilen fuer Suche und recall (Vektor = reines Fake-Embedding, wird sicher gefunden)
    uniq = {}
    for t_, x_, pj in (("Kometenstaub im Messingfernrohr", "Kometenstaub sammelt sich im Messingfernrohr, mit Zobelpinsel ausfegen", "Sternwarte"),
                       ("Glockenblumen-Orakel am Brunnen", "Das Glockenblumen-Orakel antwortet nur bei Vollmond, Tauperlen mitbringen", "Nebelgarten")):
        uniq[t_] = api_v1.row_create(tk, mem, {"title": t_, "properties": {"Inhalt": x_, "Projekt": pj, "Art": "Episode", "Schlagworte": ["Rätsel"],
                                                                        "Wichtigkeit": 6, "Valenz": 0.4}})[1]["id"]
        rows.append(uniq[t_])
        theme_of[uniq[t_]] = -1
    snaps = []
    for k in range(3):
        snaps.append(memory.nap(uid, {"stimmung": ["ruhig", "neugierig", "müde"][k], "gedanke": f"Erfundener Schnappschuss {k + 1}."}, tk)[1]["id"])
    with db.connect() as c, c:
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.core', ?) ON CONFLICT (uid, k) DO UPDATE SET v=EXCLUDED.v", (uid, str(core)))
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.shadow', ?) ON CONFLICT (uid, k) DO UPDATE SET v=EXCLUDED.v",
                  (uid, str(int(now - 40 * 86400))))
        st = memory._db_state(c, uid, mem)
        cols, _ = memory.columns(st[0], memory.binding(uid, c)["map"])
        live = memory._live_rows(c, uid, mem, cols)
        nrs = np.random.default_rng(3771)
        cent = nrs.standard_normal((len(THEMES), 256))
        cent /= np.linalg.norm(cent, axis=1, keepdims=True)
        vrows = []
        for nid, txt, th_, _f in live:
            v = np.array(fakeai.fake_embed(txt, "fake-embed"), dtype=np.float64)
            th0 = theme_of.get(nid, rr.randrange(len(THEMES)))
            if th0 >= 0:
                v = v * 0.55 + cent[th0]
            v = (v / np.linalg.norm(v)).astype("<f4")
            x = rr.random()
            hits = 0 if x < 0.35 or theme_of.get(nid) == -1 else int(rr.expovariate(1 / 6)) + 1
            ago = None if not hits else (rr.uniform(0.05, 23) if rr.random() < 0.08 else rr.uniform(1, 60 * 24))
            vrows.append((nid, uid, v.tobytes(), th_, hits, None if ago is None else now - ago * 3600, now))
        c.executemany("INSERT INTO mem_vec (note_id, uid, model, dim, vec, text_hash, hits, last_hit, updated) VALUES (?,?,'fake-embed',256,?,?,?,?,?) "
                      "ON CONFLICT (note_id) DO UPDATE SET model=EXCLUDED.model, dim=EXCLUDED.dim, vec=EXCLUDED.vec, text_hash=EXCLUDED.text_hash, "
                      "hits=EXCLUDED.hits, last_hit=EXCLUDED.last_hit, updated=EXCLUDED.updated", vrows)
        for nid in rows:
            c.execute("UPDATE note SET created=? WHERE id=?", (now - rr.uniform(0.2, 150) * 86400, nid))
        by = {}
        for nid in rows:
            by.setdefault(theme_of[nid], []).append(nid)
        pairs = set()
        while len(pairs) < min(3 * n, n * (n - 1) // 4):
            a = rr.choice(rows)
            b_ = rr.choice(by[theme_of[a]]) if rr.random() < 0.85 and theme_of[a] >= 0 else rr.choice(rows)
            if a != b_:
                pairs.add(tuple(sorted((a, b_))))
        c.executemany("INSERT INTO mem_link (a, b, uid, gewicht, untergrenze, treffer, zuletzt, angelegt, herkunft) VALUES (?,?,?,?,0.05,0,?,?,'aehnlich')",
                      [(a, b_, uid, round(rr.uniform(0.12, 0.95), 3), now - rr.uniform(0, 30) * 86400, now) for a, b_ in sorted(pairs)])
    raw = apitok.PREFIX + secrets.token_urlsafe(32)
    with db.connect() as c, c:
        cur = c.execute("INSERT INTO api_token (uid, name, hash, prefix, scopes, roots, created, expires) VALUES (?,?,?,?,?,?,?,?)",
                        (uid, "g3-web", _tok_hash(raw), raw[:12], json.dumps(apitok.norm_scopes(["memory"])), None, now, now + 7200))
        tid = cur.lastrowid
    stt = {"db": mem, "core": core, "snaps": snaps, "token_id": tid, "n": n}
    with open(_state(uid), "w") as f:
        json.dump(stt, f)
    sample = dict(list(ids.items())[:40])
    print(json.dumps(dict(stt, ids=sample, uniq=uniq, token=raw)))


def hits(uid, nid):
    with db.connect() as c:
        r = c.execute("SELECT hits, last_hit FROM mem_vec WHERE uid=? AND note_id=?", (uid, int(nid))).fetchone()
    print(json.dumps({"hits": r[0] if r else None, "last": r[1] if r else None}))


def clean(uid, quiet=False):
    try:
        with open(_state(uid)) as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = None
    with db.connect() as c, c:
        c.execute("DELETE FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (uid,))
        c.execute("DELETE FROM mem_vec WHERE uid=?", (uid,))
        c.execute("DELETE FROM mem_link WHERE uid=?", (uid,))
        c.execute("DELETE FROM mem_trace WHERE uid=?", (uid,))
        if st:
            c.execute("DELETE FROM note WHERE uid=? AND (id = ANY(?) OR parent_id = ?)", (uid, [st["db"], st["core"]], st["db"]))
            c.execute("DELETE FROM api_token WHERE id=? AND uid=?", (st["token_id"], uid))
    auth.save_setting("ai_embed", dict(auth.DEFAULTS["ai_embed"]))
    if st:
        with contextlib.suppress(FileNotFoundError):
            os.remove(_state(uid))
    if not quiet:
        print("rig clean")


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else "setup"
    {"setup": setup, "clean": clean, "hits": hits}[a](*sys.argv[2:])
