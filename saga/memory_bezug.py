"""Gedaechtnis: Beziehungen "ersetzt" und "belegt", Art "Ablauf" (Bugs-DB 3123, docs/MEMORY.md 4.6) - reine Funktionen
ohne Datenbank und ohne Modellaufrufe (gegen tests/gedaechtnis.py geprueft; die Datenbank-Seite steht in saga/memory.py).

- Kanten (Tabelle mem_bezug, Migration 53): von -> nach, art "ersetzt" (von = neue Erinnerung, nach = abgeloeste, auch
  teilweise) oder "belegt" (von = Vorfall-Lehre, nach = Regel, die sie nur bestaetigt). Gerichtet, je Konto. Nichts wird
  archiviert oder geloescht - recall wertet nur ab und stellt den Nachfolger bzw. die Regel voran.
- Ketten A <- B <- C: nur der NEUESTE lebende Nachfolger (hoechste ID unter allen von A aus erreichbaren). Zyklen werden
  abgefangen: liegt A selbst auf einem Kreis, sagt die Kante nichts ueber neu und alt - A gilt als nicht ersetzt.
- Fragen nach der Vergangenheit (Woerter wie frueher, urspruenglich, damals; oder ein Datum vor dem Ersatz) bekommen
  weder Abzug noch Voranstellung. Ein Datum ohne Jahr ("am 24.12.") liegt nach der Zeitform der Frage (Vergangenheit:
  juengstes bis heute, Zukunft: naechstes ab heute, sonst das naechstliegende); Versionsnummern ("2.6.", "2.5.1") zaehlen nicht.
- Handlungssatz (erste Person mit Absicht oder Gerade-tun, Imperativ, Bitte; Deutsch und Englisch) - dann bekommen
  Erinnerungen der Art "Ablauf" Vorrang (ablauf_bonus). Eine feste, nachvollziehbare Wortliste, kein Modell."""
import re
from datetime import datetime, timezone

ART_ABLAUF = "Ablauf"
EDGE_ERSETZT = "ersetzt"
EDGE_BELEGT = "belegt"
EDGE_MAX = 20                    # Ziele je Aufruf (remember/update_row)


def ist_ablauf(art):
    """Art-Name (Auswahl-Option) ist "Ablauf" (ohne Gross/Klein)."""
    return isinstance(art, str) and art.strip().casefold() == ART_ABLAUF.casefold()


# --- Frage nach der Vergangenheit ------------------------------------------------------------------------------------
_PAST = re.compile(
    r"(?<!\w)(?:frueher|früher|urspruenglich\w*|ursprünglich\w*|damals|vorher|vorherig\w*|zuvor|einst|ehemals|ehemalig\w*"
    r"|was war (?:damals |urspruenglich |ursprünglich )?(?:geplant|vorgesehen|der plan|die regel|der stand)"
    r"|wie war (?:es|das) (?:damals|frueher|früher|vorher)|vor dem (?:umbau|wechsel|ersatz|umzug|update)"
    r"|bevor (?:wir|ich|es|das)\b|der alte stand|die alte (?:regel|planung|version)|der alten (?:regel|planung|version)"
    r"|previously|originally|formerly|back then|used to|at that time|in the past|earlier version|the old (?:rule|plan|version)"
    r"|what was (?:the )?(?:plan|planned|originally)|before the (?:change|switch|move|update))(?!\w)", re.I)


def vergangenheit(text):
    """True, wenn die Frage auf die Vergangenheit zielt (dann kein Abzug fuer Ersetztes oder Belege)."""
    return bool(_PAST.search(text or ""))


_MONATE = {"januar": 1, "jan": 1, "februar": 2, "feb": 2, "maerz": 3, "märz": 3, "mar": 3, "april": 4, "apr": 4, "mai": 5, "juni": 6,
           "jun": 6, "juli": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "oktober": 10, "okt": 10,
           "november": 11, "nov": 11, "dezember": 12, "dez": 12, "january": 1, "february": 2, "march": 3, "may": 5, "june": 6,
           "july": 7, "october": 10, "oct": 10, "december": 12, "dec": 12}
_D_ISO = re.compile(r"(?<![\d-])(\d{4})-(\d{2})-(\d{2})(?![\d-])")
_D_DE = re.compile(r"(?<![\w.])(\d{1,2})\.\s?(\d{1,2})\.\s?(\d{4}|\d{2})(?![\d])(?!\.\d)(?![-+]\w)")
_D_KURZ = re.compile(r"(?<![\w.])(\d{1,2})\.(\d{1,2})\.(?!\s?\d)")        # "am 29.11." ohne Jahr
_D_MON = re.compile(r"(?<!\w)(" + "|".join(sorted(_MONATE, key=len, reverse=True)) + r")\.?\s+(\d{4})(?!\d)", re.I)
# Versionsnummern ("Saga 2.6.", "Version 2.5.1", "v2.6.") sind keine Daten: Stichwort direkt davor (hoechstens ein Wort dazwischen)
_VERSION_VOR = re.compile(r"(?<!\w)(?:version(?:en)?|release|saga|app|apps|update|build|patch|python|node|fedora|ios|ipados|macos"
                          r"|android|api|kernel|firmware|schema|migration|stufe|phase|ausgabe)\s+(?:\w+\s+)?$", re.I)
# Kurzform ("TT.MM." und "TT.MM.JJ") nur mit Datumswort davor oder in Datumsschreibweise ("01.03.", "24.12.", _kein_datum) -
# ohne das ist "2.6." eher eine Versionsnummer
_DATUM_VOR = re.compile(r"(?<!\w)(?:(?:am|vom|zum|dem|den|montag|dienstag|mittwoch|donnerstag|freitag|samstag|sonntag|heute|gestern"
                        r"|morgen|datum|termin|stichtag|frist|on)[,:]?|(?:mo|di|mi|do|fr|sa|so)[.,]{1,2})\s+$", re.I)
# Zeitform der Frage fuer Daten ohne Jahr: Vergangenheit -> juengstes solches Datum bis heute, Zukunft -> naechstes ab heute,
# beides oder keins -> das naechstliegende. Planungswoerter ("geplant", "vorgesehen") zaehlen als Zukunft, auch im Perfekt.
_ZF_VERG = re.compile(r"(?<!\w)(?:war|waren|warst|wart|wurde|wurden|wurdest|hatte|hatten|hattest|gestern|vorgestern|letzte[nmrs]?"
                      r"|vergangene[nmrs]?|neulich|zuletzt|gab|kam|kamen|ging|gingen|sagte|sagten|machte|machten"
                      r"|(?:habe|hab|hast|hat|haben|habt)\s+(?:\S+\s+){0,6}?ge\w{2,}(?:t|en)"
                      r"|were|did|had|yesterday|last|ago)(?!\w)", re.I)      # englisch "was" fehlt absichtlich (deutsch "was" = Fragewort)
_ZF_ZUK = re.compile(r"(?<!\w)(?:wird|werden|werde|wirst|werdet|soll|sollen|will|wollen|kommende[nmrs]?|naechste[nmrs]?|nächste[nmrs]?"
                     r"|morgen|uebermorgen|übermorgen|bald|demnaechst|demnächst|geplant|vorgesehen|vorgenommen|verabredet|vereinbart"
                     r"|angesetzt|ansteht|anstehen\w*|bevorstehend\w*|vorhaben|going\s+to|next|upcoming|planned|scheduled|tomorrow)(?!\w)", re.I)


def _ts(y, m, d):
    try:
        return datetime(y, m, d, tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def zeitform(text):
    """"vergangen", "zukunft" oder None (keine oder beide Zeitformen erkannt) - nur fuer Daten ohne Jahr."""
    v, z = bool(_ZF_VERG.search(text or "")), bool(_ZF_ZUK.search(text or ""))
    return "vergangen" if v and not z else "zukunft" if z and not v else None


def _ohne_jahr(m, d, jetzt, form):
    """Datum TT.MM. ohne Jahr -> Zeitstempel: Vergangenheit = juengstes bis heute, Zukunft = naechstes ab heute (heute zaehlt
    jeweils mit), sonst das naechstliegende."""
    heute = jetzt // 86400 * 86400
    yj = datetime.fromtimestamp(jetzt, timezone.utc).year
    cand = [t_ for y in range(yj - 4, yj + 5) for t_ in [_ts(y, m, d)] if t_ is not None]      # 29.02.: naechstes Schaltjahr
    if form == "vergangen":
        cand = [t_ for t_ in cand if t_ <= heute]
        return max(cand) if cand else None
    if form == "zukunft":
        cand = [t_ for t_ in cand if t_ >= heute]
        return min(cand) if cand else None
    return min(cand, key=lambda t_: (abs(t_ - heute), t_)) if cand else None


def _kein_datum(s, m, kurz):
    """Treffer m ist eine Versionsnummer statt eines Datums: Versions-Stichwort davor; bei Kurzform (TT.MM., TT.MM.JJ) ausserdem,
    wenn weder ein Datumswort davor steht noch die Schreibweise nach Datum aussieht (fuehrende Null wie "01.03." oder
    zweistelliger Tag wie "24.12.") - "2.6." und "2.5.10" sind so Versionsnummern."""
    vor = s[max(0, m.start() - 40):m.start()]
    if _VERSION_VOR.search(vor):
        return True
    d, mo = m.group(1), m.group(2)
    datumsform = d.startswith("0") or mo.startswith("0") or len(d) == 2
    return kurz and not datumsform and not _DATUM_VOR.search(vor)


def fragedaten(text, jetzt=None):
    """Daten in der Frage (JJJJ-MM-TT, TT.MM.JJJJ, "Monat JJJJ" = erster Tag; TT.MM.JJ und mit jetzt auch "TT.MM." ohne Jahr
    nur mit Datumswort davor wie "am"/"vom"/Wochentag oder mit fuehrender Null bzw. zweistelligem Tag, Jahr nach der Zeitform
    der Frage) -> Zeitstempel (00:00 UTC, wie ts_of).
    Versionsnummern ("Saga 2.6.", "2.5.1", "Version 2.5.10") zaehlen nicht."""
    s = (text or "")[:4000]
    out = []
    for m in _D_ISO.finditer(s):
        y, mo, d = m.groups()
        out.append(_ts(int(y), int(mo), int(d)))
    for m in _D_DE.finditer(s):
        d, mo, y = m.groups()
        if _kein_datum(s, m, kurz=len(y) == 2):
            continue
        y = int(y)
        out.append(_ts(y + 2000 if y < 100 else y, int(mo), int(d)))
    if jetzt is not None:
        form = zeitform(s)
        for m in _D_KURZ.finditer(s):
            if _kein_datum(s, m, kurz=True):
                continue
            out.append(_ohne_jahr(int(m.group(2)), int(m.group(1)), jetzt, form))
    for m, y in _D_MON.findall(s):
        out.append(_ts(int(y), _MONATE[m.casefold()], 1))
    return [x for x in out if x is not None]


# --- Handlungssatz ---------------------------------------------------------------------------------------------------
_SENT = re.compile(r"(?<=[.!?:;])\s+|\n+")
_HANDLUNG = re.compile(
    # Deutsch: ich will/werde/muss/soll ...; "ich <verb>e ... gleich/jetzt/gerade"; Fragen "soll ich"; wir/lass uns; Bitte
    r"(?<!\w)ich\s+(?:will|wollte|moechte|möchte|werde|muss|muesste|müsste|soll|sollte|darf|kann|plane|habe\s+vor|bin\s+dabei"
    r"|bin\s+gerade\s+dabei|fange\s+(?:gleich\s+|jetzt\s+)?an|beginne|gehe\s+(?:jetzt|gleich))(?!\w)"
    r"|(?<!\w)ich\s+\w{3,}e\s+(?:\S+\s+){0,3}?(?:gleich|jetzt|gerade|nun|sofort|als\s+naechstes|als\s+nächstes|heute\s+noch)(?!\w)"
    r"|(?<!\w)(?:soll|darf|muss|kann|sollte|will|moechte|möchte)\s+ich(?!\w)"
    r"|(?<!\w)(?:wir\s+(?:wollen|werden|muessen|müssen|sollen|sollten)|lass(?:t)?\s+uns|wollen\s+wir|jetzt\s+geht\s+es"
    r"|als\s+naechstes\s+(?:will|werde|mache|schreibe)|als\s+nächstes\s+(?:will|werde|mache|schreibe))(?!\w)"
    r"|(?<!\w)(?:kannst\s+du|koenntest\s+du|könntest\s+du|bitte)(?!\w)"
    # Englisch
    r"|(?<!\w)i(?:'|’)?m\s+(?:going\s+to|about\s+to|gonna|now|just|currently)(?!\w)"
    r"|(?<!\w)i(?:'|’)ll(?!\w)"
    r"|(?<!\w)i\s+(?:will|want\s+to|need\s+to|have\s+to|should|must|plan\s+to|am\s+going\s+to|am\s+about\s+to|am\s+now)(?!\w)"
    r"|(?<!\w)i(?:'|’)?m\s+\w+ing(?!\w)|(?<!\w)i\s+am\s+\w+ing(?!\w)"
    r"|(?<!\w)(?:let\s+me|let(?:'|’)?s|let\s+us|can\s+you|could\s+you|would\s+you|please)(?!\w)", re.I)
# Imperativ am Satzanfang (Wortliste Arbeitsablauf; auch ohne "bitte"), mindestens ein Wort danach
_IMP = frozenset("""
pruefe pruef prüfe prüf schreibe schreib push pushe mache mach baue bau erstelle erstell aendere aendre ändere ändre ersetze
rolle lies lese oeffne öffne schliesse schließe committe commit merge merge setze setz schicke schick sende sende fix fixe
behebe teste test fuehre führe aktualisiere update raeume räume entferne loesche lösche lösch starte start stoppe stopp
formuliere kopiere verschiebe benenne pflege dokumentiere speichere sichere sicher deploye deploy rolle release liefere
beende pruefe analysiere vergleiche zeige zeig nimm nutze nutz verwende leg lege fuege füge hole hol suche such melde
check run write read open create delete remove fix build push pull merge send start stop restart review test update add
change edit make set use apply ship release commit run roll rollback revert show find list read look
""".split())
_LEAD = re.compile(r"^[\s\"'„“»«(\[\-*>#0-9.)]*(?:bitte\s+|please\s+|dann\s+|jetzt\s+|nun\s+|und\s+)?(\w+)\s+(\w+)", re.I)
# "Test der neuen Funktion ist gruen": gleiches Wort als Hauptwort - folgt ein Artikel im Genitiv oder ein Hilfsverb, kein Imperativ
_NICHT_IMP = frozenset("ist war wurde sind waren hat hatte der des laeuft läuft".split())


def ist_handlung(text):
    """True bei einem Handlungssatz: in einem Satz (ohne Fragezeichen am Ende reicht der Imperativ; Absichts- und Bitte-
    Muster gelten auch als Frage) steht erste Person mit Absicht oder Gerade-tun, eine Bitte oder ein Imperativ am Anfang.
    Gesucht wird nur in den ersten 1500 Zeichen. Wissensfragen (wer, was, wie, wann ...) ohne solche Muster -> False."""
    s = (text or "")[:1500]
    for sent in _SENT.split(s):
        sent = sent.strip()
        if not sent:
            continue
        if _HANDLUNG.search(sent):
            return True
        if not sent.endswith("?"):
            m = _LEAD.match(sent)
            if m and m.group(1).casefold() in _IMP and m.group(2).casefold() not in _NICHT_IMP:
                return True
    return False


# --- Kanten, Ketten --------------------------------------------------------------------------------------------------
class Bezug:
    """Kanten eines Kontos: rows = [(von, nach, art)]. Nur lesen; Lebendigkeit (nicht geloescht/archiviert, Teil der
    Gedaechtnis-Datenbank) kommt als Menge live von aussen."""
    def __init__(self, rows):
        self.ers = {}            # nach -> [von, ...]: Erinnerungen, die "nach" ersetzen
        self.bel = {}            # von -> [nach, ...]: Regeln, die "von" belegt
        for von, nach, art in rows:
            if von == nach:
                continue
            if art == EDGE_ERSETZT:
                self.ers.setdefault(nach, []).append(von)
            elif art == EDGE_BELEGT:
                self.bel.setdefault(von, []).append(nach)

    def leer(self):
        return not self.ers and not self.bel

    def erreichbar(self, start):
        """Alle von start aus ueber "ersetzt" (nach neu) erreichbaren IDs; ohne start selbst, ausser start liegt auf einem Kreis
        (dann ist start enthalten)."""
        seen, todo = set(), list(self.ers.get(start, ()))
        while todo:
            x = todo.pop()
            if x in seen:
                continue
            seen.add(x)
            todo.extend(self.ers.get(x, ()))
        return seen

    def nachfolger(self, alt, live):
        """Neuester lebender Nachfolger von alt (hoechste ID) oder None; None auch, wenn alt auf einem Kreis liegt."""
        r = self.erreichbar(alt)
        if alt in r:
            return None
        ok = [x for x in r if x in live]
        return max(ok) if ok else None

    def direkte(self, alt):
        return set(self.ers.get(alt, ()))

    def regel(self, beleg, live):
        """Regel, die ein Beleg bestaetigt: kleinste lebende ID unter den Zielen (oder None)."""
        ok = [x for x in self.bel.get(beleg, ()) if x in live and x != beleg]
        return min(ok) if ok else None

    def knoten(self, ids):
        """Alle IDs, die fuer ids gebraucht werden (Nachfolger, Regeln und deren Nachfolger) - zum Pruefen der Lebendigkeit."""
        out = set(ids)
        for i in ids:
            out |= self.erreichbar(i)
            for r in self.bel.get(i, ()):
                out.add(r)
                out |= self.erreichbar(r)
        return out


def ordnen(top, davor, verdraengt, limit, opfer=()):
    """Rangfolge mit Vorangestellten. top = [(id, score)] in Rangfolge; davor = {id: [IDs, die VOR id stehen]} (Nachfolger,
    Regeln); verdraengt = [(id, schluessel_score)]: Nachfolger abgewerteter Erinnerungen, die selbst nicht mehr unter top
    sind - sie stehen nach dem Score der alten Erinnerung unter den Treffern. -> Liste von IDs, je ID einmal, auf limit
    gekuerzt: Vorangestellte und Verdraengte fallen nie weg. opfer = Stufen (Mengen von IDs), aus denen zuerst gekuerzt wird
    (von hinten): zuerst Aufruecker, die auf main nicht sichtbar waeren, dann die abgewerteten Vorgaenger selbst - erst danach
    ein normales Ergebnis."""
    seq = [(s, i, False) for i, s in top]
    for nid, key in verdraengt:
        pos = next((k for k, (s, _i, _f) in enumerate(seq) if key > s), len(seq))
        seq.insert(pos, (key, nid, True))
    schutz = {nid for nid, _k in verdraengt}
    for v in davor.values():
        schutz.update(v)
    out, gesehen = [], set()
    for _s, i, _f in seq:
        for v in (davor.get(i, ()) if not _f else ()):
            if v not in gesehen:
                out.append(v)
                gesehen.add(v)
        if i not in gesehen:
            out.append(i)
            gesehen.add(i)
    while len(out) > limit:
        cut = None
        for stufe in opfer:
            cut = next((k for k in range(len(out) - 1, -1, -1) if out[k] in stufe and out[k] not in schutz), None)
            if cut is not None:
                break
        if cut is None:
            cut = next((k for k in range(len(out) - 1, -1, -1) if out[k] not in schutz), None)
        if cut is None:
            break
        del out[cut]
    return out
