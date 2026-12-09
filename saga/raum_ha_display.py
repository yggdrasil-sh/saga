"""Raumdisplay: Home Assistant auf der Seite des Displays (Bugs-DB 2962, Plan "Raumdisplay Stufe 1" Abschnitte 1.4/1.6).

Haengt das Backend ein: raum_ki.HA = raum_ha.SagaHa() (hier, weil raum_ha raum_ki importiert - kein Zyklus). Werkzeuge
ha_aktion/ha_anzeige, Schnellweg und Rueckgaengig liegen in saga.raum_ki; hier dazu:

GET /api/raum/v1/zustand?kann=ha (raum_daten.zustand_zusatz) - nur mit "ha" in kann (aeltere Displays zeigen "aktionen"
  als Knoepfe, koennen sie aber noch nicht ausloesen; ohne kann bleiben beide Listen leer wie bisher und Saga fragt HA nicht):
  aktionen     [{id, name, wirkung, art, zustand, erreichbar}]  freigegebene Aktionen dieses Displays (Knoepfe; 3289: je
               Freigabe ein Knopf je Aktion, darf sie umschalten nur der Umschalt-Knopf - Format wie bisher);
               art = Domain ("light", "scene", ...), zustand = roher HA-Zustand ("on", "off", "playing", ...) oder "";
               "" auch bei Domaenen ohne An/Aus-Zustand (scene, ...; erreichbar dann true) und wenn nicht lesbar
               (erreichbar false). Gelesen wird nur die Entitaet einer auf DIESEM Display freigegebenen Aktion, nur lesend
               (SagaHa.zustand_aktion), eine Entitaet = ein HA-Aufruf, im selben Zwischenspeicher wie die Anzeigen.
  ha_anzeigen  [{id, name, art, zustand, einheit, erreichbar}]  freigegebene Anzeigen - Zustand und Einheit aus HA
  Mit "medien" in kann (3051, saga.raum_medien) entfallen darin die Medien-Knoepfe (play/pause/weiter/zurueck/lauter/leiser/stop)
  und die Player-Anzeigen: die Kachel "Jetzt laeuft" uebernimmt sie; Ein/Aus-Knoepfe bleiben.
  Nie Token, Adresse oder entity_id. Nach einer erfolgreichen Aktion (Knopf, Rueckgaengig, Sprache) wird der Wert der
  Entitaet verworfen (raum_ki.AKTION_HAKEN), das naechste /zustand liest neu. Werte je Konto und Entitaet ANZEIGE_S zwischengespeichert; antwortet HA nicht, fragt
  Saga fuer dieses Konto PAUSE_S nicht mehr (erreichbar: false), damit /zustand nicht an Zeitlimits haengt.
POST /api/raum/v1/ha/aktion {id} -> {ok, aktion, sagen, rueckgaengig, gueltig, zustand_erwartet ("on"/"off"/"")} - Knopf: genau die freigegebene Aktion
  mit dieser id auf DIESEM Display (raum_ki.ha_ausfuehren: Sperren, SagaHa prueft erneut). Rate-Limit der schreibenden
  Display-Aufrufe (raum_daten). Fehler: 404 raum_nicht_gefunden (id nicht freigegeben, auch die eines anderen Displays),
  409 raum_ha_aus (HA nicht eingerichtet), 502 raum_ha_fehler mit ehrlichem Satz in "error" und "sagen"."""
import threading
import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from saga import raum, raum_daten, raum_ha, raum_ki
from saga.core import t
from saga.raum import Abgelehnt, raum_device

router = APIRouter()

raum_ki.HA = raum_ha.SagaHa()

ANZEIGE_S = 20.0                            # Wert je (Konto, Entitaet) so lange wiederverwenden (Display fragt alle 30 s)
PAUSE_S = 60.0                              # HA antwortet nicht: so lange nicht mehr fragen (je Konto)
CACHE_MAX = 2000
FRISCH_S = 15.0                             # nach einer Aktion so lange nicht zwischenspeichern (HA zieht den Zustand nach)
# Domaenen mit sinnvollem An/Aus-Zustand: nur deren Entitaet wird fuer Knoepfe gelesen (scene, script, button: Zustand "")
ZUSTAND_ARTEN = frozenset({"light", "switch", "fan", "input_boolean", "humidifier", "climate", "media_player", "cover", "vacuum"})
_NO_STORE = {"Cache-Control": "no-store"}
_werte, _pause, _lock = {}, {}, threading.Lock()
_frisch = {}                                # (uid, entity_id) -> Zeitpunkt, bis zu dem nach einer Aktion live gelesen wird


def _anzeige(dev, x):
    key = (dev["uid"], x["entity_id"])
    now = time.monotonic()
    with _lock:
        hit = _werte.get(key)
        if hit and now - hit[0] < ANZEIGE_S:
            return hit[1]
        if now - _pause.get(dev["uid"], -1e9) < PAUSE_S:
            return None
    r = raum_ki._ha_rufen(dev, "anzeige", x)
    if r.get("ok") is not True:
        if r.get("grund") in ("netz", "zeit"):
            with _lock:
                _pause[dev["uid"]] = time.monotonic()
        return None
    v = {"zustand": str(r.get("zustand") or "")[:60], "einheit": str(r.get("einheit") or "")[:20]}
    _ablegen(key, v)
    return v


def _ablegen(key, v):
    """Wert merken - nicht kurz nach einer Aktion auf dieser Entitaet: Der erste Abruf danach sieht in HA oft noch den alten
    Zustand; gemerkt wuerde er ANZEIGE_S lang den neuen verdecken. Bis FRISCH_S nach der Aktion wird deshalb live gelesen."""
    with _lock:
        bis = _frisch.get(key[:2])
        if bis is not None:
            if time.monotonic() < bis:
                return
            _frisch.pop(key[:2], None)
        if len(_werte) >= CACHE_MAX:
            for k, _ in sorted(_werte.items(), key=lambda kv: kv[1][0])[:CACHE_MAX // 4]:
                _werte.pop(k, None)
        _werte[key] = (time.monotonic(), v)


def _bekannt(uid, eid):
    """Zuletzt zwischengespeicherter Zustand der Entitaet (Anzeige oder Aktion) oder None - ohne HA-Aufruf."""
    now = time.monotonic()
    with _lock:
        for key in ((uid, eid), (uid, eid, "a")):
            hit = _werte.get(key)
            if hit and now - hit[0] < ANZEIGE_S:
                return hit[1]["zustand"]
    return None


def _aktionszustand(dev, x):
    """Zustand der Entitaet einer freigegebenen Aktion (nur lesend, SagaHa.zustand_aktion) -> {"zustand"} oder None.
    Gleiche Zeitgrenzen und Pause wie _anzeige; ein Wert aus einer Anzeige derselben Entitaet zaehlt mit."""
    eid = x["entity_id"]
    v = _bekannt(dev["uid"], eid)
    if v is not None:
        return {"zustand": v}
    with _lock:
        if time.monotonic() - _pause.get(dev["uid"], -1e9) < PAUSE_S:
            return None
    r = raum_ki._ha_rufen(dev, "zustand", x)
    if r.get("ok") is not True:
        if r.get("grund") in ("netz", "zeit"):
            with _lock:
                _pause[dev["uid"]] = time.monotonic()
        return None
    v = {"zustand": str(r.get("zustand") or "")[:60]}
    _ablegen((dev["uid"], eid, "a"), v)
    return v


def verwerfen(uid, eid):
    """Nach einer Aktion: gemerkten Zustand dieser Entitaet fuer dieses Konto weg (naechstes /zustand liest neu)."""
    with _lock:
        _werte.pop((uid, eid), None)
        _werte.pop((uid, eid, "a"), None)
        now = time.monotonic()
        if len(_frisch) >= CACHE_MAX:
            for k in [k for k, bis in _frisch.items() if bis <= now]:
                _frisch.pop(k, None)
        if len(_frisch) < CACHE_MAX:
            _frisch[(uid, eid)] = now + FRISCH_S


raum_ki.AKTION_HAKEN.append(verwerfen)


def _art(eid):
    return str(eid).partition(".")[0]


def _knopf_aktionen(aktionen, medien):
    """Knoepfe aus den freigegebenen Aktionen (3289: eine Freigabe je Geraet mit mehreren Aktionen): je Freigabe ein
    Knopf je Aktion - darf die Freigabe umschalten, nur dieser eine Knopf (zeigt den Zustand, tippen schaltet um).
    Mit medien entfallen die Medien-Knoepfe (die Kachel "Jetzt laeuft" uebernimmt sie)."""
    out = []
    for g in raum_ki.ha_gruppen(aktionen):
        g = [x for x in g if x["id"] and not (medien and x["dienst"] in raum_ki.MEDIEN_DIENSTE)
             and x["dienst"].partition(".")[2] in raum_ha.AKTIONEN.get(x["dienst"].partition(".")[0], ())]
        um = [x for x in g if x["dienst"].partition(".")[2] == "toggle"]
        out += um[:1] if um else g
    return out


def zustand_ha(dev):
    if "ha" not in (dev.get("kann") or ()):
        return {}
    e = raum_ki._einst(dev)
    if not (e.get("ha_aktionen") or e.get("ha_anzeigen")) or not raum_ki._ha_an(dev["uid"]):
        return {}
    knoepfe, gelesen = [], {}
    medien = "medien" in (dev.get("kann") or ())            # 3051: die Kachel "Jetzt laeuft" uebernimmt Player (raum_medien)
    for x in _knopf_aktionen(raum_ki.ha_freigaben(dev), medien):
        art = _art(x["entity_id"])
        k = {"id": x["id"], "name": x["name"], "wirkung": raum_ki.ha_wirkung(x["dienst"]), "art": art, "zustand": "",
             "erreichbar": True}
        if art in ZUSTAND_ARTEN:                      # eine Entitaet = ein HA-Aufruf, egal wie viele Aktionen
            if x["entity_id"] not in gelesen:
                gelesen[x["entity_id"]] = _aktionszustand(dev, x)
            v = gelesen[x["entity_id"]]
            k["zustand"], k["erreichbar"] = (v["zustand"] if v else ""), v is not None
        knoepfe.append(k)
    anz = []
    for x in raum_ki.ha_anzeigen(dev):
        if medien and _art(x["entity_id"]) == "media_player":
            continue
        v = _anzeige(dev, x)
        anz.append({"id": x["id"], "name": x["name"], "art": _art(x["entity_id"]), "zustand": v["zustand"] if v else "",
                    "einheit": v["einheit"] if v else "", "erreichbar": v is not None})
    return {"aktionen": knoepfe, "ha_anzeigen": anz}


raum_daten.zustand_zusatz(zustand_ha)


def vergessen(uid, did, grund=None):
    """Konto geloescht, Display entkoppelt: zwischengespeicherte Werte des Kontos weg."""
    if grund in ("konto", "abgemeldet", "gesperrt", "entkoppelt", "freigaben"):
        with _lock:
            for k in [k for k in _werte if k[0] == uid]:
                _werte.pop(k, None)
            for k in [k for k in _frisch if k[0] == uid]:
                _frisch.pop(k, None)
            _pause.pop(uid, None)


raum.on_forget(vergessen)


def knopf(dev, b):
    aid = b.get("id") if isinstance(b.get("id"), str) else None
    e = raum_ki._eigene_einst(dev["uid"], dev["id"])
    if e is None:
        raise raum_daten._nicht_gefunden()
    dev = dict(dev, einstellungen=e)
    x = next((y for y in raum_ki.ha_freigaben(dev) if aid and y["id"] == aid), None)
    if x is None:
        raise raum_daten._nicht_gefunden()
    if not raum_ki._ha_an(dev["uid"]):
        raise Abgelehnt(409, "raum_ha_aus", t("Home Assistant ist nicht eingerichtet."))
    st = {"karten": [], "aktionen": []}
    vorher = _bekannt(dev["uid"], x["entity_id"])        # vor der Aktion (sie verwirft den Eintrag)
    try:
        res = raum_ki.ha_ausfuehren(dev, x, st)
    except raum_ki._Fehler as ex:
        return JSONResponse({"error": str(ex), "code": raum_ki.CODE_HA, "sagen": str(ex)}, status_code=502, headers=_NO_STORE)
    k = st["karten"][-1]
    svc = x["dienst"].partition(".")[2]
    an = None if svc not in ("turn_on", "turn_off") else svc == "turn_on"
    erwartet = {"turn_on": "on", "turn_off": "off"}.get(svc, "")
    if svc == "toggle" and _art(x["entity_id"]) in ZUSTAND_ARTEN and vorher in ("on", "off"):
        erwartet = "off" if vorher == "on" else "on"
    if _art(x["entity_id"]) not in ZUSTAND_ARTEN:
        erwartet = ""
    sagen = raum_ki.ha_satz(x["name"], x, an) if an is not None or x["dienst"].startswith("scene.") else t("Erledigt.")
    if res.get("reagieren_nicht"):                         # 3381: Szene/Gruppe, HA hat Mitglieder still uebersprungen
        sagen = " ".join(filter(None, (sagen, raum_ki.teilweise_satz(res))))
    return JSONResponse({"ok": True, "aktion": res["aktion"], "sagen": sagen, "rueckgaengig": k.get("rueckgaengig"),
                         "gueltig": k.get("gueltig"), "zustand_erwartet": erwartet}, headers=_NO_STORE)


@router.post("/api/raum/v1/ha/aktion")
async def api_knopf(request: Request, dev: dict = Depends(raum_device)):
    """{id} -> {ok, aktion, sagen, rueckgaengig, gueltig} - Knopf einer freigegebenen Aktion dieses Displays."""
    return await raum_daten._schreiben(request, dev, knopf)
