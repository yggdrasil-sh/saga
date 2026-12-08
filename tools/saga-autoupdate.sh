#!/bin/sh
# Saga automatisch aktualisieren: Image laut SAGA_VERSION (.env) ziehen; nur wenn es neu ist, saga neu starten.
# Vor Datenbank-Aenderungen legt Saga selbst ein Backup an. Log: journalctl -t saga-autoupdate
#
# Downgrade-Schutz (Bugs-DB 3287): Ein Neulauf eines alten CI-Laufs kann die gleitenden Tags (:2, :latest, ...) auf ein
# aelteres Image setzen. Das Skript wechselt bei gleitenden Tags nie auf ein Image mit kleinerem Label saga.commit-seq
# (Anzahl der Commits bis zum gebauten Commit, waechst entlang main streng; Uhren und Build-Zeit spielen keine Rolle).
#   - laufendes Image mit Label, neues ohne  -> aelter behandeln, bleiben (alte Workflow-Datei setzt das Label nicht)
#   - beide ohne Label                        -> wechseln (Uebergang)
#   - gleicher Wert, anderes Image            -> wechseln (Neubau desselben Commits)
#   - SAGA_ERLAUBE_ZURUECK=1 in .env          -> Schutz aus (bewusst zurueck auf einen aelteren Stand)
# Der Schutz gilt fuer jedes Tag gleich (auch 2.5, 2.5.0, testing-<commit>), ohne Sonderfaelle.
# Eine Verweigerung wird je Stand nur einmal geloggt: $DIR/.saga-autoupdate-blockiert merkt sich die verweigerte Image-ID.
# Die Datei verschwindet, sobald ein Update klappt oder kein Unterschied mehr besteht.
# Der Saga-Ordner kommt als 1. Argument; saga-testing-einrichten.sh ersetzt beim Installieren @SAGA_DIR@.
set -eu
DIR=${1:-'@SAGA_DIR@'}
case "$DIR" in ''|@*) echo "saga-autoupdate: Saga-Ordner fehlt (Platzhalter nicht ersetzt)" >&2; exit 1 ;; esac
cd "$DIR"
[ -f .env ] || { echo "saga-autoupdate: $DIR/.env fehlt" >&2; exit 1; }
envwert() { sed -n "s/^$1=//p" .env | tail -1; }
CH=$(envwert SAGA_VERSION); CH=${CH:-2}
PORT=$(envwert HOST_PORT); PORT=${PORT:-8080}
ZURUECK=$(envwert SAGA_ERLAUBE_ZURUECK)
IMG="ghcr.io/yggdrasil-sh/saga:$CH"
docker compose pull -q saga </dev/null >/dev/null 2>&1 || { logger -t saga-autoupdate "Pull von $IMG fehlgeschlagen"; exit 0; }
NEW=$(docker image inspect -f '{{.Id}}' "$IMG")
CID=$(docker compose ps -q saga </dev/null)
CUR=$( [ -n "$CID" ] && docker inspect -f '{{.Image}}' "$CID" || echo none)
BLOCK=".saga-autoupdate-blockiert"
if [ "$NEW" = "$CUR" ]; then rm -f "$BLOCK" 2>/dev/null || true; exit 0; fi

# Nach einer Verweigerung zeigt das lokale Tag auf das gerade gezogene aeltere Image: zurueck auf das laufende, damit ein
# spaeteres "docker compose up -d" nicht doch herunterstuft. Fehler nur loggen.
tag_zurueck() { docker tag "$CUR" "$IMG" >/dev/null 2>&1 || logger -t saga-autoupdate "Tag $IMG konnte nicht auf das laufende Image zurueckgesetzt werden"; }

# Commit-Zaehler eines Images (nur Ziffern, sonst leer)
seq_von() {
  s=$(docker image inspect -f '{{ index .Config.Labels "saga.commit-seq" }}' "$1" 2>/dev/null || true)
  case "$s" in ''|*[!0-9]*) echo "" ;; *) echo "$s" ;; esac
}
# Verweigern: nur loggen, wenn diese Image-ID neu ist (nach tag_zurueck zieht der naechste Lauf dasselbe alte Image wieder)
verweigern() {
  [ "$(cat "$BLOCK" 2>/dev/null || true)" = "$NEW" ] || { logger -t saga-autoupdate "$1" || true; echo "$NEW" > "$BLOCK" 2>/dev/null || true; }
  tag_zurueck; exit 0
}
if [ "$CUR" != none ] && [ "$ZURUECK" != 1 ]; then
  CURS=$(seq_von "$CUR")
  if [ -n "$CURS" ]; then
    NEWS=$(seq_von "$NEW")
    if [ -z "$NEWS" ]; then
      verweigern "bleibt auf dem laufenden Image: $IMG hat kein Label saga.commit-seq (alter CI-Lauf?), das laufende Image hat $CURS (Ausweg: SAGA_ERLAUBE_ZURUECK=1 in .env)"
    elif [ "$NEWS" -lt "$CURS" ]; then
      verweigern "bleibt auf dem laufenden Image: $IMG ist aelter (Commit-Zaehler $NEWS < $CURS), kein Downgrade (Ausweg: SAGA_ERLAUBE_ZURUECK=1 in .env)"
    fi
  fi
fi

# Merkdatei nur fuers Log: laesst sie sich nicht loeschen (Ordner schreibgeschuetzt), darf das das Update nicht aufhalten (set -e)
rm -f "$BLOCK" 2>/dev/null || true
OLDV=$( [ -n "$CID" ] && docker exec "$CID" cat /app/VERSION 2>/dev/null || echo "?")
docker compose up -d saga </dev/null >/dev/null 2>&1
ok=0; for i in $(seq 1 60); do curl -sf "http://127.0.0.1:$PORT/healthz" >/dev/null && { ok=1; break; }; sleep 2; done
NEWV=$(docker compose exec -T saga cat /app/VERSION </dev/null 2>/dev/null || echo "?")
if [ "$ok" = 1 ]; then logger -t saga-autoupdate "aktualisiert: $OLDV -> $NEWV ($IMG)"
else logger -p user.err -t saga-autoupdate "nach Update auf $NEWV nicht gesund - docker compose logs saga pruefen"; fi
docker image prune -f >/dev/null 2>&1 || true
