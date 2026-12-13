"""2.6 (Bugs-DB 2783): Gesamtdeckel der Raum-Signale nach dem Token-Topf (2436) - Bereinigung im laufenden Anruf und
Abgangs-Guthaben nur ohne frischen Beitritt. Braucht Server + DB (wie anrufe_raum.py), Wegwerf-Konten ca-sd*.

Geprueft:
- Logik sig_leave: Abgang eines Geraets, das vor weniger als SIG_LEAVE_JOIN_S s beigetreten ist, schreibt nichts gut und
  zaehlt nicht gegen SIG_LEAVE_FREE; aelter / ohne Angabe wie bisher. Eine Gehen-und-Kommen-Schleife bekommt so kein Guthaben
  (der Wechsel kostet aus dem Topf, Gegenprobe: ohne die Regel waere er frei).
- Verdrahtung: _leave im Raum (Begleitgeraet) und Wiedereintritt-Abgang nutzen die Beitrittszeit des Beins.
- Bereinigung sig_clean/tick: Signale aelter als SIG_KEEP_S verschwinden im LAUFENDEN Anruf, frische und die des Anrufs
  bleiben (Abholung mit after liefert sie weiter), hoechstens alle SIG_CLEAN_S s, je Lauf SIG_CLEAN_BATCH Zeilen, Index da,
  Anruf bleibt aktiv.
- Beitrittsrate je Geraet (JOIN_RATE_DEV je Minute, 3628): eine Gehen-und-Kommen-Schleife bekommt 429 mit retry_after (Body und Kopf).
    PYTHONPATH=tests/pgshim:. python tests/anrufe_signal_deckel.py"""
import json
import os
import secrets
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import anrufe as A_  # noqa: E402
import anrufe_raum as R_  # noqa: E402
import auth  # noqa: E402
from db import connect  # noqa: E402

ok, req, res = A_.ok, A_.req, A_.res


def logik(CL):
    CL._SIGL.clear()
    CL._SIGB.clear()
    T0 = 2_000_000.0
    devs = [f"d{i}" for i in range(20)]
    J = CL.SIG_LEAVE_JOIN_S
    ok("sig_leave: Beitritt vor 5 s -> nichts gutgeschrieben", CL.sig_leave("k1", devs, T0, T0 - 5) is False and "k1" not in CL._SIGL)
    ok("... Beitritt vor J-1 s ebenso", CL.sig_leave("k1", devs, T0, T0 - (J - 1)) is False)
    ok("... Beitritt vor genau J s: gratis", CL.sig_leave("k1", devs, T0, T0 - J) is True)
    ok("... ohne Angabe wie bisher gratis", CL.sig_leave("k2", devs, T0) is True and CL.sig_leave("k2", devs, T0 + 1, None) is True)
    ok("... Beitrittszeit in der Zukunft (Uhrsprung) zaehlt nicht als frisch", CL.sig_leave("k3", devs, T0, T0 + 50) is True)
    CL._SIGL.clear()
    for i in range(CL.SIG_LEAVE_FREE + 3):
        CL.sig_leave("k4", devs, T0 + i, T0 + i - 2)
    ok("frische Abgaenge zaehlen nicht gegen SIG_LEAVE_FREE (danach noch alle 12 frei)",
       sum(CL.sig_leave("k4", devs, T0 + 20 + i, T0 - 600) for i in range(CL.SIG_LEAVE_FREE + 2)) == CL.SIG_LEAVE_FREE)
    # Schleife: ein Geraet geht und kommt 12 mal je Minute, jeder Abgang <J s nach dem Beitritt; die Verbliebenen brauchen je
    # Wechsel 2 * o + 4 Tokens
    CL._SIGL.clear()
    CL._SIGB.clear()
    o = 49
    ds = [f"s{i}" for i in range(o + 1)]
    k = ("k5", ds[0])
    CL.sig_take(k, CL.sig_cap(o), o, T0)                # Topf leer
    for i in range(12):
        CL.sig_leave("k5", ds, T0 + i * 0.8, T0 + i * 0.8 - 3)
    bad = sum(not CL.sig_take(k, 2 * o + CL.SIG_LEAVE_PAD, o, T0 + 10)[0] for _ in range(3))
    ok(f"Schleife 12 Abgaenge in 10 s mit frischem Beitritt: kein Guthaben, Wechsel kostet aus dem Topf ({bad} von 3 abgelehnt)", bad == 3)
    CL._SIGL.clear()
    CL._SIGB.clear()
    CL.sig_take(k, CL.sig_cap(o), o, T0)
    CL.sig_leave("k5", ds, T0 + 1, T0 - 600)
    ok("Gegenprobe: lange im Anruf gewesen -> Wechsel frei", CL.sig_take(k, 2 * o + CL.SIG_LEAVE_PAD, o, T0 + 1.5) == (True, 0))


def join_logik(CL):
    """3628: Beitritte je Geraet (JOIN_RATE_DEV) und je Konto (JOIN_RATE), getrennt von den neuen Anrufen (CALL_RATE)."""
    CL._hits.clear()
    ok(f"Grenzen: je Geraet {CL.JOIN_RATE_DEV}, je Konto {CL.JOIN_RATE} (grosszuegiger), neue Anrufe weiter {CL.CALL_RATE}",
       CL.JOIN_RATE_DEV == 6 and CL.JOIN_RATE > CL.JOIN_RATE_DEV and CL.CALL_RATE == 6)
    r = [CL.join_wait("u1", "d1") for _ in range(CL.JOIN_RATE_DEV + 1)]
    ok(f"Ein Geraet: {CL.JOIN_RATE_DEV} Beitritte frei, der naechste mit Wartezeit 1..60 ({r[-1]})",
       r[:-1] == [None] * CL.JOIN_RATE_DEV and isinstance(r[-1], int) and 1 <= r[-1] <= 60)
    ok("... ein zweites Geraet desselben Kontos ist davon nicht betroffen", CL.join_wait("u1", "d2") is None)
    ok("... ein Geraet eines anderen Kontos auch nicht (Schluessel enthaelt das Konto)", CL.join_wait("u2", "d1") is None)
    ok("... neue Anrufe im Konto sind unberuehrt (Topf call leer)", not CL._hits.get(("call", "u1")))
    ok("... ein abgelehnter Beitritt zaehlt im Konto-Topf nicht mit", len(CL._hits[("join", "u1")]) == CL.JOIN_RATE_DEV + 1)
    CL._hits.clear()
    got = [CL.join_wait("u3", f"g{i}") for i in range(CL.JOIN_RATE // CL.JOIN_RATE_DEV * CL.JOIN_RATE_DEV)]
    ok(f"Obergrenze je Konto: {len(got)} Beitritte ueber mehrere Geraete frei", all(x is None for x in got))
    w = CL.join_wait("u3", "neues-geraet")
    ok(f"... danach auch ein frisches Geraet abgelehnt (Konto-Obergrenze, Wartezeit {w})", isinstance(w, int) and 1 <= w <= 60)
    ok("... und der Geraete-Topf des abgelehnten Geraets blieb leer", not CL._hits.get(("joind", "u3:neues-geraet")))
    CL._hits.clear()
    r = [CL.join_wait("u4", "") for _ in range(CL.JOIN_RATE_DEV + 1)]
    ok("Ohne Geraet: wie frueher je Konto (6 je Minute)", r[:-1] == [None] * CL.JOIN_RATE_DEV and r[-1] is not None)
    CL._hits.clear()


def legs_of(cid):
    with connect() as c:
        return {r[0]: r[1] for r in c.execute("SELECT device, joined FROM chat_call_leg WHERE call_id=? AND state='active'", (cid,)).fetchall()}


def run():
    from saga import calls as CL
    logik(CL)
    join_logik(CL)
    A, B = A_.Person("ca-sda"), A_.Person("ca-sdb")
    A2 = A.add_device()
    for p in (A, B):
        for d in p.devs:
            R_.caps_put(p, d)
    ab = A_.dm(A, B)
    cid = secrets.token_hex(16)
    s, d = req("POST", "/api/calls", A.k, {"id": cid, "chat_id": ab, "media": "audio", "device": A.dev["id"], "caps": R_.CAPS,
                                           "signals": {x["id"]: R_.seal(A, A.dev, cid, B, x, R_.body("offer", 1, R_.pc(A.dev, x))) for x in B.devs}})
    ok(f"Anruf A -> B ({s})", s == 200)
    s, d = req("POST", f"/api/calls/{cid}/answer", B.k, {"device": B.dev["id"], "caps": R_.CAPS,
                                                          "signals": {A.dev["id"]: R_.seal(B, B.dev, cid, A, A.dev, R_.body("answer", 1, R_.pc(A.dev, B.dev)))}})
    ok(f"B nimmt an ({s})", s == 200)
    s, d = R_.join(A, A2, cid, [(B, B.dev)], role="companion")
    ok(f"A2 tritt bei ({s})", s == 200)
    s, d = R_.sig(B, B.dev, cid, A, A.dev, json.dumps({"t": "state", "mic": True}))
    ok(f"B -> A Signal ({s})", s == 200)

    # --- Verdrahtung: Abgang <60 s nach dem Beitritt gibt kein Guthaben -------------------------------------------------
    now = time.time()
    CL._SIGL.pop(cid, None)
    with connect() as c, c:
        c.execute("UPDATE chat_call_leg SET joined=? WHERE call_id=? AND device=?", (now - 5, cid, A2["id"]))
        CL._leave(c, CL._load(c, cid), A2["id"], now, "hangup", by="ca-sda")
    ok("_leave: Begleitgeraet 5 s nach dem Beitritt weg -> kein Guthaben", cid not in CL._SIGL)
    s, d = R_.join(A, A2, cid, [(B, B.dev)], role="companion")
    ok(f"A2 tritt erneut bei ({s})", s == 200)
    with connect() as c, c:
        c.execute("UPDATE chat_call_leg SET joined=? WHERE call_id=? AND device=?", (now - 120, cid, A2["id"]))
        CL._leave(c, CL._load(c, cid), A2["id"], now + 1, "hangup", by="ca-sda")
    ok("_leave: nach 120 s im Anruf -> Guthaben gutgeschrieben", len(CL._SIGL.get(cid, [])) == 1)

    # --- Bereinigung im laufenden Anruf -----------------------------------------------------------------------------------
    with connect() as c:
        n0 = c.execute("SELECT COUNT(*) FROM chat_call_signal WHERE call_id=?", (cid,)).fetchone()[0]
        idx = c.execute("SELECT 1 FROM pg_indexes WHERE indexname='chat_call_signal_created'").fetchone()
    ok(f"Index chat_call_signal_created da, {n0} frische Signale im Anruf", idx is not None and n0 > 0)
    t = time.time()
    with connect() as c, c:
        for i in range(25):
            c.execute("INSERT INTO chat_call_signal (call_id, from_device, to_device, sealed, created) VALUES (?,?,?,?,?)",
                      (cid, B.dev["id"], A.dev["id"], "x", t - CL.SIG_KEEP_S - 30 - i))
        c.execute("INSERT INTO chat_call_signal (call_id, from_device, to_device, sealed, created) VALUES (?,?,?,?,?)",
                  (cid, B.dev["id"], A.dev["id"], "frisch", t - CL.SIG_KEEP_S + 60))
    keep = (CL.SIG_CLEAN_BATCH, CL._CLEAN[0])
    CL.SIG_CLEAN_BATCH = 10
    try:
        with connect() as c, c:
            g = CL.sig_clean(c, t, force=True)
        ok(f"sig_clean: je Lauf hoechstens SIG_CLEAN_BATCH Zeilen ({g} von 25 alten)", g == 10)
        gs = []
        for i in range(1, 20):                         # Rueckstand (Batch voll): naechster tick raeumt gleich weiter
            with connect() as c, c:
                gs.append(CL.sig_clean(c, t + i))
            if gs[-1] < CL.SIG_CLEAN_BATCH:
                break
        ok(f"... Batch voll: naechster tick raeumt weiter, bis kein Rueckstand ({gs})", len(gs) >= 2 and gs[0] == 10 and gs[-1] < 10)
        with connect() as c, c:
            g2 = CL.sig_clean(c, t + len(gs) + 1)
        ok(f"... ohne Rueckstand innerhalb von SIG_CLEAN_S s kein weiterer Lauf ({g2})", g2 == 0)
    finally:
        CL.SIG_CLEAN_BATCH = keep[0]
    with connect() as c, c:                            # wieder ein paar alte fuer den Lauf ueber tick
        for i in range(3):
            c.execute("INSERT INTO chat_call_signal (call_id, from_device, to_device, sealed, created) VALUES (?,?,?,?,?)",
                      (cid, B.dev["id"], A.dev["id"], "x", t - CL.SIG_KEEP_S - 30 - i))
    CL._CLEAN[0] = 0.0
    CL.tick(t)
    with connect() as c:
        old = c.execute("SELECT COUNT(*) FROM chat_call_signal WHERE call_id=? AND created<?", (cid, t - CL.SIG_KEEP_S)).fetchone()[0]
        fresh = c.execute("SELECT COUNT(*) FROM chat_call_signal WHERE call_id=? AND sealed='frisch'", (cid,)).fetchone()[0]
        n1 = c.execute("SELECT COUNT(*) FROM chat_call_signal WHERE call_id=?", (cid,)).fetchone()[0]
        st = c.execute("SELECT state FROM chat_call WHERE id=?", (cid,)).fetchone()[0]
    ok(f"tick: alte Signale im laufenden Anruf weg ({old} uebrig), frisches bleibt ({fresh}), Anruf aktiv ({st})", old == 0 and fresh == 1 and st == "active")
    ok(f"... die echten frischen Signale sind noch da ({n1} >= {n0})", n1 >= n0)
    s, d = req("GET", f"/api/calls/{cid}?device={A.dev['id']}&after=0", A.k)
    ok(f"Abholung nach der Bereinigung liefert die Signale weiter ({s}, {len(d.get('signals', []))})", s == 200 and len(d.get("signals", [])) >= 1)

    # --- Beitrittsrate: Gehen-und-Kommen-Schleife -> 429 mit retry_after ----------------------------------------------------
    got = None
    for i in range(CL.JOIN_RATE_DEV + 3):
        s, d = R_.join(A, A2, cid, [(B, B.dev)], role="companion")
        if s == 429:
            got = d
            break
        req("POST", f"/api/calls/{cid}/leave", A.k, {"device": A2["id"]})
    ok(f"Schleife: spaetestens nach {CL.JOIN_RATE_DEV} Beitritten je Minute 429 (Versuch {i + 1})", got is not None and i + 1 <= CL.JOIN_RATE_DEV)
    ok(f"... mit retry_after 1 bis 60 ({(got or {}).get('retry_after')})", isinstance((got or {}).get("retry_after"), int) and 1 <= got["retry_after"] <= 60)
    # 3628: ein zweites eigenes Geraet ist von der Grenze des ersten nicht betroffen (je Geraet statt je Konto)
    A3 = A.add_device()
    R_.caps_put(A, A3)
    s, d = R_.join(A, A3, cid, [(B, B.dev)], role="companion")
    ok(f"3628: A2 gebremst, das andere Geraet A3 desselben Kontos tritt bei ({s})", s == 200)
    s, d = R_.join(A, A2, cid, [(B, B.dev)], role="companion")
    ok(f"3628: A2 bleibt gebremst ({s})", s == 429)
    req("POST", f"/api/calls/{cid}/end", A.k, {})


def main():
    A_.cleanup()
    prev = auth.settings(fresh=True)
    keep = {k: prev.get(k) for k in ("chat_enabled", "share_group_scope", "calls")}
    auth.save_setting("chat_enabled", True)
    auth.save_setting("share_group_scope", False)
    auth.save_setting("calls", {"enabled": True, "stun": "stun:stun.example.org:3478", "turn_urls": "", "turn_mode": "rest", "turn_secret": "",
                                "turn_user": "", "turn_password": "", "turn_ttl": 43200, "relay_only": False, "ring_s": 45})
    for u, n in (("ca-sda", "Anna Deckel"), ("ca-sdb", "Bert Deckel")):
        auth.create_user(u, A_.PW, n)
    time.sleep(A_.WAIT)
    try:
        run()
    finally:
        for k, v in keep.items():
            if v is not None:
                auth.save_setting(k, v)
        auth._settings_cache["v"] = None
        A_.cleanup()
    print(f"\nSIGNAL-DECKEL {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if all(res) else 1)


if __name__ == "__main__":
    main()
