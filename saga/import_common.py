"""Gemeinsamer Unterbau der Importe (2.5, Paket 2 E2): Upload-Ablage mit Token, Laeufe (Tabelle import_run) im
Hintergrund mit Fortschritt, ZIP-Pruefer, Bericht "nicht uebernommen" und Einspielen des Zwischenformats.

Zwischenformat (wie das Galerie-Bundle, intern): Plan = {"items": [...], "files": {...}}. Ein Item:
  {ref, kind: "page"|"database", parent: ref|None, title, icon, tags, body: callable() -> Bloecke | Liste | None,
   schema (nur Datenbank; Relation: target "$ref:x"), rows: callable() -> Iterator[{title, props, ref?}] (Datenbank),
   row_count: int}
Bloecke duerfen "$ref:x" (Seitenverweis /notes#$ref:x, Datenbank-Block db) und "$file:k" (Datei aus files) enthalten.
files: {k: {name, size, open: callable() -> Datei-Objekt}} - Inhalte werden erst beim Einspielen gelesen (Speicher).
Einspielen in Etappen (CHUNK Seiten je Transaktion); Fehler/Abbruch: alles, was der Lauf angelegt hat, wandert in den
Papierkorb, geschriebene Dateien werden geloescht. Validierung immer ueber clean_blocks/_clean_schema/_clean_props."""
import json
import os
import re
import secrets
import shutil
import stat
import threading
import time
import unicodedata
import zipfile

from db import connect as _db
from saga import i18n
from saga.core import E, STATE_DIR, _json_load, account_lang, t
from saga.notes import (FILE_MAX, FILE_QUOTA, FILES_DIR, NOTE_MAX_COUNT, NOTE_ROW_MAX_COUNT, OPT_COLORS, _clean_props,
                        _clean_schema, _schema_stamp, tree_changed)

MB = 1024 * 1024
IMPORT_MAX = max(1, int(E.get("IMPORT_MAX_MB", "512"))) * MB                 # Upload je Token (alle Teile zusammen)
UNPACKED_MAX = max(1, int(E.get("IMPORT_UNPACKED_MAX_MB", "2048"))) * MB      # Summe entpackt (ZIP)
ENTRIES_MAX = 50_000                                                          # Eintraege in einem ZIP
RATIO_MAX = 200                                                               # entpackt/gepackt je Eintrag (ZIP-Bombe)
PARTS_MAX = 2000                                                              # Einzeldateien je Upload (Ordner ohne ZIP)
PARALLEL = max(1, int(E.get("IMPORT_PARALLEL", "2")))                         # gleichzeitige Laeufe je Instanz
UPLOAD_TTL = 1800                                                             # Upload ohne Lauf: so lange
CHUNK = 500                                                                   # Seiten je Transaktion
REPORT_MAX = 2000
RUNS_KEEP = 20
TMP_DIR = os.path.join(STATE_DIR, "import-tmp")
STEP_EVERY = 0.4

_uploads = {}                     # token -> {uid, dir, files: [{name, path, size}], size, until, busy}
_lock = threading.Lock()
_sem = threading.BoundedSemaphore(PARALLEL)
_cancel = set()                   # run_ids mit Abbruchwunsch


class ImportFail(Exception):
    """Fehler, der den ganzen Lauf beendet (Text fuer die Person: code + Parameter, siehe reason_text)."""

    def __init__(self, code, **p):
        super().__init__(code)
        self.code, self.p = code, p


class Cancelled(Exception):
    pass


# =====================================================================================================
# Texte (Codes werden gespeichert, Text erst bei der Ausgabe in der Sprache der Anfrage)
# =====================================================================================================
def reason_text(code, p=None):
    p = dict(p or {})
    m = {
        "too_big": lambda: t("Datei zu groß (max. {n} MB)", n=p.get("mb", FILE_MAX // MB)),
        "unsupported": lambda: t("Dateityp nicht unterstützt"),
        "bad_path": lambda: t("Pfad unzulässig (absolut, „..“ oder Steuerzeichen)"),
        "symlink": lambda: t("Verknüpfung (Symlink) – nicht übernommen"),
        "bomb": lambda: t("Verdächtig stark komprimiert – nicht übernommen"),
        "nested_zip": lambda: t("ZIP im ZIP – nicht entpackt"),
        "link_missing": lambda: t("Verweis-Ziel nicht im Export"),
        "bad_value": lambda: t("Wert passt nicht zum Typ ({type}) – Feld leer gelassen", type=p.get("type", "")),
        "too_many_cols": lambda: t("Mehr als 30 Spalten – Rest nicht übernommen"),
        "too_many_opts": lambda: t("Mehr als 50 Optionen – als Text übernommen"),
        "truncated": lambda: t("Zu lang – gekürzt"),
        "blocks_limit": lambda: t("Blockgrenze erreicht – Seite gekürzt"),
        "rows_limit": lambda: t("Mehr als {n} Zeilen – Rest nicht übernommen", n=p.get("n", "")),
        "page_limit": lambda: t("Seitengrenze des Kontos erreicht"),
        "quota": lambda: t("Speicherplatz voll (max. {n} MB)", n=FILE_QUOTA // MB),
        "rel_missing": lambda: t("Verknüpfter Eintrag „{title}“ nicht gefunden", title=p.get("title", "")),
        "ext_image": lambda: t("Externes Bild nicht heruntergeladen (als Link behalten)"),
        "embed_note": lambda: t("Einbettung einer Notiz als Link übernommen"),
        "ignored": lambda: t("Ignoriert"),
        "bad_file": lambda: t("Datei nicht lesbar"),
        "csv_error": lambda: t("CSV fehlerhaft ab Zeile {n}", n=p.get("n", "")),
        "empty": lambda: t("Leere Datei"),
        "not_zip": lambda: t("Keine gültige ZIP-Datei."),
        "zip_entries": lambda: t("Zu viele Einträge im ZIP (höchstens {n}).", n=ENTRIES_MAX),
        "zip_size": lambda: t("Entpackt zu groß (höchstens {n} MB).", n=UNPACKED_MAX // MB),
        "busy": lambda: t("Es läuft schon ein Import."),
        "restart": lambda: t("Server wurde neu gestartet – Import abgebrochen."),
        "cancelled": lambda: t("Abgebrochen."),
        "failed": lambda: t("Import fehlgeschlagen."),
        "no_target": lambda: t("Ziel nicht gefunden."),
        "nothing": lambda: t("Nichts zu importieren."),
        "notes_limit": lambda: t("Zu viele Seiten für dieses Konto (höchstens {n}).", n=p.get("n", NOTE_MAX_COUNT)),
        "rows_account": lambda: t("Zu viele Datenbank-Einträge für dieses Konto (höchstens {n}).", n=p.get("n", NOTE_ROW_MAX_COUNT)),
        "formula": lambda: t("Formel als Text übernommen"),
        "columns_max": lambda: t("Mehr als 6 Spalten – Rest in der letzten Spalte"),
        "fx_text": lambda: t("Formel/Rollup als Text mit Ergebniswert übernommen – Spalte lässt sich in eine Formel umwandeln"),
        "person_text": lambda: t("Personen als Text übernommen (Namen lassen sich keinem Konto zuordnen)"),
        "rel_ambiguous": lambda: t("Verknüpfung „{title}“ mehrdeutig – erster Treffer gewählt", title=p.get("title", "")),
        "orphan": lambda: t("Seite ohne passenden Eintrag – als Unterseite übernommen"),
        "notion_unsupported": lambda: t("Notion-Element nicht unterstützt – als Text übernommen"),
        # Trilium (saga/import_trilium.py)
        "protected": lambda: t("Geschützte Notiz – ohne Trilium-Passwort übersprungen"),
        "trilium_type": lambda: t("Trilium-Notiztyp „{type}“ – als Seite mit Hinweis übernommen", type=p.get("type", "")),
        "trilium_hidden": lambda: t("Systemnotizen von Trilium (versteckter Baum) nicht übernommen: {n}", n=p.get("n", "")),
        "trilium_depth": lambda: t("Zu tief verschachtelt – Unterseiten auf derselben Ebene eingehängt"),
        "trilium_orphans": lambda: t("Verwaiste Anhänge (in Trilium zur Löschung vorgemerkt) nicht übernommen: {n}", n=p.get("n", "")),
        "trilium_viewcfg": lambda: t("Ansichtseinstellungen von Sammlungen (viewConfig) nicht als Datei übernommen: {n}", n=p.get("n", "")),
        "trilium_color": lambda: t("Notizfarben nicht übernommen (Saga hat keine Seitenfarbe): {n}", n=p.get("n", "")),
        "trilium_view": lambda: t("Trilium-Ansicht „{view}“ als Liste der Unterseiten übernommen", view=p.get("view", "")),
        "trilium_preview": lambda: t("Trilium-Notiztyp „{type}“ – als Vorschaubild mit Hinweis übernommen", type=p.get("type", "")),
        "trilium_meta": lambda: t("Trilium-Export ohne gültige !!!meta.json."),
        "trilium_schema": lambda: t("Unbekanntes Trilium-Datenbankschema – nichts importiert."),
        "trilium_unsafe": lambda: t("Datenbankdatei enthält Trigger, Views oder virtuelle Tabellen – nicht importiert."),
        "trilium_many": lambda: t("Zu viele Notizen (höchstens {n}).", n=p.get("n", "")),
        "trilium_timeout": lambda: t("Zeitlimit beim Lesen der Trilium-Datenbank überschritten."),
        "trilium_password": lambda: t("Trilium-Passwort falsch – nichts importiert."),
        "trilium_rate": lambda: t("Zu viele Fehlversuche – bitte in einigen Minuten erneut versuchen."),
        "trilium_nokey": lambda: t("Die Datenbank enthält keine Trilium-Passwortdaten."),
    }
    f = m.get(code)
    return f() if f else code


# =====================================================================================================
# Bericht
# =====================================================================================================
class Report:
    """Zaehler und Liste "nicht uebernommen" (hoechstens REPORT_MAX Eintraege, Rest nur gezaehlt)."""

    def __init__(self):
        self.counts = {"pages": 0, "databases": 0, "rows": 0, "files": 0, "skipped": 0}
        self.items, self.more, self.page = [], 0, None

    def skip(self, path, code, **p):
        self.counts["skipped"] += 1
        self.note(path, code, **p)

    def note(self, path, code, **p):
        """Hinweis ohne "uebersprungen" (z. B. Wert leer gelassen)."""
        if len(self.items) >= REPORT_MAX:
            self.more += 1
            return
        self.items.append({"path": str(path or "")[:300], "code": code, "p": {k: str(v)[:200] for k, v in p.items()}})

    def to_json(self):
        return {"counts": self.counts, "items": self.items, "more": self.more, "page": self.page}


def report_out(raw):
    """Gespeicherter Bericht -> fuer die Antwort (Texte in der Sprache der Anfrage, gruppiert nach Grund)."""
    d = _json_load(raw, {}) if isinstance(raw, str) else (raw or {})
    groups = {}
    for it in d.get("items") or []:
        txt = reason_text(it.get("code"), it.get("p"))
        g = groups.setdefault((it.get("code"), txt), {"code": it.get("code"), "text": txt, "items": []})
        g["items"].append({"path": it.get("path", ""), "text": txt})
    return {"counts": d.get("counts") or {}, "groups": list(groups.values()), "more": d.get("more", 0), "page": d.get("page")}


# =====================================================================================================
# Uploads (Token je Konto, Ablage auf dem Daten-Volume)
# =====================================================================================================
def _now():
    return time.time()


def upload_dir():
    os.makedirs(TMP_DIR, mode=0o700, exist_ok=True)
    return TMP_DIR


def safe_part_name(name):
    """Dateiname eines Teils (Ordner-Upload: relativer Pfad) - normalisiert; None bei unzulaessigem Pfad."""
    return norm_path(name)


def waiting_uploads(uid):
    """Tokens der wartenden (noch nicht laufenden, nicht abgelaufenen) Uploads eines Kontos."""
    with _lock:
        return [k for k, v in _uploads.items() if v["uid"] == uid and not v["busy"] and v["until"] >= _now()]


def new_upload(uid):
    tok = secrets.token_urlsafe(18)
    d = os.path.join(upload_dir(), tok)
    os.makedirs(d, mode=0o700)
    with _lock:
        _uploads[tok] = {"uid": uid, "dir": d, "files": [], "size": 0, "until": _now() + UPLOAD_TTL, "busy": False}
    return tok


def get_upload(uid, tok):
    with _lock:
        u = _uploads.get(tok) if isinstance(tok, str) else None
        if not u or u["uid"] != uid or u["until"] < _now():
            return None
        u["until"] = max(u["until"], _now() + UPLOAD_TTL)
        return u


def drop_upload(tok):
    with _lock:
        u = _uploads.pop(tok, None)
    if u:
        shutil.rmtree(u["dir"], ignore_errors=True)


def cleanup():
    """Abgelaufene Uploads und verwaiste Ordner (nach Neustart) entfernen -> Anzahl."""
    n = 0
    with _lock:
        old = [k for k, v in _uploads.items() if v["until"] < _now() and not v["busy"]]
        live = {v["dir"] for v in _uploads.values()}
    for k in old:
        drop_upload(k)
        n += 1
    try:
        for f in os.listdir(TMP_DIR):
            p = os.path.join(TMP_DIR, f)
            if p not in live and os.path.getmtime(p) < _now() - UPLOAD_TTL:
                shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)
                n += 1
    except OSError:
        pass
    return n


# =====================================================================================================
# Pfade und ZIP-Pruefer
# =====================================================================================================
_CTRL = re.compile(r"[\x00-\x1f\x7f]")
CD_MAX = ENTRIES_MAX * 400        # Zentralverzeichnis eines ZIP (~19 MB): ENTRIES_MAX Eintraege mit im Mittel ~350 Zeichen Pfad


def zip_too_big_cd(path):
    """True, wenn das Zentralverzeichnis groesser als CD_MAX ist - VOR zipfile.ZipFile pruefen: das legt je Eintrag ein
    Objekt an (1 Mio. Mini-Eintraege in 53 MB = ~600 MB Speicher), bevor ENTRIES_MAX greifen kann."""
    try:
        with open(path, "rb") as f:
            end = zipfile._EndRecData(f)
    except OSError:
        return False
    return bool(end) and end[zipfile._ECD_SIZE] > CD_MAX


def norm_path(name):
    """ZIP-/Upload-Pfad -> normalisierter relativer Pfad (NFC, "/") oder None, wenn unzulaessig."""
    if not isinstance(name, str) or not name or len(name) > 1000:
        return None
    s = unicodedata.normalize("NFC", name.replace("\\", "/"))
    if _CTRL.search(s) or s.startswith("/") or re.match(r"^[A-Za-z]:", s):
        return None
    parts = [x for x in s.split("/") if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts):
        return None
    return "/".join(parts)


class Entry:
    __slots__ = ("path", "size", "info", "file", "zf")

    def __init__(self, path, size, info=None, file=None, zf=None):
        self.path, self.size, self.info, self.file, self.zf = path, size, info, file, zf


NESTED_MAX = 50                   # Teil-ZIPs eines Notion-Exports (Export-...-Part-N.zip)


class Source:
    """Gepruefte Eintraege eines Uploads (ZIP oder Einzeldateien). read()/open() zaehlen beim Lesen mit.
    Verschachtelte ZIPs: genau eine Ebene und nur, wenn das aeussere ZIP ausschliesslich ZIPs enthaelt (Notion verpackt
    grosse Exporte als Export-....zip mit Export-...-Part-1.zip, -Part-2.zip ...). Die Teile werden geprueft in den
    Upload-Ordner kopiert (zipfile braucht eine zurueckspulbare Datei) und mit denselben Grenzen wie ein ZIP gelesen;
    ihre Eintraege bilden einen gemeinsamen Namensraum. Tiefer verschachtelte ZIPs: Bericht nested_zip."""

    def __init__(self, upload, report):
        self.report, self.entries, self.zip, self.read_total = report, {}, None, 0
        self.inner, self._tmp, self._n, self._total, self._copied = [], [], 0, 0, 0
        files = upload["files"]
        if len(files) == 1 and zipfile.is_zipfile(files[0]["path"]):
            self._open_zip(files[0]["path"])
        else:
            for f in files:
                p = norm_path(f["name"])
                if p is None:
                    report.skip(f["name"], "bad_path")
                    continue
                self.entries[p] = Entry(p, f["size"], file=f["path"])
        self.root = self._common_root()

    def _zipfile(self, path):
        if zip_too_big_cd(path):
            raise ImportFail("zip_entries")
        try:
            return zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError):
            raise ImportFail("not_zip")

    def _open_zip(self, path):
        self.zip = self._zipfile(path)
        infos = self.zip.infolist()
        if len(infos) > ENTRIES_MAX:
            raise ImportFail("zip_entries")
        files = [i for i in infos if not i.is_dir()]
        parts = [i for i in files if i.filename.lower().endswith(".zip")]
        if files and len(parts) == len(files) and len(parts) <= NESTED_MAX:
            for i in sorted(parts, key=lambda x: x.filename):
                zf = self._inner(path, i)
                if zf is not None:
                    self._add(zf, zf.infolist())
            return
        self._add(self.zip, infos)

    def _inner(self, path, i):
        """Teil-ZIP pruefen und in den Upload-Ordner kopieren -> ZipFile oder None (Bericht)."""
        p = norm_path(i.filename)
        mode = (i.external_attr >> 16) & 0xFFFF
        if p is None:
            self.report.skip(i.filename, "bad_path")
            return None
        if stat.S_ISLNK(mode):
            self.report.skip(p, "symlink")
            return None
        if i.file_size > MB and i.file_size > RATIO_MAX * max(i.compress_size, 1):
            self.report.skip(p, "bomb")
            return None
        self._copied += i.file_size             # Kopien der Teile auf der Platte: zusammen hoechstens UNPACKED_MAX
        if self._copied > UNPACKED_MAX:
            raise ImportFail("zip_size")
        dst = os.path.join(os.path.dirname(path), "part-" + secrets.token_hex(8) + ".zip")
        self._tmp.append(dst)
        n = 0
        try:
            with _Counted(self.zip.open(i), self, i.file_size) as f, open(dst, "wb") as out:
                while True:
                    b = f.read(MB)
                    if not b:
                        break
                    n += len(b)
                    out.write(b)
        except ImportFail as ex:
            self.read_total -= n
            self.report.skip(p, ex.code, **ex.p)
            return None
        self.read_total -= n                  # die Kopie ist kein entpackter Inhalt (der zaehlt beim Lesen der Teile)
        try:
            zf = self._zipfile(dst)
        except ImportFail:
            self.report.skip(p, "not_zip")
            return None
        self.inner.append(zf)
        return zf

    def _add(self, zf, infos):
        self._n += len(infos)
        if self._n > ENTRIES_MAX:
            raise ImportFail("zip_entries")
        for i in infos:
            if i.is_dir():
                continue
            p = norm_path(i.filename)
            mode = (i.external_attr >> 16) & 0xFFFF
            if p is None:
                self.report.skip(i.filename, "bad_path")
                continue
            if stat.S_ISLNK(mode):
                self.report.skip(p, "symlink")
                continue
            if i.file_size > MB and i.file_size > RATIO_MAX * max(i.compress_size, 1):
                self.report.skip(p, "bomb")
                continue
            if p.lower().endswith(".zip"):
                self.report.skip(p, "nested_zip")
                continue
            self._total += i.file_size
            if self._total > UNPACKED_MAX:
                raise ImportFail("zip_size")
            if p in self.entries:                 # doppelter Name (nach Normalisierung): erster gewinnt
                continue
            self.entries[p] = Entry(p, i.file_size, info=i, zf=zf)

    def _common_root(self):
        """Gemeinsamer oberster Ordner aller Eintraege (ZIP eines Ordners) - wird beim Aufbau weggelassen."""
        tops = {p.split("/", 1)[0] for p in self.entries}
        if len(tops) == 1 and all("/" in p for p in self.entries):
            return next(iter(tops))
        return ""

    def paths(self):
        return list(self.entries)

    def read(self, path, limit):
        """Inhalt eines Eintrags (bytes), hoechstens limit Bytes - sonst ImportFail("too_big") fuer diesen Eintrag.
        Zaehlt die wirklich gelesenen Bytes (Kopfangaben im ZIP koennen luegen)."""
        e = self.entries[path]
        if e.size > limit:
            raise ImportFail("too_big", mb=limit // MB)
        buf = bytearray()
        with self.open(path) as f:
            while True:
                b = f.read(min(MB, limit + 1 - len(buf)))
                if not b:
                    break
                buf.extend(b)
                if len(buf) > limit:
                    raise ImportFail("too_big", mb=limit // MB)
        return bytes(buf)

    def open(self, path):
        e = self.entries[path]
        f = (e.zf or self.zip).open(e.info) if e.info is not None else open(e.file, "rb")
        return _Counted(f, self, e.size)

    def close(self):
        for z in self.inner + ([self.zip] if self.zip is not None else []):
            z.close()
        for p in self._tmp:
            try:
                os.remove(p)
            except OSError:
                pass


class _Counted:
    """Datei-Objekt, das gelesene Bytes zaehlt: mehr als angegeben oder ueber UNPACKED_MAX -> Abbruch (ZIP-Bombe)."""

    def __init__(self, f, src, declared):
        self.f, self.src, self.declared, self.n = f, src, declared, 0

    def read(self, n=-1):
        b = self.f.read(n if n is not None and n >= 0 else MB)
        self.n += len(b)
        self.src.read_total += len(b)
        if self.n > self.declared or self.src.read_total > UNPACKED_MAX:
            raise ImportFail("bomb")
        return b

    def readable(self):
        return True

    def readinto(self, buf):
        b = self.read(len(buf))
        buf[:len(b)] = b
        return len(b)

    def close(self):
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


# =====================================================================================================
# Laeufe (Tabelle import_run) und Hintergrund-Thread
# =====================================================================================================
def busy(uid):
    with _db() as c:
        return c.execute("SELECT 1 FROM import_run WHERE uid=? AND state IN ('queued','running') LIMIT 1", (uid,)).fetchone() is not None


def start_run(uid, kind, name, work, tok=None, lang=None):
    """Lauf anlegen und im Hintergrund starten. work(run) -> (root, report). -> run_id oder None (schon einer aktiv)."""
    with _db() as c, c:
        c.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("import:" + uid,))
        if c.execute("SELECT 1 FROM import_run WHERE uid=? AND state IN ('queued','running') LIMIT 1", (uid,)).fetchone():
            return None
        rid = c.execute("INSERT INTO import_run (uid, kind, name, state, created) VALUES (?,?,?,?,?)",
                        (uid, kind, str(name or "")[:200], "queued", _now())).lastrowid
        old = [r[0] for r in c.execute("SELECT id FROM import_run WHERE uid=? ORDER BY id DESC OFFSET ?", (uid, RUNS_KEEP)).fetchall()]
        if old:
            c.execute("DELETE FROM import_run WHERE id = ANY(?)", (old,))
    if tok:
        with _lock:
            if tok in _uploads:
                _uploads[tok]["busy"] = True
    lang = lang or i18n.get_lang()                    # Sprache der Anfrage (Bericht, Namen) - der Thread erbt sie nicht
    threading.Thread(target=_thread, args=(uid, rid, work, tok, lang), name=f"import-{rid}", daemon=True).start()
    return rid


class Run:
    """Handle fuer die Arbeit eines Laufs: Fortschritt, Abbruch, angelegte Seiten/Dateien (zum Zuruecknehmen)."""

    def __init__(self, uid, rid):
        self.uid, self.id = uid, rid
        self.report = Report()
        self.created, self.files, self._last = [], [], 0.0

    def step(self, phase, done=0, total=0, force=False):
        if self.id in _cancel:
            raise Cancelled()
        now = _now()
        if not force and now - self._last < STEP_EVERY:
            return
        self._last = now
        with _db() as c, c:
            c.execute("UPDATE import_run SET step=? WHERE id=?", (json.dumps({"phase": phase, "done": done, "total": total}), self.id))


def _set(rid, **kw):
    cols = ", ".join(f"{k}=?" for k in kw)
    with _db() as c, c:
        c.execute(f"UPDATE import_run SET {cols} WHERE id=?", (*kw.values(), rid))


def _thread(uid, rid, work, tok, lang=None):
    i18n.set_lang(lang or account_lang(uid))
    run = Run(uid, rid)
    try:
        with _sem:                                    # hoechstens PARALLEL Laeufe gleichzeitig, Rest wartet ("queued")
            if rid in _cancel:
                raise Cancelled()
            _set(rid, state="running", started=_now())
            try:
                root = work(run)
            except (zipfile.BadZipFile, EOFError, UnicodeError) as ex:     # kaputtes Archiv / Datei mitten im Lesen
                raise ImportFail("bad_file") from ex
            _set(rid, state="done", finished=_now(), root=root, report=json.dumps(run.report.to_json(), ensure_ascii=False),
                 step=json.dumps({"phase": "done", "done": 1, "total": 1}))
    except BaseException as ex:  # noqa: BLE001 - jeder Fehler beendet den Lauf sauber
        code = ex.code if isinstance(ex, ImportFail) else "cancelled" if isinstance(ex, Cancelled) else "failed"
        p = ex.p if isinstance(ex, ImportFail) else {}
        if not isinstance(ex, (ImportFail, Cancelled)):
            print(f"import {rid}: {type(ex).__name__}: {ex}", flush=True)
        try:
            rollback(run)
        except Exception as e2:  # noqa: BLE001
            print(f"import {rid}: Zuruecknehmen fehlgeschlagen ({type(e2).__name__})", flush=True)
        _set(rid, state="cancelled" if code == "cancelled" else "failed", finished=_now(),
             error=json.dumps({"code": code, "p": p}), report=json.dumps(run.report.to_json(), ensure_ascii=False))
    finally:
        _cancel.discard(rid)
        if tok:
            drop_upload(tok)


def rollback(run):
    """Was der Lauf angelegt hat: in den Papierkorb (gemeinsamer Zeitstempel); geschriebene Dateien loeschen."""
    now = _now()
    if run.created:
        with _db() as c, c:
            for k in range(0, len(run.created), 5000):
                c.execute("UPDATE note SET deleted_at=? WHERE uid=? AND id = ANY(?) AND deleted_at IS NULL",
                          (now, run.uid, run.created[k:k + 5000]))
            tree_changed(c, run.uid, run.created[:1], "trashed")
    if run.files:
        with _db() as c, c:
            c.execute("DELETE FROM file WHERE uid=? AND id = ANY(?)", (run.uid, run.files))
        for fid in run.files:
            try:
                os.remove(os.path.join(FILES_DIR, fid))
            except OSError:
                pass


def cancel(uid, rid):
    with _db() as c:
        ok = c.execute("SELECT 1 FROM import_run WHERE id=? AND uid=? AND state IN ('queued','running')", (rid, uid)).fetchone()
    if ok:
        _cancel.add(rid)
    return bool(ok)


def run_out(r):
    """Zeile (id, kind, name, state, created, started, finished, step, report, root, error) -> Antwort."""
    err = _json_load(r[10], {}) if r[10] else {}
    return {"id": r[0], "kind": r[1], "name": r[2], "state": r[3], "created": r[4], "started": r[5], "finished": r[6],
            "step": _json_load(r[7], {}), "report": report_out(r[8]), "root": r[9],
            "error": reason_text(err.get("code"), err.get("p")) if isinstance(err, dict) and err.get("code") else ""}


RUN_COLS = "id, kind, name, state, created, started, finished, step, report, root, error"


def on_start():
    """Beim Start: Laeufe, die noch liefen, gelten als abgebrochen (Thread ist weg); alte Upload-Ordner weg."""
    try:
        with _db() as c, c:
            c.execute("UPDATE import_run SET state='failed', finished=?, error=? WHERE state IN ('queued','running')",
                      (_now(), json.dumps({"code": "restart", "p": {}})))
    except Exception as ex:  # noqa: BLE001 - Tabelle evtl. noch nicht da
        print(f"import: {type(ex).__name__}", flush=True)
    shutil.rmtree(TMP_DIR, ignore_errors=True)


# =====================================================================================================
# Einspielen des Zwischenformats
# =====================================================================================================
REF_RX = re.compile(r"\$ref:([A-Za-z0-9_.-]{1,80})")
FILE_RX = re.compile(r"\$file:([A-Za-z0-9_.-]{1,80})")


def resolve(v, ids, fids=None):
    """$ref:x -> ID (ganzer String: Zahl; im Text: Ziffern bzw. 0), $file:k -> /files/<id> bzw. ''."""
    if isinstance(v, str):
        m = REF_RX.fullmatch(v)
        if m:
            return ids.get(m.group(1))
        if "$ref:" in v:
            v = REF_RX.sub(lambda m: str(ids.get(m.group(1)) or 0), v)
        if fids is not None and "$file:" in v:
            v = FILE_RX.sub(lambda m: ("/files/" + fids[m.group(1)]) if m.group(1) in fids else "", v)
        return v
    if isinstance(v, list):
        return [resolve(x, ids, fids) for x in v]
    if isinstance(v, dict):
        return {k: (x if k == "code" else resolve(x, ids, fids)) for k, x in v.items()}    # Code-Bloecke: Klartext
    return v


def slug_id(name, used):
    """Eigenschafts-/Options-ID [a-z0-9_]{1,24} aus einem Namen, eindeutig in used (wird ergaenzt)."""
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")[:20] or "c"
    base, k = s, 1
    while s in used:
        k += 1
        s = f"{base[:20]}_{k}"
    used.add(s)
    return s


def opt_color(i):
    cols = [c for c in ("blue", "green", "orange", "purple", "pink", "yellow", "red", "brown", "gray") if c in OPT_COLORS]
    return cols[i % len(cols)]


def counts(c, uid):
    """(Seiten ohne Datenbank-Eintraege, Datenbank-Eintraege) - ohne Papierkorb."""
    dbs = "SELECT id FROM note WHERE uid=? AND kind='database'"
    rows = c.execute(f"SELECT COUNT(*) FROM note WHERE uid=? AND deleted_at IS NULL AND parent_id IN ({dbs})", (uid, uid)).fetchone()[0]
    pages = c.execute(f"SELECT COUNT(*) FROM note WHERE uid=? AND deleted_at IS NULL AND (parent_id IS NULL OR parent_id NOT IN ({dbs}))",
                      (uid, uid)).fetchone()[0]
    return pages, rows


def check_limits(uid, n_pages, n_rows):
    with _db() as c:
        pages, rows = counts(c, uid)
    if pages + n_pages > NOTE_MAX_COUNT:
        raise ImportFail("notes_limit", n=NOTE_MAX_COUNT)
    if rows + n_rows > NOTE_ROW_MAX_COUNT:
        raise ImportFail("rows_account", n=NOTE_ROW_MAX_COUNT)


def new_ids(c, n):
    if not n:
        return []
    return [r[0] for r in c.execute("SELECT nextval(pg_get_serial_sequence('note', 'id')) FROM generate_series(1, ?)", (n,)).fetchall()]


def insert_page(c, uid, nid, title, parent, sort, kind="page", icon=None, tags=None, schema=None, body=None, props=None, now=None):
    from saga.pages import _title_in
    now = now or _now()
    c.execute("INSERT INTO note (id, uid, title, body, format, icon, parent_id, sort, tags, kind, schema, props, created, updated, "
              "updated_by, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (nid, uid, _title_in(str(title or "")), body or json.dumps({"blocks": []}), "blocks", icon, parent, sort,
               json.dumps(tags or [], ensure_ascii=False), kind,
               schema if schema is None or isinstance(schema, str) else json.dumps(schema, ensure_ascii=False),
               props, now, now, uid, uid))


def clean_body(c, uid, blocks, report, path):
    """Bloecke -> gespeicherter Inhalt (clean_blocks; zu gross: hinten gekuerzt + Bericht)."""
    from saga.notes import _check_file_refs
    from saga.pages import NOTE_BLOCKS_MAX, clean_blocks
    blocks = [b for b in blocks if isinstance(b, dict)]
    raw = json.dumps({"blocks": blocks}, ensure_ascii=False)
    if len(raw) > NOTE_BLOCKS_MAX:
        report.note(path, "blocks_limit")
        while blocks and len(raw) > NOTE_BLOCKS_MAX - 2000:
            blocks = blocks[: max(1, len(blocks) * 3 // 4)] if len(blocks) > 1 else []
            raw = json.dumps({"blocks": blocks}, ensure_ascii=False)
    body, _ = clean_blocks(raw)
    _check_file_refs(c, uid, json.loads(body)["blocks"])
    return body


def store_file(run, c, name, src, size, svg=False):
    """Datei in FILES_DIR schreiben + Tabelle file. -> (fid, is_image).
    svg=True (nur Trilium-Import): sieht die Datei wie ein SVG aus und laesst sie sich bereinigen (saga/svg_clean.py),
    wird die BEREINIGTE Fassung als Bild (image/svg+xml) gespeichert; sonst unveraendert als Datei."""
    from saga.files import _sniff_image
    fid = os.urandom(12).hex()
    dst = os.path.join(FILES_DIR, fid)
    run.files.append(fid)
    n, head = 0, b""
    with src as f, open(dst, "wb") as out:
        while True:
            b = f.read(MB)
            if not b:
                break
            if not head:
                head = b[:4096]
            n += len(b)
            if n > FILE_MAX:
                raise ImportFail("too_big", mb=FILE_MAX // MB)
            out.write(b)
    img = _sniff_image(head[:16])
    if svg and not img:
        from saga import svg_clean
        if n <= svg_clean.MAX_BYTES and svg_clean.looks_like_svg(head):
            with open(dst, "rb") as f:
                cleaned = svg_clean.clean(f.read())
            if cleaned is not None:
                with open(dst, "wb") as out:
                    out.write(cleaned)
                n, img = len(cleaned), "image/svg+xml"
    clean = re.sub(r"[\x00-\x1f/\\]", "_", str(name or "datei"))[:120] or "datei"
    c.execute("INSERT INTO file (id, uid, name, mime, size, is_image, created) VALUES (?,?,?,?,?,?,?)",
              (fid, run.uid, clean, img or "application/octet-stream", n, 1 if img else 0, _now()))
    return fid, bool(img)


def apply_plan(run, plan, parent):
    """Plan einspielen (unter parent oder oberste Ebene) -> ID des ersten Items (Wurzel).
    Ein Item darf als parent auch die ref einer Datenbank-Zeile haben (Unterseiten von Eintraegen, Notion): es entsteht
    in einer weiteren Runde nach den Zeilen. Zeilen duerfen body haben; Relationen auf Zeilen, die erst spaeter
    entstehen (andere Datenbank), werden am Ende nachgetragen. Fehlt das Ziel ganz: unter die Wurzel."""
    uid, rep = run.uid, run.report
    items = plan["items"]
    files = plan.get("files") or {}
    by_ref = {it["ref"]: it for it in items}
    n_pages = sum(1 for it in items if it.get("parent") is None or not _is_db_ref(items, it.get("parent")))
    n_rows = sum(int(it.get("row_count") or 0) for it in items if it["kind"] == "database")
    check_limits(uid, n_pages, n_rows)
    need = sum(int(f.get("size") or 0) for f in files.values())
    if need:
        with _db() as c:
            used = c.execute("SELECT COALESCE(SUM(size),0) FROM file WHERE uid=?", (uid,)).fetchone()[0]
        if used + need > FILE_QUOTA:
            raise ImportFail("quota")
    now = _now()
    total = len(items) + n_rows + len(files)
    done = 0
    run.step("pages", 0, total, force=True)

    def depth(it, seen=()):
        p = it.get("parent")
        return 0 if p not in by_ref or p in seen else 1 + depth(by_ref[p], seen + (it["ref"],))
    ids = {}
    top = [None]

    def anchored(it):
        p, seen = it.get("parent"), set()
        while p is not None and p not in ids and p in by_ref and p not in seen:
            seen.add(p)
            p = by_ref[p].get("parent")
        return p is None or p in ids

    def create(part):
        nonlocal done
        with _db() as c, c:
            for it, nid in zip(part, new_ids(c, len(part))):
                ids[it["ref"]] = nid
                par = ids.get(it.get("parent")) if it.get("parent") else parent
                if it.get("parent") and par is None:             # Ziel fehlt (z. B. Zeile gekuerzt): unter die Wurzel
                    par = top[0] if top[0] is not None else parent
                kind = "database" if it["kind"] == "database" else "page"
                sc = {"props": [], "views": [{"id": "tabelle", "name": t("Tabelle"), "type": "table"}]} if kind == "database" else None
                icon = it.get("icon") if isinstance(it.get("icon"), str) and 0 < len(it["icon"]) <= 8 else None
                insert_page(c, uid, nid, it.get("title"), par, now + done * 1e-3, kind, icon, _tags_ok(it.get("tags")), sc, now=now)
                if it.get("wide") is True:                       # volle Breite (Trilium fullContentWidth)
                    c.execute("UPDATE note SET wide=1 WHERE id=? AND uid=?", (nid, uid))
                run.created.append(nid)
                rep.counts["databases" if kind == "database" else "pages"] += 1
                done += 1
            tree_changed(c, uid, [ids[it["ref"]] for it in part], "created")
        run.step("pages", done, total)

    # 1) Dateien (Zeilen und Inhalte verweisen darauf)
    fids, not_img = {}, set()
    for key, f in files.items():
        try:
            with _db() as c, c:
                fid, img = store_file(run, c, f.get("name"), f["open"](), int(f.get("size") or 0), svg=f.get("svg") is True)
            fids[key] = fid
            if not img:
                not_img.add("/files/" + fid)
            rep.counts["files"] += 1
        except ImportFail as ex:
            rep.skip(f.get("path") or f.get("name"), ex.code, **ex.p)
        except (OSError, zipfile.BadZipFile, KeyError):
            rep.skip(f.get("path") or f.get("name"), "bad_file")
        done += 1
        run.step("files", done, total)
    plan["file_ids"] = fids
    plan["ids"] = ids
    # 2) Runden: Seiten/Datenbanken leer anlegen (IDs vorab, Tiefenreihenfolge), dann Schemas und Zeilen der neuen
    #    Datenbanken; Items unter Zeilen folgen in der naechsten Runde
    late_bodies, deferred = [], []
    pending = sorted(items, key=depth)
    while pending:
        ready = [it for it in pending if anchored(it)] or pending        # nichts verankert: Rest unter die Wurzel
        for k in range(0, len(ready), CHUNK):
            create(ready[k:k + CHUNK])
        if top[0] is None and items:
            top[0] = ids.get(items[0]["ref"])
        got = {it["ref"] for it in ready}
        pending = [it for it in pending if it["ref"] not in got]
        for it in ready:
            if it["kind"] != "database":
                continue
            nid = ids[it["ref"]]
            raw = resolve(it.get("schema") or {"props": []}, ids)
            raw["props"] = [p for p in raw.get("props") or [] if p.get("type") != "relation" or isinstance(p.get("target"), int)]
            sc = _schema_stamp({"props": []}, _clean_schema(raw), uid)
            with _db() as c, c:
                c.execute("UPDATE note SET schema=? WHERE id=? AND uid=?", (json.dumps(sc, ensure_ascii=False), nid, uid))
            done = _insert_rows(run, nid, sc, it, ids, done, total, fids=fids, bodies=late_bodies, deferred=deferred)
    if deferred:
        _deferred_rel(run, ids, deferred)
    # 3) Inhalte der Seiten und Zeilen (refs/Dateien aufloesen, Bericht bei fehlenden Zielen)
    todo = [(it["ref"], it["body"], it.get("path") or it.get("title")) for it in items if it.get("body")] + late_bodies
    for k in range(0, len(todo), CHUNK):
        with _db() as c, c:
            for ref, fn, path in todo[k:k + CHUNK]:
                if ids.get(ref) is None:
                    continue
                blocks = fn() if callable(fn) else fn
                if not blocks:
                    continue
                blocks = _fix_files(resolve(blocks, ids, fids), fids, not_img)
                body = clean_body(c, uid, blocks, rep, path)
                c.execute("UPDATE note SET body=? WHERE id=? AND uid=?", (body, ids[ref], uid))
        run.step("content", done, total)
    return ids[items[0]["ref"]] if items else None


def _deferred_rel(run, ids, deferred):
    """Relationen, deren Ziele beim Anlegen der Zeile noch fehlten (andere Datenbank spaeter im Plan): nachtragen."""
    from saga.notes import _rel_sync
    uid, rep = run.uid, run.report
    for k in range(0, len(deferred), CHUNK):
        with _db() as c, c:
            for rid, schema, pid, refs, path in deferred[k:k + CHUNK]:
                got = [ids.get(r[5:]) if isinstance(r, str) and r.startswith("$ref:") else None for r in refs]
                got = [x for x in got if x]
                if not got:
                    continue
                row = c.execute("SELECT props FROM note WHERE id=? AND uid=?", (rid, uid)).fetchone()
                old = _json_load(row[0], {}) if row and row[0] else {}
                try:
                    new = _clean_props(schema, {pid: got}, base=old)
                except (ValueError, TypeError):
                    rep.note(path, "bad_value", type="relation")
                    continue
                c.execute("UPDATE note SET props=? WHERE id=? AND uid=?", (json.dumps(new, ensure_ascii=False), rid, uid))
                if any(p.get("id") == pid and p.get("pair") for p in schema["props"]):
                    _rel_sync(c, uid, schema, rid, old, new)


def _tags_ok(tags):
    """Tags einzeln pruefen (ein ungueltiger Tag kostet nicht alle)."""
    from saga.pages import _tags
    out = []
    for x in tags if isinstance(tags, list) else []:
        try:
            out += _tags([str(x)])
        except ValueError:
            pass
    try:
        return _tags(out[:20])
    except ValueError:
        return []


def _is_db_ref(items, ref):
    return any(it["ref"] == ref and it["kind"] == "database" for it in items)


def _fix_files(blocks, fids, not_img=()):
    """Bild-/Datei-Bloecke ohne aufgeloeste Datei -> Absatz mit dem Namen; Bild, das keins ist -> Anhang (laut Plan
    is_image False oder beim Speichern nicht als Bild erkannt: not_img, z. B. ein SVG, das die Bereinigung ablehnt)."""
    from html import escape
    from saga.notes import _iter_blocks
    for b in _iter_blocks(blocks):
        if b.get("type") not in ("image", "attaches"):
            continue
        d = b.get("data") if isinstance(b.get("data"), dict) else {}
        f = d.get("file") if isinstance(d.get("file"), dict) else {}
        url = str(f.get("url") or "")
        if not url.startswith("/files/"):
            label = str(f.get("name") or d.get("caption") or d.get("title") or "")
            b["type"], b["data"] = "paragraph", {"text": escape(label, quote=False)[:300]}
            continue
        if b["type"] == "image" and (f.get("is_image") is False or url in not_img):
            b["type"], b["data"] = "attaches", {"file": {"url": url, "name": f.get("name") or "", "size": f.get("size") or 0,
                                                         "extension": str(f.get("name") or "").rsplit(".", 1)[-1][:10]},
                                                "title": f.get("name") or ""}
        f.pop("is_image", None)
    return blocks


def _insert_rows(run, nid, schema, it, ids, done, total, fids=None, bodies=None, deferred=None):
    """Zeilen einer Datenbank in Etappen anlegen (Werte geprueft mit _clean_props, Relationen ueber refs).
    fids: Datei-Schluessel -> ID (Datei-Eigenschaft: [{url: "$file:k", name}]); bodies: Liste fuer Zeilen-Inhalte
    (ref, body, pfad) - Zeilen mit body brauchen eine ref; deferred: Relationen auf noch fehlende Zeilen (spaeter)."""
    rows_fn = it.get("rows")
    if not rows_fn:
        return done
    uid, rep = run.uid, run.report
    by_id = {p["id"]: p for p in schema["props"]}
    now = _now()
    batch, i = [], 0
    own_files = set((fids or {}).values())

    from saga.notes import _rel_sync
    paired = any(p.get("type") == "relation" and p.get("pair") for p in schema["props"])

    def flush():
        if not batch:
            return
        with _db() as c, c:
            got = new_ids(c, len(batch))
            c.executemany("INSERT INTO note (id, uid, title, body, format, parent_id, sort, tags, kind, props, created, updated, updated_by, created_by) "
                          "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          [(rid, uid, title, json.dumps({"blocks": []}), "blocks", nid, s, "[]", "page", props, now, now, uid, uid)
                           for rid, (title, props, s, ref, _) in zip(got, batch)])
            for rid, (_, props, _, ref, later) in zip(got, batch):
                if ref:
                    ids[ref] = rid
                if paired and props:                        # zweiseitige Relationen: Gegenseite nachziehen
                    _rel_sync(c, uid, schema, rid, {}, json.loads(props))
                for pid, refs, path in later:
                    deferred.append((rid, schema, pid, refs, path))
            run.created.extend(got)
            tree_changed(c, uid, [nid], "updated")
        rep.counts["rows"] += len(batch)
        batch.clear()

    from saga.pages import _title_in
    rel = {p["id"] for p in schema["props"] if p["type"] == "relation"}
    fprops = {p["id"] for p in schema["props"] if p["type"] == "files"}
    for row in rows_fn():
        raw, later = {}, []
        for k, v in (row.get("props") or {}).items():
            if k in rel:                                    # nur Relationen haben refs
                rv = resolve(v, ids)
                if deferred is not None and isinstance(rv, list) and None in rv:
                    later.append((k, v, row.get("path") or row.get("title")))
                    rv = [x for x in rv if x is not None]
                v = rv
            elif k in fprops and isinstance(v, list):       # Datei-Eigenschaft: nur Dateien, die wirklich angelegt wurden
                v = [dict(x, url="/files/" + fids[x["url"][6:]]) for x in v
                     if isinstance(x, dict) and str(x.get("url", "")).startswith("$file:") and x["url"][6:] in (fids or {})]
            raw[k] = v
        clean = {}
        for k, v in raw.items():
            if k not in by_id:
                continue
            try:
                clean.update(_clean_props(schema, {k: v}, files=lambda xs: xs & own_files))
            except (ValueError, TypeError):
                rep.note(row.get("path") or row.get("title"), "bad_value", type=by_id[k]["type"])
        if row.get("body") and row.get("ref") and bodies is not None:
            bodies.append((row["ref"], row["body"], row.get("path") or row.get("title")))
        batch.append((_title_in(str(row.get("title") or ""))[:200], json.dumps(clean, ensure_ascii=False) if clean else None,
                      now + i * 1e-3, row.get("ref"), later))
        i += 1
        done += 1
        if len(batch) >= CHUNK:
            flush()
            run.step("rows", done, total)
    flush()
    run.step("rows", done, total, force=True)
    return done
