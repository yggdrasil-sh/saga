#!/bin/bash
# Testumgebung: laeuft IM Netz- und Mount-Namensraum (von umgebung.sh lauf). Attrappen + Server starten, Reihe mit
# Zeitlimit, alles per PID beenden. Nicht direkt aufrufen.
set -u
cd "$WT"
mount --bind $RUN/hosts /etc/hosts || { echo "hosts-Bind fehlgeschlagen"; exit 1; }   # nur in diesem Mount-Namensraum
P=$((9001 + 10 * SLOT)); AP=$((P + 1)); MP=$((P + 2)); HP=$((P + 3)); H0=$((19001 + 10 * SLOT))
PIDS=()
python "$D/pgfwd.py" 55432 $PGSOCK & PIDS+=($!)       # POSTGRES_HOST=127.0.0.1 (Foederations-Helfer) im Namensraum
export DATABASE_URL="postgresql://saga@/$DBN?host=/tmp&port=55432" STATE_DIR=$RUN HK_TEST_DB=$RUN/test.db
export PORT=$P ADMIN_PORT=$AP BASE_URL=http://127.0.0.1:$P HK_TEST_BASE=http://127.0.0.1:$P HK_TEST_ADMIN=http://127.0.0.1:$AP
export SAGA_BASE=http://127.0.0.1:$P SAGA_UPDATE_CHECK=0 NO_PROXY='*' no_proxy='*'
# 2915: Sandbox-Modus fuer alle Saga-Prozesse des Laufs (Server, Stacks der Reihen, Werkzeuge): nichts ausser Loopback und
# UMG_SANDBOX_ALLOW. Die Attrappen der Reihen liegen alle auf Loopback (127.0.0.1/.2/.3, localhost, ldap.test, mockoidc ueber
# /etc/hosts) und brauchen keine Freigabe; um0 (10.78.<slot>.1) ist "aussen" (Senken von sandbox_sperre.py). Der Namensraum
# hat ohnehin keinen Weg nach aussen - daher darf der eingebaute Knoten hier trotzdem laufen (SAGA_SANDBOX_HORN=1).
# Aus mit UMG_SANDBOX=0.
if [ "${UMG_SANDBOX:-1}" = 1 ]; then
  export SAGA_SANDBOX=1 SAGA_SANDBOX_HORN=1 SAGA_SANDBOX_ALLOW=${UMG_SANDBOX_ALLOW:-}
else
  unset SAGA_SANDBOX SAGA_SANDBOX_HORN SAGA_SANDBOX_ALLOW
fi
echo "Sandbox: ${SAGA_SANDBOX:-aus}${SAGA_SANDBOX_ALLOW:+ (frei: $SAGA_SANDBOX_ALLOW)} (UMG_SANDBOX, UMG_SANDBOX_ALLOW)"
RN=$(basename "$F")
# Server-Variablen je Reihe (gehen an den Server UND an die Reihe; UMG_SENV kommt danach und gewinnt nur am Server). Ohne sie warten
# die Reihen zu lange bzw. startet der Server nicht (ki_web.py: SEARXNG_URL ohne SEARXNG_SECRET -> "fehlende Konfiguration").
REIHE_ENV=()
case $RN in
  erwaehnungen.py) REIHE_ENV=(SAGA_MENTION_DELAY=1) ;;
  # 4345: Server meldet jede verschachtelte Pool-Verbindung in seinem Protokoll (die Reihe prueft es)
  pool_rest.py)    REIHE_ENV=(SAGA_DB_WACHE=1) ;;
  collab.py|browser_tiptap_live.js) REIHE_ENV=(COLLAB_MAT_DELAY=0.5 COLLAB_COMPACT_IDLE=3) ;;   # 3309: Live-Reihe wartet nur 1,2-1,5 s auf die Materialisierung
  ki_web.py)       REIHE_ENV=(SEARXNG_URL=http://127.0.0.1:18292 SEARXNG_SECRET=umg-nur-test-$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n')) ;;
  # 3299: Schnellsuche im Web - die Reihe startet die SearXNG-Attrappe selbst (HK_FAKESEARX_PORT)
  browser_schnellsuche_web.js) REIHE_ENV=(SEARXNG_URL=http://127.0.0.1:18292 HK_FAKESEARX_PORT=18292 SEARXNG_SECRET=umg-nur-test-$(head -c 8 /dev/urandom | od -An -tx1 | tr -d ' \n')) ;;
  webhooks.py)     REIHE_ENV=(SAGA_WEBHOOK_DEBOUNCE=1 SAGA_WEBHOOK_RETRY_SCALE=0.02) ;;
  # 2.6 (2264, 2505): Registrierungen 40 je IP (die Reihe registriert viele Clients von 127.0.0.1); anonyme Anfragen mit
  # dem Server-Standard (SAGA_OAUTH_ANON_PER_IP 30, SAGA_OAUTH_ANON_PER_NET 100, die Reihe liest saga.oauth)
  mcp_oauth.py|mcp_oauth_proben.py) REIHE_ENV=(SAGA_OAUTH_REG_PER_IP=40 SAGA_OAUTH_REG_PER_HOUR=1000) ;;
  # 2.6 (2516): Push-Relais der Reihe (Durchreicher 18630 im Namensraum, Domain-Nachweis mit saga.example.org)
  fakerelay.py)    REIHE_ENV=(SAGA_PUSH_RELAY_URL=http://127.0.0.1:18630 SAGA_PUSH_RELAY_HOST=saga.example.org) ;;
  # 2636: Testuhr (Drossel von Papierkorb-Frist und Grabstein-Aufraeumen eine Stunde vorstellen)
  # 3299: auch kollegin_ideen.py (Kalender kalt/normal mit gestellter Uhr)
  baum_sperre.py|kollegin_ideen.py)  REIHE_ENV=(SAGA_TEST_HOOKS=1 SAGA_TEST_TOKEN=umg-nur-test-$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')) ;;
  # 2378: Linkvorschau der Reihe (eigener Testserver auf 127.0.0.2)
  # 3299: auch chat_alltag.py (Server und Reihe brauchen dieselbe Variable)
  browser_chat_alltag.js|chat_alltag.py) REIHE_ENV=(SAGA_UNFURL_TEST_PUBLIC=127.0.0.2) ;;
  # 2604: kleine Anhang-Grenze - das grosse Testvideo geht dann als saga-file/v2 (fortsetzbarer Upload in Teilen)
  browser_videos.js) REIHE_ENV=(ATTACH_MAX_MB=2) ;;
  widget_push.py)  REIHE_ENV=(SAGA_PUSH_RELAY_URL=http://127.0.0.1:18630 SAGA_PUSH_RELAY_HOST=saga.example.org SAGA_WIDGET_PUSH_GAP=6) ;;
  # 2555: Fake-Relais der Reihe (stellt selbst zu, push.run_once im Testprozess) - laeuft ohne Server, s. u.
  push_relais_weg.py) REIHE_ENV=(SAGA_PUSH_RELAY_URL=http://127.0.0.1:18640) ;;
  # 2961: Attrappe der Anthropic-API (tests/fakeanthropic.py, startet die Reihe) - nur Loopback wird angenommen;
  # das Paket anthropic kommt ueber UMG_PYX (Reihe) und UMG_SENV=PYTHONPATH=... (Server), wenn es nicht im venv liegt
  raumdisplay_sprache.py|raumdisplay_kontingent.py|raumdisplay_hoerfehler.py) REIHE_ENV=(SAGA_RAUM_KI_TEST_URL=http://127.0.0.1:18298) ;;
  # 3060: die Reihe loest das Aufraeumen selbst aus (gestellte Uhr) - der Takt des Servers bleibt aus
  raumdisplay_aufraeumen.py) REIHE_ENV=(SAGA_RAUM_AUFRAEUMEN=0) ;;
  # 2960: 127.0.0.3 gilt fuer die HA-Anbindung als oeffentliche Adresse (http dorthin muss abgelehnt werden)
  raumdisplay_ha.py) REIHE_ENV=(SAGA_HA_TEST_PUBLIC=127.0.0.3) ;;
  # 3051: kurze Zeiten fuers Ducking (Sicherheitsnetz 6 s statt 45 s, Wiederholung 3 s statt 30 s); HA-Attrappe auf Loopback
  # 3128: kurze Zeiten fuer die Bruecke (Long-Poll 2 s, Befehle verfallen nach 4 s, Strom: Leerlauf 2 s, Gesamtzeit 10 s, Deckel 300 kB),
  # feste Uhrzeit 23 Uhr (Ruhezeit: Lautstaerke-Deckel); Attrappen fuer HA, Music Assistant und ein boeses Ziel startet die Reihe selbst
  raumdisplay_bruecke.py) REIHE_ENV=(SAGA_RAUM_POLL_S=2 SAGA_RAUM_BEFEHL_TTL_S=4 SAGA_RAUM_STROM_IDLE_S=2 SAGA_RAUM_STROM_MAX_S=10 SAGA_RAUM_STROM_BYTES=300000 SAGA_RAUM_NACHT_STUNDE=23) ;;
  # 3172: Attrappe der ElevenLabs-API (startet die Reihe auf Loopback); nur Loopback wird als Basis angenommen
  raumdisplay_stimme.py) REIHE_ENV=(SAGA_ELEVENLABS_URL=http://127.0.0.1:18299) ;;
  # 3254-3258: Echo-Dots - Attrappe des EchoMuse-Controllers (startet die Reihe im Prozess) und ElevenLabs-Attrappe der Reihe
  # 4151: dazu die Attrappe der eigenen Stimme (TTS-Server, Loopback 18294) - SAGA_STIMME_SERVER_TEST=1 erlaubt Loopback nur im Test
  echo.py|echo_strom.py) REIHE_ENV=(SAGA_ELEVENLABS_URL=http://127.0.0.1:18299 SAGA_RAUM_KI_TEST_URL=http://127.0.0.1:18298 SAGA_PIPER_TEST_URL=http://127.0.0.1:18297 SAGA_STIMME_SERVER_TEST=1) ;;
  # 4151: eigene Stimme - Attrappen des TTS-Servers startet die Reihe selbst (Loopback 18294, 18293)
  raumdisplay_stimme_server.py) REIHE_ENV=(SAGA_STIMME_SERVER_TEST=1) ;;
  # 2925: BookOrbit-Attrappe der Reihen auf 127.0.0.1:18645 (BOOKORBIT_TEST_PORT); Phase 1 mit kurzen Zeiten (Zwischenspeicher,
  # Erneuerung im Hintergrund) und OHNE BOOKORBIT_URL (die Reihe prueft die Sperre ohne Freigabe), Phase 2 und die
  # Browser-Reihen mit BOOKORBIT_URL (Vorschlag = automatisch frei) und den Grenzen aus dem Kopf der Reihe
  bookorbit.py)    REIHE_ENV=(SAGA_BOOKORBIT_CACHE_S=2 SAGA_BOOKORBIT_REFRESH_S=8 SAGA_BOOKORBIT_TICK_S=2) ;;
  bookorbit_seiten.py) REIHE_ENV=(BOOKORBIT_URL=http://127.0.0.1:18645 SAGA_BOOKORBIT_ANN_MAX=250 SAGA_BOOKORBIT_NOTES_RATE=40 SAGA_BOOKORBIT_CH_MAX=20 SAGA_BOOKORBIT_CACHE_S=2) ;;
  browser_bookorbit.js|browser_bookorbit_seiten.js) REIHE_ENV=(BOOKORBIT_URL=http://127.0.0.1:18645) ;;
  # 3683: Regal - neue Dienste der Reihe sofort sichtbar (Zwischenspeicher 2 s) und echte Statuspruefung alle 3 s
  browser_regal.js) REIHE_ENV=(CACHE_TTL=2 STATUS_INTERVAL=3) ;;
  # 2925: eingebauter Knoten ohne saga-media - der Server bekommt den Steuerkanal-Schluessel (SAGA_HORN_KEY) und HORN_PORT
  # selbst, die Reihe dieselben Werte (HK_TEST_HORN_KEY, HK_TEST_HORN_PORT)
  horn_udp_hinweis.py) HK=umg-nur-test-$(head -c 16 /dev/urandom | od -An -tx1 | tr -d ' \n')
                   REIHE_ENV=(SAGA_HORN_KEY=$HK HK_TEST_HORN_KEY=$HK HORN_PORT=$HP HK_TEST_HORN_PORT=$HP) ;;
  # 3261: Ersatzstimme Piper - Download der Stimme gegen eine Attrappe auf Loopback (die Reihe startet sie selbst)
  piper.py)        REIHE_ENV=(SAGA_PIPER_TEST_URL=http://127.0.0.1:18297) ;;
  raumdisplay_medien.py|raumdisplay_medien_ha.py) REIHE_ENV=(SAGA_RAUM_DUCK_MAX_S=6 SAGA_RAUM_DUCK_RETRY_S=3 SAGA_RAUM_MEDIEN_LESEN_S=1 SAGA_RAUM_OFFEN_S=3) ;;
  # 3128: Display-Player und Music-Assistant-Spiegel als ein Geraet; Zwischenspeicher der Karte kurz (Displays entstehen mitten im Lauf)
  # 3128: Kette gegen ein echtes HA (Integration saga-homeassistant): Karte und Zustaende kurz zwischenspeichern
  ha_kette.py) REIHE_ENV=(SAGA_RAUM_MEDIEN_LESEN_S=1 SAGA_RAUM_EIGEN_S=0.5) ;;
  raumdisplay_spiegel.py) REIHE_ENV=(SAGA_RAUM_MEDIEN_LESEN_S=1 SAGA_RAUM_EIGEN_S=0.5 SAGA_RAUM_NACHT_STUNDE=12) ;;
  raumdisplay_bibliothek.py) REIHE_ENV=(SAGA_RAUM_MEDIEN_LESEN_S=1 SAGA_RAUM_EIGEN_S=0.5 SAGA_RAUM_NACHT_STUNDE=12 SAGA_RAUM_BIB_ERLAUBT_S=12 SAGA_RAUM_BIB_WURZEL_S=2) ;;
  # 3128: vollwertiger Player (Kachel und Vollbild): wie der Spiegel, dazu "Als Naechstes" kurz zwischenspeichern
  raumdisplay_player.py) REIHE_ENV=(SAGA_RAUM_MEDIEN_LESEN_S=1 SAGA_RAUM_EIGEN_S=0.5 SAGA_RAUM_NACHT_STUNDE=12 SAGA_RAUM_QUEUE_S=1) ;;
esac
# 3296: Editor-Reihen. Der Server-Standard ist seit M3 tiptap; Reihen, die den Editor per Konto-Wahl umstellen (useEditor/
# setEditor/SAGA_EDITOR/"editor.engine = choice"), brauchen Admin editor.engine = choice (konten.py, UMG_EDITOR=choice), sonst
# meldet useEditor "Server liefert tiptap, Test erwartet editorjs". Nur Tiptap-Reihen (browser_tiptap_*, pm_diag): SAGA_EDITOR=tiptap
# (sonst rc=2 bzw. "nur mit SAGA_EDITOR=tiptap"). Von Hand: UMG_EDITOR=tiptap|editorjs|choice, SAGA_EDITOR=...
TF0=tests/$F; case $F in /*) TF0=$F;; esac
case $RN in
  browser_tiptap_*.js|browser_pm_diag.js) export SAGA_EDITOR=${SAGA_EDITOR:-tiptap} ;;
esac
if [ -z "${UMG_EDITOR:-}" ] && [ "${RN##*.}" = js ] && [ -f "$TF0" ] && grep -qE 'useEditor|setEditor|SAGA_EDITOR|editor\.engine' "$TF0"; then
  UMG_EDITOR=choice
fi
export UMG_EDITOR=${UMG_EDITOR:-}
# 3309: browser_tiptap_live.js prueft das gleichzeitige Bearbeiten und braucht notes.live AN (sonst nur "Live aus", 1 OK);
# nur diese Reihe bekommt den Schalter (konten.py, UMG_LIVE=1), alle anderen laufen mit dem Server-Standard.
case $RN in browser_tiptap_live.js) export UMG_LIVE=${UMG_LIVE:-1} ;; esac
export UMG_LIVE=${UMG_LIVE:-}
echo "Editor: Admin editor.engine=${UMG_EDITOR:-Standard (tiptap)}${SAGA_EDITOR:+, SAGA_EDITOR=$SAGA_EDITOR} (UMG_EDITOR)"
# 2555: Reihen, die die DB fuer sich brauchen (eigene Push-Schleife, Anruf-Waechter des Servers wuerde mitarbeiten), laufen
# ohne Server der Umgebung (nur Schema + Konten); von Hand UMG_SERVER=0
# 3297: einport.py und horn_admin_eingebaut.py starten ihre eigene Instanz hinter saga-media auf HK_TEST_BASE bzw.
# PORT - der Server der Umgebung auf demselben Port stuende im Weg ("address already in use", Reihe sprach dann mit dem Server
# ohne saga-media: Grund "nomedia")
case $RN in push_relais_weg.py|einport.py|horn_admin_eingebaut.py) UMG_SERVER=${UMG_SERVER:-0} ;; esac
# Backups vor Migrationen: sonst aus (schneller); an fuer Reihen, die sie pruefen (versionen.py) oder mit UMG_BACKUP=1
case $RN in versionen.py) UMG_BACKUP=${UMG_BACKUP:-1} ;; esac
if [ "${UMG_BACKUP:-0}" = 1 ]; then unset SAGA_SKIP_BACKUP; else export SAGA_SKIP_BACKUP=1; fi
[ ${#REIHE_ENV[@]} -gt 0 ] && { export "${REIHE_ENV[@]}"; echo "Variablen der Reihe (Server + Reihe): $(printf '%s ' "${REIHE_ENV[@]}" | sed -E 's/(SECRET|TOKEN|KEY)=[^ ]*/\1=.../g')"; }
echo "Backups vor Migrationen: $([ "${UMG_BACKUP:-0}" = 1 ] && echo an || echo aus) (UMG_BACKUP)"
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy
export HOME=$UMG/home                                    # NSS-DB mit der Test-CA (Chromium), sonst nichts darin
[ -d $UMG_GOBIN ] && export PATH=$UMG_GOBIN:$PATH        # age/age-keygen wie im Image
export SHOTS=${SHOTS:-$RUN/shots} CALDAV_ALLOW_HTTP=1 IMMICH_URL=http://127.0.0.1:18283 ICON_CDN=http://127.0.0.1:18310
# Knoten-Binaries nur, wenn es sie gibt (umgebung.sh baut sie fuer knoten/fedknoten; sonst bauen Reihen wie a3_tunnel.py selbst)
[ -x $UMG_BIN/gjallarhorn ] && [ -x $UMG_BIN/saga-media ] && export GJALLARHORN_BIN=$UMG_BIN/gjallarhorn SAGA_MEDIA_BIN=$UMG_BIN/saga-media
[ -x $UMG_BIN/gjallarhorn ] && export R345_BIN=${R345_BIN:-$UMG_BIN}       # 3297: anrufe_rang345.py (Standard /tmp/r345/bin)
export UMG_CERT=$UMG/ca/srv.pem UMG_KEY=$UMG/ca/srv.key UMG_CA=$UMG/ca/ca.pem
# 3293: nur nicht leere Dateien (-s); sonst holen die Tests den alten Client selbst per git show
[ -s $UMG/e0/calls-e0.js ] && export SAGA_CALLS_E0=${SAGA_CALLS_E0:-$UMG/e0/calls-e0.js}
[ -s $UMG/e0/calls-23.js ] && export SAGA_CALLS23=${SAGA_CALLS23:-$UMG/e0/calls-23.js}
[ -f $UMG/ton.wav ] && export TON=${TON:-$UMG/ton.wav}
export UMG_PW="um-Test-$(head -c 6 /dev/urandom | od -An -tx1 | tr -d ' \n')-Pw1"
GRAV=$((H0 + 3))
export HK_FAKE_GRAVATAR_PORT=$GRAV UMG_ALLOWED="127.0.0.1:5232, 127.0.0.1:18283, 127.0.0.1:$GRAV"
SENV=(GRAVATAR_URL=http://127.0.0.1:$GRAV/avatar/ "${REIHE_ENV[@]}" ${UMG_SENV:-})
for i in $(seq 40); do python -c "import socket; socket.create_connection(('127.0.0.1', 55432), 1)" 2>/dev/null && break; sleep 0.2; done

# CalDAV: Radicale im Namensraum auf 127.0.0.1:5232 (Konto test / geheim-app-pw-123 wie in den Reihen, nur Test), fuer
# kalender_api.py, kalender_schreiben.py, mcp.py, mcp_nach.py, haertung.py. Aus mit UMG_CALDAV=0.
if [ "${UMG_CALDAV:-1}" = 1 ]; then
  # Radicale aus dem System-Python (nicht im venv; /usr/bin/radicale will den Benutzer radicale); anderes: UMG_RADICALE
  RAD=${UMG_RADICALE:-/usr/bin/python3 -m radicale}
  if [ -n "${UMG_RADICALE:-}" ] || /usr/bin/python3 -c "import radicale" 2>/dev/null; then   # 2480: eigenen Befehl nicht proben, er liefe schon als Server
    mkdir -p $RUN/caldav/col; printf 'test:geheim-app-pw-123\n' > $RUN/caldav/users
    $RAD --server-hosts 127.0.0.1:5232 --storage-filesystem-folder $RUN/caldav/col --auth-type htpasswd \
      --auth-htpasswd-filename $RUN/caldav/users --auth-htpasswd-encryption plain > $RUN/caldav/radicale.log 2>&1 & PIDS+=($!)
    for i in $(seq 50); do python -c "import socket; socket.create_connection(('127.0.0.1', 5232), 1)" 2>/dev/null && break; sleep 0.2; done
    export HK_TEST_CALDAV=http://127.0.0.1:5232/ HK_RAD_PW=geheim-app-pw-123     # 3299: kalender_modul.py/haertung.py lesen das Passwort daraus
    echo "CalDAV: Radicale $HK_TEST_CALDAV ($(python -c "import socket; socket.create_connection(('127.0.0.1', 5232), 1); print('bereit')" 2>&1 | tail -1))"
  else
    echo "CalDAV: Radicale fehlt (/usr/bin/python3 -m pip install radicale oder UMG_RADICALE) - Kalender-Teile melden SKIP"
  fi
fi

if [ $ART = sso ]; then
  export HK_LDAP_ADMIN_PW="ldap-$(head -c 9 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  PYTHONPATH=$UMG/pylib python "$D/ldap_attrappe.py" --port 389 --cert $UMG_CERT --key $UMG_KEY > $RUN/ldap.log 2>&1 & PIDS+=($!)
  python "$D/oidc_attrappe.py" --host mockoidc --port 8080 --name default > $RUN/oidc.log 2>&1 & PIDS+=($!)
  for i in $(seq 50); do curl -sf -o /dev/null http://mockoidc:8080/default/.well-known/openid-configuration && \
    python -c "import socket; socket.create_connection(('ldap.test', 389), 1)" 2>/dev/null && break; sleep 0.2; done
  echo "Attrappen: LDAP ldap.test:389 (StartTLS), OIDC http://mockoidc:8080/default"
fi
# 2604: Testvideos fuer browser_videos.js (ffmpeg: Testbild + Ton; gross 20 s, ~25 MB = mehrere Teile zu 8 MB), einmal je
# UMG erzeugt, dann wiederverwendet
if [ $RN = browser_videos.js ]; then
  if [ ! -s $UMG/vid20/klein.webm ]; then
    V=$UMG/vid20.tmp.$SLOT; mkdir -p $V
    ffmpeg -loglevel error -y -f lavfi -i testsrc=size=1280x720:rate=30 -f lavfi -i sine=f=440 -t 20 -vf noise=alls=30:allf=t \
      -c:v libvpx -b:v 10M -minrate 10M -maxrate 10M -deadline realtime -cpu-used 8 -c:a libopus $V/gross.webm && \
      ffmpeg -loglevel error -y -f lavfi -i testsrc=size=320x240:rate=15 -f lavfi -i sine=f=660 -t 3 -c:v libvpx -b:v 200k -c:a libopus $V/klein.webm && \
      { mkdir -p $UMG/vid20; mv -f $V/gross.webm $UMG/vid20/gross.webm; mv -f $V/klein.webm $UMG/vid20/klein.webm; }
    rm -rf $V
  fi
  export VIDEO_BIG=$UMG/vid20/gross.webm VIDEO_SMALL=$UMG/vid20/klein.webm SAGA_LOG=$RUN/server.log
  echo "Testvideos: $(stat -c %s $VIDEO_BIG $VIDEO_SMALL 2>/dev/null | tr '\n' ' ')Bytes (VIDEO_BIG, VIDEO_SMALL)"
fi
# 2722: browser_raum.js prueft den direkten Weg (Mesh) - mit calls.horn_all (ab Werk an) meldet sie nur SKIP
case $RN in browser_raum.js|browser_calls3.js|browser_screen2.js) export UMG_HORN=${UMG_HORN:-0} ;; esac    # 3299: calls3/screen2 melden sonst nur SKIP
[ $ART = knoten ] && export UMG_HORN=1
# Frage "Erste Schritte" (static/firststeps.js) fuer ALLE Konten des Laufs vorab mit "Nein" beantworten - auch fuer Konten,
# die eine Reihe selbst anlegt (konten.py legt dazu einen Trigger in der DB des Laufs an). Nicht fuer die Reihen, die den
# Dialog selbst pruefen; von Hand: UMG_FIRST_STEPS=frage.
case $RN in erste_schritte.py|browser_leere_zustaende.js|browser_kollegin_kennenlernen.js)
  UMG_FIRST_STEPS=${UMG_FIRST_STEPS:-frage} ;;
esac
export UMG_FIRST_STEPS=${UMG_FIRST_STEPS:-nein}
echo "Erste Schritte: $UMG_FIRST_STEPS (UMG_FIRST_STEPS)"
PYTHONPATH=. python "$D/konten.py" $RUN/konten.env && . $RUN/konten.env || echo "Konten fehlgeschlagen"
# 3299: browser_kollegin_mitteilung.js braucht KI an (Fake-Modell fake-plan, Stufe "Plaene", Persona Marin) und das Konto kcm-web mit
# Einwilligung - tests/kollegin_mitteilung_rig.py setup VOR dem Server (Einstellungen sind dort 5 s zwischengespeichert); die
# Fake-KI (tests/fakeai.py) laeuft im Namensraum auf HK_FAKEAI_PORT
if [ "$RN" = browser_kollegin_mitteilung.js ] && [ "${UMG_SERVER:-1}" != 0 ]; then
  export HK_FAKEAI_PORT=18912 KCM_PASS=$UMG_PW
  python "$WT/tests/fakeai.py" $HK_FAKEAI_PORT > $RUN/fakeai.log 2>&1 & PIDS+=($!)
  PYTHONPATH=.:tests/pgshim python tests/kollegin_mitteilung_rig.py setup 2>&1 | tail -1
  export SAGA_USER=kcm-web SAGA_PASS=$UMG_PW
fi


if [ $ART = fed ] || [ $ART = fedknoten ]; then
  KN=""; [ $ART = fedknoten ] && KN=--knoten
  UMG_FED_PORTS="$((P + 4)),$((P + 5)),$((P + 6)),$((P + 7))" UMG_FED_MEDIA=$((P + 8)) UMG_HORN_PORT=$((P + 9)) UMG_FED_DB=${DBN}f \
    PYTHONPATH=tests/pgshim:. python -u "$D/zwei_stacks.py" --env $RUN/fed.env --state $RUN/fed $KN > $RUN/fed.log 2>&1 & FEDPID=$!
  for i in $(seq 360); do [ -f $RUN/fed.env ] && break; kill -0 $FEDPID 2>/dev/null || break; sleep 0.5; done
  [ -f $RUN/fed.env ] && . $RUN/fed.env
  grep -E '^(OK|FAIL)' $RUN/fed.log | sed 's/^/  [stacks] /'
  echo "Stacks: A=${SAGA_A:-?} B=${SAGA_B:-?} bereit=${UMG_FED_OK:-0}"
elif [ "${UMG_SERVER:-1}" = 0 ]; then
  echo "Server: keiner (UMG_SERVER=0, die Reihe braucht die DB fuer sich)"
else
  CMD=(python run.py)
  if [ $ART = knoten ]; then
    CMD=($UMG_BIN/saga-media -- python run.py)
    SENV+=(MEDIA_INTERNAL_PORT=$MP HORN_PORT=$HP HORN_NAME=${UMG_HORN_NAME:-localhost} HORN_TLS_CERT=${UMG_HORN_CERT:-$UMG_CERT} HORN_TLS_KEY=${UMG_HORN_KEY:-$UMG_KEY} HORN_UDP=${HORN_UDP:-0}
           HORN_ICE_IPS=${HORN_ICE_IPS:-127.0.0.1})
  fi
  env HOST=127.0.0.1 ADMIN_HOST=127.0.0.1 SAGA_FAVICON_TEST_PUBLIC=127.0.0.2,127.0.0.3 "${SENV[@]}" "${CMD[@]}" > $RUN/server.log 2>&1 &
  SRV=$!; PIDS+=($SRV)
  # HK_TEST_LOG: aelterer Name derselben Datei (Log-Kanarien in kollegin_push.py/kollegin_aktion.py, Bugs-DB 2555)
  export SAGA_SERVER_PID=$SRV SAGA_SERVER_LOG=$RUN/server.log HK_TEST_LOG=$RUN/server.log
  up=0; for i in $(seq 120); do curl -sf -o /dev/null $BASE_URL/healthz && { up=1; break; }; kill -0 $SRV 2>/dev/null || break; sleep 0.5; done
  echo "Server pid $SRV auf $P: bereit=$up"
  if [ $up = 0 ]; then              # sonst laeuft die Reihe gegen nichts und meldet nur viele FAIL
    echo "== SERVER NICHT BEREIT - Reihe wird nicht gestartet. Ende von $RUN/server.log:"
    tail -15 $RUN/server.log | sed 's/^/   /'
    grep -a "fehlende/ungesetzte Konfiguration" $RUN/server.log | tail -1 | sed 's/^/== /'
    for p in "${PIDS[@]}"; do kill $p 2>/dev/null; done
    echo "== test rc=98 $(date +%T)"
    exit 0
  fi
  if [ $ART = knoten ]; then
    ok=0; for i in $(seq 60); do
      st=$(PYTHONPATH=. python -c "
from db import connect
with connect() as c:
    r = c.execute(\"SELECT state FROM horn_node WHERE builtin=1 AND removed IS NULL\").fetchone()
print(r[0] if r else '-')" 2>/dev/null | tail -1)
      code=$(curl -s -o /dev/null -w '%{http_code}' --cacert $UMG_CA https://localhost:$HP/)   # TLS mit der Test-CA (jede HTTP-Antwort)
      [ "$st" = ok ] && [ "$code" != 000 ] && { ok=1; break; }; sleep 0.5; done
    echo "Knoten https://localhost:$HP bereit=$ok (Register: $st, TLS mit Test-CA: HTTP $code)"
  fi
fi

TF=tests/$F; case $F in /*) TF=$F;; esac
PGSHIM=tests/pgshim:                                     # sqlite3 -> PostgreSQL (Server-Reihen)
case $RN in relay_dienst.py) PGSHIM= ;; esac             # 2516: Relais-Dienst im Prozess mit echtem SQLite (store.py)
LIMIT=${UMG_LIMIT:-1500}
echo "== test start $(date +%T)"
case $F in
  *.js) PYTHONPATH=tests/pgshim:. timeout -k 20 $LIMIT node $TF ;;
  *)    PYTHONPATH=$PGSHIM.${UMG_PYX:+:$UMG_PYX} timeout -k 20 $LIMIT python -u $TF ;;
esac
rc=$?
echo "== test rc=$rc $(date +%T)"
[ $rc = 124 ] && echo "== ZEITLIMIT ${LIMIT}s"
if [ -n "${FEDPID:-}" ]; then
  kill -TERM $FEDPID 2>/dev/null; for i in $(seq 60); do kill -0 $FEDPID 2>/dev/null || break; sleep 0.5; done
  grep -E '^(OK|FAIL)|zwei_stacks:' $RUN/fed.log | tail -4 | sed 's/^/  [stacks] /'
fi
for p in "${PIDS[@]}"; do kill $p 2>/dev/null; done
for i in $(seq 20); do alive=0; for p in "${PIDS[@]}"; do kill -0 $p 2>/dev/null && alive=1; done; [ $alive = 0 ] && break; sleep 0.5; done
for p in "${PIDS[@]}"; do kill -9 $p 2>/dev/null; done
[ -f $RUN/server.log ] && echo "Server: Tracebacks $(grep -c Traceback $RUN/server.log), Suche ohne Trigramm-Index: $(grep -c 'ohne Trigramm-Index' $RUN/server.log)"
exit 0
