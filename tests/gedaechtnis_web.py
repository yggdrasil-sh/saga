"""Automatischer Aufrufer fuer tests/browser_gedaechtnis.js (Bugs-DB 3309; vorher nur der Handlauf gedaechtnis_web.sh).
Gedaechtnis im Web (Einstellungen > Konto > Gedaechtnis, Admin > KI-Assistent > Embeddings): Server der Testumgebung
(HK_TEST_BASE/HK_TEST_ADMIN), Fake-Modell tests/fakeai.py auf einem freien Port, Rig tests/gedaechtnis_web_rig.py (Konten
gw-web/gw-adm, KI an), dann Chromium und - wenn vorhanden - Firefox. Aufruf wie jede Server-Reihe:
  tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_web.py     (Browser-Reihen: UMG_PYX=... davor)
Der Handlauf gedaechtnis_web.sh bleibt fuer eine eigene Instanz auf saga-test."""
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def frei():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def main():
    base, adm = os.environ["HK_TEST_BASE"], os.environ["HK_TEST_ADMIN"]
    fp, dead = frei(), frei()
    env = dict(os.environ, HK_FAKEAI_PORT=str(fp), DEAD_PORT=str(dead), SAGA_BASE=base, SAGA_ADMIN=adm,
               GW_PASS="gw-" + os.urandom(8).hex(), SAGA_USER="gw-web", FAKE_PORT=str(fp),
               PYTHONPATH=os.path.join(HERE, "pgshim") + os.pathsep + ROOT)
    env["SAGA_PASS"] = env["GW_PASS"]
    rig = [sys.executable, os.path.join(HERE, "gedaechtnis_web_rig.py")]
    fake = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeai.py"), str(fp)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    rc = 0
    try:
        subprocess.run(rig + ["setup"], env=env, cwd=ROOT, check=True)
        time.sleep(5.6)                                      # Einstellungen sind im Server 5 s zwischengespeichert

        def cookie():
            return subprocess.run(rig + ["admin-cookie"], env=env, cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
        env["SAGA_ADMIN_COOKIE"] = cookie()
        r = subprocess.run(["node", os.path.join(HERE, "browser_gedaechtnis.js")], env=env, cwd=ROOT, timeout=900)
        print("Chromium rc=%d" % r.returncode, flush=True)
        rc |= r.returncode != 0
        if env.get("GW_FIREFOX", "1") == "1":                # frischer Stand fuer Firefox (wie der Handlauf)
            subprocess.run(rig + ["setup"], env=env, cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
            time.sleep(5.6)
            env.update(SAGA_ADMIN_COOKIE=cookie(), BR="firefox", SHOTS="")
            r = subprocess.run(["node", os.path.join(HERE, "browser_gedaechtnis.js")], env=env, cwd=ROOT, timeout=900)
            print("Firefox rc=%d" % r.returncode, flush=True)
            rc |= r.returncode != 0
    finally:
        fake.terminate()
        subprocess.run(rig + ["clean"], env=env, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("ALLES GRUEN" if not rc else "FEHLER")
    sys.exit(1 if rc else 0)


main()
