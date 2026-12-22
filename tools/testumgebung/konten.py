"""Testumgebung: Schema, Testkonten und Test-Einstellungen in der DB des Laufs; schreibt export-Zeilen nach <datei>.
hk-test-a/b ohne Passwort (wie tools/stack-remote.sh), um-anna/um-ben/um-cora/um-dora mit Passwort UMG_PW.
UMG_ALLOWED = "Freigegebene interne Hosts" (Attrappen). UMG_MESH_MAX=3 senkt die
Mesh-Grenze (z. B. browser_meeting_gruppe ueber den Knoten: vier Personen > 3 -> Knoten statt Mesh-Rueckfall).
UMG_HORN=1: alle Anrufe ueber den eingebauten Knoten (Art knoten); UMG_HORN=0: calls.horn_all aus (Mesh, browser_raum.js).
UMG_FIRST_STEPS (Standard nein): Trigger, der jedem neuen Konto "Erste Schritte" mit Nein beantwortet; "frage" = ohne, dazu
das frische Konto w0-fs (SAGA_FS_USER, browser_leere_zustaende.js; Bugs-DB 2478). UMG_MFA_STRICT=1: strenge 2FA-Sperre
(Server-Schalter mfa_strict, Bugs-DB 2777) an. UMG_EDITOR=editorjs|tiptap|choice: Admin editor.engine (3296).
UMG_LIVE=1: notes.live an (3309; innen.sh setzt es fuer browser_tiptap_live.js).
Aufruf: PYTHONPATH=. DBN=<name der Test-DB> python tools/testumgebung/konten.py <datei>
DBN (setzt umgebung.sh) muss die verbundene Datenbank sein, sonst Abbruch, bevor etwas geschrieben wird (Bugs-DB 2480)."""
import base64, json, os, shlex, sys
from itsdangerous import TimestampSigner
import auth, db
from saga import core

db.wait_ready()
with db.connect() as c:                    # 2480: Schema, Konten, Trigger und Einstellungen nur in der DB des Laufs, nie in einer echten
    DB_IST = c.execute("SELECT current_database()").fetchone()[0]
if DB_IST != os.environ.get("DBN"):
    sys.exit(f"konten.py: verbunden mit {DB_IST!r}, DBN={os.environ.get('DBN')!r} - nichts geaendert")
db.init_schema()
pw = os.environ["UMG_PW"]
# 3296: Anzeigenamen wie im Teststapel der Editor-Reihen (docs/EDITOR-PM.md: CK = "Anna", CK2 = "Bert Test"; browser_tiptap_kern.js
# tippt "@Bert" und erwartet <span ...>Bert Test</span>, browser_tiptap_live.js den Cursor-Namen "Anna";
# browser_erwaehnungen.js nimmt NAME2)
for u, n in (("hk-test-a", "Anna"), ("hk-test-b", "Bert Test")):
    auth.get_user(u) or auth.create_user(u, None, n)
NAMES = (("um-anna", "Anna Ahorn"), ("um-ben", "Ben Birke"), ("um-cora", "Cora Celle"), ("um-dora", "Dora Distel"))
for u, n in NAMES:
    auth.get_user(u) or auth.create_user(u, pw, n)
# 2.6 (Bugs-DB 2031): Testkonten haben die Frage "Moechtest du eine kurze Einfuehrung?" schon beantwortet - sonst liegt der
# Dialog in Browser-Reihen ueber der Oberflaeche (eigene Reihe dafuer: tests/browser_leere_zustaende.js mit frischem Konto)
with db.connect() as c, c:
    for u in ("hk-test-a", "hk-test-b") + tuple(u for u, _ in NAMES):
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, 'first_steps', ?) ON CONFLICT (uid, k) DO NOTHING", (u, json.dumps({"state": "no"})))
FS = os.environ.get("UMG_FIRST_STEPS", "nein") == "frage"
if FS:                                     # 2478: frisches Konto ohne Antwort und ohne Seiten (DB des Laufs ist neu)
    auth.get_user("w0-fs") or auth.create_user("w0-fs", pw, "Frida Frisch")
else:
    # Bugs-DB 2347: auch Konten, die eine Reihe erst spaeter selbst anlegt (z. B. Browser-Reihen mit eigenen Konten ohne
    # tests/testkonten.py), haben "Nein" schon beantwortet - derselbe Eintrag wie POST /api/first-steps {"answer": "no"}.
    # Nur in der DB dieses Laufs (wird danach geloescht); aus mit UMG_FIRST_STEPS=frage.
    with db.connect() as c, c:                 # c.pg: db.Conn.execute lehnt CREATE/ALTER ab (2477)
        c.pg.execute("""CREATE OR REPLACE FUNCTION umg_first_steps_no() RETURNS trigger LANGUAGE plpgsql AS $f$
            BEGIN
                INSERT INTO user_kv (uid, k, v) VALUES (NEW.username, 'first_steps', '{"state": "no"}') ON CONFLICT (uid, k) DO NOTHING;
                RETURN NEW;
            END $f$""")
        c.pg.execute("DROP TRIGGER IF EXISTS umg_first_steps ON users")
        c.pg.execute("CREATE TRIGGER umg_first_steps AFTER INSERT ON users FOR EACH ROW EXECUTE FUNCTION umg_first_steps_no()")
        print("Erste Schritte: Trigger umg_first_steps",
              "da" if c.execute("SELECT 1 FROM pg_trigger WHERE tgname='umg_first_steps'").fetchone() else "FEHLT")
auth.save_setting("allowed_hosts", os.environ.get("UMG_ALLOWED", "127.0.0.1:5232, 127.0.0.1:18283, 127.0.0.1:18284"))
if os.environ.get("UMG_HORN") == "1":          # Knoten-Laeufe: alle Anrufe ueber den eingebauten Knoten (calls.horn + horn_all)
    c = dict(auth.settings(fresh=True).get("calls") or {})
    c.update(enabled=True, horn=True, horn_all=True)
    auth.save_setting("calls", c)
elif os.environ.get("UMG_HORN") == "0":        # 2722: Mesh-Reihen (browser_raum.js) - "Alle Anrufe ueber Knoten" aus;
    c = dict(auth.settings(fresh=True).get("calls") or {})   # horn_all ab Werk an, ohne Merker horn_all_y gilt es als an
    c.update(horn_all=False, horn_all_y=True)
    auth.save_setting("calls", c)
if os.environ.get("UMG_EDITOR") in ("editorjs", "tiptap", "choice"):   # 3296: Admin editor.engine (Standard ohne: tiptap)
    e = dict(auth.settings(fresh=True).get("editor") or {})
    e["engine"] = os.environ["UMG_EDITOR"]
    auth.save_setting("editor", e)
if os.environ.get("UMG_LIVE") == "1":          # 3309: notes.live an (gleichzeitig bearbeiten, browser_tiptap_live.js; innen.sh setzt es dafuer)
    n = dict(auth.settings(fresh=True).get("notes") or {})
    n["live"] = True
    auth.save_setting("notes", n)
if os.environ.get("UMG_MFA_STRICT") == "1":    # 2777: strenge 2FA-Sperre (Server-Schalter mfa_strict) fuer diesen Lauf an
    auth.save_setting("mfa_strict", True)
if os.environ.get("UMG_MESH_MAX"):          # niedrigere Mesh-Grenze (calls.endpoints_video/audio): Gruppen ueber der Grenze laufen ueber
    c = dict(auth.settings(fresh=True).get("calls") or {})   # den Knoten, auch wenn Geraete-caps noch fehlen (_old_members)
    n = int(os.environ["UMG_MESH_MAX"])
    c.update(endpoints_video=n, endpoints_audio=n)
    auth.save_setting("calls", c)


def ck(u):
    i = auth.user_info(u, fresh=True)
    d = {"uid": u, "name": i["name"], "pwc": i["epoch"] or 0}
    return TimestampSigner(auth.SECRET).sign(base64.b64encode(json.dumps(d).encode())).decode()


out = {"CK": ck("hk-test-a"), "CK2": ck("hk-test-b"), "HANDLE1": core.local_ref("hk-test-a"), "HANDLE2": core.local_ref("hk-test-b"),
       "SAGA_USER": "um-anna", "SAGA_USER2": "um-ben", "SAGA_USER3": "um-cora", "SAGA_USER4": "um-dora",
       "SAGA_NAME2": NAMES[1][1], "SAGA_NAME3": NAMES[2][1], "SAGA_USERS": ",".join(u for u, _ in NAMES)}
# 3298: Reihen ohne aufrufende Reihe, die eigene Konten/Handles aus der Umgebung lesen: U2/U3 = Handles von hk-test-b und
# um-cora, CK3 = Sitzung von um-cora (zeile_titelbild_live, live_sperre_vormerk); SAGA_PEER/PEER2 = Anzeigenamen zum Einladen
# (teilen_dialog); SAGA_OTHER/_NAME/_LOGIN = die andere Person (personen)
out.update(NAME2="Bert Test", U2=out["HANDLE2"], U3=core.local_ref("um-cora"), CK3=ck("um-cora"),
           SAGA_PEER=NAMES[1][1], SAGA_PEER2=NAMES[2][1],
           SAGA_OTHER=core.local_ref("um-ben"), SAGA_OTHER_NAME=NAMES[1][1], SAGA_OTHER_LOGIN="um-ben")
if FS:
    out["SAGA_FS_USER"] = "w0-fs"
for k in ("SAGA_PASS", "SAGA_PASS2", "SAGA_PASS3", "SAGA_PASS4"):
    out[k] = pw
with open(sys.argv[1], "w") as fh:     # Datei statt stdout: db/auth schreiben eigene Hinweise nach stdout
    fh.write("".join(f"export {k}={shlex.quote(v)}\n" for k, v in out.items()))
