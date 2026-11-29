"""Werkzeug tools/i18n.py (2498): merge <lang> <datei.json> uebernimmt neue Schluessel (auch fuer de und fuer Schluessel,
die de.json noch nicht kennt), behaelt die Reihenfolge wie de.json (kleine Diffs) und fuegt Neues sortiert ein wie save();
nichts wird verworfen. Dazu: merge ohne Neues aendert die echten Kataloge nicht. Ohne Server, ohne Datenbank, nur Python."""
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("i18n_tool", os.path.join(ROOT, "tools", "i18n.py"))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

res = []


def ok(n, c):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, flush=True)


def write(d, lang, cat):
    with open(os.path.join(d, lang + ".json"), "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False, indent=1)


def read(d, lang):
    with open(os.path.join(d, lang + ".json"), encoding="utf-8") as f:
        return json.load(f)


def merge(d, lang, new):
    p = os.path.join(d, "neu.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False)
    argv, sys.argv = sys.argv, ["i18n.py", "merge", lang, p]
    out = io.StringIO()
    try:
        with redirect_stdout(out):
            tool.main()
    finally:
        sys.argv = argv
    return out.getvalue()


# Echte Kataloge: merge ohne neue Schluessel laesst Reihenfolge und Inhalt jeder Sprache unveraendert
de = list(tool.load("de"))
same = {lang: list(tool.load(lang)) == tool.merge_order(de, tool.load(lang)) for lang in tool.LANGS}
ok(f"Echte Kataloge: Reihenfolge bleibt ({len(de)} Schluessel, {', '.join(tool.LANGS)})", all(same.values()))

tmp = tempfile.mkdtemp(prefix="i18n-werkzeug-")
cat0, used0 = tool.CAT, tool.used_keys
try:
    tool.CAT = tmp
    # Bestand absichtlich nicht ganz sortiert (wie die echten Kataloge nach Handeingriffen): "Zebra" vor "Apfel"
    base = ["Birne", "Zebra", "Apfel", "Kirsche", "Mango"]
    used = base + ["Banane", "Dattel", "Zitrone", "aaa"]
    tool.used_keys = lambda: {k: "test:1" for k in used}
    write(tmp, "de", {k: k for k in base})
    write(tmp, "ru", {"Birne": "груша", "Zebra": "зебра", "Apfel": "яблоко", "Kirsche": "вишня", "Mango": "манго",
                      "Nur-in-ru": "только"})

    out = merge(tmp, "de", {"Dattel": "Dattel", "Banane": "Banane", "Unbekannt": "Unbekannt", "Zitrone": " "})
    got = list(read(tmp, "de"))
    ok(f"merge de: neue Schluessel landen in de.json ({got})", "Dattel" in got and "Banane" in got)
    ok("merge de: Bestand behaelt seine Reihenfolge", [k for k in got if k in base] == base)
    ok("merge de: Neues sortiert eingefuegt vor den ersten spaeteren Schluessel (Banane vor Birne, Dattel vor Zebra)",
       got == ["Banane", "Birne", "Dattel", "Zebra", "Apfel", "Kirsche", "Mango"])
    ok("merge de: unbekannter Schluessel abgewiesen und gemeldet",
       "Unbekannt" not in got and "unbekannter Schluessel" in out)
    ok("merge de: leerer Wert wird nicht uebernommen", "Zitrone" not in got)

    # ru: "aaa" ist benutzt, steht aber noch nicht in de.json -> bleibt trotzdem (vorher verworfen)
    merge(tmp, "ru", {"aaa": "ааа", "Banane": "банан", "Zitrone": "лимон"})
    ru = read(tmp, "ru")
    ok(f"merge ru: Schluessel ausserhalb von de.json bleibt ({list(ru)[:3]} ...)", ru.get("aaa") == "ааа"
       and ru.get("Zitrone") == "лимон")
    ok(f"merge ru: Reihenfolge wie de.json, Rest sortiert eingefuegt ({list(ru)})",
       list(ru) == ["aaa", "Banane", "Birne", "Nur-in-ru", "Zebra", "Apfel", "Kirsche", "Mango", "Zitrone"])
    ok("merge ru: Eintrag nur in ru.json nicht verworfen, alte Uebersetzungen unveraendert",
       ru.get("Nur-in-ru") == "только" and ru["Apfel"] == "яблоко" and ru["Banane"] == "банан")
    # Zweiter Lauf mit denselben Daten aendert nichts
    before = read(tmp, "ru")
    merge(tmp, "ru", {"aaa": "ааа"})
    ok("merge ru: wiederholt ohne Aenderung", list(read(tmp, "ru")) == list(before) and read(tmp, "ru") == before)
finally:
    tool.CAT, tool.used_keys = cat0, used0
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\nI18N-WERKZEUG {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
sys.exit(0 if all(res) else 1)
