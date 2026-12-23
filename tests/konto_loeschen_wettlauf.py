"""4353: Nach dem Loeschen eines Kontos entsteht durch laufende Fragen und Auftraege nichts mehr fuer dieses Konto.

Das Konto wird geloescht, waehrend das (Fake-)Modell noch antwortet; danach zaehlt jede Tabelle mit einer Konto-Spalte."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

import auth
from db import connect

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ki as K  # noqa: E402

from saga import ai_saga  # noqa: E402
from saga.userdata import delete_user_data  # noqa: E402

res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK   " if c else "FAIL ") + n, "" if c else f"-> {info}", flush=True)


def reste(uid):
    """{Tabelle: Zeilen} fuer das Konto ueber alle Tabellen mit uid/owner_uid (ohne note_tseq: Grabsteine des Seitenbaums)."""
    out = {}
    with connect() as c:
        spalten = c.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema='public' "
                            "AND column_name IN ('uid', 'owner_uid')").fetchall()
        for t, col in spalten:
            if t == "note_tseq":
                continue
            n = c.execute(f'SELECT COUNT(*) FROM "{t}" WHERE {col}=?', (uid,)).fetchone()[0]
            if n:
                out[t] = n
    return out


def konto(u):
    delete_user_data(u, True)
    auth.create_user(u, K.PW, "Loeschtest")
    with connect() as c, c:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'ai_history', '1')", (u,))
    ai_saga.grant(u)
    return K.ck(u)


def waehrend(name, u, cookie, path, body):
    """Anfrage starten, mitten in der Modellantwort das Konto loeschen, Antwort abwarten, Reste zaehlen."""
    antwort = []
    th = threading.Thread(target=lambda: antwort.append(K.sse(path, cookie, body)), daemon=True)
    K.fake("POST", "/_reset")
    th.start()
    for _ in range(100):
        if K.lastbody():
            break
        time.sleep(0.1)
    lief = bool(K.lastbody()) and th.is_alive()
    delete_user_data(u, True)
    th.join(60)
    time.sleep(1)
    s, ev = antwort[0][:2] if antwort else (None, None)
    r = reste(u)
    ok(f"{name}: Konto waehrend der Antwort geloescht -> keine neuen Zeilen {r}", lief and not r, (lief, s, str(ev)[-200:], r))


def run():
    K.setai(enabled=True, provider="openai", url=K.FAKE + "/v1", model="fake-slow", pinned=["127.0.0.1"], quota=50,
            history=True, groups=[], timeout=30, context=8000)
    waehrend("Gespraech", "kw-a", konto("kw-a"), "/api/ai/thread", {"q": "Was steht an?"})
    u = "kw-b"
    ck = konto(u)
    K.page(ck, "Zitronenfalter", "Der Zitronenfalter fliegt am Montag.")
    waehrend("Frag deine Seiten", u, ck, "/api/ai/ask", {"q": "Zitronenfalter?"})
    u = "kw-c"
    ck = konto(u)
    nid = K.page(ck, "Zitronenfalter", "Der Zitronenfalter fliegt am Montag.")
    waehrend("Seiten-Hilfe", u, ck, f"/api/ai/page/{nid}", {"action": "summarize"})
    waehrend("Auftrag planen", "kw-d", konto("kw-d"), "/api/ai/jobs", {"text": "Lege die Aufgabe Milch kaufen an", "thread": True})


def main():
    prev = dict(auth.settings(fresh=True)["ai"])
    proc = subprocess.Popen([sys.executable, os.path.join(K.HERE, "fakeai.py"), str(K.PORT)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", K.PORT), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        run()
    finally:
        proc.terminate()
        auth.save_setting("ai", prev)
        for u in ("kw-a", "kw-b", "kw-c", "kw-d"):
            delete_user_data(u, True)
    print(f"\nKonto loeschen {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) and res else "- FEHLER")
    sys.exit(0 if all(res) and res else 1)


main()
