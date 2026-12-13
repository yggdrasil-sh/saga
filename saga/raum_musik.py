"""Raumdisplay: "Spiel ..." per Sprache ueber Home Assistant und Music Assistant (Bugs-DB 3051, Schritt 2).

Navidrome steckt in Music Assistant (MA) als Anbieter opensubsonic. Saga ruft nur drei MA-/HA-Dienste, alle ueber SagaHa
(raum_ha): music_assistant.search und .get_library (nur lesen), music_assistant.play_media (mit einer URI aus der Suche, nie mit
frei gesagtem Text) und media_player.shuffle_set (nur "aus", vor einer Hoerspiel-Folge). Nie ein Dienst an einen Player, der nicht
fuer DIESES Display freigegeben ist.

Freigabe (Entscheidung): wie bei der Steuerung aus Schritt 1 (raum_medien) zaehlt jeder media_player, der bei diesem Display als
Anzeige ODER als Aktion freigegeben ist (raum_ki.medien_spieler) - dieselbe Funktion, keine zweite Liste. Das Ticket: "Ein
Mediaplayer muss fuer das Display freigegeben sein." Wer einen Player fuer ein Display freigibt, erlaubt damit auch, dort Musik zu
starten. Zusaetzlich muss der Player zu Music Assistant gehoeren (integration_entities per Template), verfuegbar sein und
PLAY_MEDIA melden.

Ziel-Player: ausdruecklich genannt (Name oder Raum, raum_medien._passende): erlaubt, wenn freigegeben - auch ohne HA-Bereich;
nicht freigegeben -> "unbekannt" (ehrliche Antwort), nie ersatzweise ein anderer. Ohne Ortsangabe: der MA-Player im HA-Bereich des
Displays (raum_medien.im_raum, exakt); keiner/unbekannt/mehrere -> kurze Rueckfrage, kein Raten.

Suche: music_assistant.search (Kuenstler, Album, Playlist, Titel); gleiche Eintraege (Art, Name, erster Kuenstler) werden
zusammengefuehrt, library:// hat Vorrang vor opensubsonic--...://. Rangfolge: Qualitaet des Namens (3 genau, 2 Wortanfang,
1 alle Woerter), dann die Art (Kuenstler, Album, Playlist, Titel), dann library://. Eine genannte Art ("das Album", "die
Playlist", "das Lied") schraenkt die Suche auf diese Art ein. Kein Treffer -> ehrlich sagen, nichts abspielen.

Hoerspiel-Folgen: Ein Kuenstler gilt als Folgen-Kuenstler, wenn seine Alben ueberwiegend eine erkennbare Nummer hinter einem
gemeinsamen Namensanfang tragen (FOLGEN_MIN Alben mit verschiedenen Nummern und mindestens FOLGEN_ANTEIL aller Alben; der Anfang
muss Buchstaben haben, "1989"/"21" allein zaehlt nicht). Kein festes Wort: der Anfang kommt aus den echten Namen. "Spiel (eine
Folge von) X": zufaellige Folge N, ihre Titel in Albumreihenfolge (shuffle_set aus, falls gemeldet; play_media replace), danach
die naechsten bis zu FOLGEN_ANHANG Folgen in natuerlicher Zahlenfolge (nach 9 kommt 10; enqueue add, falls MEDIA_ENQUEUE gemeldet).
Nach der letzten Folge geht es bei der ersten weiter (Umlauf), jede Folge hoechstens einmal. Musik-Kuenstler werden ganz normal abgespielt.

planen() liest nur (Ziel, Suche, Folgen) und gibt den Ablauf zurueck; erst spielen() fuehrt ihn aus. Der Trockenlauf
(tools/musik_trockenlauf.py) ruft nur planen() und kennt SagaHa.musik_spielen nicht."""
import json
import random
import re
import time
import unicodedata

from saga import i18n, raum, raum_bruecke, raum_ha, raum_ki, raum_medien, raum_schnell
from saga.core import account_lang, t

TREFFER_N = 8                               # Treffer je Art bei der Suche
ALBEN_MAX = 200                             # Alben eines Kuenstlers, die gelesen werden
FOLGEN_MIN = 3                              # mindestens so viele nummerierte Alben mit verschiedenen Nummern ...
FOLGEN_ANTEIL = 0.6                         # ... und mindestens dieser Anteil aller Alben des Kuenstlers
FOLGEN_ANHANG = 10                          # so viele weitere Folgen werden angehaengt (mit Umlauf, jede hoechstens einmal)
KUENSTLER_PRUEFEN = 3                       # so viele Kuenstler-Treffer werden auf Folgen geprueft
FRIST_S = 20.0                              # Gesamtzeit fuer HA bei einem "Spiel ..."
VERSUCHE = 3                                # 3417: so viele Treffer hoechstens probieren, wenn einer nicht abspielbar ist (leerer Container)
VERSUCH_MIN_S = 4.0                         # ... und nur, wenn von der Frist noch so viel uebrig ist
_ARTEN = {"": ["artist", "album", "playlist", "radio", "track"], "kuenstler": ["artist"], "album": ["album"], "playlist": ["playlist"],
          "titel": ["track"]}
_RANG = {"artist": 0, "album": 1, "playlist": 2, "radio": 3, "track": 4}
_NR = re.compile(r"(?<!\w)(\d{1,4})(?!\w)")
_flach = raum_medien._flach


# --- Namen vergleichen ---------------------------------------------------------------------------------------------------
def _woerter(s):
    s = str(s or "").casefold()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return re.findall(r"[a-z0-9]+", s)


def qualitaet(name, frage):
    """3 = gleicher Name, 2 = Name beginnt mit dem Gesagten (ganze Woerter), 1 = alle gesagten Woerter kommen vor, sonst 0."""
    nw, qw = _woerter(name), _woerter(frage)
    if not nw or not qw:
        return 0
    fq = "".join(qw)
    if "".join(nw) == fq:
        return 3
    acc = ""
    for w in nw:
        acc += w
        if acc == fq:
            return 2
        if len(acc) >= len(fq):
            break
    return 1 if set(qw) <= set(nw) else 0


def _txt(v, n=120):
    return raum_ha._medien_text(v, n)


def kandidaten(antwort):
    """Antwort von search (artists/albums/playlists/tracks) bzw. get_library ({"items": [...]}, siehe alben_von) -> Liste von
    {art, name, uri, kuenstler[], lib}. Nur Eintraege mit Namen und einer URI mit "://" (nie Rohdaten aus HA weiterreichen)."""
    out = []
    if not isinstance(antwort, dict):
        return out
    for key, art in (("artists", "artist"), ("albums", "album"), ("playlists", "playlist"), ("radio", "radio"), ("tracks", "track")):
        liste = antwort.get(key)
        for x in (liste if isinstance(liste, list) else [])[:60]:
            if not isinstance(x, dict):
                continue
            name, uri = _txt(x.get("name")), x.get("uri")
            if not name or not isinstance(uri, str) or "://" not in uri or len(uri) > 400 or not re.fullmatch(r"[!-~]+", uri):
                continue
            ks = [_txt(a.get("name")) for a in (x.get("artists") if isinstance(x.get("artists"), list) else []) if isinstance(a, dict)]
            out.append({"art": art, "name": name, "uri": uri, "kuenstler": [k for k in ks if k], "lib": uri.startswith("library://")})
    return out


def entdoppeln(liste):
    """Gleiche Eintraege (Art, Name, erster Kuenstler; Gross/Klein und Satzzeichen egal) zusammenfuehren, library:// bleibt."""
    out, idx = [], {}
    for c in liste:
        k = (c["art"], _flach(c["name"]), _flach(c["kuenstler"][0]) if c["kuenstler"] else "")
        i = idx.get(k)
        if i is None:
            idx[k] = len(out)
            out.append(c)
        elif c["lib"] and not out[i]["lib"]:
            out[i] = c
    return out


def rangfolge(liste, frage, auch=""):
    """-> [(qualitaet, eintrag)] ohne Nulltreffer, beste zuerst (Qualitaet, Art, library:// vor Anbieter, Reihenfolge der Suche)."""
    mit = [(max(qualitaet(c["name"], frage), qualitaet(c["name"], auch) if auch else 0), c) for c in liste]     # auch: Name mit Artikel
    mit = [(i, q, c) for i, (q, c) in enumerate(mit) if q > 0]
    mit.sort(key=lambda x: (-x[1], _RANG[x[2]["art"]], not x[2]["lib"], x[0]))
    return [(q, c) for _, q, c in mit]


# --- Hoerspiel-Folgen ----------------------------------------------------------------------------------------------------
def nummer(name):
    """Albumname -> (Namensanfang, Nummer) oder None. Die Nummer ist die erste frei stehende Zahl (1-4 Stellen), der Anfang der
    Text davor (muss mindestens zwei Buchstaben haben: "Folge 7", "Band 3"; "1989" oder "21" allein ist keine Folge)."""
    m = _NR.search(name or "")
    if not m:
        return None
    anfang = _flach(name[:m.start()])
    if sum(c.isalpha() for c in anfang) < 2:
        return None
    return anfang, int(m.group(1))


def serie(alben):
    """Alben eines Kuenstlers -> [(Nummer, Album)] aufsteigend (natuerliche Zahlenfolge) oder None, wenn er kein Folgen-Kuenstler
    ist: der haeufigste Namensanfang hat mindestens FOLGEN_MIN verschiedene Nummern und FOLGEN_ANTEIL aller Alben."""
    if len(alben) < FOLGEN_MIN:
        return None
    gruppen = {}
    for a in alben:
        r = nummer(a["name"])
        if r:
            gruppen.setdefault(r[0], {}).setdefault(r[1], a)
    if not gruppen:
        return None
    d = max(gruppen.values(), key=len)
    if len(d) < FOLGEN_MIN or len(d) / len(alben) < FOLGEN_ANTEIL:
        return None
    return sorted(d.items())


def _von(c, k):
    return any(_flach(a) == _flach(k) for a in c["kuenstler"])


def alben_von(lese, k):
    """Alben des Kuenstlers k (nur lesend): zuerst die Suche in der Bibliothek, bei zu wenigen get_library; nur Alben, deren
    Kuenstler genau k ist; library:// vor Anbieter."""
    out = []
    a = lese("search", {"name": k, "media_type": ["album"], "artist": k, "limit": ALBEN_MAX, "library_only": True})
    if a is not None:
        out = entdoppeln([c for c in kandidaten(a) if c["art"] == "album" and _von(c, k)])
    if len(out) < FOLGEN_MIN:
        b = lese("get_library", {"media_type": "album", "search": k, "limit": ALBEN_MAX})
        if b is not None:
            out = entdoppeln(out + [c for c in kandidaten({"albums": b.get("items")}) if _von(c, k)])
    return out


# --- Auswahl --------------------------------------------------------------------------------------------------------------
def waehlen(lese, anf, rng=random):
    """Was spielen? lese(dienst, daten) -> Antwort von HA (dict) oder None. anf: {was, typ, kuenstler, folge, roh}.
    -> {"status": "kein_treffer"|"fehler"}
       {"status": "ok", "modus": "einzel", "c": eintrag, "q": qualitaet}
       {"status": "ok", "modus": "folge", "kuenstler": name, "nr": N, "folgen": [(n, album)...] ab N, "q": qualitaet}"""
    typ = anf.get("typ") or ""
    folge = bool(anf.get("folge"))
    if folge:
        typ = "kuenstler"
    if typ not in _ARTEN:
        typ = ""
    was = _txt(anf.get("was"), 120)
    k = _txt(anf.get("kuenstler"), 120)
    if not was:
        return {"status": "kein_treffer"}

    def suchen(frage, art, kuenstler=""):
        d = {"name": frage, "media_type": _ARTEN[art], "limit": TREFFER_N}
        if kuenstler:
            d["artist"] = kuenstler
        a = lese("search", d)
        return None if a is None else entdoppeln(kandidaten(a))

    # 3355: raum_schnell streift fuehrende Artikel vor Kuenstlernamen ab ("was von der Testband" -> "Testband"); der volle Text
    # (was_voll/kuenstler_voll) ist der Rueckfall, falls der Name selbst mit Artikel beginnt ("Die Aerzte")
    was_voll = _txt(anf.get("was_voll"), 120)
    k_voll = _txt(anf.get("kuenstler_voll"), 120)
    cands = suchen(was, typ, k)
    if cands is None:
        return {"status": "fehler"}
    if was_voll and ((rangfolge(cands, was, was_voll) or [(0, None)])[0][0] < 3):
        # kein genauer Treffer: auch mit dem vollen Text suchen und zusammenfuehren (bei haeufigem Restwort -
        # "Das Ich", "Die Happy" - faellt die echte Band sonst aus den ersten TREFFER_N)
        c2 = suchen(was_voll, typ, k)
        if c2 is None:
            return {"status": "fehler"}
        cands = entdoppeln(c2 + cands)
    elif k_voll and not rangfolge(cands, was):
        # der Kuenstler-Filter der Suche greift auf den genauen Namen ("Die Testband"): ohne Filter suchen, unten passt der Filter
        # auf Teilnamen ("Testband" steckt in "Die Testband")
        c2 = suchen(was, typ)
        if c2 is None:
            return {"status": "fehler"}
        cands = c2
    frage = was
    if k:                                       # "X von Y": Treffer, die zu Y passen; sonst der ganze Satz als Name
        cands = [c for c in cands if c["art"] == "artist" or any((_flach(k) and _flach(k) in _flach(x)) or (len(_flach(x)) >= 3 and _flach(x) in _flach(k)) for x in c["kuenstler"])]
        if not rangfolge(cands, was):
            frage = _txt(anf.get("roh") or was + " " + k, 200)
            cands = suchen(frage, "" if typ in ("", "album", "titel") else typ)
            if cands is None:
                return {"status": "fehler"}
    rang = rangfolge(cands, frage, was_voll)
    if not rang:
        return {"status": "kein_treffer"}
    if typ in ("", "kuenstler"):
        pruefen = [(q, c) for q, c in rang if c["art"] == "artist" and (folge or q >= 2)][:KUENSTLER_PRUEFEN]
        for q, c in pruefen:
            s = serie(alben_von(lese, c["name"]))
            if s:
                n, _ = rng.choice(s)
                i = next(k for k, x in enumerate(s) if x[0] == n)
                return {"status": "ok", "modus": "folge", "kuenstler": c["name"], "nr": n, "q": q, "nummern": [x[0] for x in s],
                        "folgen": (s[i:] + s[:i])[:FOLGEN_ANHANG + 1]}
        if folge:
            if not pruefen:
                return {"status": "kein_treffer"}
            rang = [(q, c) for q, c in rang if c["art"] == "artist"]
    # 3417: weitere Treffer als Ersatz, falls der erste in MA nichts Abspielbares hat (leerer Kuenstler/Container, z. B. "Metal"):
    # Playlist/Radio/Titel vor Kuenstler/Album, sonst die Reihenfolge der Rangfolge; nie dieselbe URI zweimal
    erster = rang[0][1]
    rest = [c for _, c in rang[1:] if c["uri"] != erster["uri"]]
    rest.sort(key=lambda c: c["art"] in ("artist", "album"))
    return {"status": "ok", "modus": "einzel", "c": erster, "q": rang[0][0], "weitere": rest[:VERSUCHE - 1]}


# --- Ziel-Player ----------------------------------------------------------------------------------------------------------
def _spielfaehig(x):
    return bool(x and x["ma"] and x["ce"] and x["bits"] & raum_ha.MF_PLAY_MEDIA and x["zustand"] not in ("unavailable", "unknown"))


def _info(dev, ps, ende):
    r = raum_ki.HA.musik_info(dev["uid"], [{"entity_id": p["entity_id"], "name": p["name"]} for p in ps], ende=ende)
    return r if isinstance(r, dict) else {"ok": False}


def ziel_waehlen(dev, ort, ende):
    """-> (status, daten). status: ok {p, info} | unbekannt | kein_player | kein_ma {namen} | nicht_erreichbar {namen} |
    mehrere {namen} | fehler {grund, text}. Gleiche Freigaben und Auswahlfunktionen wie raum_medien.steuern."""
    ps = raum_ki.medien_spieler(dev)
    if not ps:
        return "kein_player", {}
    if ort:
        ziele = raum_medien._passende(dev, ps, ort, ende)
        if not ziele:
            return "unbekannt", {}
    else:
        ziele = ps
    r = _info(dev, ziele, ende)
    if r.get("ok") is not True:
        return "fehler", {"grund": r.get("grund") or "antwort"}
    if not r["ma_bekannt"]:
        return "fehler", {"grund": "kein_admin"}
    sp = r["spieler"]
    ok = [p for p in ziele if _spielfaehig(sp.get(p["entity_id"]))]
    if not ok:
        weg = [p["name"] for p in ziele if sp.get(p["entity_id"]) and sp[p["entity_id"]]["ma"]
               and sp[p["entity_id"]]["zustand"] in ("unavailable", "unknown")]
        if weg:
            return "nicht_erreichbar", {"namen": weg[:4]}
        return "kein_ma", {"namen": [p["name"] for p in ziele][:4]}
    if ort:
        if len(ok) == 1:
            return "ok", {"p": ok[0], "info": sp[ok[0]["entity_id"]]}
        return "mehrere", {"namen": [p["name"] for p in ok][:4], "ziele": ok[:4]}
    eigen = raum_medien.eigener_player(dev, ok)         # 3342: ohne Ortsangabe zuerst der Player DIESES Geraets, ohne Rueckfrage
    if eigen is not None:
        return "ok", {"p": eigen, "info": sp[eigen["entity_id"]]}
    im_raum, sicher = raum_medien.im_raum(dev, ok, ende)
    if sicher and len(im_raum) == 1:
        return "ok", {"p": im_raum[0], "info": sp[im_raum[0]["entity_id"]]}
    wahl = (im_raum if sicher and im_raum else ok)[:4]
    return "mehrere", {"namen": [p["name"] for p in wahl], "ziele": wahl}


# --- Ablauf planen und ausfuehren ----------------------------------------------------------------------------------------
def _schritte(w, bits):
    if w["modus"] == "einzel":
        c = w["c"]
        return [{"was": "play", "uri": c["uri"], "art": c["art"], "enqueue": "replace"}]
    sch = []
    if bits & raum_ha.MF_SHUFFLE_SET:
        sch.append({"was": "shuffle", "an": False})
    erste, *rest = w["folgen"]
    sch.append({"was": "play", "uri": erste[1]["uri"], "art": "album", "enqueue": "replace"})
    if bits & raum_ha.MF_ENQUEUE:
        sch += [{"was": "play", "uri": a["uri"], "art": "album", "enqueue": "add"} for _, a in rest]
    return sch


def _satz(w, player):
    if w["modus"] == "folge":
        return t("Ich spiele Folge {n} von {kuenstler} auf {player}.", n=w["nr"], kuenstler=w["kuenstler"], player=player)
    c = w["c"]
    if c["art"] == "album":
        return t("Ich spiele das Album {name} auf {player}.", name=c["name"], player=player)
    if c["art"] == "playlist":
        return t("Ich spiele die Playlist {name} auf {player}.", name=c["name"], player=player)
    if c["art"] == "radio":
        return t("Ich spiele den Sender {name} auf {player}.", name=c["name"], player=player)
    return t("Ich spiele {name} auf {player}.", name=c["name"], player=player)


class _Leser:
    """lese(dienst, daten) fuer waehlen(): nur search/get_library ueber SagaHa.musik_lesen; Fehler merkt er sich."""

    def __init__(self, dev, p, ce, ende):
        self.dev, self.p, self.ce, self.ende, self.grund = dev, p, ce, ende, ""

    def __call__(self, dienst, daten):
        r = raum_ki.HA.musik_lesen(self.dev["uid"], {"entity_id": self.p["entity_id"], "name": self.p["name"]}, self.ce, dienst,
                                   daten, ende=self.ende)
        if not isinstance(r, dict) or r.get("ok") is not True:
            self.grund = (r or {}).get("grund") if isinstance(r, dict) else "antwort"
            return None
        return r["antwort"]


def planen(dev, anf, ende=None, rng=random, strikt=False):
    """Nur lesend: wohin, was, in welcher Reihenfolge. anf: {was, typ, kuenstler, folge, ort, roh} (raum_schnell bzw. Werkzeug).
    -> {"status": ..., "satz"/"namen"/"grund"} mit status
       ok         {player, p, info, modus, schritte, satz, nr?, kuenstler?, titel, folgen?}
       unbekannt  ausdruecklich genannter Ort/Player steht nicht in den Freigaben dieses Displays
       kein_player | kein_ma {namen} | nicht_erreichbar {namen} | mehrere {namen} | kein_treffer | fehler {grund}
    strikt: nur bei gutem Namens-Treffer (fuer "Spiel Alone in the Dark", wo "in the Dark" kein Ort ist)."""
    ende = ende if ende is not None else time.monotonic() + FRIST_S
    ort = anf.get("ort") or ""
    st, d = ziel_waehlen(dev, ort, ende)
    if st == "unbekannt" and ort and anf.get("roh") and not strikt:
        # vielleicht gehoert das "in/auf ..." zum Titel: mit dem ganzen Satz suchen, nur bei einem guten Treffer
        r = planen(dev, {"was": anf["roh"], "roh": anf["roh"], "ort": ""}, ende, rng, strikt=True)
        if r["status"] == "ok":
            return r
        # feste Ortsangabe ("im Keller"): nicht freigegeben; lose ("auf Bad Radio" ohne Treffer): einfach nichts gefunden
        return {"status": "unbekannt", "name": ort} if anf.get("ort_fest", True) else {"status": "kein_treffer"}
    if st == "unbekannt":
        return {"status": "unbekannt", "name": ort}
    if st != "ok":
        return dict(d, status=st)
    p, info = d["p"], d["info"]
    lese = _Leser(dev, p, info["ce"], ende)
    w = waehlen(lese, anf, rng)
    if w["status"] == "fehler":
        return {"status": "fehler", "grund": lese.grund or "antwort"}
    if w["status"] != "ok" or (strikt and w["q"] < 2):
        return {"status": "kein_treffer"} if not strikt else {"status": "unbekannt"}
    sch = _schritte(w, info["bits"])
    r = {"status": "ok", "player": p["name"], "p": p, "info": info, "modus": w["modus"], "schritte": sch, "satz": _satz(w, p["name"]),
         "weitere": w.get("weitere") or []}
    if w["modus"] == "folge":
        r.update(nr=w["nr"], kuenstler=w["kuenstler"], titel=w["folgen"][0][1]["name"], nummern=w["nummern"],
                 folgen=[(n, a["name"], a["uri"]) for n, a in w["folgen"]],
                 angehaengt=sum(1 for x in sch if x.get("enqueue") == "add"))
    else:
        r.update(titel=w["c"]["name"], art=w["c"]["art"], uri=w["c"]["uri"])
    return r


def spielen(dev, anf, ende=None, rng=random):
    """Planen und ausfuehren -> {"status": ..., "satz": Antwort an die Person, ...} (siehe planen; dazu status "fehler" mit "satz"
    bei einem Fehler in HA). Der Satz ist immer fertig in der Sprache des Aufrufs."""
    ende = ende if ende is not None else time.monotonic() + FRIST_S
    r = planen(dev, anf, ende, rng)
    if r["status"] != "ok":
        return dict(r, satz=_fehlersatz(r, anf))
    ziel = {"entity_id": r["p"]["entity_id"], "name": r["p"]["name"]}
    weitere = list(r.get("weitere") or [])
    while True:
        x = raum_ki.HA.musik_spielen(dev["uid"], ziel, r["schritte"], ende=ende)
        raum_medien.verwerfen(dev["uid"], r["p"]["entity_id"])
        erste = next(i for i, sc in enumerate(r["schritte"]) if sc.get("enqueue") == "replace")     # davor evtl. shuffle_set
        if isinstance(x, dict) and x.get("erledigt", 0) > erste:        # Anhaengen darf scheitern, der erste Start nicht
            return r
        grund = (x or {}).get("grund") if isinstance(x, dict) else "antwort"
        http = isinstance(x, dict) and bool(x.get("http"))
        # HA hat den Treffer abgelehnt (HTTP-Fehler): bei einem Einzeltreffer den naechsten probieren, solange Frist und Versuche reichen.
        # Zeitablauf/Netzfehler/unbestaetigt nie wiederholen (HA koennte schon gestartet haben)
        if http and r["modus"] == "einzel" and weitere and ende - time.monotonic() >= VERSUCH_MIN_S:
            c = weitere.pop(0)
            r = dict(r, schritte=_schritte({"modus": "einzel", "c": c}, r["info"]["bits"]), satz=_satz({"modus": "einzel", "c": c}, r["player"]),
                     titel=c["name"], art=c["art"], uri=c["uri"])
            continue
        if grund == "nichts_abspielbar":
            # der letzte probierte Treffer war leer (HA: "nothing to play"): ehrlich sagen, was los ist - ohne Text aus HA
            was = (anf.get("was_voll") or anf.get("was") or "").strip()[:60]
            return {"status": "kein_treffer", "leer": True, "grund": grund, "satz": t(
                "Zu „{was}“ habe ich nichts Abspielbares gefunden. Sag mir gern einen Künstler, ein Album oder eine Playlist.", was=was)}
        txt = t("Das kann {name} nicht.", name=r["player"]) if grund == "nicht_unterstuetzt" else raum_ki.ha_fehlertext(grund, r["player"])
        return {"status": "fehler", "grund": grund, "satz": txt}


def _fehlersatz(r, anf):
    s = r["status"]
    if s == "unbekannt":
        n = r.get("name") or anf.get("ort") or ""
        return t("{name} ist hier nicht freigegeben.", name=n[:1].upper() + n[1:])
    if s == "kein_player":
        return t("Hier ist kein Player für Musik freigegeben.")
    if s == "kein_ma":
        return t("Auf {name} kann ich keine Musik abspielen.", name=raum_ki._oder(r["namen"]))
    if s == "nicht_erreichbar":
        return t("{name} ist gerade nicht erreichbar.", name=raum_ki._oder(r["namen"]))
    if s == "mehrere":
        if len(r["namen"]) == 1:
            return t("Soll ich auf {name} spielen?", name=r["namen"][0])
        return t("Wo soll ich spielen: {namen}?", namen=raum_ki._oder(r["namen"]))
    if s == "kein_treffer":
        return t("Dazu habe ich nichts in der Musikbibliothek gefunden.")
    if r.get("grund") == "kein_admin":
        return t("Home Assistant sagt mir nicht, welche Player Musik abspielen können.")
    return raum_ki.ha_fehlertext(r.get("grund"), r.get("player"))


# --- Trockenlauf (der Betreiber fuehrt ihn im Produktiv-Container selbst aus: tools/musik_trockenlauf.py) -----------------------------
class _NurLesen:
    """Ersatz fuer raum_ki.HA im Trockenlauf: nur die lesenden Aufrufe, alles andere (musik_spielen, medien_befehl, aktion ...)
    ist ein Fehler. Doppelt gesichert, damit ein Trockenlauf nie etwas abspielt, pausiert oder schaltet."""
    ERLAUBT = frozenset({"eingerichtet", "musik_info", "musik_lesen", "bereiche"})

    def __init__(self, ha):
        self._ha = ha

    def __getattr__(self, name):
        if name not in self.ERLAUBT:
            raise RuntimeError(f"Trockenlauf: {name} ist nicht erlaubt")
        return getattr(self._ha, name)


class _Aufzeichnen(_NurLesen):
    """Trockenlauf fuer Medienbefehle ("naechstes Lied", "Pause", "lauter"): zusaetzlich Zustand lesen; medien_befehl wird nur
    NOTIERT (kein HA-Aufruf) und als gelungen gemeldet, damit die Auswahl bis zur Antwort durchlaeuft."""
    ERLAUBT = _NurLesen.ERLAUBT | {"medien"}

    def __init__(self, ha):
        super().__init__(ha)
        self.befehle = []

    def medien_befehl(self, uid, eintrag, befehl, ende=None, pegel=None, wiederher=False, wert=None):
        self.befehle.append((str(eintrag.get("entity_id") or ""), befehl, pegel if befehl == "pegel" else wert))
        return {"ok": True}


def _trocken_medien(dev, a, sprache, ausgabe):
    """Nur lesend: welcher Player wuerde fuer "naechstes Lied", "Pause", "lauter" ... gewaehlt (mit Spiegel-Erkennung), welcher HA-Dienst
    mit welchen Daten ginge und greift der Nachtdeckel? Ausgefuehrt wird nichts (medien_befehl wird nur notiert)."""
    ps = raum_ki.medien_spieler(dev)
    ausgabe(f"Display {dev['id']} \"{dev['name']}\", Raum \"{raum.wirksamer_raum(dev)}\", Sprache {sprache}")
    ausgabe(f"Erkannt: Medienbefehl \"{a['befehl']}\", Ort \"{a['ort']}\"")
    for p in ps:
        if p.get("eigen"):
            ausgabe(f"  Player \"{p['name']}\" = eigener Lautsprecher des Displays; Music-Assistant-Spiegel: "
                    + (f"ja ({p['entity_id']}), Display-Player {p.get('eigen_eid')}" if p.get("spiegel")
                       else f"nein - Befehle gehen an die eigene Entitaet {p['entity_id']}, Weiter/Zurueck gibt es nicht"))
        else:
            ausgabe(f"  Player \"{p['name']}\" ({p['entity_id']})")
    if not ps:
        ausgabe("  keine Player freigegeben")
    cap = raum_bruecke.deckel()
    ausgabe("Ruhezeit: " + (f"JA, Lautstaerke-Deckel {round(cap * 100)} % am eigenen Lautsprecher" if cap is not None else "nein (Tag)"))
    echt = raum_ki.HA
    probe = _Aufzeichnen(echt)
    raum_ki.HA = probe
    try:
        for p in ps:                                   # Zustand und Lautstaerke, wie sie die Auswahl sieht
            r = raum_medien.lesen(dev, p, frisch=True, pause=False)
            ausgabe(f"  Zustand {p['name']}: " + (f"{r['zustand']}, Lautstaerke {r['lautstaerke']}, Funktionen {', '.join(r['funktionen'])}"
                                                   if r else "nicht lesbar"))
        res = raum_medien.steuern(dev, a["befehl"], a["ort"] or None, wert=a.get("wert"))
    finally:
        raum_ki.HA = echt
    ausgabe(f"Ergebnis: {res['status']}" + (f" ({', '.join(res['namen'])})" if res.get("namen") else ""))
    if res["status"] == "ok" and not probe.befehle:
        ausgabe("  KEIN HA-Dienst: " + ("die Nachtgrenze greift, das Display sagt es statt zu stellen" if cap is not None and a["befehl"] == "lauter"
                                        else "nichts zu tun"))
    for eid, befehl, pegel in probe.befehle:
        if befehl == "lautstaerke":
            ausgabe(f"  HA-Dienst media_player.volume_set {{\"entity_id\": \"{eid}\", \"volume_level\": {pegel}}} (NICHT ausgefuehrt)")
        elif befehl == "pegel":
            ausgabe(f"  HA-Dienst media_player.volume_set {{\"entity_id\": \"{eid}\", \"volume_level\": {pegel}}} (NICHT ausgefuehrt)")
        else:
            ausgabe(f"  HA-Dienst media_player.{raum_ha.MEDIEN_BEFEHLE[befehl][0]} {{\"entity_id\": \"{eid}\"}} (NICHT ausgefuehrt)")
    ausgabe("Antwort an die Person: " + (res.get("satz") or res.get("fehler") or f"(Rueckfrage bzw. Hinweis zum Status {res['status']}, Text im echten Weg)"))
    ausgabe("Trockenlauf: es wurde nichts ausgefuehrt, nichts veraendert.")
    return res


def _zeilen(r):
    """Ergebnis von planen() -> Zeilen fuer den Trockenlauf (nie Token, Adresse oder entity_id)."""
    if r["status"] != "ok":
        z = [f"Ergebnis: {r['status']}" + (f" ({', '.join(r['namen'])})" if r.get("namen") else "") + (f" ({r['grund']})" if r.get("grund") else "")]
        z.append("Antwort an die Person: " + _fehlersatz(r, {}))
        return z
    z = [f"Ziel-Player: {r['player']}  (PLAY_MEDIA ja, SHUFFLE_SET {'ja' if r['info']['bits'] & raum_ha.MF_SHUFFLE_SET else 'nein'}, "
         f"MEDIA_ENQUEUE {'ja' if r['info']['bits'] & raum_ha.MF_ENQUEUE else 'nein'}, Zustand {r['info']['zustand']})"]
    if r["modus"] == "folge":
        z.append(f"Hoerspiel-Kuenstler: {r['kuenstler']} - erkannte Folgen: {len(r['nummern'])} "
                 f"(Nummern {r['nummern'][0]} bis {r['nummern'][-1]}), gewaehlt: Folge {r['nr']}")
        z.append("Folgen in dieser Reihenfolge: " + ", ".join(str(n) for n, _, _ in r["folgen"]))
    else:
        z.append(f"Treffer: {r['art']} \"{r['titel']}\"")
    for i, sc in enumerate(r["schritte"], 1):
        if sc["was"] == "shuffle":
            z.append(f"  {i}. shuffle_set aus (NICHT ausgefuehrt)")
        else:
            z.append(f"  {i}. play_media {sc['enqueue']:<7} {sc['art']:<8} {sc['uri']} (NICHT ausgefuehrt)")
    z.append("Antwort an die Person: " + r["satz"])
    return z


def _ma_annahme(ce, ausgabe):
    """Nur fuer den Trockenlauf: ersetzt ziel_waehlen so, dass "kein_ma" (kein Music-Assistant-Player freigegeben) zu einer ANNAHME wird:
    ein Music-Assistant-Eintrag mit der angegebenen config_entry_id und einem freigegebenen Player als Traeger fuer den lesenden
    Zugriff (Zustand lesen). Alles andere (Freigaben, unbekannter Ort, nicht erreichbar) bleibt wie im echten Weg. Gespielt wird nie."""
    echt = ziel_waehlen

    def annahme(dev, ort, ende):
        st, d = echt(dev, ort, ende)
        if st != "kein_ma":
            return st, d
        ps = raum_ki.medien_spieler(dev)
        ziele = raum_medien._passende(dev, ps, ort, ende) if ort else ps
        r = _info(dev, ziele, ende)
        sp = r.get("spieler") or {}
        p = next((x for x in ziele if sp.get(x["entity_id"]) and sp[x["entity_id"]]["zustand"] not in ("unavailable", "unknown")), None)
        if r.get("ok") is not True or p is None:
            return st, d
        ausgabe(f"Annahme: {p['name']} ist KEIN Music-Assistant-Player. Fuer die Anzeige gilt: Music-Assistant-Anbindung wie mit --ma "
                "angegeben, Player kann PLAY_MEDIA, SHUFFLE_SET und MEDIA_ENQUEUE. Gelesen wird nur die Suche; gespielt wird nie.")
        info = dict(sp[p["entity_id"]], ma=True, ce=ce, bits=sp[p["entity_id"]]["bits"] | raum_ha.MF_PLAY_MEDIA | raum_ha.MF_SHUFFLE_SET
                    | raum_ha.MF_ENQUEUE)
        return "ok", {"p": p, "info": info}
    return annahme


_MA_EID = re.compile(r"media_player\.[a-z0-9_]{1,200}")


def _ce_von(uid, eid, ausgabe):
    """Nur fuer den Trockenlauf (--ma media_player.<name>): config_entry_id von Music Assistant ueber den Player lesend aufloesen -
    ein POST /api/template (config_entry_id(), integration_entities()) an das HA dieses Kontos, wie SagaHa.musik_info, aber ohne
    Freigabe (der Player ist ja gerade nicht freigegeben). Kein Dienst, nichts wird geschaltet. -> ce oder None (Grund ausgegeben;
    nie entity_id, Token oder Adresse)."""
    if not _MA_EID.fullmatch(eid) or not raum_ha._ENT_RX.fullmatch(eid):          # steht woertlich im Template
        return None
    tpl = ("{{ {'" + eid + "': {'ma': '" + eid + "' in integration_entities('music_assistant'), 'ce': config_entry_id('" + eid
           + "') or ''}} | tojson }}")
    z = raum_ha._zeile(uid)
    if not z:
        ausgabe("--ma: Home Assistant ist bei diesem Konto nicht eingerichtet.")
        return None
    try:
        with raum_ha._Live(z, time.monotonic() + FRIST_S, uid) as live:
            d = json.loads(live.json("POST", "/api/template", {"template": tpl}, roh=True))
    except raum_ha.HaFehler as ex:
        ausgabe(f"--ma: Home Assistant hat die Frage nach dem Player nicht beantwortet ({ex.grund}; braucht einen Admin-Token).")
        return None
    except ValueError:
        ausgabe("--ma: unerwartete Antwort von Home Assistant.")
        return None
    x = d.get(eid) if isinstance(d, dict) and isinstance(d.get(eid), dict) else {}
    ce = x.get("ce") if isinstance(x.get("ce"), str) and raum_ha._CE_RX.fullmatch(x.get("ce")) else ""
    if x.get("ma") is not True or not ce:
        ausgabe("--ma: dieser Player gehoert nicht zu Music Assistant (oder es gibt ihn nicht) - bitte die entity_id pruefen.")
        return None
    ausgabe("--ma: Music-Assistant-Anbindung ueber den angegebenen Player gefunden.")
    return ce


def trockenlauf(uid, text, did=None, sprache=None, rng=random, ausgabe=print, ma=None):
    """Nur lesend: dieselbe Logik wie "Spiel ..." (Erkennung, Ziel-Auswahl, Suche, Deduplizieren, Folgen-Erkennung), aber ohne
    play_media und shuffle_set - es wird nur der geplante Ablauf ausgegeben. -> Ergebnis von planen() oder None.
    sprache: Sprache des Satzes und der Antwort; ohne Angabe die Einstellung des Displays, sonst die des Kontos (wie im echten Weg).
    ma: config_entry_id von Music Assistant (HA) oder entity_id eines Music-Assistant-Players (lesend aufgeloest, _ce_von) - ANNAHME fuer den Fall, dass kein Music-Assistant-Player freigegeben ist: Suche,
    Deduplizieren, Folgen-Erkennung und Reihenfolge werden trotzdem gezeigt. Nur hier, nie im echten Sprachweg."""
    from db import connect
    with connect() as c:
        rows = c.execute("SELECT id, name, raum, einstellungen FROM raum_device WHERE uid=? AND NOT gesperrt ORDER BY id", (uid,)).fetchall()
    devs = [{"uid": uid, "id": i, "name": n, "raum": rm, "einstellungen": e if isinstance(e, dict) else (raum_ki._json_load(e, {}) or {})}
            for i, n, rm, e in rows]
    if not devs:
        ausgabe("Kein Raumdisplay bei diesem Konto.")
        return None
    dev = next((d for d in devs if str(d["id"]) == str(did)), None) if did is not None else (devs[0] if len(devs) == 1 else None)
    if dev is None:
        ausgabe("Bitte ein Display waehlen (dritter Parameter, id):")
        for d in devs:
            ausgabe(f"  {d['id']}: {d['name']} (Raum \"{raum.wirksamer_raum(d)}\", {len(raum_ki.medien_spieler(d))} Player freigegeben)")
        return None
    ma_eid = ma is not None and _MA_EID.fullmatch(str(ma)) is not None
    if ma is not None and not (ma_eid or raum_ha._CE_RX.fullmatch(str(ma))):
        ausgabe("--ma erwartet die config_entry_id von Music Assistant (Buchstaben, Ziffern) oder die entity_id eines "
                "Music-Assistant-Players (media_player.<name>), keinen Anzeigenamen.")
        return None
    if sprache is not None and sprache not in raum_ki.LANGS:
        ausgabe("Sprache unbekannt (de, en, es, ru, th).")
        return None
    if ma_eid:
        ma = _ce_von(uid, str(ma), ausgabe)
        if ma is None:
            return None
    if sprache is None:
        sprache = raum_ki._einst(dev).get("sprache")
        if sprache not in raum_ki.LANGS:
            sprache = account_lang(uid)
            sprache = sprache if sprache in raum_ki.LANGS else "de"
    tok = i18n.set_lang(sprache)                 # t() haengt an der Sprache des Kontexts - wie im echten Weg (raum_ki._in_sprache)
    try:
        return _trocken(dev, text, sprache, rng, ausgabe, ma)
    finally:
        i18n._cur.reset(tok)


def _trocken(dev, text, sprache, rng, ausgabe, ma):
    a = raum_schnell.erkennen(text, sprache)
    if a and a.get("art") == "medien":
        return _trocken_medien(dev, a, sprache, ausgabe)
    if not a or a.get("art") != "spielen":
        ausgabe(f"Der Satz wird nicht als \"Spiel ...\" erkannt (erkannt: {a['art'] if a else 'nichts - ginge an die KI'}).")
        return None
    ausgabe(f"Display {dev['id']} \"{dev['name']}\", Raum \"{raum.wirksamer_raum(dev)}\", Sprache {sprache}; Freigegebene Player: "
            + (", ".join(p["name"] for p in raum_ki.medien_spieler(dev)) or "keine"))
    ausgabe(f"Erkannt: Name \"{a['was']}\", Art {a['typ'] or 'egal'}, Kuenstler \"{a['kuenstler']}\", Folge {a['folge']}, Ort \"{a['ort']}\"")
    echt, echt_ziel = raum_ki.HA, globals()["ziel_waehlen"]
    raum_ki.HA = _NurLesen(echt)
    if ma is not None:
        globals()["ziel_waehlen"] = _ma_annahme(ma, ausgabe)
    try:
        r = planen(dev, a, rng=rng)
    finally:
        raum_ki.HA = echt
        globals()["ziel_waehlen"] = echt_ziel
    for z in _zeilen(r):
        ausgabe(z)
    ausgabe("Trockenlauf: es wurde nichts abgespielt, nichts veraendert.")
    return r


def antwort_spielen(dev, p, anf, ende=None):
    """Antwort auf die Rueckfrage "Wo soll ich spielen?" (raum_medien.antwort: "ja" bzw. Name, Freigaben dort frisch gelesen) ->
    Ergebnis wie raum_medien.steuern (ok {player, satz} | fehler {fehler}). Planen prueft Freigabe, MA, PLAY_MEDIA und Zustand erneut."""
    r = spielen(dev, dict(anf, ort=p["name"], ort_fest=True, roh=""), ende)
    if r["status"] == "ok":
        return {"status": "ok", "player": r["player"], "satz": r["satz"], "daten": True}
    return {"status": "fehler", "fehler": r["satz"]}


class _Musik:
    """Haken fuer raum_ki (Schnellweg und Werkzeug "spielen")."""
    spielen = staticmethod(spielen)
    antwort = staticmethod(antwort_spielen)


def einhaengen():
    """Haengt "Spiel ..." in raum_ki ein (Schnellweg und Werkzeug "spielen"); beim Import und aus app.py, beliebig oft."""
    raum_ki.MUSIK = _Musik()


einhaengen()
