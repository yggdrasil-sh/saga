#!/bin/sh
# Saga auf einen Update-Kanal stellen und automatisch aktuell halten (wie die Testinstanz der Entwickler).
#
#   sudo sh saga-testing-einrichten.sh [Saga-Ordner] [Kanal]
#
#   Saga-Ordner  Ordner mit docker-compose.yml und .env (Standard: aktueller Ordner)
#   Kanal        2 = jeder neue Stand von main (bis 3.0 der eine Kanal: Testversionen 2.5.1-rc.N und Releases)
#                (Standard; testing / rc = derzeit gleich wie 2, aelterer Name - springen bei 3.0 mit)
#                2.5 = nur Releases 2.5.x  |  2.5.0 = genau dieses Release
#
# Was das Skript macht:
#   1. sichert .env (.env.vor-<Kanal>-<Zeit>) und setzt SAGA_VERSION=<Kanal>
#   2. legt eine Datenbank-Sicherung an (pg_dump, Ordner sicherung/ neben docker-compose.yml)
#   3. installiert /usr/local/sbin/saga-autoupdate und den systemd-Timer saga-autoupdate.timer
#      (alle 15 Minuten: neues Image ziehen, nur bei Aenderung neu starten, Gesundheit pruefen; wechselt nie auf ein
#      aelteres Image als das laufende - Quelle tools/saga-autoupdate.sh, gilt fuer alle Tags; bewusst zurueck: SAGA_ERLAUBE_ZURUECK=1 in .env)
#   4. fuehrt das erste Update sofort aus
#
# Festnageln:         sudo sh saga-testing-einrichten.sh <Saga-Ordner> 2.5
#   (Achtung: eine Datenbank, die schon auf einer neueren Version lief, startet nicht mit einer aelteren -
#    dafuer die Sicherung aus Schritt 2 einspielen.)
# Holen:               curl -fsSLO https://raw.githubusercontent.com/yggdrasil-sh/saga/main/tools/saga-testing-einrichten.sh
# Abschalten:          sudo systemctl disable --now saga-autoupdate.timer
# Protokoll:           journalctl -t saga-autoupdate
set -eu

DIR=${1:-$(pwd)}
CH=${2:-2}

die() { echo "FEHLER: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "bitte mit sudo bzw. als root ausfuehren"
command -v docker >/dev/null || die "docker nicht gefunden"
docker compose version >/dev/null 2>&1 || die "'docker compose' (v2) nicht gefunden"
command -v systemctl >/dev/null || die "systemd nicht gefunden"
DIR=$(cd "$DIR" && pwd) || die "Ordner $1 nicht gefunden"
[ -f "$DIR/.env" ] || die "$DIR/.env fehlt - ist das der Saga-Ordner?"
found=; for f in docker-compose.yml docker-compose.yaml compose.yml compose.yaml; do [ -f "$DIR/$f" ] && found=1; done
[ -n "$found" ] || die "keine docker-compose.yml in $DIR"
case "$CH" in *[!0-9A-Za-z.-]*|'') die "ungueltiger Kanal '$CH'" ;; esac
case "$CH" in testing|rc|testing-[0-9a-f]*|[0-9]*) ;; *) die "unbekannter Kanal '$CH' (2, 2.5, 2.5.0, testing-<commit> ...)" ;; esac
cd "$DIR"
docker compose config --services 2>/dev/null | grep -qx saga || die "kein Dienst 'saga' in der Compose-Datei"

STAMP=$(date +%Y%m%d-%H%M%S)
echo "== Saga-Ordner: $DIR  ->  Kanal: $CH"

# 1. .env sichern und Kanal setzen
cp -p .env ".env.vor-$CH-$STAMP"
if grep -q '^SAGA_VERSION=' .env; then
  sed -i "s/^SAGA_VERSION=.*/SAGA_VERSION=$CH/" .env
else
  printf '\nSAGA_VERSION=%s\n' "$CH" >> .env
fi
echo "   .env gesichert als .env.vor-$CH-$STAMP, SAGA_VERSION=$CH"

# 2. Datenbank sichern (Saga legt vor Schema-Aenderungen zusaetzlich selbst ein Backup an)
if docker compose config --services | grep -qx db && [ -n "$(docker compose ps -q db)" ]; then
  mkdir -p sicherung && chmod 700 sicherung
  F="sicherung/saga-db-$STAMP.dump"
  if docker compose exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$F"; then
    chmod 600 "$F"; echo "   Datenbank gesichert: $DIR/$F ($(du -h "$F" | cut -f1))"
  else
    rm -f "$F"; die "Datenbank-Sicherung fehlgeschlagen - nichts geaendert ausser .env (zurueck: cp .env.vor-$CH-$STAMP .env)"
  fi
else
  echo "   Hinweis: kein laufender Dienst 'db' gefunden - Datenbank bitte selbst sichern"
fi

# 3. Update-Skript und Timer
# Skript tools/saga-autoupdate.sh: neben diesem Skript, sonst von GitHub; @SAGA_DIR@ wird durch den Saga-Ordner ersetzt
case "$DIR" in *[\|\&\\\'\"]*) die "Sonderzeichen im Ordnernamen: $DIR" ;; esac
SRC=$(dirname "$0")/saga-autoupdate.sh
if [ -f "$SRC" ]; then cp "$SRC" /usr/local/sbin/saga-autoupdate.neu
else curl -fsSL https://raw.githubusercontent.com/yggdrasil-sh/saga/main/tools/saga-autoupdate.sh -o /usr/local/sbin/saga-autoupdate.neu \
  || die "tools/saga-autoupdate.sh nicht ladbar"; fi
grep -q '^DIR=\${1:-.@SAGA_DIR@.}' /usr/local/sbin/saga-autoupdate.neu || die "saga-autoupdate.sh unerwartet (Platzhalter fehlt)"
sed "s|@SAGA_DIR@|$DIR|" /usr/local/sbin/saga-autoupdate.neu > /usr/local/sbin/saga-autoupdate
rm -f /usr/local/sbin/saga-autoupdate.neu
chmod 755 /usr/local/sbin/saga-autoupdate

cat > /etc/systemd/system/saga-autoupdate.service <<'EOF'
[Unit]
Description=Saga: neues Image ziehen und bei Bedarf neu starten
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/saga-autoupdate
EOF

cat > /etc/systemd/system/saga-autoupdate.timer <<'EOF'
[Unit]
Description=Saga alle 15 Minuten auf neue Version pruefen

[Timer]
OnBootSec=5min
OnCalendar=*:0/15
RandomizedDelaySec=60
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now saga-autoupdate.timer >/dev/null 2>&1
echo "   Timer aktiv: saga-autoupdate.timer (alle 15 Minuten)"

# 4. erstes Update sofort
echo "== erstes Update (kann ein paar Minuten dauern) ..."
rm -f "$DIR/.saga-autoupdate-blockiert" 2>/dev/null || true   # sonst fehlt unten der Hinweis, wenn schon einmal verweigert
systemctl start saga-autoupdate.service || true
PORT=$(sed -n 's/^HOST_PORT=//p' .env | tail -1); PORT=${PORT:-8080}
V=$(curl -sf "http://127.0.0.1:$PORT/api/version" 2>/dev/null || true)
echo "   /api/version: ${V:-nicht erreichbar - journalctl -t saga-autoupdate und docker compose logs saga pruefen}"
if command -v journalctl >/dev/null 2>&1 && journalctl -t saga-autoupdate --since "-5min" 2>/dev/null | grep -q 'bleibt auf dem laufenden Image'; then
  echo "   Hinweis: der Downgrade-Schutz hat den Wechsel verweigert (neues Image ist aelter als das laufende) - Details:"
  echo "   journalctl -t saga-autoupdate; bewusst zurueck: SAGA_ERLAUBE_ZURUECK=1 in $DIR/.env"
fi
echo "== fertig. Protokoll: journalctl -t saga-autoupdate"
