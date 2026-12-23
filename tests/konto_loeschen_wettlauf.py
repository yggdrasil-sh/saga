"""4353: Nach dem Loeschen eines Kontos entsteht durch laufende Fragen und Auftraege nichts mehr fuer dieses Konto.

Das Konto wird geloescht, waehrend das (Fake-)Modell noch antwortet; danach zaehlt jede Tabelle mit einer Konto-Spalte."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from datetime import time as dtime

import auth
from db import connect

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ki as K  # noqa: E402

from saga import actor, ai, ai_saga, ai_units, i18n, jobs  # noqa: E402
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


def gespraech(uid):
    with connect() as c:
        return {t: c.execute(f"SELECT COUNT(*) FROM {t} WHERE uid=?", (uid,)).fetchone()[0] for t in ("ai_turn", "ai_history")}


def waehrend(name, u, cookie, path, body, neu=False):
    """Anfrage starten, mitten in der Modellantwort das Konto loeschen, Antwort abwarten, Reste zaehlen.
    neu: der Name wird sofort wieder vergeben - im neuen Konto darf nichts vom alten stehen."""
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
    if neu:
        konto(u)
    th.join(60)
    time.sleep(1)
    s, ev = antwort[0][:2] if antwort else (None, None)
    if path != "/api/ai/jobs":
        ok(f"{name}: der Strom endet ordentlich", s == 200 and ev and ev[-1][0] in ("done", "error"), (s, str(ev)[-200:]))
    if neu:
        r = gespraech(u)
        ok(f"{name}: Name neu vergeben -> das neue Konto ist leer {r}", lief and not any(r.values()), (lief, s, str(ev)[-200:], r))
        return
    r = reste(u)
    ok(f"{name}: Konto waehrend der Antwort geloescht -> keine neuen Zeilen {r}", lief and not r, (lief, s, str(ev)[-200:], r))


SPERRE = 4353                                     # saga.core.KONTO_SPERRE: Loeschen exklusiv, Schreiber geteilt


def laeuft_gerade_das_loeschen():
    """Waehrend das Loeschen laeuft (exklusive Sperre gehalten), legt kein Schreiber etwas an."""
    u = "kw-e"
    konto(u)
    with connect() as c, c:
        c.execute("DELETE FROM user_kv WHERE uid=?", (u,))
        c.execute("DELETE FROM ai_consent WHERE uid=?", (u,))
    jid = jobs.create(u, "ai", title="x", steps=[{"tool": "create_task", "klass": "own", "undo_class": "undo", "args": {"text": "x"}}])
    with connect() as c, c:
        c.execute("UPDATE job SET state='laeuft' WHERE id=?", (jid,))
        c.execute("UPDATE job_step SET state='laeuft', idem_key='kw-idem' WHERE job_id=?", (jid,))
    vorher = reste(u)
    with connect() as sperre, sperre:
        sperre.execute("SELECT pg_advisory_xact_lock(?, hashtext(?))", (SPERRE, u))
        n = ai_saga.add_turn(u, "me", "Frage", at=time.time())
        ai._take_quota(u, 5)
        ai_units.reserve(u, "ask", 10)
        ai_units.measure(u, "stt", 5)
        a = actor.Actor("service", "svc:kollegin", on_behalf_of=u, job_id=jid, step=0, idem="kw-idem", attempt="kw")
        name = next(iter(jobs.STAMP_TARGETS))
        try:
            with connect() as c, c:
                jobs._stamp(c, name, a, {jobs.STAMP_TARGETS[name][1]: 4353001})
            schritt = "geschrieben"
        except jobs.StepTaken:
            schritt = "abgelehnt"
    nachher = reste(u)
    with connect() as c:
        wirkung = c.execute("SELECT COUNT(*) FROM job_change WHERE job_id=?", (jid,)).fetchone()[0]
    ok("waehrend des Loeschens: kein Zug, kein Zaehler, keine Einheiten", n is None and nachher == vorher, (n, vorher, nachher))
    ok(f"waehrend des Loeschens: ein laufender Auftragsschritt schreibt nicht ({schritt})", schritt == "abgelehnt" and not wirkung)
    delete_user_data(u, True)


def loeschen_wartet_auf_schreiber():
    u = "kw-f"
    konto(u)
    th = threading.Thread(target=delete_user_data, args=(u, True), daemon=True)
    with connect() as c, c:
        c.execute("SELECT pg_advisory_xact_lock_shared(?, hashtext(?))", (SPERRE, u))
        th.start()
        th.join(3)
        wartet = th.is_alive()
        c.execute("INSERT INTO ai_usage (uid, day, n) VALUES (?, '2031-01-01', 1)", (u,))
    th.join(60)
    r = reste(u)
    ok(f"Loeschen wartet auf einen laufenden Schreiber und nimmt dessen Zeile mit {r}", wartet and not th.is_alive() and not r,
       (wartet, r))


def rueckgabe_und_uebermorgen():
    u = "kw-g"
    konto(u)
    echt_heute, echt_modell = ai._today, ai.stream_metered

    def kaputt(*a, **k):
        raise ai.AIError("Modell aus")

    async def lauf():
        ai._today = lambda: "2031-03-01"
        ai._take_quota(u, 10)
        antwort = ai._respond(u, ai.cfg(), [{"role": "user", "content": "x"}], [], None, 9, quota=10)
        ai._today = lambda: "2031-03-02"                 # Mitternacht liegt zwischen Buchen und Scheitern
        ai._take_quota(u, 10)
        async for _x in antwort.body_iterator:
            pass
    ai.stream_metered = kaputt
    try:
        asyncio.run(lauf())
    finally:
        ai._today, ai.stream_metered = echt_heute, echt_modell
    with connect() as c:
        tage = dict((r[0], r[1]) for r in c.execute("SELECT day, n FROM ai_usage WHERE uid=?", (u,)).fetchall())
    ok(f"Rueckgabe nach Mitternacht trifft den gebuchten Tag {tage}", tage == {"2031-03-01": 0, "2031-03-02": 1}, tage)

    i18n.set_lang("de")
    with connect() as c:
        from saga import tasksrc
        tz = tasksrc._acct_tz(c, u, tasksrc.digest_cfg(c, u))
    heute = datetime.now(tz).date()
    for tage_weiter, wort in ((1, "morgen"), (2, "übermorgen")):
        ziel = datetime.combine(heute + timedelta(days=tage_weiter), dtime(0, 0) if tage_weiter == 2 else dtime(12, 0), tz)
        until = ziel.timestamp() - (20 if tage_weiter == 2 else 0)      # aufgerundet: Mitternacht zu uebermorgen
        text = ai_saga.day_full_text(u, False, until)
        ok(f"Grenze: '{wort}' ({text})", f" {wort} ab" in text)
    delete_user_data(u, True)


def run():
    laeuft_gerade_das_loeschen()
    loeschen_wartet_auf_schreiber()
    rueckgabe_und_uebermorgen()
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
    waehrend("Gespraech, gleicher Name", "kw-h", konto("kw-h"), "/api/ai/thread", {"q": "Was steht an?"}, neu=True)
    u = "kw-i"
    ck = konto(u)
    K.page(ck, "Zitronenfalter", "Der Zitronenfalter fliegt am Montag.")
    waehrend("Frag deine Seiten, gleicher Name", u, ck, "/api/ai/ask", {"q": "Zitronenfalter?"}, neu=True)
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
        for u in ("kw-a", "kw-b", "kw-c", "kw-d", "kw-e", "kw-f", "kw-g", "kw-h", "kw-i"):
            delete_user_data(u, True)
    print(f"\nKonto loeschen {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) and res else "- FEHLER")
    sys.exit(0 if all(res) and res else 1)


main()
