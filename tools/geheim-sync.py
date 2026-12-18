#!/usr/bin/env python3
"""Geheimnisfilter-Block (GEHEIM-ANFANG..ENDE) aus saga/memory_geheim.py in die Clients uebernehmen (3986).

Die Kopfzeile "# --- GEHEIM-ANFANG ..." jedes Ziels bleibt, ersetzt wird der Inhalt bis "# --- GEHEIM-ENDE ---".
Aufruf: python3 tools/geheim-sync.py [--pruefen]   (--pruefen: nur vergleichen, Exit 1 bei Abweichung)"""
import os
import sys

HIER = os.path.dirname(os.path.abspath(__file__))
QUELLE = os.path.join(HIER, "..", "saga", "memory_geheim.py")
ZIELE = [os.path.join(HIER, "claude-code", n) for n in ("saga_archiv.py", "saga_hooks.py")]
ENDE = "# --- GEHEIM-ENDE ---"


def teile(s):
    a = s.index("# --- GEHEIM-ANFANG")
    a = s.index("\n", a) + 1
    e = s.index(ENDE)
    return s[:a], s[a:e], s[e:]


def main(argv):
    quelle = teile(open(QUELLE, encoding="utf-8").read())[1]
    abw = 0
    for z in ZIELE:
        vor, alt, nach = teile(open(z, encoding="utf-8").read())
        if alt == quelle:
            print("gleich  ", os.path.relpath(z))
            continue
        abw += 1
        if "--pruefen" in argv:
            print("ANDERS  ", os.path.relpath(z))
        else:
            open(z, "w", encoding="utf-8").write(vor + quelle + nach)
            print("ersetzt ", os.path.relpath(z))
    return 1 if abw and "--pruefen" in argv else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
