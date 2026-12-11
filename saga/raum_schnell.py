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
  {"art": "timer_stopp", "name": "...", "alle": bool}                        Timer stopp, Stopp den Timer (fuer Nudeln), Brich alle
                                                                             Timer ab, Mach den Timer aus (nur Echo-Dots, sonst KI)
  {"art": "theme", "theme": "<id>"|None, "vage": bool}                       Mach Sayuri an, Theme Pergament, Zurueck auf Hell,
                                                                             Saga-Theme, Mach es dunkel (3049), Aktiviere das
                                                                             Design Sayuri (3236; auch en: activate the Sayuri theme)
  {"art": "theme", "theme": None, "vage": False, "vorher": True}            Nimm wieder das alte Design, Vorheriges Design,
                                                                             Zurueck zum alten Theme (3236; en: previous theme)
  {"art": "ha", "ziel": "<wie gesagt>", "an": bool}                         Mach das Licht in der Kueche an, Schalte das
                                                                             Kuechenlicht aus, Licht aus, Kuechenlicht einschalten
                                                                             (2962; nur, wenn kein anderes Muster passt)
  {"art": "player", "aktion": "zeigen|schliessen|festhalten"}                  zeig den Player, Player schliessen, Vollbild lassen /
                                                                             Player anlassen / Cover anzeigen (3128; auch en und es)
  {"art": "medien", "befehl": "pausieren|weiter|naechste|vorherige|lauter|leiser|lautstaerke"}   Pause, weiter, naechstes/vorheriges Lied,
                                                                             lauter, leiser (3051; auch en und es, siehe unten)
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
{"art": "spielen", "was", "typ", "kuenstler", "folge", "ort", "roh"}   Spiel X, Spiel das Album X (von Y), Spiel die Playlist X,
                                                                             Spiel (eine Folge von) X, mit "im <Raum>"/"auf <Player>" (3051 Schritt 2)
Sonst nur Deutsch (sprache "de"); andere Sprachen gehen ausser den Medien-Saetzen (en, es) und den Design-Saetzen (en, 3236)
immer an die KI."""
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

# Timer stoppen (Nachtrag 3258): nur Echo-Dots - Saga haelt deren Timer (saga/echo_timer.py); ein Display stellt seine
# Timer selbst, raum_ki gibt den Satz dort an die KI. "alle" -> alle des Geraets; sonst genau einer laufend oder per Name.
_TS_ART = r"(?:(?P<alle>alle)\s+(?:(?:die|meine|unsere)\s+)?|(?:den|die|meinen|meine|unseren|unsere|diesen)\s+)?"
_TS_NAME = r"(?:\s+(?:für|fuer)\s+(?:die\s+|den\s+|das\s+)?(?P<n>[^,?]+?))?"
_TS_VERB = r"(?:stopp|stop|stoppen|abbrechen|beenden|aus|ausmachen|ausschalten|löschen|loeschen)"
_TIMER_STOPP = [
    re.compile(rf"^{_BITTE}{_TS_ART}timer{_TS_NAME}\s+{_TS_VERB}$", re.I),
    re.compile(rf"^{_BITTE}(?:stopp|stop|stoppe|beende|beend|lösch|lösche|loesch|loesche)\s+{_FUELL}{_TS_ART}timer{_TS_NAME}$", re.I),
    re.compile(rf"^{_BITTE}(?:brich|breche)\s+{_FUELL}{_TS_ART}timer{_TS_NAME}\s+ab$", re.I),
    re.compile(rf"^{_BITTE}(?:mach|mache|schalt|schalte)\s+{_FUELL}{_TS_ART}timer{_TS_NAME}\s+aus$", re.I),
]


# --- Theme (3049) ------------------------------------------------------------------------------------------------------
_TH_ART = r"(?:(?:das|den|die|dein|mein|zum|zur|auf|zu|wieder|zurück|zurueck)\s+)*"
_TH_MARK = r"(?:theme|design|darstellung|farbschema)"
_TH_STICHWORT = ("theme", "design", "darstellung", "farbschema")
# _ha_erkennen (3064, 3080): dieselben Stichwoerter samt Mehrzahl, gebeugten Formen und "Thema" - ein Wort, das auf eines davon
# endet ("Lieblingsdesign", "Designs", "Darstellungen", "Themen"), ist nie ein Ziel fuer den Home-Assistant-Schnellweg
_TH_STICHWORT_HA = _TH_STICHWORT + ("themes", "designs", "darstellungen", "farbschemas", "farbschemata", "farbschemen",
                                    "thema", "themas", "themen")
# 3236: dazu aktiviere/aktivier und benutze ("Aktiviere das Design Sayuri" ging vorher an die KI)
_TH_VERB = (r"(?:wechsle|wechsel|stell|stelle|setz|setze|ändere|aendere|schalte|schalt|mach|mache|nimm|nutze|nutz|verwende|"
            r"wähle|waehle|geh|gehe|aktiviere|aktivier|benutze|benutz)")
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
    # 3236: "Das Design auf Sayuri umstellen" (Artikel vorn, Verb hinten): nur mit Praeposition, sonst ist "Das Theme gefaellt mir" kein Name
    (re.compile(rf"^{_BITTE}(?:das|dein|mein)\s+{_TH_MARK}\s+(?:auf|zu|zum|zur|nach)\s+(?P<u>{_TH_NAME2})$", re.I), False),
    (re.compile(rf"^{_BITTE}(?:{_TH_VERB}\s+{_FUELL}{_TH_ART}|(?:das|dein|mein)\s+)?(?P<u>[^\s,?]+)[\s-]+(?:theme|design)(?:\s+(?:an|ein))?$",
                re.I), False),
]
# 3236: Verb am Satzende ("Design auf Sayuri umstellen") gehoert nicht zum Namen; steht es allein ("Design aendern"), fehlt der
# Name -> an die KI. Dazu Woerter, die nach/vor "Design/Theme" keinen Namen nennen ("Theme Song", "Designer")
_TH_ENDVERB = frozenset("""umstellen einstellen stellen wechseln umschalten schalten aendern ändern setzen machen aktivieren
nehmen nutzen verwenden benutzen waehlen wählen auswaehlen auswählen tauschen ersetzen umstelle umstellt stell stelle wechsle
wechsel ändere aendere setz setze schalt schalte mach mache aktiviere nimm nutze verwende benutze wähle waehle""".split())
_TH_KEIN_NAME = frozenset("song songs lied lieder musik designer designerin designern grafik web interior".split())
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


# Vorheriges Design (3236): nur mit Stichwort und einem Wort fuer "vorher" (alt, vorherig, vorig, bisherig) - "letzte" bleibt bei
# der KI (koennte "das letzte in der Liste" heissen). Gespeichert ist es beim Display (einstellungen["theme_vorher"]).
_TH_VORHER_WORT = r"(?:alte|alten|altes|vorherige|vorherigen|vorheriges|vorige|vorigen|voriges|bisherige|bisherigen|bisheriges)"
_TH_VORHER_VERB = (r"(?:nimm|nutze|nutz|verwende|benutze|benutz|aktiviere|aktivier|mach|mache|schalte|schalt|stell|stelle|setz|setze|"
                   r"wechsle|wechsel|geh|gehe|hol|hole)")
_TH_VORHER = re.compile(
    rf"^{_BITTE}(?:{_TH_VORHER_VERB}\s+{_FUELL})?(?:wieder\s+)?(?:(?:zurück|zurueck)\s+)?(?:(?:auf|zu|zum|zur)\s+)?"
    rf"(?:(?:das|den|die|dem|mein|meinem|unser|unserem)\s+)?(?:wieder\s+)?{_TH_VORHER_WORT}[\s-]*{_TH_MARK}"
    r"(?:\s+(?:wieder|zurück|zurueck))?(?:\s+(?:an|ein|her|zurück|zurueck))?$", re.I)

# Englisch (3236): nur mit Stichwort theme/design (ausser "dark/light mode"), Namen englisch oder wie in THEME_NAMEN
_THEME_WORT_EN = {"light": "hell", "dark": "dunkel", "default": "hell", "standard": "hell", "saga": "saga", "sayuri": "sayuri",
                  "parchment": "pergament", "pergament": "pergament"}
_THEME_WORT_EN.update({x: "sayuri" for x in _SAYURI_WHISPER})
_EN_VERB = r"(?:please\s+)?(?:activate|use|enable|apply|choose|select|pick|switch\s+to|change\s+to|go\s+to|turn\s+on|set)"
_EN_MARK = r"(?:theme|design)"
_EN_NAME = r"(?P<u>[^\s,?]+)"
_THEME_EN = [
    re.compile(rf"^{_EN_VERB}\s+(?:the\s+)?{_EN_NAME}[\s-]+{_EN_MARK}(?:\s+on)?$", re.I),                 # activate the Sayuri theme
    re.compile(rf"^{_EN_VERB}\s+(?:the\s+)?{_EN_MARK}\s+(?:to\s+)?{_EN_NAME}$", re.I),                    # activate theme Sayuri
    re.compile(rf"^(?:please\s+)?(?:switch|change|set)\s+(?:the\s+)?{_EN_MARK}\s+to\s+(?:the\s+)?{_EN_NAME}$", re.I),
    re.compile(rf"^(?:please\s+)?{_EN_MARK}(?:\s*:\s*|\s+){_EN_NAME}$", re.I),                             # theme: Sayuri
    re.compile(rf"^(?:please\s+)?(?:the\s+)?{_EN_NAME}[\s-]+{_EN_MARK}$", re.I),                            # the Sayuri theme
    re.compile(r"^(?:please\s+)?(?:(?:turn\s+on|enable|activate|use|switch\s+to)\s+)?(?:the\s+)?(?P<m>dark|light)\s+mode(?:\s+on)?$", re.I),
]
_THEME_EN_VORHER = re.compile(
    r"^(?:please\s+)?(?:(?:go|switch|change)\s+back\s+to\s+|(?:use|activate|restore|enable|apply)\s+|back\s+to\s+)?(?:the\s+)?"
    r"(?:previous|old|former|earlier)\s+(?:theme|design)(?:\s+again)?$", re.I)
_EN_BESCHREIBUNG = frozenset("""new old other another next current favorite favourite best nice my your our same usual normal
right different last previous""".split())


_EN_KEIN_NAME = frozenset("""song songs music tune change changes switch set settings setting color colour colors colours options
list picker designer designers park""".split())


def _theme_en(s):
    """Englischer Satz (3236) -> wie _theme_erkennen (Theme-Absicht), _AN_DIE_KI oder None."""
    s = re.sub(r",?\s+please$", "", s, flags=re.I)
    if _THEME_EN_VORHER.match(s):
        return {"art": "theme", "theme": None, "vage": False, "vorher": True}
    for nr, rx in enumerate(_THEME_EN):
        m = rx.match(s)
        if not m:
            continue
        if m.groupdict().get("m"):
            return {"art": "theme", "theme": _THEME_WORT_EN[m.group("m").casefold()], "vage": False}
        u = m.group("u").casefold()
        if u in ("the", "a", "my", "your", "theme", "design", "to"):
            continue
        if u in _EN_BESCHREIBUNG:
            return _AN_DIE_KI
        if u in _EN_KEIN_NAME or (nr in (3, 4) and u not in _THEME_WORT_EN):
            return _AN_DIE_KI                   # "change theme", "theme song": ohne Verb nur bekannte Namen, sonst die KI
        return {"art": "theme", "theme": _THEME_WORT_EN.get(u), "vage": False}
    return None


# Markierung (3064, Pruefung): Satz mit Stichwort und beschreibendem Wort -> erkennen() gibt sofort None (an die KI);
# weder Theme noch ein anderes Muster (Timer, Liste, Home Assistant) darf ihn danach noch beanspruchen
_AN_DIE_KI = "an-die-ki"


def _theme_name(roh):
    """Frei gesagter Name (mit Stichwort) -> Theme-id, "" (unbekannt, aber ein Name), _AN_DIE_KI (beschreibend: "neue",
    "Lieblings-") oder None (kein Name: weiter mit den anderen Mustern, z. B. "Setz Theme auf die Einkaufsliste")."""
    w = [x for x in _woerter(roh) if x not in _NUR_ARTIKEL and x != "theme"]
    if len(w) > 1 and w[-1] in ("um", "an", "ein"):
        w = w[:-1]                              # "Stell das Theme auf Sayuri um", "Theme Sayuri an"
    if len(w) > 1 and w[-1] in _TH_ENDVERB:
        w = w[:-1]                              # 3236: "Design auf Sayuri umstellen"
    if w and all(x in _TH_ENDVERB or x in _TH_KEIN_NAME for x in w):
        return _AN_DIE_KI                       # 3236: "Design aendern", "Theme Song": kein Name genannt
    if not w or len(w) > 2 or len(roh) > 30 or any(x in _STOPP or "liste" in x for x in w):
        return None
    if any(x in _TH_FUELLER or x in _TH_BESCHREIBUNG or x.startswith("lieblings") for x in w):
        return _AN_DIE_KI
    return _THEME_WORT_STICH.get(w[0], "") if len(w) == 1 else ""


def _theme_erkennen(s):
    s = re.sub(r"\s+bitte$", "", s, flags=re.I)
    if _TH_VORHER.match(s):                     # 3236: "Nimm wieder das alte Design" (vor der 3064-Regel "beschreibend -> KI")
        return {"art": "theme", "theme": None, "vage": False, "vorher": True}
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
# selbst - "on"/"off", es/ru und HA_AUF loesen keinen Schnellweg aus.
# 3080: dazu "anknipsen", "schließ" sowie es und ru (einzelne Woerter: Imperativ und Infinitiv). "auf" steht bewusst NUR in
# HA_AUF: "Heizung auf" kann an, waermer oder offen heissen - fuer turn_on ist es kein Richtungswort (nachfragen statt raten).
# Thai trennt Woerter nicht durch Leerzeichen (und "ปิด" steckt in "เปิด") - dafuer gibt es keine Liste; ein th-Display
# fragt nach gelesenen Daten deshalb immer nach.
HA_AN = {k.casefold(): v for k, v in {
    "an": True, "ein": True, "aus": False, "ab": False, "einschalten": True, "anschalten": True, "anmachen": True,
    "anknipsen": True, "ausschalten": False, "ausmachen": False, "abschalten": False, "ausknipsen": False,
    "on": True, "off": False,
    "enciende": True, "encender": True, "prende": True, "prender": True, "apaga": False, "apagar": False,
    "включи": True, "включить": True, "включите": True, "выключи": False, "выключить": False, "выключите": False}.items()}
HA_AUF = {k.casefold(): v for k, v in {
    "auf": True, "öffnen": True, "öffne": True, "oeffnen": True, "oeffne": True, "aufmachen": True, "hoch": True, "rauf": True,
    "herauf": True, "hochfahren": True, "open": True, "up": True,
    "zu": False, "schließen": False, "schließe": False, "schließ": False, "schliessen": False, "schliesse": False,
    "schliess": False, "zumachen": False, "runter": False, "herunter": False, "runterfahren": False, "close": False,
    "down": False,
    "abre": True, "abrir": True, "sube": True, "subir": True, "cierra": False, "cerrar": False, "baja": False, "bajar": False,
    "открой": True, "открыть": True, "откройте": True, "подними": True, "поднять": True,
    "закрой": False, "закрыть": False, "закройте": False, "опусти": False, "опустить": False}.items()}
# Verneinung (3080): steht eines dieser Woerter vor einem Richtungswort (im Satzteil seit dem vorigen), zaehlt es nicht
# ("Mach das Licht nicht an") - raum_ki.richtung_passt fragt dann nach
HA_NICHT = frozenset("nicht nichts kein keine keinen nie niemals not never dont don doesnt no nunca не нет".split())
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
        if any(x in _STOPP or x in ("und", "sowie", "plus", "timer", "liste") or x.endswith(_TH_STICHWORT_HA) for x in w):
            return None                         # 3064/3080: Theme-Stichwort (auch "Lieblingsdesign", "Designs") ist nie ein HA-Ziel
        if all(x in HA_FUELL for x in w):
            return None
        return {"art": "ha", "ziel": z, "an": HA_AN[m.group("r").casefold()]}
    return None


# --- Medien (3051): Pause, weiter, lauter, leiser, naechstes/vorheriges Lied ----------------------------------------------
# Wortbasiert statt Muster: ein Satz zaehlt nur, wenn die Wortfolge (ohne Fuellwoerter und Artikel) genau eine der festen
# Wendungen ist bzw. bei lauter/leiser JEDES Wort bekannt ist. Alles andere ("Mach das Licht leiser", "Pause fuer den Timer")
# geht weiter wie bisher. Gilt in de, en und es; alles andere an Mustern in diesem Modul bleibt Deutsch.
_M_TAB = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ñ": "n"})
_M_FUELL = {"de": "bitte mal doch schnell einfach kurz", "en": "please just quickly now", "es": "ya"}
_M_ART = {"de": "der die das den dem des ein einen", "en": "the a an this that it", "es": "el la los las un una lo"}
_M_OBJ = {"de": "musik wiedergabe lied song titel film serie video folge podcast hoerbuch fernseher tv",
          "en": "music playback song track video movie show episode podcast tv",
          "es": "musica reproduccion cancion video pelicula serie podcast tele television"}
_M_NOMEN = {"de": "lied song titel track stueck kapitel folge video film musikstueck",
            "en": "song track video episode movie chapter",
            "es": "cancion pista capitulo episodio video"}
_M_SPEC = {
    "de": {"pausieren": ["pause", "pausiere", "pausier", "pausieren", "pausiere {o}", "pausier {o}", "{o} pausieren", "pause {o}",
                         "{o} pause", "halt {o} an", "halte {o} an", "{o} anhalten", "wiedergabe stoppen"],
           "weiter": ["weiter", "weiter geht", "weiter gehts", "weiterspielen", "fortsetzen", "abspielen", "play", "spiel weiter",
                      "spiele weiter", "mach weiter", "mache weiter", "weiter abspielen", "{o} weiter", "{o} fortsetzen",
                      "{o} weiterspielen", "spiel {o} weiter", "spiele {o} weiter", "mach {o} weiter", "setz {o} fort",
                      "setze {o} fort", "{o} wieder abspielen"],
           "naechste": ["naechstes {n}", "naechster {n}", "naechste {n}", "naechsten {n}", "spiel naechstes {n}",
                        "spiel naechsten {n}", "spiele naechstes {n}", "zum naechsten {n}", "weiter zum naechsten {n}",
                        "spring zum naechsten {n}", "springe zum naechsten {n}", "geh zum naechsten {n}",
                        "{n} ueberspringen", "ueberspring {n}", "ueberspringe {n}", "skip", "skippe", "ueberspringen",
                        "skip {n}", "{n} skippen"],
           "vorherige": ["vorheriges {n}", "voriges {n}", "vorheriger {n}", "voriger {n}", "vorherige {n}", "vorige {n}",
                         "letztes {n}", "spiel vorheriges {n}", "spiel voriges {n}", "spiele vorheriges {n}",
                         "zum vorherigen {n}", "zurueck zum vorherigen {n}", "zum vorigen {n}", "zurueck zum vorigen {n}",
                         "geh zum vorherigen {n}", "spring zum vorherigen {n}", "{n} zurueck", "zurueck {n}"]},
    "en": {"pausieren": ["pause", "pause {o}", "{o} pause"],
           "weiter": ["resume", "continue", "play", "unpause", "keep playing", "continue playing", "resume {o}", "continue {o}",
                      "unpause {o}", "play {o}"],
           "naechste": ["next {n}", "play next {n}", "skip", "skip {n}", "skip to next {n}", "next one", "skip one",
                        "go to next {n}"],
           "vorherige": ["previous {n}", "last {n}", "play previous {n}", "go to previous {n}", "go back {n}",
                         "go back to previous {n}", "play last {n}", "previous one", "back one {n}"]},
    "es": {"pausieren": ["pausa", "pausar", "pausa {o}", "pausar {o}", "pon pausa", "pon {o} en pausa", "{o} en pausa"],
           "weiter": ["continua", "continuar", "sigue", "seguir", "reanuda", "reanudar", "continua {o}", "continuar {o}",
                      "sigue {o}", "reanuda {o}", "reanudar {o}", "pon play", "dale al play"],
           "naechste": ["siguiente {n}", "{n} siguiente", "proxima {n}", "{n} proxima", "salta", "saltar", "salta {n}",
                        "saltar {n}", "pasa a siguiente {n}", "pon siguiente {n}", "pasa {n}"],
           "vorherige": ["{n} anterior", "anterior {n}", "pon {n} anterior", "vuelve a {n} anterior", "vuelve {n} anterior",
                         "pon anterior {n}"]},
}


def _m_phrasen(spec, obj, nomen):
    out = {}
    for befehl, wendungen in spec.items():
        for w in wendungen:
            if "{o}" in w:
                out.update({w.format(o=o): befehl for o in obj.split()})
            elif "{n}" in w:
                out.update({w.format(n=n): befehl for n in nomen.split()})
            else:
                out[w] = befehl
    return out


_M_PHRASEN = {sp: _m_phrasen(spec, _M_OBJ[sp], _M_NOMEN[sp]) for sp, spec in _M_SPEC.items()}
# lauter/leiser: nur Woerter aus "voll", genau eine Richtung (auf/ab), dazu ein Bezug (lauter/leiser selbst, Lautstaerke, Musik)
_M_LAUT = {
    "de": {"auf": "lauter hoch rauf herauf erhoehen erhoehe hoeher aufdrehen aufdrehe",
           "ab": "leiser runter herunter senken senke reduzieren reduziere verringern verringere niedriger runterdrehen runterdrehe",
           "bezug": "lauter leiser lautstaerke musik ton",
           "voll": "mach mache stell stelle dreh drehe die den das es alles mir uns musik ton lautstaerke wiedergabe fernseher tv "
                   "etwas bisschen ein wenig ganz noch mal doch bitte machen stellen drehen auf ab kurz schnell einfach"},
    "en": {"auf": "louder up higher increase raise", "ab": "quieter softer down lower decrease reduce",
           "bezug": "louder quieter softer volume music",
           "voll": "make it turn the music tv volume a bit little please just up down louder quieter softer lower higher "
                   "increase decrease raise reduce set"},
    "es": {"auf": "sube subir alto fuerte aumenta aumentar", "ab": "baja bajar bajo suave bajito disminuye reduce",
           "bezug": "volumen musica mas",
           "voll": "pon ponlo ponla mas el la volumen musica tele un poco poquito por favor sube subir alto fuerte aumenta "
                   "aumentar baja bajar bajo suave bajito disminuye reduce"},
}


def _m_woerter(s):
    s = s.casefold().translate(_M_TAB).replace("'", "").replace("’", "")
    return re.findall(r"[a-z0-9]+", s)


# Ortsangabe am Ende: "im Wohnzimmer", "in der Kueche", "auf dem Apple TV", "am Fernseher" (fest: Praeposition + Artikel bzw. "im"/"am") -
# ohne Artikel ("auf Bad Radio", "in 5 Minuten") nur als lose Angabe: sie zaehlt nur, wenn sie einen Player oder Raum dieses Displays trifft
_M_ORT = {"de": "im in auf am bei", "en": "in on at", "es": "en"}
_M_ORT_FEST = {"de": ({"im", "am"}, {"in", "auf", "bei"}), "en": (set(), {"in", "on", "at"}), "es": (set(), {"en"})}
_M_ZEIT = frozenset("""minute minuten stunde stunden sekunde sekunden tag tagen woche wochen moment augenblick minute minutes hour hours
second seconds day days week weeks minuto minutos hora horas segundo segundos dia dias semana semanas""".split())


def _medien_kern(w, sprache):
    """Wortfolge ohne Ortsangabe -> Befehl oder None."""
    lo = _M_LAUT[sprache]
    ws = set(w)
    if ws and ws <= set((lo["voll"] + " " + lo["auf"] + " " + lo["ab"]).split()):
        auf, ab = ws & set(lo["auf"].split()), ws & set(lo["ab"].split())
        if bool(auf) != bool(ab) and ws & set(lo["bezug"].split()):
            return "lauter" if auf else "leiser"
    skip = set(_M_FUELL[sprache].split()) | set(_M_ART[sprache].split())
    return _M_PHRASEN[sprache].get(" ".join(x for x in w if x not in skip))


# --- Lautstaerke auf einen Wert (3344): "Lautstaerke auf 40 Prozent", "Lautstaerke 4" (Stufe 0-10), "mach leiser auf 30 %" ---------
# Wie lauter/leiser wortbasiert: JEDES Wort muss bekannt sein (Fuellwort, Bezug, Zahl), sonst geht der Satz weiter ("Stell einen Timer
# auf 40 Minuten", "Mach das Licht auf 40 Prozent"). Genau eine Zahl (Ziffern oder Zahlwort). "Prozent" -> Prozent, "Stufe" -> mal 10,
# sonst eine Zahl bis 10 als Stufe (Lautstaerke 5 = 50 %), darueber Prozent. Werte ueber 100 werden auf 100 begrenzt.
_L_EINER = {"de": "null eins zwei drei vier fuenf sechs sieben acht neun zehn elf zwoelf dreizehn vierzehn fuenfzehn sechzehn "
                  "siebzehn achtzehn neunzehn",
            "en": "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                  "seventeen eighteen nineteen"}
_L_ZEHNER = {"de": "zwanzig dreissig vierzig fuenfzig sechzig siebzig achtzig neunzig",
             "en": "twenty thirty forty fifty sixty seventy eighty ninety"}
_L_WORTE = {
    "de": {"proz": "prozent", "stufe": "stufe level", "bezug": "lautstaerke lauter leiser", "mit": "musik ton wiedergabe",
           "voll": "mach mache stell stelle dreh drehe setz setze die den das es auf an bitte mal doch lautstaerke musik ton "
                   "wiedergabe lauter leiser etwas kurz schnell einfach stellen drehen machen setzen einstellen stell ein "
                   "fernseher tv zu"},
    "en": {"proz": "percent", "stufe": "level step", "bezug": "volume louder quieter softer", "mit": "music sound playback",
           "voll": "set make turn the to at it please just volume music sound playback louder quieter softer up down tv "
                   "of a"},
}


def _l_zahlen(w, sprache):
    """Wortfolge -> (Liste der Zahlen, uebrige Woerter). Ziffern und Zahlwoerter (de: vierzig, fuenfundzwanzig, hundert;
    en: forty, forty five, hundred). "ein"/"a" sind Artikel, keine Zahl."""
    ein = dict(zip(_L_EINER[sprache].split(), range(20)))
    zeh = dict(zip(_L_ZEHNER[sprache].split(), range(20, 100, 10)))
    zahlen, rest, i = [], [], 0
    while i < len(w):
        x = w[i]
        v = None
        if x.isdigit() and len(x) <= 4:
            v = int(x)
        elif x in ("hundert", "einhundert", "hundred") or (x == "one" and w[i + 1:i + 2] == ["hundred"]):
            v = 100
            if x == "one":
                i += 1
        elif x in ein:
            v = ein[x]
        elif x in zeh:
            v = zeh[x]
            if sprache == "en" and w[i + 1:i + 2] and w[i + 1] in ein and 1 <= ein[w[i + 1]] <= 9:
                v += ein[w[i + 1]]
                i += 1
        elif sprache == "de" and "und" in x:
            a, _, b = x.partition("und")
            if a in ein and 1 <= ein[a] <= 9 and b in zeh:
                v = zeh[b] + ein[a]
        if v is None:
            rest.append(x)
        else:
            zahlen.append(v)
        i += 1
    return zahlen, rest


def _lautstaerke_kern(w, sprache):
    """Wortfolge -> Lautstaerke 0..100 (Prozent) oder None."""
    if sprache not in _L_WORTE:
        return None
    cfg = _L_WORTE[sprache]
    zahlen, rest = _l_zahlen(w, sprache)
    if len(zahlen) != 1:
        return None
    proz, stufe = set(cfg["proz"].split()), set(cfg["stufe"].split())
    bekannt = set(cfg["voll"].split()) | proz | stufe
    if any(x not in bekannt for x in rest):
        return None
    rs = set(rest)
    for i, x in enumerate(w[:-1]):              # "zwei mal lauter" ist relativ, kein Wert
        if w[i + 1] in ("mal", "times", "time") and _l_zahlen([x], sprache)[0]:
            return None
    if sprache == "en" and rs & {"up", "down"} and "to" not in rs:
        return None                             # "turn the volume up one" = Schritte, nicht "auf"
    if not (rs & set(cfg["bezug"].split()) or (rs & set(cfg["mit"].split()) and rs & (proz | stufe))):
        return None
    if rs & proz and rs & stufe:
        return None
    n = zahlen[0]
    if rs & stufe:
        if n > 10:
            return None                         # Stufen gibt es nur 0-10
        n *= 10
    elif not rs & proz and n <= 10:
        n *= 10                                 # "Lautstaerke 5" = Stufe 5 von 10
    return max(0, min(100, n))


def _medien_erkennen(s, sprache):
    """Satz -> {"art": "medien", "befehl": ..., "ort": <genannter Player/Raum oder "">} oder None. Eine Ortsangabe am Ende
    ("Pause im Wohnzimmer", "lauter auf dem Apple TV", "pause in the kitchen") nennt den Player ausdruecklich."""
    if sprache not in _M_PHRASEN:
        return None
    w = _m_woerter(s)
    if not w or len(w) > 10:
        return None
    pct = _lautstaerke_kern(_m_woerter(s.replace("%", " " + _L_WORTE[sprache]["proz"] + " ")), sprache) if sprache in _L_WORTE else None
    if pct is not None:
        return {"art": "medien", "befehl": "lautstaerke", "wert": pct / 100, "ort": "", "ort_fest": False}
    befehl = _medien_kern(w, sprache)
    if befehl:
        return {"art": "medien", "befehl": befehl, "ort": "", "ort_fest": False}
    art = set(_M_ART[sprache].split())
    allein, mit_artikel = _M_ORT_FEST[sprache]
    for i, x in enumerate(w):
        if i and x in _M_ORT[sprache].split():
            rest = w[i + 1:]
            ort = [y for y in rest if y not in art]
            if not 0 < len(ort) <= 4 or any(y.isdigit() or y in _M_ZEIT for y in ort):
                continue                                # "in 5 Minuten", "auf Montag 8": keine Ortsangabe
            befehl = _medien_kern(w[:i], sprache)
            if befehl:
                fest = x in allein or (x in mit_artikel and bool(rest) and rest[0] in art)
                return {"art": "medien", "befehl": befehl, "ort": " ".join(ort), "ort_fest": fest}
    return None


# --- Vollbild-Player (3128): zeig den Player, Player schliessen, Vollbild lassen --------------------------------------------------
# Wie die Medien-Saetze wortbasiert: Fuellwoerter und Artikel weg, dann muss die Wortfolge genau eine feste Wendung sein
# (Reihenfolge der Woerter ist Teil der Wendung). Antwort ist eine Display-Aktion (client_actions), die das Display umsetzt.
_PLAYER_SPEC = {
    "de": {"zeigen": ["zeig player", "zeige player", "zeig mir player", "zeige mir player", "player zeigen", "player anzeigen",
                      "player oeffnen", "oeffne player", "oeffnen player", "zeig vollbild player", "zeig player vollbild",
                      "zeig mir player vollbild", "player vollbild", "vollbild player"],
           "schliessen": ["player schliessen", "schliess player", "schliesse player", "schliess player zu", "schliesse player zu",
                          "player zu", "player ausblenden", "blende player aus", "player beenden", "beende player",
                          "vollbild schliessen", "schliess vollbild", "schliesse vollbild"],
           "festhalten": ["vollbild lassen", "lass vollbild", "lass vollbild an", "lass vollbild offen", "vollbild anlassen",
                          "vollbild offen lassen", "vollbild bleiben", "vollbild halten", "halt vollbild", "halte vollbild",
                          "player anlassen", "player an lassen", "lass player an", "lass player offen", "player offen lassen",
                          "player offen halten", "halt player offen", "halte player offen", "player bleiben",
                          "cover anzeigen", "zeig cover", "zeige cover", "cover zeigen", "zeig cover an", "zeige cover an",
                          "zeig mir cover", "zeige mir cover", "cover vollbild"]},
    "en": {"zeigen": ["show player", "show player fullscreen", "show fullscreen player", "open player", "open player fullscreen",
                      "show me player", "player fullscreen"],
           "schliessen": ["close player", "hide player", "close fullscreen player", "close fullscreen", "player close",
                          "dismiss player"],
           "festhalten": ["keep fullscreen", "keep player on", "keep player open", "leave fullscreen on", "leave player on",
                          "leave player open", "keep fullscreen on", "keep fullscreen open", "show cover", "show album cover",
                          "show cover art", "show me cover", "stay fullscreen"]},
    "es": {"zeigen": ["muestra reproductor", "muestrame reproductor", "abre reproductor", "ver reproductor", "reproductor pantalla completa",
                      "muestra reproductor pantalla completa"],
           "schliessen": ["cierra reproductor", "cerrar reproductor", "oculta reproductor", "cierra pantalla completa"],
           "festhalten": ["deja pantalla completa", "deja reproductor abierto", "deja reproductor", "mantén reproductor abierto",
                          "manten reproductor abierto", "manten pantalla completa", "muestra portada", "muestra caratula",
                          "muestrame portada"]},
}
_PLAYER_FUELL = {"de": "bitte mal doch schnell einfach kurz mir", "en": "please just quickly now", "es": "por favor ya"}
_PLAYER_PHRASEN = {sp: {" ".join(_m_woerter(x)): a for a, xs in spec.items() for x in xs} for sp, spec in _PLAYER_SPEC.items()}


def _player_erkennen(s, sprache):
    """Satz -> {"art": "player", "aktion": "zeigen"|"schliessen"|"festhalten"} oder None."""
    ph = _PLAYER_PHRASEN.get(sprache)
    if not ph:
        return None
    w = _m_woerter(s)
    if not w or len(w) > 7:
        return None
    skip = set(_PLAYER_FUELL[sprache].split()) | set(_M_ART[sprache].split())
    a = ph.get(" ".join(x for x in w if x not in skip))
    if not a and sprache == "de":
        a = ph.get(" ".join(x for x in w if x not in skip - {"mir"}))
    return {"art": "player", "aktion": a} if a else None


# --- Spiel ... (3051 Schritt 2): Musik, Album, Playlist, Titel, Hoerspiel-Folge ueber Music Assistant ----------------------------
# Nur klare Formen. Absicht {"art": "spielen", "was": <Name wie gesagt>, "typ": ""|"kuenstler"|"album"|"playlist"|"titel",
# "kuenstler": <bei "X von Y">, "folge": bool, "ort": <genannter Player/Raum oder "">, "roh": <ganzer Rest nach "spiel">}.
# Ob es den Namen gibt, welcher Player gemeint ist und ob er freigegeben ist, entscheidet saga.raum_musik; hier steht nur Text.
# Vage Bitten ("Spiel etwas Ruhiges", "Spiel mir ein Lied", "Spiel Musik") gehen an die KI. "Spiel weiter", "Spiel das naechste
# Lied" erkennt vorher _medien_erkennen.
_SP_VERB = {
    "de": r"(?:bitte\s+)?(?:spiele?\s+(?:mir\s+|uns\s+)?)",
    "en": r"(?:please\s+)?(?:play|put\s+on|start)\s+(?:me\s+)?",
    "es": r"(?:por\s+favor\s+)?(?:pon|ponme|ponnos|reproduce|reproduceme|toca)\s+",
}
_SP_ENDE = {"de": r"(?:\s+(?:ab|vor))?", "en": "", "es": ""}      # "Spiel X ab", "Spiel mir X vor" (auf nur mit Ort, s. u.)
_SP_ORT = {
    "de": r"(?P<x>.+?)\s+(?P<p>im|in|auf|am|bei)\s+(?P<o>\S+(?:\s+\S+){0,3})",
    "en": r"(?P<x>.+?)\s+(?P<p>in|on|at)\s+(?P<o>\S+(?:\s+\S+){0,3})",
    "es": r"(?P<x>.+?)\s+(?P<p>en)\s+(?P<o>\S+(?:\s+\S+){0,3})",
}
# Ort vorn (3355): "spiel im Wohnzimmer die Testband", "spiel in der Kueche Mondlied"; nur Formen mit im/am bzw. in/auf/bei + Artikel,
# ein Wort als Ort - alles danach ist der Name. Wie eine lose Ortsangabe am Ende: trifft das Wort keinen Player/Raum dieses Geraets
# ("Spiel im Rausch der Zeit"), bleibt der ganze Rest der Name (raum_musik.planen: Suche mit "roh", sonst "nichts gefunden")
_SP_ORT_VORN = {"de": r"(?P<p>im|am|in|auf|bei)\s+(?:(?P<a>dem|der|den)\s+)?(?P<o>\S+)\s+(?P<x>\S.*)"}
_SP_ARTIKEL = {"de": re.compile(r"^(?:der|die|das|den|dem)\s+(?=\S)", re.I)}
_SP_VON = {"de": r"(?:von|vom|mit)", "en": r"(?:by|from)", "es": r"(?:de|del)"}
_SP_TYP = {
    "de": [("album", r"(?:das\s+|ein\s+)?album"), ("playlist", r"(?:die\s+|eine\s+)?(?:playlist|wiedergabeliste|abspielliste)"),
           ("titel", r"(?:das\s+|den\s+|ein\s+|einen\s+)?(?:lied|song|titel|stueck|stück)")],
    "en": [("album", r"(?:the\s+|an?\s+)?album"), ("playlist", r"(?:the\s+|a\s+)?playlist"),
           ("titel", r"(?:the\s+|a\s+)?(?:song|track|tune)")],
    "es": [("album", r"(?:el\s+|un\s+)?album"), ("playlist", r"(?:la\s+|una\s+)?(?:playlist|lista(?:\s+de\s+reproduccion)?)"),
           ("titel", r"(?:la\s+|una\s+|el\s+)?(?:cancion|tema)")],
}
# "(eine) Folge von X", "(ein) Hoerspiel von X", "Musik von X", "etwas von X": X ist ein Kuenstler
_SP_KUENSTLER = {
    "de": [(True, r"(?:(?:eine|ne|die\s+naechste|irgendeine|eine\s+zufaellige|eine\s+zufällige|die)\s+)?(?:folge|episode)\s+(?:von|aus|mit|vom)"),
           (True, r"(?:ein\s+|das\s+|irgendein\s+)?(?:hoerspiel|hörspiel)\s+(?:von|mit|vom)"),
           (False, r"(?:die\s+|ein\s+|ein\s+paar\s+)?(?:musik|lieder|songs|alben|lied|song|stuecke|stücke)\s+(?:von|vom|mit)"),
           (False, r"(?:etwas|was|irgendwas)\s+(?:von|vom|mit)")],
    "en": [(True, r"(?:an?\s+|a\s+random\s+|some\s+|the\s+next\s+)?(?:episode|audio\s*drama|radio\s*play)\s+(?:of|from|by|with)"),
           (False, r"(?:some\s+)?(?:music|songs|tracks|something)\s+(?:by|from|of)")],
    "es": [(True, r"(?:un\s+|una\s+|algun\s+)?(?:episodio|capitulo|radioteatro)\s+(?:de|del)"),
           (False, r"(?:algo|musica|canciones)\s+(?:de|del)")],
}
# Anfaenge, die eine vage Bitte zeigen ("Spiel etwas Ruhiges", "Spiel mir ein Lied"): an die KI
_SP_VAGE = frozenset("""etwas was irgendwas irgendwelche irgendein irgendeine mir uns ein eine einen mal doch noch nochmal wieder
musik lied lieder song songs hoerspiel hoerspiele something some anything any music a an me us again algo musica una un cancion
canciones otra""".split())
# Steuerwoerter: "Spiel das naechste Lied", "Spiel zurueck" sind Befehle an den laufenden Player, kein Name
_SP_STEUER = frozenset("""naechste naechstes naechsten vorherige vorheriges vorherigen letzte letztes weiter zurueck next previous last
back resume continue siguiente anterior continua sigue""".split())
_SP_STOPP = frozenset("""und oder dass weil wenn aber dann bitte danach and or then but because que porque luego pero""".split())


def _spielen_erkennen(s, sprache):
    """Satz -> Absicht (siehe oben) oder None. Nur ganze Saetze, keine Nebensaetze, nie bei vagen Bitten."""
    if sprache not in _SP_VERB:
        return None
    m = re.match(rf"^{_SP_VERB[sprache]}(?P<r>.+?){_SP_ENDE[sprache]}$", s, re.I)
    if not m:
        return None
    r = m.group("r").strip(" ,")
    if not r or len(r) > 120 or re.search(r"[,;:?!\"„“]", r):
        return None
    w = _m_woerter(r)
    if not w or len(w) > 12 or any(x in _SP_STOPP for x in w):
        return None
    ort, x, fest = "", r, False
    mv0 = re.match(rf"^{_SP_ORT_VORN[sprache]}$", r, re.I) if sprache in _SP_ORT_VORN else None
    if mv0:
        pw = mv0.group("p").casefold()
        o = mv0.group("o")
        if (pw in ("im", "am") and not mv0.group("a") or pw in ("in", "auf", "bei") and mv0.group("a")) \
                and not (o.isdigit() or o.casefold() in _M_ZEIT or o.casefold() in _M_ART[sprache].split()):
            ort, x, fest = o, mv0.group("x").strip(), False       # lose: zaehlt nur, wenn es einen Player/Raum dieses Geraets trifft (planen)
    mo = None if ort else re.match(rf"^{_SP_ORT[sprache]}$", r, re.I)
    if mo:
        # gleiche Regel wie bei Pause/weiter (_medien_erkennen): "im/am" bzw. "in/auf/bei + Artikel" ist fest, sonst lose; Zahl- und
        # Zeitwoerter ("in 5 Minuten") sind nie ein Ort
        rest = _m_woerter(mo.group("o"))
        art = set(_M_ART[sprache].split())
        owl = [y for y in rest if y not in art]
        if 0 < len(owl) <= 4 and not any(y.isdigit() or y in _M_ZEIT for y in owl):
            allein, mit_artikel = _M_ORT_FEST[sprache]
            pw = _m_woerter(mo.group("p"))[0]
            fest = pw in allein or (pw in mit_artikel and rest[0] in art)
            x, ort = mo.group("x").strip(), mo.group("o").strip()
            ort = re.sub(r"^(?:dem|der|den|the|el|la)\s+", "", ort, flags=re.I)
    folge, typ, kuenstler = False, "", ""
    for ist_folge, rx in _SP_KUENSTLER[sprache]:
        mk = re.match(rf"^{rx}\s+(?P<n>.+)$", x, re.I)
        if mk:
            was, folge, typ = mk.group("n").strip(), ist_folge, "kuenstler"
            break
    else:
        was = x
        for t_, rx in _SP_TYP[sprache]:
            mt = re.match(rf"^{rx}\s+(?P<n>.+)$", x, re.I)
            if mt:
                was, typ = mt.group("n").strip(), t_
                break
        if typ != "kuenstler":
            mv = re.match(rf"^(?P<t>.+?)\s+{_SP_VON[sprache]}\s+(?P<k>.+)$", was, re.I)
            if mv and typ in ("", "album", "titel"):
                was, kuenstler = mv.group("t").strip(), mv.group("k").strip()
    # 3355: fuehrender Artikel vor dem Namen ("was von der Testband") fuer die Suche weg; der volle Text bleibt als Rueckfall
    # (Name selbst mit Artikel: "Die Aerzte", "Die Toten Hosen") in was_voll / kuenstler_voll
    was_voll = kuenstler_voll = ""
    if sprache in _SP_ARTIKEL and typ == "kuenstler":
        kurz = _SP_ARTIKEL[sprache].sub("", was)
        if kurz != was:
            was, was_voll = kurz, was
    if sprache in _SP_ARTIKEL and kuenstler:
        kurz = _SP_ARTIKEL[sprache].sub("", kuenstler)
        if kurz != kuenstler:
            kuenstler, kuenstler_voll = kurz, kuenstler
    ww = _m_woerter(was)
    if not ww or ww[0] in _SP_VAGE or any(x in _SP_STEUER for x in ww) or len(ww) > 8 or (kuenstler and (not _m_woerter(kuenstler) or len(_m_woerter(kuenstler)) > 6)):
        return None
    if all(x in _SP_VAGE or x in _M_ART[sprache].split() for x in ww):
        return None
    return {"art": "spielen", "was": was, "typ": typ, "kuenstler": kuenstler, "folge": folge, "ort": ort, "ort_fest": fest, "roh": r,
            **({"was_voll": was_voll} if was_voll else {}), **({"kuenstler_voll": kuenstler_voll} if kuenstler_voll else {})}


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


def erkennen(text, sprache="de"):
    """-> Absicht (dict) oder None (an die KI). Reine Textpruefung, keine Datenbank. sprache: Sprache der Aeusserung - nur
    "de" kennt alle Muster, "en" und "es" nur die Medien-Saetze (3051)."""
    if sprache != "de" and sprache not in _M_SPEC:
        return None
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
    if sprache != "de":
        if frage:
            return None
        th = _theme_en(s) if sprache == "en" else None          # 3236: Design/Theme auch auf Englisch
        if th == _AN_DIE_KI:
            return None
        return th or _player_erkennen(s, sprache) or _medien_erkennen(s, sprache) or _spielen_erkennen(s, sprache)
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
    m = _player_erkennen(s, "de") or _medien_erkennen(s, "de") or _spielen_erkennen(s, "de")   # 3128: Player; 3051: Pause, weiter, lauter ...; Spiel X (ganze Woerter/Muster)
    if m:
        return m
    # Theme (3049) vor Timer und Listen: "Setz das Theme auf Sayuri" passt sonst auf das Listenmuster (Liste "Sayuri")
    th = _theme_erkennen(s)
    if th == _AN_DIE_KI:
        return None                             # 3064: beschreibendes Wort mit Stichwort ("Mach das neue Design an")
    if th:
        return th
    for rx in _TIMER_STOPP:                     # vor dem Stellen: "Timer aus" ist keine Dauer
        m = rx.match(s)
        if m:
            name = (m.group("n") or "").strip()
            if name:
                w = _woerter(name)
                if m.group("alle") or not w or len(w) > NAME_WOERTER or any(x in _STOPP for x in w):
                    return None
                name = name[:1].upper() + name[1:]
            return {"art": "timer_stopp", "name": name, "alle": bool(m.group("alle"))}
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
