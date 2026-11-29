"""Eintrags-Vorlagen ueber MCP anlegen und aendern (Bugs-DB 2732) gegen einen laufenden Test-Server.

Prueft update_database_schema mit add_templates/update_templates: gespeichert wie "+ Neue Vorlage" im Web (Zeile mit
template: true, Web-Vorlagenliste und create_row finden sie), Symbol, Standardwerte per Name (Auswahl per Optionsname,
auch im selben Aufruf ergaenzte), Markdown-Inhalt; aendern per Name/ID nur der angegebenen Felder; Fehler ohne
Schreiben (unbekannte Eigenschaft/Option, falscher Wert, Doppelname, zu viele, kaputtes Markdown); Rueckbau neuer
Vorlagen, wenn das Speichern scheitert; Bereich write:db, nur Eigentuemer (geteilt mit Bearbeiten/Ansehen -> Fehler),
nichts geloescht. Dazu: query_database nennt je Zeile icon.

Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> mcp_vorlagen.py"""
import base64, json, os, sqlite3, sys, time, urllib.error, urllib.parse, urllib.request
from itsdangerous import TimestampSigner

B = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080"); DB = os.environ.get("HK_TEST_DB", "/data/saga.db")
S = TimestampSigner(os.environ["SESSION_SECRET"]); HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
UA, UB = "hk-test-a", "hk-test-b"
A = S.sign(base64.b64encode(json.dumps({"uid": UA, "sec_at": int(time.time())}).encode())).decode()
X = S.sign(base64.b64encode(json.dumps({"uid": UB, "sec_at": int(time.time())}).encode())).decode()
FEUER, TRANK = "/siegel/weinrot/feuer.svg", "/siegel/smaragd/trank.svg"


def call(m, p, cookie=None, b=None, bearer=None):
    h = {"Host": HOST, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if cookie:
        h["Cookie"] = "saga=" + cookie; h["X-Saga"] = "1"
    if bearer:
        h["Authorization"] = "Bearer " + bearer; h["MCP-Protocol-Version"] = "2025-06-18"
    try:
        with urllib.request.urlopen(urllib.request.Request(B + p, data=json.dumps(b).encode() if b is not None else None,
                                                           method=m, headers=h), timeout=20) as r:
            body = r.read(); return r.status, (json.loads(body) if body[:1] in (b"{", b"[") else {})
    except urllib.error.HTTPError as e:
        body = e.read(); return e.code, (json.loads(body) if body[:1] in (b"{", b"[") else {})


N = [0]


def tool(tok, name, **args):
    N[0] += 1
    st, d = call("POST", "/mcp", b={"jsonrpc": "2.0", "id": N[0], "method": "tools/call", "params": {"name": name, "arguments": args}},
                 bearer=tok)
    if d.get("error"):                       # Werkzeug ausserhalb der Bereiche: JSON-RPC-Fehler (Unknown tool)
        return True, str(d["error"].get("message") or ""), st
    r = d.get("result") or {}
    return r.get("isError"), "".join(c.get("text", "") for c in r.get("content") or []), st


def names_of(tok):
    N[0] += 1
    d = call("POST", "/mcp", b={"jsonrpc": "2.0", "id": N[0], "method": "tools/list"}, bearer=tok)[1]
    return {x["name"] for x in (d.get("result") or {}).get("tools") or []}


def jbody(tx):
    try:
        return json.loads(tx.split('">\n', 1)[1].rsplit("\n</saga-data", 1)[0])
    except (IndexError, ValueError):
        return {}


def db():
    return sqlite3.connect(DB)


res = []
SRV_ERR = [0]


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n, "" if c or info is None else f"-> {str(info)[:500]}", flush=True)


def tpls(dbid, cookie=A):
    """Vorlagen wie das Web sie sieht (GET /api/notes/{db}/rows -> templates)."""
    return {x["title"]: x for x in call("GET", f"/api/notes/{dbid}/rows", cookie)[1].get("templates") or []}


def note(nid, cookie=A):
    return call("GET", f"/api/notes/{nid}", cookie)[1]


def texts(n):
    return [b.get("data", {}).get("text") for b in json.loads(n.get("body") or '{"blocks": []}').get("blocks") or []]


def schema_call(tok, **a):
    err, txt, st = tool(tok, "update_database_schema", **a)
    if st >= 500:
        SRV_ERR[0] += 1
    return err, txt


try:
    cn = db(); cn.execute("INSERT OR REPLACE INTO setting (k, v) VALUES (?,?)", ("api", json.dumps({"rate": 3000, "rate_write": 1000, "max_tokens": 50})))
    cn.commit(); time.sleep(5.5)
    T = call("POST", "/api/account/api-tokens", A, {"name": "Vorlagen", "scopes": ["mcp", "write:pages", "write:db"]})[1]["token"]
    TR = call("POST", "/api/account/api-tokens", A, {"name": "Vorlagen lesen", "scopes": ["mcp", "write:pages", "read:db"]})[1]["token"]
    R = call("POST", "/api/notes", A, {"title": "Vorlagen-Test"})[1]["id"]
    err, txt, _ = tool(T, "create_database", title="Bugs", parent_id=R, properties=[
        {"name": "Auswahl", "type": "select", "options": ["Bug", "Feature"]},
        {"name": "Priorität", "type": "select", "options": ["hoch", "mittel", "niedrig"]},
        {"name": "Stand", "type": "status", "options": ["Offen", "In Arbeit", "Erledigt"]},
        {"name": "Punkte", "type": "number"}, {"name": "Wer", "type": "person"},
        {"name": "Bereiche", "type": "multi_select", "options": ["Web", "App"]}])
    D = jbody(txt).get("id")
    ok("Datenbank angelegt", not err and D, txt[:300])
    sch = {p["name"]: p for p in note(D)["schema"]["props"]}
    oid = lambda prop, name: next(o["id"] for o in sch[prop]["options"] if o["name"] == name)

    # --- anlegen ---
    err, txt = schema_call(T, id=D, add_templates=[
        {"name": "Bug", "icon": FEUER, "properties": {"Auswahl": "Bug", "Stand": "offen", "priorität": "hoch", "Punkte": 3,
                                                      "Bereiche": ["Web", "App"]},
         "markdown": "## Gefunden\n\n## Ursache\n\n## Behoben\n\n## Offen"},
        {"name": "Feature", "icon": TRANK, "properties": {"Auswahl": "Feature", "Stand": "Offen"}, "markdown": "## Gefunden\n\n## Gewünscht"}])
    out = jbody(txt)
    tw = tpls(D)
    ok("add_templates: Antwort nennt beide Vorlagen und was getan wurde", not err and {x["name"] for x in out.get("templates") or []} == {"Bug", "Feature"}
       and len(out.get("done") or []) == 2, txt[:400])
    ok("Web-Vorlagenliste zeigt beide mit Symbol", set(tw) == {"Bug", "Feature"} and tw["Bug"]["icon"] == FEUER and tw["Feature"]["icon"] == TRANK, tw)
    nb = note(tw["Bug"]["id"]) if "Bug" in tw else {}
    ok("Vorlage gespeichert wie im Web (Zeile der Datenbank, template: true)", nb.get("parent_id") == D and nb.get("template") is True, nb.get("template"))
    ok("Standardwerte per Name, Auswahl per Optionsname (auch Gross/klein), Mehrfachauswahl, Zahl",
       nb.get("props") == {sch["Auswahl"]["id"]: oid("Auswahl", "Bug"), sch["Stand"]["id"]: oid("Stand", "Offen"),
                            sch["Priorität"]["id"]: oid("Priorität", "hoch"), sch["Punkte"]["id"]: 3,
                            sch["Bereiche"]["id"]: [oid("Bereiche", "Web"), oid("Bereiche", "App")]}, nb.get("props"))
    ok("Markdown-Inhalt der Vorlage", texts(nb) == ["Gefunden", "Ursache", "Behoben", "Offen"], texts(nb))
    err, txt, _ = tool(T, "get_database_schema", id=D)
    ok("get_database_schema nennt die neuen Vorlagen", {(x["name"], x["icon"]) for x in jbody(txt).get("templates") or []} == {("Bug", FEUER), ("Feature", TRANK)}, txt[:300])
    err, txt, _ = tool(T, "query_database", id=D)
    ok("Vorlagen sind keine Eintraege (query_database leer)", not err and jbody(txt).get("rows") == [], txt[:300])

    # create_row mit der neuen Vorlage
    err, txt, _ = tool(T, "create_row", database_id=D, title="Absturz", template="bug")
    RW = int(txt.split("ID ")[1].split(")")[0]) if "ID " in txt else 0
    rw = note(RW) if RW else {}
    ok("create_row mit template: Symbol, Werte und Inhalt aus der neuen Vorlage", not err and rw.get("icon") == FEUER
       and rw.get("props", {}).get(sch["Auswahl"]["id"]) == oid("Auswahl", "Bug") and texts(rw)[:1] == ["Gefunden"] and not rw.get("template"), (txt, rw.get("props")))
    err, txt, _ = tool(T, "create_row", database_id=D, title="Ohne Symbol")
    err, txt, _ = tool(T, "query_database", id=D)
    rows = {r["title"]: r for r in jbody(txt).get("rows") or []}
    ok("query_database: icon je Zeile (leer = kein Symbol)", rows.get("Absturz", {}).get("icon") == FEUER and rows.get("Ohne Symbol", {}).get("icon") == ""
       and set(rows.get("Absturz", {})) == {"id", "title", "icon", "properties"}, rows)
    st, d = call("POST", f"/api/v1/databases/{D}/query", b={}, bearer=T)
    ok("REST /api/v1/databases/{id}/query nennt icon (wie bisher)", st == 200 and any(r.get("icon") == FEUER for r in d.get("rows") or []), d)

    # im selben Aufruf ergaenzte Eigenschaft und Option nutzen
    err, txt = schema_call(T, id=D, add_properties=[{"name": "Plattform", "type": "select", "options": ["Linux"]}],
                           add_options=[{"property": "Auswahl", "options": ["Idee"]}],
                           add_templates=[{"name": "Idee", "properties": {"Plattform": "Linux", "Auswahl": "Idee"}}])
    s2 = {p["name"]: p for p in note(D)["schema"]["props"]}
    ni = note(tpls(D).get("Idee", {}).get("id") or 0)
    ok("Vorlage mit im selben Aufruf ergaenzter Eigenschaft und Option", not err and "Plattform" in s2
       and ni.get("props", {}).get(s2["Plattform"]["id"]) == s2["Plattform"]["options"][0]["id"]
       and ni.get("props", {}).get(s2["Auswahl"]["id"]) == next(o["id"] for o in s2["Auswahl"]["options"] if o["name"] == "Idee"), (txt[:300], ni.get("props")))

    # --- Fehler: nichts geschrieben ---
    def count():
        return len(tpls(D))
    n0 = count()
    for why, a in (("Doppelname (Gross/klein, Leerzeichen)", {"add_templates": [{"name": " bug "}]}),
                   ("Doppelname im selben Aufruf", {"add_templates": [{"name": "Neu A"}, {"name": "neu  a"}]}),
                   ("unbekannte Eigenschaft", {"add_templates": [{"name": "X1", "properties": {"Gibtsnicht": 1}}]}),
                   ("unbekannte Option", {"add_templates": [{"name": "X2", "properties": {"Auswahl": "Gibtsnicht"}}]}),
                   ("unbekannte Option in Mehrfachauswahl", {"add_templates": [{"name": "X3", "properties": {"Bereiche": ["Web", "Nope"]}}]}),
                   ("falscher Wert (Zahl)", {"add_templates": [{"name": "X4", "properties": {"Punkte": "viel"}}]}),
                   ("Werte kein Objekt", {"add_templates": [{"name": "X5", "properties": ["Auswahl"]}]}),
                   ("Markdown kein Text", {"add_templates": [{"name": "X6", "markdown": 5}]}),
                   ("Name fehlt", {"add_templates": [{"icon": FEUER}]}),
                   ("Symbol kein Text", {"add_templates": [{"name": "X7", "icon": 5}]}),
                   ("kein Objekt", {"add_templates": ["X8"]}),
                   ("keine Liste", {"add_templates": {"name": "X9"}}),
                   ("mehr als 10", {"add_templates": [{"name": f"Viele {i}"} for i in range(11)]})):
        err, txt = schema_call(T, id=D, **a)
        ok(f"add_templates {why} -> Fehler, nichts angelegt", err is True and count() == n0, txt[:200])
    err, txt = schema_call(T, id=D, add_templates=[{"name": "X10", "properties": {"Auswahl": "Gibtsnicht"}}])
    ok("unbekannte Option: Meldung nennt Option und Eigenschaft", "Gibtsnicht" in txt and "Auswahl" in txt, txt[:200])
    err, txt = schema_call(T, id=D, add_properties=[{"name": "Halb"}], add_templates=[{"name": "X11", "properties": {"Gibtsnicht": 1}}])
    ok("Fehler in einer Vorlage -> auch die Schema-Ergaenzung desselben Aufrufs nicht gespeichert",
       err is True and "Halb" not in {p["name"] for p in note(D)["schema"]["props"]}, txt[:200])
    # Scheitert erst das Speichern (Personen prueft der Server beim Schreiben), werden die neuen Vorlagen zurueckgebaut
    err, txt = schema_call(T, id=D, add_templates=[{"name": "Erste"}, {"name": "Zweite", "properties": {"Wer": ["gibtsnicht-xyz"]}}])
    ok("Speichern scheitert (unbekannte Person) -> keine halbe Vorlagen-Liste", err is True and "Erste" not in tpls(D) and "Zweite" not in tpls(D), txt[:200])
    err, txt = schema_call(T, id=D, add_templates=[{"name": "Erste"}])
    ok("Name einer zurueckgebauten Vorlage wieder frei", not err and "Erste" in tpls(D), txt[:200])

    # --- aendern ---
    BUG = tw["Bug"]["id"]
    err, txt = schema_call(T, id=D, update_templates=[{"template": "BUG", "icon": "🐞", "properties": {"Priorität": "mittel", "Punkte": None}}])
    nb2 = note(BUG)
    ok("update_templates per Name: Symbol, Werte zusammengefuehrt (nur angegebene; null leert), Inhalt bleibt",
       not err and nb2.get("icon") == "🐞" and nb2["props"].get(sch["Priorität"]["id"]) == oid("Priorität", "mittel")
       and nb2["props"].get(sch["Auswahl"]["id"]) == oid("Auswahl", "Bug") and sch["Punkte"]["id"] not in nb2["props"]
       and texts(nb2) == ["Gefunden", "Ursache", "Behoben", "Offen"] and nb2.get("title") == "Bug", (txt[:300], nb2.get("props")))
    err, txt = schema_call(T, id=D, update_templates=[{"template": BUG, "name": "Bug-Bericht", "markdown": "## Neu"}])
    nb3 = note(BUG)
    ok("update_templates per ID: umbenannt, markdown ersetzt den Inhalt, bleibt Vorlage", not err and nb3.get("title") == "Bug-Bericht"
       and texts(nb3) == ["Neu"] and nb3.get("template") is True, (txt[:300], texts(nb3)))
    vs = call("GET", f"/api/notes/{BUG}/versions", A)[1]
    ok("alter Inhalt im Versionsverlauf", isinstance(vs, list) and len(vs) >= 1, str(vs)[:200])

    def vtexts(nid):
        return [call("GET", f"/api/notes/{nid}/versions/{v['id']}", A)[1].get("text") or ""
                for v in call("GET", f"/api/notes/{nid}/versions", A)[1] or []]
    ok("alter Inhalt im Versionsverlauf (Text der Fassung)", any("Ursache" in x for x in vtexts(BUG)), vtexts(BUG))
    # gleich langer Ersatz kurz nach dem letzten Speichern: trotzdem gesichert (5-Minuten-Drossel greift hier nicht)
    err, txt = schema_call(T, id=D, update_templates=[{"template": BUG, "markdown": "## Alt"}])
    err2, txt2 = schema_call(T, id=D, update_templates=[{"template": BUG, "markdown": "## Neu"}])
    ok("zweimal kurz hintereinander ersetzt: beide alten Staende im Verlauf", not err and not err2
       and any("Alt" in x for x in vtexts(BUG)) and texts(note(BUG)) == ["Neu"], (txt[:200], txt2[:200], vtexts(BUG)))
    D2_ = jbody(tool(T, "create_database", title="Zweite", parent_id=R, properties=[{"name": "A", "type": "text"}])[1]).get("id")
    err, txt = schema_call(T, id=D2_, update_templates=[{"template": BUG, "icon": TRANK}])
    ok("update_templates: Vorlage einer anderen eigenen Datenbank per ID -> Fehler, unveraendert",
       err is True and note(BUG).get("icon") == "🐞", txt[:200])
    err, txt = schema_call(T, id=D, update_templates=[{"template": "Bug-Bericht", "name": "bug-bericht "}])
    ok("update_templates: eigener Name (anders geschrieben) erlaubt", not err and note(BUG).get("title") == "bug-bericht", txt[:200])
    for why, a in (("Umbenennen auf vorhandenen Namen", [{"template": BUG, "name": "Feature"}]),
                   ("unbekannte Vorlage", [{"template": "Gibtsnicht", "icon": FEUER}]),
                   ("fremde ID (Eintrag, keine Vorlage)", [{"template": RW, "icon": FEUER}]),
                   ("nichts angegeben", [{"template": BUG}]),
                   ("unbekannte Option", [{"template": BUG, "properties": {"Auswahl": "Nope"}}])):
        before = note(BUG)
        err, txt = schema_call(T, id=D, update_templates=a)
        after = note(BUG)
        ok(f"update_templates {why} -> Fehler, unveraendert", err is True and (before.get("title"), before.get("icon"), before.get("props"))
           == (after.get("title"), after.get("icon"), after.get("props")), txt[:200])
    err, txt = schema_call(T, id=D, update_templates=[{"template": "Gibtsnicht", "icon": FEUER}])
    ok("unbekannte Vorlage: Fehler nennt die vorhandenen (im Daten-Rahmen)", "Feature" in txt and "saga-data" in txt, txt[:300])
    err, txt = schema_call(T, id=D, add_templates=[{"name": "Feature 2"}], update_templates=[{"template": "Feature", "name": "Feature 2"}])
    ok("Doppelname zwischen update_templates und add_templates -> Fehler", err is True and "Feature 2" not in tpls(D), txt[:200])

    # --- Rechte ---
    ok("ohne write:db: update_database_schema nicht in tools/list", "update_database_schema" not in names_of(TR) and "get_database_schema" in names_of(TR))
    err, txt = schema_call(TR, id=D, add_templates=[{"name": "Lesend"}])
    ok("ohne write:db: Aufruf -> Fehler (Unknown tool), nichts angelegt", err is True and "Lesend" not in tpls(D), txt[:200])
    TB = call("POST", "/api/account/api-tokens", X, {"name": "Vorlagen B", "scopes": ["mcp", "write:pages", "write:db"]})[1]["token"]
    err, txt, _ = tool(TB, "create_database", title="B Bugs", properties=[{"name": "Auswahl", "type": "select", "options": ["Bug"]}])
    DB_ = jbody(txt).get("id")
    call("PUT", f"/api/notes/{DB_}/shares", X, {"type": "user", "target": UA, "role": "edit"})
    err, txt = schema_call(T, id=DB_, add_templates=[{"name": "Fremd"}])
    ok("geteilte Datenbank (Bearbeiten): Vorlage anlegen -> Fehler (nur Eigentuemer)", err is True and "Fremd" not in tpls(DB_, X), txt[:200])
    schema_call(TB, id=DB_, add_templates=[{"name": "Von B"}])
    err, txt = schema_call(T, id=DB_, update_templates=[{"template": "Von B", "icon": FEUER}])
    ok("geteilte Datenbank (Bearbeiten): Vorlage aendern -> Fehler", err is True and tpls(DB_, X).get("Von B", {}).get("icon") == "", txt[:200])
    err, txt = schema_call(T, id=DB_, add_properties=[{"name": "Von A"}])
    ok("geteilte Datenbank (Bearbeiten): Eigenschaft ergaenzen geht weiter", not err, txt[:200])
    err, txt = schema_call(T, id=DB_, add_properties=[{"name": "Von A2"}], add_templates=[], update_templates=[])
    ok("geteilte Datenbank (Bearbeiten): leere Vorlagen-Listen = nicht angegeben, Eigenschaft ergaenzen geht", not err, txt[:200])
    call("PUT", f"/api/notes/{DB_}/shares", X, {"type": "user", "target": UA, "role": "view"})
    err, txt = schema_call(T, id=DB_, add_templates=[{"name": "Fremd"}])
    ok("geteilte Datenbank (Ansehen) -> Fehler", err is True and "Fremd" not in tpls(DB_, X), txt[:200])
    call("DELETE", f"/api/notes/{DB_}/shares", X, {"type": "user", "target": UA})
    err, txt = schema_call(T, id=DB_, add_templates=[{"name": "Fremd"}])
    ok("fremde Datenbank -> not_found", err is True and txt.startswith("not_found"), txt[:200])

    # nichts geloescht
    ok("nichts geloescht: alle Vorlagen und Eigenschaften noch da", {"bug-bericht", "Feature", "Idee", "Erste"} <= set(tpls(D))
       and {"Auswahl", "Priorität", "Stand", "Punkte", "Wer", "Bereiche", "Plattform"} <= {p["name"] for p in note(D)["schema"]["props"]})
    ok("Serverfehler: 0", SRV_ERR[0] == 0, SRV_ERR[0])
finally:
    cn = db()
    for q in ("DELETE FROM note_share WHERE owner_uid LIKE ?", "DELETE FROM note WHERE uid LIKE ?", "DELETE FROM api_token WHERE uid LIKE ?"):
        try:
            cn.execute(q, ("hk-test-%",))
        except sqlite3.OperationalError:
            pass
    cn.execute("DELETE FROM setting WHERE k='api'")
    cn.commit()
print(f"\nMCP-Vorlagen {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER"); sys.exit(0 if res and all(res) else 1)
