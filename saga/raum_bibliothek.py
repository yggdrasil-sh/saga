"""Raumdisplay: Bibliothek in der Player-Vollansicht (Bugs-DB 3192) - Playlists, Alben, Kuenstler, Titel und Suche aus Music Assistant,
ausschliesslich ueber Home Assistant (media_player.browse_media / search_media / play_media auf dem Music-Assistant-Spiegel des eigenen
Lautsprechers, 3128). Einzige Ausnahme von "nur ueber HA": die Cover (siehe unten).

Wer hat eine Bibliothek? Nur der eigene Lautsprecher des Displays MIT Music-Assistant-Spiegel (raum_ki.medien_spieler: eigen und spiegel).
Ein anderer freigegebener Player (z. B. Apple TV) bekommt keine: /zustand?kann=...,bibliothek nennt je Player "bibliothek": true|false
(ohne "bibliothek" in kann fehlt das Feld; aeltere Server kennen es nicht - dann blendet das Display die Reiter aus).

Der Player kommt immer als undurchsichtige Medien-id aus /zustand (nur freigegebene Player DIESES Displays, sonst 404 raum_nicht_gefunden).
Nie entity_id, Token oder Adresse an das Display. Ein Eintrag der Bibliothek hat eine Kennung k (16 Hex, aus Player und id von HA
berechnet) - die id von HA und die Bildadresse verlassen Saga nie.

GET  /api/raum/v1/medien/{id}/bibliothek            -> {ordner: [{k, art: playlists|albums|artists|tracks, titel}]}
          Nur die bekannten Ordner von Music Assistant (Typ music_assistant); alles andere (die media-source://-Apps von HA, Radio, Podcasts,
          Hoerbuecher) und leere Ordner fehlen. Kurz zwischengespeichert (WURZEL_S).
GET  /api/raum/v1/medien/{id}/bibliothek?k=<k>      -> {titel, art, eintraege: [{k, titel, unter, art, spielbar, oeffnen, bild}], gekappt}
          Inhalt eines Ordners/Albums/Kuenstlers/einer Playlist, k aus einer frueheren Antwort DIESES Displays. art = playlist|album|artist|
          track; bild = true, wenn es ein Cover gibt, das Saga holen darf. Hoechstens LISTE_MAX Eintraege; gekappt = HA/MA hat die Liste
          gekuerzt (Display: "Suche nutzen").
GET  /api/raum/v1/medien/{id}/bibliothek/suche?q=   -> {eintraege, gekappt} (hoechstens SUCHE_MAX; Kuenstler, Alben, Titel, Playlists)
POST /api/raum/v1/medien/{id}/bibliothek/spielen {k, enqueue: play|next} -> {ok}
GET  /api/raum/v1/medien/{id}/bibliothek/bild?k=    -> Bild (jpeg/png/webp/gif)

Erlaubnisliste: Abspielen, Aufklappen und Bilder gehen NUR mit einer Kennung, die Saga diesem Display (und diesem Konto) fuer diesen Player
in den letzten ERLAUBT_S Sekunden selbst in einer browse/search-Antwort geliefert hat (hoechstens ERLAUBT_MAX je Display). Unbekannt,
abgelaufen oder fremd -> 403 raum_bibliothek_unbekannt; das Display laedt dann die Liste neu. Keine frei gewaehlte id, URL oder Adresse.
Konten sind getrennt: die Liste haengt an der Display-id, jeder Eintrag merkt sich das Konto und wird mit ihm verglichen; HA wird mit
der Anbindung des Kontos gefragt, dem das Display gehoert.

Cover (Entscheidung zu 3192): HA liefert thumbnail-Adressen direkt auf den Music-Assistant-Rechner (http://<MA>:<Port>/imageproxy?...).
Saga holt ein Bild nur, wenn die Adresse Schema und Host der hinterlegten Music-Assistant-Adresse des Kontos (user_ha.ma_url) hat (der
Port darf der aus der Antwort sein, die Freigabe interner Hosts gilt fuer den Host der ma_url), der Pfad /imageproxy ist (nicht
/imageproxyX), ohne Zugangsdaten und Fragment, ohne Weiterleitung, ohne Token, mit festgenagelter Adresse (netguard wie die Streams),
Zeitgrenze BILD_FRIST_S, hoechstens BILD_MAX Bytes, Typ nach den ersten Bytes (Content-Type muss image/* sein) und Zwischenspeicher
(BILD_S, BILD_N Bilder, BILD_BYTES gesamt). Alles andere: kein Bild (404 raum_kein_cover) - das Display zeigt einen Platzhalter.

Fehler (wie der Rest): 400 raum_anfrage, 403 raum_bibliothek_unbekannt, 404 raum_nicht_gefunden (Player), 404 raum_keine_bibliothek,
404 raum_kein_cover, 409 raum_ha_aus, 409 raum_medien_nicht_unterstuetzt, 429 raum_zu_viele, 502 raum_ha_fehler.
Bremsen: Lesen (Ordner, Suche) LESEN_N je Minute und Display, Spielen wie die Medien-Befehle (raum_daten._bremse), Bilder BILD_RATE_N je
Minute und hoechstens BILD_PARALLEL gleichzeitig."""
import hashlib
import os
import re
import threading
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from saga import netguard, raum, raum_daten, raum_ha, raum_ki, raum_medien
from saga.core import _body, t
from saga.raum import Abgelehnt, raum_device

router = APIRouter()

ERLAUBT_S = float(os.environ.get("SAGA_RAUM_BIB_ERLAUBT_S") or 1800.0)      # eine Kennung gilt so lange (Testhaken, im Betrieb nicht setzen)
ERLAUBT_MAX = 4000                          # Kennungen je Display (die aeltesten gehen zuerst)
LISTE_MAX = 500                             # Eintraege je Ordner (Music Assistant kuerzt Titel selbst bei 500)
SUCHE_MAX = 60
SUCHE_MIN, SUCHE_LAENGE = 2, 80
TEXT_MAX = 120
WURZEL_S = float(os.environ.get("SAGA_RAUM_BIB_WURZEL_S") or 120.0)         # Ordnerliste so lange wiederverwenden (Testhaken)
WURZEL_N = 200
FRIST_S = 8.0                               # Gesamtzeit fuer HA je Anfrage
LESEN_N, LESEN_S = 90, 60.0                 # Ordner/Suche je Display und Minute
BILD_RATE_N, BILD_RATE_S = 300, 60.0        # Bilder je Display und Minute
BILD_PARALLEL = 4                           # gleichzeitige Abrufe beim Music-Assistant-Rechner (alle Displays)
BILD_FRIST_S = 6.0
BILD_MAX = 1024 * 1024
BILD_S = 3600.0
BILD_N = 160
BILD_BYTES = 24 * 1024 * 1024
BILD_URL_MAX = 800
ORDNER = {"playlists": "Playlists", "albums": "Alben", "artists": "Künstler", "tracks": "Titel"}   # Reihenfolge der Reiter
_ART = {"playlist": "playlist", "album": "album", "artist": "artist", "track": "track"}
_K_RX = re.compile(r"[0-9a-f]{16}")
_NO_STORE = {"Cache-Control": "no-store"}
CODE_UNBEKANNT = "raum_bibliothek_unbekannt"
CODE_KEINE = "raum_keine_bibliothek"

_lock = threading.Lock()
_erlaubt = {}                               # did -> OrderedDict[(mid, k)] -> {uid, t, cid, typ, art, spiel, auf, titel, thumb}
_wurzel = {}                                # (uid, eid) -> (monotonic, [ordner], [(k, rec)])
_lese_rate, _bild_rate = {}, {}
_bilder = OrderedDict()                     # (uid, adresse) -> (monotonic, typ, bytes, kennung)
_bild_summe = [0]
_bild_sem = threading.BoundedSemaphore(BILD_PARALLEL)


def _fehler(code, status, msg):
    return Abgelehnt(status, code, msg)


def _zu_viele(sek=10):
    return JSONResponse({"error": t("Zu viele Anfragen – bitte kurz warten."), "code": raum_daten.CODE_ZU_VIELE}, status_code=429,
                        headers=dict(_NO_STORE, **{"Retry-After": str(sek)}))


def _bremse(tabelle, dev, n, s):
    now = time.monotonic()
    with _lock:
        q = [x for x in tabelle.get(dev["id"], ()) if now - x < s]
        if len(q) >= n:
            tabelle[dev["id"]] = deque(q)
            return False
        q.append(now)
        tabelle[dev["id"]] = deque(q)
        if len(tabelle) > 2000:
            for k in [k for k, v in list(tabelle.items()) if not v or now - v[-1] > s][:1000]:
                tabelle.pop(k, None)
    return True


# --- Spieler -------------------------------------------------------------------------------------------------------------
def hat_bibliothek(p):
    """Nur der eigene Lautsprecher mit Music-Assistant-Spiegel (nur der ist sicher ein Music-Assistant-Player)."""
    return bool(p.get("eigen") and p.get("spiegel"))


def _spieler(dev, mid):
    dev, p = raum_medien._spieler_von(dev, mid)
    if not hat_bibliothek(p):
        raise _fehler(CODE_KEINE, 404, t("Dieser Player hat keine Bibliothek."))
    if not raum_ki._ha_an(dev["uid"]):
        raise Abgelehnt(409, "raum_ha_aus", t("Home Assistant ist nicht eingerichtet."))
    return dev, p


def _ha(dev, p, aktion, daten):
    """-> (antwort dict, None) oder (None, JSONResponse mit dem ehrlichen Satz)."""
    r = raum_medien._rufen(dev, "bibliothek_lesen", {"entity_id": p["entity_id"], "name": p["name"]}, aktion, daten,
                           ende=time.monotonic() + FRIST_S)
    if r.get("ok") is True:
        return r["antwort"], None
    return None, _ha_fehler(r, p["name"])


def _ha_fehler(r, name=None):
    txt = raum_ki.ha_fehlertext(r.get("grund"), name)
    return JSONResponse({"error": txt, "code": raum_ki.CODE_HA, "sagen": txt}, status_code=502, headers=_NO_STORE)


# --- Eintraege lesen und merken --------------------------------------------------------------------------------------------
def _kennung(mid, cid):
    return hashlib.sha256((mid + "\0" + cid).encode("utf-8", "replace")).hexdigest()[:16]


def _text(v, n=TEXT_MAX):
    return raum_ha._medien_text(v, n)


def _bild_pfad_ok(z, adresse):
    """Darf Saga dieses Bild holen? Schema und Host der Music-Assistant-Adresse des Kontos, Pfad /imageproxy, ohne Zugangsdaten."""
    if not z or not z.get("ma_url") or not isinstance(adresse, str) or not 8 <= len(adresse) <= BILD_URL_MAX or not adresse.isascii() \
            or not adresse.isprintable() or " " in adresse or "\\" in adresse or "#" in adresse:
        return None
    ma = raum_ha.endpunkt(z["ma_url"])
    try:
        u = urlsplit(adresse)
        port = u.port
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if not ma or u.scheme != ma[0] or host != ma[1] or u.username is not None or u.password is not None or "@" in u.netloc \
            or (port is not None and not 0 < port < 65536):
        return None
    if not (u.path == "/imageproxy" or u.path.startswith("/imageproxy/")) or ".." in u.path or "%" in u.path.split("?", 1)[0]:
        return None
    return u.scheme, host, port or (443 if u.scheme == "https" else 80)


def _eintrag(x, mid, z):
    """Ein Kind aus browse/search -> (k, rec) oder None. Nur Musik (playlist/album/artist/track), nie media-source://, nur mit
    Titel und mindestens einer Moeglichkeit (spielen oder aufklappen)."""
    if not isinstance(x, dict):
        return None
    cid, typ = x.get("media_content_id"), x.get("media_content_type") or "music"
    if not isinstance(cid, str) or not raum_ha._MEDIA_ID.fullmatch(cid) or cid.lower().startswith("media-source:") \
            or not isinstance(typ, str) or not raum_ha._MEDIA_TYP.fullmatch(typ):
        return None
    art = _ART.get(x.get("media_class")) if isinstance(x.get("media_class"), str) else None
    spiel, auf = x.get("can_play") is True, x.get("can_expand") is True
    titel = _text(x.get("title"))
    if art is None or not titel or not (spiel or auf):
        return None
    thumb = x.get("thumbnail")
    return _kennung(mid, cid), {"cid": cid, "typ": typ, "art": art, "spiel": spiel, "auf": auf, "titel": titel,
                                "unter": _text(x.get("artist") or x.get("album_artist"), 80),
                                "thumb": thumb if _bild_pfad_ok(z, thumb) else ""}


def _kinder(a):
    for k in ("children", "result"):
        if isinstance(a.get(k), list):
            return a[k]
    return []


def _merken(dev, mid, paare):
    """Die ausgelieferten Kennungen in die Erlaubnisliste dieses Displays eintragen (Ablauf ab jetzt)."""
    now = time.monotonic()
    with _lock:
        d = _erlaubt.setdefault(dev["id"], OrderedDict())
        for k, rec in paare:
            d.pop((mid, k), None)
            d[(mid, k)] = dict(rec, uid=dev["uid"], t=now)
        for k in [k for k, v in d.items() if now - v["t"] >= ERLAUBT_S][:ERLAUBT_MAX]:
            d.pop(k, None)
        while len(d) > ERLAUBT_MAX:
            d.popitem(last=False)
        if len(_erlaubt) > 5000:
            for did in [i for i, v in _erlaubt.items() if not v][:2500]:
                _erlaubt.pop(did, None)


def _nachschlagen(dev, mid, k):
    """Kennung -> Eintrag dieses Displays oder 403/400. Nie ein Eintrag eines anderen Displays oder Kontos."""
    if not isinstance(k, str) or not _K_RX.fullmatch(k):
        raise Abgelehnt(400, "raum_anfrage", t("ungültige Anfrage"))
    now = time.monotonic()
    with _lock:
        rec = (_erlaubt.get(dev["id"]) or {}).get((mid, k))
        if rec is not None and (rec["uid"] != dev["uid"] or now - rec["t"] >= ERLAUBT_S):
            rec = None
    if rec is None:
        raise _fehler(CODE_UNBEKANNT, 403, t("Diesen Eintrag gibt es nicht mehr – bitte die Liste neu laden."))
    return rec


def _ansicht(k, rec):
    return {"k": k, "titel": rec["titel"], "unter": rec["unter"], "art": rec["art"], "spielbar": rec["spiel"], "oeffnen": rec["auf"],
            "bild": bool(rec["thumb"])}


def _liste(dev, mid, kinder, z, grenze):
    paare, gesehen = [], set()
    for x in kinder:
        e = _eintrag(x, mid, z)
        if e is None or e[0] in gesehen:
            continue
        gesehen.add(e[0])
        paare.append(e)
        if len(paare) >= grenze:
            break
    _merken(dev, mid, paare)
    return paare


# --- Ordner ----------------------------------------------------------------------------------------------------------------
def _ordner_pruefen(dev, p, mid, z, name):
    """Ein Ordner der Wurzel: (k, rec, Anzahl der Kinder) oder None (nicht lesbar). Leer -> Anzahl 0."""
    a, fehler = _ha(dev, p, "browse_media", {"media_content_id": name, "media_content_type": "music_assistant"})
    if a is None:
        return None
    return len([x for x in _kinder(a) if _eintrag(x, mid, z) is not None])


def wurzel(dev, mid, p):
    """-> ({ordner: [...]}, None) oder (None, Fehlerantwort). Die vier bekannten Ordner von Music Assistant, leere nicht."""
    key, now = (dev["uid"], p["entity_id"]), time.monotonic()
    with _lock:
        hit = _wurzel.get(key)
    if hit and now - hit[0] < WURZEL_S:
        _merken(dev, mid, hit[2])                                   # frische Frist fuer die Kennungen
        return {"ordner": hit[1]}, None
    a, fehler = _ha(dev, p, "browse_media", {})
    if a is None:
        return None, fehler
    z = raum_ha._zeile(dev["uid"])
    da = {}
    for x in _kinder(a):
        if isinstance(x, dict) and x.get("media_content_id") in ORDNER and x.get("media_content_type") == "music_assistant" \
                and x.get("can_expand") is True and isinstance(x.get("title"), str):
            da[x["media_content_id"]] = x
    namen = [n for n in ORDNER if n in da]
    with ThreadPoolExecutor(max_workers=max(1, len(namen))) as ex:
        anzahl = dict(zip(namen, ex.map(lambda n: _ordner_pruefen(dev, p, mid, z, n), namen)))
    if namen and all(v is None for v in anzahl.values()):
        return None, _ha_fehler({"grund": "antwort"})
    out, paare = [], []
    for n in namen:
        if not anzahl[n]:                                           # leer oder nicht lesbar: kein Reiter
            continue
        k = _kennung(mid, n)
        rec = {"cid": n, "typ": "music_assistant", "art": "ordner", "spiel": False, "auf": True, "titel": ORDNER[n], "unter": "",
               "thumb": ""}
        paare.append((k, rec))
        out.append({"k": k, "art": n, "titel": ORDNER[n]})
    _merken(dev, mid, paare)
    with _lock:
        if len(_wurzel) >= WURZEL_N:
            _wurzel.clear()
        _wurzel[key] = (time.monotonic(), out, paare)
    return {"ordner": out}, None


def oeffnen(dev, mid, p, k):
    rec = _nachschlagen(dev, mid, k)
    if not rec["auf"]:
        raise Abgelehnt(400, "raum_anfrage", t("ungültige Anfrage"))
    a, fehler = _ha(dev, p, "browse_media", {"media_content_id": rec["cid"], "media_content_type": rec["typ"]})
    if a is None:
        return None, fehler
    z = raum_ha._zeile(dev["uid"])
    roh = _kinder(a)
    paare = _liste(dev, mid, roh, z, LISTE_MAX)
    return {"titel": rec["titel"], "art": rec["art"], "eintraege": [_ansicht(k2, r) for k2, r in paare],
            "gekappt": len(roh) >= LISTE_MAX}, None


def suchen(dev, mid, p, q):
    a, fehler = _ha(dev, p, "search_media", {"search_query": q, "media_filter_classes": list(_ART)})
    if a is None:
        return None, fehler
    z = raum_ha._zeile(dev["uid"])
    roh = _kinder(a)
    paare = _liste(dev, mid, roh, z, SUCHE_MAX)
    return {"eintraege": [_ansicht(k2, r) for k2, r in paare], "gekappt": len(roh) > SUCHE_MAX}, None


def spielen(dev, mid, p, k, enqueue):
    rec = _nachschlagen(dev, mid, k)
    if not rec["spiel"] or enqueue not in raum_ha.BIB_ENQUEUE:
        raise Abgelehnt(400, "raum_anfrage", t("ungültige Anfrage"))
    r = raum_medien._rufen(dev, "bibliothek_spielen", {"entity_id": p["entity_id"], "name": p["name"]}, rec["cid"], rec["typ"], enqueue,
                           ende=time.monotonic() + FRIST_S)
    if r.get("ok") is not True:
        if r.get("grund") == "nicht_unterstuetzt":
            raise Abgelehnt(409, "raum_medien_nicht_unterstuetzt", t("Das kann dieser Player nicht."))
        return _ha_fehler(r, p["name"])
    raum_medien.verwerfen(dev["uid"], p["entity_id"])
    return JSONResponse({"ok": True}, headers=_NO_STORE)


# --- Bilder ----------------------------------------------------------------------------------------------------------------
def _bild_holen(uid, adresse, ziel):
    """Ein Bild vom Music-Assistant-Rechner -> (typ, bytes) oder None. Ohne Token, ohne Weiterleitung, Adresse festgenagelt."""
    z = raum_ha._zeile(uid)
    if not z or not z["ma_url"]:
        return None
    try:
        sc, host, ma_port, ips = raum_ha.ziel_pruefen(z["ma_url"])
    except raum_ha.HaFehler:
        return None
    scheme, h, port = ziel
    if (sc, host) != (scheme, h):
        return None
    erlaubt = {str(raum_ha._ip(i)) for i in ips if raum_ha._ip(i) is not None}

    def ip_ok(ip, hh, pp):
        a = raum_ha._ip(ip)
        return a is not None and str(a) in erlaubt and str(hh).lower().strip("[]") == h and int(pp) == port \
            and raum_ha._ziel_ok(scheme, h, ma_port, str(a)) is None

    def nur_ziel(req):
        u = req.url
        if u.scheme != scheme or (u.host or "").lower() != h or (u.port or (443 if u.scheme == "https" else 80)) != port or u.userinfo:
            raise httpx.UnsupportedProtocol("nicht erlaubt")

    ende = time.monotonic() + BILD_FRIST_S
    cl = netguard.guarded_client(ip_ok, follow_redirects=False, trust_env=False,
                                 timeout=httpx.Timeout(BILD_FRIST_S, connect=min(3.0, BILD_FRIST_S)), event_hooks={"request": [nur_ziel]})
    try:
        with cl.stream("GET", adresse, headers={"Accept": "image/*", "Accept-Encoding": "identity", "User-Agent": "Saga-Raum"}) as r:
            if r.status_code != 200 or not (r.headers.get("content-type") or "").lower().startswith("image/") \
                    or r.headers.get("content-encoding", "identity").strip().lower() not in ("", "identity"):
                return None
            buf = bytearray()
            for teil in r.iter_bytes():
                buf += teil
                if len(buf) > BILD_MAX or time.monotonic() > ende:
                    return None
    except (httpx.HTTPError, netguard.Blocked, OSError):
        return None
    finally:
        cl.close()
    typ = raum_ha.bild_typ(bytes(buf))
    return (typ, bytes(buf)) if typ else None


def bild(dev, mid, p, k):
    """-> (typ, bytes, kennung) oder None (kein Bild)."""
    rec = _nachschlagen(dev, mid, k)
    z = raum_ha._zeile(dev["uid"])
    ziel = _bild_pfad_ok(z, rec["thumb"]) if rec["thumb"] else None
    if ziel is None:
        return None
    key, now = (dev["uid"], rec["thumb"]), time.monotonic()
    with _lock:
        hit = _bilder.get(key)
        if hit and now - hit[0] < BILD_S:
            _bilder.move_to_end(key)
            return hit[1], hit[2], hit[3]
    if not _bild_sem.acquire(timeout=BILD_FRIST_S):
        raise Abgelehnt(429, raum_daten.CODE_ZU_VIELE, t("Zu viele Anfragen – bitte kurz warten."))
    try:
        r = _bild_holen(dev["uid"], rec["thumb"], ziel)
    finally:
        _bild_sem.release()
    if r is None:
        return None
    kennung = hashlib.sha256(r[1]).hexdigest()[:12]
    with _lock:
        alt = _bilder.pop(key, None)
        if alt:
            _bild_summe[0] -= len(alt[2])
        _bilder[key] = (time.monotonic(), r[0], r[1], kennung)
        _bild_summe[0] += len(r[1])
        while _bilder and (len(_bilder) > BILD_N or _bild_summe[0] > BILD_BYTES):
            _, v = _bilder.popitem(last=False)
            _bild_summe[0] -= len(v[2])
    return r[0], r[1], kennung


def vergessen(uid, did, grund=None):
    """Display entkoppelt/gesperrt/Konto weg: Kennungen und Bilder weg."""
    if grund not in ("konto", "abgemeldet", "gesperrt", "entkoppelt"):
        return
    with _lock:
        for i in [i for i, d in _erlaubt.items() if (did is None or i == did) and (not d or any(v["uid"] == uid for v in d.values()))]:
            _erlaubt.pop(i, None)
        for k in [k for k in _wurzel if k[0] == uid]:
            _wurzel.pop(k, None)
        for k in [k for k in _bilder if k[0] == uid]:
            _bild_summe[0] -= len(_bilder.pop(k)[2])


raum.on_forget(vergessen)


# --- Endpunkte -------------------------------------------------------------------------------------------------------------
async def _lesen(dev, request, fn, *args):
    if not _bremse(_lese_rate, dev, LESEN_N, LESEN_S):
        return _zu_viele()
    try:
        r, fehler = await run_in_threadpool(fn, *args)
    except Abgelehnt as ex:
        return JSONResponse({"error": ex.msg, "code": ex.code}, status_code=ex.status, headers=_NO_STORE)
    return fehler if r is None else JSONResponse(r, headers=_NO_STORE)


@router.get("/api/raum/v1/medien/{mid}/bibliothek")
async def api_bibliothek(mid: str, request: Request, dev: dict = Depends(raum_device)):
    """Ohne k: die Ordner (Reiter); mit k: der Inhalt dieses Eintrags."""
    try:
        d, p = await run_in_threadpool(_spieler, dev, mid)
    except Abgelehnt as ex:
        return JSONResponse({"error": ex.msg, "code": ex.code}, status_code=ex.status, headers=_NO_STORE)
    k = request.query_params.get("k")
    if k is None:
        return await _lesen(d, request, wurzel, d, mid, p)
    return await _lesen(d, request, oeffnen, d, mid, p, k[:20])


@router.get("/api/raum/v1/medien/{mid}/bibliothek/suche")
async def api_suche(mid: str, request: Request, dev: dict = Depends(raum_device)):
    q = re.sub(r"\s+", " ", request.query_params.get("q", "")).strip()
    if not SUCHE_MIN <= len(q) <= SUCHE_LAENGE or not q.isprintable():
        return JSONResponse({"error": t("ungültige Anfrage"), "code": "raum_anfrage"}, status_code=400, headers=_NO_STORE)
    try:
        d, p = await run_in_threadpool(_spieler, dev, mid)
    except Abgelehnt as ex:
        return JSONResponse({"error": ex.msg, "code": ex.code}, status_code=ex.status, headers=_NO_STORE)
    return await _lesen(d, request, suchen, d, mid, p, q)


@router.post("/api/raum/v1/medien/{mid}/bibliothek/spielen")
async def api_spielen(mid: str, request: Request, dev: dict = Depends(raum_device)):
    """{k, enqueue: play|next} -> {ok}"""
    raum_daten._bremse(dev)
    b = await _body(request)
    if not isinstance(b, dict) or not isinstance(b.get("k"), str) or b.get("enqueue") not in raum_ha.BIB_ENQUEUE:
        return JSONResponse({"error": t("ungültige Anfrage"), "code": "raum_anfrage"}, status_code=400, headers=_NO_STORE)

    def los():
        d, p = _spieler(dev, mid)
        return spielen(d, mid, p, b["k"], b["enqueue"])
    try:
        return await run_in_threadpool(los)
    except Abgelehnt as ex:
        return JSONResponse({"error": ex.msg, "code": ex.code}, status_code=ex.status, headers=_NO_STORE)


@router.get("/api/raum/v1/medien/{mid}/bibliothek/bild")
async def api_bild(mid: str, request: Request, dev: dict = Depends(raum_device)):
    if not _bremse(_bild_rate, dev, BILD_RATE_N, BILD_RATE_S):
        return _zu_viele()

    def los():
        d, p = _spieler(dev, mid)
        return bild(d, mid, p, request.query_params.get("k", "")[:20])
    try:
        r = await run_in_threadpool(los)
    except Abgelehnt as ex:
        return JSONResponse({"error": ex.msg, "code": ex.code}, status_code=ex.status,
                            headers=dict(_NO_STORE, **({"Retry-After": "5"} if ex.status == 429 else {})))
    if r is None:
        return JSONResponse({"error": t("Kein Bild."), "code": "raum_kein_cover"}, status_code=404, headers=_NO_STORE)
    typ, daten, kennung = r
    return Response(daten, media_type="image/" + typ,
                    headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
                             "Content-Security-Policy": "default-src 'none'; sandbox", "ETag": '"' + kennung + '"'})
