"""Strenge 2FA-Sperre als Erlaubnisliste (Bugs-DB 2777, Entscheidung 30.11.).

Verlangt die Richtlinie (Admin-Bereich > Allgemein > "2FA verlangen") fuer ein Konto einen zweiten Faktor und hat das
Konto noch keinen, erreicht jede Anfrage dieses Kontos nur noch die Erlaubnisliste ALLOW: die Einrichtung selbst
(/security und ihre APIs), Abmelden, Anmelden (Konto wechseln) und das Noetigste fuer diese Seiten. Alles andere lehnt
EINE Stelle ab - die Abhaengigkeit gate(), die app.py fuer jede Route setzt (FastAPI(dependencies=...)):
  - Navigation im Browser (HTML): 303 auf /security; das Ziel bleibt als sicheres mfa_next erhalten (web_auth._next,
    Bugs-DB 2343), "Weiter" fuehrt nach der Einrichtung dorthin.
  - API, Apps, MCP, OAuth-Zugriffstoken: 403 {"error", "code": "mfa_setup_required", "mfa_setup": true, "url"}.
  - WebSocket-Routen: Schliessen vor dem Aufbau (HTTP 403) mit Code WS_CLOSE.

Geprueft wird die Route, die der Router gewaehlt hat (scope["route"]: Pfad-Schablone, Methode und Modul des Endpunkts),
nie ein Praefix der rohen Adresse - //, %2e, Schraegstriche am Ende, HEAD/OPTIONS fuehren hoechstens zu einer anderen
(gesperrten) oder keiner Route. Neue Endpunkte sind automatisch gesperrt (tests/zweifaktor_sperre.py geht alle Routen
durch).

Wer ist die Anfrage? Jede Kennung, die eine Person mitbringt, zaehlt - ist eine davon gesperrt, gilt die Sperre:
Sitzungs-Cookie (Web, Apps nach /app/resume), Authorization: Bearer hkd_ (Geraet), hk_ (App-Schluessel), sga_ (API,
auch X-API-Key/X-Saga-Token), sgo_ (OAuth-Zugriffstoken fuer MCP), sgr_ (Raumdisplay, Bugs-DB 2956 - erreicht ohnehin nur
/api/raum/v1/, saga.raum; einzige Ausnahme in ALLOW: POST /api/raum/v1/entkoppeln mit sgr_-Token, 2991 - das Selbst-Trennen
verringert nur den Zugriff) und X-Saga-Media-Token. Server-zu-Server
(Foederation mit Signatur, /internal/ mit internem Schluessel, Knoten) bringt keine dieser Kennungen mit und bleibt offen.

Ausserhalb des Routings (eigene ASGI-Wege) rufen dieselbe Pruefung pending(): WebSocket /api/collab (saga.collab) und
/api/push/stream (saga.push_stream). Die frueheren Einzelpruefungen (Bugs-DB 2710: /oauth/authorize, /app/handoff,
/app/device, /api/settings/tokens, Code-Tausch) bleiben als zweite Linie. Der Admin-Bereich (eigener Port, admin.py)
nutzt pending() fuer bestehende Admin-Sitzungen.

Server-Schalter (Entscheidung 30.11. abends): Die Sperre wirkt nur, wenn die Einstellung "mfa_strict" an ist (Standard
AUS; Admin-Bereich > Allgemein > Zweiter Faktor bzw. "python run.py einstellen mfa_strict=1"). Aus = alles wie vor 2777:
pending() ist immer False, gate() laesst alles durch, die Einzelpruefungen aus 2710 antworten wie bisher (ohne code).
Erst einschalten, wenn die Apps mfa_setup_required/4430 kennen (Bugs-DB 2786).

Hintergrund (Bugs-DB 2787, gleicher Schalter): solange pending(uid) gilt, halten saga.webhooks (Zustellung zurueckgestellt,
nicht verworfen), saga.push (keine Mitteilungen, auch nicht an alte Abos) und saga.jobs (Auftraege der Kollegin ruhen)
an; nach der Einrichtung laufen sie von selbst wieder an. Schon offene Verbindungen schliesst sweep() (Live-Kanal mit
bye {reason: "mfa", code}, /api/push/stream mit 4430; /api/collab prueft selbst nach), laufende Anrufe beendet
saga.calls.tick - gleich, ob der Schalter, die Richtlinie oder ein zurueckgesetzter Faktor den Ausschlag gab.

Kosten: Schalter aus oder Richtlinie "niemand" (Standard) = ein Blick in den Einstellungs-Zwischenspeicher je Anfrage,
keine Datenbank. Sonst Erlaubnisliste zuerst, dann die Kennungen (im Thread); "hat einen Faktor" merkt sich OK_TTL Sekunden."""
import asyncio
import json
import time
from urllib.parse import parse_qsl

from fastapi.requests import HTTPConnection
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.datastructures import Headers

import auth
from db import connect as _db
from saga import mfa
from saga.core import BASE_URL, _navigation, _tok_hash, t, user_info

CODE = "mfa_setup_required"
SETUP = "/security"
WS_CLOSE = 4430                      # WebSocket: Einrichtung verlangt (nicht neu verbinden, bis die Person handelt)
OK_TTL = 10.0                        # "Konto hat einen Faktor" so lange merken (Zuruecksetzen durch den Admin wirkt danach)
SWEEP = 15.0                         # offene Verbindungen gesperrter Konten so oft suchen (sweep)
FEATURE = "mfagate1"                 # in /api/version nur bei eingeschaltetem Schalter (app.py)


def _oauth_start(scope):
    """GET /oauth/authorize mit den Parametern des Clients legt nur die offene Anfrage an und leitet auf ?r=<id> weiter
    (gibt nichts heraus). Die Zustimmung (?r=) bleibt gesperrt - deren Ziel ist ein sicheres mfa_next (Bugs-DB 2264)."""
    q = (scope.get("query_string") or b"").decode("latin-1")
    # wie Starlette (QueryParams) zerlegen - sonst kaeme ?%72=<id> (= r) als "erster Schritt" an der Sperre vorbei
    return not any(k == "r" for k, _ in parse_qsl(q, keep_blank_values=True))


def _raum_trennen(scope):
    """Selbst-Trennen eines Raumdisplays (2991): nur mit einem sgr_-Token im Authorization-Kopf. Der Endpunkt loescht nur das
    Display dieses Tokens (verringert Zugriff), liest nichts und nimmt keine Sitzung an."""
    hdr = (Headers(scope=scope).get("authorization") or "").strip() if scope.get("headers") else ""
    return hdr[:7].lower() == "bearer " and hdr[7:].strip().startswith("sgr_")


# Erlaubnisliste: (Methode, Pfad-Schablone der Route) -> (Modul des Endpunkts, Zusatzbedingung oder None).
# HEAD zaehlt wie GET (derselbe Endpunkt). Neue Eintraege nur fuer die Einrichtung, Anmelden/Abmelden und Oeffentliches.
ALLOW = {
    # Einrichtung (static/security.js, Einstellungen der Apps lesen den Stand)
    ("GET", "/security"): ("saga.mfa", None),
    ("GET", "/api/account/security"): ("saga.mfa", None),
    ("POST", "/api/account/security/options"): ("saga.mfa", None),
    ("POST", "/api/account/security/confirm"): ("saga.mfa", None),
    ("POST", "/api/account/passkeys/options"): ("saga.mfa", None),
    ("POST", "/api/account/passkeys"): ("saga.mfa", None),
    ("PATCH", "/api/account/passkeys/{pid}"): ("saga.mfa", None),
    ("DELETE", "/api/account/passkeys/{pid}"): ("saga.mfa", None),
    ("POST", "/api/account/totp/setup"): ("saga.mfa", None),
    ("POST", "/api/account/totp/confirm"): ("saga.mfa", None),
    ("DELETE", "/api/account/totp"): ("saga.mfa", None),
    ("POST", "/api/account/recovery"): ("saga.mfa", None),
    # Abmelden (Web, Apps)
    ("GET", "/logout"): ("saga.web_auth", None),
    ("POST", "/logout"): ("saga.web_auth", None),
    ("POST", "/app/forget"): ("saga.app_login", None),
    # Anmelden bzw. Konto wechseln (eine neue Anmeldung ersetzt die Sitzung; die Pflicht gilt danach wieder)
    ("GET", "/login"): ("saga.web_auth", None),
    ("POST", "/login"): ("saga.web_auth", None),
    ("GET", "/login/2fa"): ("saga.web_auth", None),
    ("POST", "/login/2fa"): ("saga.web_auth", None),
    ("POST", "/login/passkey/options"): ("saga.web_auth", None),
    ("POST", "/login/passkey"): ("saga.web_auth", None),
    ("GET", "/login/sso"): ("saga.web_auth", None),
    ("GET", "/auth/callback"): ("saga.web_auth", None),
    ("GET", "/app/login"): ("saga.app_login", None),
    ("GET", "/oauth/authorize"): ("saga.oauth", _oauth_start),
    # Noetigstes fuer diese Seiten (statische Dateien unter /static sind ein Mount ohne Abhaengigkeit)
    ("GET", "/healthz"): ("app", None),
    ("GET", "/api/version"): ("app", None),
    ("GET", "/i18n/{lang}.js"): ("app", None),
    ("GET", "/manifest.webmanifest"): ("app", None),
    ("GET", "/lang"): ("saga.web_auth", None),
    ("POST", "/api/client/log"): ("saga.clientlog", None),       # Fehlerberichte der Einrichtungsseite
    # Raumdisplay trennt sich selbst (2991): Zugriff nur verringern, auch wenn dem Besitzer der zweite Faktor fehlt
    ("POST", "/api/raum/v1/entkoppeln"): ("saga.raum", _raum_trennen),
}


class SetupRequired(Exception):
    """Anfrage eines Kontos mit offener Pflicht-Einrichtung ausserhalb der Erlaubnisliste (-> handler)."""

    def __init__(self, uid):
        super().__init__(uid)
        self.uid = uid


# --- Schalter ------------------------------------------------------------------------------------------------------
def strict():
    """Server-Schalter "strenge Sperre" (Einstellung mfa_strict, Standard aus)."""
    return auth.settings().get("mfa_strict") is True


def active():
    """Sperre wirksam: Schalter an und die Richtlinie verlangt einen Faktor (admins/all)."""
    return strict() and mfa.policy().get("require") != "none"


def features():
    """Feature-Eintrag fuer /api/version: nur, solange der Schalter an ist (Apps erwarten dann code/4430)."""
    return [FEATURE] if strict() else []


def _active_now():
    """active() ohne Datenbank, wenn die Einstellungen gerade zwischengespeichert sind (sonst None)."""
    c = auth._settings_cache
    if c.get("v") is not None and time.time() - c.get("t", 0) < 5:
        return active()
    return None


# --- Wer ist gesperrt? ---------------------------------------------------------------------------------------------
_ok = {}                             # uid -> Zeitpunkt, zu dem das Konto einen Faktor hatte


def pending(uid, c=None):
    """Schalter an und die Richtlinie verlangt fuer uid einen zweiten Faktor, den das Konto noch nicht hat? (wie
    mfa.setup_needed, mit kurzem Gedaechtnis fuer "hat einen Faktor"; "keinen" wird nie gemerkt - nach der Einrichtung
    gilt sie sofort). Schalter aus: immer False."""
    if not uid or not strict():
        return False
    info = user_info(uid, c=c)
    if not info or not mfa.required(info):
        return False
    now = time.time()
    if now - _ok.get(uid, 0) < OK_TTL:
        return False
    if mfa.has_mfa(uid, c=c):
        if len(_ok) > 5000:
            _ok.clear()
        _ok[uid] = now
        return False
    return True


def _session_uid(scope):
    """Angemeldetes Konto der Sitzung (wie core._session_user, ohne die Sitzung anzufassen) oder None."""
    ses = scope.get("session") or {}
    uid = ses.get("uid")
    if not isinstance(uid, str) or not uid:
        return None
    info = user_info(uid)
    try:
        pwc = float(ses.get("pwc") or 0)
    except (TypeError, ValueError):
        return None
    return uid if info is not None and info["epoch"] <= pwc else None


def _token_uid(raw):
    """Klartext eines Schluessels -> Konto (nur nachsehen: kein "zuletzt benutzt", keine Ratenbegrenzung)."""
    if not raw or len(raw) > 200:
        return None
    if raw.startswith("hkd_"):
        q = "SELECT uid FROM device_login WHERE hash=?"
    elif raw.startswith("hk_"):
        q = "SELECT uid FROM app_token WHERE hash=?"
    elif raw.startswith(("sga_", "sgo_")):
        q = "SELECT uid FROM api_token WHERE hash=? AND revoked IS NULL"
    elif raw.startswith("sgr_"):                 # 2956: Raumdisplay = Zugang seines Besitzers (auch gesperrt)
        q = "SELECT uid FROM raum_device WHERE token_hash=?"
    else:
        return None
    with _db() as c:
        r = c.execute(q, (_tok_hash(raw),)).fetchone()
    return r[0] if r else None


def _media_uid(tok):
    """X-Saga-Media-Token (saga.chat_files, 15 Minuten) -> Konto, das ihn erzeugt hat, oder None."""
    if not tok or len(tok) > 600:
        return None
    from saga import chat_files                 # hier: chat_files zieht den Chat nach sich
    try:
        payload = chat_files._token_payload(tok)
        uid = json.loads(payload)[1] if payload is not None else None
    except (ValueError, TypeError, IndexError):
        return None
    return uid if isinstance(uid, str) else None


def identities(scope):
    """Alle Konten, als die diese Anfrage auftritt (Sitzung, Bearer-Schluessel, Ausweich-Koepfe, Medien-Token)."""
    out = []
    uid = _session_uid(scope)
    if uid:
        out.append(uid)
    h = Headers(scope=scope)
    hdr = (h.get("authorization") or "").strip()
    raws = [hdr[7:].strip()] if hdr[:7].lower() == "bearer " else []
    raws += [(h.get("x-api-key") or "").strip(), (h.get("x-saga-token") or "").strip()]
    for raw in raws:
        u = _token_uid(raw)
        if u and u not in out:
            out.append(u)
    u = _media_uid((h.get("x-saga-media-token") or "").strip())
    if u and u not in out:
        out.append(u)
    return out


def blocked_uid(scope):
    """Erstes Konto dieser Anfrage mit offener Pflicht-Einrichtung oder None."""
    for uid in identities(scope):
        if pending(uid):
            return uid
    return None


# --- Erlaubnisliste ------------------------------------------------------------------------------------------------
def allowed(scope):
    """Gehoert die Route, die der Router fuer diese Anfrage gewaehlt hat, zur Erlaubnisliste?"""
    route = scope.get("route")
    if route is None:
        return False
    meth = "WS" if scope.get("type") == "websocket" else scope.get("method", "")
    meth = "GET" if meth == "HEAD" else meth
    ent = ALLOW.get((meth, getattr(route, "path_format", None) or getattr(route, "path", "")))
    if ent is None or getattr(getattr(route, "endpoint", None), "__module__", "") != ent[0]:
        return False
    return ent[1] is None or bool(ent[1](scope))


async def gate(conn: HTTPConnection):
    """Abhaengigkeit jeder Route (app.py): Konto mit offener Pflicht-Einrichtung -> SetupRequired (ausser Erlaubnisliste).
    Schalter aus oder Richtlinie "niemand": sofort durch. Die Erlaubnisliste zuerst (ohne Datenbank): /healthz, Anmelden
    und Einrichtung haengen so nie am Lesen der Einstellungen (Datenbank weg -> /healthz wie vor 2777, Docker-HEALTHCHECK)."""
    scope = conn.scope
    if allowed(scope):
        return
    on = _active_now()
    if on is None:
        on = await asyncio.to_thread(active)
    if not on:
        return
    uid = await asyncio.to_thread(blocked_uid, scope)
    if uid:
        raise SetupRequired(uid)


# --- Antworten -----------------------------------------------------------------------------------------------------
def block_json():
    """403 fuer API, Apps, MCP und OAuth (auch die Einzelpruefungen in saga.app_login nutzen diese Antwort)."""
    return JSONResponse({"error": t("Dein Admin verlangt einen zweiten Faktor – bitte richte zuerst im Browser unter „Anmeldung & Sicherheit“ einen Passkey oder eine Authenticator-App ein."),
                         "code": CODE, "mfa_setup": True, "url": BASE_URL + SETUP},
                        status_code=403, headers={"Cache-Control": "no-store"})


_NO_PAGE = ("/api/", "/mcp", "/fed/", "/internal/", "/.well-known/", "/i18n/", "/static/", "/_test/")


def _page_wanted(request):
    """Browser-Navigation (Seite bzw. klassisches Formular), keine API/App: dann Weiterleitung statt JSON."""
    h = request.headers
    if h.get("x-saga") or h.get("x-hlidskjalf") or h.get("authorization") or h.get("x-api-key") or h.get("x-saga-token"):
        return False
    if request.url.path.startswith(_NO_PAGE) or not _navigation(request):
        return False
    if request.method in ("GET", "HEAD"):
        return True
    ct = (h.get("content-type") or "").split(";")[0].strip().lower()
    return request.method == "POST" and ct in ("application/x-www-form-urlencoded", "multipart/form-data")


def _target(request):
    """Ziel fuer "Weiter" nach der Einrichtung: dieselbe Pruefung wie beim Anmelden (kein offener Redirect), notfalls
    nur der Pfad (z. B. /app/handoff ohne den Einmal-Code)."""
    from saga.web_auth import _next             # hier: web_auth zieht viel nach sich
    path = request.url.path
    q = request.url.query
    nxt = _next(path + ("?" + q if q else "")) if len(q) < 1000 else "/"
    return _next(path) if nxt == "/" else nxt


async def handler(conn, exc):
    """Ausnahme-Behandlung fuer SetupRequired (app.py): WebSocket schliessen, Browser umleiten, sonst 403 JSON."""
    if conn.scope.get("type") == "websocket":
        await conn.close(code=WS_CLOSE)
        return None
    ses = conn.scope.get("session")
    if _page_wanted(conn):
        if isinstance(ses, dict):
            ses["mfa_setup"] = 1
            if conn.method == "GET":
                ses["mfa_next"] = _target(conn)
        return RedirectResponse(SETUP, status_code=303, headers={"Cache-Control": "no-store"})
    return block_json()


# --- Schon offene Verbindungen (Schalter an, Richtlinie verschaerft, Faktor zurueckgesetzt) -------------------------
def _open_uids():
    """Konten mit offener Verbindung in diesem Prozess (Live-Kanal, /api/push/stream). In der Event-Schleife."""
    from saga import live, push_stream       # hier: beide importieren dieses Modul
    return set(live.open_uids()) | set(push_stream.open_uids())


async def sweep():
    """Offene Verbindungen gesperrter Konten schliessen -> Anzahl Konten. Live-Kanal: bye {reason: "mfa", code};
    /api/push/stream: 4430 (ueber push_stream._forget -> _still_ok). /api/collab prueft bei jeder Nachpruefung selbst
    (pending in check), laufende Anrufe beendet saga.calls.tick."""
    if not await asyncio.to_thread(active):
        return 0
    uids = _open_uids()
    if not uids:
        return 0
    bad = await asyncio.to_thread(lambda: [u for u in uids if pending(u)])
    if bad:
        from saga import live, push_stream
        for u in bad:
            live.close_user(u, "mfa")
            push_stream._forget(u)
        print(f"mfa-gate: offene Verbindungen von {len(bad)} Konto/Konten ohne verlangten zweiten Faktor geschlossen", flush=True)
    return len(bad)


_S = {"task": None}


async def _loop():
    while True:
        await asyncio.sleep(SWEEP)
        try:
            await sweep()
        except Exception as ex:  # noqa: BLE001 - Datenbank kurz weg: naechster Durchlauf
            print(f"mfa-gate: {type(ex).__name__}: {ex}", flush=True)


def start():
    if _S["task"] is None:
        _S["task"] = asyncio.create_task(_loop())


def stop():
    if _S["task"] is not None:
        _S["task"].cancel()
        _S["task"] = None
