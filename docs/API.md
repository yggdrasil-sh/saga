# Saga – öffentliche API, Webhooks und MCP-Server

Ab Saga 2.5 können Skripte, Automationen (n8n, Node-RED, Home Assistant …) und KI-Werkzeuge mit einem **API-Token** auf
Seiten, Datenbanken, Aufgaben, Kommentare und Dateien zugreifen. Drei Wege:

| Weg | Adresse | Wofür |
|---|---|---|
| REST-API | `/api/v1/…` | Skripte und Automationen |
| Webhooks | eigene Adresse, Saga sendet `POST` | „Sag mir Bescheid, wenn sich etwas ändert“ |
| MCP-Server | `/mcp` | KI-Werkzeuge wie Claude (Model Context Protocol) |

Ob ein Server das kann: `GET /api/version` → `features` enthält `api1`, `webhook1` und `mcp1`.

Die internen Endpunkte unter `/api/…` (ohne `v1`) gehören der Weboberfläche und den Apps; sie können sich jederzeit
ändern und nehmen **keine** API-Tokens an.

## Tokens

Ein Token entsteht unter **Einstellungen → API** (Web). Vorher fragt Saga zur Sicherheit noch einmal nach dem Passwort
(bzw. einem Code oder Passkey; SSO-Konten: Anmeldung höchstens 15 Minuten alt, der Knopf „Neu anmelden“ fragt den Anbieter noch einmal). Die Bestätigung gilt 15 Minuten, auch für Webhooks und die OAuth-Zustimmung. Der Token (`sga_…`) wird **genau einmal**
angezeigt; Saga speichert nur eine Prüfsumme.

- **Bereiche:** `read:pages`, `write:pages`, `read:db`, `write:db`, `read:tasks`, `write:tasks`, `read:files`,
  `write:files`, `read:comments`, `write:comments`, `read:calendar`, `write:calendar` (2.5: CalDAV-Kalender des Kontos,
  nur über den MCP-Server), `webhooks`, `mcp`, `memory` (2.6: Gedächtnis – `/api/v1/memory/…`, MCP `recall`/`remember`,
  `nap`/`wake`/`recall_used`/`shadow_report`, siehe [MEMORY.md](MEMORY.md)), `raum_medien` (Raumdisplays als Lautsprecher für die
  Home-Assistant-Integration „saga“, nur `/api/v1/raum/displays`, siehe unten). `write:x` schließt `read:x` ein.
- **Seitenbäume (optional):** Mit „Nur diese Seitenbäume“ sieht der Token nur die angegebenen Seiten und alles darunter.
  Alles andere ist für ihn „nicht gefunden“ (404) – auch in der Suche.
- **Rechte:** Ein Token kann nie mehr als das Konto. Geteilte Seiten gehen mit der Rolle, die das Konto hat (Lesen,
  Kommentieren, Bearbeiten).
- **Ablauf:** 30 Tage bis 1 Jahr (Standard 90 Tage; Höchstwert und „ohne Ablauf“ legt der Admin fest).
- **Ungültig** bei Widerruf, Ablauf, gesperrtem oder gelöschtem Konto, „Überall abmelden“, Passwortwechsel mit
  Abmelden und wenn der Admin die API abschaltet.
- Höchstens 10 Tokens je Konto (Admin einstellbar).

Anfragen tragen den Token im Kopf:

```
Authorization: Bearer sga_…
```

Keine Cookies, kein CORS: die API ist für Server und Skripte gedacht, nicht für Webseiten fremder Domains.

### Ratenbegrenzung

Je Token 120 Anfragen und 30 Schreibzugriffe pro Minute, je Konto (alle Tokens zusammen) das Dreifache (Admin
einstellbar). Darüber: `429` mit `Retry-After` (Sekunden).

### Fehler

```json
{"error": "Dem Token fehlt der Bereich „write:pages“.", "code": "insufficient_scope"}
```

| Status | `code` | Bedeutung |
|---|---|---|
| 400 | `bad_request` | Eingabe ungültig (Meldung sagt, was) |
| 401 | `unauthorized`, `expired` | Token fehlt, ist falsch, widerrufen oder abgelaufen |
| 403 | `insufficient_scope`, `forbidden`, `api_disabled` | Bereich fehlt, Rolle reicht nicht, API für das Konto aus |
| 403 | `mfa_setup_required` | der Admin verlangt einen zweiten Faktor, das Konto hat noch keinen – erst im Browser unter `url` (`/security`) einrichten; gilt für `sga_` und OAuth-Zugriffstoken (MCP) gleichermaßen |
| 404 | `not_found` | gibt es nicht oder nicht für diesen Token |
| 409 | `conflict` | Seite wurde inzwischen geändert (`rev`) bzw. Höchstzahl erreicht |
| 413 | `too_large` | Inhalt oder Datei zu groß |
| 423 | `locked` | Seite ist gesperrt |
| 429 | `rate_limited` | zu viele Anfragen (`Retry-After`) |

**Sprache:** Meldungen (und beim Anlegen erzeugte Namen wie Status-Optionen „Offen/In Arbeit/Erledigt“ oder
Ansichtsnamen) kommen in der Sprache, die im Konto des Tokens eingestellt ist (Einstellungen → Sprache) – auch bei
anderem oder fehlendem `Accept-Language`. Steht das Konto auf „Automatisch“: Standardsprache des Servers, sonst
`Accept-Language`, sonst Englisch (wie bisher); gespeicherte Namen folgen dann wie im Web der zuletzt in der
Weboberfläche gesehenen Sprache. Kaputtes JSON wird vor der Token-Prüfung abgelehnt – diese eine Meldung folgt
`Accept-Language`.

## Endpunkte

Alle Antworten sind JSON. IDs sind Zahlen. **Personen** erscheinen nur als Handle (`~abcd…`, lokale Konten) bzw.
`@name@host` (andere Saga-Instanzen) mit Anzeigename – nie mit Anmeldenamen.

### Konto

`GET /api/v1/me` (jeder gültige Token) → `{handle, name, token: {id, name, prefix}, scopes, roots, expires}`

### Seiten (`read:pages` / `write:pages`)

| Methode | Pfad | |
|---|---|---|
| `GET` | `/api/v1/search?q=…&limit=50` | Volltextsuche (Titel, Inhalt, Schlagworte) → `{results: [{id, title, icon, kind, parent_id, updated, snippet, role}]}` |
| `GET` | `/api/v1/pages/{id}` | Seite mit Inhalt als Editor.js-Blöcke (`blocks`) |
| `GET` | `/api/v1/pages/{id}?format=markdown` | … als Markdown (`markdown`) |
| `POST` | `/api/v1/pages` | neue Seite `{title, parent_id?, markdown? \| blocks?, icon?, tags?, kind?: "database"}` → `201 {id}` |
| `PATCH` | `/api/v1/pages/{id}` | ändern: `title`, `icon`, `tags`, `markdown` bzw. `blocks` (ersetzt den Inhalt), `append_markdown` (anfügen), `rev` |
| `DELETE` | `/api/v1/pages/{id}` | in den Papierkorb (nur der Eigentümer, mit Unterseiten) |
| `POST` | `/api/v1/pages/{id}/blocks` | Block/Abschnitt gezielt ändern `{block_id \| heading, markdown, mode?, rev?}` (wie MCP `update_block`) → `{rev, mode, target, ids}` |
| `POST` | `/api/v1/pages/{id}/checkbox` | Kästchen setzen `{block_id?, item \| text, checked, rev?}` (wie MCP `set_checkbox`) → `{rev, block_id, item, checked, changed}` |
| `POST` | `/api/v1/pages/{id}/archive` | archivieren `{archived: true}` (Standard) bzw. zurückholen `{archived: false}` (nur der Eigentümer, mit Unterseiten) |

Synchronisierte Blöcke und Schlüssel mit `roots`: Liegt das Original außerhalb, bleibt eine vorhandene Kopie beim
Zurückschreiben erhalten, ihr geänderter Inhalt wird aber nicht ins Original übernommen; die Antwort des `PATCH` nennt dann
`"synced": {"<sid>": "denied"}`. Eine solche `sid` an anderer Stelle einzusetzen gibt `403`, ebenso eine unbekannte. Ein neues
Original legt so ein Schlüssel ohne `sid` an, der Server vergibt sie.

Dateien und Schlüssel mit `roots`: Eine Datei-Adresse (`/files/<id>`) – in Bild-, Anhang- oder Vorschau-Feldern, in Text
und Links, als Symbol, im Titel oder in einer Datei-Eigenschaft – lässt sich nur neu setzen, wenn der Schlüssel die Datei
selbst lesen darf (sie steht auf einer Seite in den `roots`) oder wenn sie in den letzten 24 Stunden hochgeladen wurde und
noch auf keiner Seite, in keinem Papierkorb und in keiner Version steht (Bereich `read:files`/`write:files`). Was auf der
Seite schon steht, bleibt erlaubt, auch an anderer Stelle. Ein Bild auf eine andere Seite umziehen heißt deshalb: erst auf B
setzen, dann auf A entfernen. Sonst `400` („unbekannte Datei“) – für erfundene und fremde IDs
gleich; beim Anlegen einer Seite, Zeile oder Datenbank bleibt dann nichts zurück. Nextcloud-Dateien setzt so ein Schlüssel nicht neu ein und öffnet ihre Schalter nicht (`403`); vorhandene Blöcke
kann er verschieben, entfernen und enger stellen.

Eintrags-Vorlagen gehören für Schlüssel mit `roots` zum Baum ihrer Datenbank. Lesen und ändern lassen sie sich nur in eigenen
Datenbanken; in geteilten Datenbanken antwortet die API mit `404`. Zeilen aus einer Vorlage anlegen geht in beiden (Rolle
„bearbeiten“), die Dateien der Vorlage kommen dabei mit.

Ist eine Eintrags-Vorlage selbst eine Datenbank, lassen sich ihre Zeilen abfragen und öffnen (samt Kommentaren und
Dateien), aber nicht ändern, kommentieren, archivieren oder löschen (`404`). Ausnahme: Steht genau diese Zeile selbst in den
`roots`, gilt sie als ausdrücklich freigegeben und lässt sich auch ändern.

Archivieren und Zurückholen mit `roots`: Zurückholen geht nur für eigene Seiten, die jetzt in den `roots` liegen
(mit ihren Unterseiten, die zugleich archiviert wurden). Ist eine Seite darüber noch archiviert, sodass die Seite
danach unsichtbar bliebe oder nach oben gehängt werden müsste, antwortet die API mit `409` und ändert nichts.
Archivierte Seiten tauchen in der Suche und in Seitenlisten nicht auf; die ID muss bekannt sein (die Abfrage einer
Datenbank nennt wie die Tabelle im Web auch archivierte Zeilen, gekennzeichnet mit `"archived": true`; öffnen und ändern
lassen sie sich nicht). Seiten im Papierkorb bleiben für Schlüssel nicht erreichbar.

Relationen mit `roots`: Neu verknüpfen lässt sich nur, was der Schlüssel lesen darf – eine andere oder unbekannte ID
ergibt `400` („Unbekannter Eintrag in einer Relation“), und nichts wird gespeichert. Bestehende Verknüpfungen zu
Einträgen, die der Schlüssel nicht sieht, bleiben beim Ersetzen oder Leeren erhalten. Bei zweiseitigen Relationen wird
die Gegenseite nur in Zeilen nachgezogen, die der Schlüssel ändern darf. Eine zweiseitige Kopplung mit einer Datenbank,
die er nicht ändern darf, lässt sich nicht anlegen oder lösen (`403`). Für Aufträge der KI-Kollegin gilt das nicht.

**Widgets:** „Anstehendes“ hat höchstens fünf Datenbank-Quellen (`cfg.dbs`); mehr lehnt die API mit `400` ab.

Lesen liefert `{id, title, icon, kind, parent_id, created, updated, rev, tags, archived, locked, role, owner, updated_by,
blocks | markdown}`, bei Datenbank-Einträgen zusätzlich `properties` (Werte nach Eigenschafts-ID) und `props_rev` (zählt nur Änderungen der
Eigenschaften; `rev` bleibt Inhalt/Titel, die Kollegin prüft beides) und bei Datenbanken
`schema`.

**Konflikte:** Wer `rev` mitschickt (aus dem letzten Lesen), überschreibt keine Änderung, die inzwischen jemand anderes
gemacht hat – dann kommt `409`. `append_markdown` prüft das immer.

**Blöcke gezielt ändern** (`/blocks`, MCP `update_block`): Ziel ist `block_id` (auch in Toggles, Spalten und
synchronisierten Originalen) **oder** `heading` (Text einer Überschrift – ohne Formatierung, Leerraum und Groß/Klein
egal; mehrdeutig oder nicht gefunden → `400`/`404` mit `candidates: [{id, level, text}]`). `mode`:
- `replace_block` (Standard bei `block_id`): nur dieser Block; der erste neue Block übernimmt seine ID.
- `replace_section` (Standard bei `heading`): Überschrift + alle folgenden Blöcke bis zur nächsten Überschrift gleicher
  oder höherer Ebene. Die Überschrift bleibt – beginnt das Markdown mit einer eigenen Überschrift, ersetzt diese sie
  (ID bleibt). Bei einer Toggle-Überschrift: ihr Inhalt. Leeres oder fehlendes Markdown → `400` – den Abschnitt leeren
  (Überschrift bleibt) nur mit `allow_empty: true`; samt Überschrift entfernen mit `delete`.
- `insert_after`: nach dem Block (`block_id`) bzw. am Ende des Abschnitts (`heading`).
- `delete`: den Block entfernen; per `heading` den ganzen Abschnitt.

Alle anderen Blöcke bleiben unverändert (dieselben IDs – Kommentare an Blöcken bleiben hängen); neue Blöcke bekommen
neue IDs. Ohne `rev` gilt der eben gelesene Stand – schreibt jemand dazwischen, kommt `409` statt eines stillen
Überschreibens. Kopien synchronisierter Blöcke lassen sich hier nicht ändern (`400` mit Hinweis auf das Original),
gesperrte Seiten → `423`, Text-Notizen → `400` (nur ganzer Inhalt per `PATCH`).
**Kästchen** (`/checkbox`): Checklisten (`list` mit `style: checklist`, auch verschachtelt, und ältere `checklist`-Blöcke).
`item` = Nummer des Punkts (`"2"`, verschachtelt `"2.1"`) zusammen mit `block_id`, oder `text` (eindeutig; ohne
`block_id` in allen Checklisten der Seite). Ist das Kästchen schon so gesetzt: `changed: false`, keine neue Revision.
Kontrollkästchen-Eigenschaften von Datenbank-Einträgen gehen über `PATCH /api/v1/rows/{id}`.

**Markdown** (rein): Überschriften, Absätze, **fett**, *kursiv*, ~~durch~~, `Code`, Links, Listen (auch verschachtelt
und Aufgaben `- [ ]`), Zitate, Callouts (`> [!note]`), Codeblöcke, Tabellen, Trennlinien. Seitenverweise:
`[Text](/notes#123)` oder `[Text](page:123)`. Unsichere Links (`javascript:` …) werden zu Text. Markdown (raus):
dieselbe Umwandlung wie beim Export. Markdown-Eingaben (`markdown`, `append_markdown`) haben höchstens
100 000 Zeichen (sonst `413`).

**Bilder im Markdown** (2.6): `![Alt](/files/<id>)` in einer eigenen Zeile wird ein Bild-Block (auch `files/<id>` und
die volle Adresse dieses Servers, wie `format=markdown` sie liefert – Bilder überstehen also Lesen und Zurückschreiben),
der Alternativtext die Bildunterschrift. Die Datei muss dem Eigentümer der Zielseite gehören und für den Token sichtbar
sein (Datei auf einer sichtbaren Seite; mit `read:files`/`write:files` auch eigene Dateien ohne Seitenbäume und frisch
hochgeladene, die noch an keiner Seite stehen – bei Schlüsseln mit `roots` gilt die Regel zu Dateien oben).
`data:image/png|jpeg|webp|gif;base64,…` wird in den Dateispeicher übernommen (Bereich `write:files`, Inhalt muss zum
Typ passen, kein SVG, Kontingent des Eigentümers). Praktisch begrenzt die Markdown-Grenze von 100 000 Zeichen solche
Bilder auf etwa 70 KB je Aufruf – größere Bilder vorher hochladen (MCP `upload_image`, REST `POST /api/v1/files`).
Externe Bild-Adressen lädt Saga nie (SSRF) – sie bleiben Links.
Was nicht übernommen wird, bleibt Alternativtext bzw. Link; die Antwort nennt es dann in `notes` (Liste von Texten).

### Datenbanken (`read:db` / `write:db`)

| Methode | Pfad | |
|---|---|---|
| `GET` | `/api/v1/databases?q=…` | Datenbanken, die der Token sehen darf |
| `GET` | `/api/v1/databases/{id}` | Schema: `{properties: [{id, name, type, options?, target?, rtype?}], views: [{id, name, type, group_by?, date_by?, filters?, sorts?}], title_name}` (Filter/Sortierung der Ansichten im Format der Abfrage unten, Eigenschaft per Name, Titel-Spalte `title`) |
| `POST` | `/api/v1/databases/{id}/query` | Einträge abfragen |
| `POST` | `/api/v1/databases/{id}/rows` | neuer Eintrag `{title, properties?, markdown?, icon?, template?}` → `201 {id}` (`template`: Name oder ID einer Eintrags-Vorlage der Datenbank – Inhalt, Symbol und Eigenschaften wie „+ Neu“ im Web; `markdown` wird angefügt, `properties`/`icon` überschreiben) |
| `PATCH` | `/api/v1/rows/{id}` | Eintrag ändern `{title?, properties?, markdown?}` → `{ok, rev, props_rev?, calc?}` |

**Eigenschaften per Name oder ID:** `{"Status": "Erledigt", "Punkte": 3, "Fällig": "2026-12-24", "Wer": ["~abcd…"]}`.
Auswahl-Werte gehen per Optionsname oder Options-ID. Formeln, Rollups, „Erstellt“ und „Bearbeitet“ rechnet Saga –
gesendete Werte dafür werden ignoriert. Personen nur, wenn die Person Zugriff auf die Datenbank hat.

**Abfrage** (`query`), alles optional:

```json
{
  "filters": [{"property": "Status", "op": "is", "value": "Erledigt"}],
  "sorts": [{"property": "Fällig", "dir": "asc"}],
  "view": "<ID einer gespeicherten Ansicht>",
  "q": "Volltext",
  "tz": "Europe/Berlin",
  "limit": 50,
  "offset": 0
}
```

Filter und Sortierung arbeiten genau wie im Web (gleiche Operatoren: `is`, `is_not`, `contains`, `not_contains`,
`gt`, `lt`, `before`, `after`, `is_empty`, `not_empty`, `checked`, `unchecked`, `today`, `this_week`, `overdue`, `me` …;
`status_group` mit `open`, `done`, `todo`, `doing`). `limit` höchstens 100. Antwort:

```json
{"rows": [{"id": 12, "title": "…", "icon": "", "created": 0, "updated": 0,
           "values": {"status": "done", "pkt": 3}, "properties": {"Status": "Erledigt", "Punkte": 3}}],
 "total": 120, "matched": 7, "offset": 0, "limit": 50, "people": {"~abcd…": {"name": "Anna", "remote": false}}}
```

`values` = Rohwerte nach Eigenschafts-ID, `properties` = lesbar nach Name (Auswahl als Optionsname).

### Aufgaben (`read:tasks` / `write:tasks`)

`GET /api/v1/tasks` (offen; `?done=1` die letzten erledigten), `POST /api/v1/tasks {text, due?, prio?, repeat?}` → `201 {id}`,
`PATCH /api/v1/tasks/{id} {text?, due?, prio?, repeat?, done?}`.

### Kommentare (`read:comments` / `write:comments`)

`GET /api/v1/pages/{id}/comments` → `{threads: [{id, block_id, resolved, comments: [{id, author: {handle, name}, text, created, edited}]}]}`,
`POST /api/v1/pages/{id}/comments {text, thread_id?, block_id?}` → `201 {id, thread_id}` (braucht die Rolle „Kommentieren“).

### Dateien (`read:files` / `write:files`)

- `POST /api/v1/files?page={id}` – `multipart/form-data`, Feld `file` → `201 {url, name, size}`. Mit `page` gehört die Datei
  dem Eigentümer dieser Seite (Rolle „Bearbeiten“ nötig); Tokens mit Seitenbäumen müssen `page` angeben. Die `url`
  (`/files/…`) dann in einen Block oder eine Datei-Eigenschaft eintragen.
- `GET /api/v1/files/{id}` – eigene Dateien; fremde (bzw. bei Tokens mit Seitenbäumen) mit `?page={id}` einer Seite, in
  der die Datei steht.

### Raumdisplays als Lautsprecher (`raum_medien`)

Für die Home-Assistant-Integration „saga“ (ein `media_player` je Display); der Token sieht nur Displays des eigenen Kontos.

- `GET /api/v1/raum/displays` → `{displays: [{id, name, raum, zustand, lautstaerke, stumm, position, position_aktualisiert, dauer,
  medien, titel, kuenstler, album, bild, online, letzter_kontakt, deckel}]}`. `zustand`: `idle`, `playing`, `paused`, `off`,
  `unavailable`; `raum` = wirksamer Raum (für `suggested_area`); `medien` = kurze Kennung (nie die Adresse des Stroms);
  `deckel` = Lautstärke-Deckel der Ruhezeit (22–7 Uhr: 0,25) oder `null`.
- `POST /api/v1/raum/displays/{id}/befehl` – `{befehl: "play_media", url, media_type?, metadata?: {title, artist, album, duration,
  imageUrl}}`, `{befehl: "play"|"pause"|"stop"}`, `{befehl: "volume_set", level: 0..1}`, `{befehl: "volume_mute", muted}` →
  `{ok, n}`. `url` muss genau zur Home-Assistant-Adresse des Kontos oder zur eingestellten Music-Assistant-Adresse gehören
  (Schema, Host und Port; relative Pfade mit `/` gelten gegen Home Assistant), sonst 403 `raum_url_ziel`. 404 `raum_nicht_gefunden`
  (fremdes oder unbekanntes Display), 409 `raum_offline`, 429 `raum_zu_viele` (60 Befehle je Display und Minute).

## Webhooks

Saga meldet Änderungen per `POST` an deine Adresse. Anlegen unter **Einstellungen → API → Webhooks** oder per API
(Bereich `webhooks`):

| Methode | Pfad | |
|---|---|---|
| `GET` | `/api/v1/webhooks` | eigene Webhooks |
| `POST` | `/api/v1/webhooks` | `{url, events, name?}` → `201 {id, secret}` (Geheimnis nur jetzt) |
| `DELETE` | `/api/v1/webhooks/{id}` | löschen |
| `GET` | `/api/v1/webhooks/{id}/deliveries` | Protokoll der letzten 50 Zustellungen |
| `POST` | `/api/v1/webhooks/{id}/test` | Test-Ereignis `ping` |

Ein über einen Token angelegter Webhook sieht nur, was der Token sehen darf (Bereiche und Seitenbäume) und wird
abgeschaltet, wenn der Token widerrufen wird.

**Ereignisse:** `page.created`, `page.updated`, `page.trashed`, `page.restored`, `row.created`, `row.updated`,
`row.deleted`, `row.assigned`, `comment.created`, `task.created`, `task.completed` (und `ping`).

**Nutzlast** (absichtlich dünn – Inhalte holt der Empfänger per API):

```json
{"id": "evt_3f…", "type": "row.updated", "created": 1793140000.5,
 "data": {"note_id": 12, "db_id": 7, "title": "Angebot Müller", "changed": ["status", "title"],
          "actor": {"handle": "~abcd…", "name": "Anna"}}}
```

`task.created` einer **Folgeaufgabe** (entstanden beim Abhaken einer wiederkehrenden Aufgabe) trägt zusätzlich `"recurring": true`
in `data` (bei anderen Aufgaben fehlt das Feld); `data` hat sonst nur `task_id` und `actor`.

`changed` = IDs der geänderten Eigenschaften (`title`, `body` für Titel/Inhalt). Speichert jemand in kurzer Folge
(Autosave), fasst Saga die Meldungen derselben Seite zusammen (etwa 10 Sekunden).

**Kopfzeilen:** `Saga-Event`, `Saga-Delivery` (= `id`, zum Erkennen von Doppelten) und

```
Saga-Signature: t=1793140001,v1=<hex HMAC-SHA256(geheimnis, t + "." + body)>
```

Prüfen (Python):

```python
import hmac, hashlib, time
def ok(secret, header, body: bytes):
    p = dict(x.split("=", 1) for x in header.split(","))
    mac = hmac.new(secret.encode(), p["t"].encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(mac, p["v1"]) and abs(time.time() - int(p["t"])) < 300
```

**Zustellung:** Antwort `2xx` = zugestellt. Zeitlimit 5 Sekunden; Weiterleitungen (`3xx`) werden **nicht** verfolgt.
Sonst neuer Versuch nach 1 min, 5 min, 30 min, 2 h, 6 h, 12 h und 24 h, danach „fehlgeschlagen“. Nach 20 Fehlschlägen in
Folge schaltet Saga den Webhook ab und schickt eine Mitteilung. Rechte prüft Saga bei **jeder** Zustellung neu: hat das
Konto die Seite inzwischen nicht mehr, geht nichts raus.

**Erlaubte Ziele:** öffentliche `https://`-Adressen auf Port 443. Interne Adressen (Heimnetz, `localhost`) nur, wenn der
Admin sie unter „Freigegebene interne Hosts“ einträgt; `http://` nur mit Freigabe. Die Adresse wird beim Anlegen und
bei jeder Zustellung geprüft (Schutz gegen DNS-Rebinding).

## MCP-Server (KI-Werkzeuge)

Saga bringt einen MCP-Server mit (Model Context Protocol, Transport „Streamable HTTP“): `POST https://saga.example.org/mcp`.
Nötig ist ein Token mit dem Bereich **`mcp`** und den Datenbereichen, die die KI nutzen soll.

**Werkzeuge** (es erscheinen nur die, die der Token darf): `search_pages`, `get_page`, `get_image`, `upload_image`, `create_page`, `append_to_page`,
`update_page_title`, `replace_page_content`, `update_block`, `set_checkbox`, `trash_page`, `archive_page`, `create_database`,
`update_database_schema`, `embed_database`, `add_widget`, `update_widget`, `add_button`, `update_button`, `get_widgets`, `list_calendars`, `list_events`,
`create_event`, `update_event`, `delete_event`, `list_databases`,
`get_database_schema`, `query_database`, `create_row`, `update_row` (2.6: auch `icon`), `list_tasks`, `create_task`, `complete_task`,
`add_comment`. Eigenschaften gehen per Name. Ausgaben sind begrenzt (50 Einträge je
Abfrage, Seiten bis 100.000 Zeichen – darüber gekürzt mit Hinweis). `get_page` nennt die Bilder der Seite im Feld
`images` (`{"file": "<Datei-ID>", "alt": "…"}`); `get_image` (Bereich `read:pages`, Eingabe `file` = Datei-ID oder
`/files/<id>`-Adresse) liefert ein Bild als MCP-Inhalt `{"type": "image", "data": <base64>, "mimeType": …}` –
verkleinert auf höchstens 1568 px, ohne EXIF, nur PNG/JPEG/GIF/WebP. Rechte wie `/files/<id>` im Browser (eigene Datei
oder Datei auf einer sichtbaren Seite, mit `roots` nur innerhalb der Bäume); eigene Dateien ohne Seite nur mit
`read:files` und ohne `roots`.

Bei einer Erinnerung der eigenen Gedächtnis-Datenbank nennt `get_page` zusätzlich `ersetzt`, `beleg_fuer` und
`ersetzt_durch` (Listen von IDs, nur vorhandene Beziehungen; Token mit Bereich `memory`, das die Datenbank lesen darf,
[MEMORY.md](MEMORY.md) §4.6). Archivierte und gelöschte Zeilen fehlen darin; `update_row` lässt die Beziehungen zu
ihnen stehen, die gelesene Liste lässt sich also gefahrlos ergänzt oder gekürzt zurückschreiben.

**Bilder einfügen** (2.6): `upload_image` (Bereich `write:files`; Eingabe `filename`, `mime`, `data` = Base64, auch als
`data:image/…;base64,…`, optional `page_id`) legt ein Bild wie der Web-Upload ab und liefert `{file, url: "/files/<id>",
name, size, markdown}`. Nur PNG, JPEG, WebP und GIF, kein SVG; der Inhalt (Magic Bytes) muss zu `mime` passen. Größe
höchstens wie beim Web-Upload (`ATTACH_MAX_MB`) und so, dass die Base64-Daten in eine Anfrage passen (`REQUEST_MAX_MB`,
Standard: etwa 1,4 MB). Mit `page_id` gehört die Datei dem Eigentümer dieser Seite (Rolle „Bearbeiten“), mit `roots` ist
`page_id` Pflicht. Danach `![Alt](/files/<id>)` als eigene Zeile mit `create_page`, `append_to_page`,
`replace_page_content` oder `update_block` einfügen (Regeln wie unter „Bilder im Markdown“, Hinweise stehen in der
Antwort). Bilder, die an keiner Seite stehen, löscht Saga nach einem Tag.

**Seiteninhalt ändern** (`write:pages`): `get_page` mit `blocks: true` liefert zusätzlich die Gliederung `outline:
[{id, type, text, level?, style?, items?: [{index, text, checked?}], parent?, col?, synced?, in_copy?}]` (flach;
verschachtelte Blöcke mit `parent` = ID des Toggles/der Spalten bzw. des synchronisierten Blocks, `col` = Spalte) –
ohne den Schalter bleibt die Antwort wie bisher. `replace_page_content` ersetzt den ganzen Inhalt (`rev` aus `get_page`
ist Pflicht, Konflikt → „Seite wurde inzwischen geändert (rev …)“), `update_block` und `set_checkbox` arbeiten wie
`/api/v1/pages/{id}/blocks` bzw. `/checkbox` (oben), `trash_page` legt in den Papierkorb, `archive_page` archiviert bzw.
holt zurück (beides nur eigene Seiten). Änderungen kommen wie Web-Änderungen bei offenen Editoren an. Den bisherigen
Stand sichert `replace_page_content` immer als Version, `update_block` ebenso – folgt ein Aufruf desselben Tokens direkt
auf dessen eigene letzte Änderung, gilt die übliche 5-Minuten-Drossel des Verlaufs (auf Seiten anderer: eigene
Zwischenstände höchstens einer je Minute).
**Datenbanken und Widgets anlegen:** `create_database` (Bereiche `write:db` **und** `write:pages`; `title`, `parent_id` –
Pflicht bei Tokens mit `roots` –, `icon`, `properties: [{name, type, options?}]`, `views: [{type, name?, group_by?,
date_by?, end_by?, filters?, sorts?}]`, `title_name`, `embed_in_page`). Typen: `text`, `number` (`format`: `percent`/`euro`), `select`,
`multi_select` (`options`: Namen oder `{name, color}`), `status` (Auswahl mit Gruppen Offen/In Arbeit/Erledigt), `date`
(`time`, `range`), `checkbox`, `url`, `created`, `edited`, `person`, `files`, `relation` (`target` = Datenbank, die der
Token sehen darf; `two_way`). Formel, Rollup und Rechnung → Fehler (bitte im Web). Ohne `properties` entsteht die
Datenbank wie im Web (Status, Datum; Tabelle + Board); mit `properties` und ohne `views`: Tabelle, bei einer Auswahl
zusätzlich ein Board danach. Fehlerhafte Angaben legen nichts an. `update_database_schema` (`write:db`) ergänzt –
`add_properties`, `rename_properties: [{property, name}]`, `add_options: [{property, options}]`, `add_views`, `title_name` –,
ändert mit `update_views: [{view, name?, filters?, sorts?, group_by?}]` bestehende Ansichten (`view` = ID oder eindeutiger
Name; angegebene `filters`/`sorts` **ersetzen** die bisherigen, `[]` = keine) und löscht nie eine Eigenschaft, Option
oder Ansicht (Spalten, die inzwischen jemand anderes angelegt hat, bleiben ebenfalls). **Eintrags-Vorlagen** (2732, nur
als Eigentümer der Datenbank, sonst `403`): `add_templates: [{name, icon?, properties?, markdown?}]` legt Vorlagen an
wie „+ Neue Vorlage“ im Web (Eintrag der Datenbank mit `template: true`); `update_templates: [{template, name?, icon?,
properties?, markdown?}]` ändert nur die angegebenen Felder einer Vorlage (`template` = ID oder Name wie bei
`create_row`; `markdown` **ersetzt** den Inhalt, der alte Stand steht im Versionsverlauf). `properties` sind
Standardwerte per Name oder ID, Auswahl per Optionsname; im selben Aufruf ergänzte Eigenschaften und Optionen gehen
schon. Höchstens 10 je Liste; Name schon vergeben (Groß-/Kleinschreibung und Leerzeichen egal), unbekannte Eigenschaft
oder Option oder ein falscher Wert → `400`, bevor etwas geschrieben ist. Die Antwort nennt danach `templates: [{id,
name, icon}]`. Vorlagen löschen oder „Keine Vorlage mehr“ geht nur im Web. Beispiel: `{"id": 42, "add_templates":
[{"name": "Bug", "icon": "🐞", "properties": {"Status": "Offen", "Art": "Bug"}, "markdown": "## Gefunden\n\n## Ursache"}]}`.
**Filter und Sortierung von
Ansichten** im Format der Abfrage (`[{"property": "Meilenstein", "op": "is", "value": "2.5"}]`, `[{"property": "Fällig",
"dir": "desc"}]`; Eigenschaft per Name oder ID, `title` = Titel-Spalte, Auswahl-Werte per Optionsname oder -ID,
höchstens 10 Filter und 3 Sortierstufen). Gespeichert wird wie im Web (das Web zeigt und bearbeitet die Ansicht
normal); erlaubt sind je Typ genau die Operatoren der Filterzeile im Web. Unbekannte Eigenschaft oder Option, ein
Operator, der nicht zum Typ passt, oder ein fehlender/falscher Wert (Datum `JJJJ-MM-TT`, `next_days`/`past_days` 1–366,
`on_or_before`/`on_or_after` auch `today±N`, Zahl) → `400`. Beispiel: Widget „Fortschritt“ (`cfg: {src: "db", db, view:
"2.5", mode: "checked", prop: "Fertig"}`) auf eine Ansicht mit Filter `Meilenstein = 2.5` zählt nur deren Einträge. `embed_database` (`write:pages`
+ `read:db`) setzt einen Datenbank-Block in eine Seite. `add_widget`/`update_widget` (`write:pages`) setzen Widget-Blöcke
(Arten und `cfg` wie in `docs/APP-API.md` „Widgets in Seiten“; Eigenschaften und Ansichten per Name oder ID; Position
`end`, `start` oder `after_block`); eine Datenbank als Quelle braucht `read:db` (und liegt in den `roots`), Saga-Aufgaben
`read:tasks`. Liegt die Quelle eines vorhandenen Widgets außerhalb der `roots`, lassen sich nur Titel, Größe, Stil, Farbe und
Zahlenformat ändern, sonst `403`; eine eingebettete Datenbank außerhalb lässt sich nur unverändert zurückschreiben oder entfernen. `add_button`/`update_button` (`write:pages`, 2371) setzen und ändern Schaltflächen-Blöcke im selben Format wie das Web
(`label`, `icon`, `action` `db` = neuer Eintrag in `target` mit optional `template`, `title` (`{datum}`) und `open`, `task`, `page`;
mit `block_id` wird eine Leiste ergänzt, `update_button` ändert per `index` oder entfernt mit `remove`). `db` braucht `write:db`,
`task` `write:tasks`; die Ziel-Datenbank muss der Token bearbeiten dürfen (Rolle, `roots`). Eine Vorlage nur aus den
Vorlagen der Ziel-Datenbank und nur auf einer eigenen Seite (der Server signiert sie beim Speichern wie im Web). Beim Klick
gelten die Rechte der klickenden Person. Nicht für die Kollegin. `get_widgets` (`read:pages`) liefert die berechneten Werte unter denselben Bedingungen (sonst `no_access`);
persönliche Arten (`upcoming`, `reading`) nur für Tokens ohne `roots` mit `read:tasks` (`upcoming` mit Datenbank-Quellen
zusätzlich `read:db`); mit `roots` liefern Widgets über eine Relation auf Datenbanken außerhalb `no_access` (wie `query_database`). Die Startseite des Kontos stellt
MCP nicht um.
**Kalender** (`read:calendar` / `write:calendar`; dieselben CalDAV-Zugänge und Kalender wie im Web unter Einstellungen →
Kalender): `list_calendars` → `{calendars: [{calendar, account, account_label, name, color, writable, shown}], timezone}` –
ohne Adresse, Benutzername oder Passwort; `calendar` ist eine Kennung. `list_events` `{start, end}` (`JJJJ-MM-TT`,
Ende ausschließlich, höchstens 62 Tage; `calendar`, `timezone` IANA – Standard: Zeitzone des Servers –, `fresh`) →
Termine der angezeigten Kalender mit `event` (undurchsichtige Kennung für Ändern/Löschen), `summary`, `start`, `end`,
`allday`, `location`, `description`, `writable`; Serientermine je Vorkommen mit `recurring: true` und `series` (UID).
`create_event` `{calendar, summary, start, end?, allday?, location?, description?, timezone?}` (Zeiten ohne Zone gelten
in `timezone`). `update_event` `{event, …}` ändert nur die angegebenen Felder (ohne `end` bleibt die Dauer; Erinnerungen,
Teilnehmer usw. bleiben). **Ganztägig ↔ mit Uhrzeit:** `allday: true` macht aus einem Termin einen ganztägigen – ohne
`end` so viele Tage, wie der Termin (in `timezone`) berührt, ab `start` bzw. seinem bisherigen Tag. Ganztägig → mit
Uhrzeit: `start` mit Uhrzeit ist Pflicht (ohne `end`: 1 Stunde; Zeitzone wie bei `create_event`); `start` mit Uhrzeit
ohne `allday` macht das ebenfalls. Nur ein Datum bei einem Termin mit Uhrzeit (ohne `allday: true`), `allday: false`
mit einem Datum ohne Uhrzeit oder `start`/`end` in verschiedenem Format → `400` statt still verworfener Uhrzeit. `delete_event` `{event}`. Inzwischen woanders geändert → `conflict` (neu laden). **Serien:**
ohne `scope` abgelehnt (wie im Web). Mit `scope: "series"` ändert `update_event` Titel/Ort/Beschreibung der ganzen
Serie (Zeiten nicht) und `delete_event` löscht die ganze Serie; einzelne Vorkommen ändert Saga nicht. Externe Kalender
gehen über das Netz: dieselben Prüfungen wie im Web (nur freigegebene Hosts, Zeit- und Größenlimits).
**Vorlage und Symbol:** `create_page` und `create_row` nehmen `icon` (Emoji), `create_row` zusätzlich `template` (Name
oder ID); `get_database_schema` nennt die Vorlagen (`templates: [{id, name, icon}]`, `default_template`),
`update_database_schema` legt sie an und ändert sie (oben). `query_database` nennt je Zeile `id`, `title`, `icon` (2732)
und `properties`.
**Annotationen:** Schreibende Werkzeuge haben `readOnlyHint: false`; was Vorhandenes überschreibt oder löscht,
zusätzlich `destructiveHint: true` (Clients fragen dann ggf. nach): `replace_page_content`, `update_block`, `trash_page`,
`update_widget`, `update_button`, `update_row` (Eigenschaften stehen nicht im Versionsverlauf), `update_database_schema` (`update_views`
ersetzt Filter/Sortierung), `update_event`, `delete_event`. Nicht: Anlegen/Anfügen/Einbetten, Titel, Kästchen,
Archivieren, Aufgabe abhaken (ein Feld, mit einem Aufruf zurückzusetzen).
Nach einem Update mit neuen Werkzeugen: im Client den Connector neu verbinden (Werkzeugliste neu laden) – neue Bereiche
wie `read:calendar` brauchen ggf. einen neuen Token.

**Claude Code:**

```
claude mcp add --transport http saga https://saga.example.org/mcp --header "Authorization: Bearer sga_…"
```

**Konfigurationsdatei** (z. B. `.mcp.json`, Claude Desktop und andere Clients mit HTTP-Transport):

```json
{
  "mcpServers": {
    "saga": {
      "type": "http",
      "url": "https://saga.example.org/mcp",
      "headers": {"Authorization": "Bearer sga_…"}
    }
  }
}
```

### MCP mit OAuth (verbundene Apps, 2.6)

Clients, die die MCP-Autorisierung beherrschen (OAuth 2.1, z. B. der claude.ai-Connector, Claude Desktop, MCP
Inspector), verbinden sich **ohne Token**: Adresse `https://saga.example.org/mcp` eintragen, Saga öffnet die
Zustimmungsseite, die Person meldet sich an und wählt die Rechte. Alles läuft unter der normalen Saga-Adresse
(`BASE_URL`, nur Port 443) – hinter einem Reverse Proxy stimmen die Adressen, solange `BASE_URL` stimmt (Saga leitet sie
nie aus `Host`/`X-Forwarded-Host` ab).

| Endpunkt | Zweck |
|---|---|
| `GET /.well-known/oauth-protected-resource/mcp` (und ohne `/mcp`) | RFC 9728: `resource` = `BASE_URL/mcp`, `authorization_servers` = `[BASE_URL]`, `scopes_supported` |
| `GET /.well-known/oauth-authorization-server` | RFC 8414: `issuer` = `BASE_URL`, Endpunkte unten, nur `code`, nur PKCE `S256`, `authorization_response_iss_parameter_supported` |
| `POST /oauth/register` | Dynamische Registrierung (RFC 7591), JSON `{client_name, redirect_uris, token_endpoint_auth_method?, grant_types?}` → `201` mit `client_id` (bei `client_secret_post`/`client_secret_basic` einmal `client_secret`) |
| `GET /oauth/authorize` | `response_type=code`, `client_id`, `redirect_uri` (exakt wie registriert), `code_challenge` + `code_challenge_method=S256` (Pflicht), `state`, `resource` (RFC 8707, nur `BASE_URL/mcp`), `scope` |
| `POST /oauth/token` | Formular: `grant_type=authorization_code` (`code`, `redirect_uri`, `code_verifier`, `client_id`) bzw. `refresh_token` (`refresh_token`, optional kleineres `scope`) |
| `POST /oauth/revoke` | RFC 7009: Refresh-Token → ganze Verbindung getrennt, Zugriffstoken → nur dieses; immer `200` |

Ablauf: `POST /mcp` ohne gültigen Token → `401` mit `WWW-Authenticate: Bearer realm="saga-mcp", resource_metadata="https://saga.example.org/.well-known/oauth-protected-resource/mcp"`
(bei einem ungültigen Token zusätzlich `error="invalid_token"`). Der Client liest die Metadaten, registriert sich,
leitet die Person zu `/oauth/authorize` (ohne Sitzung über die Anmeldung, auch mit zweitem Faktor oder SSO, danach
zurück zur Zustimmung), bekommt den Code mit `state` und `iss` an seine `redirect_uri` und tauscht ihn gegen Token.

- **Bereiche:** `mcp` (immer) und die Datenbereiche `read:`/`write:` für `pages`, `db`, `tasks`, `files`, `comments`,
  `calendar`. **Nie `tel`** (auch nicht reserviert) und nie `webhooks`; wer `tel…` oder einen unbekannten Bereich
  anfragt, bekommt `invalid_scope`. Ohne `scope` bietet Saga alle Datenbereiche an; die Person kann auf der
  Zustimmungsseite einzelne abwählen (`write:x` bringt `read:x` mit). `offline_access` wird ignoriert.
- **Zugriffstoken** `sgo_…` gelten 1 Stunde, nur an `/mcp` (an `/api/v1`, Webhooks und allen Sitzungs-Endpunkten
  `401 invalid_token`), mit derselben Rechteprüfung (Bereich, Rolle des Kontos) und Ratenbegrenzung wie `sga_`-Tokens.
  Werkzeuge kommen aus derselben Registry (`saga/tools.py`, `tools.for_mcp()`): keine Chat-Werkzeuge, kein Zugang zu
  `/api/ai/jobs/*` (RT-42).
- **Refresh-Token** `sgr_…` gelten 30 Tage ab der letzten Benutzung und genau **einmal** (Rotation). Wird ein schon
  benutzter Refresh-Token noch einmal vorgelegt, trennt Saga die ganze Verbindung (alle Zugriffs- und Refresh-Token).
  Ausnahme (Kulanz für gleichzeitige Anfragen und verlorene Antworten): innerhalb von **30 Sekunden** nach der
  Rotation und solange sein Nachfolger noch nicht benutzt wurde, gibt es nur `invalid_grant` – die Verbindung bleibt,
  der Client nimmt den neuesten Refresh-Token. Ebenso, wenn ein Code ein zweites Mal eingelöst wird. Codes gelten 2 Minuten, einmal, und nur mit dem passenden
  `code_verifier`, derselben `redirect_uri` und demselben Client. Höchste Laufzeit einer Verbindung: Admin-Wert
  „Höchste Laufzeit (Tage)“, sonst 365 Tage.
- **Clients:** `redirect_uris` 1–5, `https://` (ohne Fragment und Zugangsdaten) oder `http://` nur für `localhost`,
  `127.0.0.1`, `[::1]` (RFC 8252); Host nur als ASCII-Name (IDN als Punycode `xn--…`) oder IP-Adresse; Name höchstens 80 Zeichen (länger als 200 → `400`). Registrierungen: höchstens 10 je
  IP und Stunde (IPv6 je `/64`; `SAGA_OAUTH_REG_PER_IP`), 100 je Stunde insgesamt (`SAGA_OAUTH_REG_PER_HOUR`), 2000
  Clients bzw. 300 noch nie benutzte – ist der Bestand voll, weicht der älteste noch nie benutzte Client; Clients ohne
  Zustimmung verfallen nach 24 Stunden. `GET /oauth/authorize` ohne Anmeldung: höchstens 30 je IP (bzw. `/64`) und
  10 Minuten (`SAGA_OAUTH_ANON_PER_IP`). Die offene Anfrage gehört zum Browser, der sie begonnen hat (Cookie
  `saga_oab`, HttpOnly, SameSite=Lax, Pfad `/oauth`, 10 Minuten) – der Link `/oauth/authorize?r=…` in einem anderen
  Browser zeigt nur eine Fehlerseite. Ist der Speicher offener Anfragen voll, weichen nur ältere (> 60 s). `grant_types` sind immer `authorization_code` und `refresh_token`.
- **Frische Bestätigung** wie beim Anlegen eines `sga_`-Tokens (`apitok._confirmed`): vor den Rechten fragt Saga nach
  Passwort oder Code aus der Authenticator-App (dieselbe Prüfung wie `POST /api/account/security/confirm`, gilt
  15 Minuten; die Eingabe zählt zuerst als Passwort, 6 Ziffern danach als Code) oder mit Passkey (dieselben Endpunkte
  wie Einstellungen › Sicherheit, `static/oauth.js`); eine frische Anmeldung allein reicht bei Konten mit Passwort nicht. SSO-Konten: Anmeldung höchstens
  15 Minuten alt, sonst „Neu anmelden“ (`/login/sso?reauth=1`: `prompt=login`, `max_age=0`, Saga prüft `auth_time`) (danach zurück zur Zustimmung). „Ablehnen“ geht ohne Bestätigung.
- **Zustimmungsseite:** nennt den (vom Client selbst gewählten) Namen, das angemeldete Konto, die Saga-Adresse, den
  Rücksprung-Host und die Rechte. Schutz: CSRF-Token der Sitzung, `Origin`/`Sec-Fetch-Site`, `frame-ancestors 'none'`;
  `form-action` erlaubt nur Saga und den Origin der `redirect_uri`. Unbekannter Client oder nicht registrierte
  `redirect_uri` → Hinweisseite, nie eine Umleitung. Konten ohne API-Freigabe bzw. ohne den vom Admin verlangten
  zweiten Faktor bekommen einen Hinweis und `access_denied`.
- **Gespeichert** werden Token, Codes und Client-Geheimnisse nur als SHA-256. Verbundene Apps sieht die Person unter
  Einstellungen → API & Zugriffe → Verbundene Apps (`GET /api/account/oauth-apps`, Trennen `DELETE /api/account/oauth-apps/{id}`,
  nur mit Sitzung). „Überall abmelden“, Passwortwechsel mit Abmelden, „API-Tokens widerrufen“ im Admin-Bereich und das
  Löschen des Kontos trennen auch alle verbundenen Apps.
- Bestehende `sga_`-Tokens (auch im Ausweich-Kopf `X-API-Key`) gelten unverändert weiter.

> **Vorsicht – Prompt-Injection:** Seiten können Text enthalten, den jemand anderes geschrieben hat (geteilte Seiten,
> Kommentare, Importe). Ein KI-Modell könnte solchen Text als Anweisung missverstehen. Saga markiert Seiteninhalte in
> jeder Antwort als Daten, aber das ist kein vollständiger Schutz. Daher: Tokens für KI auf die nötigen **Seitenbäume**
> beschränken und möglichst nur **Lese-Bereiche** geben.

## Admin

Admin-Bereich → Allgemein → „API, Webhooks und MCP“: API an/aus bzw. nur für eine Gruppe, Höchstzahl Tokens je Konto,
höchste Laufzeit, Tokens ohne Ablauf, Ratenbegrenzung, Webhooks an/aus, `http://`-Ziele, MCP an/aus und (2.6)
„MCP-Clients ohne Token verbinden (OAuth)“ – darunter die Zahl verbundener Apps und registrierter Clients. OAuth aus:
Metadaten `404`, keine Registrierung und Zustimmung, alle OAuth-Zugriffstoken sofort ungültig, kein Refresh (die
Verbindungen bleiben gespeichert und gelten nach dem Einschalten wieder); `sga_`-Tokens bleiben gültig. Je Konto
(Benutzer → Konto) stehen die Zahlen aktiver Tokens, Webhooks und verbundener Apps; „API-Tokens widerrufen“ widerruft
alle Tokens eines Kontos und trennt seine verbundenen Apps. „Überall abmelden“ tut beides ebenfalls.
