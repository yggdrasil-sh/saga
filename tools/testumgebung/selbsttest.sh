#!/bin/bash
# Selbsttest der Testumgebung (saga-test, root): Exit-Codes von "umgebung.sh lauf" (Bugs-DB 3748) und Erneuern der Test-CA.
#   selbsttest.sh [slot]     Standard Slot 8; eigener Ordner, eigener Namensraum (umst<slot>) und eigene DB, stoert keinen Lauf
set -u
D=$(cd "$(dirname "$0")" && pwd) SLOT=${1:-8}
ALT=${UMG:-/srv/saga-test/tmp/umgebung}
export UMG=$(mktemp -d "$(dirname "$ALT")/umg-selbst.XXXXXX") UMG_NS=umst UMG_DB=saga_umst UMG_SERVER=0 UMG_CA_REST=172800
trap 'rm -rf "$UMG"' EXIT
[ -d "$ALT/pylib" ] && ln -s "$ALT/pylib" "$UMG/pylib"
N=0 F=0
pruefe() { if [ "$2" = "$3" ]; then N=$((N+1)); echo "OK   $1"; else F=$((F+1)); echo "FAIL $1: $2 statt $3"; fi; }
lauf() { AUS=$("$D/umgebung.sh" lauf server "$SLOT" "$1" 2>&1); RC=$?; ZEILE=$(tail -1 <<< "$AUS"); }
reihe() { printf '%s\n' "$2" > "$UMG/$1"; lauf "$UMG/$1"; }
feld() { cut -f"$1" <<< "$ZEILE"; }

lauf gibtsnicht.py
pruefe "fehlende Reihe: Exit 2" $RC 2
pruefe "fehlende Reihe: Zeile rc=2, Art fehlt" "$(feld 2) $(feld 4)" "fehlt rc=2"
pruefe "fehlende Reihe: nichts gestartet" "$(ls -d "$UMG/run/$SLOT" 2>/dev/null)" ""

# Test-CA: gilt nur noch einen Tag (Grenze hier: zwei) -> der naechste Lauf erneuert sie, die Schluessel bleiben
mkdir -p "$UMG/ca" "$UMG/home"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=alt" -keyout "$UMG/ca/ca.key" -out "$UMG/ca/ca.pem" 2>/dev/null
KEY=$(md5sum < "$UMG/ca/ca.key"); pruefe "alte Test-CA liegt bereit" "$([ -s "$UMG/ca/ca.key" ] && [ -s "$UMG/ca/ca.pem" ]; echo $?)" 0
reihe gruen.py 'print("OK   eins")'
pruefe "gruene Reihe: Exit 0" $RC 0
pruefe "gruene Reihe: rc=0 ok=1" "$(feld 4) $(feld 5)" "rc=0 ok=1"
openssl x509 -in "$UMG/ca/ca.pem" -noout -checkend $((300*86400)) > /dev/null; pruefe "Test-CA erneuert (noch ueber 300 Tage)" $? 0
pruefe "CA-Schluessel unveraendert" "$(md5sum < "$UMG/ca/ca.key")" "$KEY"
openssl verify -CAfile "$UMG/ca/ca.pem" "$UMG/ca/srv.pem" > /dev/null 2>&1; pruefe "Serverzertifikat passt zur CA" $? 0
pruefe "NSS-DB kennt die CA" "$(certutil -d sql:"$UMG/home/.pki/nssdb" -L | grep -c saga-umg)" 1
STAND=$(md5sum "$UMG/ca/ca.pem" "$UMG/ca/srv.pem")

reihe rot.py 'print("OK   eins"); print("FAIL zwei"); raise SystemExit(1)'
pruefe "rote Reihe: Exit 1" $RC 1
reihe still.py 'print("FAIL eins")'
pruefe "gezaehlter Fehler trotz rc=0: Exit 1" "$RC $(feld 4)" "1 rc=0"
reihe leer.py 'print("fertig")'
pruefe "ohne Pruefung: Exit 0, ok=leer" "$RC $(feld 5)" "0 ok=leer"
pruefe "ohne Pruefung: Hinweis" "$(grep -c 'kein Beleg' <<< "$AUS")" 1
reihe treiber.py '# treiber: andere.py'
pruefe "Treiber: Exit 0, skip=1" "$RC $(feld 2) $(feld 7)" "0 treiber skip=1"
[ -n "$STAND" ] && pruefe "gueltige CA bleibt unveraendert" "$(md5sum "$UMG/ca/ca.pem" "$UMG/ca/srv.pem")" "$STAND"
if [ $F = 0 ]; then echo "ALLES OK ($N Pruefungen)"; else echo "$F FEHLER"; exit 1; fi
