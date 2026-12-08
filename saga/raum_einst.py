"""Raumdisplay: Sprache und Aktivierungswort je Display (Bugs-DB 2958, Plan "Raumdisplay Stufe 1" Abschnitt 1.3).

In raum_device.einstellungen (JSONB, Schreiben nur mit Zusammenfuehren in Postgres - andere Schluessel wie Freigaben,
Assistentenname, Schalter bleiben, auch bei gleichzeitigen Speichern):
  sprache    "" (automatisch: Sprache des Besitzerkontos) oder eine Sprache aus raum_ki.LANGS; wirkt auf Sprach-Endpunkt
             (raum_ki._sprache) und Spracherkennung (raum_hoeren._sprache), beides las diesen Schluessel schon
  wake_word  Aktivierungswort, hoechstens WAKE_MAX Zeichen; leer = Standard-Modell des Displays. Das Display erkennt es
             lokal (openWakeWord) - Saga speichert und liefert nur den Wunsch (3188: auch in /zustand). Es gilt nur, wenn
             das Display ein passendes Modell hat (Vergleich wie raum.wach_kennung: "Hey Jarvis" -> hey_jarvis).
  wach       (3188, schreibt nur das Display ueber hallo, raum.wach_speichern) {modelle: [{id, name}], aktiv}: die
             Wake-Word-Modelle des Displays; der Besitzer sieht sie in GET .../sprache als wachwoerter/wachwort_aktiv.

Besitzer (Sitzung + X-Saga): GET/PUT /api/settings/raum/{id}/sprache. Display (nur sgr_): GET /api/raum/v1/einstellungen
-> {assistent, wake_word, wake_word_standard, sprache} (sprache: "" = automatisch) - was das Display lokal braucht.

GET /api/raum/v1/zustand (alle 30 s, raum_daten) traegt dazu (Bugs-DB 3018) die wirksame Sprache und den Namen:
  sprache    immer eine aus LANGS: eingestellt, sonst Sprache des Besitzerkontos, sonst "de" - genau wie der
             Sprach-Endpunkt sie ohne Angabe waehlt (raum_ki._sprache). Das Display stellt danach Erkennung und Stimme
             ein und schickt sie bei POST /sprache mit; fehlt das Feld (aelterer Server), gilt seine raum.toml.
  assistent  Name des Assistenten (Standard STANDARD_NAME).
  theme      (3027) Darstellung des Displays: eine aus THEMES, Standard "hell"; fehlt/ungueltig -> "hell". Gespeichert als
             einstellungen["theme"] (keine Migration), Besitzer: GET/PUT /api/settings/raum/{id}/theme -> {theme, themes}.
             3236: PUT schreibt ueber raum_ki.design_setzen (wie Sprache und KI) und legt das bisherige als
             einstellungen["theme_vorher"] ab ("Nimm wieder das alte Design").
  folgemodus (3045) bool, Standard true: das Display hoert nach einer KI-Antwort ca. 5 s ohne Aktivierungswort weiter zu.
             Gespeichert als einstellungen["folgemodus"] (keine Migration), fehlt/ungueltig -> true. Besitzer:
             GET/PUT /api/settings/raum/{id}/folgemodus -> {folgemodus}.
  ruhig      (3039) bool, Standard false: "Bewegung reduzieren" - das Display schaltet die Animationen seiner Darstellung ab
             (wie prefers-reduced-motion). Gespeichert als einstellungen["ruhig"] (keine Migration), fehlt/ungueltig -> false.
             Besitzer: GET/PUT /api/settings/raum/{id}/ruhig -> {ruhig}.
  ducking    (3051) bool, Standard true: beim Wake Word stellt Saga den spielenden Player (Home Assistant) im Raum leiser und danach
             zurueck (saga.raum_medien). Gespeichert als einstellungen["ducking"] (keine Migration), fehlt/ungueltig -> true.
             Besitzer: GET/PUT /api/settings/raum/{id}/ducking -> {ducking}. /zustand und /einstellungen liefern es mit.
  ducking_pause (3051) bool, Standard true: Player ohne Lautstaerke-Angabe (volume_level) im Raum werden beim Zuhoeren pausiert und danach
             fortgesetzt. einstellungen["ducking_pause"], Besitzer: GET/PUT /api/settings/raum/{id}/ducking_pause.
  helligkeit (3054) {an, min, max, nacht_von, nacht_bis}: Helligkeit automatisch anpassen (Lichtsensor, sonst Uhrzeit;
             nachts min, kurz heller bei Aktivierung/Beruehrung - das Display rechnet selbst). Standard aus, 10-100 %,
             Nacht 22:00-06:30; min/max 1-100 (min <= max), Zeiten "HH:MM". Gespeichert als einstellungen["helligkeit"]
             (keine Migration), fehlt/ungueltig -> Standard. Besitzer: GET/PUT /api/settings/raum/{id}/helligkeit.
  erledigt_min (3044) Minuten, die abgehakte Punkte einer Checklisten-Seite auf dem Display sichtbar bleiben (0 = sofort
             weg, Standard 60, hoechstens 1440). Gespeichert als einstellungen["erledigt_min"] (keine Migration), Besitzer:
             GET/PUT /api/settings/raum/{id}/erledigt -> {erledigt_min, max}. Das Display bekommt je Liste fertige
             Restzeiten (raum_daten, "erledigt"), braucht den Wert selbst nicht."""
import json
import re

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga.core import _api_guard, _bad, _body, _json_load, t
from saga import raum, raum_daten, raum_ki, raum_layout, raum_schnell, raum_seiten
from saga.raum import raum_device
from saga.raum_ki import LANGS, NAME_MAX, STANDARD_NAME, _line

router = APIRouter()

WAKE_MAX = 40
THEMES = raum_schnell.THEMES            # 3049: eine Liste fuer Einstellungen und Sprachbefehl
_NO_STORE = {"Cache-Control": "no-store"}


def _einst(uid, did):
    with _db() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    if not r:
        return None
    return r[0] if isinstance(r[0], dict) else (_json_load(r[0], {}) or {})


def _theme(e):
    th = e.get("theme") if isinstance(e, dict) else None
    return th if th in THEMES else "hell"


def _folge(e):
    v = e.get("folgemodus") if isinstance(e, dict) else None
    return v if isinstance(v, bool) else True


def _ducking(e):
    v = e.get("ducking") if isinstance(e, dict) else None
    return v if isinstance(v, bool) else True


def _ducking_pause(e):
    v = e.get("ducking_pause") if isinstance(e, dict) else None
    return v if isinstance(v, bool) else True


def _ruhig(e):
    return isinstance(e, dict) and e.get("ruhig") is True


HELL_STANDARD = {"an": False, "min": 10, "max": 100, "nacht_von": "22:00", "nacht_bis": "06:30"}
_UHRZEIT = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


def _prozent(v):
    return isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 100


def _hell(e):
    """3054: einstellungen["helligkeit"] -> gueltige Werte (einzeln ungueltig -> Standard, min nie ueber max)."""
    h = e.get("helligkeit") if isinstance(e, dict) else None
    out = dict(HELL_STANDARD)
    if not isinstance(h, dict):
        return out
    if isinstance(h.get("an"), bool):
        out["an"] = h["an"]
    for k in ("min", "max"):
        if _prozent(h.get(k)):
            out[k] = h[k]
    out["min"] = min(out["min"], out["max"])
    for k in ("nacht_von", "nacht_bis"):
        if isinstance(h.get(k), str) and _UHRZEIT.match(h[k]):
            out[k] = h[k]
    return out


def _wach(e):
    """3188: vom Display gemeldete Modelle (einstellungen["wach"], raum.wach_speichern) -> ([{id, name}], aktive Kennung);
    nichts gemeldet (aelteres Display) oder kaputter Wert -> ([], "")."""
    w = e.get("wach") if isinstance(e, dict) else None
    w = raum.wach_modelle(w.get("modelle"), w.get("aktiv")) if isinstance(w, dict) else None
    return (w["modelle"], w["aktiv"]) if w else ([], "")


def _ansicht(e):
    """3188 dazu: wachwoerter [{id, name}] (leer = Display meldet nichts), wachwort_aktiv (Kennung, "" = unbekannt) und
    wake_word_modell = Kennung des Modells, das zum gespeicherten wake_word passt ("" = Standard oder kein Modell)."""
    name = _line(e.get("assistent"), NAME_MAX) or STANDARD_NAME
    sp = e.get("sprache") if e.get("sprache") in LANGS else ""
    ww = _line(e.get("wake_word"), WAKE_MAX)
    modelle, aktiv = _wach(e)
    kenn = raum.wach_kennung(ww)
    return {"sprache": sp, "theme": _theme(e), "wake_word": ww, "wake_word_standard": f"Hey {name}",
            "sprachen": list(LANGS), "grenzen": {"wake_word": WAKE_MAX},
            "wachwoerter": modelle, "wachwort_aktiv": aktiv,
            "wake_word_modell": kenn if kenn and any(m["id"] == kenn for m in modelle) else ""}


@router.get("/api/settings/raum/{did}/sprache")
def api_get(did: int, request: Request):
    """-> {sprache, wake_word, wake_word_standard, sprachen, grenzen}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse(_ansicht(e), headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/sprache")
async def api_put(did: int, request: Request):
    """{sprache?: ""|de|en|es|ru|th, wake_word?: Text (leer = Standard)} -> wie GET. Nur die genannten Schluessel, in einer
    Anweisung (jsonb ||)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not b or not set(b) <= {"sprache", "wake_word"} or any(not isinstance(v, str) for v in b.values()):
        return _bad(t("ungültige Anfrage"))
    teil = {}
    if "sprache" in b:
        if b["sprache"] and b["sprache"] not in LANGS:
            return _bad(t("ungültige Anfrage"))
        teil["sprache"] = b["sprache"]
    if "wake_word" in b:
        w = _line(b["wake_word"], WAKE_MAX + 1)
        if len(w) > WAKE_MAX:
            return _bad(t("Text zu lang"))
        teil["wake_word"] = w

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps(teil), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _bad("not found", 404)
    return JSONResponse(_ansicht(await run_in_threadpool(_einst, uid, did) or {}), headers=_NO_STORE)


@router.get("/api/settings/raum/{did}/theme")
def api_theme_get(did: int, request: Request):
    """-> {theme, themes}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse({"theme": _theme(e), "themes": list(THEMES)}, headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/theme")
async def api_theme_put(did: int, request: Request):
    """{theme: hell|dunkel|saga|sayuri|pergament} -> wie GET. Nur dieser Schluessel (jsonb ||)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not b or set(b) != {"theme"} or b["theme"] not in THEMES:
        return _bad(t("ungültige Anfrage"))

    # 3236: derselbe Weg wie Sprache und KI-Werkzeug (raum_ki.design_setzen) - legt das bisherige Design als theme_vorher ab
    if await run_in_threadpool(raum_ki.design_setzen, did, uid, b["theme"]) is None:
        return _bad("not found", 404)
    return JSONResponse({"theme": b["theme"], "themes": list(THEMES)}, headers=_NO_STORE)


def _layout_antwort(e):
    return {"layout": raum_layout.layout(e), "typen": raum_layout.typen(),
            "standard_kacheln": raum_layout.layout({})["kacheln"]}


@router.get("/api/settings/raum/{did}/layout")
def api_layout_get(did: int, request: Request):
    """-> {layout, typen, standard_kacheln}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse(_layout_antwort(e), headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/layout")
async def api_layout_put(did: int, request: Request):
    """{kacheln: [{typ, x, y, w, h}, ...] | null} -> wie GET. Streng geprueft (raum_layout.pruefen), sonst 400
    raum_layout_ungueltig mit grund. Nur dieser Schluessel (jsonb || bzw. - 'layout'); der Standard wird nicht gespeichert."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not b or set(b) != {"kacheln"}:
        return _bad(t("ungültige Anfrage"))
    k = None
    if b["kacheln"] is not None:
        k, grund = raum_layout.pruefen(b["kacheln"])
        if k is None:
            return JSONResponse({"error": t("Dieses Layout passt nicht ins Raster."), "code": "raum_layout_ungueltig", "grund": grund},
                                status_code=400, headers=_NO_STORE)
        if raum_layout.ist_standard(k):
            k = None
    wert = {"version": raum_layout.VERSION, "kacheln": k}

    def schreiben():
        with _db() as c, c:
            if k is None:
                return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) - 'layout' "
                                 "WHERE id=? AND uid=?", (did, uid)).rowcount
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps({"layout": wert}), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _bad("not found", 404)
    return JSONResponse(_layout_antwort({"layout": wert} if k else {}), headers=_NO_STORE)


@router.get("/api/settings/raum/{did}/folgemodus")
def api_folge_get(did: int, request: Request):
    """-> {folgemodus}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse({"folgemodus": _folge(e)}, headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/folgemodus")
async def api_folge_put(did: int, request: Request):
    """{folgemodus: bool} -> wie GET. Nur dieser Schluessel (jsonb ||)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not b or set(b) != {"folgemodus"} or not isinstance(b["folgemodus"], bool):
        return _bad(t("ungültige Anfrage"))

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps({"folgemodus": b["folgemodus"]}), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _bad("not found", 404)
    return JSONResponse({"folgemodus": b["folgemodus"]}, headers=_NO_STORE)


@router.get("/api/settings/raum/{did}/ducking")
def api_ducking_get(did: int, request: Request):
    """-> {ducking}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse({"ducking": _ducking(e)}, headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/ducking")
async def api_ducking_put(did: int, request: Request):
    """{ducking: bool} -> wie GET. Nur dieser Schluessel (jsonb ||)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not b or set(b) != {"ducking"} or not isinstance(b["ducking"], bool):
        return _bad(t("ungültige Anfrage"))

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps({"ducking": b["ducking"]}), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _bad("not found", 404)
    return JSONResponse({"ducking": b["ducking"]}, headers=_NO_STORE)


@router.get("/api/settings/raum/{did}/ducking_pause")
def api_ducking_pause_get(did: int, request: Request):
    """-> {ducking_pause}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse({"ducking_pause": _ducking_pause(e)}, headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/ducking_pause")
async def api_ducking_pause_put(did: int, request: Request):
    """{ducking_pause: bool} -> wie GET. Nur dieser Schluessel (jsonb ||)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not b or set(b) != {"ducking_pause"} or not isinstance(b["ducking_pause"], bool):
        return _bad(t("ungültige Anfrage"))

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps({"ducking_pause": b["ducking_pause"]}), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _bad("not found", 404)
    return JSONResponse({"ducking_pause": b["ducking_pause"]}, headers=_NO_STORE)


@router.get("/api/settings/raum/{did}/ruhig")
def api_ruhig_get(did: int, request: Request):
    """-> {ruhig}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse({"ruhig": _ruhig(e)}, headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/ruhig")
async def api_ruhig_put(did: int, request: Request):
    """{ruhig: bool} -> wie GET. Nur dieser Schluessel (jsonb ||)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not b or set(b) != {"ruhig"} or not isinstance(b["ruhig"], bool):
        return _bad(t("ungültige Anfrage"))

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps({"ruhig": b["ruhig"]}), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _bad("not found", 404)
    return JSONResponse({"ruhig": b["ruhig"]}, headers=_NO_STORE)


@router.get("/api/settings/raum/{did}/helligkeit")
def api_hell_get(did: int, request: Request):
    """-> {an, min, max, nacht_von, nacht_bis}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse(_hell(e), headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/helligkeit")
async def api_hell_put(did: int, request: Request):
    """{an, min, max, nacht_von, nacht_bis} (alle fuenf) -> wie GET. Nur dieser Schluessel (jsonb ||)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if (not b or set(b) != set(HELL_STANDARD) or not isinstance(b["an"], bool) or not _prozent(b["min"])
            or not _prozent(b["max"]) or b["min"] > b["max"]
            or not all(isinstance(b[k], str) and _UHRZEIT.match(b[k]) for k in ("nacht_von", "nacht_bis"))):
        return _bad(t("ungültige Anfrage"))
    neu = {k: b[k] for k in HELL_STANDARD}

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps({"helligkeit": neu}), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _bad("not found", 404)
    return JSONResponse(neu, headers=_NO_STORE)


def _erledigt_antwort(e):
    return {"erledigt_min": raum_seiten.erledigt_min(e), "max": raum_seiten.ERLEDIGT_MIN_MAX}


@router.get("/api/settings/raum/{did}/erledigt")
def api_erledigt_get(did: int, request: Request):
    """-> {erledigt_min, max}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einst(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse(_erledigt_antwort(e), headers=_NO_STORE)


@router.put("/api/settings/raum/{did}/erledigt")
async def api_erledigt_put(did: int, request: Request):
    """{erledigt_min: 0..1440} -> wie GET. Nur dieser Schluessel (jsonb ||)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    v = b.get("erledigt_min") if isinstance(b, dict) else None
    if not b or set(b) != {"erledigt_min"} or isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= raum_seiten.ERLEDIGT_MIN_MAX:
        return _bad(t("ungültige Anfrage"))

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps({"erledigt_min": v}), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _bad("not found", 404)
    return JSONResponse(_erledigt_antwort({"erledigt_min": v}), headers=_NO_STORE)


@router.get("/api/raum/v1/einstellungen")
async def api_display(dev: dict = Depends(raum_device)):
    """Fuer das Display: {assistent, wake_word (leer = Standard), wake_word_standard, sprache ("" = automatisch)}."""
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    a = _ansicht(e)
    return JSONResponse({"assistent": _line(e.get("assistent"), NAME_MAX) or STANDARD_NAME, "wake_word": a["wake_word"],
                         "wake_word_standard": a["wake_word_standard"], "sprache": a["sprache"],
                         "theme": a["theme"], "folgemodus": _folge(e), "ruhig": _ruhig(e),
                         "ducking": _ducking(e), "ducking_pause": _ducking_pause(e), "helligkeit": _hell(e)}, headers=_NO_STORE)


def _zustand(dev):
    """Felder fuer /zustand (3018): wirksame Sprache wie raum_ki._sprache ohne Angabe, Name wie raum_ki.assistent.
    3188: wake_word wie gespeichert (Text, "" = Standard); das Display sucht dazu selbst ein Modell (sonst Standard)."""
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    return {"sprache": raum_ki._sprache(dev, {}), "assistent": raum_ki.assistent(dev)[0], "theme": _theme(e),
            "wake_word": _line(e.get("wake_word"), WAKE_MAX),      # 3188: "" = Standard-Modell des Displays
            "folgemodus": _folge(e), "ruhig": _ruhig(e), "ducking": _ducking(e), "ducking_pause": _ducking_pause(e), "helligkeit": _hell(e),
            "layout": raum_layout.layout(e)}


raum_daten.zustand_zusatz(_zustand)
