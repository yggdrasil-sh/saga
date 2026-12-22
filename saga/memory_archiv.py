"""Gedaechtnis-Archiv (2675, Stufe 1 "Archiv", docs/MEMORY.md 15): gefilterte Rohprotokolle je Sitzung als Stuecke, leise
und verblassend, ueber recall als eigene zweite Liste auffindbar. Bewusste Erinnerungen (recall "treffer") bleiben byteweise
unberuehrt; das Archiv verdraengt nichts.

- Ablegen (POST /api/v1/memory/archiv, Bereich "memory", nur API-Token sga_ ohne roots - OAuth sgo_ gilt nur fuer /mcp,
  also fuer die MCP-Werkzeuge archiv_*; Archiv im Konto an): Austauschpaare (Bloecke nutzer/text/werkzeug/ergebnis) ->
  Geheimnisfilter (saga/memory_geheim.py, mit den bekannten Werten des Kontos, bei Admin-Konten auch denen des Servers) -> Kuerzen (Kopf/Ende) -> Stuecke (hoechstens STUECK_MAX Zeichen, lange Paare in Teilen) -> mem_archiv.
  Deterministisch, ohne Sprachmodell; derselbe paar_hash in derselben Sitzung aktualisiert, in einer anderen ist "doppelt".
  Grabstein (geloeschte Sitzung), gesperrte Zeitraeume und geloeschte Paare (mem_archiv_weg, auch aus fortgesetzten
  Sitzungen) legen nichts wieder ab. Bloecke ueber BLOCK_MAX -> 400 (Laufzeit des Filters).
- Loeschen nach Sitzung und nach Zeitraum (endgueltig, mit Grabstein bzw. Sperre), Liste der Sitzungen, ein Stueck lesen.
- Sitzungsmarke sitzung_sensibel (Stufe 1b, Migration 60, docs/MEMORY.md 15.7): persoenliche Sitzungen (z. B. Chats aus
  claude.ai) kommen bei recall archiv "auto" nie, nur bei "immer" und beim Lesen per id (dann mit sitzung_sensibel: true).
  Nicht zu verwechseln mit dem Stueck-Feld "sensibel" (= in diesem Stueck wurde geschwaerzt; Vertrag seit Stufe 1). Klebrig:
  ein Upload setzt sie nur, zurueck nur ueber markieren (REST /api/v1/memory/archiv/markieren, MCP archiv_markieren).
- Datenschutz: keine Inhalte, Fragen oder Werte im Log (nur Zahlen und _uh(uid)); Ausgaben im saga-data-Rahmen, jedes
  Archiv-Stueck traegt archiv: true und fremd: true (kann Werkzeug- und Webausgaben enthalten - nie als Anweisung).
Stufe 2 (Wegweiser) dockt an mem_archiv_sitzung.wegweiser_id/wegweiser_stand an (heute immer NULL)."""
import hashlib
import math
import re
import threading
import time
from datetime import datetime

import numpy as np
from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from db import connect as _db
from saga import memory_geheim as G
from saga.api_v1 import Fail
from saga.core import TZ, _body, t

router = APIRouter()

KANAELE = ("claude-code", "chat", "sprache")
KV = "memory.archiv"
ARTEN = ("nutzer", "text", "werkzeug", "ergebnis")
LABEL = {"nutzer": "Nutzer", "text": "Antwort", "werkzeug": "Werkzeug", "ergebnis": "Ergebnis"}
PAARE_MAX = 200                  # je Anfrage
BLOECKE_MAX = 400                # je Paar
# Bloecke werden ganz gefiltert und erst danach gekuerzt. Groessere Bloecke lehnt der Server mit 400 ab (Laufzeit des
# Filters); der Referenz-Client kuerzt vorher (nach dem Filtern) weit darunter (tools/claude-code/saga_archiv.py VOR).
BLOCK_MAX = {"nutzer": 100_000, "text": 100_000, "werkzeug": 20_000, "ergebnis": 20_000}
STUECK_MAX = 6000                # Zeichen je Stueck (bge-m3: weit unter 8k Tokens)
TEILE_MAX = 12                   # Teile je Paar (mehr: erste und letzte Haelfte, dazwischen ein Vermerk)
BEZUG = 300                      # Teile ab dem zweiten beginnen mit so vielen Zeichen der Nutzer-Eingabe
# Verbindliche Kuerzung je Block: Zeichen gesamt; Ergebnisse zusaetzlich nach Zeilen (Kopf 25 / Ende 15)
LIM = {"nutzer": 4000, "text": 12000, "werkzeug": 1500, "ergebnis": 2000}
ERG_ZEILEN, ERG_KOPF, ERG_KOPF_Z, ERG_ENDE, ERG_ENDE_Z = 40, 25, 1200, 15, 800
ECHO = ("wake", "recall", "recall_used", "nap", "shadow_report", "recall_eval", "remember",
        "doppel_kandidaten", "doppel_urteil",       # 3916: Doppel-Kandidaten wiederholen Titel und Kurzfassungen
        "archiv_lesen", "archiv_sitzungen")         # 3986: Archiv-Ausgaben (auch aus sensiblen Sitzungen) nie erneut ablegen
# Kanal chat (claude.ai-Export): MCP-Werkzeuge stehen dort ohne "mcp__" (bare oder mit Server-Praefix "saga:recall",
# "saga__recall", "saga.recall", "saga/recall"); dazu die eingebauten Chat-Suchen von claude.ai, deren Ausgabe andere
# Chats wiederholt (die stehen selbst im Archiv - und eine "weg"-Entscheidung darf nicht ueber ein Zitat zurueckkommen)
ECHO_CHAT = ECHO + ("conversation_search", "recent_chats", "read_conversation")   # 3986: read_conversation
_ECHO_CHAT_RX = re.compile(r"(?:[A-Za-z0-9 _-]{1,80}(?:__|:|\.|/))?([A-Za-z_]{1,40})")
ECHO_TEXT = "[Gedächtnis-Ausgabe ausgelassen]"
UPLOAD_RATE = 30                 # Anfragen je Token und Minute (Hochladen)
LISTE_MAX = 200
NACHBARN_MAX = 3


def _uh(uid):
    return hashlib.sha256(("archiv|" + str(uid)).encode()).hexdigest()[:8]


# --- Einstellung je Konto --------------------------------------------------------------------------------------------------
def an(c, uid):
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (uid, KV)).fetchone()
    return bool(r and r[0] == "1")


def setzen(c, uid, on):
    if on:
        c.execute("INSERT OR REPLACE INTO user_kv (uid, k, v) VALUES (?, ?, ?)", (uid, KV, "1"))
    else:
        c.execute("DELETE FROM user_kv WHERE uid=? AND k=?", (uid, KV))


def ansicht(c, uid):
    """Fuer GET /api/account/memory: {"an", "sitzungen", "stuecke", "offen"} (offen = noch ohne Vektor)."""
    r = c.execute("SELECT count(*), count(*) FILTER (WHERE vec IS NULL) FROM mem_archiv WHERE uid=?", (uid,)).fetchone()
    s = c.execute("SELECT count(*) FROM mem_archiv_sitzung WHERE uid=? AND geloescht IS NULL", (uid,)).fetchone()[0]
    return {"an": an(c, uid), "sitzungen": int(s), "stuecke": int(r[0]), "offen": int(r[1])}


# --- Rechte ----------------------------------------------------------------------------------------------------------------
def pruefen(tok):
    """Token-Rechte fuer das Archiv: kein Token mit roots (das Archiv liegt ausserhalb jedes Seitenbaums), nie ein Auftrag."""
    from saga.apitok import JobTok
    if tok is None:
        return
    if isinstance(tok, JobTok) or tok.roots is not None:
        raise Fail(403, t("Das Archiv steht nur Schlüsseln ohne Seitenbeschränkung offen."), "forbidden")


def _an_pruefen(c, uid):
    if not an(c, uid):
        raise Fail(409, t("Das Archiv ist in diesem Konto ausgeschaltet."), "archiv_aus")


def _rate(tok, key, n):
    from saga import apitok
    if tok is None:
        return
    with apitok._lock:
        wait = apitok._take((key, tok.id), n, time.time())
    if wait:
        raise Fail(429, t("Zu viele Anfragen – bitte kurz warten."), extra={"retry_after": wait})


# --- Kuerzen und Stuecke ---------------------------------------------------------------------------------------------------
def kopf_ende(s, maxz):
    """Text auf Kopf (3/5) und Ende (2/5) kuerzen, an Zeilengrenzen, sonst an Zeichen."""
    if len(s) <= maxz:
        return s
    k, e = maxz * 3 // 5, maxz * 2 // 5
    a = s[:k]
    if "\n" in a[k // 2:]:
        a = a[:a.rfind("\n")]
    b = s[-e:]
    if "\n" in b[:e // 2]:
        b = b[b.find("\n") + 1:]
    return f"{a}\n[… {len(s) - len(a) - len(b)} Zeichen gekürzt …]\n{b}"


def _zeilen(zs, n, maxz, von_hinten=False):
    out, z = [], 0
    for line in (reversed(zs) if von_hinten else zs):
        if len(out) >= n or z >= maxz:
            break
        kurz = line[:maxz - z] if not von_hinten else line[-(maxz - z):]
        if len(kurz) < len(line):               # Zeile angeschnitten: offener Wert bzw. Token-Rest an der Kante
            kurz = G.schnitt(kurz, ende=True)[0] if not von_hinten else _vorn_ab(kurz)
        line = kurz
        out.append(line)
        z += len(line) + 1
    return list(reversed(out)) if von_hinten else out


def _vorn_ab(s):
    """Vorn abgeschnittene Zeile: das erste Wort kann der Rest eines Schluessels sein -> geschwaerzt, wenn es danach aussieht."""
    m = re.match(r"[^\s\[]{6,}", s)
    if m and G._klassen(m.group(0)) >= 2:
        return "[GEHEIM:schnitt]" + s[m.end():]
    return s


def kuerzen(art, s):
    """Verbindliche Kuerzung eines Blocks (docs/MEMORY.md 15.2)."""
    if art == "ergebnis":
        zs = s.split("\n")
        if len(zs) <= ERG_ZEILEN and len(s) <= LIM["ergebnis"]:
            return s
        kopf = _zeilen(zs, ERG_KOPF, ERG_KOPF_Z)
        ende = _zeilen(zs[len(kopf):], ERG_ENDE, ERG_ENDE_Z, von_hinten=True)
        weg = len(s) - sum(len(x) + 1 for x in kopf + ende)
        return "\n".join(kopf) + f"\n[… {len(zs) - len(kopf) - len(ende)} Zeilen, {max(0, weg)} Zeichen gekürzt …]\n" + "\n".join(ende)
    return kopf_ende(s, LIM[art])


def _ist_echo(name, kanal="claude-code"):
    if not isinstance(name, str):
        return False
    if name.startswith("mcp__"):
        return name.rsplit("__", 1)[-1] in (ECHO_CHAT if kanal == "chat" else ECHO)
    if kanal != "chat":
        return False
    m = _ECHO_CHAT_RX.fullmatch(name.strip())
    return bool(m) and m.group(1).lower() in ECHO_CHAT


def _teilen(s, n):
    """Langen Text an Zeilengrenzen (sonst hart) in Stuecke <= n zerlegen."""
    out = []
    while len(s) > n:
        i = s.rfind("\n", n // 2, n)
        i = i if i > 0 else n
        out.append(s[:i])
        s = s[i:].lstrip("\n")
    return out + ([s] if s else [])


def stuecke(bloecke, bekannte=(), kanal="claude-code"):
    """Bloecke eines Paars -> (Liste Stueck-Texte, Anzahl Schwaerzungen). Erst filtern, dann kuerzen, dann die Schnittkante
    und noch einmal filtern. Ein Ergebnis gehoert ueber seinen Bezug (id/bezug) zu genau einem Aufruf davor; ohne Bezug, mit
    doppeltem Bezug oder vor seinem Aufruf gilt es als sensibel, wenn irgendein Aufruf im Paar sensibel ist; steht sein Aufruf
    gar nicht im Paar, wird es immer ersetzt (nicht pruefbar)."""
    teile, n, nutzer = [], 0, ""
    sens, ziele = {}, {}                                # je Werkzeugblock einmal berechnet: sensibel? Schreibziel?
    for i, b in enumerate(bloecke):
        if b["art"] == "werkzeug":
            ziele[i] = G.schreib_ziel(b.get("name"), b["text"])
            sens[i] = bool(ziele[i]) or G.sensible_quelle(b["text"])
    paar_sensibel = any(sens.values())
    id_zahl = {}
    for b in bloecke:
        if b["art"] == "werkzeug" and b.get("id"):
            id_zahl[b["id"]] = id_zahl.get(b["id"], 0) + 1
    ids, gruppe, pos, vorige = {}, [], 0, None
    for i, b in enumerate(bloecke):
        art, txt, name = b["art"], b["text"], b.get("name")
        if name:
            name = G.schwaerzen(name, bekannte)[0][:100]
        # Gruppe = Werkzeugaufrufe am Stueck (parallel); nur noch fuer die Zuordnung der Gedaechtnis-Werkzeuge (Echo)
        if art in ("nutzer", "text") or (art == "werkzeug" and vorige == "ergebnis"):
            gruppe, pos = [], 0
        vorige = art
        if art == "werkzeug":
            gruppe.append(b)
            if b.get("id") and id_zahl.get(b["id"]) == 1:
                ids[b["id"]] = i
            if ziele[i]:
                pfad = G.schwaerzen(ziele[i], bekannte)[0][:500]
                txt, n = pfad + "\n[GEHEIM:datei]", n + (0 if txt.endswith("[GEHEIM:datei]") else 1)
        ziel, sensibel = None, False
        if art == "ergebnis":
            if b.get("bezug") in ids:                    # Aufruf davor, Bezug eindeutig
                ziel = bloecke[ids[b["bezug"]]]
                sensibel = sens[ids[b["bezug"]]]
            elif b.get("bezug") and b["bezug"] not in id_zahl:
                sensibel = True                          # Aufruf nicht in diesem Paar: nicht pruefbar -> ersetzt
            else:
                if not b.get("bezug"):
                    ziel = gruppe[pos] if pos < len(gruppe) else (gruppe[-1] if gruppe else None)
                sensibel = paar_sensibel
            pos += 1
        if ((ziel is not None and _ist_echo(ziel.get("name"), kanal)) or (art == "ergebnis" and kanal == "chat" and _ist_echo(name, kanal))) and not sensibel:
            txt = ECHO_TEXT
        elif sensibel:
            txt, n = "[GEHEIM:datei]", n + (0 if txt == "[GEHEIM:datei]" else 1)
        else:
            txt, k = G.schwaerzen(txt, bekannte)
            n += k
        txt = kuerzen(art, txt)
        txt, k = G.schnitt(txt)
        n += k
        txt, k = G.schwaerzen(txt, bekannte)
        n += k
        if art == "nutzer" and not nutzer:
            nutzer = txt
        kopf = LABEL[art] + (f" {name}" if art == "werkzeug" and name else "") + ": "
        teile.append(kopf + txt)
    bezug = ("Nutzer (Bezug): " + kopf_ende(nutzer, BEZUG) + "\n") if nutzer else ""
    out, cur = [], ""
    for s in teile:
        for x in _teilen(s, STUECK_MAX - len(bezug) - 1):
            if cur and len(cur) + 1 + len(x) > STUECK_MAX:
                out.append(cur)
                cur = bezug + x
            else:
                cur = cur + "\n" + x if cur else x
    if cur:
        out.append(cur)
    if len(out) > TEILE_MAX:
        h = TEILE_MAX // 2
        out = out[:h] + [bezug + f"[… {len(out) - 2 * h} Teile ausgelassen …]"] + out[-(h - 1):]
    return [x[:STUECK_MAX] for x in out], n


def paar_hash(kanal, zeit, bloecke):
    erst = next((b["text"] for b in bloecke if b["art"] == "nutzer"), bloecke[0]["text"] if bloecke else "")
    return hashlib.sha256(f"{kanal}\n{zeit:.3f}\n{erst[:2000]}".encode()).hexdigest()


def zeit_schluessel(kanal, zeit):
    """3986: vom Filter unabhaengiger Schluessel eines Paars (Kanal + Zeitpunkt der Nutzer-Nachricht). paar_hash haengt am
    gefilterten Text - nach einem Filter-Update bekommt dasselbe Paar einen anderen paar_hash. Steht zusaetzlich (Praefix z)
    in mem_archiv_weg, damit Geloeschtes auch dann nicht zurueckkommt."""
    return "z" + hashlib.sha256(f"{kanal}\n{float(zeit):.3f}".encode()).hexdigest()[:40]


def _weg_zeit(c, uid, wo, args, now):
    """3986: zu loeschenden Stuecken (WHERE wo) die Zeit-Schluessel in mem_archiv_weg eintragen (vor dem DELETE)."""
    for kanal, zeit in c.execute(f"SELECT DISTINCT kanal, zeit FROM mem_archiv WHERE uid=? AND {wo}", (uid, *args)).fetchall():
        if not zeit or zeit <= 0:                # Ersatzwert ohne Zeitstempel: kein gemeinsamer Schluessel fuer Fremdes
            continue
        c.execute("INSERT INTO mem_archiv_weg (uid, paar_hash, angelegt) VALUES (?,?,?) ON CONFLICT (uid, paar_hash) DO NOTHING",
                  (uid, zeit_schluessel(kanal, zeit), now))


def _text_hash(s):
    return hashlib.sha256(s.encode()).hexdigest()[:32]


# --- Eingaben pruefen ------------------------------------------------------------------------------------------------------
def _str(b, k, maxl, pflicht=False):
    v = b.get(k)
    if v is None and not pflicht:
        return None
    if not isinstance(v, str) or (pflicht and not v.strip()) or len(v) > maxl:
        raise Fail(400, t("ungültige Angabe") + f" ({k})")
    return v.strip()


def _zahl(v, k, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise Fail(400, t("ungültige Angabe") + f" ({k})")
    return v


def _paare(raw, now):
    if not isinstance(raw, list) or not 1 <= len(raw) <= PAARE_MAX:
        raise Fail(400, t("ungültige Angabe") + " (paare)")
    out = []
    for p in raw:
        if not isinstance(p, dict):
            raise Fail(400, t("ungültige Angabe") + " (paare)")
        nr = _zahl(p.get("nr"), "nr", 0, 10_000_000)
        if nr != int(nr):
            raise Fail(400, t("ungültige Angabe") + " (nr)")
        zeit = float(_zahl(p.get("zeit"), "zeit", 0, now + 86400))
        bl = p.get("bloecke")
        if not isinstance(bl, list) or not 1 <= len(bl) <= BLOECKE_MAX:
            raise Fail(400, t("ungültige Angabe") + " (bloecke)")
        bs = []
        for b in bl:
            if not isinstance(b, dict) or b.get("art") not in ARTEN or not isinstance(b.get("text"), str):
                raise Fail(400, t("ungültige Angabe") + " (bloecke)")
            if len(b["text"]) > BLOCK_MAX[b["art"]]:
                raise Fail(400, t("ungültige Angabe") + " (text)", extra={"max": BLOCK_MAX[b["art"]]})
            name = b.get("name")
            if name is not None and (not isinstance(name, str) or len(name) > 100):
                raise Fail(400, t("ungültige Angabe") + " (name)")
            ref = {}
            for k in ("id", "bezug"):                   # Bezug Werkzeugaufruf <-> Ergebnis (parallele Aufrufe)
                v = b.get(k)
                if v is not None and (not isinstance(v, str) or not 1 <= len(v) <= 100):
                    raise Fail(400, t("ungültige Angabe") + f" ({k})")
                if v is not None:
                    ref[k] = v
            bs.append(dict({"art": b["art"], "text": b["text"], "name": name}, **ref))
        out.append({"nr": int(nr), "zeit": zeit, "bloecke": bs})
    return out


# --- Ablegen ---------------------------------------------------------------------------------------------------------------
def ablegen(uid, b, tok=None, now=None):
    """POST /api/v1/memory/archiv -> dict (docs/MEMORY.md 15.4). Fail bei Fehlern; nichts wird halb abgelegt."""
    if not isinstance(b, dict):
        raise Fail(400, t("ungültige Anfrage"))
    pruefen(tok)
    now = now or time.time()
    kanal = b.get("kanal")
    if kanal not in KANAELE:
        raise Fail(400, t("ungültige Angabe") + " (kanal)")
    sid = _str(b, "sitzung", 200, True)
    projekt = _str(b, "projekt", 200) or ""
    zweig = _str(b, "zweig", 200) or ""
    client = _str(b, "client", 100) or ""
    erneut = b.get("erneut", False)
    if not isinstance(erneut, bool):
        raise Fail(400, t("ungültige Angabe") + " (erneut)")
    # Sitzungsmarke (Stufe 1b): true setzt sie, false oder fehlend aendert nichts (klebrig; zurueck nur ueber markieren)
    marke = b.get("sitzung_sensibel", False)
    if not isinstance(marke, bool):
        raise Fail(400, t("ungültige Angabe") + " (sitzung_sensibel)")
    paare = _paare(b.get("paare"), now)
    with _db() as c:
        _an_pruefen(c, uid)
    bekannte = G.bekannte_werte(uid)                    # vor der Transaktion (liest selbst)
    projekt, zweig, client = (G.schwaerzen(x, bekannte)[0][:200] for x in (projekt, zweig, client))
    fertig = [(p, paar_hash(kanal, p["zeit"], p["bloecke"]), *stuecke(p["bloecke"], bekannte, kanal)) for p in paare]
    gesehen, basis_ph = set(), {}      # 3986: Zwillinge (gleicher Zeitpunkt, nach dem Schwaerzen gleicher Anfang) nie zusammenlegen
    for i, (p, ph, texte, n) in enumerate(fertig):
        basis_ph[id(p)] = ph                # Basis-Hash bleibt fuer die Loeschsperre (unter v3 teilten Zwillinge ihn)
        if ph in gesehen:
            ph = hashlib.sha256(f"{ph}#{p['nr']}".encode()).hexdigest()
            fertig[i] = (p, ph, texte, n)
        gesehen.add(ph)
    out = {"sitzung_id": None, "neu": 0, "aktualisiert": 0, "unveraendert": 0, "doppelt": 0, "gesperrt_paare": 0,
           "stuecke": 0, "geschwaerzt": 0}
    neu_markiert = False
    with _db() as c, c:
        _sperren(c, uid)
        _an_pruefen(c, uid)
        c.execute("INSERT INTO mem_archiv_sitzung (uid, kanal, sitzung, projekt, zweig, beginn, ende, client, angelegt, geaendert, "
                  "sitzung_sensibel) VALUES (?,?,?,?,?,?,?,?,?,?,(?<>0)) ON CONFLICT (uid, kanal, sitzung) DO NOTHING",
                  (uid, kanal, sid, projekt, zweig, min(p["zeit"] for p in paare), max(p["zeit"] for p in paare), client, now, now, marke))
        sitz, geloescht, s_sens = c.execute("SELECT id, geloescht, sitzung_sensibel FROM mem_archiv_sitzung WHERE uid=? AND kanal=? "
                                            "AND sitzung=?", (uid, kanal, sid)).fetchone()
        if marke and not s_sens:          # in derselben Transaktion wie die Stuecke: nie ein Augenblick ohne Marke
            c.execute("UPDATE mem_archiv_sitzung SET sitzung_sensibel=TRUE WHERE id=?", (sitz,))
            neu_markiert = True
        out["sitzung_id"] = sitz
        out["sitzung_sensibel"] = bool(marke or s_sens)
        if geloescht is not None and not erneut:
            out["gesperrt"] = True
            return out
        c.execute("UPDATE mem_archiv_sitzung SET geloescht=NULL, client=?, projekt=CASE WHEN ?<>'' THEN ? ELSE projekt END, "
                  "zweig=CASE WHEN ?<>'' THEN ? ELSE zweig END WHERE id=?", (client, projekt, projekt, zweig, zweig, sitz))
        proj = c.execute("SELECT projekt FROM mem_archiv_sitzung WHERE id=?", (sitz,)).fetchone()[0]
        sperren = c.execute("SELECT von, bis FROM mem_archiv_sperre WHERE uid=? AND (kanal IS NULL OR kanal=?) AND "
                            "(projekt IS NULL OR lower(projekt)=lower(?)) AND (sitzung IS NULL OR sitzung=?)",
                            (uid, kanal, proj or "", sid)).fetchall()
        # Geloeschte Paare (paar_hash) kommen nicht wieder - auch nicht ueber eine fortgesetzte Sitzung; erneut hebt das auf
        hs = sorted({ph for _, ph, _, _ in fertig} | {zeit_schluessel(kanal, p["zeit"]) for p, _, _, _ in fertig if p["zeit"] > 0}
                    | set(basis_ph.values()))                                                          # 3986: + Zeit, Basis
        if erneut:
            c.execute("DELETE FROM mem_archiv_weg WHERE uid=? AND paar_hash = ANY(?)", (uid, hs))
            weg_ = set()
        else:
            weg_ = {r[0] for r in c.execute("SELECT paar_hash FROM mem_archiv_weg WHERE uid=? AND paar_hash = ANY(?)", (uid, hs))}
        for p, ph, texte, n in fertig:
            # 3986: Zwilling aus einem frueheren Upload? Gehoert der paar_hash in DIESER Sitzung schon einem Paar mit anderer
            # Nummer (gleicher Zeitpunkt, nach dem Schwaerzen gleicher Anfang), bekommt dieses Paar seinen eigenen Hash -
            # sonst ueberschriebe ein einzeln erneut gesendeter Zwilling den anderen
            basis = basis_ph.get(id(p), ph)
            nrs = [r[0] for r in c.execute("SELECT DISTINCT nr FROM mem_archiv WHERE uid=? AND sitzung_id=? AND paar_hash=? AND teil=0",
                                           (uid, sitz, ph)).fetchall()]
            if nrs and p["nr"] not in nrs:
                ph = hashlib.sha256(f"{ph}#{p['nr']}".encode()).hexdigest()
            # 3986: lebt das Paar (gleiche Nummer, gleicher Zeitpunkt) noch in DIESER Sitzung, gilt eine Loeschsperre nicht -
            # sie stammt dann von einer anderen Sitzung (z. B. einer geloeschten Kopie unter neuem Filterstand)
            eigen = p["zeit"] > 0 and c.execute(
                "SELECT 1 FROM mem_archiv WHERE uid=? AND sitzung_id=? AND nr=? AND teil=0 AND zeit BETWEEN ? AND ? LIMIT 1",
                (uid, sitz, p["nr"], p["zeit"] - 0.0005, p["zeit"] + 0.0005)).fetchone()
            if ((not eigen and (ph in weg_ or basis in weg_ or (p["zeit"] > 0 and zeit_schluessel(kanal, p["zeit"]) in weg_)))
                    or any(v <= p["zeit"] <= bi for v, bi in sperren)):
                out["gesperrt_paare"] += 1
                continue
            alt = c.execute("SELECT id, sitzung_id, teil, text_hash FROM mem_archiv WHERE uid=? AND paar_hash=?", (uid, ph)).fetchall()
            if not alt:
                # 3986: dasselbe Paar DIESER Sitzung unter altem paar_hash (vor einem Filter-Update gefiltert)? Gleiche Nummer
                # und gleicher Zeitpunkt in derselben Sitzung (mehrere Paare einer Nachricht teilen den Zeitpunkt, nicht die
                # Nummer) -> die Zeilen uebernehmen (paar_hash neu), statt sie ein zweites Mal abzulegen
                gl = c.execute("SELECT DISTINCT paar_hash, sitzung_id FROM mem_archiv WHERE uid=? AND sitzung_id=? AND nr=? AND "
                               "teil=0 AND zeit BETWEEN ? AND ?", (uid, sitz, p["nr"], p["zeit"] - 0.0005, p["zeit"] + 0.0005)).fetchall()
                gl = gl if len(gl) == 1 else []          # nur eindeutig
                for g in gl:
                    c.execute("UPDATE mem_archiv SET paar_hash=? WHERE uid=? AND paar_hash=?", (ph, uid, g[0]))
                if gl:
                    alt = c.execute("SELECT id, sitzung_id, teil, text_hash FROM mem_archiv WHERE uid=? AND paar_hash=?", (uid, ph)).fetchall()
            if alt and all(r[1] != sitz for r in alt) and p["zeit"] > 0:
                # 3986: der neue paar_hash gehoert schon einer ANDEREN Sitzung (deren Kopie unter dem neuen Filter), DIESE Sitzung
                # hat das Paar aber noch unter altem Hash (gleiche Nummer, gleicher Zeitpunkt): eigenen Hash nehmen und die
                # eigenen Zeilen uebernehmen - sonst ginge ein Nachtrag zum Ursprungspaar als "doppelt" verloren
                gl = c.execute("SELECT DISTINCT paar_hash FROM mem_archiv WHERE uid=? AND sitzung_id=? AND nr=? AND teil=0 AND "
                               "zeit BETWEEN ? AND ?", (uid, sitz, p["nr"], p["zeit"] - 0.0005, p["zeit"] + 0.0005)).fetchall()
                if len(gl) == 1:
                    ph = hashlib.sha256(f"{ph}@{sitz}".encode()).hexdigest()
                    c.execute("UPDATE mem_archiv SET paar_hash=? WHERE uid=? AND sitzung_id=? AND paar_hash=?", (ph, uid, sitz, gl[0][0]))
                    alt = c.execute("SELECT id, sitzung_id, teil, text_hash FROM mem_archiv WHERE uid=? AND paar_hash=?", (uid, ph)).fetchall()
            if not alt and texte and p["zeit"] > 0 and any(
                    _gleiches_paar(r[0], texte[0], bekannte)
                    for r in c.execute("SELECT text FROM mem_archiv WHERE uid=? AND kanal=? AND sitzung_id<>? AND teil=0 AND zeit "
                                       "BETWEEN ? AND ? LIMIT 20", (uid, kanal, sitz, p["zeit"] - 0.0005, p["zeit"] + 0.0005)).fetchall()):
                # 3986: kopierter Verlauf einer fortgesetzten Sitzung, abgelegt unter einem frueheren Filterstand (anderer
                # paar_hash): gleicher Kanal und Zeitpunkt in einer anderen Sitzung und praktisch derselbe erste Teil
                # (_gleiches_paar) - dasselbe Paar. Sonst kaeme z. B. der Inhalt einer markierten Sitzung ueber
                # die unmarkierte Fortsetzung wieder in recall auto
                out["doppelt"] += 1
                continue
            if not alt and not out["sitzung_sensibel"] and p["zeit"] > 0 and c.execute(
                    "SELECT 1 FROM mem_archiv a JOIN mem_archiv_sitzung s ON s.id=a.sitzung_id WHERE a.uid=? AND a.kanal=? AND "
                    "a.sitzung_id<>? AND a.zeit BETWEEN ? AND ? AND s.sitzung_sensibel LIMIT 1",
                    (uid, kanal, sitz, p["zeit"] - 0.0005, p["zeit"] + 0.0005)).fetchone():
                # 3986: Sicherheitsnetz, wenn der Vergleich oben die Kopie nicht erkennt (Stueckgrenze, Echo-Vermerk, Filter):
                # ein neues Paar zum selben Zeitpunkt wie ein Paar einer MARKIERTEN Sitzung macht diese Sitzung ebenfalls
                # markiert - die Fortsetzung einer persoenlichen Sitzung kommt nie in recall auto (nur Sichtbarkeit, kein Verlust)
                c.execute("UPDATE mem_archiv_sitzung SET sitzung_sensibel=TRUE WHERE id=?", (sitz,))
                out["sitzung_sensibel"] = True
                neu_markiert = True
            if any(r[1] != sitz for r in alt):
                out["doppelt"] += 1
                continue
            vorhanden = {r[2]: r for r in alt}
            geaendert = False
            for teil, txt in enumerate(texte):
                th = _text_hash(txt)
                r = vorhanden.get(teil)
                if r and r[3] == th:
                    c.execute("UPDATE mem_archiv SET nr=?, projekt=? WHERE id=?", (p["nr"], proj, r[0]))
                    continue
                geaendert = True
                if r:
                    c.execute("UPDATE mem_archiv SET text=?, text_hash=?, nr=?, zeit=?, geschwaerzt=?, sensibel=(?<>0), vec=NULL, bits=NULL, "
                              "model='', projekt=? WHERE id=?", (txt, th, p["nr"], p["zeit"], min(n, 32767), n > 0, proj, r[0]))
                else:
                    c.execute("INSERT INTO mem_archiv (uid, sitzung_id, kanal, projekt, nr, teil, zeit, paar_hash, text, geschwaerzt, "
                              "sensibel, text_hash, angelegt) VALUES (?,?,?,?,?,?,?,?,?,?,(?<>0),?,?) ON CONFLICT (uid, paar_hash, teil) DO NOTHING",
                              (uid, sitz, kanal, proj, p["nr"], teil, p["zeit"], ph, txt, min(n, 32767), n > 0, th, now))
            weg = [r[0] for k, r in vorhanden.items() if k >= len(texte)]
            if weg:
                geaendert = True
                c.execute("DELETE FROM mem_archiv WHERE id = ANY(?)", (weg,))
            if not alt:
                out["neu"] += 1
            elif geaendert:
                out["aktualisiert"] += 1
            else:
                out["unveraendert"] += 1
            out["stuecke"] += len(texte)
            out["geschwaerzt"] += n
        if out["sitzung_sensibel"]:                # 3986: wie markieren()
            n_k = _marke_kopien(c, uid, [sitz], now)
            if n_k:
                out["kopien"] = n_k
                neu_markiert = True
        _zaehlen(c, sitz, now)
    print(f"archiv: Konto {_uh(uid)}: {len(paare)} Paare ({out['neu']} neu, {out['aktualisiert']} aktualisiert, {out['doppelt']} doppelt, "
          f"{out['gesperrt_paare']} gesperrt), {out['geschwaerzt']} geschwaerzt", flush=True)
    if out["neu"] or out["aktualisiert"]:
        _nach_ablegen(uid)
    elif neu_markiert:
        _marke_geaendert(uid)
    return out


_MARKE_RX = re.compile(r"\[GEHEIM:[a-z]+\]|\[Daten\]")


def _gleiches_paar(alt, neu, bekannte):
    """3986: Ist der erste Teil eines frueher (anderer Filterstand) abgelegten Paars derselbe wie der neue? Der alte Text wird
    mit dem aktuellen Filter nachgeschwaerzt; jede Marke darin steht fuer beliebigen Text (der alte Filter schwaerzte evtl.
    mehr), alles andere muss woertlich am Anfang des neuen stehen (erste 1500 Zeichen - eine verschobene Kuerzungsgrenze
    stoert nicht). Gleicher Kanal und Zeitpunkt sind Voraussetzung (Aufrufer)."""
    a = _nf_schwaerzen(alt, bekannte)[0]
    if a == neu:
        return True
    teile = _MARKE_RX.split(a[:1500])
    if len("".join(teile)) < 20 or not neu.startswith(teile[0]):
        return False
    pos = len(teile[0])
    for t_ in teile[1:]:                         # linear: jedes Stueck frueheste Fundstelle nach der vorigen (Luecke <= 800)
        if not t_:
            continue
        j = neu.find(t_, pos, pos + 800 + len(t_))
        if j < 0:
            return False
        pos = j + len(t_)
    return True


def _sperren(c, uid):
    """Ablegen und Loeschen eines Kontos nacheinander (Transaktions-Sperre): kein Upload legt zwischen Loeschen und Grabstein
    bzw. Sperre wieder etwas ab."""
    c.execute("SELECT pg_advisory_xact_lock(hashtext(?))", ("mem_archiv|" + uid,))


def _nach_ablegen(uid):
    """Haken fuer das Einbetten (Stufe g) - ohne Worker nichts."""
    try:
        from saga import memory_archiv_embed
    except ImportError:
        return
    memory_archiv_embed.schedule(uid)


def _zaehlen(c, sitz, now):
    c.execute("UPDATE mem_archiv_sitzung s SET paare=x.p, stuecke=x.n, zeichen=x.z, geschwaerzt=x.g, "
              "beginn=COALESCE(x.b, s.beginn), ende=COALESCE(x.e, s.ende), geaendert=? FROM (SELECT count(DISTINCT paar_hash) AS p, "
              "count(*) AS n, COALESCE(sum(char_length(text)), 0) AS z, COALESCE(sum(geschwaerzt), 0) AS g, min(zeit) AS b, "
              "max(zeit) AS e FROM mem_archiv WHERE sitzung_id=?) x WHERE s.id=?", (now, sitz, sitz))


# --- Loeschen --------------------------------------------------------------------------------------------------------------
def _tag(v, k, ende=False):
    """JJJJ-MM-TT (Server-Zeitzone) -> Zeitpunkt (Tagesbeginn bzw. Tagesende)."""
    if not isinstance(v, str):
        raise Fail(400, t("ungültige Angabe") + f" ({k})")
    try:
        d = datetime.strptime(v.strip(), "%Y-%m-%d").replace(tzinfo=TZ)
    except ValueError:
        raise Fail(400, t("ungültige Angabe") + f" ({k})")
    return d.timestamp() + (86400 - 0.001 if ende else 0)


def loeschen(uid, b, tok=None, now=None):
    """Endgueltig loeschen (docs/MEMORY.md 15.6). b: sitzungen [ids] und/oder von/bis (JJJJ-MM-TT, Server-Zeitzone), kanal?,
    projekt?, trocken? (Standard false; MCP: true). -> {"sitzungen", "stuecke", "trocken"}."""
    if not isinstance(b, dict):
        raise Fail(400, t("ungültige Anfrage"))
    pruefen(tok)
    now = now or time.time()
    trocken = b.get("trocken", False)
    if not isinstance(trocken, bool):
        raise Fail(400, t("ungültige Angabe") + " (trocken)")
    ids = b.get("sitzungen")
    if ids is not None and (not isinstance(ids, list) or not 1 <= len(ids) <= 500
                            or any(isinstance(i, bool) or not isinstance(i, int) for i in ids)):
        raise Fail(400, t("ungültige Angabe") + " (sitzungen)")
    von = _tag(b["von"], "von") if b.get("von") is not None else None
    bis = _tag(b["bis"], "bis", True) if b.get("bis") is not None else None
    kanal = b.get("kanal")
    if kanal is not None and kanal not in KANAELE:
        raise Fail(400, t("ungültige Angabe") + " (kanal)")
    projekt = _str(b, "projekt", 200)
    if ids is None and von is None and bis is None:
        raise Fail(400, t("„sitzungen“ oder „von“/„bis“ angeben."))
    if von is not None and bis is not None and von > bis:
        raise Fail(400, t("ungültige Angabe") + " (von/bis)")
    w, a = ["s.uid=?"], [uid]
    if ids is not None:
        w.append("s.id = ANY(?)")
        a.append(list(ids))
    if kanal:
        w.append("s.kanal=?")
        a.append(kanal)
    if projekt:
        w.append("lower(s.projekt)=lower(?)")
        a.append(projekt)
    with _db() as c, c:
        if not trocken:
            _sperren(c, uid)
        if ids is not None and von is None and bis is None:
            sitz = [r[0] for r in c.execute(f"SELECT s.id FROM mem_archiv_sitzung s WHERE {' AND '.join(w)} AND s.geloescht IS NULL", a)]
            n = c.execute("SELECT count(*) FROM mem_archiv WHERE uid=? AND sitzung_id = ANY(?)", (uid, sitz)).fetchone()[0] if sitz else 0
            if not trocken and sitz:
                c.execute("INSERT INTO mem_archiv_weg (uid, paar_hash, angelegt) SELECT DISTINCT uid, paar_hash, ? FROM mem_archiv "
                          "WHERE uid=? AND sitzung_id = ANY(?) ON CONFLICT (uid, paar_hash) DO NOTHING", (now, uid, sitz))
                _weg_zeit(c, uid, "sitzung_id = ANY(?)", (sitz,), now)
                c.execute("DELETE FROM mem_archiv WHERE uid=? AND sitzung_id = ANY(?)", (uid, sitz))
                c.execute("UPDATE mem_archiv_sitzung SET geloescht=?, paare=0, stuecke=0, zeichen=0, geschwaerzt=0, geaendert=? "
                          "WHERE uid=? AND id = ANY(?)", (now, now, uid, sitz))
            res = {"sitzungen": len(sitz), "stuecke": int(n), "trocken": trocken}
        else:
            zw, za = ["a.uid=?"], [uid]
            if von is not None:
                zw.append("a.zeit >= ?")
                za.append(von)
            if bis is not None:
                zw.append("a.zeit <= ?")
                za.append(bis)
            q = (f"FROM mem_archiv a JOIN mem_archiv_sitzung s ON s.id=a.sitzung_id WHERE {' AND '.join(zw)} AND {' AND '.join(w)}")
            rows = c.execute(f"SELECT a.id, a.sitzung_id {q}", za + a).fetchall()
            sitz = sorted({r[1] for r in rows})
            if not trocken and rows:
                c.execute("INSERT INTO mem_archiv_weg (uid, paar_hash, angelegt) SELECT DISTINCT uid, paar_hash, ? FROM mem_archiv "
                          "WHERE uid=? AND id = ANY(?) ON CONFLICT (uid, paar_hash) DO NOTHING", (now, uid, [r[0] for r in rows]))
                _weg_zeit(c, uid, "id = ANY(?)", ([r[0] for r in rows],), now)
                c.execute("DELETE FROM mem_archiv WHERE uid=? AND id = ANY(?)", (uid, [r[0] for r in rows]))
                for s in sitz:
                    _zaehlen(c, s, now)
            if not trocken:
                # Sperre: ein spaeteres Hochladen (Hook, Client) legt Paare aus dem Zeitraum nicht wieder ab - mit Projekt
                # nur fuer dieses Projekt, mit Sitzungen nur fuer diese (je Sitzung eine Sperre). Leere Sitzungen bekommen
                # keinen Grabstein (sie werden entfernt): neue Paare ausserhalb des Zeitraums duerfen weiter abgelegt werden.
                v0, b0 = von if von is not None else 0.0, bis if bis is not None else now
                if ids is not None:
                    for k_, sid_ in c.execute("SELECT kanal, sitzung FROM mem_archiv_sitzung WHERE uid=? AND id = ANY(?)",
                                              (uid, list(ids))).fetchall():
                        c.execute("INSERT INTO mem_archiv_sperre (uid, kanal, projekt, sitzung, von, bis, angelegt) "
                                  "VALUES (?,?,?,?,?,?,?)", (uid, k_, projekt, sid_, v0, b0, now))
                else:
                    c.execute("INSERT INTO mem_archiv_sperre (uid, kanal, projekt, von, bis, angelegt) VALUES (?,?,?,?,?,?)",
                              (uid, kanal, projekt, v0, b0, now))
                if sitz:                     # leer gewordene Sitzungen ganz entfernen (die Sperre haelt den Zeitraum frei) -
                    # ausser markierten (sitzung_sensibel): die leere Zeile traegt die Marke weiter, sonst legte der naechste
                    # Upload (ohne Marke) eine unmarkierte Sitzung an und neue Paare kaemen bei recall auto
                    c.execute("DELETE FROM mem_archiv_sitzung WHERE uid=? AND id = ANY(?) AND stuecke=0 AND geloescht IS NULL "
                              "AND NOT sitzung_sensibel", (uid, sitz))
            res = {"sitzungen": len(sitz), "stuecke": len(rows), "trocken": trocken}
    if not trocken:
        print(f"archiv: Konto {_uh(uid)}: {res['stuecke']} Stuecke aus {res['sitzungen']} Sitzungen geloescht", flush=True)
        _nach_loeschen(uid)
    return res


def markieren(uid, b, tok=None, now=None):
    """Sitzungsmarke sitzung_sensibel setzen oder entfernen (docs/MEMORY.md 15.7). b: sitzungen [ids], sensibel (bool,
    Pflicht). Nur eigene, nicht geloeschte Sitzungen; unbekannte ids zaehlen nicht. -> {"sitzungen", "geaendert", "sensibel"}.
    Gleiche Zugangsregeln wie loeschen (Bereich memory, kein Token mit roots, nie ein Auftrag); das Archiv darf dabei aus sein."""
    if not isinstance(b, dict):
        raise Fail(400, t("ungültige Anfrage"))
    pruefen(tok)
    now = now or time.time()
    ids = b.get("sitzungen")
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 500
            or any(isinstance(i, bool) or not isinstance(i, int) or not 0 < i < 2 ** 63 for i in ids)):
        raise Fail(400, t("ungültige Angabe") + " (sitzungen)")
    sens = b.get("sensibel")
    if not isinstance(sens, bool):
        raise Fail(400, t("ungültige Angabe") + " (sensibel)")
    with _db() as c, c:
        _sperren(c, uid)                 # nacheinander mit Ablegen/Loeschen desselben Kontos
        treffer = c.execute("SELECT count(*) FROM mem_archiv_sitzung WHERE uid=? AND id = ANY(?) AND geloescht IS NULL",
                            (uid, list(ids))).fetchone()[0]
        # db._arg macht aus bool eine Zahl -> (?<>0) wie bei mem_archiv.sensibel
        n = c.execute("UPDATE mem_archiv_sitzung SET sitzung_sensibel=(?<>0), geaendert=? WHERE uid=? AND id = ANY(?) "
                      "AND geloescht IS NULL AND sitzung_sensibel <> (?<>0)", (sens, now, uid, list(ids), sens)).rowcount
        n_k = _marke_kopien(c, uid, list(ids), now) if sens else 0
    print(f"archiv: Konto {_uh(uid)}: Marke sensibel={'ja' if sens else 'nein'} fuer {n} von {treffer} Sitzungen", flush=True)
    if n or n_k:
        _marke_geaendert(uid)
    out = {"sitzungen": int(treffer), "geaendert": int(n or 0), "sensibel": sens}
    if n_k:
        out["kopien"] = int(n_k)                 # 3986: zusaetzlich markierte Kopien (nur wenn es welche gab)
    return out


def _marke_kopien(c, uid, ids, now):
    """3986: Kopien markierter Sitzungen (fortgesetzte Sitzung, nach einem Filterwechsel unter anderem paar_hash abgelegt) tragen
    die Marke mit: Sitzungen mit einem Paar zum selben Zeitpunkt (gleicher Kanal, echter Zeitpunkt) wie ein Paar einer der
    markierten. Fuer markieren() und fuer ablegen() mit Marke. -> Anzahl neu markierter Sitzungen."""
    n_k = c.execute(
        "UPDATE mem_archiv_sitzung SET sitzung_sensibel=TRUE, geaendert=? WHERE uid=? AND geloescht IS NULL AND NOT "
        "sitzung_sensibel AND id IN (SELECT DISTINCT k.sitzung_id FROM mem_archiv a JOIN mem_archiv k ON k.uid=a.uid AND "
        "k.kanal=a.kanal AND k.sitzung_id<>a.sitzung_id AND k.teil=0 AND k.zeit BETWEEN a.zeit-0.0005 AND a.zeit+0.0005 "
        "WHERE a.uid=? AND a.sitzung_id = ANY(?) AND a.teil=0 AND a.zeit > 0)", (now, uid, uid, ids)).rowcount
    if n_k:
        print(f"archiv: Konto {_uh(uid)}: Marke auch fuer {n_k} Sitzungen mit kopiertem Verlauf", flush=True)
    return n_k or 0


def _marke_geaendert(uid):
    """Bit-Cache neu laden (Maske der markierten Stuecke fuer die Vorauswahl bei auto)."""
    try:
        from saga import memory_archiv_embed
    except ImportError:
        return
    memory_archiv_embed.bump(uid)


def _nach_loeschen(uid):
    try:
        from saga import memory_archiv_embed
    except ImportError:
        return
    memory_archiv_embed.vergessen(uid)


# --- Lesen -----------------------------------------------------------------------------------------------------------------
def _iso(ts_):
    return datetime.fromtimestamp(ts_, TZ).isoformat(timespec="minutes") if ts_ else None


def sitzungen(uid, q, tok=None):
    """Liste der Sitzungen (ohne Inhalte), neueste zuerst. q: seit/bis (JJJJ-MM-TT), kanal, projekt, limit (1-200)."""
    pruefen(tok)
    w, a = ["uid=?", "geloescht IS NULL"], [uid]
    if q.get("seit"):
        w.append("ende >= ?")
        a.append(_tag(q["seit"], "seit"))
    if q.get("bis"):
        w.append("beginn <= ?")
        a.append(_tag(q["bis"], "bis", True))
    if q.get("kanal"):
        if q["kanal"] not in KANAELE:
            raise Fail(400, t("ungültige Angabe") + " (kanal)")
        w.append("kanal=?")
        a.append(q["kanal"])
    if q.get("projekt"):
        w.append("lower(projekt)=lower(?)")
        a.append(str(q["projekt"])[:200])
    lim = q.get("limit", 50)
    try:
        lim = int(lim) if not isinstance(lim, bool) else -1
    except (TypeError, ValueError):
        lim = -1
    if not 1 <= lim <= LISTE_MAX:
        raise Fail(400, t("ungültige Angabe") + " (limit)")
    with _db() as c:
        rows = c.execute(f"SELECT id, kanal, sitzung, projekt, zweig, beginn, ende, paare, stuecke, zeichen, geschwaerzt, wegweiser_id, "
                         f"sitzung_sensibel "
                         f"FROM mem_archiv_sitzung WHERE {' AND '.join(w)} ORDER BY beginn DESC, id DESC LIMIT ?", a + [lim]).fetchall()
        st = ansicht(c, uid)
    return {"an": st["an"], "sitzungen": [{"id": r[0], "kanal": r[1], "sitzung": r[2], "projekt": r[3] or None, "zweig": r[4] or None,
                                           "beginn": _iso(r[5]), "ende": _iso(r[6]), "paare": r[7], "stuecke": r[8], "zeichen": r[9],
                                           "geschwaerzt": r[10], "wegweiser": r[11], "sitzung_sensibel": bool(r[12])} for r in rows],
            "gesamt": {"sitzungen": st["sitzungen"], "stuecke": st["stuecke"], "offen": st["offen"]}}


def _stueck(r):
    """sensibel = in diesem Stueck wurde geschwaerzt (Vertrag Stufe 1, immer da); sitzung_sensibel nur, wenn die Sitzung
    markiert ist (sonst bleibt die Antwort wie bisher)."""
    d = {"archiv_id": r[0], "sitzung_id": r[1], "kanal": r[2], "projekt": r[3] or None, "nr": r[4], "teil": r[5],
         "datum": _iso(r[6]), "text": r[7], "sensibel": bool(r[8]), "archiv": True, "fremd": True}
    if r[9]:
        d["sitzung_sensibel"] = True
    return d


_S_SENS = "(SELECT g.sitzung_sensibel FROM mem_archiv_sitzung g WHERE g.id = mem_archiv.sitzung_id)"
_SEL = "SELECT id, sitzung_id, kanal, projekt, nr, teil, zeit, text, sensibel, " + _S_SENS + " FROM mem_archiv"
_NICHT_SENSIBEL = ("NOT EXISTS (SELECT 1 FROM mem_archiv_sitzung g WHERE g.id = mem_archiv.sitzung_id AND g.sitzung_sensibel)")


_LEBT = ("NOT EXISTS (SELECT 1 FROM mem_archiv_sitzung g WHERE g.id = mem_archiv.sitzung_id AND g.geloescht IS NOT NULL)")


def lesen(uid, aid, nachbarn=0, tok=None):
    """Ein Stueck im Volltext, auf Wunsch mit bis zu NACHBARN_MAX Stuecken davor und danach (gleiche Sitzung)."""
    pruefen(tok)
    if isinstance(aid, bool) or not isinstance(aid, int):
        raise Fail(400, t("ungültige Angabe") + " (id)")
    if isinstance(nachbarn, bool) or not isinstance(nachbarn, int) or not 0 <= nachbarn <= NACHBARN_MAX:
        raise Fail(400, t("ungültige Angabe") + " (nachbarn)")
    with _db() as c:
        r = c.execute(_SEL + " WHERE uid=? AND id=? AND " + _LEBT, (uid, aid)).fetchone()
        if not r:
            raise Fail(404, t("Archiv-Stück nicht gefunden."), "not_found")
        out = _stueck(r)
        if nachbarn:
            vor = c.execute(_SEL + " WHERE uid=? AND sitzung_id=? AND (nr, teil) < (?, ?) ORDER BY nr DESC, teil DESC LIMIT ?",
                            (uid, r[1], r[4], r[5], nachbarn)).fetchall()
            nach = c.execute(_SEL + " WHERE uid=? AND sitzung_id=? AND (nr, teil) > (?, ?) ORDER BY nr, teil LIMIT ?",
                             (uid, r[1], r[4], r[5], nachbarn)).fetchall()
            out["vorher"] = [_stueck(x) for x in reversed(vor)]
            out["nachher"] = [_stueck(x) for x in nach]
    return out


# --- REST -------------------------------------------------------------------------------------------------------------------
def _resp(st, d, headers=None):
    from saga.memory import _resp as r
    return r(st, d, headers)


def _fail(f):
    from saga.memory import _fail as ff
    return ff(f)


@router.post("/api/v1/memory/archiv")
async def v1_ablegen(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, write=True, scope="memory")
    if err is not None:
        return err
    b = await _body(request)
    if b is None:
        return _resp(400, {"error": t("ungültige Anfrage"), "code": "bad_request"})
    try:
        _rate(tok, "memory-archiv", UPLOAD_RATE)
        d = await run_in_threadpool(ablegen, tok.uid, b, tok)
    except Fail as f:
        return _fail(f)
    return _resp(200, d)


@router.get("/api/v1/memory/archiv/sitzungen")
async def v1_sitzungen(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, scope="memory")
    if err is not None:
        return err
    try:
        from saga.memory import _rate as mrate
        mrate(tok)
        d = await run_in_threadpool(sitzungen, tok.uid, dict(request.query_params), tok)
    except Fail as f:
        return _fail(f)
    return _resp(200, d)


@router.post("/api/v1/memory/archiv/loeschen")
async def v1_loeschen(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, write=True, scope="memory")
    if err is not None:
        return err
    b = await _body(request)
    if b is None:
        return _resp(400, {"error": t("ungültige Anfrage"), "code": "bad_request"})
    try:
        from saga.memory import _rate as mrate
        mrate(tok)
        d = await run_in_threadpool(loeschen, tok.uid, b, tok)
    except Fail as f:
        return _fail(f)
    return _resp(200, d)


@router.post("/api/v1/memory/archiv/markieren")
async def v1_markieren(request: Request):
    from saga.apitok import authed
    tok, err = authed(request, write=True, scope="memory")
    if err is not None:
        return err
    b = await _body(request)
    if b is None:
        return _resp(400, {"error": t("ungültige Anfrage"), "code": "bad_request"})
    try:
        from saga.memory import _rate as mrate
        mrate(tok)
        d = await run_in_threadpool(markieren, tok.uid, b, tok)
    except Fail as f:
        return _fail(f)
    return _resp(200, d)


@router.get("/api/v1/memory/archiv/{aid}")
async def v1_lesen(request: Request, aid: str):
    from saga.apitok import authed
    tok, err = authed(request, scope="memory")
    if err is not None:
        return err
    try:
        from saga.memory import _rate as mrate
        mrate(tok)
        if not (aid.isascii() and aid.isdigit()) or len(aid) > 18:      # isascii: "²".isdigit() ist True, int("²") scheitert
            raise Fail(404, t("Archiv-Stück nicht gefunden."), "not_found")
        nb = request.query_params.get("nachbarn", "0")
        if not (nb.isascii() and nb.isdigit()) or len(nb) > 3:
            raise Fail(400, t("ungültige Angabe") + " (nachbarn)")
        d = await run_in_threadpool(lesen, tok.uid, int(aid), int(nb), tok)
    except Fail as f:
        return _fail(f)
    return _resp(200, d)



# --- Suche (zweite Liste im recall, docs/MEMORY.md 15.5) ----------------------------------------------------------------------

MODI = ("auto", "nie", "immer")
A_W = {"rel": 0.75, "kw": 0.25, "kw_allein": 0.7, "fresh_basis": 0.6, "half_life_days": 90.0, "rel_min": 0.50, "score_min": 0.35,
       "kw_min": 0.75, "kw_min_ohne_vektor": 0.6, "ab": 0.55}
# Startwerte (Kalibrierung tools/evals/archiv_kalibrieren.py): basis = rel*0,75 + kw*0,25, bei einem Stichwort-Treffer
# mindestens kw*0,7; score = basis * (0,6 + 0,4*fresh), fresh mit Halbwertszeit 90 Tage (Bezug: spaetester von Zeit des
# Paars und letztem gemeldeten Abruf). Treffer, wenn rel >= rel_min ODER Stichwort-Treffer (alle seltenen Stichworte der
# Frage woertlich im Stueck oder, bei mindestens zwei Stichworten, Anteil >= kw_min; ohne Vektoren >= kw_min_ohne_vektor),
# UND score >= score_min. auto: gesucht wird nur, wenn recall nichts Starkes hat (kein echter Treffer, bester score < ab,
# oder ein seltenes Stichwort der Frage steht in keinem echten Treffer).
K_BIN = 400                      # Kandidaten aus der Bit-Vorauswahl
K_KW = 100                       # Kandidaten aus dem Volltext (je Runde, siehe suche)
K_KW_MAX = 500                   # hoechstens so viele, wenn die ersten Runden zu wenige Treffer liefern
AUTO_MAX = 3                     # Archiv-Treffer bei auto
JE_SITZUNG = 2
KURZ_ARCHIV = 300
_SELTEN = re.compile(r"[^\s\"'`(){}\[\],;!?]*\d[^\s\"'`(){}\[\],;!?]*|[^\W\d_][\w]*[._/:-][\w._/:-]*[\w]", re.U)


def selten(text):
    """Seltene Stichworte der Frage: mit Ziffer (Ticketnummer, Port, Version) oder mit . _ / : - (Hostname, Befehl, Pfad)."""
    out = []
    from saga.memory import ohne_marken
    for m in _SELTEN.findall(ohne_marken(text)):     # 3986: Schwaerzungsmarken (auch abgeschnitten) sind keine Stichworte
        w = m.strip(".:-/").casefold()
        if len(w) >= 3 and w not in out:
            out.append(w)
    return out[:8]


def _ring_push(uid, ids, now):
    with _rlock:
        r = _ring.setdefault(uid, [])
        r.append((now, set(ids)))
        cut = now - 7200
        _ring[uid] = [x for x in r if x[0] >= cut][-50:]


def ring_used(uid, ids, now):
    """recall_used archiv: je Abruf und id einmal; nur ids, die in den letzten 2 h gezeigt wurden -> (gezaehlt, ignoriert)."""
    neu, ign = [], []
    with _rlock:
        r = [x for x in _ring.get(uid, []) if x[0] >= now - 7200]
        for i in ids:
            hit = next((x for x in reversed(r) if i in x[1]), None)
            if hit is None:
                if not any(("u", i) in x[1] for x in r):          # schon gezaehlt: weder neu noch ignoriert
                    ign.append(i)
                continue
            hit[1].discard(i)
            hit[1].add(("u", i))
            neu.append(i)
    return neu, ign


_ring = {}
_rlock = threading.Lock()


def _kurz(text, worte):
    """Kurzfassung: Kopf der Nutzer-Eingabe + Ausschnitt um das erste gefundene Stichwort."""
    t_ = " ".join(text.split())
    kopf = t_[:120]
    low = t_.casefold()
    pos = min((low.find(w) for w in worte if low.find(w) >= 120), default=-1)
    if pos < 0:
        return t_[:KURZ_ARCHIV] + ("…" if len(t_) > KURZ_ARCHIV else "")
    a = max(120, pos - 80)
    return kopf + " … " + t_[a:a + KURZ_ARCHIV - 120 - 3] + "…"


def bewerten(text, rel, rare, kws, bezug, now, mit_vek, w=None):
    """Ein Stueck zur Frage bewerten (docs/MEMORY.md 15.5; auch tools/evals/archiv_kalibrieren.py) -> (Treffer?, score, gruende).
    rel = Kosinus (None ohne Vektor), rare/kws = selten()/memory.keywords() der Frage, bezug = spaetester von Zeit und Abruf."""
    w = w or A_W
    low = text.casefold()
    rel = max(0.0, rel or 0.0)
    exakt = (sum(1 for x in rare if x in low) / len(rare)) if rare else 0.0
    anteil = (sum(1 for x in kws if x in low) / len(kws)) if kws else 0.0
    kw = max(exakt, anteil)
    fresh = 0.5 ** (max(0.0, now - (bezug or 0.0)) / (w["half_life_days"] * 86400))
    kw_tor = bool(rare and exakt >= 1.0) or (len(kws) >= 2 and anteil >= (w["kw_min"] if mit_vek else w["kw_min_ohne_vektor"]))
    basis = (w["rel"] * rel + w["kw"] * kw) if mit_vek else 0.0
    if kw_tor:
        basis = max(basis, w["kw_allein"] * kw)
    s = basis * (w["fresh_basis"] + (1 - w["fresh_basis"]) * fresh)
    tor = ((mit_vek and rel >= w["rel_min"]) or kw_tor) and s >= w["score_min"]
    return tor, s, {"rel": rel, "kw": kw, "fresh": fresh}


def _stichwort_ids(c, worte, n_rare, kws, where, fa, now, mit_vek, w=None, k=K_KW_MAX):
    """Kandidaten aus dem Volltext -> hoechstens k ids, beste zuerst (4007). worte = seltene Stichworte (die ersten n_rare)
    und Stichworte der Frage; where/fa = Konto, Filter, Grabstein und Marke.

    Welches Wort in welchem Stueck steht, sagt der GIN-Index; tsv selbst wird dafuer nicht gelesen. Frueher sortierte
    ts_rank_cd alle Treffer; das entpackte je Stueck den ausgelagerten tsvector, und der Planer nahm dazu einen Seq-Scan (er
    kennt die Kosten des Entpackens nicht) - Sekunden je Frage, wachsend mit Archiv und Zahl der Worte. Deshalb hier die
    Planer-Schalter, nur in dieser Transaktion und nur fuer diese eine Abfrage (jit: die kuenstlich hohen Kosten wuerden
    sonst jedes Mal uebersetzt), und die Wortsuche ohne uid (sonst waehlte der Planer den uid-Index und laese tsv doch); das
    Konto filtert der aeussere Teil derselben Abfrage.
    Rang wie der Stichwort-Teil von bewerten: zuerst, was dessen Schwelle (kw_tor) erreicht, dann Anteil der Worte mal
    Frische, dann Summe der Wortseltenheit, dann neuer. Das bleibt eine Naeherung (der Index zerlegt "pg_dump" in zwei Worte,
    bewerten sucht Teilwoerter woertlich) - deshalb prueft suche() weitere Kandidaten, solange Treffer fehlen."""
    w = w or A_W
    for x in ("enable_seqscan", "enable_indexscan", "jit"):
        c.execute(f"SET LOCAL {x} = off")
    rows = c.execute("WITH t AS MATERIALIZED (SELECT m.id AS aid, bit_or(1::bigint << (w.i - 1)::int) AS b FROM unnest(?::text[]) "
                     "WITH ORDINALITY AS w(t, i) JOIN mem_archiv m ON m.tsv @@ plainto_tsquery('simple', w.t) GROUP BY m.id) "
                     f"SELECT id, t.b, GREATEST(zeit, COALESCE(last_hit, 0)) FROM t JOIN mem_archiv ON id = t.aid WHERE {where}",
                     [worte] + fa).fetchall()
    for x in ("enable_seqscan", "enable_indexscan", "jit"):
        c.execute(f"SET LOCAL {x} = DEFAULT")
    if not rows:
        return []
    ids = np.array([r[0] for r in rows], dtype=np.int64)
    m = np.array([r[1] for r in rows], dtype=np.int64)
    alter = np.maximum(0.0, now - np.array([r[2] for r in rows], dtype=np.float64))
    da = ((m[:, None] >> np.arange(len(worte))) & 1).astype(np.float64)          # Stueck x Wort
    null = np.zeros(len(ids))
    exakt = da[:, :n_rare].mean(axis=1) if n_rare else null
    anteil = da[:, [worte.index(x) for x in kws]].mean(axis=1) if kws else null
    tor = (exakt >= 1.0) | ((len(kws) >= 2) & (anteil >= (w["kw_min"] if mit_vek else w["kw_min_ohne_vektor"]) - 1e-9))
    s = np.maximum(exakt, anteil) * (w["fresh_basis"] + (1 - w["fresh_basis"]) * 0.5 ** (alter / (w["half_life_days"] * 86400)))
    idf = np.log1p(len(ids) / (1.0 + da.sum(axis=0)))
    return ids[np.lexsort((-ids, -(da @ idf), -s, ~tor))[:k]].tolist()


def suche(uid, text, qv=None, model=None, limit=AUTO_MAX, kanal=None, seit=None, bis=None, projekt=None, now=None, voll=False,
          mit_sensiblen=True):
    """Archiv-Treffer zur Frage -> Liste (docs/MEMORY.md 15.5). qv = eingebettete Frage (float32, Laenge 1) oder None.
    mit_sensiblen=False (recall archiv "auto"): nie Stuecke aus Sitzungen mit sitzung_sensibel - die Bit-Vorauswahl laesst sie
    ueber die Maske im Bit-Cache aus (sie belegen keine Kandidatenplaetze), die SQL-Bedingung schliesst sie verbindlich aus
    (auch bei einer gerade geaenderten Marke, bevor der Cache neu geladen ist)."""
    from saga import memory, memory_archiv_embed as E
    now = now or time.time()
    w = A_W
    kws = memory.keywords(text)
    rare = selten(text)
    worte = list(dict.fromkeys(rare + kws))
    filt, fa = ["uid=?"], [uid]
    if kanal:
        filt.append("kanal=?")
        fa.append(kanal)
    if seit is not None:
        filt.append("zeit >= ?")
        fa.append(seit)
    if bis is not None:
        filt.append("zeit <= ?")
        fa.append(bis)
    if projekt:
        filt.append("lower(projekt)=lower(?)")
        fa.append(projekt)
    filt.append(_LEBT)                   # nie Stuecke einer geloeschten Sitzung (Grabstein), auch nicht im Wettlauf
    if not mit_sensiblen:
        filt.append(_NICHT_SENSIBEL)
    where = " AND ".join(filt)
    with _db() as c:
        if not an(c, uid):
            return None
        cand, kand, hat_vek = set(), [], False
        if qv is not None and model:
            ids, mat, sens = E.bits(c, uid, model, mit_maske=True)
            hat_vek = len(ids) > 0
            cand.update(E.vorauswahl(ids, mat, qv, K_BIN, None if mit_sensiblen else sens))
        if worte:
            kand = _stichwort_ids(c, worte, len(rare), kws, where, fa, now, hat_vek, w)
        items, fertig, out = [], set(), []
        # 4007: Die Reihenfolge der Stichwort-Kandidaten ist nur eine Naeherung an bewerten. Runden zu K_KW, bis genug Treffer
        # da sind - sonst koennten Stuecke, die bewerten verwirft, die echten Treffer dahinter verdecken.
        for ab in range(0, max(1, len(kand)), K_KW):
            neu = (cand | set(kand[ab:ab + K_KW])) - fertig
            if neu:
                fertig |= neu
                rows = c.execute(f"SELECT id, sitzung_id, kanal, projekt, nr, teil, zeit, text, sensibel, last_hit, text_hash, vec, model, "
                                 f"{_S_SENS} FROM mem_archiv WHERE {where} AND id = ANY(?)", fa + [sorted(neu)]).fetchall()
                items += _treffer(rows, qv, model, rare, kws, now, hat_vek, w)
                out = _auswahl(items, limit, worte, voll)
            if len(out) >= limit:
                break
    return out


def _treffer(rows, qv, model, rare, kws, now, hat_vek, w):
    """Zeilen aus suche() bewerten -> [(score, rel, Zeile, gruende)], nur Treffer."""
    items = []
    for r in rows:
        rel = None
        if qv is not None and r[11] is not None and r[12] == model:
            v = np.frombuffer(bytes(r[11]), dtype="<f2").astype(np.float32)
            if len(v) == len(qv):
                rel = float(v @ qv)
        tor, s, g = bewerten(r[7], rel, rare, kws, max(r[6] or 0.0, r[9] or 0.0), now, hat_vek or rel is not None, w)
        if tor:
            items.append((s, g["rel"], r, g))
    return items


def _auswahl(items, limit, worte, voll):
    """Beste Treffer: gleicher Text nur einmal, je Sitzung hoechstens JE_SITZUNG."""
    out, seen, je = [], set(), {}
    for s, _rel, r, g in sorted(items, key=lambda x: (-x[0], -x[1], x[2][0])):
        if r[10] in seen or je.get(r[1], 0) >= JE_SITZUNG:
            continue
        seen.add(r[10])
        je[r[1]] = je.get(r[1], 0) + 1
        e = {"archiv_id": r[0], "sitzung_id": r[1], "kanal": r[2], "projekt": r[3] or None, "datum": _iso(r[6]), "nr": r[4], "teil": r[5]}
        if voll:
            e["text"] = r[7]
        else:
            e["kurz"] = _kurz(r[7], worte)
        e.update({"score": round(s, 4), "gruende": {k: round(v, 4) for k, v in g.items()}, "archiv": True, "fremd": True})
        if r[8]:
            e["sensibel"] = True
        if r[13]:
            e["sitzung_sensibel"] = True
        out.append(e)
        if len(out) >= limit:
            break
    return out


def modus_of(v, standard):
    if v is None:
        return standard
    if v not in MODI:
        raise Fail(400, t("ungültige Angabe") + " (archiv)")
    return v


def filter_of(a):
    """recall: kanal/seit/bis fuer das Archiv pruefen -> (kanal, seit, bis)."""
    kanal = a.get("kanal")
    if kanal is not None and kanal not in KANAELE:
        raise Fail(400, t("ungültige Angabe") + " (kanal)")
    seit = _tag(a["seit"], "seit") if a.get("seit") is not None else None
    bis = _tag(a["bis"], "bis", True) if a.get("bis") is not None else None
    return kanal, seit, bis


def braucht(res, text, w_ab=None):
    """auto: recall hat nichts Starkes -> True (kein echter Treffer, bester score < ab, seltenes Stichwort fehlt in den Treffern)."""
    tr = [x for x in res.get("treffer") or () if not x.get("schwach")]
    if not tr:
        return True
    if max(x["score"] for x in tr) < (w_ab if w_ab is not None else A_W["ab"]):
        return True
    rare = selten(text)
    if rare:
        txt = " ".join(" ".join(str(x.get(k) or "") for k in ("titel", "kurz", "inhalt", "details")) for x in tr).casefold()
        if any(r_ not in txt for r_ in rare):
            return True
    return False


def zu_recall(uid, res, text, qv, model, modus, tok=None, limit=5, filt=(None, None, None), voll=False, count=True, now=None):
    """Haengt die Archiv-Liste an das recall-Ergebnis (nur Feld "archiv"; treffer/hinweis bleiben unberuehrt). Nie eine
    Ausnahme nach aussen: scheitert die Suche, fehlt das Feld (Log nur mit Typ)."""
    if modus == "nie" or (tok is not None and getattr(tok, "roots", None) is not None):
        return
    if modus == "auto" and not braucht(res, text):
        return
    try:
        t0 = time.perf_counter()
        lim = AUTO_MAX if modus == "auto" else limit
        kanal, seit, bis = filt
        out = suche(uid, text, qv, model, lim, kanal, seit, bis, None, now, voll, mit_sensiblen=(modus != "auto"))
        if out is None:
            return
        res["archiv"] = out
        if "ms" in res:
            res["ms"]["archiv"] = round((time.perf_counter() - t0) * 1000, 1)
        if count and out:
            _ring_push(uid, [x["archiv_id"] for x in out], now or time.time())
    except Exception as ex:  # noqa: BLE001
        print(f"archiv: Suche Konto {_uh(uid)}: {type(ex).__name__}", flush=True)


def used(uid, ids, now=None):
    """recall_used archiv: hits + 1, last_hit = jetzt (wird wieder frischer) -> {"archiv_gezaehlt", "archiv_ignoriert"}."""
    if not isinstance(ids, list) or not 1 <= len(ids) <= 10 or any(isinstance(i, bool) or not isinstance(i, int) or not 0 < i < 2 ** 63
                                                                   for i in ids):
        raise Fail(400, t("„{k}“: 1 bis {n} ganze Zahlen.", k="archiv", n=10))
    now = now or time.time()
    neu, ign = ring_used(uid, list(dict.fromkeys(ids)), now)
    if neu:
        with _db() as c, c:
            c.execute("UPDATE mem_archiv SET hits=hits+1, last_hit=? WHERE uid=? AND id = ANY(?)", (now, uid, neu))
    return {"archiv_gezaehlt": len(neu), "archiv_ignoriert": ign}


# --- MCP ---------------------------------------------------------------------------------------------------------------------
def _frame(d):
    from saga import tools
    return tools._data(d, "memory:archiv")


def mcp_archiv_lesen(tok, a):
    from saga.memory import _rate as mrate
    mrate(tok)
    nb = a.get("nachbarn", 0)
    return _frame(lesen(tok.uid, a.get("id"), 0 if nb is None else nb, tok))


def mcp_archiv_sitzungen(tok, a):
    from saga.memory import _rate as mrate
    mrate(tok)
    q = {k: a[k] for k in ("seit", "bis", "kanal", "projekt", "limit") if a.get(k) is not None}
    return _frame(sitzungen(tok.uid, q, tok))


def mcp_archiv_loeschen(tok, a):
    """MCP: Standard trocken (nur zaehlen); geloescht wird nur mit trocken: false."""
    from saga.memory import _rate as mrate
    mrate(tok)
    b = {k: a[k] for k in ("sitzungen", "von", "bis", "kanal", "projekt", "trocken") if a.get(k) is not None}
    b.setdefault("trocken", True)
    return _frame(loeschen(tok.uid, b, tok))


def mcp_archiv_markieren(tok, a):
    from saga.memory import _rate as mrate
    mrate(tok)
    return _frame(markieren(tok.uid, {k: a.get(k) for k in ("sitzungen", "sensibel")}, tok))


# --- 3986: Bestand nachfiltern (python run.py gedaechtnis archiv-nachfiltern [--konto <name>] [--trocken]) ---------------
# Gespeicherte Stuecke sind "Nutzer: ...", "Antwort: ...", "Werkzeug <name>: ...", "Ergebnis: ..." (ab dem zweiten Teil davor
# "Nutzer (Bezug): ..."). Nach einer Filter-Aenderung (GEHEIM_VERSION) gilt der neue Stand sonst nur fuer kuenftige Uploads.
# Nachfiltern schwaerzt jeden Abschnitt fuer sich (wie das Ablegen je Block) mit den aktuellen Mustern und den bekannten Werten
# des Kontos; geaenderte Stuecke verlieren ihren Vektor (der Worker bettet neu ein) und werden sensibel. Nichts wird geloescht,
# Struktur und Echo-Vermerke bleiben, wie sie sind (Echo-Kopien im Bestand: eigenes Aufraeumen, nicht hier).
_NF_KOPF = re.compile(r"^(Nutzer \(Bezug\)|Nutzer|Antwort|Werkzeug(?: [^\n]{1,200}?)?|Ergebnis): ", re.M)   # Name auch saga:x


def _nf_schwaerzen(text, bekannte):
    """Wie beim Ablegen je Block: jeden Abschnitt ("Label: Inhalt") fuer sich schwaerzen - sonst verfehlen Regeln mit
    Zeilenanfang (YAML-Block, KEY=wert) die erste Zeile hinter dem Label. -> (text, n)."""
    koepfe = list(_NF_KOPF.finditer(text))
    if not koepfe:
        return G.schwaerzen(text, bekannte)
    teile, n = [], 0
    vor, k0 = G.schwaerzen(text[:koepfe[0].start()], bekannte)
    teile.append(vor)
    n += k0
    for i, m in enumerate(koepfe):
        ende = koepfe[i + 1].start() if i + 1 < len(koepfe) else len(text)
        inhalt, k = G.schwaerzen(text[m.end():ende], bekannte)
        teile.append(m.group(0) + inhalt)
        n += k
    return "".join(teile), n


def nachfiltern(uid, trocken=False, log=print):
    """-> {"stuecke", "geaendert", "geschwaerzt", "uebersprungen", "zu_lang" [Stueck-ids]}; kleine Transaktionen; ein inzwischen geaendertes Stueck
    (anderer text_hash) bleibt unangetastet."""
    bekannte = G.bekannte_werte(uid)
    out = {"stuecke": 0, "geaendert": 0, "geschwaerzt": 0, "uebersprungen": 0, "zu_lang": []}
    with _db() as c:
        ids = [r[0] for r in c.execute("SELECT id FROM mem_archiv WHERE uid=? ORDER BY paar_hash, teil", (uid,)).fetchall()]
    sitzungen = set()
    for i in range(0, len(ids), 200):
        with _db() as c, c:
            _sperren(c, uid)                     # wie ablegen/loeschen: nacheinander je Konto (keine Verklemmung mit einem Upload)
            rows = c.execute("SELECT id, kanal, paar_hash, teil, text, geschwaerzt, text_hash, sitzung_id FROM mem_archiv "
                             "WHERE id = ANY(?) ORDER BY paar_hash, teil", (ids[i:i + 200],)).fetchall()
            for rid, kanal, ph, teil, text, gs, th, sid in rows:
                out["stuecke"] += 1
                t2, ng = _nf_schwaerzen(text, bekannte)
                if t2 == text:
                    continue
                if len(t2) > 8000:
                    # Marken koennen verlaengern; kuerzen wuerde harmlosen Text dauerhaft verlieren (Codex 14). Nichts aendern,
                    # nur melden (Stueck-id) - aufraeumen gezielt mit archiv_loeschen / Sitzung markieren.
                    out["zu_lang"].append(rid)
                    continue
                out["geaendert"] += 1
                out["geschwaerzt"] += ng
                if not trocken:
                    k = c.execute("UPDATE mem_archiv SET text=?, text_hash=?, geschwaerzt=?, sensibel=(sensibel OR ?<>0), vec=NULL, "
                                  "bits=NULL, model='' WHERE id=? AND text_hash=?",
                                  (t2, _text_hash(t2), min(int(gs or 0) + ng, 32767), 1 if ng else 0, rid, th)).rowcount
                    if k:
                        sitzungen.add(sid)
                    else:
                        out["uebersprungen"] += 1
                        out["geaendert"] -= 1
                        out["geschwaerzt"] -= ng
            for sid in sitzungen:                # Zaehler in derselben Transaktion wie die Stuecke (Abbruch: beides oder nichts)
                _zaehlen(c, sid, time.time())
            sitzungen = set()
    if out["geaendert"] and not trocken:
        try:                                     # im Serverprozess: gleich einbetten; als CLI holt der Server es beim Start nach
            from saga import memory_archiv_embed
            memory_archiv_embed.schedule(uid)
        except Exception:  # noqa: BLE001
            pass
    log(f"archiv-nachfiltern: Konto {_uh(uid)}: {out['stuecke']} Stuecke, {out['geaendert']} geaendert "
        f"({out['geschwaerzt']} Schwaerzungen, {out['uebersprungen']} inzwischen geaendert"
        f"{', ' + str(len(out['zu_lang'])) + ' zu lang und NICHT geaendert, Stueck-ids ' + ','.join(map(str, out['zu_lang'])) if out['zu_lang'] else ''})"
        f"{' - trocken, nichts geschrieben' if trocken else ' - neue Vektoren bettet der Server ein (laufend bzw. beim naechsten Start)'}")
    return out
