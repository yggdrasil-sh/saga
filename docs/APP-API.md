# App-API – Verträge für die App-Teams

Ergänzungen der HTTP-API für die Apps (iOS/iPadOS/macOS inkl. Widgets, Android, Linux). Live-Ereignisse stehen in
`APP-API-LIVE.md`, Chat in `APP-API-CHAT.md`, KI in `APP-API-KI.md`, die Brücke zur Desktop-Hülle (Web in nativer Hülle) in
`APP-API-HOST.md`.

## Seite gestalten (2.5)

Alle Felder sind **optional**; fehlt eines, gilt das bisherige Verhalten. Ältere Server liefern sie nicht, ältere Apps
ignorieren sie. `MIN_APP` bleibt.

**Grundregel für alle Apps:** Beim Speichern einer Seite unbekannte Schlüssel in `block.data` und den Schlüssel
`block.tunes` **unverändert zurückschreiben** (auch wenn die App sie nicht darstellt). Farben nur aus der Palette
`gray, brown, orange, yellow, green, blue, purple, pink, red` (wie die Auswahl-Farben der Datenbanken), nie freie Werte.
Zahlen beim Lesen trotzdem begrenzen (fremde/alte Server).

| Feld | Werte (der Server bereinigt beim Speichern) |
|---|---|
| `columns.data.cols[i].w` | Zahl > 0, relatives Gewicht. Nur wenn **alle** Spalten eines haben: Summe 1, je Spalte mind. 0,15, auf 0,01 gerundet; sonst werden alle `w` entfernt (= gleich breit). Max. 6 Spalten (2.5, P6-0; vorher 4). Darstellung ab Tablet-/Fensterbreite, Telefone untereinander. |
| `image.data.width`, `embed.data.width` | ganze Zahl 10–100 (% der Inhaltsbreite). Bei `embed` nur mit Player (`kind: "youtube"`), Link-Karten nie. `image.data.stretched` gewinnt. Telefone: mindestens 50 %. |
| `image.data.align`, `embed.data.align` | `"left"`, `"center"` (Standard), `"right"`; sonst entfernt. |
| `block.tunes.hkstyle` | `{"c": "<palette>", "bg": true}` – `bg` fehlt = Textfarbe. Nur an `paragraph, header, list, quote, toggle, callout, checklist`; andere Typen und alle anderen `tunes` außer `hkconflict` (siehe „Gleichzeitig bearbeiten“) entfernt der Server (auch verschachtelt in Spalten und Toggles). |
| `toggle.data.level` | 0 (fehlt) = normaler Toggle, 1–3 = Toggle-Überschrift H1–H3 (Titel in Überschriftengröße). |

Beispiel:

```json
{"blocks": [
  {"type": "paragraph", "data": {"text": "Wichtig"}, "tunes": {"hkstyle": {"c": "red"}}},
  {"type": "columns", "data": {"cols": [{"w": 0.7, "blocks": []}, {"w": 0.3, "blocks": []}]}},
  {"type": "image", "data": {"file": {"url": "/files/<id>"}, "caption": "", "width": 50, "align": "left"}},
  {"type": "toggle", "data": {"title": "Kapitel", "level": 2, "open": true, "blocks": []}}
]}
```

**Seitenfelder:** `GET /api/notes/{id}` liefert `font` (`"serif"`, `"mono"` oder `null` = Standard) und `small` (bool).
`PATCH /api/notes/{id}` nimmt `font` (`"serif"`, `"mono"`, `"default"` oder `null` → Standard; andere Werte → `400`) und
`small` (bool) – wie `wide`, ab Rolle *Bearbeiten*. Darstellung: Serif `ui-serif, Georgia, "Times New Roman", serif`
(SwiftUI `.fontDesign(.serif)`, Android `FontFamily.Serif`), Mono `ui-monospace, "SF Mono", Menlo, Consolas, monospace`;
klein = 0,875 × Grundgröße; gilt für Titel, Inhalt und Eigenschaften, Code-Blöcke bleiben Mono. Föderierte Seiten laufen
über denselben Handler (Fähigkeit `db`, siehe `APP-API-FED.md`); ältere Server liefern die Felder nicht → Standard.

**Gesperrte Seiten** (`locked: true`): `PATCH /api/notes/{id}` mit `title`, `body`, **`cover`, `cover_pos`, `icon` oder
`tags`** → `423` `{"error": "Seite ist gesperrt – erst entsperren"}`, nichts geändert (Bug 2124; bis 2.5-rc nur Titel und
Inhalt, Titelbild/Symbol/Tags sperrte nur das Web). Gilt für jeden Schreibweg über diesen Handler: Web, Apps, `/api/v1`
(`PATCH /api/v1/pages/{id}`, `/rows/{id}`) und MCP (`update_page_title`; `update_row`: Titel und – seit 2.6, Bugs-DB 2448 – Symbol (`icon`) `423`, Eigenschaften frei; ein Werkzeug, das das Titelbild einer bestehenden Seite ändert, hat MCP nicht). Weiter erlaubt: `props`
(Eigenschaften einer Datenbank-Zeile), `locked: false` (Entsperren – in derselben Anfrage dürfen dann auch die anderen
Felder mit), `pinned`, `wide`, `font`, `small`, `template`, Verschieben (`parent_id`, `POST /api/notes/{id}/move`),
Archivieren, Papierkorb und Kommentare. Neue Seiten/Zeilen sind nie gesperrt (`POST /api/notes`, `create_row` mit `icon`).
Apps: bei `423` Schloss zeigen und die Eingabe vormerken, nach dem Entsperren nachspeichern (wie beim Titel).

## Inline-Vertrag und neue Blocktypen (2.5, P6-0)

Grundlage für Inline-Farben, Personen-Erwähnungen, Mathe, Mermaid, synchronisierte Blöcke und 5–6 Spalten. Das Web
kann sie seit P6-1 setzen (Farben, Mathe, Mermaid, 5–6 Spalten); die Apps folgen (P6-8) – Apps müssen die Formen aber schon jetzt **anzeigen oder
mindestens unverändert zurückschreiben**. Gemeinsame Testvektoren: `tests/vectors/editor_inline.json`
(`sanitize`: Eingabe → gespeichertes HTML, `publish`, `markdown`).

### Inline-HTML (Positivliste des Servers)

Bisher: `b strong i em u s mark code a br time`. Neu dazu:

| Form | HTML | Regel |
|---|---|---|
| Textfarbe | `<span class="hk-c-<farbe>">…</span>` | Palette `gray brown orange yellow green blue purple pink red`; genau eine Klasse; `span` ohne erlaubte Klasse fällt weg (Text bleibt) |
| Hintergrund | `<mark class="hk-bg-<farbe>">…</mark>` | `mark.cdx-marker` bleibt = Gelb (Standard); fremde Klasse → `mark` ohne Klasse |
| beides | `<span class="hk-c-red"><mark class="hk-bg-blue">…</mark></span>` | Reihenfolge fest: `span` außen |
| Erwähnung | `<span class="hk-mention" data-u="~abcdefghijklmnop">Anna</span>` | `data-u` = Handle (`~` + 16 Zeichen, lokal) oder Prinzipal `@name@host` bzw. `@~handle@host`; sonst nur Text. Der Text ist nur Rückfall (Export, alte Apps) – angezeigt wird der aktuelle Name aus `people` (siehe „Erwähnungen“) |
| Inline-Mathe | `<code class="hk-math">TeX</code>` | enthält nur Text (keine weiteren Elemente); alte Apps zeigen Inline-Code |

Keine `style`-Attribute, keine freien Farben. Darstellung: Klassen `hk-c-*`/`hk-bg-*` mit den Farben der Block-Farbe
(hell/dunkel wie `tunes.hkstyle`). Veröffentlichen: `c-*`/`bg-*`, Erwähnung nur Text, Inline-Mathe als MathML (sonst Code). Markdown-Export:
Farben weg, `mark` → `==Text==`, Erwähnung → `@Name`, Inline-Mathe → `$TeX$`.

### Neue Blocktypen

| Typ | `data` | Hinweise |
|---|---|---|
| `math` | `{"tex": "…", "render"?}` | TeX als Klartext (kein HTML), höchstens 4000 Zeichen. Export `$$…$$` |
| `code` (Mermaid) | `{"code", "language": "mermaid", "view"?: "code"\|"preview"\|"split", "render"?}` | ohne Unterstützung: normaler Code-Block |
| `synced` | Original `{"sid", "blocks": [...]}`, Kopie `{"sid"}` | `sid` = 16 Zeichen `[A-Za-z0-9]`, vergibt der Server (P6-6). Inhalt wie Toggle (eine Ebene, keine Spalten darin). `data.src` setzt nur der Server beim Lesen, gespeichert wird es nie |
| `render` (bei `math`/Mermaid) | `{"png"?, "svg"?: "/files/<id>", "h": "<16 hex>", "w"?, "hgt"?}` | Vorschaubild vom Web; `h` = SHA-256 des Quelltexts (16 Zeichen) – passt es nicht, ist das Bild veraltet. Dateien gehören dem Seiten-Eigentümer |

Alte Apps: unbekannte Typen als Rückfall-Karte anzeigen und **unverändert** zurückschreiben (Grundregel oben).

### Vorschaubilder für Mathe und Mermaid (2.5, P6-1, `render1`)

Das Web zeichnet Mathe (KaTeX) und Mermaid-Diagramme selbst und lädt beim Speichern ein **PNG** als normale Datei der
Seite hoch (`POST /api/files`, bei fremden Seiten mit `X-Saga-Note` – die Datei gehört dem Seiten-Eigentümer). Apps zeigen
dieses Bild, statt selbst zu rendern (Entscheidung P6-E4 A). Ob ein Server das kann: `/api/version` → `features` enthält
`render1`.

```json
{"id": "m1", "type": "math", "data": {"tex": "\\frac{a}{b}",
  "render": {"png": "/files/<24 hex>", "h": "a576b0ce4208984a", "w": 31, "hgt": 57}}}
{"id": "g1", "type": "code", "data": {"code": "graph TD; A-->B", "language": "mermaid", "view": "preview",
  "render": {"png": "/files/<24 hex>", "h": "c18237e0a535bdb7", "w": 168, "hgt": 138, "stale": true}}}
```

| Feld | Bedeutung |
|---|---|
| `png` | Bild in doppelter Auflösung (höchstens 1 MB), weißer Hintergrund. Laden wie Bilder (`/files/<id>`, `?w=` geht). `svg` ist erlaubt, wird vom Web aber nicht gesetzt |
| `h` | erste 16 Hex-Zeichen von SHA-256 (UTF-8) des Quelltexts (`tex` bzw. `code`) beim Erzeugen |
| `w`, `hgt` | Größe in CSS-Pixeln (Bild = doppelt so groß) – für Platzhalter/Seitenverhältnis |
| `stale` | **setzt nur der Server** beim Speichern, wenn `h` nicht zum aktuellen Quelltext passt; von Clients gesendetes `stale` zählt nicht |

Apps: Bild zeigen, wenn `render.png` da ist; bei `stale: true` darunter „Vorschau veraltet – im Web öffnen“ (Bild trotzdem
zeigen). Quelltext bleibt bearbeitbar; beim Speichern **`render` unverändert mitschicken** – der Server markiert es dann
selbst als veraltet, das Web erzeugt beim nächsten Öffnen ein neues Bild. Ohne `render`: Quelltext/Code-Block zeigen.
`view` (Mermaid): `preview` (Standard), `split`, `code` – nur Darstellung im Web; Apps behalten den Wert.
Veröffentlichen: Mathe als MathML vom Server (`latex2mathml`, Positivliste ohne `href`/`maction`/Farben), Mermaid aus
`render.png` (veraltet oder fehlt → Code-Block).

### Kopplung per QR-Code mit Bestätigung im Web (3660)

Im Web erzeugt man unter „Apps & Geräte“ einen Kopplungs-Code (`POST /api/settings/pair` → `{id, link, qr, expires_in}`,
`link` = `<BASE_URL>/app/pair?c=<code>`; 192 Bit, gilt 2 Minuten bis zum Scan und nur einmal). **Seit 3660 gibt der Server
das Token erst heraus, wenn im Browser „Zulassen“ geklickt wurde.** Wer den QR-Code nur abfotografiert, bekommt nichts.

1. **Scan:** `POST /app/pair` (JSON) `{"code", "device", "platform": "ios"|"macos"|"android"|"linux", "app_key"?: true, "confirm": true}`
   → `202 {"pending": true, "poll": "<Geheimnis>", "interval": 2, "expires_in": 90, "message": "Bitte im Browser bestätigen …"}`.
   Der Code ist ab jetzt an diese Anfrage gebunden. Der Server speichert nur den Hash von `poll`. Das Geheimnis bleibt nur im
   Speicher der App.
2. **Warten:** `POST /app/pair/poll` (JSON) `{"poll"}`, alle `interval` Sekunden, höchstens bis `expires_in` ab der 202-Antwort:

   | Antwort | Bedeutung |
   |---|---|
   | `202 {"pending": true, "interval": 2}` | noch nicht entschieden |
   | `200` wie früher `/app/pair`: `{ok, name, server, device_token, app_key?}` + Sitzungs-Cookie | zugelassen; **einmalig**, danach `410` |
   | `403 {"denied": true}` | im Browser abgelehnt |
   | `403 {"mfa_setup": true, …}` oder `403 {"error"}` | Richtlinie zweiter Faktor bzw. Konto gesperrt (beim Abholen frisch geprüft) |
   | `409 {"conflict": true}` | ein zweites Gerät hat denselben Code gescannt – abgebrochen für beide |
   | `410 {"expired": true}` | Fenster vorbei (90 s ab Scan, auch wenn schon zugelassen, aber nicht abgeholt) oder schon abgeholt |
   | `429` (`Retry-After: 1`, `pending: true`) | schneller als etwa einmal je Sekunde gefragt – kein Fehlversuch, einfach weiter |

   Geht die App in den Hintergrund, pausiert sie und fragt danach weiter, solange die Frist läuft (z. B. Link auf demselben Gerät,
   im Browser zulassen, zurück zur App). Abbruch nur durch den Nutzer, am Fristende oder bei einem Endzustand.
3. **Ohne `confirm`** (ältere Apps): `426 {"error", "upgrade": true}`. Es gibt kein Token, der Code bleibt unberührt. Diesen Apps
   bleibt die Anmeldung über den Browser (`/app/login`, PKCE).
4. Ungültiger, benutzter oder abgelaufener Code: `401`. Unbekanntes `poll`: `401`. Fehlversuche (falscher Code oder `poll`) zählen
   je Client-Adresse: nach 20 binnen 15 Minuten `429` mit `Retry-After` (auch für richtige Codes von dieser Adresse).

**Web:** `GET /api/settings/pair/{id}` → `{"state": "open"|"waiting"|"approved"|"done"|"denied"|"expired"|"conflict",
"expires_in", "user", "request"?: {"device", "platform", "ip", "same_ip", "at"}, "used_by", "expired"}` (`request` ab dem Scan,
`same_ip` = gleiche Adresse wie der fragende Browser, bei IPv6 gleiches /64; `used_by`/`expired` wie früher).
`POST /api/settings/pair/{id}/decide` `{"allow": true|false}` (Sitzung + `X-Saga`, nur wer den Code erzeugt hat; sonst `404`)
wirkt nur im Zustand `waiting`, sonst `409 {"state"}`. Das Web fragt im Wartezustand jede Sekunde und blendet den QR-Code ab
dem Scan aus.

**Alter Server** (vor 3660) antwortet auf `/app/pair` direkt mit `200` und Token: Apps nehmen das wie bisher an.

### App-Version melden (`X-Saga-App`)

Apps senden bei `/app/resume`, `/app/device`, `/app/exchange`, `/app/pair` und `/app/pair/poll` den Kopf `X-Saga-App: <plattform>/<version>`
(`plattform` = `ios`, `android`, `mac`, `windows` oder `linux`; `version` z. B. `2.6.1`, nur Ziffern, Buchstaben, `.+-`, höchstens
32 Zeichen). Ohne gültigen Kopf liest der Server die Version aus dem User-Agent, soweit er eine trägt (`Saga-Android/<v>`,
`SagaApp/<v> (…)`, `Hlidskjalf-Linux/<v>`; iOS nur die Build-Nummer als `b<nr>`). Der Server speichert je Geräte-Anmeldung nur
Plattform, Version und den Zeitpunkt der letzten Meldung (höchstens einmal pro Stunde je Gerät, bei geänderter Version sofort) und
zeigt sie ausschließlich im Admin-Bereich (Seite „Geräte & Apps“); sie ist nie Grundlage einer Zugriffsentscheidung. Kein Gerätemodell,
keine Betriebssystem-Version. Die Linux-App sendet seit 2881 ihre echte Version (vorher fest `Hlidskjalf-Linux/1.0`).

### Sandbox-Modus erkennen (2915)

`/api/version` trägt `"sandbox": true`, wenn der Server mit `SAGA_SANDBOX=1` läuft (Test mit kopierten Daten: nichts geht nach
außen), sonst `false`; `/healthz` antwortet dann mit dem Kopf `X-Saga-Sandbox: 1`. Mitteilungen aufs Gerät kommen in diesem Modus
nicht an. Apps müssen nichts tun; sie dürfen den Zustand anzeigen (z. B. in der Serverinfo). Ältere Server senden das Feld nicht
(= aus).

### Fähigkeiten und Schutz älterer Clients (`X-Saga-Caps`)

Apps melden beim Speichern (`PATCH /api/notes/{id}`), was sie verstehen: Kopf `X-Saga-Caps: inline2,cols6,merge1`
(kommagetrennt; unbekannte Werte werden ignoriert).

- `inline2` = die App erhält die Inline-Formen oben beim Bearbeiten (auch unverstandene: Tags samt Klasse behalten).
- `cols6` = die App kann bis 6 Spalten bearbeiten.
- `merge1` = die App sendet `merge: 1` (siehe „Gleichzeitig bearbeiten“; nur Hinweis, das Feld selbst entscheidet).
- `sync1` = die App schickt den Inhalt synchronisierter Kopien bearbeitet zurück (siehe „Synchronisierte Blöcke“). Ohne
  `sync1` ignoriert der Server `data.blocks` von Kopien.

Ohne Kopf gilt: Browser-Sitzung (Web) = alles; App-Sitzung/Geräte-Schlüssel = nichts davon. Dann schützt der Server:

- **Markenerhalt** (ohne `inline2`, 2.5 P6-3): je Block (gleiche `id`, gleicher Typ) überträgt der Server Farbe
  (`span.hk-c-*`, `mark.hk-bg-*`), Erwähnung (`span.hk-mention`) und Inline-Mathe (`code.hk-math`) aus dem gespeicherten
  Stand auf die **unveränderten Zeichen** der neuen Fassung (Zeichenfolgen-Diff wie beim Zusammenführen). Geänderte oder
  neue Zeichen haben keine Farbe. Erwähnung und Inline-Mathe sind unteilbar: nur wenn ihr ganzer Text unverändert und
  zusammenhängend vorkommt, kommen sie zurück, sonst bleibt der Text. Ein zurückgestuftes `<mark>` (ohne Klasse bzw.
  `cdx-marker`) bzw. `<code>` an derselben Stelle wird ersetzt, eigene Formatierung des Clients (fett, kursiv, Verweise)
  bleibt. Listenpunkte und Tabellenzeilen werden bei geänderter Anzahl über ihren Inhalt zugeordnet.
- **Spalten-Schutz** (ohne `cols6`): Ein Spalten-Block mit genau 4 Spalten, der vorher 5–6 hatte, bekommt die fehlenden
  Spalten zurück (Breiten danach gleich).

Föderation: dasselbe für Gegenstellen ohne die Fähigkeiten `inline2`/`cols6` (`APP-API-FED.md`).

## Erwähnungen (2.5, P6-5, `mention1`)

Personen werden im Inhalt als `span.hk-mention` mit **Kennung** gespeichert (Inline-Vertrag oben), in Kommentaren
(Klartext) als Token `<@REF>`. `REF` ist nie ein Anmeldename: eigenes Konto/lokale Konten = Handle `~…`, Personen anderer
Server = Prinzipal `@name@host`. Ob ein Server das kann: `/api/version` → `features` enthält `mention1`.

**Anzeige.** `GET /api/notes/{id}` und `GET /api/notes/{id}/comments` liefern ein Wörterbuch `people` für alle
Kennungen im Inhalt bzw. in den Kommentaren (dasselbe Format wie bei Personen-Eigenschaften):

```json
"people": {"~abcdefghijklmnop": {"name": "Anna Berg", "avatar": "/api/avatar/…", "me": false, "remote": false},
           "@bert@saga.example": {"name": "Bert (bert@saga.example)", "remote": true, "gone": false},
           "~zyxwvutsrqponmlk": {"name": "Gelöschte Person", "me": false, "gone": true}}
```

Apps zeigen den **aktuellen Namen** aus `people` als Chip (`@Name`, eigenes Konto `me: true` hervorgehoben, `gone`
durchgestrichen), nicht den gespeicherten Text. Unbekannte Kennung (fehlt in `people`): gespeicherten Text zeigen.
Beim Bearbeiten den `span` **unverändert** lassen (Kennung und Text), bei `inline2` ohnehin.

**Setzen.** Auswahl: `GET /api/notes/{id}/people?q=` (Personen mit Zugriff, wie bei Personen-Eigenschaften) – Eintrag
`ref` wird `data-u`, `name` der Text. Personen ohne Zugriff (Teilen-Suche `GET /api/share/targets`, Feld `username`
= Handle) nur über „Seite teilen und erwähnen“: erst `PUT /api/notes/{id}/shares {type: "user", target: <handle>, role:
"view"|"comment"}`, dann einfügen. Erwähnungen von Personen ohne Zugriff speichert der Server nur als Text.
Kommentare: `"body": "Schau mal <@~abcdefghijklmnop>"`.

**Mitteilungen.** `page.mention` (in einer Seite erwähnt; einmal je Seite und Person, erst nach ~20 s, wenn die
Erwähnung dann noch da ist; `block` = Block-ID zum Hinspringen) und `comment.mention` (in einem Kommentar erwähnt,
ersetzt `comment.new`/`comment.reply` für diese Person). Beide abschaltbar wie die anderen Arten. Nicht bei: sich
selbst, Duplikat, Vorlage, Import, Version wiederherstellen, Verschieben.

**Andere Lesepfade.** Veröffentlichen: nur der Name als Text. Markdown-Export/`/api/v1` Markdown/MCP: `@Name`.
`/api/v1` Blöcke: Kennung + `people`. Webhooks enthalten keinen Inhalt.

## Synchronisierte Blöcke (2.5, P6-6, `synced1`)

Ein Block, dessen Inhalt an einer Stelle lebt (Original, Seite A) und auf anderen Seiten als Kopie erscheint. Ob ein
Server das kann: `/api/version` → `features` enthält `synced1`.

| | gespeichert | gelesen (`GET /api/notes/{id}`) |
|---|---|---|
| Original | `{"sid", "blocks": [...]}` | dazu `"src": {"original": true, "refs": N}` (N = Seiten mit Kopien) |
| Kopie mit Zugriff auf A | `{"sid"}` | `{"sid", "blocks": [...], "src": {"note": A, "block": "<id>", "role": "owner"\|"edit"\|"comment"\|"view", "rev": R, "refs": N}}` |
| Original gelöscht | `{"sid"}` | letzter Inhalt, `src.gone: true`, `role: "view"` |
| Kein Zugriff auf A | `{"sid"}` | `{"sid", "src": {"noaccess": true}}` – kein Inhalt, kein Titel, keine Seiten-ID |
| Unbekannte `sid` | `{"sid"}` | `{"sid", "src": {"missing": true}}` |

**Anzeige (alle Apps).** Farbiger Rahmen, Kopfzeile „Synchronisiert“ bzw. „Original“ + „auf N weiteren Seiten“,
Knopf „Original öffnen“ (`src.note`, Block `src.block`). `noaccess`: „🔒 Synchronisierter Block – kein Zugriff“.
`gone`: letzter Stand nur lesend, „Original gelöscht“.

**Bearbeiten in der Kopie (mit `X-Saga-Caps: …,sync1`).** Die App schickt die Kopie mit bearbeitetem `data.blocks` und
unverändertem `data.src` (mindestens `src.rev`) zurück. Der Server schreibt den Inhalt per Zusammenführen (Stufe 1) ins
Original, wenn die Person dort `edit` hat und A nicht gesperrt ist; gespeichert wird in der Seite selbst nur `{sid}`.
Antwort des `PATCH`: `"synced": {"<sid>": "ok"|"merged"|"denied"|"locked"|"gone"|"stale"}` und `"synced_rev":
{"<sid>": R}` (→ als `src.rev` übernehmen). `R` ist ein **undurchsichtiger Wert**: unverändert zurückgeben, nicht
vergleichen, nicht als Revision von A deuten (Ganzzahl; 64 Bit vorsehen, heute unter 2^31). Weicht das Original nach dem
Speichern vom Eingereichten ab, merkt sich der Server die eingereichte Fassung unter `R` und nimmt sie beim nächsten
Speichern als Basis: Die App darf ihren Inhalt weiter anzeigen, fremde Änderungen bleiben erhalten. Ist die Fassung nicht
mehr da (Aufbewahrung 24 h, höchstens 30 Stände) oder stammt `R` von einer anderen Person: `stale`.
**Ausnahme:** Übernimmt die App den `body` derselben Antwort (zusammengeführte Seite), gilt auch das `src.rev` aus diesem
`body` – es dann nicht mit `synced_rev` überschreiben, denn die App zeigt jetzt den neuen Stand.

`stale`/`denied`/`locked`: nichts übernommen – Seite neu laden.

Rolle `view`/`comment`, gesperrt oder `gone`: Inhalt nur lesend zeigen. Ohne `sync1` (ältere Apps): Block als
Rückfall-Karte, `data.blocks` wird ignoriert.

**Anlegen** (Web; Apps später): neues Original = Block mit `blocks` und ohne bzw. mit selbst erzeugter `sid`
(16 Zeichen `[A-Za-z0-9]`); Kopie = Block nur mit `sid` (braucht mindestens `view` auf A, sonst fällt er weg).
API-Schlüssel mit `roots` legen ein Original ohne `sid` an, siehe `docs/API.md`.

**Schachtelung.** Für die Grenze einer Seite (8 Ebenen) zählt nur, was die Seite selbst speichert – der eingesetzte
Inhalt einer Kopie nicht (gelesen kann eine Seite deshalb bis 17 Ebenen tief sein). Beim Durchschreiben gilt die Grenze an
der Stelle, an der das Original steht: Würde es damit zu tief, antwortet der `PATCH` mit 400 und Meldung, und **nichts**
wird gespeichert (auch nicht die Seite selbst). Eingaben behalten und die Meldung zeigen.

Synchronisierte Blöcke in synchronisierten Blöcken löst der Server auf. Verschieben des Originals (`blocks/move`) führt
die Kopien nach. Liegt in einem synchronisierten Block ein Ausklappblock mit einem weiteren synchronisierten Block, gehört
dieser beim Bearbeiten in der Kopie zum Inhalt des äußeren: die App schickt ihn mit allen Daten zurück, wie sie ihn gelesen
hat. Innen weggelassenes `blocks` behält den Inhalt, `[]` leert ihn.

**Andere Lesepfade.** Suche/Rückverweise: Inhalt zählt nur für A. Veröffentlichen von B: Inhalt nur, wenn A demselben
Konto gehört oder selbst veröffentlicht ist. Export/Markdown: Inhalt nach den Rechten der exportierenden Person.
`/api/v1`/MCP: wie GET; Tokens mit `roots` sehen Kopien eines Originals außerhalb der Bäume als `noaccess`. Webhook
`page.updated` kommt für A, wenn über eine Kopie geschrieben wurde.

## Blöcke auf eine andere Seite verschieben (2.5, P6-4, `move1`)

`POST /api/notes/{a}/blocks/move` – Server-Endpunkt in **einer** Transaktion (Clients lösen das nie selbst über zwei
Speichervorgänge). Ob ein Server das kann: `/api/version` → `features` enthält `move1`.

```json
{"ids": ["b1", "b7"], "to": 456, "rev_a": 12, "rev_b": 30, "after": "z1"}
```

| Feld | Bedeutung |
|---|---|
| `ids` | Block-IDs auf Seite `a` (1–200, beliebige Tiefe). Kinder (Spalten-/Toggle-Inhalt) wandern mit; liegt eine ID in einem anderen gewählten Block, zählt der äußere. Reihenfolge im Ziel = Reihenfolge in `a` |
| `to` | Zielseite (positive ID). Negative IDs (Seiten anderer Saga-Server) → `400 {"federated": true}`: dort nur **„Kopieren nach …“** (Client fügt die Blöcke per normalem Speichern ein, Dateien über `POST /api/files/copy`) |
| `rev_a` | Pflicht: bekannte Revision von `a`. Veraltet → `409 {"error": "conflict", "rev_a", "rev_b"}` (kein Zusammenführen): erst speichern/neu laden, dann erneut |
| `rev_b` | optional, wie `rev_a` für das Ziel |
| `after` | Block-ID im Ziel, hinter der eingefügt wird (auch in Spalten/Toggles; Spalten-Blöcke werden dort aufgelöst). Fehlt: `at` |
| `at` | `"end"` (Standard) oder `"start"` – oberste Ebene des Ziels |

Antwort `200`: `{"ok": true, "rev_a", "rev_b", "ids": [IDs im Ziel], "renamed": {alt: neu}, "files_copied", "unsigned", "comments", "updated"}`.
Die Revisionen sind die neuen Stände, nicht immer „alt + 1“: Wandert das Original eines synchronisierten Blocks mit, liegt
`rev_b` auch über der Revision von `a`. Dasselbe gilt für die `rev` in der Antwort eines `PATCH`, mit dem eine Seite die neue
Heimat eines Originals wird. Immer die gemeldete Zahl übernehmen.

- **Rechte**: Rolle `edit` (oder Eigentümer) auf **beiden** Seiten, sonst 403 bzw. 404 (kein Zugriff). Gesperrte Seite → 423;
  Datenbank als Ziel, Text-Notizen, `a == to` → 400; unbekannte ID oder `after` → 404.
- **IDs** bleiben; nur bei Kollision im Ziel vergibt der Server neue (`renamed`).
- **Kommentare** an den Blöcken (auch an inneren) wandern mit (Seite, Eigentümer, ggf. neue Block-ID).
- **Dateien** (Bilder, Anhänge, `render`): gleicher Eigentümer → unverändert. Anderer Eigentümer → Kopie für den
  Eigentümer des Ziels (zählt bei ihm; voll → `507 {"quota": true}`, nichts geändert). Das Original bleibt.
- **Signaturen**: Schaltflächen mit Vorlage bleiben nur bei gleichem Eigentümer (und wenn er selbst verschiebt) signiert,
  Nextcloud-Blöcke nur für eigene Dateien der verschiebenden Person; sonst Signatur weg (`unsigned`, Block im Ziel inaktiv).
- **Versionen**: beide Seiten werden vorher als Version gesichert, danach `rev+1`; Live-Ereignisse wie beim Speichern.
- **Rückgängig** = derselbe Aufruf in Gegenrichtung (`to` = alte Seite, `after` = alter Vorgänger bzw. `at: "start"`).
- Apps: danach beide Seiten neu laden (bzw. die offene über das normale Live-Ereignis).

## Gleichzeitig bearbeiten: blockweises Zusammenführen (2.5, P3 Stufe 1)

Statt `409` führt der Server (bei föderierten Seiten der Eigentümer-Server, Fähigkeit `merge1`, `APP-API-FED.md` Abschnitt 8) zwei Fassungen einer Seite
**blockweise zusammen**. Die Merge-Logik gibt es nur im Server (`saga/merge.py`); Apps führen nur Buch. Testvektoren:
`tests/vectors/merge.json` (Basis, meins, deren → erwartet). Alte Apps ohne `merge` bekommen weiterhin `409`.

### Voraussetzung: eindeutige Block-IDs

Jeder Block – auch in Spalten, Toggles und `synced` – hat eine eindeutige `id` (`[A-Za-z0-9_-]{1,40}`). Apps vergeben
für neue Blöcke zufällige IDs (10 Zeichen) und behalten IDs beim Bearbeiten, Verschieben (auch in/aus Spalten und
Toggles) und Umwandeln. Fehlt eine ID oder ist sie doppelt, vergibt der Server beim Speichern eine neue (die erste
doppelte behält ihre). Alte Stände ohne eindeutige IDs liefert `GET /api/notes/{id}` mit **deterministisch**
ergänzten IDs (gleich für alle Clients, Kommentare/Widgets/Anker daran bleiben gültig) – Apps übernehmen sie einfach.

### Speichern (`PATCH /api/notes/{id}`)

| Feld | Bedeutung |
|---|---|
| `rev` | wie bisher: Revision, auf der der Client beruht (ohne `rev` kein Zusammenführen) |
| `merge: 1` | der Client kann eine zusammengeführte Antwort übernehmen. Ohne: bei veralteter `rev` `409` wie bisher |
| `base: "sent"` | optional: die Basis ist **die zuletzt eingereichte Fassung** zu `rev` (nicht der zurückgegebene Stand) – siehe Rebase |
| `bases: {blockId: rev}` | optional, höchstens 500: für einzelne Blöcke eine ältere Basis (eingereichte Fassung jener Revision) |

Antwort `200` (zusammengeführt, d. h. `rev` war veraltet bzw. `base`/`bases` gesetzt):

```json
{"ok": true, "rev": 12, "updated": 1793117573.4, "body": "<Inhalt wie GET>", "format": "blocks", "title": "…",
 "merged": {"from": 10, "conflicts": ["a1-k"], "restored": ["b2"], "lost": ["db7"], "title_lost": true}}
```

- `body`/`title`/`rev` = neuer Stand, so wie `GET` ihn dieser Person zeigt (verdeckte Verweise maskiert).
- `conflicts`: neue Konfliktblöcke (siehe unten). `restored`: Blöcke, die man gelöscht hatte, die aber jemand anderes
  inzwischen geändert hat (sie bleiben). `lost`: Blöcke, bei denen ein Nicht-Text-Feld beidseitig verschieden geändert
  wurde – die eigene Fassung gilt, die andere liegt in den Versionen (dezenter Hinweis). `title_lost`: Titel ebenso.
- Ohne `merged` in der Antwort wurde ganz normal gespeichert.
- `409` mit `merge: 1` nur noch, wenn die Basis nicht mehr vorliegt (älter als 24 h bzw. 30 Revisionen) – dann der
  bisherige Konfliktdialog. Ältere Server kennen `merge` nicht: `409` wie bisher, Dialog bleibt im Code.

### Regeln (Kurzform; genau: Testvektoren)

- Verschiedene Blöcke geändert/eingefügt/gelöscht → alles bleibt; neue Blöcke beider Seiten am selben Anker: die des
  Servers zuerst. Gelöscht gegen geändert → die Änderung gewinnt (`restored`). Reihenfolge: einseitig übernommen,
  beidseitig die des Servers plus eigene Verschiebungen ohne Kollision. Verschieben zwischen Listen: eigene Position.
- Gleicher Block: je Feld (`level`, `tunes.hkstyle`, `checked` …). Textfelder (`text`, `title`, `caption`, Listenpunkte,
  Tabellenzellen, `code`) zeichenweise inkl. Formatierung; Verweise, `<time>`, Erwähnungen und Inline-Mathe sind je eine
  Einheit; der Mathe-Block (`tex`) wird nie gemischt.
- **Überschneidung im Text → Konfliktblock**: die Fassung des Servers bleibt an der Stelle, die eingereichte steht als
  **neuer Block direkt darunter** mit `tunes.hkconflict = {by, name, at, of}` (`by` Handle bzw. Prinzipal, `of` = ID des
  Originals). Darstellung: gelber Rand + „Fassung von {name} – Übernehmen / Verwerfen“. Übernehmen = Original (`of`)
  löschen und `hkconflict` entfernen; Verwerfen = Konfliktblock löschen; dann normal speichern. Vorher sichert der
  Server eine Version. Alte Apps sehen einen normalen Absatz (unbekannte Tunes unverändert zurückschreiben).

### Rebase im Client (ohne eigene Merge-Logik)

1. Vor dem Senden den eingereichten Inhalt merken (`sent`).
2. Antwort mit `merged`: Ist der Editor seit dem Senden unverändert, den Inhalt der Antwort blockweise übernehmen
   (geänderte Blöcke ersetzen, Fokus im eigenen Block halten). Wurde weitergeschrieben: lokalen Stand behalten, `rev`
   übernehmen und beim nächsten Speichern `merge: 1, base: "sent"` senden – der Server nimmt dann die eingereichte
   Fassung als Basis und bringt die fremden Blöcke mit der nächsten Antwort.
3. Antwort ohne `merged`: wie bisher (`rev` übernehmen).
4. Feiner (optional): je lokal geänderten Block die `rev` merken, auf der die Änderung beruht, und als `bases` senden.
5. Fremde Änderung ohne eigenes Speichern (`note.changed` mit höherer `rev`): `GET` und blockweise übernehmen, ungespeicherte
   eigene Blöcke behalten (bzw. einfach sofort mit `merge: 1` speichern). Kein „Neu laden“-Hinweis mehr nötig.
   Sparsamer: `GET /api/notes/{id}?since=<bekannte rev>` → statt `body` ein `delta {from, blocks}`: `blocks` ist die
   aktuelle Reihenfolge der obersten Ebene, unveränderte Blöcke nur als `{"id"}` (eigenen Stand von `from` nehmen),
   geänderte/neue vollständig. Liegt die Basis nicht mehr vor (bzw. Text-Seite, ältere Server): ganz normal mit `body`.
   Alle anderen Felder wie ohne `since`.
6. Kopf `X-Saga-Caps: …,merge1` melden (siehe Inline-Vertrag).
7. Seiten anderer Server (negative IDs): derselbe Weg, wenn `remote.caps` `merge1` enthält – sonst ohne `merge` speichern
   und bei `409` den Konfliktdialog zeigen (`APP-API-FED.md` Abschnitt 8). Konfliktblöcke fremder Personen tragen in
   `hkconflict.by` deren Prinzipal (`@name@host`) bzw. einen Handle, `name` ist der Anzeigename.
8. Nach „Version wiederherstellen“ (neue `rev`) führt der Server wie nach jedem Speichern zusammen.

### Anwesenheit je Block

`POST /api/presence` nimmt zusätzlich `block` (ID des fokussierten Blocks oder `null`; nur zusammen mit `editing: true`
wirksam). Senden bei Blockwechsel (höchstens etwa 1×/s; schnellere Meldungen ändern nur den Block), sonst wie bisher
alle ~20 s; ohne `block` bleibt der zuletzt gemeldete. Antwort und Ereignis `presence` liefern je Person zusätzlich
`block` und `color` (Palette, stabil je Person). Darstellung: farbiger Rand links am Block + „{name} bearbeitet“ –
nur Hinweis, keine Sperre. Ältere Clients ignorieren die Felder. Föderiert gleich (negative `note_id`), wenn der
Server der Seite `presence2` kann (`remote.caps`); dann höchstens 1 Blockwechsel/s, schnellere → `{"skipped": true}`.

## Widgets in Seiten (2.5, Etappe 1)

Neuer Blocktyp **`widget`** (nicht verwechseln mit den Home-Bildschirm-Widgets der Apps unter `/api/app/…`). Fünf Arten:
Uhr, Countdown, Fortschritt, Kennzahl, Zitat. Ältere Server speichern den Block unverändert (unbekannter Typ), liefern aber
keine Werte (`GET …/widgets` → 404). `MIN_APP` bleibt; Bearbeiten der Einstellungen in den Apps ist für Etappe 1 nicht
nötig (Hinweis „Im Web bearbeiten“), **Regel 0 gilt**: Widget-Blöcke unverändert zurückschreiben.

```json
{"id": "a1b2c3", "type": "widget",
 "data": {"v": 1, "kind": "metric", "size": "m", "style": "card", "accent": "blue", "title": "Offene Aufgaben",
          "cfg": {"db": 123, "view": "offen", "agg": "count", "prop": "", "fmt": "num"}}}
```

| Feld | Werte (der Server bereinigt beim Speichern, auch in Spalten und Toggles) |
|---|---|
| `kind` | `clock`, `countdown`, `progress`, `metric`, `quote`. Andere Werte bleiben **unverändert** gespeichert (neuere Version) – Clients zeigen „Widget – neuere Version nötig“. |
| `size` | `s`, `m` (Standard), `l` – Höhe/Schriftgröße. Sonst entfernt. |
| `style` | `card` (Standard), `plain`. |
| `accent` | Palette `gray … red` oder fehlt (= Akzentfarbe). |
| `title` | Klartext (ohne HTML, ohne Steuerzeichen), höchstens 80 Zeichen, optional. Nur er landet in Suche/Klartext. |
| `id` | Block-ID; der Server vergibt eine neue, wenn sie fehlt, ungültig (`[A-Za-z0-9_-]{1,40}`) oder auf der Seite doppelt ist. Die Werte kommen je `id`. |

`cfg` je Art (Unbekanntes fällt weg, falsche Typen werden zum Standard):

| kind | cfg | Rechnet |
|---|---|---|
| `clock` | `tz` (IANA, `""` = Zeitzone des Betrachters), `h24` (Standard true), `sec`, `analog` (bool) | Client |
| `countdown` | `date` `"YYYY-MM-DD"` (sonst `""`), `time` `"HH:MM"` oder `""`, `dir` `until`/`since`, `unit` `days`/`auto` (auto: unter einem Tag Std./Min.) | Client |
| `progress` | `src` `fixed`: `value` (Zahl, Standard 0), `max` (Zahl > 0, Standard 100). `src` `db`: `db` (ID), `view` (Ansicht-ID, `""` = erste), `mode` `checked` (Anteil angehakt der Eigenschaft `prop`, max = Zeilen) / `sum` (Summe von `prop` bis `goal` > 0). **fix27:** `src` `tasks` (ohne weitere Felder) | Client bei fixed, Server bei db/tasks |
| `metric` | `db`, `view`, `agg` `count/sum/avg/min/max/pct_checked`, `prop` (bei count `""`), `fmt` `num/pct/eur`, `goal` (optional, Zahl → `max`). **fix27:** `src` `tasks`: nur `agg` `open/due_today/overdue/done_week` (sonst `open`), `fmt` `num`, `goal` optional | Server |
| `quote` | `src` `fixed`: `items` (≤ 20 Klartexte je ≤ 300 Zeichen). `src` `db`: `db`, `view`, `prop` (`""` = Titel). `pick` `daily` (Tag + Block-ID, deterministisch) / `open` (zufällig je Abruf) | Server |

`db` ist immer eine Datenbank **dieses** Servers (positive ID); negative IDs speichert der Server als `null`.

**`GET /api/notes/{id}/widgets[?tz=<IANA>]`** (ab Rolle *Lesen*, wie die Seite) → `{"widgets": {"<block_id>": W, …}}` für
alle Widgets der **gespeicherten** Seite, die der Server rechnet (Fortschritt aus einer Datenbank, Kennzahl, Zitat; auch in
Spalten/Toggles; höchstens 50, weitere `too_big`). `tz` bestimmt „heute“ (Filter der Ansicht, Zitat des Tages), ungültig →
`400`. Seiten anderer Server (negative ID): siehe `APP-API-FED.md` – ohne Fähigkeit `widgets1` kommt
`{"widgets": {}, "unsupported": true}` (Clients zeigen „Widget nur auf dem Ursprungsserver“).

**`POST /api/notes/{id}/widgets/preview[?tz=…]`** `{"block": {"id"?, "type": "widget", "data": {…}}}` (ab Rolle
*Bearbeiten*) → `{"widget": W}` für einen noch nicht gespeicherten Block (Live-Vorschau beim Einrichten).

```json
W = {"kind": "metric", "value": 4, "max": 10, "text": null, "fmt": "num", "as_of": "2026-10-27T08:00:00Z", "error": null}
```

- `value`/`max`: Zahl oder `null` (`null` = „–“, z. B. Summe ohne Zahlen). Fortschritt: `value` von `max`; Kennzahl:
  `max` = `goal`. `text`: Zitat. `fmt`: Kennzahl (`pct_checked` immer `pct`), sonst `null`.
- `src_name` (ab 2.5, optional): Titel der Quell-Datenbank bei `metric` und `progress` mit `src` `db` (≤ 130 Zeichen) für
  die Kontextzeile „Rechenart · Quelle“ bzw. „Quelle“. Nur, wenn der Betrachter die Datenbank sehen darf; fehlt auf
  veröffentlichten Seiten, bei Fehlern und bei `src` `tasks`. Föderierte Kopien reichen ihn bereinigt weiter.
- `error`: `null` | `no_access` (Betrachter darf die Quell-Datenbank nicht sehen – dann **keine** Werte und kein Name,
  auch nicht für nicht vorhandene IDs) | `gone` (Datenbank im Papierkorb) | `bad_cfg` (unvollständig, Eigenschaft
  unbekannt) | `too_big` (mehr als 5000 Zeilen, wie `LIMIT_MAX` von `…/rows`).
- Gerechnet wird **mit den Rechten des Betrachters** an der Quelle (nicht des Seiteneigentümers); Zeilen wie
  `GET …/rows?view=<view>` (gleiche Filter-Semantik, Nicht-Eigentümer ohne archivierte Zeilen). Aggregation wie die
  Fußzeile der Datenbank-Tabelle im Web: Zahlen sind Zahlwerte und nicht leere Texte, die `Number()` versteht; Ergebnis auf
  2 Stellen; `pct_checked` ganze Prozent. Gemeinsame Testvektoren: `tests/widget_vectors.json`.
- Zwischenspeicher 60 s je (Konto, Seite, Block, Einstellungen, Zeitzone, Tag) **und Stand der Quelle** (fix27 #3: neue,
  geänderte, gelöschte, archivierte Zeilen und Änderungen an Schema/Ansichten rechnen beim nächsten Abruf sofort neu;
  `src` `tasks` wird immer frisch gerechnet); Rechte an Seite und Quelle prüft jeder Abruf neu. Apps laden die Werte beim Öffnen der Seite und beim Zurückkehren in den Vordergrund, das Web zusätzlich alle
  60 s und nach dem Speichern.

**Quelle Saga-Aufgaben (fix27 E3, `src: "tasks"`):** die Aufgaben (`/api/tasks`) der **betrachtenden** Person – auf einer
geteilten Seite sieht also jede Person ihre eigenen. Kennzahl: `open` = offen, `due_today` = offen und heute fällig,
`overdue` = offen und vor heute fällig, `done_week` = in dieser Woche erledigt (`done_at`). Fortschritt: `value` = diese
Woche erledigt, `max` = diese Woche erledigt + offen mit Fälligkeit in dieser Woche (`max` kann 0 sein → „–“ bzw. 0 %).
Woche = Montag bis Sonntag, „heute“ in `tz`. Personen anderer Server und veröffentlichte Seiten: `error` `no_access`.
Ältere Server kennen `src: "tasks"` nicht: Kennzahl → `bad_cfg`, Fortschritt wird beim Speichern zu `fixed` – Clients
schreiben den Block unverändert zurück (Regel 0) und bieten die Quelle nur an, wenn der Server sie kennt – Erkennen:
`POST …/widgets/preview` mit `{"kind": "metric", "cfg": {"src": "tasks"}}` liefert dann einen Wert statt `bad_cfg`.

**Darstellung (alle Clients):** Karte mit Titel (oder ohne Rahmen bei `plain`), Akzentfarbe aus der Palette, Größen s/m/l.
Uhr tickt lokal (Sekunde bzw. Minute), Countdown minütlich nach Kalendertagen (heute = „heute“). Fehlerzustände
freundlich: „Kein Zugriff auf die Datenquelle“, „Die Datenquelle gibt es nicht mehr“, „Widget noch nicht fertig
eingerichtet“, „Zu viele Einträge für ein Widget“. **Veröffentlichen:** statisch ohne JS (Uhr = Datum des Abrufs, Countdown
= Tagesstand, Fortschritt als Balken mit Klasse `pb-NN` in 5-%-Schritten); Werte aus einer Datenbank nur, wenn sie
demselben Konto gehört – sonst entfällt das Widget. **Markdown-Export:** eine Zeile `**<Titel oder Art>:** <Wert>`
(„(Stand <Datum>)“ bei Datenbank-Werten; ohne Zugriff `–`).

## Widgets Etappe 2 und Diagramme (2.5, Paket 4)

Vier neue Widget-Arten (`kind`): **`weather`**, **`habit`**, **`upcoming`**, **`chart`** – alle rechnet der Server, `W` trägt
zusätzlich **`data`** (strukturiert je Art; bei `error` immer `null`). `value`/`max`/`text` bleiben als Kurzform (Markdown,
alte Logik). Dazu die Datenbank-Ansicht **`type: "chart"`** mit derselben Rechnung. Fähigkeiten in `/api/version`
`features`: `weather1`, `habit1`, `upcoming1`, `chart1` – Apps zeigen die Arten nur mit passendem Server; ältere Apps zeigen
„Widget – neuere Version nötig“ bzw. die Diagramm-Ansicht als Tabelle (unbekannter Ansichtstyp). `MIN_APP` bleibt.
**Einrichten nur im Web**, Apps zeigen an; Gewohnheiten zusätzlich **abhaken**. Regel 0 gilt weiter (Blöcke und
`view.chart` unverändert zurückschreiben).

```json
W = {"kind": "chart", "value": 65.5, "max": null, "text": null, "fmt": "eur", "as_of": "2026-10-27T20:00:00Z", "error": null,
     "data": { … je Art, siehe unten … }}
```

Neue Fehlercodes in `error`: `disabled` (Wetter vom Admin ausgeschaltet), `unavailable` (Wetterdienst nicht erreichbar und
kein Stand im Speicher). Clients zeigen „Wetter ist auf diesem Server ausgeschaltet“ / „Wetterdaten gerade nicht erreichbar“.

### Wetter (`kind: "weather"`, weather1)

cfg: `{"place": "Hamburg", "lat": 53.55, "lon": 9.99, "units": "metric"|"imperial", "days": 0..7}` – Koordinaten speichert
der Server auf **2 Nachkommastellen** gerundet (~1 km), `place` Klartext ≤ 80, `days` Standard 5 (heute + N Tage). Ohne
Koordinaten: `bad_cfg`.

```json
"data": {"now": {"t": 12.3, "code": 3, "wind": 14},
         "days": [{"d": "2026-10-27", "min": 6, "max": 13, "code": 61, "rain": 70}, …],
         "units": "metric", "stale": false, "place": "Hamburg"}
```

- `days[0]` ist **heute** (Notion-Vorbild: groß „jetzt“, darunter die folgenden Tage als Zeile), insgesamt `days + 1` Einträge.
  `t/min/max` in °C bzw. °F, `wind` in km/h bzw. mph, `rain` = Regenwahrscheinlichkeit in % (oder `null`). `value` = `now.t`.
- `stale: true` = letzter Stand (bis 6 h alt), weil der Dienst gerade nicht antwortet. `as_of` = Zeit des Abrufs.
- **Pflicht:** in jeder Darstellung der Hinweis „Wetterdaten: Open-Meteo.com“ (CC BY 4.0).
- Datenquelle: Der **Server** ruft Open-Meteo ab (Browser/Apps nie), Zwischenspeicher 30 min je Ort.
- Ortssuche (nur Web-Einrichten): **`GET /api/widgets/geocode?q=<2–80 Zeichen>`** → `{"results": [{"name", "admin",
  "country", "lat", "lon"}], "error": null}` (≤ 8, gerundet); `409 {"error": "disabled"}` wenn aus, `429` ab 30 Suchen je
  Minute und Konto, `502 {"error": "unavailable"}`.

WMO-Wettercodes → Symbol (gemeinsame Tabelle; Apps: SF Symbols / Material / Adwaita, Web: Emoji). Gilt der größte
Eintrag ≤ code:

| ab code | Bedeutung | Web | SF Symbol | Material |
|---|---|---|---|---|
| 0 | klar | ☀️ | `sun.max` | `wb_sunny` |
| 1 | überwiegend klar | 🌤️ | `sun.min` | `wb_sunny` |
| 2 | teils bewölkt | ⛅ | `cloud.sun` | `partly_cloudy_day` |
| 3 | bedeckt | ☁️ | `cloud` | `cloud` |
| 45 | Nebel (45, 48) | 🌫️ | `cloud.fog` | `foggy` |
| 51 | Nieselregen (51–57) | 🌦️ | `cloud.drizzle` | `grain` |
| 61 | Regen (61–65) | 🌧️ | `cloud.rain` | `rainy` |
| 66 | gefrierender Regen (66, 67) | 🌧️ | `cloud.sleet` | `weather_mix` |
| 71 | Schnee (71–75) | 🌨️ | `cloud.snow` | `ac_unit` |
| 77 | Schneegriesel | 🌨️ | `cloud.snow` | `ac_unit` |
| 80 | Regenschauer (80–82) | 🌦️ | `cloud.heavyrain` | `rainy` |
| 85 | Schneeschauer (85, 86) | 🌨️ | `cloud.snow` | `ac_unit` |
| 95 | Gewitter (95–99) | ⛈️ | `cloud.bolt.rain` | `thunderstorm` |

### Gewohnheiten (`kind: "habit"`, habit1)

Datenquelle ist eine **Datenbank**: eine Zeile je Tag (Datums-Eigenschaft), je Gewohnheit ein Häkchen (Galerie-Vorlage
„Gewohnheiten“). cfg: `{"db", "view", "date": "<date-pid>", "habits": ["<checkbox-pid>", …≤ 6], "range": 7|14|30, "goal": 1..7?}`.

```json
"data": {"days": ["2026-10-21", …, "2026-10-27"], "today": "2026-10-27", "can_check": true, "goal": 5,
         "habits": [{"pid": "sport", "name": "Sport", "done": [false, true, …], "streak": 4, "pct": 71, "week": 3}]}
```

- `days` = Zeitraum bis **heute** (in `tz`), `done[i]` gehört zu `days[i]`. Mehrere Zeilen am selben Tag zählen als ODER;
  Datum mit Uhrzeit/Zeitraum zählt am (lokalen) Starttag. `streak` = Tage in Folge bis heute – ist heute noch offen, zählt
  die Serie bis gestern. `pct` = ganze Prozent der Tage im Zeitraum, `week` = erledigte Tage dieser Woche (Mo–So).
  `value` = heute erledigte Gewohnheiten, `max` = Anzahl Gewohnheiten.
- `can_check`: Betrachter hat **Bearbeiten** an der Quell-Datenbank (sonst Raster nur lesend).
- **Abhaken:** **`POST /api/notes/{seite}/widgets/{block_id}/habit[?tz=]`** `{"pid": "<habit-pid>", "day": "JJJJ-MM-TT",
  "on": true|false}` → `{"widget": W}` (neuer Stand). Erlaubt: Lesen an der Seite und Bearbeiten an der Datenbank (sonst
  `403`); `pid` muss im Widget gewählt sein, `day` zwischen heute − (range − 1) und heute (sonst `400`). `on: true` setzt das
  Häkchen in der ersten Zeile dieses Tages (in der Ansicht des Widgets) oder legt eine neue Zeile an (Titel = Datum, Datum
  gesetzt, **ohne** Standard-Vorlage); `on: false` entfernt es in allen Zeilen des Tages. Normaler Speicherweg (Live,
  Versionen). Seiten anderer Server (negative ID): gleicher Aufruf, mit Fähigkeit `widgets2`, sonst `409`.

### Anstehendes (`kind: "upcoming"`, upcoming1)

**Immer die Daten der betrachtenden Person** – auch auf geteilten Seiten (P4-E3): ihre CalDAV-Kalender, ihre offenen
Saga-Aufgaben mit Fälligkeit, Zeilen gewählter Datenbanken mit **ihren** Rechten. Nie zwischengespeichert, nie
veröffentlicht, über Servergrenzen immer `no_access`. cfg: `{"days": 1..14 (7), "cal": true, "tasks": true, "overdue": true,
"dbs": [{"db", "view", "date": "<pid>", "mine": true?} …≤ 5], "limit": 5..30 (10)}`.

```json
"data": {"from": "2026-10-27", "days": 7, "more": 0, "errors": 0,
         "items": [{"k": "event", "title": "Zahnarzt", "start": "2026-10-27T14:00:00+01:00", "end": "…", "allday": false,
                    "color": "#4184e4", "cal": "Privat", "note": null, "task": null, "overdue": false},
                   {"k": "task", "title": "Steuer", "start": "2026-10-29", "end": null, "allday": true, "color": null,
                    "cal": null, "note": null, "task": 17, "overdue": false},
                   {"k": "row", "title": "Abgabe", "start": "2026-10-30", "end": null, "allday": true, "color": null,
                    "cal": null, "note": 4711, "task": null, "overdue": false}]}
```

- Zeitraum `[from, from + days)`; überfällig (`overdue: true`, Start vor heute): offene Aufgaben und nicht erledigte Zeilen
  (Status-Gruppe „Erledigt“ bzw. erstes Häkchen) – mit `overdue: false` in cfg weggelassen. Sortiert nach Tag, ganztägig
  zuerst, dann Uhrzeit. Clients gruppieren nach Tag („Überfällig“, „Heute“, „Morgen“, Datum).
- `note` → Eintrag öffnen, `task` → Aufgabe; Termine nur anzeigen. `more` = weitere über `limit`, `errors` = nicht
  erreichbare Quellen (Kalender, Datenbank ohne Zugriff). `value` = Anzahl aller Einträge.
- `mine: true` (person1): aus dieser Datenbank nur Zeilen, in denen die betrachtende Person in einer Personen-Eigenschaft
  steht. Datumswerte mit Uhrzeit zählen am Tag in `tz` der Anfrage; Zeiträume tragen `end`.

### Diagramme (`kind: "chart"` und Ansicht `type: "chart"`, chart1)

**Eine Logik** (`saga.dbcalc.chart`): Widget und Ansicht liefern bei gleicher Spec dieselben Reihen; Aggregation wie
Fußzeile/Kennzahl/Rollups. Filter/Sortierung der Ansicht (`view`) wirken davor. Spec (Widget-cfg mit `db`, `view`;
Ansicht `view.chart`):

| Feld | Werte |
|---|---|
| `type` | `bar`, `hbar`, `line`, `area`, `pie`, `donut`, `number` |
| `x` | Eigenschaft zum Gruppieren (`title` erlaubt): Auswahl/Status (Optionsreihenfolge + Farben), Mehrfachauswahl/Relation/Person (eine Zeile zählt in jeder Gruppe; Person: `key` = Kennung wie in `/rows`, `label` = Anzeigename, nie der Anmeldename; veröffentlicht nicht möglich), Häkchen (Ja/Nein), Datum/Erstellt/Bearbeitet (Eimer), Zahl, Text/URL, Formel/Rollup nach `rtype` |
| `bucket` | nur Datum: `day`, `week` (ab Montag), `month` (Standard), `quarter`, `year` – in `tz` |
| `status` | `true`: Status-Eigenschaft nach Gruppen `todo/doing/done` statt Optionen |
| `series` | zweite Gruppierung (nur `bar/hbar/line/area`), ≤ 10 Reihen (Rest „Andere“) |
| `agg`, `y` | `count` (ohne `y`), `sum/avg/min/max` (Zahl/Formel/Rollup mit Zahl), `pct_checked` (Häkchen, `fmt` = `pct`) |
| `sort` | `x` (natürlich), `y_desc`, `y_asc`, `manual` mit `order` (Schlüssel) |
| `limit` | 3..50 Kategorien (Standard 20, Datum 50); mehr → Top-N + „Andere“ (Datum: die jüngsten) |
| `cumulative`, `stack`, `empty: "show"`, `fmt` `num/pct/eur`, `goal` (Zahl, Ziellinie) | optional |

Ergebnis (`W.data` bzw. `chart` der Ansicht):

```json
{"type": "bar", "x_kind": "cat"|"date", "bucket": "month",
 "cats": [{"key": "todo", "label": "Zu erledigen", "color": "gray"}, {"key": "2026-01", "label": "2026-01", "color": null, "start": "2026-01-01"}],
 "series": [{"key": "", "label": "", "color": null, "values": [10, 20.5]}],
 "total": 65.5, "fmt": "eur", "other": 0, "truncated": false, "rows": 6, "goal": 100, "stack": true, "cumulative": true}
```

- `cats[i]` ↔ `series[j].values[i]` (Zahl oder `null`). `key`: Options-ID, Status-Gruppe, `"true"/"false"`, Zahl als
  Text, Text, Relations-ID, Datums-Eimer (`2026-10-27`, `2026-W44`, `2026-10`, `2026-Q4`, `2026`) oder `null` (leer, nur mit
  `empty: "show"`, Label „Leer“) bzw. `"__other__"` („Andere“, `other` = Anzahl zusammengefasster Gruppen). Bei Datum trägt
  jede Kategorie `start` (erster Tag des Eimers, Clients formatieren selbst); Lücken zwischen erstem und letztem Eimer sind
  gefüllt (Wert 0 bzw. `null`). `label` kommt in der Sprache der Anfrage. `color`: Palette (`gray … red`) oder `null`
  (Client nimmt seine Reihenfolge: blue, orange, green, purple, pink, yellow, red, brown).
- `x_name`/`y_name` (ab 2.5, optional): Namen der Achsen-Eigenschaften für die Kontextzeile („Summe Betrag nach Status ·
  8 Einträge“); `y_name` fehlt bei `count`, `x_name` bei `number`. Clients ohne Schema nehmen diese Namen.
- Nur **eine** Reihe (`series[0].key == ""`) ohne `series`-Spec; Kreis/Ring nutzen nur `series[0]`.
- `number`: `cats`/`series` leer, nur `total` (bei `count` = Anzahl Zeilen). `value` = `total`, `max` = `goal`.
- `truncated`: Kategorien oder Reihen gekürzt. Ungeeignete/unbekannte Eigenschaft (auch Datei-Spalten): `error: "bad_cfg"`.

**`GET /api/notes/{db}/chart?view=<vid>[&tz=<IANA>]`** (ab *Lesen*, wie `/rows`) → `{"chart": Ergebnis + "as_of",
"view": vid, "error": null}`; Ansicht ohne `type: "chart"` → `{"chart": null, "error": "bad_cfg"}`. Optional `ids=1`
(zusätzlich `ids[i]` = Zeilen-IDs je Kategorie, für „Klick auf Balken zeigt die Einträge“), `chart=<spec-json>` und
`filters=<json>` (eingebettete Datenbank mit eigenen Block-Ansichten). Datenbank anderer Server: Fähigkeit `widgets2`,
sonst `{"chart": null, "error": "unsupported"}`.

Achsen (Clients, die selbst zeichnen): „schöne“ Werte 1/2/2,5/5 × 10^k, ca. 5 Schritte, Bereich inklusive 0 – Vektoren
`tests/chart_ticks.json`; Rechen-Vektoren `tests/chart_vectors.json`. Zeichnen: Web eigenes SVG, iOS/macOS Swift Charts,
Android Compose-`Canvas`, Linux Cairo (P4-E2). Werte zusätzlich als Tabelle (Barrierefreiheit).

### Veröffentlichen, Export, Föderation

- **Veröffentlichte Seiten:** Wetter nur mit dem letzten Stand aus dem Zwischenspeicher (Besucher lösen nie einen Abruf
  aus; ohne Stand entfällt das Widget) und Quellenangabe; Gewohnheiten als Raster ohne Klick; Diagramm-Widget und
  Diagramm-Ansicht als statisches SVG ohne JS und ohne Inline-Styles (Titel verknüpfter Seiten nur, wenn sie selbst
  öffentlich sind); **Anstehendes entfällt immer** (persönliche Daten).
- **Markdown-Export:** eine Zeile je Widget (Wetter: Ort, Temperatur, Tage; Gewohnheiten: Quote und Serie je Gewohnheit;
  Diagramm: Kategorien mit Werten; Anstehendes: Anzahl).
- **Föderation:** Fähigkeit `widgets2` (siehe `APP-API-FED.md`). Ohne sie fehlen die neuen Arten in der Antwort und das Heim
  meldet `"unsupported2": true` – Clients zeigen „Widget nur auf dem Ursprungsserver“.

## Neue Unterseiten: Verweis in der Elternseite (2.5, Bug 2151)

Wie Notion: Entsteht unter einer Seite eine neue Unterseite, hängt der **Server** am Ende der Elternseite einen Absatz mit
einem Seitenverweis an – dieselbe Form, die die Editoren für „Verweis“/`[[` speichern:
`{"id": "<neu>", "type": "paragraph", "data": {"text": "<a href=\"/notes#<id>\">🚀 Titel</a>"}}` (Text = Text-Symbol + Titel
beim Anlegen bzw. „Unbenannt“; anzeigen wie jeden Seitenverweis: aktueller Titel und Symbol aus der Seitenliste). Steht
ein leerer Absatz am Ende, kommt der Verweis davor. Block-ID des automatischen Absatzes: `sub-…` bzw. `subu-…` (unbenannt
angelegt) – Clients behalten Block-IDs wie immer.
- **Erster Titel:** Bekommt eine unbenannt angelegte Seite (`subu-…`) ihren Titel (`PATCH` mit `title`, auch in Etappen
  beim Tippen), schreibt der Server den Text des Absatzes in der Elternseite auf „Symbol Titel“ um (gleicher Schreibweg,
  rev+1) – nur in den ersten **10 Minuten** nach dem Anlegen und nur, solange der Absatz genau der automatische Text zum
  bisherigen Titel ist. Spätere Umbenennungen ändern den gespeicherten Text nicht.
- **Wege:** `POST /api/notes` mit `parent_id`, `POST /api/notes/{id}/duplicate` (die Kopie steht direkt **hinter dem
  Verweis auf das Original**, sonst am Ende), `POST /api/gallery/{id}/use` (nur die Startseite `root`; die Seiten der
  Vorlage untereinander wie in der Vorlage), Import mit `parent_id` (oberste importierte Seiten, höchstens 50; Verweise
  innerhalb des Imports kommen aus den Daten), `POST /api/v1/pages` und MCP `create_page` mit `parent_id`, Föderation
  (Unterseite in einer Seite eines anderen Servers – der Server der Elternseite legt den Verweis an).
- **Verschieben** (`POST /api/notes/{id}/move`, `PATCH /api/notes/{id}` mit `parent_id`) in eine andere Elternseite: Verweis
  am Ende der neuen; aus der alten fällt nur der **automatische** Absatz (`sub-…`/`subu-…`, nur der Verweis) weg – von Hand
  gesetzte Verweise und Verweise im Fließtext bleiben (wie Notion). Nur umsortieren ändert nichts.
- **Kein Verweis:** Elternseite ist eine Datenbank (Zeilen bleiben Zeilen), gesperrt, archiviert oder eine Text-Notiz;
  die neue Seite ist eine Vorlage (`template`); in der Elternseite steht schon ein Verweis auf die Seite (irgendwo, auch in
  Spalten/Toggles) oder ein eingebetteter Datenbank-Block mit ihr; die Elternseite hat einen **Unterseiten-Block** (Widget
  `subpages`, auch in Spalten) – dort erscheint die Seite ohnehin (gilt auch beim Verschieben hinein; aus der alten
  Elternseite fällt der reine Verweis-Absatz trotzdem weg); fehlendes „Bearbeiten“ an der (alten) Elternseite. Die
  Unterseite entsteht bzw. wandert in jedem Fall wie bisher. BookOrbit-Seiten (`/api/bookorbit/notes`) bekommen keinen.
- **`"link": false`** in der Anfrage (alle oben genannten Wege außer Import und MCP, auch `/api/v1/pages`) schaltet es ab – für Clients, die den
  Verweis selbst an der Schreibmarke einfügen (Web: „Neue Seite“ aus der Verweis-Auswahl) oder die neue Datenbank als Block
  einbetten. Ältere Server ignorieren den Schlüssel.
- **Clients, die den Verweis selbst setzen** (Apps bis 2.5-rc: „/Seite“ legt an und schreibt `📄 <a href="/notes#ID">…</a>`
  bzw. „/Datenbank“ einen Datenbank-Block): beim Speichern der Elternseite (`PATCH`, auch zusammengeführt) entfernt der
  Server den automatischen Absatz (`sub-…`/`subu-…`), wenn in diesem Speichern ein anderer Absatz **nur aus dem Verweis**
  (davor höchstens ein Symbol wie `📄`) bzw. ein Datenbank-Block auf dieselbe Seite neu dazukommt (bis 10 Minuten nach dem
  Anlegen; ein Verweis im Fließtext zählt nicht) oder ein veralteter Client den schon entfernten
  Absatz wieder mitschickt. Neue Clients schicken bei solchen Einfügungen besser gleich `"link": false`. Live-Räume
  (`/api/collab`) laufen nicht über diese Bereinigung.
- **Elternseite offen:** die Änderung ist eine normale Inhaltsänderung (rev+1, Version, Basisstand für das Zusammenführen,
  Ereignis `note.changed` – auch an das Gerät bzw. den Tab, der die Unterseite angelegt hat). Clients mit `merge: 1`
  führen ungespeicherte Eingaben wie bei jeder fremden Änderung zusammen; ohne `merge` gibt es den bekannten `409`.
  Live-Räume (`/api/collab`) bekommen den Verweis als Update. Apps, die nach dem Anlegen die Elternseite zeigen, laden sie
  neu (bzw. nutzen `note.changed`).

## Unterseiten als Liste oder Galerie (2.5, `subpages1`)

Neue Widget-Art **`subpages`** (Block `widget`, wie Notions Unterseiten-/Galerie-Ansicht): die **direkten Unterseiten der
Seite, auf der der Block steht**, als Liste oder Kartenraster. Fähigkeit in `/api/version` `features`: **`subpages1`**.
Ältere Apps zeigen die Ersatzkarte („Widget – neuere Version nötig“); **Regel 0** gilt (Block unverändert zurückschreiben).
Einrichten im Web (Slash-Befehl „/Unterseiten“, Suchbegriffe „Galerie“, „gallery“, „subpages“, „Kinderseiten“); Apps
zeigen an und öffnen die Seiten. Die Art gehört zu den Etappe-2-Arten (`W.data`, nie persönlich).

```json
{"id": "b7", "type": "widget",
 "data": {"v": 1, "kind": "subpages", "size": "m", "style": "plain", "title": "Leseliste",
          "cfg": {"view": "gallery", "image": "content"}}}
```

| Feld | Werte (der Server bereinigt beim Speichern) |
|---|---|
| `cfg.view` | `list` (Standard: Symbol + Titel je Zeile) oder `gallery` (Karten im Raster). Unbekannt → `list`. |
| `cfg.image` | Kartenbild der Galerie: `cover` (Standard, Titelbild der Seite), `content` (erstes Bild im Seiteninhalt, auch in Spalten/Toggles – z. B. Buchcover), `none` (keine Bildfläche). Unbekannt → `cover`. In der Liste ohne Bedeutung. |
| `size` | **Kartengröße** `s`/`m`/`l` (Mindestbreite einer Spalte; Liste: Zeilenhöhe/Schrift). |
| `style` | `plain` ist für diese Art der **Standard**, wenn `style` fehlt (ohne Rahmen, wie Notion); `card` = Rahmen um den ganzen Block. |
| `accent`, `title` | wie bei allen Widgets (`accent` ohne sichtbare Wirkung). Andere Felder in `cfg` fallen weg. |

Werte kommen wie bei allen Widgets über **`GET /api/notes/{id}/widgets`** (Seite mit dem Block, ab „Lesen“) bzw. beim
Einrichten `POST …/widgets/preview` – immer frisch (kein Zwischenspeicher), mit den **Rechten der betrachtenden Person**:

```json
W = {"kind": "subpages", "value": 6, "max": null, "text": null, "fmt": null, "as_of": "2026-11-09T20:00:00Z", "error": null,
     "data": {"items": [{"id": 812, "title": "Der Nebelturm", "icon": "📖", "img": "/files/0123456789abcdef01234567", "kind": "page"},
                        {"id": 813, "title": "Leseliste", "icon": "", "img": null, "kind": "database"}],
              "total": 6, "more": 0, "can_add": true}}
```

- `items`: nur **aktive** Unterseiten (nicht im Papierkorb, nicht archiviert, keine Vorlagen), die die Person sehen darf
  (eigene: alle; geteilte Seite: was ihr Seitenbaum zeigt), **Reihenfolge wie im Seitenbaum** (`sort`, dann angelegt).
  Höchstens **200** Einträge; `total` = alle sichtbaren, `more` = nicht mitgelieferte („+ n weitere“). `value` = `total`.
- `title` Klartext (≤ 200, leer = „Unbenannt“ zeigen), `icon` wie im Seitenbaum (Emoji, `/files/<id>` oder Saga-Siegel `/siegel/…`, leer = Standardsymbol),
  `kind` `page` | `database` (Datenbank-Symbol als Rückfall).
- `img`: je `cfg.image` `/files/<id>` (laden wie andere Dateien, mit Schlüssel bzw. Sitzung; `?w=` für Vorschaubilder),
  `/covers/<id>.jpg` (Titelbild-Galerie, öffentlich) oder `null` (kein Bild / `none`). Fehlt das Bild: ruhige Fläche mit
  großem Seitensymbol. Seitenverhältnis wie im Web: `content` **2:3 (Hochformat)**, `cover` **16:9**.
- `can_add`: die Person darf hier Unterseiten anlegen (Eigentümer/„Bearbeiten“) – für den Leerzustand „Unterseite anlegen“
  (`POST /api/notes` mit `parent_id`).
- Ohne Zugriff auf die Seite: wie immer `403`/`404` ohne Werte. Live: neue, umbenannte, verschobene und gelöschte
  Unterseiten stehen beim nächsten Abruf drin (Web: zusätzlich sofort, wenn sich der Seitenbaum ändert).
- **Veröffentlichte Seiten:** statische Liste/Galerie (Links, ohne JS und Inline-Styles) **nur mit Unterseiten, die selbst
  öffentlich erreichbar sind** (Seite „mit Unterseiten“ veröffentlicht oder eigens veröffentlicht); Bilder nur eigene
  Dateien über die Adresse der Veröffentlichung bzw. die Titelbild-Galerie. Keine öffentliche Unterseite → Block entfällt.
- **Föderation** (Fähigkeit `wsubpages1`, `APP-API-FED.md`): der Eigentümer-Server rechnet mit dem Prinzipal; das Heim setzt
  `id` auf negative IDs und `/files/<id>` auf `/api/fed/files/<unterseite>/<id>` um, Bilder der Titelbild-Galerie des
  anderen Servers fallen weg (`img: null`), `can_add` ist dort immer `false`. Ohne `wsubpages1` fehlt die Art in der Antwort
  und das Heim meldet `"unsupported_kinds": ["subpages"]` – Clients zeigen „Widget nur auf dem Ursprungsserver“.
- **Markdown-Export:** „**Unterseiten:** Titel · Titel · …“.

## BookOrbit: Leseliste und Widget „Lesen“ (2.5, `bookorbit1`)

Anbindung einer selbst gehosteten **BookOrbit**-Bibliothek, Phase 1: **nur lesen** (BookOrbit → Saga), **je Konto**
(wie Immich). Saga meldet sich einmal mit Benutzer und Passwort bei BookOrbit an (`POST /api/v1/auth/login` als nativer
Client) und speichert **nur das Refresh-Token** (verschlüsselt), nie das Passwort. BookOrbit rotiert das Token bei jedem
Erneuern; der Server erneuert atomar je Konto (Sperre in der Datenbank) und etwa täglich im Hintergrund, damit es ohne
Nutzung nicht verfällt (Standard bei BookOrbit: 7 Tage). Apps sprechen **nie direkt** mit BookOrbit – alles, auch die
Cover, geht über Saga. Fähigkeit in `/api/version` `features`: **`bookorbit1`**. `MIN_APP` bleibt.

Alle Aufrufe mit Sitzung bzw. Geräte-/App-Schlüssel und `X-Saga: 1`:

| Aufruf | Zweck |
|---|---|
| `GET /api/bookorbit/status` | `{"available": true, "connected": bool, "state": "none"\|"ok"\|"expired", "name", "url", "since", "suggest"}` – `suggest` = Vorschlagsadresse des Servers (`BOOKORBIT_URL`) oder `null` |
| `POST /api/bookorbit/connect` | Body `{"url", "username", "password"}` → `{"ok": true, "name", "url"}`; Fehler 400 mit `error` (falsches Passwort, Passwort-Anmeldung bei BookOrbit abgeschaltet, interne Adresse ohne Freigabe, nicht erreichbar), 429 bei zu vielen Versuchen (8 je Minute und Konto; BookOrbit selbst begrenzt ebenfalls) |
| `POST /api/bookorbit/disconnect` | Verbindung löschen und bei BookOrbit abmelden (beste Mühe) → `{"ok": true, "logged_out": bool}` |
| `GET /api/bookorbit/reading` | Leseliste (siehe unten), je Konto einige Minuten zwischengespeichert |
| `GET /api/bookorbit/cover/<bookId>` | Vorschaubild (PNG/JPEG/GIF/WebP, geprüft), `Cache-Control: private, max-age=3600`; 404 ohne Bild bzw. ohne Zugriff, 409 ohne (gültige) Verbindung |

Adressen: öffentliche nur mit `https`, interne (privat/loopback/…) nur, wenn der Admin den Host freigibt (im Admin-Bereich
freigegebene interne Hosts, wie für Kalender und Immich; `BOOKORBIT_URL` ist automatisch frei). Keine Weiterleitungen. Ein angehängtes `/api/v1` wird
abgeschnitten.

```json
GET /api/bookorbit/reading
{"state": "ok", "name": "Anna", "as_of": "2026-11-08T17:00:00Z", "stale": true?,
 "books": [{"id": 11, "title": "Der Nachtzug", "authors": ["Ida Feld"], "progress": 42.4,
            "cover": "/api/bookorbit/cover/11", "format": "epub"}],
 "goal": {"goal": 12, "done": 3, "year": 2026},
 "streak": {"current": 4, "longest": 9, "last7": [true, false, true, true, true, true, true]}}
```

- `state`: `none` (nicht verbunden – nur `{"state": "none"}`), `ok`, `expired` (BookOrbit lehnt das Token ab, z. B.
  abgemeldet, Passwort geändert, 7 Tage ohne Erneuerung – „bitte neu anmelden“), `unavailable` (BookOrbit gerade nicht
  erreichbar). Bei kurzem Ausfall kommt bis zu 6 h der letzte Stand mit `stale: true`.
- `books`: „Gerade am Lesen“, zuletzt gelesen zuerst (höchstens 10), `progress` 0–100, `cover` relativ zur Saga-Adresse
  oder `null`. Ein eigenes Feld „zuletzt gelesen am“ liefert BookOrbit hier nicht – die Reihenfolge trägt es.
  `goal.goal` ist `null`, wenn in BookOrbit kein Leseziel gesetzt ist. Einzelne Teile können `null` sein (BookOrbit
  meldet einen Teil als fehlgeschlagen).

### Widget „Lesen“ (`kind: "reading"`, bookorbit1)

Wie `upcoming` **immer die Daten der betrachtenden Person** – auch auf geteilten Seiten jede Person ihre eigene
Leseliste; nie veröffentlicht, über Servergrenzen `no_access` (Föderation), Markdown-Export nur mit den eigenen Daten.
cfg: `{"show": "current"|"goal"|"streak" ("current"), "limit": 1..5 (3)}` (`limit` nur für `current`).

```json
"data": {"state": "ok", "show": "current", "books": [{…wie oben…}], "more": 1}
"data": {"state": "ok", "show": "goal", "goal": {"goal": 12, "done": 3, "year": 2026}}
"data": {"state": "ok", "show": "streak", "streak": {"current": 4, "longest": 9, "last7": [...]}}
"data": {"state": "none", "show": "current"}
```

- Ohne Verbindung bzw. abgelaufen: **kein** `error`, sondern `data.state` `none`/`expired`/`unavailable` – Clients zeigen
  einen freundlichen Hinweis mit Weg zu den Einstellungen (Web: Einstellungen → Verbindungen → BookOrbit).
- `value`: Anzahl der Bücher (`current`), gelesene Bücher (`goal`, `max` = Ziel), aktuelle Strähne (`streak`).
- Cover laden Apps über `GET /api/bookorbit/cover/<id>` mit ihrem Schlüssel (nicht als nackte `<img>`-Adresse im Web:
  der Aufruf braucht `X-Saga`).

### Markierungen als Seite (2.5, `bookorbit2`; Ablage „Bücher → Buch → Kapitel“ und Filter „Gelesen“: `bookorbit3`)

Phase 2, weiter **nur lesen** (BookOrbit → Saga, nie zurück). Ablage seit `bookorbit3`:

- **Sammelseite** „Bücher“ (📚, Sprache des Kontos): entsteht beim ersten Bedarf auf oberster Ebene, Saga merkt sie sich
  (umbenennen/verschieben bleibt; gelöscht → beim nächsten Bedarf neu). Inhalt: Einleitung (`bo.x` = `intro`) und seit 9.11.
  abends ein **Unterseiten-Block** (`kind: "subpages"`, `view: "gallery"`, `image: "content"`, `size: "m"` – das Cover ist
  das erste Bild der Buchseite). Neue Buchseiten kommen im Seitenbaum **an die erste Stelle** (Galerie: vorne). Bestehende
  Sammelseiten stellt Saga einmalig um: unveränderte Liste (`list`, `bo.x` = `books`) → Unterseiten-Block an ihrer Stelle;
  bearbeitete Liste bleibt stehen (wird nicht mehr nachgezogen), der Block kommt davor; selbst gelöschte Liste → kein Block;
  einen gelöschten Block legt Saga nicht wieder an. Stehen die Buchseiten noch in Anlege-Reihenfolge, sortiert Saga sie dabei
  einmalig neueste zuerst. Beim ersten Anlegen wandern Notizseiten, die noch auf oberster Ebene liegen, einmalig hinein;
  selbst einsortierte bleiben.
- **Buchseite** je Buch (📖, Titel = Buchtitel; ohne `parent_id` in der Sammelseite): Kopf, „Notiz zum Buch“, Abschnitt
  „Kapitel“ (H2 `bo.x` = `chh`, Liste `bo.x` = `chl`: Seitenverweise `/notes#<id>` in Buchreihenfolge, Teile mit ihren
  Kapiteln eingerückt, dahinter grau die Anzahl Markierungen), Markierungen ohne Kapitel unter „Ohne Kapitel“
  (`bo.x` = `mh`), zuletzt „Lesezeichen“.
- **Kapitelseiten** (📑, Titel = Kapitelname, höchstens 120 Zeichen) als Unterseiten der Buchseite, Teile mit Kapiteln als
  Unter-Unterseiten. Kapitel kommen aus dem Inhaltsverzeichnis des EPUB (Tiefe 1 und 2; tiefere Einträge zählen zum Kapitel
  darüber) und aus den Markierungen (`chapterTitle`, ohne Groß-/Kleinschreibung); kein EPUB/kein Inhaltsverzeichnis → nur
  Kapitel aus Markierungen; höchstens 150 Kapitelseiten je Buch (darüber: Markierungen auf der Buchseite, `truncated`).
  Oben eine Kopfzeile „← Buch [· Teil] · Kapitel n von m“ (`bo.x` = `back`), dann die Zitate; leer: grauer Platzhalter
  (`bo.x` = `ph`), den die Person überschreiben darf.

| Aufruf | Zweck |
|---|---|
| `GET /api/bookorbit/notes/books?q=&filter=` | Bücher mit Markierungen (höchstens 50, `q` sucht in Titel/Autor) → `{"state": "ok", "books": [{"id", "title", "author", "count", "cover", "page_id"}]}`. Mit `q` zusätzlich Treffer aus der **ganzen Bibliothek** (BookOrbit `/books/search`, höchstens 20; `count` 0). `filter=read`: fertig gelesene Bücher (höchstens 50, zuletzt beendet zuerst, mit oder ohne Markierungen, `q` möglich) → zusätzlich `"filter": "read"` und je Buch `read_at` (ISO, kann `""` sein). `count` ist `null`, wenn unbekannt. `cover` wie oben über Saga (kann 404 sein), `page_id` = vorhandene **Buchseite** oder `null`. Anderer `filter` → `400` |
| `POST /api/bookorbit/notes` | Body `{"book_id", "parent_id"?}` (anlegen bzw. aktualisieren) **oder** `{"page_id"}` (Buch- oder Kapitelseite: das ganze Buch aktualisieren) → `{"ok": true, "page_id", "book_id", "created", "added", "updated", "total", "truncated", "chapters", "chapters_added", "url"}` |

- `page_id`/`url` = Buchseite. `chapters`: vorhandene Kapitelseiten, `chapters_added`: in diesem Aufruf angelegte.
- `parent_id`: nur eine **eigene**, nicht gelöschte Seite (keine Datenbank, keine nur freigegebene Seite) – sonst `404`.
  Ohne `parent_id` entsteht die Buchseite in der Sammelseite. Liegt die Buchseite im Papierkorb, entsteht eine neue.
- `added`: neu übernommene Markierungen und Notizen (alle Seiten des Buchs), `updated`: nachgezogene Blöcke, `total`:
  Markierungen des Buchs bei BookOrbit, `truncated`: nicht alles übernommen (höchstens 1000 Markierungen je Buch, je Seite
  höchstens ~190 000 Zeichen, höchstens 150 Kapitelseiten).
- Fehler: `409` mit `state` `none` (nicht verbunden) bzw. `expired` (neu anmelden), `502` mit `state` `unavailable`,
  `404` (Buch nicht in der eigenen BookOrbit-Bibliothek, `page_id` ohne Zuordnung, Ziel nicht erlaubt), `400`
  (ungültige Angaben, `book_id` und `page_id` zugleich), `423` (Buchseite gesperrt – erst entsperren; gesperrte
  Kapitelseiten werden übersprungen), `429` (zu viele Aufrufe je Minute und Konto; die Liste `GET …/notes/books` hat eine eigene, großzügigere Grenze von 60 je Minute).
- **Blöcke** (normale Blöcke, jeder übernommene trägt `data.bo`): Kopf (Cover als eigene Datei im Bild-Block, Absatz mit
  Autor:in und Link „In BookOrbit öffnen“, `bo.x` = `cover`/`info`), optional „Notiz zum Buch“ (`bo.x` = `bnh`/`bn`), je
  Markierung ein **Zitat-Block** (`text`, `caption` = „S. 12 · 21.10.2026“, Farbe als `tunes.hkstyle {c, bg: true}` aus der
  Palette, `bo.a` = Markierungs-ID), die eigene Notiz dazu als Absatz direkt darunter (`bo.n`), Lesezeichen (`bo.x` = `bmh`,
  je Lesezeichen `bo.b`). `bo.k` = Kapitel-Schlüssel, `bo.h` = Prüfsumme des Inhalts, wie Saga ihn geschrieben hat
  (Kopfzeile, Platzhalter und Listen: über Text und Verweisziele, nicht über den angezeigten Seitentitel).
- **Wichtig für Editoren der Apps:** `data.bo` (und andere unbekannte Felder in `data`) beim Speichern **unverändert
  mitschicken**. Fehlt es, bleibt die Seite trotzdem richtig (Saga merkt sich übernommene IDs auch serverseitig und legt
  nichts doppelt an), nur ändern sich solche Blöcke dann nicht mehr mit BookOrbit.
- Regeln beim Aktualisieren: Neues landet auf seiner Kapitelseite (nach dem letzten übernommenen Zitat, sonst unter der
  Kopfzeile; ein unveränderter Platzhalter weicht), neue Kapitel des Inhaltsverzeichnisses bekommen eine Seite an der
  richtigen Stelle, eine später geschriebene Notiz kommt direkt unter ihr Zitat. In Saga gelöschte Markierungen,
  Kapitelseiten und Abschnitte kommen nicht wieder; Markierungen eines gelöschten Kapitels werden nicht mehr übernommen.
  Bei BookOrbit gelöschte Markierungen bleiben. Geänderte werden nur nachgezogen, solange der Block unverändert ist
  (`bo.h` passt). Unveränderte Kopfzeilen und Kapitel-Listen zieht Saga nach (Zählung, neue Kapitel); eine bearbeitete
  Kapitel-Liste bekommt nur neue Kapitel angehängt.
- **Alte Notizseiten** (vor `bookorbit3`: eine Seite „Notizen: <Titel>“ mit Kapiteln als H2) werden beim nächsten
  Aktualisieren umgebaut: jeder Kapitel-Abschnitt (Zitate, Notizen und die eigenen Blöcke darin) wandert unverändert in
  seine Kapitelseite, der Titel der Seite bleibt. Eigene Blöcke hinter dem letzten Zitat des letzten Kapitels bleiben auf der
  Buchseite. Saga kopiert erst und entfernt die Abschnitte danach; ein Abbruch erzeugt höchstens Doppeltes, der nächste
  Aufruf macht den Umbau fertig.
- Einstiege im Web: Einstellungen → Verbindungen → BookOrbit („Markierungen als Seite übernehmen“: Suchfeld, Filter „Mit
  Markierungen“/„Gelesen“, je Buch „Als Seite“ bzw. „Öffnen“ und „Aktualisieren“), Buch antippen unter „Heute“ bzw. im
  Widget „Lesen“ → „Markierungen als Seite“, auf Buch- und Kapitelseiten Menü „…“ → „Aus BookOrbit aktualisieren“
  (sichtbar, wenn ein Block `data.bo.x = "info"` bzw. `"back"` hat).

## Eintrags-Vorlagen, Startseite, neue Einträge (2.5, Fix-Runde 27.10.)

### E1 – Eintrags-Vorlagen für Bearbeitende

- **`GET /api/notes/{db}/rows`**: `templates` = `[{"id", "title", "icon"}]` (Reihenfolge wie im Web) für Rolle `owner`
  **und `edit`**; `view`/`comment` → `[]`. `schema.default_tpl` (ID einer dieser Vorlagen oder fehlt) kommt wie bisher
  für alle mit. Gilt auch mit Abfrage-Parametern (z. B. `?limit=1`, um nur Schema + Vorlagen zu holen).
- **Anlegen aus einer Vorlage:** `POST /api/notes/{vorlage}/duplicate` `{"parent_id": <db>, "title"?: "…"}` – derselbe
  Aufruf wie für den Eigentümer, ohne `via`. Erlaubt ab *Bearbeiten* an `<db>`, und nur, wenn die Vorlage genau in
  dieser Datenbank liegt. Sonst `403` (Rolle zu klein) bzw. `404` (andere Datenbank, fremde Vorlage, kein Ziel).
  `template: true` wirkt nur für den Eigentümer. Der Eintrag gehört dem Eigentümer der Datenbank, `created_by` = wer anlegt.
- **„+ Neu“** nimmt `default_tpl`, wenn es diese Vorlage in `templates` gibt – für Eigentümer und Bearbeitende gleich;
  Menü „Neu ▾“ mit „Leerer Eintrag“ + Vorlagen. „Vorlagen verwalten“, Vorlagen öffnen/ändern/löschen/umbenennen und
  `default_tpl` setzen bleiben beim Eigentümer: `GET/PATCH/DELETE /api/notes/{vorlage}` → `404` für alle anderen, ein
  `PATCH` des Schemas durch Bearbeitende lässt `default_tpl` unverändert.
- **Neuer Eintrag über eine Relations-Eigenschaft (#7):** erst `GET /api/notes/{ziel-db}/rows?limit=1`; gibt es
  `schema.default_tpl` in `templates`, dann `POST /api/notes/{default_tpl}/duplicate {"parent_id": <ziel-db>, "title": <Name>}`,
  sonst wie bisher `POST /api/notes {"parent_id", "title"}`. Danach die Relation setzen.
- **Föderation** (Fähigkeit `rowtpl`, `APP-API-FED.md`): dieselben Felder/Aufrufe mit negativen IDs (`templates[].id`,
  `default_tpl`). Fehlt `rowtpl` in `remote.caps` (älterer Server), ist `templates` leer – Clients verhalten sich wie bisher.

### E2 – Eigene Startseite

- `GET /api/account` → zusätzlich `"start_page": <Seiten-ID> | null`. `null` auch, wenn die gespeicherte Seite im
  Papierkorb, eine Vorlage oder nicht mehr zugänglich ist (der Server prüft bei jedem Abruf).
- `PATCH /api/account {"start_page": <id>}` setzt, `{"start_page": null}` setzt zurück → `{"ok": true, "start_page": …}`.
  Erlaubt: eigene und mit mir geteilte Seiten **dieses** Servers (jede Rolle, auch Datenbanken). Föderierte (negative) IDs,
  fremde Seiten ohne Zugriff → `404`; kein Integer → `400`. Geht für jedes Konto (auch LDAP/SSO); Name/E-Mail im selben
  Aufruf gelten weiter nur für lokale Konten.
- Web: `/` leitet bei gesetzter Startseite auf `/notes#<id>` um, das Dashboard liegt dann unter **`/dashboard`** (immer
  erreichbar, Links „Dashboard“ zeigen dorthin). Seitenmenü „Als Startseite festlegen“ / „Startseite zurücksetzen“.
- Apps: beim Kaltstart `start_page` öffnen, wenn gesetzt (sonst wie bisher); Seitenmenü-Eintrag zum Setzen/Zurücksetzen.
  Ältere Server liefern das Feld nicht → wie `null`, Menüeintrag ausblenden.

### E4 – Neue Einträge aus einer Vorlage

- `POST /api/notes/{vorlage}/duplicate` in eine **Datenbank** (Vorlage ist eine Eintrags-Vorlage, nicht `template: true`):
  Titel ist **leer**, außer `title` wird mitgeschickt (Schaltflächen mit Titel wie „Tagebuch {datum}“). Eigenschaften,
  Symbol, Inhalt wie bisher aus der Vorlage. Antwort zusätzlich
  `{"id", "updated", "fresh": "<Schlüssel, 24 Zeichen [A-Za-z0-9_-]>", "placeholder": "<Name der Vorlage>"}`.
  Auch für Schaltflächen mit `via` und über die Föderation. Andere Duplikate (Seiten, `template: true`) unverändert,
  ohne `fresh`.
- Clients zeigen `placeholder` als Platzhalter im leeren Titel (z. B. „Neues Buch“), nicht als Text.
- **Ohne Änderung geschlossen** (Peek/Seite verlassen, zurück, nächster Eintrag): `POST /api/notes/{id}/discard
  {"fresh": "<Schlüssel>"}` → `200 {"deleted": true}` – der Eintrag ist **endgültig** weg (nicht im Papierkorb, Live wie
  gelöscht). Der Server entscheidet:
  - nur die Person, die angelegt hat (Konto bzw. Person eines anderen Servers), mit dem Schlüssel und noch mindestens
    *Bearbeiten* – sonst `404`;
  - nur binnen **15 Minuten** nach dem Anlegen – sonst `409 {"deleted": false, "reason": "expired"}`;
  - nur unverändert: Titel, Symbol, Tags, Eigenschaften (leere Werte zählen wie fehlend), Inhalt (Block-IDs und
    Editor-Zeitstempel zählen nicht), Titelbild; keine Kommentare, Unterseiten, Freigaben, Veröffentlichung – sonst
    `409 {"deleted": false, "reason": "changed"}`. Auch Änderungen anderer Personen zählen.
  - `409`/`404`: nichts tun (der Eintrag bleibt). Clients senden `discard` höchstens einmal je Eintrag und merken sich
    `fresh` nur im Speicher der laufenden Sitzung. Ältere Server: kein `fresh` → nie `discard` senden.

## Vorlagengalerie (2.5)

Mitgelieferte Vorlagen (Seiten und Datenbanken) als Kopie im eigenen Konto anlegen. Format der Vorlagen und Prüfskript:
`docs/GALERIE.md`. Alle Endpunkte brauchen eine Sitzung mit `X-Saga: 1` (App-Schlüssel `hk_` gehen nicht → 401).

**Erkennen:** `GET /api/gallery` → 404 `{"error": "not found"}` heißt: kein Galerie-Server (älter) **oder** vom Admin
abgeschaltet („Vorlagengalerie anbieten“). Dann den Eintrag „Aus Vorlage …“ ausblenden. Abgeschaltet antworten **alle**
Galerie-Endpunkte 404 `{"error": "not found"}` (nie 403).

`GET /api/gallery?lang=de|en|es|ru|th` (ohne `lang`: Sprache des Kontos bzw. der Anfrage)
```json
{"lang": "de", "items": [{"id": "aufgaben-projekte", "title": "Aufgaben & Projekte", "desc": "…", "icon": "✅",
  "category": "work", "order": 20, "needs": [],
  "contents": [{"kind": "page", "title": "Aufgaben & Projekte", "icon": "✅", "example": false},
               {"kind": "database", "title": "Aufgaben", "icon": "☑️", "example": false}]}]}
```
- Sortiert nach `order`. `category`: `personal` · `work` · `team`. `needs`: optionale Fähigkeiten (`calendar`, `immich`,
  `nextcloud`, `ai`) – nur ein Hinweis, angelegt wird trotzdem. Unbekannte Felder ignorieren.

`GET /api/gallery/{id}?lang=` – Vorschau (404 bei unbekannter id): wie ein Listeneintrag und zusätzlich
- `preview`: `{"title", "icon", "kind", "wide", "blocks": [Editor.js-Blöcke der Startseite]}` – übersetzt; Verweise auf
  Seiten der Vorlage stehen als `{"preview_ref": "<ref>", "title": "<Titel>"}` statt einer ID, Links im Text zeigen auf
  `/notes#0`. Nur zum Anzeigen, nie speichern.
- `databases`: `[{"title", "icon", "props": [{"id", "name", "type"}], "views": [{"id", "name", "type"}], "rows": <ohne
  Beispiele>, "examples": <Beispielzeilen>, "templates": ["<Titel>"]}]`

`POST /api/gallery/{id}/use?lang=` `{"parent_id": null, "examples": true}` → `{"root": 123, "created": [123, 124, …]}`
- `examples` (Standard `true`): Beispielseiten und -zeilen mit anlegen. `root` = Startseite zum Öffnen, `created` = alle
  angelegten IDs (Seiten, Datenbanken, Eintrags-Vorlagen, Zeilen).
- `parent_id`: `null` = oberste Ebene, sonst eine Seite mit mindestens „Bearbeiten“ (wie „Neue Unterseite“; unter einer
  geteilten Seite gehört alles dem Eigentümer der Elternseite). Datenbank als Elternseite → 400. Negative ID (Seite eines
  anderen Saga-Servers) → 400 (in Etappe 1 nicht möglich). Fremd/gelöscht → 404, nur Lesen/Kommentieren → 403.
- `weather_place` (optional, 2.5): `{"place": "Hamburg", "lat": 53.55, "lon": 9.99}` – trägt den Ort in Wetter-Widgets
  der Vorlage ohne Ort ein (bereinigt wie im Widget-Editor: Koordinaten auf 2 Stellen; ungültig → 400). Die Vorschau
  `GET /api/gallery/{id}` liefert dazu `ask_weather: true`, wenn die Vorlage ein Wetter-Widget ohne Ort hat und der Admin
  Wetter eingeschaltet hat – dann vorher nach dem Ort fragen (Ortssuche `GET /api/widgets/geocode?q=`), „Überspringen“
  = ohne `weather_place`. Ältere Server ignorieren das Feld.
- Alles oder nichts: bei einem Fehler wird nichts angelegt (400/409 mit `error`). 409 = Seitengrenze des Kontos erreicht.
- 429 bei mehr als 10 Aufrufen je Minute und Konto (`GALLERY_RATE`).
- Angelegt wird in der Sprache `lang` (fehlende Übersetzung: Deutsch). Danach sind es normale Seiten ohne Verbindung zur Galerie.

## Titelbild-Galerie (2.5)

Saga bringt 122 Bilder in 12 Gruppen mit (Liste: `static/covers/README.md`): 22 gemeinfreie Kunstwerke (The Met Open
Access, CC0; 4 Gruppen) und 100 KI-generierte Bilder der Saga-Elfe (IDs `saga-*`, 8 Gruppen „Saga · …“), Herkunft
(`source`) je Bild. Der Admin kann eigene
hinzufügen sowie Bilder ausblenden. **Für die Anzeige brauchen die Apps nichts Neues:** ein Galerie-Titelbild ist
ein normaler Wert in `cover`, nur eben ein anderer Pfad.

**Pfad:** `cover` = `/covers/<id>.jpg` (`<id>`: `[a-z0-9][a-z0-9-]{0,63}`, Uploads des Admins `u-<hash>`). Laden wie
`/files/...`: Server-Adresse + Pfad. Öffentlich (ohne Anmeldung, auch für veröffentlichte Seiten und eigene Domains),
`Cache-Control: public, max-age=2592000`, `ETag` / `If-None-Match` → 304. Der Inhalt einer ID ändert sich nicht (dauerhaft
zwischenspeichern ist richtig). `?w=<px>` wird angenommen: bis 800 px eine verkleinerte Fassung (für Vorschaustreifen,
z. B. `?w=384`), darüber das Original (1600 px breit). Die Apps hängen heute bei diesem Pfad nichts an – passt.

**Setzen:** `PATCH /api/notes/{id}` `{"cover": "/covers/<id>.jpg", "cover_pos": <pos>}` – erlaubt sind nur bekannte IDs
(sonst `400`, wie bei fremden Dateien). Auch beim Anlegen: `POST /api/notes` nimmt optional `cover` (eigenes Bild
`/files/<id>` oder Galerie-Pfad; `cover_pos` fehlt → empfohlene Position des Bildes) und `cover: null` = ausdrücklich
**ohne** Titelbild.

**Zufall beim Anlegen:** `POST /api/notes` ohne `cover` (Seite, Unterseite, Datenbank; auch `/api/v1` und MCP) setzt ein
zufälliges sichtbares Galerie-Bild samt empfohlener Position – außer für Zeilen einer Datenbank, Personen anderer
Instanzen und wenn die Einstellung des Kontos aus ist. Ebenso eine Seite aus einer Vorlage ohne Titelbild
(`POST /api/notes/{id}/duplicate` einer Vorlage, nicht in eine Datenbank, nicht `template: true`); hat die Vorlage eines,
gilt dieses. Duplikate, Importe, Wiederherstellen, Teilen/Eingang (`/api/app/share`) und Tageszeilen bekommen keins.
Galerie-Vorlagen: Startseite zufällig oder fest (`cover` in der Vorlage, `docs/GALERIE.md`).
**Apps:** Wege, die keine „neue Seite“ im Sinne der Person sind (Teilen-Erweiterung, Konflikt-Kopie, Chat → Seite),
schicken `"cover": null` mit (ältere Server ignorieren das Feld).

`GET /api/covers` (Sitzung, `X-Saga: 1`) – sichtbare Bilder für eine Auswahl:
```json
{"covers": [{"id": "hokusai-welle", "url": "/covers/hokusai-welle.jpg", "thumb": "/covers/hokusai-welle.jpg?w=384",
  "title": "Die große Welle vor Kanagawa", "artist": "Katsushika Hokusai", "date": "ca. 1830–32",
  "source_url": "https://www.metmuseum.org/art/collection/search/45434", "source": "The Metropolitan Museum of Art, Open Access (CC0 1.0)",
  "group": "holzschnitt", "pos": 45.0, "builtin": true},
             {"id": "saga-am-kaminfeuer", "url": "/covers/saga-am-kaminfeuer.jpg", "thumb": "/covers/saga-am-kaminfeuer.jpg?w=384",
  "title": "Am Kaminfeuer", "artist": "", "date": "", "source_url": "", "source": "KI-generiert für Saga",
  "group": "saga-stube", "pos": 20.0, "builtin": true}],
 "groups": [{"id": "nordisch", "label": "Nordisch"}, {"id": "romantik", "label": "Romantik"}, {"id": "holzschnitt", "label": "Holzschnitt"},
            {"id": "landschaft", "label": "Landschaft"}, {"id": "saga-stube", "label": "Saga · Stube"}, …,
            {"id": "saga-gefaehrten", "label": "Saga · Gefährten"}],
 "license": "CC0-1.0", "source": "The Metropolitan Museum of Art, Open Access (CC0 1.0)", "random_cover": true}
```
| Feld | Bedeutung |
|---|---|
| `id`, `url`, `thumb` | ID, Pfad für `cover`, Vorschau (`?w=384`) |
| `title` | Titel in der Sprache der Anfrage (Deutsch bei `de`, sonst Englisch); ein vom Admin gesetzter Titel gilt in jeder Sprache |
| `artist`, `date` | Künstler und Datierung; leer bei den KI-Bildern und wenn der Admin nichts angibt |
| `source` | Herkunft **je Bild** (Text aus `covers.json` bzw. vom Admin): Met-Bilder „The Metropolitan Museum of Art, Open Access (CC0 1.0)“ (nicht übersetzt), Saga-Bilder „KI-generiert für Saga“ – ab Bug 2126 in der Sprache der Anfrage (z. B. `en` „AI-generated for Saga“); Angaben des Admins wie eingegeben |
| `source_url` | Link zur Quelle (Met-Objektseite) oder leer – leer: keinen Link anbieten |
| `group`, `pos` | Gruppe (ID aus `groups`, leer = „Weitere“), empfohlene senkrechte Bildposition 0–100 (Zahl, auch mit Nachkommastelle) |
| `builtin` | mitgeliefert (auf jedem Saga-Server gleich) oder Upload des Admins |

`covers` kommt in Anzeige-Reihenfolge (nach Gruppen), `groups` in Reihenfolge der Streifen, nur Gruppen mit sichtbaren
Bildern; `label` in der Sprache der Anfrage, bei einer Gruppe des Admins ihr Name. `license`/`source` oben gelten nur
für die Kunstwerke (Angabe der ganzen Datei, Hinweistext unter der Galerie) – je Bild zählt `source`. Ein Feature-Kennzeichen
in `/api/version` gibt es nicht. Auswahl setzt `cover` = `url` und `cover_pos` = `pos` (ein `PATCH`, siehe **Setzen**;
`cover_pos` wird auf 0–100 begrenzt). „Über dieses Bild“: Eintrag aus dieser Liste; fehlt er (ausgeblendet/entfernt), nur
ein allgemeiner Hinweis. Ausgeblendete/entfernte Bilder fehlen hier und im Zufall, Seiten mit
ihnen zeigen sie weiter. Ältere Server: 404 → keine Galerie anbieten.

**Einstellung:** `GET /api/account/pages` → `{"random_cover": true}`, `PUT /api/account/pages` `{"random_cover": false}`
(Web: Einstellungen → Seiten → „Neue Seiten mit zufälligem Titelbild“, Standard an).

**Föderation:** mitgelieferte Bilder (gibt es auf jedem Saga-Server gleich) gehen in beide Richtungen durch, Uploads des
Admins nicht (die Seite zeigt dann kein Titelbild). Persönliche Sicherung: der Pfad bleibt erhalten und gilt beim
Wiederherstellen, wenn der Zielserver das Bild kennt.

## Saga-Siegel als Seitensymbol (2.5)

Saga bringt **36 Siegel-Motive in drei Farben** mit (`weinrot`, `smaragd`, `elfenbein`; runde Siegel mit goldenem Rand,
Liste: `static/siegel/README.md`), auf jedem Saga-Server dieselben Dateien. Ein Siegel ist ein normaler Wert in `icon`
(Seite, Datenbank, Datenbank-Zeile, Vorlage) – wie ein eigenes Bild `/files/<id>`, nur ein anderer Pfad.
Feature-Kennzeichen in `/api/version`: **`siegel1`**.

**Pfad:** `icon` = `/siegel/<farbe>/<motiv>.svg` (genau so, kleingeschrieben, ohne Anhang). Öffentlich (ohne Anmeldung, auch
für veröffentlichte Seiten und eigene Domains), `Cache-Control: public, max-age=2592000`, `ETag` / `If-None-Match` → 304.
| Abruf | Antwort |
|---|---|
| `/siegel/<farbe>/<motiv>.svg` | SVG (viewBox 64, nur Formen/Verläufe, `Content-Security-Policy: default-src 'none'; …; sandbox`) – Web |
| `/siegel/<farbe>/<motiv>.svg?w=<px>` | **PNG** (RGBA, durchsichtige Ecken) in der nächstgrößeren Stufe 64 / 128 / 256 px (darüber 256) |
| `/siegel/<farbe>/<motiv>.png[?w=<px>]` | dasselbe PNG (ohne `w`: 256 px) |

**Apps (Anzeige):** Pfade mit `/siegel/` wie `/files/` als Bild behandeln und **mit `?w=`** laden – genau wie heute bei eigenen
Bildern (Android/iOS `?w=160`, Linux `?w=160`/`?w=320`); der Server liefert dann PNG, das UIImage/Coil/GdkPixbuf ohne SVG-Decoder
anzeigen. Ohne `?w=` kommt SVG (nur für Web). Kein Platzhalter-Hintergrund nötig: die Ecken sind durchsichtig, rund
zuschneiden schadet nicht. Widgets: `GET /api/app/page-image/{id}/icon` liefert bei einem Siegel ebenfalls das PNG
(`?w=` wie dort). Bis eine App das kann, steht der Pfad bei ihr als Text da (heute: alles mit `/` außer `/files/` ist kein
Emoji) – die Apps-Runde sollte mindestens „`/siegel/` = Bild“ übernehmen.

**Setzen:** `PATCH /api/notes/{id}` bzw. `POST /api/notes` `{"icon": "/siegel/smaragd/rabe.svg"}`; ebenso `/api/v1/pages`,
`/api/v1/databases/{id}/rows` und MCP (`create_page`, `create_database`, `create_row`). Leerzeichen am Rand fallen weg;
unbekannte Farbe/Motiv, andere Endung, `?…`/`#…` → `400`. Ältere Server kürzen den Pfad als „Emoji“ auf 8 Zeichen
(`/siegel/`) – Apps bieten die Auswahl nur mit `siegel1` an.

**Fremde Seiten (Föderation):** Fähigkeit `siegel1` (in `remote.caps`). Mit ihr zeigt die eigene Instanz das Siegel einer
fremden Seite unverändert (die Datei gibt es hier genauso, kein Proxy) und reicht ein gewähltes Siegel weiter. Ohne `siegel1`
beim Eigentümer: `PATCH` mit Siegel → `409` („kennt die Saga-Siegel noch nicht“), Auswahl dort ausblenden; ältere eigene
Server zeigen das Siegel einer fremden Seite gar nicht (leeres Symbol).

`GET /api/siegel` (Sitzung, `X-Saga: 1`; ältere Server: 404) – Liste für eine Auswahl, Namen in der Sprache der Anfrage:
```json
{"colors": [{"id": "weinrot", "label": "Weinrot"}, {"id": "smaragd", "label": "Smaragd"}, {"id": "elfenbein", "label": "Elfenbein"}],
 "motifs": [{"id": "yggdrasil", "label": "Yggdrasil"}, {"id": "rabe", "label": "Rabe"}, …, {"id": "teetasse", "label": "Teetasse"}],
 "path": "/siegel/{color}/{motif}.svg", "sizes": [64, 128, 256]}
```
`motifs` in Anzeige-Reihenfolge (36). Name im Web: „Rabe (Weinrot)“ (Tooltip/`aria-label` „Siegel Rabe (Weinrot)“). Das Web
merkt sich die zuletzt gewählte Farbe je Browser; ist das aktuelle Symbol ein Siegel, ist dessen Farbe vorgewählt.

## Kachel-Symbole: `icon_url` (2.5)

`GET /api/services` und `GET /api/bookmarks` liefern je Kachel zusätzlich **`icon_url`** – die fertige, relative
Bildadresse (PNG, Sitzung bzw. Cookie wie bisher):

- gesetztes Symbol → `/api/services/icon/<icon>` (wie bisher selbst gebaut),
- **Dienst** (`own=false`) ohne Symbol → leer (Anfangsbuchstabe); automatische Symbole gibt es nur für Lesezeichen,
- **Lesezeichen** ohne Symbol → `/api/services/favicon/<key>?h=<hash>`: der Server rät zuerst selfh.st nach dem Domainnamen und holt
  sonst das Favicon der Seite (≤ 256 px). Nur wer die Kachel sieht; `404` = kein Bild (Anfangsbuchstabe zeigen),
  `429` = Ratenlimit je Konto, `503` (`Cache-Control: no-store`) = gerade belegt bzw. CDN/Seite nicht erreichbar
  (beides: Anfangsbuchstabe zeigen, später erneut). `h` ändert sich mit dem Host der Adresse (Cache-Schlüssel).
  Auch `/api/services/icon/<icon>` antwortet `503` (no-store), wenn das CDN gerade nicht erreichbar ist (bisher `502`).
- leer → kein Bild (z. B. Server ohne Internet, `ICON_CDN=` und „Favicons laden“ aus).
- **Lesezeichen mit eigenem Logo** (2.6, Bugs-DB 1530): `icon` = `/files/<id>` (eigenes hochgeladenes Bild) →
  `icon_url` = `/api/bookmarks/<id>/logo?v=<kurz>`: PNG, längste Kante 160 px, Seitenverhältnis bleibt, erstes Bild bei
  GIF; nur für das eigene Konto (Sitzung/Cookie), sonst `404`; `v` wechselt mit dem Bild (lange zwischenspeichern ok,
  `Cache-Control: private, max-age=604800`). Apps zeigen es ohne Änderung, weil `icon_url` mit `/api/` beginnt.
  Setzen: Bild per `POST /api/files` (Feld `image`, PNG/JPEG/GIF/WebP) hochladen und dessen `url` als `icon` an
  `POST`/`PATCH /api/bookmarks` (bzw. `POST /api/app/bookmarks`) schicken. Nur eigene Rasterbilder bis 2 MB, sonst `400`
  (fremde Datei-ID, kein Bild, SVG, zu groß). Ein **unverändert** zurückgeschicktes `icon` wird nicht erneut geprüft –
  Bearbeiten-Dialoge dürfen den Wert wie bisher einfach mitschicken; leerer Text entfernt das Logo.

Apps nehmen `icon_url`, wenn vorhanden, sonst wie bisher `icon`. Das Feld `icon` bleibt unverändert der gespeicherte
Name bzw. (2.6) `/files/<id>` des eigenen Logos (beim Bearbeiten eines Lesezeichens zurückschicken, nie `icon_url`). Rückwärtskompatibel, `MIN_APP` bleibt.

### `icon_direct`: Favicon direkt vom Gerät (2.5)

Nur bei **Lesezeichen** (`own=true`) liefern `/api/services` und `/api/bookmarks` zusätzlich **`icon_direct`**: eine
Liste von höchstens 3 absoluten Adressen auf dem Host des Lesezeichens, Schema wie die Lesezeichen-Adresse (`http`/`https`),
ohne Zugangsdaten, in dieser Reihenfolge: `<origin>/apple-touch-icon.png`, `<origin>/favicon.ico` (später ggf. ein vom
Server gefundener `<link rel=icon>` zuerst). Dienste haben das Feld nicht. Leere Liste: Admin-Schalter „Favicons laden“
aus oder Adresse ohne gültigen Hostnamen (z. B. IPv6-Literal).

Reihenfolge auf dem Gerät: `icon_url` (bzw. `icon`) über den Server; bei `404`/`429`/`503`/Netzfehler der Reihe nach
`icon_direct`; sonst der Anfangsbuchstabe. Direkte Abrufe wie ein Browser-Tab, aber: Zeitlimit ≤ 5 s, höchstens 512 KB,
nur Rasterbilder (PNG, ICO, JPEG, GIF, WebP – kein SVG, kein HTML), **ohne Cookies und Anmeldedaten** und ohne
Referer, Ergebnis lokal zwischenspeichern (z. B. 7 Tage, Fehlversuch 1 h). Nichts zum Server hochladen.
Server-seitig wird ein Fehlversuch durch `5xx`/`403`/`429` (Bot-Schutz) nur 1 h gemerkt, `404` ohne Favicon 1 Tag.
Das Web erlaubt dafür in der CSP (`img-src`) genau die Origins der eigenen Lesezeichen. Rückwärtskompatibel, `MIN_APP` bleibt.

## Datenbank-Zeilen: Ansicht, Filter, Sortierung, Seiten (2.2)

`GET /api/notes/{id}/rows` (Sitzung oder Geräte-Schlüssel `hkd_…`, ab Rolle *Lesen*) und
`GET /api/app/rows/{id}` (App-Schlüssel `hk_…`, Widget) können die Ansicht einer Datenbank **auf dem Server** anwenden
und nur einen Ausschnitt liefern. **Opt-in:** ohne einen der neuen Parameter ist die Antwort Byte für Byte wie bisher
(alle Zeilen, keine neuen Felder; Ausnahme seit 2.5: Datenbanken mit Formeln/Rollups tragen deren Werte in `props` und ggf.
`fx_err`). Rückwärtskompatibel, `MIN_APP` ändert sich nicht. Unbekannte Parameter werden wie
bisher ignoriert.

### Parameter (Query-String, alle optional)

| Parameter | Bedeutung |
|---|---|
| `view` | ID einer Ansicht aus `schema.views`. Unbekannte ID → erste Ansicht (wie im Web). Übernimmt deren `filters`, `sorts` (auch das alte Einzelfeld `sort`) und Gruppierung. |
| `filters` | JSON-Liste wie `view.filters` (`[{"pid":"…","op":"…","value":"…"}]`, höchstens 50). Ersetzt die Filter der Ansicht – für eingebettete Ansichten (deren Ansichten im Block der Seite liegen, nicht in der Datenbank). `[]` = keine Filter. |
| `sorts` | JSON-Liste wie `view.sorts` (`[{"pid":"…","dir":"asc"\|"desc"}]`). Ersetzt die Sortierung der Ansicht. |
| `q` | Suchtext wie das Suchfeld der Datenbank (Name, Werte, Namen der Optionen, Titel verknüpfter Einträge), höchstens 500 Zeichen. |
| `group` | ID einer Auswahl-Spalte (seit 2.5 auch Formel/Rollup, siehe „Formeln und Rollups“): Zeilen gruppiert liefern (siehe `groups`). Leer (`group=`) = nicht gruppieren. Ohne den Parameter: Gruppierung der Ansicht (Tabelle/Liste: `group`, Board: `group_by`, sonst die erste Auswahl-Spalte wie im Web; Galerie/Kalender: keine). |
| `limit` | Höchstens so viele Zeilen (1–5000; größere Werte werden auf 5000 begrenzt). Ohne `limit`: alle ab `offset`. |
| `offset` | Ab dieser Position (0-basiert) in der fertig gefilterten, sortierten (und gruppierten) Liste. |
| `tz` | Zeitzone des Geräts (IANA, z. B. `Europe/Berlin`) für „heute / diese Woche / diesen Monat“ und das Tagesdatum von „Erstellt“/„Zuletzt bearbeitet“. Standard: UTC. **Apps sollten sie immer mitschicken**, wenn Datumsfilter vorkommen können. |
| `today` | Tagesdatum des Geräts `YYYY-MM-DD` (Standard: heute in `tz`). |

Falsche Werte (kein JSON, keine Liste, `limit=0`, unbekannte Zeitzone …) → `400`. Kann eine Ansicht nicht ausgewertet
werden, weil die gespeicherten Daten nicht passen (dort, wo das Web mit einem Fehler abbricht – z. B. Relation
„enthält“ bei Zeilen ohne Verknüpfung), kommt `400` mit Meldung statt einer abweichenden Liste. Rechte wie bisher:
kein Zugriff → `404`; Nicht-Eigentümer sehen keine archivierten Zeilen; Eintrags-Vorlagen (`templates`) bekommen
Eigentümer und – seit fix27 E1 – Personen mit *Bearbeiten* (siehe „Eintrags-Vorlagen, Startseite, neue Einträge“).

### Antwort

Wie bisher (`schema`, `templates`, `rows` mit `id`, `title`, `icon`, `props`, `updated`, `created`, `preview`, bei
`/api/notes/…/rows` zusätzlich `role`) – `rows` enthält aber nur die Zeilen des Ausschnitts, in der Reihenfolge der
Ansicht. Zusätzlich:

| Feld | Bedeutung |
|---|---|
| `total` | Alle Zeilen der Datenbank, die der Aufrufer sieht (ohne Filter) – im Web „… von **total** Einträgen“. |
| `matched` | Zeilen nach Filter und Suche – im Web „**n** von …“. |
| `offset`, `limit` | Wie angefragt (`limit` nur, wenn gesetzt; begrenzt auf 5000). |
| `groups` | Nur bei Gruppierung: `[{"id": null, "count": n}, {"id": "<option-id>", "count": n}, …]` – zuerst „Ohne …“ (`id: null`), dann je Option in Schema-Reihenfolge, **auch leere**. Das Web zeigt in Tabelle/Liste leere Gruppen nicht, im Board leere Spalten schon (nur „Ohne …“ leer nicht). `rows` steht dann in Gruppen-Reihenfolge; Seiten (`offset`/`limit`) laufen über diese Reihenfolge. |

Seiten passen lückenlos aneinander: gleiche Reihenfolge bei jeder Anfrage (Grundreihenfolge wie ohne Parameter:
Sortierfeld, Anlegezeit – bei exakt gleicher Anlegezeit zusätzlich nach ID, damit Seiten stabil sind). Zwischen zwei
Seiten geänderte Daten können sich wie bei jeder Seitenabfrage verschieben – meldet der Live-Kanal eine Änderung an
der Datenbank oder ihren Einträgen, die aktuelle Seite neu laden (wie bisher die ganze Liste).

### Genau wie im Web

Der Server bildet die Logik des Webs (`static/pages.js`) 1:1 nach, inklusive Eigenheiten: Vergleiche von Text nach
Zeichencode nach Kleinschreibung (keine sprachabhängige Sortierung, „Ä“ nach „z“), Leeres immer unten, Auswahl nach
Reihenfolge der Optionen, Mehrfachauswahl/Relation nach Anzahl, „Berechnet“ (A ÷ B …) wie im Web gerundet, Zahlen-
filter mit `Number()`-Umwandlung. Geprüft mit Testvektoren aus dem Web-Code (`tools/dbquery_vectors.mjs`,
`tests/datenbank_abfrage.py`). Die Apps können ihre eigene Logik (`DBQuery.swift`, `database.py`) damit vergleichen.

### Beispiele

```
GET /api/app/rows/812?view=offen&limit=8&tz=Europe/Berlin            Widget: erste 8 Einträge der Ansicht "offen"
GET /api/notes/812/rows?view=tab&limit=100&offset=200&tz=Europe/Berlin  dritte Seite à 100
GET /api/notes/812/rows?filters=[]&sorts=[{"pid":"title","dir":"asc"}]&q=angebot&limit=50
GET /api/notes/812/rows?limit=500&offset=0                              nur blättern, Reihenfolge wie ohne Parameter
```

Antwort (gekürzt): `{"schema": {…}, "templates": [], "rows": [{…}, …], "offset": 0, "limit": 8, "total": 2000,
"matched": 37, "groups": [{"id": null, "count": 2}, {"id": "a1b2", "count": 20}, …], "role": "owner"}`

## Datenbank als CSV exportieren (2.5, Paket 2)

`GET /api/notes/{id}/export.csv` (Sitzung oder Geräte-Schlüssel `hkd_…`, ab Rolle *Lesen*; negative IDs = Datenbank
eines anderen Saga-Servers, wenn er die Fähigkeit `csv` meldet – `remote.caps` enthält dann `"csv"`). Antwort
`text/csv; charset=utf-8` mit `Content-Disposition` (Dateiname = Titel der Datenbank), sonst JSON-Fehler wie `/rows`.
Rein additiv, `MIN_APP` ändert sich nicht.

| Parameter | Bedeutung |
|---|---|
| `all=1` | Alle Einträge (Server-Reihenfolge) und alle Spalten in Schema-Reihenfolge. Sonst gilt die Ansicht: |
| `view`, `filters`, `sorts`, `q`, `group`, `tz`, `today` | Wie bei `GET …/rows` (siehe oben): dieselbe Auswertung (`saga/dbquery.py`), Reihenfolge = `/rows`. Ohne `view`: erste Ansicht. |
| `cols` | Kommaliste von Eigenschafts-IDs: Spalten und Reihenfolge (z. B. sichtbare Spalten einer Block-Ansicht). Ohne: `view.order`, ohne `view.hidden`. |
| `sep=;` | „Excel (Deutsch)“: Semikolon und Dezimalkomma. Standard: Komma und Dezimalpunkt. |
| `safe=0` | Schutz vor Formel-Injektion aus (Standard an: Text-Zellen, die mit `= + - @` Tab oder CR beginnen, bekommen `'` davor). |

Format: UTF-8 mit BOM, CRLF, RFC 4180 (Felder mit Trennzeichen/Zeilenumbruch/Anführungszeichen in `"…"`). Erste Spalte
= Titel (Kopf: `title_name` bzw. „Name“). Werte: Datum `YYYY-MM-DD`, Zahl ohne Einheit und ohne Exponent, Häkchen
`true`/`false`, Auswahl/Mehrfachauswahl/Relation als Namen bzw. Titel mit `, ` verbunden (Relationen nur mit Titeln,
die der Aufrufer sehen darf), „Berechnet“ als Ergebnis, Erstellt/Bearbeitet `YYYY-MM-DD HH:MM` in `tz`. Künftige Typen
(Formel, Rollup, Person, Datei) erscheinen als Text. Apps: Download + Teilen-Blatt wie beim Markdown-Export.

## Import (2.5, Paket 2)

Importe laufen auf dem Server; Vorschau, Zuordnung und Fortschritt zeigt das Web (Apps: „Im Web öffnen“, später
Teilen-Ziel). Alle Endpunkte mit Sitzung oder Geräte-Schlüssel, nur eigene Uploads/Läufe (fremd → `404`).

| Endpunkt | Bedeutung |
|---|---|
| `POST /api/import/upload?name=<pfad>[&token=<t>][&replace=1]` | Rohdaten der Datei als Body (Datenstrom). Antwort `{token, kind, files, size}`; `kind` = `csv`, `md`, `notion`, `trilium` oder `null` (Trilium: ZIP mit `!!!meta.json` bzw. eine einzelne SQLite-Datei, am Inhalt erkannt – Dateiname egal). Weitere Dateien (Ordner ohne ZIP, `name` = relativer Pfad) mit demselben `token`. Grenzen: `IMPORT_MAX_MB` für alle Teile zusammen (`413`), höchstens 2000 Teile; Token gilt 30 Minuten. Höchstens **ein wartender Upload je Konto**: ein neuer Upload ohne `token` antwortet `409`, solange ein anderer wartet (noch nicht gestartet, nicht abgelaufen); mit `replace=1` wird der alte verworfen. |
| `POST /api/import/{token}/analyze` | Body `{kind?, path?, encoding?, sep?, header?}`. CSV: `{encoding, sep, header, rows, columns: [{index, name, guess, values, distinct, options, decimal, date_order, fmt}], title_col, preview (20 Zeilen), warnings, limits}`. Markdown: `{md: {pages, folders, files, unresolved, title}, warnings}`. Notion: `{notion: {pages, databases, rows, files, dbs: [{path, title, rows, columns: [{index, name, guess}]}]}, warnings}` (`guess` siehe `run`; HTML-Export → `error`). Trilium: `{trilium: {source: "zip"|"db", format, schema, pages, code, files, protected, clones, unsupported, hidden, title, password}, warnings}` – `password: true` heißt: die Datenbank hat geschützte Notizen, ein Passwortfeld anbieten (das Passwort selbst gibt es nur in `run`, nie in einer Antwort). Fehler (unbekanntes Schema, Trigger/Views, kaputte Datei) → `400 {error}`. Immer `report` (geprüfte, verworfene Einträge). Nichts wird angelegt. |
| `POST /api/import/{token}/run` | CSV neu: `{kind: "csv", columns: [{index, type: text\|number\|select\|multi_select\|date\|checkbox\|url\|skip, name?, decimal?, date_order?}], title_col, title?, parent_id?, encoding?, sep?, header?}`. CSV an bestehende Datenbank: `target_db` und `columns: [{index, target: "title"\|<eigenschafts-id>}]`. Markdown: `{kind: "md", title?, tags: bool, props: bool, parent_id?}`. Notion (`features`: `import_notion1`): `{kind: "notion", title?, parent_id?, types?: {<csv-pfad>: {<spaltenindex>: text\|number\|select\|multi_select\|status\|date\|checkbox\|url\|email\|phone\|relation\|person\|files\|fx\|skip}}}` – ohne `types` gelten die Vorschläge der Analyse. Trilium (`features`: `import_trilium1`): `{kind: "trilium", title?, tags: bool, props: bool, parent_id?, password?}` – `password` nur für geschützte Notizen einer `.db`; der Server prüft es sofort (falsch → `400`, nichts angelegt; nach 5 Fehlversuchen in 10 Minuten `429`), hält danach nur den Datenschlüssel im Speicher und speichert/loggt das Passwort nie. → `202 {run_id}`; `409`, wenn schon ein Import des Kontos läuft; `400` bei mehr als 30 Spalten. |
| `GET /api/import/runs`, `GET /api/import/runs/{id}` | `{id, kind, name, state: queued\|running\|done\|failed\|cancelled, step: {phase, done, total}, report: {counts, groups: [{code, text, items: [{path, text}]}], more, page}, root, error}`. Abfragen alle 1–2 s. `root` = angelegte Datenbank bzw. Sammelseite, `report.page` = Seite „Importbericht“. |
| `POST /api/import/runs/{id}/cancel` | Abbruch; bereits Angelegtes wandert in den Papierkorb. |
| `DELETE /api/import/{token}` | Upload verwerfen. |

Notion-Import (`import_notion1`): ZIP aus Notion „Exportieren“ → „Markdown & CSV“ (auch als `Export-….zip` mit
Teil-ZIPs `…-Part-N.zip`; genau eine Ebene, nur wenn das äußere ZIP ausschließlich ZIPs enthält). Formel-/Rollup-
Spalten kommen als Text mit Ergebniswert und tragen im Schema `fx_hint: true` – Clients bieten dafür „In Formel
umwandeln“ an (Schema-PATCH mit `type: "formula"` und `expr`; der Server entfernt `fx_hint`). Personen werden Text,
E-Mail eine URL `mailto:`, Telefon Text, Status eine Auswahl mit `status: true` und Gruppen.

Trilium-Import (`import_trilium1`): offizieller ZIP-Export (Format HTML oder Markdown) oder die Sicherung
`document.db`/`backup-*.db` (nur gelesen, abgesichert geöffnet). Abbildung: eine Sammelseite (exportierte Wurzel bzw.
„Trilium-Import <Datum>“), darunter der Baum 1:1 in Trilium-Reihenfolge; Zweig-Prefix wird „Prefix - Titel“; Klone
werden Verweisseiten (Icon 🔗) mit Link auf die eine echte Seite; Code-Notizen (auch `.dat`) genau ein Code-Block mit
Sprache aus dem Mime-Typ; Bilder/Anhänge Saga-Dateien an ihrer Stelle (sonst unten auf der Seite); interne Links und
Include-Notizen Seitenlinks; Labels ohne Wert Tags, übrige Labels/Relationen der Block „Eigenschaften“; Canvas, Mind
Map, Relation Map, Web View u. Ä. Seiten mit Hinweis. Nicht übernommen: gelöschte Notizen, Revisionen, Systembaum
(`_hidden` …), geschützte Notizen ohne Passwort (Bericht nennt nur die Position, `🔒 n`).

## Formeln und Rollups in Datenbanken (2.5, Paket 1 Etappe 1)

Zwei neue Eigenschaftstypen. **Der Server rechnet die Werte beim Lesen** – Apps zeigen sie nur an (kein eigener Parser,
keine eigene Rollup-Logik). Ob ein Server das kann: `GET /api/version` → `features` enthält `formula1` (Formeln),
`rollup1` (Rollups) und `dbgroup1` (Gruppieren nach Formel/Rollup). Ältere Server melden kein `features`-Feld. Bei
Seiten anderer Saga-Instanzen zusätzlich `remote.caps` mit `formula1`. `MIN_APP` bleibt `1.0.0`.

### Schema

```
{"id": "summe", "name": "Summe", "type": "formula", "expr": "if(prop(\"menge\") > 0, prop(\"preis\") * prop(\"menge\"), 0)",
 "rtype": "number", "fmt": "euro", "show": "ring"}
{"id": "pbud", "name": "Projektbudget", "type": "rollup", "rel": "<relation-pid>", "target": "<pid>|title",
 "fn": "sum", "rtype": "number", "fmt": "euro"}
```

- `rtype` (Ergebnistyp) setzt **der Server**: `number` | `text` | `checkbox` | `date` | `list`. Clients schicken ihn
  nicht (wird ignoriert). Fehlerhafte Formel (z. B. Spalte gelöscht): `rtype: "text"`, Werte kommen als Fehler (s. u.).
- `expr` enthält **IDs** (`prop("menge")`), nie Namen. `fmt`/`show` wie bei Zahlen (nur für `rtype: "number"` sinnvoll).
- `rowdep: true` (setzt **der Server**, Ticket 2373): Der Wert hängt von anderen Zeilen ab (`prev()`/`next()`, auch über
  andere Formeln). Nach einer Änderung an einer Zeile können sich dann auch Werte anderer Zeilen ändern – die
  `calc`-Antwort des `PATCH` gilt nur für die eigene Zeile, Ansichten also neu laden (das Web tut es gebündelt).
- Rollup `fn`: `count filled empty pct_filled unique sum avg median min max range checked unchecked pct_checked earliest
  latest` (wie die Fußzeile; gerundet auf 2 Stellen, Prozente ganzzahlig) oder `show` („Original anzeigen“, Liste von
  Texten). `earliest`/`latest` → `rtype: "date"`, `show` → `list`, sonst `number`.
- Schema wird wie immer **vollständig roh** zurückgeschrieben (unbekannte Schlüssel bleiben) – Apps dürfen Formel-/
  Rollup-Spalten weder entfernen noch ändern (Bearbeiten nur im Web: Hinweis „Formel im Web bearbeiten“).

### Werte in `props` (alle Lesestellen)

`GET …/rows` (auch `/api/app/rows/{id}`), `GET /api/notes/{zeile}` (Einzelzeile), Widgets, Export: Werte stehen fertig in
`row.props[pid]` – wie gespeicherte Werte, aber **nie gespeichert** (beim `PATCH` mitgeschickt → stillschweigend
verworfen):

| `rtype` | Wert in `props` | Anzeige |
|---|---|---|
| `number` | Zahl (ganze Zahlen ohne `.0`) | wie Zahl-Spalte (`fmt`, `show`) |
| `text` | Text (höchstens 10 000 Zeichen) | Klartext (kein HTML/Markdown; `style()`/`link()` liefern nur den Text) |
| `checkbox` | `true` / `false` | Häkchen (nur lesen) |
| `date` | `"YYYY-MM-DD"` (Tag) oder `"YYYY-MM-DDTHH:MM"` (Zeitpunkt, Ortszeit in `tz`) | Datum bzw. Datum + Uhrzeit |
| `list` | Liste von Texten | Chips oder „a, b, c“ |

Leerer Wert = Schlüssel fehlt. Laufzeitfehler je Zelle: Wert fehlt, die Zeile hat
`"fx_err": {"<pid>": "<code>"}` (nur wenn es Fehler gibt). Codes: `syntax type num len budget time arg ref date cycle`
(z. B. `num` = Division durch 0, `ref` = verwendete Spalte gelöscht, `time` = Zeitlimit der Anfrage, Wert nicht
gerechnet). Anzeige „#Fehler“, Erklärung im Tooltip/Untertitel.

**Vorheriger/nächster Eintrag (`prev`/`next`, Ticket 2373):** `prev(ausdruck)` bzw. `prev(ausdruck, prop("pid"))`
rechnet `ausdruck` im vorherigen Eintrag (`next`: im nächsten, auch als Methode `ausdruck.prev(prop("pid"))`).
Reihenfolge: aufsteigend nach der Eigenschaft wie die Tabellen-Sortierung (`dbquery`), bei Gleichstand und ohne
zweites Argument die Reihenfolge der Tabelle ohne Sortierung (`sort`, `created`, `id`). Mitgezählt werden alle
Zeilen der Datenbank, die die anfragende Person sehen darf, ohne Vorlagen, Archiv und Papierkorb – unabhängig von
Filter, Suche und Blättern (`offset`/`limit`) der Anfrage. Zeilen ohne Wert in der Sortier-Eigenschaft (leer, leerer
Text, Fehler) zählen nicht mit; kein Nachbar → leer (kein Fehler). Die Sortier-Eigenschaft darf keine Liste sein
(Mehrfachauswahl, Relation, Person, Dateien); sie und alles in `ausdruck` zählt für Ketten/Kreise mit, eine Formel
kann sich also auch über `prev` nicht selbst verwenden.

**Laufende Summe (`cumsum`, Ticket 2751):** `cumsum(ausdruck[, prop("pid")])` = Summe von `ausdruck` über alle Zeilen bis
einschließlich der eigenen, in derselben Reihenfolge wie `prev`/`next` (auch Methode `ausdruck.cumsum(prop("pid"))`).
Gleiche Regeln für Sichtbarkeit, Archiv/Vorlagen, öffentliche Seiten, `rowdep` und Ketten/Kreise. Zeilen ohne Wert in der
Sortier-Eigenschaft: leer. Leere Werte und Nicht-Zahlen zählen nicht (wie Rollup `sum`, Zahlen als Text zählen); bis zur
ersten Zahl leer. Ergebnistyp `number`, ungerundet. Ein Fehler beim Rechnen von `ausdruck` selbst pflanzt sich auf die Folgezeilen fort; eine andere Formel-Spalte mit Fehler zählt wie leer.
Je Eigenschaft und Anfrage wird die Summen-Reihe einmal gerechnet (O(n log n) + O(n)).

**Öffentliche Seiten** (veröffentlichte Tabelle, eingebettete Datenbank, Diagramm, Widget und die Zeilen-Seite mit der
ersten Ansicht): Hat die Ansicht einen Filter, zählen für `prev`/`next` nur die Zeilen, die er durchlässt – sonst
zeigte die Tabelle Werte aus Zeilen, die sie gar nicht zeigt. Ausnahme: Der Filter nutzt selbst eine Eigenschaft mit
`rowdep` (sonst entstünde ein Kreis), dann zählen alle öffentlichen Zeilen. Für Eigentümer, Freigaben und die API
bleibt es dabei: Filter spielen keine Rolle.

**Zeitzone:** `today()`, `now()`, `formatDate` usw. rechnet der Server in `tz` (Query-Parameter von `…/rows`, wie bei
Datumsfiltern; ohne `tz`: Zeitzone des Servers). **Apps schicken `tz` immer mit** – auch ohne Filter.

**Rechte (Rollups):** Ein Rollup sieht nur verknüpfte Einträge, die die anfragende Person sehen darf (Ziel-Datenbank
nicht geteilt → kein Wert, kein Titel). Gleiches gilt für Relationstitel in Formeln.

### Nach Speichern sofort anzeigen

`PATCH /api/notes/{zeile}` mit `props` oder `title` antwortet zusätzlich mit `"calc": {"<pid>": wert, …}` (alle
Formeln/Rollups der Zeile, `null` = leer) und `"fx_err": {…}` (leer = keine Fehler) – nur, wenn die Datenbank
Formeln/Rollups hat. Werte übernehmen, kein Neuladen nötig. Datenbanken, deren Rollups auf die geänderte Datenbank
zeigen, bekommen `note.changed` (ohne `row`) – dann neu laden.

### Filter, Sortierung, Gruppen

Formel/Rollup verhalten sich wie ihr `rtype`: `number` wie Zahl (`eq gt lt`, Sortierung numerisch), `text` wie Text
(`contains not_contains is_empty not_empty`), `checkbox` wie Häkchen, `date` wie Datum (`before after eq today
this_week this_month`), `list` wie Relation (`contains` mit Text, Sortierung nach Anzahl). Auf dem Server identisch
(`dbquery`), geprüft gegen das Web.

**Gruppieren nach Formel/Rollup** (`dbgroup1`, Ergebnis `number`/`text`/`checkbox`/`date`): `view.group_by` (Board) bzw.
`view.group` (Tabelle/Liste) darf eine solche Spalte sein. Gruppen = **vorkommende Werte**, nur lesend (Karten nicht
zwischen Spalten ziehen, „+ Neu“ in einer Spalte setzt keinen Wert). `groups` in der Antwort:

```
"groups": [{"id": null, "count": 1},                                  zuerst die Leeren ("Ohne …")
           {"id": "Montag", "value": "Montag", "count": 2},           dann je Wert: id = Wert als Text, value = Wert
           {"id": "Mittwoch", "value": "Mittwoch", "count": 1}]
```

Reihenfolge: `number` aufsteigend; `checkbox` erst `false`, dann `true` (keine Leeren); `text` nach Zeichencode – **sind
alle Werte Wochentagsnamen** (`formatDate(…, "dddd")`/`"ddd"`, de/en/es/ru/th), dann Montag … Sonntag; `date` als Text.
Leere Gruppen gibt es hier nicht (nur „Ohne …“ mit `count` 0). Apps, die selbst gruppieren, nehmen genau diese Regel;
einfacher: `group` bzw. `view` an den Server geben und `groups` übernehmen.

### Formel prüfen (Editor, nur Web nötig)

`POST /api/notes/{db}/formula/check` `{"expr": "...", "pid": "<spalte>", "names": true}` (ab *Bearbeiten*) →
`{"ok", "rtype", "expr" (mit IDs), "display" (mit Namen), "error": {"pos", "msg", "code"} | null, "preview":
[{"id", "title", "value", "error"}]}` (erste 5 Einträge, Rechte der Person). `names: true` = `prop("…")` nennt Namen.

### Sprache (Notion-2.0-Teilmenge, Etappe 1)

Operatoren `+ - * / % ^ == != < <= > >= and or not && || ! ? :`, Listen `[a, b]`, Funktions- und Methodenschreibweise
(`length(x)` = `x.length()`). Logik `if ifs empty and or not`; Zahlen `abs round floor ceil min max sum mean median sqrt
cbrt pow mod sign exp ln log10 log2 toNumber pi e`; Text `concat join length lower upper trim contains startsWith
endsWith replace replaceAll substring slice split repeat padStart padEnd format style unstyle link` (keine Regex: ersetzt
wörtlich); Datum `now today date parseDate formatDate dateAdd dateSubtract dateBetween timestamp fromTimestamp year month
week day weekday hour minute` (`day` = Wochentag 1–7, `date(d)` = Tag im Monat); Listen `at first last includes sort
reverse unique flat`. Werte: Auswahl → Name, Mehrfachauswahl/Relation → Liste von Namen/Titeln, Erstellt/Bearbeitet →
Zeitpunkt. Später (Etappe 2): `map filter find some every let lets test match`, Eigenschaften verknüpfter Einträge.
Grenzen: 2000 Zeichen, 400 Bausteine, 32 Ebenen, 8 Formeln hintereinander, `^` mit |Exponent| ≤ 1000, Text 10 000
Zeichen, Listen 1000 Einträge, Schrittbudget je Zeile, 2 s je Anfrage.

Testvektoren für die Anzeige-Tests der Apps: `tests/vectors/formula.json` (Ausdruck → Wert/rtype/Fehler).

### Ältere Server und Föderation

- Server ohne `formula1`: Typen kommen nicht vor; nichts zu tun.
- Eine ältere **Gegen-Instanz** (Föderation ohne `formula1`) bekommt Formel/Rollup als nur-lesbare Text-Spalte
  (`type: "text"`, Original in `fx_orig`, Wert als Text). Speichert sie das Schema zurück, stellt der Eigentümer die
  Formel aus `fx_orig` wieder her. Apps müssen dafür nichts tun.
- Seiten anderer Instanzen (negative IDs): Werte rechnet der **Eigentümer-Server** mit den Rechten der Person; Antwort-
  format identisch (`fx_err`, `groups` mit `value`, `calc` im PATCH).

## Datenbanken: Status, relative Filter, Datum mit Uhrzeit, Unteraufgaben, Tabellenoptionen (2.5, Paket 5)

Alles **rückwärtskompatibel**: neue Felder im Schema/in den Ansichten, keine neuen Typen, keine Migration, `MIN_APP` bleibt
`1.0.0`. Ob ein Server es kann: `GET /api/version` → `features` enthält

| Fähigkeit | Bedeutung |
|---|---|
| `status1` | Auswahl mit `status: true` und `group` je Option; Ansicht `group_status`; Filter `status_group` |
| `relfilter1` | neue relative Datumsfilter (s. u.) |
| `datetime1` | Datum mit Uhrzeit (Offset) und Zeitraum `start/end`; Apps dürfen den **vollen** Wert schreiben |
| `subtasks1` | Selbst-Relationen mit Rolle (Unteraufgaben/Abhängigkeiten), `view.sub`, `depth`/`sub_of`, `blocked` |
| `tableopts1` | Tabellen-Block `headCol`/`colWidths`/`colors`; Datenbank-Tabelle `wrap_cols`/`freeze`; Kalender `range` |

**Regel 0 gilt weiter:** Clients schreiben Schema und Blöcke **vollständig roh** zurück (unbekannte Schlüssel bleiben) –
dann bleiben alle neuen Felder auch bei Apps erhalten, die sie nicht kennen. Einstellen (Status-Gruppen zuordnen,
Unteraufgaben/Abhängigkeiten aktivieren, Fixieren, Farben/Breiten) geschieht im Web; Apps müssen es nur **anzeigen**
(Mindestumfang unten).

### Status (P5-E2: Auswahl mit Gruppen)

```
{"id": "status", "name": "Status", "type": "select", "status": true, "options": [
  {"id": "todo", "name": "Offen", "color": "gray", "group": "todo"},
  {"id": "doing", "name": "In Arbeit", "color": "blue", "group": "doing"},
  {"id": "done", "name": "Erledigt", "color": "green", "group": "done"}]}
```

- Wert in `props` wie bei jeder Auswahl: die **Options-ID** (kein neuer Typ). Ohne `status1` ist es eine normale Auswahl.
- `group` ∈ `todo | doing | done`; fehlt/ungültig → der Server speichert `todo`. Nur bei `status: true`.
- Neue Datenbanken (Standard-Schema) haben `status: true` mit den drei Gruppen.
- **Anzeige:** Gruppensymbol vor dem Namen: `todo` ○, `doing` ◐, `done` ● (Web: `○ Offen`). Auswahl-Liste beim
  Bearbeiten nach Gruppen ordnen (Zu erledigen / In Arbeit / Erledigt), Werte bleiben Options-IDs.
- **„Erledigt“** = Option in Gruppe `done` (für Aufgabenquellen, „blockiert“, Fortschritt).
- **Ansicht** `"group_status": true` (Board mit `group_by` bzw. Tabelle/Liste mit `group` auf eine Status-Spalte):
  Spalten/Gruppen nach Gruppe statt je Option. `groups` in `/rows`:
  `[{"id": null, "count": n}, {"id": "todo", …}, {"id": "doing", …}, {"id": "done", …}]` (`id` = Gruppe, nicht Option).
  Karte in eine Gruppen-Spalte ziehen → Wert = **erste Option** dieser Gruppe (Schema-Reihenfolge); liegt die Karte schon
  in einer Option dieser Gruppe, nichts ändern.
- **Filter** `{"pid": "<status>", "op": "status_group", "value": "todo|doing|done|open"}` – `open` = alles außer `done`.
  Leere Zeilen passen nie; unbekannter Wert → Filter zählt nicht.

### Relative Datumsfilter (relfilter1)

Neue `op` für Datum, Erstellt/Bearbeitet und Formel/Rollup mit `rtype: "date"` (gelten auch für bedingte Farben
`view.colors`):

| `op` | `value` | Bedeutung (Tage im Kalender von `tz`, „heute“ = `today`) |
|---|---|---|
| `yesterday`, `tomorrow` | – | gestern / morgen |
| `last_week`, `next_week` | – | Mo–So der Vor-/Folgewoche (`this_week` wie bisher Mo–So) |
| `last_month`, `next_month`, `this_year` | – | Kalendermonat / -jahr |
| `overdue` | – | Ende vor heute (Zeitraum: das **Ende** zählt) |
| `next_days` | `"N"` (1–366) | heute bis heute+N−1 (**inkl. heute**) |
| `past_days` | `"N"` (1–366) | heute−N+1 bis heute |
| `on_or_before`, `on_or_after` | `"YYYY-MM-DD"`, `"today"`, `"today+N"`, `"today-N"` | Stichtag inklusive |

- Ein **Zeitraum** passt, wenn er das Fenster **berührt** (Start ≤ Fensterende und Ende ≥ Fensteranfang);
  `on_or_before` prüft den Start, `on_or_after` das Ende. Leere Werte passen nie.
- Unvollständiger `value` (leer, keine Zahl, 0, > 366, ungültiges Datum) → der Filter **zählt nicht** (alle Zeilen,
  auch leere), wie andere unvollständige Filter.
- `tz` und `today` an `…/rows` wie bisher – **immer mitschicken**. Server (`saga/dbquery.py`) und Web
  (`static/pages.js relDate`) sind identisch (Testvektoren `tests/dbquery_vectors.json`, 640 Fälle).
- Alte Apps: unbekannter `op` → Filter wirkt nicht (zeigen mehr Zeilen). Neue Apps rechnen lokal nach derselben Regel
  oder geben `view`/`filters` an den Server.

### Datum mit Uhrzeit / Zeitraum (P5-E1, datetime1)

Schema: `{"type": "date", "time": true, "range": true}` – beides nur **Vorgaben für die Eingabe** (Uhrzeit- bzw. Ende-Feld
zeigen); jeder Datumswert darf jede Form haben. Wert bleibt **ein String**:

| Form | Beispiel |
|---|---|
| Tag | `2026-10-27` |
| Zeitpunkt (Wandzeit **mit Offset**, ohne Sekunden) | `2026-10-27T14:30+01:00` |
| Zeitraum (`start/end`, Ende inklusive, Teile gemischt erlaubt) | `2026-10-27/2026-10-29`, `2026-10-27T09:00+01:00/2026-10-27T11:00+01:00` |

- **Schreiben** (`PATCH`/`POST` `props`): Server prüft streng und speichert normalisiert – Sekunden fallen weg, `Z` →
  `+00:00`, `+0100` → `+01:00`; Offset Pflicht bei Uhrzeit (sonst `400`), Uhrzeit nur für Jahre 1900–9998,
  Ende vor Beginn → `400`, `a/a` → `a`. Neue Apps schreiben die Ortszeit des Geräts mit **ihrem** Offset.
- **Alte Apps** schreiben nur `YYYY-MM-DD`: Ist der gespeicherte Wert ein Zeitpunkt/Zeitraum mit **demselben Starttag**,
  behält der Server den gespeicherten Wert (Uhrzeit/Ende gehen nicht verloren). Anderer Tag → nur der neue Tag
  (Uhrzeit weg). Neue Apps erkennen an `datetime1`, dass sie den vollen Wert schreiben dürfen.
  Uhrzeit/Ende **bewusst entfernen** (gleicher Tag): `YYYY-MM-DD/YYYY-MM-DD` schicken – der Server speichert den reinen Tag.
- **Lesen:** die ersten 10 Zeichen sind der Tag der eintragenden Person (alte Apps zeigen so den richtigen Tag bzw. den
  Start). **Anzeige** in der Zeitzone des Betrachters umrechnen (`14:30+01:00` → in New York 08:30), Zeitraum als
  „27.10.2026 14:30 – 16:00“ (gleicher Tag) bzw. „27.10.2026 – 29.10.2026“; Originalzeit bei anderer Zone im Tooltip.
- **Filter/Sortierung (Server und Web):** Kalendertag in `tz` (`23:30+02:00` am 27. ist in Bangkok der 28.); `eq` =
  Tag liegt im Zeitraum, `before` = Start vor dem Tag, `after` = Ende nach dem Tag; Sortierung nach Start (lokal
  `YYYY-MM-DDTHH:MM`, ein reiner Tag zählt als Tagesbeginn – bei gleichem Text-Beginn stabil).
- **Formeln:** Datums-Eigenschaft liefert Zeitpunkt bzw. Zeitraum; `hour`, `minute` in `tz`; `dateStart(d)`/`dateEnd(d)`
  = Beginn/Ende eines Zeitraums (sonst der Wert selbst); `dateBetween(dateEnd(p), dateStart(p), "hours")` = Dauer.
- **Kalender-Ansicht:** Uhrzeit vor dem Namen, Zeitraum auf jedem Tag (höchstens 62); Ziehen auf einen anderen Tag
  verschiebt Uhrzeit **und** Ende mit.
- CSV: ISO-String unverändert. Markdown/Veröffentlichen: lesbar (Zeitzone des Servers).

### Unteraufgaben und Abhängigkeiten (subtasks1)

Zwei gekoppelte Relationen **derselben Datenbank** (`target` = eigene ID), Kopplung stellt nur der Server her:

```
{"id": "par", "name": "Übergeordnet", "type": "relation", "target": 812, "pair": "r1a2b3c4", "role": "parent"}
{"id": "r1a2b3c4", "name": "Unteraufgaben", "type": "relation", "target": 812, "pair": "par", "role": "children"}
{"id": "blk", "name": "Blockiert durch", "type": "relation", "target": 812, "pair": "r5d6e7f8", "role": "blocked_by"}
{"id": "r5d6e7f8", "name": "Blockiert", "type": "relation", "target": 812, "pair": "blk", "role": "blocking"}
```

- Aktivieren (Web): Spalte mit `two_way: true`, `role: "parent"` bzw. `"blocked_by"`, `target` = eigene DB → Server legt
  die Gegenspalte im selben Schema an und spiegelt vorhandene Werte. Rollen gibt es nur bei Selbst-Relationen.
- Werte wie jede Relation (Liste von IDs), Gegenseite zieht der Server nach. `parent` höchstens **ein** Wert (weitere
  werden verworfen; ein neuer Elternteil löst den alten). `400` bei Selbstbezug, Kreis oder Tiefe > 10.
- **Ansicht** `"sub": {"parent": "<pid mit role parent>", "mode": "nested|flat|parents_only"}` (Tabelle/Liste, nicht mit
  Gruppierung). `nested` in `…/rows?view=…`: Kinder direkt hinter ihren Eltern (je Ebene in Ansichts-Reihenfolge),
  passt ein Kind zum Filter, bleibt die Eltern-Kette sichtbar; jede Zeile hat dann `depth` (0 = oberste Ebene) und
  `sub_of` (Eltern-ID oder `null`); Blättern läuft über diese Reihenfolge. `parents_only`: nur Zeilen ohne Elternteil.
- **„blockiert“:** Zeilen in `…/rows` und `GET /api/notes/{zeile}` tragen `"blocked": true`, wenn ein Eintrag aus
  `blocked_by` nicht erledigt ist (Status-Gruppe `done`; ohne Status-Spalte: erstes Häkchen). Nur gelesen, nie
  gespeichert. Anzeige: „⛔“ mit Hinweis.
- Apps Etappe 1: Relationen gehen schon; neu nur Einrückung in der **Liste** (`depth`) und „⛔ blockiert“; Tabelle flach
  mit Spalte „Übergeordnet“. Aktivieren nur im Web. Ohne `subtasks1`: normale (einseitige) Relation.

### „Diese Seite“ in Vorlagen (P5-E3)

Filter in **Block-Ansichten** eingebetteter Datenbanken (`data.views[].filters`) dürfen
`{"pid": "<relation>", "op": "contains", "value": "@self", "self": true}` sein. Beim Anlegen aus einer Eintrags-Vorlage,
beim Duplizieren und beim Galerie-Import (`$self`) setzt der Server `value` auf die **ID der neuen Seite**; `self: true`
bleibt. Apps tun nichts (sie sehen eine echte ID). Im Vorlagen-Body selbst bleibt `@self` (alte App filtert dort „leer“ –
korrekt, die Vorlage hat keine Einträge).

### Tabellenoptionen (tableopts1)

**Einfacher Tabellen-Block** (`type: "table"`), zusätzliche `data`-Felder (Server bereinigt):

```
{"withHeadings": true, "content": [["A","B","C"], …], "headCol": true, "colWidths": [50, 30, 20],
 "colors": {"r": {"1": "blue"}, "c": {"2": "green"}, "x": {"2,1": "red"}}}
```

- `headCol`: erste Spalte als Kopf (fett, Kopf-Hintergrund). `colWidths`: Prozent je Spalte (5–90, Summe 100, genau so
  viele wie Spalten, höchstens 20) – passt die Anzahl nicht (Spalte hinzugefügt), gleich breit anzeigen.
- `colors`: Hintergrund je Zeile `r`, Spalte `c`, Zelle `x` (`"zeile,spalte"`, 0-basiert, Zeile 0 = Kopfzeile), Farben
  aus `gray brown orange yellow green blue purple pink red` (hell getönt, Text bleibt Vordergrundfarbe). Vorrang
  **Zelle > Zeile > Spalte**.
- **Apps: Anzeige Pflicht**; Zellen bearbeiten mit Regel 0 (alle Felder außer `content` unverändert zurückschreiben).
  Markdown-Export ohne Farben/Breiten; Veröffentlichen mit Klassen (`pw-N`, `pc-<farbe>`).

**Datenbank-Ansicht:**

| Feld | Bedeutung |
|---|---|
| `wrap: true` | Zeilenumbruch in allen Zellen (sonst einzeilig, abgeschnitten) |
| `wrap_cols: ["title", "<pid>", …]` | Umbruch nur in diesen Spalten |
| `freeze: 1..3` | so viele Spalten ab links fixiert (1 = Name) – beim waagrechten Scrollen stehen sie |
| `page_size: 10\|25\|50\|100` | „Einträge pro Seite“ (Tabelle, Liste, Galerie; 2686). Fehlt = alle Zeilen. Der Server hält nur diese vier Werte, anderes fällt weg. Steht im `schema.views[]` von `GET /api/notes/{db}` und `/rows` sowie in `views[]` der API v1 (`get_database_schema`). `/rows` liefert weiter alle Zeilen; wer blättern will, nutzt `limit`/`offset` (Formelwerte mit `prev`/`next` bleiben über die ganze Menge gerechnet). Ältere Apps ignorieren das Feld und zeigen wie bisher alles. Apps: Seitenleiste oder „Mehr laden“ in Seitengröße |
| `range: "week"` | nur Kalender: Wochenansicht Mo–So (ohne Feld = Monat); Web: Umschalter Woche/Monat + „Heute“ |
| `colors` | bedingte Farbe (wie bisher) – färbt Tabellenzeilen, Listeneinträge, Kalendereinträge **und** Board-/Galerie-Karten (Fläche + Streifen oben) |

Apps: `wrap`/`freeze` anzeigen (Telefon: erste Spalte fixiert ist ohnehin sinnvoll), `range: "week"`: Woche als Spalten
(Tablet/Mac/Linux) bzw. Tagesliste (Telefon); Einstellen optional.

### Mindestumfang Apps (Paket 5)

Anzeigen: Status-Symbol + gruppierte Auswahl, Datum mit Uhrzeit/Zeitraum in Zeitzone des Betrachters, „⛔ blockiert“,
Einrückung in der Liste (`depth`), Tabellen-Block mit Breiten/Kopfspalte/Farben, DB-Tabelle `wrap`/`freeze`,
Kalender-Woche, Kartenfarben. Bearbeiten: Datum mit Uhrzeit/Zeitraum (nur mit `datetime1`), neue Filter im Filterdialog.
Fallback ohne `features`: alles wie bisher.

### Föderation

Keine neue Fähigkeit nötig: Status/Rollen/Ansichtsfelder sind Schema-Felder (alte Gegenstellen zeigen eine normale
Auswahl/Relation und schreiben das Schema roh zurück), Werte rechnet/prüft der Eigentümer-Server. Ältere Gegenstellen
werten unbekannte Filter-Operatoren nicht aus (zeigen mehr Zeilen) – harmlos. „Diese Seite“ schreibt der Eigentümer
beim Anlegen um (`rowtpl`).

## Personen und Dateien in Datenbanken (2.5, Paket 1 Etappen 2/3)

Zwei neue Eigenschaftstypen. Ob ein Server sie kann: `GET /api/version` → `features` enthält `person1` bzw. `file1`;
bei Seiten anderer Saga-Instanzen zusätzlich `remote.caps` mit `dbx1`. Ältere Server: Typen kommen nicht vor.
`MIN_APP` bleibt `1.0.0` (ältere Apps zeigen unbekannte Typen leer und schreiben das Schema roh zurück – nichts geht verloren).

### Schema

```
{"id": "wer", "name": "Zuständig", "type": "person", "multi": true, "notify": true}
{"id": "anh", "name": "Anhänge", "type": "files", "max": 10}
```

`multi: false` = höchstens eine Person; `notify: false` = keine Mitteilung bei Zuweisung (Standard: an). `max` = 1…20
Dateien je Zelle (Standard 10). Der Server setzt fehlende Felder auf die Standards.

### Werte – Personen

- In `row.props[pid]` steht eine **Liste von Kennungen**: lokale Konten als Handle `~` + 16 Zeichen (auch das eigene
  Konto), Personen anderer Instanzen als Prinzipal `@name@host`. **Nie der Anmeldename.** Die Kennung hängt nicht von der
  betrachtenden Person ab (gespeicherte Filter gelten für alle gleich).
- Dazu oben in der Antwort `"people": {"<kennung>": {"name", "avatar", "me", "remote", "gone"?}}` – bei `GET …/rows`,
  `GET /api/notes/{zeile}` und der `PATCH`-Antwort. `me: true` = die anfragende Person. `gone: true` = Konto gelöscht
  bzw. unbekannt (Anzeige „Gelöschte Person“, ausgegraut). `avatar` wie überall (`/api/avatar/…`, `null` = Initialen).
- **Setzen:** `PATCH /api/notes/{zeile}` `{"props": {"wer": ["~abc…", "@bert@b.example"]}}` (oder `null` = leeren).
  Erlaubt sind Personen **mit Zugriff auf die Datenbank** (Eigentümer, Freigaben an Personen/Gruppen, auch geerbt, und
  fremde Personen mit Freigabe) sowie man selbst; sonst `400` („Diese Person hat keinen Zugriff …“). Schon eingetragene
  Personen bleiben gültig, auch wenn ihr Zugriff endet. Höchstens 20 je Zelle; Doppelte fallen weg.
- **Auswahl:** `GET /api/notes/{db}/people?q=` (ab Rolle *Lesen*, 60/min) → `{"people": [{"ref", "name", "avatar",
  "me", "remote"}], "more"}` – höchstens 20, nur Personen mit Zugriff, Suche nach Anzeigename. Dieselbe Liste nutzen
  später `@`-Erwähnungen und Aufgaben-Zuweisungen.
- **Filter:** `{"pid": "wer", "op": "me"}` = „ist mir zugewiesen“ (ohne Wert); `contains`/`not_contains` mit einer
  Kennung als `value`; `is_empty`/`not_empty`. **Sortierung** nach dem Namen der ersten Person (leer zuletzt).
  **Suche** (`q`) findet Anzeigenamen. **Gruppieren** (`view.group`/`group_by`, nur lesend): je Kombination von Personen,
  `groups: [{"id": null, "count"}, {"id": "<kennungen mit ,>", "value": ["<kennung>", …], "count"}]`, Reihenfolge
  nach den Namen.
- **Formeln** sehen Personen als Liste von Anzeigenamen. CSV/Markdown-Export: Anzeigenamen. Veröffentlichte Seiten
  zeigen Personen (und Dateien) **nie** – auch nicht über Formeln/Rollups.

### Werte – Dateien

- `row.props[pid]` = `[{"url": "/files/<id>", "name", "size", "mime", "image"}]` (beim Lesen ergänzt; gespeichert werden
  nur `url` und `name`). Fremde Seiten: `url` = `/api/fed/files/<zeile>/<id>`. Datei weg → fällt aus der Liste.
- **Hinzufügen:** wie im Editor hochladen – `POST /api/files?note=<zeile>` (Multipart, Feld `file` bzw. `image`; die
  Datei gehört dem Eigentümer der Datenbank und zählt bei ihm, ab Rolle *Bearbeiten*) → `file.url`; dann
  `PATCH /api/notes/{zeile}` `{"props": {"anh": [{"url", "name"}, …]}}` mit der **ganzen** Liste. Nur Dateien des
  Eigentümers der Datenbank (sonst `400`); mehr als `max` → `400`.
- Öffnen: `GET <url>` (Bilder mit `?w=` verkleinert, sonst Download). Sichtbar für alle, die die Zeile sehen.

### Nach Speichern

`PATCH /api/notes/{zeile}` antwortet bei Datenbanken mit Personen/Dateien zusätzlich mit `"values": {"<pid>": […]}`
(Personen- und Datei-Spalten so, wie der Server sie gespeichert hat – Kennungen bzw. Datei-Angaben) und `"people"`.

### Vorlagen und Duplizieren

`POST /api/notes/{vorlage}/duplicate {"parent_id": <db>}` übernimmt Datei-Werte als Referenz (gleicher Eigentümer). Liegt
das Ziel bei einem **anderen Konto** (eigene Vorlage, Ziel mit Rolle *Bearbeiten*), gehört der neue Eintrag dem Eigentümer
des Ziels: Dateien (Datei-Eigenschaft, Bild-/Datei-Blöcke, Symbol, Titelbild) werden für ihn kopiert (zählen bei ihm,
`507` wenn sein Speicherplatz voll ist), Personen bleiben nur mit Zugriff auf das Ziel. Ohne *Bearbeiten* am Ziel: `403`/`404`.

### Mitteilung „eingetragen“

Neue Art `db.assigned` (`GET /api/notifications`, Einstellung je Konto unter `/api/notifications/settings`, Standard an;
Push-Kategorie `assign`): Text „{name} hat dich eingetragen“ (gebündelt je Zeile, `count`), `note` = die Zeile. Nicht an
sich selbst, nicht bei `notify: false`, nur mit Zugriff; Personen anderer Instanzen über deren Server.

## Aufgabenquellen: Datenbank-Zeilen in der Aufgabenliste (2.5, Paket 7 Teil A)

Offene Zeilen von Datenbanken erscheinen zusammen mit den eigenen Saga-Aufgaben (Inbox) in **einer** Liste. Ob ein Server
das kann: `GET /api/version` → `features` enthält `tasksrc1` (Liste, Abhaken, Anlegen) bzw. `taskdue1` (tägliche
Zusammenfassung). Ohne die Fähigkeit: wie 2.4 (nur Inbox). Alles rückwärtskompatibel, `MIN_APP` bleibt; Apps ohne
`with_sources=1` bekommen die bisherige Antwort unverändert.

### Zuordnung (im Schema der Datenbank)

```
"tasks": {"done": "status", "done_values": ["erledigt"], "open_value": "offen",
          "due": "faellig", "prio": "prio", "prio_map": {"hoch": 1}, "assignee": "zugewiesen"}
```

`done` ist Pflicht: Status (erledigt = Option der Gruppe `done`), Häkchen (`true`) oder Auswahl mit `done_values`.
Alles andere optional; der Server verwirft Schlüssel mit falschem Typ. Eingerichtet wird im Web (DB-Menü „Als
Aufgabenquelle verwenden …“, ab Rolle *Bearbeiten*) bzw. `PUT /api/notes/{db}/tasksource {map?, scope?, subscribe?}`.
Regel 0 gilt: Schema roh zurückschreiben, dann bleibt `tasks` auch in Apps erhalten, die es nicht kennen.
Die Vorlage „Aufgaben & Projekte“ setzt die Zuordnung und abonniert die Aufgaben-DB beim Anlegen.

### Abo je Person

Jede Person abonniert Quellen selbst (höchstens **20**, `409` darüber). Eigene Datenbank: Standard `scope: "all"` (alle
offenen Zeilen); geteilte mit Personen-Eigenschaft: `"assigned"` (nur mir zugewiesene) – je Quelle umschaltbar. Ohne
Personen-Eigenschaft gibt es nur `all`. Jedes Lesen prüft die Rechte neu (ab *Lesen*); ein Abo ohne Zugriff liefert nichts
und wird entfernt. Datenbanken anderer Saga-Server (negative IDs) gehen noch nicht (`400`).

- `GET /api/notes/{db}/tasksource` → `{db, map, suggest, scope, default_scope, can_map, hint, count, max}`
- `PUT /api/notes/{db}/tasksource` `{map?: {…}|null, scope?: "all"|"assigned", subscribe?: bool}`
- `DELETE /api/notes/{db}/tasksource` – Abo entfernen
- `GET /api/tasks/sources` → `{sources: […], max: 20}` (auch Quellen ohne Zugriff/Zuordnung, zum Entfernen)

### Lesen: `GET /api/tasks?with_sources=1&today=YYYY-MM-DD&tz=Europe/Berlin`

Bisherige Felder `open`/`done` bleiben; dazu (`sources=1` ist gleichwertig):

```
"items": [
  {"key": "t:12", "kind": "task", "id": 12, "text": "…", "due": "2026-10-28", "prio": 2, "repeat": null,
   "done": false, "overdue": false},
  {"key": "r:345", "kind": "row", "id": 345, "src": 77, "text": "<Zeilentitel>", "due": "2026-10-29", "time": "09:30",
   "due_end": "2026-10-30", "prio": 1, "done": false, "overdue": false, "edit": true, "assignees": ["~ab12…"]}],
"sources": [{"db": 77, "title": "Aufgaben", "icon": "☑️", "role": "owner", "scope": "all", "own": true, "count": 14,
             "truncated": false, "map": {"done": "status", "done_type": "status", "done_value": "erledigt",
             "open_value": "offen", "due": "faellig", "prio": "prio", "prio_values": {"1": "hoch", "2": "mittel",
             "3": "niedrig"}, "assignee": "zugewiesen"}}],
"people": {"~ab12…": {"name": "…", "avatar": null, "me": true, "remote": false}},
"limits": {"sources": 20, "rows": 500}
```

- `items` ist **fertig sortiert** (überfällig, heute, mit Datum, ohne Datum; je Priorität 1 hoch … 3 niedrig) – Apps
  übernehmen die Reihenfolge, keine eigene Mischlogik. `key` ist über beide Arten eindeutig.
- `time`/`due_end` nur bei Datum mit Uhrzeit bzw. Zeitraum (in `tz`, sonst Serverzeitzone). `overdue` gilt fürs Ende.
- Personen nur als Kennung (Handle `~…`, fremde `@name@host`), Namen über `people` – **nie Anmeldenamen**.
- Höchstens 500 offene Zeilen je Quelle (`truncated: true`). Weitere Quell-Eigenschaften: `inactive` (DB gelöscht/
  archiviert), `unmapped` (Zuordnung entfernt), `no_assignee` (`assigned` ohne Personen-Eigenschaft).
- `edit: false` = nur Lesen: Häkchen ausgrauen.
- Widget/„Heute“: `GET /api/app/today?sources=1` liefert zusätzlich `items` (höchstens 20), `more` (Rest), `sources`
  (nur `db`, `title`, `icon`) und `people`.
- Tageszeile (2.6, Bugs-DB 2271 K-D): `GET /api/app/today?line=1&tz=Europe/Berlin` hängt zusätzlich `line` =
  `{enabled, on, line, waiting, counts, quiet, v}` an (Form wie `GET /api/ai/today`, ohne `sentence`/`ask`/`info`;
  `docs/APP-API-KI.md` §13.3). Mittel/Groß zeigen `line.line.text`, Klein und Sperrbildschirm nur `counts`. Ohne
  `line=1` bleibt die Antwort unverändert; ohne Fähigkeit `ai` ist `line` = `{"enabled": false}`.

### Abhaken und ändern

- `PATCH /api/tasks/src/{zeile}` `{done?: bool, value?, due?: "YYYY-MM-DD"|null, prio?: 1|2|3, text?}` → `{ok, src, done?,
  done_value?, prev?}`. Gleicher Weg wie das Props-PATCH der Seite (Rechte ab *Bearbeiten*, sonst `403`; ohne Zugriff `404`;
  Live, Versionen, Mitteilungen). `done: false` setzt `open_value`. Keine Wiederholung für Zeilen.
- **Rückgängig:** Die Antwort auf `done` enthält `prev` = Wert der Erledigt-Eigenschaft *vor* der Änderung (Option-ID,
  `true`/`null` beim Häkchen). Rückgängig schickt ihn mit: `{"done": false, "value": <prev>}` – so steht eine Zeile „Läuft“
  danach wieder auf „Läuft“ statt auf `open_value`. Der Server nimmt `value` nur, wenn es eine offene Option der Eigenschaft
  ist (bzw. `null`/`false` beim Häkchen), sonst `open_value`. Ohne `value` wie bisher. Seit `tasksrc1` (ältere Server
  ignorieren `value`, kein `MIN_APP`).
- App-Schlüssel (Widget): `POST /api/app/tasks/src/{zeile}/done` `{done: true|false, value?}` → gleiche Antwort mit `prev` –
  gleiche Rechte.
- Inbox-Aufgaben weiter über `PATCH /api/tasks/{id}` (`kind: "task"`).

### Neue Aufgabe mit Ziel

`POST /api/tasks` `{text, src: <db>, due?, prio?}` legt eine **Zeile** in der Quelle an (Titel = Text, Standardvorlage der
Datenbank, Status = `open_value`; bei Abo `assigned` bzw. fremder DB bin ich zugewiesen) → `{id, kind: "row", src}`.
Ohne `src`: Inbox wie bisher. Zielauswahl: Inbox + `sources` mit `map`, ohne `inactive` und Rolle `owner`/`edit`.
Schaltfläche `action: "task"` darf `target: <db>` tragen (Meeting-Vorlage); ältere Clients ignorieren es → Inbox.
App-Schlüssel (Teilen-Erweiterung, Siri/Kurzbefehle): `POST /api/app/capture` `{kind: "task", title|text, url?, src: <db>,
due?, prio?}` – gleiche Regeln und Antwort (siehe „Teilen und Kurzbefehle“ unten).

### Offline-Warteschlange (Apps)

- Abhaken einer Zeile offline: entweder `PATCH /api/tasks/src/{zeile}` später nachholen, oder – wo eine Warteschlange für
  Datenbank-Werte schon existiert (Android `DbStore`) – `PATCH /api/notes/{zeile}` `{"props": {map.done: map.done_value}}`
  (bzw. `open_value`; Häkchen: `true`/`false`). Das Props-PATCH verschmilzt einzelne Eigenschaften, andere Werte bleiben.
- Schlüssel der Warteschlange je Eintrag (`t:<id>`/`r:<id>`), letzte Aktion gewinnt (abhaken + wieder öffnen = nichts).
- Rückgängig in der Warteschlange: den Wert *vor* dem Abhaken merken (aus `prev` der Antwort bzw., offline, aus den
  zuletzt geladenen Werten der Zeile) und beim Wieder-Öffnen als `value` mitschicken (bzw. im Props-PATCH genau diesen
  Wert statt `open_value`) – nie pauschal `open_value`, sonst landet „Läuft“ auf „Neu“.
- Beim Nachholen: `403`/`404` → Eintrag verwerfen und Liste neu laden (Recht entzogen, Zeile gelöscht); `400`
  (Zuordnung geändert) → neu laden, `map` neu lesen, nicht wiederholen. Netzfehler/`5xx` → behalten.
- Nach jedem erfolgreichen Nachholen `GET /api/tasks?with_sources=1` neu laden (die Reihenfolge rechnet der Server).

### Widget „Aufgaben“ (`src: "tasks"`)

Zählt Inbox **und** abonnierte Quellen (offen, heute fällig, überfällig, offen diese Woche, **diese Woche erledigt** – für
Zeilen aus dem Zeitpunkt des Übergangs offen → erledigt, egal wo abgehakt). `cfg.include_sources: false` = nur Inbox;
fehlt der Schlüssel, gilt *an* (auch für bestehende Widgets).

### Tägliche Zusammenfassung (`task.due`, taskdue1)

- `GET /api/tasks/digest` → `{on: false, time: "07:30", tz: ""}`; `PUT` mit denselben Feldern (auch einzeln). Standard
  **aus**. `tz` leer = Zeitzone der Ruhezeiten bzw. des Servers.
- Ab der Uhrzeit einmal je Tag, nur wenn etwas heute fällig oder überfällig ist: Mitteilung `task.due`
  (`GET /api/notifications`: `text` „Heute fällig: 2 · überfällig: 1“, `url: "/"`) und Push in der Kategorie `tasks`
  (nur „Aufgaben heute fällig oder überfällig“ – keine Titel, keine Namen).
## Zeitleiste, API-Tokens, Webhooks, MCP (2.5, Paket 1 Etappen 4–7)

`features`: `timeline1`, `api1`, `webhook1`, `mcp1`.

### Ansicht Zeitleiste (`timeline1`)

Neuer Ansichtstyp im Schema einer Datenbank:

```json
{"id": "tl", "name": "Gantt", "type": "timeline", "date_by": "<datum-pid>", "end_by": "<datum-pid | fehlt>",
 "scale": "day | week | month | quarter", "group": "<auswahl-pid | fehlt>", "deps": "<relation-pid | fehlt>"}
```

- **Beginn** = `date_by` (Datum, auch Zeitraum `start/ende` im selben Wert oder „Erstellt“/„Bearbeitet“), **Ende** =
  `end_by` (nur Typ `date`; fehlt → Ende aus dem Zeitraum in `date_by`, sonst eintägig). Einträge ohne Beginn stehen in der
  Liste „ohne Termin“.
- Ziehen ändert die Daten über den normalen Zeilen-PATCH (`props`), **beide** Daten in einem Aufruf; bei einem Zeitraum im
  Beginn wird der Wert `start/ende` gemeinsam geschrieben. Keine neue Server-Logik.
- `deps`: Selbst-Relation mit Rolle `blocked_by` – Pfeile von der blockierenden zur blockierten Zeile.
- **Apps (Mindestumfang):** Zeitleiste nur lesen (Tablet/Mac/Linux waagrecht scrollbar, Telefon als Liste nach Beginn
  gruppiert). Ältere Apps und Apps ohne Zeitleiste zeigen den unbekannten Typ wie bisher als Tabelle.

### API-Tokens, Webhooks, MCP (`api1`, `webhook1`, `mcp1`)

Nur im **Web** zu verwalten (Einstellungen → API); die Apps brauchen dafür nichts. API-Tokens (`sga_…`) sind getrennt von
den App-Schlüsseln (`hk_…`) und Geräte-Schlüsseln (`hkd_…`): sie gelten **nur** an `/api/v1/…` und `/mcp`, nie an den
internen Endpunkten der Apps – und umgekehrt. Vertrag für Dritte: [API.md](API.md).

Neue Mitteilungsart `webhook.disabled` (System-Mitteilung, `system: true`, `url: "/notes?settings=api"`): ein Webhook
wurde nach 20 Fehlschlägen abgeschaltet. Apps zeigen sie wie andere System-Mitteilungen (Titel/Text vom Server).

## Teilen und Kurzbefehle: `POST /api/app/capture`

Nur mit App-Schlüssel `hk_…` (`Authorization: Bearer hk_…`). (2.6: Das PWA-Teilen-Ziel im Web nimmt denselben Weg mit
Sitzung über `POST /api/capture`, siehe APP-API-KI.md §14.5 – für Apps ohne Bedeutung.)

- `{kind: "page", title?, text?, url?}` → neue Seite im „📥 Eingang“ → `{ok, kind: "page", id, url}`.
- `{kind: "task", title?, text?, url?, due?}` → Inbox-Aufgabe (Text = Titel bzw. erste Zeile, Link angehängt) →
  `{ok, kind: "task", id}`.
- **2.5, Neue Aufgabe mit Ziel:** zusätzlich `src: <db>` (und optional `prio` 1/2/3) → neue **Zeile** in dieser
  Aufgabenquelle, gleiche Regeln wie `POST /api/tasks {text, src}` (Rechte ab Bearbeiten, Standardvorlage, `open_value`,
  bei Abo `assigned` bzw. fremder DB bin ich zugewiesen) → `{id, kind: "row", src}`. `src` ohne `kind` gilt als Aufgabe,
  mit `kind: "page"` → `400`. Fehler wie dort (`400` keine Quelle/ungültig, `403` nur Lesen, `404` unbekannt). Ältere
  Apps ohne `src`: unverändert. Ob der Server das kann: `/api/version` → `features` enthält `capsrc1` (ältere Server
  ignorieren `src` und legen eine Inbox-Aufgabe an).

## Lesezeichen aus der Teilen-Erweiterung (2.5)

Nur mit App-Schlüssel `hk_…` (`Authorization: Bearer hk_…`), nie mit Sitzung. Neue Endpunkte, `MIN_APP` ändert sich nicht.

- `GET /api/app/bookmarks/categories` → `{"categories": ["Arbeit", "Lesezeichen"], "default": "Lesezeichen"}`: Namen
  der eigenen Lesezeichen-Kategorien in Dashboard-Reihenfolge, Standard-Namen in der Sprache von `Accept-Language`.
- `POST /api/app/bookmarks` mit `{name, url, category, icon}` → wie `POST /api/bookmarks` (`{id, key, name, url, icon,
  category}`; leerer Name → Host, leere Kategorie → Standard, `400` bei ungültiger Adresse bzw. ungültigem Symbol).

Ändern, Löschen und Auflisten bleiben bei `/api/bookmarks` (nur mit Sitzung, auch der Apps nach `/app/resume`).

## Persönliches Backup (2.3)

Alle Endpunkte mit Sitzung, Geräte-Schlüssel `hkd_…` oder App-Schlüssel `hk_…` und `X-Saga: 1`; sie wirken immer nur
auf das **eigene** Konto (keine Konto-Kennung in der Anfrage). Ist die Funktion vom Admin abgeschaltet, antworten alle
außer `GET` mit `403` (`GET` liefert `allowed: false`). Neue Endpunkte, `MIN_APP` ändert sich nicht.

- `GET /api/account/backup` → `{allowed, ready, running, last_ok, last_attempt, next, target: {kind, address, user,
  folder, flow, allowed} | null, keys: [{short, fp}], schedule: off|weekly|daily, effective_schedule, time, weekday
  (0 = Montag), keep, cats: {pages, templates, archive, trash, versions, files, comments, comments_others, tasks,
  bookmarks, settings}, exclude: [id], runs: [{started, finished, trigger, name, ok, size, step, error}],
  limits: {max_mb, min_h, max_schedule}, flow: {state, login, message}, age_ok}`. `?pages=1` zusätzlich
  `pages: [{id, title, icon, parent, db}]` (eigene Seiten für die Ausschluss-Auswahl). Zeiten in Unix-Sekunden, Texte
  (`step`, `error`, `message`) in der Sprache der Anfrage. **Für Apps: Status anzeigen = diese Antwort.**
- `POST /api/account/backup/run` → `202 {started}` (läuft im Hintergrund; Fortschritt über `GET`). `409` ohne
  Ziel/Schlüssel oder wenn schon eines läuft, `429 {error, retry_at}` bei Unterschreiten des Mindestabstands.
- `POST /api/account/backup/connect` `{url, user?, password?, folder?}` → `{ok, kind, free}` oder bei Nextcloud ohne
  Benutzer `{flow: <login-url>}` (im Browser öffnen; `GET` zeigt `flow.state` wait/ok/err). `POST …/flow/cancel`,
  `POST …/test` → `{ok, free}`, `DELETE /api/account/backup/target` → `{ok, revoked}`.
- `POST /api/account/backup/key/generate` → `{private, public, filename}` (privater Schlüssel nur in dieser Antwort),
  `POST …/key/confirm` `{last6}` bzw. `{drop: true}`, `POST /api/account/backup/key` `{key}`,
  `DELETE /api/account/backup/key/{fp}`.
- `PUT /api/account/backup/settings` `{schedule?, time?, weekday?, keep?, cats?, exclude?}` → wie `GET`.
- `GET /api/account/backup/remote` → `{items: [{name, time, size, complete}]}`;
  `GET /api/account/backup/remote/{name}` → die verschlüsselte Datei (durchgereicht).
- Einspielen in zwei Schritten: `POST /api/account/backup/restore/upload` (Rohdaten, `Content-Type:
  application/octet-stream`, `.zip.age` oder `.zip`) → `{token, size, encrypted}`; dann `POST /api/account/backup/restore`
  `{token | remote: <name>, key?, folder = true, trash = false, versions = true, tasks = false, bookmarks = false}` →
  `{pages, files, versions, tasks, bookmarks, skipped, folder}`. Ein Token gilt 30 Minuten und nur für das Konto, das
  hochgeladen hat; nach dem Einspielen ist er verbraucht (Datei gelöscht) – auch nach einem Fehler. Ausnahme: falscher
  oder fehlender Schlüssel bei einem verschlüsselten Upload, dann bleibt er für einen neuen Versuch gültig.
- Benachrichtigung bei Fehlern: Art `userbackup.failed` (Glocke, `url` = `/?settings=backup`).

## Nextcloud-Dateien in Seiten (2.3)

Neuer Blocktyp `nextcloud` im Seiteninhalt (Editor.js-Format). Apps, die ihn (noch) nicht darstellen, zeigen ihn als
Karte und **schreiben ihn beim Speichern unverändert zurück** (wie jeden unbekannten Block). `MIN_APP` ändert sich nicht.

```json
{"id": "x1", "type": "nextcloud", "data": {"inst": "https://cloud.example.org", "fileid": "4711", "kind": "file",
 "name": "Bericht.pdf", "mime": "application/pdf", "size": 52311, "mtime": 1792400000, "author": "anna",
 "public": false, "fed": false, "sig": "…"}}
```

- `kind`: `file` | `image` | `folder`. `name`, `mime`, `size`, `mtime`: Stand beim Einfügen (nur Anzeige; die aktuellen
  Werte liefert der Status). Keine Pfade – `fileid` ist der Schlüssel.
- `author` (Konto, das den Block eingefügt hat) und `sig` setzt **nur der Server**. Beim Speichern prüft er: bestehende
  Blöcke anderer bleiben unverändert (der Server setzt die gespeicherten Daten wieder ein, auch wenn `sig` fehlt), neue
  Blöcke müssen aus der **eigenen** verknüpften Nextcloud kommen (sonst `403`/`400`, ohne Verknüpfung `409`).
  `public`/`fed` darf nur der Autor ändern. Auf Seiten anderer Instanzen steht in `author` ein Platzhalter (`~…`).
- Status aller Blöcke einer Seite: `GET /api/notes/{id}/nc` → `{enabled, items: [{fileid, author, ok, name?, size?,
  mtime?, mime?, dir?, preview?, entries?: [{name, dir, size}]}]}` (`ok: false` = Karte ohne Inhalt). Ab Rolle „Lesen“.
- Vorschau/Datei: `GET /api/notes/{id}/nc/{fileid}?a={author}&w={breite}` (Bild, `w` ≤ 2000) bzw. `…&dl=1` (Datei als
  Download). Sitzung reicht (für `<img>`), `X-Saga` ist nicht nötig; ohne Leserecht oder ohne Inhalt `404`. Negative
  Seiten-IDs (andere Instanz) gehen über den eigenen Server, nur für Blöcke mit `fed: true`.
- Verknüpfen: `GET /api/settings/nextcloud` → `{enabled, connected, me, server, user, since, used, suggest, flow: {state,
  login, message}}`; `POST /api/settings/nextcloud` `{url}` → `{flow: <login-url>}` (im Browser öffnen, dann `GET`
  abfragen); `POST /api/settings/nextcloud/cancel`; `DELETE /api/settings/nextcloud` → `{ok, revoked}`.
- Auswahl (immer das eigene Konto, `X-Saga`): `GET /api/nextcloud/list?path=/Ordner`, `GET /api/nextcloud/search?q=`
  (leer = zuletzt geändert) → `{items: [{fileid, name, path, dir, mime, size, mtime, preview, kind, inst}]}`;
  `GET /api/nextcloud/thumb/{fileid}?w=`; `POST /api/nextcloud/resolve` `{fileid}` oder `{url}` → `{match, block, item}`
  (Daten für einen neuen Block, ohne `author`/`sig`); `POST /api/nextcloud/import` `{fileid, note?}` → wie `POST
  /api/files` („Als Kopie übernehmen“).

## Anrufe: saga-call v3 (2.4, Etappe E0)

Verbindlicher Vertrag für iOS/iPadOS/macOS, Android und Web (`static/calls.js`). Signatur und Versiegelung bleiben
**unverändert** (`saga-call/v1` lokal, `saga-call/v2` föderiert, Testvektoren wie bisher). Neu sind nur Felder und Typen
im signierten JSON-Text `body`. Endpunkte wie 2.1/2.3 (`POST /api/calls`, `/answer`, `/signal`, `/end`, `/alive`);
`MIN_APP` ändert sich nicht. Ein 1:1-Anruf mit einer 2.1/2.3-Gegenstelle läuft genau wie bisher.

### Server (`GET /api/calls/config`)

Zusätzliche Felder (ältere Server liefern sie nicht – dann gilt: keine v3-Funktionen):

```json
{"enabled": true, "format": "saga-call/v1", "body_v": 3, "features": ["reneg", "pip_hint", "screen2", "multi", "group"],
 "limits": {"endpoints_video": 4, "endpoints_audio": 6, "signals_max": 600, "signals_per_min": 60,
            "signals_hard": 6000, "sig_rate": 240, "sig_burst": 240, "sig_burst_peer": 8, "sig_fill": 240, "sig_fill_peer": 6,
            "sig_token_b": 4096, "sig_req_rate": 600, "sealed_max": 24576, "caps_max": 16, "ring_silent": 8, "handover_s": 15}, "…": "…"}
```

- `features`: `reneg` = der Server reicht offer/answer während des Gesprächs weiter (Budget unten), `pip_hint` = `want`
  wird unterstützt, `screen2` = Bildschirm als zweite Videospur (E3, Abschnitt „Bildschirm v2“), `multi` = weitere Geräte
  im Anruf (E4), `group` = Gruppenanrufe (E5) – beides im Abschnitt „Anrufe: Mehrgeräte und Gruppen“. 2.5: `horn`
  (nur bei eingeschaltetem Feature-Flag `calls.horn`, dazu `"e2e": "saga-horn/v1"`) = Gjallarhorn mit Frame-E2E,
  Vertrag `docs/HORN-E2E.md`; Geräte melden dann `horn` in `caps`.
- `limits.endpoints_*`: Geräte je Anruf (Mesh: 4 mit Video, 6 nur Ton; eigene Zusatzgeräte zählen mit; der Admin kann
  nur senken). E0-Server meldeten 2. Diese Grenzen gelten **nur für Mesh-Anrufe**; Knoten-Anrufe haben `limits.horn`
  (Abschnitt „Anrufe über Gjallarhorn-Knoten“, Grenzen).
- Signal-Budget je Anruf (1:1 ohne Raum, v1/v2): `signals_max` + `signals_per_min` je **angefangener** Minute seit der
  Annahme, höchstens `signals_hard`; darüber und über `sig_rate` je Gerät und Minute → `429`. Ein versiegeltes Signal darf
  `sealed_max` Zeichen (B64) haben.
- 2.6 (Bugs-DB 2436/2449): **Raum** (v3: Gruppe, Knoten, 1:1 über Knoten) – statt Gesamtbudget und `sig_rate` ein
  Token-Topf je Gerät. Kosten einer Anfrage = Summe über die Ziele von `1 + ⌊(Länge − 1) / sig_token_b⌋` (Länge des
  versiegelten Werts; fkey/fkey-ack/state = 1). Mit `o` = Zahl der anderen aktiven Endpunkte: Fassung
  `sig_burst + sig_burst_peer · o`, Nachwachsen `sig_fill + sig_fill_peer · o` je Minute, gleichmäßig. Ein Abgang (auch
  Wiedereintritt und Übergabe) schreibt jedem verbliebenen Gerät 30 s lang `2 · o + 4` Tokens gut (fkey + fkey-ack an
  alle), nicht stapelbar, höchstens 12 Abgänge je Anruf und Minute. Reicht der Topf nicht → `429` mit `retry_after`
  (1 … 60 s, Kopf `Retry-After`), passt die Anfrage nie (mehr als die Fassung) → `429` ohne `retry_after`. Clients senden
  fkey/state wie bisher nach `retry_after` erneut (2437). Dazu als Sicherheitsnetz höchstens `sig_req_rate` Anfragen je
  Gerät und Minute (ebenfalls `429` mit `retry_after`). Werte in `limits`: `sig_burst` 240, `sig_burst_peer` 8,
  `sig_fill` 240, `sig_fill_peer` 6, `sig_token_b` 4096, `sig_req_rate` 600 (nur Auskunft, ältere Server liefern sie nicht).
  2783: Das Guthaben gibt es nur für einen Abgang, dem **kein Beitritt desselben Geräts in diesem Anruf in den letzten 60 s**
  vorausging (sonst kostet der Schlüsselwechsel normal aus dem Topf). Der Server löscht Raum- und 1:1-Signale nach 10 min
  (auch im laufenden Anruf); wer sie später mit `GET /api/calls/{id}?after=` holt, bekommt sie nicht mehr – ein Gerät ohne
  Lebenszeichen ist dann ohnehin aus dem Anruf (45 s).
- `POST /api/calls` und `POST /api/calls/{id}/answer` nehmen optional `caps: ["reneg","want","bye"]` (Liste kurzer Namen
  `[a-z0-9_]{1,16}`, höchstens 16; Ungültiges fällt weg). Das ist **nur ein Hinweis** für Oberfläche und Server;
  maßgeblich sind die signierten `caps` im Body. Anruf-Objekte (`POST /api/calls`, `GET /api/calls/{id}`,
  `/api/calls/active`) tragen `caps: {"caller": [...], "callee": [...]}`. Lokale Anrufe tragen weiterhin **kein** `v`
  (`v: 2` heißt wie bisher föderiert).

### Fähigkeiten (`caps`) und wann was gesendet wird

| Fähigkeit | Bedeutung | melden, wenn |
|---|---|---|
| `reneg` | versteht `offer`/`answer` während des Gesprächs (Neuverhandlung, ICE-Restart) | der **eigene** Server `features` mit `reneg` liefert |
| `want` | beachtet `state.want` des Gegenübers (Bitrate senken) | immer (2.4-Client) |
| `bye` | versteht `bye` | immer (2.4-Client) |
| `screen2` | sendet und empfängt den Bildschirm als eigene Videospur (Betriebsart B) | der eigene Server `features` mit `reneg` **und** `screen2` liefert und der Client B kann |
| `multi` | Raum: mehrere PeerConnections je Anruf, `join`/`leave`, Teilnehmerliste (E4/E5) | der eigene Server `features` mit `reneg` **und** `multi` liefert und der Client den Raum kann |

- `caps` steht im Body von **jedem** `offer` und `answer` (auch im ersten). Fehlt es (2.1/2.3), gilt `[]`.
- Neuverhandlung und ICE-Restart nur, wenn **beide** Seiten `reneg` melden (eigene caps und die des Gegenübers).
- `state` mit `pip`/`want`/`path` wird **immer** gesendet, auch ohne `reneg` (ältere Clients ignorieren die Felder).
- `bye` nur an eine Gegenstelle mit `bye`. Unbekannte `t`-Typen und unbekannte Felder **ignorieren** (nicht abbrechen).

### Felder im Body

| Feld | Typ | in | Bedeutung |
|---|---|---|---|
| `t` | Text | alle | `offer` · `answer` · `ice` · `state` · `bye`; 2.5: `fkey` · `fkey-ack` (nur mit `horn`, `docs/HORN-E2E.md` §4); **reserviert** (2.6, für 3.0): `dtmf` · `svc-join` (unten, nie senden, still ignorieren) |
| `pc` | Text | alle | Kennung der PeerConnection. **Der Anrufer legt sie fest** (je Zielgerät `min(dev_a, dev_b) + ":" + max(dev_a, dev_b)`, device_ids als Hex), der Angerufene **übernimmt** sie aus dem ersten Angebot. Signale mit fremdem `pc` ignorieren; fehlt `pc` (2.3), gilt die einzige Verbindung |
| `n` | Zahl | offer, answer | laufende Nummer **je Absender** (erstes Angebot des Anrufers `1`, das erste eigene Angebot des Angerufenen ebenfalls `1`). Die Antwort trägt das `n` des Angebots, das sie beantwortet |
| `caps` | Liste | offer, answer | siehe oben |
| `sdp`, `fp`, `media` | | offer, answer | wie bisher; `fp` = sortierte `a=fingerprint`-Zeilen der signierten SDP |
| `restart` | bool | offer | optional, nur Hinweis: Angebot ist ein ICE-Restart |
| `c` | Liste | ice | `RTCIceCandidateInit` (`candidate`, `sdpMid`, `sdpMLineIndex`, **`usernameFragment`**) |
| `mic`, `cam`, `screen` | bool | state | wie bisher |
| `pip` | bool | state | eigenes Fenster im Bild-im-Bild |
| `want` | Objekt | state | `{"video": "large" \| "small" \| "off"}` – wie groß ich das Bild des Gegenübers zeige |
| `path` | Text | state | eigener Weg: `direct` · `relay-udp` · `relay-tcp` (fehlt = unbekannt) |
| `reason` | Text | bye | z. B. `hangup` |

**Reservierte Typen `dtmf` und `svc-join` (2.6, Bugs-DB 2263):** `dtmf` (3.0, Wähltöne im Gespräch) und `svc-join`
(3.0, ein Dienst-Endpunkt wie die Telefon-Brücke meldet sich) sind **reserviert**. Clients bis 3.0 **senden sie nicht**
und **ignorieren sie still** – im Mesh wie im Knoten-Anruf: kein Fehler, keine Anzeige, keine Schlüssel- oder
Zustandsänderung, kein `bye`, die Verbindung bleibt. Das ist ein Fall der Regel „Unbekannte `t`-Typen und unbekannte
Felder ignorieren“ (oben, Fähigkeiten); unbekannte Zusatzfelder in diesen Typen ändern daran nichts. Server reichen sie
unverändert (versiegelt) durch, sie sehen den Typ ohnehin nicht. Die Felder legt 3.0 fest (vorläufig
`dtmf {d, ms}`, `svc-join {svc, label}`); bis dahin darf kein Client sie auswerten. Vektoren für die Tests
„ignoriert“ je Plattform: `tests/call_signal_reserved.json` (Klartext-Body nach dem Entsiegeln, Mesh und Knoten, mit
Kontrollfällen bekannter Typen).

### Abläufe

**Anrufen/Annehmen** wie bisher, zusätzlich `pc`, `n: 1`, `caps` im Body und `caps` im JSON der Anfrage:

```json
{"t":"offer","pc":"2f67…568c:65fb…5b8f","n":1,"caps":["reneg","want","bye"],"media":"video","sdp":"v=0…","fp":["sha-256 4A:AD:…"]}
{"t":"answer","pc":"2f67…568c:65fb…5b8f","n":1,"caps":["reneg","want","bye"],"media":"video","sdp":"v=0…","fp":["sha-256 1C:…"]}
```

**Neuverhandlung („Perfect Negotiation“)**, nur wenn beide `reneg` melden. Höflich (*polite*) ist die Seite mit der
lexikographisch **größeren** device_id.

1. `negotiationneeded` (oder ICE-Restart) → eigenes `n` erhöhen, `offer` mit neuem `n` über `POST /api/calls/{id}/signal`.
2. Eingehendes `offer`: ist `n` ≤ dem zuletzt verarbeiteten `n` dieses Absenders → ignorieren. Kollision = ich erstelle
   gerade ein Angebot oder `signalingState != stable`. Unhöflich + Kollision → Angebot ignorieren. Sonst
   `setRemoteDescription(offer)` (höflich: implizites Rollback), `answer` mit **demselben** `n` senden.
3. Eingehendes `answer`: nur in `have-local-offer` und nur, wenn `n` = mein letztes Angebot; sonst ignorieren.
4. Der DTLS-Fingerabdruck (`fp`) eines neuen offer/answer muss dem des ersten entsprechen – sonst Sicherheitsfehler
   und auflegen (wie bei falscher Signatur).

**ICE-Restart** (Netzwechsel WLAN↔LTE, Verbindung weg), nur mit `reneg` auf beiden Seiten:

- Auslöser: `iceConnectionState` `disconnected` länger als **2,5 s**, sofort bei `failed`, Netzwechsel (iOS
  `NWPathMonitor`, Android `ConnectivityManager.NetworkCallback`, Web `online`/`navigator.connection` `change`).
- `restartIce()` bzw. `createOffer(iceRestart: true)` → `offer` wie oben (optional `restart: true`).
- Höchstens **3 Versuche** je Abbruch (zurückgesetzt, sobald wieder `connected`). Kommt die Verbindung nach `failed`
  nicht innerhalb von **20 s** wieder, Anruf wie bisher mit `end {reason: "failed"}` beenden.
- Ohne `reneg` beim Gegenüber: Verhalten wie 2.3 (bei `failed` auflegen).
- Kandidaten mit einem `usernameFragment`, das nicht zur aktuell gesetzten Remote-SDP (`a=ice-ufrag`) passt, **zurückhalten**,
  bis die passende SDP gesetzt ist; Kandidaten älterer Generationen verwerfen. Neue Kandidaten kommen oft vor der Antwort.

**Bild-im-Bild / Tab im Hintergrund:** Beim Wechsel ins PiP (bzw. App/Tab im Hintergrund mit sichtbarem Video)
`state` mit `pip: true, want: {video: "small"}` senden, beim Verlassen `want: {video: "large"}`. Empfängt ein Gerät
`want.video = "small"`, senkt es seinen **Kamera**-Sender nach der Tabelle unten; `off` = Kamera-Encoding
`active: false`. Bildschirmübertragung bleibt unverändert.

**Auflegen:** an eine Gegenstelle mit `bye` zuerst `{"t":"bye","reason":"hangup"}`, dann wie bisher `POST /end`.

### Bitrate je Weg (`RTCRtpSender.setParameters`)

Weg aus `getStats` alle 2 s: lokaler Kandidat `relay` mit `relayProtocol` `tcp`/`tls` → `relay-tcp`, `relay` sonst →
`relay-udp`; lokaler Nicht-Relay-Kandidat mit `protocol: tcp` (ICE-TCP) → wie `relay-tcp`; entfernter Kandidat `relay`
→ mindestens `relay-udp`; sonst `direct`. Es gilt der **schlechtere** Weg von eigenem und gemeldetem (`state.path`).

| Weg | Kamera | Bildschirm | Mesh je Strom (n ≥ 3, ab E5) | Audio |
|---|---|---|---|---|
| `direct` | `maxBitrate` 1 500 000, ≤ 720p | 2 500 000, `maxFramerate` 15 | 600 000, ≤ 540p | 32 000 |
| `relay-udp` | 1 200 000, ≤ 720p | 1 800 000, 15 fps | 500 000, ≤ 540p | 32 000 |
| `relay-tcp` | 800 000, ≤ 540p | 1 200 000, 8 fps, `degradationPreference: "maintain-resolution"` | 350 000, ≤ 360p, 15 fps | 24 000 |
| `want: small` | `min(…, 300 000)`, `scaleResolutionDownBy` = `max(2, min(3, Höhe/240))` | unverändert | 200 000 | – |

„≤ 720p“ heißt `scaleResolutionDownBy = Quellhöhe / 720` (nur wenn größer, sonst 1). Bildschirm immer
`degradationPreference: "maintain-resolution"`. Opus-FEC (`useinbandfec=1`) bleibt an. Parameter nur bei Änderung setzen.

### Beispiele

```json
{"t":"ice","pc":"2f67…:65fb…","c":[{"candidate":"candidate:1 1 udp 2122260223 192.0.2.10 54321 typ host","sdpMid":"0","sdpMLineIndex":0,"usernameFragment":"oNrl"}]}
{"t":"offer","pc":"2f67…:65fb…","n":2,"restart":true,"caps":["reneg","want","bye"],"media":"video","sdp":"…a=ice-ufrag:Zx9q…","fp":["sha-256 4A:AD:…"]}
{"t":"answer","pc":"2f67…:65fb…","n":2,"caps":["reneg","want","bye"],"media":"video","sdp":"…","fp":["sha-256 1C:…"]}
{"t":"state","pc":"2f67…:65fb…","mic":true,"cam":true,"screen":false,"pip":true,"want":{"video":"small"},"path":"relay-tcp"}
{"t":"bye","pc":"2f67…:65fb…","reason":"hangup"}
```

Tests: `tests/anrufe_v3.py` (Server, Signalfluss, Grenzen), `tests/browser_calls3.js` (Web, gegen den 2.3-Client),
föderiert `tests/foederation_chat.py`.

## Anrufe: Bildschirm v2 (2.4, Etappe E3)

Baut auf saga-call v3 auf (Neuverhandlung oben). Server: nur `features: "screen2"`, keine neuen Endpunkte; der Body
bleibt signiert und für den Server undurchsichtig. Ein Angebot mit drei m-Zeilen (Ton, Kamera, Bildschirm) ist in Chrome
≈ 6–10 KB SDP und passt in `sealed_max` (24 KB). `MIN_APP` ändert sich nicht.

### Zwei Betriebsarten

| | wann | wie |
|---|---|---|
| **B** – eigene Spur | **beide** Seiten melden `reneg` **und** `screen2` in den signierten `caps`, und die erste Aushandlung ist fertig | zusätzlicher Video-Transceiver (bzw. Wiederverwendung, siehe unten) über die Neuverhandlung; die Kamera läuft auf ihrer m-Zeile weiter (gedrosselt) |
| **A** – wie 2.1/2.3 | sonst (2.1/2.3, E0-Clients ohne `screen2`, noch nicht verbunden) | `replaceTrack(screen)` auf dem Kamera-Sender, Kamera pausiert. Kein Angebot, keine neue m-Zeile |

Ein Client, der B nicht kann, meldet `screen2` nicht – er bekommt dann immer A. Empfangen muss **jeder** 2.4-Client mit
`screen2` beides können.

### Sender (Betriebsart B)

1. Bildschirm-Spur mit `contentHint = "detail"` (iOS/Android: entsprechend „Text“/Detail-Encoder-Einstellung).
2. **m-Zeile finden oder anlegen:** gibt es schon einen Video-Transceiver mit Rolle `screen` – eigener aus einem früheren
   Teilen **oder** einer, den das Gegenüber angelegt hat (seine `tracks` nennen diese mid `screen`) – diesen
   wiederverwenden: `sender.replaceTrack(screen)`, `sender.setStreams(bildschirm-stream)`, `direction = "sendrecv"`.
   Sonst `addTransceiver(screen, {direction: "sendrecv", streams: [bildschirm-stream]})`. Es gibt höchstens **eine**
   Bildschirm-m-Zeile je Verbindung (beide Seiten teilen sie, auch gleichzeitig) – das SDP wächst nicht bei jedem Teilen.
3. `negotiationneeded` → `offer` wie bei saga-call v3 (`n` + 1) mit `tracks`/`msid` (unten).
4. **Nach** dem Angebot `state` mit `screen: true`, `screen_mid`, `tracks`, `msid` senden (die mid steht erst nach
   `setLocalDescription` fest). Ergebnis: höchstens 4 Signale je Start (offer, answer, state).
5. **Ende** (Knopf, System-„Teilen beenden“, Spur `ended`): `replaceTrack(null)`, `direction = "recvonly"` (nicht
   `stopped`, nicht entfernen) → Neuverhandlung → teilt das Gegenüber nicht, ist die m-Zeile danach `inactive`.
   Dann `state` mit `screen: false` (ohne `screen_mid`). Beim Auflegen, bei Übergabe auf ein anderes Gerät und bei
   Verlust der PeerConnection endet das Teilen automatisch.
6. Systemton (wo die Plattform ihn liefert, Web: Chromium-Tab/Systemton) wird **in die vorhandene Tonspur gemischt**
   (Mikrofon + Quelle); Stumm schaltet nur das Mikrofon. Keine eigene Ton-m-Zeile. `state.screen_audio: true` als Hinweis.

Betriebsart A sendet `state` mit `screen: true` wie bisher; `screen_mid` ist dann die mid der **Kamera**-m-Zeile (dort läuft
der Bildschirm) – ältere Clients kennen das Feld nicht und zeigen wie bisher die einzige Videospur.

### Neue Felder im Body

| Feld | Typ | in | Bedeutung |
|---|---|---|---|
| `tracks` | Objekt | offer, answer, state | **Rolle jeder eigenen m-Zeile**: `{"<mid>": "mic" \| "cam" \| "screen"}`. Fest je m-Zeile (die Kamera-m-Zeile bleibt `cam`, auch wenn in A gerade der Bildschirm darauf läuft). Nur senden, wer `screen2` meldet. Höchstens 8 Einträge, mid `[A-Za-z0-9_-]{1,16}`, Unbekanntes ignorieren |
| `msid` | Objekt | offer, answer, state | `{"<mid>": "<Stream-ID>"}` = Stream-ID aus `a=msid:<Stream-ID> <Spur-ID>` der SDP. Ton und Kamera teilen einen Stream, der Bildschirm hat einen eigenen. Nur zur Kontrolle/Anzeige; maßgeblich ist die mid |
| `screen_mid` | Text | state | nur bei `screen: true`: mid, auf der **jetzt** der Bildschirm läuft (B: Bildschirm-m-Zeile, A: Kamera-m-Zeile) |
| `screen_audio` | bool | state | nur bei `screen: true`: Ton der Quelle ist in die Tonspur gemischt |

### Empfänger: Kamera und Bildschirm unterscheiden

Die **mid** ist auf beiden Seiten dieselbe (sie gehört zur m-Zeile) und steht am Transceiver (`ontrack`:
`event.transceiver.mid`; iOS `RTCRtpTransceiver.mid`, Android `RtpTransceiver.getMid()`).

1. `tracks` aus jedem offer/answer/state des Gegenübers merken (letzter Stand gilt).
2. `state.screen == true` **und** `screen_mid` vorhanden → die Spur auf dieser mid ist der Bildschirm. Ist es nicht die
   `cam`-mid und meldet `state.cam == true`, ist die Spur der `cam`-mid die Kamera.
3. `state.screen == true` **ohne** `screen_mid` (2.1/2.3/E0-Gegenstelle) → die einzige Videospur ist der Bildschirm.
4. Ohne `tracks` (ältere Gegenstelle): die **erste** Video-m-Zeile ist die Kamera.
5. Anzeige: Bildschirm groß (`object-fit: contain`, nicht beschneiden), Kamera klein; Tippen/„Ansicht tauschen“ tauscht.
   Sichtbare Anzeige „<Name> teilt den Bildschirm“. Neues Teilen beginnt wieder mit dem Bildschirm groß.
6. Eine Spur ohne eintreffende Bilder (`muted`) nicht groß zeigen (z. B. kurz nach dem Angebot).

### Bitrate (wie Tabelle oben)

- Bildschirm-Sender: je Weg `maxBitrate` 2 500 000 / 1 800 000 / 1 200 000, `maxFramerate` 15 / 15 / 8,
  `scaleResolutionDownBy` 1, immer `degradationPreference: "maintain-resolution"`. `want: small` ändert nichts.
  Aufnahme höchstens 1080p (lange Kante 1920) und 15 fps.
- **Kamera während des Teilens (nur B):** `maxBitrate` = min(Regel, 300 000), `scaleResolutionDownBy` ≥ Quellhöhe/360;
  über `relay-tcp` Kamera-Encoding `active: false` (Hinweis „Kamera pausiert (langsame Verbindung)“ beim Teilenden).
  Summe je Richtung über TCP ≤ 1,6 Mbit/s. Nach dem Ende gelten wieder die normalen Kamera-Regeln.
- Betriebsart A: der Kamera-Sender bekommt solange die Bildschirm-Regeln.

### Datenschutz (alle Plattformen)

- Vor dem **ersten** Teilen ein Hinweis: alles in der Auswahl ist sichtbar, auch Benachrichtigungen, Passwörter und andere
  Fenster/Chats; nichts wird aufgezeichnet oder auf dem Server gespeichert. Kästchen „Nicht mehr anzeigen“ (je Gerät).
- Während des Teilens dauerhaft sichtbar: „Du teilst deinen Bildschirm“ mit „Beenden“ (Web: rote Leiste; Apps: Leiste
  bzw. Systemanzeige). Keine Aufnahme, keine Fernsteuerung; Medien nur DTLS-SRTP zwischen den Geräten.

### Beispiele

Anrufer (Kamera mid `1`) teilt, Neuverhandlung n = 3; der Angerufene antwortet, dann Zustand:

```json
{"t":"offer","pc":"2f67…:65fb…","n":3,"caps":["reneg","want","bye","screen2"],"media":"video","sdp":"…m=video 9 UDP/TLS/RTP/SAVPF 96 …\r\na=mid:2\r\na=sendrecv\r\na=msid:ec27dfd5… 9b1f…","fp":["sha-256 4A:AD:…"],
 "tracks":{"0":"mic","1":"cam","2":"screen"},"msid":{"0":"9b3c97c5…","1":"9b3c97c5…","2":"ec27dfd5…"}}
{"t":"answer","pc":"2f67…:65fb…","n":3,"caps":["reneg","want","bye","screen2"],"media":"video","sdp":"…a=mid:2\r\na=recvonly…","fp":["sha-256 1C:…"],
 "tracks":{"0":"mic","1":"cam","2":"screen"},"msid":{"0":"452e5d05…","1":"452e5d05…"}}
{"t":"state","pc":"2f67…:65fb…","mic":true,"cam":true,"screen":true,"screen_mid":"2","screen_audio":true,"pip":false,
 "want":{"video":"large"},"path":"direct","tracks":{"0":"mic","1":"cam","2":"screen"},"msid":{"0":"9b3c97c5…","1":"9b3c97c5…","2":"ec27dfd5…"}}
```

Ende (Richtung `recvonly`, n = 4, danach ist die m-Zeile `inactive`):

```json
{"t":"offer","pc":"2f67…:65fb…","n":4,"caps":["reneg","want","bye","screen2"],"media":"video","sdp":"…a=mid:2\r\na=recvonly…","fp":["sha-256 4A:AD:…"],"tracks":{"0":"mic","1":"cam","2":"screen"},"msid":{"0":"9b3c97c5…","1":"9b3c97c5…"}}
{"t":"state","pc":"2f67…:65fb…","mic":true,"cam":true,"screen":false,"pip":false,"want":{"video":"large"},"path":"direct","tracks":{"0":"mic","1":"cam","2":"screen"},"msid":{"0":"9b3c97c5…","1":"9b3c97c5…"}}
```

Betriebsart A (Gegenüber ohne `screen2`) – kein Angebot, nur der Zustand:

```json
{"t":"state","pc":"2f67…:65fb…","mic":true,"cam":false,"screen":true,"screen_mid":"1","pip":false,"want":{"video":"large"},"tracks":{"0":"mic","1":"cam"},"msid":{"0":"9b3c97c5…","1":"9b3c97c5…"}}
```

Tests: `tests/browser_screen2.js` (Web: B zwischen 2.4-Clients, A gegen E0- und 2.3-Client, Messung),
`tests/anrufe_v3.py` (Server reicht großes Angebot und die neuen Felder unverändert weiter).

## Anrufe: Mehrgeräte und Gruppen (2.4, Etappen E4/E5)

Verbindlicher Vertrag für iOS/iPadOS/macOS, Android und Web (`static/calls.js`). Ein Anruf ist ein **Raum** mit
Endpunkten je **Gerät**; ein 1:1-Anruf ist der Raum mit zwei Endpunkten und läuft genau wie bisher. Dazu kommen weitere
eigene Geräte (Begleitgerät, Übernahme) und Gruppenanrufe in Gruppen-, freien und Seiten-Chats. Medien laufen als
**Mesh**: je Gerätepaar eine PeerConnection (`pc` = sortiertes Paar der device_ids), DTLS-SRTP je Paar, Fingerabdrücke in
der signierten SDP – E2E wie bisher, der Server sieht keine SDP. Signatur und Versiegelung bleiben `saga-call/v1` bzw.
`saga-call/v2` (föderiert). Bestehende Endpunkte brechen nicht; `MIN_APP` ändert sich nicht.

### Voraussetzungen und Fähigkeiten

- Server: `GET /api/calls/config` → `features` enthält `multi` und `group`; `limits.endpoints_video` (4),
  `limits.endpoints_audio` (6), `ring_silent` (8), `handover_s` (15). Fehlt `multi`, gibt es keine Raumfunktionen.
- Gerät: `multi` in den signierten `caps` (offer/answer) und als Hinweis in den JSON-Anfragen. Nur melden, wenn der eigene
  Server `reneg` **und** `multi` liefert.
- **Fähigkeiten melden:** `PUT /api/calls/caps` `{"device": "<id>", "caps": ["reneg","want","bye","screen2","multi"]}` →
  `{"ok": true}` – beim Start bzw. sobald die Chat-Schlüssel bereit sind (und nach einem Update). Zu Gruppenanrufen
  eingeladen wird nur, wer ein Gerät mit `multi` hat; die anderen sehen nur den Chat-Eintrag („braucht Saga 2.4“).
  2.5: `horn_ring` = klingelt bei Anrufen über Knoten und lässt den Browser beitreten (Linux-App; „1:1 über Knoten“).
- Beitreten geht nur, wenn **alle** Endpunkte `multi` melden (eine 2.1/2.3/E0-Gegenstelle bleibt 1:1) und – föderiert –
  alle beteiligten Server `calls3` melden. Sonst `409` mit `join_block: "old"`.
- Grenze: Endpunkte = Geräte, eigene Zusatzgeräte zählen mit. Video 4, nur Ton 6 → `409` mit `join_block: "full"`.

### Anruf-Objekt (neu)

`POST /api/calls`, `GET /api/calls/{id}`, `GET /api/calls/active`, `POST …/join` liefern zusätzlich:

```json
{"id":"…","kind":"dm","media":"video","state":"active","limit":4,"joinable":true,"join_block":null,
 "mine":["5cbb…"],"rv":1792458591.204,
 "legs":[{"who":"anna","name":"Anna","device":"0e32…","dev_name":"iPhone","role":"member","state":"active",
          "caps":["reneg","want","bye","screen2","multi"],"joined":1792458574.1,"me":false},
         {"who":"bert","name":"Bert","device":"5cbb…","dev_name":"MacBook","role":"companion","state":"active",
          "caps":["…"],"joined":1792458590.7,"me":true}]}
```

- `kind`: `dm` | `group`. `legs`: aktive Endpunkte in Beitrittsreihenfolge; föderiert zusätzlich `handle` (bei fremden
  Personen auch `host`). `role`: `member` · `companion` (Begleitgerät) · `handover` (übernimmt, mit `replaces`).
- `mine`: eigene Geräte im Anruf. `joinable`/`join_block`: kann ein (weiteres) Gerät beitreten – `old` (jemand braucht
  Saga 2.4), `full`, `ended`, `none` (1:1 noch nicht angenommen).
- `rv`: Stand der Teilnehmerliste (Zahl, streng steigend; auch in `call.roster`). Eine Liste (`legs`) aus Antwort oder
  Ereignis nur übernehmen, wenn ihr `rv` nicht kleiner ist als das der zuletzt übernommenen – Antworten und Ereignisse
  können sich überholen. Fehlt `rv` (ältere 2.4-Testserver), wie bisher immer übernehmen.
- Gruppe: `role: "member"`, `from` (wer begonnen hat), `invite` (eigene Einladung: `ringing` · `declined` · `joined` ·
  `old` · `missed` · `removed`), `old` (Personen ohne 2.4-Gerät, `[{who, name}]`), `members` (Mitglieder des Chats) und `silent`
  (mehr als `ring_silent` Mitglieder) wie in `call.invite` – auch ein aus `GET /api/calls/active` nachgeholtes Klingeln
  ist bei `silent: true` still (nur „Anruf läuft – beitreten“). 2.5 (L7): `invite` ist nur `ringing`, solange die
  Klingeldauer ab `invite_since` läuft, danach `missed`; `invite_since`, `silent` pro Einladung, `invites`/`invites_more`
  – siehe „Anrufe: Erneut klingeln und Nicht dabei“.
- `GET /api/chats/{id}` → `chat.call`: `{"group": true|false, "group_block": "<Hinweis>"|null, "running": {id, media, kind,
  state, n, joinable, join_block, mine}|null}`. Den Gruppenanruf-Knopf nur zeigen, wenn `group` true ist (föderiert: alle
  Server melden `calls3`).

### Endpunkte (neu bzw. erweitert)

| Endpunkt | Body | Antwort / Fehler |
|---|---|---|
| `POST /api/calls` (Gruppen-, freier, Seiten-Chat) | `{id, chat_id, media, device, caps}` – **ohne** `signals` | `{ok, call}` (`kind: group`, `state: ringing`, nur der eigene Endpunkt). `409 {running}` = läuft schon → beitreten; `409` ohne `multi` bzw. Server ohne `calls3` |
| `POST /api/calls/{id}/join` | `{device, role, replaces?, caps, signals: {geraet: versiegeltes offer}}` | `{ok, call}`. `409 {join_block, error, legs?, limit?}`; `409 {legs}` ohne `join_block` = Liste veraltet → neu anbieten; `403` fremdes Gerät; `429 {error, retry_after}` (Kopf `Retry-After`: je Gerät höchstens 6 Beitritte je Minute und je Konto höchstens 30 (3628), `role: handover` 20 je Konto) |
| `POST /api/calls/{id}/leave` | `{device, reason?: "hangup"\|"handover", by?, gen?}` | `{ok}`; nur eigene Geräte (auch ein anderes eigenes). 2.5: mit `by`/`gen` bedingt → `{ok, stale}` (Abschnitt „Geräte-Übergabe hin und her“) |
| `POST /api/calls/{id}/invite` | `{uids: [benutzername \| Prinzipal \| Handle]}` | `{ok, n}` – Gruppe: Mitglieder erneut klingeln lassen. 2.5 (L7): zusätzlich `invites`, `invites_more`, `rv`, `now`; `403 {error, removed: true}` (entfernte Person, nicht Gastgeber); `409 {error, full: true, seats}` (voll, Bugs-DB 2154); `429` – siehe „Anrufe: Erneut klingeln und Nicht dabei“ |
| `POST /api/calls/{id}/add` | `{uids, confirm_page?, role?}` | 2.5 (L8, Feature `call_add`): Mitglieder klingeln, andere werden Chat-Mitglied und klingeln – siehe „Anrufe: Personen hinzufügen“ |
| `POST /api/calls/{id}/end` | wie bisher, **mit `device`** | Gruppe bzw. Begleitgerät: nur dieses Gerät verlässt (`{ok, left: [...]}`); Hauptgerät im 1:1: Ende für alle |
| `POST /api/calls/{id}/decline` | wie bisher | Gruppe: nur die eigene Einladung (alle eigenen Geräte hören auf zu klingeln) |
| `POST /api/calls/{id}/alive` | `{device}` | zusätzlich `leg: "left"` = dieses Gerät ist nicht mehr im Anruf (z. B. übernommen) → Anruf hier beenden |
| `POST /api/calls/{id}/signal` | wie bisher | Ziele = alle anderen aktiven Endpunkte (`legs`); föderiert sternförmig über den führenden Server. 2.5: Ziele, die gerade kein aktiver Endpunkt (mehr) sind, fallen einzeln weg → `{ok, n, dropped: [geraet]}` (Liste neu holen); 400 nur bei Formfehlern bzw. ohne ein einziges gültiges Ziel. 2.6 (Bugs-DB 2434): im Raum höchstens so viele Ziele je Anfrage wie die größte Anruf-Obergrenze über Knoten (Obergrenze ab Werk, derzeit 100 – nicht die vom Admin gesenkten Werte in `limits.horn`), auch im Mesh – mehr → 400; 1:1 ohne Raum (v1/v2) und klingelnder 1:1-Raum (v3) weiter höchstens 10 (Geräte einer Person) |

`join`: `signals` muss je ein Angebot an **jedes Gerät anderer Personen** enthalten (eigene Geräte optional, empfohlen).
Ein zweites eigenes Gerät mit `role: "member"` wird zum `companion`. `handover` braucht `replaces` = eigenes Gerät im
Anruf. Ein Gruppenanruf wird `active`, sobald zwei Personen dabei sind, und läuft, solange mindestens zwei Personen dabei
sind; dem niemand beitritt, endet er nach `ring_s` (verpasst).

### Live-Ereignisse und Mitteilungen

- `call.roster` `{call_id, chat_id, kind, media, state, limit, legs, joinable, join_block, rv, answered, now}` an alle Konten des Anrufs
  (1:1 beide Personen mit **allen** Geräten, Gruppe alle Mitglieder). `legs[].me` ist hier immer `false` – eigene
  Endpunkte über `who` erkennen. `answered` (Beginn des Gesprächs, `null` solange es klingelt) und `now` (Server-Uhr):
  die Anrufdauer läuft bei allen ab `answered`, umgerechnet mit `now` – nicht ab dem eigenen Verbinden.
- `call.invite` `{call_id, chat_id, kind: "group", media, from: {username, name, avatar, handle?, chat}, from_device,
  ring_s, silent, members}` – Gruppenanruf klingelt. `silent: true` (mehr als `ring_silent` Mitglieder): nicht klingeln,
  nur „Anruf läuft – beitreten“ anzeigen.
- `call.state` zusätzlich: `kind: "group"`; `state: "declined"` (eigene Einladung auf einem anderen Gerät abgelehnt);
  `moved: "caller"|"callee"` mit `device` (Übernahme im 1:1). Gruppe `active` heißt nur „zwei sind dabei“ – nicht
  aufhören zu klingeln. Aufhören, wenn `call.roster` ein **eigenes** Gerät zeigt.
- Push: Art `call.group` (`call`, `chat`, `media`, `caller`, `group: true`, bei 1:1 über Knoten `dm: true`, kurze
  Lebensdauer); iOS/macOS: wie `call` über Apple-VoIP (Abo `apns-voip`, Body `kind`, `title`, `body`, `url`, `call`,
  `chat`, `media`, `caller`, `group`, `dm`) – jede VoIP-Mitteilung ist ein klingelnder Anruf für CallKit; das normale
  APNs-Abo desselben Geräts bekommt ihn dann nicht. Ältere Apps zeigen sie als normale Mitteilung.
- Chat-Eintrag `kind: "call"`: Gruppe mit `group: true` und `n` (Zahl der Personen, die dabei waren); `status`
  `ended` bzw. `missed`. 1:1 seit 2.6 ggf. `hold` (nur für die angerufene Person, Abschnitt „Anrufe und eigener Status“).

### Body (E2E, ergänzt saga-call v3)

| Feld | in | Bedeutung |
|---|---|---|
| `pc` | alle | `min(dev_a, dev_b) + ":" + max(dev_a, dev_b)`; der **Hinzukommende** legt sie in seinem Angebot fest |
| `state.ready` + `replaces` | state | Übernahme fertig: das neue Gerät schickt `{"t":"state","ready":true,"replaces":"<altes Gerät>",…}` an das alte |
| `bye.reason` | bye | `hangup` · `handover` |

### Abläufe

**Beitreten (alle Fälle):** `GET /api/calls/{id}?device=` (Liste) → je anderem Endpunkt eine PeerConnection, `offer` mit
`n: 1`, `pc`, `caps` → alle in **einem** `POST …/join`. Antworten und ICE kommen über `call.signal` (bzw. `GET …?after=`).
Ein `409` mit `legs` (ohne `join_block`) heißt: Liste neu, einmal neu anbieten.

**Angebot eines unbekannten Geräts (die anderen):** gehört das Gerät laut `legs` zum Anruf und steht es in der **signierten
Geräteliste** seiner Person (Geräte-Zertifikat vom Identitätsschlüssel, TOFU wie im Chat; föderiert über die geprüften
v2-Schlüssel)? Dann **ohne Klingeln** annehmen und „<Name> (<Gerät>) ist hinzugekommen“ zeigen; sonst ablehnen (Hinweis
„Unbekanntes Gerät von <Name> abgelehnt“). Jeden Endpunkt mit Personen- und Gerätenamen anzeigen.

**Begleitgerät („Hinzufügen“, E4):** `join` mit `role: "companion"`. Standard: Mikrofon **aus**, Wiedergabe **stumm**
(Echo-Schutz), Kamera aus – nicht nach Mikrofon fragen, solange es aus ist. Typisch: Bildschirm vom Laptop teilen, Ton
bleibt am Handy. Knöpfe: Mikrofon, Kamera, Ton an/aus, Bildschirm, **„Hierher übernehmen“** (eigener Knopf).

**Übernahme („Hierher übernehmen“):** aus der Leiste ohne Beitritt: `join` mit `role: "handover"`, `replaces` = eigenes
Hauptgerät (`legs`: eigenes Gerät mit `role != companion`); als Begleitgerät: kein neuer `join`.
1. Mikrofon und Wiedergabe zunächst aus. Sobald alle Verbindungen zu **anderen Personen** `connected` sind: Mikrofon und
   Ton an, dann `state` mit `ready: true, replaces: <altes Gerät>` an das alte Gerät.
2. Das alte Gerät schaltet sofort Mikrofon und Ton aus (Überlappung ≤ 300 ms), schickt `bye` (`reason: "handover"`) an
   die anderen, dann `POST …/leave {device, reason: "handover"}`, und zeigt „Anruf auf <Gerät> übernommen“. CallKit/
   ConnectionService: „anderswo angenommen“; auf dem neuen Gerät als laufend melden.
3. Klappt es nicht innerhalb von `handover_s` (15 s): das neue Gerät verlässt den Anruf mit Hinweis; das alte bleibt.
4. Der Server macht das neue Gerät zum Hauptgerät (`caller_device`/`callee_device` bzw. `role: member`).

**Leiste „Anruf läuft“ auf anderen eigenen Geräten:** aus `GET /api/calls/active` (nach `call.roster`/`call.state` neu
holen): eigenes Gerät im Anruf, dieses nicht → „Anruf läuft auf <dev_name>“ mit **Hinzufügen** und **Hierher
übernehmen**; Gruppenanruf im Chat ohne eigenes Gerät → „Gruppenanruf läuft · n Geräte“ mit **Beitreten**. Bei
`joinable: false` stattdessen der Hinweis (`old` → „braucht Saga 2.4“, `full` → „Der Anruf ist voll“).

**Gruppenanruf (E5):** `POST /api/calls` ohne `signals` → allein im Anruf („Klingelt bei den anderen …“). Die anderen
bekommen `call.invite` (+ Push) und treten mit `join` (`role: "member"`) bei; ablehnen mit `decline`. Verlassen mit
`end {device}` bzw. `leave`. Ein Gerät, das `bye` bekommt bzw. in `call.roster` fehlt, wird getrennt; der Anruf endet für
mich erst mit `call.state ended` bzw. `alive` → `ended`/`leg: "left"`.

**Ansicht und Bitrate:** ab drei Endpunkten Mesh-Werte je Strom (Tabelle „Bitrate je Weg“: 600/500/350 kbit/s, ≤ 540p bzw.
360p15). Kacheln je Verbindung, Sprecher hervorheben (Pegel der empfangenen Tonspur, z. B. `getSynchronizationSources()`
bzw. `audioLevel`). Ein 1:1 mit stillem Begleitgerät (ohne Ton, Kamera, Bildschirm) bleibt Einzelansicht. Ton eigener
Geräte nie abspielen. **Eigene Geräte (2.5, §4.2):** ein anderes eigenes Gerät erscheint nie als Personen- oder
Kamerakachel (das eigene Hauptgerät auf dem Begleitgerät ebenso wenig); **teilt** es den Bildschirm, kommt dieser als
Bildschirmkachel mit Gerätename (Auto → Präsentation) – in beiden Richtungen (Begleitgerät → Hauptgerät und Hauptgerät →
Begleitgerät), im Mesh wie über den Knoten (im Mesh dafür auch die eigenen Geräte verbinden, vgl. `join` → `signals`).
Den Bildschirm des eigenen Geräts zeigt man nie. Gemeinsame Testvektoren:
`tests/meeting_vectors.json` (Fälle „§4.2 …“). Bildschirm teilen gilt für alle Verbindungen (je Verbindung Betriebsart A/B nach deren `caps`;
eine später hinzukommende Verbindung bekommt den laufenden Bildschirm).
**Sprechring (2.6, Bugs-DB 2125):** den grünen Ring um Bild/Profilbild nur zeigen, wenn mindestens **drei verschiedene
Personen** im Anruf sind (Person = `who`, ohne `who` das Gerät; eigene Geräte sind eine Person, Begleitgeräte mit
`role: companion` zählen nie als weitere Person) – gleich für Mesh, 1:1 über den Knoten und Gruppen. Sprecher-Erkennung,
Bühne, Symbol und Markierung in der Teilnehmerliste bleiben. Vektoren: `tests/meeting_vectors.json` → `speakRing`.
**Eigener Sprechring (2.6, Bugs-DB 2472):** die eigene Kachel bekommt den Ring nach derselben Regel auf allen Plattformen
und Wegen (Mesh und Knoten): eigener Pegel (`media-source` des Ton-Senders, `audioLevel`) über 0,03 → an, 600 ms Nachlauf,
Mikrofon aus → sofort aus, ein Messwert älter als 1,5 s zählt nicht. Den eigenen Pegel nur messen, solange das eigene Bild
eine Kachel ist (nicht schwebend), im Takt der Pegelmessung (Web 330 ms, Apps 500 ms); die eigene Stimme geht nicht in
die Sprecher-Hysterese (Bühne). Sichtbar wie alle Ringe erst ab drei Personen. Vektoren: `tests/meeting_vectors.json` →
`selfRing`.

### Beispiele

```json
PUT /api/calls/caps        {"device":"5cbb…","caps":["reneg","want","bye","screen2","multi"]}
POST /api/calls            {"id":"7927…","chat_id":12,"media":"video","device":"0e32…","caps":["reneg","want","bye","screen2","multi"]}
POST /api/calls/7927…/join {"device":"a130…","role":"companion","caps":["reneg","want","bye","screen2","multi"],
                            "signals":{"0e32…":"<versiegelt>","5cbb…":"<versiegelt>"}}
→ 409 {"error":"Der Anruf ist voll (höchstens 4 Geräte).","join_block":"full","limit":4,"legs":[…]}
{"t":"offer","pc":"5cbb…:a130…","n":1,"caps":["reneg","want","bye","screen2","multi"],"media":"video","sdp":"…","fp":["sha-256 4A:…"]}
{"t":"state","pc":"0e32…:a130…","ready":true,"replaces":"0e32…","mic":true,"cam":false,"screen":false}
{"t":"bye","pc":"0e32…:5cbb…","reason":"handover"}
```

### Sicherheit

Ein Server könnte ein fremdes Gerät einschleusen (Geister-Gerät): Clients nehmen nur Geräte an, die in der signierten
Geräteliste der Person stehen, und zeigen jeden Endpunkt mit Namen. Lässt der Server jemanden weg, ist das nur DoS.
Ein Begleitgerät ist für alle sichtbar. Dauerhafte Schlüssel gibt es im Mesh nicht (DTLS je Sitzung).

Tests: `tests/anrufe_raum.py` (Server), `tests/browser_raum.js` (Web: 1:1 + Begleitgerät + Übernahme, 4er-Mesh,
Bildschirm in der Gruppe, 2.3-Client), föderiert `tests/foederation_anrufe_raum.py` (drei Server, auch `FED_B_23=1`) und
`BJS=1 python3 tests/foederation_anrufe_raum.py` (Browser über drei Server, `tests/browser_fed_raum.js`).

### Ausblick 2.5: SFU mit Frame-E2E (Spike D3, nur Bewertung)

Zeitlich begrenzter Spike (20.10.2026), **in 2.4 wird nichts umgestellt**. Geprüft im Web (headless Chromium 141, Loopback
zweier PeerConnections, Kamera-/Mikrofon-Attrappe 720p, 8 s): `RTCRtpScriptTransform` mit einem Worker, AES-GCM-128 je
Frame (WebCrypto), Kopf unverschlüsselt (VP8: 10 Byte Schlüsselbild / 3 Byte sonst, Opus: 1 Byte, als AAD), Trailer
`IV (12) + Schlüssel-ID (1)` wie bei LiveKit/Jitsi.

| Messung | ohne Frame-E2E | mit Frame-E2E |
|---|---|---|
| Video-Frames dekodiert | 156 | 156 (0 Entschlüsselungsfehler) |
| Zeit je Frame im Worker | – | 0,07 ms verschlüsseln, 0,05 ms entschlüsseln |
| Zusatz je Frame | – | 29 Byte (12 IV + 1 ID + 16 Tag) |

Bewertung für 2.5:
- **Web: machbar** (`RTCRtpScriptTransform` in Chromium, Safari ≥ 15.4, Firefox ≥ 117; Rückfall
  `createEncodedStreams` für ältere Chromium). CPU ist vernachlässigbar.
- **CSP:** Saga erlaubt `worker-src 'self'` – der Transform-Worker muss eine **statische Datei** sein (z. B.
  `static/frame-e2e.js`), Blob-Worker werden abgewiesen. Keine CSP-Lockerung nötig.
- **Ton:** 29 Byte je Opus-Paket (50/s) sind ≈ 11,6 kbit/s – bei 24–32 kbit/s Ton zu viel. Für 2.5 kürzerer Trailer
  (Zähler mit variabler Länge wie SFrame RFC 9605, IV aus Schlüssel-Salz + Zähler) oder 40/60 ms Opus-Rahmen. Video
  (+≈ 7 kbit/s bei 30 fps) ist unkritisch.
- **Apps:** brauchen den Bibliothekswechsel auf `webrtc-sdk` (`RTCFrameCryptor`/`FrameCryptor`, AES-GCM, gleiches
  Trailer-Format); im Spike nicht gemessen (D3: erst in 2.5, eigener Interop-Test Web ↔ iOS ↔ Android vor dem Umstieg).
- Ein striktes RFC-9605-SFrame bieten die nativen Bibliotheken nicht – Empfehlung bleibt das LiveKit-kompatible Format.
- Schlüssel: je sendendem Gerät, als `fkey`-Signal versiegelt verteilt (Abschnitt „saga-call v3“: Typ reserviert); neuer
  Schlüssel bei jedem Verlassen, HKDF-Ratsche bei jedem Beitritt.
- **Umgesetzt in 2.5 (P4):** `docs/HORN-E2E.md` (`saga-horn/v1`). Abweichend vom Spike ist der Trailer 14 Byte
  (IV ‖ IV-Länge `0x0C` ‖ kid, wie FrameCryptor), Zusatz also 30 Byte je Rahmen; die Ratsche ist Saga-eigen.
## Anrufe: Erneut klingeln und „Nicht dabei“ (2.5, L7)

Nur **Gruppenanrufe** (`kind: "group"` ohne `dm: true` – nicht 1:1, auch nicht 1:1 über Knoten). Jedes Mitglied sieht
in der Teilnehmerliste einen Abschnitt **„Nicht dabei“**: Chat-Mitglieder ohne aktives Gerät im Anruf, mit Zustand und
Knopf **„Erneut klingeln“** (`none`: „Klingeln“). Keine neue Fähigkeit/kein `MIN_APP`: Felder und Ereignis sind
zusätzlich; fehlt `invites` (älterer Server), den Abschnitt nicht zeigen. Keine Migration.

### Anruf-Objekt (Gruppe, zusätzlich)

In jeder Antwort mit Anruf-Objekt (`GET /api/calls/{id}`, `GET /api/calls/active`, `POST /api/calls`, `join`, `promote` …):

| Feld | Typ | Bedeutung |
|---|---|---|
| `invites` | Liste, höchstens 50 | Mitglieder des Chats **ohne aktives Gerät im Anruf**, ohne mich selbst, ohne Mitglieder mit offener Nachrichtenanfrage. Leer = alle sind dabei |
| `invites_more` | Zahl | so viele weitere Einträge fehlen in der Liste („und {n} weitere“) |
| `invite` | Text/null | eigene Einladung wie bisher – **neu:** `ringing` nur innerhalb der Klingeldauer, danach `missed` |
| `invite_since` | Zahl/null | Beginn des (letzten) Klingelns der eigenen Einladung (Server-Uhr, Sekunden), nur wenn sie in der Tabelle klingelt |
| `silent` | bool | jetzt je Person: `false`, wenn ich gezielt per `/invite` geklingelt wurde – auch in großen Chats |

Eintrag in `invites`:

| Feld | Bedeutung |
|---|---|
| `who` | Kennung zum Klingeln (`uids` von `/invite`): lokaler Benutzername, in Chats der Stufe 3 der **Handle** (`~x@host`), bei Personen anderer Server der Prinzipal `@~x@host` – wie `legs[].who` |
| `name` | Anzeigename (nie der Anmeldename), wie in der Mitgliederliste |
| `avatar` | Profilbild-Adresse wie in der Mitgliederliste (`/api/avatar/…`), fehlt = Initiale |
| `handle`, `host` | wie in `legs`/`old`: föderiert bzw. Stufe 3; bei fremden Personen immer `host` |
| `state` | siehe unten |
| `since` | Server-Uhr (Sekunden): seit wann der Zustand gilt; `ringing`: Beginn des Klingelns; `missed`: Beginn + `ring_s`; `none`: `null` |

Zustände (`state`) und was der Client zeigt (Reihenfolge der Liste = Reihenfolge dieser Tabelle, darin nach Name):

| `state` | Text (de) | Knopf |
|---|---|---|
| `ringing` | „klingelt …“ (dezenter Punkt) | keiner (läuft schon) |
| `declined` | „hat abgelehnt“ | „Erneut klingeln“ |
| `missed` | „nicht angenommen“ – Klingeldauer vorbei (auch während der Anruf weiterläuft) | „Erneut klingeln“ |
| `left` | „hat den Anruf verlassen“ – war dabei (auch: Verbindung verloren) | „Erneut klingeln“ |
| `none` | „noch nicht eingeladen“ – nie geklingelt (großer Chat: Start nur still; später hinzugekommen) | „Klingeln“ |
| `removed` | „entfernt“ (Gastgeber hat die Person entfernt) | „Erneut klingeln“ **nur beim Gastgeber** (`host: true`), sonst keiner |
| `old` | „App zu alt“ – kein Gerät, das diesen Anruf kann | deaktiviert, Erklärung „App zu alt – braucht eine neuere Saga-Version“ |

Unbekannte Zustände wie `none` behandeln. **„Alle erneut klingeln“** oben im Abschnitt, wenn mehr als eine Person
`missed`, `declined` oder `none` hat: ein `/invite` mit genau diesen `who` (nur die angezeigten, höchstens 50).

**Klingeldauer im Client:** `ringing` gilt bis `since + ring_s` (Server-Uhr; Abstand zur Geräte-Uhr über `now` aus dem
Anruf-Objekt bzw. Ereignis). Danach selbst auf `missed` umstellen – das Ereignis vom Server kann ausbleiben (z. B. nach
einem Neustart). Für das **eigene** Klingeln das Alter ab `invite_since` rechnen (nicht ab `created`): sonst klingelt ein
erneutes Klingeln später im Anruf nicht (iOS `ringGroup`/`ringPoll`, Web `pending()`).

### `POST /api/calls/{id}/invite`

Body `{uids: [who, …]}` (bis `members_max`). Jedes Mitglied des Chats darf klingeln lassen (wie bisher, Frage E5 offen).

- **Entfernte Personen** (`removed`) darf nur der Gastgeber (`call.host`, wer den Anruf begonnen hat) erneut klingeln
  lassen. Ist eine darunter und ich bin nicht Gastgeber: `403 {"error": "Nur wer den Anruf begonnen hat, kann entfernte
  Personen erneut klingeln lassen.", "removed": true}` – es klingelt **niemand** aus dieser Anfrage.
- **Voll** (2.5, Bugs-DB 2154): sind alle Plätze belegt (`seats.left` 0 – jedes Gerät zählt, auch ein Begleitgerät zum
  Teilen; dieselbe Zählung wie `join_block: "full"` beim Beitreten) und ist unter `uids` jemand, der noch nicht dabei ist:
  `409 {"error": "Der Anruf ist voll – alle 4 Plätze sind belegt (jedes Gerät zählt, auch ein zweites zum Teilen). Erst
  wenn jemand auflegt, kann noch jemand dazukommen.", "full": true, "seats": {used, limit, left, topo}}` wie bei `/add` –
  es klingelt **niemand** (sonst nähme jemand an und könnte nicht beitreten). Der Text ist übersetzt (`Accept-Language`);
  Apps zeigen `error` wie bei `403`. „Hierher übernehmen“ (`/join` mit `role: "handover"`) bleibt bei vollem Anruf erlaubt.
- Rate wie bisher: 6 Aufrufe je Minute und Konto (egal wie viele `uids`), sonst `429 {error}` → „Gerade zu oft
  geklingelt – bitte etwa eine Minute warten.“ Ein `403`/`409` zählt nicht.
- Wer schon dabei ist, kein Mitglied ist oder eine offene Nachrichtenanfrage hat, wird übersprungen (zählt nicht in `n`).
  Ohne passendes Gerät: Zustand `old` (kein Klingeln).
- Gezieltes Klingeln ist **laut**, auch in großen Chats: `call.invite` mit `silent: false` + Push `call.group`.
- Mitglieder anderer Server: Zustand sofort `ringing` (Auftrag an deren Server geht nach der Antwort raus);
  Ablehnen/Annehmen dort meldet der andere Server wie bisher (Ablehnen dort bleibt hier `ringing` bis zum Ablauf → `missed`).
- Antwort `200`:

```json
{"ok": true, "n": 1, "rv": 1794677400.123, "now": 1794677400.125, "invites_more": 0,
 "invites": [{"who": "cora", "name": "Cora Beispiel", "avatar": "/api/avatar/…", "state": "ringing", "since": 1794677400.12},
             {"who": "@~abcdefghijklmnop@peer.example", "name": "Person auf peer.example (mnop)", "host": "peer.example",
              "handle": "~abcdefghijklmnop@peer.example", "state": "missed", "since": 1794677350.0},
             {"who": "dora", "name": "Dora Alt", "state": "old", "since": 1794677300.0}]}
```

**Client-Ablauf:** Klick → Zeile sofort „klingelt …“ (vorläufig, ohne Knopf) → Antwort: `invites` übernehmen (mit `rv`
wie unten) → Fehler: vorläufigen Zustand zurücknehmen, Hinweis (403 Text des Servers, 429 s. o.). Fokus bleibt auf dem
Knopf bzw. auf der Überschrift „Nicht dabei“, wenn der Knopf verschwindet. Knöpfe mit `aria-label`
„{Name} erneut klingeln lassen“ / „{Name} klingeln lassen“.

### Ereignis `call.invites`

```json
{"call_id": "…32 hex…", "chat_id": 42, "rv": 1794677412.481, "now": 1794677412.479, "ring_s": 45, "invites_more": 0,
 "invites": [{"who": "cora", "name": "Cora Beispiel", "state": "declined", "since": 1794677412.4}]}
```

- Geht an alle Konten **dieses Servers mit einem aktiven Gerät im Anruf** (wer nicht dabei ist, liest das Anruf-Objekt).
  Inhalt wie `invites` im Anruf-Objekt (Empfänger stehen nie selbst in der Liste).
- Gesendet nach: Klingeln (`/invite`, auch über andere Server), Ablehnen, Beitritt, Verlassen/Verbindung weg, Entfernen,
  Teilnehmerliste eines anderen Servers – zusammen mit `call.roster` – und wenn die Klingeldauer einer Einladung abläuft
  (`ringing` → `missed`, über den Takt des Servers, bis ~2 s später); seit 2.5 L8 auch, wenn sich die Mitglieder einer
  Gruppe bzw. eines Seiten-Chats durch den Abgleich ändern (Freigabe der Seite, Bestätigung des Servers einer Person).
- `rv` wie bei `call.roster` (gleiche Uhr): eine Liste nur übernehmen, wenn `rv` nicht kleiner ist als das der zuletzt
  übernommenen **`invites`-Liste** (eigener Zähler – `call.roster` trägt keine `invites`). Antworten mit Anruf-Objekt
  tragen `invites` und `rv` gemeinsam.
- Ältere Clients ignorieren das Ereignis (Web: Liste der weitergereichten Ereignisse in `static/live.js`).

### Erneutes Klingeln beim Angerufenen

- Live: `call.invite` wie bisher (auch wenn dieses Klingeln auf dem Gerät schon vorbei/abgelehnt war). Ein Client, der
  sich vorbeigegangene Anrufe merkt, prüft dann `GET /api/calls/{id}`: klingeln, wenn `invite == "ringing"`, kein
  eigenes Gerät in `mine` und `state != "ended"`; Restdauer `invite_since + ring_s - now`.
- Abfrage (`/api/calls/active`, Push `call.group`): `invite == "ringing"` und Alter ab `invite_since`.
- Tabelle: `chat_call_invite.state` bleibt bis zum Ende `ringing` (Mitteilung „Verpasster Anruf“ wie bisher beim Ende);
  `created` = Beginn des Zustands (Klingeln, Ablehnen, Entfernen).

## Anrufe: Personen hinzufügen (2.5, L8)

Feature **`call_add`** in `GET /api/calls/config` → `features`. Nur **Gruppenanrufe** (`kind: "group"` ohne `dm: true`).
Wer im laufenden Anruf jemanden dazuholt, wählt aus Kontakten bzw. der Personensuche (wie „Person hinzufügen“ in der
Gruppeninfo). Mitglieder des Chats klingeln (wie `/invite`); **Personen außerhalb des Chats werden Chat-Mitglied** – über
dieselbe Funktion wie `POST /api/chats/{id}/members` (gleiche Rechte, Schlüssel, Personen anderer Server,
Seitenfreigabe) – und klingeln dann. Keine Anruf-Gäste ohne Chat (Entscheidung E2). Keine Migration, kein `MIN_APP`:
alle Felder sind zusätzlich; ohne `call_add` den Knopf nicht zeigen.

### Anruf-Objekt (Gruppe, zusätzlich)

| Feld | Typ | Bedeutung |
|---|---|---|
| `can_add` | bool | ich darf Personen **außerhalb** des Chats dazuholen (freie Gruppe: Admin; Seiten-Chat: wem die Seite gehört; Gruppen aus Benutzergruppen und 1:1: nie). Mitglieder klingeln darf jedes Mitglied („Nicht dabei“, L7) |
| `add_page` | Text | nur im Seiten-Chat mit `can_add`: Titel der Seite – Hinweis „Hinzufügen teilt die Seite „{Titel}“ (Lesen)“ |
| `limit` | Zahl | wie bisher: Plätze (Geräte) des Anrufs – belegt = Zahl der `legs` (auch Begleitgeräte, z. B. ein zweites Gerät zum Teilen) |
| `legs[].ref`, `invites[].ref` | Text | Personen dieses Servers: Kennung wie `ref` in `GET /api/chat/contacts` (`~x`) – zum Ausblenden in der Auswahl, wer schon im Anruf ist |

**Wo:** in der Teilnehmerliste oben ein Knopf „Person hinzufügen“ (Symbol Person mit Plus, `aria-label`), nur mit
`can_add`. Er öffnet eine Auswahl: Suchfeld (Fokus), ohne Eingabe die Kontakte (`GET /api/chat/contacts?limit=30`), mit
Eingabe die Personensuche (`GET /api/chat/people?q=` – `users[].username`, `remote[].handle`); wer schon im Anruf ist
(`legs[].ref`/`handle`), fehlt; Mitglieder ohne Gerät im Anruf („im Chat – klingelt erneut“). Zeilen ≥ 44 px mit
`aria-label` „{Name} hinzufügen und anrufen“. Voll (`legs` ≥ `limit`): Hinweis „Der Anruf ist voll – erst wenn jemand
auflegt, kann noch jemand dazukommen.“, Zeilen deaktiviert. Escape schließt, Fokus zurück auf den Knopf.

### `POST /api/calls/{id}/add`

Body `{uids: [benutzername | Handle "~x@host" | Prinzipal "@~x@host" | ref "~x"], confirm_page?: true, role?: "view"}`
(bis 50 Kennungen, davon höchstens 10 neue Mitglieder – weitere neue kommen als `failed` mit `kind` `max` zurück, ohne Änderung). `role` nur im Seiten-Chat (`view` | `comment` | `edit`, Standard
`view`, eine höhere vorhandene Freigabe bleibt).

Antwort `200`:

```json
{"ok": true, "n": 1, "added": ["~x4bq…"], "failed": [], "pending": [], "request": [],
 "invites": [{"who": "~x4bq…@saga.example", "name": "Dora Neu", "state": "ringing", "since": 1794904205.1}], "invites_more": 0,
 "seats": {"used": 2, "limit": 6, "left": 4, "topo": "mesh"}, "rv": 1794904205.12, "now": 1794904205.13}
```

| Feld | Bedeutung |
|---|---|
| `n` | so viele klingeln jetzt (hier bzw. Auftrag an andere Server) |
| `added` | Eingaben, die neu Mitglied wurden (wie gesendet) |
| `failed` | `[{who, error, kind}]` – nicht hinzugefügt (`kind`: `rights` 403, `unreachable` 404 – Konto unbekannt, gesperrt bzw. kein Chat möglich, `conflict` 409, `server` 502, `invalid` 400, `max` – mehr als 10 neue in einer Anfrage, nicht versucht: „Höchstens 10 neue Personen auf einmal – die übrigen bitte noch einmal hinzufügen.“); die übrigen gingen trotzdem |
| `pending` | Personen anderer Server im **Seiten-Chat**: kommen dazu, sobald ihr Server die Freigabe bestätigt. Es klingelt dann **nicht von selbst** – sie erscheinen unter „Nicht dabei“ (`call.invites` beim Abgleich der Mitglieder, Zustand `none`) und lassen sich dort klingeln (`/invite`). Hinweis „{Name} kommt dazu, sobald der andere Server zugestimmt hat – danach unter „Nicht dabei“ klingeln lassen.“ |
| `request` | neue Mitglieder, die den Chat als **Nachrichtenanfrage** bekommen (Personen anderer Server bzw. auf einer Kopie): es klingelt bei ihnen, sobald sie die Anfrage annehmen (bis 10 min nach der Einladung) – Hinweis „{Name} ist eingeladen – es klingelt, sobald die Einladung in den Chat angenommen ist.“ |
| `invites`, `invites_more`, `rv`, `now` | wie `/invite` (L7) |
| `seats` | Plätze nach dem Hinzufügen |

Fehler (immer mit `error` = fertiger Text in der Sprache des Kontos; **nichts geändert**):

| Status | Feld | Wann |
|---|---|---|
| `409` | `dm: true`, `move_block` | 1:1-Anruf, der nicht in eine Gruppe umziehen kann (siehe „1:1 → Konferenz“ unten) |
| `409` | `ended: true` | Anruf beendet |
| `409` | `full: true`, `seats` | alle Plätze belegt (jedes Gerät zählt, auch ein zweites zum Teilen); nur wenn wirklich jemand Neues dazukäme |
| `403` | `rights: true` | neue Personen, aber ich darf im Chat niemanden hinzufügen (Text wie in der Gruppeninfo) |
| `403` | `removed: true` | unter den Personen ist jemand, den der Gastgeber entfernt hat, und ich bin nicht Gastgeber (wie `/invite`) |
| `409` | `page_confirm: true`, `title`, `names` | Seiten-Chat ohne `confirm_page`: „{Name} bekommt Zugriff auf die Seite „{Titel}“.“ – der Client fragt nach (**„Seite teilen?“** mit diesem Text und „Die Seite wird dafür mit Leserecht geteilt.“, Knöpfe „Abbrechen“ / „Teilen und anrufen“) und sendet dann dieselbe Anfrage mit `confirm_page: true` |
| `429` | | Rate: 6 Aufrufe je Minute und Konto, **gemeinsam mit `/invite`** |
| `403`/`404`/`409`/`502` | `failed` | alle neuen Personen gescheitert und keine Mitglieder dabei: Status und Text der ersten (wie `POST /api/chats/{id}/members`, z. B. 404 „Mit diesem Konto ist kein Chat möglich.“) |

**Mesh und Knoten:** Es gibt keinen Umzug eines laufenden direkten Anrufs (Mesh) auf einen Knoten. Läuft der Anruf
direkt, gelten die Mesh-Plätze (Video 4, nur Ton 6); über einen Knoten die Knoten-Grenzen. Neue Mitglieder sehen den
Anruf wie alle anderen (Liste `GET /api/calls/active`, `call.invite`, Push `call.group`, `chat.changed`) und treten mit
`POST /join` bei – Schlüssel wie bei jedem Beitritt: im Mesh holen die anderen die Geräte der neuen Person frisch
(`/api/chat/keys` bzw. v2-Schlüssel), über einen Knoten bekommt sie die geratschten Frame-Schlüssel (HORN-E2E §4).

**Nach dem Hinzufügen** (wie die Gruppeninfo): den Gruppennamen erneut verschlüsselt senden (`type: "title"`), damit
Neue ihn lesen können. Der Knopf/Hinweis-Ablauf im Web: `static/calls.js` (`addOpen`, `addPick`, `addAsk`).

**Über Servergrenzen** (Gruppe mit Heim auf einem anderen Server): Mitglied wird man über das Heim (wie
`POST /members`), geklingelt wird über den führenden Server (APP-API-FED §7.2, „Personen hinzufügen“). Server, die bisher
weder im Chat noch im Anruf waren, bekommen die Kopie des Anrufs mit der Teilnehmerliste.

### 1:1 → Konferenz (2.5, L9)

Feature **`call_move`** in `GET /api/calls/config` → `features`. Im laufenden **1:1 über Knoten** (Grundsatz Y: Raum-
Anruf `kind: "group"`, `dm: true`) heißt „Person hinzufügen“: es entsteht ein **neuer freier Gruppen-Chat** (`kind:
"free"`) mit beiden Personen und den Hinzugefügten, und der Anruf **zieht nahtlos um** – derselbe Anruf (gleiche `id`,
gleicher Raum am Knoten, gleiche Beine und Frame-Schlüssel, Beginn `answered` und Gastgeber bleiben), er hängt nur am
neuen Chat und ist danach ein normaler Gruppenanruf (`dm` fehlt). Niemand verbindet sich neu; gemessen keine hörbare Lücke
(`tests/browser_anruf_umzug.js`). Das alte 1:1 bekommt den Eintrag „In Gruppenanruf verschoben“. Kein Ad-hoc-Anruf ohne
Chat (Entscheidung E1). Keine Migration, kein `MIN_APP`: ältere Clients bleiben verbunden (siehe unten).

**Anruf-Objekt (1:1, zusätzlich):**

| Feld | Typ | Bedeutung |
|---|---|---|
| `can_move` | bool | „Person hinzufügen“ zieht jetzt in eine neue Gruppe um (beide Personen dürfen, E5) |
| `move_block` | Text | nur ohne `can_move`: `ringing` (noch nicht angenommen – das Objekt vom Anrufen trägt das, der Server prüft beim Hinzufügen frisch), `direct` (1:1 direkt, `kind: "dm"`), `fed` (Gegenüber auf einem anderen Server), `ended` |
| `move_hint` | Text | fertiger Hinweis zu `move_block` in der Sprache des Kontos (z. B. „Dieser Anruf läuft direkt zwischen euren Geräten – jemanden dazuholen geht nur über einen Anruf-Knoten …“) |

**Wo:** wie in Gruppen in der Teilnehmerliste der Knopf „Person hinzufügen“ (mit `call_move` und `can_move` bzw.
`move_block: "ringing"`), dasselbe Feld wie oben; Hinweis im Feld „Es entsteht eine neue Gruppe mit euch beiden – der
Anruf läuft ohne Unterbrechung weiter.“ Im **direkten 1:1** zeigt der Knopf nur `move_hint` (Web: Nebenknopf neben
„Teilnehmende“, Toast).

**Aufruf:** `POST /api/calls/{id}/add {uids: [...]}` wie oben (bis 10 neue Personen; `confirm_page`/`role` ohne
Bedeutung). Antwort `200` wie oben **plus**:

```json
{"ok": true, "n": 1, "added": ["~x4bq…"], "failed": [], "invites": [...], "seats": {...}, "rv": 1794904205.12,
 "moved": {"from_chat": 12, "chat_id": 37}, "call": {"id": "…", "chat_id": 37, "kind": "group", "can_add": true, "…": "…"}}
```

| Feld | Bedeutung |
|---|---|
| `moved` | `{from_chat, chat_id}` – der Anruf hängt jetzt am neuen Chat `chat_id` |
| `call` | Anruf-Objekt nach dem Umzug (für das anfragende Konto; `can_add` – beide sind Admin des neuen Chats) |
| `failed` | wie oben, dazu `kind: "fed"` (Person eines anderen Servers: kann nicht in ein 1:1 geholt werden – erst danach in der neuen Gruppe hinzufügen) und `kind: "old"` (Stufe 3: Person ohne Handle-Zertifikat, braucht eine neuere App) |

**Atomar:** Chat anlegen, Mitglieder, Anruf umhängen, Eintrag im alten Chat und Klingeln laufen in **einer**
Transaktion (Anruf gesperrt). Jeder Fehler vorher ändert nichts (kein Chat, Anruf bleibt 1:1). Klicken beide Personen
gleichzeitig, zieht der Anruf einmal um; die zweite Anfrage läuft dann wie L8 im neuen Chat (beide sind dort Admin).

**Neuer Chat:** `kind: "free"`, ohne Namen (Clients zeigen die Namen der Mitglieder; ein Name lässt sich wie immer
verschlüsselt setzen). Beide Personen des 1:1 sind **Admin**, die Neuen Mitglied, alle gegenseitig Kontakte. Gleiche
**Stufe wie das 1:1** (Stufe 3 bleibt Stufe 3, v1 bleibt v1) – das Format des Anrufs (`v`, Handles) ändert sich mitten im
Gespräch nicht.

**Ereignisse:**
- `call.move {call_id, from_chat, chat_id, kind: "group", media, by}` an **alle Geräte beider Personen** (auch
  Begleitgeräte und Geräte nur mit der Leiste); `by` = wer hinzugefügt hat (Stufe 3 als Handle). Danach `call.roster`
  (mit `chat_id` des neuen Chats, ohne `dm`), `chat.changed` für den neuen und den alten Chat, `call.invites`.
- Die Neuen: `call.invite` (Gruppenanruf, laut), Push `call.group` (ohne `dm`), `chat.changed` – wie bei L8; sie treten
  mit `POST /join` bei. **Schlüssel:** Beim Beitritt ratschen alle Geräte ihren Frame-Schlüssel (HORN-E2E §4, `fkey` nur
  an den Neuen, `K' = R(K)`) – Neue können nichts Vorheriges entschlüsseln. Der Umzug selbst wechselt keinen Schlüssel.
- Client: bei `call.move` (bzw. der Antwort mit `moved`) dasselbe Anruffenster als Gruppenanruf weiterführen (Titel =
  Name der neuen Gruppe, Teilnehmerzahl, „Nicht dabei“), Medien **nicht** neu aufbauen; ist das alte 1:1 offen, den
  neuen Chat öffnen; kurzer Hinweis „Neue Gruppe – der Anruf läuft dort ohne Unterbrechung weiter.“ Web:
  `static/calls.js` `moveIn`, `static/chat.js` `callApi.moved`.

**Chat-Einträge:** Im alten 1:1 ein Anruf-Eintrag wie beim Auflegen (`status: "ended"`, `dur` bis zum Umzug, kein
`group`) **plus** `moved: <chat_id>` – Clients mit L9 zeigen „In Gruppenanruf verschoben · 0:42“ und „Zur Gruppe“,
ältere „Anruf · 0:42“. Im neuen Chat erscheint beim Ende der normale Gruppen-Eintrag (`group`, `n`, `dur` ab dem Beginn
des 1:1 – die Dauer läuft weiter). Besetzt: die beiden gelten weiter als besetzt (Gruppenanruf mit eigenem Gerät); Neue,
die gerade telefonieren, klingeln wie bei jedem Gruppenanruf (Leiste).

**Fehler** (`error` = fertiger Text; nichts geändert): `409 {dm: true, move_block}` für `ringing`/`direct`/`fed`
(`ended` zusätzlich `ended: true`); `409 already` (nur Personen, die schon im Anruf sind); `404`/`409 fed`/`409` mit
`failed`, wenn keine einzige Person hinzukommen kann (unbekannt/gesperrt `404`, nur andere Server `fed`, nur ohne
Handle-Zertifikat `409`); `409 full` mit `seats`; `429` (Rate gemeinsam mit `/invite` und `/add`, dazu höchstens 60 neue
Chats je Stunde); `404` für Personen außerhalb des 1:1.

**Nicht umgezogen wird** (Hinweis statt Übergang mit Lücke):
- **direktes 1:1** (`kind: "dm"`) – ein Umzug ginge nur mit Neuaufbau der Medien. Unter Grundsatz Y läuft ein 1:1 nur
  direkt, wenn ein Gerät keinen Knoten kann bzw. erreicht oder keiner bereit ist; dann gäbe es auch keinen Weg auf einen
  Knoten. Ein **Mesh-Raum** (1:1 über Knoten nach dem Rückfall `call.topo` → `topo: "mesh"`, weiter `kind: "group"`)
  zieht dagegen wie oben um (bis zur Mesh-Grenze).
- **föderiertes 1:1** (Gegenüber auf einem anderen Server) – `move_block: "fed"`; siehe `docs/APP-API-FED.md` §7.2.

**Ältere Clients** (ohne `call_move`): bleiben verbunden – sie kennen `call.move` nicht, übernehmen aber `call.roster`
(gleiche `call_id`) mit den neuen Teilnehmenden und ratschen ihren Schlüssel für Neue wie in jedem Knoten-Anruf; die
Anzeige bleibt beim Namen des Gegenübers (1:1-Ansicht), bis der Anruf endet. Selbst hinzufügen können sie im 1:1 nicht.

## Anrufe über Gjallarhorn-Knoten (2.5, Pakete P3 und P5)

Nur mit Feature-Flag `calls.horn` (ab 2.6 Standard an, Merker `horn_on_y`; 2.5: Standard aus) und nur für Geräte, die `horn` in `caps` melden. Konzept:
`claude/saga-gjallarhorn-konzept-v2.md` §2; Frame-E2E: `docs/HORN-E2E.md`; Knoten: `gjallarhorn/NODE.md`.
2.6 (Bugs-DB 2263; Knoten und Server setzen es mit 2263-3/-4 um, je Stelle mit „ab 2.6“ markiert): Top-3-Ton als
fester Vertrag (unten, „Top-3-Ton“), reservierte Signal-Typen `dtmf`/`svc-join`, Grenzen nur aus dem Server und beim
Start festgehalten, `busy: true` bei ausgelasteten Knoten.

**Wann:** Ein Gruppenanruf läuft über einen Knoten (`topo: "horn"` im Anruf-Objekt, in `call.roster` und in
`/api/chats/{id}` → `call.running`), wenn das anrufende Gerät `horn` meldet, ein Knoten bereit ist und der Chat groß genug
ist: mit „Alle Anrufe über Knoten“ (`calls.horn_all`, Grundsatz Y, ab Werk an; `GET /api/calls/config` → `horn_dm`)
**jede Gruppe**, auch mit 3 und 4 Mitgliedern (L1, 18.11.) – direkt nur als Rückfall wie im 1:1 (kein Knoten bereit,
anrufendes Gerät ohne `horn`; bei höchstens so vielen Mitgliedern wie die Mesh-Grenze auch, wenn ein Mitglied dieses
Servers nur Geräte ohne `horn`+`multi` bzw. `horn_ring` hat – aktive der letzten 30 Tage, sonst alle –, dann mit
Hinweis in `call.horn_mesh`; darüber bleibt der Anruf am Knoten und die Person bekommt `old`); ist `horn_all` aus,
erst ab mehr Mitgliedern als die Mesh-Grenze (`limits.endpoints_video` bzw. `_audio`; Admin: `calls.horn_from`).
Föderierte Chats: zusätzlich P10. Sonst Mesh wie 2.4 (`topo: "mesh"`). Clients entscheiden das nicht selbst, sie folgen `topo`. Einladungen gehen nur an Personen mit einem
Gerät mit `horn`; die anderen sehen `old` („braucht Saga 2.5“).

**Grenzen** (`GET /api/calls/config` → `limits.horn`): `video_tcp` 16, `audio_tcp` 50, `video_udp` 25, `audio_udp` 50
(2.6 nach der Messreihe 2263-9; 2.5: 12/50/25/100). UDP gilt, wenn der Startknoten des Anrufs UDP meldet; die Grenze
steht ab dem Start fest. `limits.endpoints_video/_audio` bleiben die Mesh-Grenzen. Das
Anruf-Objekt meldet in `limit` die Grenze dieses Anrufs.
- **Clients nehmen die Grenze immer aus `limits.horn` (`GET /api/calls/config`) bzw. `limit` des Anrufs, nie fest im
  Client**; die Zahlen oben sind Obergrenzen des Servers (der Admin kann senken) und können sich mit Messungen ändern.
  Die Mesh-Grenzen 4/6 gelten nur für Mesh-Anrufe (`topo: "mesh"`) – ein Client darf sie nie auf einen Anruf mit
  `topo: "horn"` anwenden (Anzeige „n/…“, „Personen hinzufügen“, Sperren).
- **Ab 2.6:** Die Grenze wird **beim Start des Anrufs festgehalten**; Umzug (P6) und Kaskade (P9/P10) ändern sie nicht
  mehr. `limit` bleibt damit für die Dauer des Anrufs gleich (ältere Server konnten sie bei Knotenwechsel ändern –
  Clients übernehmen `limit` deshalb weiterhin aus jedem Anruf-Objekt und `call.roster`).

**Beitreten:** `POST /api/calls/{id}/join {device, role, caps, dev_class?}` **ohne** `signals` (mit Angeboten: 400).
Ohne `horn` in `caps`: 409 `join_block: "old"`; kein Knoten erreichbar: 409 `join_block: "node"`. Ab 2.6 kann
`join_block: "node"` zusätzlich `busy: true` tragen: Knoten sind erreichbar, aber ausgelastet (Text etwa „Die
Anruf-Knoten sind gerade ausgelastet – …“ in `error`). Clients ohne Kenntnis von `busy` zeigen wie bisher `error`;
sonst behandeln sie `busy` genau wie `node` ohne `busy`. Ist der Anruf an seiner Grenze: wie im Mesh
409 `join_block: "full"` mit `limit`. Die Antwort (wie auch `POST /api/calls` beim Start) trägt im Anruf-Objekt:

```json
"horn": {"e2e": "saga-horn/v1", "ttl": 60, "candidates": [
  {"node": "horn-0.example.org", "url": "https://horn-0.example.org", "udp": false, "tcp": true, "tls": true, "ws": true,
   "here": true, "load": 0.12,
   "peer": "<peer_ref>", "exp": 1760000000,
   "tokens": {"audio": "h1.…", "video": "h1.…", "both": "h1.… (nur mit udp)"}}]}
```

- Bis zu 3 Kandidaten, beste zuerst. Ohne Kaskade (bis P9) ist es nur der Knoten, auf dem der Anruf schon läuft.
- Reihenfolge (2.6, Bugs-DB 2447): der Knoten des Anrufs zuerst; sonst unter 70 % Auslastung Knoten mit `udp` vor
  Knoten ohne, dann kleine Auslastung, dann der eingebaute. Ein neuer Anruf startet so auf einem UDP-fähigen Knoten,
  sobald einer bereit ist; seine Grenze (`limit`) richtet sich nach dem Weg dieses Startknotens und bleibt für den
  ganzen Anruf (Umzug und Kaskade ändern sie nicht, der Admin kann senken).
- `dev_class`: `desktop` (Standard) oder `mobile` (Last-N: 9 bzw. 4 bewegte Kacheln).
- `tcp` (2.5, „Ein Port“): `false` = der Knoten bietet kein rohes ICE-TCP (er steht hinter einer TLS-Durchreiche, die
  nur TLS weiterreicht). Dann gleich den TLS-Weg (`turn`, frische Token über `/horn`) nehmen statt ICE-TCP und dessen
  Wartezeit (Web: bis 4 s). Fehlt das Feld (ältere Saga), gilt `true`. Geräte, die es nicht auswerten, bekommen auf
  ein Bein `path: tcp` sofort 400 vom Knoten und fallen ohne Wartezeit auf TLS zurück.
- `tls`, `ws` (2.5 A3): `tls: false` = kein TURN-TLS (Tunnel-Betrieb hinter einem TLS-beendenden Reverse Proxy), `ws:
  true` = Medien-Tunnel `/api/sfu/ws` unter `url` (unten). Fehlen sie (ältere Saga/Knoten): `tls` true, `ws` false.
- `frames` (2.5 B2): `true` = der Knoten bietet am selben Endpunkt den Rahmen-Weg der Browser (`saga-frames.1`, unten).
  Fehlt das Feld: `false`. Apps werten es nicht aus.
- `url` kann der Saga-Ursprung selbst sein (Betriebsart „Ein Port“ bzw. Tunnel-Betrieb: Saga und der eingebaute Knoten teilen Name und
  Port, `/api/sfu/*` und `/probe` leitet Saga weiter). Pfade und `turns:` wie bisher aus `url` bilden.
- Jede Teilnehmerliste (`legs`) trägt je Endpunkt `hp` = Kennung des Geräts am Knoten (gleich `peer` im eigenen
  Kandidaten). Damit ordnet das Gerät die Plätze des Knotens (`slots[].peer`) und die CSRC der Rahmen einem Gerät zu.

**Frische Token:** `POST /api/calls/{id}/horn {device, node?, dev_class?}` → `{horn: {…}}` wie oben. Für das eigene,
aktive Gerät im Anruf (sonst 409, höchstens 30/min). Ist der Anruf beendet oder hat das eigene Gerät ihn verlassen
(bzw. wurde entfernt): 404 `{error, ended: true}` – das Gerät hört auf (Bughunt 3; vorher 409). `node` = gewählter Kandidat; Saga merkt ihn am Endpunkt.

**Medien-Token** (`h1.<payload>.<sig>`, Ed25519 von Saga, je Bein, 60 s, einmal verwendbar): Der Knoten prüft lokal,
das Gerät reicht es nur weiter. Inhalt `{v, node, call_ref, peer_ref, leg_ref, role, pub, max_kbit, udp_ok, dev_class,
exp, jti}` – zufällige Kennungen je Knoten, keine Konto- oder Gerätenamen. Rollen: `audio` (Ton-Leitung), `video`
(Bild-Leitung), `both` (UDP-Weg). Begleitgeräte bekommen keine Ton-Senderechte.

**Am Knoten** (HTTPS, CORS für die Saga-Herkunft):
- `POST {url}/api/sfu/leg {token, path: tcp|turn|udp|ws, offer, audio, speaker, screen, tiles, device}` →
  `{id, answer, csrc, slots}`. Angebot: zuerst die eigene Sendespur (Ton bzw. Kamera mit Simulcast `l`/`m`), dann die
  Empfangsplätze in fester Reihenfolge (Ton: 3; Bild: Sprecher, Bildschirm falls angefragt, Kacheln).
- `POST {url}/api/sfu/turn {token}` → `{username, credential}` für TURN-TLS auf demselben Port (TLS-Weg).
- `GET {url}/api/sfu/leg/{id}` → Belegung `slots[] {i, class, peer, csrc, layer, paused}` (Ton-Plätze: unten,
  „Top-3-Ton“) und Schätzung;
  `DELETE` beendet das Bein. Unter `stats` stehen Zähler des Beins (nur zur Diagnose, Apps werten sie nicht aus),
  darunter `sources[] {kind, layer, pkts, dups, too_old, late}` je laufender eingehender Spur und `late_dropped` – der Abgleich
  des Knotens auf wiederholte Pakete des Absenders, siehe `gjallarhorn/NODE.md` („Doppel und Nachzügler“). Ab 2.6
  (Bugs-DB 2263-3) zusätzlich `aswitch` = Zahl der Inhaberwechsel auf den Ton-Plätzen dieses Beins.
- Fehler: 401 Token ungültig, abgelaufen, schon benutzt, für einen anderen Knoten oder Person entfernt; 404 Raum
  unbekannt (Anruf beendet); 429 voll; 400 auch für einen Weg, den der Knoten nicht anbietet (z. B. `tcp` bei
  `tcp: false`, `udp` ohne UDP) – das Token ist dann nicht verbraucht.

**Schlüssel:** Jedes Gerät verteilt seinen Frame-Schlüssel als `fkey` über `POST /api/calls/{id}/signal` an alle
anderen Endpunkte (`docs/HORN-E2E.md` §4); im Knoten-Anruf gibt es keine Mesh-Signale (offer/answer/ice).
**Zielgrenze** (2.6, Bugs-DB 2434): eine Anfrage darf alle anderen Endpunkte des Anrufs erreichen – bis zur größten
Anruf-Obergrenze über Knoten (Obergrenze ab Werk, derzeit 100 – nicht die vom Admin gesenkten Werte in `limits.horn`); fkey/state gehen gebündelt in **einer** Anfrage. Server bis
2.5 lehnten Anfragen mit mehr als 10 Zielen ganz ab (400) – dort kam ab 11 Zielen kein Schlüssel an.
Signal-Typen im Knoten-Anruf sind nur `fkey`, `fkey-ack` und `state` (Mikrofon/Kamera/Bildschirm, `hp`, Übernahme);
Mesh-Signale kommen nur beim Rückfall auf direkt (`horn_direct1`, unten) und gelten dann für den Mesh-Weg.
**Reserviert** (2.6, Bugs-DB 2263): `dtmf` und `svc-join` – Clients bis 3.0 senden sie nicht und ignorieren sie still
(kein Fehler, keine Anzeige, keine Schlüssel- oder Zustandsänderung, kein `bye`; Felder erst mit 3.0, vorläufig
`dtmf {d, ms}`, `svc-join {svc, label}`), wie jeden unbekannten Typ (saga-call v3, „Fähigkeiten“: unbekannte `t`-Typen
und Felder ignorieren). Vektoren: `tests/call_signal_reserved.json`.
Verlassen (`/leave`, `/end` mit `device`) beendet die Beine des Geräts am Knoten sofort; das Ende des Anrufs schließt
den Raum.

**Umzug (2.5, P6):** Wird ein Knoten geleert, aktualisiert oder entfernt, bekommen alle Personen mit Endpunkt dort das
Live-Ereignis `call.horn_move {call_id, chat_id, node, why: drain|update|removed}`. Das Gerät holt dann mit
`POST /api/calls/{id}/horn` (ohne `node`) neue Kandidaten – ein Knoten im Leeren erscheint nicht mehr – und schaltet
make-before-break um (Web: P5, Apps). Beitritt und `/horn` folgen dem bereiten Knoten mit den meisten Endpunkten des
Anrufs. Ist kein Knoten bereit: 409 `join_block: "node"` (dann Mesh-Rückfall beim nächsten Anruf), ab 2.6 bei
ausgelasteten Knoten mit `busy: true` (oben, Beitreten). Die Grenze des Anrufs (`limit`) ändert der Umzug ab 2.6 nicht.

**Knotenbetrieb (nur Server ↔ Knoten, nicht für Apps):** `GET /api/horn/whoami` → `{ip}`, `POST /api/horn/pair`
(Kopplung), WebSocket `/api/horn/ctl` (Steuerung). Beschreibung: `gjallarhorn/NODE.md`.

### Top-3-Ton (fester Vertrag, 2.6, Bugs-DB 2263)

Normativ für Knoten, Web und Apps; gilt **fest bis einschließlich 3.x** (eine Änderung wäre ein neuer Vertrag mit
eigener Fähigkeit). Beschreibung der Umsetzung im Knoten: `gjallarhorn/NODE.md` („Top-3-Ton“, Kaskade).

1. **Höchstens 3 Tonströme je Empfänger.** Clients MÜSSEN in jedem Bein mit Ton (`role` `audio` bzw.
   `both`) `audio: 3` anfordern (Angebot mit genau 3 recvonly-Ton-Plätzen; ein reines Bild-Bein fordert `audio: 0`); mehr kappt der Knoten auf 3. Clients DÜRFEN nicht annehmen, dass sie mehr als 3 Personen
   gleichzeitig hören.
2. **Aktivität:** Der Knoten bewertet jede Quelle aus `ssrc-audio-level` (RFC 6464) × Sprachanteil je 200 ms, gleitend
   gemittelt. Als sprechend gilt eine Quelle ab Aktivität 0,04. Clients MÜSSEN deshalb `ssrc-audio-level` senden
   (Browser und libwebrtc in iOS/Android bieten die Kopferweiterung von sich aus an; Clients DÜRFEN sie nicht aus dem
   Angebot entfernen; Rahmen-Weg: Pegel in Byte 3 des Ton-Rahmens aufwärts).
3. **Hysterese:** Ein **sprechender** Inhaber MUSS seinen Platz behalten. Ein Neuer bekommt sofort einen freien Platz
   oder den Platz eines stillen Inhabers. Sprechen alle Inhaber, DARF ein Neuer den leisesten erst verdrängen, wenn er
   mindestens das 1,4-Fache an Aktivität hat **und** das mindestens 1,5 s lang hält. Stille Inhaber weichen nur
   Sprechenden (ein stiller Neuer verdrängt keinen stillen Inhaber). Knoten ab 2.6 (Stand unten).
4. **Wechselzeit:** Ist ein Platz frei oder still, MUSS der Wechsel zu einem neuen Sprecher in höchstens 0,5 s
   erfolgen. Knoten ab 2.6 (Stand unten). „Still“ heißt: gleitende Aktivität unter 0,04 – **oder Redewechsel**: seit
   0,6 s kein Sprachpaket (Pegel aus `audio-level` über der Sprachschwelle), und ein Neuer hat erst danach zu sprechen
   begonnen und spricht seit mindestens 0,4 s (2.6, Bugs-DB 2432 – vorher nur die gleitende Aktivität, etwa 2–2,5 s
   nach dem letzten Wort; gemessen kam ein Neuer, wenn alle drei eben gesprochen hatten, erst nach 3,3–3,7 s dran).
   Kürzere Atempausen halten den Platz; reden vier durcheinander, gilt weiter Regel 3.
5. **Was Clients sehen:** feste SSRC je Platz; die CSRC nennt den Inhaber; die Folgenummern laufen über einen Wechsel
   lückenlos weiter. `audio-level` steht mit der ID, die das Bein des Empfängers ausgehandelt hat (Rahmen-Weg: Byte 3 abwärts, nur mit
   `level` im `ok`).
   Belegung in `slots[]` mit `class: "audio"`, `peer`, `csrc`, `paused`. Clients MÜSSEN Ton und Sprechring über CSRC
   bzw. `slots[].peer` zuordnen, nie über den Platz (ein Platz DARF jederzeit den Inhaber wechseln).
6. **Kaskade:** Jede Seite einer Bifröst-Brücke schickt ihre Top-3 nach derselben Regel (1–4, Haltedauer ab 2.6); der empfangende Knoten wählt
   daraus wie lokal die Top-3 je Empfänger und den Hauptsprecher. Für Clients ist das nicht unterscheidbar.
7. **Dienst-Brücke (3.0, z. B. Telefon):** ein Bein mit `role: audio`, `audio: 3`, ohne Bild; sie dekodiert die 3 Opus-Ströme
   und mischt außerhalb des Saga-Prozesses (nicht in Python). Für sie gelten dieselben Regeln wie für jeden Empfänger.

Stand der Umsetzung: Punkte 1, 2 und 5 gelten seit 2.5. Die Hysterese (3, 4, auch an der Bifröst-Brücke, 6) setzt der
Knoten ab 2.6 (Bugs-DB 2263-3) um; ältere Knoten schützen auf den Ton-Plätzen nur stille Inhaber gegen stille Neue
(Haltedauer 1,5 s/1,4× nur bei der Wahl des Hauptsprechers), bei vier und mehr Sprechenden kann Platz 3 dort häufig
wechseln (Bugs-DB 2417). Clients müssen dafür nichts ändern.

### Medien-Tunnel `/api/sfu/ws` (2.5)

Für Apps hinter einem Reverse Proxy, der TLS selbst beendet (Nginx Proxy Manager mit „Websockets Support“): ICE-TCP
der Leitung durch einen WebSocket unter der Saga-Adresse („A3“, Vertrag `saga-tunnel.1` v1). Der Knoten speist den
Strom in seine ICE-TCP-Weiche; für ihn ist es ein normales TCP-Bein. Inhalte bleiben Ende-zu-Ende-verschlüsselt (DTLS-SRTP
mit Frame-E2E wie auf allen Wegen).

- **Fähigkeit `ws` (S10):** Geräte mit Tunnel melden `"ws"` in `caps` (`POST /api/calls`, `/join`,
  `PUT /api/calls/caps`). Knoten im Tunnel-Betrieb (`tls: false`) gelten nur für Geräte mit `ws` als bereit (Start,
  Kandidaten, `/direct`); Geräte ohne `ws` sehen sie nicht (Mesh bzw. andere Knoten wie bisher). Tritt ein Gerät ohne
  `ws`, aber mit `caps` „meshjoin“ (Web) einem Anruf bei, der nur auf Tunnel-Knoten läuft (S11): Saga trägt sein Bein ein,
  sendet zuerst die Liste, dann `call.topo` (wie `/direct`), und antwortet `200 {ok, call: {…, topo: "mesh"}, offer_to}`
  – das Gerät bietet nur `offer_to` (größere Geräte-IDs) an und beantwortet Angebote der kleineren. Ohne „meshjoin“
  (ältere Apps) bzw. über der Mesh-Grenze: `409 join_block: "node"`. Apps im Anruf: bei `call.topo` die Liste frisch
  holen und wie bei `/direct` nur größeren IDs anbieten (keine Änderung gegenüber `horn_direct1`).
  `config.horn_ready` zählt Tunnel-Knoten ohne Angabe von caps nicht; der Start entscheidet mit den caps der Anfrage.
- **Wann:** Kandidat mit `ws: true`. `ws` und weder `tcp` noch `tls` (Tunnel-Betrieb): UDP (falls `udp`) und Tunnel
  parallel, UDP mit kurzem Vorsprung. `ws` mit `tcp`/`tls`: bisherige Reihenfolge UDP → TCP → TLS, Tunnel als letzter Weg
  (nach der TLS-Wartezeit). UDP-Verlust im Anruf → `tcp`, falls angeboten, sonst `ws`. Ohne `ws`: kein Tunnel.
- **Ablauf je Leitung (Ton, Bild):** `POST {url}/api/sfu/turn {token}` (ein Satz Zugangsdaten für beide Leitungen,
  10 min gültig) → WebSocket öffnen und anmelden, **bevor** die Antwort gesetzt wird (sonst Aufbau 1,5–3,7 s statt wie
  ICE-TCP) → `POST {url}/api/sfu/leg {…, path: "ws"}` → im Antwort-SDP den passiven TCP-Host-Kandidaten des Knotens auf
  `127.0.0.1:<lokaler Port>` biegen → lokaler Lauscher (nur 127.0.0.1, eine Verbindung, erst kurz vor
  `setRemoteDescription` öffnen) reicht die Bytes 1:1 in den WebSocket. Sendeseitig wie der TCP-Weg (2 Schichten,
  ptime 40, kein NACK). Weg heißt in Diagnose und `calldiag` `ws`.
- **Handschlag:** `GET wss://{host von url}/api/sfu/ws` mit `Sec-WebSocket-Protocol: saga-tunnel.1` (Pflicht; keine
  Query, keine eigenen Köpfe). Ohne `Upgrade` → **426** `{"error": "websocket_required", "text": …}` (der Proxy reicht
  WebSocket nicht durch – z. B. Nginx Proxy Manager „Websockets Support“, Node64 „WebSockets“), vor jeder anderen
  Prüfung. Weder `saga-tunnel.1` noch `saga-frames.1` (Browser-Weg, unten) → 400
  `{"error": "subprotocol", "supported": ["saga-tunnel.1", "saga-frames.1"]}`; bietet der
  Client beide an, gilt `saga-tunnel.1`. Zu viele WebSockets dieser Client-Adresse (4 × `HORN_MAX_PER_IP`, Tunnel und
  Rahmen-Weg zusammen) → 429 `{"error": "limit"}`.
- **Erste Nachricht** (Text, ≤ 4 KiB, spätestens 10 s nach 101):
  `{"t": "auth", "v": 1, "mode": "ice", "user": "<username>", "cred": "<credential>", "role": "audio|video"}` (`role`
  optional, nur Diagnose). Zugangsdaten nie in URL oder Kopf (Proxys protokollieren die Anfragezeile). Danach darf die
  App sofort Daten schicken. Antwort: `{"t": "ok", "v": 1, "ack_bytes": 8192, "ack_ms": 50}` (Werte immer aus der Antwort nehmen: Knoten
  verlangen heute 50 ms, frühere 2.5-Vorabversionen teils 10 ms) oder
  `{"t": "err", "v": 1, "code": …}` mit anschließendem Close: `auth` (4401), `version` (dazu `"max": 1`, 4400), `mode`,
  `bad` (4400), `timeout` (keine Anmeldung in 10 s bzw. kein Datenbyte 30 s nach `ok`, 4408), `unavailable` (4503).
- **Binärnachrichten**, erstes Byte = Art, Zahlen big endian: `0x00` Daten (Rest = ICE-TCP-Bytes samt RFC-4571-Rahmen,
  1 Byte bis 64 KiB je Nachricht), `0x01` Quittung (genau 9 Byte: Art + `uint64` Summe aller auf diesem WebSocket
  empfangenen Datenbytes ohne Art-Byte). Andere Arten und Textnachrichten nach `ok` ignorieren.
- **Flusssteuerung:** nur am Knoten (Downlink): er hält höchstens ein Fenster unquittierter Bytes unterwegs
  (2 × Lieferrate × kleinste RTT + 16 KiB, mindestens 64 KiB, höchstens 1 MiB) – sonst staut sich das Bild sekundenlang
  im Sendepuffer des Proxys. Die App **quittiert** empfangene Bytes (sobald `ack_bytes` offen sind, sonst `ack_ms` nach
  dem ersten offenen Byte) und sendet selbst **ohne** Fenster. Der Knoten quittiert in v1 nicht.
- **Lebenszeichen und Ende:** WebSocket-Ping des Knotens alle 25 s (Bibliotheken antworten selbst). Schließt libwebrtc
  die lokale Verbindung, schließt die App den WebSocket (1000); ist das Bein zu, schließt der Knoten.
- **Diagnose:** `GET {url}/api/sfu/leg/{id}` → `stats.tunnel {win, inflight, max_inflight, rtt_us, bw_Bps, tx, rx,
  acks_rx, acks_tx, blocked_ms}` für Beine durch den Tunnel.

### Rahmen-Weg der Browser `saga-frames.1` (2.5, B2)

Browser können kein ICE-TCP durch einen WebSocket tunneln. Hinter einem TLS-beendenden Proxy schicken sie deshalb ihre
**kodierten Rahmen** (VP8/Opus aus `RTCRtpScriptTransform`, schon Frame-E2E-versiegelt) über zwei WebSockets (Ton, Bild)
an denselben Endpunkt (Vertrag `saga-frames.1` v1, Referenz `static/horn-frames.js`, Knoten `gjallarhorn/frames.go`).
Empfangene Rahmen speist der Browser über eine lokale Schleife (zwei PeerConnections im Tab, Attrappen-Spuren) in einen
echten WebRTC-Empfänger ein: Jitter-Puffer, NetEq, Decoder und Echo-Unterdrückung bleiben die des Browsers. Am Knoten ist
das ein normales Bein (Weg `ws`, für den Knoten ein Stromweg wie ICE-TCP); alle anderen Wege bleiben im selben Anruf.

- **Fähigkeit:** Server-Feature `frames` (`GET /api/calls/config` → `features`; dazu `horn_ready_frames` wie
  `horn_ready_ws`). Browser melden `"frames"` in `caps` (Stellen wie `ws`, S10). Ein Knoten im Tunnel-Betrieb gilt für
  Geräte mit `frames` als bereit, wenn er `frames` meldet (Kandidat `frames: true`). Ein Gerät meldet nie `ws` und
  `frames` zugleich (Web: `ws` nur mit Tunnel der Mac-Hülle, sonst `frames`); meldet es beide, gilt `ws`. WebKit (Safari,
  Browser auf iPhone/iPad, WKWebView) meldet vorerst kein `frames` (ungeprüft) und telefoniert wie vor B2.
- **Wegwahl (Browser):** wie beim Tunnel (`SagaHorn.ways`): `ws && frames` ohne `tcp`/`tls` → UDP (falls angeboten) und
  Rahmen-Weg parallel, UDP mit kurzem Vorsprung; neben `tcp`/`tls` als letzter Weg. In der Punktzahl der Kandidaten
  (`SagaHorn.score`) bekommt ein Knoten, den das Gerät nur über den Rahmen-Weg erreicht, +30 ms (mehr als der Bonus
  „Anruf schon hier“) – ein Knoten mit UDP geht vor.
- **Handschlag:** `GET wss://{host von url}/api/sfu/ws`, `Sec-WebSocket-Protocol: saga-frames.1`. Erste Nachricht (Text,
  ≤ 4 KiB, ≤ 10 s): `{"t": "join", "v": 1, "token": "<Ton- bzw. Bild-Token>", "audio": 3}` bzw. `{…, "speaker": true,
  "screen": true, "tiles": n, "device": "desktop|mobile"}` – das Medien-Token wie bei `POST /api/sfu/leg` (einmalig, nie in
  URL oder Kopf). Antwort `{"t": "ok", "v": 1, "id", "csrc", "slots", "peers", "state", "ack_bytes", "ack_ms", "fb_ms", "level"}`
  (wie `POST /api/sfu/leg`; Ereigniskanal und `GET/DELETE /api/sfu/leg/{id}` gelten; `level: true` (2.5) = Byte 3 der
  Ton-Rahmen abwärts trägt den Pegel der Quelle, fehlt es, Byte 3 abwärts nicht werten) oder `{"t": "err", "v": 1, "code"}` +
  Close: `bad`/`version` 4400, `auth` 4401, `room` 4404 (Anruf beendet), `timeout` 4408, `limit` 4429, `unavailable` 4503.
  Wiederverbinden: frisches Token (`POST /api/calls/{id}/horn`), gleiche `leg_ref` → der Knoten ersetzt das Bein.
- **Binärnachrichten** (erstes Byte = Art, big endian): `0x10` Rahmen, Kopf 16 Byte: Spur (aufwärts 0 Ton, 1 Bild `l`,
  2 Bild `m`, 3 Bildschirm) bzw. Platz (abwärts, Index in `slots`), Flags (1 Schlüsselbild, 2 Y/„layer sync“), TID bzw.
  audio-level (RFC 6464, V-Bit + -dBov; abwärts der Pegel der Quelle, 127 ohne Pegel – nur mit `level` im `ok`, ältere
  Knoten senden 0; Web: Sprechring, Absender per CSRC des Rahmens), RTP-Zeit, aufwärts lückenlose Rahmen-Nr. je Spur bzw. abwärts CSRC des Absenders, Sendezeit
  (Wanduhr ms), dann der versiegelte Rahmen. `0x01` Quittung des Browsers (9 Byte wie beim Tunnel, optional +2 Byte
  Verzögerungszunahme abwärts in ms). `0x02` Rückmeldung des Knotens (17 Byte: empfangene Bytes, Echo der Sendezeit,
  Haltezeit, Verzögerungszunahme aufwärts). Text: Knoten → Browser `{"t": "pli", "track"}`, Browser → Knoten
  `{"t": "key", "slot"}`.
- **Fluss:** abwärts Fenster am Knoten wie beim Tunnel, aber mindestens 16 KiB (ganze Rahmen; ein Bildrahmen, der länger
  als 400 ms auf Platz wartet, fällt weg, der Platz wartet dann auf ein Schlüsselbild). Aufwärts ohne Fenster: der
  Browser regelt die Bildrate nach der Rückmeldung und seinem `bufferedAmount` und verwirft zuerst nicht referenzierte
  Rahmen der höchsten Zeitschicht; der Knoten drosselt den Eingang nach `max_kbit` des Tokens (Ton nie; Ton nur als
  Flut über 4 × Nennrate – 256 kbit/s bzw. 200 Rahmen/s je Ton-Bein, Eimer 1 s – fällt der Überschuss weg).
- **Diagnose:** Weg `ws` (Knoten-Log `weg=ws art=frames`, `calldiag` `transport: "ws"`), `GET {url}/api/sfu/leg/{id}` →
  `stats.tunnel` (Fenster) und `stats.frames {up_frames, down_frames, up_dropped, up_audio_dropped, up_gaps, down_dropped, key_req, pli,
  q_up_ms, q_down_ms}`; Lastmeldung `load.paths` = Beine je Weg (Admin → Anrufe).
- **Apps** nutzen den Tunnel (`saga-tunnel.1`), nicht diesen Weg.

### Web-Client und Live-Umschalten (P5)

Referenz: `static/calls.js` (Ablauf) und `static/horn.js` (Entscheidungen, in Node getestet: `tests/horn_logik.js`). Die
Apps (P11/P12) übernehmen dieselben Regeln. Alles Neue ist rückwärtsverträglich (neue Felder, ein neuer Endpunkt);
`MIN_APP` ändert sich nicht.

**Neue Felder am Server:**
- `GET /api/calls/config` → `horn_ready` (bool, nur mit Flag): ist gerade ein Knoten bereit? Bei `false` und einer
  Gruppe über `limits.endpoints_video/_audio` vor dem Start den Hinweis zeigen, dass die Mesh-Grenze gilt
  („Kein Knoten für große Gruppenanrufe bereit … höchstens 4 Geräte mit Video bzw. 6 nur mit Ton“).
  2.5 A3 (S10): `horn_ready_ws` – dasselbe für Geräte mit Medien-Tunnel (`caps` „ws“: Apps, Mac-Hülle); dort zählen
  auch Knoten im Tunnel-Betrieb. Geräte mit Tunnel nehmen `horn_ready_ws`, ältere Server senden es nicht.
- Teilnehmerliste (`legs[]`, auch in `call.roster`): `hpn: {knotenname: peer_ref}` – Kennung des Geräts auf **jedem**
  Knoten, auf dem der Anruf laufen kann (`hpn[Knoten des Anrufs] = hp`). Während eines Wechsels sind Geräte kurz auf zwei
  Knoten; je Verbindung gilt die Kennung dieses Knotens. Taucht am Knoten eine unbekannte Kennung auf, die Liste neu holen
  (`GET /api/calls/{id}`).
- Anruf-Objekt (Gruppe): `host` (bool) – dieses Konto hat den Anruf begonnen (Gastgeber).
- `POST /api/calls/{id}/horn {device, node?, dev_class?, avoid?: [knotenname]}`: `avoid` = Knoten, die das Gerät nicht
  erreicht oder verlässt; sie fehlen in den Kandidaten. **Knoten des Anrufs** = unter den bereiten, nicht gemiedenen
  Knoten der mit den meisten aktiven Endpunkten. Ohne Kaskade (bis P9) kommt nur er, `node` darf nur er sein (sonst
  409). Läuft dort nichts mehr (Knoten getrennt, `draining`, voll oder gemieden), kommen die besten bereiten Knoten; der
  erste, auf den jemand wechselt, ist danach der Knoten des Anrufs (`here: true`). Ein Beitritt landet ebenso dort.

**Gastgeber:** `POST /api/calls/{id}/moderate {device, target, action: mute|remove}` – nur mit Flag `calls.horn` (sonst
404 `not available`; `by` ist der Anzeigename, nie der Anmeldename), nur wer den Gruppenanruf begonnen
hat (sonst 403), nicht für eigene Geräte (400). `mute`: Ereignis `call.mod {call_id, chat_id, action, device, by}` an die
Person; ihr Gerät `device` schaltet das Mikrofon aus und zeigt „{by} hat dich stummgeschaltet“ (sie kann es selbst wieder
einschalten – Ton bleibt Ende-zu-Ende verschlüsselt, der Server kann nicht selbst stummschalten). `remove`: alle Geräte
der Person verlassen den Anruf (Grund `removed`, am Knoten sofort beendet), `call.mod` mit `action: remove` an die
Person; Beitritt danach 409 `join_block: "removed"`, bis der Gastgeber sie erneut klingeln lässt (`POST /invite`, 2.5 L7: nur
der Gastgeber, sonst 403). Die anderen wechseln
den Frame-Schlüssel wie bei jedem Abgang.

**Am Knoten (neu):**
- `POST /api/sfu/leg` nimmt zusätzlich `screen_mid` (mid des Bildschirm-Senders; Browser können die Stream-ID nicht
  wählen) und antwortet zusätzlich mit `peers: {peer_ref: csrc}` (alle Teilnehmenden des Raums) und `state` (`ok` |
  `draining`). Mit `peers` kennt das Gerät jeden Absender vor dessen erstem Rahmen.
- **Ereigniskanal** `GET wss://{knoten}/api/sfu/leg/{id}/events` (WebSocket, Herkunft der Saga-Seiten, die Bein-Kennung
  ist die Berechtigung): `hello {leg, peers, slots, est_kbit, state}`, `peers {peers}` (Beitritt sofort, Abgang im
  nächsten Takt), `layout {slots, est_kbit}`, `state {state}`, `closed {why}` (z. B. `entfernt`, `ersetzt`, `raum
  geschlossen`), `pong {n}` auf `{t: "ping", n}` (höchstens alle 150 ms). Ersetzt das Abfragen von `GET /api/sfu/leg/{id}`.
- Während des Leerens (`state: draining`) antwortet `POST /api/sfu/leg` mit 429.

**Bild-Leitung (Angebot):** eigene Kamera (Simulcast `l`/`m`, UDP zusätzlich `h`), eigener Bildschirm-Sender (ohne Spur,
bis geteilt wird), dann die Empfangsplätze Sprecher, Bildschirm, Kacheln. **Last-N zählt den Sprecherplatz mit:**
Desktop 1 + 8 Kacheln = 9 bewegte Bilder, Handy 1 + 3 = 4; alle weiteren als Standbild (letztes Bild) mit Sprechring.
TCP/TLS-Wege: `jitterBufferTarget = 150` ms an den Bildempfängern.

**Senderate auf TCP/TLS (2.5, A1 „Video stockt über Knoten“):** Über TCP/TLS sieht WebRTC keinen Verlust – Neuübertragungen
kommen als Schübe, ein zu großer Sendestrom staut sich in der TCP-Sendewarteschlange (Labor: RTT 5–12 s beim
Bildschirmteilen über TLS, Freezes bei `lost=0`). GCC allein reicht dort nicht. Clients deckeln deshalb auf den Wegen
`tcp` und `turn` (TLS) selbst (Referenz `static/horn.js` `K.TX`, `txPlan`, `TxGov`; Tests `tests/horn_logik.js`):

| Weg | `l` | `m` (höchstens kurze Seite) | Bildschirm (höchstens kurze Seite) |
|---|---|---|---|
| ICE-TCP | 150 kbit/s, 1/4, 20 fps `L1T2` | 600 kbit/s (720p), 30 fps `L1T3` | 900 kbit/s, 8 fps (1080p) |
| TURN-TLS | 120 kbit/s | 450 kbit/s (540p) | 600 kbit/s, 5 fps (720p) |

- **`l` bleibt auf TCP/TLS auch zu zweit an** (UDP weiter wie Bughunt P03: zu zweit ohne `l`). Nur so kann der Kodierer bei
  knapper Rate `m` pausieren und der Knoten `l` weiterreichen (er nimmt je Platz die höchste *lebende* Schicht im Budget).
- **Bildschirm teilen** auf TCP/TLS: Kamera nur `l` (`m` aus), Bildschirm nach der Tabelle.
- **Höhe = kurze Seite:** Die Höchstwerte der Tabelle gelten für die kürzere Seite des Bildes (Hochkant zählt die Breite),
  `scaleResolutionDownBy` = kurze Seite / Höchstwert (mindestens 1).
- **Stufe aus der RTT** (Bild-Leitung, `candidate-pair.currentRoundTripTime`, Messung alle ~3 s). **Grundwert** = kleinste
  RTT der letzten 2 min (`TX_BASE_WIN` = 120 000 ms), gehalten in Eimern zu 10 s (`TX_BASE_BUCKET` = 10 000 ms): je Eimer
  das Minimum; ein Eimer fällt weg, wenn er ganz älter als 120 s ist. So folgt der Grundwert einem dauerhaften
  Routenwechsel (z. B. 20 → 180 ms ohne Stau, nach ≤ ~130 s wieder Stufe 0 statt für immer Stufe 3). Hält ein echter Stau
  länger als das Fenster an, steigt der Grundwert mit; der Regler probiert dann eine Stufe höher (Stau → wieder runter, mit
  verdoppelter Wartezeit). Stau = RTT ≥ 120 ms **und** ≥ 50 % über dem Grundwert in 2 Messungen in Folge (≥ 1 s darüber: sofort)
  → eine Stufe tiefer, frühestens 6 s nach der letzten. Frei = höchstens 60 ms über dem Grundwert für 15 s → eine Stufe
  zurück; Stau innerhalb von 30 s nach dem Schritt zurück verdoppelt die Wartezeit (höchstens 2 min).
  Stufen 0–3: `m` und Bildschirm × 1 / 0,6 / 0,4 / 0,25; ab Stufe 2 `m` aus (nur `l`), Stufe 3 `l` × 0,7;
  Bildschirm höchstens 8|5 / 5 / 3 / 2 fps, Stufe 3 zusätzlich 1,5-fach kleiner.
- Diagnose: Stufenwechsel als Ereignis `tx` (`L0>L1 rtt=… base=… tcp|turn`).
- **Apps: iOS/macOS und Android umgesetzt (2.5)** – dasselbe mit `RTCRtpSender.setParameters` (`active`, `maxBitrate`,
  `maxFramerate`, `scaleResolutionDownBy` je `rid`), nur auf `tcp`/`turn` (`HornTx` bzw. `HornLogic.TxGov`/`txPlan`).
  Kein neuer Endpunkt, kein `MIN_APP`.
- Hinweis zur Knoten-Schätzung `est_kbit` (Ereignis `layout`): Sie gilt für den **Downlink** des Beins, startet bei
  1200 kbit/s und sinkt nur bei Stau in der Warteschlange des Knotens. Ohne Stau bleibt sie bei 1200 – das ist keine
  Messung der Bandbreite. Ein Engpass im **Uplink** des Senders (`qualityLimitationReason=bandwidth`) zeigt sich dort nicht.

**Zustand:** Body-Typ `state {mic, cam, screen, hp}` über den versiegelten Signalweg an alle Endpunkte (nach jeder Änderung,
gebündelt, an jedes neue Gerät und – P9/P10 – nach jeder neuen Verbindung zu einem Knoten). `hp` = die eigenen Kennungen
(`peer_ref`) an den Knoten, mit denen das Gerät gerade verbunden ist (höchstens 4). Ältere Clients ignorieren ihn.

**Knotenwahl beim Beitritt** (Konzept §2.6): alle Kandidaten parallel messen, zusammen höchstens 800 ms – TLS-Aufbau und
5 Pings über `wss://{knoten}/probe` (Echo), bei `udp_ok` ein STUN-Binding an `{knoten}:{port}` (UDP).
Punktzahl (kleiner = besser): `rtt_p50 + 2·jitter + Lastabzug + (UDP fehlt ? 15 : 0) − (here ? 25 : 0)`, Lastabzug
`(load − 0,7) · 200 ms` ab 70 %, ab 90 % +1000 ms. Bei nur einem Kandidaten sofort verbinden (Messung nebenher für die
Anzeige; mit `udp` wird vorher gemessen). Weg: UDP (`tokens.both`, eine Leitung), wenn der Knoten `udp_ok` meldet und
das STUN-Binding antwortet (srflx-Kandidat bzw. Kandidatensuche ohne Fehler beendet; Versuch 2 s) – ist das Ergebnis
unklar (ohne NAT verwirft der Browser den srflx-Kandidaten), UDP kurz probieren (1,5 s); sonst ICE-TCP (4 s), sonst
TURN-TLS mit frischen Token. Auf TCP/TLS zu einem Knoten mit UDP alle 10 s erneut messen. Scheitert ein Knoten: 60 s meiden, Meldung „Knoten … ist nicht
erreichbar – versuche …“, nächster Kandidat; gar keiner: „Kein Knoten erreichbar – neuer Versuch in … s“ (2 … 15 s, nach
2 min aufgeben).

**Live-Umschalten (make-before-break):**

| Auslöser | Reaktion |
|---|---|
| ICE `disconnected` > 2 s, `failed`/`closed`, Ereignis `closed` | sofort: `avoid` = aktueller Knoten, bester Kandidat (gibt es nur ihn: dorthin neu) |
| Ereignis `state: draining` | sofort wie oben |
| UDP-Verlust > 20 % für 3 s | TCP-Weg am selben Knoten |
| UDP-Probe ok für 30 s (auf TCP) | zurück auf UDP, höchstens 1× je 5 min |
| anderer Kandidat besser (alle 30 s neu gemessen) | nur wenn ≥ 25 % **und** ≥ 30 ms besser, 20 s am Stück; Verweildauer 60 s; höchstens 3 solche Wechsel je 10 min |

Ablauf: neue Leitungen aufbauen (frische Token mit `node`), dort senden – derselbe Frame-Schlüssel, neue SSRC (eigener
Zähler und Wiederholungsschutz je SSRC). Ton je Absender aus der neuen Verbindung, sobald sie Rahmen liefert und der
Absender dort einen Tonplatz hat, bis dahin aus der alten (keine Lücke, kein Doppel). Bild: Kachel wechselt auf den
neuen Platz (ein Schlüsselbild). Die alte Verbindung schließt 2 s nachdem die neue liefert; solange dort noch Geräte
sind, die nicht gewechselt haben, höchstens 15 s. CSRCs vergibt jeder Knoten selbst: Zuordnung CSRC → Gerät je
Verbindung.

### Kaskade und Knoten anderer Server (P9/P10)

- **Kandidaten:** neben dem Knoten des Anrufs (`here: true`, zuerst) auch andere bereite Knoten. Der Bonus „here“ hält
  die meisten Geräte auf einem Knoten; wählt ein Gerät einen anderen (deutlich besser, Umzug), verbindet Saga die
  Knoten (Kaskade). Für Apps ändert sich am Ablauf nichts: frische Token mit `node` holen, verbinden.
- **Föderiertes 1:1** (2.5, Bugs-DB 2357), das dieser Server führt: Knoten des Anrufs und Kandidaten der eigenen Geräte
  ohne Knoten im Tunnel-Betrieb, solange ein anderer bereit ist – die Geräte des anderen Servers erreichen ihn nie, ein
  eigenes Gerät dort hieße immer Kaskade.
- **Teilnehmende anderer Knoten** erscheinen am eigenen Knoten wie alle anderen in `peers` (Kennung → CSRC), mit der
  Kennung **ihres** Knotens. Zuordnung Kennung → Gerät: zuerst `hp`/`hpn` der Teilnehmerliste (alle Knoten dieses
  Servers, nicht nur der eigenen Verbindung), dann `state.hp` der Geräte (Knoten anderer Server). Unbekannte Kennung:
  Teilnehmerliste neu holen, Rahmen bis zur Zuordnung verwerfen.
- **Anrufe, die ein anderer Server führt** (Föderation, `docs/APP-API-FED.md` §7.4): `horn.candidates[].home: true` =
  geteilter Knoten des Heims (direkt verbinden), `horn.fed {share, why}`, ohne Kandidaten `horn.error` (Meldung anzeigen,
  wie „kein Knoten“ erneut versuchen). Ein Gruppenanruf ohne Knoten mit einem anderen Server trägt `horn_mesh` (Hinweis
  einmal anzeigen).

### 1:1 über Knoten (2.5, „Alle Anrufe über Knoten“)

Admin-Einstellung `calls.horn_all` (Anrufe → Gjallarhorn). **Grundsatz Y (2.5): Standard an** – alle Anrufe laufen über
den Knoten, auch 1:1; direkt nur als Rückfall. Ein gespeichertes `horn_all: false` von vor Y gilt als nicht gesetzt (an);
erst ein Speichern im Admin bzw. `python run.py einstellen calls.horn_all=0|1` setzt den Wert bewusst (Merker
`horn_all_y`). Wirkt nur bei eingeschaltetem Gjallarhorn (`calls.horn`, ab 2.6 ab Werk an; 2.5: aus, experimentell). Dann meldet
`GET /api/calls/config` `horn_dm: true`. Die Geräte sehen sich dann gegenseitig keine IP-Adressen. Clients brauchen
dafür nichts Neues: sie folgen `horn_dm` wie bisher.

- **Anrufen:** Gerät mit `horn` + `multi` schickt im Direkt-Chat `POST /api/calls {id, chat_id, media, device, caps,
  via: "horn", dev_class?}` **ohne** `signals`. Erfolg: 200 `{call}` wie ein Gruppenanruf über Knoten (`kind: "group"`,
  `topo: "horn"`, `dm: true`, `horn.candidates`); weiter wie in diesem Abschnitt (Knoten verbinden, `fkey`).
- **Rückfall:** 409 `{fallback: "direct", horn_block, error}` – es ist nichts angelegt. `horn_block`: `off` (Einstellung
  aus), `caps` (Gerät ohne horn/multi), `node` (kein Knoten bereit; 2.6: zusätzlich `busy: true`, wenn Knoten erreichbar,
  aber ausgelastet sind – Text „Anruf-Knoten ausgelastet – direkt verbunden“, wie `join_block: "node"` beim Beitreten;
  Clients prüfen `fallback` **vor** `busy`, denn `busy` allein heißt beim Start „besetzt“), `peer` (Grundsatz Y: **ein** aktives App-Gerät des
Gegenübers kann es nicht – meldet weder `horn` + `multi` noch `horn_ring`, z. B. App 2.4 – Hinweis „Gegenstelle veraltet“),
`web` (nur Browser-Geräte des Gegenübers ohne `horn` – nicht veraltet, ohne Hinweis), `none` (Gegenüber hat kein
Chat-Gerät; der direkte Anruf nennt dann den Grund – ohne Hinweis), `reach` (kein bereiter Knoten, den das eigene Gerät
**und** alle aktiven Geräte des Gegenübers erreichen: Tunnel-Knoten ohne `ws` bzw.
`frames`, z. B. ältere App oder Safari – kein Ausfall, ohne Hinweis; unbekannte Werte wie `reach` behandeln Clients wie jeden Rückfall), `fed`
  (föderierter Direkt-Chat, dessen Server kein `horn_dm` kann bzw. den Auftrag ablehnt – sonst gehen föderierte
  Direkt-Chats sonst auch über Knoten, siehe `APP-API-FED.md` 7.5). Der Client ruft sofort mit **derselben id** wie bisher direkt an
  (Angebote je Gerät). Andere 409 wie beim direkten Anruf: `busy` (der Anruf ist angelegt und als „besetzt“ beendet),
  `incoming` (Gegenüber ruft gerade an).
- **Geräteregel (Grundsatz Y, 2.5):** Es zählen nur Chat-Geräte mit einem **Lebenszeichen in den letzten 30 Tagen**
  (`last_seen` – gesetzt bei Chat-Abrufen mit `?device=`, `GET /api/chat/me?device=` und `PUT /api/calls/caps` –, sonst das Anlegedatum; wie die
  Chat-Umstellung auf Stufe 3). Ältere Geräte halten den Anruf über Knoten nicht auf; es klingelt zwar auch dort (Ereignis
  und Push gehen an das Konto), eine App ohne `horn` bekommt beim Annehmen aber sauber 409 `join_block: "old"`, die
  anderen Geräte klingeln weiter. Hat das Gegenüber nur alte Geräte, zählen diese (sonst klingelte dort nichts – eingeladen wird nur, wer ein Gerät mit `horn` bzw. `horn_ring` hat). Die Fähigkeit
  **`horn_ring`** (`PUT /api/calls/caps`, Linux-App) heißt: das Gerät klingelt bei Anrufen über Knoten und lässt den
  Browser beitreten (der tritt mit seinen eigenen caps bei) – es zählt als fähig, ohne Erreichbarkeitsprüfung, und wird
  auch zu Gruppenanrufen über Knoten eingeladen. Gibt es mehrere bereite Knoten, nimmt der Anruf den ersten (Reihenfolge
  für das anrufende Gerät), den alle aktiven Geräte erreichen (z. B. den normalen Knoten statt des Tunnel-Knotens, wenn
  beim Gegenüber Safari ohne `frames` aktiv ist).
- **Ankommend:** `call.invite {…, kind: "group", dm: true}`, Push `call.group` mit `dm: true` (Text wie 1:1, `caller` =
  Name der anrufenden Person). Anzeige wie 1:1: Name/Avatar aus `from` (Anrufobjekt: `peer` = Gegenüber, `from` =
  anrufende Person). Annehmen = `POST /api/calls/{id}/join {device, role: "member", caps, dev_class}` ohne `signals`.
  Ablehnen = `POST /decline {reason: "declined"|"busy"}` beendet den Anruf (beim Anrufer `call.state ended`, Grund
  `declined`/`busy`). Telefoniert das Gerät gerade: `decline` mit `busy` (wie 1:1).
- **Zustände:** `call.state active {kind: "group", dm: true}` (andere eigene Geräte hören auf zu klingeln), Ende wie
  Gruppe (`leave`/`end`; unter zwei Personen endet der Anruf). Chat-Eintrag wie 1:1 (`from`/`to`, ohne `group`/`n`).
  Besetzt-Prüfung, Klingeldauer und „verpasst“ wie 1:1.
- **Ältere Clients:** rufen weiter direkt an. Über den Knoten klingelt es nur, wenn **jedes** aktive Chat-Gerät des
  Gegenübers (Lebenszeichen in 30 Tagen, siehe Geräteregel) `horn` + `multi` bzw. `horn_ring` meldet und (lokal) den
  Knoten erreicht – sonst sofort Rückfall (`peer`/`web`/`reach`), damit kein aktives Gerät klingelt, das nicht annehmen kann. Meldet ein Gerät beim Beitritt trotzdem nur 2.4-Fähigkeiten: `join_block:
  "old"` („braucht Saga 2.5“). Die Fähigkeiten stammen aus dem letzten `PUT /api/calls/caps` bzw. Anruf des Geräts.

### Wiederaufbau und Rückfall auf direkt (2.5 Horn-Fix, `horn_direct1`)

Erkennen: `GET /api/calls/config` → `features` enthält `horn_direct1`. Ohne das Feature gilt das alte Verhalten.

- **Grenze für `POST /api/calls/{id}/horn`:** 30 Abrufe je Gerät und Minute (in der Datenbank, gilt über alle
  Prozesse). Darüber **429** mit Kopfzeile `Retry-After: <s>` und Body `{"error": "…", "retry_after": <int s>}`. 429 ist
  **kein** „kein Knoten“: frühestens nach `max(retry_after, Backoff)` erneut versuchen.
- **Wiederaufbau nach Knotenverlust:** Hinweis „Verbindung wird wiederhergestellt …“. Erster Versuch sofort, danach
  1/2/4/8/15 s (je ±20 % Zufall), Retry-After hat Vorrang. Den verlorenen Knoten **nicht** in `avoid` schicken (oft ist
  er der einzige); andere Kandidaten zuerst, der verlorene zuletzt. Während ein Versuch läuft oder geplant ist: keine
  neue Verlust-Erkennung, nichts abbrechen. Erfolg erst mit empfangenen Daten; Verlust < 10 s nach dem Übernehmen =
  Fehlversuch derselben Folge. Referenz: `static/horn.js` (`Reconnect`, `reconnectList`, `retryAfterMs`), Tests in
  `tests/horn_logik.js`.
- **Nach 30 s ohne Knoten:** `POST /api/calls/{id}/direct {device, avoid}` (avoid = Knoten, die das Gerät in dieser
  Folge nicht erreicht hat). Der Server glaubt dem Gerät nicht allein: erlaubt nur, wenn für das Gerät kein Knoten bereit
  ist – oder alle Kandidaten in `avoid` stehen, das Gerät in der laufenden Minute schon mindestens 3 Kandidaten-Abrufe
  gemacht hat **und** die eigene Probe des Servers (Steuerkanal, Lastmeldung ≤ 12 s alt, `ping`/`pong` binnen 2 s) bei
  allen eigenen bereiten Knoten scheitert. Für Knoten, über die der Server nichts Sicheres weiß (anderer Server, kein
  Steuerkanal), braucht es zusätzlich eine Zweitmeldung: ein aktives Gerät eines anderen Kontos hat in den letzten 30 s
  ebenfalls `/direct` gemeldet. Dazu höchstens so viele aktive Endpunkte wie die Mesh-Grenze
  (`limits.endpoints_video`/`_audio`). Apps: nichts weiter zu tun – bei 409 `node_ready` nach 15 s erneut fragen.
  - 200 `{ok, call: {…, topo: "mesh"}, offer_to: [geraet, …]}` (idempotent: war der Anruf schon direkt, ebenso 200).
  - 409 `{horn_block: "node_ready", horn}` – es gibt einen bereiten Knoten: weiter darüber versuchen (erneut nach 15 s).
  - 409 `{horn_block: "limit", limit}` bzw. `{horn_block: "fed"}` (Anruf eines anderen Servers) – kein Direkt-Weg:
    weiter über Knoten, **nach 120 s ohne Erfolg endet der Anruf** („Die Verbindung zum Anruf-Knoten ließ sich nicht
    wiederherstellen.“).
  - 404 `{ended: true}`, 429 wie oben.
- **Ereignis `call.topo` `{call_id, chat_id, topo: "mesh", why: "node", by?}`** an alle Personen des Anrufs (andere
  Server über `roster`), danach `call.roster` mit `topo: "mesh"`. Alle Geräte (auch ohne eigenen Verlust): Knoten-Beine
  und Ereigniskanal schließen, dann Mesh wie im Gruppenanruf – **Angebote nur an Endpunkte mit größerer Geräte-ID**
  (Zeichenkettenvergleich) per `POST /signal` (`t: "offer"`, `pc` = sortiertes Paar, `n: 1`), Angebote von kleineren IDs
  beantworten. `offer_to` ist genau diese Liste. Hinweis „Anruf-Knoten nicht erreichbar – direkt verbunden“. Kein
  Rückweg auf den Knoten im selben Anruf.
- **Anrufstart:** 409 `fallback: "direct"` wie oben, neu `horn_block: "old"` (Gegenstelle kann kein 1:1 über Knoten).
  Hinweise: `node` → „Anruf-Knoten nicht erreichbar – direkt verbunden“, `old`/`peer` → „Gegenstelle veraltet – direkt
  verbunden“.
- **Föderierte Direkt-Chats:** `config.horn_dm_fed: true` – auch ohne `horn_dm` mit `via: "horn"` anrufen; besteht der
  Server des Gegenübers auf Knoten (`APP-API-FED.md` 7.6), läuft der Anruf darüber, sonst 409 `fallback` (`off`) und
  direkt wie bisher.

## Geräte-Übergabe hin und her (2.5, `handover2`)

Ergänzt „Anrufe: Mehrgeräte und Gruppen“ (Übernahme, Begleitgerät) und „Anrufe über Gjallarhorn-Knoten“. Ziel: beliebig
oft zwischen eigenen Geräten wechseln (auch < 3 s hin und zurück), auch über Knoten und im vollen Anruf, ohne Doppel-Bein.
Konzept und Befunde: `docs/anruf-uebergabe-hinzufuegen.md` (B1–B6, L1–L5, L11). Alles ist rückwärtsverträglich (neue
Felder, ein neuer Endpunkt, neue Fehlerart); ältere Apps funktionieren weiter wie bisher. **Erkennen:**
`GET /api/calls/config` → `features` enthält `handover2`. Nur dann `by`/`gen`, `promote` und den Wiedereintritt nutzen.

### Beitrittsgeneration `gen`
- Jeder Endpunkt hat eine **Beitrittsgeneration** `gen` (positive Ganzzahl, ms; steigt mit jedem erneuten Beitritt desselben
  Geräts). Sie steht in `legs[].gen` (Anruf-Objekt, `call.roster`), in der Antwort von `POST …/join` (`gen` = eigene
  Generation) und je Kandidat in `horn.candidates[].gen`.
- Über Knoten ist die Kennung am Knoten (`hp`, `hpn`, `candidates[].peer`, `peer_ref` im Token) jetzt je Generation
  verschieden. Der Knoten sperrt nach dem Verlassen nur die alte Kennung – ein Gerät kann sofort zurückkehren. Für Apps
  ändert sich nichts außer: **Kennungen nie über einen Beitritt hinweg zwischenspeichern** (nach jedem `join` bzw. jeder
  neuen Teilnehmerliste `hp`/`hpn` neu übernehmen; wie bisher).
- Föderiert (Anruf, den ein anderer Server führt) gilt die Generation des führenden Servers; die Kopie übernimmt sie.

### Bedingtes Verlassen
`POST /api/calls/{id}/leave {device, reason?: "hangup"|"handover", by?, gen?}`
- `gen`: Generation des Beins, das gehen soll (aus `legs[]`). Stimmt sie nicht mehr (das Gerät ist inzwischen wieder
  beigetreten) → `200 {ok: true, stale: true}`, nichts passiert.
- `by`: Gerät, das übernommen hat (das eigene, neue). Ist es nicht mehr aktiv (hat selbst wieder abgegeben) →
  `{ok, stale: true}`.
- Bein schon weg → wie bisher `{ok, already: true}`. Ohne `by`/`gen` wie bisher (unbedingt).
- **Rückfall des neuen Geräts** nach `state.ready`: über Knoten nach 3 s, im **Mesh neu** nach `handover_s`/2 (7,5 s)
  `leave {device: <altes>, reason: "handover", by: <eigenes>, gen: <gen des alten aus legs>}` – immer mit `by` und
  `gen`.
- **Bündel nach der Übernahme:** `fkey` und `state` (mit `hp`) gehen wie bisher in einer Anfrage an alle Endpunkte der
  eigenen Liste – auch, wenn das ersetzte Gerät darin noch steht. Seit 2.5 (Fund 9.11.) verwirft der Server veraltete Ziele
  einzeln (`dropped`) statt die ganze Anfrage mit 400 abzulehnen; vorher bekam das (föderierte) Gegenüber weder
  Schlüssel noch Kennung des neuen Geräts, wenn das alte in derselben Sekunde ging (kein Bild, kein Ton). Apps: bei
  `dropped` die Teilnehmerliste neu holen; ein 400 auf ein Bündel (älterer Server) nicht stillschweigend hinnehmen,
  sondern nach dem nächsten `call.roster` erneut senden.
- **Altes Gerät** (`handoverOut`): `leave {device: <eigenes>, reason: "handover", gen: <eigene gen>}`; ebenso beim
  Abbruch einer Übernahme (`handover_s` abgelaufen) mit eigener `gen`.
- Erfährt ein Gerät aus der Teilnehmerliste, dass es fehlt und ein anderes eigenes Gerät mit `role != companion` die
  Führung hat (auch eines, das vorher `handover` war), beendet es den Anruf hier („Anruf auf <Gerät> übernommen“).

### Übernahme (`join role: "handover"`)
- **Wiedereintritt:** ist das Gerät selbst noch im Anruf (schneller Rückwechsel, sein eigenes `leave` ist noch unterwegs),
  ist `join {role: "handover", replaces: <anderes eigenes>}` ein Wiedereintritt: `200` mit **neuer** `gen` (bisher 409
  `already`). War es noch Hauptgerät, bleibt es `member`. Die anderen sehen kurz eine Liste ohne das Gerät (Verbindung
  trennen) und dann eine mit ihm (Mesh: neues Angebot annehmen). Ohne `role: "handover"` bleibt es `409 already`.
- **Gleichzeitig:** übernimmt schon ein anderes eigenes Gerät dasselbe `replaces` (seit < `handover_s`) →
  `409 {join_block: "handover_busy", error, legs}` – Hinweis „Ein anderes eigenes Gerät übernimmt den Anruf gerade –
  bitte kurz warten.“, nicht automatisch wiederholen.
- Ein liegengebliebenes `handover`-Bein (das ersetzte Gerät ist gegangen, ein anderes führt) wird `companion`; das Gerät
  bekommt `call.mod {call_id, chat_id, action: "mute", device, by: "", why: "handover"}` → Mikrofon und Wiedergabe aus,
  als Begleitgerät weiter (ältere Apps verstehen `action: "mute"`; `why` nur für den Hinweistext).
- **Voller Anruf (E6):** das ersetzte Gerät zählt nicht mit. Anruf-Objekt: `takeover: true` = „Hierher übernehmen“ geht
  (auch bei `joinable: false`, `join_block: "full"`); „Hinzufügen“ (Begleitgerät) bleibt gesperrt. Leiste: bei `full`
  mit `takeover` nur „Hierher übernehmen“ zeigen.
- **Rate:** Übernahmen (`join role handover`, `promote`) haben einen eigenen Topf: 20 je Konto und Minute (sonst
  Beitritte 6/min je Gerät und 30/min je Konto). Danach `429` wie bisher.

### Begleitgerät → Hauptgerät (`promote`, E4)
`POST /api/calls/{id}/promote {device, dev_class?}` – `device` = eigenes, aktives Gerät im Anruf.
- Wirkung: `device` → `member`, das bisherige Hauptgerät derselben Person → `companion`; 1:1: `caller_device`/
  `callee_device` wechselt (`call.state {moved, device}`), `call.roster` an alle.
- Antwort `{ok, call}`; über Knoten zusätzlich `horn` (Kandidaten mit Token **mit** Ton-Recht; danach liefert auch
  `POST …/horn` solche). Schon Hauptgerät → `{ok, already: true}`. Fremdes/inaktives Gerät → `409`; föderiert mit einem
  Server ohne `promote` → `409 {join_block: "old"}` (dann wie bisher ohne Beförderung übernehmen).
- **Ablauf am Begleitgerät über Knoten („Hierher übernehmen“ im Anruf):** 1. `promote` → 2. **Ton-Bein neu** mit den
  neuen Token am selben Knoten und Weg (`audio`, bei UDP `both`; gleiche `leg_ref` → der Knoten ersetzt das alte Bein;
  das alte Bein bekommt `closed {why: "ersetzt"}` – das ist **kein** Verbindungsverlust, nicht wechseln), warten bis
  `connected` (≤ 8 s) → 3. Mikrofon/Ton an, `state.ready` an das alte Gerät, Rückfall wie oben. Scheitert 1–2 oder läuft
  `handover_s` ab: `promote {device: <altes Hauptgerät>}` (zurücknehmen), Hinweis „Übernahme hat nicht geklappt“.
- Im Mesh ist `promote` nicht nötig (Begleitgeräte senden dort schon Ton); der Ablauf bleibt wie bisher.

### Beispiele
```json
POST /api/calls/7927…/join  {"device":"a130…","role":"handover","replaces":"0e32…","caps":["…","multi","horn"]}
→ 200 {"ok":true,"gen":1793634016726,"call":{"legs":[{"device":"a130…","role":"handover","replaces":"0e32…","gen":1793634016726,"hp":"…"},…],
       "takeover":true,"horn":{"candidates":[{"node":"horn-0.example.org","peer":"…","gen":1793634016726,"tokens":{…}}]}}}
→ 409 {"join_block":"handover_busy","error":"Ein anderes eigenes Gerät übernimmt den Anruf gerade – bitte kurz warten.","legs":[…]}
POST /api/calls/7927…/leave {"device":"0e32…","reason":"handover","by":"a130…","gen":1793634001234}
→ 200 {"ok":true,"stale":true}
POST /api/calls/7927…/promote {"device":"a130…","dev_class":"mobile"}
→ 200 {"ok":true,"call":{…},"horn":{"candidates":[…]}}
call.mod {"call_id":"7927…","chat_id":12,"action":"mute","device":"5cbb…","by":"","why":"handover"}
```

Tests: `tests/anrufe_uebergabe.py` (Server, mit Knoten-Registereintrag ohne echten Knoten), `tests/foederation_anrufe_raum.py`
(gen über drei Server, stale, `promote` über den führenden Server, `callee_device` der Kopie),
`tests/browser_horn_pingpong.js` (Web; über Knoten im Labor, `MESH=1` ohne Knoten).

## Anruf-Diagnose (2.5, `calldiag1`)

Clients melden während eines Anrufs Messwerte, damit sich Ruckeln über einen Knoten (z. B. Android → Knoten → iPhone)
nachvollziehen lässt. Je angenommener Meldung schreibt der Server genau eine Zeile ins Server-Log (`calldiag {…}`, per
`docker logs` zu sehen); derselbe Inhalt wird beim Admin gespeichert (Admin → Diagnose, Aufbewahrung einstellbar) – Konto nur als kurzer Hash, Anruf-ID gekürzt, keine Namen, keine
IP-Adressen. Admin-Schalter `calls.diag` (Anrufe → 1:1-Anrufe, Standard **an**); aus → `404` und kein Feature.

**Erkennen:** `GET /api/version` → `features` enthält `calldiag1`. Ohne das Feature nichts senden.

**Senden:** `POST /api/calls/diag` (angemeldet wie die übrigen Anruf-APIs: Sitzung bzw. App-Schlüssel/Gerätetoken,
Kopf `X-Saga: 1`), Body JSON ≤ 32 KB, **alle 30 s** während des Anrufs und **einmal beim Auflegen** (Web: `fetch` mit
`keepalive`). Gesendet wird nur, was seit der letzten Meldung neu ist.

```json
{"v": 1, "call": "<Anruf-ID wie in den Anruf-APIs>", "plat": "web|ios|mac|android|linux", "app": "<Version>",
 "path": "horn|p2p", "transport": "udp|tcp|tls|?", "node": "<Knoten-Host oder ''>",
 "samples": [{"t": 33000, "dir": "in|out", "src": "<kurze Kennung der Quelle, nie Name>", "rid": "l|m|h|''",
              "fps": 24, "h": 540, "kbps": 812, "lost": 3, "nack": 4, "pli": 1, "freeze": 1, "kf": 1, "rtt": 38,
              "qlr": "none|cpu|bandwidth|other|''", "enc": "<encoderImplementation|''>"}],
 "events": [{"t": 31000, "k": "layers|thermal|switch|quality|path|tx|ho-fail|play", "d": "<kurzer Text ≤ 120 Zeichen>"}]}
```

| Feld | Regel |
| --- | --- |
| `v` | `1` |
| `call` | 32 Hex-Zeichen; das Konto muss am Anruf beteiligt sein (wie `GET /api/calls/{id}`), sonst `404` – auch nach dem Auflegen (solange der Server den Anruf noch kennt) |
| `plat`, `path`, `transport` | genau einer der Werte oben |
| `app` | ≤ 40 Zeichen `[A-Za-z0-9._+-]` |
| `node` | ≤ 253 Zeichen Hostname/Adresse ohne Leerzeichen, `""` bei P2P |
| `samples` | ≤ 200; `t` ms seit Anrufbeginn (ganzzahlig ≥ 0), `dir` Pflicht; `src` ≤ 16 Zeichen `[A-Za-z0-9_-:.]`, `rid` `l`/`m`/`h`/`""` (nur `out`) |
| Zahlen | `fps h kbps lost nack pli freeze kf rtt` optional, Zahl ≥ 0 (kein Text, kein Bool); Zähler sind **Zuwächse seit der letzten Probe derselben Quelle**, `fps`/`h` aktuelle Werte, `kbps` Mittel seit der letzten Probe, `rtt` ms |
| `qlr`, `enc` | `qualityLimitationReason` (nur `out`), `encoderImplementation` ≤ 60 Zeichen |
| Geräte-CPU (2.5) | optional, Zahl ≥ 0, Zuwachs seit der letzten Probe: `out` – `qcpu`/`qbw` = ms, die der Kodierer durch CPU bzw. Bandbreite begrenzt war (`qualityLimitationDurations`), `encms` = mittlere Kodierzeit je Rahmen (ms, `totalEncodeTime`/`framesEncoded`), `fdrop` = Rahmen der Kamera, die nicht kodiert wurden (`media-source.frames` − `framesEncoded`; nur Schichten mit voller Bildrate); `in` – `fdrop` = `framesDropped`, `decms` = mittlere Dekodierzeit je Rahmen, `fzms` = Dauer der Standbilder (`totalFreezesDuration`). Werte 0 weglassen. Ältere Server verwerfen die Felder still. |
| Ton (2.5, Bugs-DB 2357) | optional `kind`: `"a"` = Ton-Spur, `"v"` bzw. fehlt = Bild (ältere Clients melden nur Bild). Zahlen nur mit `kind` `"a"`, ≥ 0: `pkts` = Pakete seit der letzten Probe, `alvl` = aktueller Pegel × 100 (`in`: `audioLevel` der Empfangsspur, `out`: der Quelle), `in` zusätzlich `aen` = Zuwachs `totalAudioEnergy` × 1000, `smp` = Zuwachs `totalSamplesReceived`, `conc` = Zuwachs `concealedSamples` (verdeckt: nichts zum Abspielen da); `kbps`, `lost`, `rtt` wie beim Bild. Ältere Server verwerfen die Felder still. |
| `events` | ≤ 100; `k` einer der Werte oben, `d` ≤ 120 Zeichen |

Unbekannte Felder werden verworfen (nicht geloggt). Falscher Typ/Wert → `400 {error}` (Feldname in Klammern),
zu groß → `413`, mehr als **1 Meldung je 15 s je Konto und Anruf** → `429 {retry_s: 15}` (Meldung verwerfen, nicht
wiederholen). Erfolg: `200 {"ok": true}`.

**Was das Web sendet** (Referenz `static/calls.js`, `diagRep`): je Quelle höchstens alle 5 s eine Probe aus den
ohnehin laufenden `getStats` – Empfang (`inbound-rtp`, Bild) je Spur (`src` = `v<Bein a|v|b><mid>` am Knoten, `p<Gerät>:<mid>`
direkt), Senden (`outbound-rtp`) je Simulcast-Schicht `rid` mit `qlr` und `enc`; Ton (`kind` `"a"`, Bugs-DB 2357) je
Empfangsspur, die schon Pakete bekam, und je Sendespur. Ereignisse: `play` (Wiedergabe eines Tonplatzes abgewiesen, `d` =
Stelle `neu`/`platz`/`direkt` und Fehlername, z. B. `neu:NotAllowedError`; höchstens alle 10 s je Stelle und Grund), `layers` (Belegung der
Plätze aus dem Knoten-Ereignis `layout`, z. B. `v est=1800 t0:m3@ab12 s1:p` = Bein, geschätzte kbit/s, Platz:Schicht+Tid
bzw. pausiert, Kennungspräfix; beim Platz, der gerade wechselte, ggf. `!Grund,Rate,Live-Zeit,wWartezeit` aus den
Slot-Feldern `why`/`src_kbit`/`live_ms`/`hold_ms`, z. B. `s0:l3@ab12!gone,31k,12.4s,w3s` – Gründe `budget`, `gone`
= Schicht nicht mehr live, `back` = Rückkehr nach der Hysterese, siehe `gjallarhorn/NODE.md`; beim Platz, für den der
Knoten gerade eine Probe mit Fülldaten begonnen oder beendet hat, `?Ergebnis[:Grund],Zielrate` aus den Slot-Feldern
`probe`/`probe_why`/`probe_kbit`, z. B. `s3:m3@ab12?fail:gcc,1599k`), `switch`/`path` (Knoten- bzw. Wegwechsel), `quality` (Wechsel der Anzeigefarbe mit
RTT/Verlust/Freezes im Fenster), `tx` (Sendestufe auf TCP/TLS, siehe „Senderate auf TCP/TLS“), `ho-fail` (2.5: „Hierher übernehmen“ im direkten Anruf an der Frist gescheitert – je Verbindung Gerätepräfix, `eigen`, `est`/`con`, Signal-/ICE-/DTLS-/Sammelzustand `s=`/`i=`/`d=`/`g=`, `rd` = Antwort gesetzt, Kandidaten je Typ eigene `l=` und erhaltene `r=` als Zahlen (`h`/`s`/`p`/`r`, Zusatz `6` IPv6, `m` mDNS), `w` = wartende Kandidaten, `n=` Weg; ohne Adressen; über einen Knoten `horn cur|kein Knoten verbunden`; Web ab Bug 2126 mit Präfix für die anderen Wege: `take-to` Begleitgerät → Hauptgerät an der Frist, `take-promo` Beförderung bzw. Ton-Bein gescheitert, `drop` eine Verbindung bricht während der Übernahme ab – ohne Präfix wie bisher das neue Gerät an der Frist). Apps zusätzlich `thermal` (z. B. `serious`). **Auswerten:** Stottern bei kleiner RTT
und ohne Verlust, aber mit `qcpu` > 0, steigendem `encms`/`decms` oder `fdrop` > 0 = Geräte-CPU, nicht Netz oder Knoten. Der Verlauf steht im Web außerdem im
Debug-Snapshot (`HKCalls.horn().diag`, `HKCalls.room().diag`).

**Anzeige „Empfangsqualität“ (alle Plattformen gleich):** Farbe aus RTT, Verlust und Freezes, aber über ein **gleitendes
Fenster von 30 s** (bzw. die bisherige Anrufdauer, wenn kürzer) – Verlust = Summe verloren / (verloren + empfangen),
Freezes je Minute über das Fenster, RTT = Median der Messungen im Fenster. Schwellen unverändert: rot ab RTT > 400 ms,
Verlust > 8 % oder > 3 Freezes/min, gelb ab > 200 ms, > 2 %, > 1/min. **Hysterese:** die Farbe wechselt erst, wenn zwei
Messungen (je 3 s) in Folge auf derselben Seite liegen (`static/horn.js` `QualityWin`, Tests `tests/horn_logik.js`).
Der Weg (UDP/TCP/TLS) bleibt die Beschriftung; der Tooltip nennt „Empfangsqualität“.

**Log-Zeile (Beispiel):** `calldiag {"acct":"97a3db31b4","call":"dda85e8179d9","plat":"android","app":"2.5.0","path":"horn","transport":"udp","node":"horn-1.example.org","n":[2,2],"samples":[…],"events":[…]}` –
`acct` ist stabil je Server und Konto (HMAC), sodass sich die Meldungen beider Seiten eines Anrufs über `call` zuordnen
lassen.

## Editor-Diagnose (2.5, `pmdiag1`, Tiptap-Umbau T6)

Während des Feldtests meldet der neue Web-Editor (Tiptap, `static/pm-diag.js`) **Round-Trip-Abweichungen**: Blöcke, die
niemand bearbeitet hat, deren gespeicherte Form aber von der geladenen abweichen würde – ein Hinweis auf eine Lücke im
Adapter (`docs/EDITOR-PM.md` „Diagnose“). Je angenommener Meldung eine Zeile `pmdiag {…}` im Server-Log; derselbe
Inhalt wird beim Admin gespeichert (Admin → Diagnose, Aufbewahrung einstellbar). Gemeldet werden nur Blocktyp, Feldpfad und Art – **nie** Inhalt, Text, Block-IDs,
Dateinamen oder Adressen. Admin-Schalter `editor.diag` (Einstellungen → Seiten → „Editor-Diagnose“, Standard **an**);
aus → `404` und kein Feature. Apps senden nichts (sie haben keinen Tiptap-Editor).

**Erkennen:** `GET /api/version` → `features` enthält `pmdiag1`. Ohne das Feature nichts senden.

**Senden:** `POST /api/diag` (Sitzung, Kopf `X-Saga: 1`; nur Konten, für die `editor_engine` = `tiptap` gilt, sonst
`403`), Body JSON ≤ 8 KB. Der Web-Client prüft beim Speichern (live: etwa 4 s nach einer Änderung), dedupliziert je
Sitzung und sendet **höchstens alle 60 s** bis zu 20 Einträge.

```json
{"v": 1, "mode": "save|live", "sv": 2, "av": "<Asset-Stand, optional>",
 "items": [{"t": "table", "p": "data.content[2][1]", "k": "pass|norm|fresh|err"}]}
```

| Feld | Regel |
| --- | --- |
| `v` | `1` |
| `mode` | `save` (Speichern per PATCH) oder `live` (gleichzeitig bearbeiten) |
| `sv` | Schema-Version des Editors (`HKPmSchema.VERSION`), 1–999 |
| `av` | optional, ≤ 40 Zeichen `[A-Za-z0-9._-]` (Asset-Stand `?v=`, ordnet Meldungen einem Stand zu) |
| `items` | 1–20; `t` Knotentyp (`[a-z][a-z0-9_]{0,23}` oder `?`), `p` Pfad ≤ 160 Zeichen aus Feldnamen (Bezeichner, sonst `*`) und Indizes `[n]` – keine Werte, `""` = ganzer Block |
| `k` | `pass` gespeicherte Form ≠ geladene (Durchreichung verloren), `norm` Normalform weicht über die erlaubten Abweichungen hinaus vom Original ab, `fresh` frisch aus dem Editor serialisiert ≠ Normalform, `err` Serialisieren schlug fehl |

Unbekannte Felder werden verworfen, doppelte Einträge zusammengefasst. Falscher Typ/Wert → `400 {error}`, zu groß →
`413`, mehr als **1 Meldung je 55 s je Konto** → `429 {retry_s: 55}`. Erfolg: `200 {"ok": true}`.

**Log-Zeile (Beispiel):** `pmdiag {"acct":"1bccea4132","mode":"save","sv":2,"av":"5c0827be4a","n":1,"items":[{"t":"table","p":"data.content[2][1]","k":"fresh"}]}` –
`acct` ist ein HMAC des Kontos (stabil je Server). Auswerten: `docker logs saga 2>&1 | grep '^pmdiag '`.

## Videos und große Dateien im Chat: saga-file/v2 (2.4, Etappe E2; große Dateien ab 2.5)

Verbindlicher Vertrag für iOS/iPadOS/macOS, Android, Linux und Web (Referenz: `static/chat-video.js`, `static/sw.js`,
Server `saga/chat_files.py`, Format `saga/file_v2.py`). Videos bis `limits.file_max` (`ATTACH_MAX_MB`, Standard 10 MB)
bleiben im bisherigen Format v1 (ein AEAD-Block, `POST /api/chats/{id}/files`) und funktionieren in allen Apps wie bisher.
Größere Videos gehen **nur** im neuen Format `saga-file/v2` (blockweise, wahlfreier Zugriff, fortsetzbarer Upload).
Ältere Apps zeigen sie als Anhang mit Namen; Öffnen schlägt dort fehl („Mit Saga 2.4 öffnen“). `MIN_APP` ändert sich
nicht – alles Neue wird über `limits.file2` ausgehandelt.

**Große Dateien (2.5):** Dasselbe gilt für jede andere Datei (PDF, Archiv, großes Bild …): über der v1-Grenze geht sie als
`saga-file/v2` (gleicher Upload, gleiche Felder `x: 2`, `cs`; ohne Poster, Dauer und Verkleinern; Bilder dürfen ein
Vorschaubild `th` wie bisher mitbringen). Der Server prüft beim v2-Upload keinen MIME-Typ. Empfänger speichern sie als
Strom (blockweise entschlüsseln, nie ganz im Speicher nötig); Bilder ohne `th` erscheinen als Datei-Anhang.

**v1-Grenze:** `limits.file_max`; in Chats mit Personen anderer Saga-Server (Chat-Objekt `fed: true` oder ein Mitglied mit
`remote: true`) **höchstens 10 MiB** (10485760), auch wenn der eigene Server `ATTACH_MAX_MB` höher hat – die Gegenstelle
nimmt v1 nur bis zu ihrer eigenen Grenze an. Darüber v2 bis `video_max`, darüber nicht senden (Hinweis).

### Fähigkeiten (`GET /api/chat/me`)

```json
"limits": {"file_max": 10485760, "file2": true, "video_max": 524288000, "upload_part": 8388608, "file2_cs": 262144,
           "uploads_max": 2, "quota": 4294967296, "used": 123456789, "…": "…"}
```

- `file2: true` = der Server kann saga-file/v2 (Upload in Teilen, Range, Medien-Token). Fehlt das Feld (Server 2.3):
  nur v1 bis `file_max` anbieten.
- `video_max` = größte **Klartext**-Größe einer v2-Datei, Video oder nicht (Admin: Einstellungen → Chats → „Größte Datei im
  Chat (MB)“, Schlüssel `chat_video_max_mb`, sonst `VIDEO_MAX_MB`, Standard 500).
- `upload_part` = höchstens so viele Bytes je `PUT`. `file2_cs` = Blockgröße (in 2.4 immer 262144).
- `quota`/`used` = Chat-Speicher des Kontos in Bytes (Standard 4096 MB, Admin änderbar); laufende Uploads zählen mit
  ihrer vollen Größe. Anzeigen als „Chat-Speicher: 1,2 von 4 GB“.
- Chats über Servergrenzen: Chat-Objekt `big_files` (`true`, wenn alle beteiligten Server `chatfile2` können). Bei
  `false` (Gegenüber hat Saga 2.3) nur Anhänge bis zur v1-Grenze anbieten, sonst Hinweis „Der Server des Gegenübers kann
  große Dateien noch nicht“. Der Server prüft es ohnehin (`409` beim Anlegen des Uploads und beim Senden).

### Absender: Poster, Metadaten, „optimiert 720p“

- **Poster** erzeugt das Absender-Gerät: Bild bei 1 s (bzw. 10 % der Dauer), längste Seite 320 px, JPEG, **≤ 30 KB**.
  Es geht wie ein Vorschaubild als **v1-Anhang** mit eigenem Schlüssel hoch (`th`, wie bei Bildern seit 2.1) – auch
  ältere Apps können es so zeigen.
- **Standard auf dem Handy: „optimiert 720p“** (H.264/HEVC, lange Seite 1280, kurze 720, ~2,5 Mbit/s, AAC 128 kbit/s,
  `moov` vorn/faststart), „Original“ wählbar. iOS `AVAssetExportSession` (`shouldOptimizeForNetworkUse = true`), Android
  Media3 `Transformer`. Web: nur wo der Browser MP4 aufnehmen kann (MediaRecorder), sonst Original mit Hinweis. Höchstens
  ein Export gleichzeitig, bei `thermalState >= .serious` pausieren.
- Ist das (optimierte) Video größer als `file_max`: saga-file/v2. Größer als `video_max`: nicht senden (Hinweis).

Nachrichteninhalt (verschlüsselt, `body.files[]`; neue Felder, ältere Apps ignorieren sie):

```json
{"id": "Q1w2E3r4T5y6U7i8O9p0AsDf", "k": "<B64 32 Bytes K>", "n": "Urlaub.mp4", "m": "video/mp4", "s": 187654321,
 "x": 2, "cs": 262144, "dur": 83.4, "w": 1280, "h": 720, "rot": 0, "fs": true,
 "th": {"id": "Zx9…", "k": "<B64>", "m": "image/jpeg", "w": 320, "h": 180, "s": 21877}}
```

| Feld | Bedeutung |
|---|---|
| `x` | Format: fehlt oder `1` = v1 (ein Block, wie bisher); `2` = saga-file/v2. Größere Werte: „Mit einer neueren Saga-Version öffnen“ |
| `s` | Größe des **Klartexts** (Bytes). Blob-Größe = `48 + s + 16 · N`, `N = max(1, ⌈s / cs⌉)` |
| `cs` | Blockgröße (nur bei `x: 2`; 262144) |
| `dur`, `w`, `h`, `rot` | Dauer in Sekunden (eine Nachkommastelle), Abmessungen des Videos, Drehung (0/90/180/270) |
| `fs` | Hinweis: `moov` liegt vorn (faststart). Nur fürs Vorladen; `false` ist kein Fehler (ein Roundtrip mehr) |
| `th` | Poster wie Vorschaubilder (v1-Anhang, eigener Schlüssel) |

In der Chatliste **nur das Poster** (lazy, in Anzeigegröße dekodiert) mit Dauer und Abspiel-Symbol – **nie** ein Player
je Zelle. Der Player entsteht erst beim Antippen (ein gemeinsamer Player).

### Format saga-file/v2

```
Blob    = Kopf(48 B) || Block_0 || … || Block_{N-1}
Kopf    = "SGF2" || u8 2 || u8 0 || u16 0 || u32 cs || u32 0 || u64 s || prefix(16 B, zufällig) || 8 × 0x00   (big-endian)
Block_i = crypto_aead_xchacha20poly1305_ietf_encrypt(plain[i·cs .. (i+1)·cs), AD_i, nonce_i, K)        (Länge ≤ cs + 16)
nonce_i = prefix(16 B) || u64_be(i)
AD_i    = LP("saga-file/v2", u64_be(i), u64_be(N), u32_be(cs), u64_be(s), u8(i == N-1 ? 1 : 0))
LP      = je Feld u32_be(Länge) || Bytes (wie saga-chat/v1)
```

- `K` (32 B) neu je Datei, nur in `files[].k`. Eine leere Datei hat einen Block (nur das Tag, 16 B).
- Klartext-Bereich `a..b` → Blöcke `i = a / cs` bis `j = b / cs` → Ciphertext-Bytes `48 + i·(cs+16)` bis
  `min(48 + (j+1)·(cs+16), Blob-Größe) − 1`. Entschlüsseln je Block, dann zuschneiden.
- Jeder Block prüft `i`, `N`, `cs`, `s` und die Endmarke: vertauschte, fehlende oder angehängte Blöcke und ein falscher
  Kopf schlagen fehl. **Nie** Klartext eines Blocks ausgeben, dessen Tag nicht stimmt.
- Testvektoren (CI-Pflicht in jeder App): `tests/vectors/file_v2.json`. Klartext je Fall `plain[k] = k mod 251`; geprüft
  werden Kopf, AD/Nonce des ersten und letzten Blocks, Blockanfänge/-enden und SHA-256 des ganzen Blobs, dazu
  `reject` (muss scheitern) und `ranges` (Bereich → Blöcke). Gegenproben: `tools/file_vectors_v2.py`, `.mjs`.

### Upload (fortsetzbar)

1. Anlegen – liefert die Upload-Kennung (= spätere Datei-Kennung):

   ```
   POST /api/chats/{cid}/uploads        {"size": <Blob-Größe>, "fmt": 2}
   200 {"upload": "Q1w2…", "offset": 0, "size": 187700000, "part_max": 8388608, "expires": 1760999999.0,
        "url": "/api/chat/uploads/Q1w2…"}
   ```

   `400` Größe passt zu keinem v2-Blob · `409` Server des Gegenübers ohne chatfile2 · `413` größer als `video_max` oder
   Chat-Speicher voll (Text in `error`) · `429` mehr als `uploads_max` gleichzeitig bzw. zu schnell.
2. Teile senden, **nur fortlaufend** (Kopf und Blöcke wie oben, Teilgrenzen beliebig, höchstens `part_max`):

   ```
   PUT /api/chat/uploads/{id}
   Content-Range: bytes 0-8388607/187700000
   Content-Type: application/octet-stream          (+ Anmeldung wie immer, X-Saga: 1)
   200 {"offset": 8388608, "done": false}          Upload-Offset: 8388608
   …
   200 {"id": "Q1w2…", "size": 187700000, "fmt": 2, "offset": 187700000, "done": true}     (letzter Teil)
   ```

   `409 {"error": …, "offset": n}` falsche Stelle oder ein anderer PUT läuft gerade (dann ab `n` weiter; `error` ist nur
   Text, maßgeblich ist `offset`) ·
   `400` Content-Range/Content-Length passen nicht, unvollständiger Teil, beim Abschluss falscher Kopf (der Upload ist
   dann verworfen) · `413` Teil zu groß · `404` Upload unbekannt, abgelaufen (24 h) oder abgebrochen.
3. **Fortsetzen** nach Netzabbruch oder App-Neustart: `HEAD /api/chat/uploads/{id}` → `204` mit `Upload-Offset` und
   `Upload-Length`; ab `Upload-Offset` weiter (auch mitten im Block – die Verschlüsselung ist deterministisch, die App
   erzeugt die Bytes ab jeder Stelle neu). Ist der Upload schon fertig (Antwort verpasst): `204` mit
   `Upload-Done: 1` und `Upload-Offset = Upload-Length` – Datei-Kennung = Upload-Kennung.
   Dafür merkt sich die App **K, prefix, Datei-Pfad und Upload-Kennung** im geschützten Speicher (Schlüsselbund,
   EncryptedSharedPreferences, libsecret) bis zum Senden der Nachricht; danach löschen.
4. Abbrechen: `DELETE /api/chat/uploads/{id}`. Danach wie bisher `POST /api/chats/{cid}/messages` mit
   `files: [id, th.id]`.

Im Container nimmt saga-media die Teile an und schreibt sie direkt auf die Platte (keine Bytes durch Python); ohne
saga-media antwortet Python mit genau denselben Codes.

### Abruf mit Range und Medien-Token

- `GET /api/chat/files/{fid}` mit `Range: bytes=a-b` → `206` mit `Content-Range`, `Accept-Ranges: bytes`, `ETag: "<fid>"`
  (unveränderlich), `If-Range` wird beachtet; `bytes=-n` (Ende) geht, mehrere Bereiche nicht (dann nur der erste bzw.
  `multipart/byteranges` ohne saga-media – nicht verwenden). Hinter dem Ende → `416`. Die App fordert nur die Blöcke an,
  die der Player braucht (Kopf einmal: `bytes=0-47`).
- **Kürzere Antwort möglich**: Liegt der Anhang bei einem anderen Server und fehlt der Bereich noch, holt der eigene
  Server ihn erst; ohne saga-media liefert er dann höchstens 8 MiB je Antwort (`Content-Range` beachten, Rest neu anfordern).
- **Medien-Token** für lange Wiedergaben (die Berechtigung hängt so nicht an einem wechselnden Cookie):

  ```
  POST /api/chat/files/{fid}/token          (Anmeldung wie immer, X-Saga: 1)
  200 {"token": "m1.eyJ…", "expires": 1761000900, "ttl": 900}

  GET /api/chat/files/{fid}
  Range: bytes=48-1310847
  X-Saga-Media-Token: m1.eyJ…                (kein Cookie, kein X-Saga nötig)
  ```

  Gilt nur für diese Datei und diese Anmeldung (Konto, Passwort-Stand, Gerät). Bei `401` ein neues Token holen. Jede
  Abfrage prüft Konto und Mitgliedschaft neu; saga-media merkt sich eine Erlaubnis höchstens 60 s – Entzug (Nachricht
  gelöscht, Mitglied entfernt, Passwort geändert, Gerät abgemeldet) wirkt also spätestens nach 60 s.

### Wiedergabe je Plattform

Gemeinsam: Ciphertext blockweise holen (Range, mit Token), Block entschlüsseln, Klartext an den Player – **kein**
Komplett-Download, Klartext nie auf die Platte (außer beim ausdrücklichen Speichern). Ciphertext-Cache je App
(LRU, Standard 512 MB, getrennt vom Bildcache). Mobilfunk: kein Autoplay, nur Poster vorab.

**iOS/macOS** – `AVURLAsset` mit eigenem Schema und `AVAssetResourceLoaderDelegate`:

```swift
let asset = AVURLAsset(url: URL(string: "saga-media://\(file.id)")!)
asset.resourceLoader.setDelegate(loader, queue: loaderQueue)          // ein gemeinsamer AVPlayer
// loader: resourceLoader(_:shouldWaitForLoadingOfRequestedResource:) -> true
if let info = req.contentInformationRequest {
    info.contentType = UTType(mimeType: file.m)?.identifier ?? UTType.mpeg4Movie.identifier
    info.contentLength = Int64(file.s)                                 // Klartext-Größe
    info.isByteRangeAccessSupported = true
}
if let d = req.dataRequest {
    let a = d.currentOffset, b = d.requestsAllDataToEndOfResource ? file.s - 1 : d.requestedOffset + Int64(d.requestedLength) - 1
    // Blöcke a/cs ... min(b, a + 4 MiB)/cs: Ciphertext-Range holen (URLSession, X-Saga-Media-Token), je Block
    // crypto_aead_xchacha20poly1305_ietf_decrypt(AD_i, nonce_i), zuschneiden -> d.respond(with:), dann req.finishLoading()
}
```

`preferredForwardBufferDuration` 20 s (Mobilfunk 10 s). Speichern: blockweise in eine Temp-Datei
(`NSFileProtectionComplete`), dann `PHAssetCreationRequest` (nur `addOnly`) bzw. „In Dateien sichern“, Temp-Datei sofort
löschen. macOS: `NSSavePanel` als Strom.

**Android** – Media3 ExoPlayer mit eigenem `DataSource` über einem Ciphertext-`CacheDataSource`:

```kotlin
class SagaFileDataSource(private val f: FileMeta, private val ct: DataSource /* CacheDataSource -> OkHttp mit Token */) : BaseDataSource(true) {
    override fun open(spec: DataSpec): Long {            // spec.position/length = Klartext
        pos = spec.position; end = if (spec.length == C.LENGTH_UNSET.toLong()) f.s - 1 else pos + spec.length - 1
        head = readCipher(0, 47); return end - pos + 1   // Kopf einmal, pruefen (SGF2, cs, s)
    }
    override fun read(buf: ByteArray, off: Int, len: Int): Int {
        if (pos > end) return C.RESULT_END_OF_INPUT
        val i = pos / f.cs; val block = blockCache.getOrPut(i) { decryptBlock(i, readCipher(48 + i * (f.cs + 16), …)) }
        val n = minOf(len.toLong(), block.size - (pos - i * f.cs), end - pos + 1).toInt()
        System.arraycopy(block, (pos - i * f.cs).toInt(), buf, off, n); pos += n; bytesTransferred(n); return n
    }
}
```

`DefaultLoadControl` 15–30 s, eine Player-Instanz. Speichern: `MediaStore.Video` mit `IS_PENDING = 1`, entschlüsselt als
Strom schreiben, danach `IS_PENDING = 0` (ab Android 10 ohne Berechtigung).

**Linux (GTK 4)** – `Gtk.MediaFile.new_for_input_stream()` mit eigenem `Gio.InputStream` + `Gio.Seekable` (PyNaCl je
Block):

```python
class SagaStream(Gio.InputStream, Gio.Seekable):
    def do_read_fn(self, buf, cancellable):             # buf: Puffer, liest ab self.pos
        i = self.pos // cs; blk = self.block(i)          # Ciphertext 48 + i*(cs+16) .. holen (httpx, Token), entschluesseln
        n = min(len(buf), len(blk) - (self.pos - i * cs)); buf[:n] = blk[self.pos - i * cs:][:n]; self.pos += n; return n
    def do_seek(self, offset, type_, cancellable): …  # SEEK_SET/CUR/END auf Klartext-Positionen
    def do_can_seek(self): return True
```

Fallback ohne GL (siehe Klingelton in `calls.py`): GStreamer `appsrc` mit `stream-type=random-access` (Signal
`seek-data`), sonst „Im Standard-Player öffnen“ über eine private Temp-Datei (0600, beim Beenden gelöscht, mit Hinweis).
Speichern: `Gtk.FileDialog` und Entschlüsselung als Strom.

**Web** – Service Worker (`static/sw.js`): Seite meldet die Wiedergabe mit `postMessage({op:'media', id, fid, key, size,
cs, m, token})` an, `<video src="/_m/<id>">`; der Service Worker beantwortet Range-Anfragen mit 206 und entschlüsselt
blockweise (Strom). Ohne Service Worker: bis 100 MB als Blob, sonst nur „Herunterladen“. Speichern: `showSaveFilePicker`
als Strom, sonst Download-Strom über den Service Worker (`/_m/<id>?dl=1`), zuletzt Blob (≤ 500 MB).

### Grenzen und Antworten (Übersicht)

| Was | Grenze | Antwort |
|---|---|---|
| Video (Klartext) | `video_max` (Standard 500 MB) | `413` beim Anlegen |
| Chat-Speicher je Konto | `quota` (Standard 4096 MB, inkl. laufender Uploads) | `413` |
| gleichzeitige Uploads | `uploads_max` (2) | `429` |
| Teil je PUT | `upload_part` (8 MiB) | `413` |
| Upload offen | 24 h, danach entfernt | `404` |
| Föderation mit Saga 2.3 | nur bis `file_max` | `409` (Chat-Objekt `big_files: false`) |
| Medien-Token | 15 min, Entzug ≤ 60 s | `401` → neues Token |
## Gelesen-Bestätigungen und Online-Status (2.4)

Verbindlicher Vertrag für iOS/iPadOS/macOS, Android und Linux (Web: `static/chat.js`, Server: `saga/chat_status.py`).
„Wie WhatsApp“: **standardmäßig an**, je Konto getrennt abschaltbar, **gegenseitig** (wer etwas abschaltet, sendet es
nicht und sieht es bei anderen auch nicht). Nur neue Endpunkte und optionale Felder – ältere Apps merken nichts,
`MIN_APP` ändert sich nicht. Föderiert: `APP-API-FED.md`, Abschnitt 11.

### Erkennen, ob der Server es kann

`GET /api/chat/me` liefert zusätzlich (ältere Server nicht → Funktion ausblenden):

```json
{"privacy": {"receipts": true, "online": true}, "features": ["receipts", "online"],
 "status_limits": {"receipt_gap": 2.0, "presence_ttl": 90, "presence_users": 50, "last_round": 300}, "…": "…"}
```

Chats über Servergrenzen (`v: 2`) tragen in `/api/chats` und `/api/chats/{id}` zusätzlich `receipts_ok` und `online_ok`:
`false` = der andere Server (Saga 2.3) kann es nicht → keine Bestätigung versiegeln, keinen Online-Status anzeigen.
Lokale Chats haben die Felder nicht (= `true`).

### Einstellungen

- `GET /api/chat/privacy` → `{"receipts": true, "online": true}`
- `PUT /api/chat/privacy` mit `{"receipts": false}` und/oder `{"online": false}` → neuer Stand (400 bei anderen Typen).
  Live-Ereignis `chat.privacy {receipts, online}` an die eigenen anderen Geräte/Tabs.
- Texte (de): „Gelesen-Bestätigungen senden“ – „Aus: Andere sehen nicht, ob du ihre Nachrichten gelesen hast – und du
  siehst es bei ihnen auch nicht.“ · „Online-Status zeigen“ – „Aus: Deine Chat-Partner sehen nicht, ob und wann du
  zuletzt online warst – und du siehst es bei ihnen auch nicht.“ (alle fünf Sprachen in `saga/i18n/*.json`).
- `receipts: false`: Der Server zieht alle eigenen Bestätigungen zurück (auch über Servergrenzen), nimmt keine neuen an
  (`receipt: "off"`) und liefert keine fremden mehr (`enabled: false`). `online: false`: niemand sieht den eigenen
  Status, Abfragen liefern `enabled: false` und nichts.

### Format (Ende-zu-Ende)

Eine Bestätigung sagt „gelesen bis Nachricht `id` (Position `n`)“. `n` ist die Reihenfolge, die alle Teilnehmer gleich
sehen: in lokalen Chats `seq`, in Chats über Servergrenzen `fseq` (Reihenfolge des Heims).

```
body   = JSON-Text {"id": "<msg_id, 32 hex>", "n": <int>, "ts": <ms seit 1970>}     (genau dieser Text wird signiert)
sig    = sign_detached(LP("saga-chat/v1/receipt", str(chat_id), benutzername, geraet, body), device_sign_sk)    lokal
       = sign_detached(LP("saga-chat/v2/receipt", chat_ref, handle, geraet, body), device_sign_sk)             v2
inner  = JSON-Text {"v": 1, "dev": "<geraet>", "body": body, "sig": B64(sig)}
sealed = B64(crypto_box_seal(inner, backup_pub des Gegenübers))          je anderem Mitglied eines
```

Versiegelt wird für den **Backup-Schlüssel** jedes anderen Mitglieds (alle Geräte eines Kontos haben `backup_sk`) –
eine Bestätigung je Person, nicht je Gerät. Testvektoren (Pflicht in der CI jeder App): `tests/vectors/receipts.json`
(Erzeugen/Prüfen `tools/receipt_vectors.py`, Gegenprobe libsodium.js `tools/receipt_vectors.mjs`). Web:
`sealReceipt`, `openReceipt`, `verifyReceipt`, `receiptMsg` in `static/chat-crypto.js`; Python: `tests/chatlib.py`.

### Senden

Zusammen mit dem Lese-Zeiger: `POST /api/chats/{id}/read` mit `{"seq": <wie bisher>, "receipt": {"keys": {…}}}`.

- `keys`: lokal `"backup:<benutzername>"`, v2 `"backup:<handle>"` → `sealed`, für jedes andere Mitglied mit
  Chat-Schlüsseln. Schlüssel lokal aus `GET /api/chats/{id}/recipients` (`backup_pub`, vorher `backup_sig` prüfen wie
  beim Senden), v2 aus `GET /api/chat/v2/keys` (selbst geprüft; bei TOFU `reject`/`block` weglassen). Höchstens 50
  Einträge, je 112–2048 Zeichen; Unbekannte (keine Mitglieder, man selbst) ignoriert der Server.
- **Wann:** nur wenn der Chat wirklich sichtbar ist (App bzw. Tab im Vordergrund, Chat offen – wie beim Lese-Zeiger),
  die neueste Nachricht mit Position **nicht von dir** ist und ihr `n` größer als das zuletzt bestätigte.
  Höchstens **eine je Chat und 2 s** (`status_limits.receipt_gap`; nachziehen statt verwerfen). Nicht bei
  Nachrichtenanfragen (`request`), schreibgeschützten Chats, `receipts_ok: false` oder eigener Einstellung aus.
- Antwort wie bisher plus `receipt`: `"ok"` · `"off"` (eigene Einstellung aus) · `"none"` (niemand zu benachrichtigen,
  Anfrage noch offen, schreibgeschützt – nicht wiederholen) · `"rate"` (mehr als 120 je Minute – später erneut) ·
  `"bad"` (Form falsch). Ohne `receipt` im Body bleibt `/read` Byte für Byte wie bisher.

### Empfangen und anzeigen

- Beim Öffnen eines Chats: `GET /api/chats/{id}/receipts` →
  `{"chat_id": 7, "enabled": true, "receipts": [{"from": "bert", "sealed": "…"}]}` (v2 zusätzlich `"handle"`; `from` ist
  dann der Benutzername bzw. Prinzipal `@~x@host` wie in `members[].username`). Je anderem Mitglied nur die neueste.
  Eigene Einstellung aus → `enabled: false`, leer.
- Live: `chat.receipt {"chat_id": 7, "receipts": [{"from", "handle"?, "sealed"}]}` – je Chat gebündelt (höchstens ein
  Ereignis je 2 s mit allen neuen). Sind es mehr als 8 (große Gruppe), kommt nur `{"chat_id": 7, "receipts": [],
  "more": true}` – dann, falls der Chat offen ist, `GET …/receipts` holen.
- Öffnen mit `backup_pk/backup_sk`, dann **prüfen**: Gerät `dev` muss ein geprüftes Gerät von `from` sein (lokal: Geräte
  aus `/recipients` mit gültigem Zertifikat; v2: Geräte aus den geprüften v2-Schlüsseln von `handle`), Signatur mit
  `chat_id`/`chat_ref` und Benutzername/Handle wie oben. Nicht prüfbar → ignorieren. Je Person nur das größte `n` merken.
- **Haken an eigenen Nachrichten:** `⏳` wird zugestellt (`fstate: "pending"`) → `✓` zugestellt (beim Server bzw. Heim
  angekommen) → `✓✓` gelesen (`n` der Bestätigung ≥ Position der Nachricht). Direkt-Chat: `✓✓`, sobald das Gegenüber
  bestätigt hat. Gruppen: `✓✓`, wenn alle anderen bestätigt haben, sonst `✓` bzw. `✓✓` mit Zähler; Tippen öffnet
  „Gelesen von“ (Name + Zeit aus `ts`) mit dem Hinweis „Wer Gelesen-Bestätigungen abgeschaltet hat, erscheint hier nicht.“
- Position eigener Nachrichten in v2-Chats: `fseq` aus der Antwort von `POST …/messages` bzw. – war sie ausstehend – aus
  dem Live-Ereignis `chat.message`, das die Zustellung meldet (enthält jetzt `fseq`).
- Der Server sieht nur, **dass** es eine Bestätigung gibt (und wann), nicht bis wohin. Der Lese-Zeiger `last_read`
  (Ungelesen-Zähler, Benachrichtigungen) bleibt wie bisher auf dem eigenen Server.

### Online-Status

- Nur für Personen mit einem gemeinsamen, angenommenen Chat. Abo: `POST /api/chat/presence` mit
  `{"users": ["bert", "@~abcdefghijklmnop@b.example"]}` (Benutzernamen bzw. Prinzipale aus `members[].username` /
  `peer.username`, höchstens 50, höchstens 30 Abfragen je Minute) →

  ```json
  {"enabled": true, "ttl": 90, "users": {"bert": {"online": true, "last": null},
                                          "@~abcdefghijklmnop@b.example": {"online": false, "last": 1792449900.0}}}
  ```

  `last` = „zuletzt online“ (Unix-Sekunden, auf 5 Minuten abgerundet, `null` = unbekannt). Fehlt eine Person: kein
  Status (kein gemeinsamer Chat, abgeschaltet oder noch unbekannt) – nichts anzeigen.
  Seit 2.6 (`userstatus1`) zusätzlich `status` mit dem eigenen Status der Personen – auch bei `enabled: false`
  (Abschnitt „Eigener Status“ → „Anzeige bei anderen“).
- Nur abonnieren, was **sichtbar** ist (offener Direkt-Chat, sichtbare Direkt-Chats der Liste), alle **60 s** erneuern,
  solange sichtbar; beim Verlassen `{"users": [...], "leave": true}` (optional – das Abo läuft nach `ttl` aus).
- Live: `chat.presence {"username": "bert", "online": true|false, "last": <zahl>|null}` nur an Konten mit laufendem Abo.
  `online: false` mit `last: null` = Status nicht mehr verfügbar (Person hat ihn abgeschaltet) → entfernen.
- Personen anderer Server: Der eigene Server fragt beim Server der Person nach; die erste Antwort kann leer sein (z. B.
  gleich nach dem Annehmen einer Anfrage) – dann eine Minute lang alle 10 s erneut fragen, danach im 60-s-Takt.
- Online = mindestens eine Live-Verbindung (`/api/events`), offline 30 s nach der letzten (Server-Einstellung
  `CHAT_OFFLINE_GRACE`). Apps halten die Live-Verbindung wie bisher nur im Vordergrund. Anzeige: „online“ bzw.
  „zuletzt online vor 5 Minuten“ (relativ, gerundet).
- Kein Verlauf: Der Server speichert je Konto nur „zuletzt online“ im 5-Minuten-Raster, nirgends für Admins sichtbar.

### Beispiele

```http
POST /api/chats/7/read
{"seq": 812, "receipt": {"keys": {"backup:bert": "u3J…", "backup:cora": "kQ9…"}}}
→ 200 {"ok": true, "last_read": 812, "unread": 0, "receipt": "ok"}

GET /api/chats/7/receipts
→ 200 {"chat_id": 7, "enabled": true, "receipts": [{"from": "bert", "sealed": "pT1…"}]}

PUT /api/chat/privacy
{"online": false}
→ 200 {"receipts": true, "online": false}
```

## Anmeldenamen, Medien-Token, Versionen (2.4, Testrunde)

- **Anmeldenamen anderer Konten:** Personensuche (`GET /api/share/targets`, `GET /api/chat/people`), Freigaben
  (`GET/PUT/DELETE /api/notes/{id}/shares`, Feld `target` bei `type: user`), `GET /api/shared` (`owner.username`),
  Kommentare, Benachrichtigungen (`actor.username`), Anwesenheit und Versionen liefern für andere lokale Konten einen
  pseudonymen Handle (`~` + 16 Zeichen `[a-z2-7]`) statt des Anmeldenamens; `name` ist Anzeigename, öffentlicher Name
  oder derselbe Handle. Das eigene Konto (`me: true`) kommt unverändert. Apps behandeln das Feld wie bisher als
  undurchsichtige Kennung: `PUT/DELETE …/shares`, `POST /api/chats` (`user`, `members`) und
  `POST /api/chats/{id}/members` (`user`) nehmen den Handle oder den Benutzernamen. Chat-Mitglieder
  (`members[].username`, `sender.username`) und Anruf-Teilnehmer bleiben Anmeldenamen (Chats v1 und saga-call v1 binden
  Schlüssel und Signaturen daran); neu ist `members[].ref` (derselbe Handle wie in der Personensuche) zum Abgleich.
  Apps sollten den Anmeldenamen anderer nicht anzeigen.
- **Sicherheitsrunde 2 (Orakel geschlossen):**
  - Personensuche trifft andere Konten nur noch über Anzeigenamen (nicht, wenn er gleich Anmeldename/E-Mail ist),
    öffentlichen Namen, den genauen Handle und – solange der Admin-Schalter „Suche nach Anmeldename“ an ist (Standard) –
    den **genauen** Anmeldenamen. Kein Präfix des Anmeldenamens mehr; die Reihenfolge hängt nicht mehr vom Anmeldenamen ab.
  - Ist der Schalter aus, nehmen `PUT …/shares`, `POST /api/chats` (`user`, `members`) und `POST /api/chats/{id}/members`
    einen Benutzernamen nur noch für Personen, mit denen man schon einen Chat hat bzw. an die man schon geteilt hat;
    sonst dieselbe Antwort wie für ein unbekanntes Konto (404 bzw. 400). Der Handle geht immer. Apps senden ohnehin die
    Kennung aus der Personensuche – keine Änderung nötig.
  - `GET /api/chat/keys?users=` nimmt Benutzernamen **oder Handles** (`~…`) und liefert nur noch das eigene Konto und
    Personen mit einem gemeinsamen Chat (auch früher). Die Antwort steht unter der angefragten Kennung (Handle bleibt
    Handle); `null` = noch keine Chats eingerichtet. Unbekannte, gesperrte und noch fremde Konten fehlen gleichermaßen
    (bis 2.3 auch Konten, mit denen man einen Chat beginnen darf). Apps holen Schlüssel erst für Chat-Mitglieder bzw.
    Anruf-Gegenüber – das bleibt so; Schlüssel vor dem Anlegen eines Chats gibt es nicht mehr.
  - **Bekannte Grenze (Chats v1):** Wer mit einem Konto einen Chat beginnen darf, bekommt beim Anlegen des
    Direkt-Chats bzw. der Gruppe dessen Anmeldenamen in `members[].username` – auch bevor das Gegenüber geantwortet hat.
    Das ist nötig: Geräte-Zertifikate (`saga-chat/v1/device`), Zusatzdaten und Signatur jeder Nachricht
    (`saga-chat/v1/msg`, `…/sig`), die Sicherheitsnummer und saga-call v1 enthalten den Anmeldenamen, und schon die
    erste Nachricht lässt sich nur mit den so geprüften Geräteschlüsseln des Gegenübers verschlüsseln. Lokale
    Direkt-Chats kennen keine Annahme (anders als Chats über Servergrenzen mit Handles, v2). Eine Bindung an den Handle
    für neue lokale Chats bräuchte neue Zertifikate von allen Geräten (2.3-Apps erzeugen sie nicht) und ist für eine
    spätere Version vorgemerkt.
- **Unterzeile `sub` (Linux-Runde 2):** `GET /api/share/targets` und `GET /api/chat/people` liefern je Person `sub`
  (öffentlicher Name, sonst Handle `~…`, leer, wenn `name` schon der Handle ist), `members[]` in Gruppen-, freien und
  Seiten-Chats ebenso. Nie der Anmeldename. Apps zeigen `sub` unter dem Namen, damit sich Gleichnamige unterscheiden.
- **Kontakte (2.5, `contacts1`):** `GET /api/chat/contacts`, `DELETE /api/chat/contacts/{ref}`; `GET /api/chat/people`
  stellt passende Kontakte vorne in `users`/`remote` (`contact: true`). Vertrag: `docs/APP-API-CHAT.md` Abschnitt 7.
- **Öffentlicher Name:** `PUT /api/account/public-name` lehnt den eigenen Anmeldenamen ab (400 bzw. `ok: false` bei
  `check`); `GET` meldet `is_login: true`, wenn ein früher gewählter Name dem Anmeldenamen entspricht (Hinweis zeigen).
- **Zweiter Faktor entfernen:** `DELETE /api/account/totp` und `DELETE /api/account/passkeys/{id}` verlangen eine
  Bestätigung über `POST /api/account/security/confirm` (höchstens 5 Minuten alt); eine frische Anmeldung allein reicht
  nicht mehr. Sonst `403 {reauth: true}` – wie bisher bestätigen und wiederholen.
- **Zweiter Faktor hinzufügen, neue Wiederherstellungscodes (2.4, M3b):** `POST /api/account/passkeys/options`,
  `POST /api/account/passkeys`, `POST /api/account/totp/setup`, `POST /api/account/totp/confirm` und
  `POST /api/account/recovery` verlangen dieselbe Bestätigung, sobald das Konto schon einen Passkey oder eine
  Authenticator-App hat. Nur die Ersteinrichtung (noch kein zweiter Faktor) geht weiter mit frischer Anmeldung bzw.
  Passwort. Apps müssen deshalb auch beim **Hinzufügen** mit `403 {reauth: true}` rechnen: Bestätigungsdialog zeigen
  (`methods` aus `GET /api/account/security`), `POST /api/account/security/confirm`, dann den abgewiesenen Schritt
  wiederholen (auch den zweiten Schritt `POST /api/account/passkeys` mit derselben `credential` – die Challenge bleibt
  gültig). Ein Passkey oder eine Authenticator-App, die erst in dieser Sitzung bzw. nach dieser Anmeldung angelegt
  wurde, bestätigt nichts (`403` mit Text); `methods` und `POST /api/account/security/options` bzw.
  `/api/chat/reauth/options` bieten solche Faktoren gar nicht erst an. Ältere Server: kein `403` beim Hinzufügen.
- **Ein Feld „Passwort oder Code“ (2499):** `POST /api/account/security/confirm` und `POST /api/chat/reauth` nehmen
  neben `password`, `code` und `passkey` auch `{secret}`: Der Server prüft 6 Ziffern bei einem Konto mit
  Authenticator-App erst als Code, dann als Passwort, sonst nur als Passwort (wie die OAuth-Zustimmung). Damit geht auch
  ein Passwort aus 6 Ziffern (z. B. LDAP). Ein falscher Wert zählt bei beiden Sperren je einmal. `code` und `password`
  verhalten sich unverändert. Ältere Server kennen `secret` nicht (`403`, dann wie bisher `code`/`password` schicken).
- **Nextcloud-Blöcke:** Im Seiteninhalt (`GET /api/notes/{id}`) und im Status (`GET /api/notes/{id}/nc`) steht als
  `author` fremder Blöcke der Handle; `?a=` beim Abruf und das Zurückspeichern nehmen ihn an. Eigene Blöcke behalten den
  eigenen Namen (Vergleich mit dem eigenen Konto wie bisher).
- **Medien-Token:** `POST /api/chat/files/{fid}/token` liefert `m2.…` (verschlüsselt, nicht lesbar). Weiter nur als
  Kopf `X-Saga-Media-Token` verwenden.
- **Versionen:** `POST /api/notes/{id}/versions/checkpoint` (Rolle Bearbeiten) sichert den aktuellen Stand als Version,
  wenn er sich von der neuesten unterscheidet und diese mindestens 60 s alt ist -> `{created: bool}`. Apps können es nach
  einer Bearbeitungspause und beim Verlassen einer Seite rufen (optional; ältere Server: 404 ignorieren).
- **Anmeldung:** Fehlversuche bremsen statt sperren; die Meldung (429/401 mit `error`) nennt die Wartezeit. Eine harte
  Sperre gibt es nur nach sehr vielen Versuchen von vielen Adressen (Benachrichtigung `login.locked`, `system: true`).

## Chat-Stufe 3: Krypto über Handles (2.5)

Stand der ersten Stufe; Konzept „Krypto v3 über Handles“. **Kein neues Krypto-Format:** Chats der Stufe 3 sind
`saga-chat/v2` (`docs/APP-API-FED.md`, Abschnitt 6) – gebunden an den stabilen Handle `~x@host` und `chat_ref` –, auch
wenn alle Mitglieder auf diesem Server sind. Der Server legt neue lokale Chats nur dann in Stufe 3 an, wenn die
Einstellung `chat_v3` an ist (Standard **an**; nur ein ausdrücklich gespeichertes „aus“ schaltet ab) und alle
Mitglieder mit eingerichtetem Chat ein Handle-Zertifikat haben (jedes Konto mit einem Gerät ab App 2.3; Konten ohne
Chat-Identität halten nicht auf). Bestehende Chats v1 stellt der Server nach und nach um (unten „Umstellung“). Clients
müssen deshalb mit Chats v1 **und** Stufe 3 nebeneinander rechnen, auch nach der Frist (eingerichtete Konten ohne
Handle-Zertifikat, Einstellung aus).

- **Kopfzeile `X-Saga-Chat`:** höchste Chat-Stufe des Clients. `3` (Apps/Web 2.5): Chat mit `v: 3`, `fed: false`.
  `2` (Apps/Web 2.3/2.4): **Kompat-Sicht** – derselbe Chat als `v: 2` mit `ref`, `home_self: true`, `my_handle`; die
  Krypto passt, die Apps nehmen ihre v2-Wege. Ohne Kopfzeile (2.1/2.2): `fed_hint` „mit Saga 2.5 öffnen“, keine
  Nachrichten, Senden 400. `GET /api/chat/me` meldet `features` mit `chat3`, solange die Einstellung an ist.
- **Keine Anmeldenamen anderer Konten:** `members[].username` ist für andere Konten der Handle (= `handle`), das eigene
  Konto bleibt unverändert (`me: true`). Ebenso `peer.username`, `sender.username` (Nachrichten mit `sender_handle`),
  `recipients_v2[].username`, `receipts[].from`, `title_msg.sender`, Live-Ereignisse `chat.message` (`sender`),
  `chat.typing` (`user.username`), `chat.receipt` (`from`), `chat.removed`/`chat.cleared` (`by.username`) – das eigene
  Konto bekommt in Ereignissen weiter den eigenen Benutzernamen. `devices`/`idents` in `GET …/messages` gibt es nur
  noch für Nachrichten im alten Format (ohne `sender_handle`).
- **Endpunkte nehmen den Handle:** `DELETE /api/chats/{id}/members/{handle}`, `PATCH /api/chats/{id}/members/{handle}`
  (`{admin}`, 2.5 `chatadm1`, `docs/APP-API-CHAT.md` Abschnitt 6), `POST /api/chats/{id}/members`
  (`user` = Such-Handle oder Handle `~x@host`), `POST /api/chat/presence` (`users`; Antwort und `chat.presence` unter
  der angefragten Kennung).
- **Schlüssel:** `GET /api/chat/v2/keys` liefert Schlüssel von Konten dieses Servers nur für sich selbst und Personen
  mit einem (früheren) gemeinsamen Chat. `GET /api/chat/keys` (v1) zählt Chats der Stufe 3 nicht. Ändern sich Schlüssel
  (neues Gerät, Zertifikate, neue Geräte-Liste), bekommen Chat-Partner mit einem gemeinsamen v2-/Stufe-3-Chat das
  Live-Ereignis `chat.keys.changed {handle}` – auch ohne Föderation.
- **Anrufe:** saga-call/v2 wie über Servergrenzen – Anruf-Objekt mit `v: 2`, `peer.username` = `peer.handle` (+ `host`),
  `legs[].who` für andere als Handle (mit `handle`, `host`; Schlüssel über `/api/chat/v2/keys`), `call.ring`/`call.invite`
  mit `from` als Handle, `call.state.by` als Handle, Anruf-Eintrag im Chat (`kind: call`) mit `from`/`to` als Handles.
  `POST /api/calls/{id}/invite` nimmt Handles.
- **Umstellung bestehender Chats:** Der Server stellt Chats v1 auf Stufe 3 um, sobald alle aktiven Geräte `chat3` melden
  (Clients der Stufe 3 tun das automatisch bei jeder Anfrage mit `device`; Browser-Geräte zählen nicht), spätestens nach
  `chat_v3_days` (Standard 90, ab dem ersten Lauf mit eingeschalteter Stufe 3). Stündlicher Auftrag, je Chat eine
  Transaktion, höchstens 20 s je Lauf (der nächste macht weiter). Danach:
  Chat-Objekt mit `v3: {seq, at, forced}`; Nachrichten mit `seq ≤ v3.seq` bzw. ohne `sender_handle` mit v1 prüfen
  (Absender-Benutzername und `devices`/`idents` gibt es dafür weiter), alles danach im Format v2; Systemzeile
  `{"type": "crypto", "level": 3, "verify"?: true}`. In Chats v1 liefert der Server Clients der Stufe 3
  `members[].handle`: daraus übernimmt die App ihr Vertrauen `trust:<benutzer>` → `trust2:<handle>`, aber nur bei gleichem
  Identitätsschlüssel (`tests/vectors/chat_v3.json`, `tofu_migrate`). Senden v1 in einen gerade umgestellten Chat: 409
  mit `chat_changed: true` – Chat neu laden.
- **Reaktionen, Bearbeiten, Sprachnachrichten (`x3_ok`):** nur mit der Einstellung `chat_v3` (wie Stufe 3, Standard an;
  aus: keine Fähigkeit `chat3` in der Föderation, `x3_ok: false`, Endpunkte 409, keine `react`/`edit`/`voice` in
  `features`) und nur, wenn das Chat-Objekt `x3_ok: true` meldet (Format v2,
  angenommen, nicht schreibgeschützt, alle Server mit `chat3`); `GET /api/chat/me` meldet `features` mit `react`, `edit`,
  `voice` und `x3_limits` (`edit_window` 86400, `edit_max` 20, `emoji_max` 32, `react_ct_max`, `react_rate`,
  `voice_max_s` 900, `voice_kbps` 24, `voice_max_bytes`). Formate: `saga/chat_v3.py`, Vektoren `tests/vectors/chat_v3.json`.
  - Reaktion: `PUT /api/chats/{id}/messages/{mid}/reaction {dev, ts, ct, sig}` (eine je Person; neuere `ts` ersetzt,
    `""` = zurücknehmen). `GET …/messages` liefert je Nachricht `rx: [{by, dev, ts, ct, sig}]` (höchstens 50, `by` =
    Handle); `GET /api/chats/{id}/reactions?mids=a,b` → `{reactions: {mid: [...]}}`. Live `chat.react {chat_id, items:
    [{id, by, dev, ts, ct, sig}]}` bzw. `{more: true, mids}` – je Chat höchstens einmal je Sekunde. Fehler: 409 ohne
    `x3_ok`, 404 unbekannte Nachricht (nur `kind: msg`), 400 Signatur/Form, 403 fremdes Gerät, 429 (120 je Minute).
  - Bearbeiten: `POST …/messages` wie eine v2-Nachricht mit `kind: "edit"`, `edit_of` und Inhalt `{"edit": <mid>, "t":
    <text>}` (keine `files`, kein `reply_to`, kein `ai`). 403: fremde Nachricht, älter als 24 h, schon 20-mal, KI-Antwort.
    `GET …/messages` liefert sie am Original als `edit` (vollständige Nachricht mit `key`, `edit_of`), dazu `edited_at`
    und `edit_n`; Live `chat.edited {chat_id, id, seq, edit_seq}`. Löschen des Originals nimmt die Bearbeitung mit.
  - Sprachnachricht: Anhang in `files[]` mit `voice: true, dur, wf` (64 Werte 0–255, B64) und `m: "audio/ogg; codecs=opus"`.
- **Warum keine Reaktionen (`x3_why`, 2.5):** Ist `x3_ok` nicht `true`, sagt das Chat-Objekt (Liste und einzeln) warum;
  Chats v1 melden jetzt auch `x3_ok: false`. Ältere Server: Feld fehlt – dann keinen Hinweis zeigen.
  - `"setting"`: Stufe 3 ist auf dem Server aus (Admin).
  - `"devices"`: lokaler Chat v1, die Umstellung wartet auf ältere Geräte; dazu `x3_wait: {mine: ["Gerätename", …],
    others: n, until: <Unix-Sekunden, Stichtag>}` – Namen nur der EIGENEN Geräte, von anderen nur die Anzahl Personen.
    `mine: []` und `others: 0`: es wartet nichts mehr, die Umstellung kommt beim nächsten stündlichen Lauf.
  - `"server"` (über Servergrenzen): ein beteiligter Server kann `chat3` noch nicht; dazu `x3_hosts: ["host", …]`.
  - `"pending"`: Nachrichtenanfrage noch nicht angenommen (`state` ≠ `ok`).
  - `"readonly"`: nur lesbar (schreibgeschützt, z. B. Verbindung getrennt).
- **Mehrfachauswahl (2.5):**
  - Mehrere eigene Nachrichten für alle löschen: `POST /api/chats/{id}/messages/delete {ids: [mid, …]}` (1–100, sonst
    400) → `{deleted: [mid…], failed: {mid: "not_found" | "not_own" | "error"}}`. Regeln und Live-Ereignisse wie
    `DELETE /api/chats/{id}/messages/{mid}` (je Nachricht `chat.deleted`; Format v2 über das Heim bzw. die Warteschlange).
    404/405 (älterer Server): auf Einzel-`DELETE` zurückfallen.
  - Nur für mich ausblenden (auf allen eigenen Geräten): `POST /api/chats/{id}/hide {ids: [mid, …]}` (1–500) →
    `{hidden: n}` (unbekannte ids zählen nicht, nochmals ausblenden ist harmlos). `GET …/messages` (auch `?after=`) lässt
    sie für mich weg, Ungelesen zählt sie nicht. Live an die eigenen Geräte: `chat.hidden {chat_id, ids}`. Verschwindet
    mit „für mich löschen“ (Chat), Austritt, Löschen der Nachricht/des Chats und dem Konto. 404/405 (älterer Server):
    nur lokal ausblenden, Hinweis „nur auf diesem Gerät“.
  - Weiterleiten und „In Seite übernehmen“ sind reine Client-Funktionen (normaler Sendeweg bzw. `POST /api/notes` +
    `PATCH /api/notes/{id}`); Referenz `static/chat.js` (`selForward`, `selToPage`).
- **Vertrauen sichern (optional, Web ab 2.5):** `GET /api/chat/trust` → `{blob}` (`null`, wenn nichts gesichert),
  `PUT /api/chat/trust {blob}` (höchstens 256 KiB, 404 ohne eingerichtete Chats). `blob` = JSON-Text `{v: 1, nonce, ct}`:
  XChaCha20-Poly1305 mit Schlüssel `generichash(32, LP("saga-chat/v1/trust-key", uid), backup_sk)` und AD
  `LP("saga-chat/v1/trust", uid)`, Klartext `{v: 1, at, items: {"t1:<benutzer>" | "t2:<handle>": {ident, verified, …}}}`
  (TOFU-Stand). Nach einer Wiederherstellung bzw. Kopplung holt der Client ihn vor dem ersten Laden und führt zusammen:
  fehlt ein Eintrag, kommt er dazu; gleicher `ident` → `verified` bleibt erhalten; anderer `ident` → der eigene Stand gilt.
  Neu beginnen verwirft den gesicherten Stand. Referenz: `static/chat-crypto.js` (`sealTrust`/`openTrust`), `static/chat.js`.

## Eigene Push-Verbindung ohne Verteiler (2.5)

UnifiedPush bleibt der Hauptweg. Hat ein Android-Gerät **keinen** Verteiler, hält die App selbst **eine** WebSocket-
Verbindung zum eigenen Server. Für den Server ist das ein weiteres Push-Ziel; Inhalt, Verschlüsselung und Regeln sind
dieselben wie bei Web Push/UnifiedPush mit Schlüsseln.

### Erkennen und anmelden

- `GET /api/push` -> `server.stream: true` und `server.stream_path: "/api/push/stream"` (ältere Server: Feld fehlt –
  dann gibt es den Weg nicht). Der Admin kann ihn abschalten (`stream: false`).
- Anmelden **mit dem Geräte-Schlüssel** (`Authorization: Bearer hkd_…`, nur Apps mit Geräte-Anmeldung):
  `POST /api/push/subscriptions {type: "stream", keys: {p256dh, auth}, name}` -> `201 {id, device, active, stream_path}`
  (erneut: `200`, dasselbe Abo; je Geräte-Anmeldung genau eines, Endpunkt vergibt der Server). Schlüssel wie bei
  UnifiedPush (P-256, 16 Byte auth). Ohne Geräte-Anmeldung `400`, Weg abgeschaltet `403`.
- In der Geräteliste: `type: "stream"`, `where: "Saga (eigene Verbindung)"`, `encrypted: true`, `connected: bool`.
- Mit Namen wie bei Web Push (Ende-zu-Ende verschlüsselt, nur der eigene Server ist beteiligt).
- **Umstieg:** Hat dasselbe Gerät zusätzlich ein `unifiedpush`-Abo, bekommt das `stream`-Abo nichts mehr. Die App
  entfernt ihr `stream`-Abo (`DELETE /api/push/subscriptions/{id}`), sobald UnifiedPush läuft.

### Verbindung `GET /api/push/stream` (WebSocket)

Kopf `Authorization: Bearer hkd_…`. Danach nur Binär-Rahmen, das erste Byte ist die Art:

| Richtung | Rahmen | Bedeutung |
|---|---|---|
| Server -> App | `0x01` + Kennung (8 Byte, big endian) + Körper | Mitteilung; Körper = aes128gcm nach RFC 8291 wie bei Web Push (gleiche Entschlüsselung wie UnifiedPush) |
| App -> Server | `0x02` + Kennung (8 Byte), auch mehrere Kennungen hintereinander | erhalten – der Server löscht sie |
| App -> Server | `0x03` | Lebenszeichen |
| Server -> App | `0x04` | Antwort auf `0x03` |

- Beim Aufbau schickt der Server alles Abgelegte, das noch nicht abgelaufen ist (Kennungen aufsteigend). Unbestätigtes
  kommt beim nächsten Aufbau noch einmal – Doppelte an der Kennung erkennen. Ablage je Abo höchstens 100, Ablauf wie die
  TTL der Mitteilung (normal 4 h, Anruf: solange es klingelt), gleiche `tag` ersetzt eine noch nicht bestätigte.
- **Der Server sendet von sich aus nie etwas** außer Mitteilungen (kein Ping, auch kein WebSocket-Ping). Die App wählt
  den Abstand ihrer Lebenszeichen: so groß, wie NAT und Proxy die ruhende Verbindung überleben lassen. Empfehlung
  (Android-App): Stufen 45 s, 2, 4, 7, 9, 14, 20, 28 min (die unteren nur für Netze/Proxys, die früh trennen),
  Start bei 9 min; nach drei erfolgreichen Lebenszeichen eine Stufe höher, stirbt die ruhende Verbindung (keine Antwort
  auf `0x03` oder Abbruch ohne Netzwechsel), eine Stufe zurück und die höhere für dieses Netz 24 h sperren.
- Echte WebSocket-Pings beantwortet der Server ebenfalls (Protokoll), sie sind aber nicht nötig.
- **Schließen (Code nach dem Aufbau):** `4401` Anmeldung ungültig (Gerät abgemeldet, Konto gesperrt) – nicht neu
  verbinden; `4404` kein `stream`-Abo bzw. Weg abgeschaltet – `GET /api/push` prüfen, ggf. neu anmelden; `4409` eine
  neuere Verbindung desselben Geräts hat übernommen – nicht zurückdrängen; `4429` zu viele Aufbauten (mehr als 12 je
  Minute) – mit Wartezeit; `1012` Server startet neu – nach kurzer, zufälliger Wartezeit neu verbinden; `4430` (2777)
  der Admin verlangt einen zweiten Faktor, das Konto hat keinen – nicht neu verbinden, Hinweis zeigen (Abschnitt
  „Verlangter zweiter Faktor: strenge Sperre“).
- Hinter `saga-media` (Container) wird die Verbindung als schlanker Tunnel durchgereicht; ein Reverse Proxy davor muss
  ruhende WebSocket-Verbindungen mindestens 30 min offen lassen (Anleitung, Abschnitt Reverse Proxy).

## Fehlerberichte und Diagnose (2.5, `clientlog1`)

Clients melden Programmfehler automatisch und schicken auf Wunsch der Person eine Diagnose („Diagnose senden“ in den
Einstellungen, Abschnitt Hilfe/Über). Je angenommenem POST genau eine Zeile im Server-Log (`clientlog {…}` bzw.
`clientdiag {…}`); derselbe Inhalt wird beim Admin gespeichert (Admin → Diagnose, Aufbewahrung einstellbar), Konto nur als kurzer HMAC-Hash `acct`, keine Namen, keine
IP-Adressen. Admin-Schalter `diag.clientlog` (Allgemein → Diagnose, Standard **an**); aus → `404` und kein Feature.

**Grundsatz: im Zweifel weniger senden.** Nie Seiten-/Chat-Inhalte, Titel, Dateinamen, Personennamen, URLs mit Pfad
oder Query, E-Mail-Adressen, Tokens, Cookies, Schlüssel, Geräte-/Hardware-IDs. Der Server bereinigt zusätzlich (siehe
unten) – Clients verlassen sich nicht darauf, sondern bereinigen selbst so weit wie möglich.

**Erkennen:** `GET /api/version` → `features` enthält `clientlog1`. Ohne das Feature nichts senden (auch nichts
puffern, das später gesendet würde).

**Anmeldung:** wie die übrigen APIs – Sitzung (Web, App-Sitzung nach `/app/resume`) und Kopf `X-Saga: 1`. Ohne
Anmeldung → `401`; Berichte aus der Zeit vor der Anmeldung verwerfen oder bis nach der Anmeldung aufheben.

### Gemeinsamer Kopf

```json
{"v": 1, "app": "web|ios|mac|android|linux", "ver": "2.5.0", "os": "iOS 18.1", "dev": "phone|tablet|desktop", "sid": "k3J9xQ2mP7aZ4tWb"}
```

| Feld | Regel |
| --- | --- |
| `v` | `1` |
| `app` | genau einer der Werte |
| `ver` | App-Version, ≤ 40 Zeichen `[A-Za-z0-9._+-]` |
| `os` | optional, ≤ 60 Zeichen `[A-Za-z0-9._ ()+;/-]`, grob (System + Hauptversion, Web: Browser + Hauptversion) |
| `dev` | optional, einer der Werte |
| `sid` | Zufallskennung 8–40 Zeichen `[A-Za-z0-9_-]`, neu je Sitzung bzw. App-Start (bzw. je Installation); **nie** aus Hardware-/Werbe-IDs abgeleitet. Der Server loggt höchstens 16 Zeichen |

Unbekannte Felder werden verworfen (nicht geloggt). Falscher Typ/Wert → `400 {error}` mit dem Feldnamen in Klammern.

### A) Automatische Fehlerberichte `POST /api/client/log`

Body ≤ **16 KB**, Kopf + `items` (1–**20** Einträge):

```json
{"v": 1, "app": "android", "ver": "2.5.0", "os": "Android 15", "dev": "phone", "sid": "k3J9xQ2mP7aZ4tWb",
 "items": [{"k": "crash", "msg": "IllegalStateException: Fragment not attached", "stack": "at com.saga.app.NotesFragment.onSave(NotesFragment.kt:88)\nat android.os.Handler.dispatchMessage(Handler.java:106)",
            "src": "NotesFragment.kt", "line": 88, "screen": "pages", "n": 1, "t": 183000}]}
```

| Feld | Regel |
| --- | --- |
| `k` | `error` (abgefangener Fehler), `unhandled` (nicht behandelte Promise/Coroutine), `crash` (Absturz, beim nächsten Start gesendet), `anr` (Android: App reagierte nicht), `warn` (gezählte Warnung) |
| `msg` | Fehlertext, Pflicht, ≤ 4000 Zeichen (gekürzt auf 300) |
| `stack` | optional, ≤ 8000 Zeichen; geloggt höchstens 20 Zeilen / 2000 Zeichen |
| `src` | optional, Quelldatei ohne Pfad (Apps) bzw. Skript-URL (Web) |
| `line`, `col` | optional, ganze Zahlen ≥ 0 |
| `screen` | optional, grober Ort `[a-z][a-z0-9-]{0,23}` – z. B. `pages`, `db-view`, `chat`, `calls`, `settings`, `dashboard`, `login`; nie Titel oder ID |
| `n` | optional, Wiederholungen (≥ 1) – gleiche Fehler zählen statt mehrfach senden |
| `t` | Pflicht, ms seit Start der Sitzung bzw. App (0 … 7 Tage) |

**Antworten:** `200 {"ok": true}`; `401`; `404` (Schalter aus – bis zum nächsten Start nichts mehr senden); `413`
(zu groß); `429 {"error", "retry_s"}` (verwerfen, frühestens nach `retry_s` wieder senden, **nicht** wiederholen);
`400`.

**Grenzen:** Client höchstens **1 Bericht je 30 s** (sammeln, dedupen), Server **10/min** und **200/Tag** je Konto,
dazu eine großzügige Grenze je IP-Adresse. Absturz-Notizen beim nächsten Start in **einem** Bericht senden.

### B) „Diagnose senden“ `POST /api/client/diag`

Nur auf ausdrücklichen Knopfdruck der Person. Body ≤ **64 KB**: Kopf + `ev` (≤ **200** Ereignisse aus einem
Ringpuffer im Speicher, ältere zuerst) + optional `note`:

```json
{"v": 1, "app": "ios", "ver": "2.5.0", "os": "iOS 18.1", "dev": "phone", "sid": "k3J9xQ2mP7aZ4tWb",
 "ev": [{"t": 10, "k": "life", "st": "start"},
        {"t": 2100, "k": "view", "screen": "pages"},
        {"t": 2300, "k": "net", "m": "GET", "p": "/api/notes/:id", "s": 200, "ms": 84},
        {"t": 9100, "k": "net", "m": "PATCH", "p": "/api/notes/:id", "s": 409, "ms": 120},
        {"t": 9120, "k": "save", "st": "conflict", "s": 409},
        {"t": 15000, "k": "conn", "ch": "sse", "st": "retry"},
        {"t": 16000, "k": "err", "kind": "error", "msg": "URLError: The network connection was lost.", "screen": "pages"}],
 "note": "Beim Speichern hing es kurz."}
```

| `k` | Felder |
| --- | --- |
| `err` | wie ein Eintrag in `items`, Art in `kind` statt `k` (`msg` Pflicht) |
| `net` | `m` (`GET POST PUT PATCH DELETE HEAD`), `p` Endpunkt-**Muster** (IDs als `:id`; der Server ersetzt ohnehin jeden Abschnitt, der kein fester Teil eines Saga-Pfads ist, durch `:id`/`:x` und entfernt Query/Fragment), `s` Status (0 = keine Antwort), `ms` optional |
| `view` | `screen` (wie oben) |
| `conn` | `ch` `sse|poll|ws|collab|push|call`, `st` `open|closed|error|poll|retry` |
| `save` | `st` `ok|conflict|offline|error|merged`, `s` optional (Status) |
| `life` | `st` `start|hidden|visible|online|offline|resume` |

Jedes Ereignis hat `t` (ms, wie oben). `note`: Freitext der Person, ≤ 1000 Zeichen, **nur hier** erlaubt; geloggt als
`user_note` (Zeilenumbrüche als ⏎, Schlüssel/Tokens, Adressen und E-Mail maskiert, sonst wie geschrieben – die Person
schreibt ihn bewusst für den Admin). Die App weist am Textfeld darauf hin – Web (Wortlaut, als Vorlage für die Apps):
„Deinen Text sieht der Admin so, wie du ihn schreibst – nur Internet-Adressen, E-Mail-Adressen und Schlüssel werden
unkenntlich gemacht. Schreib nichts hinein, was der Admin nicht lesen soll.“ Der allgemeine Hinweis („… keine Inhalte,
Titel, Namen oder Adressen“) bezieht sich nur auf die **automatischen** Angaben, nie auf den Freitext.

**Antworten:** `200 {"ok": true, "id": "D-7K3FM"}` – die Kennung (`D-` + 5 Zeichen aus `23456789ABCDEFGHJKMNPQRSTVWXYZ`)
der Person anzeigen (kopierbar), sie steht auch in der Log-Zeile; `401`, `404`, `413`, `400` wie oben; `429` ab der
**6. Diagnose je Stunde** und Konto (plus Grenze je IP).

### Was der Server bereinigt

`msg`, `stack`-Zeilen und Fehler-Ereignisse: Steuer- und Richtungszeichen weg; URLs → `<url>` (eigene Skripte bleiben
als `static/<datei>.js[:Zeile:Spalte]` ohne Host und `?v=`), E-Mail → `<email>`, Saga-Schlüssel/Bearer → `<secret>`,
Pfade → `<path>`, Handles/@-Namen → `<id>`, UUIDs → `<uuid>`, Hex ≥ 8 → `<hex>`, lange Zufallsfolgen → `<tok>`,
Zahlen → `<n>`; Text in Anführungszeichen → `"<str>"`, außer einem einzelnen Bezeichner (`'title'`); jedes übrige Wort,
das weder nach Programm aussieht (Punkt, Unterstrich, Ziffer, BinnenGroß, `…Error`/`…Exception`) noch in englischen
Fehlermeldungen vorkommt noch als mehrwortiger Abschnitt in einem Saga-Text (alle Sprachen) steht → `<w>`; sonstige
Zeichen → `?`. Stack-Zeilen Web: `Funktion static/<datei>.js:Zeile:Spalte`, fremde Quellen nur `<ext>:Zeile:Spalte`;
Apps: Datei:Zeile (`.swift .kt .java .py .m .c`) und `line N` bleiben, der Rest wie `msg`. `src`: `static/<datei>.js`,
kurzer Dateiname ohne Pfad oder `<ext>`.

**Log-Zeilen (Beispiel mit Testdaten):**

```
clientlog {"acct":"7c16129797","app":"web","ver":"2.5.0-rc.9","os":"Linux; Chrome 130","sid":"s949c2edac167458","dev":"desktop","items":[{"k":"error","msg":"Error: Seite \"<str>\" fuer <email> nicht geladen von <url> (id <n>, <uuid>, <hex>, <secret>, <id>)","stack":"Error: Seite \"<str>\" fehlt\nsaveNow static/pages.js:120:15\nObject.flush static/pm-editor.js:9:3\n<ext>:3:4","src":"static/pages.js","line":12,"col":5,"screen":"pages","n":3,"t":1234}]}
clientdiag {"id":"D-A4ZGF","acct":"7c16129797","app":"web","ver":"2.5.0-rc.9","os":"Linux; Chrome 130","sid":"s05539490666beb6","dev":"desktop","ev":[{"t":30,"k":"net","m":"GET","p":"/api/notes/:id/comments","s":200,"ms":41},{"t":40,"k":"save","st":"conflict","s":409}],"user_note":"Beim Speichern kam ein Fehler. ⏎ Meine Adresse <email>","n":2}
```

**Referenz Web:** `static/clientlog.js` (`window.HKLog`: `ev(k, daten)` für den Ringpuffer, `report(err)`, `diag(note)`),
Einstellungen → Hilfe in `static/settings.js`. **Apps (eigene Runde):** iOS/Mac `NSSetUncaughtExceptionHandler` +
Signal-Handler schreiben eine Absturz-Notiz lokal (nur Text wie oben, kein Speicherabbild), beim nächsten Start als
`crash` senden; Android `Thread.setDefaultUncaughtExceptionHandler` → Datei, beim nächsten Start senden, ANR über
`ApplicationExitInfo` (API 30+) als `anr`; Linux `sys.excepthook`, GLib-Warnungen nur gezählt (`warn` mit `n`).

## Glocke gebündelt je Gesprächseinheit (2.5, Design-Runde)

Die Weboberfläche zeigt je Unterhaltung **eine** Zeile („Jonas Brandt · 3 neue Nachrichten“, „5 verpasste Videoanrufe ·
zuletzt 11:13“, „Seite X · 3 neue Kommentare“). Der Server bündelt auf Wunsch; **ohne** den neuen Parameter bleibt alles wie
bisher (eine Zeile je Benachrichtigung) – bestehende Apps brechen nicht.

**Neues Feld an jedem Eintrag** (auch ohne Bündeln, auch im Live-Ereignis `notification`): `group_key` – Gesprächseinheit oder
`null` (wird nicht gebündelt):

| Art | `group_key` |
|---|---|
| `chat.message` | `chat:<chat-id>` |
| `call.missed` | `call:<chat-id>` (Eintrag hat zusätzlich `media`: `audio`/`video`) |
| `comment.new`, `comment.reply`, `comment.mention` | `page:<seite>` bzw. `page:<instanz>:<seite>` (Seite einer anderen Instanz) |
| alle anderen (`chat.mention`, `page.mention`, `share.*`, `db.assigned`, …) | `null` |

**`GET /api/notifications?group=1`** – Einträge gleicher Einheit **und** gleichen Lesestands werden zu einer Zeile:
- Die Zeile ist der **neueste** Eintrag mit allen bisherigen Feldern (`id`, `kind`, `created`, `actor`, `url`, `title`, …),
  dazu `ids` (alle gebündelten Benachrichtigungen, neueste zuerst), `counts` (je Benachrichtigung, gleiche Reihenfolge),
  `count` (Summe = Nachrichten/Anrufe/Kommentare), `first` (Zeit der ältesten), `actors` (Namen, neueste zuerst, nur bei mehreren
  Personen), `mention: true` (Seiten-Zeile enthält eine Erwähnung), und `text` für die ganze Zeile: „{n} neue Nachrichten“,
  Gruppen-Chat „{n} neue Nachrichten (von A, B)“, „{n} verpasste Videoanrufe“ bzw. „{n} verpasste Anrufe“ (gemischt/Ton),
  „{n} neue Kommentare“ / „… (mit Erwähnung)“ – ohne Titel; der steht wie bisher in `title`.
  Einzelne Einträge haben `ids: [id]`, `counts: [count]`, `text` wie bisher.
- `limit` zählt **Zeilen**. `next`/`more` wie bisher (`?before=<next>`); ältere Mitglieder einer schon gezeigten Zeile
  können mit der nächsten Seite als eigene Zeile kommen – in die vorhandene Zeile übernehmen (gleicher `group_key` und `read`).
  Jede Benachrichtigung kommt genau einmal.
- Antwort zusätzlich `unread_groups`: ungelesene **Zeilen**. Die Weboberfläche zeigt diese Zahl an der Glocke (wie Slack/Notion:
  eine Unterhaltung = eins); `unread` (einzelne Benachrichtigungen) bleibt.
- `?limit=0&group=1` liefert nur die Zahlen (mit `unread_groups`).

**`POST /api/notifications/read`** – zusätzlich `{"groups": ["chat:12", "page:7"]}` (höchstens 100, kombinierbar mit `ids`):
markiert alle ungelesenen dieser Einheiten (höchstens die neuesten 5000), auch die noch nicht geladenen. Antwort zusätzlich `unread_groups`.

**Live** (`notification`): neue Einträge und Gelesen-Meldungen tragen zusätzlich `unread_groups`. Ein neuer Eintrag mit
`group_key` gehört in die vorhandene ungelesene Zeile derselben Einheit (neuer Kopf, `replaces` wie bisher herausnehmen).

**Push:** `chat.message` hatte schon `tag: "chat-<id>"` (ersetzt je Chat; APNs `thread-id`/`apns-collapse-id`, Web-Push
`Topic`). Neu: `call.missed` hat `tag: "missed-<chat-id>"` (verpasste Anrufe eines Chats ersetzen einander) und bei mehreren
ungelesenen den Text „{n} verpasste Anrufe von {name}“ (ohne Namen: „{n} verpasste Anrufe“); Kommentare tragen `thread: "note-<seite>"` (APNs `thread-id`:
Mitteilungen einer Seite gruppiert), `tag` bleibt je Unterhaltung. Apps, die `tag` als Mitteilungs-Kennung nutzen (Android),
bekommen das ohne Änderung.

Beispiel (`?group=1`):
```json
{"items": [{"id": 912, "kind": "chat.message", "group_key": "chat:12", "ids": [912, 905, 899], "counts": [1, 2, 1],
            "count": 4, "first": 1793900000.1, "created": 1793900800.4, "read": false, "text": "4 neue Nachrichten",
            "title": "Jonas Brandt", "chat": {"id": 12, "kind": "dm"}, "url": "/chats#c12", "actor": {"name": "Jonas Brandt"}}],
 "unread": 9, "unread_groups": 3, "more": false, "next": null}
```

## Push-Nutzlast 2 und Aktualisierung gezeigter Mitteilungen (2.5, `push2`)

Entscheidung des Maintainers (8.11.2026): Apps bauen den Mitteilungssatz in **ihrer** Sprache neu, statt den fertigen
Server-Satz zu zerlegen, und passen eine schon gezeigte Chat-Mitteilung an, wenn Nachrichten für alle gelöscht werden.
`title`, `body`, `url`, `tag`, `kind`, `ts` (und die Anruf-Felder) bleiben **unverändert** – ältere Apps merken nichts.

**Erkennen:** `GET /api/push` → `server.payload: 2` und `server.sub_caps: ["update"]` (ältere Server: Felder fehlen).

### Neue Felder jeder Mitteilung (Web Push, UnifiedPush, eigene Verbindung `stream`, APNs)

| Feld | Inhalt |
|---|---|
| `v` | `2` (Fassung der Nutzlast) |
| `lang` | Sprache, in der `body` steht (`de`/`en`/`es`/`ru`/`th`) |
| `kind` | wie bisher: Mitteilungsart (`chat.message`, `chat.mention`, `call`, `call.group`, `call.missed`, `comment.new`, …) |
| `actor` | Anzeigename – **nur**, wenn `body` den Namen ohnehin enthält (Einstellung „Namen zeigen“ an **und** verschlüsselter Weg). Sonst fehlt das Feld. |
| `n` | Anzahl: Chat = ungelesene Nachrichten dieses Chats in der Glocke (mindestens 1), Kommentare/Eintragungen = Bündel-Zähler, verpasste Anrufe = ungelesene des Chats, Anruf = 1. Fehlt bei der Testmitteilung. |
| `group_key` | Gesprächseinheit wie in der Glocke: `chat:<id>`, `call:<chat-id>`, `page:<seite>` bzw. `page:<instanz>:<seite>`; fehlt, wo die Glocke nicht bündelt (`chat.mention`, `share.*`, Anrufe, …) |
| `chat` | Chat-Kennung (Zahl) bei `chat.message`, `chat.mention`, `call.missed` (Anrufe hatten sie schon) |
| `silent` | 2.6 (2029-3): `true` = ohne Ton anzeigen (Beschäftigt „ohne Ton“); fehlt sonst |
| `digest` | 2.6 (2029-3): nur bei `kind: "status.digest"` – `{messages, calls, other}` (Sammelmeldung nach Nicht stören) |

Kein Seitentitel, kein Chat-Name, keine Inhalte – gegenüber bisher kommt **keine** neue personenbezogene Angabe dazu (`actor`
steht genau dann in der Nutzlast, wenn er schon im Satz stand). ntfy (Klartext-Weg ohne App) bekommt die Felder nicht; er
zeigt nur den Satz. UnifiedPush reicht die Nutzlast unverändert durch (auch über einen ntfy-Verteiler); verschlüsselt bleibt
sie unter 4 KB (Server-Grenze 3000 Byte vor der Verschlüsselung). APNs: die Felder stehen neben `aps` (unter 4 KB).

Satzbausteine für den Neubau (Schlüssel wie im Web, `{name}` = `actor`):

| `kind` | mit `actor` | ohne `actor` |
|---|---|---|
| `chat.message` | „Neue Nachricht von {name}“ | „Neue Nachricht“ (`n` > 1: App darf „{n} neue Nachrichten“ zeigen) |
| `chat.mention` | „{name} hat dich in einem Chat erwähnt“ | „Du wurdest in einem Chat erwähnt“ |
| `call.missed` | `n` = 1: „Verpasster Anruf von {name}“, `n` > 1: „{n} verpasste Anrufe von {name}“ | „Verpasster Anruf“ / „{n} verpasste Anrufe“ |
| andere | Satz der Glocke (`text`) | fester Satz je Art (wie bisher) |

### Abo: Sprache und Fähigkeiten

`POST /api/push/subscriptions` nimmt zusätzlich (alle Typen, optional):
- `lang`: `de`|`en`|`es`|`ru`|`th` – Mitteilungen dieses Geräts kommen in dieser Sprache (statt der des Kontos);
  `""` = wieder Sprache des Kontos; andere Werte → 400.
- `caps`: Liste, derzeit `["update"]` = das Gerät nimmt **Aktualisierungen** an (unten). Unbekannte Einträge werden still
  weggelassen; `[]` setzt zurück; keine Liste → 400.

Fehlt ein Feld beim Erneuern (gleiche Adresse), bleibt der gespeicherte Wert (Migration 33: `push_sub.lang`, `push_sub.caps`).
Der Browser (`static/push.js`) meldet `caps: ["update"]` bewusst **nicht**: Chrome zeigt bei Pushes ohne sichtbare Mitteilung „im Hintergrund aktualisiert“, Safari widerruft solche Abos. Im Web passt die Glocke über das Live-Ereignis `notification.changed`; der Service Worker kann Updates trotzdem verarbeiten, falls ein Abo sie anfordert.

### Gelöschte Chat-Nachrichten: Glocke, Live, Push

Chat-Einträge der Glocke merken sich, welche Nachrichten (`seq`) sie bündeln. Wird eine Nachricht **für alle** gelöscht
(`DELETE …/messages/{mid}`, `POST …/messages/delete`, Admin-Grabstein, föderiert vom Heim-Server), zieht der Server sie ab:
`count` sinkt; ist nichts mehr übrig, verschwindet der Eintrag. `GET /api/notifications` (`?group=1`: `count`, `counts`,
`unread`, `unread_groups`) stimmt danach sofort. Einträge von vor diesem Stand (ohne gemerkte Nachrichten) bleiben, wie sie sind.

**Live** – neues Ereignis `notification.changed` an den Empfänger (ohne Ton):
```json
{"id": 912, "item": {…Eintrag wie in /api/notifications, count kleiner…}, "removed": false, "group_key": "chat:12",
 "unread": 8, "unread_groups": 3}
{"id": 912, "item": null, "removed": true, "group_key": "chat:12", "unread": 7, "unread_groups": 2}
```
Die `id` bleibt beim Verringern gleich; den Eintrag in seiner Zeile ersetzen bzw. herausnehmen (wie `replaces`).

**Push** – nur, wenn der Eintrag noch **ungelesen** war, und nur an Abos mit `caps: ["update"]` (nie ntfy, nie VoIP):
```json
{"v": 2, "update": true, "kind": "chat.message", "tag": "chat-12", "group_key": "chat:12", "chat": 12, "n": 2,
 "title": "Saga", "body": "Neue Nachricht von Jonas", "actor": "Jonas", "url": "/chats#c12", "ts": 1794000000, "lang": "de"}
{"v": 2, "update": true, "removed": true, "kind": "chat.message", "tag": "chat-12", "group_key": "chat:12", "chat": 12,
 "n": 0, "title": "Saga", "body": "", "url": "/chats#c12", "ts": 1794000000, "lang": "de"}
```
- `update: true`: **nie** neu klingeln/vibrieren. Die Mitteilung mit gleichem `tag` still ersetzen (Text, `n`); `removed: true`
  (`n` 0): schließen. Ist keine Mitteilung mit diesem `tag` sichtbar und `removed` fehlt, darf die App sie still zeigen.
- Web Push/`stream`: eigenes Topic (`u` + `tag`) – die Aktualisierung ersetzt eine noch nicht abgeholte Mitteilung beim
  Push-Dienst **nicht**; `Urgency: normal`. APNs: Hintergrund-Push (`apns-push-type: background`, Priorität 5,
  `aps.content-available: 1`, kein `alert`, `apns-collapse-id` `u` + `tag`), Felder neben `aps`.
- Mit „Namen zeigen“ aus gibt es kein `actor` und keinen Namen im Satz (wie immer).
- Eine noch nicht zugestellte Mitteilung des Chats entfällt, wenn danach nichts Ungelesenes mehr übrig ist.

## Apple-Mitteilungen Ende-zu-Ende und Push-Relais (2.6, `pushrelay1`)

Verbindlicher Vertrag mit allen Einzelheiten: [`docs/PUSH-RELAY.md`](PUSH-RELAY.md) (Abschnitt 5 für die Apps),
Testvektoren `tests/vectors/push_e2e.json`. Hier die Kurzfassung für die iOS-/iPadOS-App.

**Erkennen:** `/api/version` → `features` enthält `pushrelay1`; `GET /api/push` → `server.apns_e2e: 1`. Ältere Server:
Felder fehlen – die App schickt dann kein `keys`/`topic` und bekommt Mitteilungen wie bisher.

**Abo:** `POST /api/push/subscriptions` mit `type` `apns` bzw. `apns-voip` zusätzlich
`keys: {p256dh, auth}` (P-256-Schlüssel und 16 Byte `auth` der App, je Konto und Server, für beide Abos dasselbe Paar)
und `topic` (Bundle-ID der laufenden App, `[A-Za-z0-9.-]{3,200}`). Fehlt ein Feld beim Erneuern, bleibt der gespeicherte
Wert; neue Schlüssel mit demselben Token ersetzen die alten. Kaputte Schlüssel oder ein ungültiges `topic` → 400.

**`GET /api/push`** (neu, `server`): `apns_e2e: 1`; `apns_topics: [Bundle…]` – für diese Bundles kann der Server zustellen
(eigener APNs-Schlüssel und/oder Relais); `apns_relay: {state: ok|down|pending|blocked|auth, topics} | null` (`null` =
Relais aus). `server.apns` bleibt wie bisher „eigener Schlüssel eingerichtet“. `devices[]` der Apple-Abos zusätzlich
`via: "direct"|"relay"|null`, `e2e: true|false` und ohne Weg `hint: "app_update"` (alte App ohne Schlüssel, Server nur mit
Relais) bzw. `"not_configured"`. Die App sollte Mitteilungen als verfügbar zeigen, wenn `apns` **oder** ihr Bundle in
`apns_topics` steht, und bei `apns_relay.state == "down"` den Hinweis „Mitteilungen ans iPhone sind gerade gestört –
Saga zeigt alles in der Glocke.“

**Nutzlast:** Abos mit Schlüsseln bekommen (über das Relais immer, auf dem eigenen APNs-Weg nur, wenn der Admin-Schalter
„Ende-zu-Ende verschlüsseln“ an ist – Standard aus; sonst dort Klartext wie bisher) nur `{"aps": {…}, "saga": {"e2e": 1, "k", "c"}}`. `aps` enthält nur die Loc-Keys
`SAGA_PUSH_TITLE`/`SAGA_PUSH_BODY` (Anrufe ohne VoIP-Abo: `SAGA_PUSH_CALL`), `mutable-content`, `sound`,
`interruption-level` bzw. bei Aktualisierungen `content-available`, bei VoIP `{}`; keine `thread-id`. `c` ist das bisherige
Feld-Set (`title, body, url, tag, kind, ts, v, lang, thread, call, chat, …`) als JSON, verschlüsselt wie Web Push
(RFC 8291, aufgefüllt auf 512/1024/2048 Byte). `k` = die ersten 8 Zeichen von `b64url(SHA-256(p256dh))`. Die
Notification Service Extension entschlüsselt und setzt Titel, Text und `threadIdentifier = thread ?? tag`; der
PushKit-Pfad entschlüsselt vor `CallLogic.push`. `apns-collapse-id` ist undurchsichtig (HMAC über den `tag`).
VoIP kommt nur für `call`/`call.group`.

**Abos ohne Schlüssel** (Apps 2.5) laufen nur über einen eigenen APNs-Schlüssel des Servers, nie über das Relais.

## Push-Nutzlast 3 und Aufträge (2.6, Bugs-DB 2270 K-C, `jobpush1`)

Mitteilungen der Kollegin (Persona in den Beispielen „Marin“) zu **Aufträgen** (Abschnitt 10 in
[`APP-API-KI.md`](APP-API-KI.md)): „braucht dich“, „erledigt“, „hat nicht geklappt“ – mit Knöpfen direkt in der
Mitteilung. Der Inhalt (Auftragstitel, Ergebnis) reist **nur** Ende-zu-Ende verschlüsselt; sichtbar für Push-Dienste,
Relais, ntfy und den Sperrbildschirm ohne Vorschau ist nur ein neutraler Satz. Ablauf, Aktionen und Fehlercodes:
`APP-API-KI.md` Abschnitt 12. Additiv, ohne Migration, `MIN_APP` unverändert; alle anderen Arten bleiben `v: 2`.

**Erkennen:** `/api/version` → `features` enthält `jobpush1`; `GET /api/push` → `server.payload: 3`,
`server.sub_caps` enthält zusätzlich `"detail"` und `"actions"` (ältere Server: fehlt – keine `job.*`-Mitteilungen).

**Testvektoren:** `tests/vectors/push_kollegin.json` (`tools/kollegin_push_vectors.py gen|check`, Format
`saga-push-kollegin/1`) mit denselben App-Schlüsseln wie `push_e2e.json`. Apps prüfen damit ohne Server: Entschlüsseln je
Weg, Felder, Kategorie, Android-Kanal, Knöpfe nach K15, Klartext-Wege ohne Kennung, Texte t1/t2 in de/en/es/ru/th.

### Arten und Übergänge

| Übergang (`job.state`) | Art | `state` | Glocke | Push |
|---|---|---|---|---|
| → `wartet_dich` | `job.needs_you` | `needs` | ja | ja |
| → `wartet_ok`, nur wenn der Auftrag **nicht** aus dem Ort „Saga“ bzw. aus dem Teilen-Menü kam (`source` weder `saga` noch `share`, K-G 2275) | `job.needs_you` | `needs` | ja | ja |
| → `erledigt` | `job.done` | `done` | ja | ja, außer ≤ 60 s nach „Passt, los“ (dann sieht die Person es gerade) |
| → `fehlgeschlagen` | `job.failed` | `failed` | ja | ja |
| → `abgebrochen`, `zurueckgenommen` bzw. aus `wartet_dich` heraus | `job.changed` | – | alte Einträge des Auftrags weg | still `update` + `removed` (nur E2E-Abos mit `update`) |

Bereich in `PUT /api/push` `cats`: **`jobs`** (Standard an, Kanal `notify` für „Nicht stören“). Nie VoIP: ein
`apns-voip`-Abo bekommt keine `job.*`. Während „Nicht stören“ zählt die Sammelmeldung Aufträge mit:
`digest: {messages, calls, other, jobs}` – `jobs` ist in `other` **enthalten** (ältere Apps zeigen weiter „3 weitere
Mitteilungen“), der Satz `body` sagt „… 2 Rückmeldungen von Marin, 1 weitere Mitteilung“.

### Felder (zusätzlich zu Nutzlast 2)

| Feld | Inhalt | E2E-Wege | Klartext-Wege |
|---|---|---|---|
| `v` | `3` | ✓ | ✓ |
| `title` | neutral: „{Persona} · KI – braucht dich“ (`needs`) bzw. „{Persona} · KI – Rückmeldung“ (`done`, `failed`) | ✓ | ✓ |
| `body` | „In Saga ansehen“ | ✓ | ✓ |
| `state` | `needs` \| `done` \| `failed` | ✓ | ✓ |
| `url` | `/saga?tab=jobs&job=<id>` | ✓ | `/saga?tab=jobs` |
| `tag` | `job-<id>` (ersetzt je Auftrag) | ✓ | `saga-job` |
| `group_key`, `thread` | `job:<id>`, `job-<id>` | ✓ | – |
| `job`, `pv` | Kennung des Auftrags, Planversion (`plan_v`, für `act`) | ✓ | – |
| `silent` | wie Nutzlast 2 (Beschäftigt „ohne Ton“) | ✓ | ✓ |
| `detail` | `{b, f?, lang, t1, t2}` – nur wenn Abo-`caps` `detail` **und** Einstellung „Inhalt in Mitteilungen“ ≠ „nie“ | ✓ | – |
| `actions` | `[{a, t}]` – Aktion und Einmal-Token (`atok`), nur mit Abo-`caps` `actions` | ✓ | – |

**E2E-Wege** = Web Push, UnifiedPush mit Schlüsseln, eigene Verbindung `stream`, APNs **nur**, wenn wirklich
verschlüsselt wird (über das Relais immer; auf dem eigenen APNs-Weg nur mit `push.apns_e2e_direct`). **Klartext-Wege** =
ntfy, UnifiedPush ohne Schlüssel und der eigene APNs-Weg ohne E2E: dort weder Kennung noch Inhalt noch Knöpfe.

- **`detail`:** `t1` = „Erledigt: {Titel}“ / „Wartet auf dich: {Titel}“ / „Hat nicht geklappt: {Titel}“ (Titel höchstens
  60 Grapheme, sonst 59 + „…“); `t2` = Satz der Persona (Kanal `push`, ≤ 100 Grapheme, ohne Modell, ohne Zitate Dritter).
  Beide baut der **Server** in der Sprache des Abos (`lang`) – Apps zeigen sie unverändert (Titel der Mitteilung = `t1`,
  Text = `t2`). `b` (Baustein: `report`, `fail`, `plan`) und `f` (Lücken) gehen für spätere Apps mit; heute nicht
  auswerten. `wording`/`to` sind für Schritte nach außen reserviert (K-E).
- **Größe:** innerer Text höchstens 2400 Byte; sonst entfällt zuerst `detail.f`, dann wird `t2` gekürzt. Auf **allen**
  E2E-Wegen wird bei `job.*` aufgefüllt wie bei APNs (512/1024/2048 Byte, RFC 8188) – die Länge verrät den Titel nicht.
- **Topic/collapse-id:** Web Push `Topic`, `stream`-Topic und `apns-collapse-id` sind bei `job.*` immer undurchsichtig:
  `"c" + Base64url(HMAC-SHA256(auth, "saga-collapse/1|" + tag))[:22]` (bei `job.changed` mit `"u" + tag`). `Urgency:
  high` nur bei `needs`.
- **APNs:** sichtbarer Teil unverändert nur Loc-Keys (`SAGA_PUSH_TITLE`/`SAGA_PUSH_BODY`), **keine** `category` im `aps`
  (das Relais lehnt sie ab) – die Notification Service Extension setzt `categoryIdentifier` (unten),
  `threadIdentifier = job-<id>`, Ton nur ohne `silent`. Kann sie nicht entschlüsseln: Platzhalter ohne Knöpfe.

### Kategorien, Knöpfe und Kanäle (alle Plattformen gleich)

Die Kategorie ergibt sich aus `state` und den mitgeschickten Token (`actions[].a`):

| Kategorie | wann | Knöpfe (Reihenfolge) |
|---|---|---|
| `saga.job.needs` | `needs` ohne `approve` | `open` · `later` |
| `saga.job.needs.ok` | `needs` mit `approve` (Plan nur mit eigenen, rückgängigen Schritten; nie bei geteilten Aufträgen, `source: share`) | `approve` · `open` · `later` |
| `saga.job.done` | `done` mit `undo` (alle Änderungen rückgängig machbar) | `undo` · `quiet` |
| `saga.job.done.plain` | `done` ohne `undo` | `quiet` |
| `saga.job.failed` | `failed` | `open` |

Aktionen: `approve` „Passt, los“, `undo` „Rückgängig“, `later` „Später“, `quiet` „Gerade nicht“, `open` „Ansehen“
(ohne Token, öffnet `saga://job/<id>`). Ein Knopf ohne Token im Abo erscheint nicht (`open` immer). **K15:**
`approve`/`undo` nur entsperrt (iOS `.authenticationRequired`, Android `setAuthenticationRequired(true)` ab API 31;
darunter nie), nie ohne sichtbaren Inhalt (kein `detail` oder Vorschau verborgen), nie auf Uhr/Auto (Wear, CarPlay,
Android Auto: nur `later`/`quiet`), nie im Web (Service Worker: nur `later`/`quiet` + „Ansehen“). Kein Textfeld. Die
genaue Matrix (Kategorie × Gerät × gesperrt × Inhalt) steht in den Vektoren (`k15`). Apple Watch spiegelt iOS-Knöpfe;
das ist in 2.6 hingenommen (nur eigene, rückgängige Schritte).

Android-Kanäle (fest, nie umbenennen), Gruppe `G_NOTIFY`: `saga.jobs.needs.v1` „Braucht dich“ (hoch, `needs`) und
`saga.jobs.feedback.v1` „Rückmeldungen“ (normal, `done` und `failed`); `BigTextStyle`, `VISIBILITY_PRIVATE` mit neutraler
`publicVersion`. Schaltet die Person beide Kanäle ab, meldet die App `cats.jobs = false`.

### Abo

`POST /api/push/subscriptions` `caps` nimmt zusätzlich `"detail"` und `"actions"` an (alle Typen; wirksam nur auf
E2E-Wegen). Apps melden z. B. Android `["update", "widgets", "detail", "actions"]`, iOS `["widgets", "detail",
"actions"]`, Browser `["detail", "actions"]` (weiter ohne `update`, siehe Nutzlast 2).

## Widgets sofort aktuell: Widget-Push, Einzelseite, `cover_v` (2.6, Bugs-DB 2188)

Homescreen-Widgets (iOS WidgetKit, Android Glance) zeigen Änderungen von anderen Geräten sofort: Der Server schickt
nach einer Änderung, die ein eingerichtetes Widget zeigt, einen **stillen Push ohne Inhalt**; die App lädt ihre Widgets
neu. Additiv, ohne Migration, `MIN_APP` unverändert.

**Erkennen:** `GET /api/push` → `server.sub_caps` enthält `"widgets"` (dann gibt es auch `/api/app/widgets` und
`/api/app/page/{id}`). Ältere Server: fehlt – Widgets laden wie bisher nur nach Plan.

### Abo: Fähigkeit `widgets`

`POST /api/push/subscriptions` mit `caps` (Liste, siehe Push-Nutzlast 2) zusätzlich `"widgets"` = dieses Abo nimmt den
Widget-Push an. Nur Abo-Arten `apns`, `unifiedpush` und `stream`; VoIP (`apns-voip`), ntfy und Browser-Abos bekommen ihn
**nie**, auch mit der Fähigkeit nicht. Die iOS-App meldet nur `["widgets"]` (nicht `update`), Android `["update", "widgets"]`.

### Welche Widgets liegen auf dem Gerät: `PUT /api/app/widgets`

Der Server kennt die Widgets nicht von selbst – die App meldet sie je Geräte-Anmeldung (Sitzung nach `/app/resume` oder
`Authorization: Bearer hkd_…`; ohne Geräte-Anmeldung `400`, ohne Anmeldung `401`), nur wenn sich etwas ändert:

```json
PUT /api/app/widgets   {"pages": [812, 977], "today": true}
→ 200 {"ok": true, "pages": [812, 977], "today": true, "push": true}
GET /api/app/widgets   → {"pages": [812, 977], "today": true, "push": true}
```

- `pages`: IDs der Seiten/Datenbanken, die ein Widget zeigt (Seiten-Karte: die Seite; Datenbank-/Unterseiten-Widget: die
  Datenbank bzw. Elternseite), höchstens 64 gemerkt. Nur **eigene** Seiten werden gemerkt (nicht gelöscht, keine
  Vorlage), andere still weggelassen (Antwort zeigt, was gilt). `today`: ein Heute-/Aufgaben-Widget (auch
  Sperrbildschirm) liegt auf dem Gerät.
- `{"pages": [], "today": false}` = keine Widgets mehr, das Gerät bekommt keine Widget-Pushes. Der Server behält dabei nur
  die Zeitpunkte der in der letzten Stunde geplanten Pushes, damit eine neue Meldung die Stundengrenze nicht zurücksetzt.
  Endet die Geräte-Anmeldung (Abmelden, Gerät entfernen, überall abmelden), verschwindet der Eintrag sofort ganz.
- `push`: dieses Gerät hat ein Abo mit `widgets` (sonst kommt nichts an – z. B. Mitteilungen aus).
- Kein Ganzzahl-Array, IDs als Wahrheitswert, `today` kein Wahrheitswert, mehr als 256 Einträge → `400`; mehr als 30
  Meldungen je Minute → `429`. Gespeichert werden nur Kennungen (`user_kv` `app_widgets`), keine Titel.

### Wann der Server den Widget-Push schickt

An **alle** Geräte der Person mit passendem Eintrag – auch an das Gerät, das die Änderung ausgelöst hat (z. B. Häkchen im
Widget setzen):

| Änderung | trifft |
|---|---|
| Seite gespeichert (Titel, Symbol, Titelbild, Inhalt, Eigenschaften), angelegt, verschoben, gelöscht, archiviert | Widgets dieser Seite und ihrer Elternseite (Unterseiten-/Datenbank-Widget) |
| Zeile einer Datenbank (auch `POST /api/app/rows/{id}/check`) | Widgets der Datenbank und der Zeile |
| Seitenbaum umsortiert/verschoben | alle Seiten-Widgets des Geräts (die alte Elternseite ist unbekannt) |
| Aufgabe angelegt, abgehakt, wieder geöffnet, geändert, gelöscht; Zeile einer Aufgabenquelle | Heute-Widgets (bei Aufgabenquellen: aller Personen, die die Quelle abonniert haben) |

Termine aus angebundenen Kalendern lösen nichts aus (sie kommen von außen); dafür laden die Widgets weiter nach Plan.

**Drosselung und Bündeln** je Gerät: der erste Push etwa 3 s nach der Änderung (ein Schwall Speichervorgänge = ein Push),
danach höchstens einer je 60 s und höchstens 6 je Stunde (Apple drosselt stille Pushes, WidgetKit hat ein Tagesbudget
fürs Neuladen). Wartet schon ein Push, kommt kein zweiter – die App holt beim Neuladen ohnehin den neuesten Stand.
Admin-Umgebung: `SAGA_WIDGET_PUSH_GAP` (Sekunden, 1–3600), `SAGA_WIDGET_PUSH_HOUR` (1–60).

### Nutzlast

Ohne Titel, Namen oder Inhalte – Erkennungsmerkmal ist `kind`:

```json
{"title": "", "body": "", "url": "/", "tag": "widgets", "kind": "widgets.update", "ts": 1795699116, "ttl": 300,
 "v": 2, "lang": "de", "update": true}
```

- **APNs** (direkt mit eigenem Schlüssel und über das Push-Relais gleich): `apns-push-type: background`, Priorität 5,
  `rate: bg`, `aps` nur `{"content-available": 1}`, `apns-collapse-id` aus `u` + `widgets`, **`apns-expiration: 0`** –
  APNs hält für ein Gerät ohne Netz nur eine Mitteilung je App vor; ein verspäteter stiller Push würde eine wartende
  echte Mitteilung verdrängen. Abos mit Schlüsseln: die Felder verschlüsselt in `saga.c` wie jede Mitteilung. Kein
  WidgetKit-Push (`apns-push-type: widgets`) in 2.6 – dafür bräuchte die Widget-Erweiterung eine eigene Push-Freigabe.
  Die App ruft im Hintergrund `WidgetCenter.shared.reloadAllTimelines()`.
- **UnifiedPush / `stream`** (Android): Daten-Nachricht (Web-Push-verschlüsselt), `TTL: 300`, Topic `uwidgets`,
  `Urgency: normal`. Die App zeigt **nichts** an und plant das Neuladen der Glance-Widgets (WorkManager, mit Netz).
- Ältere Apps bekommen ihn nicht (sie melden die Fähigkeit nicht).

### Seiten-Karte: `GET /api/app/page/{id}` und `cover_v`

- `GET /api/app/pages` (App-Schlüssel `hk_…`) liefert je Seite zusätzlich `cover_v` und `updated` (Unix-Sekunden der
  letzten Änderung). `cover_v` = Versionsschlüssel (12 Hex-Zeichen) des Bildes, das `GET /api/app/page-image/{id}/cover`
  liefert (Titelbild, sonst erstes Bild im Inhalt); `""` = kein Bild (kein Abruf nötig). Er ändert sich, sobald sich das
  Bild ändert (nicht bei `cover_pos`).
- `GET /api/app/page/{id}`: **ein** Objekt wie in der Liste (`id, title, icon, kind, parent_id, cover, cover_pos, cover_v,
  updated`, bei Datenbanken `views`), gleiche Rechte: nur eigene, nicht gelöschte, nicht archivierte Seiten, keine
  Vorlagen; sonst `404 {"error": "not found"}`. Nur mit App-Schlüssel (Sitzung oder `hkd_` → `401`). Ein `404` **ohne**
  `error` kommt von einem älteren Server ohne den Endpunkt – dann wie bisher die Liste nehmen.
- Bild zwischenspeichern: gleicher `cover_v` wie beim gemerkten Bild → nicht neu laden. Anderer → laden mit eigenem
  Abfrage-Parameter, z. B. `GET /api/app/page-image/{id}/cover?w=640&v=<schlüssel>` (der Server ignoriert `v`; die
  Adresse ändert sich mit dem Bild, `Cache-Control: private, max-age=3600` ist dann richtig). Symbol-Bilder ebenso mit der
  Symbol-Adresse (`icon`) als Schlüssel.

## Leere Zustände und „Erste Schritte“ (2.6, Bugs-DB 2031)

**Leere Zustände:** Wo eine Liste leer ist (Chats, Aufgaben, Termine, Datenbank-Einträge, Seiten, Mit mir geteilt …),
zeigt jeder Client einen kurzen Satz, was hier erscheint, und **einen** klaren Knopf zum nächsten Schritt. Fehlt eine
Voraussetzung (z. B. Chats auf diesem Gerät nicht eingerichtet, kein Kalender verbunden), stehen deren Hinweis und Knopf
an seiner Stelle („Kalender verbinden“, „Jetzt einrichten“). Leere Zustände kommen ohne KI aus; die Kennenlernen-Karte der
KI (2.6, K-I) setzt später im leeren Zustand an. Web: Bauteil `HK.empty(opts)` in `static/common.js`.

**Erste Schritte:** Beim ersten Anmelden fragt der Client einmal „Möchtest du eine kurze Einführung?“. Ja → Saga legt eine
Seite „Erste Schritte“ mit einer Häkchenliste an und hakt Erledigtes selbst ab; Nein → nichts. Die Antwort gilt für alle
Geräte des Kontos (Server), die Frage kommt also nur einmal. Später unter Einstellungen › Hilfe wieder abrufbar.

| Aufruf | Antwort |
|---|---|
| `GET /api/first-steps` | `{enabled, ask, state: null|"yes"|"no", page: id|null, items: [{key, done}]}` – `ask: true` = jetzt fragen. Jeder Abruf hakt neu Erledigtes auf der Seite ab (App: beim Start bzw. beim Wechsel in den Vordergrund aufrufen) |
| `POST /api/first-steps {answer: "yes"}` | `{ok, page}` – legt die Seite an (bzw. neu an, wenn sie gelöscht wurde) und öffnet sie in der App |
| `POST /api/first-steps {answer: "no"}` | `{ok}` |

- `enabled: false` (Admin › Allgemein › „Erste Schritte anbieten“ aus): keine Frage, kein Eintrag in den Einstellungen;
  `POST` gibt 403.
- Punkte (`key`): `avatar` (Profilbild), `chat` (Chats eingerichtet, nur wenn Chats an sind), `app` (eine App gekoppelt),
  `page` (eigene Seite außer dieser), `task` (erste Aufgabe). Abgehakt wird nur Neues und jeder Punkt nur einmal – wer
  selbst wieder abhakt, behält das.
- Ältere Clients fragen nicht; die Seite bleibt eine normale Seite.

## Eigener Status: Verfügbar / Beschäftigt / Nicht stören (2.6, Bugs-DB 2029, `userstatus1`)

Je Konto ein Status mit optionalem Ende und kurzem Text. Erkennbar an `userstatus1` in `/api/version` (`status1` dort ist
weiterhin der Datenbank-Status aus 2.5 Paket 5) bzw. `userstatus1` in `GET /api/chat/me` → `features`. Additiv, `MIN_APP`
unverändert. Die Wirkung auf Anrufe (Anklopfen, zurückgehaltene Anrufe), Mitteilungen und die Anzeige bei anderen kommt
in den Schritten 2029-2 bis 2029-4; 2029-1 liefert Speicher, API, Ablauf und die Entscheidungsstelle im Server,
2029-3 die Wirkung auf Mitteilungen und die Sammelmeldung (unten).

| Aufruf | Antwort |
|---|---|
| `GET /api/account/status` | Ansicht (unten) |
| `PUT /api/account/status {state, until?, dur?, text?, source?, ver?}` | Ansicht; `409` mit Ansicht + `error`, wenn `ver` veraltet ist |
| `PUT /api/account/status/prefs {…Einstellungen, exceptions?}` | Ansicht; nur genannte Einstellungen ändern sich, `exceptions` ersetzt die ganze Liste |

(`GET /api/status` bleibt der Dienst-Status der Startseite.) Alle Antworten `Cache-Control: no-store`, Fehler `400 {error}`
ohne Wiederholung der Eingabe.

**Ansicht:** `{state, until, text, source, since, updated, ver, effective, why, quiet, in_call, prefs, exceptions, limits, now}`

- `state`: `available` · `busy` · `dnd` – der gesetzte Zustand, nach Ablauf (`until` ≤ jetzt) sofort `available`
  (`source: "system"`, Text weg); der Server räumt alle 30 s auf und meldet das.
- `until`: Ende (Unix-Sekunden) oder `null` = bis auf Weiteres. Beim Setzen `until` **oder** `dur` (Sekunden, ab 60),
  höchstens ein Jahr voraus; bei `available` immer `null`.
- `text`: höchstens 80 Zeichen (Steuerzeichen werden Leerzeichen), nur mit `source: "manual"`.
- `source`: `manual` (Person) · `focus` (Fokus/Konzentration des Geräts) · `system` (Server). Apps senden `manual` oder
  `focus`. **Fokus-Namen nie senden** – mit `focus` verwirft der Server jeden Text (RT-29); es gibt kein Feld dafür.
  Ein Fokus-Ende (`{state: "available", source: "focus"}`) hebt einen selbst gesetzten Status nicht auf (Antwort `kept: true`).
- `ver`: steigt bei jeder Änderung; mitschicken, um gleichzeitige Änderungen zu erkennen (409).
- `effective`: was gerade wirkt – `dnd` > Ruhezeit > `in_call` > `busy` > `available`; `why`: `manual` · `quiet`
  (Ruhezeit der Mitteilungen, `PUT /api/push/settings` → `quiet`) · `call` · `none`. `quiet`: Ruhezeit jetzt, `in_call`:
  gerade im Anruf.
- `limits`: `{text: 80, exceptions: 100, repeat_s: [30, 3600], until_max, dur_min}`.

**Einstellungen (`prefs`, Standard in Klammern):** `quiet_dnd` (true: Ruhezeiten zählen als geplantes Nicht stören),
`quiet_digest` (false: danach keine Sammelmeldung), `in_call` (`knock`: weitere Anrufe klopfen an; `busy`: besetzt),
`show_call` (true: andere sehen „im Anruf“), `busy` (`show`: nur Anzeige; `silent`: Mitteilungen ohne Ton), `repeat`
(true) und `repeat_s` (180: ruft dieselbe Person innerhalb dieser Sekunden erneut an, kommt der Anruf durch Nicht stören),
`mention_break` (false: Erwähnungen durchbrechen Nicht stören nicht).

**Ausnahmen (`exceptions`, höchstens 100):** kommen durch Nicht stören und Ruhezeiten.
`{type: "user", ref}` – Handle (`~…`, eigener Server) oder `~x@host` (anderer Server); zurück mit `name`.
`{type: "group", name}` – eine der **eigenen** Gruppen. `contact` und `e164` sind reserviert (400).

**Live:** `status.changed` mit der Ansicht – nur an die eigenen Verbindungen (andere Geräte gleichen ab).

### Wirkung auf Mitteilungen und Sammelmeldung (2029-3)

Ab 2029-3 entscheidet der Status, ob eine Mitteilung aufs Gerät geht (Push-Weiche im Server, keine App-Änderung nötig):

| Art | Verfügbar / Beschäftigt | Nicht stören (auch Ruhezeit mit `quiet_dnd`) |
|---|---|---|
| `chat.message`, `chat.mention`, `comment.mention`, `page.mention` | Mitteilung | keine Mitteilung, Glocke bleibt; Ausnahmen kommen durch, Erwähnungen nur mit `mention_break` |
| andere (`share.*`, `comment.*`, `call.missed`, Admin, Aufgaben, …) | Mitteilung | keine Mitteilung, Glocke bleibt; Ausnahmen kommen durch |
| `call`, `call.group` (klingeln) | wie bisher | entscheidet die Anruf-Weiche; ein zurückgehaltener Anruf (`chat_call.hold`) kommt **nie** als Mitteilung oder VoIP-Push |

- Der Server prüft beim Zustellen erneut: wird eine wartende Mitteilung erst nach dem Einschalten von Nicht stören
  zugestellt, entfällt sie.
- Beschäftigt mit `prefs.busy: "silent"`: Mitteilung ohne Ton – neues Feld `silent: true` in der Nutzlast (Web Push:
  `showNotification` mit `silent`, APNs ohne `sound`, ntfy Priorität 2). Fehlt das Feld, wie bisher mit Ton.
- Ruhezeit mit `quiet_dnd: false`: wie vor 2.6 – in der Ruhezeit keine Mitteilungen, ohne Ausnahmen.

**Sammelmeldung `status.digest`:** endet ein Nicht stören (selbst beendet, anderer Zustand, Ende eines Fokus-Status oder Ablauf
von `until`) und wurden währenddessen Mitteilungen zurückgehalten, kommt **genau eine** Sammelmeldung – auch wenn zwei Geräte
gleichzeitig beenden. Nach einer Ruhezeit (`why: "quiet"`) gibt es keine. Inhalt nur Zahlen, **nie Namen**:

- Live an die eigenen Verbindungen: `status.digest` `{messages, calls, other, since, until}` (`messages` = Chat-Nachrichten und
  -Erwähnungen, `calls` = verpasste Anrufe, `other` = übrige Mitteilungen; `since`/`until` = Zeitraum von Nicht stören).
- Mitteilung an die eigenen Geräte (nicht in einer Ruhezeit): `kind: "status.digest"`, `tag: "status-digest"`, `url: "/"`,
  `n` = Summe, `digest: {messages, calls, other}`, kein `actor`; `body` in der Sprache des Abos, z. B.
  „Während „Nicht stören“: 4 Nachrichten, 1 verpasster Anruf“ (en: “While “Do not disturb” was on: 4 messages, 1 missed
  call”). Apps können den Satz aus `digest` selbst bauen. Die Sammelmeldung ist kein abschaltbarer Bereich in
  `/api/push/settings` und erscheint nicht in der Glocke (die einzelnen Einträge stehen dort schon).

### Anzeige bei anderen (2029-4)

Der Status von Chat-Partnern kommt mit dem Online-Status-Abo (`POST /api/chat/presence`, Abschnitt „Online-Status“) –
zusätzlich `status`, für dieselben Personen (gemeinsamer, angenommener Chat), **auch bei `enabled: false`** (eigener
Online-Status aus) und auch für Personen, die ihren Online-Status nicht zeigen:

```json
{"enabled": true, "ttl": 90, "users": {"bert": {"online": true, "last": null}},
 "status": {"bert": {"s": "dnd", "until": 1792450200.0, "text": "Im Kundentermin"},
            "cora": {"s": "in_call"},
            "@~abcdefghijklmnop@b.example": {"s": "busy"}}}
```

- `s`: `available` · `busy` · `dnd` · `in_call`. Ruhezeiten (geplantes Nicht stören) sieht niemand sonst.
- `until`: Ende im **5-Minuten-Raster** (aufgerundet) – fehlt = bis auf Weiteres.
- `text`: nur bei selbst gesetztem Status (`source: "manual"`) und nur für Personen **desselben Servers**; ein
  Fokus-Name kommt nie vor (RT-29).
- `in_call`: nur, wenn die Person `show_call` an hat **und** beide den Online-Status zeigen; sonst steht dort der Status
  darunter (`available`/`busy`). Bei `dnd` nie `in_call`.
- Fehlt eine Person in `status`: kein Status bekannt (kein gemeinsamer Chat; anderer Server ohne `userstatus1` bzw. noch
  unbekannt) – nichts anzeigen.
- Live: `chat.status {"username": "bert", "status": {s, until?, text?} | null}` an Konten mit laufendem Abo – bei jeder
  Änderung (setzen, Ablauf, `show_call`, Anruf beginnt/endet, Online-Status ein/aus). `null` = nicht mehr bekannt →
  entfernen. `chat.presence` bleibt unverändert (ohne Status).
- Ausnahmelisten (`exceptions`) sieht nie jemand anderes und sie verlassen den Server nie.

### Anrufe und eigener Status (2.6, Bugs-DB 2029-2, `waiting1`)

Ob und wie ein Anruf bei der angerufenen Person klingelt, entscheidet der Server an einer Stelle (Anruf-Weiche) – für
1:1 direkt, 1:1 über Knoten und Einladungen in Gruppenanrufe, lokal und über Servergrenzen. Additiv, `MIN_APP`
unverändert; erkennbar an `waiting1` in `GET /api/calls/config` → `features`.

- **Nicht stören / Ruhezeit** (ohne Ausnahme): der Anruf wird angelegt, klingelt aber nicht – kein `call.ring` bzw.
  `call.invite`, kein Push. Die eigenen Geräte bekommen **`call.quiet`** `{call_id, chat_id, kind, media, from,
  from_device, ring_s, why: dnd|quiet, dm?}` (nur Anzeige, z. B. „Anruf von Ben – stumm“; annehmen geht weiter wie
  sonst). Die anrufende Seite sieht „klingelt“ bis `ring_s`, danach „verpasst“ (über Servergrenzen ohne neues
  Protokoll). Im Anruf-Objekt der angerufenen Person steht **`quiet: true`**; in `GET /api/calls/active` fehlt der
  Anruf für sie (ältere Apps klingelten sonst beim Laden). Ruft dieselbe Person binnen `repeat_s` (180 s) erneut an,
  klingelt es normal (Wiederholungsanruf); Ausnahmen klingeln immer.
- **Gruppenanruf und Nicht stören:** stille Einladung – `call.invite` mit `silent: true` und **`quiet: true`**, kein Push;
  das Anruf-Objekt trägt für diese Person `silent: true, quiet: true`. Sonst wie bisher (Gruppenanrufe sind nicht exklusiv).
- **Im Anruf – Anklopfen:** ein Gerät meldet mit `PUT /api/calls/caps` die Fähigkeit **`waiting1`**, wenn es einen
  zweiten Anruf während eines Gesprächs anzeigen kann (ohne zu klingeln, mit Annehmen/Ablehnen). Nur wenn **alle aktiven
  Chat-Geräte** (Lebenszeichen in 30 Tagen) `waiting1` melden, klopft ein weiterer Anruf an: `call.ring` (1:1 direkt)
  bzw. `call.invite` (1:1 über Knoten) mit **`waiting: true`**, kein Push; das Anruf-Objekt trägt `waiting: true` (auch
  für die anrufende Seite: „klopft an“). Sonst – oder mit der Einstellung `in_call: "busy"` – besetzt wie bisher.
- **„Nicht nerven“:** je anrufender Person ein Anklopfen je Gespräch. Jeder weitere Versuch endet sofort besetzt:
  `409 {ok: false, busy: true, again: true, error: "{name} telefoniert noch – du hast schon angeklopft."}` (über
  Servergrenzen im Auftrag `ring`/`dmhorn` als `{busy: true, again: true}`, ältere Server sehen nur `busy`). Jeder Versuch
  steht als Eintrag im Chat und in der Glocke (`call.missed`), ohne Push. Nach dem Gespräch kommt **ein** Push je
  anrufender Person zu ihren Versuchen (`call.missed`, `n` = Zahl der ungelesenen verpassten Anrufe dieses Chats, z. B.
  „3 verpasste Anrufe von Ben“).
- Ausnahme bzw. Wiederholungsanruf während Nicht stören, wenn die Person gerade telefoniert: klopft an (bzw. besetzt mit
  `in_call: "busy"`).
- **Annehmen nur ohne laufendes Gespräch (2.6, Bugs-DB 2376):** `POST /api/calls/{id}/answer` (bzw. bei 1:1 über Knoten
  `POST /api/calls/{id}/join` der angerufenen Person) antwortet `409 {ok: false, busy: true, in_call: true, error, call}`,
  solange die Person ein anderes angenommenes Gespräch hat – auch auf einem anderen eigenen Gerät oder in einem anderen
  Tab. Der Anruf klingelt bzw. klopft weiter an (Ablehnen geht). Es gibt nie zwei Gespräche parallel: „Beenden und
  annehmen“ heißt erst `POST /api/calls/{id}/end` des laufenden Gesprächs (bestätigt), dann annehmen. Ein Gerät ohne
  das laufende Gespräch zeigt beim Anklopfen nur „Ablehnen“.

| Ereignis / Feld | Bedeutung |
|---|---|
| `waiting1` (caps, `features`) | Gerät kann Anklopfen anzeigen / Server kann Anklopfen |
| `call.quiet` | zurückgehaltener Anruf (Nicht stören), nur an die eigenen Geräte |
| `waiting: true` (`call.ring`, `call.invite`, Anruf-Objekt) | Anklopfen – nicht klingeln, Hinweis im laufenden Gespräch |
| `quiet: true` (`call.invite`, Anruf-Objekt) | zurückgehalten bzw. stille Einladung |
| `again: true` (409 beim Anrufen) | schon angeklopft – besetzt bis zum Ende des Gesprächs |
| `in_call: true` (409 beim Annehmen) | eigenes anderes Gespräch läuft noch – erst beenden (2.6, Bugs-DB 2376) |
| `hold` (Chat-Eintrag `kind: "call"`, Glocke `call.missed`) | Grund der Weiche, nur für die angerufene Person (2.6, Bugs-DB 2375) |

**Grund am Chat-Eintrag und an der Glocke (2.6, Bugs-DB 2375):** Der Chat-Eintrag `kind: "call"` (1:1 direkt und 1:1 über
Knoten, nicht in Gruppen) trägt `hold`, wenn die Weiche eingegriffen hat: `dnd` (zurückgehalten – Nicht stören oder eine
Ruhezeit, die als Nicht stören zählt; beides heißt `dnd`), `knock` (angeklopft) bzw. `again` (schon angeklopft, sofort
besetzt). Das Feld sieht **nur die angerufene Person**: `GET /api/chats/{id}/messages?calls=1` entfernt es für die
anrufende Person (Absender des Eintrags) – Ruhezeiten sieht niemand sonst. Anzeige z. B. „Verpasster Anruf (Nicht
stören)“ bei `status: "missed"` und `hold: "dnd"`; die anrufende Seite zeigt wie bisher „nicht angenommen“. Die Glocke
`call.missed` der angerufenen Person trägt `hold` ebenso (in `GET /api/notifications` als Feld des Eintrags); bei `dnd`
gilt für Mitteilungen und Sammelmeldung weiter die Push-Weiche (kein Push während Nicht stören), bei `knock`/`again` wie
oben (Sammel-Push nach dem Gespräch). Über Servergrenzen ohne Protokolländerung: `hold` steht in den Einträgen des Servers
der angerufenen Person. Ältere Clients ignorieren das Feld.

### Hinweise für Apps (2.6, Bugs-DB 2029-6/7/8)

Erfahrungen aus iOS (2029-6), Android (2029-7) und Linux (2029-8) – keine Vertragsänderung, nur Stolpersteine:

- **Presence-Abo mit der Kennung aus `members[].username`:** `POST /api/chat/presence {users}` erwartet dieselben Namen wie
  die Chat-Mitglieder (lokal der Anmeldename, andere Server `@~x@host`) – nicht den Such-Handle `~x` aus der
  Personensuche (`/api/chat/people`, `members[].ref`). Mit dem Handle kommt kein Fehler, nur kein Eintrag in `users`
  und `status`. Ebenso sind die Schlüssel in `status` und `chat.status.username` diese Kennungen.
- **`waiting1` erst melden, wenn Anklopfen gebaut ist:** Der Server klopft nur an, wenn **alle** aktiven Chat-Geräte
  `waiting1` in `PUT /api/calls/caps` melden. Ein Gerät, das die Fähigkeit meldet, aber `waiting: true` an `call.ring` /
  `call.invite` nicht auswertet, klingelt mitten im Gespräch wie ein normaler Anruf. Wer Anklopfen nicht anzeigen kann,
  lässt `waiting1` weg – dann ist es für die Person besetzt wie bisher.
- **Anklopfen kommt ohne Push:** `call.ring`/`call.invite` mit `waiting: true` (und `call.quiet`) gehen nur über den
  Live-Kanal. Während eines eigenen Gesprächs den Live-Kanal offen halten – auch im Hintergrund bzw. bei gesperrtem
  Bildschirm (iOS: CallKit-Gespräch, Verbindung erst mit dem Ende des Gesprächs schließen) –, sonst kommt das Anklopfen
  nie an. Im CallKit-Gespräch Anklopfen als eigene Leiste zeigen, nicht als zweiten CallKit-Anruf („Halten und
  annehmen“ gibt es in Saga nicht); „Beenden und annehmen“ erst nach bestätigtem `POST /api/calls/{id}/end`.
- **Fokus / System-„Nicht stören“ nur als `{state, source: "focus"}`:** kein Text, kein Name des Fokus oder Modus
  (RT-29). Beginn: `{"state": "dnd"|"busy", "source": "focus"}`, Ende: `{"state": "available", "source": "focus"}` – ein
  selbst gesetzter Status bleibt dabei stehen (`kept: true`). Ein Fokus-Beginn ersetzt dagegen auch einen manuellen
  Status.
- **Zuletzt gemeldeten Fokus-Stand dauerhaft merken** (je Konto, über Prozess-Neustarts): nur senden, wenn sich der
  Zustand des Geräts gegenüber dem zuletzt gemeldeten geändert hat. Wer bei jedem Start (auch Push-Wecken im
  Hintergrund) den aktuellen Zustand erneut meldet, überschreibt still einen Status, den die Person inzwischen selbst
  gesetzt hat – z. B. „Verfügbar“ trotz eingeschaltetem System-„Nicht stören“ wird beim nächsten Start wieder zu
  „Nicht stören“. Ohne Sitzung den Wechsel vormerken und beim nächsten Laden senden. Android bekommt
  `ACTION_INTERRUPTION_FILTER_CHANGED` nur bei laufendem Prozess – beim Start mit dem gemerkten Stand abgleichen.

## Kontakte (2.6, Bugs-DB 2027a, `contacts2`)

Adressbuch je Konto: Personen aus gemeinsamen Chats (wie `contacts1`, `docs/APP-API-CHAT.md` §7) **und** selbst angelegte
Kontakte – jeweils mit eigenen Feldern „Name für mich“, Anrede (du/Sie), Grußform, Telefonnummern und E-Mail-Adressen.
Erkennbar an `contacts2` in `/api/version` → `features` und in `GET /api/chat/me` → `features`. Additiv, `MIN_APP`
unverändert; `GET/DELETE /api/chat/contacts` bleiben wie in 2.5 (dazu `contact_id`).

**Grundsätze:** Ein Kontakt vergibt **keine Rechte** (wer mich anschreiben darf, entscheidet weiter nur der Chat-Kontakt
bzw. „nur gemeinsame Gruppen“). Saga-Adressen entstehen **nur aus gemeinsamen Chats** – sie lassen sich weder anlegen
noch ändern noch einzeln löschen (`fixed: true`). Nur ich sehe meine Kontakte; fremde IDs → `404`. Das Adressbuch
verlässt den Server nie (keine Föderation; die Person erfährt nichts davon). Anrede und Grußform setzt nur die Person
selbst – nie aus Chats abgeleitet. Nummern und Mails stehen nie im Server-Log und nie in Fehlertexten.

| Aufruf | Antwort |
|---|---|
| `GET /api/contacts?q=&limit=200&offset=0` | `{contacts: [Kontakt…], total}` – zuletzt zuerst |
| `GET /api/contacts/{id}` | Kontakt · `404` |
| `POST /api/contacts {own_name, form?, salutation?, addrs: [{kind, value, type?}], cc?}` | `201` Kontakt (`origin: "manual"`) |
| `PATCH /api/contacts/{id} {ver, own_name?, form?, salutation?, addrs?, cc?}` | `200` Kontakt · `409 {error, contact}` bei veraltetem `ver` |
| `DELETE /api/contacts/{id}` | `{ok: true}` · `404` |
| `GET /api/contacts/settings` | `{cc}` – Landesvorwahl für nationale Nummern, z. B. `"49"`, oder `null` |
| `PUT /api/contacts/settings {cc}` | `{cc}` – `"49"`, `49`, `"+49"` oder `null` (entfernen) |

Sitzung bzw. App-Schlüssel mit `X-Saga: 1` (sonst `401`), alle Antworten `Cache-Control: no-store`. Lesen 60, Schreiben
30 Anfragen je Minute und Konto, sonst `429 {error}`. Fehler `400 {error}` (übersetzt, ohne Eingabewerte).
API-Tokens (`sga_`) und MCP kommen an das Adressbuch in 2027a nicht heran.

**Kontakt-Objekt:**

```json
{"id": 17, "ver": 3, "origin": "chat", "name": "Anna Berg", "own_name": null,
 "saga": {"ref": "~k3…", "remote": false, "host": null, "sub": "", "avatar": "/api/avatar/…", "ready": true, "gone": false},
 "form": "informal", "salutation": "Liebe Anna",
 "addrs": [{"id": 51, "kind": "saga", "value": "~k3…", "type": null, "fixed": true},
           {"id": 52, "kind": "e164", "value": "+491701234567", "type": "mobile", "fixed": false},
           {"id": 53, "kind": "email", "value": "anna@example.org", "type": "work", "fixed": false}],
 "last_at": 1793460000.5, "created": 1793000000.0, "updated": 1793460000.5}
```

| Feld | Bedeutung |
|---|---|
| `id`, `ver` | Kennung; `ver` steigt bei jeder Änderung – bei `PATCH` mitschicken (Pflicht) |
| `origin` | `chat` (aus einem gemeinsamen Chat entstanden) · `manual` (selbst angelegt, bzw. Person/Server weg und der Kontakt hatte eigene Daten) |
| `name` | zum Zeigen: `own_name`, sonst der Name der Person (wie `/api/chat/contacts`), sonst die erste Nummer/Mail |
| `own_name` | „Name für mich“ (≤ 120 Zeichen) oder `null`. Nur in Kontaktliste und -detail, **nicht** in Chats |
| `saga` | erste feste Adresse mit Live-Angaben wie `/api/chat/contacts` (`ref` für `POST /api/chats`: lokal `user`, fremd `handle`) – oder `null` |
| `form` | `informal` (du) · `formal` (Sie) · `null` (nicht gesetzt) |
| `salutation` | Grußform, z. B. „Liebe Anna“ (≤ 80 Zeichen) oder `null` |
| `addrs[]` | feste zuerst. `kind`: `saga` (`~…`, dieser Server) · `fed` (`~x@host`, anderer Server) · `e164` · `email`; `type`: `mobile` · `home` · `work` · `other` · `null`; `fixed`: aus einem Chat, unveränderlich |
| `last_at` | letzte gemeinsame Chat-Aktivität (Unix-Sekunden) oder `null`; sortiert wird nach `last_at`, sonst `updated` |

**Anlegen/Ändern:** `own_name` ist bei `POST` Pflicht, dazu mindestens eine Nummer oder Mail (`kind` nur `e164` oder
`email`). `PATCH` ändert nur genannte Felder; `null` bzw. `""` leert `own_name`/`form`/`salutation` (bei manuellen
Kontakten bleibt `own_name` Pflicht und mindestens eine Adresse). `addrs` **ersetzt die privaten Adressen**: feste
bleiben immer (Apps dürfen die Liste aus `GET` unverändert zurückschicken – unveränderte feste Einträge werden
übergangen, andere `saga`/`fed`-Werte → `400`); ein Eintrag mit gleichem Wert behält seine `id` (Typ und Reihenfolge
neu), fehlende werden gelöscht. Doppelte Werte in der Anfrage zählen einmal.

- **Telefonnummer** → E.164 `+491701234567`: Leerzeichen, `-`, `/`, `.`, Klammern und `(0)` nach der Landesvorwahl
  fallen weg; `00…` wird `+…`; `0…` (national) nur mit Landesvorwahl – aus `cc` der Anfrage, sonst (fehlt, `null`
  oder `""`) aus `/api/contacts/settings` –, ohne → `400`. Danach muss `^\+[1-9]\d{7,14}$` passen. Apps schlagen die Landesvorwahl aus
  der Region des Geräts vor (einmal `PUT /api/contacts/settings`). Das nationale Präfix richtet sich nach der
  Landesvorwahl (Bugs-DB 2400): meist fällt die `0` weg; bei `39`, `378`, `225` und `229` gehört sie zur Nummer und bleibt
  (`06 1234 5678` → `+390612345678`, ebenso `+39 (0)6 …`); bei `36` fällt `06` weg (`06 30 123 4567` → `+36301234567`,
  eine einzelne `0` vorn → `400`); wo eine führende `0` kein Präfix ist (u. a. `1`, `7`, `30`, `34`, `351`, `420`, `45`,
  `47`, `48`, `52`; ebenso das ungenutzte `379` – Vatikan-Nummern sind `+39 06 698…`) → `400` mit Hinweis, die Nummer mit `+`
  einzugeben. Apps schicken weiter nur `cc` und die Eingabe.
- **E-Mail:** höchstens 254 Zeichen, genau ein `@`, keine Leer-, Steuer- oder unsichtbaren Formatzeichen und keines von
  `,` `;` `?` `&` `#` `<` `>` `"` (ein Wert ist genau ein Empfänger; Bugs-DB 2399) → sonst `400`; die Domain wird klein
  geschrieben, der Teil vor `@` bleibt, wie eingegeben. Clients bauen `mailto:` je Teil kodiert (`encodeURIComponent`
  für den Teil vor und nach dem `@`).
- **Grenzen:** je Kontakt höchstens 10 Nummern und 10 Mails, je Konto 2000 manuelle Kontakte → `400`.
- **Doppelt:** gibt es den Wert schon bei einem anderen meiner Kontakte → `409 {error, contact_id}` (nie der Wert);
  die App kann zu diesem Kontakt springen. Bei anderen Konten darf derselbe Wert stehen.

**Suche** `q`: Teilwort in `name`, „Name für mich“, Name der Person, Unterzeile, Mail; ab 3 Ziffern auch die Ziffern
der Nummern (`0170 123` findet `+49170123…`). Der Suchbegriff steht nicht im Zugriffs-Log.

**Löschen** entfernt den Kontakt samt Nummern/Mails; seine Saga-Adresse verschwindet auch aus den Chat-Vorschlägen
(`/api/chat/contacts`, wie „Aus Kontakten entfernen“, mit Live `chat.contacts {ref, hidden: true}` für ältere Apps).
Ein neuer gemeinsamer Chat legt wieder einen **leeren** Kontakt an. Umgekehrt löscht das alte `DELETE
/api/chat/contacts/{ref}` den Adressbuch-Eintrag nur, wenn er leer ist.

**Entstehen und Vergehen:** Jeder Chat-Kontakt (`contacts1`) hat genau einen Adressbuch-Eintrag (`origin: "chat"`,
beim Update auf 2.6 einmalig übernommen, Migration 38; ausgeblendete nicht). Wird das Konto der Person gelöscht, die
Person auf ihrem Server gelöscht (`person.gone`) oder der Server entfernt, geht ein leerer Kontakt mit; einer mit
eigenen Daten bleibt als `manual` ohne die Saga-Adresse. Mit dem eigenen Konto geht das ganze Adressbuch.

**Live:** `contacts.changed {id}` bzw. `{id, deleted: true}` nur an die eigenen Verbindungen (ohne Inhalt) – Kontakt
bzw. Liste neu laden. Kommt auch, wenn ein Chat einen Kontakt anlegt oder Person/Server wegfallen.

**Persönliches Backup:** `daten.json` → `contacts` `[{own_name, origin, form, salutation, created, updated, addrs:
[{kind, value, type, fixed}]}]` (Kategorie Einstellungen; feste Adressen als Handle, nie Anmeldename), Landesvorwahl in
`settings["contacts.cc"]`. Einspielen mit `{contacts: true}`: feste Adressen nur, wo ein gemeinsamer Chat-Kontakt besteht
(dann leere Felder füllen, fehlende Nummern/Mails ergänzen); sonst wird ein Kontakt mit eigenen Daten `manual` ohne
Saga-Adresse, ein leerer verworfen; schon vorhandene Werte werden übersprungen; zweimal einspielen legt nichts doppelt
an. Zusammenfassung: `address_book` = angelegte bzw. ergänzte Kontakte.

**Nicht in 2027a:** Status-Ausnahmen mit `{type: "contact"}`/`{type: "e164"}` bleiben `400`; Export ins System-Adressbuch
(2027b), „Über Saga anrufen“ (3.0), Eingabe von `name@domain` als Fed-Adresse.

**Für Apps:** nur mit `contacts2` anbieten; Liste, Detail (feste Saga-Zeile mit „Nachricht“, `tel:`/`mailto:` für die
anderen), Bearbeiten (Name für mich, Anrede —/du/Sie, Grußform, Nummern/Mails mit Typ), Neuer Kontakt, Löschen mit
Bestätigung. Bei `409` mit `contact` den neuen Stand übernehmen und die Eingabe erneut anbieten. Unbekannte Felder
ignorieren.

**Weichen für später** (vorgesehen, in 2027a nicht gebaut – damit spätere Schritte das Adressbuch nicht umbauen müssen):

- **Kollegin, Pläne mit Kontakten (K-E):** Pläne adressieren Kontakte als `contact:<id>` (die Muster in
  `saga/tools.py` `_READ_RE` und `saga/ai_ctx.py` `READ_RE` lassen das schon zu). Ob eine ID der Person gehört, prüft
  ausschließlich `contacts.owned(c, uid, ids)` (fremde und unbekannte IDs fehlen in der Antwort) – nie eine eigene
  Abfrage auf `contact`.
- **Anrede für die Kollegin (K-H):** `form`/`salutation` liest die Kollegin nur über eine eigene Lesefunktion im
  Kontakte-Modul, die genau diese beiden Felder eines eigenen Kontakts liefert – nicht über `GET /api/contacts` und nie
  aus Chats abgeleitet (RT-41). Gesetzt wird beides weiter nur von der Person selbst.
- **Export ins System-Adressbuch (2027b, Saga 2.6):** iOS/Android bieten im Kontakt-Detail „Zu Kontakten hinzufügen“
  und öffnen den System-Dialog vorausgefüllt (iOS `CNContactViewController(forUnknownContact:)`, Android
  `ACTION_INSERT_OR_EDIT`) – ohne Kontakte-Berechtigung, ohne Lesen, ohne Abgleich. **Kein eigener API-Aufruf:** die
  Apps bauen die Vorbefüllung aus dem schon geladenen Kontakt. Übertragen werden nur der Name („Name für mich“, sonst
  Name der Person; nie der Rückfall-Name oder eine Kennung), gültige E.164-Nummern und Mails (genau ein Empfänger) mit
  Typ, je höchstens 10; nie feste Saga-Adressen, Anrede oder Grußform. Laufender Abgleich (W3) ist nicht gebaut.
- **Öffentliche Adressen `name@domain` (2113, Saga 2.7):** werden `kind: "fed"` mit dem Wert `name@domain`; Eingabe in
  2027a abgelehnt (`400`). Apps überspringen unbekannte `kind`-Werte wie unbekannte Felder.
- **Telefon, Anrufer-Erkennung und Status-Ausnahmen (3.0-A):** Zuordnung „wer ruft an / wen rufe ich“ über
  `contacts.contact_for(c, uid, kind, value)` (Wert schon normalisiert, z. B. E.164) bzw. `contacts.addresses(c, uid,
  id)`. Die Status-Ausnahmen `{type: "contact"}` und `{type: "e164"}` sind reserviert und bleiben bis dahin `400`
  (`user_status.EXC_RESERVED`); wer sie freischaltet, löst sie über `contact_for()` auf.

## Verlangter zweiter Faktor: strenge Sperre (2.6, Bugs-DB 2777/2787, `mfagate1`)

**Server-Schalter, Standard AUS:** Alles in diesem Abschnitt gilt nur, wenn der Admin „Strenge Sperre bis zur
Einrichtung“ einschaltet (Admin-Bereich › Allgemein › Zweiter Faktor, bzw. `python run.py einstellen mfa_strict=1`;
Notausgang `mfa_strict=0`). Aus = Verhalten wie vor 2777: Sitzungen, Geräte und Schlüssel von vor der Richtlinie
bleiben, nur neue App-Anmeldungen sind gesperrt (2710, ohne `code`). Eingeschaltet wird erst, wenn die Apps die
Antworten unten kennen (Bugs-DB 2786). `mfagate1` steht nur bei eingeschaltetem Schalter in `features` von
`GET /api/version`.

Verlangt die Richtlinie (Admin-Bereich › Allgemein › „2FA verlangen“: Admins bzw. alle) für ein Konto einen zweiten
Faktor und hat das Konto noch keinen Passkey und keine Authenticator-App, erreicht **jeder** Zugang dieses Kontos nur
noch eine feste Erlaubnisliste (`saga/mfa_gate.py`, `ALLOW`). Das gilt auch für Sitzungen, Geräte und Schlüssel, die
schon vor dem Einschalten bestanden. SSO-Konten sind nie betroffen (den Faktor prüft der Anbieter).

**Erlaubt:** Einrichtung (`GET /security`, `GET /api/account/security`, `POST /api/account/security/options|confirm`,
`POST /api/account/passkeys/options`, `POST /api/account/passkeys`, `PATCH|DELETE /api/account/passkeys/{id}`,
`POST /api/account/totp/setup|confirm`, `DELETE /api/account/totp`, `POST /api/account/recovery`), Abmelden
(`GET|POST /logout`, `POST /app/forget`), Anmelden bzw. Konto wechseln (`/login…`, `/login/sso`, `/auth/callback`,
`GET /app/login`, der erste Schritt von `GET /oauth/authorize` ohne `r=`), dazu `/static/…`, `/i18n/{lang}.js`,
`/manifest.webmanifest`, `/lang`, `/healthz`, `/api/version` und `POST /api/client/log`.

**Alles andere** (auch künftige Endpunkte) lehnt der Server an einer Stelle ab:

| Weg | Antwort |
|---|---|
| Browser-Navigation (GET/HEAD bzw. Formular-POST ohne `X-Saga`, ohne `Authorization`) | `303` nach `/security`; das Ziel bleibt als sicheres „Weiter“ erhalten (gleiche Regeln wie nach der Anmeldung) |
| API, Apps, MCP, `/api/v1`, OAuth-Zugriffstoken, Medien-Token | `403 {"error": "<Text>", "code": "mfa_setup_required", "mfa_setup": true, "url": "<BASE_URL>/security"}` |
| `POST /app/resume` (Geräte-Schlüssel im Körper) | dieselbe `403`; der Geräte-Schlüssel bleibt gültig |
| WebSocket-Routen (z. B. `/api/horn/ctl`) | Ablehnung vor dem Aufbau (HTTP 403) |
| WebSocket `/api/collab`, `/api/push/stream` | nach dem Aufbau Schließcode `4430` |
| schon offene Verbindungen | Live-Kanal `/api/events`: `bye {"reason": "mfa", "code": "mfa_setup_required"}`; `/api/push/stream` und `/api/collab` (dort vorher `bye {reason: "mfa"}` je Seite): Schließcode `4430` – binnen etwa 30 Sekunden |
| laufende und klingelnde Anrufe | enden (`call.state` mit `reason: "gone"`, wie bei einem abgemeldeten Gerät); `/alive` und `/signal` antworten mit der `403` |

Das gilt für jeden Auslöser: Schalter eingeschaltet, Richtlinie verschärft („niemand“ → Admins/alle) oder Faktor vom
Admin zurückgesetzt.

**Hintergrund (Bugs-DB 2787):** Solange die Sperre für ein Konto gilt, ruht auch, was der Server von sich aus tut:
ausgehende Webhooks werden zurückgehalten (nicht verworfen, kein Fehlversuch), Mitteilungen gehen auch an schon
registrierte Push-Abos nicht hinaus (APNs/FCM/UnifiedPush/Web Push/Push-Verbindung; kein Ersatz-Hinweis), Aufträge der
Kollegin machen keinen Schritt und keinen Modellaufruf. Nach der Einrichtung läuft alles von selbst weiter (Webhooks
und Aufträge binnen einer Minute); verpasste Mitteilungen werden nicht nachgeschickt.

**Alte Apps erkennen (2882):** `/api/version` liefert neben `min_app` das Feld `min_app_strict` (Zeichenkette oder `null`): die erste
App-Version, die diese Sperre versteht (`MFA_STRICT_MIN_APP` in `version.py`), auch solange der Schalter noch aus ist. Eine App
rechnet `noetig = max(min_app, min_app_strict)` und zeigt bei kleinerer eigener Version einen deutlichen, nicht wegklickbaren
Update-Hinweis. Bei `403`/`503` mit `code: mfa_setup_required` oder Schließcode `4430` holt sie `/api/version` neu (höchstens einmal je
Minute), statt „Server nicht erreichbar“ zu melden. Unlesbare Versionen lösen keinen Hinweis aus.

`/app/exchange`, `/app/pair`, `/app/device`, `POST /api/settings/tokens` und die OAuth-Zustimmung antworteten schon
vorher so (Bugs-DB 2710) und tragen bei eingeschaltetem Schalter ebenfalls `code: "mfa_setup_required"`. Server-zu-Server-Wege
(Föderation, `/internal/…`, Knoten) bringen keine Kennung einer Person mit und bleiben offen. Nach der Einrichtung
gilt der Zugang sofort wieder (dieselbe Sitzung, dieselben Schlüssel); setzt ein Admin die Faktoren zurück, greift die
Sperre nach höchstens 10 Sekunden.

**Was Apps tun sollen (iOS, Android, Linux, Mac):**
- `403` mit `code == "mfa_setup_required"` (bzw. `mfa_setup: true`) ist **kein** Rechte- oder Anmeldefehler: nichts
  löschen (keinen Geräte-Schlüssel, keinen App-Schlüssel, keine Zwischenspeicher, Chat nicht abschalten), nicht
  `/app/resume` versuchen, nicht wiederholen. Stattdessen einen eigenen Zustand „Zweiter Faktor nötig“ zeigen:
  `error` als Text, Knopf „Im Browser einrichten“ öffnet `url` (am besten mit `?user=<Anmeldename>`, siehe
  Einstellungen › Sicherheit), dazu „Abmelden“ (`POST /app/forget`).
- Auch `POST /app/resume` kann diese `403` liefern – dann den Geräte-Schlüssel **behalten** (bisher löschen alle Apps
  ihn bei 401/403 und melden ab).
- WebSocket-Schließcode `4430` (Push-Verbindung, Live-Bearbeiten) bzw. Live-Kanal `bye` mit `reason: "mfa"`: nicht
  neu verbinden, Hintergrund-Sync anhalten, denselben Zustand zeigen. Wiederholungs-Warteschlangen (z. B. 429 auf
  `/signal`, Bugs-DB 2437) wiederholen `403 mfa_setup_required` nie und verwerfen, was noch wartet.
- Zurück aus dem Browser (App wieder im Vordergrund) bzw. auf „Erneut prüfen“: `POST /app/resume` bzw. die
  abgewiesene Anfrage wiederholen – `200` heißt eingerichtet, dann normal weitermachen (Push-Verbindung neu
  aufbauen); wieder `403 mfa_setup_required` heißt noch offen. Mit gültiger Sitzung zeigt auch
  `GET /api/account/security` den Stand (`required`, `enabled`).
- Ältere Server: kein `code`, nur `mfa_setup: true` an einzelnen Endpunkten (2710) – gleich behandeln.
- Ältere Apps: `/app/resume` mit `403` lässt sie wie bisher abmelden; die neue Anmeldung im Browser führt dann über
  die Einrichtung zurück in die App.
