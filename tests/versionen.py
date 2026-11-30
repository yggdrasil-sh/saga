"""Versionierung: /api/version, Datenbank-Migrationen (genau einmal, vorher Backup), Schutz vor zu neuer Datenbank."""
import http.client, json, os, sys, time, urllib.parse
import psycopg
import db
import version
from version import VERSION, newer, parse
B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
res = []
def ok(n, c): res.append(bool(c)); print(("OK  " if c else "FAIL"), n)


def get(p):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=20)
    c.request("GET", p, headers={"Host": HOST})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"null")


def backups():
    try:
        return sorted(f for f in os.listdir(db.BACKUP_DIR) if f.endswith(".dump"))
    except OSError:
        return []


before = backups()
try:
    s, d = get("/api/version")
    ok(f"/api/version ohne Anmeldung ({s})", s == 200 and d["name"] == "Saga" and d["version"] == VERSION)
    ok("API-Stand und min_app", d["api"] >= 1 and parse(d["min_app"]) >= (1, 0, 0) and d["schema"] == db.SCHEMA_VERSION)
    ok(f"VERSION ist SemVer ({version.VERSION_LABEL})", parse(VERSION) >= (1, 0, 0) and VERSION.split("-", 1)[0].count(".") == 2)
    ok("Vergleich: 1.10.0 neuer als 1.9.3, v1.0.0 nicht neuer als 1.0.0", newer("1.10.0", "1.9.3") and not newer("v1.0.0", "1.0.0"))
    # Release Candidates (testing): 2.1.0 < 2.2.0-rc.7 < 2.2.0
    ok("RC: 2.2.0-rc.7 neuer als 2.1.0 (kein Update-Hinweis auf 2.1.0)",
       newer("2.2.0-rc.7", "2.1.0") and not newer("2.1.0", "2.2.0-rc.7") and not newer("v2.1.0", "2.2.0-rc.7+1cc210f"))
    ok("RC: 2.2.0 neuer als 2.2.0-rc.7 (Hinweis, sobald veroeffentlicht)",
       newer("2.2.0", "2.2.0-rc.7") and newer("v2.2.0", "2.2.0-rc.7+1cc210f") and newer("2.2.0", "2.2.0-rc+1cc210f"))
    ok("RC: Zaehler numerisch, Build-Kennung egal", newer("2.2.0-rc.10", "2.2.0-rc.9") and newer("2.2.0-rc.1", "2.2.0-rc")
       and not newer("2.2.0-rc.7+aaa", "2.2.0-rc.7+bbb") and not newer("2.2.0-rc.7", "2.2.0-rc.7"))
    ok("Alte Testversion 2.2.0-testing.<sha> aelter als 2.2.0, neuer als 2.1.0",
       newer("2.2.0", "2.2.0-testing.ab12cd3") and newer("2.2.0-testing.ab12cd3", "2.1.0"))
    ok("parse ignoriert Vorab-/Build-Teil", parse("2.2.0-rc.7+1cc210f") == (2, 2, 0) and parse("v2.2.0+abc") == (2, 2, 0)
       and parse("2.2.0-rc.7") >= parse(d["min_app"]))
    ok("Kanal", version.channel("2.2.0") == "stable" and version.channel("2.2.0-rc.7") == "rc"
       and version.channel("2.2.0-rc") == "rc" and version.channel("2.2.0-testing.ab12cd3") == "testing")
    ok("/api/version: build und channel", d.get("build") == version.BUILD and d.get("channel") == version.channel()
       and "+" not in d["version"] and version.VERSION_LABEL.startswith(d["version"]))
    # 2882: min_app_strict = MFA_STRICT_MIN_APP (ohne Wert null); mit Wert genau dieser (im Prozess gesetzt)
    import app as _app
    ok("/api/version: min_app_strict da, ohne Wert null", "min_app_strict" in d and d["min_app_strict"] == version.MFA_STRICT_MIN_APP)
    _old = _app.MFA_STRICT_MIN_APP
    try:
        _app.MFA_STRICT_MIN_APP = "2.6.0"
        ok("api_version: min_app_strict mit Wert", json.loads(_app.api_version().body)["min_app_strict"] == "2.6.0")
        _app.MFA_STRICT_MIN_APP = None
        ok("api_version: min_app_strict None -> null", json.loads(_app.api_version().body)["min_app_strict"] is None)
    finally:
        _app.MFA_STRICT_MIN_APP = _old
    ok("Datenbank auf aktuellem Stand", db.schema_version() == db.SCHEMA_VERSION)
    p = db.backup("test")
    ok("Backup anlegen (pg_dump)", os.path.getsize(p) > 1000 and os.path.basename(p) in backups())
    os.remove(p)
    # Update simulieren: Stand zuruecksetzen -> init_schema migriert erneut (idempotent) und sichert vorher
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute("DELETE FROM schema_version WHERE v > 1")
    n0 = len(backups())
    db.init_schema()
    new = [f for f in backups() if f not in before]
    ok("Migration: wieder aktueller Stand", db.schema_version() == db.SCHEMA_VERSION)
    ok("Migration: vorher automatisch Backup", len(backups()) == n0 + 1 and any("vor-schema" in f for f in new))
    db.init_schema()
    ok("Zweiter Start: keine erneute Migration, kein Backup", len(backups()) == n0 + 1)
    # 2.1: Migration 6 = Rueckweg-Sperre (2.0.x startet nicht auf einer 2.1-Datenbank). Update von einer 2.1-Testversion
    # (Stand 5, die neuen Tabellen gibt es schon) -> Backup "vor-schema-6", dann Stand 6; Migration 6 aendert nichts.
    ok("Schema 2.1: Migration 6 vorhanden", db.SCHEMA_VERSION >= 6 and 6 in db.MIGRATIONS)
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute("DELETE FROM schema_version WHERE v > 5")
        tabs = c.execute("SELECT count(*) FROM information_schema.tables WHERE table_name IN "
                         "('mfa_totp','mfa_passkey','mfa_recovery','avatar','chat_call')").fetchone()[0]
    n1 = len(backups())
    time.sleep(1.1)                                # Backup-Name hat Sekunden - nicht den von eben ueberschreiben
    db.init_schema()
    new6 = [f for f in backups() if f not in before and f"vor-schema-{db.SCHEMA_VERSION}" in f]
    ok(f"Update 2.1-testing (Stand 5) -> {db.SCHEMA_VERSION} mit Backup vorher ({len(new6)})", db.schema_version() == db.SCHEMA_VERSION
       and len(backups()) == n1 + 1 and new6 and tabs == 5)
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute(db.MIGRATIONS[6])
    ok("Migration 6 beliebig oft ausfuehrbar", True)
    # 2.3: Migration 7 (Foederation Protokoll 2: Spalten in fed_peer/fed_outbox) - idempotent, Spalten da
    ok("Schema 2.3: Migration 7 vorhanden", db.SCHEMA_VERSION >= 7 and 7 in db.MIGRATIONS)
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute(db.MIGRATIONS[7]); c.execute(db.MIGRATIONS[7])
        cols = {r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name IN ('fed_peer','fed_outbox')")}
    ok("Migration 7 beliebig oft ausfuehrbar, Spalten da", {"protocol", "caps", "opts", "dir_seq", "chain", "ev_id"} <= cols)
    # 2.3: Migration 8 (foederierte Chats/Anrufe: Spalten in chat, chat_member, chat_msg, chat_call) - idempotent
    ok("Schema 2.3: Migration 8 vorhanden", db.SCHEMA_VERSION >= 8 and 8 in db.MIGRATIONS)
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute(db.MIGRATIONS[8]); c.execute(db.MIGRATIONS[8])
        cols = {r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name IN "
                                        "('chat','chat_member','chat_msg','chat_call')")}
    ok("Migration 8 beliebig oft ausfuehrbar, Spalten da", {"ref", "home_peer", "fseq", "fstate", "state", "sender_handle", "ai", "peer_id"} <= cols)
    # 2.3: Migration 9 (Teilen ueber Servergrenzen: Uploads fremder Personen in file) - idempotent
    ok("Schema 2.3: Migration 9 vorhanden", db.SCHEMA_VERSION >= 9 and 9 in db.MIGRATIONS)
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute(db.MIGRATIONS[9]); c.execute(db.MIGRATIONS[9])
        cols = {r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name='file'")}
    ok("Migration 9 beliebig oft ausfuehrbar, Spalten da", {"fed_by", "fed_note"} <= cols)
    # 2.6 (K-A1, Bugs-DB 2266): Migration 36 (Akteur-Spalten, saga/actor.py) - idempotent, Spalten da.
    # Ausfuehrlich (ab Stand 35, Schreiben unter einem Akteur): tests/kollegin_akteur.py
    ok("Schema 2.6: Migration 36 vorhanden", db.SCHEMA_VERSION >= 36 and 36 in db.MIGRATIONS)
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute(db.MIGRATIONS[36]); c.execute(db.MIGRATIONS[36])
        cols = {(r[0], r[1]) for r in c.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema="
                                                "current_schema() AND table_name IN ('note','note_version','notification')")}
    ok("Migration 36 beliebig oft ausfuehrbar, Spalten da", {("note", "updated_actor"), ("note_version", "actor_kind"),
       ("note_version", "actor"), ("note_version", "on_behalf_of"), ("notification", "actor_kind"), ("notification", "actor"),
       ("notification", "on_behalf_of")} <= cols)
    # 2.6 (Bugs-DB 2029): Migration 37 (chat_call.hold, eigener Status) - idempotent, Spalte da; user_status aus SCHEMA
    ok("Schema 2.6: Migration 37 vorhanden", db.SCHEMA_VERSION >= 37 and 37 in db.MIGRATIONS)
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute(db.MIGRATIONS[37]); c.execute(db.MIGRATIONS[37])
        cols = {(r[0], r[1]) for r in c.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema="
                                                "current_schema() AND table_name IN ('chat_call','user_status')")}
    ok("Migration 37 beliebig oft ausfuehrbar, chat_call.hold und user_status da", {("chat_call", "hold"), ("user_status", "ver"),
       ("user_status", "prefs"), ("user_status", "exc")} <= cols)
    # 2.6 (Bugs-DB 2263-4): Migration 40 (chat_call.lim, Grenze beim Start festgehalten) - idempotent, Spalte SMALLINT
    ok("Schema 2.6: Migration 40 vorhanden", db.SCHEMA_VERSION >= 40 and 40 in db.MIGRATIONS)
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute(db.MIGRATIONS[40]); c.execute(db.MIGRATIONS[40])
        typ = c.execute("SELECT data_type FROM information_schema.columns WHERE table_schema=current_schema() "
                        "AND table_name='chat_call' AND column_name='lim'").fetchone()
    ok(f"Migration 40 beliebig oft ausfuehrbar, chat_call.lim da ({typ})", typ is not None and typ[0] == "smallint")
    real = db.SCHEMA_VERSION
    db.SCHEMA_VERSION = 5                          # so sieht 2.0.x / eine aeltere 2.1-Testversion die Datenbank
    try:
        db.init_schema()
        ok("Rueckweg: Stand-5-Version startet nicht", False)
    except db.SchemaTooNew as ex:
        ok(f"Rueckweg: Stand-5-Version verweigert den Start ({str(ex)[:60]}…)", f"Schema-Stand {real}" in str(ex) and "kennt nur 5" in str(ex))
    finally:
        db.SCHEMA_VERSION = real
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute("INSERT INTO schema_version (v) VALUES (%s)", (db.SCHEMA_VERSION + 1,))
    try:
        db.init_schema()
        ok("Zu neue Datenbank -> Start verweigert", False)
    except db.SchemaTooNew as ex:
        ok("Zu neue Datenbank -> Start verweigert, mit Hinweis", "Backup" in str(ex))
finally:
    with psycopg.connect(db.DATABASE_URL) as c:
        c.execute("DELETE FROM schema_version WHERE v > %s", (db.SCHEMA_VERSION,))
    for f in backups():
        if f not in before:
            os.remove(os.path.join(db.BACKUP_DIR, f))
print(f"\nVERSIONEN {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
sys.exit(0 if res and all(res) else 1)
