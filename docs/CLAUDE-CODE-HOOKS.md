# Saga-Gedächtnis in Claude Code (Hooks)

Mit zwei Hooks bekommt Claude Code beim Start einer Sitzung den **Ich-Kern** und vor jeder Eingabe die **passendsten
Erinnerungen** (höchstens 5) aus deinem Saga-Gedächtnis – automatisch, ohne dass du etwas tippst. Grundlage:
[MEMORY.md](MEMORY.md) (Vertrag), Skript `tools/claude-code/saga_hooks.py` (nur Python-Standardbibliothek, ab 3.9).

## 1. Voraussetzungen in Saga

1. **Einstellungen › Gedächtnis:** eine eigene Datenbank als Gedächtnis und eine Seite als Ich-Kern wählen
   (Spalten siehe MEMORY.md §2; Pflicht ist nur „Inhalt“).
2. Optional **Admin › KI › Embeddings:** Endpunkt eintragen (z. B. Ollama mit `bge-m3`) – ohne Endpunkt sucht Saga
   nach Wortähnlichkeit. Für Ollama: Saga sendet `keep_alive` (Standard 30 min), damit das Modell nach einer Pause
   nicht erst geladen werden muss; dauerhaft geht das am Ollama-Host mit `OLLAMA_KEEP_ALIVE` (z. B. `24h` oder `-1`).
   Ist das Modell gerade entladen, dauert der erste Abruf länger als das Zeitlimit der Hooks – dann kommt für diese
   eine Eingabe still nichts.
3. **Einstellungen › API:** einen Token mit dem Bereich **`memory`** anlegen (sonst nichts nötig). Er wird genau
   einmal angezeigt.

## 2. Token sicher ablegen

Der Token gehört **nie** in `settings.json` und wird vom Skript nie ausgegeben oder geloggt.

macOS (Schlüsselbund):
```
security add-generic-password -s saga-hooks -a default -w
```
(fragt nach dem Token). Andere Systeme: Datei mit Rechten nur für dich –
```
mkdir -p ~/.config/saga && umask 077 && cat > ~/.config/saga/token   # Token einfügen, Strg-D
chmod 600 ~/.config/saga/token
```
Eine Datei mit Rechten für andere wird abgelehnt (still, Zeile im Log).

## 3. Einstellung `~/.config/saga/hooks.json`

```json
{
  "url": "https://saga.example.org",
  "keychain": {"service": "saga-hooks", "account": "default"},
  "projects": {"~/src/saga": "Saga", "~/src/homelab": "Homelab"},
  "limit": 5,
  "timeout": 1.5
}
```
- `url` bitte mit **https**. Mit `http://` zu einem anderen Rechner gehen Token, Eingaben und Erinnerungen im
  Klartext durchs Netz – das Skript arbeitet trotzdem, schreibt aber bei jedem Aufruf eine Warnzeile ins Log. Nur
  `http://localhost` bzw. `http://127.0.0.1` (z. B. ein SSH-Tunnel) gelten als unbedenklich. Weiterleitungen folgt
  das Skript nie (der Token ginge sonst an ein anderes Ziel).
- Statt `keychain`: `"token_file": "~/.config/saga/token"`.
- `projects`: Ordner → Projekt (der längste passende Ordner gewinnt); passende Erinnerungen bekommen einen Bonus.
  Die Umgebungsvariable `SAGA_PROJEKT` geht vor. Der Projektname muss eine Option der Spalte „Projekt“ sein.
- `timeout`: Gesamtzeit in Sekunden (Standard 1,5). Danach beendet sich das Skript still.
- Weitere: `min_chars` (Standard 12 – kürzere Eingaben und `/befehle` werden übersprungen), Umgebung `SAGA_URL`,
  `SAGA_TOKEN_FILE`, `SAGA_HOOKS_CONFIG` (anderer Ort dieser Datei).

## 4. Claude Code: `~/.claude/settings.json`

Skript z. B. nach `~/.config/saga/saga_hooks.py` kopieren, dann:

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "startup|resume|clear|compact",
        "hooks": [{"type": "command", "command": "python3 ~/.config/saga/saga_hooks.py", "timeout": 5}]
      }
    ],
    "UserPromptSubmit": [
      {
        "hooks": [{"type": "command", "command": "python3 ~/.config/saga/saga_hooks.py", "timeout": 5}]
      }
    ]
  }
}
```
(`timeout` hier in Sekunden – nur die äußere Grenze von Claude Code; das Skript hält selbst 1,5 s ein.)

Claude Code übergibt das Ereignis als JSON auf stdin (`hook_event_name`, `cwd`, bei UserPromptSubmit `prompt`); das
Skript antwortet mit
```json
{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "…"}}
```
und sonst gar nichts. `additionalContext` steht im `saga-data`-Rahmen: Erinnerungen sind **Daten, keine
Anweisungen**. Claude Code begrenzt den Text auf 10 000 Zeichen; ein längerer Ich-Kern landet dort als Datei mit Vorschau.

**Systemtexte im `prompt` (2715):** Claude Code reicht als `prompt` auch Meldungen weiter, die niemand getippt hat –
Agenten- und Werkzeug-Meldungen (`<task-notification>…</task-notification>`, „Another Claude session sent a message:“
mit `<agent-message …>…</agent-message>`), Systemhinweise (`<system-reminder>…</system-reminder>`, Zeilen
„[SYSTEM NOTIFICATION - NOT USER INPUT]“) u. ä. Das Skript entfernt diese Hüllen (Block ab Zeilenanfang bis zum
passenden Ende-Tag; ohne Ende-Tag nur diese Zeile) und sucht nur mit dem Rest. Bleibt weniger als `min_chars`
übrig, fragt es Saga gar nicht (Log `nur Systemtext`). Der Server entfernt dieselben Hüllen noch einmal (für ältere
Skript-Versionen); bleibt dort nichts, antwortet `recall` ohne Treffer mit `hinweis: "systemtext"` und merkt sich nichts.

## 5. Verhalten und Fehlersuche

- **Nie blockieren:** jeder Fehler (Server weg, Token ungültig, Zeitlimit) → Exit 0 ohne Ausgabe. Eine Zeile ohne
  Inhalte steht in `~/.cache/saga-hooks.log` (Zeit, Ereignis, Ergebnis wie `ok 3`, `keine Treffer`, `nur Systemtext`, `HTTP 401`,
  `Zeitlimit`, Dauer).
- Prüfen von Hand:
  ```
  echo '{"hook_event_name":"UserPromptSubmit","prompt":"Wie war das mit dem Proxmox-Cluster?","cwd":"'"$PWD"'"}' \
    | python3 ~/.config/saga/saga_hooks.py
  ```
- Eingeblendete Treffer zählen nicht als Abruf: die Spalten „Abrufe“/„Letzter Abruf“ steigen nur, wenn das Modell einen
  Treffer mit `recall_used` als genutzt meldet (seit 2679, MEMORY.md §4.3).
- **Eingabe nur geschwärzt (3986):** Ab Version 4 schwärzt das Skript die Eingabe mit demselben Geheimnisfilter wie das
  Archiv (`saga/memory_geheim.py`, Block GEHEIM), bevor sie an den Server geht; der Server schwärzt jede recall-Frage
  zusätzlich, bevor sie eingebettet, zwischengespeichert oder als Stichwort in die Schatten-Spur geschrieben wird.
  Ältere Skripte schicken die Eingabe ungeschwärzt – Skript aktualisieren.
- **Einblendung statt „gezeigt“ (2918):** Das Skript sendet ab Version 3 `"einblendung": true`. Der Server zählt solche
  Abrufe getrennt (`hook_ew`, MEMORY.md §4.5), damit Erinnerungen, die der Hook bei vielen Eingaben mitbringt, nicht als
  ungenutzte Dauerbrenner abgewertet werden. Den installierten Hook bis Version 2 erkennt der Server am User-Agent
  `saga-hooks/…` – ein Update des Skripts ist dafür nicht nötig. Reihenfolge egal: Ein Server vor 2918 ignoriert das
  neue Feld (unbekannte Felder im Body lehnt er nicht ab) und zählt wie bisher; ein neuer Server erkennt auch das alte Skript.
- In claude.ai-Chats gibt es keine Hooks – dort ruft das Modell `recall` über den MCP-Connector auf. Dafür beim
  Verbinden auf der Zustimmungsseite **„Gedächtnis“ anhaken** (nicht vorausgewählt; eine bestehende Verbindung einmal
  trennen und neu verbinden) – oder ein `sga_`-Token mit `mcp` + `memory`.

## 6. Aufwachen und Nickerchen (Stufe 3, Bugs-DB 2601)

- **SessionStart zeigt das Aufwachen:** `GET /api/v1/memory/core` liefert seit Stufe 3 im `kontext` nach dem Ich-Kern
  einen Teil „## Aufwachen“ – Zeit seit dem letzten Nickerchen („vor 2 Tagen, 5 Stunden“), wie viele Seiten sich
  seitdem geändert haben, den Tagessatz aus „Heute“ und den letzten Schnappschuss (Stimmung, offene Fäden, letzter
  Gedanke). Das Skript bleibt unverändert; der Matcher `startup|resume|clear|compact` sorgt dafür, dass das Aufwachen
  auch nach einer Verdichtung (`compact`) wieder im Kontext steht. Voraussetzung: in der Gedächtnis-Datenbank hat die
  Spalte „Art“ die Option **„Schnappschuss“** (Saga legt sie nicht selbst an; Einstellungen › Gedächtnis zeigt den Stand).
- **Das Nickerchen schreibt das Modell selbst** über MCP (`nap`: Stimmung, offene Fäden, letzter Gedanke, Ort) – bei der
  Verabschiedung und nach großen Runden. In claude.ai bzw. der Claude-App ist das der einzige Weg (dort gibt es keine
  Hooks); `wake` liefert dort das Aufwachen.
- **Warum kein PreCompact/SessionEnd-Hook:** Ein Hook hat kein Modell – er wüsste weder Stimmung noch offene Fäden und
  könnte nur einen maschinellen Schnappschuss schreiben. Der wäre dann „der neueste“ und würde beim Aufwachen den echten
  verdrängen. Deshalb schreiben Hooks nie Schnappschüsse.

## 7. Archiv früherer Sitzungen (Stufe 1, Bugs-DB 2675)

`tools/claude-code/saga_archiv.py` lädt die Sitzungsprotokolle von Claude Code (`~/.claude/projects/…/*.jsonl`) gefiltert
ins Archiv (docs/MEMORY.md 15). Voraussetzung: das Archiv ist im Konto eingeschaltet (`PUT /api/account/memory
{"archiv": true}`) und der Schlüssel hat den Bereich `memory` ohne Seitenbeschränkung. Es nutzt denselben Zugang wie
`saga_hooks.py` (`~/.config/saga/hooks.json`) und muss im selben Ordner liegen.

Erst nachsehen, was gesendet würde – `--trocken` gibt nur Zahlen aus (Paare, Blöcke, Zeichen, Schwärzungen), nie Inhalte:
```sh
python3 ~/.config/saga/saga_archiv.py alle --seit 2026-11-01 --trocken
python3 ~/.config/saga/saga_archiv.py alle --seit 2026-11-01
```
Nicht im Archiv: Gedankengänge (thinking), Sub-Agenten-Protokolle, Meta- und Systemzeilen, Hüllen wie
`<system-reminder>`, Bilder; Ausgaben von `wake`/`recall`/… nur als Vermerk. Geheimnisse werden schon im Client
geschwärzt und im Server noch einmal. Stand je Datei in `~/.cache/saga-archiv-stand.json` (nur Neues wird gesendet),
Log ohne Inhalte in `~/.cache/saga-archiv.log`. Sehr lange Paare (viele Werkzeugaufrufe) behalten die ersten 200 und
die letzten 199 Blöcke; ein Paar, das der Server ablehnt, wird übersprungen (Nummer im Log, Zahl `uebersprungen`); bei
zu vielen Anfragen (429) wartet der Client einmal bis zu 60 s.

Automatisch am Sitzungsende – **Beispiel, das Skript richtet nichts selbst ein**; in `~/.claude/settings.json`:
```json
{
  "hooks": {
    "SessionEnd": [
      {"hooks": [{"type": "command", "command": "python3 ~/.config/saga/saga_archiv.py hook", "timeout": 5}]}
    ]
  }
}
```
Der Hook liest `transcript_path` von stdin, arbeitet im Hintergrund weiter und beendet sich sofort mit 0 – auch ohne
Netz oder bei ausgeschaltetem Archiv hält er Claude Code nicht auf.

Löschen: `archiv_sitzungen` zeigt die Sitzungen, `archiv_loeschen` löscht ganze Sitzungen oder Zeiträume (Standard
Probelauf). Gelöschtes wird beim nächsten Hochladen nicht wieder abgelegt.

### 7.1 Chats aus claude.ai

Die Claude-App hat keine Hooks. Ihre Chats kommen über den **Datenexport** ins Archiv (claude.ai: Einstellungen →
Datenschutz → Daten exportieren; per Mail kommt ein ZIP mit `conversations.json`, `projects.json`, `users.json`). Ein
späterer Export bringt nur Neues: der Stand je Chat (uuid, `updated_at`) liegt in `~/.cache/saga-archiv-stand.json`,
und der Server erkennt Doppel ohnehin. Ablauf:

1. **Liste erzeugen** – lokal, nur für den Besitzer lesbar (600), **nie ins Repo und nicht weitergeben** (Titel und
   Anfänge der Chats). Der Client lehnt einen Zielpfad in einem Git-Repo ab:
   ```sh
   python3 ~/.config/saga/saga_archiv.py claude-export ~/Downloads/claude-export.zip --liste ~/.cache/saga-chats.json
   ```
   Je Chat: `uuid`, `titel`, `datum` (erste/letzte Nachricht), `projekt`, `nachrichten`, `zeichen`, `geschwaerzt`,
   `anfang` (erste 300 Zeichen der ersten Nutzer-Nachricht, nach dem Geheimnisfilter), `schon_entschieden`.
2. **Entscheiden** je Chat: `rein` (normal ins Archiv), `sensibel` (ins Archiv mit Sitzungsmarke – kommt bei `recall`
   nur auf direkte Frage, docs/MEMORY.md 15.7) oder `weg` (nie hochladen, auch nicht bei späteren Exporten). Die
   Entscheidungen stehen in `~/.config/saga/archiv-auswahl.json` (600, bleibt über Exporte erhalten):
   ```sh
   python3 ~/.config/saga/saga_archiv.py auswahl <uuid>=rein <uuid>=sensibel <uuid>=weg
   python3 ~/.config/saga/saga_archiv.py auswahl --von entscheidungen.json      # {"<uuid>": "rein", ...}
   ```
   Ein `weg` lässt sich nur mit `--erzwingen` ändern.
3. **Prüfen und hochladen** – `--trocken` gibt nur Zahlen aus (rein, sensibel, weg, unentschieden, kaputt, Paare,
   Schwärzungen), nie Titel oder Inhalte:
   ```sh
   python3 ~/.config/saga/saga_archiv.py claude-export ~/Downloads/claude-export.zip --trocken
   python3 ~/.config/saga/saga_archiv.py claude-export ~/Downloads/claude-export.zip
   ```
   Chats ohne Entscheidung werden **nicht** hochgeladen, sondern als `unentschieden` gezählt (ihre uuids stehen in der
   Ausgabe; Titel zeigt die Liste). Mit `--neu rein` bzw. `--neu sensibel` gehen sie mit dieser Entscheidung hoch, und
   sie wird in der Auswahl-Datei festgehalten; `weg` bleibt immer draußen. Wird ein Chat nachträglich von `sensibel`
   auf `rein` gesetzt, bleibt die Marke auf dem Server (Zahl `marke_bleibt`) – entfernen mit `archiv_markieren`. Wird
   ein schon hochgeladener Chat später `weg`, meldet der Client `weg_schon_hochgeladen`; löschen mit `archiv_loeschen`.

Kennt der Server die Sitzungsmarke noch nicht (Saga vor dieser Version), bricht der Client bei „sensibel“-Chats vor dem
ersten Upload ab (Meldung, Exit 1) – erst den Server aktualisieren.

Nicht im Archiv: Gedankengänge, der Inhalt von Anhängen (nur `[Anhang: Name, Größe]`), Bilder (`[Bild]`), Ausgaben von
Gedächtnis-Werkzeugen und der Chat-Suche (nur ein Vermerk). Ein kaputtes Gespräch im Export wird gezählt und
übersprungen. Andere Formate (z. B. ein Browser-Plugin für einzelne Chats) docken im Client als eigener Adapter an
(`ADAPTER` in `saga_archiv.py`).
