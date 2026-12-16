"""Gedaechtnis als Raum (Bugs-DB 3771, docs/MEMORY.md 16): GET/PUT /api/memory/space, POST /api/memory/space/search und die
Seite /gedaechtnis. Prueft: 401 ohne Anmeldung; ohne Bindung bound=false; nur eigene Zeilen (zweites Konto mit eigener
Bindung sieht nichts vom ersten, Bindung auf fremde Datenbank -> nichts); sensible Zeilen nur mit sens=1 (Faeden nie);
Schnappschuesse mit Merker; Faeden nur zwischen gelieferten Knoten und nur mit Schattenmodus; Bewusstheit an konstruierten
Faellen (Formel hier unabhaengig nachgerechnet); Richtungen Einheitsvektoren, aehnliche Vektoren naeher als unaehnliche,
Wolken getrennt und benannt; Knoten ohne Vektor (Ersatzrichtung); Anordnung je Konto (ungueltig -> 400, Konto B
unberuehrt); Suche zaehlt nicht (kein Live-Ereignis, recall_used ignoriert); Menuepunkt nur mit Bindung; Leistung mit
1 000 erfundenen Erinnerungen (kalt/warm). Wegwerf-Konten g3-*, erfundene Testdaten, Fake-Embeddings (tests/fakeai.py).
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_3d.py"""
import base64, http.client, json, math, os, random, subprocess, sys, threading, time, urllib.parse

import db

db.wait_ready()
import auth  # noqa: E402
import numpy as np  # noqa: E402
from itsdangerous import TimestampSigner  # noqa: E402
from saga import api_struct, api_v1, apitok, memory  # noqa: E402
from saga.core import _tok_hash  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
B_ = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
FP = int(os.environ.get("MEM_FAKE_PORT", "8907"))
A, B = "g3-anna", "g3-bert"
res, INFO = [], []
PROPS = [{"name": "Inhalt", "type": "text"},
         {"name": "Schlagworte", "type": "multi_select", "options": ["Garten", "Reisen", "Kueche", "Alltag", "Geheimtipp", "Fahrrad"]},
         {"name": "Projekt", "type": "select", "options": ["Gartenbau", "Fernweh", "Backstube"]},
         {"name": "Art", "type": "select", "options": ["Fakt", "Episode", "Entscheidung", "Schnappschuss"]},
         {"name": "Wichtigkeit", "type": "number"}, {"name": "Valenz", "type": "number"}, {"name": "Sensibel", "type": "checkbox"},
         {"name": "Abrufe", "type": "number"}, {"name": "Letzter Abruf", "type": "date"}]
GROUPS = [("Garten", "Gartenbau", ["Tomaten", "Beet", "Kompost", "Gurken", "Hochbeet", "Basilikum", "Zucchini"]),
          ("Reisen", "Fernweh", ["Nachtzug", "Fähre", "Packliste", "Bahnhof", "Hostel", "Wanderkarte", "Fahrplan"]),
          ("Kueche", "Backstube", ["Sauerteig", "Brotlaib", "Ofen", "Teigruhe", "Hefe", "Gewürze", "Kruste"])]


def ok(n, c, info=""):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:700], flush=True)


def ck(u):
    return S.sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5, "sec_at": int(time.time())}).encode())).decode()


def req(m, p, cookie=None, body=None, bearer=None, raw=False, xsaga=True):
    c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=120)
    h = {"Host": HOST, "Content-Type": "application/json", "Accept": "application/json"}
    if cookie:
        h["Cookie"] = "saga=" + cookie
        if xsaga:
            h["X-Saga"] = "1"
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    c.request(m, p, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse(); d = r.read(); hd = dict(r.getheaders())
    c.close()
    if raw:
        return r.status, d.decode("utf-8", "replace"), hd
    try:
        d = json.loads(d)
    except ValueError:
        pass
    return r.status, d


def pg(sql, args=()):
    with db.connect() as c, c:
        return c.execute(sql, args).fetchall()


def tok_obj(uid):
    return apitok.Tok(10 ** 9 + 37710 + (uid == B), uid, "g3", "sga_g3", apitok.SCOPES, None, None)


def token(uid, scopes):
    import secrets
    raw = apitok.PREFIX + secrets.token_urlsafe(32)
    pg("INSERT INTO api_token (uid, name, hash, prefix, scopes, roots, created, expires) VALUES (?,?,?,?,?,?,?,?)",
       (uid, "g3-test", _tok_hash(raw), raw[:12], json.dumps(apitok.norm_scopes(scopes)), None, time.time(), time.time() + 3600))
    return raw


def set_embed(model="fake-embed"):
    auth.save_setting("ai_embed", {"enabled": True, "provider": "openai", "url": f"http://127.0.0.1:{FP}/v1", "model": model, "api_key": "",
                                   "keep_alive": "30m", "timeout": 15, "query_timeout_ms": 3000, "pinned": ["127.0.0.1"]})
    memory.forget()
    time.sleep(5.4)                       # Einstellungen sind im Server 5 s zwischengespeichert


def until(fn, sec=20.0, step=0.25):
    end = time.time() + sec
    v = fn()
    while not v and time.time() < end:
        time.sleep(step)
        v = fn()
    return v


class Stream:
    """Live-Kanal /api/events in einem Thread (wie tests/graph_gedaechtnis.py)."""

    def __init__(self, cookie):
        self.c = http.client.HTTPConnection(B_.hostname, B_.port, timeout=120)
        self.c.request("GET", "/api/events", headers={"Host": HOST, "Accept": "text/event-stream", "Cookie": "saga=" + cookie})
        self.r = self.c.getresponse()
        self.ev = []
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        cur = {}
        try:
            while True:
                line = self.r.readline()
                if not line:
                    break
                line = line.decode("utf-8").rstrip("\r\n")
                if line == "":
                    if "event" in cur:
                        self.ev.append((cur["event"], json.loads(cur.get("data") or "null")))
                    cur = {}
                elif not line.startswith(":"):
                    k, _, v = line.partition(":")
                    cur[k] = v[1:] if v.startswith(" ") else v
        except Exception:  # noqa: BLE001
            pass

    def all(self, typ):
        return [e[1] for e in self.ev if e[0] == typ]

    def close(self):
        try:
            self.c.sock.close()
        except Exception:  # noqa: BLE001
            pass


def cleanup():
    from saga.userdata import delete_user_data
    for u in (A, B):
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)


# --- unabhaengige Nachrechnung (docs/MEMORY.md 16.2) ---------------------------------------------------------------
def bew(now, created, last, hits, w):
    d = lambda x: max(0.0, now - x) / 86400  # noqa: E731
    rec = max(math.exp(-d(last) / 5) if last else 0.0, 0.55 * math.exp(-d(created) / 3))
    return 0.5 * rec + 0.32 * min(1.0, math.log(1 + hits) / math.log(30)) + 0.18 * (5.0 if w is None else w) / 10


def space(cookie, q=""):
    st, d = req("GET", "/api/memory/space" + q, cookie)
    return d if st == 200 else {"_status": st, "_d": d}


def nodes_of(d):
    F = {k: i for i, k in enumerate(d.get("felder") or [])}
    return {r[F["id"]]: {k: r[i] for k, i in F.items()} for r in d.get("nodes") or []}


def ang(u, v):
    return math.degrees(math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(u, v))))))


def remember(uid, **a):
    st, d = memory.remember(uid, a, tok_obj(uid))
    return d["id"]


def main():
    cleanup()
    prev_emb = auth.settings(fresh=True).get("ai_embed")
    fk = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeai.py"), str(FP)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    auth.create_user(A, "G3-Mem-Pass-12345", "Anna Raum")
    auth.create_user(B, "G3-Mem-Pass-12345", "Bert Raum")
    CA, CB = ck(A), ck(B)
    streams = []
    try:
        set_embed()
        # --- ohne Anmeldung / ohne Bindung ----------------------------------------------------------------------------
        ok("ohne Anmeldung: GET 401", req("GET", "/api/memory/space")[0] == 401)
        ok("ohne X-Saga: GET 401 (kein Cross-Site)", req("GET", "/api/memory/space", CA, xsaga=False)[0] == 401)
        ok("ohne Anmeldung: PUT 401, Suche 401", req("PUT", "/api/memory/space", body={"layout": "aehnlich"})[0] == 401
           and req("POST", "/api/memory/space/search", body={"text": "x"})[0] == 401)
        st, html, hd = req("GET", "/gedaechtnis", raw=True)
        ok("Seite ohne Anmeldung: 303 zur Anmeldung mit Ruecksprung", st == 303 and hd.get("location", hd.get("Location", "")) == "/login?next=/gedaechtnis", (st, hd))
        d = space(CA)
        ok("ohne Bindung: 200 bound=false, leere Listen, Anordnung projekt", d.get("bound") is False and d.get("nodes") == [] and d.get("links") == []
           and d.get("layout") == "projekt" and d.get("core") is None, d)
        st, html, _ = req("GET", "/dashboard", CA, raw=True)
        ok("Menuepunkt fehlt ohne Bindung (Heute)", st == 200 and 'href="/gedaechtnis"' not in html, st)
        st, html, _ = req("GET", "/gedaechtnis", CA, raw=True)
        ok("Seite mit Anmeldung, ohne Bindung: 200 mit Zeichenflaeche (Hinweis kommt aus mem3d.js)", st == 200 and 'id="m3-cv"' in html
           and "mem3d.js" in html, st)
        st, r = req("POST", "/api/memory/space/search", CA, {"text": "Tomaten"})
        ok("Suche ohne Bindung: 409 not_bound", st == 409 and r.get("error") == "not_bound", (st, r))

        # --- Anna: Gedaechtnis anlegen und binden --------------------------------------------------------------------
        tk = tok_obj(A)
        mem = api_struct.database_create(tk, {"title": "Erinnerungen (Raum-Test)", "properties": PROPS})[1]["id"]
        core = api_v1.page_create(tk, {"title": "Ich-Kern (Raum-Test)", "markdown": "Ich bin ein erfundener Testkern. Ich sammle Gartenwissen und Reiseplaene."})[1]["id"]
        st, r = req("PUT", "/api/account/memory", CA, {"db": mem, "core": core})
        ok("Anna bindet Gedaechtnis und Ich-Kern", st == 200, (st, r))
        ids, grp = {}, {}
        for g, proj, words in GROUPS:
            for i in range(14):
                w = words[i % len(words)]
                t = f"{w} {g} {i:02d}"
                ids[t] = remember(A, titel=t, inhalt=f"{w} und {words[(i + 3) % len(words)]} im {g}-Alltag, Notiz {i}", projekt=proj,
                                  art=["Fakt", "Episode", "Entscheidung"][i % 3], schlagworte=[g, "Alltag"], wichtigkeit=(i % 10), valenz=round((i % 5 - 2) / 2.5, 2))
                grp[ids[t]] = g
        sens_id = remember(A, titel="Fahrradschloss Zahlenfolge", inhalt="Erfundene sensible Testnotiz zum Fahrradschloss", schlagworte=["Geheimtipp", "Fahrrad"],
                           projekt="Fernweh", art="Fakt", sensibel=True)
        snap_id = memory.nap(A, {"stimmung": "ruhig", "gedanke": "Raum-Test Schnappschuss."}, tk)[1]["id"]
        plain = remember(A, titel="Ohne Projekt Notiz", inhalt="Eine Notiz ohne Projekt und ohne Art")
        novec = remember(A, titel="Ohne Vektor Notiz", inhalt="Diese Zeile bekommt absichtlich keinen Vektor", projekt="Gartenbau", art="Fakt")
        plum = remember(A, titel="Pflaumenmus im Kupferkessel", inhalt="Pflaumenmus im Kupferkessel einkochen, eine Zimtstange dazu",
                        projekt="Backstube", art="Entscheidung", schlagworte=["Kueche"])
        allids = set(ids.values()) | {sens_id, snap_id, plain, novec, plum}
        ok("erfundene Erinnerungen angelegt", len(allids) == 47, len(allids))
        memory.sync(A)                    # der Schnappschuss wird sonst nur im Hintergrund eingebettet
        emb = until(lambda: (memory.status(A).get("embedded") or 0) >= len(allids), 60)
        ok("alle Zeilen eingebettet (Fake-Embeddings)", emb, (memory.status(A), pg(
            "SELECT n.id, n.title, v.model FROM note n LEFT JOIN mem_vec v ON v.note_id=n.id WHERE n.uid=? AND n.parent_id=? "
            "AND (v.model IS NULL OR v.model <> 'fake-embed')", (A, mem)), sens_id, snap_id))
        st, html, _ = req("GET", "/dashboard", CA, raw=True)
        ok("Menuepunkt mit Bindung (Heute)", st == 200 and 'href="/gedaechtnis"' in html, st)
        st, html, _ = req("GET", "/notes", CA, raw=True)
        ok("Menuepunkt mit Bindung (Seiten)", st == 200 and 'id="pg-mem-btn"' in html, st)

        # --- Suche: nur hervorheben, zaehlt nicht ---------------------------------------------------------------------
        s1 = Stream(CA); streams.append(s1)
        time.sleep(1.0)
        st, r = req("POST", "/api/memory/space/search", CA, {"text": "Fahrradschloss Zahlenfolge sensibel"})
        hits = [x[0] for x in r.get("treffer") or []] if st == 200 else None
        ok("Suche: 200, sensible Zeile ohne Schalter nicht dabei", st == 200 and sens_id not in (hits or []), (st, r))
        st, r = req("POST", "/api/memory/space/search", CA, {"text": "Fahrradschloss Zahlenfolge sensibel", "sens": True})
        ok("Suche mit sens: sensible Zeile dabei", st == 200 and sens_id in [x[0] for x in r.get("treffer") or []], (st, r))
        Q = "Pflaumenmus einkochen im Kupferkessel mit Zimtstange"
        h0 = pg("SELECT hits, last_hit, ein_ew FROM mem_vec WHERE note_id=?", (plum,))
        st, r = req("POST", "/api/memory/space/search", CA, {"text": Q})
        hits = [x[0] for x in r.get("treffer") or []] if st == 200 else []
        ok("Suche findet die passende Erinnerung ([id, score])", st == 200 and hits[:1] == [plum] and 0 < r["treffer"][0][1] <= 1.5, (st, r))
        time.sleep(1.5)
        ok("Suche: kein Live-Ereignis memory.recalled", s1.all("memory.recalled") == [], s1.all("memory.recalled"))
        ta = token(A, ["memory"])
        st, r = req("POST", "/api/v1/memory/recall_used", body={"ids": hits[:2]}, bearer=ta)
        ok("Suche merkt keine Treffer: recall_used zaehlt nichts", st == 200 and r.get("gezaehlt") == 0, (st, r))
        ok("Suche zaehlt nicht: Abrufe, letzter Abruf und Zaehler der Zeile unveraendert",
           pg("SELECT hits, last_hit, ein_ew FROM mem_vec WHERE note_id=?", (plum,)) == h0, h0)
        ok("Suche: Liste statt Objekt 400 (kein Serverfehler)", req("POST", "/api/memory/space/search", CA, ["x"])[0] == 400)
        ok("Suche: leerer Text 400", req("POST", "/api/memory/space/search", CA, {"text": "  "})[0] == 400)
        # echter recall: Ereignis kommt (die Ansicht pulst damit)
        st, r = req("POST", "/api/v1/memory/recall", body={"text": Q}, bearer=ta)
        ok("echter recall: memory.recalled mit der Erinnerung kommt (davon pulst die Ansicht)", st == 200
           and until(lambda: any(plum in (e.get("ids") or []) for e in s1.all("memory.recalled")), 6), (st, s1.all("memory.recalled")))

        # konstruierte Faelle fuer die Bewusstheit (Zeiten und Zaehler direkt gesetzt, live aus mem_vec)
        now = time.time()
        c1, c2, c3 = ids["Tomaten Garten 00"], ids["Beet Garten 01"], ids["Kompost Garten 02"]
        pg("UPDATE note SET created=? WHERE id=?", (now - 10 * 86400, c1))
        pg("UPDATE mem_vec SET hits=0, last_hit=NULL WHERE note_id=?", (c1,))
        pg("UPDATE note SET created=? WHERE id=?", (now - 100 * 86400, c2))
        pg("UPDATE mem_vec SET hits=29, last_hit=? WHERE note_id=?", (now - 86400, c2))
        pg("UPDATE note SET created=? WHERE id=?", (now - 3600, c3))
        pg("UPDATE mem_vec SET hits=3, last_hit=? WHERE note_id=?", (now - 6 * 3600, c3))
        # kein Vektor fuer das aktuelle Modell (veraltet): Ersatzrichtung
        pg("UPDATE mem_vec SET model='alt-modell' WHERE note_id=?", (novec,))
        # Aehnlichkeit: gesetzte Testvektoren (drei Richtungen mit Rauschen), Text-Hash bleibt -> kein Neu-Einbetten
        # Themen-Richtung plus Fake-Embedding des Textes (die Suche unten findet so weiter ueber die Woerter)
        sys.path.insert(0, HERE)
        import fakeai
        with db.connect() as c:
            st_ = memory._db_state(c, A, mem)
            txt = {r[0]: r[1] for r in memory._live_rows(c, A, mem, memory.columns(st_[0], memory.binding(A, c)["map"])[0])}
        rng = np.random.default_rng(3771)
        base = {g: rng.standard_normal(256) for g, _p, _w in GROUPS}
        for nid, g in grp.items():
            v = base[g] / np.linalg.norm(base[g]) + 0.3 * np.array(fakeai.fake_embed(txt[nid], "fake-embed"))
            v = (v / np.linalg.norm(v)).astype("<f4")
            pg("UPDATE mem_vec SET vec=?, dim=256, updated=? WHERE note_id=?", (v.tobytes(), time.time(), nid))
        d = space(CA)
        nd = nodes_of(d)
        ok("Anna: bound, eigene Datenbank, Felder-Liste", d.get("bound") is True and d.get("db") == mem and "richtung" in (d.get("felder") or []), d.get("felder"))
        ok("nur Zeilen der eigenen Datenbank, sensible ohne Schalter nicht dabei", set(nd) == allids - {sens_id}, sorted(set(nd) ^ (allids - {sens_id}))[:10])
        ok("sens false, sens_n 1 (Zahl, ohne Inhalt)", d.get("sens") is False and d.get("sens_n") == 1, (d.get("sens"), d.get("sens_n")))
        ok("Schlagwort der sensiblen Zeile taucht ohne Schalter nirgends auf", "Geheimtipp" not in d.get("schlagworte", [])
           and "Geheimtipp" not in json.dumps(d.get("wolken")) and "Fahrradschloss" not in json.dumps(d), d.get("schlagworte"))
        ok("Schnappschuss mit Merker 1", nd[snap_id]["merker"] & 1 and not nd[c1]["merker"] & 1, nd[snap_id]["merker"])
        ok("Ich-Kern: Titel und kurzer Text der gebundenen Seite", (d.get("core") or {}).get("id") == core and d["core"]["titel"] == "Ich-Kern (Raum-Test)"
           and "erfundener Testkern" in d["core"]["text"], d.get("core"))
        ok("Arten und Projekte aus den Optionen (Reihenfolge der Spalte)", d.get("arten") == ["Fakt", "Episode", "Entscheidung", "Schnappschuss"]
           and d.get("projekte") == ["Gartenbau", "Fernweh", "Backstube"], (d.get("arten"), d.get("projekte")))
        n1 = nd[c1]
        ok("Knoten-Felder: Titel, Kurzfassung, Art-/Projekt-Index, Schlagworte, Wichtigkeit, Valenz",
           n1["titel"] == "Tomaten Garten 00" and n1["kurz"].startswith("Tomaten und") and n1["art"] == 0 and n1["projekt"] == 0
           and [d["schlagworte"][i] for i in n1["schlagworte"]] == ["Garten", "Alltag"] and n1["wichtigkeit"] == 0 and n1["valenz"] == -0.8, n1)
        ok("ohne Projekt/Art: Index -1", nd[plain]["projekt"] == -1 and nd[plain]["art"] == -1, nd[plain])
        tnow = d["now"]
        exp = {c1: bew(tnow, now - 10 * 86400, None, 0, 0), c2: bew(tnow, now - 100 * 86400, now - 86400, 29, 1),
               c3: bew(tnow, now - 3600, now - 6 * 3600, 3, 2)}
        got = {k: nd[k]["bewusstheit"] for k in exp}
        ok("Bewusstheit an drei konstruierten Faellen (Frische/Neuheit, Haeufigkeit, Wichtigkeit)",
           all(abs(got[k] - exp[k]) < 2e-3 for k in exp), (got, exp))
        ok("Bewusstheit-Werte plausibel (lange nicht abgerufen < neu < oft und frisch)", got[c1] < got[c3] < got[c2] and 0 <= got[c1] and got[c2] <= 1, got)
        ok("Abrufe und letzter Abruf live aus mem_vec", nd[c2]["abrufe"] == 29 and abs(nd[c2]["letzter_abruf"] - (now - 86400)) < 2
           and nd[c1]["abrufe"] == 0 and nd[c1]["letzter_abruf"] is None, (nd[c2], nd[c1]))
        dirs = {k: v["richtung"] for k, v in nd.items()}
        ok("alle Richtungen sind Einheitsvektoren", all(abs(math.sqrt(sum(x * x for x in v)) - 1) < 2e-3 for v in dirs.values()),
           [v for v in dirs.values() if abs(math.sqrt(sum(x * x for x in v)) - 1) >= 2e-3][:3])
        ok("Knoten ohne Vektor: Merker 4, Wolke -1, feste Ersatzrichtung", nd[novec]["merker"] & 4 and nd[novec]["wolke"] == -1
           and nodes_of(space(CA))[novec]["richtung"] == nd[novec]["richtung"], nd[novec])
        nov = sorted(k for k, v in nd.items() if v["merker"] & 4)
        INFO.append(f"ohne Vektor: {nov} (novec={novec}, snap={snap_id})")
        ok("ohne_vektor zaehlt genau die Zeilen mit Merker 4, darunter die veraltete", d.get("ohne_vektor") == len(nov) and novec in nov
           and d.get("quelle") == "embeddings", (d.get("ohne_vektor"), nov, d.get("quelle")))
        same, diff = [], []
        gl = list(grp)
        for i, a in enumerate(gl):
            for b in gl[i + 1:]:
                (same if grp[a] == grp[b] else diff).append(ang(dirs[a], dirs[b]))
        ms_, md_ = sum(same) / len(same), sum(diff) / len(diff)
        INFO.append(f"Aehnlichkeit: mittlerer Winkel gleiche Gruppe {ms_:.1f} Grad, verschiedene {md_:.1f} Grad")
        ok("aehnliche Vektoren liegen naeher (Winkel gleiche Gruppe deutlich kleiner als verschiedene)", ms_ * 2 < md_ and max(same) < min(diff) + 25, (ms_, md_))
        W = d.get("wolken") or []
        cl = {}
        for nid, g in grp.items():
            cl.setdefault(g, []).append(nd[nid]["wolke"])
        pure = all(max(v.count(x) for x in set(v)) == len(v) for v in cl.values()) and len({v[0] for v in cl.values()}) == 3
        ok("drei Wolken, je Gruppe genau eine eigene Wolke", len(W) == 3 and pure, (len(W), {g: sorted(set(v)) for g, v in cl.items()}))
        names = {W[v[0]]["name"] for v in cl.values()} if pure else set()
        ok("Wolken benannt nach dem kennzeichnenden Schlagwort (nicht nach dem gemeinsamen)", names == {"Garten", "Reisen", "Kueche"}, [w["name"] for w in W])
        angs = [ang(W[i]["richtung"], W[j]["richtung"]) for i in range(len(W)) for j in range(i + 1, len(W))]
        ok("Wolken liegen sichtbar auseinander (Mitten >= 60 Grad)", angs and min(angs) >= 60, angs)
        spread = [ang(dirs[nid], W[nd[nid]["wolke"]]["richtung"]) for nid in grp]
        ok("Erinnerungen liegen nah an ihrer Wolke (<= 40 Grad)", max(spread) <= 40, max(spread))
        INFO.append(f"Wolken: {[w['name'] for w in W]}, Mitten-Abstaende {[round(a) for a in angs]} Grad, Streuung max {max(spread):.0f} Grad")

        # --- Faeden ------------------------------------------------------------------------------------------------
        ok("Schattenmodus aus: keine Faeden", d.get("shadow") is False and d.get("links") == [] and d.get("links_total") == 0, d.get("shadow"))
        st, r = req("PUT", "/api/account/memory", CA, {"shadow": True})
        until(lambda: not req("GET", "/api/account/memory", CA)[1]["shadow"]["running"], 30)
        pg("DELETE FROM mem_link WHERE uid=?", (A,))
        a1, a2, a3 = ids["Tomaten Garten 00"], ids["Beet Garten 01"], ids["Nachtzug Reisen 00"]
        tnow = time.time()
        for x, y, g, zul, pin in ((a1, a2, 0.6, tnow - 60 * 86400, False), (a1, a3, 0.9, tnow, True), (a2, sens_id, 0.8, tnow, False),
                                  (a1, 9 * 10 ** 15, 0.5, tnow, False)):
            a_, b_ = sorted((x, y))
            pg("INSERT INTO mem_link (a, b, uid, gewicht, untergrenze, treffer, zuletzt, angelegt, herkunft, gepinnt) VALUES (?,?,?,?,0.05,0,?,?,'hand',?::boolean)",
               (a_, b_, A, g, zul, tnow, "true" if pin else "false"))
        d = space(CA)
        L = {tuple(x[:2]): x[2] for x in d.get("links") or []}
        ok("Schattenmodus an: Faeden nur zwischen gelieferten Knoten, w_eff wie im Graphen", d.get("shadow") is True
           and set(L) == {tuple(sorted((a1, a2))), tuple(sorted((a1, a3)))} and L[tuple(sorted((a1, a2)))] == 0.325
           and L[tuple(sorted((a1, a3)))] == 0.9 and d.get("links_total") == 2, d.get("links"))
        d2 = space(CA, "?sens=1")
        nd2 = nodes_of(d2)
        ok("sens=1: sensible Zeile mit Merker 2", sens_id in nd2 and nd2[sens_id]["merker"] & 2 and d2.get("sens") is True, nd2.get(sens_id))
        ok("sens=1: nie Faeden zur sensiblen Zeile", all(sens_id not in x[:2] for x in d2.get("links") or []), d2.get("links"))
        ok("Wolken-Namen und Richtungen gleich mit und ohne sens (keine Spur der sensiblen Zeile)",
           [w["name"] for w in d2["wolken"]] == [w["name"] for w in d["wolken"]] and {k: v["richtung"] for k, v in nd2.items() if k != sens_id} == {k: v["richtung"] for k, v in nodes_of(d).items()},
           ([w["name"] for w in d2["wolken"]], [w["name"] for w in d["wolken"]]))
        ok("sens=1 wird nicht gemerkt", space(CA).get("sens") is False)
        ok("Zwischenspeicher: zweiter Abruf ohne Neuberechnung", (space(CA).get("ms") or {}).get("zwischenspeicher") is True)
        # Pruefer 3771: nur sensible/Schnappschuesse mit Vektor -> Wolke ohne Namen (sonst kaeme der Titel einer sensiblen Zeile
        # aus einem sens=1-Abruf ueber den Zwischenspeicher - gleicher Schluessel - auch in die Antwort ohne Schalter)
        from saga import memory_space as msp
        _o, wl = msp.project(np.array([11, 12, 13], dtype=np.int64), np.random.default_rng(1).standard_normal((3, 16)), np.zeros(3, dtype=bool),
                             {}, {11: "Erfundener sensibler Titel", 12: "Erfundener Schnappschuss", 13: "Noch ein sensibler Titel"})
        ok("ohne zaehlende Zeilen (nur sensible/Schnappschuesse): eine Wolke ohne Namen", [w["name"] for w in wl] == [""], wl)

        # --- Anordnung je Konto --------------------------------------------------------------------------------------
        st, r = req("PUT", "/api/memory/space", CA, {"layout": "aehnlich"})
        ok("Anordnung speichern: 200", st == 200 and r == {"layout": "aehnlich"}, (st, r))
        ok("Anordnung gemerkt (GET) und als user_kv memory.space", space(CA).get("layout") == "aehnlich"
           and pg("SELECT v FROM user_kv WHERE uid=? AND k='memory.space'", (A,)) == [("aehnlich",)])
        for bad in ({"layout": "quer"}, {"layout": None}, {"layout": ["aehnlich"]}, {}, None, ["aehnlich"], "aehnlich"):
            st, r = req("PUT", "/api/memory/space", CA, bad)
            ok(f"ungueltige Anordnung {bad!r}: 400", st == 400 and r.get("error") == "bad_request", (st, r))
        ok("nach ungueltigen Werten bleibt aehnlich", space(CA).get("layout") == "aehnlich")

        # --- Konto B: eigenes Gedaechtnis, sieht nichts von Anna -----------------------------------------------------
        st, html, _ = req("GET", "/dashboard", CB, raw=True)
        ok("Bert ohne Bindung: kein Menuepunkt", 'href="/gedaechtnis"' not in html)
        tb = tok_obj(B)
        bmem = api_struct.database_create(tb, {"title": "Notizen (Raum-Test B)", "properties": PROPS})[1]["id"]
        req("PUT", "/api/account/memory", CB, {"db": bmem})
        bid = remember(B, titel="Fahrradkette", inhalt="Fahrradkette alle 500 Kilometer oelen", schlagworte=["Fahrrad"], projekt="Fernweh")
        db_ = space(CB)
        bn = nodes_of(db_)
        ok("Bert: nur seine Zeile, nichts von Anna", set(bn) == {bid} and not set(bn) & allids and db_.get("db") == bmem, sorted(bn))
        ok("Bert: kein Ich-Kern, keine Faeden, Anordnung unberuehrt (projekt)", db_.get("core") is None and db_.get("links") == []
           and db_.get("layout") == "projekt", (db_.get("core"), db_.get("layout")))
        ok("Bert: Annas Titel/Schlagworte nirgends in der Antwort", "Tomaten" not in json.dumps(db_) and "Garten" not in json.dumps(db_.get("wolken")), db_.get("wolken"))
        pg("UPDATE user_kv SET v=? WHERE uid=? AND k='memory.db'", (str(mem), B))
        dx = space(CB)
        ok("Bert: Bindung auf Annas Datenbank (von Hand in user_kv) -> bound false, keine Zeilen", dx.get("bound") is False and dx.get("nodes") == [], (dx.get("bound"), len(dx.get("nodes") or [])))
        st, html, _ = req("GET", "/dashboard", CB, raw=True)
        ok("Bert: Bindung auf fremde Datenbank -> kein Menuepunkt", 'href="/gedaechtnis"' not in html)
        pg("UPDATE user_kv SET v=? WHERE uid=? AND k='memory.db'", (str(bmem), B))

        # --- Trigramm-Rueckfall (ohne Embeddings): alle ohne Vektor, keine Wolken ----------------------------------------
        auth.save_setting("ai_embed", dict(auth.DEFAULTS["ai_embed"]))
        time.sleep(5.4)
        dt = space(CA)
        ok("ohne Embeddings: quelle trigramm, alle mit Ersatzrichtung, keine Wolken", dt.get("quelle") == "trigramm" and dt.get("wolken") == []
           and dt.get("ohne_vektor") == len(dt.get("nodes") or []) and all(x[-1] == -1 for x in dt["nodes"]), (dt.get("quelle"), dt.get("ohne_vektor")))
        ok("Ersatzrichtung fest (gleich bei jedem Abruf)", {r[0]: r[-2] for r in dt["nodes"]} == {r[0]: r[-2] for r in space(CA)["nodes"]})

        # --- Leistung: 1 000 erfundene Erinnerungen (1024 Dim.) und 3 000 Faeden ----------------------------------------
        set_embed("fake-embed-1024")
        now = time.time()
        with db.connect() as c, c:
            c.executemany("INSERT INTO note (uid, title, body, parent_id, created, updated) VALUES (?,?,?,?,?,?)",
                          [(A, f"Erfundene Erinnerung {i:04d}", "", mem, now - 86400 * (i % 90), now) for i in range(1000)])
            nids = [r[0] for r in c.execute("SELECT id FROM note WHERE uid=? AND parent_id=? AND title LIKE 'Erfundene Erinnerung %' ORDER BY id", (A, mem)).fetchall()]
            centers = rng.standard_normal((8, 1024))
            rows = []
            for i, nid in enumerate(nids):
                v = centers[i % 8] / np.linalg.norm(centers[i % 8]) + 0.03 * rng.standard_normal(1024)
                v = (v / np.linalg.norm(v)).astype("<f4")
                rows.append((nid, A, v.tobytes(), i % 25, now - (i % 72) * 3600, now))
            c.executemany("INSERT INTO mem_vec (note_id, uid, model, dim, vec, text_hash, hits, last_hit, updated) VALUES (?,?,'fake-embed-1024',1024,?,'x',?,?,?)", rows)
            rr = random.Random(3771)
            pairs = set()
            while len(pairs) < 3000:
                pairs.add(tuple(sorted(rr.sample(nids, 2))))
            c.executemany("INSERT INTO mem_link (a, b, uid, gewicht, untergrenze, treffer, zuletzt, angelegt, herkunft) VALUES (?,?,?,?,0.05,0,?,?,'aehnlich')",
                          [(a, b, A, round(0.2 + 0.4 * rr.random(), 3), now, now) for a, b in sorted(pairs)])
        t1 = time.perf_counter(); st, dk = req("GET", "/api/memory/space", CA); cold = (time.perf_counter() - t1) * 1000
        t1 = time.perf_counter(); st2, dw = req("GET", "/api/memory/space", CA); warm = (time.perf_counter() - t1) * 1000
        size = len(json.dumps(dk))
        INFO.append(f"Leistung 1 046 Knoten / {len(dk.get('links') or [])} Faeden: kalt {cold:.0f} ms (Server {dk.get('ms')}), warm {warm:.0f} ms "
                    f"(Server {dw.get('ms')}), Antwort {size / 1024:.0f} KB ungepackt")
        ok("Leistung: 1 000 Erinnerungen mehr geliefert, Wolken 8, 3 000 Faeden mehr", st == 200 and len(dk["nodes"]) == 1046 and len(dk["wolken"]) == 8
           and len(dk["links"]) == 3002, (st, len(dk.get("nodes") or []), len(dk.get("wolken") or []), len(dk.get("links") or [])))
        ok("Leistung: kalt <= 3 s, warm <= 1,5 s und aus dem Zwischenspeicher", cold <= 3000 and warm <= 1500 and dw["ms"]["zwischenspeicher"] is True,
           (cold, warm, dw.get("ms")))
        # Seite
        st, html, hd = req("GET", "/gedaechtnis", CA, raw=True)
        ok("Seite /gedaechtnis: 200, CSP ohne fremde Skripte, Menuepunkt aktiv", st == 200 and "script-src 'self'" in hd.get("content-security-policy", hd.get("Content-Security-Policy", ""))
           and 'id="sh-mem-btn"' in html and 'aria-current="page"' in html, st)
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        ok("Ablauf ohne Ausnahme", False, repr(ex))
    finally:
        for s_ in streams:
            s_.close()
        fk.terminate()
        cleanup()
        if prev_emb is not None:
            auth.save_setting("ai_embed", prev_emb)
    for s in INFO:
        print("INFO", s, flush=True)
    print()
    print("GEDAECHTNIS-3D %d/%d - %s" % (sum(res), len(res), "ALLES GRUEN" if res and all(res) else "FEHLER"))
    sys.exit(0 if res and all(res) else 1)


main()
