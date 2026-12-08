"""Downgrade-Schutz im Autoupdate (Bugs-DB 3287): tools/saga-autoupdate.sh mit einer docker-Attrappe im PATH.
Kein Docker, kein Server, laeuft mit sh auf dem Mac und auf Linux. Faelle: neuerer Commit wechselt; aelterer bleibt (+Log);
laufendes Image mit Label, neues ohne (alter CI-Lauf) bleibt; beide ohne Label wechselt; laufend ohne, neu mit wechselt;
gleicher Zaehler anderes Image wechselt; der Schutz gilt fuer alle Tags gleich (auch 2.5, 2.5.0, testing-<commit>);
SAGA_ERLAUBE_ZURUECK=1 wechselt; kein laufender Container wechselt; gleiches Image tut nichts; Pull scheitert -> Ende 0;
Platzhalter nicht ersetzt -> Fehler; Verweigerung nur einmal je Image-ID geloggt (Statusdatei .saga-autoupdate-blockiert,
weg nach Update oder wenn kein Unterschied mehr besteht)."""
import os, shutil, subprocess, sys, tempfile

# Ohne AUTOUPDATE_SHELL startet sich die Datei je vorhandener Shell (sh, dash, busybox sh) neu und fasst das Ergebnis zusammen.
if "AUTOUPDATE_SHELL" not in os.environ:
    shells = [["sh"]] + [[x] for x in ("dash", "ash") if shutil.which(x)] + ([["busybox", "sh"]] if shutil.which("busybox") else [])
    bad = 0
    for sh in shells:
        r = subprocess.run([sys.executable, os.path.abspath(__file__)], env=dict(os.environ, AUTOUPDATE_SHELL=" ".join(sh)),
                           capture_output=True, text=True)
        print(f"== Shell: {' '.join(sh)}")
        print("".join(l + "\n" for l in r.stdout.splitlines() if not l.startswith("ok") and not l.startswith("Serverfehler")), end="")
        bad += r.returncode != 0
    print("ALLES GRUEN" if not bad else "FEHLER in einer Shell")
    print("Serverfehler: 0")
    sys.exit(1 if bad else 0)
SHELL_CMD = os.environ["AUTOUPDATE_SHELL"].split()

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKRIPT = os.path.join(ROOT, "tools", "saga-autoupdate.sh")
fehler = []

DOCKER = r'''#!/bin/sh
# Attrappe: Zustand in $T (Dateien curid, newid, curseq, newseq, nocont, pullfail); Aufrufe in $T/docker.log
echo "$*" >> "$T/docker.log"
rd() { [ -f "$T/$1" ] && cat "$T/$1" || true; }
case "$1" in
  compose)
    case "$2" in
      pull) [ -f "$T/pullfail" ] && exit 1; exit 0 ;;
      ps) [ -f "$T/nocont" ] || echo CID1; exit 0 ;;
      up) : > "$T/up"; exit 0 ;;
      exec) echo 2.6.0; exit 0 ;;
    esac ;;
  tag) echo "$2 $3" >> "$T/tag.log"; [ -f "$T/tagfail" ] && exit 1; exit 0 ;;
  inspect) rd curid; exit 0 ;;
  exec) echo 2.5.9; exit 0 ;;
  image)
    case "$2" in
      prune) exit 0 ;;
      inspect)
        case "$4" in
          *'.Id'*) rd newid ;;
          *saga.commit-seq*) if [ "$5" = "$(rd curid)" ]; then rd curseq; else rd newseq; fi ;;
        esac; exit 0 ;;
    esac ;;
esac
exit 0
'''


def fall(name, cur, new, curseq=None, newseq=None, ch="2", env="", nocont=False, pullfail=False, erwartet_wechsel=False,
         log=None, gleich=False, tag=None, tagfail=False, block=None, erw_block=None, still=False, ro=False):
    t = tempfile.mkdtemp(prefix="autoupd-")
    try:
        b = os.path.join(t, "bin"); os.makedirs(b)
        sd = os.path.join(t, "saga"); os.makedirs(sd)
        with open(os.path.join(sd, ".env"), "w") as f:
            f.write(f"SAGA_VERSION={ch}\nHOST_PORT=8080\n{env}")
        def w(n, v):
            with open(os.path.join(t, n), "w") as f: f.write(v)
        w("curid", cur); w("newid", cur if gleich else new)
        if curseq is not None: w("curseq", str(curseq))
        if newseq is not None: w("newseq", str(newseq))
        if nocont: w("nocont", "")
        if pullfail: w("pullfail", "")
        if tagfail: w("tagfail", "")
        bf = os.path.join(sd, ".saga-autoupdate-blockiert")
        if block is not None:
            with open(bf, "w") as f: f.write(block + "\n")
        for n, txt in (("docker", DOCKER), ("curl", "#!/bin/sh\nexit 0\n"), ("sleep", "#!/bin/sh\nexit 0\n"),
                       ("logger", '#!/bin/sh\necho "$*" >> "$T/logger.log"\n')):
            with open(os.path.join(b, n), "w") as f: f.write(txt)
            os.chmod(os.path.join(b, n), 0o755)
        if ro: os.chmod(sd, 0o555)   # Saga-Ordner schreibgeschuetzt (als root wirkungslos - dann prueft der Fall nur den Normalweg)
        e = dict(os.environ, PATH=b + ":" + os.environ["PATH"], T=t)
        r = subprocess.run(SHELL_CMD + [SKRIPT, sd], env=e, capture_output=True, text=True, timeout=60)
        wechsel = os.path.exists(os.path.join(t, "up"))
        lg = open(os.path.join(t, "logger.log")).read() if os.path.exists(os.path.join(t, "logger.log")) else ""
        tl = open(os.path.join(t, "tag.log")).read().strip() if os.path.exists(os.path.join(t, "tag.log")) else ""
        bl = open(bf).read().strip() if os.path.exists(bf) else ""
        gut = (r.returncode == 0 and wechsel == erwartet_wechsel and (log is None or log in lg)
               and (tag is None or tl == tag) and (erw_block is None or bl == erw_block) and (not still or lg == ""))
        print(("ok   " if gut else "FAIL ") + name + ("" if gut else f"  (exit {r.returncode}, wechsel {wechsel}, log {lg!r}, tag {tl!r}, block {bl!r}, err {r.stderr!r})"))
        if not gut: fehler.append(name)
    finally:
        if ro: os.chmod(os.path.join(t, "saga"), 0o755)
        shutil.rmtree(t, ignore_errors=True)


fall("neuerer Commit wechselt", "sha:alt", "sha:neu", 100, 101, erwartet_wechsel=True, log="aktualisiert")
fall("aelterer Commit bleibt, Log, Tag zurueck", "sha:neu", "sha:alt", 101, 100, log="kein Downgrade",
     tag="sha:neu ghcr.io/yggdrasil-sh/saga:2")
fall("laufend mit Label, neu ohne (Geister-Lauf) bleibt, Tag zurueck", "sha:neu", "sha:alt", 101, None, log="kein Label",
     tag="sha:neu ghcr.io/yggdrasil-sh/saga:2")
fall("Tag zurueck scheitert: nur Log, Ende 0", "sha:neu", "sha:alt", 101, 100, tagfail=True, log="zurueckgesetzt")
fall("Wechsel: Tag bleibt unberuehrt", "sha:alt", "sha:neu", 100, 101, erwartet_wechsel=True, tag="")
fall("beide ohne Label wechselt (Uebergang)", "sha:alt", "sha:neu", None, None, erwartet_wechsel=True)
fall("laufend ohne Label, neu mit wechselt (erster Lauf nach Einfuehrung)", "sha:alt", "sha:neu", None, 101, erwartet_wechsel=True)
fall("gleicher Zaehler, anderes Image wechselt (Neubau)", "sha:a", "sha:b", 101, 101, erwartet_wechsel=True)
fall("festes Tag 2.5.0 bleibt bei aelter (kein Sonderfall)", "sha:neu", "sha:alt", 101, 100, ch="2.5.0", log="kein Downgrade")
fall("festes Tag testing-abc123 bleibt bei fehlendem Label", "sha:neu", "sha:alt", 101, None, ch="testing-abc123", log="kein Label")
fall("festes Tag + SAGA_ERLAUBE_ZURUECK=1 wechselt", "sha:neu", "sha:alt", 101, 100, ch="2.5.0", env="SAGA_ERLAUBE_ZURUECK=1\n",
     erwartet_wechsel=True)
fall("Logzeile nennt den Ausweg", "sha:neu", "sha:alt", 101, 100, ch="2.5", log="SAGA_ERLAUBE_ZURUECK=1")
fall("gleitendes 2.5 bleibt bei aelter", "sha:neu", "sha:alt", 101, 100, ch="2.5", log="kein Downgrade")
fall("Kanal testing bleibt bei aelter", "sha:neu", "sha:alt", 101, 100, ch="testing", log="kein Downgrade")
fall("SAGA_ERLAUBE_ZURUECK=1 wechselt", "sha:neu", "sha:alt", 101, 100, env="SAGA_ERLAUBE_ZURUECK=1\n", erwartet_wechsel=True)
fall("kein laufender Container wechselt", "none", "sha:alt", None, 100, nocont=True, erwartet_wechsel=True)
fall("gleiches Image: nichts zu tun", "sha:x", "sha:x", 100, 100, gleich=True)
fall("Pull scheitert: Ende 0, kein Wechsel", "sha:neu", "sha:alt", 101, 100, pullfail=True, log="Pull")
fall("unlesbares Label zaehlt als fehlend", "sha:neu", "sha:alt", 101, "abc", log="kein Label")

# Statusdatei: Verweigerung nur einmal je Image-ID
fall("Verweigerung schreibt Statusdatei mit der Image-ID", "sha:neu", "sha:alt", 101, 100, log="kein Downgrade", erw_block="sha:alt")
fall("zweiter Lauf, dasselbe alte Image: still, Datei bleibt", "sha:neu", "sha:alt", 101, 100, block="sha:alt", still=True,
     erw_block="sha:alt", tag="sha:neu ghcr.io/yggdrasil-sh/saga:2")
fall("zweiter Lauf, Label fehlt, dasselbe Image: still", "sha:neu", "sha:alt", 101, None, block="sha:alt", still=True, erw_block="sha:alt")
fall("anderes altes Image: wieder geloggt, Datei aktualisiert", "sha:neu", "sha:alt2", 101, 99, block="sha:alt", log="kein Downgrade",
     erw_block="sha:alt2")
fall("Update klappt: Statusdatei weg", "sha:alt", "sha:neu", 100, 101, block="sha:x", erwartet_wechsel=True, erw_block="")
fall("SAGA_ERLAUBE_ZURUECK=1: Statusdatei weg", "sha:neu", "sha:alt", 101, 100, env="SAGA_ERLAUBE_ZURUECK=1\n", block="sha:alt",
     erwartet_wechsel=True, erw_block="")
fall("kein Unterschied mehr: Statusdatei weg", "sha:x", "sha:x", 100, 100, gleich=True, block="sha:alt", erw_block="")
fall("Pull scheitert: Statusdatei bleibt", "sha:neu", "sha:alt", 101, 100, pullfail=True, block="sha:alt", erw_block="sha:alt")
# Merkdatei laesst sich nicht schreiben/loeschen (Ordner schreibgeschuetzt): darf weder ein Update aufhalten noch abbrechen (set -e)
fall("schreibgeschuetzt: Merkdatei steht, neueres Image wechselt trotzdem", "sha:alt", "sha:neu", 100, 101, block="sha:x", ro=True,
     erwartet_wechsel=True)
fall("schreibgeschuetzt: gleiches Image, Ende 0", "sha:x", "sha:x", 100, 100, gleich=True, block="sha:y", ro=True)
fall("schreibgeschuetzt: Verweigerung loggt, Ende 0", "sha:neu", "sha:alt", 101, 100, ro=True, log="kein Downgrade")

# Platzhalter nicht ersetzt, ohne Argument: Fehler, kein Wechsel
r = subprocess.run(SHELL_CMD + [SKRIPT], capture_output=True, text=True, timeout=30)
gut = r.returncode != 0 and "Platzhalter" in r.stderr
print(("ok   " if gut else "FAIL ") + "Platzhalter nicht ersetzt -> Fehler")
if not gut: fehler.append("Platzhalter")

# Platzhalter durch leeren Ordner ersetzt (Saga-Ordner nicht erkannt) bzw. Ordner ohne .env: Fehler statt still weiter
_t = tempfile.mkdtemp(prefix="autoupd-")
try:
    _k = os.path.join(_t, "leer.sh")
    with open(_k, "w") as f: f.write(open(SKRIPT).read().replace("@SAGA_DIR@", ""))
    r = subprocess.run(SHELL_CMD + [_k], capture_output=True, text=True, timeout=30, cwd=_t)
    gut = r.returncode != 0 and "Saga-Ordner fehlt" in r.stderr
    print(("ok   " if gut else "FAIL ") + "leerer Saga-Ordner -> Fehler")
    if not gut: fehler.append("leerer Ordner")
    r = subprocess.run(SHELL_CMD + [SKRIPT, _t], capture_output=True, text=True, timeout=30)
    gut = r.returncode != 0 and ".env fehlt" in r.stderr
    print(("ok   " if gut else "FAIL ") + "Ordner ohne .env -> Fehler")
    if not gut: fehler.append("ohne .env")
finally:
    shutil.rmtree(_t, ignore_errors=True)

# Einrichter: Platzhalter im Skript vorhanden, Pruefmuster des Einrichters trifft
r = subprocess.run(["grep", "-q", r"^DIR=\${1:-.@SAGA_DIR@.}", SKRIPT])
print(("ok   " if r.returncode == 0 else "FAIL ") + "Einrichter-Muster findet den Platzhalter")
if r.returncode: fehler.append("Muster")
for f in ("saga-autoupdate.sh", "saga-testing-einrichten.sh"):
    r = subprocess.run(SHELL_CMD + ["-n", os.path.join(ROOT, "tools", f)])
    print(("ok   " if r.returncode == 0 else "FAIL ") + f"sh -n {f}")
    if r.returncode: fehler.append(f)

print("ALLES GRUEN" if not fehler else "FEHLER: " + ", ".join(fehler))
print("Serverfehler: 0")
sys.exit(1 if fehler else 0)
