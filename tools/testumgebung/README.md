# Testumgebung (saga-test)

Für Server-Reihen, die mehr brauchen als einen einzelnen Server: LDAP/SSO, zwei verbundene Instanzen, ein echter
Knoten mit Zertifikat, alte Anruf-Clients. Läuft als root auf der Testmaschine; jede Reihe in einem eigenen
Netz-Namensraum (nur `lo` + Attrappe `um0`, kein Weg nach außen) mit eigener DB und eigenem `/etc/hosts` (nur im
Mount-Namensraum des Laufs). Nichts wird dauerhaft gestartet oder systemweit eingerichtet.

```sh
source /srv/saga-test/env.sh
tools/testumgebung/umgebung.sh einrichten                       # einmal (idempotent)
tools/testumgebung/umgebung.sh lauf sso 0 sso_ldap.py           # Art, Slot 0–8, Reihe (mit oder ohne tests/)
tools/testumgebung/umgebung.sh lauf fed 1 browser_fed_chat.js
MESH=1 tools/testumgebung/umgebung.sh lauf knoten 2 browser_horn_pingpong.js mesh   # Tag für eigenes Log
tools/testumgebung/umgebung.sh stop 2                           # Reste beenden (nur PIDs im Namensraum)
```

**Gesamtlauf (3354):** `tools/testumgebung/gesamt.sh <liste> [tag]` arbeitet eine Reihenliste auf `UMG_PARALLEL` Slots ab
(Standard 6, Hoechstwert 9). Gemessen auf saga-test (109 Reihen, vmstat alle 5 s): 2 Slots 36 min bei 5 % CPU, 4 Slots 19 min
bei 9 %, 6 Slots 13 min bei 13 % (Spitze 50 %), 8 Slots 10 min bei 18 %; kein Swap, IO-Wartezeit 0 %. Die Tabelle steht im
Kopf von `gesamt.sh`. Nur Art `server`. Ein zweiter Gesamtlauf zugleich braucht eigenes `UMG`, `UMG_NS` und `UMG_DB`; ein belegter
Slot wird nie angefasst (die Reihe geht an einen anderen Arbeiter). Exit-Code 0 nur ohne rote Reihen.

| Art | Was läuft | Reihen |
|---|---|---|
| `server` | ein Server; `SAGA_CALLS_E0`/`SAGA_CALLS23` aus `$UMG/e0/` | `browser_screen2.js`, `haertung.py`, `kalender_api.py`, `mcp.py`, `mcp_nach.py` |
| `sso` | dazu LDAP-Attrappe `ldap.test:389` (StartTLS, ldaptor) und OIDC-Attrappe `mockoidc:8080` | `sso_ldap.py`, `avatare.py` (beide laufen auch mit Art `server` als `sso`) |
| `knoten` | Server hinter saga-media mit eingebautem Knoten (`calls.horn` + `horn_all`), Zertifikat der Test-CA | `browser_horn_uebernahme.js`, `browser_anruf_umzug.js`, `browser_horn_pingpong.js`, `horn_uebergabe_voll_2455.py` (bei Art `server` automatisch als `knoten`) |
| `fed` | zwei verbundene Instanzen A/B (`zwei_stacks.py`, Gerüst aus `tests/foederation2.py`) | `browser_fed.js`, `browser_fed_chat.js`, `browser_fed_share.js` |
| `fedknoten` | wie `fed`; A hinter saga-media mit eingebautem Knoten (`horn` + `horn_all`, Knoten mit B geteilt), B `horn` ohne `horn_all` | `browser_fed_horn_dm.js` |

- **Treiber und Laborreihen (3298, 3297):** Reihen, die nicht allein laufen, tragen in den ersten Zeilen `// treiber: <aufrufende Reihe>`
  (`.py`: `# treiber: ...`) bzw. `// labor: <Grund>`. `umgebung.sh lauf` startet sie nicht, sondern meldet `SKIP ...: TREIBER, uebersprungen -
  wird von <Reihe> gestartet` (Art `treiber`/`labor`, `rc=0 ok=0 fail=0 skip=1`, ohne Slot-Sperre und ohne Server); `UMG_TREIBER=1`
  erzwingt den Lauf. Treiber (Aufrufer): `browser_a3_huelle` (`a3_huelle.py`), `browser_admin_netz` (`admin_netz.py`), `browser_horn_admin`
  (`horn_erweitern.py`), `browser_admin_diktat` (`kollegin_diktat.py`), `browser_horn_knoten` (`anrufe_horn_knoten.py`, `horn_erweitern.py`),
  `browser_horn_web` und `browser_horn_16` (`anrufe_horn_web.py`), `browser_horn_standard` (`horn_standard.py`), `browser_gedaechtnis` (`gedaechtnis_web.py`; `gedaechtnis_web.sh` = Handlauf mit eigener Instanz),
  `browser_horn_flattern_2202` (`horn_flattern_2202.py`), `browser_b2_frames` (`b2_frames.py`), `browser_einport` (`einport.py`),
  `browser_horn_pegel` (`anrufe_horn_knoten.py`). Laborreihen: `node64_labor.py` (echter Node64-Container), `anrufe_rang345.py` und ihr Treiber `browser_rang345`
  (Messreihe, Stunden; Pruefung von Hand mit `--check`), `browser_horn_gruppe` (Lastmessung `tools/perf/horn_last.py`: nginx-Nachbau, `horn-bot`, cgroups).
  3309: `browser_tiptap_live.js` ist kein Treiber, sondern eine eigene Reihe; `innen.sh` schaltet dafuer `notes.live` an (`UMG_LIVE=1`). Neue Treiber bitte gleich mit der Kopfzeile versehen. `einport.py` und
  `horn_admin_eingebaut.py` starten ihre eigene Instanz hinter saga-media auf `HK_TEST_BASE`: sie laufen ohne Server der Umgebung
  (`UMG_SERVER=0`), sonst ist der Port belegt.
- **Editor (3296):** Server-Standard ist Tiptap. Reihen, die `useEditor`/`setEditor`/`SAGA_EDITOR`/`editor.engine` nutzen, bekommen
  automatisch Admin `editor.engine = choice` (`UMG_EDITOR=choice`; von Hand `editorjs|tiptap|choice`, `konten.py`), die Konto-Wahl stellt
  die Reihe selbst um (`SAGA_EDITOR`, Standard `editorjs`). `browser_tiptap_*.js` und `browser_pm_diag.js` laufen mit `SAGA_EDITOR=tiptap`.
- **Exit-Code (3748):** `lauf` endet nur bei einer grünen Reihe mit 0, sonst mit dem Code der Reihe (1, wenn sie Fehler zählt oder
  gar nicht bis zum Test kam). Eine Reihe, die es nicht gibt, meldet sofort `Reihe nicht gefunden` und endet mit 2, ohne etwas zu
  starten. 3 heißt: Slot belegt. `rc=0` mit `skip=1` (Treiber, Labor) oder `ok=leer` ist kein Beleg.
- **Test-CA:** gilt 365 Tage. `einrichten` erneuert sie 30 Tage vor dem Ablauf, `lauf` spätestens in der letzten Stunde. Die Schlüssel
  bleiben dabei gleich.
- **Selbsttest:** `tools/testumgebung/selbsttest.sh` prüft beides mit eigenem Ordner, Namensraum und eigener DB.
- **Ein Slot = ein Lauf zur Zeit:** Namensraum `um<slot>`, DB `saga_umg_<slot>`, `run/<slot>` und Ports gehören dem Slot.
  Ein zweiter Lauf auf einem belegten Slot bricht mit „Slot … ist belegt“ ab (Sperre `/run/lock/saga-umgebung-um<slot>.lock`,
  auch über verschiedene `UMG`-Ordner hinweg; dazu je `$UMG/run/<slot>` und je DB, damit auch ein Lauf mit anderem `UMG_NS`
  wie `tools/handbuch-stack.sh` dem Slot nichts löscht); parallel also verschiedene Slots nehmen. Die Sperre fällt mit dem Lauf.
- **Nicht parallel in derselben DB** (Bugs-DB 2509): Reihen, die Server-Einstellungen umstellen und am Ende
  zurücksetzen, stören sich gegenseitig, wenn sie gleichzeitig gegen dieselbe DB bzw. denselben Server laufen – z. B.
  `sprachen.py` (Standardsprache, `chat_v3`, Anrufe im Admin-Formular „Allgemein“) neben
  `browser_kollegin_kennenlernen.js` (KI-Einstellung, Persona, „Erste Schritte“; Server-Einstellungen sind 5 s
  zwischengespeichert), ebenso die `kollegin_*.py`-Reihen untereinander (KI-Einstellung `ai`). Über `umgebung.sh lauf`
  hat jeder Slot eine eigene DB – dort parallel auf **verschiedenen Slots**; von Hand gegen eine gemeinsame DB nacheinander.
- **Sandbox-Modus ab Werk (Bugs-DB 2915):** `innen.sh` setzt für alle Saga-Prozesse des Laufs (Server, Stacks der Reihen,
  Werkzeuge) `SAGA_SANDBOX=1` – erlaubt sind Loopback und `UMG_SANDBOX_ALLOW` (→ `SAGA_SANDBOX_ALLOW`). Die Attrappen der
  Reihen liegen alle auf Loopback und brauchen keine Freigabe; `um0` (`10.78.<slot>.1`) gilt als „außen“ (Senken von
  `sandbox_sperre.py`). Weil der Namensraum keinen Weg nach außen hat, darf der eingebaute Knoten trotzdem laufen
  (`SAGA_SANDBOX_HORN=1`). Aus mit `UMG_SANDBOX=0`. Probe: `umgebung.sh lauf server <slot> sandbox_sperre.py` (root,
  braucht `um0`; mit `SAGA_MEDIA_BIN`/`GJALLARHORN_BIN` auch die Go-Proben). Die Datenbank des Laufs liegt am Unix-Socket
  (`host=/tmp&port=55432`) bzw. auf Loopback (`pgfwd.py`) und ist damit ab Werk erlaubt (Bugs-DB 2928); eine andere
  Datenbank-Adresse bricht den Start ab. Probe: `umgebung.sh lauf server <slot> sandbox_db.py` (Erlaubnisliste,
  Produktiv-Marke, `sandbox entschaerfen`, Wächter für geheime Spalten).
- In allen Arten läuft **Radicale** (CalDAV) im Namensraum auf `127.0.0.1:5232` (Konto `test`, nur Test-Passwort wie in
  den Reihen), `HK_TEST_CALDAV` ist gesetzt; dann sind fehlende Kalender in `mcp.py`/`mcp_nach.py` ein Fehler, ohne
  `HK_TEST_CALDAV` nur `SKIP`. Aus mit `UMG_CALDAV=0`. Braucht Radicale im System-Python (`/usr/bin/python3 -m radicale`; anderes mit
  `UMG_RADICALE=<befehl>`).
- **„Erste Schritte“** ist für alle Konten des Laufs schon mit „Nein“ beantwortet – auch für Konten, die eine Reihe selbst
  anlegt (Trigger in der DB des Laufs, `konten.py`), sonst liegt der Dialog `.hk-ask` über Anruf-Knöpfen und
  Chat-Einrichtung (z. B. `page.click #ct-call-v` läuft in `browser_horn_knoten.js`/`browser_horn_pegel.js` ab). Nicht bei
  `erste_schritte.py`, `browser_leere_zustaende.js` und `browser_kollegin_kennenlernen.js` (prüfen den Dialog, Letztere
  mit KI-Zeile „Marin kennenlernen“); von Hand aus mit `UMG_FIRST_STEPS=frage`. Auch dann bleiben `hk-test-*` und `um-*` mit
  „Nein“ beantwortet, gefragt werden `w0-fs` und Konten, die die Reihe anlegt.
- **Medien im Testbrowser (3384):** Anruf-Reihen starten Chromium mit `MEDIEN_ARGS` aus `tests/lib/medien.js`
  (Fake-Kamera/-Mikrofon ohne Rückfrage, `--disable-audio-output`). Ohne Tonkarte nahm der Ton-Dienst sonst PulseAudio/ALSA
  (Standardgerät = PipeWire-Plugin ohne Server) und hing gelegentlich: `getUserMedia` kam im ganzen Browser nicht mehr
  zurück, `new AudioContext()` blockierte die Seite 20 s. Neue Anruf-Reihen bitte gleich mit `MEDIEN_ARGS`.
- **Variablen je Reihe** setzt `innen.sh` selbst (an Server und Reihe; `UMG_SENV` gewinnt nur am Server, die Reihe sieht
  weiter den Wert der Tabelle):

  | Reihe | Variablen |
  |---|---|
  | `erwaehnungen.py` | `SAGA_MENTION_DELAY=1` |
  | `pool_rest.py` | `SAGA_DB_WACHE=1`: der Server meldet in seinem Protokoll (`DB-WACHE: …`) jede Pool-Verbindung, die ein Faden holt, während er schon eine hält. Als `SAGA_DB_WACHE=<Datei>` auch für einen ganzen Lauf nutzbar (`gesamt.sh`); ohne die Variable ändert sich nichts |
  | `collab.py`, `browser_tiptap_live.js` | `COLLAB_MAT_DELAY=0.5 COLLAB_COMPACT_IDLE=3` |
  | `ki_web.py` | `SEARXNG_URL=http://127.0.0.1:18292` (Attrappe der Reihe) und ein Test-`SEARXNG_SECRET` – ohne Secret startet der Server nicht |
  | `webhooks.py` | `SAGA_WEBHOOK_DEBOUNCE=1 SAGA_WEBHOOK_RETRY_SCALE=0.02` |
  | `versionen.py` | Backups vor Migrationen an (sonst immer `SAGA_SKIP_BACKUP=1`; von Hand `UMG_BACKUP=1`) |
  | `mcp_oauth.py`, `mcp_oauth_proben.py` | `SAGA_OAUTH_REG_PER_IP=40 SAGA_OAUTH_REG_PER_HOUR=1000`; anonyme Anfragen mit dem Server-Standard (`SAGA_OAUTH_ANON_PER_IP` 30, `SAGA_OAUTH_ANON_PER_NET` 100) |
  | `fakerelay.py` | `SAGA_PUSH_RELAY_URL=http://127.0.0.1:18630 SAGA_PUSH_RELAY_HOST=saga.example.org` (Relais der Reihe im Namensraum) |
  | `widget_push.py` | wie `fakerelay.py`, dazu `SAGA_WIDGET_PUSH_GAP=6` |
  | `browser_chat_alltag.js` | `SAGA_UNFURL_TEST_PUBLIC=127.0.0.2` (Linkvorschau-Testserver der Reihe); Anzeigename von Konto B aus `SAGA_NAME2` |
  | `browser_raum.js` | `UMG_HORN=0` (`calls.horn_all` aus, sonst meldet die Mesh-Reihe nur `SKIP`; nicht bei Art `knoten`) |
  | `browser_videos.js` | `ATTACH_MAX_MB=2`; Testvideos `VIDEO_BIG`/`VIDEO_SMALL` (ffmpeg, einmal je `UMG` unter `$UMG/vid20/`), `SAGA_LOG` |
  | `relay_dienst.py` | keine; die Reihe läuft ohne `tests/pgshim` (der Relais-Dienst im Prozess braucht echtes SQLite) |
  | `push_relais_weg.py` | `SAGA_PUSH_RELAY_URL=http://127.0.0.1:18640` (Fake-Relais der Reihe); **ohne Server** (`UMG_SERVER=0`, s. u.) |
  | `raumdisplay_sprache.py` | `SAGA_RAUM_KI_TEST_URL=http://127.0.0.1:18298` (Attrappe der Anthropic-API, startet die Reihe); das Paket `anthropic` muss im venv liegen oder über `UMG_PYX` (Reihe) und `UMG_SENV="PYTHONPATH=…"` (Server) kommen |
  | `raumdisplay_bruecke.py` | 3128: kurze Zeiten (`SAGA_RAUM_POLL_S=2 SAGA_RAUM_BEFEHL_TTL_S=4 SAGA_RAUM_STROM_IDLE_S=2 SAGA_RAUM_STROM_MAX_S=10 SAGA_RAUM_STROM_BYTES=300000`) und feste Uhrzeit `SAGA_RAUM_NACHT_STUNDE=23` für den Ruhezeit-Deckel; Attrappen für HA, Music Assistant und ein böses Ziel startet die Reihe selbst auf Loopback |
  | `raumdisplay_ha.py` | `SAGA_HA_TEST_PUBLIC=127.0.0.3` (diese Loopback-Adresse gilt für die HA-Anbindung als öffentlich; die HA-Attrappe startet die Reihe selbst auf 127.0.0.1) |
  | `raumdisplay_stimme.py` | 3172: `SAGA_ELEVENLABS_URL=http://127.0.0.1:18299` (nur Loopback wird als Basis angenommen; die Attrappe der ElevenLabs-API startet die Reihe selbst); optional `SAGA_SERVER_LOG` für die Logprüfung |
  | `raumdisplay_stimme_server.py` | 4151: `SAGA_STIMME_SERVER_TEST=1` (nur damit nimmt der Server Loopback als eigene Stimme an; die Attrappen des TTS-Servers startet die Reihe selbst auf 18294/18293); auch für `echo.py`/`echo_strom.py` |
  | `raumdisplay_medien.py`, `raumdisplay_medien_ha.py` | `SAGA_RAUM_DUCK_MAX_S=6 SAGA_RAUM_DUCK_RETRY_S=3 SAGA_RAUM_MEDIEN_LESEN_S=1 SAGA_RAUM_OFFEN_S=3` (kurze Zeiten fürs Ducking, den Zwischenspeicher und die offene Rückfrage, 3051); die zweite Reihe startet ein echtes Home Assistant (siehe unten) |
  | `bookorbit.py` | 2925: `SAGA_BOOKORBIT_CACHE_S=2 SAGA_BOOKORBIT_REFRESH_S=8 SAGA_BOOKORBIT_TICK_S=2`, ohne `BOOKORBIT_URL` (die Reihe prüft die Sperre ohne Freigabe); Attrappe der Reihe auf `127.0.0.1:18645` |
  | `bookorbit_seiten.py` | 2925: `BOOKORBIT_URL=http://127.0.0.1:18645 SAGA_BOOKORBIT_ANN_MAX=250 SAGA_BOOKORBIT_NOTES_RATE=40 SAGA_BOOKORBIT_CH_MAX=20 SAGA_BOOKORBIT_CACHE_S=2` |
  | `browser_bookorbit.js`, `browser_bookorbit_seiten.js` | 2925: `BOOKORBIT_URL=http://127.0.0.1:18645` (Vorschlag = automatisch frei) |
  | `kollegin_ideen.py` | wie `baum_sperre.py`: `SAGA_TEST_HOOKS=1` und Test-`SAGA_TEST_TOKEN` (Testuhr, 3299) |
  | `chat_alltag.py` | wie `browser_chat_alltag.js`: `SAGA_UNFURL_TEST_PUBLIC=127.0.0.2` (3299) |
  | `browser_calls3.js`, `browser_screen2.js` | wie `browser_raum.js`: `UMG_HORN=0` (3299, sonst nur SKIP) |
  | `browser_kollegin_mitteilung.js` | 3299: Fake-KI (`tests/fakeai.py`, `HK_FAKEAI_PORT=18912`) und `kollegin_mitteilung_rig.py setup` vor dem Server (KI an, `fake-plan`, Stufe Plaene, Persona Marin, Konto `kcm-web`); `SAGA_USER=kcm-web`, `SAGA_PASS`/`KCM_PASS` = Lauf-Passwort |
  | `horn_udp_hinweis.py` | 2925: ein Test-`SAGA_HORN_KEY` und `HORN_PORT` (Knoten-Port des Slots) für Server und Reihe (`HK_TEST_HORN_KEY`, `HK_TEST_HORN_PORT`); Art `server` reicht, die Reihe spielt den eingebauten Knoten selbst |

  Eigene Sonder-Server von Hand: dieselben Variablen in `UMG_SENV` (Server) **und** in der Umgebung des Aufrufs (Reihe) –
  die Reihen lesen sie selbst (z. B. `GAP`, `FR_PORT`, Grenzen).

  **Ohne Server** (`UMG_SERVER=0`, für `push_relais_weg.py` automatisch): nur Schema und Konten in der DB des Laufs, kein
  Server – für Reihen, die selbst zustellen bzw. Hintergrundarbeit im Testprozess machen und die DB für sich brauchen
  (Push-Schleife und Anruf-Wächter eines laufenden Servers würden mitarbeiten). Mit Server zeigen `SAGA_SERVER_LOG` und
  `HK_TEST_LOG` (älterer Name, Log-Kanarien in `kollegin_push.py`/`kollegin_aktion.py`) auf `run/<slot>/server.log`.

  Startet der Server nicht, läuft die Reihe nicht: im Log „SERVER NICHT BEREIT“ mit dem Ende von `server.log`, `rc=98`.
- **Knoten-Binaries:** `UMG_BIN` (Standard `$UMG/bin-<rev>`, `<rev>` = Commit des Worktrees). `lauf` baut sie für
  `knoten`/`fedknoten`, wenn sie fehlen (nach jedem neuen Commit einmal, ~1 min); andere Arten bekommen
  `GJALLARHORN_BIN`/`SAGA_MEDIA_BIN` nur, wenn es sie schon gibt (sonst bauen Reihen wie `a3_tunnel.py` selbst). Eigener
  Stand: `UMG_BIN=<ordner>` mit `gjallarhorn` und `saga-media`.
- Ports je Slot: Server `9001+10·slot` (Admin +1, saga-media intern +2, Knoten +3, Föderation +4…+9), Hilfsports
  `19001+10·slot` (Gravatar-Attrappe +3). Feste Ports der Reihen (8080, 389, 8094–8097 …) gibt es nur im Namensraum.
- `einrichten`: Test-CA unter `$UMG/ca/` (nur Test-Schlüssel, 365 Tage), NSS-DB in `$UMG/home` (Chromium vertraut der
  CA nur mit `HOME=$UMG/home`), ldaptor/twisted unter `$UMG/pylib`, `calls.js` aus E0 (`cfac8b11`) und v2.3.0 (voller
  Klon nötig), Ton-Datei, gjallarhorn/saga-media aus dem Worktree (`$UMG/bin-<rev>`); prüft `age`
  (`UMG_GOBIN`), Python-Playwright (`UMG_PWLIB`) und `pg_trgm` (Paket `postgresql16-contrib`).
- **Radicale-Passwort:** `HK_RAD_PW` (Konto `test`) steht im Lauf auf dem Test-Passwort der Umgebung (3299; `kalender_modul.py`
  nimmt sonst `pw` und scheitert mit "Anmeldung abgelehnt").
- **Konten-Variablen** (`konten.py`): `CK`/`CK2`/`CK3` (Sitzungen `hk-test-a`, `hk-test-b`, `um-cora`), `HANDLE1`/`HANDLE2`, `U2`/`U3`
  (Handles von `hk-test-b`/`um-cora`), `SAGA_USER`..`SAGA_USER4` (`um-anna`, `um-ben`, `um-cora`, `um-dora`), `SAGA_PEER`/`SAGA_PEER2`
  (Anzeigenamen zum Einladen), `SAGA_OTHER`/`SAGA_OTHER_NAME`/`SAGA_OTHER_LOGIN` (`um-ben`).
- Ergebnis je Lauf: `$UMG/log/<slot>/<reihe>[.<tag>].log` (je Slot, gleiche Reihe in zwei Slots ueberschreibt sich nicht; die Zahlen kommen nur aus dem eigenen Log), Zeile in `$UMG/ergebnis.tsv` (Reihe, Art, Slot, rc, ok, fail, skip, Tracebacks, Dauer, Uhrzeit, Log-Pfad als letzte Spalte; gezaehlt werden `OK `/`FAIL`, `  ok:`/`  FEHLT:`/`FEHL ` und die Schlusszeilen `ALLES OK (N Pruefungen)` bzw. `... a/b ... ALLES GRUEN`; Reihen ohne einzelne Pruefzeilen wie `browser_seitenleiste.js` zeigen `ok=leer` bei `rc=0`: kein Beleg, Log lesen),
  Server-Log/Bilder unter `$UMG/run/<slot>/` (beim nächsten Lauf auf dem Slot gelöscht; eigener `UMG` oder `tag` je
  Rolle, wenn mehrere dieselbe Reihe laufen lassen).
- Variablen: `UMG` (Standard `/srv/saga-test/tmp/umgebung`), `UMG_BIN`, `UMG_GOBIN`, `UMG_PWLIB`, `UMG_NS` (`um`),
  `UMG_DB` (`saga_umg`), `UMG_LIMIT`, `UMG_SENV` (Server), `UMG_BACKUP`, `UMG_HORN` (`1` alle Anrufe über den Knoten, Art
  `knoten`; `0` „Alle Anrufe über Knoten“ aus, Mesh), `UMG_CALDAV`, `UMG_FIRST_STEPS`, `UMG_SERVER` (`0` ohne Server),
  `UMG_PYX` (PYTHONPATH der Reihe), `UMG_MESH_MAX` (Mesh-Grenze
  senken, z. B. `3` für `browser_meeting_gruppe.js` über `knoten` – sonst fällt die Vierer-Gruppe oft auf Mesh zurück, solange
  die Chat-Geräte ihre Fähigkeiten noch nicht gemeldet haben), `UMG_MFA_STRICT` (`1` strenge 2FA-Sperre `mfa_strict` an,
  für Läufe in beiden Schalterzuständen, z. B. `zweifaktor.py`); alles andere geht an die Reihe.
- Abbrechen: den Aufruf beenden, dann `umgebung.sh stop <slot>` – beendet nur die Prozesse im Namensraum
  (auch `timeout`/Chromium in eigenen Prozessgruppen); ein neuer Lauf auf demselben Slot räumt ebenso vorher auf.
- Weitere Reihen mit den Werkzeugen von saga-test: `backup_extern.py`/`backup_persoenlich.py` (`age` aus `UMG_GOBIN`
  im PATH), `browser_geraetegrenze.py` mit `UMG_PYX=$UMG_PWLIB`, Suche mit `pg_trgm` (Server-Log ohne
  „Suche ohne Trigramm-Index“, Zeile am Ende des Logs).

## Echtes Home Assistant (`ha_test.sh`, 3051)

`tools/testumgebung/ha_test.sh start|stop|weg|token|url|status` startet auf der Testmaschine ein echtes Home Assistant
(`ghcr.io/home-assistant/home-assistant:stable`, podman) mit der **demo**-Integration: mehrere `media_player` mit echten
`supported_features` (Musik, YouTube, Netflix; mit und ohne Lautstärke, Vor/Zurück) und ein Universal-Player mit `unique_id`
(lässt sich einem Bereich zuweisen). Onboarding, Benutzer und langlebiger Token laufen automatisch; der Token liegt nur in
`/srv/saga-test/state/ha-test.token` (0600) und wird nie ausgegeben (`ha_test.sh token` nennt nur den Pfad). Der Container nutzt
das Netz des Aufrufers (`--network host`) und HA bindet nur an `127.0.0.1:18123` (`HA_TEST_PORT`) – im Namensraum einer Reihe also
nur dort; kein Zugriff aus dem Heimnetz. In einem Namensraum (`ip netns exec`) hängt das Skript cgroup2 im privaten
Mount-Namensraum wieder ein (sonst „Cgroups v1 not supported“). Die Reihe `raumdisplay_medien_ha.py` startet und entfernt das HA
selbst; ohne podman oder ohne Image meldet sie `SKIP`. Die Demo-Cover liegen im Netz – ohne Internet im Namensraum liefert HA
kein Bild (die Reihe prüft dann nur den sauberen 404).
