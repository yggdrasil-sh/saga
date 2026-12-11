"""Raumdisplay: Hoerfehler auf der Einkaufsliste abfangen (Bugs-DB 3109, saga/raum_woerter.py, saga/raum_ki.py, Attrappe
tests/fakeanthropic.py). Den Whisper-Hinweis (Feld prompt) prueft tests/raumdisplay_hoeren.py.

Prueft:
- Wortliste (im Prozess): "Spürmittel" unbekannt, "Spülmittel", "Milch", "Geschirrspülmittel", "dish soap", Plurale und
  Mengen bekannt; typische Misshoerer unbekannt; Woerter fuer den Whisper-Hinweis sind selbst bekannt; es/ru/th: nicht
  geprueft. Anteil typischer Einkaufswoerter, die schnell bleiben (Wocheneinkauf: Pflicht 95 %, Zahl im Bericht).
- Mit Schluessel (Attrappe): "Setz Spürmittel auf die Einkaufsliste" geht an die KI (System-Prompt mit Hinweis auf
  Hoerfehler), die "Spülmittel" eintraegt - "Spürmittel" landet nicht auf der Liste. Bekannte Woerter bleiben im Schnellweg
  ohne Modellaufruf (Milch, Geschirrspülmittel, Dish Soap), ebenso ein unbekanntes Wort, das schon in der Liste steht
  (offen, abgehakt; Checklisten-Seite samt Ablage "Aus ... entfernt"). Geloeschte Zeilen zaehlen nicht. Ein unbekanntes
  Wort unter mehreren -> der ganze Satz an die KI. Englischer Satz (sprache en): wie bisher an die KI.
- Ohne erreichbare KI (kein Schluessel, Tageskontingent leer): Eintrag wie vor 3109 ungeprueft im Schnellweg, keine
  Kontingent-Einheit, kein Modellaufruf.
Aufruf (Testumgebung): tools/testumgebung/umgebung.sh lauf server <slot> raumdisplay_hoerfehler.py
Wegwerf-Konten hf-*; raeumt auf, stellt die Einstellung raum wieder her."""
import base64
import http.client
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.parse

from itsdangerous import TimestampSigner

import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
HOST = urllib.parse.urlparse(os.environ["BASE_URL"]).netloc
S = TimestampSigner(os.environ["SESSION_SECRET"])
FAKE_URL = os.environ.get("SAGA_RAUM_KI_TEST_URL", "http://127.0.0.1:18298")
FP = urllib.parse.urlparse(FAKE_URL)
KEY = "sk-ant-hoerfehler-" + secrets.token_hex(8)
PW = "Hoer-Fehler-123"
A = "hf-anna"
USERS = (A,)
HERE = os.path.dirname(os.path.abspath(__file__))
res = []

# Wocheneinkauf, wie er auf echten Zetteln steht (haeufige Dinge mehrfach) - Massstab fuer "der Grossteil bleibt schnell"
WOCHE = """Milch Milch Milch Brot Brot Butter Eier Eier Käse Joghurt Joghurt Quark Bananen Bananen Äpfel Äpfel Tomaten Gurke
Paprika Zwiebeln Kartoffeln Karotten Salat Nudeln Reis Kaffee Kaffee Klopapier Spülmittel Waschmittel Toast Wurst
Aufschnitt Hackfleisch Hähnchen Sahne Mehl Zucker Haferflocken Müsli Marmelade Honig Nutella Saft Wasser Wasser Bier
Wein Chips Schokolade Kekse Pizza Tiefkühlgemüse Erbsen Mais Thunfisch Tomatensoße Pesto Ketchup Senf Mayo Öl Essig
Salz Pfeffer Brötchen Brötchen Croissants Frischkäse Mozzarella Parmesan Feta Zucchini Brokkoli Champignons Knoblauch
Zitronen Orangen Trauben Erdbeeren Blaubeeren Avocado Ingwer Petersilie Basilikum Tee Kakao Cola Limo Eistee
Küchenrolle Taschentücher Müllbeutel Zahnpasta Duschgel Shampoo Deo Spülmaschinentabs Weichspüler Alufolie
Backpapier Katzenfutter Hundefutter Batterien Kerzen Würstchen Lachs Fischstäbchen Pommes Eis Pudding Kartoffelchips
Haferdrink Hafermilch Sojajoghurt Tofu Linsen Kichererbsen Gemüsebrühe Couscous Oliven Rucola Spinat Lauch Sellerie
Kohlrabi Blumenkohl Süßkartoffeln Mango Ananas Kiwi Birnen Pflaumen Melone Walnüsse Mandeln Rosinen Datteln""".split()
# Seltenere Waren (Feinkost, Drogerie): hier darf mehr an die KI gehen - nur gemessen, nicht Pflicht
SELTEN = """Vollmilch Magerquark Naturjoghurt Fruchtjoghurt Sauerrahm Bergkäse Reibekäse Kochschinken Putenschnitzel
Rinderhackfleisch Frikadellen Leberkäse Mettwurst Räucherlachs Garnelen Chinakohl Spitzkohl Pastinaken Steckrübe
Zitronengras Peperoni Kapern Gewürzgurken Apfelmus Mirabellen Physalis Papaya Cranberries Pinienkerne Kürbiskerne
Dinkelflocken Basmatireis Milchreis Bandnudeln Makkaroni Glasnudeln Roggenmehl Paniermehl Trockenhefe Backkakao Marzipan
Gelierzucker Süßstoff Kondensmilch Filterkaffee Kräutertee Kamillentee Tomatensaft Smoothie Malzbier Weizenbier Glühwein
Spülmaschinensalz Geschirrtücher Spüllappen Mikrofasertuch Fensterreiniger Backofenreiniger Kalkreiniger Bodenreiniger
Staubsaugerbeutel Biomüllbeutel Handseife Gesichtscreme Lippenpflege Rasiergel Deospray Babyöl Schnuller Hundeleckerli
Blumendünger Aftershave Zahnzwischenraumbürsten Grillanzünder Kokosmilch Mandelmilch Feldsalat Rosenkohl Maultaschen""".split()
# Typische Misshoerer: muessen an die KI (die echten Woerter daneben bleiben schnell)
FEHL = """Spürmittel Spielmittel Klopapir Wachmittel Mutter Milsch Quack Weichspieler Duschgeld Brötschen Bananne Kartofeln
Spühlmittel Spürmittl Durst Mittel Theme Sayuri Licht Timer""".split()


def ok(n, c, info=None):
    res.append(bool(c))
    print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:600]}"), flush=True)


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None, lang="de"):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=90)
    h = {"Host": HOST, "Accept-Language": lang}
    if isinstance(who, str) and who.startswith("sgr_"):
        h["Authorization"] = "Bearer " + who
    elif who:
        h["Cookie"] = "saga=" + ck(who)
        h["X-Saga"] = "1"
    data = None
    if body is not None or m in ("POST", "PUT", "PATCH"):
        data = json.dumps({} if body is None else body).encode()
        h["Content-Type"] = "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    txt = r.read().decode("utf-8", "replace")
    c.close()
    try:
        d = json.loads(txt)
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}


def sprich(tok, text, sprache=None):
    b = {"text": text}
    if sprache is not None:
        b["sprache"] = sprache
    return call("POST", "/api/raum/v1/sprache", tok, b)


def fake(m, p, body=None):
    c = http.client.HTTPConnection(FP.hostname, FP.port, timeout=20)
    c.request(m, p, body=json.dumps(body).encode() if body is not None else None,
              headers={"Content-Type": "application/json"} if body is not None else {})
    r = c.getresponse()
    d = json.loads(r.read() or b"null")
    c.close()
    return d


def skript(*antworten):
    fake("POST", "/_skript", {"antworten": list(antworten)})


def reset():
    fake("POST", "/_reset", {})


def anfragen():
    return fake("GET", "/_anfragen")


def fehler():
    return fake("GET", "/_fehler")


def tu(werkzeug, **inp):
    return {"type": "tool_use", "name": werkzeug, "input": inp}


def text(s):
    return {"type": "text", "text": s}


def msg(*content, stop="end_turn"):
    return {"content": list(content), "stop_reason": stop}


CB = {"props": [{"id": "ok", "name": "Erledigt", "type": "checkbox"}], "views": [{"id": "a", "name": "A", "type": "table"}],
      "tasks": {"done": "ok"}}


def mkdb(u, title):
    s, d = call("POST", "/api/notes", u, {"kind": "database", "title": title})
    assert s == 200, d
    s2, d2 = call("PATCH", f"/api/notes/{d['id']}", u, {"schema": CB})
    assert s2 == 200, d2
    return d["id"]


def mkrow(u, db, title, props=None):
    s, d = call("POST", "/api/notes", u, {"parent_id": db, "title": title, "props": props or {}})
    assert s == 200, d
    return d["id"]


def mkpage(u, title, items, parent=None):
    """Checklisten-Seite; items: (text, abgehakt)."""
    b = {"title": title}
    if parent:
        b["parent_id"] = parent
    s, d = call("POST", "/api/notes", u, b)
    assert s == 200, d
    blk = [{"id": "t" + secrets.token_hex(5), "type": "list", "data": {"style": "checklist", "meta": {}, "items": [
        {"content": t, "meta": {"checked": c}, "items": []} for t, c in items]}}]
    s2, d2 = call("PATCH", f"/api/notes/{d['id']}", u, {"body": json.dumps({"blocks": blk}), "format": "blocks"})
    assert s2 == 200, d2
    return d["id"]


def punkte(pid):
    with connect() as c:
        r = c.execute("SELECT body FROM note WHERE id=?", (pid,)).fetchone()
    out = []

    def walk(bl):
        for b in bl:
            for it in (b.get("data") or {}).get("items") or []:
                out.append(it.get("content") or it.get("text") or "")
    walk(json.loads(r[0] or "{}").get("blocks") or [])
    return out


def rows_of(db):
    with connect() as c:
        return {r[0] for r in c.execute("SELECT title FROM note WHERE parent_id=? AND deleted_at IS NULL", (db,)).fetchall()}


def display(uid, name, listen=(), seiten=()):
    from saga import raum
    did, tok = raum.anlegen(uid, name, "Küche")
    with connect() as c, c:
        c.execute("UPDATE raum_device SET einstellungen=?::jsonb WHERE id=?",
                  (json.dumps({"listen": list(listen), "seiten": list(seiten), "kalender": []}), did))
    return did, tok


def raum_cfg(**kw):
    cur = dict(auth.settings(fresh=True).get("raum") or auth.DEFAULTS["raum"])
    cur["api_key"] = ""                         # leer = gespeicherten Schluessel behalten
    auth.save_setting("raum", dict(cur, **kw), clear=("api_key",) if kw.get("api_key") == "" else ())
    auth.settings(fresh=True)


def wait():
    time.sleep(5.6)                             # Einstellungen sind im Server 5 s zwischengespeichert


def units(uid):
    from saga import ai_units, raum_ki
    with connect() as c:
        r = c.execute("SELECT units FROM ai_units WHERE uid=? AND day=? AND pool=?", (uid, ai_units.today(), raum_ki.POOL)).fetchone()
    return r[0] if r else 0


def cleanup():
    from saga.userdata import delete_user_data
    for u in USERS:
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("note", "raum_device", "task_source", "ai_units", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'hf-%'")


# --- Teile ----------------------------------------------------------------------------------------------------------------
def part_woerter():
    from saga import raum_woerter as W
    bekannt = {x: W.eintrag_bekannt(x) for x in ("Spürmittel", "Spülmittel", "Milch", "Geschirrspülmittel", "dish soap",
                                                 "Dish Soap", "2 Liter Milch", "Äpfel", "frische Erdbeeren", "H-Milch",
                                                 "Milch 3,5 %", "Bio", "2 Liter", "Eier", "Ei", "Tomaten", "toilet paper")}
    ok(f"Wortliste: Spürmittel unbekannt, Spülmittel/Milch/Geschirrspülmittel/dish soap/Plurale/Mengen bekannt, nur Menge "
       f"oder Eigenschaft unbekannt ({bekannt})",
       bekannt == {"Spürmittel": False, "Spülmittel": True, "Milch": True, "Geschirrspülmittel": True, "dish soap": True,
                   "Dish Soap": True, "2 Liter Milch": True, "Äpfel": True, "frische Erdbeeren": True, "H-Milch": True,
                   "Milch 3,5 %": True, "Bio": False, "2 Liter": False, "Eier": True, "Ei": True, "Tomaten": True,
                   "toilet paper": True}, bekannt)
    fehl = [x for x in FEHL if W.eintrag_bekannt(x)]
    ok(f"typische Misshoerer gehen an die KI ({len(FEHL)} Woerter, bekannt: {fehl})", fehl == [], fehl)
    ok("Wort aus der Liste gilt als bekannt (auch nur ein Wort eines Eintrags)",
       W.eintrag_bekannt("Zorbix", ["Zorbix Katzenfutter"]) and W.eintrag_bekannt("zorbix katzenfutter", ["Zorbix Katzenfutter"])
       and not W.eintrag_bekannt("Zorbix", ["Quirxel"]))
    ok("es/ru/th: keine Wortliste, nicht geprueft; de/en geprueft",
       W.unbekannte(["Spürmittel"], "es") == [] and W.unbekannte(["Spürmittel"], "ru") == [] and W.unbekannte(["Spürmittel"], "th") == []
       and W.unbekannte(["Spürmittel"], "de") == ["Spürmittel"] and W.unbekannte(["Spürmittel", "Milch"], "en") == ["Spürmittel"])
    hw = [x for k in ("hinweis-de", "hinweis-en") for x in W.woerter().get(k, ()) if not W.eintrag_bekannt(x)]
    ok(f"Woerter fuer den Whisper-Hinweis sind selbst bekannt ({hw})", hw == [] and len(W.woerter()["hinweis-de"]) >= 10, hw)
    n = sum(len(v) for k, v in W.woerter().items() if not k.startswith("hinweis"))
    ok(f"Wortliste: {n} Woerter (Grundwoerter, Bestimmungswoerter, Mengen), de und en", 500 <= n <= 1500 and {"de", "en"} <= set(W.woerter()))
    unb = [x for x in WOCHE if not W.eintrag_bekannt(x)]
    q = 100 * (len(WOCHE) - len(unb)) / len(WOCHE)
    ok(f"Wocheneinkauf: {len(WOCHE) - len(unb)} von {len(WOCHE)} Eintraegen bleiben schnell ({q:.0f} %, unbekannt: {unb})", q >= 95, unb)
    unb2 = [x for x in SELTEN if not W.eintrag_bekannt(x)]
    q2 = 100 * (len(SELTEN) - len(unb2)) / len(SELTEN)
    print(f"INFO seltenere Waren: {len(SELTEN) - len(unb2)} von {len(SELTEN)} schnell ({q2:.0f} %), an die KI: {unb2}", flush=True)
    ok(f"seltenere Waren: Mehrheit bleibt schnell ({q2:.0f} %)", q2 >= 70, unb2)


def part_ohne_schluessel(tok, l_ein):
    """Kein Schluessel: unbekanntes Wort wie vor 3109 im Schnellweg (sonst haette die Person nur 'nicht eingerichtet')."""
    reset()
    s, d = sprich(tok, "Setz Spürmittel auf die Einkaufsliste")
    ok(f"ohne Schluessel: 'Spürmittel' wie bisher eingetragen, Schnellweg ({s}, {d.get('sagen')})",
       s == 200 and d.get("schnellweg") is True and "Spürmittel" in rows_of(l_ein)
       and d.get("sagen") == "Spürmittel steht jetzt auf der Liste Einkauf." and anfragen() == [], d)
    s, d = sprich(tok, "Erzähl was")
    ok(f"... andere Saetze weiter 503 raum_ki_aus ({s})", s == 503 and d.get("code") == "raum_ki_aus", d)


def part_mit_schluessel(tok, tok2, l_ein):
    reset()
    u0 = units(A)
    skript(msg(tu("liste_hinzufuegen", liste="Einkauf", eintraege=["Spülmittel"]), stop="tool_use"),
           msg(text("Spülmittel steht jetzt auf der Einkaufsliste.")))
    vorher = rows_of(l_ein)
    s, d = sprich(tok, "Setz Spürmittel auf die Einkaufsliste")
    rq = anfragen()
    sysm = " ".join(b.get("text", "") for b in (rq[0]["body"].get("system") or [])) if rq else ""
    neu = rows_of(l_ein) - vorher
    ok(f"'Setz Spürmittel auf die Einkaufsliste' -> KI, die 'Spülmittel' eintraegt; 'Spürmittel' nicht auf der Liste "
       f"({s}, {d.get('sagen')}, {len(rq)} Modellaufrufe, neu {neu})",
       s == 200 and not d.get("schnellweg") and d.get("ki") is True and neu == {"Spülmittel"} and len(rq) == 2
       and d.get("sagen") == "Spülmittel steht jetzt auf der Einkaufsliste." and units(A) == u0 + 1, (d, neu))
    ok("... System-Prompt: Hoerfehler moeglich, plausibelstes Wort eintragen, Namen bleiben, bei Unsicherheit nachfragen",
       "Hörfehler" in sysm and "Spülmittel statt Spürmittel" in sysm and "Namen und Marken" in sysm and "frag kurz nach" in sysm, sysm[-800:])
    ok("... der Satz kommt unveraendert bei der KI an (sie korrigiert, nicht Saga)",
       bool(rq) and "Setz Spürmittel auf die Einkaufsliste" in json.dumps(rq[0]["body"]["messages"], ensure_ascii=False))
    for satz, wort in (("Setz Milch auf die Einkaufsliste", "Milch"), ("Setz Geschirrspülmittel auf die Einkaufsliste", "Geschirrspülmittel"),
                       ("Setz Dish Soap auf die Einkaufsliste", "Dish Soap"), ("Pack zwei Liter Milch und frische Erdbeeren auf die Einkaufsliste", None)):
        reset()
        s, d = sprich(tok, satz)
        ok(f"'{satz}' -> Schnellweg ohne Modellaufruf ({s}, {d.get('sagen')})",
           s == 200 and d.get("schnellweg") is True and anfragen() == []
           and (wort is None or d.get("sagen") in (f"{wort} steht jetzt auf der Liste Einkauf.", f"Schon auf der Liste Einkauf: {wort}.")), d)
    # unbekanntes Wort, das schon in der Liste steht: offen bzw. abgehakt -> schnell
    mkrow(A, l_ein, "Zorbix")
    mkrow(A, l_ein, "Quirxel", {"ok": True})
    for satz, sagen in (("Setz Zorbix auf die Einkaufsliste", "Schon auf der Liste Einkauf: Zorbix."),
                        ("Setz Quirxel auf die Einkaufsliste", "Quirxel steht jetzt auf der Liste Einkauf.")):
        reset()
        s, d = sprich(tok, satz)
        ok(f"unbekanntes Wort, das schon in der Liste steht (offen bzw. abgehakt): '{satz}' -> Schnellweg ({s}, {d.get('sagen')})",
           s == 200 and d.get("schnellweg") is True and d.get("sagen") == sagen and anfragen() == [], d)
    # geloeschte Zeile (Papierkorb) zaehlt nicht
    rid = mkrow(A, l_ein, "Wobbel")
    st, _ = call("DELETE", f"/api/notes/{rid}", A)
    reset()
    skript(msg(text("Meinst du Wobbel wirklich?")))
    s, d = sprich(tok, "Setz Wobbel auf die Einkaufsliste")
    ok(f"geloeschter Eintrag zaehlt nicht als bekannt: an die KI ({st}, {s}, {len(anfragen())})",
       st == 200 and s == 200 and not d.get("schnellweg") and len(anfragen()) == 1 and "Wobbel" not in rows_of(l_ein), d)
    # ein unbekanntes Wort unter mehreren: der ganze Satz an die KI, nichts im Schnellweg angelegt
    reset()
    skript(msg(text("Was meinst du mit Spürmittel?")))
    vorher = rows_of(l_ein)
    s, d = sprich(tok, "Setz Butter und Spürmittel auf die Einkaufsliste")
    ok(f"'Butter und Spürmittel' -> ganzer Satz an die KI, nichts vorher angelegt ({s}, {len(anfragen())})",
       s == 200 and not d.get("schnellweg") and len(anfragen()) == 1 and rows_of(l_ein) == vorher, d)
    # englisch: wie bisher an die KI (kein Listen-Schnellweg ausser Deutsch)
    reset()
    skript(msg(tu("liste_hinzufuegen", liste="Einkauf", eintraege=["paper towels"]), stop="tool_use"), msg(text("Paper towels are on the list.")))
    s, d = sprich(tok2, "Put paper towels on the shopping list", sprache="en")
    ok(f"englischer Satz (sprache en): wie bisher an die KI ({s}, {d.get('sagen')})",
       s == 200 and not d.get("schnellweg") and len(anfragen()) == 2 and "paper towels" in rows_of(l_ein), d)
    ok(f"Attrappe: keine Verstoesse ({fehler()})", fehler() == [])


def part_seite(tok_s, pid, aid):
    """Checklisten-Seite: abgehakter Punkt und Punkt in der Ablage 'Aus ... entfernt' gelten als bekannt."""
    for satz, wort in (("Setz Plimbo auf die Einkaufsseite", "Plimbo"), ("Setz Frobnik auf die Einkaufsseite", "Frobnik")):
        reset()
        s, d = sprich(tok_s, satz)
        ok(f"Checklisten-Seite: '{wort}' ({'abgehakt' if wort == 'Plimbo' else 'in der Ablage'}) bekannt -> Schnellweg ({s}, {d.get('sagen')})",
           s == 200 and d.get("schnellweg") is True and anfragen() == [] and wort in (d.get("sagen") or ""), d)
    reset()
    skript(msg(text("Was meinst du?")))
    s, d = sprich(tok_s, "Setz Spürmittel auf die Einkaufsseite")
    ok(f"Checklisten-Seite: 'Spürmittel' -> KI, nichts angelegt ({s}, {len(anfragen())})",
       s == 200 and not d.get("schnellweg") and len(anfragen()) == 1 and "Spürmittel" not in punkte(pid), d)


def part_kontingent_leer(tok, l_ein):
    from saga import ai_units, raum_ki
    day = ai_units.today()
    with connect() as c, c:
        ai_units._ensure(c, A, day, raum_ki.POOL)
        alt = c.execute("SELECT units FROM ai_units WHERE uid=? AND day=? AND pool=?", (A, day, raum_ki.POOL)).fetchone()[0]
        c.execute("UPDATE ai_units SET units=? WHERE uid=? AND day=? AND pool=?", (10 ** 6, A, day, raum_ki.POOL))
    try:
        reset()
        s, d = sprich(tok, "Setz Spürmittel und Brot auf die Einkaufsliste")
        rows = rows_of(l_ein)
        ok(f"Tageskontingent leer: unbekanntes Wort wie bisher im Schnellweg eingetragen, kein Modellaufruf ({s}, {d.get('sagen')})",
           s == 200 and d.get("schnellweg") is True and "Spürmittel" in rows and "Brot" in rows and anfragen() == []
           and units(A) == 10 ** 6, d)
        s, d = sprich(tok, "Erzähl was")
        ok(f"... andere Saetze weiter 429 raum_ki_kontingent ({s})", s == 429 and d.get("code") == raum_ki.CODE_KONTINGENT, d)
    finally:
        with connect() as c, c:
            c.execute("UPDATE ai_units SET units=? WHERE uid=? AND day=? AND pool=?", (alt, A, day, raum_ki.POOL))


def main():
    prev = dict(auth.settings(fresh=True).get("raum") or {})
    cleanup()
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "fakeanthropic.py"), str(FP.port), KEY],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection((FP.hostname, FP.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        auth.create_user(A, PW, A)
        raum_cfg(enabled=True, groups=[], api_key="", model="claude-haiku-5-5", quota_day=200, quota_month_tokens=0)
        l_ein = mkdb(A, "Einkauf")
        l_ohne = mkdb(A, "Einkauf")             # eigene Liste fuer den Teil ohne Schluessel ("Spürmittel" landet dort)
        pid = mkpage(A, "Einkaufsseite", [("Butter", False), ("Plimbo", True)])
        aid = mkpage(A, "Aus Einkaufsseite entfernt", [("Frobnik", True)], parent=pid)
        from saga import raum_aufraeumen, raum_seiten
        with connect() as c, c:                 # Ablage wie raum_aufraeumen.ablage sie merkt
            c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (A, raum_seiten.ablage_merker(aid), str(pid)))
            c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (A, raum_aufraeumen.ablage_key(pid), str(aid)))
        _, tok0 = display(A, "Ohne", [l_ohne])
        _, tok = display(A, "Kueche", [l_ein])
        _, tok_s = display(A, "Seite", [], [pid])
        _, tok_k = display(A, "Kontingent", [l_ein])    # eigenes Display: Rate-Limit je Display
        wait()
        part_woerter()
        part_ohne_schluessel(tok0, l_ohne)
        raum_cfg(api_key=KEY)
        wait()
        part_mit_schluessel(tok, tok_k, l_ein)
        part_seite(tok_s, pid, aid)
        part_kontingent_leer(tok_k, l_ein)
    finally:
        proc.terminate()
        auth.save_setting("raum", dict(prev or auth.DEFAULTS["raum"], api_key=""), clear=() if prev.get("api_key") else ("api_key",))
        cleanup()
    print(f"\nRaumdisplay Hoerfehler (3109) {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER", flush=True)
    return 0 if res and all(res) else 1


if __name__ == "__main__":
    sys.exit(main())
