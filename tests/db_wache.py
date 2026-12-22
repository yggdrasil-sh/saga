"""4220: die Schreibwache (db.py) erkennt Schreibzugriffe auf die Tabelle note am SQL-Text. Dieser Waechter meldet
Schreibformen im Code, die das Muster nicht erfasst. Ohne Server."""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
src = open(os.path.join(ROOT, "db.py"), encoding="utf-8").read()
m = re.search(r'^_NOTE_SCHREIBT = re\.compile\(r"(.*)", re\.I\)$', src, re.M)
res = []


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c or info is None else f"-> {info}")


ok("Muster in db.py gefunden", m)
muster = re.compile(m.group(1) if m else "(?!)", re.I)
# jede Art, note (auch zitiert, mit Schema oder ONLY) zu beschreiben
SCHREIBT = re.compile(r'\b(?:UPDATE|INSERT\s+(?:OR\s+\w+\s+)?INTO|MERGE\s+INTO|COPY)\s+(?:ONLY\s+)?(?:"?public"?\s*\.\s*)?"?note"?(?![\w])', re.I)

for sql in ("UPDATE note SET a=?", "update note\n SET a=?", "INSERT INTO note (a) VALUES (?)", "INSERT OR REPLACE INTO note (a) VALUES (?)",
            "WITH x AS (SELECT 1) UPDATE note SET a=1"):
    ok(f"Muster erkennt: {sql[:40]!r}", muster.search(sql) and SCHREIBT.search(sql))
for sql in ('UPDATE ONLY note SET a=1', 'UPDATE "note" SET a=1', "UPDATE public.note SET a=1", "MERGE INTO note USING x ON 1",
            "COPY note FROM STDIN", 'INSERT INTO "note" (a) VALUES (1)'):
    ok(f"Waechter meldet: {sql!r}", SCHREIBT.search(sql) and not muster.search(sql))
ok("Waechter laesst andere Tabellen in Ruhe", not any(SCHREIBT.search(s) for s in ("UPDATE note_share SET a=1", "INSERT INTO notebook (a)")))

# Wartung ohne Anfrage bzw. ausserhalb von db.Conn: hier eintragen, mit Begruendung
AUSNAHMEN = set()
dateien = [f for f in os.listdir(ROOT) if f.endswith(".py")] + [os.path.join("saga", f) for f in os.listdir(os.path.join(ROOT, "saga"))
                                                               if f.endswith(".py")]
funde = []
for f in sorted(dateien):
    text = open(os.path.join(ROOT, f), encoding="utf-8").read()
    for hit in SCHREIBT.finditer(text):
        if not muster.search(hit.group(0)) and f not in AUSNAHMEN:
            funde.append(f"{f}:{text.count(chr(10), 0, hit.start()) + 1}: {hit.group(0)!r}")
ok(f"keine unerkannte Schreibform auf note in {len(dateien)} Dateien", not funde, funde)

# 4269: Schreibbefehle mit EINGESETZTEM Tabellennamen sieht die Textsuche oben nicht. Die Wache prueft den fertigen SQL-Text
# (c.execute), erkennt note also auch dort - jede solche Stelle steht hier mit Grund, neue fallen auf
EINGESETZT = re.compile(r'\b(?:UPDATE\s+(?:ONLY\s+)?"?(?:\{|%s|["\']\s*\+)(?=[^\n]{0,60}?\bSET\b)'
                        r'|(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|MERGE\s+INTO|COPY)\s+(?:ONLY\s+)?"?(?:\{|%s|["\']\s*\+))', re.I)
BEKANNT = {
    os.path.join("saga", "federation.py"): 1,     # _rekey ueber _REKEY_COLS (auch note.updated_by/created_by), c.execute
    os.path.join("saga", "geheimnisse.py"): 2,    # Geheimnisse entfernen (Wartung an einer Kopie), c.execute
}
for probe in ('f"UPDATE {tb} SET a=?"', 'f"insert into {t} (a) VALUES (?)"', '"UPDATE " + tb + " SET a=?"', '"UPDATE %s SET a=?" % tb'):
    ok(f"Waechter erkennt eingesetzten Namen: {probe}", EINGESETZT.search(probe))
ok("... feste Namen nicht", not EINGESETZT.search('"UPDATE note SET a=?"'))
texte = {f: open(os.path.join(ROOT, f), encoding="utf-8").read() for f in dateien}
ist = {f: len(EINGESETZT.findall(s)) for f, s in texte.items() if EINGESETZT.search(s)}
ok("Schreibbefehle mit eingesetztem Tabellennamen: nur die bekannten", ist == BEKANNT, ist)

# Direkt ueber psycopg (c.pg bzw. eigene Verbindung) laeuft die Wache nicht: nur db.py und die bekannten Wartungswege
ROH = re.compile(r"\.pg\.(?:execute|executemany|cursor|copy)\b|\bpsycopg\.(?:Async)?(?:Connection\.)?connect\(")
ROH_BEKANNT = {"db.py", os.path.join("saga", "backups.py"), os.path.join("saga", "userbackup.py"),      # Sicherung/Ruecksicherung
               os.path.join("saga", "raum_aufraeumen.py"), os.path.join("saga", "sandbox.py")}
for probe in ('c.pg.execute("x")', "c.pg.cursor()", "psycopg.connect(url)"):
    ok(f"Waechter erkennt direkten Zugriff: {probe}", ROH.search(probe))
roh = sorted(f for f, s in texte.items() if ROH.search(s) and f not in ROH_BEKANNT)
ok("kein Zugriff an der Wache vorbei ausser den bekannten", not roh, roh)
print(f"\nDB_WACHE {sum(res)}/{len(res)}", "- ALLES GRUEN" if all(res) else "- FEHLER")
sys.exit(0 if all(res) else 1)
