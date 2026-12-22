"""tools/testumgebung/konten.py schreibt nur in die DB des Laufs (Bugs-DB 2480): passt DBN nicht zur verbundenen Datenbank oder
fehlt es (Handlauf mit fremder DATABASE_URL), endet das Skript mit Fehler und aendert nichts.
  tools/testumgebung/umgebung.sh lauf server <slot> testumgebung_konten.py"""
import os
import subprocess
import sys

import auth
from db import connect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUS = os.path.join(os.environ["STATE_DIR"], "konten-probe.env")
DBN = os.environ.get("DBN")
MARKE = "127.0.0.1:1"
res = []


def ok(name, cond, extra=""):
    res.append(bool(cond))
    print(("OK   " if cond else "FAIL ") + name + ("" if cond else f" {extra!r}"), flush=True)


def trigger():
    with connect() as c:
        return c.execute("SELECT count(*) FROM pg_trigger WHERE tgname='umg_first_steps'").fetchone()[0]


def konten(dbn):
    env = {k: v for k, v in os.environ.items() if k != "DBN"}
    env.update(PYTHONPATH=ROOT, UMG_FIRST_STEPS="nein", **({} if dbn is None else {"DBN": dbn}))
    if os.path.exists(AUS):
        os.remove(AUS)
    return subprocess.run([sys.executable, os.path.join(ROOT, "tools/testumgebung/konten.py"), AUS], cwd=ROOT, env=env,
                          capture_output=True, text=True, timeout=120)


with connect() as c:
    ist = c.execute("SELECT current_database()").fetchone()[0]
if not DBN or ist != DBN:
    sys.exit("nur in der Testumgebung (umgebung.sh lauf)")

for name, dbn in (("DBN einer anderen DB", DBN + "_anders"), ("ohne DBN", None)):
    with connect() as c, c:
        c.pg.execute("DROP TRIGGER IF EXISTS umg_first_steps ON users")
    auth.save_setting("allowed_hosts", MARKE)
    r = konten(dbn)
    ok(f"{name}: Abbruch mit Fehler und Klartext", r.returncode != 0 and "nichts geaendert" in r.stderr, (r.returncode, r.stderr[-300:]))
    ok(f"{name}: kein Trigger, Einstellung und Ausgabedatei unberuehrt",
       trigger() == 0 and auth.settings(fresh=True)["allowed_hosts"] == MARKE and not os.path.exists(AUS),
       (trigger(), auth.settings(fresh=True)["allowed_hosts"], os.path.exists(AUS)))
r = konten(DBN)
ok("DB des Laufs: Trigger, Einstellung und Ausgabedatei da",
   r.returncode == 0 and trigger() == 1 and auth.settings(fresh=True)["allowed_hosts"] != MARKE and os.path.exists(AUS),
   (r.returncode, r.stderr[-300:]))
print(f"{sum(res)}/{len(res)}" + (" - ALLES GRUEN" if all(res) else " - FEHLER"))
sys.exit(0 if all(res) else 1)
