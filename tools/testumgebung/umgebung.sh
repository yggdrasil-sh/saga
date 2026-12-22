#!/bin/bash
# Testumgebung fuer Server-Reihen, die mehr brauchen als ein einzelner Server (Saga 2.5, Testmaschine saga-test, root).
#   umgebung.sh einrichten                        Test-CA + Zertifikate, NSS-DB (eigenes HOME), LDAP-Bibliotheken, calls.js
#                                                 aus E0/2.3, Ton-Datei, Knoten-Binaries; prueft age, Python-Playwright, pg_trgm
#   umgebung.sh lauf <art> <slot> <reihe> [tag]  eine Reihe (slot 0-8) in eigenem Netz-Namensraum <UMG_NS><slot> laufen lassen
#                                                 (<reihe> mit oder ohne tests/; ein Slot = ein Lauf zur Zeit, Sperre je Namensraum)
#                                                 Exit-Code: 0 nur bei gruener Reihe, 2 = Reihe fehlt, 3 = Slot belegt, sonst wie die Reihe
#   umgebung.sh stop <slot>                       Reste eines Laufs beenden (nur PIDs im Namensraum), Namensraum loeschen
#   umgebung.sh env                               verwendete Pfade/Variablen zeigen
# Arten: server (ein Server), sso (+ LDAP-Attrappe ldap.test:389 mit StartTLS, OIDC-Attrappe mockoidc:8080),
#        knoten (Server hinter saga-media mit eingebautem Knoten, Zertifikat der Test-CA, calls.horn + horn_all),
#        fed (zwei verbundene Instanzen A/B, tools/testumgebung/zwei_stacks.py), fedknoten (dazu Knoten auf A).
# Grenzen: alles im Namensraum (lo + Attrappe um0 10.78.<slot>.1/24, Weg nach aussen "unreachable"), /etc/hosts nur in
# einem eigenen Mount-Namensraum ersetzt, nichts dauerhaft (keine Dienste, keine Firewall), Ports je Slot
# 9001+10*slot ... +9 und Hilfsports 19001+10*slot ... +9 (feste Ports der Reihen wie 8080/389/8094-8097 nur im Namensraum).
# Variablen: UMG (Arbeitsordner), UMG_BIN (gjallarhorn/saga-media), UMG_GOBIN (age), UMG_PWLIB (Python-Playwright),
#   UMG_NS (Praefix Namensraum, Standard um), UMG_DB (Praefix DB, Standard saga_umg), UMG_LIMIT (s), UMG_SENV ("K=V ..." fuer
#   den Server), UMG_PYX (zusaetzlicher PYTHONPATH der Reihe), UMG_HOSTS (weitere Zeilen fuer /etc/hosts des Laufs),
#   UMG_HORN_NAME/UMG_HORN_CERT/UMG_HORN_KEY (Art knoten: Name und Zertifikat des eingebauten Knotens, Standard localhost und
#   das Zertifikat der Test-CA), UMG_BACKUP=1 (Backups vor Migrationen an; versionen.py automatisch), UMG_CALDAV=0 (kein
#   Radicale), UMG_FIRST_STEPS=frage ("Erste Schritte" nur fuer hk-test-*/um-* vorab beantworten; erste_schritte.py/browser_leere_zustaende.js/
#   browser_kollegin_kennenlernen.js automatisch), UMG_SANDBOX=0 (ohne Sandbox-Modus; sonst SAGA_SANDBOX=1 fuer alle
#   Saga-Prozesse des Laufs, Bugs-DB 2915), UMG_SANDBOX_ALLOW (SAGA_SANDBOX_ALLOW des Laufs), UMG_SERVER=0 (Arten server/sso/knoten: kein Server, nur Schema +
#   Konten; push_relais_weg.py automatisch). Server-Variablen einzelner Reihen setzt innen.sh selbst (Liste dort
#   und in README.md).
#   Weitere Variablen (z. B. MESH=1) gehen an die Reihe durch.
set -u
D=$(cd "$(dirname "$0")" && pwd)
WT=${WT:-$(cd "$D/../.." && pwd)}
export UMG=${UMG:-/srv/saga-test/tmp/umgebung}
REV=$(git -C "$WT" rev-parse --short=7 HEAD 2>/dev/null || echo lokal)
export UMG_BIN=${UMG_BIN:-$UMG/bin-$REV}
export UMG_GOBIN=${UMG_GOBIN:-/srv/saga-test/tmp/suite/gobin}
export UMG_PWLIB=${UMG_PWLIB:-/srv/saga-test/tmp/suite/pylib}
export UMG_NS=${UMG_NS:-um} UMG_DB=${UMG_DB:-saga_umg}
E0_REF=${UMG_E0_REF:-cfac8b11}       # Spitze von feature/24-e0 (Merge ff6e4282); calls.js = 07fbfe53 "2.4 E0 Web"
PGSOCK=${UMG_PGSOCK:-/tmp/.s.PGSQL.55432}

ca_frisch() {   # ca_frisch <sekunden>: CA, Serverzertifikat und NSS-DB sind da, die Zertifikate noch mindestens so lange gueltig
  local C; for C in ca srv; do openssl x509 -in $UMG/ca/$C.pem -noout -checkend "$1" > /dev/null 2>&1 || return 1; done
  [ -s $UMG/home/.pki/nssdb/cert9.db ]
}

ca_bauen() {   # ca_bauen <ordner>: alles fertig in <ordner>; vorhandene Schluessel bleiben, damit schon ausgestellte Zertifikate
  local T=$1 K       # (tools/handbuch-stack.sh) weiter gelten. Nur Test-Schluessel fuer localhost/ldap.test/mockoidc, nie im Repo.
  for K in ca srv; do
    if [ -s $UMG/ca/$K.key ]; then cp $UMG/ca/$K.key $T/$K.key; else openssl genrsa -out $T/$K.key 2048 2>/dev/null; fi || return 1
  done
  printf 'subjectAltName=DNS:localhost,DNS:ldap.test,DNS:mockoidc,IP:127.0.0.1\nextendedKeyUsage=serverAuth\nbasicConstraints=CA:FALSE\n' > $T/srv.ext
  openssl req -x509 -new -key $T/ca.key -days 365 -subj "/CN=Saga Testumgebung CA (nur Test)" -out $T/ca.pem \
      -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null &&
    openssl req -new -key $T/srv.key -subj "/CN=localhost" -out $T/srv.csr 2>/dev/null &&
    openssl x509 -req -in $T/srv.csr -CA $T/ca.pem -CAkey $T/ca.key -CAserial $T/ca.srl -CAcreateserial -days 365 -extfile $T/srv.ext \
      -out $T/srv.pem 2>/dev/null &&
    openssl verify -CAfile $T/ca.pem $T/srv.pem > /dev/null 2>&1 && chmod 600 $T/*.key || return 1
  # Chromium (Playwright) vertraut der Test-CA nur ueber die NSS-DB im HOME des Laufs (HOME=$UMG/home), nicht systemweit
  mkdir $T/nssdb && certutil -d sql:$T/nssdb -N --empty-password &&
    certutil -d sql:$T/nssdb -A -n saga-umg-test-ca -t "C,," -i $T/ca.pem
}

CA_DATEIEN="ca.key srv.key srv.ext srv.csr ca.srl srv.pem ca.pem"
ca_tauschen() {   # ca_tauschen <ordner>
  local F
  if [ -e $UMG/home/.pki/nssdb ]; then mv $UMG/home/.pki/nssdb $1/nssdb.alt || return 1; fi
  mv $1/nssdb $UMG/home/.pki/nssdb || return 1
  for F in $CA_DATEIEN; do mv -f $1/$F $UMG/ca/$F || return 1; done
}

ca_erneuern() {   # ca_erneuern <sekunden>: neu, wenn etwas fehlt oder so bald ablaeuft. Erst fertig bauen, dann tauschen: geht
  mkdir -p $UMG/ca $UMG/home/.pki     # etwas schief, bleibt der alte Stand und der naechste Lauf versucht es wieder
  (
    flock 9
    ca_frisch "$1" && exit 0          # ein anderer Slot war schneller
    T=$(mktemp -d $UMG/ca/neu.XXXXXX) && [ -d "$T" ] || { echo "WARNUNG: Test-CA nicht erneuert (kein Arbeitsordner)"; exit 1; }
    trap 'rm -rf "$T"' EXIT
    ca_bauen $T || { echo "WARNUNG: Test-CA nicht erneuert, der alte Stand bleibt"; exit 1; }
    # Tauschen mit Ruecksicherung: scheitert ein Schritt, kommt der alte Stand zurueck. Gleiche Schluessel: alte und neue
    # Zertifikate passen waehrend des Tauschs zueinander
    mkdir $T/alt || exit 1
    for F in $CA_DATEIEN; do
      if [ -e $UMG/ca/$F ] && ! cp -p $UMG/ca/$F $T/alt/$F; then echo "WARNUNG: Test-CA nicht getauscht, Sicherung von $F scheiterte"; exit 1; fi
    done
    if ! ca_tauschen $T; then
      for F in $CA_DATEIEN; do if [ -e $T/alt/$F ]; then cp -p $T/alt/$F $UMG/ca/$F; else rm -f $UMG/ca/$F; fi; done
      if [ -d $T/nssdb.alt ]; then rm -rf $UMG/home/.pki/nssdb; mv $T/nssdb.alt $UMG/home/.pki/nssdb; fi
      echo "WARNUNG: Test-CA nicht getauscht, der alte Stand bleibt"; exit 1
    fi
    echo "Test-CA neu: $(openssl x509 -in $UMG/ca/ca.pem -noout -enddate)"
  ) 9> $UMG/ca/.lock
}

einrichten() {
  mkdir -p $UMG/ca $UMG/home $UMG/e0 $UMG/log $UMG/run
  ca_erneuern $((30*86400))
  echo "CA: $(openssl x509 -in $UMG/ca/ca.pem -noout -subject -enddate | tr '\n' ' ')"
  echo "NSS: $(certutil -d sql:$UMG/home/.pki/nssdb -L | grep -c saga-umg) Eintrag"
  # LDAP-Attrappe: ldaptor/twisted/pyOpenSSL nur unter $UMG/pylib (nicht im venv)
  PYTHONPATH=$UMG/pylib python -c "import ldaptor, twisted, OpenSSL" 2>/dev/null || pip install -q --target $UMG/pylib ldaptor
  PYTHONPATH=$UMG/pylib python -c "import ldaptor, twisted; print('ldaptor', ldaptor.__version__ if hasattr(ldaptor, '__version__') else '?', 'twisted', twisted.__version__)"
  # Alte Anruf-Clients fuer tests/browser_screen2.js (Kompatibilitaet E0 und 2.3) - braucht einen vollen Klon
  # 3293: nur bei Erfolg ersetzen - ein fehlgeschlagenes git show liess frueher eine leere Datei zurueck, die innen.sh als
  # SAGA_CALLS23 weitergab (Test las '' statt des 2.3-Clients)
  git -C "$WT" show $E0_REF:static/calls.js > $UMG/e0/calls-e0.js.neu 2>/dev/null && [ -s $UMG/e0/calls-e0.js.neu ] \
    && mv $UMG/e0/calls-e0.js.neu $UMG/e0/calls-e0.js || { rm -f $UMG/e0/calls-e0.js.neu; echo "WARNUNG: $E0_REF fehlt (voller Klon noetig)"; }
  git -C "$WT" show v2.3.0:static/calls.js > $UMG/e0/calls-23.js.neu 2>/dev/null && [ -s $UMG/e0/calls-23.js.neu ] \
    && mv $UMG/e0/calls-23.js.neu $UMG/e0/calls-23.js || { rm -f $UMG/e0/calls-23.js.neu; echo "WARNUNG: v2.3.0 fehlt"; }
  wc -c $UMG/e0/calls-e0.js $UMG/e0/calls-23.js 2>/dev/null | head -2
  # Ton fuer tests/browser_anruf_umzug.js: nicht stationaerer Gleitton (Luecken messbar), 60 s, 48 kHz mono
  [ -f $UMG/ton.wav ] || ffmpeg -v error -f lavfi -i "aevalsrc='0.4*sin(2*PI*t*(350+150*sin(2*PI*0.7*t)))':s=48000:d=60" -ac 1 $UMG/ton.wav
  ls -la $UMG/ton.wav | awk '{print "Ton:", $5, "Bytes"}'
  bauen
  md5sum $UMG_BIN/gjallarhorn $UMG_BIN/saga-media
  # Vorhanden? (nicht installiert von hier): age, Python-Playwright, pg_trgm
  [ -x $UMG_GOBIN/age ] && echo "age: $($UMG_GOBIN/age --version)" || echo "FEHLT age: GOBIN=$UMG_GOBIN go install filippo.io/age/cmd/...@latest"
  PYTHONPATH=$UMG_PWLIB python -c "import playwright.sync_api; from importlib.metadata import version; print('Python-Playwright', version('playwright'), '(Reihen damit: UMG_PYX=$UMG_PWLIB)')" 2>/dev/null || \
    echo "FEHLT Python-Playwright: pip install --target $UMG_PWLIB playwright==<Version wie node>"
  psql -h /tmp -p 55432 -U saga -Atc "select 'pg_trgm verfuegbar: ' || count(*) from pg_available_extensions where name='pg_trgm'" postgres
}

bauen() {   # Knoten-Binaries aus dem Worktree (wie das Image: CGO_ENABLED=0 -trimpath) nach UMG_BIN, wenn sie fehlen
  [ -x $UMG_BIN/gjallarhorn ] && [ -x $UMG_BIN/saga-media ] && return 0
  echo "baue gjallarhorn/saga-media ($REV) nach $UMG_BIN ..."
  mkdir -p $UMG_BIN
  (cd "$WT/gjallarhorn" && CGO_ENABLED=0 go build -trimpath -o $UMG_BIN/gjallarhorn .) && \
  (cd "$WT/media" && CGO_ENABLED=0 go build -trimpath -o $UMG_BIN/saga-media .) || { echo "WARNUNG: Go-Bau fehlgeschlagen"; return 1; }
}

aufraeumen() {   # nur Prozesse im Namensraum <UMG_NS><slot> (auch eigene Prozessgruppen wie timeout/Chromium), dann loeschen
  local NS=$1 sig P
  for sig in TERM KILL; do P=$(ip netns pids $NS 2>/dev/null | tr '\n' ' '); [ -n "$P" ] && { echo "Reste ($sig): $P"; kill -$sig $P 2>/dev/null; sleep 2; }; done
  ip netns del $NS 2>/dev/null
  return 0
}

lauf() {
  local ART=$1 SLOT=$2 F=${3#tests/} TAG=${4:-}
  case $ART in server|sso|knoten|fed|fedknoten) ;; *) echo "Art unbekannt: $ART"; exit 2;; esac
  # 2925: Reihen, die die LDAP-/OIDC-Attrappen brauchen, laufen auch bei Art server als sso (sonst nur FAIL ohne Aussage)
  case $ART:$(basename $F) in server:sso_ldap.py|server:avatare.py|server:sso_neuanmeldung.py|server:browser_sso_neuanmeldung.py|server:ldap_zaehlung.py) echo "Art sso statt server ($(basename $F) braucht LDAP/OIDC)"; ART=sso ;; esac
  # 3297: Reihen, die einen Server hinter dem eingebauten Knoten brauchen (steht im Kopf der Reihe: Art knoten), laufen bei Art server als knoten
  case $ART:$(basename $F) in server:horn_uebergabe_voll_2455.py) echo "Art knoten statt server ($(basename $F) braucht saga-media + eingebauten Knoten)"; ART=knoten ;; esac
  [ "$SLOT" -ge 0 ] 2>/dev/null && [ "$SLOT" -le 8 ] || { echo "Slot 0..8 (Ports 9001+10*slot ... +9)"; exit 2; }
  # 3298: Treiber und Laborreihen (Kopfzeile "// treiber: <aufrufende Reihe>" bzw. "// labor: <Grund>", in .py "# ...") laufen nicht
  # allein: sie werden von einer anderen Reihe gestartet (Treiber) oder brauchen etwas ausserhalb der Umgebung (Labor). Der Lauf
  # meldet das klar (rc=0, skip=1, Art treiber/labor) statt mit rc=2 "SAGA_BASE ... setzen" rot zu werden. Erzwingen: UMG_TREIBER=1.
  # Nur die ersten 5 Zeilen zaehlen (ein Kommentar "# labor: ..." weiter unten soll eine Reihe nicht still ueberspringen).
  local TFP=$WT/tests/$F KIND
  case $F in /*) TFP=$F;; esac
  # 3748: eine Reihe, die es nicht gibt (Tippfehler), lief frueher bis zu Server und Datenbank und endete mit Exit 0
  if [ ! -f "$TFP" ]; then
    echo "Reihe nicht gefunden: $TFP"; mkdir -p $UMG
    printf '%s\t%s\t%s\trc=2\tok=0\tfail=0\tskip=0\ttb=-\t0s\t%s\t%s\n' "$(basename $F)${TAG:+.$TAG}" fehlt "$SLOT" "$(date +%T)" - | tee -a $UMG/ergebnis.tsv
    return 2
  fi
  KIND=$(head -n 5 "$TFP" 2>/dev/null | grep -a -m1 -E '^(//|#) (treiber|labor):' | sed -E 's#^(//|\#) (treiber|labor): *#\2\t#')
  if [ -n "$KIND" ] && [ "${UMG_TREIBER:-0}" != 1 ]; then
    local W=${KIND%%$'\t'*} WHY=${KIND#*$'\t'} NM=$(basename $F)${TAG:+.$TAG} LG
    LG=$UMG/log/$SLOT/$NM.log; mkdir -p $UMG/log/$SLOT
    case $W in treiber) echo "SKIP $(basename $F): TREIBER, uebersprungen - wird von $WHY gestartet (UMG_TREIBER=1 erzwingt den Lauf)" ;;
               *) echo "SKIP $(basename $F): LABORREIHE, uebersprungen - $WHY (UMG_TREIBER=1 erzwingt den Lauf)" ;; esac > $LG
    cat $LG
    printf '%s\t%s\t%s\trc=0\tok=0\tfail=0\tskip=1\ttb=-\t0s\t%s\t%s\n' "$NM" "$W" "$SLOT" "$(date +%T)" "$LG" | tee -a $UMG/ergebnis.tsv
    return 0
  fi
  local NS=$UMG_NS$SLOT NAME=$(basename $F)${TAG:+.$TAG}
  # Ein Slot = ein Lauf zur Zeit (Namensraum, DB, run/<slot> und Ports gehoeren dem Slot): Sperre je Namensraum, auch ueber
  # verschiedene UMG-Ordner hinweg. Faellt mit dem Lauf (auch bei Abbruch) - Reste raeumt der naechste Lauf auf.
  exec 9>/run/lock/saga-umgebung-$NS.lock
  flock -n 9 || { echo "Slot $SLOT ($NS) ist belegt (anderer Lauf) - anderen Slot nehmen"; exit 3; }
  # run/<slot> und die DB gehoeren dem Slot auch bei anderem UMG_NS (z. B. tools/handbuch-stack.sh hb6 neben um6, Bugs-DB 2476)
  mkdir -p $UMG/run
  exec 8>$UMG/run/.slot-$SLOT.lock 7>/run/lock/saga-umgebung-db-${UMG_DB}_$SLOT.lock
  flock -n 8 && flock -n 7 || { echo "Slot $SLOT: $UMG/run/$SLOT bzw. DB ${UMG_DB}_$SLOT gehoert einem anderen Lauf - anderen Slot nehmen"; exit 3; }
  # 3297: Reihen, die selbst saga-media/gjallarhorn aus UMG_BIN starten (eigene Instanz, SAGA_MEDIA_BIN), brauchen die Binaries auch bei Art server
  case $(basename $F) in einport.py|horn_admin_eingebaut.py) bauen || echo "WARNUNG: ohne Binaries bauen diese Reihen selbst (go build)" ;; esac
  case $ART in knoten|fedknoten) bauen || { echo "ohne gjallarhorn/saga-media kein Lauf der Art $ART (UMG_BIN=$UMG_BIN)"; exit 2; } ;; esac
  # Test-CA abgelaufen (oder in der naechsten Stunde): jetzt erneuern, sonst scheitern alle Reihen mit TLS ohne klare Ursache
  [ ! -f $UMG/ca/ca.pem ] || ca_frisch ${UMG_CA_REST:-3600} || ca_erneuern ${UMG_CA_REST:-3600}      # UMG_CA_REST: nur Selbsttest
  # Python-Reihen mit Browser brauchen Playwright aus UMG_PWLIB - auch ohne UMG_PYX von Hand
  case $F in *.py) [ -z "${UMG_PYX:-}" ] && grep -qE '^ *(from|import) playwright' "$TFP" && export UMG_PYX=$UMG_PWLIB ;; esac
  local RUN=$UMG/run/$SLOT LOG=$UMG/log/$SLOT/$NAME.log     # je Slot: dieselbe Reihe in zwei Slots ueberschreibt sich nicht (Bugs-DB 2810)
  mkdir -p $UMG/log/$SLOT
  local T0=$(date +%s)
  {
    echo "== $NAME art=$ART slot=$SLOT ns=$NS db=${UMG_DB}_$SLOT rev=$REV bin=$UMG_BIN $(date '+%F %T')"
    aufraeumen $NS                      # Reste eines abgebrochenen Laufs auf diesem Slot - vor dropdb (sonst haengen sie noch an der DB)
    rm -rf $RUN; mkdir -p $RUN/shots
    dropdb -h /tmp -p 55432 -U saga --if-exists ${UMG_DB}_$SLOT && createdb -h /tmp -p 55432 -U saga ${UMG_DB}_$SLOT || echo "DB-Anlage fehlgeschlagen"
    trap "aufraeumen $NS; exit 143" TERM INT
    ip netns add $NS && ip -n $NS link set lo up || { echo "netns fehlgeschlagen"; exit 1; }
    # Attrappe mit privater Adresse + Standardweg: WebRTC (Chromium) sammelt keine ICE-Kandidaten nur auf lo
    ip -n $NS link add um0 type dummy && ip -n $NS addr add 10.78.$SLOT.1/24 dev um0 && ip -n $NS link set um0 up && \
      ip -n $NS route add unreachable default || echo "Attrappe fehlgeschlagen"
    printf '127.0.0.1 localhost ldap.test mockoidc\n::1 localhost\n' > $RUN/hosts
    [ -n "${UMG_HOSTS:-}" ] && printf '%s\n' "$UMG_HOSTS" >> $RUN/hosts      # weitere Namen (z. B. Anzeige-Hosts der Handbuch-Bilder)
    ART=$ART SLOT=$SLOT F=$F RUN=$RUN WT=$WT D=$D DBN=${UMG_DB}_$SLOT PGSOCK=$PGSOCK \
      ip netns exec $NS unshare -m --propagation private bash $D/innen.sh 9>&- 8>&- 7>&-
    echo "== innen rc=$?"
    aufraeumen $NS
    trap - TERM INT
    dropdb -h /tmp -p 55432 -U saga --if-exists ${UMG_DB}_$SLOT
  } > "$LOG" 2>&1
  local RC=$(sed -n 's/^== test rc=\([0-9]*\).*/\1/p' "$LOG" | tail -1)
  # Ausgabeformate der Reihen: "OK ..."/"FAIL ...", "  ok: ..."/"  FEHLT: ..." (Menue-/Seitenleisten-Reihen), "FEHL ..." (projektseite),
  # nur eine Schlusszeile "ALLES OK (N Pruefungen)" / "PM-VEKTOREN a/b ... ALLES GRUEN" (3299: sonst stand dort ok=0 trotz rc=0)
  local NOK=$(grep -cE '^ *OK |^  ok: ' "$LOG") NF=$(grep -cE '^ *FAIL|^  FEHLT: |^FEHL ' "$LOG") NS_=$(grep -cE '^ *SKIP' "$LOG") TB=-
  [ "$NOK" = 0 ] && NOK=$(sed -nE 's/.*ALLES OK \(([0-9]+) Pr.*/\1/p; s/^[^0-9]*[0-9]+\/([0-9]+) .*ALLES GRUEN.*/\1/p' "$LOG" | tail -1) && NOK=${NOK:-0}
  local SL=$(ls $RUN/server.log $RUN/fed/*/server.log 2>/dev/null)
  [ -n "$SL" ] && TB=$(cat $SL | grep -a -c Traceback)
  # 3748: gruen ohne eine einzige gezaehlte Pruefung ist kein Beleg - in der Tabelle als ok=leer
  [ "${RC:-?}" = 0 ] && [ "$NOK$NF$NS_" = 000 ] && { NOK=leer; echo "HINWEIS $NAME: rc=0, aber keine Pruefung gezaehlt - kein Beleg"; }
  printf '%s\t%s\t%s\trc=%s\tok=%s\tfail=%s\tskip=%s\ttb=%s\t%ss\t%s\t%s\n' "$NAME" "$ART" "$SLOT" "${RC:-?}" "$NOK" "$NF" "$NS_" "$TB" "$(($(date +%s)-T0))" "$(date +%T)" "$LOG" | tee -a $UMG/ergebnis.tsv
  # 3748: Exit-Code wie die Reihe; ohne Ergebnis (Abbruch vor dem Test) oder mit gezaehlten Fehlern nie 0
  [ "${RC:-1}" = 0 ] && [ "$NF" != 0 ] && return 1
  return ${RC:-1}
}

case ${1:-} in
  einrichten) einrichten ;;
  lauf) shift; lauf "$@" ;;
  stop) aufraeumen $UMG_NS${2:?slot}; echo "$UMG_NS$2 weg" ;;
  env) echo "UMG=$UMG UMG_BIN=$UMG_BIN UMG_GOBIN=$UMG_GOBIN UMG_PWLIB=$UMG_PWLIB UMG_NS=$UMG_NS UMG_DB=$UMG_DB E0=$E0_REF WT=$WT" ;;
  *) sed -n 2,25p "$0" ;;
esac
