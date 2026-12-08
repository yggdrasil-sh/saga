# Alltagstester Raumgeräte (Bugs-DB 3345)

Probiert die Funktionen von Echo-Dot und Raumdisplay so aus, wie Menschen reden – umgangssprachlich, unvollständig, mit
„äh“ und mit typischen Fehlern der Spracherkennung („5 %“, „Laut Stärke“, „Sajuri“) – und prüft, **welche Aktion
wirklich ausgelöst wurde**, nicht nur, was geantwortet wurde.

| Datei | Inhalt |
|---|---|
| `tests/alltag/faelle.yaml` | Fallkatalog: je Fall Funktion, Kontexte, erwartete Aktion, erlaubte Antwort-Arten und 15–30 feste Sätze; Folgefragen in mehreren Runden. Kopf der Datei = Feldbeschreibung und die Welt der Attrappe. |
| `tests/alltag_raum.py` | Läufer: Einrichtung, Attrappe (Home Assistant + Music Assistant), Ausführen, Bewerten, Bericht. |
| `tests/alltag/bekannt.json` | Bekannte Fehlgriffe (Satz + Kontext + Muster). Sie stehen im Bericht, lassen den Lauf aber nicht scheitern. |

Grundlage der Erwartungen ist der Fallkatalog im Ticket 3345 (vom Maintainer abgesegnet). Neue Fälle und Sätze dürfen dazukommen;
die erwarteten Aktionen werden nicht eigenmächtig geändert.

## Aufruf (saga-test)

```sh
source /srv/saga-test/env.sh
tools/testumgebung/umgebung.sh lauf server <slot> alltag_raum.py                  # --schnell (Standard, < 2 min)
ALLTAG_MODUS=voll ALLTAG_BERICHT=/srv/saga-test/tmp/alltag-$(date +%F) \
  tools/testumgebung/umgebung.sh lauf server <slot> alltag_raum.py                # voll (nachts)
```

Direkt (Server läuft, `HK_TEST_BASE`, `BASE_URL`, `SESSION_SECRET`, `DATABASE_URL` gesetzt):
`PYTHONPATH=. python tests/alltag_raum.py [--schnell|--voll] [--fall licht_an,lauter] [--max-saetze 5] [--bericht DIR] [--basis-schreiben]`.
Die Umgebungsvariablen `ALLTAG_MODUS`, `ALLTAG_FALL`, `ALLTAG_MAX_SAETZE`, `ALLTAG_BERICHT` und `ALLTAG_BASIS=1` gehen auch (umgebung.sh reicht keine
Argumente durch).

- `--schnell`: je Fall die ersten 3 Sätze im ersten Kontext, je Folgefrage 2 Varianten – für jeden Push.
- `--voll`: alle Sätze in allen Kontexten – nachts.
- `--basis-schreiben` (nur voll, ohne Filter): schreibt `bekannt.json` neu. Behobene Fehlgriffe fallen dabei weg; der Lauf meldet sie
  vorher als „gehen jetzt“.

Ergebnis: `bericht.md` und `bericht.json` im Berichtsordner (ohne Angabe ein neuer Ordner unter `/tmp`), dazu je Fall eine Zeile `OK`/`FAIL`
und am Ende `ALLTAG-RAUM ... - ALLES GRUEN` (mit Quote, Abdeckung und Zahl der Sätze an die KI – eine hohe Quote bei kleiner
Abdeckung heißt: der Großteil ist ungeprüft) sowie `Serverfehler: N`. `FAIL` gibt es nur für **neue** Fehlgriffe und für Abstürze.
Neu ist ein Fehlgriff auch dann, wenn der Satz in `bekannt.json` steht, aber mit einem **anderen Muster** scheitert (z. B. „Garagentor
an“ öffnet plötzlich ohne Bestätigung). Gegenprobe mit einer eigenen Datei: `ALLTAG_BEKANNT=/pfad/bekannt.json`.

## Wie es misst

- Einrichtung über HTTP wie die `raumdisplay_*`-Reihen (Konto `alt-anna`, HA-Anbindung, Freigaben, Einkaufsliste). Die Welt ist fest:
  Display „Küche“ mit eigenem Lautsprecher, Echo „Arbeitszimmer“ mit eigenem Music-Assistant-Player, Wohnzimmer-Player, drei Lichter,
  Garagentor (am Display mit Haken), Anzeigen, Bibliothek mit erfundenen Namen.
- Jeder Satz geht im Prozess an `saga.raum_ki.sprechen` – denselben Kern wie `POST /api/raum/v1/sprache` und die Echo-Runde
  (`saga/echo_sprache.py`), ohne Mikrofon und ohne Minutenbremse. Timer aus der Antwort stellt die Reihe am Echo wie `echo_sprache`.
- Vor jedem Durchlauf setzt die Reihe den Kontext: Gerät, welcher Player spielt oder pausiert, läuft ein Echo-Timer, Tageszeit
  (Nachtdeckel der Lautstärke über `SAGA_RAUM_NACHT_STUNDE`), Inhalt der Einkaufsliste, Design zurück auf Hell, Gesprächsverlauf weg.
- Beobachtet werden die Dienstaufrufe an der Attrappe (`light.turn_on`, `media_player.volume_set`, `music_assistant.play_media` …),
  `client_actions` der Antwort, Echo-Timer, Design und Listenzeilen in der Datenbank, das lesende Werkzeug des Schnellwegs und ob eine
  Rückfrage kam (`weiter_zuhoeren`). Daraus werden kanonische Aktionen (`lautstaerke @eigen 0.05`, `licht_an @licht_wohnzimmer`), die
  mit der Erwartung verglichen werden. Erst feste Regeln; ein KI-Richter für den Ton ist nicht eingebaut.
- Musik: Jeder Satz, der etwas spielen soll, nennt im Katalog das erwartete Medium (`{s: "spiel Nordwind", medien: Nordwind}`); die
  Reihe löst die gespielte URI in der Bibliothek der Attrappe auf. Ein Künstler gilt mit jedem seiner Werke als getroffen, vage Wünsche
  mit einer passenden Playlist. „spiel Nordwind“ darf also nicht die Testband spielen.
- Lesende Fälle (Liste, Timer-Restzeit, Garagentor/Temperatur) verlangen das lesende Werkzeug (`liste_lesen`, `timer_liste`,
  `ha_anzeige`); eine Antwort ohne dieses Werkzeug zählt als falsch.
- Ergebnis je Satz: **treffer**, **falsch** (mit Muster wie „versteht Prozent nicht“, „fragt nach Player/Raum statt zu handeln“,
  „falsches Ziel“, „spielt das Falsche“, „tut nichts: …“, „Aktion ohne Auftrag“), **an KI** (der Schnellweg nahm den Satz nicht),
  **Lücke** (bekannte Lücke wie Wecker und Wetter: getrennt ausgewiesen, kein Fehler – solange nichts geschaltet wird) oder **Fehler**
  (Absturz).
- Auch bei „an KI“ und „Lücke“ wird geschaltetes mitgeschrieben: Stellt „weck mich um 7“ einen Timer oder schaltet der Schnellweg etwas
  und gibt den Satz trotzdem an die KI, ist das **falsch** („Aktion ohne Auftrag“, „schaltet und gibt trotzdem an die KI“).
- Quote je Funktion = Treffer / (Treffer + Falsch); Abdeckung = Anteil der Sätze, die der Schnellweg selbst beantwortet.

## KI-Weg

In der Testumgebung gibt es keinen Modell-Schlüssel. Die Reihe ersetzt deshalb `raum_ki._sprechen`: Sätze, die der Schnellweg nicht nimmt,
zählen als „an KI“ – es wird nie ein Modell aufgerufen, ein Lauf kostet nichts. Für einen späteren KI-Lauf wären nötig: ein Schlüssel nur
für Tests, eine Obergrenze je Lauf (Anzahl Sätze, Standard klein; dazu Notbremse/Kontingent `raum`), die Werkzeugaufrufe über
`raum_ki.ausfuehren` mitschreiben und die Kalender-Freigabe in der Welt.

## Grenzen und offene Fragen

- Display-Timer hält das Display selbst; „Timer aus“/„wie lange noch?“ prüft die Reihe deshalb nur am Echo.
- Kontexte, die der Katalog offen lässt, sind bewusst nicht drin: „lauter“ oder „Pause“, wenn nur ein Player in einem **anderen** Raum spielt
  (spielender Player oder Rückfrage?); ob bei „nee, im Wohnzimmer“ das erste Licht bzw. die erste Musik wieder ausgehen soll (gilt als
  erlaubt, nicht als Pflicht); wie viele Stufen „zwei mal lauter“ sind (eine oder mehr gelten).
- Zweite Stufe aus dem Ticket (Satz per Piper sprechen und durch Whisper schicken) ist noch nicht gebaut; die Whisper-Fehler stehen als
  feste Schreibweisen im Katalog.
