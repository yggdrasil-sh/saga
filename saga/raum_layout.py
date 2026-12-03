"""Raumdisplay: Layout des Ruhezustands je Display (Bugs-DB 3027 Layout-Editor, 3089 Leiste "Zuhause").

Ein festes Raster aus SPALTEN x ZEILEN Feldern (4 x 3, Surface Go 3:2), darin rasten Kacheln ein. Eine Seite je Display,
kein Wischen. Gespeichert in raum_device.einstellungen["layout"] = {"version": 1, "kacheln": [...]} (keine Migration),
jede Kachel {"typ", "x", "y", "w", "h"} (x/y 0-basiert, w/h in Feldern).

Pruefung (streng, pruefen()): nur bekannte Typen, je Typ hoechstens eine Kachel, nur die Groessen aus GROESSEN, ganz im
Raster, keine Ueberlappung, keine weiteren Schluessel. Leere Felder sind erlaubt. Was gespeichert ist und die Pruefung
nicht (mehr) besteht - von Hand, aelterer/kuenftiger Stand -, liefert layout() als STANDARD aus; geloescht wird nichts.

Typen: uhr (Uhr und Datum), termine, liste (alle freigegebenen Listen), zuhause (freigegebene HA-Aktionen/-Anzeigen),
timer, zuletzt ("Zuletzt gesagt", nur im Display). Inhalte kommen weiter nur aus /zustand, also nur, was fuer das Display
freigegeben ist; das Layout selbst enthaelt keine Daten. Saga-Widgets kommen spaeter als eigener Typ (z. B. "widget" mit
eigener id) - dafuer haelt das Format Platz (version, typ), jetzt lehnt die Pruefung sie ab."""

SPALTEN, ZEILEN = 4, 3
VERSION = 1
_GROSS = ((1, 2), (1, 3), (2, 1), (2, 2), (2, 3), (3, 2), (3, 3), (4, 1), (4, 2), (4, 3))
GROESSEN = {
    "uhr": ((1, 1), (2, 1), (2, 2), (3, 1), (4, 1)),
    "termine": _GROSS,
    "liste": _GROSS,
    "zuhause": ((1, 1), (2, 1), (2, 2), (3, 1), (4, 1), (4, 2)),
    "timer": ((1, 1), (2, 1)),
    "zuletzt": ((1, 1), (2, 1), (2, 2), (4, 1)),
}
# Standard (entschieden 03.12.): links Uhr (Zeile 1) ueber Termine (Zeilen 2-3), rechts Liste (Zeilen 1-2) ueber Zuhause (Zeile 3)
STANDARD = (
    {"typ": "uhr", "x": 0, "y": 0, "w": 2, "h": 1},
    {"typ": "termine", "x": 0, "y": 1, "w": 2, "h": 2},
    {"typ": "liste", "x": 2, "y": 0, "w": 2, "h": 2},
    {"typ": "zuhause", "x": 2, "y": 2, "w": 2, "h": 1},
)
_SCHLUESSEL = {"typ", "x", "y", "w", "h"}


def _ordnen(ks):
    return sorted((dict(k) for k in ks), key=lambda k: (k["y"], k["x"]))


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def pruefen(kacheln):
    """-> (Liste geordnet nach Zeile/Spalte, None) oder (None, Grund). Grund ist ein kurzer Code fuer Tests/Logs."""
    if not isinstance(kacheln, list) or not kacheln:
        return None, "leer"
    if len(kacheln) > len(GROESSEN):
        return None, "zu_viele"
    belegt, typen, out = set(), set(), []
    for k in kacheln:
        if not isinstance(k, dict) or set(k) != _SCHLUESSEL:
            return None, "format"
        typ = k["typ"]
        if not isinstance(typ, str) or typ not in GROESSEN:
            return None, "typ"
        if typ in typen:
            return None, "doppelt"
        if not all(_int(k[n]) for n in ("x", "y", "w", "h")):
            return None, "format"
        x, y, w, h = k["x"], k["y"], k["w"], k["h"]
        if (w, h) not in GROESSEN[typ]:
            return None, "groesse"
        if x < 0 or y < 0 or x + w > SPALTEN or y + h > ZEILEN:
            return None, "raster"
        felder = {(x + i, y + j) for i in range(w) for j in range(h)}
        if felder & belegt:
            return None, "ueberlappung"
        belegt |= felder
        typen.add(typ)
        out.append({"typ": typ, "x": x, "y": y, "w": w, "h": h})
    return _ordnen(out), None


def ist_standard(kacheln):
    return kacheln == _ordnen(STANDARD)


def layout(e):
    """einstellungen -> {"version", "spalten", "zeilen", "standard", "kacheln"}; fehlt/ungueltig -> STANDARD."""
    g = e.get("layout") if isinstance(e, dict) else None
    k = None
    if isinstance(g, dict) and g.get("version") == VERSION:
        k, _ = pruefen(g.get("kacheln"))
    std = k is None
    return {"version": VERSION, "spalten": SPALTEN, "zeilen": ZEILEN, "standard": std,
            "kacheln": _ordnen(STANDARD) if std else k}


def typen():
    """Fuer den Editor: {typ: [[w, h], ...]} - eine Quelle fuer Web und Server."""
    return {t: [list(g) for g in gs] for t, gs in GROESSEN.items()}
