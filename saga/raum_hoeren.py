"""Raumdisplay: Spracherkennung ueber Saga als Rueckfall (Bugs-DB 2972, Plan "Raumdisplay Stufe 1" Abschnitt 5 Punkt 2).

Das Display erkennt Sprache normalerweise selbst (faster-whisper auf dem Tablet). Reicht das nicht, kann der Besitzer je
Display einschalten, dass das Display die Aufnahme an Saga schickt - Saga reicht sie an den Diktat-Dienst des Admins
(Einstellung ai_stt, saga.ai_stt) weiter und gibt nur den Text zurueck. Standard: aus. Das Display steht im Gastnetz
und erreicht nur Saga; den Text gibt es danach selbst an den Sprach-Endpunkt (Ticket 6).

POST /api/raum/v1/hoeren (nur sgr_ ueber raum.raum_device: Sperren, Entkoppeln, Admin-Schalter "raum" und die strenge
2FA-Sperre greifen vorher) - roher Koerper wie POST /api/ai/transcribe (audio/ogg | audio/wav, Query lang) ->
{text, dur, lang, cut}. Reihenfolge: Schalter des Displays aus -> 403 raum_hoeren_aus; Diktat vom Admin nicht
eingerichtet -> 503 raum_hoeren_nicht_eingerichtet; lang ungueltig -> 400 lang; danach ai_stt.durchreichen mit dem
Besitzer als uid (Kontingent wie sein Web-Diktat: 30/h und 120/Tag gemeinsam fuer Web und alle seine Displays, 2
serverweit; Messwert im Pool stt des Besitzers; gleichzeitig (2992) hat jedes Display einen eigenen Platz neben dem
Web-Platz des Besitzers - 1 je Display, hoechstens ai_stt.DISPLAY_PER_USER je Besitzer, sonst 409 busy) und denselben
Fehlercodes (format, empty, too_long, too_big, busy, full, rate, slow, blocked, timeout, upstream). Ton und Text landen nie auf der
Platte, in der Datenbank oder im Log.
Hinweis (3109, whisper_hinweis): in de/en geht ein "prompt" mit gaengigen Einkaufswoertern mit, bei einem Dienst im eigenen
Netz auch die Eintraege der freigegebenen Listen dieses Displays (saga.raum_woerter); gilt ebenso fuer Echo-Dots.

Zusaetzlich zur Freigabe fuer Displays (Admin-Schalter "raum" samt Gruppen, geprueft bei jeder Anfrage in
raum.raum_device) und dem Schalter des Besitzers je Display gelten fuer den Besitzer (Ticket 2990, Entscheidung 01.12.):
  - Faehigkeit "ai" (caps.can: KI-Gruppe des Admins) - ohne sie 403 raum_hoeren_keine_ki, verfuegbar false;
  - ai_prefs.dictation = "device" ("Diktat nur auf dem Geraet" in Einstellungen > Assistent): dann geht keine Aufnahme an den
    Server, auch nicht ueber ein Display -> 403 raum_hoeren_nur_geraet, verfuegbar false.
Beide Pruefungen laufen vor dem Lesen des Koerpers UND direkt vor dem Senden (Haken pruefe in ai_stt.durchreichen): Wird
waehrend des Hochladens die Gruppe entzogen oder "nur auf dem Geraet" eingeschaltet, geht nichts an den Dienst. GET
/api/raum/v1/hoeren und die Settings-API melden den Grund ("grund", dazu "grund_hinweis" in der Sprache der Anfrage und
"grund_einstellung" - die Stelle, an der der Besitzer es aendert; nur_geraet: "ai_dictation", keine_ki: null = Admin).
NICHT gilt weiter: die Einwilligung pro KI-Ziel (ai_saga.consent_ok) aus ai_stt._precheck - sie gilt dem KI-Endpunkt,
nicht dem Diktat-Dienst; an ihrer Stelle bindet die Zielbindung (unten) die Zustimmung je Display an den Dienst.

Schalter: raum_device.einstellungen["whisper_rueckfall"] (true/false; fehlt = aus). Setzen nur ueber die Einstellungen
des Besitzers (Sitzung + X-Saga, GET/PUT /api/settings/raum/{id}/hoeren, fremdes Display 404, sgr_ dort 403 raum_scope
durch raum.Sperre). Geschrieben wird in EINER Anweisung mit jsonb || - andere Schluessel (Freigaben aus saga.raum_daten,
Assistentenname ...) bleiben unberuehrt. GET /api/raum/v1/hoeren sagt dem Display, ob es Audio schicken soll.

Zustimmung an das Ziel gebunden (wie der Hinweis im Web "je Geraet, Weg und Ziel", static/saga.js dictKey): Beim
Einschalten speichert Saga in derselben Anweisung einstellungen["whisper_ziel"] = {"host", "net"} des Diktat-Dienstes
(host = Host[:Port] ohne Zugangsdaten, net = "home" | "internet" wie im Hinweis, ai_saga.endpoint_hint). Weicht das
aktuelle Ziel ab - der Admin hat den Dienst gewechselt, der Name zeigt jetzt ins Internet (left_home) o. ae. -, antwortet
POST /api/raum/v1/hoeren 403 raum_hoeren_ziel_neu, bevor Ton gelesen oder gesendet wird, bis der Besitzer neu
bestaetigt (PUT {an: true}). Schalter ohne gespeichertes Ziel (vor dieser Regel eingeschaltet) gelten ebenso als "neu
bestaetigen". PUT darf das gesehene Ziel mitschicken ({an: true, ziel: {...}} aus GET); stimmt es nicht mehr, wird
nichts gespeichert (409 raum_hoeren_ziel_neu mit der neuen Ansicht) - so bestaetigt niemand ein Ziel, das er nie gesehen
hat."""
import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga import ai_stt, i18n
from saga.core import _api_guard, _bad, _body, _json_load, t
from saga import raum_daten
from saga.raum import raum_device

router = APIRouter()

SCHLUESSEL = "whisper_rueckfall"           # in raum_device.einstellungen
CODE_AUS = "raum_hoeren_aus"               # 403: Schalter des Displays aus (Standard)
CODE_NICHT_EINGERICHTET = "raum_hoeren_nicht_eingerichtet"   # 503: Diktat-Dienst vom Admin nicht eingerichtet
CODE_ZIEL_NEU = "raum_hoeren_ziel_neu"     # 403 (POST) / 409 (PUT mit veraltetem ziel): Ziel geaendert, neu bestaetigen
CODE_KEINE_KI = "raum_hoeren_keine_ki"     # 403: Besitzer hat die Faehigkeit "ai" (KI-Gruppe des Admins) nicht
CODE_NUR_GERAET = "raum_hoeren_nur_geraet"  # 403: Besitzer hat "Diktat nur auf dem Geraet" (ai_prefs.dictation=device) an
ZIEL = "whisper_ziel"                      # in raum_device.einstellungen: {"host", "net"} beim Einschalten
NO_STORE = ai_stt.NO_STORE
LOG_TAG = " raum"                          # Zusatz an den Logzeilen von ai_stt (nur Zahlen davor)


def an(dev):
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    return e.get(SCHLUESSEL) is True


def ziel(c=None):
    """Aktuelles Ziel des Diktat-Dienstes -> {"host", "net"} oder None (nicht eingerichtet)."""
    c = c if c is not None else ai_stt.cfg()
    h = ai_stt.hint(c) if ai_stt.configured(c) else None
    return {"host": h.get("host") or "", "net": h.get("net") or ""} if h else None


def ziel_neu(e, c=None):
    """Schalter an, aber die Zustimmung galt einem anderen (oder keinem gespeicherten) Ziel?"""
    if not isinstance(e, dict) or e.get(SCHLUESSEL) is not True:
        return False
    jetzt = ziel(c)
    alt = e.get(ZIEL)
    return jetzt is not None and not (isinstance(alt, dict) and alt.get("host") == jetzt["host"] and alt.get("net") == jetzt["net"])


def verfuegbar(c=None, g=None):
    """Diktat eingerichtet, Ziel gerade erlaubt und mindestens ein Format angenommen (wie status.stt.on); g = grund()
    des Besitzers - mit Grund nie verfuegbar."""
    c = c if c is not None else ai_stt.cfg()
    return g is None and ai_stt.configured(c) and not ai_stt.blocked_now(c) and bool(ai_stt.formats_of(c))


def grund(uid):
    """Gilt fuer den Besitzer etwas, das den Rueckfall sperrt? -> None | CODE_KEINE_KI | CODE_NUR_GERAET (blockierend,
    Datenbank - nicht im Event-Loop aufrufen)."""
    from saga import ai_saga, caps
    if not caps.can(uid, "ai"):
        return CODE_KEINE_KI
    with _db() as c:
        if ai_saga._load_prefs(c, uid)["dictation"] == "device":
            return CODE_NUR_GERAET
    return None


def grund_text(g):
    if g == CODE_KEINE_KI:
        return t("Dein Konto darf den KI-Assistenten nicht nutzen (KI-Gruppe des Admins) – damit geht auch die Spracherkennung über Saga für Raumdisplays nicht. Bitte den Admin fragen.")
    if g == CODE_NUR_GERAET:
        return t("„Diktat nur auf dem Gerät“ ist in deinen Einstellungen (Assistent) eingeschaltet – dann geht keine Aufnahme an den Server, auch nicht von einem Raumdisplay. Schalte es dort aus, wenn die Spracherkennung über Saga laufen soll.")
    return ""


def grund_einstellung(g):
    """Wo der Besitzer es aendern kann: "ai_dictation" = Einstellungen > Assistent > "Diktat nur auf dem Geraet"; None = beim Admin."""
    return "ai_dictation" if g == CODE_NUR_GERAET else None


def _grund_fehler(g):
    return _fehler(403, g, grund_text(g))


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


def sperre(dev, c=None):
    """Die eine Wahrheit fuer "darf dieses Display jetzt Audio an Saga schicken?" -> None (ja) oder Fehlerantwort:
    Schalter aus (403), Dienst nicht eingerichtet (503), Ziel neu (403), Besitzer ohne ai / nur Geraet (403). POST /hoeren
    und das Feld hoeren in /zustand rechnen beide hiermit (blockierend: Datenbank)."""
    if not an(dev):
        return _fehler(403, CODE_AUS, t("Spracherkennung über Saga ist für dieses Raumdisplay ausgeschaltet."))
    c = c if c is not None else ai_stt.cfg()
    r = _gebunden(dev.get("einstellungen"), c)
    if r is not None:
        return r
    g = grund(dev["uid"])
    return _grund_fehler(g) if g is not None else None


def _zustand(dev):
    """Feld fuer /zustand (3046): hoeren = POST /hoeren wuerde jetzt angenommen (Schalter an, Dienst eingerichtet, Ziel
    bestaetigt, Besitzer darf). Das Display liest es alle zustand_s statt GET /hoeren alle 10 Minuten."""
    return {"hoeren": sperre(dev) is None}


raum_daten.zustand_zusatz(_zustand)


# --- Endpunkte fuer das Display (nur sgr_) -------------------------------------------------------------------------
@router.get("/api/raum/v1/hoeren")
async def api_hoeren_status(dev: dict = Depends(raum_device)):
    """-> {an, verfuegbar, grund, grund_hinweis, grund_einstellung, ziel_neu, formate, max_s, max_bytes, sprachen}: Soll das
    Display Audio statt Text schicken? grund: null | raum_hoeren_keine_ki | raum_hoeren_nur_geraet (dann verfuegbar false).
    formate nur, wenn an, verfuegbar und nicht ziel_neu."""
    c = await run_in_threadpool(ai_stt.cfg)
    g = await run_in_threadpool(grund, dev["uid"])
    neu = ziel_neu(dev.get("einstellungen"), c)
    ok = an(dev) and verfuegbar(c, g) and not neu
    return JSONResponse({"an": an(dev), "verfuegbar": verfuegbar(c, g), "grund": g, "grund_hinweis": grund_text(g) or None,
                         "grund_einstellung": grund_einstellung(g), "ziel_neu": neu,
                         "formate": ai_stt.formats_of(c) if ok else [],
                         "max_s": ai_stt.MAX_S, "max_bytes": ai_stt.MAX_BYTES, "sprachen": list(ai_stt.LANGS)},
                        headers=NO_STORE)


@router.post("/api/raum/v1/hoeren")
async def api_hoeren(request: Request, dev: dict = Depends(raum_device)):
    """Rohe Aufnahme (audio/ogg | audio/wav, Query lang) -> {text, dur, lang, cut} - wie POST /api/ai/transcribe,
    Kontingent des Besitzers."""
    c = await run_in_threadpool(ai_stt.cfg)
    e = dev.get("einstellungen")
    r = await run_in_threadpool(sperre, dev, c)                  # vor jedem Lesen des Koerpers: nichts geht raus
    if r is not None:
        return r
    lang = _sprache(request, dev, c)
    if lang is None:
        return ai_stt._err(400, "lang")

    async def frisch_pruefen(frisch):
        r = _gebunden(e, frisch)
        if r is None:
            g2 = await run_in_threadpool(grund, dev["uid"])
            r = _grund_fehler(g2) if g2 is not None else None
        return r
    # pruefe: dieselben Pruefungen noch einmal mit frischer Einstellung direkt vor dem Senden - wechselt der Admin den
    # Dienst, wird dem Besitzer die KI-Gruppe entzogen oder schaltet er "Diktat nur auf dem Geraet" ein, waehrend die
    # Aufnahme hochgeladen wird, geht nichts an den Dienst (Pruefer 2972, Ticket 2990)
    hw = await run_in_threadpool(whisper_hinweis, dev, lang, c)
    return await ai_stt.durchreichen(request, dev["uid"], lang, c, tag=LOG_TAG, pruefe=frisch_pruefen, dev=dev["id"], prompt=hw)


def whisper_hinweis(dev, lang, c):
    """3109: Hinweis (Whisper "prompt") fuer die Erkennung dieses Geraets (Display oder Echo): gaengige Einkaufswoerter, die
    Eintraege seiner freigegebenen Listen nur, wenn der Dienst im eigenen Netz liegt (saga.raum_woerter). Ein Fehler kostet
    nur den Hinweis, nie das Diktat (blockierend: im Threadpool aufrufen)."""
    from saga import raum_woerter
    try:
        h = ai_stt.hint(c) if ai_stt.configured(c) else None
        return raum_woerter.whisper_hinweis(dev, lang, mit_listen=bool(h) and h.get("net") == "home")
    except Exception as ex:  # noqa: BLE001 - nie Inhalte loggen
        print(f"raum: Whisper-Hinweis {type(ex).__name__}", flush=True)
        return ""


def _gebunden(e, c):
    """-> None (eingerichtet, Ziel wie bestaetigt) oder Fehlerantwort (503 nicht eingerichtet, 403 Ziel neu)."""
    if not ai_stt.configured(c):
        return _fehler(503, CODE_NICHT_EINGERICHTET, t("Spracherkennung über Saga ist auf diesem Server nicht eingerichtet."))
    if ziel_neu(e, c):
        return _fehler(403, CODE_ZIEL_NEU, t("Der Diktat-Dienst hat sich geändert – die Spracherkennung über Saga muss in den Einstellungen des Raumdisplays neu bestätigt werden."))
    return None


# --- Einstellungen des Besitzers (Sitzung + X-Saga; Oberflaeche: Ticket 3) ----------------------------------------
def _einstellungen(uid, did):
    """-> einstellungen (dict) des eigenen Displays oder None (gibt es nicht / fremd)."""
    with _db() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    if not r:
        return None
    return r[0] if isinstance(r[0], dict) else (_json_load(r[0], {}) or {})


def setzen(uid, did, wert, z=None):
    """Schalter setzen -> True, wenn es das Display (von uid) gibt. Einschalten bindet die Zustimmung an das Ziel z
    (Standard: das aktuelle; None, wenn nicht eingerichtet - gilt dann spaeter als "neu bestaetigen"). Nur diese
    Schluessel, in einer Anweisung (jsonb ||)."""
    teil = {SCHLUESSEL: bool(wert)}
    if wert:
        teil[ZIEL] = z if z is not None else ziel()
    with _db() as c, c:
        return bool(c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                              "WHERE id=? AND uid=?", (json.dumps(teil), did, uid)).rowcount)


def _ansicht(e, uid):
    """-> {an, verfuegbar, grund, grund_hinweis, grund_einstellung, ziel_neu, ziel, hinweis}: hinweis beschreibt immer das
    aktuelle Ziel (ziel, None = nicht eingerichtet); ziel_neu = Schalter an, Zustimmung galt einem anderen Ziel; grund =
    Sperre beim Besitzer (keine KI-Faehigkeit / Diktat nur auf dem Geraet), dann ist verfuegbar false - die Oberflaeche
    zeigt beim Einschalten grund_hinweis (Einschalten wird trotzdem gespeichert, wirkt aber erst ohne Grund)."""
    c = ai_stt.cfg()
    g = grund(uid)
    return {"an": e.get(SCHLUESSEL) is True, "verfuegbar": verfuegbar(c, g), "grund": g, "grund_hinweis": grund_text(g) or None,
            "grund_einstellung": grund_einstellung(g), "ziel_neu": ziel_neu(e, c), "ziel": ziel(c), "hinweis": hinweis(c)}


@router.get("/api/settings/raum/{did}/hoeren")
def api_settings_get(did: int, request: Request):
    """-> {an, verfuegbar, grund, grund_hinweis, grund_einstellung, ziel_neu, ziel, hinweis}"""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    e = _einstellungen(uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse(_ansicht(e, uid), headers=NO_STORE)


@router.put("/api/settings/raum/{did}/hoeren")
async def api_settings_put(did: int, request: Request):
    """{an: true|false, ziel?: {host, net} aus GET} -> wie GET. Einschalten bindet an das aktuelle Ziel; ein
    mitgeschicktes, inzwischen veraltetes ziel -> 409 raum_hoeren_ziel_neu mit der neuen Ansicht, nichts gespeichert.
    Andere Schluessel in einstellungen bleiben."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if (not isinstance(b, dict) or "an" not in b or not set(b) <= {"an", "ziel"} or not isinstance(b["an"], bool)
            or ("ziel" in b and not isinstance(b["ziel"], dict))):
        return _bad(t("ungültige Anfrage"))
    e = await run_in_threadpool(_einstellungen, uid, did)
    if e is None:
        return _bad("not found", 404)
    from saga import raum
    if not b["an"] and await run_in_threadpool(raum.ist_echo, uid, did):   # ohne Spracherkennung versteht ein Echo nichts
        return JSONResponse({"error": t("Ein Echo versteht ohne Spracherkennung über Saga nichts, sie lässt sich deshalb nicht ausschalten."),
                             "code": "raum_echo_hoeren"}, status_code=409, headers=NO_STORE)
    jetzt = await run_in_threadpool(ziel)
    if b["an"] and "ziel" in b and (jetzt is None or b["ziel"].get("host") != jetzt["host"] or b["ziel"].get("net") != jetzt["net"]):
        d = dict(await run_in_threadpool(_ansicht, e, uid), code=CODE_ZIEL_NEU,
                 error=t("Der Diktat-Dienst hat sich geändert – bitte den neuen Hinweis lesen und erneut bestätigen."))
        return JSONResponse(d, status_code=409, headers=NO_STORE)
    if not await run_in_threadpool(setzen, uid, did, b["an"], jetzt):
        return _bad("not found", 404)
    e = await run_in_threadpool(_einstellungen, uid, did)
    if e is None:
        return _bad("not found", 404)
    return JSONResponse(await run_in_threadpool(_ansicht, e, uid), headers=NO_STORE)
