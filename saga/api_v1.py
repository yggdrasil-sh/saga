"""Oeffentliche API /api/v1 (2.5, Paket 1 E5; Konzept P1-E5): duenne, versionierte Schicht ueber den internen Funktionen.

Anmeldung NUR mit API-Token (Authorization: Bearer sga_..., saga.apitok) - keine Sitzung, kein X-Saga, kein CORS.
Rechte = Bereich des Tokens (read:/write: pages, db, tasks, files, comments) UND optionale Seitenbaeume (roots) UND die
normale Rolle des Kontos (sharing.Access). Seiten ausserhalb der roots bzw. ohne Zugriff: 404 (wie nicht vorhanden).
Personen erscheinen nur als Handle ("~...") bzw. Prinzipal ("@name@host") mit Anzeigename - nie als Anmeldename.
Inhalte: Editor.js-Bloecke oder Markdown (lesen: page_tools.blocks_to_md, schreiben: md2blocks + pages.clean_blocks).
Fehler: {"error": text, "code": kurz} mit passendem Status. Doku: docs/API.md.

Die Funktionen unten (search, page_read, page_create, ...) nehmen (tok, ...) und liefern (status, dict) - saga.mcp ruft
dieselben auf, damit API und MCP-Server dieselben Regeln haben."""
import base64
import contextlib
from collections import Counter
import copy
import hashlib
import json
import os
import re
import time
from contextvars import ContextVar

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

import db
from db import connect as _db
from saga import apitok, md2blocks, page_widgets, synced
from saga.apitok import archiviert_in_roots, authed, in_roots, node_role
from saga.core import BASE_URL, REQUEST_MAX, _bad, _body, _json_load, local_ref, t, user_error
from saga.notes import (_FILE_URL, FILE_MAX, FILES_DIR, dateien_begrenzt, note_chain, setze_dateigrenze, setze_zeilengrenze,
                        zeilen_begrenzt)
from saga.sharing import Access

router = APIRouter()

# Markdown-Eingabe (Zeichen; /api/v1 und MCP). 2.5 Security-Fix: 100 000 statt 400 000. Eine Seite darf als Block-JSON
# hoechstens NOTE_BLOCKS_MAX = 200 000 Zeichen haben; aus Markdown wird JSON nie kuerzer (Block-Huellen, Escapes), alles
# ueber 200 000 scheiterte also ohnehin mit 413 - erst nach dem Parsen. Groessere Seiten entstehen per append_markdown in
# Teilen. Der Parser ist linear (md2blocks); die Grenze haelt die Rechenzeit je Schreibzugriff klein (schlechteste
# gemessene Eingaben mit 100 000 Zeichen < 0,2 s, normale ~ 0,03 s).
MD_MAX = 100_000
LIMIT_DEFAULT, LIMIT_MAX = 50, 100
OUT_MD_MAX = 100_000             # Markdown-Ausgabe fuer MCP (Kuerzung mit Hinweis), API liefert alles
_PAGE_LINK = re.compile(r"^(?:(?:https?://[^/]+)?/notes#|page:|saga:)([1-9][0-9]{0,17})$")
_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict", 413: "too_large",
          415: "unsupported", 423: "locked", 429: "rate_limited", 507: "quota"}


class Fail(Exception):
    """Fehler mit Status - von API und MCP gleich behandelt."""

    def __init__(self, status, msg, code=None, extra=None):
        super().__init__(msg)
        self.status, self.msg, self.code = status, msg, code or _CODES.get(status, "error")
        self.extra = extra or {}                 # z. B. {"candidates": [...]} - Nutzerinhalt (MCP: im Daten-Rahmen)


def _resp(status, data):
    return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})


def _relay(r):
    """Antwort einer internen Funktion (JSONResponse) -> dict oder Fail."""
    try:
        d = json.loads(r.body)
    except (ValueError, AttributeError):
        d = {}
    if r.status_code >= 400:
        msg = d.get("error") if isinstance(d, dict) else None
        raise Fail(r.status_code, msg if isinstance(msg, str) and msg else "error")
    return d


def _guard(c, tok, nid, minimum="view"):
    owner, role, err = node_role(c, tok, nid, minimum)
    if err is not None:
        raise Fail(err.status_code, json.loads(err.body).get("error") or "error")
    return owner, role


def _guard_weg(c, tok, nid):
    """Archivieren und Loeschen schreiben, obwohl schon Leserecht am Knoten genuegt (Eigentum prueft note_archive bzw.
    note_trash): die Seite muss zusaetzlich zum SCHREIBEN in den roots liegen (4269: Zeilen von Vorlagen-Datenbanken
    sind nur lesbar)."""
    owner, _ = _guard(c, tok, nid, "view")
    if tok.roots is not None and not in_roots(c, tok, owner, int(nid), write=True, vorlage=True):
        raise Fail(404, "not found")


def _who(p, uid):
    """sharing.person(...) -> {handle, name} (eigenes Konto ebenfalls als Handle)."""
    if not p:
        return None
    h = p.get("username")
    if p.get("me"):
        h = local_ref(uid)
    return {"handle": h, "name": p.get("name") or ""}


# --- Markdown <-> Bloecke ----------------------------------------------------------------------------------------
def md_to_blocks(md, files=None):
    """Markdown -> Editor.js-Bloecke. Seitenverweise: [Text](/notes#123), [Text](page:123) oder Saga-Adresse.
    files (MdFiles, 2.6 Bugs-DB 2569): Bilder/Dateien aus dem Dateispeicher und data:-Bilder - ohne bleibt alles Text."""
    if not isinstance(md, str):
        raise Fail(400, t("ungültige Angabe"))
    if len(md) > MD_MAX:
        raise Fail(413, t("Seite zu groß"))

    if files is not None:
        files.vorab(md)

    def resolve(target, wiki):
        m = _PAGE_LINK.match((target or "").strip())
        if m and not wiki:
            return ("page", m.group(1))
        return files.resolve(target) if files is not None and not wiki else None

    def report(code, **p):
        if files is not None and code == "ext_image":
            files.note("ext_image")
    try:
        return md2blocks.parse(md, md2blocks.Ctx(resolve, report))
    except RecursionError:                       # Sicherheitsnetz (Tiefen sind in md2blocks begrenzt)
        raise Fail(400, t("zu tief verschachtelt"))


# --- Bilder: upload_image und Bilder im Markdown (2.6, Bugs-DB 2569) ---------------------------------------------
# Groesse hoechstens wie beim Web-Upload (FILE_MAX) und so, dass Base64 samt JSON-Huelle in eine Anfrage passt
# (REQUEST_MAX: BodyLimit in app.py gilt auch fuer /mcp und /api/v1) - nie mehr als im Web. Nur Bilder, die Saga
# anzeigt (am Inhalt erkannt wie files._sniff_image), kein SVG (Skript im Bild).
IMAGE_MAX = min(FILE_MAX, (REQUEST_MAX - 64 * 1024) * 3 // 4)
IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
MD_FILES_MAX = 200               # verschiedene /files/-Verweise je Markdown (je eine Rechte-Abfrage)
MD_DATA_MAX = 50                 # data:-Bilder je Markdown
_FID = re.compile(r"[0-9a-f]{24}")
_FILE_PATH = re.compile(r"/files/([0-9a-f]{24})(?:\?[\w=&.-]{0,40})?")


def file_ref(v, bare=True):
    """Datei-ID (nur mit bare), "/files/<id>" (auch "files/<id>", mit ?w=...) oder die volle Adresse dieses Servers
    -> ID, sonst None."""
    if not isinstance(v, str) or len(v) > 300:
        return None
    v = v.strip()
    if _FID.fullmatch(v):
        return v if bare else None
    base = BASE_URL.rstrip("/")
    if v.lower().startswith(("http://", "https://")):
        if not v.lower().startswith(base.lower() + "/"):
            return None
        v = v[len(base):]
    elif not v.startswith("/"):
        v = "/" + v
    m = _FILE_PATH.fullmatch(v)
    return m.group(1) if m else None


def image_in(mime, raw):
    """Bild aus Base64 pruefen -> (bytes, mime). Typ nur aus IMAGE_TYPES, Inhalt (Magic Bytes) muss dazu passen - der
    Angabe allein wird nicht geglaubt. Fail 415 (Typ, code unsupported_type | Inhalt, code not_image), 413, 400."""
    from saga.files import _sniff_image
    m = _mime_norm(mime)
    if m not in IMAGE_TYPES:
        raise Fail(415, t("Nur Bilder als PNG, JPEG, WebP oder GIF (kein SVG)."), "unsupported_type")
    if not isinstance(raw, str) or not raw.strip():
        raise Fail(400, t("Bilddaten fehlen (Base64)."))
    s = re.sub(r"\s+", "", raw)
    if len(s) > (IMAGE_MAX + 2) // 3 * 4:
        raise Fail(413, t("Bild zu groß (max. {n} KB)", n=IMAGE_MAX // 1024))
    try:
        data = base64.b64decode(s, validate=True)
    except ValueError:                           # binascii.Error
        raise Fail(400, t("Bilddaten sind kein gültiges Base64."))
    if not data:
        raise Fail(400, t("leere Datei"))
    if len(data) > IMAGE_MAX:
        raise Fail(413, t("Bild zu groß (max. {n} KB)", n=IMAGE_MAX // 1024))
    if _sniff_image(data[:16]) != m:
        raise Fail(415, t("Der Inhalt ist kein Bild vom Typ {mime}.", mime=m), "not_image")
    return data, m


def _store_image(owner, name, data, mime):
    """Wie der Web-Upload (files.store_upload: Kontingent des Eigentuemers, gleiche Ablage) -> Datei-dict."""
    from saga.files import store_upload
    name = re.sub(r"[\x00-\x1f/\\\\]", "_", os.path.basename(name if isinstance(name, str) else ""))[:120].strip()
    ext = IMAGE_TYPES[mime]
    if not name:
        name = "bild." + ext
    elif "." not in name:
        name += "." + ext
    out, err = store_upload(owner, name, data, mime)
    if err is not None:
        d = json.loads(err.body)
        raise Fail(err.status_code, d.get("error") or "error")
    return out["file"]


def image_upload(tok, b):
    """MCP upload_image: Bild (Base64) in den Dateispeicher. page_id: Datei gehoert dem Eigentuemer dieser Seite (Rolle
    'edit', wie POST /api/v1/files?page=); mit roots ist page_id Pflicht. -> {url, name, size}. Bereich write:files
    prueft der Aufrufer (Werkzeug-Bereich)."""
    owner = tok.uid
    page = b.get("page_id")
    if page is None and tok.roots is not None:
        raise Fail(403, t("Dieser Token darf nur in freigegebenen Seitenbäumen hochladen – bitte page_id angeben."))
    if page is not None:
        if isinstance(page, bool) or not isinstance(page, (int, str)):
            raise Fail(400, t("ungültige Angabe"))
        with _db() as c:
            owner, _ = _guard(c, tok, int(page), "edit")
    raw, mime = b.get("data"), b.get("mime")
    if isinstance(raw, str) and raw[:5].lower() == "data:":       # auch als data:-Adresse; Typ muss zur Angabe passen
        dm, raw = _data_url(raw)
        if mime is None:
            mime = dm
        elif dm != _mime_norm(mime):
            raise Fail(400, t("Der Typ in der data:-Adresse passt nicht zu mime."))
    data, mime = image_in(mime, raw)
    f = _store_image(owner, b.get("filename"), data, mime)
    return 201, {"url": f["url"], "name": f["name"], "size": f["size"], "mime": mime}


def _mime_norm(m):
    m = m.strip().lower() if isinstance(m, str) else ""
    return "image/jpeg" if m in ("image/jpg", "image/pjpeg") else m


def _data_url(v):
    """'data:<typ>[;...];base64,<daten>' -> (typ, base64-text | None ohne ;base64)."""
    head, sep, rest = v[5:].partition(",")
    parts = [x.strip().lower() for x in head.split(";")]
    return _mime_norm(parts[0]), (rest if sep and parts[-1] == "base64" else None)


class MdFiles:
    """Bilder im Markdown von /api/v1 und MCP (2.6, Bugs-DB 2569). ![Alt](/files/<id>) (auch files/<id> und die
    Adresse dieses Servers, wie get_page sie liefert) wird ein Bild-/Datei-Block, wenn der Token die Datei sehen darf
    (auf einer sichtbaren Seite wie get_image; mit read:/write:files auch eigene ohne roots oder noch an keiner Seite,
    z. B. frisch hochgeladen) und sie
    dem Eigentuemer der Zielseite gehoert (sonst lehnt notes._check_file_refs ab). data:image/...;base64 wird wie
    upload_image hochgeladen (Bereich write:files, gleiche Pruefung und Grenzen, Kontingent des Eigentuemers).
    Was nicht geht, bleibt wie bisher Alternativtext - mit Hinweis (hints) statt still. Externe Bilder laedt Saga nie
    (SSRF): sie bleiben Links, ebenfalls mit Hinweis."""

    def __init__(self, tok, owner):
        self.tok, self.owner = tok, owner
        self.geprueft, self.erlaubt = set(), set()
        self.files, self.data, self.counts = {}, {}, {}

    def note(self, code):
        self.counts[code] = self.counts.get(code, 0) + 1

    def resolve(self, target):
        v = (target or "").strip()
        if v[:5].lower() == "data:":
            return self._data(v)
        fid = file_ref(v, bare=False)
        return self._file(fid) if fid else None

    def _file(self, fid):
        from saga.files import file_pages
        if fid in self.files:
            return self.files[fid]
        if len(self.files) >= MD_FILES_MAX:
            self.note("file_many")
            return None
        tok, out = self.tok, None
        # Dateien ohne sichtbare Seite nur mit einem Datei-Bereich (wie image_get: sonst liesse sich eine bekannte eigene
        # Datei mit nur read/write:pages einbetten und per get_image lesen)
        fs = tok.has("read:files") or tok.has("write:files")
        with _db() as c:
            r = c.execute("SELECT name, is_image, uid FROM file WHERE id=?", (fid,)).fetchone()
            if tok.roots is not None:            # 4220: dieselbe Regel wie beim Speichern
                if fid not in self.geprueft:
                    self._pruefen(c, {fid})
                seen = bool(r) and fid in self.erlaubt
            else:
                seen = bool(r) and (file_seen(c, tok, r[2], fid) or fs and (
                    r[2] == tok.uid or (r[2] == self.owner and not file_pages(c, r[2], fid))))
        if not seen or not os.path.isfile(os.path.join(FILES_DIR, fid)):
            self.note("file_unknown")
        elif r[2] != self.owner:
            self.note("file_owner")
        else:
            out = ("file", f"/files/{fid}", r[0], bool(r[1]))
        self.files[fid] = out
        return out

    def vorab(self, md):
        """4220: alle Datei-Adressen des Markdowns auf einmal pruefen - je Bild liefe die Suche ueber alle Seiten."""
        if self.tok.roots is None:
            return
        neu = set(_FILE_URL.findall(md)) - self.geprueft
        if neu:
            with _db() as c:
                self._pruefen(c, neu)

    def _pruefen(self, c, fids):
        self.geprueft |= fids
        self.erlaubt |= datei_erlaubte(c, self.tok, self.owner, fids)

    def _data(self, v):
        key = hashlib.sha256(v.encode("utf-8", "replace")).hexdigest()
        if key in self.data:
            return self.data[key]
        out = None
        if len(self.data) >= MD_DATA_MAX:
            self.note("data_many")
            return None
        mime, raw = _data_url(v)
        if not self.tok.has("write:files"):
            self.note("data_scope")
        else:
            try:
                data, mime = image_in(mime, raw)
                f = _store_image(self.owner, "", data, mime)
                out = ("file", f["url"], f["name"], True)
            except Fail as f:
                self.note({413: "data_big", 507: "data_quota"}.get(f.status)
                          or ("data_type" if f.code == "unsupported_type" else "data_bad"))
        self.data[key] = out
        return out

    def hints(self):
        """Hinweise fuer die Antwort (Reihenfolge des ersten Auftretens, je Art mit Anzahl)."""
        up = t("Bild mit upload_image hochladen und als ![Alt](/files/<id>) einfügen.")
        alt = t("Nur der Alternativtext bleibt.")
        txt = {
            "ext_image": t("Externe Bilder werden nicht übernommen (bleiben Links) – Saga lädt keine Bilder aus dem Netz.")
            + " " + up,
            "file_unknown": t("Bild/Datei unbekannt oder nicht zugänglich.") + " " + alt,
            "file_owner": t("Die Datei gehört nicht dem Eigentümer der Seite.") + " " + alt + " "
            + t("Mit upload_image und page_id hochladen."),
            "file_many": t("Zu viele Datei-Verweise in einem Aufruf (höchstens {n}).", n=MD_FILES_MAX) + " " + alt,
            "data_scope": t("Eingebettetes Bild (data:) nicht übernommen – dem Token fehlt der Bereich „{s}“.",
                            s="write:files"),
            "data_type": t("Eingebettetes Bild nicht übernommen – nur PNG, JPEG, WebP oder GIF (kein SVG)."),
            "data_bad": t("Eingebettetes Bild ungültig (Base64 oder Inhalt passt nicht zum Typ).") + " " + alt,
            "data_big": t("Eingebettetes Bild zu groß für einen Aufruf.") + " " + alt + " " + up,
            "data_quota": t("Speicherplatz voll – eingebettetes Bild nicht übernommen."),
            "data_many": t("Zu viele eingebettete Bilder in einem Aufruf (höchstens {n}).", n=MD_DATA_MAX)
            + " " + alt + " " + up,
        }
        return [txt[k] + (f" ({n}×)" if n > 1 else "") for k, n in self.counts.items()]


def blocks_to_markdown(blocks):
    from saga.page_tools import blocks_to_md
    return blocks_to_md(blocks or [], lambda h: BASE_URL + h if h.startswith("/") else h)


def md_vorab(tok, owner, md):
    """(MdFiles, Bloecke): Markdown samt data:-Bildern umwandeln, BEVOR eine gemeinsame Transaktion (ganz) beginnt - eine
    gespeicherte Datei behaelt so ihre file-Zeile, auch wenn danach etwas scheitert (Kontingent, files_gc)."""
    files = MdFiles(tok, owner)
    return files, md_to_blocks(md, files)


def _body_in(b, files=None, fertig=None):
    """Inhalt aus der Anfrage: markdown (Text) oder blocks (Liste) -> JSON-Text fuer pages oder None."""
    if b.get("markdown") is not None:
        return json.dumps({"blocks": md_to_blocks(b["markdown"], files) if fertig is None else fertig}, ensure_ascii=False)
    if b.get("blocks") is not None:
        if not isinstance(b["blocks"], list):
            raise Fail(400, t("ungültige Angabe"))
        return json.dumps({"blocks": b["blocks"]}, ensure_ascii=False)
    return None


# --- Seiten ------------------------------------------------------------------------------------------------------
def me(tok):
    from saga.core import user_info
    info = user_info(tok.uid) or {}
    return 200, {"handle": local_ref(tok.uid), "name": info.get("name") or "", "token": {"id": tok.id, "name": tok.name, "prefix": tok.prefix},
                 "scopes": sorted(tok.scopes), "roots": tok.roots, "expires": tok.expires}


def _parent_sichtbar(c, tok, owner, pid):
    """parent_id nur, wenn die Elternseite fuer den Schluessel lesbar ist (roots); sonst None - nicht einmal die ID (3479)."""
    if pid is None or in_roots(c, tok, owner, pid):
        return pid
    return None


def search(tok, q, limit=LIMIT_DEFAULT):
    from saga.pages import _note_search
    q = str(q or "").strip().lower()[:100]
    if not q:
        return 200, {"results": []}
    hits = _note_search(tok.uid, q, "")
    out = []
    with _db() as c:
        acc = Access(c, tok.uid)
        for h in hits:
            owner = acc.owner(h["id"])
            if not owner or not in_roots(c, tok, owner, h["id"]):
                continue
            e = {"id": h["id"], "title": h.get("title") or "", "icon": h.get("icon") or "", "kind": h.get("kind"),
                 "parent_id": _parent_sichtbar(c, tok, owner, h.get("parent_id")), "updated": h.get("updated"),
                 "snippet": h.get("snippet") or "", "role": h.get("role") or "owner"}
            if "archived" in h:                         # nur wenn _note_search es liefert (3479)
                e["archived"] = bool(h["archived"])
            out.append(e)
            if len(out) >= limit:
                break
    return 200, {"results": out}


def page_read(tok, nid, fmt="blocks", mask=True):
    from saga.pages import note_get
    with _db() as c:
        owner, role = _guard(c, tok, nid, "view")
    d = _relay(note_get(tok.uid, int(nid)))
    out = {k: d.get(k) for k in ("id", "title", "icon", "kind", "parent_id", "updated", "created", "rev", "tags", "archived", "locked")}
    out["role"] = role
    if _parent_db(nid) is not None:                     # Bugs-DB 2351: Eigenschafts-Revision einer Datenbank-Zeile (rev bleibt Inhalt/Titel)
        out["props_rev"] = props_rev_of(nid)
    out["owner"] = _who(d.get("owner"), tok.uid)
    out["updated_by"] = _who(d.get("updated_by"), tok.uid)
    if out["parent_id"] is not None:
        with _db() as c:
            out["parent_id"] = _parent_sichtbar(c, tok, owner, out["parent_id"])   # ausserhalb der freigegebenen Baeume: nicht einmal die ID
    if d.get("schema") is not None:
        out["schema"] = schema_out(d["schema"], tok)
    if d.get("props"):
        out["properties"] = d["props"]
        par = _parent_db(nid) if tok.roots is not None else None
        if par is not None:
            with _db() as c:
                po = Access(c, tok.uid).owner(par)
                hide = hidden_props(c, tok, po, _schema_of(c, po, par), par) if po else set()
            out["properties"] = {k: v for k, v in d["props"].items() if k not in hide}
        if d.get("people"):
            out["people"] = d["people"]
    elif d.get("people"):                       # 2.5 (P6-5): Erwaehnungen im Inhalt (Handles) -> Anzeigenamen
        out["people"] = d["people"]
    blocks = []
    if d.get("format") == "blocks":
        blocks = _json_load(d.get("body"), {}).get("blocks") or []
        if tok.roots is not None and '"synced"' in (d.get("body") or ""):
            with _db() as c:
                _synced_roots(c, tok, blocks)
    elif d.get("body"):
        blocks = [{"type": "paragraph", "data": {"text": d["body"]}}]
    if fmt in ("markdown", "both"):
        out["markdown"] = blocks_to_markdown(blocks)
    if fmt != "markdown":
        if mask and _roots_lim(tok):            # 3480: Widget-cfg (db/dbs) ausserhalb der roots -> null
            with _db() as c:
                mask_blocks(c, tok, blocks)
        out["blocks"] = blocks                  # both (MCP get_page mit blocks: true): fuer die Gliederung
    if out.get("people") and tok.roots is not None:     # nur Personen aus dem, was der Schluessel sieht
        from saga import mentions
        sichtbar = set(mentions.refs_in(json.dumps({"blocks": blocks}, ensure_ascii=False), "blocks"))
        werte = json.dumps(out.get("properties") or {}, ensure_ascii=False)
        out["people"] = {k: v for k, v in out["people"].items() if k in sichtbar or json.dumps(k, ensure_ascii=False) in werte}
        if not out["people"]:
            del out["people"]
    return 200, out


def _synced_roots(c, tok, blocks):
    """2.5 (P6-6): Token mit roots - Kopien synchronisierter Bloecke, deren Original ausserhalb der freigegebenen Baeume
    liegt, nur als Platzhalter (wie ohne Zugriff: kein Inhalt, keine Seiten-ID)."""
    from saga.notes import MAX_NEST_GELESEN, _iter_blocks
    acc = Access(c, tok.uid)
    for b in _iter_blocks(blocks, grenze=MAX_NEST_GELESEN):
        d = b.get("data") if b.get("type") == "synced" else None
        src = d.get("src") if isinstance(d, dict) and isinstance(d.get("src"), dict) else None
        if src is None or src.get("original") or src.get("note") is None:
            continue
        own = acc.owner(src["note"])
        if not own or not in_roots(c, tok, own, src["note"]):
            b["data"] = {"sid": d.get("sid"), "src": {"noaccess": True}}


def page_create(tok, b):
    from saga.pages import _Reply, _note_update, note_create, note_trash
    parent = b.get("parent_id")
    if parent is None and tok.roots is not None:          # 2.6 (RT-27): auch roots=[] (Auftrag ohne Ziel)
        raise Fail(403, t("Dieser Token darf nur in freigegebenen Seitenbäumen anlegen – bitte parent_id angeben."))
    owner = tok.uid
    if parent is not None:
        with _db() as c:
            owner, _ = _guard(c, tok, parent, "edit")
            if tok.roots is not None and not in_roots(c, tok, owner, int(parent), write=True):    # unter Vorlagen nichts anlegen
                raise Fail(404, "not found")
            if not tok.has("write:db") and c.execute("SELECT 1 FROM note WHERE id=? AND kind='database'", (int(parent),)).fetchone():
                raise Fail(403, t("Dem Token fehlt der Bereich „{s}“.", s="write:db"), "insufficient_scope")
    if b.get("properties") is not None and not tok.has("write:db"):
        raise Fail(403, t("Dem Token fehlt der Bereich „{s}“.", s="write:db"), "insufficient_scope")
    files = MdFiles(tok, owner)                         # 2.6 (Bugs-DB 2569): Bilder im Markdown
    body = _body_in(b, files)                           # vorher pruefen: kaputtes Markdown legt keine leere Seite an
    if isinstance(b.get("blocks"), list):
        quellen_zaehlen(b["blocks"])
    if isinstance(b.get("blocks"), list) and _roots_lim(tok):      # 3629: auch beim Anlegen keine Datenbank-IDs ausserhalb der roots
        with _db() as c:
            typen_pruefen(b["blocks"])
            ziele_pruefen(c, tok, [], b["blocks"])
    req = {k: b[k] for k in ("title", "icon", "tags") if k in b}
    req["parent_id"] = parent
    if b.get("kind") == "database":
        req["kind"] = "database"
    if b.get("link") is False:                          # 2.5 (Bug 2151): kein Verweis am Ende der Elternseite
        req["link"] = False
    if b.get("properties") is not None:
        req["props"] = props_in(tok, parent, b["properties"])
    with ganz(tok):
        d = _relay(note_create(tok.uid, req, "api"))
        nid = d["id"]
        if body is not None:
            try:
                _relay(_note_update(tok.uid, nid, {"body": body, "format": "blocks"}, "api"))
            except (_Reply, Fail) as ex:
                if tok.roots is None:                   # halbe Seite nicht stehen lassen (mit roots: ganz(tok) rollt zurueck)
                    note_trash(tok.uid, nid, "api")
                if isinstance(ex, Fail):
                    raise
                _relay(ex.resp)
    out = {"id": nid, "updated": d.get("updated")}
    if files.hints():
        out["notes"] = files.hints()
    return 201, out


def page_update(tok, nid, b, keep_version=False, md=None):
    """keep_version (Bugs-DB 2742): bisherigen Inhalt immer als Version sichern (pages._note_update).
    md: md_vorab(...) fuer b.markdown bzw. b.append_markdown (Aufrufer, die in ganz() schreiben)."""
    from saga.pages import _Reply, _note_update, note_get
    with _db() as c:
        owner, role = _guard(c, tok, nid, "edit")
    req = {k: b[k] for k in ("title", "icon", "tags", "rev") if k in b}
    files = md[0] if md else MdFiles(tok, owner)        # 2.6 (Bugs-DB 2569): Bilder im Markdown
    if isinstance(b.get("blocks"), list):
        quellen_zaehlen(b["blocks"])
    if isinstance(b.get("blocks"), list) and _roots_lim(tok):     # 3480: gelesene Widget-cfg (db: null) nicht zurueckschreiben
        cur0 = _relay(note_get(tok.uid, int(nid)))
        alt = _json_load(cur0.get("body"), {}).get("blocks") or [] if cur0.get("format") == "blocks" else []
        with _db() as c:
            typen_pruefen(b["blocks"])
            quellen_pruefen(c, tok, b["blocks"])        # 3645: selbst gesendete Widget-Quellen (vor dem Ergaenzen und vor rev)
            # veraltete rev: 409 vor den uebrigen Pruefungen (4219: eine inzwischen im Web entfernte Kopie gaebe sonst 403,
            # und der Client laese nie neu) - fuer jeden Inhalt gleich
            if type(b.get("rev")) is int and b["rev"] != cur0.get("rev"):
                raise Fail(409, conflict_msg(tok, nid, c))
            restore_blocks(c, tok, alt, b["blocks"])
            ziele_pruefen(c, tok, alt, b["blocks"])     # 3629: neue/geaenderte Datenbank-IDs muessen in den roots liegen (vor dem Speichern)
    body = _body_in(b, files, md[1] if md else None)
    if b.get("append_markdown") is not None:
        cur = _relay(note_get(tok.uid, int(nid)))
        if cur.get("format") != "blocks":
            raise Fail(400, t("ungültige Angabe"))
        from saga import blockedit
        blocks = _json_load(cur.get("body"), {}).get("blocks") or []
        blockedit.strip_view(blocks)            # 4283: eingesetzte Kopien gehoeren nicht in die Eingabe (wie blocks_edit)
        blocks += md[1] if md else md_to_blocks(b["append_markdown"], files)
        body = json.dumps({"blocks": blocks}, ensure_ascii=False)
        req.setdefault("rev", cur.get("rev"))           # dazwischen geaendert -> 409 statt still ueberschreiben
    if body is not None:
        req.update(body=body, format="blocks")
    if b.get("properties") is not None:
        if not tok.has("write:db"):                     # Eigenschaften sind Datenbank-Werte (write:pages reicht nicht)
            raise Fail(403, t("Dem Token fehlt der Bereich „{s}“.", s="write:db"), "insufficient_scope")
        par = _parent_db(nid)
        req["props"] = props_in(tok, par, b["properties"])
    if not req or set(req) == {"rev"}:
        raise Fail(400, t("nichts zu ändern"))
    try:
        d = _relay(_note_update(tok.uid, int(nid), req, "api", keep_version=keep_version))
    except _Reply as r:
        _relay(r.resp)
    out = {"ok": True, "rev": d.get("rev"), "updated": d.get("updated")}
    if d.get("props_rev") is not None:                      # Bugs-DB 2351: Stand der Eigenschaften nach diesem Schreiben
        out["props_rev"] = d["props_rev"]
    if tok.roots is not None and isinstance(b.get("blocks"), list):      # 4219: abgelehntes Durchschreiben nicht still
        abgelehnt = {s: r for s, r in (d.get("synced") or {}).items() if r == "denied"}
        if abgelehnt:
            out["synced"] = abgelehnt
    if d.get("calc") and tok.roots is None:                 # roots: berechnete Werte koennten fremde Seitenbaeume zeigen
        out["calc"] = d["calc"]
    if files.hints():
        out["notes"] = files.hints()
    return 200, out


def page_delete(tok, nid):
    from saga.pages import note_trash
    with _db() as c:
        _guard_weg(c, tok, nid)
    d = _relay(note_trash(tok.uid, int(nid), "api"))
    return 200, {"ok": True, "trashed": d.get("deleted", 0)}


def props_rev_of(nid):
    """Bugs-DB 2351: Eigenschafts-Revision (props_rev) einer Zeile; steigt nur bei geaenderten Eigenschaften (rev bleibt)."""
    with _db() as c:
        r = c.execute("SELECT props_rev FROM note WHERE id=? AND deleted_at IS NULL", (int(nid),)).fetchone()
    return r[0] if r else None


def page_rev(tok, nid, c=None):
    """Aktuelle Revision (fuer verstaendliche Konflikt-Meldungen)."""
    with _db() if c is None else contextlib.nullcontext(c) as c:
        _guard(c, tok, nid, "view")
        r = c.execute("SELECT rev FROM note WHERE id=? AND deleted_at IS NULL", (int(nid),)).fetchone()
    return r[0] if r else None


def conflict_msg(tok, nid, c=None):
    return t("Seite wurde inzwischen geändert (rev {rev}) – bitte neu lesen (get_page) und erneut versuchen.", rev=page_rev(tok, nid, c))


def blocks_edit(tok, nid, fn, rev=None, keep_version=False, own_rev=None):
    """2.5 (MCP 2023): Bloecke einer Seite gezielt aendern. fn(blocks) aendert die Liste in place (saga.blockedit) und
    liefert ein Ergebnis-dict. Gelesen und geschrieben wird wie im Web (note_get/_note_update, Ursprung "api") mit der
    gelesenen bzw. mitgegebenen Revision - dazwischen geaendert -> 409, nie still ueberschreiben. Kopien synchronisierter
    Bloecke schreiben nicht ins Original durch (ohne Faehigkeit sync1). keep_version/own_rev: wie pages._note_update
    (Bugs-DB 2742)."""
    from saga import blockedit
    from saga.pages import CLIENT_CAPS, _Reply, _note_update, note_get
    with _db() as c:
        _guard(c, tok, nid, "edit")
    cur = _relay(note_get(tok.uid, int(nid)))
    if cur.get("locked"):
        raise Fail(423, t("Seite ist gesperrt – erst entsperren"))
    if cur.get("format") != "blocks":
        raise Fail(400, t("Diese Seite ist eine Text-Notiz – nur der ganze Inhalt lässt sich ersetzen (replace_page_content)."))
    if rev is not None:
        try:
            rev = int(rev)
        except (TypeError, ValueError, OverflowError):
            raise Fail(400, t("ungültige Revision"))
        if rev != cur.get("rev"):
            raise Fail(409, conflict_msg(tok, nid))
    blocks = _json_load(cur.get("body"), {}).get("blocks") or []
    if tok.roots is not None and '"synced"' in (cur.get("body") or ""):
        with _db() as c:
            _synced_roots(c, tok, blocks)
    vorher = copy.deepcopy(blocks) if _roots_lim(tok) else None
    try:
        res = fn(blocks)
    except blockedit.EditError as e:
        raise Fail(e.status, e.msg, extra={"candidates": e.cands} if e.cands else None)
    if res.pop("unchanged", False):
        return 200, dict(res, ok=True, rev=cur.get("rev"))
    blockedit.strip_view(blocks)
    if vorher is not None:                              # 3629: jeder Schreibweg ueber Bloecke (Widget, Knopf, Einbetten, Block ersetzen)
        try:
            with _db() as c:
                ziele_pruefen(c, tok, vorher, blocks)
        except ValueError as e:                         # 4262: zu tief verschachtelt - 400 wie ohne roots, nicht 500
            raise Fail(400, user_error(e, t("ungültige Angabe")))
    body = json.dumps({"blocks": blocks}, ensure_ascii=False)
    try:
        try:
            d = _relay(_note_update(tok.uid, int(nid), {"body": body, "format": "blocks", "rev": cur.get("rev")}, "api",
                                    caps=CLIENT_CAPS - {"sync1"}, keep_version=keep_version, own_rev=own_rev))
        except _Reply as r:
            _relay(r.resp)
    except Fail as f:
        if f.status == 409:
            raise Fail(409, conflict_msg(tok, nid))
        raise
    return 200, dict(res, ok=True, rev=d.get("rev"), updated=d.get("updated"))


def block_update(tok, nid, b, keep_version=False, own_rev=None):
    """Block/Abschnitt ersetzen, einfuegen oder loeschen (saga.blockedit.apply). b: block_id | heading, markdown, mode, rev,
    allow_empty (2.5: replace_section mit leerem Markdown leert den Abschnitt nur damit - sonst 400 statt still leeren).
    keep_version/own_rev: wie pages._note_update (Bugs-DB 2742, MCP update_block)."""
    from saga import blockedit
    mode = b.get("mode")
    md = b.get("markdown")
    allow_empty = b.get("allow_empty", False)
    if not isinstance(allow_empty, bool):
        raise Fail(400, t("„allow_empty“ muss true oder false sein."))
    if md is not None and not isinstance(md, str):
        raise Fail(400, t("ungültige Angabe"))
    if mode != "delete" and md is None and mode != "replace_section":
        raise Fail(400, t("Markdown fehlt (zum Entfernen mode „delete“)."))
    bid = b.get("block_id")
    head = b.get("heading")
    if bid is not None and not isinstance(bid, str) or head is not None and not isinstance(head, str):
        raise Fail(400, t("ungültige Angabe"))
    files = None
    if md not in (None, ""):
        with _db() as c:                                # Eigentuemer fuer Bilder im Markdown (2.6, Bugs-DB 2569)
            owner, _ = _guard(c, tok, nid, "edit")
        files = MdFiles(tok, owner)
    new = md_to_blocks(md, files) if files is not None else []
    st, out = blocks_edit(tok, nid, lambda blocks: blockedit.apply(blocks, new, mode, bid, head, allow_empty), b.get("rev"),
                          keep_version, own_rev)
    if files is not None and files.hints():
        out["notes"] = files.hints()
    return st, out


def checkbox_set(tok, nid, b):
    from saga import blockedit
    item = b.get("item")
    if item is not None and not isinstance(item, (str, int)) or isinstance(item, bool):
        raise Fail(400, t("ungültige Angabe"))

    def fn(blocks):
        r = blockedit.set_checkbox(blocks, b.get("checked"), b.get("block_id"), None if item is None else str(item), b.get("text"))
        if not r["changed"]:
            r["unchanged"] = True
        return r
    return blocks_edit(tok, nid, fn, b.get("rev"))


def _zurueck_pruefen(tok):
    """4269: ein Schluessel mit roots holt Archiviertes nur innerhalb seiner Seitenbaeume zurueck (pruefe fuer
    note_archive, in dessen Transaktion). Liegt die Seite nicht darin (auch: inzwischen hinausverschoben) -> 404. Bliebe
    sie danach fuer ihn unsichtbar oder muesste sie dafuer nach oben gehaengt werden (Elternseite noch archiviert) ->
    409, geaendert wird dann nichts."""
    def pruefe(c, owner, nid):
        if not archiviert_in_roots(c, tok, owner, nid):
            return _bad("not found", 404)
        par = c.execute("SELECT p.id, p.archived, p.kind FROM note n JOIN note p ON p.id=n.parent_id AND p.uid=n.uid "
                        "WHERE n.id=? AND n.uid=?", (nid, owner)).fetchone()
        danach = [nid] + (note_chain(c, owner, par[0]) if par else [])
        if (par and par[1] is not None and par[2] != "database") or not any(r in danach for r in tok.roots):
            return _bad(t("Zurückholen geht mit diesem Schlüssel erst, wenn die darüberliegenden Seiten nicht mehr archiviert sind."), 409)
        return None
    return pruefe


def page_archive(tok, nid, on=True):
    from saga.pages import note_archive
    nid = int(nid)
    # immer mitgeben, auch wenn die Seite hier noch aktiv ist: sie kann bis zur Transaktion von note_archive archiviert werden
    pruefe = _zurueck_pruefen(tok) if not on and tok.roots is not None else None
    with _db() as c:
        # archiviert ist fuer node_role wie nicht vorhanden - dann entscheidet allein pruefe
        if not (pruefe and 0 < nid < 2 ** 63 and c.execute(
                "SELECT 1 FROM note WHERE id=? AND uid=? AND deleted_at IS NULL AND archived IS NOT NULL",
                (nid, tok.uid)).fetchone()):
            _guard_weg(c, tok, nid)
    d = _relay(note_archive(tok.uid, nid, bool(on), "api", pruefe=pruefe))
    return 200, {"ok": True, "archived": bool(on), "count": d.get("archived", d.get("restored", 0))}


def _parent_db(nid):
    with _db() as c:
        r = c.execute("SELECT d.id FROM note n JOIN note d ON d.id=n.parent_id AND d.uid=n.uid WHERE n.id=? AND d.kind='database'",
                      (int(nid),)).fetchone()
    return r[0] if r else None


# --- Datenbanken -------------------------------------------------------------------------------------------------
def _schranken(tok):
    """(synchronisierte Bloecke, Dateien, Schreibwache) fuer einen Schluessel bzw. Auftrag; ohne roots nichts."""
    if tok.roots is None:
        return None, None, None, None

    def zeile(c, nid, schreiben=True):
        owner = Access(c, tok.uid).owner(nid)
        return bool(owner) and in_roots(c, tok, owner, nid, write=schreiben, vorlage=True)

    def relation(c, nid, schreiben):    # 4348: Archiviertes in den eigenen Baeumen zaehlt bei Relationen mit
        owner = Access(c, tok.uid).owner(nid)
        return bool(owner) and (zeile(c, nid, schreiben) or archiviert_in_roots(c, tok, owner, nid))
    relation.verborgen = lambda c, target: not ziel_sichtbar(c, tok, target)     # 4357: Spalten wie in hidden_props
    zeilen = None if isinstance(tok, apitok.JobTok) else relation     # Auftraege: Plan ist freigegeben, wie bisher
    return zeile, (lambda c, owner, fids: datei_erlaubte(c, tok, owner, fids)), _datei_wache(tok), zeilen


def schranke(tok):
    """Kontext fuer alles, was ein Schluessel bzw. Auftrag schreibt. Mit roots: synchronisierte Bloecke erreichen nur
    Originale auf Seiten in seinen roots (4219, Schreiben), Dateien lassen sich nur neu setzen, wenn er sie lesen darf
    (4220, datei_erlaubte), Bezuege auf Datenbanken, Ziele und Originale ebenso (bezuege_pruefen), Relationen nach der
    Web-Regel (4348). Ohne roots ohne Wirkung. Eingang fuer tools.call (MCP, Auftraege); Anfragen mit Token setzen
    dasselbe schon bei der Anmeldung (schranken_setzen)."""
    synchron, dateien, wache, zeilen = _schranken(tok)
    if wache is None:
        return contextlib.nullcontext()

    @contextlib.contextmanager
    def alle():
        with synced.begrenzt(synchron), dateien_begrenzt(dateien), zeilen_begrenzt(zeilen), db.schreibwache(wache):
            yield
    return alle()


def schranken_setzen(tok):
    """4220: an der Token-Anmeldung (apitok.authed) - gilt fuer die ganze Anfrage, auch fuer Schreibwege ausserhalb von
    _run (Gedaechtnis u. a.). Neue Wege koennen sie so nicht vergessen."""
    synchron, dateien, wache, zeilen = _schranken(tok)
    synced.setze_grenze(synchron)
    setze_dateigrenze(dateien)
    setze_zeilengrenze(zeilen)
    db.setze_schreibwache(wache)


apitok.NACH_ANMELDUNG.append(schranken_setzen)


class SchrankenNeu:
    """ASGI: jede Anfrage beginnt ohne die Schranken einer Token-Anmeldung (Kontext-Kopien, s. saga.actor)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            synced.setze_grenze(None)
            setze_dateigrenze(None)
            setze_zeilengrenze(None)
            db.setze_schreibwache(None)
        await self.app(scope, receive, send)


def ganz(tok):
    """4220: Anlegen und Inhalt in EINER Transaktion (Schluessel mit roots) - lehnt eine Pruefung den Inhalt ab, bleiben
    weder leere Seite noch Verweis in der Elternseite zurueck."""
    return db.gemeinsam() if tok.roots is not None else contextlib.nullcontext()


def _roots_lim(tok):
    """Token mit Seitenbeschraenkung (roots / Auftrags-Tok mit read_roots)? Sonst None-Ergebnis: nichts zu verbergen."""
    return tok is not None and getattr(tok, "read_roots", tok.roots) is not None


def ziel_sichtbar(c, tok, v):
    """3480: Datenbank-ID v (Relationsziel, Widget-Quelle) fuer ein Token mit roots: liegt sie in seinen roots?
    Ohne Token oder ohne roots immer ja. Kein ganzzahliger Wert (None) zaehlt als nicht sichtbar."""
    if not _roots_lim(tok):
        return True
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        return False
    try:
        i = int(v)
    except (TypeError, ValueError):
        return False
    o = Access(c, tok.uid).owner(i)
    return bool(o) and in_roots(c, tok, o, i)


def mask_cfg(c, tok, cfg):
    """3480: Widget-cfg fuer ein Token mit roots: db/dbs[].db einer Datenbank ausserhalb der roots -> None (Listen
    behalten ihre Laenge und Reihenfolge, ein Eintrag bleibt mit view/date stehen: Clients stuerzen nicht ab und ein
    Zurueckschreiben findet die Stelle wieder, siehe restore_cfg). Ohne roots unveraendert (dieselbe Antwort)."""
    if not _roots_lim(tok) or not isinstance(cfg, dict):
        return cfg
    out = dict(cfg)
    if out.get("db") is not None and not ziel_sichtbar(c, tok, out["db"]):
        out["db"] = None
    if isinstance(out.get("dbs"), list):
        out["dbs"] = [dict(x, db=None) if isinstance(x, dict) and x.get("db") is not None and not ziel_sichtbar(c, tok, x["db"]) else x
                      for x in out["dbs"]]
    return out


def restore_cfg(c, tok, base, new, restored=None):
    """3480: Gegenstueck zu mask_cfg beim Schreiben. Ein Token mit roots, das ein gelesenes cfg (db: null) zurueckschreibt,
    darf die verborgene Quelle nicht loeschen: ein null an der Stelle einer bisherigen Quelle ausserhalb der roots bleibt
    "unveraendert" (new wird ergaenzt). Eine sichtbare Quelle kann weiter ausdruecklich auf null gesetzt werden."""
    if not _roots_lim(tok) or not isinstance(base, dict) or not isinstance(new, dict):
        return new
    if "db" in new and new["db"] is None and base.get("db") is not None and not ziel_sichtbar(c, tok, base["db"]):
        new["db"] = base["db"]
        if restored is not None:
            restored.append(base["db"])
    bl, nl = base.get("dbs"), new.get("dbs")
    if isinstance(bl, list) and isinstance(nl, list):
        # Zuordnung nicht nach Position: wer einen sichtbaren Eintrag entfernt oder die Liste umsortiert, verschiebt die
        # Stellen - ein Eintrag mit db null findet seine verborgene Quelle ueber view/date wieder, sonst die naechste freie
        # (sonst fiele er in clean_data still weg und die Quelle waere verloren)
        # Durchgaenge: erst gleiche view/date/mine (3645: sonst vertauscht Umsortieren zwei Quellen, die sich nur in mine
        # unterscheiden), dann view/date, dann erst die naechste freie - sonst nimmt ein frueherer null-Eintrag ohne Treffer
        # (z. B. eine sichtbare Quelle, ausdruecklich auf null gesetzt) einem spaeteren die Quelle weg
        hid = [x for x in bl if isinstance(x, dict) and x.get("db") is not None and not ziel_sichtbar(c, tok, x["db"])]
        nul = [x for x in nl if isinstance(x, dict) and "db" in x and x["db"] is None]
        for felder in (("date", "view", "mine"), ("date", "view"), ()):
            for x in nul:
                if not hid or x["db"] is not None:
                    continue
                h = next((y for y in hid if all((y.get(k) or None) == (x.get(k) or None) for k in felder)), None)
                if h is None:
                    continue
                hid.remove(h)
                x["db"] = h["db"]
                if restored is not None:
                    restored.append(h["db"])
    return new


def mask_blocks(c, tok, blocks):
    """3480: Widget-Bloecke (auch verschachtelte) einer Seitenantwort: cfg per mask_cfg. Aendert die Liste an Ort und Stelle."""
    if not _roots_lim(tok):
        return blocks
    from saga.notes import MAX_NEST_GELESEN, _iter_blocks
    for b in _iter_blocks(blocks, grenze=MAX_NEST_GELESEN):      # blocks = gelesener Stand
        d = b.get("data")
        if b.get("type") == "widget" and isinstance(d, dict) and isinstance(d.get("cfg"), dict):
            d["cfg"] = mask_cfg(c, tok, d["cfg"])
    return blocks


def _kopie_sids(blocks):
    """sids der Kopien synchronisierter Bloecke im gelesenen Stand einer Seite."""
    from saga import blockedit
    from saga.notes import MAX_NEST_GELESEN, _iter_blocks
    return {_sid_von(b["data"].get("sid")) for b in _iter_blocks(blocks, grenze=MAX_NEST_GELESEN)
            if blockedit.is_copy(b) and isinstance(b.get("data"), dict)} - {None}


def _in_kopie(blocks, sids, grenze):
    """{id(block): sid} fuer die Bloecke im eingesetzten Inhalt dieser Kopien. Block-IDs sind nur je Seite eindeutig: ein
    Block dort und ein Block der Seite mit derselben ID sind verschiedene Stellen."""
    from saga.notes import _iter_blocks
    return {id(x): _sid_von(b["data"]["sid"]) for b in _iter_blocks(blocks, grenze=grenze)
            if b.get("type") == "synced" and isinstance(b.get("data"), dict) and _sid_von(b["data"].get("sid")) in sids
            for x in _iter_blocks(b["data"].get("blocks"), grenze=grenze)}


def restore_blocks(c, tok, old_blocks, new_blocks):
    """3480: gelesene (maskierte) Bloecke zurueckgeschrieben: cfg gleicher Widget-Bloecke (gleiche ID, gleiche Art) wie bei
    restore_cfg ergaenzen. new_blocks wird an Ort und Stelle geaendert."""
    if not _roots_lim(tok):
        return new_blocks
    from saga.notes import MAX_NEST_GELESEN, _iter_blocks
    kopien = _kopie_sids(old_blocks)
    sids = _sids_mit_inhalt(old_blocks) | _sids_mit_inhalt(new_blocks)
    originale = _sids_mit_inhalt(old_blocks) - kopien
    alt_in = _in_kopie(old_blocks, sids, MAX_NEST_GELESEN)
    old = {}
    for b in _iter_blocks(old_blocks, grenze=MAX_NEST_GELESEN):
        if b.get("type") == "widget" and isinstance(b.get("data"), dict):
            old.setdefault((alt_in.get(id(b)), b.get("id")), b)
    neu_in = _in_kopie(new_blocks, sids, MAX_NEST_GELESEN)
    for b in _iter_blocks(new_blocks, grenze=MAX_NEST_GELESEN):      # 4288: auch im Inhalt tiefer Kopien
        d, bid = b.get("data"), b.get("id")
        if b.get("type") != "widget" or not isinstance(d, dict) or not isinstance(bid, str) or not bid:
            continue
        stellen = [(neu_in.get(id(b)), bid)]
        # zwischen Seite und eigenem Original umgezogen: cfg behalten, ob das erlaubt ist, entscheidet die Schreibstelle
        if stellen[0][0] is None:
            stellen += [(s, bid) for s in originale]
        elif stellen[0][0] in originale:
            stellen.append((None, bid))
        stelle = next((s for s in stellen if s in old and old[s]["data"].get("kind") == d.get("kind")), None)
        if stelle is not None:                          # jeder bisherige Block ergaenzt hoechstens einen neuen
            restore_cfg(c, tok, old.pop(stelle)["data"].get("cfg"), d.get("cfg"))
    return new_blocks


def _sids_mit_inhalt(blocks):
    """sids der synchronisierten Bloecke, die ihren Inhalt bei sich tragen."""
    from saga.notes import MAX_NEST_GELESEN, _iter_blocks
    return {_sid_von(b["data"].get("sid")) for b in _iter_blocks(blocks, grenze=MAX_NEST_GELESEN)
            if b.get("type") == "synced" and isinstance(b.get("data"), dict) and isinstance(b["data"].get("blocks"), list)} - {None}


# 3645: Felder eines Widgets, die nur die Darstellung betreffen (Erlaubnisliste - alles andere gilt als inhaltsbestimmend,
# auch neue Felder). title/size/style/accent stehen am Widget, fmt (Zahl, Prozent, Euro) in cfg und formatiert nur den Wert.
WIDGET_KOSMETIK = ("title", "size", "style", "accent")
WIDGET_CFG_KOSMETIK = ("fmt",)


def _cfg_quellen(cfg):
    """Datenbank-Werte eines Widget-cfg: [(Stelle, Wert, dbs-Eintrag oder None)]; leere (None, "", 0, False) zaehlen nicht."""
    if not isinstance(cfg, dict):
        return []
    out = [("cfg.db", cfg.get("db"), None)]
    out += [("cfg.dbs.db", x.get("db"), x) for x in (cfg.get("dbs") if isinstance(cfg.get("dbs"), list) else [])
            if isinstance(x, dict)]
    return [q for q in out if not (q[1] is None or q[1] is False or q[1] == "" or q[1] == 0)]


def _abdruck_text(x):
    """Wert als vergleichbarer Text; 180.0 und 180 gelten gleich (JavaScript schickt ganze Kommazahlen ohne ".0" zurueck)."""
    def glatt(v):
        if isinstance(v, dict):
            return {k: glatt(y) for k, y in v.items()}
        if isinstance(v, list):
            return [glatt(y) for y in v]
        return int(v) if isinstance(v, float) and v.is_integer() else v
    return json.dumps(glatt(x), sort_keys=True, ensure_ascii=False)


def _widget_quelle_403():
    """3645: behaltene Quelle eines Widgets - die ID nicht nennen (3480)."""
    return Fail(403, t("Die Quelle dieses Widgets liegt außerhalb der freigegebenen Seitenbäume dieses Tokens. Ändern lassen sich nur Titel, Größe, Stil, Farbe und Zahlenformat."),
                "forbidden")


def _widget_abdruck(data, eintrag=None):
    """3645: inhaltsbestimmender Teil eines Widgets als Text, so bereinigt wie beim Speichern (pages.clean_blocks) - ohne
    Kosmetik und ohne die Quell-IDs. eintrag: dbs-Eintrag (Anstehendes), dessen Ansicht/Datum/mine mit dazugehoeren; die
    anderen Eintraege zaehlen nicht (Umsortieren, sichtbare Quellen entfernen). Nicht bereinigbar -> eigener Wert."""
    from saga.pages import _json_depth_ok, _sanitize_value
    if not _json_depth_ok(data):
        return object()
    try:
        d = page_widgets.clean_data(_sanitize_value(data))
        cfg = d.get("cfg") if isinstance(d.get("cfg"), dict) else {}
        if d.get("kind") in page_widgets.KINDS:         # unbekannte Art: nichts davon gilt als Kosmetik
            d = {k: v for k, v in d.items() if k not in WIDGET_KOSMETIK}
            d["cfg"] = {k: v for k, v in cfg.items() if k not in WIDGET_CFG_KOSMETIK + ("db", "dbs")}
        if eintrag is not None:
            x = page_widgets.clean_data({"kind": "upcoming", "cfg": {"dbs": [dict(_sanitize_value(eintrag), db=1)]}})["cfg"]["dbs"]
            d = [d, x]
        return _abdruck_text(d)
    except (TypeError, ValueError, AttributeError, KeyError, OverflowError):
        return object()


def _sid_von(v):
    """sid eines synced-Blocks so, wie sie gespeichert wuerde (pages.clean_blocks entfernt Markup) oder None."""
    if not isinstance(v, str):
        return None
    from saga.pages import sanitize_inline
    v = sanitize_inline(v)
    return v if synced.SID_RE.fullmatch(v) else None


def _sid_sichtbar(c, tok, sid):
    """4219: liegt die Seite des Originals in den roots (Eintragsvorlagen zaehlen zum Baum ihrer Datenbank, 4256)?
    Unbekannte sid zaehlt wie verborgen."""
    r = c.execute("SELECT note_id FROM synced_block WHERE sid=?", (sid,)).fetchone()
    if not r:
        return False
    if not _roots_lim(tok):
        return True
    o = Access(c, tok.uid).owner(r[0])
    return bool(o) and in_roots(c, tok, o, r[0], vorlage=True)


def _datenbank_abdruck(rest):
    """Felder einer eingebetteten Datenbank als Text, so bereinigt wie beim Speichern. Nicht bereinigbar -> eigener Wert."""
    from saga.pages import _json_depth_ok, _sanitize_value
    if not _json_depth_ok(rest):
        return object()
    return _abdruck_text(_sanitize_value(rest))


def _ziel_refs(blocks, grenze=None, kopien=()):
    """3629: Alle Datenbank-/Ziel-Bezuege, die Bloecke tragen -> Liste (Stelle, Abdruck, Werte). Stelle = (Block-ID, Feld,
    Wert als Text) ohne Index: Umsortieren innerhalb eines Blocks aendert nichts. Werte = die zu pruefenden IDs.
    3645: Abdruck = was am Bezug unveraendert sein muss, damit er allein ueber den alten Stand erlaubt bleibt (Widget: Art
    und inhaltsbestimmende cfg; eingebettete Datenbank: alle Felder; Knopf: Aktion, target und tpl als Paar).
    4219: synchronisierte Bloecke als Feld "synced.sid" (Wert = sid). grenze: s. notes._iter_blocks, Standard auch fuer
    Eingaben MAX_NEST_GELESEN (4288: Inhalt tiefer Kopien wird wie flacher geprueft; die Seite selbst begrenzt body_checks).
    kopien: sids der Kopien im bisherigen Stand; in deren Inhalt gehoert die sid mit zur Block-ID (_in_kopie)."""
    from saga.notes import MAX_NEST_GELESEN, _iter_blocks
    out = []

    def leer(v):
        return v is None or v is False or v == "" or v == 0
    drin = _in_kopie(blocks, kopien, grenze or MAX_NEST_GELESEN)
    for b in _iter_blocks(blocks, grenze=grenze or MAX_NEST_GELESEN):
        d, bid = b.get("data"), b.get("id") if isinstance(b.get("id"), str) else None
        if not isinstance(d, dict):
            continue
        if id(b) in drin:
            bid = (drin[id(b)], bid)
        if b.get("type") == "widget":
            for feld, v, x in _cfg_quellen(d.get("cfg")):
                v = str(v).strip()
                out.append(((bid, feld, v), _widget_abdruck(d, x), (v,)))
        elif b.get("type") == "synced" and _sid_von(d.get("sid")):
            v = _sid_von(d["sid"])
            out.append(((bid, "synced.sid", v), "", (v,)))
        elif b.get("type") == "database" and not leer(d.get("db")):
            v = str(d["db"]).strip()
            # Ansicht, Filter, Spalten und hide_title sind inhaltsbestimmend: alles bleibt fest
            rest = {k: x for k, x in d.items() if k != "db" and x not in (None, "", False, [], {})}
            out.append(((bid, "data.db", v), _datenbank_abdruck(rest), (v,)))
        elif b.get("type") == "buttons":
            for x in d.get("buttons") if isinstance(d.get("buttons"), list) else []:
                if not isinstance(x, dict):
                    continue
                paar = tuple("" if leer(x.get(k)) else str(x[k]).strip() for k in ("target", "tpl"))
                if any(paar):
                    out.append(((bid, "button", str(x.get("action"))) + paar, "", tuple(v for v in paar if v)))
    return out


def _verweis_403(v):
    return Fail(403, t("Dieser Token darf auf die Datenbank {n} nicht verweisen – sie liegt außerhalb seiner freigegebenen Seitenbäume.", n=str(v)[:20]),
                "forbidden")


def _bezug_403():
    """Ablehnung fuer Werte, die nicht wortgleich vom Aufrufer stammen muessen (ergaenzt, aus Vorlagen): ohne ID."""
    return Fail(403, t("Dieser Token darf diesen Verweis nicht speichern – sein Ziel liegt außerhalb seiner freigegebenen Seitenbäume."), "forbidden")


def typen_pruefen(blocks):
    """4219: Ein type, den die Bereinigung beim Speichern (clean_blocks) aendern wuerde, wird abgelehnt - geprueft und
    gespeichert werden so dieselben Bloecke."""
    from saga.notes import MAX_NEST_GELESEN, _iter_blocks
    from saga.pages import _sanitize_value
    try:
        for b in _iter_blocks(blocks, grenze=MAX_NEST_GELESEN):     # 4288: auch im Inhalt tiefer Kopien
            if isinstance(b.get("type"), str) and _sanitize_value(b["type"], "type") != b["type"]:
                raise Fail(400, t("ungültiger Block"))
    except ValueError as e:                             # zu tief verschachtelt: 400 wie ohne roots, nicht 500
        raise Fail(400, user_error(e, t("ungültige Angabe")))


def quellen_zaehlen(blocks):
    """4225: "Anstehendes" hat hoechstens UP_DBS_MAX Quellen - ueber die API werden mehr abgelehnt statt gekuerzt."""
    from saga.notes import MAX_NEST_GELESEN, _iter_blocks
    try:
        for b in _iter_blocks(blocks, grenze=MAX_NEST_GELESEN):
            d = b.get("data")
            cfg = d.get("cfg") if isinstance(d, dict) else None
            dbs = cfg.get("dbs") if isinstance(cfg, dict) else None
            if isinstance(dbs, list) and len(dbs) > page_widgets.UP_DBS_MAX:
                raise Fail(400, t("Höchstens {n} Datenbank-Quellen je Widget.", n=page_widgets.UP_DBS_MAX))
    except ValueError as e:
        raise Fail(400, user_error(e, t("ungültige Angabe")))


def quellen_pruefen(c, tok, blocks):
    """3645: Widget-Quellen, die der Aufrufer selbst mitschickt (vor restore_blocks), muessen in den roots liegen - auch
    wenn sie so schon gespeichert sind (Lesen liefert fuer verborgene Quellen nur null, 3480). Die Antwort ist immer gleich."""
    from saga.notes import MAX_NEST_GELESEN, _iter_blocks
    for b in _iter_blocks(blocks, grenze=MAX_NEST_GELESEN):
        d = b.get("data")
        if b.get("type") == "widget" and isinstance(d, dict):
            for _feld, v, _x in _cfg_quellen(d.get("cfg")):
                if not ziel_sichtbar(c, tok, v):
                    raise _verweis_403(str(v).strip())


def ziele_pruefen(c, tok, old_blocks, new_blocks):
    """3629: Ein Token mit roots darf in Bloecke keine Datenbank-/Ziel-ID schreiben, die er selbst nicht lesen darf
    (veroeffentlichte Seiten rechnen Widgets mit den Rechten des Besitzers). Jede neu gesetzte oder geaenderte ID muss
    in den roots liegen (ziel_sichtbar); erlaubt bleibt eine ID, die im bisherigen Stand derselben Seite am selben Block
    und an derselben Stelle schon stand (Zurueckschreiben, auch nach restore_blocks) - 3645: nur solange Widget-Art und
    inhaltsbestimmende cfg bzw. das Knopf-Paar unveraendert sind (_ziel_refs). Ein kopierter Block (neue Block-ID) mit
    verborgener Quelle gilt als neu gesetzt und wird abgelehnt: der Schluessel sieht die Quelle ja nicht.
    4219: ebenso die sid eines synchronisierten Blocks, dessen Original ausserhalb liegt. Neue Originale legt ein solcher Schluessel ohne sid an (der Server vergibt sie).
    Wirft Fail(403), bevor etwas gespeichert wird. Ohne roots nichts zu pruefen."""
    if not _roots_lim(tok):
        return
    sids = _kopie_sids(old_blocks)
    alt = _ziel_refs(old_blocks, kopien=sids)
    stellen = {r[0] for r in alt}
    alt = {(r[0], r[1]) for r in alt}
    ok = {}
    for stelle, abdruck, werte in _ziel_refs(new_blocks, kopien=sids):
        if (stelle, abdruck) in alt:
            continue
        for v in werte:
            sync = stelle[1] == "synced.sid"
            if (sync, v) not in ok:
                ok[sync, v] = (_sid_sichtbar if sync else ziel_sichtbar)(c, tok, v)
            if ok[sync, v]:
                continue
            if sync:                                                    # ohne sid: Antwort immer gleich
                raise Fail(403, t("Dieser Token darf diesen synchronisierten Block nicht einsetzen: Sein Original liegt außerhalb der freigegebenen Seitenbäume."),
                           "forbidden")
            if stelle in stellen and stelle[1].startswith("cfg."):
                raise _widget_quelle_403()
            raise _bezug_403()


def schema_out(s, tok=None, c=None):
    """Schema fuer die API: Eigenschaften mit id, name, type (+ options mit id/name, Ziel der Relation), Ansichten.
    3480: Token mit roots (tok und c = Datenbankverbindung): target einer Datenbank ausserhalb der roots -> None."""
    if _roots_lim(tok) and c is None:
        with _db() as c2:
            return schema_out(s, tok, c2)
    props = []
    for p in (s or {}).get("props") or []:
        if not isinstance(p, dict):
            continue
        x = {"id": p.get("id"), "name": p.get("name"), "type": p.get("type")}
        if p.get("options"):
            x["options"] = [{"id": o.get("id"), "name": o.get("name")} for o in p["options"] if isinstance(o, dict)]
        for k in ("target", "rtype", "multi", "range"):
            if k in p:
                x[k] = p[k]
        if x.get("target") is not None and not ziel_sichtbar(c, tok, x["target"]):
            x["target"] = None
        props.append(x)
    return {"title_name": (s or {}).get("title_name") or t("Name"), "properties": props,
            "views": [_view_out(v, s) for v in (s or {}).get("views") or [] if isinstance(v, dict)]}


def _view_out(v, s):
    """Ansicht fuer die API: id, name, type; dazu (2.5) Gruppierung, Filter und Sortierung im Eingabeformat von
    query_database bzw. update_views (Eigenschaft per Name, Auswahl-Werte als Optionsname)."""
    out = {"id": v.get("id"), "name": v.get("name"), "type": v.get("type")}
    byid = {p.get("id"): p for p in (s or {}).get("props") or [] if isinstance(p, dict)}

    def pname(pid):
        return "title" if pid == "title" else (byid.get(pid) or {}).get("name")      # "title" = Titel-Spalte (wie in Filtern)
    for k in ("group_by", "date_by"):
        if v.get(k) in byid:
            out[k] = pname(v[k])
    fl = []
    for f in v.get("filters") or []:
        if not isinstance(f, dict) or not (f.get("pid") == "title" or f.get("pid") in byid):
            continue
        val = f.get("value")
        p = byid.get(f.get("pid")) or {}
        if p.get("type") in ("select", "multi_select") and f.get("op") in ("is", "is_not", "contains", "not_contains"):
            val = next((o.get("name") for o in p.get("options") or [] if isinstance(o, dict) and o.get("id") == val), val)
        fl.append({"property": pname(f["pid"]), "op": f.get("op"), "value": val})
    if fl:
        out["filters"] = fl
    so = [{"property": pname(x["pid"]), "dir": x.get("dir") or "asc"} for x in v.get("sorts") or []
          if isinstance(x, dict) and (x.get("pid") == "title" or x.get("pid") in byid)]
    if so:
        out["sorts"] = so
    if v.get("page_size"):                       # 2686: Eintraege pro Seite (nur Anzeige; query_database nutzt es nicht als Standard-limit)
        out["page_size"] = v["page_size"]
    return out


def _schema_of(c, owner, dbid):
    r = c.execute("SELECT schema FROM note WHERE id=? AND uid=? AND kind='database' AND deleted_at IS NULL", (dbid, owner)).fetchone()
    if not r:
        raise Fail(404, "not found")
    return _json_load(r[0], {"props": []})


def _prop_by(schema, key):
    """Eigenschaft nach ID oder (Gross/Klein egal) Name."""
    props = [p for p in schema.get("props") or [] if isinstance(p, dict)]
    for p in props:
        if p.get("id") == key:
            return p
    low = str(key).strip().lower()
    for p in props:
        if str(p.get("name") or "").strip().lower() == low:
            return p
    return None


def _opt_id(p, v):
    for o in p.get("options") or []:
        if v == o.get("id"):
            return v
    low = str(v).strip().lower()
    for o in p.get("options") or []:
        if str(o.get("name") or "").strip().lower() == low:
            return o.get("id")
    return v                                  # unbekannt: pages._clean_props lehnt ab


def props_in(tok, dbid, raw):
    """Eigenschaften nach Name oder ID -> {pid: wert}; Auswahl auch per Optionsname."""
    if not isinstance(raw, dict):
        raise Fail(400, t("ungültige Werte"))
    if dbid is None:
        raise Fail(400, t("Seite ist keine Datenbank-Zeile"))
    with _db() as c:
        acc = Access(c, tok.uid)
        owner = acc.owner(int(dbid))
        if not owner:
            raise Fail(404, "not found")
        schema = _schema_of(c, owner, int(dbid))
    out = {}
    for k, v in raw.items():
        p = _prop_by(schema, k)
        if not p:
            raise Fail(400, t("Unbekannte Eigenschaft: {name}", name=str(k)[:60]))
        if p.get("type") == "select" and v not in (None, ""):
            v = _opt_id(p, v)
        elif p.get("type") == "multi_select" and isinstance(v, list):
            v = [_opt_id(p, x) for x in v]
        out[p["id"]] = v
    return out


def _value_out(p, v):
    if p.get("type") == "select":
        return next((o.get("name") for o in p.get("options") or [] if o.get("id") == v), v)
    if p.get("type") == "multi_select" and isinstance(v, list):
        names = {o.get("id"): o.get("name") for o in p.get("options") or []}
        return [names.get(x, x) for x in v]
    return v


def hidden_props(c, tok, owner, schema, dbid=None):
    """Token mit roots: Relationen auf Datenbanken ausserhalb der roots, Rollups darueber und (vorsichtshalber) alle
    Formeln liefern nichts - sonst kaemen Titel/Werte fremder Seitenbaeume ueber die Zeile heraus. dbid (Datenbank der
    Zeile) ausserhalb der roots: auch Formeln mit prev()/next() (2373) nicht - sie zeigen Werte anderer Zeilen."""
    if tok.roots is None:
        return set()
    props = [p for p in (schema or {}).get("props") or [] if isinstance(p, dict)]
    out = set()
    for p in props:
        if p.get("type") == "relation":
            try:
                tgt = int(p.get("target"))
            except (TypeError, ValueError):
                tgt = None
            if tgt is None or not in_roots(c, tok, owner, tgt):
                out.add(p.get("id"))
    if out:
        out |= {p.get("id") for p in props if p.get("type") == "formula" or (p.get("type") == "rollup" and p.get("rel") in out)}
    from saga import dbcalc, formula as fx
    if dbid is not None and dbcalc.uses_rows(schema) and not in_roots(c, tok, owner, dbid):
        out |= set(fx.plan_of(schema).rowdep)
    return out


def row_out(schema, r, hide=()):
    props = {}
    named = {}
    for p in schema.get("props") or []:
        if not isinstance(p, dict) or p.get("id") not in (r.get("props") or {}) or p.get("id") in hide:
            continue
        v = r["props"][p["id"]]
        props[p["id"]] = v
        named[p.get("name") or p["id"]] = _value_out(p, v)
    out = {"id": r["id"], "title": r.get("title") or "", "icon": r.get("icon") or "", "created": r.get("created"),
           "updated": r.get("updated"), "values": props, "properties": named}
    if r.get("fx_err") and not hide:
        out["formula_errors"] = r["fx_err"]
    return out


def databases(tok, q="", limit=LIMIT_DEFAULT):
    """Datenbanken, die das Token sehen darf (eigene und geteilte, innerhalb der roots)."""
    q = str(q or "").strip().lower()[:100]
    out = []
    with _db() as c:
        acc = Access(c, tok.uid)
        cand = [(tok.uid, r[0], r[1]) for r in c.execute(
            "SELECT id, title FROM note WHERE uid=? AND kind='database' AND deleted_at IS NULL AND archived IS NULL AND is_template=0 "
            "ORDER BY updated DESC LIMIT 2000", (tok.uid,)).fetchall()]
        for o in acc.owners():
            ids = list(acc.tree(o))
            if ids:
                cand += [(o, r[0], r[1]) for r in c.execute("SELECT id, title FROM note WHERE uid=? AND id = ANY(?) AND kind='database'",
                                                            (o, ids)).fetchall()]
        for owner, i, title in cand:
            if q and q not in (title or "").lower():
                continue
            if not in_roots(c, tok, owner, i):
                continue
            out.append({"id": i, "title": title or "", "role": acc.role(i)})
            if len(out) >= limit:
                break
    return 200, {"databases": out}


def database_get(tok, dbid, templates=False):
    with _db() as c:
        owner, role = _guard(c, tok, dbid, "view")
        schema = _schema_of(c, owner, int(dbid))
        title = c.execute("SELECT title FROM note WHERE id=?", (int(dbid),)).fetchone()[0]
        tpls = templates_of(c, owner, dbid) if templates else None
    out = {"id": int(dbid), "title": title or "", "role": role, "schema": schema_out(schema, tok)}
    if templates:                                   # 2.5 (MCP): Eintrags-Vorlagen fuer create_row (template)
        out["templates"] = tpls
        if schema.get("default_tpl") and any(x["id"] == schema["default_tpl"] for x in tpls):
            out["default_template"] = schema["default_tpl"]
    return 200, out


def database_query(tok, dbid, b):
    from saga.app_api import db_rows
    with _db() as c:
        owner, _ = _guard(c, tok, dbid, "view")
        schema = _schema_of(c, owner, int(dbid))
        hide = hidden_props(c, tok, owner, schema)
    if hide and b.get("q"):
        raise Fail(403, t("Dafür fehlt dir die Berechtigung."))
    try:
        limit = min(LIMIT_MAX, max(1, int(b.get("limit") or LIMIT_DEFAULT)))
        offset = max(0, int(b.get("offset") or 0))
    except (TypeError, ValueError):
        raise Fail(400, t("ungültige Angabe"))
    params = {"limit": str(limit), "offset": str(offset)}

    def fix(lst, kind):
        if not isinstance(lst, list) or len(lst) > 50:
            raise Fail(400, t("ungültige Angabe"))
        res = []
        for f in lst:
            if not isinstance(f, dict):
                raise Fail(400, t("ungültige Angabe"))
            f = dict(f)
            key = f.pop("property", None) if "property" in f else f.get("pid")
            if key not in (None, "title"):
                p = _prop_by(schema, key)
                if not p or p["id"] in hide:
                    raise Fail(400, t("Unbekannte Eigenschaft: {name}", name=str(key)[:60]))
                f["pid"] = p["id"]
                if kind == "filter" and p.get("type") in ("select", "multi_select") and isinstance(f.get("value"), str) \
                        and f.get("op") in ("is", "is_not", "contains", "not_contains"):     # status_group: open/done/... bleibt
                    f["value"] = _opt_id(p, f["value"])
            elif key == "title":
                f["pid"] = "title"
            res.append(f)
        return json.dumps(res)
    if b.get("filters") is not None:
        params["filters"] = fix(b["filters"], "filter")
    if b.get("sorts") is not None:
        params["sorts"] = fix(b["sorts"], "sort")
    for k in ("view", "q", "tz"):
        if isinstance(b.get(k), str) and b[k]:
            params[k] = b[k][:500]
    d = _relay(db_rows(tok.uid, int(dbid), params))
    with _db() as c:                  # 4348: archivierte Zeilen stehen wie in der Web-Tabelle dabei - und sind erkennbar
        ids = [r["id"] for r in d.get("rows") or []]
        archiv = {r[0] for r in c.execute("SELECT id FROM note WHERE id = ANY(?) AND archived IS NOT NULL", (ids,)).fetchall()}
    out = {"rows": [dict(row_out(d.get("schema") or schema, r, hide), **({"archived": True} if r["id"] in archiv else {}))
                    for r in d.get("rows") or []], "total": d.get("total"),
           "matched": d.get("matched"), "offset": offset, "limit": limit}
    if d.get("people"):
        out["people"] = {k: {"name": v.get("name"), "remote": bool(v.get("remote"))} for k, v in d["people"].items()}
    return 200, out


def templates_of(c, owner, dbid):
    """Eintrags-Vorlagen einer Datenbank -> [{id, name, icon}] (wie die Vorlagen-Schaltflaeche "+ Neu" im Web)."""
    return [{"id": r[0], "name": r[1] or "", "icon": r[2] or ""} for r in c.execute(
        "SELECT id, title, icon FROM note WHERE uid=? AND parent_id=? AND is_template=1 AND deleted_at IS NULL ORDER BY sort NULLS FIRST, created",
        (owner, int(dbid))).fetchall()]


def _template_pick(tpls, v):
    if isinstance(v, int) and not isinstance(v, bool) or isinstance(v, str) and v.strip().isdigit():
        hit = [x for x in tpls if x["id"] == int(v)]
    elif isinstance(v, str):
        low = " ".join(v.split()).casefold()
        hit = [x for x in tpls if " ".join(x["name"].split()).casefold() == low]
    else:
        raise Fail(400, t("ungültige Angabe"))
    if len(hit) != 1:
        raise Fail(400 if hit else 404, t("Vorlage ist mehrdeutig – bitte die ID angeben.") if hit else t("Vorlage nicht gefunden."),
                   extra={"templates": tpls[:30]})
    return hit[0]["id"]


def row_create(tok, dbid, b):
    with _db() as c:
        owner, _ = _guard(c, tok, dbid, "edit")
        if tok.roots is not None and not in_roots(c, tok, owner, int(dbid), write=True):    # 4269: unter Vorlagen nichts
            raise Fail(404, "not found")                                                     # anlegen (wie page_create)
        if not c.execute("SELECT 1 FROM note WHERE id=? AND kind='database'", (int(dbid),)).fetchone():
            raise Fail(400, t("Seite ist keine Datenbank-Zeile"))
        tpl = _template_pick(templates_of(c, owner, dbid), b["template"]) if b.get("template") not in (None, "") else None
    b = dict(b, parent_id=int(dbid))
    if tpl is None:
        return page_create(tok, b)
    # 2.5 (MCP 1531): aus einer Eintrags-Vorlage wie im Web (POST /api/notes/{vorlage}/duplicate) - Inhalt, Symbol und
    # Eigenschaften der Vorlage; danach Titel, Eigenschaften, Symbol und angefuegtes Markdown aus der Anfrage
    from saga.databases import note_duplicate
    from saga.pages import note_trash
    if b.get("properties") is not None:
        props_in(tok, dbid, b["properties"])           # vorher pruefen: unbekannte Eigenschaft legt nichts an
    upd = {k: b[k] for k in ("properties", "icon") if b.get(k) is not None}
    md = None
    if b.get("markdown"):
        upd["append_markdown"] = b["markdown"]
        md = md_vorab(tok, owner, b["markdown"])       # vor ganz(): auch kaputtes Markdown legt so nichts an
    with aus_vorlage(tok, owner, tpl), ganz(tok):
        d = _relay(note_duplicate(tok.uid, tpl, {"parent_id": int(dbid), "title": b.get("title") or ""}, "api"))
        nid = d["id"]
        if upd:
            try:
                page_update(tok, nid, upd, md=md)
            except Fail:
                if tok.roots is None:
                    note_trash(tok.uid, nid, "api")
                raise
    return 201, {"id": nid, "updated": d.get("updated"), "template": tpl}


def row_update(tok, rid, b):
    if _parent_db(rid) is None:
        raise Fail(400, t("Seite ist keine Datenbank-Zeile"))
    return page_update(tok, rid, b)


# --- Aufgaben ----------------------------------------------------------------------------------------------------
def tasks_list(tok, done=False):
    from saga.tasks import TASK_COLS, _task_row
    with _db() as c:
        if done:
            rows = c.execute(f"SELECT {TASK_COLS} FROM task WHERE uid=? AND done=1 ORDER BY done_at DESC LIMIT 100", (tok.uid,)).fetchall()
        else:
            rows = c.execute(f"SELECT {TASK_COLS} FROM task WHERE uid=? AND done=0 ORDER BY prio, due IS NULL, due, created LIMIT 500",
                             (tok.uid,)).fetchall()
    return 200, {"tasks": [_task_row(r) for r in rows]}


def task_create(tok, b):
    from saga.tasks import task_add
    d = _relay(task_add(tok.uid, b))
    return 201, d


def task_change(tok, tid, b):
    from saga.tasks import task_update
    return 200, _relay(task_update(tok.uid, int(tid), b))


# --- Kommentare --------------------------------------------------------------------------------------------------
def comments_get(tok, nid):
    from saga.comments import comments_list
    with _db() as c:
        _guard(c, tok, nid, "view")
    d = _relay(comments_list(tok.uid, int(nid), 1))
    th = []
    for x in d.get("threads") or []:
        th.append({"id": x["id"], "block_id": x.get("block_id") or None, "resolved": bool(x.get("resolved_at")),
                   "comments": [{"id": m["id"], "author": _who(m.get("author"), tok.uid), "text": m.get("body") or "",
                                 "created": m.get("created"), "edited": m.get("edited")} for m in x.get("comments") or []]})
    return 200, {"threads": th}


def comment_create(tok, nid, b):
    from saga.comments import comment_add
    with _db() as c:
        _guard(c, tok, nid, "comment")
    req = {"body": b.get("text") if b.get("text") is not None else b.get("body")}
    if b.get("thread_id") is not None:
        req["thread_id"] = b["thread_id"]
    else:
        req["block_id"] = b.get("block_id") or ""
    d = _relay(comment_add(tok.uid, int(nid), req))
    return 201, {"id": d["comment"]["id"], "thread_id": d.get("thread_id")}


# --- Router ------------------------------------------------------------------------------------------------------
async def _run(request, scope, write, fn, *args):
    tok, err = authed(request, write=write, scope=scope)
    if err is not None:
        return err
    try:
        with schranke(tok):                             # 4219 (run_in_threadpool nimmt den Kontext mit)
            st, data = await run_in_threadpool(fn, tok, *args)
    except Fail as f:
        return _resp(f.status, dict(f.extra, error=f.msg, code=f.code))
    return _resp(st, data)


async def _json(request):
    b = await _body(request)
    if b is None:
        return None, _resp(400, {"error": t("ungültige Anfrage"), "code": "bad_request"})
    return b, None


def _limit(v):
    try:
        return min(LIMIT_MAX, max(1, int(v or LIMIT_DEFAULT)))
    except (TypeError, ValueError):
        return LIMIT_DEFAULT


@router.get("/api/v1/me")
async def v1_me(request: Request):
    tok, err = authed(request)
    if err is not None:
        return err
    return _resp(*me(tok))


@router.get("/api/v1/search")
async def v1_search(request: Request, q: str = "", limit: int = LIMIT_DEFAULT):
    return await _run(request, "read:pages", False, search, q, _limit(limit))


@router.post("/api/v1/pages")
async def v1_page_create(request: Request):
    b, err = await _json(request)
    return err or await _run(request, "write:pages", True, page_create, b)


@router.get("/api/v1/pages/{nid}")
async def v1_page_get(nid: int, request: Request, format: str = "blocks"):
    return await _run(request, "read:pages", False, page_read, nid, "markdown" if format in ("markdown", "md") else "blocks")


@router.patch("/api/v1/pages/{nid}")
async def v1_page_patch(nid: int, request: Request):
    b, err = await _json(request)
    return err or await _run(request, "write:pages", True, page_update, nid, b)


@router.delete("/api/v1/pages/{nid}")
async def v1_page_delete(nid: int, request: Request):
    return await _run(request, "write:pages", True, page_delete, nid)


@router.post("/api/v1/pages/{nid}/blocks")
async def v1_page_blocks(nid: int, request: Request):
    """2.5: Block/Abschnitt aendern (wie MCP update_block): {block_id | heading, markdown, mode, rev}."""
    b, err = await _json(request)
    return err or await _run(request, "write:pages", True, block_update, nid, b)


@router.post("/api/v1/pages/{nid}/checkbox")
async def v1_page_checkbox(nid: int, request: Request):
    """2.5: Kaestchen einer Checkliste (wie MCP set_checkbox): {block_id, item | text, checked, rev}."""
    b, err = await _json(request)
    return err or await _run(request, "write:pages", True, checkbox_set, nid, b)


@router.post("/api/v1/pages/{nid}/archive")
async def v1_page_archive(nid: int, request: Request):
    """2.5: archivieren {archived: true} (Standard) bzw. zurueckholen {archived: false} - nur eigene Seiten."""
    b, err = await _json(request)
    if err is None and not isinstance(b.get("archived", True), bool):
        err = _resp(400, {"error": t("ungültige Angabe"), "code": "bad_request"})
    return err or await _run(request, "write:pages", True, page_archive, nid, b.get("archived", True))


@router.get("/api/v1/pages/{nid}/comments")
async def v1_comments(nid: int, request: Request):
    return await _run(request, "read:comments", False, comments_get, nid)


@router.post("/api/v1/pages/{nid}/comments")
async def v1_comment_add(nid: int, request: Request):
    b, err = await _json(request)
    return err or await _run(request, "write:comments", True, comment_create, nid, b)


@router.get("/api/v1/databases")
async def v1_databases(request: Request, q: str = "", limit: int = LIMIT_DEFAULT):
    return await _run(request, "read:db", False, databases, q, _limit(limit))


@router.get("/api/v1/databases/{nid}")
async def v1_database(nid: int, request: Request):
    return await _run(request, "read:db", False, database_get, nid)


@router.post("/api/v1/databases/{nid}/query")
async def v1_database_query(nid: int, request: Request):
    b, err = await _json(request)
    return err or await _run(request, "read:db", False, database_query, nid, b)


@router.post("/api/v1/databases/{nid}/rows")
async def v1_row_create(nid: int, request: Request):
    b, err = await _json(request)
    return err or await _run(request, "write:db", True, row_create, nid, b)


@router.patch("/api/v1/rows/{nid}")
async def v1_row_patch(nid: int, request: Request):
    b, err = await _json(request)
    return err or await _run(request, "write:db", True, row_update, nid, b)


@router.get("/api/v1/tasks")
async def v1_tasks(request: Request, done: int = 0):
    return await _run(request, "read:tasks", False, tasks_list, bool(done))


@router.post("/api/v1/tasks")
async def v1_task_add(request: Request):
    b, err = await _json(request)
    return err or await _run(request, "write:tasks", True, task_create, b)


@router.patch("/api/v1/tasks/{tid}")
async def v1_task_patch(tid: int, request: Request):
    b, err = await _json(request)
    return err or await _run(request, "write:tasks", True, task_change, tid, b)


# --- Dateien -----------------------------------------------------------------------------------------------------
@router.post("/api/v1/files")
async def v1_file_upload(request: Request, page: int = 0):
    """Datei hochladen (multipart, Feld "file"). ?page=<id>: Datei gehoert dem Eigentuemer dieser Seite (Rolle 'edit');
    mit roots ist page Pflicht. Antwort {url, name, size} - die url in Bloecke/Datei-Eigenschaften eintragen."""
    from saga.files import _sniff_image, store_upload
    from saga.notes import FILE_MAX
    tok, err = authed(request, write=True, scope="write:files")
    if err is not None:
        return err
    owner = tok.uid
    if page or tok.roots is not None:
        def chk():
            with _db() as c:
                return _guard(c, tok, page, "edit")[0]
        try:
            owner = await run_in_threadpool(chk)
        except Fail as f:
            return _resp(f.status, {"error": f.msg, "code": f.code})
    form = await request.form()
    up = form.get("file") or form.get("image")
    if up is None or not hasattr(up, "read"):
        return _resp(400, {"error": t("keine Datei"), "code": "bad_request"})
    data = await up.read(FILE_MAX + 1)
    if len(data) > FILE_MAX:
        return _resp(413, {"error": t("Datei zu groß (max. {n} MB)", n=FILE_MAX // 1048576), "code": "too_large"})
    if not data:
        return _resp(400, {"error": t("leere Datei"), "code": "bad_request"})
    name = re.sub(r"[\x00-\x1f/\\\\]", "_", os.path.basename(up.filename or "datei"))[:120] or "datei"
    out, e2 = await run_in_threadpool(store_upload, owner, name, data, _sniff_image(data[:16]))
    if e2 is not None:
        d = json.loads(e2.body)
        return _resp(e2.status_code, {"error": d.get("error") or "error", "code": _CODES.get(e2.status_code, "error")})
    f = out["file"]
    return _resp(201, {"url": f["url"], "name": f["name"], "size": f["size"]})


def _file_ok(tok, fid, page):
    with _db() as c:
        r = c.execute("SELECT name, mime, is_image, uid FROM file WHERE id=?", (fid,)).fetchone()
        if not r:
            raise Fail(404, "not found")
        if r[3] == tok.uid and tok.roots is None:
            return r
        if not page:
            raise Fail(404, "not found")
        owner, _ = _guard(c, tok, page, "view")
        ref = f"/files/{fid}"
        if owner != r[3] or not c.execute("SELECT 1 FROM note WHERE id=? AND uid=? AND (body LIKE ? OR props LIKE ? OR cover=? OR icon=?)",
                                          (int(page), owner, f"%{ref}%", f"%{ref}%", ref, ref)).fetchone():
            raise Fail(404, "not found")
        return r


def file_seen(c, tok, owner, fid):
    """Datei fid von owner: benutzt sie eine lebende Seite, die das Token sehen darf? Gleiche Regel wie der Web-Abruf
    /files/<id> (files._file_visible: Seite des Besitzers mit der Datei, die ich sehen darf), zusaetzlich die roots."""
    from saga.files import file_pages
    if owner == tok.uid:
        pages = file_pages(c, owner, fid)
    else:
        vis = Access(c, tok.uid).tree(owner)
        pages = file_pages(c, owner, fid, within=vis) if vis else []
    return any(in_roots(c, tok, owner, p, vorlage=True) for p in pages)


DATEI_FRISCH = 24 * 3600          # 4220: so lange gilt ein noch nirgends benutztes Bild als eben hochgeladen


_NOTIZ_SPALTEN = ("title", "body", "props", "icon", "cover", "schema")
_NOTIZ_FELDER = "id, uid, deleted_at, body, props, icon, cover, title, schema"
_WACHE_FELDER = _NOTIZ_FELDER + ", format"
# von der laufenden Transaktion geschrieben (auch in Savepoints): age(xmin) <= 0 und noch laufend
_SELBST = ("CASE WHEN age(xmin) <= 0 THEN txid_status(txid_current() - age(xmin)) = 'in progress' ELSE false END")


def _refs(werte):
    return {f for v in werte for f in _FILE_URL.findall(str(v or ""))}


def _konten(c, tok):
    return sorted({tok.uid, *Access(c, tok.uid).owners()})


def _muster(spalten, fids):
    """(SQL, Werte): eine der spalten enthaelt eine der Datei-IDs (nur Hex-Ziffern, s. _FILE_URL) - in SQL gesucht, damit
    nicht alle Texte geladen werden."""
    if len(fids) <= 3:
        teile = [(f"strpos({s}, ?) > 0", f"/files/{f}") for s in spalten for f in sorted(fids)]
    else:
        # viele IDs: an "/files/" zerlegen und die 24 Zeichen dahinter vergleichen (ein Ausdruck mit 200 Alternativen war
        # je Aufruf ueber 1 s langsam)
        teile = [(f"(strpos({s}, '/files/') > 0 AND EXISTS (SELECT 1 FROM unnest(string_to_array({s}, '/files/')) AS u(p) "
                  "WHERE left(u.p, 24) = ANY(?)))", sorted(fids)) for s in spalten]
    return "(" + " OR ".join(x for x, _ in teile) + ")", [w for _, w in teile]


def datei_erlaubte(c, tok, owner, fids, vorher=None):
    """Welche der Dateien fids darf dieser Schluessel mit roots auf eine Seite von owner setzen? Die er lesen darf (wie
    file_seen) - oder eben erst hochgeladene (Datei-Bereich, Konto der Zielseite, noch in keiner Seite, keinem Papierkorb
    und keiner Version): sonst liefe upload_image mit anschliessendem Einfuegen ins Leere.
    vorher (Schreibwache): alte Fassungen der in der Transaktion geschriebenen Seiten (_NOTIZ_FELDER) - dann gilt der Stand
    VOR der Transaktion: selbst Geschriebenes zaehlt nicht. Ohne vorher gilt der jetzige Stand (Vorab-Pruefung)."""
    fids = set(fids)
    if not fids:
        return set()
    wo_sql, werte = _muster(_NOTIZ_SPALTEN, fids)
    sql = f"SELECT {_NOTIZ_FELDER} FROM note WHERE uid = ANY(?) AND {wo_sql}"
    if vorher is not None:
        sql += f" AND NOT ({_SELBST})"
    zeilen = c.execute(sql, [_konten(c, tok), *werte]).fetchall() + list(vorher or ())
    wo = {}
    for r in zeilen:
        for fid in _refs(r[3:7]) & fids:              # sichtbar = was wie in files.file_pages die Datei abrufbar macht
            wo.setdefault(fid, []).append((r[1], r[2], r[0]))
    baum, drin = {}, {}

    def lesbar(konto, nid):
        if nid not in drin:
            if konto != tok.uid and konto not in baum:
                baum[konto] = set(Access(c, tok.uid).tree(konto))
            drin[nid] = (konto == tok.uid or nid in baum[konto]) and in_roots(c, tok, konto, nid, vorlage=True)
        return drin[nid]

    ok, frisch = set(), set()
    seit = time.time() - DATEI_FRISCH
    hochladen = tok.has("read:files") or tok.has("write:files")
    for fid, konto, created in c.execute("SELECT id, uid, created FROM file WHERE id = ANY(?)", (sorted(fids),)).fetchall():
        orte = wo.get(fid, [])
        if any(k == konto and weg is None and lesbar(konto, n) for k, weg, n in orte):
            ok.add(fid)
        elif hochladen and konto == owner and created >= seit and not any(k == konto for k, _w, _n in orte):
            frisch.add(fid)
    if frisch:
        wo_sql, werte = _muster(("body",), frisch)
        sql = f"SELECT body FROM note_version WHERE uid=? AND {wo_sql}"
        if vorher is not None:
            sql += f" AND NOT ({_SELBST})"
        for r in c.execute(sql, [owner, *werte]).fetchall():
            frisch -= _refs(r)
    erlaubt = ok | frisch
    if "wache" not in c.tx:           # noch nichts geschrieben = Stand davor: die Schreibwache muss es nicht erneut suchen
        c.tx.setdefault("datei_erlaubt", set()).update((owner, f) for f in erlaubt)
    return erlaubt


_AUS_VORLAGE = ContextVar("saga_aus_vorlage", default=None)      # (eigentuemer, datei_ids) der Vorlage, aus der gerade angelegt wird


@contextlib.contextmanager
def aus_vorlage(tok, owner, tpl):
    """Was in der Vorlage steht, darf beim Anlegen einer Zeile aus ihr mitkommen - auch in einer geteilten Datenbank, deren
    Vorlagen der Schluessel selbst nicht lesen kann. Gilt nur im with-Block; der Aufrufer hat 'edit' an der Datenbank und
    die roots schon geprueft. Gelesen vor der gemeinsamen Transaktion."""
    if tok.roots is None:
        yield
        return
    with _db() as c:
        r = c.execute(f"SELECT {_NOTIZ_FELDER} FROM note WHERE id=? AND uid=?", (tpl, owner)).fetchone()
    vorher = _AUS_VORLAGE.set((owner, _refs(r[3:7])) if r else None)     # wie datei_erlaubte: ohne Titel und Schema
    try:
        yield
    finally:
        _AUS_VORLAGE.reset(vorher)


def _bezuege(r):
    """Datenbank-/Ziel-Bezuege und sids eines gespeicherten Stands (Zeile _WACHE_FELDER) wie _ziel_refs. Im Inhalt eines
    Originals gehoert dessen sid mit zur Stelle: dort erscheint ein Block auch auf den Seiten mit Kopien."""
    from saga.notes import MAX_NEST_GELESEN, ensure_ids
    if r[9] != "blocks" or not r[3]:
        return []
    try:
        blocks = json.loads(ensure_ids(r[3], "blocks", r[0])).get("blocks") or []
        return _ziel_refs(blocks, MAX_NEST_GELESEN, _sids_mit_inhalt(blocks))
    except (AttributeError, RecursionError, json.JSONDecodeError):
        return []
    except ValueError as e:                                 # zu tief verschachtelt
        raise Fail(400, user_error(e, t("ungültige Angabe")))


def _originale(c, nid, merk):
    """{sid: Bloecke} der Originale auf der Seite nid, je Pruefung einmal gelesen."""
    if ("seite", nid) not in merk:
        r = c.execute("SELECT body FROM note WHERE id=?", (nid,)).fetchone()
        aus = {}
        try:
            for b in synced._synced(json.loads(r[0])) if r and r[0] else []:
                if isinstance(b["data"].get("blocks"), list):
                    aus.setdefault(b["data"].get("sid"), b["data"]["blocks"])
        except (ValueError, TypeError, AttributeError):
            pass
        merk["seite", nid] = aus
    return merk["seite", nid]


def _sid_lesbar(c, tok, sid, gesehen, merk):
    """Darf der Schluessel alles lesen, was das Original sid zeigt: seine Seite und jeden Bezug in seinem Inhalt (auch in
    weiteren synchronisierten Bloecken darin)? Unbekannte sid wie verborgen."""
    from saga.notes import MAX_NEST_GELESEN
    if sid in gesehen:
        return True
    gesehen.add(sid)
    if not _sid_sichtbar(c, tok, sid):
        return False
    nid, inhalt = c.execute("SELECT note_id, content FROM synced_block WHERE sid=?", (sid,)).fetchone()
    try:
        blocks = _originale(c, nid, merk).get(sid)
        refs = _ziel_refs(blocks if blocks is not None else json.loads(inhalt or "[]"), MAX_NEST_GELESEN)
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return False
    return all(_sid_lesbar(c, tok, w[0], gesehen, merk) if s[1] == "synced.sid" else all(_ziel_gemerkt(c, tok, v, merk) for v in w)
               for s, _a, w in refs)


def _ziel_gemerkt(c, tok, v, merk):
    if ("ziel", v) not in merk:
        merk["ziel", v] = ziel_sichtbar(c, tok, v)
    return merk["ziel", v]


def bezuege_pruefen(c, tok, alt, neu, merk):
    """Die Regel fuer Schluessel mit roots, an der Schreibstelle: alt/neu = Bezuege (_bezuege) EINER Seite vor und nach der
    Transaktion. Ein Bezug auf etwas, das der Schluessel nicht lesen darf, bleibt nur dort, wo er schon stand: selber Block,
    selbes Feld, selbe Art und Einstellung. Jeder bisherige Bezug deckt genau einen neuen; aus einem Original zurueck auf
    die Seite darf er wandern, in eines hinein nicht. Sonst Fail(403) - fuer Verborgenes und Unbekanntes gleich.
    merk: Zwischenspeicher EINER Pruefung (nach allen Schreibzugriffen der Transaktion), nie darueber hinaus."""
    frei = Counter((s, a) for s, a, _w in alt)
    stellen = {s for s, _a, _w in alt}
    offen = []
    for stelle, abdruck, werte in neu:
        if frei[stelle, abdruck] > 0:
            frei[stelle, abdruck] -= 1
        else:
            offen.append((stelle, abdruck, werte))
    for stelle, abdruck, werte in offen:
        if isinstance(stelle[0], tuple):
            # Block-IDs sind je Seite eindeutig: gleicht eine ID aus eingesetztem Inhalt einer ID der Seite, vergibt das
            # Speichern im Original eine neue. Selbes Original, selbes Feld, selbe Einstellung gilt darum als selbe Stelle
            neu_id = next((k for k, n in frei.items() if n > 0 and k[1] == abdruck and isinstance(k[0][0], tuple)
                           and k[0][0][0] == stelle[0][0] and k[0][1:] == stelle[1:]), None)
            if neu_id is not None:
                frei[neu_id] -= 1
                continue
        else:
            aus = next((k for k, n in frei.items() if n > 0 and k[1] == abdruck and isinstance(k[0][0], tuple)
                        and (k[0][0][1],) + k[0][1:] == stelle), None)
            if aus is not None:
                frei[aus] -= 1
                continue
        if stelle[1] == "synced.sid":
            if merk.get(("sid", werte[0])) or _sid_lesbar(c, tok, werte[0], set(), merk):
                merk["sid", werte[0]] = True
                continue
            raise Fail(403, t("Dieser Token darf diesen synchronisierten Block nicht einsetzen: Sein Original liegt außerhalb der freigegebenen Seitenbäume."),
                       "forbidden")
        for v in werte:
            if not _ziel_gemerkt(c, tok, v, merk):
                if stelle in stellen and stelle[1].startswith("cfg."):
                    raise _widget_quelle_403()
                raise _bezug_403()


def _datei_wache(tok):
    """4220: die eigentliche Schranke (db.schreibwache): vor dem Commit jede in dieser Transaktion geschriebene Seite auf
    dem gespeicherten Stand pruefen - jede Datei-ID, die vorher nicht an dieser Seite stand, muss erlaubt sein. Beim ersten
    Schreiben wird nur eine Abfrage festgelegt (Stand davor); gelesen wird sie erst, wenn geschriebene Seiten Dateien
    tragen, und nur fuer diese Seiten. Ebenso die Bezuege im Inhalt (bezuege_pruefen)."""
    def wache(c):
        konten = _konten(c, tok)
        davor = c.stand_davor(f"SELECT {_WACHE_FELDER} FROM note WHERE id = ANY("
                              "string_to_array(current_setting('saga.geschrieben', true), ',')::bigint[])")

        def pruefen():
            jetzt = c.execute(f"SELECT {_WACHE_FELDER} FROM note WHERE uid = ANY(?) AND {_SELBST}", (konten,)).fetchall()
            mit = [r for r in jetzt if _refs(r[3:9])]
            bezuege = {r[0]: b for r in jetzt for b in [_bezuege(r)] if b}
            if not mit and not bezuege:
                davor.close()
                return
            c.execute("SELECT set_config('saga.geschrieben', ?, true)", (",".join(str(r[0]) for r in jetzt),))
            alt = davor.fetchall()
            davor.close()
            war = {r[0]: r for r in alt}
            merk = {}
            for nid, neue in bezuege.items():
                bezuege_pruefen(c, tok, _bezuege(war[nid]) if nid in war else [], neue, merk)
            hatte = {r[0]: _refs(r[3:9]) for r in alt}
            neu = {}
            for r in mit:
                dazu = _refs(r[3:9]) - hatte.get(r[0], set())
                if dazu:
                    neu.setdefault(r[1], set()).update(dazu)
            schon = c.tx.get("datei_erlaubt", set())
            vorlage = _AUS_VORLAGE.get()
            for konto, fids in neu.items():
                fids = {f for f in fids if (konto, f) not in schon}
                if vorlage and konto == vorlage[0]:
                    fids -= vorlage[1]
                if fids - datei_erlaubte(c, tok, konto, fids, vorher=alt):
                    raise Fail(400, t("unbekannte Datei"), "bad_request")
        return pruefen
    return wache


def image_get(tok, fid):
    """MCP get_image: Bild verkleinert und ohne EXIF. Rechte wie /files/<id> im Web (eigene Datei oder Datei auf einer
    sichtbaren Seite), mit roots nur ueber Seiten in den freigegebenen Baeumen; eigene Dateien ohne Seite nur mit
    read:files und ohne roots (wie /api/v1/files). Nicht vorhanden und kein Recht: gleiches 404."""
    from saga.files import image_for_ai
    with _db() as c:
        r = c.execute("SELECT name, mime, is_image, uid FROM file WHERE id=?", (fid,)).fetchone()
        if not r:
            raise Fail(404, "not found")
        if not (r[3] == tok.uid and tok.roots is None and tok.has("read:files")) and not file_seen(c, tok, r[3], fid):
            raise Fail(404, "not found")
    path = os.path.join(FILES_DIR, fid)
    if not os.path.isfile(path):
        raise Fail(404, "not found")
    if not r[2]:
        raise Fail(415, t("Die Datei ist kein Bild."), "not_image")
    out = image_for_ai(path)
    if out is None:
        raise Fail(415, t("Das Bild lässt sich nicht lesen oder ist zu groß."), "not_image")
    return r[0], out


@router.get("/api/v1/files/{fid}")
async def v1_file_get(fid: str, request: Request, page: int = 0):
    """Datei herunterladen: eigene Dateien direkt; fremde bzw. bei Tokens mit roots nur mit ?page=<Seite, die sie enthaelt>."""
    from saga.notes import _disposition
    tok, err = authed(request, scope="read:files")
    if err is not None:
        return err
    if not re.fullmatch(r"[0-9a-f]{24}", fid):
        return _resp(404, {"error": "not found", "code": "not_found"})
    try:
        r = await run_in_threadpool(_file_ok, tok, fid, page)
    except Fail as f:
        return _resp(f.status, {"error": f.msg, "code": f.code})
    path = os.path.join(FILES_DIR, fid)
    if not os.path.isfile(path):
        return _resp(404, {"error": "not found", "code": "not_found"})
    return FileResponse(path, media_type="application/octet-stream",
                        headers={"Content-Disposition": _disposition(r[0]), "Cache-Control": "private, no-store",
                                 "X-Content-Type-Options": "nosniff"})

