<p align="center">
  <img src="static/icon.svg" width="96" height="96" alt="Saga">
</p>

<h1 align="center">Saga</h1>

<p align="center">
  <b>Dein selbst gehostetes Zuhause für Dienste, Notizen und Aufgaben.</b><br>
  Dashboard · Seiten &amp; Datenbanken im Notion-Stil · Aufgaben · Kalender · Lesezeichen · mehrbenutzerfähig
</p>

<p align="center">
  <a href="README.md">English</a> · <b>Deutsch</b> · <a href="README.es.md">Español</a>
</p>

<p align="center">
  <a href="https://github.com/yggdrasil-sh/saga/releases"><img src="https://img.shields.io/github/v/release/yggdrasil-sh/saga?label=Version" alt="Version"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/Lizenz-AGPL--3.0-blue" alt="Lizenz AGPL-3.0"></a>
</p>

<p align="center">
  <a href="https://yggdrasil-sh.github.io/saga/">Projektseite</a> ·
  <a href="docs/ANLEITUNG.md">Anleitung</a> ·
  <a href="#schnellstart">Schnellstart</a> ·
  <a href="#funktionen">Funktionen</a> ·
  <a href="#screenshots">Screenshots</a>
</p>

![Saga Dashboard](docs/bilder/heute-hell.webp)

<p align="center">
  <a href="https://yggdrasil-sh.github.io/saga/video/saga-promo.mp4"><img src="docs/video/saga-promo.jpg" width="720" alt="Saga in 56 Sekunden – Video abspielen"></a><br>
  <sub>▶ Saga in 56 Sekunden (Video)</sub>
</p>

> **Beta:** Saga ist im Alltag nutzbar, aber noch jung – mach regelmäßig Backups; einige Funktionen sind ausdrücklich
> experimentell.
> Saga bleibt Beta bis Version 3.0 – danach geht es nur noch um Stabilität
> ([Weg bis 3.0](https://yggdrasil-sh.github.io/saga/#roadmap)).

> **Kommt mit Saga 2.6 (schon auf `main`):** **Gjallarhorn ist ab Werk an** – große Gruppenanrufe über den eingebauten
> Knoten mit bis zu **16 Geräten mit Video bzw. 50 nur mit Ton**, über einen zusätzlich gekoppelten Knoten mit UDP bis zu
> **25 mit Video / 50 nur Ton**. Auch Anrufe zu zweit laufen dann über den Knoten (die Geräte sehen keine IP-Adressen).
> Am Proxy bleibt es bei **einer Domain, nur Port 443** und „Websockets Support“. Update von 2.5: siehe
> [Upgrade auf 2.6](docs/UPGRADE-2.6.md).

> **Neu in Saga 2.5:** **Anrufe über den eingebauten Knoten Gjallarhorn** – 1:1 und Gruppen, hinter jedem Reverse Proxy
> mit WebSocket-Unterstützung über die normale Saga-Adresse: **eine Domain, nur Port 443**. Aus 1:1 wird eine Gruppe, Personen dazuholen, den Anruf aufs andere Gerät
> holen. Dazu der neue **Tiptap-Editor** mit gleichzeitigem Bearbeiten (Admin-Schalter), **moderne Chats** mit Reaktionen,
> Bearbeiten und Sprachnachrichten (weiter Ende-zu-Ende-verschlüsselt), Unterseiten in der Elternseite, Saga-Siegel als
> Seitensymbole, eine Titelbild-Galerie, neu gestaltete Widgets und Importe aus Notion und Trilium. Update von 2.3/2.4:
> siehe [Update-Anleitung](docs/UPGRADE-2.5.md).

## Funktionen

- **Dashboard** mit Kacheln für alle Dienste, Status-Punkten, Favoriten, Suche (optional Websuche über SearXNG)
  und Tastenkürzeln
- **Dienste per Gruppe:** Wer in der Gruppe `s_nextcloud` ist, sieht die Kachel „Nextcloud“ automatisch –
  egal ob die Gruppe lokal angelegt ist oder aus LDAP/SSO kommt
- **Eigene Lesezeichen** für jeden Benutzer, nur für ihn sichtbar
- **Seiten im Notion-Stil:** Blöcke, Unterseiten, Vorlagen, Versionen, Papierkorb, Export als Markdown
- **Datenbanken** mit Tabelle, Board, Liste, Galerie und Kalender, Filtern, Relationen und Berechnungen
- **Seiten veröffentlichen:** eine Seite (auf Wunsch mit Unterseiten) unter `/@name/seite` teilen – ohne Konto
  lesbar, ohne JavaScript, optional als Startseite für Besucher
- **Teilen und Kommentieren:** Seiten und Datenbanken mit Personen oder Gruppen (lokal, LDAP, SSO) teilen – Rollen
  Lesen, Kommentieren, Bearbeiten, Unterseiten erben die Freigabe; dezente Kommentare am Block mit „Erledigt“
- **Chats mit Ende-zu-Ende-Verschlüsselung:** Direkt-, Gruppen- und Seiten-Chats mit Anhängen, Videos (Streaming,
  fortsetzbarer Upload), Gelesen-Haken, Online-Status, Antworten und
  @-Seitenverweisen; der Server (und der Admin) sieht nur verschlüsselte Daten – libsodium, Wiederherstellungsschlüssel,
  Sicherheitsnummern, mehrere Geräte; Chats archivieren oder löschen (nur für mich oder für alle)
- **Audio- und Videoanrufe:** im Direkt-Chat und als Gruppenanruf, mit Bildschirm teilen, Bild-im-Bild und Übergabe
  an ein anderes eigenes Gerät – WebRTC über den eingebauten Knoten Gjallarhorn (ab 2.6 Standard, auch 1:1; sonst
  direkt zwischen den Geräten), Ende-zu-Ende verschlüsselt und mit den Chat-Schlüsseln geprüft, kein zusätzlicher Port
  (optional TURN über 443)
- **Benachrichtigungen und Mitteilungen:** Glocke mit Live-Aktualisierung; auf Wunsch aufs Handy/Desktop per Web Push
  (Ende-zu-Ende verschlüsselt, auch iPhone als Home-Bildschirm-App), ntfy/UnifiedPush oder Apple Push – ohne Inhalte
- **KI-Assistent (optional):** Fragen an die eigenen Seiten, Zusammenfassen, Aufgaben vorschlagen, Text verbessern oder
  übersetzen – mit einem Modell nach Wahl (z. B. Ollama im eigenen Netz). Nur sichtbare Inhalte, Quellen verlinkt, nur Vorschläge, standardmäßig aus.
  Mit eigenem Namen, Bild und Tonfall; auf Wunsch **im Chat nur auf Zuruf** (@Name, alles andere bleibt verschlüsselt)
  und mit **Websuche** über die eigene SearXNG-Instanz (Quellen verlinkt) – beides standardmäßig aus
- **Föderation:** Saga-Server verbinden – Seiten mit Personen und Gruppen dort teilen (auch Datenbanken, Unterseiten,
  Hochladen, Versionen, Export und Anwesenheit), Personen im gemeinsamen Adressbuch nach Namen finden (Widerspruch je
  Konto), Ende-zu-Ende-verschlüsselte Direkt-, Gruppen- und Seiten-Chats und Anrufe über Servergrenzen, mit
  Nachrichtenanfragen und Sperren. Inhalte bleiben beim Eigentümer, jede Anfrage zwischen den Servern ist signiert
  (Ed25519, HTTP Message Signatures), ein fehlerhafter Server wird eingedämmt (Prüfungen, Raten je Server, Prüfprotokoll)
- **Verschlüsselte Backups:** täglich Datenbank, Dateien und Schlüssel nach **S3** (MinIO, Garage, Backblaze B2,
  Hetzner, AWS …), in einen **Ordner** (NAS-Mount) oder auf **Nextcloud/WebDAV** – verschlüsselt mit
  [age](https://age-encryption.org) und deinem öffentlichen Schlüssel (Saga kennt den privaten nie), Aufbewahrung
  7/4/6, Prüfung, Benachrichtigung, Testwiederherstellung und Wiederherstellung auch ohne Saga
- **Persönliche Backups:** jede Person sichert ihren eigenen Workspace in ihre eigene Nextcloud oder ihr WebDAV, mit
  eigenem Schlüssel – offenes Format (verschlüsseltes ZIP mit Markdown und JSON), einspielbar ins eigene Konto
- **Nextcloud-Dateien in Seiten:** eigene Nextcloud verknüpfen und Bilder, Dateien und Ordner als Block einfügen –
  alle, die die Seite sehen, sehen auch die Datei, ohne eigenes Nextcloud-Konto; oder als Kopie übernehmen
- **Schnell auch mit vielen Daten:** komprimierte Antworten, Seitenbaum per Abgleich, lange Tabellen zeigen nur die
  sichtbaren Zeilen, Suche auf dem Server mit Trigramm-Index – gemessen mit einer wiederholbaren Lastmessung
  (`tools/perf`)
- **Aufgaben** mit Fälligkeit, Priorität und Wiederholung
- **Kalender (CalDAV):** Nextcloud, mailcow/SOGo, Radicale, iCloud … anzeigen und bearbeiten
- **Immich:** eigene Fotos als Bilder und Titelbilder einbinden
- **Jeder Benutzer verwaltet seinen Bereich selbst:** Kalender, Immich, Lesezeichen, App-Schlüssel –
  privat, auch Admins sehen keine Inhalte
- **Konten:** lokale Benutzer, Registrierung an/aus, **LDAP/Active Directory** und **SSO/OIDC**
  (Keycloak, Authentik, Authelia, Zitadel, Entra ID …)
- **Passkeys und Zwei-Faktor-Anmeldung:** Passkeys (auch ganz ohne Passwort), Authenticator-App (TOTP) und
  Wiederherstellungscodes; der Admin kann 2FA für Admins oder alle verlangen
- **Profilbilder:** eigenes Bild (zugeschnitten, ohne Metadaten neu kodiert) oder Gravatar – vom Server geholt
  und zwischengespeichert, Browser fragen nie bei Gravatar; optional aus SSO/LDAP
- **Admin-Bereich auf eigenem Port** für Benutzer, Gruppen, Dienste und Anmeldung
- **Deutsch, Englisch, Spanisch, Russisch und Thai:** jeder Benutzer kann seine Sprache in den Einstellungen wählen,
  auf der Anmeldeseite schon vor dem Login
  (Russisch und Thai maschinell übersetzt – Verbesserungen von Muttersprachlern sind willkommen)
- **[Apps](https://github.com/yggdrasil-sh/saga-apps/blob/main/README.de.md)** (iOS/iPadOS/macOS, Linux/GTK, Android) über dieselbe
  Schnittstelle, mit dauerhafter Anmeldung und Kopplung per QR-Code

## Schnellstart

Voraussetzung: ein Server mit Docker und Docker Compose.

```sh
git clone https://github.com/yggdrasil-sh/saga.git
cd saga
cp .env.example .env
nano .env        # BASE_URL, SECRET_KEY, POSTGRES_PASSWORD eintragen (siehe Kommentare)
docker compose pull && docker compose up -d
```

**Update:** `git pull && docker compose pull && docker compose up -d` – vor Datenbank-Änderungen legt Saga
automatisch ein Backup an. Von 1.x auf 2.x: vorher `SAGA_VERSION=2` in der `.env` setzen. 2.4 baut die Datenbank um (Schema-Stand 14; zurück auf
2.3 nur über das automatische Backup) und schaltet Gravatar für alle Konten aus – was beim Update von 2.3 zu beachten
ist, steht in der Anleitung, Abschnitt 11 „Von 2.3 auf 2.4“. Für 2.5 (Schema-Stand 35, Reverse Proxy mit WebSocket) gibt es eine eigene [Upgrade-Anleitung](docs/UPGRADE-2.5.md), für 2.6 (Schema-Stand 40, Gjallarhorn ab Werk an) [UPGRADE-2.6.md](docs/UPGRADE-2.6.md). Was neu ist, steht im **[Changelog](CHANGELOG.md)**. **Ein Kanal bis 3.0:** Bis Saga 3.0 gibt es nur
den Branch `main`, und jeder Stand davon ist eine Beta. Mit `SAGA_VERSION=2` (Standard) holt das Update den neuesten
Stand von `main` – Testversionen wie `2.5.1-rc.3` und Releases wie `2.5.0`. Festnageln geht mit `SAGA_VERSION=2.5.0`
(genau dieses Release), `2.5` (nur Releases 2.5.x) oder `testing-<commit>` – aber nur, solange keine neuere Version
die Datenbank schon umgebaut hat; zurück geht es dann nur mit dem Backup (Anleitung, Abschnitt 11). Der Branch
`testing` ist eingefroren; `SAGA_VERSION=testing` bekommt derzeit dasselbe wie `2` – bei Gelegenheit auf `2` wechseln. Bilder und Dateien der Seiten
stecken nicht im Datenbank-Backup: das Volume `saga-data` sichern oder
`docker compose exec saga python run.py backup --dateien`.

- **Saga:** `http://<server>:8080` – für den Betrieb hinter einen Reverse Proxy mit HTTPS stellen (mit einer
  Grenze für Anfragen von etwa 12 MB, siehe Anleitung)
- **Admin-Bereich:** `http://127.0.0.1:8081` auf dem Server (standardmäßig nur lokal erreichbar, z. B. per
  SSH-Tunnel `ssh -L 8081:127.0.0.1:8081 server`)
- **Erstes Admin-Konto:** `admin` – Passwort aus `ADMIN_PASSWORD`, sonst steht ein erzeugtes in
  `docker compose logs saga`. Vergessen? `docker compose exec saga python run.py admin-passwort`

Alles Weitere – Reverse Proxy, Benutzer, Dienste, LDAP, SSO, Kalender, Sicherung, Updates – steht in der
**[Anleitung](docs/ANLEITUNG.md)**.

## Screenshots

| | |
|---|---|
| ![Seite](docs/bilder/editor-live-hell.webp) | ![Datenbank als Board](docs/bilder/board.webp) |
| **Seiten** mit Blöcken, Checklisten, Tabellen | **Datenbanken** als Tabelle, Board, Kalender … |
| ![Admin: Dienste](docs/screenshots/admin-dienste.png) | ![Admin: SSO](docs/screenshots/admin-sso.png) |
| **Admin:** Dienste mit Zugang über Gruppen | **Admin:** SSO/OIDC mit Verbindungstest |
| ![Helles Design](docs/screenshots/dashboard-hell.png) | ![Einstellungen](docs/screenshots/einstellungen.png) |
| Helles Design (folgt dem System) | Eigene Einstellungen jedes Benutzers |

## Aufbau

```
Browser / Apps ──► saga-media (Go)        :8080  liefert Chat-Anhänge und Videos direkt von der Platte
                        │
                        ▼
                   Saga (Python, FastAPI)         Dashboard, Seiten, API (im Container intern auf 127.0.0.1:8079)
                   Admin-Bereich           :8081  eigene Anmeldung, nur Admins
                        │
                        ├── PostgreSQL     Konten, Seiten, Aufgaben, Einstellungen
                        ├── /data          Bilder und Dateien der Seiten
                        └── optional: LDAP/AD, OIDC-Anbieter, SearXNG, CalDAV, Immich
```

## Sicherheit in Kürze

- Passwörter mit scrypt, Fehlversuche bremsen nur die angreifende Adresse (niemand kann dich aus deinem Konto aussperren), CSRF-Schutz,
  strenge Content-Security-Policy
- Anmeldenamen bleiben privat: andere sehen Anzeigename, öffentlichen Namen oder einen Handle
- Kalender-, Immich-, LDAP- und SSO-Zugangsdaten verschlüsselt in der Datenbank (Schlüssel: `SECRET_KEY`)
- Backups mit öffentlichen Schlüsseln verschlüsselt (age) – der Server hat nie den privaten Schlüssel
- Benutzerdaten strikt getrennt – automatisch getestet (`tests/isolation.py`)
- Interne Adressen (Heimnetz) für Kalender/Immich nur nach Freigabe durch den Admin (Schutz vor SSRF)
- Sperren eines Kontos beendet sofort alle Sitzungen und App-Anmeldungen

Sicherheitslücke gefunden? Bitte nicht als öffentliches Issue, sondern über
[Security Advisories](https://github.com/yggdrasil-sh/saga/security/advisories/new) melden.

## Entwicklung &amp; Tests

Die Tests laufen gegen einen echten Stack mit PostgreSQL, Radicale (CalDAV), einem Test-OpenLDAP und
einem OIDC-Testanbieter:

```sh
SAGA_SSH=root@dockerhost tools/test-stack.sh
```

Screenshots für diese Seite: `SAGA_SSH=… SAGA_SCRIPT=screens-remote.sh tools/test-stack.sh`.

## Lizenz

[GNU AGPL-3.0](LICENSE) – du darfst Saga frei nutzen, verändern und weitergeben; wer eine veränderte
Fassung als Dienst für andere betreibt, muss deren Quelltext ebenfalls offenlegen. Mitgelieferte Editor.js-Bausteine unter ihren eigenen Lizenzen
(`static/vendor/editorjs/licenses`). Formeln mit [KaTeX](https://katex.org) (MIT, `static/vendor/katex/LICENSE`),
Diagramme mit [Mermaid](https://mermaid.js.org) (MIT, `static/vendor/mermaid/LICENSE`). Der kommende Editor bringt
[Tiptap](https://tiptap.dev), [ProseMirror](https://prosemirror.net) und [Yjs](https://yjs.dev) mit (alle MIT,
`static/vendor/tiptap/licenses`, reproduzierbar gebaut aus `tools/vendor-tiptap`). Dienst-Symbole von [selfh.st/icons](https://selfh.st/icons). Die Titelbild-Galerie (`static/covers`) enthält
gemeinfreie Werke aus [The Met Open Access](https://www.metmuseum.org/about-the-met/policies-and-documents/open-access) (CC0 1.0).

Die lokale Ersatzstimme für Echo-Dots (Piper, GPL-3.0 mit espeak-ng; die Stimme ist CC0 und wird bei Bedarf heruntergeladen) steht in [NOTICE](NOTICE).
