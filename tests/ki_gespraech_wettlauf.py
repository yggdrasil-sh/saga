"""4353: gleichzeitiges Leeren, "Alles loeschen", Verlauf aus, Aufraeumen und Fragen - keine Verklemmung, kein Fehler."""
import os
import sys
import threading
import time
from collections import Counter

import auth
from db import connect

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ki as K  # noqa: E402

from saga import ai, ai_saga  # noqa: E402
from saga.userdata import delete_user_data  # noqa: E402

U = "kgw-a"
DAUER = float(os.environ.get("KGW_SEKUNDEN", "20"))
res, fehler, laeufe = [], Counter(), Counter()


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK   " if c else "FAIL ") + n, "" if c else f"-> {info}", flush=True)


def fragen():
    mine = ai_saga.add_turn(U, "me", "Frage", at=time.time() - 0.001)
    ai_saga.add_turn(U, "ai", "Antwort", zug="answer")
    ai_saga.turn_failed(U, mine, "Frage", 0.0)
    ai._save_history(U, "Frage", "Antwort", [], {})       # "Frag deine Seiten": Verlauf aus und "Alles loeschen" raeumen beide hier


def verlauf_aus_einstellungen():
    for an in (False, True):
        s = K.req("PUT", "/api/ai/settings", K.ck(U), {"history": an})[0]
        if s != 200:
            raise RuntimeError(f"HTTP {s}")


def leeren():
    s = K.req("DELETE", "/api/ai/thread", K.ck(U))[0]
    if s != 200:
        raise RuntimeError(f"HTTP {s}")


def verlauf_aus():
    with connect() as c, c:
        ai_saga._set_history(c, U, False)
    with connect() as c, c:
        ai_saga._set_history(c, U, True)


def runde(name, tue, bis, pause=0.0):
    while time.time() < bis:
        try:
            tue()
            laeufe[name] += 1
        except ai_saga.DayFull:                      # Grenze je 24 h: zuruecksetzen, weiter messen
            with connect() as c, c:
                c.execute("DELETE FROM user_kv WHERE uid=? AND k='ai_asks'", (U,))
        except Exception as ex:  # noqa: BLE001 - genau das wird gezaehlt
            fehler[f"{name}: {type(ex).__name__}: {' | '.join(str(ex).splitlines())[:400]}"] += 1
        time.sleep(pause)


def main():
    delete_user_data(U, True)
    auth.create_user(U, K.PW, "Wettlauf")
    prev = dict(auth.settings(fresh=True)["ai"])
    K.setai(enabled=True, provider="openai", url=K.FAKE + "/v1", model="fake", pinned=["127.0.0.1"], quota=0, history=True, groups=[])
    alt_max, ai_saga.TURNS_MAX = ai_saga.TURNS_MAX, 6            # auch das Verdraengen alter Zuege laeuft mit
    try:
        with connect() as c, c:
            c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'ai_history', '1')", (U,))
        ai_saga.grant(U)
        bis = time.time() + DAUER
        jobs = [("Frage", fragen, 0)] * 6 + [("Leeren", leeren, 0.01), ("Leeren2", leeren, 0.013),
                                             ("Alles loeschen", lambda: ai_saga.delete_all(U), 0.017),
                                             ("Verlauf aus", verlauf_aus, 0.02),
                                             ("Verlauf aus (Einstellungen)", verlauf_aus_einstellungen, 0.015),
                                             ("Alles loeschen2", lambda: ai_saga.delete_all(U), 0.011),
                                             ("Aufraeumen", lambda: ai_saga.cleanup(time.time() + 25 * 3600), 0.03)]
        th = [threading.Thread(target=runde, args=(n, f, bis, p)) for n, f, p in jobs]
        for x in th:
            x.start()
        for x in th:
            x.join()
    finally:
        ai_saga.TURNS_MAX = alt_max
        auth.save_setting("ai", prev)
        delete_user_data(U, True)
    print("Laeufe:", dict(laeufe), flush=True)
    for k, v in fehler.most_common():
        print(f"  {v}x {k}", flush=True)
    ok(f"keine Fehler bei {sum(laeufe.values())} gleichzeitigen Vorgaengen", not fehler and laeufe["Frage"] > 20,
       (sum(fehler.values()), dict(laeufe)))
    print(f"\nGespraech {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if all(res) else 1)


main()
