"""Tageszeile "Kurz gesagt" (4252): endet der Zugriff auf eine fremde Aufgabenquelle, bekommt die betroffene Person
GENAU EINMAL ai.today.changed - egal auf welchem Weg (Freigabe entfernt, Gruppe verlassen/geloescht, verschoben,
Papierkorb, Archiv, Vorlage, Konto des Eigentuemers geloescht). Eigentuemer und Unbeteiligte bekommen nichts, das
Ereignis traegt nur v, spaetere Aenderungen verraten nichts, und kommt der Zugriff zurueck, steht die Zeile wieder da.

Braucht einen Server samt Admin-Bereich (HK_TEST_BASE, HK_TEST_ADMIN, SESSION_SECRET). Konten tz-*.
Aufruf (saga-test): PYTHONPATH=tests/pgshim:. python tests/tageszeile_zugriff.py
--setup / --teardown: Konten fuer tests/browser_tageszeile_zugriff.js anlegen bzw. entfernen."""
import base64
import hashlib
import html
import http.client
import importlib.util
import json
import os
import re
import secrets
import stat
import sys
import threading
import time
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("kollegin_ideen", os.path.join(HERE, "kollegin_ideen.py"))
K = importlib.util.module_from_spec(spec)
spec.loader.exec_module(K)                      # nur die Helfer: ok, req, Stream
ok, req, Stream = K.ok, K.req, K.Stream

import auth                                     # noqa: E402
import db                                       # noqa: E402
from db import connect                          # noqa: E402

PW = "tz-Passwort-4252!"
A, BEN, CORA, DORA, ADM, EMIL = "tz-anna", "tz-ben", "tz-cora", "tz-dora", "tz-adm", "tz-emil"
AI_GROUP = "tz-ki"
HEUTE = datetime.now(ZoneInfo("Europe/Berlin")).date().isoformat()
SAVE = os.path.join(os.environ.get("STATE_DIR") or "/tmp", "tz-ai-save.json")


def q(sql, args=()):
    with connect() as c, c:
        cur = c.execute(sql, args)
        try:
            return cur.fetchall()
        except Exception:  # noqa: BLE001
            return []


def cleanup():
    from saga.userdata import delete_user_data
    for u in [r[0] for r in q("SELECT username FROM users WHERE username LIKE 'tz-%'")]:
        delete_user_data(u)
    with connect() as c, c:
        for t_ in ("user_kv", "task", "task_source", "app_token", "note"):
            c.execute(f"DELETE FROM {t_} WHERE uid LIKE 'tz-%'")
        c.execute("DELETE FROM users WHERE username LIKE 'tz-%'")
        c.execute("DELETE FROM groups WHERE name LIKE 'tz-%'")


def setup():
    db.wait_ready()
    cleanup()
    prev = auth.settings(fresh=True).get("ai") or {}
    if not os.path.exists(SAVE):                # auch fuer --teardown (eigener Aufruf des Browser-Tests); kann einen
        with os.fdopen(os.open(SAVE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:     # API-Schluessel enthalten
            json.dump(prev, f)
    for u in (A, BEN, CORA, DORA):
        auth.create_user(u, PW, u.replace("tz-", "").title())
    auth.create_user(ADM, PW, "Tz Admin", is_admin=True)
    auth.set_user_groups(auth.get_user(A)["id"], [AI_GROUP])
    auth.set_user_groups(auth.get_user(CORA)["id"], [AI_GROUP])
    ai = dict(prev or {})
    ai.update(enabled=True, provider="openai", url="http://127.0.0.1:9/v1", model="fake", pinned=["127.0.0.1"],
              groups=[AI_GROUP], quota=5, timeout=5, endpoint_note="")
    auth.save_setting("ai", ai)
    time.sleep(5.6)                             # Einstellungen im Server 5 s zwischengespeichert
    return prev


def teardown():
    cleanup()
    if os.path.exists(SAVE):
        with open(SAVE) as f:
            auth.save_setting("ai", json.load(f))
        os.remove(SAVE)                          # erst nach dem Zurueckschreiben - sonst ist die alte Konfiguration weg


# --- Admin-Bereich ------------------------------------------------------------------------------------------------
class Admin:
    def __init__(self):
        from itsdangerous import TimestampSigner
        self.url = urllib.parse.urlparse(os.environ["HK_TEST_ADMIN"])
        signer = TimestampSigner(hashlib.sha256(("hk-admin|" + os.environ["SESSION_SECRET"]).encode()).hexdigest())
        self.csrf = "tz-csrf-" + secrets.token_hex(6)
        data = {"aid": ADM, "ep": time.time() + 5, "csrf": self.csrf}
        self.cookie = "hk_admin=" + signer.sign(base64.b64encode(json.dumps(data).encode())).decode()

    def call(self, path, form=None):
        c = http.client.HTTPConnection(self.url.hostname, self.url.port, timeout=60)
        h, body = {"Cookie": self.cookie, "Accept-Language": "de"}, None
        if form is not None:
            body = urllib.parse.urlencode(list(form) + [("csrf", self.csrf)])
            h["Content-Type"] = "application/x-www-form-urlencoded"
        c.request("POST" if form is not None else "GET", path, body=body, headers=h)
        r = c.getresponse()
        data = r.read().decode("utf-8", "replace")
        if r.getheader("set-cookie"):
            self.cookie = r.getheader("set-cookie").split(";")[0]
        loc = r.getheader("location")
        c.close()
        return self.call(loc.split("#")[0]) if r.status == 303 and loc else (r.status, data)

    def groups(self, u, names, disabled=False):
        uid = auth.get_user(u)["id"]
        form = [("action", "save"), ("name", u.replace("tz-", "").title()), ("email", "")] + [("groups", g) for g in names]
        return self.call(f"/users/{uid}", form + ([("disabled", "1")] if disabled else []))[0]

    def drop_group(self, name):
        gid = q("SELECT id FROM groups WHERE name=?", (name,))[0][0]
        return self.call("/groups", [("action", "delete"), ("id", str(gid))])[0]

    def delete_user(self, u):
        return self.call(f"/users/{auth.get_user(u)['id']}", [("action", "delete"), ("confirm", u)])[0]

    def ki_gruppen(self, names):
        """Admin -> KI-Assistent wie ein Browser absenden, nur "Nur fuer diese Gruppen" geaendert."""
        return self.formular("/settings/ai", 'name="quota"', "groups", ", ".join(names))

    def sharing(self, on):
        """Einstellungen wie ein Browser absenden, nur der Schalter "Teilen" geaendert."""
        return self.formular("/settings", 'name="share_enabled"', "share_enabled", "1" if on else None)

    def formular(self, path, marker, name, value):
        page = self.call(path)[1]
        fm = next(m.group(0) for m in re.finditer(r'<form[^>]*method="post"[^>]*>.*?</form>', page, re.S)
                  if marker in m.group(0))
        fields = []
        for m in re.finditer(r'<input([^>]*)>', fm):
            a = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
            if not a.get("name") or a["name"] in ("csrf", name) or a.get("type") == "password":
                continue
            if a.get("type") in ("checkbox", "radio"):
                if "checked" in m.group(1):
                    fields.append((a["name"], a.get("value", "1")))
            else:
                fields.append((a["name"], html.unescape(a.get("value", ""))))
        for m in re.finditer(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', fm, re.S):
            sel = re.search(r'<option value="([^"]*)"[^>]*selected', m.group(2))
            if sel:
                fields.append((m.group(1), html.unescape(sel.group(1))))
        for m in re.finditer(r'<textarea[^>]*name="([^"]+)"[^>]*>(.*?)</textarea>', fm, re.S):
            fields.append((m.group(1), html.unescape(m.group(2))))
        fields = [f for f in fields if f[0] != name]
        return self.call(path, fields + ([(name, value)] if value is not None else []))[0]


# --- Ablaeufe -----------------------------------------------------------------------------------------------------
def note(u, title, parent=None, **extra):
    st, d, _ = req("POST", "/api/notes", u, dict({"title": title, "parent_id": parent}, **extra))
    assert st == 200, ("anlegen", title, st, d)
    return d["id"]


def database(u, title, parent=None):
    nid = note(u, title, parent, kind="database")
    st, d, _ = req("PATCH", f"/api/notes/{nid}", u, {"schema": {
        "props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}, {"id": "d", "name": "Datum", "type": "date"}],
        "views": [{"id": "a", "name": "A", "type": "table"}], "tasks": {"done": "ok", "due": "d"}}})
    assert st == 200, ("Schema", st, d)
    return nid


def row(u, db_id, title):
    note(u, title, db_id, props={"d": HEUTE})


def share(nid, typ="user", target=A, role="view", owner=BEN):
    from saga.core import local_ref
    st, d, _ = req("PUT", f"/api/notes/{nid}/shares", owner,
                   {"type": typ, "target": local_ref(target) if typ == "user" else target, "role": role})
    assert st == 200, ("teilen", st, d)


def unshare(nid, typ="user", target=A, owner=BEN):
    from saga.core import local_ref
    st, d, _ = req("DELETE", f"/api/notes/{nid}/shares", owner,
                   {"type": typ, "target": local_ref(target) if typ == "user" else target})
    assert st == 200, ("entfernen", st, d)


def line(u=A):
    return json.dumps(req("GET", "/api/ai/today?tz=Europe/Berlin", u)[1], ensure_ascii=False)


def subscribe(db_id, u=A):
    st, d, _ = req("PUT", f"/api/notes/{db_id}/tasksource", u, {"scope": "all"})
    assert st == 200, ("Quelle", st, d)


class Szene:
    """Eine Aufgabenquelle von owner mit einer Zeile, die Anna abonniert hat und in ihrer Tageszeile sieht."""

    def __init__(self, streams, name, share_on="db", typ="user", target=A, owner=BEN, parent=None, role="view"):
        self.name, self.owner, self.streams = name, owner, streams
        self.title = "Zeile " + name
        q("DELETE FROM task_source WHERE uid=?", (A,))       # die Zeile nennt so nur diese Quelle
        self.folder = note(owner, "Ordner " + name, parent)
        self.db = database(owner, "Liste " + name, self.folder)
        self.shared = self.db if share_on == "db" else self.folder
        share(self.shared, typ, target, role, owner)
        subscribe(self.db)
        row(owner, self.db, self.title)
        self.sees = self.sichtbar()

    def sichtbar(self):
        """Steht diese Quelle in Annas Tageszeile? (Alle ihre Zeilen tragen den Namen der Szene.)"""
        return f" {self.name}“" in line()

    def run(self, fn, wait=2.0):
        """fn ausfuehren -> (Ereignisse bei Anna, bei allen anderen mitlesenden Konten)."""
        time.sleep(1.0)
        marks = {u: len(s.ev) for u, s in self.streams.items()}
        fn()
        time.sleep(wait)
        got = {u: [d for t_, d in s.ev[marks[u]:] if t_ == "ai.today.changed"] for u, s in self.streams.items()}
        return got.pop(A), [d for v in got.values() for d in v]

    def verloren(self, was, fn, wait=2.0):
        assert self.sees, ("Zeile war vorher nicht sichtbar", self.name, line())
        mine, others = self.run(fn, wait)
        ok(f"{was}: genau einmal ai.today.changed", len(mine) == 1, mine)
        ok(f"{was}: Ereignis traegt nur v, Eigentuemer und Unbeteiligte bekommen nichts",
           all(set(d or {}) == {"v"} for d in mine) and not others, (mine, others))
        ok(f"{was}: Zeile danach nicht mehr in der Tageszeile", not self.sichtbar(), line())

    def schweigt(self, was):
        mine, _ = self.run(lambda: row(self.owner, self.db, "Spaeter " + self.name), 1.5)
        ok(f"{was}: spaetere Aenderung des Eigentuemers -> kein Ereignis", not mine, mine)


def server():
    prev = setup()
    mode = stat.S_IMODE(os.stat(SAVE).st_mode)
    ok("Gesicherte KI-Konfiguration nur fuer den Eigentuemer lesbar (0600)", mode == 0o600, oct(mode))
    streams, adm = {}, Admin()
    try:
        for u in (A, BEN, CORA):
            streams[u] = Stream(u)
        # Unbeteiligte: Cora hat eine eigene geteilte Quelle desselben Eigentuemers, die von allem unberuehrt bleibt
        cdb = database(BEN, "Liste Cora")
        share(cdb, target=CORA)
        subscribe(cdb, CORA)
        row(BEN, cdb, "Zeile Cora")
        ok("Unbeteiligte sieht ihre Zeile", "Zeile Cora" in line(CORA))

        def szene(name, **kw):
            return Szene(streams, name, **kw)

        # --- Freigabe selbst --------------------------------------------------------------------------------------
        s = szene("direkt")
        s.verloren("Freigabe entfernt", lambda: unshare(s.shared))
        s.schweigt("Freigabe entfernt")
        share(s.shared)
        ok("Zugriff zurueck: die Zeile steht wieder in der Tageszeile", s.sichtbar(), line())
        s.verloren("Erneut entfernt", lambda: unshare(s.shared))

        s = szene("doppelt", share_on="folder")
        share(s.db)
        mine, _ = s.run(lambda: unshare(s.folder))
        ok("Eine von zwei Freigaben entfernt: kein Ereignis, Zeile bleibt", not mine and s.sichtbar(), mine)
        s.verloren("Die zweite auch", lambda: unshare(s.db))

        s = szene("rolle", role="edit")
        mine, _ = s.run(lambda: share(s.shared, role="view"))
        ok("Rolle herabgestuft: kein Ereignis, Zeile bleibt (Lesen reicht)", not mine and s.sichtbar(), mine)

        # --- Gruppen (ueber den Admin-Bereich, wie im Betrieb) ----------------------------------------------------
        def gruppe(name):
            q("INSERT INTO groups (name, description, created) VALUES (?, '', 0)", (name,))
            for u in (A, BEN):
                q("INSERT INTO user_group (user_id, group_id) SELECT u.id, g.id FROM users u, groups g "
                  "WHERE u.username=? AND g.name=?", (u, name))

        gruppe("tz-austritt")
        s = szene("austritt", typ="group", target="tz-austritt")
        s.verloren("Austritt aus der Gruppe", lambda: adm.groups(A, [AI_GROUP]))
        s.schweigt("Austritt aus der Gruppe")
        adm.groups(A, [AI_GROUP, "tz-austritt"])
        ok("Wieder in der Gruppe: die Zeile ist wieder da", s.sichtbar(), line())
        s.verloren("Erneuter Austritt", lambda: adm.groups(A, [AI_GROUP]))

        gruppe("tz-weg")
        s = szene("gruppeweg", typ="group", target="tz-weg")
        s.verloren("Gruppe geloescht", lambda: adm.drop_group("tz-weg"))
        s.schweigt("Gruppe geloescht")

        # --- Baum: verschieben, Papierkorb, Archiv, Vorlage -------------------------------------------------------
        def move(nid, parent, owner=BEN):
            st, d, _ = req("POST", f"/api/notes/{nid}/move", owner, {"parent_id": parent, "index": 0})
            assert st == 200, ("verschieben", st, d)

        s = szene("verschoben", share_on="folder")
        s.verloren("Datenbank aus dem geteilten Ordner verschoben", lambda: move(s.db, None))
        s.schweigt("Verschoben")
        move(s.db, s.folder)
        ok("Zurueckverschoben: die Zeile ist wieder da", s.sichtbar(), line())

        s = szene("elternfeld", share_on="folder")
        s.verloren("Verschoben ueber PATCH parent_id",
                   lambda: req("PATCH", f"/api/notes/{s.db}", BEN, {"parent_id": None}))

        aussen = note(BEN, "Geteilter Bereich")
        share(aussen)
        s = Szene(streams, "zwischen", share_on="folder", parent=aussen)
        unshare(s.folder)
        s.sees = s.sichtbar()
        mine, _ = s.run(lambda: move(s.db, aussen))
        ok("Innerhalb des geteilten Bereichs verschoben: kein Ereignis, Zeile bleibt", not mine and s.sichtbar(), mine)
        s.verloren("Uebergeordnete Seite verschoben", lambda: move(s.db, None))

        s = szene("papierkorb")
        s.verloren("Datenbank im Papierkorb", lambda: req("DELETE", f"/api/notes/{s.db}", BEN))
        mine, _ = s.run(lambda: req("DELETE", f"/api/trash/{s.db}", BEN))
        ok("Danach endgueltig geloescht: kein zweites Ereignis", not mine, mine)

        s = szene("ordnerweg", share_on="folder")
        s.verloren("Geteilter Ordner im Papierkorb", lambda: req("DELETE", f"/api/notes/{s.folder}", BEN))
        req("POST", f"/api/trash/{s.folder}/restore", BEN)
        ok("Aus dem Papierkorb geholt: die Zeile ist wieder da", s.sichtbar(), line())

        s = szene("archiv")
        s.verloren("Datenbank archiviert", lambda: req("POST", f"/api/notes/{s.db}/archive", BEN, {"archived": True}))

        s = szene("vorlage")
        s.verloren("Datenbank als Vorlage markiert", lambda: req("PATCH", f"/api/notes/{s.db}", BEN, {"template": True}))

        # --- Konten -----------------------------------------------------------------------------------------------
        s = szene("gesperrt")
        mine, _ = s.run(lambda: adm.groups(BEN, ["tz-austritt"], disabled=True))
        ok("Konto des Eigentuemers gesperrt: die Freigabe gilt weiter - kein Ereignis", not mine and s.sichtbar(), mine)
        adm.groups(BEN, ["tz-austritt"])

        s = szene("kontoweg", owner=DORA)
        s.verloren("Konto des Eigentuemers geloescht", lambda: adm.delete_user(DORA), 3.0)

        # --- Teilen serverweit aus --------------------------------------------------------------------------------
        s = szene("teilenaus")
        try:
            time.sleep(1.0)                      # Ereignisse vom Anlegen erst durchlassen
            marks = {u: len(st_.ev) for u, st_ in streams.items()}
            ok("Admin: Teilen abschalten", adm.sharing(False) == 200 and not auth.settings(fresh=True)["share_enabled"])
            time.sleep(2.0)
            got = {u: len([1 for t_, _ in st_.ev[marks[u]:] if t_ == "ai.today.changed"]) for u, st_ in streams.items()}
            ok("Teilen abgeschaltet: jede betroffene Person genau einmal (Anna, Cora), der Eigentuemer nicht",
               got == {A: 1, BEN: 0, CORA: 1}, got)
            ok("Teilen abgeschaltet: Zeile weg", not s.sichtbar())
        finally:
            adm.sharing(True)
        ok("Teilen wieder an: die Zeile ist wieder da", s.sichtbar() and "Zeile Cora" in line(CORA), line())

        # --- im Prozess: Widget-Push, Neuladen in einem Tab, Neustart ----------------------------------------------
        from saga import ai_today, widget_push
        time.sleep(5.6)                          # dieser Prozess: Einstellungen (Teilen wieder an) 5 s zwischengespeichert
        s = szene("prozess")
        mine_db = database(A, "Eigene Liste")
        subscribe(mine_db)
        row(A, mine_db, "Eigene Zeile")
        ai_today._SEEN.clear()
        ai_today.seed()
        ok("Nach Neustart: sichtbare fremde Quellen gemerkt, eigene nicht",
           s.db in ai_today._SEEN.get(A, {}) and mine_db not in ai_today._SEEN.get(A, {}) and BEN not in ai_today._SEEN,
           ai_today._SEEN)
        q("DELETE FROM note_share WHERE note_id=?", (s.db,))            # ohne Signal
        ai_today.compute(A, "Europe/Berlin")
        ok("Neuladen (ein Tab) nach dem Entzug vergisst die Quelle nicht", s.db in ai_today._SEEN.get(A, {}))
        calls, orig = [], widget_push.mark
        widget_push.mark = lambda c, uid, ids=(), today=False, every=False: calls.append((uid, today))
        try:
            first, second = ai_today.recheck(owners={BEN}), ai_today.recheck(owners={BEN})
        finally:
            widget_push.mark = orig
        ok("Widget-Push genau einmal fuer Anna, zweite Pruefung still",
           first.count(A) == 1 and A not in second and calls.count((A, True)) == 1 and CORA not in first, (first, second, calls))

        # --- dieselbe Gruppe gibt Zugriff UND die Faehigkeit "ai" --------------------------------------------------
        q("INSERT INTO user_group (user_id, group_id) SELECT u.id, g.id FROM users u, groups g WHERE u.username=? AND g.name=?",
          (BEN, AI_GROUP))
        s = szene("beides", typ="group", target=AI_GROUP)
        mine, _ = s.run(lambda: adm.groups(A, []))
        ok("Austritt nimmt Zugriff und KI zugleich: genau einmal ai.today.changed, ohne Inhalt", mine == [{"v": ""}], mine)
        d = req("GET", "/api/ai/today", A)[1]
        ok("... und das Neuladen liefert nichts mehr (enabled false)", d == {"enabled": False}, d)
        adm.groups(A, [AI_GROUP])

        # --- 4307: Zugriff kommt zurueck; nur "ai" endet -------------------------------------------------------------
        s = szene("zurueck")
        s.run(lambda: unshare(s.shared))
        mine, _ = s.run(lambda: share(s.shared))
        ok("Zugriff kommt zurueck: genau einmal ai.today.changed", mine == [{"v": ""}], mine)
        ok("... und die Zeile steht wieder da", s.sichtbar(), line())
        mine, _ = s.run(lambda: unshare(s.shared))
        ok("Erneuter Entzug danach: wieder genau einmal", len(mine) == 1, mine)
        share(s.shared)
        time.sleep(1.5)
        # das Abo raeumt inzwischen die Aufgabenliste auf: der gemerkte Verlust verfaellt, ein neues Abo meldet nichts nach
        s = szene("abo-weg")
        s.run(lambda: unshare(s.shared))
        q("DELETE FROM task_source WHERE uid=? AND db_id=?", (A, s.db))         # wie die Aufgabenliste: ohne Meldung
        mine, _ = s.run(lambda: share(s.shared))
        ok("Verlorene Quelle ohne Abo: Rueckkehr meldet nichts", not mine, mine)
        subscribe(s.db)
        andere = note(BEN, "Ohne Quelle")
        mine, _ = s.run(lambda: share(andere))
        ok("Neu abonniert: das naechste Signal meldet nichts nach", not mine, mine)

        # eine Gruppe, die NUR die KI gibt (an AI_GROUP selbst haengt seit "beides" noch eine Freigabe - das verdeckte es)
        nur = "tz-nurki"
        adm.ki_gruppen([AI_GROUP, nur])
        adm.groups(A, [nur])
        time.sleep(1.5)
        ok("Die KI-Gruppe ist Ziel KEINER Seitenfreigabe",
           not q("SELECT 1 FROM note_share WHERE target_type='group' AND target=?", (nur,)))
        for was, weg, her in (("Aus der reinen KI-Gruppe", lambda: adm.groups(A, []), lambda: adm.groups(A, [nur])),
                              ("Reine KI-Gruppe geloescht", lambda: adm.drop_group(nur), lambda: adm.groups(A, [AI_GROUP])),
                              ("Admin nimmt der Gruppe die KI", lambda: adm.ki_gruppen(["tz-niemand"]),
                               lambda: adm.ki_gruppen([AI_GROUP]))):
            assert s.sichtbar(), line()
            mine, _ = s.run(weg)
            d = req("GET", "/api/ai/today", A)[1]
            ok(f"{was}: genau einmal ai.today.changed", mine == [{"v": ""}], mine)
            ok(f"{was}: Neuladen liefert enabled false", d == {"enabled": False}, d)
            her()
            time.sleep(1.5)
        adm.ki_gruppen([AI_GROUP])

        # --- Quelle nur ueber das Widget gelesen (sources=1, nie die Tageszeile) --------------------------------------
        auth.create_user(EMIL, PW, "Emil")
        streams[EMIL] = Stream(EMIL)
        wdb = database(BEN, "Liste widget")
        row(BEN, wdb, "Zeile widget")
        share(wdb, target=EMIL)
        subscribe(wdb, EMIL)

        from saga.core import _tok_hash
        tok = "hk_" + secrets.token_urlsafe(24)                # das Widget meldet sich mit App-Schluessel an
        q("INSERT INTO app_token (uid, name, hash, prefix, created) VALUES (?, 'tz', ?, 'hk_', ?)", (EMIL, _tok_hash(tok), time.time()))

        def widget_liest():
            d = req("GET", "/api/app/today?sources=1", hdr={"Authorization": "Bearer " + tok})[1]
            return "Zeile widget" in json.dumps(d, ensure_ascii=False)

        def emil(fn):
            time.sleep(1.0)
            mark = len(streams[EMIL].ev)
            fn()
            time.sleep(2.0)
            return [d for t_, d in streams[EMIL].ev[mark:] if t_ == "ai.today.changed"]

        ok("Widget sieht die Quelle", widget_liest())
        ev = emil(lambda: unshare(wdb, target=EMIL))
        ok("Nur vom Widget gelesen, dann Entzug: genau eine Meldung (Widget-Push)", len(ev) == 1, ev)
        share(wdb, target=EMIL)
        ok("Zugriff zurueck, Widget liest wieder", widget_liest())
        ev = emil(lambda: unshare(wdb, target=EMIL))
        ok("Erneuter Entzug nach Zugriff zurueck: wieder genau eine", len(ev) == 1, ev)

        # --- abbestellt: danach geht ein Entzug die Person nichts mehr an ---------------------------------------------
        for weg, ab in (("DELETE", lambda s: req("DELETE", f"/api/notes/{s.db}/tasksource", A)),
                        ("PUT subscribe false", lambda s: req("PUT", f"/api/notes/{s.db}/tasksource", A, {"subscribe": False}))):
            s = szene("abbestellt-" + weg.split()[0])
            st = []
            mine, _ = s.run(lambda: st.append(ab(s)[0]))
            ok(f"Abbestellt ({weg}): einmal Bescheid (das andere Geraet zeigt die Zeile noch)",
               st == [200] and mine == [{"v": ""}], (st, mine))
            mine, _ = s.run(lambda: unshare(s.shared))
            ok(f"Abbestellt ({weg}), dann Entzug: kein Ereignis", not mine, mine)

        s = szene("entzogen-abbestellt")
        s.run(lambda: unshare(s.shared))
        st = []
        mine, _ = s.run(lambda: st.append(req("DELETE", f"/api/notes/{s.db}/tasksource", A)[0]))
        ok("Schon entzogene Quelle abbestellen: kein zweites Ereignis", st == [200] and not mine, (st, mine))

        # --- Abbestellen (im Prozess): Widget-Push, laufendes Lesen --------------------------------------------------
        from saga import tasksrc
        s = szene("wettlauf")
        ai_today._SEEN.clear()
        stand = tasksrc.WATCH[0]()                      # ein collect() beginnt ...
        marks, orig = [], widget_push.mark
        widget_push.mark = lambda c, uid, ids=(), today=False, every=False: marks.append((uid, today))
        try:
            tasksrc.WATCH[2](A, s.db)                   # ... waehrenddessen wird abbestellt ...
        finally:
            widget_push.mark = orig
        tasksrc.WATCH[1](A, {s.db: BEN}, stand)         # ... und danach traegt es seinen Fund ein
        ok("Abbestellen: ein Widget-Push", marks == [(A, True)], marks)
        ok("Laufendes Lesen traegt die abbestellte Quelle nicht wieder ein", s.db not in ai_today._SEEN.get(A, {}), ai_today._SEEN)
        tasksrc.WATCH[1](A, {s.db: BEN}, tasksrc.WATCH[0]())
        ok("Spaeteres Lesen (neu abonniert) merkt sie wieder", s.db in ai_today._SEEN.get(A, {}), ai_today._SEEN)

        # --- viele Abonnenten speichern: nacheinander, die eigene Aenderung sofort (4303, im Prozess) --------------
        viele = [f"tz-q{i:02d}" for i in range(12)]
        lk, laeuft, hoechst, kam = threading.Lock(), [0], [0], []

        def langsam(uid):
            with lk:
                laeuft[0] += 1
                hoechst[0] = max(hoechst[0], laeuft[0])
            time.sleep(0.2)
            with lk:
                laeuft[0] -= 1
                kam.append((uid, time.time()))

        senden, abos = ai_today._send, tasksrc.subscribers
        ai_today._send = langsam
        tasksrc.subscribers = lambda c, db_id, event=None: viele + [A]
        try:
            t0 = time.time()
            for n in range(3):
                with connect() as c, c:
                    ai_today._on_note_saved(c, note_id=s.db, row=1, updated=float(n), by=A)
            time.sleep(5.0)
        finally:
            ai_today._send, tasksrc.subscribers = senden, abos
        wer = [u for u, _ in kam]
        ok("Viele Abonnenten: nacheinander (hoechstens Warteschlange + eigene Aenderung gleichzeitig)", hoechst[0] <= 2, hoechst)
        ok("Schnelle Speicherfolge zusammengefasst: jede Person genau einmal", sorted(wer) == sorted(viele + [A]), wer)
        eigen = next((t_ - t0 for u, t_ in kam if u == A), 99)
        ok("Eigene Aenderung wartet nicht auf die Schlange", eigen < 1.2, eigen)

        # --- eine haengende Rechnung nach dem Speichern haelt die Zugriffspruefung nicht auf (im Prozess) ------------
        s = szene("haengt")
        ai_today._SEEN.clear()
        ai_today.compute(A, "Europe/Berlin")
        q("DELETE FROM note_share WHERE note_id=?", (s.db,))            # ohne Signal
        frei, haengt, gemeldet = threading.Event(), [], []
        senden, abos, melden = ai_today._send, tasksrc.subscribers, ai_today._tell
        ai_today._send = lambda uid: (haengt.append(uid), frei.wait(6))
        ai_today._tell = lambda uid: gemeldet.append((uid, time.time()))
        tasksrc.subscribers = lambda c, db_id, event=None: ["tz-q00"]
        try:
            with connect() as c, c:
                ai_today._on_note_saved(c, note_id=s.db, row=1, updated=9.0)
            time.sleep(1.0)
            t0 = time.time()
            ai_today._later(uids={A})
            while not gemeldet and time.time() - t0 < 8:
                time.sleep(0.05)
            dauer = gemeldet[0][1] - t0 if gemeldet else 99
            ok("Haengende Rechnung: die Zugriffspruefung meldet trotzdem sofort", haengt == ["tz-q00"] and dauer < 1.5,
               (haengt, dauer))
        finally:
            frei.set()
            time.sleep(1.0)
            ai_today._send, tasksrc.subscribers, ai_today._tell = senden, abos, melden
            ai_today._SEEN.clear()

        # --- Datenbank weg waehrend der Pruefung (im Prozess) --------------------------------------------------------
        s = szene("stoerung")
        ai_today._SEEN.clear()
        ai_today.seed()
        q("DELETE FROM note_share WHERE note_id=?", (s.db,))            # ohne Signal
        echt, orig, pausen = tasksrc._db_row, widget_push.mark, getattr(ai_today, "RETRY_PAUSES", None)
        n, kaputt, marks = [0], [1], []

        def wackelig(c, acc, db_id):
            if db_id == s.db:
                n[0] += 1
                if n[0] <= kaputt[0]:
                    raise RuntimeError("Datenbank kurz weg (Test)")
            return echt(c, acc, db_id)

        tasksrc._db_row, ai_today.RETRY_PAUSES = wackelig, (0.2, 0.2, 0.2)
        widget_push.mark = lambda c, uid, ids=(), today=False, every=False: marks.append(uid)
        try:
            ai_today.recheck(uids={A})
            time.sleep(1.5)
            ok("Pruefung scheitert einmal: nach der Pause nachgeholt, genau ein Widget-Push",
               marks == [A] and s.db not in ai_today._SEEN.get(A, {}), (n, marks))
            ai_today._SEEN.setdefault(A, {})[s.db] = 0
            n[0], kaputt[0] = 0, 10 ** 6
            ai_today.recheck(uids={A})
            time.sleep(3.0)
            ok("Pruefung scheitert dauernd: drei Wiederholungen, dann Ruhe (kein Kreisen)", n[0] == 4, n)
            ai_today._SEEN.setdefault(A, {})[s.db] = 0
            n[0], ai_today.RETRY_PAUSES = 0, (0.6, 0.6, 0.6)
            for _ in range(3):                          # ueberlappende Signale, waehrend die Datenbank weg ist
                ai_today.recheck(uids={A})
            warten = [t_ for t_ in threading.enumerate() if isinstance(t_, threading.Timer)
                      and t_.function.__module__ == ai_today.__name__ and t_.is_alive()]
            ok("Ueberlappende Signale: nur ein ausstehender Zeitgeber", len(warten) == 1, len(warten))
            time.sleep(5.0)
            ok("... und die drei Wiederholungen bleiben erhalten (3 Signale + 3)", n[0] == 6, n)
        finally:
            tasksrc._db_row, widget_push.mark, ai_today.RETRY_PAUSES = echt, orig, pausen
            ai_today._SEEN.clear()

        ok("Unbeteiligte sieht ihre Zeile weiter", "Zeile Cora" in line(CORA))
    finally:
        for st_ in streams.values():
            st_.close()
        schreiben = auth.save_setting

        def kaputt(*a_, **k_):
            raise RuntimeError("Zurueckschreiben scheitert (Test)")

        auth.save_setting = kaputt
        try:
            teardown()
        except RuntimeError:
            pass
        finally:
            auth.save_setting = schreiben
        ok("Zurueckschreiben scheitert: die Sicherung bleibt liegen", os.path.exists(SAVE))
        teardown()
        ai = auth.settings(fresh=True).get("ai") or {}
        # nie die Werte ausgeben (API-Schluessel) - nur die Namen abweichender Felder
        ok("Aufraeumen stellt die urspruengliche KI-Konfiguration wieder her", ai == prev,
           sorted(k for k in set(ai) | set(prev) if ai.get(k) != prev.get(k)))
        ok("Gesicherte KI-Konfiguration danach geloescht", not os.path.exists(SAVE))


if __name__ == "__main__":
    if sys.argv[1:] == ["--setup"]:
        setup()
        from saga.core import local_ref
        print(json.dumps({"an": A, "ben": BEN, "ziel": local_ref(A), "pw": PW, "heute": HEUTE}))
    elif sys.argv[1:] == ["--gruppe"]:          # Ben darf an die KI-Gruppe teilen (beide Mitglieder)
        q("INSERT INTO user_group (user_id, group_id) SELECT u.id, g.id FROM users u, groups g WHERE u.username=? AND g.name=?",
          (BEN, AI_GROUP))
        print(json.dumps({"gruppe": AI_GROUP}))
    elif sys.argv[1:] == ["--austritt"]:        # Anna verliert die Gruppe: Zugriff und KI zugleich
        print(json.dumps({"status": Admin().groups(A, [])}))
    elif sys.argv[1:] == ["--teardown"]:
        teardown()
        print("{}")
    else:
        server()
        print(f"\n{sum(K.res)}/{len(K.res)} " + ("ALLES GRUEN" if all(K.res) else "FEHLER"))
        sys.exit(0 if all(K.res) else 1)
