"""Gedaechtnis-Archiv Stufe 1b (2675): Chats aus dem claude.ai-Datenexport (Kanal chat), Nachimport mit Auswahl und
Sitzungsmarke sitzung_sensibel (Migration 60, docs/MEMORY.md 15.7, docs/CLAUDE-CODE-HOOKS.md 7.1).

Client (tools/claude-code/saga_archiv.py): Export als ZIP, Ordner und conversations.json; kaputtes Gespraech gezaehlt und
uebersprungen; Verzweigung -> Pfad zum neuesten Blatt; thinking nie; Werkzeugbloecke als werkzeug/ergebnis mit Bezug;
Echo-Sperre fuer MCP-Namen ohne mcp__ (bare, saga:recall ...) und die Chat-Suche; Anhaenge nur als Vermerk (Dateiname
gefiltert, Groesse), NIE extracted_content; Bilder als [Bild]; unbekannte Bloecke als Vermerk; Passwort in natuerlicher
Sprache geschwaerzt; Unicode; Zeiten mit beliebig vielen Nachkommastellen. --liste (600, nicht in einem Git-Repo, Felder,
anfang gefiltert), Auswahl-Datei (600, "weg" bleibt weg), --trocken nur Zahlen, unentschieden/weg nie hochgeladen, --neu
rein haelt die Entscheidung fest, Stand je Chat (unveraendert -> nichts, gewachsen -> nur Neues), Log ohne Inhalte.
Server: Migration 60, Marke beim Hochladen (klebrig: ohne/false setzt nicht zurueck), recall auto nie aus markierten
Sitzungen, immer/Lesen mit sitzung_sensibel, Stueck-Feld sensibel unveraendert, archiv_sitzungen mit Marke, markieren
(REST/MCP, Konten getrennt, roots 403, Eingaben 400, Log ohne Inhalte), archiv_loeschen unveraendert.
Nachbau Pruefer: Faehigkeitsprobe und Antwortpruefung gegen alten Server (lauter Abbruch, kein Stand), leere markierte
Sitzung bleibt beim Zeitraum-Loeschen, Bit-Vorauswahl mit Maske, Zaehler ohne_text/sender_unbekannt, Ersatzzeit ohne
created_at. Alles synthetisch (erfundene Chats, Test-Konten hk-test-a/-b).
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_archiv_chat.py"""
import contextlib
import importlib.util
import io
import json
import os
import secrets
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile

import db  # noqa: E402

db.wait_ready()
from saga import apitok, memory_archiv as MA  # noqa: E402
from saga.core import _tok_hash  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
CDIR = os.path.join(HERE, "..", "tools", "claude-code")
CLIENT = os.path.join(CDIR, "saga_archiv.py")
B_URL = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080")
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc if "BASE_URL" in os.environ else None
A, B = "hk-test-a", "hk-test-b"
GH = "gh" + "p_" + "Wq8m" * 9                    # synthetisch, in Teilen (Secret-Scanner)
NAS_PW = "Kiefer-Nadel-93"
NOW = time.time()
res = []
S = {}
TA = apitok.Tok(10 ** 9 + 2677, A, "chat", "sga_chat", apitok.SCOPES, None, None)
TB = apitok.Tok(10 ** 9 + 2678, B, "chat", "sga_chat", apitok.SCOPES, None, None)
U1, U2, U3, U4, U6 = (f"0c0c0c0c-0000-4000-8000-00000000c00{i}" for i in (1, 2, 3, 4, 6))


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:500], flush=True)


def pg(sql, args=()):
    with db.connect() as c, c:
        return c.execute(sql, args).fetchall()


def req(m, p, b=None, bearer=None):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if HOST:
        h["Host"] = HOST
    if bearer:
        h["Authorization"] = "Bearer " + bearer
    data = json.dumps(b).encode() if b is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(B_URL + p, data=data, method=m, headers=h), timeout=60) as r:
            body, st = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, st = e.read(), e.code
    try:
        return st, json.loads(body or b"null")
    except ValueError:
        return st, {"_raw": body[:300].decode("utf-8", "replace")}


def token(uid, scopes, roots=None, name="chat-test"):
    raw = apitok.PREFIX + secrets.token_urlsafe(32)
    pg("INSERT INTO api_token (uid, name, hash, prefix, scopes, roots, created, expires) VALUES (?,?,?,?,?,?,?,?)",
       (uid, name, _tok_hash(raw), raw[:12], json.dumps(apitok.norm_scopes(scopes)), json.dumps(roots) if roots else None,
        time.time(), time.time() + 3600))
    return raw


def modul():
    sys.path.insert(0, CDIR)
    sp = importlib.util.spec_from_file_location("saga_archiv_chat_t", CLIENT)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def iso(sek, nachkomma=6):
    t_ = NOW - 5 * 86400 + sek
    base = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t_))
    return base + ("." + f"{int((t_ % 1) * 1e6):06d}"[:nachkomma] if nachkomma else "") + "Z"


def msg(uuid, sender, sek, text="", content=None, parent=None, **kw):
    d = {"uuid": uuid, "sender": sender, "text": text, "created_at": iso(sek), "updated_at": iso(sek),
         "attachments": [], "files": [], "unbekanntes_feld": {"x": 1}}
    if content is not None:
        d["content"] = content
    if parent is not None:
        d["parent_message_uuid"] = parent
    d.update(kw)
    return d


def export():
    """Erfundener claude.ai-Export (Format laut Doku, Inhalte synthetisch)."""
    wurzel = "00000000-0000-4000-8000-000000000000"
    c1 = {"uuid": U1, "name": "Kranich Dienst einrichten 🦊", "created_at": iso(0), "updated_at": iso(900),
          "project_uuid": "proj-0001", "account": {"uuid": "acc-x"}, "chat_messages": [
              msg("m1", "human", 0, "Wie richte ich den Kranich Dienst kranich-5521 ein? Grüße, 日本語 und Кириллица.",
                  [{"type": "text", "text": "Wie richte ich den Kranich Dienst kranich-5521 ein? Grüße, 日本語 und Кириллица."}],
                  parent=wurzel,
                  attachments=[{"file_name": "notizen-kranich.txt", "file_size": 2048, "file_type": "text/plain",
                                "extracted_content": f"ANHANG-INHALT-NIE {GH} Das Passwort ist AnhangPw-777"}],
                  files=[{"file_name": "bildschirm.png", "file_uuid": "f-1"}]),
              msg("a1", "assistant", 60, "", [
                  {"type": "thinking", "thinking": "GEDANKE-NIE-ARCHIVIEREN"},
                  {"type": "text", "text": "Ich suche kurz nach."},
                  {"type": "tool_use", "id": "tu-1", "name": "web_search", "input": {"query": "kranich-5521 Einrichtung"}},
                  {"type": "tool_result", "tool_use_id": "tu-1", "name": "web_search",
                   "content": [{"type": "knowledge", "title": "Doku", "url": "https://doku.example.test/k", "text": "WEBERGEBNIS-ZEILE"}]},
                  {"type": "tool_use", "id": "tu-2", "name": "recall", "input": {"text": "Kranich"}},
                  {"type": "tool_result", "tool_use_id": "tu-2", "name": "recall",
                   "content": [{"type": "text", "text": "ERINNERUNG-ECHO-NIE"}]},
                  {"type": "tool_use", "name": "Saga:remember", "input": {"titel": "x"}},
                  {"type": "tool_result", "name": "Saga:remember", "content": "REMEMBER-ECHO-NIE"},
                  {"type": "voice_note", "data": "STIMME-INHALT-NIE"},
                  {"type": "text", "text": "Der Dienst lauscht auf Port 48213."}], parent="m1"),
              # Verzweigung: m2a (aelter, verworfen) und m2b (neuer, bearbeitet) haengen beide an a1
              msg("m2a", "human", 120, "ALTER-ZWEIG-NIE: und die Firewall?", parent="a1"),
              msg("a2a", "assistant", 180, "Antwort im alten Zweig ALTER-ZWEIG-NIE.", parent="m2a"),
              msg("m2b", "human", 300, f"Das Passwort für den NAS ist {NAS_PW}! Und die Firewall?", parent="a1"),
              msg("a2b", "assistant", 360, "", [{"type": "text", "text": "Neuer Zweig: Port 48213 in der Firewall freigeben."}],
                  parent="m2b"),
          ]}
    c2 = {"uuid": U2, "name": "Privates Tagebuch", "created_at": iso(1000), "updated_at": iso(1100), "chat_messages": [
        msg("p1", "human", 1000, "Ganz privat: der zaunkoenig-4711 ist mein Spitzname.", created_at=iso(1000, 3)),
        msg("p2", "assistant", 1060, "Verstanden, zaunkoenig-4711 bleibt unter uns.", created_at=iso(1060, 0)),
    ]}
    c3 = {"uuid": U3, "name": "Weg damit", "created_at": iso(2000), "updated_at": iso(2000), "chat_messages": [
        msg("w1", "human", 2000, "WEG-INHALT-NIE amsel-3333"), msg("w2", "assistant", 2060, "WEG-ANTWORT-NIE")]}
    c4 = {"uuid": U4, "name": "Noch unentschieden", "created_at": iso(3000), "updated_at": iso(3000), "chat_messages": [
        msg("n1", "human", 3000, "UNENTSCHIEDEN-INHALT-NIE drossel-2222"), msg("n2", "assistant", 3060, "Antwort")]}
    c5 = {"name": "Kaputt ohne uuid", "chat_messages": "kaputt"}
    c6 = {"uuid": U6, "name": "Suche in alten Chats", "created_at": iso(4000), "updated_at": iso(4000), "chat_messages": [
        msg("s1", "human", 4000, "Was hatten wir zum specht-6060 besprochen?"),
        msg("s2", "assistant", 4060, "", [{"type": "tool_use", "name": "conversation_search", "input": {"query": "specht"}},
                                          {"type": "tool_result", "name": "conversation_search",
                                           "content": [{"type": "text", "text": "ZITAT-ANDERER-CHAT-NIE WEG-INHALT-NIE"}]},
                                          {"type": "text", "text": "Zum specht-6060 gab es nur eine Notiz."}]),
        msg("s3", "system", 4070, "SYSTEM-NIE"),
        msg("s4", "assistant", 4080, "", [{"type": "thinking", "thinking": "GEDANKE-NIE nur Gedanke"}])]}
    return [c1, c2, c3, c4, c5, c6, "kein-objekt"], [{"uuid": "proj-0001", "name": "Testprojekt Kranich",
                                                       "docs": [{"content": "PROJEKTDOKU-NIE"}]}]


def schreibe_export(tmp):
    conv, proj = export()
    d = os.path.join(tmp, "export")
    os.makedirs(d, exist_ok=True)
    for n, o in (("conversations.json", conv), ("projects.json", proj), ("users.json", [{"uuid": "u", "full_name": "Test"}])):
        with open(os.path.join(d, n), "w", encoding="utf-8") as f:
            json.dump(o, f, ensure_ascii=False)
    z = os.path.join(tmp, "export.zip")
    with zipfile.ZipFile(z, "w") as zf:
        for n in ("conversations.json", "projects.json", "users.json"):
            zf.write(os.path.join(d, n), "data-2026/" + n)
    return d, z


def alles(paare):
    return "\n".join(b["text"] + " " + b.get("name", "") for p in paare for b in p["bloecke"])


VERBOTEN = ("ANHANG-INHALT-NIE", GH, "AnhangPw-777", "GEDANKE-NIE", "ERINNERUNG-ECHO-NIE", "REMEMBER-ECHO-NIE",
            "STIMME-INHALT-NIE", "ALTER-ZWEIG-NIE", NAS_PW, "ZITAT-ANDERER-CHAT-NIE", "PROJEKTDOKU-NIE", "SYSTEM-NIE")


# --- Client ohne Server --------------------------------------------------------------------------------------------------
def p_client(cl, tmp):
    d, z = schreibe_export(tmp)
    a1, roh1, k1 = cl.export_lesen(z)
    a2, roh2, _ = cl.export_lesen(d)
    a3, roh3, _ = cl.export_lesen(os.path.join(d, "conversations.json"))
    ok("Export: ZIP (Unterordner), Ordner, conversations.json gleich; Adapter claude.ai; Projekte nur uuid/Name",
       a1 is a2 is a3 is cl.ClaudeAiExport and roh1 == roh2 == roh3 and k1["projekte"] == {"proj-0001": "Testprojekt Kranich"}, k1)
    ok("Andockpunkt: ADAPTER-Liste, unbekanntes Format -> Fehler", cl.ADAPTER[0] is cl.ClaudeAiExport
       and _wirft(lambda: cl.export_lesen(_json_datei(tmp, "fremd.json", {"messages": []}))))
    z_ = {"kaputt": 0}
    gs = {g["uuid"]: (g, p) for g, p in cl._gespraeche(z, z_)}
    ok("kaputtes Gespraech + Nicht-Objekt gezaehlt und uebersprungen, die anderen da", z_["kaputt"] == 2
       and set(gs) == {U1, U2, U3, U4, U6}, (z_, list(gs)))
    g1, p1 = gs[U1][0], gs[U1][1][1]
    t1 = alles(p1)
    ok("Verzweigung: Pfad zum neuesten Blatt (m2b), alter Zweig fehlt", g1["verzweigt"] and [m["uuid"] for m in g1["nachrichten"]]
       == ["m1", "a1", "m2b", "a2b"] and "ALTER-ZWEIG" not in t1 and "Neuer Zweig" in t1, [m["uuid"] for m in g1["nachrichten"]])
    ok("Projekt aus projects.json", g1["projekt"] == "Testprojekt Kranich")
    leck = [v for v in VERBOTEN if v in t1]
    ok("nie: Anhang-Inhalt, Token, thinking, Echo (bare und Saga:remember), unbekannter Blockinhalt, Passwort, Projektdoku",
       not leck, leck)
    ok("Anhang als Vermerk mit Name und Groesse, Bild als [Bild]", "[Anhang: notizen-kranich.txt, 2 KB]" in t1 and "[Bild]" in t1, t1[:600])
    ok("Echo-Vermerk und unbekannter Block als Vermerk", t1.count(cl.ECHO_TEXT) == 2 and "[Block: voice_note]" in t1, t1)
    ok("Passwort in natuerlicher Sprache geschwaerzt", "[GEHEIM:wert]" in t1 and NAS_PW not in t1)
    ok("Unicode bleibt (Emoji im Titel, CJK, Kyrillisch)", "日本語 und Кириллица" in t1 and "🦊" in g1["titel"])
    bl = [b for p in p1 for b in p["bloecke"]]
    ws = [b for b in bl if b["art"] == "werkzeug"]
    es = [b for b in bl if b["art"] == "ergebnis"]
    ok("Werkzeug/Ergebnis mit Bezug (auch ohne id: zugeordnet)", len(ws) == 3 and len(es) == 3
       and [b["id"] for b in ws] == [b["bezug"] for b in es] and ws[0]["name"] == "web_search" and "WEBERGEBNIS-ZEILE" in es[0]["text"], (ws, es))
    ok("Paare: zwei (je Nutzer-Nachricht), nr 0/1, zeit aus created_at", [p["nr"] for p in p1] == [0, 1]
       and abs(p1[0]["zeit"] - (NOW - 5 * 86400)) < 2 and abs(p1[1]["zeit"] - (NOW - 5 * 86400 + 300)) < 2, [(p["nr"], p["zeit"]) for p in p1])
    t6 = alles(gs[U6][1][1])
    ok("Chat-Suche (conversation_search) nur als Vermerk - Zitat eines weg-Chats kommt nicht hinein",
       "ZITAT-ANDERER" not in t6 and "WEG-INHALT" not in t6 and cl.ECHO_TEXT in t6, t6)
    ng = {"uuid": "x", "titel": "", "projekt": None, "geaendert": "", "erstellt": 1796000000.0, "verzweigt": False, "nachrichten": [
        {"rolle": "nutzer", "zeit": None, "uuid": f"q{i}", "teile": [{"t": "text", "text": "Gleicher Anfang"}]} for i in range(3)]}
    # 3986: zwei Aufrufe gleichen Namens, Ergebnisse ohne id (Reihenfolge unklar) - keine geratene Zuordnung, strengste Entscheidung
    ngm = {"uuid": "y", "titel": "", "projekt": None, "geaendert": "", "erstellt": 1796000000.0, "verzweigt": False, "nachrichten": [
        {"rolle": "nutzer", "zeit": 1796000000.0, "uuid": "k1", "teile": [{"t": "text", "text": "Zeig mal den Ordner"}]},
        {"rolle": "assistent", "zeit": 1796000001.0, "uuid": "k2", "teile": [
            {"t": "werkzeug", "name": "bash", "input": {"command": "ls"}},
            {"t": "werkzeug", "name": "bash", "input": {"command": "cat .env"}},
            {"t": "ergebnis", "name": "bash", "inhalt": "KASSE=Birke7xqWALD"},
            {"t": "ergebnis", "name": "bash", "inhalt": "a.txt b.txt"}]}]}
    bm = [b for p in cl.chat_paare(ngm)[1] for b in p["bloecke"] if b["art"] == "ergebnis"]
    ok("3986 mehrdeutige Ergebnisse ohne id: kein geratener Bezug, beide wie der sensible Aufruf behandelt (Wert weg)",
       len(bm) == 2 and all("bezug" not in b for b in bm) and not any("Birke7xq" in b["text"] for b in bm)
       and all(b["text"] == "[GEHEIM:datei]" for b in bm), bm)
    ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "bash", "input": {"command": "cat .env"}},
                                      {"t": "werkzeug", "name": "read", "input": {"path": "/arbeit/liesmich.txt"}},
                                      {"t": "ergebnis", "name": "read", "inhalt": "Liesmich-Inhalt"},
                                      {"t": "ergebnis", "name": "bash", "inhalt": "KASSE=Birke7xqWALD"}]
    bm = [b for p in cl.chat_paare(ngm)[1] for b in p["bloecke"] if b["art"] == "ergebnis"]
    ok("3986 eindeutig ueber den Namen (je ein Aufruf): Bezug gesetzt, nur das sensible Ergebnis ersetzt",
       len(bm) == 2 and all(b.get("bezug") for b in bm) and bm[0]["text"] == "Liesmich-Inhalt" and bm[1]["text"] == "[GEHEIM:datei]", bm)
    ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "bash", "id": "tu-ls", "input": {"command": "ls"}},
                                      {"t": "ergebnis", "name": "bash", "bezug": "tu-fehlt", "inhalt": "KASSE=Birke7xqWALD"},
                                      {"t": "ergebnis", "name": "bash", "bezug": "tu-ls", "inhalt": "a.txt"}]
    bm = [b for p in cl.chat_paare(ngm)[1] for b in p["bloecke"] if b["art"] == "ergebnis"]
    ok("3986 unbekannter Bezug (Aufruf fehlt im Export): nie umgebogen, Inhalt ersetzt, Bezug bleibt; der echte Bezug passt",
       len(bm) == 2 and bm[0] == {"art": "ergebnis", "text": "[GEHEIM:datei]", "bezug": "tu-fehlt"}
       and bm[1].get("bezug") == "tu-ls" and bm[1]["text"] == "a.txt", bm)
    # Codex 14 A2: Mehrdeutigkeit bleibt im eigenen Paar - ein eindeutiges pwd der naechsten Frage wird nicht mitgeschwaerzt
    ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "bash", "input": {"command": "ls"}},
                                      {"t": "werkzeug", "name": "bash", "input": {"command": "cat .env"}},
                                      {"t": "ergebnis", "name": "bash", "inhalt": "KASSE=Birke7xqWALD"},
                                      {"t": "ergebnis", "name": "bash", "inhalt": "a.txt b.txt"}]
    ngm["nachrichten"] += [{"rolle": "nutzer", "zeit": 1796000010.0, "uuid": "k3", "teile": [{"t": "text", "text": "Wo bin ich?"}]},
                           {"rolle": "assistent", "zeit": 1796000011.0, "uuid": "k4", "teile": [
                               {"t": "werkzeug", "name": "bash", "input": {"command": "pwd"}},
                               {"t": "ergebnis", "name": "bash", "inhalt": "/arbeit/PWD-BLEIBT"}]}]
    pp = cl.chat_paare(ngm)[1]
    b2 = [b for b in pp[1]["bloecke"] if b["art"] == "ergebnis"]
    ok("3986 offene mehrdeutige Aufrufe enden mit dem Paar: pwd der naechsten Frage eindeutig zugeordnet, Text bleibt",
       len(pp) == 2 and len(b2) == 1 and b2[0].get("bezug") and b2[0]["text"] == "/arbeit/PWD-BLEIBT"
       and not any("Birke7xq" in b["text"] for b in pp[0]["bloecke"]), b2)
    # Codex 16 A2: mehrdeutige Runde, danach pwd in DERSELBEN Antwort - die Runde ist mit ihren Ergebnissen fertig
    ngm["nachrichten"] = ngm["nachrichten"][:2]
    for reihe in (("ls", "cat .env"), ("cat .env", "ls")):
        ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "bash", "input": {"command": reihe[0]}},
                                          {"t": "werkzeug", "name": "bash", "input": {"command": reihe[1]}},
                                          {"t": "ergebnis", "name": "bash", "inhalt": "KASSE=Birke7xqWALD"},
                                          {"t": "ergebnis", "name": "bash", "inhalt": "a.txt b.txt"},
                                          {"t": "werkzeug", "name": "bash", "input": {"command": "pwd"}},
                                          {"t": "ergebnis", "name": "bash", "inhalt": "/arbeit/PWD3-BLEIBT"}]
        alle_ = [b for p in cl.chat_paare(ngm)[1] for b in p["bloecke"]]
        bm = [b for b in alle_ if b["art"] == "ergebnis"]
        ok(f"3986 mehrdeutige Runde ({reihe[0]} zuerst): beide streng, Wert weg; spaeteres pwd eindeutig mit Bezug, Text bleibt",
           [b["text"] for b in bm] == ["[GEHEIM:datei]", "[GEHEIM:datei]", "/arbeit/PWD3-BLEIBT"] and "bezug" not in bm[0]
           and "bezug" not in bm[1] and bm[2].get("bezug") and not any("Birke7xq" in b["text"] for b in alle_), bm)
    # Codex 17 B1: erst Ergebnis ohne Bezug (mehrdeutig), dann expliziter Bezug auf den als verbraucht geltenden Aufruf
    ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "bash", "id": "tu-a", "input": {"command": "ls"}},
                                      {"t": "werkzeug", "name": "bash", "id": "tu-b", "input": {"command": "cat .env"}},
                                      {"t": "ergebnis", "name": "bash", "inhalt": "KASSE=Birke7xqWALD"},
                                      {"t": "ergebnis", "name": "bash", "bezug": "tu-a", "inhalt": "a.txt"},
                                      {"t": "werkzeug", "name": "bash", "input": {"command": "pwd"}},
                                      {"t": "ergebnis", "name": "bash", "inhalt": "/arbeit/PWD4-BLEIBT"}]
    alle_ = [b for p in cl.chat_paare(ngm)[1] for b in p["bloecke"]]
    bm = [b for b in alle_ if b["art"] == "ergebnis"]
    ok("3986 gemischte Bezuege: Runde geschlossen, Wert weg, spaeteres pwd bleibt",
       len(bm) == 3 and bm[0]["text"] == "[GEHEIM:datei]" and bm[2]["text"] == "/arbeit/PWD4-BLEIBT"
       and not any("Birke7xq" in b["text"] for b in alle_), bm)
    # Codex 18 B2: zwei harmlose Aufrufe, erstes Ergebnis ohne Bezug (vermutet ls), zweites mit Bezug auf ls - Inhalt bleibt
    ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "bash", "id": "tu-a", "input": {"command": "ls"}},
                                      {"t": "werkzeug", "name": "bash", "id": "tu-b", "input": {"command": "pwd"}},
                                      {"t": "ergebnis", "name": "bash", "inhalt": "/arbeit/PWD5-BLEIBT"},
                                      {"t": "ergebnis", "name": "bash", "bezug": "tu-a", "inhalt": "LS5-BLEIBT"}]
    bm = [b for p in cl.chat_paare(ngm)[1] for b in p["bloecke"] if b["art"] == "ergebnis"]
    ok("3986 vermutete Zuordnung, dann expliziter Bezug: harmlose Inhalte bleiben",
       [b["text"] for b in bm] == ["/arbeit/PWD5-BLEIBT", "LS5-BLEIBT"] and bm[1].get("bezug") == "tu-a", bm)
    # Codex 19 B1: drei harmlose Aufrufe, Ergebnisse ohne Bezug, dann mit Bezug auf ls, dann auf pwd - alle Inhalte bleiben
    ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "bash", "id": "tu-a", "input": {"command": "ls"}},
                                      {"t": "werkzeug", "name": "bash", "id": "tu-b", "input": {"command": "pwd"}},
                                      {"t": "werkzeug", "name": "bash", "id": "tu-c", "input": {"command": "date"}},
                                      {"t": "ergebnis", "name": "bash", "inhalt": "DATE6-BLEIBT"},
                                      {"t": "ergebnis", "name": "bash", "bezug": "tu-a", "inhalt": "LS6-BLEIBT"},
                                      {"t": "ergebnis", "name": "bash", "bezug": "tu-b", "inhalt": "/arbeit/PWD6-BLEIBT"}]
    bm = [b for p in cl.chat_paare(ngm)[1] for b in p["bloecke"] if b["art"] == "ergebnis"]
    ok("3986 vermutete Zuordnung, dann zwei explizite Bezuege: harmlose Inhalte bleiben",
       [b["text"] for b in bm] == ["DATE6-BLEIBT", "LS6-BLEIBT", "/arbeit/PWD6-BLEIBT"], bm)
    # Codex 14 B2: Name weicht ab (bash/Bash) - dann alle offenen Aufrufe als Kandidaten, streng
    ngm["nachrichten"] = ngm["nachrichten"][:2]
    ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "bash", "input": {"command": "cat .env"}},
                                      {"t": "ergebnis", "name": "Bash", "inhalt": "KASSE=Birke7xqWALD"}]
    bm = [b for p in cl.chat_paare(ngm)[1] for b in p["bloecke"] if b["art"] == "ergebnis"]
    ok("3986 abweichende Schreibweise des Namens: zugeordnet, sensibles Ergebnis ersetzt",
       len(bm) == 1 and bm[0]["text"] == "[GEHEIM:datei]" and bm[0].get("bezug"), bm)
    # Codex 15 A3: Ergebnis ohne id in einer Nutzer-Nachricht gehoert noch zum Aufruf davor - bleibt geschwaerzt
    ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "bash", "input": {"command": "cat .env"}}]
    ngm["nachrichten"].append({"rolle": "nutzer", "zeit": 1796000005.0, "uuid": "k5", "teile": [
        {"t": "ergebnis", "name": "bash", "inhalt": "KASSE=Birke7xqWALD"}]})
    alle_ = [b for p in cl.chat_paare(ngm)[1] for b in p["bloecke"]]
    bm = [b for b in alle_ if b["art"] == "ergebnis"]
    ok("3986 Ergebnis in der folgenden Nutzer-Nachricht: dem offenen cat .env zugeordnet, Wert weg",
       len(bm) == 1 and bm[0]["text"] == "[GEHEIM:datei]" and not any("Birke7xq" in b["text"] for b in alle_), alle_)
    # Codex 15 A2: paralleles recall + zwei harmlose bash, benannte Ergebnisse ohne id zuerst - Bezug gesetzt (der Server
    # raet sonst ueber die Position und haelt pwd fuer die recall-Ausgabe)
    ngm["nachrichten"] = ngm["nachrichten"][:2]
    ngm["nachrichten"][1]["teile"] = [{"t": "werkzeug", "name": "recall", "input": {"query": "x"}},
                                      {"t": "werkzeug", "name": "bash", "input": {"command": "pwd"}},
                                      {"t": "werkzeug", "name": "bash", "input": {"command": "ls"}},
                                      {"t": "ergebnis", "name": "bash", "inhalt": "/arbeit/PWD2-BLEIBT"},
                                      {"t": "ergebnis", "name": "bash", "inhalt": "LS2-BLEIBT"},
                                      {"t": "ergebnis", "name": "recall", "inhalt": "ERINNERUNG-ZITAT"}]
    pp = cl.chat_paare(ngm)[1]
    bm = [b for p in pp for b in p["bloecke"] if b["art"] == "ergebnis"]
    ws = [b for p in pp for b in p["bloecke"] if b["art"] == "werkzeug"]
    ok("3986 mehrdeutig, aber gleiche Entscheidung: Bezug gesetzt, Texte bleiben; recall als Vermerk",
       [b["text"] for b in bm] == ["/arbeit/PWD2-BLEIBT", "LS2-BLEIBT", cl.ECHO_TEXT]
       and [b.get("bezug") for b in bm] == [ws[1]["id"], ws[2]["id"], ws[0]["id"]], (bm, ws))
    st_ = MA.stuecke(pp[0]["bloecke"], kanal="chat")[0]
    ok("3986 ... und der Server ordnet ueber den Bezug zu (pwd nicht als recall-Ausgabe verworfen)",
       "PWD2-BLEIBT" in "".join(st_) and "LS2-BLEIBT" in "".join(st_) and "ERINNERUNG-ZITAT" not in "".join(st_), st_)
    z1 = [p["zeit"] for p in cl.chat_paare(ng)[1]]
    ok("ohne created_at: Ersatzzeit verschieden je Nachricht (kein gleicher paar_hash), stabil", len(set(z1)) == 3
       and z1 == [p["zeit"] for p in cl.chat_paare(ng)[1]] and all(1796000000 < t_ < 1796000010 for t_ in z1), z1)
    ok("Zeiten: 6, 3 und 0 Nachkommastellen, Z", cl._zeit("2026-01-02T03:04:05.123456Z") and cl._zeit("2026-01-02T03:04:05.1Z")
       and cl._zeit("2026-01-02T03:04:05.123456789+00:00") and cl._zeit("2026-01-02T03:04:05") and cl._zeit("Unsinn") is None
       and abs(gs[U2][1][1][0]["zeit"] - (NOW - 5 * 86400 + 1000)) < 2)
    ok("ist_echo_chat: bare, Praefix, mcp__, Chat-Suche; nicht web_search/get_page",
       all(cl.ist_echo_chat(n) for n in ("recall", "saga:recall", "Saga:remember", "saga__wake", "mcp__saga__nap", "saga/recall_used",
                                         "saga.shadow_report", "conversation_search", "recent_chats",
                                         "read_conversation", "saga:archiv_lesen", "Saga:archiv_sitzungen"))   # 3986
       and not any(cl.ist_echo_chat(n) for n in ("web_search", "get_page", "saga:get_page", "recallx", None, "")))
    ok("Claude Code unveraendert: ist_echo('recall') bleibt False", not cl.ist_echo("recall") and cl.ist_echo("mcp__saga__recall"))
    ok("Server-Echo: Kanal chat erkennt bare/Praefix, claude-code wie bisher", MA._ist_echo("recall", "chat")
       and MA._ist_echo("Saga:remember", "chat") and MA._ist_echo("conversation_search", "chat") and not MA._ist_echo("recall")
       and not MA._ist_echo("mcp__saga__conversation_search") and MA._ist_echo("mcp__saga__recall")
       and not MA._ist_echo("saga:get_page", "chat")
       and MA._ist_echo("read_conversation", "chat") and MA._ist_echo("mcp__saga__archiv_lesen")
       and MA._ist_echo("mcp__Saga__archiv_sitzungen") and MA._ist_echo("saga:archiv_lesen", "chat"))   # 3986
    # Server-Gleichlauf: ECHO_CHAT gleich
    ok("ECHO_CHAT Client == Server", tuple(cl.ECHO_CHAT) == tuple(MA.ECHO_CHAT))
    return d, z


def _json_datei(tmp, n, o):
    p = os.path.join(tmp, n)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f)
    return p


def _wirft(fn):
    try:
        fn()
    except Exception:  # noqa: BLE001
        return True
    return False


def _modus(p):
    return stat.S_IMODE(os.stat(p).st_mode)


def p_liste(cl, tmp, z):
    cl.AUSWAHL = os.path.join(tmp, "cfg", "archiv-auswahl.json")
    cl.auswahl_setzen([(U1, "rein"), (U3, "weg")])
    ok("Auswahl-Datei 600", _modus(cl.AUSWAHL) == 0o600, oct(_modus(cl.AUSWAHL)))
    li = os.path.join(tmp, "liste.json")
    zz = cl.liste(z, li)
    d = json.load(open(li, encoding="utf-8"))
    e = {x["uuid"]: x for x in d["gespraeche"]}
    ok("--liste: 600, Zahlen, kaputt gezaehlt", _modus(li) == 0o600 and zz == {"gespraeche": 5, "kaputt": 2, "unentschieden": 3}
       and d["kaputt"] == 2, (oct(_modus(li)), zz))
    x = e[U1]
    ok("--liste: Felder je Chat", set(x) >= {"uuid", "titel", "datum", "projekt", "nachrichten", "zeichen", "geschwaerzt", "anfang",
                                              "schon_entschieden"} and x["projekt"] == "Testprojekt Kranich" and x["nachrichten"] == 4
       and x["geschwaerzt"] >= 1 and x["zeichen"] > 100 and x["datum"]["erste"] < x["datum"]["letzte"], x)
    ok("--liste: Zaehler ohne_text / sender_unbekannt je Chat", e[U6]["ohne_text"] == 1 and e[U6]["sender_unbekannt"] == 1
       and x["ohne_text"] == 0 and x["sender_unbekannt"] == 0, e[U6])
    ok("--liste: schon_entschieden rein/weg/None", x["schon_entschieden"] == "rein" and e[U3]["schon_entschieden"] == "weg"
       and e[U4]["schon_entschieden"] is None)
    ok("--liste: anfang (<= 300) beginnt mit der ersten Nutzer-Nachricht, nie Anhang-Inhalt/Passwort",
       x["anfang"].startswith("Wie richte ich den Kranich") and len(x["anfang"]) <= 300
       and not any(v in json.dumps(d, ensure_ascii=False) for v in VERBOTEN), x["anfang"])
    e2 = e[U2]
    ok("--liste: anfang nach dem Filter", "zaunkoenig-4711" in e2["anfang"])
    git = os.path.join(tmp, "repo")
    os.makedirs(os.path.join(git, ".git"), exist_ok=True)
    ok("--liste in einem Git-Repo -> abgelehnt, nichts geschrieben", _wirft(lambda: cl.liste(z, os.path.join(git, "l.json")))
       and not os.path.exists(os.path.join(git, "l.json")))
    r = cl.auswahl_setzen([(U3, "rein"), (U2, "sensibel")])
    ok("Auswahl: weg bleibt weg (ohne --erzwingen)", r == {"gesetzt": 1, "weg_bleibt": 1} and cl.auswahl_laden()[U3] == "weg", r)
    os.chmod(cl.AUSWAHL, 0o644)
    cl.auswahl_laden()
    ok("Auswahl: zu offene Rechte -> 600", _modus(cl.AUSWAHL) == 0o600)
    ok("Auswahl: ungueltiger Wert -> Fehler", _wirft(lambda: cl.auswahl_setzen([(U4, "vielleicht")])))


def p_cli(cl, tmp, z):
    """--trocken ueber die Kommandozeile: nur Zahlen, nie Titel, uuids oder Inhalte (eigenes HOME)."""
    home = os.path.join(tmp, "home")
    os.makedirs(os.path.join(home, ".config", "saga"), exist_ok=True)
    env = dict(os.environ, HOME=home)
    subprocess.run([sys.executable, "-I", CLIENT, "auswahl", f"{U1}=rein", f"{U2}=sensibel", f"{U3}=weg"], env=env,
                   capture_output=True, text=True, timeout=60)
    p = subprocess.run([sys.executable, "-I", CLIENT, "claude-export", z, "--trocken"], env=env, capture_output=True, text=True, timeout=120)
    try:
        d = json.loads(p.stdout)
    except ValueError:
        d = {}
    ok("CLI --trocken: Zahlen (rein 1, sensibel 1, weg 1, unentschieden 2, kaputt 2)", p.returncode == 0 and d.get("rein") == 1
       and d.get("sensibel") == 1 and d.get("weg") == 1 and d.get("unentschieden") == 2 and d.get("kaputt") == 2 and d.get("gesendet") == 0
       and d.get("ohne_text") == 1 and d.get("sender_unbekannt") == 1,
       (p.returncode, p.stdout[:300], p.stderr[-300:]))
    out = p.stdout + p.stderr
    ok("CLI --trocken: keine Titel, uuids, Inhalte", all(isinstance(v, int) for v in d.values()) and not any(
        x in out for x in ("Kranich", "zaunkoenig", "Privates", U1, U4, "WEG-INHALT", "notizen")), out[:300])
    log = open(os.path.join(home, ".cache", "saga-archiv.log"), encoding="utf-8").read()
    ok("Log ohne Inhalte", "claude-export" in log and not any(x in log for x in ("Kranich", "zaunkoenig", U1, NAS_PW, "notizen")), log[-300:])
    os.makedirs(os.path.join(home, ".git"), exist_ok=True)          # Dotfiles-Repo im Home-Ordner selbst zaehlt nicht
    p = subprocess.run([sys.executable, "-I", CLIENT, "claude-export", z, "--liste", os.path.join(home, "l.json")], env=env,
                       capture_output=True, text=True, timeout=120)
    ok("CLI --liste (Home ist ein Dotfiles-Repo): Ausgabe nur Zahlen", p.returncode == 0 and "Kranich" not in p.stdout and json.loads(p.stdout).get("gespraeche") == 5,
       p.stdout[:300])
    p = subprocess.run([sys.executable, "-I", CLIENT, "--help"], capture_output=True, text=True, timeout=30)
    ok("Hilfetext: Hinweis nicht ins Repo", "nie ins Repo" in p.stdout and "claude-export" in p.stdout)


def p_auswahl_logik(cl, tmp, z):
    """Hochladen nach Auswahl mit einer Attrappe (zaehlt, was gesendet wuerde)."""
    cl.STAND = os.path.join(tmp, "stand.json")
    cl.LOG = os.path.join(tmp, "log.txt")
    cl.AUSWAHL = os.path.join(tmp, "cfg2", "auswahl.json")
    cl.auswahl_setzen([(U1, "rein"), (U2, "sensibel"), (U3, "weg")])
    gesendet, marken = [], {}

    def sender(b):                      # wie der neue Server: Marke klebrig, Antwort nennt den Stand
        gesendet.append(json.loads(json.dumps(b)))
        marken[b["sitzung"]] = marken.get(b["sitzung"], False) or b.get("sitzung_sensibel") is True
        return {"neu": len(b["paare"]), "sitzung_sensibel": marken[b["sitzung"]]}
    r = cl.claude_export(z, sender=sender, probe=lambda: 400)
    sitz = {b["sitzung"] for b in gesendet}
    roh = json.dumps(gesendet, ensure_ascii=False)
    ok("nur rein/sensibel gesendet, nie weg oder unentschieden", sitz == {U1, U2} and r["gesendet"] == 2 and r["weg"] == 1
       and r["unentschieden"] == 2 and sorted(r["unentschieden_uuids"]) == sorted([U4, U6]) and "WEG-INHALT" not in roh
       and "UNENTSCHIEDEN-INHALT" not in roh, (sitz, r))
    b1 = [b for b in gesendet if b["sitzung"] == U1][0]
    b2 = [b for b in gesendet if b["sitzung"] == U2][0]
    ok("Koerper: kanal chat, projekt, client mit Version, Marke nur bei sensibel, kein _m", b1["kanal"] == "chat"
       and b1["projekt"] == "Testprojekt Kranich" and b1["client"].startswith("saga-archiv/2 claude.ai-export/")
       and "sitzung_sensibel" not in b1 and b2.get("sitzung_sensibel") is True and "_m" not in roh, (b1.get("client"), b2.keys()))
    ok("gesendet: nie Anhang-Inhalt, Token, Passwort, thinking, Echo", not any(v in roh for v in VERBOTEN))
    st = json.load(open(cl.STAND, encoding="utf-8"))
    ok("Stand je Chat (uuid, updated_at, Marke)", st.get("chat:" + U1, {}).get("marke") == "rein" and st["chat:" + U2]["marke"] == "sensibel"
       and "chat:" + U3 not in st, list(st))
    gesendet.clear()
    r = cl.claude_export(z, sender=sender, probe=lambda: 400)
    ok("zweiter Lauf: unveraendert, nichts gesendet", not gesendet and r["unveraendert"] == 2, r)
    # gewachsener Chat: zwei neue Nachrichten an c1 -> nur das letzte und das neue Paar
    conv, proj = export()
    c1 = conv[0]
    c1["updated_at"] = iso(2000)
    c1["chat_messages"] += [msg("m3", "human", 1900, "Neue Frage zum kranich-5521 Backup?", parent="a2b"),
                            msg("a3", "assistant", 1960, "Backup taeglich.", parent="m3")]
    d2 = os.path.join(tmp, "export2")
    os.makedirs(d2, exist_ok=True)
    _json_datei(d2, "conversations.json", conv)
    _json_datei(d2, "projects.json", proj)
    r = cl.claude_export(d2, sender=sender, probe=lambda: 400)
    ok("gewachsener Chat: nur letztes + neues Paar gesendet", len(gesendet) == 1 and [p["nr"] for p in gesendet[0]["paare"]] == [1, 2]
       and r["unveraendert"] == 1, (r, [[p["nr"] for p in b["paare"]] for b in gesendet]))
    gesendet.clear()
    r = cl.claude_export(d2, sender=sender, neu="rein", probe=lambda: 400)
    ok("--neu rein: die unentschiedenen gesendet und festgehalten, weg weiter nie", {b["sitzung"] for b in gesendet} == {U4, U6}
       and cl.auswahl_laden()[U4] == "rein" and r["weg"] == 1 and U3 not in {b["sitzung"] for b in gesendet}, r)
    # Marke aendern: rein -> sensibel schickt das letzte Paar mit Marke; sensibel -> rein zaehlt marke_bleibt
    gesendet.clear()
    cl.auswahl_setzen([(U1, "sensibel"), (U2, "rein")])
    r = cl.claude_export(d2, sender=sender, probe=lambda: 400)
    ok("rein -> sensibel: letztes Paar mit Marke; sensibel -> rein: nichts gesendet, marke_bleibt",
       len(gesendet) == 1 and gesendet[0]["sitzung"] == U1 and gesendet[0].get("sitzung_sensibel") is True
       and len(gesendet[0]["paare"]) == 1 and r["marke_bleibt"] == 1, (r, [b["sitzung"] for b in gesendet]))
    gesendet.clear()
    cl.auswahl_setzen([(U1, "weg")])
    r = cl.claude_export(d2, sender=sender, probe=lambda: 400)
    ok("spaeter weg: nicht mehr gesendet, als schon hochgeladen gemeldet", not gesendet and r["weg_schon_hochgeladen"] == 1, r)
    ok("--neu ungueltig -> Fehler", _wirft(lambda: cl.claude_export(d2, sender=sender, neu="weg")))


def p_alter_server(cl, tmp, z):
    """Neuer Client gegen alten Server (vor Migration 60): lauter Abbruch statt still ohne Marke."""
    cl.STAND = os.path.join(tmp, "stand-alt.json")
    cl.AUSWAHL = os.path.join(tmp, "cfg-alt", "auswahl.json")
    cl.auswahl_setzen([(U1, "rein"), (U2, "sensibel")])
    gesendet = []

    def alt_sender(b):                  # alter Server: kennt das Feld nicht, Antwort ohne sitzung_sensibel
        gesendet.append(b["sitzung"])
        return {"neu": len(b["paare"])}
    for st_ in (405, 404, 401, 200):
        gesendet.clear()
        try:
            cl.claude_export(z, sender=alt_sender, probe=lambda: st_)
            ok(f"Probe {st_}: Abbruch", False)
        except cl.ServerZuAlt as ex:
            ok(f"Probe {st_}: ServerZuAlt, nichts gesendet, kein Stand", not gesendet and not os.path.exists(cl.STAND)
               and (st_ not in (404, 405) or "aktualisieren" in str(ex)), (gesendet, str(ex)))
    try:
        cl.claude_export(z, sender=alt_sender, probe=lambda: 400)
        ok("Antwort ohne sitzung_sensibel: Abbruch", False)
    except cl.ServerZuAlt:
        st = json.load(open(cl.STAND, encoding="utf-8")) if os.path.exists(cl.STAND) else {}
        ok("Antwort ohne sitzung_sensibel: Abbruch, Stand des sensibel-Chats nicht gespeichert", "chat:" + U2 not in st
           and U2 in gesendet, (list(st), gesendet))
    os.remove(cl.STAND) if os.path.exists(cl.STAND) else None
    cl.auswahl_setzen([(U2, "rein")])
    gesendet.clear()
    r = cl.claude_export(z, sender=alt_sender, probe=lambda: 405)
    ok("nur rein-Chats: keine Probe noetig, alter Server geht", r["gesendet"] == 2 and set(gesendet) == {U1, U2}, r)
    # Kommandozeile: Exit 1 mit Meldung
    cl.auswahl_setzen([(U2, "sensibel")])
    os.remove(cl.STAND)
    alt = cl._verbindung
    cl._verbindung = lambda cfg: (alt_sender, lambda: 405)
    buf, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = cl.main(["claude-export", z])
    finally:
        cl._verbindung = alt
    ok("CLI gegen alten Server: Exit 1, Meldung, nichts gesendet", rc == 1 and '"ServerZuAlt"' in buf.getvalue()
       and "aktualisieren" in err.getvalue() and not os.path.exists(cl.STAND), (rc, buf.getvalue()[:200]))


# --- Server --------------------------------------------------------------------------------------------------------------
def http_sender(tok):
    def s(b):
        st, d = req("POST", "/api/v1/memory/archiv", b, bearer=tok)
        if st != 200:
            raise urllib.error.HTTPError(B_URL, st, str(d)[:100], {}, None)
        return d
    return s


def sid(uid, uuid):
    r = pg("SELECT id, sitzung_sensibel FROM mem_archiv_sitzung WHERE uid=? AND kanal='chat' AND sitzung=?", (uid, uuid))
    return r[0] if r else (None, None)


def p_server(cl, tmp, z):
    v = pg("SELECT max(v) FROM schema_version")[0][0]
    col = pg("SELECT data_type, column_default, is_nullable FROM information_schema.columns WHERE table_name='mem_archiv_sitzung' "
             "AND column_name='sitzung_sensibel'")
    ok(f"Migration 60: Schema {v}, Spalte sitzung_sensibel boolean default false not null", v >= 60 and 60 in db.MIGRATIONS
       and col and col[0][0] == "boolean" and "false" in (col[0][1] or "") and col[0][2] == "NO", col)
    import psycopg
    with psycopg.connect(db.DATABASE_URL) as c:          # wie init_schema (mehrere Anweisungen, ohne Parameter)
        c.execute(db.MIGRATIONS[60])
        c.execute(db.MIGRATIONS[60])
    ok("Migration 60 wiederholbar, Marken bleiben", sid(A, U2)[1] in (None, True))
    for u in (A, B):
        with db.connect() as c, c:
            MA.setzen(c, u, True)
    S["ta"], S["tb"] = token(A, ["memory"]), token(B, ["memory"])
    cl.STAND = os.path.join(tmp, "stand-s.json")
    cl.AUSWAHL = os.path.join(tmp, "cfg3", "auswahl.json")
    cl.auswahl_setzen([(U1, "rein"), (U2, "sensibel"), (U3, "weg")])
    probe = lambda: req("POST", "/api/v1/memory/archiv/markieren", {"sitzungen": [], "sensibel": True}, bearer=S["ta"])[0]  # noqa: E731
    ok("Faehigkeitsprobe: neuer Server antwortet 400", probe() == 400)
    r = cl.claude_export(z, sender=http_sender(S["ta"]), probe=probe)
    ok("Client -> Server: zwei Chats abgelegt", r["gesendet"] == 2 and r["uebersprungen"] == 0, r)
    rows = pg("SELECT a.text, a.kanal, a.projekt, s.sitzung FROM mem_archiv a JOIN mem_archiv_sitzung s ON s.id=a.sitzung_id WHERE a.uid=?", (A,))
    txt = "\n".join(x[0] for x in rows)
    ok("Server: nie Anhang-Inhalt, Token, Passwort, Echo, weg/unentschieden", not any(v_ in txt for v_ in VERBOTEN)
       and "WEG-INHALT" not in txt and "UNENTSCHIEDEN" not in txt and "[Anhang: notizen-kranich.txt, 2 KB]" in txt, [v_ for v_ in VERBOTEN if v_ in txt])
    ok("Server: Kanal chat, Projekt, Sitzung = uuid", {x[1] for x in rows} == {"chat"} and {x[3] for x in rows} == {U1, U2}
       and any(x[2] == "Testprojekt Kranich" for x in rows))
    s1, m1 = sid(A, U1)
    s2, m2 = sid(A, U2)
    ok("Marke: sensibel-Chat markiert, rein-Chat nicht", m2 is True and m1 is False, (m1, m2))
    S["s1"], S["s2"] = s1, s2
    # klebrig: Upload ohne Marke und mit false setzt nicht zurueck
    p = {"nr": 0, "zeit": NOW - 86400, "bloecke": [{"art": "nutzer", "text": "Nachtrag zaunkoenig-4711"}]}
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "chat", "sitzung": U2, "paare": [p]}, bearer=S["ta"])
    st2, d2 = req("POST", "/api/v1/memory/archiv", {"kanal": "chat", "sitzung": U2, "paare": [p], "sitzung_sensibel": False}, bearer=S["ta"])
    ok("klebrig: Upload ohne Marke / mit false -> bleibt markiert (Antwort sitzung_sensibel true)", st == st2 == 200
       and sid(A, U2)[1] is True and d.get("sitzung_sensibel") is True and d2.get("sitzung_sensibel") is True, (d, d2))
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "chat", "sitzung": U2, "paare": [p], "sitzung_sensibel": "ja"}, bearer=S["ta"])
    ok("sitzung_sensibel kein bool -> 400", st == 400, (st, d))
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "chat", "sitzung": "neu-markiert-1", "sitzung_sensibel": True,
                                                  "paare": [dict(p, zeit=NOW - 7200)]}, bearer=S["ta"])
    ok("neue Sitzung mit Marke: gleich beim Anlegen markiert", st == 200 and sid(A, "neu-markiert-1")[1] is True, d)
    # bestehende unmarkierte Sitzung (rein -> sensibel): ein Upload mit Marke markiert sie in der Datenbank, auch ohne neue Paare
    ps = {"nr": 0, "zeit": NOW - 9000, "bloecke": [{"art": "nutzer", "text": "Spaeter sensibel spaetmarke-5151"}]}
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "chat", "sitzung": "spaet-markiert-1", "paare": [ps]}, bearer=S["ta"])
    vorher = sid(A, "spaet-markiert-1")[1]
    st2, d2 = req("POST", "/api/v1/memory/archiv", {"kanal": "chat", "sitzung": "spaet-markiert-1", "sitzung_sensibel": True,
                                                    "paare": [ps]}, bearer=S["ta"])
    r_ = {"treffer": [], "hinweis": "x"}
    MA.zu_recall(A, r_, "Was war mit spaetmarke-5151?", None, None, "auto", count=False)
    ok("bestehende unmarkierte Sitzung: Upload mit Marke markiert sie (DB), auto findet sie nicht mehr", st == st2 == 200
       and vorher is False and d2.get("unveraendert") == 1 and d2.get("sitzung_sensibel") is True
       and sid(A, "spaet-markiert-1")[1] is True and r_.get("archiv") == [], (d, d2, r_.get("archiv")))
    # Konten getrennt: B laedt dieselbe uuid als rein -> B unmarkiert, A bleibt markiert
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "chat", "sitzung": U2, "paare": [p]}, bearer=S["tb"])
    ok("Konten getrennt: B eigene, unmarkierte Sitzung; A bleibt markiert", st == 200 and sid(B, U2)[1] is False and sid(A, U2)[1] is True)


def recall_archiv(uid, text, modus, filt=(None, None, None)):
    r = {"treffer": [], "hinweis": "x"}
    MA.zu_recall(uid, r, text, None, None, modus, filt=filt, count=False)
    return r


def p_suche():
    r = recall_archiv(A, "Was war mit zaunkoenig-4711?", "auto")
    ok("auto: markierte Sitzung nie (Feld da, leer)", r.get("archiv") == [] and r["treffer"] == [] and r["hinweis"] == "x", r)
    r = recall_archiv(A, "Was war mit zaunkoenig-4711?", "auto", ("chat", None, None))
    ok("auto mit Kanalfilter chat: trotzdem nie", r.get("archiv") == [], r)
    r = recall_archiv(A, "Was war mit zaunkoenig-4711?", "immer")
    ar = r.get("archiv") or []
    ok("immer: markierte Sitzungen mit sitzung_sensibel: true, archiv/fremd wie bisher", ar and all(x.get("sitzung_sensibel") is True
       and x["archiv"] and x["fremd"] for x in ar) and any(x["sitzung_id"] == S["s2"] for x in ar), ar)
    r = recall_archiv(A, "Wie richte ich kranich-5521 ein?", "auto")
    ar = r.get("archiv") or []
    ok("auto: unmarkierter Chat gefunden, ohne Feld sitzung_sensibel", ar and ar[0]["sitzung_id"] == S["s1"]
       and "sitzung_sensibel" not in ar[0] and ar[0]["kanal"] == "chat", ar)
    ok("suche(mit_sensiblen=False) filtert schon in SQL (auch ohne Vektor)", MA.suche(A, "zaunkoenig-4711", mit_sensiblen=False) == []
       and MA.suche(A, "zaunkoenig-4711"))
    aid = pg("SELECT id FROM mem_archiv WHERE sitzung_id=? ORDER BY nr LIMIT 1", (S["s2"],))[0][0]
    st, d = req("GET", f"/api/v1/memory/archiv/{aid}?nachbarn=1", bearer=S["ta"])
    ok("Lesen per id: markiertes Stueck mit sitzung_sensibel, Feld sensibel (geschwaerzt) unveraendert da",
       st == 200 and d.get("sitzung_sensibel") is True and isinstance(d.get("sensibel"), bool)
       and all(x.get("sitzung_sensibel") is True for x in d.get("nachher") or []), d)
    aid1 = pg("SELECT id FROM mem_archiv WHERE sitzung_id=? ORDER BY nr LIMIT 1", (S["s1"],))[0][0]
    st, d = req("GET", f"/api/v1/memory/archiv/{aid1}", bearer=S["ta"])
    ok("Lesen unmarkiert: Antwort wie bisher (kein sitzung_sensibel)", st == 200 and "sitzung_sensibel" not in d
       and set(d) == {"archiv_id", "sitzung_id", "kanal", "projekt", "nr", "teil", "datum", "text", "sensibel", "archiv", "fremd"}, d)
    st, d = req("GET", "/api/v1/memory/archiv/sitzungen?kanal=chat", bearer=S["ta"])
    m = {x["sitzung"]: x.get("sitzung_sensibel") for x in d.get("sitzungen") or []}
    ok("archiv_sitzungen zeigt die Marke", st == 200 and m.get(U2) is True and m.get(U1) is False, m)


def p_markieren():
    st, d = req("POST", "/api/v1/memory/archiv/markieren", {"sitzungen": [S["s2"]], "sensibel": False}, bearer=S["tb"])
    ok("B markiert Sitzung von A -> 0, A unveraendert", st == 200 and d == {"sitzungen": 0, "geaendert": 0, "sensibel": False}
       and sid(A, U2)[1] is True, (st, d))
    for b, name in (({"sitzungen": [S["s2"]]}, "ohne sensibel"), ({"sitzungen": [], "sensibel": True}, "leer"),
                    ({"sitzungen": [True], "sensibel": True}, "bool-id"), ({"sitzungen": "x", "sensibel": True}, "keine Liste"),
                    ({"sitzungen": [S["s2"]], "sensibel": "ja"}, "sensibel Text")):
        st, d = req("POST", "/api/v1/memory/archiv/markieren", b, bearer=S["ta"])
        ok(f"markieren ungueltig ({name}) -> 400", st == 400, (st, d))
    st, d = req("POST", "/api/v1/memory/archiv/markieren", {"sitzungen": [S["s2"]], "sensibel": False},
                bearer=token(A, ["memory"], roots=[1]))
    ok("markieren mit roots-Token -> 403", st == 403, (st, d))
    st, d = req("POST", "/api/v1/memory/archiv/markieren", {"sitzungen": [S["s2"]], "sensibel": False})
    ok("markieren ohne Token -> 401", st == 401, st)
    st, d = req("POST", "/api/v1/memory/archiv/markieren", {"sitzungen": [S["s2"], S["s1"], 999999999], "sensibel": False}, bearer=S["ta"])
    ok("REST: Marke entfernt (2 Treffer, 1 geaendert, Unbekanntes zaehlt nicht)", st == 200 and d == {"sitzungen": 2, "geaendert": 1,
       "sensibel": False} and sid(A, U2)[1] is False, d)
    r = recall_archiv(A, "Was war mit zaunkoenig-4711?", "auto")
    ok("nach Entfernen: auto findet den Chat", any(x["sitzung_id"] == S["s2"] for x in r.get("archiv") or []), r.get("archiv"))
    from saga import tools
    out = tools.call(TA, "archiv_markieren", {"sitzungen": [S["s2"]], "sensibel": True})
    ok("MCP archiv_markieren im Rahmen, Marke gesetzt", 'source="memory:archiv"' in out and '"geaendert": 1' in out and sid(A, U2)[1] is True, out[-300:])
    t = tools.get("archiv_markieren")
    names = [x.name for x in tools.for_mcp()]
    ok("MCP: archiv_markieren nach archiv_loeschen, nicht destruktiv, nie Kollegin, Bereich memory",
       names[-6:-2] == ["archiv_lesen", "archiv_sitzungen", "archiv_loeschen", "archiv_markieren"] and not t.destructive and not t.kollegin
       and t.scope == "memory", names[-7:])
    try:
        tools.call(TA, "archiv_markieren", {"sitzungen": [S["s2"]]})
        ok("MCP ohne sensibel -> Fehler", False)
    except Exception as ex:  # noqa: BLE001
        ok("MCP ohne sensibel -> 400", getattr(ex, "status", None) == 400, ex)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        MA.markieren(A, {"sitzungen": [S["s2"]], "sensibel": True})
        MA.ablegen(A, {"kanal": "chat", "sitzung": U2, "sitzung_sensibel": True,
                       "paare": [{"nr": 5, "zeit": NOW - 3600, "bloecke": [{"art": "nutzer", "text": "Log-Probe zaunkoenig-4711 " + GH}]}]})
    out = buf.getvalue()
    ok("Log nur Zahlen (keine uuid, keine Inhalte, kein Konto)", "archiv:" in out and U2 not in out and "zaunkoenig" not in out
       and GH not in out and A not in out, out)
    # archiv_loeschen unveraendert auf markierter Sitzung
    st, d = req("POST", "/api/v1/memory/archiv/loeschen", {"sitzungen": [S["s2"]], "trocken": True}, bearer=S["ta"])
    st2, d2 = req("POST", "/api/v1/memory/archiv/loeschen", {"sitzungen": [S["s2"]]}, bearer=S["ta"])
    ok("archiv_loeschen auf markierter Sitzung wie bisher (trocken, dann Grabstein)", st == st2 == 200 and d["trocken"] is True
       and d2["sitzungen"] == 1 and not pg("SELECT 1 FROM mem_archiv WHERE sitzung_id=?", (S["s2"],)), (d, d2))
    st, d = req("POST", "/api/v1/memory/archiv/markieren", {"sitzungen": [S["s2"]], "sensibel": False}, bearer=S["ta"])
    ok("geloeschte Sitzung (Grabstein) wird nicht markiert", st == 200 and d["sitzungen"] == 0, d)


def tag(ts_):
    from datetime import datetime
    from saga.core import TZ
    return datetime.fromtimestamp(ts_, TZ).strftime("%Y-%m-%d")


def p_loeschen_marke():
    """Zeitraum loeschen: eine leer gewordene MARKIERTE Sitzung bleibt (traegt die Marke), unmarkierte werden entfernt."""
    from datetime import datetime
    from saga.core import TZ
    t3 = datetime.fromtimestamp(NOW - 3 * 86400, TZ).replace(hour=12, minute=0, second=0, microsecond=0).timestamp()   # Mittag
    # verschiedene Zeitpunkte (gleicher Zeitpunkt in zwei Sitzungen gilt seit 3986 als kopierter Verlauf, die Marke wandert mit)
    for sid_, q, dt_ in (("cc-mark-1", "Wo liegt bachstelze-8181?", 0), ("cc-offen-1", "Wo liegt rotkehlchen-9191?", 1)):
        st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": sid_, "paare": [
            {"nr": 0, "zeit": t3 + dt_, "bloecke": [{"art": "nutzer", "text": q}, {"art": "text", "text": "Im Keller."}]}]}, bearer=S["ta"])
        S[sid_] = d.get("sitzung_id")
    st, d = req("POST", "/api/v1/memory/archiv/markieren", {"sitzungen": [S["cc-mark-1"]], "sensibel": True}, bearer=S["ta"])
    ok("claude-code-Sitzung nur auf dem Server markiert", d.get("geaendert") == 1, d)
    st, d = req("POST", "/api/v1/memory/archiv/loeschen", {"von": tag(t3), "bis": tag(t3), "kanal": "claude-code"}, bearer=S["ta"])
    ok("Zeitraum geloescht", st == 200 and d.get("stuecke") == 2, d)
    r = pg("SELECT stuecke, paare, sitzung_sensibel, geloescht FROM mem_archiv_sitzung WHERE id=?", (S["cc-mark-1"],))
    ok("leere markierte Sitzung bleibt (Marke, 0 Stuecke, kein Grabstein); unmarkierte entfernt",
       r and r[0][0] == 0 and r[0][1] == 0 and r[0][2] is True and r[0][3] is None
       and not pg("SELECT 1 FROM mem_archiv_sitzung WHERE id=?", (S["cc-offen-1"],)), r)
    st, d = req("GET", "/api/v1/memory/archiv/sitzungen?kanal=claude-code", bearer=S["ta"])
    e = [x for x in d.get("sitzungen") or [] if x["sitzung"] == "cc-mark-1"]
    ok("Sitzungsliste mit der leeren markierten Zeile sauber", st == 200 and e and e[0]["stuecke"] == 0 and e[0]["paare"] == 0
       and e[0]["sitzung_sensibel"] is True and e[0]["beginn"] and d["gesamt"]["sitzungen"] >= 1, e)
    st, d = req("POST", "/api/v1/memory/archiv", {"kanal": "claude-code", "sitzung": "cc-mark-1", "paare": [
        {"nr": 1, "zeit": NOW - 1800, "bloecke": [{"art": "nutzer", "text": "Und bachstelze-8181 heute?"}]}]}, bearer=S["ta"])
    ok("spaeterer Upload ohne Marke: gleiche Sitzung, weiter markiert", st == 200 and d.get("sitzung_id") == S["cc-mark-1"]
       and d.get("neu") == 1 and d.get("sitzung_sensibel") is True, d)
    r = recall_archiv(A, "Was ist mit bachstelze-8181?", "auto")
    ok("neue Paare der markierten Sitzung nicht bei auto", r.get("archiv") == [], r.get("archiv"))
    r = recall_archiv(A, "Was ist mit bachstelze-8181?", "immer")
    ok("... aber bei immer", any(x["sitzung_id"] == S["cc-mark-1"] for x in r.get("archiv") or []), r.get("archiv"))


def p_maske():
    """Bit-Vorauswahl bei auto ohne markierte Stuecke (sie belegen keine Kandidatenplaetze)."""
    import numpy as np
    from saga import memory_archiv_embed as E
    model = "chat-maske-64"
    rows = []
    try:
        ids = []
        for nm, sens in (("maske-mark", True), ("maske-offen", False)):
            with db.connect() as c, c:
                ids.append(c.execute("INSERT INTO mem_archiv_sitzung (uid, kanal, sitzung, beginn, ende, angelegt, geaendert, "
                                     "sitzung_sensibel) VALUES (?,?,?,?,?,?,?,(?<>0)) RETURNING id",
                                     (A, "chat", nm, NOW, NOW, NOW, NOW, sens)).fetchone()[0])
        e1 = np.zeros(64, np.float32)
        e1[0] = 1
        nah = e1.copy()
        weiter = e1.copy()
        weiter[1] = 0.3
        weiter /= np.linalg.norm(weiter)
        daten = [(ids[0], nah, f"Markiertes Stueck {i}") for i in range(3)] + [(ids[1], weiter, "Offenes Stueck")]
        with db.connect() as c, c:
            for i, (sid_, v, txt) in enumerate(daten):
                vb, bb = E.to_bytes(v)
                rows.append(c.execute("INSERT INTO mem_archiv (uid, sitzung_id, kanal, projekt, nr, teil, zeit, paar_hash, text, vec, bits, "
                                      "model, text_hash, angelegt) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) RETURNING id",
                                      (A, sid_, "chat", "", i, 0, NOW, f"maske-{i}", txt, vb, bb, model, f"mt{i}", NOW)).fetchone()[0])
        with db.connect() as c:
            bi, mat, sens = E.bits(c, A, model, mit_maske=True)
        ok("Bit-Cache mit Maske (markierte Stuecke)", list(bi) == rows and list(sens) == [True, True, True, False], (list(bi), list(sens)))
        ok("vorauswahl(ohne=Maske): markierte belegen keine Plaetze", E.vorauswahl(bi, mat, e1, 2, sens) == [rows[3]]
           and len(E.vorauswahl(bi, mat, e1, 2)) == 2 and rows[3] not in E.vorauswahl(bi, mat, e1, 2))
        k0 = MA.K_BIN
        MA.K_BIN = 2
        try:
            out = MA.suche(A, "qqq", e1, model, 5, mit_sensiblen=False)
            ok("suche auto (K_BIN 2, drei naehere markierte): das offene Stueck wird gefunden", [x["archiv_id"] for x in out] == [rows[3]], out)
            out = MA.suche(A, "qqq", e1, model, 5)
            ok("suche immer: markierte vorn, mit sitzung_sensibel", out and out[0].get("sitzung_sensibel") is True, out)
        finally:
            MA.K_BIN = k0
        MA.markieren(A, {"sitzungen": [ids[1]], "sensibel": True})
        with db.connect() as c:
            sens2 = E.bits(c, A, model, mit_maske=True)[2]
        ok("nach markieren: Bit-Cache neu geladen (Maske aktuell)", bool(sens2.all()), list(sens2))
    finally:
        pg("DELETE FROM mem_archiv WHERE uid=? AND model=?", (A, model))
        pg("DELETE FROM mem_archiv_sitzung WHERE uid=? AND sitzung IN ('maske-mark', 'maske-offen')", (A,))
        E.vergessen(A)


def aufraeumen():
    for u in (A, B):
        pg("DELETE FROM mem_archiv WHERE uid=?", (u,))
        pg("DELETE FROM mem_archiv_sitzung WHERE uid=?", (u,))
        pg("DELETE FROM mem_archiv_sperre WHERE uid=?", (u,))
        pg("DELETE FROM mem_archiv_weg WHERE uid=?", (u,))
        pg("DELETE FROM user_kv WHERE uid=? AND k='memory.archiv'", (u,))
        pg("DELETE FROM api_token WHERE uid=? AND name LIKE 'chat-%'", (u,))


def main():
    cl = modul()
    tmp = tempfile.mkdtemp(prefix="archiv-chat-")
    try:
        aufraeumen()
        d = z = None
        for name, fn in (("client", lambda: p_client(cl, tmp)),):
            try:
                d, z = fn()
            except Exception as ex:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                ok(f"{name}: Ausnahme {type(ex).__name__}: {ex}", False)
        if z:
            for p in (lambda: p_liste(cl, tmp, z), lambda: p_cli(cl, tmp, z), lambda: p_auswahl_logik(cl, tmp, z),
                      lambda: p_alter_server(cl, tmp, z),
                      lambda: p_server(cl, tmp, z), p_suche, p_markieren, p_loeschen_marke, p_maske):
                try:
                    p()
                except Exception as ex:  # noqa: BLE001
                    import traceback
                    traceback.print_exc()
                    ok(f"Ausnahme {type(ex).__name__}: {ex}", False)
    finally:
        try:
            aufraeumen()
        except Exception as ex:  # noqa: BLE001
            print("Aufraeumen:", ex)
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\nGedaechtnis-Archiv Chat {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
