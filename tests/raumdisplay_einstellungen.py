"""Raumdisplay: Einstellungen "Meine Raumdisplays" (Bugs-DB 2958, saga/raum_einst.py, Gedaechtnis-Sperre in saga/raum_daten.py).

Prueft (HTTP gegen HK_TEST_BASE, dazu im Prozess gegen DATABASE_URL):
- Gedaechtnis nie freigebbar, auch serverseitig: eine als memory.db gebundene Datenbank, die als Aufgabenquelle taugt, fehlt
  in der Auswahl, PUT .../freigaben -> 400 raum_freigabe_ungueltig; ebenso eine fremde, mit dem Besitzer geteilte
  Gedaechtnis-Datenbank (gebunden bei dem anderen Konto), eine ungebundene mit Gedaechtnis-Spalten (Inhalt, Wichtigkeit,
  Valenz, Erregung), die Ich-Kern-Seite und eine Seite ohne Datenbank. Wird eine schon freigegebene Liste spaeter als Gedaechtnis
  gebunden, verschwindet sie sofort aus dem Zustand des Displays und Eintrag -> 403 raum_entzogen. Gewoehnliche Listen bleiben.
- Konten: GET /api/settings/raum zeigt nur die eigenen Displays; fremdes Display -> 404 bei allen Settings-Routen (Freigaben,
  Assistent, Sprache, Hoeren, PATCH, Sperren, Entsperren, Entkoppeln); in der Auswahl keine Datenbank, auf die der Besitzer
  keinen Zugriff (mehr) hat - nach Entzug steht sie unter nicht_verfuegbar und das Display sieht sie nicht.
- Gesperrtes Display: Freigaben/Assistent/Sprache bleiben les- und aenderbar (Vorbereiten), das Display selbst bekommt 403
  raum_gesperrt; Entkoppeln -> 401 raum_entkoppelt und die Settings-Routen 404.
- Sprache und Aktivierungswort (/api/settings/raum/{id}/sprache, GET /api/raum/v1/einstellungen): Standard leer, Speichern,
  ungueltige Sprache/Typen/zu lang/unbekannte Schluessel -> 400, Standard "Hey <Name>" folgt dem Assistentennamen, Name/Raum
  per PATCH (leer -> 400), ohne X-Saga 401, sgr_ -> 403 raum_scope.
- Folgemodus (3045): /api/settings/raum/{id}/folgemodus, Standard true in /zustand und /einstellungen, ungueltig 400, fremd 404.
- Bewegung reduzieren (3039): /api/settings/raum/{id}/ruhig, Standard false in /zustand und /einstellungen, ungueltig 400, fremd 404.
- Helligkeit (3054): /api/settings/raum/{id}/helligkeit, Standard aus/10/100/22:00/06:30 in /zustand und /einstellungen,
  ungueltig (Bereich, min > max, Uhrzeit, Typen, fehlende/fremde Schluessel) 400, fremd 404, kaputter Altwert -> Standard.
- Theme (3027): /api/settings/raum/{id}/theme, Standard hell in /zustand und /einstellungen, ungueltig 400, fremd 404, andere Schluessel bleiben.
- /zustand (Bugs-DB 3018): sprache (wirksam: eingestellt > Kontosprache > Anfrage, nie leer) und assistent.
- Gleichzeitiges Schreiben von Freigaben, Assistent, Sprache und Hoeren-Schalter geht nicht verloren (jsonb || in einer Anweisung).
- Aktivierungswoerter (3188): hallo mit/ohne wachwoerter/wachwort, Grenzen und Unsinn (Typen, Pfad-artige Kennungen, Anzahl,
  doppelte, kaputte Namen), Besitzer sieht Modelle in GET .../sprache (wake_word_modell), /zustand liefert wake_word.
Wegwerf-Konten rde-*, raeumt auf. Umgebung: HK_TEST_BASE, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, http.client, json, os, secrets, sys, threading, time, urllib.parse
from itsdangerous import TimestampSigner
import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-Einst-123"
A, BB, C, D = "rde-a", "rde-b", "rde-c", "rde-d"
res = []


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:400]}"), flush=True)


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None, xsaga=True):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de"}
    if xsaga:
        h["X-Saga"] = "1"
    if isinstance(who, str) and who.startswith("sgr_"):
        h["Authorization"] = "Bearer " + who
    elif who:
        h["Cookie"] = "saga=" + ck(who)
    data = None
    if body is not None or m in ("POST", "PUT", "PATCH"):
        data, h["Content-Type"] = json.dumps({} if body is None else body).encode(), "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    raw = r.read().decode("utf-8", "replace")
    c.close()
    try:
        d = json.loads(raw)
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}, raw


def code(d):
    return d.get("code") if isinstance(d, dict) else None


def mkdb(u, title, schema, parent=None):
    s, d, _ = call("POST", "/api/notes", u, dict({"kind": "database", "title": title}, **({"parent_id": parent} if parent else {})))
    assert s == 200, d
    s2, d2, _ = call("PATCH", f"/api/notes/{d['id']}", u, {"schema": schema})
    assert s2 == 200, d2
    return d["id"]


def mkrow(u, db, title, props=None):
    s, d, _ = call("POST", "/api/notes", u, {"parent_id": db, "title": title, "props": props or {}})
    assert s == 200, d
    return d["id"]


def share(owner, nid, target, role):
    from saga.core import local_ref
    s, d, _ = call("PUT", f"/api/notes/{nid}/shares", owner, {"type": "user", "target": local_ref(target), "role": role})
    assert s == 200, d


def unshare(owner, nid, target):
    from saga.core import local_ref
    s, d, _ = call("DELETE", f"/api/notes/{nid}/shares", owner, {"type": "user", "target": local_ref(target)})
    assert s == 200, d


def bind_memory(uid, db=None, core=None):
    """Gedaechtnis binden wie die Einstellungen (Zeilen in user_kv); None = Schluessel entfernen."""
    with connect() as c, c:
        for k, v in (("memory.db", db), ("memory.core", core)):
            c.execute("DELETE FROM user_kv WHERE uid=? AND k=?", (uid, k))
            if v:
                c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?,?,?)", (uid, k, str(v)))


CB = {"props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}], "views": [{"id": "a", "name": "A", "type": "table"}],
      "tasks": {"done": "ok"}}
# Gedaechtnis-Spalten (Standardnamen) plus Aufgaben-Zuordnung: taugt "zufaellig" als Aufgabenquelle
MEM = {"props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}, {"id": "in", "name": "Inhalt", "type": "text"},
                 {"id": "wi", "name": "Wichtigkeit", "type": "number"}, {"id": "va", "name": "Valenz", "type": "number"},
                 {"id": "er", "name": "Erregung", "type": "number"}],
       "views": [{"id": "a", "name": "A", "type": "table"}], "tasks": {"done": "ok"}}


def fg_put(u, did, body):
    return call("PUT", f"/api/settings/raum/{did}/freigaben", u, body)


def auswahl_ids(u, did):
    s, d, _ = call("GET", f"/api/settings/raum/{did}/freigaben", u)
    return s, {x["id"] for x in (d.get("auswahl") or {}).get("listen") or []}, d


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rde-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("note", "raum_device", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rde-%'")


def einst_of(did):
    with connect() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=?", (did,)).fetchone()
    return (r[0] if isinstance(r[0], dict) else json.loads(r[0] or "{}")) if r else None


def run():
    from saga import raum
    l_ein = mkdb(A, "Einkauf", CB)
    l_mem = mkdb(A, "Erinnerungen", CB)                 # wird als Gedaechtnis gebunden
    l_mem2 = mkdb(A, "Erinnerungen ohne Bindung", MEM)  # nur die Spalten verraten es
    l_bmem = mkdb(BB, "Gedaechtnis von B", CB)          # bei B gebunden, mit A geteilt
    l_fam = mkdb(BB, "Familie", CB)
    l_page = call("POST", "/api/notes", A, {"title": "Ich-Kern"})[1]["id"]
    mkrow(A, l_ein, "Milch")
    share(BB, l_bmem, A, "edit")
    share(BB, l_fam, A, "edit")
    sub = call("POST", "/api/notes", A, {"title": "Unterseite", "parent_id": l_page})[1]["id"]
    l_kern = mkdb(A, "Kern-Aenderungen", CB, parent=l_page)            # direkt unter der Ich-Kern-Seite
    l_tief = mkdb(A, "Tief unter dem Kern", CB, parent=sub)            # Nachfahre, nicht direktes Kind
    l_frei = mkdb(A, "Putzliste", CB)
    sub2 = call("POST", "/api/notes", A, {"title": "Spaeter gebunden"})[1]["id"]
    l_spaet = mkdb(A, "Spaeter unter Kern", CB, parent=sub2)
    bind_memory(A, db=l_mem, core=l_page)
    bind_memory(BB, db=l_bmem)
    did1, t1 = raum.anlegen(A, "Kueche", "Raum K")
    did2, t2 = raum.anlegen(A, "Flur")
    didc, tc = raum.anlegen(C, "Fremdes Display")

    # --- Gedaechtnis nie freigebbar (Frage 1) ----------------------------------------------------------------------
    s, ids, d = auswahl_ids(A, did1)
    ok(f"Auswahl: gewoehnliche Liste da, Gedaechtnis (gebunden, fremd gebunden, nur Spalten) nicht ({s}, {sorted(ids)})",
       s == 200 and {l_ein, l_fam} <= ids and not ({l_mem, l_mem2, l_bmem} & ids), d)
    for lid, name in ((l_mem, "eigene gebundene Gedaechtnis-Datenbank"), (l_bmem, "bei einem anderen Konto gebundene, geteilte"),
                      (l_mem2, "ungebundene mit Gedaechtnis-Spalten"), (l_page, "Ich-Kern-Seite (keine Datenbank)")):
        s, d, _ = fg_put(A, did1, {"listen": [lid]})
        ok(f"PUT freigaben mit {name} -> 400 raum_freigabe_ungueltig ({s}, {code(d)})", s == 400 and code(d) == "raum_freigabe_ungueltig", d)
    ok("... nichts gespeichert", einst_of(did1).get("listen") in (None, []), einst_of(did1))
    s, d, _ = fg_put(A, did1, {"listen": [l_ein, l_fam]})
    ok(f"gewoehnliche Listen (eigene und geteilte) lassen sich freigeben ({s})", s == 200 and d.get("listen") == [l_ein, l_fam], d)
    s, ids, d = auswahl_ids(A, did1)
    ok(f"unter der gebundenen Ich-Kern-Seite (Kind und Nachfahre) nicht in der Auswahl, andere Liste schon ({s}, {sorted(ids)})",
       s == 200 and not ({l_kern, l_tief} & ids) and {l_frei, l_spaet} <= ids, d)
    for lid, name in ((l_kern, "Datenbank direkt unter der Kern-Seite"), (l_tief, "Datenbank tief unter der Kern-Seite")):
        s, d, _ = fg_put(A, did1, {"listen": [lid]})
        ok(f"PUT freigaben mit {name} -> 400 ({s}, {code(d)})", s == 400 and code(d) == "raum_freigabe_ungueltig", d)
    # nachtraeglich: eine freigegebene Liste liegt unter einer Seite, die danach als Kern gebunden wird
    s, d, _ = fg_put(A, did1, {"listen": [l_spaet]})
    bind_memory(A, db=l_mem, core=sub2)
    s2, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    s3, d3, _ = call("POST", f"/api/raum/v1/liste/{l_spaet}/eintrag", t1, {"text": "x"})
    ok(f"nachtraeglich unter gebundenen Kern gelegt: weg aus dem Zustand, Eintrag 403 raum_entzogen ({s}, {s2}, {s3}, {code(d3)})",
       s == 200 and s2 == 200 and l_spaet not in {x["id"] for x in z.get("listen") or []} and s3 == 403 and code(d3) == "raum_entzogen", (z, d3))
    bind_memory(A, db=l_mem, core=l_page)
    fg_put(A, did1, {"listen": [l_ein, l_fam]})
    # schon freigegeben, danach als Gedaechtnis gebunden: sofort weg, Schreiben abgelehnt
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    vor = {x["id"] for x in z.get("listen") or []}
    bind_memory(A, db=l_ein)
    s2, z2, _ = call("GET", "/api/raum/v1/zustand", t1)
    nach = {x["id"] for x in z2.get("listen") or []}
    s3, d3, _ = call("POST", f"/api/raum/v1/liste/{l_ein}/eintrag", t1, {"text": "Brot"})
    ok(f"als Gedaechtnis gebunden: Liste verschwindet aus dem Zustand, Eintrag -> 403 raum_entzogen ({s}, {s2}, {s3}, {code(d3)})",
       s == 200 and l_ein in vor and s2 == 200 and l_ein not in nach and l_fam in nach and s3 == 403 and code(d3) == "raum_entzogen", (vor, nach, d3))
    s4, ids4, d4 = auswahl_ids(A, did1)
    ok("... und gehoert nicht mehr zur Auswahl, steht unter nicht_verfuegbar", s4 == 200 and l_ein not in ids4
       and l_ein in (d4.get("nicht_verfuegbar") or {}).get("listen", []), d4)
    bind_memory(A, db=l_mem, core=l_page)
    s5, ids5, _ = auswahl_ids(A, did1)
    ok("Bindung wieder geloest: die Liste ist wieder waehlbar", s5 == 200 and l_ein in ids5)

    # --- Konten: nur eigene Displays, Zugriff (Frage 2) --------------------------------------------------------------
    s, d, _ = call("GET", "/api/settings/raum", A)
    ok(f"GET /api/settings/raum: nur die eigenen Displays, ohne uid und Token ({s}, {[x['name'] for x in d.get('displays', [])]})",
       s == 200 and [x["name"] for x in d["displays"]] == ["Kueche", "Flur"] and d.get("darf_koppeln") is True
       and all("uid" not in x and "token_hash" not in x and "token" not in x for x in d["displays"]), d)
    s, d, _ = call("GET", "/api/settings/raum", BB)
    ok("anderes Konto sieht keins", s == 200 and d["displays"] == [], d)
    fremd = []
    for m, p, b in (("GET", "freigaben", None), ("PUT", "freigaben", {"listen": []}), ("GET", "assistent", None),
                    ("PUT", "assistent", {"name": "X"}), ("GET", "sprache", None), ("PUT", "sprache", {"sprache": "th"}),
                    ("GET", "hoeren", None), ("PUT", "hoeren", {"an": True}), ("POST", "sperren", {}), ("POST", "entsperren", {})):
        fremd.append((p, call(m, f"/api/settings/raum/{did1}/{p}", C, b)[0]))
    fremd.append(("PATCH", call("PATCH", f"/api/settings/raum/{did1}", C, {"name": "X"})[0]))
    fremd.append(("DELETE", call("DELETE", f"/api/settings/raum/{did1}", C)[0]))
    ok(f"Display eines anderen Kontos: jede Settings-Route 404 ({fremd})", all(st == 404 for _, st in fremd), fremd)
    e = einst_of(did1)
    with connect() as c:
        still = c.execute("SELECT name, gesperrt FROM raum_device WHERE id=?", (did1,)).fetchone()
    ok("... und nichts davon hat etwas veraendert", still[0] == "Kueche" and not still[1] and "sprache" not in e and e.get("assistent") != "X", (still, e))
    # Zugriff entzogen: Datenbank von B, mit A geteilt, freigegeben, dann Teilen aufgehoben
    s, d, _ = fg_put(A, did1, {"listen": [l_fam]})
    unshare(BB, l_fam, A)
    s2, ids2, d2 = auswahl_ids(A, did1)
    s3, z3, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok(f"Teilen aufgehoben: nicht mehr in der Auswahl, unter nicht_verfuegbar, Display sieht sie nicht ({s}, {s2}, {s3})",
       s == 200 and s2 == 200 and l_fam not in ids2 and l_fam in (d2.get("nicht_verfuegbar") or {}).get("listen", [])
       and s3 == 200 and l_fam not in {x["id"] for x in z3.get("listen") or []}, d2)
    s4, d4, _ = fg_put(A, did1, {"listen": [l_fam]})
    ok(f"... und erneut freigeben geht nicht (400) ({s4})", s4 == 400 and code(d4) == "raum_freigabe_ungueltig", d4)
    s5, d5, _ = fg_put(A, did1, {"listen": []})
    ok("Speichern entfernt die nicht mehr verfuegbare Freigabe", s5 == 200 and d5.get("listen") == [] and d5["nicht_verfuegbar"]["listen"] == [], d5)

    # --- Sprache, Aktivierungswort, Name/Raum ---------------------------------------------------------------------------
    s, d, _ = call("GET", f"/api/settings/raum/{did1}/sprache", A)
    ok(f"sprache GET: Standard leer, Standard-Aktivierungswort 'Hey Saga' ({s}, {d})",
       s == 200 and d.get("sprache") == "" and d.get("wake_word") == "" and d.get("wake_word_standard") == "Hey Saga"
       and "th" in d.get("sprachen", []), d)
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/assistent", A, {"name": "Marin", "tonfall": "locker"})
    s2, d2, _ = call("PUT", f"/api/settings/raum/{did1}/sprache", A, {"sprache": "th", "wake_word": "  Hey   Marin  "})
    ok(f"sprache PUT speichert, Leerraum bereinigt, Standard folgt dem Namen ({s}, {s2})",
       s == 200 and s2 == 200 and d2.get("sprache") == "th" and d2.get("wake_word") == "Hey Marin" and d2.get("wake_word_standard") == "Hey Marin", d2)
    e = einst_of(did1)
    ok("... assistent/tonfall bleiben daneben erhalten", e.get("assistent") == "Marin" and e.get("tonfall") == "locker" and e.get("sprache") == "th", e)
    s, d, _ = call("GET", "/api/raum/v1/einstellungen", t1)
    ok(f"Display: GET /api/raum/v1/einstellungen ({s}, {d})",
       s == 200 and d == {"assistent": "Marin", "wake_word": "Hey Marin", "wake_word_standard": "Hey Marin", "sprache": "th", "theme": "hell", "folgemodus": True, "ruhig": False, "ducking": True, "ducking_pause": True,
                       "helligkeit": {"an": False, "min": 10, "max": 100, "nacht_von": "22:00", "nacht_bis": "06:30"}}, d)
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok(f"Display: /zustand liefert sprache und assistent (3018) ({s}, {z.get('sprache')}, {z.get('assistent')})",
       s == 200 and z.get("sprache") == "th" and z.get("assistent") == "Marin" and "listen" in z and "termine" in z, z)
    # --- Theme (3027) ---------------------------------------------------------------------------------------------------
    ok(f"/zustand: theme Standard hell ({z.get('theme')})", z.get("theme") == "hell", z)
    s, d, _ = call("GET", f"/api/settings/raum/{did1}/theme", A)
    ok(f"theme GET: Standard hell, Liste ({s}, {d})", s == 200 and d == {"theme": "hell", "themes": ["hell", "dunkel", "saga", "sayuri", "pergament"]}, d)
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "sayuri"})
    e = einst_of(did1)
    ok(f"theme PUT gueltig speichert, sprache/assistent/tonfall bleiben ({s}, {d})",
       s == 200 and d.get("theme") == "sayuri" and e.get("theme") == "sayuri" and e.get("sprache") == "th" and e.get("assistent") == "Marin"
       and e.get("tonfall") == "locker" and e.get("wake_word") == "Hey Marin", e)
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    s2, d2, _ = call("GET", "/api/raum/v1/einstellungen", t1)
    ok(f"/zustand und /einstellungen liefern theme sayuri ({s}, {s2})", z.get("theme") == "sayuri" and d2.get("theme") == "sayuri", (z, d2))
    call("PUT", f"/api/settings/raum/{did1}/sprache", A, {"sprache": "de"})
    ok("Sprache speichern laesst theme stehen", einst_of(did1).get("theme") == "sayuri", einst_of(did1))
    bt = [call("PUT", f"/api/settings/raum/{did1}/theme", A, b)[0] for b in ({"theme": "neon"}, {"theme": 5}, {"theme": "hell", "x": 1}, {}, {"theme": ""})]
    ok(f"theme PUT ungueltig -> 400, Wert bleibt ({bt})", bt == [400] * 5 and einst_of(did1).get("theme") == "sayuri", bt)
    s, _, _ = call("GET", f"/api/settings/raum/{did1}/theme", BB)
    s2, _, _ = call("PUT", f"/api/settings/raum/{did1}/theme", BB, {"theme": "dunkel"})
    s3, _, _ = call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "x"}, xsaga=False)
    ok(f"fremdes Display 404, ohne X-Saga 401 ({s}, {s2}, {s3}), Wert unveraendert", s == 404 and s2 == 404 and s3 == 401 and einst_of(did1).get("theme") == "sayuri")
    call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "hell"})
    # --- Folgemodus (3045) ----------------------------------------------------------------------------------------------
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok(f"/zustand: folgemodus Standard true ({z.get('folgemodus')})", z.get("folgemodus") is True, z)
    s, d, _ = call("GET", f"/api/settings/raum/{did1}/folgemodus", A)
    ok(f"folgemodus GET: Standard true ({s}, {d})", s == 200 and d == {"folgemodus": True}, d)
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/folgemodus", A, {"folgemodus": False})
    e = einst_of(did1)
    ok(f"folgemodus PUT false speichert, andere Schluessel bleiben ({s}, {d})",
       s == 200 and d == {"folgemodus": False} and e.get("folgemodus") is False and e.get("theme") == "hell" and e.get("sprache") == "de"
       and e.get("assistent") == "Marin" and e.get("wake_word") == "Hey Marin", e)
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    s2, d2, _ = call("GET", "/api/raum/v1/einstellungen", t1)
    ok(f"/zustand und /einstellungen liefern folgemodus false ({s}, {s2})", z.get("folgemodus") is False and d2.get("folgemodus") is False, (z, d2))
    call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "dunkel"})
    call("PUT", f"/api/settings/raum/{did1}/sprache", A, {"sprache": "de"})
    ok("theme/sprache speichern laesst folgemodus stehen", einst_of(did1).get("folgemodus") is False, einst_of(did1))
    call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "hell"})
    bt = [call("PUT", f"/api/settings/raum/{did1}/folgemodus", A, b)[0] for b in ({"folgemodus": "ja"}, {"folgemodus": 1}, {"folgemodus": None}, {"folgemodus": True, "x": 1}, {})]
    ok(f"folgemodus PUT ungueltig -> 400, Wert bleibt ({bt})", bt == [400] * 5 and einst_of(did1).get("folgemodus") is False, bt)
    s, _, _ = call("GET", f"/api/settings/raum/{did1}/folgemodus", BB)
    s2, _, _ = call("PUT", f"/api/settings/raum/{did1}/folgemodus", BB, {"folgemodus": True})
    s3, _, _ = call("PUT", f"/api/settings/raum/{did1}/folgemodus", A, {"folgemodus": True}, xsaga=False)
    ok(f"folgemodus: fremdes Display 404, ohne X-Saga 401 ({s}, {s2}, {s3}), Wert unveraendert", s == 404 and s2 == 404 and s3 == 401 and einst_of(did1).get("folgemodus") is False)
    s, _, _ = call("PUT", f"/api/settings/raum/{did1}/folgemodus", A, {"folgemodus": True})
    ok("folgemodus wieder an", s == 200 and einst_of(did1).get("folgemodus") is True)
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok("/zustand: folgemodus wieder true", z.get("folgemodus") is True, z)
    # --- Bewegung reduzieren (3039) -------------------------------------------------------------------------------------
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok(f"/zustand: ruhig Standard false ({z.get('ruhig')})", z.get("ruhig") is False, z)
    s, d, _ = call("GET", f"/api/settings/raum/{did1}/ruhig", A)
    ok(f"ruhig GET: Standard false ({s}, {d})", s == 200 and d == {"ruhig": False}, d)
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/ruhig", A, {"ruhig": True})
    e = einst_of(did1)
    ok(f"ruhig PUT true speichert, andere Schluessel bleiben ({s}, {d})",
       s == 200 and d == {"ruhig": True} and e.get("ruhig") is True and e.get("theme") == "hell" and e.get("sprache") == "de"
       and e.get("assistent") == "Marin" and e.get("folgemodus") is True, e)
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    s2, d2, _ = call("GET", "/api/raum/v1/einstellungen", t1)
    ok(f"/zustand und /einstellungen liefern ruhig true ({s}, {s2})", z.get("ruhig") is True and d2.get("ruhig") is True, (z, d2))
    call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "sayuri"})
    call("PUT", f"/api/settings/raum/{did1}/folgemodus", A, {"folgemodus": False})
    ok("theme/folgemodus speichern laesst ruhig stehen", einst_of(did1).get("ruhig") is True, einst_of(did1))
    call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "hell"})
    call("PUT", f"/api/settings/raum/{did1}/folgemodus", A, {"folgemodus": True})
    bt = [call("PUT", f"/api/settings/raum/{did1}/ruhig", A, b)[0] for b in ({"ruhig": "ja"}, {"ruhig": 1}, {"ruhig": None}, {"ruhig": True, "x": 1}, {})]
    ok(f"ruhig PUT ungueltig -> 400, Wert bleibt ({bt})", bt == [400] * 5 and einst_of(did1).get("ruhig") is True, bt)
    s, _, _ = call("GET", f"/api/settings/raum/{did1}/ruhig", BB)
    s2, _, _ = call("PUT", f"/api/settings/raum/{did1}/ruhig", BB, {"ruhig": False})
    s3, _, _ = call("PUT", f"/api/settings/raum/{did1}/ruhig", A, {"ruhig": False}, xsaga=False)
    ok(f"ruhig: fremdes Display 404, ohne X-Saga 401 ({s}, {s2}, {s3}), Wert unveraendert", s == 404 and s2 == 404 and s3 == 401 and einst_of(did1).get("ruhig") is True)
    s, _, _ = call("PUT", f"/api/settings/raum/{did1}/ruhig", A, {"ruhig": False})
    s2, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok("ruhig wieder aus, /zustand false", s == 200 and einst_of(did1).get("ruhig") is False and z.get("ruhig") is False, z)
    # --- Helligkeit (3054) ----------------------------------------------------------------------------------------------
    HS = {"an": False, "min": 10, "max": 100, "nacht_von": "22:00", "nacht_bis": "06:30"}
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok(f"/zustand: helligkeit Standard ({z.get('helligkeit')})", z.get("helligkeit") == HS, z)
    s, d, _ = call("GET", f"/api/settings/raum/{did1}/helligkeit", A)
    ok(f"helligkeit GET: Standard ({s}, {d})", s == 200 and d == HS, d)
    HN = {"an": True, "min": 5, "max": 80, "nacht_von": "23:30", "nacht_bis": "05:45"}
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/helligkeit", A, HN)
    e = einst_of(did1)
    ok(f"helligkeit PUT speichert, andere Schluessel bleiben ({s}, {d})",
       s == 200 and d == HN and e.get("helligkeit") == HN and e.get("theme") == "hell" and e.get("assistent") == "Marin"
       and e.get("ruhig") is False and e.get("folgemodus") is True, e)
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    s2, d2, _ = call("GET", "/api/raum/v1/einstellungen", t1)
    ok(f"/zustand und /einstellungen liefern helligkeit ({s}, {s2})", z.get("helligkeit") == HN and d2.get("helligkeit") == HN, (z, d2))
    call("PUT", f"/api/settings/raum/{did1}/ruhig", A, {"ruhig": True})
    call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "sayuri"})
    ok("ruhig/theme speichern laesst helligkeit stehen", einst_of(did1).get("helligkeit") == HN, einst_of(did1))
    call("PUT", f"/api/settings/raum/{did1}/ruhig", A, {"ruhig": False})
    call("PUT", f"/api/settings/raum/{did1}/theme", A, {"theme": "hell"})
    hb = [dict(HN, an="ja"), dict(HN, min=0), dict(HN, max=101), dict(HN, min=90, max=80), dict(HN, min=5.5), dict(HN, max=True),
          dict(HN, nacht_von="24:00"), dict(HN, nacht_bis="7:00"), dict(HN, nacht_von=None), dict(HN, x=1),
          {k: v for k, v in HN.items() if k != "nacht_bis"}, {}]
    bt = [call("PUT", f"/api/settings/raum/{did1}/helligkeit", A, b)[0] for b in hb]
    ok(f"helligkeit PUT ungueltig -> 400, Wert bleibt ({bt})", bt == [400] * len(hb) and einst_of(did1).get("helligkeit") == HN, bt)
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/helligkeit", A, dict(HN, min=80, max=80))
    ok(f"helligkeit min == max erlaubt ({s})", s == 200 and d["min"] == d["max"] == 80, d)
    s, _, _ = call("GET", f"/api/settings/raum/{did1}/helligkeit", BB)
    s2, _, _ = call("PUT", f"/api/settings/raum/{did1}/helligkeit", BB, HS)
    s3, _, _ = call("PUT", f"/api/settings/raum/{did1}/helligkeit", A, HS, xsaga=False)
    ok(f"helligkeit: fremdes Display 404, ohne X-Saga 401 ({s}, {s2}, {s3}), Wert unveraendert",
       s == 404 and s2 == 404 and s3 == 401 and einst_of(did1).get("helligkeit")["an"] is True)
    with connect() as c, c:                                                  # kaputter Altwert (von Hand/aelterer Stand)
        c.execute("UPDATE raum_device SET einstellungen = einstellungen || ?::jsonb WHERE id=?",
                  (json.dumps({"helligkeit": {"an": 1, "min": 70, "max": 40, "nacht_von": "25:00", "nacht_bis": "06:00"}}), did1))
    s, d, _ = call("GET", f"/api/settings/raum/{did1}/helligkeit", A)
    s2, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok(f"kaputter Altwert -> gueltige Werte ({d})", d == {"an": False, "min": 40, "max": 40, "nacht_von": "22:00", "nacht_bis": "06:00"}
       and z.get("helligkeit") == d, (d, z.get("helligkeit")))
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/helligkeit", A, HS)
    ok("helligkeit wieder Standard", s == 200 and einst_of(did1).get("helligkeit") == HS)
    bad = [("Sprache unbekannt", {"sprache": "fr"}), ("kein String", {"sprache": 5}), ("Wake Word zu lang", {"wake_word": "x" * 41}),
           ("unbekannter Schluessel", {"sprache": "de", "foo": "x"}), ("leer", {})]
    st = [(n, call("PUT", f"/api/settings/raum/{did1}/sprache", A, b)[0]) for n, b in bad]
    ok(f"ungueltige Angaben -> 400 ({st})", all(x == 400 for _, x in st), st)
    s, d, _ = call("PUT", f"/api/settings/raum/{did1}/sprache", A, {"sprache": "", "wake_word": ""})
    ok("leer = automatisch / Standard", s == 200 and d.get("sprache") == "" and d.get("wake_word") == "", d)
    # automatisch: wirksame Sprache = Sprache des Besitzerkontos (wie der Sprach-Endpunkt), ohne Kontosprache die der Anfrage
    s, z, _ = call("GET", "/api/raum/v1/zustand", t1)
    ok(f"/zustand bei automatisch: konkrete Sprache, nie leer ({s}, {z.get('sprache')})", s == 200 and z.get("sprache") == "de", z)
    with connect() as c, c:
        c.execute("INSERT INTO user_kv (uid, k, v) VALUES (?, 'lang', 'es')", (D,))
    didd, td = raum.anlegen(D, "Wohnzimmer")
    s, z, _ = call("GET", "/api/raum/v1/zustand", td)
    ok(f"/zustand bei automatisch: Sprache des Besitzerkontos (es), Standardname Saga ({s}, {z.get('sprache')}, {z.get('assistent')})",
       s == 200 and z.get("sprache") == "es" and z.get("assistent") == "Saga", z)
    call("PUT", f"/api/settings/raum/{didd}/sprache", D, {"sprache": "ru"})
    s, z, _ = call("GET", "/api/raum/v1/zustand", td)
    ok(f"/zustand: eingestellte Sprache geht vor der Kontosprache, sofort beim naechsten Abruf ({s}, {z.get('sprache')})",
       s == 200 and z.get("sprache") == "ru", z)
    s, _, _ = call("PUT", f"/api/settings/raum/{did1}/sprache", A, {"sprache": "th"}, xsaga=False)
    s2, d2, _ = call("GET", f"/api/settings/raum/{did1}/sprache", t1)
    s3, d3, _ = call("PUT", f"/api/settings/raum/{did1}/sprache", t1, {"sprache": "de"})
    ok(f"ohne X-Saga 401, sgr_ an der Settings-Route 403 raum_scope ({s}, {s2}, {s3})",
       s == 401 and s2 == 403 and s3 == 403 and code(d2) == code(d3) == raum.CODE_SCOPE, (d2, d3))
    s, d, _ = call("PATCH", f"/api/settings/raum/{did1}", A, {"name": "Kueche oben", "raum": "Erdgeschoss"})
    s2, d2, _ = call("PATCH", f"/api/settings/raum/{did1}", A, {"name": "  "})
    s3, d3, _ = call("PATCH", f"/api/settings/raum/{did1}", A, {"name": "N" * 100})
    ok(f"PATCH Name/Raum: speichert, leerer Name = der Raum (3056), zu langer Name gekuerzt ({s}, {s2}, {s3})",
       s == 200 and d.get("name") == "Kueche oben" and d.get("raum") == "Erdgeschoss" and s2 == 200 and d2.get("name") == "Erdgeschoss" and s3 == 200 and len(d3.get("name", "")) == 60, (d, d3))
    call("PATCH", f"/api/settings/raum/{did1}", A, {"name": "Kueche", "raum": "Raum K"})

    # --- gesperrtes Display (Frage 3) ----------------------------------------------------------------------------------
    s, _, _ = call("POST", f"/api/settings/raum/{did2}/sperren", A, {})
    s2, d2, _ = call("GET", f"/api/settings/raum/{did2}/freigaben", A)
    s3, d3, _ = fg_put(A, did2, {"listen": [l_ein]})
    s4, d4, _ = call("PUT", f"/api/settings/raum/{did2}/sprache", A, {"sprache": "de"})
    s5, d5, _ = call("GET", "/api/raum/v1/zustand", t2)
    s6, d6, _ = call("GET", "/api/settings/raum", A)
    ok(f"gesperrt: Freigaben/Sprache les- und aenderbar ({s2}, {s3}, {s4}), Display selbst 403 raum_gesperrt ({s5}), Status gesperrt",
       s == 200 and s2 == 200 and s3 == 200 and d3.get("listen") == [l_ein] and s4 == 200 and s5 == 403 and code(d5) == raum.CODE_GESPERRT
       and [x["gesperrt"] for x in d6["displays"] if x["id"] == did2] == [True], (d3, d5, d6))
    s, _, _ = call("POST", f"/api/settings/raum/{did2}/entsperren", A, {})
    s2, d2, _ = call("GET", "/api/raum/v1/zustand", t2)
    ok(f"entsperrt: Display geht wieder, Freigabe unveraendert ({s}, {s2})", s == 200 and s2 == 200 and l_ein in {x["id"] for x in d2.get("listen") or []}, d2)
    s, _, _ = call("DELETE", f"/api/settings/raum/{did2}", A)
    s2, d2, _ = call("GET", "/api/raum/v1/zustand", t2)
    s3, _, _ = call("GET", f"/api/settings/raum/{did2}/freigaben", A)
    ok(f"entkoppelt: Display 401 raum_entkoppelt, Settings 404 ({s}, {s2}, {s3})", s == 200 and s2 == 401 and code(d2) == raum.CODE_ENTKOPPELT and s3 == 404, d2)

    # --- gleichzeitiges Schreiben (Frage 4) -------------------------------------------------------------------------------
    s, _, _ = fg_put(A, did1, {"listen": [], "kalender": []})
    errs = []
    N = 25

    def w_fg():
        for i in range(N):
            r = fg_put(A, did1, {"listen": [l_ein] if i % 2 == 0 else []})
            if r[0] != 200:
                errs.append(("freigaben", r[0]))

    def w_as():
        for i in range(N):
            r = call("PUT", f"/api/settings/raum/{did1}/assistent", A, {"name": f"Name{i}", "tonfall": f"Ton{i}"})
            if r[0] != 200:
                errs.append(("assistent", r[0]))

    def w_sp():
        for i in range(N):
            r = call("PUT", f"/api/settings/raum/{did1}/sprache", A, {"sprache": "th" if i % 2 else "de", "wake_word": f"Hey W{i}"})
            if r[0] != 200:
                errs.append(("sprache", r[0]))

    def w_ho():
        for i in range(N):
            r = call("PUT", f"/api/settings/raum/{did1}/hoeren", A, {"an": i % 2 == 0})
            if r[0] != 200:
                errs.append(("hoeren", r[0]))
    ths = [threading.Thread(target=f) for f in (w_fg, w_as, w_sp, w_ho)]
    for th in ths:
        th.start()
    for th in ths:
        th.join()
    e = einst_of(did1)
    last = N - 1                               # i = 24: gerade -> freigaben [l_ein], hoeren an; sprache de (24 % 2 == 0)
    ok(f"4 Schreiber gleichzeitig ({N} Runden): keine Fehler, kein Schluessel ueberschrieben ({errs}, {sorted(e)})",
       not errs and e.get("listen") == [l_ein] and e.get("assistent") == f"Name{last}" and e.get("tonfall") == f"Ton{last}"
       and e.get("sprache") == "de" and e.get("wake_word") == f"Hey W{last}" and e.get("whisper_rueckfall") is True, e)


def wachwoerter():
    """3188: hallo meldet die Wake-Word-Modelle des Displays, Saga speichert sie je Display (einstellungen.wach), GET .../sprache
    zeigt sie dem Besitzer, /zustand liefert wake_word. Alte Displays (ohne Felder) und Unsinn aendern nichts."""
    from saga import raum
    did, tok = raum.anlegen(A, "Wach", "Raum W")
    jarvis = [{"id": "hey_jarvis", "name": "Hey Jarvis"}]
    s, d, _ = call("GET", f"/api/settings/raum/{did}/sprache", A)
    s2, z, _ = call("GET", "/api/raum/v1/zustand", tok)
    ok(f"3188 neues Display: keine Modelle, /zustand wake_word leer ({s}, {s2}, {d.get('wachwoerter')}, {z.get('wake_word')!r})",
       s == 200 and s2 == 200 and d.get("wachwoerter") == [] and d.get("wachwort_aktiv") == "" and d.get("wake_word_modell") == ""
       and z.get("wake_word") == "", (d, z.get("wake_word")))
    s, d, _ = call("POST", "/api/raum/v1/hallo", tok, {"app_version": "0.9.0"})
    ok(f"3188 hallo ohne Felder (alte App): 200, nichts gespeichert ({s})", s == 200 and "wach" not in einst_of(did)
       and set(d) == {"name", "raum", "besitzer_name", "uid"}, (d, einst_of(did)))
    call("PUT", f"/api/settings/raum/{did}/sprache", A, {"wake_word": "Hey Saga"})
    call("PUT", f"/api/settings/raum/{did}/assistent", A, {"name": "Wachname"})
    s, d, _ = call("POST", "/api/raum/v1/hallo", tok, {"app_version": "0.9.1", "wachwoerter": jarvis, "wachwort": "hey_jarvis"})
    e = einst_of(did)
    ok(f"3188 hallo mit Modellen: 200, gespeichert, Antwort unveraendert, andere Schluessel bleiben ({s}, {e.get('wach')})",
       s == 200 and set(d) == {"name", "raum", "besitzer_name", "uid"} and e.get("wach") == {"modelle": jarvis, "aktiv": "hey_jarvis"}
       and e.get("wake_word") == "Hey Saga" and e.get("assistent") == "Wachname", e)
    s, d, _ = call("GET", f"/api/settings/raum/{did}/sprache", A)
    s2, z, _ = call("GET", "/api/raum/v1/zustand", tok)
    ok(f"3188 Besitzer sieht Modelle; 'Hey Saga' ohne Modell; /zustand liefert wake_word ({d.get('wachwoerter')}, {z.get('wake_word')!r})",
       s == 200 and d.get("wachwoerter") == jarvis and d.get("wachwort_aktiv") == "hey_jarvis" and d.get("wake_word") == "Hey Saga"
       and d.get("wake_word_modell") == "" and s2 == 200 and z.get("wake_word") == "Hey Saga", (d, z.get("wake_word")))
    for wert, modell in (("Hey Jarvis", "hey_jarvis"), (" HEY-jarvis ", "hey_jarvis"), ("hey_jarvis", "hey_jarvis"), ("Hey Jarvis 2", ""), ("", "")):
        call("PUT", f"/api/settings/raum/{did}/sprache", A, {"wake_word": wert})
        s, d, _ = call("GET", f"/api/settings/raum/{did}/sprache", A)
        s2, z, _ = call("GET", "/api/raum/v1/zustand", tok)
        ok(f"3188 wake_word {wert!r} -> Modell {modell!r}, /zustand {z.get('wake_word')!r}",
           d.get("wake_word_modell") == modell and z.get("wake_word") == " ".join(wert.split()), (d, z.get("wake_word")))
    vorher = einst_of(did)["wach"]
    unsinn = [("Liste als Text", {"wachwoerter": "hey_jarvis", "wachwort": "hey_jarvis"}), ("Liste als Objekt", {"wachwoerter": {"id": "x"}}),
              ("leere Liste", {"wachwoerter": [], "wachwort": ""}), ("null", {"wachwoerter": None}),
              ("nur kaputte Eintraege", {"wachwoerter": [{"id": "../etc/passwd"}, {"id": "wach/hey.onnx"}, {"id": "Hey_Jarvis"}, {"id": 5},
                                                         {"id": "a" * 41}, {"id": ""}, {"id": "hey__x"}, {"id": "_x"}, "hey_jarvis", None, [1]]}),
              ("nur wachwort", {"wachwort": "hey_jarvis"})]
    st = []
    for n, b in unsinn:
        s, d, _ = call("POST", "/api/raum/v1/hallo", tok, dict(b, app_version="0.9.1"))
        st.append((n, s, einst_of(did).get("wach") == vorher))
    s, d, _ = call("POST", "/api/raum/v1/hallo", tok, ["kein", "Objekt"])
    st.append(("Body als Liste", s, einst_of(did).get("wach") == vorher))
    ok(f"3188 Unsinn in hallo: immer 200, gespeicherter Stand bleibt ({st})", all(x[1] == 200 and x[2] for x in st), st)
    gemischt = [{"id": "../etc/passwd", "name": "Pfad"}, {"id": "hey_saga", "name": "<b>Hey</b> Saga"}, {"id": "hey_saga", "name": "Doppelt"},
                {"id": "alexa", "name": "Alexa"}, {"id": "computer", "name": "x" * 61}, {"id": "ok_2", "name": 7}, {"id": "c:\\x"}]
    s, d, _ = call("POST", "/api/raum/v1/hallo", tok, {"wachwoerter": gemischt, "wachwort": "../etc/passwd"})
    w = einst_of(did).get("wach")
    ok(f"3188 gemischt: nur gueltige Kennungen, doppelte weg, kaputter Name aus der Kennung, unbekanntes wachwort -> '' ({w})",
       s == 200 and w == {"modelle": [{"id": "hey_saga", "name": "Hey Saga"}, {"id": "alexa", "name": "Alexa"},
                                       {"id": "computer", "name": "Computer"}, {"id": "ok_2", "name": "Ok 2"}], "aktiv": ""}, w)
    viele = [{"id": f"wort_{i}", "name": f"Wort {i}"} for i in range(30)]
    s, d, _ = call("POST", "/api/raum/v1/hallo", tok, {"wachwoerter": viele, "wachwort": "wort_25"})
    w = einst_of(did).get("wach")
    ok(f"3188 Anzahl begrenzt: hoechstens {raum.WACH_MAX}, wachwort ausserhalb -> '' ({len(w['modelle'])}, {w['aktiv']!r})",
       s == 200 and [m["id"] for m in w["modelle"]] == [f"wort_{i}" for i in range(raum.WACH_MAX)] and w["aktiv"] == "", w)
    s, d, _ = call("PUT", f"/api/settings/raum/{did}/sprache", A, {"wach": "x"})
    s2, d2, _ = call("PUT", f"/api/settings/raum/{did}/sprache", A, {"wake_word": "Hey Jarvis", "wach": {"modelle": [], "aktiv": ""}})
    ok(f"3188 Besitzer kann die Modelle nicht setzen (400) ({s}, {s2})", s == 400 and s2 == 400 and einst_of(did)["wach"] == w)
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = einstellungen || ?::jsonb WHERE id=?",
                  (json.dumps({"wach": {"modelle": "kaputt", "aktiv": 5}}), did))
    s, d, _ = call("GET", f"/api/settings/raum/{did}/sprache", A)
    s2, z, _ = call("GET", "/api/raum/v1/zustand", tok)
    ok(f"3188 kaputter Altwert -> keine Modelle, kein Fehler ({s}, {s2}, {d.get('wachwoerter')})",
       s == 200 and s2 == 200 and d.get("wachwoerter") == [] and d.get("wachwort_aktiv") == "", d)
    s, d, _ = call("POST", "/api/raum/v1/hallo", tok, {"wachwoerter": jarvis, "wachwort": "hey_jarvis"})
    ok("3188 naechstes hallo ersetzt den kaputten Wert", s == 200 and einst_of(did).get("wach") == {"modelle": jarvis, "aktiv": "hey_jarvis"})
    s, d, _ = call("POST", "/api/raum/v1/hallo", None, {"wachwoerter": jarvis})
    ok(f"3188 hallo ohne Token -> 401 ({s})", s == 401)


def main():
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    keep_share = auth.settings(fresh=True).get("share_enabled")
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    auth.save_setting("share_enabled", True)
    for u, n in ((A, "Raum Einst A"), (BB, "Raum Einst B"), (C, "Raum Einst C"), (D, "Raum Einst D")):
        auth.create_user(u, PW, n)
    time.sleep(5.6)                              # Einstellungen sind 5 s zwischengespeichert
    try:
        run()
        wachwoerter()
    finally:
        cleanup()
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))
        if keep_share is not None:
            auth.save_setting("share_enabled", keep_share)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY-EINSTELLUNGEN {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
