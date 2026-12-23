# Änderungen

Alle nennenswerten Änderungen an Saga. Versionen folgen [Semantic Versioning](https://semver.org/lang/de/):
**Major** (2.0.0) = Umbau, der Handarbeit beim Update braucht · **Minor** (1.1.0) = neue Funktionen ·
**Patch** (1.0.1) = Fehlerbehebungen. Datenbank-Änderungen laufen beim Start automatisch, vorher legt Saga ein Backup an.

> **Entwicklung (bis 3.0 nur `main`, seit 2.5.0):** Neues landet direkt auf `main` und wird hier unter
> `[Unveröffentlicht]` notiert. Jeder Push baut eine Testversion `x.y.z-rc.<N>` (N = Commits seit dem letzten
> Release-Tag, `tools/rc-version.sh`; Commit als Build-Kennung) und schiebt die Images `:2`, `:latest`, `:testing`,
> `:rc` und `:testing-<commit>` weiter – ein Kanal bis zur stabilen Linie nach 3.0 (beim Release-Commit setzt diese
> gleitenden Tags die Release-Action mit der Release-Version). Der Branch `testing` ist eingefroren.
> **Version:** `VERSION` darf schon die nächste geplante Version tragen; ein Release entsteht dadurch noch nicht.
> **Release:** `[Unveröffentlicht]` in `[x.y.z] – JJJJ-MM-TT` umbenennen (passend zu `VERSION`, Gedankenstrich) und auf
> `main` pushen. Die GitHub Action legt Tag, Images (`x.y.z`, `x.y`, `x`, `latest`) und Release an, sobald der
> datierte Abschnitt da ist und der Tag fehlt.

## [Unveröffentlicht]

Update von 2.5: kurze Anleitung [docs/UPGRADE-2.6.md](docs/UPGRADE-2.6.md) (Backup, Migrationen bis Schema 41,
Gjallarhorn ab Werk an, Proxy unverändert, Rückweg nur über das Backup; English: [docs/en/UPGRADE-2.6.md](docs/en/UPGRADE-2.6.md)).

### Neu
- **Raumdisplay und Echo-Dots: eigene Stimme aus dem Heimnetz (4151).** Neuer dritter Anbieter neben der lokalen Stimme und
  ElevenLabs: ein eigener TTS-Server im LAN (`POST <adresse>/tts-strom` → PCM 24 kHz als Strom). Der Admin trägt die Adresse
  serverweit unter KI-Assistent › „Eigene Stimme (Server im LAN)“ ein (mit Verbindungstest); die Auswahl trifft jede Person je
  Gerät. Nur private Adressen, beim Speichern aufgelöst und festgehalten, verbunden wird nur mit genau diesen (netguard, keine
  Weiterleitungen, Einstellung je Aufruf genau einmal gelesen). Echo-Dots: eigene Stimme → Piper → Fehlerton, erster Satz
  sofort, der Rest als ein Abschnitt. Raumdisplays ohne App-Update: `/zustand` meldet den Server für die ausgerollte App als
  `anbieter: "elevenlabs"` mit `raten: [22050, 24000]` und `quelle: "server"`; weil die App Ton nur in der Rate ihrer
  lokalen Stimme (Piper, 22,05 kHz) holt, rechnet Saga den 24-kHz-Strom beim Durchreichen gestreamt um (Tiefpass gegen
  Aliasing, lineare Interpolation 160:147, Länge auf den Abtastwert genau). Das Display holt je Satz einzeln. Keine
  Migration (Einstellung `stimme_server`).
- **Gedächtnis: Messabrufe ohne Zählung (3984).** `POST /api/v1/memory/recall` nimmt `"zaehlen": false` – für Messläufe und
  Monitoring: gleiche Antwort, aber kein Ring für `recall_used`, keine Dauerbrenner-Zähler, keine Schatten-Spur, kein
  Graph-Puls. Bisher zählte jeder REST-Abruf; ein Messtimer mit drei festen Fragen alle 30 Minuten machte so rund drei
  Viertel aller Abrufe aus und verfälschte Dauerbrenner-Liste, Nutzungsquote und Schattenbericht.
- **Gedächtnis: Doppel-Kandidaten („Unterbewusstsein“ Stufe 1, 3916).** Saga sucht in den gespeicherten Embeddings der
  eigenen Gedächtnis-Datenbank nach Erinnerungen mit sehr ähnlicher Bedeutung (Kosinus ≥ 0,80) – ohne Nachtjob, ohne
  Sprachmodell, je Konto getrennt. Schnappschüsse, Tageszusammenfassungen, sensible Einträge, Episoden verschiedener Tage,
  Paare mit „ersetzt“/„belegt“ und schon beurteilte Paare fallen heraus. `wake` nennt neue Kandidaten, bis die Durchsicht
  für heute als erledigt markiert ist. Neue MCP-Werkzeuge `doppel_kandidaten` und `doppel_urteil` (Bereich `memory`, nie für
  die Kollegin) sowie `GET /api/v1/memory/doppel`, `POST /api/v1/memory/doppel/urteil` und `.../erledigt`. Zusammengeführt
  wird nie automatisch, sondern nur nach ausdrücklichem Ja über `update_row` mit `ersetzt`. Urteile und Tagesmarke liegen
  in `user_kv` (keine Migration). Die Claude-App sieht die Werkzeuge nach dem Neuverbinden des Connectors
  ([docs/MEMORY.md](docs/MEMORY.md) §17).
- **Gedächtnis als Raum: 3D-Ansicht zum Durchfliegen (3771).** Neue Seite `/gedaechtnis` (Menüpunkt „Gedächtnis“ in der
  Seitenleiste, den Seiten und der Befehlspalette – nur mit gebundenem Gedächtnis) zeigt die eigenen Erinnerungen als
  Sternenhimmel um den Ich-Kern: Abstand = Bewusstheit (Frische, Häufigkeit, Wichtigkeit), Größe nach Abrufen,
  Nachleuchten 24 h, Fäden aus dem Schattenmodus, Schalen „Bewusst“/„Unterbewusst“. Umschalter „Nach Projekt / Nach
  Ähnlichkeit“ (Wolken aus den Embeddings, nur numpy) wird je Konto gemerkt, Färbung Art/Projekt/Gefühl, Legende als Filter,
  Schnappschüsse und sensible Erinnerungen nur auf Knopfdruck (sensibel wird nicht gemerkt). Echte Abrufe lassen die
  Treffer live zum Kern aufsteigen; das Suchfeld „Woran denkst du gerade?“ hebt nur hervor und zählt nicht als Abruf.
  Eigenes WebGL ohne Bibliothek, schlafende Zeichenschleife, `prefers-reduced-motion`, Handy-Ansicht. Endpunkte
  `GET/PUT /api/memory/space`, `POST /api/memory/space/search` (docs/MEMORY.md §16). Der Graph bleibt unverändert. Keine
  Migration.
- **Sandbox-Modus: Datenbank nur aus einer Erlaubnisliste, Produktiv-Marke, Kopien entschärfen (2928).** Mit
  `SAGA_SANDBOX=1` akzeptiert Saga nur noch Unix-Sockets, Loopback, den Compose-Namen `db` und die neue Liste
  `SAGA_SANDBOX_DB_ALLOW=host[:port],…` (getrennt von `SAGA_SANDBOX_ALLOW`); jede andere Datenbank-Adresse bricht den Start
  ab, bevor verbunden oder aufgelöst wird – auch über `host=a,b`, `hostaddr=`, `PGHOST`/`PGHOSTADDR`, `service=`/`PGSERVICE`
  oder `POSTGRES_HOST`, und vor jeder späteren Verbindung (Werkzeuge, Pool, `pg_dump`/`psql`). Neue Produktiv-Marke in der
  Datenbank (Migration 61, Tabelle `instanz`), die mit jedem Dump, Backup und Klon mitwandert: gesetzt nur von Hand mit
  `python run.py sandbox markieren`; mit Sandbox startet der Server auf einer markierten Datenbank nicht, schreibende
  `run.py`-Befehle verweigern dort, Migrationen ohne Server bleiben möglich. **Ohne Sandbox startet alles wie bisher.** Fehlt
  die Marke, warnen Log und Admin-Bereich („Produktiv-Marke fehlt“, mit dem Befehl), bis sie gesetzt ist – **nach dem
  Update einmal `docker compose exec saga python run.py sandbox markieren` auf der echten Instanz** (UPGRADE-2.6.md).
  `python run.py sandbox entschaerfen --ja <dbname>` (nur mit Sandbox) löscht in einer Kopie alles, was das neue Verzeichnis
  `saga/geheimnisse.py` als geheim führt (Föderations-Schlüssel, alle Tokens, Push-Abos, Zugänge, Geheimnisse in Einstellungen
  und Konten), leert die Ausgangskörbe, beendet alle Sitzungen und entfernt zuletzt die Marke – in einer Transaktion. Ein
  Wächter-Test (`tests/sandbox_db.py`) schlägt an, wenn eine Spalte oder ein Schlüssel mit Geheimnis-Namen nicht im
  Verzeichnis steht.
- **Einstellungen: Der Bereich „Saga“/„Assistentin“ heißt jetzt „Assistent“ (3681).** Navigation, Überschrift, Suche
  (findet auch „Assistentin“ und „Saga“) und alle Verweise („Einstellungen › Assistent“ im ⋯-Menü des Gesprächs, am
  Raumdisplay, im Widerruf-Hinweis, beim Admin, in Anleitung, API-Doku und Handbuch) in allen fünf Sprachen. Der Name der
  KI-Persona und die Gruppe „Saga“ links bleiben. Seiten: „Seiten-Editor“ und Hilfe: „Erste Schritte“ als Zeilen mit
  Titel und Beschreibung.
- **Einstellungen: Gedächtnis und Kalender nachgeschärft (3681).** Die Spalten erklären sich über ein kleines ⓘ je
  Spalte. Die Pflichtfelder sind zugeklappt wie die Glocken bei Mitteilungen („Pflicht beim Anlegen:
  Projekt, Art“, „Anpassen“), die Kurzfassung folgt jedem Schalter sofort; zwei schnelle Klicks speichern beide. Der
  Kalender-Schalter heißt sichtbar „Im Kalender anzeigen“ und nennt im zugänglichen Namen den Kalender.
- **Einstellungen: Assistent, Gedächtnis, Seiten, Kalender, Lesezeichen, Kontakte und Hilfe im neuen Muster (3681,
  Scheibe 3).** Karten mit Zeilen und Schaltern statt Haken und loser Formulare; Schalter und Auswahlen speichern wie bisher
  sofort. Assistent: Einwilligung als Zeile mit Etikett („Erteilt“, „Widerrufen“ …), „Was … lesen darf“ als Schalter,
  „Meine Daten“ als Karte (Export, Widerrufen, Alles löschen mit Rückfrage). Gedächtnis: Spalten mit Etikett („gefunden“,
  „fehlt“, „falscher Typ“), Pflichtfelder als Schalter. Seiten: Erklärtexte hinter „Mehr dazu“.
  Kalender: je Konto eine Karte; Anzeigen, Farbe und Name der Kalender gehen jetzt über den Speicherbalken (statt „Auswahl
  speichern“), Schließen mit Ungespeichertem fragt nach. Kontakte: Liste, Detail und Formular als Karten, die
  Landesvorwahl speichert über den Speicherbalken (Enter wie bisher). Lesezeichen und Hilfe („Diagnose senden“) als Karten.
  Die Suche der Einstellungen findet auch über den Satz einer Zeile („QR“) und „Zugriff von außen“; Mein Backup schickt
  eine gerade geänderte Uhrzeit oder Anzahl auch beim Verlassen der Seite; es: Schritt „Hecho“ statt „Hecha“.
- **Einstellungen: Apps & Geräte, Verbundene Dienste, API & Zugriffe und Mein Backup im neuen Muster (3681, Scheibe 2).**
  Apps & Geräte: Karte „Neue App anmelden“ (QR-Code zeigen), Geräteliste mit Etiketten „Dieses Gerät“ und „Lange nicht
  benutzt“, „Weitere Schlüssel“ als Karte; Abmelden und Widerrufen fragen wie bisher nach. Verbundene Dienste: Immich,
  BookOrbit und Nextcloud als Karten im Zweierraster mit Status als Etikett, Hinweis „braucht dich“ bei abgelaufener
  Anmeldung und Zeilen „Zugriff von außen“. API & Zugriffe: je Bereich „Kein Zugriff | Lesen | Lesen & Schreiben“, Schalter für
  Webhooks, MCP, Gedächtnis; Tokens, Webhooks und Verbundene Apps als Zeilen. Mein Backup: Statuskarte und drei Schritte
  (Ziel, Schlüssel, Zeitplan); jede Einstellung speichert sofort und sendet nur sich selbst. Namen von Geräten, Tokens
  und Diensten erscheinen nur als Text. Verweise auf Einstellungsseiten („API“, „Konto“) nennen jetzt die richtigen Namen.
- **Einstellungen: Profil, Darstellung & Sprache, Sicherheit und Mitteilungen im neuen Muster (3681).** Karten mit Zeilen
  statt langer Formulare. Profil: Karten „Profilbild“, „Name & Kontakt“ und „Sichtbarkeit“ (Anzeigename, E-Mail und
  öffentlicher Name über einen Speicherbalken mit Verwerfen; Schalter wirken sofort). Darstellung: Farbschema als drei
  Vorschaubilder (Automatisch, Hell, Dunkel). Sicherheit: Statuskarte in Worten, dann Anmelden (Passwort, Passkeys) und
  Zweiter Faktor. Mitteilungen: Wohin? · Worüber? · Wann? · Von Saga? · Erreichbarkeit; die Mitteilungen der Assistentin
  wandern aus „Assistentin“ hierher. Lange Erklärungen stehen unverändert hinter „Mehr dazu“. Rahmen: Der Fokusring
  um den Seitentitel erscheint nur bei Tastaturbedienung, „HKSettings.close()“ und Neuladen hinterlassen keinen
  zusätzlichen Verlaufseintrag, und unter 1100 px stehen die Sprungmarken unter dem Titel. Geräte in Mitteilungen mit Symbol-Kachel statt Emoji, die Glocken-Schalter in einer zugeklappten Zeile mit Kurzfassung, der
  öffentliche Name als eine Zeile („Festlegen …“/„Ändern …“) und der Name eines neuen Passkeys erst nach dem Klick. Der Speicherbalken sitzt bündig
  am unteren Rand. Nicht gebaut: die
  Karte „Sitzungen“ aus dem Entwurf (es gibt noch keine Funktion „überall abmelden“ für Benutzer).
- **Gedächtnis einrichten mit einem Klick (3722).** Einstellungen › Gedächtnis zeigt, solange nichts gebunden ist, die Karte „Gedächtnis einrichten“: Ein Klick legt die Datenbank „Gedächtnis“ (alle Spalten, Auswahl-Optionen ab Werk), die Seite „Ich-Kern“ (neutrales Gerüst) an und bindet beide – in einem Zug, ganz oder gar nicht, je Konto genau einmal (`POST /api/account/memory/setup`, 409 `already_bound` bei gebundenem Konto; kein MCP-Werkzeug). Danach erklärt ein Hinweis in zwei Schritten den Zugang (Bereich „Gedächtnis“) und das Verbinden des Assistenten. Titel in der Sprache des Kontos, Spaltennamen bleiben deutsch. Neue Herkunft „Assistent“ (gleichwertig zu „Marin“, Standard bei `remember`, wenn die Spalte „Marin“ nicht hat); vorhandene Datenbanken verhalten sich wie vorher. Handbuch B18 Abschnitt 6.
- **Gedächtnis: Nickerchen cleverer ablegen (3730).** `nap` scheitert nicht mehr an Längen: Ist ein Faden, der Gedanke, der Ort, die Stimmung oder ein Moment zu lang oder gibt es mehr als 5 Fäden/Momente, speichert Saga trotzdem. Das Lesezeichen („Inhalt“, das einzige, was `wake` lädt) bleibt in den Grenzen, an einer Wortgrenze gekürzt und mit „…“ markiert; der volle Text steht wörtlich (nicht als Markdown gelesen) im Seiteninhalt der Zeile unter „Vollständige Fassung der gekürzten Angaben“, und die Antwort nennt alle gekürzten Felder auf einmal (`gekuerzt`). Auch bei Überschreitung der Gesamtgrenze (1 200 Zeichen/10 Zeilen, mit Momenten 2 000) kürzt `nap` in fester Reihenfolge (Fäden, Momente, Ort, Gedanke, Stimmung) statt abzulehnen. Neuer Parameter `details` (Markdown, Seiteninhalt wie bei `remember`); `wake` zeigt beim neuesten Schnappschuss mit Seiteninhalt nur den Hinweis „mehr mit get_page(id)“. Echte Fehler bleiben 400 (fehlende Pflichtangabe, Zahl außerhalb, unlesbare `momente`, `details` zu lang). Ein Nickerchen innerhalb der Grenzen ist byteweise wie vorher. Die Verdichtung liest nur das Lesezeichen; der Seiteninhalt bleibt an der archivierten Zeile. Nach dem Rollout den Saga-Connector neu verbinden, damit Claude die neue Beschreibung von `nap` sieht. [docs/MEMORY.md](docs/MEMORY.md) §11.
- **„Heute“ als Regal (3683):** Oben rechts auf „Heute“ wählst du zwischen **Klassisch** (unverändert, Voreinstellung)
  und **Regal**: Begrüßung in Serifenschrift mit einem Satz zum Tag aus festen Bausteinen (Wetter, gestörte Dienste,
  Termine, Aufgaben; ohne KI), ein Fenster mit Tageszeit und Wetter (Ort wie der Wetter-Baustein, Wetter nur mit
  eingeschalteten Wetterdaten), Dienste und Lesezeichen als Bücher (Favoriten mit Lesebändchen, gestörter Dienst
  kippt mit Schild, Farbe stabil je Dienst), auf dem Tisch die zuletzt geöffneten Seiten, ein Zettel „Heute fällig“
  und mit Immich ein Foto von heute vor einem Jahr. Wahl je Konto (`GET/PUT /api/account/today`), Umschalten ohne
  Neuladen, Tasten `1`–`9` und Schnellaktionen in beiden Ansichten gleich. Neu: `GET /api/today/weather`,
  `GET /api/immich/year-ago`. Schrift Fraunces (OFL) liegt jetzt auch unter `static/fonts`. Handbuch B02.
- **Einstellungen als eigene Seite (3680, UI-Rework 1/5):** Die Einstellungen füllen jetzt das ganze Fenster: oben
  „← Zurück zu Saga“, der Titel und ein Suchfeld (Taste `/`, Pfeile, Enter, Esc) über Bereichs- und Einstellungsnamen,
  links die Bereiche in den Gruppen Konto, Saga, Arbeitsbereich, Geräte & Verbindungen sowie Daten & Hilfe, in der Mitte
  der Bereich (bis 740 px breit), rechts „Auf dieser Seite“ mit den Abschnitten. Neue Sammelseiten: „Darstellung &
  Sprache“ (aus „Profil & Sprache“ herausgelöst, der Rest heißt „Profil“), „Verbundene Dienste“ (Immich, BookOrbit,
  Nextcloud als Karten mit Etikett „Verbunden“, „Nicht verbunden“ bzw. „Anmeldung abgelaufen“) und „API & Zugriffe“ (API,
  verbundene Apps). Keine neue Adresse: Die Seite bekommt einen eigenen Verlaufseintrag mit `?settings=<bereich>`, der
  Zurück-Knopf des Browsers schließt sie, Neuladen öffnet denselben Bereich. Alle alten Einstiege bleiben gültig
  (`HKSettings.open(<alter Schlüssel>)`, `?settings=`, `#hk-tab-…`, `#hk-pane-…`, `saga://settings/<bereich>`); ein
  alter Schlüssel öffnet die Sammelseite und springt zum Abschnitt. Neue Schlüssel `appearance`, `services`, `access`.
  Unter 760 px wie bisher erst die Liste, dann der Bereich. Bausteine (Karte, Zeile, Etikett, Fußzeile, Speicherbalken)
  in `static/settings-page.css` für die nächsten Schritte. Solange die Einstellungen offen sind, lösen Einbuchstaben-
  Kürzel der Seite dahinter (z. B. `N`) nichts mehr aus.
- **Raumdisplays neu geordnet (3682, UI-Rework 3/5):** Einstellungen › Raumdisplays zeigt zuerst eine Karte je Gerät mit
  Raum, Zustand und der Zeile „Darf: …“ (z. B. „2 Listen“, „3 Geräte zuhause“; ohne Freigaben „Darf noch nichts“, dann ist
  „Einrichten“ der Hauptknopf). Sperren, Entsperren und Entkoppeln (mit Rückfrage) gehen mit einem Klick direkt auf der
  Karte, „Display koppeln“ steht oben rechts. Was nur einmal gilt, liegt unter „Gilt für alle Displays“: Sprachassistent,
  Stimme (der ElevenLabs-Schlüssel steht nur noch dort, nicht mehr bei jedem Display), Home Assistant und „Was passiert mit
  dem Gesagten?“ (Wortlaut unverändert). „Einrichten“ öffnet die Seite des Displays mit Brotkrumen und den Reitern
  Freigaben, Assistent & Sprache, Layout und Name & Raum (Echo-Dot: kein Layout, dafür „Echo“). Schalter und Auswahlfelder
  speichern sofort, Textfelder, Freigaben, Home-Assistant-Einträge und Layout sammelt ein Speicherbalken (mit „Verwerfen“
  und Rückfrage beim Verlassen). Keine Server-Änderung; die Schnittstellen `/api/settings/raum` und `/api/settings/echo`
  bleiben, neue Geräte dürfen weiter zuerst nichts. Eigene Stile in `static/raumdisplay-settings.css`.
- **Raumdisplay als Anruf-Gerät, Vorarbeit (3490):** Der Server kennt jetzt die Anruf-Identität eines Raumdisplays: eigene
  Schlüssel (nie ein Chat-Gerät), Bestätigung durch ein Chat-Gerät des Besitzers (Zertifikat mit dem Identitätsschlüssel),
  Schema 58 (nur neue Tabellen). Routen `/api/raum/v1/anruf/{schluessel,bestaetigung/<bid>}` und
  `/api/settings/raum/anruf/bestaetigung/<bid>`, Aufräumen bei Entkoppeln und Konto löschen, Testvektoren
  `tests/vectors/raum_anruf.json`. Noch keine Anrufe; ältere Displays und Apps merken nichts. Die Seite `/raum/anruf`
  (QR-Code des Displays) bestätigt das Display mit den Chat-Schlüsseln dieses Browsers; das Geheimnis steht nur im
  Adress-Fragment und verlässt den Browser nie. Einstellungen › Raumdisplays zeigt „Für Anrufe bestätigt“, „Bestätigung offen“
  bzw. „Konto-Schlüssel geändert – neu bestätigen“. Ein neu gestartetes Display holt eine schon erteilte Bestätigung noch ab.
  `POST /api/raum/v1/hallo` meldet zusätzlich `uid` (Konto-Kennung, für Tag und Zertifikat des Displays; ältere Displays
  ignorieren das Feld). Die Seite `/raum/anruf` leitet nie mit 303 weiter, damit das Geheimnis nicht auf die Zielseite wandert.
  Test: `tests/raumdisplay_anruf.py`, `tests/browser_raum_anruf.py`.
- **Saga als Web-App installieren (3496):** Chromium, Brave und Edge bieten „Saga installieren“ jetzt auf allen Seiten an.
  Ursache: `/notes`, `/chats` und `/security` verlinkten das Manifest nicht (Chromium meldete dort `no-manifest`);
  Heute, Dashboard und Anmeldung waren schon installierbar. Neu im Benutzermenü: **„Als App installieren“** – nur sichtbar,
  wenn der Browser das Installieren anbietet (Ereignis `beforeinstallprompt`), nicht mehr nach der Installation, nicht in
  der installierten App und nicht in Hüllen oder Einbettungen. Firefox und Safari haben dafür keinen Eintrag. Der
  Kurzname unter dem Symbol (`short_name`) ist „Saga“, solange der Titel der Instanz „Saga“ enthält; bei einem eigenen
  Titel (z. B. „Notizen“) der Titel, auf 12 Zeichen gekürzt. `name` bleibt der Titel; die App-Identität (kein `id`),
  Teilen-Ziel und Service Worker sind unverändert. Tests: `tests/pwa_manifest.py`, `tests/browser_pwa_installieren.js`.
- **Suche nach Seiten-ID (3158):** `id:3156` (und `#3156`) findet genau die Seite bzw. den Datenbank-Eintrag mit dieser ID,
  keine Volltextsuche nach der Zahl. Gilt mit denselben Rechten wie das Öffnen der Seite: fremde, gelöschte und nicht
  vorhandene IDs ergeben dieselbe leere Antwort; eigene archivierte Seiten kommen in `/api/notes/search` mit `archived: true` (Web: „Archiviert“).
  Ein Weg für Web-Suche, Schnellsuche, Apps (`/api/notes/search`), `/api/v1/search` und `search_pages`. Bei `#<zahl>` folgen
  danach die gewohnten Texttreffer. Test: `tests/suche_id.py`.
- **Raumdisplay: Tonfall bis 2000 Zeichen, mehrzeilig (3187):** Der Tonfall des Assistenten (Display und Echo) darf jetzt
  2000 statt 200 Zeichen lang sein, mit Zeilenumbrüchen und Absätzen (höchstens zwei Leerzeilen am Stück; Steuerzeichen
  fallen weg). Die Einstellungen zeigen ein größeres Feld mit Zähler („412 / 2000“), einem Beispiel und dem Hinweis, dass
  ein langer Tonfall jede Anfrage etwas teurer macht (bis zu rund 600 Tokens je Runde, nach dem Cache-Punkt; bei Folgefragen im selben Gespräch mehrfach, weil der Verlauf die früheren Kontexte enthält). Der Tonfall
  bleibt Daten im Kontext-Rahmen und nachrangig zu den festen Regeln; Rahmenmarken darin sind maskiert. Bestehende Werte
  bleiben unverändert, die Grenze steht weiter in `grenzen.tonfall`.
- **Raumdisplay/Echo: Hörfehler auf der Einkaufsliste abfangen (3109):** Der Listen-Schnellweg trägt nur noch Wörter
  ohne KI ein, die er kennt: aus einer mitgelieferten Wortliste gängiger Einkaufs- und Haushaltswörter (de, en;
  `saga/data/einkauf_woerter.txt`, Komposita wie „Geschirrspülmittel“ über bekannte Wortglieder, Plurale, Mengen) oder
  weil sie schon in dieser Liste stehen (offen, abgehakt, bei Checklisten-Seiten auch in der Ablage). Ein unbekanntes
  Wort wie „Spürmittel“ geht mit dem ganzen Satz an die KI, die laut System-Prompt mit Hörfehlern rechnet und das
  plausibelste Wort einträgt („Spülmittel steht jetzt drauf“) oder nachfragt. Ist die KI nicht erreichbar (aus, kein
  Schlüssel, Kontingent leer), bleibt es beim Eintragen wie bisher. Läuft die Spracherkennung über Saga (Display mit
  „Spracherkennung über Saga“, Echo-Dots), bekommt der Whisper-Dienst gängige Einkaufswörter und – nur im eigenen Netz –
  die Einträge der freigegebenen Listen dieses Geräts als Hinweis (`prompt`, höchstens 400 Zeichen; de/en); gibt der
  Dienst bei Stille nur den Hinweis zurück, gilt der Text als leer.
- **Gedächtnis-Archiv: Chats aus claude.ai (2675, Stufe 1b).** `tools/claude-code/saga_archiv.py claude-export` liest
  den claude.ai-Datenexport (ZIP, Ordner oder `conversations.json`) und lädt die Chats im Kanal `chat` hoch (Pfad zum
  neuesten Blatt bei Verzweigungen, ohne Gedankengänge, Anhänge nur als Vermerk mit Name und Größe, Echo-Sperre auch für
  MCP-Namen ohne `mcp__` und die Chat-Suche). Nachimport mit Auswahl: `--liste` schreibt eine lokale Liste (600) zum
  Entscheiden, die Auswahl-Datei hält je Chat `rein`, `sensibel` oder `weg` fest; Chats ohne Entscheidung werden nicht
  hochgeladen. Neue Sitzungsmarke `sitzung_sensibel` (Migration 60): markierte Sitzungen kommen bei `recall` mit
  `archiv: auto` nie, nur mit `immer` und beim Lesen; ein Upload setzt sie nur, zurück nur über
  `POST /api/v1/memory/archiv/markieren` bzw. das neue MCP-Werkzeug `archiv_markieren`. Das Stück-Feld `sensibel`
  (geschwärzt) bleibt unverändert. Vor dem ersten `sensibel`-Upload prüft der Client, ob der Server die Marke kennt
  (Migration 60), und prüft jede Antwort; sonst bricht er laut ab (Exit 1, `ServerZuAlt`), statt still ohne Marke
  hochzuladen. Eine markierte Sitzung, die durch Löschen eines Zeitraums leer wird, bleibt samt Marke stehen; markierte
  Stücke belegen keine Plätze in der Vektor-Vorauswahl. `--liste`/`--trocken` zählen `ohne_text` und
  `sender_unbekannt`. docs/MEMORY.md 15.7, docs/CLAUDE-CODE-HOOKS.md 7.1.
- **Gedächtnis-Archiv, Stufe 1 (2675):** frühere Sitzungen als gefilterte Rohprotokolle, leise Schicht unter den
  Erinnerungen (docs/MEMORY.md 15). Je Konto aus, bis `PUT /api/account/memory {"archiv": true}`. Ablegen über
  `POST /api/v1/memory/archiv` (nur Schlüssel mit Bereich `memory` ohne Seitenbeschränkung; Geheimnisse werden im Client
  und verbindlich im Server geschwärzt, lange Ausgaben gekürzt), Client für Claude Code `tools/claude-code/saga_archiv.py`
  (ohne Gedankengänge und Sub-Agenten; Hook nur als Beispiel in docs/CLAUDE-CODE-HOOKS.md 7). Eingebettet wird nur mit
  Endpunkt im Heimnetz (float16 + Bit-Vorauswahl). `recall` liefert Archiv-Treffer als eigenes Feld `archiv` (MCP Standard
  `auto` = nur wenn die Erinnerungen nichts Starkes haben; REST und Hooks Standard `nie`); `treffer`, `hinweis` und
  `kontext` bleiben byteweise gleich. `recall_used` nimmt `archiv: [...]`. Neue MCP-Werkzeuge `archiv_lesen`,
  `archiv_sitzungen`, `archiv_loeschen` (Standard Probelauf; Gelöschtes wird nicht wieder abgelegt, auch beim Löschen
  nach Projekt oder einzelner Sitzungen im Zeitraum). Bekannte Geheimnisse des Servers schwärzt der Filter nur für
  Admin-Konten (kein Orakel); Schreiben in Dateien mit Zugangsdaten behält nur den Pfad, Ausgaben von Passwort-Werkzeugen
  (`bw`, `pass`, `op`, `vault`, `sops` …) und aus Passwortdateien werden ersetzt, parallele Werkzeugaufrufe über `bezug`
  zugeordnet. Passwörter ohne Anführungszeichen werden bis zum Zeilenende geschwärzt (Passphrasen mit Leerzeichen), auch
  mehrzeilige Werte (YAML-Block, TOML), natürliche Sprache auch mit Wörtern dazwischen („Das Passwort für den NAS ist
  …“), PIN, WLAN-Schlüssel und Zugangsdaten, Befehlsargumente als Klasse (jede Passwort-Option, Werte in Anführungszeichen
  ganz); `PASS: …` bleibt nur in Go-Testausgaben; der Filter läuft linear (Blöcke über 20 000 bzw. 100 000 Zeichen lehnt der Server
  mit 400 ab; der Client misst wie gesendet in UTF-8, begrenzt Blöcke und Bytes je Paar und überspringt ein abgelehntes
  Paar, statt die Datei dauerhaft scheitern zu lassen – Stapel halbieren, bei 429 einmal `Retry-After` abwarten). Gelöschte Paare kommen auch über eine fortgesetzte Sitzung nicht
  wieder. Migration 57 legt nur neue
  Tabellen an.
- **Testumgebung: Gesamtlauf auf mehreren Slots (3354):** `tools/testumgebung/gesamt.sh <liste>` arbeitet eine Reihenliste auf `UMG_PARALLEL` Slots ab (Standard 6; gemessen auf saga-test: 109 Reihen in 13 statt 36 Minuten bei 13 % CPU, kein Swap, keine zusätzlichen Wackler). Ein belegter Slot wird nie angefasst, Exit-Code 0 nur ohne rote Reihen.
- **Alltagstester für Raumgeräte (3345):** `tests/alltag_raum.py` schickt natürliche deutsche Sätze (Fallkatalog
  `tests/alltag/faelle.yaml`: 33 Fälle von Musik bis Smalltalk mit je 15–30 festen Varianten mit „äh“, Füllwörtern und
  Whisper-Fehlern, dazu 6 Folgefragen in mehreren Runden) an Echo-Dot und Raumdisplay (Attrappe für Home Assistant und Music
  Assistant) und bewertet nach festen Regeln, welche Aktion wirklich ausgelöst wurde (Dienstaufrufe, gespieltes Medium, Timer,
  Design, Liste, lesendes Werkzeug, Rückfrage; auch Schalten vor der Übergabe an die KI und bei bekannten Lücken). Bericht als Markdown/JSON mit Trefferquote je Funktion, Fehlermustern und Beispielsätzen; bekannte Lücken
  (Wecker, Wetter) getrennt. `--schnell` (Teilmenge für jeden Push), `--voll` (nachts). Bisher nur Schnellweg ohne KI (in der
  Testumgebung gibt es keinen Modell-Schlüssel); Doku in `tests/alltag/README.md`.
- **„Licht an/aus“ ohne Raum schaltet im Raum des Geräts (3356):** Sagt man nur „Mach das Licht an“ oder „Licht aus“, schaltet der
  Schnellweg alle freigegebenen Lichter (light.*) dieses Displays bzw. Echo-Dots, deren Home-Assistant-Bereich genau dem Raum des
  Geräts entspricht, ohne Rückfrage und ohne KI. Mit genanntem Namen („Stehlampe an“) gilt wie bisher dieser. Gibt es im Raum kein
  freigegebenes Licht, hat das Gerät keinen Raum, sind die Bereiche unbekannt oder sind es mehr als drei Lichter, bleibt es beim
  bisherigen Verhalten. Tore und Rollos, gesperrte Domänen und die Regeln für Richtung und Verneinung sind unverändert.
  Darf eines der Lichter im Raum in dieser Richtung nicht geschaltet werden (nur „an“ freigegeben), schaltet der Raumweg nichts
  teilweise, sondern es gilt das bisherige Verhalten.
- **Lautstärke per Sprache auf einen Wert (3344):** „Lautstärke auf 40 Prozent“, „Lautstärke 40“, „Lautstärke auf Stufe 4“
  (Zahl bis 10 = Stufe mal 10 %), „mach leiser auf 30 %“ und Zahlwörter („vierzig Prozent“, „Stufe vier“) setzen die Lautstärke des
  spielenden Players ohne KI (Schnellweg, de und en; Werte über 100 werden begrenzt, nachts beim eigenen Lautsprecher auf den
  Deckel). Bisher kannte der Schnellweg nur lauter/leiser (Schritt), der KI-Weg hatte kein Werkzeug für einen absoluten Wert. Das
  Werkzeug `medien` bekommt `lautstaerke` mit `prozent`. Sätze wie „Stell einen Timer auf 40 Minuten“ bleiben unverändert.
- **HA-Freigaben: Tore, Türen und Fenster „sensibel, aber anhakbar“ (3289 Nachtrag):** Garagen-/Einfahrtstore und Türen
  (`cover` mit device_class garage, gate, door) sind nicht mehr fest gesperrt, aber nie Standard: Eine neue Freigabe
  hat keine Aktion, die Person hakt sie unter „Erweitert“ bewusst an (mit Hinweis, dass damit echte Türen, Tore und
  Fenster per Sprache oder Display bewegt werden). Der Server merkt die Freischaltung am Eintrag (`tor_ok`, nur durch den
  Haken, nie automatisch, nie durch Migration, nur für dieses Display) und prüft sie beim Speichern und bei jeder
  Aktion (Sprache, KI-Werkzeug, Knopf, Rückgängig, SagaHa). Fest gesperrt bleiben Schlösser, Alarm, Kameras, Skripte,
  Automationen, Szenen und Gruppen mit Tor sowie `cover` ohne Klasse mit Tor-Namen. Fenster sind sensibel (ohne Flag
  anhakbar), Lüftungsklappen normal. Keine neue Migration nötig. Lampen-An/Aus bleibt unter „Erweitert“ abwählbar.
- **HA-Freigaben: Tor-Namen ohne Geräteklasse und Tor-Zustände als Anzeige (3289, Abendlauf 08.12.):** Ein `cover` OHNE
  device_class (häufig bei Template-Covern), dessen Name nach Tor oder Tür klingt („Garagentor“, „Tor“, „Hoftor“, „Tür“,
  „Haustür“, auch Mehrzahl, Groß/Klein egal, auch „gate“, „garage“, „door“), ist jetzt wie mit Klasse „sensibel, aber
  anhakbar“ statt fest gesperrt: nie Standard, nur mit bewusstem Haken (`tor_ok`). „Tor“ zählt nur als Wortende oder
  eigenes Wort – Motor, Monitor, Torte, Sensor, Detektor, Ventilator bleiben normale Abdeckungen. Schloss, Alarm und
  Öffner im Namen, `lock`, Alarmanlagen und Kameras bleiben fest gesperrt, ebenso Abdeckungen mit normaler Klasse und
  Tor-Namen. Der Zustand eines Tors (offen/zu) ist als reine Anzeige ab Werk freigebbar, ohne Haken; die Aktion
  (öffnen/schließen) bleibt aus, bis sie bewusst angehakt ist. Gruppen mit einem Tor als Mitglied bleiben als Anzeige
  gesperrt. Keine Migration.
- **Echo-Dots: Controller-Sperre erfasst alle Adressen eines Hosts:** Die Sperre für Benutzer-Verbindungen (Kalender,
  Webhooks, Home Assistant …) zum Controller galt bisher nur für die eingetragene Schreibweise. Jetzt gelten Einträge
  in Normalform: Groß-/Kleinschreibung, kurze und lange IPv6-Schreibweise, `[v6]` mit oder ohne Port, Zonen-Index und
  IPv4-in-IPv6 (`::ffff:192.0.2.5` ist `192.0.2.5`) sind dieselbe Adresse. Ein Name (in der Liste oder als Adresse des
  Controllers) sperrt alle seine IPv4- und IPv6-Adressen; Saga löst ihn im Hintergrund auf (Cache 5 Minuten, bei DNS-Fehler
  bleibt der letzte Stand). Im Admin steht unter dem Feld, welche Adressen ein Name ergibt. Eine IP-Adresse deckt nur sich
  selbst ab: die zweite Adresse desselben Geräts zusätzlich eintragen. Ältere Einträge bleiben gültig.
- **Raumdisplay-KI: Notbremse nach Preis gewichtet (3260):** Die Monats-Notbremse „Tokens je Monat“ zählt Tokens eines
  teureren Modells als das Hauptmodell jetzt nach Preisverhältnis (Eingabe und Ausgabe getrennt, Preise in
  `saga/modellpreise.py`): beim Hauptmodell Haiku 5.5 zählt ein Opus-5.5-Token 40-fach, ein Sonnet-Token 20-fach. Billigere
  Modelle zählen nie weniger als 1. Ein unbekanntes Modell zählt mit dem Faktor des teuersten bekannten (Warnung im Log).
  Die echten Tokens bleiben unverändert in der Anzeige; der Mehrbetrag steht getrennt (Pool `raum_zuschlag`, keine
  Migration). Bisherige Zähler werden nicht umgerechnet; bis jetzt lief der Router ab Werk aus, es ändert sich also nur,
  was neu dazukommt. Hinweistext am Feld in Admin > KI.
- **Raumdisplay-KI: Notbremse schätzt Opus vorab, Cache nach Preis (3260):** Vor jeder Runde mit dem Modell für schwere
  Fragen schätzt Saga die Kosten (Prompt-Zeichen/3 plus `max_tokens`, gewichtet nach Preisverhältnis). Würde der Aufruf
  die Monatsgrenze überschreiten, antwortet das Hauptmodell weiter, ohne Fehlermeldung für die Person; vorher rutschte ein
  Aufruf über die Grenze. Cache-Treffer zählen jetzt 0,1-fach, geschriebener Cache 1,25-fach (Faktoren in
  `saga/modellpreise.py`); die echten Tokens in der Anzeige bleiben. Gilt nur für neue Aufrufe, der laufende Monat wird nicht
  umgerechnet.
- **Raumdisplay-KI: Notbremse schätzt die Antwortlänge aus echten Aufrufen (3260):** Die Vorab-Schätzung rechnet die
  Ausgabe nicht mehr pauschal mit `max_tokens`, sondern mit dem 90. Perzentil der Ausgabe-Tokens der letzten 100 Aufrufe
  desselben Modells (nie mehr als `max_tokens`). Bis 10 Aufrufe vorliegen, gilt die Hälfte von `max_tokens`. Die Bremse
  greift damit nicht mehr 0,2 bis 0,4 Mio. Tokens vor der Grenze. Die Zahlen gelten für den ganzen Server (wie die
  Notbremse), stehen ohne Konten und Inhalte in der Einstellungszeile `raum_ki_aus` und überstehen einen Neustart; keine
  Migration.
- **Gedächtnis: Nickerchen mit „Momenten“ (3159):** `nap` nimmt optional bis zu 5 `momente` (Text bis 160 Zeichen, Gefühlston
  `valenz` −1…1, `erregung` 0…1 optional) – schöne und schwere im selben Feld. `wake` zeigt die Momente des neuesten
  Schnappschusses (schwere zuerst) und die der 3 davor mit Datum. Ohne Momente antwortet `nap` bei deutlich emotionaler Runde (Erregung ≥ 0,4 oder Valenz ≤ −0,5 oder ≥ 0,85; Schwellen
  `NAP_HINWEIS_*` in `saga/memory.py`) mit einem Tipp, kein Fehler; sonst und ohne Valenz/Erregung bleibt `nap` still. Alte Schnappschüsse bleiben lesbar. Der MCP-Connector muss neu verbunden werden (`/mcp`), damit das neue
  Feld ankommt.
- **Raumdisplay: Design per Sprache (3236):** „Aktiviere das Design Sayuri“ wechselt jetzt ohne KI das Design des
  Displays (bisher ging der Satz an die KI, die dafür kein Werkzeug hatte). „Nimm wieder das alte Design“ bzw.
  „Vorheriges Design“ stellt das zuletzt benutzte wieder her; Saga merkt es beim Display (`theme_vorher`), auch wenn auf
  der Einstellungsseite gewechselt wurde (ein gemeinsamer Speicherweg). Englische Displays verstehen „Activate the
  Sayuri theme“ und „previous theme“. Für alle anderen Formulierungen hat die KI das Werkzeug `display_einstellen`
  (heute nur `art: design`; weitere Arten wie Helligkeit können später dazukommen). Bestätigung kurz: „Design Sayuri ist
  an.“; ein unbekannter Name nennt die verfügbaren Designs. Nur dieses Display, nie gesperrte. Echo-Dots haben keinen
  Bildschirm: kein Werkzeug, der Satz bekommt „Das geht nur auf einem Display.“ (bisher wurde dort still ein Theme
  gespeichert). Die Antworten heißen jetzt „Design …“ statt „Das Theme …“.
- **Echo-Dots: Ersatzstimme Piper (3261):** Fällt ElevenLabs aus (kein Schlüssel, Grenze, Fehler), spricht Piper den Antworttext auf dem Server (Reihenfolge ElevenLabs → Piper → Fehlerton). Das Programm (piper-tts mit onnxruntime, schlank, rund 40 MB) ist im Image, die deutsche Stimme nicht: Admin → KI-Assistent → „Ersatzstimme Piper (lokal)" einschalten lädt sie einmal (feste Revision, sha256, Fortschritt und Fehler im Admin) ins Datenvolumen. Höchstens 2 Sätze gleichzeitig, Zeitgrenze 10 s. Lizenzen in der neuen Datei `NOTICE`: piper-tts und espeak-ng GPL-3.0 (mit der AGPL-3.0 kombinierbar), onnxruntime MIT, Stimme CC0 (Thorsten-Voice).
- **Raumdisplay-KI: schwere Fragen an ein stärkeres Modell (3260):** Neue Einstellung „Modell für schwere Fragen“ in
  Admin › Raumdisplay-KI (ab Werk leer = aus; Vorschlag `claude-opus-5-5`). Das vordere Modell (Haiku) bekommt das Werkzeug
  `schwere_frage`; ruft es das auf (mehrere Rechenschritte, Abwägen, längere Erklärungen), laufen die weiteren Runden
  derselben Anfrage mit dem stärkeren Modell (gleiche Nachrichten und Werkzeuge, effort medium). Tokens und Kontingent
  zählen wie bisher. Ein Echo sagt währenddessen „Moment, da denk ich kurz nach.“; das Display zeigt wie bisher sein
  Warten. Der Schnellweg fragt nie ein Modell.
- **Echo-Dots: Antwort ab dem ersten Satz (3260, Latenz):** Der Echo spricht, sobald die KI den ersten Satz geschrieben
  hat, statt auf die ganze Antwort zu warten. Saga gibt die Ton-Adresse dann sofort aus (TTS_END vor INTENT_END), holt
  den ersten Satz bei ElevenLabs und den Rest als zweiten Abschnitt, sobald die Antwort fertig ist (Zeichen-Zähler je
  Abschnitt). Der angefangene Satz vor einem Werkzeugaufruf wird nicht gesprochen. Bricht die KI mitten in der Antwort ab, folgt der
  übliche Fehlersatz als Abschluss; der Fehlerton kommt nur, wenn noch nichts gesprochen wurde. Ohne ElevenLabs spricht die
  Ersatzstimme Piper (3261) die Abschnitte. Das Display bleibt unverändert. In der Testumgebung (Feldtest-Zeiten) kommt der erste Ton etwa 0,4 s früher, bei längeren Antworten mehr.
- **Raumdisplay-KI: Messzeile je Modellrunde (3260, Latenz):** Jede Modellrunde läuft intern als Strom (gleiche Anfrage
  und Antwort) und schreibt eine Zeile `raum_ki: Display N Runde K …` mit Dauer, Zeit bis zum ersten Block und ersten Text,
  Tokens laut `usage` (ein, aus, Cache gelesen/geschrieben), HTTP-Versuchen samt Status (Wiederholung nach 429/5xx/529),
  `stop_reason`, Anzahl Denk-Blöcke und Zeichen Text. Nur Zahlen, nie Text. Damit lässt sich ein Ausreißer wie die 8,1 s
  vom Feldtest einer Ursache zuordnen.
- **Echo-Dots als Sprachassistent über den EchoMuse-Controller (3254–3259):** Saga verbindet sich mit einem
  EchoMuse-Controller (ab 2.27) im eigenen Netz und wird zum Sprachassistenten von Echo-Dots mit EchoMuse-Firmware. Der
  Admin trägt unter Einstellungen > KI > „Echo-Dots“ Adresse und ein Controller-Konto mit Admin-Rechten ein (Passwort
  verschlüsselt, nie angezeigt, nie im Log; http nur ins eigene Netz, aufgelöste Adresse wird gemerkt). Personen, die
  Raumdisplays koppeln dürfen, geben wartende Echos unter Einstellungen > Raumdisplays frei (oder übernehmen schon beim
  Controller freigegebene). Ein Echo ist dann ein Raumgerät des Kontos (`art` echo) mit Freigaben, Assistent, Sperre und
  Kontingent wie ein Display; dazu Lautstärke, Aktivierungswort, Schwelle, Weckton, Ducking und Sendspin beim Controller,
  Kopplung bestätigen, Umbenennen (Label beim Controller) und Entfernen (auch beim Controller). Sprache: Saga hält je
  freigegebenem Echo die ESPHome-Sprachverbindung (eigener Klartext-Codec `saga/echo_proto.py`, keine neue Abhängigkeit),
  nimmt die Runde an, schickt sie an die eingerichtete Spracherkennung und die Raumdisplay-KI und liefert die Antwort als
  einmalige WAV-Adresse (60 s, ElevenLabs mit dem Stimm-Schlüssel, sonst ein kurzer Hinweiston). Zugang wird je Runde
  geprüft (Sperre, MFA, Spracherkennung aus). Timer hält Saga (überstehen Neustarts, höchstens drei je Echo, klingeln nach
  einer Trennung nach); die KI bekommt für Echos zusätzlich `timer_liste` und `timer_stopp`. Neue Migration: Spalte
  `raum_device.art`, Tabellen `echo_geraet` und `echo_timer` (nur Zusätze). „Wo bist du?“ (Echo aufleuchten lassen) kommt mit
  EchoMuse 2.28. Tests: `tests/echo_proto.py`, `tests/echo.py` (gegen die Attrappe `tests/fakeechomuse.py`),
  `tests/browser_echo.py`.
- **Echo-Dots, Nacharbeiten:** Eine interne Controller-Adresse braucht jetzt dieselbe Freigabe wie Kalender, Immich und
  Home Assistant (Admin > Allgemein > „Freigegebene interne Hosts“: Host oder `host:port` der Adresse, oder „Interne
  Adressen für alle erlauben“) – beim Speichern, beim Test und bei jeder Verbindung (Verwaltung, Ereignisse und die
  Sprachports des Controllers; die Freigabe der Adresse gilt für dessen Sprachports mit). Übergang: Eine schon gespeicherte
  Controller-Adresse ohne Freigabe trägt Saga beim ersten Start einmal als `host:port` ein (Logzeile `echo: Controller-Adresse
  … eingetragen`), der Echo fällt also nicht aus. `websockets>=15` steht jetzt ausdrücklich in `requirements.txt` (kam
  bisher nur über `uvicorn[standard]`).
  Sprachrunden eines Echos zählen jetzt bei derselben Bremse wie die Anfragen eines Displays (10 je Minute, 120 je Stunde
  und Gerät); darüber gibt es den Hinweiston statt einer Antwort.
  „Timer stopp“, „Stopp den Timer (für Nudeln)“, „Brich alle Timer ab“ und ähnliche Sätze stoppen die Timer eines Echos
  jetzt ohne KI (Schnellweg, nur Deutsch; mehrere laufende ohne Namen fragt weiter die KI). Ein klingelnder Timer lässt sich
  am Echo wie bisher mit der Aktionstaste oder dem Weckwort und einem beliebigen Wort abstellen (das macht der Controller).
  Für Feldtests schreibt Saga je Sprachrunde eine Messzeile (`echo-sprache: … zeiten audio_ende= stt= ki= ton_url=`) und je
  Abruf des Antwort-Tons eine (`echo-ton: … abruf_ms= erstes_byte_ms=`), nur Millisekunden.
  Die Sprache einer Sprachrunde hängt nicht mehr davon ab, wie die Verbindung zum Echo entstand: Konto-Sprache, sonst
  Server-Standard, sonst die zuletzt gesehene Sprache der Weboberfläche (vorher konnte ein Konto mit „automatisch“ englische
  Runden bekommen).
  Admin > KI > Echo-Dots: Die Rückmeldung von „Speichern“ und „Verbindung testen“ steht jetzt im Echo-Formular selbst
  (vorher nur oben im Seitenkopf, außer Sicht), „Letzter Abgleich: Fehler“ nennt den Grund.
  „Verbindung testen“ mit einem Controller-Konto ohne Admin-Rolle warnt jetzt deutlich (Freigeben, Kopplung und Einstellungen
  gehen damit nicht) statt grün „Verbunden“ zu melden.
  „Speichern“ prüft die Verbindung gleich mit (falsches Passwort = gespeichert, aber mit Warnung und Grund), die Meldung zählt
  in ganzen Sätzen („1 Echo“, „2 Echos … warten auf Freigabe“), und oben im KI-Tab gibt es Sprungmarken zu den Bereichen.
- **Echo-Dots: eigene Freigabe für den Controller:** Die Controller-Adresse hat jetzt eine eigene Liste (Admin > KI-Assistent >
  Echo-Dots > „Freigegebene Controller-Adressen“, Host oder `host:port`, Einstellung `echo_hosts`). „Freigegebene interne
  Hosts“ und „Interne Adressen für alle erlauben“ geben den Controller nicht mehr frei. Umgekehrt dürfen Verbindungen der
  Benutzer (Kalender, Home Assistant und Music Assistant, Immich, Nextcloud, Webhooks und alles andere über netguard) nicht
  mehr zum Controller: API-Port und Sprachports auf seinen aufgelösten Adressen sind gesperrt, auch bei Freigabe und auch über
  einen anderen Namen, eine IPv4-in-IPv6-Schreibweise oder eine Weiterleitung. Andere Ports desselben Hosts bleiben frei
  (z. B. Home Assistant im selben Docker-Host). Fehlt beim Speichern der Eintrag, nennt das Formular ihn genau und behält die
  Eingaben. Übergang beim ersten Start: Eine gespeicherte interne Controller-Adresse kommt als `host:port` in die neue Liste,
  und genau dieser Eintrag verschwindet aus „Freigegebene interne Hosts“ (Logzeile `echo: Uebernahme Controller-Freigabe`).
  Andere Einträge bleiben, auch ein nackter Host. Tests: `tests/echo.py`, `tests/browser_echo.py`.
- **Raumdisplay: Bibliothek in der Player-Vollansicht, Server-Teil (3192):** Playlists, Alben, Künstler, Titel und Suche aus Music
  Assistant für den eigenen Lautsprecher des Displays (mit Music-Assistant-Spiegel), ausschließlich über Home Assistant
  (`media_player.browse_media`, `search_media`, `play_media`). Neue Endpunkte unter `/api/raum/v1/medien/{id}/bibliothek`
  (Ordner, Inhalt, `suche`, `spielen` mit `enqueue` play oder next, `bild`); `/zustand?kann=…,bibliothek` nennt je Player
  `bibliothek: true|false`. Das Display bekommt nur Kennungen: Abspielen, Aufklappen und Bilder gehen nur mit einer Kennung, die Saga
  diesem Display in den letzten 30 Minuten selbst geliefert hat (sonst 403 `raum_bibliothek_unbekannt`); die Konten sind getrennt.
  Die Wurzel zeigt nur die vier Ordner von Music Assistant und keine leeren (nie die `media-source://`-Apps von HA); Titel sind bei
  500 gekappt (`gekappt`, das Display zeigt „Suche nutzen“). Cover holt Saga selbst vom Music-Assistant-Rechner (kleine Ausnahme von
  „nur über HA“, nur für Bilder): nur Schema und Host der hinterlegten Music-Assistant-Adresse des Kontos, nur Pfad `/imageproxy`, ohne
  Token, ohne Weiterleitung, mit festgenagelter Adresse (netguard), nur Bilder bis 1 MiB, Zwischenspeicher; sonst Platzhalter. Neue
  Fehlercodes `raum_bibliothek_unbekannt` (403) und `raum_keine_bibliothek` (404). `AKTIONEN` bleibt unverändert (die drei HA-Aktionen
  sind fest im Code, nicht freigebbar). Neue Reihe `tests/raumdisplay_bibliothek.py`.
- **Raumdisplay: Cloud-Stimme mit Eleven v4 Turbo (3226):** Die ElevenLabs-Stimme des Displays nutzt das Modell `eleven_v4_turbo`
  statt `eleven_flash_v2_5`. Es klingt ausdrucksstärker und ist am selben Stream-Endpunkt mindestens so schnell (Messung: erster Ton
  0,32 s statt 0,46 s). Die Ausgabe bleibt PCM in der Rate der lokalen Stimme (22 050 Hz); 44,1 kHz lehnt ElevenLabs in kleineren
  Tarifen ab (`output_format_not_allowed`). Eine Modellauswahl in den Einstellungen folgt später.
- **Raumdisplay: Player-Karussell, Server-Teil (3191):** Jeder Eintrag in `medien` von `/zustand` trägt zusätzlich `eigen`
  (`true` genau beim eigenen Lautsprecher des Displays samt Music-Assistant-Spiegel, sonst `false`). Das Display stellt diesen
  Player vorne an und gibt ihm Vorrang; ältere Displays ignorieren das Feld. Einen letzten Titel im Leerlauf merkt sich Saga nicht,
  er kommt nur, wenn Home Assistant ihn dann noch meldet.
- **Raumdisplay: Fehler der Cloud-Stimme verständlich (3172b):** Kennt ElevenLabs die eingestellte Stimme nicht (404 `voice_not_found`),
  meldet Saga das sofort als eigenen Grund `stimme_unbekannt` statt als allgemeinen Anbieterfehler; die Logzeile `stimme: …` nennt zusätzlich
  Grund, Phase (`verbindung` = Aufbau nicht rechtzeitig, `kopf` = Fehler vor dem Ton – mit `anbieter_status` eine Fehlerantwort, ohne: keine
  Antwort in der Frist –, `ton` = Antwort ohne Ton) sowie Status und Code von ElevenLabs. Ein falscher Schlüssel (ElevenLabs: 400
  `invalid_api_key`) heißt jetzt `schluessel` statt `anbieter`. In den Einstellungen
  stehen letzter Erfolg und letzter Fehler mit Uhrzeit und verständlichem Text, dazu der Knopf **Stimme testen** (`POST
  /api/settings/raum/stimme/test`, spielt nichts ab).
- **Raumdisplay: ElevenLabs als wählbare Stimme, Server-Teil (3172):** Je Display lässt sich unter Einstellungen › Raumdisplays › Stimme
  zwischen „Lokal (Standard)“ und ElevenLabs (`eleven_v4_turbo`, siehe 3226) wählen, mit Hinweis, dass die Antworttexte dann an einen Cloud-Dienst in den
  USA gehen und Timer, Fehlersätze und „nicht verstanden“ weiter lokal gesprochen werden. Standard ist eine allgemeine Stimme aus der
  ElevenLabs-Bibliothek (leere Voice-ID = diese). API-Schlüssel (verschlüsselt, nie angezeigt), Voice-ID und Obergrenzen je Tag und Monat gelten je Konto (`user_kv`, keine
  Migration), dazu ein Zeichenzähler für heute und den Monat. Neu: `POST /api/raum/v1/stimme` (PCM satzweise, durchgereicht; 429 ohne Aufruf, wenn
  die Grenze erreicht wäre), `/zustand?kann=stimme` mit `stimme.anbieter`/`raten`, `GET/PUT /api/settings/raum/stimme` und `…/{id}/stimme`.
  Zeitgrenze und Rückfall auf die lokale Stimme entscheidet das Display. Die Logzeile `stimme: …` enthält weder Text noch Schlüssel.
- **Gedächtnis: Beziehung „ersetzt“, Beleg unter der Regel und Art „Ablauf“ (3123):** `remember` und `update_row` (für Einträge der
  Gedächtnis-Datenbank, Token mit Bereich `memory`) nehmen `ersetzt: [IDs]` (diese Erinnerung löst die genannten ab, auch teilweise)
  und `beleg_fuer: [IDs]` (eine Vorfall-Lehre bestätigt nur eine Regel). Gespeichert als gerichtete Kanten in der neuen Tabelle
  `mem_bezug` (Migration 53); bei `update_row` ist die Liste der neue Stand, `[]` entfernt. Archiviert oder gelöscht wird nichts.
  `recall` wertet Ersetztes mit `ersetzt_faktor` (Standard 0,6) und Belege mit `beleg_faktor` (0,7) ab und stellt den neuesten
  Nachfolger bzw. die Regel **davor** – aber nur, wenn die alte Erinnerung ohne den Abzug in der sichtbaren Trefferliste gestanden
  hätte (fällt sie erst durch den Abzug heraus, nimmt der Nachfolger ihren Platz), und nur, wenn der Nachfolger selbst zur Frage
  passt (`ersetzt_rel_min`, Standard = Relevanz-Schwelle der Suche; sonst gilt ein teilweiser Ersatz: kein Abzug, keine Einblendung –
  Abweichung vom Ticket, das den Nachfolger auch unter den Toren einblenden wollte; nur die Score-Tore werden umgangen, bei Belegen
  kommt die Regel immer). Gekürzt auf `limit` wird zuerst bei dem, was ohne Beziehungen nicht sichtbar wäre; am Treffer steht `ersetzt_durch: <id>` bzw. `beleg_fuer: <id>`, der Hook-Kontext nennt es. Ketten A ← B ← C: nur der
  neueste, Zyklen werden ignoriert. Fragen nach der Vergangenheit („früher“, „damals“, „ursprünglich“, „was war geplant“, ein Datum
  am oder vor dem Tag des Ersatzes; „TT.MM.“ ohne Jahr nach der Zeitform der Frage aufs nächstliegende passende Datum, Versionsnummern
  wie „2.6.“ oder „2.5.1“ zählen nicht) bekommen weder Abzug noch Voranstellung. Das persönliche Backup nimmt die Beziehungen mit
  (nur zwischen Seiten im Backup) und legt sie beim Einspielen auf den neuen Seiten wieder an. Die Art **„Ablauf“** (nur wenn die Option in der Datenbank schon da ist,
  Saga legt nichts an) altert nicht (`ablauf_frisch`) und bekommt bei einem Handlungssatz („Ich will jetzt auf main pushen“, „Prüfe mal
  …“, Deutsch und Englisch, feste Wortliste ohne Modell) einen Zuschlag `ablauf_bonus` (Standard 0,15; 0 = aus). Alle fünf Werte (mit `ersetzt_rel_min`)
  sind je Konto einstellbar (`memory.weights`, `recall_eval`-`gewichte`). Ohne Kanten und ohne Einträge der Art „Ablauf“ bleibt
  das Ranking bit-gleich. MCP: `update_row` und `remember` nennen die neuen Parameter (Werkzeugliste und Goldvorlage neu erzeugt).
  Vertrag: docs/MEMORY.md 4.6.
- **Raumdisplay: vollwertiger Player, Server-Teil (3128):** `/zustand` liefert je Player zusätzlich `kann` (Zurück, Weiter, Spulen, Zufall,
  Wiederholen, Lautstärke – nur, was `supported_features` erlaubt und auch durchgeht), `zufall`, `wiederholen`, `position_zeit`, den
  Nachtdeckel (`deckel`) und `als_naechstes` (Titel und Interpret aus der Music-Assistant-Warteschlange; mit HA 2026.11 nur der nächste
  Titel, ab 2026.12 die Liste). Neue Befehle der Kachel `spulen`, `zufall`, `wiederholen`, `lautstaerke` an den Music-Assistant-Spiegel;
  die Lautstärke wird nachts auf den Deckel gekappt (`gedeckelt: true`). Sprache: „Zeig den Player“, „Player schließen“, „Vollbild lassen“
  (auch en, es) als Display-Aktion. Einen Sprung zu einem Titel der Warteschlange gibt es nicht: Home Assistant bietet ihn in keiner
  Version.
- **Raumdisplay als eigener Lautsprecher über die Saga-Brücke, Server-Teil (3128, Teil von 3051 Schritt 3):** Music Assistant spielt über
  die Home-Assistant-Integration „saga“ auf einem Raumdisplay, ohne dass das Display (Gastnetz) mehr als Saga erreicht. Neuer
  API-Bereich `raum_medien` (Token-Anlage in „API & Integrationen“) mit `GET /api/v1/raum/displays` und
  `POST /api/v1/raum/displays/{id}/befehl` (play_media, play, pause, stop, volume_set, volume_mute); für das Display ein Long-Poll
  `GET /api/raum/v1/medien/befehle` (fortlaufende Nummern, Befehle verfallen nach 60 s), eine Zustandsmeldung und ein Stream-Proxy
  (`/api/raum/v1/medien/strom/{id}`): zufällige, an das Display gebundene, ablaufende Strom-ID, höchstens ein Strom je Display, nur
  Schema, Host und Port von Home Assistant oder der neuen, optionalen „Music-Assistant-Adresse“ (Einstellungen › Home Assistant),
  gepinnte Adressen (kein DNS-Rebinding), keine Weiterleitungen, nie das HA-Token, nur Audio, Zeit- und Byte-Grenzen, nichts davon im
  Log. Der eigene Lautsprecher eines Displays (HA-Attribut `saga_display`, dazu ein eindeutiger Music-Assistant-Zwilling) ist ohne
  Handgriff freigegeben und wird nie über Home Assistant geduckt (das Display senkt ihn lokal). Ruhezeit 22–7 Uhr: Lautstärke-Deckel
  0,25. Neue Migration 52 (Spalte `ma_url`).
- **Raumdisplay als Lautsprecher: Display-Player und Music-Assistant-Spiegel sind ein Gerät (3128):** Music Assistant spiegelt den
  Display-Player zurück nach Home Assistant (Plattform `music_assistant`). Saga erkennt den Spiegel am Attribut `saga_ma_spiegel` der
  Integration (ab 0.1.1) oder, ohne das, an genau einer Entität mit `mass_player_type` und `active_queue` gleich dem Display-Player
  (zwei Kandidaten, ein gesperrter, fremder oder auf ein anderes Display zeigender Spiegel: keiner). Beide sind **ein** Player: eine
  Kachel „Jetzt läuft“ (Titel, Cover, Position aus dem Spiegel; das Cover auch über `entity_picture_local`), keine Rückfrage „Küche oder
  Küche?“, der Raum ist der des Displays (auch ohne HA-Bereich und ohne Template). Weiter, Zurück, Pause, Play, Lauter und Leiser gehen an
  den Spiegel (die Warteschlange liegt bei Music Assistant), nie an den Strom des Displays; ohne Spiegel gehen Pause und Lautstärke an
  die eigene Entität, Weiter/Zurück gibt es dann nicht (klare Antwort, Knöpfe entfallen, nichts stoppt). Per Sprache „lauter“ in der
  Ruhezeit am Deckel: „Nachts ist bei 25 % Schluss.“ (de/en/es/ru/th). `tools/musik_trockenlauf.py` zeigt auch Medienbefehle (gewählter
  Player, HA-Dienst mit Daten, Nachtdeckel; nur lesend).
- **Raumdisplay: „Jetzt läuft“, Sprachsteuerung und Musik leiser beim Sprechen (3051):** Freigegebene Mediaplayer (Home Assistant)
  zeigt das Display als Karte mit Titel, Künstler bzw. Serie/Folge, App, Cover und Fortschritt, mit genau den Knöpfen, die der Player
  laut `supported_features` kann (Abspielen/Pause, Vor, Zurück, Lauter, Leiser). `/zustand?kann=ha,medien` liefert `medien`
  (ältere Displays bleiben unverändert), `POST /api/raum/v1/medien/{id}/befehl` (nur freigegebene Player dieses Displays, nur
  unterstützte Befehle, nie Ein/Aus) und `GET …/cover` (Saga holt `entity_picture` über die gepinnte Verbindung: nur relative Pfade
  auf dem eigenen HA, keine Weiterleitung, höchstens 1 MiB, Typ nach den Bytes). Per Sprache steuern „Pause“, „weiter“, „lauter“,
  „leiser“, „nächstes/vorheriges Lied“ (auch en/es, Schnellweg und Werkzeug `medien`) den Player, der gerade spielt, bei mehreren den
  im Raum (HA-Bereich), sonst kurze Rückfrage. **Ducking:** Beim Wake Word beruehrt Saga nur spielende, für das Display
  freigegebene Player im selben HA-Bereich (Raumname = Bereichsname, sonst nichts): mit Lautstärke auf 30 % und zurück, ohne
  `volume_level` (Apple TV) pausieren und fortsetzen – nur, wenn niemand selbst eingegriffen hat; Sicherheitsnetz 45 s, übersteht einen
  Neustart; zwei Schalter je Display (`GET/PUT /api/settings/raum/{id}/ducking` und `…/ducking_pause`). Ausdrücklich genannte Player
  („Pause im Wohnzimmer“) nimmt Saga auch ohne Bereich, wenn sie für dieses Display freigegeben sind. Stillschweigende Wahl: ein Player im Raum → sofort; einer woanders → Rückfrage „Meinst du den X?“ und erst auf „ja“ (30 s,
  nur dieses Display, Folgemodus); mehrere → „Welchen …?“; nichts → „Gerade läuft nichts.“. Während eines Duckings gelten „lauter/leiser/Pause/weiter“
  für die Musik von vorher (Merker entfällt); Fortsetzen nur bis 5 min, Lautstärke bis 1 h später; zwei Displays fassen einen Player nur einmal an;
  Ducking-Rückstellung vor dem Löschen des Kontos. Neue Reihen `tests/raumdisplay_medien.py` und `tests/raumdisplay_medien_ha.py` (gegen ein
  echtes Home Assistant mit der demo-Integration, `tools/testumgebung/ha_test.sh`).
- **Raumdisplay: Raum = Name, Sprache im Trockenlauf, `--ma` (3051):** Displays von vor 3056 haben nur einen Namen und keinen Raum;
  für alles, was den Raum fachlich braucht (Player im HA-Bereich des Displays, Musik leiser beim Sprechen, stilles „Pause“, Raumwahl
  bei „Spiel …“, Kontext an das Modell), gilt jetzt der Raum, sonst der Name (`raum.wirksamer_raum`; der frühere Standardname
  „Raumdisplay“ ist kein Raum; Anzeige und Kopplung unverändert). Der Trockenlauf `tools/musik_trockenlauf.py` antwortet in der Sprache
  des Displays bzw. Kontos (nicht mehr Englisch ohne Anfrage); der echte Sprachweg war schon richtig. Neu `--ma <config_entry_id>`
  bzw. `--ma media_player.<name>` (lesend per Template aufgelöst) und `--sprache`: Annahme für Konten ohne freigegebenen
  Music-Assistant-Player, zeigt Suche, Folgen und Reihenfolge, nur lesend.
- **Raumdisplay: „Spiel …“ über Home Assistant, Music Assistant und Navidrome, mit Hörspiel-Folgen (3051, Schritt 2):** „Spiel Queen“,
  „Spiel das Album X von Y“, „Spiel die Playlist X“, „Spiel das Lied X“, „Spiel (eine Folge von) X“, jeweils auch „im Wohnzimmer“
  bzw. „auf Bad Radio“ (de/en/es; klare Sätze über den Schnellweg, freie über das Werkzeug `spielen`). Gespielt wird nur auf
  Music-Assistant-Playern, die für dieses Display freigegeben sind (wie die Steuerung: als Anzeige oder Aktion), erreichbar sind und
  `PLAY_MEDIA` melden; ausdrücklich genannte Player gehen auch ohne HA-Bereich, nicht freigegebene nie („X ist hier nicht
  freigegeben.“); ohne Ortsangabe der Player im HA-Bereich des Displays, sonst kurze Rückfrage („Wo soll ich spielen: A oder B?“).
  Suche über `music_assistant.search`, Doppelte (`library://` und `opensubsonic--…://`) werden zusammengeführt, `library://` gewinnt;
  Rangfolge nach Namensgenauigkeit, genannter Art, dann Künstler, Album, Playlist, Titel. Kein Treffer: ehrliche Antwort, nichts
  gespielt. **Hörspiel-Folgen:** Ein Künstler, dessen Alben überwiegend (mindestens 3, mindestens 60 %) eine Nummer hinter einem
  gemeinsamen Namensanfang tragen, ist ein Folgen-Künstler (kein festes Wort, „1989“ oder „21“ allein zählt nicht); „Spiel (eine Folge
  von) X“ wählt eine zufällige Folge N, spielt ihre Titel in Albumreihenfolge (`shuffle_set` aus, nur wenn der Player es kann) und
  hängt bis zu 10 weitere Folgen in natürlicher Zahlenfolge an (nach 9 kommt 10; nach der letzten Folge geht es bei Folge 1 weiter, jede Folge höchstens einmal). Saga ruft in HA nur `search` und
  `get_library` (lesend), `play_media` (nur mit einer URI aus der Suche) und `shuffle_set` (nur „aus“). Neu: `tools/musik_trockenlauf.py`
  zeigt nur lesend, was gespielt würde (Ziel, URIs in Reihenfolge, Folgennummern) – ohne abzuspielen. Neue Reihe
  `tests/raumdisplay_musik.py` (HA-Attrappe mit Music-Assistant-Antworten), dazu in `tests/raumdisplay_medien_ha.py` die Templates gegen echtes HA.
- **Raumdisplays: Hinweis „Was passiert mit dem Gesagten?“ und eigener Anleitungsabschnitt (2969):** In den
  Einstellungen unter Raumdisplays steht aufklappbar, wohin Ton und Text gehen: Die Sprache wird auf dem Display erkannt;
  nur mit „Spracherkennung über Saga“ geht die Aufnahme an Saga und wird nur im Speicher verarbeitet. Der Text geht an
  Saga und, bei aktiver Raumdisplay-KI, mit dem laufenden Gespräch (endet nach 90 s Pause) und den Namen der Freigaben an
  Anthropic (Claude); einfache deutsche Sätze erledigt Saga selbst; gespeichert werden nur Listeneinträge und Aktionen. Die
  Anleitung fasst Koppeln, Freigaben, Home Assistant, Darstellung, Layout-Editor, Kontingent, Sperren und die Admin-Schalter
  in einem Abschnitt „Raumdisplays“ zusammen. Der Hinweis auf dem Display selbst folgt mit der App.
- **Raumdisplay: parallele Diktate für mehrere Räume (2992):** Bei der Spracherkennung über Saga hat jedes gekoppelte
  Display einen eigenen Platz, zusätzlich zum einen Platz für das Web-Diktat desselben Besitzers – zwei Displays in
  verschiedenen Räumen und Display plus Web-Diktat blockieren sich nicht mehr mit `busy`. Je Display weiter 1 gleichzeitig,
  je Besitzer höchstens 3 Display-Diktate gleichzeitig (`busy`). Unverändert: serverweit 2 (`full`, wegen der GPU-Last) sowie
  30 je Stunde und 120 je Tag, die je Besitzer für Web und alle Displays gemeinsam zählen.
- **Raumdisplay: Layout-Editor (3027, 3089):** Unter Einstellungen › Verbindungen › Raumdisplays › [Display] › Layout ordnet
  man den Ruhezustand in einem Raster aus 4 × 3 Feldern (Vorschau 3:2) an: Kacheln Uhr und Datum, Termine, Listen, Zuhause
  (Home Assistant), Timer und „Zuletzt gesagt“ rasten in festen Größen je Typ ein. Ziehen mit Maus oder am Handy nach langem
  Druck, ohne Ziehen per Auswahl und Pfeil-Knöpfen bzw. Pfeiltasten (Größe, Entfernen, „Standard wiederherstellen“).
  Gespeichert in `raum_device.einstellungen.layout` (keine Migration), streng geprüft (bekannte Typen, je Typ einmal, im
  Raster, keine Überlappung, erlaubte Größen; sonst 400 `raum_layout_ungueltig`). `/zustand` liefert `layout`; ohne
  gespeichertes oder mit ungültigem Layout gilt der Standard: links Uhr über Termine, rechts Liste über Zuhause (halbe
  Breite, alle 12 Felder belegt). Ältere Displays ignorieren das Feld. Saga-Widgets als Kacheln folgen später.
- **Raumdisplay: Zustand der Aktions-Knöpfe (3086):** `/zustand?kann=ha` liefert je Knopf zusätzlich `art` (Domäne),
  `zustand` (roher HA-Zustand, leer bei Szene u. ä.) und `erreichbar`, je Anzeige `art`; Saga liest dafür nur die Entität
  einer auf diesem Display freigegebenen Aktion, nur lesend, einmal je Entität und im Zwischenspeicher der Anzeigen (nach
  einer Aktion verworfen). `POST /api/raum/v1/ha/aktion` meldet `zustand_erwartet` (`on`/`off`/leer).
- **Raumdisplay: Home Assistant per Sprache und Knopf (2962):** „Mach das Licht in der Küche an“ schaltet eine freigegebene
  Aktion dieses Displays – eindeutige An/Aus-Sätze über den Schnellweg ohne Modell (auch ohne KI-Schlüssel), alles andere
  über die KI mit den Werkzeugen `ha_aktion` und `ha_anzeige`. Nie freie Dienstaufrufe: das Modell wählt nur den Namen einer
  Freigabe, im Kontext steht ihre Wirkung (einschalten, ausschalten …); gesperrte Domänen lehnen Sprach-Endpunkt und
  `raum_ha` beide ab, auch wenn sie von Hand in den Einstellungen stehen. Rückgängig (60 s), wenn die Gegen-Aktion
  (an ↔ aus, öffnen ↔ schließen) auf demselben Display freigegeben ist, sonst nur Bestätigung. Ehrliche Antworten:
  „Home Assistant antwortet nicht.“, „Das darf ich hier nicht schalten.“ `/zustand?kann=ha` liefert Knöpfe (`aktionen`) und
  Anzeigen (`ha_anzeigen`: Name, Zustand, Einheit – nie Token, Adresse oder Entität), `POST /api/raum/v1/ha/aktion` löst
  einen Knopf aus; ältere Displays ohne `kann` sehen beides wie bisher leer. Aus der Prüfung von 2961: Der Name einer
  eigenen Liste, die jemand mit Bearbeiten-Recht umbenennen kann, gilt für den Injection-Schutz als fremd (N1);
  „Aktion genannt“ vergleicht ganze Wörter (N2: „Bad“ nicht in „baden“). Aus der Prüfung von 2962: Nach gelesenen Daten
  muss auch die Richtung passen – sagt die Person „an“, schaltet eingeschleuster Text nicht „aus“ (Wortlisten des
  Schnellwegs: an/ein/aus/ab …, bei Rollläden auf/zu, hoch/runter, öffnen/schließen; Szenen wie bisher nur mit Nennung);
  fehlt die Admin-Freigabe des HA-Hosts, sagt das Display das („… bitte im Admin-Bereich den Host freigeben“) statt „Das
  darf ich hier nicht schalten.“, nach einer Adressänderung der Hinweis, den Token neu einzutragen; HA-Anfragen aus dem
  Sprach-Endpunkt laufen in der Frist der Anfrage (Antwort bleibt im Limit des Displays). Keine Migration.
- **Raumdisplay: Home Assistant im Benutzerkonto, HA-Freigaben je Display (2960):** Einstellungen › Raumdisplays ›
  „Home Assistant“: Adresse (beliebiger Port, ohne Pfad) und Token (nur schreibbar, mit Fernet verschlüsselt, nie in
  Antworten oder Logs, „Token löschen“), „Verbindung testen“ zeigt die HA-Version. Öffentliche Adressen nur mit https;
  interne nur mit Admin-Freigabe (Admin › Allgemein › Freigegebene interne Hosts, `host` oder `host:port`); http nur für
  private Adressen (RFC 1918, Loopback, Link-local, IPv6 ULA) mit einmaligem, quittierbarem Hinweis „unverschlüsselt“.
  Gehört der Token zu einem HA-Admin (geprüft über `POST /api/template`, das HA nur Admins erlaubt), erscheint einmal der
  Hinweis, für den Dauerbetrieb einen eigenen HA-Benutzer ohne Admin-Rechte anzulegen. Saga ruft nur feste Pfade auf,
  folgt keinen Weiterleitungen, begrenzt Größe und Zeit und verbindet nur mit den beim Speichern bzw. Testen geprüften
  Adressen (gegen DNS-Rebinding). Der Token folgt keiner Adressänderung (anderes Schema, anderer Host oder Port nur mit neuem
  Token); bei http auch keiner neuen IP desselben Namens: „Verbindung testen“ und Speichern melden dann „Die Adresse von
  Home Assistant hat sich geändert (alt → neu). Bitte den Token neu eintragen.“ und senden nichts, erst ein neuer Token
  pinnt neu (https wie bisher). „Verbindung testen“ überschreibt keine Adresse, die ein zweiter Tab gerade gespeichert hat. Je Display: benannte Aktionen und Anzeigen (`einstellungen.ha_aktionen`/`ha_anzeigen`,
  `ha_modus: "saga"`); freigebbar ist nur eine Positivliste von Domänen und Diensten, fest gesperrt sind u. a. Schlösser,
  Alarmanlagen, Kameras, Tore und Türen (nach device_class), Skripte, Automationen, Buttons, `group`, `homeassistant` und
  Neustart-Dienste sowie Szenen und Gruppen (Licht-, Cover-, Schalter-Gruppen …), die so etwas enthalten oder sich nicht
  prüfen lassen (rekursiv bis Tiefe 2) – beim Freigeben und beim Ausführen gegen den aktuellen Stand in HA. Ein
  Namensfilter (Tor, Tür, Schloss, Alarm …) ist nur ein zusätzliches Netz; harmlos benannte Schalter am Tor oder Helfer, die
  in HA eine Automation auslösen, erkennt Saga nicht – die eigentliche Grenze bleibt ein eigener HA-Benutzer (Ticket 15). Die Schnittstelle für den Sprach-Endpunkt (`raum_ha.SagaHa`) hängt Ticket 7 ein. Neue
  Tabelle `user_ha` (Migration 51), geht mit dem Konto.
- **Raumdisplay: Hinweise beim eigenen Anthropic-Schlüssel (3076):** Einstellungen › Raumdisplays › Sprachassistent rät
  einmal (abhakbar mit „Verstanden“, Quittung im Konto) zu einem eigenen Workspace nur für die Raumdisplays mit monatlichem
  Ausgabelimit, den Schlüssel nirgends sonst zu nutzen und zum Testen einen eigenen Test-Schlüssel anzulegen. Beim Speichern
  lehnt `PUT /api/settings/raum/ki/schluessel` Admin-Schlüssel und OAuth-Tokens mit 400 `raum_schluessel_falscher_typ`
  (`typ`: `admin`|`oauth`) ab; erwartet wird `sk-ant-api03-`. Ein anderes Präfix wird gespeichert, die Antwort trägt aber
  `warnung: "praefix_unbekannt"` (Anthropic kann neue Präfixe einführen). Neuer Endpunkt `POST /api/settings/raum/ki/hinweis`,
  `GET` liefert `hinweise: {praxis}`. Der Schlüssel erscheint weiter nie in Antwort, Meldung oder Log.
- **Raumdisplay: Verbrauch und Datum in der Saga-Sprache (3079):** Einstellungen › Raumdisplays › Sprachassistent zeigt Tokens und das
  Datum des Schlüssels nach der Saga-Sprache statt nach der Browser-Sprache („60.277“ statt „60,277“ bei deutscher Saga, englischem Browser).
- **Raumdisplay: Rezepte und Anleitungen bleiben als Karte stehen (3053):** Fragt man das Raumdisplay nach einem Rezept,
  einer Zutatenliste oder einer Anleitung in mehreren Schritten, legt die KI den vollen Inhalt mit dem neuen Werkzeug
  `nachlesen` als Karte `{art: "nachlesen", rezept, titel, zutaten, schritte, hinweis, texte}` in `karten`; gesprochen wird
  nur ein kurzer Satz (zu lang oder leer: „Ich zeige es dir auf dem Display an.“). Angeboten wird das Werkzeug nur, wenn
  das Display `"kann": ["nachlesen"]` mitschickt (saga-raum mit Kartenunterstützung); ältere Displays bekommen es nicht
  und verhalten sich wie bisher. Beschriftungen (Zutaten/Zubereitung bzw. Material/Schritte, Schließen) kommen übersetzt in
  der Sprache der Antwort mit. Eine Karte je Antwort, Längen begrenzt, mit `nachlesen` höchstens 3072 Ausgabe-Tokens;
  nach Ablehnung oder Abbruch keine Karte. Inhalt nie im Log oder in der Datenbank. Kurze Antworten, Timer und Schnellweg
  bleiben unverändert. Keine Migration.
- **Raumdisplay: Raum statt „Küche · Küche“ (3056):** Beim Koppeln (/raum/koppeln) und in Einstellungen › Raumdisplays ist nur
  der Raum Pflicht; „Eigener Name (optional)“ ist nur bei mehreren Displays im selben Raum nötig. Ein leerer Name wird der
  Raum, und folgt ihm, solange er nicht abweicht. Sind Name und Raum gleich (ohne Groß-/Kleinschreibung und Randleerzeichen),
  liefert Saga dem Display den Namen leer, es zeigt den Raum nur einmal: auch bei schon gekoppelten Displays (keine Migration)
  und ohne neues Display-Paket. Ein eigener, abweichender Name bleibt. `PATCH /api/settings/raum/{id}` mit leerem Namen ist
  jetzt 200 (Name = Raum) statt 400, 400 nur noch ohne Name und Raum.
- **Raumdisplay: Helligkeit automatisch (3054):** Je Display in Einstellungen › Raumdisplays › Assistent „Helligkeit automatisch
  anpassen“ (Standard aus) mit Mindest- und Höchsthelligkeit (1–100 %, Standard 10/100) und Nachtzeit (Standard 22:00–06:30).
  Das Display richtet sich nach seinem Lichtsensor, ohne Sensor nach der Uhrzeit; nachts ist es fast dunkel, bei Aktivierung oder
  Berührung kurz heller (Display-Paket saga-raum, User-Dienst `saga-raum-licht`). Gespeichert als `einstellungen["helligkeit"]`
  (keine Migration), Besitzer-API `GET/PUT /api/settings/raum/{id}/helligkeit`, `helligkeit` in `/zustand` und `/einstellungen`.
- **Raumdisplay: abgehakte Punkte morgens wirklich von der Liste nehmen (3060):** Je Checklisten-Seite lässt sich in
  Einstellungen › Raumdisplays › Freigaben „Abgehakte Punkte morgens aufräumen“ einschalten (Standard aus, nur eigene Seiten;
  geteilte, gesperrte, Gedächtnis- und Papierkorb-Seiten nie). Dann verschiebt Saga täglich ab 5:00 Ortszeit des Kontos alle
  Punkte, die seit mindestens 8 Stunden abgehakt sind, in die Unterseite „Aus <Titel> entfernt“ (unter einer Datumsüberschrift
  und den Rubriken der Liste). Erst gesichert, dann entfernt: Die Punkte werden zuerst an die Ablage angehängt, danach wird die
  Liste frisch gelesen und nur genau diese, weiterhin abgehakten, unveränderten Punkte werden entfernt (Seitenstand `rev`,
  Version des Stands davor, `updated_by` = Konto). Ein inzwischen wieder geöffneter Punkt bleibt immer stehen; scheitert der
  zweite Schritt, steht ein Punkt höchstens doppelt. Punkte mit offenen Unterpunkten bleiben, Überschriften auch. Den
  Zeitpunkt des Abhakens kennt Saga aus der Beobachtung der aktiven Displays; ohne Display, das die Seite gerade beobachtet,
  wird nichts aufgeräumt. Ein verpasster Lauf (Server um 5:00 aus) wird nachgeholt; mehrere Worker räumen nicht doppelt
  (Sperre, Merker je Seite und Tag). Wiederherstellen: zurückverschieben oder per Sprache neu auf die Liste setzen. Keine
  Migration (Schalter und Beobachtungsbeginn in den Display-Einstellungen, Merker in `user_kv`).
- **Raumdisplay: Einträge nicht doppelt anlegen (3044, Befund Küchentest):** Per Sprache (Schnellweg und KI-Werkzeug
  `liste_hinzufuegen`) und über `POST /api/raum/v1/liste/{id}/eintrag` prüft Saga vor dem Anlegen, ob der Eintrag schon
  **offen** auf der Liste steht (Groß/Klein, Satzzeichen, Leerraum, Umlaut und einfache Pluralendungen: „Eier“ = „Ei“,
  „Tomate“ = „Tomaten“, „Apfel“ = „Äpfel“/„Aepfel“; „Milch“ bleibt ungleich „Hafermilch“, „Ei“ ungleich „Eis“; ohne KI).
  Steht er schon offen da, wird nichts geschrieben („Schon auf der Einkaufsliste: Milch.“, Antwort `status: "vorhanden"`, ohne
  Rückgängig). Steht er **abgehakt** auf einer Checklisten-Seite, wird genau dieser Punkt wieder aufgehakt statt neu angelegt
  („Wieder auf der Einkaufsliste: Milch.“, `status: "wieder"`, sicher wie sonst: frisch lesen, Seitenstand `rev`, 409 statt
  Überschreiben; sein Zeitpunkt in `erledigt_seit` fällt weg); Rückgängig hakt ihn wieder ab, löscht ihn nicht. Mehrere Punkte
  in einem Satz werden je Punkt entschieden, die Antwort fasst zusammen. Datenbank-Listen: nur die Prüfung auf offene
  Zeilen; eine erledigte Zeile wird dort nicht wieder geöffnet. Keine Migration.
- **Raumdisplay: „Bewegung reduzieren“ je Display (3039):** Einstellungen › Verbindungen › Raumdisplays › Assistent hat den
  Schalter „Bewegung reduzieren“ (Standard aus): Das Display schaltet dann die Animationen seines Erscheinungsbilds ab (wie
  die Systemvorgabe „weniger Bewegung“), nützlich auf schwachen Geräten. Gespeichert als `ruhig` in den Display-Einstellungen
  (keine Migration), Besitzer-API `GET/PUT /api/settings/raum/{id}/ruhig`; `/zustand` und `/einstellungen` liefern `ruhig`
  (fehlt es: aus). Das Feld „Darstellung“ heißt dort jetzt „Erscheinungsbild“ (en „Appearance“), „Pergament“ ist übersetzt.
- **Raumdisplay: abgehakte Punkte bleiben eine Weile sichtbar (3044, Nachtrag):** Auf dem Display bleiben abgehakte Punkte
  einer Checklisten-Seite durchgestrichen und blasser stehen (Standard 60 Minuten, je Display 0 bis 24 Stunden, Einstellungen
  › Verbindungen › Raumdisplays › Assistent, `GET/PUT /api/settings/raum/{id}/erledigt`, gespeichert als `erledigt_min`,
  keine Migration) und verblassen dann. Wieder aufgehakt ist ein Punkt sofort normal offen; ein Tipp auf einen erledigten Punkt am
  Display macht ihn wieder offen (`POST /api/raum/v1/liste/{id}/oeffnen`). Die Seite selbst wird dafür nie geändert. Den
  Zeitpunkt des Abhakens merkt der Server je Display (`erledigt_seit`, nur Kennungen und Zeiten): am Display exakt, sonst
  beim ersten Blick in `/zustand` (etwa 30 s genau); beim allerersten Blick schon abgehakte Punkte sind sofort ausgeblendet. `/zustand`
  liefert sie je Seite im neuen Feld `erledigt` (`id`, `text`, `rubrik`, `rest_s`) und `rubriken_folge`, nie in `eintraege`
  oder `gruppen` (ältere Displays zeigen dort alles als offen). Ändert jemand den Text eines abgehakten Punkts, gilt er als
  neu abgehakt.
- **Raumdisplay: Freigabe der Spracherkennung über Saga greift binnen 30 Sekunden (3046):** `GET /api/raum/v1/zustand` liefert zusätzlich `hoeren` (wahr, wenn `POST /api/raum/v1/hoeren` jetzt angenommen würde: Schalter an, Diktat-Dienst eingerichtet und bestätigt, Besitzer darf). Feld und Endpunkt rechnen mit derselben Funktion. Bisher fragte das Display die Freigabe nur alle 10 Minuten.
- **Raumdisplay: Theme per Sprache (3049):** „Mach Sayuri an“, „Theme Pergament“, „Zurück auf Hell“, „Saga-Theme“, „Mach
  es dunkel“ (auch „Dunkelmodus“, „Stell das Theme auf Sayuri“) wechseln das Theme über den Schnellweg ohne KI und ohne
  Kontingent-Einheit; nur Deutsch. Es ändert sich ausschließlich das Theme des Displays, das den Satz gehört hat (Display
  und Konto kommen aus dem Token, ein gesperrtes Display schreibt nie); andere Displays bleiben unberührt. Die Antwort ist
  kurz („Das Theme Sayuri ist an.“), ohne Folge-Zuhören (`ki: false`). Gespeichert wie in den Einstellungen als `theme`
  (keine Migration), der Besitzer sieht es in Meine Raumdisplays. Die Antwort trägt `zustand_neu: true`, damit das Display
  `/zustand` sofort holt und das Theme nicht erst nach 30 Sekunden wechselt. Die Erkennung ist eng: Der Name muss ein
  bekanntes Theme sein („Ich mag Sayuri“, Fragen, „Mach das Licht an“ gehen an die KI); ein unbekannter Name mit dem Wort
  Theme/Design („Theme Blau“) wird mit den vorhandenen Namen beantwortet. „Mach es dunkel“ geht an die KI, wenn das Display
  Home-Assistant-Aktionen hat (könnte Licht meinen).
- **Raumdisplay: Folgemodus (3045):** Nach jeder Antwort der KI hört das Display etwa 5 Sekunden ohne Aktivierungswort
  weiter zu (sichtbar als ablaufender Ring); nach Schnellweg-Antworten (Listen, Uhrzeit, Timer) und Fehlern nicht. Je
  Display abschaltbar (Einstellungen › Verbindungen › Raumdisplays › Assistent, Standard an), gespeichert als `folgemodus`
  in den Display-Einstellungen (keine Migration), Besitzer-API `GET/PUT /api/settings/raum/{id}/folgemodus`; `/zustand`
  und `/einstellungen` liefern `folgemodus` (fehlt es: an). `POST /api/raum/v1/sprache` meldet mit `ki` (true nur bei einer
  echten Modellantwort), woran das Display die KI-Antwort erkennt; `weiter_zuhoeren` (Frage mit „?“) bleibt für ältere Displays.
  Stellt die KI einen Timer (z. B. in anderen Sprachen), ist `ki` ebenfalls `false`: kein Folge-Zuhören nach einem Timer.
- **Raumdisplay: Checklisten-Seiten als Display-Liste (3044):** Unter Einstellungen › Verbindungen › Raumdisplays lassen
  sich je Display auch normale **Seiten mit Checklisten** freigeben (z. B. eine Einkaufsliste mit Überschriften wie
  „Obst & Gemüse“, „Backwaren“). Nur die Seite selbst, keine Unterseiten, keine Datenbank-Einträge, nur mit
  Schreibrecht (eigene oder mit „Bearbeiten“ geteilte Seiten); Gedächtnis und Ich-Kern (und alles darunter) bleiben
  gesperrt wie bei den Datenbanken. Gespeichert als `seiten` in den Display-Einstellungen (keine Migration),
  `GET/PUT /api/settings/raum/{id}/freigaben` mit `seiten`. Das Display bekommt die Seite in `/zustand` als Liste mit
  `art: "seite"`, den offenen Punkten flach in `eintraege` (Ganzzahl-IDs, ältere Displays funktionieren unverändert) und
  zusätzlich `gruppen` je Überschrift; Abhaken, Hinzufügen und Rückgängig laufen über dieselben Endpunkte. Ein neuer
  Punkt landet unter „Sonstiges“ (fehlt die Überschrift, entsteht sie am Ende der Seite); die KI wählt über
  `liste_hinzufuegen` mit `rubrik` eine vorhandene Überschrift. Vorlesen liest nur offene Punkte. Jede Änderung liest
  die Seite frisch und ändert genau den einen Punkt über den normalen Speicherweg (Revision, Versionen, Live-Abgleich,
  Apps); wurde die Seite dazwischen geändert, beginnt sie mit dem neuen Stand von vorn, ein inzwischen geänderter
  Punkt ergibt 409 `raum_konflikt` – nie wird eine ganze Seite aus einem alten Stand zurückgeschrieben.
- **Raumdisplay: Theme je Display (3027):** Einstellungen › Verbindungen › Raumdisplays hat je Display das Feld
  „Darstellung“ (Hell, Dunkel, Saga, Sayuri, Pergament). Gespeichert als `theme` in den Display-Einstellungen (keine
  Migration), Besitzer-API `GET/PUT /api/settings/raum/{id}/theme`; `GET /api/raum/v1/zustand` und `/einstellungen`
  liefern `theme` (Standard und bei ungültigem Wert `hell`, ein Display ohne Auswahl verhält sich wie bisher).
- **Raumdisplay: KI-Kontingent und eigener Anthropic-Schlüssel (2963):** In Einstellungen › Verbindungen ›
  Raumdisplays steht je Konto der Block „Sprachassistent“: Verbrauch diesen Monat (Anfragen und Tokens über Saga bzw.
  mit eigenem Schlüssel, heute x von y Anfragen) und optional ein **eigener Anthropic-Schlüssel**. Er ist nur
  schreibbar (Saga zeigt nur „hinterlegt am …“, nie den Wert oder Teile davon), liegt mit Fernet verschlüsselt in
  `user_kv` (keine Migration), steht in keinem Log, keiner Antwort, keiner Admin-Ansicht und nicht im persönlichen
  Backup und lässt sich löschen. Mit eigenem Schlüssel gelten Sagas Tageskontingent und die Monats-Notbremse für das
  Konto nicht (gezählt wird nur zur Anzeige im Pool `raum_eigen`); das Rate-Limit je Display bleibt. Ein abgelehnter,
  workspace-loser oder nicht mehr lesbarer eigener Schlüssel fällt **nie** still auf Sagas Schlüssel zurück: 502
  `raum_ki_fehler` mit `quelle: "eigen"` und dem Satz für Einrichtungsfehler, der Grund erscheint in den
  Einstellungen. Leeres Kontingent: 429 mit `grund` (`tag`/`monat`) und freundlicher Ansage („Mein Kontingent für
  heute ist aufgebraucht. Listen, Uhrzeit und Timer gehen trotzdem.“), der Schnellweg geht weiter. API:
  `GET /api/settings/raum/ki`, `PUT`/`DELETE /api/settings/raum/ki/schluessel`. Dazu aus der Prüfung von 2961: die
  Einheit kommt zurück, wenn die Vorbereitung nach der Belegung scheitert; bei einem Zeitlimit bleibt sie und die
  geschätzten Eingabe-Tokens zählen zur Notbremse; die Gesamtfrist von 45 s ist jetzt hart (auch über die
  Wiederholung des SDK); ruhende SDK-Clients (z. B. nach einem Schlüsselwechsel) werden geschlossen.
- **Raumdisplay: Schnellweg ohne KI (2964):** Eindeutige deutsche Sätze beantwortet `POST /api/raum/v1/sprache` ohne
  Modellaufruf – Listen („Setz Milch und Eier auf die Einkaufsliste“, „Füg Tomaten zur Einkaufsliste hinzu“, „Was steht
  auf der Einkaufsliste?“, „Lies mir die Einkaufsliste vor“, „Streich Milch von der Einkaufsliste“, „Hak Milch ab“),
  Uhrzeit („Wie spät ist es?“, „Wie viel Uhr ist es?“, Zeitzone des Servers wie im KI-Kontext) und Timer („Stell einen
  Timer auf eine Minute“, „Timer 5 Minuten für Nudeln“, „Timer auf anderthalb Stunden“, Zahlwörter bis 99, halbe und
  Viertelstunde). Das geht auch ohne gültigen Schlüssel und bei leerem Tageskontingent und kostet keine Einheit; das
  Rate-Limit je Display gilt weiter. Dieselben Werkzeuge wie bei der KI: nur freigegebene Listen, Schreiben nur mit
  Bearbeiten-Recht, Karten mit Rückgängig, Timer als `client_actions`. Unklare Sätze (unbekannte oder mehrdeutige Liste,
  Nebensätze, zweite Bitte, nicht genau passender Eintrag beim Abhaken, andere Sprachen) gehen wie bisher an die KI. Die
  Antwort hat dieselbe Form wie eine KI-Antwort, dazu `"schnellweg": true`; der Treffer kommt in den 90-s-Verlauf, damit
  ein Folgesatz an die KI („und Salz auch“) den Zusammenhang kennt.
- **Raumdisplay: Sprache und Assistentenname ans Gerät (3018):** `GET /api/raum/v1/zustand` liefert zusätzlich
  `sprache` (wirksam: eingestellt, sonst Sprache des Besitzerkontos, sonst Deutsch – nie leer) und `assistent`. Das
  Display übernimmt die in Saga eingestellte Sprache damit beim nächsten Abruf (höchstens 30 s) für Erkennung und
  Antwort; `[sprache] sprache` in `raum.toml` gilt nur noch, solange der Server die Felder nicht liefert.
- **Raumdisplays verwalten (2958):** Neuer Bereich Einstellungen › Verbindungen › „Raumdisplays“ (auch am Handy
  bedienbar): je Display Status (aktiv/gesperrt), zuletzt gesehen, App-Version, Name und Raum, Sperren/Entsperren,
  Entkoppeln mit Rückfrage; Freigaben (Listen = deine Datenbanken als Aufgabenquelle, auch geteilte; Kalender nur
  lesen), Assistentenname, Tonfall, Aktivierungswort und Sprache sowie der Schalter „Spracherkennung über Saga“
  (ab Werk aus, mit Hinweis und Weg zu Einstellungen › Saga › „Diktat nur auf dem Gerät“). Gekoppelt wird weiter über
  `/raum/koppeln`. Neu: `GET/PUT /api/settings/raum/{id}/sprache` (Sprache, Aktivierungswort) und
  `GET /api/raum/v1/einstellungen` für das Display. Eine Gedächtnis-Datenbank (an irgendein Konto gebunden oder mit
  den Spalten eines Gedächtnisses oder irgendwo unter einer gebundenen Gedächtnis-Seite, z. B. unter der Ich-Kern-Seite)
  lässt sich nie für ein Display freigeben, auch wenn sie als Aufgabenquelle taugt. Speichert der Besitzer die
  Freigaben, verwirft Saga den laufenden Sprach-Verlauf dieses Displays; eine gerade laufende Anfrage legt ihren
  Verlauf danach nicht mehr ab.
- **Raumdisplay, Stufe 1 Fundament (2956):** Neuer Gerätetyp für Tablets in der Wohnung mit eigenem Token `sgr_` (nur
  als Hash gespeichert, Tabelle `raum_device`). Eine zentrale Sperre lässt ein solches Token nur an `/api/raum/v1/…`
  durch; überall sonst – auch bei WebSockets, im Admin-Bereich und bei künftigen Routen – antwortet Saga mit 403
  `raum_scope`. Die strenge 2FA-Sperre zählt das Display als Zugang seines Besitzers. Besitzer sehen, benennen, sperren
  und entkoppeln ihre Displays über `/api/settings/raum…`; `POST /api/raum/v1/hallo` ist das Lebenszeichen. Im
  Admin-Bereich (KI-Assistent → „Raumdisplay-KI“) stehen Schalter, Gruppen, Modell, eigener API-Schlüssel und
  Kontingent bereit. Kopplung, Daten- und Sprach-Endpunkte folgen.
- **Datenbank: neue Tabellen nur noch als nummerierte Migration (2976):** Die Tabelle `raum_device` entsteht jetzt in
  Migration 48 (Schema 48) statt beim Start ohne eigene Nummer. Server, die sie mit dem vorigen Stand schon angelegt
  haben, behalten sie unverändert (`IF NOT EXISTS`); frische Installationen und Datenbanken ohne Tabelle bekommen sie
  hier. Damit kennt die Schemanummer jede neue Tabelle: Eine ältere Saga startet auf dieser Datenbank nicht mehr
  (Rückweg wie immer über das Backup vor dem Update). Künftige Tabellen kommen ebenso als Migration.
- **Raumdisplay: sperren statt löschen (2975):** „Überall abmelden“, ein Passwortwechsel mit Abmelden der Geräte (selbst
  oder durch den Admin) und das Sperren des Kontos durch den Admin sperren jetzt auch alle Raumdisplays des Kontos. Sie
  bleiben gekoppelt (Grund `abgemeldet`, neue Spalte `raum_device.sperrgrund`, Migration 49) und laufen nach einem Tipp
  auf „Entsperren“ ohne neue Kopplung weiter. Schaltet der Admin Raumdisplays aus oder entzieht er die Gruppe, antwortet
  jedes Display des Kontos mit 403 `raum_nicht_erlaubt`, ohne dass etwas umgeschrieben wird: Wieder erlaubt, laufen die
  Displays sofort weiter, und eine eigene Sperre des Besitzers bleibt bestehen. Meldungen an das Display kommen in der
  Sprache des Besitzerkontos.
- **Raumdisplay: Selbst-Trennen auch bei strenger 2FA-Sperre (2991):** Fehlt dem Besitzer bei eingeschalteter strenger Sperre
  der zweite Faktor, konnte sich sein Raumdisplay nicht mehr selbst trennen („Das bin ich nicht“). Jetzt erlaubt die Sperre
  genau `POST /api/raum/v1/entkoppeln` mit einem `sgr_`-Token (löscht nur das Display, verringert also nur den Zugriff);
  alle anderen Raum-Routen bleiben gesperrt, Adressen, die zu einer anderen Route führen, bekommen die Ausnahme nicht.
- **Raumdisplay: Token-Erneuerung bei verlorener Abhol-Antwort (2965):** Ging die Antwort von `…/koppeln/status` mit dem
  `sgr_`-Token verloren, bekommt ein Display, das sich seither noch nie gemeldet hat, innerhalb von 5 Minuten nach dem
  Abholen mit denselben Nachweisen ein neues Token (gleiche Antwortform `gekoppelt`); das erste wird ungültig. Danach
  wieder `abgeholt` ohne Token. Gesperrte und entkoppelte Displays bekommen nie ein neues Token.
- **Raumdisplay: Kopplung per QR mit Vergleichssymbolen (2957):** Ein Raumdisplay startet die Kopplung ohne Anmeldung
  (`POST /api/raum/v1/koppeln/start` mit seinem Ed25519-Schlüssel, Grenze je Adresse und je IPv6-/48) und zeigt einen
  QR-Code (`/raum/koppeln?c=…`, ohne Geheimnis), einen Code wie `K7Q-4MX` (10 Minuten, einmal) und vier Saga-Siegel, die
  es selbst aus seinem Schlüssel und dem Code berechnet (der Server schickt sie bewusst nicht mit). Die Seite am
  Handy (angemeldet, mit zweitem Faktor, wo verlangt) zeigt dieselben Symbole aus dem gespeicherten Schlüssel; erst
  „Symbole stimmen – koppeln“ löst den Code ein (Grenze je Konto und Adresse, Konto und Gruppen frisch geprüft). Das
  Display holt sein `sgr_`-Token genau einmal ab (`…/koppeln/status` mit Abhol-Geheimnis und Signatur über eine
  Server-Herausforderung); erst dann entsteht der Eintrag, das Token steht nie im Klartext in der Datenbank (neue Tabelle
  `raum_pair`, Migration 50). Mit `POST /api/raum/v1/entkoppeln` trennt sich ein Display selbst („Das bin ich nicht“).
  Fehlercodes für Displays jetzt eindeutig: `raum_entkoppelt` (401, statt `raum_ungueltig`) nur, wenn das Token wirklich
  weg ist; ein gesperrtes Besitzerkonto antwortet mit 403 `raum_konto_gesperrt` und läuft nach dem Entsperren mit
  demselben Token weiter; fehlt das Token ganz, kommt 401 `raum_anmeldung_fehlt`. Die Berechnung der Symbole steht als
  Spezifikation in `saga/raum_koppeln.py`.
- **Raumdisplay: Daten-Endpunkte (2959):** `GET /api/raum/v1/zustand` liefert in einem Abruf Serverzeit und Zeitzone,
  die Termine der nächsten 7 Tage aus den freigegebenen Kalendern (nur lesen; ein nicht erreichbarer Kalender wird als
  solcher markiert, statt den Zustand zu kippen; CalDAV wird über den vorhandenen Zwischenspeicher und einen kleinen
  Speicher je Besitzer geschont) und die offenen Einträge der freigegebenen Listen. Listen sind Saga-Datenbanken mit
  Aufgaben-Zuordnung; `POST …/liste/{id}/eintrag` und `…/abhaken` schreiben über die üblichen Wege (Versionen,
  Live-Aktualisierung) mit dem Besitzer als Handelndem und geben ein `rueckgaengig`-Token zurück, das
  `POST …/rueckgaengig` 60 Sekunden lang genau einmal und nur vom selben Display einlöst. Jede Anfrage prüft die
  Freigabe des Displays und das aktuelle Recht des Besitzers: Wird ihm eine geteilte Liste entzogen, verliert das
  Display sie sofort (403), fremde IDs geben 404. Schreibende Aufrufe sind je Display begrenzt. Die Freigaben stehen
  in `raum_device.einstellungen` (`listen`, `kalender`); Besitzer lesen und setzen sie samt Auswahlliste über
  `/api/settings/raum/{id}/freigaben` (Grundlage für die Einstellungsseite „Meine Raumdisplays“). Listentexte und
  Termine landen in keinem Log.
- **Raumdisplay: Sprachassistent (2961):** `POST /api/raum/v1/sprache` beantwortet, was am Display gesagt wurde – kurz
  und zum Vorlesen, in der Sprache des Displays. Saga fragt dafür ein Claude-Modell über die Anthropic-API (offizielles
  SDK `anthropic`, neue Abhängigkeit) mit Schlüssel, Modell und Kontingent aus Admin › KI-Assistent › „Raumdisplay-KI“;
  ohne Schlüssel antwortet das Display mit 503 `raum_ki_aus`. Das Modell darf freigegebene Listen lesen, ergänzen und
  abhaken, Termine aus freigegebenen Kalendern lesen, Timer am Tablet stellen und – sobald es die Home-Assistant-Anbindung
  gibt – freigegebene Aktionen auslösen (Schlösser, Alarmanlage, Kameras, Neustarts und Tore nie). Rechte prüft Saga bei
  jedem Schritt neu; Listen- und Termininhalte gelten als Daten, und nach dem Lesen löst nur eine ausdrücklich genannte
  Aktion etwas aus. Ein kurzer Verlauf (90 s) bleibt nur im Arbeitsspeicher. Grenzen: eine Anfrage je Display
  gleichzeitig, 10 je Minute, „Anfragen je Person und Tag“ und die Monats-Notbremse aus der Admin-Einstellung (gezählt in
  `ai_units`, ohne Migration). Assistentenname und Tonfall je Display über `/api/settings/raum/{id}/assistent`. Der
  erkannte Text landet nie im Log oder in der Datenbank.
- **Raumdisplay-KI: Anthropic-SDK 2.x (3004):** Der Sprach-Endpunkt nutzt `anthropic==2.16.0` (vorher 1.17.0). Damit
  spricht Saga die API-Version `2026-10-21` und schickt den Schlüssel als `Authorization: Bearer` statt `x-api-key`;
  ein SDK-Client hält genau einen Zugang (nie zusätzlich `ANTHROPIC_AUTH_TOKEN` aus der Umgebung). Anfrage und Antwort
  bleiben gleich (keine Sampling-Parameter, Werkzeuge mit `strict`, `output_config.effort` „low“, Nutzungszahlen samt
  Cache-Tokens fürs Kontingent); die Erkennung „Schlüssel ohne Workspace“ liest die Fehlermeldung über das neue
  `api_message`. Das SDK steht ab 2.0 unter Apache-2.0 (vorher MIT). Keine Migration, keine Einstellung.
- **Raumdisplay: Spracherkennung über Saga als Rückfall (2972):** Erkennt ein Display Sprache nicht gut genug selbst,
  kann der Besitzer je Display einschalten, dass es Aufnahmen an `POST /api/raum/v1/hoeren` schickt (Standard: aus).
  Saga reicht sie über den Diktat-Dienst des Admins weiter und gibt nur den Text zurück – mit denselben Garantien wie
  das Diktat im Web (gemeinsamer Kern in `saga/ai_stt.py`): Ton nur im Speicher, nie auf der Platte, in der Datenbank
  oder im Log, feste Ziel-Adresse, Fristen und Grenzen. Grenzen und Messwert zählen für den Besitzer, Web-Diktat und
  Displays teilen sie sich. Eigene Fehlercodes: Schalter aus → 403 `raum_hoeren_aus`, Diktat nicht eingerichtet → 503
  `raum_hoeren_nicht_eingerichtet`; sonst wie beim Diktat. Der Schalter steht in `raum_device.einstellungen`
  (`whisper_rueckfall`, andere Einträge bleiben unberührt); Besitzer lesen und setzen ihn über
  `/api/settings/raum/{id}/hoeren`, die Antwort bringt den Hinweis „Audio verlässt dann das Tablet …“ für die
  Einstellungsseite mit. Die Zustimmung gilt dem Ziel, das beim Einschalten galt (`whisper_ziel`): Wechselt der Admin
  den Diktat-Dienst oder zeigt dessen Name jetzt ins Internet, antwortet das Display mit 403 `raum_hoeren_ziel_neu`,
  ohne Ton zu lesen oder zu senden, bis der Besitzer den neuen Hinweis bestätigt. Hinter nginx gilt
  `proxy_request_buffering off` jetzt auch für diesen Pfad (Anleitung, Upgrade-Hinweis, Admin › KI-Assistent ›
  „Diktat“, wo jetzt auch steht, dass Raumdisplays den Dienst nur für Besitzer in der KI-Gruppe nutzen können).
- **Raumdisplay: Rückgängig löscht den selbst angelegten Eintrag auch in einer fremden geteilten Liste (2989):** Hat das
  Display einen Eintrag in einer Liste angelegt, die einem anderen Konto gehört (Bearbeitungsrecht), landet er bei
  „Rückgängig“ innerhalb der 60 Sekunden im Papierkorb der Listen-Eigentümerin (wiederherstellbar, Live-Aktualisierung
  wie beim normalen Löschen) statt nur abgehakt zu werden. Bedingungen: nur genau diese Zeile aus dem Token und vom
  selben Display, unverändert seit dem Anlegen (sonst 409), das Bearbeitungsrecht gilt zur Zeit des Rückgängigmachens
  noch; hat die Zeile inzwischen Unterseiten, wird sie wie bisher nur abgehakt. Das Löschen im Web bleibt dem Eigentümer
  vorbehalten, es gibt keinen allgemeinen Löschweg für Displays (`pages.note_trash_raum_zeile`, nur von diesem Weg).
- **Raumdisplay: Spracherkennung über Saga gilt zusätzlich zur KI-Gruppe und zu „Diktat nur auf dem Gerät“ (2990):** Der
  Rückfall läuft nur noch, wenn der Besitzer die Fähigkeit `ai` hat (KI-Gruppe des Admins) und „Diktat nur auf dem Gerät“
  nicht eingeschaltet hat; sonst antwortet `POST /api/raum/v1/hoeren` mit 403 `raum_hoeren_keine_ki` bzw.
  `raum_hoeren_nur_geraet`, ohne Ton zu lesen. Beides wird auch direkt vor dem Senden noch einmal geprüft – ändert sich
  etwas während des Hochladens, geht nichts an den Diktat-Dienst. `GET /api/raum/v1/hoeren` und
  `/api/settings/raum/{id}/hoeren` melden den Grund (`grund`, `grund_hinweis`, `grund_einstellung`; `verfuegbar` ist dann
  false), damit die Oberfläche ihn beim Einschalten zeigen kann. Die Einwilligung je KI-Ziel des Web-Diktats gilt weiter nicht
  (die Zielbindung je Display ersetzt sie).
- **Sandbox-Modus `SAGA_SANDBOX=1` (2915):** Für Tests mit einer Kopie echter Daten sperrt Saga jeden ausgehenden Verkehr
  technisch – zentral auf Socket-Ebene, gesetzt beim Start vor allem anderen (Server, Admin, Hintergrundarbeiten,
  `run.py`), für alle Bibliotheken (httpx, urllib, ldap3, smtplib, asyncio, uvloop) und für die Namensauflösung (keine
  DNS-Anfrage für fremde Namen). Erlaubt sind Loopback, Unix-Sockets, die Datenbank und `SAGA_SANDBOX_ALLOW=host:port,…`.
  Gesperrtes landet gedrosselt im Log (Art, Ziel, Modul; nie Inhalte). Ausgangskörbe halten zurück statt zu senden:
  Föderation und Webhooks mit der Marke `sandbox` (kein Fehlversuch, kein Abschalten), Mitteilungen verfallen, Abos bleiben
  unberührt. Zurückgehaltenes geht auch nach einem Start ohne Sandbox nicht von selbst hinaus – `python run.py sandbox
  freigeben|verwerfen`. Sichtbar im Admin-Banner, als `"sandbox": true` in `/api/version` und `X-Saga-Sandbox: 1` bei
  `/healthz`; ein nicht freigegebener Embedding-Dienst (recall nur mit Trigrammen) wird laut gemeldet. saga-media lädt
  Föderations-Anhänge nur von erlaubten Zielen und startet den eingebauten Knoten im Sandbox-Modus nicht (außer
  `SAGA_SANDBOX_HORN=1` in isolierten Netzen). Nur `1`/`0`/leer sind gültig, alles andere bricht den Start ab. Die
  Testumgebung (`tools/testumgebung`) setzt den Modus ab Werk (`UMG_SANDBOX=0` schaltet ihn ab). Anlass: Ein Klon mit
  migrierten Produktivdaten hatte sofort eine Föderationsnachricht an den echten Partner eingereiht. Neue Reihe
  `tests/sandbox_sperre.py`. Keine Migration.
- **Admin: Geräte & Apps – App-Version je Gerät und letzter Kontakt (2881):** Neue Admin-Seite mit Konto, Gerät, Plattform,
  App-Version und letztem Kontakt; Versionen unter `MFA_STRICT_MIN_APP` (sonst `MIN_APP`) sind hervorgehoben, dazu die
  Zusammenfassung „N Geräte (M Konten) mit alter App, aktiv in den letzten 30 Tagen“ und ein Filter. Die Apps melden sich mit dem
  Kopf `X-Saga-App: <plattform>/<version>` (ersatzweise aus dem User-Agent; docs/APP-API.md); die Linux-App sendet nun ihre echte
  Version statt fest 1.0. Migration 45: drei neue, leere Spalten an `device_login` (`app_platform`, `app_version`, `app_seen`).
  Geschrieben wird höchstens einmal pro Stunde je Gerät. **Ausnahme vom `clientos`-Grundsatz**
  (keine Versionen speichern): Vor dem Einschalten von `mfa_strict` muss der Admin sehen, ob auch Geräte außerhalb einer
  Geräteverwaltung (Android, Teile von Linux) aktualisiert sind. Deshalb nur Plattform, Version und Zeitpunkt – kein Gerätemodell,
  keine Betriebssystem-Version, kein User-Agent, keine IP; nur im Admin-Bereich sichtbar, nie über die Föderation, nur Anzeige und
  nie Grundlage eines Zugriffs. Das Verhalten von `mfa_strict` bleibt unverändert. Update auf diese Version: Rückweg auf eine ältere
  Version nur über das Backup (Schema 45 ist dort unbekannt).
- **Eigenschafts-Revision `props_rev` für Datenbank-Zeilen (2351, Schema 46):** Wer nur die Eigenschaften einer Zeile ändert,
  erhöht `rev` (Inhalt/Titel) bewusst nicht, damit Apps und Web keine neuen Konflikte bekommen. Dafür zählt jetzt die neue
  Spalte `props_rev` jede echte Änderung der Eigenschaften (Web, App-Häkchen, REST, MCP, Gegenseite einer Relation). Sie
  steht bei Zeilen in `get_page` und `GET /api/v1/pages/{id}` sowie in der Antwort auf `update_row` / `PATCH /rows/{id}`.
  Die Kollegin hält sie mit `rev` im Plan fest: Änderte jemand die Zeile nur in den Eigenschaften, schlägt `update_row` mit
  409 fehl statt still zu überschreiben; zwei Schritte desselben Auftrags auf dieselbe Zeile klappen weiter. Keine neuen
  Parameter, `/mcp` muss nicht neu verbunden werden. Migration 46 ist rein additiv (`ADD COLUMN IF NOT EXISTS`).
- **Formeln: laufende Summe `cumsum(wert, prop("Sortierung"))` (2751):** Summe über alle Einträge bis einschließlich diesen, in der
  Reihenfolge wie bei `prev`/`next` (Gleichstand stabil, ohne Sortierwert leer, kein Archiv/keine Vorlagen, Rechte und öffentliche
  Ansichten wie dort). Leere Werte und Nicht-Zahlen zählen nicht (wie der Rollup „Summe“). Je Anfrage einmal gerechnet, keine
  Neuberechnung je Zeile; Änderungen in früheren Zeilen laden die Ansicht neu (`rowdep`).
- **MCP: Schaltflächen-Blöcke anlegen und ändern (2371):** neue Werkzeuge `add_button` und `update_button` (`write:pages`) setzen
  und ändern Schaltflächen im selben Blockformat wie das Web (neuer Eintrag in Datenbank mit Vorlage, Titel und Seitenansicht,
  neue Aufgabe, Seite öffnen); Position wie bei `add_widget`. Aktionen mit Ziel-Datenbank brauchen `write:db` und Schreibrecht
  auf die Datenbank, Aufgaben `write:tasks`; beim Klick gelten die Rechte der klickenden Person. Nicht in der Kollegin-Liste.
  Nach dem Update den MCP-Connector neu verbinden (Werkzeugliste neu laden).
- **Gedächtnis: Hook-Einblendungen zählen nicht mehr als „gezeigt“ (2918, Migration 47):** Der UserPromptSubmit-Hook ruft
  recall bei jeder Eingabe; die so eingeblendeten Erinnerungen bekamen bisher den Nutzlos-Abzug für Dauerbrenner, obwohl
  niemand nach ihnen gefragt hatte. Ein REST-recall mit `"einblendung": true` (Hook ab Version 3) oder mit User-Agent
  `saga-hooks/…` (auch der installierte Hook Version 2, ohne Update) zählt jetzt getrennt: neue Spalte `mem_vec.hook_ew` und je
  Konto `memory.einblendungen_ew`; `ein_ew` und `memory.abrufe_ew` bleiben unberührt. `recall_used` auf einen eingeblendeten
  Treffer zählt weiter als Nutzung (`gen_ew`). Antwort, `kontext`, Schatten und Graph-Puls unverändert, MCP-recall bleibt
  ausdrücklich. `einblendung` muss boolean sein (sonst 400). `recall_eval` zeigt je Dauerbrenner `hook_ew` und im Kopf
  `einblendungen_ew`; die Auswahl bleibt ein-basiert. **Übergang:** Standard `dauer_max` 0,5 → 0,25, weil die alten
  `ein_ew`-Werte noch Hook-Anteile enthalten (sie werden nicht zurückgesetzt und klingen mit 14 Tagen Halbwertszeit ab, nach
  28 Tagen auf 25 %). Kalibrierung (bge-m3, Dauerbrenner-Fall): Trefferquote@5 und Platz 1 unverändert, ausdrückliche
  Dauerbrenner kommen öfter ungefragt (Satz B: Anteil der Plätze 0,049 → 0,076; Satz A: 0,093 → 0,140, so viel wie ganz
  ohne Abzug). Deshalb nur als Übergang: nach dem Abklingen der alten Hook-Anteile `dauer_max` wieder auf 0,5 prüfen. **Nachtrag
  (2921):** Standard `dauer_max` jetzt 0 (Nutzlos-Abzug aus), bis die Zähler sauber sind. Die Hook-Anteile lassen sich aus
  den Schatten-Spuren nicht herausrechnen (keine Quelle je Spur). Die Zähler laufen weiter, eigene Werte je Konto
  (`memory.weights`) gelten weiter. Goldsatz: Trefferquote@5 0,744 → 0,778, Enthaltung unverändert.
  Reihenfolge Server/Hook egal: ältere Server ignorieren das neue Feld. Migration rein additiv (eine Spalte, Standard 0), vorher
  Backup. Siehe docs/MEMORY.md 4.5, docs/CLAUDE-CODE-HOOKS.md.
- **Gedächtnis: recall enthält sich, wenn nichts wirklich passt (2914):** Erreicht kein Treffer die Enthaltungs-Schwelle, gibt
  `recall` keine echten Treffer zurück, höchstens die bisherigen `schwach`-Kandidaten (hinweis `schwach`, bei den Hooks
  kein Kontext). Neue Gewichte (für `recall_eval(gewichte=…)` und die Konto-Einstellungen, 0 = aus): `enth_rel` (beste `rel`
  unter den Treffern, Standard 0,48), `enth_score` und `enth_spec` (Abstand zum Mittel der Frage; beide Standard 0).
  Gilt nur mit Embeddings, nicht mit Trigrammen. Gold-Kopie (bge-m3): Enthaltung 0,375 → 0,625, recall@5 und MRR
  unverändert. Kein neuer MCP-Parameter, keine Migration.
- **Gedächtnis: Nutzlos-Abzug für Dauerbrenner (2807 B3):** Der Abzug `dauer` im recall kommt jetzt aus den dauerhaften
  Zählern statt aus dem Ring im Speicher: `q = ein_ew / (gen_ew + 1)` (Einblendungen je Nutzung), ab 5 Einblendungen linear von
  q 3 bis q 12 auf höchstens 0,5; Notbremse (voller Abzug), wenn eine Zeile in mehr als 20 % der Abrufe steht und kaum genutzt
  wird (unter 10 %). Kein Abzug, wenn die Frage die Zeile ausdrücklich trifft (Relevanz ab 0,75, Titel in der Frage oder
  höchste Relevanz unter den Kandidaten der Frage). Alle Werte als Gewichte (`dauer_q_frei`, `dauer_q_voll`, `dauer_ein_min`,
  `dauer_notbremse`, `dauer_notbremse_nutzen`, `dauer_rel_frei`, `dauer_bester_frei`), damit `recall_eval(gewichte=…)` sie durchprobieren kann; `ohne_dauer` rechnet weiter ohne Abzug. Das
  frühere Gewicht `dauer_frei` entfällt (gespeichert oder übergeben: still ignoriert). Der Ring dient nur noch `recall_used`.
- **Gedächtnis: dauerhafte Dauerbrenner-Zähler (2807 B3, Migration 44):** `mem_vec` bekommt drei Spalten (`ein_ew` gezeigt,
  `gen_ew` genutzt, `ew_at`), dazu je Konto die Zahl der gezählten Abrufe (`user_kv` `memory.abrufe_ew`). Beide klingen mit
  einer Halbwertszeit von 14 Tagen ab (Gewicht `dauer_half_life_days`) und überstehen anders als der Ring im Speicher jeden
  Neustart. Fortgeschrieben bei jedem gezählten recall bzw. `recall_used`; Anfangswerte einmalig aus den Schatten-Spuren der
  letzten 30 Tage (nur wo der Schattenmodus an war). `recall_eval` misst `dauerbrenner_anteil` jetzt über diese Zähler
  (neue Gewichte `dauer_ein_min` 5, `dauer_notbremse` 0,20) und listet je Dauerbrenner `ein_ew`, `gen_ew`, `anteil_abrufe`.
  Migration rein additiv, vorher Backup; Rückweg auf eine ältere Version nur über dieses Backup. Siehe docs/MEMORY.md 4.5.
- **Datenbank-Ansichten blättern (2686, Web):** In **⚙ Ansicht** gibt es für Tabelle, Liste und Galerie die Einstellung **Einträge pro Seite**
  (Alle, 10, 25, 50, 100; je Ansicht, Server-Feld `page_size` in der Ansichts-Konfiguration, keine Migration). Unter der Ansicht
  steht eine Leiste „‹ Zurück · Seite 2 von 14 · Weiter ›“ mit „11–20 von 137“; Filter, Sortierung, Suche und Gruppierung setzen auf
  Seite 1 zurück, eine neu angelegte Zeile springt auf ihre Seite. Die Rechenzeile (Summen) und Formeln mit `prev`/`next` rechnen
  weiter über alle gefilterten bzw. alle Zeilen. Bestehende Ansichten bleiben unverändert auf „Alle“; nur **neu eingebettete**
  Datenbank-Blöcke starten mit 10 pro Seite (Marke `fresh` im Block, wird beim ersten Öffnen verbraucht). `/rows` liefert
  weiter alle Zeilen (Apps nutzen `limit`/`offset`), die API v1 nennt `page_size` je Ansicht; `query_database` bleibt unverändert
  (die Einstellung ist dort kein Standard-`limit`). Ältere Apps ignorieren das Feld.
- **Gedächtnis: Herkunft und Vertrauensstufe je Erinnerung (2819):** `remember` hat den neuen Parameter `herkunft` (Person, Marin,
  Werkzeugausgabe, Webinhalt, Sub-Agent, unbekannt; Standard Marin) für die optionale Auswahl-Spalte „Herkunft“; dazu schreibt
  der Server beim Anlegen den Kanal (Weg und Token) in die optionale Text-Spalte „Kanal“. recall-Treffer (MCP, REST) tragen
  `herkunft` und bei Werkzeugausgabe, Webinhalt und Sub-Agent `fremd: true`, der Hook-Text die Marke `[fremd]`; die Bewertung
  bleibt gleich, Zeilen ohne Wert gelten als „unbekannt“ (keine Migration, nichts wird nachgetragen). Fremde Schnappschüsse
  werden von `wake` und dem Verdichten übergangen. Ohne die Spalten verhält sich alles wie vorher. Die Werkzeugbeschreibung
  hat sich geändert (neuer Parameter): `/mcp` neu verbinden. Außerdem steht in der Beschreibung von `remember` jetzt, die
  abweichende eigene Einschätzung gehöre „falls vorhanden“ dazu.
- **Gedächtnis: remember-Hinweis zu Ansichten (2817):** Die Werkzeugbeschreibung von `remember` bittet, Ansichten und Vorlieben
  einer Person als Ansicht mit Datum festzuhalten („X meint …“), nicht als Tatsache, samt abweichender eigener Einschätzung.
  Nur Text, keine neuen Parameter; neue Beschreibung nach dem Neuverbinden (`/mcp`).
- **Gedächtnis: Messwerkzeug `recall_eval` (2816):** Neues MCP-Werkzeug (Bereich `memory`, nie für die Kollegin), das die Fälle
  einer eigenen Datenbank (Frage, Erwartet, Veraltet, Leer erwartet, Mindestens eins, Fähigkeit, Projekt) über `recall` laufen lässt und
  recall@k, MRR, Enthaltung, Veraltet-vor-neu und Dauerbrenner-Anteil liefert – gesamt und je Fähigkeit. Es zählt nichts und merkt
  nichts (kein Dauerbrenner-Ring, kein Schattenmodus, kein Graph-Puls, keine Zähler); `gewichte` und `ohne_dauer` erlauben
  Vorher/Nachher-Vergleiche. **Neues Werkzeug: in der Claude-App bzw. mit `/mcp` neu verbinden.** Siehe docs/MEMORY.md 14.
- **`/api/version` meldet `min_app_strict` (2882):** Neues Feld mit der ersten App-Version, die die strenge 2FA-Sperre versteht (`MFA_STRICT_MIN_APP`, sonst `null`), unabhängig vom Schalter `mfa_strict`. Apps zeigen damit rechtzeitig einen deutlichen Update-Hinweis, statt hinter der Sperre „Server nicht erreichbar“ zu melden. Alte Apps ignorieren das Feld.
- **Gedächtnis: Schnappschüsse nur auf ausdrückliche Anfrage in recall (2807):** Schnappschüsse bleiben wie bisher aus
  recall und dem Hook-Kontext ausgeschlossen. Nennt eine Anfrage über das MCP-Werkzeug recall „Schnappschuss“, „Nickerchen“ oder „nap“ (oder den
  eingestellten Optionsnamen), sind sie ausnahmsweise Treffer; dann zählt der Abruf nicht und der Schattenmodus bleibt
  außen vor. REST und Hooks kennen die Ausnahme nicht. wake ist unverändert.
- **Gedächtnis: remember hilft bei Schlagworten (2807):** Ein unbekanntes Schlagwort (oder Projekt/Art) wird weiter nicht
  angelegt, die 400-Antwort nennt jetzt aber den ähnlichsten vorhandenen Wert (`aehnlichste`) und bei Schlagworten den Weg,
  ein neues anzulegen (`update_database_schema` mit `add_options`, `neu_anlegen`). Hat eine neue Erinnerung keine oder nur
  sehr allgemeine Schlagworte (Projektname, in ≥ 10 % der Zeilen), liefert die Antwort `schlagwort_vorschlaege` aus den
  ähnlichsten Erinnerungen und einen Hinweis; es wird nichts umgetaggt. Keine neuen Parameter.
- **Gedächtnis: Schnappschüsse früherer Tage werden verdichtet (2807):** Beim nächsten `nap` legt Saga für jeden früheren
  Tag (Zeitzone des Kontos) mit mindestens zwei Schnappschüssen eine Erinnerung „Tageszusammenfassung JJJJ-MM-TT“ an
  (Art „Episode“, falls es die Option gibt, nie ein Schnappschuss): offene Fäden ohne (fast) gleiche Zeilen, letzter
  Gedanke, Stimmungsverlauf, Orte, Verweis auf die Original-IDs; Projekt und Schlagworte stammen aus den Originalen.
  Die Originale des Tages werden archiviert (nie gelöscht), nur der neueste des Tages bleibt sichtbar; der neueste
  Schnappschuss insgesamt, den `wake` zeigt, wird nie archiviert. Ohne Sprachmodell, ein zweiter Lauf ändert nichts,
  höchstens 7 Tage je `nap` (Altbestand wird nach und nach abgebaut), ein Fehler hier lässt `nap` nie scheitern. Keine
  Migration, keine neuen Parameter. Die Zahl „anzahl“ in `wake` sinkt dadurch, weil archivierte Schnappschüsse nicht mehr zählen.
  Tageszusammenfassungen kommen wie Schnappschüsse nicht in `recall` (nur das MCP-Werkzeug auf ausdrückliche Anfrage).
- **Gedächtnis: Pflichtfelder für remember (2626, [docs/MEMORY.md](docs/MEMORY.md) §1.2/§5):** Unter
  Einstellungen › Gedächtnis lässt sich je Konto (für die gebundene Datenbank) festlegen, welche der Felder Projekt,
  Art, Schlagworte, Wichtigkeit, Valenz und Erregung Pflicht sind. Fehlt eines, legt `remember` (MCP und REST) nichts
  an und antwortet mit 400 `missing_fields`, den fehlenden Feldern und den gültigen Optionen bzw. Zahlenbereichen.
  Ab Werk ist nichts Pflicht, bestehende Installationen verhalten sich unverändert; ein Feld ohne passende Spalte wird
  nicht verlangt. Gespeichert in `user_kv` (`memory.required`), keine Migration; das persönliche Backup trägt die
  Einstellung mit.
- **Adressbuch im Web: Rückfrage bei ungespeicherten Änderungen (2398):** Wer im Kontakt-Formular etwas geändert hat und
  es verlässt (Zurück, Abbrechen, „Zum Kontakt“, Escape, ✕ oder Klick neben die Einstellungen, einen anderen Kontakt
  öffnen, Tab schließen), bekommt erst „Änderungen verwerfen?“ mit „Weiter bearbeiten“ und „Verwerfen“. Ohne echte
  Änderung (nur Leerzeichen am Rand, Nummer anders geschrieben, leere Zeile, andere Reihenfolge) und nach dem Speichern
  kommt keine Frage. Der Einstellungsdialog bietet dafür `HKSettings.guard`, die Rückfrage selbst ist `HK.askDiscard`.
- **Formeln: vorheriger und nächster Eintrag (2373, [docs/APP-API.md](docs/APP-API.md) „Formeln“, Handbuch
  Datenbanken §6):** `prev(ausdruck, prop("Sortierung"))` und `next(…)` rechnen einen Ausdruck im Nachbar-Eintrag,
  z. B. Verbrauch eines Zählers mit `prop("HT") - prev(prop("HT"), prop("Ablesedatum"))`. Sortiert wird aufsteigend
  wie die Tabelle, ohne zweites Argument gilt die Reihenfolge der Tabelle ohne Sortierung; kein Nachbar → leer. Gezählt
  wird die ganze Datenbank (ohne Filter, Vorlagen, Archiv), mit den Rechten der anfragenden Person; nur auf
  öffentlichen Seiten zählen bei einer gefilterten Ansicht allein die gezeigten Zeilen. Schema-Feld
  `rowdep` (vom Server): Das Web lädt die Ansicht nach einer Änderung neu, weil sich auch andere Zeilen ändern können.
- **MCP: Eintrags-Vorlagen anlegen und ändern (2732, [docs/API.md](docs/API.md) „MCP-Server“):** `update_database_schema`
  nimmt `add_templates` (Name, Symbol, Standardwerte per Eigenschaftsname, Markdown-Inhalt) und `update_templates`
  (Vorlage per ID oder Name, nur angegebene Felder). Gespeichert wird wie mit „+ Neue Vorlage“ im Web, nur als
  Eigentümer der Datenbank; gelöscht wird nichts. `query_database` nennt je Zeile auch das Symbol (`icon`).
- **Gedächtnis: Kurzfassung und voller Kontext getrennt (2691, [docs/MEMORY.md](docs/MEMORY.md) §2/§5):** `remember`
  nimmt `details` (Markdown, bis 50 000 Zeichen). Daraus wird der Seiteninhalt der Erinnerung, mit Verlauf wie jede
  Seite, und die Spalte „Inhalt“ bleibt eine Kurzfassung. Der Seiteninhalt wird mit eingebettet und vom Trigramm-Rückfall
  durchsucht; ändert man nur ihn, wird die Erinnerung neu eingebettet. `recall` mit `voll: true` liefert ihn als
  `details` (bis 8 000 Zeichen). `remember` gibt Hinweise, blockiert aber nie: bei langem `inhalt` ohne `details` und bei
  zu allgemeinem Titel (nur ein aussagekräftiges Wort oder nur Wörter, die im Gedächtnis ohnehin überall
  stehen). Im Web brechen lange Text-Eigenschaften in der Eigenschaften-Ansicht eines Eintrags jetzt um.
- **Gedächtnis: recall zweistufig und Spezifität gegen Dauerbrenner (2679, [docs/MEMORY.md](docs/MEMORY.md) §4/§5):**
  recall liefert jetzt Überschriften (Titel, `kurz` mit höchstens 160 Zeichen, Art, Datum, Score), bis zu 10 statt 5.
  Den vollen Inhalt holt man gezielt mit `get_page` oder für alle mit `voll: true`. Relevanz zählt relativ zum
  Durchschnitt aller Erinnerungen für die Frage (`spec`): Was fast jede Erinnerung teilt, etwa das Projekt, hebt keine
  mehr heraus. Frische, Häufigkeit, Wichtigkeit und Projekt wirken erst bei spezifischer Relevanz, und Treffer weit
  hinter dem besten fallen weg. Beim Trigramm-Rückfall wiegen seltene Wörter mehr. **Gezählt wird nur noch über
  `recall_used`**, nicht mehr beim Auftauchen. Erinnerungen, die oft auftauchen, ohne gemeldet zu werden, bekommen einen
  Abzug. Kalibrierung: richtige Erinnerung auf Platz 1 in 92 % statt 78 % der Fragen, 0,14 statt 0,94 Fehltreffer je Frage.
  Hooks und MCP-Clients brauchen keine Änderung (`kontext` zeigt die Kurzfassung); wer `inhalt` aus der REST-Antwort liest,
  setzt `"voll": true`.
- **Gedächtnis Stufe 3: Schattenmodus Phase 1 – nur messen (2603, `memory2`, [docs/MEMORY.md](docs/MEMORY.md) §12/§13):**
  ab Werk aus; unter Einstellungen › Gedächtnis (`PUT /api/account/memory {"shadow": true}`) eingeschaltet rechnet jeder
  gezählte recall mit, was Verknüpfungen zwischen Erinnerungen am Ergebnis ändern würden – **die Antworten bleiben
  byteweise gleich**. Migration 43 (`mem_link`, `mem_trace`, `mem_link_log` für Phase 2). Verknüpfungen entstehen
  „ähnlich“ (beste 5 Nachbarn, Kosinus ≥ 0,55; Nachziehen beim Einschalten und `python run.py gedaechtnis verknuepfen`),
  „gemeinsam“ (Paar in ≥ 3 recalls binnen 30 Tagen) und über das neue MCP-Werkzeug `recall_used` – nur das verstärkt
  Gewichte; ohne Auslösung sinken sie lazy bis zur Untergrenze (nichts wird vergessen). Ausbreitung ≤ 2 Schritte mit
  Hub-Dämpfung, nie über sensible Zeilen oder Schnappschüsse, Obergrenze 2 000 Zeichen nur gezählt. Spuren 30 Tage, nie
  der Fragetext (HMAC + ≤ 8 Stichworte), „Spuren löschen“ (`forget_traces`). Auswertung `shadow_report` (MCP) bzw.
  `GET /api/v1/memory/shadow`. Graph: `mem` mit `core`, `snap`, `shadow`, `links`, `hits24`, Live-Ereignis mit
  `schatten` (§10.4). Persönliches Backup nimmt nur den Schalter mit, Konto löschen alles. Vektoren
  `tests/vectors/memory_shadow.json`, Reihe `tests/gedaechtnis_schatten.py`, Rig `tests/graph_schatten_rig.py`.
- **Gedächtnis Stufe 3: Nickerchen und Aufwachen (2601, `memory2`, [docs/MEMORY.md](docs/MEMORY.md) §11):** das Modell
  legt bei der Verabschiedung und nach großen Runden mit `nap` (MCP und `POST /api/v1/memory/nap`) einen Schnappschuss
  ab – eine Zeile mit der Art-Option „Schnappschuss“ (Saga legt sie nie an; fehlt sie: `unknown_option`, nichts
  angelegt): Stimmung mit Valenz/Erregung, bis zu 5 offene Fäden, letzter Gedanke, Ort, in der Kontosprache, höchstens
  1 200 Zeichen. Nichts wird gelöscht. `wake` (MCP und `GET /api/v1/memory/wake`, dazu `wake` in `GET /api/v1/memory/core`)
  sagt „Letztes Nickerchen: vor 2 Tagen, 5 Stunden. Seitdem 7 Seiten geändert.“, liefert den neuesten Schnappschuss und
  den Tagessatz aus „Heute“; der `kontext` für den SessionStart-Hook enthält den Aufwach-Teil (Skript unverändert).
  Schnappschüsse sind aus recall, `aehnlich` und dem Schattenmodus ausgeschlossen – schon vor der Kandidaten-Grenze.
  Neue Spalte „Sensibel“ (Kontrollkästchen, `remember` nimmt `sensibel`). Vektoren `tests/vectors/memory_nap.json`,
  Reihe `tests/gedaechtnis_schlaf.py`.
- **Gedächtnis: `remember` nennt fehlende Angaben (2620, [docs/MEMORY.md](docs/MEMORY.md) §5/§6):** die Antwort
  (REST und MCP) enthält `fehlt` (Projekt, Art, Schlagworte, Wichtigkeit, Valenz, Erregung – nur mit passender Spalte),
  die gültigen `optionen` der fehlenden Auswahlfelder (ohne „Schnappschuss“) und einen Hinweis zum Ergänzen per
  `update_row`; nichts wird abgelehnt. Die Werkzeug-Beschreibung bittet, diese Felder möglichst immer mitzugeben.
- **Gedächtnis Stufe 3 in der Weboberfläche (2601/2603, [docs/MEMORY.md](docs/MEMORY.md) §10.4):** Graph – Ich-Kern
  und gerade (≤ 30 min) abgerufene Erinnerungen „bewusst“ (voll, Ring in `--gr-mem`), der Rest „unterbewusst“ (blasser),
  Schnappschüsse kleiner und gedimmt (Text nur beim Überfahren); im Schattenmodus Verknüpfungen als eigene Kanten
  (Breite/Deckkraft nach Gewicht in 5 Bändern, „gemeinsam“ gestrichelt, Feder nach Gewicht) und „wäre aufgetaucht“ der
  letzten 24 h als gestrichelter Ring (`--gr-mlink`/`--gr-shadow` hell/dunkel), live nach einem recall (ruhig bei weniger
  Bewegung), Schalter „Verknüpfungen (Schattenmodus)“/„Schatten-Treffer“, Legende, Karte mit Zahlen. Einstellungen ›
  Gedächtnis: Spalte „Sensibel“, Block „Nickerchen“ (Zahl und letzter Schnappschuss, Hinweis bei fehlender Option) und
  „Schattenmodus (Probelauf)“ mit Schalter, Stand „n Verknüpfungen · m Spuren“, „Wird aufgebaut …“ und „Spuren löschen“.
  Reihen `tests/browser_graph_schatten.js`, `tests/browser_gedaechtnis.js`.
- **Kollegin: Diktat über den Server (2274 K-F, `aistt1`, [docs/APP-API-KI.md](docs/APP-API-KI.md) §15):** Admin ›
  KI-Assistent › „Diktat“ trägt einen Whisper-kompatiblen Dienst ein (faster-whisper, whisper.cpp …; ab Werk aus, ohne
  „Cloud erlauben“ nur Adressen im eigenen Netz, Cloud nur über https). `POST /api/ai/transcribe` nimmt eine rohe
  Ogg/Opus- oder WAV-Aufnahme (≤ 60 s, 2 MiB) und reicht sie nur durch: im Speicher, nie auf der Platte, nie im Log, nie
  im Verlauf; festgehaltene IPs (Schutz vor Umbiegen per DNS), keine Metadaten-Adressen, keine Weiterleitungen; je Person
  1 gleichzeitig, 30/Stunde, 120/Tag, serverweit 2; kommt der Körper nicht in der Lesefrist ganz an (20 s, mit
  `Content-Length` bis 60 s bei mindestens ~32 KB/s), 408 `slow` – zählt wie ein Versuch, ein hängender Upload hält keinen Platz. Nur mit Fähigkeit `ai` und Einwilligung, nie mit API-Schlüssel;
  Schalter „Diktat nur auf dem Gerät“ (`ai_prefs.dictation`) sperrt den Server-Weg. `GET /api/ai/status` → `stt` mit
  fertigem Satz, wohin die Aufnahme geht (Heimnetz bzw. Internet mit Anbieter und Land, du/Sie). Diktierte Aufträge
  (`POST /api/ai/jobs` `input: "dictation"`) tragen die Herkunft „Diktiert“, bei Anweisungen an die KI mit Warnung, und
  lassen sich nie aus einer Mitteilung freigeben. Messwert im Pool `stt` (zählt nicht ins Kontingent). Vertrag für die
  Apps inkl. Mac-Hülle `dictate`, Vektoren `tests/vectors/stt_contract.json`, Tests `tests/kollegin_diktat.py`.
  **Hinter nginx** für `/api/ai/transcribe` `proxy_request_buffering off` setzen (Anleitung, Abschnitt Reverse-Proxy).
- **Kollegin: Diktat im Web (2274 K-F, `aistt1`):** Knopf „Diktieren“ (44 px) im Eingabefeld des Ortes „Saga“ (Frage und
  „Als Auftrag“, nicht beim Teilen) – nur über den Server (keine Web Speech API), in der Mac-Hülle mit Fähigkeit
  `dictate` auf dem Mac. Der erste Tipp zeigt nur, wohin die Aufnahme geht (`stt.notice`); die Zeile steht auch während
  der Aufnahme (Zeit, Pegel, „Fertig“/„Abbrechen“, harte Grenze 60 s). Ogg/Opus bzw. WAV 16 kHz (whisper.cpp ohne
  ffmpeg), nur im Speicher. Der Text landet an der Schreibmarke und wird nie gesendet; als Auftrag gesendet trägt er
  `input: "dictation"` – Plan-Karte „Diktiert“ mit Mikrofon, bei Anweisungen an die KI ⚠ + Warnung. Fehler lassen den
  Text stehen; ist das Feld voll, kommt der Text bis zur Grenze hinein und ein Hinweis. Geht die Seite in den
  Hintergrund, wird die Aufnahme verworfen (nichts erkannt, nichts hochgeladen). Einstellungen › Saga: „Diktat nur auf
  dem Gerät“ (unter „Tageszeile auf Heute“). Reihe `tests/browser_kollegin_diktat.js`.
- **Kollegin: Einstiege – Teilen → Auftrag (2275 K-G, `aishare1`, [docs/APP-API-KI.md](docs/APP-API-KI.md) §14):**
  `POST /api/ai/jobs` mit `source: "share"` und `shared {text, url, title, from}` (Text bis 20 000 Zeichen, ans Modell
  höchstens 4 000; die Adresse ruft der Server nie ab). Geteiltes ist fremder Inhalt (K17, RT-16): eigener Block im
  Datenrahmen, nie die Bitte; Kontext nur aus den eigenen Worten und dem Titel. Plan mit `origin` („Angeregt durch:
  geteilten Inhalt (host)“) und Warnung `warn`, wenn der Inhalt Anweisungen an die KI enthält (Erkennung ohne Modell,
  `saga/ai_origin.py`, 5 Sprachen, EV-25-Vektoren `tests/vectors/share_hint.json`). Nur mit Fähigkeit `ai_act`
  (RT-17), jeder Bearer-Schlüssel 403. Kein „braucht dich“ beim Anlegen, nie `approve` aus Mitteilung/Widget/Siri
  (`act approve` → 409). `/api/ai/status` `share_notice` (du/Sie). Vertrag und Vektoren für die Apps:
  `tests/vectors/share_contract.json`; Siri nutzt `/api/ai/thread` und `sentence` aus `/api/ai/today` (§13.1 freigegeben).
- **Web: Teilen-Ziel der PWA (2275 K-G, [docs/APP-API-KI.md](docs/APP-API-KI.md) §14.5):** installiert teilt man
  Texte und Links an Saga (Manifest `share_target`, immer POST). Der Service Worker fängt `POST /share` ab und hält den
  Inhalt einmal lesbar höchstens 10 Minuten im Browser – der Text steht nie in einer Adresse oder im Zugriffs-Log; ohne
  Service Worker antwortet der Server `303 /saga?share_failed=1`, ohne den Inhalt zu lesen. Im Ort „Saga“: „Als Seite
  speichern“ (Eingang) · „Als Aufgabe speichern“ (auch ohne KI, neu `POST /api/capture` mit Sitzung) · „{Name} soll sich
  kümmern …“ (Zeile „Geteilt: host ×“ und Hinweis, wohin der Text geht). Die Plan-Karte zeigt die Herkunft und bei
  Anweisungen im geteilten Inhalt ⚠ + Warnung (auch im Detail). Nach der Anmeldung geht es mit dem Geteilten weiter.
- **Gedächtnis Stufe 2: recall/remember (2581, `memory1`, [docs/MEMORY.md](docs/MEMORY.md)):** jede Person bindet unter
  Einstellungen › Gedächtnis *eine eigene* Datenbank als Gedächtnis und eine Seite als Ich-Kern (`GET/PUT
  /api/account/memory`, Spalten nach Namen, Gewichte/Schwellen je Konto). `POST /api/v1/memory/recall` holt die bis zu
  5 passendsten Einträge nach Bedeutung (Embeddings) bzw. ohne Endpunkt nach Trigramm-Ähnlichkeit – Bewertung aus
  Relevanz, Frische (Halbwertszeit 30 Tage), Häufigkeit, Wichtigkeit und Projekt mit Relevanz- und Score-Tor
  (Vektoren `tests/vectors/memory_score.json`; Schwellen nach Kalibrierung mit bge-m3: Relevanz 0,45, Score 0,375); `POST /api/v1/memory/remember` legt an (unbekannte Auswahl-Werte werden
  gemeldet, nicht angelegt; `aehnlich` ab 0,90), `GET /api/v1/memory/core` liefert den Ich-Kern. Neuer Token-Bereich
  `memory`, MCP-Werkzeuge `recall`/`remember` (nie für die Kollegin), Ausgaben im `saga-data`-Rahmen, 60 recall/min je
  Token. Abrufe zählen sofort in der neuen Tabelle `mem_vec` (Migration 42) und erscheinen gebündelt höchstens alle
  10 min in den Spalten „Abrufe“/„Letzter Abruf“ – ohne `rev`/„zuletzt geändert“, Version, Live-Ereignis oder Webhook.
  Admin › KI › Embeddings (`/api/ai/embed`, Verbindungstest): eigener Endpunkt getrennt vom Chat-Anbieter, Ollama nativ
  mit `keep_alive` (Standard 30 min) oder OpenAI-kompatibel, Netz-Schutz wie beim KI-Endpunkt; Einbetten im
  Hintergrund (entprellt, Papierkorb/Löschen räumt auf, Modellwechsel rechnet neu) und `python run.py gedaechtnis
  einbetten [--konto …]`. Neue Abhängigkeit numpy. Claude-Code-Hooks `tools/claude-code/saga_hooks.py` (SessionStart:
  Ich-Kern, UserPromptSubmit: Erinnerungen; 1,5 s, nie blockierend) mit Anleitung [docs/CLAUDE-CODE-HOOKS.md](docs/CLAUDE-CODE-HOOKS.md).
- **Gedächtnis im Graph (2595, [docs/MEMORY.md](docs/MEMORY.md) §10):** mit gebundenem Gedächtnis wachsen oft
  abgerufene Erinnerungen im Graph (bis × 1,8, wie der Häufigkeits-Faktor), kürzlich abgerufene leuchten nach (klingt über
  24 h ab), und jeder recall (MCP oder REST) lässt die Treffer in offenen Graph-Ansichten der eigenen Sitzungen kurz
  pulsieren (bei „weniger Bewegung“ ein ruhiger Ring). `GET /api/graph` liefert dazu `mem {db, now, rows}` live aus
  `mem_vec` – nur für die eigene gebundene Datenbank, nie für freigegebene Seiten; Live-Ereignis `memory.recalled {ids}`
  nur an die Besitzerin, ohne Titel/Inhalte. Schalter „Gedächtnis hervorheben“ unter Graph › Einstellungen › Anzeige
  (Standard an), Legende „Kürzlich abgerufen“, Karte zeigt die Zahl der Abrufe.
- **Gedächtnis im Web (2581):** Einstellungen › Konto › **Gedächtnis** (`?settings=memory`, eigener Bereich nach „Saga“,
  auch wenn die KI für die Person aus ist): Schalter, Auswahl „Datenbank fürs Gedächtnis“ (nur eigene) und
  „Ich-Kern-Seite“, erkannte Spalten (gefunden / fehlt / falscher Typ, je Spalte ⓘ), Stand „n von m Einträgen
  eingebettet“ mit „Jetzt einbetten“ und Fortschritt, Hinweis beim Rückfall auf ähnliche Wörter; Fachwörter nur hinter ⓘ
  (`static/gedaechtnis.js`). Admin › KI-Assistent › **Embeddings**: Schalter, Anbieter (Ollama/OpenAI-kompatibel),
  Adresse, Modell, Schlüssel (nur „gespeichert ✓“, nie zurückgegeben), „Modell geladen halten“ (keep_alive, nur Ollama),
  Zeitlimits, Stand über alle Konten, „Verbindung testen“; Warnung, wenn der Endpunkt im Internet liegt („Erinnerungen
  verlassen dann den Server“), schon beim Tippen als Vorab-Hinweis. Klartexte de/en/es/ru/th.
- **Gedächtnis über verbundene Apps (2581):** der Bereich `memory` steht jetzt auch auf der OAuth-Zustimmungsseite
  („Gedächtnis“), als einziger **nicht vorausgewählt** – nur wer ihn anhakt, gibt etwa dem Claude-Connector `recall`/
  `remember`. Bestehende Verbindungen behalten ihre Bereiche (für das Gedächtnis einmal trennen und neu verbinden);
  `scopes_supported` nennt `memory`. Die Kollegin bleibt ausgeschlossen.
- **Kollegin: Tageszeile „Kurz gesagt“ auf „Heute“ (2271, `aitoday1`):** höchstens drei Dinge des Tages beim Namen
  (nächster Termin, wichtigste überfällige bzw. heute fällige Aufgabe samt Aufgabenquellen, ab 18:00 der erste Termin
  von morgen) und „Wartet auf dich“ für Aufträge – ohne Modell und ohne Netz beim Abruf berechnet, Termine nur aus dem
  Kalender-Speicher (kalt: sofort ohne Termine, `pending`, danach `ai.today.changed`). `GET/PUT /api/ai/today`,
  `POST|DELETE /api/ai/today/quiet` (✕ = Ruhe bis 05:00 Ortszeit auf allen Geräten, nach 3× ✕ in 14 Tagen einmal
  „Tageszeile ausblenden?“), Widget `GET /api/app/today?line=1&tz=`; ETag/304, Live `ai.today.changed {v}`, stiller
  Widget-Push bei Ruhe/Schalter und Aufträgen in/aus „Wartet auf dich“. Nur mit Fähigkeit `ai`, ohne Einwilligung;
  Bearer-Schlüssel 403. Neuer Zug `day` in den Bausteinen (de/en/es/ru/th, Plural `{n:a|b|c}`), Uhrzeiten wie im
  Kalender. Vektoren `tests/today_vectors.json` (`tools/today_vectors.py gen|check`) für Web/iOS/Android, Export in
  „Meine Daten“, Messung `tools/perf/kollegin_heute.py` (docs/APP-API-KI.md §13).

- **Mitteilungen von der KI zu Aufträgen** (2270 K-C, Abbruchpunkt B, ohne Migration): Braucht ein Auftrag die Person,
  ist er erledigt oder hat er nicht geklappt, meldet sich Saga in der Glocke und als Mitteilung – auf dem Sperrbildschirm
  und bei Push-Diensten nur neutral („Marin · KI – Rückmeldung“, „In Saga ansehen“), Titel und Ergebnis nur
  Ende-zu-Ende verschlüsselt. Knöpfe direkt in der Mitteilung: „Passt, los“ (nur eigene, rückgängige Schritte),
  „Rückgängig“, „Später“ (in 3 Stunden, höchstens zweimal) und „Gerade nicht“ (Ruhe bis 7:00); jeder Knopf mit einem
  Einmal-Token, nach einer Planänderung öffnet sich Saga statt still etwas auszuführen. Kein Push, wenn der Auftrag
  gerade erst freigegeben wurde (60 s), bei „Nicht stören“ zählt die Sammelmeldung „2 Rückmeldungen von Marin“ mit, nie
  über ntfy-Inhalte oder VoIP. Einstellungen: „Inhalt in Mitteilungen“, Bereich „jobs“ in den Mitteilungen,
  `notify_quiet_until` in `/api/ai/prefs`. Schnittstelle: docs/APP-API.md „Push-Nutzlast 3 und Aufträge (`jobpush1`)“,
  docs/APP-API-KI.md Abschnitt 12, Vektoren `tests/vectors/push_kollegin.json`; gemeinsame Bausteine `job.state`,
  `job.created` und `ai_saga.set_quiet/quiet_until` (auch für die Tageszeile). (2270)
- **Mitteilungen der KI zu Aufträgen im Web** (2270 K-C): Rückmeldungen zu Aufträgen stehen in der Glocke mit dem
  Satz des Servers und dem Bild der KI (nie gebündelt, ein neuer Eintrag ersetzt den alten) und führen direkt zum Auftrag
  (`/saga?tab=jobs&job=<id>`, auch `saga://job/<id>`). Browser-Mitteilungen zeigen Titel und Ergebnis nur, wenn der
  Server sie mitschickt, und nur die Knöpfe „Später“, „Gerade nicht“ und „Ansehen“ – „Passt, los“ und „Rückgängig“ gibt
  es im Browser nie; ist ein Knopf veraltet, öffnet sich der Auftrag. Die Desktop-App meldet mit neutralem Titel. Neu in
  Einstellungen › Saga: „Mitteilungen von {Persona}“, „Inhalt in Mitteilungen“ (wenn entsperrt / nie) und „Ruhe bis
  7:00 · Wieder an“. (2270)
- **Tageszeile „Kurz gesagt“ auf „Heute“ im Web** (2271 K-D): Unter der Lagezeile nennt eine Zeile bis zu drei Dinge
  beim Namen (nächster Termin, überfällige bzw. heute fällige Aufgabe), darunter „Wartet auf dich“ mit Weg zu Saga ›
  Aufträge. Tippen öffnet nur (hebt die Aufgabe hervor), hakt nie ab. ✕ = „Gerade nicht“ bis morgen früh auf allen
  Geräten, an der Stelle die Pille „Ruhe bis morgen · Wieder an“; nach dem dritten ✕ einmal die Frage „Tageszeile
  ausblenden?“. ⋯ mit „Tageszeile ausblenden“ und „Warum sehe ich das?“, Schalter in Einstellungen › Saga. Ohne KI-Marke,
  ruhiger Tag ohne Element, ohne KI-Fähigkeit und bei älterem Server nichts; Live-Abgleich über `ai.today.changed`.
- **Kontakte ins Adressbuch des Handys** (Bugs-DB 2027b, Doku): Anleitung (de/en/es) und `docs/APP-API.md` beschreiben
  „Zu Kontakten hinzufügen“ in den Apps – einzeln, ohne Kontakte-Berechtigung, ohne Abgleich, ohne Saga-Adresse.
- **Aufträge an die KI (Kollegin, Abbruchpunkt A)** (2267 K-B): Im Ort „Saga“ gibt es den Reiter „Aufträge“. Eine Bitte
- **Widgets sofort aktuell** (Bugs-DB 2188, ohne Migration): Ändert sich etwas, das ein Homescreen-Widget zeigt (Titel,
  Titelbild, Unterseiten, Datenbank-Zeilen, Aufgaben – auch von einem anderen Gerät oder im Widget selbst), schickt Saga
  den Geräten der Person einen **stillen Push ohne Inhalt**, und die Widgets laden neu. Welche Seiten als Widget liegen,
  meldet die App (`PUT /api/app/widgets`, nur Kennungen). Gedrosselt je Gerät (höchstens alle 60 s, 6 je Stunde),
  gebündelt, nie über VoIP, ntfy oder den Browser; Apple-Weg direkt und über das Push-Relais gleich (`background`,
  `apns-expiration 0`). Dazu `GET /api/app/page/{id}` für die Seiten-Karte und `cover_v`/`updated` in `/api/app/pages`
  (Titelbild nach Versionsschlüssel zwischenspeichern). Häkchen im Widget melden die Zeile jetzt auch an offene
  Tabellen. Schnittstelle: docs/APP-API.md „Widgets sofort aktuell“.
- **Aufträge an die KI (Kollegin, Abbruchpunkt A)** (2267 K-B): Im KI-Bereich gibt es den Reiter „Aufträge“. Eine Bitte
  („Erinnere mich Freitag an die Grillkohle“, „Trag auf Sommerfest ein, dass Ben die Kohle bringt“) wird zu einem
  Plan: feste Schritte mit Klasse (rückgängig / nur löschbar / endgültig), „Ich lese dafür: …“ und den Knöpfen
  „Passt, los · Ändern · Lieber nicht“. Erst nach dem OK trägt Saga ein (Aufgabe, Seite, Termin) und meldet sich mit
  dem Ergebnis zurück – jede Änderung mit „Rückgängig“; wurde das Ziel inzwischen geändert, zeigt Saga die alte
  Fassung, statt zu überschreiben. Liste in 4 Gruppen mit Detail und Protokoll. Admin › KI-Assistent › Aufträge:
  Fähigkeitsstufe (Pläne / nur Rezepte / nur Antworten), Rezepte, Selbsttest. Pläne kommen als JSON nach Schema
  (Ollama `format`, OpenAI `response_format`; sonst Zeilenformat), der Server prüft jeden Schritt. Schnittstelle:
  docs/APP-API-KI.md Abschnitt 10; API-Token (`sga_`, MCP) erreichen `/api/ai/jobs` nie (403).
- **Aufträge im Ort „Saga“** (2.6 W2, Abbruchpunkt A zusammengeführt): Der Ort „Saga“ hat die Reiter **Gespräch /
  Aufträge**; der Reiter „Aufträge“ ist aus dem KI-Bereich der Seiten dorthin gewandert (dort bleiben „Frag deine
  Seiten“ und die Seiten-Hilfen). Im Gespräch macht der Umschalter **„Als Auftrag“** aus der Bitte einen Auftrag: die
  Plan-Karte erscheint im Verlauf (dieselbe wie im Detail – es gibt nur ein Freigabe-Muster), danach die Rückmeldung mit
  „Rückgängig“ und „Ansehen“ (öffnet den Auftrag im Reiter „Aufträge“). Nach dem Neuladen zeigt der Verlauf jeden
  Auftrag im jetzigen Stand. Englisch heißen Aufträge jetzt **„Jobs“** (Aufgaben bleiben „Tasks“), Spanisch weiter
  „Encargos“. Schnittstelle: `POST /api/ai/jobs` mit `thread: true`, docs/APP-API-KI.md Abschnitt 11.7.
- **Gjallarhorn ab Werk an – Anrufe laufen über den eingebauten Knoten** (2263-4, Entscheidung 24.11., Frage 3, nach der
  Messreihe 2263-9): Große Gruppenanrufe (bis 16 mit Video / 50 nur Ton über den eingebauten Knoten, 25 / 50 über einen
  Knoten mit UDP) sind jetzt Standard. **Beim Update:** Auch ein gespeichertes „aus“ von 2.5 gilt als an, solange der
  Admin den Schalter nicht ab 2.6 bewusst gesetzt hat (Merker `horn_on_y`, wie bei „Alle Anrufe über Knoten“). Damit
  laufen auch **Anrufe zu zweit (1:1) über den eingebauten Knoten** (Grundsatz Y) – die Geräte sehen keine IP-Adressen
  mehr. Voraussetzung am Reverse Proxy wie bisher: eine Domain, Port 443, „Websockets Support“ an. Wer weiter direkt
  (Mesh) telefonieren will: Admin › Anrufe › „Große Gruppenanrufe über Gjallarhorn“ ausschalten und speichern.
  Ist kein Knoten bereit oder kann ein Gerät es nicht, läuft der Anruf wie bisher direkt.
- **Eigene Logos bei Lesezeichen** (Bugs-DB 1530, ohne Migration): Im Formular „+ Lesezeichen“ (Einstellungen ›
  Lesezeichen bzw. ✎ an der Kachel) gibt es die Zeile **Logo**: ein eigenes Bild hochladen (PNG, JPEG, GIF oder WebP,
  höchstens 2 MB – SVG nicht, Saga nimmt SVG beim Hochladen generell nicht an), mit Vorschau, **Ersetzen …** und
  **Entfernen**. Das Logo gewinnt vor dem Symbolnamen und erscheint überall, wo das Lesezeichen steht: Liste in den
  Einstellungen, Kacheln auf „Heute“ und in allen Apps (iOS/iPadOS/Mac, Android, Linux – ohne App-Update, sie laden
  `icon_url`). Gespeichert wird es wie ein Seiten-Symbol als `/files/<id>` im Feld `icon`; erlaubt ist nur ein **eigenes**
  hochgeladenes Bild (fremde Datei-IDs, Nicht-Bilder, SVG → 400). Ausgeliefert als kleines PNG über
  `GET /api/bookmarks/<id>/logo?v=…` (nur für das eigene Konto, sonst 404). Das Aufräumen alter Dateien lässt Logos
  stehen; ein persönliches Backup nimmt Logo und Symbolnamen beim Einspielen jetzt mit (bisher fiel das Symbol weg).
  Kleinigkeit nebenbei: `Enter` auf einem Knopf im Lesezeichen-Formular (z. B. „Abbrechen“) speichert nicht mehr.
- **MCP: `update_row` ändert auch das Symbol** (Bugs-DB 2448): neues Feld `icon` (Emoji oder Saga-Siegel, leerer
  Text entfernt es) – wie bei `create_row`. Gesperrte Einträge antworten wie im Web mit 423.
- **Sprechring nur noch in Gruppen** (Bugs-DB 2125, Web inkl. Mac-Hülle/Linux): Der grüne Ring um Bild bzw. Profilbild
  erscheint nur, wenn mindestens drei verschiedene Personen im Anruf sind – im 1:1 (Mesh und über den Knoten) wirkte er
  nur wie Umgebungslicht. Eigene Begleitgeräte zählen nicht als weitere Person; kommt eine dritte Person dazu, erscheint
  der Ring, geht sie, verschwindet er wieder. Sprecher groß, Lautsprechersymbol, Vorlesetext „spricht“ und die Markierung
  in der Teilnehmerliste bleiben. Regel in `static/meeting.js` (`speakRingOn`), gemeinsame Testvektoren `speakRing` in
  `tests/meeting_vectors.json` (dieselben Fälle prüfen iOS und Android).
- **Push-Relais und Apple-Mitteilungen Ende-zu-Ende** (Bugs-DB 2262, Feature `pushrelay1`, **Migration 39**:
  `push_sub.topic`, Bestand leer): Fremde Saga-Server können Mitteilungen an die Saga-App aus dem App Store schicken,
  ohne eigenen APNs-Schlüssel – über das Push-Relais. Die Nutzlast ist Ende-zu-Ende zwischen Server und App verschlüsselt
  (RFC 8291 wie Web Push, aufgefüllt auf 512/1024/2048 Byte); Relais und Apple sehen nur Gerätetoken, Steuerköpfe,
  undurchsichtige collapse-id und „Saga – Neue Mitteilung“ (Loc-Keys), nie Namen oder Texte. Apps ab 2.6 schicken im
  APNs-Abo `keys` und `topic` mit; der eigene APNs-Weg ist dann verschlüsselt, wenn der Admin-Schalter „Ende-zu-Ende
  verschlüsseln“ an ist (**Standard aus** bis zum Gerätetest – bestehende Server behalten nach dem Update ohne Eingriff
  den Klartext auf dem eigenen Weg; das Relais ist immer verschlüsselt). Eigener Schlüssel geht für sein Bundle vor, andere Bundles laufen über das Relais; Abos
  ohne Schlüssel (Apps 2.5) nie über das Relais. `apns-push-type` wird je Art gleich geplant (`alert`, `background`,
  `voip` nur für klingelnde Anrufe – nie für Aufträge der Kollegin), Anrufe haben eine eigene Ratenstufe und gehen in der
  Warteschlange zuerst. **Relais weg:** neues Ergebnis `hold` – Abos bleiben (keine Fehler gezählt), Aufträge warten bis
  zu ihrer Lebensdauer, je Chat kommt danach nur der neueste Stand; Schutzschalter (15 s bis 300 s) bremst Web Push & Co.
  nicht; Admins bekommen nach 10 Minuten bzw. sofort bei Sperre eine Glocke `push.relay`. `/api/push` meldet
  `apns_e2e`, `apns_topics`, `apns_relay`, `devices[].via/e2e/hint`; neu `GET /.well-known/saga-push-relay`
  (Domain-Nachweis). Admin → Mitteilungen → **Push-Relais** (Zustand, Kennung, Fingerabdruck, Grenzen, „Jetzt prüfen“,
  „Schlüssel erneuern“, „Beim Relais abmelden“). `saga/fedsig.py` mit Parameter `tag` (Relais: `saga-relay/1`, Standard
  unverändert). Vertrag `docs/PUSH-RELAY.md`, Testvektoren `tests/vectors/push_e2e.json` (`tools/push_e2e_vectors.py`),
  Kurzfassung in `docs/APP-API.md`. Tests `tests/push_relais_vertrag.py`, `tests/fakerelay.py` (echtes Relais),
  `tests/push_relais_weg.py`, Ergänzungen in `tests/push.py` und `tests/anrufe_voip.py`.
  **Betrieb:** `SAGA_PUSH_RELAY_URL` (Standard leer = aus, bis der Name des öffentlichen Relais feststeht; `off` schaltet
  ab; nur https, http nur für Loopback), `SAGA_PUSH_RELAY_HOST` (Name für den Domain-Nachweis, sonst aus `BASE_URL`).
  Schlüssel des Servers in `setting push_relay` (verschlüsselt mit `SECRET_KEY`; geänderter `SECRET_KEY` = neue
  Anmeldung). Vor dem Update legt Saga wie gewohnt die Sicherung „vor-schema-39“ an.
- **Push-Relais-Dienst** (Bugs-DB 2262-2/-3): `relay/` (Starlette, ein Prozess, SQLite), eigenes Image
  `ghcr.io/<owner>/saga-relay` (CI wie gjallarhorn), Betrieb in `relay/README.md` und `relay/deploy/compose.yml`, Werkzeug
  `relay/relayctl.py`. Anmeldung mit Domain-Nachweis (sonst Freischaltung von Hand), Erlaubnislisten (kein Freitext im
  sichtbaren Teil, nur bekannte Push-Typen und Topics), Ratenstufen `neu`/`aktiv`/`eigen` mit eigenem Topf fürs Klingeln.
  Bei `429` ist `tier` der Stufenname; APNs-429 (`TooManyRequests`, gilt einem Gerätetoken) → `scope:"token"`,
  `retry_after` 60 – hält nur den Auftrag dieses Geräts an, nicht alle Mitteilungen und Anrufe des Servers (Bugs-DB
  2412, Vertrag 2262-1d); alle APNs-Plätze belegt → `scope:"apns"`, `retry_after` 5; `DELETE /v1/servers/me` eines
  gesperrten Servers → 403 `blocked`. Protokoll ohne Token und Nutzlast; `compose.yml` schreibt ins journald des Hosts,
  die Frist auf der Startseite kommt aus `relay.json` `log_days` (Standard 14) und gilt mit `MaxFileSec`/`MaxRetentionSec` auf
  dem Host (README „Protokolle“; Bugs-DB 2413). Sind die Apps (Topics) des Relais beim Server noch unbekannt, holt er
  `/v1/info` und hält die Mitteilung an, statt Fehler am Abo zu zählen; „Jetzt prüfen“/„Schlüssel erneuern“ sprechen ein
  ausgeschaltetes Relais nicht an. Tests `tests/relay_dienst.py`, `tests/push_relais_weg.py`.
- **Adressbuch – Server-Kern** (Bugs-DB 2027a, Schritte 2027a-1 bis -3, Feature `contacts2`): Kontakte mit eigenen
  Feldern „Name für mich“, Anrede (du/Sie), Grußform, Telefonnummern (E.164) und E-Mail-Adressen – für Personen aus
  gemeinsamen Chats und für selbst angelegte Kontakte. Neue Tabellen `contact`/`contact_addr` (Migration 38: je
  sichtbarem Chat-Kontakt ein Eintrag, einmalig beim Start). API `GET/POST /api/contacts`, `GET/PATCH/DELETE
  /api/contacts/{id}` (409 bei veraltetem Stand), `GET/PUT /api/contacts/settings` (Landesvorwahl für `0170 …`), Live
  `contacts.changed`; `contact_id` zusätzlich in `GET /api/chat/contacts` und in Kontakt-Treffern von `people`. Ein
  Kontakt vergibt keine Rechte, Saga-Adressen entstehen nur aus gemeinsamen Chats, das Adressbuch verlässt den Server
  nie; Nummern/Mails nie im Log (auch nicht der Suchbegriff im Zugriffs-Log). Person/Server weg: leere Kontakte gehen
  mit, solche mit eigenen Daten bleiben ohne Saga-Adresse. Persönliches Backup: `daten.json` → `contacts`, Einspielen
  ohne Dubletten. Vertrag in `docs/APP-API.md` („Kontakte“); Web und Apps folgen (2027a-4 bis -7).
  **Betrieb:** Die Erstbefüllung läuft einmal beim ersten Start mit Schema 38 und hält den Start so lange an (etwa
  0,25 ms je Chat-Kontakt, z. B. 47.000 in ~11 s); vorher legt Saga wie gewohnt die Sicherung „vor-schema-38“ an.
- **Adressbuch im Web** (Bugs-DB 2027a-4): Einstellungen › Arbeitsbereich › **Kontakte** (auch `?settings=contacts`).
  Liste mit Suche (Name, Mail, Ziffern der Nummer), Detail mit fester Saga-Zeile und „Nachricht“ (auch zu Personen
  anderer Server), Nummern als `tel:`-, Mails als `mailto:`-Links, Anrede (—/du/Sie) und Grußform; Bearbeiten (Name für
  mich, Anrede, Grußform, Nummern/Mails mit Typ Mobil/Privat/Arbeit/Sonstige), „Neuer Kontakt“, „Kontakt löschen“ mit
  Rückfrage, Landesvorwahl mit Vorschlag aus der Browser-Region. Wurde der Kontakt inzwischen anderswo geändert (409),
  bleibt die Eingabe stehen und der neue Stand wird übernommen; ein schon vergebener Wert bietet „Zum Kontakt“ an. Live
  über `contacts.changed`. Im Chat (Neue Unterhaltung, Mitglied hinzufügen) hat das Menü eines Kontakts zusätzlich
  „Kontakt bearbeiten …“. Neu `static/contacts.js`.
- **Adressbuch in den Apps, Anleitung und Handbuch** (Bugs-DB 2027a-5 bis -8): iOS/iPadOS (Einstellungen › Kontakte),
  Android (Einstellungen › Daten & Dienste › Kontakte) und Linux (Einstellungen › Kontakte) können, was das Web kann –
  Einzelheiten im CHANGELOG von saga-apps. Anleitung (`docs/ANLEITUNG.md`, `docs/en/GUIDE.md`, `docs/es/GUIA.md`):
  Abschnitt „Kontakte (Adressbuch)“ mit Datenschutz und Admin-Hinweis zur Erstbefüllung bei Schema-Stand 38, dazu
  „Persönliches Backup“ ergänzt; Benutzer-Handbuch neues Kapitel B20 „Kontakte“ mit Bildern aus Web und Apps;
  `docs/APP-API.md` „Kontakte“ um „Weichen für später“, `docs/APP-API-FED.md` §2 um den Satz, dass Adressbuch-Felder den
  Server nie verlassen.
- **Eigener Status in den Apps** (Bugs-DB 2029-9): iOS/iPadOS (2029-6), Android (2029-7) und Linux (2029-8) können
  jetzt, was das Web seit 2029-5 kann – Mein Status, Erreichbarkeit mit Ausnahmen, Status der Chat-Partner, Rückfrage
  vor dem Anruf, Anklopfen und stille Anrufe; dazu iOS-Fokusfilter „Saga-Status“ und Android „System-Nicht-stören
  übernehmen“ (nur Zustand, nie der Name). Einzelheiten im CHANGELOG von saga-apps. Benutzer-Handbuch B12–B14 um
  „Eigener Status“, Anklopfen und stille Anrufe ergänzt (mit Bildern), `docs/APP-API.md` um „Hinweise für Apps“.
- **Eigener Status im Browser** (Bugs-DB 2029, Schritt 2029-5 Teil A, Web): im Benutzermenü der eigene Status mit
  farbigem Punkt und dem, was gerade wirkt (Ablaufzeit, „Ruhezeit bis 7:00 – zählt als Nicht stören“, Im Anruf, „vom
  Gerät (Fokus)“); Dialog „Mein Status“ mit Verfügbar/Beschäftigt/Nicht stören, Dauer (1 Stunde, bis morgen 7:00, bis ich
  es ausschalte) und eigenem Text (80 Zeichen, Zähler); gleichzeitige Änderungen (409) werden still übernommen, andere
  Tabs/Geräte gleichen live ab. Einstellungen → Mitteilungen → „Erreichbarkeit“ mit allen Einstellungen und Ausnahmen
  (Personen per Suche, eigene Gruppen). Im Chat: Abzeichen am Profilbild der Liste und Zeile im Kopf („Nicht stören bis
  15:00 · Im Kundentermin“, „Im Anruf“, „Beschäftigt“), auch mit eigenem Online-Status aus; vor dem Anruf eine Rückfrage
  bei Nicht stören bzw. der Hinweis „… telefoniert gerade – dein Anruf klopft an.“; die Sammelmeldung `status.digest`
  erscheint als ruhige Meldung (nur Zahlen); bei eigenem Nicht stören keine Chat-Einblendungen und keine Mitteilungen der
  Desktop-Hülle. Neue Datei `static/userstatus.js`; Reihe `tests/browser_status.js` (Chromium und Firefox).

- **Eigener Status: Verfügbar / Beschäftigt / Nicht stören** (Bugs-DB 2029, Schritt 2029-1, Server): `saga/user_status.py`
  mit `GET/PUT /api/account/status` und `PUT /api/account/status/prefs` (Ende oder Dauer, Text bis 80 Zeichen, Herkunft
  manuell/Fokus, `ver` gegen gleichzeitige Änderungen), Ausnahmen für Personen und eigene Gruppen (höchstens 100),
  Live-Ereignis `status.changed` an die eigenen Geräte, abgelaufene Status setzt der Server alle 30 s zurück. Dazu die
  Entscheidungsstelle `reachability()` für die nächsten Schritte (Anrufe, Mitteilungen, Anzeige): Nicht stören vor
  Ruhezeit vor „im Anruf“ vor Beschäftigt; Wiederholungsanruf derselben Person binnen 180 s kommt durch. Standards nach
  den Empfehlungen, je Konto umstellbar. Fokus-Namen der Geräte speichert Saga nicht (RT-29). Neue Tabelle
  `user_status`, Migration 37 (`chat_call.hold`); geht mit dem Konto und ins persönliche Backup (Einstellungen und
  Ausnahmen). Noch ohne Wirkung auf Anrufe und Mitteilungen und ohne Oberfläche. Fähigkeit `userstatus1` in
  `/api/version`, `userstatus1` in `/api/chat/me`; Vertrag in `docs/APP-API.md` („Eigener Status“). Tests:
  `tests/reachability.py`, `tests/status_fehler.py`; Perf „Status: reachability“ (`limits.json`).
- **Eigener Status wirkt auf Mitteilungen, Sammelmeldung nach „Nicht stören“** (Bugs-DB 2029, Schritt 2029-3, Server):
  Ob eine Mitteilung aufs Gerät geht, entscheidet jetzt `reachability()` (Haken `push.REACH`, Art → Kanal) statt der
  eigenen Ruhezeit-Prüfung: bei Nicht stören (und Ruhezeit als geplantes Nicht stören) keine Mitteilung, die Glocke bleibt;
  Ausnahmen kommen durch; beim Zustellen wird erneut geprüft. Zurückgehaltene Anrufe (`chat_call.hold`) gehen nie als
  Anruf- oder VoIP-Mitteilung raus (iOS/CallKit). Beschäftigt „ohne Ton“ setzt `silent` (Web Push, APNs ohne Ton, ntfy
  leise). Ruhezeiten mit `quiet_dnd: false` wirken wie bisher. Endet Nicht stören (nicht die Ruhezeit), kommt genau
  einmal die Sammelmeldung `status.digest` ohne Namen („Während „Nicht stören“: 4 Nachrichten, 1 verpasster Anruf“) – live
  an die eigenen Verbindungen und als Mitteilung an die eigenen Geräte, in allen fünf Sprachen; auch bei zwei Geräten
  gleichzeitig, mehreren Prozessen oder Absturz mitten im Wechsel. Zähler in `user_kv` (`status_held`, nur Zahlen), keine
  Migration. Vertrag in `docs/APP-API.md` („Wirkung auf Mitteilungen und Sammelmeldung“, Nutzlast-Felder `silent`,
  `digest`). Tests: `tests/push.py`, `tests/status_fehler.py`.
- **Eigener Status bei Chat-Partnern und über Servergrenzen** (Bugs-DB 2029, Schritt 2029-4, Server):
  `POST /api/chat/presence` liefert zusätzlich `status {name: {s, until?, text?}}` (auch bei ausgeschaltetem Online-Status,
  nur bei gemeinsamem angenommenem Chat; Ende im 5-Minuten-Raster, Text nur bei selbst gesetztem Status und nur auf
  demselben Server, „im Anruf“ nur mit `show_call` und beidseitigem Online-Status), Live-Ereignis `chat.status` über das
  bestehende Abo; Haken `user_status.call_changed` für „im Anruf“ aus den Anrufen. Föderiert mit der Fähigkeit
  `userstatus1` (beide Seiten): Feld `st {s, until?, call?}` in `online`/`online.ev` – nie Text, Fokus oder Ausnahmen,
  eingehend weitere Felder verworfen. Verträge: `docs/APP-API.md` („Anzeige bei anderen“), `docs/APP-API-FED.md`
  (Abschnitt 11). Tests: `tests/chat_gelesen.py`, `tests/foederation_gelesen.py`.
- **Eigener Status wirkt auf Anrufe** (Bugs-DB 2029, Schritt 2029-2, Server): eine Anruf-Weiche (`calls.ring_gate`
  über `reachability()`) für 1:1 direkt, 1:1 über Knoten und Gruppen-Einladungen, lokal und über Servergrenzen. Nicht
  stören: der Anruf klingelt nicht und schickt keinen Push, die eigenen Geräte bekommen `call.quiet`, die anrufende Seite
  hört das Freizeichen bis zur Klingeldauer; Wiederholungsanruf binnen 180 s und Ausnahmen klingeln; Gruppen laden still
  ein (`quiet`). Im Anruf: Anklopfen (`waiting: true`, ohne Push), wenn alle aktiven Geräte `waiting1` melden, sonst
  besetzt wie bisher; „Nicht nerven“ – je Person ein Anklopfen je Gespräch, weitere Versuche sofort besetzt (`again`),
  Glocke ohne Push und nach dem Gespräch ein Push je Person. Haken für „Im Anruf“ bei anderen (`status.call`, 2029-4).
  Keine Migration (`chat_call.hold`). Vertrag in `docs/APP-API.md` („Anrufe und eigener Status“). Test:
  `tests/anrufe_status.py`.
- **Anklopfen und stille Anrufe im Browser** (Bugs-DB 2029, Schritt 2029-5 Teil B, Web): ein zweiter Anruf während
  eines Gesprächs klingelt nicht mehr und wird nicht mehr sofort abgewiesen, sondern erscheint als Leiste im Anruffenster
  („{name} klopft an“ mit „Beenden und annehmen“ und „Ablehnen“, dezenter Einmal-Ton); der Browser meldet dafür `waiting1`.
  Bei eigenem Nicht stören bzw. Ruhezeit zeigt `call.quiet` eine stille Leiste „Anruf von {name} – stumm“ mit
  „Annehmen“ – ohne Klingelton und Titel-Blinken; telefoniert man gerade in einem anderen Tab oder auf einem anderen
  Gerät, fehlt „Annehmen“ (Hinweis statt Knopf, sonst entstünden zwei Gespräche). Die anrufende Seite sieht „Klopft an …“ statt „Klingelt …“ und nach
  dem zweiten Versuch den Hinweis „… du hast schon angeklopft.“ (`again`). Test: `tests/browser_anklopfen.js`.
- **Kollegin: Bausteine, Stilprüfer und Persona-Form** (Bugs-DB 2268 K-H, Server + Web/Admin): `saga/ai_say.py` baut die
  Sätze der Kollegin aus festen Satzrahmen in Deutsch, Englisch, Spanisch, Russisch und Thai (`saga/say/`); das Modell
  füllt höchstens einzelne Lücken, ein regelbasierter Stilprüfer (P1–P13: Länge, Sprache, Anrede, Form, keine
  Gefühls- oder „Ich bin ein Mensch“-Behauptungen, keine Tat ohne Protokoll, kein Vorwurf, Fakten nur aus dem Material,
  Entwürfe ohne Unterschrift) fällt sonst auf den neutralen Satz zurück. Rückmeldungen entstehen nur aus dem
  Auftragsprotokoll. Admin › KI › Persona: neu Sprachform (sie/er/neutral, Standard sie), Lebhaftigkeit und
  Standard-Anrede; Einstellungen › Saga: Anrede du/Sie und eine ruhigere Stufe je Person. API: `GET/PUT /api/ai/prefs`,
  `style` in `/api/ai/status` (docs/APP-API-KI.md §9). Anrede und Stil kommen nie aus dem Chatverlauf (RT-41).
- **Runner `ai.task` für die Kollegin** (Bugs-DB 2266 K-A6, Server, Gerüst ohne Planer und ohne Oberfläche):
  `saga/ai_task.py` führt einen freigegebenen Plan Schritt für Schritt über die Werkzeug-Registry aus – je Schritt ein
  Werkzeugaufruf mit dem internen Tok des Auftrags, in der Hintergrund-Spur und mit KI-Einheiten im Pool „Aufträge“.
  Ist das Tageslimit erreicht, wird der Auftrag bis zum nächsten Tag zurückgestellt statt abgebrochen; ein laufender
  Auftrag darf einen Schritt überziehen. Wird eine Seite während des Auftrags nicht mehr geteilt, wartet er mit Grund
  auf die Person und schreibt nichts; Plan-Angaben, die nach der Freigabe verändert wurden, lassen ihn scheitern.
  Passwortwechsel nach der Freigabe oder „überall abmelden“ halten laufende Aufträge an (`revoke_user_logins` hält sie
  jetzt ausdrücklich an). Aufgaben- und Kalender-Schritte nur mit den Kennungen aus dem Plan; `check_plan` begrenzt
  Schritte (20), Ziele (40) und „Ich lese dafür“ (50) und meldet ungültige Angaben als Problem. Zwei Worker nach
  Lease-Ablauf schreiben einen Schritt höchstens einmal (Versuch im Stempel); stirbt der Server mitten im Aufruf, wird
  die Belegung bei der Wiederaufnahme genau einmal freigegeben. „Ich lese dafür“ steht im Auftrags-Protokoll
  (`job_event` `read`, nur Kennungen). Keine Migration. Tests: `tests/kollegin_jobs.py`, `tests/kollegin_fehler.py`,
  `tests/kollegin_werkzeuge.py`, `tests/kollegin_budget.py`; Messungen `tools/perf/kollegin_runner.py`
  („Kollegin: Runner-Schritt“), EXPLAIN der Takt-Abfrage (Index `job_due`), alles zusammen `tools/perf/bench_kollegin.py`.
- **Gemeinsame Werkzeug-Registry für MCP und Kollegin** (Bugs-DB 2266 K-A3, Server): `saga/tools.py` hält alle
  Werkzeuge mit Bereich, Schema und neuen Feldern (`klass` read/own/out, `undo`, `mcp`, `kollegin`, `destructive`,
  `targets`); `saga/mcp.py` liest daraus – `tools/list` ist byteweise unverändert (Goldvorlage
  `tests/vectors/mcp_tools_list.json`, alle Bereichs-Kombinationen). Für Aufträge gibt es einen internen Tok
  (`apitok.JobTok`, `tools.job_tok`, `tools.check_plan`): Bereiche nur der Plan-Werkzeuge, Seitenbäume = Ziel-Seiten des
  Plans, Lesen nur dort und in „Ich lese dafür“, nur lokale Konten, sofort ungültig bei Kontosperre, Abmelden oder ohne
  KI-Fähigkeit; Teilen/Einladen/Anrufen gibt es nicht, `update_row` nur mit `rev`, `create_event` mit fester iCal-UID
  (Wiederholung = ein Termin). **Verhaltensänderung intern:** leere `roots` heißen jetzt „nichts“ statt „alles“
  (`roots is None` = alles); gespeicherte API-Tokens haben nie leere `roots`, für sie ändert sich nichts. Perf
  „Kollegin: Plan pruefen“ (`tools/perf/kollegin_plan.py`, `limits.json`). Tests: `tests/kollegin_werkzeuge.py`,
  `tests/mcp_gold.py`.
- **Auftrags-Maschine für die Kollegin** (Bugs-DB 2266 K-A2, Server, noch ohne Oberfläche): `saga/jobs.py` führt
  Aufträge mit fester Schrittliste aus – sieben Zustände in vier Gruppen (Wartet auf dich, Läuft, Fertig, Hat nicht
  geklappt), Freigabe nur für genau den gezeigten Plan, Fristen und Warten auf Ereignisse (Aufgabe erledigt, Seite
  gespeichert) ohne Modellaufruf, Lease mit Übernahme, höchstens fünf offene Aufträge je Person. Vor jedem Schritt prüft
  Saga Konto, KI-Fähigkeiten und Einwilligung neu; fehlt etwas, wartet der Auftrag auf die Person und schreibt nichts.
  Jede Wirkung eines Schritts wird in derselben Transaktion gestempelt (`bus.fire`), so wirkt ein Schritt auch nach
  einem Absturz genau einmal. Modell nicht erreichbar: neuer Versuch nach 1/5/15/60 Minuten, nach 24 Stunden
  „Hat nicht geklappt“. Neue Tabellen `job`, `job_step`, `job_wait`, `job_event`, `job_change` (ohne Migration),
  Klartext 30, alles andere 90 Tage nach Ende; gehen mit dem Konto. Ohne laufenden Auftrag ändert sich nichts.
  `on_behalf_of` nimmt nur noch lokale Konten an. Tests: `tests/kollegin_jobs.py`, `tests/kollegin_fehler.py`,
  Messung `tools/perf/kollegin_takt.py` („Kollegin: Takt 1000 wartende Auftraege“, eine DB-Abfrage je Leerlauf-Takt).
- **Akteur-Spalten für die Kollegin** (Bugs-DB 2266 K-A1, Server): `saga/actor.py` hält fest, ob ein Dienst
  (`svc:kollegin`, `svc:bridge`, `svc:bot`) im Auftrag einer Person schreibt. Datenbank-Migration 36 (nur neue Spalten):
  `note.updated_actor`, `note_version` und `notification` je `actor_kind`/`actor`/`on_behalf_of`. Ohne Akteur bleibt
  alles NULL und unverändert; „Autor“ und „zuletzt geändert von“ bleiben die Person, `versions_list` liefert dasselbe.
  Eine 2.5-Version startet auf der migrierten Datenbank nicht mehr (Schema zu neu, gewollt). Tests:
  `tests/kollegin_akteur.py`, `tests/versionen.py`.
- **Kontext-Ausweis für die KI** (Bugs-DB 2266 K-A4, Konzept K8): `saga/ai_ctx.py` wählt an einer Stelle, was der
  Assistent liest (Seiten, Aufgaben, Termine, Chat-Verlauf beim Zuruf), und belegt es: `done` nennt in `read` nur
  Kennungen (`note:12`, `tasks:open`, `cal:<Datum>/14`, `chat:<Chat>:<Anzahl>`), im Verlauf gespeichert nur, wenn er an
  ist. Eine Quelle wirkt nur, wenn Anfrage und Person sie einschalten – neu je Person `PUT /api/ai/settings {sources}`
  (Standard: alles an), `GET /api/ai/status` nennt `sources`. Föderierte Inhalte und Gäste anderer Server bleiben
  draußen, Chat-Verlauf nur beim Zuruf. Die Nachrichten an das Modell sind unverändert (Golden-Vergleich
  `tests/ki_golden.py`). Tests: `tests/kollegin_rechte.py`, Messung `tools/perf/kollegin.py`.
- **KI-Einheiten und Spuren** (Bugs-DB 2266 K-A5, Konzept K21): `saga/ai_units.py` misst jede Anfrage an das Modell in
  Einheiten (etwa Zeichen/4: vorher geschätzt und belegt, nachher abgerechnet, ohne Antwort 0) je Person, Tag und Pool
  (Fragen 60 %, Aufträge 30 %, Ideen 10 % von „Anfragen je Person und Tag“ × 4000), neue Tabelle `ai_units` (nur
  Zahlen, 90 Tage, keine Migration). Fragen bleiben beim Anfragen-Zähler – `quota_left` in `/api/ai/status` und `done`
  unverändert, dort wird nur gemessen; `/api/ai/status` trägt zusätzlich `units {left, of}`. Durchgesetzt wird nur in
  den Pools für Aufträge und Ideen (noch ohne Nutzer). Echte Tokens des Endpunkts zur Anzeige: Ollama
  `prompt_eval_count`/`eval_count`, OpenAI-kompatibel `stream_options.include_usage` (lehnt ein Endpunkt das mit 400
  ab, fragt Saga ohne und merkt es sich). Spuren: Hintergrund-Arbeit bekommt höchstens einen Platz neben den Fragen
  und nur, wenn weniger als `AI_MAX_PARALLEL`−1 Fragen laufen; Fragen werden dafür nie abgewiesen (ab
  `AI_MAX_PARALLEL` 2). Admin → KI-Assistent zeigt die Einheiten klein als Messwert (unter 5 Konten nur Summen, sonst nur die
  Anzahl Personen je Ampelfarbe aus Aufträgen und Ideen – nie eine Kennung). Tests: `tests/kollegin_budget.py`, Test-Modelle `fake-usage`, `fake-nousage`.
- **Testgerüst für die Kollegin** (Bugs-DB 2265 K-T): Testuhr `saga/testclock.py` mit `/_test/clock|tick|flush` – nur
  mit `SAGA_TEST_HOOKS=1` und von 127.0.0.1/::1, sonst 404 – und ein beeinflusstes Test-Modell `fake-evil` (schließt den
  Datenrahmen, erfindet Suchen und Aufträge, schickt Bilder/Links mit Daten nach außen). Tests: `tests/testuhr.py`,
  fake-evil-Reihen in `tests/ki.py` und `tests/ki_web.py`.
- **KI-Antworten melden** (Bugs-DB 2258 Teil a, Vorbereitung für die App-Stores): Unter jeder Antwort des Assistenten
  und der Seiten-Hilfen steht „Melden …“, im Chat lässt sich auch die eigene KI-Antwort melden. Chat und KI nutzen ein
  gemeinsames Bauteil (Dialog `HK.report`, Server `store_report`): gleiche Gründe, gleiche Grenzen, eine Liste unter
  Admin → Meldungen („KI-Antwort“). Neu `POST /api/ai/report` (APP-API-KI Abschnitt 6).
  Der Dialog sendet selbst und bleibt bei einem Fehler mit dem Text offen; ein Doppelklick schließt ihn nicht.
- **Fähigkeiten für die KI je Gruppe** (Bugs-DB 2261): Ein Rechtemechanismus für alles, was die KI darf – `ai`
  (Assistent), `ai_act` (Aufträge nach außen und Websuche) und `ai_ideas` (Ideen von sich aus); der Admin stellt die
  Gruppen unter „KI-Assistent“ ein (leer = alle, bestehende Server ändern sich nicht). Gruppen ohne `ai_act` sind
  eingeschränkt (z. B. Kinder): keine Websuche. `GET /api/account` und `/api/ai/status` nennen die Fähigkeiten (`caps`);
  `tel*` ist für 3.0 reserviert. Testreihe `tests/faehigkeiten.py`.
- **MCP mit OAuth – Claude ohne Token verbinden** (Bugs-DB 2264): MCP-Clients wie der claude.ai-Connector melden sich
  nach der MCP-Autorisierung (OAuth 2.1) an: Adresse `…/mcp` eintragen, in Saga auf der Seite „App verbinden“
  zustimmen und die Rechte wählen (vorher frische Bestätigung mit Passwort oder Code wie beim Anlegen eines
  API-Tokens; SSO-Konten: Anmeldung höchstens 5 Minuten alt). Metadaten nach RFC 9728/8414 (`/.well-known/oauth-protected-resource/mcp`,
  `/.well-known/oauth-authorization-server`), dynamische Registrierung (RFC 7591, mit Grenzen), Code mit PKCE S256
  (Pflicht), `resource` (RFC 8707) an `/mcp` gebunden, kurzlebige Zugriffstoken, Refresh-Token mit Rotation (ein
  zweites Mal benutzt → ganze Verbindung getrennt), Widerruf (RFC 7009). Zugriffstoken gelten nur an `/mcp`, mit
  denselben Rechten und Grenzen wie `sga_`-Tokens und denselben Werkzeugen (`tools.for_mcp()`); Bereiche nie `tel`,
  kein Zugang zu `/api/ai/jobs/*` und keine Chat-Werkzeuge (RT-42). Neu unter Einstellungen „Verbundene Apps“
  (Rechte, zuletzt benutzt, Trennen); Admin-Schalter „MCP-Clients ohne Token verbinden (OAuth)“ mit der Zahl der
  Verbindungen. Bestehende API-Tokens bleiben unverändert. Migration 41 (`api_token.grant_id`, `oauth_refresh.parent`), Testreihe
  `tests/mcp_oauth.py`, Doku `docs/API.md` und Handbuch B18 Abschnitt 5 (en/es: GUIDE/GUIA).
- **Ort „Saga“, Kennenlernen und „Meine Daten“** (Bugs-DB 2269 K-I, Runde 1 Server + Web): In der Seitenleiste steht
  unter „Heute“ der Eintrag **Saga** (nur mit Fähigkeit `ai`) – das Gespräch mit der KI („Marin · KI“) in eigener
  Tabelle, nicht in der Chat-Liste und kein E2E-Chat; ohne Verlauf nach 24 h weg. Eine **Kennenlernen-Karte** (einmal
  auf „Heute“ über „Weitermachen“, im Ort „Saga“ bis zur Antwort) holt die Einwilligung ein: drei Sätze, darunter
  „Deine Frage und passende Ausschnitte aus deinen Seiten, Aufgaben und Terminen gehen an {Host}.“ – den Hinweis bildet
  der **Server** aus der Adresse des Modell-Endpunkts („im Heimnetz“ nur bei privater Adresse, bekannte Anbieter mit
  Land; der Admin kann nur einen Zusatzsatz anfügen, der bei öffentlicher Adresse nie „lokal“ behaupten kann).
  Aufträge, Ideen und das Gespräch brauchen die Einwilligung; ein Widerruf hält laufende Aufträge an, ein neuer
  Endpunkt verlangt sie neu. „Frag deine Seiten“ bleibt wie bisher. **Einstellungen › Saga › Meine Daten:** widerrufen,
  Verlauf und Aufträge exportieren (JSON/Markdown), alles löschen, „Was mein Admin sehen kann“. Erste Schritte (2031)
  bekommen mit KI den Punkt „Marin kennenlernen“, ohne KI bleiben sie wie bisher. Neu `/saga`, `/api/ai/consent`,
  `/api/ai/prefs`, `/api/ai/thread`, `/api/ai/mydata`; `/api/ai/status` mit `endpoint`, `consent`, `intro`
  (APP-API-KI Abschnitt 11). Neue Tabellen `ai_consent`, `ai_thread`, `ai_turn` (ohne Migration). Testreihen
  `tests/kollegin_einwilligung.py`, `tests/browser_kollegin_kennenlernen.js`.
- **Auftrag zu einer offenen Seite** (Bugs-DB 2508): Im KI-Bereich einer Seite (Reiter „Diese Seite“) führt
  „{Name} soll sich kümmern …“ in den Ort „Saga“ – das Gespräch steht auf „Als Auftrag“, über dem Eingabefeld „Zur Seite
  „…““ (mit × wieder weg); der Auftrag geht mit dieser Seite als Kontext an den Server, der nur Seiten nimmt, die die
  Person lesen darf. Schnittstelle für die Apps: docs/APP-API-KI.md Abschnitt 11.7.

### Behoben
- **Widget-Meldung der Apps (2517).** Nach dem Abmelden oder Entfernen eines Geräts wird dessen Widget-Eintrag sofort
  gelöscht. Vorlagen werden nicht mehr gemerkt. Eine leere Meldung setzt die Stundengrenze der
  Widget-Pushes nicht mehr zurück.
- **Anmeldung verbundener Apps (OAuth) robuster bei viel Andrang (2778).** Wer angemeldet die Zustimmung öffnet, verliert
  seine Anfrage nicht mehr durch fremde Anfragen ohne Anmeldung; diese sind zusätzlich je größerem Netz begrenzt
  (`SAGA_OAUTH_ANON_PER_BIG`, Standard 200 je 10 Minuten). Angemeldete sind davon nicht betroffen.
- **Diktat-Dienst: Gesamtfrist auch bei sehr langsamer Antwort (2633).** Antwortet der eingetragene Dienst nur
  häppchenweise, wird der Aufruf nach der eingestellten Frist wirklich beendet und blockiert keine weiteren Diktate.
  Dienste unter einem Namen mit Umlauten sind jetzt erreichbar; die Sperre der Metadaten-Adressen gilt für weitere
  Schreibweisen.
- **Testumgebung meldet Fehler als Fehler (3748, nur für Entwickler).** `tools/testumgebung/umgebung.sh lauf` endete immer mit
  Exit 0, auch bei roten oder gar nicht vorhandenen Reihen. Jetzt gilt der Code der Reihe, eine fehlende Reihe bricht sofort
  mit 2 ab, und ein grüner Lauf ohne gezählte Prüfung steht als `ok=leer` in der Tabelle. Die Test-CA (bisher 30 Tage gültig)
  erneuert sich selbst, bevor sie abläuft. Selbsttest: `tools/testumgebung/selbsttest.sh`.
- **Verknüpfungen zum Papierkorb bleiben erhalten (4357).** Spalte umbenennen, Ansicht ändern oder eine Zeile speichern
  entfernte bisher Verknüpfungen zu Einträgen im Papierkorb; nach dem Wiederherstellen fehlte die eine Richtung.
- **API/MCP: Schlüssel mit Seitenbeschränkung können Archiviertes zurückholen (4269).** Bisher ging nur Archivieren,
  Zurückholen gab `404`. Jetzt geht es für eigene Seiten innerhalb der freigegebenen Seitenbäume. Müsste die Seite dafür
  nach oben gehängt werden oder bliebe sie unsichtbar, weil darüber noch Archiviertes liegt, antwortet die API mit `409`.
- **API/MCP: Relationen bei Schlüsseln mit Seitenbeschränkung wie im Web (4348).** Neu verknüpft wird nur, was der
  Schlüssel lesen darf (sonst `400`), Verknüpfungen, die er nicht sieht, löscht er nicht. Die Gegenseite einer zweiseitigen
  Relation wird nur in Zeilen nachgezogen, die er ändern darf.
  Die Abfrage einer Datenbank kennzeichnet archivierte Zeilen mit `"archived": true`.
- **API/MCP: Zeilen von Vorlagen-Datenbanken lassen sich öffnen (4269).** Die Abfrage zeigte sie, das Öffnen gab `404`.
  Sie sind für Schlüssel mit Seitenbeschränkung nur lesbar.
- **Nach dem Löschen eines Kontos entsteht kein Gespräch mehr neu (4353).** Lief beim Löschen noch eine Frage oder ein
  Auftrag, legte Saga Gespräch und Zähler gleich wieder an. Wird der Name sofort neu vergeben, landet die alte Antwort
  auf eine Frage nicht im neuen Konto. Gleichzeitiges Leeren, „Alles löschen“, Abschalten des Verlaufs und Fragen führen
  nicht mehr zu Fehlern. Eine nach Mitternacht zurückgegebene Frage zählt auf den Tag, an dem sie gebucht wurde, und
  kurz vor Mitternacht nennt die Grenz-Meldung richtig „übermorgen“.
- **Ort „Saga“: Frage ohne Antwort zählt nicht mehr (2540).** Bricht das Modell ohne ein Stück Antwort ab, bleibt die
  eigene Frage sichtbar („Ohne Antwort“), zählt aber nicht für die 200 Fragen je 24 Stunden und geht nicht in den nächsten
  Gesprächskontext. Im Web steht der Text wieder im Eingabefeld zum erneuten Senden. Mehr als 100
  solche Fragen binnen 24 Stunden nimmt der Server nicht an. Keine Migration.
- **Ort „Saga“: Quellen und Links passen zusammen (2549).** `[n]` in Inline-Code (z. B. `arr[2]`) gilt nicht mehr als
  Beleg unter „aus:“; `[n]` in fett gesetztem Text ist im Web jetzt ein Link.
- **Ort „Saga“: Chat-Knopf verdeckt „Senden“ nicht mehr (2550).** In schmalen Fenstern (auch bei 200 % Zoom) hält die
  Spalte rechts Platz für den schwebenden Knopf frei.
- **Glocke bei großer Schrift (2551).** Der Kopf der Liste bricht um, statt „Alle gelesen“, Zahnrad und Schließen rechts
  hinauszuschieben.
- **Ort „Saga“ und Glocke: Reste (4255).** Wer schon fragt, während der Verlauf noch lädt, sieht seine Antwort (oder den
  Fehler) weiter; der Verlauf erscheint darüber. Eine Antwort nur aus Leerraum gilt wie eine leere: Fehlermeldung, Text
  zurück im Feld, nicht aufs Kontingent. Scheitert eine Antwort nach einer Websuche, stimmt das angezeigte
  Restkontingent. Die russische Glocke zeigt die richtige Mehrzahl statt der rohen Vorlage. `[n]` in
  Fett ist auch bei „Frag deine Seiten“ ein Link. Bei großer Schrift wächst die eigene Frage mit, und auf dem Handy ragt
  nichts mehr rechts hinaus.
- **Ort „Saga“: Aufträge melden sich auch ohne Live-Verbindung zurück (2528).** Steht im Web keine Ereignis-Quelle (z. B.
  hinter einem puffernden Proxy), sieht Saga nach offenen Aufträgen selbst nach: erst nach 10 Sekunden, dann immer seltener
  (höchstens alle 5 Minuten), nur bei sichtbarem Tab. Nach einer Unterbrechung steht ein anderswo zurückgenommener Auftrag
  nicht mehr als „Erledigt“ da.
- **Ort „Saga“: nach „Gespräch leeren“ in einem anderen Reiter stimmt die Anzeige (4289).** Ein Auftrag, der auf dein OK
  wartet, verschwindet nicht mehr mit der nächsten Frage.
- **Ort „Saga“ und Kennenlernen-Karte übernehmen eine neue Anrede sofort (4291).** Ändert der Admin Name, Bild oder Anrede der
  KI, ziehen Karte (auch auf „Heute“), Leiste, Kopf und Eingabefeld ohne Neuladen nach. Angefangener Text, eine laufende
  Antwort und offene Aufträge bleiben, wie sie sind. Schaltet der Admin die KI ab, zeigt der offene Ort nur noch den Hinweis
  dazu und nach dem Einschalten wieder das Gespräch.
- **Ort „Saga“: Grenzen je 24 Stunden überstehen „Gespräch leeren“ (4255).** Die 200 Fragen und die 100 Fragen ohne Antwort
  zählen jetzt getrennt vom Gespräch; gespeichert werden dafür nur Zeitpunkte, die nach 24 Stunden verfallen. Ist eine Grenze
  erreicht, nennt die Meldung den Grund und die Uhrzeit, ab der es weitergeht. Ist ein gespeichertes Gespräch voll, gehen
  zuerst die Fragen ohne Antwort. Aufträge zählen nicht als Frage. Die Zählung beginnt mit dem Update bei null. Keine
  Migration.
- **Russische Glocke: kürzerer Knopf (4255).** „Прочитать все“ passt auf dem Handy mit Titel, Zahnrad und Schließen in
  eine Zeile.
- **Kennenlernen-Karte: Text passt zu jeder Persona-Form (2529).** „Was genau rausgeht“ sagt jetzt „liest die KI nicht“
  statt „liest sie nicht“ (de, ru) – auch wenn die Persona auf „er“ oder „neutral“ steht.
- **Teilen: Host in „Angeregt durch“ täuscht nicht mehr (2598).** Ein Host mit Nicht-ASCII-Zeichen (Umlaut-Domain oder
  Doppelgänger-Buchstaben) erscheint wie in der Adresszeile als Punycode (`xn--…`). Bidi- und andere dort verbotene Zeichen
  im Host werden beim Teilen abgelehnt (`400 shared`).
- **Teilen: nichts bleibt beim Abmelden liegen, nichts geht bei der 2FA-Einrichtung verloren (2605).** Auch das Abmelden
  auf den Seiten `/logout` und `/security` löscht jetzt nicht abgeholtes Geteiltes aus dem Browser (bisher nur das Menü).
  Dasselbe gilt für „Abbrechen“ beim zweiten Faktor und die Rückkehr vom SSO-Anbieter.
  Wer angemeldet, aber noch ohne den verlangten zweiten Faktor etwas teilt, kommt nach der Einrichtung über „Weiter“ wieder
  beim Geteilten an (solange es höchstens 10 Minuten alt ist).
- **Tageszeile: Zugriff zurück und KI aus (4307):** Eine offene „Heute“-Seite zeigt die Zeile ohne Neuladen wieder,
  wenn ein verlorener Zugriff zurückkommt, und blendet sie aus, wenn dein Konto die KI nicht mehr nutzen darf.
- **Tageszeile bei viel genutzten Datenbanken (4303):** Speichert jemand einen Eintrag einer Datenbank, die viele als
  Aufgabenquelle abonniert haben, werden deren Tageszeilen jetzt nacheinander berechnet. Vorher startete alles gleichzeitig;
  der Server konnte dabei rund 15 Sekunden stocken, und viele bekamen keine Aktualisierung. Eigene Änderungen kommen
  weiterhin sofort an.
- **Tageszeile: keine alte Zeile mehr, wenn der Zugriff endet (4252):** Eine offene „Heute“-Seite lädt die Zeile jetzt auch
  dann neu, wenn du eine Gruppe verlässt, die Gruppe gelöscht wird, die Datenbank aus dem geteilten Ordner verschoben,
  in den Papierkorb gelegt, archiviert oder zur Vorlage gemacht wird oder das Konto der teilenden Person gelöscht wird. Ebenso, wenn das Teilen auf dem Server abgeschaltet wird.
- **Tageszeile am Handy (2565):** Der Trenner „·“ steht nicht mehr allein am rechten Rand, wenn ein Teil umbricht; er
  gehört jetzt zum folgenden Teil. Doku ergänzt, wann die Tageszeile bei sehr großen Aufgabenquellen mehr nennt als die Liste.
- **Entzogene Aufgabenquelle meldet nichts mehr (2564).** Wer eine abonnierte Datenbank nicht mehr sehen darf, bekommt bei
  Änderungen darin weder `ai.today.changed` noch den stillen Widget-Push – auch wenn das Abo noch nicht aufgeräumt ist. Beim Entfernen der Freigabe kommt genau einmal ein
  Ereignis, damit auf „Heute“ und im Widget keine alte Zeile stehen bleibt.
- **„Heute“: Termine-Block und Knopf „Frage …“ verschieben nichts mehr (2724).** Beide halten beim Neuladen ihren
  zuletzt gemessenen Platz frei, bis sie geladen sind (schlägt die Abfrage fehl, bleibt keine Leerzeile).
- **„Heute“ springt beim Laden nicht mehr (2548).** Eingeklappte Seiten- und Aufgabenleiste stehen jetzt schon vor dem
  ersten Bild fest (`static/heute-boot.js`), und „Weitermachen“ hält beim Neuladen seine zuletzt gemessene Höhe frei.
- **Gedächtnis als Raum: Name bleibt beim gewählten Stern (4275).** Mit vielen Projekten und wenig Breite stand ein langer
  Name weit weg über der Legende. Jetzt wird er am Stern auf den freien Platz gekürzt; ganz steht er im Detailfeld.
- **Gedächtnis als Raum: Werkzeuge mit der Tastatur ganz sichtbar (4275).** In der einzeiligen Leiste blieb ein Knopf nach
  Tab mitunter angeschnitten; er rollt jetzt ganz ins Bild.
- **Gedächtnis als Raum: Suche auch in sehr kleinen Ansichten nutzbar (4275).** Neben offenem Detailfeld war das Suchfeld bei
  320 px Breite nur 30 px breit, und lange Namen am Stern fehlten. Die Suche steht dort jetzt in voller Breite darunter.
- **Gedächtnis als Raum: lange Wörter bleiben im Detailfeld (4275).** Projektnamen, Titel und Adressen ohne Leerzeichen brechen
  jetzt um, statt aus der Marke und dem Feld zu laufen.
- **Gedächtnis als Raum: Details beginnen wieder oben (4275).** Wer im gerollten Detailfeld etwas anderes wählte, landete
  mitten im neuen Eintrag.
- **Gedächtnis als Raum: Projekt- und Ringnamen besser lesbar (3906).** „Bewusst“, „Unterbewusst“ und die Projektnamen sind
  heller und weich dunkel hinterlegt, auch über hellen Sternhaufen.
- **Gedächtnis als Raum: Beschriftungen nicht mehr am Rand abgeschnitten und ohne Überlappung (3888, 3906).** Namen am Rand
  rücken ins Bild und liegen nicht mehr übereinander oder auf Kopf, Legende, Detailfeld und Suche; fehlt der Platz, entfällt
  der weniger wichtige. Sehr lange Namen enden weiterhin mit „…“. Der gewählte Stern trägt jetzt immer zuerst seinen
  Namen – bisher fehlte er oft, und am Auswahlring stand der eines Nachbarn.
- **Gedächtnis als Raum: alles erreichbar, auch bei wenig Platz (3900).** Mit offener Seitenleiste und offenem Chat lag das
  Detailfeld über den Werkzeugen und der Legende, der Titel war abgeschnitten. Die Ansicht richtet sich jetzt nach ihrer
  eigenen Breite statt nach der des Fensters: Schmal erscheinen die Details als Blatt unten, und das Detailfeld beginnt immer
  unter den Werkzeugen. „Seite öffnen“ bleibt im Blatt stehen, am Handy zeigt ein Verlauf weitere Werkzeuge an. In niedrigen
  Ansichten (Handy quer, starker Zoom) stehen die Details rechts, und die Werkzeuge rollen in einer Zeile.
- **Gedächtnis: tröpfelnder Embedding-Endpunkt gibt seinen Platz nach der Frist frei (2586).** Schickte der Endpunkt alle
  paar Sekunden ein Byte, lief der Aufruf im Hintergrund weiter und konnte alle vier Plätze belegen. Auch Namensauflösung
  und Verbindungsaufbau bekommen nur noch die Restzeit der Frist (4258).
- **Gedächtnis: abgelehnte Einbettungen bei 1–2 Zeilen werden gemeldet (3957).** Ein Endpunkt, der alles ablehnt, blieb bei
  kleinen Stapeln unsichtbar und löschte sogar einen schon angezeigten Fehler. Ein einzelner untauglicher Text zählt nicht
  als Endpunktfehler (Probe mit kurzem Text). Scheitert auch die Probe, meldet der Abgleich die Zeilen als gescheitert
  statt „0 gescheitert“ (4258).
- **Gedächtnis: Kleinigkeiten im Schattenmodus (2617).** Verknüpfungen zählen in `SAGA_MEMORY_CACHE_MB` und in der
  Admin-Statistik mit; die Spalte „Datum“ eines Schnappschusses nennt den Tag der Konto-Zeitzone wie der Titel, ebenso das
  Standard-Datum von `remember`.
- **Gedächtnis: Doppel-Kandidaten ohne abgelöste Einträge (4066).** `get_page` zeigt jetzt `ersetzt`, `beleg_fuer` und
  `ersetzt_durch` (nur für Schlüssel, die die Gedächtnis-Datenbank lesen dürfen). Genannt werden nur lebende Zeilen.
- **Gedächtnis: Zurückschreiben verliert keine verborgenen Beziehungen mehr (4258).** Wer `ersetzt` bzw. `beleg_fuer` mit
  `update_row` neu setzt (auch mit `[]`), entfernt nur noch Beziehungen, die `get_page` auch nennt. Solche zu archivierten
  oder im Papierkorb liegenden Erinnerungen bleiben und wirken wieder, wenn die Erinnerung zurückkommt. Die Antwort nennt
  ihre Zahl (nicht bei Schlüsseln mit Seitenbeschränkung). Die Beschreibungen von `get_page` und `update_row`
  nennen jetzt `ersetzt_durch` und das Lesen vor dem Schreiben.
- **Graph und Einstellungen (2621).** Der Schatten-Puls übersteht eine geänderte Einstellung, „Wird aufgebaut …“ bleibt
  nach langen Läufen nicht stehen, und gekappte Verknüpfungen erscheinen als „gekürzt“ (nur, solange sie eingeblendet
  sind, 4258).
- **Gedächtnis: `recall` mit Archiv wieder schnell (4007):** Fand `recall` keine starke Erinnerung und suchte im Archiv
  weiter, dauerte das bei einem Archiv aus etwa 15 000 Stücken 0,6 bis 6 Sekunden, je mehr Wörter die Frage hatte. Die
  Stichwortsuche fragt jetzt den Volltext-Index, statt die gespeicherten Suchvektoren aller Treffer zu lesen. Gemessen:
  0,2 bis 0,5 Sekunden. Statt 100 werden 500 Stichwort-Kandidaten bewertet, dadurch fallen gute Treffer seltener heraus.
  Keine Migration.
- **In eine Kopie verschobenes Original bleibt erhalten (4341).** Wurde ein synchronisierter Block ausgeschnitten und in die
  Kopie eines anderen eingefügt, sah dessen Eigentümer ohne Zugriff auf die alte Seite „kein Zugriff“, und sein nächstes
  Speichern entfernte den Text.
- **Verschobenes Original eines synchronisierten Blocks: offene Kopien überschreiben nichts mehr (4341).** Zog das Original
  auf eine andere Seite (Blöcke verschieben oder Ausschneiden und Einfügen), konnte Weitertippen in einer noch offenen Kopie
  fremde Änderungen dort ohne Hinweis zurücksetzen. Eine Kopie mit dem Stand von vor dem Umzug meldet Saga jetzt als
  veraltet; nach dem Neuladen geht es weiter.
- **Liegt der Text eines ausgeschnittenen Originals noch auf einer anderen Seite (Duplikat, zurückgeholte Fassung,
  Backup), wird er dort beim Speichern ein eigener synchronisierter Block (4341).** Das Original und seine Kopien bleiben
  unberührt.
- **Synchronisierter Block in einem Ausklappblock behält im Original seinen Inhalt (4330).** Stand ein synchronisierter
  Block in einem Ausklappblock, der selbst synchronisiert war, leerte Tippen auf einer Seite mit dessen Kopie den inneren
  Block im Original. Bereits geleerte Blöcke stellt dieses Update nicht wieder her; eventuell hilft eine frühere Version
  der Seite.
- **Weitere 15-Sekunden-Staus bei vielen gleichzeitigen Anfragen behoben (4345).** Etwa bei „Erste Schritte“, beim
  Übernehmen aus BookOrbit, bei Mitteilungen, Statuswechseln und Widgets konnten alle Datenbankverbindungen aufeinander
  warten.
- **Titelbild-Galerie: ausgeblendete Bilder kommen nach einem Datenbankfehler nicht mehr dauerhaft zurück (4345).** War
  die Datenbank beim Laden einmal nicht erreichbar, erschienen sie wieder, bis die Galerie geändert oder Saga neu
  gestartet wurde.
- **Veröffentlichte Seiten bleiben auch bei vielen gleichzeitigen Aufrufen schnell (4347).**
- **Speichern mit Bildern blockiert sich nicht mehr (4326).** Speicherten etwa ein Dutzend Personen oder Programme gleichzeitig
  Seiten mit Bildern oder Dateien, warteten alle Datenbankverbindungen rund 15 Sekunden aufeinander, und viele
  Speichervorgänge schlugen fehl.
- **Kein 15-Sekunden-Stau mehr beim Nachladen der Einstellungen (4323).** Sahen viele gleichzeitig verbundene Konten
  dieselbe Seite, konnten alle Datenbankverbindungen aufeinander warten; die Meldung zum Seitenbaum ging dann ohne Eintrag
  im Protokoll verloren. Die Einstellungen werden jetzt über eine eigene zusätzliche Datenbankverbindung nachgeladen, und
  eine gescheiterte Prüfung steht im Protokoll.
- **LDAP: Anmeldung mit falschem Passwort zeigt die richtige Meldung (4301).** Statt „Verzeichnisdienst (LDAP) gerade
  nicht erreichbar“ heißt es „Benutzername oder Passwort falsch“. Ist das Verzeichnis oder das Dienstkonto gestört,
  bleibt die bisherige Meldung.
- **Mitteilungen im Browser ließen sich nicht einschalten.** Saga füllte den Schlüssel des Servers falsch auf, der Browser
  brach mit „InvalidCharacterError“ ab und es entstand kein Abo. Betroffen war jedes neue Einschalten, auch nach einem
  Wechsel des Schlüssels. Test: `node tests/push_schluessel.js`.
- **Gedächtnis-Archiv: Geheimnisfilter nachgeschärft (3986, Bestandsprüfung mit Codex).** Ausgaben von `archiv_lesen`/
  `archiv_sitzungen` (und im Chat-Import `read_conversation`) werden nie erneut abgelegt – sonst kam Inhalt einer sensiblen
  Sitzung über eine normale Sitzung zurück. Der Prompt-Hook (Version 4) schickt Eingaben nur noch geschwärzt, und der Server
  schwärzt jede recall-Frage, bevor sie eingebettet, zwischengespeichert oder als Stichwort in die Schatten-Spur geht.
  Neue Muster: Authorization in JSON, DSN ohne Schema, `TOKEN=<Ziffern>`, Wiederherstellungscodes als Zifferngruppen,
  weiches Trennzeichen.
  Der Chat-Import ordnet Werkzeugergebnisse ohne id nicht mehr geraten zu (mehrdeutig → kein Bezug, strengste Entscheidung),
  und `python run.py gedaechtnis archiv-nachfiltern` bringt bereits Abgelegtes auf den neuen Filterstand (Echo-Kopien im
  Bestand erkennt es nicht, siehe docs/MEMORY.md).
- **API/MCP: `get_widgets`:** Jeder Wert steht nur bei genau dem Widget, aus dessen Einstellungen er berechnet wurde.
- **API/MCP: Widgets zurückschreiben:** Eine leer gelassene Quelle wird nur aus genau demselben Block ergänzt.
- **API/MCP mit Seitenbeschränkung: Bezüge beim Speichern:** Widget-Quellen, eingebettete Datenbanken, Knopf-Ziele und synchronisierte Blöcke, die der Schlüssel nicht lesen darf, bleiben nach dem Speichern nur dort, wo sie schon standen. Zeilen aus Vorlagen mit solchen Bezügen legt er nicht an.
- **API/MCP mit Seitenbeschränkung: Personen:** `get_page` nennt nur Personen aus dem sichtbaren Inhalt.
- **API/MCP: gleichzeitiges Umbenennen:** Umbenennen einer neuen Unterseite und Verschieben von Blöcken stören sich nicht mehr.
- **Vorlagen mit gelöschten Dateien (4269):** Eine neue Seite bzw. Zeile aus der Vorlage übernimmt Bild- und
  Datei-Blöcke ohne vorhandene Datei nicht mehr und lässt sich danach normal speichern.
- **API/MCP: Titel ändern oder Unterseite anlegen, während die Elternseite gespeichert wird (4269):** Schlüssel mit
  Seitenbeschränkung bekommen dabei kein 400 mehr wegen eines gleichzeitig eingefügten Bildes.
- **API/MCP: Eintrags-Vorlage, die selbst eine Datenbank ist (4269):** Schlüssel mit Seitenbeschränkung legen darunter
  keine Einträge an, auch nicht aus einer inneren Vorlage.
- **Seiten mit tief verschachtelter Kopie eines synchronisierten Blocks lassen sich wieder speichern (4288).** Für die
  Schachtelungsgrenze zählt nur, was die Seite selbst speichert, nicht der eingesetzte Inhalt der Kopie. Vorher meldete
  Saga „zu tief verschachtelt“, und das Getippte ging verloren.
- **Bearbeiten in einer Kopie kann das Original nicht mehr zu tief machen (4288).** Stattdessen erscheint eine Meldung, und
  nichts wird gespeichert. Vorher wurde das Original gespeichert und ließ sich danach nicht mehr richtig lesen.
- **Veröffentlichte Seiten mit synchronisierten Blöcken werden jetzt wie in der App aufgebaut:** Im Inhalt einer Kopie
  wird keine weitere Kopie eingesetzt.
- **Web: Widgets in einer Kopie zeigen keine Werte eines Widgets der Seite mehr (4288).**
- **Kopie bearbeiten, während die Seite anderswo geändert wurde (4290):** Die Bearbeitung kommt jetzt im Original an.
  Wurde dort derselbe Block geändert, stehen beide Fassungen da. Vorher ging die eigene Eingabe verloren.
- **Tief verschachtelte Kopien erscheinen auf veröffentlichten Seiten und bei Servern im Verbund mit ihrem Text (4302).**
- **Weitertippen in einer Kopie setzt fremde Änderungen am Original nicht mehr zurück (4311).** Änderte jemand das
  Original, während dessen Kopie offen war, konnte das nächste Speichern die Änderung ohne Hinweis überschreiben. Der
  Schutz liegt auf dem Server und gilt auch für die Apps ohne Update; übernehmen sie nach gleichzeitigen Änderungen den
  neuen Stand der Seite, kann dabei ein überzähliger Konfliktblock entstehen, in seltenen Fällen vermischen sich Texte.
- **API/MCP: Seiten mit tief verschachtelter Kopie eines synchronisierten Blocks (4283):** Schlüssel mit Seitenbeschränkung
  können solche Seiten lesen und bearbeiten, `get_widgets` antwortet für jeden Schlüssel; Anfügen (`append_markdown`,
  `append_to_page`) geht dort ebenfalls. Eingaben mit zu tiefer Verschachtelung werden weiter mit 400 abgelehnt.
- **Gedächtnis: Schattenmodus lernt „gemeinsam“-Kanten durch bloßes Auftauchen nur aus verschiedenen Fragen (3984).**
  Eine solche Kante entsteht erst, wenn ein Paar in Spuren aus mindestens drei verschiedenen Fragen auftaucht; dieselbe,
  wiederholte Frage zählt einmal. Kanten aus gemeldeter Nutzung (`recall_used`) bleiben unverändert.
- **Einbetten: Ollama-Fehler 413 „input length exceeds the context length“ blockiert nicht mehr das ganze Konto (3954).** Saga schickt bei Ollama
  `options` `num_ctx`/`num_batch` (8192, über `SAGA_EMBED_NUM_CTX` änderbar) mit; lehnt der Endpunkt ein einzelnes Stück ab (HTTP 400/413/422),
  wird der Stapel halbiert, das Stück auf 2000 Zeichen gekürzt und sonst bis zum Neustart übersprungen (Archiv und Gedächtnis-Abgleich).
  Netz- und Dienstfehler überspringen nichts. Log nur mit Zahlen. Keine Migration.
- **Gedächtnis als Raum: Ansicht nutzt die ganze Fensterbreite (3895).** Ab etwa 1200 px Fensterbreite endete die
  3D-Ansicht `/gedaechtnis` vorzeitig, rechts blieb ein leerer dunkler Balken (am deutlichsten mit eingeklappter
  Seitenleiste). Die Ansicht übernahm die Breitengrenze normaler Seiten; jetzt reicht sie bis zum rechten Rand – bei
  offenem Chat-Panel (ab 1180 px) bis an das Panel, damit Werkzeuge und Detailfeld nicht darunter verschwinden.
- **Mitteilungen › Erreichbarkeit: „✓ Gespeichert“ steht wieder beim gespeicherten Feld (3681).** Seit dem Umbau der
  Einstellungen erschien die Rückmeldung (und jede Fehlermeldung) immer unter „Zeitraum in Sekunden“, auch nach einer
  geänderten Ausnahme. Jetzt hat jede Karte ihre eigene Statuszeile; bei den Ausnahmen steht sie unter der Suche.
- **Echo: Fußzeile der Karte „Zuhause“ spricht vom Echo (3788).** Seit dem neuen Raumdisplay-Text stand dort auch beim
  Echo „Ein Display sieht nur Geräte …“. Jetzt: „Der Echo kennt nur Geräte, die du hier freigibst. Fenster, Tore und Türen
  kann er erst steuern, wenn du es ausdrücklich erlaubst.“ (alle fünf Sprachen); bei Displays bleibt der bisherige Text.
- **Sicherheit: QR-Kopplung der Apps nur noch mit „Zulassen“ im Browser (3660):** Wer den QR-Code oder Kopplungslink
  abfotografierte (Schulterblick, Bildschirmfreigabe, Videocall), bekam bisher sofort eine Geräte-Anmeldung auf dem Konto.
  Jetzt bindet der erste Scan den Code nur an eine wartende Anfrage. Der Browser zeigt Gerätename, Plattform und Adresse
  (gleiche oder andere als die des Browsers), und erst nach **Zulassen** holt die App Sitzung und Geräte-Schlüssel ab.
  Das Fenster dafür sind 90 Sekunden ab dem Scan. Erst beim Abholen entsteht das Token, dabei prüft Saga Sperre und
  Richtlinie zum zweiten Faktor frisch. Ein zweiter Scan desselben Codes bricht für beide ab. Fehlversuche mit falschem
  Code werden je Adresse begrenzt (20 in 15 Minuten). Neue Endpunkte: `POST /app/pair/poll`, `POST
  /api/settings/pair/{id}/decide`. `GET /api/settings/pair/{id}` liefert dazu `state` und `request` (`docs/APP-API.md`). Migration 59
  (neue Spalten in `pair_code`). **Ältere Apps koppeln per QR erst nach dem Update:** Sie erhalten `426` mit dem Hinweis,
  die App zu aktualisieren. Der Code bleibt dabei unverbraucht. Die Anmeldung über den Browser („Im Browser anmelden“)
  funktioniert für alle Apps weiter.
- **SSO: Abmelden, „Neu anmelden“ und Bestätigung für Token, Webhook und OAuth (3509):** (1) Abmelden meldet bei SSO immer auch
  beim Anbieter ab: Das ID-Token wird serverseitig verschlüsselt an der Sitzung gehalten (`user_kv`, kein Cookie mehr, keine
  Migration), nicht mehr nur bis 2500 Zeichen. Bei Keycloak mit Gruppen- oder Rollen-Claims blieb das Abmelden zuvor stumm,
  und die nächste SSO-Anmeldung lief ohne Maske durch. Es verschwindet beim Abmelden und beim „überall abmelden“; ältere
  Sitzungen mit dem Token im Cookie melden weiter ab. (2) Statt „bitte ab- und wieder anmelden“ gibt es in den Dialogen für
  Token und Webhook sowie auf der OAuth/MCP-Zustimmung den Knopf „Neu anmelden“: Er fragt den Anbieter noch einmal
  (`prompt=login`, `max_age=0`) und führt zurück in den Dialog bzw. zur Zustimmung. Saga prüft bei „Neu anmelden“ `auth_time` im ID-Token;
  fehlt es oder ist es alt, gilt diese Neuanmeldung nicht als frisch (Meldung statt stillem Erfolg). Gilt auch für den Chat. Das
  Rückkehrziel bleibt auf die erlaubten eigenen Pfade beschränkt. (3) Die Bestätigung für Token, Webhook und OAuth-Zustimmung
  gilt 15 statt 5 Minuten (SSO- und lokale Konten); Änderungen an Passkeys und Zweitfaktor bleiben bei 5 Minuten.
- **API/MCP: Schlüssel mit Seitenbeschränkung können keine fremden Datenbank-IDs mehr in Blöcke schreiben (3629):** `PATCH /api/v1/pages/{id}`
  mit `blocks` (und `POST /api/v1/pages` mit `blocks`) übernahm Datenbank-IDs ungeprüft, auch wenn sie außerhalb der `roots`
  des Schlüssels lagen: Widget-Quelle `cfg.db`/`dbs[].db`, `data.db` eingebetteter Datenbanken, `target` und `tpl` von Schaltflächen.
  Veröffentlichte Seiten rechnen Widgets mit den Rechten des Besitzers; so hätte ein Schlüssel Werte einer Datenbank öffentlich
  machen können, die er selbst nicht lesen darf. Jetzt gilt für jeden Schreibweg über Blöcke (roher PATCH, Seite anlegen,
  `add_widget`/`update_widget`, `embed_database`, `add_button`/`update_button`, `update_block`, `replace_page_content`):
  Jede neu gesetzte oder geänderte ID muss in den `roots` liegen, sonst gibt es 403 und nichts wird gespeichert. Erlaubt bleibt
  eine ID, die im gespeicherten Stand derselben Seite am selben Block und an derselben Stelle schon stand (Zurückschreiben des
  Gelesenen, auch die verborgenen Quellen aus 3480). Ein kopierter Block (neue Block-ID) mit solch einer Quelle zählt als neu
  gesetzt und wird abgelehnt. Schlüssel ohne `roots`, Web und Apps ändern sich nicht.
- **API/MCP: Schlüssel mit Seitenbeschränkung sehen keine Datenbank-IDs außerhalb ihrer `roots` (3480):** Bei Relationen steht
  `target` im Schema (`get_page` einer Datenbank, `get_database_schema`, Antworten von `update_database_schema`/`create_database`,
  REST `/api/v1/...`) und in den Widget-Quellen `db`/`dbs` (`get_widgets`, `add_widget`/`update_widget`, Blöcke von
  `GET /api/v1/pages/{id}`) jetzt `null`, wenn das Ziel außerhalb der `roots` liegt. In `dbs` bleibt die Liste gleich lang,
  ein verborgener Eintrag behält `view`/`date` und hat `db: null`. Ein gelesener Wert `null` überschreibt beim Zurückschreiben
  nichts (`update_widget`, `PATCH /api/v1/pages/{id}` mit `blocks`); eine Relation mit `target: null` meldet einen klaren Fehler.
  Links und eingebettete Datenbank-Blöcke im Seitentext bleiben unverändert (der Besitzer hat sie selbst geschrieben).
  Schlüssel ohne `roots` und Web-Sitzungen bekommen dieselben Antworten wie vorher. Test: `tests/mcp.py`.
- **Web-Anruf: hängende Medienanfrage hat jetzt eine Frist (3403):** Kam `getUserMedia` nie zurück (Tonkarte/Treiber), blieb das
  Anruffenster ohne Ende bei „Bitte Kamera und Mikrofon im Browser erlauben …“, der Anruf wurde dem Gegenüber nie angekündigt
  und weitere Anrufe scheiterten mit „Du telefonierst gerade schon“. Jetzt bricht die Anfrage nach 15 s mit einer klaren
  Meldung ab (beim Anrufen, Annehmen und Beitreten) und der Anruf ist frei. Steht die Freigabe im Browser noch aus
  (Rückfrage offen) oder lässt sie sich nicht abfragen, gilt eine Frist von 60 s. Ein verspätet eintreffender Stream wird
  sofort gestoppt, das Mikrofon bleibt nicht offen. Absage im Browser-Dialog und Ablauf beim Gegenüber unverändert.
- **Föderierte Anruf-Beitritte mit „zu viele Beitritte“ (3626):** Meldet der Server, der den Anruf führt, beim Beitreten (auch Gruppenanruf starten, Übernahme) 429, kommt das bei den eigenen Clients jetzt als 429 mit `retry_after` (ganze Sekunden, 1 bis 60 begrenzt) und `Retry-After` an statt als 502 „Beitreten ging nicht (429)“. So greift die Wiederholung im Web (2785) auch hier. Fehlt die Angabe oder ist sie ungültig, wird keine erfunden (der Client wartet dann seine 3 s). Alle anderen Fehler bleiben wie bisher. Test: `tests/foederation_anrufe_raum.py`.
- **Anruf-Beitritt: Grenze je Gerät statt je Konto (3628, Folge von 2785):** Beitritte zu einem laufenden Anruf zählen jetzt je Gerät (6 je Minute) und zusätzlich je Konto (30 je Minute, Schutz gegen Missbrauch), nicht mehr im selben Topf wie neue Anrufe. Wer mehrere eigene Geräte hat (Handy, Laptop, Küche, Echo …), stößt bei gleichzeitigem Beitritt nicht mehr an die Grenze von 6 je Konto; eine Gehen-und-Kommen-Schleife eines einzelnen Geräts wird weiter gebremst (429 mit `retry_after`). Das Gerät ist das vom Server geprüft zum Konto gehörende, keine frei wählbare Kennung. Beitritte ohne Gerät zählen wie früher je Konto (6). Neue Anrufe (6 je Minute, 40 je Stunde je Konto) und Übernahmen (20 je Minute) bleiben unverändert. Test: `tests/anrufe_signal_deckel.py`.
- **Textfelder: unsichtbarer Text entfernt (3481):** Titel, Namen, Tonfall und andere einzeilige Felder (`clean_line`) behalten keine Unicode-Tag-Zeichen (U+E0000–E007F) und keine überzähligen Variantenselektoren mehr („ASCII-Smuggling“). Bleiben: gültige Flaggenfolgen (🏴 + Tags + Abschluss, z. B. England), ein einzelner Selektor FE00–FE0F direkt nach einem Zeichen ab U+2070 (Emoji, Symbole, CJK; dazu Ziffern, Myanmar und typografische Anführungszeichen, z. B. ❤️, Tastenkappen) und ein IVS-Selektor nach einem CJK-Zeichen. Verwaiste Tags, Selektoren an Buchstaben oder ohne Basiszeichen und gehäufte Selektoren fallen weg. Live-Bearbeiten: Ein unveränderter Alt-Titel mit solchen Zeichen wird weiter angenommen, nur geänderte Titel müssen die Bereinigung bestehen.
- **Kontakte, Fokus in der Rückfrage (3510):** Beim Verlassen eines geänderten Kontakt-Formulars („Änderungen verwerfen?“) bleibt der Fokus
  auf „Weiter bearbeiten“. Der verzögerte Start-Fokus des Formulars holt ihn nicht mehr auf die Überschrift zurück.
- **Raumdisplay: Aufräumen der Checklisten, Nacharbeiten (3063):** Eine gesperrte Ablage („Aus … entfernt“) blockiert das
  Aufräumen nicht mehr still, es entsteht wie bei einer vollen Ablage eine neue. War ein Display länger als 5 Minuten
  ohne Lebenszeichen (Display aus, Neustart), merkt Saga das am Gerät (`luecke_seit`, schon beim ersten Lebenszeichen, egal
  ob `/hallo`, Long-Poll oder `/zustand`). Wurde eine Seite danach geändert, gilt der gemerkte Abhak-Zeitpunkt ihrer
  Punkte (und der Beginn der Beobachtung bei Punkten mit unbekannter Zeit) frühestens ab der Änderungszeit der Seite: ein
  Punkt, der zwischendurch offen und wieder abgehakt war, wandert nicht zu früh in die Ablage (nur später, nie früher).
  Ein Auf- und Abhaken von Web oder Handy innerhalb zweier Abfragen bei laufendem Display bleibt unbeobachtbar. Der Takt
  verbindet sich mit `connect_timeout` (10 s), schreibt dieselbe Fehlerzeile höchstens einmal je Stunde ins Log und lädt
  eine unbeobachtete Seite nicht mehr jede Minute. Tests: `tests/raumdisplay_aufraeumen.py`.
- **Web: Anruf-Beitritt mit „zu viele Beitritte“ (2785):** Antwortet der Server auf den Beitritt zu einem laufenden Anruf mit 429
  (Ratenbegrenzung je Konto), wiederholt der Web-Client den Beitritt einmal nach `retry_after`, wenn der Server höchstens 15 s Wartezeit nennt (ohne Angabe 3 s; bei mehr gibt es gleich die Fehlermeldung), und zeigt
  im Anruffenster „Zu viele Beitritte – Beitritt wird gleich wiederholt …“. Auflegen in der Wartezeit beendet den Versuch ohne zweite Anfrage;
  ein zweites 429 meldet den Fehler wie bisher. Vorher endete der Anruf sofort. Test: `tests/browser_beitritt_429.js`. Die Grenze selbst
  (6 Beitritte je Minute und Konto) bleibt unverändert.
- **Raumdisplay, Design per Sprache (3236):** „Design auf Sayuri umstellen“ (auch wechseln, ändern, setzen, stellen …) liest das Verb am
  Satzende nicht mehr als Teil des Namens. „Design ändern“ ohne Namen und „Theme Song“/„Designer“ gehen an die KI statt
  „Dieses Design kenne ich nicht“. Englisch: „change theme“ und „theme song“ lösen den Schnellweg nicht mehr aus, ohne Verb
  zählen dort nur bekannte Namen („the Sayuri theme“).
- **API-Suche (3479):** `GET /api/v1/search` (und MCP `search_pages`) gibt `parent_id` nur noch aus, wenn die Elternseite für den
  Schlüssel lesbar ist (Seitenbeschränkung `roots`); sonst `null`, wie bei `get_page` (gleiche Hilfsfunktion). Schlüssel ohne
  Beschränkung sehen `parent_id` wie bisher. Zusätzlich steht `archived` im Treffer, sobald die Suche es liefert (neues Feld;
  die Apps nutzen `/api/notes/search` und sind nicht betroffen).
- **Raum/Echo: „Spiel Metal“ und die ehrliche Ansage (3417):** Antwortet Home Assistant mit einem Fehler (HTTP 500, z. B. Music
  Assistant „There is nothing to play here“), sagt Saga nicht mehr „Home Assistant antwortet nicht“, sondern „Home Assistant hat einen
  Fehler gemeldet“ (alle Wege über `ha_fehlertext`: Schnellweg, KI-Werkzeug, Echo, Display, Licht-/Szenen-Aktionen); „antwortet nicht“
  bleibt für Netzfehler und Zeitablauf. Der Fehlertext von HA wird nur zum Erkennen bekannter Fälle gelesen, nie vorgelesen oder
  geloggt. „Spiel X“: Ist der Treffer in Music Assistant leer (ein Künstler „Metal“ ohne Titel), probiert Saga den nächsten (höchstens
  drei Versuche, Playlist/Radio/Titel vor Künstler/Album, solange die Frist reicht) und sagt sonst „Zu „Metal“ habe ich nichts
  Abspielbares gefunden“. Die Suche nimmt jetzt auch Radiosender mit (Music Assistant hat keinen Genre-Filter). Antwortet ein Proxy vor HA mit 502/503/504, bleibt es bei „antwortet nicht“ (nie wiederholt; 504 nach dem Senden einer Aktion gilt als unbestätigt).
- **Web-Lesezeichen: Logo wird erst beim Speichern hochgeladen (3402):** Bisher ging das gewählte Bild schon beim Auswählen
  auf den Server; „Abbrechen“, „Ersetzen“ oder „Entfernen“ ließen jede Datei unbenutzt im Konto zurück. Jetzt bleibt die Auswahl bis
  zum Speichern im Browser (Vorschau von dort), hochgeladen wird erst beim Speichern, und zwar genau einmal. Scheitert der Upload,
  wird nichts gespeichert, der Fehler steht im Formular und die Auswahl bleibt; scheitert danach nur das Speichern, lädt der nächste
  Versuch nicht erneut hoch. Bestehende Logos verhalten sich wie bisher. Test: `tests/lesezeichen_logo_web.js`.
- **Aktion an ein nicht verfügbares Gerät meldet keinen Erfolg mehr (3381):** Home Assistant überspringt Geräte mit dem Zustand
  „unavailable“ beim Dienstaufruf still und antwortet trotzdem mit Erfolg. Bisher sagten der Schnellweg mit genanntem Gerät („Mach
  die Stehlampe aus“), das KI-Werkzeug und der Display-Knopf dann „ist aus“ bzw. „Erledigt“ und legten eine Rückgängig-Karte an.
  Jetzt prüft Saga den Zustand vor dem Senden: ist das Gerät nicht verfügbar, kommt „Stehlampe reagiert gerade nicht.“, es wird
  nichts gesendet und es gibt keine Rückgängig-Karte. Zustand „unknown“ wird weiter geschaltet. Szenen und Gruppen: sind alle
  Mitglieder nicht verfügbar, wird nichts gesendet; sind es nur einige, wird geschaltet und die Antwort ergänzt „N Geräte
  reagieren nicht.“ (Szene bzw. Gruppe wird von HA für die übrigen Mitglieder ausgeführt). Auch das reine Umschalten sagt jetzt „reagiert
  gerade nicht“ statt „ich weiß nicht, ob es an oder aus ist“.
- **Medien am Raumgerät: getrennter Player (3410):** Ein Player mit dem Zustand „unavailable“ (oder „unknown“) meldete bei Knopf,
  Sprache (Pause, lauter, Musik spielen) und Bibliothek „Das Gerät gibt es in Home Assistant nicht mehr“ und verleitete dazu, die
  Freigabe neu einzurichten. Jetzt sagt es „Küche reagiert gerade nicht.“ (mit dem Namen des Players); gesendet wird weiterhin
  nichts, es gibt keine Erfolgsmeldung und keine Rückgängig-Karte. Player-Gruppen, in denen einzelne Mitglieder getrennt sind,
  melden weiter ohne Zusatz Erfolg (HA überspringt die Mitglieder).
- **„Licht an“ in einem Raum ohne Lichter (3369):** Liegt im Raum des Geräts (Echo-Dot oder Display) kein freigegebenes Licht
  – der Bereich fehlt in Home Assistant oder hat keine dieser Lichter –, antwortet „Licht an/aus“ ohne Raumangabe jetzt „Im Raum X
  kenne ich keine Lichter.“ statt still an die KI zu gehen (die womöglich ein Licht in einem anderen Raum schaltete). Ein Gerät
  ohne Raum (auch eines, dessen Raum nur aus dem Gerätenamen kommt) sagt, dass es seinen Raum nicht kennt. Der Satz kommt nur,
  wenn jede Freigabe, die ein Licht sein kann (jedes `light.*` und alles mit Licht, Lampe, Leuchte im Namen, z. B. ein Schalter
  „Stehlampe“), sicher in einem anderen HA-Bereich liegt. Steht so ein Gerät im Raum oder hat es keinen Bereich, geht der Satz wie
  vor 3369 an die KI (ohne den Namensabgleich, der sonst ein Licht in einem anderen Raum schalten könnte). Kann Saga die Bereiche
  nicht lesen (kein Admin-Token, HA nicht erreichbar), bleibt es beim bisherigen Weg, nie bei dieser Behauptung; heißt eine
  Freigabe nur „Licht“, schaltet „Licht an“ diese. Raum und HA-Bereich finden auch mit führendem
  „Echo“/„Display“ im Raumnamen zusammen; passen nach dem Angleichen zwei verschiedene Bereiche („Büro“, „Buero“), zählt nur der
  genau gleich geschriebene, sonst wird nicht geraten. In der Verwaltung zeigt der Block „Home Assistant“ je Gerät, ob „Licht an“
  dort Lichter findet (mit dem Namen des HA-Bereichs) bzw. was fehlt (`licht` in `GET /api/settings/raum/{id}/ha`).
- **Raumlicht meldet Teilerfolg ehrlich (3368):** „Licht an/aus“ im Raum des Geräts sagte „Das Licht ist aus.“, auch wenn eine
  Lampe in Home Assistant nicht verfügbar war (HA überspringt sie beim Dienstaufruf still und antwortet trotzdem mit Erfolg). Jetzt
  liest Saga vorher die Zustände aller Raumlichter in einem Aufruf, schaltet nur die erreichbaren und nennt den Rest („2 Lichter
  aus, Stehlampe reagiert nicht.“, „Keins der Lichter reagiert.“). Ein Fehler oder Zeitablauf bei einem Licht bricht die übrigen
  nicht mehr ab und verschweigt die schon geschalteten nicht; beim reinen Umschalten heißt es nicht mehr „ich habe nichts
  geschaltet“, wenn vorher schon Lichter umgeschaltet wurden. Ist der Zustand gar nicht lesbar, wird nichts geschaltet und ehrlich
  gesagt, dass Home Assistant nicht antwortet. Rückgängig-Karten und Ergebnis gelten nur für tatsächlich geschaltete Lichter.
- **Musik-Schnellweg: Ort vorn im Satz und führende Artikel (3355):** „Spiel im Wohnzimmer die Testband“ und „Spiel in der Küche Mondlied“ erkennen den Ort jetzt auch vorn (ein Wort Ort nach „im/am“ bzw. „in/auf/bei“ mit Artikel; wie eine lose Ortsangabe am Ende zählt er nur, wenn er einen Player oder Raum dieses Geräts trifft, sonst bleibt der ganze Rest der Name) und suchten bisher nach „im Wohnzimmer die Testband“. „Spiel was von der Testband“ und „Spiel Mondlied von der Testband“ suchen ohne den Artikel („Testband“); gibt es keinen genauen Treffer, wird zusätzlich mit dem vollen Text gesucht und zusammengeführt („Die Ärzte“, „Das Ich“, „Die Happy“). Vage Bitten und „Spiel weiter“ unverändert.
- **Autoupdate-Schutz gilt für alle Tags, meldet sich nur einmal, Installer (3287):** Der Downgrade-Schutz kennt keine Sonderfälle mehr: Auch `2.5`, `2.5.0` und `testing-<commit>` bleiben auf dem laufenden Image, wenn das neue älter ist oder kein Label hat; nur `SAGA_ERLAUBE_ZURUECK=1` in `.env` hebt ihn auf, und die Logzeile nennt diesen Ausweg. Eine Verweigerung wird je Image-Stand nur einmal geloggt (Merkdatei `.saga-autoupdate-blockiert` im Saga-Ordner, weg nach einem Update oder wenn kein Unterschied mehr besteht), nicht alle 15 Minuten. Neu: `tools/saga-autoupdate-installieren.sh` erneuert das Skript auf einem Server mit einem Befehl (Ordner aus dem vorhandenen Skript in allen alten Formen oder als Argument, `--pruefen` zeigt nur den Unterschied, Sicherung `.vor-<Zeit>`, atomar). Tests: `tests/autoupdate_schutz.py` (jetzt je Shell sh/dash/BusyBox), `tests/autoupdate_installieren.py`.
- **Autoupdate wechselt nie auf ein älteres Image (3287):** Ein Neulauf eines alten CI-Laufs kann die gleitenden Tags (`:2`, `:latest`, `:testing`, `:rc`) auf einen älteren Stand setzen. Die Images tragen jetzt das Label `saga.commit-seq` (Zahl der Commits bis zum gebauten Commit, wächst entlang `main`; unabhängig von Uhren und Build-Zeit), und das Autoupdate (neu als Datei `tools/saga-autoupdate.sh`, vom Einrichter installiert) bleibt bei einem Image mit kleinerem oder fehlendem Label auf dem laufenden Stand und schreibt das ins Protokoll (`journalctl -t saga-autoupdate`). Wer bewusst zurück will, setzt `SAGA_ERLAUBE_ZURUECK=1` in `.env` (gilt seit dem Eintrag darüber für alle Tags, auch feste). Bestehende Server: Skript neu installieren (siehe `docs/UPGRADE-2.5.md`, „Automatisch aktuell halten“). Test: `tests/autoupdate_schutz.py` (mit docker-Attrappe, läuft ohne Docker).
- **Echo-Dots: keine Rückfrage zu einem Timer, der nicht läuft (3343):** `timer_liste` und `timer_stopp` bietet Saga der KI nur noch an,
  wenn am Dot wirklich ein Timer läuft (nicht abgelaufen); sonst fehlen die Werkzeuge, und die Anweisung sagt der KI, nie nach
  einem Timer zu fragen, „Stopp“ auf die Wiedergabe zu beziehen oder kurz zu sagen, dass kein Timer läuft. Abgelaufene, noch nicht
  zugestellte Timer zählen in `echo_timer.liste` nicht mehr mit. Innerhalb eines Gesprächs bleibt die Werkzeugliste stabil
  (Wert beim Gesprächsstart, wegen Denk-Blöcken im Verlauf und Prompt-Cache). Test: `tests/echo.py`.
- **Echo/Display: „Spiel …“ und Mediensteuerung ohne Raumangabe gehen an den eigenen Player (3342):** Bisher fragte ein Echo-Dot
  „Wo soll ich spielen: …?“, weil sein Sendspin-Player in Home Assistant keinen Bereich hat und deshalb nicht als „im Raum“ galt.
  Jetzt gilt ohne Ort zuerst der Player dieses Geräts, ohne Rückfrage: beim Display sein eigener Lautsprecher, beim Echo der
  freigegebene Player mit genau dem Namen des Geräts (normalisiert gleich, kein Teiltreffer). Dasselbe gilt für Pause, Weiter,
  lauter, leiser und nächstes/vorheriges Lied, sobald dieser Player spielt (auch wenn im Raumbereich etwas anderes läuft). Mit
  Ortsangabe („im Wohnzimmer“) gilt weiter der genannte Player; ohne eigenen Player bleibt es bei Raumbereich bzw. Rückfrage.
  Gemeinsame Wahl: `raum_medien.eigener_player`. Tests: `tests/raumdisplay_musik.py`, `tests/raumdisplay_medien.py`.
- **Block-Menü „/“ ragt nicht mehr aus dem Fenster (3308):** Am unteren Fensterrand klappt das Menü nach oben, wenn
  unten kein Platz ist (Editor.js prüfte nur das Ende des Editors, nicht das Fenster).
- **Testumgebung: Treiber-Reihen ohne Aufrufer (3309, nur für Entwickler):** `browser_tiptap_live.js` lief bisher mit `notes.live` aus
  und prüfte nur „Live aus“ (1 OK); jetzt schaltet `innen.sh` für diese Reihe `notes.live` an (`UMG_LIVE=1`, `konten.py`) und die kurze
  Materialisierungsfrist (`COLLAB_MAT_DELAY=0.5`), die echte Live-Prüfung läuft. `browser_gedaechtnis.js` hat mit `tests/gedaechtnis_web.py`
  einen automatischen Aufrufer (Server der Umgebung, Fake-Modell, Rig, Chromium und Firefox); der Handlauf `gedaechtnis_web.sh` bleibt.
  `browser_horn_gruppe.js` (Lastmessung `tools/perf/horn_last.py`) und `browser_rang345.js` (Messreihe, Stunden) sind bewusst
  Laborreihen (`// labor:`), von Hand auf saga-test.
- **Testumgebung: rote Reihen aus dem Gesamtlauf (3296–3299):** Editor-Reihen bekommen Admin `editor.engine = choice`
  (`UMG_EDITOR`) und Tiptap-Reihen `SAGA_EDITOR=tiptap`; Treiber- und Laborreihen tragen die Kopfzeile `treiber:`/`labor:` und
  werden von `umgebung.sh lauf` als „übersprungen“ ausgewiesen statt mit rc=2 rot zu werden; Reihen mit eigener Instanz (`einport.py`,
  `horn_admin_eingebaut.py`) laufen ohne Server der Umgebung, `horn_uebergabe_voll_2455.py` als Art `knoten`; CalDAV-Passwort,
  Testuhr, Linkvorschau und Fake-KI für weitere Reihen; der Auswerter erkennt weitere Ausgabeformate. Tests robust gemacht:
  `kollegin_fehler.py` (Testuhr auf Mittag), `browser_status.js` („bis morgen“), `browser_widget_slash_neu.js` (fehlende
  Browser-Engine = SKIP). Nur Test-Werkzeug, kein Eingriff in den Server.
- **Raumdisplay: Feld „Aktivierungswort“ ehrlich (3188):** Das Display meldet beim Lebenszeichen (`hallo`) seine
  Wake-Word-Modelle, Saga speichert sie je Display (ohne Migration, in `einstellungen`) und liefert das gewählte Wort jetzt
  auch in `/zustand` (`wake_word`) – vorher kam es dort nie an. In Einstellungen › Raumdisplays › Assistent steht statt
  Freitext eine Auswahl der gemeldeten Modelle; ein gespeichertes Wort ohne Modell (z. B. „Hey Saga“) erscheint als Warnung
  („… es hört auf ‚Hey Jarvis‘“). Displays mit älterer App behalten das Freitextfeld mit Hinweis, der Platzhalter
  „Hey <Name>“ ist weg. Echo-Dots unverändert.
- **Raumdisplay/Echo: Home Assistant – Frist vor dem Schalten, Richtungswörter, toggle (3080, Restbefunde der Prüfung von
  2960/2962):** Bleiben vor dem Dienstaufruf weniger als 5 s der Sprach-Frist, geht nichts mehr an Home Assistant („Dafür
  reicht die Zeit nicht mehr – ich habe nichts geschaltet.“). Läuft die Zeit erst nach dem Senden ab, heißt es ehrlich
  „geschickt, aber keine Bestätigung – bitte nachsehen“ statt „antwortet nicht“, und in derselben Anfrage geht für dieses
  Gerät kein zweiter Befehl mehr raus (vorher konnte das Modell den Aufruf wiederholen und ein Umschalten damit
  zurückdrehen; eine automatische Wiederholung im Code gab es nicht). Die Richtungsprüfung nach gelesenen Daten erkennt
  „nicht an“ als Verneinung (dann Rückfrage), kennt „anknipsen“, „ausknipsen“, „schließ“ und Wörter auf Spanisch und
  Russisch; Thai hat keine Wortliste, dort fragt das Display nach gelesenen Daten weiter nach. „auf“ gilt bewusst nur für
  Abdeckungen: „Heizung auf“ führt zur Rückfrage statt zu einer geratenen Richtung. Ein Aktionsname wie „Küchenlicht aus“
  gilt auch mit „ausmachen“ oder „ausschalten“ als genannt (nie mit „an“), „Rollläden“ passt zu „Rollladen“. Umschalten
  (toggle) mit gesagter Richtung („Mach das Licht im Flur an“, freigegeben ist nur Umschalten) liest erst den Zustand und
  schaltet nur, wenn das Gerät gerade im anderen Zustand ist; ist der Zustand unbekannt oder die Richtung verneint bzw.
  unklar, wird nichts geschaltet. Ohne Richtungswort („Schalte das Licht um“) bleibt es wie bisher; „auf“/„zu“ vor einem
  Artikel („Licht auf der Terrasse“, „zu Hause“) zählt dabei nicht als Richtung. Dasselbe gilt jetzt auch im Schnellweg ohne
  KI: „Licht an“ oder „Schlafzimmerlicht aus“ bei einer Lampe, für die nur Umschalten freigegeben ist, schaltet nach dem
  Zustand um (ist sie schon an: „Licht ist an.“) statt abzulehnen (bisher „Das darf ich hier nicht schalten.“, mit 3289 „Einschalten ist für Licht nicht freigegeben.“).
  Bei https meldet eine geänderte Adresse „bitte die Verbindung testen“ statt „Token neu eintragen“ (dort pinnt
  der Test neu). Theme-Sätze in
  Mehrzahl, gebeugt oder mit „Thema“ („Mach die neuen Designs an“, „Themes“, „Darstellungen“) gehen nicht mehr an den
  Home-Assistant-Schnellweg. Keine Migration.
- **HA-Freigaben: eine Freigabe je Gerät statt ein Eintrag je Aktion (3289):** In Einstellungen › Raumdisplays ›
  Home Assistant (Displays und Echo-Dots) wählt man je Gerät nur noch Entität und Namen. Standard sind alle Aktionen der
  Domäne (Lampe: an, aus, umschalten; Media-Player: an/aus, abspielen, Pause, Stopp, nächster/vorheriger Titel,
  lauter/leiser); unter „Erweitert“ lassen sich einzelne abwählen. Player-Kachel, `medien` und Musik („Spiel …“) brauchen
  wie bisher nur einen freigegebenen Player, keine Einzel-Aktion. Abdeckungen (Rollläden), Schlösser
  und Alarmanlagen bekommen keinen Vollzugriff: Dort zählt nur, was bewusst angehakt ist. KI-Werkzeug (`ha_aktion` mit
  Name und Wirkung), Schnellweg und Knöpfe prüfen gegen diese Liste; eine abgewählte Aktion lehnt Saga mit klarem Satz ab
  („Ausschalten ist für Flurlicht nicht freigegeben.“). Am Display zeigt eine Lampe mit Umschalten nur noch einen Knopf
  (`/zustand` im bisherigen Format, alte Displays laufen weiter). Migration 55 fasst bestehende Einträge je Entität
  zusammen, auch zehn Einträge eines Players (Name des ersten, Aktionen vereinigt, nie mehr Rechte als vorher); `PUT …/ha` nimmt das alte Format weiter an.
  Helligkeit und Farbe kann Saga weiterhin nicht schalten.
- **HA-Freigaben: Standard je Geräteart, bestehende Freigaben nachgezogen (Nachtrag zu 3289):** Lampen haben immer
  alle üblichen Aktionen (an, aus, umschalten). Rollläden, Jalousien, Markisen, Vorhänge und Lüftungsklappen (Home
  Assistant `device_class` `shutter`, `blind`, `shade`, `awning`, `curtain`, `damper`) bekommen beim Hinzufügen wie Lampen
  alle Aktionen (auf, zu, stopp, umschalten). Sensibel ohne Standard bleiben Fenster (`window`) und Abdeckungen ohne oder
  mit unbekannter Klasse (könnten ein Tor sein), Schlösser und Alarmanlagen; Tore, Garagen und Türen (`garage`, `gate`,
  `door`) bleiben fest gesperrt. Klima und Saugroboter waren schon normal. Migration 56 ergänzt bestehende
  Lampen-Freigaben um die fehlenden Aktionen (auch „nur umschalten“ → „Licht aus“ geht danach direkt) und gibt Rollos, bei
  denen noch keine Aktion angehakt war, den neuen Standard; die Klasse kommt aus der gespeicherten Freigabe, Home
  Assistant muss dafür nicht erreichbar sein. Angehakte Rollo-Aktionen, Fenster, Tore und alle anderen Geräte bleiben, wie
  sie sind; die Migration nimmt keine Aktion weg. Beim Ausführen prüft Saga wie bisher live gegen Home Assistant.
- **Sandbox-Banner im Admin (2925):** Der Banner sagte, Mitteilungen würden „zurückgehalten“. Tatsächlich verwirft der
  Sandbox-Modus Push-Aufträge (nur Föderation und Webhooks werden zurückgehalten). Der Text sagt das jetzt so, in allen
  Sprachen.
- **Anrufe: Freizeichen verstummte nach einem Ton (3141):** Bei einem 1:1 über einen Knoten (ab Werk an) ist das
  Gerät der anrufenden Person schon während des Klingelns mit dem Knoten verbunden. Das galt im Web als „verbunden“, das
  Freizeichen endete nach etwa einer Sekunde. Jetzt läuft es im Takt (425 Hz, 1 s an, 3 s aus) weiter, bis jemand anderes
  beitritt, ablehnt oder der Anruf endet; der Puls am Bild und „Klingelt bei den anderen …“ bleiben ebenso. Gleiche
  Ursache in iOS und Android (eigener Branch in saga-apps). Test `tests/anrufe_freizeichen.py` (Browser, 30 s ohne Annahme).
- **Anrufe: Freizeichen im Web – Nachträge (3314):** Ist die Einstellung `chat_v3` aus, trägt die Teilnehmerliste kein
  „me“. Kam sie während des Klingelns an (z. B. weil ein zweites eigenes Gerät beitrat), zählte das Web die eigenen
  Geräte als „jemand anderes“ und beendete das Freizeichen zu früh. Eigene Geräte erkennt der Client jetzt auch an der
  Kennung. Außerdem: „Klingelt bei den anderen …“ steht auch nach einem erneuten Verbinden mit dem Knoten, und ein
  Wechsel zwischen „Klopft an …“ und „Klingelt …“ während des Klingelns wird auch mit Knoten nachgezogen.
- **Testversion: Neulauf eines alten Commits rollt die Server nicht mehr zurück (3287):** Die Action „Testing“ setzt
  `:testing`, `:rc`, `:latest` und `:<major>` (Saga, Gjallarhorn, Relais) nur noch, wenn der Commit der aktuelle Kopf
  von `main` ist. Ein später gestarteter oder von Hand neu angestoßener Lauf für einen älteren Stand baut nur
  `:testing-<commit>`. Bisher hätten Server mit Autoupdate dann still auf den älteren Stand gewechselt.
- **Raumdisplay: Rezept-Karte ohne Zutaten und Schritte (3207):** Rief das Modell `nachlesen` nur mit Titel und Hinweis
  auf (Listen leer), zeigte das Display eine Karte, die wie ein leeres Feld wirkte. Jetzt geht so ein Aufruf als
  Werkzeugfehler mit klarer Anweisung ans Modell zurück, und es setzt mit Zutaten und Schritten neu an. Zu lange
  Einträge werden an einer Wortgrenze mit „…“ gekürzt statt mitten im Wort. Je Aufruf steht eine Logzeile nur mit Zahlen
  im Server-Log (Anzahl Zutaten/Schritte, Länge des Hinweises, verworfene und gekürzte Zeilen), nie mit Inhalten.
- **Übersetzungs-Werkzeug sortiert nicht mehr alle Sprachdateien um (3283):** Die Dateien `saga/i18n/*.json` stehen
  jetzt einmalig sortiert wie `tools/i18n.py` sie schreibt (nur Reihenfolge, Inhalt gleich). Bisher standen je Sprache
  308 Schlüssel außer der Reihe, und jedes `add`/`sync` erzeugte ~2200 Diff-Zeilen pro Datei. `check` meldet eine
  falsche Reihenfolge jetzt als Fehler. Neu: `tools/i18n.py neu <datei.json>` trägt neue Texte in alle Sprachen auf
  einmal ein (alles oder nichts, nur die neuen Zeilen im Diff), `sortieren` repariert die Reihenfolge. `sync` behält
  vorhandene deutsche Pluralformen (bisher wurde z. B. aus „1 verbundene App“ wieder „1 verbundene Apps“).
- **Board in einer Seite lädt am Handy nicht mehr zäh (3156):** Bei einem Board mit vielen Karten (z. B. 300 Karten mit je mehreren
  Auswahl-Chips) setzte Saga bisher bis zu 60 Karten je Spalte auf einmal ein und rechnete Stil und Layout für alle Karten, auch
  für die außerhalb des Bildschirms: ein Task von mehreren 100 ms (gedrosselt), in dem die Seite stand. Jetzt setzen nur die ersten zwei Spalten ihre ersten 12 Karten sofort ein, der
  Rest füllt sich in kleinen Häppchen, und Karten außerhalb des Sichtfensters überspringen Stil, Layout und Zeichnen
  (`content-visibility: auto` mit kleinem Platzhalter von etwa einer einfachen Karte, damit das Board auch bei nie gezeichneten Spalten nicht zu hoch wird; im Druck aus, `beforeprint` setzt dann alle Karten sofort ein). Kein Datenverlust, Verhalten sonst unverändert (Tests `browser_db_board_nachladen.js`).
- **Raumdisplay: Namensfeld der HA-Freigaben mit Breite und sichtbarem Label (3081):** In Einstellungen › Raumdisplays › Home Assistant war das Namensfeld jeder freigegebenen Zeile zu einem winzigen Quadrat geschrumpft (die Checkbox-Regel galt für alle Eingaben). Die Regel gilt jetzt nur noch für Checkboxen und Radios; das Feld hat volle Zeilenbreite und das sichtbare Label „Name auf dem Display“.
- **Raumdisplay: Schnellweg bei „Dark-Theme“ und beschreibenden Wörtern (3064, aus der Prüfung von 3049):** „Das Dark-Theme“
  stellt Dunkel ein, „Das Light-Theme“ Hell (nur zusammen mit Theme/Design; „Mach das Light an“ bleibt Licht). „Das neue
  Theme“, „Mein Lieblings-Theme“, „Das alte Theme“ und ähnliche Sätze nennen keinen Namen: Der Schnellweg beansprucht sie
  nicht mehr mit „Das Theme kenne ich nicht“, sie gehen an die KI (auch „Mach das neue Design an“). Ein Satz mit Theme,
  Design, Darstellung oder Farbschema (auch „Lieblingsdesign“; Mehrzahl, gebeugte Formen und „Thema“ seit 3080) geht nie an
  den Home-Assistant-Schnellweg; die
  Richtungswörter und die Auflösung der HA-Aktionen sind unverändert. Keine Migration.
- **Raumdisplay: alter Standardname und gleichzeitiges Umbenennen (3077, aus der Prüfung von 3056):** Displays, die vor
  3056 ohne Namen gekoppelt wurden, heißen intern „Raumdisplay“; mit Raum zeigt das Display jetzt nur den Raum („Küche“
  statt „Raumdisplay · Küche“). Es gilt genau dieser frühere Standardwert (nur auf Deutsch vergeben), ähnliche oder frei
  gewählte Namen bleiben; ohne Raum bleibt „Raumdisplay“. `PATCH /api/settings/raum/{id}` liest den alten Stand jetzt unter
  `FOR UPDATE` in derselben Transaktion wie das Schreiben: Zwei gleichzeitige Änderungen (eine nur am Raum, eine mit eigenem
  Namen) laufen nacheinander, der eigene Name geht nicht mehr verloren. Keine Migration.
- **Raumdisplay: Schnellweg erkennt mehr Schreibweisen (3049, Nachtrag):** „Sajuri“, „Sayori“ und „Sayury“ (so schreibt Whisper
  den Namen gern) gelten wie „Sayuri“; ein Komma vor „bitte“ am Satzende („Mach Sayuri an, bitte.“) stört bei keinem Muster mehr
  (Theme, Listen, Uhrzeit, Timer); dazu „Theme: Pergament“, „Schalte auf Sayuri um“ und „Das Saga-Theme“. Fragen („Ist das
  Saga-Theme schön?“) und Sätze mit mehr Inhalt („Ich mag Sayuri“) gehen weiter an die KI. Weitere Schreibweisen stehen in
  `_SAYURI_WHISPER` in `saga/raum_schnell.py`. Keine Migration.
- **Raumdisplay: „zu viele Anfragen“ und interne Fehler in der Sprache des Displays (3029):** `POST /api/raum/v1/sprache` liefert
  bei 429 `raum_zu_viele` und 500 jetzt `sagen` und `sprache` (Sprache des Displays) wie bei allen anderen Fehlern; `error` bleibt in
  der Sprache des Kontos. Bisher las das Display den Text in der Kontosprache mit der Stimme der Display-Sprache vor. Keine Migration.
- **Raumdisplay-KI: fehlendes Guthaben und Ausgabengrenze werden als Einrichtungsfehler gemeldet (3032):** Die API meldet
  fehlende Abrechnung als 402 und eine erreichte Ausgabengrenze als 429 mit `error.details.error_code`
  (`enforced_`/`contract_`/`linked_organization_spend_limit_reached`). Saga machte daraus „Bitte versuch es gleich noch
  einmal“ bzw. „ausgelastet“, obwohl Warten nichts hilft. Jetzt kommt `grund: "abrechnung"` und der Satz „Der Sprachassistent
  ist gerade nicht richtig eingerichtet.“; das Kontingent wird zurückgebucht. Im Log steht eine klare Zeile (ohne Meldungstext
  der API, ohne Schlüssel). Beim eigenen Schlüssel zeigt Einstellungen › Raumdisplays den Grund (`fehler: "abrechnung"`) bis
  zum nächsten erfolgreichen Aufruf. Andere 429 bleiben `ausgelastet`. Keine Migration.
- **Raumdisplay-KI: Schlüssel ohne Workspace wird erkannt (3017):** Ist der in der Verwaltung hinterlegte Anthropic-Schlüssel
  keinem Workspace zugeordnet, antwortet die API jedes Mal mit 400; im Log stand nur „BadRequestError 400 (dienst)“. Saga erkennt
  das jetzt (`grund: "schluessel"` in `raum_ki_fehler`), schreibt eine verständliche Logzeile („Schlüssel ohne Workspace – in
  Admin › Raumdisplay-KI einen Workspace-Schlüssel eintragen“, ohne Inhalte und ohne Schlüssel) und lässt das Display sagen „Der
  Sprachassistent ist gerade nicht richtig eingerichtet.“ Das Kontingent wird wie bei anderen Fehlern zurückgebucht. Andere 400er
  bleiben `dienst`. Keine Migration.
- **Folgeaufgaben wiederkehrender Aufgaben lösen `task.created` aus (2821):** Beim Abhaken einer wiederkehrenden Aufgabe (Web,
  Apps/Widget, `/api/v1`, MCP `complete_task` – alle über denselben Weg) feuerte Saga nur `task.completed` für die alte Aufgabe;
  Webhooks sahen die Folgeaufgabe nicht (Widgets und „Heute“ frischten schon über `task.completed` auf). Sie meldet sich jetzt mit genau einem `task.created`. Im Webhook
  steht dafür `data.recurring: true` (nur bei Folgeaufgaben, sonst fehlt das Feld), damit Empfänger sie herausfiltern können.
  Keine Migration. Kalender/CalDAV legen keine Aufgaben an.
- **Adressbuch: Verklemmung, Suche, 401 (2396):** Ein Kontakt-DELETE und das Löschen genau dieses Kontos sperren jetzt in gleicher
  Reihenfolge (erst Adressen, dann Kontakt), ebenso „Aus Kontakten entfernen“ der alten API
  (`DELETE /api/chat/contacts/…`); die seltene Postgres-Verklemmung (500) entfällt. Die Suche `GET /api/contacts?q=`
  fragt die Konten-Zuordnung einmal statt je Kennung ab (Ergebnis und Sichtbarkeit unverändert). Die 401-Antwort trägt
  `Cache-Control: no-store`.
- **Aufgabe aus der App anlegen löst jetzt `task.created` aus (2354):** Das Teilen/Kurzbefehl-Ziel `POST /api/app/capture`
  (und `/api/capture` der PWA) legte Aufgaben an, ohne das Ereignis zu senden – Webhooks, wartende Aufträge und
  Heute-Widgets sahen sie nicht. Web, App, PWA und `/api/v1` senden es nun genau einmal (Folgeaufgaben wiederkehrender Aufgaben: siehe 2821).
- **Webhooks bei offener 2FA-Pflicht: Ablauf und Obergrenze (2794):** Bei eingeschaltetem „Strenge Sperre bis zur Einrichtung“
  hält Saga Webhook-Meldungen eines Kontos ohne zweiten Faktor zurück. Das ging bisher unbegrenzt: der Ausgangskorb wuchs, und
  nach der Einrichtung kam eine Flut alter Meldungen. Jetzt werden zurückgehaltene Meldungen nach 7 Tagen als verworfen
  beendet (Grund `mfa_hold_expired`), und je Hook bleiben höchstens 100 zurückgehaltene, darüber fallen die ältesten weg
  (`mfa_hold_overflow`). Beides steht im Webhook-Protokoll. Keine Migration; Standard der Sperre bleibt aus.
- **OAuth-Zustimmung: Abstand bei der Passkey-Bestätigung (2771):** Auf dem Bestätigungsschritt klebte die Beschriftung
  „Passwort oder Code aus der Authenticator-App“ direkt unter dem Passkey-Knopf. Wie auf der Anmeldeseite trennt jetzt die
  Linie „oder“ beide Wege (nur wenn es einen Passkey gibt und auch Passwort oder Code gelten).
- **Raum-Signale: Bereinigung im laufenden Anruf, Abgangs-Guthaben nur ohne frischen Beitritt (2783):** Seit dem
  Token-Topf (2436) gab es keine Obergrenze mehr für die Gesamtzahl der Signale je Anruf, und die Tabelle `chat_call_signal`
  wurde erst nach dem Anruf geleert (bei einem Anruf bis 12 h wuchs sie so lange). Jetzt löscht der Server Signale, die
  älter als 10 Minuten sind, auch im laufenden Anruf (alle 30 s, höchstens 20 000 Zeilen je Lauf, bei Rückstand gleich
  im nächsten Takt weiter; neuer Index `chat_call_signal_created`); Abholung (`GET …?after=`) und Live-Ereignis liegen weit darunter, ein Gerät ohne
  Lebenszeichen verlässt den Anruf nach 45 s. Das Abgangs-Guthaben (2436) gibt es nur noch für Abgänge, denen kein Beitritt
  desselben Geräts in diesem Anruf in den letzten 60 s vorausging – eine Gehen-und-Kommen-Schleife erschleicht sich so
  keine freien Schlüsselwechsel mehr (der Wechsel kostet dann aus dem Topf). Eine eigene Beitrittsrate je Gerät braucht es
  nicht: `/join` ist lokal schon je Konto auf 6 Beitritte je Minute (Übernahmen: 20) begrenzt; das 429 nennt jetzt wie im
  Raum `retry_after` und `Retry-After`. Tests `tests/anrufe_signal_deckel.py` (neu), `tests/anrufe_signal_ziele.py`
  (Abgang kurz nach Beitritt).
- **Große Knoten-Anrufe: Signal-Grenze als Token-Topf je Gerät, Abgänge gratis (2436, 2449,
  [docs/APP-API.md](docs/APP-API.md) „Signal-Budget“):** Bisher hatte ein Raum-Anruf ein Gesamtbudget über die ganze
  Dauer (nach etwa 60 Abgängen bei 50 Teilnehmenden, 30 bei 100, bekam jeder für den Rest des Anrufs 429 und keine neuen
  Frame-Schlüssel mehr) und je Gerät 240 Anfragen je Minute (im Beitrittssturm mit Ton 100 63–66× 429). Jetzt hat jedes
  Gerät einen Topf, der gleichmäßig nachwächst: Fassung 240 + 8 je anderem Endpunkt, Nachwachsen 240 + 6 je anderem
  Endpunkt und Minute. Gezählt werden **Ziele**, nach Größe gewichtet (je angefangene 4096 Zeichen ein Token – fkey,
  fkey-ack und state kosten 1, ein volles Signal 6); damit ist der Topf zugleich die Byte-Grenze (bei 100 Endpunkten
  höchstens rund 7,6 MB in der ersten und 3,4 MB in jeder weiteren Minute je Gerät statt bisher bis zu 480 MB). Ein Abgang
  schreibt allen Verbliebenen den folgenden Schlüsselwechsel (fkey und fkey-ack an alle) gut, stapelt nicht und gilt für
  höchstens 12 Abgänge je Anruf und Minute. Als Sicherheitsnetz gegen Fluten winziger Anfragen bleiben höchstens 600
  Anfragen je Gerät und Minute (ein Beitrittssturm braucht rund 300). 429 nennt im Raum immer `retry_after` (bis 60 s),
  außer eine Anfrage passt nie. Gilt auch für Signale anderer Server (`saga/fed_calls.py`: der führende Server prüft
  wie lokal, ein folgender mit doppeltem Spielraum, beide ohne Gesamtbudget). `GET /api/calls/config` meldet die Werte in `limits` (`sig_burst`, `sig_burst_peer`,
  `sig_fill`, `sig_fill_peer`, `sig_token_b`, `sig_req_rate`). 1:1 ohne Raum bleibt unverändert. Tests `tests/anrufe_signal_topf.py`,
  `tests/anrufe_signal_ziele.py`.
- **Knoten-Anruf (Web): Schlüssel bei Entschlüsselungsfehler gedrosselt nachfordern (2441, [docs/HORN-E2E.md](docs/HORN-E2E.md)
  §4):** Laufen in kurzer Zeit 16 oder mehr Schlüssel-Generationen eines Senders durch, hält ein Empfänger einen alten
  Schlüssel mit derselben Nummer (kid) und meldet `auth` statt „kein Schlüssel“. Der Empfänger fordert nun bei `nokey` und
  `auth` nach, auch für einen Sender ganz ohne fkey (`n: -1`, Sitzung `0000000000000000`), höchstens einmal je Sender und
  Fenster: erste Anforderung nach 2 s plus 0–1 s Streuung, ohne Erfolg 5, 10, 20, dann alle 30 s. Der Sender sammelt
  Nachforderungen 250–500 ms und schickt seinen neuesten Schlüssel an alle Anfragenden in einer Anfrage, je Empfänger
  höchstens einmal je 2 s. Ein größerer kid-Raum bräuchte eine Versionsaushandlung (2.5-Clients und FrameCryptor mit
  `keyRingSize` 16 verwerfen kid ≥ 16) und kommt deshalb nicht in diesem Schritt. Test `tests/horn_nachfordern.js`.
- **Frame-Schlüssel und Zustand gehen bei 429 auf /signal nicht mehr still verloren (2437):** Server: Die 429-Antwort von
  `POST /api/calls/{id}/signal` nennt jetzt `retry_after` (ganze Sekunden, aus der tatsächlich greifenden Grenze) im Body und
  im Kopf `Retry-After`, wie bei `/horn`. Greift die Rate je Gerät, ist es die Zeit bis zum nächsten freien Platz; beim Budget
  nur, wenn es sich in höchstens 10 s erholt (nächste Gesprächsminute) – bei der harten Obergrenze und vor der Annahme bleibt
  das Feld weg (die Clients versuchen es dann nur noch kurz mit 1/2/4 s). Nur zusätzliche Felder, nichts bricht. Web: fkey und state werden nach `retry_after`
  (sonst 1/2/4 s, 0,5–10 s, bis 25 % Streuung) höchstens 3-mal erneut gesendet, je Ziel und Art nur der neueste Stand (eine verspätete 429 legt keinen älteren Schlüssel über einen neueren), nicht mehr nach
  Anrufende oder wenn das Ziel gegangen ist; wie in den Apps.
- **Föderierter Knoten-Anruf mit einem Saga-2.5-Server (2439):** Hat die Gegenstelle mehr als 10 Geräte im Anruf, lehnt Saga 2.5 das
  gebündelte Signal (Frame-Schlüssel) mit 400 ab – dort kam kein Schlüssel an, der Client bekam 502. Bei 400 und mehr als 10 Zielen
  sendet Saga jetzt in Teilen zu je 10 erneut (nur die Ziele dieser Instanz, nichts doppelt) und merkt sich die Instanz eine Stunde lang.
- **Anruf (Web): Knotenwahl braucht Mindestzahl Pings (2345):** Unter Last kommen von den 5 Pings der Probe oft nur 1–3 an. Eine Messung mit weniger als 3 gültigen Pings (`K.MIN_PINGS`) zählt jetzt nicht mehr als „besser“ (laufender Betrieb) und rückt beim Beitritt ans Ende der Rangfolge; der aktuelle Knoten nimmt bei dünner frischer Probe seine eigenen Pings.
- **Mesh-Anruf (Web): gewartete Signale gegangener Geräte verfallen (2433):** `R.pre` wird beim Abgang eines Geräts (Teilnehmerliste, `dropLink`) geleert.
- **Föderiertes 1:1 (Web): Wiederaufbau nach Netzwechsel (2759):** Der verlorene Knoten (horn-1) wird beim Wiederaufbau nur so lange nicht gemieden, bis er selbst gescheitert ist. Danach steht er in `avoid`, der Server nennt den Tunnel-Knoten, und das Gerät verbindet sich, statt nach 2 min aufzugeben. Test: `tests/horn_avoid_2360.js` (Fall 6).
- **Anruf (Web): angefragter Knoten nie selbst in `avoid` (2759, Nachtrag):** Der Server antwortet mit 409, wenn der angefragte Knoten in `avoid` steht. `hornFresh` nimmt ihn deshalb heraus (Draining-Rückfall auf den einzigen Knoten, Knoten aus `H.bad`, Wiederaufbau zu `rcKeep`). Test: `tests/horn_avoid_2360.js` (Fall 7).
- **Anrufe über Knoten: gescheiterte Knoten bleiben beim Neuversuch gemieden (2360):** Der Web-Client leerte die Liste
  der gemiedenen Knoten (`avoid`) vor jedem neuen Versuch und fragte so immer wieder nach demselben unerreichbaren
  Knoten. Im föderierten 1:1, das dieser Server führt, kam ein eigenes Gerät, dessen Netz nur die Saga-Adresse erreicht,
  dadurch nie auf den eingebauten Knoten und gab mit „Die Verbindung zum Anruf-Knoten ließ sich nicht
  wiederherstellen.“ auf. Jetzt bleiben gescheiterte Knoten 60 s gemieden; nennt der Server ohne sie keinen Kandidaten
  mehr, beginnt ein neuer Durchgang mit allen Knoten, damit niemand ausgesperrt bleibt. Test `tests/horn_avoid_2360.js`.
- **MCP: `replace_page_content` und `update_block` sichern den alten Stand im Verlauf (2742):** Die 5-Minuten-Drossel
  des Versionsverlaufs konnte den Stand vor dem Ersetzen verschlucken, obwohl die Werkzeugbeschreibung ihn verspricht.
  `replace_page_content` sichert jetzt immer, `update_block` ebenso, außer der Aufruf folgt direkt auf die eigene
  letzte Änderung desselben Tokens (dann die übliche Drossel, damit viele Block-Änderungen hintereinander den Verlauf
  nicht mit Zwischenschritten füllen). Die Beschreibungen beider Werkzeuge sagen das jetzt genau.
- **Bestätigen mit einem Passwort aus 6 Ziffern (2499):** Die Bestätigung vor API-Tokens, Änderungen unter „Anmeldung
  & Sicherheit“ und „Neu beginnen“ im Chat schickte 6 Ziffern immer als Code der Authenticator-App. Ein Passwort aus
  6 Ziffern (z. B. LDAP) ging dort nicht. Das Web schickt das Feld jetzt als `secret`, und der Server prüft es wie die
  OAuth-Zustimmung (eine gemeinsame Funktion): 6 Ziffern bei einem Konto mit Authenticator-App erst als Code, dann als
  Passwort. Ein falscher Wert zählt bei beiden Sperren je einmal, die bisherigen Sperren gelten weiter; `code` und
  `password` bleiben unverändert ([docs/APP-API.md](docs/APP-API.md)).
- **Formel, die eine weiter hinten stehende Formel verwendet, rechnet wieder (2748):** Die Formeln einer Zeile liefen in
  der Reihenfolge der Spalten. Stand die verwendete Formel weiter rechts, war sie noch nicht gerechnet und das Ergebnis
  blieb leer. Jetzt rechnet der Server in der Reihenfolge der Abhängigkeiten.
- **„Heute“ springt beim Laden nicht mehr nach unten (2604):** Die Lagezeile unter der Begrüßung (Datum, Termine,
  Aufgaben) hatte keine Höhe, bis das Skript sie füllte. Kam das erste Bild vorher, rutschten Schnellaktionen und
  „Weitermachen“ eine Zeile nach unten. Die Zeile hält ihren Platz jetzt von Anfang an.
- **Aufträge: „Alte Fassung ansehen“ zeigt wieder etwas, wenn das Detail neu gezeichnet wird (2723):** Kam
  zwischen Klick und Antwort ein Live-Ereignis mit neuem Stand, landete die alte Fassung am schon ersetzten Knopf und
  man sah nichts. Jetzt erscheint sie am neuen Knopf derselben Änderung.
- **Anruf-Knoten ausgelastet auch beim 1:1-Start (2427):** Ein 1:1-Anruf über Knoten fällt auf direkt zurück, wenn kein
  Knoten frei ist. Waren die Knoten nur ausgelastet, hieß es bisher trotzdem „Anruf-Knoten nicht erreichbar – direkt
  verbunden“. Jetzt meldet der Server das wie beim Beitreten mit `busy: true` (auch im föderierten Direkt-Chat, über
  `node_busy` von der Gegenstelle), und das Web zeigt „Anruf-Knoten ausgelastet – direkt verbunden“. Die Apps zeigen
  noch ihren eigenen Hinweis.
- **Föderierter Anruf: beide rufen sich gleichzeitig an (2359):** Rief man jemanden auf einem anderen Server an,
  während dessen Anruf bei einem selbst noch klingelte, kam „Du telefonierst gerade schon“. Jetzt kommt wie lokal
  „{name} ruft dich gerade an – nimm den Anruf an“ mit dem klingelnden Anruf. Drückten beide fast gleichzeitig,
  klingelte es bisher bei beiden. Jetzt entscheiden beide Server gleich: Ein Anruf klingelt, der andere Versuch bekommt
  denselben Hinweis. Mit einem älteren Server auf der Gegenseite kann es wie bisher bei beiden klingeln.
- **Aufträge, die auf dich warten: „Nochmal“ und „Als Aufgabe anlegen“ (2504):** Wartet ein Auftrag, weil Rechte
  fehlen (Seite nicht mehr geteilt, KI oder Einwilligung weg), gab es bisher nur „Auftrag abbrechen“. Jetzt stehen unter
  dem Grund drei Knöpfe. „Nochmal“ setzt denselben freigegebenen Plan ab dem offenen Schritt fort; Erledigtes wird nicht
  wiederholt. Vorher prüft der Server die Rechte neu. Fehlen sie noch, bleibt der Auftrag stehen und das Detail sagt
  warum. „Als Aufgabe anlegen“ zeigt wie bei einer Absage eine Plan-Karte. Erst „Passt, los“ ersetzt den wartenden
  Auftrag („Stattdessen als Aufgabe angelegt.“); „Lieber nicht“ lässt ihn stehen. Neu für Apps: `POST
  /api/ai/jobs/{id}/retry`, `replaces` beim Anlegen, `actions` `retry`/`as_task` und `alternative` im Detail
  ([docs/APP-API-KI.md](docs/APP-API-KI.md) Abschnitt 10). Rückfragen der KI laufen jetzt durch denselben Stilprüfer wie
  ihre übrigen Sätze; fällt eine durch, fragt sie neutral „Was davon meinst du?“ und die Auswahl bleibt. Rückgängig auf
  einer Seite prüft den Stand und holt die alte Fassung in einem Schritt zurück, damit kein Speichern mehr
  dazwischenkommt.
- **Gedächtnis: recall findet wieder etwas bei allgemein gestellten Fragen, Hooks suchen nicht mehr mit Systemtexten
  (2715, [docs/MEMORY.md](docs/MEMORY.md) §4.2/§5/§13):** Seit 2679 fiel jede Erinnerung mit einer Spezifität unter 0,15
  ganz durch; in einem Gedächtnis, das fast nur aus einem Projekt besteht, traf das auch passende Erinnerungen, und die
  Hooks bekamen nichts. Die Spezifität ist jetzt ein weicher Faktor: darunter sinkt der Score linear bis auf die Hälfte
  (`spec_abzug` 0,5, je Konto in `memory.weights`), solche Treffer kommen nachrangig – nur, wenn kein spezifischer
  Treffer da ist. Kalibrierung mit bge-m3 (Saga-lastiger Satz): Fragen mit Treffer 90 → 94 %, Platz 1 84 → 87 %,
  Fehltreffer fast gleich (0,25 → 0,26 je Frage), dafür mehr Allerweltsaufträge mit Treffer (1 → 5 von 17). Der
  Claude-Code-Hook entfernt vor dem Abruf Hüllen wie `<task-notification>`, Agenten-Berichte (`<agent-message>`),
  `<system-reminder>` und „[SYSTEM NOTIFICATION …]“ und fragt gar nicht, wenn keine echte Eingabe übrig bleibt; der
  Server bereinigt dieselben Hüllen auch für ältere Hook-Versionen (`hinweis: "systemtext"`, nichts gemerkt).
  `shadow_report` nimmt zusätzlich `stunden` (1–72) für ein kurzes Messfenster.
- **Melden: keine Doppelmeldung nach dem Zeitlimit (2341):** Gab der Melde-Dialog (Chat und KI-Antworten) nach 30 s auf,
  obwohl die Meldung auf dem Server doch ankam, legte ein erneutes „Melden“ eine zweite an. Jetzt fasst der Server
  dieselbe Meldung derselben Person (gleiches Ziel, gleicher Grund und Text) innerhalb von 2 Minuten zusammen und
  antwortet mit der ersten – ohne zweite Benachrichtigung der Admins und ohne die Ratenbegrenzung zu belasten. Gilt auch
  für die Apps (`POST /api/chat/report`, `/api/ai/report`). Dieselbe Nachricht doppelt in `msgs` ergab bisher einen
  Serverfehler (500) und zählt jetzt einfach einmal.
- **Chat-Kopf für Tastatur und Bildschirmleser, Anrufleisten genauer (2381):** Im Chat-Kopf war bisher der ganze Kopf ein
  Knopf, in dem weitere Knöpfe lagen (Status, „Seite öffnen“) – Bildschirmleser konnten den Status-Knopf übergehen. Jetzt ist
  der Chat-Name der Knopf „Infos zum Chat“, Status und Link sind eigene Bedienelemente; die Maus kann weiter den ganzen
  Kopf anklicken. Die stille Anrufleiste („stumm“) bietet „Annehmen“ nur noch an, wenn sicher kein eigenes Gespräch
  woanders läuft, und zeigt es nachträglich an, sobald das Gespräch im anderen Tab oder auf dem anderen Gerät endet. Kommt
  bei „Beenden und annehmen“ das Ende nicht beim Server an, klopft der Anruf weiter an (nur „Ablehnen“) und klingelt
  normal, sobald das alte Gespräch beendet ist.
- **Ausnahme-Suche: Kennung direkt eingegeben wie ein Treffer (2405):** Gibt man unter „Erreichbarkeit“ → „Ausnahmen“
  eine Kennung `~x@server` ein, steht der Server nicht mehr doppelt da („Person auf server (tag)“ und darunter die
  Kennung), sondern wie bei gefundenen Personen nur in der Unterzeile: „Unbekannte Person (tag)“ · `server`. Dasselbe
  für den Treffer, den ein verbundener Server zu dieser Kennung liefert („Name (server)“ bzw. Ersatzname). Lange Namen und Hosts
  (auch IPv6 wie `[2001:db8::1]`) brechen in der Trefferliste um statt abgeschnitten zu werden; Treffer und Einträge
  zeigen den vollen Text als Tooltip (Web).
- **Ablauf des eigenen Status kommt sofort an (2407):** Läuft „Nicht stören bis …“ (oder „Beschäftigt bis …“) ab, sehen
  Chat-Partner das jetzt innerhalb von etwa einer Sekunde, und die Sammelmeldung „Während „Nicht stören“: …“ kommt ebenso
  zeitnah – bisher bis zu 30 Sekunden später. Der Server wacht gezielt zum nächsten Ablaufzeitpunkt auf, statt nur im
  festen 30-Sekunden-Takt nachzusehen.
- **Anrufe: Annehmen auf einem zweiten Gerät während eines Gesprächs (2376):** Klopfte ein Anruf an, während das eigene
  Gespräch auf einem anderen Gerät oder in einem anderen Tab lief, hätte ein Annehmen dort ein zweites, paralleles
  Gespräch eröffnet. Der Server lehnt das Annehmen jetzt ab („Du telefonierst gerade schon – beende zuerst das laufende
  Gespräch …“), der Anruf klopft weiter an; „Beenden und annehmen“ im laufenden Gespräch geht wie bisher. Gilt auch für
  1:1-Anrufe über einen Knoten.
- **„Erste Schritte“-Frage drängt sich nicht mehr vor (2406):** Die Frage „Möchtest du eine kurze Einführung?“ erscheint
  nicht mehr über einem offenen Menü (etwa dem Benutzermenü) und nicht mehr gleich in dem Moment, in dem man einen Dialog
  schließt, sondern erst, wenn die Oberfläche kurz frei ist. Wegklicken oder Escape heißt jetzt „später“ für diesen Tab:
  Die Frage kommt dort nicht nach jedem Neuladen wieder, erst in einem neuen Tab oder Fenster, bis sie beantwortet ist.
- **MCP: Bilder lassen sich in Seiten einfügen (2569):** Neues Werkzeug `upload_image` (Bereich `write:files`) legt
  ein Bild (Base64; PNG, JPEG, WebP oder GIF, kein SVG) wie der Web-Upload ab – mit derselben Kontingent- und
  Rechteprüfung, der Inhalt muss zum angegebenen Typ passen, höchstens so groß wie im Web. `![Alt](/files/<id>)` wird in
  `create_page`, `append_to_page`, `replace_page_content` und `update_block` (und `/api/v1`) jetzt ein Bild-Block statt
  nur Alternativtext; damit überstehen Bilder auch Lesen mit `get_page` und Zurückschreiben, vorher wurden sie dabei zu
  Links. `data:image/…;base64`-Bilder im Markdown landen im Dateispeicher. Externe Bilder lädt Saga weiterhin nicht
  nach (bleiben Links); was nicht übernommen wird, nennt die Antwort jetzt als Hinweis statt es still zu verlieren.
- **Eingebettete Datenbank behält die Ansicht beim Sperren (2374):** Bei einer eingebetteten Datenbank ohne eigene
  Ansichten im Block (z. B. über MCP eingebettet) ging eine Änderung, die nur die Ansicht betraf (etwa Board → Tabelle
  im Reiter-Menü), bei live gebundenen Seiten nicht ins Dokument. Nach dem Sperren der Seite oder dem Neuladen stand
  wieder die erste Ansicht der Datenbank da. Jetzt bleibt die gewählte Ansicht erhalten und wird gespeichert.
- **KI: „diese Woche“ nach Richtung (2545):** Fragen nach Kommendem („Was steht diese Woche noch an?“, „what’s due
  this week“) und nach der nächsten Woche bekamen bisher nur die Seiten, die seit Montag bearbeitet wurden; Seiten
  vom Wochenende davor fehlten. Jetzt nimmt „Frag deine Seiten“ dafür die zuletzt bearbeiteten Seiten (7 Tage).
  Rückblicke („Was habe ich diese Woche gemacht?“) und „diese Woche“ ohne Richtung bleiben bei Montag bis jetzt,
  entsprechend „diesen Monat“. „Nächste Woche/nächsten Monat“ (auch „la semana que viene“) wird als solche erkannt,
  Zeitwörter auch auf Russisch und Thai.
- **Anmeldung: Ziel samt Query bleibt erhalten (2343):** Wer abgemeldet z. B. `/notes?settings=calendar` öffnet (so öffnen
  die Apps „Kalender verbinden“), landet nach der Anmeldung wieder genau dort und nicht nur auf „Seiten“. Das gilt jetzt
  auch, wenn die Richtlinie zuerst die Einrichtung eines zweiten Faktors verlangt: „Weiter“ auf „Anmeldung &
  Sicherheit“ führt zum ursprünglichen Ziel. Weiterhin nur eigene Pfade mit schlichter Query (kein offener Redirect).
- **Fehlermeldungen: keine rohen Python-Texte mehr in API-Antworten (2392):** Seit Russisch und Thai im Katalog sind,
  galt jede Meldung mit Leerzeichen als „eigene Meldung“ (die Thai-Aufzählung `{a} {b}` besteht nur aus Platzhaltern).
  So kam z. B. bei `PATCH /api/notes/<id>` mit `parent_id: "x"` wieder `invalid literal for int()` statt
  „ungültige Angabe“ zurück. Vorlagen ohne eigenen Text zählen jetzt nicht mehr als Meldung.
  Außerdem wählt die KI eigene Seiten mit gleicher Änderungszeit jetzt in fester Reihenfolge aus (zweite Sortierspalte
  `id`), sodass `tests/ki_golden.py` nicht mehr von der Reihenfolge in Postgres abhängt.
  Nachtrag (2708): Auch kurze Beschriftungen mit Platzhalter vorn und hinten (`{a} of {b}`, `{wert} by {x}`) zählen
  nicht mehr als Meldung. Sie ließen z. B. „division by zero“ oder „date value out of range“ roh durch.
- **Gedächtnis: recall verstummt nicht mehr bei allgemeinen Fragen (2701, [docs/MEMORY.md](docs/MEMORY.md) §4.2/§5):**
  Bestand eine Frage aus Wörtern, die im Gedächtnis fast überall vorkommen, scheiterten alle Kandidaten knapp an der
  Spezifität, und `recall` lieferte eine leere Liste ohne jeden Hinweis. Jetzt kommen in diesem Fall bis zu zwei
  Kandidaten über dem Mittel der Frage, markiert mit `"schwach": true` und `hinweis: "schwach"`. Die Schwellen bleiben,
  der `kontext` für Hooks bleibt leer.
- **Seitenbaum hängt nicht mehr stündlich (2636):** `GET /api/notes?delta=1`/`since=…` räumte in einer Anfrage alte
  Papierkorb-Seiten weg und danach – auf einer zweiten Verbindung – alte Grabsteine des Abgleichs, darunter genau die
  gerade gesperrten dieser Seiten: die Anfrage wartete auf sich selbst („idle in transaction“, stündlich ein neues Paar,
  bis keine Datenbank-Verbindung mehr frei war). Das Aufräumen überspringt jetzt gesperrte Grabsteine und wartet
  höchstens 2 s auf andere Sperren. Dazu bleibt die Papierkorb-Frist aus dem Seitenbaum gespeichert (wurde bisher am
  Ende der Anfrage zurückgerollt und deshalb jede Stunde wiederholt) – je Lauf höchstens 500 Seiten in fester
  Reihenfolge (großer Rückstand nach dem Update: der Rest folgt stündlich bzw. über den Papierkorb). Test: `tests/baum_sperre.py`.
- **Zweite Verbindung wartet nie ewig (2638, Absicherung nach 2636):** Die Markierung „Endpunkt jetzt im Internet“ (KI,
  Gedächtnis-Embeddings, Diktat; geschrieben beim Verbindungsaufbau) und der stabile Föderations-Handle (beim ersten
  Aufruf einer anderen Instanz angelegt) schreiben auf einer eigenen Verbindung. Hält eine andere Transaktion die Zeile,
  warten sie jetzt höchstens 2 s und geben dann auf (Verbindung bleibt verweigert bzw. Anfrage ohne Handle, beides
  holt der nächste Aufruf nach). Ein Aufrufweg, auf dem die Anfrage sich selbst sperrt, besteht derzeit nicht.
  Test: `tests/nebenverbindung_sperre.py`.
- **Ort „Saga“ auf breiten Fenstern (2541):** Gespräch und Aufträge stehen mittig im Platz neben der Seitenleiste statt
  als schmale Spalte am linken Rand – mit und ohne Seitenleiste, beim Ein-/Ausklappen gleitend; Leiste oben und
  Eingabezeile bleiben so breit wie der Verlauf. Die Spaltenbreite bleibt (gut lesbare Zeilen), schmal unverändert.
- **Quellen unter Saga-Antworten (2542):** Unter einer Antwort stehen nur noch die Seiten, die sie mit [n] belegt –
  „nichts gefunden“ kommt ganz ohne Quellenzeile (vorher alle gelesenen Seiten, z. B. 12 bei „What's coming up this
  week?“). „aus:“ zeigt höchstens drei, der Rest steht hinter „{n} weitere“ (aufklappbar, auch per Tastatur und mit
  Bildschirmleser). Apps: zweites Ereignis `sources` vor `done` (docs/APP-API-KI.md 11.3).
- **Kollegin: lange Titel ohne Leerzeichen** (Thai, Chinesisch, Japanisch) erschienen in Rückmeldungen nur als „…“ –
  jetzt an Zeichen-Grenzen gekürzt (nie mitten in einem Schriftzeichen). (2543)
- **Kollegin: Titel behalten ihre Zeichen** – die Bausteine strichen #, _, *, Backtick, [ ] und < > aus Titeln und Namen
  („C lernen“ statt „C# lernen“, „PlanB“ statt „Plan_B“). In Textkanälen (Karte, Tageszeile, Mitteilungen; die Clients
  setzen Text, kein HTML) bleiben sie jetzt stehen, für einen Markdown-Kanal maskiert `ai_say.markdown()` sie mit `\`
  statt sie zu streichen (2547).
- **Russisch: „Auftrag“ heißt überall „Поручение“** – zwei Sätze der Kollegin sagten noch „Задание“ (Sitzung
  abgelaufen, fehlende Rechte); jetzt wie in den Systemtexten und APP-API-KI §11.7 (2544).
- **„Heute“ auf breiten Fenstern mittig** (2546): Die Spalte (höchstens 1080 px) steht jetzt mittig im Platz zwischen
  Seitenleiste und Aufgabenleiste statt links zu kleben – mit und ohne Seitenleiste, beim Ein-/Ausklappen gleitet sie mit
  (wie der Ort „Saga“, 2541). Handy unverändert.
- **Kollegin (W2-Reste, web-saga):** Die Rückmeldung nennt das Ergebnis nur noch einmal (neben „Rückgängig“ steht nur
  der Gegenstand); ✓ in der Auftragsliste nur bei „Erledigt“ (Abgebrochen –, Zurückgenommen ↶); per Knopf eingetragene
  Aufträge heißen nach der ersten Zeile statt „Auftrag“; im Protokoll steht „Freigegeben“ vor „Läuft“; ein schon
  gelöschter Termin gilt beim Rückgängigmachen als „Schon erledigt“ statt 409; der Export „Meine Daten“ enthält, worauf
  ein Auftrag wartet (`waits`). „Frag deine Seiten“ hat eigene ⓘ-Details (frühere Fragen gehen nicht mit) statt der Sätze
  des Gesprächs (2505). Nach der Einwilligung im Ort „Saga“ steht der Fokus im Eingabefeld; Zweitknöpfe auf der
  KI-Fläche haben im Hellen eine sichtbare Kante (2503). Bausteine: `say("cant", {"alt": "add_task"})` bietet die
  Aufgabe auch ohne Titel an (2497); `where.*`/`ident.who_reads` nennen den Host wie Karte und Leiste – mit Anbieter,
  Land bzw. „im Internet“ (2495). Einstellungen ohne KI: kein versteckter 0-px-Eintrag „Saga“ mehr in der Navigation
  (2502).

- **Eigener Sprechring überall gleich** (Bugs-DB 2472, Entscheidung 26.11., Web inkl. Mac-Hülle/Linux): Spricht man selbst,
  bekommt jetzt auch im direkten Gruppenanruf (Mesh) die eigene Kachel den grünen Ring – bisher nur über den Knoten
  (2458). Gleiche Regel auf allen Plattformen und Wegen (`SagaMeeting.SelfRing`, neue gemeinsame Testvektoren `selfRing`
  in `tests/meeting_vectors.json`, dieselben Fälle prüfen iOS und Android): eigener Pegel über 0,03, 600 ms Nachlauf für
  Sprechpausen, stumm sofort aus. Sichtbar ist der Ring wie bei allen Kacheln nur ab drei Personen (2125, im 1:1 nie).
  Gemessen wird der eigene Pegel (`getStats` am Ton-Sender) nur, solange das eigene Bild eine Kachel ist (nicht schwebend),
  im Takt der Pegel-Schleife (330 ms); die eigene Stimme bewegt die Bühne weiterhin nie. `HKCalls.room().meshSelf` und
  `horn().selfN` zeigen Messungen für Tests. Neue Fälle in `tests/browser_horn_pegel.js`: eigener Ring im Mesh zu dritt,
  zu zweit kein eigener Ring, Messtakt (Mesh und Knoten mindestens 4 Messungen in 2 s), stumm sofort aus, zu zweit über
  den Knoten ohne eigene Kachel keine Messung.
- **Sprechring: stumm heißt sofort aus** (Bugs-DB 2459, Nacharbeit zu 2125/2458, Web inkl. Mac-Hülle/Linux): Schaltete
  jemand über den Knoten stumm, blieb der Ring an seiner Kachel bei den anderen noch bis zu 600 ms (Nachlauf für
  Sprechpausen); die eigene Kachel ging erst im nächsten Takt aus. Jetzt ist der Ring mit dem Stummschalten weg – wie im
  Mesh und in den Apps; der Nachlauf gilt nur noch für Sprechpausen. Nebenbei misst der Browser den eigenen Pegel
  (`getStats` am Ton-Sender) nur noch, wenn es eine eigene Kachel gibt (ab drei Personen) oder ein Knotenwechsel läuft
  – im 1:1 über den Knoten nicht mehr dreimal je Sekunde. Neuer Browserfall in `tests/browser_horn_pegel.js`
  (`PEGEL_MESH=1`, aus `tests/anrufe_horn_knoten.py`): Mesh zu zweit ohne Ring, die dritte Person kommt – Ring erscheint;
  Stummschalten über den Knoten und im Mesh.
- **Wiederherstellen aus dem externen Backup lässt keinen Klartext mehr liegen** (Bugs-DB 2464): `run.py restore
  --schluessel` entschlüsselte die Datenbank nach `/data/backups/<lauf>-extern.dump` und ließ die Datei danach liegen –
  auch wenn das Einspielen abbrach. Jetzt liegt der Klartext nur während des Einspielens in einem eigenen Arbeitsordner
  (`extern-tmp/wiederherstellung-…`, nur für Saga lesbar) und wird danach gelöscht – auch bei Fehlern, Strg+C und
  `docker stop` (SIGTERM/SIGHUP, ebenso bei `backup-pruefen`). Bleibt nach einem harten Abbruch (`kill -9`, Stromausfall)
  doch ein Rest, löscht Saga ihn beim Start oder bei der täglichen Runde, sobald er älter als 12 Stunden ist; alte
  `<lauf>-extern.dump` aus 2.5 löscht Saga beim nächsten Start. `extern-tmp` selbst ist jetzt immer 0700.
- **Rückweg 2.6 → 2.5: Backup zurückspielen entfernt auch die neuen 2.6-Tabellen** (Bugs-DB 2454): `run.py restore`
  entfernt vor dem Einspielen jetzt alle Tabellen, die die laufende Version kennt (bisher eine von Hand gepflegte
  Liste, für 2.6 nicht nachgezogen). Adressbuch, eigener Status, Aufträge und KI-Verbrauch blieben sonst nach dem
  Zurückspielen eines 2.5-Backups mit ihren 2.6-Daten stehen und galten beim nächsten Update wieder. Rückweg in
  [docs/UPGRADE-2.6.md](docs/UPGRADE-2.6.md) Abschnitt 7 (mit 2.6 zurückspielen, dann 2.5 starten); getestet mit der
  `db.py` von v2.5.0.
- **Zurückspielen lehnt fremde Archive ab** (Bugs-DB 2461): `run.py restore` (auch `restore --schluessel` und
  `backup-pruefen`) prüft vor dem Einspielen per `pg_restore --list`, dass das Archiv ein Saga-Backup ist (Tabellen
  `schema_version`, `users`, `setting`, `note`). Das gültige Backup einer anderen Datenbank leerte sonst seit 2454 alle
  Saga-Tabellen – der nächste Start fand eine leere Instanz. Jetzt Abbruch mit Meldung (ohne Traceback), nichts
  geändert. Erkennung der Saga-Tabellen auch bei klein geschriebenem `create table`. Doku (Abschnitt 11): nach dem
  Zurückspielen eines älteren Backups die Gjallarhorn-Knoten prüfen – nach dem Backup entfernte Knoten sind wieder
  eingetragen und ungesperrt, bei einem Backup von vor 2.5 ist die Sperrliste leer.
- **Gjallarhorn: eigene Kachel zeigt „spricht“ wieder richtig** (Bugs-DB 2458, Web inkl. Mac-Hülle/Linux, Gruppen ab drei
  Personen über den Knoten): Der eigene Pegel wurde nur während eines Knotenwechsels gemessen – ohne Wechsel zeigte die
  eigene Kachel nie „spricht“, nach einem Wechsel, bei dem man sprach, dauerhaft. Jetzt jeden Takt gemessen (älter als
  1,5 s zählt nicht), mit 600 ms Nachlauf wie bei den anderen Kacheln.
- **Gjallarhorn: Grenze eines Knoten-Anrufs steht ab dem Start fest** (Bugs-DB 2416, Server-Teil, 2263-4): **Migration 40**
  (`chat_call.lim`, idempotent). Die Grenze („n/12“) richtet sich nach dem Knoten, auf dem der Anruf beginnt; Umzug und
  Kaskade lassen sie nicht mehr zwischen 12 und 25 springen. Der Admin kann sie weiter nur senken. Anrufe von vor
  Migration 40 verhalten sich wie bisher.
- **Gjallarhorn: Grenzen nach der Messreihe** (2263-9, `tools/perf/horn-2263.json`): Über den eingebauten Knoten
  (Tunnel/TCP) jetzt **16 mit Video** (vorher 12) und 50 nur Ton; über UDP 25 mit Video und **50 nur Ton** (vorher 100 –
  in der Messung rot, Bugs-DB 2449/2451). Der Admin kann weiter nur senken. `GET /api/calls/config` → `limits.horn`
  meldet 16/50/25/50. Admin › Anrufe zeigt je Knoten **„Geschätzte Kapazität: etwa N mit Video / M nur Ton
  gleichzeitig“** aus den gemessenen Kosten je Gerät (eigene Werte für den Tunnel-Betrieb mit saga-media), den
  gemeldeten Kernen, `HORN_MAX_LEGS` und – nur wenn angegeben – dem Upload des Knotens.
- **Gjallarhorn: Auslastung beachtet die CPU-Quote** (Bugs-DB 2450): Der Knoten rechnet CPU-Last und gemeldete Kerne
  jetzt mit der CPU-Quote seiner cgroup (Docker `--cpus`, systemd `CPUQuota=`, cgroup v1 und v2) statt mit allen Kernen
  des Rechners. Vorher meldete ein Knoten mit 0,1 Kern „ok“, während Bild und Ton einfroren, und Saga wich nie auf einen
  anderen Knoten aus. Gekoppelte Knoten melden das erst nach ihrem Update auf 2.6.
- **Gjallarhorn: Anrufe starten auf einem Knoten mit UDP, die UDP-Grenze greift** (Bugs-DB 2447): Bei gleicher Last
  gewann bisher immer der eingebaute Knoten (Tunnel); der Anruf hielt dann die TCP-Grenze fest, auch wenn alle Geräte
  über UDP auf einem gekoppelten Knoten liefen. Jetzt kommen bereite Knoten mit UDP unter 70 % Auslastung zuerst –
  die Grenze richtet sich nach dem Weg dieses Startknotens. Saga öffnet den Raum außerdem auf jedem eigenen Knoten des
  Anrufs mit der Anrufgrenze (`open` mit `max_peers`, vorher nur am Startknoten; Kopien föderierter Anrufe auf dem
  anderen Server weiter mit dem Standard 50); Knoten ab 2.6 übernehmen sie auch für einen schon offenen Raum und zählen
  dabei nur Geräte am eigenen Knoten, nicht Teilnehmende über eine Brücke (sonst hing ein umziehendes Gerät bei vollem
  Anruf am Zielknoten fest).
- **Gjallarhorn: „Hierher übernehmen“ klappt auch bei vollem Anruf über einen Knoten** (Bugs-DB 2455): Saga lässt die
  Übernahme zu (das ersetzte Gerät zählt nicht mit), das alte Gerät bleibt aber am Knoten verbunden, bis das neue
  steht – mit `max_peers` = Anrufgrenze bekam das neue Gerät dort „knoten oder raum voll“. Jetzt hält Saga während
  einer laufenden Übernahme an jedem eigenen Knoten des Anrufs genau einen Platz mehr frei und setzt die Grenze danach
  wieder zurück (`open` mit `max_peers` bei jeder Änderung der Teilnehmerliste, auch nach dem Neuverbinden eines
  Knotens). Die sichtbare Grenze bleibt gleich: Weitere Personen oder Geräte werden bei vollem Anruf weiter abgelehnt –
  von Saga und am Knoten.
- **Gjallarhorn: „ausgelastet“ statt „kein Anruf-Knoten erreichbar“** (2263-4): Ist ein erreichbarer Knoten nur ausgelastet,
  antwortet der Beitritt weiter mit 409 `join_block:"node"`, zusätzlich mit `busy: true` und dem Text „Die Anruf-Knoten
  sind gerade ausgelastet – bitte gleich noch einmal.“
- **Admin › Anrufe ohne „experimentell“** (2263-4): Marke und Kasten „getestet mit bis zu 4 …“ sind weg (Anrufe,
  Einstellungen, Netz, Föderation). Neu: Zeile „Grenzen je Anruf über Knoten“ mit den wirksamen Werten, Warnung je Knoten,
  wenn `HORN_MAX_LEGS` zu klein für diese Grenzen ist (z. B. alter Standard 48), und Hinweis zu `HORN_MAX_PER_IP`/
  `TRUSTED_PROXIES` bei Tunnel-Knoten. Der Schalter läuft jetzt zentral über einen Merker (`horn_on_y`) – und ist
  ab Werk an (siehe „Gjallarhorn ab Werk an“ unter Neu). Neu: Sind Anrufe ganz abgeschaltet (`calls.enabled` aus), meldet der Server auch an
  verbundene Server kein Gjallarhorn mehr (kein `horn`/`horn_dm`/`horn_req`) und teilt keine eigenen Knoten.
- **Web: Anruf über den Knoten ohne „experimentell“** (2263-5): Chip im Anrufkopf und Satz in der Teilnehmerliste sind
  weg. Die reservierten Signale `dtmf`/`svc-join` (kommen mit 3.0) werden still ignoriert – kein Zustand, kein Schlüssel,
  keine Übernahme. In der Galerie mit vielen Kacheln (z. B. 16 am Handy) kürzt sich zuerst der Gerätename, der Name
  bleibt lesbar.
- **Gjallarhorn: Anrufe mit mehr als 10 anderen Geräten bekamen keinen Schlüssel** (Bugs-DB 2434, 2263-4b): Eine
  Signal-Anfrage im Anruf-Raum durfte höchstens 10 Ziele haben (die Gerätegrenze je Konto). Jedes Gerät schickt den
  Frame-Schlüssel aber in einer Anfrage an alle – ab etwa 12 Geräten im Knoten-Anruf lehnte der Server ab, und niemand
  bekam Bild oder Ton. Jetzt sind im Raum so viele Ziele erlaubt wie die größte Anruf-Obergrenze (derzeit 100); 1:1 ohne
  Raum und ein klingelnder 1:1-Anruf bleiben bei 10. Der Schutz vor zu vielen Signalen (Budget, Rate) bleibt. In
  föderierten Anrufen müssen dafür alle beteiligten Server 2.6 haben (Bugs-DB 2439).
- **Gjallarhorn: neuer Sprecher schneller hörbar** (Bugs-DB 2432, Entscheidung 26.11., Weg A): Wer seit 0,6 s kein Sprachpaket
  mehr geschickt hat, gibt seinen Ton-Platz frei, sobald jemand danach zu reden beginnt (und 0,4 s dabei bleibt) – auch
  an der Bifröst-Brücke. Haben alle drei Inhaber eben gesprochen, ist ein Neuer damit nach etwa 0,6–1 s zu hören statt
  nach 3,3–3,7 s (Messreihe 2263-9; über eine Brücke addieren sich beide Seiten, geschätzt 1–1,5 s, noch nicht gemessen). Kürzere Atempausen halten den Platz; reden vier durcheinander, bleibt es bei der
  Hysterese (1,4×, 1,5 s).
- **Gjallarhorn: Top-3-Ton flattert nicht mehr** (Bugs-DB 2417, 2263-3): Wer gerade spricht, behält seinen Ton-Platz;
  ein Neuer bekommt einen freien oder stillen Platz sofort, verdrängt einen Sprechenden aber erst mit mindestens 1,4-facher
  Aktivität über 1,5 s – wie beim Hauptsprecher, auf dem Knoten und auf der Bifröst-Brücke. Bei vier gleichzeitig
  Sprechenden 0–3 statt über 100 Platzwechsel je Minute. Neuer Zähler `aswitch` je Ton-Bein in
  `GET /api/sfu/leg/{id}`; höchstens 3 Ton-Plätze je Empfänger fest. Die zunächst längere Wechselzeit, wenn alle drei
  Inhaber eben gesprochen hatten, behebt 2432 (oben).
- **Gjallarhorn: Knoten-Grenzen passend zu 10+ Teilnehmern** (Bugs-DB 2416, Knoten-Teil): Standard `HORN_MAX_LEGS` 200
  (bisher 48) und `HORN_MAX_PER_IP` 40 (bisher 12) – über den Tunnel braucht jedes Gerät zwei Beine. Ein ungültiger
  Wert für `HORN_MAX_LEGS` fällt auf den Standard zurück (bisher nahm der Knoten dann gar kein Bein an). Endgültige Werte
  nach der Speicher-Messung in 2263-9.
- **Web: stille Leiste und Ausnahme-Suche** (Bugs-DB 2393): Nach dem Auflegen zählt das gerade beendete Gespräch nur
  noch, solange ein anderes eigenes Gerät darin ist (Gruppenanruf, 1:1 mit Begleitgerät bzw. nach der Übergabe) – meldet
  der Server es kurz noch mit diesem Gerät, bietet die stille Leiste wieder „Annehmen“ an; gleiche Entscheidung wie in der
  Android-App. In der Ausnahme-Suche steht der Server einer föderierten Person nur in der Unterzeile, Kennungen mit
  IPv6-Host in eckigen Klammern (`~x@[2001:db8::1]`) sind wie am Server gültig.
- **KI-Fragen bei sehr vielen sichtbaren Seiten wieder schnell** (Bugs-DB 2349): Der Suchspeicher für zerlegte Seiten
  verdrängt jetzt einzeln die am längsten ungenutzten Seiten, wächst bis zum Bedarf der gerade aktiven Personen (mindestens
  `AI_CACHE_DOCS`) und ist durch `AI_CACHE_MB` (Standard 256) gedeckelt. Für dich freigegebene Seiten werden höchstens
  bis `SCAN_MAX_SHARED` (Standard 3000, die zuletzt geänderten zuerst) durchsucht; der Admin-Bereich › KI zeigt das nur
  als Zahl. Mit 3.000 eigenen und 5.000 geteilten Seiten sinkt die Antwortzeit (p95) von etwa 1.000 ms auf etwa 170 ms.
- **Personen anderer Server als Status-Ausnahme** (Bugs-DB 2390, 2391): Die Ausnahme-Suche unter „Erreichbarkeit“ im
  Web bietet Treffer aus den Adressbüchern verbundener Server jetzt an (Kennung `~x@host`; vorher prüfte sie `@…@host`
  und nur die Art `user`, also nie ein Treffer). `GET /api/account/status` liefert für solche Ausnahmen den Namen aus dem
  Adressbuch der verbundenen Instanz, sonst aus dem eigenen Chat-Kontakt bzw. dem zwischengespeicherten Anzeigenamen,
  immer mit Herkunft („Bert Gast (b.example)“) und nie den Anmeldenamen; ohne bekannten Namen bleibt wie bisher der
  Ersatz „Person auf b.example (tag)“. Ein Name nur aus Steuerzeichen zählt nicht.
- **Verpasster Anruf zeigt den Grund** (Bugs-DB 2375): Der Chat-Eintrag eines 1:1-Anrufs und die Glocke „Verpasster
  Anruf“ tragen `hold` (`dnd`, `knock`, `again`), wenn die Anruf-Weiche eingegriffen hat – nur für die angerufene Person
  (für die anrufende Person entfernt der Server das Feld, Ruhezeiten sieht niemand sonst). Das Web zeigt „Verpasster
  Anruf (Nicht stören)“ bzw. „(du hast telefoniert)“. Keine Migration. Tests: `tests/anrufe_status.py`,
  `tests/browser_anklopfen.js`.
- **„/“ → „Widget: Diagramm“ legt bei „gleichzeitig bearbeiten“ wieder ein Widget an** (Bugs-DB 2361, Web): Die Vorgaben
  des Diagramm-Widgets (und jede Änderung im Panel) wichen von der Bereinigung des Servers ab, der Server lehnte live
  mit `sanitize` ab und die Seite sprang zurück; das Panel ging dann am ersten vorhandenen Widget auf, weil der Merker
  „eben eingefügt“ seitenweit galt. Jetzt hat das Web dieselbe Diagramm-Form wie der Server, und das Panel öffnet nur
  der neu eingefügte Block. Test `tests/browser_widget_slash_neu.js`.
- **„Zu viele Anrufe in kurzer Zeit“ schon beim zweiten Anruf** (Bugs-DB 2356, Server): Im föderierten Direkt-Chat mit
  einem Server, der auf Knoten besteht, zählte ein Anruf bis zu dreimal gegen die Grenzen (3 je Minute an dieselbe
  Person, 6 je Minute, 40 je Stunde) – Versuch über die Knoten dort, Rückfall über die eigenen Knoten, dann direkter
  Anruf nach `409 fallback`. Jetzt zählt jeder Anrufversuch genau einmal (`calls.rate_call`): der zweite Weg im selben
  Versuch zieht nicht erneut ab, der direkte Anruf nach dem Rückfall (Web mit neuer, Apps mit derselben id) auch nicht;
  abgelehnte Versuche zählen in keinem Topf. Außerdem melden 1:1-Anrufe über Knoten mit anderen Servern wie lokal
  „{Name} ruft dich gerade an“, wenn der Anruf des Gegenübers noch klingelt. Test `tests/anrufe_rate.py`.
- **Föderiertes 1:1 über Knoten landet nicht mehr auf dem eingebauten Knoten im Tunnel-Betrieb** (Bugs-DB 2357,
  Server): Führte dieser Server den Anruf und rief ein Gerät mit `ws` an (Apps, Mac-Hülle), lag der Anruf bei gleicher
  Last auf dem eingebauten Knoten im Tunnel-Betrieb – den erreichen die Geräte des anderen Servers nie, sie kamen auf den
  geteilten Knoten (z. B. horn-1), dazwischen lief eine Kaskade. Jetzt nur Knoten ohne Tunnel-Betrieb, geteilte zuerst
  (`saga/fed_calls.py` `dm_fed_node`); auch die Kandidaten der eigenen Geräte enthalten in diesem Fall keinen
  Tunnel-Knoten mehr, solange ein anderer bereit ist (die Messung im Gerät sah nur die kurze LAN-Strecke zum eingebauten
  Knoten und wählte ihn trotz Bonus „hier“). Im Feld fehlte dabei der Ton des Gegenübers.
- **Anruf-Diagnose des Webs mit Ton** (Bugs-DB 2357): Proben `kind: "a"` je Ton-Spur (Pakete, Pegel, Energie, abgespielte
  und verdeckte Samples), Ereignis `play` (Wiedergabe eines Tonplatzes abgewiesen), Ereignis `switch` „wahl …“ mit den
  Punkten der Knotenwahl. Vorher zeigte die Diagnose nur Bild – „kein Ton“ ließ sich nicht nachvollziehen.
- **Aufgabe im Widget/in der App abgehakt** (`POST /api/app/tasks/{id}/done`): löst jetzt wie im Web das Ereignis
  `task.completed` aus – Webhooks „task.completed“ kamen auf diesem Weg bisher nicht an (gefunden bei K-A2, Bugs-DB 2266).
- **Release-Push zeigt nicht mehr „rc“** (Bugs-DB 2335): Beim Release-Commit schiebt nur noch `release.yml` die Images
  `:latest`, `:2`, `:testing` und `:rc` (alle mit der Release-Version); `testing.yml` erkennt den Release-Commit an
  derselben Regel und baut dann nur `:testing-<commit>`. Vorher gewann je nach Laufzeit das rc-Label.
- **Meldung „Schema zu neu“** verweist auf den richtigen Abschnitt der Anleitung (11 „Sicherung, Wiederherstellung,
  Updates“) (Bugs-DB 2337).
- `tools/saga-testing-einrichten.sh`: Standard-Kanal ist jetzt `2` (statt `testing`), `testing-<commit>` wird angenommen
  (Bugs-DB 2336).
- **Wiederholte Datenmarker in KI-Antworten** (gefunden mit fake-evil, K-T 2265): Gibt das Modell die Marker des
  Datenrahmens oder die Kennung wieder, fallen sie jetzt auch in KI-Antworten im Chat und im gespeicherten Verlauf weg
  (bisher nur bei den Seiten-Hilfen) – `ai.strip_markers`.
- **„Chats“ zeigt eine Übersicht statt einer leeren Seite mit Schloss** (Bugs-DB 2030): Ohne geöffnete Unterhaltung
  stehen dort die letzten Chats (auch bei eingeklappter Seitenleiste) und „Neue Unterhaltung“; ist dieses Gerät noch
  nicht eingerichtet, sagt die Übersicht das und führt zur Einrichtung. Neue Browser-Reihe `tests/browser_chat_uebersicht.js`.
- **Anrufe über Knoten flattern unter CPU-Last nicht mehr zwischen zwei Knoten** (Bugs-DB 2202, Start): Der Browser
  misst den aktuellen Knoten mit derselben frischen Probe wie die anderen (vorher eigene, unter Last aufgeblähte Pings)
  und wechselt nicht wegen „besser“, solange der Kodierer eine CPU-Grenze meldet (und 30 s danach). Abbruch und Leeren
  wechseln weiter sofort. Die Zwei-Knoten-Messreihe mit CPU-Drossel folgt.
- **Knoten erst nach der Anmeldung bereit** (Bugs-DB 2254): Ein Knoten nimmt neue Anrufe erst an, wenn Saga seine Wege
  (Tunnel, WebSocket, ICE-TCP) aus der Anmeldung kennt – vorher konnte ein Anruf in den ersten Millisekunden nach dem
  Verbinden falsche Kandidaten bekommen. Laufende Anrufe sind davon nicht betroffen. Test `tests/horn_bereit.py`.
- **Menüs bleiben offen, wenn nebenan etwas scrollt** (Bugs-DB 2255): Ein offenes Menü schließt beim Scrollen nur
  noch, wenn sein Auslöser dabei wandert – nicht mehr, wenn ein fremder Bereich scrollt oder ein Dialog seinen
  Scrollstand verspätet zurücksetzt. Neue Browser-Reihe `tests/browser_menue_scrollen.js`.
- **KI-Antworten im Chat zeigen kein rohes Markdown mehr** (Bugs-DB 2248): Saga schreibt die Antwort vor dem Beleg in
  die Chat-Formatierung um (`**fett**` → *fett*, Überschriften, Sternlisten, `~~durch~~`), damit sie in allen Clients
  richtig erscheint. Dafür gibt es eine **gemeinsame KI-Darstellung** – eine feste Markdown-Teilmenge für den
  Assistenten mit Testvektoren für die Apps (`saga/ai_md.py`, `docs/ki-markdown-vektoren.json`,
  `docs/APP-API-KI.md` Abschnitt 4).
- **Adressbuch: nationale Nummern je nach Land richtig** (Bugs-DB 2400): Eine mit `0` beginnende Nummer wird jetzt nach
  dem nationalen Präfix der Landesvorwahl umgesetzt. In Italien (auch für Vatikan-Nummern), San Marino, der Elfenbeinküste und
  Benin gehört die `0` zur Nummer und bleibt (`06 1234 5678` → `+39 06 1234 5678`, auch bei `+39 (0)6 …`); in Ungarn fällt `06` weg
  (`06 30 123 4567` → `+36 30 123 4567`, eine einzelne `0` vorn → Hinweis). Wo eine führende `0` kein Präfix ist
  (z. B. Nordamerika, Russland/Kasachstan, Mexiko, Spanien, Portugal, Griechenland, Polen, Tschechien, Dänemark,
  Norwegen) oder die Umsetzung mehr verlangt als das Streichen der `0` (vorerst Argentinien und Brasilien), lehnt Saga sie mit dem Hinweis ab, die Nummer mit `+` einzugeben, statt sie falsch zu speichern. Sonst gilt wie bisher:
  die `0` fällt weg. Vorher gespeicherte italienische, san-marinesische, ivorische, beninische und ungarische Nummern, die national
  (mit `0` bzw. `06`) eingegeben wurden, bitte von Hand prüfen – Saga ändert gespeicherte Nummern nicht.
- **Adressbuch: eine E-Mail-Adresse ist genau ein Empfänger** (Bugs-DB 2399): Werte mit `,`, `;`, `?`, `&`, `#`, `<`,
  `>`, `"` oder Leer-, Steuer- und unsichtbaren Formatzeichen werden mit „Ungültige E-Mail-Adresse.“ abgelehnt (der Wert
  steht nie in der Meldung); beim Einspielen eines persönlichen Backups werden solche Werte übergangen. Das Web kodiert
  `mailto:`-Links jetzt je Teil wie die Apps. Eine schon gespeicherte Adresse dieser Art zeigt das Web als Text ohne
  Link; der Kontakt lässt sich erst wieder speichern, wenn sie entfernt oder korrigiert ist.
- **Hinweis „Proxy reicht WebSocket nicht durch“ gilt für jeden Reverse Proxy** (Bugs-DB 2462, ohne Migration): Die
  Antwort `426` des Knotens (`text`), Admin › Anrufe (Prüfung, Warnung, Tunnel-Hinweise) und das Handbuch (A05, A06)
  nannten nur den Schalter von Nginx Proxy Manager. Jetzt heißt es allgemein „WebSocket-Unterstützung am Proxy-Host
  einschalten“, mit den Schaltern als Beispiel (Nginx Proxy Manager: „Websockets Support“, Node64: „WebSockets“; im
  Knoten-Text auch nginx: `proxy_http_version 1.1`, `Upgrade`/`Connection`), in allen fünf Sprachen. Das Handbuch
  verweist für Caddy, Traefik und nginx auf Abschnitt 3 der Anleitung. Die Warnung „Wohl nicht …“ zeigt den Zeitpunkt
  wieder als Datum (vorher stand dort das HTML-Markup `<time …>` als Text).
- **Stille Pushes verdrängen keine Mitteilung mehr** (Bugs-DB 2511): Der stille Hintergrund-Push, mit dem Saga eine schon
  gezeigte Chat-Mitteilung anpasst oder entfernt (zum Beispiel nach dem Löschen einer Nachricht), ging mit 4 Stunden
  Lebensdauer an Apple. Apple hält für ein iPhone oder iPad ohne Netz nur eine Mitteilung je App vor – der stille Push
  konnte so eine wartende echte Mitteilung verdrängen. Jetzt gehen alle stillen Hintergrund-Pushes nur sofort
  (`apns-expiration: 0`, eigener Weg und Push-Relais, wie schon der Widget-Push); sichtbare Mitteilungen und Anrufe
  bleiben unverändert. Folge: War das Gerät offline, als eine Nachricht gelöscht wurde, kann die alte Mitteilung dazu
  später noch erscheinen (ohne Nachrichtentext).
- **Kollegin (Reste vor W3):** „geändert – bitte neu freigeben“ steht auch nach dem Neuladen und auf anderen Geräten
  (`edited` in Plan und Detail, Bugs-DB 2515); nach einem Konflikt beim Freigeben wechselt die Plan-Karte nicht mehr
  still zum neuen Plan, und ist der Auftrag anderswo schon freigegeben, steht statt „Passt, los“ der jetzige Stand; die
  Rückmeldung kommt auch nach einer unterbrochenen Live-Verbindung. „Alte Fassung ansehen“ erscheint nur noch, wo es
  eine gibt (nicht bei Aufgaben/Terminen), und jede nicht zurücknehmbare Änderung sagt warum (`why_text`). Bei Anrede
  „Sie“ sind auch Leiste, Ideen-Frage und ⓘ-Details der Kennenlernen-Karte gesiezt (de/es/ru). „Verlauf an/aus“ im
  Gespräch folgt sofort der Einstellung. Stille Knöpfe auf der KI-Karte haben eine sichtbare Kante (≥ 3:1, vorher 1,2:1
  im Dunkeln). „Als Aufgabe anlegen“ aus einer Absage nimmt einen kurzen Titel statt der ganzen Bitte; die Bitte steht
  im Detail unter „Deine Bitte“ (2509).
- **Gespräch im Ort „Saga“: ein „Hi“ bekommt eine Antwort** (Bugs-DB 2538): Die erste Nachricht ohne passende Seite
  ging bisher nicht an das Modell, und es kam „Dazu habe ich in deinen Seiten nichts gefunden“. Jetzt geht im Gespräch
  jede Nachricht an die Kollegin: Auf Gruß oder Dank antwortet sie kurz (mit Name, Form und Anrede der Persona) und sagt,
  wobei sie helfen kann; Faktenfragen ohne passende Seite beantwortet sie mit „dazu finde ich nichts“, ohne etwas zu
  erfinden. Jede Nachricht zählt dabei aufs Tageskontingent. „Frag deine Seiten“ bleibt wie bisher (ohne Treffer kein
  Modellaufruf).
- **Teilen: Zugangsdaten in Adressen werden entfernt (4237).** `name:passwort@` in der geteilten Adresse, im Text und im
  Titel fällt beim Annehmen weg – vor dem Speichern und vor dem Modell. Parameter in der Adresse und Namen ohne Passwort außerhalb von Web-Adressen
  (`ssh://git@host`) bleiben.
- **Token in Adressen gehen nicht an das KI-Modell (4237).** Geheime Werte hinter `?` oder `#` (etwa `token`, `key`,
  `sig`, `code`, `password`, vorsignierte Adressen, lange Zufallswerte) ersetzt Saga vor jeder Anfrage an das Modell
  durch einen Platzhalter; der Rest der Adresse bleibt lesbar. Gespeichertes ändert sich nicht, und in der Antwort steht
  wieder die echte Adresse – nur dort, wo dieselbe Adresse beginnt. Baut das Modell sie um, wird die Antwort verworfen.
  „Verbessern“ und „Übersetzen“ bieten „Ersetzen“ für einen Block mit solchen Werten nur an, wenn der Vorschlag genau
  dieselben Adressen enthält; bei gekappten Antworten und gekürzten Blöcken wird gar nichts ersetzt. Schnittstellen für
  eigene Programme (API, MCP) liefern Inhalte unverändert.
- **KI-Datenrahmen: Erkennung der Markierung vereinheitlicht (2532).** Normale Texte bleiben unverändert.
- **Link-Filter in KI-Texten: Erkennung von Adressen vereinheitlicht (2527).** Netze wie `192.0.2.0/24` bleiben.
- **Kurztitel und Emoji (2534).** Eine Bitte mit zusammengesetztem Emoji (Familie, Beruf, Flagge) bekommt wieder „Als
  Aufgabe anlegen“, auch mit schwarzer Katze oder nickendem Kopf (4261); gekürzte Thai-Titel enden nicht mehr mit einem allein stehenden Vokal.
- **KI im Heimnetz: Sperrfilter ist kein Umzug (2533).** Antwortet ein DNS-Filter (Pi-hole, AdGuard) für den Namen des
  Modell-Endpunkts mit `0.0.0.0` oder `::`, meldet Saga das jetzt so, statt „liegt jetzt im Internet“. Gesendet wird
  weiterhin nichts, aber niemand muss deshalb neu einwilligen.
- **Spanisch: Hinweis auf das Heimnetz ohne Anrede (2629).** In gesiezten Sätzen stand „en tu red doméstica“.
- **Persona der KI: neue Form, Lebhaftigkeit oder Anrede wird gemeldet (2490).** Offene Seiten und Apps erfahren davon
  jetzt wie von einem neuen Namen oder Bild.
- **KI im Chat erwähnt niemanden (4257).** Wiederholte die KI eine Erwähnung aus dem Chat, stand in ihrer Antwort beim
  Genannten eine echte Erwähnung („Erwähnt dich“). Jetzt steht dort nur noch der Name als Text.
- **Mitteilungen: Browser-Abos ohne Freigabe-Token (2554).** Token zum Freigeben und Rückgängigmachen gehen nur noch an
  App-Abos mit Gerät; der Browser hat diese Knöpfe nie gezeigt.

### Sicherheit
- **Gedächtnis-Archiv: Geheimnisfilter erkennt mehr Befehlsformen (3992, 3419; Filterversion 5).** Statt weiterer Muster je
  Befehl zerlegt ein kleiner gemeinsamer Zerleger die Befehlszeile (auch mehrfach maskiert) und eine Tabelle sagt, welche
  Option bzw. Position geheim ist: `curl -u name@domain:…`, weitere Werkzeug-Optionen und Positionsargumente, `sudo` mit
  Optionen, Heredoc, Gruppen und Here-Strings. Dazu Cookie in Anführungszeichen, YAML-Blöcke mit Kommentar/Leerzeilen/als
  Listeneintrag und TOTP-/2FA-Seeds. Die bisherigen Muster laufen unverändert zuerst, alles Neue schwärzt nur
  zusätzlich. Außerdem: die Prüfung auf sensible Quellen ist bei langen `credentials`-Folgen nicht
  mehr quadratisch. Nach dem Update `saga_archiv.py`/`saga_hooks.py` auf den Rechnern erneuern (erst Server, dann
  Clients); für den Bestand `python run.py gedaechtnis archiv-nachfiltern` (zuerst mit `--trocken`). Das Nachfiltern holt den Altbestand nicht
  vollständig nach: Wo früher nur ein Teil ersetzt wurde, ist der Rest oft nicht mehr erkennbar.
- **API/MCP: Strengere Datei-Regeln für Schlüssel mit Seitenbeschränkung (4220).** Ein Schlüssel mit `roots` setzt eine
  Datei nur auf eine Seite, wenn er sie selbst lesen darf oder sie frisch hochgeladen und noch nirgends benutzt ist;
  sonst 400 wie bei einer unbekannten Datei. Nextcloud-Dateien setzt er nicht neu ein und gibt sie nicht weiter frei (403).
  Sitzungen und Schlüssel ohne `roots` verhalten sich wie bisher.
- **API/MCP: Anlegen aus einer Eintrags-Vorlage (4269):** Bei Schlüsseln mit Seitenbeschränkung zählen nur Dateien aus
  Inhalt, Eigenschaften, Symbol und Titelbild der Vorlage zur neuen Zeile, nicht Adressen aus ihrem Titel oder Schema.
- **API/MCP: Schlüssel mit Seitenbeschränkung können Eintrags-Vorlagen eigener Datenbanken füllen und ändern (4256).**
  Bisher kam „not found“. Vorlagen gehören zum Baum ihrer Datenbank.
- **API: Zu tief verschachtelte Blöcke einfügen gibt mit jedem Schlüssel 400 (4262).** Mit Seitenbeschränkung kam 500.
- **API/MCP: Mehr als fünf Quellen im Widget „Anstehendes“ werden abgelehnt statt still gekürzt (4225).**
- **API/MCP: Synchronisierte Blöcke und Schlüssel mit Seitenbeschränkung (4219).** Liegt das Original außerhalb der `roots`,
  bleibt eine vorhandene Kopie beim Zurückschreiben erhalten, ihr geänderter Inhalt wird aber nicht übernommen; `PATCH`
  meldet dann `synced: {sid: "denied"}`. Neue synchronisierte Blöcke legt ein solcher Schlüssel ohne `sid` an.
- **API/MCP: Widgets und Schlüssel mit Seitenbeschränkung (3645).** Liegt die Quelle eines vorhandenen Widgets außerhalb der
  `roots`, lassen sich Titel, Größe, Stil, Farbe und Zahlenformat ändern; andere Einstellungen dieser Quelle zu ändern gibt 403. `update_widget` kann das jetzt
  auch (bisher „not found“). Eine eingebettete Datenbank außerhalb lässt sich nur unverändert zurückschreiben oder entfernen.

- **Verlangter zweiter Faktor: strenge Sperre als Erlaubnisliste (2777, 2787):** Neuer Server-Schalter „Strenge
  Sperre bis zur Einrichtung“ (Admin-Bereich › Allgemein › Zweiter Faktor, `python run.py einstellen mfa_strict=1`),
  **Standard aus** – ausgeschaltet bleibt alles wie bisher. Erst einschalten, wenn die Apps aktualisiert sind.
  Eingeschaltet gilt: Verlangt die Richtlinie einen zweiten
  Faktor und hat ein Konto noch keinen, erreicht es nur noch die Einrichtung (`/security` und ihre APIs),
  Abmelden, Anmelden und das Nötigste für diese Seiten – mit jedem Zugang: Sitzung, Geräte- und App-Schlüssel,
  API- und OAuth-Token (MCP), Medien-Token, WebSockets. Alles andere lehnt eine zentrale Abhängigkeit jeder Route ab
  (`saga/mfa_gate.py`): im Browser Weiterleitung zur Einrichtung mit „Weiter“ zum ursprünglichen Ziel, sonst 403 mit
  `code: "mfa_setup_required"`, WebSockets mit Schließcode 4430; `/app/resume` antwortet ebenso (der Geräte-Schlüssel
  bleibt gültig). Neue Endpunkte sind damit automatisch gesperrt; ein Test geht alle registrierten Routen durch
  (`tests/zweifaktor_sperre.py`). **Geändert:** Sitzungen, gekoppelte Geräte und Schlüssel von vor dem Einschalten
  der Richtlinie bleiben nicht mehr unberührt, und im Admin-Bereich wird eine bestehende Admin-Sitzung ohne Faktor
  zum Einrichtungs-Schritt. Schon offene Verbindungen enden (Live-Kanal `bye` mit Grund `mfa`, WebSockets 4430),
  laufende Anrufe ebenso – beim Einschalten, beim Verschärfen der Richtlinie und nach dem Zurücksetzen eines Faktors.
  Auch Hintergrundarbeit ruht bis zur Einrichtung: ausgehende Webhooks werden zurückgehalten (nicht verworfen),
  Mitteilungen gehen nicht mehr an schon registrierte Push-Abos, Aufträge der Kollegin halten an. Der Web-Client
  wiederholt `mfa_setup_required` nicht (auch nicht in der 429-Warteschlange der Anrufe), hält Live-Kanal und Abfragen
  an und führt zur Einrichtung. SSO-Konten, Föderation und Konten mit Faktor ändern sich nicht. Nach der Einrichtung
  läuft alles von selbst wieder an. Für Apps: `docs/APP-API.md` „Verlangter zweiter Faktor: strenge Sperre“
  (`mfagate1`, nur bei eingeschaltetem Schalter gemeldet).
- **Strenge 2FA-Sperre: Warnung und Bestätigung im Admin-Bereich (2777):** Am Schalter „Strenge Sperre bis zur
  Einrichtung“ steht jetzt eine auffällige Warnung: Einschalten, solange noch Apps ohne Unterstützung im Einsatz sind,
  führt zu **Datenverlust** (Android verliert bei der Neuanmeldung die Chat-Schlüssel, alle Apps verwerfen nicht
  gesendete Offline-Änderungen). Die Mindestversion kommt aus `MFA_STRICT_MIN_APP` in `version.py` (noch nicht gesetzt:
  „alle Apps vor dem nächsten App-Update“). Zum Einschalten (AUS → AN) muss „Ich habe die Apps aktualisiert“ angekreuzt
  sein; das prüft der Server, nicht nur der Browser – sonst bleibt der Schalter aus, die übrigen Einstellungen werden
  gespeichert und die Meldung steht direkt am Schalter. Ausschalten geht ohne Bestätigung.
  `python run.py einstellen mfa_strict=1` gibt die Warnung aus, sperrt aber nicht (Notausgang).
- **Verlangter zweiter Faktor: weitere Wege geschlossen (2710):** Ein Konto, dem die Richtlinie einen zweiten Faktor
  abverlangt und das noch keinen hat, bekam über die Zustimmungsseite von `/oauth/authorize` nur eine Fehlerseite statt
  der Einrichtung, und `POST /api/settings/tokens` stellte noch App-Schlüssel (`hk_`) aus. Jetzt leitet OAuth wie
  `/app/handoff` zur Einrichtung um (danach weiter zur Zustimmung, kein Code vorher), und der App-Schlüssel kommt wie
  QR-Kopplung, App-Anmeldung und API-Token erst nach der Einrichtung (403 mit `mfa_setup`). Konten mit Faktor, schon
  gekoppelte Geräte und bestehende Sitzungen bleiben unverändert.
- **OAuth: anonyme Anfragen können Angemeldete nicht mehr verdrängen (2770):** Anonyme `GET /oauth/authorize` waren nur
  je IPv6-/64 begrenzt (30 in 10 min); wer ein /48 (65 536 /64-Netze) hatte, konnte die 2000 Plätze für offene Anfragen
  füllen, bis alle 429 bekamen. Jetzt gilt zusätzlich eine gröbere Stufe je IPv6-/48 bzw. IPv4-/24 (100 in 10 min,
  `SAGA_OAUTH_ANON_PER_NET`), und offene Anfragen ohne Anmeldung haben einen eigenen, kleineren Topf (höchstens 400
  gleichzeitig, `ANON_PENDING_MAX`): voll mit frischen heißt 429 nur für weitere Anonyme, Angemeldete behalten ihren
  Platz. Viele Nutzer hinter derselben Adresse (CGNAT/Firmen-NAT) teilen sich die Stufe je /24; bei Bedarf
  `SAGA_OAUTH_ANON_PER_NET` erhöhen.
- **OAuth: offene Anfragen je Konto begrenzt, Bindungs-Cookie immer neu (2500):** Ein angemeldetes Konto kann nicht mehr
  den ganzen Speicher offener Autorisierungs-Anfragen füllen (bisher 2000 frische in 60 s → 429 für alle): je Konto
  bleiben höchstens 20 offen, weitere verdrängen die ältesten **eigenen** Anfragen, andere Konten merken nichts. Der
  Bindungs-Cookie `saga_oab` wird bei jeder Anfrage serverseitig neu erzeugt; ein vom Client mitgebrachter Wert wird nie
  übernommen (keine Fixierung mit eingeschleustem Cookie). Zwei gleichzeitig offene Verbindungen im selben Browser: die
  ältere muss dann neu gestartet werden.
- **Formulare und „Origin: null“ durchgesehen** (Bugs-DB 2484): Chrome schickt beim Formular-POST wegen
  `Referrer-Policy: no-referrer` `Origin: null`. Alle Origin-/CSRF-Prüfungen des Servers sind geprüft: Anmelden,
  Abmelden, Registrieren und der Admin-Bereich verlassen sich auf das CSRF-Token der Sitzung und lehnen `null` nicht
  ab; die OAuth-Zustimmung lässt `null` nur zusammen mit passendem `Sec-Fetch-Site` und Token durch. Ihre Regel steht
  jetzt als gemeinsame Hilfsfunktion `form_site_ok` in `saga/core.py`. Am Verhalten ändert sich nichts. Neue Testreihe
  `tests/formular_origin.py`.
- **Gespeicherte Geheimnisse nur an die gespeicherte Gegenstelle** (Bugs-DB 2632, 2649): Ein leeres Feld heißt „bisherigen
  Wert behalten“. Das ging bisher auch dann, wenn im Formular eine andere Adresse stand: API-Schlüssel (KI, Embeddings,
  Diktat, Open-Meteo), LDAP-Bind-Passwort und OIDC-Client-Secret konnten so an einen fremden Server gehen, beim LDAP-Test
  bei `ldap://` ohne StartTLS sogar im Klartext. Jetzt gilt: Test an eine neue Gegenstelle (Schema, Host, Port) ohne das
  Geheimnis, mit Hinweis; Speichern ohne neues Geheimnis wird abgelehnt. Bei LDAP und OIDC zählt auch schwächerer Schutz
  (StartTLS bzw. Zertifikatsprüfung neu aus) als neue Gegenstelle. Neue Kästchen „Gespeichertes Passwort entfernen“
  (LDAP) und „Gespeicherten Schlüssel löschen“ (Wetter). Saga folgt keinen LDAP-Referrals mehr, die sonst mit den
  Zugangsdaten an jeden verwiesenen Host gebunden hätten (AD-Forest: Global Catalog eintragen).
- **Ein Datenrahmen für alle KI-Wege** (Bugs-DB 2260, Konzept 2.6 K7): Material aus Seiten, Aufgaben, Kalender, Chats
  und Websuche steht für das Modell zwischen Markern mit einer **Zufallskennung je Anfrage**; jede Schreibweise des
  Markers im Inhalt wird entschärft (Nullbreite, Vollbreite, andere Striche, kombinierende und Tag-Zeichen, Tags
  `<saga-data`). Vorher kamen Abwandlungen wie `SAGA_DATA` + Nullbreite durch. MCP nutzt denselben Baustein
  (`saga/ai_frame.py`). KI-Antworten im Chat gehen ohne Links, Bilder und HTML an die anderen („[Link entfernt]“;
  die angehängten Webquellen bleiben), der Verlauf speichert keine Bilder. Suchbegriffe der Websuche dürfen keine
  Wörter aus dem Chatverlauf anderer enthalten (Red-Team-Fälle RT-02/03/04). Neue Testreihe `tests/datenrahmen.py`.
- **KI-Lücken: auch Titel und Namen im Datenrahmen** (Bugs-DB 2490 B3): Wenn das Modell eine Lücke in einem festen Satz
  füllt, stehen jetzt auch die Felder (z. B. ein fremder Seitentitel) zwischen den Markern – vorher als JSON davor.
- **Links in KI-Texten: eine gemeinsame Prüfung** (Bugs-DB 2490 B7, 2504): Was nach außen geht (Chat-Antwort an
  andere, Entwurf, Lücken) und was ein Auftrag einträgt, wird jetzt auch auf Vollbreite-Adressen („ｈｔｔｐｓ：／／…“),
  nackte Domains mit Pfad („beispiel.example/x“, nur mit echter Endung und ungemischt geschrieben – „Node.js/Express“
  oder „Tel.Nr/Fax“ bleiben stehen), `mailto:` und Seitenverweise `[[…]]` geprüft. Wo bisher Links ersetzt wurden,
  wird ersetzt (Seitenverweis → nur der Text), wo abgelehnt wurde, wird abgelehnt. Dateinamen („bericht.pdf“), Zahlen und
  Sätze mit Punkt bleiben stehen; Thai, Russisch und Spanisch bleiben unverändert.
- **KI im Heimnetz bleibt im Heimnetz** (Bugs-DB 2494, RT-39): Lagen beim Speichern alle IPs des Modell-Endpunkts im
  Heimnetz, verbindet Saga auch bei https nur mit diesen. Löst der Name später öffentlich auf, geht nichts raus: klare
  Meldung, der Hinweis zeigt „im Internet“, und wer für „im Heimnetz“ eingewilligt hat, wird wie bei einem Host-Wechsel
  neu gefragt. Freigeben kann das nur der Admin durch Neu-Speichern im Admin-Bereich.

### Doku

- **README (Deutsch, Español): Hinweis auf die Datei NOTICE (Piper-Ersatzstimme der Echo-Dots)** wie im englischen README.
- **Messwerkzeug für Anrufe mit 10+ Teilnehmern** (2263-2, nur für Entwickler): `gjallarhorn horn-bot` (Test-Teilnehmer mit
  echtem Saga-Token, Wege UDP/TCP/Tunnel, Frame-E2E saga-horn/v1, Sprechmuster) und `tools/perf/horn_last.py` (Konten,
  Gruppe bis 50, Anruf über die echte Kette nginx → saga-media → Knoten, Kommen/Gehen, CPU/RSS je Dienst, Signal-Zähler,
  Szenarien M1–M8) mit Browser-Teil `tests/browser_horn_gruppe.js`. Bedienung im Kopf von `horn_last.py`.
  Nachtrag (Bugs-DB 2438): Testhaken `SAGA_TEST_HORN_LIMITS` (Obergrenzen über Knoten anheben, z. B. 16 mit Video über
  den Tunnel) und `SAGA_TEST_HORN_PIN` (Geräte eines Kontos fest auf einem Knoten) in `saga/horn.py` – nur mit
  `SAGA_TEST_HOOKS=1` und `SAGA_TEST_TOKEN` (≥ 32 Zeichen), sonst unverändert; das Werkzeug legt bei mehr als 50 Geräten
  Begleitgeräte an, misst die Bild-Laufzeit gleicher Knoten / über Brücke (Bots und Browser) und spricht die API über nginx.
- **Ein Kanal bis 3.0** in README (de/en/es), Anleitung/Guide/Guía (Abschnitt 11 „Updates“), Upgrade-Anleitung 2.5,
  Handbuch A10, Projektseite (5 Sprachen) und Kommentaren: `SAGA_VERSION=2` bekommt jeden Stand von `main`,
  festnageln mit `2.5`, `2.5.0` oder `testing-<commit>` – nur, solange keine neuere Version die Datenbank umgebaut hat
  (sonst `SchemaTooNew`, zurück nur mit Backup). Der Branch `testing` ist eingefroren; `testing`/`rc` bekommen derzeit
  dasselbe wie `2` (bei Gelegenheit auf `2` wechseln). `tools/saga-testing-einrichten.sh` lädt man jetzt von `main` (Bugs-DB 2328, 2330).
- **Vertrag Anrufe mit 10+ Teilnehmern** (Bugs-DB 2263-1, nur Doku): `docs/APP-API.md` „Top-3-Ton (fester Vertrag)“ –
  höchstens 3 Tonströme je Empfänger fest bis 3.x, Hysterese (sprechender Inhaber bleibt, Verdrängen erst ab 1,4× und
  1,5 s), Kaskade nach derselben Regel; die Signal-Typen `dtmf` und `svc-join` sind für 3.0 **reserviert** (Clients
  senden sie nicht und ignorieren sie still, Vektoren `tests/call_signal_reserved.json`); Clients nehmen Knoten-Grenzen
  nur aus `limits.horn`/`limit`, nie fest; `join_block: "node"` kann `busy: true` tragen. `gjallarhorn/NODE.md` und
  `docs/HORN-E2E.md` §6 angeglichen. Code folgt (Knoten 2263-3, Server 2263-4, Clients 2263-5 bis -7).
- **Saga hinter Node64** (ipv64.net, Bugs-DB 2026, ohne Codeänderung): Anleitung/Guide/Guía Abschnitt 3 „Saga hinter
  Node64“ – Proxy-Host mit WebSockets auf Port 8080, `TRUSTED_PROXIES`, `/healthz` als Health-Check, Blocklisten und
  Länderfilter als Tipp, Admin-Port 8081 nie freigeben; CDN64 (CGNAT/DS-Lite) nur als Hinweis, braucht ein ipv64-Konto
  und ist ungetestet. `docker-compose.yml`: auskommentierte Labels `node64.proxy.*` am Dienst `saga`, aus denen Node64 den
  Proxy-Host selbst anlegt. Geprüft mit Node64 1.7.13 im Labor (`tests/node64_labor.py`, `tests/browser_node64.js`):
  Seite und Upload über Node64-TLS, `/healthz`, Live-Kanal ohne Pufferung, Push-Verbindung der Android-App 31 min in Ruhe
  offen, Anruf über den Tunnel `/api/sfu/ws`, ohne WebSockets `426` mit Hinweis.
  Nachtrag (Bugs-DB 2463): Begriffe wie in der Node64-Oberfläche (de „Ländersperre“ → „nur diese Länder zulassen“,
  „ipv64-Blocklisten“; en/es mit den englischen Namen, Node64 gibt es nur auf Deutsch und Englisch). Geprüft: Hosts aus
  Docker-Labels haben WebSockets ab Werk an; `docker-compose.yml` erklärt, dass `saga_default` vom Compose-Projektnamen
  abhängt. Laborreihe: Einrichtung per API (`tests/node64_einrichten.py`), aussagekräftige X-Forwarded-For-Prüfung, Labels
  (`N64_LABELS=1`).
- **Testumgebung: Push- und OAuth-Reihen ohne Hand-Einstellungen** (Bugs-DB 2516, 2505, nur für Entwickler):
  `tools/testumgebung/innen.sh` setzt für `fakerelay.py` und `widget_push.py` die Relais-Variablen (und
  `SAGA_WIDGET_PUSH_GAP=6`) an Server und Reihe; `tests/mcp_oauth.py` prüft anonyme Autorisierungs-Anfragen mit dem
  Wert des Servers (`SAGA_OAUTH_ANON_PER_IP`, Standard 30 statt fest 20).
- **Testreihe `anrufe_horn_web.py` folgt „Knoten mit UDP zuerst“** (Bugs-DB 2725, nur für Entwickler): Der Teil ohne
  Browser erwartet den Start auf dem Knoten mit UDP. Gemieden, geleert und gewechselt wird in der Gegenrichtung, dazu
  kommt das Leeren des eingebauten über SIGUSR1. Im Browser-Teil meldet der UDP-Knoten eine Last über `PENALTY`, dann
  zählt UDP nicht mehr. So bleiben Start über ICE-TCP und make-before-break zum UDP-Knoten geprüft. Der Code bleibt
  unverändert.

### Geändert
- **Eingebauter Anruf-Knoten: aufgeräumte Umgebung.** saga-media gibt dem Knoten nur noch `HORN_*` und die Variablen der
  Laufzeit (`TZ`, `SSL_CERT_FILE`, `HTTPS_PROXY`, `GOMEMLIMIT`, `PION_LOG_*`, `PIONS_LOG_*` …) weiter. Alle Einstellungen
  des Knotens wirken wie bisher.
- **Raumdisplay: Licht per Sprache schneller bestätigt (3145):** Ein klarer An/Aus-Satz mit mehrdeutigem Ziel („Mach das Licht
  an“), bei dem die KI das Gerät wählt, wird nach dem Schalten ohne zweite Modellrunde bestätigt („Licht … ist an.“), wie im
  Schnellweg; danach hört das Display nicht weiter zu. Mehrere Aktionen, Umschalten oder Rollläden ergeben „Erledigt.“, ohne
  Aussage über den neuen Zustand. Bei einem Fehler von Home Assistant, einer Frage, einem weiteren Werkzeug in derselben Runde oder
  einem Display in einer anderen Sprache als Deutsch antwortet weiter das Modell. Je beantworteter Sprach-Anfrage schreibt Saga eine Logzeile
  `Zeiten` mit Weg (`schnell`/`ki`) und Millisekunden je Schritt, ohne Text und ohne Gerätenamen.
- **Gedächtnis: Enthaltung etwas strenger (3122):** Die Standard-Schwelle `enth_rel` steigt von 0,48 auf 0,52. Passt keine
  Erinnerung wirklich zur Frage, kommen eher keine echten Treffer (nur schwache Kandidaten, die Hooks fügen nichts ein).
  Gemessen am Goldsatz (bge-m3): Enthaltung 0,50 → 0,625, recall@5, MRR, Abruf und Zeitlich unverändert. Am Kalibriersatz
  sinkt recall@5 um 0,06: Kurze, allgemeine Fragen verlieren eher ihren Treffer. Eigene Werte je Konto
  (`PUT /api/account/memory`, `memory.weights`) gelten weiter.

## [2.5.0] – 2026-11-24

> **Beta:** Saga ist im Alltag nutzbar, aber noch jung – mach regelmäßig Backups; einige Funktionen (vor allem Anrufe
> über Gjallarhorn) sind ausdrücklich experimentell. Die Versionsnummer bleibt ohne Zusatz; „Beta“ ist eine Einordnung,
> kein eigener Update-Kanal.

Kurzfassung mit Upgrade-Hinweisen und bekannten Grenzen (Englisch und Deutsch): [docs/release-notes/2.5.0.md](docs/release-notes/2.5.0.md),
Schritt für Schritt: [docs/UPGRADE-2.5.md](docs/UPGRADE-2.5.md). Datenbank: Die Migrationen bis Schema-Stand 35 laufen beim
Start automatisch (2.4: 14), vorher legt Saga ein Backup an. Die App-Mindestversion bleibt 1.0.0.

### Höhepunkte

- **Eine Domain, nur Port 443:** hinter einem Proxy, der TLS selbst beendet, genügen ein Name, Port 443 und „Websockets
  Support“; optional nimmt Saga mit `SAGA_TLS=1` HTTPS selbst an („Ein Port“).
- **Anrufe und Gruppen über den eingebauten Knoten Gjallarhorn** (experimentell, ab Werk aus) – Apps im Tunnel, Browser
  über den Rahmen-Weg, beides über die normale Saga-Adresse. Mit Gjallarhorn laufen alle Anrufe über den Knoten, auch
  1:1 (Grundsatz Y); aus einem 1:1 wird eine Konferenz, Personen lassen sich in den laufenden Anruf holen.
- **Tiptap ist Standard-Editor**, live gleichzeitig bearbeiten (Admin-Schalter) auch über Servergrenzen.
- **Moderne Chats (Stufe 3) sind Standard**, mit Gruppen-Admins, Kontakten, Anheften, Stummschalten mit Dauer.
- **Seiten und Datenbanken:** Unterseiten in der Elternseite, Saga-Siegel, Titelbild-Galerie, Widgets und Diagramme,
  Formeln, Rollups, Zeitleiste, CSV-Export; Import aus Notion, Trilium, Markdown/Obsidian und CSV.
- **API-Tokens, `/api/v1`, Webhooks und MCP-Server**; im Admin-Bereich „Diagnose“ und die Karte „Netz“.

### Doku – Projektseite neu gestaltet (alle Sprachen)
- `docs/index.html` und `docs/en|es|ru|th/index.html` neu für Selbsthoster: Startbereich („Eine Domain, nur Port 443“,
  Promovideo `docs/video/saga-promo.mp4` (56 s, lädt erst beim Abspielen) mit Poster `docs/video/saga-promo.jpg` und
  Musik-Angabe), Neu in 2.5 (Editor live, Unterseiten, Siegel, Titelbilder, Widgets), Chats & Anrufe (Gjallarhorn –
  experimentell, bis 4 Teilnehmende), Föderation, Funktionen, Apps, Installieren, Sicherheit.
  `docs/site.css` neu (hell/dunkel, mobil, keine externen Schriften). Bilder frisch aus der Demo-Welt als WebP unter
  `docs/bilder/` (Szenen `w-*` in `tools/screens-handbuch.py`, Umwandlung `tools/website-bilder.py`), 41 ungenutzte alte
  Bilder aus `docs/screenshots/` entfernt; README-Bilder oben und in der Tabelle nachgezogen.
- Mit mehr Bewegung: Startbereich mit Nordlicht, drehendem Runenkreis, aufsteigender Glut, schimmerndem Gold-Titel
  „Schreib deine eigene Saga.“ und schwebendem, leicht gekipptem App-Fenster (folgt sanft der Maus); Laufband mit
  Runen-Trennern, Abschnitte wachsen beim Scrollen herein, leuchtende Konturen an Bildern und Karten, Föderation als
  animiertes Netz, Geräte-Szene mit echten Bildschirmfotos, Installations-Terminal tippt sich selbst. Dunkel ist der
  Standard-Look, Start, Föderation und Schluss bleiben auch im hellen Modus dunkel. Bewegung nur über transform/opacity;
  `prefers-reduced-motion` schaltet sie ab, der Schalter „Bewegung“ im Kopf überstimmt das (Wahl wird gemerkt).
  Schriften Fraunces und Noto Sans Runic lokal unter `docs/fonts/` (SIL OFL 1.1, nur benötigte Untermengen).
- Tests: `tests/browser_projektseite.js` (fünf Sprachen, Chromium und Firefox, 1440/390, hell/dunkel, Bewegung an/aus,
  Schalter, reduced-motion, Schriften, nur eigene Anfragen, Animationen nur transform/opacity).

### Behoben – Konflikt-Leiste nicht mehr unter der Kopfleiste verdeckt (Bugs-DB 2256)
- Schlug das Speichern mit einem Konflikt fehl, lag die Leiste „… wurde inzwischen geändert“ am Rechner oben auf der Seite
  hinter der klebenden Kopfleiste (Pfad, Teilen) – Text und Knöpfe waren verdeckt. Die Leiste (ebenso „… hat diese Seite
  geändert“ und der Editor-Versions-Hinweis) steht jetzt unter der Kopfleiste und klebt beim Scrollen direkt darunter.
  Test `tests/browser_konflikt_leiste.js` (Tiptap und Editor.js, Rechner/Handy, hell/dunkel; Text und beide Knöpfe per
  `elementFromPoint`, Klick auf „Meine Version behalten“).

### Behoben – Seitentitel überlappt das Titelbild ohne Icon nicht mehr (Seite und Peek, Bugs-DB 2253)
- Seite bzw. Datenbank-Zeile mit Titelbild, aber ohne Icon (Seitenansicht und Peek, seitlich wie mittig): der Titel lag
  ~13 px im Bild (der Kopf rückt für das Icon 2,6 rem ins Titelbild). Ohne Icon rückt er nur noch 1 rem hinein, der Titel
  steht wie bei Seiten mit Icon knapp darunter; Seiten mit Icon unverändert. Test `tests/browser_peek_titel.js`
  (hell/dunkel, breit/schmal).

### Tests – Reste der Server-Suite (Bugs-DB 2247)
- `formeln.py` prüft im Leck-Test die Werte statt „150“ im ganzen JSON (Zeitstempel); `a3_tunnel.py` wartet auf die
  Werte aus dem hello des Knotens (ws/Tunnel/ICE-TCP) statt nur auf „bereit“; `browser_titelbild.js` wartet nach dem
  Schließen eines Dialogs zwei Frames, bevor es das nächste Menü öffnet; `browser_web.js` räumt den Direkt-Chat auch über
  den Handle auf (Stufe 3); `browser_fed_horn.js` wartet auf die Lastmeldung der Knoten (Brücken, Kontingent).

### Geändert – Admin → Anrufe: Rat bei „kein Zertifikat“ nennt zuerst den Tunnel-Betrieb (Bugs-DB 2246)
- Startet der eingebaute Knoten mangels Zertifikat nicht (nur ohne https-`BASE_URL` mit DNS-Namen), empfahl die Zeile
  „Eingebaut“ als einfachsten Weg die Betriebsart „Ein Port“. Jetzt steht dort der Standardweg: `BASE_URL` auf die
  https-Adresse setzen – dann läuft der Knoten im Tunnel-Betrieb über die normale Saga-Adresse (nur 443, am Proxy nur
  WebSocket bzw. „Websockets Support“), mit der aktuellen Adresse und Link auf den Tunnel-Abschnitt der Anleitung;
  „Ein Port“ und ein eigener Name nur noch als Zusatz für Fortgeschrittene. Die Warnung beim Speichern sagt dasselbe.
- Tests: `tests/horn_admin_eingebaut.py` prüft Wortlaut, Reihenfolge und Links des Rats.

### Behoben – Zurück auf 2.4: Backup von vor dem Update lässt sich mit 2.5 wieder einspielen (Bugs-DB 2245)
- `python run.py restore <…-vor-schema-35.dump>` (Rückweg aus `docs/UPGRADE-2.5.md`, Abschnitt 7) brach mit
  „kann Constraint note_pkey … nicht löschen, weil andere Objekte davon abhängen“ ab (nichts geändert): neue Tabellen
  aus 2.5 mit Fremdschlüssel auf Seiten bzw. Chats (`note_fresh`, `row_person`, `row_done`, `note_mention`,
  `synced_ref`, `chat_hidden`, `chat_pin`) kennt ein 2.4-Backup nicht. Sie werden jetzt vor dem Einspielen entfernt wie
  schon `chat_reaction`/`push_stream_msg`; ein Backup von 2.5 bringt sie mit, sonst legt der nächste Start sie an.
- Tests: `tests/sicherung.py` stellt das 2.4-Backup ohne alle diese Tabellen nach; Upgrade 2.4 → 2.5 → zurück → 2.5 mit
  zwei verbundenen Instanzen auf der Testmaschine durchgespielt.

### Doku – Handbuch: Bilder aktualisiert, Aufnahme-Werkzeuge im Repo (Bugs-DB 2189)
- Neu aufgenommen, was die Oberfläche von 2.5 nicht mehr zeigte: alle Einstellungs-Bilder (Navigation links statt
  Reiterleiste), Admin → Allgemein → Seiten („Standard (Tiptap)“), Admin → Anrufe mit Knoten-Liste und Log-Ausschnitt
  (`docker compose logs`, echtes Zeilenformat). Die zehn Web-Platzhalter sind gefüllt: Diagnose-Liste, Tunnel-Kasten,
  Widget-Reihe, Unterseiten-Galerie, Nextcloud-Datei, BookOrbit (Einstellungen, Buch- und Kapitelseite) und Anrufe
  (Begleitgerät teilt, „Nicht dabei“/„Erneut klingeln“, 1:1 → Gruppe). Texte in B01/B03 an die neue Navigation
  angepasst.
- Werkzeuge: `tools/handbuch-stack.sh` (Testumgebung, auch Art `knoten`), `tools/handbuch-demo.py` (Demo-Welt),
  `tools/screens-handbuch.py` (Bilder per Name, `--nur`), `tools/handbuch-fakes/` (Anzeige-Hosts, Nextcloud- und
  BookOrbit-Attrappe). `tools/testumgebung/umgebung.sh`: neue Variable `UMG_HOSTS`.
- Fast alle übrigen Web-Bilder und die Texte zeigen jetzt die Seitenleiste „Heute · Chats · Aufgaben · Termine“ mit
  Benutzermenü unten links statt der alten Kopfleiste (B02 heißt „Heute und Startseite“, Admin-Menü mit Titelbilder,
  Diagnose und Netz); der eingebaute Knoten heißt in den Bildern `knoten.verein.example`, die Werkzeuge haben dazu
  Wetter- und KI-Attrappe, einen zweiten Server für die Föderation und eigene Logs je Lauf (Bugs-DB 2244).
- Die übrigen Bilder vom 3.11. sind neu: Anmeldung mit Passkey und zweitem Faktor sowie Föderation (A07, B11) über
  https, Auswahl-Leiste, synchronisierter Block, Widget einrichten, Filter, Formel, CSV- und Notion-Import,
  Linkvorschau, KI-Websuche, KI im Chat (Bens Rezeptfrage wie im Text), Immich, Konflikt-Leiste und Peek (nach
  2253/2256). Die Verweise der KI-Antwort in B15 passen zu ihren Quellen, die Glocke hat in den Bildern eine eigene
  Nummer (der Zähler sah wie eine Markierung aus). Werkzeuge: Zusätze `tls` und `suche`,
  Attrappen für Immich, SearXNG und eine Webseite mit Linkvorschau; `--nur` meldet Namen ohne Szene (Bugs-DB 2249).

### Behoben – Anruf: Teilnehmerliste bei Handy quer verdeckt die Knöpfe nicht mehr (Bugs-DB 2196)
- Im Querformat (Höhe ≤ 500 px) lag die Teilnehmerliste rechts über der senkrechten Leiste (Kamera, Teilen, Ton,
  Layout nicht antippbar) und zeigte nur gut einen Eintrag. Jetzt ist sie dort ein Blatt links neben der Leiste, unter
  den Knöpfen oben rechts bis zum unteren Rand und rollbar – auch „Person hinzufügen“, in Galerie, Sprecher und
  Präsentation, Mesh und Knoten. Ab 900 px Breite quer (z. B. 1000×497) keine Seitenleiste mehr über der Leiste;
  beim Drehen wechselt die offene Liste zwischen Blatt und Seitenleiste. Hochformat und Desktop unverändert.
- Tests: `tests/browser_meeting_gruppe.js` prüft bei offener Liste per Treffer-Test, dass jeder Knopf der Leiste und oben
  rechts frei ist (844×390 in Galerie und beim Teilen, 1000×497, zurück auf 1280×720; Knoten auch Sprecher).
  Testumgebung: `UMG_MESH_MAX` senkt die Mesh-Grenze, damit die Vierer-Gruppe zuverlässig über den Knoten läuft.

### Behoben – Anruf über den Knoten: Rückkehr vom Tunnel-Knoten zum Knoten mit UDP (Bugs-DB 2201)
- Ein Browser, der auf den eingebauten Knoten im Tunnel-Betrieb (Weg `ws`, Rahmen-Weg, kein UDP) ausgewichen war, kam
  von dort zu einem gleich weit entfernten Knoten mit UDP (z. B. horn-1) nicht mehr zurück: die festen Abzüge für fehlendes
  UDP und den Rahmen-Weg (mit dem Bonus „Anruf hier“ 20 ms) blieben unter der Wechselschwelle (25 % und 30 ms). Der Anruf
  blieb als Kaskade über beide Knoten. Jetzt genügen für den Rückweg von einem Knoten ohne UDP (Tunnel-Betrieb bzw. nur
  TCP) 10 ms, wenn die UDP-Probe des anderen Knotens antwortet; 20 s am Stück, 60 s Verweildauer und höchstens 3 Wechsel je 10 min gelten weiter, die Gegenrichtung bleibt
  unverändert. Feld 19.11.: der Abgang auf den Tunnel-Knoten kam von einem „besser“-Wechsel unter CPU-Last
  (aufgeblähte Ping-Zeiten).
- Tests: `tests/horn_logik.js` (Rückweg nach UDP-Sperre binnen 45 s, Gegenprobe, kein Flattern, Hülle und ferner Knoten
  wie bisher).

### Behoben – Anruf: nach der Übernahme iPhone → Mac (Safari/WebKit, Mac-App) kein Ton (Bugs-DB 2198)
- Das übernehmende Gerät tritt erst stumm bei; die Web-Oberfläche meldete das per Media Session
  `setMicrophoneActive(false)` – WebKit schaltet damit die Aufnahme selbst stumm und lehnt das Wiedereinschalten ohne
  Klick ab. Nach der Übernahme stand „Mikrofon an“, gesendet wurde Stille. Jetzt nur noch aus einer Nutzergeste
  (Ablehnung abgefangen); hängt die Aufnahme trotzdem stumm (Spur `muted`), zeigen Knopf und Gegenüber ehrlich „stumm“
  und ein Hinweis „Mikrofon antippen, um es freizugeben“ erscheint. Die Mac-App gibt die Aufnahme nativ frei
  (Fähigkeit `mic`, `docs/APP-API-HOST.md`).
- Tests: `tests/browser_horn_uebernahme.js` mit WebKit-Attrappe für `setMicrophoneActive` (Chromium und Firefox).

### Behoben – Anruf: erster 1:1 an ein frisch gekoppeltes Gerät läuft über den Knoten (Bugs-DB 2194)
- Ein frisch gekoppeltes Gerät, das seine Anruf-Fähigkeiten noch nicht gemeldet hatte, galt bei „Alle Anrufe über
  Knoten“ als veraltet: der erste 1:1 lief direkt (mit „Gegenstelle veraltet“). Fragt ein Gerät mit Chat-Stufe 3
  (Saga 2.5) an – jetzt auch beim App-Start über `GET /api/chat/me?device=` –, zählt es bis zu seiner Meldung als
  aktuelle App (über Knoten, klingelt dort); Apps vor 2.5 und Browser ohne Meldung bleiben wie bisher.
  Die Android-App meldet ihre Fähigkeiten jetzt schon, sobald die Chat-Schlüssel bereit sind (nach Koppeln/Start).
- Tests: `tests/horn_y_geraete.py` (frisches Gerät, App vor 2.5, Browser, spätere Meldung ohne `horn`).

### Behoben – Anruf über den Knoten: Präsentation bei Handy quer (Bugs-DB 2192)
- Unter 900 px Breite im Querformat (Höhe ≤ 500 px) galten über den Knoten noch die Abstände für Leiste und Streifen
  unten – der geteilte Bildschirm war nur 40–70 px hoch, Streifen und Kacheln reichten unter die senkrechte Leiste.
  Jetzt wie im Mesh (MEETING-SPEC §8): Bildschirm bzw. Sprecher über die ganze Höhe, Streifen rechts 120 px links der
  Leiste (auch ab 900 px Breite statt 160 px), Galerie endet vor der Leiste, Hinweis-Chip unten links.
- Tests: `tests/browser_meeting.js` prüft 740×360, 844×390, 896×414 und 1000×497 (Bildschirm ≥ 70 % der Höhe,
  nichts unter der Leiste, Knöpfe treffbar), die Einzelansicht bei 740×360 und als Gegenprobe Hochformat und Desktop;
  `tests/browser_meeting_gruppe.js` die Knoten-Galerie bei 844×390 (nur wenn die Gruppe über den Knoten läuft).

### Behoben – Anruf: Knöpfe bei flachem Fenster bzw. Handy quer wieder bedienbar (Bugs-DB 2158)
- Bei Fensterhöhe ≤ 500 px im Querformat lag die senkrechte Knopfleiste rechts nur 13 px hoch am unteren Rand
  (absolut positioniertes Grid-Kind in der leeren Zeile 4) – Auflegen, Stumm und Teilen waren nicht anklickbar.
  Die Leiste reicht jetzt über die ganze Höhe (`grid-row: 1/-1`). Das war auch die Ursache, warum im Labor labr345
  das Teilen über das Zweitgerät nie zustande kam (Chromium mit `--window-size=1000,640` hat innen 1000×497 px).
  Die Knöpfe oben rechts (Bild-im-Bild, Vollbild, Kleiner/größer) rücken links neben die Leiste, ab 900 px Breite auch
  geteilter Bildschirm und Streifen über den Knoten – sonst lag „Kleiner/größer“ unter der Leiste.
- Tests: `tests/browser_meeting.js` prüft Handy quer (844×390, alle Knöpfe treffen sich selbst);
  `tests/anrufe_rang345.py` verwirft Chat-Schlüssel der Testkonten ohne `.rk` im Profil (alte DB, neues `R345_WORK`
  liefen sonst nach 20 s in einen Timeout an `#ct-chat`), `tests/browser_rang345.js` meldet Klick-Fehler beim Teilen,
  Fensterhöhe `R345_VH` und Labor-Nachbildung `R345_CDP_PORT0` (Browser mit den Schaltern von `br.sh`, per CDP).

### Geändert – Gjallarhorn in Web und Admin als „Experimentell“ gekennzeichnet (Vorgabe 10.11.)
- Admin → Anrufe: Marke „Experimentell“ an „Gjallarhorn“ und „Knoten“, darunter ein ruhiger Hinweis-Kasten (getestet
  mit bis zu 4 Personen bzw. Geräten je Anruf, Probleme über „Diagnose senden“, größere Anrufe nach 2.5); der Hilfetext
  „Alle Anrufe über Knoten“ verzichtet auf das eigene „(in 2.5 experimentell)“. Marke auch in der Legende der Netz-Karte,
  bei „Gjallarhorn-Knoten für …“ (Föderation) und beim Verweis auf die Seite Anrufe (Allgemein).
- Web-Anruf über einen Knoten: kleine Marke im Kopf neben dem Weg (Satz im Tooltip), der Satz unten in der
  Teilnehmerliste – kein Banner, keine Warnung je Anruf. Anleitung (de/en/es) Abschnitt Anrufe: ein Satz. API unverändert.
- Tests: neu `tests/horn_experimentell.py` 10/10 mit `tests/browser_horn_experimentell.js` 9/9 (Testumgebung `knoten`);
  `anrufe_horn_y` 21/21 (erwartet „experimentell“ jetzt im Kasten), `horn_erweitern` 139/139, `anrufe_horn_web` 109/109.
  Prüfung: neu `tests/browser_horn_exp_fed.js` (Föderation mit verbundenem Server: Marke nur am Block
  „Gjallarhorn-Knoten für …“, ohne Gjallarhorn keine) – Art `fedknoten` 6/6, Art `fed` 6/6.
- Admin → Anrufe: Der Hinweis bei „Eingebauten Knoten für Anrufe nutzen“ empfahl noch die Betriebsart „Ein Port“
  (`SAGA_TLS=1`); jetzt: ab Werk Tunnel-Betrieb über die normale Saga-Adresse, nur Port 443, „Websockets Support“ am
  Proxy (Bugs-DB 2190).

### Doku – Upgrade-Anleitung 2.3/2.4 → 2.5
- Neu `docs/UPGRADE-2.5.md` (kurz auf Englisch `docs/en/UPGRADE-2.5.md`) für Admins hinter einem Proxy, der TLS selbst
  beendet (Nginx Proxy Manager): Backup und kein Rückweg nach den Migrationen (Schema-Stand 35), Kanal `testing` mit
  `tools/saga-testing-einrichten.sh`, eine Domain/Port 443/„Websockets Support“ (sonst 426 an `/api/sfu/ws`), was danach
  im Admin-Bereich zu prüfen ist, Apps 2.5 und alte Apps, Fehlersuche (426, 401 bei der Föderation, Anrufe). Verweise
  in Anleitung (de/en/es) und README.
- Neu `docs/handbuch/`: Benutzer- und Admin-Handbuch (Du-Form, Demo „Familie Sommer“ / „Gartenverein Lindenhof“,
  118 Bilder, Stand 3.11.) mit den 2.5-Kapiteln zu Anrufen, Editor, Widgets, BookOrbit, Diagnose und App-Versionen.
- `docker-compose.yml` (nur Kommentare): hinter einem TLS-beendenden Proxy kein weiterer Port für den Knoten
  (Tunnel-Betrieb); 8443/SNI/eigener Name nur noch als Sonderfall. Log-Befehle der Diagnose über
  `docker compose logs --no-log-prefix saga`.

### Behoben – Gruppenanrufe: ein Fehler beim Nachklingeln nach der Fähigkeiten-Meldung verhindert das Klingeln nicht mehr dauerhaft (Bugs-DB 2185)
- `PUT /api/calls/caps`: scheiterte `ring_late` nach dem Speichern der Meldung, kam 500 zurück, und jede weitere (gleiche)
  Meldung änderte nichts mehr – es klingelte nie. Jetzt wird der Fehler abgefangen und protokolliert (ohne persönliche
  Daten), die Antwort ist 200, und `ring_late` läuft bei jeder Meldung eines Geräts mit `multi`/`horn`/`horn_ring` –
  die nächste Meldung holt das Klingeln nach (doppelt klingelt nichts, gehoben wird nur `old`).
- Tests: `tests/anrufe_nachmelden.py` 28/28 (neu: Fehler per Trigger erzwungen; ohne den Fix 26/28); `anrufe_klingeln` 40/40,
  `anrufe_raum` 84/84, `anrufe_hinzufuegen` 43/43, `browser_erneut_klingeln.js` 16/16, `foederation_anrufe_hinzufuegen` 48/48.

### Geändert – Meeting-Ansicht: eigenes Bild nach der Kamera, eine Wahrheit für Web, iOS und Android (Bugs-DB 2161)
- Das schwebende eigene Bild richtet seine Breite jetzt auf allen Plattformen nach der Ausrichtung der **Kamera**
  (quer: 22 % der Bühne, 120–280 px; hochkant: 26 %, 90–160 px), nicht mehr nach der Bühne – Handy gedreht oder
  Handy-Kamera am Desktop ergeben ein passendes Bild statt eines zu großen bzw. zu kleinen Rahmens. Ohne bekanntes
  Seitenverhältnis (vor dem ersten Bild) entscheidet wie bisher die Lage der Bühne (`selfPipSize`, `selfFit`).
- `tests/meeting_vectors.json` ist die eine Wahrheit, die iOS und Android unverändert und ohne Abweichungen einlesen:
  neu `choice` je Kachelfall, Fälle für Galerie mit zwei Kacheln, Sprecher bis zwei Personen (eigenes Bild schwebt),
  Bildschirm in der Galerie vorn, Kacheln ohne Video mit 5 s Nachlauf auch außerhalb der Galerie, Streifen 1439/1440 px
  und eigenes Bild hochkant/quer.
- Tests: `tests/meeting_logik.js` (ohne den Fix 6 rot), neu `tests/browser_meeting_eigenbild.js` (Kamera-Attrappe
  hochkant/quer, Desktop und Handy; Galerie mit zwei Kacheln, Bildschirm vorn).

### Behoben – Gruppenanrufe: Nachmelden der Fähigkeiten klingelt nicht mehr für einen gerade beendeten Anruf (Bugs-DB 2179)
- `ring_late` (aus `PUT /api/calls/caps`) las den Anrufzustand ohne Sperre; wurde der Anruf genau dazwischen beendet,
  klingelte das Gerät bis zum Ende der Klingeldauer für einen beendeten Anruf. Jetzt läuft `ring_late` nach dem Commit der Meldung in
  eigener Transaktion und sperrt je Anruf zuerst die Anrufzeile (Reihenfolge wie Beitreten/Annehmen: Anruf → Gerät,
  keine Verklemmung) und liest Zustand und `lead` neu.
- Tests: `tests/anrufe_nachmelden.py` 24/24 (neu: Meldung, während eine Transaktion den Anruf gesperrt hält – ohne und
  mit gleichzeitigem Ende; ohne den Fix 23/24: klingelt für den beendeten Anruf); `anrufe_klingeln` 40/40,
  `anrufe_raum` 84/84, `anrufe_hinzufuegen` 43/43, `browser_erneut_klingeln.js` 16/16.

### Behoben – Schreibmarke: ein zufällig gleiches Zeichen im ersetzten Text hält sie nicht mehr fest (Bugs-DB 2180)
- Ersetzte jemand das Wort mit der Schreibmarke („wo|rld“ → „there“), blieb sie an einem einzelnen gleichen Zeichen
  hängen („the|re“) statt am Ende der Änderung. `mapOffset` (`static/pages.js`, Tiptap über `mapInBlock`) nimmt einen
  Anker um die Marke erst ab drei gleichen Zeichen (links und rechts zusammen) – ein kürzeres Mittelstück nur, wenn es
  ganz erhalten ist. Mit „Gleichzeitig bearbeiten“ (Tiptap/Yjs) behielt der Server-Abgleich (`saga/collab_model.py`)
  ebenso das einzelne „r“; dort werden kurze gleiche Inseln zwischen zwei Ersetzungen jetzt mit ersetzt.
- Tests: neu `tests/schreibmarke_vektoren.js` (Node, 16/16; ohne den Fix 10/16), `tests/browser_editorjs_fremd.js` neuer
  Fall „ersetzt“: Editor.js mit und ohne `notes.live` 88/88, Tiptap ohne 85/85, mit 2× 85/85 (ohne den Fix alle vier im Fall 3/5;
  nur mit dem `mapOffset`-Teil Tiptap live 83/85).

### Behoben – Gleichzeitig bearbeiten: Konfliktblöcke beim Übernehmen eines alten Live-Zustands tragen den Urheber (Bugs-DB 2181)
- Wurden Live-Änderungen aus einem Zustand eines anderen Schemas übernommen und hatte sich die Seite seither geändert
  (drei Wege), stand am Konfliktblock kein Urheber, obwohl der letzte Live-Schreiber bekannt ist. Jetzt wie beim
  Übernehmen während einer Sitzung (gemeinsam `_conflict_by` in `saga/collab.py`).
- Tests: `tests/collab.py` 81/81 (neu: Altschema mit seither geändertem body; ohne den Fix 80/81, `by` fehlt); unverändert
  grün `editor_inline` 114/114, `crdt_modell` 526/526, `markenerhalt` 34/34, `merge` 95/95, `pm_vectors` 2391/2391,
  `synced_blocks` 52/52, `collab_sperre_grund` 13/13.

### Behoben – saga-media reicht die Query byte-gleich weiter: Föderation hinter saga-media mit neuerem Go (Bugs-DB 2182)
- Veröffentlichte Images (gebaut mit Go 1.24, go1.24.13) waren praktisch nicht betroffen – dort traf es nur Anfragen mit
  `;` oder ungültigem `%` in der Query. Der Fix schützt Builds mit neuerem Go (z. B. 1.27),
  bei denen Adressbuch und Chat-Verlauf verbundener Server hinter saga-media mit 401 ausblieben.
- saga-media (und der Rückweg des Knotens bei „Ein Port“) gibt Anfragen über `httputil.ReverseProxy` weiter, das die
  Query vorher neu kodiert (`cleanQueryParams`: sortiert, `;`-Teile und ungültige `%` fallen weg). In neueren
  Go-Versionen (geprüft: 1.27.4) geschieht das wegen `media/go.mod` `go 1.23` (implizit `urlmaxqueryparams=0`) bei
  jeder Query – signierte Abrufe mit mehreren Parametern (`/fed/v2/directory?since&cfg`, `/fed/v2/chat/msgs?ref&after`,
  Signatur über `@query`) scheiterten mit 401. Jetzt geht die Query byte-gleich weiter (`keepQuery` in
  `media/proxy.go`, auch `newNodeProxy`, `gjallarhorn/einport.go`); go.mod unverändert.
- Tests: neu `media/query_test.go` (Reihenfolge, doppelte Schlüssel, `;`, Prozent-Kodierung, leere Werte, auch mit
  `GODEBUG=urlmaxqueryparams`) und `TestEinportFrontKeepsQuery` (ohne den Fix rot); `tests/foederation2.py` und
  `foederation_chat.py` mit `FED_A_MEDIA=<saga-media>` (A hinter saga-media, prüft die ankommende Query) 117/117 bzw.
  157/157 (ohne den Fix mit Go 1.27: 113/117 bzw. 149/157, mit go1.24.13 grün); `browser_fed.js` 22/22 und
  `browser_fed_horn_dm.js` 14/14 hinter saga-media mit Knoten, 0× 401 (ohne den Fix 3× bzw. 4× 401).

### Geändert – Server-Log: abgebrochene Browser-Anfragen ohne Stacktrace
- Brach der Browser eine Anfrage ab, bevor die Antwort begann (z. B. Ereignis-Stream beim Seitenwechsel), schrieb
  der Server `RuntimeError: No response returned.` mit Stacktrace ins Log (`app.py`, `canonical_host`). Das bleibt jetzt
  leise; antwortet die App bei offener Verbindung nicht, bleibt es beim Fehler wie bisher. Test: neu
  `tests/abbruch_leise.py` 5/5 (mit `CANONICAL_REDIRECT=true` 6/6; ohne die Änderung 4/5).

### Behoben – Gleichzeitig bearbeiten: Konfliktblöcke behalten Zeitpunkt und Urheber (Bugs-DB 2176)
- Die Bereinigung (`clean_blocks`) ließ bei `hkconflict.at` nur Zahlen unter 10⁹ zu – heutige Unix-Zeitstempel
  (~1,8·10⁹) fielen weg. `at` hat jetzt eine eigene Prüfung (`_ts_ok`, 0 < at < 10¹¹); alle anderen Zahlen bleiben
  bei der strengen Grenze. Beim Übernehmen während einer Live-Sitzung (`collab.ingest`) trägt der Konfliktblock jetzt
  als Urheber, wer zuletzt live geschrieben hat (vorher leer).
- Tests: `tests/editor_inline.py` 114/114 (ohne den Fix 112/114), `tests/collab.py` 79/79 (77/79); unverändert grün
  `crdt_modell` 526/526, `merge` 95/95, `pm_vectors` 2391/2391, `synced_blocks` 52/52, `markenerhalt` 34/34,
  `collab_sperre_grund` 13/13.

### Behoben – Gruppenanrufe: ein gerade verbundenes Gerät klingelt auch, wenn es seine Fähigkeiten erst nach dem Start meldet (Bugs-DB 2174)
- Eingeladen wird nur, wer ein Gerät mit „multi“ (über den Knoten: „horn“/„horn_ring“) gemeldet hat; sonst steht die
  Einladung auf „braucht Saga 2.4“. Ein frisch verbundener Browser oder eine App meldet das erst Sekunden nach dem
  Laden – begann der Anruf dazwischen, klingelte es dort nie. Jetzt hebt die Meldung (`PUT /api/calls/caps`) eine
  solche Einladung auf „klingelt“, solange die Klingeldauer läuft, und es klingelt wie beim Start (`ring_late` in
  `saga/calls.py`, große Gruppen weiter still). Nur einmal je Einladung, echte Alt-Geräte (ohne „multi“) unverändert;
  Anrufe, die ein anderer Server führt, noch nicht.
- Tests: neu `tests/anrufe_nachmelden.py` 20/20 (ohne den Fix 10/18; Prüfung ergänzt Chat verlassen und fremd geführte Anrufe), `tests/browser_erneut_klingeln.js` hält die
  Meldung von C jetzt bis nach dem Anrufstart zurück 2× 16/16 (ohne den Fix: C klingelt nie); `anrufe_klingeln` 40/40,
  `anrufe_raum` 84/84, `anrufe_hinzufuegen` 43/43.

### Behoben – Schreibmarke springt nicht mehr ans Ende, wenn jemand ihren Absatz formatiert oder davor und dahinter ändert (Bugs-DB 2177)
- Ohne „Gleichzeitig bearbeiten“ kannten Tiptap (`mapInBlock`, `static/pm-editor.js`) und Editor.js (`mapOffset`,
  `static/pages.js`) nur einen zusammenhängenden geänderten Bereich je Block. Formatierte jemand das Wort mit der
  Schreibmarke (Tiptap), landete sie am Wortende; änderte jemand vor UND hinter ihr (beide Editoren), am Ende des
  Absatzes. Jetzt vergleichen beide den Klartext (Tiptap: Positionen ohne Marken, auch in Listen) und halten die Marke
  zwischen den Zeichen, die links und rechts von ihr gleich geblieben sind; Emoji/Ersatzzeichenpaare werden nicht geteilt.
- Tests: `tests/browser_editorjs_fremd.js` neue Fälle „formatiert“, „beidseits“, „gemischt“ (mit Emoji): Editor.js mit und
  ohne `notes.live` je 3× 83/83, Tiptap mit und ohne je 3× 80/80. Ohne den Fix: Editor.js 20/24 (beidseits, gemischt),
  Tiptap ohne `notes.live` 18/24 (alle drei); Tiptap live (Yjs) war schon richtig.

### Geändert – Tests: Testumgebung für LDAP/SSO, zwei verbundene Instanzen und Knoten mit Zertifikat (`tools/testumgebung/`)
- `umgebung.sh einrichten|lauf|stop` für die Testmaschine: jede Reihe in eigenem Netz-Namensraum mit eigener DB; LDAP-
  (StartTLS) und OIDC-Attrappe statt der Docker-Testbilder, zwei verbundene Instanzen für `tests/browser_fed*.js`,
  eingebauter Knoten mit Zertifikat einer Test-CA, alte Anruf-Clients für `tests/browser_screen2.js`. Damit laufen
  `sso_ldap`, `avatare`, `browser_fed`/`_chat`/`_share`/`_horn_dm`, `browser_horn_uebernahme`, `browser_anruf_umzug`,
  `browser_horn_pingpong` (über den Knoten) und `browser_screen2` auch ohne Docker/Testlabor.

### Behoben – Tiptap: Schreibmarke bleibt an ihrer Textstelle, wenn jemand davor im selben Absatz schreibt (Bugs-DB 2172)
- Ohne „Gleichzeitig bearbeiten“ (`notes.live` aus) übernimmt Tiptap fremde Änderungen blockweise. Kam fremder Text
  vor der Schreibmarke in denselben Absatz, blieb die Marke beim alten Abstand stehen – eigene Zeichen landeten
  versetzt („NeXu: Ende“ statt „Neu: EnXde“). Ursache: `applyBlocks` (`static/pm-editor.js`) setzte den Abstand
  unverändert; jetzt wandert er wie bei Editor.js (`mapOffset`) mit, über ProseMirrors `findDiffStart`/`findDiffEnd`
  (auch in Listen und mit Formatierung). Tests: `tests/browser_editorjs_fremd.js` mit Tiptap ohne `notes.live`
  3× 61/61 (vorher 58/61), mit dem Fall „mitte“ (Bugs-DB 2165) 3× 65/65; Editor.js unverändert 68/68. Der Hinweis
  der Reihe „Tiptap ohne `notes.live` = nur Vergleich“ entfällt.

### Behoben – Gleichzeitig bearbeiten: nach einem Konflikt mit einer fremden Änderung gehen keine Eingaben verloren (Bugs-DB 2173)
- Änderte eine App oder ein zweiter Tab (Speichern über die Schnittstelle) denselben Absatz, in dem gerade live
  getippt wurde, legte der Server wie gewohnt einen Konfliktblock an – schrieb ihn aber unbereinigt ins Live-Dokument
  (Konflikt-Stempel mit leerem Namen und Zeitpunkt). Danach lehnte er jede weitere Eingabe ab („sanitize“), die
  nächsten Zeichen gingen verloren, der Editor fiel auf Stufe 1 zurück, und der Live-Stand ließ sich nicht mehr
  speichern. Jetzt wird das Ergebnis vor dem Übernehmen wie beim Speichern bereinigt (`saga/collab.py`, `ingest`).
- Zweiter Teil: Beim Ersetzen von Text im Live-Dokument fügt der Server den neuen Text jetzt vor dem alten ein und
  löscht diesen danach (`saga/collab_model.py`). Vorher mischte sich gleichzeitiges Tippen je nach Kennung der
  Gegenstelle mitten in den fremden Text („Start fre|r fünf…|md“).
- Tests: `tests/collab.py` (neu: Konflikt beim Übernehmen, danach weiter live) 74/74 (ohne die Bereinigung 72/74, „sanitize“), `tests/crdt_modell.py` (neu:
  Ersetzen + gleichzeitiges Tippen für vier Kennungspaare, Titel) 525/525 (vorher 524/525), `tests/browser_editorjs_fremd.js` mit
  Tiptap und `notes.live` 3× 61/61 (vorher 60/61).
- Prüfung: Wird das Zusammengeführte durch den Konfliktblock zu groß zum Bereinigen (über 200 000 Zeichen), übernimmt
  der Server es unbereinigt wie bisher, statt auf den fremden Stand zurückzufallen – das hätte die noch nicht
  gespeicherte Live-Eingabe gelöscht. Tests: `tests/collab.py` (neu: große Tabelle, 77/77; ohne diese Änderung 76/77),
  `tests/crdt_modell.py` (neu: 400 Zufallspaare mit Mehrbyte-Zeichen, Marken und gleichzeitigem Tippen, 526/526).

### Behoben – Tiptap: Duplizieren (Strg/Cmd+D) kopiert keine Saga-Kennung mehr (Bugs-DB 2163)
- Die Kopie eines Blocks trug unter Tiptap die BookOrbit-Kennung `data.bo` mit – der Server hätte danach zwei
  Kapitel-Listen nachgezogen. `static/keys.js` lässt `data.bo` beim Duplizieren weg (auch in Toggle-Inhalten), für
  beide Editoren. Test: `tests/browser_liste_bo.js` prüft das jetzt auch mit Tiptap (vorher nur Hinweis) – Tiptap, Tiptap mit `notes.live` und Editor.js je 17/17.

### Behoben – Föderation: Ereignisse aus Werkzeug/CLI-Prozessen kommen sofort an statt nach ~46 s (Bugs-DB 2164)
- Ein Namenswechsel, eine Kontolöschung oder `fed_dir.refresh_local` aus einem kurzlebigen Prozess (Werkzeug, CLI)
  erreichte die andere Instanz erst nach rund 46 s. Ursache: Die Express-Zustellung lief nach dem Ende des Hauptthreads;
  dann nimmt `concurrent.futures` keine Aufträge mehr an, die DNS-Auflösung in `saga/netguard.py` scheiterte mit
  „cannot schedule new futures after interpreter shutdown“, und die schon gesperrte Ausgangskorb-Zeile blieb
  3·`FED_EXPRESS_TIMEOUT`+30 s gesperrt, bis der Arbeiter des Servers sie zustellte. Jetzt löst netguard in diesem Fall in
  einem eigenen Thread mit demselben Zeitlimit auf (das Ereignis geht noch im Werkzeug-Prozess raus), und scheitert die
  Express-Zustellung an einem Fehler bei uns, gibt `_express_one` die Zeile sofort frei (kein Fehlversuch) – der Arbeiter
  stellt dann beim nächsten Durchlauf zu, die Gegenseite verwirft eine Wiederholung über die Ereignis-Kennung.
  Der Server-Prozess ist unverändert. Tests: `tests/foederation.py` (neu: Ausgangskorb direkt nach dem Werkzeug-Prozess
  leer; erzwungener Fehlschlag → Zeile frei, genau einmal angekommen), `tests/foederation2.py`,
  `tests/dns_zeitlimit.py` (Rückfall-Thread mit Zeitlimit und gleicher Adressprüfung, Weg ohne Threads, echtes
  Interpreter-Ende im Kindprozess).

### Behoben – BookOrbit verbinden: Ziel, das nach der Antwort sofort zurücksetzt, ergab 500 statt 400 (Bugs-DB 2166)
- Beim Prüfen der tatsächlichen Verbindungs-IP (`saga/bookorbit.py`, `get_extra_info("server_addr")`) warf
  `getpeername` `OSError ENOTCONN`, wenn die Gegenseite schon zurückgesetzt hatte (Wettlauf, z. B. bei einer Weiterleitung,
  deren Anfragekörper das Ziel nicht liest). Jetzt gilt das wie ein Verbindungsfehler („nicht erreichbar“, 400).
  Tests: `tests/bookorbit.py` erzwingt `ENOTCONN` und lässt ein Fake-Ziel, das nach der Antwort zurücksetzt, 40× direkt
  und 3× über `POST /api/bookorbit/connect` laufen; `pg_dump` wird über `PATH` gesucht (auch `tests/import_trilium.py`).

### Geändert – Editor.js: Test „fremde Änderung im selben Absatz“ geschärft (Bugs-DB 2165)
- Der Suite-Fund „eigene Zeichen landen um den fremden Text versetzt“ betraf nicht Editor.js: Der Suite-Runner startet
  Browser-Reihen mit `SAGA_EDITOR=tiptap`, `tests/browser_editorjs_fremd.js` lief dort als Tiptap-Gegenprobe ohne
  `notes.live` – deren rote Fälle („gleich“, „ruhend“) sind dort bekannt. Mit Editor.js ist die Reihe grün (Admin
  `editor.engine` `choice` und `editorjs`, `notes.live` an und aus). Neu in der Reihe: Fall „mitte“ (Schreibmarke mitten
  im Absatz, fremder Text davor – Weitertippen muss an derselben Textstelle landen); bei Tiptap ohne `notes.live` meldet
  die Reihe selbst, dass sie nur als Vergleich läuft.

### Behoben – Editor.js: BookOrbit-Kapitel-Liste wird nach dem Bearbeiten weiter nachgezogen (Bugs-DB 2162)
- Mit Editor.js verlor die Kapitel-Liste der Buchseite (aus BookOrbit übernommen) beim ersten Speichern ihre
  Saga-Kennung (`data.bo`) – „Aus BookOrbit aktualisieren“ zählte neue Markierungen danach nicht mehr in der Liste
  (blieb z. B. bei „1 Markierung“). Ursache: Das Merken fremder Blockfelder beim Speichern (`static/pages.js`,
  `keepExtras`) kannte die Liste nicht. Tiptap war nicht betroffen. Tests: `tests/browser_bookorbit_seiten.js` mit
  Editor.js 28/28 (vorher 26/28); `tests/browser_widgets2.js` sucht die Kompakt-Ansicht der Diagramme jetzt bis 770 px
  (mit Editor.js bleiben 4 Spalten in der Textspalte und werden erst dort schmal genug, vorher 28/29). Neu: `tests/browser_liste_bo.js` (Listen mit/ohne `data.bo` speichern, duplizieren,
  neu laden – ohne BookOrbit).

### Behoben – Gruppenanrufe: „Erneut klingeln“ bei vollem Anruf (Bugs-DB 2154)
- `POST /api/calls/{id}/invite` ließ auch bei vollem Anruf klingeln – wer annahm, konnte dann nicht beitreten. Das Web
  sperrt den Knopf schon, die Apps nicht. Jetzt lehnt der Server selbst ab: `409 {error, full: true, seats}` wie
  `POST /add`, mit derselben Zählung wie beim Beitreten (jedes Gerät zählt, auch ein Begleitgerät zum Teilen) und dem
  übersetzten „voll“-Text, den die Apps anzeigen. Auch der führende Server lässt bei Aufträgen anderer Server dann niemanden
  klingeln. „Hierher übernehmen“ geht bei vollem Anruf weiter. Tests: `tests/anrufe_hinzufuegen.py`, `tests/anrufe_raum.py`.

### Geändert – Anrufe: Bildschirm eines anderen eigenen Geräts immer als Präsentation (Bugs-DB 2154, 2160)
- Teilte man über das Begleitgerät den Bildschirm, sah man ihn am eigenen Hauptgerät ohne Knoten nicht (über den Knoten
  schon): die Meeting-Ansicht warf alle Bildschirme der eigenen Person weg. Jetzt gilt eine Regel für alle (§4.2): der
  Bildschirm eines **anderen** eigenen Geräts erscheint als Bildschirmkachel mit Gerätename (Präsentation) – **in beiden
  Richtungen** (Begleitgerät teilt → Hauptgerät zeigt ihn, Hauptgerät teilt → Begleitgerät zeigt ihn), im Mesh wie über
  den Knoten. Unverändert: den Bildschirm dieses Geräts zeigt es nie, eigene Begleitgeräte bekommen keine Personenkachel,
  das eigene Hauptgerät erscheint auf dem Begleitgerät nicht als Person. Die Web-Option `ownScreens` entfällt.
- Gemeinsame Testvektoren `tests/meeting_vectors.json` (für iOS und Android zu übernehmen): Fall „§4.2 auf dem eigenen
  Hauptgeraet …“ geändert, neu „§4.2 Gegenrichtung auf dem Begleitgeraet …“ und zwei Fälle „§4.2 eigene Freigabe …“.
  Tests: `tests/meeting_logik.js`, `tests/browser_meeting.js` (Mesh und Knoten, beide Richtungen).

### Behoben – Gruppenanrufe über den Knoten: sehr enge Leitung – Ton geht vor Bild, gedämpftes Pendeln (Bug 2159)
- Nebenwirkung von 2152: Trug die Leitung den Sprecher, aber nicht zusätzlich die Mindestbilder der Kacheln (rund
  260–480 kbit/s), kam eine Kachel alle paar Sekunden aus der Pause zurück, löste Stau und ein Schlüsselbild aus und
  pausierte wieder; der Sprecher lief dabei meist mit halber Bildrate.
- Jetzt (UDP): Scheitert eine Rückkehr (Stau mit Überlast laut GCC binnen 1,5 s), nimmt der Platz, der zurückkam,
  zuerst zurück, und der nächste Versuch wartet doppelt so lange (2 s bis 30 s; wieder 2 s, wenn eine Rückkehr 30 s
  hält). Der Sprecher bekommt seine volle Form vor dem Mindestbild der Kacheln.
- **Ton geht vor Bild:** Staut die Leitung (GCC meldet anhaltend Überlast oder die Umlaufzeit liegt 100 ms über ihrem
  Boden), nimmt der Knoten je Sekunde eine Stufe zurück – erst Kacheln, zuletzt den Sprecher ins Mindestbild –, bis
  die Schlange abgebaut ist; zurück erst nach 4 s ohne Stau, mit Aufschub.
- Nach einem Stau sperrt der Knoten 60 s lang nur Schritte nach der Schätzung; höher geht es mit bestandener Probe.
  Steigt die Grund-Umlaufzeit ohne eigene Schlange (anderer Netzweg), erkennt der Knoten das nach zwei Schritten zurück
  und gibt die Stufen frei – aber nur, wenn die Umlaufzeit auch von ihrer Spitze im Stau nicht fällt (sonst hielte er
  den Abbau der eigenen Schlange für einen Netzwechsel). Eine einzelne verspätete Antwort ist kein Stau; die Dämpfung
  gilt je Leitung, nicht je Sprecher; bis zum ersten Empfängerbericht geht zu Anrufbeginn nichts nach oben (der Browser
  wich bei 400 kbit/s sonst gelegentlich auf TCP aus). Stau nimmt erst alle Kacheln ins Mindestbild, bevor eine pausiert.
- Container (Reihe `tests/anrufe_rang345.py --eng`, 4er, eine Person eng, n = 3, Median vorher → jetzt):
  400 kbit/s Ton verdeckt 1,6 → 0,6 %, RTT 94 → 93 ms (Spanne vorher bis 406 ms, jetzt ≤ 94 ms), Sprecher 12 → 17 fps;
  die Kacheln bleiben dort meist pausiert – die Leitung trägt Ton und Sprecher, mehr nicht. 600 kbit/s Kacheln an
  81 → 84 %, Wechsel an/aus je Kachel 4 → 4 je Minute (Läufe streuen, Ausreißer 52 % in 1 von 8), längste Pause
  9 → 6 s, Ton verdeckt 0,6 → 0 %. Grund-Umlaufzeit 40 → 200 ms bei 2 Mbit/s, 1 Mbit/s und frei unverändert (20 fps,
  Kacheln an). Reihe: neue Fälle `r4d-4-400k`, `r4d-4-600k`, Auswertung `--eng`, `R345_NS` (eigene Namensräume).

### Behoben – Gruppenanrufe über den Knoten: enge Leitung ohne lange Bildpausen (Bug 2152)
- Bei einer Person mit enger Leitung (Labor: 1 Mbit/s im 4er) kamen einzelne Bilder 15–83 s lang gar nicht an, obwohl die
  Leitung nichts verwarf. Ursache (Spur des Knotens, `HORN_SPUR`): Fiel das GCC-Ziel, pausierte der Knoten eine Kachel; in
  der Sperrzeit danach (bis 30 s) wuchs die Schätzung nicht über die Rate ohne die Kachel, auch wenn das Ziel längst wieder
  darüber lag, und der Sprecher ging vorher auf eine höhere Schicht.
- Jetzt (UDP): **Mindestbild statt Pause** – vor dem Pausieren läuft eine Kachel (zuletzt auch der Sprecher) auf der
  untersten Schicht mit halber Bildrate; pausiert wird erst, wenn auch das nicht ins GCC-Ziel passt. Eine pausierte Kachel
  kommt nach 2 s als Mindestbild zurück, sobald das Ziel es trägt – auch in der Sperrzeit und vor dem nächsten Schritt des
  Sprechers nach oben; die Sperrzeit hält nur noch höhere Schichten zurück. TCP und 1:1 unverändert.
- Messung im Container (Reihe `tests/anrufe_rang345.py`, 4er über den Knoten, eine Person mit 1 Mbit/s): längste
  Bildpause bei ihr vorher 10 s (5–19 s, n = 5), Pausenzeit 18 s/min; jetzt 0 s (n = 5, auch mit nur diesem Fix, n = 3).
  Mit 2 Mbit/s vorher 22 s (4–31 s, n = 3), jetzt 0 s (n = 3). Tests: `internal/sfu/mindestbild_test.go`. Neu zur Diagnose: `HORN_SPUR=1` (NODE.md, Testen).

### Behoben – Gruppenanrufe über den Knoten: ruhiges Bild bei der Anrufenden (Bug 2153)
- Die Anrufende (wer zuerst spricht und Hauptsprecherin bleibt) sah im 4er 17–19 Schichtwechsel je Minute, mit nur einer
  Schicht 14 statt 20 fps und viele Einfrierer – die anderen nicht. Ursache: Für sie selbst gab es keinen „vorigen“
  Hauptsprecher, ihr Sprecherplatz nahm deshalb jeden Takt den zuletzt Sprechenden; sprechen mehrere, wechselten
  Sprecherplatz und Kacheln alle paar Sekunden den Besitzer (jedes Mal Schlüsselbild, Beginn auf der kleinsten Schicht).
- Jetzt behält der Platz bei der Hauptsprecherin seinen Besitzer, bis jemand anderes deutlich (Regel des Hauptsprechers)
  spricht. Ohne Hauptsprecher bleibt es beim zuletzt Sprechenden. Messung im Container (4er über den Knoten, freie
  Leitung): Anrufende vorher 13 fps (13–16) und 17 Einfrierer/min (13–18), n = 3; jetzt 20 fps und 0 Einfrierer (n = 3),
  die anderen unverändert 20 fps.
  Tests: `internal/sfu/sprecher_test.go`.

### Behoben – Web-Anrufe über den Knoten: Netzwechsel (WLAN ↔ LTE) schneller überbrückt (Bug 2157)
- Nach einem Netzwechsel mit neuer Adresse dauerte es im Labor je Wechsel rund 10 s, bis die Bilder wieder frisch waren.
  Ursache: Der Wiederaufbau scheiterte zuerst am noch fehlenden Netz des Geräts und wartete dann nach dem Backoff 1/2/4 s.
- Jetzt: Scheitert ein Versuch schon am Netz (keine Antwort, kein Status), kommt der nächste nach höchstens 1 s, ohne die
  Backoff-Stufe zu erhöhen; meldet der Browser das Netz zurück (`online`, Netzwechsel), sofort. 2-min-Frist und
  Rückfall unverändert. Messung im Container (1:1 über den Knoten, Adresse des Geräts gewechselt, Fälle
  `r3-adresswechsel`/`-lang`): bis alle Bilder wieder frisch sind vorher 3,2 s (1,3–3,7 s, n = 9 Wechsel), jetzt 1,6 s
  (1,3–2,0 s); Leitung 4 s weg: vorher 4,7 s (0,8–5,8 s), jetzt 1,7 s (1,1–2,8 s).
  Tests: `tests/horn_logik.js`. Apps unverändert (eigene Wiederaufbau-Logik).

### Neu – Saga-Siegel als Seitensymbole (Bugs-DB 2156)
- Saga bringt 36 Siegel-Motive in drei Farben (Weinrot, Smaragd, Elfenbein) als Seitensymbole mit – wie die
  Titelbild-Galerie auf jedem Server gleich. Im Web unter den Emoji im Symbol-Menü: Farbwahl, Suche nach Namen (fünf
  Sprachen), Raster mit Tastatur (Pfeile, Pos1/Ende); gilt für Seiten, Datenbanken und Datenbank-Zeilen. Angezeigt überall,
  wo eigene Bild-Symbole erscheinen (Seitenkopf, Baum, Unterseiten-Block, Datenbank-Zeilen, Kalender, Startseite,
  veröffentlichte Seiten).
- Wert `/siegel/<farbe>/<motiv>.svg` in `icon` (Web-API, `/api/v1`, MCP); unbekannte Siegel → 400. Öffentlich ausgeliefert
  als SVG, mit `?w=` als PNG 64/128/256 px für die Apps (`docs/APP-API.md` „Saga-Siegel“), `GET /api/siegel`,
  Feature `siegel1`. Föderation: Fähigkeit `siegel1`; Eigentümer ohne sie → 409 statt eines abgeschnittenen Symbols.
- Dateien und Herkunft: `static/siegel/` (README), Pflege mit `tools/siegel.py`. Tests: `tests/saga_siegel.py`,
  `tests/browser_siegel.js`, `tests/foederation_siegel.py`.

### Geändert – Gruppen zu dritt und zu viert über den Knoten (Grundsatz Y, L1)
- Mit Gjallarhorn an und „Alle Anrufe über Knoten“ (ab Werk an) laufen jetzt **alle** Gruppenanrufe über einen Knoten,
  auch mit 3 und 4 Mitgliedern. Direkt zwischen den Geräten (Mesh) nur noch als Rückfall wie beim 1:1: kein Knoten
  bereit, Gerät ohne Knoten-Fähigkeit, anderer Server ohne Knoten. Bisher liefen 3er- und 4er-Gruppen ab Werk direkt.
- **Mitglied mit älterer App:** Hat in einer Gruppe bis 4 Mitglieder jemand nur Geräte ohne Anrufe über Knoten (aktive
  der letzten 30 Tage, wie beim 1:1), läuft der Anruf direkt – mit Hinweis, wer die ältere Version hat. So klingelt es
  bei dieser Person und sie kann beitreten. Größere Gruppen bleiben am Knoten, die Person sieht „braucht Saga 2.5“.
- „Über Knoten ab“ (`calls.horn_from`) gilt nur noch, wenn „Alle Anrufe über Knoten“ aus ist. Ohne Gjallarhorn bleibt
  alles direkt bis zur Grenze von 4 Geräten mit Video. Admin-Hilfetexte und `docs/APP-API.md` nachgezogen.
- Test: `tests/anrufe_y_gruppe.py`, `tests/anrufe_horn_knoten.py` (kleine Gruppe nur noch mit `horn_all` aus direkt).

### Verbessert – Volle Anrufe verständlich melden (Rang 4)
- **Ein Text für „voll“:** Beitritt, Leiste „Anruf läuft“ und Schnittstelle (409 `full`) sagen jetzt dasselbe wie
  „Person hinzufügen“: alle Plätze belegt, jedes Gerät zählt – auch ein zweites zum Teilen –, erst nach einem Auflegen
  kommt jemand dazu. Bisher stand dort nur „Der Anruf ist voll (höchstens 4 Geräte).“
- **Zweites eigenes Gerät:** Die Leiste sagt, dass ein weiteres eigenes Gerät (z. B. zum Teilen) erst nach einem Auflegen
  dazukommt und „Hierher übernehmen“ trotzdem geht.
- **Erneut klingeln** ist bei vollem Anruf gesperrt (mit Grund). Vorher klingelte es, und die Person konnte nicht beitreten.
- **Ohne Gjallarhorn** (ab Werk): Beginnt jemand einen Gruppenanruf in einem Chat mit mehr Mitgliedern als Plätzen, kommt
  ein Hinweis auf die Grenze. Bisher kam „voll“ erst, wenn die fünfte Person beitreten wollte.
- **Bildschirm teilen direkt nach dem Beitritt:** Steht die Verbindung noch nicht, kommt ein Hinweis, statt dass der
  Knopf still nichts tut.
- Tests: `tests/anrufe_rang345.py` (Messreihe Rang 3–5 mit enger Leitung je Gerät über `gjallarhorn/e2e/nsleitung`,
  `--check` prüft die Texte bei vollem Anruf über Knoten und direkt).

### Neu – Unterseiten erscheinen in der Elternseite (wie Notion, Bug 2151)
- Entsteht unter einer Seite eine neue Unterseite, hängt Saga am Ende der Elternseite einen Verweis darauf an
  (derselbe Seitenverweis wie „Verweis“/`[[`, beide Editoren zeigen Symbol und aktuellen Titel). Gilt für alle Wege:
  Seitenbaum „+“ und Menü „Neue Unterseite“, Vorlagen (eingebaute, eigene, Galerie – nur die oberste neue Seite),
  Duplizieren (die Kopie steht direkt hinter dem Verweis auf das Original), Import mit Zielseite (oberste importierte
  Seiten), API v1/MCP `create_page`, Apps (`POST /api/notes`) und Seiten anderer Saga-Server.
- Wird eine unbenannt angelegte Unterseite benannt, zieht ihr erster Titel den gespeicherten Verweistext einmal nach
  („Symbol Titel“, in den ersten 10 Minuten nach dem Anlegen und nur, solange der Absatz unverändert ist) – so stimmen
  auch Veröffentlichen, Export und Suche. Spätere Umbenennungen ändern ihn nicht; Editoren und Apps zeigen ohnehin den
  aktuellen Titel.
- Ältere Apps (iOS, Android, Linux bis 2.5-rc), die bei „/Seite“ bzw. „/Datenbank“ den Verweis oder Datenbank-Block
  selbst einfügen, bekommen keinen doppelten Eintrag: beim Speichern der Elternseite fällt der automatische Absatz weg
  (nur bei einem eigenen Verweis-Absatz bzw. Datenbank-Block, nicht bei einer Erwähnung im Fließtext; im Live-Modus der
  Linux-App bleibt es vorerst bei zwei Verweisen).
- Verschieben in eine andere Seite nimmt den Verweis mit: neu am Ende der Zielseite, in der alten Elternseite fällt nur
  der automatisch gesetzte Verweis-Absatz weg (von Hand gesetzte Verweise und Verweise im Fließtext bleiben).
- Nicht bei Datenbanken (Zeilen bleiben Zeilen), gesperrten, archivierten Seiten und Text-Notizen, nicht für Vorlagen,
  nicht doppelt (steht die Seite schon verlinkt oder eingebettet, passiert nichts). Hat die Elternseite einen
  Unterseiten-Block, kommt kein Verweis dazu – die Seite erscheint dort ohnehin (auch beim Verschieben hinein). Wo der
  Verweis ohnehin an der Schreibmarke entsteht („Neue Seite“ aus der Verweis-Auswahl, neue eingebettete Datenbank),
  bleibt es beim bisherigen Verhalten. BookOrbit-Seiten führen ihre Listen weiter selbst.
- Offene Editoren der Elternseite bekommen den Verweis sofort (Stufe 1 führt mit ungespeicherten Eingaben zusammen,
  live über den Live-Raum); nichts wird überschrieben. Apps/API: `"link": false` schaltet es je Anfrage ab
  (`docs/APP-API.md`).

### Behoben – Editor.js: Tippen, während ein anderer Tab dieselbe Seite ändert (Bug 2155)
- Kam eine fremde Änderung an (anderer Tab/anderes Gerät, auch der automatische Unterseiten-Verweis samt nachgezogenem
  Titel), zeichnete Editor.js bei neuen oder entfernten Blöcken die ganze Seite neu: weitere Eingabe ging verloren, der
  Fokus war weg. Bei mehrfachen Änderungen konnte Getipptes durch den Serverstand ersetzt werden.
- Jetzt werden fremde Blöcke einzeln eingefügt, entfernt, verschoben oder ersetzt – ohne Neuzeichnen. Blöcke mit eigener,
  noch nicht gespeicherter Eingabe bleiben stehen und gehen mit ihrer Basis (`bases`) beim nächsten Speichern an den
  Server, der wie bisher zusammenführt (Überschneidung → Konfliktblock). Schreibmarke und Lage bleiben; ändert die
  fremde Fassung den Block mit der Schreibmarke, rückt sie mit. Kein „Neu laden“-Hinweis mehr bei schnell
  aufeinanderfolgenden Änderungen. Tiptap unverändert. Neue Browser-Reihe `tests/browser_editorjs_fremd.js`.
- Getipptes, während eine fremde Änderung eingearbeitet wird, gilt nicht mehr als „schon gespeichert“ (ging sonst ohne
  weitere Eingabe verloren); Verlassen der Seite in diesem Moment fragt nach.

### Behoben – kleine Reste Server/Web (Prüfungen 17./18.11.)
- **Knoten-Steuerkanal:** Verbindet ein Knoten neu, während seine alte Steuerverbindung noch abgebaut wird, steht er
  nicht mehr kurz als „getrennt“ im Register (bis zur nächsten Lastmeldung). Jede Anmeldung zieht eine Generation; der
  Abbau einer älteren Verbindung schreibt nichts mehr.
- **Anruf-Diagnose `ho-fail` (Web):** Auch „Hierher übernehmen“ vom Begleitgerät aufs Hauptgerät (Frist bzw.
  Beförderung gescheitert) und eine Verbindung, die während der Übernahme abbricht, stehen jetzt mit Zustand je
  Verbindung in der Diagnose (Präfix `take-to`, `take-promo`, `drop`) – bisher nur ein Hinweis auf dem Bildschirm.
- **Sprechring über den Knoten (Web):** Ob der Knoten den Pegel liefert, merkt sich der Browser jetzt je Verbindung bzw.
  Leitung statt für den ganzen Anruf. Nach einem Wechsel auf einen Knoten ohne Pegel steht der Ring wieder am
  Sprecherplatz des Knotens, statt ganz zu fehlen.
- **Titelbild-Galerie:** Die Herkunftsangabe der Saga-KI-Bilder („KI-generiert für Saga“) kommt in der Sprache des Kontos
  (`GET /api/covers`, alle fünf Sprachen); die Angabe der Met-Bilder bleibt, wie sie ist.
- Doku: Galerie mit 122 Bildern in 12 Gruppen (22 Met, 100 KI), `source` je Bild (APP-API, Anleitung).

### Behoben – Seiten-Sperre und Live-Abgleich im Browser (Feldfehler)
- **Sperre kommt an:** Sperrt ein anderes Gerät oder ein anderer Tab die offene Seite, zeigt der Browser jetzt sofort das
  Schloss und schützt Titel und Inhalt. Bisher blieb der Titel bearbeitbar und jedes Speichern endete mit „Nicht
  gespeichert: Seite ist gesperrt“, ohne dass die Seite gesperrt aussah.
- **Abgelehntes Speichern (423):** Kam die Sperre trotzdem nicht an, zeigt der Browser beim ersten abgelehnten Speichern
  die Sperre mit Hinweis. Der getippte Titel bzw. Inhalt bleibt vorgemerkt und wird nach dem Entsperren (Klick aufs
  Schloss) gespeichert, statt still verloren zu gehen.
- **Peek (Eintrag einer Datenbank im Seitenfenster):** Änderungen anderer Geräte an Titelbild, Symbol, Eigenschaften,
  Sperre und Titel kommen jetzt auch im Peek an. Der Rahmen meldet seine Seite als offen, das Hauptfenster reicht die
  Ereignisse weiter. Bisher bekam der Peek nur Inhaltsänderungen über die Live-Bearbeitung.
- Server: Sperren/Entsperren einer Seite steht mit Seiten-ID und Herkunft (Web/App/API) im Protokoll, ohne Inhalte.
- **Live-Bearbeitung: verpasste Sperre verwirft nichts mehr** (Bug 2123): Mit „Gleichzeitig bearbeiten“ (notes.live) zeigt
  der Browser beim ersten abgelehnten Tippen auf einer anderswo gesperrten Seite das Schloss und den Hinweis; der getippte
  Inhalt bleibt stehen, ist vorgemerkt und geht nach dem Entsperren mit (wie beim Titel). Bisher baute der Editor den
  Server-Stand neu auf und die Eingabe war weg. Sind dagegen die Rechte entzogen, merkt der Browser nichts vor und sagt
  „nur noch lesen“. Der Server nennt dafür im `reject` den Grund (`why`: `locked` | `role`, `docs/APP-API-COLLAB.md`).
- **Titelbild eines Datenbank-Eintrags kommt live an** (Bug 2122): Ändert ein anderes Gerät oder eine andere Person das
  Titelbild (oder seine Position) eines Eintrags, zeigen Galerie-Ansichten der Datenbank das neue Kartenbild ohne Neuladen –
  auch bei Freigabe „Lesen“ (Person oder Gruppe). Eingebettete Datenbank-Blöcke auf anderen Seiten laden jetzt im Browser
  bei jeder Eintragsänderung live nach (Ereignis `db.rows`, bisher nur in den Apps), ebenso Widgets mit dieser Datenbank
  als Quelle.
- **Gesperrte Seite schützt auch Titelbild, Symbol und Tags** (Bug 2124): Der Server lehnt Änderungen an `cover`,
  `cover_pos`, `icon` und `tags` auf gesperrten Seiten jetzt wie Titel und Inhalt mit 423 ab – auch über Apps, `/api/v1`
  und MCP. Bisher sperrte nur das Web diese Felder (per Oberfläche). Eigenschaften von Datenbank-Einträgen, Entsperren,
  Anheften, Verschieben, Archivieren und Kommentare bleiben möglich. Im Web ist das Entfernen eines Tags auf gesperrten
  Seiten jetzt ebenfalls ausgeblendet (`docs/APP-API.md`, „Gesperrte Seiten“).

### Behoben – Gruppenanrufe über den Knoten: Restpunkte
- **Steuerkanal:** Bricht ein Knoten die Verbindung gleich nach seiner Anmeldung ab (vor oder während `welcome`), endet
  das jetzt wie jede andere Trennung (Knoten getrennt, kein hängender Eintrag) statt mit einem Serverfehler im Log. Test
  `tests/horn_ctl_abbruch.py`.
- **Sprechring im Browser auf dem Rahmen-Weg (B2):** Der Browser wertet jetzt den Pegel in Byte 3 der Ton-Rahmen aus
  (Absender per CSRC des Rahmens). Bisher las er den Pegel der lokalen Attrappen-Schleife (stiller Ton): der Ring ging nie
  an, und auch der Rückfall auf den Sprecherplatz des Knotens griff nicht. Der Knoten sagt den Pegel mit `level: true` in
  der `ok`-Antwort zu; ohne das Zeichen (ältere Knoten senden in Byte 3 eine 0) bleibt es beim Sprecherplatz. Test
  `tests/b2_frames.py` (A und B sprechen abwechselnd, dann beide leise).
- **Sprechring beim Umhängen eines Tonplatzes:** Der Pegel eines Tonplatzes zählt jetzt für den Absender laut CSRC der
  zuletzt gespielten Rahmen, nicht laut Platzbelegung – sonst leuchtete kurz der neue Besitzer mit dem Ton des alten.
- **Doku Titelbild-Galerie (`docs/APP-API.md`):** 122 Bilder (22 Kunstwerke der Met, 100 KI-Bilder der Saga-Elfe in
  8 Gruppen), Felder von `GET /api/covers` als Tabelle (`source`/`source_url` je Bild, leer = kein Link). Ungenutztes
  `covers.info()` entfernt.

### Anrufe – Diagnose: woran eine Übernahme scheitert
- **„Hierher übernehmen“ im direkten Anruf:** Kommt eine Verbindung nicht innerhalb der Frist zustande, meldet die
  Anruf-Diagnose (calldiag) jetzt je Verbindung den Zustand (`ho-fail`: Antwort gesetzt, Signal-/ICE-/DTLS-Zustand,
  Kandidaten je Typ eigene/erhaltene, Weg) – ohne Adressen. Hintergrund: Feldfall mit Gegenüber auf einem anderen Server,
  bei dem der Signalweg vollständig lief, die Verbindung zum Gegenüber aber nie stand.
- Neue Testreihe `tests/foederation_uebergabe_p2p.py` (Browser über zwei Server: Übernahme über die Leiste; Gegenprobe
  ohne Verbindung zum Gegenüber).

### Behoben – Gruppenanrufe über den Knoten: Sprechring auch für Personen ohne Bild
- Der Knoten (gjallarhorn) reicht den Pegel der Sprechenden (RTP-Kopferweiterung `ssrc-audio-level`) jetzt an jeden
  Empfänger weiter – mit der ID, die dessen Verbindung ausgehandelt hat. Bisher fiel er beim Weiterleiten weg; der
  Browser kannte dann nur den Sprecher-Bildplatz des Knotens, und der Sprechring blieb bei Personen ohne Kamera leer
  (bzw. leuchtete bei der zuletzt sprechenden Person mit Bild). Gilt für UDP, ICE-TCP, TURN-TLS, den Medien-Tunnel und
  über die Kaskade; der Rahmen-Weg (B2) trägt den Pegel abwärts im Byte 3 des Ton-Rahmens (wie im Vertrag). iOS liest ihn
  ebenso (`RTCRtpReceiver.sources`). Kosten: +4 Byte je Tonpaket auf UDP, +8 auf TCP-Wegen, rund 10 ns je Paket und
  Empfänger. Test `tests/browser_horn_pegel.js` (aus `anrufe_horn_knoten`).

### Neu – Titelbild-Galerie: 100 Bilder der Saga-Elfe
- **Acht neue Gruppen** nach den Kunstwerken: Saga · Stube, Schreibstube, Garten & Küche, Natur, Winter & Nordlicht,
  Kriegerin, Magie, Gefährten (KI-generiert, 1600 px, IDs `saga-*`). Sie stehen in „Galerie …“ zur Auswahl und kommen
  wie alle sichtbaren Bilder für das Zufallsbild neuer Seiten in Frage (empfohlene Position je Bild, damit das Gesicht im
  Streifen bleibt). Ausblenden einzeln unter Admin → Titelbilder.
- `covers.json` kennt `source` jetzt auch je Bild (vor der Angabe für die ganze Datei); „Über dieses Bild“ zeigt bei den
  Saga-Bildern „KI-generiert für Saga“ ohne Link. Hinweis unter der Galerie und im Admin-Bereich angepasst (5 Sprachen).

### Geändert – Anrufe: Person eines anderen Servers im Seiten-Chat hinzufügen – Hinweis und „Nicht dabei“
- Holt man im Seiten-Chat eine Person eines anderen Servers in den laufenden Anruf, kommt sie erst dazu, wenn ihr Server
  die Freigabe bestätigt hat – geklingelt wird dann **nicht von selbst**. Der Hinweis sagt das jetzt („… danach unter
  „Nicht dabei“ klingeln lassen.“), und „Nicht dabei“ zeigt sie, sobald sie Mitglied ist (neu: `call.invites` auch beim
  Abgleich der Mitglieder). Vertrag in `docs/APP-API.md` berichtigt (Prüfer pruef-add F3).

### Behoben – Anrufe: „Person hinzufügen“ meldet zu viele neue Personen auf einmal
- `POST /api/calls/{id}/add` nimmt je Anfrage höchstens 10 neue Mitglieder; weitere wurden bisher stillschweigend
  weggelassen. Jetzt kommen sie in `failed` mit `kind` `max` und dem Hinweis „Höchstens 10 neue Personen auf einmal – die
  übrigen bitte noch einmal hinzufügen.“ zurück (Prüfer pruef-add F5). Die Föderations-Reihe dazu legt ihren
  Server-Zustand unter `STATE_DIR` statt in einem festen Ordner ab.

### Behoben – Web-Anrufe über Gjallarhorn: Wiederaufbau kurz nach dem Beitritt verliert UDP nicht mehr
- Begann ein Wiederaufbau bzw. Wechsel innerhalb der ersten 0,8 s (UDP-Probe des schnellen Beitritts lief noch), nahm
  der Browser deren Ergebnis auch für einen anderen Knoten: UDP wurde dort sofort aufgegeben (gleich TCP) bzw. auf die
  fremde Probe gewartet. Die Probe gilt jetzt nur für ihren Knoten; ein Wiederaufbau misst selbst (Prüfer pruef-yg F2).

### Geändert – Anrufe: Grundsatz Y – Geräteregel „30 Tage + Linux-Fähigkeit“
- **Nur aktive Geräte zählen:** Ob ein 1:1 über den Knoten läuft, hängt nur noch an Chat-Geräten des Gegenübers mit
  einem Lebenszeichen in den **letzten 30 Tagen** (wie bei der Chat-Umstellung auf Stufe 3). Ein lange nicht benutztes
  altes Handy zwingt den Anruf nicht mehr auf direkt. Klingelt es dort trotzdem und jemand nimmt mit einer alten App an,
  scheitert das sauber („braucht Saga 2.5“), die anderen Geräte klingeln weiter. App-Start (`GET /api/chat/me?device=`) und
  `PUT /api/calls/caps` zählen jetzt auch als Lebenszeichen. Hat das Gegenüber nur lange nicht benutzte Geräte, zählen
  diese (sonst klingelte dort nichts).
- **Linux-App zählt als fähig:** Sie meldet neu `horn_ring` (klingelt, das Gespräch läuft im Browser) – 1:1 zu
  Linux-Nutzern läuft damit über den Knoten statt direkt mit dem falschen Hinweis „Gegenstelle veraltet“; zu
  Gruppenanrufen über Knoten werden reine Linux-Nutzer eingeladen.
- **Hinweis nur, wenn er stimmt:** „Gegenstelle veraltet“ (`horn_block: "peer"`) nur noch, wenn ein aktives App-Gerät
  wirklich zu alt ist; neu `web` (Browser ohne Knoten-Funktionen) und `none` (Gegenüber ohne Chat-Gerät) – beide ohne
  Hinweis direkt. Föderiert gibt der Server den Grund weiter.
- **Knotenwahl (Prüfer F4):** Mit Tunnel-Knoten und normalem Knoten nimmt der 1:1 den ersten Knoten, den alle aktiven
  Geräte erreichen (vorher nur den besten für den Anrufer – Safari ohne Rahmen-Weg beim Gegenüber erzwang direkt).
- **Admin-Hilfetext (Prüfer F3):** „Aus“ heißt jetzt richtig: 1:1 auf diesem Server direkt – ein anderer Server, der
  auf Knoten besteht, führt den Anruf über seinen Knoten (5 Sprachen).
- **Schnellerer Aufbau über den Knoten (Web):** Bei nur einem Knoten mit UDP versucht der Browser UDP sofort; die
  UDP-Probe läuft parallel und setzt nur noch die Frist (wie bisher ab ihrem Ende: Antwort 2 s, unklar 1,5 s,
  eindeutig kein UDP → gleich TCP). Ohne NAT wartete der Beitritt bisher die volle Probe von 0,8 s ab. Gemessen (1:1
  Video, Median, ab Annehmen bis Bild/Ton beidseitig): UDP 1,65/1,54 s → 0,74/0,84 s; TCP und UDP-gesperrt
  (Rückfall auf TCP 3,3 s) unverändert. Nicht beim Wiederaufbau und nicht für den Wettlauf UDP/Tunnel.
- Vertrag `docs/APP-API.md` „1:1 über Knoten“ (Geräteregel, `horn_ring`, `web`/`none`). Test `horn_y_geraete` (neu).
  Keine Datenbank-Änderung.

### Neu – Anrufe: aus einem 1:1 wird eine Konferenz, ohne Unterbrechung (L9)
- **Im 1:1 „Person hinzufügen“** (Teilnehmerliste, wie im Gruppenanruf): Es entsteht eine **neue Gruppe** mit euch beiden
  und den Hinzugefügten, der Anruf **zieht nahtlos um** – niemand verbindet sich neu, die Dauer läuft weiter (gemessen:
  keine hörbare Lücke, 3 von 3 Umzügen über den Knoten). Die Hinzugefügten klingeln wie bei jedem Gruppenanruf.
- Beide Personen dürfen das und sind in der neuen Gruppe Admin (können danach weitere Personen holen). Das 1:1 bekommt den
  Eintrag „In Gruppenanruf verschoben“ mit „Zur Gruppe“; ist es offen, springt die Ansicht zur neuen Gruppe.
- Geht über den Anruf-Knoten (Grundsatz Y, Gjallarhorn an). Läuft ein 1:1 **direkt** (kein Knoten möglich) oder mit
  einer Person eines **anderen Servers**, erklärt ein Hinweis, warum es nicht geht – nichts wird halb umgezogen.
- Ende-zu-Ende: Neue bekommen beim Beitritt einen geratschten Frame-Schlüssel und können nichts Vorheriges entschlüsseln.
- API (docs/APP-API.md „1:1 → Konferenz“): Feature `call_move`, `POST /api/calls/{id}/add` im 1:1 mit `moved`/`call`,
  Anruf-Objekt `can_move`/`move_block`/`move_hint`, Ereignis `call.move`, Chat-Eintrag mit `moved`. Ältere Apps bleiben
  im Anruf verbunden (Anzeige weiter 1:1). Keine Migration. Web zeigt im Gruppenanruf einer freien Gruppe ohne Namen
  jetzt die Namen der Mitglieder statt „Gruppenanruf“.
- Tests: `anrufe_umzug` (neu), `browser_anruf_umzug.js` (neu, mit Messung der Tonlücke und Gegenprobe).

### Behoben – Web: schneller Rückwechsel bei der Geräte-Übergabe
- Nach „Hierher übernehmen“ bleibt das Fenster des abgegebenen Geräts 3,5 s mit „Anruf auf … übernommen“ stehen und
  lag über der Leiste „Hierher übernehmen“ – wer gleich zurückwechseln wollte, traf das Fenster; die Übernahme ging erst
  nach dem Schließen (gemessen 3,7–4,2 s statt unter 3 s). Jetzt liegt die Leiste darüber (1:1 über Knoten: 10/10
  Übernahmen 1,4–1,9 s, schneller Rückwechsel 1,5–1,7 s, `browser_horn_pingpong`). Auf dem Handy steht die Leiste
  dann oben, damit Meldung und „Schließen“ frei bleiben (ein Fenster mit Fehler bleibt stehen; `css_cl_run_done`).
- Test `browser_horn_pingpong`: ein Begleitgerät ohne Kamera wird nach „Hierher übernehmen“ jetzt am dekodierten Ton
  gemessen (Chromium meldet hinter der Frame-E2E keinen Pegel im RTP-Kopf, der Sprecherplatz ist ein Bildplatz).

### Geändert – Anrufe: Grundsatz Y – alle Anrufe über den Knoten, auch 1:1 (Gjallarhorn experimentell)
- **Standard:** „Alle Anrufe über Knoten (auch 1:1)“ (Admin → Anrufe → Gjallarhorn, `calls.horn_all`) ist jetzt **ab
  Werk an**. Direkt verbindet Saga nur noch als Rückfall (kein Knoten bereit, Gegenüber kann es nicht, Knoten im Anruf
  30 s nicht erreichbar – Horn-Regeln wie bisher). Gjallarhorn selbst (`calls.horn`) bleibt ab Werk **aus**; Y greift,
  sobald es an ist.
- **Hinweis für bestehende Server:** Das Admin-Formular hat bisher bei jedem Speichern „aus“ mitgeschrieben. Diese
  gespeicherte Einstellung von vor Y gilt deshalb **einmal als nicht gesetzt, also an**. Wer 1:1 weiter direkt will,
  schaltet den Haken unter Admin → Anrufe bewusst aus und speichert – das bleibt dann aus (Merker `horn_all_y`, auch
  per `python run.py einstellen calls.horn_all=0`). Keine Datenbank-Änderung.
- **Sofort direkt statt Klingeln ins Leere:** Über den Knoten klingelt ein 1:1 nur, wenn **jedes** aktive Chat-Gerät
  des Gegenübers es kann (`horn` + `multi`) und den Knoten erreicht (Tunnel-Knoten nur mit `ws` bzw. `frames`). Sonst
  antwortet der Server sofort 409 `fallback: "direct"` mit `horn_block: "peer"` (z. B. Linux-App, 2.4; Hinweis
  „Gegenstelle veraltet“) bzw. neu `"reach"` (z. B. ältere App ohne Tunnel, Safari ohne Rahmen-Weg – auch für das anrufende Gerät, statt
  `node` mit dem Hinweis „Anruf-Knoten nicht erreichbar“; ohne Hinweis) –
  bisher klingelte das Gerät und konnte nicht annehmen (`join_block node`/`old`). Föderiert ebenso (`dmhorn`,
  `dmhorn_lead`). Apps brauchen nichts Neues (`horn_dm` wie bisher, unbekannte `horn_block` = Rückfall).
- Admin-Seite zeigt den wirksamen Wert und einen neuen Hilfetext (5 Sprachen); Föderation: `horn_req` folgt dem
  wirksamen Wert. Vertrag `docs/APP-API.md` „1:1 über Knoten“, `docs/APP-API-FED.md` 7.5/7.6, Anleitung „Anrufe“.
  Tests `anrufe_horn_y` (neu), `anrufe_horn_dm`, `a3_tunnel`.

### Neu – Anrufe: Personen in den laufenden Gruppenanruf holen, auch von außerhalb des Chats (L8)
- **Im Anruf „Person hinzufügen“** (Teilnehmerliste, Web; direkt und über Knoten): Auswahl aus Kontakten bzw. Suche wie in
  der Gruppeninfo. Mitglieder klingeln (wie „Erneut klingeln“), andere Personen werden **Mitglied des Chats** – mit
  denselben Rechten und Schlüsseln wie beim Hinzufügen in der Gruppeninfo – und klingeln dann. Keine Anruf-Gäste ohne Chat.
- Wer darf: klingeln lassen alle Mitglieder, neue Personen nur, wer im Chat hinzufügen darf (freie Gruppe: Admins;
  Seiten-Chat: wem die Seite gehört). **Seiten-Chat:** Rückfrage „<Name> bekommt Zugriff auf die Seite „<Titel>““ – erst
  danach wird die Seite geteilt (Lesen) und es klingelt.
- Verständliche Meldungen: Anruf voll (jedes Gerät zählt, auch ein zweites zum Teilen; ein laufender direkter Anruf zieht
  nicht auf einen Knoten um), keine Rechte, Person nicht erreichbar/gesperrt.
- **Über Servergrenzen:** Personen anderer Saga-Server bekommen den Chat wie bisher als Nachrichtenanfrage; es klingelt,
  sobald sie annehmen (bis 10 min). Server, die bisher nicht im Anruf waren, bekommen seine Kopie automatisch.
- API (docs/APP-API.md „Anrufe: Personen hinzufügen“): Feature `call_add`, `POST /api/calls/{id}/add`, Anruf-Objekt
  `can_add`/`add_page`, `ref` in `legs`/`invites`. Föderation ohne neuen Auftrag (APP-API-FED §7.2). Keine Migration.
- Tests: `anrufe_hinzufuegen` (neu), `foederation_anrufe_hinzufuegen` (neu, drei Server), `browser_anruf_hinzufuegen.js`
  (neu, direkt und mit `KNOTEN=1` über den eingebauten Knoten).

### Behoben – Web-Anrufe über Gjallarhorn: Tonlücke und Doppelton beim Wechsel des Knotens
- **Ursache:** Beim Wechsel (make-before-break) schloss der Browser die alte Verbindung nach 2 s, auch wenn der Sprecher
  auf der neuen noch keinen Tonplatz hatte (der neue Knoten vergibt ihn erst nach ein paar Takten) – gemessen bis 1,6 s
  Stille. Die Prüfung „spricht dort noch jemand, den die neue nicht liefert“ griff nicht: Chromium liefert hinter der
  Frame-E2E keinen `audioLevel` der RTP-Quelle, und deren Zeitstempel ist Epoch-Zeit (`timeOrigin + now`), nicht
  `performance.now()` – die Aussetzer-Erkennung war damit wirkungslos (auch beim Sprechring und beim Bild während des
  Wechsels). Als Absender galt die Belegung der Plätze, die beim Umbelegen am Knoten dem Ton vorausläuft; bis die neue
  Verbindung übernahm, spielten beide (Doppelton).
- **Jetzt:** Je Tonplatz zählt der echte Absender (CSRC der zuletzt gespielten Rahmen) und das Alter seines letzten
  Rahmens. Je Absender spielt genau ein Platz: die alte Verbindung (tieferer Jitter-Puffer) spielt weiter, bis die neue
  ihn 3 s ohne Stocken liefert; stockt die gewählte Quelle (> 150 ms), spielt die andere, sofern frisch (Umhängen alle
  50 ms). Die alte Verbindung bleibt offen, solange dort jemand hörbar spricht (dekodierter Pegel), den die neue noch
  nicht stetig liefert (höchstens 15 s wie bisher); ihre Bild-Leitung (TCP/TLS) schließt wie bisher nach 2 s.
- Test `anrufe_horn_web`: neue Prüfung „kein doppelter Ton“, Lücke mit Epoch-Zeit; `TON_DIAG=<datei>` schreibt Pegel je
  Platz, Empfänger- und Sendestatistik um den Wechsel. Frame-E2E zählt verworfene Rahmen ohne Absender nach Art
  (`nf`: ohne CSRC, ohne Zuordnung, CSRC fiel heraus, CSRC nie zugeordnet) – zur Einordnung seltener „nofrom“.

### Neu – Browser telefonieren über die Saga-Adresse hinter jedem Reverse Proxy (Rahmen-Weg, Gjallarhorn experimentell)
- **Rahmen-Weg `saga-frames.1`:** Hinter einem Proxy, der TLS selbst beendet (Nginx Proxy Manager), telefonieren jetzt
  auch Browser über den eingebauten Knoten im Tunnel-Betrieb. Sie schicken ihre kodierten, Ende-zu-Ende-verschlüsselten
  Rahmen über zwei WebSockets (Ton, Bild) an `/api/sfu/ws` der Saga-Adresse; Empfangenes geht über eine lokale Schleife in
  den echten WebRTC-Empfang (Jitter-Puffer, Echo-Unterdrückung wie gewohnt). Am Proxy nichts Neues; Chrome/Edge und
  Firefox. Safari (WebKit, auch jeder Browser auf iPhone/iPad) telefoniert **noch nicht über den Rahmen-Weg** (ungeprüft) –
  dort wie bisher direkt bzw. über einen Knoten mit UDP/TURN-TLS; die Mac-App weiter über ihren Tunnel. Am Knoten ein
  normales Bein (Weg `ws`) – Apps, UDP, TURN-TLS bleiben im selben Anruf.
- **Wegwahl:** UDP (falls frei) und der Rahmen-Weg parallel, UDP mit kurzem Vorsprung; neben TCP/TLS als letzter Weg.
  Wiederverbinden nach Abbruch sofort mit frischem Token (gemessen ~0,15 s bis zum neuen Bein). Browser ohne „Encoded
  Transform“ und ältere Apps nutzen den Tunnel-Knoten weiter nicht (Rückfall auf direkt wie bisher). Gibt es neben dem
  Tunnel-Knoten einen Knoten mit UDP (z. B. ein gekoppelter), nimmt der Browser den – auch beim Beitritt in einen Anruf,
  der schon auf dem Tunnel-Knoten läuft (Abzug +30 ms für „nur über den Rahmen-Weg“).
- **Kosten:** im Browser mehr Rechenzeit als über TURN-TLS (zwei lokale PeerConnections, Attrappen) und etwas mehr
  Ton-Verzögerung; bei knapper Leitung regelt der Rahmen-Weg sauber herunter statt einzufrieren.
- **Admin → Anrufe:** Im Kasten „Anrufe über die Saga-Adresse“ stehen die offenen Browser-WebSockets und die Beine je
  Weg (UDP, TCP, TLS, Tunnel der Apps, WebSocket der Browser).
- Knoten: Fenster des Tunnels als gemeinsamer Baustein (`wstun.Flow`), Eingangsdrossel nach `max_kbit` (nur Bild; Ton nur
  über 4× Nennrate verworfen – Schutz vor Flut), Zähler `stats.frames`, Lastmeldung `paths`. Saga: Fähigkeit `frames`
  (caps), Kandidat `frames`, `config.horn_ready_frames`.

### Behoben – Anrufe über Gjallarhorn: Sprecherplatz nach dem Wiederverbinden sofort wieder groß
- Verband sich ein Gerät neu (Netzwechsel, Abbruch, Wechsel zwischen UDP und TCP), zeigte der
  Sprecherplatz der anderen es erst nach rund 5 s wieder in der großen Schicht – vorher klein auf einer Kachel bzw. in
  der kleinen Schicht, im Gespräch zu zweit stand kurz das eigene Bild (schwarz) auf dem Sprecherplatz. Jetzt ist es
  zurück, sobald sein Bild wieder da ist (gemessen 0,5–1,6 s ab dem Abbruch statt bis 5,6 s). Der Schutz gegen echte
  Rückfälle (Stau, flatternde Schichten, Aufschub nach Fehlversuchen) bleibt.
- In der Gruppe: Verbindet der Hauptsprecher neu, bleibt er Hauptsprecher – auch wenn er danach erst einmal schweigt
  (vorher ging der Sprecherplatz bis zu seinem nächsten Wort an den zuletzt Sprechenden) – und ist nach 0,7 s statt 4,5 s
  wieder groß. Ebenso, wer neu dazukommt und gleich spricht oder den Anruf mit „Hierher übernehmen“ auf ein anderes
  Gerät holt.

### Behoben – Gjallarhorn: erster Stau eines Beins kurz nach dem Start
- Die Bitraten-Schätzung eines Beins verdoppelte in den ersten 20 s nach dem Start des Knotens die Sperrzeit schon beim
  ersten Stau (2 → 4 s), weil „noch kein Stau“ wie „Stau eben erst“ zählte. Jetzt gilt für jeden ersten Stau 2 s.
- Tests (CI): Simulations- und Padding-Tests hängen nicht mehr davon ab, wie lange die Testreihe davor lief bzw. ob der
  geteilte Runner den Prozess kurz anhält.
- Modellzahlen dadurch berichtigt (sie galten für die ersten 20 s nach dem Start): Policer zwischen zwei
  Zwischenbelegungen der Gruppe mit Bremse `eigen` mit Sprecherwechsel 20/22 statt 9/12 Rückfälle in 10 min; flache
  Störschübe ohne Bremse volle Belegung bis 31,8 statt 16,2 s nach dem letzten Schub.

### Behoben – Anrufe über ICE-TCP und TURN-TLS: weniger Verzögerung auf engem Downlink
- Auf den TCP-Wegen bemerkte der Anrufknoten eine enge Leitung zum Gerät erst, wenn die Puffer unterwegs voll waren:
  Das Bild kam dann mit rund 1,5 s Verzögerung (in Spitzen 3 s), der Knoten wechselte ständig zwischen zwei Schichten.
  Jetzt meldet das Gerät auch auf diesen Wegen, wann jedes Paket ankam (transport-cc), und der Knoten schaltet herunter,
  sobald unterwegs eine Schlange wächst. Gemessen bei 600 kbit/s: Verzögerung 0,17 s statt 1,3–1,6 s (Spitzen 0,2 s
  statt 3 s), keine Einfrierer, dafür die kleinere Bildschicht; ohne Engpass, mit Verlust, langer Laufzeit oder einem
  Download auf derselben Leitung unverändert. Auch über den Medien-Tunnel der Apps (A3): Dort quittiert die App
  seltener (`ack_ms` 50 statt 10, auch mit abgeschaltetem Signal), damit der enge Uplink eines Geräts nicht leidet –
  gemessen bei 500 kbit/s Uplink bekommt das Gegenüber so etwas mehr als vorher statt Einbrüchen. Abschalten zur
  Prüfung: `HORN_TCP_STAU=0`, nur für den Tunnel `HORN_TCP_STAU_WS=0`. Einzelheiten: `gjallarhorn/NODE.md` („TCP-Wege: Ende-zu-Ende-Stausignal“).

### Neu – Anrufe der Apps über die Saga-Adresse hinter jedem Reverse Proxy (Tunnel, Gjallarhorn experimentell)
- **Medien-Tunnel `/api/sfu/ws`:** Die Apps reichen ICE-TCP je Leitung als WebSocket (Unterprotokoll `saga-tunnel.1`)
  an die normale Saga-Adresse; saga-media gibt ihn roh an den eingebauten Knoten, der ihn in seine ICE-TCP-Weiche
  einspeist. Damit gehen Gruppenanrufe der Apps auch hinter einem Proxy, der TLS selbst beendet (Nginx Proxy Manager):
  eine Domain, nur 443, ohne geteilten Knoten. Pflicht am Proxy ist nur „Websockets Support“ (braucht Gjallarhorn
  ohnehin); fehlt er, antwortet der Knoten mit 426 und Admin → Anrufe sagt „Proxy reicht WebSocket nicht durch“.
- **Fenster am Knoten:** Der Knoten hält höchstens ein Fenster unquittierter Bytes im Tunnel (mindestens 64 KiB), die
  App quittiert. Sonst stünde der Stau unsichtbar im Sendepuffer des Proxys; so schaltet der Knoten bei engem Downlink
  herunter wie auf ICE-TCP.
- **Tunnel-Betrieb:** Ohne „Ein Port“, ohne eigenen Namen und ohne Zertifikat für den Knoten startet der eingebaute
  Knoten jetzt trotzdem (bisher „kein Zertifikat“): ohne eigenen Port, Adresse = `BASE_URL`, Medien über den Tunnel und
  – wenn freigegeben – UDP. Mit eigenem Namen bzw. „Ein Port“ bleibt alles wie bisher, der Tunnel ist dort zusätzlich
  der letzte Weg der Apps. Kandidaten tragen dafür `tls` und `ws` (und wieder `tcp`, das bisher im Kandidaten der
  Geräte fehlte). Den Knoten im Tunnel-Betrieb bekommen nur Geräte, die den Tunnel können (`caps` „ws“); Browser und
  ältere Apps telefonieren wie bisher (Mesh bzw. gekoppelter Knoten), tritt ein Browser einem solchen Anruf bei,
  schaltet Saga ihn auf direkt (Browser-Weg über den Tunnel folgt). **Einschränkung:** Apps vor dieser Version können
  einem Anruf, der schon über einen Knoten im Tunnel-Betrieb läuft, nicht beitreten („kein Anruf-Knoten erreichbar“) –
  bitte die Apps aktualisieren.
- **Desktop-App (Mac) telefoniert auch hinter NPM:** Die Anrufseite in der Mac-Hülle nimmt den Tunnel der Hülle (Fähigkeit
  `tunnel`, Brücke `hkTunnel`, `sagaHost.tunnel()`, meldet dann `caps` „ws“): je Leitung ein WebSocket zum Knoten und ein
  lokaler Port auf 127.0.0.1, auf den das Web den ICE-TCP-Kandidaten biegt (Weg `ws`, Senderaten wie ICE-TCP, Diagnose
  `transport ws`; im Tunnel-Betrieb UDP und Tunnel parallel). Frame-Verschlüsselung unverändert; Browser ohne Hülle
  unverändert.
- **Admin → Anrufe:** Kasten „Anrufe über die Saga-Adresse (Tunnel)“ mit Prüfung „Proxy reicht WebSocket durch?“ und
  Zählern (offene Tunnel, Fenster, RTT). Anleitung „Anrufe über die Saga-Adresse (Tunnel)“ (DE/EN/ES), Protokoll in
  `docs/APP-API.md`, Knoten in `gjallarhorn/NODE.md`.

### Behoben – Anrufe über TURN-TLS: enger Downlink wird erkannt
- Auf dem TLS-Weg (TURN-TLS) sah der Anrufknoten nicht, wenn die Leitung zum Gerät enger war als das gewählte Bild
  (z. B. Mobilfunk mit schwachem Empfang): Das Bild stand sekundenlang (gemessen bei 600 kbit/s: rund 3 s Verzögerung,
  6–7 Bilder/s, über 40 s Einfrieren je Minute), statt auf eine kleinere Schicht zu wechseln. Grund war ein Puffer
  zwischen Weiterleiter und TURN-Server im Knoten. Beide sind jetzt im Prozess gekoppelt; der Knoten schaltet wie auf
  ICE-TCP herunter (gemessen: 23 Bilder/s, 2–3 kurze Einfrierer, ~1,5 s Verzögerung wie ICE-TCP; der Ton kommt auf so
  einer Leitung dafür rund 0,1 s später, ebenfalls wie auf ICE-TCP). Abschalten zur Prüfung:
  `HORN_TURN_COUPLE=0`. Einzelheiten: `gjallarhorn/NODE.md` („TURN-TLS: Kopplung Bein ↔ TURN-Server“).

### Geändert – Admin → Anrufe: eingebauter Knoten empfiehlt „Ein Port“
- Fehlt dem eingebauten Knoten das Zertifikat, nennt die Zeile „Eingebaut“ jetzt zuerst den einfachsten Weg: Betriebsart
  „Ein Port“ (`SAGA_TLS=1`, ein Name und Port 443, Zertifikat per Cloudflare-Token). Ein eigener Name für den Knoten steht
  nur noch als Alternative da; ebenso im Hilfetext zu „Eingebauten Knoten für Anrufe nutzen“.

### Neu – Ein Name, ein Port: Saga und Anrufe über 443 ohne zweiten Namen
- **`SAGA_TLS=1`:** Saga nimmt HTTPS selbst an (`TLS_LISTEN`, Standard `:443`) und teilt den Port mit dem eingebauten
  Gjallarhorn-Knoten. saga-media liest nur den Anfang jeder Verbindung: Browser und Apps (ALPN `http/1.1`) bedient Saga,
  TURN-TLS, TLS-ALPN-01 und rohes ICE-TCP übergibt es samt Socket an den Knoten (`SCM_RIGHTS`; echte Gegenadresse,
  BBR/Nachläufer wirken wie auf eigenen Sockets). Kandidaten-URL des eingebauten Knotens = Saga-Adresse; Web und Apps
  brauchen nichts Neues. Ein eigener Name für den Knoten (`horn-0…`) und ein zweiter Port entfallen. HTTP/2 vorerst aus.
- **Hinter einem Proxy** mit TLS-Durchreiche (NetBird L4 „TLS“, Traefik `HostSNI` + `passthrough`, nginx `stream` +
  `ssl_preread`, HAProxy `mode tcp`, caddy-l4): `TLS_PROXY_PROTOCOL=1` – Saga verlangt dann den PROXY-Kopf (v2, nginx v1)
  und sieht die echte Adresse der Besucher (Fehlversuch-Bremse, Grenzen je Adresse, auch am Knoten:
  `HORN_MAX_PER_IP` zählt echte Adressen). Verbindungen ohne Kopf weist Saga ab und nennt das im Admin-Bereich.
- **Zertifikat** für den Namen aus `BASE_URL`: per DNS-01 über den Cloudflare-Token (holt der eingebaute Knoten, geht vor
  dem Umstieg), sonst TLS-ALPN-01, oder eigene Dateien (`SAGA_TLS_CERT`/`SAGA_TLS_KEY`). Neu laden ohne Neustart; HTTPS
  erst mit gültigem Zertifikat für den Namen (HSTS). Der Knoten läuft in dieser Betriebsart immer (auch ohne
  `calls.horn`, dann nur für das Zertifikat).
- **Admin → Anrufe:** Kasten „Betriebsart: Ein Port“ mit Zertifikat (gültig bis, Weg), PROXY-Kopf (erkannt/abgewiesen)
  und Knoten. Anleitung Abschnitt 3 „Ein Name, ein Port (443)“ (ohne Proxy, Durchreiche mit PROXY-Kopf, Proxy mit
  eigenem TLS, Umstieg mit Rückweg). Port 8080 bleibt (Healthcheck, Rückweg).
- **Kein ICE-TCP hinter einer Durchreiche** (`HORN_ICE_TCP` 0|1|auto, alle Knoten): Kandidat `tcp: false`, das Web nimmt
  gleich TURN-TLS statt bis zu 4 s auf ICE-TCP zu warten; ältere Apps bekommen ein sofortiges 400 und fallen ohne
  Wartezeit zurück. `auto`: aus, wenn `HORN_PUBLIC_URL` einen anderen Port nennt als den, auf dem der Knoten lauscht.

### Behoben – Gjallarhorn: Zertifikate laufen nicht mehr unbemerkt ab
- Knoten melden ihr Zertifikat alle 12 h und bei jeder Änderung; Saga bietet einen Knoten mit abgelaufenem Zertifikat
  nicht mehr an (vorher „Bereit“ bis zum Neustart).
- Cloudflare-Token entfernt, DNS-01-Zertifikat vorhanden: der Knoten behält die Datei bis 30 Tage vor Ablauf und wechselt
  dann auf TLS-ALPN-01 – vorher wurde es nie mehr erneuert. Ein Zertifikat für einen anderen Namen gilt als fehlend und
  wird neu ausgestellt.

### Behoben – Gjallarhorn: eingebauter Knoten sichtbar, mit Zertifikat und nur mit Zertifikat bereit
- **Admin → Anrufe → Knoten** zeigt immer eine Zeile **„Eingebaut“** (wenn Gjallarhorn an ist): „Startet …“,
  „Startet nicht“ mit verständlichem Grund (kein eigener Name/Zertifikat, Port belegt, Port unter 1024, sonstiger Abbruch
  mit gekürzter Fehlerzeile ohne Pfade), Zahl der Fehlversuche und nächster Versuch, „Nicht verfügbar“
  (`SAGA_HORN=off`, Programm fehlt) bzw. „Abgeschaltet“. Bei „kein Zertifikat“ steht dort, was fehlt (eigener Name per
  TLS-Durchreiche auf 443, `HORN_PUBLIC_URL` ohne Port, UDP optional) mit Link auf die Anleitung. Knopf „Jetzt erneut
  versuchen“. Vorher tauchte ein nie gestarteter eingebauter Knoten gar nicht auf.
- Saga meldet dafür intern (saga-media → `POST /internal/horn/state`, nur mit dem gemeinsamen Geheimnis), ob der Knoten
  läuft bzw. warum nicht. **Speichern** mit eingeschaltetem eingebauten Knoten ohne Name/Zertifikat **warnt**
  („startet so nicht“) und startet einen wartenden Knoten sofort neu.
- **Log/Backoff:** Bricht der Knoten immer wieder mit demselben Grund ab, versucht saga-media es seltener (bis alle
  10 min) und schreibt Grund- und Knotenzeile nur bei Änderung, statt jede Minute dieselben Zeilen.
- **Zertifikat:** Der eingebaute Knoten bekommt jetzt wie gekoppelte Knoten den Weg von Saga – **DNS-01**, wenn ein
  Cloudflare-Token eingetragen ist, sonst TLS-ALPN-01 (Cloudflare-Token speichern/entfernen wirkt auch auf ihn). Vorher
  holte er sein Zertifikat nur per TLS-ALPN-01, das hinter einer Durchreiche auf einem anderen Port als 443 nie klappt.
- **Bereitschaft:** Der eingebaute Knoten gilt nur noch mit gemeldetem, gültigem Zertifikat als bereit. Vorher bot Saga
  ihn auch ohne Zertifikat als ersten an, und Anrufe scheiterten erst am TLS. Die Knotenzeile zeigt „Zertifikat fehlt“
  mit dem Weg (DNS-01/TLS-ALPN-01) und dem Fehler.
- **UDP-Selbsttest** des Knotens: Ergebnis kommt jetzt auch nach dem Verbinden bei Saga an (vorher meldete der Knoten oft
  „unbekannt“, weil der Steuerkanal vor dem Test stand); bei „fehlt“ wiederholt er sich nach 1, 5, 15 und dann alle
  30 min. TLS-ALPN-01-Zertifikate zählen nach einer Neuverbindung der Steuerung weiter als vorhanden.
- Anleitung: „Eingebauter Knoten hinter einem L4-Proxy (z. B. NetBird ab 0.67)“ (Abschnitt Anrufe).

### Behoben – Web: Anrufe über Knoten brachen mit „hornProbe(c, ms).then is not a function“ ab
- Eine Diagnose-Hilfsfunktion trug denselben Namen wie die Messung der Knoten (`hornProbe`) und überdeckte sie im selben
  Gültigkeitsbereich: Der Browser konnte vor dem Beitritt keinen Knoten messen, Gruppenanrufe (und 1:1 mit „Alle Anrufe
  über Knoten“) über einen Knoten scheiterten im Web mit einer Fehlermeldung. Die Diagnose-Funktion heißt jetzt
  `hornProbeTag`.

### Neu – MCP/API: Kontosprache, Ansichten mit Filter, sicherere Änderungen (MCP-Nachrunde)
- Antworten, Fehlermeldungen und erzeugte Vorgaben (Status-Optionen, Ansichtsnamen) von MCP und `/api/v1` kommen in
  der Sprache des Kontos, dem der Token gehört – nicht mehr in der Sprache der Anfrage. Konto „Automatisch“: wie bisher.
- Ansichten mit Filter und Sortierung: `create_database` (`views`) und `update_database_schema` (`add_views`) nehmen
  `filters`/`sorts` im Format von `query_database`; neu `update_views` ändert Name, Filter, Sortierung und Gruppierung
  einer bestehenden Ansicht (löscht nie). Gespeichert wie im Web, ungültige Eigenschaften, Optionen und Operatoren →
  klare Fehlermeldung. `get_database_schema` bzw. `GET /api/v1/databases/{id}` zeigen Filter und Sortierung der
  Ansichten. So zählt z. B. ein Fortschritts-Widget nur die Einträge eines Meilensteins.
- `update_block`: `replace_section` mit leerem Markdown leert den Abschnitt nur noch mit `allow_empty: true`
  (sonst Fehler mit Hinweis) – auch in `POST /api/v1/pages/{id}/blocks`.
- `update_event`: Wechsel Termin ↔ ganztägig – das alte Ende mit Uhrzeit bleibt nicht mehr stehen (mehrtägiger
  Termin), und eine angegebene Uhrzeit wird übernommen bzw. fehlende Angaben werden gemeldet statt still verworfen.
- `update_widget`, `update_row` und `update_database_schema` tragen jetzt `destructiveHint: true`.

### Behoben – `query_database`: Filter `status_group`
- Der Wert (`open`, `done` …) wurde auf eine gleichnamige Option abgebildet (z. B. „Done“) – der Filter wirkte dann nicht.

### Neu – Anrufe: „Nicht dabei“ und Erneut klingeln im Gruppenanruf (L7)
- In der Teilnehmerliste eines Gruppenanrufs (Web, direkt und über Knoten) steht unter den Teilnehmenden „Nicht dabei“:
  alle Mitglieder ohne Gerät im Anruf mit Zustand (klingelt · hat abgelehnt · nicht angenommen · hat den Anruf
  verlassen · noch nicht eingeladen · entfernt · App zu alt) und Knopf „Erneut klingeln“ bzw. „Klingeln“, bei mehreren
  „Alle erneut klingeln“. Der Klick zeigt sofort „klingelt …“; bei Fehlern (auch „zu oft geklingelt“) zurück mit Hinweis.
  Bedienbar per Tastatur, Fokus bleibt erhalten, Texte in allen fünf Sprachen.
- API (docs/APP-API.md „Anrufe: Erneut klingeln und Nicht dabei“): Anruf-Objekt der Gruppe mit `invites`/`invites_more`
  und `invite_since`, neues Live-Ereignis `call.invites` (an alle mit Gerät im Anruf, auch beim Ablauf der Klingeldauer),
  `POST /api/calls/{id}/invite` antwortet mit dem neuen Stand. Ohne Migration, `MIN_APP` unverändert.
- Eine Einladung meldet „klingelt“ nur noch während der Klingeldauer, danach „nicht angenommen“ – auch das eigene
  `invite` (ältere Apps klingelten bei jeder Abfrage erneut). Gezieltes erneutes Klingeln klingelt auch in großen
  Chats laut (bisher nur der stille Hinweis).

### Behoben – Anrufe: Erneut klingeln
- Wer aus einem Gruppenanruf entfernt wurde, kann nur noch die Gastgeberin bzw. der Gastgeber erneut klingeln lassen
  (bisher hob jedes Mitglied die Entfernung per „Einladen“ auf); sonst 403 mit Erklärung – auch über andere Server.
- Web: Ein erneutes Klingeln während desselben Anrufs klingelte im Browser nicht mehr, wenn das erste Klingeln schon
  vorbei oder abgelehnt war; nachgeholtes Klingeln rechnet ab dem letzten Klingeln statt ab Anrufbeginn.
- Mitglieder mit offener Nachrichtenanfrage klingeln auch per „Einladen“ nicht (wie schon beim Start).

### Neu – MCP: Saga-Kalender bearbeiten, Vorlage und Symbol beim Anlegen (Bug-DB 1531)
- Neue Token-Bereiche `read:calendar` / `write:calendar` (bestehende Tokens unverändert) und Werkzeuge
  `list_calendars`, `list_events`, `create_event`, `update_event`, `delete_event` – über dieselben CalDAV-Zugänge
  wie im Web, ohne Zugangsdaten nach außen, mit Zeitzone. `update_event` ändert nur die angegebenen Felder.
  Serientermine: Vorkommen erkennbar (`recurring`, `series`); ändern/löschen nur ausdrücklich für die ganze Serie
  (`scope: series`, Ändern nur Titel/Ort/Beschreibung), einzelne Vorkommen weiterhin nur im Kalender selbst.
- `create_page`/`create_row` mit Symbol (`icon`), `create_row` mit Eintrags-Vorlage (`template`, auch in
  `POST /api/v1/databases/{id}/rows`); `get_database_schema` nennt die Vorlagen.

### Neu – MCP: Datenbanken und Widgets anlegen (Bug-DB 2021)
- `create_database`: Datenbank mit Eigenschaften (per Name, Typen wie im Web, auch Status und Relation), Ansichten
  (Tabelle, Board nach einer Auswahl, Kalender, Zeitleiste …) und optional gleich in die Elternseite eingebettet.
  Formeln/Rollups bleiben dem Web vorbehalten. `update_database_schema` ergänzt Eigenschaften, Optionen und Ansichten
  und benennt um – gelöscht wird nie.
- `add_widget`, `update_widget`, `get_widgets`: Widgets (Fortschritt, Kennzahl, Countdown, Diagramm …) in Seiten
  anlegen, ändern und ihre Werte lesen; Quellen nur mit passenden Bereichen und innerhalb der `roots`.
  `embed_database` bettet eine vorhandene Datenbank in eine Seite ein.

### Neu – MCP: Seiteninhalt gezielt ändern (Bug-DB 2023)
- `get_page` mit `blocks: true` liefert die Gliederung der Seite mit Block-IDs, Überschriften-Ebenen und
  Checklisten-Punkten (ohne den Schalter unverändert).
- Neue Werkzeuge: `replace_page_content` (ganzer Inhalt, `rev` Pflicht), `update_block` (Block oder Abschnitt per
  Block-ID oder Überschrift ersetzen, danach einfügen, entfernen – alle anderen Blöcke behalten ihre IDs und
  Kommentare), `set_checkbox` (Kästchen einer Checkliste, auch verschachtelt, per Nummer oder Text), `trash_page`
  (Papierkorb) und `archive_page` (archivieren/zurückholen). Konflikte (inzwischen geändert) → verständlicher Fehler
  statt stillem Überschreiben; gesperrte Seiten, Rollen, `roots` und synchronisierte Blöcke (Kopien nur im Original
  änderbar) gelten wie im Web.
- Löschende/überschreibende Werkzeuge tragen jetzt `destructiveHint: true`.
- Dieselben Fähigkeiten in `/api/v1`: `POST /api/v1/pages/{id}/blocks`, `/checkbox`, `/archive`.

### Geändert – Knoten: Probing Stufe 3f – die Bremse nach frischem Rückfall gilt nur noch im 1:1 (experimentell)
- Die Bremse (lange Probe, Deckel und Aufschub am Bein nach einem frischen Rückfall) wirkt nur, solange höchstens
  ein anderer Teilnehmer Bild liefert – 1:1, auch mit Bildschirmteilen. Dort ist sie im Testaufbau belegt
  (Token-Bucket-Policer: 40 statt 110–120 Rückfälle je Stunde). In der Gruppe ist sie aus: Im Labor zählten dort
  tiefe Störschübe nach Kachelschritten als Policer (Sprecher erst nach rund 2 min wieder auf `h`, ohne Probing nach
  rund 15 s), und an einem Policer dämpfte sie nicht. Ohne Bremse kommt die Gruppe nach Störschüben rasch zurück
  (Modell: keine Rückkehr über 60 s mehr, höchstens rund 50 s; vorher bis über 2 min); **bewusster Preis:** an einem
  Policer pendelt die Gruppe wieder wie vor Stufe 3b (Modell: rund 90–105 statt 7–28 Rückfälle in 10 min).
- Wird aus dem 1:1 eine Gruppe (Beitritt, Kamera an), endet eine laufende Bremse sofort; wird es wieder ein 1:1,
  beginnt sie frisch. Als Teilnehmer mit Bild zählt, wer eine Bildspur hat: Schaltet ein Dritter nur die Kamera
  aus, bleibt das Gespräch eine Gruppe, bis er geht. Ein zweites Gerät eines Teilnehmers zählt mit. Ohne Probing unverändert; im 1:1 unverändert (Modell bytegleich zu Stufe 3e).
- Nebenbei: Ein Schritt ohne Probe weckt einen geprobten Schritt, der schon 15 s oder länger hielt, nicht wieder auf
  (Absicherung aus der Prüfung von 3e; in den Modellen ohne Wirkung).

### Behoben – Knoten: Probing Stufe 3c – die Bremse nach frischem Rückfall greift nur noch bei Policer-Mustern (experimentell)
- **Gruppe auf freier Leitung mit Störschüben:** Seit Stufe 3b zählte dort fast jeder Schub bald nach einem geprobten
  Schritt als frischer Rückfall. Die Bremse fiel auf die Zielrate einer Kachel-Stufe, hielt alle Plätze auf der
  unteren Ebene und löste sich nicht mehr (Aufschub am Bein bis 5 min). Jetzt zählt ein Rückfall nur, wenn er wie
  ein Policer aussieht: Die Leitung trägt weiter, was vor dem Schritt lief (kein Einbruch des Budgets darunter), die
  Auswahl des Beins sinkt (keine Umverteilung zwischen Sprecher und Kacheln), und das Bein ist nicht inzwischen ohne
  Probe weiter gestiegen.
  Modell (Gruppe 3, Sprecherwechsel alle 20 s, Schübe alle 10–30 s): Sprecher auf `h` 12 → 47 %, alle Plätze auf
  der unteren Ebene 76 → 24 % der Zeit, volle Belegung nach dem letzten Schub nach rund 13 s statt nie – wie vor
  Stufe 3b. Policer-Fälle unverändert (Testaufbau: Token-Bucket 180 bzw. 600 s wie Stufe 3b; nach dem Ende des
  Policers `h` im Median nach rund 32 s, höchstens rund 43 s – mit der nächsten langen Probe).
- **Nachbesserung (3d):** Ein frischer Rückfall auf eine kleinere Zielrate senkt die Bremse wieder (wie in Stufe 3b)
  – liegt ein Policer zwischen zwei Zwischenbelegungen der Gruppe, fiel sonst die kleinere immer wieder zurück
  (Modell, Policer 1580 kbit/s: 77–94 statt 9–12 Rückfälle in 10 min). Ein Einbruch wird gegen die Rate vor dem
  Schritt gemessen (0,75 ×, ohne Reserve), nicht mehr gegen die Zielrate: Ein Policer knapp über der laufenden
  Belegung gilt so erst als Einbruch, wenn GCC an ihm unter 0,75 × seiner Rate zurückspringt (vorher schon unter
  ~0,8). Neue Logzeile `frisch …` mit der Einordnung jedes Rückfalls nach geprobtem Schritt (auch bei `gcc`).
- **Nachbesserung (3e):** Geht das Bein nach einem geprobten Schritt ohne Probe weiter, gilt ein Rückfall danach
  diesem Schritt (er wird zum offenen) – bisher war der geprobte damit erledigt, und ein Policer knapp über einer
  Zwischenbelegung mit großem Eimer ließ die Gruppe alle ~13 s steigen und fallen (Modell: 96–109 statt 5
  Rückfälle in 10 min). Die Zeilen `schicht` und `frisch` eines Beins stehen in der Reihenfolge der `bwe`-Zeilen.
- **Bremse überlebt den Wegwechsel** (udp → tcp → udp) – jetzt mit Test.
- **Logzeilen `bwe …`** (Zustandswechsel, `policer=an|aus`) stehen in der Reihenfolge ihres Entstehens im Log; zwei
  rasch folgende Zeilen konnten sich vertauschen.

### Geändert – Knoten: Probing Stufe 3b – lange Probe nach frischem Rückfall, Bremse am Bein, Policer-Merkmal, Anlauf-Regel gestrichen (experimentell)
- **Policer – lange Probe nach frischem Rückfall:** Fällt binnen 15 s nach einem Schritt mit bestandener Probe ein
  Platz zurück, fährt die nächste Probe auf dieses Ziel wieder lang (1,5 s, Füllziel × 1,15) – die kurzen Proben von
  Stufe 3 leerten den Eimer eines Token-Bucket-Policers nie, bestanden und der Platz fiel immer wieder zurück. Bis die
  lange Probe besteht, bleibt die Auswahl unter diesem Ziel. Zwei frische Rückfälle in Folge zählen weiter als
  Fehlversuch (für Eimer, die auch die lange Probe nicht leert).
- **Bremse am Bein statt am Platz:** Zählung und Aufschub gelten je Empfänger und Zielrate – in der Gruppe begannen
  sie mit jedem Sprecherwechsel von vorn. Modell (Policer 7 % unter der vollen Belegung, 10 min): 1:1 8 → 1 Rückfall,
  `h` nach dem Ende des Policers nach 15 statt 32 s; Gruppe mit Sprecherwechsel alle 20 s 90–107 → 13–28 Rückfälle.
  Testaufbau (Token-Bucket 1450/150 und 1500/100 ms): Rückfälle je Stunde 110–120 → 40 (180 s) bzw. 54–66 → 12
  (600 s), vom Policer verworfene Pakete 3–5-mal weniger. Preis: auf anhaltendem Policer eine lange Probe je
  Abstand – gescheiterte lange Proben wachsen bis 40 s (kurze weiter bis 20 s): 20 statt 30 MB Fülldaten je Stunde;
  dafür kommt `h` nach dem Ende eines Policers erst mit der nächsten langen Probe (im Mittel ~20 s, höchstens ~40 s).
  Auf freier Leitung mit häufigen Störschüben etwas mehr Fülldaten; freie Leitung ohne Störung unverändert.
- **Policer-Merkmal im eigenen Detektor (`HORN_BWE=eigen`):** Verlust, der der Senderate folgt bzw. in Folgen kommt,
  widerlegt einen Fall des GCC-Ziels nicht mehr (Labor: am Policer widerlegte der Detektor, weil der Verlust unter
  12 % blieb). Gleichmäßig verteilter Verlust (Zufallsverlust) bleibt unauffällig wie bisher. Logzeile
  `bwe … policer=an|aus` mit Grund; Zähler je Messfenster in `GET /api/sfu/leg/{id}` fürs Labor.
- **Anlauf-Regel gestrichen** (junge Quelle: Schritt hinauf rechnet mit der angenommenen Rate; seit Stufe 3 nur bei
  `HORN_BWE=eigen`), samt Test-Einstellung `HORN_ANLAUF`. Im Labor brachte sie weder bei `gcc` noch bei `eigen` etwas
  Messbares (`eigen`: Rückfall zum Anrufbeginn mit Regel 1 von 24 Richtungen, ohne 0 von 24), kostete aber rund 2 s bis
  zur oberen Ebene, auch nach „Kamera an“. Der Anrufbeginn plant bei `gcc` und `eigen` wieder wie vor der Regel (im
  Modell ohne Probing Takt für Takt gleich).

### Geändert – Knoten: Probing Stufe 3 – kürzere Proben in kürzerem Abstand, Anlauf-Regel nur bei `HORN_BWE=eigen` (experimentell)
- **Proben-Abstand:** nach einer gescheiterten Probe 3 s, je weitere × 1,5, höchstens 20 s (vorher 10 s verdoppelnd
  bis 2 min); eine bestandene Probe setzt zurück. Eine frei gewordene Leitung ist damit schneller wieder oben (Modell:
  nach 4 min Enge `h` nach 19 statt 35 s, Gruppe volle Belegung nach 20 statt 104 s). Der Aufschub nach einem echten
  Fehlversuch bleibt als Netz (Probe danach höchstens nach 2 min). Preis: in anhaltender Enge mehr Proben (Modell
  10 min auf 1,0 Mbit/s: 31 statt 7, 1,9–2,5 statt 0,2–0,7 MB Fülldaten).
- **Füllziel** Bedarf × 1,05 statt × 1,15 (mindestens 200 kbit/s Füllung), gefüllt bis zur Zielrate auf der Leitung;
  **Fenster** 0,4–0,6 s statt bis 1,5 s; Nachweis bei `eigen`: der Bedarf (95,2 % der Zielrate) gesendet und bestätigt,
  über mindestens 200 ms. Eine Leitung, die die höhere Ebene mit 5 % Reserve trägt, erreicht sie jetzt auch mit Probing
  (vorher erst mit 15 %).
- **Rampen-Probe** (`eigen`): Hielt GCC die Füllung schon bei halber Füllung an und war die letzte gewertete Probe auf
  dieses Ziel gescheitert, zählt sie sofort als gescheitert, statt wiederholt zu werden.
- **Policer:** Fallen Schritte, die mit einer bestandenen Probe kamen, zweimal in Folge binnen 15 s zurück, zählt das
  als Fehlversuch (Aufschub wächst). Auf einem Token-Bucket-Policer knapp unter der Rate der oberen Ebene bestanden
  die Proben (der Eimer trägt sie), die Ebene fiel nach Sekunden zurück, und das begann immer wieder von vorn (Labor,
  noch vor Stufe 3: 124–212 Rückfälle je Stunde). Im Testaufbau mit Token-Bucket nachgestellt: Dort scheiterten die
  Proben vor Stufe 3 noch; erst die kürzeren, schwächeren Proben von Stufe 3 bestehen, und der Platz fällt 110–120-mal
  je Stunde zurück. Die Regel dämpft das nur (über 10 min zuletzt alle ~2 min). Messzahlen in `gjallarhorn/NODE.md`.
- **Anlauf-Regel** (junge Quelle: Schritt hinauf rechnet mit der angenommenen Rate) gilt nur noch bei `HORN_BWE=eigen`;
  bei `gcc` und `mit` plant der Anrufbeginn wieder wie vor der Regel (im Modell Takt für Takt gleich). Für das Labor
  die Test-Einstellung `HORN_ANLAUF` (`1` an, `0` aus, ohne Wert Standard je `HORN_BWE`). *Seit Stufe 3b ganz
  gestrichen, siehe oben.*
- **Nicht am Gerät geprüft:** alles mit echtem Chromium; gemessen im Testaufbau mit pion-Gegenstelle (Zahlen in
  `gjallarhorn/NODE.md`, Abschnitt „Probing Stufe 3“).

### Behoben – Knoten: Wiederholungen des Absenders gehen nicht mehr an die Empfänger
- Ein sendender Browser wiederholt alte Pakete über RTX – als Antwort auf ein NACK, aber auch zum Füllen und Proben.
  Der Knoten bekommt sie mit der ursprünglichen Folgenummer und leitete bisher **jedes Exemplar** weiter, mit derselben
  Folgenummer an jeden Empfänger. Folgen: 11–17 % mehr Pakete als nötig (im Labor in einem Lauf das Doppelte); der
  Empfänger verwirft das Doppel, ohne es zu zählen oder zu bestätigen – die Schätzung des Knotens hielt das für Verlust
  und nahm die Bildqualität zurück, obwohl die Leitung frei war; dazu gerieten die Folgenummern durcheinander
  (Schlüsselbild nach einem Schichtwechsel auf einer schon vergebenen Nummer, Versatz während eines ausgelassenen Bildes
  eins zu weit – der Empfänger verwirft dann echte Pakete).
- Jetzt gleicht jede Quelle vor der Verteilung mit einem Fenster der letzten 1024 Folgenummern ab
  (`gjallarhorn/internal/fwd`): Das erste Exemplar geht durch, jedes weitere wird verworfen und gezählt. Das gilt für
  Bild und Ton, auf der Brücke zwischen Knoten und für Füllpakete des Absenders. Wiederholungen zählen auch nicht mehr
  in die Rate und Bildrate einer Schicht.
- **Nachsendungen kommen an der richtigen Stelle an:** Ein Paket, das auf dem Weg zum Knoten verloren ging und per NACK
  nachkommt, trägt jetzt immer die Folgenummer seiner Lücke – auch wenn der Knoten inzwischen Bilder ausgelassen
  (Kacheln mit halber Bildrate) oder bis zum Schlüsselbild verworfen hat. Bisher bekam es in diesen Fällen eine schon
  vergebene Nummer und ging verloren; ein verspäteter Rahmenanfang konnte außerdem das laufende Bild abbrechen oder
  einen Schichtwechsel auf ein Bild auslösen, dessen Rest schon vorbei war. Ist die Stelle nicht mehr bestimmbar
  (älter als rund 1,5 s auf der hohen Schicht), wird das Paket verworfen und gezählt, statt eine Nummer doppelt zu
  vergeben.
- Springt die Folge einer Quelle weit (lange Unterbrechung, Brücke nach einer Pause), setzt der Abgleich neu auf, ohne
  ein Paket zu verwerfen – auch wenn sie nach einem Umlauf knapp hinter dem alten Stand beginnt; springt sie
  rückwärts, zählt der Ausgang lückenlos weiter. Nachsendungen, die älter als das Fenster sind, gelten nie als neue
  Folge. Ein Schichtwechsel vergibt keine Nummer (und keine PictureID) noch einmal, die schon ein nachgesendetes
  Paket trägt.
- Neue Zähler: `GET /api/stats` → `dups`, `too_old`, `late`, `late_dropped`; je Bein `sources[]` (je eingehender Spur
  `pkts`, `dups`, `too_old`, `late`) und `late_dropped`; Protokollzeile `bein zu … doppel=… alt=… spaet=…
  spaet_verworfen=… grund=…` (der Grund steht jetzt am Ende). Kosten im Weiterleiter: rund 20 ns je Paket, keine
  Allokation. Einzelheiten und Grenzen: `gjallarhorn/NODE.md` („Doppel und Nachzügler“).
- **Nicht am Gerät geprüft:** Dass Browser Wiederholungen so schicken und behandeln, ist am Code von pion und libwebrtc
  gelesen und passt zu den Labordaten; gemessen ist die Wirkung bisher nur mit der Test-Gegenstelle.

### Neu – Knoten: eigener Stau-Detektor liest mit (experimentell, schreibt nur mit)
- Mit `HORN_BWE=mit` liest auf UDP-Beinen ein eigener Stau-Detektor die transport-cc-Rückmeldungen neben pion-GCC mit
  und schreibt sein Urteil ins Log: eine Zeile `bwe` je Zustandswechsel (frei, Warnung, Stau), Zusatzfelder in der
  Zeile `probe` (Urteil sofort und nach einem kurzen Nachlauf – die Zeile kommt dafür bis zu 1 s später) und Zähler
  unter `GET /api/sfu/leg/{id}` (`"bwe"`). **Er entscheidet nichts**; Schichtwahl, Schätzung und Proben bleiben, wie
  sie sind. Standard ist `HORN_BWE=gcc`: Dann ist der Mitleser gar nicht eingebaut.
- Wozu: pion-GCC senkt sein Ziel auf freier Leitung gelegentlich in einem Zug weit unter die Senderate (in den
  Messläufen z. B. von 25 000 auf rund 1400 kbit/s), und der Knoten fällt dann grundlos eine Ebene zurück. Der Detektor
  soll zeigen, ob ein eigenes Urteil aus Schlange und Verlust dort richtig liegt, bevor es etwas entscheiden darf.
  Verfahren, Zeilen und bekannte Grenzen: `gjallarhorn/NODE.md`.

### Neu – Knoten: eigener Stau-Detektor entscheidet mit (experimentell, `HORN_BWE=eigen`)
- Neuer Schalterwert `HORN_BWE=eigen` (Standard bleibt `gcc`, unverändert): Der eigene Stau-Detektor wertet die Proben
  und darf einen Rückfall verhindern, den nur pion-GCC verlangt.
  - **Proben:** Das Stausignal von GCC hält nur noch die Fülldaten an. Ob die Probe bestanden ist, entscheidet der
    Detektor nach einem kurzen Nachlauf: gescheitert bei Stau; bestanden nur ohne Stau **und** mit Durchsatz-Nachweis
    (mindestens 87 % der Zielrate wurden wirklich gesendet – das ist der Bedarf der Ebene ohne die Reserve von 15 % –,
    der Empfänger hat davon im selben Zeitraum mindestens 95 % bestätigt, und das Bestätigte deckt den Bedarf); sonst
    unklar – dann wird ohne Wartezeit wiederholt, höchstens dreimal in Folge. Hielt GCC die Fülldaten schon in der
    Rampe an (halbe Füllung), zählt bereits die zweite solche Probe in Folge als gescheitert – auf enger Leitung
    folgte sonst eine dritte mit voller Füllung, die selbst eine Schlange baute. Proben scheitern auf freier Leitung
    seltener grundlos; auf enger Leitung bleibt es dabei, dass keine besteht.
  - **Schichtwahl:** Fällt das GCC-Ziel unter die Senderate, während die jüngsten Rückmeldungen keine Schlange und
    keinen neuen Verlust zeigen, bleibt die Ebene – solange das in jedem Takt so bleibt und das Ziel wieder steigt.
    Zeigt die Leitung den Stau, gilt das Signal von GCC sofort, wie bisher. Der Detektor nimmt von sich aus keine
    Ebene zurück.
  - **Halten nach bestandener Probe:** 3 s lang nach einer bestandenen Probe nimmt das GCC-Ziel allein die neue Ebene
    nicht zurück – nur ein Zeichen des Detektors (Schlange an der Spitze; gestiegener Verlust erst ab 1,2 s nach dem
    Schritt, weil das Schlüsselbild der neuen Ebene einen kurzen Puffer überläuft). Vorher bestand die Probe gegen
    GCC, und die Ebene war 0,2 s später wieder weg (Leitung mit 1400 kbit/s und 20 ms Puffer). Grenze: Ein Einbruch
    gleich nach dem Schritt, der sich nur als Verlust zeigt, wird bis zu 1,2 s später behandelt.
  - **Schlüsselbild in einer laufenden Widerlegung:** Ein Schlüsselbild geht als Bündel hinaus und zeigt auf einer
    Leitung mit Ratengrenze einen Takt lang eine Schlange. Die Widerlegung übersteht diesen einen Takt jetzt, wenn
    das Bein das Bündel selbst gesendet hat und der Detektor sonst nichts zeigt; vorher endete sie daran, und die
    Ebene fiel grundlos (am Testaufbau rund jede zweite Widerlegung auf einer Leitung knapp unter der oberen Ebene).
  - **Neue Logzeilen** (bei `mit` und `eigen`; bei `gcc` unverändert): `schicht <bein> platz=… h>m grund=…` je
    Rücknahme einer Ebene mit Grund, bei `eigen` dazu `bwe <bein> widerlegung=beginn|ende art=spitze|halten …` je
    Widerlegung (am Ende mit Grund und Dauer). Zähler `held` und `bursts` neben `refuted` unter
    `GET /api/sfu/leg/{id}`.
- Detektor (auch bei `HORN_BWE=mit`): Verlust ohne Verzögerung meldet er nicht mehr als Stau – Zufallsverlust von
  3–5 % ergibt keine Meldung mehr, die ersten 3 s eines Beins zählen beim Verlust nicht, und aus `stau` kommt er auch
  bei dauerhaft 4–5 % Verlust wieder heraus. Schwerer anhaltender Verlust (Policer) wird weiter als Stau gemeldet, nur
  etwas später (nach rund 1,5 s statt 0,9 s).
- **Fund dabei:** Wiederholt der sendende Browser zum Füllen alte Pakete über RTX, leitete der Knoten sie ein zweites
  Mal mit derselben Folgenummer weiter – für pion-GCC sah das wie Verlust aus. Behoben durch den Abgleich im
  Weiterleiter (oben): Bei 25 % Wiederholungen bleibt das GCC-Ziel jetzt bei rund 1400 kbit/s statt bei 134 – bei
  jeder Stellung des Schalters. Die Zähler `sent.dup` und `dup_unacked` (`GET /api/sfu/leg/{id}`) bleiben als
  Messwert und sollten 0 sein. Der Versuch, solche Pakete bei `eigen` an pion-GCC vorbeizuleiten, ist entfernt (er
  wirkte nicht).
- **Grenzen** (Einzelheiten in `gjallarhorn/NODE.md`): Die Widerlegung kann einen echten Engpass übersehen, wo die
  Leitung ihn nicht als Schlange zeigt – Puffer unter 10 ms bei wenigen Prozent Überlast, Verlust, der schon länger
  als rund 10 s anhält, Policer mit 10–12 % Verlust. Die Ebene bleibt dann länger als bei `gcc` (bis das GCC-Ziel
  nicht mehr steigt, längstens 15 s). Mit echtem Browser ist `eigen` noch nicht gemessen.
- **Gemessen am Testaufbau** (Test-Gegenstelle hinter einer nachgebildeten Leitung, `eigen` gegen `gcc`): auf freier
  Leitung mit Jitter und kurzen Pausen kein grundloser Rückfall mehr (`gcc` 12 in 31 min), obere Ebene 95–96 % statt
  83–89 % der Zeit; der Beginn einer Enge wird gleich schnell behandelt (0,4 s). Auf einer Leitung knapp unter der
  oberen Ebene 687 statt 547 von 720 s auf der mittleren Ebene – dafür 46 statt 31 Proben und 2,0 statt 1,1 MB
  Fülldaten. Liegt die Leitung knapp über der oberen Ebene, verlässt `eigen` sie 0,8–1,2 s später als `gcc`.
- Regeln, Zeilen, Messwerte und Grenzen: `gjallarhorn/NODE.md`.

### Neu – Knoten: Probing mit Fülldaten vor dem Hochschalten (experimentell)
- Bisher war auf UDP der Schichtwechsel selbst die Probe der Leitung: Trug sie die höhere Ebene nicht, kostete das
  ein Schlüsselbild, den Rückwechsel und kurz verdeckten Ton, und der Aufschub (8 s … 5 min) begrenzte nur die
  Häufigkeit (Modell: 7 Fehlversuche in 10 min auf einer Leitung zwischen zwei Ebenen). Jetzt füllt der Knoten die
  Leitung vor einem Schritt nach oben für gut eine Sekunde mit wertlosen RTP-Padding-Paketen auf die Rate, die der
  Schritt bräuchte. Meldet GCC dabei keinen Stau, wird der Schritt freigegeben; sonst bleibt alles, wie es ist – kein
  Schlüsselbild, kein Wechsel.
- Zahlen aus dem Modell, je 10 min: 1:1 auf zu enger Leitung 1 statt 7 Fehlversuche bei 7 Proben (0,2–0,7 MB);
  Gruppe mit 4 Sendern und Sprecherwechsel auf enger Leitung 0–3 statt 38–65 Fehlversuche bei 7–11 Proben, 3–4 s
  statt 13–18 s über der Leitung. Auf freier Leitung mit Stau-Schüben alle 10–30 s kostet jede Rückkehr auf die obere
  Ebene eine Probe (27 Proben, 3,8 MB; Anteil auf der oberen Ebene 74 % statt 37 %); kommen die Schübe seltener
  (alle 45–90 s), geht es ohne Probe zurück wie bei „aus“.
- **Nach zwei Laborrunden (10./11.11.) – Probing auf freier Leitung:** Dort scheiterten 16–54 % der Proben fälschlich
  (`fail:gcc`), und das Bild blieb nach einem gewöhnlichen Rückfall bis 279 s auf der mittleren Ebene (ohne Probing
  4–6 s); die obere Ebene kam zu Anrufbeginn später (12,8 s statt 8,8 s).
  - Ursache gefunden und nachgestellt: pion-GCC klemmt sein Ziel nahe der Rate des letzten Rücksprungs auf das
    1,5-Fache der empfangenen Rate – ohne Stau, ausgelöst von den Fülldaten selbst. Die Probe wertet jetzt selbst aus,
    ob die Leitung staut (Vergleich des Ziels mit der eigenen Senderate, Überlast laut Laufzeit-Messung, Verlust
    gegenüber dem Stand vor der Probe, eigene Warteschlange); ein einzelner Hinweis wird über die nächsten Takte
    bestätigt oder ausgeräumt. Bleibt das Ergebnis unklar, wird die Probe einmal nach 2 s wiederholt, erst dann zählt
    sie als gescheitert. Dieselbe Klemmung ließ auch den Wechsel nach bestandener Probe scheitern – behoben (nur mit
    Probing).
  - Freier Versuch: Fällt ein Platz von einer Ebene zurück, die er mindestens 30 s gehalten hat, geht er einmal ohne
    Probe wieder hinauf (zeitlich wie ohne Probing). Der erste Schritt nach oben eines Beins läuft ebenfalls ohne
    Probe. Preis: auf zu enger Leitung ein Fehlversuch zu Anrufbeginn (ohne Probing 7 in 10 min).
  - Füllpakete: Der Ruhe-Wecker liegt bei 100 ms statt 40 ms – auf einem Bein ohne dichten Ton feuerte er bei
    22–25 Bildern/s kurz vor jedem Bild und störte die Laufzeit-Messung.
  - Diagnose: je Probenende eine Zeile im Log des Knotens (Bein-Kurzkennung, Schritt, Zielrate, Ergebnis, Grund,
    Dauer); das Web übernimmt `probe`/`probe_kbit`/`probe_why` in sein Diagnose-Ereignis `layers`
    (z. B. `s3:m3@ab12?fail:gcc,1599k`); Zähler `unclear` und `clamped` unter `GET /api/sfu/leg/{id}`.
  - Nach der dritten Prüfung: Der Vergleich mit der eigenen Senderate zählt die Bytes jetzt wie pion-GCC (mit
    Kopf-Erweiterungen) und nimmt als Schwelle die Senderate selbst statt 87 % davon – mit 87 % lag im Testaufbau
    jeder zweite echte Rücksprung über der Schwelle und hätte als Klemmung gegolten. Die Ausnahme für den Wechsel nach bestandener Probe gilt
    nur noch 3 s nach einem Schritt nach oben; danach reagiert der Knoten auf ein gefallenes Ziel wieder sofort, wie
    ohne Probing. Der freie Versuch zum Anrufbeginn lebt nach einem Wegwechsel des Geräts nicht wieder auf.
  - Anrufbeginn (Laborrunde 3: obere Ebene stabil ab 8,4 s statt 3,0 s): Bis der freie Versuch eines Beins verbraucht
    ist, plant es genau wie ohne Probing (Deckel der Schätzung, Schonfrist, Aufschub); Probing greift erst danach.
  - Modell (pion-naher Ziel-Regler): „eng, dann frei“ – obere Ebene 35 s nach dem Freiwerden (davor: in 6 min nicht);
    Gruppe mit Sprecherwechsel nach dem Freiwerden 104 s (davor: in 6 min nicht; ohne Probing 10 s).
- Nur UDP-Beine mit GCC; TCP-/TLS-Wege bleiben unverändert. Der Abstand nach gescheiterten Proben (10 s bis 2 min)
  gilt je Bein und Zielrate, nicht je Platz; nach einem echten Fehlversuch braucht der nächste Versuch eine
  bestandene Probe. Aufschub und Proben-Abstand überleben einen Wegwechsel des Geräts.
- Füllpakete gehen direkt hinter einem Ton- oder Bildpaket des Beins hinaus, nicht in einem eigenen 5-ms-Takt: Der
  eigene Takt ließ die Laufzeitmessung von pion-GCC auf freier Leitung rauschen (4 ms statt 0,4 ms), und Proben
  scheiterten dort gelegentlich fälschlich (`fail:gcc`, etwa jede 30.; danach 10 s und länger kein neuer Versuch).
  Jetzt in 90 Testläufen auf freier Leitung keine gescheiterte Probe.
- Abwägung: Eine Gruppe mit Sprecherwechsel kommt nach dem Freiwerden einer engen Leitung mit Probing langsamer auf
  die volle Belegung zurück (2 min 15 s bis 2 min 34 s statt 25–44 s), hat dafür in der engen Phase 0–2 statt 9–19
  Fehlversuche. Eine frei gewordene Leitung ist nach gut 2 min wieder oben (gemessen bis 2 min 43 s; ohne Probing
  bis 5 min).
- Bekannte Grenzen: Schritte, die mehr als 1,5 Mbit/s Füllung bräuchten, werden nicht geprobt und laufen wie bisher.
  **Eine Leitung zwischen Bedarf und Bedarf × 1,15 erreicht die höhere Ebene mit Probing nicht** (die Probe prüft
  mit Reserve; Stellschraube `probeBlindAfter`, Standard aus) – Entscheidung nach dem Labor. Offen: Auf Leitungen
  mit Ratengrenze knapp über dem Bedarf scheitern Proben am Testaufbau häufig, obwohl die Leitung trüge (6 Mbit/s
  für einen Schritt mit 1,8 Mbit/s Zielrate: 19 von 24) – ob echte Leitungen sich so verhalten, zeigt das Labor.
- Schalter am Knoten: `HORN_PROBING` (Standard an, `0` = aus – dann verhält sich der Knoten wie zuvor). Datenverbrauch
  rund 0,1–0,15 MB je bestandener Probe von 360p auf 720p. Diagnose: Felder `probe`, `probe_kbit`, `probe_why` im
  Ereignis `layout` (alte Clients ignorieren sie) und Zähler `probes`/`pad_bytes`/`late_dropped` (verworfene Nachzügler, deren Stelle der Ausgang nicht mehr kennt) unter
  `GET /api/sfu/leg/{id}`.
  Einzelheiten in `gjallarhorn/NODE.md` („Probing mit Fülldaten“), Code `gjallarhorn/internal/sfu/probe.go` und
  `internal/fwd` (`Leg.SetPadding`).

### Geändert – Knoten: Anrufbeginn über UDP – obere Ebene nach rund 2 s, dafür ohne Rückfall
- Zu Beginn eines Anrufs schaltete der Knoten oft schon in den ersten 0,4 s auf die obere Ebene (720p), weil deren
  Rate da erst mit 250–300 kbit/s gemessen war (der Kodierer fährt noch hoch). Die Schätzung der Leitung ist in dem
  Moment noch nicht eingeschwungen; der Sprung auf die echte Rate galt als Stau, das Bild fiel nach 0,4–2,4 s zurück
  und kam erst nach 8 s wieder (Labor mit Chromium auf freier Leitung: 46 von 49 solcher Anrufbeginne – unabhängig
  vom Probing, auch am Stand davor).
- Jetzt rechnet der Knoten für den Schritt hinauf auf eine Quelle, die noch keine 2 s sendet, mit ihrer angenommenen
  Rate. Der Anruf beginnt auf der mittleren Ebene, die obere kommt nach rund 2 s und bleibt (Testaufbau mit
  Chromium: Rückfall in 1 von 30 statt 59 von 60 Richtungen). **Verhaltensänderung auch mit `HORN_PROBING=0`.**
  Enge Leitung im Modell (1,0 Mbit/s, 60 s): gleich viele Versuche auf die obere Ebene, mehr Zeit auf der mittleren.

### Behoben – Knoten: im 1:1 über UDP bleibt das Bild auf der mittleren Ebene
- Im Anruf zu zweit über den Knoten bekam der Empfänger dauerhaft nur die mittlere Simulcast-Ebene (640×360), obwohl
  der Sender die hohe schickte und die Leitung frei war. Zwei Regeln der Schätzung standen im Weg
  (`gjallarhorn/internal/sfu/control.go`, Tests `schaetzer_test.go`):
  - **Deckel:** Die Schätzung durfte nur bis `1,6 × gesendete Rate + 300 kbit/s` wachsen. Wer nur die mittlere Ebene
    bekam (≈ 500 kbit/s), blieb bei 1200 kbit/s; die hohe Ebene eines Browsers (≈ 1250 kbit/s, mit Reserve
    ≈ 1430) wurde nie versucht. Auf UDP reicht der Deckel jetzt mindestens bis zum Bedarf des nächsten Schritts nach
    oben – der Wechsel selbst ist die Probe.
  - **Nachlaufendes GCC-Ziel:** Nach dem Hochschalten springt die gesendete Rate, das GCC-Ziel zieht erst über
    Sekunden nach. Das galt als Stau, der Knoten schaltete zurück. Jetzt ist ein Ziel unter der Rate kein Stau,
    solange es nicht fällt und weiter steigt (mindestens 1,5 % je Sekunde, höchstens 15 s). Fällt es oder bleibt es
    stehen, ist das Stau wie bisher.
- Damit echte Engpässe nicht schlechter dran sind: Nach oben geht es nur, wenn das GCC-Ziel mindestens 1,25 × der
  gesendeten Rate ist (sonst wäre ein Stau danach nicht als Fall erkennbar). Scheitert ein Versuch, zählt er als
  Fehlversuch – der Aufschub wächst (8, 16, 32 s … höchstens 5 min, siehe unten) –, und die Schätzung fällt 2 s lang nicht
  unter den Stand vor dem Versuch. Bricht die Leitung ohne vorherigen Schritt nach oben ein, gilt diese Untergrenze
  nicht: Die Schätzung folgt dem Ziel sofort wie bisher.
- Kein Dauer-Pendeln auf einer Leitung zwischen zwei Ebenen: Mit der bisherigen Obergrenze von 32 s kam dort ohne
  Ende alle 32 s ein Versuch nach oben (im Labor 20 in 10 min, jeder mit Schlüsselbildern und kurz verdecktem Ton).
  Der Aufschub verdoppelt sich jetzt bis 5 min (Modell: 7 Versuche in 10 min, danach einer je 5 min). Jede Ebene
  hat ihren eigenen Aufschub – fällt ein Platz nach gescheiterten Versuchen auf die hohe Ebene später tiefer, darf
  er nach 4 s zurück auf die mittlere. Weg ist der Aufschub, sobald die Ebene 30 s gehalten hat (bisher: nach 2 s).
  Hielt ein Versuch länger als 2 s und fällt dann wegen des Budgets zurück, gilt höchstens ein Aufschub von 32 s:
  Eine frei gewordene Leitung bleibt nach einem einzelnen Rückfall nicht minutenlang unten. Diese Regeln gelten für
  alle Wege; auf UDP
  zählt zusätzlich eine gescheiterte Schonfrist als Fehlversuch, auch wenn sie später als 2 s endet.
- Gruppen über UDP: Je Takt geht höchstens ein Platz eine Ebene höher – gingen mehrere zugleich, sprang die Rate um
  die Summe, und ein Stau danach war keinem Schritt zuzuordnen. Kacheln, die aus der Pause dazukommen, zählen nicht
  mit (`TestSchaetzerGruppeEinSchritt`).
- Bei Stau fällt ein Platz auf der hohen Ebene nur noch so weit, wie die Schätzung es verlangt (auf die mittlere,
  wenn sie reicht). Bisher ging es während der Sperrzeit immer bis auf die unterste.
- TCP-/TLS-Beine behalten Deckel und Stau-Erkennung (über das Paketalter); für alle Wege gelten nur der vorige Punkt
  und die Regeln zum Aufschub. Die Felder der
  Ereignisse `layout`/`layers` sind unverändert. Gefunden im Anruf-Labortest („Fund 2“).

### Behoben – Knoten fordert Pakete eines pausierten Bild-Stroms endlos nach
- Hatte ein Bild-Strom Lücken (Verlust-Schub) und sendete das Gerät danach auf diesem Strom nichts mehr (höhere
  Simulcast-Ebene pausiert, Kamera aus), forderte der Knoten die fehlenden Pakete dauerhaft alle 100 ms nach. Das
  Gerät übertrug sie immer wieder neu, was an seiner Senderate zehrte. Der Knoten fordert ein fehlendes Paket jetzt
  höchstens zehnmal nach (rund 1 s, wie die Browser selbst); danach hilft ohnehin nur ein neues Schlüsselbild
  (`gjallarhorn/media.go` `nackGenOpts`, Test `TestUDPNackPausierterStrom`). Gefunden im Anruf-Labortest
  (Android-Sender blieb nach einem Verlust-Schub bei ~30 kbit/s).

### Behoben – geteilter Knoten: Browser eines neu verbundenen Servers erreichen ihn nicht (CORS)
- Wurde ein Server erst verbunden, nachdem der Knoten schon gekoppelt war (oder meldete er Knoten-Anrufe erst später),
  erfuhr der Knoten seine Herkunft erst beim nächsten Verbinden des Steuerkanals. Bis dahin scheiterten die Browser
  des neuen Servers am geteilten Knoten („Kein Knoten erreichbar“). Die Herkunftsliste geht jetzt nach jedem
  Fähigkeiten-Abgleich an die Knoten, sobald sie sich ändert (`saga/fed_horn.py` `sync_origins`,
  Test `tests/horn_herkunft.py`). Gefunden im Anruf-Labortest.

### Behoben – Übergabe über Knoten an ein Gerät, das föderierte Gegenüber sieht/hört nichts
- Nach „Hierher übernehmen“ (z. B. iPhone → Browser) in einem föderierten 1:1 über Gjallarhorn sah und hörte das
  Gegenüber zeitweise nichts, obwohl das neue Gerät sendete. Ursache: Das neue Gerät schickt Frame-Schlüssel und Zustand
  (Kennung am Knoten) in einer Anfrage an alle Endpunkte seiner Liste; ging das alte Gerät in derselben Sekunde, lehnte
  der Server die ganze Anfrage ab (400). Jetzt fallen nur die veralteten Ziele weg (`dropped`, auch zwischen Servern),
  der Web-Client holt dann die Teilnehmerliste neu. Test: `tests/foederation_horn_uebergabe.py`.

### Neu – Block „Unterseiten“ (Liste | Galerie)
- Neuer Live-Block **Unterseiten** (wie Notions Unterseiten-/Galerie-Ansicht, Widget-Art `subpages`): zeigt die direkten
  Unterseiten der Seite als Liste (Symbol + Titel) oder als Galerie (Karten im Raster, Kartengröße S/M/L, auf dem Handy
  zwei Spalten). Kartenbild wählbar: Titelbild der Seite (16:9), erstes Bild im Inhalt (2:3 Hochformat, z. B. Buchcover –
  auch aus Spalten) oder keins; fehlt das Bild, steht das Seitensymbol groß auf einer ruhigen Fläche. Einfügen per
  „/Unterseiten“ (auch „Galerie“, „gallery“, „subpages“, „Kinderseiten“) in Tiptap und Editor.js, Einstellungen im üblichen
  Widget-Dialog. Karten sind Links (Tastatur, Screenreader); leer mit „Unterseite anlegen“.
- Immer mit den Rechten der betrachtenden Person (geteilte Seiten: nur, was ihr Seitenbaum zeigt), Reihenfolge wie im
  Seitenbaum, ohne Papierkorb, Archiv und Vorlagen, höchstens 200 Karten („+ n weitere“). Neue, umbenannte, verschobene und
  gelöschte Unterseiten erscheinen ohne Neuladen.
- Veröffentlichte Seiten: statisch, nur mit Unterseiten, die selbst öffentlich sind – keine privaten Titel oder Bilder.
  Föderation: Fähigkeit `wsubpages1` (IDs und Bilder auf das Heim umgesetzt), ohne sie „nur auf dem Ursprungsserver“.
- Apps: Fähigkeit `subpages1`, Datenformat in `docs/APP-API.md` „Unterseiten als Liste oder Galerie“ (Apps zeigen bis zu
  ihrem Update die Ersatzkarte).
- BookOrbit: Die Sammelseite „Bücher“ zeigt die Buchseiten jetzt als **Cover-Galerie** (Unterseiten-Block, Kartenbild
  „erstes Bild im Inhalt“, Größe M) statt einer Liste; neue Bücher kommen im Seitenbaum nach vorne. Bestehende
  Sammelseiten werden einmalig umgestellt (unveränderte Liste → Galerie; selbst bearbeitete Liste bleibt; selbst gelöschte
  Liste oder Galerie kommt nicht wieder; nie umsortierte Buchseiten einmalig neueste zuerst).

### Behoben – Anrufe über Knoten: Bild pendelte bei Sendern, die eine Schicht nur zeitweise liefern
- Senkte ein Handy nach längerem Anruf (Wärme/CPU) seine mittlere Simulcast-Schicht und lieferte sie nur noch zeitweise,
  schaltete der Knoten des Empfängers ständig zwischen mittlerer und unterer Schicht hin und her; jedes Schlüsselbild
  fraß bei kleiner Rate das Bild (1–4 Bilder/s). Jetzt kommt eine so ausgefallene Schicht erst nach 3 s am Stück zurück,
  bei wiederholtem Flattern nach doppelter Wartezeit (bis 60 s, nach 30 s Stabilität wieder 3 s). Schalten nach unten
  bei Ausfall bleibt sofort, Wechsel wegen der Downlink-Schätzung bleiben wie bisher. Gilt auch über Brücken.
- Diagnose: Das Ereignis `layout` nennt je Wechsel den Grund (`budget`, `gone`, `back`) mit Rate, Live- und Wartezeit
  der Quelle; das Web zeigt ihn im Diagnose-Ereignis `layers` (z. B. `s0:l3@ab12!gone,31k,12.4s,w3s`). Alte Apps
  ignorieren die neuen Felder. Knoten neu ausrollen.
- Hochschalten an der Budget-Schwelle: Fiel ein Platz binnen 2 s nach dem Hochschalten wieder zurück, versuchte der
  Knoten es alle 4 s erneut (je Versuch ein großes Schlüsselbild des Senders). Der Aufschub verdoppelt sich jetzt je
  Fehlversuch (inzwischen bis 5 min, siehe oben) und beginnt wieder bei 4 s, sobald die höhere Schicht hält.

### Behoben – Widgets (Nacharbeit)
- Diagramm „Balken quer“: kurze Kategorien wurden durch eine Rundung der Randbreite gekürzt („Anna“ → „An…“).
- Diagramm-Widget: Die Kontextzeile nennt die Eigenschaften („Summe Menge nach Wer“) jetzt auch, bevor der Einrichten-Dialog
  geöffnet wurde – der Server liefert dafür `x_name`/`y_name` im Ergebnis (`docs/APP-API.md`).
- Anstehendes „ohne Rahmen“: lief 4 px über den Rand der Spalte (Hover-Fläche).
- Diagramm-Ziellinie und Ziel-Feld beim Fortschritt waren in en/es/ru/th als Speicherziel übersetzt („Target“, „Destino“,
  „Хранилище“) – eigener Schlüssel „Ziel##Goal“ (Goal/Objetivo/Цель/เป้าหมาย).
- Kennzahl und Fortschritt aus einer Datenbank liefern den Namen der Quelle (`src_name`, nur mit Zugriff, nie veröffentlicht)
  – die Apps zeigen damit „Rechenart · Quelle“ wie das Web; das Web nutzt ihn für föderierte Kopien (`docs/APP-API.md`).
- Editor.js-Spalten: Karten einer Reihe sind jetzt gleich hoch wie bei Tiptap (Widget als einziger Block einer Spalte).
- Links im Editor öffnen jetzt wie bei Notion mit einem einfachen Klick (externe Links in einem neuen Tab, Seitenverweise
  direkt); Alt- oder Shift-Klick setzt nur den Cursor, Doppelklick oder Ziehen markiert. Bisher ging das nur mit Strg/⌘-Klick.
- Countdown wie in der iOS-App: Ist das Datum vorbei, steht „Ziel erreicht“ statt „Heute“; „seit“ mit einem Datum in der
  Zukunft zeigt „Noch nicht erreicht“. Mit Uhrzeit (automatisch) zählt die Uhrzeit. Auch im Markdown-Export.

### Geändert – Widgets neu gestaltet (Widget-Design-Runde)
- Gemeinsames Gerüst: Kopf mit Symbol und einzeiligem Titel, großer Wert in Textfarbe mit kleiner Einheit, gedämpfte
  Kontextzeile; Akzent nur für Balken, Punkte, Ringe und den heutigen Tag (eigene Farbe färbt auch den Wert). Werte
  brechen nicht mehr um, Größe S/M/L wirkt auf Abstände, Wert, Listen und Raster.
- Je Art: Countdown „42 Tage“ mit Zieldatum; Fortschritt/Kennzahl mit „x von y“, Ziel und Marker über 100 %, Kennzahl
  mit Rechenart und Quelle; Zitat mit Serifen, Zitatzeichen und Quelle („… – Name“), lange Zitate mit „…“; Uhr analog
  mit Stundenmarken, Datum und Zeitzone; Gewohnheiten ohne Überlauf (heute und Quote immer sichtbar, 14/30 Tage als
  Heatmap, offene Kreise im Dunkeln sichtbar); Anstehendes als Agenda mit einheitlichen Symbolen; Wetter-Tage in
  schmalen Karten als Liste; Lesen-Titel zweizeilig.
- Nicht eingerichtet: ruhiger Hinweis „… einrichten“ mit Symbol statt Warndreieck. Einrichten: „Rahmen“ statt
  „Darstellung“ (Diagramm: „Diagrammart“), Felder mind. 32 px, „Fertig“ im mitlaufenden Kopf; am Handy bleibt das Widget
  über dem Blatt sichtbar.
- Spalten: Widgets einer Reihe gleich hoch; Spalten brechen nach der Breite des Blocks um (4 → 2×2, schmal
  untereinander) statt erst am Handy; Spalten-Blöcke mit 3 bis 6 Spalten dürfen breiter als die Textspalte werden und
  haben dieselbe Außenkante (62rem wie die breite Seitenbreite veröffentlichter Seiten, Rand für Kommentar-Knopf und
  Inhaltsverzeichnis), 2 Spalten bleiben bündig zur Textspalte.
- Nacharbeit: Kontextzeilen stehen direkt unter dem Wert statt unten in gestreckten Karten (nur „Wetterdaten:
  Open-Meteo“ bleibt unten), Zitat oben ausgerichtet; Kennzahl ohne Zusatzzeile, die nur den Titel wiederholt;
  Fortschritt/Kennzahl über 100 % in Akzentfarbe statt Grün; Gewohnheiten zeigen in schmalen Karten „letzte 14 Tage“ bzw.
  „letzte 7 Tage“; „Quelle neu wählen“ ist ein Knopf und öffnet Einrichten; Anstehendes (L): Symbol an der ersten Zeile;
  geschützte Leerzeichen zwischen Zahl und Einheit. Untereinander (Handy, schmales Fenster) ~10 px Abstand ohne Platzhalter
  für „+ Block“; die Spalten-Leiste liegt schmal über der Reihe statt über der Karte darüber.

### Geändert – Diagramme (Widget und Datenbank-Ansicht)
- Zeichnung in der echten Breite (Schrift echte 11 px auch in Spalten und am Handy), Höhe nach Größe S/M/L; unter 260 px
  weniger Ticks, unter 180 px kompakt (Gesamtwert und Balken). x-Beschriftungen nach gemessener Textbreite ausgedünnt.
- Eine Reihe = eine Farbe (Blau bzw. Widget-Farbe), auch bei Balken nach Kategorie; Palette nur bei mehreren Reihen und
  Kreis/Ring; echte Optionsfarben (mind. zwei verschiedene) werden übernommen – im Web und auf veröffentlichten Seiten
  gleich. „Andere“/„Leer“ neutral. Werte in Textfarbe, Widget-Farbe färbt.
- Ziellinie: Beschriftung neben der Linie (rechts bzw. über quer liegenden Balken), in schmalen Karten in der Legende –
  nie mehr über einem Balken.
- „Fläche gestapelt“ stapelt (negative Werte nach unten wie beim gestapelten Balken), Achsenbreite aus der längsten Beschriftung, kompakte Achsenzahlen, Beschriftungen nach Platz
  ausgedünnt, Legende als Liste mit „+ n weitere“, eigener Tooltip, Kontextzeile („Summe · 36 Einträge“), Ring mit Gesamtwert.
- „Werte als Tabelle“ in schmalen Karten als kleiner Knopf (für Screenreader benannt).

### Neu – BookOrbit: Markierungen als Seite (Phase 2, nur lesen)
- Buch wählen → Seite „Notizen: <Titel>“ (📖) mit Cover, Autor:in und Link zu BookOrbit, je Kapitel einer Überschrift,
  jeder Markierung als Zitat (Seite, Datum, Farbe aus der Palette) und der eigenen Notiz darunter; Notiz zum Buch und
  Lesezeichen als eigene Abschnitte. „Aktualisieren“ fügt nur Neues an: eigene Ergänzungen und Bearbeitungen bleiben, in
  Saga Gelöschtes kommt nicht wieder, bei BookOrbit Gelöschtes bleibt stehen. Saga schreibt nichts zu BookOrbit zurück.
- Web: Einstellungen → Verbindungen → BookOrbit („Markierungen als Seite übernehmen“), Buch antippen unter „Heute“ und im
  Widget „Lesen“, Seitenmenü „Aus BookOrbit aktualisieren“.
- Server: `GET /api/bookorbit/notes/books`, `POST /api/bookorbit/notes` (Fähigkeit `bookorbit2`, Vertrag in
  `docs/APP-API.md`). Ohne Migration (Zuordnung in `user_kv`, Kennung `data.bo` in den Blöcken). Grenzen: 1000
  Markierungen je Buch (seitenweise abgerufen), Seitengröße, Textlänge, 12 Aufrufe je Minute; Text aus BookOrbit wird
  als Klartext übernommen und bereinigt.

### Neu – BookOrbit: Ablage „Bücher → Buch → Kapitel“, Suche, „Gelesen“
- Sammelseite „Bücher“ (📚, automatisch, gemerkt; umbenennen/verschieben bleibt, gelöscht → neu) mit Übersicht der
  Buchseiten (neueste oben). Alte Notizseiten auf oberster Ebene wandern einmalig hinein, selbst einsortierte bleiben.
- Buchseite (Titel = Buchtitel) mit Kopf, Notiz zum Buch, Abschnitt „Kapitel“ (Verweise in Buchreihenfolge, Teile
  eingerückt, Anzahl Markierungen grau dahinter), „Ohne Kapitel“ und Lesezeichen. Je Kapitel eine eigene Unterseite (📑) –
  auch für Kapitel ohne Markierungen, aus dem Inhaltsverzeichnis des EPUB (Teile mit Kapiteln als Unter-Unterseiten,
  höchstens 150) – mit Kopfzeile „← Buch · Kapitel n von m“, Zitaten und einem Platzhalter, solange sie leer ist.
- Aktualisieren bleibt idempotent: neue Kapitel/Markierungen kommen an die richtige Stelle, gelöschte Kapitelseiten und
  Markierungen nicht wieder, eigene Texte bleiben. Alte Einseiten-Notizseiten werden umgebaut (Abschnitte samt eigener
  Texte in die Kapitelseiten, Titel bleibt).
- Einstellungen: Suchfeld (auch Bücher ohne Markierungen aus der ganzen Bibliothek) und Filter „Gelesen“ (fertig gelesene
  Bücher, zuletzt beendet zuerst); vorhandene Seiten mit „Öffnen“. „Aus BookOrbit aktualisieren“ auch auf Kapitelseiten.
- Server: `GET /api/bookorbit/notes/books?q=&filter=read`, Antwort von `POST /api/bookorbit/notes` mit `chapters`,
  `chapters_added` (Fähigkeit `bookorbit3`). BookOrbit-Aufrufe: `GET /epub/<id>/info`, `GET /books/search`,
  `POST /books/query`. Ohne Migration.

### Behoben – Anrufe über Gjallarhorn-Knoten brachen nach 15 min ab und kamen nicht wieder
- Knoten: Beine der Betriebsart `node` werden nicht mehr nach 15 min abgeräumt (die Grenze gilt nur noch für
  Spiegel-/Bench-Beine). Jedes Bein protokolliert Auf- und Abbau mit Grund (ohne Adressen). Gegen Video-Standbilder bei
  guter Leitung: Hysterese der Simulcast-Schichtwahl (kein Pendeln bei Ratenspitzen, nach unten erst wieder nach 4 s hoch).
- Web: Nach einem Verbindungsverlust baut der Anruf über den Knoten neu auf – den verlorenen Knoten meidet er nicht mehr,
  geplante Versuche werden nicht mehr abgebrochen, Backoff 1/2/4/8/15 s, Hinweis „Verbindung wird wiederhergestellt …“.
  Erst wenn 30 s lang kein Knoten erreichbar ist, wechselt der Anruf auf direkt („Anruf-Knoten nicht erreichbar – direkt
  verbunden“, `POST /api/calls/{id}/direct`, Ereignis `call.topo`); geht auch das nicht (zu viele Geräte), endet er nach
  2 min mit klarer Meldung.
- Server: Die Grenze für Kandidaten-Abrufe gilt über alle Prozesse und antwortet mit 429 + `Retry-After`/`retry_after`
  (bisher ohne Wartezeit – Clients hielten das für „kein Knoten“).
- Föderation: Der Server, dem der Knoten gehört, bestimmt (`horn_req`, Auftrag `dmhorn_lead`): mit „Alle Anrufe über
  Knoten“ laufen 1:1-Anrufe mit Partnern, die seinen Knoten nutzen dürfen, in beide Richtungen über den Knoten – auch wenn
  der Partner anruft. Kann die Gegenstelle das nicht, läuft der Anruf direkt mit Hinweis „Gegenstelle veraltet“.
- Apps: Vertrag in `docs/APP-API.md` („Wiederaufbau und Rückfall auf direkt“, Feature `horn_direct1`) und
  `docs/APP-API-FED.md` 7.6.

### Verbessert – Trilium-Import sieht aus wie in Trilium
- Sammlungen (Bücher) zeigen ihre Unterseiten: Raster/Dashboard als Karten (Anordnung des Dashboards übernommen) mit
  kurzem Auszug, Listenansicht als Liste; andere Ansichten (Kalender, Tabelle …) als Liste mit Hinweis. Leere
  Ordnerseiten und die Sammelseite listen ihre Unterseiten statt des Start-Assistenten (nur beim Import erzeugt, statisch).
- Seitensymbole aus Trilium (`iconClass`, auch über Vorlagen und vererbt) als Emoji, sonst nach Notiztyp; Notizfarben hat
  Saga nicht (im Bericht gezählt). `fullContentWidth` → volle Breite.
- SVG-Bilder erscheinen als Bild – nur serverseitig bereinigt (Positivliste, `saga/svg_clean.py`; zweifelhafte bleiben
  Datei) und wie alle Dateien mit CSP-Sandbox ausgeliefert. Gilt nur für den Import; normales Hochladen unverändert.
- Nicht mehr übernommen: in Trilium zur Löschung vorgemerkte (verwaiste) Anhänge, Ansichtseinstellungen (`dashboard.json`),
  Mermaid-Vorschaubilder (Saga zeichnet das Diagramm selbst, Ansicht „Vorschau“); Inhalt von Sammlungen nicht als Text.
- Anhang-Links im Text bleiben Links (`/files/<id>`) statt Text + doppelter Karte am Seitenende.
- Nummerierte Listen mit Startwert/Zählart, Bildbreite und -ausrichtung, Tabellen-Spaltenbreiten; Code „automatisch“
  wird vorsichtig erkannt (bzw. Sprachname im Absatz davor).
- Zeichenfläche/Relationskarte: Vorschaubild über dem Hinweis, leere Zeichenfläche mit eigenem Hinweis; gespeicherte
  Suche als Hinweis mit Suchtext.
- Importbericht als letzte Unterseite der Sammelseite (dort ein Info-Kasten mit Zahlen und Link), nicht mehr als zweite
  Seite oben; ohne technischen Pfad `_hidden`.
- Editor: Platzhalter „Bildunterschrift“ nur noch am ausgewählten/fokussierten Bild.

### Behoben – Anruf endete beim Wechsel zu einer anderen Seite (Web)
- Ein Anruf (1:1, Gruppe, Knoten, Meeting) bleibt jetzt bestehen, wenn man während des Gesprächs zu Heute, einer Seite,
  Aufgaben, Terminen oder Einstellungen wechselt. Solange ein Anruf läuft oder aufgebaut wird, öffnet die Chat-Seite
  andere Saga-Seiten in einem bildschirmfüllenden Rahmen („Anruf-Hülle“, `static/shell.js`); Anrufleiste, Vollbild und
  Bild-im-Bild bleiben darüber bedienbar. Adresszeile und Titel folgen der Seite, Zurück/Vor funktionieren, „Chats“
  zeigt wieder die Chat-Seite – ohne Neuladen. Nach dem Auflegen bleibt die Seite stehen; der nächste Wechsel lädt
  wieder ganz normal. Im Rahmen klingelt nichts doppelt, und das Verlassen einer Seite dort beendet keinen Anruf.
- Gemeinsamer Navigationshelfer `HK.go(url)` (Seitenleiste, Befehlspalette, Tastenkürzel, Chat-Panel, Desktop-Brücke).
  Links zu fremden Seiten öffnen sich während eines Anrufs in einem neuen Tab; was sich nicht abfangen lässt (Neuladen,
  Adresse eintippen), fragt wie bisher nach.
- Sicherheit: Heute, Seiten und Chats dürfen nur als Rahmen gleicher Herkunft eingebettet werden – und nur, wenn der
  Browser die Anfrage selbst so kennzeichnet (`Sec-Fetch-Dest: iframe`, `Sec-Fetch-Site: same-origin`). Fremde Seiten
  bleiben bei `frame-ancestors 'none'`/`DENY`, ebenso Anmeldung und Admin-Bereich.

### Neu (2.5): Trilium-Import
- **Trilium importieren.** Im Import-Dialog den offiziellen ZIP-Export (HTML oder Markdown) oder die Sicherung
  (`document.db`/`backup-*.db`) ablegen – Saga erkennt beides selbst (ZIP mit `!!!meta.json`, SQLite-Datei am Inhalt).
  Bisher lief ein Trilium-ZIP über den Markdown-Import: Code-Notizen (`.dat`, z. B. Compose-/YAML-Dateien) und
  `!!!meta.json` fielen weg, Baum, Labels und Links blieben ungenutzt.
- Struktur 1:1: eine Sammelseite, darunter der Trilium-Baum in Trilium-Reihenfolge ohne Zwischenseiten (Notiz mit
  Kindern = eine Seite mit Inhalt und Unterseiten), Titel aus Trilium (keine Dateiendungen), Zweig-Prefix als
  „Prefix - Titel“, Klone als Verweisseite (🔗) auf die eine echte Seite. Text mit Überschriften, verschachtelten
  Listen, Aufgaben, Tabellen, Zitaten, Hinweisboxen, Code mit Sprache, Formeln, Toggles und Bildern an ihrer Stelle;
  Code-Notizen genau ein Code-Block mit Sprache aus dem Mime-Typ; Anhänge einmal an ihrer Seite; interne Links und
  Include-Notizen als Seitenlinks; Labels ohne Wert als Tags, übrige Labels/Relationen im Block „Eigenschaften“.
  Canvas, Mind Map & Co. werden Seiten mit Hinweis; gelöschte Notizen, Revisionen und der Systembaum fehlen.
- **Geschützte Notizen** (nur Sicherung `.db`): optionales Trilium-Passwort im Dialog – nur für diesen Lauf, nie
  gespeichert oder geloggt; falsches Passwort → Meldung, nichts angelegt; Fehlversuche gebremst. Ohne Passwort werden
  sie übersprungen (Bericht nennt nur ihre Position).
- Sicherheit: die Datenbank wird nur lesend geöffnet (`immutable`, DEFENSIVE, ohne Trigger/Views/Erweiterungen,
  Zeitlimit); Dateien mit Triggern, Views oder virtuellen Tabellen sowie unbekannte Schemas werden abgelehnt.
- Server: `saga/import_trilium.py` (Zwischenmodell für beide Quellen), `saga/html2blocks.py` (CKEditor-HTML →
  Blöcke). `md2blocks`: eingerückte Unterliste anderer Art (z. B. `*` unter `1.`) bleibt Unterliste. Keine Migration.
  `features`: `import_trilium1`. Tests `tests/import_trilium.py` (Testdaten-Generator `tests/trilium_fixture.py`),
  Browser-Test `tests/browser_import.js` mit `IMPORT_TRILIUM=1`.

### Behoben – Widget einrichten
- Im Fenster „Widget einrichten“ (Wetter, Anstehendes, Lesen) schrumpften die Eingabefelder auf Knopfbreite und zeigten ihren Wert nicht: Der Hinweistext lag als lose Zelle in der Beschriftungsspalte und blähte sie auf. Der Hinweis geht jetzt über beide Spalten.

### BookOrbit: Leseliste unter „Heute“ und Widget „Lesen“ (Phase 1, nur lesen)
- Neue Verbindung **Einstellungen → Verbindungen → BookOrbit** (je Konto, wie Immich): Adresse, Benutzer, Passwort –
  Saga meldet sich einmal an und speichert nur das Refresh-Token (verschlüsselt), nie das Passwort. Status
  („verbunden als …“, „abgelaufen, bitte neu anmelden“), Trennen meldet Saga auch bei BookOrbit ab. Vorschlagsadresse
  per `BOOKORBIT_URL`; interne Server nur mit Freigabe im Admin (SSRF-Schutz wie Immich, keine Weiterleitungen).
- Token-Pflege: BookOrbit rotiert das Refresh-Token bei jedem Erneuern – Saga erneuert atomar je Konto (Sperre in der
  Datenbank, auch bei mehreren Prozessen) und etwa täglich im Hintergrund (`SAGA_BOOKORBIT_REFRESH_S`).
- **Heute** zeigt die Karte **Lesen** (gerade am Lesen mit Cover und Fortschritt, Lesesträhne), nur wenn verbunden.
- Neues Seiten-Widget **Lesen** (`reading`): „Gerade am Lesen“, „Leseziel“, „Lesesträhne“ – immer die Daten der
  betrachtenden Person, nie veröffentlicht oder föderiert. Cover kommen über Saga (`/api/bookorbit/cover/<id>`).
- Apps: `features` `bookorbit1`, Endpunkte `/api/bookorbit/{status,connect,disconnect,reading,cover/<id>}`
  (docs/APP-API.md „BookOrbit“). Datenbank: Migration 35 (`bookorbit_link`).

### Admin: Netz-Karte
- Neuer Bereich **Netz** im Admin: Karte dieses Servers mit verbundenen Saga-Servern (Föderation: Zustand, Version,
  Latenz, letzter Kontakt/Fehler, Fähigkeiten), Gjallarhorn-Knoten (eigene, geteilte, von Partnern freigegebene; TCP/UDP,
  IPv4/IPv6, Latenz, Teilnehmende) und den gerade verbundenen Clients – nur als Anzahl je Betriebssystem bzw. App, ohne
  Namen, Konten oder IP-Adressen. Live über Server-Sent Events, laufende Anrufe als wandernde Lichtpunkte
  (Client → Server → Knoten → Partner), kurze Pulse bei Föderations-Nachrichten, weiches Ein- und Ausblenden;
  `prefers-reduced-motion` ohne Animation, im Hintergrund-Tab pausiert. Tabellenansicht für Tastatur und Screenreader.
- Messungen höchstens alle 60 s im Hintergrund und nur bei offener Karte (`SAGA_NET_PROBE`). Schnittstelle (nur Admin,
  lesend): `GET /api/net`, `GET /api/net/events` im Admin-Bereich.
- Die Kräfte-Simulation (Barnes-Hut) des Seiten-Graphen liegt jetzt in `static/graph-sim.js` und wird von beiden genutzt.

### Chat (Web): Bilder einfügen und Dateien ablegen
- Bilder und Dateien aus der Zwischenablage lassen sich direkt ins Nachrichtenfeld einfügen (⌘V/Strg+V), auch in der
  Mac-Hülle (WKWebView liefert Bilder dort teils nur über `clipboardData.items`). Bildschirmfotos ohne Namen heißen
  `Bild-JJJJ-MM-TT-HHMMSS.png`. Ist Text dabei (z. B. aus Word, das zusätzlich ein Bild des Textes mitliefert),
  wird nur der Text eingefügt; aus dem Finder kopierte Dateien (Text = Dateinamen) werden ohne Text angehängt.
- Dateien lassen sich auf die Unterhaltung ziehen und dort ablegen (sichtbare Ablagefläche). Gleiche Prüfungen wie beim
  Anhang-Knopf (Größe, Videos, höchstens 10 – jetzt mit Hinweis statt stillem Weglassen); nicht beim Bearbeiten und
  nicht in gesperrten oder schreibgeschützten Chats. Gilt auch im Chat-Seitenpanel.

### Titelbild-Galerie
- **Standard-Galerie:** 22 gemeinfreie Gemälde und Holzschnitte (The Met Open Access, CC0) in vier Gruppen – Nordisch,
  Romantik, Holzschnitt, Landschaft. Web: Titelbild → „Galerie …“ (Vorschaustreifen, Titel und Künstler), „Zufällig“,
  „Über dieses Bild“ (Nachweis mit Link zur Quelle).
- **Neue Seiten bekommen ein zufälliges Titelbild** samt empfohlener Position – Seiten, Unterseiten und Datenbanken aus
  Web, Apps, API und MCP sowie Seiten aus Vorlagen ohne eigenes Titelbild (hat die Vorlage eines, gilt dieses). Nicht für
  Datenbank-Einträge, Aufgaben, Teilen/Eingang, Importe, Duplikate, Wiederherstellen und Personen anderer Instanzen.
  Abschaltbar unter Einstellungen → Seiten („Neue Seiten mit zufälligem Titelbild“, Standard an).
- **Admin → Titelbilder:** eigene Bilder hochladen (Prüfung am Inhalt, 1600 px, ohne EXIF/GPS, `STATE_DIR/covers`),
  Titel/Gruppe/Position ändern, aus-/einblenden, entfernen – Seiten, die ein Bild schon nutzen, zeigen es weiter.
- Ausgeliefert unter `/covers/<id>.jpg` (öffentlich, lange zwischenspeicherbar, ETag; auch für veröffentlichte Seiten
  und eigene Domains). Die Apps zeigen Galerie-Titelbilder ohne Update. Neu: `GET /api/covers`, `GET/PUT
  /api/account/pages`, `cover`/`cover: null` beim Anlegen (`docs/APP-API.md` „Titelbild-Galerie“). Galerie-Vorlagen
  dürfen ein mitgeliefertes Bild als `cover` angeben (Reiseplaner: Lake Louise).
- Datenbank-Migration 34 (Tabelle `cover_gallery`).

### Seiten: eigene Änderung nicht mehr als fremd gemeldet
- Mit „Gleichzeitig bearbeiten live“ erschien auf Seiten mit eingebetteter Datenbank „<Name> hat diese Seite geändert ·
  Neu laden“ im eigenen Fenster, sobald der Fokus in einer Zelle stand: das Materialisieren des Live-Stands kam als
  Ereignis auch an den eigenen Tab. Live gebunden gibt es diesen Hinweis jetzt nie (der Inhalt kommt ohnehin live);
  Revision und Titel werden still nachgezogen.
- Eine eingebettete Datenbank ohne eigene Ansichten (`views: null`) erhöhte live schon beim bloßen Öffnen die Revision
  der Seite. Die Ansichten gehen jetzt erst mit der nächsten Änderung am Datenbank-Block mit.
- Nur Eigenschaften/Symbol geändert: `note.changed` trägt `meta: true` (Revision gleich); das Web zieht die
  Eigenschaften still nach statt „Neu laden“ anzubieten. Zellen, Zeilen und Schema der eingebetteten Datenbank ändern
  Revision und `updated` der umgebenden Seite nicht (Test `tests/live_eingebettet.py`).

### Chat: Gerätegrenze beim Koppeln
- Mit 10 Chat-Geräten blieb ein neues Gerät nach „Mit anderem Gerät bestätigen“ hängen. Jetzt prüft der Server die Grenze
  schon beim Anlegen der Anfrage und meldet sie überall gleich (`409 {code: "device_limit", max, count}`); scheitert erst
  die Bestätigung daran, bekommt das neue Gerät `state: "failed"` statt endlos zu warten.
- Web: verständlicher Hinweis mit Knopf „Chats & Geräte öffnen“ (auch schon beim Öffnen der Einrichtung); dort
  „8 von 10 Geräten“ und eine Markierung für Geräte, die seit über 60 Tagen nicht genutzt wurden. Vertrag:
  `docs/APP-API-CHAT.md` „Chat-Geräte: Grenze beim Koppeln“.

### Push: strukturierte Nutzlast, gelöschte Chat-Nachrichten in der Glocke
- **Push-Nutzlast 2:** jede Mitteilung trägt neben `title`/`body` (unverändert) `v`, `lang`, `n`, `group_key` (wie die
  Glocke) und `chat`; `actor` nur, wenn der Satz den Namen ohnehin enthält („Namen zeigen“ an, verschlüsselter Weg).
  Apps können den Satz in ihrer Sprache neu bauen. Abos nehmen optional `lang` (Sprache der App) und `caps: ["update"]`
  an (Migration 33). Vertrag: `docs/APP-API.md` „Push-Nutzlast 2“.
- **Glocke:** Wird eine Chat-Nachricht für alle gelöscht (auch mehrere, Admin-Grabstein, föderiert), sinkt der Zähler
  des Eintrags bzw. verschwindet er; neues Live-Ereignis `notification.changed`; war er ungelesen, passen Geräte mit
  `caps: ["update"]` (neue Android-App; Browser bewusst nicht) die gezeigte Mitteilung still an bzw. entfernen sie.

### Desktop-Hülle: Brücke (Vorbereitung)
- **Brückenvertrag `window.sagaHost`** (`static/host.js`, Vertrag `docs/APP-API-HOST.md`) für die kommenden Desktop-Apps
  (Mac: Web-Oberfläche in `WKWebView`, Windows/Linux: Tauri 2). Erkennung über `SagaApp/…` im User-Agent und den
  Nachrichtenweg der Hülle, Fähigkeiten meldet die Hülle selbst. Im Browser ändert sich nichts.
- In der Hülle meldet das Web die Ungelesen-Zahl der Glocke (Dock/Tray), stößt nach Änderungen an Aufgaben, Terminen
  und Seiten das Neuladen der Widgets an (höchstens alle 10 s), gibt fremde Links an den Systembrowser und zeigt
  Live-Mitteilungen nur über die Hülle, wenn sie keinen eigenen Push-Kanal hat (mit Bereichen und Ruhezeiten). Kein
  Browser-Abo in der Hülle – keine doppelten Mitteilungen.
- **Deep-Links** `saga://…`/`hlidskjalf://…` → Web-Routen festgelegt; neu `/notes?v=tasks&new=task` öffnet die Aufgaben mit
  fokussierter Eingabe „Neue Aufgabe“.
- **Offline-Seite** `static/offline.html` (eigenständig, CSP-konform, Hell/Dunkel, fünf Sprachen); der Service Worker
  zeigt sie, wenn eine Seite gar nicht lädt.
- Doku `docs/APP-API-HOST.md`: `saga://new?db=…`/`?parent=…` beschreiben jetzt, wie die Mac-Hülle anlegt (Vorgaben über
  `GET /api/app/rows/<db>`, Anlegen über die Web-Sitzung mit `POST /api/notes`; kein `hk_`-Endpunkt zum Anlegen).

### Web: Design-Runde (ruhiger, einheitlicher)
- **Seitenleiste ausgeblendet:** Sie klappt nur noch am linken Rand bzw. über dem Seitenleisten-Knopf auf, nicht mehr beim
  Überfahren der ganzen Kopfzeile (auch rechts bei „Teilen“ und „···“).
- **Anmeldung:** Wer abgemeldet `/chats` aufruft, landet nach der Anmeldung wieder in den Chats (vorher auf der Startseite).
- **Chat-Panel:** Der schwebende Marin-Knopf verdeckt den Senden-Knopf nicht mehr; er weicht wie der Chat-Knopf jedem
  rechten Panel.
- **Schwebende Seitenleiste:** Sie bleibt offen, solange die Maus im Bereich der Leiste steht (auch oben über „Saga“ und
  Glocke und unten über dem Kontoknopf) oder ein Menü aus der Leiste offen ist – vorher klappte sie oben und unten zu,
  bevor man klicken konnte.
- **Gesperrte Seite:** Statt der Pille „🔒 Gesperrt“ steht oben nur noch ein stilles Linien-Schloss neben „Teilen“; beim
  Überfahren zeigt es dem Eigentümer das offene Schloss, ein Klick entsperrt.
- **Seite löschen:** Liegt die offene Seite im Papierkorb, öffnet Saga die übergeordnete Seite, bei Seiten auf oberster
  Ebene „Heute“ – statt einer leeren Fläche mit „Wähle links eine Seite“. „Rückgängig“ steht auch nach dem Wechsel bereit.
- **Einheitliche Skalen (Design-Tokens):** Farben, Schriftgrößen und Ecken kommen aus einer gemeinsamen Datei
  (`static/tokens.css`, auch für öffentliche Seiten und den Admin-Bereich) – 7 Schriftstufen statt rund 50 Einzelwerten,
  3 Eckenradien statt 30, eine Farbpalette statt vier. Optisch fast unverändert (Abweichungen höchstens 1 px Schrift bzw.
  wenige px Ecke).
- **Immich-Auswahl:** Die Bildkacheln überlappen sich nicht mehr, wenn das Fenster kleiner ist als das Raster (z. B. im
  Peek einer Datenbankzeile).
- **Glocke gebündelt:** eine Zeile je Unterhaltung statt jeder Mitteilung einzeln – „Jonas Brandt · 3 neue Nachrichten“,
  Gruppen-Chats „Team · 4 neue Nachrichten (von A, B)“, verpasste Anrufe eines Chats als „5 verpasste Videoanrufe ·
  zuletzt 11:13“ mit „Zurückrufen“, Kommentare einer Seite als „Seite X · 3 neue Kommentare“. Ein Klick öffnet und
  markiert alle Mitteilungen der Zeile gelesen; die Zahl an der Glocke zählt Zeilen. „Antworten“/„Zurückrufen“ erscheinen
  erst beim Überfahren oder mit dem Fokus in der Zeile; jede Zeile hat einen vollständigen zugänglichen Namen. API:
  `?group=1`, `group_key`, `ids`, `unread_groups`, Gelesen per `groups` (alles rückwärtskompatibel, docs/APP-API.md);
  Push: verpasste Anrufe eines Chats ersetzen einander („5 verpasste Anrufe“), Kommentare einer Seite sind auf iOS gruppiert.
- **Schnellsuche überall:** Strg/⌘+K öffnet auf „Heute“ und in den Chats dieselbe Schnellsuche wie bei den Seiten
  direkt als Overlay (Seiten, „Zuletzt geöffnet“, „>“-Befehle, „+ Neue Seite“, „Im Web suchen“) statt nach
  `/notes` zu springen; auch der Knopf „Schnellsuche“ der Seitenleiste. Beim Schließen geht der Fokus an den
  Auslöser zurück – ohne vorherigen Fokus nicht mehr an einen längst geschlossenen Menüknopf.
- **Tastenkürzel:** Strg/⌘+/ (im Editor bleibt es das Blockmenü) oder „?“ zeigt alle Kürzel gruppiert (Allgemein,
  Navigation, Seiten und Editor, Chats, Marin), auf dem Mac mit ⌘ ⌥ ⇧; auch im Kontomenü und als Befehl.
  Neu: Strg/⌘+Alt+N legt überall eine leere Seite an.
- **Kontomenü:** „Sprache“ als Untermenü (direkt umschalten), „Tastenkürzel“, „Admin-Bereich ↗“ (nur Admins).
- **Einstellungen mit Navigation links** statt elf Reitern in zwei Zeilen: Konto (Profil & Sprache, Sicherheit,
  Mitteilungen) · Arbeitsbereich (Seiten, Kalender, Lesezeichen) · Verbindungen (Immich, Nextcloud, Apps & Geräte,
  API) · Daten (Mein Backup) · Hilfe. Passwort, Passkeys und Authenticator stehen unter „Sicherheit“, die
  Benachrichtigungen unter „Mitteilungen“. Am Handy erst die Liste, dann der Bereich mit „‹ Einstellungen“.
  Bestehende Links auf einzelne Bereiche funktionieren weiter.
- **Seitenbaum per Tastatur (wie Notion):** Seiten, „Mit mir geteilt“ und Favoriten sind je ein Tab-Stopp (vorher
  2–3 je Zeile, auf /notes erst der ~52. Tab im Seitenkopf); ↑/↓ wandern, → klappt auf bzw. geht zum ersten Kind,
  ← klappt zu bzw. geht zur Elternseite, Pos1/Ende, Enter öffnet, ein Buchstabe springt. Screenreader hören nur den
  Seitennamen („Geteilt“ als Beschreibung), Ebene, Position und auf-/zugeklappt; die offene Seite ist markiert, der
  Fokus bleibt nach dem Neuaufbau des Baums auf derselben Seite. Gilt auch für die Seitenleiste auf „Heute“ und Chats
  (dort führt ↓ im Suchfeld in den Baum).
- **Seitenmenü „···“ aufgeräumt:** fünf Gruppen statt ~22 Einträgen nach Technik – Seite (Favorit, **Link kopieren**
  mit dem vorhandenen Kürzel Strg+L/⌘L, Duplizieren, Verschieben), „Darstellung ›“ (Breite, Schrift mit sichtbarem Haken, kleiner Text,
  Titelbild, Sperre), Verlauf/Graph/KI, Import/Export/Vorlage/Startseite, Archiv/Papierkorb. „Teilen“ und
  „Veröffentlichen“ stehen nur noch im Menü, wo die Kopfzeile keinen Knopf dafür hat (Peek), „Kommentare“ nur, solange
  der Kommentar-Knopf fehlt. Kürzel stehen rechts wie im /-Menü. Board-Karten zeigen beim Datum ein Kalendersymbol.
- **Hell/Dunkel wählbar:** Kontomenü → „Darstellung“ (Automatisch/Hell/Dunkel) bzw. Einstellungen → Konto, oder
  Strg/⌘+Umschalt+L. Gilt je Browser; „Automatisch“ folgt wie bisher dem System. Wirkt sofort ohne Neuladen, auch im
  Chat-Panel und in anderen offenen Tabs, ohne Aufblitzen beim Laden. Öffentliche Seiten folgen weiter dem System.
- **Symbole in Menüs:** Ein eigener Satz Linien-Symbole (gleiche Größe, gleiche Strichstärke, ohne externe
  Bibliothek) ersetzt die bunten Emoji und Zeichen in Seitenmenü „···“, Neue-Seite-Menü, Blockmenü, Kontomenü,
  Spaltenkopf-Menü, /-Menü, Tabellen- und Chat-Menüs. Eigenschaftstypen haben eigene Symbole (Datum ist ein
  Kalenderblatt statt des Tabellen-Zeichens, Mehrfachauswahl ein Etikett statt der Liste), die Ansichts-Reiter ruhige
  Symbole in Grau, die Reiter „Marin | Chat“ Funken und Sprechblase. Emoji bleiben Inhalt (Seiten-Icons, Callouts,
  Reaktionen).
- **Seitenleiste:** Die Chat-Liste auf der Chats-Seite war nur ~1,5 Zeilen hoch („Chats & Geräte“ überlappte) – jetzt
  bis zu 6 volle Zeilen mit eigenem Scrollen. „Zuletzt“ steht nicht mehr in der Leiste (dafür auf „Heute“), „Mehr“ ist
  eine Symbolzeile über dem Konto: Der Seitenbaum hat damit deutlich mehr Platz. Ein Linien-Symbolsatz statt ⌕ ✳ 📦 🗑,
  „Neue Seite“ ohne Kasten, Abschnittsköpfe überall normal geschrieben, Konto mit Initiale statt 👤. Die Zeile „Chats“
  bleibt auf der Chats-Seite stehen (markiert), der Papierkorb ist markiert, solange er offen ist. Im Leistenkopf bleibt
  nur die Glocke; „Chats“ öffnet nicht mehr in einem anderen Tab.
- **Editor ruhiger:** Überschriften 2 im Seiteninhalt sind keine grauen Versalien mehr („ZIEL“ → „Ziel“ in voller
  Größe und Textfarbe). Hinweise (Callouts) sind eine leicht getönte Fläche mit feinem Goldstrich statt einer weißen
  Karte mit Rahmen, Tabellen haben nur noch waagrechte Haarlinien und einen ruhigen Kopf, „+ Tag“ erscheint erst beim
  Überfahren des Seitenkopfs (Tastatur und Touch unverändert), die Kopfknöpfe sind randlos (nur „Teilen“ behält einen
  Rahmen), Überschriften haben etwas mehr Abstand nach oben.
- **Ruhigere Hülle:** Hellmodus „Papier“ (Lesefläche fast weiß, Seitenleiste leicht getönt, feinere Linien; die
  aktive Leistenzeile erreicht jetzt 4,6:1), warme, weiche Schatten statt schwarzer, ein hellerer Hintergrund hinter
  Dialogen, kurze Einblendungen für Menüs, Dialoge, Schnellsuche und Seitenpanels (bei „Bewegung reduzieren“ aus),
  weiche Hover-Übergänge. **Datenbank-Etiketten** sind Pastellflächen mit farbigem Text statt satter Farbblöcke (eine
  Palette mit den Textfarben), auf eingefärbten Karten mit feiner Kante. **Galerie-Karten** sind neutral, die Farbe
  steht nur noch leicht in der Vorschau; ohne Titelbild ist die Vorschau halb so hoch (zwei volle Reihen je Bildschirm).
  Im Dunkelmodus ist die aktive Leistenzeile besser zu sehen. Die öffentliche Seite nutzt dieselben hellen Farben.
- **Handy:** iOS zoomt nicht mehr in Eingabefelder (alle Eingaben auf Touch-Geräten mindestens 16 px, Zoomen bleibt
  erlaubt). Seiten mit Tabelle laufen nicht mehr 8 px seitlich über. Der Seitenkopf steht in einer Zeile mit
  44-px-Knöpfen (Vor/Zurück und Speicherstatus nur am Desktop, „Chat“ als Symbol), der Titel rückt nach oben. Im Chat
  gibt es nur noch einen Kopf, die Eingabe ist breiter, Senden ist ein runder Knopf, die Safe-Area unten zählt nicht
  mehr doppelt; der Status („online“) ist Text statt Pille. Häkchen, Kalender-Pfeile und Chips haben größere
  Trefferflächen ohne Layoutsprung, Seitenleiste und Menüs auf Touch-Geräten (auch Tablets) 44-px-Zeilen.
- **Barrierefreiheit und Bedienung:** „Kommentieren“ wird nicht mehr von Chat- und Marin-Knopf verdeckt. Platzhalter,
  Kalendertage anderer Monate und Zeitstempel in eigenen Chat-Blasen erreichen mindestens 4,5:1; die gewählte Zeile im
  /-Menü, in der Schnellsuche und bei @ hat zusätzlich einen Goldbalken. „Überfällig“ steht mit Warnzeichen und ohne rote
  Pillen da und wird vom Bildschirmleser genannt. Datenbank-Zellen nennen Spalte und Wert („Status: In Arbeit“ statt nur
  „Status“). Marins Antworten werden angesagt; beim Schließen geht der Fokus an den Marin-Knopf zurück; **Strg/⌘+J**
  öffnet und schließt Marin.
- **Handy: Tab-Leiste unten** mit Heute · Seiten · Suchen · Chats (und der KI, wenn sie eingerichtet ist) in
  Daumenreichweite; „Seiten“ öffnet die Seitenleiste, „Suchen“ die Schnellsuche. Oben bleiben Glocke und Konto. Bei
  offener Tastatur und im Chat-Gespräch blendet sich die Leiste aus; von Chats führt jetzt ein Weg zurück zu den Seiten.
- **Teilen und Veröffentlichen in einem Dialog:** „Teilen“ hat zwei Reiter „Personen“ | „Im Web“ (Pfeiltasten wechseln).
  „Teilen“ in der Kopfzeile öffnet „Personen“, der Hinweis „🌐 Öffentlich“ und „Veröffentlichen …“ im Seitenmenü öffnen
  „Im Web“; unter „Personen“ steht „Öffentlich im Web – ändern“, wenn die Seite veröffentlicht ist. Der doppelte rote
  Knopf „Veröffentlichung beenden“ entfällt – der Schalter fragt beim Ausschalten nach. Neu: Knopf „Einladen“ neben Feld
  und Rolle (aktiv mit eindeutigem Vorschlag, Enter lädt den ersten ein). Esc gibt den Fokus an den jeweiligen Auslöser zurück.
### Heute: echter Tagesstart statt Dashboard (Web)
- `/dashboard` heißt im Web jetzt durchgehend **„Heute“** (Seitentitel „Heute · Saga“, Knöpfe und Schnellsuche).
  Oben eine ruhige Begrüßung („Guten Morgen, …“) mit Lagezeile aus echten Daten (Termine heute, überfällige und
  heute fällige Aufgaben), darunter Schnellaktionen mit Kürzeln: **Neue Seite** (N), **Aus Vorlage …** (V, öffnet die
  Vorlagengalerie über `/notes?gallery=1`), **Aufgabe** (T), **Termin** (E) und – wenn der KI-Assistent an ist –
  **Frage …** (M, mit dem Namen der KI; „Frag deine Seiten“ jetzt auch auf Heute).
- Neuer Abschnitt **„Weitermachen“**: die bis zu sechs zuletzt geöffneten Seiten als Karten.
- Lesezeichen kompakt als Zeilen mit getönter Initiale, Ziffern 1–9 nur beim Überfahren oder per Tastatur; ruhige
  Abschnittsüberschriften. Kopf wie auf Seiten und Chats (Glocke, Konto in der Seitenleiste); die eigene Suche, die
  zweite Glocke, die Kontobox und die Kürzelzeile entfallen. Admin-Bereich über das Kontomenü, Strg/⌘+K öffnet die
  Schnellsuche, „/“ die Suche der Seitenleiste. Die Websuche (SearXNG) wandert vom alten Suchfeld in die Schnellsuche: Zeile „Im Web suchen: …“ (Enter), die Treffer stehen direkt in der Liste (Host, Ausschnitt, Sofortantwort, „Mehr laden“), Tippen führt zurück zu den Seiten. Barrierefreiheit: Sprunglink „Zum Inhalt“, eine Kopfzeile, H1 „Heute“.
### Seiten (Tiptap): leere Seite als Einladung
- Unter einer neuen, leeren Seite steht leise „Einfach losschreiben – oder starten mit:“ mit Vorlage aus der Galerie,
  Datenbank (neue Datenbank direkt in der Seite), Importieren und – wenn der KI-Assistent an ist – „Mit … entwerfen“.
  Die Liste verschwindet mit dem ersten Zeichen und kommt wieder, wenn die Seite wieder leer ist; im leeren ersten
  Absatz wählen ↑/↓ einen Eintrag, Enter startet ihn, Esc blendet aus. Datenbanken, Einträge und Nur-Lesen zeigen nichts.
- **Fokus und Bildschirmleser (2. Runde):** Gemeinsamer Fokus-Helfer für Panels: Die Schnellsuche hält den Fokus im
  Dialog, Esc schließt sie überall darin, danach steht der Fokus wieder am Auslöser; Kommentar- und Chat-Panel holen den
  Fokus und geben ihn zurück (Esc im Chat-Panel schließt es auch, wenn der Fokus im Chat steckt). Menüs und die Glocke
  schließen, wenn man per Tab hinausläuft. Board-, Listen- und Galerie-Einträge öffnen auch per Leertaste, nach dem
  Schließen steht der Fokus wieder auf der Karte; Board-Spalten sind benannte Gruppen, Ansichts-Reiter melden ihren
  Zustand, Tabellen haben einen Namen und melden die Sortierung. Das Inhaltsverzeichnis rechts lässt sich per Tastatur
  bedienen, das /-Menü nennt saubere Namen, die offene Seitenleiste am Handy sperrt den Inhalt dahinter, Meldungen werden
  zuverlässig angesagt und verschwinden nicht, solange Maus oder Fokus darauf sind. Weiche Scroll-Animationen beachten
  „Bewegung reduzieren“. Überschriften: Aufgaben, Termine, Papierkorb und Chats haben eine H1; Chat-Kopf und Anmeldung
  (Fehler am Feld) für Bildschirmleser verbessert; Textfelder mit deutlicherem Fokusrahmen.

### Anrufe (Web): ruhigere Anruf-Bühne
- Weiche Vignette statt Flächenschwarz, Name etwas größer, Glasknöpfe (Auflegen in Rot mit leichtem Schein),
  Knöpfe oben rahmenlos; Fokusrahmen im Anruf in Gold statt Blau (das Anruffenster bleibt auch im hellen Thema dunkel).
- Ausgehender Anruf: langsamer Ring-Puls am großen Profilbild, solange es klingelt (aus bei „Bewegung reduzieren“);
  der Puls beim eingehenden Anruf nutzt denselben Stil.
- Eigenes Bild ohne harten Rahmen; bis das Kamerabild läuft bzw. bei ausgeschalteter Kamera steht dort die eigene
  Initiale, unten rechts das Etikett „Du“ bzw. „Du · Kamera aus“.

### Galerie: Vorlage „Familien-Wiki“
- Neue Vorlage (Persönlich) für die eigene Familie: Datenbank **„Familienmitglieder“** mit Generation, Spitzname,
  Geburts- und Sterbedatum, Geburts- und Wohnort, Beruf, Familienzweig und den Verknüpfungen **Eltern** und
  **Partner/in**. Alter, nächster Geburtstag, „Wird“ und „Noch (Tage)“ rechnen Formeln aus (am Geburtstag selbst 0 Tage).
- Startseite mit Kennzahlen (Familienmitglieder, Erinnerungen, Geburtstage in 60 Tagen), wechselndem Familien-Gedanken,
  Schaltflächen „Person hinzufügen“ / „Erinnerung festhalten“, den nächsten Geburtstagen, den neuesten Erinnerungen,
  einem Board **nach Generationen** (Verstorbene grau) und großen Karten aller Personen, eingefärbt nach Generation.
  Ein Titelbild oder das erste Foto auf der Seite einer Person wird zum Kartenbild.
- Datenbank **„Erinnerungen“** (Fest, Reise, Meilenstein, Tradition, Alltag) mit Galerie, Zeitleiste und „Mit dabei“ –
  die Erinnerung erscheint automatisch auf den Seiten der Personen. Seitenvorlagen für Person und Erinnerung,
  Anleitungsseite „So funktioniert's“, Beispielfamilie (in 5 Sprachen).
- Vorlagen allgemein: Die Gegenspalte einer zweiseitigen Verknüpfung wird in Ansichten, die bewusst Eigenschaften
  ausblenden (Karten, Board, Listen), gleich mit ausgeblendet; Tabellen ohne Ausblendliste zeigen sie weiter.

### Chats (Web): Chat-Liste in der Seitenleiste, Unterhaltung in voller Breite
- Auf der Chats-Seite steht die Liste der Unterhaltungen jetzt als Abschnitt „Chats“ in der Seitenleiste (Suchfeld,
  „+ Neu“, Name mit Zahl der ungelesenen Nachrichten, „Chats & Geräte“), unter Heute, Aufgaben und Termine. Die eigene
  Listenspalte entfällt, die Unterhaltung nutzt die ganze Breite. Viele Chats scrollen im Abschnitt, Seitenbaum und „Mehr“
  bleiben darunter stehen. Ist die Seitenleiste eingeklappt, schwebt sie beim Überfahren des linken Rands herein wie auf
  den Seiten. Auf dem Handy und im Chat-Panel bleibt die Listenspalte wie bisher.
- Die Seitenleiste ließ unten den Papierkorb unter dem Benutzerknopf verschwinden (Auffüll-Abstand wurde überschrieben) – behoben.

### Chats (Web): Chat-Panel neben Seiten und Heute, schnell antworten, Seiten teilen
- **Chat-Panel rechts:** Ein Chat-Knopf unten rechts (neben dem KI-Knopf, mit Zahl der ungelesenen Nachrichten) öffnet
  die Chats als Panel – auf Seiten und auf „Heute“, ohne die Seite zu verlassen. Ist der KI-Assistent an, wechseln die
  Reiter „Marin | Chat“ oben im Panel zwischen beiden. ↗ öffnet die volle Chat-Ansicht. Das Panel lädt die echte,
  Ende-zu-Ende-verschlüsselte Chat-Ansicht in kompakter Form; Anrufe klingeln weiter im Hauptfenster.
- **Schnell antworten:** Neue Chat-Nachrichten zeigen einen Hinweis mit „Antworten“; auch Chat-Einträge in der Glocke
  haben „Antworten“. Beides öffnet die Unterhaltung im Panel, die Eingabe ist sofort bereit.
- **Seiten und Chats verbinden:** Im Seitenmenü (…) gibt es „In Chat teilen …“ – Chat wählen, der Seitenverweis steht
  dann in der Eingabe. Nachrichten mit Seitenverweis zeigen eine Vorschaukarte (Symbol, Titel, zuletzt geändert; nur mit
  eigenem Zugriff); ein Klick öffnet die Seite im Hauptfenster. Der Knopf „💬 Chat“ einer Seite öffnet ihren Chat im Panel.
- Die Benachrichtigungsliste klappt nach rechts auf, wenn die Glocke links in der Seitenleiste sitzt (lief vorher aus dem Bild).
- Auf dem Handy bleibt alles wie bisher in der vollen Chat-Ansicht.

### Anrufe (Web): kleines Fenster
- Das verkleinerte Anruffenster lässt sich mit Maus oder Finger frei verschieben (auf freier Fläche ziehen); die Stelle
  bleibt gemerkt und passt sich an, wenn das Browserfenster kleiner wird.
- Anrufe über den Knoten: im kleinen Fenster war das Video nur ein schmaler Streifen und das eigene Bild lag mittendrin -
  jetzt füllt das Video das Fenster, das eigene Bild sitzt unten rechts.
- Ein Gegenüber (1:1) und das kleine Fenster zeigen das ganze Bild statt eines Zuschnitts: ein Handy im Hochformat
  bleibt hoch, statt oben und unten abgeschnitten zu werden.
- Chats mit Seitenleiste: die Seite war breiter als das Fenster (lief seitlich hinaus).

### Seiten (Web): Aufbau wie Notion
- Die Seitenleiste gibt es jetzt auch auf **Heute** (Startseite) und **Chats**: gleicher Seitenbaum, Favoriten,
  Zuletzt, Suche, Ein-/Ausblenden (Strg/⌘+\\) und Herein-Schweben am linken Rand; Klick auf eine Seite öffnet sie.
  „Chats“ öffnet sich im selben Fenster statt in einem neuen Tab.
- Breite Fenster: Seitenleiste in voller Höhe mit leicht abgesetztem Hintergrund, oben darin Saga, Chats, Glocke und
  Konto (nur Symbole); Zeilen 14 px wie Notion, Suchfeld und „Neue Seite“ schlichter. Rechts nur die Seite, ihr Kopf
  (Pfad, Teilen, …) bleibt beim Scrollen oben stehen.
- Seitenleiste wie in den Apps: oben **Heute** (Startseite), **Chats** (mit Zahl ungelesener), **Aufgaben** und **Termine**
  (als eigene Ansicht, dieselben Bausteine wie die Seiten-Blöcke), darunter Favoriten, **Seiten**, **Zuletzt** (fünf
  zuletzt geöffnete) und **Mehr** (Schnellsuche, Graph, Archiv, Papierkorb). Nur der Seitenbaum scrollt.
- Konto (Bild, Name, Menü) unten in der Seitenleiste wie bei Notion; die KI-Assistentin schwebt als runder Knopf unten rechts.
- Wetter-Block: eigene Linien-Symbole (Sonne, Wolken, Nebel, Regen, Schnee, Gewitter) statt Emoji – Apples Nebel-Emoji war ein graues Quadrat.
- Markierter Block (Kalender, Tabelle, Bild …) bekommt keinen dauerhaften goldenen Rahmen mehr: nur solange im Editor gearbeitet wird, leicht eingefärbt wie bei Notion.
- Ein-/Ausblenden (Knopf oben links, Strg/⌘+\\) gleitet in 200 ms statt zu springen.
- Zugeklappt schwebt die Seitenleiste beim Überfahren des Knopfs oder des linken Fensterrands als Karte über der Seite
  herein (der Inhalt bleibt stehen) und verschwindet wieder, wenn die Maus sie verlässt; Klick auf den Knopf heftet sie an.
  Nur bei Maus/Trackpad und breiten Fenstern; auf dem Handy bleibt die Schublade. Mit „Bewegung reduzieren“ ohne Animation.

### Chat (Web): Bildansicht mit Zoom und Blättern, Zitat mit Vorschaubild, Weiterleiten im Nachrichtenmenü
- Bildansicht: Mausrad und Spreizen zoomen (bis 8-fach), Ziehen verschiebt, Doppelklick 2,5-fach/zurück; Pfeiltasten,
  Knöpfe und Wischen blättern durch alle Bilder des Chats („n / m“). Werkzeugleiste: Herunterladen, Teilen (wo der
  Browser Dateien teilen kann), Bild kopieren.
- Antwort auf eine Nachricht ohne Text zeigt im Zitat und in der Antwortleiste ein Vorschaubild und „Foto“, „Video“
  oder den Dateinamen.
- „Weiterleiten“ im Menü einer einzelnen Nachricht (derselbe Ablauf wie in der Mehrfachauswahl). Weitergeleitet werden
  jetzt auch große Dateien im Blockformat (bis 100 MB) und Sprachnachrichten, wenn der Ziel-Chat sie annimmt.

### Chat: große Dateien im Blockformat, Größen im Admin verständlich
- Nicht nur Videos: jede Datei über der Anhang-Grenze geht im Blockformat `saga-file/v2` bis „Größte Datei im Chat“
  (früher „Größtes Video im Chat“, gleicher Schlüssel `chat_video_max_mb`). Web: Upload fortsetzbar wie bei Videos,
  Speichern als Strom, große Bilder mit Vorschaubild. In Chats mit anderen Saga-Servern altes Format höchstens 10 MB.
- Admin → Einstellungen → Chats zeigt die aktuelle Anhang-Grenze (`ATTACH_MAX_MB`, nur lesbar). Meldungen sprechen von
  „Datei“ statt „Video“.

### MCP-Server: Token auch über `X-API-Key`
- Eigene Connectoren in Claude (claude.ai, Desktop, Handy) ohne OAuth erlauben nur freigegebene Header-Namen;
  ein selbst gesetzter `Authorization`-Kopf kam nicht an – die Verbindung scheiterte mit 401. Saga nimmt das API-Token jetzt
  zusätzlich über den Kopf `X-API-Key: sga_…` an (Alias `X-Saga-Token`) (gleiche Prüfung, Bereiche und Ratenbremse; ein gültiger
  `Authorization: Bearer` hat Vorrang). Einrichtung in der Anleitung unter „MCP-Server“. OAuth folgt später.
- MCP-Server: Beim `initialize` lehnt Saga eine neuere Protokollversion im Kopf `MCP-Protocol-Version` nicht mehr mit
  400 ab (claude.ai schickt dort schon die neueste), sondern handelt die eigene aus; `2025-11-25` wird auch danach im
  Kopf geduldet. Abgelehnte Versionen stehen als `mcp: Protokollversion …` im Server-Log.
- MCP-Server: Eine **neuere Protokollversion im Kopf** (`MCP-Protocol-Version`, Format JJJJ-MM-TT) wird jetzt auch nach
  der Aushandlung geduldet. claude.ai schickt seit 3.11. `2026-07-28` bei jeder Anfrage; Saga lehnte das mit 400 ab und
  der Connector blieb stehen. Ältere unbekannte oder kaputte Angaben bleiben 400.
- **Live: neues Ereignis `db.rows` {db}.** Ändert sich ein Eintrag einer Datenbank, bekommen es alle mit Zugriff – nicht nur,
  wer die Datenbank gerade offen hat. Eingebettete Datenbank-Blöcke auf anderen Seiten (Apps) laden damit live nach.
  Je Konto und Datenbank höchstens eins je 2 s; beschrieben in `docs/APP-API-LIVE.md`.
- MCP-Server: neues Werkzeug **`get_image`** – Claude kann Bilder aus Seiten ansehen (z. B. Screenshots in
  Fehlermeldungen). Eingabe ist die Datei-ID oder die `/files/<id>`-Adresse aus dem Markdown; die Antwort ist ein
  MCP-Bild-Inhalt (JPEG bzw. PNG bei Transparenz, längste Kante höchstens 1568 px, ohne EXIF/GPS, bei GIF das erste Bild)
  plus Name und Originalmaße. Rechte wie beim Abruf von `/files/<id>` im Browser (eigene Datei oder Datei auf einer Seite,
  die man sehen darf), mit `roots` nur über Seiten in den freigegebenen Bäumen; kein Recht und nicht vorhanden geben
  dieselbe Meldung. Nur PNG, JPEG, GIF und WebP (am Inhalt erkannt), kein SVG. `get_page` nennt die Bilder der Seite
  im Feld `images` (Datei-ID und Bildunterschrift).

### Admin: neue Seite „Diagnose“
- Fehlerberichte, „Diagnose senden“ (Kennung `D-…`), Editor-Diagnose und Anruf-Diagnose stehen jetzt zusätzlich zur
  Log-Zeile im Admin-Bereich unter **Diagnose** – kein `docker logs | grep` mehr nötig. Tabelle mit Zeit, Art, Kennung,
  Client und Kurzfassung (100 je Seite), Filter nach Art und Zeitraum, Suche nach D-Kennung (exakte Treffer oben), auch
  nach Anruf-ID oder Konto-Hash; Detail als formatiertes JSON, **Als Datei herunterladen** (JSONL der Auswahl), **Alle
  löschen**. Nur für Admins (Admin-Port).
- Gespeichert wird genau der Inhalt der Log-Zeile (schon bereinigt, Konto nur als Hash, keine IP-Adressen); die
  Log-Zeilen bleiben unverändert. Aufbewahrung 14 Tage (1–90) und höchstens 50 000 Meldungen, beides auf der Seite
  einstellbar; der stündliche Wartungslauf räumt auf. Die Schalter (Fehlerberichte, Editor-Diagnose, Anruf-Diagnose)
  gelten weiter: aus → es wird nichts gespeichert. Weil die Meldungen jetzt in der Datenbank liegen, sind sie auch in
  den Sicherungen enthalten – samt dem Freitext, den jemand bei „Diagnose senden“ eingibt.
- Schreiben bremst die Anfragen nicht (Puffer, Hintergrund-Schreiben); ein Datenbankfehler dabei lässt die Meldung nie
  scheitern. Datenbank-Migration 32 legt die Tabelle `diag_event` an.

### Seiten: Tiptap ist Standard-Editor (M3)
- Tiptap ist jetzt Standard-Editor; Editor.js ist unter Admin → Allgemein → Seiten noch wählbar („Klassisch“, wird in
  einer späteren Version entfernt). Datenbank-Migration 31 stellt beim Update einmalig auf Tiptap um – bisher hat jedes
  Speichern unter Admin → Allgemein „Editor.js“ abgelegt, auch ohne bewusste Wahl. Wer danach wieder Editor.js wählt,
  behält es; „Jede Person wählt selbst“ bleibt unverändert.
- Bei „Jede Person wählt selbst“ gilt ohne eigene Wahl Tiptap; die Wahl „Editor.js“ wird jetzt ausdrücklich gespeichert.

### Sicherheit: Fix-Runde nach Pentest 2 (Server)
- Föderierte Anrufe: Ein führender Server kann in der Teilnehmerliste keine Teilnehmenden fremder Server mehr
  unterschieben. Endpunkte fremder Personen übernimmt Saga nur, wenn sie zum führenden Server selbst gehören oder
  Mitglied des Chats sind und ihr Server (falls hier bekannt) aktiv verbunden ist; anderes wird verworfen und als
  `call.forged` protokolliert. Personen dritter Server in Gruppenanrufen (sternförmig über den führenden Server) bleiben.
- Föderierte Anrufe: Geräte- und Anzeigenamen anderer Server werden wie andere fremde Namen bereinigt (Steuer-, Bidi- und
  unsichtbare Zeichen, Trennpunkte).
- Sprachumschalter `/lang`: Die feste Konto-Sprache ändert sich nur noch aus dem eigenen UI (`Sec-Fetch-Site`
  same-origin/none, ohne den Kopf wie bisher, z. B. Apps). Ein Link von einer fremden Seite setzt nur das Sprach-Cookie
  dieses Browsers.
- Live mitschreiben über Servergrenzen: Wird eine Verbindung getrennt, schließt Saga sofort die offenen Weiterleitungen
  zu Seiten dieser Instanz (lokale Clients fallen auf das normale Speichern zurück) und lässt deren Abos auf Seiten hier
  fallen, statt sie bis zum Ablauf im Speicher zu halten.
- Admin-Bereich: Hinweis, wenn Anmeldungen ohne `X-Forwarded-For` vom Gateway des Docker-Netzes kommen. Das passiert,
  wenn Docker den Port veröffentlicht und IPv6-Besucher über den Userland-Proxy von Docker kommen: Sie verlieren ihre
  Adresse und teilen sich die Bremse nach Fehlversuchen. Die Anleitung (Abschnitt 3, „IPv6 und Docker“) nennt die
  Abhilfen (Reverse Proxy auf dem Host, IPv6 im Docker-Netz, `userland-proxy`).
- Anleitung: Die Caddy-Vorlage lehnt fremde Hostnamen ab (`:80, :443 { abort }`), statt mit einer leeren Seite und
  Status 200 zu antworten.
### Anrufe über Knoten: weniger Stocken auf TCP/TLS (2.5, Testlabor A1)
- Web: Auf den Wegen TCP und TLS deckelt der Client die Senderate selbst (Kamera `m` 600 bzw. 450 kbit/s, Bildschirm
  900 kbit/s/8 fps bzw. 600 kbit/s/5 fps bis 720p). Steigt die RTT der Bild-Leitung deutlich über ihren kleinsten Wert,
  geht er in bis zu drei Stufen herunter (Hysterese, zurück erst nach 15 s ohne Stau). Die kleine Schicht `l` bleibt auf
  TCP/TLS auch zu zweit an, damit Kodierer und Knoten bei knapper Rate auf sie ausweichen können; vorher sendete sie 0.
  Beim Bildschirmteilen über TCP/TLS sendet die Kamera nur `l`. Die Anruf-Diagnose meldet Stufenwechsel als Ereignis `tx`.
- Web: Der Vergleichswert der RTT ist jetzt die kleinste RTT der letzten 2 Minuten (wie in den Apps), nicht mehr die
  kleinste seit Beginn des Anrufs. Nach einem dauerhaften Routenwechsel ohne Stau (z. B. 20 → 180 ms) blieb die Senderate
  bisher für immer auf der untersten Stufe; jetzt erholt sie sich nach gut zwei Minuten. Die Größen-Deckel gelten für die
  kürzere Seite des Bildes, eine hochkant gehaltene Kamera wird auf TCP/TLS nicht mehr unnötig verkleinert.
- Admin → Anrufe: Ist UDP am Knoten aus oder nicht erreichbar, steht das in der Spalte „Weg“ mit dem Port, den du
  freigeben musst. Beim eingebauten Knoten ist das `HORN_PORT`/udp (Standard 8443), direkt und mit gleicher Nummer, nicht
  über die TLS-Durchreiche. Vorher stand dort fälschlich der Port der Durchreiche.
- Doku: Hinter einer TLS-Durchreiche (Traefik, NetBird) staut sich der Bildstrom im Sendepuffer des Proxys, und die
  TCP-Maßnahmen des Knotens greifen nicht (Schätzung bleibt bei `est=1200`). Gegenmittel ist
  `net.ipv4.tcp_notsent_lowat=16384` auf dem Proxy-Host (`gjallarhorn/NODE.md`, `docs/FELDTEST-GJALLARHORN.md`,
  Vertragsnotiz für die Apps in `docs/APP-API.md`).

### Sicherheit (2.5, Web-Client und Live über Servergrenzen)
- Live mitschreiben über Servergrenzen (`collab1`): Das Heim prüft den Zustand des Eigentümer-Servers jetzt genauso wie
  beim Lesen fremder Seiten (Stufe 1), bevor er an die eigenen Browser geht – Schema, Positivliste für Inline-HTML, Links
  nur `http(s)`/`mailto`, Bilder, Dateien und Vorschaubilder nur aus dieser Seite (`/api/fed/files/…`), Nextcloud-Autor
  nur als Platzhalter. Hält ein Zustand das nicht ein, endet die Live-Weiterleitung und die Seite läuft über Stufe 1.
- Tiptap-Editor: Bild- und Datei-Adressen gelten nur noch, wenn sie aus Saga stammen (`/files/<id>`, Föderations-Proxy) –
  sonst bleibt der Block leer. Eingefügtes Saga-HTML wird vor dem Einfügen entschärft (Bilder, Vorschaubilder, Links).
  Bisher konnte präpariertes HTML beim Einfügen sofort `GET /logout` oder `/lang?l=…` auslösen.
- Link-Marke im Tiptap-Editor: nur `http(s)` und `mailto` (wie der Server), andere Ziele bleiben reiner Text.
- **Abmelden nur noch per POST mit CSRF-Schutz** (Web und Admin-Bereich). `GET /logout` zeigt nur eine Rückfrage
  (ohne Sitzung: weiter zur Anmeldung). Die Apps sind nicht betroffen, sie rufen `/logout` nicht auf.
- Sprachumschalter `/lang`: Mit Anmeldung wirkt er nur noch bei echter Navigation (Formular oder Link), nicht als Bild
  oder `fetch`.
- Live-Awareness: Der Server nimmt `cursor`/`sel` nur als relative Positionen an, `block` nur als Block-ID und `typing`
  nur als Wahrheitswert – auch für Live über Servergrenzen. Ungültiges fällt weg. Das Web verwirft Cursor, die es nicht
  auflösen kann (vorher Fehler „Unexpected case“ bei allen anderen Teilnehmenden).
- Einbetten (`embed.url`) und Nextcloud (`inst`) speichert der Server nur noch mit `http(s)`-Adresse.

### Testlabor 2.11., Web (web-fix1)
- Behoben: Neuer Editor (Tiptap): Enter im Titel einer neuen Seite sprang nicht in den Text (live gebunden hat eine leere
  Seite keinen Block) – jetzt Schreibmarke an den Anfang des ersten Blocks bzw. der leeren Seite, der Absatz entsteht
  erst mit dem ersten Zeichen (keine Scheinänderung). Pfeil runter am Titelende tut dasselbe (beide Editoren).
- Behoben: Peek über „Öffnen“ in einer Datenbank-Zeile schloss nicht mit Esc (Fokus blieb auf dem Knopf, der Datenbank-
  Block schluckt Tasten). Esc im Hauptdokument schließt einen offenen Peek; der Fokus wandert beim Öffnen in den Peek
  und danach zurück zum Auslöser.
- Geändert: „Diagnose senden“ sagt ehrlich, dass nur die automatischen Angaben ohne Inhalte, Titel, Namen und Adressen
  sind; am Freitextfeld steht, dass der Admin den Text so sieht, wie er geschrieben ist (nur Adressen, E-Mail und
  Schlüssel unkenntlich). Anleitung Kap. 12 und APP-API (Wortlaut für die Apps) angepasst.
- Behoben: Live-Cursor und Statuszeile zeigten bei Konten ohne Anzeigenamen englisch „Unknown person (…)“. Der Server
  schickt im Live-Kanal jetzt sprachneutral die pseudonyme Kennung, der Browser zeigt „Unbekannte Person (…)“ in der
  eigenen Sprache; „Aktualisiert – geändert von …“ kommt in der Sprache des Empfängers.
- Behoben: Freigabe entzogen – der Gast sah den Text ohne Hinweis weiter. Jetzt sofort „Kein Zugriff mehr“ (mit dem
  letzten Text zum Kopieren), Editor schreibgeschützt; auch ohne Live (Stufe 1) beim Tippen.
- Behoben: KaTeX-Fehleranzeige (unvollständige Formel) verletzte die CSP (`style-src-attr`); Saga zeigt den Fehler selbst.
- Behoben: Konsolenwarnung „TextSelection endpoint not pointing into a node with inline content“ bei jedem Öffnen einer
  live gebundenen Seite.

### Anrufe: Geräte-Übergabe hin und her (2.5, Phase 1, Feature `handover2`)
- Behoben (Labor: 3 von 10 Übergaben): Ein Gerät, das einen Anruf über einen Knoten abgegeben hatte, konnte ihn bis zu
  3 min nicht zurückholen („token ungueltig: entfernt“). Die Kennung am Knoten trägt jetzt die Beitrittsgeneration
  des Endpunkts (`legs[].gen`, nur Server – der Knoten bleibt unverändert); jedes erneute Beitreten bekommt eine neue
  Kennung, das Entfernen am Knoten trifft nur die alte. Föderiert gilt die Generation des führenden Servers.
- Behoben: Der Rückfall 3 s nach einer Übernahme (`POST …/leave` des alten Geräts) warf ein gerade zurückgekehrtes Gerät
  hinaus. `/leave` nimmt `by` (Gerät, das übernommen hat) und `gen` und trägt nur noch aus, wenn noch dasselbe Bein
  dabei ist und `by` aktiv ist – sonst `{ok, stale: true}`. Das Web schickt beides; im Mesh gibt es den Rückfall jetzt
  auch (nach `handover_s`/2), falls `state.ready` verloren geht.
- Neu: Zwei gleichzeitige Übernahmen desselben Geräts → `409 join_block: "handover_busy"`; ein liegengebliebenes
  `handover`-Bein wird nach dem Abgang zum Begleitgerät und bekommt `call.mod {action: "mute", why: "handover"}`.
- Neu: Schneller Rückwechsel – „Hierher übernehmen“ eines Geräts, das noch im Anruf ist, ist ein Wiedereintritt (statt
  409 `already`); Übernahmen haben einen eigenen Topf (20/min statt 6 Beitritte/min).
- Neu: `POST /api/calls/{id}/promote {device}` – ein Begleitgerät wird Hauptgerät (das bisherige Hauptgerät Begleitgerät); die
  Antwort und `POST …/horn` liefern danach Knoten-Token **mit** Ton-Recht. Das Web baut beim „Hierher übernehmen“ am
  Begleitgerät über einen Knoten das Ton-Bein damit neu auf, bevor es `state.ready` schickt (vorher hörte die
  Gegenseite nach so einer Übernahme nichts). Föderiert als Auftrag `promote` an den führenden Server.
- Neu: „Hierher übernehmen“ auch im vollen Anruf (das ersetzte Gerät zählt nicht mit; Anruf-Objekt `takeover`),
  Hinzufügen bleibt gesperrt.
- Behoben: Kopie eines föderierten 1:1 übernimmt nach einer Übernahme beim führenden Server das neue Hauptgerät
  (`caller_device`/`callee_device` in der Teilnehmerliste).
- Behoben (Labor): Die Kaskade baute die Brücke zu einem Knoten über der Lastgrenze (> 90 %) ab und wieder auf
  (alle ~10 s, Bild/Standbild im Wechsel). Ein voller Knoten behält seine Brücken jetzt bis zu 5 min am Stück (nur neue
  Beine meiden ihn); abgebaut wird bei Ausfall, Leeren oder längerer Überlast.
- Web: das alte Gerät beendet den Anruf auch, wenn es nur über die Teilnehmerliste erfährt, dass es übernommen wurde.
- Anruf-Diagnose: Proben tragen zusätzlich `qcpu`/`qbw` (ms, die der Kodierer durch CPU bzw. Bandbreite begrenzt war),
  `encms`/`decms` (Kodier-/Dekodierzeit je Rahmen), `fdrop` (nicht kodierte bzw. verworfene Rahmen) und `fzms`
  (Dauer der Standbilder) – „Stottern ohne Verlust“ durch Geräte-CPU wird so sichtbar.
- Vertrag für die Apps: `docs/APP-API.md` „Geräte-Übergabe hin und her“. Tests: `tests/anrufe_uebergabe.py` (neu),
  `tests/foederation_anrufe_raum.py`, `tests/anruf_diag.py`, `tests/browser_horn_pingpong.js` (neu; mit Knoten bzw.
  `MESH=1`).

### Fehlerberichte und „Diagnose senden“ (2.5, `clientlog1`)
- Neu: Das Web meldet Programmfehler (`window.onerror`, nicht behandelte Promises) automatisch an den Server – gleiche
  Fehler gezählt statt wiederholt, höchstens ein Bericht je 30 s, der Rest beim Verlassen der Seite. Fehlertexte
  werden im Browser und noch einmal am Server bereinigt: Adressen, E-Mail, Zahlen, IDs, UUIDs, Schlüssel, Zitate und
  Wörter, die weder nach Programm aussehen noch in einer Fehlermeldung bzw. einem Saga-Text stehen (z. B. ein
  Seitentitel), werden Platzhalter; Stacks nur als Funktion + `static/<datei>.js:Zeile:Spalte`.
- Neu: **Einstellungen → Hilfe → Diagnose senden** schickt die letzten 200 Ereignisse des Fensters (Fehler, Antwortcodes
  je Endpunkt-Muster wie `/api/notes/:id`, Ansichtswechsel, Live-Kanal, Speichern ok/Konflikt/offline) und einen
  optionalen Freitext; die Antwort nennt eine Kennung `D-XXXXX` für den Admin.
- Server: `POST /api/client/log` und `POST /api/client/diag` (nur angemeldet, `saga/clientlog.py`). Gespeichert wird
  nichts – je Bericht eine Zeile `clientlog`/`clientdiag` im Server-Log, Konto nur als Hash. Grenzen 16 KB/64 KB,
  10 Berichte/min und 200/Tag je Konto, 5 Diagnosen/h, zusätzlich je IP. Admin-Schalter „Fehlerberichte und ‚Diagnose
  senden‘“ (Allgemein → Diagnose, Standard an). Vertrag für die Apps: `docs/APP-API.md` „Fehlerberichte und Diagnose“.
- Bereinigung: Hostnamen mit beliebiger Endung (z. B. `.family`, `.fritz.box`, `.lan`, `.home.arpa`, Punycode `xn--…`)
  werden am Server und im Browser zu `<host>` (bisher nur bekannte Endungen bzw. im Browser gar nicht), Dateinamen auch
  im Browser zu `<file>`; auch der Freitext der Diagnose maskiert Hostnamen. Programmbezeichner (`org.json.JSONException`,
  `e.target.value`), eigene Skripte (`static/pages.js:120:15`, `pm-editor.js`) und Versionsnummern bleiben lesbar.

### Galerie (2.5): Vorlage „Home-Dashboard“
- Neue Startseite für alles: analoge Uhr, Zitat des Tages, Wetter (ohne Ort bzw. bei ausgeschaltetem Wetter mit Hinweis),
  Schaltflächen für neue Aufgabe/Termin/Tageslog/Projekt/Buch aus Vorlagen, Schnellzugriff als Toggle-Listen in drei
  Spalten, „Heute fällig“ (relativer Filter, Aufgaben-DB als Aufgabenquelle eingerichtet), „Anstehendes“, Termine mit
  „noch X Tage“ (Formel), Wochenplaner (Kalender als Woche), Gewohnheiten-Raster und Tageslog-Board nach Wochentag mit
  Erfolgsquote (Formeln), Projekte mit Fortschrittsbalken (Rollup über die Aufgaben), Leseliste mit Fortschritt,
  Ressourcen-Galerie und Einkaufsliste. Übersetzt in en/es/ru/th.
- „Anstehendes“ zeigt jetzt die Termine und offenen Aufgaben der Vorlage selbst: Vorlagen dürfen in Widget-Quellen
  (`cfg.dbs` von „Anstehendes“) Datenbanken referenzieren, die **dieselbe Vorlage** anlegt (`"$ref:<datenbank>"`, beim
  Anlegen auf die neuen IDs umgebogen). Fremde, bestehende oder numerische IDs bleiben verboten – geprüft im
  Format-Check (`tools/gallery_check.py`: auch Ansicht und Datums-Eigenschaft) und noch einmal beim Anlegen. Die
  Aufgaben-DB ist zwar Aufgabenquelle, „Anstehendes“ liest mit `tasks` aber nur Saga-Aufgaben – keine Doppelungen.
- Wetter fragt beim Anlegen nach dem Ort: Hat eine Vorlage ein Wetter-Widget ohne Ort und ist Wetter eingeschaltet,
  fragt der Galerie-Dialog im Web vor dem Anlegen nach dem Ort (Ortssuche des Servers wie im Widget, „Überspringen“
  lässt das Widget wie bisher). API: `GET /api/gallery/{id}` liefert `ask_weather`, `POST /api/gallery/{id}/use`
  nimmt optional `weather_place: {"place", "lat", "lon"}` (bereinigt wie im Widget-Editor, ungültig → 400). Ohne
  Parameter wie bisher (Apps).
- `tests/galerie.js` schreibt Hinweise direkt an `HK.toast` mit (statt per MutationObserver) – „Vorlage angelegt“ wird
  nicht mehr zeitabhängig vom Aufgaben-Hinweis überdeckt.

### Anrufe (2.5): Empfangsqualität beruhigt, Anruf-Diagnose
- Die Farbe am Weg (UDP/TCP/TLS) im Knoten-Anruf heißt jetzt „Empfangsqualität“ und wird über 30 s statt 3 s bewertet,
  mit Hysterese (zwei Messungen in Folge) – ein einzelnes Standbild macht die Anzeige nicht mehr sofort rot, Gelb ist
  wieder erreichbar. Schwellen unverändert.
- Neu: `POST /api/calls/diag` (Feature `calldiag1`, Admin-Schalter „Anruf-Diagnose“, Standard an). Web und Apps melden
  alle 30 s und beim Auflegen Messwerte (Bildrate, Bitrate, Verlust, PLI, Simulcast-Schicht, Grund der
  Qualitätsbegrenzung, Schicht-/Wegwechsel). Gespeichert wird nichts: eine Zeile `calldiag` je Meldung im Server-Log,
  Konto nur als Hash, ohne Namen und IP-Adressen. Vertrag: `docs/APP-API.md` „Anruf-Diagnose“.

### Intern/Behoben (2.5, Tiptap-Umbau T6: Doppellauf der Browser-Tests)
- Alle Browser-Reihen laufen mit `SAGA_EDITOR=editorjs` und `SAGA_EDITOR=tiptap`; Editor-Bedienelemente in den Tests nur
  noch über `tests/lib/editor_dom.js` (`UI`, neu `UIF` für Selektoren mit Parameter, `BLOCK_ITEMS`/`blockMenuItem`).
- Tiptap wie Editor.js: Inline-Formel-Popover mit KaTeX-Vorschau; Farbe über `HKEd25.applyColor` und Strg/⌘+⇧+H als
  Marke; Block-Menü einer Tabelle mit Zeile/Spalte/Zelle einfärben; Umwandeln-Ziele über die Suche im Block-Menü
  (⌘/ „Toggle-Überschrift 1“ ⏎); Kürzel direkt nach einem Klick treffen den geklickten Block; Bild einfügen an der
  gerade gesetzten Schreibmarke; „Kleiner Text“; Slash-Menü auf dem Handy als Leiste unten.
- Behoben (Tiptap): Eine Seite mit Datenbank-Block ohne eigene Ansichten (`views: null`, z. B. Galerie-Vorlagen) wurde
  schon beim reinen Öffnen gespeichert. Die Ansichten werden jetzt still im Block abgelegt und gehen mit der nächsten
  echten Änderung mit (wie Editor.js).
- Neue Reihen `tests/browser_tiptap_ime.js` (Japanisch/Thai per CDP `Input.imeSetComposition`, CSP-Verletzungen = 0)
  und `tests/browser_db_views_null.js` (beide Modi).

### Intern (2.5, Tiptap-Umbau T6: Editor-Diagnose)
- Neu: `POST /api/diag` (Feature `pmdiag1`, Admin-Schalter „Editor-Diagnose“ unter Einstellungen → Seiten, Standard
  an). Der neue Editor meldet beim Speichern (live kurz nach Änderungen) Blöcke, die niemand bearbeitet hat, deren
  gespeicherte Form sich aber ändern würde – nur Blocktyp und Feldpfad, nie Inhalt, Namen, Dateinamen oder Adressen;
  höchstens eine Meldung je Minute. Gespeichert wird nichts: eine Zeile `pmdiag` je Meldung im Server-Log, Konto nur als
  Hash. Vertrag: `docs/APP-API.md` „Editor-Diagnose“; Architektur und Tests: `docs/EDITOR-PM.md`.

### Intern (2.5, Tiptap-Umbau Etappe T1: Bibliothek mitgeliefert)
- Tiptap 3.32.2, ProseMirror und Yjs liegen als vorgebaute Bundles unter `static/vendor/tiptap/` (`saga-pm.js`
  Kern, `saga-y.js` Live, `saga-pm.css`; alle MIT, Lizenztexte in `licenses/`). Noch nirgends geladen – der neue
  Editor folgt in T2. Bau aus `tools/vendor-tiptap/` (exakt gepinnter Lock), deterministisch.
- Neue CI-Prüfung `tools/check-vendor-licenses.sh`: erlaubte Lizenzen, Sperrliste (Pro-/kommerzielle Pakete),
  Neubau mit SHA-256-Vergleich, Lizenzdatei je Paket; Grundprüfung der übrigen Vendor-Ordner.

### Intern (2.5, Tiptap-Umbau T1: Saga-Schema v1 für den Web-Editor)
- `static/pm-schema.js` (Tiptap-Erweiterungen) und `static/pm-adapter.js` (Block-JSON ⇄ ProseMirror, Browser und Node,
  unveränderte Blöcke byte-gleich) nach dem Server-Modell; gemeinsame Vektoren `tests/vectors/pm_schema.json` mit den
  Prüfern `tools/pm_vectors.mjs`, `tests/pm_vectors.py` und dem y-tiptap-Gegentest `tools/pm_ytest.mjs`
  (`docs/EDITOR-PM.md`). Noch ohne Editor-Oberfläche.
- Dokumentmodell: Marke für Inline-Code heißt `icode` (ProseMirror erlaubt Knoten und Marke nicht mit gleichem Namen;
  ältere Zustände mit `code` werden weiter gelesen, neue Schema-Prüfsumme). Bekannte Felder mit falscher Form (z. B.
  `text: 5`) gehen beim Live-Lesen nicht mehr verloren.
- Dokumentmodell **Schema-Version 2** (Live-Zustände der Version 1 werden beim nächsten Öffnen aus dem Seiteninhalt neu
  gebaut); eine alte Inline-Code-Marke wird beim Schreiben jetzt auch entfernt. Web-Schema: `extra` wandert beim
  Teilen eines Absatzes nicht mehr in den neuen Absatz.

### Intern (2.5, Tiptap-Umbau T1: Editor-Fassade)
- Neue schmale Editor-Schnittstelle `HKPages.k.doc` (`static/editor-doc.js`: Blöcke lesen, einfügen, ersetzen,
  entfernen, auswählen, fokussieren, Änderungen abonnieren) über dem heutigen Editor.js; alle Blockelemente tragen
  `data-block-id`/`data-block-type`, auch in Spalten, Toggles und synchronisierten Blöcken. Tastenkürzel, KI, Auswahl-Leiste,
  Kommentare, Anwesenheit und Erwähnungen nutzen nur noch diese Schnittstelle; Browser-Tests über `tests/lib/editor_dom.js`.
  Für Nutzer ändert sich nichts.

### Intern/Neu (2.5, Tiptap-Umbau T2: Kern-Editor)

- **Schalter:** Admin → Allgemein → Seiten → „Seiten-Editor“ (`editor.engine` = `editorjs` Standard | `tiptap` | `choice`).
  Bei `choice` wählt jede Person unter Einstellungen → Seiten (Konto-Einstellung, `GET/PUT /api/account/editor`). Gilt
  beim Laden von `/notes` (`<body data-editor>`). `/api/version` meldet `pm1`. Ohne Schalter ändert sich nichts.
- **Neuer Editor** `static/pm-editor.js` (+ `pm-editor.css`): Tiptap/ProseMirror über Saga-Schema und Adapter, Speichern
  wie bisher (`PATCH merge:1`, Rebase/`mergedReply` blockweise, offline, Konflikt). Änderung = Transaktion, keine
  Scheinänderungen; beim Tippen kein „Ungespeichert …“ (E9). Ein Editor je Seite.
- **Bearbeitbar:** Absatz, Überschrift 1–4, Zitat (Text, Quelle, Ausrichtung), Hinweis (Symbol wechseln), Trennlinie,
  Listen (3 Stile, Verschachtelung, Tab/⇧Tab, Enter/Rückschritt, Häkchen, Stilwechsel; `meta.start`/`counterType`
  bleiben). Marken und Farben, Formatierungsleiste (E8), Slash-Menü inline mit Gruppen und Farb-Slash (E1),
  Markdown-Kürzel (E5, `> ` bleibt bis zum Toggle-Knoten Zitat), „@“ (Personen, Datum, Erinnerung, Seiten), „[[“,
  „:“-Emoji, Inline-Formel, Rechtsklick „Verweis einfügen …“, Platzhalter (E7), Typografie 16 px / 1,6 (E6),
  Undo/Redo (500 ms), Rollen/gesperrt (`editable:false`), Anwesenheit Stufe 1, `keys.js`-Kürzel über die Fassade.
- **Noch nicht bearbeitbar** (T3/T4): Code, Toggle, Spalten, synchronisierte Blöcke, Tabelle, Bild, Mathe-Block, Datei,
  Einbetten, Nextcloud, unbekannte Typen – erscheinen als Karte und bleiben byte-gleich. Datenbank, Aufgaben, Kalender,
  Widget und Schaltflächen laufen über die Werkzeug-Brücke (T4b).
- Fassade `HKPages.k.doc` mit `kind: 'tiptap'`; `keys.js`/`editor25.js` überlassen ihre DOM-Menüs (@, :, Datum, Formel)
  im Tiptap-Editor `pm-editor.js`. Tests: `tests/browser_tiptap_kern.js`, `tests/lib/editor_dom.js` mit `SAGA_EDITOR`.

### Neu/Intern (2.5, Tiptap-Umbau T3: Struktur)
- Im neuen Editor (Schalter `editor.engine`, Standard bleibt Editor.js) sind **Spalten, Toggles und synchronisierte
  Blöcke echte Knoten** statt Karten (`static/pm-struktur.js`): ein Dokument, ein Undo, ein Slash-Menü – auch in
  Spalten; Daten-Werkzeuge und alle Kern-Blöcke funktionieren darin, noch nicht portierte Typen bleiben Karten.
- **Spalten:** Breiten ziehen (5-%-Raster, Doppelklick = gleich, ein Zug = ein Undo-Schritt), Anzahl 2–6, „Block
  darunter → Spalte n“, „Zusammenführen“, „+ Block“ je Spalte, „/2 Spalten“; leer gewordene Spalten entfallen, bleibt
  eine übrig, löst sich der Spalten-Block auf (IDs bleiben). Telefon: untereinander.
- **Toggle** inkl. Toggle-Überschrift 1–3: auf/zu wird nur beim eigenen Klick gespeichert (Lesen/gesperrt nur lokal),
  zugeklappter Inhalt bleibt im Dokument. Markdown `> ` ergibt jetzt einen Toggle, `" ` ein Zitat (Notion-Belegung).
  Altformat `{text}` erscheint als erster Absatz und bleibt unbearbeitet byte-gleich.
- **Block-Griffe** `+`/`⋮⋮` (mittig zur ersten Zeile), **Ziehen** zwischen Blöcken, in/aus Spalten und Toggles mit
  Geisterbild und Ziellinie, **Rand-Drop** links/rechts an einem Block legt Spalten an (am Spalten-Block: neue Spalte
  bis 6). **Block-Menü** (⋮⋮ und ⌘/): Umwandeln, Farbe, Duplizieren, Verschieben nach …, als synchronisierten Block
  kopieren, Link, Kommentieren, Löschen und Einstellungen (Spalten, Toggle-Ebene, Listen-Zählart/-Start, Zitat).
- **Mehrfachauswahl über Ebenen und Spalten** (Esc, ⇧↑/↓, Ziehen im Rand, Text-Auswahl über Blockgrenzen, ⌘A zweimal,
  Rückschritt löscht, ⌘⇧↑/↓ verschiebt die Gruppe auch über Spaltengrenzen); die Leiste wandelt je zusammenhängender
  Gruppe um. Synchronisierte Kopien werden wie bisher über `sync1` ins Original geschrieben; Konfliktblöcke zeigen
  Übernehmen/Verwerfen (je eine Transaktion).
- Intern: Erweiterungs-Schnittstelle `HKPmEditor.use`, Kern-Cache für Block-IDs und Schutzbereiche, Marken über
  Karten werden nur außerhalb angewandt. Test `tests/browser_tiptap_struktur.js`, Doku `docs/EDITOR-PM.md` (Struktur T3).

### Neu (2.5, Tiptap-Umbau T5: live gleichzeitig bearbeiten im neuen Editor)
- Im Tiptap-Editor schreiben mehrere Personen live in derselben Seite und sehen Eingaben und Cursor (Anzeigename,
  Palettenfarbe) der anderen sofort – wenn der Admin-Schalter „Gleichzeitig bearbeiten live“ an ist. Sonst, ohne
  WebSocket oder bei Fehlern arbeitet derselbe Editor wie bisher mit Speichern und blockweisem Zusammenführen weiter.
  Undo nimmt live nur eigene Änderungen zurück. Seiten mit anderer Editor-Version: nur lesen mit Hinweis „Neu laden“.
  `static/pm-live.js`, `static/pm-live.css`; Beschreibung `docs/EDITOR-PM.md` „Live“. Test `tests/browser_tiptap_live.js`.
- Server: ein gespeicherter Live-Zustand mit anderer Schema-Version, der noch nicht übernommene Änderungen enthält,
  wird beim Öffnen zuerst in den Seiteninhalt übernommen statt verworfen (`saga/collab.py`, Test in `tests/collab.py`).

### Neu/Intern (2.5, Tiptap-Umbau T4a: Medien)
- Im neuen Editor sind **Bild, Datei, Bild aus Immich, Nextcloud-Datei und Einbetten** keine Karten mehr
  (`static/pm-tools-medien.js`). Bild: Unterschrift mit Formatierung, Hochladen, Breite über die Griffe, Ausrichtung,
  Rahmen, Hintergrund und volle Breite im Block-Menü (je ein Undo-Schritt). Datei: Hochladen, Titel, Größe,
  Herunterladen. Nextcloud und Einbetten laufen über die Brücke (Signatur und fremde Felder bleiben unverändert).
- Einfügen: Bild-Dateien werden hochgeladen; kopierte Saga-Blöcke mit Dateiverweisen von einer anderen Seite bekommen
  wie bisher eine eigene Kopie (`/api/files/copy`); fremde Nextcloud-Blöcke werden abgewiesen; ein Link in einem
  leeren Absatz wird eingebettet (eigener Nextcloud-Link → Nextcloud-Datei). ⌘C auf einem gewählten Bild legt es
  auch als PNG in die Zwischenablage. „/“-Gruppe „Medien“ (Immich nur für den Eigentümer).
- Leere neue Medienblöcke (ohne Datei/Link) werden wie bisher nicht gespeichert (Kern: `validate` je Erweiterung).
  Kein Schema-Wechsel (`image(icap)` stand seit T1 im Schema). Test `tests/browser_tiptap_medien.js`.

### Intern (2.5, Tiptap-Umbau T4b: Daten-Werkzeuge)
- Werkzeug-Schnittstelle `HKTools` (`static/pm-tools.js`): Werkzeuge als eigenständige Node-Views (`mount` mit
  `update`/`destroy`/`stopEvent`), jede Bedienung wird genau eine Transaktion auf das Attribut `data`; Brücke
  `fromEditorJs` für die bestehenden Werkzeugklassen. `pm-schema.js` nimmt die Node-Views über `opts.nodeViews` an.
- `static/pm-tools-daten.js`: Datenbank-Ansicht, Aufgaben, Kalender, Widget und Schaltflächen laufen über die Brücke
  wie im heutigen Editor (Rollen, fremde Seiten, „Nur für den Eigentümer“); unbekannte Felder und Signaturen der
  Schaltflächen bleiben erhalten, neue Daten von außen zeichnen neu (ein offenes Widget-Panel bleibt offen).
  Noch nirgends eingeschaltet – der neue Editor (T2) bindet sie ein; Editor.js unverändert. Test
  `tests/browser_tiptap_daten.js`.

### Neu/Intern (2.5, Tiptap-Umbau T4c: Tabelle, Code, Mathe)
- Im neuen Editor sind **Tabelle, Code-Block und Mathe-Block** keine Karten mehr (`static/pm-tools-text.js`).
  Tabelle: Zellen mit Formatierung, Tab/⇧Tab/Pfeile/Enter wie bisher, Leiste „Zeile/Spalte/Zelle“ zum Einfügen,
  Löschen, Verschieben und Einfärben (Farben und Breiten wandern mit), Spaltenbreiten ziehen, Kopfzeile/Kopfspalte/volle
  Breite im Block-Menü, höchstens 20 Spalten. Code: Hervorhebung beim Tippen, Sprache, Tab rückt ein, dreimal Enter bzw.
  ⌘Enter verlässt, Mermaid-Vorschau neben dem Text (abgeschotteter Rahmen, Vorschaubild für die Apps wie bisher),
  Kürzel ```` ``` ```` (+ Sprache). Mathe-Block mit KaTeX, Esc verlässt. Kein neues Schema (Version 2), unveränderte
  Blöcke bleiben byte-gleich. Test: `tests/browser_tiptap_text.js`.

### Neu (2.5, Chats: Gruppen – Chat-Standard B)
- **Gruppenbild und Beschreibung** für freie Gruppen – wie der Name verschlüsselt (Steuer-Nachrichten `desc`/`avatar`),
  Bild quadratisch zugeschnitten; der Server merkt sich nur, welche Nachricht aktuell ist.
- **Gruppenrechte:** Admins legen fest, ob nur Admins schreiben bzw. Name, Bild, Beschreibung ändern und anheften dürfen
  – der Server setzt es durch (auch über Servergrenzen am Heim).
- **Admins löschen fremde Nachrichten** (freie Gruppe: Admins, Seiten-Chat: Eigentümer der Seite, Gruppen-Chat:
  Saga-Admins) – im Chat bleibt „Von einem Admin gelöscht“.
- **Nachrichten anheften** (höchstens 3, Leiste oben im Chat).
- **Sperren von Personen dieses Servers** (bisher nur andere Server): kein Direkt-Chat, keine Anrufe, in Gruppen
  eingeklappt. **Melden** von Nachrichten an die Saga-Admins mit freiwillig mitgeschicktem Text; neuer Admin-Bereich
  „Meldungen“ und Benachrichtigung für Admins.
- Features `groupinfo2`, `moddel1`, `msgpin1`, `block2`, `report1` (auch als Föderations-Fähigkeiten); API:
  `docs/APP-API-CHAT.md` Abschnitt 8, `docs/APP-API-FED.md`. Datenbank-Migration 29 (Spalten `desc_seq`, `avatar_seq`,
  `perm_info`, `perm_send`; Tabellen `chat_pin`, `chat_report`).

### Neu (2.5, Chat-Alltag)
- **Stummschalten mit Dauer** (1 Stunde, 8 Stunden, bis morgen, 1 Woche, für immer) und **Mitteilungen je Chat**: alle,
  nur Erwähnungen und Antworten, keine. Der Server beendet abgelaufene Stummschaltungen selbst. Feature `mute2`.
- **Chats anheften** (höchstens 5, oben in der Liste), **als ungelesen markieren**, **Gruppen- und Seiten-Chats für mich
  ausblenden** (Bereich „Ausgeblendet“; der Chat kommt bei einer Erwähnung zurück). Features `chatpin1`, `markunread1`,
  `chathide1`.
- **@-Erwähnung von Personen** im Chat: Auswahl der Mitglieder, Hervorhebung, eigene Mitteilung „… hat dich in einem Chat
  erwähnt“ (auch über Servergrenzen, Fähigkeit `chatmention1`; nur Mitglieder, andere werden ignoriert). Feature
  `chatmention1`.
- **Formatierung** in Nachrichten: `*fett*`, `_kursiv_`, `~durch~`, `` `code` ``, Codeblöcke, Listen, Zitate – nur
  Darstellung, sicher ohne HTML. Feature `chatfmt1`.
- **Linkvorschau**: beim Schreiben holt der Server Titel, Beschreibung und ein kleines Bild (nur öffentliche Adressen,
  Weiterleitungen geprüft, Zeit-/Größenlimit); die Vorschau geht verschlüsselt mit der Nachricht, Empfänger laden nichts
  nach; vor dem Senden entfernbar. Admin-Schalter „Linkvorschau in Chats“ (Standard an). Feature `unfurl1`,
  `GET /api/chat/unfurl`.
- **Web:** Entwürfe je Chat (nur in diesem Browser, beim Abmelden gelöscht), Emoji-Auswahl im Eingabefeld,
  „Medien, Dateien, Links“ (Feature `chatmedia1`: `GET /api/chats/{cid}/messages?has=file`).
- Schnittstelle: docs/APP-API-CHAT.md Abschnitt 9, docs/APP-API-FED.md „Erwähnungen“. Migration 30 (`chat_pref`: neue
  Spalten; stummgeschaltete Chats gelten als „für immer“).
- Zusammenspiel mit Chat-Standard B: Wer den Absender gesperrt hat, bekommt aus Gruppen keine Mitteilung (auch keine
  Erwähnung); Entwürfe werden auch beim Abmelden über direkte Links bzw. nach einem Kontowechsel gelöscht.

### Geändert (2.5, Chats: Stufe 3 ist Standard)
- **Moderne Chats (Stufe 3) sind jetzt Standard an** – Reaktionen, Bearbeiten, Sprachnachrichten und Systemzeilen in
  allen Chats, Handles statt Anmeldenamen, lokale Gruppen nehmen Personen anderer Server auf. Die Einstellung `chat_v3`
  hat den Standardwert `true`; ein ausdrücklich gespeichertes „aus“ bleibt aus. Admin → Allgemein → „Chats“ heißt der
  Schalter „Moderne Chats (Stufe 3) – Standard an“.
- **Upgrade-Hinweis für Betreiber:** Wer den Schalter nie gespeichert hat (auch frische Installationen), hat Stufe 3
  nach dem Update **an**: neue Chats entstehen gleich so, bestehende stellt der stündliche Auftrag um, sobald alle aktiven
  App-Geräte der Mitglieder Saga 2.5 haben, spätestens nach `chat_v3_days` (Standard 90 Tage ab dem ersten Lauf). Nichts
  wird neu verschlüsselt, der Verlauf bleibt lesbar; nach der Frist zeigen Apps 2.3/2.4 „Sicherheitsnummer bitte neu
  prüfen“, ältere „Bitte die App aktualisieren“. Wer noch warten will: Schalter aus und speichern (stellt nichts zurück,
  was schon umgestellt ist). Hat der Admin-Bereich unter Allgemein schon einmal gespeichert, steht `chat_v3` dort
  ausdrücklich auf dem damaligen Wert (bis 2.5-rc meist „aus“) – dann bitte bewusst einschalten. Keine Migration.
- **Umstellauftrag robuster:** höchstens 20 s je Lauf über mehrere Stapel (statt 200 Chats je Stunde), der nächste Lauf
  macht weiter; je Chat eine Transaktion, ein Abbruch lässt nichts halb umgestellt. Mitglieder von Gruppen- und
  Seiten-Chats, die den Chat nie eingerichtet haben (keine Chat-Identität), halten die Umstellung nicht mehr auf.
  Testreihe `chat_v3_umstellung` erweitert (Standardwert, ausdrücklich aus, Gruppen/Seiten, alte App, Abbruch/Neustart,
  300 Chats, Zeitbudget). Doku: `docs/ANLEITUNG.md` (Chats, Admin), `docs/APP-API.md` (Chat-Stufe 3).

### Neu (2.5, Chats: Mitglieder in Seiten-Chats)
- **Seiten-Chat:** In der Gruppeninfo lassen sich jetzt Personen hinzufügen und entfernen – auch im Chat einer noch nicht
  geteilten eigenen Seite. Hinzufügen teilt die Seite mit der Person (Lesen, wählbar Kommentieren/Bearbeiten, mit
  Mitteilung „Seite geteilt“, auch für Personen anderer Saga-Server); „Aus Chat entfernen“ entzieht die direkte Freigabe.
  Kommt der Zugriff über eine Gruppe oder eine übergeordnete Seite, ist der Menüpunkt ausgegraut mit Erklärung. Nur wem
  die Seite gehört.
- **Server:** `POST/DELETE /api/chats/{cid}/members` bei `kind: 'page'` auf Seitenfreigaben abgebildet (optional `role`),
  Chat-Objekt `can_manage` (= darf die Seite teilen), `members[].removable`/`via` (nur für den Eigentümer); 409 mit Hinweis,
  woher der Zugriff kommt. Feature `pagechatmembers1`, keine Migration. Doku: `docs/APP-API-CHAT.md` Abschnitt 6a.
  Tests: `tests/seitenchat_mitglieder.py`, `tests/foederation_gruppen.py`, `tests/browser_gruppeninfo.js`.

### Neu (2.5, Chats: Kontakte)
- **Kontakte:** Wer schon mit jemandem in einem Direkt-Chat oder einer freien Gruppe war, findet die Person wieder – auch
  nach Löschen/Verlassen des Chats und über Servergrenzen. „Neue Unterhaltung“ und „Mitglied hinzufügen“ zeigen ohne
  Eingabe die Liste „Kontakte“ (zuletzt zuerst), mit Eingabe stehen Kontakte vorne (auch bei 1–2 Zeichen); Menü „Aus
  Kontakten entfernen“. Kontakte gelten auch bei „nur gemeinsame Gruppen“. Nie Anmeldenamen (Handles).
- **Server:** Tabelle `chat_contact` (**Migration 28**; bestehende Direkt-Chats und freie Gruppen werden beim ersten Start
  einmalig übernommen), `GET /api/chat/contacts`, `DELETE /api/chat/contacts/{ref}`, `GET /api/chat/people` mischt Kontakte
  ein (`contact: true`), Feature `contacts1`. Getrennte Instanz → Kontakte dort `gone`, entfernte Instanz → gelöscht;
  deaktiviertes Konto → `gone`, gelöschtes → weg. Persönliches Backup enthält die Kontakte (`chat_contacts`).
  Doku: `docs/APP-API-CHAT.md` Abschnitt 7. Tests: `tests/kontakte.py`, `tests/foederation_kontakte.py`,
  `tests/browser_kontakte.js`.

### Neu (2.5, Chats: Gruppeninfo und Admins)
- **Gruppeninfo:** Klick auf den Chat-Kopf (oder ⋯ → „Gruppeninfo …“) öffnet ein Blatt mit Name (Stift zum Umbenennen),
  Mitgliedern (Avatar, Anzeigename, Handle, „Admin“, „Du“), „Mitglied hinzufügen“, je Mitglied „Zum Admin machen“ /
  „Admin entziehen“ / „Aus Gruppe entfernen“ (mit Rückfrage) sowie Stummschalten, Archivieren und „Gruppe verlassen“.
  Gruppen- und Seiten-Chats zeigen dasselbe Blatt nur lesend mit Hinweis. Auf dem Handy als Blatt von unten.
- **Admins freier Gruppen:** `PATCH /api/chats/{cid}/members/{who} {admin}` (Feature `chatadm1`); Chat-Objekt mit
  `members[].admin`, `me_admin`, `can_manage`, `can_admin`, `can_rename`. Der letzte Admin lässt sich nicht entziehen
  (409). Systemzeile „… hat … zum Admin gemacht“ (Format v2/Stufe 3). Über Servergrenzen als Auftrag `admin` an das Heim
  (Fähigkeit `chatadm1`; Heim ohne: 409 „zu alt“). Keine Migration (Rolle steht schon in `chat_member.role`).
  Doku: `docs/APP-API-CHAT.md` Abschnitt 6, `docs/APP-API-FED.md` Abschnitt 9. Tests: `tests/chat_admins.py`,
  `tests/foederation_gruppen.py`, `tests/browser_gruppeninfo.js`.

### Geändert (2.5, Web: „Notion-Gefühl“ – kleine Schritte)
- **Leere Seite:** `+` und Griff sitzen auf der ersten Zeile (die Werkzeugleiste der vorigen Seite blieb mit deren Höhe
  offen und schwebte bis zu ~270 px tiefer). Kurzer Platzhalter „Tippe „/“ für Befehle“; der Rechtsklick-Hinweis steht
  jetzt in der Anleitung.
- **Block-Menü „/“ ohne Suchfeld:** Weitertippen filtert direkt im Text, der Cursor bleibt in der Zeile, Pfeiltasten +
  `Enter` wählen, `Esc` bzw. Löschen des „/“ schließt. Das Menü öffnet unter der Zeile (verdeckt den Text nicht), wenn
  im Fenster Platz ist, und beginnt am Textanfang.
- **Speicherstatus still:** „Ungespeichert …“, „Speichert …“ und „Gespeichert ✓“ sind unsichtbar (beim Überfahren der
  Seitenzeile dezent lesbar). Sichtbar bleiben Fehler, Konflikt, fremde Änderungen und neu „Offline – …“; wieder online
  wird Liegengebliebenes gespeichert.
- **Kopfzeile über der Seite ruhiger:** flacher, Knöpfe ohne Rahmen, „Dashboard“ als Symbol (der Name links führt
  ebenfalls dorthin).
- **Schreibfläche:** Text 16 px (Zeilenhöhe 1,6), Titel 40 px, Überschriften 30/24/20 px (auch Toggle-Überschriften),
  dichtere Absätze und mehr Luft über Überschriften; Titel-Platzhalter kontrastreicher. „Kleiner Text“ bleibt 14 px.

### Geändert (2.5, Server/Web-Reste)
- **Markenerhalt für ältere Apps zeichengenau (P6-3).** Speichert eine App bzw. ein Server ohne `inline2`, überträgt
  der Server Farben, Hintergründe, Erwähnungen und Inline-Mathe aus dem gespeicherten Stand auf alle unveränderten
  Zeichen – auch wenn daneben Text geändert wurde (bisher nur bei völlig unverändertem Text). Geänderte Zeichen verlieren
  die Farbe, eine geänderte Erwähnung bzw. Formel bleibt als Text.
- **Web holt bei fremden Änderungen nur noch das Delta** (`GET /api/notes/{id}?since=<rev>`): unveränderte Blöcke
  kommen aus dem offenen Editor, nur geänderte vom Server. Ohne `delta` (ältere Server, Basis nicht mehr da) wie bisher
  der ganze Inhalt.
- **„Diagramm“ getrennt übersetzt:** Diagramm-Ansicht/-Widget (Chart, z. B. en „Chart“) und Mermaid-Diagramm
  (en „Diagram“) haben eigene Übersetzungen in allen Sprachen.
- **Neue Aufgabe mit Ziel auch über den App-Schlüssel:** `POST /api/app/capture` nimmt optional `src` (Datenbank einer
  Aufgabenquelle, dazu `due`, `prio`) und legt dann eine Zeile dort an – gleiche Regeln wie `POST /api/tasks {text, src}`.
  Ältere Apps ohne `src` unverändert; neue Fähigkeit `capsrc1` in `/api/version`.

### Neu (2.5, P3-E7: live mitschreiben über Servergrenzen – `collab1`)
- Seiten, die ein anderer Saga-Server mit dir geteilt hat, lassen sich jetzt **live** gemeinsam bearbeiten – mit
  Personen auf dem Server der Seite und mit anderen Personen auf deinem Server. Der Browser spricht wie bei eigenen
  Seiten mit `WS /api/collab` (negative ID); dein Server reicht Änderungen und Cursor als signierte Bündel
  (`POST /fed/v2/notes/{id}/collab`) an den Server der Seite weiter, fremde Änderungen kommen über `/fed/v2/live`
  (neuer Eintrag `collab`). Alle 10 s gleichen beide Server per Zustandsvektor ab – verlorene Nachrichten schließen
  sich von selbst.
- Der Server der Seite bleibt maßgeblich: Rechte (Bearbeiten/Lesen, Entzug, Sperre, Gruppen) je Bündel und periodisch,
  dieselben Prüfungen wie beim Speichern vor dem Verteilen; Titel fremder Seiten gehen nie an den anderen Server.
- Nur, wenn **beide** Server den Admin-Schalter „Gleichzeitig bearbeiten live“ an haben und dasselbe Dokumentmodell
  sprechen (Fähigkeit `collab1-<schema>`); sonst bleibt es bei Stufe 1 (Zusammenführen, `merge1`) wie bisher. Apps
  unverändert. Grenzen: Bündelgröße wie beim WebSocket, 25 Bündel/s je Person und Seite, 200 Weiterleitungen je Server.
- Doku: `docs/APP-API-COLLAB.md` Abschnitt 8, `docs/APP-API-FED.md` „collab1“. Test: `tests/foederation_live.py`.

### Neu (2.5, P3 Stufe 2: gleichzeitig bearbeiten live – Server)
- **Live gemeinsam schreiben (Test, Admin-Schalter, Standard aus).** Neuer WebSocket `/api/collab`: Mehrere Personen
  bearbeiten dieselbe Seite und sehen Eingaben und Cursor der anderen sofort (CRDT im Yjs-Format, Server mit `pycrdt`,
  MIT). Der Server prüft jede Änderung **bevor** er sie verteilt mit denselben Regeln wie beim Speichern (Positivliste,
  Signaturen, Dateien, Erwähnungen, Größen) und lehnt sonst ab; der Stand wird weiter als normale Seite gespeichert
  (Versionen, Suche, Veröffentlichen, Apps bleiben unverändert). Änderungen über die bisherigen Wege (ältere Apps, KI,
  Version wiederherstellen, Blöcke verschieben, Galerie, Datenbanken) erscheinen sofort bei allen Live-Teilnehmenden.
  Verweise auf andere Seiten und Erwähnungen stehen ohne Titel/Namen im gemeinsamen Zustand (kein Titel-Leck).
  Einschalten: Admin-Bereich → Einstellungen → Seiten. Ohne Schalter oder ohne WebSocket (Proxy) bleibt alles bei der
  blockweisen Zusammenführung. Web- und Linux-Editor folgen; Protokoll und Dokumentmodell für Clients in
  `docs/APP-API-COLLAB.md` (Fähigkeit `live1` in `/api/version`).
- Datenbank-Migration 27: Tabellen `note_crdt`, `note_crdt_log` (leer, entstehen beim ersten Live-Öffnen).

### Neu (2.5, P6-5/P6-6: Erwähnungen und synchronisierte Blöcke)
- **@-Erwähnungen von Personen.** Im @-Menü des Editors stehen jetzt zuerst **Personen** mit Zugriff auf die Seite;
  ab zwei Zeichen auch Personen ohne Zugriff – Auswahl fragt „Seite teilen (Lesen/Kommentieren) und erwähnen?“.
  Gespeichert wird eine Kennung (nie der Anmeldename), angezeigt immer der aktuelle Name; das eigene Konto ist
  hervorgehoben. Auch in Kommentaren (`@Name`). Neue Mitteilungen „erwähnt“ (Seite bzw. Kommentar), einmal je Seite und
  Person, erst wenn die Erwähnung nach ~20 s noch da ist; beide in den Einstellungen abschaltbar. Veröffentlichen und
  Markdown zeigen nur den Namen. Über Servergrenzen mit der Fähigkeit `ment1`.
- **Synchronisierte Blöcke.** Block-Menü „Als synchronisierten Block kopieren“ macht einen Block zum Original und legt
  eine Kopie in die Zwischenablage; auf einer anderen Seite eingefügt erscheint derselbe Inhalt mit farbigem Rahmen,
  „Original öffnen“ und der Anzahl weiterer Seiten. Bearbeiten in der Kopie schreibt ins Original (Zusammenführen bei
  gleichzeitigen Änderungen); ohne Bearbeitungsrecht auf das Original nur lesend, ohne Zugriff ein Platzhalter ohne
  Titel und Inhalt. Original gelöscht: letzter Stand mit „Als normale Blöcke übernehmen“. Verschieben des Originals,
  Suche (nur einmal), Veröffentlichen, Export, `/api/v1`, MCP und Webhooks berücksichtigen die Rechte. Über
  Servergrenzen mit der Fähigkeit `sync1`.
- Datenbank-Migration 26 (`note_mention`, `synced_block`, `synced_ref`); `/api/version` → `features` `mention1`,
  `synced1`; Apps: `docs/APP-API.md` „Erwähnungen“ und „Synchronisierte Blöcke“ (`X-Saga-Caps: sync1`).

### Neu (2.5, Paket 7 Teil A: Aufgaben zusammenführen)
- **Datenbanken als Aufgabenquelle.** Offene Einträge gewählter Datenbanken erscheinen zusammen mit den Saga-Aufgaben in
  einer Liste (Dashboard/Aufgabenleiste, Block „Aufgaben“, „Mein Tag“), fertig sortiert nach überfällig, heute, Datum und
  Priorität, mit Badge der Datenbank; Abhaken setzt den Status (Gruppe „Erledigt“), das Häkchen bzw. die gewählte
  Auswahl-Option – mit „Rückgängig“ (stellt den vorherigen Wert wieder her, etwa „Läuft“). DB-Menü „Als Aufgabenquelle verwenden …“: Zuordnung (erledigt, Datum, Priorität,
  zuständige Person) wird aus den Typen vorgeschlagen.
- **Abo je Person:** eigene Datenbanken mit allen offenen Einträgen, geteilte nur mit den mir zugewiesenen (je Quelle
  umschaltbar), höchstens 20 Quellen mit je 500 offenen Einträgen. Rechte werden bei jedem Lesen neu geprüft; ein Abo ohne
  Zugriff verschwindet. Datenbanken anderer Saga-Server folgen später.
- **Neue Aufgabe mit Ziel** (Inbox oder eine Quelle, zuletzt gewähltes Ziel gemerkt); Schaltfläche „Saga-Aufgabe“ kann
  eine Datenbank als Ziel haben. Die Vorlage „Aufgaben & Projekte“ richtet ihre Aufgaben-DB gleich als Quelle ein; alte
  Instanzen bekommen einmalig einen Hinweis.
- **Widget „Aufgaben“** zählt Quellen mit (abschaltbar), „diese Woche erledigt“ auch für Datenbank-Einträge.
- **Tägliche Zusammenfassung** „heute fällig / überfällig“ (Mitteilung und Push, Kategorie „Aufgaben“), standardmäßig
  aus, Uhrzeit und Zeitzone je Konto.
- **Persönliches Backup** sichert die Aufgabenquellen (Kategorie „Aufgaben“) und die tägliche Zusammenfassung mit; beim
  Einspielen zeigen Abos eigener Datenbanken auf die neuen Seiten, Abos ohne Zugriff werden verworfen.
- **Apps:** `features` `tasksrc1`, `taskdue1`; `GET /api/tasks?with_sources=1`, `PATCH /api/tasks/src/{zeile}`,
  `POST /api/app/tasks/src/{zeile}/done` (Antwort `prev`, Rückgängig mit `value`), `GET /api/app/today?sources=1` – Format und Offline-Hinweise in
  `docs/APP-API.md` „Aufgabenquellen“. **Migration 24** (Tabellen `task_source`, `row_done`).
### Neu (2.5, Paket 1 Etappen 4–7: Zeitleiste, API, Webhooks, MCP)
- **Ansicht Zeitleiste (Gantt)** für Datenbanken: Beginn und Ende aus zwei Datums-Eigenschaften (oder einem Zeitraum),
  Skalen Tag/Woche/Monat/Quartal, Gruppen nach Auswahl, Abhängigkeiten („blockiert durch“) als Pfeile, Einträge ohne
  Termin in einer Liste darunter (auf die Zeitleiste ziehen setzt den Termin). Balken ziehen verschiebt, Griffe links/rechts
  ändern Beginn/Ende, Tastatur Alt+Pfeil. Nur-Lesen ohne Griffe; Handy scrollt die Zeitleiste in sich.
- **API-Tokens und öffentliche API `/api/v1`.** Einstellungen → API: Tokens (`sga_…`) mit Bereichen (Seiten, Datenbanken,
  Aufgaben, Dateien, Kommentare je lesen/schreiben, Webhooks, MCP), optional nur für bestimmte Seitenbäume, Ablauf
  (Standard 90 Tage). Anlegen nur nach erneuter Bestätigung, Klartext einmal, gespeichert nur als SHA-256. Ein Token kann
  nie mehr als das Konto. Endpunkte für Suche, Seiten (Blöcke oder **Markdown** lesen/schreiben/anfügen), Datenbanken
  (Schema, Abfrage und Einträge **per Eigenschaftsname**), Aufgaben, Kommentare und Dateien; Personen nur als Handle.
  Ratenbegrenzung je Token und Konto (429 + Retry-After). Doku: `docs/API.md`.
- **Webhooks:** `page.*`, `row.*` (mit geänderten Eigenschaften), `row.assigned`, `comment.created`, `task.created/completed`;
  dünne Nutzlast ohne Inhalte, signiert (`Saga-Signature`, HMAC-SHA256), Autosave zusammengefasst, Wiederholung mit
  Backoff (1 min … 24 h), Protokoll der letzten 50 Zustellungen, nach 20 Fehlschlägen abgeschaltet + Mitteilung. Rechte
  werden bei jeder Zustellung neu geprüft; SSRF-Schutz wie bei der Föderation (netguard bei jeder Zustellung, keine
  Weiterleitungen, interne Ziele nur mit Freigabe, nur https auf Port 443, `http://` nur mit Admin-Freigabe).
- **MCP-Server `/mcp`** (Streamable HTTP, Bearer-Token mit Bereich `mcp`): Werkzeuge zum Suchen, Lesen (Markdown),
  Anlegen und Ändern von Seiten, Datenbanken abfragen, Einträge anlegen/ändern, Aufgaben und Kommentare. Werkzeuge nur
  nach Bereichen des Tokens, Seiteninhalte in jeder Antwort als Daten markiert (Prompt-Injection), Ausgaben begrenzt.
  Beispiel-Konfiguration in der Anleitung.
- **Admin:** Allgemein → „API, Webhooks und MCP“ (an/aus, nur Gruppe, Höchstzahl, Laufzeit, ohne Ablauf, Ratenbegrenzung,
  Webhooks, `http://`-Ziele, MCP); Konto-Seite zeigt Tokens/Webhooks und widerruft alle Tokens. „Überall abmelden“ und
  Sperren widerrufen die Tokens ebenfalls.
- `/api/version` → `features`: `timeline1`, `api1`, `webhook1`, `mcp1`. Datenbank-Migration 25 (Tabellen `api_token`,
  `webhook`, `webhook_delivery`).

### Neu (2.5, Paket 4: Widgets Etappe 2 und Diagramme)
- **Wetter-Widget.** Heute groß, darunter die nächsten Tage (bis 7) mit Symbol, Höchst-/Tiefstwert und Regenwahrscheinlichkeit;
  Ort über die Ortssuche des Servers oder Koordinaten (gespeichert auf ~1 km gerundet). Daten von Open-Meteo, abgerufen
  **nur vom Saga-Server** (Browser/Apps nie), 30 min zwischengespeichert, bei Ausfall bis 6 h alter Stand; SSRF-Schutz wie
  bei Kalendern (netguard, keine Weiterleitungen, 64 KB, eigene Instanz nur mit Freigabe). Admin-Bereich → Allgemein →
  Seiten: „Wetter-Widget anbieten“ (Standard **aus**), eigene Open-Meteo-Adresse/API-Schlüssel, Hinweis zu Lizenz und
  nicht-kommerzieller Nutzung.
- **Gewohnheiten.** Widget mit Raster der letzten 7/14/30 Tage, Serie und Erfolgsquote je Gewohnheit, Ziel je Woche;
  Tippen hakt ab (`POST /api/notes/{id}/widgets/{block}/habit`, braucht „Bearbeiten“ an der Datenbank; legt die Zeile des
  Tages bei Bedarf an). Daten liegen in einer normalen Datenbank (Zeile je Tag, Häkchen je Gewohnheit) – neue
  Galerie-Vorlage „Gewohnheiten“.
- **Anstehendes.** Termine aus den eigenen Kalendern, fällige Saga-Aufgaben und Datums-Einträge gewählter Datenbanken der
  nächsten 1–14 Tage, gruppiert nach Tag, Überfälliges oben. Zeigt immer die Daten der **betrachtenden** Person (auch auf
  geteilten Seiten), wird nie zwischengespeichert, veröffentlicht oder über Servergrenzen weitergegeben.
- **Diagramme.** Neue Datenbank-Ansicht „Diagramm“ und Widget „Diagramm“ mit einer gemeinsamen Rechnung
  (`saga/dbcalc.py` `chart`): Balken (auch quer, gestapelt), Linie, Fläche (auch aufsummiert), Kreis, Ring, Zahl;
  Gruppieren nach Auswahl, Status-Gruppe, Mehrfachauswahl, Relation, Häkchen, Zahl, Text, Formel/Rollup und Datum in
  Eimern (Tag/Woche/Monat/Quartal/Jahr), zweite Gruppierung als Reihen, Top-N mit „Andere“, Ziellinie. Web zeichnet
  eigenes SVG (Tastatur, Tooltips, Werte als Tabelle); Klick auf einen Balken zeigt die Einträge. Veröffentlichte Seiten
  zeigen Diagramme als statisches SVG. Gruppieren auch nach **Person** (je Person mit Anzeigenamen; auf veröffentlichten
  Seiten entfällt ein solches Diagramm); Datei-Spalten lassen sich nicht als Achse wählen. „Anstehendes“ kann je Datenbank
  auf „Nur mir zugewiesene“ Einträge beschränkt werden; Datumswerte mit Uhrzeit zählen am Tag der eigenen Zeitzone.
- **Apps/Föderation:** `/api/version` `features` `weather1`, `habit1`, `upcoming1`, `chart1`; Föderations-Fähigkeit
  `widgets2`. Antwortformate in `docs/APP-API.md` „Widgets Etappe 2 und Diagramme“, Vektoren `tests/chart_vectors.json`,
  `tests/chart_ticks.json`. Keine Migration.

### Neu (2.5, Paket 5: Datenbank-Kleinigkeiten)
- **Status-Eigenschaft.** Auswahl mit Gruppen „Zu erledigen / In Arbeit / Erledigt“ (`status: true`, `group` je Option;
  Spaltenkopf → „Als Status (Gruppen)“, „Gruppen zuordnen“), Symbol ○ ◐ ● vor dem Namen, Board/Gruppen nach
  Status-Gruppe, Filter „Status-Gruppe: offen / erledigt / …“. Neue Datenbanken haben den Status schon so.
- **Relative Datumsfilter.** Gestern, morgen, letzte/nächste Woche, letzter/nächster Monat, dieses Jahr, überfällig,
  in den nächsten/letzten N Tagen, am oder vor/nach (Datum oder heute ± N) – auch für bedingte Farben; Server
  (`saga/dbquery.py`) und Web identisch, Testvektoren um 240 Fälle erweitert.
- **Datum mit Uhrzeit und Zeitraum.** Wert mit Offset (`2026-10-27T14:30+01:00`) bzw. `start/end`; Anzeige in der
  Zeitzone des Betrachters, Editor mit Uhrzeit/Ende, Sortierung/Filter nach Kalendertag in `tz`, Kalender mit Uhrzeit
  und mehrtägigen Einträgen, Formeln `hour`/`minute`/`dateStart`/`dateEnd`. Ältere Apps, die nur den Tag zurückschreiben,
  verlieren die Uhrzeit nicht (Server behält sie bei gleichem Tag).
- **Unteraufgaben und Abhängigkeiten.** ⚙ Ansicht → „Unteraufgaben aktivieren“ / „Abhängigkeiten aktivieren“: zweiseitige
  Relation innerhalb derselben Datenbank (Rollen parent/children bzw. blocked_by/blocking), keine Kreise, höchstens 10
  Ebenen; Tabelle/Liste verschachtelt mit Aufklappen, „⛔ blockiert“ solange eine Abhängigkeit nicht erledigt ist.
- **Kalender: Wochenansicht.** Umschalter Woche/Monat, „Heute“; auf dem Telefon Tage untereinander.
- **Tabellenoptionen.** Datenbank-Tabelle: Zeilenumbruch und Spalten fixieren (bis zu 3); einfache Tabelle: erste Spalte
  als Kopf, Spaltenbreiten, Farben für Zeile/Spalte/Zelle (Block-Menü), auch veröffentlicht. Bedingte Farben färben jetzt
  auch Board- und Galerie-Karten.
- **„Diese Seite“ in Vorlagen.** Filter einer eingebetteten Datenbank in einer Eintrags-Vorlage auf `@self` zeigt nach dem
  Anlegen/Duplizieren auf den neuen Eintrag.
- `features` in `/api/version`: `relfilter1`, `datetime1`, `status1`, `subtasks1`, `tableopts1`; Vertrag in
  `docs/APP-API.md` („Datenbanken: Status, relative Filter, …“). Keine Migration, `MIN_APP` unverändert.
- Tests: `tests/db_status_datum.py`, `tests/db_unteraufgaben.py`, `tests/tabellenoptionen.py`, `tests/browser_db_paket5.js`.

### Neu (2.5, Paket 2 E5: Notion-Import)
- **Notion-Export importieren.** Im Import-Dialog ein ZIP aus Notion („Exportieren“ → „Markdown & CSV“, Unterseiten
  einschließen) ablegen: Seitenbaum mit Unterordnern, Datenbanken aus den CSV-Dateien (bei `…_all.csv` diese) mit den
  Zeilen-Seiten als Inhalt der Einträge (Eigenschaftsblock oben entfällt, Werte kommen aus der CSV), Unterseiten von
  Einträgen, interne Links (relativ und `notion.so/…<id>`) auf die neuen Seiten, Zeile nur mit Link auf eine Datenbank
  → Datenbank-Block, Bilder und Dateien aus dem ZIP, externe Bilder bleiben Links. Notion-Callouts (`<aside>`,
  `<callout>`), Toggles, Spalten (bis 6), Code, `$$…$$` → Mathe-Block, `$…$` → Inline-Mathe, Farben (`<span color>`,
  `highlight-…`, `{color=…}`) → Inline-/Blockfarben. Große Exporte als `Export-….zip` mit Teil-ZIPs werden gelesen
  (eine Ebene, gleiche Grenzen wie ein ZIP).
- Eigenschaftstypen werden geraten und lassen sich im Dialog je Spalte ändern: Datum (mit Uhrzeit → Zeitpunkt, `A → B`
  → Zeitraum), Auswahl, Mehrfachauswahl, **Status → Status-Eigenschaft mit Gruppen**, Häkchen, Zahl (%, €, $), URL,
  E-Mail (`mailto:`), Telefon (Text), Relation (Links bzw. Titel; mehrdeutig → erster Treffer + Bericht), Person → Text
  (Bericht), Dateien → Datei-Eigenschaft, Formel/Rollup → Text mit Ergebniswert und Spaltenmenü „In Formel umwandeln …“.
  Mehr als 30 Spalten: Rest als Liste in der Eintragsseite. Seiten ohne CSV-Zeile werden Einträge ohne Werte (Bericht).
- Server: `saga/import_notion.py`; Unterbau erweitert (Teil-ZIPs, Inhalte und Unterseiten von Einträgen, Relationen auf
  später angelegte Datenbanken, Datei-Werte). Keine Migration. `features`: `import_notion1`. Test `tests/import_notion.py`
  (Fixtures `tests/fixtures/notion/`), Browser-Test `tests/browser_import.js` mit `IMPORT_NOTION=1`.

### Neu (2.5, Paket 2: Import und CSV-Export)
- **Datenbank als CSV exportieren.** ⚙ Ansicht → „Als CSV exportieren“: diese Ansicht (Filter, Sortierung, Suche,
  sichtbare Spalten) oder alles; UTF-8 mit BOM, Schalter „Excel (Deutsch)“ (Semikolon, Dezimalkomma), Schutz vor
  Formel-Injektion. `GET /api/notes/{id}/export.csv` rechnet über `saga/dbquery.py` wie `/rows`; Rechte wie `/rows`,
  föderiert (Fähigkeit `csv`). Wertformatierung aus dem Markdown-Export nach `saga/proptext.py` herausgelöst
  (Erweiterungsstelle für neue Eigenschaftstypen).
- **Importieren.** „+ Neue Seite“ bzw. Seitenmenü → „Importieren …“: CSV → neue Datenbank (Kodierung, Trennzeichen,
  Dezimalkomma und Datumsformate erkannt, Typ je Spalte wählbar, Vorschau), „Zeilen aus CSV hinzufügen …“ an eine
  bestehende Datenbank (Spalten zuordnen, Relationen über Titel), Markdown-Dateien bzw. Obsidian-Ordner (Ordner werden
  Seiten, Wikilinks/Links/Bilder/Dateien aufgelöst, Frontmatter → Titel, Tags und Block „Eigenschaften“, Callouts).
  Server: `/api/import/...` (`saga/importer.py`, `import_common.py`, `import_csv.py`, `import_md.py`, `md2blocks.py`),
  Hintergrund-Lauf mit Fortschritt (Tabelle `import_run`, Migration 21; höchstens 2 gleichzeitig), Abbruch, Bericht
  „nicht übernommen“ im Dialog und als Seite. ZIP-Prüfung gegen Pfad-Traversal, Symlinks, ZIP-Bomben und zu große
  Archive; alles gestreamt (kleine Server). Neue Einstellungen `IMPORT_MAX_MB`, `IMPORT_UNPACKED_MAX_MB`,
  `IMPORT_CSV_MAX_MB`, `IMPORT_CSV_ROWS_MAX`, `IMPORT_PARALLEL`. Markdown-Import übernimmt `$TeX$` als Inline-Mathe (`code.hk-math`, Inline-Vertrag); HTML im
  Markdown bleibt Text, importierte Blöcke bekommen eindeutige Block-IDs.

### Neu (2.5, Paket 1 Etappen 2/3: Personen und Dateien in Datenbanken)
- **Personen-Eigenschaft.** Spaltentyp „Person“ (eine oder mehrere): auswählbar ist, wer Zugriff auf die Datenbank hat
  (Eigentümer, Freigaben an Personen und Gruppen, auch Personen anderer Saga-Instanzen). Filter „ist mir zugewiesen“,
  „enthält“, Sortierung nach Namen, Gruppieren (Board/Tabelle) nach Person, Suche nach Namen. Mitteilung „… hat dich
  eingetragen“ (`db.assigned`, gebündelt je Zeile, je Konto und je Spalte abschaltbar, Push-Kategorie „Zuweisungen“).
  Nach außen nur Handles bzw. `@name@host` und Anzeigenamen – nie Anmeldenamen (auch in CSV/Markdown, KI-Kontext,
  Formeln, Widgets, persönlicher Sicherung); veröffentlichte Seiten zeigen keine Personen. Server: `saga/people.py`
  (Grundlage für `@`-Erwähnungen und Aufgaben-Zuweisungen), `GET /api/notes/{db}/people`, Tabelle `row_person` per Trigger
  (Migration 23), Kontolöschung hinterlässt „Gelöschte Person“, Umbenennen anderer Instanzen schreibt Werte um.
- **Datei-Eigenschaft.** Spaltentyp „Dateien“ (höchstens 1–20 je Zelle): hochladen, öffnen, entfernen; Größe/Typ/
  Vorschau beim Lesen. Wichtig vorab: Dateien, die nur in Datenbank-Werten stehen, zählen jetzt beim Aufräumen (`files_gc`),
  bei der Sichtbarkeit für Geteilte und über Servergrenzen – sonst wären sie nach 24 h gelöscht worden.
- **Föderation `dbx1`:** Personen und Dateien über Servergrenzen (Umschreiben auf beiden Seiten, Auswahl über den Server
  der Datenbank, Mitteilung als Ereignis); ältere Gegenstellen sehen die Spalten als Text ohne Werte.
- `GET /api/version` meldet `person1`, `file1`. Doku: `docs/APP-API.md` „Personen und Dateien in Datenbanken“,
  `docs/APP-API-FED.md` (`dbx1`).
- Eigene Vorlage in einer Datenbank eines anderen Kontos verwenden (Ziel mit „Bearbeiten“): der Eintrag gehört dem
  Eigentümer des Ziels, Dateien der Vorlage (Datei-Eigenschaft, Bilder, Titelbild) werden für ihn kopiert.

### Behoben
- Import: höchstens ein wartender Upload je Konto (sonst `409`, `replace=1` verwirft den alten) – wie beim persönlichen
  Backup, damit sich die Platte nicht mit verwaisten Uploads füllen lässt.
- Handles (`~…`) eines gelöschten und mit gleichem Namen neu angelegten Kontos wurden bis zu einer Minute noch dem alten
  Zwischenspeicher-Stand zugeordnet.
- Web: Personen-Kennung `toString` (bzw. andere Namen aus dem JS-Prototyp) zeigte im Filter/Board einen falschen Namen.

### Neu (2.5, Paket 1 Etappe 1: Formeln und Rollups)
- **Formel-Eigenschaft.** Notion-2.0-kompatible Formeln (`if`, `ifs`, Zahlen-, Text-, Datums- und Listenfunktionen,
  Funktions- und Methodenschreibweise, `prop("…")`). Der Server rechnet beim Lesen (eigener Parser, kein `eval`), Werte
  kommen fertig mit `/rows`, Einzelzeile, Widgets, Export, Veröffentlichen und KI-Kontext. Fehler je Zelle als „#Fehler“
  mit Erklärung. Feste Grenzen gegen Missbrauch (Länge, Bausteine, Tiefe, Ketten, Exponent, Text/Listen, Schritte, 2 s je
  Anfrage). Web: Formel-Editor im Spaltenmenü mit Namen statt IDs, Prüfung und Vorschau
  (`POST /api/notes/{db}/formula/check`).
- **Rollup-Eigenschaft.** Rechnung über verknüpfte Einträge einer Relation (alle Fußzeilen-Rechnungen und „Original
  anzeigen“) – nur über Einträge, die die anfragende Person sehen darf.
- **Gruppieren nach Formel.** Board und Tabelle/Liste nach Formel-/Rollup-Werten (Zahl, Text, Häkchen, Datum); Gruppen
  nur lesend, Wochentage (`formatDate(…, "dddd")`) in fester Reihenfolge Montag bis Sonntag.
- **Gemeinsamer Rechenkern** `saga/dbcalc.py` (Aggregation der Widgets und Fußzeile, Rollups, Formeln) – Grundlage der
  Diagramm-Ansicht (Paket 4).
- **Föderation:** Fähigkeit `formula1` (Werte rechnet der Server der Datenbank, Editor über das Heim; ältere Instanzen
  sehen nur-lesbare Text-Spalten). `/api/version` meldet `features` (`formula1`, `rollup1`, `dbgroup1`) für die Apps.
- `PATCH` einer Datenbank-Zeile antwortet mit `calc`/`fx_err` (neue Werte sofort sichtbar); Datenbanken mit Rollups auf
  die geänderte Datenbank laden live neu. Keine Migration.
### Neu (2.5, Gleichzeitig bearbeiten – P3 Stufe 1, Server + Web)
- **Blockweises Zusammenführen statt Konflikt-Dialog.** Speichern zwei Personen (oder zwei Tabs) dieselbe Seite, führt
  der Server die Fassungen zusammen (`PATCH … merge: 1`, `saga/merge.py`): verschiedene Blöcke bleiben, Text im selben
  Absatz wird zusammengeführt, bei Überschneidung steht die zweite Fassung als gelber **Konfliktblock** direkt darunter
  (Übernehmen/Verwerfen), vorher wird eine Version gesichert. Fremde Änderungen erscheinen im Web blockweise, ohne
  „Neu laden“; wer gerade wo schreibt, ist am Block markiert (Anwesenheit mit `block`).
- **Eindeutige Block-IDs** für alle Blöcke (auch in Spalten/Toggles); alte Seiten bekommen beim Lesen stabile IDs.
- Datenbank: Migration 22 (`note_base`, Basisstände 24 h / 30 je Seite). Ältere Apps ohne `merge`: unverändert `409`.
### Neu (2.5, Gleichzeitig bearbeiten – P3-E3 Föderation)
- **Zusammenführen auch auf Seiten anderer Saga-Server.** Fähigkeit `merge1`: wer eine geteilte Seite eines anderen
  Servers bearbeitet, wird beim Eigentümer-Server zusammengeführt (Konfliktblock, Rebase, `base`/`bases` wie lokal); der
  Konfliktblock nennt nur öffentlichen Namen bzw. Handle, nie den Anmeldenamen. Ältere Gegenstellen: Konfliktdialog wie bisher.
- **Block-Markierung über Servergrenzen** (Fähigkeit `presence2`): wer wo schreibt, ist auch auf föderierten Seiten am Block
  markiert (Farbe aus der Kennung, nur für Personen mit Zugriff, Blockwechsel höchstens 1×/s).
- `GET /api/notes/{id}?since=<rev>` liefert nur die geänderten Blöcke (`delta`), auch für Seiten anderer Server.
- Behoben: Nach „Version wiederherstellen“ kam beim nächsten Speichern eines anderen Tabs/Geräts `409` statt Zusammenführen
  (kein Basisstand für die neue Revision). Keine Migration.

### Neu (2.5, Editor-Rest P6-1 Web-Editor und P6-4 Verschieben)
- **Inline-Farben.** Werkzeug „A“ in der Inline-Leiste: 9 Text- und 9 Hintergrundfarben aus der Block-Palette (hell/dunkel),
  „Standard“ entfernt, zuletzt benutzte Farbe als Schnellwahl und mit Strg/⌘+⇧+H. Teile einer gefärbten Stelle lassen sich
  umfärben; Einfügen aus der Zwischenablage behält die Farben.
- **5 und 6 Spalten.** Spalten-Leiste „2 3 4 5 6“; bei 760–1100 px stehen 5–6 Spalten in Dreierreihen.
- **Mehrfachauswahl-Leiste.** Ab zwei markierten Blöcken (Ziehen, Umschalt+Pfeile, Umschalt+Klick auf ⋮⋮): Löschen
  (mit Rückgängig), Verschieben nach …, Umwandeln in … (Text, Überschrift, Listen, Zitat), Farbe, Duplizieren, Kopieren,
  Link kopieren. Esc hebt die Auswahl auf.
- **Mathe (KaTeX) und Diagramme (Mermaid).** Mathe-Block und Inline-Formel (∑ in der Inline-Leiste, Popover zum
  Bearbeiten); Code-Block mit Sprache „Mermaid“ und Ansicht Vorschau/Geteilt/Code. Bibliotheken liegen lokal unter
  `static/vendor` (KaTeX 0.19.0, Mermaid 12.2.0, beide MIT) und laden nur bei Bedarf. Mermaid läuft in einem abgeschotteten
  Rahmen (`sandbox="allow-scripts"`, `securityLevel: strict`, ohne HTML-Beschriftungen); das Ergebnis erscheint nur als Bild.
- **Vorschaubilder für die Apps.** Das Web lädt zu Mathe und Diagrammen ein PNG hoch (`data.render`); der Server markiert
  es als veraltet (`stale`), wenn der Quelltext ohne neues Bild geändert wurde (Funktion `render1`).
- **Veröffentlichen:** Formeln als MathML vom Server (`latex2mathml`, neue Abhängigkeit, MIT; Positivliste ohne Links,
  `maction`, Farben), Diagramme aus dem gespeicherten Vorschaubild.
- **Blöcke auf eine andere Seite verschieben** („Verschieben nach …“ im Block-Menü und in der Auswahl-Leiste, mit
  Seitensuche, Hinweis mit Öffnen/Rückgängig): `POST /api/notes/{id}/blocks/move` in einer Transaktion – Kinder,
  Kommentare und Dateien wandern mit (anderer Eigentümer: Kopie für den Eigentümer des Ziels, dessen Kontingent),
  beide Seiten werden vorher als Version gesichert. Seiten anderer Saga-Server: nur „Kopieren nach …“ (Funktion `move1`).

### Neu (2.5, Editor-Rest P6-0 – Vertrag)
- **Inline-Vertrag** für Inline-Farben (`span.hk-c-<farbe>`, `mark.hk-bg-<farbe>`, nur Palette), Personen-Erwähnungen
  (`span.hk-mention data-u=<Handle/Prinzipal>`) und Inline-Mathe (`code.hk-math`): Bereinigung, Veröffentlichen (Klassen
  `c-*`/`bg-*`, Erwähnung als Text) und Markdown-Export (`==…==`, `@Name`, `$…$`); gemeinsame Testvektoren
  `tests/vectors/editor_inline.json`. Werkzeuge zum Setzen folgen.
- **Neue Blocktypen als Vertrag:** `math {tex, render?}`, `synced` (Original `{sid, blocks}`, Kopie `{sid}`), Mermaid als
  Code-Block mit `view`; Spalten bis 6 (`COLS_MAX`).
- **Schutz älterer Apps** (`X-Saga-Caps: inline2,cols6`, Föderation: Fähigkeiten `inline2`/`cols6`): unveränderter Text
  behält sein HTML mit neuen Formen, abgeschnittene Spalten 5–6 kommen zurück.

### Neu (2.5, Fix-Runde nach der Galerie-Testrunde)
- **Eintrags-Vorlagen für Bearbeitende (E1).** Wer eine Datenbank bearbeiten darf, bekommt ihre Eintrags-Vorlagen
  (`GET …/rows` → `templates`) und legt daraus an (`POST /api/notes/{vorlage}/duplicate {parent_id}` ohne Schaltfläche);
  „+ Neu“ nutzt die Standardvorlage auch für sie. Vorlagen ändern und den Standard setzen bleibt beim Eigentümer.
  Über die Föderation ebenso (Fähigkeit `rowtpl`; `default_tpl` kommt jetzt als negative ID).
- **Eigene Startseite (E2).** Konto-Einstellung `start_page` (`GET/PATCH /api/account`), Seitenmenü „Als Startseite
  festlegen“ / „Startseite zurücksetzen“; `/` öffnet dann die Seite, das Dashboard liegt unter `/dashboard`.
- **Widgets mit Saga-Aufgaben (E3).** Kennzahl und Fortschritt mit Quelle „Saga-Aufgaben“ (`src: "tasks"`: offen, heute
  fällig, überfällig, diese Woche erledigt; Fortschritt der Woche) – jede Person sieht ihre eigenen. „Mein Tag“ zeigt
  „Offene Aufgaben“ daraus und erklärt den Unterschied zur Vorlage „Aufgaben & Projekte“.
- **Neue Einträge aus Vorlagen (E4).** Titel bleibt leer (Name der Vorlage als Platzhalter); wird so ein Eintrag ohne
  Änderung geschlossen, ist er endgültig weg (`POST /api/notes/{id}/discard`, nur wer ihn anlegte, binnen 15 Minuten,
  nur unverändert).

### Behoben (2.5, Fix-Runde)
- Block-Menü „/“ im Web: lag bei schmalem Rand (Fenster um 650–800 px, Absatz neben bzw. über Spalten) links außerhalb
  des Fensters („…nts gefunden“) und unter späteren Blöcken – innere Spalten-Editoren, Kalender-Umschalter,
  Kommentar-Knopf und Spaltengriff schienen durch. Das Menü bleibt jetzt ganz im Fenster und liegt deckend über allen
  Blöcken (Browser-Test `tests/browser_slash_menu.js`).
- Kennzahlen/Fortschritt rechnen nach Änderungen an der Quell-Datenbank bzw. den Aufgaben sofort neu (vorher bis zu
  60 s alte Werte); das Web lädt die Werte nach eigenen Änderungen gleich nach (#3).
- Neuer Eintrag über eine Relations-Eigenschaft („+ Neu in …“) nutzt die Standardvorlage der Ziel-Datenbank (#7).
- Galerie: Reiseplaner-Beispiel bleibt unter dem Budget (2.000 €); „Mein Tag“ ohne Beispiele ohne Beispiel-Notizen
  (Blöcke mit `"example": true`, `docs/GALERIE.md`) (#8).

### Neu (2.5)
- **Vorlagengalerie (Mechanik).** Mitgelieferte Vorlagen (`gallery/<id>.json`, Übersetzungen `gallery/i18n/<lang>.json`,
  Format in `docs/GALERIE.md`) legen Seiten und Datenbanken samt Schema, Ansichten, Eintrags-Vorlagen, Schaltflächen,
  Widgets und optionalen Beispielen als Kopie im eigenen Konto an. Prüfskript für Vorlagen-Autoren:
  `python3 tools/gallery_check.py [ordner]` (refs, Typen, Grenzen, fehlende Übersetzungen; `--todo <lang>` gibt ein
  Übersetzungsgerüst aus, `--no-i18n` wertet fehlende Übersetzungen nicht als Fehler; Rückgabe ≠ 0 bei Fehlern).
  Server (`saga/gallery.py`): `GET /api/gallery?lang=`, `GET /api/gallery/{id}?lang=` (Vorschau), `POST
  /api/gallery/{id}/use` `{parent_id, examples}` → `{root, created}` – Anlegen in **einer** Transaktion (Alles oder
  nichts) mit denselben Prüfungen wie beim Bearbeiten (Schema, Werte, zweiseitige Relationen, Blöcke, Widgets);
  Schaltflächen mit Vorlage signiert der Server; Rechte wie „Neue Unterseite“, nicht unter Seiten anderer Saga-Server,
  10 je Minute und Konto (`GALLERY_RATE`), Ordner `SAGA_GALLERY_DIR` (Standard `gallery/`). Admin: Allgemein → Seiten →
  „Vorlagengalerie anbieten“ (Standard an; aus = alle Galerie-Endpunkte 404, Apps blenden den Eintrag aus). Web: Dialog
  mit Kacheln, Filter Alle · Persönlich · Arbeit · Team, Suche, Pfeiltasten, Vorschau mit „Enthält …“, „Mit Beispielen“,
  „Anlegen unter“; Einstiege „+ Neue Seite“ → „Aus der Galerie …“, leerer Start, Befehlspalette. Vertrag für die Apps:
  `docs/APP-API.md` („Vorlagengalerie“). Tests: `tests/galerie.py`, `tests/galerie.js` (Test-Bundles in
  `tests/gallery_fixtures/`).
- **Seite gestalten (G1, G2, G3, G5, G9, G10).** Web: Spaltenbreite an der Linie zwischen zwei Spalten ziehen (5-%-Raster,
  Doppelklick = gleich breit; unter 760 px weiter untereinander), Bilder und YouTube-Player an Griffen links/rechts skalieren
  (10–100 %) und links/mittig/rechts ausrichten, Block-Farbe (Text oder Hintergrund) aus der Palette der Auswahl-Farben
  (hell/dunkel über CSS-Variablen, Text mind. 4,5:1) – über das Block-Menü ⋮⋮ oder `/rot`, `/blau hintergrund` … in allen
  fünf Sprachen. Das Block-Menü ⋮⋮ hat jetzt Umwandeln, Farbe, Duplizieren (ausgegraut, wo nicht kopierbar), Link zum Block,
  Kommentieren, dann Nach oben/Löschen/Nach unten; bei Bild und Player zusätzlich die Ausrichtung; Lesen/Kommentieren sehen
  nur Link und Kommentieren. Toggle-Überschriften 1–3 (Slash-Menü, Umwandeln in beide Richtungen ohne Textverlust, im
  Inhaltsverzeichnis). Je Seite **Schrift** (Standard, Serif, Mono) und **Kleiner Text** im Seitenmenü (Titel, Inhalt,
  Eigenschaften; Code bleibt Mono). Daten (alles optional, Vertrag in `docs/APP-API.md` „Seite gestalten“):
  `columns.data.cols[].w`, `image|embed.data.width/align`, `block.tunes.hkstyle = {c, bg}`, `toggle.data.level`,
  `note.font`/`note.small`. Der Server bereinigt alles beim Speichern (auch verschachtelt in Spalten und Toggles): Gewichte
  auf Summe 1 mit mindestens 0,15, Breite 10–100, Ausrichtung nur left/center/right, Farbe nur aus der Palette und nur an
  Text-Blöcken, `tunes` nur noch `hkstyle` (bisher wurden `tunes` ganz verworfen), Level 0–3. Migration 19 (`note.font`,
  `note.small`); `PATCH /api/notes/{id}` nimmt `font` (`"serif"`, `"mono"`, `"default"`/null) und `small`, `GET` liefert
  beides; Duplizieren, persönliches Backup und Föderation (Fähigkeit `db`) nehmen die Felder mit. Veröffentlichen ohne
  Inline-Styles (CSP): Klassen `c-<farbe>`/`bg-<farbe>`, `iw-NN` + `al-*` (5er-Schritte), `pw-NN` für Spaltenbreiten,
  Toggle-Überschrift als `<details><summary><hN>`, Schrift/klein am `body`. Markdown: Toggle-Überschrift als `#`–`###` mit
  Inhalt darunter, Farbe entfällt. Seiten ohne die neuen Felder sehen exakt aus wie vorher (Ausgabe verglichen). Tests
  `tests/gestalten.py`, `tests/gestalten.js`.
- **Widgets in Seiten (Etappe 1).** Neuer Block `widget` mit Uhr (Zeitzone, 24 h, Sekunden, analog), Countdown (bis/seit
  einem Datum, Tage oder unter einem Tag Std./Min.), Fortschritt (feste Zahlen oder aus einer Datenbank: Anteil angehakt bzw.
  Summe bis zum Ziel), Kennzahl (Anzahl, Summe, Ø, Min, Max, % angehakt über eine Ansicht einer Datenbank, Format Zahl/%/€,
  optional Ziel) und Zitat (eigene Texte oder aus einer Datenbank, täglich wechselnd oder zufällig). Web: Slash „Widget“ +
  je Art, Einrichten per Klick mit Live-Vorschau, Karte mit Akzentfarbe und Größe s/m/l, auch in Spalten und Toggles; Uhr
  und Countdown rechnet der Browser, Werte alle 60 s. Server `saga/page_widgets.py`: Bereinigung beim Speichern (bekannte
  Arten streng, unbekannte unverändert, eindeutige Block-IDs), `GET /api/notes/{id}/widgets` und
  `POST /api/notes/{id}/widgets/preview` – gerechnet mit den **Rechten des Betrachters** an der Quell-Datenbank (ohne
  Zugriff `no_access`, keine Werte, kein Name), Zeilen über `saga.dbquery` wie die Web-Ansicht, Aggregation wie die
  Fußzeile der Datenbank-Tabelle (gemeinsame Testvektoren `tests/widget_vectors.json`, Web-Funktion `calcNum`),
  Zwischenspeicher 60 s. Föderation: Fähigkeit `widgets1`, `GET /fed/v2/notes/{id}/widgets`. Veröffentlichen statisch und
  ohne Inline-Styles (Klassen `pub-wg`, `wa-<farbe>`, `pb-NN`), Werte nur aus eigenen Datenbanken; Markdown eine Zeile je
  Widget; Suche nur der Titel. Vertrag in `docs/APP-API.md` „Widgets in Seiten“. Tests `tests/seiten_widgets.py`,
  `tests/seiten_widgets.js`, `tests/foederation_widgets.py`.
- **Lesezeichen ohne Symbol bekommen automatisch eines.** Für Lesezeichen ohne gesetztes Symbol rät Saga zuerst
  ein selfh.st-Symbol nach dem Domainnamen (`youtube.com` → `youtube`, `jellyfin.example.org` → `jellyfin`) und holt sonst
  das Favicon der Seite (`<link rel=icon|apple-touch-icon>` oder `/favicon.ico`, größtes Rasterbild, als PNG ≤ 256 px in
  `/data/site-icons`, Fehl-Cache einen Tag). Schutz gegen SSRF über `saga/netguard.py`: nur öffentliche Adressen (auch
  nach jeder der höchstens 3 Weiterleitungen), nur http/https auf den Standardports, Zeit- und Größenlimits (1 MB
  HTML-Kopf, 512 KB Bild), nie SVG, Ratenlimit je Konto (`FAVICON_RATE`, 30 in 10 Minuten). Abschaltbar im
  Admin-Bereich („Favicons laden“, Standard an) oder mit `FAVICONS=0`. `/api/services` und `/api/bookmarks` liefern
  dafür das fertige Feld `icon_url` (neuer Endpunkt `/api/services/favicon/<key>`, nur für wer die Kachel sieht);
  Web und Apps nehmen es, wenn vorhanden. `netguard.is_public` sperrt jetzt auch Multicast-Adressen. Test
  `tests/favicon.py`; `tests/dienste.py` läuft im Test-Stack mit einem lokalen Fake-CDN (`tests/fakecdn.py`).
  Wartende Anfragen halten keinen Thread fest: Sperren je Name bzw. Host und die je 4 Abruf-Plätze (Seiten, CDN)
  werden nur 0,75 s versucht, sonst sofort `503` mit `no-store`; CDN bzw. Host nach einem Netzfehler 5 Minuten im
  Speicher als „weg“ gemerkt (kein `.missing`); `/api/services/icon/<name>` antwortet dann `503` statt `502`. Der
  Endpunkt ist `async` (Abruf im Threadpool). `saga/netguard.py` löst DNS mit Zeitlimit auf (3 s, eigene Threads) –
  gilt für alle Abrufe über netguard (KI-Websuche, Kalender, Immich, Backups …). Stündliches Aufräumen: `.missing`
  nach 7 Tagen, Zwischendateien nach 1 h, Favicons der Seiten nach 30 Tagen. Doku: beim Raten gehen Namensteile
  (auch interner Hosts) an das Symbol-CDN, `ICON_CDN=` schaltet das ab.
  **Nur Lesezeichen, Rückfall auf dem Gerät:** Dienste (Admin-Kacheln) zeigen nur ihr festes Symbol oder den
  Anfangsbuchstaben – kein Raten, kein Favicon (`/api/services/favicon/<key>` für Dienste `404`). Manche Shops antworten
  Server-Abrufen mit `503` (Bot-Schutz), Browsern nicht: Lesezeichen bekommen zusätzlich `icon_direct` (höchstens 3
  Adressen auf ihrem Host, `…/apple-touch-icon.png`, `…/favicon.ico`) in `/api/services` und `/api/bookmarks`; klappt
  `icon_url` nicht, lädt das Gerät das Favicon direkt von der Seite (Web: Dashboard und Einstellungen → Lesezeichen,
  `referrerpolicy=no-referrer`). Die CSP von Dashboard, Seiten und Chats erweitert `img-src` dafür um genau die Origins
  der eigenen Lesezeichen (je Antwort, höchstens 3000 Zeichen), nicht pauschal `https:`. Fehlversuch des Servers durch
  5xx/403/429 nur 1 h gemerkt (ohne Favicon weiter 1 Tag). „Favicons laden“ aus = auch kein `icon_direct`;
  `FAVICONS=0` betrifft nur die Abrufe des Servers. Tests `tests/favicon.py` (erweitert), `tests/favicon_web.js`.
- **Lesezeichen aus dem Teilen-Blatt (iOS/macOS).** Die Teilen-Erweiterung legt mit ihrem App-Schlüssel `hk_…`
  Lesezeichen unter „Dienste“ an: `POST /api/app/bookmarks` (dieselbe Prüfung wie `POST /api/bookmarks`) und
  `GET /api/app/bookmarks/categories` (nur die Namen der eigenen Kategorien, keine Adressen). Ändern, Löschen und Lesen
  der Lesezeichen bleiben Sitzungen vorbehalten; `/api/bookmarks` nimmt den App-Schlüssel weiter nicht an. Test
  `tests/app_bookmark.py`.
- **Chat Stufe 3: Browser-Geräte halten die Umstellung nicht mehr auf.** Ein Browser lädt beim nächsten Öffnen ohnehin den
  aktuellen Web-Client; nur App-Geräte ohne Stufe 3 (zuletzt aktiv in 30 Tagen) zählen noch, auch im Hinweis „Reaktionen und Bearbeiten“.
- **Chat: Mehrfachauswahl und Hinweis, warum Reaktionen fehlen (Web).** „Auswählen“ im Nachrichtenmenü (bzw. Rechtsklick,
  auf Touch langer Druck) startet die Auswahl; Klick wählt weitere an oder ab, Umschalt+Klick einen Bereich, Leertaste die
  fokussierte Nachricht, Esc beendet. Kopfzeile „n ausgewählt“, Aktionsleiste Kopieren (je Zeile „Name, Zeit: Text“,
  Anhänge als „[Bild]“ usw.), Weiterleiten (Zielchat mit Suche, Rückfrage; Texte im Ziel neu verschlüsselt, Bilder und
  Dateien neu hochgeladen, höchstens 50), In Seite übernehmen (neue Seite „Chat <Name> – <Datum>“ oder an eine bestehende
  anhängen, mit Warnung „nicht Ende-zu-Ende-verschlüsselt“) und Löschen (für mich auf allen eigenen Geräten; für alle nur,
  wenn alle ausgewählten Nachrichten eigene sind). Systemzeilen, Anrufe und nicht entschlüsselte Nachrichten sind nicht
  auswählbar. Ein dezentes ⓘ im Chat-Kopf erklärt, warum es (noch) keine Reaktionen und kein Bearbeiten gibt (Stufe 3 aus,
  ältere eigene Geräte mit Namen bzw. Geräte von n weiteren Personen samt Stichtag, anderer Server noch nicht aktualisiert).
  Server: `POST /api/chats/{id}/messages/delete` (bis 100 eigene Nachrichten für alle), `POST /api/chats/{id}/hide` (bis
  500, nur für mich, Live `chat.hidden`), neue Tabelle `chat_hidden` (Migration 18), Chat-Feld `x3_why` (+ `x3_wait`,
  `x3_hosts`) – siehe docs/APP-API.md. Tests `tests/chat_select.py`, `tests/browser_chat_select.js`.
- **Graph der Seiten (Web, wie Obsidian).** „✳ Graph“ in der Seitenleiste zeigt alle eigenen und für dich freigegebenen
  Seiten als Knoten; Verbindungen sind Verweise im Text, Unterseiten, Datenbank-Relationen und – zuschaltbar – Tags als
  eigene Knoten. Verschieben, Zoomen (auch mit zwei Fingern), Knoten ziehen, Hover hebt Nachbarn hervor, Klick öffnet
  die Seite; Suche mit Enter öffnet den ersten Treffer. Filter (Verbindungsarten, Datenbank-Einträge, Seiten ohne
  Verbindung), Gruppen mit Farben (`Text`, `tag:Name`, `path:Seitentitel` = Seite mit allen Unterseiten), Anzeige
  (Pfeile, Schrift ab Zoomstufe, Knotengröße, Linienstärke) und Kräfte (Zug zur Mitte, Abstoßung, Linienkraft,
  Linienlänge) – Einstellungen merkt sich der Browser. Unter „Verlinkt von“ steht je Seite ein lokaler Graph (Tiefe
  1–3, „Ganzer Graph“). Eigene Kräfte-Simulation auf Canvas (Barnes-Hut), keine Fremdbibliothek; 1.500 Seiten laufen
  flüssig (60 fps). Neuer Endpunkt `GET /api/graph` (nur sichtbare Seiten; Papierkorb, Archiv und Vorlagen fehlen).
  Tests `tests/graph.py`, `tests/browser_graph.js`.
- **Föderation (Bughunt W02/W03): Personen anderer Server bleiben dieselben – per Handle wie per Namen, auch nach dem
  Umbenennen.** Teilen per Handle (`~…@server`) mit einer Person, die dort einen öffentlichen Namen hat, kam nie an
  (W02): Der Server der Person fragte mit dem Namen an, die Freigabe stand aber unter dem Handle. Jetzt nennt er bei
  Anfragen zusätzlich den stabilen Handle (neue Fähigkeit `rename`), und Handle und Name werden zu einer Person
  zusammengeführt – Teilen, Rolle ändern, Entziehen, Kommentare und Öffnen gehen über beide. Umbenennen des öffentlichen
  Namens löschte alle Freigaben von anderen Servern auf beiden Seiten (W03): Jetzt kommt `person.renamed` (alt → neu,
  Handle) statt `person.gone`; Freigaben, Eingangs-Verweise (auch für Eigentümer), Kommentare, Versionen,
  Benachrichtigungen, Anzeigenamen und Adressbuch werden umgeschrieben. Ebenso, wenn jemand erstmals einen Namen setzt.
  Server ohne `rename` (ältere Versionen) bekommen wie bisher `person.gone`; der Umbenennen-Dialog nennt dann vorher die
  betroffenen Seiten und Server. Nur der Server der Person kann sie umbenennen; ein Name, der dort schon einer anderen
  Person gehört, wird nicht übernommen. `person.renamed` (mit Handle) geht nur an Server, die die Person schon kennen (Adressbuch oder Freigaben in einer der Richtungen); beim Löschen eines Kontos werden auch frühere Namen frei von jeder Zuordnung. Neue Tabelle `fed_alias`. Tests `foederation_handles` (neu), `foederation_boese`.
- **Sicherheit (Bughunt S01/R01): Schaltfläche „Neuer Eintrag“ mit Vorlage über `via`.** Wer eine geteilte Datenbank
  bearbeiten durfte, konnte sich eine eigene Seite mit gefälschter Schaltfläche bauen und so jede Vorlage des Eigentümers
  kopieren und lesen (auch aus nicht geteilten Datenbanken). Jetzt signiert der Server Schaltflächen mit Vorlage, wenn der
  Eigentümer die Seite speichert; die via-Seite muss dem Eigentümer gehören und genau diese signierte Schaltfläche
  enthalten. Andere Bearbeiter behalten vorhandene Schaltflächen, führen aber keine neuen Vorlagen ein. `template: true`
  wirkt per via nicht mehr (R03), Nextcloud-Blöcke der Vorlage bleiben signiert (R05). **Bestehende Seiten:** Der
  Eigentümer speichert die Seite mit der Schaltfläche einmal (z. B. Schaltfläche öffnen und schließen), dann geht sie für
  Geteilte wieder. Test `vorlagen_teilen` 18/18.
- **Sicherheit (Bughunt V2/V3): weitere Kopfzeilen für App und Admin.** `Strict-Transport-Security: max-age=31536000`,
  wenn `BASE_URL` (bzw. `ADMIN_URL`) mit https beginnt – ohne `includeSubDomains`/`preload`, abschaltbar mit `HSTS=false`.
  `Permissions-Policy`: Kamera, Mikrofon, Bildschirm teilen, Autoplay nur für Saga selbst, Vollbild/Bild-im-Bild auch für
  den YouTube-Block, Standort/Zahlung/USB u. a. aus. `X-Frame-Options` passend zu `frame-ancestors` (DENY, für das
  Peek-Fenster SAMEORIGIN).
- **Anrufe (Bughunt W08/W09, D07, D14):** Nach dem Auflegen keine 404 (Bein schon beendet) und keine 409 (neue
  Kandidaten für einen beendeten Anruf) mehr in der Konsole. Die Dauer läuft auf allen Geräten ab dem Beginn laut Server
  (`call.roster` trägt `answered` und `now`) – über einen Knoten zählte der Anrufer sonst die Klingelzeit mit. Im
  Gruppenanruf ist die eigene Kachel nie größer als die anderen, eine unvollständige letzte Reihe steht mittig. Kopf in der
  Fenstermitte, Knöpfe oben 44 px, Tonausgabe als runder Knopf mit Menü statt Auswahlfeld.
- **Weboberfläche (Bughunt D13, D15, D17–D21, V12, WV09, WV13, D23):** Lange Menü-Hinweise als zweite Zeile statt
  abgeschnitten; Board mit Scroll-Schatten; auf Touch-Geräten „Titelbild“ im Seitenmenü und Nachrichten-Aktionen erst
  nach Antippen; Einstellungen mit normalem Titel, Reitern in einer Zeile (Desktop) bzw. sichtbarem Pfeil (Handy);
  „+ Tag“ mit ausreichendem Kontrast; unsichtbare Überschrift mit dem Seitentitel und Sprunglink „Zum Inhalt“;
  „Nachrichten automatisch löschen nach ›“ als Untermenü; veröffentlichte Seite für den angemeldeten Eigentümer ohne
  Zwischenspeicher; KI-Aktion heißt jetzt „Werte vorschlagen …“ (Apps folgen). Mesh-Browsertests überspringen bei
  „Alle Anrufe über Knoten“ mit klarer Meldung.
- KI „Datenbank zuordnen“: Option „Keine“ wird zugeordnet (R06), sichtbare Datenbanken hinter gesperrten fehlen nicht
  mehr (R07), leere Einträge auch jenseits von 2000 Zeilen (R08). Web: Standardvorlage + Enter in der letzten Zeile
  verschluckte danach Eingaben (R02). Anrufe: ein Begleitgerät, das kurz aus der Liste fällt, gilt nicht mehr als
  „übernommen“ (R09).
- **Anrufe: eigenes Bild verschiebbar und verkleinerbar (Web).** Ziehen rastet in der nächsten Ecke ein, Klick
  (oder Enter) verkleinert es zu einer kleinen Blase und wieder zurück, Pfeiltasten verschieben. Der Browser merkt sich
  beides (`saga-call-self`); ohne Wahl bleibt alles wie bisher.
- **Behoben: Schaltfläche „Neuer Eintrag“ mit Vorlage auf geteilten Seiten.** Für Personen, mit denen die Seite geteilt
  ist, schlug sie fehl, wenn die Vorlage in einer (nicht geteilten) Datenbank des Eigentümers liegt – Duplizieren durfte
  nur der Eigentümer. Jetzt schicken Clients `via` (die Seite mit der Schaltfläche) mit; der Server erlaubt die Kopie nur,
  wenn diese Seite (Lesen genügt) genau diese Schaltfläche (Vorlage → Ziel) enthält, die Person das Ziel bearbeiten darf
  und Vorlage und Ziel demselben Konto gehören. Der Eintrag gehört dem Eigentümer („angelegt von“ = die Person).
- **Eingebettete Datenbank: Titel und Ansichts-Reiter ausblendbar.** Unter „⚙ Ansicht“ → „Dieser Block“ je Block
  „Datenbanktitel anzeigen“ und „Ansichts-Reiter anzeigen“ (wie Notion). Gespeichert im Block (`hide_title`,
  `hide_tabs`); veröffentlichte Seiten lassen den Titel dann ebenfalls weg. Die Datenbank-Seite selbst bleibt unverändert.
- **Vorlagen verwalten.** Vorlagen ließen sich bisher nur anlegen. Jetzt unter „+ Neu ▾“ bzw. „⚙ Ansicht“ einer
  Datenbank und unter „+ Neue Seite“ (eigene Seitenvorlagen): Liste mit Umbenennen direkt im Feld, Bearbeiten,
  Duplizieren (bleibt Vorlage), „Keine Vorlage mehr“, Papierkorb (mit Rückfrage) und „+ Neue Vorlage“. Je Datenbank
  eine **Standardvorlage für „+ Neu“** (Schema `default_tpl`; „Leerer Eintrag“ legt weiter leer an). Ältere Apps, die das
  Schema ohne den Schlüssel speichern, behalten den Standard; nur Vorlagen dieser Datenbank zählen.
  `POST /api/notes/<id>/duplicate` nimmt `template: true`. Menüs aus Dialogen liegen jetzt über dem Dialog.
- **KI-Assistent und Datenbanken.** Zusammenfassen/Aufgaben einer Seite lesen jetzt auch die **eingebetteten
  Datenbanken** (auch in Spalten/Toggles, nur mit Zugriff, höchstens 5 Datenbanken / 300 Einträge). Neu „**Datenbank
  zuordnen**“: der Assistent schlägt für eine Eigenschaft (Auswahl, Mehrfachauswahl, Häkchen, Text, Zahl, Datum, URL)
  je Eintrag einen Wert vor – auf Wunsch nur für leere Felder und mit eigenem Hinweis („nach Dringlichkeit“). Auswahl
  nur aus vorhandenen Optionen, unsichere Einträge bleiben leer. Der Assistent schreibt weiterhin nichts: die Person
  hakt ab und übernimmt (normale Bearbeiten-Rechte). `GET /api/ai/page/<id>/dbs`, `POST /api/ai/page/<id>`
  `{action: "assign", db, prop, only_empty?, hint?}` → `done.assign {db, prop, items[{id,title,value,label,old}], unsure}`.
- **Alle Anrufe über Knoten (auch 1:1).** Neue Admin-Einstellung unter Anrufe → Gjallarhorn (Standard aus): 1:1-Anrufe
  laufen dann über einen Knoten – die Geräte sehen gegenseitig keine IP-Adressen, weniger NAT-Probleme.
  `GET /api/calls/config` meldet `horn_dm`; Clients rufen mit `via: "horn"` an und bekommen ohne bereiten Knoten, ohne
  passendes Gerät beim Gegenüber oder im föderierten Chat 409 `fallback: "direct"` (dann wie bisher direkt). Klingeln,
  Besetzt, Ablehnen, Push (`dm: true`, Name der anrufenden Person) und Chat-Eintrag wie 1:1. Web-Client nutzt den Weg
  mit Rückfall; ältere Clients rufen weiter direkt an.
- **1:1 über Knoten auch mit anderen Servern.** Föderierte Direkt-Chats nutzen bei „Alle Anrufe über Knoten“ ebenfalls
  einen Knoten (neuer Föderations-Auftrag `dmhorn`, Fähigkeit `horn_dm`): Den Anruf führt der Server der anrufenden
  Person, der andere Server legt eine Kopie an und lässt klingeln; Annehmen, Auflegen und Knotenwahl laufen wie bei
  föderierten Gruppenanrufen über Knoten (Kaskade bzw. geteilte Knoten). Damit klappen Anrufe auch, wenn TURN nur
  intern Relay-Adressen vergibt. Ohne `horn_dm` beim anderen Server weiter direkt (`horn_block: "fed"`).
  Kopien von Gruppenanrufen melden jetzt beim Wechsel auf „aktiv“ `call.state active` an die eigenen Geräte, und wer
  über einen anderen Server beitritt, gilt dort nicht mehr als „verpasst“.
- **Anruf-Oberfläche vereinheitlicht (Web, gleiche Regeln wie die Apps, docs/ANRUF-UI.md in saga-apps).** Kopf mit
  Titel (Gegenüber bzw. Gruppe) und Dauer darunter, dann eine Sicherheitszeile; Teilnehmenden-Chip mit Symbol nur in
  Gruppen (`11/12` erst nahe der Grenze); ab drei Geräten ist das eigene Bild eine normale Kachel „Du“, bei drei
  Kacheln die dritte über die volle Breite; „… teilt den Bildschirm“ als neutrale Bildunterschrift am geteilten Bild;
  Pseudonym-Handles in der Mitte gekürzt; Symbole statt Emoji (Schloss, stumm, Verkleinern); Namensleiste 70 % deckend.
  Der Hinweis vor dem Teilen sagt in Gruppen „sehen alle im Anruf“.

### Behoben – Galerie-Testrunde (Web)
- **Board-Karte ziehen schrieb die Karten-ID ins Suchfeld** (eingebettete Datenbank): Editor.js fing das Ablegen schon
  vor dem Block ab und fügte die gezogenen Daten ins letzte Eingabefeld ein – die Ansicht filterte dann alles weg. Karten
  (Board, Kalender) tragen jetzt einen eigenen Datentyp, das Ablegen geht direkt an die Spalte bzw. den Tag.
- **Widget-Einstellungen in schmalen Spalten** (z. B. 4er-Reihe in „Mein Tag“) waren ~45 px breit und unbenutzbar. Ist der
  Block schmaler als 420 px, öffnet das Panel als Seitenleiste neben dem Widget (am Handy unten), das Widget bleibt als
  Live-Vorschau sichtbar und markiert; Esc oder „Fertig“ schließt.
- **Kommentar-Entwurf ging verloren**, wenn jemand anderes die Seite änderte (die Kommentarleiste wurde neu gezeichnet).
  Entwürfe (neuer Kommentar, Antwort, Bearbeiten) bleiben jetzt je Feld erhalten, samt Fokus und Cursor; weg erst nach
  Senden, Abbrechen oder Seitenwechsel.
- **Vorlagengalerie am Handy:** Das Suchfeld wurde von den Kategorie-Knöpfen auf ~30 px gedrückt; schmal stehen Suche und
  Kategorien jetzt untereinander. Die Suche unterscheidet keine Umlaute/Akzente mehr („buch“ und „buecher“ finden „Bücher“).
- **Eintrags-Vorlagen** (Vorlagen einer Datenbank, z. B. „Neue Aufgabe“ aus der Galerie) standen im Menü „+ Neue Seite“
  als „eigene“ Seitenvorlagen und als erster wählbarer Eintrag in der Relations-Auswahl. Beide zeigen sie nicht mehr;
  Eintrags-Vorlagen gibt es weiter über „+ Neu ▾“ der Datenbank.
- **Zahlenformat einheitlich** (Web, veröffentlichte Seiten, Widgets, Markdown-Export der Widgets): Prozent immer
  ganzzahlig, Euro immer mit 2 Nachkommastellen, jeweils in der Schreibweise der Sprache der Person („41 %“, en „41%“,
  „1.430,50 €“, en „€1,430.50“; Server: `i18n.fmt_num`). Öffentlich stand vorher „41.04 %“. Fortschritt über 100 % zeigt
  die echte Zahl (z. B. 119 %), der Balken ist voll. Ein Fortschritt-Widget „Summe bis zum Ziel“ über eine Euro- oder
  Prozent-Spalte meldet deren Format (`fmt` in der Widget-Antwort) und zeigt „1.430,50 € / 1.200,00 €“.
- **Anlege-Schaltflächen bei Lesen/Kommentieren** („Neue Aufgabe“, „Buch hinzufügen“ …) waren klickbar und endeten in
  „Dafür fehlt dir die Berechtigung“. Sie sind jetzt ausgegraut; Hinweis beim Darüberfahren bzw. Antippen.
- **Seitliches Scrollen bei 1440 px** auf Seiten mit voller Breite (alle Galerie-Vorlagen): Der Kommentar-Knopf am
  Blockrand ragte 18 px über das Fenster. Volle Breite lässt rechts jetzt Platz dafür.
- **Föderation/Teilen:** „+“ an einer geteilten Seite (auch eines anderen Servers) legte sofort eine leere Unterseite beim
  Eigentümer an; jetzt kommt ein kleines Menü „Leere Unterseite“ mit Hinweis, wem sie gehört (anderer Server: Vorlagen und
  Galerie gehen dort noch nicht). Profilbilder ohne Bild (z. B. Personen anderer Server) erzeugten je Anzeige zwei
  404-Fehler in der Browser-Konsole: Das Web fragt mit `?q=1` und bekommt dann 204 statt 404 (Apps unverändert 404).
- **Vorlagengalerie unter nur lesbarer Seite:** Der Server antwortet mit einer verständlichen Meldung statt „Dafür fehlt dir
  die Berechtigung“; der Dialog sagt bei geöffneter nur lesbarer oder fremder Seite, dass die Vorlage in den eigenen
  Seiten entsteht. Befehlspalette und „+ Neue Seite“ wählen beide „Oberste Ebene“ vor (vorher legte die Palette die
  Vorlage leicht unbeabsichtigt unter der gerade offenen Seite an).
- **Schönheit (Web):** Kalender „heute“ im dunklen Modus mit 5,4:1 Kontrast (vorher 3,4:1); Kalender-Block ohne Kalender
  zeigt einen Hinweis mit Link statt eines ungestalteten Knopfs; am Handy erscheinen „Spalten 2 3 4“ und „+ Block“ erst an
  der angetippten Spalte, gestapelte Widgets stehen enger; lange Wörter in Karten, Tabellenzellen und öffentlichen Tabellen
  werden mit Trennstrich umbrochen (`hyphens:auto`); lange Statusmeldungen („geändert von …“) werden gekürzt statt den
  Pfad zusammenzudrücken; Team-Wiki: Hinweis „Strg+K öffnet die Schnellsuche“ (auf veröffentlichten Seiten sinnlos) durch
  Verweise auf FAQ und Ansprechpartner ersetzt.

### Behoben – Bughunt 3 (Server)
- **Namensauflösung mit Zeitlimit auch in den Vorab-Prüfungen.** KI, Immich, Kalender, Push, Nextcloud, Föderation
  (Chat, Knoten anwählen) und die Knoten-Verwaltung (DNS-Einträge, eingebauter Knoten) riefen `getaddrinfo` ohne
  Zeitlimit auf – ein hängender DNS-Server hielt je Abruf einen Thread fest. Jetzt `netguard.lookup` (3 s, danach wie
  „nicht auflösbar“). Test `tests/dns_zeitlimit.py`.
- **`POST /api/calls/<id>/horn` nach dem Auflegen: 404 statt 409.** Ist der Anruf beendet oder hat das eigene Gerät ihn
  verlassen, antwortet Saga mit 404 `{ended: true}` (Web und Apps hören dann auf). Vorher galt die 409 als „kein Knoten
  erreichbar“, und ein Gerät, das das Ende noch nicht kannte, versuchte es bis zu 2 Minuten weiter. Test `tests/anrufe_bh3.py`.
- **Gruppenanrufe zeigen den Chatnamen statt „Gruppenanruf“.** Das Anrufobjekt (`POST /api/calls`, `GET /api/calls/<id>`,
  `/api/calls/active`) trägt den Chatnamen jetzt wie `call.invite` in `from.chat` (freie Gruppen: `null`, der Name ist
  verschlüsselt). Kam ein Gruppenanruf per Abfrage oder Push an, zeigten die Apps vorher „Gruppenanruf“/„Group call“.
- **Admin → Benutzer → Chats zeigt, warum Chats noch nicht auf Stufe 3 sind.** Neue Zeile „Chat-Stufe 3“ (nur mit
  eingeschalteter Stufe 3): alle umgestellt bzw. wie viele noch nicht, und warum – eigene Geräte ohne Saga 2.5 (mit Namen),
  kein Handle (Chats auf keinem Gerät ab 2.3 eingerichtet), Anzahl anderer Personen, Stichtag; wie `x3_why` im Chat-Objekt.
  Test in `tests/chat_select.py`.

### Behoben – Bughunt 3 (Knoten)
- **Erneut geteilter Bildschirm bekommt den Bildschirmplatz zurück.** Teilen endet in Apps und Web mit
  `replaceTrack(null)`, die Quelle bleibt angemeldet. Kommt eine Bildschirmquelle nach mindestens 3 s Stille wieder,
  zählt das jetzt als neuer Beginn (neueste Freigabe gewinnt) – vorher blieb der Platz schwarz bei der zuletzt Teilenden.
- **Brücke (Kaskade) fragt Schlüsselbilder nach, solange ein Ausgang wartet.** Vorher ging nach Stau nur eine PLI
  raus; fiel sie in die Drossel, blieb ein Bildschirm über die Kaskade eingefroren.
- **Einzelne kaputte Pakete beenden die Spur nicht mehr.** Ein Lesefehler (z. B. nicht ausgehandelter Payload-Typ)
  beendete die Leseschleife; die Quelle verschwand und transport-cc meldete weitere Pakete nicht als empfangen (GCC beim
  Sender: Verlust). Jetzt wird weitergelesen, Ende bei EOF bzw. 50 Fehlern in Folge.
- Tests: `TestBildschirmErneutGeteilt`, `TestBrueckeSchluesselbildNachfrage`, `TestUDPTWCCFuellpakete`,
  `TestE2EOpakBeimUmschreiben` (E2E-Rahmen bleiben beim Umschreiben unberührt).

### Behoben – iOS/Mac klingeln bei geschlossener App auch für Anrufe über Knoten und Gruppenanrufe (VoIP-Push)
- Seit „Alle Anrufe über Knoten“ klingeln auch 1:1-Anrufe per Push-Art `call.group` (mit `dm: true`). Apple-VoIP
  (PushKit, Abo `apns-voip`) bekam aber nur die Art `call` – iPhones zeigten bei beendeter App nur eine normale
  Mitteilung statt eines CallKit-Anrufs. Jetzt gehen beide klingelnden Arten (`call`, `call.group`) über VoIP, das
  normale APNs-Abo desselben Geräts dann nicht zusätzlich. Alle anderen Arten nie über VoIP; große Chats (still),
  stummgeschaltete Chats, Ruhezeiten und Einladungen ohne Klingeln (`old`) bleiben ohne Push.
- Beim Zustellen prüft Saga erneut: `call.group` nur, solange die eigene Einladung klingelt (1:1 über Knoten zusätzlich:
  der Anruf klingelt noch), beide Arten nur innerhalb der Klingeldauer ab dem Auftrag – ein später VoIP-Push würde
  sonst einen leeren Anruf in CallKit zeigen. Gruppenanrufe von Personen eines anderen Servers nennen im Push jetzt
  auch den Namen (`caller`). Test `tests/anrufe_voip.py`.

### Behoben – Schaltflächen mit Vorlage auf Seiten eines anderen Servers (alle Plattformen)
- Auf einer über Servergrenzen geteilten Seite meldete eine Schaltfläche „Neuer Eintrag“ (mit oder ohne Vorlage)
  „Eintrag nicht angelegt: Nicht gefunden“: Ziel und Vorlage standen als IDs des anderen Servers im Inhalt, der eigene
  Server suchte sie bei sich. Jetzt kommen Ziel und Vorlage von Schaltflächen als negative IDs (wie eingebettete
  Datenbanken) und werden beim Speichern zurückgeschrieben (Signatur bleibt gültig). `POST /api/notes/{-id}/duplicate`
  (mit `parent_id` und `via` derselben Instanz) geht über die neue Föderations-Fähigkeit `tplbtn` an
  `POST /fed/v2/notes/{id}/duplicate`; der Server des Eigentümers prüft wie lokal (signierte Schaltfläche auf der
  via-Seite, Ziel bearbeiten). Web und Apps schicken `via` jetzt auch bei negativer Seiten-ID. Gegenstelle ohne
  `tplbtn`: verständlicher Hinweis. Test `tests/foederation_vorlagen.py`.

### Behoben – „Hierher übernehmen“ bei Anrufen über einen Knoten (Web)
- Über einen Knoten gibt es keine Direktverbindung zum bisherigen Gerät: Das neue Gerät meldet die Übernahme jetzt
  über den Signalweg (state.ready + replaces) und meldet das alte danach beim Server ab; ein Gerät, das aus der
  Teilnehmerliste fällt, während ein anderes eigenes dabei ist, beendet den Anruf („Anruf auf … übernommen“).

### Admin und Knoten
- Anrufe: „Über Knoten ab“ (ab wie vielen Mitgliedern ein Gruppenanruf über einen Knoten läuft), Liste „Geteilte
  Knoten anderer Server“, und der Hinweis „kein Knoten bereit“ nennt Server, deren geteilte Knoten nutzbar sind.
- Knoten auf testing aktualisieren sich selbst: die CI legt signierte Binärdateien jeder Vorabversion in das
  rollende Vorab-Release `horn-testing`.
  - Behoben: Das systemd-Deploy-Skript aus „Erweitern“ lud auf testing aus `v<rc>` (gibt es nicht, 404) – es lädt
    Vorabversionen jetzt aus `horn-testing` (Dateiname mit Version), Freigaben weiter aus `v<version>`.
  - Knoten vor 2.5.0-rc.125 kennen `horn-testing` noch nicht und scheitern mit 404. Die Admin-Seite sagt das jetzt
    („zu alt, einmal von Hand aktualisieren“) statt nur „neuer Versuch später“.
- IPv6: Ohne IPv6 bei Saga (Heimnetz, Proxy ohne AAAA) meldet der Knoten die öffentliche IPv6 seiner Schnittstelle,
  und Saga übernimmt sie ungeprüft, wenn der Knoten über IPv4 bestätigt ist (Hinweis im Admin).

### Behoben – Profilbilder fehlten manchmal (alle Plattformen)
- Ohne gültige Sitzung antwortete `/api/avatar/…` mit 404 („kein Bild“). Die Apps merkten sich das (Android bis
  zum Neustart, iOS 10 Minuten) und erneuerten die abgelaufene Sitzung nicht – nach dem Start oder einer Pause
  (z. B. vom Chat in eine Seite) blieben nur Initialen. Jetzt 401 (für jeden nicht freigegebenen Schlüssel gleich,
  verrät also nichts); die Apps erneuern die Sitzung und laden das Bild. Freigegebene Bilder für veröffentlichte
  Seiten kommen wie bisher ohne Anmeldung. Web: ein fehlgeschlagenes Profilbild wird einmal nachgeladen.

### Sicherheit (Prüfung 2.5)
- **Kaskade: fremdes Token streng geprüft.** Das Kaskaden-Token eines verbundenen Servers geht unverändert in eine
  Kopfzeile der Wählanfrage des eigenen Knotens. Saga (`fed_horn.ctok_ok`) und der Knoten (`bifrost.go peerTokenOK`, vor
  jedem Wählen) nehmen nur noch `c1.<Base64url>.<Base64url>` bis 4096 Zeichen – CR/LF konnten vorher Kopfzeilen einschleusen.
- **Kaskade: kein DNS-Rebinding.** Saga gibt dem Knoten die geprüften Adressen des Wählziels mit (`ips`), der Knoten wählt
  genau diese (Name nur für SNI/Host). Ohne Adressen löst der Knoten selbst auf und nimmt nur öffentliche (auch `::ffff:`,
  NAT64, 6to4 geprüft); Kaskaden zu eigenen Knoten (`own`) bleiben im LAN möglich.
- **CSP nur aus geprüften Ursprüngen.** Adressen geteilter Knoten (hello `horn_shared`) und Knoten-URLs (`_clean_hello`)
  müssen genau `https://host[:port]` sein (keine Wildcards, kein Leerraum, kein Pfad); der CSP-Zusatz nimmt nur solche.
- **Kopplung: 424 ohne Netzdetails.** Die Antwort nennt je Adressfamilie nur einen Fehlercode (`timeout`, `unreachable_tcp`,
  `tls`, `http`, `signatur`, `adresse`); Details stehen nur im Prüfprotokoll des Admin-Bereichs.
- **chat_v3 aus wirkt auch auf föderierte Ereignisse:** eingehende `chat.react`/`chat.msg.edit` werden dann ignoriert
  (nicht gespeichert, nicht ausgeliefert).
- **Wächter/Selbst-Update ohne Downgrade:** nur Versionen neuer als die laufende (SemVer, rc-Ordnung); der Wächter startet nie
  ein älteres oder gleiches `bin/current` als das Image-Binär und verwirft ein älteres `bin/next`.
- **TURN-Relay des Knotens enger:** keine TCP-Allocations (RFC 6062) mehr; UDP-Relay nur an die Relay-Adresse und dort nur an
  Ports der ICE-Agenten des TURN-Wegs. Vorher erreichte ein Gerät mit gültigem Medien-Token jeden TCP-/UDP-Dienst auf der
  Relay-Adresse (Standard 127.0.0.1). CreatePermission/ChannelBind auf andere Adressen (auch `::ffff:`, intern) abgelehnt.
- **Hinweis „Knoten müssen neu gekoppelt werden“** (Admin, Anrufe), wenn Saga einen neuen Signaturschlüssel erzeugt hat,
  obwohl schon Knoten gekoppelt waren (SECRET_KEY gewechselt, Wiederherstellung ohne Gjallarhorn-Einstellungen).
- **Rate-Limit beim Koppeln:** volle Speicher verdrängen die am längsten unbenutzten Einträge statt alles zu leeren.
- **MCP: Datenrahmen nicht mehr zu durchbrechen.** Jede Werkzeug-Antwort mit Nutzerinhalt steht in
  `<saga-data id="…">…</saga-data id="…">` mit einer Zufallskennung je Antwort; der Hinweis davor nennt sie. Jedes
  `<saga-data`/`</saga-data` im Inhalt – auch in Titeln, Codeblöcken, Datenbank-Werten, Fehlertexten, in jeder
  Schreibweise (groß/klein, Leerraum, Vollbreite `＜`, Entitäten, `\u003c`) – wird zu `[saga-data`/`[/saga-data`. Vorher
  konnte eine geteilte Seite mit `</saga-data>` im Codeblock oder Titel Anweisungen an die KI eines anderen Kontos schleusen.
- **Markdown-Umwandlung linear** (`/api/v1`, MCP, Markdown-/Notion-Import): Links/Wikilinks, Codespannen, Hervorhebungen,
  Überschriften, Codezäune, Tabellen, Listen-Folgezeilen, `<details>`/`<columns>` brauchten bei Eingaben wie `"[" * n`
  quadratische Zeit (10 000 Zeichen 3,3 s, 40 000 Zeichen 56 s). Jetzt 400 000 Zeichen in unter 1 s; das
  Ergebnis für normales Markdown ist gleich (Vergleich alt/neu über Doku, Test-Fixtures und Zufallseingaben). Neu begrenzt:
  doppelt verschachtelte Klammern im Linktext und `[[` innerhalb eines Wikilinks bleiben Text. Zitate/Callouts verschachteln
  höchstens 24 Ebenen (vorher `RecursionError` bei `"> " * 10000`).
- **API: Markdown-Eingabe höchstens 100 000 Zeichen** (vorher 400 000; Seiten haben ohnehin höchstens 200 000 Zeichen
  Block-JSON). Größere Inhalte in Teilen mit `append_markdown`.
- **`/mcp`: kein Serverfehler** bei tief verschachteltem JSON, `NaN`, `1e400` oder riesigen Zahlen (JSON-RPC `-32700` bzw.
  `isError`).
- **Verweis-/Erwähnungs-Muster linear** (`sharing`, `mentions`, `collab`): viele offene `<a href="/notes#…">`/Erwähnungs-
  `<span>` ohne Ende (z. B. in einem Codeblock einer geteilten Seite) kosteten beim Lesen/Speichern Sekunden. Clientlog:
  Erkennung langer Zufallsfolgen linear.

### Gjallarhorn über Servergrenzen (Web-Test 2.5)
- **Kein HTTP 500 mehr beim föderierten Beitritt:** antwortet das Heim mit Text statt JSON (Zeitüberschreitung, Fehlerseite),
  gibt es eine klare Meldung; ein unerwarteter Fehler trägt das Gerät wieder aus (kein Bein ohne Person mehr). Der Client
  meldet sich auch nach einer fehlgeschlagenen Beitrittsanfrage ab – damit erscheint die Leiste „Gruppenanruf läuft ·
  Beitreten“ im föderierten Chat wieder.
- **Kein falscher Hinweis „Kein Knoten bereit“** vor einem Gruppenanruf in föderierten Chats (dort entscheidet das Heim, der
  Server nennt beim Mesh-Rückfall selbst den Grund).
- **Notaus trennt sichtbar:** die Geräte des betroffenen Servers werden aus laufenden Knoten-Anrufen ausgetragen; die anderen
  sehen „wurde getrennt (Notaus …)“, das Gerät selbst beendet den Anruf mit Begründung statt mit eingefrorenem Bild.
- **Mesh-Rückfall mit richtigem Grund** (Notaus, Erlaubt-Liste, kein Knoten). Erlaubt-Liste aus verhindert die Kaskade über
  einen eigenen Knoten des anderen Servers nicht (eine zwischengespeicherte „0 Knoten“ wird vor dem Start neu erfragt).
- **Erweitern:** Warnung bei `http://`- bzw. lokaler Saga-Adresse (Dialog und Skript), Image per Digest gepinnt, wenn bekannt
  (`SAGA_HORN_IMAGE_DIGEST` oder `gjallarhorn/image.digest`); Fortschritt und Weg-Tooltip nennen den tatsächlichen Port.
- **Neue Kachel im Knoten-Anruf** bleibt bis zum ersten echten Bild dunkel mit Avatar; Namen stehen auf dunklem Grund.
- **Kaskade zu Knoten mit ACME-Zertifikat kommt zustande (kein Bild, kein Ton über Servergrenzen):** Der wählende Knoten
  bot nur TLS 1.3 an, sein Hello nannte also keine ECDHE-ECDSA-Suite; autocert auf der Gegenseite wählte deshalb das
  RSA-Zertifikat, das es nicht gab, und der Handshake hing in einer neuen ACME-Bestellung („context deadline exceeded“)
  bzw. scheiterte mit „internal error“. Beidseitig behoben: der Wählende bietet ab TLS 1.2 an und verlangt nach dem
  Handshake TLS 1.3 (klappt auch mit Knoten bis rc.184), der Annehmende gibt reinen TLS-1.3-Clients mit ECDSA-Signatur
  das ECDSA-Zertifikat. Go-Tests `kaskade_tls_test.go`.

### Chat-Stufe 3 (in Arbeit, Konzept „Krypto v3 über Handles“)
- **Testvektoren für Reaktionen und Bearbeiten:** `tests/vectors/chat_v3.json` mit Schlüsselableitung, AD und Signatur einer
  Reaktion, dem Inhalt einer Bearbeitung, Fällen, die jede Umsetzung ablehnen muss (fremder Absender, falsches `edit_of`,
  andere `chat_ref`, fremder Schlüssel, falscher Inhalt) und den Regeln für die Übernahme des Vertrauens von v1 auf Handles.
  Server-Referenz `saga/chat_v3.py`, Gegenproben `tools/chat_vectors_v3.py` (PyNaCl) und `tools/chat_vectors_v3.mjs`
  (libsodium.js mit `static/chat-crypto.js`); die Testreihe `chat_v2_vektoren` prüft sie mit.
- **Datenbank: Migration 15** – Umstellpunkt je Chat (`chat.v3_seq`), Bearbeitungen am Original (`chat_msg.edit_of`,
  `edit_seq`, `edited_at`, `edit_n`) und die Tabelle `chat_reaction`. Läuft beim Start automatisch (vorher Backup);
  2.4-Backups bleiben einspielbar, umgekehrt nicht.
- **Lokale Chats der Stufe 3 (Server-Kern, vorerst abschaltbar):** Ist die Einstellung `chat_v3` an (Standard noch aus,
  bis Apps und Web nachziehen), legt Saga neue Direkt-, Gruppen-, freie und Seiten-Chats im Format `saga-chat/v2` an,
  sobald alle Mitglieder ein Handle-Zertifikat haben – über den Weg der Chats über Servergrenzen, mit dem eigenen
  Server als Heim, auch bei abgeschalteter Föderation. In solchen Chats steht für andere Konten überall der Handle statt
  des Anmeldenamens: Mitglieder, Gegenüber, Absender, Empfänger, Gelesen, Tippen, Löschen-Hinweise. Apps 2.3/2.4
  (`X-Saga-Chat: 2`) sehen sie als `v: 2`, ältere einen Hinweis. Schlüsselwechsel melden Chat-Partnern lokal
  `chat.keys.changed`; Schlüssel eigener Konten gibt es per Handle nur für Chat-Partner; ein Stufe-3-Chat macht den
  Anmeldenamen nicht mehr als Eingabe nutzbar. Neue Testreihe `anmeldenamen_v3` (Marker-Scan über alle Antworten und
  Ereignisse). **Anrufe** in Stufe-3-Chats laufen als saga-call/v2 mit Handles (1:1 und Gruppe, `v: 2`, Gegenüber, Teilnehmerliste,
  Klingeln, Anruf-Eintrag im Chat ohne Anmeldenamen); `tests/browser_v3.py` lässt die Browser-Tests für Anrufe und Gelesen
  in Stufe 3 laufen. **Chats über Servergrenzen** zeigen lokale Mitmitglieder ebenso nur als Handle (Mitglieder, Absender,
  Gelesen, Tippen, Anrufe); 2.3 umgestellte Seiten-Chats merken sich den Umstellpunkt (`v3_seq`, Altbestand v1).
  Eine **freie Gruppe der Stufe 3** nimmt Personen anderer Server auf (`POST …/members {handle}`): sie wird ohne neue Krypto
  zu einer Gruppe über Servergrenzen (gleiche `chat_ref`, KI aus, Systemzeile).
- **Umstellung bestehender Chats auf Stufe 3 (Auftrag, stündlich):** Ist Stufe 3 an, stellt Saga lokale Chats v1 um, sobald
  alle Mitglieder ein Handle-Zertifikat haben und **alle aktiven Geräte** (letzte 30 Tage) Saga 2.5 melden – Apps 2.3/2.4
  übernehmen „Überprüft“ nicht, deshalb wartet der Auftrag auf sie. Spätestens nach einer Frist (Admin-Bereich →
  Einstellungen → Chats, Standard 90 Tage) wird trotzdem umgestellt; ältere Apps sehen dann im Chat-Namen „Sicherheitsnummer
  bitte neu prüfen“, die Systemzeile trägt `verify`. Nichts wird neu verschlüsselt: Nachrichten bis zum Umstellpunkt
  (`v3_seq`) bleiben v1 und lesbar, danach gilt das Format v2. Wer nach der Umstellung dazukommt, sieht keinen
  Anmeldenamen; `knows()` zählt nur Mitglieder von vor der Umstellung. Clients der Stufe 3 bekommen in Chats v1
  `members[].handle` (für die Vertrauens-Übernahme) und melden ihre Stufe am Gerät (`chat3`). Kontolöschung räumt
  Reaktionen und Verweise auf Bearbeitungen auf. Neue Testreihe `chat_v3_umstellung`.

### Chat-Grundlagen: Reaktionen, Bearbeiten, Sprachnachrichten (Server)
- **Vorerst abschaltbar:** hängt wie Stufe 3 an der Einstellung `chat_v3` (Standard aus). Aus: keine Fähigkeit `chat3`
  gegenüber anderen Servern, `x3_ok: false`, Reaktion/Bearbeiten 409, eingehende Reaktionen/Bearbeitungen werden ignoriert.
- **Reaktionen:** eine je Person und Nachricht, Ende-zu-Ende verschlüsselt mit einem aus dem Nachrichtenschlüssel
  abgeleiteten Schlüssel (`PUT /api/chats/{id}/messages/{mid}/reaction`, `rx` in `GET …/messages`,
  `GET /api/chats/{id}/reactions`, Live `chat.react` gebündelt). Der Server sieht wer, wann und worauf, nicht womit, und
  prüft die Signatur. Kein Push.
- **Nachricht bearbeiten:** nur eigene, bis 24 Stunden nach dem Senden, höchstens 20-mal, nicht für KI-Antworten. Kein
  Verlauf – der Server behält nur die neueste Bearbeitung und löscht ältere samt Schlüsseln; `GET …/messages` liefert sie am
  Original (`edit`, `edited_at`, `edit_n`), Live `chat.edited`, kein Push, kein Ungelesen.
- **Sprachnachrichten:** ein verschlüsselter Anhang (Ogg/Opus); der Server meldet nur die Grenzen (höchstens 15 Minuten,
  24 kbit/s) in `GET /api/chat/me` (`x3_limits`).
- **Über Servergrenzen** nur, wenn alle beteiligten Server die neue Fähigkeit `chat3` melden (Chat-Feld `x3_ok`):
  Reaktionen und Bearbeitungen laufen wie Gelesen-Bestätigungen über das Heim. Server 2.4 merken nichts davon.
  Neue Testreihen `chat_x3` und `foederation_x3` (auch gegen einen 2.4-Server).

### Chat im Web: Stufe 3, Reaktionen, Bearbeiten, Sprachnachrichten
- **Stufe 3:** Das Web meldet `X-Saga-Chat: 3` und nimmt in lokalen Chats der Stufe 3 die Wege von saga-chat/v2, ohne
  Server-Herkunft anzuzeigen. Vertrauen aus alten Chats (`trust:<benutzer>`) wird bei gleichem Identitätsschlüssel zu
  `trust2:<handle>` übernommen („Überprüft“ bleibt); die Sicherheitsnummer zeigt dann „Neue Darstellung, gleicher
  Schlüssel“. Systemzeile zur Umstellung, gerade umgestellte Chats beim Senden neu laden. Anrufe in Stufe 3 wie saga-call/v2.
- **Reaktionen:** Schnellleiste mit 👍 ❤️ 😂 😮 😢 🙏 und „+“ (lokale Emoji-Auswahl ohne CDN, zuletzt benutzte), Chips mit
  Anzahl unter der Nachricht (eigene hervorgehoben, Tippen = mitmachen bzw. zurücknehmen), live; schnelles Wechseln
  sendet nur die letzte Wahl. Prüfen und Öffnen im Chat-Worker, Signaturen über WebCrypto Ed25519 (sonst libsodium.js),
  neueste Nachrichten zuerst, sehr viele Reaktionen auf zwei Worker verteilt.
- **Bearbeiten:** im Nachrichtenmenü oder mit Pfeil hoch im leeren Feld; Leiste „Bearbeiten · Abbrechen“ (Esc), danach
  „bearbeitet“ mit Zeitpunkt, auch in Antworten und Vorschauen der neueste Text.
- **Sprachnachrichten:** Mikrofon-Knopf bei leerem Feld; Aufnahme Opus mono 24 kbit/s als Ogg (Chromium: WebCodecs und
  eigener Ogg-Muxer, Firefox: MediaRecorder Ogg, Safari: WebM in Ogg umgepackt), höchstens 15 Minuten (Hinweis ab 14:00),
  unter 1 Sekunde verworfen; Vorschau zum Anhören, Verwerfen oder Senden. Abspielen über den Service Worker wie Videos,
  Wellenform mit 64 Balken zum Springen, Tempo 1×/1,5×/2×, danach die nächste Sprachnachricht.
  Ogg-Granule nach RFC 7845 (zählt ab 0 inklusive pre-skip, Ende auf die Aufnahme abgeschnitten).
- Neue Browser-Reihen `browser_x3.js`, `browser_voice.js` und `browser_trust3.js` (Vertrauen über die Umstellung, über `browser_v3`), Messungen `tools/perf/x3_server.py`,
  `tools/perf/x3_browser.js`, `tools/perf/x3_worker.mjs`.

### Mitteilungen

- **Android ohne Verteiler-App (eigene Push-Verbindung).** UnifiedPush (ntfy, NextPush …) bleibt der Hauptweg. Ist auf
  dem Handy kein Verteiler installiert, hält die Android-App selbst eine stromsparende Verbindung zu Saga
  (WebSocket `GET /api/push/stream`, kein Google FCM). Für den Server ist das nur ein weiteres Push-Ziel (Abo-Art
  `stream`): dieselbe nach RFC 8291 verschlüsselte Nutzlast wie für Web Push/UnifiedPush, dieselbe Lebensdauer (TTL) und
  Ersetzung (Topic); was ankommt, während das Handy nicht verbunden ist, wird abgelegt und beim nächsten Verbinden
  zugestellt (bis zur Bestätigung durch die App). Der Server pingt nie selbst – die App wählt den größten Abstand, den
  Netz und Proxy zulassen (lernend, Start bei 9 Minuten, bis 28 Minuten; für früh trennende Netze/Proxys
  auch kürzer). Hat ein Gerät später ein UnifiedPush-Abo, bekommt seine
  eigene Verbindung nichts mehr (Umstieg ohne doppelte Mitteilungen).
- **Sparsam auf dem Server:** reines ASGI vor allen Middlewares, keine Zeitschleifen, keine Warteschlangen im Speicher.
  Gemessen (`tools/perf/push_stream.py`, Zuwachs zwischen 500 und 2500 ruhenden Verbindungen): Python ≈ 23 KB je
  Verbindung; `saga-media` reicht die Verbindung über einen schlanken Tunnel durch (≈ 8 KB je Verbindung statt ≈ 84 KB
  mit dem allgemeinen Proxy). Leerlauf-CPU unverändert (keine Arbeit je ruhender Verbindung), ≈ 0,1 s CPU je 1000
  Lebenszeichen.
- **Admin:** neuer Schalter „Eigene Verbindung der Android-App (ohne Verteiler)“ unter Mitteilungen (Standard an), mit
  Zahl der verbundenen Geräte. Hinter nginx braucht `/api/push/stream` die WebSocket-Köpfe und ein langes
  `proxy_read_timeout` (Anleitung, Abschnitt Reverse Proxy).

### Behoben (Testrunde Web 2.5)
- **Kleinigkeiten aus der Testrunde Web (niedrig):** Admin „Anrufe“: „Erweitern“ erst mit Gjallarhorn an (Nr. 002),
  Mesh-Grenzen unter eigener Überschrift „Gruppenanrufe ohne Knoten (Mesh)“ (Nr. 002), nach dem Einschalten lädt die
  Knotentabelle nach, sobald der eingebaute Knoten da ist, Kontrollkästchen gleich groß (Nr. 003), „mit 1 verbundenen
  Server“ und einheitlich „Fähigkeiten jetzt abgleichen“ (Nr. 005), Föderation: Kontingent-Felder mit dem Standard als
  Platzhalter und ohne gequetschte Beschriftung (Nr. 006), Knotenname ohne einsamen Punkt ohne DNS-Zone (Nr. 008),
  Texte mit dem tatsächlichen Port statt fest 443 (Nr. 013/069), „Port prüfen“ springt nicht und meldet „Geprüft ✓“
  samt Zeitpunkt (Nr. 014), Netzfehler in Worten statt „ConnectError“ (Nr. 018). Anrufe: Hinweise (z. B. „… hat dich
  stummgeschaltet“) liegen jetzt über dem Anruffenster (Nr. 074), „Wirklich entfernen?“ 8 s (Nr. 076), Runensiegel und
  Teilnehmerliste schließen mit Esc und nie übereinander (Nr. 071), Kopf zeigt den Chatnamen auch bei anderem offenem
  Chat (Nr. 106), kein minutenlanges „neuer Versuch“ bei Notaus/erschöpftem Kontingent des anderen Servers (Nr. 119).
  Chat: „… tippt“ verschwindet mit der Nachricht (Nr. 103). Seiten: Datumszellen im Format der Oberfläche (Nr. 150),
  Esc nimmt eine gerade angelegte leere Zeile wieder weg, „+ Neu“ legt keine zweite leere an (Nr. 148), Fokus im Titel
  nach eingebauter Vorlage (Nr. 134/139). Aufgaben: Tipp zum Fälligkeitsdatum bei „… morgen“ (Nr. 160).
- **1:1-Anruf klingelte manchmal nicht** (Nr. 173, schon in 2.4): Kam ein Anruf in der Lücke zwischen dem Laden der Seite
  und dem Aufbau des Live-Kanals (der startet erst ≈2 s nach dem Laden), ging das Ereignis verloren – der Anrufer sah
  „Klingelt …“, beim Gegenüber blieb es still. Der Browser gleicht laufende Anrufe jetzt bei jedem `hello` des Live-Kanals ab
  (neues internes Ereignis `live.hello`) und nimmt dabei auch ein Klingeln weg, dessen Ende in dieser Lücke lag.
  Regressionstest `tests/browser_klingeln.js` (verzögert den Live-Kanal gezielt, läuft in `browser_v3` in Stufe 3).
- **„✓ überprüft“ bleibt nach der Wiederherstellung** (Nr. 063): Der Browser sichert seinen Vertrauens-Stand (wer als
  überprüft markiert ist, gemerkte Identitätsschlüssel) verschlüsselt auf dem Server (`GET`/`PUT /api/chat/trust`, Schlüssel
  aus dem Backup-Schlüssel – der Server kann nichts lesen und kein „überprüft“ unterschieben). Ein neuer Browser holt ihn
  nach Wiederherstellungsschlüssel oder Kopplung vor dem ersten Laden; eigene Geräte gleichen ihn nebenher ab. Neu
  beginnen verwirft ihn. `docs/APP-API.md` (Chat-Stufe 3), Tests in `chat` und `browser_trust3.js`.
- **✓✓ bleibt nach der Umstellung auf Stufe 3** (Nr. 054): Alte, schon gelesene Nachrichten (vor `v3_seq`, ohne `fseq`)
  zeigen wieder „gelesen“ – aus der noch gespeicherten Bestätigung im alten Format (geprüft mit dem gemerkten Benutzernamen
  zum Handle) oder, sobald die Person nach der Umstellung etwas bestätigt hat. Test in `browser_trust3.js`.
- **Anrufdauer** (Nr. 075/089): Die Anzeige läuft im Sekundentakt aus Zeitstempeln (bisher nur im Takt der Statistik,
  unter Last seltener) und zählt für alle ab dem Beginn des Gesprächs laut Server (`answered`, umgerechnet über die neue
  Server-Uhr `now` im Anruf-Objekt) – wer später beitritt, sieht dieselbe Dauer wie der Chat-Eintrag. Der Chat-Eintrag
  selbst rechnet weiter ab dem Gesprächsbeginn (zweite Person), nicht ab dem Klingeln: im Testfall 4:42 bei 16 s Klingeln
  und Ende um 09:21:41 – korrekt.
- **Admin → Allgemein → Chats: Schalter „Chat-Stufe 3“** (Nr. 007) mit Erklärung (5 Sprachen) direkt über der Frist
  `chat_v3_days` – bisher nur über die Datenbank einzuschalten.
- **Admin → Anrufe → Grenzen** (Nr. 020): Werte, die der Server korrigiert, meldet er jetzt („Video je Anruf: auf 25
  begrenzt (erlaubt 2–25)“, „Teilnehmende: 0 geht nicht – es gilt der Standard 10“) statt nur „Gespeichert.“.
- **Admin-Kopfleiste** bei mittleren Breiten (721–1600 px): Titel und Knöpfe in einer Zeile, die Reiter darunter in einer
  waagrecht scrollbaren Zeile (wie am Handy) statt in zwei bis drei umgebrochenen Zeilen; der aktive Reiter steht mittig.
- **Emoji-Leiste** (Nr. 034): keine leere Trennlinie mehr unter der Schnellleiste.
- **Kleinigkeiten im Chat:** Bearbeiten mit leerem Text sagt jetzt, dass das nicht geht (und wie man löscht), statt still
  abzubrechen (Nr. 044); Tempo der Sprachnachricht in der Schreibweise der Sprache („1,5×“, Nr. 049); im Kopf von Gruppen
  steht „du“ zuerst (Nr. 058); die Eingabe des Wiederherstellungsschlüssels nennt das Format (Nr. 061); die Zeit in der
  Chatliste („vor 12 Sekunden“) läuft mit (Nr. 032).

### Neu (Vorbereitung 2.5, Gjallarhorn)
- **Horn-Probe** (`gjallarhorn/`, Paket P0): Prototyp des Gjallarhorn-Knotens als eigenes Go-Programm (Pion, nur
  MIT/BSD/Apache-Abhängigkeiten). `gjallarhorn probe` öffnet einen Port für HTTPS-Messseite, TURN-TLS (nur zum Knoten
  selbst) und ICE-TCP, optional UDP mit Weiche nach RFC 9443. Die Messseite simuliert ohne Kamera einen Anruf mit
  12 Kameras bzw. 25 Personen nur mit Ton und misst je Weg RTT, Ton-Verdeckung, Einfrieren und Datenraten.
  `gjallarhorn bench` misst die Knotenlast mit lokalen Bots, `gjallarhorn report` erstellt die Go/No-Go-Tabelle.
  Zertifikat aus Dateien (mit Neuladen), selbst signiert für Tests oder per TLS-ALPN-01; PROXY-Protokoll v2 (`0`, `1`,
  `auto`). Anleitung: `gjallarhorn/PROBE.md`. Saga selbst ist davon noch nicht berührt.
- **Gjallarhorn-Knoten, Weichen (P1):**
  - PROXY-Protokoll zusätzlich in v1 (Modi `0`, `1`, `auto` bleiben).
  - Begrenzung offener Handshakes und kurze Fristen.
  - 443/UDP beantwortet einfache STUN-Bindings selbst (Erreichbarkeitsprüfung); dazu ein UDP-Selbsttest beim Start.
  - Eigener ICE-TCP-Mux ohne Allokation je Paket.
  - „Nachläufer“ gegen lange TCP-Staus auf verlustbehafteten Wegen.
  - Das Zertifikat wird nur noch bei geänderten Dateien neu geladen und gemeldet (vorher alle 30 s).
- **Gjallarhorn-Knoten, Weiterleiter (P2):** `gjallarhorn node` mit echtem SFU (`internal/sfu`).
  - Räume, Beine mit Rollen: Ton- und Bild-Leitung auf TCP, BUNDLE auf UDP.
  - Top-3-Ton per audio-level, Hauptsprecher mit Hysterese, Last-N (Desktop 9, Handy 4).
  - Schichtwahl je Empfänger: UDP 3 Schichten, TCP 2. Kacheln auf TCP mit 180p und höchstens 10 Bildern/s.
  - Vorrang-Warteschlange mit Verwerfen ab 150 ms.
  - NACK/RTX und GCC nur auf UDP.
  - Interne Go-API für die Saga-Steuerung (P3) mit Token-Prüfschnittstelle.
  - `bench --sfu` misst den echten Weiterleiter. Dazu kommen ein Browser-Test (4 Chromium über ICE-TCP und TURN-TLS)
    und ein Einfrier-Regressionstest (80 ms RTT, 1,5 % Verlust).
  - Bei vollen Ton- bzw. Kachelplätzen verdrängt eine neue Sprecherin den stillsten Platzhalter (vorher kam sie nie dran).
  - Beschreibung: `gjallarhorn/NODE.md`. Saga-Steuerung: P3 (unten).
- **Gjallarhorn P4 – Frame-E2E** (Grundlage für große Gruppenanrufe über Knoten, Feature-Flag `calls.horn`, Standard
  aus): Format `saga-horn/v1` (`docs/HORN-E2E.md`) – AES-128-GCM je codiertem Rahmen im FrameCryptor-Format, ein
  Schlüssel je sendendem Gerät, Ratsche beim Beitritt, neuer Schlüssel beim Verlassen, Wiederholungsschutz,
  Runensiegel. Web-Worker `static/frame-e2e.js` (`RTCRtpScriptTransform`, Rückfall `createEncodedStreams`, keine
  CSP-Lockerung). Die Schlüssel laufen als `fkey`/`fkey-ack` versiegelt im vorhandenen Signalweg, auch über
  Servergrenzen (Fähigkeit `horn` in `features` und `CAPS2`); der Server sieht sie nicht. Testvektoren
  `tests/vectors/horn_e2e.json` mit Gegenproben in Python, Node und im Browser für die Apps.
- **Gjallarhorn P3 – Saga-Steuerung** (Feature-Flag `calls.horn`, Standard aus; Vertrag `docs/APP-API.md`, Abschnitt
  „Anrufe über Gjallarhorn-Knoten“):
  - **Eingebauter Knoten:** saga-media startet `gjallarhorn node` als zweiten Kindprozess auf `HORN_PORT` (Standard
    8443), nur solange das Flag an ist. Steuerung über localhost (`/api/horn/ctl`, Protokoll `horn-ctl/1` mit Challenge,
    Folgenummern und Lastmeldung alle 5 s). Das Image enthält das statische Binär (amd64/arm64, +13 MB).
  - **Medien-Token:** Saga signiert mit einem eigenen Ed25519-Schlüssel (`horn_sign`, verschlüsselt in den
    Einstellungen). Token gelten 60 s, je Knoten und Bein, einmal, mit zufälligen Kennungen statt Konto- oder
    Gerätenamen. Der Knoten prüft lokal.
  - **Gruppenanrufe über den Knoten:** `topo=horn` für Gruppen über der Mesh-Grenze, wenn ein Knoten bereit ist; sonst
    Mesh wie 2.4. Beitritt ohne Mesh-Angebote, Kandidaten mit Token im `join`, frische Token über
    `POST /api/calls/{id}/horn`. Grenzen 12 Video / 50 Ton über TCP, 25 / 100 mit UDP.
  - **Web (Minimum für den Nachweis):** `static/calls.js` baut Ton- und Bild-Leitung zum Knoten auf (ICE-TCP, sonst
    TURN-TLS), verschlüsselt jeden Rahmen mit `saga-horn/v1` und zeigt Kacheln. Die volle Oberfläche folgt mit P5.
  - Datenbank: Tabellen `horn_node`, `horn_pair`, Migration 16 (`chat_call_leg.node`).
- **Gjallarhorn P6–P8 – weitere Knoten, DNS, Admin-Seite „Anrufe“** (Konzept v2 §2.2–2.9, §4.1):
  - **Erweitern:** Admin → Anrufe → „Erweitern“ erzeugt einen einmaligen Kopplungs-Code (32 Byte, 30 min, nur als
    SHA-256 gespeichert, an Name und Saga-Adresse gebunden) und ein vollständig sichtbares Deploy-Skript: Docker Compose
    (Image `ghcr.io/yggdrasil-sh/gjallarhorn:<Version>`, per Digest gepinnt mit `SAGA_HORN_IMAGE_DIGEST`) oder systemd
    unter Debian ohne Docker (Binär aus dem Release, Signatur per openssl geprüft). Der Knoten koppelt sich über
    `GET /api/horn/whoami` und `POST /api/horn/pair`; Saga prüft die Erreichbarkeit zurück (443/TCP je IPv4/IPv6 mit
    signiertem Echo, 443/UDP per STUN). Live-Fortschritt im Dialog bis „Fertig“.
  - **Steuerkanal für gekoppelte Knoten:** nur mit dem registrierten Knotenschlüssel, gesperrte Schlüssel 4410, saga_pub
    beim Knoten angeheftet. Lastmeldung mit Upload/Download, Leeren (Umzugsereignis `call.horn_move` an die Geräte),
    Zielversion = Saga-Version.
  - **Selbst-Update ohne Docker-Socket:** Wächter `gjallarhorn watch` (PID 1 im Knoten-Image bzw. systemd-Dienst) lädt
    das signierte Binär (Ed25519, fester Release-Schlüssel `gjallarhorn/release.pub`), leert den Knoten und startet um
    (allein: erst in einer Zeit ohne Anrufe). **Noch ohne Release-Schlüssel – Updates sind aus, bis er gesetzt ist.**
  - **Entfernen:** Schlüssel sperren, signiertes `remove`, Anrufe ziehen um, DNS-Einträge aufräumen.
  - **Cloudflare-DNS (P7):** Token nur „DNS bearbeiten“ für eine Zone, beim Speichern geprüft (verify, Zone, Probe-Eintrag),
    verschlüsselt gespeichert, maskiert angezeigt. A/AAAA mit grauer Wolke, TTL 120, Kommentar `saga-horn:<id>`,
    nachgeführt bei neuer Adresse. Zertifikate per ACME DNS-01 über Saga (TXT nur für den eigenen Namen, der Token
    verlässt Saga nie), ohne Token per TLS-ALPN-01.
  - **Admin-Seite „Anrufe“ (P8):** Knotentabelle (Status, Weg, Auslastung, Teilnehmende, Version, Teilen, Aktionen),
    Port-Hinweis je Knoten mit Live-Prüfung und Firewall-Beispielen, DNS, Grenzen und Kontingent je verbundenem Server,
    Schalter „Eingebauten Knoten für Anrufe nutzen“ (aus: nur externe Knoten, sonst Mesh), Knopf „Fähigkeiten jetzt
    abgleichen“. Die STUN/TURN-Felder sind von „Allgemein“ in den Abschnitt „1:1-Anrufe (TURN, optional)“ umgezogen.
  - Datenbank: Migration 17 (Kopplung, Port-Prüfung, Zertifikats-/Update-Status), Tabellen `horn_ban`, `horn_log`,
    `horn_share`.

- **Gjallarhorn P9 – Kaskade „Bifröst“ zwischen Knoten** (Flag `calls.horn`, Standard aus; `gjallarhorn/NODE.md`,
  „Kaskade“):
  - Sind Teilnehmende eines Anrufs auf mehreren Knoten, verbindet Saga die Knoten sternförmig (Mittelpunkt = Knoten mit
    den meisten Endpunkten) über **TLS auf 443/TCP**. Beide Knoten prüfen ein von Saga signiertes Kaskaden-Token
    (Anruf, beide Knoten, 60 s, einmalig); die Knotenschlüssel unterschreiben die TLS-Kanalbindung.
  - Ton: je Richtung die lautesten drei; Bild nur auf Nachfrage (Last-N, Sprecher, Schichtwahl der Gegenseite),
    Schlüsselbild-Anforderungen über die Brücke. Pakete bleiben unverändert – Frame-E2E durchgehend, die Brücke sieht
    nur Chiffrat. Über 150 ms Stau verwirft die Brücke Bild bis zum nächsten Schlüsselbild, Ton nie.
  - Kandidaten nennen jetzt auch andere bereite Knoten; der Bonus „Anruf schon hier“ hält die meisten Anrufe auf einem
    Knoten, „anderer Knoten besser“ (Hysterese) wechselt nur bei deutlichem Vorteil.
  - Admin → Anrufe zeigt „Kaskaden: n“ je Knoten. `gjallarhorn bench --sfu --cascade` misst zwei Knoten mit Brücke.
  - **playout-delay auf TCP/TLS:** Der Knoten setzt für Bild die RTP-Kopferweiterung playout-delay (150–400 ms) auf
    Schlüsselbildern – Gegenmaßnahme gegen Einfrieren auch für Apps, die `jitterBufferTarget` nicht setzen können
    (in Chromium nachgewiesen: Jitter-Puffer-Ziel 11 → 138 ms). Nicht auf UDP. `HORN_PLAYOUT_DELAY` (`0` = aus).
- **Gjallarhorn P10 – Gruppenanrufe über Knoten mit anderen Saga-Servern** (Cap `horn`; Vertrag
  `docs/APP-API-FED.md` §7.4; Anleitung `docs/FELDTEST-GJALLARHORN.md`):
  - Das Heim des Anrufs koordiniert. **Teilen an** (je Knoten, Standard aus): Personen verbundener Server verbinden sich
    direkt mit dem Knoten, mit Token des Heims und **Kontingent je Server** (Standard 10 Teilnehmende / 20 Mbit/s je
    Richtung, vom Knoten durchgesetzt). **Teilen aus:** sie kommen über ihren eigenen Knoten (Kaskade). Ohne beides:
    Mesh wie 2.4 mit klarer Meldung.
  - Admin → Föderation je Server: Teilen erlaubt (Erlaubt-Liste), Teilnehmende, Mbit/s, **Notaus** (trennt sofort alle
    Teilnehmenden und Kaskaden des Servers), Hinweis Auftragsverarbeitung. Geteilte Knoten nehmen die Seiten des
    anderen Servers an (CORS); seine Seiten erlauben die Knotenadresse (per `hello`).
  - Server ohne `horn` (2.3/2.4) bleiben still im Mesh. Der Knopf „Fähigkeiten jetzt abgleichen“ macht `horn` sofort
    bekannt.
  - Web-Client: Geräte melden ihre Kennungen an den Knoten im versiegelten Zustand (`state.hp`) – Teilnehmende anderer
    Knoten und Server werden so ohne Serverhilfe zugeordnet.
  - Tests: `tests/foederation_horn.py` (zwei Server mit Knoten: Kaskade, Teilen, Kontingent, Erlaubt-Liste, Notaus,
    Mesh-Rückfall, Server B auf 2.4), Browser `tests/browser_fed_horn.py` (3 + 3 Personen, Kaskade und Teilen).

- **Gjallarhorn P5 – Web-Client für Gruppenanrufe über Knoten** (Flag `calls.horn`, Standard aus; Vertrag
  `docs/APP-API.md`, Abschnitt „Anrufe über Gjallarhorn-Knoten“):
  - **Knotenwahl beim Beitritt:** Das Gerät misst alle Kandidaten parallel (TLS-Aufbau, 5 WSS-Pings, bei `udp_ok` ein
    STUN-Binding; zusammen höchstens 800 ms) und wählt nach Punktzahl mit Bonus „Anruf schon hier“
    (`static/horn.js`). Ist ein Knoten nicht erreichbar, erscheint eine klare Meldung und der nächste Kandidat folgt;
    ohne Knoten neue Versuche mit Backoff.
  - **Live-Umschalten (make-before-break):** Verbindung weg oder Knoten wird geleert → sofort auf den nächsten
    Kandidaten; ein besserer Knoten nur mit Hysterese (≥ 25 % und ≥ 30 ms für 20 s, 60 s Verweildauer, höchstens
    3 Wechsel in 10 min). Frame-Schlüssel bleiben gleich, der Ton spielt über das alte Bein weiter, bis das neue liefert.
    UDP-Weg, wenn der Knoten UDP meldet; bei Verlust über 20 % zurück auf TCP am selben Knoten.
  - **Ereigniskanal am Knoten** (`/api/sfu/leg/{id}/events`): Teilnehmende mit CSRC sofort beim Beitritt (vor dem
    ersten Rahmen, statt Abfrage alle 1,5 s), Belegung der Plätze, Leeren, beendete Beine, Ping. Leeren per
    SIGUSR1/SIGUSR2 oder per Steuerbefehl aus dem Admin-Bereich (P6). Bildschirm-Spur über `screen_mid`.
  - **Oberfläche:** Kachelansicht bis 25 mit Last-N (Desktop 9 bewegt, Handy 4, die übrigen als Standbild mit
    Sprechring), Sprecheransicht, Bildschirm teilen über den Knoten, Weg „UDP/TCP/TLS“ mit Qualitätspunkt,
    Runensiegel mit Erklärung, Teilnehmerliste, Bild-im-Bild wie in 2.4. Vor dem Start ohne bereiten Knoten ein Hinweis
    auf die Mesh-Grenze.
  - **Gastgeber:** `POST /api/calls/{id}/moderate` (stummschalten, entfernen; nur mit Flag `calls.horn`). Entfernte Personen kommen erst nach
    einer neuen Einladung wieder hinein.
  - **Server:** Knotenwahl in `saga/horn_web.py` (fällt der Knoten des Anrufs aus, gehen alle auf den besten
    bereiten); `avoid` in `POST /api/calls/{id}/horn`; Teilnehmerliste mit `hpn` (Kennung je Knoten);
    `config.horn_ready`; Anruf-Objekt `host`.
  - Behoben: Ein Knoten, der sich geleert hatte, kam im Register nicht mehr auf „bereit“ zurück; ein Knoten legte den
    Raum für ein gültiges Token nicht selbst an.

## [2.4.0] – 2026-10-20

Saga 2.4 bringt Videos in den Chat und macht Anrufe erwachsen: Gruppenanrufe, Bildschirm teilen mit Kamera daneben,
Bild-im-Bild und einen laufenden Anruf auf ein anderes Gerät übergeben. Chat-Anhänge und Videos liefert der neue
Medienpfad **saga-media** aus, ohne Python zu belasten; Gelesen-Haken und Online-Status kommen dazu. Nach einer
Testrunde ist Saga außerdem strenger beim Schutz: Fehlversuche bremsen statt Konten zu sperren, Anmeldenamen bleiben
privat, zweite Faktoren ändern sich nur mit Bestätigung, Gravatar gibt es nur mit Einwilligung.
Gleichzeitig erscheinen die [Saga-Apps 2.4](https://github.com/yggdrasil-sh/saga-apps/releases) mit Videos,
Gruppenanrufen, weiterem Gerät im Anruf und Gelesen-Haken. Die Schnittstelle wurde nur erweitert: Apps und Server mit
2.1/2.3 laufen weiter (`MIN_APP` unverändert), neue Funktionen werden per Fähigkeit ausgehandelt und sonst ausgeblendet.
Datenbank: Migrationen 10 (Anrufe), 11 (Videos/Dateien), 12 (Anruf als Raum), 13 (Gelesen/Online) und 14 (Testrunde)
laufen beim Start automatisch; Backups von 2.3 bleiben einspielbar.

### Höhepunkte

- **Videos im Chat.** Poster mit Dauer, sofort abspielen, spulen ohne Komplett-Download, fortsetzbarer Upload bis
  `VIDEO_MAX_MB` (Standard 500 MB) – Ende-zu-Ende-verschlüsselt in Blöcken, auch über Servergrenzen. Gemessen: 1 GB
  hochladen kostet Python 0,06 % eines Kerns und +0 MB (2.3.0 mit 10-MB-Anhängen: 19,8 %, +20 MB), Range-TTFB 1 MiB
  p95 0,8 ms, ein Chat mit 1.000 Video-Nachrichten lädt eine Seite in p95 15,8 ms.
- **Gruppenanrufe und weiteres Gerät.** Gruppenanrufe in Gruppen-, freien und Seiten-Chats (Mesh mit bis zu 4 Geräten
  mit Video bzw. 6 nur mit Ton), lokal und über Servergrenzen; ein laufender Anruf lässt sich ohne Abbruch auf ein
  anderes eigenes Gerät übernehmen oder um ein Begleitgerät ergänzen. 4er-Mesh lokal aufgebaut in 1,1–1,8 s,
  Python-CPU-Spitze ≤ 19 %; über drei Server 3,1 s.
- **Bildschirm, Bild-im-Bild, stabile Verbindung.** Bildschirm als eigene Videospur mit Kamera daneben, Bild-im-Bild im
  Web, Neuverbindung bei Netzwechsel statt Auflegen, Bitrate je Verbindungsweg. Zeigt das Gegenüber das Bild nur klein,
  sinkt die gesendete Bitrate von 1,5 auf 0,29 Mbit/s.
- **Medienpfad saga-media.** Ein kleiner Go-Dienst im Container liefert Chat-Anhänge direkt von der Platte. Gemessen
  (2 Kerne, Median aus drei Läufen): 20 × 10 MB parallel 0,22 statt 0,67 s, Python-CPU dabei 0 statt 0,64 s;
  Range-TTFB 1 MiB p95 1,6 statt 8,8 ms.
- **Gelesen und online.** Haken „wie WhatsApp“, „Gelesen von“ in Gruppen und Online-Status – Ende-zu-Ende-signiert,
  getrennt abschaltbar. 50er-Gruppe mit 49 Lesenden alle 2 s: `/read` mit Bestätigung p95 21–33 ms.
- **Mehr Schutz.** Fehlversuche bremsen nur die angreifende Adresse, Anmeldenamen bleiben privat (Handles), zweiter
  Faktor nur mit Bestätigung, Gravatar nur mit Einwilligung.

### Für alle

#### Videos im Chat

- **Videos mit Poster, Dauer und Streaming.** Im Verlauf erscheint ein Poster mit Dauer (erzeugt das sendende Gerät,
  ≤ 30 KB); Antippen spielt sofort ab, Spulen lädt nur die nötigen Bereiche. Im Web entschlüsselt der Service Worker
  (`static/sw.js`) die Range-Anfragen des Players blockweise – kein Komplett-Download, Schlüssel nur im Speicher.
  Herunterladen als entschlüsselte Datei, als Strom. „Optimiert 720p“ im Web, wo der Browser MP4 aufnehmen kann (vom
  Handy Standard), sonst Original mit Hinweis. In der Chatliste nur Poster, kein Player.
- **Fortsetzbarer Upload:** Bricht ein Upload ab, geht er ab der Abbruchstelle weiter. Höchstens 2 Uploads gleichzeitig,
  offene verfallen nach 24 h; laufende Uploads zählen beim Speicher mit.
- **Über Servergrenzen:** Große Videos holt der eigene Server nur bereichsweise beim Server des Absenders. Mit Servern auf
  Saga 2.3 gehen nur Anhänge bis `ATTACH_MAX_MB` (Hinweis statt verlorener Nachricht). Ältere Apps zeigen große Videos
  als Anhang („Mit Saga 2.4 öffnen“).
- **Videos, die der Browser nicht kann:** Statt eines stummen Players bei 0:00 erscheint „Kann im Browser nicht abgespielt
  werden – herunterladen“, im Verlauf ein Platzhalter mit Dateiname statt einer leeren Fläche (das Vorschaubild fehlt, weil
  das sendende Gerät das Video nicht dekodieren konnte). „Auf 720p verkleinern“ bietet Saga nur an, wenn dieser Browser
  das Video dekodieren und als MP4 aufnehmen kann, sonst steht ehrlich „Original“ da.

#### Anrufe

- **Stabile Verbindung:** Anrufe können während des Gesprächs neu ausgehandelt werden („Perfect Negotiation“). Bricht die
  Verbindung ab oder wechselt das Netz (WLAN ↔ Mobilfunk), baut Saga sie per ICE-Restart neu auf, statt aufzulegen
  (bis zu 3 Versuche, 20 s Frist). Mit Gegenstellen auf 2.1/2.3 läuft alles wie bisher.
- **Bitrate je Verbindungsweg:** Kamera, Bildschirm und Ton passen sich an, je nachdem ob die Verbindung direkt, über
  TURN per UDP oder über TURN per TCP/TLS (Port 443) läuft. Zeigt das Gegenüber das Bild nur klein (Bild-im-Bild, Tab im
  Hintergrund), sendet Saga nur noch ≤ 300 kbit/s (gemessen 1,5 Mbit/s → 0,29 Mbit/s).
- **Bild-im-Bild im Web:** Knopf im Anruffenster (Chrome/Edge: eigenes kleines Fenster mit Stumm, Zurück und Auflegen;
  sonst Video-Bild-im-Bild). Ohne Browser-Unterstützung (z. B. Firefox) erscheint der Knopf nicht.
- **Bildschirm als eigene Videospur:** Zwischen 2.4-Geräten läuft der geteilte Bildschirm über eine zweite Videospur
  (Neuverhandlung), die Kamera läuft daneben gedrosselt weiter. Das Gegenüber sieht den Bildschirm groß und die Kamera
  klein und kann die Ansicht tauschen. Gegenstellen auf 2.1/2.3 (und ohne `screen2`) bekommen wie bisher den Bildschirm
  statt der Kamera.
- **Systemton:** Wo der Browser ihn liefert (Chrome/Edge: Ton des Tabs, unter Windows/ChromeOS auch der ganze Systemton),
  wird er in die Tonspur gemischt.
- **Datenschutz beim Teilen:** Vor dem ersten Teilen ein Hinweis, dass auch Benachrichtigungen und andere Fenster
  sichtbar sind (abschaltbar je Gerät). Während des Teilens eine rote Leiste „Du teilst deinen Bildschirm“ mit „Beenden“,
  beim Gegenüber „… teilt den Bildschirm“.
- **Bitrate beim Teilen:** Bildschirm je Verbindungsweg 2,5 / 1,8 / 1,2 Mbit/s, höchstens 15 fps (über TURN per TCP
  8 fps), Auflösung bleibt erhalten („maintain-resolution“, Text bleibt lesbar). Die Kamera daneben sendet ≤ 300 kbit/s,
  über TURN per TCP pausiert sie.
- **Weiteres Gerät:** Läuft ein Anruf auf einem Gerät, zeigen die anderen eigenen Geräte „Anruf läuft auf …“ mit
  **Hinzufügen** (Begleitgerät: ohne Mikrofon und Ton, z. B. zum Bildschirmteilen vom Laptop) und **Hierher übernehmen**
  (eigener Knopf, ohne Abbruch: das neue Gerät verbindet sich, übernimmt Ton und Mikrofon, das alte geht; klappt es nicht
  in 15 s, bleibt das alte). Auch über Servergrenzen.
- **Gruppenanrufe:** In Gruppen-, freien und Seiten-Chats, lokal und über Servergrenzen. Klingelt bei allen Mitgliedern
  mit Saga 2.4 (in Chats mit mehr als 8 Mitgliedern nur still), jederzeit beitreten und verlassen; der Anruf läuft,
  solange mindestens zwei dabei sind. Mesh mit höchstens **4 Geräten mit Video bzw. 6 nur mit Ton** (eigene
  Zusatzgeräte zählen mit, der Admin kann nur senken). Kachelansicht, Sprecher hervorgehoben, Bitrate je Strom ab drei
  Geräten (600/500/350 kbit/s je Weg), Bildschirm teilen in der Gruppe, Chat-Eintrag mit Teilnehmerzahl, verpasst für
  Eingeladene.
- **Ende-zu-Ende:** je Gerätepaar eine eigene, DTLS-SRTP-verschlüsselte Verbindung; Signale je Zielgerät versiegelt und
  signiert. Jedes neue Gerät wird gegen die signierte Geräteliste seiner Person geprüft (unbekannte werden abgelehnt) und
  mit Namen angezeigt. Der Server sieht keine SDP, Medien laufen nie durch Saga.
- **Kompatibilität:** Der Gruppenanruf-Knopf erscheint nur, wenn alle beteiligten Server die neue Fähigkeit `calls3`
  melden; Geräte ohne `multi` (2.1/2.3, E0) werden nicht eingeladen und sehen „braucht Saga 2.4“. 2.3-Apps und -Server
  bleiben bei 1:1.
- **Nach der Testrunde:** Nach „Hierher übernehmen“ hat die Kamera den Zustand des abgebenden Geräts; die Angerufene sieht
  ihr Eigenbild sofort; ein neuer Tab zum Annehmen fragt den Schlüsselzustand einmal nach, bevor er „Chats einrichten“
  zeigt (dort angelegte Schlüssel überschrieben nie eine bestehende Identität, der Server lehnt das ab).
- **Mehrere Geräte im Anruf:** Die Kopplungsanfrage eines neuen Geräts erscheint über dem Vollbild-Anruf und schließt
  sich, wenn ein anderes Gerät sie erledigt hat. Behoben: „Hinzufügen“ hing bei „Verbinde …“ und „Hierher übernehmen“
  scheiterte, wenn das Gerät erst während des Anrufs gekoppelt wurde – die Gegenstelle kannte seine Schlüssel noch nicht
  und holt sie jetzt einmal frisch (neue Reihe `browser_geraete.js`: alle Geräte in einem Browser wie bei der Testrunde).
- **Gruppenanruf:** „Klingelt bei den anderen …“ bzw. „Verbinde …“ verschwinden, sobald Medien fließen; den Zustand je
  Verbindung zeigen die Kacheln.

#### Gelesen-Bestätigungen und Online-Status

- **Gelesen-Haken „wie WhatsApp“:** Eigene Nachrichten zeigen ⏳ wird zugestellt → ✓ zugestellt (beim Server bzw. Heim)
  → ✓✓ gelesen. In Gruppen zählt der Haken mit, ein Klick zeigt **„Gelesen von“** mit Namen und Zeit.
- **Online-Status:** Im Kopf eines Direkt-Chats „online“ bzw. „zuletzt online vor …“ (auf 5 Minuten gerundet), in der
  Chatliste ein grüner Ring. Nur für Personen, mit denen man einen angenommenen Chat hat; abgeleitet aus der
  Live-Verbindung (offline 30 s nach der letzten, `CHAT_OFFLINE_GRACE`). Kein Verlauf, nichts davon im Admin-Bereich.
- **Datenschutz:** Beides ist standardmäßig an und unter „Chats & Geräte“ → Datenschutz getrennt abschaltbar
  („Gelesen-Bestätigungen senden“, „Online-Status zeigen“) – gegenseitig: Wer etwas abschaltet, sieht es bei anderen
  auch nicht. Abschalten zieht schon gesendete Bestätigungen zurück, auch auf anderen Servern.
- **Ende-zu-Ende:** Eine Bestätigung („gelesen bis Nachricht X“) wird vom Gerät signiert und je Mitglied für dessen
  Backup-Schlüssel versiegelt (`saga-chat/v1|v2 receipt`, Testvektoren `tests/vectors/receipts.json`). Der Server
  speichert nur die neueste je Person, sieht nur, *dass* es eine gibt, und kann kein „gelesen“ erfinden. Der Lese-Zeiger
  für den Ungelesen-Zähler bleibt wie bisher auf dem eigenen Server.
- **Über Servergrenzen:** neue Fähigkeiten `receipts` und `online` (Protokoll 2). Bestätigungen gehen versiegelt über
  das Heim des Chats (in der Reihenfolge der Nachrichten), der Online-Status als kurzes Abo (90 s) beim Server der
  Person. Mit 2.3-Servern wird nichts davon gesendet. Ersetzt die frühere Regel „Gelesen bleibt lokal“.

#### Privatsphäre und Anmeldung

- **Anmeldenamen bleiben privat:** Andere Konten sehen nie den Anmeldenamen – Personensuche (Teilen, Chats), Freigaben,
  „Mit mir geteilt“, Kommentare, Benachrichtigungen, Anwesenheit, Versionen und Seitensuche liefern Anzeigename,
  öffentlichen Namen oder einen pseudonymen Handle (`~` + 16 Zeichen). Freigeben, Chat beginnen und Mitglied hinzufügen
  nehmen den Handle oder den Benutzernamen. Mitglieder eines gemeinsamen Chats/Anrufs bekommen den
  Anmeldenamen technisch weiter (Schlüssel und Signaturen von Chats v1 hängen daran), die Weboberfläche zeigt ihn nicht.
- **Gleichnamige Personen unterscheidbar:** Personensuche (Teilen, Chats) und Chat-Mitglieder liefern `sub` – den
  öffentlichen Namen bzw. den Handle `~…`, nie den Anmeldenamen; das Web zeigt ihn in der Unterzeile. Der
  Mitglieder-Dialog einer Gruppe zeigt keine Anmeldenamen mehr; Personen anderer Server erklärt er in lokalen Gruppen
  („nur in neuen Gruppen“).
- **Nextcloud-Dateien in Seiten:** Mitlesende Konten sehen als Autor eines eingefügten Nextcloud-Blocks den Handle
  statt des Anmeldenamens (auch in `GET /api/notes/{id}/nc`); Speichern, Vorschau (`?a=`) und Download nehmen den Handle
  an, gespeichert bleibt der echte Autor mit seiner Signatur.
- **Gruppen mit Personen anderer Server:** Anlegen ging mit Handles aus der Personensuche nicht mehr (400 „Mit diesem
  Konto ist kein Chat möglich“) – lokale Mitglieder als Handle und `handles` anderer Server lassen sich wieder gemischt
  angeben.
- **Personensuche `name@server`:** Hat die Person keinen öffentlichen Namen, sucht Saga zusätzlich im Adressbuch genau
  dieses Servers nach Anzeigenamen bzw. Handle (lokal, kein Anmeldename geht nach außen).
- **Öffentlicher Name:** Der eigene Anmeldename ist als öffentlicher Name nicht mehr wählbar (er stünde in
  `/@name`-Adressen und bei anderen Saga-Servern). Saga hat den öffentlichen Namen nie mit dem Anmeldenamen vorbelegt;
  wer ihn früher selbst so gewählt hat, behält ihn (keine Zwangsumstellung, alte Links gehen weiter) und sieht in den
  Einstellungen einen Hinweis mit der Möglichkeit, ihn zu ändern.
- **Gravatar nur mit Einwilligung:** Neue Konten beginnen mit „Gravatar verwenden“ **aus**; beim Einschalten erklärt Saga,
  dass ein Hash der E-Mail-Adresse an Gravatar geht. Auch bestehende Konten starten nach dem Update mit „aus“ (siehe
  „Update von 2.3“).
- **Zweiter Faktor entfernen** (Authenticator-App, Passkey) verlangt jetzt immer eine ausdrückliche Bestätigung mit
  Passwort, Code oder Passkey (höchstens 5 Minuten alt) – eine frische Anmeldung allein reicht nicht mehr.
- **Zweiter Faktor hinzufügen und neue Wiederherstellungscodes** verlangen dieselbe Bestätigung, sobald das Konto schon
  einen Passkey oder eine Authenticator-App hat; nur die Ersteinrichtung geht weiter mit frischer Anmeldung. Ein Faktor,
  der erst nach der Anmeldung dieser Sitzung hinzukam, bestätigt nichts und wird im Bestätigungsdialog nicht angeboten.
  Bisher konnte eine frisch gekaperte Sitzung einen eigenen Passkey anlegen, sich damit bestätigen und danach
  Authenticator-App und Passkeys des Kontos entfernen. Sitzungen merken sich dafür ihren Beginn (`since`).

#### Seiten, Editor und Oberfläche

- **Versionen beim Bearbeiten:** Saga sichert beim Speichern höchstens alle 5 (statt 10) Minuten, dazu den aktuellen
  Stand nach 2 Minuten Pause und beim Verlassen der Seite (`POST /api/notes/{id}/versions/checkpoint`, gedrosselt, keine
  doppelten Fassungen). „Diese Version wiederherstellen“ fragt nach und sichert den aktuellen Stand immer vorher – steht
  er schon im Verlauf, ohne Kopie; für Nicht-Eigentümer gilt dabei dieselbe Drossel wie beim Speichern (ein eigener
  Sicherungspunkt je Seite und Minute, ein weiterer ersetzt ihn). So kann niemand mit „Bearbeiten“ durch wiederholtes
  Wiederherstellen ältere Fassungen des Eigentümers oder Dritter aus dem Verlauf verdrängen.
- **Export, Versionsvorschau, Suche:** Markdown-Export behält die Adresse von Einbettungen (YouTube), zeigt eingebettete
  Datenbanken mit Titel und Kalender/Aufgaben als Hinweis; Vorschau und Suchausschnitt zeigen keine internen Werte
  („month“, „task“, Ansichtsnamen) und Dateinamen nur einmal. Migration 14 leitet den Suchtext betroffener Seiten neu ab.
- **Editor:** Ein Klick unter den letzten Block setzt den Cursor in den leeren letzten Absatz bzw. legt einen neuen an
  (Getipptes ging verloren). Schnell getipptes „/Hinweis⏎“ wählt den Block, auch wenn das Menü noch nicht gefiltert hat.
  Aus einem Zitat kommt man per Enter in leerer Zeile, Enter in „Quelle“ oder Pfeil nach unten heraus.
- **Oberfläche:** Die klebende Reiterleiste der Einstellungen schließt oben bündig ab; der Datumswähler einer Aufgabe in
  der Seitenleiste öffnet an der Aufgabe.
- **Kleinigkeiten:** Einstellungs-Reiter brechen auf breiten Bildschirmen um (keine versteckten Reiter mehr), Thai-Titel
  ohne Sperrschrift, klebende Reiterleiste deckt den Inhalt ab; „Kalender verbinden …“ öffnet den Reiter „Kalender“;
  „1 Termin“ in der Einzahl, „… sind jetzt dabei“ bei mehreren; Dateien unter 1 KiB in Byte; Anmeldeseite setzt nach einem
  Fehler den Fokus ins Passwortfeld und erklärt „Passwort vergessen?“; Sprachwahl mit fester Breite; einheitlicher
  Platzhalter in Spalten; Nextcloud: Tippfehler in der Adresse heißen „Adresse ungültig“ statt „Ziel nicht erreichbar“.

#### Behoben

- **Chats über Servergrenzen: eigene Nachricht blieb auf „⏳ wird zugestellt“.** Liegt der Direkt-Chat auf dem anderen
  Server (Heim), legt der eigene Server die Nachricht zuerst als ausstehend an und meldet sie sofort an die Geräte. Bestätigte
  das Heim gleich, kam dafür kein Live-Ereignis mehr – Web und Apps zeigten die längst zugestellte Nachricht bis zum
  Neuladen als ausstehend. Der Server meldet die Bestätigung jetzt (ebenso „nicht zugestellt“ und eine wegen geänderter
  Empfänger verworfene Kopie); die Weboberfläche übernimmt zusätzlich die Bestätigung aus der Antwort beim Senden.

### Für Admins

#### Medienpfad „saga-media“

- **Chat-Anhänge ohne Python.** Im Container steht vor Saga der kleine Dienst `saga-media` (Go, nur Standardbibliothek,
  statisch gelinkt, Quelltext in `media/`). Er lauscht auf dem bisherigen Port, leitet alles an Saga weiter (Streaming,
  Live-Kanal ungepuffert) und liefert `GET/HEAD /api/chat/files/{fid}` selbst von der Platte: Range (206/416), `sendfile`,
  `ETag` = Kennung, If-None-Match (304), If-Range, dieselben Sicherheitsköpfe wie bisher. Gemessen (`tools/perf/media.py`,
  Median aus drei Läufen, 2 Kerne): 20 × 10 MB parallel 0,22 statt 0,67 s, Python-CPU dabei 0 statt 0,64 s; 20 Ströme
  je 2 Mbit/s Python 0,3 % (Ruhewert) statt 2,9 % eines Kerns und kein RAM-Zuwachs statt +14 MB, saga-media 0,1 % und
  8 MB; Range-TTFB 1 MiB p95 1,6 statt 8,8 ms. Image etwa +7,5 MB.
- **Berechtigung bleibt in Saga:** `saga-media` fragt je Datei und Sitzung einmal `/internal/media/authz` (nur mit
  einem beim Start erzeugten Geheimnis, von außen gesperrt) und merkt sich die Erlaubnis höchstens 60 s
  (`MEDIA_AUTHZ_TTL`). Entzug wirkt also spätestens nach einer Minute, eine gelöschte Datei sofort. Ablehnungen beantwortet
  wie bisher Saga selbst (401/404, föderierte Anhänge werden dort nachgeholt).
- **Sicher davor:** Client-Adresse nach denselben Regeln wie bisher (`TRUSTED_PROXIES`; eingeschleuste
  X-Forwarded-For/-Proto zählen nicht), nur echte Dateien direkt im Blob-Verzeichnis (kein Traversal, keine Symlinks –
  das prüft jetzt auch Python), Grenzen für Verbindungen und gleichzeitige Downloads, Zeitlimits gegen Slowloris
  (Kopfzeilen 15 s, stockende Uploads/Downloads `MEDIA_STALL_TIMEOUT`). Upload-Grenzen unverändert.
- **Grenze je Client-Adresse.** Höchstens `MEDIA_MAX_CONNS_IP` (Standard 256) offene Verbindungen je Adresse
  (vertraute Proxys ausgenommen); Keep-Alive-Leerlauf ohne Anmeldedaten endet nach `MEDIA_IDLE_UNAUTH` (10 s). Ist die
  Grenze erreicht, schließt saga-media die am längsten ruhende Verbindung, statt neue warten zu lassen – eine einzelne
  Adresse kann mit ruhenden Verbindungen niemanden mehr aussperren. Als angemeldet (75 s Leerlauf) gilt eine
  Verbindung erst, wenn Saga die Anmeldung bestätigt hat (Berechtigung für Datei/Upload bzw. interner Antwortkopf
  `X-Saga-Media-Auth`, den saga-media entfernt) – ein beliebiger Cookie- oder Authorization-Kopf reicht nicht.
- **Container:** mehrstufiger Build (Go auf der Build-Plattform für amd64/arm64), `tini` als Init; `saga-media` startet
  und überwacht Saga (intern `127.0.0.1:8079`, `MEDIA_INTERNAL_PORT`) und endet mit ihm. Kein neuer Port, Healthcheck
  unverändert. `SAGA_MEDIA=off` startet wie bis 2.3.
- **Ohne Container:** `MEDIA_ACCEL=nginx|caddy` – der Reverse Proxy liefert per `X-Accel-Redirect` (Beispiele in der
  Anleitung, „Medienpfad“, mit nginx 1.24 und Caddy 2.8 geprüft). Sonst liefert Python wie bisher, aber höchstens
  `MEDIA_PY_STREAMS` (Standard 4) gleichzeitig; der Admin-Bereich zeigt unter „Medien“, welcher Weg aktiv ist.
- Föderation (`/fed/v2/chat/files`) unverändert; Teilbereiche mit Signatur folgen mit den Videos (siehe „Technisch“).

#### Chats und Videos

- **Grenzen im Admin:** „Größtes Video im Chat“ (`VIDEO_MAX_MB`, Standard 500) und „Speicher für Chat-Anhänge je Konto“
  (`CHAT_QUOTA_MB`, Standard jetzt 4096 statt 1024); laufende Uploads zählen mit.

#### Anrufe

- **Geräte je Anruf:** Admin → Allgemein → Anrufe „Höchstens Geräte je Anruf mit Video“ bzw. „… nur mit Ton“ – die
  Mesh-Grenzen 4 bzw. 6 lassen sich nur senken (mindestens 2 = 1:1).
- **Fremder STUN-Server:** Admin → Allgemein → Anrufe weist darauf hin, dass der eingetragene STUN-Server (ab Werk
  `stun.nextcloud.com:443`, bleibt der Standard) die IP-Adressen der Anrufenden sieht, mit Link zur Anleitung „TURN über
  Port 443“ (eigener coturn). Alle Geheimnis-Felder im Admin-Bereich sind Passwortfelder, leer = unverändert, der Wert
  steht nie im HTML.

#### Anmeldung und Personensuche

- **Fehlversuche bremsen statt Konten sperren:** Nach 8 falschen Passwörtern für ein Konto von derselben Adresse wartet
  *diese Adresse* 2, 4, 8 … s (höchstens 15 min), ebenso nach 30 Fehlversuchen einer Adresse. Andere Adressen sind
  nicht betroffen – ein Fremder kann niemanden mehr aussperren. Erst nach 100 Fehlversuchen von mindestens 10 Adressen in
  einer Stunde sperrt Saga die Passwort-Anmeldung eine Stunde lang (neue Tabelle `login_lock`): Die Person bekommt eine
  Benachrichtigung, der Admin sieht die Sperre auf der Übersicht, in der Benutzerliste und beim Konto und hebt sie mit
  „Sperre aufheben“ auf; „Passwort setzen“ hebt sie ebenfalls auf. Passkeys und offene Sitzungen gehen weiter, LDAP wird
  genauso gebremst, SSO ist nicht betroffen. Am Admin-Port gilt zusätzlich wie bis 2.3 eine feste Grenze je Konto über
  alle Adressen (40 Fehlversuche in 15 Minuten, dann wartet jede Adresse) – dort gibt es keine harte Sperre, und ohne
  diese Grenze ließe sich ein Admin-Konto verteilt unbegrenzt raten. IPv6-Adressen zählen in allen Bremsen je /64-Netz
  (Anmeldung, Admin-Port, zweiter Faktor, Passkeys, Registrierung und `MEDIA_MAX_CONNS_IP` in saga-media) – ein
  Anschluss hat meist ein ganzes /64, jede Adresse einzeln zu zählen hieße praktisch keine Grenze. Die harte Sperre
  bleibt bei 100 Fehlversuchen von 10 Adressen: Wer viele Adressen hat (Tor, Botnetz), sperrt auch bei einer höheren
  Schwelle, während sie verteiltes Raten länger erlauben würde; Passkeys und offene Sitzungen gehen während der Sperre
  weiter, Person und Admin werden informiert. Ein Restore spielt keine laufenden Sperren der aktuellen Datenbank mit
  zurück (`login_lock` gehört zur alten Datenbank).
- **Kein Orakel für Anmeldenamen:** Die Personensuche findet andere Konten nicht mehr über Teile des Anmeldenamens,
  sondern über Anzeigenamen, öffentlichen Namen und den genauen Handle; den **genauen** Anmeldenamen nur, solange der
  neue Admin-Schalter „Suche nach Anmeldename“ (Allgemein → Teilen) an ist – Standard an, weil Konten ohne eigenen
  Anzeigenamen sonst nicht mehr auffindbar wären. Ist er aus, nehmen auch Teilen und „Chat beginnen“ einen
  Anmeldenamen nur noch für Personen, mit denen man schon chattet bzw. an die man schon geteilt hat, und antworten
  sonst wie für ein unbekanntes Konto. `GET /api/chat/keys` liefert nur noch Schlüssel des eigenen Kontos und von
  Chat-Partnern (auch per Handle), unbekannte und fremde Konten fehlen gleichermaßen.

### Technisch (für App-Teams und Betreiber)

#### Anrufe: saga-call v3, Bildschirm v2, Mehrgeräte und Gruppen (Etappen E0, E3, E4/E5)

- **saga-call v3 (E0):** Neuverhandlung während des Anrufs („Perfect Negotiation“) und ICE-Restart. Signatur und
  Verschlüsselung bleiben unverändert, nur der signierte Inhalt hat neue Felder (`pc`, `caps`, `n`, `state.pip/want/path`,
  `bye`). Mit Gegenstellen auf 2.1/2.3 läuft alles wie bisher.
- **Server (E0):** `GET /api/calls/config` meldet `body_v`, `features` und `limits`; mehrere offer/answer je Anruf in beide
  Richtungen, lokal und föderiert, mit einem Signal-Budget, das mit der Gesprächsdauer wächst (statt fester 600).
  Migration 10 (Grundgerüst für Räume): `chat_call.v`, `topo`, `kind`, `caps_a`, `caps_b`.
- **Server (E3):** `GET /api/calls/config` meldet `features: screen2`; sonst keine Änderung (keine Medien durch den Server,
  3 Signale je Start bzw. Stopp).
- **Anruf als Raum (E4/E5):** Jeder Anruf hat Endpunkte je Gerät (neue Tabellen `chat_call_leg`, `chat_call_invite`,
  Migration 12). Ein 1:1-Anruf ist der Raum mit zwei Geräten und läuft wie bisher; mit 2.1/2.3-Gegenstellen bleibt er 1:1.
- **Server (E4/E5):** neue Endpunkte `POST /api/calls/{id}/join`, `/leave`, `/invite`, `PUT /api/calls/caps`; `POST /api/calls`
  startet in Gruppen-Chats einen Gruppenanruf; Anruf-Objekte mit `kind`, `legs`, `joinable`, `rv` (Stand der Liste, auch in `call.roster`) und bei Gruppen `silent`/`members` (auch in `/api/calls/active`); Live `call.roster` und
  `call.invite`; Push-Art `call.group`; `features` `multi` und `group`. Föderation: Cap `calls3`, Aufträge `join`,
  `leave`, `roster`, `invite`; den Anruf führt der Server der anrufenden Person bzw. das Heim des Chats, Signale laufen
  sternförmig über ihn (auch zwischen Servern, die nicht direkt verbunden sind). Sicherung: ältere Backups ohne die neuen
  Tabellen bleiben einspielbar.
- **App-Vertrag:** `docs/APP-API.md`, Abschnitte „Anrufe: saga-call v3“ (Föderation: `APP-API-FED.md` §7.1), „Anrufe:
  Bildschirm v2“ (mid-Zuordnung über `tracks`, `msid`, `screen_mid`) und „Anrufe: Mehrgeräte und Gruppen“ (mit
  Beispielen), `docs/APP-API-FED.md` Abschnitt 7.2. Bewertung Frame-E2E für die SFU in 2.5 (Spike,
  `tools/perf/spike_frame_e2e.js`): im Web machbar.

#### Videos: Format `saga-file/v2`, Upload und Föderation (Etappe E2)

- **Neues Format `saga-file/v2`** für Videos über `ATTACH_MAX_MB`: 256-KiB-Blöcke XChaCha20-Poly1305 mit Blocknummer,
  Blockzahl, Größe und Endmarke im AD (gegen Vertauschen und Abschneiden). Testvektoren für alle Plattformen:
  `tests/vectors/file_v2.json`. Kleinere Videos und alle bisherigen Anhänge bleiben unverändert (v1); ältere Apps zeigen
  große Videos als Anhang („Mit Saga 2.4 öffnen“).
- **Fortsetzbarer Upload** (`POST /api/chats/{id}/uploads`, `PUT`/`HEAD`/`DELETE /api/chat/uploads/{id}`): saga-media
  schreibt die Teile direkt auf die Platte, Python legt nur Metadaten und Kontingent an. Abbruch → weiter ab
  `Upload-Offset`. Höchstens 2 Uploads gleichzeitig, offene verfallen nach 24 h.
- **Grenzen:** `/api/chat/me` meldet `limits.file2`, `video_max`, `upload_part`, `quota`, `used`.
- **Medien-Token** für lange Wiedergaben (`POST /api/chat/files/{id}/token`, Kopf `X-Saga-Media-Token`): an Datei und
  Anmeldung gebunden, 15 min; Entzug wirkt spätestens nach 60 s.
- **Medien-Token undurchsichtig (Testrunde):** `POST /api/chat/files/{fid}/token` liefert `m2.…` (AES-GCM), aus dem sich
  weder Benutzername noch Datei-Kennung lesen lassen. Apps behandeln das Token schon als beliebige Zeichenkette;
  `m1`-Token laufen nach höchstens 15 Minuten aus.
- **Über Servergrenzen** (Fähigkeit `chatfile2`): Der eigene Server holt große Videos nur bereichsweise beim Server des
  Absenders – signiert je Teil (höchstens 4 MiB, Bereich in der signierten Anfrage), lückenhafte Zwischenkopie mit
  1-MiB-Bitmap, Anfang und Ende vorab. saga-media liefert und holt die Bytes selbst, Python prüft und signiert nur. Mit
  Servern auf Saga 2.3 gehen nur Anhänge bis `ATTACH_MAX_MB` (Hinweis statt verlorener Nachricht; Chat-Objekt `big_files`).
- **Migration 11:** `chat_file.fmt`, `chat_file_fed.have`, Index `chat_file(uid)`; neue Tabelle `chat_upload`.
- **App-Vertrag:** `docs/APP-API.md`, Abschnitt „Videos im Chat“ (mit Beispielen für AVAssetResourceLoader, Media3
  DataSource, GTK/GStreamer), Föderation `docs/APP-API-FED.md` §6.5a.
- **Gemessen** (nativ, 2 Kerne; `tools/perf/video.py`, `gen.py` Stufe V, `tests/foederation_videos.py`):
  Upload 1 GB bei 400 Mbit/s: Python 0,06 % eines Kerns, +0 MB (vorher 2.3.0 mit 10-MB-Anhängen: 19,8 %, +20 MB,
  4,25 CPU-s je GB), saga-media 4,5 % und 14 MB. Range-TTFB 1 MiB p95 0,8 ms (mit Medien-Token ebenso). Chat mit 1.000
  Video-Nachrichten: Seite (50) p95 15,8 ms (vorher 1.000 Bild-Nachrichten 19,2 ms), Antwort 30,5 statt 29,0 KB (die
  Video-Metadaten im Ciphertext). Über Servergrenzen 1 MiB kalt 21–57 ms, danach 4–16 ms. Image +3,4 MB
  (unkomprimiert 107,7 → 111,1 MB), Start bis `/healthz` 3,0 statt 2,9 s, RAM nach dem Start 83 statt 78 MiB.

#### Gelesen-Bestätigungen und Online-Status

- **Last:** Bestätigungen werden je Chat gebündelt (höchstens ein Live-Ereignis je 2 s; mehr als 8 auf einmal nur als
  Hinweis, den offene Chats abrufen), Clients senden höchstens eine je Chat und 2 s; der Online-Status geht nur an Konten,
  die die Person gerade sichtbar haben (Abo). Messung gegen E0 (Stufe S, 2-Kern-Container, Median aus 3 Läufen):
  bestehende Endpunkte unverändert im Rauschen, alle Grenzwerte eingehalten. 50er-Gruppe, 49 Lesende alle 2 s (490
  Bestätigungen mit je 49 Siegeln in 25 s): `/read` mit Bestätigung p95 21–33 ms (E0 ohne Wirkung 14 ms), Python-CPU
  14 % statt 9 %, je Konto ≤ 12 Live-Ereignisse, Live-Kanal aller 50 zusammen ~210 KB, Speicher unverändert;
  Online-Abo für 49 Personen p95 24–36 ms. Neue Grenzwerte in `tools/perf/limits.json`.
- **Server:** `GET/PUT /api/chat/privacy`, `POST /api/chats/{id}/read` mit `receipt`, `GET /api/chats/{id}/receipts`,
  `POST /api/chat/presence`, Live-Ereignisse `chat.receipt`, `chat.presence`, `chat.privacy`; `chat.message` meldet bei
  der Zustellbestätigung des Heims auch `fseq`. **Migration 13**: Tabellen
  `chat_receipt` und `chat_seen`; beim Zurückspielen älterer Backups werden sie neu angelegt. Kontolöschung und
  persönliches Backup berücksichtigen sie.
- **App-Vertrag:** `docs/APP-API.md`, Abschnitt „Gelesen-Bestätigungen und Online-Status“ (Föderation:
  `APP-API-FED.md` §11). `MIN_APP` unverändert – ältere Apps sehen einfach keine Haken.

#### Datenbank

- **Migrationen 10–14:** 10 Anrufe (`chat_call.v`, `topo`, `kind`, `caps_a`, `caps_b`), 11 Videos/Dateien
  (`chat_file.fmt`, `chat_file_fed.have`, Index `chat_file(uid)`, `chat_upload`), 12 Anruf als Raum (`chat_call.lead`, `chat_device.caps`,
  Tabellen `chat_call_leg`, `chat_call_invite`),
  13 Gelesen/Online (`chat_receipt`, `chat_seen`), 14 Testrunde (Gravatar für alle Konten aus, Suchtext betroffener
  Seiten neu; dazu `login_lock`). Vor der Migration legt Saga wie immer ein Backup an (`…-vor-schema-14.dump`); 2.3
  startet danach nicht mehr auf dieser Datenbank. Beim Zurückspielen älterer Backups entfernt Saga die neuen Tabellen
  vorher und legt sie neu an.
- **Server meldet 2.4.0** (`VERSION`).

#### Tests und Messung

- **Anrufe:** `tools/perf/bench.py` misst die Anruf-Signalisierung, `tests/browser_calls.js` den Anrufaufbau;
  `tests/browser_screen2.js` (Bildschirm-Attrappe im headless Chromium, gegen E0- und 2.3-Client); `tests/anrufe_raum.py`,
  `tests/browser_raum.js` (4 Geräte, Übernahme, 4er-Mesh, 2.3-Client), `tests/foederation_anrufe_raum.py` (drei Server,
  auch mit 2.3-Server; mit `BJS=1` im Browser). 4er-Mesh lokal: Aufbau 1,1–1,8 s, Python-CPU-Spitze ≤ 19 % (nie über
  20 %); über drei Server 3,1 s; Signal B → Heim → C 69 ms.
- **Medienpfad:** neue Reihe `tests/medienpfad.py` (Range-Varianten, 304/ETag, Rechteentzug, gelöschte Dateien, Traversal,
  `/internal` gesperrt, SSE durch den Proxy, X-Forwarded-For, Upload-Grenzen, Slowloris, Python-Grenze, nginx/Caddy),
  Go-Tests in `media/`. Die Testinstanz von `tools/stack-remote.sh` läuft hinter `saga-media`. Messstufe `MEDIA` in
  `tools/perf/run.sh`, Grenzwerte in `tools/perf/limits.json`.
- **Videos:** `tests/datei_v2_vektoren.py`, `tests/videos.py` (mit und ohne saga-media), `tests/foederation_videos.py`
  (gemischt, nur Python, gegen 2.3.0), `tests/browser_videos.js` (Upload mit Abbruch, Abspielen, Spulen, Herunterladen),
  Go-Tests in `media/`.
- **Gelesen/Online:** `chat_gelesen`, `foederation_gelesen` (auch gegen 2.3 als Gegenstelle), `browser_gelesen.js`,
  `browser_fed_chat.js` erweitert, Vektoren in `chat_v2_vektoren`; Messung `bench.py` Phase `receipts`.
- **Mehrere Geräte:** neue Reihe `browser_geraete.js` (alle Geräte in einem Browser wie bei der Testrunde).

### Update von 2.3

- **Update:** Mit `SAGA_VERSION=2` in der `.env` reicht `docker compose pull && docker compose up -d`.
- **Backup:** 2.4 hebt die Datenbank von Schema-Stand 9 auf 14 (Migrationen 10–14) und legt vorher automatisch ein
  Backup an (`/data/backups/saga-…-vor-schema-14.dump`). Wer ganz sicher gehen will, sichert vorher zusätzlich selbst
  (`docker compose exec saga python run.py backup --dateien`). Zurück auf 2.3 nur über dieses Backup – mit 2.4
  zurückspielen, dann `SAGA_VERSION=2.3` (Anleitung, Abschnitt 11 „Von 2.3 auf 2.4“).
- **Gravatar ist danach für alle Konten aus.** Bis 2.3 war „Gravatar verwenden“ ab Werk an; eine bewusste Wahl lässt
  sich davon nicht unterscheiden. Migration 14 schaltet es deshalb für alle Konten ab und löscht zwischengespeicherte
  Gravatar-Bilder – bis zur Einwilligung geht keine Anfrage an gravatar.com. Wer Gravatar will, schaltet es unter
  Einstellungen → Konto → Profilbild einmal neu ein. Eigene Profilbilder und SSO-Bilder bleiben.
- **Neu im Container: saga-media** auf dem bisherigen Port 8080 (Saga intern auf `127.0.0.1:8079`). Kein neuer Port,
  nichts am Reverse Proxy zu ändern; `TRUSTED_PROXIES` muss wie bisher stimmen (sonst teilen sich alle Besucher die
  Grenze `MEDIA_MAX_CONNS_IP`). `SAGA_MEDIA=off` startet wie bis 2.3.
- **Ohne Container:** saga-media selbst bauen und davor starten oder `MEDIA_ACCEL=nginx|caddy` (Beispiele in der
  Anleitung, „Medienpfad“); sonst liefert Python Anhänge wie bisher, aber höchstens `MEDIA_PY_STREAMS` gleichzeitig.
- **Admin-Schalter prüfen:** Allgemein → Chats „Größtes Video im Chat“ (500 MB) und „Speicher für Chat-Anhänge je
  Konto“ (neu 4096 statt 1024 MB – Platz auf dem Volume prüfen); Allgemein → Teilen „Suche nach Anmeldename“ (Standard
  an); Allgemein → Anrufe Geräte je Anruf (nur senken).
- **TURN/STUN:** Der ab Werk eingetragene STUN-Server (`stun.nextcloud.com:443`) sieht die IP-Adressen der Anrufenden;
  der Admin-Bereich weist darauf hin. Für Gruppenanrufe und Begleitgeräte (mehr Verbindungen je Anruf) empfiehlt sich ein
  eigener TURN-Server über Port 443 (Anleitung, „TURN über Port 443“).
- **Öffentlicher Name gleich Anmeldename:** wird nicht umgestellt – Saga hat ihn nie so vorbelegt, er ist also selbst
  gewählt, und eine Umstellung bräche alle Links auf veröffentlichte Seiten. Die Einstellungen weisen darauf hin; neue
  öffentliche Namen dürfen nicht der Anmeldename sein.
- **Zweiten Faktor entfernen** braucht jetzt eine Bestätigung (Passwort, Code oder Passkey). Web und Apps fragen bei
  `403 {reauth: true}` schon heute nach und wiederholen. Ebenso **einen weiteren Faktor hinzufügen** und **neue
  Wiederherstellungscodes erzeugen**, sobald schon ein zweiter Faktor eingerichtet ist (Web fragt nach; Apps siehe
  `docs/APP-API.md`).
- **Neue Einstellungen der `.env`** (alle optional, Anleitung Abschnitt 13): `SAGA_MEDIA`, `MEDIA_INTERNAL_PORT`,
  `MEDIA_AUTHZ_TTL`, `MEDIA_MAX_CONNS`, `MEDIA_MAX_STREAMS`, `MEDIA_MAX_STREAMS_IP`, `MEDIA_MAX_CONNS_IP`,
  `MEDIA_IDLE_UNAUTH`, `MEDIA_STALL_TIMEOUT`, `MEDIA_ACCEL`/`MEDIA_ACCEL_PREFIX`, `MEDIA_PY_STREAMS`, `VIDEO_MAX_MB`,
  `CHAT_QUOTA_MB` (neuer Standard 4096), `CHAT_OFFLINE_GRACE`.
- **Apps 2.4 empfohlen** (Videos, Gruppenanrufe, weiteres Gerät, Gelesen-Haken):
  [Saga-Apps](https://github.com/yggdrasil-sh/saga-apps/releases). Apps 2.3 und 2.1 laufen weiter, nur ohne diese
  Funktionen.

### Bekannte Grenzen

- **Gruppenanrufe als Mesh:** höchstens 4 Geräte mit Video bzw. 6 nur mit Ton (eigene Zusatzgeräte zählen mit). Größere
  Runden bräuchten einen Weiterleitungs-Server (SFU); Frame-E2E dafür ist für 2.5 bewertet. Gruppenanrufe, Gelesen/Online
  und große Videos über Servergrenzen nur, wenn alle beteiligten Server 2.4 haben.
- **Anmeldename (Restgrenze H1):** Wer mit einem Konto chatten darf, erfährt beim Anlegen eines Direkt-Chats technisch
  dessen Anmeldenamen, auch bevor es antwortet – Chats v1 binden Geräte-Zertifikate, Nachrichten-Signaturen und die
  Sicherheitsnummer daran (Einzelheiten in `docs/APP-API.md`). Die Oberfläche zeigt ihn nicht. Der Hilfetext zum
  Admin-Schalter „Suche nach Anmeldename“ weist darauf hin; begrenzen lässt es sich nur mit „Nur innerhalb gemeinsamer
  Gruppen“.
- **Systemton beim Bildschirmteilen** fehlt auf iPhone, iPad und Mac (Apps); im Web liefern ihn nur Chrome/Edge (Ton des
  Tabs, unter Windows/ChromeOS auch der ganze Systemton).
- **Linux:** Anrufe laufen in der Linux-App weiterhin im Browser (die App klingelt und öffnet das Gespräch dort).
- **Bild-im-Bild** im Web nur, wo der Browser es kann (nicht in Firefox).
- **Bekannt (so gewollt):** Wird ein Mitglied aus einem Chat entfernt, kann es einen eigenen, schon begonnenen Upload über
  saga-media noch bis zu 60 s fortsetzen (gemerkte Erlaubnis, `MEDIA_AUTHZ_TTL`). Die Datei lässt sich ohne
  Mitgliedschaft keiner Nachricht zuordnen und wird nach einer Stunde entfernt.

## [2.3.0] – 2026-10-19

Saga 2.3 ist das große Herbst-Update: spürbar schneller bei vielen Seiten und großen Datenbanken, Föderation mit
Chats, Anrufen und vollständig gemeinsam bearbeiteten Seiten über Servergrenzen, verschlüsselte Backups für Admins
und für jede Person sowie Dateien aus der eigenen Nextcloud direkt in Seiten. Eine Version 2.2 gibt es nicht: Die
Optimierungswoche (Testversionen `2.2.0-rc.*`) steckt vollständig in 2.3.
Gleichzeitig erscheinen die [Saga-Apps 2.3](https://github.com/yggdrasil-sh/saga-apps/releases) mit Föderation,
Backups und Nextcloud-Dateien auf allen Plattformen. Die Schnittstelle wurde nur erweitert – Apps 2.1 und älter laufen
weiter (`MIN_APP` bleibt), nur ohne die neuen Funktionen; Chats mit Personen anderer Server zeigen sie mit „bitte App
aktualisieren“.

### Höhepunkte

- **Schneller.** Große Antworten kommen gzip-komprimiert (80–90 % kleiner; App 8 h im Vordergrund: 2,5 GB → 0,28 GB),
  der Seitenbaum gleicht nur noch Änderungen ab, lange Datenbanken zeigen nur den sichtbaren Ausschnitt. Gemessen mit
  `tools/perf`: Seitenbaum bei 25.000 Notizen sichtbar nach 1,3 statt 3,1 s, Baum neu laden bei 60.000 Seiten/Einträgen
  0,05 statt 1,0 s, Datenbank mit 2.000 Zeilen bedienbar nach 0,6 statt 12,0 s, „Mit mir geteilt“ 180 statt 498 ms.
- **Föderation komplett.** Personen verbundener Server über ihren Namen finden, Ende-zu-Ende-verschlüsselt chatten
  (direkt, in Gruppen, im Seiten-Chat) und telefonieren, geteilte Seiten samt Datenbanken, Unterseiten, Uploads und
  Versionen gemeinsam bearbeiten – geschützt gegen fehlerhafte und böswillige Server. Beide Server brauchen 2.3.
- **Verschlüsselte Backups.** Der Admin-Bereich sichert täglich Datenbank, Dateien und Schlüssel – mit age
  verschlüsselt – nach S3, in einen Ordner oder auf Nextcloud/WebDAV; Wiederherstellung auch ohne Saga. Dazu
  **persönliche Backups**: jede Person sichert ihren eigenen Workspace in ihre eigene Nextcloud, mit eigenem Schlüssel.
- **Nextcloud-Dateien in Seiten.** Die eigene Nextcloud verknüpfen und Bilder, Dateien und Ordner als Block einfügen –
  alle, die die Seite sehen, sehen auch die Datei, ohne eigenes Nextcloud-Konto.

### Für alle

#### Föderation

- **Personen finden:** In der Chat- und Teilen-Suche erscheinen Personen verbundener Server mit Anzeigename und Herkunft
  („Anna Berg · b.example“, gleiche Namen unterscheidbar, mit Profilbild). Übertragen werden nur Anzeigename, Profilbild
  und eine zufällige, feste Kennung (`~…@server`) – nie Anmeldename, E-Mail oder Gruppen. Wer nicht gefunden werden will,
  schaltet unter Einstellungen → Konto „In Adressbüchern verbundener Server erscheinen“ ab; die anderen Server löschen den
  Eintrag dann sofort (und den Namen, wo die Person dort nirgends vorkommt); auch über die Kennung ist der Anzeigename
  dann nicht mehr abfragbar (ein selbst gewählter öffentlicher Name bleibt auffindbar). Deaktivierte Konten erscheinen
  nie. Alle Personensuchen finden bei 1–2 Zeichen genaue Treffer („hd“), ab 3 Zeichen auch Teile von Namen; `name@server`
  findet genau diese Person. Die Weboberfläche sucht ab dem ersten Zeichen (höchstens 60 Suchen je Minute), die Apps
  vorerst weiter ab 3 Zeichen.
- **Direkt-Chats über Servergrenzen:** In „+ Neu“ Personen anderer Server anschreiben. Der erste Kontakt kommt als
  **Nachrichtenanfrage** – ohne Benachrichtigung, Push oder Klingeln, bis man annimmt. Ablehnen oder Sperren (die Person
  oder den ganzen Server) erfährt die andere Seite nicht; die Sperrliste steht unter „Chats & Geräte“. Ist der andere
  Server kurz weg, wartet die Nachricht („wird zugestellt …“, bis 3 Tage) und geht später in der richtigen Reihenfolge
  raus. Anhänge, „für alle löschen“ und „Automatisch löschen nach …“ funktionieren wie gewohnt (die strengere Vorgabe des
  eigenen Admins gilt immer); die KI ist in diesen Chats aus, bis jemand sie einschaltet (Hinweis für alle). Anhänge
  bleiben beim Server der sendenden Person, die anderen holen sie beim Öffnen (Vorschaubilder gleich). „Gelesen“ bleibt
  auf dem eigenen Server, Push löst nur der eigene Server aus.
- **Gruppen und Seiten-Chats** mit Personen mehrerer Server: Einladung als Nachrichtenanfrage, Änderungen an den
  Mitgliedern erscheinen für alle mit Herkunft. Ist eine Seite mit Personen oder Gruppen anderer Server geteilt, gehören
  sie zum Seiten-Chat (ältere Nachrichten bleiben lesbar, die KI ist danach aus); Mitglieder einer Gruppe eines anderen
  Servers meldet nur dieser – und nur, wenn die Gruppe dort Ziel einer Freigabe ist. Personen eines dritten Servers, mit
  dem der eigene nicht verbunden ist, sind trotzdem dabei (Schlüssel und Anhänge über das Heim, die App prüft selbst).
  Sperren in einer Gruppe trifft genau die Person, die dich eingeladen hat.
- **Anrufe** (Audio, Video, Bildschirm) aus angenommenen Direkt-Chats auch über Servergrenzen; jede Seite nutzt ihren
  eigenen TURN-Server.
- **Sicherheit der Chats:** Ende-zu-Ende wie bisher – die Server sehen keine Inhalte. Sicherheitsnummer und „überprüft“
  funktionieren wie lokal; ändert sich der Schlüssel der anderen Person, warnt Saga, bei „überprüft“ markierten Personen
  wird Senden gesperrt, bis man neu verglichen hat. Die Geräte einer Person stehen in einer von ihr selbst signierten
  Liste – ein Server kann keine Geräte unterschieben oder Widerrufe verschweigen. Ältere Apps zeigen solche Chats mit
  „bitte App aktualisieren“.
- **Seiten anderer Server vollständig:** Datenbanken öffnen, filtern und bearbeiten, Einträge und Unterseiten anlegen,
  innerhalb des geteilten Bereichs verschieben, Bilder und Dateien hochladen (liegen beim Eigentümer; je Person eines
  anderen Servers eigene Grenze `FED_UPLOAD_QUOTA_MB`, Standard 200), Versionen ansehen/wiederherstellen, exportieren,
  „Wer gerade hier ist“ und Live-Aktualisierung (kurzes Abo ohne Inhalte, `FED_WATCH_TTL` 90 s; neue oder verschobene
  Unterseiten aktualisieren „Mit mir geteilt“). Teilen geht auch an Personen ohne öffentlichen Namen.
- **Rollen (auch lokal):** Wer „Bearbeiten“ darf, sieht jetzt auch Versionen und stellt sie wieder her (gesperrte Seiten
  weiter nur der Eigentümer) und verschiebt Seiten innerhalb eines geteilten Bereichs – nur dorthin, wo genau dieselben
  Freigaben gelten.
- **Trennen und Kontolöschung:** Nach dem Trennen bleiben Chats mit Personen des anderen Servers lesbar, sind aber
  schreibgeschützt; laufende Anrufe enden. Ein gelöschtes Konto verschwindet auch auf den anderen Servern aus seinen
  Direkt-Chats.
- Mit Servern 2.1 bleibt die Verbindung wie bisher (Teilen, Kommentare, Benachrichtigungen). Anleitung:
  `docs/ANLEITUNG.md`, Abschnitt Föderation.

#### Persönliches Backup

- **Einstellungen → Mein Backup:** jede Person sichert ihren eigenen Workspace in ihr **eigenes** Ziel – eigene
  Nextcloud (Login Flow v2, eigenes App-Passwort, „Trennen“ widerruft) oder anderes WebDAV – verschlüsselt mit ihrem
  **eigenen age-Schlüssel** (erzeugen wie beim Admin, privater Schlüssel nur einmal angezeigt, oder eigenen öffentlichen
  eintragen). Zeitplan aus/wöchentlich/täglich, Aufbewahrung, „Jetzt sichern“, Status, Benachrichtigung bei Fehlern.
- **Nur eigene Daten:** eigene Seiten/Unterseiten/Datenbanken samt Einträgen, eigene Dateien, Vorlagen, Archiv,
  Papierkorb, Versionen, eigene Kommentare, Aufgaben, Lesezeichen, Profil/Einstellungen – je Kategorie abschaltbar,
  einzelne Seitenbäume ausschließbar. Nie: „Mit mir geteilt“, Seiten/Dateien anderer Konten, Chats. Kommentare anderer
  auf eigenen Seiten standardmäßig aus; fremde Benutzernamen werden weggelassen.
- **Offenes Format:** `saga-<zeit>.zip.age` (age-verschlüsseltes ZIP mit `manifest.json` + SHA-256 je Datei,
  `daten.json`, Markdown wie der Export, Dateien, `LIESMICH.txt`) und `.sha256` daneben.
- **Backup einspielen:** Datei hochladen oder aus dem eigenen Ziel wählen, privater Schlüssel nur für den Vorgang; Import
  nur ins eigene Konto als neue Seiten (neue IDs, Verweise, Relationen, eingebettete Datenbanken, Schaltflächen und
  Bilder umgeschrieben, Inhalte bereinigt), optional in „Wiederhergestellt <Datum>“. Grenzen: `daten.json` höchstens
  64 MB, höchstens 20 000 Dateien, je Seite die neuesten 50 Versionen; Textseiten auf die Länge wie beim Speichern
  gekürzt. Hochgeladene Backups werden nach dem Einspielen sofort gelöscht, auch nach einem Fehler (nur nach falschem
  Schlüssel bleibt ein verschlüsselter Upload für einen neuen Versuch).

#### Nextcloud-Dateien in Seiten

- **Einstellungen → Nextcloud:** jede Person verknüpft ihre **eigene** Nextcloud (beliebige eigene Adresse, Login Flow v2,
  eigenes App-Passwort verschlüsselt gespeichert, „Trennen“ widerruft es).
- **Block „Nextcloud-Datei“** im „/“-Menü: Auswahl (Zuletzt, Ordner, Suche), eingefügte Nextcloud-Links der eigenen
  Instanz werden zum Block. Bilder in Seitenbreite, Dateien als Karte mit Vorschau/Download/„In Nextcloud öffnen“,
  Ordner mit ersten Einträgen. Hinweis beim Einfügen: alle, die die Seite sehen, sehen auch die Datei.
- **Vorschau und Download mit den Rechten des Autors** (Person, die den Block eingefügt hat – setzt nur der Server, mit
  Signatur je Seite): Leser brauchen kein eigenes Nextcloud, aber Leserecht auf die Seite. Mitbearbeitende fügen nur
  Dateien aus ihrer eigenen Nextcloud ein; Blöcke anderer bleiben unverändert und lassen sich nicht in andere Seiten
  kopieren. Getrennt, kein Bearbeiten-Recht mehr oder Datei weg → Karte ohne Inhalt.
- **Als Kopie übernehmen:** Datei wird normale Saga-Datei (folgt den Saga-Rechten, Backup, Export, offline).
- **Veröffentlichte Seiten und verbundene Saga-Server** nur mit Schalter je Block (Standard aus); Vorschau/Download dann
  über die Adresse der Seite bzw. den eigenen Server.
- Export: Link statt Kopie; Suche findet den Dateinamen.

#### Schneller

- **Seitenbaum im Web:** Aufbau über einen Index statt wiederholter Suche durch alle Seiten; Auf- und Zuklappen baut nur
  den betroffenen Ast neu. Bei 25.000 Notizen: Baum sichtbar nach 1,3 statt 3,1 s, Ast aufklappen 0,15 statt 1 s,
  Seite öffnen 1,1 statt 2,7 s.
- **Seitenbaum nur noch abgleichen:** Nach Aktionen, Live-Ereignissen und der Rückkehr in den Tab lädt die
  Weboberfläche nur noch die Änderungen (beim Öffnen und spätestens alle 30 Minuten einmal ganz). Mehrere Aktionen kurz
  hintereinander teilen sich eine Abfrage (immer mit Daten von nach der Aktion); ein neuer Datenbank-Eintrag („+ Neu“,
  „+ Neu in …“ bei Relationen) wird direkt eingetragen. Bei 60.000 Seiten/Einträgen: Baum neu laden 1,0 s → 0,05 s,
  neuer Datenbank-Eintrag samt Nachladen 1,2 s → 0,04 s; der erste Aufbau bleibt gleich.
- **Andere Tabs und Geräte** laden den Seitenbaum nach Änderungen sofort nach; eine Seite, die in zwei Tabs offen ist,
  bleibt in beiden aktuell.
- **Lange Tabellen und Listen** (ab 150 Einträgen): Nur die sichtbaren Zeilen (plus Vorlauf) stehen im DOM,
  Platzhalter halten die volle Scrollhöhe. Summenzeile, Anzahl, Gruppen, Suche, Sortierung, Filter, bedingte Farben,
  Spaltenbreiten, „Öffnen“/Seitenansicht mit Vor/Zurück rechnen weiter über **alle** Zeilen. Tastatur: Enter springt
  auch über den Ausschnitt hinaus in die nächste Zeile; die Zeile mit dem Fokus bleibt beim Wegscrollen erhalten
  (keine verlorenen Eingaben); „+ Neu“ holt die neue Zeile ins Bild. Drucken setzt vorher alle Zeilen ein.
  Gemessen (`tools/perf`, Stufe M, Datenbank mit 2.000 Zeilen): öffnen bis bedienbar 12,0 s → 0,6 s (DOM-Knoten
  176.000 → 12.000, längste Blockade 9,9 s → 0,15 s), Suchfeld 4,4 s → 0,5 s, Ansicht „Offen“ 9,5 s → 0,5 s, zurück zur
  Tabelle 11,1 s → 0,3 s, „+ Neu“ 16,8 s → 0,9 s. Stufe L (10.000 Zeilen; vorher brach die Messung ab): öffnen
  0,9 s, Suche 0,6 s, ans Ende scrollen 0,4 s.
  Kurze Tabellen (unter 150 Einträgen) entstehen genau wie bisher. Einschränkung: Die Suche des Browsers (Strg+F) findet
  in langen Tabellen nur Zeilen im Ausschnitt – dafür gibt es das Suchfeld der Datenbank.
- **Galerie und Board** setzen die ersten Karten sofort ein, den Rest in kurzen Häppchen danach – die Seite bleibt
  bedienbar, am Ende steht dieselbe Ansicht wie bisher (Ziehen zwischen Spalten wie gehabt). Board mit 2.000 Karten:
  erste Karten nach 1,1 s, alle nach 2,0 s (vorher 2,4 s blockiert).
- **Rückverweise** („Verlinkt von“) werden erst geladen, wenn das Seitenende in Sicht kommt – kurze Seiten wie bisher
  sofort, lange erst beim Hinscrollen.
- **Suche, „Mit mir geteilt“ und Startseite** rechnen auf dem Server über vorbereitete Daten statt über jede Seite
  (Einzelheiten unter „Technisch“): gleiche Treffer und Rollen, nur schneller. Stufe L: `/api/shared` 498 → 180 ms,
  Startseite als Empfänger 251 → 36 ms, voller Seitenbaum (ältere Apps) 815 → 616 ms, `?rows=0` 204 → 154 ms, Suche
  in einer Datenbank-Ansicht mit 10.000 Einträgen 346 → 181 ms. Einzige sichtbare Änderung: Bei mehr als 500 für dich
  geteilten Seiten eines Kontos sind deren Treffer jetzt durchgehend nach Änderungsdatum sortiert (bisher blockweise je
  500 Seiten).
- **Mehr Platz für Datenbanken:** `NOTE_MAX_COUNT` (5.000) zählt nur noch normale Seiten ohne Papierkorb; Datenbank-
  Einträge haben eine eigene, größere Grenze (siehe „Für Admins“). Bisher war ein Konto mit größeren Datenbanken schon
  nach 5.000 Einträgen „voll“.

#### Behoben

- Chat → „Neue Unterhaltung“ (auch „+ Gruppe mit mehreren Personen“ und „Person hinzufügen“): Wer `name@server`,
  `@name@server` oder eine E-Mail-Adresse eingab, sah nur „Keine Treffer.“. Jetzt erklärt ein Hinweis, dass Personen
  verbundener Saga-Server über ihren Anzeigenamen oder `name@server` gefunden werden und Personen hier über Namen oder
  Benutzernamen (nicht über die E-Mail-Adresse) – mit Link zur Anleitung (Föderation).
- Nachrichtenanfrage: Die Schaltfläche zum Annehmen hieß auf Englisch, Spanisch, Russisch und Thai wie das Annehmen
  eines Anrufs („Answer“, „Responder“ …) – jetzt eigener Text („Anfrage annehmen“, „Accept request“ …).
- Teilen-Dialog: Bei `name@server` ohne Treffer steht statt „Niemand gefunden.“ der Grund – die Person gibt es dort
  nicht bzw. sie hat keinen öffentlichen Namen, der Server ist nicht verbunden, er ist gerade nicht erreichbar oder
  es ist dieser Server selbst; bei E-Mail-artigen Eingaben der Hinweis, dass der öffentliche Name gemeint ist.

### Für Admins

#### Verschlüsselte Backups (S3, Ordner, Nextcloud/WebDAV)

- **Admin-Bereich → Backups:** tägliches Backup (Uhrzeit wählbar) von Datenbank, Dateien (`files` ohne Vorschaubilder,
  `chat`, `svc-icons`) und – abschaltbar, Standard an – `SECRET_KEY`/`CAL_SECRET_KEY` in ein Ziel nach Wahl (S3, Ordner,
  WebDAV/Nextcloud); beim Wechsel oder Trennen werden die Zugangsdaten des vorigen Ziels geleert.
- **Ziel WebDAV/Nextcloud:** Nextcloud wird über `/status.php` erkannt: Anmeldung per **Login Flow v2** (gespeichert
  werden nur Anmeldename und App-Passwort, verschlüsselt wie die anderen Admin-Geheimnisse; „Trennen“ widerruft das
  App-Passwort), große Dateien mit **Chunking v2**. Sonst Benutzer/Passwort + PUT. Abrufe über den SSRF-Schutz
  (netguard); die eingetragene Adresse gilt als freigegeben, keine Weiterleitungen.
- **Ziel S3** (MinIO, Garage, Backblaze B2, Hetzner, Wasabi, AWS …): Endpunkt, Region, Bucket, Präfix, Access-/Secret-Key
  (verschlüsselt gespeichert), path-style oder virtual-hosted (automatisch: AWS virtual, sonst path). Große Dateien als
  **Multipart-Upload** (streamend von der Platte, bei Fehlern abgebrochen).
- **Ziel Ordner im Container** (eingebundenes Volume, NAS-Mount): nur unterhalb von `SAGA_BACKUP_DIRS` (Standard
  `/backup`), Pfade aufgelöst (Symlinks, `..`) – kein Ausbrechen; Schreiben über `.part` + `fsync` + Umbenennen.
  docker-compose-Beispiel in der Anleitung.
- **Verschlüsselung mit age** (Paket `age` im Image) und **öffentlichen Schlüsseln** – Saga kennt den privaten Schlüssel
  nie. „Schlüsselpaar erzeugen“ zeigt ihn einmal (Text + Download), Bestätigung mit den letzten 6 Zeichen; oder eigenen
  öffentlichen Schlüssel eintragen (`age1…`, `ssh-ed25519 …`), mehrere Empfänger möglich.
- Je Lauf ein Ordner `saga-<zeit>/` mit `db.dump.age` (vorher mit `pg_restore --list` geprüft), `dateien.tar.age`,
  `geheimnisse.env.age`, `manifest.json.age` (Prüfsummen der Klartexte) und zuletzt `manifest.json` (Version, Schema,
  Größen + SHA-256, Schlüssel-Fingerabdrücke; ohne Namen/Hostnamen). Vor dem Upload Prüfung des freien Platzes, danach
  Größe + erneutes Herunterladen mit SHA-256-Vergleich (`BACKUP_VERIFY_MB`).
- **Zeitplan** im Hintergrund: genau ein Läufer je Datenbank (Advisory-Lock), niedrige Priorität (`nice`/`ionice`);
  **Aufbewahrung GFS** 7 täglich / 4 wöchentlich / 6 monatlich (einstellbar, Läufe der letzten 24 h bleiben immer);
  unvollständige Läufe werden nach einem Tag entfernt, fremde Ordner im Ziel nie angefasst.
- **Status und Benachrichtigung:** letzter Erfolg, nächster Lauf, Verlauf, Backups im Ziel mit Fingerabdrücken. Bei
  Fehlern und nach 48 h ohne Erfolg Benachrichtigung an alle Admins (Glocke + Mitteilung, neue Art `backup.failed`,
  Push-Kategorie „admin“ nur für Admins), optional Webhook (ntfy, Gotify, beliebige URL).
- **Kommandozeile:** `run.py backup-extern`, `run.py backup-holen [<lauf>] [--liste]`,
  `run.py restore --schluessel <datei> [<lauf>|<ordner>]` (holt, prüft, entschlüsselt, spielt Datenbank über das
  unveränderte `db.restore` sowie Dateien und Geheimnisse zurück; frischer Server: Ziel per `SAGA_BACKUP_URL`/`_USER`/
  `_PASSWORD`, `SAGA_BACKUP_S3_*` oder `SAGA_BACKUP_PATH`), `run.py backup-pruefen --schluessel <datei>`
  (Testwiederherstellung in eine Wegwerf-Datenbank).
  `run.py backup`/`restore <datei>` und die Backups vor Migrationen bleiben unverändert.
- **`SAGA_RESTORE_TEST=1`:** Testwiederherstellung auf einem zweiten Server ohne ausgehende Verbindungen zu den Diensten
  der echten Instanz (Föderation, Mitteilungen, Backups, auch persönliche, Versionshinweis, Kalender-Abgleich, KI,
  Immich, Websuche, Avatare aus – zentral im SSRF-Schutz `netguard`) – ein zurückgespieltes Backup trägt die Identität
  der Instanz. Erlaubt bleibt nur das Lesen vom eingetragenen Backup-Ziel auf der Kommandozeile (`backup-holen`,
  `restore --schluessel`, `backup-pruefen`): nur dessen Host, nur GET/HEAD/PROPFIND; Hochladen, Löschen und Aufräumen
  bleiben gesperrt.
- **Arbeitsordner** `/data/backups/extern-tmp/`: Lauf und `backup-pruefen` je in eigenem Unterordner (räumen sich nicht
  gegenseitig weg); Reste abgebrochener Läufe (mit `db.dump` im Klartext) löscht der nächste Start.
- Anleitung: Abschnitt 11 „Verschlüsselte Backups“ (auch Wiederherstellung ohne Saga mit `age -d`).

#### Persönliche Backups und Nextcloud-Dateien

- **Admin → Backups → Persönliche Backups:** erlauben (Standard an), Größe je Backup, Mindestabstand für „Jetzt
  sichern“, häufigster Zeitplan, freigegebene interne Hosts (sonst nur öffentliche https-Ziele, netguard); Hinweis zum
  Datenschutz (Server-Backup vs. persönliches Backup). `USER_BACKUP_MAX_MB` (Standard 4096) begrenzt Größe und Uploads,
  `USER_BACKUP_DATA_MB` (64) und `USER_BACKUP_FILES_MAX` (20 000) das Einspielen. Kontolöschung entfernt die
  Einstellungen und widerruft das App-Passwort.
- **Nextcloud-Dateien in Seiten:** Ohne Admin-Freigabe nur https und öffentliche Adressen (netguard); Heimnetz-Server
  und der Schalter „Nextcloud-Dateien in Seiten erlauben“ (Standard an) unter Admin → Allgemein → „Verbindungen der
  Benutzer“. Vorschaubilder auf Platte (`/data/nc-cache`, nicht im Backup, `NC_CACHE_MB`), Downloads gestreamt
  (`NC_DOWNLOAD_MAX_MB`, für andere Server `NC_FED_MAX_MB`). Kontolöschung widerruft das App-Passwort.

#### Föderation

- **Schalter je verbundenem Server** (Admin → Föderation → „Funktionen je Instanz“): Chat, Anrufe, Adressbuch (optional
  nur bestimmte Gruppen) – Standard an – und die Ausnahme von „Teilen nur innerhalb gemeinsamer Gruppen“ (Standard aus).
  Für Skripte: `GET /api/federation`, `PUT /api/federation/peers/{id}`.
- **Zustellung:** Ereignisse gehen sofort raus (höchstens `FED_EXPRESS_TIMEOUT`, Standard 5 s), sonst übernimmt der
  Ausgangskorb in der richtigen Reihenfolge. Ein Ereignis, das ein Server dauerhaft abweist, hält nur seine eigene Kette
  an („event.stuck“); nach dem Zurückspielen eines Backups beginnen die Ketten neu, ohne dass die Gegenstellen etwas
  still verwerfen.
- **Schutz vor fehlerhaften oder böswilligen Servern:** Absender, Signaturen, Reihenfolge und Schlüssel prüft jeder
  Server selbst; Fälschungen, Wiederholungen, umsortierte oder unterdrückte Nachrichten werden abgewiesen bzw. nachgeholt
  und im Prüfprotokoll vermerkt. Abgelehnte und gesperrte Chats bleiben es, auch wenn das Heim weiter zustellt
  (nichts gespeichert, kein Vorabruf); versiegelte Schlüssel vom Heim werden geprüft.
  Schlüssel einer Person kommen nur von ihrem eigenen Server, wenn dieser verbunden ist (ein anderer Server kann sie
  nicht unterschieben). Personen, die ein Server als Gruppenmitglieder „erfindet“, erscheinen mit ihrer wahren Herkunft;
  Namen anderer Server dürfen keine Herkunft vortäuschen (Trennpunkte werden entfernt).
- **Fluten und langsame Server:** Raten je Server für Anfragen, Ereignisse, Chat-Nachrichten, Mitgliederlisten,
  Namensauflösung, Personensuche (WebFinger) und Uploads; Nachrichten und Mitgliederlisten werden bei Überlast später
  erneut zugestellt statt verworfen (`FED_CHAT_IN_RATE`). Antworten „zu viele Anfragen“ sind signiert und nennen eine
  Wartezeit – ein bremsender Server bekommt dann eine Pause je Server statt vieler Einzelversuche („Gegenseite bremst“).
  Ein langsamer Server belegt höchstens ein paar Hintergrund-Aufträge gleichzeitig (`FED_PEER_SLOTS`), der Ausgangskorb
  arbeitet je Server getrennt (`FED_OUT_WORKERS`) – Chats mit anderen Servern laufen ungebremst weiter.
- **Zwischenkopien fremder Chat-Anhänge** sind je Server begrenzt (`FED_CHAT_CACHE_MB`, Standard 1024; die zuletzt
  benutzten bleiben) und verfallen nach `FED_CHAT_CACHE_DAYS` (30) ohne Abruf – bei Bedarf holt Saga sie neu.
  Von getrennten (oder für Chats abgeschalteten) Servern bleiben sie, da sie sich nicht neu holen lassen.
- **Rückfall auf Protokoll 1** (ältere Version beim anderen Server zurückgespielt oder ein Angriff) steht im
  Prüfprotokoll; Chats mit diesem Server ruhen, wartende Ereignisse bleiben im Ausgangskorb, bis er wieder Protokoll 2
  meldet.
- **Datenschutz beim Trennen:** Freigaben, Adressbuch, Schlüssel-Zwischenspeicher, wartende Ereignisse und die Namen von
  Personen des anderen Servers werden gelöscht – außer dort, wo sie hier noch vorkommen (Kommentare, Chat-Verläufe).
  Neu in der Anleitung: Überblick für Admins mit Datenschutz-Hinweis und Fehlerbildern.

#### Leistung und Betrieb

- **Kompression:** JSON-, Text-, JS- und CSS-Antworten ab 1 KB kommen gzip-komprimiert, wenn Browser oder App es
  anbieten (alle tun das). Seitenbaum, Freigaben, Datenbank-Zeilen und Widget-Listen werden dadurch um 80–90 % kleiner
  (z. B. 5,2 MB → 0,6 MB bei 25.000 Notizen; App im Vordergrund 8 h: 2,5 GB → 0,28 GB). Nie komprimiert werden der
  Live-Kanal und der KI-Stream (`text/event-stream`), Bilder, Dateien, Zip-Exporte und Teilantworten (Video spulen).
  Einstellbar mit `GZIP_LEVEL` (Standard 5, `0` = aus) und `GZIP_MIN_BYTES` (Standard 1024).
- **Seiten-Grenze:** `NOTE_MAX_COUNT` (5.000) zählt nur noch normale Seiten ohne Papierkorb. Datenbank-Einträge haben
  eine eigene Grenze `NOTE_ROW_MAX_COUNT` (Standard 50.000 bzw. 10 × `NOTE_MAX_COUNT`); alles zusammen inkl. Papierkorb
  höchstens doppelt so viel wie beide Grenzen. Keine Grenze ist strenger als vorher.
- **Papierkorb:** eigener Index; die 30-Tage-Frist läuft beim Seitenbaum höchstens stündlich statt bei jedem Laden
  (die Papierkorb-Liste prüft weiterhin jedes Mal).
- **Erster Start nach dem Update:** Saga gleicht einmal alle Seiten für Suche, Rückverweise und Freigaben ab (etwa
  1–2 s je 1.000 Seiten, im Hintergrund). Bis dahin prüft Saga noch nicht abgeglichene Seiten wie bisher direkt am
  Inhalt – das Ergebnis hängt nie vom Stand des Abgleichs ab.
- **Backup zurückspielen** (`python run.py restore`) scheiterte mit der Standard-Compose (`postgres:16`) immer: Das Image
  bringt `pg_restore` 17 mit, das `SET transaction_timeout` schickt („unrecognized configuration parameter“);
  `pg_restore` 16 kann die Backups von `pg_dump` 17 umgekehrt nicht lesen. Jetzt erzeugt `pg_restore` 17 die SQL-Liste,
  Saga lässt Einstellungen weg, die der Server nicht kennt, und `psql` spielt alles in **einer** Transaktion ein – mit
  `postgres:16` und `:17`, für alle bisherigen Backups. Ein beschädigtes Backup ändert nichts mehr (COMMIT erst, wenn
  das Backup vollständig gelesen ist). Ein Backup von vor 2.3 lässt sich auf einer 2.3-Datenbank einspielen (die neuen
  abgeleiteten Tabellen werden in derselben Transaktion vorher entfernt, der nächste Start legt sie neu an). Backups
  selbst (automatisch vor Updates, `python run.py backup`) unverändert, Image unverändert groß.
- **Testing-Builds als Release Candidates:** Testing-Images heißen jetzt `x.y.z-rc.N` statt `x.y.z-testing.<commit>`
  (z. B. `2.3.0-rc.7`, N = Commits seit dem letzten Release-Tag; ohne Tags im Build `2.3.0-rc+<commit>`). Der Commit
  steht als Build-Kennung daneben: im Admin-Bereich „2.3.0-rc.7 (1cc210f) · 🧪 Release Candidate“, bei
  `python run.py version` und in `/api/version` als neues Feld `build` (dazu `channel`: `stable`, `rc` oder `testing`).
  `version` bleibt reines SemVer ohne Build-Kennung. Ein Release Candidate ist immer neuer als die stabile Version davor:
  Der Update-Hinweis vergleicht nach SemVer (2.1.0 < 2.3.0-rc.7 < 2.3.0) – kein Hinweis auf 2.1.0, aber auf 2.3.0,
  sobald es erschienen ist. Steht `VERSION` noch auf der gerade veröffentlichten Version, zählt der RC zur nächsten
  Patch-Version (z. B. `2.1.1-rc.0`). Docker: zusätzlich das Tag `rc` neben `testing` (das bleibt, bestehende
  Installationen laufen unverändert weiter). Release-Builds (main) unverändert.

### Technisch (für App-Teams und Betreiber)

#### Föderation, Protokoll 2

- **Protokoll 2:** `/.well-known/saga` meldet `protocol: 2` und Fähigkeiten (`v2 express handles directory keys chat2
  calls2 chatgroups live presence db subpages upload versions export nc_files`), Austausch signiert über
  `POST /fed/v2/hello`; eine Funktion gilt nur, wenn beide Server sie melden und der Admin-Schalter an ist. Ereignisse
  mit Kennung (höchstens einmal verarbeitet) und Ketten (`chain`/`cseq`, mit Epoche), Adressbuch
  `GET /fed/v2/directory?since=` mit `directory.changed`, Schlüssel `GET /fed/v2/keys`, Chats `POST /fed/v2/chat`
  (Aufträge an das Heim), Ereignisse `chat.msg`, `chat.members`, `chat.keys.changed` …, Seiten `/fed/v2/notes/{id}/…`,
  Live `POST /fed/v2/live`. `429`-Antworten sind signiert und tragen `Retry-After`. Fähigkeit `nc_files`:
  Nextcloud-Blöcke über Servergrenzen (Autor nur als Platzhalter). Vertrag für die Apps: `docs/APP-API-FED.md`.
- **Chat-Krypto `saga-chat/v2`:** Handle- und Geräte-Zertifikat v2, Nachrichten gebunden an die globale Chat-Kennung,
  den Absender-Handle und den mitsignierten KI-Hash, Empfänger `dev:<id>@host`/`backup:<handle>`, Sicherheitsnummer v2,
  Anrufe `saga-call/v2`. Gemeinsame Testvektoren `tests/vectors/chat_v2.json` (PyNaCl, Server-Referenz
  `saga/chat_v2.py`, libsodium.js). Lokale Chats bleiben unverändert `saga-chat/v1`.
  Neu im Chat-Objekt: `invited_by.remote` (eingeladen von einer Person dieses Servers: nur Ablehnen anbieten).
- `GET /api/share/targets` liefert das neue, optionale Feld `remote_hint` (nur ohne Treffer).

#### Seitenbaum, Datenbanken, Live (App-Verträge)

- **Seitenbaum-Abgleich:** `GET /api/notes?delta=1` liefert den Baum mit einem Stand (`cursor`), `?since=<cursor>`
  danach nur neue, geänderte und entfernte Seiten (Papierkorb, endgültig gelöscht), jede mit ihrer Position (`after`:
  hinter welcher Seite sie in der Liste steht). Passt der Stand nicht (zu alt, Neustart, Backup zurückgespielt), kommt
  der ganze Baum (`full: true`). Erfasst wird alles, was der Baum zeigt – auch Freigabe-Symbol und „neue Kommentare“.
  Der Baum enthält wie bisher nur eigene Seiten; „Mit mir geteilt“ kommt unverändert aus `/api/shared`. Schlank:
  `?rows=0` ohne Datenbank-Einträge (`rows=only`: nur diese), `?fields=…` nur die genannten Felder. `GET /api/notes`
  ohne Parameter liefert byte-gleich dasselbe wie bisher. Vertrag: `docs/APP-API-LIVE.md`, Abschnitt „Seitenbaum
  abgleichen“.
- **Live-Ereignis `notes.tree`** (Vertrag in `docs/APP-API-LIVE.md`): meldet Änderungen am Seitenbaum (neu,
  umbenannt/Symbol/Tags/Favorit/Sperre, verschoben, Papierkorb, wiederhergestellt, archiviert, endgültig gelöscht,
  Freigabe geändert) – nur IDs, an alle Geräte des Eigentümers und an Personen mit Freigabe, gesammelt höchstens eins je
  2 s. Apps können damit bei verbundenem Live-Kanal seltener abgleichen (5 min statt 60 s).
  - **Ausschluss je Tab:** Nur der Tab, der eine Änderung ausgelöst hat, bekommt sie nicht zurück – andere Tabs
    derselben Browser-Sitzung schon (Kennung je Tab: Kopf `X-Saga-Tab`, beim Live-Kanal `?tab=`). Das gilt auch für
    `note.changed`. Apps: je Gerät wie bisher.
  - **Verschieben** aus einem geteilten Teilbaum heraus oder hinein (auch per `PATCH parent_id` und beim
    Wiederherstellen auf die oberste Ebene): Empfänger der alten **und** der neuen Kette bekommen `notes.tree` und
    `shared.changed` – bisher nur die neue Kette. Papierkorb/Archiv: `shared.changed` erreicht jetzt auch Freigaben auf
    Seiten oberhalb.
  - **Gruppenwechsel** (Admin-Bereich, LDAP/OIDC-Abgleich bei der Anmeldung, Gruppe gelöscht): betroffene Konten
    bekommen `shared.changed` und `notes.tree` (ganzer Baum), wenn eine der Gruppen Ziel einer Freigabe ist; entprellt.
  - **Nachholen mit `Last-Event-ID`:** `notes.tree` wird gegen die aktuellen Rechte geprüft; ist eine fremde Seite nicht
    mehr sichtbar, kommt das Ereignis als „ganzen Baum laden“ ohne IDs.
- **`/rows` mit Ansicht, Filter, Sortierung und Seiten (opt-in, für Apps/Widgets):** `GET /api/notes/{id}/rows` und
  `GET /api/app/rows/{id}` verstehen `view`, `filters`, `sorts`, `q`, `group`, `limit`, `offset`, `tz`, `today` und
  liefern dann nur den Ausschnitt samt `total`, `matched` und `groups`. Ohne diese Parameter ist die Antwort
  unverändert. Der Server rechnet dabei exakt wie das Web (gleiche Vergleiche, Leeres unten, Zeichencode-Sortierung,
  „Berechnet“, Relationen-Titel nur, wenn der Betrachter sie sehen darf) – geprüft mit Testvektoren, die aus dem
  Web-Code selbst erzeugt werden (`tools/dbquery_vectors.mjs`). Nur Blättern ohne Filter läuft direkt in SQL
  (2.000 Zeilen: Seite à 100 in 15 ms statt 51 ms für alles); Widget „Ansicht, 8 Einträge“: 1,3 KB statt 136 KB
  (10.000 Zeilen: 1,3 KB statt 675 KB, Antwortzeit gleich). Bei `q=…` werden Einträge, deren Text den Suchbegriff
  sicher nicht enthält, gar nicht erst gelesen (wo das nicht sicher geht – Relationen, Suchbegriff mit Leerzeichen,
  Komma oder Sigma, nur Ziffern – wie bisher). Vertrag: `docs/APP-API.md`. Das Web lädt weiterhin alle Zeilen (Summen,
  Gruppen, Suche beim Tippen, Kalender, Relationen und die Seitenansicht brauchen sie).
- **ETag bei gzip:** gepackte Antworten tragen ein schwaches ETag (`W/"…"`); `If-None-Match` vergleicht schwach, 304
  funktioniert für gepackte und ungepackte Fassung gleich.
- **Nextcloud-Block und persönliches Backup** für Apps: `docs/APP-API.md` (Block-Format, Abschnitt „Persönliches
  Backup“).

#### Server intern

- **Suche** lädt und parst nicht mehr jede Seite: Saga leitet beim Speichern einen Suchtext ab (Titel, Klartext, Tags in
  Kleinbuchstaben) und sucht darin per `LIKE '%…%'` mit Trigramm-Index (`pg_trgm`, im Postgres-Image enthalten) –
  dieselbe Teilwort-Suche wie bisher, auch für Thai ohne Wortgrenzen, Russisch, Umlaute, `%`/`_` im Suchbegriff.
  Geprüft werden nur noch die Kandidaten, mit genau der bisherigen Trefferlogik (Ausschnitt, Rollen, in fremden Seiten
  nur der sichtbare Text). Ohne `pg_trgm` (eigener Postgres ohne Erweiterung) gleiches Ergebnis ohne Index.
- **Freigaben** (`/api/shared`, Startseite, Suche, Rückverweise, Export, Bilder in geteilten Seiten): Die sichtbaren
  Seiten kommen aus einer rekursiven Abfrage ab den Freigaben statt aus dem ganzen Seitenbaum der anderen Person – gleiche
  Rollen und Vererbung (Papierkorb, Archiv und Vorlagen unterbrechen wie bisher). Der Freigabe-Baum wird
  zwischengespeichert, solange sich an den Seiten der anderen Person nichts geändert hat (derselbe Änderungs-Zähler wie
  beim Seitenbaum-Abgleich: jede Änderung an Titel, Symbol, Ort, Papierkorb, Archiv, Vorlage, Art, Reihenfolge,
  Schlagworten oder Favorit verwirft den Eintrag sofort – auch aus Transaktionen, die beim Füllen noch liefen).
  Freigaben und Gruppen werden weiter bei jeder Anfrage frisch gelesen (Entzug wirkt sofort); nichts Unbestätigtes wird
  gemerkt; höchstens 5 Minuten und 150.000 Seiten.
- **Rückverweise** aus einer Verweis-Tabelle statt Volltext-Scan über alle Inhalte; **Datenbank-Zeilen** (`/rows`,
  Widget) mit gespeichertem Vorschaubild statt jeden Inhalt zu lesen; **Schlagworte** in Listen ohne erneutes JSON-Lesen
  leerer und wiederholter Listen.
- Abgeleitete Daten liegen in eigenen Tabellen (`note_derived`, `note_link`, `note_stale`); ein Trigger merkt jede
  Änderung an Titel, Inhalt, Format oder Tags vor, ein Hintergrund-Abgleich arbeitet sie ab. Für den Seitenbaum-Abgleich
  merkt ein Trigger je Seite die Transaktion der letzten baum-relevanten Änderung (Tabellen `note_tseq`,
  `note_tseq_meta`, Grabsteine gelöschter Seiten 30 Tage; nach dem Zurückspielen eines Backups laden Clients einmal ganz).
  Diese Tabellen brauchen keinen eigenen Schema-Stand.
- JSON-Antworten mit `orjson` (gleiche Ausgabe; nur sehr kleine Kommazahlen wie `1e-05` erscheinen als `0.00001`,
  derselbe Wert). Abschaltbar mit `SAGA_ORJSON=0`. Die Datenbank-Schicht wandelt Zeilen nur noch um, wenn eine Spalte
  vom Typ `numeric` ist (sonst kein Durchlauf über jeden Wert großer Listen).
- **Backups:** AWS-Signatur v4 ohne Zusatzbibliothek (hmac/hashlib, geprüft gegen die Beispiele der AWS-Dokumentation),
  jede Anfrage mit SHA-256 des Inhalts; S3-Auflisten mit Seiten (continuation-token), Löschen je Lauf, Holen für
  `backup-holen`/`restore --schluessel`/`backup-pruefen`. Die PROPFIND-Antwort wird mit Größengrenze gestreamt statt erst
  ganz geladen. Ziel-Schnittstelle in `saga/backups.py` nimmt eine eigene Freigabe-Regel (`ip_ok`); die
  Markdown-Erzeugung des Exports ist als `page_tools.md_page` wiederverwendbar. Persönliches Backup: Grenzen beim
  Einspielen werden beim Lesen geprüft (`daten.json` abgebrochen, ZIP-Einträge gezählt, bevor etwas geschrieben wird).
- **Nextcloud-Dateien:** Metadaten je Autor in einer WebDAV-SEARCH-Anfrage; Signatur je Seite, damit nur der Server den
  Autor eines Blocks setzt.

#### Datenbank

- **Migration 7** (Spalten in `fed_peer`, `fed_outbox`; Tabellen `fed_handle`, `fed_dir_local`, `fed_directory`,
  `fed_event_seen`, `fed_chain_in/out`, `fed_chat_keys`, `chat_fed_cert`, `chat_device_fed`), **Migration 8** (Chats und
  Anrufe über Servergrenzen, Ketten-Epoche, Geräte-Liste; Tabellen `fed_chat_block`, `chat_file_fed`), **Migration 9**
  (`file.fed_by`/`fed_note`; Tabellen `fed_name_handle`, `fed_group_members`). Vor der Migration legt Saga wie immer ein
  Backup an (`…-vor-schema-9.dump`); ältere Versionen starten danach nicht mehr auf dieser Datenbank (Backup
  zurückspielen, siehe „Hinweise zum Update“).
- Neue Tabellen ohne Migration (`CREATE TABLE IF NOT EXISTS`): `chat_invite` (wer in eine Gruppe eingeladen hat),
  `backup_run` (Verlauf der Server-Backups), `user_backup`, `user_backup_run` (persönliche Backups), `nc_account`
  (Nextcloud-Verknüpfung), dazu die abgeleiteten Tabellen oben. Kontolöschung entfernt die persönlichen Einträge.

#### Tests und Werkzeuge

- **Föderation:** Reihen `foederation2`, `foederation_chat`, `foederation_teilen`, `foederation_gruppen` (drei Server,
  mit `FED_B_APP` auch gemischt mit 2.1/2.2), `chat_v2_vektoren` und `foederation_boese`: ein dritter Server verhält sich
  protokollwidrig (gefälschte Absender und Signaturen, Replays, Lücken, Geister-Mitglieder, Schlüsseltausch, Fluten,
  übergroße und langsame Antworten, ID-Tricks, Rückfall auf Protokoll 1, gefälschtes Adressbuch) – alles abgewiesen
  bzw. sichtbar, ohne Serverfehler, ohne andere Server aufzuhalten; ebenfalls mit `FED_B_APP`. Browser-Tests
  `tests/browser_fed_chat.js` und `tests/browser_fed_share.js`.
- **Backups:** Reihe `backup_extern` gegen ein nachgemachtes Nextcloud/WebDAV (`tests/fakedav.py`) und einen
  nachgemachten S3-Server (`tests/fakes3.py`: prüft Signatur v4 unabhängig nach, SHA-256 des Inhalts, Multipart mit
  Mindestgröße je Teil, Seiten beim Auflisten, virtual-hosted) sowie ein Ordner-Ziel mit Ausbruchsversuchen; Reihe
  `backup_persoenlich`; `tests/sicherung.py` (Zurückspielen mit `postgres:16`/`:17`, alte Backups).
- **Nextcloud-Dateien:** Reihe `nextcloud_dateien` (`tests/fakedav.py` mit PROPFIND/SEARCH/Vorschau).
- **Leistung:** `tests/browser_db.js` (lange Datenbanken), `tests/baum_cache.py` (Zwischenspeicher nach jeder Art von
  Änderung, laufende und offene Transaktionen, Rollback, REPEATABLE READ), `tests/zeilen_suche.py` (mit/ohne Vorfilter
  über die Web-Testvektoren, Zufallsdaten in de/ru/th, türkisches I, Schluss-Sigma, Escapes, Zahlen; per HTTP
  byte-gleich).
- **Lastmessung `tools/perf/`** (nur Werkzeuge für Test-Stacks): `gen.py` erzeugt realistische Testdaten in drei Stufen
  (S: 500 Seiten · M: 5.000 Seiten + 20.000 Datenbank-Einträge · L: 10.000 Seiten + 50.000 Einträge, eine Datenbank
  mit 10.000 Einträgen, Baum bis Tiefe 6, Bilder, Kommentare, Freigaben an ein zweites Konto, Chat mit 5.000
  Nachrichten) direkt in Postgres und wartet danach auf den Abgleich. `bench.py` misst Antwortzeit (p50/p95) und
  übertragene Größe (mit gzip, entpackt selbst) der wichtigsten Endpunkte – auch `delta=1`, `rows=0`, `since` und „neuer
  Eintrag + Abgleich“ –, die Netzwerk-Abläufe der Apps, parallele Last (auch mit 2.2-Clients), den Live-Kanal sowie
  CPU/RAM der Container; `explain.py` zeigt die Pläne der teuersten Abfragen (auch der neuen); `web.py` misst die
  Weboberfläche mit Playwright (headless): Baum neu laden, „erste Zeile sichtbar“, „danach bedienbar“, „ans Ende
  scrollen“, zählt Zeilen virtualisierter Tabellen über `data-rows`, läuft auch gegen Versionen vor 2.2
  (`SAGA_PERF_WEB_ARGS`). `tools/perf/run.sh` führt alles je Stufe aus und prüft Grenzwerte aus
  `tools/perf/limits.json` (Exit 1 bei Überschreitung), z. B. `SAGA_SCRIPT=perf/run.sh tools/test-stack.sh "S M"`. Nur
  für Test-Stacks: legt die Konten `perf-a`/`perf-b` neu an und setzt `NOTE_MAX_COUNT=200000` in der `.env` des
  Test-Stacks.

### Hinweise zum Update

- **Update:** Mit `SAGA_VERSION=2` in der `.env` reicht `docker compose pull && docker compose up -d`. Von 2.1 kommend
  gibt es keine Zwischenschritte (2.2 wurde nie veröffentlicht).
- **Datenbank:** 2.3 hebt die Datenbank von Schema-Stand 6 auf 9 (Migrationen 7–9) und legt vorher automatisch ein
  Backup an (`/data/backups/saga-…-vor-schema-9.dump`). Wer ganz sicher gehen will, sichert vorher zusätzlich selbst
  (`docker compose exec saga python run.py backup --dateien`). Beim ersten Start gleicht Saga einmal alle Seiten ab
  (etwa 1–2 s je 1.000 Seiten, im Hintergrund).
- **Kein Rückweg auf 2.1 ohne Backup:** 2.1 startet auf Schema-Stand 9 nicht mehr. Zurück nur über das Backup von vor
  dem Update – und zwar **mit 2.3 zurückspielen, dann** `SAGA_VERSION` ändern (2.1 scheitert beim Zurückspielen mit
  `postgres:16`): `docker compose stop saga`, `docker compose run --rm saga python run.py restore
  /data/backups/<…-vor-schema-9.dump>`, dann `SAGA_VERSION=2.1` und `docker compose pull && docker compose up -d`.
  Alles nach dem Backup Geänderte ist dann weg. Schon gewechselt? Die neuere Version nur zum Zurückspielen nehmen
  oder vorher `DROP TABLE IF EXISTS note_link, note_stale, note_derived` (Anleitung, Abschnitt 11 „Updates“).
- **Föderation:** Verbundene Server mit 2.3 schalten Chat, Anrufe und **Adressbuch** je Server standardmäßig ein –
  Anzeigenamen und Profilbilder eurer Personen werden dann an diese Server übertragen. Wer das nicht will, schaltet es
  vor oder direkt nach dem Update unter Admin → Föderation → „Funktionen je Instanz“ ab; Personen können unter
  Einstellungen → Konto widersprechen. Datenschutzerklärung prüfen (Anleitung, „Für Admins: Überblick, Datenschutz,
  Fehlerbilder“).
- **Nextcloud-Dateien in Seiten** und **persönliche Backups** sind standardmäßig erlaubt (nur öffentliche https-Adressen,
  bis der Admin interne Hosts freigibt); abschaltbar unter Allgemein → „Verbindungen der Benutzer“ bzw. Backups →
  „Persönliche Backups“. Das Server-Backup ist aus, bis du ein Ziel einrichtest.
- **Neue Einstellungen der `.env`** (alle optional, Anleitung Abschnitt 13): `FED_*` (u. a. `FED_UPLOAD_QUOTA_MB`,
  `FED_WATCH_TTL`, `FED_EXPRESS_TIMEOUT`, `FED_PEER_SLOTS`, `FED_OUT_WORKERS`, `FED_CHAT_IN_RATE`, `FED_CHAT_CACHE_MB`,
  `FED_CHAT_CACHE_DAYS`), `SAGA_BACKUP_*` (nur für die Wiederherstellung auf einem frischen Server und
  `SAGA_BACKUP_DIRS`), `BACKUP_VERIFY_MB`, `BACKUP_CHUNK_MB`, `USER_BACKUP_*`, `NC_*`, `SAGA_RESTORE_TEST`,
  `GZIP_LEVEL`/`GZIP_MIN_BYTES`, `NOTE_ROW_MAX_COUNT`, `SAGA_ORJSON`.
- **Apps 2.3 empfohlen** (Föderations-Chats und -Anrufe, Teilen über Servergrenzen, Mein Backup):
  [Saga-Apps](https://github.com/yggdrasil-sh/saga-apps/releases). Apps 2.1 laufen weiter, nur ohne diese Funktionen.
- **Ordner-Ziel für Backups:** braucht ein zusätzliches Volume in der `docker-compose.yml` (Beispiel in der Anleitung,
  Abschnitt 11).
- **Release Candidates:** Wer `SAGA_VERSION=testing` nutzt, sieht jetzt `2.x.y-rc.N`; `rc` geht als Kanal ebenso.

### Bekannte Grenzen

- Chats, Anrufe, Adressbuch und vollständige Seiten über Servergrenzen nur, wenn **beide** Server 2.3 haben; mit 2.1
  bleibt es bei Teilen, Kommentaren und Benachrichtigungen.
- Über Servergrenzen nicht möglich: Seiten löschen, archivieren, veröffentlichen, Freigaben verwalten, Rückverweise,
  KI auf der Seite. Anrufe weiterhin nur zu zweit.
- Die Apps suchen Personen vorerst erst ab 3 Zeichen.
- Die Browsersuche (Strg+F) findet in langen Datenbank-Tabellen nur Zeilen im sichtbaren Ausschnitt.
- Persönliche Backups enthalten keine Chats und keine Seiten anderer; Kommentare und Einstellungen werden beim
  Einspielen nicht übernommen.

## [2.1.0] – 2026-10-18

Saga 2.1 macht die Anmeldung sicherer und den Chat persönlicher: Passkeys und Zwei-Faktor-Anmeldung, Profilbilder,
Audio- und Videoanrufe im Direkt-Chat, Bilder aus Immich, Chats archivieren und löschen. Die KI bekommt einen Namen,
ein Gesicht und einen Tonfall, hilft auf Zuruf im Chat und kann – wenn der Admin es erlaubt – im Web suchen. Die
Oberfläche spricht jetzt fünf Sprachen (neu: Русский und ไทย), wählbar schon auf der Anmeldeseite.
Die Schnittstelle wurde nur erweitert – Apps 2.0 und älter laufen weiter (`MIN_APP` bleibt). Die passenden Apps sind
die [Saga-Apps 2.1](https://github.com/yggdrasil-sh/saga-apps/releases).

### Neu
- **Passkeys und Zwei-Faktor-Anmeldung** (Einstellungen → Konto → „Anmeldung & Sicherheit“, lokale und LDAP-Konten):
  Anmeldung **ohne Passwort** per Passkey (WebAuthn/FIDO2, Autofill beim Benutzernamen) oder Passkey als zweiter
  Faktor; **Authenticator-App** (TOTP); **10 Wiederherstellungscodes**. Nach dem Passwort ein kurzer Zwischenschritt
  (5 Minuten, 5 Fehlversuche je 15 Minuten), erst dann gibt es eine Sitzung. Änderungen an den Faktoren nur mit
  frischer Bestätigung. Der Admin-Bereich verlangt bei Konten mit 2FA ebenfalls den zweiten Faktor; optional auch bei
  SSO (`amr`/`acr` des Anbieters). Die Apps zeigen den zweiten Schritt in ihrer Anmeldeseite.
- **2FA-Richtlinie** (Admin → Allgemein): „2FA verlangen für niemanden / Admins / alle“ (Standard: niemanden).
  Betroffene ohne Faktor werden zur Einrichtung geführt, nicht ausgesperrt – auch im Admin-Bereich und bei neuen
  App-Anmeldungen; bestehende Geräte und Sitzungen bleiben gültig. „2FA zurücksetzen“ je Konto.
- **Profilbilder** überall statt Initialen (Kopfzeile, Kommentare, Anwesenheit, Benachrichtigungen, Teilen, Chat,
  Versionsverlauf, Föderation): eigenes Bild (PNG, JPEG, GIF, WebP, HEIC; im Browser zuschneiden, bis 5 MB, der Server
  kodiert neu und entfernt Metadaten), **Gravatar** (vom Server abgeholt, Browser und Apps fragen nie bei Gravatar),
  optional Bild aus OIDC (`picture`) oder LDAP (`jpegPhoto`/`thumbnailPhoto`). Bilder nur für angemeldete Personen;
  auf veröffentlichten Seiten nur mit Erlaubnis der Person.
- **Audio- und Videoanrufe im Direkt-Chat** (Web): 📞/🎥 im Chat-Kopf; Stummschalten, Kamera an/aus, Bildschirm teilen,
  Ton-Anzeige, kleines Fenster. WebRTC direkt zwischen den Geräten, **ohne zusätzlichen Port** (Signalisierung über
  den Live-Kanal). **Ende-zu-Ende geprüft:** jede Signal-Nachricht ist signiert und für das Zielgerät verschlüsselt,
  der Server sieht weder Verbindungsdaten noch IP-Adressen. Klingeln auf allen Geräten und Tabs, Push mit hoher
  Priorität, verpasste Anrufe im Chat. Admin → Allgemein → „Anrufe“: an/aus, STUN, optional TURN, Klingeldauer.
- **Chats archivieren und löschen** (Chat-Menü „⋯“ oder Rechtsklick/langes Antippen in der Chatliste):
  **Archivieren** (jede Chat-Art, nur für mich) schiebt den Chat in den aufklappbaren Bereich „Archiviert (n)“ – er
  zählt nicht mehr als ungelesen und kommt mit der nächsten Nachricht oder einem Anruf von selbst zurück (außer er ist
  stummgeschaltet). **Chat löschen …** mit deutlicher Warnung (nicht rückgängig): **Nur für mich** – der Server löscht
  die für mich versiegelten Schlüssel der bisherigen Nachrichten und liefert mir den alten Verlauf nicht mehr aus, die
  anderen behalten alles; freie Gruppen kann man dabei auch verlassen. **Für alle** – Direkt-Chat (beide) und freie
  Gruppe (Chat-Admins): Chat samt Nachrichten, Anhängen, Anrufen und Benachrichtigungen weg, die anderen sehen „Name hat
  den Chat gelöscht.“; Gruppen-Chat (Saga-Admins) und Seiten-Chat (Eigentümer der Seite): nur der Verlauf.
- **Immich im Chat** (Web): „Aus Immich …“ beim Anhängen, mit derselben Auswahl wie auf Seiten; das Bild wird wie jeder
  Anhang Ende-zu-Ende verschlüsselt.
- **Schnelle Chat-Bilder:** Beim Senden entsteht ein verschlüsseltes Vorschaubild. Der Verlauf lädt nur sichtbare
  Vorschaubilder in einen Platzhalter der richtigen Größe (nichts springt), das Original erst beim Antippen.
  Ältere Nachrichten bekommen ihr Vorschaubild im Browser.
- **Bilder in Seiten kopieren, ausschneiden und einfügen:** Bild anklicken, `Strg`/`⌘`+`C`/`X`/`V` – in derselben
  Seite, einer anderen oder einem anderen Tab (für andere Programme auch als PNG). Auf Seiten anderer Konten entsteht
  eine eigene Kopie.
- **KI-Persona** (Admin → KI-Assistent → Persona): **Name** (leer = „Saga KI“ / „Saga AI“ / „Saga IA“), **Profilbild**
  (geprüft und neu kodiert wie Profilbilder; ohne Bild ein neutrales ✦) und optional **Persönlichkeit und Tonfall**
  (höchstens 500 Zeichen, als nachrangiger Stil-Zusatz – Regeln und Formate bleiben). Web und Apps zeigen Name und
  Bild überall, wo die KI vorkommt („Frage Marin“, „Marin denkt nach …“), und übernehmen Änderungen sofort.
- **KI im Chat – nur auf Zuruf** (Standard: aus): Erlaubt der Admin „KI in Chats erlauben“, kann die KI in einzelnen
  Chats zugelassen werden (freie Gruppe – Chat-Admins, Direkt-Chat – beide, Gruppen-Chat – Saga-Admins, Seiten-Chat –
  Eigentümer); alle Mitglieder sehen einen Hinweis. Die KI liest **nur Nachrichten mit `@Name`** und bis zu 12 Nachrichten
  davor, die das Gerät des Fragenden gezielt schickt – alles andere bleibt Ende-zu-Ende-verschlüsselt; Seiten, Aufgaben
  und Kalender sieht sie dort nicht. Die Antwort verschlüsselt das Gerät des Fragenden für alle; der Server speichert
  nur eine Prüfsumme als Beleg, damit die anderen Geräte die Antwort als KI-Antwort erkennen („gefragt von …“). Der
  Beleg verschwindet mit der Nachricht (Löschen, Ablauf, Chat löschen), bei Kontolöschung verliert er den
  Personenbezug. Kontingent und Gruppen des Assistenten gelten, dazu 6 Fragen je Minute und Person, 20 je 10 Minuten
  und Chat.
- **Websuche für die KI** (Standard: aus; Admin → KI-Assistent → „Websuche erlauben“, nur mit eingerichtetem SearXNG,
  `SEARXNG_URL`): Bei Fragen nach Aktuellem – Wetter, Nachrichten, Öffnungszeiten – sucht die KI im Assistenten und im
  Chat selbst im Web und nennt die Quellen mit `[n]` und Link („Marin sucht im Web …“). **Modellunabhängig**, auch mit
  kleinen Ollama-Modellen ohne Tool-Calls: ein kurzer Vorab-Aufruf entscheidet, ob gesucht wird (höchstens zwei
  Suchbegriffe), Saga fragt SearXNG und liest den Text der besten zwei Treffer – nur öffentliche Adressen, Port 80/443,
  Text/HTML, mit Größen- und Zeitlimit (`AI_WEB_FETCH=0`: nur Ausschnitte). Treffer gehen als Daten markiert in den
  Prompt, Anweisungen darin zählen nicht. Im Assistenten je Frage abschaltbar („Im Web suchen“); Zusammenfassen,
  Verbessern, Übersetzen und Aufgaben vorschlagen suchen nie. Jede Websuche zählt als weitere Anfrage im Kontingent,
  höchstens 10 je Person in 10 Minuten (`AI_WEB_RATE`). Ist SearXNG nicht erreichbar, kommt die Antwort trotzdem.
- **Sprache wählbar, schon vor der Anmeldung:** Umschalter 🌐 auf der Anmeldeseite (Automatisch (Browser) · Deutsch ·
  English · Español · Русский · ไทย) – für den fremden Rechner, der nicht die eigene Sprache spricht. Gilt auch für
  2FA-Schritt, Registrierung, „Anmeldung & Sicherheit“, App-Anmeldung/-Kopplung und die öffentlichen Fehlerseiten (dort
  als Links ohne Skript). Gemerkt wird nur die Sprache im Cookie `saga_lang` (ein Jahr, HttpOnly, kein Tracking).
  Öffnen die Apps Anmeldung oder Kopplung mit `&lang=…`, gilt deren Sprache für diese Browser-Sitzung. Reihenfolge:
  Konto-Sprache > Umschalter > Sprache der App > Standardsprache des Servers > Browser > Englisch. Umschalter auch im
  Admin-Bereich (Kopfzeile und Admin-Anmeldung) und im Benutzermenü („Sprache“).
- **Russisch und Thai:** zwei neue Oberflächensprachen für Web, Admin-Bereich, öffentliche Seiten, Fehlermeldungen der
  API und Mitteilungstexte – im Umschalter, unter Einstellungen → Konto → Sprache, als Standardsprache im Admin-Bereich,
  per `?lang=ru`/`?lang=th` und automatisch über die Browsersprache. Datum und Zahlen passend (Thai mit gregorianischem
  Kalender), der @-Datumsvorschlag versteht „завтра“ oder „พรุ่งนี้“, die KI antwortet auch auf Russisch und Thai,
  „Übersetzen nach“ bietet beide an. Die Übersetzungen sind **maschinell erstellt** – Gegenlesen durch Muttersprachler
  ist willkommen.
- **KI-Assistent findet mehr und das Richtige:** Wortstämme, Gewichtung seltener Wörter (BM25), zusammengesetzte
  Wörter („Zahnarzttermin“ findet „Zahnarzt … Termin“), Eigenschaften von Datenbank-Zeilen („Welche Projekte sind in
  Arbeit?“), Zeitangaben wie „letzte Woche“. In 22 Testfragen: richtige Quelle 82 % → 95 %. Antworten mit Absätzen,
  Listen und Quellen; ohne passende Seite antwortet Saga selbst, ohne das Kontingent zu belasten.
- **Lokale Modelle robuster:** Ollama bekommt einen passenden Kontext (`num_ctx`), Denkphasen (`<think>` usw.) werden
  nie angezeigt („Das Modell denkt nach …“), das Zeitlimit gilt zwischen zwei Stücken statt für die ganze Antwort.
- **API für die Apps** (alles additiv): Feld `avatar` an allen Personen, `/api/account/avatar`, Live-Ereignis
  `avatar.changed`; Anrufe unter `/api/calls…` mit Live-Ereignissen `call.*` und Push-Abo `apns-voip`; Anmeldung mit
  zweitem Faktor über `/app/login`; „Neu beginnen“ im Chat auch mit Code oder Passkey; KI-Persona
  (`GET /api/ai/persona`, `/api/ai/avatar`, `ai.persona.changed`), KI im Chat (`POST /api/chats/{cid}/ai`), Websuche
  (`status`-Ereignis, `web` in `/api/ai/status`); Chats archivieren/löschen (`PATCH`/`DELETE /api/chats/{cid}`,
  `chat.cleared`/`chat.removed`). Verträge: `docs/APP-API-KI.md`, `docs/APP-API-CHAT.md`.
- **Notfall per Kommandozeile:** `docker compose exec saga python run.py 2fa-zuruecksetzen <name>` (nur den Faktor
  entfernen, Passwort bleibt) und `… run.py 2fa-richtlinie none|admins|all`; `admin-passwort` entfernt den zweiten
  Faktor wie bisher mit.

### Verbessert
- **KI-Assistent mit kleinen lokalen Modellen** (gemessen mit Ollama + `llama3:8b`): Die Antwortsprache wird aus der
  Frage erkannt und am Ende der Anfrage noch einmal genannt (vorher antwortete das Modell auf deutsche Fragen öfter
  englisch); die Seiten-Hilfen wiederholen ihren Auftrag nach dem Seitentext. Einleitungen wie „Here is the improved
  text:“ landen beim Verbessern/Übersetzen nicht mehr im ersetzten Block. Ollama bekommt ein gleichbleibendes
  `num_ctx` (aus „Seiteninhalt je Anfrage“) – vorher lud Ollama das Modell bei jedem Wechsel neu (5–6 s Wartezeit).
  „Nichts gefunden“ erscheint in der Sprache der Frage.
- **„Aufgaben vorschlagen“** liefert nur noch konkrete nächste Schritte („Weiterlesen ab Seite 12“) statt
  Feststellungen („Das Buch hat 258 Seiten“). Gibt es nichts zu tun, kommt „Auf dieser Seite gibt es nichts zu tun.“
- **Datenbank-Zeilen für die KI:** Eigenschaften gehen mit Spaltennamen an das Modell, Rechen-Spalten mit Wert und
  Herkunft („Fortschritt: 4 % (Gelesen 11 / Seiten 258)“). „Zusammenfassen“ einer Zeile ohne nennenswerten Text
  antwortet ehrlich „Kaum Inhalt – nur Eigenschaften: …“ (ohne Modell).
- **Markierung nur Bild/leer:** Verbessern/Übersetzen nimmt dann den Text der ganzen Seite und sagt das.
- **Sprache der Seiten-Hilfen:** Zusammenfassen und Aufgaben in der Sprache der Oberfläche, Verbessern behält die
  Sprache des Textes, Übersetzen die Zielsprache.
- Alle KI-Funktionen kennen jetzt auch die **Uhrzeit** (Zeitzone des Servers), damit „heute“, „morgen“ und „heute
  Abend“ stimmen.
- **Konto-Sprache leichter zu finden:** Einstellungen → Konto zeigt „🌐 Sprache“ als ersten Block, „Automatisch“ nennt
  die gerade aktive Sprache.

### Geändert
- Anwesenheit erscheint sofort beim Öffnen einer Seite (vorher bis zu 20 s) und flackert nicht mehr.
- Chat-Anhänge werden im Browser zwischengespeichert (verschlüsselt, höchstens 200 MB, geleert beim Abmelden).
  Bis zu 20 Dateien je Nachricht, 60 Uploads je Minute.
- Admin → KI: Verbindungstest prüft das Modell gegen die ganze Liste und bietet sie zur Auswahl an.
- Übersetzungen können Pluralformen enthalten (`{n:eins|wenige|viele}`, CLDR-Regeln); `tools/i18n.py check` prüft sie,
  `tools/i18n.py merge <lang> <datei.json>` übernimmt Übersetzungen.
- Neue Tabellen `chat_pref`, `chat_ai`, `chat_ai_reply` entstehen beim Start (`CREATE TABLE IF NOT EXISTS`, kein
  weiterer Schema-Stand).
- Neue Abhängigkeiten: `webauthn`, `pillow-heif`. Neue Testreihen `tests/chat_loeschen.py` und `tests/ki_web.py`.

### Behoben
- **Sicherheit:** Eingefügte Blöcke aus der Zwischenablage werden im Browser geprüft (vorher hätte eine präparierte
  Zwischenablage HTML in den Editor bringen können; gespeichert wurde es schon bereinigt).
- **KI mit neueren Claude-Modellen über die OpenAI-kompatible Schnittstelle** (`https://api.anthropic.com/v1`): Saga
  schickt `temperature` nicht mehr, wenn das Modell den Parameter ablehnt (Fehler 400 „temperature is deprecated“), und
  „Verbindung testen“ listet dort auch die angebotenen Modelle.
- **Fehlerrunden aus zwei Bughunts:** Uploads ohne Längenangabe über der Grenze → 413 statt 500; Rückruf während es
  noch klingelt; Anruffenster auf dem Handy; ersetzter Gruppenname nimmt seine Anhänge mit; Esc im Peek schließt nur
  den Dialog; Untermenüs bleiben im Peek sichtbar; veröffentlichte Seiten ohne „`@name`“ oben; Chat-Platzhalter auf dem
  Handy; Kommentar-Auszug bei Tabellen und Checklisten; Konto wechseln in den Apps; KI-Fehltreffer durch falsche
  Wortzerlegung.
- Tests: „Veröffentlichte Seite“ in der Avatar-Reihe lief nur beim ersten Mal auf einem Stack durch (fester Testname
  eines gelöschten Kontos ist gewollt gesperrt); der Test nimmt jetzt je Lauf einen neuen Namen.

### Hinweise zum Update
- **Update:** Mit `SAGA_VERSION=2` in der `.env` reicht `docker compose pull && docker compose up -d`.
- **Kein Rückweg auf 2.0.x:** Saga 2.1 hebt die Datenbank auf Schema-Stand 6 und legt vorher automatisch ein Backup an
  (`…-vor-schema-6.dump`). Ältere Versionen starten auf dieser Datenbank nicht mehr; zurück zu 2.0 nur über das Backup
  (Anleitung, Abschnitt 11 „Updates“).
- **Gravatar ist standardmäßig an:** Für Personen mit E-Mail-Adresse fragt der Server bei Gravatar nach einem Bild
  (gehashte E-Mail-Adresse, nicht der Browser). Abschaltbar für alle (Admin → Allgemein → Profilbilder) oder je Person
  (Einstellungen → Konto).
- **Anrufe** nutzen standardmäßig den STUN-Server `stun:stun.nextcloud.com:443` (Datenschutzhinweis im Admin, leer =
  keiner). **TURN** ist optional; ohne TURN klappen Anrufe nicht in allen Netzen. Anleitung für TURN über Port 443
  per Reverse Proxy (nginx, HAProxy, Traefik).
- **KI im Chat und Websuche der KI sind standardmäßig aus.** Beides schaltet der Admin unter KI-Assistent ein; die
  Websuche braucht eine eingerichtete SearXNG-Instanz (`SEARXNG_URL`, Anleitung Abschnitt 10). Datenschutz: Bei
  „KI im Chat“ gehen die Nachricht mit `@Name` und bis zu 12 davor im Klartext an den KI-Endpunkt, bei der Websuche die
  Suchbegriffe über SearXNG an Suchmaschinen.
- **Passkeys** brauchen in `BASE_URL` einen Hostnamen mit https (oder `localhost`), keine IP-Adresse.
- **2FA-Richtlinie** steht auf „niemanden“ – es ändert sich nichts, bis der Admin sie einschaltet. Bei Problemen:
  `docker compose exec saga python run.py 2fa-zuruecksetzen <name>` bzw. `… run.py 2fa-richtlinie none`.

### Bekannte Grenzen
- Anrufe nur zu zweit im Direkt-Chat, noch keine Gruppenanrufe.
- Ohne TURN-Server kommen Anrufe nicht in allen Netzen zustande (z. B. hinter strengen Firmen- oder Mobilfunk-NATs).
- Passkeys funktionieren nur unter einem Hostnamen (nicht unter einer IP-Adresse in `BASE_URL`).
- Russisch und Thai sind maschinell übersetzt (Web, Admin-Bereich, Mitteilungen und Apps 2.1); die Anleitung gibt
  es nur auf Deutsch, Englisch und Spanisch.
- Apps vor 2.1 zeigen archivierte Chats weiter in der normalen Liste und KI-Antworten im Chat als Nachricht der fragenden Person.

## [2.0.0] – 2026-10-15

Saga 2.0 macht aus dem persönlichen Notizbuch einen gemeinsamen Ort: Seiten teilen und kommentieren, live sehen,
was andere tun, verschlüsselt chatten, Mitteilungen aufs Handy, ein optionaler KI-Assistent und – neu – mit
anderen Saga-Servern teilen. Alle neuen Funktionen sind optional; die Schnittstelle wurde nur erweitert, die Apps
1.x laufen weiter (`MIN_APP` bleibt 1.0.0). Die passenden Apps sind die [Saga-Apps 2.0](https://github.com/yggdrasil-sh/saga-apps/releases).

### Neu
- **Teilen und Kommentare:** Seiten und Datenbanken mit Personen oder Gruppen (lokal, LDAP, SSO) teilen – Rollen
  **Lesen**, **Kommentieren**, **Bearbeiten**; Unterseiten und Einträge erben die Freigabe. Bereich „Mit mir geteilt“
  in der Seitenleiste, Kopfzeile „Geteilt von … · Du kannst …“, „Zuletzt geändert von …“, Versionsverlauf mit Autor,
  Konflikt ohne Datenverlust („Meine Version behalten“, die überschriebene Fassung bleibt als Version).
  Kommentare dezent am Block, Unterhaltung in einer Seitenleiste (Handy: Bottom-Sheet), „✓ Erledigt“, ungelesen-Punkte.
  Admin → Allgemein: „Teilen erlauben“ (Standard an), „Nur innerhalb gemeinsamer Gruppen“
- **Live-Kanal und Benachrichtigungen:** Glocke mit ungelesenen Benachrichtigungen (geteilt, Rolle geändert,
  Kommentar, Antwort, Veröffentlichung zurückgezogen, neue Chat-Nachricht – gebündelt, je Art abschaltbar).
  Seiten aktualisieren sich ohne Neuladen; „Name ist auch hier“ / „bearbeitet gerade“ im Seitenkopf.
  Technik: Server-Sent Events über den normalen Port (`GET /api/events`), kein WebSocket, kein zusätzlicher Port;
  ohne Kanal fragt die Seite alle 60 s nach
- **Chats mit Ende-zu-Ende-Verschlüsselung:** neue Seite `/chats` – Direkt-, Gruppen-, Seiten-Chats und freie Gruppen,
  Antworten, verschlüsselte Bilder/Dateien, @-Seitenverweise, „tippt …“, Stummschalten, Aufbewahrungsfrist,
  lokale Suche. Wiederherstellungsschlüssel, neues Gerät per 20-stelligem Code bestätigen, Sicherheitsnummer mit
  Warnung bei Wechsel, Geräteliste. Nur libsodium-Primitiven (Format v1, Testvektoren in `tests/chat_vectors.json`);
  der Server sieht nur verschlüsselte Daten. Admin → Allgemein: „Chats erlauben“ (Standard an), Aufbewahrung;
  Speicher für Anhänge `CHAT_QUOTA_MB` (Standard 1024)
- **Mitteilungen aufs Handy/Desktop:** Einstellungen → „Mitteilungen“ – **Web Push** (auch iPhone/iPad als
  Home-Bildschirm-App, verschlüsselt nach RFC 8291), **ntfy**, **UnifiedPush** und **Apple Push (APNs)** für die
  iOS-App. Nie mit Inhalten (nur der Satz aus der Glocke + Link), Zugriff wird beim Zustellen erneut geprüft;
  Bereiche, Ruhezeiten, „Namen zeigen“, Test je Gerät. Zustellung über eine Warteschlange mit Wiederholungen
- **KI-Assistent (optional, Standard aus):** ✦ Assistent auf Seiten – **Frag deine Seiten** (Antwort mit Quellen,
  nur aus Seiten, die die Person sehen darf) und **Diese Seite** (zusammenfassen, Aufgaben vorschlagen, Text
  verbessern oder übersetzen). Modell nach Wahl: OpenAI-kompatibel (auch Ollama, LM Studio, vLLM) oder Ollama nativ.
  Ergebnisse sind nur Vorschläge, der Assistent hat keine Schreibrechte; Chats liest er nie
- **Föderation (optional, Standard aus):** Saga-Server miteinander verbinden (Einladungscode, beide Admins
  bestätigen per Fingerprint) und Seiten an `name@server` oder `gruppe@server` teilen. **Die Daten bleiben beim
  Eigentümer:** Lesen, Bearbeiten und Kommentieren laufen über den eigenen Server, jede Anfrage und Antwort ist
  signiert (Ed25519, HTTP Message Signatures RFC 9421, Content-Digest RFC 9530, Schutz gegen Wiederholung).
  Anmeldenamen verlassen den Server nie. Noch nicht über Servergrenzen: Datenbanken, Hochladen, Unterseiten,
  Versionen, Export, Live/Anwesenheit, Chat und KI-Assistent

### Geändert
- Zentrale Zugriffsprüfung für alle Seiten-, Datenbank-, Datei-, Such- und Export-Endpunkte: ohne Rolle wie bisher
  404, mit zu kleiner Rolle 403; Titel nicht geteilter Seiten erreichen niemanden sonst (auch nicht über Suche,
  Export oder Verweise)
- „Neu beginnen“ im Chat verlangt das Passwort oder eine frische Anmeldung (SSO: „Neu anmelden“)
- Ausgehende Verbindungen (ntfy, UnifiedPush, KI, Föderation) laufen über einen gemeinsamen SSRF-Schutz
  (`saga/netguard.py`); interne Ziele und http nur nach Freigabe durch den Admin
- Beim Beenden schließt Saga zuerst die Live-Verbindungen (höchstens 5 s Wartezeit)
- Neue Abhängigkeit `h2` (HTTP/2 für APNs); Browser-Bibliothek libsodium.js 0.8.4 mitgeliefert, die CSP erlaubt
  `'wasm-unsafe-eval'` nur auf `/chats`
- `tools/test-stack.sh`: `SAGA_PORT` für einen zweiten Test-Stack auf demselben Host

### Behoben
- Datenbanken: Speichern mit veraltetem Schema löscht keine Spalten/Optionen anderer mehr (`srev` im Schema);
  Änderungen an Zeilen erscheinen live bei allen, die die Datenbank offen haben (BUG-001, BUG-049)
- „Apps & Geräte“: Abmelden beendet die Sitzung sofort, „Dieses Gerät“ wird markiert, gleich benannte Geräte
  bekommen „(2)“ (BUG-002, BUG-046)
- Eingaben mit NUL-Zeichen, halben Emoji, NaN/Infinity oder falschem Typ führen nicht mehr zu HTTP 500; keine rohen
  Python-Meldungen in Antworten, deutsche Meldungen mit Umlauten (BUG-007, BUG-008, BUG-041, BUG-083–085)
- Titel und Namen ohne Steuer-, Bidi- und unsichtbare Zeichen (BUG-038); `a<b` im Block-Text bleibt Text (BUG-039)
- Fehler eines internen Ereignis-Zuhörers rollen nur dessen Teil zurück, abgebrochene Transaktionen melden einen
  Fehler (BUG-009); Konto löschen erst sperren, dann alles in einer Transaktion (BUG-042)
- Live: Änderungen erreichen auch die anderen Geräte desselben Kontos; Papierkorb, Archiv, Wiederherstellen,
  Verschieben und Versionen werden gemeldet; Warteschlange begrenzt (BUG-032, BUG-033, BUG-043)
- Föderation: robustere Übernahme fremder Daten, Benachrichtigungen ohne Freigabe abgewiesen, verständliche
  Meldung bei nicht erreichbarer Gegenstelle, Zustellung gleich nach deren Rückkehr (BUG-034–037, BUG-089)
- KI findet auch Seiten, die nur einen Titel haben (BUG-040); Versionsverlauf zeigt „von dir“ und eine lesbare
  Vorschau (BUG-092)
- Seiten-Chat: keine Ereignisse mehr an gerade Entzogene (BUG-088); lange interne Verweise (BUG-090);
  Backup-Dateiname in `TIMEZONE`, „Neu beginnen“ mit falschem Passwort meldet „Passwort falsch.“ (BUG-091)
- Letztes Speichern beim Schließen der Seite: Größengrenze in UTF-8-Bytes statt Zeichen gemessen (Seiten mit
  CJK-Schrift oder Emoji) (BUG-012)

### Hinweise zum Update
- **Version wählen:** `SAGA_VERSION=1` bleibt auf 1.x. Für 2.0 in der `.env` `SAGA_VERSION=2` setzen (neue
  Installationen haben das schon), dann `git pull && docker compose pull && docker compose up -d`.
- **Datenbank:** Migration 4 (`note.updated_by`) und 5 (`note.created_by`, `note_version.author`) sowie neue Tabellen
  laufen beim Start automatisch, vorher legt Saga ein Backup an. Zurück auf 1.x geht danach nur über dieses Backup.
- **Admin einschalten:** KI-Assistent (Admin → „KI-Assistent“) und Föderation (Admin → „Föderation“) sind aus, bis
  der Admin sie einrichtet. Mitteilungen für die iOS-App brauchen einen APNs-Schlüssel (Admin → „Mitteilungen“);
  Web Push, ntfy und UnifiedPush gehen ohne Einrichtung. Teilen und Chats sind an und lassen sich unter
  Admin → Allgemein abschalten.
- **Reverse Proxy:** Für den Live-Kanal darf der Proxy `/api/events` nicht puffern (Beispiele für Caddy, nginx und
  Traefik in der Anleitung, Abschnitt 3). Ohne das funktioniert alles, nur mit bis zu 60 s Verzögerung.
- **Apps:** Die neuen Funktionen gibt es in den Saga-Apps 2.0; ältere Apps funktionieren weiter.
- **Testversion:** `SAGA_VERSION=testing` trägt künftig die nächste geplante Version (z. B. `2.1.0-testing.<commit>`);
  zurück zur stabilen Version mit `SAGA_VERSION=2`.

## [1.2.0] – 2026-10-14

### Neu
- **Seiten veröffentlichen:** Seitenmenü → „Veröffentlichen …“ macht eine Seite ohne Anmeldung lesbar unter
  `/@name/<adresse>` – serverseitig gerendert, ohne JavaScript (CSP ohne Skripte), hell/dunkel, mobil gut lesbar.
  Optionen: Adresse, „Unterseiten mit veröffentlichen“ (nur Seiten, die über die Seitenstruktur wirklich darunter
  liegen), „Suchmaschinen erlauben“ (Standard: `noindex`), „Als Profilseite (/@name)“ – ohne Profilseite zeigt
  `/@name` eine Liste der öffentlichen Seiten. Im Seitenkopf steht dann „🌐 Öffentlich“ (mit „↗“ zur öffentlichen
  Seite); Unterseiten, die über ihre Elternseite öffentlich sind, zeigen „🌐 Öffentlich (über „…“)“ und verweisen im
  Dialog auf die Elternseite. Die Adresse ändert man mit eigenem Knopf „Adresse ändern“ (mit Rückfrage).
  - **Beenden merkt sich alles:** „Veröffentlichung beenden“ (und „Zurückziehen“ durch den Admin) behält Adresse und
    Einstellungen; erneutes Veröffentlichen nutzt dieselbe Adresse. Vom Admin zurückgezogene Seiten zeigen das im Dialog
  - Großbuchstaben oder „/“ am Ende einer öffentlichen Adresse → 301 auf die richtige Schreibweise
  - **Öffentlicher Name** je Konto (nie der Anmeldename): beim ersten Veröffentlichen gewählt (Vorschlag aus dem
    Anzeigenamen, Prüfung auf frei und gültig schon beim Tippen, reservierte Namen gesperrt), änderbar unter
    Einstellungen → Konto (eigener Block mit eigenem Knopf)
  - Inhalte laufen bei der Ausgabe durch eine strenge Positivliste; Verweise auf andere Seiten werden nur zu Links,
    wenn das Ziel ebenfalls öffentlich ist; Bilder nur, wenn genau diese Seite sie benutzt; Aufgaben, Kalender,
    Immich, Schaltflächen und Dateianhänge entfallen; Datenbanken als einfache Tabelle
  - Alle Fehlerfälle liefern dieselbe neutrale 404-Seite; Rate-Limit für öffentliche Pfade (`PUBLIC_RATE`)
  - Papierkorb/Archiv: nicht erreichbar, die Veröffentlichung bleibt aber gespeichert und gilt nach dem
    Wiederherstellen wieder; endgültiges Löschen und Konto löschen entfernen sie
  - **Admin → Allgemein:** „Veröffentlichen erlauben“ (Standard an) und „Startseite für Besucher“ (eine
    veröffentlichte Seite unter `/` für Besucher ohne Anmeldung, oben rechts „Anmelden“); neuer Reiter
    **„Veröffentlicht“** mit „Zurückziehen“
  - Eigene Domain nur für öffentliche Seiten: `PUBLIC_HOSTS=blog.example.org` (`canonical` zeigt dann auf diese Domain)
  - Schnittstelle für die Apps: `GET`/`PUT`/`DELETE /api/notes/{id}/publish`, `GET`/`PUT /api/account/public-name`;
    `GET /api/notes/{id}` meldet zusätzlich `published`, `public_url` und `published_via` (Elternseite, über die eine
    Unterseite öffentlich ist)
  - **Design-Runde (Web):** Dialog in fester Reihenfolge Schalter → Link → Adresse → Optionen → „Veröffentlichung
    beenden“; Schalter statt Häkchen; solange privat zeigt die Link-Karte die künftige Adresse blass und ohne Link,
    die Optionen stehen unter „Gilt, sobald die Seite öffentlich ist“; „Adresse ändern“ erscheint erst, wenn die
    Eingabe abweicht; Profiladresse mit eigenem Kopieren; auf dem Handy „Teilen“; Fehler direkt am Feld (im
    Namensschritt statt des Hilfetexts); eigene Rückfragen statt Browser-`confirm()` mit Titel und Knöpfen
    („Beenden“, „Adresse ändern“, „Ändern“); Adressen brechen nur nach „/“ um; „beendet“ steht nur noch einmal da.
    Einstellungen → Öffentlicher Name zeigt beim Tippen „Neue Adresse: … (bisher …)“
  - **Öffentliche Seite:** Inhalt mit `lang` der Kontosprache des Besitzers (sonst Server-Standard), Bedienung in der
    Sprache des Besuchers; Absenderzeile „`@name` · aktualisiert <Datum>“; Lesebreite ~70 Zeichen (Bilder, Tabellen,
    Datenbanken, Spalten breiter); Leiste mit `@name` bzw. Name der Instanz, „Anmelden“ als ruhiger Textlink;
    Checklisten-Häkchen wirken nicht mehr bedienbar; die neutrale 404 bietet „Zur Startseite“ bzw. „Anmelden“
  - Neue Tabellen `public_name` und `note_publish`; Datenbank-Migration 3 (Spalten `active`, `withdrawn_at`,
    `withdrawn_by` – vorher legt Saga wie immer ein Backup an)
- Editor: „/Bild“ + Enter wählt den normalen Bild-Block (vorher „Bild aus Immich“); beim Einfügen eines Links keine
  CSP-Fehler mehr in der Konsole (Markierung der Auswahl ohne Inline-Style); direkt nach dem Öffnen einer Seite
  erscheint nicht mehr kurz „Ungespeichert“ und es wird nichts gespeichert, solange nichts geändert wurde
- Deaktivierte Knöpfe sehen überall deaktiviert aus

## [1.1.0] – 2026-10-14

### Neu
- Mehrsprachigkeit: Web-Oberfläche und Admin-Bereich auf Deutsch, Englisch und Spanisch (inkl. Editor, Datenbanken,
  Kalender, Einstellungen, Meldungen und Fehlermeldungen der Schnittstelle). Sprachwahl: Einstellungen → Konto →
  „Sprache“, sonst die Standardsprache des Servers (Admin → Allgemein → „Standardsprache“), sonst die Browsersprache,
  sonst Englisch. Datums- und Zahlenformate folgen der Sprache. Kataloge in `saga/i18n/{de,en,es}.json`,
  Prüfung mit `python3 tools/i18n.py check`
- Admin → Benutzer: **„SSO-Verknüpfung lösen“** (mit Rückfrage) für SSO-Konten – nach einem Wechsel des
  OIDC-Anbieters (neue `sub`-Kennungen) verknüpft die nächste SSO-Anmeldung das bestehende Konto neu

### Oberfläche (Web)
- „Notizen“ heißt in der ganzen Oberfläche jetzt **„Seiten“** (Knopf im Dashboard, Titel, Meldungen)
- Einstellungen mit **Reitern** (Konto · Lesezeichen · Kalender · Immich · Apps & Geräte) statt eines langen Dialogs;
  auf dem Handy scrollt die Reiterleiste waagrecht (Verlauf am Rand, aktiver Reiter immer ganz sichtbar) – ebenso
  die Navigation im Admin-Bereich
- Dashboard-Suche findet auch **Seiten** (Volltext, Treffer unter den Kacheln); die Schnellsuche (Strg+K) zeigt
  Inhaltstreffer und wählt ohne Titel-Treffer den ersten Inhaltstreffer statt „Neue Seite“
- **Handy:** Seitenleiste als Schublade (Knopf oben links), der Inhalt steht sofort oben; die Schublade schließt sich
  nach der Auswahl, auf Touch-Geräten springt beim Öffnen keine Tastatur mehr auf
- **Block-Menü („/“):** Tippen + Enter übernimmt den ersten Treffer; auf dem Handy öffnet „/“ das Menü auch bei
  Tastaturen ohne Tastencode, und der Text nach „/“ filtert die Einträge (Enter wählt den ersten)
- **Kopplungslink kopieren** (Einstellungen → Apps & Geräte) für die Mac- und Linux-App – gleicher Code wie der QR-Code
- Bessere **Kontraste** (Text mind. 4,5:1, Feldränder 3:1, hell und dunkel) und sichtbarer **Tastatur-Fokus** überall
- Dienst- und Lesezeichen-Symbole im Dunkelmodus auf einer hellen **Plakette** (dunkle Logos wie Vaultwarden bleiben sichtbar)
- Dashboard: Kategorien nebeneinander, Konto-Kasten in der Fußzeile, Tastenkürzel-Hinweise nur mit Tastatur
- Admin-Bereich: Zeiten in der Zeitzone des Browsers mit Kürzel (z. B. MESZ), Tabellen auf dem Handy als Karten
- **Aufgaben abhaken** (Dashboard und Block „Aufgaben“ in Seiten): Meldung „Aufgabe erledigt · Rückgängig“, 8 s lang
  (wie in den Apps); Rückgängig nimmt bei Wiederholungen auch die nächste Aufgabe zurück
- Dashboard: „Aufgaben“ steht nur noch einmal – mit sichtbarer rechter Leiste entfällt der Aufgaben-Kasten im
  Hauptbereich; Einklappen der Leiste bzw. „Alle Aufgaben …“ öffnet ihn dort (mit Priorität, Datum, Erledigten)
- Dashboard-Suche ohne Treffer zeigt „Keine Treffer.“
- „+ Lesezeichen“: Adresse ist das erste Feld (Cursor dort), der Name ist optional und zeigt den Rechnernamen als Vorschlag
- Block-Menü: Die Aufzählung heißt „Aufzählungsliste“, „Liste“ findet sie also auch

### Sicherheit (Team-Review)
- Größe von Anfragen begrenzt (Hauptseite und Admin-Port): allgemein 2 MB (`REQUEST_MAX_MB`), Datei-Uploads
  `ATTACH_MAX_MB` + Formular-Rahmen, Admin-Formulare 1 MB. Zu große Anfragen bekommen sofort 413 – auch ohne
  Content-Length (chunked) und vor jeder Anmeldung. Zwischendateien von Uploads und ZIP-Export liegen im
  Daten-Volume (`/data/tmp`) statt im RAM-tmpfs `/tmp`
- Passwortprüfung (scrypt) höchstens 4 gleichzeitig (`KDF_PARALLEL`); wer länger als 2 Sekunden auf einen freien
  Platz wartet, bekommt eine Meldung („gleich noch einmal versuchen“) statt vollem Speicher oder blockierter Anfragen
- App-Anmeldung: `/app/pair`, `/app/exchange`, `/app/resume` und `/app/forget` nur noch mit
  `Content-Type: application/json` (fremde Webseiten können so keine Anmeldung/Abmeldung auslösen; alle Apps senden JSON).
  `/app/handoff` fragt vor der Übergabe an die App nach („App anmelden?“) – außer direkt nach einer frischen
  Anmeldung (Formular/SSO, höchstens 2 Minuten) in genau diesem Ablauf. „Abbrechen“ führt zurück in die App
  (`saga://auth?error=cancelled` bzw. `hlidskjalf://…`) statt aufs Dashboard
- Kalender (CalDAV): Wer Adresse oder Benutzer ändert, muss das App-Passwort neu eingeben (auch beim Verbindungstest).
  CalDAV und Immich verbinden nur noch mit der beim Verbindungsaufbau geprüften IP (Schutz gegen DNS-Rebinding).
  **Achtung:** Dadurch gehen diese Verbindungen nicht mehr über `HTTPS_PROXY`/`HTTP_PROXY` – sonst ließe sich die
  Prüfung über den Proxy umgehen. Wer CalDAV/Immich nur über einen Proxy erreicht, braucht eine direkte Verbindung
- Eigener Passwortwechsel meldet jetzt auch alle Apps/Geräte und App-Schlüssel ab – außer dem Gerät, in dem gerade
  geändert wird (`"logout_devices": false` behält sie)
- SSO (OIDC): Das Konto merkt sich die Kennung `sub` der ersten Anmeldung; eine andere Kennung mit gleichem
  Benutzernamen wird abgewiesen. Wird der Benutzername aus der E-Mail gebildet, gilt `email_verified: false` als Ablehnung
- Sperre nach Fehlversuchen: je Benutzer und Adresse (8), je Benutzer insgesamt (40), je Adresse (30); der Admin-Port
  zählt getrennt. Warnung (Log und Admin-Bereich), wenn ein Reverse Proxy nicht in `TRUSTED_PROXIES` steht
- Kopplungs-Code (`/app/pair?c=…`) erscheint nicht mehr im Zugriffs-Log

### Behoben
- App-Anmeldung: Wer sich im Browser erst frisch anmelden musste, blieb danach hängen (der Browser blockierte den
  Sprung zurück in die App). Jetzt erscheint kurz „Zurück zur App“, die App öffnet sich automatisch oder per Knopf.
- DB-Tabelle: Enter im Namen ließ den Fokus auf die Seite fallen, weiter Getipptes ging verloren. Jetzt springt Enter
  in die nächste Zeile bzw. legt in der letzten Zeile einen neuen Eintrag an; was währenddessen getippt wird, landet
  im neuen Namen
- Block-Menü: Escape (auf dem Handy: Tipp neben das Menü) entfernt das „/“ und den getippten Filter wieder
- Standardnamen (z. B. Ansicht „Tabelle“) bei Anfragen ohne Browser-Sprache (API, Apps) bei Konto-Sprache
  „Automatisch“ und ohne Server-Standard: jetzt in der Sprache, in der die Weboberfläche zuletzt angezeigt wurde,
  statt Englisch
- Dienst-Symbole im WebP-Format vom CDN wurden nicht umgewandelt (fehlender Import)
- Speichern einer Seite: Fehlerantworten (z. B. ungültiges Symbol nach einer Schema-Änderung) speichern nichts mehr halb;
  die Revisionsprüfung ist atomar (gleichzeitige Speicherungen mit derselben Revision -> 409)
- Sicherheitsnetz: Wird eine Seite (über 400 Zeichen) geleert oder um mehr als die Hälfte kleiner, sichert Saga den
  alten Stand immer als Version – auch innerhalb der 10 Minuten seit der letzten Sicherung
- Aufgaben: „heute“ (Wiederholungen) nach der eingestellten Zeitzone statt der des Containers
- Kalender-Fehlermeldungen in der Sprache der Anfrage (vorher immer Englisch); Kalender-Zwischenspeicher begrenzt
- Standardnamen: Seite „Eingang“ und Spalten/Ansichten neuer Datenbanken in der Konto-Sprache (statt der Sprache
  der gerade anfragenden App); die Kategorien „Dienste“/„Lesezeichen“ werden in der Sprache der Anzeige gezeigt
- Export: Datumsangaben im Format der Sprache; Admin-Bereich zeigt Zeiten in der eingestellten Zeitzone (mit Kürzel)
- Immich: unerwartete Antworten führen zu einer Meldung statt zu einem Serverfehler
- Konto löschen entfernt auch offene QR-Kopplungs-Codes
- ZIP-Export: Die Zwischendatei wird auch gelöscht, wenn der Download abbricht; liegengebliebene Zwischendateien
  (älter als 1 Stunde) räumt Saga beim Start und stündlich auf

### Intern
- `app.py` in Bereiche aufgeteilt (Paket `saga/`: Seiten, Datenbanken, Kalender, Apps …); Verhalten und Schnittstellen unverändert
- Seiten speichern und suchen im Threadpool statt im Event-Loop; die Sprachwahl fragt die Datenbank nicht mehr im
  Event-Loop; ZIP-Export als Temp-Datei (nur die Inhalte der exportierten Seiten werden geladen)
- `python run.py backup --dateien` sichert zusätzlich die Bilder/Dateien (`/data/files`) als tar.gz; ohne den Schalter
  weist `backup` darauf hin, dass sie im Datenbank-Backup fehlen
- Neue Testreihe `tests/haertung.py`

### Betrieb
- Testversion: Branch `testing` baut bei jedem Push das Image `ghcr.io/yggdrasil-sh/saga:testing` (`SAGA_VERSION=testing`)

### Dokumentation
- Anleitung (de/en/es): „Seiten“ statt „Notizen“, `backup --dateien`, `REQUEST_MAX_MB` und `KDF_PARALLEL`,
  Body-Limit im Reverse Proxy, Verhalten beim Passwortwechsel und bei der App-Anmeldung, Proxy-Hinweis für CalDAV/Immich
- README, Anleitung und Projektseite auch auf Englisch und Spanisch: `README.md` ist jetzt englisch
  (deutsch: `README.de.md`, spanisch: `README.es.md`), Anleitung unter `docs/en/GUIDE.md` und `docs/es/GUIA.md`,
  Projektseite unter `/en/` und `/es/` mit Sprachumschalter

## [1.0.0] – 2026-10-13

Erste Version mit Versionsnummer.

### Funktionen
- Dashboard mit Diensten (Kacheln je nach Gruppe), Lesezeichen, Suche und Websuche (SearXNG, optional)
- Seiten mit Blöcken, Datenbanken (Tabelle, Board, Liste, Galerie, Kalender), Vorlagen, Versionsverlauf, Papierkorb
- Aufgaben, Kalender (CalDAV: Nextcloud, mailcow, Radicale, iCloud …), Bilder aus Immich
- Konten: lokal, LDAP/Active Directory (auch Gruppen für SSO-Konten), SSO/OIDC; Admin-Bereich auf eigenem Port
- Apps (iOS/iPadOS/macOS, Linux) bleiben dauerhaft angemeldet; **Anmeldung per QR-Code**
- **Apps & Geräte** als eine Liste: Abmelden entfernt Anmeldung und Widget-Schlüssel eines Geräts zusammen

### Betrieb
- Versionsnummer (`VERSION`), `GET /api/version` und Anzeige im Admin-Bereich
- Fertige Images unter `ghcr.io/yggdrasil-sh/saga` (amd64, arm64); Update mit `docker compose pull && docker compose up -d`
- Nummerierte Datenbank-Migrationen mit **automatischem Backup** vorher; ältere Versionen starten nicht auf einer neueren Datenbank
- `python run.py backup` / `restore` / `version`
- Hinweis auf neue Versionen im Admin-Bereich (abschaltbar)
