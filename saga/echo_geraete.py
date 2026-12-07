"""Echo-Dots in Saga verwalten (Bugs-DB 3255, E2; Konzept Abschnitte 13.5 und 13.6) - ueber die HTTP-API des
EchoMuse-Controllers (saga/echo.py).

Ein Dot ist in Saga ein Raumgeraet (raum_device, art 'echo') eines Kontos - damit gelten ohne neuen Code Besitzer, Sperren,
Admin-Schalter "raum", HA-Freigaben, Sprache, Stimme, Assistent und Folgemodus (/api/settings/raum/{id}/...). Ein Dot
bekommt KEIN sgr_-Token: token_hash ist ein zufaelliger Hash, dessen Klartext nie jemand erhaelt (die Pflichtspalte bleibt).
echo_geraet ordnet die Seriennummer beim Controller (controller_id, UNIQUE) dem Raumgeraet zu.

Wer darf was (Sitzung + X-Saga; sgr_ erreicht /api/settings/... nie, raum.Sperre):
  - Wartende Dots sehen und freigeben bzw. uebernehmen: Personen mit raum.darf_koppeln (Admin-Schalter "raum" + Gruppen).
    "Wartend" heisst: beim Controller noch nicht freigegeben ODER freigegeben, aber in Saga keinem Konto zugeordnet (z. B.
    im Controller-Dashboard freigegeben). Freigeben = POST approve {label} beim Controller, dann Raumgeraet anlegen;
    Uebernehmen = nur das Raumgeraet. Zwei gleichzeitige Freigaben: controller_id ist UNIQUE, die zweite bekommt 409.
  - Eigene Dots (uid = Besitzer): umbenennen (auch das Label beim Controller), Kopplung bestaetigen (nur nach der Bitte des
    Dots), Einstellungen, Sendspin-Token einmal ansehen, entfernen. Dots anderer Konten: 404 wie nicht vorhanden.
Entfernen: DELETE beim Controller (ein Dot, den der Controller nicht mehr kennt, zaehlt als entfernt), dann das Raumgeraet
(raum.entkoppeln) - der Dot meldet sich danach beim Controller neu als wartend. Entkoppeln ueber die Display-Einstellungen
und das Loeschen des Kontos loesen nur die Zuordnung in Saga (Hook): der Dot bleibt beim Controller freigegeben und steht
dann wieder als "nicht zugeordnet" in der Liste.

Einstellungen je Dot -> Config beim Controller (Abschnitte wie EchoMuse 2.27.2: ein Wert eines nicht ueberschriebenen
Abschnitts wird erst geschrieben, wenn der Abschnitt ueberschrieben wird - Saga uebernimmt dafuer die wirksamen Werte des
ganzen Abschnitts, aendert also nur den einen Wert; der Controller verlangt den vollen Stand, sonst 409 would_drop_keys):
  lautstaerke   startupVolume 0..100 (Zustand, immer schreibbar)
  wakeword      owwModel aus WAKEWORDS (Abschnitt wakeword)
  empfindlichkeit owwThreshold 0.3..0.9 (wakeword)       weckton  wakeSound (wakeword)
  ducking       duckDb -40..0 dB (playback)               sendspin sendspinEnabled (sendspin; nur mit Faehigkeit)
Sendspin-Token: nur durchgereicht (Cache-Control: no-store), nie gespeichert oder geloggt."""
import hashlib
import json
import secrets
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga import echo, raum, raum_hoeren
from saga.core import _api_guard, _bad, _body, t

router = APIRouter()

WAKEWORDS = {"hey_jarvis_v0.1": "Hey Jarvis", "alexa_v0.1": "Alexa", "hey_mycroft_v0.1": "Hey Mycroft",
             "hey_rhasspy_v0.1": "Hey Rhasspy"}
CONFIG = {   # Saga-Feld: (Controller-Schluessel, Abschnitt|None, pruefen)
    "lautstaerke": ("startupVolume", None, lambda v: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100),
    "wakeword": ("owwModel", "wakeword", lambda v: isinstance(v, str) and v in WAKEWORDS),
    "empfindlichkeit": ("owwThreshold", "wakeword",
                        lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and 0.3 <= v <= 0.9),
    "weckton": ("wakeSound", "wakeword", lambda v: isinstance(v, bool)),
    "ducking": ("duckDb", "playback", lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and -40 <= v <= 0),
    "sendspin": ("sendspinEnabled", "sendspin", lambda v: isinstance(v, bool)),
}
# Schluessel der Abschnitte (EchoMuse 2.27.2 em_config_sections.SECTIONS) - zum Uebernehmen der wirksamen Werte
SECTIONS = {
    "playback": ["eqBands", "eqLoudness", "duckDb", "responseLevel", "limiterEnabled", "limiterThreshold", "limiterRelease",
                 "bassGuardEnabled", "bassGuardDb", "streamReply", "volumeButtonSound"],
    "wakeword": ["owwModel", "owwThreshold", "owwSpeexNs", "bargeInEnabled", "bargeInThreshold", "wakeArbitrationMs",
                 "owwOnDevice", "wakeSound", "wakeSoundLevel", "wakeClipCapture", "wakeClipMinScore"],
    "sendspin": ["sendspinEnabled", "sendspinUnpaired"],
}
NO_STORE = {"Cache-Control": "no-store"}
NAME_MAX, RAUM_MAX = 60, 60
LABEL_MAX = 32


# --- Datenbank ---------------------------------------------------------------------------------------------------------
def zuordnungen():
    """controller_id -> {raum_device_id, uid}"""
    with _db() as c:
        rows = c.execute("SELECT controller_id, raum_device_id, uid FROM echo_geraet").fetchall()
    return {r[0]: {"raum_device_id": r[1], "uid": r[2]} for r in rows}


def eigene(uid):
    """Eigene Echo-Raumgeraete: [{raum: dict, controller_id}]"""
    with _db() as c:
        rows = c.execute("SELECT e.controller_id, e.raum_device_id FROM echo_geraet e JOIN raum_device r "
                         "ON r.id = e.raum_device_id WHERE e.uid=? AND r.uid=? ORDER BY r.id", (uid, uid)).fetchall()
    devs = {d["id"]: d for d in raum.liste(uid)}
    return [{"raum": devs[r[1]], "controller_id": r[0]} for r in rows if r[1] in devs]


def _eigenes(uid, did):
    """-> (raum-geraet, controller_id) oder (None, None)"""
    with _db() as c:
        r = c.execute("SELECT e.controller_id FROM echo_geraet e JOIN raum_device r ON r.id = e.raum_device_id "
                      "WHERE e.raum_device_id=? AND e.uid=? AND r.uid=?", (did, uid, uid)).fetchone()
    if not r:
        return None, None
    dev = next((d for d in raum.liste(uid) if d["id"] == did), None)
    return (dev, r[0]) if dev else (None, None)


def _anlegen(uid, controller_id, name, raum_name, port, firmware):
    """Raumgeraet (art echo, kein nutzbares Token) + Zuordnung in EINER Transaktion -> raum_device_id oder None (vergeben)."""
    now = time.time()
    with _db() as c, c:
        if c.execute("SELECT 1 FROM echo_geraet WHERE controller_id=? FOR UPDATE", (controller_id,)).fetchone():
            return None
        name = raum._line(name, raum.NAME_MAX) or raum._line(raum_name, raum.RAUM_MAX) or "Echo"
        # Spracherkennung ueber Saga ist fuer einen Echo der einzige Weg (kein Geraete-Diktat): beim Freigeben eingeschaltet
        # und wie beim Display an das aktuelle Ziel gebunden (raum_hoeren.sperre - wechselt der Admin den Dienst, muss die
        # Person neu bestaetigen); die Oberflaeche zeigt dabei raum_hoeren.hinweis()
        e = {raum_hoeren.SCHLUESSEL: True, raum_hoeren.ZIEL: raum_hoeren.ziel()}
        did = c.execute("INSERT INTO raum_device (uid, name, raum, pubkey, token_hash, prefix, created, app_version, art, "
                        "einstellungen) VALUES (?,?,?,?,?,?,?,?,?,?::jsonb)",
                        (uid, name, raum._line(raum_name, raum.RAUM_MAX), "",
                         hashlib.sha256(b"echo|" + secrets.token_bytes(32)).hexdigest(), "echo", now, "", "echo",
                         json.dumps(e))).lastrowid
        c.execute("INSERT INTO echo_geraet (controller_id, raum_device_id, uid, esphome_port, firmware, zuletzt, angelegt) "
                  "VALUES (?,?,?,?,?,?,?) ON CONFLICT (controller_id) DO NOTHING",
                  (controller_id, did, uid, port, firmware or "", now, now))
        if not c.execute("SELECT 1 FROM echo_geraet WHERE controller_id=? AND raum_device_id=?", (controller_id, did)).fetchone():
            raise _Vergeben()                                       # zurueckrollen: ein anderer war schneller
    return did


class _Vergeben(Exception):
    pass


def loesen(raum_device_id=None, uid=None):
    """Zuordnung(en) entfernen (Hook nach Entkoppeln bzw. Konto weg) -> Anzahl."""
    with _db() as c, c:
        if raum_device_id is not None:
            n = c.execute("DELETE FROM echo_geraet WHERE raum_device_id=?", (raum_device_id,)).rowcount
            c.execute("DELETE FROM echo_timer WHERE raum_device_id=?", (raum_device_id,))
        else:
            n = c.execute("DELETE FROM echo_geraet WHERE uid=?", (uid,)).rowcount
            c.execute("DELETE FROM echo_timer WHERE uid=?", (uid,))
    from saga import echo_timer
    echo_timer.vergessen(did=raum_device_id, uid=uid if raum_device_id is None else None)
    return n


def _hook(uid, did, grund):
    if grund in ("entkoppelt",) and did is not None:
        if loesen(raum_device_id=did):
            echo.wecken()
    elif grund == "konto":
        loesen(uid=uid)                     # die Zeilen nimmt USER_TABLES schon vorher mit (Anzahl dann 0) - trotzdem wecken
        echo.wecken()
    elif grund in ("gesperrt", "abgemeldet"):
        echo.wecken()                                               # Sprachverbindung prueft den Zustand neu


raum.on_forget(_hook)


def nach_abgleich(geraete):
    """Hook von echo.abgleichen: Port/Firmware/zuletzt nachfuehren, verwaiste Zuordnungen (Raumgeraet weg) loesen."""
    if geraete is None:
        return
    now = time.time()
    with _db() as c, c:
        c.execute("DELETE FROM echo_geraet WHERE raum_device_id NOT IN (SELECT id FROM raum_device)")
        for cid, g in geraete.items():
            c.execute("UPDATE echo_geraet SET esphome_port=?, firmware=?, zuletzt=? WHERE controller_id=? AND "
                      "(esphome_port IS DISTINCT FROM ? OR firmware <> ? OR zuletzt IS NULL OR zuletzt < ?)",
                      (g["esphome_port"], g["firmware"], now, cid, g["esphome_port"], g["firmware"], now - 300))


echo.bei_abgleich(nach_abgleich)


# --- Ansichten -----------------------------------------------------------------------------------------------------------
def _sprache_status(controller_id):
    from saga import echo_sprache
    return echo_sprache.status(controller_id)


def _ansicht_eigen(x, g, controller_ok=True):
    """controller_ok False: der Abgleich ist fehlgeschlagen - "bekannt" ist dann nur "unbekannt", NICHT "dort geloescht"."""
    d = x["raum"]
    out = {"id": d["id"], "name": d["name"], "raum": d["raum"], "gesperrt": d["gesperrt"], "sperrgrund": d["sperrgrund"],
           "controller_id": x["controller_id"], "bekannt": g is not None, "controller_ok": bool(controller_ok)}
    if g:
        out.update(online=g["connected"], firmware=g["firmware"], tls=g["tls"], label=g["label"],
                   kopplung_angefragt=g["kopplung_angefragt"], kann=g["kann"], sendspin=g["sendspin"],
                   approved=g["approved"], zuletzt=g["last_seen"])
    out["sprache"] = _sprache_status(x["controller_id"])
    return out


def _ansicht_wartend(g, zugeordnet):
    return {"controller_id": g["device_id"], "freigegeben": g["approved"], "online": g["connected"], "ip": g["ip"],
            "firmware": g["firmware"], "label": g["label"], "kopplung_angefragt": g["kopplung_angefragt"],
            "seit": g["first_seen"], "zugeordnet": zugeordnet}


def _fehler(ex, status=None):
    st = status or (409 if isinstance(ex, echo.EchoFehler) and ex.grund == "controller" and ex.status == 409
                    else 404 if isinstance(ex, echo.EchoFehler) and ex.grund == "controller" and ex.status == 404
                    else 400 if isinstance(ex, echo.EchoFehler) and ex.grund == "controller" and ex.status == 400
                    else 503 if isinstance(ex, echo.EchoFehler) and ex.grund == "nicht_eingerichtet" else 502)
    return JSONResponse({"error": echo.meldung(ex), "code": "echo_" + (ex.grund if isinstance(ex, echo.EchoFehler) else "netz"),
                         "controller_code": getattr(ex, "code", "") or None}, status_code=st, headers=NO_STORE)


def _hinweis():
    """Wohin die Aufnahme eines Echos geht (wie raum_hoeren.hinweis, fuer Lautsprecher ohne Bildschirm)."""
    from saga import ai_stt
    c = ai_stt.cfg()
    h = ai_stt.hint(c) if ai_stt.configured(c) else None
    if not h:
        return t("Nach dem Weckwort geht die Aufnahme an Saga. Die Spracherkennung ist auf diesem Server noch nicht eingerichtet.")
    where = (h.get("label") or h.get("host") or "") if h.get("net") == "home" else ai_stt.where_to(h)
    return t("Nach dem Weckwort geht die Aufnahme an Saga und weiter an {where}, dort wird sie zu Text. Saga speichert sie nicht.",
             where=where)


def _konto_name(uid):
    """Anzeigename des Kontos (fuer den Satz im Freigeben-Dialog: wem der Echo zugeordnet wird)."""
    from saga.core import user_info
    u = user_info(uid) or {}
    return u.get("name") or uid


def uebersicht(uid):
    darf = raum.darf_koppeln(uid)
    ein = echo.eingerichtet()
    geraete, fehler, rolle = echo.stand(frisch=True) if ein else (None, None, None)
    out = {"eingerichtet": ein, "darf": darf, "fehler": None, "rolle_ok": rolle in (None, "admin"),
           "controller_ok": bool(ein and geraete is not None), "konto_name": _konto_name(uid),
           "geraete": [], "wartend": [], "wakewords": [{"id": k, "name": v} for k, v in WAKEWORDS.items()],
           "hinweis": _hinweis()}
    if fehler:
        out["fehler"] = {"grund": fehler["grund"], "code": fehler.get("code") or None,
                         "meldung": echo.meldung(echo.EchoFehler(fehler["grund"], fehler.get("status"), fehler.get("code") or ""))}
    g = geraete or {}
    ok = out["controller_ok"]
    out["geraete"] = [_ansicht_eigen(x, g.get(x["controller_id"]), ok) for x in eigene(uid)]
    if darf and geraete is not None:
        zu = zuordnungen()
        out["wartend"] = [_ansicht_wartend(x, False) for cid, x in sorted(g.items(), key=lambda kv: kv[1]["first_seen"] or 0)
                          if cid not in zu]
    return out


@router.get("/api/settings/echo")
async def api_liste(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return JSONResponse(await run_in_threadpool(uebersicht, uid), headers=NO_STORE)


def _label(name, raum_name):
    lab = raum._line(name, NAME_MAX) or raum._line(raum_name, RAUM_MAX)
    return lab[:LABEL_MAX].strip()


def freigeben(uid, b):
    if not raum.darf_koppeln(uid, fresh=True):
        return JSONResponse({"error": t("Raumgeräte sind für dein Konto nicht freigegeben."), "code": "raum_nicht_erlaubt"},
                            status_code=403)
    cid = b.get("controller_id")
    name, raum_name = raum._line(b.get("name"), NAME_MAX), raum._line(b.get("raum"), RAUM_MAX)
    if not isinstance(cid, str) or not echo.GERAET_RX.fullmatch(cid):
        return _bad(t("ungültige Anfrage"))
    if not raum_name and not name:
        return JSONResponse({"error": t("Bitte einen Raum angeben."), "code": "echo_raum"}, status_code=400)
    label = _label(name, raum_name)
    if not any(ch.isalnum() for ch in label):
        return JSONResponse({"error": t("Bitte einen Raum angeben."), "code": "echo_raum"}, status_code=400)
    try:
        echo.abgleichen()
        g = echo.geraet(cid)
        if g is None:
            raise echo.EchoFehler("controller", 404, "device_not_found")
        if cid in zuordnungen():
            return JSONResponse({"error": t("Dieser Echo ist schon einem Konto zugeordnet."), "code": "echo_vergeben"},
                                status_code=409)
        if not g["approved"]:
            st, d = echo.anfrage("POST", echo.geraete_pfad(cid, "/approve"), {"label": label})
            echo.pruefen(st, d)
        try:
            did = _anlegen(uid, cid, name, raum_name, g["esphome_port"], g["firmware"])
        except _Vergeben:
            did = None
        if did is None:
            return JSONResponse({"error": t("Dieser Echo ist schon einem Konto zugeordnet."), "code": "echo_vergeben"},
                                status_code=409)
    except echo.EchoFehler as ex:
        return _fehler(ex)
    print(f"echo: {'freigegeben' if not g['approved'] else 'uebernommen'} als Raumgeraet {did}", flush=True)
    echo.abgleichen()                                # sonst zeigt die Liste den Dot bis zum naechsten Abgleich noch als wartend
    echo.wecken()
    return JSONResponse({"ok": True, "id": did}, headers=NO_STORE)


@router.post("/api/settings/echo/freigeben")
async def api_freigeben(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if b is None:
        return _bad(t("ungültige Anfrage"))
    return await run_in_threadpool(freigeben, uid, b)


def _mit_eigenem(uid, did, fn):
    dev, cid = _eigenes(uid, did)
    if dev is None:
        return _bad("not found", 404)
    try:
        return fn(dev, cid)
    except echo.EchoFehler as ex:
        return _fehler(ex)


def erneut_freigeben(uid, did):
    """Der Controller fuehrt den Dot wieder als wartend (dort geloescht oder zurueckgesetzt), in Saga ist er noch zugeordnet:
    beim Controller mit dem bisherigen Namen bzw. Raum neu freigeben. Raumgeraet und Einstellungen in Saga bleiben."""
    def fn(dev, cid):
        echo.abgleichen()
        _, fehler, _ = echo.stand()
        if fehler:                                   # Abgleich fehlgeschlagen: der Zwischenspeicher ist alt, nichts daraus schliessen
            raise echo.EchoFehler(fehler["grund"], fehler.get("status"), fehler.get("code") or "")
        g = echo.geraet(cid)
        if g is None:
            return JSONResponse({"error": t("Der Controller kennt diesen Echo gerade nicht. Er taucht dort wieder auf, sobald er sich verbindet – dann kannst du ihn erneut freigeben."), "code": "echo_unbekannt"},
                                status_code=404, headers=NO_STORE)
        if not g["approved"]:
            eigen = "" if dev["name"].strip().casefold() == (dev["raum"] or "").strip().casefold() else dev["name"]
            label = _label(eigen, dev["raum"]) or _label(dev["name"], "")
            if not any(ch.isalnum() for ch in label):
                return JSONResponse({"error": t("Bitte einen Raum angeben."), "code": "echo_raum"}, status_code=400)
            try:
                st, d = echo.anfrage("POST", echo.geraete_pfad(cid, "/approve"), {"label": label})
                echo.pruefen(st, d)
            except echo.EchoFehler as ex:
                if not (ex.grund == "controller" and ex.code == "already_approved"):     # schon freigegeben = Ziel erreicht
                    raise
        echo.abgleichen()
        echo.wecken()
        print(f"echo: Raumgeraet {did} erneut freigegeben", flush=True)
        return JSONResponse({"ok": True, "id": did}, headers=NO_STORE)
    return _mit_eigenem(uid, did, fn)


@router.post("/api/settings/echo/{did}/freigeben")
async def api_erneut_freigeben(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return await run_in_threadpool(erneut_freigeben, uid, did)


def umbenennen(uid, did, b):
    def fn(dev, cid):
        # wie raum.umbenennen (3056): ein Name gleich dem Raum gilt als "kein eigener Name" und folgt dem Raum
        eigen = "" if dev["name"].strip().casefold() == (dev["raum"] or "").strip().casefold() else dev["name"]
        name = raum._line(b.get("name"), NAME_MAX) if "name" in b else eigen
        raum_name = raum._line(b.get("raum"), RAUM_MAX) if "raum" in b else dev["raum"]
        label = _label(name, raum_name)
        if not any(ch.isalnum() for ch in label):
            return JSONResponse({"error": t("Bitte einen Raum angeben."), "code": "echo_raum"}, status_code=400)
        g = echo.geraet(cid) or {}
        if g.get("label") != label:
            st, d = echo.anfrage("PATCH", echo.geraete_pfad(cid), {"label": label})
            echo.pruefen(st, d)
        neu, err = raum.umbenennen(uid, did, {k: b[k] for k in ("name", "raum") if k in b})
        if err is not None:
            return err
        echo.wecken()
        return JSONResponse({"ok": True, "id": did, "name": neu["name"], "raum": neu["raum"], "label": label})
    return _mit_eigenem(uid, did, fn)


@router.patch("/api/settings/echo/{did}")
async def api_umbenennen(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if b is None:
        return _bad(t("ungültige Anfrage"))
    return await run_in_threadpool(umbenennen, uid, did, b)


def koppeln(uid, did):
    def fn(dev, cid):
        st, d = echo.anfrage("POST", echo.geraete_pfad(cid, "/pair"))
        d = echo.pruefen(st, d)
        echo.wecken()
        return JSONResponse({"ok": True, "verbunden": bool((d or {}).get("connected"))})
    return _mit_eigenem(uid, did, fn)


@router.post("/api/settings/echo/{did}/koppeln")
async def api_koppeln(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return await run_in_threadpool(koppeln, uid, did)


def _config_lesen(cid):
    st, d = echo.anfrage("GET", echo.geraete_pfad(cid, "/config"))
    d = echo.pruefen(st, d)
    if not isinstance(d, dict) or not isinstance(d.get("config"), dict):
        raise echo.EchoFehler("controller", st, "antwort")
    secs = d.get("config_sections") if isinstance(d.get("config_sections"), list) else []
    return d["config"], [s for s in secs if isinstance(s, str)]


def _config_ansicht(conf, g):
    out = {}
    for feld, (k, _, _) in CONFIG.items():
        if k in conf:
            out[feld] = conf[k]
    kann_ss = bool((g or {}).get("kann", {}).get("sendspin"))
    return {"werte": out, "kann": {"sendspin": kann_ss},
            "grund": {} if kann_ss else {"sendspin": t("Die Firmware dieses Echos hat keinen Sendspin-Player oder er ist offline.")}}


def config_lesen(uid, did):
    def fn(dev, cid):
        conf, _ = _config_lesen(cid)
        return JSONResponse(_config_ansicht(conf, echo.geraet(cid)), headers=NO_STORE)
    return _mit_eigenem(uid, did, fn)


def config_schreiben(uid, did, b):
    def fn(dev, cid):
        neu = {}
        for feld, wert in b.items():
            if feld not in CONFIG:
                return _bad(t("ungültige Anfrage"))
            k, _, ok = CONFIG[feld]
            if not ok(wert):
                return JSONResponse({"error": t("Ungültiger Wert: {feld}", feld=feld), "code": "echo_wert", "feld": feld},
                                    status_code=400)
            neu[k] = float(wert) if k in ("owwThreshold", "duckDb") else wert
        if not neu:
            return _bad(t("ungültige Anfrage"))
        g = echo.geraet(cid) or {}
        if "sendspinEnabled" in neu and not g.get("kann", {}).get("sendspin"):
            return JSONResponse({"error": t("Die Firmware dieses Echos hat keinen Sendspin-Player oder er ist offline."),
                                 "code": "echo_kann_nicht", "feld": "sendspin"}, status_code=409)
        conf, secs = _config_lesen(cid)
        brauche = {CONFIG[f][1] for f in b if CONFIG[f][1]}
        secs_neu = [s for s in echo_sections_reihe() if s in set(secs) | brauche]
        body = {"config_sections": secs_neu}
        for s in secs_neu:                    # voller Stand der ueberschriebenen Abschnitte (sonst would_drop_keys)
            for k in SECTIONS.get(s, ()):
                if k in conf:
                    body[k] = conf[k]
        if "startupVolume" in conf:
            body["startupVolume"] = conf["startupVolume"]
        body.update(neu)
        st, d = echo.anfrage("POST", echo.geraete_pfad(cid, "/config"), body)
        d = echo.pruefen(st, d)
        echo.wecken()
        return JSONResponse(_config_ansicht((d or {}).get("config") or {}, g), headers=NO_STORE)
    return _mit_eigenem(uid, did, fn)


def echo_sections_reihe():
    """Reihenfolge der Abschnitte wie beim Controller (playback, wakeword, ..., sendspin)."""
    return ["playback", "wakeword", "microphones", "ring", "advanced", "bluetooth", "sendspin"]


@router.get("/api/settings/echo/{did}/config")
async def api_config_get(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return await run_in_threadpool(config_lesen, uid, did)


@router.put("/api/settings/echo/{did}/config")
async def api_config_put(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if b is None:
        return _bad(t("ungültige Anfrage"))
    return await run_in_threadpool(config_schreiben, uid, did, b)


def sendspin_token(uid, did):
    def fn(dev, cid):
        st, d = echo.anfrage("GET", echo.geraete_pfad(cid, "/sendspin/token"))
        d = echo.pruefen(st, d)
        tok = d.get("token") if isinstance(d, dict) else None
        if not isinstance(tok, str) or not tok:
            raise echo.EchoFehler("controller", st, "antwort")
        return JSONResponse({"token": tok}, headers=NO_STORE)
    return _mit_eigenem(uid, did, fn)


@router.post("/api/settings/echo/{did}/sendspin/token")
async def api_sendspin_token(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return await run_in_threadpool(sendspin_token, uid, did)


def entfernen(uid, did):
    def fn(dev, cid):
        try:
            st, d = echo.anfrage("DELETE", echo.geraete_pfad(cid))
            echo.pruefen(st, d)
        except echo.EchoFehler as ex:
            if not (ex.grund == "controller" and ex.status == 404):
                raise
        raum.entkoppeln(uid, did)                    # Hook loest echo_geraet und die Timer
        echo.abgleichen()                            # sonst zeigt die Liste den Dot bis zum naechsten Ereignis noch freigegeben
        print(f"echo: Raumgeraet {did} entfernt", flush=True)
        return JSONResponse({"ok": True})
    return _mit_eigenem(uid, did, fn)


@router.delete("/api/settings/echo/{did}")
async def api_entfernen(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return await run_in_threadpool(entfernen, uid, did)
