"""Werkzeug tools/i18n.py (2498): merge <lang> <datei.json> uebernimmt neue Schluessel (auch fuer de und fuer Schluessel,
die de.json noch nicht kennt), behaelt die Reihenfolge wie de.json (kleine Diffs) und fuegt Neues sortiert ein wie save();
nichts wird verworfen. Dazu: merge ohne Neues aendert die echten Kataloge nicht. 3283: echte Kataloge sortiert wie save(),
neu <datei.json> (alle Sprachen, nur neue Zeilen im Diff, alles oder nichts), check meldet falsche Reihenfolge, sortieren.
Ohne Server, ohne Datenbank, nur Python."""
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


def run(*argv):
    old, sys.argv = sys.argv, ["i18n.py", *argv]
    out, code = io.StringIO(), 0
    try:
        with redirect_stdout(out):
            tool.main()
    except SystemExit as e:
        code = e.code or 0
    finally:
        sys.argv = old
    return out.getvalue(), code


# 3283: echte Kataloge stehen sortiert wie save() - sonst sortiert jedes add/sync die ganzen Dateien um
ok("3283: echte Kataloge sortiert wie save() (" + ", ".join(tool.LANGS) + ")",
   all(tool.unsortiert(list(tool.load(lang))) is None for lang in tool.LANGS))

tmp = tempfile.mkdtemp(prefix="i18n-neu-")
try:
    tool.CAT = tmp
    base = ["Apfel", "Birne", "Mango", "Zebra"]
    used = base + ["Banane", "Kiwi", "Zitrone"]
    tool.used_keys = lambda: {k: "test:1" for k in used}
    for lang in tool.LANGS:
        write(tmp, lang, {k: (k if lang == "de" else f"{lang}:{k}") for k in base})
    roh = {lang: open(os.path.join(tmp, lang + ".json"), encoding="utf-8").read() for lang in tool.LANGS}

    tr = lambda k: {lang: f"{lang}:{k}" for lang in tool.LANGS[1:]}
    p = os.path.join(tmp, "neu.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"Kiwi": tr("Kiwi"), "Banane": tr("Banane")}, f, ensure_ascii=False)
    out, code = run("neu", p)
    ok(f"neu: in alle Sprachen eingefuegt ({out.strip()})", code == 0 and all(
        read(tmp, lang).get("Kiwi") == ("Kiwi" if lang == "de" else f"{lang}:Kiwi") for lang in tool.LANGS))
    ok("neu: sortiert eingefuegt (Banane nach Apfel, Kiwi nach Birne)",
       all(list(read(tmp, lang)) == ["Apfel", "Banane", "Birne", "Kiwi", "Mango", "Zebra"] for lang in tool.LANGS))
    import difflib
    geaendert = {lang: [x for x in difflib.ndiff(roh[lang].splitlines(), open(os.path.join(tmp, lang + ".json"),
                 encoding="utf-8").read().splitlines()) if x[:2] in ("+ ", "- ")] for lang in tool.LANGS}
    ok(f"neu: Diff je Sprache nur die 2 neuen Zeilen ({ {k: len(v) for k, v in geaendert.items()} })",
       all(len(v) == 2 and all(x.startswith("+ ") for x in v) for v in geaendert.values()))

    vorher = {lang: read(tmp, lang) for lang in tool.LANGS}
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"Zitrone": tr("Zitrone"), "Tippfehler": tr("Tippfehler")}, f, ensure_ascii=False)
    out, code = run("neu", p)
    ok("neu: unbekannter Schluessel -> Exit 1, nichts geschrieben (auch nicht die gueltige Zitrone)",
       code == 1 and "Tippfehler" in out and all(read(tmp, lang) == vorher[lang] for lang in tool.LANGS))
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"Zitrone": {"en": "lemon", "es": "limon", "ru": " "}}, f, ensure_ascii=False)
    out, code = run("neu", p)
    ok("neu: fehlende Sprache (ru leer, th fehlt) -> Exit 1, nichts geschrieben",
       code == 1 and "ru" in out and "th" in out and all(read(tmp, lang) == vorher[lang] for lang in tool.LANGS))

    # Nachtrag: neu meldet ueberschriebene Uebersetzungen, laesst vorhandene de-Werte stehen; sync behaelt de-Pluralformen
    tool.used_keys = lambda: {k: "test:1" for k in used + ["{n} Birnen"]}
    de = read(tmp, "de"); de["{n} Birnen"] = "{n} {n:Birne|Birnen}"; tool.save("de", de)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"Kiwi": dict(tr("Kiwi"), en="kiwi (neu)"), "{n} Birnen": tr("{n} Birnen")}, f, ensure_ascii=False)
    out, code = run("neu", p)
    ok(f"neu: ueberschriebene Uebersetzung gemeldet ({[x for x in out.splitlines() if 'ueberschreibt' in x]})",
       code == 0 and "ueberschreibt en: 'Kiwi'" in out and read(tmp, "en")["Kiwi"] == "kiwi (neu)")
    ok("neu: vorhandene de-Pluralform bleibt", read(tmp, "de")["{n} Birnen"] == "{n} {n:Birne|Birnen}")
    run("sync")
    ok("sync: de-Pluralform bleibt, neuer Schluessel bekommt sich selbst",
       read(tmp, "de")["{n} Birnen"] == "{n} {n:Birne|Birnen}" and read(tmp, "de").get("Zitrone") == "Zitrone")
    tool.used_keys = lambda: {k: "test:1" for k in used}

    # Reihenfolge-Pruefung in check und sortieren
    write(tmp, "es", {k: f"es:{k}" for k in ["Birne", "Apfel", "Banane", "Kiwi", "Mango", "Zebra"]})
    probs = tool.problems()
    ok(f"check meldet falsche Reihenfolge ({[x for x in probs if 'Reihenfolge' in x][:1]})",
       any(x.startswith("es: Reihenfolge") for x in probs) and not any(x.startswith("de: Reihenfolge") for x in probs))
    run("sortieren")
    ok("sortieren: danach keine Reihenfolge-Meldung, Inhalt gleich",
       not any("Reihenfolge" in x for x in tool.problems()) and read(tmp, "es")["Apfel"] == "es:Apfel")
finally:
    tool.CAT, tool.used_keys = cat0, used0
    shutil.rmtree(tmp, ignore_errors=True)

print(f"\nI18N-WERKZEUG {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
sys.exit(0 if all(res) else 1)
