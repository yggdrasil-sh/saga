"""App-Schluessel, Teilen-Erweiterung und Widgets (eng begrenzte Rechte)."""
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta
from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse
from db import connect as _db
from fastapi import APIRouter
from saga import bus, covers, dbcalc, dbquery, dbvals, mfa, people, siegel
from saga.calendars import _cal_collect
from saga.core import APP_CAPTURE_MAX, APP_TOKEN_MAX, TZ, _api_guard, _bad, _body, _json_load, _tok_db, _tok_hash, mark_authed, t, t_account, user_info
from saga.databases import _first_image
from saga.dashboard import bookmarks
from saga.files import _thumb, _thumb_mime, _thumb_w
from saga.links import add_bookmark
from saga.notes import FILES_DIR, _FILE_URL, _clean_props, announce_row, tree_changed
from saga.pages import clean_blocks
from saga.sharing import Access, access
from saga.tasks import TASK_MAX_LEN, _client_today, _due, _task_done

router = APIRouter()


def _app_uid(request):
    """NUR Bearer-Schluessel (keine Sitzung): liefert den Benutzer oder None."""
    hdr = request.headers.get("authorization", "")
    if not hdr.startswith("Bearer hk_") or len(hdr) > 120:
        return None
    with _db() as c, c:
        _tok_db(c)
        r = c.execute("SELECT id, uid, last_used FROM app_token WHERE hash=?", (_tok_hash(hdr[7:].strip()),)).fetchone()
        if not r:
            return None
        if not r[2] or time.time() - r[2] > 300:          # "zuletzt benutzt" grob mitfuehren
            c.execute("UPDATE app_token SET last_used=? WHERE id=?", (time.time(), r[0]))
    if user_info(r[1]) is None:
        return None
    mark_authed(request)
    return r[1]


@router.get("/api/settings/tokens")
def api_tok_list(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    with _db() as c:
        _tok_db(c)
        rows = c.execute("SELECT id, name, prefix, created, last_used FROM app_token WHERE uid=? ORDER BY id", (uid,)).fetchall()
    return JSONResponse([{"id": r[0], "name": r[1], "prefix": r[2], "created": r[3], "last_used": r[4]} for r in rows])


@router.post("/api/settings/tokens")
async def api_tok_add(request: Request):
    """Neuen Schluessel erzeugen - der Klartext wird NUR in dieser Antwort gezeigt."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    if mfa.setup_needed(uid):                     # 2710: wie QR-Kopplung/App-Anmeldung - erst den verlangten zweiten Faktor einrichten
        from saga.app_login import _mfa_block
        return _mfa_block()
    b = await _body(request) or {}
    name = re.sub(r"\s+", " ", str(b.get("name") or "")).strip()[:60] or "iPhone"
    tok = "hk_" + secrets.token_urlsafe(32)
    with _db() as c, c:
        _tok_db(c)
        if c.execute("SELECT COUNT(*) FROM app_token WHERE uid=?", (uid,)).fetchone()[0] >= APP_TOKEN_MAX:
            return _bad(t("Höchstens {n} Schlüssel", n=APP_TOKEN_MAX))
        cur = c.execute("INSERT INTO app_token (uid, name, hash, prefix, created) VALUES (?,?,?,?,?)",
                        (uid, name, _tok_hash(tok), tok[:9], time.time()))
    return JSONResponse({"id": cur.lastrowid, "name": name, "token": tok, "prefix": tok[:9]})


@router.delete("/api/settings/tokens/{tid}")
def api_tok_delete(tid: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    with _db() as c, c:
        _tok_db(c)
        n = c.execute("DELETE FROM app_token WHERE id=? AND uid=?", (tid, uid)).rowcount
    return JSONResponse({"ok": True}) if n else _bad("not found", 404)


def _inbox(c, uid):
    """Seite '📥 Eingang' (oberste Ebene) - wird bei Bedarf angelegt bzw. neu angelegt, wenn geloescht."""
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k='inbox'", (uid,)).fetchone()
    if r and c.execute("SELECT 1 FROM note WHERE id=? AND uid=? AND deleted_at IS NULL", (int(r[0]), uid)).fetchone():
        return int(r[0])
    now = time.time()
    nid = c.execute("INSERT INTO note (uid, title, body, format, icon, parent_id, sort, created, updated) VALUES (?,?,?,?,?,?,?,?,?)",
                    (uid, t_account(uid, "Eingang", conn=c), json.dumps({"blocks": []}), "blocks", "📥", None, now, now, now)).lastrowid
    c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, 'inbox', ?)", (uid, str(nid)))
    tree_changed(c, uid, [nid], "created")
    return nid


@router.post("/api/app/capture")
async def api_app_capture(request: Request):
    """Aus der Teilen-Erweiterung: als Seite im Eingang oder als Aufgabe ablegen. 2.5: mit src (Datenbank-ID einer
    Aufgabenquelle) wird die Aufgabe eine neue Zeile dort - gleiche Regeln wie POST /api/tasks {text, src} (tasksrc.add_row)."""
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    return await _capture(request, uid)


@router.post("/api/capture")
async def api_web_capture(request: Request):
    """2.6 (Bugs-DB 2275 K-G): dasselbe fuer das PWA-Teilen-Ziel (static/saga.js, Auswahl nach dem Teilen) - mit Sitzung +
    X-Saga, nie mit Schluessel (Apps nehmen /api/app/capture). Auch ohne KI (F10). APP-API-KI 14.5."""
    if request.headers.get("authorization"):
        return _bad("unauthorized", 401)
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return await _capture(request, uid)


async def _capture(request, uid):
    b = await _body(request) or {}
    kind = b.get("kind") if b.get("kind") in ("page", "task") else "page"
    if b.get("src") is not None:                  # Neue Aufgabe mit Ziel (docs/APP-API.md "Aufgabenquellen")
        if b.get("kind") not in (None, "task"):
            return _bad(t("ungültige Angabe"))
        kind = "task"
    title = re.sub(r"\s+", " ", str(b.get("title") or "")).strip()[:200]
    text = str(b.get("text") or "").strip()[:APP_CAPTURE_MAX]
    url = str(b.get("url") or "").strip()[:2000]
    if url and not re.fullmatch(r"https?://[^\s<>\"]+", url):
        return _bad(t("ungültiger Link"))
    if not (title or text or url):
        return _bad(t("nichts zum Speichern"))
    if kind == "task":
        txt = (title or text.split("\n")[0] or url)[:TASK_MAX_LEN - (len(url) + 1 if url and url not in (title or text) else 0)]
        if url and url not in txt:
            txt = (txt + " " + url).strip()
        if b.get("src") is not None:
            from starlette.concurrency import run_in_threadpool
            from saga import tasksrc
            from saga.core import origin_of
            row = {"text": txt[:TASK_MAX_LEN], "due": b.get("due"), "prio": b.get("prio", 2)}
            return await run_in_threadpool(tasksrc.add_row, uid, b["src"], row, origin_of(request))
        try:
            due = _due(b.get("due"))                  # Siri/Kurzbefehle: optional faellig am
        except (ValueError, TypeError):
            return _bad(t("ungültiges Datum"))
        with _db() as c, c:
            cur = c.execute("INSERT INTO task (uid, text, due, prio, repeat, rep_anchor, created) VALUES (?,?,?,?,?,?,?)",
                            (uid, txt[:TASK_MAX_LEN], due, 2, None, None, time.time()))
            bus.fire("task.created", c, uid=uid, task_id=cur.lastrowid)      # wie tasks.task_add (2354): Webhooks, Auftraege, Widgets
        return JSONResponse({"ok": True, "kind": "task", "id": cur.lastrowid})
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    blocks = []
    if url:
        blocks.append({"type": "paragraph", "data": {"text": f'🔗 <a href="{esc(url)}">{esc(url)}</a>'}})
    for para in [p for p in re.split(r"\n\s*\n", text) if p.strip()][:200]:
        blocks.append({"type": "paragraph", "data": {"text": esc(para.strip()).replace("\n", "<br>")}})
    body, _ = clean_blocks(json.dumps({"blocks": blocks}))         # derselbe Bereiniger wie im Editor
    now = time.time()
    with _db() as c, c:
        _tok_db(c)
        parent = _inbox(c, uid)
        nid = c.execute("INSERT INTO note (uid, title, body, format, icon, parent_id, sort, created, updated) VALUES (?,?,?,?,?,?,?,?,?)",
                        (uid, title or (url or text)[:80] or t("Geteilt"), body, "blocks", "🔗" if url else "📝", parent, now, now, now)).lastrowid
        tree_changed(c, uid, [nid], "created")
    return JSONResponse({"ok": True, "kind": "page", "id": nid, "url": f"/notes#{nid}"})


# --- Lesezeichen aus der Teilen-Erweiterung (2.5): NUR anlegen und die Namen der eigenen Kategorien lesen - keine
#     Adressen, kein Aendern oder Loeschen (dafuer weiter /api/bookmarks mit Sitzung) ------------------------------------
@router.get("/api/app/bookmarks/categories")
def api_app_bookmark_categories(request: Request):
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    cats = list(dict.fromkeys(b["category"] for b in bookmarks(uid)))     # Reihenfolge wie auf dem Dashboard
    return JSONResponse({"categories": cats, "default": t("Lesezeichen")}, headers={"Cache-Control": "no-store"})


@router.post("/api/app/bookmarks")
async def api_app_bookmark_add(request: Request):
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    return add_bookmark(uid, await _body(request) or {})


@router.get("/api/app/today")
def api_app_today(request: Request):
    """Fuer das Widget: Termine heute/morgen + offene Aufgaben (faellig zuerst)."""
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    today = datetime.now(TZ).date()
    try:
        events, errors = _cal_collect(uid, today, today + timedelta(days=2))
    except Exception:
        events, errors = [], [{"error": t("Kalender nicht lesbar")}]
    with _db() as c:
        rows = c.execute("SELECT id, text, due, prio FROM task WHERE uid=? AND done=0 "
                         "ORDER BY (due IS NULL), due, prio, created LIMIT 20", (uid,)).fetchall()
    tasks = [{"id": r[0], "text": r[1], "due": r[2], "prio": r[3], "overdue": bool(r[2] and r[2] < today.isoformat())} for r in rows]
    slim = [{k: e[k] for k in ("summary", "start", "end", "allday", "location", "color", "calendar")} for e in events]
    out = {"date": today.isoformat(), "events": slim, "tasks": tasks, "errors": [x.get("error") for x in errors]}
    if request.query_params.get("sources") == "1" or request.query_params.get("with_sources") == "1":
        from saga import tasksrc                 # 2.5 (Paket 7, tasksrc1): 20 Eintraege aus Inbox und Aufgabenquellen gemischt
        with _db() as c, c:
            items, sources, ppl = tasksrc.collect(c, uid, today, TZ)
        out.update(items=items[:20], more=max(0, len(items) - 20), sources=[{k: x[k] for k in ("db", "title", "icon") if k in x}
                                                                             for x in sources], people=ppl)
    if request.query_params.get("line") == "1":     # 2.6 (K-D 2271): Tageszeile fuer Mittel/Gross, ohne line=1 unveraendert
        from saga import ai_today
        out["line"] = ai_today.widget(uid, request.query_params.get("tz") or None)
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


# --- Widgets: eng begrenzt (nur eigene Daten; lesen = Titel/Zeilen, schreiben = Aufgabe abhaken / Haekchen-Feld) ---
_PAGE_COLS = "id, title, icon, kind, parent_id, schema, cover, cover_pos, updated"
_PAGE_WHERE = "uid=? AND deleted_at IS NULL AND is_template=0 AND archived IS NULL"


def _cover_v(src):
    """2.6 (Bugs-DB 2188): Versionsschluessel des Bildes, das /api/app/page-image/{id}/cover liefert (Titelbild, sonst erstes
    Bild im Inhalt) - aendert sich mit dem Bild; "" = kein Bild. Apps merken das Bild unter diesem Schluessel."""
    import hashlib
    return hashlib.sha256(src.encode()).hexdigest()[:12] if src else ""


def _page_items(c, uid, rows):
    """Zeilen (_PAGE_COLS) -> Objekte fuer die Widget-Auswahl/Seiten-Karte. Erstes Bild im Inhalt wie _db_rows: aus
    note_derived, nur fuer gerade geaenderte (note_stale) bzw. noch nicht abgeglichene am Inhalt gelesen."""
    ids = [r[0] for r in rows if not r[6]]
    pv = dict(c.execute("SELECT note_id, preview FROM note_derived WHERE note_id = ANY(?)", (ids,)).fetchall()) if ids else {}
    stale = {r[0] for r in c.execute("SELECT note_id FROM note_stale WHERE uid=?", (uid,)).fetchall()} if ids else set()
    need = [i for i in ids if i in stale or i not in pv]            # Pruefer pw2188: Inhalt nur dieser Seiten lesen (nicht aller 5000)
    for i, body, fmt in (c.execute("SELECT id, body, format FROM note WHERE id = ANY(?) AND uid=?", (need, uid)).fetchall() if need else ()):
        pv[i] = _first_image(body, fmt)
    out = []
    for r in rows:
        img = r[6] or pv.get(r[0]) or ""
        o = {"id": r[0], "title": r[1] or "", "icon": r[2] or "", "kind": r[3] or "page", "parent_id": r[4],
             "cover": bool(r[6]), "cover_pos": r[7] if r[7] is not None else 50, "cover_v": _cover_v(img), "updated": r[8]}
        if r[3] == "database":
            o["views"] = [{"id": v.get("id"), "name": v.get("name"), "type": v.get("type")}
                          for v in _json_load(r[5], {}).get("views", []) if isinstance(v, dict)]
        out.append(o)
    return out


@router.get("/api/app/pages")
def api_app_pages(request: Request):
    """Fuer die Widget-Auswahl: Seiten + Datenbanken (mit ihren Ansichten) - nur Titel, Symbol, Eltern.
    2.6 (2188): dazu cover_v (Versionsschluessel des Titelbilds) und updated."""
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    with _db() as c:
        rows = c.execute(f"SELECT {_PAGE_COLS} FROM note WHERE {_PAGE_WHERE} ORDER BY sort NULLS FIRST, created LIMIT 5000", (uid,)).fetchall()
        out = _page_items(c, uid, rows)
    return JSONResponse(out, headers={"Cache-Control": "no-store"})


@router.get("/api/app/page/{nid}")
def api_app_page(nid: int, request: Request):
    """2.6 (Bugs-DB 2188): EINE Seite fuer die Seiten-Karte - dasselbe Objekt wie in /api/app/pages, dieselben Rechte (nur
    eigene, nicht geloescht/archiviert, keine Vorlage); sonst 404 {"error"}."""
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    with _db() as c:
        r = c.execute(f"SELECT {_PAGE_COLS} FROM note WHERE id=? AND {_PAGE_WHERE}", (nid, uid)).fetchone()
        out = _page_items(c, uid, [r]) if r else []
    return JSONResponse(out[0], headers={"Cache-Control": "no-store"}) if out else _bad("not found", 404)


def _private(resp):
    if resp.status_code in (200, 304):
        resp.headers["Cache-Control"] = "private, max-age=3600"     # wie eigene Bilder unten
    return resp


@router.get("/api/app/page-image/{nid}/{which}")
def api_app_page_image(nid: int, which: str, request: Request):
    """Widget "Seite": NUR Titelbild bzw. Symbol-Bild einer eigenen Seite (kein Zugriff auf andere Dateien).
    Ohne Titelbild: erstes Bild im Inhalt (wie die Galerie)."""
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    if which not in ("cover", "icon"):
        return _bad("not found", 404)
    with _db() as c:
        r = c.execute("SELECT cover, icon, body, format FROM note WHERE id=? AND uid=? AND deleted_at IS NULL", (nid, uid)).fetchone()
        url = "" if not r else (r[1] if which == "icon" else (r[0] or _first_image(r[2], r[3])))
        # Galerie-Bild/Siegel: Datei oeffentlich, die Adresse hier aber je Seite und Konto - nicht 30 Tage oeffentlich
        # zwischenspeichern (sonst zeigt das Widget nach einem Symbolwechsel lange das alte, pruef-siegel)
        if which == "cover" and covers.is_cover(url):     # 2.5: Bild der Titelbild-Galerie
            return _private(covers.serve(url.rsplit("/", 1)[1], request))
        sg = siegel.parse(url) if which == "icon" else None
        if sg:                                             # 2.5: Saga-Siegel - immer als PNG (Widgets zeigen kein SVG)
            return _private(siegel.serve(sg[0], sg[1] + ".png", request))
        m = _FILE_URL.fullmatch(str(url or ""))
        f = m and c.execute("SELECT mime FROM file WHERE id=? AND uid=? AND is_image=1", (m.group(1), uid)).fetchone()
    path = os.path.join(FILES_DIR, m.group(1)) if f else ""
    if not f or not os.path.isfile(path):
        return _bad("not found", 404)
    w = _thumb_w(request)
    tp = _thumb(m.group(1), path, f[0], w) if w else None
    return FileResponse(tp or path, media_type=_thumb_mime(tp) if tp else f[0],
                        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; sandbox"})


@router.get("/api/app/rows/{nid}")
def api_app_rows(nid: int, request: Request):
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    try:
        query = dbquery.parse_args(request.query_params)
    except ValueError as e:
        return _bad(f"bad parameter: {e}")
    try:
        d = _db_rows(uid, nid, query=query, viewer=uid)
    except dbquery.JsError:
        return _bad(t("Filter oder Sortierung lässt sich nicht auswerten."))
    return JSONResponse(d, headers={"Cache-Control": "no-store"}) if d else _bad("not found", 404)


@router.post("/api/app/tasks/{tid}/done")
async def api_app_task_done(tid: int, request: Request):
    """Widget: Aufgabe abhaken (done=true) oder wieder oeffnen - dieselbe Logik wie im Web (Folgeaufgaben)."""
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request) or {}
    with _db() as c, c:
        row = c.execute("SELECT text, done, due, prio, repeat, rep_anchor, next_id FROM task WHERE id=? AND uid=?", (tid, uid)).fetchone()
        if not row:
            return _bad("not found", 404)
        text, done, due, prio, rep, anchor, next_id = row
        next_id, nd = _task_done(c, uid, tid, bool(b.get("done", True)), done, text, due, prio, rep, anchor, next_id, _client_today(b))
        c.execute("UPDATE task SET next_id=? WHERE id=? AND uid=?", (next_id, tid, uid))
    return JSONResponse({"ok": True, "next_due": nd})


@router.post("/api/app/tasks/src/{row}/done")
async def api_app_src_done(row: int, request: Request):
    """Widget (2.5, Paket 7): Zeile einer Aufgabenquelle abhaken/wieder oeffnen - Rollenpruefung wie im Web ('edit')."""
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request) or {}
    from starlette.concurrency import run_in_threadpool
    from saga import tasksrc
    body = {"done": b.get("done", True) is not False}
    if not body["done"] and "value" in b:
        body["value"] = b["value"]                # Rueckgaengig: vorheriger Wert (Antwort 'prev'), wird geprueft
    return await run_in_threadpool(tasksrc.patch_row, uid, row, body)


@router.post("/api/app/rows/{nid}/check")
async def api_app_row_check(nid: int, request: Request):
    """Widget: NUR ein Haekchen-Feld einer eigenen Datenbank-Zeile setzen."""
    uid = _app_uid(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request) or {}
    pid = str(b.get("pid") or "")
    with _db() as c, c:
        ps = c.execute("SELECT d.schema, n.props FROM note n JOIN note d ON d.id=n.parent_id AND d.uid=n.uid "
                       "WHERE n.id=? AND n.uid=? AND d.kind='database' AND n.deleted_at IS NULL", (nid, uid)).fetchone()
        if not ps:
            return _bad("not found", 404)
        schema = _json_load(ps[0], {"props": []})
        if not any(p.get("id") == pid and p.get("type") == "checkbox" for p in schema.get("props", [])):
            return _bad(t("kein Häkchen-Feld"))
        merged = _clean_props(schema, {pid: bool(b.get("value"))}, _json_load(ps[1], {}))
        now = time.time()
        c.execute("UPDATE note SET props=?, updated=?, props_rev=props_rev+(CASE WHEN props IS DISTINCT FROM ? THEN 1 ELSE 0 END) WHERE id=? AND uid=?",
                  (json.dumps(merged, ensure_ascii=False), now, json.dumps(merged, ensure_ascii=False), nid, uid))   # 2351
        announce_row(c, uid, nid, uid, now)       # 2.6 (2188): offene Tabellen und Widgets anderer Geraete (widget_push)
    return JSONResponse({"ok": True})


@router.get("/api/notes/{nid}/rows")
def api_db_rows(nid: int, request: Request):
    """Zeilen einer Datenbank (aktive Unterseiten) mit ihren Werten - ab Rolle 'view'; Antwort mit 'role'."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    return db_rows(uid, nid, request.query_params)


def db_rows(uid, nid, params):
    """Fuer die Weboberflaeche/Apps und die Foederation (uid = fremde Person '@name@host'). params: Abfrage-Parameter."""
    try:
        query = dbquery.parse_args(params)      # Filter/Sortierung/Blaettern: nur auf Wunsch (2.2)
    except ValueError as e:
        return _bad(f"bad parameter: {e}")
    with _db() as c:
        acc = Access(c, uid)
        owner, role, err = access(c, uid, nid, "view", acc)
        if err is not None:
            return err
    # fremd: ohne archivierte Zeilen und ohne Vorlagen. Wer die Datenbank sehen darf, sieht jede ihrer Zeilen, die nicht
    # archiviert/Vorlage ist (Vererbung wie sharing.Access.tree) - dafuer braucht es keinen Freigabe-Baum
    try:
        d = _db_rows(owner, nid, shared=role != "owner", query=query, viewer=uid, with_tpls=role in ("owner", "edit"))
    except dbquery.JsError:
        return _bad(t("Filter oder Sortierung lässt sich nicht auswerten."))
    if d:
        d["role"] = role
    return JSONResponse(d, headers={"Cache-Control": "no-store"}) if d else _bad("not found", 404)


def _db_rows(owner, nid, shared=False, query=None, viewer=None, with_tpls=None):
    """Schema + aktive Zeilen einer Datenbank (None, wenn nicht vorhanden / nicht von owner).
    shared: Antwort fuer Nicht-Eigentuemer - ohne archivierte Zeilen. with_tpls: Eintrags-Vorlagen mitliefern (Standard: nur
    der Eigentuemer; fix27 E1: auch ab Rolle 'Bearbeiten' - sie duerfen daraus anlegen, nicht die Vorlagen aendern).
    query (dbquery.parse_args, opt-in): Ansicht/Filter/Sortierung/Suche/Gruppen/Blaettern; viewer: wer fragt (Relationen).
    Vorschaubild: Titelbild, sonst erstes Bild im Inhalt - aus note_derived (saga.pageindex); nur fuer gerade geaenderte,
    noch nicht abgeglichene Zeilen (note_stale) wird der Inhalt geladen und wie bisher gelesen."""
    with _db() as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")     # ein Datenstand fuer die Abfragen unten
        db = c.execute("SELECT schema FROM note WHERE id=? AND uid=? AND kind='database' AND deleted_at IS NULL", (nid, owner)).fetchone()
        if not db:
            return None
        sql = ("SELECT id, title, icon, props, updated, created, cover, format FROM note WHERE uid=? AND parent_id=? "
               "AND deleted_at IS NULL AND is_template=0" + (" AND archived IS NULL" if shared else ""))
        parsed, extra = {}, None
        if query is None:                                    # wie immer: alle Zeilen (Antwort byte-gleich zu frueher)
            rows = c.execute(sql + " ORDER BY sort NULLS FIRST, created", (owner, nid)).fetchall()
        else:
            rows, parsed, extra = _db_query(c, owner, nid, shared, sql, db[0], query, viewer)
        tpls = [] if not (with_tpls if with_tpls is not None else not shared) else c.execute(
            "SELECT id, title, icon FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND is_template=1 "
            "ORDER BY sort NULLS FIRST, created", (owner, nid)).fetchall()      # Vorlagen der Datenbank: keine Zeilen (wie Notion)
        ids = [r[0] for r in rows if not r[6]]                 # Titelbild gesetzt: Inhalt egal
        pv = dict(c.execute("SELECT note_id, preview FROM note_derived WHERE note_id = ANY(?)", (ids,)).fetchall()) if ids else {}
        stale = {r[0] for r in c.execute("SELECT note_id FROM note_stale WHERE uid=?", (owner,)).fetchall()} if ids else set()
        need = [i for i in ids if i in stale or i not in pv]
        for i, body, fmt in (c.execute("SELECT id, body, format FROM note WHERE id = ANY(?)", (need,)).fetchall() if need else ()):
            pv[i] = _first_image(body, fmt)                  # wie bisher am Inhalt
        out = {"schema": _json_load(db[0], {"props": []}), "templates": [{"id": t[0], "title": t[1] or "", "icon": t[2] or ""} for t in tpls],
               "rows": [{"id": r[0], "title": r[1] or "", "icon": r[2] or "", "props": parsed[r[0]] if r[0] in parsed else _json_load(r[3], {}),
                         "updated": r[4], "created": r[5], "preview": r[6] or pv.get(r[0]) or ""} for r in rows]}
        dbcalc.mark_blocked(c, owner, nid, out["schema"], out["rows"])      # 2.5: Abhaengigkeiten ("blockiert", nur gelesen)
        if dbcalc.has_calc(out["schema"]) and not (extra and "_fx" in extra):   # 2.5: Formeln/Rollups (Filter usw.: schon in _db_query)
            dbcalc.fill(c, owner, out["schema"], out["rows"], viewer=owner if viewer is None else viewer, tz=(query or {}).get("tz"))
        elif extra and extra.get("_fx"):
            for r in out["rows"]:
                e = extra["_fx"].get(r["id"])
                if e:
                    r["fx_err"] = e
        out.update(dbvals.out_rows(c, owner, out["schema"], out["rows"], owner if viewer is None else viewer))   # 2.5: Personen/Dateien
    if extra:
        extra.pop("_fx", None)
        for r in out["rows"]:
            sb = (extra.get("_sub") or {}).get(r["id"])
            if sb:
                r["depth"], r["sub_of"] = sb
            elif "_sub" in extra:
                r["depth"], r["sub_of"] = 0, None
        extra.pop("_sub", None)
        out.update(extra)
    return out


def _db_query(c, owner, nid, shared, sql, schema_json, query, viewer):
    """Opt-in-Abfrage von /rows (saga.dbquery): -> (zeilen der Seite, {id: props}, Zusatzfelder total/matched/...).
    Nur Blaettern (ohne Ansicht/Filter/Sortierung/Suche/Gruppen): LIMIT/OFFSET in SQL. Sonst rechnet dbquery GENAU wie
    das Web - Reihenfolge der Zeilen dabei stabil (sort, created, id), damit Seiten lueckenlos aneinander passen."""
    order = " ORDER BY sort NULLS FIRST, created, id"
    off, lim = query.get("offset", 0), query.get("limit")
    extra = {"offset": off}
    if lim is not None:
        extra["limit"] = lim
    schema = _json_load(schema_json, {"props": []})
    calc = dbcalc.has_calc(schema)
    if not any(k in query for k in ("view", "filters", "sorts", "q", "group")):     # Formeln: nur die Seite rechnen (_db_rows)
        total = c.execute("SELECT count(*) FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND is_template=0"
                          + (" AND archived IS NULL" if shared else ""), (owner, nid)).fetchone()[0]
        rows = c.execute(sql + order + " LIMIT ? OFFSET ?", (owner, nid, lim if lim is not None else 2 ** 62, off)).fetchall()
        return rows, {}, dict(extra, total=total, matched=total)
    rows = c.execute(sql + order, (owner, nid)).fetchall()
    # Suche: Zeilen, die q sicher nicht enthalten, gar nicht erst lesen (dbquery.q_prefilter; Ergebnis unveraendert)
    pf = dbquery.q_prefilter(schema, query) if query.get("q") else None
    src = [r for r in rows if pf(r[1], r[3])] if pf else rows
    parsed = {r[0]: _json_load(r[3], {}) for r in src}
    data = [{"id": r[0], "title": r[1] or "", "props": parsed[r[0]], "updated": r[4], "created": r[5], "_r": r} for r in src]

    def labels(ids):
        """Titel verknuepfter Eintraege - nur, was der Betrachter im Web kennt (eigener Baum ohne Archiv bzw. Freigabe-Baum)."""
        if viewer == owner:
            got = c.execute("SELECT id, title FROM note WHERE id = ANY(?) AND uid=? AND deleted_at IS NULL AND archived IS NULL",
                            (list(ids), owner)).fetchall()
        else:
            vis = Access(c, viewer).tree(owner)
            ok = [i for i in ids if i in vis]
            got = c.execute("SELECT id, title FROM note WHERE id = ANY(?)", (ok,)).fetchall() if ok else []
        return {i: tl or "" for i, tl in got}
    if calc:                                     # 2.5: Formeln/Rollups VOR Filter/Sortierung/Gruppen (Rechte des Betrachters)
        dbcalc.fill(c, owner, schema, data, viewer=owner if viewer is None else viewer, tz=query.get("tz"))
        extra["_fx"] = {d["id"]: d["fx_err"] for d in data if d.get("fx_err")}
    who = owner if viewer is None else viewer
    pm = people.out_values(c, schema, data, who)  # 2.5: Personen als Kennungen (wie im Web) - Filter "me"/"enthaelt", Suche
    page, matched, groups = dbquery.run(schema, data, query, labels=labels, untitled=t("Unbenannt"), people=pm, me=people.to_ref(c, who))
    extra.update(total=len(rows), matched=matched)
    if any("_depth" in d for d in page):                 # 2.5: Unteraufgaben verschachtelt (view.sub) - Tiefe/Eltern je Zeile
        extra["_sub"] = {d["id"]: (d["_depth"], d["_sub"]) for d in page if "_depth" in d}
    if groups is not None:
        extra["groups"] = groups
    return [d["_r"] for d in page], parsed, extra
