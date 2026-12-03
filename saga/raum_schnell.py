"""Raumdisplay: Schnellweg ohne KI (Bugs-DB 2964, Plan "Raumdisplay Stufe 1" Abschnitt 1.6).

Erkennt wenige, eindeutige deutsche Saetze per Muster - ohne Datenbank, ohne Modell. Ausgefuehrt wird in saga.raum_ki
(dieselben Werkzeug-Funktionen wie fuer die KI, also dieselben Freigaben, Rechte und Rueckgaengig-Token).

erkennen(text) -> Absicht oder None (None = an die KI):
  {"art": "hinzufuegen", "liste": "<Name wie gesagt>", "eintraege": [...]}   Setz/Schreib/Pack X (und Y) auf die <Liste>,
                                                                             Fueg X zur <Liste> hinzu
  {"art": "lesen", "liste": "..."}                                           Was steht auf der <Liste>?, Lies die <Liste> vor
  {"art": "abhaken", "liste": "..."|None, "eintrag": "..."}                  Streich X (von der <Liste>), Hak X (auf der <Liste>) ab
  {"art": "uhrzeit"}                                                         Wie spaet ist es?, Wie viel Uhr ist es?
  {"art": "timer", "name": "...", "sekunden": n}                             Stell einen Timer auf 5 Minuten (fuer Nudeln), Timer
                                                                             anderthalb Stunden, Fuenf-Minuten-Timer
  {"art": "theme", "theme": "<id>"|None, "vage": bool}                       Mach Sayuri an, Theme Pergament, Zurueck auf Hell,
                                                                             Saga-Theme, Mach es dunkel (3049)
  {"art": "ha", "ziel": "<wie gesagt>", "an": bool}                         Mach das Licht in der Kueche an, Schalte das
                                                                             Kuechenlicht aus, Licht aus, Kuechenlicht einschalten
                                                                             (2962; nur, wenn kein anderes Muster passt)
Grundsatz: lieber ein Satz zu viel an die KI als ein falscher Treffer. Jedes Muster muss den GANZEN Satz abdecken;
Nebensaetze, zweite Bitten ("und sag mir ..."), Pronomen statt Eintraegen, unbekannte Zahlwoerter -> None. Die Liste wird
erst in raum_ki unter den Freigaben des Displays aufgeloest (liste_finden); unbekannt oder mehrdeutig -> ebenfalls KI.
Theme (3049): Namen nur aus THEMES. Ein unbekannter Name geht nur dann an die Antwort "kenne ich nicht" (theme None), wenn
das Wort Theme/Design/Darstellung/Farbschema im Satz steht ("Theme Blau"); sonst an die KI ("Mach Licht an" ist kein Theme).
Mit Stichwort gelten auch "dark"/"light" ("Das Dark-Theme"); beschreibende Woerter ("Das neue Theme", "Mein Lieblings-Theme")
sind kein Name und gehen an die KI (3064).
"Mach es hell/dunkel" ist vage (Licht?): raum_ki gibt es an die KI, wenn das Display Home-Assistant-Aktionen hat.
Home Assistant (2962): erkennen() liefert nur das gesagte Ziel und an/aus; raum_ki loest es unter den freigegebenen Aktionen
DIESES Displays auf (ha_finden: eindeutig, sonst KI). Ziele mit Pronomen, "alles", Nebensatz oder "und" -> None.
Nur Deutsch (sprache "de"); andere Sprachen gehen immer an die KI."""
import re
import unicodedata

THEMES = ("hell", "dunkel", "saga", "sayuri", "pergament")      # wie raum_einst.THEMES (raum_einst importiert von hier)
THEME_NAMEN = {"hell": "Hell", "dunkel": "Dunkel", "saga": "Saga", "sayuri": "Sayuri", "pergament": "Pergament"}
# Schreibweisen, die Whisper fuer "Sayuri" liefert (3049, Nachtrag): hier einfach ergaenzen, sobald am Geraet eine neue auftaucht
_SAYURI_WHISPER = ("sajuri", "sayori", "sayury")
_THEME_WORT = {"hell": "hell", "hellen": "hell", "helles": "hell", "helle": "hell", "standard": "hell", "dunkel": "dunkel",
               "dunklen": "dunkel", "dunkles": "dunkel", "dunkle": "dunkel", "saga": "saga", "sayuri": "sayuri",
               "pergament": "pergament"}
_THEME_WORT.update({x: "sayuri" for x in _SAYURI_WHISPER})
_TN = "|".join(sorted(_THEME_WORT, key=len, reverse=True))
EINTRAEGE_MAX = 10          # wie raum_ki.EINTRAEGE_MAX
EINTRAG_WOERTER = 4         # laengere "Eintraege" sind eher Saetze
NAME_WOERTER = 3            # Timer-Name

# Woerter, die in einem Eintrag bzw. Timer-Namen auf einen Nebensatz, eine zweite Bitte oder ein Pronomen deuten
_STOPP = frozenset("""dann wenn sobald weil falls aber oder dass damit bis nachdem bevor waehrend während nicht kein keine
keinen ich du wir ihr mir mich dich dir uns euch es ihn ihm ihnen sie alles alle was wie wo wer wann ob sag sage sagst
erzähl erzaehl bitte""".split())
_NUR_ARTIKEL = frozenset("der die das den dem des ein eine einen einem diese dieses diesen dieser".split())
_ARTIKEL = re.compile(r"^(?:(?:noch|auch|mal|bitte)\s+)*(?:(?:der|die|das|den|dem|ein|eine|einen|einer|etwas)\s+)?", re.I)


def _rein(text):
    """Leerraum zusammenfassen, Satzzeichen am Ende weg; Gross-/Kleinschreibung bleibt (Eintraege wie gesagt)."""
    s = unicodedata.normalize("NFKC", text if isinstance(text, str) else "")
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"[\s.!。]+$", "", s)
    return s.strip(" ,")


def _woerter(s):
    return re.findall(r"[\wäöüß]+", s.casefold())


# --- Zahlen und Dauer ----------------------------------------------------------------------------------------------
_EINER = {"ein": 1, "eins": 1, "eine": 1, "einen": 1, "einer": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5, "fuenf": 5,
          "sechs": 6, "sieben": 7, "acht": 8, "neun": 9}
_ZEHNER = {"zehn": 10, "elf": 11, "zwölf": 12, "zwoelf": 12, "dreizehn": 13, "vierzehn": 14, "fünfzehn": 15,
           "fuenfzehn": 15, "sechzehn": 16, "siebzehn": 17, "achtzehn": 18, "neunzehn": 19, "zwanzig": 20, "dreißig": 30,
           "dreissig": 30, "vierzig": 40, "fünfzig": 50, "fuenfzig": 50, "sechzig": 60, "siebzig": 70, "achtzig": 80,
           "neunzig": 90}
_ZEHNER_RX = "|".join(sorted((k for k, v in _ZEHNER.items() if v >= 20), key=len, reverse=True))
_EINER_RX = "ein|zwei|drei|vier|fünf|fuenf|sechs|sieben|acht|neun"


def zahl(w):
    """Zahlwort oder Ziffern (auch 1,5) -> float oder None. 1-99 als Wort, "anderthalb", "<n>einhalb", "halbe"."""
    w = (w or "").casefold().strip()
    if re.fullmatch(r"\d{1,4}", w):
        return float(int(w))
    if re.fullmatch(r"\d{1,3}[.,]\d{1,2}", w):
        return float(w.replace(",", "."))
    if w in ("anderthalb", "eineinhalb", "einundhalb"):
        return 1.5
    if w in ("halb", "halbe", "halben", "einhalb"):
        return 0.5
    m = re.fullmatch(r"(.+?)einhalb", w)
    if m and zahl(m.group(1)) is not None and zahl(m.group(1)) == int(zahl(m.group(1))):
        return zahl(m.group(1)) + 0.5
    if w in _EINER:
        return float(_EINER[w])
    if w in _ZEHNER:
        return float(_ZEHNER[w])
    m = re.fullmatch(rf"({_EINER_RX})und({_ZEHNER_RX})", w)
    if m:
        return float(_EINER[m.group(1)] + _ZEHNER[m.group(2)])
    return None


_EINHEIT = {"sekunde": 1, "sekunden": 1, "sek": 1, "s": 1, "minute": 60, "minuten": 60, "min": 60, "stunde": 3600,
            "stunden": 3600, "std": 3600, "h": 3600}
_FEST = {"viertelstunde": 900, "halbe stunde": 1800, "dreiviertelstunde": 2700}


def dauer(s):
    """'fuenf Minuten', 'eine Stunde und zehn Minuten', 'anderthalb Stunden', 'eine halbe Stunde', '90 Sekunden',
    'eine Viertelstunde' -> Sekunden (int) oder None. Einheiten absteigend, jede hoechstens einmal."""
    s = re.sub(r"[\s-]+", " ", (s or "").casefold()).strip()
    m = re.fullmatch(r"(?:eine |einer )?(viertelstunde|halbe stunde|dreiviertelstunde)", s)
    if m:
        return _FEST[m.group(1)]
    teile = re.split(r" und | ", s)
    if not teile or len(teile) % 2:
        return None
    summe, letzte = 0.0, None
    for i in range(0, len(teile), 2):
        z, e = zahl(teile[i]), _EINHEIT.get(teile[i + 1])
        if z is None or e is None or (letzte is not None and e >= letzte):
            return None
        letzte = e
        summe += z * e
    # "eine halbe" ist zwei Teile: "eine halbe stunde" oben; "halbe minute" -> 0.5 * 60
    sek = int(round(summe))
    return sek if sek > 0 and abs(summe - sek) < 1e-6 else None


def _dauer_frei(s):
    """Dauer mit vorangestelltem "eine" vor halbe/Viertel ("eine halbe Minute")."""
    d = dauer(s)
    if d is None:
        m = re.fullmatch(r"(?:eine|einer)\s+(.+)", (s or "").strip(), re.I)
        if m:
            d = dauer(m.group(1))
    return d


# --- Muster ----------------------------------------------------------------------------------------------------------
_BITTE = r"(?:bitte\s+)?"
_FUELL = r"(?:(?:mal|bitte|noch|doch|auch|schnell)\s+)*"
_LISTE_ART = r"(?:die|der|meine|meiner|unsere|unserer|deine|deiner)\s+"
_HINZU = [
    re.compile(rf"^{_BITTE}(?:setz|setze|schreib|schreibe|pack|packe|tu|tue)\s+{_FUELL}(?P<e>.+?)\s+(?:auf|zur)\s+"
               rf"(?:{_LISTE_ART})?(?P<l>.+?)(?:\s+bitte)?$", re.I),
    re.compile(rf"^{_BITTE}(?:füg|füge|fueg|fuege)\s+{_FUELL}(?P<e>.+?)\s+(?:zur|zu\s+der|zu\s+meiner|zu\s+unserer)\s+"
               rf"(?P<l>.+?)\s+hinzu(?:\s+bitte)?$", re.I),
]
_LESEN = [
    re.compile(rf"^was\s+(?:steht|ist)\s+(?:(?:alles|denn|gerade|noch|so|jetzt)\s+)*auf\s+{_LISTE_ART}(?P<l>.+?)"
               r"(?:\s+(?:drauf|darauf))?$", re.I),
    re.compile(rf"^{_BITTE}lies\s+(?:(?:mir|uns|mal|bitte)\s+)*{_LISTE_ART}(?P<l>.+?)\s+vor(?:\s+bitte)?$", re.I),
]
_ABHAKEN = [
    re.compile(rf"^{_BITTE}(?:streich|streiche)\s+{_FUELL}(?P<e>.+?)(?:\s+(?:von|auf)\s+{_LISTE_ART}(?P<l>.+?))?"
               r"(?:\s+bitte)?$", re.I),
    re.compile(rf"^{_BITTE}(?:hak|hake)\s+{_FUELL}(?P<e>.+?)(?:\s+(?:auf|von)\s+{_LISTE_ART}(?P<l>.+?))?\s+ab"
               r"(?:\s+bitte)?$", re.I),
]
_UHR = [
    re.compile(r"^wie\s*(?:spät|spaet|viel\s+uhr)\s+ist\s+es(?:\s+(?:denn|gerade|jetzt|eigentlich|bitte))*$", re.I),
    re.compile(r"^wie\s*viel\s+uhr\s+haben\s+wir(?:\s+(?:denn|gerade|jetzt|eigentlich))*$", re.I),
    re.compile(r"^(?:sag|sage)\s+(?:mir\s+)?(?:(?:mal|bitte)\s+)*wie\s*(?:spät|spaet|viel\s+uhr)\s+es\s+"
               r"(?:(?:gerade|jetzt)\s+)?ist$", re.I),
    re.compile(r"^(?:wie\s+ist\s+die|was\s+ist\s+die)\s+uhrzeit$", re.I),
]
_TIMER_VERB = r"(?:stell|stelle|starte|start|mach|mache|setz|setze)\s+(?:(?:mir|uns|bitte|mal|doch)\s+)*(?:einen|ein|den)\s+"
_NAME = r"(?:\s+(?:für|fuer)\s+(?:die\s+|den\s+|das\s+)?(?P<n>[^,?]+?))?"
_TIMER = [
    re.compile(rf"^{_BITTE}{_TIMER_VERB}timer\s+(?:auf\s+|für\s+|fuer\s+|von\s+|über\s+)?(?P<d>[^,?]+?){_NAME}"
               r"(?:\s+bitte)?$", re.I),
    re.compile(rf"^{_BITTE}{_TIMER_VERB}(?P<d>[^,?]+?)[\s-]+timer{_NAME}(?:\s+bitte)?$", re.I),
    re.compile(rf"^timer\s+(?:auf\s+|für\s+|fuer\s+|von\s+)?(?P<d>[^,?]+?){_NAME}$", re.I),
    re.compile(rf"^(?P<d>[^,?]+?)[\s-]+timer{_NAME}$", re.I),
]


# --- Theme (3049) ------------------------------------------------------------------------------------------------------
_TH_ART = r"(?:(?:das|den|die|dein|mein|zum|zur|auf|zu|wieder|zurück|zurueck)\s+)*"
_TH_MARK = r"(?:theme|design|darstellung|farbschema)"
_TH_STICHWORT = ("theme", "design", "darstellung", "farbschema")     # dieselben Woerter fuer _ha_erkennen (3064)
_TH_VERB = (r"(?:wechsle|wechsel|stell|stelle|setz|setze|ändere|aendere|schalte|schalt|mach|mache|nimm|nutze|nutz|verwende|"
            r"wähle|waehle|geh|gehe)")
_TH_NAME2 = r"[^\s,?]+(?:\s+[^\s,?]+)?"
_THEME = [
    # Name bekannt + an/ein: "Mach Sayuri an", "Schalte das Dunkel ein"
    (re.compile(rf"^{_BITTE}(?:mach|mache|schalte|schalt|stell|stelle|aktiviere|aktivier)\s+{_FUELL}(?:(?:das|den|die)\s+)?"
                rf"(?P<n>{_TN})(?:[\s-]+(?:theme|design))?\s+(?:an|ein)$", re.I), False),
    # "Aktiviere Sayuri", "Nimm das Pergament-Theme"
    (re.compile(rf"^{_BITTE}(?:aktiviere|aktivier|nimm|nutze|nutz|verwende)\s+{_FUELL}(?:(?:das|den|die|dein|mein)\s+)?"
                rf"(?P<n>{_TN})(?:[\s-]+(?:theme|design))?$", re.I), False),
    # "Wechsle zu Sayuri", "Stell auf Dunkel"
    (re.compile(rf"^{_BITTE}(?:wechsle|wechsel|schalte|schalt|geh|gehe|stell|stelle)\s+{_FUELL}(?:um\s+)?(?:auf|zu|zum|zur|nach)\s+"
                rf"(?:(?:das|den|die)\s+)?(?P<n>{_TN})(?:[\s-]+(?:theme|design|modus))?(?:\s+um)?$", re.I), False),
    # "Zurueck auf Hell", "Zurueck zum hellen Theme"
    (re.compile(rf"^{_BITTE}(?:(?:schalte?|stell|stelle|wechsle?|geh|gehe|setz|setze|mach|mache)\s+{_FUELL})?"
                rf"(?:zurück|zurueck|wieder)\s+(?:auf|zu|zum|zur)\s+(?:(?:das|den|die)\s+)?(?P<n>{_TN})"
                r"(?:[\s-]+(?:theme|design|modus))?$", re.I), False),
    # Dunkelmodus, Dark Mode, Hellmodus, Light Mode
    (re.compile(rf"^{_BITTE}(?:(?:schalte?|mach|mache|aktiviere)\s+{_FUELL})?(?:(?:den|die|das)\s+)?"
                r"(?:(?P<n>dunkel|hell)[\s-]?modus|(?P<m>dark|light)[\s-]?mode)(?:\s+(?:an|ein|aktivieren))?$", re.I), False),
    # "Mach es dunkel", "Mach es wieder hell" (vage: koennte Licht meinen)
    (re.compile(rf"^{_BITTE}(?:mach|mache|stell|stelle|schalte|schalt)\s+{_FUELL}(?:es|alles|das)\s+(?:wieder\s+)?"
                r"(?P<n>hell|dunkel)$", re.I), True),
    (re.compile(rf"^{_BITTE}(?:mach|mache|stell|stelle|schalte|schalt)\s+{_FUELL}(?:den\s+bildschirm|die\s+anzeige|"
                r"das\s+display)\s+(?:wieder\s+)?(?P<n>hell|dunkel)$", re.I), False),
    # Mit Stichwort darf der Name auch unbekannt sein: "Theme Pergament", "Stell das Theme auf Sayuri", "Saga-Theme"
    (re.compile(rf"^{_BITTE}{_TH_MARK}(?:\s*:\s*|\s+)(?:(?:auf|zu|zum|zur|nach)\s+)?(?P<u>{_TH_NAME2})$", re.I), False),
    (re.compile(rf"^{_BITTE}{_TH_VERB}\s+{_FUELL}{_TH_ART}{_TH_MARK}\s+(?:(?:auf|zu|zum|zur|nach)\s+)?(?P<u>{_TH_NAME2})$",
                re.I), False),
    (re.compile(rf"^{_BITTE}(?:{_TH_VERB}\s+{_FUELL}{_TH_ART}|(?:das|dein|mein)\s+)?(?P<u>[^\s,?]+)[\s-]+(?:theme|design)(?:\s+(?:an|ein))?$",
                re.I), False),
]
_TH_FUELLER = frozenset("mal doch auch noch schnell anders neu neues nochmal bitte mein meine dein deine unser unsere".split())
# Woerter vor "Theme", die keinen Namen nennen, sondern beschreiben (3064): "Das neue Theme", "Mein Lieblings-Theme",
# "Das alte Theme" -> kein Hinweis "kenne ich nicht", sondern an die KI (die kennt Verlauf und Vorlieben eher als ein Muster)
_TH_BESCHREIBUNG = frozenset("""neue neuen neuer neueste neuesten alte alten altes alter vorige vorigen voriges vorherige
vorherigen vorheriges letzte letzten letztes naechste naechsten naechstes nächste nächsten nächstes andere anderen anderes
anderer aktuelle aktuellen aktuelles jetzige jetzigen bisherige bisherigen gleiche gleichen selbe selben schoene schoenen
schöne schönen schoenste schönste beste besten liebste liebsten lieblings liebling übliche üblichen uebliche ueblichen
normale normalen gewohnte gewohnten richtige richtigen""".split())
# Nur mit Stichwort (3064): "Das Dark-Theme", "Light-Theme". Nicht in _THEME_WORT, weil "Mach das Light an" Licht meint.
_THEME_WORT_STICH = dict(_THEME_WORT, dark="dunkel", light="hell")


# Markierung (3064, Pruefung): Satz mit Stichwort und beschreibendem Wort -> erkennen() gibt sofort None (an die KI);
# weder Theme noch ein anderes Muster (Timer, Liste, Home Assistant) darf ihn danach noch beanspruchen
_AN_DIE_KI = "an-die-ki"


def _theme_name(roh):
    """Frei gesagter Name (mit Stichwort) -> Theme-id, "" (unbekannt, aber ein Name), _AN_DIE_KI (beschreibend: "neue",
    "Lieblings-") oder None (kein Name: weiter mit den anderen Mustern, z. B. "Setz Theme auf die Einkaufsliste")."""
    w = [x for x in _woerter(roh) if x not in _NUR_ARTIKEL and x != "theme"]
    if len(w) > 1 and w[-1] in ("um", "an", "ein"):
        w = w[:-1]                              # "Stell das Theme auf Sayuri um", "Theme Sayuri an"
    if not w or len(w) > 2 or len(roh) > 30 or any(x in _STOPP or "liste" in x for x in w):
        return None
    if any(x in _TH_FUELLER or x in _TH_BESCHREIBUNG or x.startswith("lieblings") for x in w):
        return _AN_DIE_KI
    return _THEME_WORT_STICH.get(w[0], "") if len(w) == 1 else ""


def _theme_erkennen(s):
    s = re.sub(r"\s+bitte$", "", s, flags=re.I)
    for rx, vage in _THEME:
        m = rx.match(s)
        if not m:
            continue
        g = m.groupdict()
        if g.get("u") is not None:
            th = _theme_name(g["u"])
            if th is None:
                continue
            if th == _AN_DIE_KI:
                return _AN_DIE_KI
            return {"art": "theme", "theme": th or None, "vage": False}
        n = (g.get("n") or {"dark": "dunkel", "light": "hell"}.get((g.get("m") or "").casefold(), "")).casefold()
        th = _THEME_WORT.get(n)
        if th:
            return {"art": "theme", "theme": th, "vage": vage}
    return None


# --- Home Assistant an/aus (2962) --------------------------------------------------------------------------------------
_HA_VERB = r"(?:mach|mache|schalte|schalt|knips|knipse|dreh|drehe)"
# Richtungswoerter (casefold) -> an? Auch raum_ki.w_ha_aktion prueft damit, ob die Richtung einer Aktion zur Aeusserung passt
# (Pruefung 2962): HA_AN fuer turn_on/turn_off, HA_AUF fuer open_cover/close_cover. Die Muster in _HA nennen ihre Woerter
# selbst - "on"/"off" und HA_AUF loesen keinen Schnellweg aus
HA_AN = {"an": True, "ein": True, "aus": False, "ab": False, "einschalten": True, "anschalten": True, "anmachen": True,
         "ausschalten": False, "ausmachen": False, "abschalten": False, "on": True, "off": False}
HA_AUF = {k.casefold(): v for k, v in {
    "auf": True, "öffnen": True, "öffne": True, "oeffnen": True, "oeffne": True, "aufmachen": True, "hoch": True, "rauf": True,
    "herauf": True, "hochfahren": True, "open": True, "up": True,
    "zu": False, "schließen": False, "schließe": False, "schliessen": False, "schliesse": False, "zumachen": False,
    "runter": False, "herunter": False, "runterfahren": False, "close": False, "down": False}.items()}
_HA = [
    re.compile(rf"^{_BITTE}{_HA_VERB}\s+{_FUELL}(?P<z>.+?)\s+(?:wieder\s+)?(?P<r>an|ein|aus)$", re.I),
    re.compile(rf"^{_BITTE}(?:schalte|schalt|dreh|drehe)\s+{_FUELL}(?P<z>.+?)\s+(?:wieder\s+)?(?P<r>ab)$", re.I),
    re.compile(r"^(?P<z>.+?)\s+(?:wieder\s+)?(?P<r>an|aus|einschalten|anschalten|anmachen|ausschalten|ausmachen|abschalten)$", re.I),
]
HA_ZIEL_WOERTER = 6
# Funktionswoerter, die im Ziel stehen duerfen, aber nichts benennen (fuer den Vergleich mit dem Aktionsnamen)
HA_FUELL = frozenset("""der die das den dem des ein eine einen einem einer im in am an auf vom von zum zur beim bei hier dort
da mal noch doch auch schnell wieder bitte""".split())


def _ha_erkennen(s):
    for rx in _HA:
        m = rx.match(s)
        if not m:
            continue
        z = re.sub(r"^(?:(?:bitte|mal|doch|noch|auch|schnell)\s+)+", "", m.group("z").strip(" ,"), flags=re.I)
        z = re.sub(r"\s+(?:wieder|mal|bitte)$", "", z, flags=re.I).strip(" ,")
        w = _woerter(z)
        if not w or len(w) > HA_ZIEL_WOERTER or len(z) > 60 or re.search(r"[,?:;\"„“]", z):
            return None
        if any(x in _STOPP or x in ("und", "sowie", "plus", "timer", "liste") or x.endswith(_TH_STICHWORT) for x in w):
            return None                         # 3064: Theme-Stichwort (auch "Lieblingsdesign") ist nie ein HA-Ziel
        if all(x in HA_FUELL for x in w):
            return None
        return {"art": "ha", "ziel": z, "an": HA_AN[m.group("r").casefold()]}
    return None


def _eintrag(s):
    """Ein Eintrag wie gesagt (Artikel/Fuellwoerter vorn weg) oder None, wenn er nach Satz oder Pronomen aussieht."""
    s = _ARTIKEL.sub("", s.strip(" ,")).strip(" ,")
    s = re.sub(r"\s+bitte$", "", s, flags=re.I).strip()
    w = _woerter(s)
    if not w or len(w) > EINTRAG_WOERTER or any(x in _STOPP for x in w) or len(s) > 60:
        return None
    if len(w) == 1 and w[0] in _NUR_ARTIKEL:
        return None
    if re.search(r"[?:;\"„“]", s):
        return None
    return s[:1].upper() + s[1:] if s[:1].islower() else s


def _eintraege(s):
    teile = [x for x in re.split(r"\s*,\s*(?:und\s+)?|\s+und\s+|\s+sowie\s+", s.strip()) if x.strip()]
    if not teile or len(teile) > EINTRAEGE_MAX:
        return None
    out = [_eintrag(x) for x in teile]
    return out if all(out) else None


def _listenname(s):
    s = (s or "").strip(" ,")
    w = _woerter(s)
    # Listennamen sind kurz; ein Nebensatz ("Liste und sag mir ...") findet ohnehin keine Freigabe, aber frueh raus
    if not w or len(w) > 4 or any(x in _STOPP for x in w) or "," in s:
        return None
    return s


def erkennen(text):
    """-> Absicht (dict) oder None (an die KI). Reine Textpruefung, keine Datenbank."""
    s = _rein(text)
    if not s or len(s) > 200:
        return None
    frage = s.endswith("?") or s.endswith("？")
    s = s.rstrip("?？ ").strip()
    # Hoeflichkeit am Satzende ("..., bitte." / "... bitte") gilt fuer alle Muster gleich: weg. Whisper setzt gern ein Komma;
    # auch "Bitte, ..." vorn wie ohne Komma. Ein "bitte" mitten im Satz bleibt (die Muster kennen es dort).
    s = re.sub(r"(?<=\S)[\s,]+bitte$", "", s, flags=re.I)
    s = re.sub(r"^bitte\s*,\s*(?=\S)", "bitte ", s, flags=re.I)
    if not s:
        return None
    for rx in _UHR:
        if rx.match(s):
            return {"art": "uhrzeit"}
    for rx in _LESEN:
        m = rx.match(s)
        if m:
            liste = _listenname(m.group("l"))
            return {"art": "lesen", "liste": liste} if liste else None
    if frage:
        return None                             # eine Frage ist keine Bitte zum Schreiben/Timer
    # Theme (3049) vor Timer und Listen: "Setz das Theme auf Sayuri" passt sonst auf das Listenmuster (Liste "Sayuri")
    th = _theme_erkennen(s)
    if th == _AN_DIE_KI:
        return None                             # 3064: beschreibendes Wort mit Stichwort ("Mach das neue Design an")
    if th:
        return th
    # Timer vor den Listen: "Setz einen Timer auf 5 Minuten" passt sonst auf das Listenmuster (Liste "5 Minuten")
    for rx in _TIMER:
        m = rx.match(s)
        if m:
            sek = _dauer_frei(m.group("d"))
            name = (m.group("n") or "").strip()
            if sek is None:
                return None
            if name:
                w = _woerter(name)
                if not w or len(w) > NAME_WOERTER or any(x in _STOPP for x in w):
                    return None
                name = name[:1].upper() + name[1:]
            return {"art": "timer", "name": name, "sekunden": sek}
    for rx in _HINZU:
        m = rx.match(s)
        if m:
            liste, eintraege = _listenname(m.group("l")), _eintraege(m.group("e"))
            return {"art": "hinzufuegen", "liste": liste, "eintraege": eintraege} if liste and eintraege else None
    for rx in _ABHAKEN:
        m = rx.match(s)
        if m:
            e = _eintrag(m.group("e"))
            liste = _listenname(m.group("l")) if m.group("l") else None
            if not e or (m.group("l") and not liste) or len(_eintraege(m.group("e")) or []) != 1:
                return None
            return {"art": "abhaken", "liste": liste, "eintrag": e}
    # Home Assistant (2962) zuletzt: aendert nichts an Saetzen, die vorher ein anderes Muster hatten
    return _ha_erkennen(s)


# --- Liste unter den Freigaben finden -------------------------------------------------------------------------------
def _norm(s):
    s = unicodedata.normalize("NFKC", s if isinstance(s, str) else "").casefold()
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s)).strip()


def _stamm(n):
    """'einkaufsliste' / 'einkauf liste' / 'einkaufen' / 'einkauf' -> 'einkauf' (nur fuer den Vergleich)."""
    n = n.replace(" ", "")
    for suf in ("sliste", "liste"):
        if n.endswith(suf) and len(n) > len(suf):
            n = n[:-len(suf)]
            break
    for suf in ("en", "e", "n", "s"):
        if n.endswith(suf) and len(n) - len(suf) >= 3:
            return n[:-len(suf)]
    return n


def liste_finden(listen, wert):
    """Gesagten Listennamen unter den freigegebenen Listen (lage()["listen"]) aufloesen -> Liste oder None (unbekannt
    oder mehrdeutig -> KI). Erst genau (normalisiert), dann ueber den Stamm ("Einkaufsliste" -> "Einkauf"). "Liste" allein
    nur, wenn genau eine Liste freigegeben ist."""
    w = _norm(wert)
    if not w or not listen:
        return None
    genau = [x for x in listen if _norm(x["titel"]) == w]
    if genau:
        return genau[0] if len(genau) == 1 else None
    if w == "liste":
        return listen[0] if len(listen) == 1 else None
    st = _stamm(w)
    if not st:
        return None
    treffer = [x for x in listen if _stamm(_norm(x["titel"])) == st]
    return treffer[0] if len(treffer) == 1 else None
