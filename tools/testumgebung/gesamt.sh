#!/bin/bash
# Gesamtlauf: eine Liste von Server-Reihen auf parallelen Slots abarbeiten (Art server, jede Reihe in eigenem Namensraum).
#   gesamt.sh <liste> [tag]      Liste: eine Reihe je Zeile (mit oder ohne tests/). Ergebnis: $UMG/gesamt-<tag>.tsv
# Parallele Slots: UMG_PARALLEL (Standard 6, Slots 0..5; Hoechstwert 9 = Slots 0..8). Ein Arbeiter je Slot holt unter flock
# die naechste Zeile; lange Reihen vorn in die Liste, dann bleibt am Ende kein Arbeiter allein uebrig.
# Messung 3354 (saga-test, 16 Kerne/30 GB, 109 Reihen Teilmenge, derselbe Satz je Stufe, vmstat alle 5 s):
#   Slots  Laufzeit  CPU mittel/Spitze  RAM frei (min)  Swap     rot
#     2    36 min     5 / 39 %          23,7 GB         +0       1 (veroeffentlichen.py, im Wiederholungslauf gruen)
#     3    25 min     7 / 41 %          23,2 GB         +0       0
#     4    19 min     9 / 39 %          22,8 GB         +0       2 (browser_klingeln.js, browser_meeting.js; einzeln 2x gruen)
#     6    13 min    13 / 50 %          21,7 GB         +0       0 (zweimal gemessen)
#     8    10 min    18 / 60 %          20,7 GB         +0       0
#   IO-Wartezeit 0 %, kein Swap-Wachstum. Der Gewinn flacht ab 6 ab (die langen Reihen bestimmen die Laufzeit); 6 laesst
#   Slots 6..8 fuer Einzelaufrufe der Pruefer frei. Mit mehreren Gesamtlaeufen zugleich Slots nicht doppelt belegen
#   (ein Slot = ein Lauf, sonst "Slot ... ist belegt": der Arbeiter endet, die Reihe geht an einen anderen). Ein zweiter
#   Gesamtlauf zugleich braucht eigenes UMG, UMG_NS und UMG_DB (sonst Sperren und Slots gemeinsam). Nur Art server
#   (Reihen fuer sso/knoten/fed gehoeren nicht in die Liste). Exit-Code 0 nur ohne rote Reihen; Strg-C beendet den Lauf (130). Wackler-Kandidaten (zeitkritisch): browser_klingeln.js, browser_meeting.js.
set -u
LISTE=${1:?Liste} TAG=${2:-gesamt}
D=$(cd "$(dirname "$0")" && pwd)
export UMG=${UMG:-/srv/saga-test/tmp/umgebung}
N=${UMG_PARALLEL:-6}
[ "$N" -ge 1 ] && [ "$N" -le 9 ] 2>/dev/null || { echo "UMG_PARALLEL 1..9"; exit 2; }
mkdir -p $UMG; Q=$(mktemp -d $UMG/gesamt.XXXXXX); grep -v -E '^[[:space:]]*(#|$)' "$LISTE" > $Q/liste; : > $Q/pos   # Leer-/Kommentarzeilen beenden sonst den Lauf
OUT=$UMG/gesamt-$TAG.tsv; : > $OUT; rm -f $OUT.belegt
cd "$D/../.."
next() { ( flock 9; n=$(( $(wc -l < $Q/pos) + 1 )); l=$(sed -n "${n}p" $Q/liste); [ -n "$l" ] && echo x >> $Q/pos; echo "$l" ) 9>$Q/lock; }
worker() {
  local slot=$1 r L PYX
  while r=$(next); [ -n "$r" ]; do
    r=${r#tests/}; PYX=${UMG_PYX:-}
    case $r in *.py) grep -q playwright tests/$r && PYX=${UMG_PWLIB:-/srv/saga-test/tmp/suite/pylib} ;; *.js) PYX=${UMG_PWLIB:-/srv/saga-test/tmp/suite/pylib} ;; esac
    L=$(UMG_PYX=$PYX timeout -k 30 1750 $D/umgebung.sh lauf server $slot $r $TAG < /dev/null 2>&1 | tail -1)
    case $L in "$r"*) printf '%s\n' "$L" | sed "s/^$r\.$TAG/$r/" >> $OUT ;;
      # Slot gehoert einem anderen Lauf: nicht aufraeumen (stop wuerde dessen Prozesse beenden). Die Reihe kommt zurueck in die Liste (ein anderer Arbeiter nimmt sie), dieser Arbeiter endet.
      *"ist belegt"*|*"gehoert einem anderen Lauf"*) printf '%s\tBELEGT\t%s\n' "$r" "$L" >> $OUT.belegt
         ( flock 9; echo "$r" >> $Q/liste ) 9>$Q/lock; return ;;
      # Abbruch (z. B. timeout -k): Reste nur aufraeumen, solange niemand den Slot haelt
      *) printf '%s\tABBRUCH\t%s\n' "$r" "$(echo "$L" | cut -c1-200)" >> $OUT
         flock -n /run/lock/saga-umgebung-${UMG_NS:-um}$slot.lock $D/umgebung.sh stop $slot >/dev/null 2>&1 ;; esac
  done
}
trap 'kill $P 2>/dev/null; rm -rf $Q; echo "abgebrochen - laufende Reihen enden von selbst"; exit 130' INT TERM
P=""; for i in $(seq 0 $((N-1))); do worker $i & P="$P $!"; sleep 2; done
wait $P
REST=$(( $(wc -l < $Q/liste) - $(wc -l < $Q/pos) ))     # nur >0, wenn alle Arbeiter wegen belegter Slots endeten
rm -rf $Q
ROT=$(awk -F'\t' '$4!="rc=0" || $6!="fail=0"' $OUT | wc -l)
LEER=$(awk -F'\t' '$5=="ok=leer" {print $1}' $OUT | tr '\n' ' '); [ -n "$LEER" ] && echo "ohne gezaehlte Pruefung (kein Beleg): $LEER"
echo "fertig: $(wc -l < $OUT) Reihen, rot: $ROT, nicht gelaufen: $REST (siehe $OUT)"; [ -s $OUT.belegt ] && echo "belegte Slots: $OUT.belegt"
[ "$ROT" = 0 ] && [ "$REST" = 0 ]   # Exit-Code 0 nur ohne Rot und ohne ungelaufene Reihen
