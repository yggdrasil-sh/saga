"""Raumdisplay (Bugs-DB 2956, Plan "Raumdisplay Stufe 1" Abschnitte 1.1 und 3): Geraetetyp mit sehr engem Zugang.

Ein Raumdisplay (z. B. Kuechentablet im Gastnetz) gehoert einem Konto (uid = Besitzer) und meldet sich mit einem eigenen
Token "sgr_..." (256 Bit, gespeichert nur als SHA-256 wie hkd_/hk_/sga_). Bewusst kein hkd_/hk_/sga_: keine bestehende
Route nimmt dieses Praefix an.

Zentrale Sperre, Ablehnen als Standard - zwei Linien, beide in app.py eingebaut:
  1. Sperre (ASGI-Middleware, aeusserste Schicht): traegt eine Anfrage (HTTP oder WebSocket) irgendwo ein sgr_-Token -
     in Authorization (jedes Schema), X-API-Key, X-Saga-Token, jedem anderen Kopf ausser Cookie oder einem Wert der
     Abfrage (?x=sgr_...) - und liegt der Pfad nicht unter /api/raum/v1/, antwortet sie 403 {"code": "raum_scope"}
     (WebSocket: Schliessen vor dem Aufbau mit WS_CLOSE). Das greift vor allem anderen: auch fuer die eigenen ASGI-Wege
     ausserhalb des Routings (/api/collab, /api/push/stream), /static, unbekannte Pfade und jede kuenftige Route.
     Ob das Token gueltig ist, spielt dafuer keine Rolle (keine Datenbank).
  2. gate() (Abhaengigkeit jeder Route wie mfa_gate.gate): auch unter /api/raum/v1/ kommt ein sgr_-Token nur an Routen,
     deren Pfad-Schablone dort liegt UND deren Endpunkt aus einem Raum-Modul stammt (saga.raum*). Faengt Routen mit
     Pfad-Umwandlern ab, die eine Adresse unter /api/raum/v1/ zufaellig auch treffen koennten.

Wer ist das Display? raum_device() (Abhaengigkeit fuer Routen unter /api/raum/v1/): nur Authorization: Bearer sgr_...
-> Geraet. Fehlercodes (Entscheidung zu Bugs-DB 2957, je Zustand genau einer, in dieser Reihenfolge):
  401 raum_anmeldung_fehlt   kein Bearer-Token bzw. keins der Form sgr_ (z. B. ein Proxy hat den Kopf entfernt) - das
                             Display behaelt sein Token
  401 raum_entkoppelt        Token unbekannt: Display entkoppelt (auch selbst, POST /api/raum/v1/entkoppeln) oder
                             Besitzerkonto geloescht. Der EINZIGE Fall, in dem das Display sein Token loeschen soll.
  403 raum_konto_gesperrt    Besitzerkonto gesperrt (Admin bzw. LDAP); entsperrt laeuft das Display mit demselben Token
                             weiter (hat der Admin beim Sperren alle Zugaenge widerrufen: danach raum_gesperrt)
  403 raum_nicht_erlaubt     Raumdisplays fuer den Besitzer nicht erlaubt (darf_koppeln: Admin-Schalter "raum" aus oder
                             Gruppe entzogen)
  403 raum_gesperrt          Display gesperrt (Besitzer oder Widerruf aller Zugaenge, Kopplung bleibt)
Ein 401 ohne diese Codes (fremder Proxy o. ae.) behandelt das Display wie "gesperrt" (Token behalten). Die strenge
2FA-Sperre (saga.mfa_gate) zaehlt sgr_ als Zugang des Besitzers. raum_device ist async: die Sprache des Besitzerkontos (Konto-Einstellung) gilt so fuer die Meldungen und den
ganzen Endpunkt (eine synchrone Abhaengigkeit liefe im Threadpool - ihre ContextVar kaeme nicht an).

Gesperrt (Kopplung bleibt, Entsperren per Tipp in den Einstellungen, ohne neue Kopplung; Bugs-DB 2975), Grund in
sperrgrund: "besitzer" = selbst gesperrt (Einstellungen), "abgemeldet" = alle Zugaenge des Kontos widerrufen
(userdata.revoke_user_logins: "ueberall abmelden" im Admin-Bereich, Passwortwechsel mit Abmelden der Geraete - eigener
oder durch den Admin -, Konto durch den Admin gesperrt). Admin-Schalter aus oder Gruppe entzogen schreibt NICHT in
gesperrt: das wird bei jeder Anfrage aus darf_koppeln() berechnet - wieder erlaubt, laufen die Displays ohne neue
Einrichtung weiter, und eine eigene Sperre des Besitzers bleibt bestehen.

Sperren/Entsperren/Entkoppeln: Einstellungen des Besitzers (/api/settings/raum..., Sitzung + X-Saga); entkoppeln kann sich
das Display auch selbst ("Das bin ich nicht - trennen", POST /api/raum/v1/entkoppeln). Danach laufen die
mit on_forget() angemeldeten Hooks (spaeter: offene Verbindungen des Displays schliessen). Eigene Hooks statt
core.on_forget_device: dort ist did die ID einer Geraete-Anmeldung (device_login) - eine Raumdisplay-ID wuerde dort als
fremdes Geraet gelesen (push_stream schloesse z. B. die Verbindung des Geraets mit derselben Nummer).

Admin-Bereich: Einstellung "raum" (auth.DEFAULTS, Admin > KI-Assistent > Raumdisplay-KI): enabled/groups = wer koppeln
und ein Display benutzen darf (darf_koppeln), model/api_key/quota_* fuer den Sprach-Endpunkt (spaetere Tickets).

Kopplung (QR mit Vergleichssymbolen, Bugs-DB 2957): saga/raum_koppeln.py - legt das Display erst beim Abholen des Tokens
ueber _anlegen an (ein Schreibvorgang mit dem Abholen)."""
import json
import re
import secrets
import time
from urllib.parse import unquote_plus

from fastapi import APIRouter, Depends, Request
from fastapi.requests import HTTPConnection
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import auth
from db import clean_line, connect as _db
from saga import i18n
from saga.core import _api_guard, _bad, _body, _tok_hash, mark_authed, t, user_info, user_lang

router = APIRouter()

PREFIX = "sgr_"
SCOPE = "/api/raum/v1/"              # einziger Bereich fuer sgr_ (Pfad-Praefix der Adresse und der Routen-Schablone)
MODULE = "saga.raum"                 # Endpunkte fuer sgr_ nur aus saga.raum bzw. saga.raum_* (kuenftige Raum-Module)
CODE_SCOPE = "raum_scope"            # sgr_ ausserhalb SCOPE (403)
CODE_GESPERRT = "raum_gesperrt"      # Display gesperrt (403, Kopplung bleibt)
CODE_ENTKOPPELT = "raum_entkoppelt"  # Token unbekannt: entkoppelt oder Besitzerkonto geloescht (401, Display loescht das Token)
CODE_ANMELDUNG_FEHLT = "raum_anmeldung_fehlt"   # kein Bearer sgr_... (401, Display behaelt sein Token)
CODE_KONTO_GESPERRT = "raum_konto_gesperrt"     # Besitzerkonto gesperrt (403, Kopplung bleibt)
CODE_NICHT_ERLAUBT = "raum_nicht_erlaubt"   # Admin-Schalter aus oder Gruppe entzogen (403, berechnet, Kopplung bleibt)
GRUND_BESITZER = "besitzer"          # sperrgrund: selbst gesperrt (Einstellungen)
GRUND_ABGEMELDET = "abgemeldet"      # sperrgrund: alle Zugaenge des Kontos widerrufen (userdata.revoke_user_logins)
WS_CLOSE = 4403                      # WebSocket mit sgr_ ausserhalb SCOPE: vor dem Aufbau schliessen (HTTP 403)
TOKEN_MAX = 100                      # "sgr_" + 43 Zeichen; laengere Werte sind nie ein Token
LUECKE_S = 300.0                    # 3063: so lange ohne Lebenszeichen = Luecke in der Beobachtung (Display aus)
SEEN_GAP = 60.0                      # last_seen hoechstens so oft schreiben (app_version-Wechsel sofort)
NAME_MAX, RAUM_MAX, VER_MAX = 60, 60, 40

# Token-Form an einer Wortgrenze (Anfang, Leerraum, , ; = : " '): "Bearer sgr_...", "?t=sgr_...", "sgr_..." -
# nicht mitten in fremden Werten (Seiten-Adresse "...-sgr_..." im Referer o. ae.).
_TOK_RX = re.compile(r"(?:^|[\s,;=:\"'])sgr_[A-Za-z0-9_-]{16,}")
_SKIP_HDR = (b"cookie",)             # Saga liest nie Schluessel aus Cookies (Sitzung = signiertes Cookie)


# --- Erkennen (ohne Datenbank) -------------------------------------------------------------------------------------
def carries(scope):
    """Traegt diese Anfrage irgendwo ein sgr_-Token (Kopf ausser Cookie, Abfrage)? Gueltig oder nicht."""
    for k, v in scope.get("headers") or ():
        if b"sgr_" in v and k.lower() not in _SKIP_HDR and _TOK_RX.search(v.decode("latin-1")):
            return True
    q = scope.get("query_string") or b""
    # dekodiert wie Starlette (QueryParams): auch %73gr_..., sgr%5F...
    return bool(q) and _TOK_RX.search(unquote_plus(q.decode("latin-1"))) is not None


def in_scope(scope):
    """Adresse unter /api/raum/v1/ (wie der Router sie sieht: dekodierter Pfad ohne root_path)."""
    path = scope.get("path") or ""
    root = scope.get("root_path") or ""
    if root and path.startswith(root):
        path = path[len(root):]
    return path.startswith(SCOPE)


def scope_json():
    return JSONResponse({"error": t("Dieser Zugang gilt nur für das Raumdisplay."), "code": CODE_SCOPE},
                        status_code=403, headers={"Cache-Control": "no-store"})


class Sperre:
    """ASGI-Middleware (aeusserste Schicht in app.py und admin.py): sgr_ ausserhalb /api/raum/v1/ -> 403 raum_scope.
    frei=False (Admin-Bereich): sgr_ ueberall gesperrt."""

    def __init__(self, app, frei=True):
        self.app, self.frei = app, frei

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket") and carries(scope) and not (self.frei and in_scope(scope)):
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": WS_CLOSE})
                return
            await scope_json()(scope, receive, send)
            return
        await self.app(scope, receive, send)


class Abgelehnt(Exception):
    """Antwort fuer Raumdisplay-Anfragen (-> handler in app.py): Status, Code, Meldung."""

    def __init__(self, status, code, msg):
        super().__init__(code)
        self.status, self.code, self.msg = status, code, msg


async def handler(conn, exc):
    if conn.scope.get("type") == "websocket":
        await conn.close(code=WS_CLOSE if exc.code == CODE_SCOPE else 4401 if exc.status == 401 else 4403)
        return None
    return JSONResponse({"error": exc.msg, "code": exc.code}, status_code=exc.status, headers={"Cache-Control": "no-store"})


def _raum_route(route):
    if route is None:
        return False
    pf = getattr(route, "path_format", None) or getattr(route, "path", "") or ""
    mod = getattr(getattr(route, "endpoint", None), "__module__", "") or ""
    return pf.startswith(SCOPE) and (mod == MODULE or mod.startswith(MODULE + "_"))


async def gate(conn: HTTPConnection):
    """Abhaengigkeit jeder Route (app.py, vor mfa_gate.gate): sgr_ nur an Raum-Routen unter /api/raum/v1/."""
    scope = conn.scope
    if carries(scope) and not _raum_route(scope.get("route")):
        raise Abgelehnt(403, CODE_SCOPE, t("Dieser Zugang gilt nur für das Raumdisplay."))


# --- Geraete -------------------------------------------------------------------------------------------------------
def ist_echo(uid, did):
    """True, wenn das eigene Raumgeraet did ein Echo-Dot ist (art 'echo', saga/echo_geraete.py): Stimme und Spracherkennung
    sind dort nicht frei waehlbar (Echo spricht immer mit der ElevenLabs-Stimme des Kontos und braucht die Spracherkennung)."""
    with _db() as c:
        r = c.execute("SELECT art FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    return bool(r and r[0] == "echo")


_COLS = "id, uid, name, raum, pubkey, prefix, created, last_seen, app_version, gesperrt, einstellungen, sperrgrund, art"


def _row(r):
    return {"id": r[0], "uid": r[1], "name": r[2], "raum": r[3], "pubkey": r[4], "prefix": r[5], "created": r[6],
            "last_seen": r[7], "app_version": r[8], "gesperrt": bool(r[9]),
            "einstellungen": r[10] if isinstance(r[10], dict) else {}, "sperrgrund": (r[11] or "") if r[9] else "",
            "art": r[12] or "display"}                 # 3255: 'echo' = Echo-Dot am EchoMuse-Controller (saga/echo_geraete.py)


# Standardname ohne Name und Raum (Kopplung, saga/raum_koppeln.py). Fest auf Deutsch, nie uebersetzt vergeben (3077).
STANDARD_NAME = "Raumdisplay"


def _line(v, n):
    return re.sub(r"\s+", " ", clean_line(v if isinstance(v, str) else "")).strip()[:n]


def _gleich(a, b):
    """3056: Name und Raum gelten als gleich, wenn sie sich nur in Gross-/Kleinschreibung und Leerraum unterscheiden."""
    return _line(a, 400).casefold() == _line(b, 400).casefold()


def anzeigename(name, raum):
    """3056: Name fuers Display-Kopfzeilen-"Name · Raum": leer, wenn er den Raum nur wiederholt (das Display zeigt dann
    nur den Raum). Aeltere Displays (kein Update noetig) lassen einen leeren Namen aus. 3077: der fruehere Standardname
    (STANDARD_NAME, vor 3056 bei leerem Namen vergeben) gilt mit Raum wie ein leerer Name - genau dieser Wert, nicht
    aehnliche oder frei gewaehlte Namen; ohne Raum bleibt er (sonst stuende nichts da)."""
    name, raum = _line(name, NAME_MAX), _line(raum, RAUM_MAX)
    return "" if (not name or (raum and (_gleich(name, raum) or name == STANDARD_NAME))) else name


def wirksamer_raum(dev):
    """3051: der Raum, den ein Display fachlich hat: das Feld raum, sonst der Name (Displays von vor 3056 haben nur einen
    Namen). Der fruehere Standardname (STANDARD_NAME) ist kein Raum. dev: Display (dict mit name/raum) oder (name, raum).
    Nur fuer Entscheidungen (Bereich der Player, Ducking, Kontext an das Modell) - nicht fuer Anzeige oder Kopplung."""
    name, raum = (dev if isinstance(dev, (tuple, list)) else (dev.get("name"), dev.get("raum")))
    raum, name = _line(raum, RAUM_MAX), _line(name, NAME_MAX)
    return raum or ("" if name == STANDARD_NAME else name)


def anlegen(uid, name, raum="", pubkey="", app_version=""):
    """Neues Display fuer uid -> (id, token im Klartext - nur dieses eine Mal). Fuer Tests; die Kopplung (Bugs-DB 2957)
    nimmt _anlegen in ihrer eigenen Transaktion."""
    with _db() as c, c:
        return _anlegen(c, uid, name, raum, pubkey, app_version)


def _anlegen(c, uid, name, raum="", pubkey="", app_version=""):
    """In der Transaktion c: Display anlegen -> (id, token im Klartext). Gespeichert wird nur der Hash."""
    name = _line(name, NAME_MAX) or _line(raum, RAUM_MAX) or STANDARD_NAME      # 3056: ohne eigenen Namen der Raum
    tok = PREFIX + secrets.token_urlsafe(32)
    did = c.execute("INSERT INTO raum_device (uid, name, raum, pubkey, token_hash, prefix, created, app_version) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (uid, name, _line(raum, RAUM_MAX), str(pubkey or "")[:200], _tok_hash(tok), tok[:10], time.time(),
                     _line(app_version, VER_MAX))).lastrowid
    return did, tok


def _rotieren(c, did, uid):
    """In der Transaktion c (2965, verlorene Antwort beim Abholen): neues Token fuer ein Display, das sich noch nie gemeldet
    hat (last_seen leer), nicht gesperrt und noch vorhanden ist -> Klartext oder None. Ein Schritt (eine UPDATE-Zeile): das
    erste Token wird sofort ungueltig, gleichzeitige Aufrufe oder ein gleichzeitiges hallo gewinnen nie beide."""
    tok = PREFIX + secrets.token_urlsafe(32)
    n = c.execute("UPDATE raum_device SET token_hash=?, prefix=? WHERE id=? AND uid=? AND last_seen IS NULL AND NOT gesperrt",
                  (_tok_hash(tok), tok[:10], did, uid)).rowcount
    return tok if n else None


def _zeile(raw):
    """Klartext -> Zeile (dict) oder None; ohne Pruefung von Konto, Freigabe und Sperre."""
    if not isinstance(raw, str) or not raw.startswith(PREFIX) or len(raw) > TOKEN_MAX:
        return None
    with _db() as c:
        r = c.execute(f"SELECT {_COLS} FROM raum_device WHERE token_hash=?", (_tok_hash(raw),)).fetchone()
    return _row(r) if r else None


def aufloesen(raw):
    """Klartext -> (geraet|None, code|None, sprache). Synchron (Datenbank). code None = in Ordnung; sonst (Reihenfolge wie
    im Modul-Docstring) CODE_ANMELDUNG_FEHLT (kein sgr_), CODE_ENTKOPPELT (unbekannt bzw. Besitzerkonto geloescht),
    CODE_KONTO_GESPERRT, CODE_NICHT_ERLAUBT (darf_koppeln nein) oder CODE_GESPERRT. sprache = im Besitzerkonto gewaehlte
    Sprache ('' = automatisch bzw. kein Besitzer).
    Konto und Gruppen kommen aus user_info ohne fresh (CACHE_TTL, Standard 60 s): jede Anfrage eines Displays fragt sonst
    LDAP ab. Eine Sperre bzw. ein Gruppenentzug in LDAP wirkt so nach dem Abgleich bzw. spaetestens nach dem Zwischenspeicher;
    das Einloesen einer Kopplung (selten) prueft frisch (raum_koppeln)."""
    if not isinstance(raw, str) or not raw.startswith(PREFIX):
        return None, CODE_ANMELDUNG_FEHLT, ""
    dev = _zeile(raw)
    if dev is None:
        return None, CODE_ENTKOPPELT, ""
    if user_info(dev["uid"]) is None:
        # gesperrt (Zeile in users, disabled bzw. in LDAP gesperrt) oder geloescht (keine Zeile; die Displays verschwinden
        # beim Loeschen mit USER_TABLES - hier nur, wenn es den Besitzer nie gab)
        if auth.get_user(dev["uid"]) is None:
            return None, CODE_ENTKOPPELT, ""
        return dev, CODE_KONTO_GESPERRT, _lang_of(dev["uid"])
    lang = _lang_of(dev["uid"])
    if not darf_koppeln(dev["uid"]):
        return dev, CODE_NICHT_ERLAUBT, lang
    if dev["gesperrt"]:
        return dev, CODE_GESPERRT, lang
    return dev, None, lang


def _lang_of(uid):
    try:
        return user_lang(uid)
    except Exception:  # noqa: BLE001 - Datenbank gerade weg: Sprache der Anfrage reicht
        return ""


def _meldung(code):
    if code == CODE_ANMELDUNG_FEHLT:
        return t("Anmeldung fehlt: Das Raumdisplay hat kein gültiges Token mitgeschickt.")
    if code == CODE_KONTO_GESPERRT:
        return t("Das Konto dieses Raumdisplays ist gesperrt.")
    if code == CODE_GESPERRT:
        return t("Dieses Raumdisplay ist gesperrt.")
    if code == CODE_NICHT_ERLAUBT:
        return t("Raumdisplays sind für dieses Konto gerade nicht freigegeben.")
    return t("Dieses Raumdisplay ist nicht mehr gekoppelt.")


def gesehen(dev, app_version=None, force=False):
    """last_seen (gedrosselt, SEEN_GAP) und app_version mitfuehren."""
    now = time.time()
    ver = _line(app_version, VER_MAX) if app_version is not None else None
    changed = ver is not None and ver != dev.get("app_version")
    if not (force or changed or not dev.get("last_seen") or now - dev["last_seen"] >= SEEN_GAP):
        return
    vorher = dev.get("last_seen")
    luecke = isinstance(vorher, (int, float)) and now - vorher > LUECKE_S
    with _db() as c, c:
        if changed:
            c.execute("UPDATE raum_device SET last_seen=?, app_version=? WHERE id=?", (now, ver, dev["id"]))
        else:
            c.execute("UPDATE raum_device SET last_seen=? WHERE id=?", (now, dev["id"]))
        if luecke:      # 3063: dauerhaft merken (hallo, Long-Poll u. a. kommen vor dem naechsten /zustand); nur der aelteste Wert
            c.execute("UPDATE raum_device SET einstellungen = jsonb_set(COALESCE(einstellungen, '{}'::jsonb), '{luecke_seit}', "
                      "?::jsonb, true) WHERE id=? AND (einstellungen IS NULL OR einstellungen->'luecke_seit' IS NULL)",
                      (json.dumps(int(vorher)), dev["id"]))
            if isinstance(dev.get("einstellungen"), dict):
                dev["einstellungen"].setdefault("luecke_seit", int(vorher))
    dev["last_seen"] = now
    if changed:
        dev["app_version"] = ver


# 3188: Aktivierungswoerter, die das Display in hallo meldet - Grenzen und Zeichen wie im Display (saga_raum/rechner.py:
# WACHWORT_MAX, WACHWORT_KENNUNG; Name = Woerter der Kennung gross geschrieben, sprache.py wachwoerter)
WACH_MAX = 20
WACH_ID_MAX = 40
WACH_NAME_MAX = 60
_WACH_ID = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*")
_WACH_NAME = re.compile(r"[A-Za-z0-9]+(?: [A-Za-z0-9]+)*")


def wach_kennung(text):
    """Aktivierungswort (Text aus den Einstellungen) -> Kennung zum Vergleich mit den Modellen, genau wie das Display
    (rechner.wachwort_wunsch): "Hey Jarvis" / " HEY-jarvis " -> "hey_jarvis"; leer = Standard."""
    return "_".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))[:WACH_ID_MAX]


def wach_modelle(liste, aktiv):
    """[{id, name}] und aktive Kennung (aus hallo oder gespeichert) -> {"modelle": [{id, name}], "aktiv": id|""} oder None.
    Ungueltige Eintraege (keine Kennung der Form [a-z0-9]+(_[a-z0-9]+)*, zu lang, doppelt, kein Objekt) fallen weg, ein
    ungueltiger Name wird aus der Kennung gebildet; hoechstens WACH_MAX. Kein gueltiges Modell -> None."""
    if not isinstance(liste, list):
        return None
    modelle, ids = [], set()
    for x in liste[:WACH_MAX * 5]:
        if len(modelle) >= WACH_MAX:
            break
        kid = x.get("id") if isinstance(x, dict) else None
        if not isinstance(kid, str) or len(kid) > WACH_ID_MAX or not _WACH_ID.fullmatch(kid) or kid in ids:
            continue
        name = x.get("name")
        name = " ".join(name.split()) if isinstance(name, str) and len(name) <= WACH_NAME_MAX * 2 else ""
        if len(name) > WACH_NAME_MAX or not _WACH_NAME.fullmatch(name):
            name = " ".join(w.capitalize() for w in kid.split("_"))
        ids.add(kid)
        modelle.append({"id": kid, "name": name})
    if not modelle:
        return None
    return {"modelle": modelle, "aktiv": aktiv if isinstance(aktiv, str) and aktiv in ids else ""}


def wach_speichern(dev, b):
    """hallo-Body -> einstellungen["wach"] (nur wenn das Display gueltige Modelle meldet und sich etwas geaendert hat;
    fehlen die Felder (aelteres Display) oder sind sie unbrauchbar: nichts aendern, nichts loeschen). jsonb || - andere
    Schluessel (Freigaben, Aktivierungswort des Besitzers ...) bleiben."""
    w = wach_modelle(b.get("wachwoerter"), b.get("wachwort")) if isinstance(b, dict) else None
    e = dev.get("einstellungen") if isinstance(dev.get("einstellungen"), dict) else {}
    if w is None or w == e.get("wach"):
        return
    with _db() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb WHERE id=?",
                  (json.dumps({"wach": w}), dev["id"]))
    e["wach"] = w


def _bearer(conn):
    hdr = (conn.headers.get("authorization") or "").strip()
    return hdr[7:].strip() if hdr[:7].lower() == "bearer " else ""


async def _geraet(conn):
    dev, code, lang = await run_in_threadpool(aufloesen, _bearer(conn))
    if lang:
        # Hier im Ablauf der Anfrage (nicht im Threadpool): gilt fuer die Meldung unten und fuer den ganzen Endpunkt -
        # auch fuer synchrone Endpunkte, ihr Thread bekommt eine Kopie dieses Kontexts (LangMiddleware setzt danach zurueck)
        i18n.set_lang(lang)
    if code is not None:
        raise Abgelehnt(401 if code in (CODE_ENTKOPPELT, CODE_ANMELDUNG_FEHLT) else 403, code, _meldung(code))
    mark_authed(conn)
    return dev


async def raum_device(conn: HTTPConnection):
    """Abhaengigkeit fuer Routen unter /api/raum/v1/: Authorization: Bearer sgr_... -> Geraet (dict) oder Abgelehnt.
    Async (die Datenbank im Threadpool), damit die Sprache des Besitzerkontos fuer Meldungen und Endpunkt gilt.
    Schreibt last_seen (gedrosselt, SEEN_GAP)."""
    dev = await _geraet(conn)
    await run_in_threadpool(gesehen, dev)
    return dev


async def raum_device_still(conn: HTTPConnection):
    """Wie raum_device, schreibt aber last_seen nicht - fuer Endpunkte, die das selbst tun (hallo: mit app_version, ein
    Schreiben je Anfrage)."""
    return await _geraet(conn)


# --- Sperren, Entsperren, Entkoppeln -------------------------------------------------------------------------------
_hooks = []


def on_forget(fn):
    """fn(uid, device_id, grund) nach Sperren ("gesperrt"), Entkoppeln ("entkoppelt"), Konto loeschen ("konto"), dem
    Widerruf aller Zugaenge ("abgemeldet") und dem Speichern der Freigaben ("freigaben") - device_id None = alle Displays
    des Kontos. Z. B. offene Verbindungen des
    Displays schliessen. Admin-Schalter aus/Gruppe entzogen ruft keinen Hook (berechnet bei jeder Anfrage)."""
    if fn not in _hooks:
        _hooks.append(fn)


def _fire(uid, did, grund):
    for fn in list(_hooks):
        try:
            fn(uid, did, grund)
        except Exception as ex:  # noqa: BLE001 - ein Hook darf die anderen nicht aufhalten
            print(f"raum: Hook {getattr(fn, '__name__', '?')}: {type(ex).__name__}", flush=True)


def sperren(uid, did, an=True):
    """Display von uid sperren (Grund "besitzer") bzw. entsperren (jeder Grund) -> True, wenn es das Display gibt."""
    with _db() as c, c:
        # Literal statt Platzhalter: db.py reicht bool als Ganzzahl weiter (SMALLINT-Spalten), gesperrt ist BOOLEAN
        n = c.execute(f"UPDATE raum_device SET gesperrt={'TRUE' if an else 'FALSE'}, sperrgrund=? WHERE id=? AND uid=?",
                      (GRUND_BESITZER if an else "", did, uid)).rowcount
    if n and an:
        _fire(uid, did, "gesperrt")
    return bool(n)


def alle_sperren(c, uid):
    """In der Transaktion c (userdata.revoke_user_logins - alle Zugaenge des Kontos widerrufen): alle offenen Displays von
    uid sperren, Grund "abgemeldet". Nicht loeschen: Entsperren geht per Tipp in den Einstellungen, ohne neue Kopplung.
    Schon gesperrte behalten ihren Grund. -> Anzahl; danach (nach dem Commit) abgemeldet(uid) fuer die Hooks."""
    return c.execute("UPDATE raum_device SET gesperrt=TRUE, sperrgrund=? WHERE uid=? AND NOT gesperrt",
                     (GRUND_ABGEMELDET, uid)).rowcount


def abgemeldet(uid):
    """Hooks nach alle_sperren (uid, None, "abgemeldet")."""
    _fire(uid, None, GRUND_ABGEMELDET)


def entkoppeln(uid, did):
    """Display von uid loeschen (Token ungueltig) -> True, wenn es das Display gab."""
    with _db() as c, c:
        n = c.execute("DELETE FROM raum_device WHERE id=? AND uid=?", (did, uid)).rowcount
    if n:
        _fire(uid, did, "entkoppelt")
    return bool(n)


def freigaben_geaendert(uid, did):
    """Der Besitzer hat die Freigaben eines Displays gespeichert (2958, N5): Hooks mit Grund "freigaben" - raum_ki verwirft
    den laufenden Sprach-Verlauf dieses Displays (er kennt Inhalte der alten Freigaben)."""
    _fire(uid, did, "freigaben")


def konto_vorher(uid):
    """VOR dem Loeschen eines Kontos (saga.userdata, noch mit HA-Anbindung): Hooks mit Grund "konto_vorher" - gedaempfte Player muessen
    zurueck, solange Saga Home Assistant noch erreichen kann (raum_medien wartet kurz darauf)."""
    _fire(uid, None, "konto_vorher")


def konto_weg(uid):
    """Nach dem Loeschen eines Kontos (saga.userdata; die Zeilen loescht USER_TABLES): Hooks fuer alle seine Displays."""
    _fire(uid, None, "konto")


def liste(uid):
    with _db() as c:
        rows = c.execute(f"SELECT {_COLS} FROM raum_device WHERE uid=? ORDER BY id", (uid,)).fetchall()
    return [_row(r) for r in rows]


def umbenennen(uid, did, b):
    """PATCH {name?, raum?} (leerer Name = der Raum, 3056) -> (geraet, None) | (None, fehler-antwort). 3077: alter Stand
    unter FOR UPDATE in derselben Transaktion wie das Schreiben - zwei gleichzeitige PATCHes (z. B. einer nur mit dem
    Raum, einer mit eigenem Namen) laufen nacheinander, keiner schreibt aus einem veralteten Stand ueber den anderen."""
    with _db() as c, c:
        cur = c.execute("SELECT name, raum FROM raum_device WHERE id=? AND uid=? FOR UPDATE", (did, uid)).fetchone()
        if not cur:
            return None, _bad("not found", 404)
        raum_neu = _line(b.get("raum"), RAUM_MAX) if "raum" in b else cur[1]
        if "name" in b:
            name = _line(b.get("name"), NAME_MAX) or raum_neu       # 3056: leer = der Raum
            if not name:
                return None, _bad(t("ungültige Anfrage"))
        elif "raum" in b and _gleich(cur[0], cur[1]):
            name = raum_neu or cur[0]                               # 3056: der Name folgte dem Raum, dann weiter
        else:
            name = None
        sets, args = [], []
        if name is not None:
            sets.append("name=?")
            args.append(name)
        if "raum" in b:
            sets.append("raum=?")
            args.append(raum_neu)
        if sets:
            c.execute(f"UPDATE raum_device SET {', '.join(sets)} WHERE id=? AND uid=?", (*args, did, uid))
        r = c.execute(f"SELECT {_COLS} FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    return (_row(r), None) if r else (None, _bad("not found", 404))


# --- Wer darf koppeln? (Admin-Einstellung "raum") ------------------------------------------------------------------
def cfg():
    return auth.settings().get("raum") or {}


def darf_koppeln(uid, fresh=False):
    """Raumdisplays eingeschaltet und uid in einer der Gruppen (leer = alle Konten)? Gilt fuers Koppeln und fuer jede
    Anfrage eines gekoppelten Displays (nein -> 403 raum_nicht_erlaubt, gesperrt bleibt unveraendert). fresh=True (Einloesen
    einer Kopplung): Konto und LDAP-Gruppen frisch lesen (user_info fresh)."""
    c = cfg()
    if c.get("enabled") is not True:
        return False
    info = user_info(uid, fresh=fresh)
    if info is None:
        return False
    want = {str(g).lower() for g in c.get("groups") or [] if g}
    return not want or bool({str(g).lower() for g in info.get("groups") or ()} & want)


# --- Einstellungen des Besitzers (Sitzung + X-Saga) ----------------------------------------------------------------
def _view(d):
    """Fuer den Besitzer: alles ausser uid (und nie token_hash, den liest liste() gar nicht). sperrgrund: "" (nicht
    gesperrt), "besitzer" oder "abgemeldet"; ob der Admin Raumdisplays gerade erlaubt, steht fuers Konto in darf_koppeln."""
    return {k: v for k, v in d.items() if k != "uid"}


@router.get("/api/settings/raum")
def api_list(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    from saga import raum_anruf             # spaet: raum_anruf importiert raum
    st = raum_anruf.status_je_display(uid)
    ds = [dict(_view(d), anruf=st[d["id"]]) if d["id"] in st else _view(d) for d in liste(uid)]   # 3490: nur mit Anruf-Schluesseln
    return JSONResponse({"displays": ds, "darf_koppeln": darf_koppeln(uid)},
                        headers={"Cache-Control": "no-store"})


@router.post("/api/settings/raum/{did}/sperren")
def api_lock(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return JSONResponse({"ok": True}) if sperren(uid, did, True) else _bad("not found", 404)


@router.post("/api/settings/raum/{did}/entsperren")
def api_unlock(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return JSONResponse({"ok": True}) if sperren(uid, did, False) else _bad("not found", 404)


@router.delete("/api/settings/raum/{did}")
def api_unpair(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return JSONResponse({"ok": True}) if entkoppeln(uid, did) else _bad("not found", 404)


@router.patch("/api/settings/raum/{did}")
async def api_patch(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if b is None:
        return _bad(t("ungültige Anfrage"))
    dev, err = await run_in_threadpool(umbenennen, uid, did, b)
    return err if err is not None else JSONResponse(_view(dev))


# --- Endpunkte fuer das Display (nur sgr_) -------------------------------------------------------------------------
@router.post("/api/raum/v1/hallo")
async def api_hallo(request: Request, dev: dict = Depends(raum_device_still)):
    """Lebenszeichen {app_version, wachwoerter?, wachwort?} -> {name, raum, besitzer_name, uid}; schreibt last_seen/app_version
    (einmal, ungedrosselt). 3188: wachwoerter [{id, name}] = Wake-Word-Modelle des Displays, wachwort = Kennung des aktiven
    -> einstellungen["wach"] (wach_speichern; Unsinn wird still uebergangen, hallo antwortet trotzdem 200).
    3490: uid = Konto-Kennung des Besitzers; das Display braucht sie fuer Tag und Zertifikat der Anruf-Identitaet (nie anzeigen).
    Aeltere Displays lesen nur name/raum/besitzer_name und ignorieren das Feld."""
    b = await _body(request) or {}
    ver = b.get("app_version") if isinstance(b.get("app_version"), str) else None
    await run_in_threadpool(gesehen, dev, ver, True)
    await run_in_threadpool(wach_speichern, dev, b)
    info = await run_in_threadpool(user_info, dev["uid"]) or {}
    return JSONResponse({"name": anzeigename(dev["name"], dev["raum"]), "raum": dev["raum"], "besitzer_name": info.get("name") or dev["uid"],
                         "uid": dev["uid"]}, headers={"Cache-Control": "no-store"})


@router.post("/api/raum/v1/entkoppeln")
async def api_selbst_entkoppeln(request: Request):
    """"Das bin ich nicht - trennen" (Bugs-DB 2957): das Display entkoppelt sich selbst - loescht seinen Eintrag ueber
    entkoppeln() (Hooks "entkoppelt" laufen). Wer das Token hat, darf es immer aufgeben: auch gesperrt, nicht erlaubt oder
    mit gesperrtem Besitzerkonto (dafuer nicht ueber raum_device). -> 200 {ok}; Token unbekannt (schon entkoppelt) -> 401
    raum_entkoppelt, ohne Token -> 401 raum_anmeldung_fehlt (beides: das Display ist nicht mehr gekoppelt)."""
    raw = _bearer(request)
    dev = await run_in_threadpool(_zeile, raw)
    if dev is None or not await run_in_threadpool(entkoppeln, dev["uid"], dev["id"]):
        code = CODE_ENTKOPPELT if raw.startswith(PREFIX) else CODE_ANMELDUNG_FEHLT
        raise Abgelehnt(401, code, _meldung(code))
    mark_authed(request)
    print(f"raum: Display {dev['id']} hat sich selbst entkoppelt", flush=True)
    return JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
