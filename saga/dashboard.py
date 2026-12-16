"""Startseite: Dienste (Admin + LDAP), Status-Pruefung, Favoriten, Konto-Infos, Lesezeichen-Daten."""
import asyncio
import hashlib
import json
import os
import re
import ssl
import time
from urllib.parse import quote, urlparse
import httpx
from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
import auth
from db import connect as _db
from fastapi import APIRouter
from saga import avatars, chat, i18n, mfa, publish
from saga.sharing import Access, unread_count
from saga.core import (ADMIN_URL, ASSET_V, editor_engine, CACHE_TTL, CA_FILE, FAVICONS_ENV, ICON_CDN, direct_icons_on, icon_csp, icon_direct, SEARXNG_URL, SEC_HEADERS, STATUS_INTERVAL, TZ, _api_guard, _session_user,
                       remember_ui_lang, std_name, t, title, tmpl, user_info)

router = APIRouter()


# --- Dienste (Admin) und Lesezeichen (je Benutzer) ---------------------------------------------------
_svc_cache = {"t": 0.0, "data": {}}


def services_changed():
    """Vom Admin-Bereich aufgerufen: Dienste sofort neu laden."""
    _svc_cache["t"] = 0.0


def all_services():
    """Alle Dienste (Schluessel -> Dienst), CACHE_TTL Sekunden zwischengespeichert.
    Schluessel = Zugangsgruppe (Kennung + slug), damit bleiben Favoriten beim Umbenennen erhalten."""
    if time.time() - _svc_cache["t"] < CACHE_TTL:
        return _svc_cache["data"]
    st = auth.settings()
    prefix = (st.get("group_prefix") or "").strip().lower()
    data = {}
    if st["ldap"].get("enabled") and st["ldap"].get("services_from_description"):
        try:
            data.update(auth.ldap_services(prefix or "s_"))
        except Exception as ex:  # noqa: BLE001 - LDAP gerade weg: bisherige LDAP-Dienste behalten
            print(f"ldap-services: {type(ex).__name__}: {ex}", flush=True)
            data.update({k: v for k, v in _svc_cache["data"].items() if v.get("source") == "ldap"})
    with _db() as c:
        rows = c.execute("SELECT id, slug, name, url, icon, category, extra_groups, everyone, check_status "
                         "FROM service ORDER BY sort, name").fetchall()
    for r in rows:
        key = prefix + r[1]
        try:
            extra = [str(g).lower() for g in json.loads(r[6] or "[]") if str(g).strip()]
        except ValueError:
            extra = []
        data[key] = {"key": key, "id": r[0], "slug": r[1], "groups": [key] + extra, "everyone": bool(r[7]),
                     "name": r[2], "url": r[3], "host": urlparse(r[3]).netloc, "icon": r[4] or "",
                     "category": r[5] or "Dienste", "source": "local", "check": bool(r[8])}
    _svc_cache.update(t=time.time(), data=data)
    return data


def visible_services(info):
    g = info["groups"]
    return {k: s for k, s in all_services().items() if s.get("everyone") or g.intersection(s["groups"])}


BOOKMARK_MAX = 500


def favicons_on():
    """Favicons der Seiten laden (saga/siteicons.py): Umgebung FAVICONS und Admin-Einstellung "Favicons laden"."""
    return FAVICONS_ENV and bool(auth.settings().get("favicons", True))


LOGO_RE = re.compile(r"/files/([0-9a-f]{24})")                       # 2.6 (Bugs-DB 1530): eigenes Logo (bookmark.icon)
LOGO_MIME = ("image/png", "image/jpeg", "image/gif", "image/webp")


def tile_icon_url(s):
    """Fertige Bildadresse einer Kachel fuer Web und Apps: das gesetzte selfh.st-Symbol, sonst - nur bei Lesezeichen
    (own) - das automatische Symbol (/api/services/favicon/<schluessel>: erst selfh.st nach dem Domainnamen raten, dann
    das Favicon der Seite). Dienste ohne Symbol bekommen nichts (Anfangsbuchstabe, 2.5).
    h = Kurz-Hash des Hosts: aendert sich die Adresse, laden Browser und Apps das Bild neu. Leer = Anfangsbuchstabe."""
    m = LOGO_RE.fullmatch(s.get("icon") or "")
    if m:                                    # 2.6 (1530): eigenes Logo - nur Lesezeichen; /api/... laden auch aeltere Apps
        return f"/api/bookmarks/{int(s['id'])}/logo?v={m.group(1)[:8]}" if s.get("own") and s.get("id") else ""
    if s.get("icon"):
        return "/api/services/icon/" + s["icon"]
    if not s.get("own"):
        return ""
    try:
        pu = urlparse(s.get("url") or "")
        host = (pu.hostname or "").lower()
        port = pu.port
    except ValueError:
        return ""
    if pu.scheme not in ("http", "https") or not host or not (ICON_CDN or favicons_on()):
        return ""
    h = hashlib.sha256(f"{pu.scheme}://{host}:{port or ''}".encode()).hexdigest()[:10]
    return f"/api/services/favicon/{quote(s['key'], safe='')}?h={h}"


def bookmarks(uid):
    with _db() as c:
        rows = c.execute("SELECT id, name, url, icon, category FROM bookmark WHERE uid=? ORDER BY sort, id", (uid,)).fetchall()
    out = [{"key": f"bm{r[0]}", "id": r[0], "name": r[1], "url": r[2], "host": urlparse(r[2]).netloc, "icon": r[3] or "",
            "category": std_name(r[4] or "Lesezeichen"), "own": True, "check": False} for r in rows]
    on = direct_icons_on()
    for b in out:
        b["icon_url"] = tile_icon_url(b)
        b["icon_direct"] = icon_direct(b["url"], on)     # Rueckfall: Geraet laedt das Favicon direkt (saga.core)
    return out


def visible_tiles(uid, info=None):
    """Dienste + eigene Lesezeichen (Schluessel -> Kachel). Standard-Kategorien in der Sprache der Anfrage
    (Kopien - all_services() ist fuer alle Sprachen gemeinsam zwischengespeichert). icon_url: siehe tile_icon_url."""
    info = info or user_info(uid)
    if info is None:
        return {}
    out = {k: dict(s, category=std_name(s.get("category") or "Dienste")) for k, s in visible_services(info).items()}
    for s in out.values():
        s["icon_url"] = tile_icon_url(s)
    for b in bookmarks(uid):
        out[b["key"]] = b
    return out


# --- Status-Checks (nur Admin-Dienste mit Statuspruefung - nie Lesezeichen: der Server ruft keine
#     Adressen auf, die Benutzer selbst eintragen) ------------------------------------------------------
_status = {}  # key -> {"state": up|warn|down, "code": int|None, "ms": int|None}


async def _status_loop():
    tls = ssl.create_default_context(cafile=CA_FILE) if os.path.isfile(CA_FILE) else ssl.create_default_context()
    async with httpx.AsyncClient(timeout=6, follow_redirects=False, verify=tls,
                                 headers={"User-Agent": "Saga-Status/1"}) as cl:
        while True:
            try:
                svcs = {k: s for k, s in (await asyncio.to_thread(all_services)).items() if s.get("check")}

                async def one(key, url):
                    t0 = time.monotonic()
                    try:
                        r = await cl.get(url)
                        ms = int((time.monotonic() - t0) * 1000)
                        state = "down" if r.status_code >= 500 else ("warn" if ms > 2500 else "up")
                        _status[key] = {"state": state, "code": r.status_code, "ms": ms}
                    except Exception:  # Timeout, TLS, DNS ...
                        _status[key] = {"state": "down", "code": None, "ms": None}

                await asyncio.gather(*(one(k, s["url"]) for k, s in svcs.items()))
                for k in list(_status):
                    if k not in svcs:
                        _status.pop(k, None)
            except Exception as ex:  # DB/LDAP weg o.ae. - naechste Runde
                print(f"status-loop: {type(ex).__name__}: {ex}", flush=True)
            await asyncio.sleep(STATUS_INTERVAL)


# --- Favoriten --------------------------------------------------------------
def favs(uid):
    with _db() as c:
        return [r[0] for r in c.execute("SELECT grp FROM fav WHERE uid=? ORDER BY ts", (uid,))]


def toggle_fav(uid, grp):
    with _db() as c, c:
        if c.execute("DELETE FROM fav WHERE uid=? AND grp=?", (uid, grp)).rowcount:
            return False
        c.execute("INSERT INTO fav VALUES (?,?,?)", (uid, grp, time.time()))
        return True


# --- Account ----------------------------------------------------------------
def source_label(source):
    return {"local": t("Lokales Konto"), "ldap": t("Verzeichnis (LDAP/AD)"), "oidc": t("Single Sign-On (OIDC)")}.get(source, source)


def _fmt_day(ts):
    return i18n.fmt_date(ts, TZ) if ts else None


def account_ctx(info):
    return {
        "mail": info["mail"], "source": source_label(info["source"]),
        "local": info["source"] == "local", "pw_changed": _fmt_day(info["pw_changed"]),
        "last_login": _fmt_day(info["last_login"]), "groups": sorted(info["groups"]),
        "admin_url": ADMIN_URL if info["is_admin"] else "",
    }


# --- Eigene Startseite (fix27 E2): Konto-Einstellung user_kv 'start_page' = Seiten-ID ---------------------------------
def start_page_ok(c, uid, nid):
    """Darf uid die Seite nid als Startseite haben? Eigene oder geteilte Seite dieses Servers (keine Vorlage, nicht im
    Papierkorb); foederierte (negative) IDs gibt es in Etappe 1 nicht."""
    if not isinstance(nid, int) or isinstance(nid, bool) or not 0 < nid < 2 ** 63:
        return False
    if not Access(c, uid).role(nid):
        return False
    return c.execute("SELECT 1 FROM note WHERE id=? AND deleted_at IS NULL AND is_template=0", (nid,)).fetchone() is not None


def start_page(uid, c=None):
    """Gesetzte Startseite (ID) - oder None, wenn keine gesetzt ist oder sie weg/ohne Zugriff ist."""
    if c is None:
        with _db() as c2:
            return start_page(uid, c2)
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k='start_page'", (uid,)).fetchone()
    try:
        nid = int(r[0]) if r and r[0] else None
    except ValueError:
        return None
    return nid if nid and start_page_ok(c, uid, nid) else None


def set_start_page(uid, nid):
    """nid None: zuruecksetzen. -> True | False (Seite unbekannt/kein Zugriff)."""
    with _db() as c, c:
        if nid is None:
            c.execute("DELETE FROM user_kv WHERE uid=? AND k='start_page'", (uid,))
            return True
        if not start_page_ok(c, uid, nid):
            return False
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'start_page', ?)", (uid, str(nid)))
        return True


# --- Ansicht von "Heute" (3683): user_kv 'today_view' = classic (Standard) | regal ------------------------------------
TODAY_VIEWS = ("classic", "regal")


def today_view(uid):
    with _db() as c:
        r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k='today_view'", (uid,)).fetchone()
    return r[0] if r and r[0] in TODAY_VIEWS else "classic"


def set_today_view(uid, view):
    with _db() as c, c:
        if view == "classic":                         # Standard: nichts speichern
            c.execute("DELETE FROM user_kv WHERE uid=? AND k='today_view'", (uid,))
        else:
            c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'today_view', ?)", (uid, view))


@router.get("/api/account/today")
def api_today_get(request: Request):
    uid = _api_guard(request)
    if not uid:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    return JSONResponse({"view": today_view(uid), "views": list(TODAY_VIEWS)}, headers={"Cache-Control": "no-store"})


@router.put("/api/account/today")
async def api_today_put(request: Request):
    uid = _api_guard(request)
    if not uid:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        b = await request.json()
    except Exception:
        b = None
    v = b.get("view") if isinstance(b, dict) else None
    if v not in TODAY_VIEWS:
        return JSONResponse({"error": t("Ungültige Eingabe.")}, status_code=400)
    await asyncio.to_thread(set_today_view, uid, v)
    return JSONResponse({"ok": True, "view": v})


# --- Wetter fuers Fenster im Regal (3683): dieselbe Quelle und derselbe Ort wie der Wetter-Baustein ---------------------
# Kein eigener Ort: der Wetter-Baustein (Widget "weather") auf der zuletzt bearbeiteten EIGENEN Seite gibt Ort und
# Einheiten vor; abgerufen wird ueber saga.weather (Admin-Schalter, nur der Server ruft ab, Zwischenspeicher 30 min).
# Ohne Schalter, ohne Baustein oder bei Ausfall: state "none" bzw. "unavailable" - das Fenster zeigt dann nur die Tageszeit.
WX_SCAN = 30                                             # hoechstens so viele Kandidaten-Seiten lesen


def weather_widget_cfg(uid):
    """-> cfg des Wetter-Bausteins (place, lat, lon, units) auf der zuletzt bearbeiteten eigenen Seite oder None."""
    from saga.notes import _iter_blocks
    with _db() as c:
        rows = c.execute("SELECT body FROM note WHERE uid=? AND deleted_at IS NULL AND is_template=0 AND format='blocks' "
                         "AND body LIKE ? ORDER BY updated DESC LIMIT ?", (uid, '%"weather"%', WX_SCAN)).fetchall()
    for (body,) in rows:
        try:
            doc = json.loads(body or "{}")
            blocks = list(_iter_blocks(doc.get("blocks") if isinstance(doc, dict) else []))
        except ValueError:
            continue
        for b in blocks:
            d = b.get("data") if isinstance(b.get("data"), dict) else {}
            cfg = d.get("cfg") if isinstance(d.get("cfg"), dict) else {}
            lat, lon = cfg.get("lat"), cfg.get("lon")
            if b.get("type") == "widget" and d.get("kind") == "weather" and all(
                    isinstance(x, (int, float)) and not isinstance(x, bool) for x in (lat, lon)) and -90 <= lat <= 90 and -180 <= lon <= 180:
                return {"place": str(cfg.get("place") or "")[:80], "lat": float(lat), "lon": float(lon),
                        "units": "imperial" if cfg.get("units") == "imperial" else "metric"}
    return None


@router.get("/api/today/weather")
def api_today_weather(request: Request):
    """{state: ok, t, code, units, place, stale} | {state: none} (kein Schalter/kein Baustein) | {state: unavailable}."""
    uid = _api_guard(request)
    if not uid:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    from saga import weather
    h = {"Cache-Control": "no-store"}
    if not weather.enabled():
        return JSONResponse({"state": "none"}, headers=h)
    cfg = weather_widget_cfg(uid)
    if not cfg:
        return JSONResponse({"state": "none"}, headers=h)
    try:
        d = weather.forecast(cfg["lat"], cfg["lon"], cfg["units"], 1)
    except weather.WeatherError as ex:
        return JSONResponse({"state": "none" if ex.code == "disabled" else "unavailable"}, headers=h)
    now = d.get("now") or {}
    return JSONResponse({"state": "ok", "t": now.get("t"), "code": now.get("code"), "units": d.get("units"),
                         "place": cfg["place"], "stale": bool(d.get("stale"))}, headers=h)


def _saga_on(uid):
    from saga import ai_saga
    return ai_saga.side_on(uid)


def _mem_on(uid):
    from saga import memory_space                    # 3771: nur mit gebundenem, eigenem Gedaechtnis
    return memory_space.nav_on(uid)


def _login_next(request, path):
    """Bugs-DB 2343: zur Anmeldung mit Pfad UND Query als Ruecksprungziel (web_auth._next prueft beim Ankommen)."""
    from saga.web_auth import _NEXT_QUERY                 # spaet: web_auth importiert dashboard
    q = request.url.query
    # Query, die _next ablehnen wuerde, weglassen statt das ganze Ziel zu verlieren (sonst nach der Anmeldung auf "/")
    return "/login?next=" + quote(path + ("?" + q if q and _NEXT_QUERY.fullmatch(q) else ""), safe="/")


@router.get("/notes", response_class=HTMLResponse)
def notes_page(request: Request):
    """Eigene Seite fuer die Notizen (Seitenbaum + Editor im ganzen Fenster)."""
    uid = _session_user(request)
    if not uid:
        return RedirectResponse(_login_next(request, "/notes"), status_code=303)
    if (go := mfa.setup_redirect(request, uid)) is not None:     # Richtlinie: erst den zweiten Faktor einrichten
        return go
    # ?embed=1: schlanke Ansicht fuer das Peek-Fenster - NUR diese Variante darf eingebettet werden,
    # und nur von Saga selbst (frame-ancestors 'self'); alles andere bleibt 'none'.
    embed = request.query_params.get("embed") == "1"
    remember_ui_lang(uid, request)        # Standardnamen auch bei API-Anfragen ohne Browser-Sprache in dieser Sprache
    with _db() as c:
        n_chat = chat.unread_total(c, uid)
    html = tmpl.get_template("notes.html").render(title=title(), name=request.session.get("name", uid), v=ASSET_V, embed=embed,
                                                  chat_enabled=chat.enabled(), chat_unread=n_chat, me_avatar=avatars.my_url(uid),
                                                  admin_url=ADMIN_URL if user_info(uid)["is_admin"] else "",
                                                  editor=editor_engine(uid),      # 2.5 (T2): editorjs | tiptap
                                                  saga_on=_saga_on(uid),          # 2.6 (K-I 2269): Seitenleiste "Saga"
                                                  mem_on=_mem_on(uid),            # 3771: Menuepunkt "Gedaechtnis" (3D-Ansicht)
                                                  search_enabled=bool(SEARXNG_URL))   # Websuche in der Schnellsuche (SearXNG)
    headers = icon_csp(SEC_HEADERS, uid)             # Einstellungen -> Lesezeichen: Symbole direkt von der Seite
    if embed:
        headers["Content-Security-Policy"] = headers["Content-Security-Policy"].replace("frame-ancestors 'none'", "frame-ancestors 'self'")
    return HTMLResponse(html, headers=headers)


@router.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)    # HEAD: Startseite fuer Besucher (Vorschauen, Monitoring)
def index(request: Request):
    return _dashboard(request, start=True)


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard_page(request: Request):
    """Das Dashboard - auch mit eigener Startseite (fix27 E2: "/" oeffnet dann die Startseite)."""
    return _dashboard(request, start=False)


def _dashboard(request, start):
    uid = _session_user(request)
    if not uid:
        if not start:
            return RedirectResponse(_login_next(request, "/dashboard"), status_code=303)
        # Besucher ohne Anmeldung: vom Admin gewaehlte oeffentliche Startseite (sonst wie bisher zur Anmeldung)
        return publish.home_response(request) or RedirectResponse(_login_next(request, "/") if request.url.query else "/login",
                                                                   status_code=303)
    if (go := mfa.setup_redirect(request, uid)) is not None:
        return go
    if start and (sp := start_page(uid)):
        return RedirectResponse(f"/notes#{sp}", status_code=303)
    info = user_info(uid)
    remember_ui_lang(uid, request)
    mine = visible_tiles(uid, info)
    fav_keys = [k for k in favs(uid) if k in mine]
    cats = {}
    for s in sorted(mine.values(), key=lambda s: (s["category"].lower(), s["name"].lower())):
        if s["key"] not in fav_keys:
            cats.setdefault(s["category"], []).append(s)
    with _db() as c:
        n_cm = unread_count(c, uid)                  # "Neue Kommentare (n)" am Knopf "Seiten"
        n_chat = chat.unread_total(c, uid)           # Knopf "Chats": ungelesene Nachrichten
    shown = request.session.get("name", uid)
    first = (str(shown).split() or [uid])[0]
    hour = time.localtime().tm_hour                  # Startwert; static/app.js richtet sich nach der Uhr des Browsers
    greet = t("Guten Morgen, {name}", name=first) if 5 <= hour < 11 else (
        t("Guten Tag, {name}", name=first) if 11 <= hour < 18 else t("Guten Abend, {name}", name=first))
    html = tmpl.get_template("index.html").render(
        first_name=first, greeting=greet,
        new_comments=n_cm, chat_enabled=chat.enabled(), chat_unread=n_chat,
        title=title(), name=request.session.get("name", uid), uid=uid,
        favorites=[mine[k] for k in fav_keys], categories=cats, acct=account_ctx(info),
        search_enabled=bool(SEARXNG_URL), v=ASSET_V, me_avatar=avatars.my_url(uid), side_cur="today",
        saga_on=_saga_on(uid),                       # 2.6 (K-I 2269): Eintrag "Saga" in der Seitenleiste
        mem_on=_mem_on(uid),                         # 3771: Menuepunkt "Gedaechtnis" (3D-Ansicht)
        today_view=today_view(uid),                  # 3683: Klassisch | Regal (Klasse am body, kein Umspringen)
    )
    return HTMLResponse(html, headers=icon_csp(SEC_HEADERS, uid))      # img-src: Origins der eigenen Lesezeichen


@router.get("/api/status")
def api_status(request: Request):
    uid = _api_guard(request)
    if not uid:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    vis = visible_services(user_info(uid))
    return JSONResponse({k: v for k, v in _status.items() if k in vis},
                        headers={"Cache-Control": "no-store"})


@router.post("/api/fav")
async def api_fav(request: Request):
    uid = _api_guard(request)
    if not uid:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    try:
        grp = str((await request.json()).get("group", "")).lower()
    except Exception:
        return JSONResponse({"error": "bad request"}, status_code=400)
    if grp not in await asyncio.to_thread(visible_tiles, uid):
        return JSONResponse({"error": "forbidden"}, status_code=403)
    return JSONResponse({"fav": await asyncio.to_thread(toggle_fav, uid, grp)})
