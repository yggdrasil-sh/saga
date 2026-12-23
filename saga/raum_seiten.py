"""Raumdisplay: Checklisten-Seiten als Display-Liste (Bugs-DB 3044).

Freigabe je Display in raum_device.einstellungen["seiten"] (JSONB-Schluessel neben "listen" und "kalender", keine
Migration; Lesen, Pruefen und Speichern in saga.raum_daten). Freigebbar ist eine Seite, wenn
  - sie eine normale Seite ist: kind 'page', Format Bloecke, kein Datenbank-Eintrag, keine Vorlage, nicht archiviert oder
    im Papierkorb,
  - das Konto des Displays Schreibrecht hat (eigene Seite oder geteilt mit 'edit'; nur lesen -> nicht freigebbar),
  - sie nicht in einem Gedaechtnis liegt (als memory.db/memory.core gebundene Seite selbst oder darunter, egal welches
    Konto sie gebunden hat - dieselbe Sperre wie fuer Datenbanken, raum_daten.gedaechtnis),
  - und (nur fuer Auswahl und Speichern) mindestens eine Checkliste ausserhalb synchronisierter Kopien hat.
Nur diese eine Seite: Unterseiten, eingebettete Datenbanken und Kopien synchronisierter Bloecke (Inhalt einer anderen
Seite) werden weder gelesen noch geaendert. Chats sind keine Seiten und ueber diesen Weg nicht erreichbar.

Punkte: alle Checklisten-Punkte (Block "checklist" bzw. "list" mit style "checklist", auch verschachtelt) in
Lesereihenfolge, je mit der letzten Ueberschrift davor (header oder Toggle-Ueberschrift; in Spalten und Toggles nur
innerhalb des Behaelters) als Rubrik. Kennung: Zahl aus sha256(Seite, Block-ID, normalisierter Text, n-tes Vorkommen
dieses Textes im Block), 48 Bit - aeltere Displays behandeln sie wie Datenbank-Zeilen als Ganzzahl. Der Haken gehoert
nicht dazu (Abhaken aendert die Kennung nicht). Aendert jemand den Text oder verschiebt den Punkt in einen anderen Block,
ist es fuer das Display ein anderer Punkt.

Schreiben (Abhaken, Hinzufuegen, Rueckgaengig) ueber _aendern: gespeicherten Inhalt mit Revision frisch lesen, genau den
einen Punkt per Kennung suchen und aendern, mit der eben gelesenen Revision ueber pages._note_update speichern (Rechte,
Sperre, Versionen, Live-Kanal, Zusammenfuehren mit einer Live-Sitzung, Apps - wie jede Bearbeitung). Aendert sich die
Seite zwischen Lesen und Speichern (409), beginnt es mit dem neuen Stand von vorn (hoechstens VERSUCHE mal); nie wird ein
alter oder unvollstaendig gelesener Stand gespeichert. Gibt es den Punkt im frischen Stand nicht mehr -> Fehler
"konflikt", nichts wird geschrieben. Andere Bloecke bleiben dieselben Objekte (nur die Liste des Punkts aendert sich,
beim Hinzufuegen hoechstens ein neuer Checklisten-Block und die Ueberschrift "Sonstiges").

Hinzufuegen: unter der Rubrik (Ueberschrift mit genau diesem Text, eindeutig), sonst unter "Sonstiges" (letzte
Ueberschrift dieses Namens; fehlt sie, kommt sie ans Ende der Seite, Ebene wie die letzte Ueberschrift der Seite). Der
Punkt landet am Ende der letzten Checkliste direkt unter der Ueberschrift (vor der naechsten Ueberschrift), sonst in
einer neuen Checkliste dort.

Erledigte Punkte auf dem Display (3044, Nachtrag): Abgehakte Punkte bleiben dort ERLEDIGT_MIN_STANDARD Minuten sichtbar
(je Display einstellbar, einstellungen["erledigt_min"], 0 = sofort weg) und verschwinden dann. Die Seite selbst bleibt
unveraendert - sie wird dafuer nie geschrieben. Den Zeitpunkt des Abhakens gibt es in einer Checkliste nicht; der Server
merkt ihn sich je Display in einstellungen["erledigt_seit"] = {<seite>: {<kennung>: <zeit>}} (ohne Migration), egal wo
abgehakt wurde:
  - beim Abhaken am Display: genau (haken_gemerkt),
  - sonst beobachtet: in /zustand (alle 30 s) gilt der Zeitpunkt, an dem der Punkt zum ersten Mal abgehakt gesehen wurde
    (Genauigkeit etwa 30 s). Beim allerersten Blick auf eine Seite (noch kein Eintrag) gilt jeder schon abgehakte Punkt als
    "Zeitpunkt unbekannt" (Wert 0) und ist sofort ausgeblendet.
Wieder aufgehakte oder verschwundene Punkte fallen aus dem Eintrag (aufhaken -> sofort wieder normal). Geschrieben wird
nur bei einer Aenderung, hoechstens SEIT_MAX Punkte je Seite (darueber hinaus ungemerkt = ausgeblendet). Die Kennung haengt
am Text: wer den Text eines abgehakten Punkts aendert (oder ihn in einen anderen Block schiebt), hat fuer das Display
einen neu abgehakten Punkt - er erscheint noch einmal fuer die Dauer.
3060: einstellungen["erledigt_beob"] = {<seite>: <zeit>} haelt fest, seit wann das Display die Seite beobachtet (erster
Blick; Eintraege von vor 3060 bekommen "ab jetzt") - Punkte mit Wert 0 gelten fuer saga.raum_aufraeumen erst ab diesem
Zeitpunkt als abgehakt. Er faellt mit dem Eintrag weg. Die Ablage "Aus ... entfernt" (user_kv raum.ablage.<id>) ist nie
freigebbar (quelle)."""
import contextlib
import hashlib
import html
import json
import re
import unicodedata

from db import connect as _db
from saga import blockedit
from saga.blockedit import heading_level, heading_text, is_checklist, is_copy, norm
from saga.core import _json_load, t
from saga.notes import CONTAINERS, MAX_NEST, _new_block_id, _strip_tags, ensure_ids
from saga.sharing import RANK

TEXT_MAX = 200                  # wie raum_daten.TEXT_MAX
RUBRIK_MAX = 120
RUBRIKEN_MAX = 40               # Rubriken fuer die KI (Kontext)
PUNKTE_MAX = 2000               # Checklisten-Punkte je Seite: darueber kein Hinzufuegen mehr
UP_MAX = 30                     # Ebenen aufwaerts bei der Gedaechtnis-Pruefung
ERLEDIGT_MIN_STANDARD = 60      # Minuten, die ein abgehakter Punkt sichtbar bleibt
ERLEDIGT_MIN_MAX = 1440
ERLEDIGT_ANZEIGE_MAX = 30       # sichtbare erledigte Punkte je Seite im Zustand
SEIT_MAX = 500                  # gemerkte abgehakte Punkte je Seite und Display
VERSUCHE = 4                    # Lesen + Speichern, wenn die Seite dazwischen geaendert wurde
AUFRAEUMEN_UHR = 5              # 3060: abgehakte Punkte markierter Seiten taeglich ab 5:00 Ortszeit des Kontos aufraeumen ...
AUFRAEUMEN_FRIST_H = 8          # ... wenn sie mindestens so viele Stunden abgehakt sind (saga.raum_aufraeumen)


class Fehler(Exception):
    """art: entzogen | nur_lesen | konflikt | voll - raum_daten macht daraus die Antworten."""

    def __init__(self, art):
        super().__init__(art)
        self.art = art


def unter_gedaechtnis(c, nid):
    """Ist nid eine als memory.db/memory.core gebundene Seite (irgendeines Kontos) oder liegt darunter (beliebig tief,
    hoechstens UP_MAX Ebenen; eine Abfrage)?"""
    return bool(c.execute(
        "WITH RECURSIVE up(id, parent_id, d) AS (SELECT id, parent_id, 0 FROM note WHERE id=? UNION ALL "
        "SELECT n.id, n.parent_id, up.d + 1 FROM note n JOIN up ON n.id = up.parent_id WHERE up.d < ?) "
        "SELECT 1 FROM up WHERE CAST(id AS TEXT) IN (SELECT v FROM user_kv WHERE k IN ('memory.db', 'memory.core')) LIMIT 1",
        (nid, UP_MAX)).fetchone())


def ablage_merker(nid):
    """user_kv-Schluessel, der eine Seite als Ablage "Aus ... entfernt" kennzeichnet (3060, saga.raum_aufraeumen)."""
    return f"raum.ablage.{nid}"


def ist_ablage(c, owner, nid):
    """Ist nid eine Ablage abgehakter Punkte (3060)? Sie wird nie als Display-Liste angeboten und nie aufgeraeumt."""
    return bool(c.execute("SELECT 1 FROM user_kv WHERE uid=? AND k=?", (owner, ablage_merker(nid))).fetchone())


def _klar(s, n=TEXT_MAX):
    """Text eines Punkts bzw. einer Ueberschrift ohne Formatierung, Leerraum zusammengefasst."""
    return re.sub(r"\s+", " ", _strip_tags(str(s or ""))).strip()[:n]


def quelle(c, acc, pid, auswahl=False):
    """-> (eigentuemer, rolle, titel, icon, gesperrt) einer freigebbaren Seite fuer acc, sonst None. auswahl: zusaetzlich
    mindestens eine Checkliste (Auswahl und Speichern der Freigabe; das Display zeigt eine Seite ohne Punkte als leer)."""
    if isinstance(pid, bool) or not isinstance(pid, int) or not 0 < pid < 2 ** 63:
        return None
    role = acc.role(pid)
    if RANK.get(role, 0) < RANK["edit"]:
        return None
    owner = acc.owner(pid)
    r = c.execute("SELECT n.kind, n.format, n.is_template, n.archived, n.title, n.icon, n.locked, p.kind FROM note n "
                  "LEFT JOIN note p ON p.id = n.parent_id AND p.uid = n.uid WHERE n.id=? AND n.uid=? AND n.deleted_at IS NULL",
                  (pid, owner)).fetchone()
    if not r or r[0] != "page" or r[1] != "blocks" or r[2] or r[3] is not None or r[7] == "database":
        return None
    if unter_gedaechtnis(c, pid):
        return None
    if ist_ablage(c, owner, pid):               # 3060: Ablage "Aus ... entfernt" nie als Display-Liste
        return None
    if auswahl:
        try:
            blocks, _, _ = laden(c, owner, pid)
        except Fehler:
            return None
        if not any(is_checklist(b) for b, _l, _i, chain, _c in blockedit.walk(blocks)
                   if not any(is_copy(a) for a in chain + (b,))):
            return None
    return owner, role, r[4] or "", r[5] or "", bool(r[6])


def laden(c, owner, pid):
    """Gespeicherter Inhalt -> (bloecke, rev, gesperrt). Fehlt die Seite oder ist sie keine Block-Seite -> Fehler.
    Unlesbarer Inhalt (kein Block-Dokument) -> Fehler statt leerer Liste: sonst schriebe hinzufuegen die Seite als
    "Sonstiges" + Punkt neu (Datenverlust). Nur ein wirklich leerer Inhalt ist eine leere Seite."""
    r = c.execute("SELECT body, format, rev, locked FROM note WHERE id=? AND uid=? AND deleted_at IS NULL",
                  (pid, owner)).fetchone()
    if not r or r[1] != "blocks":
        raise Fehler("entzogen")
    if not r[0]:
        return [], r[2], bool(r[3])
    d = _json_load(ensure_ids(r[0], "blocks", pid), {})
    if not isinstance(d, dict) or not isinstance(d.get("blocks"), list):
        raise Fehler("entzogen")
    return d["blocks"], r[2], bool(r[3])


def _kennung(pid, bid, key, n):
    h = hashlib.sha256(f"saga-raum-punkt/{pid}/{bid}/{key}/{n}".encode()).digest()
    return int.from_bytes(h[:6], "big") % (2 ** 48 - 1) + 1


def punkte(pid, blocks):
    """Alle Checklisten-Punkte ausserhalb synchronisierter Kopien -> [{id, text, erledigt, rubrik, block, liste, pos}]
    (liste/pos: die Python-Liste, in der der Punkt steht - zum Aendern in place)."""
    out = []

    def gehen(lst, erbe, depth, kopie):
        if depth > MAX_NEST or not isinstance(lst, list):
            return
        cur = erbe
        for b in lst:
            if not isinstance(b, dict):
                continue
            k = kopie or is_copy(b)
            if not k and heading_level(b) is not None:
                cur = _klar(heading_text(b), RUBRIK_MAX)
            if not k and is_checklist(b):
                n = {}
                for _idx, it, il, pos in blockedit._check_items(b):
                    txt = blockedit._item_text(b, it)
                    key = norm(txt)
                    n[key] = n.get(key, 0) + 1
                    out.append({"id": _kennung(pid, b.get("id"), key, n[key]), "text": _klar(txt),
                                "erledigt": blockedit._item_checked(b, it), "rubrik": cur, "block": b, "liste": il, "pos": pos})
            d = b.get("data") if isinstance(b.get("data"), dict) else {}
            if b.get("type") == "columns" and isinstance(d.get("cols"), list):
                for col in d["cols"]:
                    if isinstance(col, dict):
                        gehen(col.get("blocks"), cur, depth + 1, k)
            elif b.get("type") in CONTAINERS:
                gehen(d.get("blocks"), cur, depth + 1, k)
    gehen(blocks, "", 0, False)
    return out


# --- Unscharfer Vergleich fuer "steht schon drauf" (3044) -------------------------------------------------------------
_UMLAUT = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"})
_VOKALE = "aeiou"
# Kurze Staemme, deren "Plural" ein anderer Einkaufsartikel ist (gefaltet): nur genau gleich, nie per Pluralregel
# (Kohl/Kohle, Kraut/Kraeuter, Kirsch/Kirsche, Korn/Koerner, Hack/Hacke, Schal/Schale, Butt/Butter, Wien/Wiener,
# Weck/Wecker, Rahm/Rahmen, Mus/Muse, Reis/Reise, Kuchen/Kueche). Lieber doppelt als ein anderer Punkt aufgehakt.
_NUR_GENAU = frozenset("kohl kraut kirsch korn hack schal butt wien weck rahm mus reis kuche".split())


def _wort_falten(w):
    """Kleinbuchstaben, Umlaute und ae/oe/ue auf den Grundvokal (Apfel = Aepfel = Äpfel)."""
    w = w.translate(_UMLAUT)
    return re.sub(r"([aou])e", r"\1", w)


def _woerter(s):
    s = unicodedata.normalize("NFKC", _klar(s, 400)).casefold()
    return [_wort_falten(w) for w in re.sub(r"[^\w\s]|_", " ", s).split()]


def _wort_gleich(a, b):
    """Gleiches Wort bis auf eine kleine deutsche Pluralendung. Vorsichtig: Kurzwoerter und Mengenwoerter bleiben
    verschieden (Ei/Eis, Milch/Hafermilch)."""
    if a == b:
        return True
    k, g = (a, b) if len(a) < len(b) else (b, a)
    suf = g[len(k):] if g.startswith(k) else None
    if not suf or k in _NUR_GENAU:
        return False
    if suf == "er":
        return len(k) >= 2
    if suf in ("e", "n", "en"):
        return len(k) >= 3
    if suf == "s":
        return len(k) >= 4 and k[-1] in _VOKALE
    return False


def gleich(a, b):
    """Meinen a und b denselben Listenpunkt? Gross/Klein, Satzzeichen, Leerraum, Umlaut und einfache Pluralendungen
    (e/n/en/er/s) sind egal, gleiche Wortzahl Pflicht. Keine KI; im Zweifel verschieden (lieber doppelt als falsch)."""
    wa, wb = _woerter(a), _woerter(b)
    return bool(wa) and len(wa) == len(wb) and all(_wort_gleich(x, y) for x, y in zip(wa, wb))


def offen(c, owner, pid):
    """Offene Punkte mit Text (leere Punkte - z. B. die leere letzte Zeile aus dem Editor - fehlen) und die Revision."""
    blocks, rev, _ = laden(c, owner, pid)
    return [p for p in punkte(pid, blocks) if not p["erledigt"] and p["text"]], rev


def alle(c, owner, pid):
    """Alle Punkte mit Text (offene und abgehakte) in Seitenreihenfolge und die Revision - nur lesen."""
    blocks, rev, _ = laden(c, owner, pid)
    return [p for p in punkte(pid, blocks) if p["text"]], rev


def erledigt_min(e):
    """Anzeigedauer abgehakter Punkte in Minuten aus den Display-Einstellungen (fehlt/ungueltig -> Standard)."""
    v = e.get("erledigt_min") if isinstance(e, dict) else None
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= ERLEDIGT_MIN_MAX else ERLEDIGT_MIN_STANDARD


def seit_abgleich(alt, ids, jetzt, luecke_ab=None):
    """alt: bisheriger Eintrag der Seite ({kennung(str): zeit}) oder None (erster Blick); ids: Kennungen der jetzt
    abgehakten Punkte -> neuer Eintrag. Erster Blick: alle 0 (unbekannt). Sonst: schon gemerkte behalten, neue = jetzt,
    nicht mehr abgehakte fallen weg.
    3063: luecke_ab = Aenderungszeit der Seite, wenn das Display laenger nichts gemeldet hat (raum.LUECKE_S, einstellungen["luecke_seit"]) und die Seite
    inzwischen geaendert wurde: ein gemerkter Zeitpunkt (> 0) davor ist unsicher - der Punkt kann in der Zwischenzeit
    wieder offen und erneut abgehakt worden sein, ohne dass das Display es sah. Er gilt dann ab luecke_ab (spaeter ist
    sicher, frueher nicht). Wert 0 (unbekannt) bleibt 0."""
    neu = {}
    for i in ids:
        k = str(i)
        if alt is not None and isinstance(alt.get(k), int) and not isinstance(alt.get(k), bool):
            neu[k] = alt[k]
            if luecke_ab is not None and 0 < alt[k] < luecke_ab:
                neu[k] = max(alt[k], int(min(luecke_ab, jetzt)))     # nie nach vorn (Uhrsprung)
        elif len(neu) < SEIT_MAX:
            neu[k] = 0 if alt is None else int(jetzt)
    return neu


def seit_lesen(e, pid):
    """-> Eintrag der Seite aus den Einstellungen oder None (noch nie gesehen)."""
    d = e.get("erledigt_seit") if isinstance(e, dict) else None
    x = d.get(str(pid)) if isinstance(d, dict) else None
    return x if isinstance(x, dict) else None


def beob_lesen(e, pid):
    """-> Zeitpunkt, seit dem dieses Display die Seite beobachtet (einstellungen["erledigt_beob"], 3060), oder None."""
    d = e.get("erledigt_beob") if isinstance(e, dict) else None
    v = d.get(str(pid)) if isinstance(d, dict) else None
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def seit_speichern(did, pid, ids, jetzt, freigegeben, luecke_ab=None, c=None):
    """Eintrag der Seite neu berechnen und nur bei Aenderung schreiben (eine Zeile gesperrt: gleichzeitige /zustand
    desselben Displays gehen nicht verloren, andere Schluessel bleiben - jsonb in einer Anweisung). Eintraege von
    Seiten ohne Freigabe fallen weg. -> der gueltige Eintrag.
    3060: dazu einstellungen["erledigt_beob"][seite] = Beginn der Beobachtung (erster Blick; fehlt er bei einem schon
    vorhandenen Eintrag - Stand vor 3060 -, gilt ab jetzt). Er faellt mit dem Eintrag weg (seit_vergessen, ohne Freigabe)."""
    with _db() if c is None else contextlib.nullcontext(c) as c, c:   # c: wird mit festgeschrieben (4345)
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=? FOR UPDATE", (did,)).fetchone()
        if not r:
            return {}
        e = r[0] if isinstance(r[0], dict) else _json_load(r[0], {}) or {}
        alt = seit_lesen(e, pid)
        neu = seit_abgleich(alt, ids, jetzt, luecke_ab)
        alle_seit = e.get("erledigt_seit") if isinstance(e.get("erledigt_seit"), dict) else {}
        alle_beob = e.get("erledigt_beob") if isinstance(e.get("erledigt_beob"), dict) else {}
        frei = {str(i) for i in freigegeben}
        weg = [k for k in alle_seit if k not in frei]
        beob_weg = [k for k in alle_beob if k not in frei]
        beob_alt = beob_lesen(e, pid)
        beob_neu = {} if beob_alt is not None else {str(pid): int(jetzt)}
        if beob_alt is not None and luecke_ab is not None and beob_alt < luecke_ab:
            beob_neu = {str(pid): max(int(beob_alt), int(min(luecke_ab, jetzt)))}   # 3063: Wert 0 zaehlt erst ab der Luecke
        if alt != neu or weg:
            c.execute("UPDATE raum_device SET einstellungen = jsonb_set(COALESCE(einstellungen, '{}'::jsonb), '{erledigt_seit}', "
                      "((COALESCE(einstellungen->'erledigt_seit', '{}'::jsonb) || ?::jsonb) - ?::text[]), true) WHERE id=?",
                      (json.dumps({str(pid): neu}), weg, did))
        if beob_neu or beob_weg:
            c.execute("UPDATE raum_device SET einstellungen = jsonb_set(COALESCE(einstellungen, '{}'::jsonb), '{erledigt_beob}', "
                      "((CASE WHEN jsonb_typeof(einstellungen->'erledigt_beob') = 'object' THEN einstellungen->'erledigt_beob' "
                      "ELSE '{}'::jsonb END || ?::jsonb) - ?::text[]), true) WHERE id=?",
                      (json.dumps(beob_neu), beob_weg, did))
        return neu


def luecke_loeschen(did):
    """3063: einstellungen["luecke_seit"] entfernen (alle Seiten des Displays sind im /zustand abgeglichen)."""
    with _db() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = einstellungen - 'luecke_seit' WHERE id=? "
                  "AND jsonb_typeof(einstellungen) = 'object' AND einstellungen->'luecke_seit' IS NOT NULL", (did,))


def seit_vergessen(did, seiten):
    """Eintraege dieser Seiten (Kennungen als Text) aus einstellungen["erledigt_seit"] und den Beginn ihrer Beobachtung
    (erledigt_beob, 3060) entfernen (je eine Anweisung, andere Schluessel bleiben)."""
    weg = [str(x) for x in seiten]
    with _db() as c, c:
        c.execute("UPDATE raum_device SET einstellungen = jsonb_set(einstellungen, '{erledigt_seit}', "
                  "(einstellungen->'erledigt_seit') - ?::text[]) WHERE id=? AND jsonb_typeof(einstellungen->'erledigt_seit') = 'object'",
                  (weg, did))
        c.execute("UPDATE raum_device SET einstellungen = jsonb_set(einstellungen, '{erledigt_beob}', "
                  "(einstellungen->'erledigt_beob') - ?::text[]) WHERE id=? AND jsonb_typeof(einstellungen->'erledigt_beob') = 'object'",
                  (weg, did))


def haken_gemerkt(did, pid, kennung, jetzt):
    """Am Display abgehakt: genauen Zeitpunkt merken - nur, wenn die Seite schon einen Eintrag hat (das Display zeigt sie
    nur nach einem /zustand, der ihn anlegt)."""
    with _db() as c, c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=? FOR UPDATE", (did,)).fetchone()
        e = r[0] if r and isinstance(r[0], dict) else {}
        x = seit_lesen(e, pid)
        if x is None or (len(x) >= SEIT_MAX and str(kennung) not in x):
            return
        x[str(kennung)] = int(jetzt)
        c.execute("UPDATE raum_device SET einstellungen = jsonb_set(einstellungen, '{erledigt_seit}', "
                  "(einstellungen->'erledigt_seit' || ?::jsonb), true) WHERE id=?", (json.dumps({str(pid): x}), did))


def seit_entfernen(did, pid, kennung):
    """Punkt wieder offen: sein Zeitpunkt in einstellungen["erledigt_seit"] faellt sofort weg (sonst bliebe er bis zum
    naechsten /zustand stehen und ein erneutes Abhaken erbte die alte Zeit)."""
    with _db() as c, c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=? FOR UPDATE", (did,)).fetchone()
        e = r[0] if r and isinstance(r[0], dict) else {}
        x = seit_lesen(e, pid)
        if x is None or str(kennung) not in x:
            return
        del x[str(kennung)]
        c.execute("UPDATE raum_device SET einstellungen = jsonb_set(einstellungen, '{erledigt_seit}', "
                  "(einstellungen->'erledigt_seit' || ?::jsonb), true) WHERE id=?", (json.dumps({str(pid): x}), did))


def erledigt_sichtbar(ps, seit, dauer_min, jetzt):
    """Abgehakte Punkte, die noch gezeigt werden -> [{id, text, rubrik, rest_s}] in Seitenreihenfolge, hoechstens
    ERLEDIGT_ANZEIGE_MAX (bei mehr bleiben die frischesten)."""
    out = []
    for p in ps:
        if not p["erledigt"]:
            continue
        ts = seit.get(str(p["id"]), 0)
        rest = int(dauer_min * 60 - (jetzt - ts)) if isinstance(ts, int) and ts > 0 else 0
        if rest > 0:
            out.append({"id": p["id"], "text": p["text"], "rubrik": p["rubrik"], "rest_s": rest})
    if len(out) > ERLEDIGT_ANZEIGE_MAX:
        grenze = sorted((x["rest_s"] for x in out), reverse=True)[ERLEDIGT_ANZEIGE_MAX - 1]
        out = [x for x in out if x["rest_s"] >= grenze][:ERLEDIGT_ANZEIGE_MAX]
    return out


def rubriken_folge(ps):
    """Rubriken in Seitenreihenfolge (ohne Doppelte) fuer Punkte ps."""
    out = []
    for p in ps:
        if p["rubrik"] not in out:
            out.append(p["rubrik"])
    return out


def gruppen(ps):
    """Offene Punkte -> [{titel, eintraege: [{id, text}]}] je Rubrik in der Reihenfolge des ersten Auftretens
    (gleichnamige Rubriken zusammen; titel "" = Punkte vor der ersten Ueberschrift)."""
    out, idx = [], {}
    for p in ps:
        r = p["rubrik"]
        if r not in idx:
            idx[r] = len(out)
            out.append({"titel": r, "eintraege": []})
        out[idx[r]]["eintraege"].append({"id": p["id"], "text": p["text"]})
    return out


def _koepfe(blocks):
    """Ueberschriften ausserhalb von Kopien -> [(block, liste, index)] in Lesereihenfolge."""
    return [(b, lst, i) for b, lst, i, chain, _c in blockedit.walk(blocks)
            if heading_level(b) is not None and not any(is_copy(a) for a in chain + (b,))]


def rubriken(blocks):
    """Namen der Ueberschriften (fuer die KI), ohne Doppelte, hoechstens RUBRIKEN_MAX."""
    out = []
    for b, _l, _i in _koepfe(blocks):
        s = _klar(heading_text(b), RUBRIK_MAX)
        if s and s not in out:
            out.append(s)
            if len(out) >= RUBRIKEN_MAX:
                break
    return out


# --- Schreiben -------------------------------------------------------------------------------------------------------
def _aendern(uid, owner, pid, origin, fn, keep_version=False):
    """fn(bloecke) aendert in place und liefert ein dict (mit "unveraendert": True -> nichts speichern). Frisch gelesen,
    mit genau dieser Revision gespeichert; 409 dazwischen -> mit neuem Stand von vorn. keep_version (3060, Aufraeumen):
    den Stand davor immer als Version sichern (ohne 5-Minuten-Drossel)."""
    from saga.pages import CLIENT_CAPS, _note_update, _Reply
    for _ in range(VERSUCHE):
        with _db() as c:
            blocks, rev, gesperrt = laden(c, owner, pid)
        if gesperrt:
            raise Fehler("nur_lesen")
        res = fn(blocks)
        if res.pop("unveraendert", False):
            return res
        body = json.dumps({"blocks": blocks}, ensure_ascii=False)
        try:
            r = _note_update(uid, pid, {"body": body, "format": "blocks", "rev": rev}, origin, caps=CLIENT_CAPS - {"sync1"},
                             keep_version=keep_version)
        except _Reply as ex:
            r = ex.resp
        st = getattr(r, "status_code", 500)
        if st == 409:
            continue
        if st == 200:
            try:
                res["rev"] = json.loads(r.body).get("rev")
            except (ValueError, AttributeError):
                pass
            return res
        if st == 423:
            raise Fehler("nur_lesen")
        if st == 413:
            raise Fehler("voll")
        if st in (403, 404):
            raise Fehler("entzogen")
        print(f"raum_seiten: Seite speichern {st}", flush=True)
        raise Fehler("konflikt")
    raise Fehler("konflikt")


def _finden(pid, blocks, kennung):
    if isinstance(kennung, bool) or not isinstance(kennung, int):
        return None
    return next((p for p in punkte(pid, blocks) if p["id"] == kennung), None)


def _haken(p, an):
    b, il, pos = p["block"], p["liste"], p["pos"]
    it = il[pos]
    if b.get("type") == "checklist":
        if not isinstance(it, dict):
            it = il[pos] = {"text": str(it), "checked": False}
        it["checked"] = an
    else:
        if not isinstance(it, dict):
            it = il[pos] = {"content": str(it), "meta": {}, "items": []}
        meta = it.get("meta") if isinstance(it.get("meta"), dict) else {}
        meta["checked"] = an
        it["meta"] = meta


def haken(uid, owner, pid, kennung, an, origin, streng=False):
    """Punkt abhaken (an=True) bzw. wieder oeffnen. streng (Rueckgaengig): der Punkt muss noch im Gegenteil stehen, sonst
    "konflikt"; sonst ist ein schon gesetzter Haken kein Fehler (-> schon: True, nichts gespeichert)."""
    def fn(blocks):
        p = _finden(pid, blocks, kennung)
        if p is None:
            raise Fehler("konflikt")
        if p["erledigt"] == an:
            if streng:
                raise Fehler("konflikt")
            return {"text": p["text"], "schon": True, "unveraendert": True}
        _haken(p, an)
        return {"text": p["text"], "schon": False}
    return _aendern(uid, owner, pid, origin, fn)


def _sonstiges():
    return {norm(t("Sonstiges")), "sonstiges"}


def _ziel(blocks, rubrik):
    """Ueberschrift fuer einen neuen Punkt -> (block, liste, index, rubrik-text) oder None (Sonstiges fehlt)."""
    kp = _koepfe(blocks)
    w = norm(rubrik) if isinstance(rubrik, str) else ""
    if w:
        hit = [x for x in kp if norm(heading_text(x[0])) == w]
        if len(hit) == 1:
            return hit[0] + (_klar(heading_text(hit[0][0]), RUBRIK_MAX),)
    so = [x for x in kp if norm(heading_text(x[0])) in _sonstiges()]
    return so[-1] + (_klar(heading_text(so[-1][0]), RUBRIK_MAX),) if so else None


def _bereich(b, lst, i):
    """Bloecke direkt unter der Ueberschrift: (liste, start, ende) - bis zur naechsten Ueberschrift beliebiger Ebene."""
    if b.get("type") == "toggle":
        if not isinstance(b.get("data"), dict):
            b["data"] = {}
        d = b["data"]
        if not isinstance(d.get("blocks"), list):
            d["blocks"] = []
        inner = d["blocks"]
        j = next((k for k, x in enumerate(inner) if isinstance(x, dict) and heading_level(x) is not None), len(inner))
        return inner, 0, j
    j = next((k for k in range(i + 1, len(lst)) if isinstance(lst[k], dict) and heading_level(lst[k]) is not None), len(lst))
    return lst, i + 1, j


def _neue_id(used):
    bid = _new_block_id()
    while bid in used:
        bid = _new_block_id()
    used.add(bid)
    return bid


def hinzufuegen(uid, owner, pid, text, rubrik, origin):
    """Neuer offener Punkt (text schon geprueft, raum_daten._text) -> {id, text, rubrik, block, neu_block, neu_kopf, rev}."""
    esc = html.escape(text, quote=False)

    def fn(blocks):
        alle_p = punkte(pid, blocks)
        treffer = [p for p in alle_p if p["text"] and gleich(text, p["text"])]
        da = next((p for p in treffer if not p["erledigt"]), None)
        if da is not None:                      # steht schon offen drauf: nichts schreiben
            return {"status": "vorhanden", "id": da["id"], "text": da["text"], "rubrik": da["rubrik"], "unveraendert": True}
        if treffer:                             # abgehakt: nur diesen einen Punkt wieder aufhaken
            _haken(treffer[0], False)
            return {"status": "wieder", "id": treffer[0]["id"], "text": treffer[0]["text"], "rubrik": treffer[0]["rubrik"]}
        if len(alle_p) >= PUNKTE_MAX:
            raise Fehler("voll")
        used = blockedit.used_ids(blocks)
        z = _ziel(blocks, rubrik)
        neu_kopf = neu_block = None
        if z is None:
            ebene = next((heading_level(b) for b in reversed(blocks) if isinstance(b, dict) and b.get("type") == "header"), 2)
            name = t("Sonstiges")
            kopf = {"id": _neue_id(used), "type": "header", "data": {"text": html.escape(name, quote=False), "level": ebene}}
            blocks.append(kopf)
            neu_kopf, ziel_rubrik = kopf["id"], name
            lst, start, ende = blocks, len(blocks), len(blocks)
        else:
            b, l0, i, ziel_rubrik = z
            lst, start, ende = _bereich(b, l0, i)
        ck = next((x for x in reversed(lst[start:ende]) if isinstance(x, dict) and is_checklist(x) and not is_copy(x)), None)
        if ck is None:
            ck = {"id": _neue_id(used), "type": "list", "data": {"style": "checklist", "meta": {}, "items": []}}
            lst.insert(ende, ck)
            neu_block = ck["id"]
        if not isinstance(ck.get("data"), dict):
            ck["data"] = {}
        d = ck["data"]
        if not isinstance(d.get("items"), list):
            d["items"] = []
        d["items"].append({"text": esc, "checked": False} if ck.get("type") == "checklist"
                          else {"content": esc, "meta": {"checked": False}, "items": []})
        key = norm(esc)
        n = sum(1 for _i, it, _l, _p in blockedit._check_items(ck) if norm(blockedit._item_text(ck, it)) == key)
        return {"status": "neu", "id": _kennung(pid, ck.get("id"), key, n), "text": _klar(esc), "rubrik": ziel_rubrik, "block": ck.get("id"),
                "neu_block": neu_block, "neu_kopf": neu_kopf}
    return _aendern(uid, owner, pid, origin, fn)


def entfernen(uid, owner, pid, a, origin):
    """Rueckgaengig fuer hinzufuegen: genau diesen Punkt entfernen, wenn er noch offen, unveraendert und ohne Unterpunkte
    im selben Block steht; eine dafuer neu angelegte Checkliste bzw. Ueberschrift "Sonstiges" nur, wenn sie danach leer
    ist. Sonst "konflikt"."""
    def fn(blocks):
        p = _finden(pid, blocks, a.get("kennung"))
        if p is None or p["erledigt"] or p["block"].get("id") != a.get("block"):
            raise Fehler("konflikt")
        it = p["liste"][p["pos"]]
        if isinstance(it, dict) and it.get("items"):
            raise Fehler("konflikt")
        del p["liste"][p["pos"]]
        if a.get("neu_block"):
            try:
                b, lst, i, _ = blockedit.find_block(blocks, a["neu_block"])
                if not blockedit._check_items(b):
                    del lst[i]
            except blockedit.EditError:
                pass
        if a.get("neu_kopf"):
            try:
                b, lst, i, _ = blockedit.find_block(blocks, a["neu_kopf"])
                if (heading_level(b) is not None and norm(heading_text(b)) in _sonstiges()
                        and blockedit.section_end(lst, i) == i + 1):
                    del lst[i]
            except blockedit.EditError:
                pass
        return {}
    return _aendern(uid, owner, pid, origin, fn)
