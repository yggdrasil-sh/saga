"""Apps: Anmeldung ueber den Browser, Geraete-Anmeldung, Kopplung per QR-Code, Liste 'Apps & Geraete'."""
import hashlib
import re
import secrets
import base64
import time
from urllib.parse import urlencode
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
import auth
from db import clean_line, connect as _db
from fastapi import APIRouter
from saga.core import (APP_TOKEN_MAX, ASSET_V, BASE_URL, SEC_HEADERS, _api_guard, _bad, _body, _session_user, _set_session, _tok_db,
                       _tok_hash, forget_device, form_site_ok, t, title, tmpl, user_info)
from saga import appver, mfa, mfa_gate
from saga.web_auth import _auth_page, _ip

router = APIRouter()


def _mfa_block():
    """Neue App-Anmeldung (QR-Kopplung), solange die Richtlinie einen Faktor verlangt, den das Konto nicht hat.
    Schalter mfa_strict aus: bestehende Geraete-Anmeldungen (/app/resume) und Sitzungen bleiben davon unberuehrt (wie bisher).
    Schalter an (2777): auch /app/resume, Antwort mit code mfa_setup_required wie die zentrale Sperre saga.mfa_gate."""
    if mfa_gate.strict():
        return mfa_gate.block_json()
    return JSONResponse({"error": t("Dein Admin verlangt einen zweiten Faktor – bitte richte zuerst im Browser unter „Anmeldung & Sicherheit“ einen Passkey oder eine Authenticator-App ein."),
                         "mfa_setup": True, "url": BASE_URL + "/security"}, status_code=403, headers={"Cache-Control": "no-store"})


# =====================================================================================
# App-Anmeldung (iOS/macOS/Linux) ueber das System-Anmeldefenster.
# Ablauf wie OAuth mit PKCE: /app/login?challenge=... -> Login -> /app/handoff -> saga://auth?code=...
# -> POST /app/exchange {code, verifier}. Code: einmalig, 2 Minuten; ohne passendes Geheimnis wertlos.
# =====================================================================================

APP_CODE_TTL = 120
_CHALLENGE_RE = re.compile(r"[A-Za-z0-9_-]{43}")
# Rueckkehr-Schema der App: saga://  (aeltere Apps unter dem frueheren Namen: hlidskjalf:// - Standard ohne Angabe)
APP_SCHEMES = {"saga", "hlidskjalf"}


def _json_only(request):
    """Anmelde-Endpunkte der Apps nur mit Content-Type: application/json. Ein fremdes Web-Formular (text/plain,
    urlencoded) kann diesen Typ nicht ohne CORS-Preflight senden -> kein Login-/Logout-CSRF. Alle Apps senden JSON."""
    ct = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    return None if ct == "application/json" else _bad(t("ungültige Anfrage"), 415)


def _appcode_db(c):
    """Altlast: das Schema legt db.init_schema() an (SCHEMA); Conn.execute lehnt DDL ab (2477). Bleibt als No-op, damit die Aufrufer unveraendert bleiben."""


@router.get("/app/login")
def app_login(request: Request, challenge: str = "", scheme: str = "hlidskjalf", prompt: str = ""):
    """prompt=login (App: Konto wechseln): eine bestehende Browser-Sitzung zaehlt nicht - Anmeldemaske zeigen. Die alte
    Sitzung bleibt bis zur neuen Anmeldung bestehen (kein Abmelden per fremdem Link)."""
    if not _CHALLENGE_RE.fullmatch(challenge) or scheme not in APP_SCHEMES:
        return PlainTextResponse(t("ungültige Anfrage"), status_code=400)
    relogin = prompt == "login"
    logged_in = bool(_session_user(request)) and not relogin
    resp = RedirectResponse("/app/handoff" if logged_in else "/login?next=/app/handoff" + ("&prompt=login" if relogin else ""),
                            status_code=303)
    # eigenes Cookie: die Anmeldung (callback) leert die Sitzung, dieses bleibt erhalten
    sec = BASE_URL.startswith("https")
    resp.set_cookie("hk_app_ch", challenge, max_age=600, httponly=True, secure=sec, samesite="lax", path="/app")
    resp.set_cookie("hk_app_sc", scheme, max_age=600, httponly=True, secure=sec, samesite="lax", path="/app")
    if logged_in:
        resp.delete_cookie("hk_app_t", path="/app")
    else:
        # Beginn dieses Ablaufs ohne Sitzung: meldet man sich danach frisch an, entfaellt die Rueckfrage
        resp.set_cookie("hk_app_t", str(int(time.time())), max_age=600, httponly=True, secure=sec, samesite="lax", path="/app")
    return resp


# Rueckfrage vor der Uebergabe an die App: sonst koennte eine fremde Seite /app/login mit IHRER Challenge oeffnen
# und der angemeldete Browser gaebe den Code ungefragt an irgendeine App mit demselben URL-Schema weiter.
# Bewusst ein Link (GET) statt Formular: die CSP form-action 'self' wuerde die Weiterleitung auf saga:// blockieren.
# (Steht hier statt in templates/, solange es nur diese kleine Seite ist.)
_HANDOFF_TPL = """{% extends "_auth_base.html" %}
{% block pagetitle %}{{ head }}{% endblock %}
{% block content %}
<h2 class="auth-h">{{ head }}</h2>
<p class="auth-note">{{ note }}</p>
<a class="btn btn-primary auth-btn" href="/app/handoff?go={{ go }}">{{ button }}</a>
<a class="btn auth-btn" href="/app/handoff?cancel=1">{{ cancel }}</a>
<p class="auth-foot">{{ foot }}</p>
{% endblock %}"""

# Ohne Rueckfrage nur direkt nach einer frischen Anmeldung (Formular/SSO) IN diesem Ablauf: /app/login lief ohne
# Sitzung (Cookie hk_app_t), danach hat man sich gerade selbst angemeldet (login_at in der Sitzung, hoechstens 2 Min. alt)
HANDOFF_FRESH = 120


def _fresh_login(request):
    try:
        t0, at = int(request.cookies.get("hk_app_t") or 0), int(request.session.get("login_at") or 0)
    except (TypeError, ValueError):
        return False
    return bool(t0 and at) and t0 <= at <= time.time() + 5 and time.time() - at <= HANDOFF_FRESH


def _app_back(request, query):
    """Zurueck in die App (Schema aus dem Ablauf) und Ablauf-Cookies loeschen"""
    scheme = request.cookies.get("hk_app_sc", "hlidskjalf")
    resp = RedirectResponse((scheme if scheme in APP_SCHEMES else "hlidskjalf") + "://auth?" + query, status_code=303)
    for k in ("hk_app_ch", "hk_app_sc", "hk_app_t"):
        resp.delete_cookie(k, path="/app")
    return resp


# Direkt nach einer frischen Anmeldung kommt man ueber eine Weiterleitungskette von einem Formular (POST /login).
# Endet diese Kette auf saga://, blockiert die CSP form-action 'self' die Navigation (die App bekaeme nie den Code).
# Deshalb hier eine kleine Seite, die die Kette beendet und dann per Meta-Refresh (plus Knopf) in die App springt.
_BACK_TPL = """{% extends "_auth_base.html" %}
{% block pagetitle %}{{ head }}{% endblock %}
{% block langsw %}{% endblock %}
{% block content %}
<meta http-equiv="refresh" content="0;url={{ url }}">
<h2 class="auth-h">{{ head }}</h2>
<p class="auth-note">{{ note }}</p>
<a class="btn btn-primary auth-btn" href="{{ url }}">{{ button }}</a>
{% endblock %}"""


def _app_back_page(request, query):
    """Wie _app_back, aber als Seite statt Weiterleitung (beendet eine Formular-Weiterleitungskette)"""
    scheme = request.cookies.get("hk_app_sc", "hlidskjalf")
    url = (scheme if scheme in APP_SCHEMES else "hlidskjalf") + "://auth?" + query
    html = tmpl.from_string(_BACK_TPL).render(
        title=title(), v=ASSET_V, url=url, head=t("Zurück zur App"),
        note=t("Du bist angemeldet. Die App öffnet sich gleich – sonst tippe auf den Knopf."), button=t("App öffnen"))
    resp = HTMLResponse(html, headers=SEC_HEADERS)
    for k in ("hk_app_ch", "hk_app_sc", "hk_app_t"):
        resp.delete_cookie(k, path="/app")
    return resp


def _handoff_confirm(request, uid):
    go = request.session["handoff"] = secrets.token_urlsafe(18)
    html = tmpl.from_string(_HANDOFF_TPL).render(
        title=title(), v=ASSET_V, go=go, head=t("App anmelden"),
        note=t("Eine App möchte sich mit deinem Konto „{name}“ anmelden.", name=request.session.get("name") or uid),
        button=t("Anmelden"), cancel=t("Abbrechen"),
        foot=t("Nur bestätigen, wenn du die Anmeldung gerade selbst in der App gestartet hast."))
    return HTMLResponse(html, headers=SEC_HEADERS)


@router.get("/app/handoff")
def app_handoff(request: Request, go: str = "", cancel: str = ""):
    uid = _session_user(request)
    ch = request.cookies.get("hk_app_ch", "")
    if cancel:
        # Abbrechen: zurueck in die App (die App sieht error=cancelled statt code) - ohne laufenden Ablauf aufs Dashboard
        request.session.pop("handoff", None)
        return _app_back(request, "error=cancelled") if _CHALLENGE_RE.fullmatch(ch) else RedirectResponse("/", status_code=303)
    if not uid:
        return RedirectResponse("/login?next=/app/handoff", status_code=303)
    if not _CHALLENGE_RE.fullmatch(ch):
        return PlainTextResponse(t("Anmeldung bitte in der App neu starten."), status_code=400)
    if mfa.setup_needed(uid):
        # Richtlinie verlangt einen zweiten Faktor, das Konto hat keinen: erst einrichten (die Sitzung bleibt),
        # danach fuehrt "Weiter" auf /security hierher zurueck
        request.session.update(mfa_setup=1, mfa_next="/app/handoff")
        return RedirectResponse("/security", status_code=303)
    want = request.session.pop("handoff", None)
    fresh = _fresh_login(request)
    request.session.pop("login_at", None)          # gilt nur fuer genau eine Uebergabe
    if not fresh and (not want or not re.fullmatch(r"[A-Za-z0-9_-]{20,40}", go) or not secrets.compare_digest(go, want)):
        return _handoff_confirm(request, uid)
    code = secrets.token_urlsafe(32)
    with _db() as c, c:
        _appcode_db(c)
        c.execute("DELETE FROM app_code WHERE expires < ?", (time.time(),))
        c.execute("INSERT INTO app_code (hash, uid, name, challenge, expires) VALUES (?,?,?,?,?)",
                  (hashlib.sha256(code.encode()).hexdigest(), uid, request.session.get("name") or uid, ch, time.time() + APP_CODE_TTL))
    # frisch angemeldet: kam ueber eine Formular-Weiterleitungskette -> Seite statt Weiterleitung (CSP form-action)
    return _app_back_page(request, "code=" + code) if fresh else _app_back(request, "code=" + code)


@router.post("/app/exchange")
async def app_exchange(request: Request):
    """Einmal-Code + Geheimnis (PKCE) -> Sitzung fuer die App."""
    if (bad := _json_only(request)) is not None:
        return bad
    b = await _body(request) or {}
    code, verifier = str(b.get("code") or ""), str(b.get("verifier") or "")
    if not (20 <= len(code) <= 100 and 43 <= len(verifier) <= 128):
        return _bad(t("ungültige Anfrage"))
    with _db() as c, c:
        _appcode_db(c)
        h = hashlib.sha256(code.encode()).hexdigest()
        r = c.execute("SELECT uid, name, challenge, expires FROM app_code WHERE hash=?", (h,)).fetchone()
        c.execute("DELETE FROM app_code WHERE hash=?", (h,))            # einmalig - auch bei Fehlversuch verbraucht
    if not r or r[3] < time.time():
        return _bad(t("Code ungültig oder abgelaufen"), 401)
    calc = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    if not secrets.compare_digest(calc, r[2]):
        return _bad(t("Code ungültig oder abgelaufen"), 401)
    if user_info(r[0], fresh=True) is None:
        return _bad(t("Kein Zugriff"), 403)
    if mfa.setup_needed(r[0]):                    # Richtlinie dazwischen eingeschaltet (Code gilt 2 Minuten)
        return _mfa_block()
    _set_session(request, r[0], r[1])
    out = {"ok": True, "name": r[1]}
    out.update(_mint_device(r[0], r[1], b, request))
    if out.get("_did"):
        request.session["did"] = out.pop("_did")      # Geraet dieser Sitzung (Passwortwechsel meldet es nicht ab)
    return JSONResponse(out)


def _mint_device(uid, uname, b, request=None):
    """Geraete-Anmeldung anlegen (Sitzung spaeter ohne Anmeldefenster erneuern), optional zugleich App-Schluessel."""
    out = {}
    dev = re.sub(r"\s+", " ", clean_line(b.get("device") if isinstance(b.get("device"), str) else "")).strip()[:60]
    if not dev:
        return out
    tok = "hkd_" + secrets.token_urlsafe(32)
    with _db() as c, c:
        _devlogin_db(c)
        old = [x[0] for x in c.execute("SELECT id FROM device_login WHERE uid=? ORDER BY COALESCE(last_used, created) DESC", (uid,)).fetchall()]
        _drop_devices(c, uid, old[DEVICE_LOGIN_MAX - 1:])     # zu viele -> die am laengsten unbenutzten fallen weg
        taken = {x[0] for x in c.execute("SELECT name FROM device_login WHERE uid=?", (uid,)).fetchall()}
        base_name, n = dev, 2
        while dev in taken and n < 100:           # gleich benannte Geraete unterscheidbar machen (BUG-046)
            dev = f"{base_name[:54]} ({n})"
            n += 1
        did = c.execute("INSERT INTO device_login (uid, uname, name, hash, prefix, created, last_used) VALUES (?,?,?,?,?,?,?)",
                        (uid, uname, dev, _tok_hash(tok), tok[:10], time.time(), time.time())).lastrowid
        out["device_token"] = tok
        out["_did"] = did
        if b.get("app_key") is True:              # zugleich App-Schluessel fuer Widget/Teilen/Menueleiste (wenn noch Platz)
            _tok_db(c)
            if c.execute("SELECT COUNT(*) FROM app_token WHERE uid=?", (uid,)).fetchone()[0] < APP_TOKEN_MAX:
                key = "hk_" + secrets.token_urlsafe(32)
                c.execute("INSERT INTO app_token (uid, name, hash, prefix, created, device_id) VALUES (?,?,?,?,?,?)",
                          (uid, f"{dev} (automatisch)", _tok_hash(key), key[:9], time.time(), did))
                out["app_key"] = key
    if request is not None:                       # 2881: erst nach dem Commit (eigene Verbindung); nur Anzeige im Admin-Bereich
        appver.record(did, request)
    return out


# --- Geraete-Anmeldung: Apps bleiben angemeldet (die Sitzung selbst gilt nur 8 Stunden) -----------------
DEVICE_LOGIN_MAX = 20


def _drop_devices(c, uid, ids):
    """Geraete-Anmeldungen loeschen - samt dem App-Schluessel, der zu diesem Geraet gehoert (Widget/Teilen)."""
    _tok_db(c)
    n = 0
    for x in ids:
        c.execute("DELETE FROM app_token WHERE uid=? AND device_id=?", (uid, x))
        n += c.execute("DELETE FROM device_login WHERE id=? AND uid=?", (x, uid)).rowcount
        forget_device(uid, x)                     # dessen Sitzung endet sofort (BUG-002)
    if n:
        from saga import widget_push              # 2517: gemeldete Widgets des Geraets sofort vergessen
        widget_push.drop_gone(c, uid)
    return n


def _devlogin_db(c):
    """Altlast: das Schema legt db.init_schema() an (SCHEMA); Conn.execute lehnt DDL ab (2477). Bleibt als No-op, damit die Aufrufer unveraendert bleiben."""


@router.post("/app/resume")
async def app_resume(request: Request):
    """Geraete-Schluessel -> neue Sitzung. Prueft jedes Mal frisch (bei LDAP im Verzeichnis): gesperrt/entfernt -> kein Zugriff (und Schluessel weg)."""
    if (bad := _json_only(request)) is not None:
        return bad
    b = await _body(request) or {}
    tok = str(b.get("device_token") or "")
    key = str(b.get("app_key") or "")
    if not tok.startswith("hkd_") or len(tok) > 120:
        return _bad(t("ungültige Anfrage"), 401)
    with _db() as c, c:
        _devlogin_db(c)
        r = c.execute("SELECT id, uid, uname FROM device_login WHERE hash=?", (_tok_hash(tok),)).fetchone()
    if not r:
        return _bad(t("Geraet abgemeldet - bitte neu anmelden"), 401)
    if user_info(r[1], fresh=True) is None:
        with _db() as c, c:
            _drop_devices(c, r[1], [r[0]])
        return _bad(t("Kein Zugriff"), 403)
    appver.record(r[0], request)                  # 2881: gedrosselt (hoechstens stuendlich je Geraet); auch fuer gesperrte Geraete
    if mfa_gate.pending(r[1]):                    # 2777 (nur mit Schalter): Geraet bleibt angemeldet, bekommt aber erst nach
        return _mfa_block()                       # der Einrichtung wieder eine Sitzung (Schluessel im Koerper - die Sperre sieht ihn nicht)
    with _db() as c, c:
        c.execute("UPDATE device_login SET last_used=? WHERE id=?", (time.time(), r[0]))
        if key.startswith("hk_") and len(key) <= 120:      # die App nennt ihren Widget-Schluessel -> dem Geraet zuordnen
            _tok_db(c)
            c.execute("UPDATE app_token SET device_id=? WHERE hash=? AND uid=? AND device_id IS NULL"
                      " AND NOT EXISTS (SELECT 1 FROM app_token o WHERE o.device_id=?)", (r[0], _tok_hash(key), r[1], r[0]))
    _set_session(request, r[1], r[2] or r[1], {"did": r[0]})
    return JSONResponse({"ok": True, "name": r[2] or r[1]})


@router.post("/app/device")
async def app_device(request: Request):
    """Schon angemeldete App (gueltige Sitzung, aber noch kein Geraete-Schluessel) -> Schluessel ohne neue Anmeldung."""
    uid = _api_guard(request)
    if not uid:
        return _bad(t("Bitte anmelden"), 401)
    if mfa.setup_needed(uid):                     # 2710: neuer Geraete-Schluessel (hkd_, ggf. hk_) erst nach der Einrichtung
        return _mfa_block()
    b = await _body(request) or {}
    out = _mint_device(uid, request.session.get("name") or uid, b, request)
    if not out:
        return _bad(t("Geraetename fehlt"))
    request.session["did"] = out.pop("_did")
    return JSONResponse(out)


# --- Anmeldung einer App per QR-Code -------------------------------------------------------------------
# Im Web (angemeldet) einen Kopplungs-Code erzeugen -> QR-Code mit <BASE_URL>/app/pair?c=<code>. Die App scannt ihn und
# uebernimmt daraus auch die Server-Adresse. Einmalig, 2 Minuten bis zum Scan.
# 3660: Wer den QR-Code abfotografiert, bekommt ohne "Zulassen" im Web kein Token. Ablauf:
#   POST /app/pair {code, device, platform, confirm: true} -> 202 {pending, poll} (Code ist ab jetzt an diese Anfrage
#   gebunden, Zustand waiting); das Web zeigt Geraet, Plattform und Adresse und entscheidet (POST .../decide);
#   POST /app/pair/poll {poll} -> 202 solange waiting, nach "Zulassen" einmal 200 mit Sitzung + Geraete-Schluessel.
# Zustaende (Spalte state): open -> waiting -> approved -> done | waiting -> denied | waiting/approved -> conflict (zweiter
# Scan). Abgelaufen ergibt sich aus der Zeit (open: expires, waiting und approved: PAIR_DECIDE ab Scan). Alle Uebergaenge
# sind bedingte UPDATEs (WHERE state=...): gleichzeitige Scans, Polls und Entscheidungen erzeugen hoechstens ein Token. Endzustaende (done, denied, conflict, abgelaufen) haben keinen Weg zurueck.
PAIR_TTL = 120
PAIR_DECIDE = 90               # Fenster ab dem Scan: entscheiden UND abholen (expires_in der 202-Antwort). Die App pausiert
                               # im Hintergrund (Link auf demselben Geraet, im Browser zulassen, zurueck zur App) und holt
                               # danach ab; nach dem Fenster ist auch ein zugelassener Code abgelaufen - kein Token mehr.
PAIR_INTERVAL = 2
PAIR_POLL_GAP = 0.9            # Polls im Wartezustand: hoechstens etwa einer je Sekunde
PAIR_AREA, PAIR_KEY = "app_pair", "-"     # auth.too_many: Fehlversuche (falscher Code/poll) je Client-Adresse
PAIR_PLATFORMS = ("ios", "macos", "android", "linux")
_PAIR_RE = re.compile(r"[A-Za-z0-9_-]{20,64}")
_NOSTORE = {"Cache-Control": "no-store"}


def _pair_end(state, expires, scanned_at):
    """Ende des Zustands (None = Endzustand)."""
    if state == "open":
        return expires
    if state in ("waiting", "approved"):
        return (scanned_at or 0) + PAIR_DECIDE
    return None


def _pair_state(state, expires, scanned_at, now):
    """Gespeicherter Zustand -> wirksamer Zustand (abgelaufen aus der Zeit)."""
    end = _pair_end(state, expires, scanned_at)
    return "expired" if end is not None and end <= now else state


def _pair_left(state, expires, scanned_at, now):
    end = _pair_end(state, expires, scanned_at)
    return max(0, int(end - now)) if end is not None else 0


def _pair_json(d, status=200, extra=None):
    return JSONResponse(d, status_code=status, headers=dict(_NOSTORE, **(extra or {})))


def _pair_limited(request):
    """Fehlversuche dieser Adresse zu viele? -> 429-Antwort, sonst None (Adresse wie ueberall: uvicorn/TRUSTED_PROXIES)."""
    wait = auth.too_many(PAIR_KEY, _ip(request), PAIR_AREA)
    if not wait:
        return None
    return _pair_json({"error": auth.fail_text(wait), "retry_s": int(wait)}, 429, {"Retry-After": str(int(wait))})


def _pair_fail(request):
    auth.note_fail(PAIR_KEY, _ip(request), PAIR_AREA)


@router.post("/api/settings/pair")
def api_pair_new(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    if mfa.setup_needed(uid):
        return _mfa_block()
    import segno
    code, pid, now = secrets.token_urlsafe(24), secrets.token_urlsafe(9), time.time()
    with _db() as c, c:
        c.execute("DELETE FROM pair_code WHERE expires < ?", (now - 3600,))
        if c.execute("SELECT COUNT(*) FROM pair_code WHERE uid=? AND expires > ? AND state='open'", (uid, now)).fetchone()[0] >= 5:
            return _bad(t("Zu viele offene QR-Codes – bitte kurz warten."), 429)
        c.execute("INSERT INTO pair_code (hash, pid, uid, name, created, expires) VALUES (?,?,?,?,?,?)",
                  (_tok_hash(code), pid, uid, request.session.get("name") or uid, now, now + PAIR_TTL))
    link = f"{BASE_URL}/app/pair?c={code}"
    return JSONResponse({"id": pid, "link": link, "expires_in": PAIR_TTL,
                         "qr": segno.make(link, error="m").svg_data_uri(scale=6, border=2, dark="#000000", light="#ffffff")},
                        headers=_NOSTORE)


@router.get("/api/settings/pair/{pid}")
def api_pair_status(pid: str, request: Request):
    """Zustand fuer das Web. request (Geraet, Plattform, Adresse) ab dem Scan; used_by/expired wie bisher (aeltere Seiten)."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    with _db() as c:
        r = c.execute("SELECT used_by, expires, state, scanned_at, decided_at, req_device, req_platform, req_ip, name "
                      "FROM pair_code WHERE pid=? AND uid=?", (pid[:40], uid)).fetchone()
    if not r:
        return _bad("not found", 404)
    now = time.time()
    st = _pair_state(r[2], r[1], r[3], now)
    out = {"state": st, "expires_in": _pair_left(st, r[1], r[3], now), "user": r[8] or uid,
           "used_by": r[0] if st == "done" else None, "expired": st == "expired"}
    if r[3]:
        ip = r[7] or ""
        # gleiche Adresse wie dieser Browser (IPv6: gleiches /64 wie bei den Fehlversuch-Bremsen)
        out["request"] = {"device": r[5] or "", "platform": r[6] or "", "ip": ip, "at": r[3],
                          "same_ip": bool(ip) and auth.ip_bucket(ip) == auth.ip_bucket(_ip(request))}
    return _pair_json(out)


@router.post("/api/settings/pair/{pid}/decide")
async def api_pair_decide(pid: str, request: Request):
    """Zulassen/Ablehnen im Web: nur wer den Code erzeugt hat, nur im Zustand waiting (sonst 409)."""
    uid = _api_guard(request)                     # Sitzung + X-Saga (CORS-Preflight) wie alle Web-POSTs
    if not uid:
        return _bad("unauthorized", 401)
    if not form_site_ok(request):                 # zusaetzlich: keine fremde Seite (Sec-Fetch-Site/Origin)
        return _bad(t("ungültige Anfrage"), 403)
    b = await _body(request) or {}
    allow = b.get("allow")
    if not isinstance(allow, bool):
        return _bad(t("ungültige Anfrage"))
    now, new = time.time(), ("approved" if allow else "denied")
    with _db() as c, c:
        n = c.execute("UPDATE pair_code SET state=?, decided_at=? WHERE pid=? AND uid=? AND state='waiting' AND scanned_at>?",
                      (new, now, pid[:40], uid, now - PAIR_DECIDE)).rowcount
        r = None if n else c.execute("SELECT state, expires, scanned_at FROM pair_code WHERE pid=? AND uid=?",
                                     (pid[:40], uid)).fetchone()
    if n:
        print(f"app-pair: {uid} -> {'zugelassen' if allow else 'abgelehnt'}", flush=True)
        return _pair_json({"ok": True, "state": new})
    if not r:
        return _bad("not found", 404)
    return _pair_json({"error": t("Diese Anmeldung kann nicht mehr entschieden werden."),
                       "state": _pair_state(r[0], r[1], r[2], now)}, 409)


@router.get("/app/pair", response_class=HTMLResponse)
def app_pair_page(request: Request, c: str = ""):
    """QR-Code mit der normalen Kamera gescannt: Seite mit "In der App oeffnen" (der Code wird hier nicht verbraucht)."""
    ok = bool(_PAIR_RE.fullmatch(c))
    q = urlencode({"u": BASE_URL, "c": c}) if ok else ""
    return _auth_page(request, "pair.html", ok=ok, links=[("saga", f"saga://pair?{q}"), ("hlidskjalf", f"hlidskjalf://pair?{q}")])


@router.post("/app/pair")
async def app_pair(request: Request):
    """Kopplungs-Code aus dem QR-Code -> wartende Anfrage (202 mit poll). Das Token gibt es erst nach "Zulassen" im Web
    ueber POST /app/pair/poll (3660)."""
    if (bad := _json_only(request)) is not None:
        return bad
    b = await _body(request) or {}
    code = str(b.get("code") or "")
    if not _PAIR_RE.fullmatch(code):
        return _bad(t("ungültige Anfrage"))
    if b.get("confirm") is not True:
        # aeltere App: kann nicht auf die Bestaetigung warten -> kein Token. Der Code bleibt unberuehrt (die alte App kann
        # nichts damit anfangen; der Browser-Login /app/login bleibt ihr Weg)
        return _pair_json({"error": t("Diese App-Version kann die Kopplung noch nicht bestätigen lassen. Bitte die App aktualisieren oder über „Im Browser anmelden“ anmelden."),
                           "upgrade": True}, 426)
    if (lim := _pair_limited(request)) is not None:
        return lim
    dev = re.sub(r"\s+", " ", clean_line(b.get("device") if isinstance(b.get("device"), str) else "")).strip()[:60] or "App"
    plat = b.get("platform") if b.get("platform") in PAIR_PLATFORMS else ""
    h = _tok_hash(code)
    for _ in range(3):                            # erneut lesen, wenn ein gleichzeitiger Scan dazwischenkam
        now = time.time()
        with _db() as c:
            r = c.execute("SELECT uid, state, expires, scanned_at FROM pair_code WHERE hash=?", (h,)).fetchone()
        st = _pair_state(r[1], r[2], r[3], now) if r else None
        if st == "open":
            if user_info(r[0]) is None:
                return _bad(t("Kein Zugriff"), 403)
            if mfa.setup_needed(r[0]):            # Code entstand vor dem Einschalten der Richtlinie
                return _mfa_block()
            poll = secrets.token_urlsafe(24)
            with _db() as c, c:
                n = c.execute("UPDATE pair_code SET state='waiting', scanned_at=?, used_at=?, poll_hash=?, req_device=?, "
                              "req_platform=?, req_ip=?, req_app_key=? WHERE hash=? AND state='open' AND expires>?",
                              (now, now, _tok_hash(poll), dev, plat, _ip(request)[:64], 1 if b.get("app_key") is True else 0,
                               h, now)).rowcount        # einmalig - auch bei gleichzeitigen Scans bindet nur einer
            if n:
                print(f"app-pair: {r[0]} <- Anfrage {dev}", flush=True)
                return _pair_json({"pending": True, "poll": poll, "interval": PAIR_INTERVAL, "expires_in": PAIR_DECIDE,
                                   "message": t("Bitte im Browser bestätigen …")}, 202)
            continue
        if st in ("waiting", "approved"):
            # zweiter Scan, solange nicht abgeholt: abbrechen fuer beide (wer zuerst scannte, ist nicht sicher der Besitzer)
            with _db() as c, c:
                n = c.execute("UPDATE pair_code SET state='conflict' WHERE hash=? AND state IN ('waiting', 'approved') "
                              "AND scanned_at>?", (h, now - PAIR_DECIDE)).rowcount
            if n:
                print(f"app-pair: {r[0]} - zweiter Scan, abgebrochen", flush=True)
                return _pair_json({"error": t("Zwei Geräte haben diesen Code gescannt – aus Sicherheitsgründen abgebrochen. Bitte im Web einen neuen Code erzeugen."),
                                   "conflict": True}, 409)
            continue
        break
    _pair_fail(request)
    return _bad(t("QR-Code ungültig, schon benutzt oder abgelaufen – bitte im Web einen neuen erzeugen."), 401)


@router.post("/app/pair/poll")
async def app_pair_poll(request: Request):
    """Wartende Kopplung abfragen: 202 (warten), einmal 200 mit Sitzung + Geraete-Schluessel nach "Zulassen", sonst
    403 (abgelehnt), 409 (Konflikt), 410 (abgelaufen oder schon abgeholt)."""
    if (bad := _json_only(request)) is not None:
        return bad
    b = await _body(request) or {}
    poll = str(b.get("poll") or "")
    if not _PAIR_RE.fullmatch(poll):
        return _bad(t("ungültige Anfrage"))
    if (lim := _pair_limited(request)) is not None:
        return lim
    h, now = _tok_hash(poll), time.time()
    with _db() as c:
        r = c.execute("SELECT uid, name, state, expires, scanned_at, decided_at, req_device, req_app_key FROM pair_code "
                      "WHERE poll_hash=?", (h,)).fetchone()
    if not r:
        _pair_fail(request)
        return _bad(t("Anmeldung unbekannt – bitte den QR-Code neu scannen."), 401)
    st = _pair_state(r[2], r[3], r[4], now)
    if st == "waiting":
        with _db() as c, c:
            n = c.execute("UPDATE pair_code SET last_poll=? WHERE poll_hash=? AND (last_poll IS NULL OR last_poll<=?)",
                          (now, h, now - PAIR_POLL_GAP)).rowcount
        if not n:                                 # zu schnell - kein Fehlversuch, die App fragt einfach weiter
            return _pair_json({"error": t("Zu viele Anfragen – bitte kurz warten."), "pending": True, "interval": PAIR_INTERVAL},
                              429, {"Retry-After": "1"})
        return _pair_json({"pending": True, "interval": PAIR_INTERVAL, "expires_in": _pair_left(st, r[3], r[4], now)}, 202)
    if st == "approved":
        # erst beim Abholen frisch pruefen (bei LDAP im Verzeichnis): gesperrt/entfernt, Richtlinie zweiter Faktor
        if user_info(r[0], fresh=True) is None:
            return _bad(t("Kein Zugriff"), 403)
        if mfa.setup_needed(r[0]):
            return _mfa_block()
        with _db() as c, c:
            n = c.execute("UPDATE pair_code SET state='done', used_by=? WHERE poll_hash=? AND state='approved' AND scanned_at>?",
                          (r[6], h, now - PAIR_DECIDE)).rowcount      # einmalig - gleichzeitige Polls: nur einer gewinnt
        if n:
            _set_session(request, r[0], r[1])
            out = {"ok": True, "name": r[1], "server": BASE_URL}
            out.update(_mint_device(r[0], r[1], {"device": r[6] or "App", "app_key": bool(r[7])}, request))
            if out.get("_did"):
                request.session["did"] = out.pop("_did")
            print(f"app-pair: {r[0]} -> {r[6]}", flush=True)
            return _pair_json(out)
        st = "done"
    if st == "denied":
        return _pair_json({"error": t("Im Browser abgelehnt."), "denied": True}, 403)
    if st == "conflict":
        return _pair_json({"error": t("Zwei Geräte haben diesen Code gescannt – aus Sicherheitsgründen abgebrochen. Bitte im Web einen neuen Code erzeugen."),
                           "conflict": True}, 409)
    return _pair_json({"error": t("Die Anmeldung ist abgelaufen oder schon abgeschlossen – bitte im Web einen neuen QR-Code erzeugen."),
                       "expired": True}, 410)


@router.post("/app/forget")
async def app_forget(request: Request):
    """Abmelden in der App: diesen Geraete-Schluessel loeschen."""
    if (bad := _json_only(request)) is not None:
        return bad
    b = await _body(request) or {}
    tok = str(b.get("device_token") or "")
    if tok.startswith("hkd_") and len(tok) <= 120:
        with _db() as c, c:
            _devlogin_db(c)
            r = c.execute("SELECT id, uid FROM device_login WHERE hash=?", (_tok_hash(tok),)).fetchone()
            if r:
                _drop_devices(c, r[1], [r[0]])
    request.session.clear()
    return JSONResponse({"ok": True})


@router.get("/api/settings/devices")
def api_dev_list(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    with _db() as c, c:
        _devlogin_db(c)
        rows = c.execute("SELECT id, name, prefix, created, last_used FROM device_login WHERE uid=? ORDER BY id", (uid,)).fetchall()
    me = request.session.get("did")
    return JSONResponse([{"id": r[0], "name": r[1], "prefix": r[2], "created": r[3], "last_used": r[4], "current": r[0] == me} for r in rows])


@router.delete("/api/settings/devices/{did}")
def api_dev_delete(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    with _db() as c, c:
        _devlogin_db(c)
        n = _drop_devices(c, uid, [did])
    return JSONResponse({"ok": True}) if n else _bad("not found", 404)


@router.get("/api/settings/apps")
def api_apps(request: Request):
    """Eine Liste: angemeldete Geraete (mit ihrem Widget-/Teilen-Schluessel) + von Hand erzeugte Schluessel."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    with _db() as c:
        _devlogin_db(c)
        _tok_db(c)
        devs = c.execute("SELECT id, name, created, last_used, prefix FROM device_login WHERE uid=? ORDER BY COALESCE(last_used, created) DESC", (uid,)).fetchall()
        toks = c.execute("SELECT id, name, prefix, created, last_used, device_id FROM app_token WHERE uid=? ORDER BY id", (uid,)).fetchall()
    ids = {d[0] for d in devs}
    keyof = {t[5]: {"id": t[0], "prefix": t[2], "created": t[3], "last_used": t[4]} for t in toks if t[5] in ids}
    me = request.session.get("did")
    # current: das Geraet dieser Sitzung; prefix: Anfang des Geraete-Schluessels - unterscheidet gleich benannte Geraete (BUG-046)
    return JSONResponse({
        "devices": [{"id": d[0], "name": d[1], "created": d[2], "last_used": d[3], "key": keyof.get(d[0]), "current": d[0] == me,
                     "prefix": d[4]} for d in devs],
        "keys": [{"id": t[0], "name": t[1], "prefix": t[2], "created": t[3], "last_used": t[4]} for t in toks if t[5] not in ids],
    })
