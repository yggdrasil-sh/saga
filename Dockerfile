# Saga - Dashboard, Seiten, Aufgaben, Kalender, Lesezeichen (PostgreSQL)

# saga-media (2.4, media/): Go nur mit Standardbibliothek, statisch gelinkt. Auf der Build-Plattform fuer die
# Zielarchitektur uebersetzt (amd64/arm64 ohne Emulation).
# Tests stehen VOR "ARG TARGETOS TARGETARCH": so haengt der Schritt nicht von der Zielplattform ab und BuildKit fuehrt
# ihn bei --platform linux/amd64,linux/arm64 nur einmal aus (vorher je Zielplattform, gleichzeitig - Last in der CI).
FROM --platform=$BUILDPLATFORM golang:1.24-alpine AS media
ENV CGO_ENABLED=0 GOFLAGS=-trimpath
WORKDIR /src
COPY media/ ./
RUN go vet ./... && go test ./...
COPY VERSION /VERSION
ARG TARGETOS TARGETARCH
RUN GOOS=$TARGETOS GOARCH=$TARGETARCH go build -ldflags="-s -w -X main.version=$(cat /VERSION)" -o /out/saga-media .

# gjallarhorn (2.5, gjallarhorn/): eingebauter Knoten fuer grosse Gruppenanrufe, startet saga-media als zweiten Kindprozess
# (nur mit Feature-Flag calls.horn). Statisch (CGO aus), wie saga-media ohne Emulation fuer amd64/arm64 uebersetzt.
# Tests wie bei saga-media vor "ARG TARGETOS TARGETARCH" (nur einmal je Bau, nicht je Zielplattform).
FROM --platform=$BUILDPLATFORM golang:1.24-alpine AS horn
ENV CGO_ENABLED=0 GOFLAGS=-trimpath
WORKDIR /src
COPY gjallarhorn/go.mod gjallarhorn/go.sum ./
RUN go mod download
COPY gjallarhorn/ ./
# -short: zeitkritische Tests mit echten WebRTC-Verbindungen laufen nur im vollen Testlauf, nicht im Image-Build
RUN go vet ./... && go test -short ./internal/...
COPY VERSION /VERSION
ARG TARGETOS TARGETARCH
RUN GOOS=$TARGETOS GOARCH=$TARGETARCH go build -ldflags="-s -w -X main.version=$(cat /VERSION)" -o /out/gjallarhorn .

FROM python:3.13-slim

LABEL org.opencontainers.image.title="Saga" \
      org.opencontainers.image.description="Selbst gehostetes Dashboard mit Seiten, Datenbanken, Aufgaben, Kalender und Lesezeichen" \
      org.opencontainers.image.source="https://github.com/yggdrasil-sh/saga" \
      org.opencontainers.image.licenses="AGPL-3.0-only"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    STATE_DIR=/data \
    PORT=8080 \
    ADMIN_PORT=8081

WORKDIR /app

# pg_dump/pg_restore/psql fuer Backups (automatisch vor jedem Datenbank-Update, "python run.py backup") und
# "python run.py restore". Debian liefert Version 17; Postgres 16 als Server geht trotzdem (siehe db.restore).
# age: Verschluesselung der Backups auf WebDAV/Nextcloud (saga/backups.py, nur oeffentliche Schluessel).
# tini: kleiner Init-Prozess (PID 1) - reicht Signale weiter und raeumt verwaiste Prozesse ab.
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-client age tini \
 && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt \
 && useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin saga \
 && mkdir -p /data /certs \
 && chown 10001:10001 /data

# Piper (Bugs-DB 3261, optional): Ersatzstimme fuer Echo-Dots. Nur mit --build-arg SAGA_PIPER=1; ohne bleibt das Image unveraendert.
# Pakete mit festen Hashes nach /opt/piper/lib (nicht ins Haupt-site-packages), Stimme mit fester Revision und sha256 nach
# /opt/piper/stimmen. Eingeschaltet wird zur Laufzeit mit SAGA_PIPER_STIMME=de_DE-thorsten-medium (saga/server_piper.py).
# Lizenzen: piper-tts GPL-3.0-or-later (bringt espeak-ng mit), onnxruntime MIT, Stimme thorsten-medium: Datensatz CC0.
ARG SAGA_PIPER=0
COPY requirements-piper.txt .
COPY docker/piper_stimme.py /tmp/piper_stimme.py
RUN if [ "$SAGA_PIPER" = "1" ]; then \
      pip install --no-cache-dir --require-hashes --only-binary=:all: --no-deps --target /opt/piper/lib -r requirements-piper.txt \
      && python /tmp/piper_stimme.py /opt/piper/stimmen; \
    fi \
 && rm -f requirements-piper.txt /tmp/piper_stimme.py

COPY VERSION app.py admin.py auth.py db.py hkcal.py run.py version.py ./
COPY saga ./saga
COPY templates ./templates
COPY static ./static
COPY gallery ./gallery
# 2.5 (Gjallarhorn P6): oeffentlicher Release-Schluessel fuer das systemd-Deploy-Skript (saga/horn_ops.py release_pub)
COPY gjallarhorn/release.pub ./gjallarhorn/release.pub
COPY docker/entrypoint.sh /entrypoint.sh
COPY --from=media /out/saga-media /usr/local/bin/saga-media
COPY --from=horn /out/gjallarhorn /usr/local/bin/gjallarhorn

# Erst nach pip install setzen (Datei entsteht beim Start im Entrypoint).
ENV CA_FILE=/tmp/ca-bundle.pem \
    SSL_CERT_FILE=/tmp/ca-bundle.pem

USER 10001
# 8443: eingebauter Gjallarhorn-Knoten (HORN_PORT, TCP und optional UDP) - lauscht nur mit Feature-Flag calls.horn
# 443: "Ein Name, ein Port" (SAGA_TLS=1, TLS_LISTEN): HTTPS, TURN-TLS und ICE-TCP; UDP optional. Docker erlaubt Ports unter
# 1024 im Container ohne Sonderrechte (net.ipv4.ip_unprivileged_port_start=0, Standard seit 20.10)
EXPOSE 8080 8081 443/tcp 443/udp 8443/tcp 8443/udp
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','8080'), timeout=3)" || exit 1

# tini -> entrypoint.sh -> saga-media (PORT, Dateien; mit SAGA_TLS=1 auch TLS_LISTEN) -> python run.py (intern 127.0.0.1:MEDIA_INTERNAL_PORT, Standard 8079)
#                                        -> gjallarhorn node (HORN_PORT, nur mit Feature-Flag calls.horn; mit SAGA_TLS=1 immer, Sockets von saga-media)
ENTRYPOINT ["/usr/bin/tini", "--", "/bin/sh", "/entrypoint.sh"]
