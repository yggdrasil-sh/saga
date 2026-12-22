"""API-Tokens mit Bereichen (2.5, Paket 1 E5; Konzept P1-E5/E6): Anmeldung fuer /api/v1, Webhooks und den MCP-Server.

- Format "sga_" + 43 Zeichen (32 Byte), gespeichert nur als SHA-256 (core._tok_hash); der Klartext erscheint genau einmal
  in der Antwort beim Anlegen. Getrennt von den App-Schluesseln (app_token, "hk_"), die nie Bereiche bekommen.
- Bereiche (SCOPES): read:/write: fuer pages, db, tasks, files, comments, calendar (2.5: CalDAV-Kalender, nur MCP); dazu
  webhooks und mcp, 2.6 memory (Gedaechtnis, saga/memory.py), 3128 raum_medien (Raumdisplays als Lautsprecher). write:x schliesst read:x ein.
- roots (optional, P1-E6): nur diese Seitenbaeume (Seite + alles darunter). Rechte = Schnittmenge aus Bereich, roots und
  der normalen Rolle des Kontos (sharing.Access) - ein Token kann nie mehr als das Konto. 2.6 (Bugs-DB 2266 K-A3, RT-27):
  roots None = alles, was das Konto sehen darf; eine LEERE Liste = nichts (interner Auftrags-Tok, saga.tools.JobTok).
  Gespeicherte API-Tokens haben nie eine leere Liste (roots_load: None oder nicht leer) - fuer sie aendert sich nichts.
- Ablauf Pflicht (Standard 90 Tage, Admin-Hoechstwert; "unbegrenzt" nur mit Admin-Freigabe). Ungueltig bei Widerruf,
  Ablauf, gesperrtem/geloeschtem Konto, Admin "ueberall abmelden"/Passwortwechsel mit Abmelden (userdata.revoke_user_logins)
  und wenn der Admin die API abschaltet bzw. das Konto nicht (mehr) in der freigegebenen Gruppe ist.
- Anlegen nur in der Web-Sitzung mit frischer Bestaetigung (mfa.confirmed; SSO-Konten: Anmeldung hoechstens 15 min alt, mfa.ACTION_FRESH_SEC).
- Ratenbegrenzung im Speicher (Saga laeuft als EIN Prozess): je Token RATE Anfragen und RATE_WRITE Schreibzugriffe je
  Minute, je Konto das Dreifache (Summe aller Tokens) -> 429 + Retry-After.

Web (Sitzung + X-Saga): GET/POST /api/account/api-tokens, DELETE /api/account/api-tokens/{id}.
Fuer andere Module: authed(request, write=False) -> (Tok, fehlerantwort), Tok.has(scope), node_role(c, tok, nid, minimum)."""
import json
import re
import secrets
import threading
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import auth
from db import clean_line, connect as _db
from saga import i18n, mfa
from saga.core import _api_guard, _bad, _body, _json_load, _tok_hash, mark_authed, t, user_info, user_lang
from saga.notes import note_chain
from saga.sharing import RANK, Access

router = APIRouter()

PREFIX = "sga_"
SCOPES = ("read:pages", "write:pages", "read:db", "write:db", "read:tasks", "write:tasks", "read:files", "write:files",
          "read:comments", "write:comments", "read:calendar", "write:calendar", "webhooks", "mcp",
          "memory",       # 2.6 (Bugs-DB 2581): Gedaechtnis /api/v1/memory/..., MCP recall/remember (nie fuer Auftraege; OAuth nur abgewaehlt angeboten)
          "raum_medien")  # 3128: Raumdisplays als Lautsprecher - nur /api/v1/raum/displays (HA-Integration "saga", saga/raum_bruecke.py), nie Seiten oder Dateien
ROOTS_MAX = 20
NAME_MAX = 60
DEFAULT_DAYS = 90
TOKEN_RE = re.compile(r"sga_[A-Za-z0-9_-]{40,60}")
# 2.6 (Bugs-DB 2264, saga/oauth.py): Zugriffstoken verbundener Apps (OAuth) - gleiche Tabelle, Spalte grant_id, gelten nur
# fuer /mcp (authed(..., oauth=True)); nie unter "API-Tokens" gelistet, nie per Hand angelegt
OAUTH_PREFIX = "sgo_"
OAUTH_RE = re.compile(r"sgo_[A-Za-z0-9_-]{40,60}")


def conf():
    """Admin-Einstellungen der API (auth.DEFAULTS['api'])."""
    c = dict(auth.DEFAULTS.get("api") or {})
    c.update(auth.settings().get("api") or {})
    return c


def allowed_for(info, cf=None):
    """Darf dieses Konto die API nutzen? (API an, ggf. Mitglied der freigegebenen Gruppe)"""
    cf = cf or conf()
    if not cf.get("enabled") or not info:
        return False
    g = str(cf.get("group") or "").strip().lower()
    return not g or g in {x.lower() for x in info.get("groups") or ()}


def roots_load(raw):
    """Gespeicherte roots (JSON-Liste von Seiten-IDs) -> Liste oder None (= alles, was das Konto sehen darf)."""
    v = _json_load(raw, [])
    return [int(x) for x in v if isinstance(x, int) and not isinstance(x, bool)] or None


def norm_scopes(raw):
    """Liste -> sortierte, gueltige Bereiche (write:x bringt read:x mit). ValueError bei Unbekanntem."""
    if not isinstance(raw, list) or not raw:
        raise ValueError(t("Mindestens einen Bereich wählen."))
    out = set()
    for s in raw:
        if s not in SCOPES:
            raise ValueError(t("Unbekannter Bereich: {s}", s=str(s)[:40]))
        out.add(s)
        if s.startswith("write:"):
            out.add("read:" + s[6:])
    return [s for s in SCOPES if s in out]


class Tok:
    """Ein gueltiger Token einer Anfrage."""

    def __init__(self, tid, uid, name, prefix, scopes, roots, expires, grant_id=None):
        self.id, self.uid, self.name, self.prefix = tid, uid, name, prefix
        self.grant_id = grant_id                # OAuth (saga/oauth.py): verbundene App - gilt nur fuer /mcp
        self.scopes = frozenset(scopes)
        self.roots = [int(x) for x in roots] if roots is not None else None     # [] = nichts (RT-27), None = alles
        self.expires = expires

    def has(self, scope):
        return scope in self.scopes

    def any(self, *scopes):
        return any(s in self.scopes for s in scopes)


# Bereiche, die ein Auftrag (JobTok) ueberhaupt haben kann - nie mcp, webhooks, Dateien (G3: keine Server-Rechte)
JOB_SCOPES = ("read:pages", "write:pages", "read:db", "write:db", "read:tasks", "write:tasks", "read:calendar", "write:calendar")


class JobTok(Tok):
    """Interner Tok eines Auftrags (2.6, Bugs-DB 2266 K-A3, Konzept G3, M12) - ausgestellt von saga.tools.job_tok,
    nie gespeichert, nie ueber HTTP erreichbar. id = -job_id (eigene Ratenbegrenzung je Auftrag), prefix "job".
    roots = Ziel-Seiten des Plans (Liste, auch leer = nichts - nie None); read_roots = Ziele + "Ich lese dafuer"
    (apitok.in_roots beim Lesen). tools = Plan-Werkzeuge (saga.tools.call laesst nur diese zu). Nur lokale Konten.
    K-A6: refs/read_refs = Ziele ausser Seiten ("tasks", "task:7", "cal:<kalender>") der schreibenden bzw. aller
    Plan-Schritte - Aufgaben und Kalender nur mit genau diesen Kennungen (may). issued = Freigabe des Auftrags
    (saga.jobs.approved_at): "ueberall abmelden"/Passwortwechsel danach machen ihn ungueltig (tools.tok_valid)."""

    def __init__(self, job_id, uid, scopes, targets, reads=(), tools=(), expires=None, refs=(), read_refs=(), issued=None):
        if isinstance(job_id, bool) or not isinstance(job_id, int) or not 0 < job_id < 2 ** 63:
            raise ValueError("ungueltige Auftrags-ID")
        if not isinstance(uid, str) or not uid or "@" in uid or uid.startswith("svc:"):
            raise ValueError("JobTok nur fuer lokale Konten")
        extra = set(scopes) - set(JOB_SCOPES)
        if extra:
            raise ValueError(f"Bereich nicht fuer Auftraege: {sorted(extra)}")
        super().__init__(-job_id, uid, f"job:{job_id}", "job", scopes, list(targets or ()), expires)
        self.job_id = job_id
        self.read_roots = list(dict.fromkeys(self.roots + [int(x) for x in reads or ()]))
        self.tools = frozenset(tools or ())
        self.refs = frozenset(str(x) for x in refs or ())
        self.read_refs = self.refs | frozenset(str(x) for x in read_refs or ())
        self.issued = time.time() if issued is None else float(issued)

    def may(self, ref, klass):
        """Schnelle Vorpruefung ohne Datenbank: Kennung ref ("note:12", "db:3", "row:7", "task:5", "tasks", "cal:x")
        fuer Klasse klass (read | own) erlaubt? Seiten nur, wenn genau diese ID in den Zielen (own) bzw. Ziele +
        Gelesenes (read) steht - Unterseiten prueft erst in_roots mit der Datenbank. Aufgaben/Kalender (K-A6): Bereich
        UND genau diese Kennung unter den Zielen (own: refs, read: read_refs). Nach aussen (out): in K-A nie."""
        if klass not in ("read", "own"):
            return False
        kind, _, v = str(ref).partition(":")
        if kind in ("note", "db", "row"):
            try:
                i = int(v)
            except ValueError:
                return False
            return i > 0 and i in (self.read_roots if klass == "read" else self.roots)
        area = {"task": "tasks", "tasks": "tasks", "cal": "calendar", "event": "calendar"}.get(kind)
        if not area or not self.has(("read:" if klass == "read" else "write:") + area):
            return False
        return str(ref) in (self.read_refs if klass == "read" else self.refs)


# --- Ratenbegrenzung (gleitendes Fenster je Minute, im Speicher) ---------------------------------------------------
_hits = {}
_lock = threading.Lock()


def _take(key, limit, now):
    """-> 0 (erlaubt, gezaehlt) oder Sekunden bis zum naechsten freien Platz."""
    h = [x for x in _hits.get(key, ()) if now - x < 60]
    if len(h) >= limit:
        _hits[key] = h
        return max(1, int(60 - (now - h[0])) + 1)
    h.append(now)
    _hits[key] = h
    return 0


def rate_check(tok, write):
    cf = conf()
    rate, wrate = max(1, int(cf.get("rate") or 120)), max(1, int(cf.get("rate_write") or 30))
    now = time.time()
    with _lock:
        if len(_hits) > 20000:
            _hits.clear()
        checks = [(("t", tok.id), rate), (("u", tok.uid), rate * 3)]
        if write:
            checks += [(("tw", tok.id), wrate), (("uw", tok.uid), wrate * 3)]
        # erst pruefen, dann zaehlen: eine abgelehnte Anfrage verbraucht nichts
        for key, lim in checks:
            h = [x for x in _hits.get(key, ()) if now - x < 60]
            if len(h) >= lim:
                return max(1, int(60 - (now - h[0])) + 1)
        for key, lim in checks:
            _take(key, lim, now)
    return 0


def _err(code, msg, status, headers=None):
    return JSONResponse({"error": msg, "code": code}, status_code=status, headers=headers)


def _unauth(msg=None):
    return _err("unauthorized", msg or t("API-Token fehlt oder ist ungültig."), 401, {"WWW-Authenticate": 'Bearer realm="saga"'})


def lookup(raw):
    """Klartext -> Tok oder (None, code). Prueft Widerruf, Ablauf, Konto und Admin-Schalter."""
    raw = (raw or "").strip()
    oauth = bool(OAUTH_RE.fullmatch(raw))
    if not oauth and not TOKEN_RE.fullmatch(raw):
        return None, "unauthorized"
    if oauth:
        cf = conf()
        if not (cf.get("oauth") and cf.get("mcp")):          # Admin hat OAuth bzw. MCP abgeschaltet: sofort ungueltig
            return None, "unauthorized"
    with _db() as c, c:
        r = c.execute("SELECT id, uid, name, prefix, scopes, roots, created, expires, revoked, last_used, grant_id FROM api_token "
                      "WHERE hash=?", (_tok_hash(raw),)).fetchone()
        if not r or r[8] is not None or bool(r[10]) != oauth:
            return None, "unauthorized"
        now = time.time()
        if r[7] is not None and r[7] <= now:
            return None, "expired"
        if not r[9] or now - r[9] > 60:                       # "zuletzt benutzt" grob mitfuehren
            if r[10]:       # erst oauth_grant, dann api_token - dieselbe Sperrreihenfolge wie saga/oauth.py (N5)
                c.execute("UPDATE oauth_grant SET last_used=? WHERE id=?", (now, r[10]))
            c.execute("UPDATE api_token SET last_used=? WHERE id=?", (now, r[0]))
    info = user_info(r[1])
    if info is None:
        return None, "unauthorized"
    if not allowed_for(info):
        return None, "disabled"
    return Tok(r[0], r[1], r[2], r[3], _json_load(r[4], []), roots_load(r[5]), r[7], grant_id=r[10]), None


def use_account_lang(uid):
    """Antworten einer Token-Anfrage (/api/v1, MCP, Webhooks) in der Sprache, die im Konto des Tokens eingestellt ist -
    wie im Web (Konto > Cookie > Server-Standard > Accept-Language). Die Middleware kennt nur Sitzungen; ein Token hat
    kein Cookie. Konto "automatisch": wie bisher (Server-Standard, Accept-Language). Gilt fuer den Rest der Anfrage
    (ContextVar; LangMiddleware setzt sie danach zurueck)."""
    try:
        lang = user_lang(uid)
    except Exception:  # noqa: BLE001 - Datenbank gerade weg: Sprache der Anfrage reicht
        return
    if lang:
        i18n.set_lang(lang)


NACH_ANMELDUNG = []      # fn(tok) nach erfolgreicher Anmeldung, noch im Kontext der Anfrage (saga.api_v1.schranken_setzen)


def authed(request, write=False, scope=None, oauth=False):
    """Bearer-Token der Anfrage -> (Tok, None) oder (None, Fehlerantwort 401/403/429). scope: noetiger Bereich.
    oauth=True (nur saga/mcp.py): auch Zugriffstoken verbundener Apps (sgo_) annehmen - sie sind an /mcp gebunden
    (RFC 8707), ueberall sonst 401 invalid_token (RT-42: nie /api/v1, Webhooks, /api/ai/jobs/*)."""
    hdr = request.headers.get("authorization") or ""
    if hdr.lower().startswith("bearer ") and len(hdr) <= 200:
        raw = hdr[7:]
    else:
        # Ausweich-Header fuer Clients, die "Authorization" selbst belegen: claude.ai-Connectoren ohne OAuth erlauben
        # nur freigegebene Header-Namen (X-API-Key). Gleicher Token, gleiche Pruefung; X-Saga-Token als Alias.
        raw = (request.headers.get("x-api-key") or request.headers.get("x-saga-token") or "").strip()
        if not raw or len(raw) > 193:
            return None, _unauth()
    tok, code = lookup(raw)
    if tok is not None:
        use_account_lang(tok.uid)
    if tok is not None and tok.grant_id and not oauth:
        return None, _err("invalid_token", t("Dieser Zugang gilt nur für den MCP-Server."), 401,
                          {"WWW-Authenticate": 'Bearer error="invalid_token"'})
    if tok is None:
        if code == "expired":
            return None, _err("expired", t("Der API-Token ist abgelaufen."), 401, {"WWW-Authenticate": 'Bearer error="invalid_token"'})
        if code == "disabled":
            return None, _err("api_disabled", t("Die API ist auf diesem Server für dein Konto nicht freigegeben."), 403)
        return None, _unauth()
    if scope and not tok.has(scope):
        return None, _err("insufficient_scope", t("Dem Token fehlt der Bereich „{s}“.", s=scope), 403,
                          {"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{scope}"'})
    wait = rate_check(tok, write)
    if wait:
        return None, _err("rate_limited", t("Zu viele Anfragen – bitte kurz warten."), 429, {"Retry-After": str(wait)})
    for fn in NACH_ANMELDUNG:              # 4220: Schranken fuer roots gelten ab hier fuer die ganze Anfrage
        fn(tok)
    mark_authed(request)
    return tok, None


# --- Rechte je Seite ------------------------------------------------------------------------------------------------
def _vorlagen_kette(c, owner, nid):
    """note_chain endet VOR Vorlagen (Teilen, Veroeffentlichen) - eine Eintrags-Vorlage liegt aber im Baum ihrer Datenbank:
    [nid] + Kette der Datenbank, sonst []. Geloeschte/archivierte Vorlagen und Vorlagen ohne Datenbank bleiben draussen."""
    r = c.execute("SELECT n.parent_id FROM note n JOIN note d ON d.id=n.parent_id AND d.uid=n.uid WHERE n.id=? AND n.uid=? "
                  "AND n.is_template<>0 AND n.deleted_at IS NULL AND n.archived IS NULL AND d.kind='database'",
                  (nid, owner)).fetchone()
    kette = note_chain(c, owner, r[0]) if r else []
    return [int(nid)] + kette if kette else []


def _vorlagen_zeile(c, owner, nid):
    """4269: Zeile einer Vorlagen-Datenbank (Eintrags-Vorlage, die selbst eine Datenbank ist) - [nid] + Kette der
    Vorlage, sonst []. Die Abfrage zeigt solche Zeilen; oeffnen darf ein Schluessel sie auch, aber nur lesend."""
    r = c.execute("SELECT d.id FROM note n JOIN note d ON d.id=n.parent_id AND d.uid=n.uid WHERE n.id=? AND n.uid=? "
                  "AND n.is_template=0 AND n.deleted_at IS NULL AND n.archived IS NULL AND d.kind='database' "
                  "AND d.is_template<>0", (nid, owner)).fetchone()
    kette = _vorlagen_kette(c, owner, r[0]) if r else []
    return [int(nid)] + kette if kette else []


def archiviert_in_roots(c, tok, owner, nid):
    """4269: gehoert die (archivierte) Seite zu den Seitenbaeumen des Schluessels? Wie in_roots(write, vorlage), aber das
    Archiv unterbricht die Kette nicht. Massgeblich ist, wo die Seite JETZT liegt; Geloeschtes und Vorlagen darueber
    unterbrechen weiterhin, eine Vorlage selbst zaehlt nur als Eintrags-Vorlage ihrer Datenbank."""
    rows = c.execute(
        "WITH RECURSIVE t(id, parent_id, weg, vorl, depth) AS ("
        " SELECT id, parent_id, deleted_at IS NOT NULL, is_template<>0, 0 FROM note WHERE id=? AND uid=?"
        " UNION ALL SELECT n.id, n.parent_id, n.deleted_at IS NOT NULL, n.is_template<>0, t.depth + 1"
        " FROM note n JOIN t ON n.id=t.parent_id WHERE n.uid=? AND t.depth < 64)"
        " SELECT t.id, t.weg, t.vorl, p.kind FROM t LEFT JOIN note p ON p.id=t.parent_id AND p.uid=? ORDER BY t.depth",
        (nid, owner, owner, owner)).fetchall()
    for tiefe, (i, weg, vorl, art) in enumerate(rows):
        if weg or (vorl and (tiefe or art != "database")):
            return False
        if i in (tok.roots or ()):
            return True
    return False


def in_roots(c, tok, owner, nid, write=False, vorlage=False):
    """Liegt Seite nid (von owner) in den roots des Tokens? roots None = ja; [] = nie (RT-27). Lesen (write=False)
    darf ein Token zusaetzlich in read_roots (saga.tools.JobTok: Ziel-Seiten + "Ich lese dafuer"); API-Tokens haben
    keine read_roots - fuer sie gilt beim Lesen und Schreiben dasselbe.
    vorlage=True (4256): Eintrags-Vorlagen zaehlen zum Baum ihrer Datenbank (Seite lesen/aendern, ihre Dateien) - Suche,
    Listen und Webhooks fragen ohne und bleiben wie bisher. Zeilen von Vorlagen-Datenbanken (4269) nur beim Lesen."""
    roots = tok.roots if write else getattr(tok, "read_roots", tok.roots)
    if roots is None:
        return True
    if not roots:
        return False
    chain = note_chain(c, owner, nid)
    if any(r in chain for r in roots):
        return True
    if not vorlage:
        return False
    # Zeile unter einer Vorlage: note_chain liefert nur [nid], die Kette der Vorlage kommt aus _vorlagen_zeile
    chain = _vorlagen_kette(c, owner, nid) or ([] if write else _vorlagen_zeile(c, owner, nid))
    return any(r in chain for r in roots)


def node_role(c, tok, nid, minimum="view", acc=None):
    """-> (eigentuemer, rolle, None) oder (None, None, Fehlerantwort). 404 ohne Zugriff bzw. ausserhalb der roots."""
    acc = acc or Access(c, tok.uid)
    try:
        nid = int(nid)
    except (TypeError, ValueError, OverflowError):
        return None, None, _err("not_found", "not found", 404)
    if not 0 < nid < 2 ** 63:
        return None, None, _err("not_found", "not found", 404)
    r = acc.role(nid)
    owner = acc.owner(nid) if r else None
    if not r or not in_roots(c, tok, owner, nid, RANK[minimum] > RANK["view"], vorlage=True):
        return None, None, _err("not_found", "not found", 404)
    if RANK[r] < RANK[minimum]:
        return owner, r, _err("forbidden", t("Dafür fehlt dir die Berechtigung."), 403)
    return owner, r, None


def visible_ids_filter(c, tok, owner, ids):
    """Teilmenge von ids (Seiten von owner) innerhalb der roots (Lesen)."""
    if getattr(tok, "read_roots", tok.roots) is None:
        return set(ids)
    return {i for i in ids if in_roots(c, tok, owner, i)}


# --- Konto-Einstellungen (Web) -----------------------------------------------------------------------------------
def _confirmed(request, uid):
    """Frische Bestaetigung (3509: 15 Minuten): lokale/LDAP-Konten ueber /api/account/security/confirm, SSO-Konten ueber
    eine frische Anmeldung (Knopf 'Neu anmelden': /login/sso?reauth=1)."""
    info = user_info(uid)
    if mfa.supported(info):
        return mfa.confirmed(request, mfa.ACTION_FRESH_SEC)
    return mfa.fresh(request, mfa.ACTION_FRESH_SEC)


def _need_confirm(uid):
    info = user_info(uid)
    return JSONResponse({"error": t("Zur Sicherheit bitte zuerst bestätigen."), "reauth": True, "sso": not mfa.supported(info)},
                        status_code=403, headers={"Cache-Control": "no-store"})


def _titles(c, uid, ids):
    acc = Access(c, uid)
    out = []
    for i in ids or []:
        r = acc.role(i)
        o = acc.owner(i) if r else None
        row = c.execute("SELECT title FROM note WHERE id=? AND uid=? AND deleted_at IS NULL", (i, o)).fetchone() if o else None
        out.append({"id": i, "title": (row[0] or t("Unbenannt")) if row else t("Seite ohne Zugriff"), "ok": bool(row)})
    return out


def list_tokens(uid):
    with _db() as c:
        rows = c.execute("SELECT id, name, prefix, scopes, roots, created, expires, last_used, revoked FROM api_token WHERE uid=? "
                         "AND grant_id IS NULL ORDER BY id", (uid,)).fetchall()
        now = time.time()
        out = [{"id": r[0], "name": r[1], "prefix": r[2], "scopes": _json_load(r[3], []),
                "roots": _titles(c, uid, roots_load(r[4])) if r[4] else None, "created": r[5], "expires": r[6],
                "last_used": r[7], "revoked": r[8], "expired": r[6] is not None and r[6] <= now} for r in rows]
    return out


@router.get("/api/account/api-tokens")
def api_tokens(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    cf = conf()
    info = user_info(uid)
    return JSONResponse({"enabled": allowed_for(info, cf), "tokens": list_tokens(uid), "scopes": list(SCOPES),
                         "max": int(cf.get("max_tokens") or 10), "max_days": int(cf.get("max_days") or 0),
                         "unlimited": bool(cf.get("unlimited")), "default_days": DEFAULT_DAYS,
                         "webhooks": bool(cf.get("webhooks")), "mcp": bool(cf.get("mcp")),
                         "oauth": bool(cf.get("mcp") and cf.get("oauth")),
                         "sso": not mfa.supported(info)}, headers={"Cache-Control": "no-store"})


def create_token(uid, b):
    """-> (antwort-dict, None) oder (None, fehlerantwort). Prueft Name, Bereiche, roots, Laufzeit und Hoechstzahl."""
    cf = conf()
    if not allowed_for(user_info(uid), cf):
        return None, _bad(t("Die API ist auf diesem Server für dein Konto nicht freigegeben."), 403)
    if mfa.setup_needed(uid):                       # Richtlinie verlangt einen zweiten Faktor (wie neue App-Anmeldungen)
        return None, _bad(t("Dein Admin verlangt einen zweiten Faktor – bitte richte zuerst im Browser unter „Anmeldung & Sicherheit“ einen Passkey oder eine Authenticator-App ein."), 403)
    name = re.sub(r"\s+", " ", clean_line(str(b.get("name") or ""))).strip()[:NAME_MAX]
    if not name:
        return None, _bad(t("Bitte einen Namen angeben."))
    try:
        scopes = norm_scopes(b.get("scopes"))
    except ValueError as ex:
        return None, _bad(str(ex))
    if "webhooks" in scopes and not cf.get("webhooks"):
        return None, _bad(t("Webhooks sind auf diesem Server abgeschaltet."))
    if "mcp" in scopes and not cf.get("mcp"):
        return None, _bad(t("Der MCP-Server ist auf diesem Server abgeschaltet."))
    days = b.get("days", DEFAULT_DAYS)
    max_days = int(cf.get("max_days") or 0)
    if days in (0, None, "never"):
        if not cf.get("unlimited"):
            return None, _bad(t("Unbegrenzte Tokens sind auf diesem Server nicht erlaubt."))
        expires = None
    else:
        try:
            days = int(days)
        except (TypeError, ValueError):
            return None, _bad(t("ungültige Angabe"))
        if days < 1 or (max_days and days > max_days) or days > 3650:
            return None, _bad(t("Laufzeit: 1 bis {n} Tage.", n=max_days or 3650))
        expires = time.time() + days * 86400
    roots = b.get("roots")
    with _db() as c, c:
        if roots not in (None, []):
            if not isinstance(roots, list) or len(roots) > ROOTS_MAX:
                return None, _bad(t("Höchstens {n} Seitenbäume.", n=ROOTS_MAX))
            acc, ok = Access(c, uid), []
            for x in roots:
                try:
                    i = int(x)
                except (TypeError, ValueError, OverflowError):
                    return None, _bad(t("ungültige Angabe"))
                if not 0 < i < 2 ** 63 or not acc.role(i):
                    return None, _bad(t("Seite {id} nicht gefunden.", id=i), 404)
                ok.append(i)
            roots = list(dict.fromkeys(ok))
        else:
            roots = None
        n = c.execute("SELECT COUNT(*) FROM api_token WHERE uid=? AND revoked IS NULL AND (expires IS NULL OR expires>?) "
                      "AND grant_id IS NULL", (uid, time.time())).fetchone()[0]
        mx = int(cf.get("max_tokens") or 10)
        if n >= mx:
            return None, _bad(t("Höchstens {n} Tokens je Konto.", n=mx), 409)
        tok = PREFIX + secrets.token_urlsafe(32)
        c.execute("DELETE FROM api_token WHERE uid=? AND (revoked IS NOT NULL OR expires<=?) AND COALESCE(revoked, expires) < ?",
                  (uid, time.time(), time.time() - 30 * 86400))               # alte widerrufene/abgelaufene aufraeumen
        cur = c.execute("INSERT INTO api_token (uid, name, hash, prefix, scopes, roots, created, expires) VALUES (?,?,?,?,?,?,?,?)",
                        (uid, name, _tok_hash(tok), tok[:12], json.dumps(scopes), json.dumps(roots) if roots else None, time.time(), expires))
    print(f"api: Token {cur.lastrowid} angelegt (Bereiche {','.join(scopes)})", flush=True)
    return {"id": cur.lastrowid, "name": name, "token": tok, "prefix": tok[:12], "scopes": scopes, "roots": roots, "expires": expires}, None


@router.post("/api/account/api-tokens")
async def api_token_add(request: Request):
    """Neuen Token anlegen (frische Bestaetigung noetig) - der Klartext steht NUR in dieser Antwort."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    b = await _body(request)
    if b is None:
        return _bad(t("ungültige Anfrage"))
    if not _confirmed(request, uid):
        return _need_confirm(uid)
    out, err = await run_in_threadpool(create_token, uid, b)
    return err if err is not None else JSONResponse(out, headers={"Cache-Control": "no-store"})


@router.delete("/api/account/api-tokens/{tid}")
def api_token_delete(tid: int, request: Request):
    """Widerrufen (sofort ungueltig). Webhooks, die ueber diesen Token angelegt wurden, werden abgeschaltet."""
    uid = _api_guard(request)
    if not uid:
        return _bad("unauthorized", 401)
    if not 0 < tid < 2 ** 63:
        return _bad("not found", 404)
    return JSONResponse({"ok": True}) if revoke(uid, tid) else _bad("not found", 404)


def revoke(uid, tid=None):
    """Einen (tid) bzw. alle Tokens eines Kontos widerrufen -> Anzahl. Alle: auch verbundene Apps (OAuth, Bugs-DB 2264) -
    Zugriffstoken sofort ungueltig, Refresh-Token verweigert."""
    now = time.time()
    with _db() as c, c:
        if tid is None:
            n = c.execute("UPDATE api_token SET revoked=? WHERE uid=? AND revoked IS NULL AND grant_id IS NULL", (now, uid)).rowcount
            n += c.execute("UPDATE oauth_grant SET revoked=?, why='revoked' WHERE uid=? AND revoked IS NULL", (now, uid)).rowcount
            c.execute("UPDATE api_token SET revoked=? WHERE uid=? AND revoked IS NULL", (now, uid))
            c.execute("UPDATE webhook SET active=0, last_error=? WHERE uid=? AND token_id IS NOT NULL AND active=1",
                      ("token revoked", uid))
        else:
            n = c.execute("UPDATE api_token SET revoked=? WHERE id=? AND uid=? AND revoked IS NULL AND grant_id IS NULL",
                          (now, tid, uid)).rowcount
            if n:
                c.execute("UPDATE webhook SET active=0, last_error=? WHERE uid=? AND token_id=? AND active=1", ("token revoked", uid, tid))
    return n


def counts(c, uid):
    """Fuer den Admin-Bereich: aktive Tokens und Webhooks eines Kontos."""
    now = time.time()
    return {"api_tokens": c.execute("SELECT COUNT(*) FROM api_token WHERE uid=? AND revoked IS NULL AND (expires IS NULL OR expires>?) "
                                    "AND grant_id IS NULL", (uid, now)).fetchone()[0],
            "oauth_apps": c.execute("SELECT COUNT(*) FROM oauth_grant g WHERE uid=? AND revoked IS NULL AND (expires IS NULL OR expires>?) "
                                    "AND EXISTS (SELECT 1 FROM oauth_refresh r WHERE r.grant_id = g.id AND r.used IS NULL)", (uid, now)).fetchone()[0],
            "webhooks": c.execute("SELECT COUNT(*) FROM webhook WHERE uid=? AND active=1", (uid,)).fetchone()[0]}
