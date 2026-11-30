"""2.6 (Bugs-DB 2436/2449, Entscheidung 30.11.): Signal-Grenze im Raum als Token-Topf je Geraet - reine Logik, ohne Server.

Geprueft (saga/calls.py sig_cost, sig_cap, sig_fill, sig_take, sig_leave, room_sig_ok, _sig_429):
- Kosten zaehlen Ziele, nach Groesse gewichtet (1 Token je angefangene SIG_TOKEN_B Zeichen je Ziel).
- Fassung und Nachwachsen je Minute wachsen mit den anderen Endpunkten; Nachwachsen gleichmaessig, Wartezeit stimmt.
- Abgang gratis: Guthaben eines Schluesselwechsels (2 * o + Polster), stapelt nicht, laeuft ab, hoechstens
  SIG_LEAVE_FREE Abgaenge je Anruf und Minute.
- Deckel: mehr als die Fassung passt nie (keine retry_after), mult (Foederation) verdoppelt.
- Aufraeumen ist verlustfrei (ruhende Toepfe sind voll).
- Nachgestellt: Ton-100-Beitrittssturm (jedes Geraet fkey + fkey-ack + state an 99) und 10 min Kommen/Gehen bei Ton 50
  ohne ein einziges 429; Schlimmstfall-Bytes je Geraet und Minute (PERF).
    PYTHONPATH=. python tests/anrufe_signal_topf.py"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from saga import calls as CL  # noqa: E402

res = []
PERF = {}


def ok(name, cond, info=None):
    res.append(bool(cond))
    print(("OK  " if cond else "FAIL") + " " + name + ("" if cond or info is None else f" -> {info}"), flush=True)


def reset():
    CL._SIGB.clear()
    CL._SIGL.clear()


def v(n):
    return "A" * n


def main():
    T0 = 1_000_000.0
    # --- Kosten ---------------------------------------------------------------------------------------------------
    B = CL.SIG_TOKEN_B
    ok("Kosten: kleines Signal 1, B Zeichen 1, B+1 Zeichen 2, SEALED_MAX 6",
       CL.sig_cost({"a": v(600)}) == 1 and CL.sig_cost({"a": v(B)}) == 1 and CL.sig_cost({"a": v(B + 1)}) == 2
       and CL.sig_cost({"a": v(CL.SEALED_MAX)}) == CL.SEALED_MAX // B)
    ok("Kosten zaehlen Ziele: 99 Ziele = 99, 1 Ziel = 1", CL.sig_cost({str(i): v(600) for i in range(99)}) == 99)
    ok("Fassung/Nachwachsen wachsen mit den anderen Endpunkten",
       CL.sig_cap(0) == CL.SIG_BURST and CL.sig_cap(99) == CL.SIG_BURST + 99 * CL.SIG_BURST_PEER
       and CL.sig_fill(49) == CL.SIG_FILL + 49 * CL.SIG_FILL_PEER)

    # --- Nachwachsen ----------------------------------------------------------------------------------------------
    reset()
    k, o = ("c1", "d1"), 1
    cap = CL.sig_cap(o)
    ok(f"voller Topf: {cap} Tokens auf einmal", CL.sig_take(k, cap, o, T0) == (True, 0))
    okk, w = CL.sig_take(k, 10, o, T0)
    per_s = CL.sig_fill(o) / 60.0
    ok(f"danach 429 mit Wartezeit ({w} s fuer 10 Tokens bei {per_s:.2f}/s)", not okk and w == int(-(-10 // per_s)) and w >= 1, w)
    ok("... kurz vorher noch nicht", CL.sig_take(k, 10, o, T0 + w - 1.2)[0] is False)
    ok("... nach der Wartezeit passt es", CL.sig_take(k, 10, o, T0 + w + 0.01) == (True, 0))
    ok("abgelehnte Versuche kosten nichts (Topf nach 60 s wieder voll)", CL.sig_take(k, cap, o, T0 + w + 60.1)[0])
    ok("Uhr rueckwaerts (Testuhr) wird nicht zum Guthaben", CL.sig_take(k, 1, o, T0)[0] is False)

    # --- 1:1 im Raum wie frueher Anfragen: 240 kleine Signale je Minute ---------------------------------------------
    reset()
    k = ("c2", "d1")
    n = sum(CL.sig_take(k, 1, 1, T0)[0] for i in range(400))
    ok(f"zwei Endpunkte: {n} Einzel-Signale am Stueck (Fassung {CL.sig_cap(1)})", n == CL.sig_cap(1), n)

    # --- Abgang gratis --------------------------------------------------------------------------------------------
    reset()
    o = 48
    devs = [f"d{i}" for i in range(o + 1)]
    k = ("c3", devs[0])
    CL.sig_take(k, CL.sig_cap(o), o, T0)
    ok("leerer Topf: Schluesselwechsel an 48 -> 429", CL.sig_take(k, o, o, T0 + 0.1)[0] is False)
    ok("Abgang gutgeschrieben", CL.sig_leave("c3", devs, T0 + 0.2))
    ok("... fkey an 48 frei", CL.sig_take(k, o, o, T0 + 0.7) == (True, 0))
    ok("... fkey-ack an 48 frei", CL.sig_take(k, o, o, T0 + 0.8) == (True, 0))
    ok("... danach wieder normal (429)", CL.sig_take(k, o, o, T0 + 0.9)[0] is False)
    # Fassung schrumpft mit dem Abgang (o 49 -> 48): ein bis zur alten Fassung geleerter Topf liegt ueber der neuen - der
    # Wechsel aus dem Guthaben muss trotzdem durchgehen (Wackler in anrufe_signal_ziele.py: 429 mit retry_after 1)
    k2 = ("c3b", devs[0])
    CL.sig_take(k2, CL.sig_cap(o + 1), o + 1, T0)
    CL.sig_leave("c3b", devs, T0 + 0.2)
    ok("Abgang bei voll genutzter alter Fassung: fkey und fkey-ack an 48 trotzdem frei",
       CL.sig_take(k2, o, o, T0 + 0.3) == (True, 0) and CL.sig_take(k2, o, o, T0 + 0.4) == (True, 0))
    ok("... danach wieder 429", CL.sig_take(k2, o, o, T0 + 0.5)[0] is False)
    CL.sig_leave("c3", devs, T0 + 1)
    CL.sig_leave("c3", devs, T0 + 1.1)
    got = sum(CL.sig_take(k, o, o, T0 + 1.2 + i * 0.01)[0] for i in range(4))
    ok(f"Guthaben stapelt nicht (zwei Abgaenge -> ein Wechsel: {got} von 4)", got == 2, got)
    reset()
    CL.sig_take(k, CL.sig_cap(o), o, T0)
    CL.sig_leave("c3", devs, T0)
    # nach SIG_LEAVE_S ist das Guthaben weg; nachgewachsen sind dann sig_fill/60 * SIG_LEAVE_S (< 2 * o + Polster bei o = 48?)
    grown = CL.sig_fill(o) / 60.0 * (CL.SIG_LEAVE_S + 1)
    ok(f"Guthaben laeuft nach SIG_LEAVE_S ab (nachgewachsen {grown:.0f}, Wechsel kostet {2 * o + CL.SIG_LEAVE_PAD})",
       CL.sig_take(k, int(grown) + 2, o, T0 + CL.SIG_LEAVE_S + 1)[0] is False)
    reset()
    free = sum(CL.sig_leave("c4", devs, T0 + i) for i in range(CL.SIG_LEAVE_FREE + 5))
    ok(f"hoechstens {CL.SIG_LEAVE_FREE} Abgaenge je Anruf und Minute gratis ({free})", free == CL.SIG_LEAVE_FREE, free)
    ok("... nach einer Minute wieder", CL.sig_leave("c4", devs, T0 + 61))

    # --- Deckel, Foederation, 429 ---------------------------------------------------------------------------------
    reset()
    ok("mehr als die Fassung passt nie -> (False, None)", CL.sig_take(("c5", "d"), CL.sig_cap(3) + 1, 3, T0) == (False, None))
    ok("room_sig_ok: passt nie -> 0 (keine retry_after)", CL.room_sig_ok({"id": "c5"}, "d", {"a": v(10)}, 3, T0) is None
       and CL.room_sig_ok({"id": "c5"}, "e", {str(i): v(CL.SEALED_MAX) for i in range(99)}, 3, T0) == 0)
    ok("mult=2 (vom fuehrenden Server): doppelte Fassung", CL.sig_take(("c5", "f"), 2 * CL.sig_cap(3), 3, T0, mult=2) == (True, 0))
    r = CL._sig_429(7)
    ok("429 mit retry_after im Body und Retry-After-Kopf", r.status_code == 429 and json.loads(r.body)["retry_after"] == 7
       and r.headers.get("retry-after") == "7")
    ok("429 ohne Wartezeit: kein retry_after", "retry_after" not in json.loads(CL._sig_429(None).body))

    # --- Sicherheitsnetz: Anfragen je Geraet und Minute ------------------------------------------------------------------
    reset()
    CL._hits.pop(("sigr", "netz"), None)
    call = {"id": "c7"}
    n = 0
    for i in range(CL.SIG_REQ_RATE + 5):
        n += CL.room_sig_ok(call, "netz", {"a": v(10)}, 99, T0 + i * 0.05) is None
    w = CL.room_sig_ok(call, "netz", {"a": v(10)}, 99, T0 + 40)
    ok(f"hoechstens SIG_REQ_RATE ({CL.SIG_REQ_RATE}) Anfragen je Minute, dann 429 mit Wartezeit ({n}, {w} s)",
       n == CL.SIG_REQ_RATE and isinstance(w, int) and 1 <= w <= 60, (n, w))
    CL._hits.pop(("sigr", "netz"), None)
    tok_before = CL._SIGB[("c7", "netz")]["u"]
    CL._hits[("sigr", "netz2")] = [__import__("time").time()] * CL.SIG_REQ_RATE
    CL.room_sig_ok({"id": "c7"}, "netz2", {"a": v(10)}, 99, T0)
    ok("... abgelehnt vom Netz kostet keine Tokens", ("c7", "netz2") not in CL._SIGB and tok_before >= 0)
    CL._hits.pop(("sigr", "netz2"), None)

    # --- Aufraeumen verlustfrei ---------------------------------------------------------------------------------------
    reset()
    for i in range(5002):
        CL.sig_take(("c6", f"d{i}"), 5, 1, T0)
    CL.sig_take(("c6", "neu"), 1, 1, T0 + 301)
    ok(f"Aufraeumen ab 5000 Toepfen: ruhende weg ({len(CL._SIGB)} uebrig)", len(CL._SIGB) == 1)

    # --- Nachgestellt: Ton-100-Beitrittssturm -------------------------------------------------------------------------
    reset()
    N, gap = 100, 0.6
    inside, bad, tok = [], 0, 0
    for j in range(N):
        t = T0 + j * gap
        new = f"s{j}"
        o = len(inside)
        if o:                                          # der Neue: Startschluessel, state, Acks an alle Bestehenden
            for kind in ("fkey", "state", "ack"):
                okk, _ = CL.sig_take(("storm", new), o, o, t + 0.2)
                bad += not okk
                tok += o
            for d in inside:                           # jeder Bestehende: geratschter fkey, state, Ack an den Neuen
                for kind in ("fkey", "state", "ack"):
                    okk, _ = CL.sig_take(("storm", d), 1, o, t + 0.3)
                    bad += not okk
                    tok += 1
        inside.append(new)
    ok(f"Ton 100 Beitrittssturm ({N} Beitritte im Abstand {gap} s, {tok} Ziele): 0x 429 ({bad})", bad == 0, bad)
    reset()
    bad = 0
    for j in range(N):                                 # alle gleichzeitig (Schlimmstfall): jeder schickt 3 x 99 sofort
        for kind in range(3):
            bad += not CL.sig_take(("storm2", j), N - 1, N - 1, T0)[0]
    ok(f"... alle 100 gleichzeitig (3 x 99 Ziele je Geraet, Fassung {CL.sig_cap(99)}): 0x 429 ({bad})", bad == 0, bad)

    # --- Nachgestellt: Ton 50 Kommen/Gehen (alle 10 s einer weg, im naechsten Takt einer dazu, 10 min) ------------------
    reset()
    devs = [f"m{i}" for i in range(50)]
    t, bad, nxt = T0, 0, 50
    for step in range(60):
        t += 10
        gone = devs.pop(0)
        CL.sig_leave("churn", devs, t)
        o = len(devs) - 1
        for d in devs:                                 # Schluesselwechsel: fkey an alle, Acks an alle
            bad += not CL.sig_take(("churn", d), o, o, t + 0.5)[0]
            bad += not CL.sig_take(("churn", d), o, o, t + 0.7)[0]
        new = f"m{nxt}"
        nxt += 1
        o = len(devs)
        for d in devs:
            for _ in range(3):
                bad += not CL.sig_take(("churn", d), 1, o, t + 5)[0]
        for _ in range(3):
            bad += not CL.sig_take(("churn", new), o, o, t + 5.2)[0]
        devs.append(new)
        del gone
    ok(f"Ton 50 Kommen/Gehen 10 min (60 Abgaenge, 60 Beitritte): 0x 429 ({bad})", bad == 0, bad)
    reset()
    devs = [f"m{i}" for i in range(50)]
    bad = 0
    for step in range(60):                             # dasselbe ohne Gutschrift (vorher: Abgaenge kosteten voll)
        t = T0 + step * 10
        o = 49
        for d in devs[:5]:
            bad += not CL.sig_take(("nocredit", d), o, o, t + 0.5)[0]
            bad += not CL.sig_take(("nocredit", d), o, o, t + 0.7)[0]
            for _ in range(3):
                bad += not CL.sig_take(("nocredit", d), 1, o, t + 5)[0]
    ok(f"Gegenprobe ohne Abgangs-Guthaben: dort kaeme es zu 429 ({bad})", bad > 0, bad)

    # --- Schlimmstfall je Geraet (Flut) ---------------------------------------------------------------------------
    for o in (1, 49, 99):
        first = CL.sig_cap(o) + CL.sig_fill(o)           # erste Minute: volle Fassung + Nachwachsen
        steady = CL.sig_fill(o)
        PERF[f"o{o}"] = {"cap": CL.sig_cap(o), "fill_min": steady, "erste_min_MB": round(first * CL.SIG_TOKEN_B / 1e6, 1),
                         "danach_MB_min": round(steady * CL.SIG_TOKEN_B / 1e6, 1),
                         "abgang_guthaben_max_MB_min": round(CL.SIG_LEAVE_FREE * (2 * o + CL.SIG_LEAVE_PAD) * CL.SIG_TOKEN_B / 1e6, 1)}
    PERF["vorher_o99_MB_min"] = round(CL.SIG_RATE * (2 * 1024 * 1024) / 1e6)  # 240 Anfragen/min x REQUEST_MAX
    print("PERF " + json.dumps(PERF, ensure_ascii=False))
    ok("Schlimmstfall je Geraet bei 100 Endpunkten unter 10 MB/min (ohne Abgangs-Guthaben)", PERF["o99"]["danach_MB_min"] < 10, PERF["o99"])

    reset()
    print(f"\nSIGNAL-TOPF {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if all(res) else 1)


if __name__ == "__main__":
    main()
