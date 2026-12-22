#!/bin/bash
# Selbsttest der Testumgebung (saga-test, root): Exit-Codes von "umgebung.sh lauf" (Bugs-DB 3748) und Erneuern der Test-CA.
#   selbsttest.sh [slot]     Standard Slot 8; eigener Ordner, eigener Namensraum (umst<slot>) und eigene DB, stoert keinen Lauf
set -u
D=$(cd "$(dirname "$0")" && pwd) SLOT=${1:-8}
ALT=${UMG:-/srv/saga-test/tmp/umgebung}
# Ohne eigenen Ordner sofort aufhoeren: mit leerem UMG schriebe der Test als root nach /ca und /home
NEU=$(mktemp -d "$(dirname "$ALT")/umg-selbst.XXXXXX") && [ -d "$NEU" ] || { echo "FAIL kein Arbeitsordner neben $ALT"; exit 1; }
trap 'rm -rf "$NEU"' EXIT
export UMG=$NEU UMG_NS=umst UMG_DB=saga_umst UMG_SERVER=0 UMG_CA_REST=172800
[ -d "$ALT/pylib" ] && ln -s "$ALT/pylib" "$UMG/pylib"
N=0 F=0
pruefe() { if [ "$2" = "$3" ]; then N=$((N+1)); echo "OK   $1"; else F=$((F+1)); echo "FAIL $1: $2 statt $3"; fi; }
lauf() { AUS=$("$D/umgebung.sh" lauf server "$SLOT" "$1" 2>&1); RC=$?; ZEILE=$(tail -1 <<< "$AUS"); }
reihe() { printf '%s\n' "$2" > "$UMG/$1"; lauf "$UMG/$1"; }
feld() { cut -f"$1" <<< "$ZEILE"; }
summe() { (cd "$UMG" && md5sum ca/ca.key ca/ca.pem ca/srv.key ca/srv.pem home/.pki/nssdb/cert9.db 2>&1); }
lange() { openssl x509 -in "$UMG/ca/$1.pem" -noout -checkend $((300*86400)) > /dev/null 2>&1; echo $?; }

lauf gibtsnicht.py
pruefe "fehlende Reihe: Exit 2" $RC 2
pruefe "fehlende Reihe: Zeile rc=2, Art fehlt" "$(feld 2) $(feld 4)" "fehlt rc=2"
pruefe "fehlende Reihe: nichts gestartet" "$(ls -d "$UMG/run/$SLOT" 2>/dev/null)" ""

# Vollstaendige alte Kette, die nur noch einen Tag gilt (Grenze hier: zwei Tage)
mkdir -p "$UMG/ca" "$UMG/home/.pki/nssdb"
( cd "$UMG/ca" && openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=Saga Testumgebung CA (nur Test)" -keyout ca.key -out ca.pem &&
  openssl req -newkey rsa:2048 -nodes -subj "/CN=localhost" -keyout srv.key -out srv.csr &&
  openssl x509 -req -in srv.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days 1 -out srv.pem && cp srv.pem "$UMG/alt.pem" &&
  certutil -d sql:"$UMG/home/.pki/nssdb" -N --empty-password && certutil -d sql:"$UMG/home/.pki/nssdb" -A -n saga-umg-test-ca -t "C,," -i ca.pem ) 2>/dev/null
pruefe "alte Kette liegt bereit" $? 0
VOR=$(summe) KEYS=$(cat "$UMG/ca/ca.key" "$UMG/ca/srv.key" | md5sum)

# certutil scheitert: der alte Stand bleibt vollstaendig, die Reihe laeuft trotzdem
mkdir "$UMG/kaputt"; printf '#!/bin/sh\nexit 1\n' > "$UMG/kaputt/certutil"; chmod 755 "$UMG/kaputt/certutil"
PATH="$UMG/kaputt:$PATH" reihe gruen.py 'print("OK   eins")'
pruefe "Erneuern scheitert: Warnung" "$(grep -c 'alte Stand bleibt' <<< "$AUS")" 1
pruefe "Erneuern scheitert: nichts veraendert, nichts liegen geblieben" "$(summe) $(ls -d "$UMG"/ca/neu.* 2>/dev/null)" "$VOR "

# Der Tausch scheitert mittendrin (mv verweigert ca.pem, den letzten Schritt): alles kommt zurueck
MV=$(command -v mv); rm "$UMG/kaputt/certutil"
printf '#!/bin/sh\ncase "$*" in */ca.pem) exit 1;; esac\nexec %s "$@"\n' "$MV" > "$UMG/kaputt/mv"; chmod 755 "$UMG/kaputt/mv"
PATH="$UMG/kaputt:$PATH" lauf "$UMG/gruen.py"
pruefe "Tausch scheitert: Warnung" "$(grep -c 'nicht getauscht' <<< "$AUS")" 1
pruefe "Tausch scheitert: alter Stand zurueck, nichts liegen geblieben" "$(summe) $(ls -d "$UMG"/ca/neu.* 2>/dev/null)" "$VOR "

# Drei gleichzeitig: genau einer erneuert
for i in 1 2 3; do UMG_NS=umst$i UMG_DB=saga_umst$i "$D/umgebung.sh" lauf server $(((SLOT+i)%9)) "$UMG/gruen.py" > "$UMG/par$i" 2>&1 & done; wait
pruefe "gleichzeitig: einmal erneuert" "$(cat "$UMG"/par? | grep -c '^Test-CA neu')" 1
pruefe "gleichzeitig: alle gruen" "$(cat "$UMG"/par? | grep -c 'rc=0.ok=1.fail=0')" 3
pruefe "CA und Serverzertifikat gelten ueber 300 Tage" "$(lange ca) $(lange srv)" "0 0"
pruefe "Schluessel unveraendert" "$(cat "$UMG/ca/ca.key" "$UMG/ca/srv.key" | md5sum)" "$KEYS"
openssl verify -CAfile "$UMG/ca/ca.pem" "$UMG/ca/srv.pem" "$UMG/alt.pem" > /dev/null 2>&1; pruefe "neues und altes Serverzertifikat passen zur neuen CA" $? 0
pruefe "NSS-DB kennt die neue CA" "$(certutil -d sql:"$UMG/home/.pki/nssdb" -L -n saga-umg-test-ca -a | openssl x509 -noout -fingerprint)" \
  "$(openssl x509 -in "$UMG/ca/ca.pem" -noout -fingerprint)"
STAND=$(summe)

reihe gruen.py 'print("OK   eins")'
pruefe "gruene Reihe: Exit 0, ok=1" "$RC $(feld 4) $(feld 5)" "0 rc=0 ok=1"
pruefe "gueltige CA bleibt unveraendert" "$(summe)" "$STAND"
reihe rot.py 'print("OK   eins"); print("FAIL zwei"); raise SystemExit(7)'
pruefe "rote Reihe: Exit-Code der Reihe" $RC 7
reihe still.py 'print("FAIL eins")'
pruefe "gezaehlter Fehler trotz rc=0: Exit 1" "$RC $(feld 4)" "1 rc=0"
reihe leer.py 'print("fertig")'
pruefe "ohne Pruefung: Exit 0, ok=leer" "$RC $(feld 5)" "0 ok=leer"
pruefe "ohne Pruefung: Hinweis" "$(grep -c 'kein Beleg' <<< "$AUS")" 1
reihe treiber.py '# treiber: andere.py'
pruefe "Treiber: Exit 0, skip=1" "$RC $(feld 2) $(feld 7)" "0 treiber skip=1"
if [ $F = 0 ]; then echo "ALLES OK ($N Pruefungen)"; else echo "$F FEHLER"; exit 1; fi
