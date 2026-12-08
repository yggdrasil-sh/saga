"""Installer tools/saga-autoupdate-installieren.sh (Bugs-DB 3287): Ziel per SAGA_AUTOUPDATE_ZIEL in ein Temp-Verzeichnis
umgelenkt, nie /usr/local. Faelle: alle drei Ordner-Formen im alten Skript werden erkannt (cd /p, cd "/p", DIR=${1:-'/p'});
Argument schlaegt Erkennung; nichts erkannt / mehrere Ordner / Ordner ohne .env / relativer Pfad / Sonderzeichen -> Abbruch ohne
Aenderung; --pruefen aendert nichts; Sicherung .vor-<Zeit> nur bei Unterschied (cp -p, Modus bleibt); Modus 755; zweiter Lauf
ist ein No-op; Ergebnis besteht sh -n und enthaelt keinen Platzhalter; fehlende Vorlage -> Abbruch. Laeuft je Shell (sh, dash, busybox)."""
import glob, os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INST = os.path.join(ROOT, "tools", "saga-autoupdate-installieren.sh")
VORL = os.path.join(ROOT, "tools", "saga-autoupdate.sh")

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
SH = os.environ["AUTOUPDATE_SHELL"].split()
fehler = []


def pruefe(name, gut, info=""):
    print(("ok   " if gut else "FAIL ") + name + ("" if gut else "  " + str(info)))
    if not gut: fehler.append(name)


def lauf(args, ziel, extra=None):
    e = dict(os.environ, SAGA_AUTOUPDATE_ZIEL=ziel, **(extra or {}))
    return subprocess.run(SH + [INST] + args, env=e, capture_output=True, text=True, timeout=60)


def neu():
    t = tempfile.mkdtemp(prefix="au-inst-")
    sd = os.path.join(t, "srv saga".replace(" ", "")); os.makedirs(sd)
    open(os.path.join(sd, ".env"), "w").write("SAGA_VERSION=2\n")
    return t, sd, os.path.join(t, "saga-autoupdate")


def schreibe(p, txt, mode=0o755):
    open(p, "w").write(txt); os.chmod(p, mode)


def inhalt(p):
    return open(p).read()


ALT = {
    "cd ohne Anfuehrung": "#!/bin/sh\nset -eu\ncd {D}\ndocker compose pull\n",
    'cd mit "Anfuehrung"': '#!/bin/sh\nset -eu\ncd "{D}"\ndocker compose pull\n',
    "DIR=${1:-'..'}": "#!/bin/sh\nset -eu\nDIR=${1:-'{D}'}\ncd \"$DIR\"\n",
}
for form, txt in ALT.items():
    t, sd, z = neu()
    try:
        schreibe(z, txt.replace("{D}", sd))
        r = lauf(["--pruefen"], z)
        pruefe(f"{form}: --pruefen nennt den Ordner, aendert nichts", r.returncode == 0 and sd in r.stdout
               and inhalt(z) == txt.replace("{D}", sd) and not glob.glob(z + ".vor-*"), (r.stdout, r.stderr))
        r = lauf([], z)
        pruefe(f"{form}: installiert, Ordner erkannt", r.returncode == 0 and f"DIR=${{1:-'{sd}'}}" in inhalt(z), (r.stdout, r.stderr))
        pruefe(f"{form}: Sicherung vorhanden und unveraendert", len(glob.glob(z + ".vor-*")) == 1
               and inhalt(glob.glob(z + ".vor-*")[0]) == txt.replace("{D}", sd))
        pruefe(f"{form}: Modus 755, kein Platzhalter, sh -n", oct(os.stat(z).st_mode & 0o777) == "0o755" and "@SAGA_DIR@" not in inhalt(z)
               and subprocess.run(SH + ["-n", z]).returncode == 0)
        pruefe(f"{form}: keine Reste (.neu)", not glob.glob(z + ".neu*"))
        r = lauf([], z)
        pruefe(f"{form}: zweiter Lauf ist ein No-op ohne neue Sicherung", r.returncode == 0 and "schon aktuell" in r.stdout
               and len(glob.glob(z + ".vor-*")) == 1, (r.stdout, r.stderr))
        r = lauf(["--pruefen"], z)
        pruefe(f"{form}: --pruefen danach: kein Unterschied", r.returncode == 0 and "keiner" in r.stdout)
    finally:
        shutil.rmtree(t, ignore_errors=True)

# Argument schlaegt die Erkennung (anderer Ordner als im alten Skript), mit Hinweis
t, sd, z = neu()
try:
    sd2 = os.path.join(t, "anders"); os.makedirs(sd2); open(os.path.join(sd2, ".env"), "w").write("X=1\n")
    schreibe(z, ALT["cd ohne Anfuehrung"].replace("{D}", sd))
    r = lauf([sd2], z)
    pruefe("Argument schlaegt Erkennung, mit Hinweis", r.returncode == 0 and f"'{sd2}'" in inhalt(z) and "Hinweis" in r.stdout, (r.stdout, r.stderr))
finally:
    shutil.rmtree(t, ignore_errors=True)

# Neuinstallation ohne vorhandenes Skript: nur mit Argument; keine Sicherung
t, sd, z = neu()
try:
    r = lauf([], z)
    pruefe("ohne Ziel und ohne Argument -> Abbruch", r.returncode != 0 and "nicht erkannt" in r.stderr and not os.path.exists(z), (r.stdout, r.stderr))
    r = lauf([sd], z)
    pruefe("Neuinstallation mit Argument, keine Sicherung", r.returncode == 0 and os.path.exists(z) and not glob.glob(z + ".vor-*")
           and oct(os.stat(z).st_mode & 0o777) == "0o755", (r.stdout, r.stderr))
finally:
    shutil.rmtree(t, ignore_errors=True)

# Abbrueche ohne Aenderung
def abbruch(name, txt, args, muster, vorl=None, vorher=None):
    t, sd, z = neu()
    try:
        if txt is not None: schreibe(z, txt.replace("{D}", sd))
        if vorher: vorher(t, sd)
        alt = inhalt(z) if txt is not None else None
        r = lauf([a.replace("{D}", sd) for a in args], z)
        gleich = (inhalt(z) == alt) if alt is not None else not os.path.exists(z)
        pruefe(name, r.returncode != 0 and muster in r.stderr and gleich and not glob.glob(z + ".vor-*") and not glob.glob(z + ".neu*"),
               (r.returncode, r.stdout, r.stderr))
    finally:
        shutil.rmtree(t, ignore_errors=True)

abbruch("Skript ohne bekannte Form -> Abbruch", "#!/bin/sh\necho hallo\n", [], "nicht erkannt")
abbruch("mehrere verschiedene Ordner -> Abbruch", "#!/bin/sh\ncd /a/b\ncd /c/d\n", [], "mehrere Ordner")
abbruch("Ordner ohne .env -> Abbruch", "#!/bin/sh\ncd /nicht/da\n", [], ".env fehlt")
abbruch("Argument ohne .env -> Abbruch", "#!/bin/sh\ncd {D}\n", ["/tmp"], ".env fehlt")
abbruch("relativer Pfad -> Abbruch", "#!/bin/sh\ncd {D}\n", ["relativ"], "absolut")
abbruch("Sonderzeichen im Pfad -> Abbruch", "#!/bin/sh\ncd {D}\n", ["/a|b"], "nicht erlaubt")
abbruch("unbekannte Option -> Abbruch", "#!/bin/sh\ncd {D}\n", ["--quatsch"], "unbekannte Option")
abbruch("zwei Ordner als Argument -> Abbruch", "#!/bin/sh\ncd {D}\n", ["{D}", "{D}"], "nur ein Saga-Ordner")

# Vorlage fehlt / ohne Platzhalter
t, sd, z = neu()
try:
    schreibe(z, "#!/bin/sh\ncd %s\n" % sd)
    r = lauf(["--vorlage", os.path.join(t, "gibtsnicht.sh")], z)
    pruefe("Vorlage fehlt -> Abbruch", r.returncode != 0 and "nicht gefunden" in r.stderr)
    schreibe(os.path.join(t, "v.sh"), "#!/bin/sh\necho x\n")
    r = lauf(["--vorlage", os.path.join(t, "v.sh")], z)
    pruefe("Vorlage ohne Platzhalter -> Abbruch", r.returncode != 0 and "Platzhalter" in r.stderr and inhalt(z) == "#!/bin/sh\ncd %s\n" % sd)
    # Vorlage per Option wird benutzt
    shutil.copy(VORL, os.path.join(t, "v2.sh"))
    r = lauf(["--vorlage", os.path.join(t, "v2.sh")], z)
    pruefe("Vorlage per Option", r.returncode == 0 and sd in inhalt(z))
    # Sicherung bleibt bei gleicher Minute erhalten (zweite Sicherung ueberschreibt die erste nicht)
    schreibe(z, "#!/bin/sh\ncd %s\n# zwei\n" % sd)
    r = lauf([], z)
    inh = sorted(inhalt(p) for p in glob.glob(z + ".vor-*"))
    pruefe("zwei Sicherungen innerhalb einer Minute ueberschreiben sich nicht", r.returncode == 0 and len(inh) == 2, (r.stderr, inh))
finally:
    shutil.rmtree(t, ignore_errors=True)

print("ALLES GRUEN" if not fehler else "FEHLER: " + ", ".join(fehler))
print("Serverfehler: 0")
sys.exit(1 if fehler else 0)
