"""Raumdisplay: Anruf-Identitaet des Displays (Ticket 3490, Stufe 1, Paket 1 - Schluessel und Bestaetigung, noch KEINE Anrufe).

Das Display wird NIE chat_device. Es hat eigene Schluessel (Ed25519 zum Signieren, X25519 zum Versiegeln) und eine
Anruf-Geraete-ID (32 Hex) in der eigenen Tabelle raum_anruf_geraet (Migration 58). Ein eigenes Chat-Geraet des Besitzers
(mit dem Identitaetsschluessel ident_sk) bestaetigt sie mit einem Zertifikat - der Server vermittelt nur.

Ablauf
  1. saga-raum erzeugt die Schluessel und ein Zufallsgeheimnis s (16 Byte, bleibt auf dem Display) und meldet an:
     POST /api/raum/v1/anruf/schluessel {id, sign_pub, enc_pub, tag, caps?} -> {bestaetigt, bid, ablauf?}.
     bestaetigt = false: bid (Bestaetigung, 10 min gueltig) steht im QR-Code <BASE_URL>/raum/anruf?d=<bid>#s=<s> (das
     Fragment erreicht den Server nie). Gleiche Schluessel und schon bestaetigt: {bestaetigt: true, bid: null}; nur caps
     (Faehigkeiten, z. B. {"mikro_aus": true}) werden dann aktualisiert. A1: Hat der Besitzer schon bestaetigt und das Display
     noch nicht abgeholt (Neustart dazwischen), kommt {bestaetigt: false, bid, abholen: true} - dieselbe bid, ohne Ablauf: das
     Display zeigt keinen QR-Code, sondern holt GET .../bestaetigung/<bid> ab; danach {bestaetigt: true, bid: null}. Andere Schluessel oder anderes Konto-Zertifikat:
     neue Bestaetigung noetig.
  2. Der Browser des Besitzers (Sitzung + X-Saga) holt GET /api/settings/raum/anruf/bestaetigung/<bid> (oeffentliche
     Schluessel, Tag, Anzeigename des Displays, aktuelle ident_pub), prueft das Tag mit s und signiert
     cert = Ed25519(ident_sk, cert_msg(uid, id, enc_pub, sign_pub)); dann
     POST dieselbe Adresse {cert, ident_pub, mac}, mac = HMAC-SHA256(s, owner_msg(ident_pub, cert)).
     Der Server prueft: Konto = Besitzer des Displays, ident_pub = aktuelle Chat-Identitaet des Kontos, Signatur von cert.
     Das schuetzt den Server nicht gegen sich selbst (er kennt s nicht), verhindert aber Muell.
  3. Das Display holt GET /api/raum/v1/anruf/bestaetigung/<bid> -> {status: wartet | bestaetigt | abgeholt | abgelaufen};
     bestaetigt bringt EINMAL {id, cert, ident_pub, mac}. Es prueft den MAC mit s und pinnt ident_pub.

Kodierung (v1, nichts Neues: lp() und verify() aus saga/chat.py; Binaerwerte in JSON als Base64 mit Auffuellung):
  cert_msg  = lp("saga-raum/v1/anruf-geraet", uid, id, enc_pub, sign_pub)       # id = die 32 Hex als Text, Schluessel roh
  cert      = Ed25519-Signatur (64 Byte) ueber cert_msg mit ident_sk des Kontos
  tag       = HMAC-SHA256(s, lp("disp", uid, id, sign_pub, enc_pub))          # 32 Byte
  mac       = HMAC-SHA256(s, lp("owner", ident_pub, cert))                    # 32 Byte
  Testvektoren: tests/vectors/raum_anruf.json (tools/raum_anruf_vectors.py erzeugt/prueft, tools/raum_anruf_vectors.mjs
  gegen static/chat-crypto.js und libsodium.js).

Gueltigkeit eines Zertifikats (bestaetigte(uid) und Antwort auf schluessel): cert gesetzt UND ident_pub = aktuelle
Chat-Identitaet des Kontos. "Neu beginnen" im Chat macht alle Zertifikate damit ungueltig, ohne dass etwas geloescht wird
(das Display meldet sich dann mit bestaetigt=false und zeigt wieder den QR-Code).

Aufraeumen: Entkoppeln (raum.on_forget "entkoppelt") und Konto loeschen ("konto", dazu USER_TABLES) loeschen Zeilen und
rufen die Hooks aus on_geraet_weg(fn) auf: fn(uid, raum_device_id|None, grund) - Paket 4 beendet damit laufende Anrufe.
Gesperrt laesst die Schluessel stehen (raum.gate/raum_device lehnt das gesperrte Display ohnehin ab). Verwaiste Zeilen
(Display gibt es nicht mehr, z. B. nach dem Zurueckspielen eines Backups) raeumt jede Anmeldung weg.
Schluessel und Geheimnisse (s, cert, mac) stehen in keinem Log."""
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import urllib.parse

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

import auth
from db import connect as _db
from saga import mfa, raum, testclock as _tc
from saga.chat import _identity, b64d, lp, verify
from saga.core import _api_guard, _body, _session_user, t, user_info
from saga.raum import raum_device

router = APIRouter()

DOMAIN = "saga-raum/v1/anruf-geraet"
TTL = 600                    # Bestaetigung gilt 10 Minuten
KEEP = 3600                  # abgelaufene Zeilen so lange behalten ("abgelaufen" statt "unbekannt")
AREA = "raum_anruf"          # auth.too_many: Fehlversuche des Besitzers (unbekannte bid, falsche Signatur)
ANMELDE_MAX, ANMELDE_FENSTER = 10, 600      # Anmeldungen der Schluessel je Display und Zeitfenster
CAPS_MAX = 512               # Bytes (JSON) der Faehigkeiten
CAPS_BOOL = ("mikro_aus", "ton", "frames")  # bekannte Schalter; unbekannte Schluessel werden verworfen
_HEX32 = re.compile(r"[0-9a-f]{32}")
_BID = re.compile(r"[0-9a-f]{32}")
_NOSTORE = {"Cache-Control": "no-store"}
_hits = {}
_hooks = []


# --- Kodierung -------------------------------------------------------------------------------------------------------
def cert_msg(uid, anruf_id, enc_pub, sign_pub):
    """Nachricht, die der Identitaetsschluessel des Besitzers signiert (enc_pub/sign_pub als Base64-Text oder 32 Byte)."""
    return lp(DOMAIN, uid, anruf_id, _raw(enc_pub), _raw(sign_pub))


def tag_msg(uid, anruf_id, sign_pub, enc_pub):
    return lp("disp", uid, anruf_id, _raw(sign_pub), _raw(enc_pub))


def mac_msg(ident_pub, cert):
    return lp("owner", _raw(ident_pub), _raw(cert))


def _raw(v):
    return v if isinstance(v, (bytes, bytearray)) else (b64d(v) or b"")


def hmac_sha256(s, msg):
    return hmac.new(s, msg, hashlib.sha256).digest()


# --- Hilfen ----------------------------------------------------------------------------------------------------------
def _rate_flush():
    _hits.clear()


_tc.on_flush(_rate_flush)


def _rate(did):
    now = time.time()
    h = [x for x in _hits.get(did, []) if now - x < ANMELDE_FENSTER]
    if len(h) >= ANMELDE_MAX:
        _hits[did] = h
        return False
    _hits[did] = h + [now]
    if len(_hits) > 20000:
        _hits.clear()
    return True


def _json(d, status=200, extra=None):
    return JSONResponse(d, status_code=status, headers=dict(_NOSTORE, **(extra or {})))


def _err(status, code, msg, **kw):
    return _json(dict({"error": msg, "code": code}, **kw), status, {"Retry-After": str(kw["retry_s"])} if "retry_s" in kw else None)


def _caps(v):
    """Faehigkeiten pruefen -> dict (nur bekannte Schalter, bool; alles andere faellt weg). Unbrauchbar -> {}."""
    if not isinstance(v, dict):
        return {}
    out = {k: v[k] for k in CAPS_BOOL if isinstance(v.get(k), bool)}
    return out if len(json.dumps(out)) <= CAPS_MAX else {}


def on_geraet_weg(fn):
    """fn(uid, raum_device_id|None, grund) nach dem Wegfall eines Anruf-Geraets eines Displays ("entkoppelt", "konto",
    "erneuert" = andere Schluessel angemeldet). Laufende Anrufe des Displays beenden (Paket 4). None = alle des Kontos."""
    if fn not in _hooks:
        _hooks.append(fn)


def _weg(uid, did, grund):
    for fn in list(_hooks):
        try:
            fn(uid, did, grund)
        except Exception as ex:  # noqa: BLE001 - ein Hook darf die anderen nicht aufhalten
            print(f"raum_anruf: Hook {getattr(fn, '__name__', '?')}: {type(ex).__name__}", flush=True)


def _hook(uid, did, grund):
    """raum.on_forget: Entkoppeln und Konto loeschen loeschen die Anruf-Zeilen; gesperrt/abgemeldet/freigaben lassen sie stehen."""
    if grund == "entkoppelt" and did is not None:
        with _db() as c, c:
            c.execute("DELETE FROM raum_anruf_bestaetigung WHERE raum_device_id=? AND uid=?", (did, uid))
            n = c.execute("DELETE FROM raum_anruf_geraet WHERE raum_device_id=? AND uid=?", (did, uid)).rowcount
        if n:
            _weg(uid, did, "entkoppelt")
    elif grund == "konto":
        with _db() as c, c:
            c.execute("DELETE FROM raum_anruf_bestaetigung WHERE uid=?", (uid,))
            c.execute("DELETE FROM raum_anruf_geraet WHERE uid=?", (uid,))
        _weg(uid, None, "konto")


raum.on_forget(_hook)


def _aufraeumen(c, now):
    """Abgelaufene Bestaetigungen und Zeilen ohne Display (Backup, Hook fehlgeschlagen) wegraeumen."""
    c.execute("DELETE FROM raum_anruf_bestaetigung WHERE expires < ?", (now - KEEP,))
    c.execute("DELETE FROM raum_anruf_bestaetigung b WHERE NOT EXISTS (SELECT 1 FROM raum_device d WHERE d.id=b.raum_device_id)")
    c.execute("DELETE FROM raum_anruf_geraet g WHERE NOT EXISTS (SELECT 1 FROM raum_device d WHERE d.id=g.raum_device_id)")


def _ident_pub(c, uid):
    i = _identity(c, uid)
    return i["ident_pub"] if i else None


def _gueltig(row_ident, aktuell):
    """Zertifikat gilt nur gegen die aktuelle Chat-Identitaet des Kontos (Vergleich der rohen Bytes)."""
    a, b = b64d(row_ident or ""), b64d(aktuell or "")
    return bool(a and b and hmac.compare_digest(a, b))


def bestaetigte(uid):
    """Bestaetigte Anruf-Geraete der Displays von uid (gueltiges Zertifikat gegen die aktuelle Identitaet), auch gesperrte
    (gesperrt-Feld; wer anruft, filtert) -> [{raum_device_id, device, name, raum, gesperrt, sign_pub, enc_pub, cert, ident_pub,
    caps}]. Paket 4/7: Zielliste unter GET /api/calls/geraete."""
    with _db() as c:
        ident = _ident_pub(c, uid)
        rows = c.execute("SELECT g.raum_device_id, g.device, d.name, d.raum, d.gesperrt, g.sign_pub, g.enc_pub, g.cert, g.ident_pub, g.caps "
                         "FROM raum_anruf_geraet g JOIN raum_device d ON d.id=g.raum_device_id AND d.uid=g.uid "
                         "WHERE g.uid=? AND g.cert IS NOT NULL ORDER BY g.raum_device_id", (uid,)).fetchall()
    return [{"raum_device_id": r[0], "device": r[1], "name": raum.anzeigename(r[2], r[3]), "raum": r[3], "gesperrt": bool(r[4]),
             "sign_pub": r[5], "enc_pub": r[6], "cert": r[7], "ident_pub": r[8], "caps": r[9] if isinstance(r[9], dict) else {}}
            for r in rows if _gueltig(r[8], ident)]


def status_je_display(uid):
    """Anruf-Status je Display des Kontos fuer die Einstellungen -> {raum_device_id: "bestaetigt" | "offen" | "neu"}.
    "neu": Zertifikat gehoert zu einer frueheren Chat-Identitaet (Konto-Schluessel geaendert). Displays ohne Anruf-Schluessel
    (aeltere Version) fehlen im Ergebnis. Keine Schluessel oder Zertifikate in der Antwort."""
    with _db() as c:
        ident = _ident_pub(c, uid)
        rows = c.execute("SELECT raum_device_id, cert, ident_pub FROM raum_anruf_geraet WHERE uid=?", (uid,)).fetchall()
    return {r[0]: ("offen" if not r[1] else "bestaetigt" if _gueltig(r[2], ident) else "neu") for r in rows}


# --- 1. Display: Schluessel anmelden --------------------------------------------------------------------------------
def anmelden(dev, b):
    """-> (status, json). Schluessel des Displays anmelden bzw. erneuern (siehe Modul-Docstring)."""
    uid, did = dev["uid"], dev["id"]
    anruf_id = b.get("id") if isinstance(b.get("id"), str) else ""
    sign_pub, enc_pub, tag = b.get("sign_pub"), b.get("enc_pub"), b.get("tag")
    if (not _HEX32.fullmatch(anruf_id) or b64d(sign_pub, 32) is None or b64d(enc_pub, 32) is None
            or (tag is not None and b64d(tag, 32) is None)):
        return 400, {"error": t("ungültige Anfrage"), "code": "raum_anfrage_ungueltig"}
    if "caps" in b and not isinstance(b.get("caps"), dict):
        return 400, {"error": t("ungültige Anfrage"), "code": "raum_anfrage_ungueltig"}
    caps = _caps(b.get("caps"))
    if not _rate(did):
        return 429, {"error": t("Zu viele Anmeldungen – bitte später erneut versuchen."), "code": "raum_zu_viele",
                     "retry_s": ANMELDE_FENSTER}
    now = time.time()
    # Normalisiert (Base64 mit Auffuellung), damit gleiche Schluessel gleich gespeichert werden
    sp, ep = base64.b64encode(b64d(sign_pub, 32)).decode(), base64.b64encode(b64d(enc_pub, 32)).decode()
    tg = base64.b64encode(b64d(tag, 32)).decode() if tag is not None else None
    with _db() as c, c:
        _aufraeumen(c, now)
        c.execute("SELECT 1 FROM raum_device WHERE id=? FOR UPDATE", (did,))          # ein Anmelden je Display zur Zeit
        if c.execute("SELECT 1 FROM raum_anruf_geraet WHERE device=? AND raum_device_id<>?", (anruf_id, did)).fetchone():
            return 409, {"error": t("Diese Anruf-Kennung ist schon vergeben."), "code": "raum_anruf_kennung_belegt"}
        cur = c.execute("SELECT device, sign_pub, enc_pub, cert, ident_pub, disp_tag FROM raum_anruf_geraet WHERE raum_device_id=?",
                        (did,)).fetchone()
        ident = _ident_pub(c, uid)
        gleich = bool(cur and cur[0] == anruf_id and cur[1] == sp and cur[2] == ep)
        if gleich and cur[3] and _gueltig(cur[4], ident):
            c.execute("UPDATE raum_anruf_geraet SET caps=?::jsonb WHERE raum_device_id=?", (json.dumps(caps), did))
            # A1: bestaetigt, aber noch nicht abgeholt (Display neu gestartet): die bid weiter nennen, das Display holt ab
            off = c.execute("SELECT id FROM raum_anruf_bestaetigung WHERE raum_device_id=? AND uid=? AND state='bestaetigt' "
                            "ORDER BY expires DESC LIMIT 1", (did, uid)).fetchone()
            if off:
                return 200, {"bestaetigt": False, "bid": off[0], "abholen": True}
            return 200, {"bestaetigt": True, "bid": None}
        if tg is None:
            return 400, {"error": t("ungültige Anfrage"), "code": "raum_anfrage_ungueltig"}
        erneuert = bool(cur and not gleich and cur[3])
        if cur:
            c.execute("UPDATE raum_anruf_geraet SET device=?, sign_pub=?, enc_pub=?, disp_tag=?, cert=NULL, ident_pub=NULL, "
                      "caps=?::jsonb, created=?, confirmed=NULL WHERE raum_device_id=?",
                      (anruf_id, sp, ep, tg, json.dumps(caps), now, did))
        else:
            c.execute("INSERT INTO raum_anruf_geraet (raum_device_id, uid, device, sign_pub, enc_pub, disp_tag, caps, created) "
                      "VALUES (?,?,?,?,?,?,?::jsonb,?)", (did, uid, anruf_id, sp, ep, tg, json.dumps(caps), now))
        c.execute("DELETE FROM raum_anruf_bestaetigung WHERE raum_device_id=?", (did,))      # eine offene Bestaetigung je Display
        bid = secrets.token_hex(16)
        c.execute("INSERT INTO raum_anruf_bestaetigung (id, raum_device_id, uid, expires, state) VALUES (?,?,?,?,'offen')",
                  (bid, did, uid, now + TTL))
    if erneuert:
        _weg(uid, did, "erneuert")
    print(f"raum_anruf: Display {did} meldet Anruf-Schluessel an (Bestaetigung offen)", flush=True)
    return 200, {"bestaetigt": False, "bid": bid, "ablauf": int(now + TTL)}


@router.post("/api/raum/v1/anruf/schluessel")
async def api_schluessel(request: Request, dev: dict = Depends(raum_device)):
    """Schluessel anmelden/erneuern {id, sign_pub, enc_pub, tag, caps?} -> {bestaetigt, bid, ablauf?} (siehe Modul-Docstring)."""
    b = await _body(request)
    if b is None:
        return _err(400, "raum_anfrage_ungueltig", t("ungültige Anfrage"))
    st, d = await run_in_threadpool(anmelden, dev, b)
    return _json(d, st, {"Retry-After": str(d["retry_s"])} if "retry_s" in d else None)


# --- 2. Display: Zertifikat abholen ---------------------------------------------------------------------------------
def abholen(dev, bid):
    """-> (status, json). Nur das Display, zu dem die Bestaetigung gehoert; das Zertifikat kommt genau einmal."""
    if not isinstance(bid, str) or not _BID.fullmatch(bid):
        return 404, {"error": t("Nicht gefunden"), "code": "raum_bestaetigung_unbekannt"}
    now = time.time()
    with _db() as c, c:
        r = c.execute("SELECT b.state, b.expires, b.cert, b.mac, g.device, g.ident_pub FROM raum_anruf_bestaetigung b "
                      "JOIN raum_anruf_geraet g ON g.raum_device_id=b.raum_device_id "
                      "WHERE b.id=? AND b.raum_device_id=? AND b.uid=? FOR UPDATE OF b", (bid, dev["id"], dev["uid"])).fetchone()
        if not r:
            return 404, {"error": t("Nicht gefunden"), "code": "raum_bestaetigung_unbekannt"}
        state, expires, cert, mac, anruf_id, ident_pub = r
        if state == "bestaetigt":
            if not _gueltig(ident_pub, _ident_pub(c, dev["uid"])):
                c.execute("DELETE FROM raum_anruf_bestaetigung WHERE id=?", (bid,))      # Identitaet gewechselt: gilt nicht mehr
                return 410, {"status": "abgelaufen"}
            c.execute("UPDATE raum_anruf_bestaetigung SET state='abgeholt', cert=NULL, mac=NULL WHERE id=? AND state='bestaetigt'", (bid,))
            return 200, {"status": "bestaetigt", "id": anruf_id, "cert": cert, "ident_pub": ident_pub, "mac": mac}
        if state == "abgeholt":
            return 200, {"status": "abgeholt"}
        if expires < now:
            return 410, {"status": "abgelaufen"}
        return 200, {"status": "wartet"}


@router.get("/api/raum/v1/anruf/bestaetigung/{bid}")
async def api_abholen(bid: str, dev: dict = Depends(raum_device)):
    """{status: wartet | bestaetigt | abgeholt | abgelaufen}; bestaetigt (einmal) bringt {id, cert, ident_pub, mac}."""
    st, d = await run_in_threadpool(abholen, dev, bid)
    return _json(d, st)


# --- 3. Besitzer: ansehen und bestaetigen (Sitzung + X-Saga) ---------------------------------------------------------
def _offen(c, uid, bid, now):
    """Zeile der Bestaetigung bid, nur wenn sie zu einem Display von uid gehoert -> (zeile|None, fehler|None)."""
    if not isinstance(bid, str) or not _BID.fullmatch(bid):
        return None, (404, {"error": t("Nicht gefunden"), "code": "raum_bestaetigung_unbekannt"})
    r = c.execute("SELECT b.state, b.expires, b.raum_device_id, g.device, g.sign_pub, g.enc_pub, g.disp_tag, d.name, d.raum "
                  "FROM raum_anruf_bestaetigung b JOIN raum_anruf_geraet g ON g.raum_device_id=b.raum_device_id AND g.uid=b.uid "
                  "JOIN raum_device d ON d.id=b.raum_device_id AND d.uid=b.uid WHERE b.id=? AND b.uid=?", (bid, uid)).fetchone()
    if not r:
        return None, (404, {"error": t("Nicht gefunden"), "code": "raum_bestaetigung_unbekannt"})
    if r[0] != "offen":
        return None, (409, {"error": t("Dieses Display ist schon bestätigt."), "code": "raum_bestaetigung_benutzt"})
    if r[1] < now:
        return None, (410, {"error": t("Die Bestätigung ist abgelaufen. Am Display eine neue starten."), "code": "raum_bestaetigung_abgelaufen"})
    return r, None


def ansehen(uid, bid, ip):
    wait = auth.too_many(uid, ip, AREA)
    if wait:
        return 429, {"error": auth.fail_text(wait), "code": "raum_zu_viele", "retry_s": int(wait)}
    with _db() as c:
        r, err = _offen(c, uid, bid, time.time())
        ident = _ident_pub(c, uid)
    if err:
        if err[0] != 409:
            auth.note_fail(uid, ip, AREA)
        return err
    if not ident:
        return 409, {"error": t("Chats sind für dieses Konto noch nicht eingerichtet."), "code": "raum_keine_identitaet"}
    return 200, {"bid": bid, "display": {"id": r[2], "name": raum.anzeigename(r[7], r[8]), "raum": r[8]}, "id": r[3],
                 "sign_pub": r[4], "enc_pub": r[5], "tag": r[6], "ident_pub": ident, "ablauf": int(r[1]), "uid": uid}


def bestaetigen(uid, bid, b, ip):
    """-> (status, json). Zertifikat des Besitzers speichern (einmalig, atomar)."""
    wait = auth.too_many(uid, ip, AREA)
    if wait:
        return 429, {"error": auth.fail_text(wait), "code": "raum_zu_viele", "retry_s": int(wait)}
    cert, ident_pub, mac = b.get("cert"), b.get("ident_pub"), b.get("mac")
    if b64d(cert, 64) is None or b64d(ident_pub, 32) is None or b64d(mac, 32) is None:
        return 400, {"error": t("ungültige Anfrage"), "code": "raum_anfrage_ungueltig"}
    now = time.time()
    with _db() as c, c:
        r, err = _offen(c, uid, bid, now)
        if err:
            if err[0] != 409:
                auth.note_fail(uid, ip, AREA, c)
            return err
        ident = _ident_pub(c, uid)
        if not ident:
            return 409, {"error": t("Chats sind für dieses Konto noch nicht eingerichtet."), "code": "raum_keine_identitaet"}
        if not _gueltig(ident_pub, ident):
            auth.note_fail(uid, ip, AREA, c)
            return 409, {"error": t("Der Identitätsschlüssel passt nicht zu deinem Konto. Chats öffnen und neu versuchen."),
                         "code": "raum_identitaet"}
        if not verify(ident_pub, cert, cert_msg(uid, r[3], r[5], r[4])):
            auth.note_fail(uid, ip, AREA, c)
            return 400, {"error": t("Ungültige Signatur."), "code": "raum_signatur"}
        cert_n, ident_n, mac_n = (base64.b64encode(b64d(x)).decode() for x in (cert, ident_pub, mac))
        n = c.execute("UPDATE raum_anruf_bestaetigung SET state='bestaetigt', cert=?, mac=? WHERE id=? AND state='offen'",
                      (cert_n, mac_n, bid)).rowcount
        if not n:
            return 409, {"error": t("Dieses Display ist schon bestätigt."), "code": "raum_bestaetigung_benutzt"}
        c.execute("UPDATE raum_anruf_geraet SET cert=?, ident_pub=?, confirmed=? WHERE raum_device_id=?", (cert_n, ident_n, now, r[2]))
    print(f"raum_anruf: Anruf-Geraet von Display {r[2]} bestaetigt", flush=True)
    return 200, {"ok": True, "display": {"id": r[2], "name": raum.anzeigename(r[7], r[8]), "raum": r[8]}}


def _owner(request, mfa_pruefen=True):
    """Sitzung + X-Saga. mfa_pruefen nur beim Bestaetigen (wie POST /api/settings/raum/koppeln): GET-Routen sperrt bei
    fehlendem zweiten Faktor allein die strenge Sperre (mfa_gate, Schalter mfa_strict) - tests/zweifaktor_sperre.py."""
    uid = _api_guard(request)
    if not uid:
        return None, _err(401, "unauthorized", "unauthorized")
    if mfa_pruefen and mfa.setup_needed(uid):
        from saga import mfa_gate
        return None, mfa_gate.block_json()
    return uid, None


@router.get("/api/settings/raum/anruf/bestaetigung/{bid}")
async def api_ansehen(bid: str, request: Request):
    """Besitzer: Bestaetigungsdaten {bid, display, id, sign_pub, enc_pub, tag, ident_pub, ablauf}; fremde/unbekannte bid 404."""
    uid, err = _owner(request, mfa_pruefen=False)
    if err:
        return err
    st, d = await run_in_threadpool(ansehen, uid, bid, mfa.ip_of(request))
    return _json(d, st, {"Retry-After": str(d["retry_s"])} if "retry_s" in d else None)


@router.post("/api/settings/raum/anruf/bestaetigung/{bid}")
async def api_bestaetigen(bid: str, request: Request):
    """Besitzer: {cert, ident_pub, mac} -> {ok, display}. Einmalig; ident_pub muss die aktuelle Chat-Identitaet sein."""
    uid, err = _owner(request)
    if err:
        return err
    b = await _body(request)
    if b is None:
        return _err(400, "raum_anfrage_ungueltig", t("ungültige Anfrage"))
    st, d = await run_in_threadpool(bestaetigen, uid, bid, b, mfa.ip_of(request))
    return _json(d, st, {"Retry-After": str(d["retry_s"])} if "retry_s" in d else None)


# --- 4. Seite am Handy/Rechner des Besitzers (Web, angemeldet) -----------------------------------------------------------
def _page(request, status=200, **kw):
    from saga.web_auth import _auth_page        # spaet: web_auth haengt an dashboard/mfa
    r = _auth_page(request, "raum_anruf.html", status=status, **kw)
    r.headers.update(_NOSTORE)
    if kw.get("mode") == "form":     # libsodium.js braucht WebAssembly - nur diese Seite (wie /chats), sonst bleibt die CSP gleich
        r.headers["Content-Security-Policy"] = r.headers["Content-Security-Policy"].replace("script-src 'self'", "script-src 'self' 'wasm-unsafe-eval'")
    r.headers["Referrer-Policy"] = "no-referrer"          # s steht im Fragment (geht nie in den Referer) - trotzdem nichts nach aussen
    return r


@router.get("/raum/anruf", response_class=HTMLResponse)
def anruf_page(request: Request, d: str = ""):
    """QR-Code des Displays <BASE_URL>/raum/anruf?d=<bid>#s=<s>. Der Server sieht nur bid (kein Geheimnis); die Pruefung mit s und
    das Signieren laufen im Browser (static/raum_anruf.js). Nicht angemeldet: kleine Seite, die s in diesem Tab merkt und zur
    Anmeldung fuehrt (das Fragment ginge beim Anmelden sonst verloren)."""
    uid = _session_user(request)
    gut = bool(_BID.fullmatch(d or ""))
    if not uid:
        # 401 mit kleiner Seite statt 303: nur so kann das Skript das Fragment (s) entfernen, bevor der Browser es auf die
        # Zielseite uebernimmt, und bei gueltigem d in diesem Tab merken. Ohne gueltiges d geht es nur nach /login.
        ziel = "/login?next=" + urllib.parse.quote(f"/raum/anruf?d={d}", safe="/") if gut else "/login"
        return _page(request, 401, mode="login", ziel=ziel)
    if not gut:
        return _page(request, 400, mode="error", msg=t("Dieser Link ist ungültig. Am Display den QR-Code noch einmal scannen."))
    if (go := mfa.setup_redirect(request, uid)) is not None:
        # wie oben: kein 303 (das Fragment mit s wuerde auf /security mitwandern), sondern die Seite, die es zuerst entfernt
        return _page(request, 200, mode="login", ziel=go.headers.get("location") or "/security", weiter="mfa")
    if not raum.darf_koppeln(uid):
        return _page(request, 403, mode="error", msg=t("Raumdisplays sind für dein Konto nicht freigegeben. Frag deinen Admin."))
    info = user_info(uid) or {}
    return _page(request, mode="form", bid=d, uid=uid, user=info.get("name") or uid)
