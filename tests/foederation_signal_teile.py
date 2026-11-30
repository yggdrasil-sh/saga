"""2439: Foederierter Knoten-Anruf mit einer Saga-2.5-Gegenstelle - Signal-Buendel (fkey/state) an mehr als 10 Geraete dort.
Saga 2.5 lehnt je Anfrage mehr als 10 Ziele ganz ab (400); 2.6 buendelt bis SIG_TARGETS_MAX (100) in EINER Anfrage
(saga/fed_calls.py forward) - dort kam dann kein Schluessel an und der Client bekam 502.

Ohne echte zweite Instanz: sync_call wird durch eine Attrappe ersetzt, die wie 2.5 mehr als 10 Ziele mit 400 ablehnt
(oder wie 2.6 alles nimmt). Geprueft:
- 2.6-Gegenstelle: 25 Ziele -> EINE Anfrage, alles angekommen.
- 2.5-Gegenstelle: 25 Ziele -> 1 abgelehnte Anfrage + 3 Teile (10/10/5), jedes Ziel genau einmal, Ergebnis True; die
  naechsten Buendel gehen gleich in Teilen (keine abgelehnte Anfrage mehr).
- Bis 10 Ziele: immer eine Anfrage. Ein Teil faellt aus (Gegenstelle antwortet 500): Ergebnis False, kein Wiederholen
  (hoechstens 3 Teile). Anderer Fehler als 400 beim ersten Versuch (500/None): kein Rueckfall in Teilen, False.
- forward() mit zwei Zielservern: 2.5-Server bekommt Teile, 2.6-Server eine Anfrage; Ergebnis True.
Keine Datenbank-Anlagen ausser dem Lesezugriff von forward(); raeumt nichts auf, weil nichts angelegt wird."""
import os
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from saga import fed_calls as FCL, federation as F  # noqa: E402

res = []


def ok(n, c):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, flush=True)


class Peer:
    """Attrappe einer Gegenstelle: limit = hoechstens so viele Ziele je Anfrage (sonst 400), fail = Antwortstatus fuer einen
    Teil mit dem n-ten Aufruf."""
    def __init__(self, limit, fail=None, first=None):
        self.limit, self.fail, self.first = limit, fail or {}, first
        self.calls = []                                    # (Anzahl Ziele, Status)

    def __call__(self, p, body, path="/fed/v2/call"):
        n = len(body["signals"])
        i = len(self.calls)
        st = self.fail.get(i) or (400 if n > self.limit else 200)
        if i == 0 and self.first is not None:
            st = self.first
        self.calls.append((n, st, sorted(body["signals"])))
        return (st if st != 0 else None), ({} if st else "weg")


def sig(n):
    return {secrets.token_hex(16): "x" for _ in range(n)}


def run(peer, pid, s):
    FCL.FC.sync_call = peer
    return FCL._sig_send({"id": pid, "host": "alt.example.org"}, {"id": "a" * 32, "op": "signal"}, s)


def main():
    real = FCL.FC.sync_call
    real_peer_by, real_ok, real_h = F.peer_by, FCL.peer_ok, FCL._h
    try:
        s = sig(25)
        pr = Peer(100)
        ok("2.6-Gegenstelle: 25 Ziele in einer Anfrage, angekommen", run(pr, 1, s) is True and [c[0] for c in pr.calls] == [25])

        pr = Peer(10)
        r = run(pr, 2, s)
        sizes = [c[:2] for c in pr.calls]
        got = sorted(k for c in pr.calls if c[1] == 200 for k in c[2])
        ok(f"2.5-Gegenstelle: 25 Ziele -> 400, dann Teile 10/10/5, True ({sizes})", r is True and sizes == [(25, 400), (10, 200), (10, 200), (5, 200)])
        ok("... jedes Ziel genau einmal zugestellt", got == sorted(s))
        pr.calls.clear()
        r = run(pr, 2, sig(12))
        ok(f"... naechstes Buendel gleich in Teilen, keine abgelehnte Anfrage ({[c[:2] for c in pr.calls]})",
           r is True and [c[:2] for c in pr.calls] == [(10, 200), (2, 200)])

        pr = Peer(10)
        ok("bis 10 Ziele: eine Anfrage", run(pr, 3, sig(10)) is True and len(pr.calls) == 1)

        pr = Peer(10, fail={2: 500})
        r = run(pr, 4, s)
        ok(f"ein Teil faellt aus (500): False, nicht wiederholt ({[c[:2] for c in pr.calls]})", r is False and len(pr.calls) == 4)

        for first in (500, 0):
            pr = Peer(100, first=first)
            r = run(pr, 5 + first, s)
            ok(f"erster Versuch Status {first or 'keine Antwort'}: kein Rueckfall in Teilen, False", r is False and len(pr.calls) == 1)

        # forward() mit zwei Zielservern
        peers = {7: {"id": 7, "host": "alt.example.org"}, 8: {"id": 8, "host": "neu.example.org"}}
        per = {7: Peer(10), 8: Peer(100)}
        F.peer_by = lambda c, k, v: peers.get(v)
        FCL.peer_ok = lambda p: True
        FCL._h = lambda c, u: "~x@h"
        FCL.FC.sync_call = lambda p, body, path="/fed/v2/call": per[p["id"]](p, body, path)
        r = FCL.forward({"id": "b" * 32}, 1, "d" * 32, {7: sig(25), 8: sig(25)}, None)
        ok(f"forward(): 2.5-Server in Teilen, 2.6-Server eine Anfrage -> True ({[c[0] for c in per[7].calls]} / {[c[0] for c in per[8].calls]})",
           r is True and [c[0] for c in per[7].calls] == [25, 10, 10, 5] and [c[0] for c in per[8].calls] == [25])
    finally:
        FCL.FC.sync_call = real
        F.peer_by, FCL.peer_ok, FCL._h = real_peer_by, real_ok, real_h
    print(f"\nFOEDERATION-SIGNAL-TEILE {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
    sys.exit(0 if all(res) else 1)


if __name__ == "__main__":
    main()
