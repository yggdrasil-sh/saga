"""Einrichtung fuer tests/browser_regal.js (3683: "Heute" als Regal).

  --setup <wetter-port>   Konten rg-anna (Dienste ueber Gruppe rg-fam, zwei Favoriten, ein gestoerter Dienst, Lesezeichen,
                          Aufgaben: ueberfaellig, heute, spaeter) und rg-leer (nichts: leere Zustaende); Wetter-Schalter an mit
                          der Open-Meteo-Attrappe der Reihe auf 127.0.0.1:<wetter-port> (freigegeben) -> JSON auf stdout.
  --teardown              Konten, Dienste und Einstellungen zurueck.

Wegwerf-Konten rg-*. Erfundene, neutrale Daten. Aufruf (saga-test): PYTHONPATH=tests/pgshim:. python tests/regal_setup.py --setup 19035"""
import json
import os
import sys
import time
from datetime import date, timedelta

import auth
import db
from db import connect

PW = "rg-Passwort-3683!"
ANNA, LEER = "rg-anna", "rg-leer"
GROUP = "rg-fam"
SAVE = os.path.join(os.environ.get("STATE_DIR") or "/tmp", "rg-save.json")
BASE = os.environ.get("SAGA_BASE", "http://127.0.0.1:8099").rstrip("/")


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        users = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rg-%'").fetchall()]
    for u in users:
        try:
            delete_user_data(u)
        except Exception:  # noqa: BLE001 - Aufraeumen best effort
            pass
    with connect() as c, c:
        for t_ in ("user_kv", "note", "task", "bookmark", "fav", "immich_key"):
            c.execute(f"DELETE FROM {t_} WHERE uid LIKE 'rg-%'")
        c.execute("DELETE FROM users WHERE username LIKE 'rg-%'")
        c.execute("DELETE FROM service WHERE slug LIKE 'rg-%'")
        c.execute("DELETE FROM groups WHERE name LIKE 'rg-%' OR name LIKE '%rg-fotos' OR name LIKE '%rg-archiv' "
                  "OR name LIKE '%rg-router' OR name LIKE '%rg-drucker'")


def task(uid, text, due):
    with connect() as c, c:
        return c.execute("INSERT INTO task (uid, text, due, prio, done, created) VALUES (?, ?, ?, 2, 0, ?) RETURNING id",
                         (uid, text, due, time.time())).fetchone()[0]


def setup(port):
    db.wait_ready()
    db.init_schema()
    cleanup()
    st = auth.settings(fresh=True)
    if not os.path.exists(SAVE):
        with open(SAVE, "w") as f:
            json.dump({"weather": st.get("weather") or {}, "allowed_hosts": st.get("allowed_hosts") or ""}, f)
    for u, n in ((ANNA, "Anna Ahorn"), (LEER, "Lea Leer")):
        auth.create_user(u, PW, n)
    auth.set_user_groups(auth.get_user(ANNA)["id"], [GROUP])
    prefix = (st.get("group_prefix") or "").strip().lower()
    now = time.time()
    # Dienste: Fotos (erreichbar: Saga selbst), Archiv (gestoert: Port 9 nimmt nichts an), Router (erreichbar), Drucker (ohne Pruefung)
    svc = [("rg-fotos", "Fotos", BASE + "/static/icon.svg", "Medien", 1), ("rg-archiv", "Archiv", "http://127.0.0.1:9/", "Medien", 1),
           ("rg-router", "Router", BASE + "/healthz", "Haus", 1), ("rg-drucker", "Drucker", "https://drucker.example.org/", "Haus", 0)]
    with connect() as c, c:
        for i, (slug, name, url, cat, chk) in enumerate(svc):
            c.execute("INSERT INTO service (slug, name, url, icon, category, extra_groups, everyone, check_status, sort, created) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?)", (slug, name, url, "", cat, json.dumps([GROUP]), 0, chk, i, now))
        for i, (name, url, cat) in enumerate((("Elternportal", "https://schule.example.org/", "Familie"),
                                              ("Wetterkarte", "https://karte.example.org/", "Freizeit"))):
            c.execute("INSERT INTO bookmark (uid, name, url, icon, category, sort, created) VALUES (?,?,?,?,?,?,?)",
                      (ANNA, name, url, "", cat, i, now))
        for i, slug in enumerate(("rg-fotos", "rg-archiv")):            # Favoriten in dieser Reihenfolge
            c.execute("INSERT INTO fav VALUES (?,?,?)", (ANNA, prefix + slug, now + i))
    today = date.today()
    ids = {"over": task(ANNA, "Blumen giessen", (today - timedelta(days=2)).isoformat()),
           "due": task(ANNA, "Paket abholen", today.isoformat()),
           "later": task(ANNA, "Fenster putzen", (today + timedelta(days=5)).isoformat())}
    hosts = (st.get("allowed_hosts") or "").strip()
    auth.save_setting("allowed_hosts", (hosts + ", " if hosts else "") + f"127.0.0.1:{port}")
    auth.save_setting("weather", {"enabled": True, "base_url": f"http://127.0.0.1:{port}/v1/forecast", "geo_url": "", "api_key": ""})
    auth.settings(fresh=True)
    print(json.dumps({"anna": ANNA, "leer": LEER, "pw": PW, "ids": ids, "prefix": prefix}))


def teardown():
    cleanup()
    if os.path.exists(SAVE):
        with open(SAVE) as f:
            prev = json.load(f)
        auth.save_setting("allowed_hosts", prev["allowed_hosts"])
        with connect() as c, c:
            c.execute("DELETE FROM setting WHERE k='weather'")
        if prev["weather"]:
            auth.save_setting("weather", prev["weather"])
        os.remove(SAVE)
    print("{}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--setup"] and len(a) == 2:
        setup(int(a[1]))
    elif a[:1] == ["--teardown"]:
        teardown()
    else:
        print(__doc__)
        sys.exit(2)
