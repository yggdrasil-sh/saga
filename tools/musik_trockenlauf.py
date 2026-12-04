"""Trockenlauf fuer "Spiel ..." (Bugs-DB 3051, Schritt 2): zeigt, was Saga abspielen WUERDE - ohne etwas abzuspielen.

Gleiche Logik wie die Sprachsteuerung (Erkennung, Ziel-Player, Suche in Music Assistant, Deduplizieren, Folgen-Erkennung), aber nur
lesend: Es werden music_assistant.search/get_library und ein Template (Bereiche, Music-Assistant-Player) an HA geschickt, nie
play_media, shuffle_set oder ein anderer schreibender Dienst. Der Token wird nie ausgegeben.

Aufruf im Produktiv-Container (Konto = Benutzername, Satz in Anfuehrungszeichen, Display-ID nur bei mehreren Displays):
  docker compose exec -T saga python - <konto> "Spiel eine Folge von <Name>" [<display-id>] [--ma <config_entry_id>|media_player.<name>] [--sprache de|en|es|ru|th] < tools/musik_trockenlauf.py

Auch die Medienbefehle gehen so: "Naechstes Lied", "Pause", "Weiter", "Lauter", "Leiser" (ggf. mit "auf <Player>"). Gezeigt werden die
Player des Displays mit der Erkennung des Music-Assistant-Spiegels, der gewaehlte Player, der HA-Dienst mit den Daten, die er bekaeme
(NICHT ausgefuehrt - der Dienst wird nur notiert) und ob die Nachtgrenze (22-7 Uhr, 25 %) greift. Gelesen wird nur der Zustand der Player.

Sprache der Ausgabe: Einstellung des Displays, sonst die des Kontos (wie im echten Sprachweg); --sprache setzt sie von Hand.
--ma (nur hier, nie im echten Weg): ANNAHME fuer den Fall, dass kein Music-Assistant-Player freigegeben ist ("kein_ma"). Angegeben wird
die config_entry_id der Music-Assistant-Integration in Home Assistant (steht in der Adresse des Eintrags unter Einstellungen > Geraete
und Dienste) oder einfacher die entity_id eines Music-Assistant-Players (media_player.<name>; die config_entry_id wird dann lesend per
Template aus Home Assistant geholt, braucht einen Admin-Token); ein freigegebener Player dient als Traeger fuer den lesenden Zugriff. Gezeigt werden Suche, Deduplizieren, Folgen-Erkennung
und die geplante Reihenfolge. Es wird weiterhin nur gelesen: kein play_media, kein shuffle_set, kein Merker.
"""
import os
import sys

sys.path.insert(0, os.getcwd())
__import__("saga.raum_ha_display")        # haengt SagaHa in raum_ki ein
from saga import raum_musik  # noqa: E402

args, opt = [], {}
it = iter(sys.argv[1:])
for x in it:
    if x in ("--ma", "--sprache"):
        opt[x[2:]] = next(it, None)
    else:
        args.append(x)
if len(args) < 2 or any(v is None for v in opt.values()):
    sys.exit(__doc__)
raum_musik.trockenlauf(args[0], args[1], args[2] if len(args) > 2 else None, sprache=opt.get("sprache"), ma=opt.get("ma"))
