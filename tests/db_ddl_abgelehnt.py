"""Bugs-DB 2477: Schema-Befehle ueber db.Conn.execute werden abgelehnt statt still uebersprungen.

Braucht nur die Datenbank (DATABASE_URL), keinen Server:
- Conn.execute/executemany: CREATE, ALTER, PRAGMA, DROP INDEX (auch klein/mit fuehrenden Leerzeichen) -> ValueError
  mit Hinweis auf MIGRATIONS (die Meldung nennt SCHEMA nicht mehr, Bugs-DB 2976); die Transaktion bleibt nutzbar.
- DML wird weiter uebersetzt (INSERT OR IGNORE, ? -> %s), c.pg.execute fuehrt DDL wirklich aus.
- Die ehemaligen Alt-Helfer (_tok_db, _cal_db, ...) sind harmlose No-ops, die Tabellen kommen aus SCHEMA."""
import sys

import db

res = []


def ok(n, c, detail=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, flush=True)
    if not c and detail is not None:
        print("     ", str(detail)[:1500], flush=True)


def wirft(fn):
    try:
        fn()
    except ValueError as ex:
        return str(ex)
    return None


def main():
    db.init_schema()
    for sql in ("CREATE TABLE t2477_x (a INT)", "  create index t2477_i ON note (uid)", "ALTER TABLE note ADD COLUMN t2477 TEXT",
                "PRAGMA table_info(note)", "DROP INDEX IF EXISTS t2477_i"):
        ok(f"translate meldet skip: {sql[:30]}", db.translate(sql)[1] is True)
    with db.connect() as c:
        for sql in ("CREATE TABLE t2477_x (a INT)", "  create index t2477_i ON note (uid)", "PRAGMA table_info(note)",
                    "ALTER TABLE note ADD COLUMN t2477 TEXT", "DROP INDEX IF EXISTS t2477_i"):
            m = wirft(lambda: c.execute(sql))
            ok(f"Conn.execute lehnt ab: {sql[:30]}", m and "MIGRATIONS" in m, m)
        m = wirft(lambda: c.execute("CREATE TABLE t2477_x (a INT)"))
        ok("Conn.execute lehnt DDL ab", m is not None, m)
        m = wirft(lambda: c.executemany("ALTER TABLE note ADD COLUMN t2477 TEXT", [()]))
        ok("Conn.executemany lehnt DDL ab", m is not None, m)
        ok("Transaktion danach nutzbar", c.execute("SELECT 1").fetchone()[0] == 1)
        ok("Tabelle wurde nicht angelegt",
           c.execute("SELECT to_regclass('t2477_x') IS NULL").fetchone()[0] is True)
        sql, skip, ret = db.translate("INSERT OR IGNORE INTO setting (k, v) VALUES (?, ?)")
        ok("DML wird weiter uebersetzt", "ON CONFLICT DO NOTHING" in sql and "%s" in sql and ret is False and skip is False, sql)
        # absichtlicher Weg: c.pg.execute
        try:
            c.pg.execute("CREATE TABLE t2477_y (a INT)")
            ok("c.pg.execute fuehrt DDL aus", c.execute("SELECT to_regclass('t2477_y') IS NOT NULL").fetchone()[0] is True)
        finally:
            c.pg.rollback()
    # Alt-Helfer: No-ops, Tabellen kommen aus SCHEMA
    from saga import app_login, calendars, core, immich
    with db.connect() as c:
        for fn in (core._tok_db, calendars._cal_db, immich._immich_db, app_login._appcode_db, app_login._devlogin_db):
            ok(f"{fn.__name__} ohne Fehler", wirft(lambda: fn(c)) is None)
        for t in ("app_token", "user_kv", "cal_account", "immich_key", "app_code", "device_login", "file"):
            ok(f"Tabelle {t} aus SCHEMA", c.execute("SELECT to_regclass(?) IS NOT NULL", (t,)).fetchone()[0] is True)
        ok("immich_key.base_url aus SCHEMA", c.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_name='immich_key' AND column_name='base_url'").fetchone())


if __name__ == "__main__":
    main()
    print(f"\nDDL-ABLEHNUNG {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
