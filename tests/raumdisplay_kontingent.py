"""Raumdisplay: KI-Kontingent je Konto und eigener Anthropic-Schluessel (Bugs-DB 2963, saga/raum_konto.py, saga/raum_ki.py).

Prueft (HTTP gegen HK_TEST_BASE/HK_TEST_ADMIN, dazu im Prozess; Attrappe tests/fakeanthropic.py mit mehreren Schluesseln,
meldet je Anfrage, welcher Schluessel kam):
- Tagesgrenze (quota_day) und Monats-Notbremse (quota_month_tokens) -> 429 raum_ki_kontingent mit grund tag|monat und
  freundlichem sagen (Deutsch mit Hinweis auf den Schnellweg, andere Sprachen ohne); der Schnellweg geht weiter.
- Eigener Schluessel: Settings-API (nur schreibbar, Eingaben, X-Saga), umgeht Tag und Notbremse, zaehlt im Pool
  raum_eigen, Sagas Pool unberuehrt; Rate-Limit je Display bleibt.
- Nie sichtbar: nicht in GET/PUT-Antworten, nicht im Klartext in der Datenbank, nicht im Server-Log, nicht im
  Admin-Bereich (Konten-Liste, Konto, KI-Einstellungen), nicht im persoenlichen Backup (KV_KEYS).
- Fremde Konten: sehen den Schluessel nicht, nutzen ihn nicht (eigene Anfragen mit Sagas Schluessel bzw. Kontingent),
  koennen ihn nicht loeschen.
- Kaputter eigener Schluessel (abgelehnt, ohne Workspace, unlesbar): 502 raum_ki_fehler, quelle eigen, Satz fuer
  Einrichtungsfehler, KEIN Rueckfall auf Sagas Schluessel, Sagas Kontingent unberuehrt; Grund in der Settings-API,
  ein erfolgreicher Aufruf loescht ihn; ein alter Fehler markiert nie einen neuen Schluessel. Loeschen -> wieder Saga.
- Schluesseltyp (3076): Admin-Schluessel und OAuth-Token -> 400 raum_schluessel_falscher_typ, nichts gespeichert, Wert
  nirgends in Antwort/Log; sk-ant-api03- ohne Warnung; unbekanntes Praefix gespeichert mit warnung praefix_unbekannt.
- Einmaliger Hinweis "praxis" (3076): bis zur Quittung in GET, POST .../ki/hinweis quittiert je Konto, bleibt quittiert
  ueber Setzen/Loeschen des Schluessels, ohne Raumdisplay-Recht und ohne Schluessel nicht angezeigt.
- Pruefung 2961 (im Prozess): N4 Einheit zurueck bei Fehler in der Vorbereitung, Zeitlimit zaehlt geschaetzte Tokens
  zur Notbremse; N3 GESAMT_S hart; N6 ruhende Clients werden geschlossen.
- 3260 (im Prozess): Notbremse nach Preisverhaeltnis gewichtet (Opus 40-fach gegen Haiku), echte Tokens unveraendert.
Aufruf (Testumgebung): wie tests/raumdisplay_sprache.py (UMG_PYX/UMG_SENV mit anthropic). Wegwerf-Konten rk-*, raeumt
auf, stellt die Einstellung raum wieder her."""
import asyncio
import json
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.parse

import auth
from db import connect

import raumdisplay_sprache as rs
from raumdisplay_sprache import call, code, sprich, skript, reset, anfragen, fehler, inproc, display, raum_cfg, wait, ok, skip

A, BB, C, ADM = "rk-anna", "rk-bert", "rk-cora", "rk-adm"
USERS = (A, BB, C, ADM)
PW = "Raum-Kontingent-123"
KEY = rs.KEY                                          # Sagas Schluessel (Admin), Nummer 0 in der Attrappe
OWN = "sk-ant-api03-attrappe-" + secrets.token_hex(10)  # eigener Schluessel von rk-anna, Nummer 1 (erwarteter Typ, 3076)
ADMINK = "sk-ant-admin01-attrappe-" + secrets.token_hex(10)  # 3076: falscher Typ (Admin-Schluessel)
OATK = "sk-ant-oat01-attrappe-" + secrets.token_hex(10)      # 3076: falscher Typ (OAuth-Token)
NEU = "sk-ant-api09-attrappe-" + secrets.token_hex(10)       # 3076: unbekanntes Praefix -> gespeichert mit Warnung
OWN_WS = "sk-ant-ohnews-" + secrets.token_hex(10)     # gueltig, die Attrappe meldet aber "ohne Workspace", Nummer 2
BAD = "sk-ant-kaputt-" + secrets.token_hex(10)        # der Attrappe unbekannt -> 401
WS_TEXT = "This API key is not scoped to a workspace, so this request must include the anthropic-workspace-id header"
AD = urllib.parse.urlparse(os.environ.get("HK_TEST_ADMIN", "http://127.0.0.1:8098"))


def pools(uid):
    from saga import ai_units
    u = ai_units.used(uid)
    z = {"units": 0, "real_in": 0, "real_out": 0}
    return u.get("raum") or dict(z), u.get("raum_eigen") or dict(z)


def notbremse_summe():
    from saga import ai_units
    with connect() as c:
        return int(c.execute("SELECT COALESCE(SUM(real_in + real_out), 0) FROM ai_units WHERE pool='raum' AND day>=?",
                             (ai_units.today()[:8] + "01",)).fetchone()[0])


def ki(who, xsaga=True):
    return call("GET", "/api/settings/raum/ki", who, xsaga=xsaga)


def setzen(who, key, xsaga=True):
    return call("PUT", "/api/settings/raum/ki/schluessel", who, {"api_key": key}, xsaga=xsaga)


def loeschen(who):
    return call("DELETE", "/api/settings/raum/ki/schluessel", who)


def quittieren(who, art="praxis", xsaga=True):
    return call("POST", "/api/settings/raum/ki/hinweis", who, {"art": art}, xsaga=xsaga)


def schluessel_nr():
    return [r.get("schluessel") for r in anfragen()]


def admin_get(path):
    import base64
    import hashlib
    from itsdangerous import TimestampSigner
    sa = TimestampSigner(hashlib.sha256(("hk-admin|" + os.environ["SESSION_SECRET"]).encode()).hexdigest())
    ck = "hk_admin=" + sa.sign(base64.b64encode(json.dumps({"aid": ADM, "ep": time.time() + 5}).encode())).decode()
    import http.client
    c = http.client.HTTPConnection(AD.hostname, AD.port, timeout=30)
    c.request("GET", path, headers={"Host": AD.netloc, "Cookie": ck, "Accept-Language": "de"})
    r = c.getresponse()
    txt = r.read().decode("utf-8", "replace")
    c.close()
    return r.status, txt


# --- Teile ------------------------------------------------------------------------------------------------------------
def part_api():
    s, d, txt, hd = ki(A)
    ok(f"GET /api/settings/raum/ki: kein Schluessel, Verbrauch 0, darf ({s})",
       s == 200 and d.get("schluessel", {}).get("gesetzt") is False and d.get("darf") is True
       and d["verbrauch"]["saga"]["anfragen"] == 0 and d["verbrauch"]["eigen"]["anfragen"] == 0
       and "no-store" in (hd.get("cache-control") or ""), d)
    s, _, _, _ = ki(A, xsaga=False)
    ok(f"... ohne X-Saga 401 ({s})", s == 401)
    s, _, _, _ = setzen(A, OWN, xsaga=False)
    ok(f"PUT ohne X-Saga 401 ({s})", s == 401)
    for name, body in (("zu kurz", {"api_key": "sk-ant-x"}), ("Leerzeichen", {"api_key": "sk-ant-abc def-0123456789abc"}),
                       ("kein Text", {"api_key": 12345678901234567890}), ("weitere Felder", {"api_key": OWN, "x": 1}),
                       ("leer", {})):
        s, d, _, _ = call("PUT", "/api/settings/raum/ki/schluessel", A, body)
        ok(f"PUT {name} -> 400 ({s})", s == 400, d)
    ok("... nichts gespeichert", ki(A)[1]["schluessel"]["gesetzt"] is False)
    s, d, _, _ = call("GET", "/api/settings/raum/ki", "sgr_" + secrets.token_hex(16))
    ok(f"sgr_-Token an der Settings-API -> 403 ({s}, {code(d)})", s == 403, d)


def part_typ():
    """3076: Schluesseltyp beim Speichern und einmaliger Praxis-Hinweis (rk-anna hat hier noch keinen Schluessel)."""
    s, d, _, _ = ki(A)
    ok(f"GET: Praxis-Hinweis offen, solange nicht quittiert ({d.get('hinweise')})", s == 200 and d.get("hinweise") == {"praxis": True}, d)
    for name, key, typ in (("Admin-Schluessel", ADMINK, "admin"), ("OAuth-Token", OATK, "oauth")):
        s, d, txt, hd = setzen(A, key)
        geheim = key.split("attrappe-")[1]
        ok(f"PUT {name} -> 400 raum_schluessel_falscher_typ typ {typ}, Wert nicht in der Antwort ({s}, {code(d)})",
           s == 400 and code(d) == "raum_schluessel_falscher_typ" and d.get("typ") == typ and "Falscher Schlüsseltyp" in (d.get("error") or "")
           and key not in txt and geheim not in txt and geheim[-6:] not in txt and "no-store" in (hd.get("cache-control") or ""), d)
        ok("... nichts gespeichert", ki(A)[1]["schluessel"]["gesetzt"] is False)
    s, d, _, _ = call("PUT", "/api/settings/raum/ki/schluessel", A, {"api_key": OATK}, lang="en")
    ok(f"... Meldung in der Sprache der Anfrage (en: {str(d.get('error'))[:40]})", s == 400 and (d.get("error") or "").startswith("Wrong key type"), d)
    s, d, txt, _ = setzen(A, NEU)
    ok(f"PUT unbekanntes Praefix -> 200 gespeichert mit warnung praefix_unbekannt, Wert nicht in der Antwort ({s})",
       s == 200 and d["schluessel"]["gesetzt"] is True and d.get("warnung") == "praefix_unbekannt" and d.get("warnung_hinweis")
       and NEU not in txt and NEU.split("attrappe-")[1] not in txt, d)
    s, d, txt, _ = ki(A)
    ok("... GET danach ohne Warnung (nur die Antwort aufs Speichern)", s == 200 and "warnung" not in d and NEU not in txt, d)
    loeschen(A)
    # einmaliger Hinweis
    s, _, _, _ = quittieren(A, xsaga=False)
    ok(f"POST hinweis ohne X-Saga -> 401 ({s})", s == 401)
    for body in ({"art": "http"}, {"art": "praxis", "x": 1}, {}):
        s, d, _, _ = call("POST", "/api/settings/raum/ki/hinweis", A, body)
        ok(f"POST hinweis {body} -> 400 ({s})", s == 400, d)
    ok("... Hinweis weiter offen", ki(A)[1]["hinweise"]["praxis"] is True)
    s, d, _, _ = quittieren(A)
    ok(f"POST hinweis praxis -> 200, Hinweis quittiert ({s}, {d.get('hinweise')})", s == 200 and d.get("hinweise") == {"praxis": False}, d)
    ok("... GET: kommt nicht wieder", ki(A)[1]["hinweise"]["praxis"] is False)
    setzen(A, NEU)
    loeschen(A)
    ok("... bleibt quittiert nach Setzen und Loeschen des Schluessels", ki(A)[1]["hinweise"]["praxis"] is False)
    s, d, _, _ = quittieren(A)
    ok(f"... zweites Quittieren schadet nicht ({s})", s == 200 and d["hinweise"]["praxis"] is False)
    ok("anderes Konto: Hinweis weiter offen (Quittung je Konto)", ki(C)[1]["hinweise"]["praxis"] is True)


def part_tag(tok_b):
    from saga import raum_ki
    raum_cfg(quota_day=2, quota_month_tokens=0)
    wait()
    reset()
    a, b = sprich(tok_b, "Eins bitte")[0], sprich(tok_b, "Zwei bitte")[0]
    s, d, _, _ = sprich(tok_b, "Drei bitte")
    ok(f"Tagesgrenze: 2 x 200, dann 429 raum_ki_kontingent grund tag, nichts gesendet ({a}, {b}, {s})",
       (a, b, s) == (200, 200, 429) and code(d) == raum_ki.CODE_KONTINGENT and d.get("grund") == "tag" and len(anfragen()) == 2, d)
    ok(f"... freundliche Ansage mit Hinweis auf den Schnellweg ({d.get('sagen')})",
       d.get("sagen") == "Mein Kontingent für heute ist aufgebraucht. Listen, Uhrzeit und Timer gehen trotzdem.", d)
    s, d, _, _ = sprich(tok_b, "Three please", sprache="en")
    ok(f"... Englisch ohne Schnellweg-Hinweis ({d.get('sagen')})", s == 429 and d.get("sagen") == "My quota for today is used up.", d)
    s, d, _, _ = sprich(tok_b, "Wie spät ist es?")
    ok(f"... Schnellweg geht weiter ({s}, {d.get('schnellweg')})", s == 200 and d.get("schnellweg") is True and len(anfragen()) == 2, d)
    s, d, _, _ = ki(BB)
    v = d.get("verbrauch") or {}
    ok(f"Verbrauch in der Settings-API: heute 2 von 2, Monat 2 Anfragen, Tokens laut API ({v})",
       s == 200 and v.get("heute") == 2 and v.get("grenze_tag") == 2 and v["saga"]["anfragen"] == 2
       and v["saga"]["tokens_ein"] == 240 and v["saga"]["tokens_aus"] == 60 and v["eigen"]["anfragen"] == 0, d)


def part_monat(tok_b2):
    from saga import raum_ki
    raum_cfg(quota_day=200, quota_month_tokens=1)
    wait()
    reset()
    s, d, _, _ = sprich(tok_b2, "Noch was bitte")
    ok(f"Monats-Notbremse -> 429 grund monat, eigener Satz, nichts gesendet ({s}, {d.get('sagen')})",
       s == 429 and code(d) == raum_ki.CODE_KONTINGENT and d.get("grund") == "monat" and anfragen() == []
       and d.get("sagen") == "Mein Kontingent für diesen Monat ist aufgebraucht. Listen, Uhrzeit und Timer gehen trotzdem.", d)
    s, d, _, _ = sprich(tok_b2, "Stell einen Timer auf fünf Minuten")
    ok(f"... Schnellweg geht weiter ({s}, {d.get('client_actions')})", s == 200 and d.get("schnellweg") is True
       and (d.get("client_actions") or [{}])[0].get("sekunden") == 300, d)
    ok("... Settings-API meldet monat_voll", ki(BB)[1]["verbrauch"]["monat_voll"] is True)


def part_eigen(tok_a, tok_c):
    """Notbremse und Tagesgrenze 1 bleiben an: der eigene Schluessel umgeht beides."""
    from saga import raum, raum_konto
    raum_cfg(quota_day=1, quota_month_tokens=1)
    wait()
    s, d, txt, hd = setzen(A, "  " + OWN + "  ")
    ok(f"PUT eigener Schluessel -> 200, nur gesetzt/am, nie der Wert ({s})",
       s == 200 and d["schluessel"]["gesetzt"] is True and isinstance(d["schluessel"]["am"], (int, float))
       and d["schluessel"]["fehler"] is None and OWN not in txt and OWN[-4:] not in txt and "no-store" in (hd.get("cache-control") or "")
       and "warnung" not in d, d)
    with connect() as c:
        roh = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (A, raum_konto.KV)).fetchone()[0]
    ok("... in der Datenbank verschluesselt (Fernet), nie im Klartext", OWN not in roh and json.loads(roh)["enc"].startswith("gAAAA"))
    ok("... gelesen wie gespeichert (ohne Leerraum)", raum_konto.lesen(A)[:2] == ("ok", OWN))
    s, _, txt, _ = ki(A)
    ok("GET zeigt den Schluessel nicht", s == 200 and OWN not in txt and OWN[-4:] not in txt)
    p0, e0 = pools(A)
    nb0 = notbremse_summe()
    reset()
    st = [sprich(tok_a, f"Frage {i} bitte")[0] for i in range(3)]
    p1, e1 = pools(A)
    ok(f"eigener Schluessel umgeht Tagesgrenze 1 und Notbremse ({st}, Schluessel {schluessel_nr()})",
       st == [200, 200, 200] and schluessel_nr() == [1, 1, 1], anfragen()[-1:] if anfragen() else None)
    ok(f"... Sagas Pool unberuehrt ({p0} -> {p1}), Notbremse unberuehrt ({nb0} -> {notbremse_summe()})",
       p1 == p0 and notbremse_summe() == nb0)
    ok(f"... gezaehlt im Pool raum_eigen ({e0} -> {e1})",
       e1["units"] == e0["units"] + 3 and e1["real_in"] == e0["real_in"] + 360 and e1["real_out"] == e0["real_out"] + 90)
    v = ki(A)[1]["verbrauch"]
    ok(f"... Settings-API: Verbrauch mit eigenem Schluessel ({v['eigen']})", v["eigen"]["anfragen"] == e1["units"]
       and v["saga"]["anfragen"] == p1["units"])
    # fremdes Konto: sieht nichts, nutzt nichts, loescht nichts
    s, d, txt, _ = ki(C)
    ok(f"anderes Konto: GET ohne Schluessel ({s})", s == 200 and d["schluessel"]["gesetzt"] is False and OWN not in txt, d)
    reset()
    s, d, _, _ = sprich(tok_c, "Darf ich auch?")
    ok(f"... dessen Display nutzt den fremden Schluessel nicht (Sagas Kontingent greift: {s}, {d.get('grund')})",
       s == 429 and d.get("grund") == "monat" and anfragen() == [], d)
    s, d, _, _ = loeschen(C)
    ok(f"... DELETE des anderen Kontos laesst den Schluessel stehen ({s})", s == 200 and ki(A)[1]["schluessel"]["gesetzt"] is True)
    # Rate-Limit je Display bleibt
    from saga import raum_ki
    _, tok_r = display(A, "Rate-Eigen")
    reset()
    st = [sprich(tok_r, f"Schnell {i} bitte")[0] for i in range(raum_ki.RATE_N)]
    s, d, _, hd = sprich(tok_r, "noch eins bitte")
    ok(f"Rate-Limit je Display gilt auch mit eigenem Schluessel ({st.count(200)} x 200, {s})",
       st.count(200) == raum_ki.RATE_N and s == 429 and code(d) == "raum_zu_viele" and int(hd.get("retry-after") or 0) > 0, d)
    ok("admin-Sicht der Einstellung raum enthaelt den eigenen Schluessel nicht", OWN not in json.dumps(raum.cfg()))


def part_unsichtbar():
    from saga import raum_konto, userbackup
    ok("persoenliches Backup nimmt den Eintrag nicht mit (KV_KEYS)", raum_konto.KV not in userbackup.KV_KEYS)
    with connect() as c:
        nr = c.execute("SELECT id FROM users WHERE username=?", (A,)).fetchone()[0]
    for path in ("/users", f"/users/{nr}", "/settings/ai"):
        s, html = admin_get(path)
        ok(f"Admin {path}: Schluessel nicht sichtbar ({s})", s == 200 and OWN not in html and OWN[-4:] not in html)
    logf = os.environ.get("SAGA_SERVER_LOG") or os.environ.get("HK_TEST_LOG")
    if logf and os.path.exists(logf):
        log = open(logf, encoding="utf-8", errors="replace").read()
        bad = [x for x in (OWN, OWN_WS, BAD, KEY, ADMINK, OATK, NEU) + tuple(k.split("attrappe-")[1] for k in (ADMINK, OATK, NEU))
               if x in log]
        ok(f"Server-Log ohne Schluessel ({len(bad)})", not bad)
        ok("Server-Log: eigene Zeilen fuer den kaputten eigenen Schluessel (ohne Wert)",
           "eigener Schluessel des Besitzers abgelehnt" in log and "eigener Schluessel des Besitzers ohne Workspace" in log
           and "eigener Schluessel des Besitzers nicht lesbar" in log)
        ok(f"keine Tracebacks im Server-Log ({log.count('Traceback')})", "Traceback" not in log)
    else:
        skip("Server-Log: kein SAGA_SERVER_LOG")


def part_kaputt(tok_k):
    """Notbremse aus, Tageskontingent frei: ein Rueckfall auf Sagas Schluessel wuerde hier gelingen - er darf nicht kommen."""
    from saga import raum_ki, raum_konto
    raum_cfg(quota_day=200, quota_month_tokens=0)
    wait()
    s, d, txt, _ = setzen(A, BAD)
    ok(f"unbekanntes Praefix wird gespeichert, nur Warnung ({s}, {d.get('warnung')})",
       s == 200 and d.get("warnung") == "praefix_unbekannt" and BAD not in txt and raum_konto.lesen(A)[:2] == ("ok", BAD), d)
    p0, _ = pools(A)
    reset()
    s, d, txt, _ = sprich(tok_k, "Hallo du")
    ok(f"abgelehnter eigener Schluessel -> 502 raum_ki_fehler grund anmeldung quelle eigen ({s}, {d.get('grund')}, {d.get('quelle')})",
       s == 502 and code(d) == raum_ki.CODE_FEHLER and d.get("grund") == "anmeldung" and d.get("quelle") == "eigen"
       and d.get("sagen") == "Der Sprachassistent ist gerade nicht richtig eingerichtet." and BAD not in txt, d)
    ok(f"... kein Rueckfall auf Sagas Schluessel (Anfragen {schluessel_nr()}), Sagas Kontingent unberuehrt",
       schluessel_nr() and all(x is None for x in schluessel_nr()) and pools(A)[0] == p0)
    k = ki(A)[1]["schluessel"]
    ok(f"... Settings-API meldet fehler anmeldung ({k})", k["gesetzt"] is True and k["fehler"] == "anmeldung" and k["fehler_am"])
    # alter Fehler markiert nie einen neuen Schluessel
    roh_alt = raum_konto.lesen(A)[2]
    setzen(A, OWN_WS)
    raum_konto.fehler_merken(A, roh_alt, "anmeldung")
    ok("neuer Schluessel: Fehler zurueckgesetzt, ein spaeter Fehler des alten trifft ihn nicht",
       ki(A)[1]["schluessel"]["fehler"] is None)
    reset()
    skript({"status": 400, "typ": "invalid_request_error", "nachricht": WS_TEXT})
    s, d, txt, _ = sprich(tok_k, "Hallo nochmal")
    ok(f"eigener Schluessel ohne Workspace -> 502 grund schluessel quelle eigen, Satz wie 3017 ({s}, {d.get('grund')})",
       s == 502 and d.get("grund") == "schluessel" and d.get("quelle") == "eigen"
       and d.get("sagen") == "Der Sprachassistent ist gerade nicht richtig eingerichtet." and "workspace" not in txt.lower()
       and schluessel_nr() == [2], d)
    ok("... Settings-API meldet fehler schluessel", ki(A)[1]["schluessel"]["fehler"] == "schluessel")
    reset()
    skript({"status": 402, "typ": "billing_error", "nachricht": "kein Guthaben", "nicht_wiederholen": True})
    s, d, txt, _ = sprich(tok_k, "Noch einmal")
    ok(f"eigener Schluessel 402 -> 502 grund abrechnung quelle eigen, Satz wie 3017 ({s}, {d.get('grund')})",
       s == 502 and d.get("grund") == "abrechnung" and d.get("quelle") == "eigen"
       and d.get("sagen") == "Der Sprachassistent ist gerade nicht richtig eingerichtet." and "Guthaben" not in txt, d)
    ok("... Settings-API meldet fehler abrechnung", ki(A)[1]["schluessel"]["fehler"] == "abrechnung")
    reset()
    s, d, _, _ = sprich(tok_k, "Und jetzt bitte")
    ok(f"... naechster Aufruf gelingt -> Fehler geloescht ({s})", s == 200 and ki(A)[1]["schluessel"]["fehler"] is None, d)
    # unlesbar (z. B. SECRET_KEY gewechselt)
    with connect() as c, c:
        c.execute("UPDATE user_kv SET v=? WHERE uid=? AND k=?", (json.dumps({"enc": "gAAAAkaputt", "am": time.time()}), A, raum_konto.KV))
    reset()
    s, d, _, _ = sprich(tok_k, "Geht das?")
    ok(f"unlesbarer eigener Schluessel -> 502 grund schluessel quelle eigen, nichts gesendet ({s})",
       s == 502 and d.get("grund") == "schluessel" and d.get("quelle") == "eigen" and anfragen() == [], d)
    ok("... Settings-API meldet fehler unlesbar", ki(A)[1]["schluessel"]["fehler"] == "unlesbar")
    s, d, _, _ = loeschen(A)
    ok(f"DELETE -> nicht gesetzt ({s})", s == 200 and d["schluessel"]["gesetzt"] is False and raum_konto.lesen(A)[0] == "keiner", d)
    reset()
    s, d, _, _ = sprich(tok_k, "Und ohne?")
    ok(f"... danach wieder Sagas Schluessel und Kontingent ({s}, {schluessel_nr()})", s == 200 and schluessel_nr() == [0]
       and pools(A)[0]["units"] == p0["units"] + 1, d)


def part_darf(tok_k):
    raum_cfg(groups=["rk-niemand"])
    wait()
    s, d, _, _ = setzen(A, OWN)
    ok(f"PUT ohne Raumdisplay-Recht -> 403 raum_nicht_erlaubt ({s})", s == 403 and code(d) == "raum_nicht_erlaubt"
       and ki(A)[1]["schluessel"]["gesetzt"] is False, d)
    s, d, _, _ = setzen(A, ADMINK)
    ok(f"... falscher Typ bleibt 400 ({s}, {code(d)})", s == 400 and code(d) == "raum_schluessel_falscher_typ", d)
    s, d, _, _ = ki(C)
    ok(f"ohne Raumdisplay-Recht und ohne Schluessel: kein Praxis-Hinweis ({d.get('hinweise')})",
       s == 200 and d.get("darf") is False and d.get("hinweise") == {"praxis": False}, d)
    raum_cfg(groups=[])
    wait()


def part_inproc(dev_b):
    """Pruefung 2961: N4, N3, N6 (im Prozess, Attrappe)."""
    from saga import raum_ki
    # N4: Fehler in der Vorbereitung nach der Belegung -> Einheit zurueck
    alt = raum_ki.lage

    def kaputt(dev):
        raise RuntimeError("Vorbereitung kaputt")
    raum_ki.lage = kaputt
    u0 = pools(BB)[0]["units"]
    try:
        try:
            inproc(dev_b, {"text": "Hallo Vorbereitung"})
            geworfen = False
        except RuntimeError:
            geworfen = True
    finally:
        raum_ki.lage = alt
    ok(f"N4: Fehler nach der Belegung -> Einheit zurueck ({u0} -> {pools(BB)[0]['units']})", geworfen and pools(BB)[0]["units"] == u0)
    # N4: Zeitlimit ohne Antwort -> Einheit bleibt, geschaetzte Tokens zur Notbremse
    alt_t = raum_ki.TIMEOUT_S
    raum_ki.TIMEOUT_S = 1.0
    p0 = pools(BB)[0]
    try:
        reset()
        skript({"warten": 2.5}, {"warten": 2.5})
        s, d = inproc(dev_b, {"text": "Langsam bitte"})
    finally:
        raum_ki.TIMEOUT_S = alt_t
    p1 = pools(BB)[0]
    ok(f"N4: Zeitlimit -> 502 zeit, Einheit bleibt, geschaetzte Eingabe-Tokens zaehlen ({p0} -> {p1})",
       s == 502 and d.get("grund") == "zeit" and p1["units"] == p0["units"] + 1 and p1["real_in"] > p0["real_in"] + 100, d)
    # N3: GESAMT_S hart, auch ueber die Wiederholung des SDK
    alt_g = raum_ki.GESAMT_S
    raum_ki.TIMEOUT_S, raum_ki.GESAMT_S = 3.0, 4.0
    try:
        reset()
        skript({"warten": 3.5}, {"warten": 3.5})
        t0 = time.monotonic()
        s, d = inproc(dev_b, {"text": "Ganz langsam bitte"})
        dauer = time.monotonic() - t0
    finally:
        raum_ki.TIMEOUT_S, raum_ki.GESAMT_S = alt_t, alt_g
    ok(f"N3: GESAMT_S 4 s ist hart (SDK-Frist 3 s + Wiederholung waeren ~6 s): {dauer:.1f} s, {s} {d.get('grund')}",
       s == 502 and d.get("grund") == "zeit" and dauer < 5.0, d)
    time.sleep(3.5)                                   # Attrappe beendet die abgebrochene Anfrage
    # N6: ruhende Clients werden geschlossen, ein benutzter nie
    alt_r = raum_ki.CLIENT_RUHE_S

    async def zwei():
        await raum_ki.sprechen(dict(dev_b), {"text": "Erste Frage bitte"})
        je = raum_ki._clients[asyncio.get_running_loop()]
        erster = [v[0] for v in je.values()]
        raum_ki.CLIENT_RUHE_S = 0.0
        async with raum_ki._client(OWN) as neu:
            weg_waehrend = all(c.is_closed() for c in erster)
            offen_neu = not neu.is_closed()
        return erster, weg_waehrend, offen_neu, neu.is_closed(), len(je)
    reset()
    try:
        erster, weg, offen_neu, neu_zu, n = asyncio.run(zwei())
    finally:
        raum_ki.CLIENT_RUHE_S = alt_r
    ok(f"N6: ruhender Client beim Wechsel geschlossen, der benutzte offen, danach ruhend geschlossen ({len(erster)}, {weg}, {offen_neu}, {neu_zu}, {n})",
       len(erster) == 1 and weg and offen_neu and neu_zu and n == 0)


def part_gewicht():
    """3260: Notbremse nach Preisverhaeltnis gewichtet (saga.modellpreise): Opus-Tokens zaehlen ein Vielfaches des Hauptmodells,
    die echten Tokens im Pool raum bleiben unveraendert, nur der Mehrbetrag steht im Pool raum_zuschlag."""
    import types
    from saga import ai_units, modellpreise, raum_ki, raum_konto
    H, O, S = "claude-haiku-5-5", "claude-opus-5-5", "claude-sonnet-5-5"
    f = modellpreise.faktoren
    ok(f"Faktoren: Opus 5.5 gegen Haiku 5.5 = 40/40, Sonnet 20/20, gleiches Modell 1, billigeres nie unter 1 ({f(O, H)}, {f(S, H)})",
       f(O, H) == (40.0, 40.0) and f(S, H) == (20.0, 20.0) and f(H, H) == (1.0, 1.0) and f("claude-haiku-4-5", S) == (1.0, 1.0)
       and f(O, S) == (2.0, 2.0) and f(O + "-20261201", H) == (40.0, 40.0))
    fu = f("claude-neu-9-9", H)
    ok(f"Unbekanntes Modell: Faktor des teuersten bekannten Modells, nie unter Opus ({fu})", fu[0] >= 40 and fu[1] >= 40)
    ok("Unbekanntes Standardmodell: das billigste bekannte gilt als Standard", f(O, "eigenes-modell")[0] == 40.0)

    def u(ein, aus):
        return types.SimpleNamespace(input_tokens=ein, output_tokens=aus, cache_creation_input_tokens=0, cache_read_input_tokens=0)

    def summe():
        with connect() as c:
            return raum_konto.monat_tokens(c, ai_units.today()[:8] + "01")
    day = ai_units.today()
    with connect() as c, c:
        ai_units._ensure(c, BB, day, raum_konto.POOL)
    base = summe()
    raum_ki.tokens_buchen(BB, day, u(100, 10), H, H)
    ok(f"Hauptmodell: Notbremse waechst um die echten Tokens (110), kein Zuschlag ({summe() - base})", summe() - base == 110)
    p0 = ai_units.used(BB, day).get("raum") or {}
    raum_ki.tokens_buchen(BB, day, u(100, 10), O, H)
    p1 = ai_units.used(BB, day)
    ok(f"Opus: echte Tokens im Pool raum +100/+10, Zuschlag 3900/390 im Pool raum_zuschlag, Notbremse +4400 ({summe() - base - 110})",
       p1["raum"]["real_in"] - p0["real_in"] == 100 and p1["raum"]["real_out"] - p0["real_out"] == 10
       and summe() - base - 110 == 4400)
    z = raum_konto.POOL_ZUSCHLAG
    with connect() as c:
        r = c.execute("SELECT real_in, real_out FROM ai_units WHERE uid=? AND day=? AND pool=?", (BB, day, z)).fetchone()
    ok(f"... Zuschlag je Eingabe/Ausgabe getrennt ({tuple(r)})", tuple(r) == (3900, 390))
    ok("... Verbrauchsanzeige des Kontos zeigt weiter die echten Tokens",
       raum_konto.verbrauch(BB)["saga"]["tokens_ein"] >= 200 and raum_konto.verbrauch(BB)["saga"]["tokens_aus"] >= 20
       and raum_konto.verbrauch(BB)["saga"]["tokens_ein"] < 1000)
    # Zeitlimit: geschaetzte Eingabe wird ebenfalls gewichtet
    b2 = summe()
    raum_ki.tokens_schaetzen(BB, day, 50, O, H)
    ok(f"Zeitlimit mit Opus: geschaetzte 50 Eingabe-Tokens zaehlen 40-fach ({summe() - b2})", summe() - b2 == 2000)
    # Notbremse: dieselben echten Tokens bremsen mit Opus, mit dem Hauptmodell nicht
    grenze = summe() + 1000
    cfg = {"quota_day": 0, "quota_month_tokens": grenze}
    raum_ki.tokens_buchen(BB, day, u(100, 10), H, H)
    d1, g1 = raum_ki.kontingent_nehmen(BB, cfg)
    if d1:
        raum_ki.kontingent_zurueck(BB, d1)
    raum_ki.tokens_buchen(BB, day, u(100, 10), O, H)
    d2, g2 = raum_ki.kontingent_nehmen(BB, cfg)
    ok(f"Notbremse: 110 Haiku-Tokens unter der Grenze (frei), 110 Opus-Tokens darueber ({g1}, {g2})", d1 and g1 is None and d2 is None and g2 == "monat")
    ok("... Settings-API-Zustand monat_voll folgt der Gewichtung", raum_konto.verbrauch(BB, {"quota_month_tokens": grenze})["monat_voll"] is True)

    # Nachtrag 3260: Cache nach Preis gewichtet (modellpreise.CACHE_LESEN/CACHE_SCHREIBEN), echte Tokens bleiben in der Anzeige
    ok(f"Cache-Faktoren aus der Preistabelle: gelesen {modellpreise.CACHE_LESEN}, geschrieben {modellpreise.CACHE_SCHREIBEN}",
       modellpreise.CACHE_LESEN == 0.1 and modellpreise.CACHE_SCHREIBEN == 1.25
       and modellpreise.eingabe_aequivalent(100, 1000, 10000) == 2350)
    p0 = ai_units.used(BB, day).get("raum") or {}
    b3 = summe()
    raum_ki.tokens_buchen(BB, day, types.SimpleNamespace(input_tokens=100, output_tokens=10, cache_creation_input_tokens=1000,
                                                         cache_read_input_tokens=10000), H, H)
    p1 = ai_units.used(BB, day)["raum"]
    ok(f"Cache, Hauptmodell: Notbremse +2360 (100 + 1000x1,25 + 10000x0,1 + 10 aus), Anzeige weiter die echten 11100/10 ({summe() - b3})",
       summe() - b3 == 2360 and p1["real_in"] - p0["real_in"] == 11100 and p1["real_out"] - p0["real_out"] == 10)
    b3 = summe()
    raum_ki.tokens_buchen(BB, day, types.SimpleNamespace(input_tokens=100, output_tokens=10, cache_creation_input_tokens=1000,
                                                         cache_read_input_tokens=10000), O, H)
    ok(f"Cache, Opus: Cache-Gewicht und Modellfaktor zusammen (2350 + 10) x 40 = 94400 ({summe() - b3})", summe() - b3 == 94400)
    b3 = summe()
    raum_ki.tokens_buchen(BB, day, types.SimpleNamespace(input_tokens=100, output_tokens=10), H, H)
    raum_ki.tokens_buchen(BB, day, None, O, H)
    raum_ki.tokens_buchen(BB, day, types.SimpleNamespace(input_tokens=100, output_tokens=10, cache_creation_input_tokens=None,
                                                         cache_read_input_tokens=None), H, H)
    ok(f"Fehlende oder leere Cache-Felder (und usage None): wie bisher, nur die echten Tokens (110 + 0 + 110) ({summe() - b3})",
       summe() - b3 == 220)
    # Vorab-Schaetzung: 300 Zeichen = 100 Tokens x 40 + Ausgabe x 40. Ohne Daten (Rueckfall): Haelfte von max_tokens = 2048
    raum_ki.aus_zuruecksetzen()
    est = 100 * 40 + 2048 * 40
    cfgv = lambda lim: {"quota_day": 0, "quota_month_tokens": lim}
    st0 = summe()
    ok(f"Vorab: ohne Daten zaehlt die Haelfte von max_tokens, genau bis zur Grenze erlaubt, ein Token mehr gebremst ({est})",
       raum_ki.schwer_zu_teuer(cfgv(st0 + est), O, H, 300, 4096) is False and raum_ki.schwer_zu_teuer(cfgv(st0 + est - 1), O, H, 300, 4096) is True)
    ok("Vorab: ohne Grenze (0) nie gebremst, das Hauptmodell wird nie vorab gebremst (Faktor 1, kleine Schaetzung)",
       raum_ki.schwer_zu_teuer(cfgv(0), O, H, 10**7, 4096) is False and raum_ki.schwer_zu_teuer(cfgv(st0 + 10000), H, H, 300, 4096) is False)
    ok("Vorab: Zeichen werden aufgerundet (301 Zeichen = 101 Tokens)",
       raum_ki.schwer_zu_teuer(cfgv(st0 + est + 39), O, H, 301, 4096) is True and raum_ki.schwer_zu_teuer(cfgv(st0 + est + 40), O, H, 301, 4096) is False)
    # 90. Perzentil der letzten Aufrufe je Modell (nearest-rank), Rueckfall unter 10 Aufrufen, nie mehr als max_tokens
    am = raum_ki.aus_merken
    sch = raum_ki.aus_schaetzen
    for _ in range(9):
        am(O, 100)
    ok(f"P90: 9 Aufrufe sind zu wenig -> Rueckfall Haelfte von max_tokens ({sch(O, 4096)})", sch(O, 4096) == 2048)
    am(O, 100)
    ok(f"P90: 10 gleiche Aufrufe -> 100 ({sch(O, 4096)})", sch(O, 4096) == 100)
    raum_ki.aus_zuruecksetzen()
    for i in range(1, 101):
        am(O, i * 10)
    ok(f"P90: 10..1000 -> 900 ({sch(O, 4096)})", sch(O, 4096) == 900)
    ok(f"P90: Begrenzung auf max_tokens ({sch(O, 500)})", sch(O, 500) == 500)
    for _ in range(5):
        am(O, 4000)                                 # 5 Ausreisser von 105 (unter 10 %): P90 bleibt
    ok(f"P90: wenige Ausreisser (unter 10 %) heben es kaum ({sch(O, 4096)})", sch(O, 4096) == 950)
    for _ in range(20):
        am(O, 4000)                                 # nun mehr als 10 % Ausreisser, und nur die letzten 100 zaehlen
    ok(f"P90: viele Ausreisser heben es, aeltere Aufrufe fallen heraus ({sch(O, 4096)})", sch(O, 4096) == 4000)
    ok(f"P90: je Modell getrennt (Haiku ohne Daten -> Haelfte, {sch(H, 4096)})", sch(H, 4096) == 2048)
    for _ in range(10):
        am(H, 50)
    ok(f"P90: zwei Modelle getrennt (Haiku 50, Opus 4000: {sch(H, 4096)}, {sch(O, 4096)})", sch(H, 4096) == 50 and sch(O, 4096) == 4000)
    am(O, 0)
    am(O, -5)
    am(O, True)
    am(None, 70)
    ok("P90: ungueltige Werte (0, negativ, bool, ohne Modell) werden nicht gemerkt",
       sch(O, 4096) == 4000 and sch(None, 4096) == 2048)
    # wirkt in der Vorab-Schaetzung: P90 4000 x 40 statt 2048 x 40
    raum_ki.aus_zuruecksetzen()
    for _ in range(10):
        am(O, 1000)
    est = 100 * 40 + 1000 * 40
    ok(f"Vorab mit Daten: Schaetzung nutzt P90 (1000) statt Haelfte ({est})",
       raum_ki.schwer_zu_teuer(cfgv(st0 + est), O, H, 300, 4096) is False and raum_ki.schwer_zu_teuer(cfgv(st0 + est - 1), O, H, 300, 4096) is True)
    # tokens_buchen merkt die Ausgabe je Modell, auch nach Neustart (Zeile in setting, ohne Migration)
    raum_ki.aus_zuruecksetzen()
    for _ in range(10):
        raum_ki.tokens_buchen(BB, day, types.SimpleNamespace(input_tokens=5, output_tokens=321), O, H)
    ok(f"P90: tokens_buchen merkt die Ausgabe-Tokens je Modell ({sch(O, 4096)})", sch(O, 4096) == 321 and sch(H, 4096) == 2048)
    raum_ki._aus = None                             # wie nach einem Neustart: aus der Zeile laden
    ok(f"P90: nach Neustart aus der Datenbank gelesen ({sch(O, 4096)})", sch(O, 4096) == 321)
    # Pruefung: kaputter oder fremder Inhalt in der Zeile -> Rueckfall, kein Fehler, danach wird wieder gemerkt
    for roh in ("{kaputt", "[1, 2, 3]", json.dumps({O: "x", H: [1, "2", None, -1, True, 3.5] * 3})):
        with connect() as c, c:
            c.execute("INSERT OR REPLACE INTO setting (k, v) VALUES (?, ?)", (raum_ki.AUS_KEY, roh))
        raum_ki._aus = None
        ok(f"P90: kaputter Inhalt in der Zeile -> Rueckfall ({roh[:20]})", sch(O, 4096) == 2048 and sch(H, 4096) == 2048)
        am(O, 77)
        ok("P90: nach kaputtem Inhalt wird wieder gemerkt", raum_ki._aus.get(O) == [77])
    # hoechstens AUS_MODELLE Modelle (aeltestes faellt heraus)
    raum_ki.aus_zuruecksetzen()
    for i in range(raum_ki.AUS_MODELLE + 3):
        am(f"modell-{i}", 10)
    with connect() as c:
        gesp = json.loads(c.execute("SELECT v FROM setting WHERE k=?", (raum_ki.AUS_KEY,)).fetchone()[0])
    ok(f"P90: hoechstens {raum_ki.AUS_MODELLE} Modelle im Speicher und in der Zeile ({len(gesp)})",
       len(raum_ki._aus) == raum_ki.AUS_MODELLE and len(gesp) == raum_ki.AUS_MODELLE and "modell-0" not in gesp)
    raum_ki.aus_zuruecksetzen()



def part_vorab(dev_i):
    """3260 Nachtrag: Opus-Aufruf wird vor dem Aufruf gegen die Monats-Notbremse geschaetzt (im Prozess, Attrappe)."""
    from saga import ai_units, raum_ki, raum_konto
    from raumdisplay_sprache import msg, tu, text
    raum_ki.aus_zuruecksetzen()                 # ohne Daten: Rueckfall Haelfte von max_tokens
    with connect() as c:
        stand = raum_konto.monat_tokens(c, ai_units.today()[:8] + "01")
    try:
        # genug Luft: der Aufruf geht an Opus
        raum_cfg(model_schwer="claude-opus-5-5", quota_day=0, quota_month_tokens=stand + 50_000_000)
        wait()
        reset()
        skript(msg(tu("schwere_frage"), stop="tool_use"), msg(text("Das ist die gruendliche Antwort.")))
        s, d = inproc(dev_i, {"text": "Wie viel Zinsen zahle ich bei 200000 Euro"})
        mod = [x["body"]["model"] for x in anfragen()]
        ok(f"Vorab: genug Platz unter der Grenze -> Runde 2 an das Modell fuer schwere Fragen ({mod})",
           s == 200 and mod == ["claude-haiku-5-5", "claude-opus-5-5"] and d.get("sagen") == "Das ist die gruendliche Antwort.", d)
        with connect() as c:
            stand = raum_konto.monat_tokens(c, ai_units.today()[:8] + "01")
        # knapp darunter: Anfrage startet (Stand < Grenze), der Opus-Aufruf (>= 163840 geschaetzt) passt nicht mehr
        raum_cfg(quota_month_tokens=stand + 100_000)
        wait()
        reset()
        skript(msg(tu("schwere_frage"), stop="tool_use"), msg(text("Das sagt das Hauptmodell.")))
        s, d = inproc(dev_i, {"text": "Wie viel Zinsen zahle ich bei 200000 Euro"})
        rq = anfragen()
        mod = [x["body"]["model"] for x in rq]
        ok(f"Vorab: Aufruf wuerde die Grenze reissen -> Hauptmodell antwortet, keine Sackgasse ({s}, {mod})",
           s == 200 and mod == ["claude-haiku-5-5", "claude-haiku-5-5"] and d.get("sagen") == "Das sagt das Hauptmodell."
           and not d.get("grund"), d)
        ok("Vorab: gebremste Runde ohne Opus-Einstellungen (effort low, max_tokens des Hauptmodells)",
           len(rq) == 2 and rq[1]["body"].get("output_config") == {"effort": "low"} and rq[1]["body"].get("max_tokens") == raum_ki.MAX_TOKENS)
        # ruft das Hauptmodell schwere_frage nach der Bremse erneut: Fehler-Ergebnis, kein neuer Anlauf
        reset()
        skript(msg(tu("schwere_frage"), stop="tool_use"), msg(tu("schwere_frage"), stop="tool_use"), msg(text("Gut.")))
        s, d = inproc(dev_i, {"text": "Wie viel Zinsen zahle ich bei 200000 Euro"})
        mod = [x["body"]["model"] for x in anfragen()]
        ok(f"Vorab: erneuter schwere_frage-Aufruf nach der Bremse bleibt beim Hauptmodell ({mod})",
           s == 200 and d.get("sagen") == "Gut." and "claude-opus-5-5" not in mod, d)
    finally:
        raum_cfg(model_schwer="", quota_day=200, quota_month_tokens=0)
        wait()


def cleanup():
    from saga.userdata import delete_user_data
    for u in USERS:
        if auth.get_user(u):
            delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_device", "ai_units", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rk-%'")


def main():
    prev = dict(auth.settings(fresh=True).get("raum") or {})
    cleanup()
    proc = subprocess.Popen([sys.executable, os.path.join(rs.HERE, "fakeanthropic.py"), str(rs.FP.port), ",".join((KEY, OWN, OWN_WS))],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                socket.create_connection((rs.FP.hostname, rs.FP.port), timeout=0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        for u in (A, BB, C):
            auth.create_user(u, PW, u)
        auth.create_user(ADM, PW, "Raum Admin", is_admin=True)
        raum_cfg(enabled=True, groups=[], api_key=KEY, model="claude-haiku-5-5", quota_day=200, quota_month_tokens=0)
        wait()
        _, tok_b = display(BB, "Bert-Tag")
        _, tok_b2 = display(BB, "Bert-Monat")
        _, tok_a = display(A, "Anna-Eigen")
        _, tok_k = display(A, "Anna-Kaputt")
        _, tok_c = display(C, "Cora")
        part_api()
        part_typ()
        part_tag(tok_b)
        part_monat(tok_b2)
        part_eigen(tok_a, tok_c)
        part_kaputt(tok_k)
        part_darf(tok_k)
        raum_cfg(quota_day=200, quota_month_tokens=0)
        part_gewicht()
        from saga import raum
        did_i, tok_i = display(BB, "Bert-Prozess")
        dev_i, _, _ = raum.aufloesen(tok_i)
        part_inproc(dev_i)
        part_vorab(dev_i)
        time.sleep(1)
        part_unsichtbar()
        ok(f"Attrappe: keine Verstoesse ({fehler()})", fehler() == [])
    finally:
        proc.terminate()
        auth.save_setting("raum", dict(prev or auth.DEFAULTS["raum"], api_key=""), clear=() if prev.get("api_key") else ("api_key",))
        cleanup()
    r = rs.res
    print(f"\nRaumdisplay Kontingent (2963) {sum(r)}/{len(r)}", "- ALLES GRUEN" if r and all(r) else "- FEHLER", flush=True)
    return 0 if r and all(r) else 1


if __name__ == "__main__":
    sys.exit(main())
