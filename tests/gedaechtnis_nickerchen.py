"""Gedaechtnis - Nickerchen cleverer ablegen (Bugs-DB 3730, docs/MEMORY.md 11.1/11.3).

Prueft: Zu Langes wird gespeichert statt abgelehnt (300-Zeichen-Faden, sieben Faeden, zu lange Momente, alle Felder knapp unter
der Grenze und Gesamtgrenze in 5 Sprachen), das Lesezeichen bleibt in den Grenzen und ist mit "…" an einer Wortgrenze gekuerzt,
der volle Text steht im Seiteninhalt, die Antwort nennt alle gekuerzten Felder (gekuerzt), details allein landet im Seiteninhalt,
echte Fehler bleiben 400, ein Nickerchen innerhalb der Grenzen ist byteweise wie vorher (Vorlage tests/vectors/memory_nap_gleich.json,
auf dem Stand vor 3730 erzeugt: NAP_GLEICH_WRITE=<datei>), ein zweites Konto kommt an den Seiteninhalt nicht heran, parse_nap_text
und das Verdichten lesen gekuerzte Lesezeichen in de/en/es/ru/th, das archivierte Original behaelt den Seiteninhalt, wake nennt den
Seiteninhalt nur als Hinweis (ohne Seiteninhalt byteweise wie vorher), recall und Hook-Kontext zeigen ihn ohne direkte Frage nie.
Wegwerf-Konten gn-*, erfundene Testdaten.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_nickerchen.py"""
import json
import os
import re
import secrets
import sys
import time
from datetime import datetime, timedelta

import db

db.wait_ready()
import auth  # noqa: E402
from saga import api_struct, api_v1, apitok, core as score_, memory  # noqa: E402
from saga.api_v1 import Fail  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SUF = secrets.token_hex(3)
A, B = f"gn-anna-{SUF}", f"gn-bert-{SUF}"
LANGS = ("de", "en", "es", "ru", "th")
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:600], flush=True)


def pg(sql, args=()):
    with db.connect() as c, c:
        return c.execute(sql, args).fetchall()


def tok_obj(uid):
    return apitok.Tok(10 ** 9 + 37300, uid, "gn", "sga_gn", apitok.SCOPES, None, None)


PROPS = [{"name": "Inhalt", "type": "text"}, {"name": "Projekt", "type": "select", "options": ["Saga"]},
         {"name": "Art", "type": "select", "options": ["Fakt", "Episode", "Schnappschuss"]}, {"name": "Wichtigkeit", "type": "number"},
         {"name": "Valenz", "type": "number"}, {"name": "Erregung", "type": "number"}, {"name": "Datum", "type": "date"},
         {"name": "Abrufe", "type": "number"}, {"name": "Sensibel", "type": "checkbox"}]


def bind(uid, title="Erinnerungen (Nickerchen-Test)"):
    dbid = api_struct.database_create(tok_obj(uid), {"title": title, "properties": PROPS})[1]["id"]
    memory.account_put(uid, {"db": dbid, "core": None})
    return dbid


def nap(uid, a):
    return memory.nap(uid, a, tok_obj(uid))


def fail_of(fn, *a):
    try:
        fn(*a)
        return None
    except Fail as f:
        return f


def inhalt(nid):
    props = json.loads(pg("SELECT props FROM note WHERE id=?", (nid,))[0][0])
    return next(v for v in props.values() if isinstance(v, str) and v.startswith(("Stimmung:", "Mood:", "Estado", "Настроение", "อารมณ์")))


def seite(nid, uid=None):
    """Seiteninhalt der Zeile als Markdown ('' ohne)."""
    return memory._details_of(uid or A, [nid]).get(nid, "")


def words(n, w="wort"):
    return " ".join(f"{w}{i:03d}" for i in range(n))


def part_gekuerzt():
    dbid = bind(A)
    cnt = lambda: pg("SELECT count(*) FROM note WHERE parent_id=?", (dbid,))[0][0]  # noqa: E731
    lang300 = words(40)[:300]
    n0 = cnt()
    st, d = nap(A, {"stimmung": "froh", "gedanke": "Ende.", "faeden": ["kurz", lang300]})
    txt = inhalt(d["id"])
    pr = memory.parse_nap_text(txt)
    fd = pr["faeden"][1]
    ok("300-Zeichen-Faden: 201 (frueher 400), genau eine Zeile, gekuerzt: [faeden]", st == 201 and d["gekuerzt"] == ["faeden"] and cnt() == n0 + 1, (st, d))
    ok("Lesezeichen: Faden <= 130 inkl. Markierung, endet mit '…', Wortgrenze, erster Faden unberuehrt",
       len(fd) <= 130 and fd.endswith("…") and lang300.startswith(fd[:-1]) and lang300[len(fd) - 1] == " " and pr["faeden"][0] == "kurz", fd)
    sp = seite(d["id"])
    ok("Seiteninhalt: eigene Ueberschrift, voller Faden ungekuerzt", "Vollständige Fassung der gekürzten Angaben" in sp and lang300 in sp
       and "Offene Fäden" in sp, sp[:300])
    ok("zeilen/zeichen zaehlen das Lesezeichen", d["zeilen"] == txt.count("\n") + 1 and d["zeichen"] == len(txt) and len(txt) <= 1200)

    # sieben Faeden
    fds = [f"Faden Nummer {i} mit etwas Text" for i in range(1, 8)]
    st, d = nap(A, {"stimmung": "x", "gedanke": "y", "faeden": fds})
    pr = memory.parse_nap_text(inhalt(d["id"]))
    sp = seite(d["id"])
    ok("sieben Faeden: 201, fuenf im Lesezeichen (Reihenfolge wie im Aufruf), gekuerzt: [faeden]", st == 201 and pr["faeden"] == fds[:5]
       and d["gekuerzt"] == ["faeden"], (st, d, pr["faeden"]))
    ok("sieben Faeden: alle sieben im Seiteninhalt", all(x in sp for x in fds), sp)

    # mehrere Felder auf einmal: alle in gekuerzt, feste Reihenfolge
    st, d = nap(A, {"stimmung": "s" * 30 + " " + "t" * 30, "gedanke": words(60), "ort": words(30), "faeden": [words(40)] * 6,
                    "momente": [{"text": words(60), "valenz": 0.3}] * 7})
    ok("alle gekuerzten Felder auf einmal, feste Reihenfolge", st == 201 and d["gekuerzt"] == ["stimmung", "ort", "faeden", "momente", "gedanke"], d)
    pr = memory.parse_nap_text(inhalt(d["id"]))
    ok("Felder im Lesezeichen in den Grenzen und gekuerzt", len(pr["stimmung"]) <= 40 and len(pr["gedanke"]) <= 240 and len(pr["ort"]) <= 100
       and all(len(x) <= 130 for x in pr["faeden"]) and len(pr["faeden"]) == 5 and len(pr["momente"]) == 5
       and all(len(m["text"]) <= 160 for m in pr["momente"]) and pr["stimmung"].endswith("…") and pr["gedanke"].endswith("…"), pr)
    sp = seite(d["id"])
    ok("Seiteninhalt: alle Ueberschriften, alle 7 Momente und 6 Faeden im Volltext",
       all(h in sp for h in ("### Stimmung", "### Ort", "### Offene Fäden", "### Momente", "### Letzter Gedanke")) and sp.count(words(60)) == 7 + 1
       and sp.count(words(40)) == 6 + 8, (sp.count(words(60)), sp.count(words(40)), sp[:300]))

    # Moment zu lang / mehr als 5 Momente
    mo = [{"text": f"Moment {i} " + "m" * 200, "valenz": 0.5} for i in range(6)] + [{"text": "kurz", "valenz": -0.2, "erregung": 0.4}]
    st, d = nap(A, {"stimmung": "x", "gedanke": "y", "momente": mo})
    pr = memory.parse_nap_text(inhalt(d["id"]))
    sp = seite(d["id"])
    ok("Momente zu lang und mehr als 5: 201, 5 im Lesezeichen je <= 160, gekuerzt: [momente]", st == 201 and d["gekuerzt"] == ["momente"]
       and len(pr["momente"]) == 5 and all(len(m["text"]) <= 160 for m in pr["momente"]), (st, d, len(pr["momente"])))
    ok("Momente: alle sieben mit vollem Text im Seiteninhalt (mit Gefuehlston)", all(("Moment %d " % i) + "m" * 200 in sp for i in range(6))
       and "- (-0,2 · 0,4) kurz" in sp, sp[:400])

    # nur ein Moment knapp ueber 160: Wortgrenze, Valenz bleibt
    st, d = nap(A, {"stimmung": "x", "gedanke": "y", "momente": [{"text": words(30), "valenz": -0.9, "erregung": 1}]})
    m = memory.parse_nap_text(inhalt(d["id"]))["momente"][0]
    ok("Moment 209 Zeichen: gekuerzt mit Markierung, Gefuehlston unveraendert", d["gekuerzt"] == ["momente"] and m["valenz"] == -0.9
       and m["erregung"] == 1.0 and m["text"].endswith("…") and len(m["text"]) <= 160, (d, m))

    # genau an der Grenze: nichts gekuerzt, kein neues Feld
    a = {"stimmung": "s" * 40, "gedanke": "g" * 240, "ort": "o" * 100, "faeden": ["f" * 130] * 5}
    st, d = nap(A, a)
    ok("Grenzen genau: nichts gekuerzt, kein gekuerzt-Feld, kein Seiteninhalt", st == 201 and "gekuerzt" not in d and seite(d["id"]) == ""
       and inhalt(d["id"]).count("f" * 130) == 5 and "…" not in inhalt(d["id"]), d)
    st, d = nap(A, {"stimmung": "s" * 41, "gedanke": "y"})
    ok("Stimmung 41 ohne Wortgrenze: hart gekuerzt auf 40 inkl. Markierung", st == 201 and d["gekuerzt"] == ["stimmung"]
       and memory.parse_nap_text(inhalt(d["id"]))["stimmung"] == "s" * 39 + "…", (st, d))

    # Gesamtgrenze: alles knapp unter der Grenze, der Text wird trotzdem zu lang
    voll = {"stimmung": "s" * 40, "gedanke": "g" * 240, "ort": "o" * 100, "faeden": ["f" * 130] * 5, "valenz": -1, "erregung": 1,
            "momente": [{"text": "m" * 160, "valenz": -1, "erregung": 1}] * 5}
    st, d = nap(A, voll)
    txt = inhalt(d["id"])
    base = memory.nap_text(dict(memory.nap_fields(voll), momente=[]), "de")
    ok("Gesamtgrenze: alles an der Feldgrenze -> 201 (frueher 400), Text <= 2000, Basis <= 1200, nur Faeden gekuerzt (Reihenfolge)",
       st == 201 and len(txt) <= 2000 and d["gekuerzt"] == ["faeden"] and len(base) <= 1200 and "Stimmung: " + "s" * 40 in txt
       and "g" * 240 in txt and txt.count("m" * 160) == 5, (st, d, len(txt)))
    ok("Gesamtgrenze: volle Faeden im Seiteninhalt", seite(d["id"]).count("f" * 130) == 5, seite(d["id"])[:200])
    # Grenzen kuenstlich enger: feste Reihenfolge Faeden, Momente, Ort, Gedanke, Stimmung
    saved = dict(memory.NAP_LIM)
    try:
        f = memory.nap_fields(voll)
        floor = memory.NAP_FLOOR
        for lim in (1000, 700, 450, 300, 150):
            memory.NAP_LIM["zeichen"] = lim
            g, gk = memory.nap_fit(f, "de")
            b = memory.nap_text(dict(g, momente=[]), "de")
            ok(f"Gesamtgrenze {lim}: Lesezeichen passt, Felder genannt {gk}", len(b) <= lim and gk and "faeden" in gk, (len(b), gk))
            # feste Reihenfolge: ein spaeteres Feld wird erst angefasst, wenn die frueheren auf der Untergrenze sind
            if "ort" in gk:
                ok(f"Reihenfolge {lim}: Ort erst, wenn alle Faeden auf der Untergrenze", all(len(x) <= floor["faeden"] for x in g["faeden"]), g["faeden"])
            if "gedanke" in gk:
                ok(f"Reihenfolge {lim}: Gedanke erst, wenn Ort auf der Untergrenze", len(g["ort"]) <= floor["ort"], g["ort"])
            if "stimmung" in gk:
                ok(f"Reihenfolge {lim}: Stimmung erst, wenn Gedanke auf der Untergrenze", len(g["gedanke"]) <= floor["gedanke"], g["gedanke"])
        memory.NAP_LIM["zeichen"] = 1000
        g, gk = memory.nap_fit(f, "de")
        ok("Reihenfolge: bei 1000 bleiben Stimmung, Ort und Gedanke ganz, nur Faeden gekuerzt", gk == ["faeden"] and g["stimmung"] == f["stimmung"]
           and g["ort"] == f["ort"] and g["gedanke"] == f["gedanke"], gk)
    finally:
        memory.NAP_LIM.update(saved)

    # details allein
    det = "## Verlauf\n\nWir haben **Zyklopenfrosch** besprochen.\n\n- Punkt eins\n- Punkt zwei"
    st, d = nap(A, {"stimmung": "ruhig", "gedanke": "Gut so.", "details": det})
    ok("details allein: 201, keine Ueberschreitung -> kein gekuerzt, Antwortfelder wie sonst", st == 201 and "gekuerzt" not in d
       and set(d) <= {"id", "titel", "zeilen", "zeichen", "ignoriert", "hinweis"}, d)
    sp = seite(d["id"])
    ok("details allein: Seiteninhalt = details (ohne Zusatzueberschrift), Lesezeichen ohne den Text", "Zyklopenfrosch" in sp and "Punkt zwei" in sp
       and "Vollständige Fassung" not in sp and "Zyklopenfrosch" not in inhalt(d["id"]), sp)
    S["det_id"] = d["id"]
    # details mit Kuerzung zusammen
    st, d = nap(A, {"stimmung": "ruhig", "gedanke": words(60), "details": "Eigener Kontext."})
    sp = seite(d["id"])
    ok("details plus Kuerzung: details zuerst, danach die volle Fassung", sp.startswith("Eigener Kontext.") and words(60) in sp and d["gekuerzt"] == ["gedanke"], sp[:200])

    # echte Fehler bleiben 400, nichts angelegt
    n1 = cnt()
    bad = {"ohne stimmung": {"gedanke": "y"}, "ohne gedanke": {"stimmung": "x"}, "stimmung nur Leerraum": {"stimmung": " ", "gedanke": "y"},
           "valenz 2": {"stimmung": "x", "gedanke": "y", "valenz": 2}, "erregung -1": {"stimmung": "x", "gedanke": "y", "erregung": -1},
           "momente kein JSON": {"stimmung": "x", "gedanke": "y", "momente": "Momente"},
           "Moment ohne Valenz": {"stimmung": "x", "gedanke": "y", "momente": [{"text": "a"}]},
           "Moment ohne Text": {"stimmung": "x", "gedanke": "y", "momente": [{"valenz": 0.1}]},
           "details zu lang": {"stimmung": "x", "gedanke": "y", "details": "d" * (memory.DETAILS_MAX + 1)},
           "details keine Zeichenkette": {"stimmung": "x", "gedanke": "y", "details": 5},
           "faeden keine Liste": {"stimmung": "x", "gedanke": "y", "faeden": "a"}, "stimmung Zahl": {"stimmung": 5, "gedanke": "y"}}
    for name, a in bad.items():
        f = fail_of(nap, A, a)
        ok(f"Fehler bleibt: {name} -> 400", f is not None and f.status == 400, f and (f.status, f.msg))
    ok("echte Fehler legen nichts an", cnt() == n1, (n1, cnt()))
    f = fail_of(nap, A, {"stimmung": "x", "gedanke": "y", "details": "d" * memory.DETAILS_MAX})
    ok("details genau an der Grenze: angelegt", f is None)
    # Pruefer: details an der Grenze plus Kuerzung - die volle Fassung darf nicht still abgeschnitten werden
    st, d = nap(A, {"stimmung": "x", "gedanke": words(60), "details": "d" * memory.DETAILS_MAX})
    sp = seite(d["id"])
    ok("details an der Grenze plus Kuerzung: details und volle Fassung vollstaendig im Seiteninhalt", d.get("gekuerzt") == ["gedanke"]
       and ("d" * memory.DETAILS_MAX) in sp and words(60) in sp and "Vollständige Fassung" in sp, (d, len(sp), sp[-200:]))
    n2 = cnt()
    for name, a in (("details plus volle Fassung ueber MD_MAX", {"stimmung": "x", "gedanke": words(9000), "details": "d" * memory.DETAILS_MAX}),
                    ("Feld allein ueber MD_MAX", {"stimmung": "x", "gedanke": words(13000)})):
        f = fail_of(nap, A, a)
        ok(f"{name}: 400 statt still abgeschnitten", f is not None and f.status == 400, f and (f.status, f.msg))
    ok("zu lang fuer den Seiteninhalt: nichts angelegt", cnt() == n2, (n2, cnt()))
    # Zweiter Pruefer: die Meldung nennt genau die noch moegliche Laenge von details (rest) - rest+1 -> 400, rest -> angelegt
    g = words(9000)
    f0 = memory.nap_fields({"stimmung": "x", "gedanke": g})
    rest = api_v1.MD_MAX - len(memory.nap_full_blocks(f0, memory.nap_fit(f0, "de")[1], "de")[1]) - 2
    f = fail_of(nap, A, {"stimmung": "x", "gedanke": g, "details": "d" * (rest + 1)})
    ok("details eins ueber der Restlaenge: 400 nennt genau die Restlaenge", f is not None and f.status == 400 and f"{rest} " in f.msg
       and "details" in f.msg and cnt() == n2, f and (f.status, f.msg, rest))
    st, d = nap(A, {"stimmung": "x", "gedanke": g, "details": "d" * rest})
    ok("details genau mit der Restlaenge: angelegt, details und volle Fassung vollstaendig", st == 201 and g in body_text(d["id"])
       and ("d" * rest) in seite(d["id"]), (st, d))
    ok("MCP nap: gekuerzt steht in der Antwort", '"gekuerzt"' in memory.mcp_nap(tok_obj(A), {"stimmung": "x", "gedanke": words(60)}))
    # Dritter Pruefer: Klartext unter MD_MAX, Block-JSON aber ueber der Seitengrenze (& -> &amp;) - 400 vor dem Anlegen, keine halbe
    # Zeile (auch nicht im Papierkorb); ohne die JSON-Grenze kaeme 413 erst beim Speichern
    n3 = cnt()
    g = ("& " * 45000).strip()
    f = fail_of(nap, A, {"stimmung": "x", "gedanke": g})
    ok("Klartext unter MD_MAX, Block-JSON zu gross: 400 vor dem Anlegen, nichts angelegt, Meldung nennt gedanke", len(g) < api_v1.MD_MAX
       and f is not None and f.status == 400 and "gedanke" in f.msg and cnt() == n3, f and (f.status, f.msg, n3, cnt()))
    return dbid


def body_text(nid):
    """Seiteninhalt der Zeile als Klartext wie bei Suche und Vorschau (notes.blocks_text ueber die gespeicherten Blocks)."""
    from saga import notes
    body = pg("SELECT body FROM note WHERE id=?", (nid,))[0][0]
    return notes.blocks_text(json.loads(body).get("blocks", []))


WOERTLICH = ["---", "```python gedanke", "# Titel", "> Zitat", "- Punkt", "1. Punkt", "*x*", "_x_", "[a](https://example.org)", "<b>x</b>",
             "C:\\pfad\\datei \\n \\*", "|a|b|", "Emoji 😀 Tag", "สวัสดีครับ ใช่ไหม", "a & b &amp; &lt;i&gt;", "$$x$$ und $y$",
             "~~~ x ~~~", "*** ___", "for %%i in (*.txt) do echo", "LIKE 'a%%' f6", "50%% und %%", "http://[::1]/a_b", "https://<server>/x", "siehe https://example.org/a_b. Ende",
             "<!-- x -->", "<b>", "&amp;", "&", "$ref:abc $file:x", "[[Wiki]] ![bild](x.png) [^1]", "::: note", "1) Punkt", "#tag @name {a} a=b a+b"]


def part_woertlich():
    """Befund 2 (Pruefer): die volle Fassung der gekuerzten Felder steht WOERTLICH im Seiteninhalt - im gespeicherten Seiteninhalt
    (Blocks), als Klartext gelesen wie bei Suche und Vorschau, steht genau der Originaltext (kein Markdown-Effekt). details bleibt
    absichtlich Markdown, das Lesezeichen Klartext."""
    bind(A, "Erinnerungen (woertlich)")
    norm = lambda x: re.sub(r"\s+", " ", x).strip()  # noqa: E731
    bad = []
    for c in WOERTLICH:
        # Faden allein (sechster, nur in der vollen Fassung) und Gedanke am Anfang und am Ende mit dem Text, Rest ueber der Grenze
        faeden = ["f1", "f2", "f3", "f4", "f5", c]
        gedanke = c + " " + words(60) + " " + c
        st, d = nap(A, {"stimmung": "x", "gedanke": gedanke, "faeden": faeden})
        t_ = body_text(d["id"])
        want = norm("Vollständige Fassung der gekürzten Angaben Offene Fäden " + " ".join(faeden) + " Letzter Gedanke " + gedanke)
        got = norm(t_)
        if got != want:
            bad.append((c, got[:200], want[:200]))
        txt = inhalt(d["id"])
        pr = memory.parse_nap_text(txt)
        if "\\" in txt.replace(c, "") or not pr["gedanke"].startswith(c[:6]):      # Lesezeichen bleibt Klartext (ohne Masken)
            bad.append((c, "Lesezeichen", txt[:200]))
        # Moment allein (sechster, nur in der vollen Fassung)
        mo = [{"text": f"m{i}", "valenz": 0.5} for i in range(5)] + [{"text": c, "valenz": -0.2}]
        st, d = nap(A, {"stimmung": "x", "gedanke": "y", "momente": mo})
        got = norm(body_text(d["id"]))
        nums_ = memory._nap_num(-0.2, "de", True)
        want = norm("Vollständige Fassung der gekürzten Angaben Momente " + " ".join(f"({memory._nap_num(0.5, 'de', True)}) m{i}" for i in range(5))
                    + f" ({nums_}) " + c)
        if got != want:
            bad.append((c, "Moment", got[:200], want[:200]))
    ok(f"volle Fassung woertlich ({len(WOERTLICH)} Faelle: Faden, Gedanke, Moment; Klartext gleich Original)", not bad, bad[:3])
    # Zweiter Pruefer: %%..%% (Obsidian-Kommentar) paart sich ueber Faeden hinweg nicht und nicht zwischen details und voller Fassung
    fd = ["for %%i in (*.txt) do echo", "f2", "f3", "f4", "f5", "LIKE 'a%%' f6"]
    st, d = nap(A, {"stimmung": "x", "gedanke": "y", "faeden": fd})
    ok("%%-Faeden ueber mehrere Felder: Klartext exakt der Originaltext", norm(body_text(d["id"])) == norm(
        "Vollständige Fassung der gekürzten Angaben Offene Fäden " + " ".join(fd)), body_text(d["id"])[:200])
    st, d = nap(A, {"stimmung": "x", "gedanke": "a %%b " + words(60) + " c%% d", "details": "vorher %%x nachher"})
    got = norm(body_text(d["id"]))
    ok("%% in details und in der vollen Fassung zugleich: nichts paart sich ueber die Grenze", "vorher %%x nachher" in got
       and "a %%b wort000" in got and "c%% d" in got, got[:300])
    # Stimmung und Ort: ebenfalls woertlich
    st, d = nap(A, {"stimmung": "---" + "x" * 45, "gedanke": "y", "ort": "# " + words(30)})
    got = norm(body_text(d["id"]))
    ok("Stimmung und Ort woertlich", d.get("gekuerzt") == ["stimmung", "ort"] and "---" + "x" * 45 in got and "# wort000" in got, (d, got[:200]))
    # details bleibt Markdown (Ueberschrift als Block), die volle Fassung danach als Text
    st, d = nap(A, {"stimmung": "x", "gedanke": words(60), "details": "# Titel\n\n*fett* und [a](https://example.org)"})
    blocks = json.loads(pg("SELECT body FROM note WHERE id=?", (d["id"],))[0][0])["blocks"]
    ok("details bleibt Markdown (Ueberschrift, Formatierung, Verweis)", blocks[0]["type"] == "header" and "<i>fett</i>" in blocks[1]["data"]["text"]
       and 'href="https://example.org"' in blocks[1]["data"]["text"], blocks[:2])
    ok("volle Fassung im selben Seiteninhalt woertlich", words(60) in body_text(d["id"]))


S = {}


def part_sprachen():
    """Gekuerzte Lesezeichen: parse_nap_text und Verdichten in allen 5 Sprachen."""
    f = memory.nap_fields({"stimmung": words(12, "stim"), "gedanke": words(60), "ort": words(30), "faeden": [words(40), "kurzer Faden", words(40, "x")],
                           "valenz": 0.4, "erregung": 0.6, "momente": [{"text": words(40, "mm"), "valenz": -0.7, "erregung": 0.9}, {"text": "klein", "valenz": 0.2}]})
    for lang in LANGS:
        g, gk = memory.nap_fit(f, lang)
        pr = memory.parse_nap_text(memory.nap_text(g, lang))
        ok(f"parse_nap_text {lang}: gekuerzte Felder werden als Stimmung/Ort/Faeden/Momente/Gedanke erkannt",
           gk == ["stimmung", "ort", "faeden", "momente", "gedanke"] and pr["stimmung"].startswith(g["stimmung"]) and pr["ort"] == g["ort"]
           and pr["faeden"] == g["faeden"] and pr["gedanke"] == g["gedanke"] and [m["text"] for m in pr["momente"]] == [m["text"] for m in g["momente"]]
           and pr["gedanke"].endswith("…") and pr["faeden"][0].endswith("…"), (gk, pr))
    # Gesamtgrenze in allen Sprachen (laengere Beschriftungen)
    voll = memory.nap_fields({"stimmung": "s" * 40, "gedanke": "g" * 240, "ort": "o" * 100, "faeden": ["f" * 130] * 5, "valenz": -1, "erregung": 1,
                              "momente": [{"text": "m" * 160, "valenz": -1, "erregung": 1}] * 5})
    for lang in LANGS:
        g, gk = memory.nap_fit(voll, lang)
        b, t_ = memory.nap_text(dict(g, momente=[]), lang), memory.nap_text(g, lang)
        ok(f"Gesamtgrenze {lang}: Basis <= 1200 / <= 10 Zeilen, gesamt <= 2000", len(b) <= 1200 and b.count("\n") + 1 <= 10 and len(t_) <= 2000, (len(b), len(t_), gk))
    # Verdichten: condense_text liest nur das Lesezeichen
    for lang in LANGS:
        g, _ = memory.nap_fit(f, lang)
        parts = [memory.parse_nap_text(memory.nap_text(g, lang))] * 2
        out = memory.condense_text(parts, [1, 2], "2026-12-01", lang)
        ok(f"condense_text {lang}: gekuerzte Faeden/Momente erscheinen, Text <= 2000", g["faeden"][0] in out and g["faeden"][1] in out
           and g["momente"][0]["text"] in out and len(out) <= 2000, out[:300])


def part_verdichten():
    uid = f"gn-cara-{SUF}"
    auth.create_user(uid, "Gn-Pass-12345", uid)
    score_.set_user_lang(uid, "de")
    S["cara"] = uid
    dbid = bind(uid)
    day = datetime.now(score_.TZ).date() - timedelta(days=2)
    base = datetime(day.year, day.month, day.day, 10, 0, tzinfo=score_.TZ).timestamp()
    ids = []
    for i in range(3):
        a = {"stimmung": f"t{i}", "gedanke": f"g{i} " + words(60), "faeden": [f"Faden{i} " + words(50)], "details": f"Zusatz{i} Zyklopenfrosch{i}"}
        ids.append(nap(uid, a)[1]["id"])
        pg("UPDATE note SET created=? WHERE id=?", (base + i * 600, ids[-1]))
    nap(uid, {"stimmung": "heute", "gedanke": "heute eins"})           # verdichtet die frueheren Tage
    sm = pg("SELECT id, props FROM note WHERE parent_id=? AND title=?", (dbid, f"Tageszusammenfassung {day.isoformat()}"))
    txt = next((v for v in json.loads(sm[0][1]).values() if isinstance(v, str) and "Tageszusammenfassung" in v), "") if sm else ""
    ok("Verdichten: Tageszusammenfassung entstanden, enthaelt die gekuerzten Faeden (…)", bool(sm) and "…" in txt and "Faden0" in txt, txt[:300])
    ok("Zusammenfassung ohne Seiteninhalt der Originale", bool(sm) and seite(sm[0][0], uid) == "" and "Zyklopenfrosch" not in txt, txt[:200])
    arch = pg("SELECT id FROM note WHERE id = ANY(?) AND archived IS NOT NULL", (ids,))
    ok("Originale archiviert (nicht geloescht)", len(arch) >= 1, arch)
    ok("archiviertes Original behaelt den Seiteninhalt (volle Fassung + details)",
       all("Zyklopenfrosch" in seite(r[0], uid) and "Vollständige Fassung" in seite(r[0], uid) and words(50) in seite(r[0], uid) for r in arch),
       [seite(r[0], uid)[:100] for r in arch])


def part_zweites_konto():
    dbb = bind(B, "Erinnerungen B")
    sid = S["det_id"]
    ok("zweites Konto: Seiteninhalt nicht lesbar (_details_of)", memory._details_of(B, [sid]) == {})
    f = fail_of(api_v1.page_read, tok_obj(B), sid)
    ok("zweites Konto: page_read der Zeile -> Fehler (404/403)", f is not None and f.status in (403, 404), f and (f.status, f.msg))
    st, d = nap(B, {"stimmung": "x", "gedanke": "y", "details": "Nur fuer Bert"})
    ok("zweites Konto: eigenes Nickerchen mit details, Konto A sieht es nicht", st == 201 and seite(d["id"], A) == "" and "Nur fuer Bert" in seite(d["id"], B))
    f = fail_of(api_v1.page_read, tok_obj(A), d["id"])
    ok("Konto A kommt an Berts Zeile nicht heran", f is not None and f.status in (403, 404), f and (f.status, f.msg))
    return dbb


def part_wake():
    uid = f"gn-dora-{SUF}"
    auth.create_user(uid, "Gn-Pass-12345", uid)
    score_.set_user_lang(uid, "de")
    S["dora"] = uid
    bind(uid)
    st, d = nap(uid, {"stimmung": "ruhig", "gedanke": "Ohne Seiteninhalt."})
    w = memory.wake(uid, tok_obj(uid))
    ok("wake ohne Seiteninhalt: schnappschuss nur mit den alten Schluesseln (byteweise wie vorher)",
       list(w["schnappschuss"]) == ["id", "titel", "inhalt", "valenz", "erregung", "datum"], list(w["schnappschuss"]))
    ok("wake ohne Seiteninhalt: kein Hinweis im JSON", "get_page" not in json.dumps(w, ensure_ascii=False), w["schnappschuss"])
    time.sleep(1.1)
    st, d2 = nap(uid, {"stimmung": "ruhig", "gedanke": "Mit Zusatz.", "details": "Geheim-Zyklopenfrosch lang erzaehlt."})
    w = memory.wake(uid, tok_obj(uid))
    ok("wake mit Seiteninhalt: Hinweis 'mehr mit get_page(id)', id stimmt", w["schnappschuss"]["id"] == d2["id"]
       and w["schnappschuss"]["mehr"] == f"Mehr Inhalt auf der Seite: get_page({d2['id']}).", w["schnappschuss"])
    ok("wake: Seiteninhalt selbst wird nicht geladen (nicht im JSON)", "Zyklopenfrosch" not in json.dumps(w, ensure_ascii=False))
    score_.set_user_lang(uid, "en")
    w = memory.wake(uid, tok_obj(uid))
    ok("wake: Hinweis in der Kontosprache (en)", w["schnappschuss"]["mehr"] == f"More on the page: get_page({d2['id']}).", w["schnappschuss"])
    score_.set_user_lang(uid, "de")
    kern = {"title": "Kern", "markdown": "Ich bin."}
    kc = memory.core_context(kern, w)
    ok("Hook-Kontext (core_context): kein Seiteninhalt, kein Hinweis", "Zyklopenfrosch" not in kc and "get_page" not in kc, kc[:300])
    # recall ohne direkte Frage findet den Seiteninhalt nicht
    for q in ("Zyklopenfrosch", "Geheim-Zyklopenfrosch lang erzaehlt", "Ohne Seiteninhalt Mit Zusatz"):
        r = memory.recall(uid, q, count=False, voll=True)
        ok(f"recall '{q}' ohne direkte Frage: Schnappschuss nicht unter den Treffern, kein Seiteninhalt", d2["id"] not in [x["id"] for x in r.get("treffer", [])]
           and "Zyklopenfrosch" not in json.dumps(r, ensure_ascii=False), json.dumps(r, ensure_ascii=False)[:300])
    # remember: Schnappschuss ist kein aehnlich-Treffer
    st, rm = memory.remember(uid, {"titel": "Zyklopenfrosch Notiz", "inhalt": "Geheim-Zyklopenfrosch lang erzaehlt."}, tok_obj(uid), "MCP")
    ok("remember: Schnappschuss mit gleichem Seiteninhalt nie als aehnlich/Nachbar", d2["id"] not in [x.get("id") for x in rm.get("aehnlich", []) if isinstance(x, dict)], rm.get("aehnlich"))
    r = memory.recall(uid, "Nickerchen Zyklopenfrosch", count=False, voll=True, allow_snaps=True)
    ok("recall mit direkter Frage (Nickerchen, MCP): kein Fehler", isinstance(r, dict))


def part_gleich():
    """Innerhalb der Grenzen und ohne details: Antwort und gespeicherte Zeile byteweise wie vor 3730 (Vorlage)."""
    dump = []
    for lang in LANGS:
        uid = f"gn-{lang}-{SUF}"
        auth.create_user(uid, "Gn-Pass-12345", uid)
        score_.set_user_lang(uid, lang)
        S.setdefault("gl", []).append(uid)
        dbid = bind(uid)
        sch = json.loads(pg("SELECT schema FROM note WHERE id=?", (dbid,))[0][0])
        names = {p["id"]: p["name"] for p in sch["props"]}
        opts = {o["id"]: o["name"] for p in sch["props"] for o in p.get("options", [])}
        calls = [("alle Felder", {"stimmung": "neugierig", "gedanke": "Morgen zuerst die Vektoren.", "valenz": 0.4, "erregung": 0.6,
                                  "faeden": ["Migration 43 prüfen", "Gold neu erzeugen"], "ort": "Saga – Gedächtnis Stufe 3", "projekt": "saga"}),
                 ("minimal", {"stimmung": "x", "gedanke": "y"}),
                 ("emotional ohne Momente (Hinweis)", {"stimmung": "aufgewuehlt", "gedanke": "Viel los.", "valenz": -0.8, "erregung": 0.9}),
                 ("Momente", {"stimmung": "froh", "gedanke": "Gut.", "faeden": ["eins"], "momente": [
                     {"text": "Der Test lief endlich durch.", "valenz": 0.8, "erregung": 0.6}, {"text": "Knapp gerettet.", "valenz": -0.7}]}),
                 ("Momente als JSON-Text", {"stimmung": "x", "gedanke": "y", "momente": json.dumps([{"text": "als Text", "valenz": -0.4}])}),
                 ("Grenzen genau", {"stimmung": "s" * 40, "gedanke": "g" * 240, "ort": "o" * 100, "faeden": ["f" * 130] * 5, "valenz": 1, "erregung": 1}),
                 ("5 Momente genau", {"stimmung": "x", "gedanke": "y", "momente": [{"text": "m" * 160, "valenz": -1, "erregung": 1}] * 5}),
                 ("Leerraum", {"stimmung": "  a \n b ", "gedanke": " c\td ", "faeden": [" ", " e  f "], "ort": "  "})]
        for name, a in calls:
            st, d = nap(uid, a)
            row = pg("SELECT title, props, body, format FROM note WHERE id=?", (d["id"],))[0]
            props = {names.get(k, k): (opts.get(v, v) if isinstance(v, str) else v) for k, v in json.loads(row[1]).items()}
            if "Datum" in props:
                props["Datum"] = "<heute>"
            mask = lambda s: re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d", "<zeit>", s)  # noqa: E731
            dump.append({"lang": lang, "name": name, "status": st, "antwort": {k: (mask(v) if k == "titel" else v) for k, v in d.items() if k != "id"},
                         "titel": mask(row[0]), "props": props, "body": row[2], "format": row[3]})
    txt = json.dumps(dump, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    wr = os.environ.get("NAP_GLEICH_WRITE")
    if wr:
        with open(wr, "w", encoding="utf-8") as f:
            f.write(txt)
        print("Vorlage geschrieben:", wr, len(dump), "Aufrufe", flush=True)
        return
    with open(os.path.join(HERE, "vectors", "memory_nap_gleich.json"), encoding="utf-8") as f:
        want = f.read()
    ok(f"byteweise wie vorher: {len(dump)} Aufrufe in 5 Sprachen (Antwort-JSON und gespeicherte Zeile) == Vorlage", txt == want,
       next(((a["lang"], a["name"], a, b) for a, b in zip(dump, json.loads(want)) if a != b), "Laenge/Reihenfolge"))
    ok("Vorlage: keine Antwort hat 'gekuerzt', keine Zeile Seiteninhalt (ausser leer)", all("gekuerzt" not in x["antwort"] for x in dump)
       and all(not x["body"] or x["body"] in ("", '{"blocks": []}', '{"blocks":[]}') for x in dump), [x["body"] for x in dump][:3])


def part_zone():
    """2617: "Datum" des Schnappschusses in der Konto-Zeitzone (wie der Titel), nicht in der des Servers."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    hier = datetime.now(memory.TZ).date()
    zone = next(z for z in (ZoneInfo("Pacific/Kiritimati"), ZoneInfo("Etc/GMT+12")) if datetime.now(z).date() != hier)
    alt = memory._acct
    memory._acct = lambda c, uid: ("de", zone)
    try:
        st, d = nap(A, {"stimmung": "x", "gedanke": "Zeitzone"})
    finally:
        memory._acct = alt
    title, props = pg("SELECT title, props FROM note WHERE id=?", (d["id"],))[0]
    tag = str(datetime.now(zone).date())
    ok("Zeitzone: Titel und Datum nennen denselben Tag (Konto)", st == 201 and tag in title and tag in json.dumps(json.loads(props))
       and str(hier) not in json.dumps(json.loads(props)), (title, props, tag))


def part_zeit():
    """"Datum" und Titel aus einer Zeitabfrage; remember nimmt als Standard den Tag der Konto-Zeitzone."""
    import time as echt
    from datetime import datetime
    from zoneinfo import ZoneInfo
    fest = echt.time() - 10 * 86400

    class Uhr:
        def __getattr__(self, n):
            return getattr(echt, n)

        def time(self):
            return fest
    memory.time = Uhr()
    try:
        st, d = nap(A, {"stimmung": "x", "gedanke": "eine Zeit"})
    finally:
        memory.time = echt
    title, props = pg("SELECT title, props FROM note WHERE id=?", (d["id"],))[0]
    with db.connect() as c:
        konto = memory._acct(c, A)[1]
    tag = datetime.fromtimestamp(fest, konto).date().isoformat()
    ok("Nickerchen: Datum und Titel aus derselben Zeitabfrage", st == 201 and tag in title and tag in props, (title, props, tag))
    hier = datetime.now(memory.TZ).date()
    zone = next(z for z in (ZoneInfo("Pacific/Kiritimati"), ZoneInfo("Etc/GMT+12")) if datetime.now(z).date() != hier)
    alt = memory._acct
    memory._acct = lambda c, uid: ("de", zone)
    try:
        st, d = memory.remember(A, {"titel": "Zeitzonen-Probe", "inhalt": "Standard-Datum", "art": "Fakt", "wichtigkeit": 3}, tok_obj(A))
    finally:
        memory._acct = alt
    props = pg("SELECT props FROM note WHERE id=?", (d["id"],))[0][0]
    ok("remember: Standard-Datum in der Konto-Zeitzone", st == 201 and str(datetime.now(zone).date()) in props
       and str(hier) not in props, (d, props))


def cleanup():
    from saga.userdata import delete_user_data
    for u in (A, B, S.get("cara"), S.get("dora"), *S.get("gl", [])):
        if u and auth.get_user(u):
            delete_user_data(u, drop_user=True)


def main():
    try:
        for u in (A, B):
            auth.create_user(u, "Gn-Pass-12345", u)
        score_.set_user_lang(A, "de")
        score_.set_user_lang(B, "de")
        parts = [part_gleich] if os.environ.get("NAP_GLEICH_WRITE") else [part_gekuerzt, part_woertlich, part_sprachen, part_verdichten, part_zweites_konto, part_wake, part_zone, part_zeit, part_gleich]
        for p in parts:
            try:
                p()
            except Exception as ex:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                ok(f"{p.__name__}: Ausnahme {type(ex).__name__}: {ex}", False)
    finally:
        try:
            cleanup()
        except Exception as ex:  # noqa: BLE001
            print("Aufraeumen:", ex)
    print(f"\nGedaechtnis-Nickerchen {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
