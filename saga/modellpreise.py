"""Modellpreise fuer die Gewichtung der Monats-Notbremse (Raumdisplay-KI, saga.raum_ki).

Eine Stelle fuer die Zahlen. Preise je Million Tokens in US-Dollar (Eingabe, Ausgabe), Stand Liste der Anthropic-API vom
2026-11-03. Die Notbremse zaehlt in Tokens des Standardmodells: ein Token eines teureren Modells zaehlt so oft, wie es mehr
kostet (Preis Modell / Preis Standardmodell, Eingabe und Ausgabe getrennt). Ein billigeres Modell zaehlt nie weniger als 1.
Cache-Tokens (Prompt-Cache, 5 Minuten) zaehlen nach ihrem Preis relativ zur Eingabe: gelesen 0,1-fach, geschrieben 1,25-fach
(CACHE_LESEN, CACHE_SCHREIBEN; fuer alle Modelle gleich, Liste der Anthropic-API). Das Preisverhaeltnis der Modelle kommt
danach obendrauf (eingabe_aequivalent liefert die Eingabe in Tokens des gleichen Modells, faktoren die Modellfaktoren).

Unbekanntes Modell (neu erschienen, eigener Name): es gilt der Faktor des teuersten bekannten Modells - die Notbremse ist
eine Sicherung gegen Kosten, ein zu kleiner Faktor haette sie umgangen, ein zu grosser bremst nur frueher (und die Warnung im
Log zeigt, dass hier ein Eintrag fehlt). Datumsendungen (-20260401) werden ignoriert."""
import re

PREISE = {                                    # Modell: (Eingabe, Ausgabe) je Million Tokens
    "claude-fable-5-2": (8.0, 40.0), "claude-mythos-5-2": (8.0, 40.0),
    "claude-fable-5-1": (10.0, 50.0), "claude-mythos-5-1": (10.0, 50.0), "claude-fable-5": (10.0, 50.0),
    "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0), "claude-opus-4-8": (5.0, 25.0),
    "claude-opus-4-7": (5.0, 25.0), "claude-opus-4-6": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0), "claude-sonnet-4-6": (3.0, 15.0),
    "claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1.0, 5.0),
}
CACHE_LESEN = 0.1                             # Faktor auf den Eingabepreis: Cache-Treffer
CACHE_SCHREIBEN = 1.25                        # Faktor auf den Eingabepreis: Cache schreiben (ephemeral, 5 Minuten)
_gewarnt = set()


def eingabe_aequivalent(ein, schreiben=0, lesen=0):
    """Eingabe-Tokens einer Antwort als Tokens zum normalen Eingabepreis (Cache nach Preis gewichtet)."""
    return ein + schreiben * CACHE_SCHREIBEN + lesen * CACHE_LESEN


def _bekannt(modell):
    m = re.sub(r"-\d{8}$", "", (modell or "").strip().lower())
    return PREISE.get(m)


def preis(modell):
    """-> (Eingabe, Ausgabe) oder None (unbekannt)."""
    return _bekannt(modell)


def faktoren(modell, standard):
    """-> (f_ein, f_aus), je mindestens 1.0. standard unbekannt: das billigste bekannte Modell gilt als Standard."""
    if modell == standard:
        return 1.0, 1.0
    p = _bekannt(modell)
    if p is None:
        if modell not in _gewarnt:
            _gewarnt.add(modell)
            print(f"raum_ki: Modell {modell!r} fehlt in saga/modellpreise.py - die Notbremse rechnet mit dem Faktor des teuersten "
                  "bekannten Modells", flush=True)
        p = max(PREISE.values(), key=lambda v: v[0] + v[1])
    s = _bekannt(standard) or min(PREISE.values(), key=lambda v: v[0] + v[1])
    return max(1.0, p[0] / s[0]), max(1.0, p[1] / s[1])
