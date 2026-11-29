"""Schreiben auf einer zweiten Verbindung ohne Selbstsperre (Bugs-DB 2638, Muster von 2636): zwei Stellen schreiben mitten
in einer laufenden Anfrage auf einer EIGENEN Verbindung -
  - ai_saga.mark_left_home (aus den ip_checker von KI, Gedaechtnis-Embeddings und Diktat, waehrend die Verbindung zum
    Endpunkt aufgebaut wird): UPDATE setting WHERE k='ai'/'ai_embed'/'ai_stt'
  - federation._home_actor: legt den stabilen Handle in fed_handle an (own_handle).
Hielte eine offene Transaktion (derselben Anfrage oder einer anderen) die Zeile, wartete die zweite Verbindung ewig - im
selben Faden eine Selbstsperre, die Postgres nicht erkennt. Heute gibt es dafuer keinen Aufrufweg (Einstellungen speichern
save_setting/_raw_update kurz und eigen; die Aufrufer von _home_actor lesen nur, und einen eigenen neuen Handle saehe die
Anfrage selbst). Geprueft wird die Absicherung: eine fremde Transaktion haelt die Zeile -> beide Stellen geben nach der
Sperr-Frist (lock_timeout) auf statt zu haengen, die Anfrage geht weiter; ohne Sperre schreiben sie wie bisher.
Haengt etwas (Gegenprobe auf dem alten Stand), loest die Reihe die Sperre nach HANG s selbst und meldet FAIL.
Bugs-DB 2695 (Teil D): own_handle auf einer Verbindung, die zurueckgerollt wird, legt den Handle trotzdem dauerhaft an -
zwei Aufrufe hintereinander ergeben denselben Handle.
Wegwerf-Werte (setting 'ai' wird gesichert und wiederhergestellt, fed_handle nb-*), raeumt auf.
Aufruf (saga-test): umgebung.sh lauf server <slot> nebenverbindung_sperre.py"""
import json, threading, time
from db import connect

FAST, HANG = 5.0, 8.0
UID = "nb-a"
res = []


def ok(n, c, detail=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, flush=True)
    if not c and detail is not None:
        print("     ", str(detail)[:1500], flush=True)


def timed(fn, holder):
    """fn() in einem Faden; -> (sekunden, ergebnis oder Ausnahme, hing). Hing er: Sperre (holder) loesen."""
    out = {}

    def run():
        try:
            out["r"] = fn()
        except BaseException as ex:  # noqa: BLE001 - Ergebnis des Fadens
            out["r"] = ex
    t0 = time.time()
    th = threading.Thread(target=run, daemon=True)
    th.start()
    th.join(HANG)
    hung = th.is_alive()
    if hung:
        print("      haengt - Sperre wird geloest", flush=True)
        holder.rollback()
        th.join(20)
    return time.time() - t0, out.get("r"), hung


def waiting():
    with connect() as c:
        return c.execute("SELECT pid, left(query, 80) FROM pg_stat_activity WHERE datname=current_database() "
                         "AND wait_event_type='Lock' AND pid <> pg_backend_pid()").fetchall()


def lock_timeouts():
    """lock_timeout aller Verbindungen im Pool (alle gleichzeitig ausgeliehen) - SET LOCAL darf an keiner haengen bleiben."""
    import db
    from contextlib import ExitStack
    n = max(1, db.pool().get_stats().get("pool_size", 1))
    with ExitStack() as st:
        cs = [st.enter_context(connect()) for _ in range(n)]
        return {c.execute("SHOW lock_timeout").fetchone()[0] for c in cs}


def setting_ai():
    with connect() as c:
        r = c.execute("SELECT v FROM setting WHERE k='ai'").fetchone()
    return r[0] if r else None


def put_ai(v):
    with connect() as c, c:
        if v is None:
            c.execute("DELETE FROM setting WHERE k='ai'")
        else:
            c.execute("INSERT OR REPLACE INTO setting (k, v) VALUES ('ai', ?)", (v,))


def part_a():
    """mark_left_home: die gespeicherte KI-Einstellung (Name im Heimnetz festgehalten) ist gesperrt."""
    from saga import ai_saga
    cfg = {"enabled": False, "url": "http://ki.test:11434", "model": "m", "pinned": ["10.78.0.5"]}
    put_ai(json.dumps(cfg))
    with connect() as h:
        h.execute("UPDATE setting SET v=v WHERE k='ai'")       # offene Transaktion haelt die Zeile
        sec, r, hung = timed(lambda: ai_saga.mark_left_home(dict(cfg), "203.0.113.9"), h)
        ok(f"A1: mark_left_home gibt bei gesperrter Einstellung nach {sec:.1f} s auf (< {FAST:.0f} s, Sperr-Frist)",
           not hung and sec < FAST and r is None, (sec, repr(r)))
        h.rollback()
    st = json.loads(setting_ai() or "{}")
    ok("A2: dabei nichts markiert", "left_home" not in st, st)
    ok("A3: niemand wartet mehr auf eine Sperre", not waiting(), waiting())
    sec, r, hung = timed(lambda: ai_saga.mark_left_home(dict(cfg), "203.0.113.9"), None)
    st = json.loads(setting_ai() or "{}")
    ok("A4: ohne Sperre markiert wie bisher (left_home mit der oeffentlichen IP)",
       not hung and (st.get("left_home") or {}).get("ip") == "203.0.113.9", (sec, repr(r), st))


def part_b():
    """_home_actor: eine andere Transaktion legt gerade den Handle desselben Kontos an (noch nicht bestaetigt)."""
    from saga import federation as F
    keep = F.peer_by, F.fed_name, F.caps_of
    F.peer_by = lambda c, col, v: {"id": v, "status": "active", "caps": ["rename"], "host": "b.test"}
    F.fed_name = lambda c, uid, p=None, pseudo=True: "nbname"
    F.caps_of = lambda p: {"rename"}
    try:
        with connect() as h:
            h.execute("INSERT INTO fed_handle (uid, handle, created) VALUES (?,?,?)", (UID, "~nbnbnbnbnbnbnbnb", time.time()))

            def actor():
                with connect() as c:                         # wie die Aufrufer: nur lesend
                    return F._home_actor(c, UID, 1)
            sec, r, hung = timed(actor, h)
            ok(f"B1: _home_actor gibt bei gesperrtem Handle nach {sec:.1f} s auf (< {FAST:.0f} s, Sperr-Frist)",
               not hung and sec < FAST and isinstance(r, dict), (sec, repr(r)))
            ok("B2: die Anfrage geht mit dem Namen weiter (ohne Handle)",
               isinstance(r, dict) and r.get("name") == "nbname" and "handle" not in r, r)
            h.rollback()
        ok("B3: niemand wartet mehr auf eine Sperre", not waiting(), waiting())
        with connect() as c:
            r = F._home_actor(c, UID, 1)
        ok("B4: ohne Sperre: Handle angelegt und mitgeschickt", isinstance(r.get("handle"), str) and r["handle"].startswith("~"), r)
        with connect() as c:
            row = c.execute("SELECT handle FROM fed_handle WHERE uid=?", (UID,)).fetchone()
        ok("B5: Handle gespeichert (eigene Transaktion)", row and row[0] == r.get("handle"), (row, r))
    finally:
        F.peer_by, F.fed_name, F.caps_of = keep


def part_d():
    """own_handle in einer nur lesenden, zurueckgerollten Anfrage (wie fed_chat.open_remote_page_chat, _home_actor)."""
    from saga import federation as F
    uid = "nb-d"
    with connect() as c:
        h1 = F.own_handle(c, uid)
        c.rollback()
    with connect() as c:
        row = c.execute("SELECT handle FROM fed_handle WHERE uid=?", (uid,)).fetchone()
        h2 = F.own_handle(c, uid)
        c.rollback()
    ok("D1: Handle nach Rollback des Aufrufers gespeichert", row and row[0] == h1, (row, h1))
    ok("D2: zweiter Aufruf ergibt denselben Handle", isinstance(h1, str) and h1.startswith("~") and h1 == h2, (h1, h2))
    ok("D3: niemand wartet mehr auf eine Sperre", not waiting(), waiting())


def cleanup():
    with connect() as c, c:
        c.execute("DELETE FROM fed_handle WHERE uid LIKE 'nb-%'")


def main():
    from saga.i18n import set_lang
    set_lang("de")
    cleanup()
    old = setting_ai()
    base = lock_timeouts()
    try:
        part_a()
        part_b()
        part_d()
        now = lock_timeouts()
        ok("C1: lock_timeout bleibt an keiner Pool-Verbindung haengen (SET LOCAL endet mit der Transaktion)", now == base,
           (base, now))
    finally:
        put_ai(old)
        cleanup()
        import auth
        auth._settings_cache["v"] = None
    n_ok = sum(res)
    print(f"\n{n_ok}/{len(res)} " + ("ALLES GRUEN" if n_ok == len(res) else "FEHLER"))


if __name__ == "__main__":
    main()
