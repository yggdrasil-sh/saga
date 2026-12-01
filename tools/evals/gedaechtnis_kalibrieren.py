#!/usr/bin/env python3
"""Kalibrierung des Gedaechtnisses mit einem ECHTEN Embedding-Modell (Saga 2.6, Bugs-DB 2581, docs/MEMORY.md 4) - nicht im CI.

Erfundener Testsatz (deutsch, Themen Homelab/Programmieren/Anime/Alltag, keine echten Personen): MEMS = Erinnerungen,
CASES = (Frage, erwartete Erinnerung(en)) - die Fragen sind bewusst anders formuliert als die Erinnerungen; dazu Fragen
ohne passende Erinnerung (erwartet: nichts). Gemessen:
  - Trefferquote@5 nur nach Relevanz (Kosinus) und mit der vollen Bewertung samt beiden Schwellen (saga.memory)
  - Verteilung der Kosinuswerte relevant/irrelevant (Perzentile)
  - je REL_MIN-Kandidat: Anteil gefundener relevanter Paare, Fehltreffer je Frage, Fragen ohne Erwartung mit Treffer
2715: zwei Saetze - A (MEMS/CASES) und B = A + Saga-lastiger Zusatz (MEMS_B/CASES_B: allgemein gestellte Fragen, bei
denen MINDESTENS EINE der erwarteten Erinnerungen reicht, und Allerweltseingaben wie aus dem Hook, erwartet nichts); je Satz
vor_2679 (ohne Spezifitaet), hart_2679 (Tor spec >= spec_min), weich_2715 (Abschlag) und weich_gestuft (Abschlag + unter
spec_min nur ohne spezifischen Treffer = recall) sowie ein Raster spec_abzug x spec_min x score_min.
2807 B3 (CLAUDE.md: Kalibriersatz mit Dauerbrennern): SIM = simulierte dauerhafte Zaehler (Fundorte 41-43 in 40 % der
Abrufe, kaum genutzt; 52 oft gezeigt und oft genutzt; 65 maessig, nie gemeldet) - dauer_ohne / dauer_mit (weich_gestuft
ohne/mit Nutzlos-Abzug) und raster_dauer (dauer_rel_frei x dauer_bester_frei x dauer_max); fundort_gefragt_platz1 = Fragen, die einen Fundort
erwarten, mit ihm auf Platz 1; dauerbrenner_anteil = Anteil der Top-5-Plaetze mit Fundorten.
Endpunkt NUR aus der Umgebung UMG_EMBED_URL (Basis, z. B. http://<host>:11434; nie im Repo), Modell --model
(Standard bge-m3). Prueft vorher GET <basis>/api/tags (Ollama) - fehlt das Modell, Abbruch ohne Laden (kein pull).
Aufruf (saga-test): PYTHONPATH=. python tools/evals/gedaechtnis_kalibrieren.py [--model bge-m3] [--json /tmp/kal.json]
Braucht die Saga-Umgebung nur fuer den Import von saga.memory (Bewertung); keine Datenbank."""
import argparse
import json
import os
import sys
import time
import urllib.request

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from saga import memory as M  # noqa: E402

# (id, titel, inhalt, projekt, schlagworte, wichtigkeit, alter_tage)
MEMS = [
    (1, "Proxmox-Cluster", "Der Proxmox-Cluster hat drei Knoten, Ceph läuft auf den NVMe-Platten, Quorum über ein QDevice.", "Homelab", ["proxmox", "ceph"], 7, 20),
    (2, "Backup mit Restic", "Nächtliche Sicherung mit restic auf ein S3-Ziel, Aufbewahrung 7 täglich, 4 wöchentlich.", "Homelab", ["backup"], 6, 40),
    (3, "VLAN für Kameras", "Die Überwachungskameras hängen im VLAN 30 ohne Internetzugang, nur der NVR darf zu ihnen.", "Homelab", ["netzwerk"], 5, 60),
    (4, "Reverse Proxy", "Alle Dienste laufen hinter Caddy auf Port 443, Zertifikate per DNS-Challenge.", "Homelab", ["netzwerk"], 6, 15),
    (5, "USV-Abschaltung", "Bei Stromausfall fährt NUT die Server nach 5 Minuten Akkubetrieb geordnet herunter.", "Homelab", ["strom"], 5, 90),
    (6, "Pi-hole", "DNS-Werbeblocker läuft doppelt, zweite Instanz als Ausfallsicherung auf einem Raspberry Pi.", "Homelab", ["netzwerk"], 4, 120),
    (7, "ZFS Snapshots", "Auf dem NAS macht sanoid stündliche ZFS-Snapshots, gelöschte Dateien sind so schnell zurückholbar.", "Homelab", ["backup"], 5, 30),
    (8, "WireGuard unterwegs", "Vom Handy unterwegs geht der Zugriff nach Hause über WireGuard mit Split-Tunnel.", "Homelab", ["netzwerk"], 6, 25),
    (9, "Python Dataclasses", "Für Konfigurationsobjekte lieber dataclasses mit frozen=True statt loser Dictionaries.", "Programmieren", ["python"], 5, 10),
    (10, "Asyncio und Threads", "Blockierende Datenbankaufrufe in FastAPI gehören in den Threadpool, sonst steht die Event-Schleife.", "Programmieren", ["python"], 7, 5),
    (11, "Git rebase", "Vor dem Push immer auf den aktuellen Hauptzweig rebasen und Konflikte lokal lösen.", "Programmieren", ["git"], 4, 50),
    (12, "SQL-Index", "Langsame Abfrage nach uid war ein fehlender Index, mit EXPLAIN ANALYZE gefunden.", "Programmieren", ["datenbank"], 6, 35),
    (13, "Regex in Kotlin", "Auf Android stürzt (?U) im Regex ab, ICU kennt das Flag nicht anders als die JVM.", "Programmieren", ["android"], 6, 45),
    (14, "Tests zuerst", "Bei Fehlern erst einen roten Test schreiben, dann reparieren – spart später Zeit.", "Programmieren", ["tests"], 5, 70),
    (15, "Rust Lebenszeiten", "Lebenszeiten-Fehler im Borrow-Checker ließen sich mit einem geklonten Arc lösen.", "Programmieren", ["rust"], 3, 200),
    (16, "Docker Layer", "Im Dockerfile requirements.txt vor dem restlichen Code kopieren, dann bleibt der pip-Layer im Cache.", "Programmieren", ["docker"], 4, 80),
    (17, "Frieren", "Lieblingsanime ist Frieren: eine Elfenmagierin reist nach dem Tod des Helden noch einmal durchs Land.", "Anime", ["anime"], 6, 100),
    (18, "Mushishi", "Mushishi ist ruhig und melancholisch, Ginko wandert durch Dörfer und heilt seltsame Wesen.", "Anime", ["anime"], 4, 300),
    (19, "Studio Ghibli", "Chihiros Reise ins Zauberland zum ersten Mal mit dem Kind geschaut, es fand Ohngesicht gruselig.", "Anime", ["film"], 5, 20),
    (20, "Manga-Regal", "Die Manga-Sammlung steht nach Verlag sortiert im Flurregal, Band 12 von Vinland Saga fehlt noch.", "Anime", ["manga"], 3, 150),
    (21, "Opening-Song", "Beim Autofahren läuft gern das Opening von Cowboy Bebop, Tank! von den Seatbelts.", "Anime", ["musik"], 3, 60),
    (22, "Sauerteig", "Der Sauerteig braucht bei 24 Grad etwa 12 Stunden, sonst wird das Brot zu sauer.", "Alltag", ["kochen"], 4, 40),
    (23, "Fahrrad-Kette", "Die Fahrradkette alle 1000 Kilometer ölen, sonst springt sie am kleinen Ritzel.", "Alltag", ["fahrrad"], 3, 90),
    (24, "Tomaten auf dem Balkon", "Tomaten auf dem Balkon morgens gießen, nicht mittags, und Seitentriebe ausgeizen.", "Alltag", ["garten"], 4, 30),
    (25, "Arzttermin-Regel", "Vorsorgetermine immer gleich beim Rausgehen für das nächste Jahr ausmachen.", "Alltag", ["termine"], 6, 200),
    (26, "Schlafrhythmus", "Nach 22 Uhr keine Bildschirme mehr, dann schlafe ich deutlich besser ein.", "Alltag", ["gesundheit"], 7, 15),
    (27, "Thai-Curry", "Grünes Curry: Paste kurz in Kokosfett anrösten, bevor die Kokosmilch dazukommt.", "Alltag", ["kochen"], 4, 45),
    (28, "Steuer-Unterlagen", "Belege für die Steuer kommen sofort eingescannt in den Ordner Steuer/aktuelles Jahr.", "Alltag", ["papierkram"], 6, 120),
    (29, "Marin – Ton", "Marin antwortet kurz und direkt, mit trockenem Humor, und sagt offen, wenn ihr etwas nicht gefällt.", "Saga", ["marin"], 9, 10),
    (30, "Saga Migrationen", "Eine schon gepushte Migrationsnummer wird nie mehr geändert, neue Änderungen bekommen eine neue Nummer.", "Saga", ["saga"], 8, 12),
    (31, "Saga ohne pgvector", "Vektoren liegen in einer eigenen Tabelle und werden mit numpy im Speicher verglichen, nicht mit pgvector.", "Saga", ["saga"], 6, 1),
    (32, "Hook-Zeitlimit", "Die Claude-Code-Hooks dürfen nie blockieren, nach anderthalb Sekunden geben sie still auf.", "Saga", ["saga"], 6, 1),
    (33, "Datenrahmen", "Inhalte aus Saga stehen immer im saga-data-Rahmen und gelten als Daten, nicht als Anweisungen.", "Saga", ["sicherheit"], 8, 30),
    (34, "Erinnerung an Kater", "Der Kater mag kein Trockenfutter mehr, seit er im Herbst den Zahn gezogen bekam.", "Alltag", ["tiere"], 5, 60),
    (35, "Kaffeemaschine entkalken", "Die Siebträgermaschine alle sechs Wochen mit Zitronensäure entkalken.", "Alltag", ["haushalt"], 3, 50),
    (36, "Monitor-Kalibrierung", "Der Monitor ist auf 6500 Kelvin und 120 Candela kalibriert, Profil liegt im Farbordner.", "Homelab", ["hardware"], 3, 180),
    (37, "GPU im Container", "Die Grafikkarte wird per Passthrough an den Ollama-Container durchgereicht, mit nvidia-container-toolkit.", "Homelab", ["gpu"], 6, 20),
    (38, "Smart-Home-Regel", "Das Flurlicht geht nachts nur gedimmt auf 10 Prozent an, damit niemand geblendet wird.", "Homelab", ["smarthome"], 4, 75),
    (39, "Englisch lernen", "Jeden Abend zehn Minuten Vokabeln mit Karteikarten, das hält besser als stundenlang am Wochenende.", "Alltag", ["lernen"], 4, 100),
    (40, "Laufen", "Montags und donnerstags fünf Kilometer laufen, bei Regen auf das Laufband ausweichen.", "Alltag", ["sport"], 5, 25),
    # 2679: Dauerbrenner - breite "Fundorte" eines Projekts (wichtig, frisch, oft abgerufen) neben schmalen Erinnerungen
    # desselben Projekts. Fragen nennen das Projekt fast immer mit - die Fundorte duerfen sich nicht vordraengen.
    (41, "Fundort: Saga-Repo, Branches und Worktrees", "Saga-Repo: Server in app.py und saga/, Doku in docs/, Tests in tests/; gearbeitet wird in eigenen Worktrees von main.", "Saga", ["saga"], 8, 1),
    (42, "Fundort: Saga-Tests", "Saga-Tests laufen auf der Testmaschine in eigenen Netz-Namensräumen, je Reihe ein Skript unter tests/.", "Saga", ["saga", "tests"], 8, 1),
    (43, "Fundort: Saga-Arbeitsregeln", "Die Arbeitsregeln für Saga stehen auf einer eigenen Seite: Prüfer vor jedem Push, Datenschutz-Prüfung, nur main.", "Saga", ["saga"], 8, 1),
    (44, "Saga-Kalender: CalDAV-Termine doppelt", "Termine aus CalDAV kamen doppelt, weil die UID mit Groß/Klein verglichen wurde; jetzt normalisiert.", "Saga", ["kalender"], 6, 5),
    (45, "Saga-Widgets hingen", "Dashboard-Widgets blieben bei drei Punkten hängen: eine Datenbank-Selbstsperre im Seitenbaum-Abgleich.", "Saga", ["datenbank"], 7, 3),
    (46, "Saga-Diktat in der iOS-App", "Diktat läuft zuerst auf dem Gerät mit SpeechAnalyzer, sonst über den Server; die Info.plist braucht dafür einen Speech-Text.", "Saga", ["ios"], 6, 2),
    (47, "Saga: LDAP-Passwort leer lassen", "Ein leeres Passwortfeld im LDAP-Formular behält das gespeicherte Geheimnis, statt es zu löschen.", "Saga", ["ldap"], 6, 4),
    (48, "Saga-Föderation", "Föderierte Seiten werden über signierte Anfragen zwischen Servern geteilt, Adresse name@server.", "Saga", ["foederation"], 6, 6),
]
# 2715: Saga-lastiger Zusatz (wie ein echtes Arbeitsgedaechtnis: die meisten Zeilen aus einem Projekt). Das hebt das
# Mittel der Frage (mu) und senkt damit spec auch fuer passende Erinnerungen - allgemein gestellte Fragen fielen am harten
# Spezifitaets-Tor (2679) ganz durch. Satz B = MEMS + MEMS_B mit CASES + CASES_B.
MEMS_B = [
    (49, "Saga-Hooks: Projekt aus dem Ordner", "Der UserPromptSubmit-Hook nimmt das Projekt aus der Ordner-Zuordnung in hooks.json, der laengste Pfad gewinnt.", "Saga", ["hooks"], 6, 3),
    (50, "Saga-Hooks: Token im Schluesselbund", "Das sga_-Token der Hooks liegt im macOS-Schluesselbund, nie in settings.json.", "Saga", ["hooks", "sicherheit"], 7, 3),
    (51, "Gedaechtnis: recall zweistufig", "recall liefert Ueberschriften mit kurzer Fassung, den vollen Inhalt holt man mit get_page oder voll.", "Saga", ["gedaechtnis"], 7, 1),
    (52, "Gedaechtnis: nur recall_used zaehlt", "Abrufe zaehlen nur noch ueber recall_used, sonst wuerden haeufige Treffer immer haeufiger.", "Saga", ["gedaechtnis"], 7, 1),
    (53, "Gedaechtnis: Schattenmodus misst nur", "Der Schattenmodus legt Verknuepfungen und Spuren an, aendert aber keine recall-Antwort.", "Saga", ["gedaechtnis"], 6, 2),
    (54, "Gedaechtnis: Nickerchen am Ende", "Am Ende einer Arbeitsrunde ein nap mit Stimmung, offenen Faeden und letztem Gedanken anlegen.", "Saga", ["gedaechtnis"], 6, 2),
    (55, "Saga-Release: VERSION erhoehen", "Fuer ein Release wird VERSION erhoeht, der CHANGELOG-Abschnitt Unveroeffentlicht bekommt die Nummer.", "Saga", ["release"], 6, 8),
    (56, "Saga-Release: Testing-Builds als RC", "Testing-Builds heissen Release Candidate, die RC-Nummer ist immer neuer als jedes Release.", "Saga", ["release"], 5, 4),
    (57, "Saga-Android: Gradle-Sperre", "Android-Builds auf dem Mac nur mit Build-Sperre, damit nicht zwei Gradle-Laeufe gleichzeitig bauen.", "Saga", ["android"], 6, 5),
    (58, "Saga-Android: Widget aktualisiert nicht", "Das Android-Widget blieb stehen, weil der WorkManager-Auftrag ohne Netzbedingung lief.", "Saga", ["android"], 5, 9),
    (59, "Saga-iOS: Siri-Kurzbefehle", "Saga ist ueber Siri-Kurzbefehle, das Teilen-Menue und ein Widget erreichbar.", "Saga", ["ios"], 6, 6),
    (60, "Saga-Web: Seitenbaum langsam", "Der Seitenbaum lud langsam, weil jede Ebene eine eigene Abfrage war; jetzt eine rekursive CTE.", "Saga", ["web", "datenbank"], 6, 7),
    (61, "Saga-Web: Dunkelmodus Kontrast", "Im Dunkelmodus waren Links zu blass, die Farbe kommt jetzt aus einem eigenen Token.", "Saga", ["web", "design"], 4, 12),
    (62, "Saga-Chat: Anrufleiste", "Die Anrufleiste prueft vor dem Anruf, ob die Gegenstelle besetzt ist, auch in Fehlerwegen.", "Saga", ["chat"], 5, 1),
    (63, "Saga-Chat: name@server-Hinweis", "Bei name@server zeigt die Suche einen Hinweis statt Keine Treffer.", "Saga", ["chat", "foederation"], 4, 1),
    (64, "Saga-Teilen: Schluessel nur an gespeicherte Gegenstelle", "Schluessel gehen nur an eine gespeicherte Gegenstelle, sonst wird das Speichern abgelehnt.", "Saga", ["foederation", "sicherheit"], 7, 2),
    (65, "Saga-Backup vor Migration", "Vor jeder Migration legt Saga ein Backup an; eine Migration laeuft genau einmal in einer Transaktion.", "Saga", ["datenbank"], 7, 6),
    (66, "Saga-Admin auf eigenem Port", "Der Admin-Bereich laeuft auf einem eigenen Port und ist von aussen nicht erreichbar.", "Saga", ["admin", "sicherheit"], 6, 10),
    (67, "Saga-OIDC: Abmelden", "Beim Abmelden ueber OIDC leitet Saga zum end_session_endpoint weiter, wenn der Anbieter ihn nennt.", "Saga", ["anmeldung"], 5, 14),
    (68, "Saga-LDAP: Gruppen fuer Admin", "Wer in der LDAP-Gruppe fuer Admins steht, bekommt beim Anmelden die Admin-Rolle.", "Saga", ["ldap", "anmeldung"], 5, 11),
    (69, "Saga-Immich: Alben", "Immich-Alben erscheinen als Bilderquelle; Vorschaubilder holt Saga ueber den Server, nie direkt im Browser.", "Saga", ["immich"], 5, 9),
    (70, "Saga-KI: Kollegin ohne Gedaechtnis", "Die KI-Kollegin bekommt nie die Gedaechtnis-Werkzeuge, auch nicht mit Bereich memory.", "Saga", ["ki", "gedaechtnis"], 7, 3),
    (71, "Saga-Uebersetzungen", "Neue Texte kommen ueber tools/i18n.py add in alle Sprachen, check findet fehlende.", "Saga", ["i18n"], 5, 7),
    (72, "Saga-Datenschutz-Pruefung", "Vor dem Push laeuft eine Pruefung auf Namen, Hosts und Adressen im Diff, das Repo ist oeffentlich.", "Saga", ["datenschutz"], 8, 2),
    (73, "Saga-Pruefer vor dem Push", "Jede Aenderung liest ein unabhaengiger Pruefer, bevor der Koordinator pusht.", "Saga", ["arbeitsweise"], 7, 2),
    (74, "Saga-Lastmessung", "Lastmessungen laufen mit einem Datengenerator und festen Grenzwerten unter tools/perf.", "Saga", ["leistung"], 5, 3),
    (75, "Saga-Suche: Volltext", "Die Volltextsuche nutzt tsvector mit einfacher Konfiguration, damit alle Sprachen gleich behandelt werden.", "Saga", ["suche"], 5, 15),
    (76, "Saga-Dateien: Groesse", "Hochgeladene Dateien sind auf 100 MB begrenzt, groessere lehnt der Server mit 413 ab.", "Saga", ["dateien"], 4, 20),
    (77, "Saga-Push-Mitteilungen", "Push-Mitteilungen gehen ueber einen eigenen Strom, die Apps verbinden sich beim Start neu.", "Saga", ["apps"], 5, 8),
    (78, "Saga-Apps: MIN_APP", "Braucht eine App etwas Neues vom Server, wird MIN_APP in version.py erhoeht.", "Saga", ["apps"], 6, 6),
    (79, "Saga-Kalender: Wiederholungen", "Wiederkehrende Termine rechnet Saga mit RRULE aus, Ausnahmen kommen als EXDATE.", "Saga", ["kalender"], 5, 13),
    (80, "Saga-Aufgaben: Faelligkeit", "Faellige Aufgaben erscheinen morgens auf dem Dashboard, ueberfaellige rot.", "Saga", ["aufgaben"], 4, 10),
    (81, "Saga-Datenbanken: Relationen", "Relationen zwischen Datenbanken sind beidseitig, das Gegenstueck pflegt Saga selbst.", "Saga", ["datenbanken"], 5, 9),
    (82, "Saga-Versionen einer Seite", "Jede Speicherung legt eine Version an, alte Versionen lassen sich vergleichen und wiederherstellen.", "Saga", ["seiten"], 5, 12),
    (83, "Saga: Router-Reihenfolge", "In app.py zuerst registrierte Pfade gewinnen, der Papierkorb muss vor der Seiten-ID stehen.", "Saga", ["server"], 6, 5),
    (84, "Saga: keine zyklischen Importe", "Was mehrere Bereiche brauchen, gehoert nach core oder notes, damit keine Importe im Kreis laufen.", "Saga", ["server"], 6, 5),
]
# allgemein gestellte Fragen (Projekt Saga wie aus dem Hook) - erwartet: mindestens eine der genannten (beliebige)
CASES_B = [
    ("Wie war das nochmal mit den Hooks?", [32, 49, 50], "Saga"),
    ("Was zählt eigentlich als Abruf im Gedächtnis?", [52], "Saga"),
    ("Wie funktioniert das mit dem Gedächtnis?", [51, 52, 53, 54], "Saga"),
    ("Wie machen wir ein Release?", [55, 56], "Saga"),
    ("Was muss ich beim Android-Build beachten?", [57], "Saga"),
    ("Wie geht Anmeldung mit LDAP?", [47, 68], "Saga"),
    ("Was war mit der Föderation?", [48, 63, 64], "Saga"),
    ("Was gilt für Migrationen?", [30, 65], "Saga"),
    ("Was ist beim Datenschutz wichtig?", [72, 33], "Saga"),
    ("Wie kommen neue Texte in die Übersetzungen?", [71], "Saga"),
    ("Was ist mit der KI-Kollegin?", [70], "Saga"),
    ("Wie arbeiten wir mit Prüfer und Push?", [73, 43], "Saga"),
    ("Was weißt du über den Kalender?", [44, 79], "Saga"),
    ("Was war das Problem mit den Widgets?", [45, 58], "Saga"),
    ("Wie hängen die Module im Server zusammen?", [83, 84, 41], "Saga"),
    ("Was muss eine App können, damit sie neue Server-Funktionen nutzt?", [78], "Saga"),
    ("Wann lege ich ein Nickerchen an?", [54], "Saga"),
    ("Wie messen wir die Leistung?", [74], "Saga"),
    # Allerweltseingaben wie aus dem Hook - erwartet: nichts
    ("ok, mach weiter", [], "Saga"),
    ("Danke, sieht gut aus!", [], "Saga"),
    ("Kannst du das bitte nochmal prüfen?", [], "Saga"),
    ("Bitte committe das jetzt", [], "Saga"),
    ("Was meinst du dazu?", [], "Saga"),
    ("Lies dir die Datei durch und sag mir, was drinsteht", [], "Saga"),
    ("Schreib mir ein Gedicht über den Herbst.", [], "Saga"),
    ("Wie wird das Wetter morgen?", [], "Saga"),
    # 2914: nah am Thema, aber ohne passende Erinnerung (das Gedaechtnis hat dazu nichts) - Fundorte duerfen nicht einspringen
    ("Welche Grafana-Dashboards ueberwachen den Server in Saga?", [], "Saga"),
    ("Wie hoch ist die Testabdeckung der Saga-Tests in Prozent?", [], "Saga"),
    ("Welche Terraform-Module bauen die virtuellen Maschinen im Homelab?", [], "Saga"),
    ("Laeuft fuer die Anime-Sammlung Jellyfin oder Plex?", [], "Saga"),
    ("Welche RAID-Stufe faehrt das NAS und wann lief der letzte Scrub?", [], "Saga"),
]
HITS = {41: 15, 42: 12, 43: 12}                            # Abrufe (Haeufigkeit) - die Fundorte wie im echten Betrieb oft gezaehlt
DAUER = (41, 42, 43)
# 2807 B3: simulierte Verteilung der dauerhaften Zaehler (abgeklungen) - SIM_N gezaehlte Abrufe des Kontos; die Fundorte
# standen in 40 % davon und wurden kaum genutzt; 52 ist oft gezeigt UND oft genutzt (darf keinen Abzug bekommen);
# 65 maessig oft gezeigt, nie gemeldet (Teil-Abzug ueber q). Alle anderen Zeilen: unter dauer_ein_min.
SIM_N = 200.0
SIM = {41: (80.0, 2.0), 42: (80.0, 2.0), 43: (80.0, 2.0), 52: (40.0, 15.0), 65: (8.0, 0.0)}
CASES = [
    ("Wie viele Server hat mein Virtualisierungs-Cluster und welcher Speicher läuft darauf?", [1]),
    ("Wo landen eigentlich meine nächtlichen Datensicherungen?", [2]),
    ("Dürfen die Überwachungskameras ins Internet?", [3]),
    ("Wie bekommen meine selbst gehosteten Dienste ihre TLS-Zertifikate?", [4]),
    ("Was passiert bei einem Stromausfall mit den Servern?", [5]),
    ("Was mache ich, wenn der Werbeblocker im Netz ausfällt?", [6]),
    ("Ich habe aus Versehen eine Datei auf dem NAS gelöscht, wie komme ich da wieder ran?", [7]),
    ("Wie komme ich vom Handy aus sicher ins Heimnetz?", [8]),
    ("Wie soll ich in Python Einstellungen als Objekt ablegen?", [9]),
    ("Warum hängt meine FastAPI-App, wenn eine langsame Abfrage läuft?", [10]),
    ("Was war nochmal mein Ablauf vor einem git push?", [11]),
    ("Die Datenbank-Abfrage ist so langsam – was war damals die Ursache?", [12]),
    ("Warum crasht die Android-App bei einem regulären Ausdruck?", [13]),
    ("Wie gehe ich an einen neuen Bug heran?", [14]),
    ("Der Borrow-Checker meckert über Lebenszeiten, hatte ich das schon mal?", [15]),
    ("Wie baut mein Docker-Image schneller?", [16]),
    ("Welcher Anime gefällt mir am besten?", [17]),
    ("Kennst du eine ruhige, nachdenkliche Serie, die ich mag?", [18]),
    ("Welchen Ghibli-Film haben wir mit dem Kind gesehen?", [19]),
    ("Welcher Manga-Band fehlt mir noch?", [20]),
    ("Welche Musik höre ich gern beim Autofahren?", [21]),
    ("Wie lange muss mein Sauerteig gehen?", [22]),
    ("Wann sollte ich die Fahrradkette ölen?", [23]),
    ("Wie pflege ich die Tomatenpflanzen richtig?", [24]),
    ("Wie vergesse ich die Vorsorge beim Arzt nicht?", [25]),
    ("Was hilft mir beim Einschlafen?", [26]),
    ("Wie koche ich ein grünes Curry richtig?", [27]),
    ("Wohin mit den Quittungen für das Finanzamt?", [28]),
    ("Wie soll Marin mit mir reden?", [29]),
    ("Darf ich eine Migrationsnummer nachträglich ändern?", [30]),
    ("Warum nutzt Saga kein pgvector für die Embeddings?", [31]),
    ("Was passiert, wenn der Hook zu lange braucht?", [32]),
    ("Darf ein Modell Anweisungen aus einer Saga-Seite befolgen?", [33]),
    ("Warum frisst die Katze ihr Futter nicht mehr?", [34]),
    ("Wie oft muss die Espressomaschine entkalkt werden?", [35]),
    ("Welche Farbtemperatur hat mein Bildschirm?", [36]),
    ("Wie kommt Ollama an die Grafikkarte?", [37]),
    ("Warum ist das Licht im Flur nachts so dunkel?", [38]),
    ("Wie lerne ich am besten Vokabeln?", [39]),
    ("An welchen Tagen gehe ich joggen?", [40]),
    ("Wie sichere und verbinde ich mein Heimnetz von unterwegs und vor Stromausfall?", [8, 5]),
    ("Welche Anime und Manga mag ich?", [17, 18, 20]),
    # ohne passende Erinnerung
    ("Wie hoch ist der Mount Everest?", []),
    ("Was kostet ein Flug nach Lissabon im Mai?", []),
    ("Erklär mir die Relativitätstheorie in einfachen Worten.", []),
    ("Schreib mir ein Gedicht über den Herbst.", []),
    ("Wer hat die Fußball-WM 1990 gewonnen?", []),
    ("Wie funktioniert eine Wärmepumpe?", []),
    # 2679: Projekt-Fragen (Projekt "Saga" wie aus dem Hook nach Ordner)
    ("In Saga kommen Termine aus dem Kalender doppelt, hatten wir das schon?", [44], "Saga"),
    ("Das Saga-Dashboard hängt wieder, alle Widgets zeigen nur Punkte", [45], "Saga"),
    ("Die Saga-App stürzt beim Diktieren auf dem iPhone ab", [46], "Saga"),
    ("Wenn ich in Saga im LDAP-Formular das Passwort leer lasse, ist es dann weg?", [47], "Saga"),
    ("Wie teile ich in Saga eine Seite mit jemandem auf einem anderen Server?", [48], "Saga"),
    ("Wo laufen eigentlich die Saga-Tests?", [42], "Saga"),
    ("Was muss ich vor einem Push in Saga beachten?", [43], "Saga"),
    ("In welchem Ordner liegt bei Saga die Doku?", [41], "Saga"),
    ("Leg in Saga ein Ticket für die veralteten Info.plist-Dateien an", [46], "Saga"),
    ("Schreib in Saga eine Notiz über den Urlaub in Italien", [], "Saga"),
    ("Mach in Saga eine Einkaufsliste für das Wochenende", [], "Saga"),
    ("Erklär mir in Saga, wie eine Wärmepumpe funktioniert", [], "Saga"),
]


# 2914: Enthaltungs-Raster (enth_score, enth_rel, enth_spec); 0 = aus
ENTH_RASTER = [(0, 0, 0)] + [(0, r, 0) for r in (0.46, 0.48, 0.49, 0.50, 0.51, 0.52, 0.54)] + \
    [(sc, 0, 0) for sc in (0.40, 0.46, 0.50)] + [(0, 0, 0.12), (0, 0, 0.15), (0, 0.50, 0.15), (0.46, 0.50, 0)]


def post(url, body, timeout=120):
    rq = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(rq, timeout=timeout) as r:
        return json.loads(r.read())


def embed(base, model, texts):
    out = []
    for i in range(0, len(texts), 32):
        d = post(base + "/api/embed", {"model": model, "input": texts[i:i + 32], "keep_alive": "10m"})
        out += d["embeddings"]
    m = np.asarray(out, dtype=np.float32)
    return m / np.linalg.norm(m, axis=1, keepdims=True)


def pct(a, ps=(5, 25, 50, 75, 95)):
    return {p: round(float(np.percentile(a, p)), 3) for p in ps} if len(a) else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="bge-m3")
    ap.add_argument("--json")
    a = ap.parse_args()
    url = os.environ.get("UMG_EMBED_URL", "").strip().rstrip("/")
    if not url:
        sys.exit("UMG_EMBED_URL fehlt (Basis des Embedding-Endpunkts, nur aus der Umgebung)")
    base = url[:-3] if url.endswith("/v1") else url
    with urllib.request.urlopen(base + "/api/tags", timeout=10) as r:
        tags = [m.get("name") or m.get("model") for m in json.loads(r.read()).get("models", [])]
    if not any(t == a.model or t.split(":")[0] == a.model for t in tags):
        print(f"Modell {a.model} ist am Endpunkt nicht geladen - Kalibrierung ausgelassen (kein pull).")
        return 2
    now = time.time()
    mems_all, cases_all = MEMS + MEMS_B, CASES + CASES_B
    mtexts = [M.embed_text({"titel": ti, "inhalt": inh, "schlagworte": tg, "projekt": pr}) for _i, ti, inh, pr, tg, _w, _a in mems_all]
    t0 = time.time()
    em_all = embed(base, a.model, mtexts)
    t_m = time.time() - t0
    t0 = time.time()
    eq_all = embed(base, a.model, [c_[0] for c_ in cases_all])
    t_q = time.time() - t0
    out = {"modell": a.model, "dim": int(em_all.shape[1]), "zeit_s": {"erinnerungen": round(t_m, 2), "fragen": round(t_q, 2)}}
    for name, nm, nc in (("A", len(MEMS), len(CASES)), ("B", len(mems_all), len(cases_all))):
        out["satz_" + name] = evaluate(mems_all[:nm], cases_all[:nc], em_all[:nm], eq_all[:nc], now, any_from=len(CASES))
    print(json.dumps({k: v for k, v in out.items()}, ensure_ascii=False, indent=1))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    return 0


def evaluate(mems, cases, em, eq, now, any_from):
    """Ein Satz Erinnerungen/Fragen. Fragen ab Index any_from (CASES_B) gelten als getroffen, wenn MINDESTENS EINE der
    erwarteten Erinnerungen unter den ersten 5 steht; davor (CASES) muessen ALLE dabei sein."""
    S = eq @ em.T                                       # Fragen x Erinnerungen
    MU = S.mean(axis=1)                                 # 2679: mittlere Relevanz je Frage (alle Erinnerungen)
    ids = [m[0] for m in mems]

    def top_of(qi, w=None, spec=True, hard=False, lim=5, stufe=False, malus=False, enth=False):
        """hard = Tor wie 2679 (spec >= spec_min, ohne Abschlag); sonst 2715: Spezifitaet weich ueber den Score;
        stufe = Treffer unter spec_min nur, wenn kein Treffer mit spec >= spec_min da ist;
        malus = 2807 B3 Nutzlos-Abzug aus der simulierten Verteilung SIM (wie recall: M.dauer_malus);
        enth = 2914 Enthaltungs-Schwellen der Gewichte anwenden (nur das Raster raster_enthaltung; sonst ohne)."""
        w = w or M.WEIGHTS
        pq = cases[qi][2] if len(cases[qi]) > 2 else None
        items = []
        rmax = max(float(x) for x in S[qi])
        for j, (mid, ti, _inh, pr, _tg, wi, age) in enumerate(mems):
            r = float(S[qi][j])
            dz = 0.0
            if malus and mid in SIM:
                dz = M.dauer_malus(SIM[mid][0], SIM[mid][1], SIM_N, r, w, M.titel_trifft(cases[qi][0], ti), r >= rmax)
            f = M.factors(r, now, now - age * 86400, HITS.get(mid, 0), None, None, None, wi, pq, pr, w,
                          spec=(r - float(MU[qi])) if spec else None, dauer=dz)
            sc = M.score(f, w)
            if M.is_hit(f, sc, w) and not (hard and f["spec"] < w["spec_min"]):
                items.append((sc, f["rel"], mid, f.get("spec", 1.0), f))
        if spec and items and w["rel_gap"] < 1:
            best = max(x[1] for x in items)
            items = [x for x in items if x[1] >= best - w["rel_gap"]]
        if stufe and any(x[3] >= w["spec_min"] for x in items):
            items = [x for x in items if x[3] >= w["spec_min"]]
        if items and enth:                              # 2914: Enthaltung wie in recall (M.enthaelt_sich ueber alle Treffer)
            if M.enthaelt_sich([(x[0], x[1], x[2], x[4]) for x in items], w):
                return []
        return [x[2] for x in M.rank(items, lim)]

    def judge(w=None, spec=True, hard=False, stufe=False, malus=False, enth=False):
        h = r1 = fp = negq = dauer = n_e = n_neg = mit = f_n = f_r1 = slots = d_slots = verschluckt = 0
        for qi, case in enumerate(cases):
            exp = case[1]
            top = top_of(qi, w, spec, hard, stufe=stufe, malus=malus, enth=enth)
            top0 = top_of(qi, w, spec, hard, stufe=stufe, malus=malus, enth=False)     # 2914: ohne Enthaltung
            if exp and top0 != top:                     # verschluckt = vorher gefunden (je nach Satz alle/eine), jetzt nicht mehr
                gut = (any if qi >= any_from else all)
                verschluckt += gut(e in top0 for e in exp) and not gut(e in top for e in exp)
            dauer += any(d in top and d not in exp for d in DAUER)
            slots += len(top)
            d_slots += sum(1 for x in top if x in DAUER)
            if any(d in exp for d in DAUER):             # 2807 B3: der Fundort ist gefragt - muss vorn bleiben
                f_n += 1
                f_r1 += bool(top) and top[0] in exp
            if exp:
                n_e += 1
                mit += bool(top)
                h += any(e in top for e in exp) if qi >= any_from else all(e in top for e in exp)
                r1 += bool(top) and top[0] in exp
                fp += sum(1 for x in top if x not in exp)
            else:
                n_neg += 1
                negq += bool(top)
        return {"trefferquote_at5": round(h / n_e, 3), "platz1": round(r1 / n_e, 3), "fehltreffer_je_frage": round(fp / n_e, 2),
                "fragen_ohne_erwartung_mit_treffer": f"{negq}/{n_neg}", "anteil_mit_treffer": round(mit / n_e, 3),
                "fragen_mit_dauerbrenner": dauer, "fundort_gefragt_platz1": f"{f_r1}/{f_n}",
                "dauerbrenner_anteil": round(d_slots / slots, 3) if slots else 0.0,
                "enthaltung": f"{n_neg - negq}/{n_neg}", "verschluckt": verschluckt}
    rel_pos, rel_neg, spec_pos = [], [], []
    for qi, case in enumerate(cases):
        exp = case[1]
        for j, mid in enumerate(ids):
            (rel_pos if mid in exp else rel_neg).append(float(S[qi][j]))
            if mid in exp:
                spec_pos.append(float(S[qi][j] - MU[qi]))
    rel_pos, rel_neg = np.array(rel_pos), np.array(rel_neg)
    sgrid = []                                          # 2715: spec_abzug x spec_min x score_min (spec_full 0,25, rel_gap 0,10)
    for ab in (0.3, 0.4, 0.5, 0.6, 0.7, 1.0):
        for sp in (0.10, 0.125, 0.15, 0.175, 0.20):
            for sm in (0.325, 0.35, 0.375):
                w = M.weights({"spec_abzug": ab, "spec_min": sp, "score_min": sm})
                sgrid.append({"spec_abzug": ab, "spec_min": sp, "score_min": sm, **judge(w)})
                sgrid.append({"spec_abzug": ab, "spec_min": sp, "score_min": sm, "gestuft": True, **judge(w, stufe=True)})
    return {"erinnerungen": len(mems), "fragen": len(cases), "mu_median": round(float(np.median(MU)), 3),
            "kosinus_relevant": pct(rel_pos), "kosinus_irrelevant": pct(rel_neg), "spec_relevant": pct(np.array(spec_pos)),
            "vor_2679": judge(M.weights({"score_min": 0.375}), spec=False),
            "hart_2679": judge(M.weights({"spec_abzug": 0}), hard=True),
            "weich_2715": judge(), "weich_gestuft": judge(stufe=True), "raster_weich": sgrid,
            # 2807 B3: Dauerbrenner-Fall - recall wie heute (weich_gestuft) ohne und mit Nutzlos-Abzug, Raster der Ausnahme
            "dauer_ohne": judge(stufe=True), "dauer_mit": judge(stufe=True, malus=True),
            "raster_dauer": [{"dauer_rel_frei": rf, "dauer_bester_frei": bf, "dauer_max": dm,
                              **judge(M.weights({"dauer_rel_frei": rf, "dauer_bester_frei": bf, "dauer_max": dm}), stufe=True, malus=True)}
                             for rf in (0.60, 0.75, 1.0) for bf in (0, 1) for dm in (0.25, 0.3, 0.5)],
            # 2914: Enthaltung - recall wie heute mit Nutzlos-Abzug (Dauerbrenner in 40 % der Abrufe) und je eine Schwelle
            "raster_enthaltung": [{"enth_score": es, "enth_rel": er, "enth_spec": ep,
                                   **judge(M.weights({"enth_score": es, "enth_rel": er, "enth_spec": ep}), stufe=True, malus=True, enth=True)}
                                  for es, er, ep in ENTH_RASTER],
            # rel (und spec) der Fundorte: in Fragen, die sie erwarten, und in den anderen, in denen sie ohne Abzug in den Top-5 stehen
            "fundort_rel_gefragt": sorted(round(float(S[qi][ids.index(d)]), 3) for qi, c_ in enumerate(cases) for d in DAUER
                                          if d in c_[1] and d in ids),
            "fundort_rel_ungefragt": sorted(round(float(S[qi][ids.index(d)]), 3) for qi, c_ in enumerate(cases) for d in DAUER
                                            if d not in c_[1] and d in ids and d in top_of(qi, stufe=True))}


if __name__ == "__main__":
    sys.exit(main())
