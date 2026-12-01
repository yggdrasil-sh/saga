"""Raumdisplay: Spracherkennung ueber Saga als Rueckfall (Bugs-DB 2972, Plan "Raumdisplay Stufe 1" Abschnitt 5 Punkt 2).

Das Display erkennt Sprache normalerweise selbst (faster-whisper auf dem Tablet). Reicht das nicht, kann der Besitzer je
Display einschalten, dass das Display die Aufnahme an Saga schickt - Saga reicht sie an den Diktat-Dienst des Admins
(Einstellung ai_stt, saga.ai_stt) weiter und gibt nur den Text zurueck. Standard: aus. Das Display steht im Gastnetz
und erreicht nur Saga; den Text gibt es danach selbst an den Sprach-Endpunkt (Ticket 6).

POST /api/raum/v1/hoeren (nur sgr_ ueber raum.raum_device: Sperren, Entkoppeln, Admin-Schalter "raum" und die strenge
2FA-Sperre greifen vorher) - roher Koerper wie POST /api/ai/transcribe (audio/ogg | audio/wav, Query lang) ->
{text, dur, lang, cut}. Reihenfolge: Schalter des Displays aus -> 403 raum_hoeren_aus; Diktat vom Admin nicht
eingerichtet -> 503 raum_hoeren_nicht_eingerichtet; lang ungueltig -> 400 lang; danach ai_stt.durchreichen mit dem
Besitzer als uid (dieselben Grenzen und dasselbe Kontingent wie sein Web-Diktat: 1 gleichzeitig je Person - auch ueber
mehrere Displays -, 2 serverweit, 30/h, 120/Tag; Messwert im Pool stt des Besitzers) und denselben Fehlercodes
(format, empty, too_long, too_big, busy, full, rate, slow, blocked, timeout, upstream). Ton und Text landen nie auf der
Platte, in der Datenbank oder im Log.

Was von ai_stt._precheck NICHT gilt (die Freigabe fuer Displays ist der Admin-Schalter "raum" samt Gruppen, geprueft bei
jeder Anfrage in raum.raum_device, dazu der Schalter des Besitzers je Display):
  - Faehigkeit "ai" (KI-Assistent eingerichtet + Gruppe): betrifft das Sprachmodell der Kollegin, nicht den
    Diktat-Dienst; der Sprach-Endpunkt der Displays bekommt eine eigene "Raumdisplay-KI" (Plan 5.5).
  - Einwilligung der Kollegin (ai_saga.consent_ok): gilt dem KI-Endpunkt (Host gebunden), nicht dem Diktat-Dienst. Die
    Einwilligung fuer diesen Weg ist der Schalter je Display mit dem Hinweis "Audio verlaesst dann das Tablet".
  - ai_prefs.dictation = "device": Einstellung fuer die Diktat-Knoepfe in Web und Apps; der Schalter je Display ist die
    genauere, ausdrueckliche Wahl fuer genau dieses Geraet.

Schalter: raum_device.einstellungen["whisper_rueckfall"] (true/false; fehlt = aus). Setzen nur ueber die Einstellungen
des Besitzers (Sitzung + X-Saga, GET/PUT /api/settings/raum/{id}/hoeren, fremdes Display 404, sgr_ dort 403 raum_scope
durch raum.Sperre). Geschrieben wird in EINER Anweisung mit jsonb || - andere Schluessel (Freigaben aus saga.raum_daten,
Assistentenname ...) bleiben unberuehrt. GET /api/raum/v1/hoeren sagt dem Display, ob es Audio schicken soll."""
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga import ai_stt, i18n
from saga.core import _api_guard, _bad, _body, _json_load, t
from saga.raum import raum_device

router = APIRouter()

SCHLUESSEL = "whisper_rueckfall"           # in raum_device.einstellungen
CODE_AUS = "raum_hoeren_aus"               # 403: Schalter des Displays aus (Standard)
CODE_NICHT_EINGERICHTET = "raum_hoeren_nicht_eingerichtet"   # 503: Diktat-Dienst vom Admin nicht eingerichtet
NO_STORE = ai_stt.NO_STORE
LOG_TAG = " raum"                          # Zusatz an den Logzeilen von ai_stt (nur Zahlen davor)


def an(dev):
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    return e.get(SCHLUESSEL) is True


def verfuegbar(c=None):
    """Diktat eingerichtet, Ziel gerade erlaubt und mindestens ein Format angenommen (wie status.stt.on)."""
    c = c if c is not None else ai_stt.cfg()
    return ai_stt.configured(c) and not ai_stt.blocked_now(c) and bool(ai_stt.formats_of(c))


def hinweis(c=None):
    """Hinweis fuer den Schalter in "Meine Raumdisplays" (Ticket 3 zeigt ihn nur an) - in der Sprache der Anfrage."""
    c = c if c is not None else ai_stt.cfg()
    h = ai_stt.hint(c) if ai_stt.configured(c) else None
    if not h:
        return t("Audio verlässt dann das Tablet: Saga reicht Aufnahmen an den Diktat-Dienst weiter. Saga speichert sie nicht.")
    if h.get("net") == "home":
        return t("Audio verlässt dann das Tablet: Saga reicht Aufnahmen an {where} weiter, dort werden sie zu Text. Saga speichert sie nicht.",
                 where=h.get("label") or h.get("host") or "")
    return t("Audio verlässt dann das Tablet: Saga reicht Aufnahmen übers Internet an {where} weiter, dort werden sie zu Text. Saga speichert sie nicht.",
             where=ai_stt.where_to(h))


def _fehler(status, code, msg):
    return JSONResponse({"error": msg, "code": code}, status_code=status, headers=NO_STORE)


def _sprache(request, dev, c):
    """Query lang (ungueltig -> None) > Sprache des Displays (einstellungen.sprache) > Admin > Sprache der Anfrage
    (= Besitzerkonto, raum.raum_device setzt sie) > en."""
    q = request.query_params.get("lang")
    if q is not None:
        return q if q in ai_stt.LANGS else None
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    if e.get("sprache") in ai_stt.LANGS:
        return e["sprache"]
    if c.get("language") in ai_stt.LANGS:
        return c["language"]
    cur = i18n.get_lang()
    return cur if cur in ai_stt.LANGS else "en"


# --- Endpunkte fuer das Display (nur sgr_) -------------------------------------------------------------------------
@router.get("/api/raum/v1/hoeren")
async def api_hoeren_status(dev: dict = Depends(raum_device)):
    """-> {an, verfuegbar, formate, max_s, max_bytes, sprachen}: Soll das Display Audio statt Text schicken?"""
    c = await run_in_threadpool(ai_stt.cfg)
    ok = an(dev) and verfuegbar(c)
    return JSONResponse({"an": an(dev), "verfuegbar": verfuegbar(c), "formate": ai_stt.formats_of(c) if ok else [],
                         "max_s": ai_stt.MAX_S, "max_bytes": ai_stt.MAX_BYTES, "sprachen": list(ai_stt.LANGS)},
                        headers=NO_STORE)


@router.post("/api/raum/v1/hoeren")
async def api_hoeren(request: Request, dev: dict = Depends(raum_device)):
    """Rohe Aufnahme (audio/ogg | audio/wav, Query lang) -> {text, dur, lang, cut} - wie POST /api/ai/transcribe,
    Kontingent des Besitzers."""
    if not an(dev):
        return _fehler(403, CODE_AUS, t("Spracherkennung über Saga ist für dieses Raumdisplay ausgeschaltet."))
    c = await run_in_threadpool(ai_stt.cfg)
    if not ai_stt.configured(c):
        return _fehler(503, CODE_NICHT_EINGERICHTET, t("Spracherkennung über Saga ist auf diesem Server nicht eingerichtet."))
    lang = _sprache(request, dev, c)
    if lang is None:
        return ai_stt._err(400, "lang")
    return await ai_stt.durchreichen(request, dev["uid"], lang, c, tag=LOG_TAG)


# --- Einstellungen des Besitzers (Sitzung + X-Saga; Oberflaeche: Ticket 3) ----------------------------------------
def _einstellungen(uid, did):
    """-> einstellungen (dict) des eigenen Displays oder None (gibt es nicht / fremd)."""
    with _db() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    if not r:
        return None
    return r[0] if isinstance(r[0], dict) else (_json_load(r[0], {}) or {})


def setzen(uid, did, wert):
    """Schalter setzen -> True, wenn es das Display (von uid) gibt. Nur dieser Schluessel, in einer Anweisung."""
    with _db() as c, c:
        return bool(c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                              "WHERE id=? AND uid=?", (json.dumps({SCHLUESSEL: bool(wert)}), did, uid)).rowcount)


def _ansicht(e):
    c = ai_stt.cfg()
    return {"an": e.get(SCHLUESSEL) is True, "verfuegbar": verfuegbar(c), "hinweis": hinweis(c)}


@router.get("/api/settings/raum/{did}/hoeren")
def api_settings_get(did: int, request: Request):
    """-> {an, verfuegbar, hinweis}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einstellungen(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse(_ansicht(e), headers=NO_STORE)


@router.put("/api/settings/raum/{did}/hoeren")
async def api_settings_put(did: int, request: Request):
    """{an: true|false} -> wie GET. Andere Schluessel in einstellungen bleiben."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if not isinstance(b, dict) or set(b) != {"an"} or not isinstance(b["an"], bool):
        return _bad(t("ungültige Anfrage"))
    if not await run_in_threadpool(setzen, uid, did, b["an"]):
        return _bad("not found", 404)
    e = await run_in_threadpool(_einstellungen, uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse(await run_in_threadpool(_ansicht, e), headers=NO_STORE)
