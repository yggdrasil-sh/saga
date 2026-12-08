#!/bin/sh
# Autoupdate-Skript (tools/saga-autoupdate.sh) auf einem Server erneuern oder neu einsetzen - ein Befehl, mit Vorabblick.
#   sh saga-autoupdate-installieren.sh --pruefen [SAGA-ORDNER]   zeigt Ordner und Unterschiede, aendert nichts
#   sudo sh saga-autoupdate-installieren.sh [SAGA-ORDNER]        installiert
# Optionen: --vorlage DATEI (Standard: saga-autoupdate.sh neben diesem Skript)
# Der Saga-Ordner (mit .env) kommt aus dem 1. Argument, sonst aus dem vorhandenen Skript (erkannt werden
# cd /pfad, cd "/pfad" und DIR=${1:-'/pfad'}). Wird nichts erkannt oder fehlt die .env: Abbruch, es wird nichts geaendert.
# Ziel (Standard /usr/local/sbin/saga-autoupdate) per SAGA_AUTOUPDATE_ZIEL umlenkbar, fuer Tests.
# Das alte Skript wird als <Ziel>.vor-<JJJJMMTT-HHMM> gesichert (nur wenn es sich unterscheidet), neu atomar eingesetzt (mv).
set -eu
ZIEL=${SAGA_AUTOUPDATE_ZIEL:-/usr/local/sbin/saga-autoupdate}
PRUEFEN=0; VORLAGE=""; DIR=""
die() { echo "FEHLER: $*" >&2; exit 2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --pruefen) PRUEFEN=1 ;;
    --vorlage) [ $# -ge 2 ] || die "--vorlage braucht eine Datei"; VORLAGE=$2; shift ;;
    -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
    -*) die "unbekannte Option $1" ;;
    *) [ -z "$DIR" ] || die "nur ein Saga-Ordner erlaubt"; DIR=$1 ;;
  esac
  shift
done
[ -n "$VORLAGE" ] || VORLAGE=$(dirname "$0")/saga-autoupdate.sh
[ -f "$VORLAGE" ] || die "Vorlage $VORLAGE nicht gefunden (curl -fsSLO https://raw.githubusercontent.com/yggdrasil-sh/saga/main/tools/saga-autoupdate.sh)"
grep -q '@SAGA_DIR@' "$VORLAGE" || die "Vorlage $VORLAGE enthaelt den Platzhalter @SAGA_DIR@ nicht"

# Ordner aus dem vorhandenen Skript lesen (alle Formen; mehrere verschiedene Treffer sind zu unsicher)
ALT=""
if [ -f "$ZIEL" ]; then
  TREFFER=$(sed -n -e 's/^cd "\(\/.*\)"[[:space:]]*$/\1/p' -e "s/^cd '\(\/.*\)'[[:space:]]*\$/\1/p" \
    -e 's/^cd \(\/[^ "'"'"']*\)[[:space:]]*$/\1/p' -e "s/^DIR=\${1:-'\(\/.*\)'}[[:space:]]*\$/\1/p" "$ZIEL" | sort -u)
  N=$(printf '%s' "$TREFFER" | grep -c . || true)
  [ "$N" -le 1 ] || die "im vorhandenen Skript $ZIEL stehen mehrere Ordner ($(echo $TREFFER)) - Ordner als Argument angeben"
  ALT=$TREFFER
fi
if [ -z "$DIR" ]; then
  [ -n "$ALT" ] || die "Saga-Ordner nicht erkannt ($ZIEL fehlt oder hat keine bekannte Form) - Ordner als Argument angeben"
  DIR=$ALT
fi
case "$DIR" in /*) ;; *) die "Saga-Ordner muss ein absoluter Pfad sein: $DIR" ;; esac
case "$DIR" in *\|*|*\&*|*\\*|*\'*|*\"*|*' '*) die "Saga-Ordner enthaelt ein nicht erlaubtes Zeichen (| & \\ ' \" Leerzeichen): $DIR" ;; esac
[ -f "$DIR/.env" ] || die "$DIR/.env fehlt - das ist kein Saga-Ordner"
[ -z "$ALT" ] || [ "$ALT" = "$DIR" ] || echo "Hinweis: das vorhandene Skript nutzt $ALT, eingesetzt wird $DIR (Argument)"

T=$(mktemp -d "${TMPDIR:-/tmp}/saga-au.XXXXXX"); trap 'rm -rf "$T"' EXIT
sed "s|@SAGA_DIR@|$DIR|" "$VORLAGE" > "$T/neu"
grep -q '@SAGA_DIR@' "$T/neu" && die "Platzhalter nach dem Ersetzen noch vorhanden"
sh -n "$T/neu" || die "neues Skript besteht sh -n nicht"
grep -q "^DIR=\${1:-'$DIR'}\$" "$T/neu" || die "neues Skript unerwartet (Ordnerzeile fehlt)"

echo "Saga-Ordner: $DIR"
echo "Ziel:        $ZIEL"
if [ -f "$ZIEL" ] && cmp -s "$ZIEL" "$T/neu"; then
  echo "Unterschied: keiner - das Skript ist schon aktuell."; exit 0
fi
if [ -f "$ZIEL" ]; then echo "Unterschied:"; diff -u "$ZIEL" "$T/neu" | sed 's/^/  /' || true
else echo "Unterschied: Ziel existiert noch nicht, wird neu angelegt."; fi
[ "$PRUEFEN" = 0 ] || { echo "(--pruefen: nichts geaendert)"; exit 0; }

ZD=$(dirname "$ZIEL"); [ -d "$ZD" ] || die "Zielordner $ZD fehlt"
if [ -f "$ZIEL" ]; then
  SI="$ZIEL.vor-$(date +%Y%m%d-%H%M)"
  [ ! -e "$SI" ] || SI="$SI-$$"
  cp -p "$ZIEL" "$SI"; echo "Gesichert:   $SI"
fi
cp "$T/neu" "$ZIEL.neu.$$"; chmod 755 "$ZIEL.neu.$$"; mv -f "$ZIEL.neu.$$" "$ZIEL"
echo "Installiert: $ZIEL (Modus 755, Ordner $DIR)"
echo "Der Timer nutzt es ab dem naechsten Lauf. Pruefen: sudo $ZIEL; journalctl -t saga-autoupdate"
