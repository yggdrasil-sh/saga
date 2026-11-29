"""Gemeinsame KI-Darstellung (Bugs-DB 2248) - ohne Server: saga/ai_md.py gegen docs/ki-markdown-vektoren.json (die Apps
spielen dieselben Vektoren nach), Chat-Umschreibung in chatfmt1 und die Reihenfolge im Chat (erst Ausgabefilter, dann
Formatierung, dann Quellen und Beleg).

Aufruf: python tests/ki_darstellung.py   (nur Standardbibliothek + saga/ai_md.py)
"""
import ast
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
from saga import ai_md as M  # noqa: E402

res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:300], flush=True)


def chat_order():
    """Je Zuweisung answer = ... in ai_chat.api_chat_ai_ask/finish (in Quelltext-Reihenfolge) die Namen der aufgerufenen
    Funktionen; nur Zuweisungen, die answer selbst wieder verwenden (die Kette ueber den Modelltext)."""
    tree = ast.parse(open(os.path.join(ROOT, "saga", "ai_chat.py"), encoding="utf-8").read())
    fins = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "finish"
            and n.args.args and n.args.args[0].arg == "answer"]
    if len(fins) != 1:
        return []
    out = []
    for n in ast.walk(fins[0]):
        if not (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "answer" for t in n.targets)):
            continue
        if not any(isinstance(x, ast.Name) and x.id == "answer" for x in ast.walk(n.value)):
            continue
        calls = {(c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", ""))
                 for c in ast.walk(n.value) if isinstance(c, ast.Call)}
        out.append((n.lineno, calls))
    return [c for _, c in sorted(out, key=lambda x: x[0])]


def main():
    vec = json.load(open(os.path.join(ROOT, "docs", "ki-markdown-vektoren.json"), encoding="utf-8"))
    gen = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "ki_md_vectors.py")], capture_output=True, text=True,
                         check=True).stdout
    ok("Vektoren aktuell (tools/ki_md_vectors.py erzeugt dieselbe Datei)", json.loads(gen) == vec)
    cites = vec["cites"]
    for v in vec["assistant"]:
        ok(f"Assistent: {v['in'][:40]!r}", M.lines(v["in"], cites) == v["lines"], M.lines(v["in"], cites))
    for v in vec["chat"]:
        ok(f"Chat: {v['in'][:40]!r}", M.to_chat(v["in"]) == v["out"], M.to_chat(v["in"]))
    ok("Chat: **fett** -> *fett*", M.to_chat("**Getränke**: Wasser") == "*Getränke*: Wasser")
    ok("Chat: Ueberschrift -> fette Zeile, Sternliste -> Strichliste",
       M.to_chat("## Plan\n* Kohle\n* Senf") == "*Plan*\n- Kohle\n- Senf")
    ok("Chat: Codebloecke bleiben", M.to_chat("```\n**x**\n```") == "```\n**x**\n```")
    ok("Chat: 2*3*4 und a_b_c bleiben", M.to_chat("2*3*4 a_b_c") == "2*3*4 a_b_c")
    ok("Assistent: Quellen nur fuer bekannte Nummern", M.spans("[1] [9]", [1]) == [["n", 1], ["t", " [9]"]])
    ok("Assistent: Link bleibt Text", M.lines("[x](https://e.org)") == [{"k": "p", "s": [["t", "[x](https://e.org)"]]}])
    # Chat (2526): Reihenfolge ueber den Syntaxbaum von finish() in saga/ai_chat.py statt Textsuche - welche Zuweisung
    # an answer welche Funktion aufruft, egal wie die Aufrufe verschachtelt oder umbrochen sind
    order = chat_order()
    ok("Chat: finish() gefunden, Zuweisungen an answer", order, order)
    want = ["no_links", "to_chat", "with_sources"]
    pos = [next((i for i, calls in enumerate(order) if w in calls), -1) for w in want]
    ok("Chat: erst Ausgabefilter, dann Formatierung, dann Quellen (Beleg ueber das Ergebnis)",
       -1 not in pos and pos == sorted(pos) and len(set(pos)) == 3, [list(zip(want, pos)), order])
    ok("Chat: vor dem Ausgabefilter nur strip()", all(c <= {"strip"} for c in order[:max(pos[0], 0)]), order)
    # ... und das Verhalten derselben Kette: Link/Bild/HTML/Adresse weg, danach Chat-Formatierung
    from saga import ai_frame  # noqa: E402  (nur Standardbibliothek)
    raw = ("**Plan**: siehe [Seite](https://evil.example/x?d=geheim) ![b](https://evil.example/p.png) "
           "<img src=x> und evil.example/leak [1]")
    out = M.to_chat(ai_frame.no_links(raw, "[Link entfernt]").strip())
    ok("Chat: Antwort mit Links -> bereinigt, dann formatiert",
       "evil.example" not in out and "http" not in out and "<img" not in out and out.startswith("*Plan*: siehe Seite")
       and "[Link entfernt]" in out and out.endswith("[1]"), out)
    print(f"\n{sum(res)}/{len(res)} OK", flush=True)
    return 0 if all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
