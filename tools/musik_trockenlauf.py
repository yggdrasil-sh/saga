"""Trockenlauf fuer "Spiel ..." (Bugs-DB 3051, Schritt 2): zeigt, was Saga abspielen WUERDE - ohne etwas abzuspielen.

Gleiche Logik wie die Sprachsteuerung (Erkennung, Ziel-Player, Suche in Music Assistant, Deduplizieren, Folgen-Erkennung), aber nur
lesend: Es werden music_assistant.search/get_library und ein Template (Bereiche, Music-Assistant-Player) an HA geschickt, nie
play_media, shuffle_set oder ein anderer schreibender Dienst. Der Token wird nie ausgegeben.

Aufruf im Produktiv-Container (Konto = Benutzername, Satz in Anfuehrungszeichen, Display-ID nur bei mehreren Displays):
  docker compose exec -T saga python - <konto> "Spiel eine Folge von <Name>" [<display-id>] < tools/musik_trockenlauf.py
"""
import os
import sys

sys.path.insert(0, os.getcwd())
__import__("saga.raum_ha_display")        # haengt SagaHa in raum_ki ein
from saga import raum_musik  # noqa: E402

if len(sys.argv) < 3:
    sys.exit(__doc__)
raum_musik.trockenlauf(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
