"""Raumdisplay: Hoerfehler auf der Einkaufsliste abfangen (Bugs-DB 3109).

1. Plausibilitaet im Listen-Schnellweg (raum_ki.schnell_ausfuehren, art "hinzufuegen"): Ein Eintrag gilt als bekannt, wenn
   - jedes Wort in der mitgelieferten Wortliste steht (saga/data/einkauf_woerter.txt, de und en) - als Wort, mit einfachem
     Plural (Tomaten, Äpfel, eggs) oder als Kompositum aus bekannten Gliedern ("Geschirr|spülmittel", "Erdbeer|marmelade",
     Fugen-s/-n/-en/-e/-es/-er erlaubt); das LETZTE Glied muss ein Grundwort sein, die vorderen Bestimmungswoerter. So ist
     "Spürmittel" unbekannt ("spür" ist kein Bestimmungswort), "Spülmittel" bekannt. Zahlen, Woerter mit Ziffern, Mengen,
     Einheiten und Eigenschaften ([zusatz]) duerfen daneben stehen, mindestens ein Wort muss aber ein Ding sein;
   - oder er bzw. jedes seiner Woerter schon in DIESER Liste steht: offen, abgehakt oder (Checklisten-Seiten, 3060) in der
     Ablage "Aus ... entfernt". Geloeschte Zeilen (Papierkorb) zaehlen nicht: wer einen Eintrag loescht, hielt ihn eher fuer
     falsch. Gelesen wird nur die Liste, auf die geschrieben wird, mit denselben Rechten wie das Vorlesen.
   Ist ein Eintrag unbekannt, geht der ganze Satz an die KI (eine Haiku-Runde wie jeder andere Satz); der System-Prompt sagt
   ihr, dass Hoerfehler vorkommen. Nur de und en haben eine Wortliste - bei anderen Sprachen (es, ru, th) wird nicht
   geprueft (dort gibt es den Listen-Schnellweg ohnehin nicht). Ohne erreichbare KI (aus, kein Schluessel, Kontingent leer)
   schreibt raum_ki den Eintrag wie bisher ungeprueft.
2. Hinweis an die Spracherkennung (whisper_hinweis): Laeuft die Erkennung ueber Saga (Display mit "whisper_rueckfall",
   Echo-Dots), bekommt der Whisper-Dienst ein "prompt" (OpenAI-kompatibles Feld von /v1/audio/transcriptions; faster-
   whisper: initial_prompt) mit gaengigen Woertern ([hinweis-de]/[hinweis-en]) und - nur wenn der Dienst im eigenen Netz
   liegt - den Eintraegen der Listen, die DIESES Display freigegeben hat (keine anderen Listen, keine anderen Konten).
   Hoechstens HINWEIS_MAX Zeichen (Whisper liest hoechstens 224 Token Prompt). Keine Inhalte ins Log."""
import os
import re
import unicodedata

from db import connect as _db
from saga import raum_daten, raum_schnell, raum_seiten
from saga.raum import Abgelehnt

DATEI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "einkauf_woerter.txt")
SPRACHEN = ("de", "en")                 # Sprachen mit Wortliste
BEKANNT_MAX = 1000                      # Eintraege je Liste, die fuer "steht schon in der Liste" gelesen werden
HINWEIS_MAX = 400                       # Zeichen fuer den Whisper-Hinweis (deutlich unter 224 Token)
HINWEIS_EINTRAEGE = 40                  # Listeneintraege im Hinweis (je Display, neueste zuerst) ...
HINWEIS_LISTE = 200                     # ... und hoechstens so viele Zeichen davon (der Rest fuer die gaengigen Woerter)
HINWEIS_EINTRAG_MAX = 40                # Zeichen je Listeneintrag im Hinweis (laengere fallen weg)
_FUGEN = ("s", "n", "en", "es", "e", "er")
_FLEX = ("", "nen", "en", "er", "es", "e", "n", "s")
_FALT = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss"})
_W = None                               # geladene Wortliste (einmal je Prozess)


def _falten(w):
    """Kleinbuchstaben, Umlaute und Akzente auf den Grundvokal (Äpfel = Apfel, Nüsse = Nusse, Crème = Creme), ß = ss."""
    w = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", w).casefold().translate(_FALT))
    return "".join(ch for ch in w if not unicodedata.combining(ch))


def _tokens(s):
    return [_falten(x) for x in re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", s if isinstance(s, str) else ""))]


def woerter():
    """-> {abschnitt: [woerter wie geschrieben]} aus DATEI (einmal geladen)."""
    global _W
    if _W is None:
        out, cur = {}, None
        with open(DATEI, encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                if line.startswith("[") and line.endswith("]"):
                    name = line[1:-1].strip()
                    cur, komma = out.setdefault(name, []), name.startswith("hinweis")
                    continue
                if cur is not None:             # Hinweise: durch Kommas getrennt (auch zwei Woerter: "dish soap")
                    cur.extend(x.strip() for x in line.split(",") if x.strip()) if komma else cur.extend(line.split())
        _W = out
    return _W


def _mengen():
    w = woerter()
    wort = {_falten(x) for k in SPRACHEN for x in w.get(k, ())}
    ende = wort | {_falten(x) for x in w.get("de-ende", ())}
    kopf = wort | {_falten(x) for x in w.get("vorn", ())}
    zusatz = {_falten(x) for x in w.get("zusatz", ())}
    return wort, ende, kopf, zusatz


_M = None


def _m():
    global _M
    if _M is None:
        _M = _mengen()
    return _M


def _flex(x, menge):
    """x selbst oder mit einfacher Endung (Plural/Beugung; en: -ies -> -y) in menge?"""
    for suf in _FLEX:
        if suf and (not x.endswith(suf) or len(x) - len(suf) < 2):
            continue
        if (x[:-len(suf)] if suf else x) in menge:
            return True
    return x.endswith("ies") and len(x) > 4 and x[:-3] + "y" in menge


def _kompositum(w, ende, kopf):
    """w = Bestimmungswoerter (mit Fugen) + bekanntes Grundwort am Ende? Glieder ab 2 Buchstaben, nur aus den Listen."""
    n = len(w)
    ok = [False] * (n + 1)              # ok[i]: w[:i] besteht aus Bestimmungswoertern (ggf. mit Fuge danach)
    ok[0] = True
    for i in range(n):
        if not ok[i]:
            continue
        for j in range(i + 2, n):
            if w[i:j] in kopf:
                ok[j] = True
                for f in _FUGEN:
                    if w.startswith(f, j) and j + len(f) < n:
                        ok[j + len(f)] = True
    return any(ok[i] and len(w) - i >= 2 and _flex(w[i:], ende) for i in range(2, n - 1))


def _wort_art(t, bekannt):
    """-> "ding" (Ding/Ware), "zusatz" (Menge, Zahl, Eigenschaft) oder None (unbekannt)."""
    wort, ende, kopf, zusatz = _m()
    if t in bekannt:
        return "ding"
    if len(t) == 1 or any(ch.isdigit() for ch in t) or raum_schnell.zahl(t) is not None:   # H-Milch, 2x, 500g
        return "zusatz"
    if _flex(t, wort):
        return "ding"
    if t in zusatz or _flex(t, zusatz):
        return "zusatz"
    if len(t) >= 4 and _kompositum(t, ende, kopf):
        return "ding"
    return None


def eintrag_bekannt(text, bekannte_texte=()):
    """Ist der Eintrag plausibel (Wortliste oder schon in der Liste)? bekannte_texte: Texte aus der Liste."""
    if any(raum_seiten.gleich(text, b) for b in bekannte_texte):
        return True
    toks = _tokens(text)
    if not toks:
        return False
    bekannt = {x for b in bekannte_texte for x in _tokens(b)}
    arten = [_wort_art(t, bekannt) for t in toks]
    return all(arten) and "ding" in arten


def unbekannte(eintraege, sprache, bekannte_texte=()):
    """-> Eintraege, die weder die Wortliste noch die Liste erklaert. Sprache ohne Wortliste -> [] (nicht pruefen)."""
    if sprache not in SPRACHEN:
        return []
    return [e for e in eintraege if not eintrag_bekannt(e, bekannte_texte)]


# --- Texte einer Liste (Rechte wie Vorlesen) -------------------------------------------------------------------------
def _ablage(c, owner, pid):
    """Gemerkte Ablage "Aus ... entfernt" der Seite (3060) oder None - nur eine gueltige (eigene Unterseite der Liste)."""
    from saga import raum_aufraeumen
    r = c.execute("SELECT v FROM user_kv WHERE uid=? AND k=?", (owner, raum_aufraeumen.ablage_key(pid))).fetchone()
    aid = int(r[0]) if r and isinstance(r[0], str) and r[0].isdigit() else None
    return aid if aid and raum_aufraeumen._ablage_gueltig(c, owner, pid, aid) else None


def bekannte_texte(dev, lid, n=BEKANNT_MAX):
    """Texte der freigegebenen Liste lid: offen, abgehakt, bei Seiten auch die Ablage - neueste/oberste zuerst. Ohne
    Leserecht (Freigabe, Recht des Besitzers) -> []. Nur lesen."""
    try:
        with _db() as c:
            if raum_daten.ist_seite(dev, lid):
                owner, _ = raum_daten._seite(c, dev, lid, False)
                ps, _ = raum_seiten.alle(c, owner, lid)
                out = [p["text"] for p in ps]
                aid = _ablage(c, owner, lid)
                if aid is not None:
                    out += [p["text"] for p in raum_seiten.alle(c, owner, aid)[0]]
                return out[:n]
            owner, _, _ = raum_daten._liste(c, dev, lid, False)
            rows = c.execute("SELECT title FROM note WHERE uid=? AND parent_id=? AND deleted_at IS NULL AND is_template=0 "
                             "ORDER BY updated DESC, id DESC LIMIT ?", (owner, lid, n)).fetchall()
            return [r[0] for r in rows if r[0]]
    except (Abgelehnt, raum_seiten.Fehler):
        return []


def hoerfehler(dev, lid, eintraege, sprache):
    """Steht unter den Eintraegen ein unbekanntes Wort (Hoerfehler?) -> True: der Satz geht an die KI. Die Liste wird nur
    gelesen, wenn die Wortliste nicht reicht."""
    offen = unbekannte(eintraege, sprache)
    if not offen:
        return False
    return bool(unbekannte(offen, sprache, bekannte_texte(dev, lid)))


# --- Hinweis an die Spracherkennung ----------------------------------------------------------------------------------
def whisper_hinweis(dev, sprache, mit_listen=True):
    """-> Text fuer das Feld "prompt" des Whisper-Dienstes oder "" (Sprache ohne Wortliste). Zuerst Eintraege der Listen
    dieses Displays (hoechstens HINWEIS_LISTE Zeichen; nur mit_listen - der Aufrufer erlaubt es nur fuer einen Dienst im
    eigenen Netz), dann die gaengigen Woerter bis HINWEIS_MAX."""
    if sprache not in SPRACHEN:
        return ""
    out, gesehen = [], set()

    def dazu(s, grenze):
        s = re.sub(r"\s+", " ", str(s or "")).strip(" ,.;")
        k = _falten(s)
        if not s or len(s) > HINWEIS_EINTRAG_MAX or k in gesehen or re.search(r"[<>{}\[\]\"“”„]", s):
            return True
        if len(", ".join(out + [s])) > grenze:
            return False
        gesehen.add(k)
        out.append(s)
        return True
    if mit_listen:
        fr = raum_daten.freigaben(dev)
        voll = False
        for lid in fr["listen"] + fr["seiten"]:
            for x in bekannte_texte(dev, lid, HINWEIS_EINTRAEGE):
                if len(out) >= HINWEIS_EINTRAEGE or not dazu(x, HINWEIS_LISTE):
                    voll = True
                    break
            if voll:
                break
    for x in woerter().get("hinweis-" + sprache, ()):
        if not dazu(x, HINWEIS_MAX - 1):
            break
    return ", ".join(out) + "." if out else ""
