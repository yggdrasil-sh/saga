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
-> Geraet. Unbekannt/entkoppelt oder Besitzerkonto gesperrt/geloescht -> 401 raum_ungueltig, gesperrt -> 403
raum_gesperrt. Die strenge 2FA-Sperre (saga.mfa_gate) zaehlt sgr_ als Zugang des Besitzers.

Sperren/Entsperren/Entkoppeln: Einstellungen des Besitzers (/api/settings/raum..., Sitzung + X-Saga). Danach laufen die
mit on_forget() angemeldeten Hooks (spaeter: offene Verbindungen des Displays schliessen). Eigene Hooks statt
core.on_forget_device: dort ist did die ID einer Geraete-Anmeldung (device_login) - eine Raumdisplay-ID wuerde dort als
fremdes Geraet gelesen (push_stream schloesse z. B. die Verbindung des Geraets mit derselben Nummer).

Admin-Bereich: Einstellung "raum" (auth.DEFAULTS, Admin > KI-Assistent > Raumdisplay-KI): enabled/groups = wer koppeln
darf (darf_koppeln), model/api_key/quota_* fuer den Sprach-Endpunkt (spaetere Tickets)."""
import re
import secrets
import time
from urllib.parse import unquote_plus

from fastapi import APIRouter, Depends, Request
from fastapi.requests import HTTPConnection
from fastapi.responses import JSONResponse

import auth
from db import clean_line, connect as _db
from saga.core import _api_guard, _bad, _body, _tok_hash, mark_authed, t, user_info

router = APIRouter()

PREFIX = "sgr_"
SCOPE = "/api/raum/v1/"              # einziger Bereich fuer sgr_ (Pfad-Praefix der Adresse und der Routen-Schablone)
MODULE = "saga.raum"                 # Endpunkte fuer sgr_ nur aus saga.raum bzw. saga.raum_* (kuenftige Raum-Module)
CODE_SCOPE = "raum_scope"            # sgr_ ausserhalb SCOPE (403)
CODE_GESPERRT = "raum_gesperrt"      # Display gesperrt (403, Kopplung bleibt)
CODE_UNGUELTIG = "raum_ungueltig"    # unbekannt, entkoppelt, Besitzerkonto gesperrt/geloescht (401)
WS_CLOSE = 4403                      # WebSocket mit sgr_ ausserhalb SCOPE: vor dem Aufbau schliessen (HTTP 403)
TOKEN_MAX = 100                      # "sgr_" + 43 Zeichen; laengere Werte sind nie ein Token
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
_COLS = "id, uid, name, raum, pubkey, prefix, created, last_seen, app_version, gesperrt, einstellungen"


def _row(r):
    return {"id": r[0], "uid": r[1], "name": r[2], "raum": r[3], "pubkey": r[4], "prefix": r[5], "created": r[6],
            "last_seen": r[7], "app_version": r[8], "gesperrt": bool(r[9]),
            "einstellungen": r[10] if isinstance(r[10], dict) else {}}


def _line(v, n):
    return re.sub(r"\s+", " ", clean_line(v if isinstance(v, str) else "")).strip()[:n]


def anlegen(uid, name, raum="", pubkey="", app_version=""):
    """Neues Display fuer uid -> (id, token im Klartext - nur dieses eine Mal). Fuer die Kopplung (Bugs-DB 2957) und Tests."""
    name = _line(name, NAME_MAX) or "Raumdisplay"
    tok = PREFIX + secrets.token_urlsafe(32)
    with _db() as c, c:
        did = c.execute("INSERT INTO raum_device (uid, name, raum, pubkey, token_hash, prefix, created, app_version) "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        (uid, name, _line(raum, RAUM_MAX), str(pubkey or "")[:200], _tok_hash(tok), tok[:10], time.time(),
                         _line(app_version, VER_MAX))).lastrowid
    return did, tok


def nachsehen(raw):
    """Klartext -> (uid, id) ohne weitere Pruefung (fuer mfa_gate: Zugang des Besitzers) oder None."""
    if not isinstance(raw, str) or not raw.startswith(PREFIX) or len(raw) > TOKEN_MAX:
        return None
    with _db() as c:
        r = c.execute("SELECT uid, id FROM raum_device WHERE token_hash=?", (_tok_hash(raw),)).fetchone()
    return (r[0], r[1]) if r else None


def aufloesen(raw):
    """Klartext -> (geraet, None) oder (None, Abgelehnt). Besitzerkonto gesperrt/geloescht = ungueltig."""
    bad = Abgelehnt(401, CODE_UNGUELTIG, t("Dieses Raumdisplay ist nicht mehr gekoppelt."))
    if not isinstance(raw, str) or not raw.startswith(PREFIX) or len(raw) > TOKEN_MAX:
        return None, bad
    with _db() as c:
        r = c.execute(f"SELECT {_COLS} FROM raum_device WHERE token_hash=?", (_tok_hash(raw),)).fetchone()
    if not r:
        return None, bad
    dev = _row(r)
    if user_info(dev["uid"]) is None:
        return None, bad
    if dev["gesperrt"]:
        return None, Abgelehnt(403, CODE_GESPERRT, t("Dieses Raumdisplay ist gesperrt."))
    return dev, None


def gesehen(dev, app_version=None, force=False):
    """last_seen (gedrosselt, SEEN_GAP) und app_version mitfuehren."""
    now = time.time()
    ver = _line(app_version, VER_MAX) if app_version is not None else None
    changed = ver is not None and ver != dev.get("app_version")
    if not (force or changed or not dev.get("last_seen") or now - dev["last_seen"] >= SEEN_GAP):
        return
    with _db() as c, c:
        if changed:
            c.execute("UPDATE raum_device SET last_seen=?, app_version=? WHERE id=?", (now, ver, dev["id"]))
        else:
            c.execute("UPDATE raum_device SET last_seen=? WHERE id=?", (now, dev["id"]))
    dev["last_seen"] = now
    if changed:
        dev["app_version"] = ver


def _bearer(conn):
    hdr = (conn.headers.get("authorization") or "").strip()
    return hdr[7:].strip() if hdr[:7].lower() == "bearer " else ""


def raum_device(conn: HTTPConnection):
    """Abhaengigkeit fuer Routen unter /api/raum/v1/: Authorization: Bearer sgr_... -> Geraet (dict) oder Abgelehnt.
    Synchron (FastAPI fuehrt sie im Thread aus). Antworten danach in der Sprache des Besitzerkontos."""
    dev, err = aufloesen(_bearer(conn))
    if err is not None:
        raise err
    from saga.apitok import use_account_lang       # hier: apitok zieht viel nach sich
    use_account_lang(dev["uid"])
    mark_authed(conn)
    gesehen(dev)                                    # gedrosselt
    return dev


# --- Sperren, Entsperren, Entkoppeln -------------------------------------------------------------------------------
_hooks = []


def on_forget(fn):
    """fn(uid, device_id, grund) nach Sperren ("gesperrt"), Entkoppeln ("entkoppelt") und Konto loeschen ("konto",
    device_id None = alle Displays des Kontos) - z. B. offene Verbindungen des Displays schliessen."""
    if fn not in _hooks:
        _hooks.append(fn)


def _fire(uid, did, grund):
    for fn in list(_hooks):
        try:
            fn(uid, did, grund)
        except Exception as ex:  # noqa: BLE001 - ein Hook darf die anderen nicht aufhalten
            print(f"raum: Hook {getattr(fn, '__name__', '?')}: {type(ex).__name__}", flush=True)


def sperren(uid, did, an=True):
    """Display von uid sperren bzw. entsperren -> True, wenn es das Display gibt."""
    with _db() as c, c:
        # Literal statt Platzhalter: db.py reicht bool als Ganzzahl weiter (SMALLINT-Spalten), gesperrt ist BOOLEAN
        n = c.execute(f"UPDATE raum_device SET gesperrt={'TRUE' if an else 'FALSE'} WHERE id=? AND uid=?", (did, uid)).rowcount
    if n and an:
        _fire(uid, did, "gesperrt")
    return bool(n)


def entkoppeln(uid, did):
    """Display von uid loeschen (Token ungueltig) -> True, wenn es das Display gab."""
    with _db() as c, c:
        n = c.execute("DELETE FROM raum_device WHERE id=? AND uid=?", (did, uid)).rowcount
    if n:
        _fire(uid, did, "entkoppelt")
    return bool(n)


def konto_weg(uid):
    """Nach dem Loeschen eines Kontos (saga.userdata; die Zeilen loescht USER_TABLES): Hooks fuer alle seine Displays."""
    _fire(uid, None, "konto")


def liste(uid):
    with _db() as c:
        rows = c.execute(f"SELECT {_COLS} FROM raum_device WHERE uid=? ORDER BY id", (uid,)).fetchall()
    return [_row(r) for r in rows]


def umbenennen(uid, did, b):
    """PATCH {name?, raum?} -> (geraet, None) | (None, fehler-antwort)."""
    sets, args = [], []
    if "name" in b:
        name = _line(b.get("name"), NAME_MAX)
        if not name:
            return None, _bad(t("ungültige Anfrage"))
        sets.append("name=?")
        args.append(name)
    if "raum" in b:
        sets.append("raum=?")
        args.append(_line(b.get("raum"), RAUM_MAX))
    with _db() as c, c:
        if sets and not c.execute(f"UPDATE raum_device SET {', '.join(sets)} WHERE id=? AND uid=?", (*args, did, uid)).rowcount:
            return None, _bad("not found", 404)
        r = c.execute(f"SELECT {_COLS} FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    return (_row(r), None) if r else (None, _bad("not found", 404))


# --- Wer darf koppeln? (Admin-Einstellung "raum") ------------------------------------------------------------------
def cfg():
    return auth.settings().get("raum") or {}


def darf_koppeln(uid):
    """Raumdisplays eingeschaltet und uid in einer der Gruppen (leer = alle Konten)?"""
    c = cfg()
    if c.get("enabled") is not True:
        return False
    info = user_info(uid)
    if info is None:
        return False
    want = {str(g).lower() for g in c.get("groups") or [] if g}
    return not want or bool({str(g).lower() for g in info.get("groups") or ()} & want)


# --- Einstellungen des Besitzers (Sitzung + X-Saga) ----------------------------------------------------------------
def _view(d):
    """Fuer den Besitzer: alles ausser uid (und nie token_hash, den liest liste() gar nicht)."""
    return {k: v for k, v in d.items() if k != "uid"}


@router.get("/api/settings/raum")
def api_list(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return JSONResponse({"displays": [_view(d) for d in liste(uid)], "darf_koppeln": darf_koppeln(uid)},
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
    from starlette.concurrency import run_in_threadpool
    dev, err = await run_in_threadpool(umbenennen, uid, did, b)
    return err if err is not None else JSONResponse(_view(dev))


# --- Endpunkte fuer das Display (nur sgr_) -------------------------------------------------------------------------
@router.post("/api/raum/v1/hallo")
async def api_hallo(request: Request, dev: dict = Depends(raum_device)):
    """Lebenszeichen {app_version} -> {name, raum, besitzer_name}; schreibt last_seen/app_version."""
    from starlette.concurrency import run_in_threadpool
    b = await _body(request) or {}
    ver = b.get("app_version") if isinstance(b.get("app_version"), str) else None
    await run_in_threadpool(gesehen, dev, ver, True)
    info = await run_in_threadpool(user_info, dev["uid"]) or {}
    return JSONResponse({"name": dev["name"], "raum": dev["raum"], "besitzer_name": info.get("name") or dev["uid"]},
                        headers={"Cache-Control": "no-store"})
