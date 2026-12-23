"""Postgres-Zugriff mit der Schnittstelle, die der Rest des Codes von sqlite3 kennt.

    with _db() as c, c:                      # Verbindung aus dem Pool + Transaktion (commit/rollback)
        c.execute("SELECT ... WHERE uid=?", (uid,)).fetchone()
        cur = c.execute("INSERT INTO note (...) VALUES (?,?)", (...)); cur.lastrowid

Uebersetzt wird einmal pro SQL-Text: ? -> %s, instr() -> strpos(), INSERT OR REPLACE -> ON CONFLICT,
INSERT in Tabellen mit id -> RETURNING id. Schema-Befehle (CREATE/ALTER/PRAGMA/DROP INDEX) gehen NICHT ueber
diese Schicht: Conn.execute lehnt sie mit einer Ausnahme ab (2477). Neue Tabellen und Aenderungen am Bestand kommen als
nummerierte Migration in MIGRATIONS (init_schema fuehrt sie beim Start aus, Bugs-DB 2976); SCHEMA ist der Bestand bis dahin.
Ausnahmefaelle ueber c.pg.execute oder eine eigene psycopg-Verbindung.
"""
from saga import sandbox as _sandbox  # 2915: Sandbox-Sperre auch fuer Werkzeuge, die nur db importieren
import atexit
import os
import re
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
from functools import lru_cache

import psycopg
from psycopg_pool import ConnectionPool

_sandbox.install()                    # (idempotent; schon beim Import gesetzt)

# DATABASE_URL, sonst aus POSTGRES_USER/PASSWORD/HOST/PORT/DB (Compose). Dieselbe Regel prueft die Sandbox (2928) beim
# Import: mit SAGA_SANDBOX=1 bricht der Start schon dort ab, wenn die Adresse nicht auf der Erlaubnisliste steht.
DATABASE_URL = _sandbox.env_dsn()[0]

_pool = None
_neben = None                         # 4323: Nebenverbindung nur fuer die Einstellungen (s. einstellungen_verbindung)
_sperr = None                         # 4345: Verbindungen, die nur eine Sperre halten (s. sperre)
_handle = None                        # 4345: neue Handles (s. handle_verbindung)
_pool_lock = threading.Lock()

# Tabellen mit Ganzzahl-Schluessel "id" -> INSERT liefert die neue id (cur.lastrowid)
ID_TABLES = {"task", "note", "note_version", "device_login", "cal_account", "app_token", "users", "groups",
             "service", "bookmark", "note_share", "note_comment", "notification", "chat",
             "push_sub", "push_queue", "push_stream_msg", "ai_history", "fed_invite", "fed_log", "fed_outbox", "backup_run",
             "user_backup_run", "import_run", "api_token", "webhook", "webhook_delivery", "job", "job_event", "job_change",
             "contact", "contact_addr", "oauth_grant", "raum_device"}
# INSERT OR REPLACE: Konfliktspalten je Tabelle
UPSERT_KEYS = {"immich_key": ("uid",), "bookorbit_link": ("uid",), "user_kv": ("uid", "k"), "fav": ("uid", "grp"), "setting": ("k",),
               "note_share": ("note_id", "target_type", "target"), "note_comment_seen": ("uid", "thread_id"),
               "chat_msg_key": ("msg_seq", "recipient"),
               "fed_person": ("principal",), "fed_inbound": ("peer_id", "note_id", "target_type", "target"),
               "fed_name_retired": ("name",), "task_source": ("uid", "db_id"), "row_done": ("note_id",)}


def pool():
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ConnectionPool(DATABASE_URL, min_size=1, max_size=int(os.environ.get("DB_POOL", "12")),
                                   kwargs={"autocommit": False}, open=True, timeout=15)
            if os.environ.get("SAGA_DB_WACHE"):
                _pool_wache(_pool, os.environ["SAGA_DB_WACHE"])
        return _pool


def _pool_wache(p, ziel):
    """Nur fuer Tests (SAGA_DB_WACHE=1 oder =<Datei>, 4345): meldet jede Pool-Verbindung, die ein Faden holt, waehrend er
    schon eine haelt - je Aufrufweg einmal, mit dem Weg der gehaltenen. Befristetes Holen (connect(timeout=...)) wird nicht
    gemeldet: es kann nicht zum Stau fuehren. Aendert nichts am Verhalten."""
    get, put = p.getconn, p.putconn
    stand, halter, gemeldet = threading.local(), {}, set()

    def weg():
        root = os.path.dirname(os.path.abspath(__file__)) + os.sep
        w = [f"{f.filename[len(root):]}:{f.name}:{f.lineno}" for f in traceback.extract_stack()[:-2]
             if f.filename.startswith(root) and f.filename != os.path.abspath(__file__) and f.name != "__call__"]
        return " > ".join(w[-8:]) or "?"

    def getconn(*a, **k):
        c = get(*a, **k)
        offen = getattr(stand, "offen", None)
        if offen is None:
            offen = stand.offen = []
        # nur, was dieser Faden wirklich noch haelt (ein anderer kann sie zurueckgegeben und neu geholt haben)
        offen[:] = [(k, m) for k, m in offen if halter.get(k, (None, ""))[0] is m]
        neu = weg()
        if offen and k.get("timeout", a[0] if a else None) is None:
            zeile = f"DB-WACHE: {neu}  || haelt: {halter[offen[0][0]][1]}"
            if zeile not in gemeldet:
                gemeldet.add(zeile)
                print(zeile, file=sys.stderr, flush=True)
                if ziel != "1":
                    with open(ziel, "a", encoding="utf-8") as f:
                        f.write(zeile + "\n")
        marke = object()
        halter[id(c)] = (marke, neu)
        offen.append((id(c), marke))
        return c

    def putconn(c, *a, **k):
        halter.pop(id(c), None)                    # auch wenn ein anderer Faden sie zurueckgibt
        put(c, *a, **k)

    p.getconn, p.putconn = getconn, putconn


@atexit.register
def pools_schliessen():
    """Alle Pools schliessen und vergessen - der naechste Zugriff oeffnet sie neu (Programmende; Tests, die die
    Datenbank wechseln)."""
    global _pool, _neben, _sperr, _handle
    with _pool_lock:
        alt, _pool, _neben, _sperr, _handle = (_pool, _neben, _sperr, _handle), None, None, None, None
    for p in alt:
        if p is not None:
            p.close(timeout=2)


def wait_ready(seconds=90):
    """Beim Start: warten, bis Postgres antwortet (Compose startet beide gleichzeitig)."""
    end = time.time() + seconds
    while True:
        try:
            with psycopg.connect(DATABASE_URL, connect_timeout=3) as c:
                c.execute("SELECT 1")
                return
        except psycopg.OperationalError as ex:
            if time.time() > end:
                raise SystemExit(f"Saga: Datenbank nicht erreichbar: {ex}")
            time.sleep(1.5)


_DDL = re.compile(r"^\s*(CREATE\s|ALTER\s|PRAGMA\s|DROP\s+INDEX)", re.I)
_UPSERT = re.compile(r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+(\w+)\s*\(([^)]*)\)", re.I)
_IGNORE = re.compile(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", re.I)
_INSERT = re.compile(r"^\s*INSERT\s+INTO\s+(\w+)", re.I)


@lru_cache(maxsize=2048)
def translate(sql):
    """-> (pg_sql, skip, returning_id). skip=True: Schema-Befehl, nicht ausfuehrbar - Conn.execute lehnt ihn ab (2477);
    nur tests/pgshim (sqlite3-Attrappe fuer Alt-Tests) nutzt das Ueberspringen noch bewusst."""
    if _DDL.match(sql):
        return "", True, False
    s = sql
    s = re.sub(r"\binstr\(", "strpos(", s, flags=re.I)
    m = _UPSERT.match(s)
    if m:
        table, cols = m.group(1).lower(), [c.strip() for c in m.group(2).split(",")]
        keys = UPSERT_KEYS.get(table)
        if not keys:
            raise ValueError(f"INSERT OR REPLACE ohne bekannte Schluessel: {table}")
        upd = ", ".join(f"{c}=EXCLUDED.{c}" for c in cols if c not in keys) or f"{keys[0]}=EXCLUDED.{keys[0]}"
        s = re.sub(r"^\s*INSERT\s+OR\s+REPLACE\s+INTO", "INSERT INTO", s, flags=re.I)
        s = s.rstrip().rstrip(";") + f" ON CONFLICT ({', '.join(keys)}) DO UPDATE SET {upd}"
    elif _IGNORE.match(s):
        s = _IGNORE.sub("INSERT INTO ", s).rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    returning = False
    m = _INSERT.match(s)
    if m and m.group(1).lower() in ID_TABLES and "returning" not in s.lower():
        s = s.rstrip().rstrip(";") + " RETURNING id"
        returning = True
    s = s.replace("%", "%%").replace("?", "%s")
    return s, False, returning


def _ddl_error(sql):
    return ValueError("Schema-Befehl (CREATE/ALTER/PRAGMA/DROP INDEX) ueber db.Conn.execute: bliebe ohne Wirkung. "
                      "Neue Tabellen und Aenderungen gehoeren als nummerierte Migration in MIGRATIONS (db.py); "
                      "Ausnahmen ueber c.pg.execute: "
                      + sql.strip()[:80])


def _fix(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    return v


def _fix_row(r):
    if r is None:
        return None
    return tuple(_fix(v) for v in r) if any(isinstance(v, Decimal) for v in r) else r


_BAD_CHARS = re.compile("[\x00\ud800-\udfff]")


def clean_str(s):
    """NUL entfernen, einzelne UTF-16-Surrogate (kaputte Emoji) durch U+FFFD ersetzen - Postgres/UTF-8 nehmen beides nicht."""
    return _BAD_CHARS.sub(lambda m: "" if m.group() == "\x00" else "\ufffd", s) if _BAD_CHARS.search(s) else s


# Einzeilige Anzeige-Texte (Titel, Namen): Steuerzeichen, Richtungs-Overrides/-Isolates (Spoofing wie "txt.exe" rueckwaerts)
# und unsichtbare Zeichen entfernen (BUG-038). ZWJ/ZWNJ (Emoji-Folgen, Persisch) und LRM/RLM bleiben.
_LINE_BAD = re.compile("[\x00-\x1f\x7f-\x9f\u200b\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff\ud800-\udfff]")


# "ASCII-Smuggling" (3481): Tag-Zeichen U+E0000-E007F und Variantenselektoren tragen unsichtbaren Text. Legitim bleibt:
# eine Flaggen-Folge (Fahne U+1F3F4 + 2-8 Tags + Abschluss U+E007F, z. B. England), je EIN Selektor FE00-FE0F direkt nach
# einem Zeichen ab U+2070 (Emoji, Symbole, CJK ...; dazu Ziffer, # * (c) (R), Myanmar, Anfuehrungszeichen) und je EIN IVS-Selektor E0100-E01EF nach einem CJK-Zeichen.
_SMUGGLE = re.compile("[\U000e0000-\U000e007f\ufe00-\ufe0f\U000e0100-\U000e01ef]")
_FLAGGE = re.compile("[\U000e0020-\U000e007e]{2,8}\U000e007f")
_VS_BMP = "\ufe00\ufe01\ufe02\ufe03\ufe04\ufe05\ufe06\ufe07\ufe08\ufe09\ufe0a\ufe0b\ufe0c\ufe0d\ufe0e\ufe0f"


def _vs_basis_ok(c):
    o = ord(c)
    if c in "#*0123456789\u00a9\u00ae" or o in (0x203c, 0x2049):
        return True
    if 0x1000 <= o <= 0x109f or o in (0x2018, 0x2019, 0x201c, 0x201d):   # Myanmar, Anfuehrungszeichen (StandardizedVariants)
        return True
    return o >= 0x2070 and not (0xe000 <= o <= 0xf8ff or 0xfe00 <= o <= 0xfe0f or 0xe0000 <= o <= 0xe01ef)


def _cjk(c):
    o = ord(c)
    return 0x3400 <= o <= 0x4dbf or 0x4e00 <= o <= 0x9fff or 0xf900 <= o <= 0xfaff or 0x20000 <= o <= 0x3134f


def _unsichtbar(s):
    out, i = [], 0
    while i < len(s):
        c = s[i]
        o = ord(c)
        if 0xe0000 <= o <= 0xe007f:
            m = _FLAGGE.match(s, i) if out and out[-1] == "\U0001f3f4" else None
            if m:
                out.append(m.group()); i = m.end(); continue
        elif c in _VS_BMP:
            if out and out[-1][-1] not in _VS_BMP and _vs_basis_ok(out[-1][-1]):
                out.append(c)
        elif 0xe0100 <= o <= 0xe01ef:
            if out and _cjk(out[-1][-1]):
                out.append(c)
        else:
            out.append(c)
        i += 1
    return "".join(out)


def clean_line(s):
    s = str(s)
    if _LINE_BAD.search(s):
        s = _LINE_BAD.sub(lambda m: " " if m.group() in "\t\n\r\x0b\x0c\x85" else "\ufffd" if "\ud800" <= m.group() <= "\udfff" else "", s)
    return _unsichtbar(s) if _SMUGGLE.search(s) else s


def _arg(a):
    if isinstance(a, str):
        return clean_str(a)                  # letzte Sicherung (BUG-007/008): sonst DataError/UnicodeEncodeError -> 500
    return int(a) if isinstance(a, bool) else a


_NUMERIC = 1700                      # Postgres-Typ numeric - nur daraus macht psycopg Decimal


class Cursor:
    def __init__(self, cur=None, lastrowid=None):
        self._cur, self.lastrowid = cur, lastrowid
        self.rowcount = cur.rowcount if cur is not None else 0
        self._rows = None

    def _fix(self):
        """Muessen Zeilen umgewandelt werden (Decimal -> int/float)? Nur, wenn eine Spalte numeric ist - sonst die Zeilen
        unveraendert durchreichen (grosse Listen: keine Python-Schleife ueber jeden Wert)."""
        return any(d.type_code == _NUMERIC for d in self._cur.description)

    def fetchone(self):
        if self._rows is not None:
            return self._rows.pop(0) if self._rows else None
        if self._cur is None or self._cur.description is None:
            return None
        r = self._cur.fetchone()
        return _fix_row(r) if self._fix() else r

    def fetchall(self):
        if self._rows is not None:
            r, self._rows = self._rows, []
            return r
        if self._cur is None or self._cur.description is None:
            return []
        rows = self._cur.fetchall()
        return [_fix_row(r) for r in rows] if self._fix() else rows

    def __iter__(self):
        return iter(self.fetchall())


# 4220: Schreibwache - wird je Transaktion vor dem ersten Schreiben in die Tabelle note gerufen (wache(c), merkt sich dort den
# alten Stand) und liefert die Pruefung, die unmittelbar vor dem Commit laeuft (Ausnahme: Rollback). So gilt sie fuer jeden
# Schreibweg, ohne dass er sie kennen muss. Gesetzt wird sie bei der Token-Anmeldung (saga.api_v1).
_WACHE = ContextVar("saga_schreibwache", default=None)
_GEMEINSAM = ContextVar("saga_db_gemeinsam", default=None)
_NOTE_SCHREIBT = re.compile(r"\b(?:UPDATE|INSERT\s+(?:OR\s+\w+\s+)?INTO)\s+note\b", re.I)


def setze_schreibwache(wache):
    """Fuer den Rest des laufenden Kontexts (eine Anfrage)."""
    _WACHE.set(wache)


@contextmanager
def schreibwache(wache):
    tok = _WACHE.set(wache)
    try:
        yield
    finally:
        _WACHE.reset(tok)


@contextmanager
def gemeinsam():
    """Alles im with-Block laeuft in EINER Transaktion: connect() liefert dieselbe Verbindung, inneres "with c:" wird zum
    Savepoint, commit() wartet bis zum Ende. Verlaesst eine Ausnahme den Block, bleibt nichts zurueck."""
    if _GEMEINSAM.get() is not None:
        yield
        return
    with connect() as c:
        c.gemeinsam = True
        tok = _GEMEINSAM.set(c)
        try:
            yield
        except BaseException:
            c.gemeinsam = False
            c.rollback()
            raise
        finally:
            _GEMEINSAM.reset(tok)
        c.gemeinsam = False
        c.commit()


@contextmanager
def einstellungen_verbindung():
    """Zum Lesen der Einstellungen (auth.settings) und der Titelbild-Galerie (covers, 4347): eine eigene Verbindung
    ausserhalb des Pools. Nachgeladen wird naemlich auch, waehrend der Aufrufer schon eine Pool-Verbindung haelt - eine zweite aus demselben Pool liesse bei vollem Pool
    alle aufeinander warten (4323). Wer hier wartet, wartet nur auf ein kurzes Laden, das sonst nichts braucht.
    In gemeinsam() wie connect(): die gemeinsame Verbindung (eigene Aenderungen sichtbar)."""
    global _neben
    geteilt = _GEMEINSAM.get()
    if geteilt is not None:
        yield geteilt
        return
    with _pool_lock:
        if _neben is None:
            _neben = ConnectionPool(DATABASE_URL, min_size=1, max_size=1, kwargs={"autocommit": False}, open=True, timeout=15)
    with _neben.connection() as pg:
        try:
            yield Conn(pg)
        finally:
            if pg.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                pg.rollback()


@contextmanager
def handle_verbindung():
    """Zum Anlegen eines Handles (federation._handle_durable, 4345): eigene Verbindung ausserhalb des Pools. Der Aufrufer
    haelt schon eine und liest oft nur - in seiner Transaktion verfiele der neue Handle, waere aber schon an die andere
    Instanz gemeldet. Eigener Pool, weil hier bis zu 2 s auf eine Zeilensperre gewartet wird. In gemeinsam() wie connect()."""
    global _handle
    geteilt = _GEMEINSAM.get()
    if geteilt is not None:
        yield geteilt
        return
    with _pool_lock:
        if _handle is None:
            _handle = ConnectionPool(DATABASE_URL, min_size=0, max_size=2, kwargs={"autocommit": False}, open=True, timeout=15)
    with _handle.connection() as pg:
        try:
            yield Conn(pg)
        finally:
            if pg.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                pg.rollback()


_sperr_lokal = threading.local()      # Sperr-Verbindung dieses Fadens (verschachtelte Sperren teilen sie sich)


@contextmanager
def sperre(name):
    """Sperre ueber Prozesse und Faeden (pg_advisory_lock) fuer lange Ablaeufe, die selbst Pool-Verbindungen holen (4345):
    die Sperre haelt eine Verbindung aus einem eigenen Pool, sonst warteten bei vollem Pool alle aufeinander. Nicht
    betreten, waehrend man schon eine Pool-Verbindung haelt. Eine innere Sperre desselben Fadens nutzt dieselbe Verbindung -
    sonst staute sich derselbe Fehler im Sperr-Pool. Wartet hoechstens 15 s auf einen freien Platz."""
    global _sperr
    aussen = getattr(_sperr_lokal, "pg", None)
    if aussen is not None:
        with _halte(aussen, name):
            yield
        return
    with _pool_lock:
        if _sperr is None:
            _sperr = ConnectionPool(DATABASE_URL, min_size=0, max_size=int(os.environ.get("DB_POOL", "12")),
                                    kwargs={"autocommit": True}, open=True, timeout=15)
    with _sperr.connection() as pg:
        _sperr_lokal.pg = pg
        try:
            with _halte(pg, name):
                yield
        finally:
            _sperr_lokal.pg = None


@contextmanager
def _halte(pg, name):
    pg.execute("SELECT pg_advisory_lock(hashtext(%s))", (name,))
    try:
        yield
    finally:
        pg.execute("SELECT pg_advisory_unlock(hashtext(%s))", (name,))


def nicht_gemeinsam(was):
    """Fuer alles, was ausserhalb der Datenbank etwas anlegt (Dateien): in gemeinsam() verboten - ein Rollback naehme die
    Zeile mit und liesse die Datei ohne Zeile liegen (kein Kontingent, kein Aufraeumen). Vorher erledigen."""
    if _GEMEINSAM.get() is not None:
        raise RuntimeError(was + ": nicht innerhalb von db.gemeinsam()")


class Conn:
    """sqlite3-aehnliche Verbindung. 'with c:' = Transaktion (commit bei Erfolg, sonst rollback)."""

    def __init__(self, pg):
        self.pg = pg
        self._after = []
        self._before = []
        self.tx = {}                                  # Ablage fuer die laufende Transaktion (mit Commit/Rollback geleert)
        self.gemeinsam = False                        # s. gemeinsam()
        self._teile = []
        self._nr = 0

    def after_commit(self, fn):
        """fn() nach dem naechsten erfolgreichen Commit aufrufen (Live-Ereignisse: erst senden, wenn die Aenderung
        wirklich gespeichert ist). Bei Rollback verworfen."""
        self._after.append(fn)

    def before_commit(self, fn):
        """fn() unmittelbar vor dem naechsten Commit aufrufen, noch in der Transaktion - z. B. gesammelte Schreibzugriffe in
        fester Reihenfolge am Ende (Sperren kurz und ohne Verklemmung, Bugs-DB 2364). Fehler: Rollback, die Ausnahme geht an
        den Aufrufer. Bei Rollback verworfen (auch ein Savepoint-Rollback nimmt schon vorgemerkte fn nicht zurueck)."""
        self._before.append(fn)

    def execute(self, sql, args=()):
        q, skip, returning = translate(sql)
        if skip:
            raise _ddl_error(sql)
        self._bewachen(sql)
        cur = self.pg.cursor()
        cur.execute(q, tuple(_arg(a) for a in args))
        if returning:
            row = cur.fetchone()
            c = Cursor(cur, row[0] if row else None)
            c.rowcount = 1
            return c
        return Cursor(cur)

    def executemany(self, sql, seq):
        q, skip, returning = translate(sql)
        if skip:
            raise _ddl_error(sql)
        if returning:
            q = q[: -len(" RETURNING id")]
        self._bewachen(sql)
        cur = self.pg.cursor()
        cur.executemany(q, [tuple(_arg(a) for a in args) for args in seq])
        return Cursor(cur)

    def stand_davor(self, sql):
        """Abfrage jetzt festlegen, spaeter lesen (einmal, .fetchall(), dann .close()): ein Cursor sieht den Stand beim
        Festlegen, auch nach spaeteren eigenen Schreibzugriffen. current_setting() im WHERE wird erst beim Lesen
        ausgewertet - so lassen sich die gefragten Zeilen nachtraeglich bestimmen. Nur innerhalb der Transaktion."""
        self._nr += 1
        cur = self.pg.cursor(name=f"saga_davor_{self._nr}")
        cur.execute(translate(sql)[0])
        return cur

    def _bewachen(self, sql):
        wache = _WACHE.get()
        if wache is not None and "wache" not in self.tx and _NOTE_SCHREIBT.search(sql):
            self.before_commit(wache(self))
            self.tx["wache"] = True                   # erst danach: scheitert das Merken, versucht es das naechste Schreiben neu

    @contextmanager
    def savepoint(self):
        """Teil einer Transaktion, der scheitern darf: bei Fehler nur bis hierher zurueck (die Transaktion bleibt nutzbar)."""
        cur = self.pg.cursor()
        cur.execute("SAVEPOINT saga_sp")
        try:
            yield self
        except BaseException:
            cur.execute("ROLLBACK TO SAVEPOINT saga_sp")
            cur.execute("RELEASE SAVEPOINT saga_sp")
            raise
        cur.execute("RELEASE SAVEPOINT saga_sp")

    def commit(self):
        if self.gemeinsam:
            return
        if self.pg.info.transaction_status == psycopg.pq.TransactionStatus.INERROR:
            # Ein Fehler wurde abgefangen, die Transaktion ist aber kaputt: Postgres wuerde beim COMMIT still zurueckrollen
            # - dann darf der Aufrufer nicht "ok" melden (BUG-009)
            self.rollback()
            raise RuntimeError("Transaktion abgebrochen (vorheriger Datenbankfehler) - nichts gespeichert")
        while self._before:
            fns, self._before = self._before, []
            try:
                for fn in fns:
                    fn()
            except BaseException:
                self.rollback()
                raise
        self.pg.commit()
        self.tx = {}
        fns, self._after = self._after, []
        for fn in fns:
            try:
                fn()
            except Exception as ex:  # noqa: BLE001 - Nachlauf (z. B. Live-Ereignis) darf den Commit nicht nachtraeglich scheitern lassen
                print(f"db: after_commit: {type(ex).__name__}: {ex}", flush=True)

    def rollback(self):
        self._after = []
        self._before = []
        self.tx = {}
        self.pg.rollback()

    def __enter__(self):
        if self.gemeinsam:
            teil = self.savepoint()
            teil.__enter__()
            self._teile.append(teil)
        return self

    def __exit__(self, et, ev, tb):
        if self.gemeinsam:
            return self._teile.pop().__exit__(et, ev, tb)
        if et is None:
            self.commit()
        else:
            self.rollback()
        return False


def _local_stamp():
    """Zeitstempel fuer Dateinamen in der Zeitzone des Servers (TIMEZONE, wie im Admin-Bereich) statt UTC (BUG-091)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    try:
        tz = ZoneInfo(os.environ.get("TIMEZONE", "Europe/Berlin"))
    except Exception:  # noqa: BLE001 - unbekannte Zone: wie bisher
        return time.strftime("%Y%m%d-%H%M%S")
    return datetime.now(tz).strftime("%Y%m%d-%H%M%S")


@contextmanager
def connect(timeout=None):
    """timeout (Sekunden): hoechstens so lange auf einen freien Platz warten (dann PoolTimeout) - fuer Nebenarbeiten,
    die auch ausfallen duerfen, waehrend der Aufrufer schon eine Verbindung haelt (4345)."""
    geteilt = _GEMEINSAM.get()
    if geteilt is not None:
        yield geteilt
        return
    with pool().connection(timeout=timeout) as pg:
        try:
            yield Conn(pg)
        finally:
            if pg.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                pg.rollback()                    # nicht bestaetigte Aenderungen verwerfen (wie sqlite ohne commit)


SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_version (v INTEGER NOT NULL);

-- Benutzer, Gruppen, Einstellungen -------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id BIGSERIAL PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,              -- = uid in allen Daten-Tabellen (klein geschrieben)
    display_name TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    password_hash TEXT,                          -- nur lokale Konten
    source TEXT NOT NULL DEFAULT 'local',        -- local | ldap | oidc
    ext_id TEXT,                                 -- LDAP-DN bzw. OIDC "sub"
    is_admin INTEGER NOT NULL DEFAULT 0,
    disabled INTEGER NOT NULL DEFAULT 0,
    created DOUBLE PRECISION NOT NULL,
    last_login DOUBLE PRECISION,
    pw_changed DOUBLE PRECISION,
    logout_at DOUBLE PRECISION                    -- Admin: "ueberall abmelden" (aeltere Sitzungen ungueltig)
);
CREATE TABLE IF NOT EXISTS groups (
    id BIGSERIAL PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,                   -- klein geschrieben, z. B. s_nextcloud
    description TEXT NOT NULL DEFAULT '',
    created DOUBLE PRECISION NOT NULL
);
CREATE TABLE IF NOT EXISTS user_group (          -- lokale Mitgliedschaften (Admin-Bereich)
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    group_id BIGINT NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, group_id)
);
CREATE TABLE IF NOT EXISTS user_ext_group (      -- aus LDAP/OIDC bei der Anmeldung uebernommen
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    PRIMARY KEY (user_id, name)
);
CREATE TABLE IF NOT EXISTS setting (k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS login_fail (key TEXT NOT NULL, ts DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS login_fail_key ON login_fail (key, ts);
CREATE TABLE IF NOT EXISTS login_lock (              -- 2.4: harte Sperre nach sehr vielen Fehlversuchen ueber viele Adressen (auth.py)
    username TEXT PRIMARY KEY, since DOUBLE PRECISION NOT NULL, until DOUBLE PRECISION NOT NULL,
    fails INTEGER NOT NULL DEFAULT 0, ips INTEGER NOT NULL DEFAULT 0);

-- Dienste (Admin) und Lesezeichen (je Benutzer) --------------------------------------------
CREATE TABLE IF NOT EXISTS service (
    id BIGSERIAL PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,                   -- Gruppen-Kennung + slug = Zugangsgruppe (z. B. s_nextcloud)
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT '',               -- selfh.st-Symbol
    category TEXT NOT NULL DEFAULT 'Dienste',
    extra_groups TEXT NOT NULL DEFAULT '[]',     -- weitere Gruppen (JSON-Liste)
    everyone INTEGER NOT NULL DEFAULT 0,         -- fuer alle angemeldeten Benutzer
    check_status INTEGER NOT NULL DEFAULT 1,
    sort INTEGER NOT NULL DEFAULT 0,
    created DOUBLE PRECISION NOT NULL
);
CREATE TABLE IF NOT EXISTS bookmark (
    id BIGSERIAL PRIMARY KEY,
    uid TEXT NOT NULL,
    name TEXT NOT NULL,
    url TEXT NOT NULL,
    icon TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'Lesezeichen',
    sort DOUBLE PRECISION NOT NULL DEFAULT 0,
    created DOUBLE PRECISION NOT NULL
);
CREATE INDEX IF NOT EXISTS bookmark_uid ON bookmark (uid);
CREATE TABLE IF NOT EXISTS fav (uid TEXT NOT NULL, grp TEXT NOT NULL, ts DOUBLE PRECISION, PRIMARY KEY (uid, grp));

-- Aufgaben, Seiten, Dateien (wie bisher, je uid) -------------------------------------------
CREATE TABLE IF NOT EXISTS task (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, text TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0, due TEXT, created DOUBLE PRECISION NOT NULL, done_at DOUBLE PRECISION,
    prio INTEGER NOT NULL DEFAULT 2, repeat TEXT, rep_anchor TEXT, next_id BIGINT);
CREATE INDEX IF NOT EXISTS task_uid ON task (uid);
CREATE TABLE IF NOT EXISTS note (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '', created DOUBLE PRECISION NOT NULL, updated DOUBLE PRECISION NOT NULL,
    icon TEXT, parent_id BIGINT, format TEXT NOT NULL DEFAULT 'text', sort DOUBLE PRECISION, tags TEXT,
    pinned INTEGER NOT NULL DEFAULT 0, deleted_at DOUBLE PRECISION, is_template INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'page', schema TEXT, props TEXT, cover TEXT, cover_pos DOUBLE PRECISION,
    wide INTEGER NOT NULL DEFAULT 0, rev INTEGER NOT NULL DEFAULT 0, archived DOUBLE PRECISION,
    locked INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS note_uid ON note (uid);
CREATE INDEX IF NOT EXISTS note_parent ON note (uid, parent_id);
-- Papierkorb (Frist, Liste, Leeren): nur die wenigen geloeschten Zeilen. Reiner Zusatz-Index, SCHEMA laeuft bei jedem
-- Start - daher ohne Migration; aeltere Versionen ignorieren ihn.
CREATE INDEX IF NOT EXISTS note_trash ON note (uid, deleted_at) WHERE deleted_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS note_version (
    id BIGSERIAL PRIMARY KEY, note_id BIGINT NOT NULL, uid TEXT NOT NULL,
    title TEXT, body TEXT, format TEXT, created DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS note_version_note ON note_version (uid, note_id);
-- 2.5 (P3 Stufe 1, saga.merge): Basisstaende fuer das Zusammenfuehren - jede gespeicherte Revision der letzten 24 h,
-- hoechstens 30 je Seite (saga.notes.keep_base). Nur Ableitung: fehlt ein Stand, gilt beim Speichern der 409-Weg.
-- sent/sent_title: wurde beim Speichern zusammengefuehrt, die eingereichte Fassung (Basis fuer "base: sent"/"bases").
CREATE TABLE IF NOT EXISTS note_base (
    note_id BIGINT NOT NULL, rev INTEGER NOT NULL, title TEXT, body TEXT, format TEXT, sent TEXT, sent_title TEXT,
    created DOUBLE PRECISION NOT NULL, PRIMARY KEY (note_id, rev));
-- 2.5 (P3 Stufe 2, saga/collab.py): CRDT-Zustand je Seite (Yjs-Binaerformat), nur solange live bearbeitet wird.
-- model/schema_ver: Dokumentmodell (saga/collab_model.py) - passt es nicht mehr, wird der Zustand verworfen und neu aus
-- note.body aufgebaut (neue gen: Clients verwerfen ihren Stand). rev/base: note.rev und Inhalt beim letzten Abgleich
-- (materialisiert bzw. uebernommen), updated > mat: Aenderungen noch nicht in note.body (nach Neustart nachholen).
-- owners: Yjs-client_id -> Konto (niemand schreibt unter der Kennung eines anderen). log: angenommene Updates seit der
-- letzten Verdichtung (vor dem Verteilen geschrieben).
CREATE TABLE IF NOT EXISTS note_crdt (
    note_id BIGINT PRIMARY KEY, model TEXT NOT NULL, schema_ver INTEGER NOT NULL, gen TEXT NOT NULL, state BYTEA NOT NULL,
    sv BYTEA NOT NULL, rev INTEGER NOT NULL, base TEXT, base_title TEXT, updated DOUBLE PRECISION NOT NULL,
    mat DOUBLE PRECISION NOT NULL DEFAULT 0, used DOUBLE PRECISION NOT NULL, owners TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS note_crdt_log (
    note_id BIGINT NOT NULL, seq BIGINT NOT NULL, upd BYTEA NOT NULL, uid TEXT, at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (note_id, seq));
CREATE TABLE IF NOT EXISTS file (
    id TEXT PRIMARY KEY, uid TEXT NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL,
    size BIGINT NOT NULL, is_image INTEGER NOT NULL, created DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS file_uid ON file (uid);

-- App-Anmeldung, Schluessel, Verbindungen ----------------------------------------------------
CREATE TABLE IF NOT EXISTS pair_code (            -- Anmeldung einer App per QR-Code (einmalig, 2 Minuten; Zustaende: Migration 59)
    hash TEXT PRIMARY KEY, pid TEXT NOT NULL UNIQUE, uid TEXT NOT NULL, name TEXT, created DOUBLE PRECISION NOT NULL,
    expires DOUBLE PRECISION NOT NULL, used_by TEXT, used_at DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS app_code (
    hash TEXT PRIMARY KEY, uid TEXT NOT NULL, name TEXT, challenge TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS device_login (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, uname TEXT, name TEXT NOT NULL, hash TEXT NOT NULL UNIQUE,
    prefix TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, last_used DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS app_token (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, name TEXT NOT NULL, hash TEXT NOT NULL UNIQUE,
    prefix TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, last_used DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS user_kv (uid TEXT NOT NULL, k TEXT NOT NULL, v TEXT, PRIMARY KEY (uid, k));
CREATE TABLE IF NOT EXISTS immich_key (
    uid TEXT PRIMARY KEY, secret TEXT NOT NULL, name TEXT, created DOUBLE PRECISION, base_url TEXT);
CREATE TABLE IF NOT EXISTS bookorbit_link (
    uid TEXT PRIMARY KEY, base_url TEXT NOT NULL, account TEXT, secret TEXT, state TEXT NOT NULL DEFAULT 'ok',
    refresh_exp DOUBLE PRECISION, created DOUBLE PRECISION, refreshed DOUBLE PRECISION, updated DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS cal_account (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, label TEXT, base_url TEXT NOT NULL, username TEXT NOT NULL,
    secret TEXT NOT NULL, calendars TEXT NOT NULL DEFAULT '[]', created DOUBLE PRECISION, updated DOUBLE PRECISION);

-- Veroeffentlichen (1.2): oeffentlicher Name je Konto (nie der Anmeldename) und veroeffentlichte Seiten -----------
CREATE TABLE IF NOT EXISTS public_name (
    uid TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, created DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS note_publish (
    note_id BIGINT PRIMARY KEY, uid TEXT NOT NULL, slug TEXT NOT NULL,
    children INTEGER NOT NULL DEFAULT 0,          -- Unterseiten mit veroeffentlichen
    indexable INTEGER NOT NULL DEFAULT 0,         -- Suchmaschinen erlauben (sonst noindex)
    profile INTEGER NOT NULL DEFAULT 0,           -- Profilseite unter /@name (hoechstens eine je Konto)
    created DOUBLE PRECISION, updated DOUBLE PRECISION,
    active INTEGER NOT NULL DEFAULT 1,            -- 0 = beendet/zurueckgezogen: Einstellungen und Adresse bleiben reserviert
    withdrawn_at DOUBLE PRECISION, withdrawn_by TEXT,   -- wann/von wem beendet ('user' oder 'admin')
    UNIQUE (uid, slug));

-- Teilen und Kommentare (1.3): Freigaben einer Seite an Konten/Gruppen (gelten fuer alle Unterseiten), Kommentare an Bloecken
CREATE TABLE IF NOT EXISTS note_share (
    id BIGSERIAL PRIMARY KEY, note_id BIGINT NOT NULL, owner_uid TEXT NOT NULL,
    target_type TEXT NOT NULL,                    -- 'user' (Benutzername) | 'group' (Gruppenname, lokal oder LDAP/OIDC)
    target TEXT NOT NULL, role TEXT NOT NULL,     -- 'view' | 'comment' | 'edit'
    created DOUBLE PRECISION, created_by TEXT,
    UNIQUE (note_id, target_type, target));
CREATE INDEX IF NOT EXISTS note_share_target ON note_share (target_type, target);
CREATE INDEX IF NOT EXISTS note_share_owner ON note_share (owner_uid);
CREATE TABLE IF NOT EXISTS note_comment (
    id BIGSERIAL PRIMARY KEY, note_id BIGINT NOT NULL, owner_uid TEXT NOT NULL,   -- owner_uid = Eigentuemer der Seite
    block_id TEXT NOT NULL DEFAULT '',            -- '' = Kommentar zur ganzen Seite
    thread_id BIGINT,                             -- NULL = Anfang einer Unterhaltung, sonst deren id
    uid TEXT,                                     -- Verfasser (NULL = Konto geloescht)
    body TEXT NOT NULL,                           -- Klartext, hoechstens 2000 Zeichen
    created DOUBLE PRECISION NOT NULL, edited DOUBLE PRECISION,
    resolved_at DOUBLE PRECISION, resolved_by TEXT);
CREATE INDEX IF NOT EXISTS note_comment_note ON note_comment (note_id, thread_id);
CREATE INDEX IF NOT EXISTS note_comment_uid ON note_comment (uid, created);
CREATE INDEX IF NOT EXISTS note_comment_owner ON note_comment (owner_uid, note_id);
CREATE INDEX IF NOT EXISTS note_comment_thread ON note_comment (thread_id);   -- Antworten je Unterhaltung (Ungelesen-Abfrage)
CREATE TABLE IF NOT EXISTS note_comment_seen (
    uid TEXT NOT NULL, thread_id BIGINT NOT NULL, seen_at DOUBLE PRECISION NOT NULL, PRIMARY KEY (uid, thread_id));

-- Benachrichtigungen (1.4): je Empfaenger (uid); Titel/Namen/Auszuege werden erst beim Lesen und nur mit Zugriff
-- ermittelt (nichts davon steht hier). 90 Tage aufbewahrt (saga.notify.purge).
CREATE TABLE IF NOT EXISTS notification (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL,
    kind TEXT NOT NULL,                           -- share.added | share.role | comment.new | comment.reply | comment.mention | publish.withdrawn
    actor_uid TEXT,                               -- wer es ausgeloest hat (NULL = Konto geloescht / Admin)
    note_id BIGINT, comment_id BIGINT,            -- betroffene Seite, (neuester) Kommentar
    data TEXT NOT NULL DEFAULT '{}',              -- JSON: Rolle, Unterhaltung, Anzahl gebuendelter Kommentare ...
    created DOUBLE PRECISION NOT NULL, read_at DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS notification_uid ON notification (uid, id DESC);
CREATE INDEX IF NOT EXISTS notification_unread ON notification (uid) WHERE read_at IS NULL;
CREATE INDEX IF NOT EXISTS notification_created ON notification (created);

-- Chat mit Ende-zu-Ende-Verschluesselung (1.5): der Server speichert nur oeffentliche Schluessel, das mit dem
-- Wiederherstellungsschluessel verschluesselte Schluessel-Buendel, Ciphertexte und versiegelte Inhaltsschluessel
-- (Format siehe saga/chat.py). Kein Klartext, keine privaten Schluessel.
CREATE TABLE IF NOT EXISTS chat_identity (
    uid TEXT PRIMARY KEY, ident_pub TEXT NOT NULL, backup_pub TEXT NOT NULL, backup_sig TEXT NOT NULL,
    bundle TEXT NOT NULL,                         -- JSON {v, kdf, ops, mem, salt, nonce, ct} (verschluesselt)
    created DOUBLE PRECISION NOT NULL, updated DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS chat_device (
    id TEXT PRIMARY KEY, uid TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
    enc_pub TEXT NOT NULL, sign_pub TEXT NOT NULL, sig TEXT NOT NULL,   -- sig = Zertifikat (vom Identitaetsschluessel signiert)
    created DOUBLE PRECISION NOT NULL, last_seen DOUBLE PRECISION, revoked_at DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS chat_device_uid ON chat_device (uid);
CREATE TABLE IF NOT EXISTS chat (
    id BIGSERIAL PRIMARY KEY,
    kind TEXT NOT NULL,                           -- dm | group (Saga-Gruppe) | free (freie Gruppe) | page (Seite)
    dm_key TEXT UNIQUE,                           -- dm: "a|b" (sortiert)
    group_name TEXT, note_id BIGINT,
    created_by TEXT, created DOUBLE PRECISION NOT NULL,
    retention_s BIGINT NOT NULL DEFAULT 0,        -- 0 = unbegrenzt (Admin-Hoechstwert gilt zusaetzlich)
    title_seq BIGINT,                             -- free: Nachricht (kind 'title') mit dem verschluesselten Namen
    last_seq BIGINT NOT NULL DEFAULT 0, last_at DOUBLE PRECISION);
CREATE UNIQUE INDEX IF NOT EXISTS chat_group_u ON chat (group_name) WHERE kind = 'group';
CREATE UNIQUE INDEX IF NOT EXISTS chat_page_u ON chat (note_id) WHERE kind = 'page';
CREATE TABLE IF NOT EXISTS chat_member (
    chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE, uid TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member',          -- admin (freie Gruppe: Ersteller) | member
    joined DOUBLE PRECISION NOT NULL, left_at DOUBLE PRECISION,
    muted INTEGER NOT NULL DEFAULT 0, last_read BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (chat_id, uid));
CREATE INDEX IF NOT EXISTS chat_member_uid ON chat_member (uid);
CREATE TABLE IF NOT EXISTS chat_msg (
    seq BIGSERIAL PRIMARY KEY, id TEXT NOT NULL UNIQUE,
    chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'msg',             -- msg | title
    sender_uid TEXT, sender_device TEXT NOT NULL, ts BIGINT NOT NULL,
    created DOUBLE PRECISION NOT NULL, expires_at DOUBLE PRECISION,
    body_ct TEXT NOT NULL, sig TEXT NOT NULL, reply_to TEXT, size INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS chat_msg_chat ON chat_msg (chat_id, seq);
CREATE INDEX IF NOT EXISTS chat_msg_sender ON chat_msg (sender_uid, created);
CREATE INDEX IF NOT EXISTS chat_msg_expires ON chat_msg (expires_at) WHERE expires_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS chat_msg_key (
    msg_seq BIGINT NOT NULL REFERENCES chat_msg(seq) ON DELETE CASCADE,
    recipient TEXT NOT NULL,                      -- Geraete-id oder 'backup:' + uid
    sealed TEXT NOT NULL, PRIMARY KEY (msg_seq, recipient));
CREATE INDEX IF NOT EXISTS chat_msg_key_rcpt ON chat_msg_key (recipient);
CREATE TABLE IF NOT EXISTS chat_file (
    id TEXT PRIMARY KEY, chat_id BIGINT NOT NULL, uid TEXT NOT NULL, size BIGINT NOT NULL,
    created DOUBLE PRECISION NOT NULL, msg_seq BIGINT);
CREATE INDEX IF NOT EXISTS chat_file_msg ON chat_file (msg_seq);
CREATE TABLE IF NOT EXISTS chat_link (
    id TEXT PRIMARY KEY, uid TEXT NOT NULL, device_id TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
    enc_pub TEXT NOT NULL, sign_pub TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL,
    sealed TEXT, approved DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS chat_link_uid ON chat_link (uid);
-- Anrufe (2.1, saga/calls.py): nur Zustand und Signalisierung (versiegelt fuer das Zielgeraet, der Server liest nichts).
-- Beendete Anrufe verschwinden nach kurzer Zeit; im Chat bleibt nur ein Eintrag chat_msg kind='call' (Metadaten).
CREATE TABLE IF NOT EXISTS chat_call (
    id TEXT PRIMARY KEY, chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE,
    caller TEXT NOT NULL, callee TEXT NOT NULL, caller_device TEXT NOT NULL, callee_device TEXT,
    media TEXT NOT NULL,                          -- audio | video
    state TEXT NOT NULL,                          -- ringing | active | ended
    reason TEXT, created DOUBLE PRECISION NOT NULL, answered DOUBLE PRECISION, ended DOUBLE PRECISION,
    seen_a DOUBLE PRECISION, seen_b DOUBLE PRECISION, nsig INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS chat_call_caller ON chat_call (caller, state);
CREATE INDEX IF NOT EXISTS chat_call_callee ON chat_call (callee, state);
CREATE TABLE IF NOT EXISTS chat_call_signal (
    seq BIGSERIAL PRIMARY KEY, call_id TEXT NOT NULL REFERENCES chat_call(id) ON DELETE CASCADE,
    from_device TEXT NOT NULL, to_device TEXT NOT NULL, sealed TEXT NOT NULL, created DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS chat_call_signal_to ON chat_call_signal (call_id, to_device, seq);
CREATE INDEX IF NOT EXISTS chat_call_signal_created ON chat_call_signal (created);
-- Raum-Modell (2.4 E4/E5, saga/calls.py): ein Endpunkt je Geraet (1:1 = zwei Endpunkte, dazu Begleit-/Uebernahme-Geraete,
-- Gruppenanrufe als Mesh) und die Einladungen eines Gruppenanrufs. Nur Metadaten (wer, welches Geraet, wann); beendete
-- Anrufe verschwinden samt Endpunkten nach KEEP_S. Spalten von chat_call (lead) kommen mit Migration 12.
CREATE TABLE IF NOT EXISTS chat_call_leg (
    call_id TEXT NOT NULL REFERENCES chat_call(id) ON DELETE CASCADE,
    device TEXT NOT NULL, who TEXT NOT NULL,      -- Konto bzw. Prinzipal '@~x@host'
    peer_id INTEGER,                              -- ueber diesen Server erreichbar (NULL = Geraet hier)
    role TEXT NOT NULL DEFAULT 'member',          -- member | companion | handover
    state TEXT NOT NULL DEFAULT 'active',         -- active | left
    replaces TEXT, caps TEXT NOT NULL DEFAULT '[]', name TEXT NOT NULL DEFAULT '',
    joined DOUBLE PRECISION, left_at DOUBLE PRECISION, seen DOUBLE PRECISION, reason TEXT,
    PRIMARY KEY (call_id, device));
CREATE INDEX IF NOT EXISTS chat_call_leg_who ON chat_call_leg (who, state);
CREATE TABLE IF NOT EXISTS chat_call_invite (
    call_id TEXT NOT NULL REFERENCES chat_call(id) ON DELETE CASCADE, who TEXT NOT NULL,
    state TEXT NOT NULL,                          -- ringing | declined | joined | old (braucht Saga 2.4) | missed
    created DOUBLE PRECISION NOT NULL, PRIMARY KEY (call_id, who));

-- Mitteilungen aufs Handy/Desktop (1.7): Abos je Geraet/Browser und Warteschlange (saga.push). Gespeichert werden nur
-- Kennungen; Text entsteht erst beim Zustellen (ohne Seitentitel/Inhalte). Auftraege hoechstens 24 h.
CREATE TABLE IF NOT EXISTS push_sub (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL,
    kind TEXT NOT NULL,                           -- webpush | ntfy | unifiedpush | apns | apns-voip | stream
    endpoint TEXT NOT NULL UNIQUE,                -- Push-Adresse bzw. ntfy-Topic-URL; APNs: 'apns:<production|sandbox>:<token>'
    p256dh TEXT, auth TEXT,                       -- Schluessel des Empfaengers (Web Push, UnifiedPush, 2.6 auch APNs: E2E)
    secret TEXT,                                  -- ntfy-Zugangstoken (verschluesselt)
    name TEXT NOT NULL DEFAULT '',
    device_id BIGINT,                             -- Geraete-Anmeldung der App (Abo endet mit ihr)
    created DOUBLE PRECISION NOT NULL, last_ok DOUBLE PRECISION, last_err TEXT, fails INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS push_sub_uid ON push_sub (uid);
CREATE TABLE IF NOT EXISTS push_queue (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, sub_id BIGINT NOT NULL,
    kind TEXT NOT NULL,                           -- Art wie notification.kind, dazu chat.message
    ref BIGINT,                                   -- notification.id
    actor TEXT, data TEXT NOT NULL DEFAULT '{}',  -- nur Kennungen (Chat)
    created DOUBLE PRECISION NOT NULL, next_at DOUBLE PRECISION NOT NULL, tries INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS push_queue_due ON push_queue (next_at);
CREATE INDEX IF NOT EXISTS push_queue_uid ON push_queue (uid);
CREATE INDEX IF NOT EXISTS push_queue_sub ON push_queue (sub_id);
-- 2.6 (Bugs-DB 2266 K-A2, Konzept K4/K22): Auftrags-Maschine der Kollegin (saga/jobs.py). job = ein Auftrag einer Person
-- (uid, nie mehrere, nie foederiert), kind frei ('ai.task', 'test.*', spaeter 'mailbox'/'callback'), source saga|share|
-- thunderbird|api, state siehe jobs.STATES (sub nur in 'laeuft'), plan JSON (Klartext, 30 Tage nach ended_at geleert),
-- next_at = naechster Takt (NULL = nichts faellig), lease_until/tries = Lease des Workers (tries zaehlt jede Uebernahme),
-- retries = Versuche ohne Fortschritt (Backoff Modell, Absturz-Schleife), wait_since = seit wann wartet_modell,
-- undo_at = Ruecknahme angefordert, units in freier Einheit unit. Akteur-Spalten wie note_version (service/svc:kollegin/uid).
-- job_step: feste Schrittliste (idem_key = job:n:plan_v, beim Beanspruchen gesetzt), job_wait: Index fuer Ereignisse
-- (on_kind/ref, hit_at = eingetroffen, paused_at = Frist ruht), job_event: Protokoll nur mit Kennungen/Zaehlern,
-- job_change: Stempel je Wirkung (bus.fire, gleiche Transaktion; before/after/rev_after erst mit K-B). Kinder gehen mit dem
-- Auftrag (ON DELETE CASCADE), der Auftrag mit dem Konto (USER_TABLES) bzw. 90 Tage nach ended_at (jobs.cleanup).
CREATE TABLE IF NOT EXISTS job (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL DEFAULT 'saga',
    state TEXT NOT NULL, sub TEXT, title TEXT NOT NULL DEFAULT '', plan JSONB NOT NULL DEFAULT '{}',
    plan_v INTEGER NOT NULL DEFAULT 1, plan_hash TEXT NOT NULL DEFAULT '', due_at DOUBLE PRECISION,
    next_at DOUBLE PRECISION, lease_until DOUBLE PRECISION, tries INTEGER NOT NULL DEFAULT 0,
    retries INTEGER NOT NULL DEFAULT 0, wait_since DOUBLE PRECISION, undo_at DOUBLE PRECISION,
    units_est BIGINT NOT NULL DEFAULT 0, units BIGINT NOT NULL DEFAULT 0, unit TEXT NOT NULL DEFAULT 'u',
    created DOUBLE PRECISION NOT NULL, updated DOUBLE PRECISION NOT NULL, ended_at DOUBLE PRECISION,
    actor_kind TEXT, actor TEXT, on_behalf_of TEXT, reason TEXT);
CREATE INDEX IF NOT EXISTS job_due ON job (next_at) WHERE next_at IS NOT NULL;
CREATE INDEX IF NOT EXISTS job_uid_state ON job (uid, state);
CREATE INDEX IF NOT EXISTS job_ended ON job (ended_at) WHERE ended_at IS NOT NULL;
CREATE TABLE IF NOT EXISTS job_step (
    job_id BIGINT NOT NULL REFERENCES job(id) ON DELETE CASCADE, n INTEGER NOT NULL,
    tool TEXT NOT NULL, klass TEXT NOT NULL DEFAULT 'own', undo_class TEXT NOT NULL DEFAULT 'undo',
    args JSONB, cond TEXT, client SMALLINT NOT NULL DEFAULT 0, idem_key TEXT UNIQUE,
    state TEXT NOT NULL DEFAULT 'offen', result JSONB, done_at DOUBLE PRECISION, device TEXT,
    PRIMARY KEY (job_id, n));
CREATE TABLE IF NOT EXISTS job_wait (
    id BIGSERIAL PRIMARY KEY, job_id BIGINT NOT NULL REFERENCES job(id) ON DELETE CASCADE, step_n INTEGER NOT NULL,
    on_kind TEXT NOT NULL, ref TEXT NOT NULL, until DOUBLE PRECISION, paused_at DOUBLE PRECISION,
    hit_at DOUBLE PRECISION, data JSONB);
CREATE INDEX IF NOT EXISTS job_wait_on ON job_wait (on_kind, ref);
CREATE INDEX IF NOT EXISTS job_wait_job ON job_wait (job_id);
CREATE TABLE IF NOT EXISTS job_event (
    id BIGSERIAL PRIMARY KEY, job_id BIGINT NOT NULL REFERENCES job(id) ON DELETE CASCADE,
    at DOUBLE PRECISION NOT NULL, kind TEXT NOT NULL, data JSONB NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS job_event_job ON job_event (job_id, id);
CREATE TABLE IF NOT EXISTS job_change (
    id BIGSERIAL PRIMARY KEY, job_id BIGINT NOT NULL REFERENCES job(id) ON DELETE CASCADE, step_n INTEGER NOT NULL,
    idem_key TEXT NOT NULL, attempt TEXT, target TEXT NOT NULL, at DOUBLE PRECISION NOT NULL,
    before JSONB, after JSONB, rev_after TEXT, undone_at DOUBLE PRECISION);
CREATE UNIQUE INDEX IF NOT EXISTS job_change_idem ON job_change (idem_key, target);
CREATE INDEX IF NOT EXISTS job_change_job ON job_change (job_id, id);
-- 2.5: eigene Push-Verbindung der Apps (saga.push_stream) - abgelegte, bereits verschluesselte Mitteilungen (RFC 8291) bis
-- zur Bestaetigung durch die App oder bis zum Ablauf (TTL wie Web Push); Topic ersetzt eine gleiche
CREATE TABLE IF NOT EXISTS push_stream_msg (
    id BIGSERIAL PRIMARY KEY, sub_id BIGINT NOT NULL REFERENCES push_sub(id) ON DELETE CASCADE,
    topic TEXT NOT NULL DEFAULT '', body BYTEA NOT NULL,
    created DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS push_stream_msg_sub ON push_stream_msg (sub_id, id);
CREATE INDEX IF NOT EXISTS push_stream_msg_exp ON push_stream_msg (expires);

-- KI-Assistent (1.6): Anfragen je Person und Tag (Kontingent) und der optionale Verlauf (nur wenn die Person ihn einschaltet;
-- sources = JSON {ids: [Seiten], opts}, Titel werden beim Lesen mit der aktuellen Berechtigung ermittelt)
CREATE TABLE IF NOT EXISTS ai_usage (
    uid TEXT NOT NULL, day TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (uid, day));
-- 2.6 (Bugs-DB 2266 K-A5, Konzept K21): KI-Einheiten je Person, Tag und Pool (ask|job|idea) - nur Zahlen, keine Inhalte;
-- units = Zeichen/4 (geschaetzt belegt, nachher abgerechnet), real_in/real_out = echte Tokens des Endpunkts (nur Anzeige). 90 Tage.
CREATE TABLE IF NOT EXISTS ai_units (
    uid TEXT NOT NULL, day TEXT NOT NULL, pool TEXT NOT NULL, units BIGINT NOT NULL DEFAULT 0,
    real_in BIGINT NOT NULL DEFAULT 0, real_out BIGINT NOT NULL DEFAULT 0, PRIMARY KEY (uid, day, pool));
CREATE INDEX IF NOT EXISTS ai_units_day ON ai_units (day);
CREATE TABLE IF NOT EXISTS ai_history (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, kind TEXT NOT NULL,
    question TEXT NOT NULL, answer TEXT NOT NULL, sources TEXT NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS ai_history_uid ON ai_history (uid, id DESC);
-- 2.6 (Bugs-DB 2269 K-I, Konzept K10/K19/M7/M11): Ort "Saga" (saga/ai_saga.py). ai_consent = Einwilligungen je Person als
-- Protokoll (action grant|later|withdraw, Zeitpunkt, Fassung des Textes, Host/Art/Anbieter des Endpunkts beim Erteilen;
-- die letzte Zeile grant/withdraw ist der Zustand) - bleibt als Nachweis bis zur Kontoloeschung. ai_thread/ai_turn = das
-- Gespraech mit der KI (kein E2E-Chat, nicht in der Chat-Liste): je Person ein Gespraech, Zuege role me|ai mit text,
-- zug/fields (Baustein, z. B. Plan-Karte der Rolle kb), read (nur Kennungen), job_id. expires = 24 h nach dem Zug, wenn
-- der Verlauf aus ist (NULL = Verlauf an, hoechstens 200 Zuege); ai_saga.cleanup raeumt stuendlich auf.
CREATE TABLE IF NOT EXISTS ai_consent (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, at DOUBLE PRECISION NOT NULL, action TEXT NOT NULL,
    version TEXT NOT NULL DEFAULT '', ideas TEXT, host TEXT NOT NULL DEFAULT '', net TEXT NOT NULL DEFAULT '', provider TEXT);
CREATE INDEX IF NOT EXISTS ai_consent_uid ON ai_consent (uid, id);
CREATE TABLE IF NOT EXISTS ai_thread (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL UNIQUE, created DOUBLE PRECISION NOT NULL, updated DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS ai_turn (
    id BIGSERIAL PRIMARY KEY, thread_id BIGINT NOT NULL REFERENCES ai_thread(id) ON DELETE CASCADE, uid TEXT NOT NULL,
    n INTEGER NOT NULL, role TEXT NOT NULL, zug TEXT, text TEXT NOT NULL DEFAULT '', fields JSONB, read JSONB,
    job_id BIGINT REFERENCES job(id) ON DELETE SET NULL, created DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS ai_turn_thread ON ai_turn (thread_id, n);
CREATE INDEX IF NOT EXISTS ai_turn_uid ON ai_turn (uid);
CREATE INDEX IF NOT EXISTS ai_turn_exp ON ai_turn (expires) WHERE expires IS NOT NULL;
-- 2.6 (Bugs-DB 2270 K-C, saga/ai_act.py): Einmal-Token der Knoepfe in Mitteilungen (atok) - nur sha256 des Tokens,
-- gebunden an Konto, Auftrag, Abo (Geraet), Planstand und Aktion; again = wie oft "Spaeter" schon gedrueckt wurde.
-- Weg mit dem Auftrag bzw. dem Abo (CASCADE), mit dem Konto (USER_TABLES); jobs.cleanup raeumt abgelaufene ab.
CREATE TABLE IF NOT EXISTS ai_act_token (
    hash TEXT PRIMARY KEY, uid TEXT NOT NULL, job_id BIGINT NOT NULL REFERENCES job(id) ON DELETE CASCADE,
    sub_id BIGINT REFERENCES push_sub(id) ON DELETE CASCADE, device BIGINT, plan_v INTEGER NOT NULL,
    plan_hash TEXT NOT NULL DEFAULT '', action TEXT NOT NULL, wording_hash TEXT, again SMALLINT NOT NULL DEFAULT 0,
    expires DOUBLE PRECISION NOT NULL, used_at DOUBLE PRECISION, created DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS ai_act_token_job ON ai_act_token (job_id);
CREATE INDEX IF NOT EXISTS ai_act_token_exp ON ai_act_token (expires);

-- Foederation (2.0, saga/federation.py): Saga-Instanzen teilen Seiten untereinander. Inhalte bleiben beim Eigentuemer;
-- hier stehen nur Schluessel, Gegenstellen, Protokoll und kleine Verweise (welche Instanz hat etwas mit wem geteilt).
CREATE TABLE IF NOT EXISTS fed_self (                 -- eigener Instanz-Schluessel (Ed25519), privat verschluesselt
    id INTEGER PRIMARY KEY, public_key TEXT NOT NULL, private_key TEXT NOT NULL, created DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS fed_peer (
    id INTEGER PRIMARY KEY,                           -- 1..1023 (steckt in den negativen IDs fremder Seiten)
    host TEXT NOT NULL UNIQUE, base_url TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
    public_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,                             -- pending_in (wartet auf uns) | pending_out (wartet auf die Gegenseite) | active | disconnected
    created DOUBLE PRECISION NOT NULL, confirmed_at DOUBLE PRECISION, last_seen DOUBLE PRECISION, last_error TEXT);
CREATE TABLE IF NOT EXISTS fed_invite (
    id BIGSERIAL PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, created DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL,
    created_by TEXT, used_at DOUBLE PRECISION, peer_id INTEGER);
CREATE TABLE IF NOT EXISTS fed_nonce (                -- Replay-Schutz: gesehene Nonces (10 Minuten)
    peer TEXT NOT NULL, nonce TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, PRIMARY KEY (peer, nonce));
CREATE INDEX IF NOT EXISTS fed_nonce_created ON fed_nonce (created);
CREATE TABLE IF NOT EXISTS fed_log (                  -- Pruefprotokoll (nur Kennungen, keine Inhalte)
    id BIGSERIAL PRIMARY KEY, peer_id INTEGER, host TEXT, ts DOUBLE PRECISION NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS fed_log_ts ON fed_log (ts);
CREATE TABLE IF NOT EXISTS fed_person (               -- Anzeigename fremder Personen ('@name@host'), fuer Kommentare/Freigaben
    principal TEXT PRIMARY KEY, peer_id INTEGER NOT NULL, display TEXT NOT NULL DEFAULT '', updated DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS fed_inbound (              -- Heimatserver: welche fremde Instanz hat welche Seite mit wem geteilt
    peer_id INTEGER NOT NULL, note_id BIGINT NOT NULL, owner TEXT NOT NULL,      -- owner: '@name@host' des Eigentuemers
    target_type TEXT NOT NULL, target TEXT NOT NULL,  -- 'user' (lokaler Benutzername) | 'group' (lokale Gruppe)
    role TEXT NOT NULL, created DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (peer_id, note_id, target_type, target));
CREATE INDEX IF NOT EXISTS fed_inbound_target ON fed_inbound (target_type, target);
CREATE TABLE IF NOT EXISTS fed_outbox (               -- Ereignisse an andere Instanzen (Wiederholung bei Ausfall)
    id BIGSERIAL PRIMARY KEY, peer_id INTEGER NOT NULL, payload TEXT NOT NULL, created DOUBLE PRECISION NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, next_try DOUBLE PRECISION NOT NULL, locked_until DOUBLE PRECISION NOT NULL DEFAULT 0,
    last_error TEXT);
CREATE TABLE IF NOT EXISTS fed_name_retired (         -- oeffentliche Namen, die schon foederiert waren: nie an ein anderes Konto
    name TEXT PRIMARY KEY, uid TEXT, retired DOUBLE PRECISION NOT NULL);
-- Foederation 2.3 (Protokoll 2, saga/federation.py, saga/fed_dir.py, saga/fed_keys.py). Neue Spalten in fed_peer und
-- fed_outbox kommen mit Migration 7 (unten).
CREATE TABLE IF NOT EXISTS fed_handle (               -- stabiler, pseudonymer foederierter Handle je Konto ('~' + 16 Zeichen)
    uid TEXT PRIMARY KEY, handle TEXT NOT NULL UNIQUE, created DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS fed_alias (                -- 2.5 (Bughunt W02/W03): Person einer anderen Instanz -> aktueller Prinzipal
    peer_id INTEGER NOT NULL, handle TEXT NOT NULL,   -- handle: stabiler '~x' (ohne @host), principal: '@name@host' (oeffentlicher
    principal TEXT NOT NULL, updated DOUBLE PRECISION NOT NULL,      -- Name, ohne ihn der Handle) - so fragt sie hier an
    PRIMARY KEY (peer_id, handle));
CREATE INDEX IF NOT EXISTS fed_alias_principal ON fed_alias (principal);
CREATE SEQUENCE IF NOT EXISTS fed_dir_seq;
CREATE TABLE IF NOT EXISTS fed_dir_local (            -- eigenes Adressbuch (Abgleich-Stand je Konto; visible=0 = Grabstein)
    uid TEXT PRIMARY KEY, handle TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', pub TEXT NOT NULL DEFAULT '',
    av TEXT NOT NULL DEFAULT '', groups TEXT NOT NULL DEFAULT '[]', visible INTEGER NOT NULL DEFAULT 1,
    seq BIGINT NOT NULL, updated DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS fed_dir_local_seq ON fed_dir_local (seq);
CREATE TABLE IF NOT EXISTS fed_directory (            -- Adressbuecher verbundener Instanzen (nur Anzeigename, Handle, Bild-Stand)
    peer_id INTEGER NOT NULL, handle TEXT NOT NULL,   -- handle: '~xxxx' (ohne @host)
    name TEXT NOT NULL DEFAULT '', pub TEXT NOT NULL DEFAULT '', av TEXT NOT NULL DEFAULT '',
    updated DOUBLE PRECISION NOT NULL, PRIMARY KEY (peer_id, handle));
CREATE INDEX IF NOT EXISTS fed_directory_name ON fed_directory (lower(name));
CREATE TABLE IF NOT EXISTS fed_event_seen (           -- Protokoll 2: schon verarbeitete Ereignisse (idempotent, 7 Tage)
    peer_id INTEGER NOT NULL, ev_id TEXT NOT NULL, ts DOUBLE PRECISION NOT NULL, PRIMARY KEY (peer_id, ev_id));
CREATE INDEX IF NOT EXISTS fed_event_seen_ts ON fed_event_seen (ts);
CREATE TABLE IF NOT EXISTS fed_chain_out (            -- Protokoll 2: Reihenfolge je Kette (Absender)
    peer_id INTEGER NOT NULL, chain TEXT NOT NULL, seq BIGINT NOT NULL, PRIMARY KEY (peer_id, chain));
CREATE TABLE IF NOT EXISTS fed_chain_in (             -- Protokoll 2: zuletzt verarbeitete Nummer je Kette (Empfaenger)
    peer_id INTEGER NOT NULL, chain TEXT NOT NULL, seq BIGINT NOT NULL, ts DOUBLE PRECISION NOT NULL, PRIMARY KEY (peer_id, chain));
CREATE TABLE IF NOT EXISTS fed_chat_keys (            -- Schluesselverzeichnis: Zwischenspeicher fremder Chat-Schluessel (saga-chat/v2)
    handle TEXT PRIMARY KEY, peer_id INTEGER NOT NULL, data TEXT NOT NULL, fetched DOUBLE PRECISION NOT NULL,
    stale INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS chat_fed_cert (            -- Handle-Zertifikat (saga-chat/v2/handle, vom Identitaetsschluessel signiert)
    uid TEXT PRIMARY KEY, handle TEXT NOT NULL, ident_pub TEXT NOT NULL, sig TEXT NOT NULL, created DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS chat_device_fed (          -- Geraete-Zertifikat v2 (saga-chat/v2/device) je Geraet
    device_id TEXT PRIMARY KEY, uid TEXT NOT NULL, fed_sig TEXT NOT NULL, created DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS chat_device_fed_uid ON chat_device_fed (uid);
-- Foederierte Chats (2.3 E2/E3, saga/fed_chat.py, saga/fed_calls.py). Neue Spalten in chat, chat_member, chat_msg und
-- chat_call kommen mit Migration 8 (unten).
CREATE TABLE IF NOT EXISTS fed_chat_block (           -- Sperren je Person ('~x@host') bzw. je Instanz ('host') eines Kontos
    uid TEXT NOT NULL, target TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, PRIMARY KEY (uid, target));
CREATE TABLE IF NOT EXISTS chat_file_fed (            -- Anhang liegt beim Absender-Server (origin); hier ggf. Zwischenkopie
    id TEXT PRIMARY KEY, peer_id INTEGER NOT NULL, cached INTEGER NOT NULL DEFAULT 0);
-- Videos im Chat (2.4 E2, saga/chat.py): fortsetzbarer Upload im Format saga-file/v2. Die Bytes schreibt saga-media (bzw.
-- ohne saga-media Python) nach STATE_DIR/chat/up/<id>; hier nur Groesse und Verfall. Abschluss -> chat_file (fmt=2).
-- Neue Spalten chat_file.fmt und chat_file_fed.have (Blockbitmap der Zwischenkopie) kommen mit Migration 11.
CREATE TABLE IF NOT EXISTS chat_upload (
    id TEXT PRIMARY KEY, uid TEXT NOT NULL, chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE,
    size BIGINT NOT NULL, received BIGINT NOT NULL DEFAULT 0, fmt SMALLINT NOT NULL, created DOUBLE PRECISION NOT NULL,
    expires DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS chat_upload_uid ON chat_upload (uid);
-- Teilen vollstaendig + Gruppen-/Seiten-Chats ueber Servergrenzen (2.3 E4-E6, saga/fed_pages.py, saga/fed_chat.py).
-- Neue Spalten in file (fed_by/fed_note: Upload einer Person einer anderen Instanz, Grenze je Person) mit Migration 9.
CREATE TABLE IF NOT EXISTS fed_name_handle (          -- Freigabe an '@name@host' (oeffentlicher Name) -> Handle '~x' der Person
    principal TEXT PRIMARY KEY, peer_id INTEGER NOT NULL, handle TEXT, name TEXT NOT NULL DEFAULT '', fetched DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS fed_group_members (        -- Mitglieder einer Gruppe einer anderen Instanz (nur wenn Ziel einer Freigabe)
    peer_id INTEGER NOT NULL, grp TEXT NOT NULL, members TEXT NOT NULL, fetched DOUBLE PRECISION NOT NULL, PRIMARY KEY (peer_id, grp));
CREATE TABLE IF NOT EXISTS chat_invite (              -- 2.3 E8: wer ein Konto hier in eine Gruppe ueber Servergrenzen eingeladen hat
    chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE, uid TEXT NOT NULL,       -- (Sperren trifft genau diese Person)
    by_uid TEXT NOT NULL, PRIMARY KEY (chat_id, uid));

-- Zweiter Faktor (2.1, saga/mfa.py): Passkeys (WebAuthn), Authenticator-App (TOTP), Wiederherstellungscodes.
-- Nur oeffentliche Schluessel, das TOTP-Geheimnis verschluesselt (wie Geheimnisse der Einstellungen), Codes nur als Hash.
CREATE TABLE IF NOT EXISTS mfa_passkey (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL,
    cred_id TEXT NOT NULL UNIQUE,                     -- Kennung des Passkeys (base64url)
    public_key TEXT NOT NULL,                         -- COSE-Schluessel (base64url)
    sign_count BIGINT NOT NULL DEFAULT 0, user_handle TEXT NOT NULL, transports TEXT NOT NULL DEFAULT '[]',
    name TEXT NOT NULL DEFAULT '', aaguid TEXT, backed_up INTEGER NOT NULL DEFAULT 0,
    created DOUBLE PRECISION NOT NULL, last_used DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS mfa_passkey_uid ON mfa_passkey (uid);
CREATE TABLE IF NOT EXISTS mfa_totp (
    uid TEXT PRIMARY KEY, secret TEXT NOT NULL,       -- verschluesselt (auth._enc)
    confirmed DOUBLE PRECISION,                       -- NULL = Einrichtung noch nicht mit einem Code bestaetigt
    last_step BIGINT NOT NULL DEFAULT 0,              -- zuletzt angenommener Zeitschritt (derselbe Code gilt nur einmal)
    created DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS mfa_recovery (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, hash TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, used_at DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS mfa_recovery_uid ON mfa_recovery (uid);
CREATE TABLE IF NOT EXISTS mfa_challenge (            -- WebAuthn-Challenges: einmalig, 5 Minuten, an die Sitzung gebunden
    id TEXT PRIMARY KEY, uid TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL, challenge TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL);

-- Profilbilder (2.1, saga/avatars.py): Zustand je Person (lokales Konto oder fremde Person '@name@host') und die neu kodierten
-- Bilder (eigenes, zwischengespeichertes Gravatar-/SSO-/Foederations-Bild; je 64/128/256 px als WebP und PNG/JPEG)
CREATE TABLE IF NOT EXISTS avatar (
    uid TEXT PRIMARY KEY,
    ver BIGINT NOT NULL DEFAULT 0,                    -- zaehlt bei jeder Aenderung hoch (?v= in der Adresse)
    upload INTEGER NOT NULL DEFAULT 0,                -- eigenes Bild vorhanden
    gravatar INTEGER NOT NULL DEFAULT 0,              -- Person: Gravatar verwenden (2.4: ab Werk aus; Admin-Schalter gilt zusaetzlich)
    public INTEGER NOT NULL DEFAULT 0,                -- auch ohne Anmeldung (veroeffentlichte Seiten)
    g_hash TEXT, g_checked DOUBLE PRECISION, g_found INTEGER NOT NULL DEFAULT 0,      -- Gravatar (bzw. fremde Instanz) zuletzt gefragt
    sso_kind TEXT, sso_ref TEXT,                      -- 'oidc' + Adresse aus "picture" | 'ldap' + SHA-256 der Bilddaten
    sso_checked DOUBLE PRECISION, sso_found INTEGER NOT NULL DEFAULT 0,
    updated DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS avatar_img (
    uid TEXT NOT NULL, src TEXT NOT NULL,             -- upload | sso | gravatar | fed
    size INTEGER NOT NULL, fmt TEXT NOT NULL,         -- 64/128/256, 'webp' | 'std' (PNG mit Transparenz, sonst JPEG)
    mime TEXT NOT NULL, data BYTEA NOT NULL, etag TEXT NOT NULL,
    PRIMARY KEY (uid, src, size, fmt));

-- KI im Chat (2.1, saga/ai_chat.py): "nur auf Zuruf". chat_ai = im Chat erlaubt (von wem, wann); chat_ai_reply = Beleg
-- fuer eine KI-Antwort: der Server speichert nur den SHA-256 der Antwort, nie Frage oder Antwort. Die App des Fragenden
-- verschluesselt die Antwort wie jede Nachricht; beim Senden verweist sie auf den Beleg (msg_id), die anderen Clients
-- vergleichen den Hash und zeigen die Nachricht dann als Antwort der KI.
CREATE TABLE IF NOT EXISTS chat_ai (
    chat_id BIGINT PRIMARY KEY REFERENCES chat(id) ON DELETE CASCADE,
    by_uid TEXT NOT NULL, at DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS chat_ai_reply (
    id TEXT PRIMARY KEY, chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE,
    uid TEXT NOT NULL, created DOUBLE PRECISION NOT NULL,
    q_msg TEXT,                                       -- Nachricht mit der Erwaehnung (optional)
    sha256 TEXT NOT NULL,                             -- Hex, ueber den UTF-8-Text der Antwort
    msg_id TEXT);                                     -- gesendete Chat-Nachricht mit dieser Antwort (einmalig)
CREATE INDEX IF NOT EXISTS chat_ai_reply_msg ON chat_ai_reply (msg_id);

-- Chats archivieren / "fuer mich loeschen" (2.1, saga/chat.py): Stand je Person und Chat. Eigene Tabelle statt neuer
-- Spalten in chat_member: kein neuer Schema-Stand noetig, aeltere Versionen ignorieren sie gefahrlos (die versiegelten
-- Schluessel der geloeschten Nachrichten sind fuer diese Person ohnehin entfernt).
CREATE TABLE IF NOT EXISTS chat_pref (
    chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE, uid TEXT NOT NULL,
    archived DOUBLE PRECISION,                        -- archiviert seit (NULL = nicht archiviert)
    cleared_seq BIGINT NOT NULL DEFAULT 0,            -- "fuer mich geloescht": Nachrichten bis hier nie mehr ausliefern
    cleared_at DOUBLE PRECISION,
    hidden INTEGER NOT NULL DEFAULT 0,                -- Direkt-Chat aus der Liste, bis eine neue Nachricht kommt
    PRIMARY KEY (chat_id, uid));
CREATE INDEX IF NOT EXISTS chat_pref_uid ON chat_pref (uid);

-- Schneller (2.2, saga/pageindex.py): aus dem Inhalt abgeleitete Daten je Seite, damit Suche, Rueckverweise und
-- Datenbank-Zeilen nicht mehr jeden Inhalt laden und parsen. Eigene Tabellen statt neuer Spalten in note: kein neuer
-- Schema-Stand, aeltere Versionen ignorieren sie (der Trigger arbeitet dort weiter). Alles ist jederzeit neu ableitbar.
--   note_derived: search = Titel, Klartext und Tags in Kleinbuchstaben (getrennt durch das Steuerzeichen U+0001; LIKE '%..%' mit
--                 Trigramm-Index, siehe db.init_search), preview = erstes eigenes Bild im Inhalt (Galerie/Widget),
--                 tags = die Tags allein (kurz, fuer den Tag-Filter ohne den langen Suchtext)
--   note_link:    Seitenverweise im Inhalt (src verweist auf dst), wie bisher am gespeicherten JSON erkannt
--   note_stale:   veraltet/noch nicht abgeleitet - der Trigger traegt jede neue Seite und jede Aenderung an Titel, Inhalt,
--                 Format oder Tags ein (n zaehlt mit), der Hintergrund-Abgleich arbeitet sie ab. Abfragen behandeln
--                 eingetragene Seiten wie frueher direkt am Inhalt - das Ergebnis haengt nie vom Stand des Abgleichs ab.
CREATE TABLE IF NOT EXISTS note_derived (
    note_id BIGINT PRIMARY KEY REFERENCES note(id) ON DELETE CASCADE,
    search TEXT NOT NULL DEFAULT '', preview TEXT NOT NULL DEFAULT '', tags TEXT NOT NULL DEFAULT '');
ALTER TABLE note_derived ADD COLUMN IF NOT EXISTS tags TEXT NOT NULL DEFAULT '';     -- Vorabstand ohne Spalte (testing)
CREATE TABLE IF NOT EXISTS note_link (
    src BIGINT NOT NULL REFERENCES note(id) ON DELETE CASCADE, dst BIGINT NOT NULL, PRIMARY KEY (src, dst));
CREATE INDEX IF NOT EXISTS note_link_dst ON note_link (dst);
CREATE INDEX IF NOT EXISTS note_updated ON note (uid, updated);      -- Suche: neueste zuerst, nach 50 Treffern Schluss
CREATE TABLE IF NOT EXISTS note_stale (
    note_id BIGINT PRIMARY KEY REFERENCES note(id) ON DELETE CASCADE, uid TEXT NOT NULL, n BIGINT NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS note_stale_uid ON note_stale (uid);
-- note_fresh (2.5, E4): Eintrag eben aus einer Vorlage angelegt - wer ihn anlegte (creator, auch '@name@host'), Schluessel
-- fuer das Verwerfen und Fingerabdruck des Anfangsstands. POST /api/notes/{id}/discard loescht ihn endgueltig, solange er
-- unveraendert ist (saga.databases); alte Eintraege raeumt das naechste Anlegen weg.
CREATE TABLE IF NOT EXISTS note_fresh (
    note_id BIGINT PRIMARY KEY REFERENCES note(id) ON DELETE CASCADE, uid TEXT NOT NULL, creator TEXT NOT NULL,
    tok TEXT NOT NULL, fp TEXT NOT NULL, created DOUBLE PRECISION NOT NULL);
CREATE OR REPLACE FUNCTION saga_note_stale() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.title IS NOT DISTINCT FROM OLD.title AND NEW.body IS NOT DISTINCT FROM OLD.body
           AND NEW.format IS NOT DISTINCT FROM OLD.format AND NEW.tags IS NOT DISTINCT FROM OLD.tags
           AND NEW.uid IS NOT DISTINCT FROM OLD.uid THEN
            RETURN NULL;
        END IF;
    END IF;
    INSERT INTO note_stale (note_id, uid) VALUES (NEW.id, NEW.uid)
        ON CONFLICT (note_id) DO UPDATE SET n = note_stale.n + 1, uid = EXCLUDED.uid;
    RETURN NULL;
END $$;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'note_stale_t' AND tgrelid = 'note'::regclass) THEN
        CREATE TRIGGER note_stale_t AFTER INSERT OR UPDATE OF title, body, format, tags, uid ON note
            FOR EACH ROW EXECUTE FUNCTION saga_note_stale();
    END IF;
END $$;
-- Personen in Datenbank-Zeilen (2.5, Paket 1, saga/people.py): abgeleitet aus note.props (Eigenschaften vom Typ "person"),
-- per Trigger in derselben Transaktion gepflegt - egal, welcher Weg props schreibt (Web, Apps, Foederation, Import,
-- Vorlagen, Sicherung). person = kanonische Kennung (lokaler Benutzername bzw. Prinzipal '@name@host'); verlaesst den
-- Server nie roh. Aendert sich das Schema einer Datenbank (Spalte wird Person bzw. hoert auf, eine zu sein), werden
-- ihre Zeilen neu abgeleitet. Alles jederzeit aus note.props neu ableitbar.
CREATE TABLE IF NOT EXISTS row_person (
    note_id BIGINT NOT NULL REFERENCES note(id) ON DELETE CASCADE, pid TEXT NOT NULL, person TEXT NOT NULL,
    owner TEXT NOT NULL, db_id BIGINT NOT NULL, PRIMARY KEY (note_id, pid, person));
CREATE INDEX IF NOT EXISTS row_person_person ON row_person (person);
CREATE INDEX IF NOT EXISTS row_person_db ON row_person (db_id);
-- Aufgabenquellen (2.5, Paket 7, saga/tasksrc.py): Datenbanken, deren offene Zeilen in der persoenlichen Aufgabenliste
-- einer Person erscheinen (Abo je Person; scope 'all' = alle offenen Zeilen, 'assigned' = nur mir zugewiesene). Die
-- Rechte prueft jedes Lesen neu - ein Abo ohne Zugriff liefert nichts und wird entfernt.
CREATE TABLE IF NOT EXISTS task_source (
    uid TEXT NOT NULL, db_id BIGINT NOT NULL, scope TEXT NOT NULL DEFAULT 'all', added DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (uid, db_id));
CREATE INDEX IF NOT EXISTS task_source_db ON task_source (db_id);
-- Wann wurde eine Zeile einer Aufgabenquelle erledigt ("diese Woche erledigt"): abgeleitet beim Speichern (Uebergang
-- offen -> erledigt, saga/tasksrc.py), beim Wieder-Oeffnen geloescht. Jederzeit verzichtbar (nur Zaehler).
CREATE TABLE IF NOT EXISTS row_done (
    note_id BIGINT PRIMARY KEY REFERENCES note(id) ON DELETE CASCADE, db_id BIGINT NOT NULL, done_at DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS row_done_db ON row_done (db_id, done_at);
CREATE OR REPLACE FUNCTION saga_jsonb(s TEXT) RETURNS jsonb LANGUAGE plpgsql IMMUTABLE AS $$
BEGIN
    RETURN s::jsonb;
EXCEPTION WHEN others THEN
    RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION saga_row_person_sync(rid BIGINT) RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    sch jsonb; pv jsonb; r RECORD;
BEGIN
    DELETE FROM row_person WHERE note_id = rid;
    SELECT n.id, n.uid, n.parent_id, n.props, d.schema INTO r FROM note n JOIN note d ON d.id = n.parent_id AND d.uid = n.uid
        AND d.kind = 'database' WHERE n.id = rid;
    IF NOT FOUND OR r.props IS NULL OR position('"person"' in COALESCE(r.schema, '')) = 0 THEN
        RETURN;
    END IF;
    sch := saga_jsonb(r.schema);
    pv := saga_jsonb(r.props);
    IF sch IS NULL OR pv IS NULL OR jsonb_typeof(sch->'props') <> 'array' OR jsonb_typeof(pv) <> 'object' THEN
        RETURN;
    END IF;
    INSERT INTO row_person (note_id, pid, person, owner, db_id)
        SELECT rid, p->>'id', v.x, r.uid, r.parent_id
        FROM jsonb_array_elements(sch->'props') p
             CROSS JOIN LATERAL jsonb_array_elements_text(CASE WHEN jsonb_typeof(pv->(p->>'id')) = 'array'
                                                               THEN pv->(p->>'id') ELSE '[]'::jsonb END) v(x)
        WHERE jsonb_typeof(p) = 'object' AND p->>'type' = 'person' AND v.x <> '' AND left(v.x, 1) <> '#'
        ON CONFLICT DO NOTHING;
END $$;
CREATE OR REPLACE FUNCTION saga_row_person_t() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.kind = 'database' AND NEW.schema IS DISTINCT FROM OLD.schema
       AND (position('"person"' in COALESCE(NEW.schema, '')) > 0 OR position('"person"' in COALESCE(OLD.schema, '')) > 0) THEN
        PERFORM saga_row_person_sync(n.id) FROM note n WHERE n.uid = NEW.uid AND n.parent_id = NEW.id;
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.props IS NOT DISTINCT FROM OLD.props AND NEW.parent_id IS NOT DISTINCT FROM OLD.parent_id
       AND NEW.uid IS NOT DISTINCT FROM OLD.uid THEN
        RETURN NULL;
    END IF;
    IF NEW.parent_id IS NULL OR NEW.props IS NULL THEN
        IF TG_OP = 'UPDATE' THEN
            DELETE FROM row_person WHERE note_id = NEW.id;
        END IF;
        RETURN NULL;
    END IF;
    IF (TG_OP = 'UPDATE' AND EXISTS (SELECT 1 FROM row_person WHERE note_id = NEW.id))
       OR EXISTS (SELECT 1 FROM note d WHERE d.id = NEW.parent_id AND position('"person"' in COALESCE(d.schema, '')) > 0) THEN
        PERFORM saga_row_person_sync(NEW.id);
    END IF;
    RETURN NULL;
END $$;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'row_person_t' AND tgrelid = 'note'::regclass) THEN
        CREATE TRIGGER row_person_t AFTER INSERT OR UPDATE OF props, parent_id, uid, schema ON note
            FOR EACH ROW EXECUTE FUNCTION saga_row_person_t();
    END IF;
END $$;
-- Verschluesselte Backups auf ein WebDAV-Ziel (2.3, saga/backups.py): Verlauf der Laeufe (Status im Admin-Bereich).
-- step/error: JSON {code, p} - der Text entsteht erst beim Anzeigen (Sprache des Admins); detail: Groessen, Name im Ziel
CREATE TABLE IF NOT EXISTS backup_run (
    id BIGSERIAL PRIMARY KEY, started DOUBLE PRECISION NOT NULL, finished DOUBLE PRECISION, trigger TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '', ok INTEGER NOT NULL DEFAULT 0, size BIGINT NOT NULL DEFAULT 0,
    step TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS backup_run_started ON backup_run (started);
-- Persoenliche Backups je Konto (2.3, saga/userbackup.py): Ziel/Schluessel/Zeitplan/Auswahl (cfg, JSON ohne Passwort),
-- Passwort bzw. App-Passwort verschluesselt (secret), Zustand (state: letzter Versuch/Erfolg); Verlauf je Konto (30 Laeufe)
CREATE TABLE IF NOT EXISTS user_backup (
    uid TEXT PRIMARY KEY, cfg TEXT NOT NULL DEFAULT '{}', secret TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT '{}',
    updated DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS user_backup_run (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, started DOUBLE PRECISION NOT NULL, finished DOUBLE PRECISION,
    trigger TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '', ok INTEGER NOT NULL DEFAULT 0, size BIGINT NOT NULL DEFAULT 0,
    step TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS user_backup_run_uid ON user_backup_run (uid, id);
-- Nextcloud-Dateien in Seiten (2.3, saga/nextcloud.py): verknuepftes Konto je Person (Login Flow v2), App-Passwort
-- verschluesselt (secret, eigene Fernet-Ableitung); used = zuletzt genutzt (Anzeige)
CREATE TABLE IF NOT EXISTS nc_account (
    uid TEXT PRIMARY KEY, server TEXT NOT NULL, login TEXT NOT NULL, dav_user TEXT NOT NULL, secret TEXT NOT NULL,
    created DOUBLE PRECISION, used DOUBLE PRECISION);
-- Gelesen-Bestaetigungen und Online-Status (2.4, saga/chat_status.py, Migration 13). chat_receipt: je Chat, lesender Person
-- (reader: Benutzername oder Prinzipal '@~x@host') und Konto DIESES Servers (viewer) nur die NEUESTE Bestaetigung, versiegelt
-- fuer den Backup-Schluessel des viewer-Kontos (crypto_box_seal) und vom Geraet der lesenden Person signiert - der Server
-- sieht nur, DASS es eine gibt (und wann). chat_seen: "zuletzt online" je Konto, nur im 5-Minuten-Raster (kein Verlauf).
CREATE TABLE IF NOT EXISTS chat_receipt (
    chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE, reader TEXT NOT NULL, viewer TEXT NOT NULL,
    sealed TEXT NOT NULL, at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (chat_id, viewer, reader));
CREATE INDEX IF NOT EXISTS chat_receipt_reader ON chat_receipt (reader);
CREATE TABLE IF NOT EXISTS chat_seen (uid TEXT PRIMARY KEY, at DOUBLE PRECISION NOT NULL);
-- Reaktionen (2.5, Chat-Stufe 3, saga/chat_v3.py, Migration 15): je Nachricht und Person (reactor: Handle '~x@host') nur die
-- NEUESTE, als Ciphertext mit dem aus dem Nachrichtenschluessel abgeleiteten Schluessel - der Server sieht wer/wann/worauf,
-- nicht womit; sig = Signatur des Geraets (dev).
CREATE TABLE IF NOT EXISTS chat_reaction (
    msg_seq BIGINT NOT NULL REFERENCES chat_msg(seq) ON DELETE CASCADE, reactor TEXT NOT NULL, dev TEXT NOT NULL,
    ts BIGINT NOT NULL, ct TEXT NOT NULL, sig TEXT NOT NULL, at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (msg_seq, reactor));
CREATE INDEX IF NOT EXISTS chat_reaction_reactor ON chat_reaction (reactor);
-- Nur fuer mich ausgeblendete Nachrichten (2.5, Mehrfachauswahl im Chat, saga/chat.py, Migration 18): je Konto und
-- Nachricht; Listen und Abgleich lassen sie fuer dieses Konto weg. Geht mit der Nachricht bzw. dem Chat (CASCADE), beim
-- Austritt, "fuer mich loeschen" und mit dem Konto.
CREATE TABLE IF NOT EXISTS chat_hidden (
    uid TEXT NOT NULL, chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE,
    msg_seq BIGINT NOT NULL REFERENCES chat_msg(seq) ON DELETE CASCADE, msg_id TEXT NOT NULL, at DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (uid, msg_seq));
CREATE INDEX IF NOT EXISTS chat_hidden_chat ON chat_hidden (chat_id, uid);
-- Importe (2.5, Paket 2, saga/importer.py, Migration 21): je Lauf Art (csv/md/notion), Zustand (queued/running/done/
-- failed/cancelled), Fortschritt (step: JSON {phase, done, total}), Bericht (JSON: Zaehler, "nicht uebernommen"),
-- Zielseite (root) und Fehler. Je Konto die letzten 20 Laeufe; geht mit dem Konto.
CREATE TABLE IF NOT EXISTS import_run (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, kind TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', state TEXT NOT NULL,
    created DOUBLE PRECISION NOT NULL, started DOUBLE PRECISION, finished DOUBLE PRECISION, step TEXT NOT NULL DEFAULT '{}',
    report TEXT NOT NULL DEFAULT '{}', root BIGINT, error TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS import_run_uid ON import_run (uid, id);
CREATE INDEX IF NOT EXISTS chat_hidden_seq ON chat_hidden (msg_seq);
-- Kontakte (2.5, saga/contacts.py, Migration 28): je Konto die Personen aus Direkt-Chats und freien Gruppen - bleiben,
-- wenn der Chat geloescht/verlassen wird. ref = pseudonymer Such-Handle '~…' (lokal) bzw. '~x@host' (anderer Server), nie
-- ein Anmeldename; name/avatar nur Zwischenspeicher fuer die Anzeige; hidden = "Aus Kontakten entfernt". Geht mit dem Konto
-- (beide Richtungen) und mit der entfernten Instanz.
CREATE TABLE IF NOT EXISTS chat_contact (
    uid TEXT NOT NULL, ref TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', avatar TEXT,
    first_at DOUBLE PRECISION NOT NULL, last_at DOUBLE PRECISION NOT NULL, hidden SMALLINT NOT NULL DEFAULT 0,
    PRIMARY KEY (uid, ref));
CREATE INDEX IF NOT EXISTS chat_contact_last ON chat_contact (uid, last_at DESC);
CREATE INDEX IF NOT EXISTS chat_contact_ref ON chat_contact (ref);
-- Adressbuch (2.6, Bugs-DB 2027a, saga/contacts.py + saga/contact_book.py, Migration 38): je Konto Kontakte mit eigenen
-- Feldern (Name fuer mich, Anrede du/Sie, Grussform) und Adressen. origin chat = aus einem gemeinsamen Chat entstanden,
-- manual = selbst angelegt (bzw. Person/Instanz weg, eigene Felder bleiben). Vergibt KEINE Rechte (contacts.has() liest nur
-- chat_contact). contact_addr.kind: saga = lokaler Such-Handle '~…' (nie ein Anmeldename), fed = '~x@host', beide nur aus
-- chat_contact und fest (fixed=1); e164 = Telefonnummer '+…', email. Verlaesst den Server nie (keine Foederation).
CREATE TABLE IF NOT EXISTS contact (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, origin TEXT NOT NULL DEFAULT 'chat',
    own_name TEXT CHECK (own_name IS NULL OR char_length(own_name) <= 120),
    form TEXT CHECK (form IS NULL OR form IN ('informal','formal')),
    salutation TEXT CHECK (salutation IS NULL OR char_length(salutation) <= 80),
    created DOUBLE PRECISION NOT NULL, updated DOUBLE PRECISION NOT NULL, ver BIGINT NOT NULL DEFAULT 1,
    CHECK (origin IN ('chat','manual')));
CREATE INDEX IF NOT EXISTS contact_uid ON contact (uid, updated DESC);
CREATE TABLE IF NOT EXISTS contact_addr (
    id BIGSERIAL PRIMARY KEY, contact_id BIGINT NOT NULL REFERENCES contact(id) ON DELETE CASCADE,
    uid TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL, type TEXT, fixed SMALLINT NOT NULL DEFAULT 0,
    pos INTEGER NOT NULL DEFAULT 0, created DOUBLE PRECISION NOT NULL,
    CHECK (kind IN ('saga','fed','e164','email')),
    CHECK (type IS NULL OR type IN ('mobile','home','work','other')), CHECK (char_length(value) <= 300));
CREATE UNIQUE INDEX IF NOT EXISTS contact_addr_one ON contact_addr (uid, kind, value);
CREATE INDEX IF NOT EXISTS contact_addr_val ON contact_addr (kind, value);
CREATE INDEX IF NOT EXISTS contact_addr_cid ON contact_addr (contact_id);
-- Gruppen (2.5, Chat-Standard B, saga/chat_grp.py, Migration 29): angeheftete Nachrichten je Chat (hoechstens 3; Inhalt
-- bleibt verschluesselt, der Server kennt nur die Kennung) und Meldungen an die Saga-Admins. chat_report.text ist nur der
-- Klartext, den die meldende Person freiwillig mitschickt; items = JSON [{id, ts, sender:{handle, name, uid?}}] (uid nur
-- fuer Konten dieses Servers, nur im Admin-Bereich). reporter geht mit dem Konto (NULL).
CREATE TABLE IF NOT EXISTS chat_pin (
    chat_id BIGINT NOT NULL REFERENCES chat(id) ON DELETE CASCADE, msg_seq BIGINT NOT NULL REFERENCES chat_msg(seq) ON DELETE CASCADE,
    msg_id TEXT NOT NULL, by_uid TEXT, at DOUBLE PRECISION NOT NULL, PRIMARY KEY (chat_id, msg_seq));
CREATE TABLE IF NOT EXISTS chat_report (
    id BIGSERIAL PRIMARY KEY, reporter TEXT, chat_id BIGINT, chat_kind TEXT NOT NULL DEFAULT '', chat_ref TEXT,
    reason TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', items TEXT NOT NULL DEFAULT '[]', created DOUBLE PRECISION NOT NULL,
    state TEXT NOT NULL DEFAULT 'open', done_by TEXT, done_at DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS chat_report_reporter ON chat_report (reporter, created);
CREATE INDEX IF NOT EXISTS chat_report_state ON chat_report (state, created);
-- Diagnose-Meldungen (2.5, saga/diagstore.py, Migration 32, Admin -> Diagnose): Kopie der Log-Zeilen clientlog/clientdiag/
-- pmdiag/calldiag (bereinigt, Konto nur als HMAC-Hash acct, keine IP-Adressen); ref = Kennung D-XXXXX bzw. Anruf-ID
-- gekuerzt, client = App und Version. Aufbewahrung diag.keep_days, Obergrenze diag.max_rows (purge im Wartungslauf).
CREATE TABLE IF NOT EXISTS diag_event (
    id BIGSERIAL PRIMARY KEY, ts DOUBLE PRECISION NOT NULL, kind TEXT NOT NULL, ref TEXT, acct TEXT, client TEXT,
    data JSONB NOT NULL);
CREATE INDEX IF NOT EXISTS diag_event_ts ON diag_event (ts);
CREATE INDEX IF NOT EXISTS diag_event_kind_ts ON diag_event (kind, ts);
CREATE INDEX IF NOT EXISTS diag_event_ref ON diag_event (ref);
-- Gjallarhorn (2.5, saga/horn.py, Konzept v2 §2.10, Migration 16): Knotenregister (eingebauter Knoten + gekoppelte) und
-- Kopplungs-Token (nur als SHA-256, einmalig, 30 min). pub = Ed25519-Knotenschluessel (Base64), load = letzte Lastmeldung,
-- dns_ids = Cloudflare-Eintraege (P7), removed = entfernt (pub gesperrt). Wahrheitswerte als SMALLINT wie ueberall (db._arg).
-- Keine Konto- oder Geraetedaten.
CREATE TABLE IF NOT EXISTS horn_node (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, pub TEXT NOT NULL, builtin SMALLINT NOT NULL DEFAULT 0,
    url TEXT, v4 TEXT, v6 TEXT, udp SMALLINT NOT NULL DEFAULT 0, share SMALLINT NOT NULL DEFAULT 0,
    version TEXT, state TEXT NOT NULL DEFAULT 'neu', load JSONB, link_mbit INTEGER,
    dns_ids JSONB, created DOUBLE PRECISION NOT NULL, seen DOUBLE PRECISION, removed DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS horn_pair (
    token_hash TEXT PRIMARY KEY, name TEXT NOT NULL, share SMALLINT NOT NULL DEFAULT 0,
    expires DOUBLE PRECISION NOT NULL, used DOUBLE PRECISION);
-- Horn-Fix (2.5, saga/calls.py _rate_db): Grenze fuer Kandidaten-Abrufe (/horn) in der Datenbank, damit sie auch mit
-- mehreren Prozessen fuer den ganzen Server gilt. k = Topf|Geraet, festes Zeitfenster ab start, n = Abrufe darin.
CREATE TABLE IF NOT EXISTS horn_rate (k TEXT PRIMARY KEY, start DOUBLE PRECISION NOT NULL, n INTEGER NOT NULL);
-- Gjallarhorn P6 (saga/horn_ops.py): gesperrte Knotenschluessel (Entfernen), Pruefprotokoll der Knoten (nur Kennungen,
-- keine Konto-/Geraetedaten) und Kontingente je verbundenem Server fuer geteilte Knoten (P10 nutzt sie; NULL = Standard
-- aus calls.share_legs / calls.share_mbit, off = Notaus).
CREATE TABLE IF NOT EXISTS horn_ban (pub TEXT PRIMARY KEY, node_id TEXT, at DOUBLE PRECISION NOT NULL);
CREATE TABLE IF NOT EXISTS horn_log (
    id BIGSERIAL PRIMARY KEY, ts DOUBLE PRECISION NOT NULL, node_id TEXT, name TEXT, event TEXT NOT NULL, detail TEXT);
CREATE INDEX IF NOT EXISTS horn_log_ts ON horn_log (ts);
CREATE TABLE IF NOT EXISTS horn_share (
    peer_id INTEGER PRIMARY KEY, allowed SMALLINT NOT NULL DEFAULT 1, legs INTEGER, mbit INTEGER,
    off SMALLINT NOT NULL DEFAULT 0, updated DOUBLE PRECISION);
-- Oeffentliche API (2.5, Paket 1 E5-E7, saga/apitok.py, saga/api_v1.py, saga/webhooks.py, saga/mcp.py, Migration 25).
-- api_token: Schluessel "sga_..." nur als SHA-256 (hash), Bereiche (scopes, JSON-Liste), optionale Seitenbaeume (roots, JSON-Liste
-- von Seiten-IDs; NULL = alles, was das Konto sehen darf), Ablauf (expires, NULL = unbegrenzt - nur mit Admin-Freigabe),
-- revoked = widerrufen (Zeile bleibt fuer die Anzeige "widerrufen" kurz stehen). Getrennt von app_token (hk_ ohne Bereiche).
CREATE TABLE IF NOT EXISTS api_token (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, name TEXT NOT NULL, hash TEXT NOT NULL UNIQUE, prefix TEXT NOT NULL,
    scopes TEXT NOT NULL DEFAULT '[]', roots TEXT, created DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION,
    last_used DOUBLE PRECISION, revoked DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS api_token_uid ON api_token (uid);
-- webhook: Ziel-URL, Geheimnis verschluesselt (secret_enc, auth._enc), Ereignisse (events, JSON-Liste), roots wie oben,
-- token_id = angelegt ueber diesen API-Token (Widerruf des Tokens schaltet ab), fail_streak = Fehlschlaege in Folge.
-- webhook_delivery: Ausgangskorb + Protokoll (die letzten 50 je Hook). Gleiche (Hook, Seite, Art) innerhalb der Wartezeit
-- werden zusammengefasst (Autosave). actor = wer (intern, nie ausgeliefert - die Nutzlast bekommt nur Handle/Anzeigename).
CREATE TABLE IF NOT EXISTS webhook (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, url TEXT NOT NULL, secret_enc TEXT NOT NULL, events TEXT NOT NULL DEFAULT '[]',
    roots TEXT, token_id BIGINT, active SMALLINT NOT NULL DEFAULT 1, fail_streak INTEGER NOT NULL DEFAULT 0,
    created DOUBLE PRECISION NOT NULL, last_ok DOUBLE PRECISION, last_error TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS webhook_uid ON webhook (uid);
CREATE TABLE IF NOT EXISTS webhook_delivery (
    id BIGSERIAL PRIMARY KEY, hook_id BIGINT NOT NULL REFERENCES webhook(id) ON DELETE CASCADE, event_id TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL, note_id BIGINT, db_id BIGINT, actor TEXT, changed TEXT NOT NULL DEFAULT '[]',
    created DOUBLE PRECISION NOT NULL, next_try DOUBLE PRECISION, attempts INTEGER NOT NULL DEFAULT 0,
    locked_until DOUBLE PRECISION, status TEXT NOT NULL DEFAULT 'pending', last_code INTEGER, last_error TEXT NOT NULL DEFAULT '',
    done DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS webhook_delivery_due ON webhook_delivery (next_try) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS webhook_delivery_hook ON webhook_delivery (hook_id, id);
-- MCP mit OAuth (2.6, Bugs-DB 2264, saga/oauth.py, Migration 43). oauth_client: dynamisch registrierte Clients (RFC 7591),
-- id = client_id (zufaellig), redirect_uris JSON-Liste (exakter Vergleich), auth_method none|client_secret_post|
-- client_secret_basic, secret_hash nur als SHA-256. oauth_grant = eine "verbundene App" einer Person (Zustimmung):
-- Bereiche (JSON-Liste, nie tel), resource (= BASE_URL/mcp), revoked = getrennt bzw. Wiederverwendung erkannt (why).
-- oauth_code: Autorisierungs-Code (nur Hash, einmalig, kurzlebig, PKCE S256). oauth_refresh: Refresh-Token (nur Hash,
-- Rotation - used gesetzt = verbraucht; ein zweites Mal -> ganze Kette gesperrt, ausser innerhalb von 30 s, solange der
-- Nachfolger (parent = Hash des Vorgaengers) unbenutzt ist). Zugriffstoken stehen in api_token
-- (Spalte grant_id, Migration 43) und gelten nur fuer /mcp.
CREATE TABLE IF NOT EXISTS oauth_client (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, redirect_uris TEXT NOT NULL, auth_method TEXT NOT NULL DEFAULT 'none',
    secret_hash TEXT, grant_types TEXT NOT NULL DEFAULT '["authorization_code"]', created DOUBLE PRECISION NOT NULL,
    last_used DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS oauth_grant (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, client_id TEXT NOT NULL REFERENCES oauth_client(id) ON DELETE CASCADE,
    scopes TEXT NOT NULL DEFAULT '[]', resource TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION,
    last_used DOUBLE PRECISION, revoked DOUBLE PRECISION, why TEXT);
CREATE INDEX IF NOT EXISTS oauth_grant_uid ON oauth_grant (uid);
CREATE INDEX IF NOT EXISTS oauth_grant_client ON oauth_grant (client_id);
CREATE TABLE IF NOT EXISTS oauth_code (
    hash TEXT PRIMARY KEY, grant_id BIGINT NOT NULL REFERENCES oauth_grant(id) ON DELETE CASCADE, client_id TEXT NOT NULL,
    redirect_uri TEXT NOT NULL, challenge TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL, used DOUBLE PRECISION);
CREATE TABLE IF NOT EXISTS oauth_refresh (
    hash TEXT PRIMARY KEY, grant_id BIGINT NOT NULL REFERENCES oauth_grant(id) ON DELETE CASCADE,
    created DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL, used DOUBLE PRECISION, parent TEXT);
CREATE INDEX IF NOT EXISTS oauth_refresh_grant ON oauth_refresh (grant_id);
-- Erwaehnungen (2.5, P6-5, saga/mentions.py): Index der Personen, die in einer Seite erwaehnt sind (span.hk-mention data-u im
-- Inhalt). person = kanonische Kennung (lokaler Benutzername bzw. Prinzipal '@name@host'), verlaesst den Server nie roh.
-- Gepflegt beim Speichern (gleiche Transaktion). first_* = erste Erwaehnung, gone_at = gerade nicht mehr im Inhalt,
-- notified = Mitteilung page.mention verschickt (bzw. still uebernommen: Duplikat, Vorlage, Import, Version, Verschieben).
-- Mitteilung nur einmal je (Seite, Person); entprellt (erst, wenn die Erwaehnung nach SAGA_MENTION_DELAY noch steht).
CREATE TABLE IF NOT EXISTS note_mention (
    note_id BIGINT NOT NULL REFERENCES note(id) ON DELETE CASCADE, person TEXT NOT NULL, block_id TEXT NOT NULL DEFAULT '',
    first_by TEXT, first_at DOUBLE PRECISION NOT NULL, gone_at DOUBLE PRECISION, notified DOUBLE PRECISION,
    PRIMARY KEY (note_id, person));
CREATE INDEX IF NOT EXISTS note_mention_person ON note_mention (person);
CREATE INDEX IF NOT EXISTS note_mention_due ON note_mention (first_at) WHERE notified IS NULL;
-- Synchronisierte Bloecke (2.5, P6-6, saga/synced.py): das Original steht als Block {type: "synced", data: {sid, blocks}}
-- in Seite note_id (block_id), Kopien in anderen Seiten nur als {sid} - den Inhalt setzt der Server beim Lesen je
-- Betrachter ein. content = zuletzt gespeicherter Inhalt des Originals (Cache, Anzeige "Original geloescht"), rev =
-- Revision der Seite des Originals dazu. Keine Fremdschluessel auf note: der letzte Inhalt bleibt fuer die Kopien.
-- synced_ref = auf welchen Seiten eine Kopie steht (Anzeige "auf N Seiten verwendet").
CREATE TABLE IF NOT EXISTS synced_block (
    sid TEXT PRIMARY KEY, owner TEXT NOT NULL, note_id BIGINT NOT NULL, block_id TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '[]', rev BIGINT NOT NULL DEFAULT 0, updated DOUBLE PRECISION NOT NULL, gone_at DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS synced_block_note ON synced_block (note_id);
CREATE TABLE IF NOT EXISTS synced_ref (
    sid TEXT NOT NULL, note_id BIGINT NOT NULL REFERENCES note(id) ON DELETE CASCADE, PRIMARY KEY (sid, note_id));
CREATE INDEX IF NOT EXISTS synced_ref_note ON synced_ref (note_id);
-- Eigener Status (2.6, Bugs-DB 2029, saga/user_status.py): Verfuegbar/Beschaeftigt/Nicht stoeren je Konto. until NULL =
-- bis auf Weiteres (until <= jetzt gilt als available, die Ablauf-Schleife raeumt auf), text hoechstens 80 Zeichen und nur
-- bei source manual (RT-29: keine Spalte fuer Fokus-Namen der Apps), source manual|focus|system, ver steigt bei jeder
-- Aenderung (Cache, 409). prefs = Einstellungen, exc = Ausnahmen [{t: user, u} | {t: group, g}]. Keine Zeile = available.
CREATE TABLE IF NOT EXISTS user_status (
    uid TEXT PRIMARY KEY, state TEXT NOT NULL DEFAULT 'available', until DOUBLE PRECISION,
    text TEXT CHECK (text IS NULL OR char_length(text) <= 80), source TEXT NOT NULL DEFAULT 'manual',
    since DOUBLE PRECISION NOT NULL, updated DOUBLE PRECISION NOT NULL, ver BIGINT NOT NULL DEFAULT 1,
    prefs JSONB NOT NULL DEFAULT '{}', exc JSONB NOT NULL DEFAULT '[]',
    CHECK (state IN ('available', 'busy', 'dnd')), CHECK (source IN ('manual', 'focus', 'system')));
CREATE INDEX IF NOT EXISTS user_status_until ON user_status (until) WHERE until IS NOT NULL;
-- Gedaechtnis (2.6, Bugs-DB 2581, saga/memory.py, docs/MEMORY.md): Embedding je Zeile der gebundenen Gedaechtnis-
-- Datenbank eines Kontos. vec = float32 (Little Endian, Laenge 1), text_hash = SHA-256 des eingebetteten Texts, model/dim
-- des Endpunkts (anderes Modell = veraltet). hits/last_hit = Abruf-Zaehler (Wahrheit; in die Spalten "Abrufe"/"Letzter
-- Abruf" gebuendelt gespiegelt, mirrored = letzte Spiegelung). Nur Ableitung - fehlt sie, rechnet Saga neu. Ohne
-- Fremdschluessel auf note (Rueckweg: eine aeltere Version muss das Backup trotz neuer Tabelle zurueckspielen koennen,
-- tests/sicherung.py) - verwaiste Zeilen raeumt der Abgleich (saga.memory.sync) auf. 2807 B3 (Migration 44): ein_ew/gen_ew =
-- abklingende Zaehler gezeigt/genutzt (Halbwertszeit = Gewicht dauer_half_life_days), ew_at = letzte Fortschreibung.
-- 2918 (Migration 47): hook_ew = abklingende Einblendungen des Hooks (zaehlen nicht als gezeigt), gleiche Zeitbasis ew_at.
CREATE TABLE IF NOT EXISTS mem_vec (
    note_id BIGINT PRIMARY KEY, uid TEXT NOT NULL, model TEXT NOT NULL,
    dim INTEGER NOT NULL, vec BYTEA NOT NULL, text_hash TEXT NOT NULL, hits INTEGER NOT NULL DEFAULT 0,
    last_hit DOUBLE PRECISION, mirrored DOUBLE PRECISION, updated DOUBLE PRECISION NOT NULL,
    ein_ew DOUBLE PRECISION NOT NULL DEFAULT 0, gen_ew DOUBLE PRECISION NOT NULL DEFAULT 0, ew_at DOUBLE PRECISION,
    hook_ew DOUBLE PRECISION NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS mem_vec_uid ON mem_vec (uid);
-- Gedaechtnis Stufe 3 (2.6, Bugs-DB 2603, saga/memory_shadow.py, docs/MEMORY.md 12): Schattenmodus Phase 1 - Verknuepfungen
-- zwischen Zeilen der Gedaechtnis-Datenbank (mem_link, a < b, Gewicht klingt lazy bis zur Untergrenze ab, nie geloescht
-- ausser die Zeile ist weg), Spuren je recall (mem_trace, 30 Tage, nie der Fragetext - nur HMAC und <= 8 Stichworte),
-- Handeingriffe (mem_link_log, Phase 2). Wie mem_vec ohne Fremdschluessel auf note (Rueckweg mit aelterem Backup).
CREATE TABLE IF NOT EXISTS mem_link (
    a BIGINT NOT NULL, b BIGINT NOT NULL, uid TEXT NOT NULL,
    gewicht DOUBLE PRECISION NOT NULL, untergrenze DOUBLE PRECISION NOT NULL, treffer INTEGER NOT NULL DEFAULT 0,
    zuletzt DOUBLE PRECISION NOT NULL, angelegt DOUBLE PRECISION NOT NULL, herkunft TEXT NOT NULL,
    gepinnt BOOLEAN NOT NULL DEFAULT FALSE, PRIMARY KEY (a, b), CHECK (a < b),
    CHECK (herkunft IN ('aehnlich', 'gemeinsam', 'hand')),
    CHECK (untergrenze >= 0 AND untergrenze <= gewicht AND gewicht <= 1));
CREATE INDEX IF NOT EXISTS mem_link_uid_a ON mem_link (uid, a);
CREATE INDEX IF NOT EXISTS mem_link_uid_b ON mem_link (uid, b);
CREATE TABLE IF NOT EXISTS mem_trace (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, at DOUBLE PRECISION NOT NULL, quelle TEXT NOT NULL,
    frage_hash TEXT NOT NULL, stichworte TEXT NOT NULL DEFAULT '', lim SMALLINT NOT NULL,
    treffer JSONB NOT NULL DEFAULT '[]', neu JSONB NOT NULL DEFAULT '[]', genutzt JSONB NOT NULL DEFAULT '[]',
    gekappt SMALLINT NOT NULL DEFAULT 0, zeichen INTEGER NOT NULL DEFAULT 0, daten JSONB NOT NULL DEFAULT '{}',
    CHECK (quelle IN ('embeddings', 'trigramm')), CHECK (char_length(stichworte) <= 160));
CREATE INDEX IF NOT EXISTS mem_trace_uid_at ON mem_trace (uid, at);
CREATE INDEX IF NOT EXISTS mem_trace_at ON mem_trace (at);
-- Handeingriffe (Phase 2): bis dahin leer
CREATE TABLE IF NOT EXISTS mem_link_log (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, at DOUBLE PRECISION NOT NULL, a BIGINT NOT NULL, b BIGINT NOT NULL,
    aktion TEXT NOT NULL, vorher JSONB, nachher JSONB, wer TEXT NOT NULL,
    CHECK (aktion IN ('anlegen', 'pinnen', 'loesen', 'staerken', 'schwaechen')));
CREATE INDEX IF NOT EXISTS mem_link_log_uid ON mem_link_log (uid, at);
-- Raumdisplay (raum_device): Migration 48 (Bugs-DB 2976) - neue Tabellen stehen ab 2.6 nur noch in MIGRATIONS
-- Bestand (erster Start, Backup von vor 2.2 zurueckgespielt): alles ohne abgeleitete Daten zum Abgleich vormerken
INSERT INTO note_stale (note_id, uid) SELECT n.id, n.uid FROM note n
 WHERE NOT EXISTS (SELECT 1 FROM note_derived d WHERE d.note_id = n.id) ON CONFLICT (note_id) DO NOTHING;
"""
# --- Schema-Versionen und Migrationen ----------------------------------------------------------------
# SCHEMA oben ist Stand 1 plus die Tabellen, die bis 2.6 dort mit CREATE TABLE IF NOT EXISTS dazukamen (ohne eigene
# Nummer). Ab Bugs-DB 2976 kommt alles Neue als nummerierte Migration hierher - neue Tabellen (CREATE TABLE IF NOT EXISTS,
# Indizes mit IF NOT EXISTS) genauso wie Aenderungen an bestehenden Tabellen oder Daten -, damit der Schema-Stand jede
# Aenderung kennt (aeltere Versionen starten danach nicht mehr: SchemaTooNew). SCHEMA_VERSION ergibt sich aus der hoechsten
# Nummer. Jede Migration laeuft genau einmal, in einer Transaktion, vorher legt Saga ein Backup an; sie muss trotzdem
# beliebig oft ausfuehrbar sein (IF NOT EXISTS). Frische Installation: SCHEMA anlegen, dann alle Migrationen der Reihe
# nach (ohne Backup - es gibt noch nichts). Neue Tabellen hier stehen automatisch in der Liste fuer das Zurueckspielen
# (_restore_tables liest MIGRATIONS mit).
MIGRATIONS = {
    # 1.0.0: App-Schluessel gehoert zu einer Geraete-Anmeldung (Widget/Teilen); aeltere automatische
    # Schluessel ("<Geraet> (automatisch)") ihrem Geraet zuordnen
    2: """
ALTER TABLE app_token ADD COLUMN IF NOT EXISTS device_id BIGINT;
UPDATE app_token t SET device_id = (SELECT d.id FROM device_login d WHERE d.uid = t.uid AND d.name = left(t.name, length(t.name) - 14)
                                    ORDER BY d.created DESC LIMIT 1)
 WHERE t.device_id IS NULL AND t.name LIKE '% (automatisch)';
""",
    # 1.2.0: Veroeffentlichen - Beenden/Zurueckziehen behaelt Adresse und Einstellungen (wieder veroeffentlichen = wie vorher)
    3: """
ALTER TABLE note_publish ADD COLUMN IF NOT EXISTS active INTEGER NOT NULL DEFAULT 1;
ALTER TABLE note_publish ADD COLUMN IF NOT EXISTS withdrawn_at DOUBLE PRECISION;
ALTER TABLE note_publish ADD COLUMN IF NOT EXISTS withdrawn_by TEXT;
""",
    # 1.3.0: Teilen - wer eine Seite zuletzt geaendert hat (Hinweis beim Speicher-Konflikt "X hat diese Seite gerade geaendert")
    4: """
ALTER TABLE note ADD COLUMN IF NOT EXISTS updated_by TEXT;
""",
    # 1.3.0: Teilen - wer eine Seite angelegt hat ("Angelegt von"), wer eine gesicherte Fassung geschrieben hat (Versionen)
    5: """
ALTER TABLE note ADD COLUMN IF NOT EXISTS created_by TEXT;
ALTER TABLE note_version ADD COLUMN IF NOT EXISTS author TEXT;
""",
    # 2.1.0: Zweiter Faktor (mfa_*), Profilbilder (avatar*), Anrufe (chat_call*). Die Tabellen legt SCHEMA oben an
    # (CREATE TABLE IF NOT EXISTS - auf testing-Installationen gibt es sie schon); diese Migration hebt den Schema-Stand,
    # damit 2.0.x und aelter auf einer 2.1-Datenbank NICHT mehr starten (SchemaTooNew): sonst liefe z. B. 2.0.0 weiter
    # und liesse Konten mit 2FA nur mit dem Passwort hinein. Sie prueft nur, dass die Tabellen da sind (aendert nichts,
    # beliebig oft ausfuehrbar); vorher legt init_schema wie bei jeder Migration ein Backup an.
    6: """
SELECT 1 FROM mfa_passkey, mfa_totp, mfa_recovery, mfa_challenge, avatar, avatar_img, chat_call, chat_call_signal LIMIT 0;
""",
    # 2.3.0: Foederation Protokoll 2 - Faehigkeiten und Admin-Schalter je verbundener Instanz, Adressbuch-Stand,
    # Ausgangskorb mit Reihenfolge je Kette (chain) und Ereignis-Kennung (idempotent beim Empfaenger)
    7: """
ALTER TABLE fed_peer ADD COLUMN IF NOT EXISTS protocol INTEGER NOT NULL DEFAULT 1;
ALTER TABLE fed_peer ADD COLUMN IF NOT EXISTS caps TEXT NOT NULL DEFAULT '[]';
ALTER TABLE fed_peer ADD COLUMN IF NOT EXISTS caps_at DOUBLE PRECISION;
ALTER TABLE fed_peer ADD COLUMN IF NOT EXISTS opts TEXT NOT NULL DEFAULT '{}';
ALTER TABLE fed_peer ADD COLUMN IF NOT EXISTS dir_seq BIGINT NOT NULL DEFAULT 0;
ALTER TABLE fed_peer ADD COLUMN IF NOT EXISTS dir_cfg TEXT NOT NULL DEFAULT '';
ALTER TABLE fed_peer ADD COLUMN IF NOT EXISTS dir_at DOUBLE PRECISION;
ALTER TABLE fed_outbox ADD COLUMN IF NOT EXISTS chain TEXT;
ALTER TABLE fed_outbox ADD COLUMN IF NOT EXISTS ev_id TEXT;
CREATE INDEX IF NOT EXISTS fed_outbox_chain ON fed_outbox (peer_id, chain, id) WHERE chain IS NOT NULL;
CREATE INDEX IF NOT EXISTS fed_outbox_due ON fed_outbox (next_try);
""",
    # 2.3.0: Chats und Anrufe ueber Servergrenzen (saga/fed_chat.py, saga/fed_calls.py) - globale Chat-Kennung (ref) mit
    # Heimserver (home_peer, NULL = dieser Server), Reihenfolge des Heims (fseq), Zustand je Mitglied (Nachrichtenanfrage),
    # Absender-Handle und mitsignierter KI-Hash je Nachricht, Gegenstelle eines Anrufs, Epoche je Kette (nach Zurueckspielen
    # eines Backups neu) und die signierte Geraete-Liste (saga-chat/v2/devices). Lokale Chats (v=1) bleiben unveraendert.
    8: """
ALTER TABLE chat ADD COLUMN IF NOT EXISTS v INTEGER NOT NULL DEFAULT 1;
ALTER TABLE chat ADD COLUMN IF NOT EXISTS ref TEXT;
ALTER TABLE chat ADD COLUMN IF NOT EXISTS home_peer INTEGER;
ALTER TABLE chat ADD COLUMN IF NOT EXISTS fseq BIGINT NOT NULL DEFAULT 0;
ALTER TABLE chat ADD COLUMN IF NOT EXISTS fstate TEXT NOT NULL DEFAULT '';
CREATE UNIQUE INDEX IF NOT EXISTS chat_ref_u ON chat (ref) WHERE ref IS NOT NULL;
ALTER TABLE chat_member ADD COLUMN IF NOT EXISTS state TEXT NOT NULL DEFAULT 'ok';
ALTER TABLE chat_msg ADD COLUMN IF NOT EXISTS fseq BIGINT;
ALTER TABLE chat_msg ADD COLUMN IF NOT EXISTS sender_handle TEXT;
ALTER TABLE chat_msg ADD COLUMN IF NOT EXISTS ai TEXT;
ALTER TABLE chat_msg ADD COLUMN IF NOT EXISTS fstate TEXT;
CREATE INDEX IF NOT EXISTS chat_msg_fseq ON chat_msg (chat_id, fseq) WHERE fseq IS NOT NULL;
ALTER TABLE chat_call ADD COLUMN IF NOT EXISTS peer_id INTEGER;
ALTER TABLE chat ADD COLUMN IF NOT EXISTS fep TEXT NOT NULL DEFAULT '';
ALTER TABLE fed_chain_out ADD COLUMN IF NOT EXISTS epoch TEXT NOT NULL DEFAULT '';
ALTER TABLE fed_chain_in ADD COLUMN IF NOT EXISTS epoch TEXT NOT NULL DEFAULT '';
ALTER TABLE chat_fed_cert ADD COLUMN IF NOT EXISTS dset TEXT;
""",
    # 2.3.0: Teilen ueber Servergrenzen vollstaendig (saga/fed_pages.py) - Dateien, die eine Person einer anderen Instanz in
    # eine Seite hier hochlaedt: gehoeren dem Eigentuemer der Seite (zaehlen bei ihm), fed_by = Prinzipal '@name@host'
    # (eigene Grenze je fremder Person), fed_note = Seite (Vorschau gleich nach dem Hochladen, noch vor dem Speichern).
    9: """
ALTER TABLE file ADD COLUMN IF NOT EXISTS fed_by TEXT;
ALTER TABLE file ADD COLUMN IF NOT EXISTS fed_note BIGINT;
CREATE INDEX IF NOT EXISTS file_fed_by ON file (uid, fed_by) WHERE fed_by IS NOT NULL;
""",
    # 2.4.0 (Etappe E0, Anrufe - Grundgeruest): Raum-Fassung v (1 = 1:1 wie 2.1/2.3, 3 = Raum ab E4), Topologie topo
    # (p2p | mesh | spaeter sfu) und Art kind (dm | group) - in E0 bleiben alle Anrufe v=1/p2p/dm. Dazu die beim Anrufen
    # bzw. Annehmen vom Geraet gemeldeten Faehigkeiten (caps_a = anrufendes, caps_b = annehmendes Geraet; JSON-Liste, nur
    # Hinweis fuer Oberflaeche und Grenzen - massgeblich sind die signierten caps im versiegelten Body).
    # Erweiterung in E4 (Migration 12): Endpunkte je Geraet in einer EIGENEN Tabelle chat_call_leg (call_id, device, who,
    # peer_id, role, state, replaces, caps, joined, left_at, seen; PK (call_id, device), FK auf chat_call ON DELETE CASCADE)
    # und chat_call_invite; caps_a/caps_b werden dort als caps der beiden ersten Endpunkte uebernommen, caller/callee und
    # caller_device/callee_device bleiben fuer 2.3-Code und Foederation gefuellt. Neue Tabellen mit Fremdschluessel auf
    # chat_call: _RESTORE_DROP entfernt sie vor dem Zurueckspielen (seit 2454 alle Tabellen dieser Version, von selbst).
    10: """
ALTER TABLE chat_call ADD COLUMN IF NOT EXISTS v SMALLINT NOT NULL DEFAULT 1;
ALTER TABLE chat_call ADD COLUMN IF NOT EXISTS topo TEXT NOT NULL DEFAULT 'p2p';
ALTER TABLE chat_call ADD COLUMN IF NOT EXISTS kind TEXT NOT NULL DEFAULT 'dm';
ALTER TABLE chat_call ADD COLUMN IF NOT EXISTS caps_a TEXT NOT NULL DEFAULT '[]';
ALTER TABLE chat_call ADD COLUMN IF NOT EXISTS caps_b TEXT NOT NULL DEFAULT '[]';
""",
    # 2.4.0 (Etappe E2, Videos im Chat): Format je Anhang (1 = ein Block wie bis 2.3, 2 = saga-file/v2 blockweise mit
    # wahlfreiem Zugriff) und fuer Zwischenkopien von Anhaengen anderer Server (Range-Abruf, chatfile2) die Bitmap der schon
    # geholten 1-MiB-Einheiten (NULL = ganze Datei wie bis 2.3); Index je Konto fuer den Chat-Speicher (/api/chat/me "used").
    # Die Tabelle chat_upload legt SCHEMA an.
    11: """
ALTER TABLE chat_file ADD COLUMN IF NOT EXISTS fmt SMALLINT NOT NULL DEFAULT 1;
ALTER TABLE chat_file_fed ADD COLUMN IF NOT EXISTS have BYTEA;
CREATE INDEX IF NOT EXISTS chat_file_uid ON chat_file (uid);
""",
    # 2.4.0 (Etappen E4/E5, Anrufe als Raum): Endpunkte je Geraet (chat_call_leg) und Einladungen eines Gruppenanrufs
    # (chat_call_invite) legt SCHEMA oben an. Hier: lead = Server, der den Anruf fuehrt (NULL = dieser; Direkt-Anruf: der
    # Server der anrufenden Person wie 2.3, Gruppenanruf: das Heim des Chats), Geraete-Faehigkeiten als Hinweis
    # (chat_device.caps, z. B. "multi" - wer keines hat, wird zu Gruppenanrufen nicht eingeladen) und die Endpunkte
    # laufender Anrufe aus caller_device/callee_device. Beliebig oft ausfuehrbar.
    12: """
ALTER TABLE chat_call ADD COLUMN IF NOT EXISTS lead INTEGER;
ALTER TABLE chat_device ADD COLUMN IF NOT EXISTS caps TEXT NOT NULL DEFAULT '[]';
UPDATE chat_call SET lead=peer_id WHERE lead IS NULL AND peer_id IS NOT NULL AND caller LIKE '@%' AND kind='dm';
INSERT INTO chat_call_leg (call_id, device, who, peer_id, role, state, caps, joined, seen)
  SELECT id, caller_device, caller, CASE WHEN caller LIKE '@%' THEN peer_id END, 'member', 'active', caps_a, created, seen_a
    FROM chat_call WHERE state<>'ended' ON CONFLICT DO NOTHING;
INSERT INTO chat_call_leg (call_id, device, who, peer_id, role, state, caps, joined, seen)
  SELECT id, callee_device, callee, CASE WHEN callee LIKE '@%' THEN peer_id END, 'member', 'active', caps_b, answered, seen_b
    FROM chat_call WHERE state='active' AND callee_device IS NOT NULL ON CONFLICT DO NOTHING;
""",
    # 2.4.0 (Gelesen-Bestaetigungen und Online-Status, saga/chat_status.py): die Tabellen chat_receipt und chat_seen legt
    # SCHEMA oben an (CREATE TABLE IF NOT EXISTS). Diese Migration hebt nur den Schema-Stand (wie 6) und prueft, dass sie da
    # sind - aeltere Versionen starten danach nicht mehr auf dieser Datenbank. Beim Zusammenfuehren von 11 (E2) und 12
    # (E4/E5) auf 13 umnummeriert (diese prueft nur, beliebig oft ausfuehrbar).
    13: """
SELECT 1 FROM chat_receipt, chat_seen LIMIT 0;
""",
    # 2.4.0 (Testrunde): Gravatar nur mit Einwilligung - neue Konten beginnen mit "aus". Bestehende Zeilen: bis 2.3 war 1
    # der Spaltenstandard und jede Zeile entstand beim ersten Profilbild-Abruf - eine 1 ist also keine Einwilligung, und
    # eine ausdrueckliche Wahl "an" ist davon nicht zu unterscheiden. Daher fuer ALLE Konten aus, zwischengespeicherte
    # Gravatar-Bilder weg (ver+1: Clients laden neu); wer Gravatar will, schaltet es einmal neu ein. Dazu die harte Kontosperre
    # nach sehr vielen Fehlversuchen ueber viele Adressen (Tabelle login_lock legt SCHEMA an) und Suchtext neu ableiten
    # fuer Seiten mit Bloecken, die bisher technische Werte lieferten (notes.SPECIAL_BLOCKS). Beliebig oft ausfuehrbar.
    14: """
ALTER TABLE avatar ALTER COLUMN gravatar SET DEFAULT 0;
UPDATE avatar SET gravatar=0, g_found=0, g_checked=NULL, ver=ver+1
  WHERE uid NOT LIKE '@%' AND (gravatar<>0 OR uid IN (SELECT uid FROM avatar_img WHERE src='gravatar'));
DELETE FROM avatar_img WHERE src='gravatar';
SELECT 1 FROM login_lock LIMIT 0;
INSERT INTO note_stale (note_id, uid) SELECT id, uid FROM note WHERE format='blocks' AND (strpos(body, '"embed"') > 0
  OR strpos(body, '"buttons"') > 0 OR strpos(body, '"calendar"') > 0 OR strpos(body, '"database"') > 0
  OR strpos(body, '"attaches"') > 0 OR strpos(body, '"tasks"') > 0) ON CONFLICT (note_id) DO NOTHING;
""",
    # 2.5.0 (Chat-Stufe 3, Konzept "Krypto v3 ueber Handles"): Umstellpunkt je Chat (v3_seq = letzte Nachricht im alten
    # Format v1; NULL = nie umgestellt bzw. von Anfang an Stufe 3; v3_at = Zeitpunkt, v3_forced = per Stichtag trotz
    # aelterer Geraete), Bearbeitungen am Original (edit_seq = neueste
    # Bearbeitung, kein Verlauf; edited_at, edit_n) bzw. an der Bearbeitung (edit_of = msg_id des Originals). Seiten-Chats,
    # die 2.3 auf v2 umgestellt hat, bekommen v3_seq = letzte Nachricht v1 (Altbestand). Die Tabelle chat_reaction legt
    # SCHEMA oben an. Beliebig oft ausfuehrbar.
    15: """
ALTER TABLE chat ADD COLUMN IF NOT EXISTS v3_seq BIGINT;
ALTER TABLE chat ADD COLUMN IF NOT EXISTS v3_at DOUBLE PRECISION;
ALTER TABLE chat ADD COLUMN IF NOT EXISTS v3_forced SMALLINT NOT NULL DEFAULT 0;
ALTER TABLE chat_msg ADD COLUMN IF NOT EXISTS edit_of TEXT;
ALTER TABLE chat_msg ADD COLUMN IF NOT EXISTS edit_seq BIGINT;
ALTER TABLE chat_msg ADD COLUMN IF NOT EXISTS edited_at DOUBLE PRECISION;
ALTER TABLE chat_msg ADD COLUMN IF NOT EXISTS edit_n INTEGER NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS chat_msg_edit_of ON chat_msg (edit_of) WHERE edit_of IS NOT NULL;
UPDATE chat SET v3_seq=(SELECT MAX(m.seq) FROM chat_msg m WHERE m.chat_id=chat.id AND m.sender_handle IS NULL AND m.kind IN ('msg','title'))
  WHERE v=2 AND v3_seq IS NULL AND EXISTS (SELECT 1 FROM chat_msg m WHERE m.chat_id=chat.id AND m.sender_handle IS NULL AND m.kind IN ('msg','title'));
UPDATE chat SET v3_at=COALESCE((SELECT m.created FROM chat_msg m WHERE m.seq=chat.v3_seq), chat.created) WHERE v3_seq IS NOT NULL AND v3_at IS NULL;
SELECT 1 FROM chat_reaction LIMIT 0;
""",
    # 2.5.0 (Gjallarhorn P3, saga/horn.py): aktueller Knoten eines Endpunkts (Hinweis fuer Kandidaten und Steuerung; NULL =
    # Mesh bzw. noch keiner). Die Tabellen horn_node und horn_pair legt SCHEMA oben an. (15 = Chat-Stufe 3.)
    # Beliebig oft ausfuehrbar.
    16: """
ALTER TABLE chat_call_leg ADD COLUMN IF NOT EXISTS node TEXT;
CREATE INDEX IF NOT EXISTS chat_call_leg_node ON chat_call_leg (node) WHERE node IS NOT NULL AND state='active';
SELECT 1 FROM horn_node, horn_pair LIMIT 0;
""",
    # 2.5.0 (Gjallarhorn P6-P8, saga/horn_ops.py): Kopplung "Erweitern" - oeffentliche Kennung fuer den Live-Fortschritt
    # (nie der Code selbst), gebundene Saga-Adresse, UDP-Wunsch, erster Knotenschluessel (Neuversuch nach Firewall-Fix
    # nur mit demselben Schluessel), Fortschritt. Knoten: Port, letzte Port-Pruefung, Zertifikats- und Update-Status,
    # Leeren seit, Auslastung je Tag (Erweitern-Hinweis). Beliebig oft ausfuehrbar.
    17: """
ALTER TABLE horn_pair ADD COLUMN IF NOT EXISTS id TEXT;
ALTER TABLE horn_pair ADD COLUMN IF NOT EXISTS saga TEXT;
ALTER TABLE horn_pair ADD COLUMN IF NOT EXISTS udp SMALLINT NOT NULL DEFAULT 1;
ALTER TABLE horn_pair ADD COLUMN IF NOT EXISTS pub TEXT;
ALTER TABLE horn_pair ADD COLUMN IF NOT EXISTS node_id TEXT;
ALTER TABLE horn_pair ADD COLUMN IF NOT EXISTS progress JSONB;
ALTER TABLE horn_pair ADD COLUMN IF NOT EXISTS created DOUBLE PRECISION;
CREATE UNIQUE INDEX IF NOT EXISTS horn_pair_id ON horn_pair (id) WHERE id IS NOT NULL;
ALTER TABLE horn_node ADD COLUMN IF NOT EXISTS port INTEGER;
ALTER TABLE horn_node ADD COLUMN IF NOT EXISTS checks JSONB;
ALTER TABLE horn_node ADD COLUMN IF NOT EXISTS cert JSONB;
ALTER TABLE horn_node ADD COLUMN IF NOT EXISTS upd JSONB;
ALTER TABLE horn_node ADD COLUMN IF NOT EXISTS drain DOUBLE PRECISION;
ALTER TABLE horn_node ADD COLUMN IF NOT EXISTS stats JSONB;
SELECT 1 FROM horn_ban, horn_log, horn_share LIMIT 0;
""",
    # 2.5.0 (Chat-Mehrfachauswahl, saga/chat.py): "fuer mich ausblenden" auf allen eigenen Geraeten. Die Tabelle chat_hidden
    # legt SCHEMA oben an. Beliebig oft ausfuehrbar.
    18: """
SELECT 1 FROM chat_hidden LIMIT 0;
""",
    # 2.5.0 (Seite gestalten, G9): Schriftart je Seite ('serif' | 'mono', NULL = Standard) und kleiner Text - wie wide.
    # Beliebig oft ausfuehrbar.
    19: """
ALTER TABLE note ADD COLUMN IF NOT EXISTS font TEXT;
ALTER TABLE note ADD COLUMN IF NOT EXISTS small INTEGER NOT NULL DEFAULT 0;
""",
    # 2.5.0 (Paket 2, Import): Laeufe von Importen (saga/importer.py). Die Tabelle import_run legt SCHEMA oben an;
    # Laeufe, die beim Neustart noch liefen, gelten als abgebrochen. Beliebig oft ausfuehrbar.
    21: """
SELECT 1 FROM import_run LIMIT 0;
""",
    # 2.5.0 (P3 Stufe 1, saga.merge): Basisstaende fuer das blockweise Zusammenfuehren (20/21: andere Etappen). Die Tabelle note_base legt SCHEMA
    # oben an. Kein Kopieren des Bestands: beim Speichern legt Saga auch den bisherigen Stand als Basis ab, wenn er fehlt.
    # Beliebig oft ausfuehrbar.
    22: """
ALTER TABLE note_base ADD COLUMN IF NOT EXISTS sent TEXT;
ALTER TABLE note_base ADD COLUMN IF NOT EXISTS sent_title TEXT;
""",
    # 2.5.0 (Paket 1, Personen-Eigenschaft, saga/people.py): Tabelle row_person und ihr Trigger stehen in SCHEMA oben;
    # Personen-Werte gab es vorher nicht - nichts nachzutragen. Beliebig oft ausfuehrbar.
    23: """
SELECT 1 FROM row_person LIMIT 0;
""",
    # 2.5.0 (Paket 7, Aufgabenquellen, saga/tasksrc.py): Tabellen task_source und row_done stehen in SCHEMA oben; vorher
    # gab es keine Quellen - nichts nachzutragen. Beliebig oft ausfuehrbar.
    24: """
SELECT 1 FROM task_source LIMIT 0;
SELECT 1 FROM row_done LIMIT 0;
""",
    # 2.5.0 (Paket 1 E5-E7: API-Tokens, /api/v1, Webhooks, MCP): Tabellen api_token, webhook, webhook_delivery legt SCHEMA
    # oben an; es gibt keinen Bestand. Beliebig oft ausfuehrbar.
    25: """
SELECT 1 FROM api_token, webhook, webhook_delivery LIMIT 0;
""",
    # 2.5.0 (P6-5/P6-6: Erwaehnungen, synchronisierte Bloecke): Tabellen note_mention, synced_block, synced_ref legt SCHEMA
    # oben an. Bestand: Erwaehnungen in vorhandenen Seiten gelten als schon mitgeteilt (keine Mitteilungsflut) - das
    # erledigt saga/mentions.py beim naechsten Speichern (Personen, die schon im alten Stand standen, still). Beliebig oft.
    26: """
SELECT 1 FROM note_mention, synced_block, synced_ref LIMIT 0;
""",
    # 2.5.0 (P3 Stufe 2, saga/collab.py): CRDT-Zustand note_crdt und Update-Log note_crdt_log legt SCHEMA oben an. Kein
    # Bestand: der Zustand entsteht beim ersten Live-Oeffnen deterministisch aus note.body. Beliebig oft ausfuehrbar.
    27: """
SELECT 1 FROM note_crdt, note_crdt_log LIMIT 0;
""",
    # 2.5.0 (Kontakte, saga/contacts.py): Tabelle chat_contact legt SCHEMA oben an. Bestand: rueckwirkend aus vorhandenen
    # Direkt-Chats und freien Gruppen - die Kennungen (HMAC-Handles) entstehen in Python, daher fuellt
    # contacts.backfill_once() beim naechsten Start einmalig (Merker setting chat_contact_fill; hier zurueckgesetzt,
    # falls ein Backup mit Merker eingespielt wurde). Beliebig oft ausfuehrbar.
    28: """
SELECT 1 FROM chat_contact LIMIT 0;
DELETE FROM setting WHERE k='chat_contact_fill';
""",
    # 2.5.0 (Chat-Standard B, saga/chat_grp.py): Gruppenbild und Beschreibung freier Gruppen als verschluesselte Nachricht
    # (kind 'desc'/'avatar', wie der Name) - der Server merkt sich nur die Folgenummer; Gruppenrechte (perm_info: wer Name/
    # Bild/Beschreibung aendert, perm_send: wer schreibt; 'all' | 'admins'). Tabellen chat_pin, chat_report legt SCHEMA oben
    # an. Bestand: alle Gruppen wie bisher ('all'). Beliebig oft ausfuehrbar.
    29: """
ALTER TABLE chat ADD COLUMN IF NOT EXISTS desc_seq BIGINT;
ALTER TABLE chat ADD COLUMN IF NOT EXISTS avatar_seq BIGINT;
ALTER TABLE chat ADD COLUMN IF NOT EXISTS perm_info TEXT NOT NULL DEFAULT 'all';
ALTER TABLE chat ADD COLUMN IF NOT EXISTS perm_send TEXT NOT NULL DEFAULT 'all';
SELECT 1 FROM chat_pin, chat_report LIMIT 0;
""",
    # 2.5.0 (Chat-Alltag, saga/chat.py "Chat-Alltag"): Stand je Person und Chat in chat_pref - muted_until (Stummschalten
    # mit Dauer: Zeitpunkt, -1 = fuer immer, NULL = aus), notify (all|mentions|none, NULL = all), pinned_at (angeheftet seit),
    # unread_mark (als ungelesen markiert), hide_at (Gruppen-/Seiten-Chat fuer mich ausgeblendet seit), mention_seq (neueste
    # Nachricht, in der ich erwaehnt wurde). Bestand: stummgeschaltete Mitgliedschaften (chat_member.muted) gelten als "fuer
    # immer" (muted_until -1); chat_member.muted bleibt als abgeleiteter Spiegel fuer aeltere Versionen. Beliebig oft ausfuehrbar.
    30: """
ALTER TABLE chat_pref ADD COLUMN IF NOT EXISTS muted_until DOUBLE PRECISION;
ALTER TABLE chat_pref ADD COLUMN IF NOT EXISTS notify TEXT;
ALTER TABLE chat_pref ADD COLUMN IF NOT EXISTS pinned_at DOUBLE PRECISION;
ALTER TABLE chat_pref ADD COLUMN IF NOT EXISTS unread_mark SMALLINT NOT NULL DEFAULT 0;
ALTER TABLE chat_pref ADD COLUMN IF NOT EXISTS hide_at DOUBLE PRECISION;
ALTER TABLE chat_pref ADD COLUMN IF NOT EXISTS mention_seq BIGINT NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS chat_pref_mute ON chat_pref (muted_until) WHERE muted_until > 0;
INSERT INTO chat_pref (chat_id, uid, muted_until) SELECT chat_id, uid, -1 FROM chat_member WHERE muted<>0 AND left_at IS NULL
    ON CONFLICT (chat_id, uid) DO UPDATE SET muted_until=-1 WHERE chat_pref.muted_until IS NULL OR chat_pref.muted_until=0;
""",
    # 2.5 (M3, 3.11.2026): Tiptap wird Standard-Editor. Seit T2 hat jedes Speichern von Admin -> Allgemein
    # editor.engine = "editorjs" abgelegt, auch ohne bewusste Wahl. Einmalig auf "tiptap" umstellen; wer danach
    # Editor.js waehlt, behaelt es. "choice" bleibt unveraendert.
    31: """
UPDATE setting SET v = jsonb_set(v::jsonb, '{engine}', '"tiptap"')::text
 WHERE k = 'editor' AND v::jsonb->>'engine' = 'editorjs';
""",
    # 2.5 (Admin -> Diagnose, 3.11.2026): Diagnose-Meldungen der Clients zusaetzlich zur Log-Zeile in der Datenbank
    # (saga/diagstore.py). Tabelle diag_event legt SCHEMA oben an (hier nochmal, falls SCHEMA aelter waere) - Bestand: leer.
    # Beliebig oft ausfuehrbar.
    32: """
CREATE TABLE IF NOT EXISTS diag_event (
    id BIGSERIAL PRIMARY KEY, ts DOUBLE PRECISION NOT NULL, kind TEXT NOT NULL, ref TEXT, acct TEXT, client TEXT,
    data JSONB NOT NULL);
CREATE INDEX IF NOT EXISTS diag_event_ts ON diag_event (ts);
CREATE INDEX IF NOT EXISTS diag_event_kind_ts ON diag_event (kind, ts);
CREATE INDEX IF NOT EXISTS diag_event_ref ON diag_event (ref);
""",
    # 2.5 (Push-Nutzlast, Entscheidung des Maintainers 8.11.2026, saga/push.py): je Abo die Sprache der App (lang, NULL =
    # Sprache des Kontos) und Faehigkeiten (caps, Komma-Liste, z. B. 'update' = nimmt Aktualisierungen bereits gezeigter
    # Mitteilungen an). Dazu chat_link.error (saga/chat.py): Bestaetigung scheiterte (z. B. 'device_limit') - das neue
    # Geraet erfaehrt es beim Abholen statt weiter zu warten. Bestand: leer (wie bisher). Beliebig oft ausfuehrbar.
    33: """
ALTER TABLE push_sub ADD COLUMN IF NOT EXISTS lang TEXT;
ALTER TABLE push_sub ADD COLUMN IF NOT EXISTS caps TEXT NOT NULL DEFAULT '';
ALTER TABLE chat_link ADD COLUMN IF NOT EXISTS error TEXT;
""",
    # 2.5 (Titelbild-Galerie, saga/covers.py): vom Admin hochgeladene Bilder (id 'u-<hash>', Datei STATE_DIR/covers/<id>.jpg)
    # und Admin-Aenderungen an mitgelieferten Bildern (builtin=1: ausgeblendet, Titel/Gruppe/Position). deleted=1: entfernt,
    # aber noch von Seiten genutzt (Datei bleibt, nicht mehr waehlbar). Bestand: keine Zeilen. Beliebig oft ausfuehrbar.
    34: """
CREATE TABLE IF NOT EXISTS cover_gallery (
    id TEXT PRIMARY KEY, builtin INTEGER NOT NULL DEFAULT 0, hidden INTEGER NOT NULL DEFAULT 0,
    deleted INTEGER NOT NULL DEFAULT 0, title TEXT, artist TEXT, date TEXT, source TEXT, url TEXT, grp TEXT,
    pos DOUBLE PRECISION, created DOUBLE PRECISION, created_by TEXT);
""",
    # 2.5 (BookOrbit Phase 1, saga/bookorbit.py): Verbindung je Konto zu einer BookOrbit-Instanz. secret = Refresh-Token
    # (rotierend, verschluesselt wie Kalender-Passwoerter), nie das Passwort; state 'ok' | 'expired' (BookOrbit lehnt das
    # Token ab -> secret NULL, neu anmelden); refreshed = letzte Erneuerung (Hintergrund etwa taeglich). Bestand: keine
    # Zeilen. Beliebig oft ausfuehrbar.
    35: """
CREATE TABLE IF NOT EXISTS bookorbit_link (
    uid TEXT PRIMARY KEY, base_url TEXT NOT NULL, account TEXT, secret TEXT, state TEXT NOT NULL DEFAULT 'ok',
    refresh_exp DOUBLE PRECISION, created DOUBLE PRECISION, refreshed DOUBLE PRECISION, updated DOUBLE PRECISION);
""",
    # 2.6 (Bugs-DB 2266 K-A, Konzept K22): Akteur-Weichen - person|service, svc:kollegin|svc:bridge|svc:bot, im Auftrag von
    # (saga/actor.py). NULL = die Person selbst (Bestand unveraendert); author/updated_by/actor_uid bleiben die Person.
    # note.updated_actor (nur Dienste) geht beim Sichern in note_version. Beliebig oft ausfuehrbar.
    36: """
ALTER TABLE note ADD COLUMN IF NOT EXISTS updated_actor TEXT;
ALTER TABLE note_version ADD COLUMN IF NOT EXISTS actor_kind TEXT;
ALTER TABLE note_version ADD COLUMN IF NOT EXISTS actor TEXT;
ALTER TABLE note_version ADD COLUMN IF NOT EXISTS on_behalf_of TEXT;
ALTER TABLE notification ADD COLUMN IF NOT EXISTS actor_kind TEXT;
ALTER TABLE notification ADD COLUMN IF NOT EXISTS actor TEXT;
ALTER TABLE notification ADD COLUMN IF NOT EXISTS on_behalf_of TEXT;
""",
    # 2.6 (Bugs-DB 2029): eigener Status (saga/user_status.py) - chat_call.hold = warum ein Anruf zurueckgehalten wurde
    # ('dnd' = Nicht stoeren; setzt 2029-2, Wiederholungsanruf in repeat_s kommt durch). Tabelle user_status steht in SCHEMA.
    # Bestand: NULL (wie bisher). Beliebig oft ausfuehrbar.
    37: """
ALTER TABLE chat_call ADD COLUMN IF NOT EXISTS hold TEXT;
SELECT hold FROM chat_call LIMIT 0;
""",
    # 2.6 (Bugs-DB 2027a, Kontakte-Modell): Tabellen contact und contact_addr legt SCHEMA oben an. Bestand: je sichtbarem
    # chat_contact ein Kontakt (origin chat) mit fester Saga-/Fed-Adresse - fuellt contacts.book_fill_once() beim naechsten
    # Start einmalig (Merker setting contact_fill; hier zurueckgesetzt, falls ein Backup mit Merker eingespielt wurde).
    # Ausgeblendete Kontakte bekommen keinen Eintrag. Beliebig oft ausfuehrbar.
    38: """
SELECT 1 FROM contact, contact_addr LIMIT 0;
DELETE FROM setting WHERE k='contact_fill';
""",
    # 2.6 (Bugs-DB 2262, Push-Relais, docs/PUSH-RELAY.md): je APNs-Abo der Bundle-Bezeichner der App (topic, NULL = wie
    # bisher das Bundle des eigenen APNs-Schluessels). Abos mit Schluesseln (p256dh/auth, bei apns bisher leer) bekommen
    # Apple-Mitteilungen nur noch Ende-zu-Ende verschluesselt. Bestand: NULL (wie bisher). Beliebig oft ausfuehrbar.
    39: """
ALTER TABLE push_sub ADD COLUMN IF NOT EXISTS topic TEXT;
""",
    # 2.6 (Bugs-DB 2263-4, Anrufe mit 10+): chat_call.lim = Grenze (Endpunkte) eines Anrufs ueber Knoten, beim Start
    # festgehalten (saga/calls.py climit) - Umzug und Kaskade aendern sie nicht mehr. Bestand: NULL (wie bisher: Grenze
    # nach dem Knoten mit den meisten Endpunkten). Beliebig oft ausfuehrbar.
    40: """
ALTER TABLE chat_call ADD COLUMN IF NOT EXISTS lim SMALLINT;
SELECT lim FROM chat_call LIMIT 0;
""",
    # 2.6 (Bugs-DB 2264, MCP mit OAuth, saga/oauth.py): Zugriffstoken einer verbundenen App stehen in api_token mit
    # grant_id (oauth_grant.id) - sie gelten nur fuer /mcp und erscheinen nicht unter "API-Tokens". Tabellen oauth_* legt
    # SCHEMA oben an. Bestand: NULL (alle bisherigen sga_-Tokens unveraendert). Beliebig oft ausfuehrbar.
    41: """
ALTER TABLE api_token ADD COLUMN IF NOT EXISTS grant_id BIGINT;
ALTER TABLE oauth_refresh ADD COLUMN IF NOT EXISTS parent TEXT;
CREATE INDEX IF NOT EXISTS api_token_grant ON api_token (grant_id) WHERE grant_id IS NOT NULL;
SELECT 1 FROM oauth_client, oauth_grant, oauth_code, oauth_refresh LIMIT 0;
""",
    # 2.6 (Bugs-DB 2581, Gedaechtnis Stufe 2, saga/memory.py): Tabelle mem_vec (Embeddings der Gedaechtnis-Datenbank je
    # Konto) legt SCHEMA oben an (hier nochmal, falls SCHEMA aelter waere). Nichts an bestehenden Tabellen. Bestand: leer
    # (ab Werk ist kein Gedaechtnis gebunden). Beliebig oft ausfuehrbar.
    42: """
CREATE TABLE IF NOT EXISTS mem_vec (
    note_id BIGINT PRIMARY KEY, uid TEXT NOT NULL, model TEXT NOT NULL,
    dim INTEGER NOT NULL, vec BYTEA NOT NULL, text_hash TEXT NOT NULL, hits INTEGER NOT NULL DEFAULT 0,
    last_hit DOUBLE PRECISION, mirrored DOUBLE PRECISION, updated DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS mem_vec_uid ON mem_vec (uid);
SELECT 1 FROM mem_vec LIMIT 0;
""",
    # 2.6 (Bugs-DB 2601/2603, Gedaechtnis Stufe 3, saga/memory_shadow.py): Tabellen mem_link, mem_trace, mem_link_log
    # (Schattenmodus Phase 1; Handeingriffe erst Phase 2) legt SCHEMA oben an (hier nochmal, falls SCHEMA aelter waere).
    # Nichts an bestehenden Tabellen. Bestand: leer (ab Werk ist der Schattenmodus aus). Beliebig oft ausfuehrbar.
    43: """
CREATE TABLE IF NOT EXISTS mem_link (
    a BIGINT NOT NULL, b BIGINT NOT NULL, uid TEXT NOT NULL,
    gewicht DOUBLE PRECISION NOT NULL, untergrenze DOUBLE PRECISION NOT NULL, treffer INTEGER NOT NULL DEFAULT 0,
    zuletzt DOUBLE PRECISION NOT NULL, angelegt DOUBLE PRECISION NOT NULL, herkunft TEXT NOT NULL,
    gepinnt BOOLEAN NOT NULL DEFAULT FALSE, PRIMARY KEY (a, b), CHECK (a < b),
    CHECK (herkunft IN ('aehnlich', 'gemeinsam', 'hand')),
    CHECK (untergrenze >= 0 AND untergrenze <= gewicht AND gewicht <= 1));
CREATE INDEX IF NOT EXISTS mem_link_uid_a ON mem_link (uid, a);
CREATE INDEX IF NOT EXISTS mem_link_uid_b ON mem_link (uid, b);
CREATE TABLE IF NOT EXISTS mem_trace (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, at DOUBLE PRECISION NOT NULL, quelle TEXT NOT NULL,
    frage_hash TEXT NOT NULL, stichworte TEXT NOT NULL DEFAULT '', lim SMALLINT NOT NULL,
    treffer JSONB NOT NULL DEFAULT '[]', neu JSONB NOT NULL DEFAULT '[]', genutzt JSONB NOT NULL DEFAULT '[]',
    gekappt SMALLINT NOT NULL DEFAULT 0, zeichen INTEGER NOT NULL DEFAULT 0, daten JSONB NOT NULL DEFAULT '{}',
    CHECK (quelle IN ('embeddings', 'trigramm')), CHECK (char_length(stichworte) <= 160));
CREATE INDEX IF NOT EXISTS mem_trace_uid_at ON mem_trace (uid, at);
CREATE INDEX IF NOT EXISTS mem_trace_at ON mem_trace (at);
-- Handeingriffe (Phase 2): bis dahin leer
CREATE TABLE IF NOT EXISTS mem_link_log (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, at DOUBLE PRECISION NOT NULL, a BIGINT NOT NULL, b BIGINT NOT NULL,
    aktion TEXT NOT NULL, vorher JSONB, nachher JSONB, wer TEXT NOT NULL,
    CHECK (aktion IN ('anlegen', 'pinnen', 'loesen', 'staerken', 'schwaechen')));
CREATE INDEX IF NOT EXISTS mem_link_log_uid ON mem_link_log (uid, at);
SELECT 1 FROM mem_link, mem_trace, mem_link_log LIMIT 0;
""",
    # 2.6 (Bugs-DB 2807 B3, saga/memory.py, docs/MEMORY.md 4.5): dauerhafte, abklingende Zaehler je Gedaechtnis-Zeile fuer den
    # Dauerbrenner-Abzug - ein_ew (gezeigt), gen_ew (genutzt), ew_at (letzte Fortschreibung). Rein additiv (Standard 0/NULL):
    # aeltere Versionen lesen die Spalten nicht, der Rueckweg ist das Backup von vor dieser Migration (tests/sicherung.py).
    # Anfangswerte einmalig aus den Schatten-Spuren der letzten 30 Tage (nur wo der Schattenmodus an war), abgeklungen mit
    # der Standard-Halbwertszeit 14 Tage auf jetzt; dazu je Konto die abklingende Zahl der Abrufe (user_kv memory.abrufe_ew).
    # Nur Zeilen ohne ew_at bzw. Konten ohne Schluessel - beliebig oft ausfuehrbar.
    44: """
ALTER TABLE mem_vec ADD COLUMN IF NOT EXISTS ein_ew DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE mem_vec ADD COLUMN IF NOT EXISTS gen_ew DOUBLE PRECISION NOT NULL DEFAULT 0;
ALTER TABLE mem_vec ADD COLUMN IF NOT EXISTS ew_at DOUBLE PRECISION;
CREATE TEMP TABLE mig44_spur ON COMMIT DROP AS
    SELECT s.uid, s.treffer, s.genutzt, s.at, j.t, power(0.5, greatest(0, j.t - s.at) / 1209600.0) AS g
    FROM mem_trace s, (SELECT extract(epoch FROM now())::float8 AS t) j WHERE s.at >= j.t - 2592000;
UPDATE mem_vec v SET ein_ew = x.ein, gen_ew = x.gen, ew_at = x.t
FROM (SELECT uid, nid, sum(ein) AS ein, sum(gen) AS gen, max(t) AS t FROM (
        SELECT sp.uid, e.x::bigint AS nid, sp.g AS ein, 0::float8 AS gen, sp.t FROM mig44_spur sp,
            jsonb_array_elements_text(CASE WHEN jsonb_typeof(sp.treffer) = 'array' THEN sp.treffer ELSE '[]'::jsonb END) AS e(x)
            WHERE e.x ~ '^[0-9]{1,18}$'
        UNION ALL
        SELECT sp.uid, e.x::bigint, 0::float8, sp.g, sp.t FROM mig44_spur sp,
            jsonb_array_elements_text(CASE WHEN jsonb_typeof(sp.genutzt) = 'array' THEN sp.genutzt ELSE '[]'::jsonb END) AS e(x)
            WHERE e.x ~ '^[0-9]{1,18}$') q GROUP BY uid, nid) x
WHERE v.uid = x.uid AND v.note_id = x.nid AND v.ew_at IS NULL;
INSERT INTO user_kv (uid, k, v)
    SELECT uid, 'memory.abrufe_ew', json_build_object('n', round(sum(g)::numeric, 6), 'at', max(t))::text FROM mig44_spur GROUP BY uid
    ON CONFLICT (uid, k) DO NOTHING;
SELECT 1 FROM mem_vec WHERE ein_ew < 0 OR gen_ew < 0 LIMIT 0;
""",
    # 2.6 (Bugs-DB 2881, saga/appver.py): App-Plattform, App-Version und Zeitpunkt der letzten Meldung je Geraete-Anmeldung (nur
    # Admin-Anzeige, "alte App" vor mfa_strict). Nur drei neue, leere Spalten (NULL = nie gemeldet); nichts wird nachgetragen.
    # Beliebig oft ausfuehrbar; aeltere Versionen ignorieren die Spalten (alle Zugriffe benennen ihre Spalten).
    45: """
ALTER TABLE device_login ADD COLUMN IF NOT EXISTS app_platform TEXT;
ALTER TABLE device_login ADD COLUMN IF NOT EXISTS app_version TEXT;
ALTER TABLE device_login ADD COLUMN IF NOT EXISTS app_seen DOUBLE PRECISION;
""",
    # 2.6 (Bugs-DB 2351): Eigenschafts-Revision einer Zeile (props_rev), nur fuer die rev-Vorpruefung von MCP/Kollegin:
    # steigt bei jeder echten Aenderung der Eigenschaften, rev (Inhalt/Titel) bleibt unberuehrt. Rein additiv, Bestand 0.
    # Beliebig oft ausfuehrbar.
    46: """
ALTER TABLE note ADD COLUMN IF NOT EXISTS props_rev INTEGER NOT NULL DEFAULT 0;
""",
    # 2.6 (Bugs-DB 2918, saga/memory.py, docs/MEMORY.md 4.5): Einblendungen des UserPromptSubmit-Hooks getrennt von "gezeigt" -
    # mem_vec.hook_ew (abklingend, gleiche Zeitbasis ew_at wie ein_ew/gen_ew; die Konto-Zahl steht in user_kv
    # memory.einblendungen_ew und entsteht erst beim ersten Hook-Abruf). Nur eine neue Spalte mit Standard 0: ein_ew, gen_ew,
    # ew_at und memory.abrufe_ew bleiben wie sie sind (alte Hook-Anteile darin klingen mit der Halbwertszeit ab, nichts wird
    # zurueckgerechnet). Beliebig oft ausfuehrbar; aeltere Versionen ignorieren die Spalte (alle Zugriffe benennen ihre Spalten).
    47: """
ALTER TABLE mem_vec ADD COLUMN IF NOT EXISTS hook_ew DOUBLE PRECISION NOT NULL DEFAULT 0;
SELECT 1 FROM mem_vec WHERE hook_ew < 0 LIMIT 0;
""",
    # 2.6 (Bugs-DB 2956/2976, saga/raum.py): Raumdisplay - eng begrenzter Geraetezugang (Kuechentablet o. ae.) eines Kontos
    # (uid = Besitzer). Token "sgr_..." nur als SHA-256 (token_hash, UNIQUE = Index), prefix fuer die Anzeige, pubkey =
    # oeffentlicher Ed25519-Schluessel des Displays (Base64, Kopplung Bugs-DB 2957), gesperrt = Kopplung bleibt, jede Anfrage
    # 403 raum_gesperrt; Entkoppeln loescht die Zeile. einstellungen = Freigaben/Sprache des Displays (spaetere Tickets).
    # Die Tabelle stand mit 89af3d04 (Schema 47) zuerst in SCHEMA - Server mit diesem Stand haben sie schon, dann aendert
    # die Migration nichts (IF NOT EXISTS, gleiche Spalten). Frische Installationen und Stand 47 ohne Tabelle bekommen sie
    # hier. Nichts an bestehenden Tabellen. Beliebig oft ausfuehrbar.
    48: """
CREATE TABLE IF NOT EXISTS raum_device (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, name TEXT NOT NULL, raum TEXT NOT NULL DEFAULT '',
    pubkey TEXT NOT NULL DEFAULT '', token_hash TEXT NOT NULL UNIQUE, prefix TEXT NOT NULL,
    created DOUBLE PRECISION NOT NULL, last_seen DOUBLE PRECISION, app_version TEXT NOT NULL DEFAULT '',
    gesperrt BOOLEAN NOT NULL DEFAULT FALSE, einstellungen JSONB NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS raum_device_uid ON raum_device (uid);
SELECT 1 FROM raum_device LIMIT 0;
""",
    # 2.6 (Bugs-DB 2975, saga/raum.py): Grund der Sperre eines Raumdisplays - '' = nicht gesperrt, 'besitzer' = selbst
    # gesperrt (Einstellungen), 'abgemeldet' = alle Zugaenge des Kontos widerrufen (userdata.revoke_user_logins: "ueberall
    # abmelden", Passwortwechsel mit Abmelden, Konto gesperrt). Bestand: gesperrte Zeilen bekommen 'besitzer' (bis hierher
    # konnte nur der Besitzer sperren), sonst ''. Beliebig oft ausfuehrbar; aeltere Versionen ignorieren die Spalte (alle
    # Zugriffe benennen ihre Spalten).
    49: """
ALTER TABLE raum_device ADD COLUMN IF NOT EXISTS sperrgrund TEXT NOT NULL DEFAULT '';
UPDATE raum_device SET sperrgrund = 'besitzer' WHERE gesperrt AND sperrgrund = '';
SELECT sperrgrund FROM raum_device LIMIT 0;
""",
    # 2.6 (Bugs-DB 2957, saga/raum_koppeln.py): offene Kopplungen von Raumdisplays (QR mit Vergleichssymbolen). Je Zeile ein
    # Start des Displays: pid (Kennung fuer die Abfrage), code_hash (HMAC des Codes - der Klartext steht nur im QR und auf
    # dem Display), geheimnis_hash (SHA-256 des abhol_geheimnis), pubkey (Ed25519 des Displays, Base64), challenge (aktuelle
    # Server-Herausforderung fuer die Signatur), ip_key/net_key (HMAC der Adresse bzw. des IPv6-/48, '' bei IPv4 - nur fuer
    # die Grenzen beim Start). Einloesen setzt
    # uid/name/raum/eingeloest, Abholen abgeholt/device_id - das sgr_-Token entsteht erst beim Abholen und steht nie hier.
    # Zeilen verfallen eine Stunde nach Ablauf (raum_koppeln.starten raeumt auf). Nur eine neue Tabelle, nichts an
    # bestehenden. Beliebig oft ausfuehrbar.
    50: """
CREATE TABLE IF NOT EXISTS raum_pair (
    pid TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, geheimnis_hash TEXT NOT NULL, pubkey TEXT NOT NULL,
    app_version TEXT NOT NULL DEFAULT '', ip_key TEXT NOT NULL DEFAULT '', net_key TEXT NOT NULL DEFAULT '',
    challenge TEXT NOT NULL,
    created DOUBLE PRECISION NOT NULL, expires DOUBLE PRECISION NOT NULL, uid TEXT, name TEXT NOT NULL DEFAULT '',
    raum TEXT NOT NULL DEFAULT '', eingeloest DOUBLE PRECISION, abgeholt DOUBLE PRECISION, device_id BIGINT);
CREATE INDEX IF NOT EXISTS raum_pair_ip ON raum_pair (ip_key, created);
CREATE INDEX IF NOT EXISTS raum_pair_net ON raum_pair (net_key, created);
CREATE INDEX IF NOT EXISTS raum_pair_expires ON raum_pair (expires);
SELECT 1 FROM raum_pair LIMIT 0;
""",
    # 2.6 (Bugs-DB 2960, saga/raum_ha.py): Home-Assistant-Anbindung je Konto fuer die Raumdisplays. url = Basisadresse ohne
    # Pfad, token_enc = Fernet (eigene Ableitung "hk-ha|" + SECRET_KEY, nur schreibbar - nie in Antworten oder Logs),
    # pinned_ips = beim Speichern/Testen gepruefte Adressen (JSON-Liste, gegen DNS-Rebinding), ha_version/ist_admin/
    # geprueft_am = letzter Test, hinweise = Quittungen der einmaligen Hinweise ({"http": ts, "admin": ts}). Nur eine neue
    # Tabelle, nichts an bestehenden. Beliebig oft ausfuehrbar.
    51: """
CREATE TABLE IF NOT EXISTS user_ha (
    uid TEXT PRIMARY KEY, url TEXT NOT NULL DEFAULT '', token_enc TEXT NOT NULL DEFAULT '', token_am DOUBLE PRECISION,
    pinned_ips TEXT NOT NULL DEFAULT '[]', ha_version TEXT NOT NULL DEFAULT '', ist_admin BOOLEAN,
    geprueft_am DOUBLE PRECISION, hinweise JSONB NOT NULL DEFAULT '{}', geaendert DOUBLE PRECISION NOT NULL DEFAULT 0);
SELECT 1 FROM user_ha LIMIT 0;
""",
    # 3128 (Raumdisplay als eigener Lautsprecher, saga/raum_bruecke.py): optionale Adresse des Music-Assistant-Stream-Servers
    # je Konto (Schema://Host:Port ohne Pfad, leer = keine). Eine neue Spalte mit Standardwert, beliebig oft ausfuehrbar.
    52: """
ALTER TABLE user_ha ADD COLUMN IF NOT EXISTS ma_url TEXT NOT NULL DEFAULT '';
""",
    # 3123 (Gedaechtnis, saga/memory.py + saga/memory_bezug.py): Beziehungen zwischen Erinnerungen - gerichtete Kanten
    # von -> nach: art 'ersetzt' (von loest nach ab, auch teilweise) oder 'belegt' (von ist ein Beleg fuer die Regel nach).
    # Nur eine neue Tabelle, nichts an bestehenden; ohne Fremdschluessel auf note (wie mem_vec/mem_link: Rueckweg mit
    # aelterem Backup), verwaiste Kanten stoeren nicht (recall prueft, ob beide Seiten leben). Beliebig oft ausfuehrbar.
    53: """
CREATE TABLE IF NOT EXISTS mem_bezug (
    von BIGINT NOT NULL, nach BIGINT NOT NULL, art TEXT NOT NULL, uid TEXT NOT NULL, angelegt DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (von, nach, art), CHECK (art IN ('ersetzt', 'belegt')), CHECK (von <> nach));
CREATE INDEX IF NOT EXISTS mem_bezug_uid ON mem_bezug (uid);
SELECT 1 FROM mem_bezug LIMIT 0;
""",
    # 3255/3258 (Echo-Dots ueber den EchoMuse-Controller, saga/echo_geraete.py, saga/echo_timer.py): raum_device.art
    # ('display' wie bisher | 'echo'); echo_geraet = Zuordnung Controller-Geraet (Seriennummer) -> Raumgeraet eines Kontos
    # (raum_device_id UNIQUE, ohne Fremdschluessel wie mem_bezug: Rueckweg mit aelterem Backup; Aufraeumen ueber die Hooks
    # von saga/raum.py und den Abgleich), esphome_port/firmware/zuletzt aus dem letzten Abgleich; echo_timer = Timer eines
    # Echo-Geraets (ueberstehen Neustarts: ende = Zeitpunkt in Sekunden seit 1970, status laeuft|fertig|abgebrochen).
    # Nur Zusaetze, beliebig oft ausfuehrbar; aeltere Versionen ignorieren Spalte und Tabellen.
    54: """
ALTER TABLE raum_device ADD COLUMN IF NOT EXISTS art TEXT NOT NULL DEFAULT 'display';
CREATE TABLE IF NOT EXISTS echo_geraet (
    controller_id TEXT PRIMARY KEY, raum_device_id BIGINT NOT NULL UNIQUE, uid TEXT NOT NULL,
    esphome_port INTEGER, firmware TEXT NOT NULL DEFAULT '', zuletzt DOUBLE PRECISION, angelegt DOUBLE PRECISION NOT NULL);
CREATE INDEX IF NOT EXISTS echo_geraet_uid ON echo_geraet (uid);
CREATE TABLE IF NOT EXISTS echo_timer (
    id TEXT PRIMARY KEY, raum_device_id BIGINT NOT NULL, uid TEXT NOT NULL, name TEXT NOT NULL DEFAULT '',
    sekunden INTEGER NOT NULL, ende DOUBLE PRECISION NOT NULL, status TEXT NOT NULL DEFAULT 'laeuft',
    angelegt DOUBLE PRECISION NOT NULL, gemeldet DOUBLE PRECISION, CHECK (status IN ('laeuft', 'fertig', 'abgebrochen')));
CREATE INDEX IF NOT EXISTS echo_timer_geraet ON echo_timer (raum_device_id, status);
SELECT art FROM raum_device LIMIT 0;
SELECT 1 FROM echo_geraet LIMIT 0;
SELECT 1 FROM echo_timer LIMIT 0;
""",
    # 3289 (HA-Freigaben, saga/raum_ha.py): eine Freigabe je Entitaet statt je Aktion. raum_device.einstellungen->ha_aktionen
    # im alten Format ([{id, name, entity_id, dienst, device_class}], ein Eintrag je Aktion) wird je Entitaet zu EINEM
    # Eintrag {id, name, entity_id, dienste, device_class}: id, Name und device_class des ersten Eintrags, dienste = die
    # bisherigen Dienste in der Reihenfolge des Auftretens (nie mehr Rechte als vorher - kein Standard-Vollzugriff).
    # Wie raum_ha.zusammenfassen. Nur Zeilen mit mindestens einem Eintrag im alten Format (Schluessel "dienst"); danach
    # gibt es keinen mehr - ein zweiter Lauf aendert nichts. Eintraege, die kein Objekt sind, fallen weg (Leser
    # ueberspringen sie ohnehin). Ins Log nur Anzahlen (Raumgeraete, Entitaeten mit uneinheitlichen Namen).
    55: """
DO $mig55$
DECLARE n_dev integer := 0; n_uneinh integer := 0;
BEGIN
  WITH alt AS (
    SELECT r.id, r.einstellungen->'ha_aktionen' AS liste FROM raum_device r
    WHERE jsonb_typeof(r.einstellungen->'ha_aktionen') = 'array'
      AND EXISTS (SELECT 1 FROM jsonb_array_elements(r.einstellungen->'ha_aktionen') y
                  WHERE jsonb_typeof(y) = 'object' AND (y->'dienst') IS NOT NULL)
  ), el AS (
    SELECT a.id, e.x, e.pos, COALESCE(e.x->>'entity_id', '') AS eid
    FROM alt a CROSS JOIN LATERAL jsonb_array_elements(a.liste) WITH ORDINALITY e(x, pos)
    WHERE jsonb_typeof(e.x) = 'object'
  ), dienste AS (
    SELECT el.id, el.eid, d.v AS dienst, min(el.pos * 1000 + d.i) AS ord
    FROM el CROSS JOIN LATERAL (
      SELECT el.x->'dienst' AS v, 0::bigint AS i WHERE jsonb_typeof(el.x->'dienst') = 'string'
      UNION ALL
      SELECT t.v, t.i FROM jsonb_array_elements(CASE WHEN jsonb_typeof(el.x->'dienste') = 'array' THEN el.x->'dienste'
                                                     ELSE '[]'::jsonb END) WITH ORDINALITY t(v, i)
      WHERE jsonb_typeof(t.v) = 'string'
    ) d
    GROUP BY el.id, el.eid, d.v
  ), kopf AS (
    SELECT DISTINCT ON (el.id, el.eid) el.id, el.eid, el.x, el.pos FROM el ORDER BY el.id, el.eid, el.pos
  ), neu AS (
    SELECT a.id, COALESCE((SELECT jsonb_agg(jsonb_build_object(
             'id', COALESCE(k.x->>'id', ''), 'name', COALESCE(k.x->>'name', ''), 'entity_id', k.eid,
             'dienste', COALESCE((SELECT jsonb_agg(d.dienst ORDER BY d.ord) FROM dienste d WHERE d.id = k.id AND d.eid = k.eid),
                                 '[]'::jsonb),
             'device_class', COALESCE(k.x->>'device_class', '')) ORDER BY k.pos) FROM kopf k WHERE k.id = a.id),
           '[]'::jsonb) AS liste
    FROM alt a
  ), upd AS (
    UPDATE raum_device r SET einstellungen = r.einstellungen || jsonb_build_object('ha_aktionen', n.liste)
    FROM neu n WHERE r.id = n.id RETURNING r.id
  )
  SELECT (SELECT count(*) FROM upd),
         (SELECT count(*) FROM (SELECT 1 FROM el GROUP BY el.id, el.eid
                                HAVING count(DISTINCT lower(regexp_replace(btrim(COALESCE(el.x->>'name', '')), '\\s+', ' ', 'g'))) > 1) q)
    INTO n_dev, n_uneinh;
  IF n_dev > 0 THEN
    RAISE NOTICE 'Migration 55 (HA-Freigaben je Entitaet): % Raumgeraete umgestellt, % Entitaeten mit uneinheitlichen Namen (erster Name bleibt)',
      n_dev, n_uneinh;
  END IF;
END
$mig55$;
SELECT 1 FROM raum_device LIMIT 0;
""",
    # 3289 Nachtrag (Standard-Aktionen je Geraeteart, saga/raum_ki.sensibel): bestehende HA-Freigaben
    # (raum_device.einstellungen->ha_aktionen, Format seit 55: {id, name, entity_id, dienste, device_class}) nachziehen.
    #  - Lampen (entity_id light.*): immer alle ueblichen Aktionen - fehlende von light.turn_on, light.turn_off, light.toggle
    #    werden hinten angehaengt (vorhandene bleiben in ihrer Reihenfolge). Entscheidung des Betreibers: auch eine bewusst
    #    eingeschraenkte Lampe bekommt sie (gespeichert ist nicht, ob eine Aktion abgewaehlt oder nie angehakt war).
    #  - Rollos (cover.* mit gespeicherter device_class awning/blind/curtain/damper/shade/shutter) OHNE jede Aktion: der neue
    #    Standard (auf, zu, stopp, umschalten). Bisher hatte cover keinen Standard - eine leere Liste ist der Ausgangszustand,
    #    nicht eine Entscheidung. Rollos mit mindestens einer Aktion bleiben, wie sie sind (bewusst angehakt).
    #  - Alles andere (cover ohne/mit anderer Klasse, Tore, Schloesser, andere Domaenen) bleibt unberuehrt; es werden nie
    #    Aktionen entfernt. Die device_class kommt aus der Freigabe selbst (beim Freigeben aus HA gelesen) - kein Netz noetig.
    #    Beim Ausfuehren prueft SagaHa ohnehin live gegen HA (Tor/Tuer/Garage nach aktueller device_class fest gesperrt).
    #  - Nur Eintraege mit "dienste" als Liste; Lampen mit mehr als 13 Diensten (nur kaputte Daten) bleiben (Grenze 16).
    #    Andere Eintraege (kaputte, Nicht-Objekte) und andere Einstellungen bleiben unveraendert. Ein zweiter Lauf aendert
    #    nichts (Lampen haben dann alle drei, Rollos mindestens eine Aktion). Ins Log nur Anzahlen.
    56: """
DO $mig56$
DECLARE n_dev integer := 0; n_licht integer := 0; n_rollo integer := 0;
BEGIN
  WITH el AS (
    SELECT r.id, e.x, e.pos,
      CASE
        WHEN jsonb_typeof(e.x) = 'object' AND jsonb_typeof(e.x->'dienste') = 'array'
             AND COALESCE(e.x->>'entity_id', '') ~ '^light\\.[a-z0-9_]+$'
             AND jsonb_array_length(e.x->'dienste') <= 13
             AND NOT (e.x->'dienste' @> '["light.turn_on", "light.turn_off", "light.toggle"]'::jsonb)
          THEN 'licht'
        WHEN jsonb_typeof(e.x) = 'object' AND jsonb_typeof(e.x->'dienste') = 'array'
             AND COALESCE(e.x->>'entity_id', '') ~ '^cover\\.[a-z0-9_]+$'
             AND jsonb_array_length(e.x->'dienste') = 0
             AND lower(btrim(COALESCE(e.x->>'device_class', ''))) IN ('awning', 'blind', 'curtain', 'damper', 'shade', 'shutter')
          THEN 'rollo'
      END AS art
    FROM raum_device r CROSS JOIN LATERAL jsonb_array_elements(r.einstellungen->'ha_aktionen') WITH ORDINALITY e(x, pos)
    WHERE jsonb_typeof(r.einstellungen->'ha_aktionen') = 'array'
  ), neu AS (
    SELECT el.id, jsonb_agg(CASE el.art
             WHEN 'licht' THEN el.x || jsonb_build_object('dienste', (el.x->'dienste') || COALESCE(
               (SELECT jsonb_agg(s.v ORDER BY s.i)
                FROM jsonb_array_elements('["light.turn_on", "light.turn_off", "light.toggle"]'::jsonb) WITH ORDINALITY s(v, i)
                WHERE NOT ((el.x->'dienste') @> jsonb_build_array(s.v))), '[]'::jsonb))
             WHEN 'rollo' THEN el.x || jsonb_build_object('dienste',
               '["cover.open_cover", "cover.close_cover", "cover.stop_cover", "cover.toggle"]'::jsonb)
             ELSE el.x END ORDER BY el.pos) AS liste
    FROM el WHERE el.id IN (SELECT id FROM el WHERE art IS NOT NULL)
    GROUP BY el.id
  ), upd AS (
    UPDATE raum_device r SET einstellungen = r.einstellungen || jsonb_build_object('ha_aktionen', n.liste)
    FROM neu n WHERE r.id = n.id RETURNING r.id
  )
  SELECT (SELECT count(*) FROM upd), (SELECT count(*) FROM el WHERE art = 'licht'), (SELECT count(*) FROM el WHERE art = 'rollo')
    INTO n_dev, n_licht, n_rollo;
  IF n_dev > 0 THEN
    RAISE NOTICE 'Migration 56 (HA-Standard je Geraeteart): % Raumgeraete, % Lampen um an/aus/umschalten ergaenzt, % Rollos ohne Aktion mit Standard',
      n_dev, n_licht, n_rollo;
  END IF;
END
$mig56$;
SELECT 1 FROM raum_device LIMIT 0;
""",
    # 2675 (Gedaechtnis-Archiv Stufe 1, saga/memory_archiv.py, docs/MEMORY.md 15): gefilterte Rohprotokolle je Sitzung als
    # Stuecke (ein Austauschpaar, lange Paare in Teilen). mem_archiv_sitzung = eine Sitzung je (uid, kanal, sitzung), geloescht =
    # Grabstein (erneutes Hochladen legt nichts ab), wegweiser_* = Andockpunkt Stufe 2 (heute immer NULL). mem_archiv = Stueck
    # mit Volltext (tsvector 'simple', Kern-Postgres, keine Erweiterung), Vektor float16 (vec) und Vorzeichen-Bits (bits) fuer
    # die Vorauswahl; paar_hash erkennt dasselbe Paar in einer fortgesetzten Sitzung. mem_archiv_sperre = geloeschte Zeitraeume
    # (Paare darin werden nicht wieder abgelegt; kanal/projekt/sitzung NULL = alle). mem_archiv_weg = paar_hash geloeschter
    # Paare (kommen auch ueber eine fortgesetzte Sitzung mit kopiertem Verlauf nicht wieder; erneut hebt das auf). Nur neue
    # Tabellen, nichts an bestehenden; Fremdschluessel nur zwischen den neuen Tabellen. Beliebig oft ausfuehrbar. Rueckweg:
    # Backup vor-schema-57 oder DROP der vier Tabellen + schema_version 57.
    57: """
CREATE TABLE IF NOT EXISTS mem_archiv_sitzung (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, kanal TEXT NOT NULL, sitzung TEXT NOT NULL,
    projekt TEXT NOT NULL DEFAULT '', zweig TEXT NOT NULL DEFAULT '', beginn DOUBLE PRECISION NOT NULL,
    ende DOUBLE PRECISION NOT NULL, paare INTEGER NOT NULL DEFAULT 0, stuecke INTEGER NOT NULL DEFAULT 0,
    zeichen BIGINT NOT NULL DEFAULT 0, geschwaerzt INTEGER NOT NULL DEFAULT 0, client TEXT NOT NULL DEFAULT '',
    angelegt DOUBLE PRECISION NOT NULL, geaendert DOUBLE PRECISION NOT NULL, geloescht DOUBLE PRECISION,
    wegweiser_id BIGINT, wegweiser_stand DOUBLE PRECISION,
    UNIQUE (uid, kanal, sitzung), CHECK (kanal IN ('claude-code', 'chat', 'sprache')),
    CHECK (char_length(sitzung) BETWEEN 1 AND 200));
CREATE INDEX IF NOT EXISTS mem_archiv_sitzung_uid_beginn ON mem_archiv_sitzung (uid, beginn);
CREATE TABLE IF NOT EXISTS mem_archiv (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL,
    sitzung_id BIGINT NOT NULL REFERENCES mem_archiv_sitzung (id) ON DELETE CASCADE,
    kanal TEXT NOT NULL, projekt TEXT NOT NULL DEFAULT '', nr INTEGER NOT NULL, teil SMALLINT NOT NULL DEFAULT 0,
    zeit DOUBLE PRECISION NOT NULL, paar_hash TEXT NOT NULL, text TEXT NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig, text)) STORED,
    geschwaerzt SMALLINT NOT NULL DEFAULT 0, sensibel BOOLEAN NOT NULL DEFAULT FALSE,
    model TEXT NOT NULL DEFAULT '', vec BYTEA, bits BYTEA, text_hash TEXT NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0, last_hit DOUBLE PRECISION, angelegt DOUBLE PRECISION NOT NULL,
    UNIQUE (uid, paar_hash, teil), CHECK (char_length(text) <= 8000));
CREATE INDEX IF NOT EXISTS mem_archiv_sitzung_nr ON mem_archiv (sitzung_id, nr, teil);
CREATE INDEX IF NOT EXISTS mem_archiv_uid_zeit ON mem_archiv (uid, zeit);
CREATE INDEX IF NOT EXISTS mem_archiv_tsv ON mem_archiv USING gin (tsv);
CREATE INDEX IF NOT EXISTS mem_archiv_offen ON mem_archiv (uid) WHERE vec IS NULL;
CREATE TABLE IF NOT EXISTS mem_archiv_sperre (
    id BIGSERIAL PRIMARY KEY, uid TEXT NOT NULL, kanal TEXT, projekt TEXT, sitzung TEXT, von DOUBLE PRECISION NOT NULL,
    bis DOUBLE PRECISION NOT NULL, angelegt DOUBLE PRECISION NOT NULL, CHECK (von <= bis));
CREATE INDEX IF NOT EXISTS mem_archiv_sperre_uid ON mem_archiv_sperre (uid);
CREATE TABLE IF NOT EXISTS mem_archiv_weg (
    uid TEXT NOT NULL, paar_hash TEXT NOT NULL, angelegt DOUBLE PRECISION NOT NULL, PRIMARY KEY (uid, paar_hash));
SELECT 1 FROM mem_archiv_sitzung, mem_archiv, mem_archiv_sperre, mem_archiv_weg LIMIT 0;
""",
    # 3490 (Raumdisplay als Anruf-Geraet, saga/raum_anruf.py, Stufe 1 Paket 1): raum_anruf_geraet = Anruf-Schluessel eines
    # Displays (eigene Domaene saga-raum/v1/anruf-geraet, nie ein chat_device); cert/ident_pub = Zertifikat des Besitzers
    # (gilt nur gegen die aktuelle Chat-Identitaet), caps = Faehigkeiten des Displays (JSON, z. B. mikro_aus).
    # raum_anruf_bestaetigung = offene Bestaetigungen (10 min). Ohne Fremdschluessel wie echo_geraet (Rueckweg mit aelterem
    # Backup; Aufraeumen ueber die Hooks von saga/raum.py, USER_TABLES und die Anmeldung). Nur neue Tabellen, beliebig oft
    # ausfuehrbar; Rueckweg: Backup vor-schema-58 oder DROP der beiden Tabellen + schema_version 58.
    58: """
CREATE TABLE IF NOT EXISTS raum_anruf_geraet (
    raum_device_id BIGINT PRIMARY KEY, uid TEXT NOT NULL, device TEXT NOT NULL UNIQUE, sign_pub TEXT NOT NULL,
    enc_pub TEXT NOT NULL, disp_tag TEXT NOT NULL, cert TEXT, ident_pub TEXT, caps JSONB NOT NULL DEFAULT '{}',
    created DOUBLE PRECISION NOT NULL, confirmed DOUBLE PRECISION);
CREATE INDEX IF NOT EXISTS raum_anruf_geraet_uid ON raum_anruf_geraet (uid);
CREATE TABLE IF NOT EXISTS raum_anruf_bestaetigung (
    id TEXT PRIMARY KEY, raum_device_id BIGINT NOT NULL, uid TEXT NOT NULL, expires DOUBLE PRECISION NOT NULL,
    state TEXT NOT NULL DEFAULT 'offen', cert TEXT, mac TEXT, CHECK (state IN ('offen', 'bestaetigt', 'abgeholt')));
CREATE INDEX IF NOT EXISTS raum_anruf_bestaetigung_geraet ON raum_anruf_bestaetigung (raum_device_id);
CREATE INDEX IF NOT EXISTS raum_anruf_bestaetigung_uid ON raum_anruf_bestaetigung (uid);
SELECT 1 FROM raum_anruf_geraet, raum_anruf_bestaetigung LIMIT 0;
""",
    # 3660 (QR-Kopplung mit Bestaetigung im Web, saga/app_login.py): Zustand des Codes (open -> waiting -> approved -> done,
    # waiting -> denied, waiting/approved -> conflict; abgelaufen ergibt sich aus der Zeit, 'expired' nur vorsorglich erlaubt),
    # Poll-Geheimnis der App (nur Hash), Zeitpunkte und die Angaben der Anfrage fuer die Anzeige im Web. Schon benutzte
    # Codes aelterer Versionen gelten als abgeholt. Nur neue Spalten + ein Index, beliebig oft ausfuehrbar; Rueckweg: Backup
    # vor-schema-59 (die Codes gelten ohnehin nur Minuten).
    59: """
ALTER TABLE pair_code ADD COLUMN IF NOT EXISTS state TEXT NOT NULL DEFAULT 'open'
    CHECK (state IN ('open', 'waiting', 'approved', 'done', 'denied', 'conflict', 'expired'));
ALTER TABLE pair_code ADD COLUMN IF NOT EXISTS poll_hash TEXT;
ALTER TABLE pair_code ADD COLUMN IF NOT EXISTS scanned_at DOUBLE PRECISION;
ALTER TABLE pair_code ADD COLUMN IF NOT EXISTS decided_at DOUBLE PRECISION;
ALTER TABLE pair_code ADD COLUMN IF NOT EXISTS last_poll DOUBLE PRECISION;
ALTER TABLE pair_code ADD COLUMN IF NOT EXISTS req_device TEXT;
ALTER TABLE pair_code ADD COLUMN IF NOT EXISTS req_platform TEXT;
ALTER TABLE pair_code ADD COLUMN IF NOT EXISTS req_ip TEXT;
ALTER TABLE pair_code ADD COLUMN IF NOT EXISTS req_app_key INTEGER NOT NULL DEFAULT 0;
UPDATE pair_code SET state = 'done' WHERE used_at IS NOT NULL AND state = 'open';
CREATE UNIQUE INDEX IF NOT EXISTS pair_code_poll ON pair_code (poll_hash) WHERE poll_hash IS NOT NULL;
""",
    # 2675 Stufe 1b (Chats aus claude.ai, saga/memory_archiv.py, docs/MEMORY.md 15.7): Sitzungsmarke sitzung_sensibel - Stuecke
    # einer so markierten Sitzung (persoenliche Chats) erscheinen bei recall archiv "auto" nie, nur bei "immer" und beim Lesen
    # per id. Eigener Name, weil mem_archiv.sensibel schon "in diesem Stueck wurde geschwaerzt" heisst. Klebrig: ein Upload
    # setzt sie nur auf TRUE, zurueck nur ueber archiv_markieren. Nur eine neue Spalte mit Standard FALSE (bestehende Sitzungen
    # bleiben unmarkiert), beliebig oft ausfuehrbar. Rueckweg: Backup vor-schema-60 oder
    # ALTER TABLE mem_archiv_sitzung DROP COLUMN IF EXISTS sitzung_sensibel + schema_version 60 entfernen.
    60: """
ALTER TABLE mem_archiv_sitzung ADD COLUMN IF NOT EXISTS sitzung_sensibel BOOLEAN NOT NULL DEFAULT FALSE;
SELECT sitzung_sensibel FROM mem_archiv_sitzung LIMIT 0;
""",
    # 2928: Instanz-Eintraege, zuerst die Produktiv-Marke (k='produktiv'). Eigene Tabelle in der Datenbank (nicht STATE_DIR,
    # nicht setting): wandert mit jedem vollstaendigen Dump, jeder Sicherung und jedem Klon mit. Gesetzt nur per
    # python run.py sandbox markieren, entfernt nur von python run.py sandbox entschaerfen. Mit SAGA_SANDBOX=1 startet
    # der Server auf einer markierten Datenbank nicht (saga/sandbox.py server_guard). Nur eine neue Tabelle, beliebig oft
    # ausfuehrbar; Rueckweg: DROP TABLE IF EXISTS instanz + schema_version 61 entfernen.
    61: """
CREATE TABLE IF NOT EXISTS instanz (k TEXT PRIMARY KEY, v TEXT NOT NULL, at DOUBLE PRECISION NOT NULL);
""",
}
SCHEMA_VERSION = max([1, *MIGRATIONS])
BACKUP_DIR = os.path.join(os.environ.get("STATE_DIR", "/data"), "backups")
BACKUP_KEEP = int(os.environ.get("BACKUP_KEEP", "10"))


class SchemaTooNew(RuntimeError):
    pass


def schema_version(c=None):
    """Stand der Datenbank (None = noch leer)"""
    if c is None:
        with psycopg.connect(DATABASE_URL) as c2:
            return schema_version(c2)
    if c.execute("SELECT to_regclass('public.schema_version')").fetchone()[0] is None:
        return None
    return c.execute("SELECT max(v) FROM schema_version").fetchone()[0]


def _pg_env():
    """Verbindungsdaten fuer pg_dump/pg_restore als Umgebung (Passwort nicht in der Prozessliste)."""
    from psycopg.conninfo import conninfo_to_dict
    d = conninfo_to_dict(DATABASE_URL)
    env = dict(os.environ)
    for k, e in (("host", "PGHOST"), ("port", "PGPORT"), ("user", "PGUSER"), ("password", "PGPASSWORD"), ("dbname", "PGDATABASE")):
        if d.get(k):
            env[e] = str(d[k])
    _sandbox.db_guard_env(env)           # 2928: pg_dump/pg_restore/psql verbinden in C - Ziel vorher pruefen
    return env


def backup(label="manuell"):
    """Datenbank-Backup (pg_dump, komprimiert) nach STATE_DIR/backups; die neuesten BACKUP_KEEP bleiben."""
    import subprocess
    os.makedirs(BACKUP_DIR, exist_ok=True)
    label = re.sub(r"[^A-Za-z0-9._-]+", "-", label)[:40] or "backup"
    path = os.path.join(BACKUP_DIR, f"saga-{_local_stamp()}-{label}.dump")
    tmp = path + ".part"
    try:
        subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--no-privileges", "--file", tmp],
                       env=_pg_env(), check=True, timeout=1800, capture_output=True)
    except FileNotFoundError:
        raise RuntimeError("pg_dump fehlt - Backup nicht moeglich (im Saga-Image enthalten)")
    except subprocess.CalledProcessError as e:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise RuntimeError("Backup fehlgeschlagen: " + (e.stderr or b"").decode("utf-8", "replace").strip()[:300])
    os.replace(tmp, path)
    old = sorted(f for f in os.listdir(BACKUP_DIR) if f.startswith("saga-") and f.endswith(".dump"))
    for f in old[:-BACKUP_KEEP] if BACKUP_KEEP > 0 else []:
        try:
            os.remove(os.path.join(BACKUP_DIR, f))
        except OSError:
            pass
    return path


# Zurueckspielen (restore): Vor dem Einspielen entfernt Saga ALLE Tabellen, die diese Version kennt (SCHEMA, Seitenbaum-
# Abgleich, Migrationen, dazu die Tabellen, die Bereiche beim Start selbst anlegen) - in derselben Transaktion wie das
# Einspielen, also alles oder nichts. pg_restore --clean entfernt nur, was im Backup steht: Tabellen, die ein aelteres
# Backup nicht kennt, blieben sonst mit den Daten nach dem Backup stehen (2.6 -> 2.5: Adressbuch contact/contact_addr,
# Kollegin-Auftraege job*, Status user_status, KI-Einheiten ai_units - ein spaeteres Update setzte darauf auf; Bugs-DB
# 2454) oder brachen das Einspielen ab, wenn sie per Fremdschluessel auf eine Tabelle des Backups verweisen ("cannot drop
# ... other objects depend on it", frueher je Version von Hand nachgetragen: note_derived 2.2, chat_invite 2.3, chat_call_leg
# 2.4, chat_reaction 2.5 ...). Was das Backup mitbringt, legt es neu an; den Rest legt der naechste Start leer an (bzw. die
# Migrationen der neueren Version, wenn sie wieder startet). Fremde Tabellen (nicht von Saga) bleiben unberuehrt - ohne
# CASCADE: haengt etwas Fremdes an einer Saga-Tabelle (z. B. eine eigene Sicht), bricht das Zurueckspielen ab und aendert
# nichts. tests/sicherung.py prueft, dass jede Tabelle einer frisch gestarteten Datenbank hier enthalten ist.
_RESTORE_MODULE_TABLES = ("app_token", "user_kv", "app_code", "device_login", "cal_account", "file", "immich_key")
_RESTORE_SET = re.compile(rb"^SET ([a-z_]+) = .*;\r?\n?$")
# Ist das Archiv ein Saga-Backup? Vor dem Einspielen (Bugs-DB 2461): _RESTORE_DROP entfernt alle Saga-Tabellen - ein
# gueltiges Archiv einer anderen Datenbank liesse sonst eine leere Instanz zurueck (auch schema_version weg). Diese
# Tabellen hat jede Saga seit 2.0 (SCHEMA ganz oben); pg_restore --list liest nur das Inhaltsverzeichnis des Archivs.
_RESTORE_CORE = ("schema_version", "users", "setting", "note")
_RESTORE_TOC = re.compile(rb"^[ \t]*\d+;[ \t]+\d+[ \t]+\d+[ \t]+TABLE[ \t]+(\S+)[ \t]+(\S+)", re.M)


def _restore_filter(src, dst, known):
    """SQL-Text von pg_restore -> psql. Laesst SET-Zeilen fuer Parameter weg, die der Server nicht kennt (pg_restore 17
    schreibt "SET transaction_timeout = 0;", Postgres 16 bricht daran ab), setzt nach BEGIN das DROP der abgeleiteten
    Tabellen dieser Version (_RESTORE_DROP) ein und haelt alles ab dem abschliessenden COMMIT zurueck. Zeilen in COPY-Daten bleiben unberuehrt.
    Rueckgabe: zurueckgehaltener Rest (bytes) oder None, wenn kein BEGIN kam (dann nie COMMIT schicken).
    SET-Zeilen fallen nur im Kopf weg (vor dem ersten Objekt) - spaeter koennten sie in Funktionskoerpern oder
    mehrzeiligen Texten stehen. Ein "COMMIT;" mitten im Text (z. B. in einer Prozedur) wird nicht festgehalten: Folgt
    noch eine echte Zeile (kein Kommentar/Leerzeile/psql-Befehl), geht es sofort weiter."""
    in_copy = begun = False
    head = True
    held = None
    for line in iter(src.readline, b""):
        if held is not None:
            s = line.strip()
            if not s or s.startswith(b"--") or s.startswith(b"\\"):
                held += line
                continue
            dst.write(held)                 # war nicht das abschliessende COMMIT
            held = None
        if head:
            s = line.strip()
            head = (not s or s.startswith(b"--") or s.startswith(b"\\") or s == b"BEGIN;" or s.startswith(b"SET ")
                    or s.startswith(b"SELECT pg_catalog.set_config("))
        if in_copy:
            if line in (b"\\.\n", b"\\.\r\n"):
                in_copy = False
        elif line.startswith(b"COPY ") and line.rstrip().endswith(b"FROM stdin;"):
            in_copy = True
        elif head and (m := _RESTORE_SET.match(line)) and m.group(1).decode() not in known:
            continue
        elif line.strip() == b"COMMIT;":
            held = line
            continue
        dst.write(line)
        if not begun and not in_copy and line.strip() == b"BEGIN;":
            begun = True
            dst.write(_RESTORE_DROP)
    return held if begun else None


def _restore_check(path, env):
    """Inhaltsverzeichnis des Archivs (pg_restore --list) pruefen, bevor etwas geaendert wird. Kein lesbares Archiv oder
    keine Saga-Tabellen darin (Backup einer anderen Datenbank) -> RuntimeError, nichts geaendert."""
    import subprocess
    try:
        r = subprocess.run(["pg_restore", "--list", path], env=env, capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        raise RuntimeError("Zurueckspielen fehlgeschlagen (nichts geaendert): pg_restore --list antwortet nicht")
    if r.returncode != 0:
        msg = r.stderr.decode("utf-8", "replace").strip()[:500] or "pg_restore --list fehlgeschlagen"
        raise RuntimeError("Zurueckspielen fehlgeschlagen (nichts geaendert): kein lesbares Backup - " + msg)
    have = {t.decode("utf-8", "replace") for s, t in _RESTORE_TOC.findall(r.stdout) if s == b"public"}
    miss = [t for t in _RESTORE_CORE if t not in have]
    if miss:
        raise RuntimeError(f"Zurueckspielen abgebrochen (nichts geaendert): {os.path.basename(path)} ist kein Saga-Backup "
                           f"(es fehlen die Tabellen {', '.join(miss)}). Nur Backups von Saga (python run.py backup, "
                           "Backups vor Updates in /data/backups) lassen sich zurueckspielen.")


def restore(path):
    """Backup zurueckspielen (Saga vorher stoppen!). Ersetzt alle Tabellen durch den Stand im Backup - alles oder nichts.

    Nicht pg_restore direkt gegen die Datenbank: Das Image bringt pg_restore 17 mit (liest Archive aller Versionen, auch
    die eigenen Backups im Format 1.16, die pg_restore 16 nicht lesen kann), Postgres 16 kennt aber das von pg_restore 17
    gesetzte transaction_timeout nicht. Deshalb: pg_restore erzeugt SQL, _restore_filter laesst unbekannte SET-Zeilen
    weg, psql spielt es in EINER Transaktion ein. COMMIT geht erst raus, wenn pg_restore fehlerfrei fertig ist - ein
    beschaedigtes Backup aendert nichts. Funktioniert so mit Postgres 16 und 17 (und neueren Clients). Vorher prueft
    _restore_check, dass das Archiv ein Saga-Backup ist (Bugs-DB 2461)."""
    import shutil
    import subprocess
    import tempfile
    if not os.path.isfile(path):
        raise RuntimeError(f"Datei nicht gefunden: {path}")
    for tool in ("pg_restore", "psql"):
        if not shutil.which(tool):
            raise RuntimeError(f"{tool} fehlt - Zurueckspielen nicht moeglich (im Saga-Image enthalten)")
    env = _pg_env()
    _restore_check(path, env)               # fremdes oder unlesbares Archiv: abbrechen, bevor etwas geaendert wird
    with psycopg.connect(DATABASE_URL, autocommit=True) as c:
        known = {r[0] for r in c.execute("SELECT name FROM pg_settings")}
    with tempfile.TemporaryFile() as e1, tempfile.TemporaryFile() as e2:
        rp = subprocess.Popen(["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges",
                               "--single-transaction", "--file", "-", path], env=env, stdout=subprocess.PIPE, stderr=e1)
        sp = subprocess.Popen(["psql", "-X", "-q", "-v", "ON_ERROR_STOP=1", "--no-password", "-o", os.devnull],
                              env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=e2)
        held = None
        try:
            held = _restore_filter(rp.stdout, sp.stdin, known)
            rc = rp.wait(timeout=3600)
            if rc == 0 and held is not None:
                sp.stdin.write(held)        # COMMIT (+ Schlusskommentar) nur nach fehlerfreiem pg_restore
        except BrokenPipeError:            # psql hat abgebrochen (ON_ERROR_STOP) - Fehlertext steht in e2
            pass
        finally:
            try:
                sp.stdin.close()            # ohne COMMIT: psql beendet sich, der Server rollt alles zurueck
            except BrokenPipeError:
                pass
            if rp.poll() is None:
                rp.kill()
            rp.wait()
            rp.stdout.close()
            src = sp.wait(timeout=3600)
        err = b""
        for f in (e1, e2):
            f.seek(0)
            err += f.read()
        if rp.returncode != 0 or src != 0 or held is None:
            msg = err.decode("utf-8", "replace").strip()[:500] or "pg_restore lieferte kein vollstaendiges Backup"
            raise RuntimeError("Zurueckspielen fehlgeschlagen (nichts geaendert): " + msg)


def init_search(c):
    """Trigramm-Index fuer die Suche (pg_trgm, im offiziellen Postgres-Image enthalten): LIKE '%teil%' ueber
    note_derived.search per Index - auch fuer Teilwoerter und Sprachen ohne Wortgrenzen (Thai). Fehlt die Erweiterung
    oder das Recht, sie anzulegen, sucht Saga mit demselben Ergebnis ohne Index (Durchlauf ueber die Suchtexte)."""
    c.execute("SAVEPOINT saga_trgm")
    try:
        c.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        c.execute("CREATE INDEX IF NOT EXISTS note_derived_trgm ON note_derived USING gin (search gin_trgm_ops)")
        c.execute("CREATE INDEX IF NOT EXISTS note_derived_tags ON note_derived USING gin (tags gin_trgm_ops)")
        c.execute("RELEASE SAVEPOINT saga_trgm")
    except psycopg.Error as ex:
        c.execute("ROLLBACK TO SAVEPOINT saga_trgm")
        print(f"saga: Suche ohne Trigramm-Index (pg_trgm nicht verfuegbar: {str(ex).strip()[:200]})", flush=True)


# Seitenbaum-Abgleich (2.2, saga/treesync.py: GET /api/notes?since=...): je Seite die Transaktion (xid8 als BIGINT) der
# letzten Aenderung an etwas, das der Seitenbaum zeigt - Seite selbst (Titel, Symbol, Eltern, Reihenfolge, Tags, Favorit,
# Vorlage, Archiv, Sperre, Papierkorb, geaendert), ihre Freigaben (Symbol "geteilt") und Kommentare/Gelesen-Stand (Punkt
# "neue Kommentare"). Geloeschte Seiten bleiben als gone=1 stehen (Grabstein, nach TOMB_DAYS weg). Eigene Tabellen und
# Trigger: kein neuer Schema-Stand; aeltere Versionen ignorieren sie (die Trigger arbeiten dort weiter). Die Kennung
# "epoch" wird bei jedem Start neu gewuerfelt: nach Zurueckspielen eines Backups oder Wechsel des Datenbank-Servers
# passen alte Stände der Clients nicht mehr -> sie laden einmal den ganzen Baum.
TREE_SEQ_SQL = """
CREATE TABLE IF NOT EXISTS note_tseq (
    uid TEXT NOT NULL, id BIGINT NOT NULL, xid BIGINT NOT NULL, gone INTEGER NOT NULL DEFAULT 0,
    at DOUBLE PRECISION NOT NULL, PRIMARY KEY (uid, id));
CREATE INDEX IF NOT EXISTS note_tseq_xid ON note_tseq (uid, xid);
CREATE TABLE IF NOT EXISTS note_tseq_meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
-- Reihenfolge des Baums (sort NULLS FIRST, created, id) als Index: Vorgaenger einer geaenderten Seite ohne die ganze Liste
CREATE INDEX IF NOT EXISTS note_tree_order ON note (uid, (sort IS NOT NULL), (COALESCE(sort, 0)), created, id)
    WHERE deleted_at IS NULL;
CREATE OR REPLACE FUNCTION saga_tseq_bump(u TEXT, n BIGINT, g INTEGER) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF u IS NULL OR n IS NULL THEN RETURN; END IF;
    -- g NULL: Freigabe/Kommentar - Grabstein-Kennung nicht aendern
    INSERT INTO note_tseq (uid, id, xid, gone, at)
        VALUES (u, n, pg_current_xact_id()::text::bigint, COALESCE(g, 0), extract(epoch FROM clock_timestamp()))
        ON CONFLICT (uid, id) DO UPDATE SET xid = EXCLUDED.xid, at = EXCLUDED.at,
                                            gone = CASE WHEN g IS NULL THEN note_tseq.gone ELSE EXCLUDED.gone END;
END $$;
CREATE OR REPLACE FUNCTION saga_note_tseq() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    -- Datenbank weg (oder Art geaendert): ihre Eintraege sind fuer "?rows=0/only" jetzt etwas anderes -> mit melden
    IF (TG_OP = 'DELETE' AND OLD.kind = 'database')
       OR (TG_OP = 'UPDATE' AND (NEW.kind IS DISTINCT FROM OLD.kind
                                 OR (OLD.kind = 'database' AND (NEW.uid IS DISTINCT FROM OLD.uid OR NEW.id IS DISTINCT FROM OLD.id)))) THEN
        PERFORM saga_tseq_bump(n.uid, n.id, NULL) FROM note n WHERE n.uid = OLD.uid AND n.parent_id = OLD.id;
    END IF;
    IF TG_OP = 'DELETE' THEN
        PERFORM saga_tseq_bump(OLD.uid, OLD.id, 1);
        RETURN NULL;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF (NEW.id, NEW.uid, NEW.title, NEW.icon, NEW.parent_id, NEW.updated, NEW.tags, NEW.pinned, NEW.is_template, NEW.kind,
            NEW.archived, NEW.locked, NEW.deleted_at, NEW.sort, NEW.created)
           IS NOT DISTINCT FROM
           (OLD.id, OLD.uid, OLD.title, OLD.icon, OLD.parent_id, OLD.updated, OLD.tags, OLD.pinned, OLD.is_template, OLD.kind,
            OLD.archived, OLD.locked, OLD.deleted_at, OLD.sort, OLD.created) THEN
            RETURN NULL;
        END IF;
        IF NEW.uid IS DISTINCT FROM OLD.uid OR NEW.id IS DISTINCT FROM OLD.id THEN
            PERFORM saga_tseq_bump(OLD.uid, OLD.id, 1);
        END IF;
    END IF;
    PERFORM saga_tseq_bump(NEW.uid, NEW.id, CASE WHEN NEW.deleted_at IS NULL THEN 0 ELSE 1 END);
    RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION saga_share_tseq() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN PERFORM saga_tseq_bump(OLD.owner_uid, OLD.note_id, NULL); END IF;
    IF TG_OP <> 'DELETE' THEN PERFORM saga_tseq_bump(NEW.owner_uid, NEW.note_id, NULL); END IF;
    RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION saga_seen_tseq() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r RECORD;
BEGIN
    FOR r IN SELECT owner_uid, note_id FROM note_comment
              WHERE id IN (CASE WHEN TG_OP = 'DELETE' THEN OLD.thread_id ELSE NEW.thread_id END,
                           CASE WHEN TG_OP = 'INSERT' THEN NEW.thread_id ELSE OLD.thread_id END) LOOP
        PERFORM saga_tseq_bump(r.owner_uid, r.note_id, NULL);
    END LOOP;
    RETURN NULL;
END $$;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'note_tseq_t' AND tgrelid = 'note'::regclass) THEN
        CREATE TRIGGER note_tseq_t AFTER INSERT OR UPDATE OR DELETE ON note FOR EACH ROW EXECUTE FUNCTION saga_note_tseq();
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'note_share_tseq_t' AND tgrelid = 'note_share'::regclass) THEN
        CREATE TRIGGER note_share_tseq_t AFTER INSERT OR UPDATE OR DELETE ON note_share FOR EACH ROW EXECUTE FUNCTION saga_share_tseq();
    END IF;
    -- Kommentare: dieselbe Funktion wie Freigaben (owner_uid, note_id)
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'note_comment_tseq_t' AND tgrelid = 'note_comment'::regclass) THEN
        CREATE TRIGGER note_comment_tseq_t AFTER INSERT OR UPDATE OR DELETE ON note_comment FOR EACH ROW EXECUTE FUNCTION saga_share_tseq();
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'note_seen_tseq_t' AND tgrelid = 'note_comment_seen'::regclass) THEN
        CREATE TRIGGER note_seen_tseq_t AFTER INSERT OR UPDATE OR DELETE ON note_comment_seen FOR EACH ROW EXECUTE FUNCTION saga_seen_tseq();
    END IF;
END $$;
"""



_RESTORE_CREATE = re.compile(r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+(\w+)\s*\(", re.I)   # auch klein geschrieben (2461)


def _restore_tables():
    """Alle Tabellen, die diese Version anlegt (Namen aus SCHEMA, TREE_SEQ_SQL, MIGRATIONS und _RESTORE_MODULE_TABLES)."""
    names = []
    for sql in (SCHEMA, TREE_SEQ_SQL, *MIGRATIONS.values()):
        names += [n.lower() for n in _RESTORE_CREATE.findall(sql)]    # ohne Anfuehrungszeichen: Postgres schreibt klein
    return tuple(dict.fromkeys([*names, *_RESTORE_MODULE_TABLES]))


def _restore_drop_sql(tables):
    out, line = [], b"DROP TABLE IF EXISTS"
    for i, t in enumerate(tables):
        part = (b" " if i == 0 else b", ") + b"public." + t.encode()
        if len(line) + len(part) > 110:
            out.append(line + b",\n")
            line, part = b"   ", b" public." + t.encode()
        line += part
    return b"".join(out) + line + b";\n"


_RESTORE_DROP = _restore_drop_sql(_restore_tables())

def init_tree_seq(c):
    """Abgleich-Stand fuer den Seitenbaum (siehe TREE_SEQ_SQL) anlegen und die Kennung neu wuerfeln. Ohne pg_current_xact_id
    (Postgres < 13) oder ohne Rechte: kein Abgleich - GET /api/notes?since=... liefert dann immer den ganzen Baum."""
    import secrets
    c.execute("SAVEPOINT saga_tseq")
    try:
        # Erst pruefen: plpgsql prueft Funktionsnamen erst beim Aufruf - ohne pg_current_xact_id (Postgres < 13) liessen
        # sich die Trigger anlegen und jede Aenderung an einer Seite scheiterte danach
        c.execute("SELECT pg_snapshot_xmin(pg_current_snapshot())")
        c.execute(TREE_SEQ_SQL)
        c.execute("INSERT INTO note_tseq_meta (k, v) VALUES ('epoch', %s) ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v",
                  (secrets.token_hex(6),))
        # Stand aus einem anderen Datenbank-Server (Backup nach einem Umzug zurueckgespielt): Transaktionsnummern, die es
        # hier noch gar nicht gab, kaemen sonst bei jedem Abgleich mit bzw. die Grenze erzwaenge immer den ganzen Baum.
        # Mit der neuen Kennung braucht sie niemand mehr.
        c.execute("DELETE FROM note_tseq WHERE xid >= pg_snapshot_xmax(pg_current_snapshot())::text::bigint")
        c.execute("DELETE FROM note_tseq_meta WHERE k = 'horizon' AND v::bigint >= pg_snapshot_xmax(pg_current_snapshot())::text::bigint")
        c.execute("RELEASE SAVEPOINT saga_tseq")
    except psycopg.Error as ex:
        c.execute("ROLLBACK TO SAVEPOINT saga_tseq")
        print(f"saga: Seitenbaum-Abgleich (since) nicht verfuegbar: {str(ex).strip()[:200]}", flush=True)


def migration_hinweis(d):
    """Hinweise (RAISE NOTICE) einer Migration ins Log - nur die eigenen ("Migration ..."), nicht die von IF NOT EXISTS."""
    m = str(getattr(d, "message_primary", "") or "")
    if m.startswith("Migration "):
        print(f"saga: {m[:300]}", flush=True)


def init_schema():
    """Schema anlegen bzw. auf den Stand dieser Version bringen. Mehrere Prozesse gleichzeitig: Advisory-Lock."""
    with psycopg.connect(DATABASE_URL, autocommit=False) as c:
        c.add_notice_handler(migration_hinweis)
        c.execute("SELECT pg_advisory_xact_lock(424242)")
        cur = schema_version(c)
        if cur is not None and cur > SCHEMA_VERSION:
            raise SchemaTooNew(f"Die Datenbank hat Schema-Stand {cur}, diese Saga-Version kennt nur {SCHEMA_VERSION}. "
                               "Bitte die neuere Saga-Version verwenden oder das Backup von vor dem Update zurueckspielen "
                               "(siehe Anleitung, Abschnitt 11 \u201eSicherung, Wiederherstellung, Updates\u201c).")
        if cur is not None and cur < SCHEMA_VERSION and os.environ.get("SAGA_SKIP_BACKUP") != "1":
            # VOR allen Aenderungen sichern (pg_dump nutzt eine eigene Verbindung; hier sind noch keine Sperren gesetzt)
            p = backup(f"vor-schema-{SCHEMA_VERSION}")
            print(f"saga: Backup vor dem Update: {p}", flush=True)
        c.execute(SCHEMA)
        init_search(c)
        init_tree_seq(c)
        if cur is None:
            c.execute("INSERT INTO schema_version (v) VALUES (1)")
            cur = 1
        for v in range(cur + 1, SCHEMA_VERSION + 1):
            if v not in MIGRATIONS:          # Nummer einer parallel entwickelten Etappe (beim Zusammenfuehren belegt)
                continue
            print(f"saga: Datenbank-Migration {v} ...", flush=True)
            c.execute(MIGRATIONS[v])
            c.execute("INSERT INTO schema_version (v) VALUES (%s)", (v,))
        c.commit()
