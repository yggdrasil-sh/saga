#!/bin/bash
# Echtes Home Assistant als Testgegenstueck (Bugs-DB 3051): Container mit der "demo"-Integration - mehrere media_player mit echten
# supported_features (Music/YouTube/Netflix-Demos, mit und ohne Lautstaerke, Weiter/Zurueck) und ein Universal-Player mit
# unique_id (assignable zu einem HA-Bereich). Fuer Reihen, die gegen ein echtes HA
# pruefen (tests/raumdisplay_medien_ha.py); laeuft als root auf der Testmaschine, nichts dauerhaft.
#   ha_test.sh start     Container starten (podman), Onboarding automatisch, Token erzeugen, warten bis die Demo-Player da sind
#   ha_test.sh stop      Container entfernen (Konfiguration und Token bleiben, "weg" loescht alles)
#   ha_test.sh weg       Container, Konfiguration und Token loeschen
#   ha_test.sh token     PFAD der Token-Datei ausgeben (nie den Token selbst)
#   ha_test.sh url       Adresse ausgeben (http://127.0.0.1:<port>)
#   ha_test.sh status    "laeuft" oder "aus"
# Netz: der Container nutzt das Netz des Aufrufers (--network host) und HA bindet NUR an 127.0.0.1 - im Netz-Namensraum einer Reihe
# (umgebung.sh lauf ...) also nur dort, sonst nur auf Loopback der Maschine. Nie an 0.0.0.0, kein Zugriff aus dem Heimnetz.
# Token: nur in $HA_TEST_TOKEN (0600, Standard /srv/saga-test/state/ha-test.token), nie ausgeben, nie ins Repo.
# Variablen: HA_TEST_PORT (Standard 18123), HA_TEST_NAME (Containername), HA_TEST_DIR (Konfiguration), HA_TEST_IMAGE.
set -u
PORT=${HA_TEST_PORT:-18123}
NAME=${HA_TEST_NAME:-saga-ha-test}
DIR=${HA_TEST_DIR:-/srv/saga-test/state/ha-test}
TOKEN=${HA_TEST_TOKEN:-/srv/saga-test/state/ha-test.token}
IMAGE=${HA_TEST_IMAGE:-ghcr.io/home-assistant/home-assistant:stable}
PY=${HA_TEST_PY:-/srv/saga-test/venv/bin/python}
URL=http://127.0.0.1:$PORT

konfig() {
  mkdir -p "$DIR"
  cat > "$DIR/configuration.yaml" <<EOF
homeassistant:
  name: Saga Test
  latitude: 52.0
  longitude: 13.0
  elevation: 0
  unit_system: metric
  time_zone: Europe/Berlin
  country: DE
http:
  server_host: 127.0.0.1
  server_port: $PORT
api:
websocket_api:
onboarding:
demo:
# Universal-Player mit unique_id: nur solche Entitaeten kann man einem Bereich (area) zuweisen - die Demo-Player haben keine
media_player:
  - platform: universal
    name: Universal
    unique_id: saga_test_universal
    children:
      - media_player.kitchen
logger:
  default: warning
EOF
}

lauft() { podman ps --format '{{.Names}}' 2>/dev/null | grep -qx "$NAME"; }

onboarding() {   # Benutzer anlegen, Token holen, langlebigen Zugriffstoken per WebSocket erzeugen -> Datei (0600)
  "$PY" - "$URL" "$TOKEN" <<'EOF'
import json, os, sys, urllib.parse, urllib.request, secrets
url, ziel = sys.argv[1], sys.argv[2]
cid = url + "/"
def post(pfad, daten, form=False):
    if form:
        b, h = urllib.parse.urlencode(daten).encode(), {"Content-Type": "application/x-www-form-urlencoded"}
    else:
        b, h = json.dumps(daten).encode(), {"Content-Type": "application/json"}
    with urllib.request.urlopen(urllib.request.Request(url + pfad, b, h), timeout=30) as r:
        return json.load(r)
pw = secrets.token_urlsafe(18)                     # Wegwerf-Passwort, nur dieser Lauf
code = post("/api/onboarding/users", {"client_id": cid, "name": "Saga Test", "username": "sagatest", "password": pw, "language": "de"})["auth_code"]
t = post("/auth/token", {"grant_type": "authorization_code", "code": code, "client_id": cid}, form=True)
from websockets.sync.client import connect
with connect(url.replace("http", "ws") + "/api/websocket") as ws:
    assert json.loads(ws.recv())["type"] == "auth_required"
    ws.send(json.dumps({"type": "auth", "access_token": t["access_token"]}))
    assert json.loads(ws.recv())["type"] == "auth_ok"
    ws.send(json.dumps({"id": 1, "type": "auth/long_lived_access_token", "client_name": "saga-test", "lifespan": 3}))
    r = json.loads(ws.recv())
    assert r.get("success"), "Token nicht erzeugt"
    llat = r["result"]
fd = os.open(ziel, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write(llat)
print("Token geschrieben (0600)")
EOF
}

bereit() {   # Demo-Player da? (Token aus der Datei, nie ausgegeben)
  "$PY" - "$URL" "$TOKEN" <<'EOF'
import json, sys, urllib.request
url, datei = sys.argv[1], sys.argv[2]
tok = open(datei).read().strip()
try:
    r = urllib.request.Request(url + "/api/states", headers={"Authorization": "Bearer " + tok})
    st = json.load(urllib.request.urlopen(r, timeout=10))
except Exception:
    sys.exit(1)
sys.exit(0 if sum(1 for s in st if s["entity_id"].startswith("media_player.")) >= 3 else 1)
EOF
}

cgroup() {   # "ip netns exec" mountet /sys neu (ohne cgroup2): podman meldet dann "Cgroups v1 not supported". Im privaten
  # Mount-Namensraum einer Reihe cgroup2 wieder einhaengen - auf der Maschine selbst ist es schon da (nichts zu tun)
  [ "$(stat -f -c %T /sys/fs/cgroup 2>/dev/null)" = cgroup2fs ] || mount -t cgroup2 none /sys/fs/cgroup 2>/dev/null
}

start() {
  cgroup
  lauft && { echo "laeuft schon ($URL)"; return 0; }
  podman image exists "$IMAGE" || { echo "FEHLT Image $IMAGE"; return 2; }
  podman rm -f "$NAME" >/dev/null 2>&1
  rm -rf "$DIR" "$TOKEN"                      # immer frisch: Onboarding laeuft nur einmal je Konfiguration
  konfig
  podman run -d --name "$NAME" --network host --security-opt label=disable -v "$DIR":/config -e TZ=Europe/Berlin \
    --pids-limit 512 --memory 1500m "$IMAGE" >/dev/null || { echo "Start fehlgeschlagen"; return 3; }
  for i in $(seq 1 90); do
    curl -s -o /dev/null --max-time 2 "$URL/api/onboarding" && break
    sleep 2
  done
  curl -s --max-time 5 "$URL/api/onboarding" | grep -q '"user"' || { echo "HA antwortet nicht ($URL)"; podman logs --tail 20 "$NAME"; return 4; }
  onboarding || { echo "Onboarding fehlgeschlagen"; return 5; }
  for i in $(seq 1 60); do bereit && { echo "HA bereit ($URL, Demo-Player da)"; return 0; }; sleep 2; done
  echo "Demo-Player fehlen"; return 6
}

case ${1:-} in
  start) start ;;
  stop) cgroup; podman rm -f "$NAME" >/dev/null 2>&1; echo "gestoppt" ;;
  weg) cgroup; podman rm -f "$NAME" >/dev/null 2>&1; rm -rf "$DIR" "$TOKEN"; echo "weg" ;;
  token) echo "$TOKEN" ;;
  url) echo "$URL" ;;
  status) lauft && echo laeuft || echo aus ;;
  *) sed -n 2,16p "$0"; exit 2 ;;
esac
