"""Gedaechtnis: Pflichtfelder fuer remember (Bugs-DB 2626, docs/MEMORY.md 1.2/5/7).

Prueft: ab Werk nichts Pflicht (remember wie bisher: angelegt, fehlt/optionen nur als Hinweis); GET/PUT
/api/account/memory mit "required" (feste Reihenfolge, Ungueltiges 400 und nichts geaendert, [] und null loeschen den
Schluessel); Projekt+Art Pflicht und Art fehlt -> 400 missing_fields, nichts angelegt, Fehler nennt art und die Optionen
(ohne Schnappschuss-Option), im Prozess, ueber REST und MCP; alles da -> angelegt (fehlt nennt weiter die uebrigen
Felder); leere Schlagwort-Liste zaehlt als fehlend, wichtigkeit 0 als angegeben, fehlende Zahl -> bereiche; unbekannter
Wert + fehlendes Pflichtfeld -> unknown_option samt fehlt; Pflichtfeld ohne passende Spalte wird nicht verlangt; nur das
eigene Konto (Sitzung) aendert die Einstellung (ohne Sitzung 401, Bearer-Token 401, Konto B aendert nicht A);
persoenliches Backup traegt memory.required mit; tools/list nennt die Pflichtfelder.
Aufruf (saga-test): tools/testumgebung/umgebung.sh lauf server <slot> gedaechtnis_pflicht.py"""
import base64
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import db

db.wait_ready()
import auth  # noqa: E402
from saga import api_struct, api_v1, apitok, memory, userbackup  # noqa: E402
from saga.api_v1 import Fail  # noqa: E402
from saga.core import _tok_hash  # noqa: E402

B_URL = os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8080")
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc if "BASE_URL" in os.environ else None
A, B = "hk-test-a", "hk-test-b"
res = []


def ok(n, c, info=""):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n, "" if c else str(info)[:600], flush=True)


def pg(sql, args=()):
    with db.connect() as c, c:
        return c.execute(sql, args).fetchall()


def cookie(uid):
    from itsdangerous import TimestampSigner
    s = TimestampSigner(os.environ["SESSION_SECRET"])
    return s.sign(base64.b64encode(json.dumps({"uid": uid, "sec_at": int(time.time())}).encode())).decode()


def req(m, p, b=None, uid=None, bearer=None, xsaga=True):
    h = {"Content-Type": "application/json", "Accept": "application/json"}
    if HOST:
        h["Host"] = HOST
    if uid:
        h["Cookie"] = "saga=" + cookie(uid)
    if xsaga:
        h["X-Saga"] = "1"
    if bearer:
        h["Authorization"] = "Bearer " + bearer
        h["MCP-Protocol-Version"] = "2025-06-18"
    try:
        with urllib.request.urlopen(urllib.request.Request(B_URL + p, data=json.dumps(b).encode() if b is not None else None,
                                                           method=m, headers=h), timeout=30) as r:
            body, st = r.read(), r.status
    except urllib.error.HTTPError as e:
        body, st = e.read(), e.code
    try:
        return st, json.loads(body or b"null")
    except ValueError:
        return st, {"_raw": body[:300].decode("utf-8", "replace")}


def token(uid, scopes, name="mem-pflicht"):
    raw = apitok.PREFIX + secrets.token_urlsafe(32)
    pg("INSERT INTO api_token (uid, name, hash, prefix, scopes, roots, created, expires) VALUES (?,?,?,?,?,?,?,?)",
       (uid, name, _tok_hash(raw), raw[:12], json.dumps(apitok.norm_scopes(scopes)), None, time.time(), time.time() + 3600))
    return raw


TA = apitok.Tok(10 ** 9 + 2626, A, "mem", "sga_mem", apitok.SCOPES, None, None)
TB = apitok.Tok(10 ** 9 + 2627, B, "mem", "sga_mem", apitok.SCOPES, None, None)
PROPS = [{"name": "Inhalt", "type": "text"}, {"name": "Schlagworte", "type": "multi_select", "options": ["python", "test"]},
         {"name": "Projekt", "type": "select", "options": ["Saga", "Homelab"]},
         {"name": "Art", "type": "select", "options": ["Erkenntnis", "Ereignis", "Schnappschuss"]}, {"name": "Wichtigkeit", "type": "number"},
         {"name": "Valenz", "type": "number"}, {"name": "Erregung", "type": "number"}, {"name": "Datum", "type": "date"}]
ALL6 = ["projekt", "art", "schlagworte", "wichtigkeit", "valenz", "erregung"]
S = {}


def rows(dbid):
    return pg("SELECT count(*) FROM note WHERE parent_id=? AND deleted_at IS NULL", (dbid,))[0][0]


def kv(uid):
    r = pg("SELECT v FROM user_kv WHERE uid=? AND k='memory.required'", (uid,))
    return r[0][0] if r else None


def fail_of(uid, a, tok):
    try:
        st, d = memory.remember(uid, a, tok)
        return None, (st, d)
    except Fail as f:
        return f, None


def gone(nid):
    api_v1.page_delete(TA, nid)


def part_default():
    S["db"] = api_struct.database_create(TA, {"title": "Pflicht-Gedaechtnis (Test 2626)", "properties": PROPS})[1]["id"]
    st, d = req("PUT", "/api/account/memory", {"db": S["db"]}, uid=A)
    ok("Bindung: 200, required [] ab Werk, requirable = die sechs Felder", st == 200 and d.get("required") == []
       and d.get("requirable") == ALL6, (st, d))
    ok("ab Werk kein Schluessel memory.required", kv(A) is None)
    n0 = rows(S["db"])
    st, d = memory.remember(A, {"titel": "Leuchtturm Notiz ohne Angaben", "inhalt": "Nur Titel und Inhalt"}, TA)
    ok("Pflicht aus: remember nur titel/inhalt -> 201 angelegt, fehlt alle sechs, optionen ohne Schnappschuss (wie bisher)",
       st == 201 and rows(S["db"]) == n0 + 1 and d.get("fehlt") == ALL6
       and d.get("optionen") == {"projekt": ["Saga", "Homelab"], "art": ["Erkenntnis", "Ereignis"], "schlagworte": ["python", "test"]}
       and "update_row" in (d.get("hinweis") or ""), (st, d))
    gone(d["id"])


def part_settings():
    st, d = req("PUT", "/api/account/memory", {"required": ["art", "projekt"]}, uid=A)
    ok("PUT required [art, projekt] -> 200, feste Reihenfolge [projekt, art]", st == 200 and d.get("required") == ["projekt", "art"], (st, d))
    ok("gespeichert als user_kv memory.required (JSON)", json.loads(kv(A) or "null") == ["projekt", "art"], kv(A))
    st, d = req("GET", "/api/account/memory", uid=A)
    ok("GET liest required zurueck", st == 200 and d.get("required") == ["projekt", "art"] and d["db"]["id"] == S["db"], (st, d))
    for bad in (["unsinn"], "art", [1], {"art": True}, ALL6 + ["art"], ["titel"], ["datum"]):
        st, d = req("PUT", "/api/account/memory", {"required": bad}, uid=A)
        ok(f"PUT required {json.dumps(bad)[:40]} -> 400 bad_request, nichts geaendert", st == 400 and d.get("code") == "bad_request"
           and json.loads(kv(A) or "null") == ["projekt", "art"], (st, d, kv(A)))
    # nur das eigene Konto (Sitzung)
    st, d = req("PUT", "/api/account/memory", {"required": []})
    ok("PUT ohne Sitzung -> 401", st == 401, st)
    st, d = req("PUT", "/api/account/memory", {"required": []}, uid=A, xsaga=False)
    ok("PUT ohne X-Saga (Cross-Site) -> 401", st == 401, st)
    st, d = req("PUT", "/api/account/memory", {"required": []}, bearer=token(A, ["memory", "mcp", "read:db", "write:db"]), xsaga=True)
    ok("PUT mit API-Token statt Sitzung -> 401, nichts geaendert", st == 401 and json.loads(kv(A) or "null") == ["projekt", "art"], (st, d))
    st, d = req("GET", "/api/account/memory", uid=B)
    ok("GET Konto B: eigene Einstellung (required []), nicht die von A", st == 200 and d.get("required") == [] and d.get("db") is None, (st, d))
    st, d = req("PUT", "/api/account/memory", {"required": ["valenz"]}, uid=B)
    ok("PUT Konto B: aendert nur B, A bleibt", st == 200 and d.get("required") == ["valenz"] and json.loads(kv(A)) == ["projekt", "art"]
       and json.loads(kv(B) or "null") == ["valenz"], (st, d, kv(A), kv(B)))
    req("PUT", "/api/account/memory", {"required": None}, uid=B)
    ok("PUT Konto B required null -> Schluessel weg", kv(B) is None, kv(B))


def part_enforce():
    n0 = rows(S["db"])
    f, r = fail_of(A, {"titel": "Proxmox Cluster Einrichtung", "inhalt": "Drei Knoten, Ceph", "projekt": "Homelab"}, TA)
    ok("Projekt+Art Pflicht, Art fehlt -> 400 missing_fields, nichts angelegt",
       f is not None and f.status == 400 and f.code == "missing_fields" and rows(S["db"]) == n0, (f and (f.status, f.code, f.extra), r))
    if f is not None:
        ok("Fehler nennt art (fehlt) und gueltige Optionen nur fuer art (ohne Schnappschuss), keine bereiche",
           f.extra.get("fehlt") == ["art"] and f.extra.get("optionen") == {"art": ["Erkenntnis", "Ereignis"]} and "bereiche" not in f.extra
           and "art" in f.msg and "projekt" not in f.msg, (f.msg, f.extra))
    f, r = fail_of(A, {"titel": "Proxmox Cluster Einrichtung", "inhalt": "Drei Knoten, Ceph"}, TA)
    ok("beide fehlen -> fehlt [projekt, art], optionen fuer beide", f is not None and f.code == "missing_fields"
       and f.extra.get("fehlt") == ["projekt", "art"] and set(f.extra.get("optionen", {})) == {"projekt", "art"}, f and f.extra)
    f, r = fail_of(A, {"titel": "Proxmox Cluster Einrichtung", "inhalt": "Drei Knoten", "projekt": "", "art": ""}, TA)
    ok("leere Zeichenketten zaehlen als fehlend", f is not None and f.extra.get("fehlt") == ["projekt", "art"], f and f.extra)
    f, r = fail_of(A, {"titel": "Proxmox Cluster Einrichtung", "inhalt": "Drei Knoten", "art": "Quatsch"}, TA)
    ok("unbekannte Art + Projekt fehlt -> unknown_option (Art unbekannt, nicht fehlend), fehlt [projekt] + Optionen beider",
       f is not None and f.code == "unknown_option" and f.extra.get("unbekannt") == {"art": ["Quatsch"]} and f.extra.get("fehlt") == ["projekt"]
       and f.extra["optionen"].get("projekt") == ["Saga", "Homelab"] and "Ereignis" in f.extra["optionen"].get("art", []) and rows(S["db"]) == n0,
       f and (f.code, f.extra))
    # REST
    tok = token(A, ["memory"])
    st, d = req("POST", "/api/v1/memory/remember", {"titel": "Per REST ohne Art", "inhalt": "Ueber REST", "projekt": "Saga"}, bearer=tok)
    ok("REST: 400 missing_fields mit fehlt [art], optionen, error-Text, nichts angelegt",
       st == 400 and d.get("code") == "missing_fields" and d.get("fehlt") == ["art"] and d.get("optionen") == {"art": ["Erkenntnis", "Ereignis"]}
       and "art" in (d.get("error") or "") and rows(S["db"]) == n0, (st, d))
    # MCP
    tm = token(A, ["mcp", "memory", "read:db"])
    st, d = req("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "remember", "arguments":
                {"titel": "Per MCP ohne Art", "inhalt": "Ueber MCP", "projekt": "Saga"}}}, bearer=tm)
    txt = d["result"]["content"][0]["text"] if st == 200 and "result" in d else ""
    ok("MCP: isError, missing_fields, nennt art und die Optionen (im Daten-Rahmen), nichts angelegt",
       st == 200 and d["result"]["isError"] and txt.startswith("missing_fields:") and '"fehlt"' in txt and '"art"' in txt
       and "Erkenntnis" in txt and "<saga-data" in txt and rows(S["db"]) == n0, (st, txt[:400]))
    st, d = req("POST", "/mcp", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, bearer=tm)
    desc = next((x["description"] for x in d["result"]["tools"] if x["name"] == "remember"), "") if st == 200 else ""
    ok("tools/list: remember-Beschreibung nennt Pflichtfelder und missing_fields", "Pflichtfelder" in desc and "missing_fields" in desc, desc)
    # alles da
    st, d = memory.remember(A, {"titel": "Proxmox Cluster Einrichtung", "inhalt": "Drei Knoten, Ceph", "projekt": "homelab", "art": "Erkenntnis"}, TA)
    ok("Projekt+Art angegeben -> 201 angelegt; fehlt nennt weiter die uebrigen (Hinweis, nicht Pflicht)",
       st == 201 and rows(S["db"]) == n0 + 1 and d.get("fehlt") == ["schlagworte", "wichtigkeit", "valenz", "erregung"], (st, d))
    gone(d["id"])
    st, d = req("POST", "/api/v1/memory/remember", {"titel": "Per REST mit Art", "inhalt": "Ueber REST", "projekt": "Saga", "art": "Ereignis"}, bearer=tok)
    ok("REST mit allen Pflichtfeldern -> 201", st == 201 and d.get("id"), (st, d))
    if st == 201:
        gone(d["id"])


def part_more_fields():
    st, d = req("PUT", "/api/account/memory", {"required": ["schlagworte", "wichtigkeit", "erregung"]}, uid=A)
    ok("PUT required [schlagworte, wichtigkeit, erregung] -> 200", st == 200 and d.get("required") == ["schlagworte", "wichtigkeit", "erregung"], (st, d))
    n0 = rows(S["db"])
    f, r = fail_of(A, {"titel": "Segelboot Knoten Uebung", "inhalt": "Palstek", "schlagworte": [], "wichtigkeit": 0}, TA)
    ok("leere Schlagwort-Liste fehlt, wichtigkeit 0 gilt als angegeben, erregung fehlt -> bereiche {erregung: [0, 1]}",
       f is not None and f.code == "missing_fields" and f.extra.get("fehlt") == ["schlagworte", "erregung"]
       and f.extra.get("optionen") == {"schlagworte": ["python", "test"]} and f.extra.get("bereiche") == {"erregung": [0, 1]}
       and rows(S["db"]) == n0, f and f.extra)
    st, d = memory.remember(A, {"titel": "Segelboot Knoten Uebung", "inhalt": "Palstek", "schlagworte": "test", "wichtigkeit": 0, "erregung": 0}, TA)
    ok("alle drei angegeben (Schlagworte als Text, Nullen) -> 201", st == 201 and rows(S["db"]) == n0 + 1, (st, d))
    gone(d["id"])
    # Pflichtfeld ohne passende Spalte: nicht verlangt (Konto B, Datenbank ohne Valenz/Art)
    S["db_b"] = api_struct.database_create(TB, {"title": "Ohne Valenz (Test 2626)", "properties": [{"name": "Inhalt", "type": "text"},
                                                {"name": "Projekt", "type": "select", "options": ["Saga"]}]})[1]["id"]
    st, d = req("PUT", "/api/account/memory", {"db": S["db_b"], "required": ["valenz", "art", "projekt"]}, uid=B)
    ok("Konto B: Bindung + required [projekt, art, valenz] -> 200, Spalten art/valenz fehlen",
       st == 200 and d.get("required") == ["projekt", "art", "valenz"] and not d["columns"]["valenz"]["ok"] and not d["columns"]["art"]["ok"], (st, d))
    f, r = fail_of(B, {"titel": "Ohne Projekt Notiz", "inhalt": "x"}, TB)
    ok("Konto B ohne projekt -> missing_fields nur [projekt] (art/valenz ohne Spalte nicht verlangt)",
       f is not None and f.extra.get("fehlt") == ["projekt"], f and f.extra)
    st, d = memory.remember(B, {"titel": "Mit Projekt Notiz", "inhalt": "x", "projekt": "Saga"}, TB)
    ok("Konto B mit projekt -> 201 (Pflichtfelder ohne Spalte blockieren nicht)", st == 201, (st, d))
    req("PUT", "/api/account/memory", {"db": None, "required": []}, uid=B)
    ok("Konto B required [] -> Schluessel weg", kv(B) is None, kv(B))
    # Schnappschuss (nap) scheitert nie an Pflichtfeldern - auch wenn alle sechs Pflicht sind
    st, d = req("PUT", "/api/account/memory", {"required": ALL6}, uid=A)
    ok("PUT required alle sechs -> 200", st == 200 and d.get("required") == ALL6, (st, d))
    n0 = rows(S["db"])
    try:
        st, d = memory.nap(A, {"stimmung": "ruhig", "gedanke": "Morgen weiter am Leuchtturm."}, TA)
    except Fail as f:
        st, d = f.status, {"code": f.code, "extra": f.extra}
    ok("nap mit allen Pflichtfeldern gesetzt -> 201 (Schnappschuss ohne Pflichtpruefung)", st == 201 and rows(S["db"]) == n0 + 1, (st, d))
    if st == 201:
        gone(d["id"])
    # wieder aus -> wie ab Werk
    st, d = req("PUT", "/api/account/memory", {"required": []}, uid=A)
    ok("PUT required [] -> 200, required [], Schluessel weg", st == 200 and d.get("required") == [] and kv(A) is None, (st, d, kv(A)))
    st, d = memory.remember(A, {"titel": "Wieder ohne Pflicht Notiz", "inhalt": "Nur Text"}, TA)
    ok("danach remember nur titel/inhalt wieder 201 (wie ab Werk)", st == 201 and d.get("fehlt") == ALL6, (st, d))
    gone(d["id"])
    pg("INSERT INTO user_kv (uid, k, v) VALUES (?, 'memory.required', ?)", (A, "kaputt{"))
    st, d = memory.remember(A, {"titel": "Kaputter Schluessel Notiz", "inhalt": "Nur Text"}, TA)
    ok("kaputter Schluessel memory.required -> nichts Pflicht (kein Fehler)", st == 201 and memory.binding(A)["required"] == [], (st, d))
    gone(d["id"])
    pg("DELETE FROM user_kv WHERE uid=? AND k='memory.required'", (A,))


def part_backup():
    ok("userbackup.KV_KEYS enthaelt memory.required", "memory.required" in userbackup.KV_KEYS)
    U = "mem-pf-" + secrets.token_hex(3)
    auth.create_user(U, None, U)
    try:
        tu = apitok.Tok(10 ** 9 + 2628, U, "mem", "sga_mem", apitok.SCOPES, None, None)
        new_db = api_struct.database_create(tu, {"title": "Eingespielt", "properties": PROPS})[1]["id"]
        data = {"settings": {"memory.db": "111", "memory.required": json.dumps(["art", "quatsch", "projekt"])}}
        with db.connect() as c, c:
            r1 = userbackup._import_memory(c, U, data, {111: new_db}, {new_db})
        v = pg("SELECT v FROM user_kv WHERE uid=? AND k='memory.required'", (U,))
        ok("Backup einspielen: memory.required geprueft (Unbekanntes weg, feste Reihenfolge)",
           r1 is True and v and json.loads(v[0][0]) == ["projekt", "art"], v)
        # kaputte/fremde Werte: Einspielen klappt, Schluessel faellt weg (nichts Pflicht)
        for bad in ("kaputt{", json.dumps({"art": True}), json.dumps("art"), json.dumps([{"x": 1}, None, 3]), 123, ["art"]):
            pg("DELETE FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (U,))
            data = {"settings": {"memory.db": "111", "memory.required": bad}}
            try:
                with db.connect() as c, c:
                    r2 = userbackup._import_memory(c, U, data, {111: new_db}, {new_db})
                v = pg("SELECT v FROM user_kv WHERE uid=? AND k='memory.required'", (U,))
                ok(f"Backup mit memory.required {str(bad)[:30]!r}: eingespielt, kein Schluessel", r2 is True and not v, (r2, v))
            except Exception as ex:  # noqa: BLE001
                ok(f"Backup mit memory.required {str(bad)[:30]!r}: keine Ausnahme", False, repr(ex))
    finally:
        from saga.userdata import delete_user_data
        delete_user_data(U, drop_user=True)


def main():
    for u in (A, B):
        auth.get_user(u) or auth.create_user(u, None, u)
        pg("DELETE FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (u,))
    try:
        for p in (part_default, part_settings, part_enforce, part_more_fields, part_backup):
            try:
                p()
            except Exception as ex:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                ok(f"{p.__name__}: Ausnahme {type(ex).__name__}: {ex}", False)
    finally:
        try:
            pg("DELETE FROM api_token WHERE uid IN (?, ?) AND name LIKE 'mem-%'", (A, B))
            for u in (A, B):
                pg("DELETE FROM user_kv WHERE uid=? AND k LIKE 'memory.%'", (u,))
            for k, t in (("db", TA), ("db_b", TB)):
                if S.get(k):
                    api_v1.page_delete(t, S[k])
        except Exception as ex:  # noqa: BLE001
            print("Aufraeumen:", ex)
    print(f"\nGedaechtnis-Pflichtfelder {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
