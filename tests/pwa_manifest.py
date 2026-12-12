"""PWA-Manifest (Bugs-DB 3496): Kurzname unter dem Symbol und Pflichtfelder der Installierbarkeit. Ohne Server: ruft den
Manifest-Handler direkt auf (Titel per Austausch von app.title); dazu prueft die Reihe, dass jede Seitenvorlage mit
Kopf (ausser Admin/Offline/oeffentliche Seite) das Manifest verlinkt - /notes, /chats und /security taten es nicht, dort
bot Chromium ("no-manifest") kein Installieren an. PYTHONPATH=tests/pgshim:. python tests/pwa_manifest.py"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import app as A  # noqa: E402

res = []


def ok(name, cond):
    res.append(bool(cond))
    print(("OK   " if cond else "FAIL ") + name, flush=True)


def mf(titel):
    alt = A.title
    A.title = lambda: titel
    try:
        r = A.manifest()
    finally:
        A.title = alt
    return json.loads(r.body), r.media_type


FAELLE = [("Saga", "Saga"), ("Saga - Notes", "Saga"), ("meine SAGA", "Saga"), ("Notizen", "Notizen"),
          ("Familienwiki der Familie", "Familienwiki"), ("   ", "Saga"), ("Wiki Meyer Haus", "Wiki Meyer"),
          ("Hausverwaltungsportal", "Hausverwaltu")]


def main():
    for t, soll in FAELLE:
        d, _ = mf(t)
        ok(f"short_name fuer Titel {t!r} = {soll!r} (ist {d['short_name']!r}), name = Titel", d["short_name"] == soll and d["name"] == (t.strip() or "Saga"))
        ok(f"short_name hoechstens 12 Zeichen ({t!r})", len(d["short_name"]) <= 12)
    d, mt = mf("Saga - Notes")
    ok("Medientyp application/manifest+json", mt == "application/manifest+json")
    ok("start_url und scope '/', display standalone", d["start_url"] == "/" and d["scope"] == "/" and d["display"] == "standalone")
    ok("kein 'id' (Identitaet bleibt die implizite aus start_url, installierte Apps behalten sie)", "id" not in d)
    gr = {i["sizes"] for i in d["icons"] if i["type"] == "image/png"}
    ok("Symbole 192 und 512 als PNG", {"192x192", "512x512"} <= gr)
    st = d["share_target"]
    ok("share_target unveraendert: POST /share multipart", st["action"] == "/share" and st["method"] == "POST"
       and st["enctype"] == "multipart/form-data" and set(st["params"]) == {"title", "text", "url"})
    # Vorlagen mit eigenem Kopf: Manifest verlinkt (Seiten fuer angemeldete Personen)
    muss = ["index", "saga", "notes", "chats", "security", "_auth_base"]
    for n in muss:
        s = open(os.path.join(ROOT, "templates", n + ".html"), encoding="utf-8").read()
        ok(f"templates/{n}.html verlinkt /manifest.webmanifest", re.search(r'<link rel="manifest" href="/manifest\.webmanifest">', s) is not None)
    print(f"\nPWA-MANIFEST {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if all(res) else 1)


if __name__ == "__main__":
    main()
