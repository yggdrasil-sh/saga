# Saga – Anleitung

[English](en/GUIDE.md) · **Deutsch** · [Español](es/GUIA.md)

Diese Anleitung führt von der Installation bis zum Alltag: erst für die Person, die Saga betreibt (Admin),
dann für alle, die Saga benutzen.

**Inhalt**

1. [Voraussetzungen](#1-voraussetzungen)
2. [Installation](#2-installation)
3. [HTTPS mit Reverse Proxy](#3-https-mit-reverse-proxy)
4. [Der Admin-Bereich](#4-der-admin-bereich)
5. [Benutzer und Registrierung](#5-benutzer-und-registrierung)
6. [Gruppen und Dienste](#6-gruppen-und-dienste)
7. [LDAP / Active Directory](#7-ldap--active-directory)
8. [SSO mit OpenID Connect](#8-sso-mit-openid-connect)
9. [Saga benutzen](#9-saga-benutzen)
10. [Websuche (optional)](#10-websuche-optional)
11. [Sicherung, Wiederherstellung, Updates](#11-sicherung-wiederherstellung-updates)
12. [Fehlerbehebung](#12-fehlerbehebung)
13. [Alle Einstellungen der .env](#13-alle-einstellungen-der-env)

---

## 1. Voraussetzungen

- Ein Linux-Server (oder VM/LXC) mit **Docker** und **Docker Compose** (`docker compose version`)
- Etwa 512 MB RAM und ein paar GB Platz (je nach Bildern in den Seiten)
- Für den Zugriff von außen: ein Domainname und ein Reverse Proxy mit HTTPS (siehe Abschnitt 3)

Saga braucht **keinen** externen Anmeldedienst: lokale Konten funktionieren sofort. LDAP und SSO kannst du
jederzeit später im Admin-Bereich ergänzen.

## 2. Installation

```sh
git clone https://github.com/yggdrasil-sh/saga.git
cd saga
cp .env.example .env
```

Öffne die `.env` und setze mindestens diese drei Werte:

| Einstellung | Bedeutung | Beispiel |
|---|---|---|
| `BASE_URL` | Adresse, unter der Benutzer Saga aufrufen | `https://saga.example.org` |
| `SECRET_KEY` | Geheimer Schlüssel für Sitzungen und verschlüsselte Zugangsdaten | `openssl rand -hex 32` |
| `POSTGRES_PASSWORD` | Passwort der Datenbank (nur intern) | `openssl rand -hex 24` |

> ⚠️ **`SECRET_KEY` gut sichern und nicht ändern.** Mit ihm sind gespeicherte Kalender-, Immich-, LDAP- und
> SSO-Zugangsdaten verschlüsselt. Ein neuer Schlüssel macht sie unlesbar (die Benutzer müssen sie dann neu
> eintragen).

Optional: `ADMIN_USERNAME` und `ADMIN_PASSWORD` (mindestens 10 Zeichen) für das erste Admin-Konto.

Starten:

```sh
docker compose pull        # fertiges Image von GitHub (ghcr.io/yggdrasil-sh/saga)
docker compose up -d
docker compose ps          # db und saga sollten "healthy" sein
```

Lieber selbst bauen (z. B. mit eigenen Änderungen)? `docker compose up -d --build` baut das Image aus dem Quelltext.

Saga ist jetzt unter `http://<server>:8080` erreichbar.

**Erstes Admin-Konto:** Hast du kein `ADMIN_PASSWORD` gesetzt, erzeugt Saga beim ersten Start eines und
schreibt es ins Log und in die Datei `/data/admin-passwort.txt` im Container:

```sh
docker compose logs saga | grep Admin-Konto
```

Passwort vergessen oder ausgesperrt? Dieser Befehl setzt ein neues Zufallspasswort, entsperrt das Konto und
gibt ihm Admin-Rechte zurück:

```sh
docker compose exec saga python run.py admin-passwort          # Konto "admin"
docker compose exec saga python run.py admin-passwort anna     # anderes Konto
```

Hat das Konto einen zweiten Faktor (Passkey, Authenticator-App), entfernt dieser Notfall-Befehl ihn ebenfalls –
danach meldet man sich nur mit dem neuen Passwort an und richtet den zweiten Faktor neu ein. Verlangt die
Richtlinie „2FA verlangen“ einen Faktor, führt die nächste Anmeldung (auch im Admin-Bereich) direkt zur Einrichtung –
ausgesperrt wird man nicht. Weitere Notfall-Befehle:

```sh
docker compose exec saga python run.py 2fa-zuruecksetzen anna   # nur den zweiten Faktor entfernen (Passwort bleibt, auch LDAP)
docker compose exec saga python run.py 2fa-richtlinie           # Richtlinie „2FA verlangen“ anzeigen
docker compose exec saga python run.py 2fa-richtlinie none      # … ausschalten (none | admins | all)
```

![Anmeldeseite](screenshots/login.png)

## 3. HTTPS mit Reverse Proxy

Saga selbst spricht nur HTTP. Für den Betrieb gehört ein Reverse Proxy mit HTTPS davor. Wichtig:

- `BASE_URL` in der `.env` muss die **https-Adresse** sein, unter der Saga aufgerufen wird.
- `TRUSTED_PROXIES` = IP des Proxys, damit Saga die echte Adresse der Besucher sieht (für die Sperre nach
  Fehlversuchen). Läuft der Proxy auf demselben Server, reicht es, den Port nur lokal zu öffnen
  (`HOST_BIND=127.0.0.1`) und `TRUSTED_PROXIES=*` zu setzen.
- Aufrufe über andere Hostnamen leitet Saga auf `BASE_URL` um (`CANONICAL_REDIRECT=true`).

**Caddy** (holt das Zertifikat automatisch):

```
saga.example.org {
    request_body {
        max_size 12MB                      # größte Anfrage: Datei-Upload (ATTACH_MAX_MB + 2)
    }
    reverse_proxy 127.0.0.1:8080
}

# Fremde Hostnamen ablehnen: ohne diesen Block antwortet Caddy auf Anfragen mit anderem Host-Kopf
# (z. B. die IP-Adresse oder ein fremder Name) mit einer leeren Seite und Status 200
:80, :443 {
    abort
}
```

Prüfen: `curl -sk -o /dev/null -w '%{http_code}' -H 'Host: anders.example' https://saga.example.org/` muss
`000` (Verbindung geschlossen) liefern, nicht `200`.

**IPv6 und Docker:** Veröffentlicht Docker den Port (`HOST_BIND`/`HOST_PORT`) und hat das Docker-Netz nur IPv4 (der
Standard), nimmt der Userland-Proxy von Docker die IPv6-Verbindungen an und reicht sie mit der Adresse des
Docker-Gateways (z. B. `172.18.0.1`) weiter. Saga sieht dann für alle IPv6-Besucher dieselbe Adresse: Sie teilen sich
die Bremse nach Fehlversuchen und die Ratengrenzen, das Protokoll zeigt nicht die echte Adresse. Saga erkennt das und
zeigt im Admin-Bereich einen Hinweis („Anmeldungen kommen vom Docker-Gateway …“). Abhilfe, eine davon:
- **Reverse Proxy auf dem Host** (empfohlen, wie oben): Caddy/nginx lauscht direkt auf IPv4 und IPv6, Saga nur lokal
  (`HOST_BIND=127.0.0.1`), `TRUSTED_PROXIES=*` (wie oben; in Docker erscheint der Proxy als Gateway, nicht als 127.0.0.1) – der Proxy schickt die echte Adresse in `X-Forwarded-For`.
  Läuft der Proxy selbst als Container im selben Docker-Netz, gilt dasselbe Problem für ihn: dann `network_mode: host`
  für den Proxy oder IPv6 im Docker-Netz (nächster Punkt) und `TRUSTED_PROXIES` auf seine Adresse im Docker-Netz.
- **IPv6 im Docker-Netz:** in der `docker-compose.yml` unter `networks: default:` `enable_ipv6: true` und ein
  IPv6-Subnetz (`ipam: config: [{subnet: fd00:5a6a::/64}]`), dazu `"ip6tables": true` in `/etc/docker/daemon.json`
  (ab Docker 27 Standard). Dann leitet Docker IPv6 per NAT weiter und die Quelladresse bleibt erhalten.
- `"userland-proxy": false` in `/etc/docker/daemon.json` schaltet den Userland-Proxy ab. Ohne IPv6 im Docker-Netz
  ist Saga dann über IPv6 gar nicht mehr direkt erreichbar – nur sinnvoll zusammen mit einem der beiden Punkte oben.

**nginx:**

```nginx
server {
    listen 443 ssl http2;
    server_name saga.example.org;
    # ssl_certificate ... / ssl_certificate_key ...
    client_max_body_size 12m;              # größte Anfrage: Datei-Upload (ATTACH_MAX_MB + 2)
    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

**Live-Kanal (Benachrichtigungen, Anwesenheit, Live-Aktualisierung):** Saga schickt Neuigkeiten über eine offen
bleibende Verbindung (Server-Sent Events, `GET /api/events`) – über denselben Port wie alles andere, ohne WebSocket und
ohne zusätzlichen Port. Der Proxy darf diese Antwort nicht puffern und die Verbindung nicht nach kurzer Zeit schließen.
Saga hilft dabei selbst: Es sendet `X-Accel-Buffering: no` und `Cache-Control: no-cache` und alle 25 Sekunden eine
Heartbeat-Zeile, damit Leerlauf-Timeouts nicht greifen.

- **Caddy:** nichts zu tun – `reverse_proxy` gibt `text/event-stream` sofort weiter.
- **nginx:** funktioniert schon mit der Konfiguration oben (geprüft: kein Puffern, Verbindung bleibt auch über das
  Standard-`proxy_read_timeout` von 60 s hinaus offen). Empfohlen – und nötig, wenn davor noch ein puffernder Proxy
  sitzt – ist ein eigener Block im `server { … }`:

```nginx
    location /api/events {                 # Live-Kanal: nicht puffern, lange offen lassen
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 1h;
    }
```

- **Traefik:** funktioniert ohne Einstellungen. Keine `buffering`-Middleware auf den Router legen und keine
  Leerlauf-Timeouts unter 30 Sekunden setzen.
- **NetBird-Reverse-Proxy und andere:** geprüft sind Caddy 2, nginx 1.27 und Traefik 3.1. So prüfst du deinen Proxy:
  Zwei Konten in zwei Browsern anmelden, im einen eine Seite mit dem anderen teilen – die Glocke im anderen Browser muss
  sofort eine 1 zeigen. In den Entwicklerwerkzeugen (Netzwerk) steht `/api/events` dann als „eventsource“ dauerhaft offen.
  Puffert ein Proxy oder bricht er die Verbindung ab, schaltet Saga von selbst auf Abfrage alle 60 Sekunden um: Alles
  kommt an, nur später.

**Diktat (2.6):** Richtet der Admin unter KI-Assistent › „Diktat“ einen Whisper-kompatiblen Dienst ein, schicken Browser
und Apps kurze Aufnahmen (höchstens 60 s, 2 MB) an `POST /api/ai/transcribe` (Raumdisplays mit eingeschaltetem Rückfall an `POST /api/raum/v1/hoeren`). Saga behält sie nur im Speicher und
speichert sie nie – nginx dagegen puffert Anfragen über 8–16 KB ab Werk in `client_body_temp` auf der Platte. Für diese
Pfade das Puffern abschalten (eigener Block im `server { … }`):

```nginx
    location ~ ^/api/(ai/transcribe|raum/v1/hoeren)$ {   # Diktat, Raumdisplay: Aufnahme nicht auf die Platte puffern
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_request_buffering off;
        client_body_buffer_size 2100k;     # passt ganz in den Speicher, falls doch gepuffert wird
        client_max_body_size 3m;
    }
```

Caddy und Traefik puffern Anfragen nicht auf die Platte (keine `buffering`-Middleware auf den Router legen).

**Push ohne Verteiler (Android-App, 2.5):** Ist auf einem Android-Handy kein UnifiedPush-Verteiler (ntfy, NextPush …)
installiert, hält die Saga-App selbst eine Verbindung zu `GET /api/push/stream` (WebSocket, derselbe Port). Die App
schickt nur alle paar Minuten ein winziges Lebenszeichen – je seltener, desto besser für den Akku. Der Proxy muss
deshalb ruhende WebSocket-Verbindungen **mindestens 30 Minuten** offen lassen:

- **Caddy, Traefik:** nichts zu tun (WebSocket wird durchgereicht, keine Leerlauf-Grenze für laufende Verbindungen).
- **nginx:** eigener Block im `server { … }`:

```nginx
    location /api/push/stream {            # eigene Push-Verbindung der Android-App (WebSocket)
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 1h;
        proxy_send_timeout 1h;
    }
```

Ohne diesen Block trennt nginx ruhende Verbindungen nach 60 Sekunden; die App merkt das und schickt dann häufiger
Lebenszeichen (in den Push-Einstellungen der App steht dann ein Hinweis) – es funktioniert, kostet aber mehr Akku.
Abschalten lässt sich der Weg im Admin-Bereich unter Mitteilungen; die App zeigt dann wieder „Verteiler installieren“.

**Größe von Anfragen:** Saga lehnt zu große Anfragen selbst mit 413 ab – allgemein ab 2 MB (`REQUEST_MAX_MB`),
Datei-Uploads ab `ATTACH_MAX_MB` (+ etwas Formular-Rahmen), im Admin-Bereich ab 1 MB. Eine Grenze im Reverse
Proxy (wie oben, etwas über `ATTACH_MAX_MB`) ist trotzdem empfehlenswert: Dann kommen riesige Anfragen gar nicht
erst bis zu Saga. Erhöhst du `ATTACH_MAX_MB`, die Grenze im Proxy mit anheben.

### Anrufe über die Saga-Adresse (Tunnel)

Ab 2.5 telefonieren die **Apps** (iOS, Android) auch hinter einem Reverse Proxy, der TLS selbst beendet (Nginx Proxy
Manager, Caddy, Traefik, nginx), über den **eingebauten Gjallarhorn-Knoten**: unter der normalen Saga-Adresse, nur
Port 443, ohne geteilten Knoten und ohne weiteren Umbau am Proxy. Die App reicht ihre Medien (ICE-TCP, Inhalte
Ende-zu-Ende-verschlüsselt) je Leitung als WebSocket an `wss://saga.example.org/api/sfu/ws`; saga-media gibt ihn
unverändert an den Knoten weiter. Ab 2.6 ist Gjallarhorn ab Werk an (in 2.5 war es experimentell und aus) – der Tunnel
ist damit der Standardweg hinter einem solchen Proxy.

- **Pflicht: der Proxy reicht WebSocket durch.** Nginx Proxy Manager: beim Proxy-Host „Websockets Support“ einschalten –
  den braucht Gjallarhorn ohnehin (Messung `/probe`, Ereigniskanal). Caddy und Traefik: nichts zu tun. nginx: im
  `location /` zusätzlich `proxy_http_version 1.1;`, `proxy_set_header Upgrade $http_upgrade;` und
  `proxy_set_header Connection $http_connection;` (wie NPM). Fehlt das, antwortet der Knoten mit `426`; Admin → Anrufe
  zeigt dann „Proxy reicht WebSocket nicht durch“ (Knopf „Jetzt prüfen“), die Apps melden dasselbe.
- `BASE_URL` ist die https-Adresse mit DNS-Namen, Gjallarhorn ist an (Admin → Anrufe, ab 2.6 ab Werk). Ohne `HORN_NAME` und ohne
  Zertifikatsdateien für den Knoten läuft der eingebaute Knoten dann im **Tunnel-Betrieb**: kein eigener Port, kein
  eigenes Zertifikat, Admin → Anrufe zeigt „Anrufe über die Saga-Adresse (Tunnel)“ mit Zählern. Mit eigenem Namen für
  den Knoten bzw. in der Betriebsart „Ein Port“ bleibt alles wie bisher; der Tunnel ist dort zusätzlich der letzte Weg
  der Apps (z. B. hinter Firmen-Proxys, die TLS prüfen).
- `TRUSTED_PROXIES` auf den Proxy setzen: Die Grenze für Tunnel je Gerät zählt die echte Adresse aus
  `X-Forwarded-For`.
- **Optional:** wie bei „Ein Port“ kann UDP 443 dazukommen (`HORN_UDP_LISTEN=:443`, `"443:443/udp"` – NPM belegt nur
  TCP 443); der Knoten prüft das selbst. Nötig ist es nicht. Oder gleich die Betriebsart „Ein Port“ (TLS-Durchreiche
  statt TLS am Proxy, unten).
- **Browser** (Chrome/Edge, Firefox) telefonieren ebenfalls über die Saga-Adresse: Sie schicken ihre kodierten,
  Ende-zu-Ende-verschlüsselten Bild- und Tonrahmen über zwei WebSockets an dieselbe Adresse (`/api/sfu/ws`); Wiedergabe
  und Echo-Unterdrückung laufen wie gewohnt im Browser. Am Proxy ist dafür nichts weiter nötig. Das kostet im Browser
  etwas mehr Rechenzeit (gemessen etwa +50 % gegenüber TURN-TLS, auf Handys und älteren Rechnern spürbar) und beim Ton
  etwas Verzögerung; mit UDP 443 (optional, oben) nehmen Browser lieber UDP. Admin → Anrufe zeigt im Kasten „Anrufe über
  die Saga-Adresse“ die offenen Browser-WebSockets und die Beine je Weg. **Safari** (und jeder Browser auf iPhone/iPad)
  telefoniert **noch nicht über den Rahmen-Weg** – dort wie bisher direkt bzw. über einen Knoten mit UDP oder TURN-TLS;
  die Mac-App nutzt weiter ihren Tunnel.
- **Ältere Apps** (ohne Tunnel) und Browser ohne „Encoded Transform“ bekommen diesen Knoten nicht angeboten: Ihre Anrufe
  laufen im Mesh bzw. über einen gekoppelten Knoten. Tritt ein solches Gerät einem Anruf bei, der auf dem Tunnel-Knoten
  läuft, schaltet Saga den Anruf auf direkt (bis zur Mesh-Grenze von 4 mit Video bzw. 6 nur Ton).
- Die **Desktop-App (Mac)** telefoniert hinter dem Proxy wie die Apps: Sie öffnet für die Anrufseite denselben Tunnel
  wie die iOS-App.
- **Cloudflare (orangene Wolke):** reicht WebSocket durch, der Tunnel geht technisch. Dauerhafter Medienverkehr über
  Cloudflare kann aber gegen deren Nutzungsbedingungen verstoßen (vor allem im kostenlosen Tarif).

### Saga hinter Node64 (ipv64.net)

[Node64](https://node64.de) ist ein Homelab-Container von ipv64.net. Sein Reverse Proxy heißt **PROXY64**; dazu kommen
Health-Checks (Erreichbarkeits-Prüfungen), Ländersperre und Blocklisten. Lokal läuft Node64 **ohne ipv64-Konto**. Saga
steht dahinter wie hinter jedem anderen Proxy: Node64 beendet TLS (HTTPS), Saga spricht weiter nur HTTP auf Port 8080 –
Webseite, Apps, Live-Kanal und Anrufe (Tunnel, oben) laufen über **eine Domain und nur Port 443**.

1. **Proxy-Host anlegen** (PROXY64 → Proxy-Hosts): Domain `saga.example.org`, Ziel `http://<Saga-Host>:8080`
   (bzw. der Name des Saga-Containers, wenn beide im selben Docker-Netz hängen), **WebSockets an** (bei neuen Hosts
   ab Werk an), Zertifikat nach Wahl (Let's Encrypt, eigenes, für Tests selbst signiert). Ohne WebSockets
   laden Seiten zwar, Anrufe aber nicht: Der Knoten antwortet dann `426`, Admin → Anrufe zeigt „Proxy reicht WebSocket
   nicht durch“ (der Hinweis nennt beide Schalter: „Websockets Support“ für Nginx Proxy Manager, „WebSockets“ für
   Node64).
2. **`.env`:** `BASE_URL=https://saga.example.org` und `TRUSTED_PROXIES` = Adresse, von der Node64 bei Saga ankommt
   (Container im selben Docker-Netz: dessen Adresse oder das ganze Docker-Netz, z. B. `172.18.0.0/16`; Node64 im
   Host-Netz: `TRUSTED_PROXIES=*` wie oben), dazu `HOST_BIND=127.0.0.1` – sonst erreicht man Port 8080 an Node64 vorbei
   (ohne TLS, und über IPv6 mit der Adresse des Docker-Gateways, der Saga dann vertraut). Node64 schickt die echte
   Besucher-Adresse in `X-Forwarded-For` und verwirft gefälschte Köpfe von außen. Ohne den Eintrag teilen sich alle
   Besucher eine Adresse (Sperre nach Fehlversuchen gilt dann für alle); Admin zeigt dafür einen Hinweis. Für
   IPv6-Besucher gilt außerdem „IPv6 und Docker“ oben: Node64 dann im Host-Netz (`network_mode: host`) oder mit IPv6 im
   Docker-Netz betreiben.
3. **Health-Check** (optional, Modul Healthchecks): Typ HTTP auf `http://<Saga-Host>:8080/healthz` – Antwort `ok` mit
   Status 200. Der Knopf „Healthcheck für dieses Ziel anlegen“ am Proxy-Host prüft nur `/` (Umleitung zur Anmeldung);
   `/healthz` ist genauer.
4. **Tipp Schutz:** Unter PROXY64 → Sicherheit die „ipv64-Blocklisten“ einschalten und am Proxy-Host die „Ländersperre“
   auf „nur diese Länder zulassen“ stellen (z. B. Deutschland oder „Europäische Union (27 Länder)“), wenn Saga nur von
   dort genutzt wird. Föderierte Saga-Server und Handys im Ausland müssen dann zugelassen sein.

Nicht freigeben: den Admin-Bereich (Port 8081) – nie als Proxy-Host, weiter nur per SSH-Tunnel (Abschnitt 4). Puffern,
Zeitlimits und Upload-Grenze kann man so lassen (geprüft mit Node64 1.7.13 unter Podman: Live-Kanal ohne Verzögerung,
auch nach Minuten Ruhe; Push-Verbindung der Android-App nach 31 Minuten Ruhe noch offen; Upload 9 MB; Anruf über den
Tunnel; nicht geprüft: Docker statt Podman, Let's Encrypt, Ländersperre und Blocklisten, `node64.proxy.network`). Node64
kann den Proxy-Host auch selbst aus Docker-Labels (Zusatzangaben am Container) anlegen: Vorlage in der
`docker-compose.yml` beim Dienst `saga`; WebSockets sind bei solchen Hosts ebenfalls an (geprüft mit 1.7.13). Entfernst
du den Container später, bleibt der Host in Node64 stehen und lässt sich erst löschen, wenn „Docker-Labels auswerten“
(PROXY64 → Docker) ausgeschaltet ist (beobachtet mit 1.7.13).

Saga steht hinter CGNAT/DS-Lite (keine eigene öffentliche IPv4)? **CDN64** von ipv64.net macht Node64 ohne
Portfreigabe erreichbar – das braucht ein ipv64-Konto und ist mit Saga nicht getestet. Mehr Leistung für große
Gruppenanrufe bringt ein gekoppelter Knoten, siehe [Grenzen und Messwerte](#grenzen-und-messwerte-gjallarhorn).

### Ein Name, ein Port (443)

Ab 2.5 kann Saga HTTPS **selbst** annehmen und den Port mit dem eingebauten Gjallarhorn-Knoten teilen: Webseite,
Apps, Föderation und Anrufe (TURN über TLS, ICE-TCP) laufen dann über **einen Namen** (den aus `BASE_URL`) und
**einen Port** (443/TCP). Ein eigener Name für den Knoten (`horn-0…`) und ein zweiter Port entfallen; Web und Apps
brauchen nichts Neues. Im Container liest saga-media nur den Anfang jeder Verbindung: Browser und Apps (ALPN
`http/1.1`) bedient Saga, TURN-TLS, TLS-ALPN-01 und rohes ICE-TCP bekommt der Knoten samt Socket (er sieht die echte
Gegenstelle, seine TCP-Maßnahmen wirken wie auf eigenen Verbindungen). HTTP/2 ist in dieser Stufe aus.

**Zertifikat** für den Namen aus `BASE_URL`:

- **Mit Cloudflare-Token** (Admin → Anrufe → DNS): Der eingebaute Knoten holt es per **DNS-01** – das geht auch,
  solange Port 443 noch gar nicht bei Saga ankommt. Erneuerung 30 Tage vor Ablauf.
- **Ohne Token:** per **TLS-ALPN-01** – klappt nur, wenn `<Name>:443` bei Saga ankommt (hinter einem Proxy darf der
  die Prüfung nicht selbst beantworten).
- **Eigene Dateien** (z. B. certbot mit einem anderen DNS-Anbieter): `SAGA_TLS_CERT`/`SAGA_TLS_KEY`. Saga lädt sie ohne
  Neustart neu (`SAGA_TLS_RELOAD_S`, Standard 30 s).

Saga beantwortet HTTPS auf diesem Port **erst mit gültigem Zertifikat** für den Namen (Saga sendet HSTS: ein Browser,
der Saga kennt, ließe ein falsches Zertifikat nicht einmal wegklicken). Admin → Anrufe zeigt im Kasten **„Betriebsart:
Ein Port“** das Zertifikat (gültig bis …, Weg), den PROXY-Kopf und den Knoten.

**(a) Ohne Proxy** – Saga steht direkt im Internet:

```
# .env
BASE_URL=https://saga.example.org
SAGA_TLS=1                  # TLS_LISTEN=:443 ist der Standard
```
```yaml
# docker-compose.yml, Dienst saga -> ports
      - "443:443/tcp"
      - "443:443/udp"       # optional: UDP für schnellere Anrufe (dieselbe Nummer)
```

Docker erlaubt Ports unter 1024 im Container ohne Sonderrechte (seit 20.10). Geht das bei dir nicht: `TLS_LISTEN=:8443`
und `"443:8443/tcp"` – die Kandidaten nennen trotzdem den Port aus `BASE_URL`, UDP fällt dann weg.

**(b) Hinter einem Proxy mit TLS-Durchreiche + PROXY-Protokoll.** Der Proxy reicht Verbindungen für den Namen **ohne
TLS zu beenden** an Saga weiter (L4, SNI) und schickt vorneweg den **PROXY-Kopf** (v2, nginx: v1) mit der Adresse des
Besuchers. Ohne Kopf sähe Saga alle mit der Adresse des Proxys (Fehlversuch-Bremse, Grenzen je Adresse) – deshalb
weist Saga mit `TLS_PROXY_PROTOCOL=1` jede Verbindung **ohne** Kopf ab. Umgekehrt glaubt Saga dem Kopf jeder
Gegenstelle: Wer den Port direkt erreicht, kann darin jede Adresse angeben. Den Port deshalb **nur für den Proxy**
erreichbar machen (an die Tunnel-Adresse binden bzw. per Firewall).

```
# .env
BASE_URL=https://saga.example.org
SAGA_TLS=1
TLS_PROXY_PROTOCOL=1
HORN_UDP=0                  # UDP kommt durch die Durchreiche nicht
```
```yaml
# docker-compose.yml: nur für den Proxy veröffentlichen, z. B. an die Tunnel-Adresse gebunden
      - "100.64.0.10:8443:443/tcp"
```

- **NetBird (ab 0.67):** statt des HTTP-Dienstes einen **L4-Dienst vom Typ TLS** für `saga.example.org` → Saga-Host
  Port 8443 anlegen, Option **PROXY Protocol** an (`"options": {"proxy_protocol": true}`). Steht davor ein
  Traefik auf dem VPS (`HostSNI(*)` → NetBird-Proxy), kommt die echte Adresse des Besuchers nur an, wenn auch Traefik
  dem NetBird-Proxy einen PROXY-Kopf v2 schickt und der ihn annimmt (`NB_PROXY_PROXY_PROTOCOL=true`,
  `NB_PROXY_TRUSTED_PROXIES` = Netz von Traefik) – sonst steht im Kopf die Adresse von Traefik.
- **Traefik** (dynamische Konfiguration):
  ```yaml
  tcp:
    routers:
      saga:
        entryPoints: [websecure]
        rule: "HostSNI(`saga.example.org`)"
        service: saga
        tls:
          passthrough: true
    services:
      saga:
        loadBalancer:
          servers:
            - address: "10.0.0.5:8443"
          serversTransport: pp
    serversTransports:
      pp:
        proxyProtocol:
          version: 2
  ```
  (Traefik vor 3.5.2: statt `serversTransport` unter `loadBalancer` direkt `proxyProtocol: {version: 2}`.)
- **nginx** (`stream`, nicht `http`):
  ```nginx
  stream {
      map $ssl_preread_server_name $saga_up { saga.example.org 10.0.0.5:8443; default 127.0.0.1:9; }
      server {
          listen 443;
          ssl_preread on;
          proxy_pass $saga_up;
          proxy_protocol on;      # nginx schickt v1 – Saga nimmt v1 und v2
      }
  }
  ```
- **Caddy:** nur mit dem Modul caddy-l4 (`tls` mit `sni`, Handler `proxy_protocol` + `proxy`); das normale Caddy beendet
  TLS selbst → (c).
- **HAProxy:** `mode tcp`, `tcp-request inspect-delay 5s`, `use_backend saga if { req.ssl_sni -i saga.example.org }`,
  im Backend `server saga 10.0.0.5:8443 send-proxy-v2`.

Auf dem Rechner mit dem Proxy außerdem `net.ipv4.tcp_notsent_lowat = 16384` setzen (`gjallarhorn/NODE.md`, „Hinter
einer TLS-Durchreiche“). Rohes ICE-TCP kommt durch eine Durchreiche nicht – der Knoten bietet es dann nicht an, Geräte
nehmen gleich TLS (keine Wartezeit).

**(c) Proxy beendet TLS selbst** (HTTP-Dienst, Caddy/Traefik/nginx als HTTP-Proxy, Cloudflare mit orangener Wolke):
Hier passt „Ein Port“ nicht. `SAGA_TLS` aus lassen, der Proxy spricht wie bisher Port 8080 an. Der eingebaute Knoten
taugt dann nur intern; für große Gruppenanrufe kommt mit **Erweitern** ein Knoten mit eigenem Namen dazu (oder der
eingebaute mit eigenem Namen, siehe unten „Eingebauter Knoten hinter einem L4-Proxy“).

**Umstieg ohne Ausfall** (von einem HTTP-Proxy auf 8080):

1. Saga aktualisieren, in der `.env` `SAGA_TLS=1` (und ggf. `TLS_PROXY_PROTOCOL=1`) setzen, den Port in der
   `docker-compose.yml` ergänzen, neu starten. Alte `HORN_NAME`/`HORN_PUBLIC_URL` für den eingebauten Knoten werden in
   dieser Betriebsart ignoriert und können raus.
2. Zertifikat abwarten, **solange der alte Weg noch läuft**: mit Cloudflare-Token per DNS-01. Admin → Anrufe muss
   „Gültig bis …“ zeigen.
3. Proxy umstellen (HTTP-Dienst aus, TLS-Durchreiche mit PROXY-Kopf an bzw. Portfreigabe 443).
4. Prüfen: Anmelden, Admin → Anrufe „PROXY-Kopf: Erkannt“, „Übernimmt TURN über TLS ✓“, Gruppenanruf. Hinter einem
   Proxy außerdem `https://<Name>/api/horn/whoami` von einem Gerät außerhalb (z. B. Handy im Mobilnetz) öffnen: Dort
   muss dessen Adresse stehen, nicht die des Proxys.
5. **Rückweg:** Proxy wieder als HTTP-Dienst auf Port 8080 stellen – Saga braucht nichts, `BASE_URL` bleibt gleich.

Port 8080 bleibt in jeder Betriebsart (Healthcheck des Images, Rückweg), der Admin-Bereich (8081) läuft nie über den
TLS-Eingang. Beide nicht nach außen öffnen.

### Medienpfad (saga-media)

Ab 2.4 steckt im Container ein kleiner Zusatzdienst **saga-media** (Go, nur Standardbibliothek, Quelltext in `media/`).
Er lauscht auf dem bisherigen Port 8080 und leitet alles an Saga weiter – mit einer Ausnahme: Chat-Anhänge
(`GET /api/chat/files/…`) liefert er selbst direkt von der Platte, mit Teilbereichen (Range), `sendfile` und Zeitlimits.
So laufen keine Dateibytes mehr durch Python, und viele gleichzeitige Downloads bremsen den Server nicht. Wer was sehen
darf, entscheidet weiterhin Saga: saga-media fragt je Datei und Sitzung einmal nach und merkt sich die Antwort höchstens
60 Sekunden. Wird jemand aus einem Chat entfernt oder eine Nachricht gelöscht, wirkt das also spätestens nach einer Minute
(eine gelöschte Datei sofort). Auch die Teile großer Video-Uploads (Abschnitt 9, „Videos“) schreibt saga-media direkt
auf die Platte; Python legt nur die Metadaten an.

- **Nichts einzurichten:** kein neuer Port, keine Änderung am Reverse Proxy, `TRUSTED_PROXIES` gilt wie bisher.
  Saga selbst lauscht im Container nur noch intern auf `127.0.0.1:8079` (`MEDIA_INTERNAL_PORT`).
- **Abschalten:** `SAGA_MEDIA=off` in der `.env` – dann läuft Saga wie bis 2.3 direkt auf Port 8080.
- Der Admin-Bereich zeigt auf der Übersicht unter „Medien“, wie Chat-Anhänge ausgeliefert werden.
- **Grenzen (meist nichts zu ändern):** Je Client-Adresse höchstens `MEDIA_MAX_CONNS_IP` (Standard 256) offene
  Verbindungen – IPv6 zählt je /64-Netz, vertraute Proxys aus `TRUSTED_PROXIES` sind ausgenommen. Ist die Grenze
  erreicht, schließt saga-media zuerst die am längsten ruhende Verbindung dieser Adresse, statt neue warten zu lassen;
  so kann niemand mit ruhenden Verbindungen andere aussperren. Verbindungen ohne bestätigte Anmeldung enden nach
  `MEDIA_IDLE_UNAUTH` (10 s) Leerlauf, stockende Up- und Downloads nach `MEDIA_STALL_TIMEOUT` (60 s), Kopfzeilen
  müssen nach 15 s da sein. Dazu kommen Obergrenzen für alle Verbindungen und gleichzeitige Downloads
  (`MEDIA_MAX_CONNS`, `MEDIA_MAX_STREAMS`, `MEDIA_MAX_STREAMS_IP`). Wichtig: Läuft ein Reverse Proxy davor, muss er in
  `TRUSTED_PROXIES` stehen – sonst zählen alle Besucher als eine Adresse. Alle Werte in Abschnitt 13.

**Ohne Container** (Saga direkt mit `python run.py`): Entweder saga-media selbst bauen und davor starten
(`cd media && CGO_ENABLED=0 go build -o saga-media .`, dann `saga-media -- python run.py` mit denselben Umgebungsvariablen),
oder den Reverse Proxy die Dateien ausliefern lassen (`MEDIA_ACCEL`). Saga antwortet dann nach der Rechteprüfung nur mit
einem Kopf `X-Accel-Redirect`, den Inhalt holt der Proxy von der Platte. Der Proxy braucht dazu Lesezugriff auf
`STATE_DIR/chat` (im Beispiel `/var/lib/saga/chat`).

`MEDIA_ACCEL=nginx` – im `server { … }` zusätzlich:

```nginx
    location /_saga_media/ {               # Chat-Anhänge: nur intern erreichbar, direkt von der Platte
        internal;
        alias /var/lib/saga/chat/;         # STATE_DIR/chat
        types { }
        default_type application/octet-stream;
        add_header X-Content-Type-Options nosniff always;
        add_header Content-Security-Policy "sandbox; default-src 'none'" always;
    }
```

`MEDIA_ACCEL=caddy` – im `reverse_proxy`-Block:

```
saga.example.org {
    reverse_proxy 127.0.0.1:8080 {
        @accel header X-Accel-Redirect *
        handle_response @accel {
            root * /var/lib/saga/chat         # STATE_DIR/chat
            rewrite * {rp.header.X-Accel-Redirect}
            copy_response_headers {
                include Cache-Control Content-Disposition
            }
            header Content-Type application/octet-stream
            header X-Content-Type-Options nosniff
            header Content-Security-Policy "sandbox; default-src 'none'"
            file_server
        }
    }
}
```

Beide Beispiele sind mit nginx 1.24 und Caddy 2.8 geprüft (`tests/medienpfad.py`). Ohne saga-media und ohne
`MEDIA_ACCEL` liefert Saga die Dateien wie bisher selbst aus, aber höchstens `MEDIA_PY_STREAMS` (Standard 4) gleichzeitig;
weitere warten kurz. Der Admin-Bereich weist dann darauf hin.

## 4. Der Admin-Bereich

Der Admin-Bereich läuft auf einem **eigenen Port (8081)** mit eigener Anmeldung. Er ist standardmäßig nur auf
dem Server selbst erreichbar (`ADMIN_BIND=127.0.0.1`). Von deinem Rechner aus kommst du per SSH-Tunnel hin:

```sh
ssh -L 8081:127.0.0.1:8081 benutzer@server
# dann im Browser: http://localhost:8081
```

Für Zugriff aus dem Heimnetz kannst du `ADMIN_BIND` auf die LAN-IP des Servers setzen. **Stell den
Admin-Port nicht ins Internet.**

Anmelden können sich alle Konten mit Admin-Rechten – lokal oder per LDAP, auch wenn auf der normalen
Anmeldeseite lokale Konten abgeschaltet sind.

![Admin-Übersicht](screenshots/admin-uebersicht.png)

Unter **Allgemein** stellst du ein:

| Einstellung | Wirkung |
|---|---|
| Titel | Name oben im Dashboard und auf der Anmeldeseite |
| Registrierung erlauben | Jeder, der die Seite erreicht, kann sich ein Konto anlegen |
| Anmeldung mit lokalen Konten | Aus = auf der Anmeldeseite nur LDAP/SSO |
| Standardgruppen | Bekommt jedes neue Konto (z. B. `s_wiki` für einen Dienst, den alle sehen sollen) |
| Gruppen-Kennung | Vorsilbe der Zugangsgruppen für Dienste, Standard `s_` (siehe Abschnitt 6) |
| Interne Adressen | Ob Benutzer Kalender/Immich im Heimnetz verbinden dürfen (siehe Abschnitt 9) |
| Standardsprache | Sprache für Anmeldeseite, Admin-Bereich und alle Konten mit „Automatisch“; Vorgabe: Automatisch (Browser) |
| Wetter-Widget anbieten | Widget „Wetter“ in Seiten; Daten holt der Saga-Server bei [Open-Meteo](https://open-meteo.com) (CC BY 4.0, frei nur für **nicht-kommerzielle** Nutzung bis 10 000 Abrufe am Tag). Browser und Apps fragen nie direkt. Optional eigene Open-Meteo-Instanz (interne Adresse nur über „Freigegebene interne Hosts“) oder API-Schlüssel für kommerzielle Zugänge. Vorgabe: aus |

![Admin: Allgemein](screenshots/admin-allgemein.png)

Unter **Titelbilder** pflegst du die **Titelbild-Galerie** (2.5): Aus ihr wählen alle ein Titelbild (Titelbild →
„Galerie …“ oder „Zufällig“), und neue Seiten bekommen daraus ein zufälliges Bild (abschaltbar je Konto unter
Einstellungen → Seiten). Mitgeliefert sind 122 Bilder in 12 Gruppen: 22 gemeinfreie Gemälde und Holzschnitte aus der
Open-Access-Sammlung des Metropolitan Museum of Art (CC0) und 100 KI-generierte Bilder der Saga-Elfe. Du kannst

- **Bilder hochladen** (mehrere auf einmal, je bis 20 MB; JPEG, PNG, WebP, HEIC) mit Titel, Urheber, Nachweis, Link,
  Gruppe und empfohlener Position. Saga prüft das Bild am Inhalt, verkleinert es auf 1600 Pixel Breite und entfernt
  Metadaten (EXIF, GPS). Gespeichert wird unter `STATE_DIR/covers` (gehört zur verschlüsselten Sicherung).
- **Titel, Gruppe und Position ändern**, auch bei mitgelieferten Bildern.
- **Ausblenden/Einblenden** (mitgelieferte und eigene) und **Entfernen** (nur eigene). Ausgeblendete und entfernte Bilder
  verschwinden aus Auswahl und Zufall; Seiten, die sie schon nutzen, zeigen sie weiter – ein entferntes Bild wird erst
  gelöscht, wenn keine Seite es mehr nutzt (die Rückfrage nennt die Zahl). Sind alle Bilder ausgeblendet, bekommen neue
  Seiten kein Titelbild.

Unter **Netz** (2.5) siehst du eine Karte aller Verbindungen dieses Servers – live und animiert:

- **Dieser Server** in der Mitte, rechts die **verbundenen Saga-Server** (Föderation) mit Zustand, Version, Latenz,
  letztem Kontakt, letztem Fehler und gemeinsamen Fähigkeiten. Die Kantenfarbe zeigt den Zustand: grün in Ordnung,
  gelb langsam (ab 800 ms oder über eine Stunde ohne Kontakt), rot Fehler, gestrichelt aus bzw. ausstehend.
- Oben die **Gjallarhorn-Knoten** (eigene, geteilte und von Partnern freigegebene) mit Version, TCP/UDP, IPv4/IPv6,
  Latenz und Teilnehmerzahl.
- Links die **Clients**, die gerade verbunden sind (Live-Kanal, Push-Verbindung der Android-App, Anruf-Teilnehmer),
  zusammengefasst je Betriebssystem bzw. App – z. B. „iOS-App“, „Android-App“, „Browser · Windows“. Es gibt nur
  Anzahlen: keine Namen, Konten oder IP-Adressen. Saga merkt sich dafür nur die Grobklasse aus dem User-Agent.
- **Laufende Anrufe** wandern als Lichtpunkte vom Client über den Server und den Knoten bis zum Partner-Server;
  Nachrichten der Föderation blitzen kurz an der Kante auf.

Überfahren oder Antippen zeigt Details, mit der Tastatur wählen die Pfeiltasten Knoten aus. Alle Angaben stehen
zusätzlich in Tabellen unter der Karte (für Screenreader und ohne JavaScript). Bei „Bewegung reduzieren“
(prefers-reduced-motion) gibt es keine Animation, nur die Zustände; im Hintergrund-Tab pausiert die Karte.
Messungen (Latenz zu Partnern und Knoten, UDP) macht Saga nie je Seitenaufruf, sondern höchstens einmal pro Minute im
Hintergrund und nur, solange die Seite offen ist (`SAGA_NET_PROBE`, Sekunden, Standard 60).

## 5. Benutzer und Registrierung

Unter **Benutzer** legst du Konten an, setzt Passwörter, vergibst Gruppen und Admin-Rechte.

- **Lokale Konten** haben ein Passwort in Saga (mindestens 10 Zeichen, gespeichert als scrypt-Hash).
- **LDAP- und SSO-Konten** entstehen normalerweise automatisch bei der ersten Anmeldung. Ist „automatisch
  anlegen“ aus, legst du sie hier vorab mit der Kontoart LDAP bzw. SSO an.
- **Sperren** beendet sofort alle Sitzungen, App-Anmeldungen und App-Schlüssel des Kontos.
- **Überall abmelden** hilft bei einem verlorenen Gerät.
- **Sperre aufheben** (ab 2.4): Falsche Passwörter bremst Saga nur für die Adresse, von der sie kommen. Erst bei sehr
  vielen Fehlversuchen von vielen Adressen sperrt Saga die Passwort-Anmeldung eines Kontos für eine Stunde – dann steht
  „Anmeldung gesperrt“ auf der Übersicht, in der Benutzerliste und beim Konto, und du hebst die Sperre dort auf
  (**Passwort setzen** hebt sie ebenfalls auf). Einzelheiten in Abschnitt 12, „Zu viele Fehlversuche“.
- **2FA zurücksetzen** (Karte „Zweiter Faktor“): entfernt Passkeys, Authenticator-App und Wiederherstellungscodes
  eines Kontos – nur, wenn die Person alles verloren hat und du sicher bist, dass sie es ist. Wer wann
  zurückgesetzt hat, steht im Log und auf der Benutzerseite.
- **2FA verlangen** (Allgemein → „Zweiter Faktor“): niemanden (Standard), nur Admins oder alle lokalen und
  LDAP-Konten. Wer betroffen ist und noch keinen zweiten Faktor hat, wird nach der Anmeldung zur Einrichtung
  geführt – ausgesperrt wird niemand, angemeldete Apps und Sitzungen bleiben angemeldet. Das gilt auch hier im
  **Admin-Bereich**: Ein Admin ohne Faktor richtet nach dem Passwort eine Authenticator-App ein (QR-Code, dann Code)
  und ist danach angemeldet; schon offene Admin-Sitzungen bleiben. Bei „alle“ brauchen auch **neue
  App-Anmeldungen** (Anmeldefenster der App, QR-Kopplung) einen Faktor. Details in Abschnitt 9
  „Passkeys und Zwei-Faktor-Anmeldung“, Notfall-Befehle in Abschnitt 2.
- **Löschen** entfernt das Konto **mit allen Daten** (Seiten, Aufgaben, Dateien, Lesezeichen, Verbindungen).
  Externe Konten lieber sperren: Bei der nächsten Anmeldung würde sonst ein neues, leeres Konto entstehen.

Inhalte der Benutzer sind privat – auch Admins sehen nur Anzahlen, nicht die Seiten selbst.

![Admin: Benutzer bearbeiten](screenshots/admin-benutzer-detail.png)

**Selbst-Registrierung:** Unter Allgemein „Registrierung erlauben“ einschalten. Auf der Anmeldeseite erscheint
dann „Jetzt registrieren“. Neue Konten bekommen die Standardgruppen. Ist LDAP aktiv, kann sich niemand einen
Namen registrieren, den es im Verzeichnis schon gibt.

## 6. Gruppen und Dienste

**Dienste** sind die Kacheln auf dem Dashboard (Nextcloud, Jellyfin, Home Assistant …). Wer welchen Dienst
sieht, steuern Gruppen:

> Ein Dienst mit dem Kurznamen **`nextcloud`** ist für alle Mitglieder der Gruppe **`s_nextcloud`** sichtbar
> (Gruppen-Kennung `s_` + Kurzname).

Das funktioniert mit **lokalen Gruppen** genauso wie mit Gruppen aus **LDAP/AD** oder dem **SSO-Anbieter** –
lege dort einfach eine Gruppe `s_nextcloud` an. Beim Anlegen eines Dienstes erstellt Saga die passende lokale
Gruppe automatisch.

Zusätzlich kannst du pro Dienst angeben:

- **Weitere Gruppen**, z. B. `familie` oder `admins`
- **Für alle angemeldeten Benutzer**
- **Symbol** – der Name aus [selfh.st/icons](https://selfh.st/icons), z. B. `jellyfin`, `home-assistant`
- **Kategorie** und **Reihenfolge**
- **Erreichbarkeit prüfen** – Saga ruft die Adresse jede Minute ab und zeigt einen Status-Punkt

![Admin: Dienste](screenshots/admin-dienste.png)

**Dienste aus LDAP (FreeIPA-Stil):** Unter LDAP kannst du „Dienste aus Gruppenbeschreibungen übernehmen“
einschalten. Dann wird jede Gruppe mit der Kennung, deren Beschreibung so aussieht, zu einem Dienst:

```
Beliebiger Text || Nextcloud|https://cloud.example.org|nextcloud|Dateien
```

Mehrere Dienste pro Gruppe: weitere `|| Name|URL|Symbol|Kategorie` anhängen.

## 7. LDAP / Active Directory

Benutzer melden sich auf der normalen Anmeldeseite mit ihrem Verzeichnis-Passwort an. Ihre Gruppen liest Saga
bei jeder Anmeldung neu (und wenn eine App ihre Sitzung erneuert).

1. **LDAP / AD** öffnen, **Vorlage** wählen (FreeIPA, Active Directory, OpenLDAP) und „Vorlage übernehmen“.
2. **Server** eintragen: `ldaps://ipa.example.org` oder `ldap://dc1.example.org` mit StartTLS.
3. **Dienstkonto** (nur Leserechte) und dessen Passwort eintragen.
4. **Suchbasis** für Benutzer und Gruppen anpassen.
5. Unten einen Benutzernamen eintragen und **Verbindung testen** – Saga zeigt DN, Name, E-Mail und Gruppen.
6. **LDAP aktivieren** und speichern.

| | FreeIPA | Active Directory | OpenLDAP |
|---|---|---|---|
| Server | `ldaps://ipa.example.org` | `ldaps://dc1.example.org` | `ldap://ldap.example.org` + StartTLS |
| Dienstkonto | `uid=saga,cn=sysaccounts,cn=etc,dc=example,dc=org` | `CN=saga,OU=Dienste,DC=example,DC=org` | `cn=saga,dc=example,dc=org` |
| Suchbasis Benutzer | `cn=users,cn=accounts,dc=example,dc=org` | `OU=Benutzer,DC=example,DC=org` | `ou=people,dc=example,dc=org` |
| Gruppen | memberOf am Benutzer | AD inkl. verschachtelter Gruppen | Gruppen durchsuchen |

Weitere Optionen: **Nur Mitglieder dieser Gruppe** dürfen sich anmelden; Mitglieder der **Admin-Gruppe**
werden Admins. Eigene Zertifizierungsstelle (CA)? Die Datei als `.crt` in den Ordner `certs/` neben der
`docker-compose.yml` legen und `docker compose restart saga`.

Saga folgt keinen LDAP-Verweisen (Referrals) zu anderen Servern, damit das Dienstkonto-Passwort nur an den
eingetragenen Server geht. Liegen Benutzer in mehreren Domänen eines AD-Forests, den Global Catalog eintragen
(`ldaps://dc1.example.org:3269`). Ändert man Server, Port, Schema oder schaltet StartTLS bzw. die
Zertifikatsprüfung aus, verlangt Saga das Passwort des Dienstkontos neu.

![Admin: LDAP](screenshots/admin-ldap.png)

## 8. SSO mit OpenID Connect

Anmeldung über Keycloak, Authentik, Authelia, Zitadel, Entra ID, Google & Co. Beim Anbieter einen
**vertraulichen Client** (Authorization Code, PKCE) anlegen:

- **Redirect-URI:** `https://saga.example.org/auth/callback`
- **Post-Logout-Redirect-URI:** `https://saga.example.org/login?bye=1`

In Saga unter **SSO / OIDC** eintragen:

| Feld | Beispiel (Keycloak) |
|---|---|
| Issuer-Adresse | `https://sso.example.org/realms/home` |
| Client-ID / Client-Secret | aus dem Client beim Anbieter |
| Claim Benutzername | `preferred_username` |
| Claim Gruppen | `groups` (in Keycloak einen „Group Membership“-Mapper anlegen, „Full group path“ aus) |

Mit **Verbindung testen** prüft Saga das Discovery-Dokument des Anbieters. Danach **SSO aktivieren** und
speichern – auf der Anmeldeseite erscheint der SSO-Knopf. Sind lokale Konten abgeschaltet und kein LDAP aktiv,
geht die Anmeldeseite direkt zum Anbieter.

Gruppen wie `s_nextcloud` aus dem SSO-Anbieter geben Dienste genauso frei wie lokale Gruppen.

**SSO-Anbieter mit Verzeichnis dahinter** (z. B. Keycloak mit FreeIPA- oder AD-Anbindung): Statt einen
Gruppen-Claim einzurichten, kann Saga die Gruppen direkt aus dem Verzeichnis lesen. Dazu unter **LDAP / AD**
das Verzeichnis eintragen und **„Gruppen von SSO-Konten aus dem Verzeichnis lesen“** einschalten. Soll die
Anmeldeseite nur SSO anbieten, „Anmeldung mit Verzeichnis-Passwort“ ausschalten. Gesperrte Konten im Verzeichnis
verlieren dann auch in Saga sofort den Zugang (bei FreeIPA über die Vorlage). **Nur Mitglieder
dieser Gruppe** und **Admin-Gruppe** funktionieren wie bei LDAP.

> **Sicherheit:** Eine SSO- oder LDAP-Anmeldung übernimmt nie ein bestehendes Konto anderer Herkunft mit
> gleichem Namen. Ist die Registrierung offen, könnte jemand einen Namen vorab belegen – bei SSO dann die
> Registrierung aus lassen oder die Konten vorab anlegen.

**Feste SSO-Kennung:** Bei der ersten SSO-Anmeldung merkt sich Saga die Kennung des Anbieters (`sub`). Meldet sich
später jemand mit demselben Benutzernamen, aber einer anderen Kennung an, wird er abgewiesen („mit einer anderen
SSO-Identität verknüpft“). **Anbieter gewechselt** (alle Kennungen neu)? Dann im Admin-Bereich unter Benutzer →
Konto → **„SSO-Verknüpfung lösen“** – die nächste SSO-Anmeldung mit diesem Benutzernamen verknüpft das Konto neu,
alle Daten bleiben. Nur lösen, wenn beim Anbieter sicher dieselbe Person diesen Namen hat.

![Admin: SSO](screenshots/admin-sso.png)

## 9. Saga benutzen

### Dashboard

Kacheln für deine Dienste und Lesezeichen, nach Kategorien sortiert. **★** macht eine Kachel zum Favoriten.
Rechts stehen deine offenen Aufgaben und die Termine von heute und morgen. Die Suche findet Dienste, Lesezeichen
und – darunter – auch deine **Seiten** (Titel und Inhalt).
**Eigene Startseite:** Im Seitenmenü **⋯** einer Seite „Als Startseite festlegen“ – dann öffnet Saga beim Aufruf diese
Seite (z. B. „Mein Tag“), das Dashboard erreichst du weiter über **⌂ Dashboard** (`/dashboard`). „Startseite
zurücksetzen“ im selben Menü stellt es zurück.

| Taste | Wirkung |
|---|---|
| `/` | Suchen |
| `1`–`9` | Kachel öffnen |
| `Enter` | erster Treffer (sonst Websuche) |
| `t` | neue Aufgabe |
| `n` | Seiten |

![Dashboard](screenshots/dashboard.png)

### Lesezeichen

**+ Lesezeichen** unten auf dem Dashboard oder im Benutzermenü unter Einstellungen. Deine Lesezeichen siehst
nur du – auch in den Apps; der Admin sieht nur ihre Anzahl. Es reicht die Adresse, ohne Namen heißt die Kachel
wie der Rechner (z. B. `wiki.example.org`). Symbol: Name von [selfh.st/icons](https://selfh.st/icons). Ohne
Symbol sucht Saga selbst eines: zuerst ein passendes von selfh.st nach dem Domainnamen (`youtube.com` → `youtube`,
`jellyfin.example.org` → `jellyfin`), sonst das Favicon der Seite. Lässt die Seite den Server nicht herein (manche
Shops antworten Servern mit „503“), lädt dein Browser bzw. die App das Favicon direkt von der Seite – wie ein
Browser-Tab, ohne Cookies. Erst wenn alles fehlt, erscheint der Anfangsbuchstabe. Das gilt nur für Lesezeichen:
Dienste aus dem Admin-Bereich zeigen ihr festes Symbol oder den Anfangsbuchstaben. Bearbeiten über **✎** an der Kachel.
**Eigenes Logo** (2.6): im Formular unter **Logo** ein eigenes Bild hochladen (PNG, JPEG, GIF oder WebP, höchstens 2 MB,
kein SVG) – es hat Vorrang vor dem Symbol, erscheint in Liste, Kachel und Apps und lässt sich ersetzen oder entfernen.

![Lesezeichen](screenshots/lesezeichen.png)

### Aufgaben

- **Anlegen:** rechts in der Leiste **Schnell hinzufügen …** und `Enter` (Taste `t` springt dorthin). Ist die
  Leiste eingeklappt (**»**) oder das Fenster schmal, stehen die Aufgaben im Kasten **Aufgaben** im Hauptbereich –
  nie beides zugleich. Dort gibt es beim Anlegen gleich **Priorität**, **Wiederholung** (täglich, werktags …) und
  **Fälligkeitsdatum** (Symbole im Eingabefeld). **Alle Aufgaben …** unten in der Leiste öffnet diesen Kasten.
- **Datum:** beim Anlegen über das Kalender-Symbol oder später über **⋯** an der Aufgabe → **Datum wählen …**.
  Fällige Aufgaben zeigen „heute“, überfällige sind rot.
- **Abhaken:** auf den Kreis vor der Aufgabe klicken. Unten erscheint **„Aufgabe erledigt · Rückgängig“**; etwa
  8 Sekunden lang holt **Rückgängig** sie zurück. Bei wiederkehrenden Aufgaben steht dort das nächste Datum, und
  Rückgängig nimmt auch die schon angelegte nächste Aufgabe zurück.
- **Erledigte:** **Erledigte anzeigen** unter der Liste. Ein Klick auf den Haken öffnet eine Aufgabe wieder,
  **×** löscht sie.

Dieselben Aufgaben gibt es in den Apps und – als Block `/Aufgaben` – auch in Seiten.

### Seiten und Datenbanken

Unter **Seiten** liegt dein Seitenbaum. Tippe `/` für neue Blöcke: Überschriften, Listen, Checklisten,
Tabellen, Code, Bilder, Dateien, Spalten, Verweise auf andere Seiten, Termine und mehr. Weitertippen filtert
das Menü, `Enter` übernimmt den ersten Treffer, `Esc` schließt es und nimmt das „/“ wieder weg.
Ein Rechtsklick im Text fügt an dieser Stelle einen Verweis ein (`Shift`+Rechtsklick zeigt das Browser-Menü).
`Strg`+`K` (Mac: `⌘`+`K`) sucht in Titeln und Inhalten. **Seite per ID:** `id:3156` (oder `#3156`) findet genau die Seite
bzw. den Datenbank-Eintrag mit dieser Nummer – nur, wenn du sie auch öffnen darfst (sonst bleibt die Liste leer, egal ob es die
ID gibt); eigene archivierte Seiten kommen mit „Archiviert“. Das gilt auch in den Apps, über die API und für `search_pages`.
Seiten haben Versionen, einen Papierkorb (30 Tage) und
lassen sich als Markdown exportieren.
**Bilder kopieren:** Ein Klick aufs Bild markiert es; `Strg`+`C`/`X` (Mac: `⌘`) kopiert bzw. schneidet es aus, `Strg`+`V`
fügt es in dieser oder einer anderen Seite (auch in einem anderen Tab) wieder ein – mit Bildunterschrift. Auf einer Seite
eines anderen Kontos bekommt dessen Eigentümer eine eigene Kopie der Datei. Andere Programme bekommen das Bild als PNG,
wo der Browser das erlaubt.
**Gestalten:** Das Block-Menü am Griff ⋮⋮ bündelt alles für einen Block: **Umwandeln in** (auch in eine
**Toggle-Überschrift 1–3**, die im Inhaltsverzeichnis wie eine Überschrift erscheint), **Farbe** (Text- oder
Hintergrundfarbe aus derselben Palette wie die Auswahl-Farben, hell und dunkel lesbar), **Duplizieren**, **Link zum Block
kopieren** und **Kommentieren**. Schneller geht die Farbe mit `/rot`, `/blau` … bzw. `/rot hintergrund`. Bilder und
YouTube-Videos lassen sich an den Griffen links/rechts schmaler ziehen und links, mittig oder rechts ausrichten (Block-Menü);
Doppelklick auf einen Griff stellt die volle Breite wieder her. Zwischen zwei Spalten erscheint beim Überfahren eine Linie –
daran ziehst du die Spaltenbreite (in 5-%-Schritten, Doppelklick = gleich breit). Im Seitenmenü **⋯** wählst du je Seite
die **Schrift** (Standard, Serif, Mono) und **Kleiner Text**. Alles das übernimmt auch eine veröffentlichte Seite.
**Farbe im Text, Formeln, Diagramme:** Markierten Text färbst du über **A** in der Leiste über der Auswahl (Text- oder
Hintergrundfarbe, „Standard“ entfernt sie; Strg/⌘+⇧+H wiederholt die zuletzt benutzte Farbe). **∑** macht aus markiertem
Text eine Formel (TeX), ein Klick darauf zeigt sie gerendert und lässt sie bearbeiten. `/Formel` fügt einen Mathe-Block ein,
ein Code-Block mit Sprache **Mermaid** zeichnet ein Diagramm (Ansicht Vorschau, Geteilt oder Code). Die Apps zeigen
Formeln und Diagramme als Bild, das der Browser beim Bearbeiten erzeugt – wurde der Text in einer App geändert, steht dort
„veraltet“, bis die Seite wieder im Browser geöffnet wird. Spalten gibt es bis 6 (bei schmalem Fenster in Dreierreihen).
**Mehrere Blöcke:** Ziehe über mehrere Blöcke, nimm Umschalt+↑/↓ oder Umschalt+Klick auf ⋮⋮ – unten erscheint eine Leiste
zum Löschen, Verschieben, Umwandeln, Färben, Duplizieren und Kopieren. **Verschieben nach …** (auch im Block-Menü) bringt
Blöcke samt Inhalt, Kommentaren und Bildern auf eine andere Seite, die du bearbeiten darfst; der Hinweis danach bietet
„Öffnen“ und „Rückgängig“. Seiten eines anderen Saga-Servers bekommen eine Kopie („Kopieren nach …“).
**Widgets:** Mit `/Widget` (direkt auch `/Uhr`, `/Countdown`, `/Fortschritt`, `/Kennzahl`) fügst du kleine Karten ein –
eine Uhr (auch für eine andere Zeitzone), einen Countdown bis zu einem Datum, einen Fortschrittsbalken, eine Kennzahl aus
einer Datenbank (Anzahl, Summe, Durchschnitt, Min, Max, % angehakt – über eine ihrer Ansichten) oder ein Zitat (eigene Texte
oder aus einer Datenbank, jeden Tag ein anderes). Kennzahl und Fortschritt können auch deine **Saga-Aufgaben** zählen
(offen, heute fällig, überfällig, diese Woche erledigt) – auf einer geteilten Seite sieht jede Person ihre eigenen. Ein Klick auf das Widget öffnet die Einstellungen mit Vorschau; in Spalten
stehen mehrere nebeneinander. Werte aus einer Datenbank sieht jede Person nur, wenn sie die Datenbank selbst sehen darf –
sonst steht dort „Kein Zugriff auf die Datenquelle“. Auf einer veröffentlichten Seite erscheinen solche Werte nur aus
deinen eigenen Datenbanken.
Seit 2.5 gibt es außerdem **Wetter** (heute und die nächsten Tage für einen Ort – der Admin muss es einschalten),
**Gewohnheiten** (Raster der letzten Tage mit Serie und Erfolgsquote; Tippen hakt ab – die Häkchen landen als Zeile je Tag
in einer Datenbank, am einfachsten über die Galerie-Vorlage „Gewohnheiten“), **Anstehendes** (deine Termine, fälligen
Aufgaben und Datums-Einträge gewählter Datenbanken der nächsten Tage – jede Person sieht nur ihre eigenen, auf
veröffentlichten Seiten fehlt es) und **Diagramm** (Balken, Linie, Fläche, Kreis, Ring oder Zahl aus einer Datenbank). Dasselbe
Diagramm gibt es als Ansicht einer Datenbank: Ansicht → Layout „Diagramm“, dann „⚙ Diagramm einrichten“; ein Klick auf einen
Balken zeigt die Einträge dahinter.

![Seite](screenshots/seite.png)

**Datenbanken** sammeln Einträge mit Eigenschaften (Status, Datum, Zahl, Auswahl, Relation, Berechnung …) und
zeigen sie als Tabelle, Board, Liste, Galerie oder Kalender – mit Filtern, Sortierung und Summen. In der Tabelle
springt `Enter` im Namen in die nächste Zeile; in der letzten legt es gleich den nächsten Eintrag an.

![Datenbank als Board](screenshots/board.png)

**Nextcloud-Dateien in Seiten:** Unter Einstellungen → **Nextcloud** verknüpfst du deine **eigene** Nextcloud (Adresse
eintragen, im neuen Tab bei Nextcloud anmelden und den Zugriff erlauben – Saga bekommt ein eigenes App-Passwort, dein
Passwort sieht Saga nie). Danach gibt es im „/“-Menü **„Nextcloud-Datei“**: zuletzt geänderte Dateien, Ordner blättern
oder nach Namen suchen. Ein eingefügter Nextcloud-Link der eigenen Instanz (`…/f/123`, `…/apps/files/?fileid=123`) wird
automatisch zum Block. Zwei Wege:

- **Als Verweis einfügen:** Die Datei bleibt in Nextcloud. Bilder erscheinen in Seitenbreite, andere Dateien als Karte
  mit Vorschau (wenn Nextcloud eine liefert), „Herunterladen“ und „In Nextcloud öffnen“; Ordner zeigen ihre ersten
  Einträge. **Alle, die die Seite sehen, sehen auch die Datei** – Vorschau und Download laufen über Saga mit deinem
  Konto, auch für Personen ohne eigenes Nextcloud. Trennst du die Verknüpfung, verlierst du das Bearbeiten-Recht an der
  Seite oder ist die Datei in Nextcloud weg, zeigt der Block nur noch eine Karte ohne Inhalt.
- **Als Kopie übernehmen:** Die Datei wird zur normalen Saga-Datei (Bild- bzw. Datei-Block) und folgt dann den
  Saga-Rechten – auch offline, im Backup und im Export.

Wer eine Seite eines anderen Kontos bearbeiten darf, kann nur Dateien aus seiner **eigenen** Nextcloud einfügen; die
Blöcke anderer Personen bleiben unverändert und lassen sich nicht in andere Seiten kopieren. Nur wer einen Block
eingefügt hat, sieht unter ihm zwei Schalter (Standard aus): **„Auf veröffentlichter Seite zeigen“** (Besucher sehen
Vorschau und Download über die Adresse der Seite, nie die Nextcloud-Adresse) und **„Über verbundene Server zeigen“**
(Personen anderer Saga-Instanzen, mit denen die Seite geteilt ist). Der Export enthält einen Link statt der Datei, die
Suche findet den Dateinamen. Ohne Freigabe im Admin-Bereich gehen nur öffentliche https-Adressen; Heimnetz-Server gibt
der Admin unter Allgemein → „Verbindungen der Benutzer“ frei, dort lässt sich die Funktion auch ganz abschalten.
Vorschaubilder speichert Saga zwischen (`/data/nc-cache`, nicht im Backup, Obergrenze `NC_CACHE_MB`).

#### Importieren und als CSV exportieren

**Importieren** (**„+ Neue Seite“ → „Importieren …“**, bzw. im Seitenmenü **⋯** einer Seite – dann landet alles als
Unterseiten darunter): Datei oder Ordner in das Feld ziehen oder auswählen.

- **CSV → Datenbank:** Saga erkennt Kodierung (UTF-8 mit/ohne BOM, UTF-16, Windows-1252 aus Excel), Trennzeichen
  (Komma, Semikolon, Tab, |), Dezimalkomma und Datumsformate (`27.10.2026`, `10/27/2026`, ISO, „October 27, 2026“) und
  schlägt je Spalte einen Typ vor (Zahl, Datum, Häkchen, URL, Auswahl, Mehrfachauswahl, Text). In der Vorschau (erste
  20 Zeilen) lassen sich Typ, Titelspalte, Kodierung, Trennzeichen und „Erste Zeile ist Kopfzeile“ ändern oder Spalten
  weglassen. Grenzen: 50 MB je Datei, 5000 Zeilen je Import (Rest steht im Bericht), 30 Spalten (mehr: abwählen),
  50 Optionen je Auswahl (mehr: Text), 2000 Zeichen je Zelle. Werte, die nicht zum Typ passen, bleiben leer und stehen
  im Bericht.
- **Zeilen an eine bestehende Datenbank:** in der Datenbank **⚙ Ansicht → „Zeilen aus CSV hinzufügen …“** (nur
  Eigentümer). Je CSV-Spalte das Ziel wählen (Titel, eine Eigenschaft oder „nicht übernehmen“; gleichnamige Spalten
  sind vorbelegt). Fehlende Auswahl-Optionen werden ergänzt, Relationen über den Titel der Ziel-Einträge zugeordnet.
- **Markdown / Obsidian:** einzelne `.md`-Dateien, ein Ordner (Knopf „Ordner wählen …“) oder ein ZIP davon. Ordner
  werden Seiten (Inhalt aus einer gleichnamigen Notiz bzw. `index.md`/`README.md`), `.obsidian/`, `.trash/` und
  versteckte Dateien fallen weg. `[[Wikilinks]]` (auch mit Alias, Abschnitt oder Pfad) und relative Markdown-Links
  zeigen danach auf die neuen Seiten; Bilder und Dateien aus dem Ordner landen im Konto (Speicherplatz wie bei
  Uploads), Bilder aus dem Internet bleiben Links. Frontmatter: `title` wird der Seitentitel, `tags` werden Saga-Tags,
  alle übrigen Felder ein ausklappbarer Block „Eigenschaften“ oben in der Seite (beides abschaltbar). Callouts
  (`> [!note]`, faltbar → Toggle), `==markiert==`, Aufgaben, Tabellen und Code werden zu den passenden Blöcken.
- **Notion:** in Notion im Seitenmenü **⋯ → „Exportieren“** (bzw. für alles: Einstellungen → Arbeitsbereich →
  „Gesamten Arbeitsbereich exportieren“) das Format **„Markdown & CSV“** wählen, **„Unterseiten einschließen“** und
  „Für Unterseiten Ordner erstellen“ einschalten. Die heruntergeladene ZIP-Datei unverändert in den Import-Dialog ziehen
  – auch wenn sie weitere ZIPs enthält (`…-Part-1.zip`, `…-Part-2.zip` bei großen Exporten). Der Dialog zeigt Seiten,
  Datenbanken, Einträge und Dateien und je Datenbank die erkannten Spaltentypen; jeden Typ kann man vor dem Import
  ändern oder die Spalte weglassen. Übernommen werden der Seitenbaum, Datenbanken mit ihren Einträgen (Inhalt der
  Eintragsseiten inklusive), Links zwischen den Seiten, Bilder und Dateien aus dem Export, Callouts, Toggles, Spalten,
  Code, Formeln (`$$…$$` als Mathe-Block) und Farben. Spaltentypen: Datum (auch mit Uhrzeit und als Zeitraum), Auswahl,
  Mehrfachauswahl, Status (mit den Gruppen Offen/In Arbeit/Erledigt), Häkchen, Zahl, URL, E-Mail, Telefon, Relation,
  Dateien. Was Notion nicht als Daten mitliefert, kommt als Text: **Personen** (Namen lassen sich keinem Konto zuordnen)
  und **Formeln/Rollups** (Notion exportiert nur das Ergebnis) – solche Spalten lassen sich danach im Spaltenmenü über
  **„In Formel umwandeln …“** durch eine echte Formel ersetzen. Bilder aus dem Internet bleiben Links, Seiten-Emojis
  und Ansichten (Filter, Board …) enthält der Export nicht. Der HTML-Export von Notion wird nicht unterstützt.
- **Trilium:** entweder in Trilium per Rechtsklick auf eine Notiz (bzw. die Wurzel) **„Exportieren“** →
  **„HTML im ZIP-Archiv“** (genauer) oder „Markdown“ wählen, oder die Sicherung nehmen (Datei `document.db` im
  Trilium-Datenordner bzw. `backup-….db` aus „Sicherung“). Datei in den Import-Dialog ziehen. Übernommen werden der
  Baum in Trilium-Reihenfolge (ein Zweig-Prefix steht vor dem Titel: „Prefix - Titel“), Text mit allen Formatierungen,
  Code-Notizen als Code-Block mit Sprache, Bilder und Anhänge, interne Links, Labels (ohne Wert als Tags, mit Wert und
  Relationen im Block „Eigenschaften“). Klone (eine Notiz an mehreren Stellen) werden an jeder weiteren Stelle eine
  Verweisseite 🔗. **Geschützte Notizen** enthält nur die Sicherung: hat sie welche, fragt der Dialog nach dem
  Trilium-Passwort – es wird nur für diesen Import benutzt und nicht gespeichert; ohne Passwort fehlen diese Notizen.
  Canvas, Mind Maps, Relation Maps u. Ä. kann Saga nicht darstellen – sie werden Seiten mit Hinweis.

Der Import läuft im Hintergrund mit Fortschritt und lässt sich abbrechen (bereits Angelegtes wandert dann in den
Papierkorb). Am Ende zeigt der Dialog, was angelegt wurde und was **nicht übernommen** wurde (mit Grund); diese Liste
steht zusätzlich in einer Seite „Importbericht“. Je Konto läuft ein Import zur Zeit, auf dem Server höchstens zwei
gleichzeitig (`IMPORT_PARALLEL`). Hochgeladene Dateien liegen nur bis zum Ende des Imports (bzw. 30 Minuten) auf dem
Server. ZIP-Dateien prüft Saga vorab (keine Pfade nach außen, keine Verknüpfungen, keine „ZIP-Bomben“, Größen).

**Als CSV exportieren:** in einer Datenbank **⚙ Ansicht → „Als CSV exportieren“** – **„Diese Ansicht“** (Filter,
Sortierung, Suche und sichtbare Spalten in ihrer Reihenfolge) oder **„Alle Einträge, alle Spalten“**. Die Datei ist
UTF-8 mit BOM, Komma-getrennt mit Dezimalpunkt; mit dem Schalter **„Excel (Deutsch)“** Semikolon und Dezimalkomma. Werte
sind maschinenlesbar (Datum `JJJJ-MM-TT`, Zahl ohne Einheit, Häkchen `true`/`false`, Auswahl und Relationen als Namen).
Zellen, die mit `= + - @` beginnen, bekommen ein `'` davor, damit Tabellenprogramme sie nicht als Formel ausführen.
Seiteninhalte sind nicht enthalten – dafür gibt es „Exportieren“ im Seitenmenü (Markdown). Bei geteilten Datenbanken
exportiert jede Person, was sie sehen darf (ohne archivierte Einträge, Relationen nur mit sichtbaren Titeln); auch für
Datenbanken anderer Saga-Server.

#### Vorlagengalerie

Fertige Vorlagen (z. B. Aufgaben & Projekte, Leseliste, Team-Wiki, Rezepte, Familien-Wiki) öffnest du über **„+ Neue Seite“ → „Aus der
Galerie …“**, auf dem leeren Start mit **„Mit einer Vorlage starten“** oder in der Befehlspalette (Strg+K bzw. ⌘K,
„Vorlagengalerie“). Kacheln lassen sich nach Persönlich · Arbeit · Team filtern und durchsuchen (Pfeiltasten und Enter
gehen auch). Ein Klick zeigt eine Vorschau der Startseite und was alles angelegt wird. **„Mit Beispielen“** (Standard an)
legt Beispielzeilen und -seiten mit an; über **„Anlegen unter“** landet die Vorlage unter der gerade offenen Seite.
„Verwenden“ legt alles als **Kopie in deinem Konto** an – in deiner Sprache – und öffnet die Startseite. Danach sind es
ganz normale Seiten und Datenbanken; nichts bleibt mit der Galerie verbunden. Unter einer geteilten Seite (mit
„Bearbeiten“) gehört die Kopie wie jede Unterseite dem Eigentümer; unter Seiten anderer Saga-Server geht es noch nicht.
Der Admin kann die Galerie unter Allgemein → Seiten → „Vorlagengalerie anbieten“ abschalten. Eigene Vorlagen schreiben:
`docs/GALERIE.md` (Prüfskript `python3 tools/gallery_check.py`).

#### Seiten-Editor

Seiten bearbeitest du im Web mit **Tiptap** (Standard seit 2.5). Der Admin legt unter Allgemein → Seiten →
„Seiten-Editor“ fest: **Standard (Tiptap)**, **Klassisch (Editor.js)** – wird in einer späteren Version entfernt – oder
**Jede Person wählt selbst** (dann unter Einstellungen → Seiten; ohne eigene Wahl gilt Tiptap). Beim Update auf diese
Version stellt Saga einmalig auf Tiptap um; wer danach Editor.js wählt, behält es. Beide Editoren speichern dasselbe Format; die
Apps sind nicht betroffen.

### Seiten veröffentlichen

Jede Seite lässt sich **öffentlich** machen – lesbar ohne Anmeldung, schlicht dargestellt, hell oder dunkel nach
Gerät und gut lesbar auf dem Handy. Im Seitenmenü (**⋯** rechts über der Seite, neben „Gespeichert“)
**„Veröffentlichen …“** wählen und im Dialog den Schalter **„Öffentlich“** einschalten – ab dann ist die Seite unter
ihrer Adresse erreichbar. Der Dialog zeigt von oben nach unten: Schalter, Link (mit Kopieren und Öffnen, auf dem Handy
auch Teilen), Adresse, Optionen und „Veröffentlichung beenden“. Solange die Seite privat ist, steht dort die künftige
Adresse blass und noch ohne Link, und die Optionen stehen unter „Gilt, sobald die Seite öffentlich ist“. Bei einer
öffentlichen Seite gelten Änderungen an den Optionen sofort; nur eine neue Adresse übernimmst du ausdrücklich mit
„Adresse ändern“. Fehler (z. B. eine schon benutzte Adresse) stehen direkt unter dem Feld.

- **Öffentlicher Name:** Beim ersten Mal wählst du einen öffentlichen Namen (vorgeschlagen aus deinem
  Anzeigenamen, 2–32 Zeichen `a–z 0–9 - _`). Er steht in jeder Adresse und ist für alle sichtbar – er ist **nie**
  dein Anmeldename (ab 2.4 lässt sich der Anmeldename auch nicht mehr als öffentlicher Name wählen; wer ihn früher
selbst so gewählt hat, behält ihn und sieht in den Einstellungen einen Hinweis). Ändern unter Einstellungen → Profil → Name & Kontakt in der Zeile „Öffentlicher Name“
  („Ändern …“ öffnet das Feld, gespeichert wird über den Speicherbalken unten; Saga prüft schon beim Tippen, ob der Name gültig und frei ist, und zeigt „Neue Adresse: …
  (bisher …)“); alte Links funktionieren danach nicht mehr. Namen wie `admin`, `api` oder `login` sind gesperrt.
- **Adresse:** `https://saga.example.org/@name/seiten-adresse`. Die Seiten-Adresse wird aus dem Titel
  vorgeschlagen und lässt sich ändern (2–60 Zeichen): Sobald die Eingabe von der gespeicherten Adresse abweicht,
  erscheint der Knopf **„Adresse ändern“** – nach einer Rückfrage, denn der bisherige Link funktioniert danach nicht
  mehr. Großbuchstaben oder ein „/“ am Ende leitet Saga auf die richtige
  Schreibweise um.
- **Unterseiten mit veröffentlichen:** Dann sind auch alle Unterseiten (und Einträge von Datenbanken) unter dieser
  Seite lesbar, unter `/@name/seiten-adresse/<nummer>`. Ohne diesen Schalter bleiben sie privat. Solche Unterseiten
  zeigen im Seitenkopf „🌐 Öffentlich (über „Elternseite“)“; ihr Dialog erklärt das und führt zur Elternseite.
- **Suchmaschinen erlauben:** Standard ist aus – die Seite bittet Suchmaschinen dann, sie nicht aufzunehmen.
- **Als Profilseite:** Diese Seite erscheint unter `/@name` (höchstens eine je Konto). Ohne Profilseite zeigt
  `/@name` eine schlichte Liste deiner öffentlichen Seiten. Ist schon eine andere Seite Profilseite, nennt der Dialog
  sie – die neue ersetzt sie. Ist die Seite Profilseite, zeigt der Dialog unter dem Link auch die **Profiladresse**
  `…/@name` zum Kopieren.
- **Link kopieren / Öffnen** (auf dem Handy auch **Teilen**) und **Veröffentlichung beenden** (mit Rückfrage). Veröffentlichte Seiten tragen im Seitenkopf den
  Hinweis „🌐 Öffentlich“ – ein Klick öffnet den Dialog, „↗“ daneben die öffentliche Seite.
- **Beenden merkt sich alles:** Adresse und Einstellungen bleiben gespeichert (die Adresse bleibt für diese Seite
  reserviert). Veröffentlichst du die Seite wieder, gilt dieselbe Adresse wie vorher.

**Was öffentlich wird – und was nicht:** Titel, Symbol, Titelbild und Inhalt (Text, Überschriften, Listen,
Checklisten, Zitate, Code, Bilder, Tabellen, Spalten, Hinweise, Ausklappbares). Datenbanken erscheinen als einfache
Tabelle (Titel und sichtbare Eigenschaften der Ansicht). Einbettungen werden zu Links. **Nicht** öffentlich werden
Aufgaben-, Kalender- und Immich-Blöcke, Schaltflächen und Dateianhänge. Verweise auf andere Seiten werden nur dann
zu Links, wenn das Ziel ebenfalls öffentlich ist – sonst bleibt nur der Text. Bilder liefert Saga nur aus, wenn sie
in genau dieser Seite stehen.

**So sehen Besucher die Seite:** Unter dem Titel steht „@name · aktualisiert 14.10.2026“ (verlinkt auf `/@name`). Eine
Kopfzeile gibt es nur bei Unterseiten (Pfad zurück) und auf der Startseite für Besucher (Name der Instanz, „Anmelden“). Leiste, Datum und Meldungen erscheinen in der Sprache des
Besuchers; der Inhalt ist mit der Sprache deines Kontos gekennzeichnet (wichtig für Vorlesen und Silbentrennung).
Text steht in angenehmer Lesebreite, Bilder und Tabellen dürfen breiter sein. Eine Adresse, die es nicht gibt, bietet
als nächsten Schritt „Zur Startseite“ (wenn der Admin eine gewählt hat) oder „Anmelden“.

**Papierkorb und Archiv:** Archivierte Seiten und Seiten im Papierkorb sind nicht erreichbar („Nicht gefunden“).
Die Veröffentlichung bleibt aber gespeichert: Holst du die Seite zurück, ist sie wieder unter derselben Adresse
öffentlich. Erst beim endgültigen Löschen (und beim Löschen des Kontos) verschwindet sie.

**Für den Admin** (Admin-Bereich → Allgemein → „Veröffentlichen“):

- **Veröffentlichen erlauben** (Standard an). Aus = alle öffentlichen Adressen liefern sofort „Nicht gefunden“;
  die Einstellungen der Seiten bleiben erhalten.
- **Startseite für Besucher:** eine schon veröffentlichte Seite, die Besucher ohne Anmeldung unter `/` sehen
  (oben rechts „Anmelden“). Angemeldete sehen weiter ihr Dashboard.
- **Veröffentlicht** (eigener Reiter): alle öffentlichen Seiten mit Konto, Name und Datum – **Zurückziehen** beendet
  eine Veröffentlichung sofort (mit Rückfrage). Die Person sieht im Dialog „Vom Admin zurückgezogen am …“; Adresse und
  Einstellungen bleiben gemerkt.

Jeder Fehlerfall – unbekannter Name, private Seite, abgeschaltet – liefert dieselbe neutrale Seite „Nicht gefunden“.
Öffentliche Seiten kommen ohne JavaScript und ohne Cookies aus; je IP-Adresse gilt eine Grenze von 120 Aufrufen pro
Minute (`PUBLIC_RATE`). Läuft Saga hinter einem Reverse Proxy, muss dieser in `TRUSTED_PROXIES` stehen
(Abschnitt 3) – sonst teilen sich alle Besucher eine gemeinsame Grenze.

**Eigene Domain:** Soll z. B. `blog.example.org` die öffentlichen Seiten zeigen, lass die Domain per DNS auf deinen
Server zeigen, leite sie im Reverse Proxy auf Saga weiter (wie in Abschnitt 3) und trage sie in der `.env` ein:
`PUBLIC_HOSTS=blog.example.org` (danach `docker compose up -d`). `BASE_URL` bleibt die Hauptadresse. Unter der
eigenen Domain liefert Saga nur die Startseite für Besucher (`/`, dafür im Admin-Bereich eine wählen), die Adressen
`/@…` und die nötigen Dateien aus – Anmeldung und alles andere leitet weiter auf `BASE_URL`. Aufgerufen über diese
Domain, nennen die Seiten sie auch als Hauptadresse (`canonical`). Beispiel für Caddy:

```
blog.example.org {
    reverse_proxy 127.0.0.1:8080
}
```

### Teilen und Kommentieren

Seiten und Datenbanken lassen sich mit **anderen Konten** und **Gruppen** derselben Saga-Instanz teilen. Knopf
**„Teilen“** oben rechts über der eigenen Seite (oder Seitenmenü **⋯** → „Teilen …“): Person oder Gruppe suchen
(ab 3 Zeichen auch Teile von Namen, bei 1–2 Zeichen nur genaue Treffer wie „hd“; nie eine Liste aller Konten), Rolle
wählen und den Treffer anklicken. Angezeigt werden Anzeigename und darunter der öffentliche Name oder ein **Handle**
(`~` und 16 Zeichen) – so lassen sich gleichnamige Personen unterscheiden. Den **Anmeldenamen** anderer Konten zeigt
Saga ab 2.4 nirgends mehr: weder in der Suche noch bei Freigaben, „Mit mir geteilt“, Kommentaren, Benachrichtigungen,
Anwesenheit, Versionen oder in Chat-Mitgliederlisten. Gefunden wird eine Person über Anzeigenamen, öffentlichen Namen,
den genauen Handle und – solange der Admin es erlaubt – den genau eingegebenen Anmeldenamen (siehe unten). Gruppen bietet der Dialog nur an, wenn du selbst darin bist – lokale Gruppen ebenso wie Gruppen aus
LDAP oder SSO; bei leerem Suchfeld stehen sie als Chips „Deine Gruppen:“ bereit. Unter dem Feld steht, was die
gewählte Rolle darf. In der Liste darunter änderst du die Rolle oder entfernst eine Freigabe (mit Rückfrage; der
Zugriff endet sofort). Die Liste zeigt die tatsächliche Rolle: Hat jemand über eine Gruppe mehr Rechte, steht das
dabei („Kommentieren (über team: Bearbeiten)“), und die Rückfrage beim Entfernen nennt den verbleibenden Zugriff.
Freigaben von übergeordneten Seiten stehen in einem eigenen Bereich (nur lesend, mit Weg zur Elternseite). Unten im
Dialog kopierst du den Link zur Seite – er öffnet sie für alle, die Zugriff haben.

| Rolle | darf |
|---|---|
| **Lesen** | Seite, Unterseiten und Datenbank-Einträge lesen, exportieren, Kommentare lesen |
| **Kommentieren** | zusätzlich kommentieren, antworten, Unterhaltungen erledigen |
| **Bearbeiten** | zusätzlich Titel, Inhalt, Symbol, Titelbild, Tags und Eigenschaften ändern, Unterseiten und Einträge anlegen, Bilder hochladen, Versionen ansehen und wiederherstellen (ab 2.3), innerhalb des geteilten Bereichs verschieben (ab 2.3) |

- **Unterseiten kommen mit:** Eine Freigabe gilt auch für alle Unterseiten und die Einträge von Datenbanken darunter.
  Es zählt die höchste Rolle (Person oder Gruppe, diese Seite oder eine Seite darüber). Archivierte Seiten, Seiten im
  Papierkorb und Vorlagen sieht nur der Eigentümer. Ausnahme: Die **Eintrags-Vorlagen** einer Datenbank kann jede
  Person mit „Bearbeiten“ über „+ Neu ▾“ verwenden (ändern und als Standard setzen weiter nur der Eigentümer).
- **Neue Einträge aus einer Vorlage** starten ohne Titel (der Vorlagenname steht als Platzhalter da). Schließt du so einen
  Eintrag gleich wieder, ohne etwas zu ändern, verschwindet er ganz – kein Rest im Papierkorb.
- **Was nur der Eigentümer darf:** löschen, archivieren, frei verschieben, sperren, als Vorlage markieren, veröffentlichen,
  Freigaben verwalten. Personen mit „Bearbeiten“ dürfen (ab 2.3) Versionen ansehen und wiederherstellen (der bisherige
  Stand bleibt als Version erhalten; bei gesperrten Seiten nur der Eigentümer) und Seiten **innerhalb des geteilten
  Bereichs verschieben** – nur dorthin, wo genau dieselben Freigaben gelten, damit niemand dadurch Zugriff bekommt oder
  verliert (Menü „⋯“ → „Verschieben nach“). Was andere anlegen oder hochladen, gehört dem
  Eigentümer der Seite; Versionen entstehen bei ihm. Personen mit „Bearbeiten“ verbrauchen also **Speicherplatz des
  Eigentümers** – ihre Bilder und Dateien zählen bei ihm.
- **Teilen und Veröffentlichen:** Ist eine Seite mit „Unterseiten mit veröffentlichen“ öffentlich und zugleich mit
  „Bearbeiten“ geteilt, werden Unterseiten und Bilder, die diese Personen anlegen, sofort öffentlich – der
  Veröffentlichen-Dialog weist darauf hin.
- **Mit mir geteilt:** In der Seitenleiste listet der Bereich „Mit mir geteilt“ die Seiten, die andere mit dir
  geteilt haben (mit Namen der Eigentümerin oder des Eigentümers). Eigene geteilte Seiten tragen ein Personen-Symbol im Seitenbaum.
  Neue Kommentare anderer zeigt ein kleiner Punkt an der Seite im Seitenbaum, die Zahl am Bereich „Mit mir geteilt“
  und „💬 n“ am Knopf „Seiten“ auf der Startseite. Ist Teilen im Admin-Bereich abgeschaltet, steht dort ein Hinweis.
- **Wer was geändert hat:** Unter dem Titel steht „Zuletzt geändert von Name · vor 5 Min.“ (wenn es nicht du warst)
  und bei Seiten, die eine andere Person angelegt hat, „Angelegt von Name“. Der Versionsverlauf nennt bei jeder
  gesicherten Fassung, von wem sie stammt.
- **Fremde Seiten** zeigen unter dem Titel „Geteilt von Name · Du kannst lesen/kommentieren/bearbeiten“ (darunter, wer
  zuletzt geändert hat). Ändert der Eigentümer deine Rolle, zeigt die Seite das beim nächsten Speichern oder wenn du
  zum Tab zurückkehrst. Mit „Lesen“ oder „Kommentieren“ ist der Editor
  schreibgeschützt; Datenbanken zeigen „Nur lesen“ (Sortieren und Filtern geht, wird aber nicht gespeichert).
  Aufgaben-, Kalender- und Immich-Blöcke zeigen nur „Nur für den Eigentümer sichtbar“ – nie die Daten des Eigentümers
  oder deine eigenen. Verweise auf Seiten, die nicht mit dir geteilt sind, erscheinen als „Seite ohne Zugriff“.
- **Gleichzeitig bearbeiten:** Speichern zwei Personen fast gleichzeitig, erscheint der bekannte Konflikt-Hinweis –
  mit Namen: „Bert hat diese Seite gerade geändert“. **„Neue Version laden“** lädt Berts Fassung und zeigt deinen
  nicht gespeicherten Text zum Kopieren. **„Meine Version behalten“** fragt erst nach; Berts Fassung bleibt dann im
  Versionsverlauf des Eigentümers erhalten – es geht nichts spurlos verloren.
- **Zugriff endet, während du schreibst:** Entzieht der Eigentümer die Freigabe (oder fällt sie auf „Lesen“, oder
  der Admin schaltet Teilen ab), erscheint ein Dialog mit deinem letzten Text zum Kopieren. Alte Links auf Seiten
  ohne Zugriff zeigen „Kein Zugriff auf diese Seite“ mit „Erneut versuchen“ und „Zu „Mit mir geteilt““.

**Kommentare** hängen an einem Block und bleiben dezent: Am Rand steht nur eine kleine Zahl (💬 2), und zwar nur,
solange es offene Unterhaltungen gibt. Kommentieren geht über das Block-Menü (**⋮⋮** links neben dem Block →
„Kommentieren“, oder Strg/⌘ + / → „Kommentieren“); beim Überfahren eines Blocks erscheint außerdem ein kleiner Knopf 💬+ (auf Touch-Geräten bei schreibgeschützten Seiten nach dem Antippen).
Die Unterhaltung öffnet sich in einer Seitenleiste rechts (auf dem Handy von unten). Dort antwortest du, bearbeitest
oder löschst eigene Kommentare (der Eigentümer der Seite darf alle löschen) und schließt eine Unterhaltung mit
**„✓ Erledigt“** ab – sie klappt zu und verschwindet; der Schalter **„Erledigte zeigen“** holt sie zurück, „Wieder
öffnen“ macht sie wieder aktiv. „💬 3“ im Seitenkopf öffnet alle Unterhaltungen der Seite; ein kleiner Punkt zeigt
Ungelesenes. Bearbeiten und Löschen eines Kommentars stehen in seinem ⋯-Menü; der Eigentümer findet alle
Unterhaltungen auch im Seitenmenü **⋯** → „Kommentare“ (mit Anzahl der erledigten). Kommentare sind Klartext (höchstens 2000 Zeichen, Zeilenumbrüche erlaubt; Links werden erkannt), höchstens
30 Kommentare pro Minute. Auch auf eigenen, nicht geteilten Seiten kannst du kommentieren – als Notiz an dich selbst.
Wird ein Block gelöscht, bleibt seine Unterhaltung als „Block entfernt“ in der Liste. Löschst du den ersten Kommentar
einer Unterhaltung, auf den andere geantwortet haben, bleiben die Antworten stehen und dein Kommentar erscheint als
„Kommentar gelöscht“; der Eigentümer der Seite kann die ganze Unterhaltung löschen (mit Rückfrage).

**Für den Admin** (Admin-Bereich → Allgemein → „Teilen“): **Teilen erlauben** (Standard an; aus = alle Freigaben
wirken sofort nicht mehr, bleiben aber gespeichert) und **Nur innerhalb gemeinsamer Gruppen** (Standard aus;
Personensuche und Teilen nur mit Konten, die mit einem eine Gruppe gemeinsam haben; wirkt nur auf neue Freigaben –
bestehende bleiben, wenn du es später einschaltest). **Suche nach Anmeldename** (Standard an): Personensuche, Teilen
und Chats finden ein Konto auch über den genau eingegebenen Anmeldenamen – nie über Teile davon. Aus: nur über
Anzeigenamen, öffentlichen Namen oder Handle; dann lässt sich nicht ausprobieren, welche Anmeldenamen es gibt, aber
Konten ohne eigenen Anzeigenamen findet man nur noch über ihren öffentlichen Namen. Auch Teilen und „Chat beginnen“
nehmen einen Anmeldenamen dann nur noch für Personen, mit denen man schon chattet bzw. an die man schon geteilt hat.
Grenze: Wer mit einem Konto chatten darf, erfährt beim Anlegen eines Direkt-Chats technisch dessen Anmeldenamen (die
Chat-Schlüssel hängen daran), auch wenn die Oberfläche ihn nicht zeigt; einschränken lässt sich das nur mit „Nur
innerhalb gemeinsamer Gruppen“. Gruppen aus LDAP oder SSO übernimmt Saga bei der Anmeldung:
Ändert sich die Mitgliedschaft dort, gilt das für Freigaben an Gruppen erst ab der nächsten Anmeldung des Kontos.
Das Benutzer-Detail zeigt nur
die Anzahl der Freigaben, keine Inhalte. Wird ein Konto gelöscht, verschwinden seine Freigaben und die an das Konto;
seine Kommentare auf fremden Seiten bleiben als „Gelöschtes Konto“ stehen. Wird eine Gruppe gelöscht, enden die
Freigaben an sie.

### Mit anderen Saga-Instanzen teilen (Föderation)

Mehrere Saga-Server (z. B. deiner und der eines Vereins) lassen sich verbinden. Danach teilt man eine Seite auch mit
**name@server** – mit einer Person dort (über ihren öffentlichen Namen, Abschnitt „Seiten veröffentlichen“) oder mit
einer Gruppe dort (**gruppe@server**). Die Inhalte bleiben immer auf dem Server des Eigentümers: Die andere Person
liest, kommentiert und bearbeitet über ihren eigenen Saga-Server, der im Hintergrund beim Eigentümer-Server nachfragt.
Welche Rolle sie hat, entscheidet immer der Eigentümer-Server – Entzug wirkt sofort. Alles läuft über den normalen
HTTPS-Port, es gibt keinen zusätzlichen Dienst.

**Verbinden (Admins beider Server):**
1. Admin-Bereich → **Föderation** → „Föderation einschalten“ (Standard: aus). Dort stehen eure Adresse und euer
   **Fingerprint** (der öffentliche Schlüssel dieses Servers in Kurzform).
2. Server A: **„Einladungscode erzeugen“** – Adresse und Code an den Admin von Server B geben (der Code gilt 24 Stunden
   und nur einmal).
3. Server B: unter „Mit einer Instanz verbinden“ Adresse und Code eintragen → Saga zeigt den Fingerprint von A. Stimmt
   er mit dem überein, den A genannt hat (am besten auf einem zweiten Weg vergleichen), → „Fingerprint stimmt –
   verbinden“.
4. Server A: Die Anfrage steht unter „Verbundene Instanzen“ mit dem Fingerprint von B → **Bestätigen**. Ab jetzt sind
   beide verbunden. War B gerade nicht erreichbar, dort „Status prüfen“.

**Trennen** (jede Seite, jederzeit) wirkt sofort: alle Freigaben an Personen und Gruppen des anderen Servers enden,
Seiten von dort verschwinden. Das **Prüfprotokoll** zeigt Verbindungen, Freigaben über Servergrenzen und abgewiesene
Anfragen – nie Inhalte. Interne Adressen (192.168.x, 10.x …) erreicht Saga nur, wenn sie unter Allgemein →
„Freigegebene interne Hosts“ stehen; andere Server verbinden sich nur über https.

**Teilen:** Im Teilen-Dialog `name@server` (oder `@name@server`) eingeben – Saga fragt den verbundenen Server, ob es die
Person bzw. Gruppe gibt, und zeigt sie mit Herkunft an („Bert (bert@verein.example)“). Mit Servern ab 2.3 findest du
Personen dort auch über ihren Anzeigenamen (Adressbuch) – dann geht Teilen auch an Personen ohne öffentlichen Namen und
ohne eigenen öffentlichen Namen (über eine zufällige, feste Kennung, nie den Anmeldenamen). Mit älteren Servern brauchst
du einen öffentlichen Namen (Einstellungen → Profil). Personen anderer Server erscheinen in „Mit mir geteilt“, in Kommentaren und
Benachrichtigungen immer mit `@server`, damit niemand mit einem gleichnamigen Konto hier verwechselt wird. Ist „Teilen
nur innerhalb gemeinsamer Gruppen“ an, geht Teilen mit anderen Servern nicht – außer mit Servern, für die der Admin die
Ausnahme eingeschaltet hat (siehe unten).

**Geteilt bekommen:** Seiten anderer Server stehen in **„Mit mir geteilt“** (mit `name@server`), öffnen sich im
normalen Editor und lassen sich je nach Rolle lesen, kommentieren und bearbeiten (Titel und Inhalt; bei
gleichzeitigem Bearbeiten greift der bekannte Konflikt-Hinweis). Bilder kommen über den eigenen Server. Mit Servern
vor 2.3 brauchst du dafür einen öffentlichen Namen. Benachrichtigungen („hat eine Seite mit dir geteilt“, „hat geantwortet“) kommen auch
über Servergrenzen – ohne Kommentartext.

**Protokoll 2 und Funktionen je Server (ab 2.3):** Verbundene Server mit Saga 2.3 handeln beim Verbinden (und danach
alle 6 Stunden) aus, was beide können; Server mit 2.1/2.2 bleiben ganz normal verbunden (Teilen, Kommentare,
Benachrichtigungen wie bisher). Unter **Admin → Föderation → „Funktionen je Instanz“** stehen je verbundenem Server
Protokoll, gemeinsame Fähigkeiten und die Schalter:
- **Chat** (Direkt-Chats über Servergrenzen, siehe unten) und **Anrufe** – Standard an.
- **Adressbuch mit dieser Instanz teilen** – Standard an. Personen dort finden Personen von hier dann über den
  Anzeigenamen (Chat- und Teilen-Suche, „Anna Berg · b.example“). Übertragen werden nur Anzeigename, Profilbild und eine
  zufällige, feste Kennung (`~…@server`) – nie Anmeldenamen, E-Mail-Adressen oder Gruppen. Optional nur Personen aus
  bestimmten Gruppen. Konten ohne Anzeigenamen, deaktivierte Konten und alle, die unter Einstellungen → Profil →
  „In Adressbüchern verbundener Server erscheinen“ widersprechen, erscheinen nie. Abschalten oder Trennen löscht das
  Adressbuch auf beiden Seiten sofort.
- **Ausnahme von „Teilen nur innerhalb gemeinsamer Gruppen“** – Standard aus. Ist die Beschränkung (Allgemein) an,
  sind Freigaben, Adressbuch und Chats mit anderen Servern gesperrt; mit der Ausnahme sind sie für diesen Server erlaubt.
Ereignisse zwischen den Servern gehen sofort raus („Express“, höchstens 5 s Wartezeit, `FED_EXPRESS_TIMEOUT`); ist der
andere Server nicht erreichbar, wartet das Ereignis im Ausgangskorb und wird in der richtigen Reihenfolge nachgeliefert
(bis zu 3 Tage). Für Skripte gibt es im Admin-Bereich `GET /api/federation` und
`PUT /api/federation/peers/{id}` (`{"chat": false, …}`, Admin-Sitzung und Kopfzeile `X-CSRF-Token`).

**Chats und Anrufe über Servergrenzen (ab 2.3, beide Server 2.3):** In den Chats unter **„+ Neu“** den Namen eintippen
– Personen verbundener Server erscheinen mit Herkunft („Bert Gast · verein.example“). Ein Klick beginnt den
Direkt-Chat; bei der anderen Person erscheint er als **Nachrichtenanfrage** oben in der Liste – ohne Benachrichtigung,
ohne Push und ohne Klingeln, bis sie **annimmt**. Sie kann auch **ablehnen** oder **sperren** (die Person oder gleich
den ganzen Server); das erfährt die andere Seite nicht. Gesperrte stehen unter „Chats & Geräte“ und lassen sich dort
entsperren. Nachrichten bleiben Ende-zu-Ende-verschlüsselt; die Server sehen nur verschlüsselte Daten.
- Der Server der Person, die den Chat beginnt, ist sein **Heim**: Er legt die Reihenfolge fest und verteilt Nachrichten,
  Löschen, „Automatisch löschen nach …“ und den KI-Schalter. Ist er kurz nicht erreichbar, wartet eine Nachricht beim
  eigenen Server („⏳ wird zugestellt“) und geht später in der richtigen Reihenfolge raus (bis zu 3 Tage, sonst
  „⚠ nicht zugestellt“ mit „Erneut senden“).
- **Anhänge** bleiben beim Server der sendenden Person; die andere Seite holt sie beim Öffnen (Vorschaubilder gleich).
- **Sicherheitsnummer** und „Als überprüft markieren“ funktionieren wie in lokalen Chats. Ändert sich der Schlüssel der
  anderen Person, erscheint eine Warnung, bis du sie bestätigst; war sie als „überprüft“ markiert, ist Senden gesperrt,
  bis du die Nummer erneut verglichen hast.
- **KI im Chat** ist in solchen Chats aus, bis jemand sie einschaltet – alle sehen das als Hinweis im Chat.
- **Anrufe** gehen aus angenommenen Direkt-Chats wie gewohnt; jede Seite nutzt dabei ihren eigenen TURN-Server.
- **Trennen** der Server macht solche Chats schreibgeschützt (der Verlauf bleibt lesbar) und beendet laufende Anrufe;
  wird ein Konto gelöscht, verschwinden seine Direkt-Chats auch auf dem anderen Server.
- Ältere Apps zeigen solche Chats nur mit dem Hinweis „bitte App aktualisieren“.

**Seiten anderer Server vollständig (ab 2.3, beide Server 2.3):** Geteilte Seiten anderer Server lassen sich wie
eigene Seiten nutzen – je nach Rolle, die immer der Server der Seite prüft:
- **Datenbanken** öffnen, filtern, sortieren, gruppieren und blättern (auch große Datenbanken); mit „Bearbeiten“ Werte,
  Spalten und Ansichten ändern und **Einträge anlegen**. Relationen auf andere geteilte Datenbanken desselben Servers
  funktionieren; Verweise auf Seiten, die nicht mit dir geteilt sind, fallen weg.
- **Unterseiten anlegen** und innerhalb des geteilten Bereichs **verschieben** (gleiche Freigaben, wie oben).
- **Bilder und Dateien hochladen** (Editor, Symbol, Titelbild): Sie liegen beim Server der Seite und zählen beim
  Eigentümer. Für jede Person eines anderen Servers gilt dort zusätzlich eine eigene Grenze (`FED_UPLOAD_QUOTA_MB`,
  Standard 200 MB). Gleich nach dem Hochladen sieht nur die hochladende Person die Datei, nach dem Speichern alle mit
  Zugriff.
- **Versionsverlauf** (mit „Bearbeiten“) und **Export** (Markdown, mit Unterseiten als ZIP).
- **„Wer gerade hier ist“ und Live-Aktualisierung:** Solange die Seite offen ist, meldet dein Server ein kurzes Abo beim
  Server der Seite an (läuft nach 90 Sekunden ohne Erneuerung aus, `FED_WATCH_TTL`). Darüber kommen Änderungen,
  Anwesenheit und Kommentar-Zähler – ohne Inhalte. Neue oder verschobene Unterseiten in geteilten Bereichen
  aktualisieren „Mit mir geteilt“ von selbst.
- Nicht über Servergrenzen: löschen, archivieren, veröffentlichen, Freigaben verwalten, Rückverweise, KI auf der Seite.
Mit Servern 2.1/2.2 bleibt es bei Lesen, Kommentieren und Bearbeiten von Titel und Inhalt; neue Funktionen melden
dann „Der Server … kann das noch nicht“. Wer seinen öffentlichen Namen ändert oder sein Konto löscht, verliert Freigaben
anderer Server (sie werden dort entfernt); der alte Name wird für andere Konten gesperrt.

**Gruppen und Seiten-Chats über Servergrenzen (ab 2.3, alle beteiligten Server 2.3):**
- **Freie Gruppe:** In „+ Neu“ → „+ Gruppe mit mehreren Personen …“ lassen sich auch Personen verbundener Server
  auswählen. Der eigene Server wird das **Heim** der Gruppe; bei den anderen erscheint sie als **Nachrichtenanfrage**
  (Annehmen, Ablehnen oder die einladende Person bzw. ihren Server sperren). Admins der Gruppe fügen Personen hinzu
  oder entfernen sie – auch von einem anderen Server aus, die Änderung läuft immer über das Heim. Jede Änderung
  erscheint für alle als Hinweis im Chat mit Herkunft („Anna Berg (a.example) hat Bert (b.example) hinzugefügt“).
- **Seiten-Chat:** Ist eine Seite mit Personen oder Gruppen anderer Server geteilt, gehören sie zum Seiten-Chat (der
  Server der Seite ist das Heim). Mitglieder einer Gruppe eines anderen Servers meldet nur dieser Server – und nur, wenn
  die Gruppe dort Ziel einer Freigabe ist. Den Chat öffnest du auch von einer fremden Seite aus („💬 Chat“). Ein
  bestehender Seiten-Chat wird dabei auf das neue Format umgestellt; ältere Nachrichten bleiben für alle bisherigen
  Mitglieder lesbar, die KI ist danach aus.
- Personen eines dritten Servers, mit dem dein Server nicht verbunden ist, sind trotzdem dabei: Schlüssel und Anhänge
  kommen über das Heim, deine App prüft die Schlüssel selbst (Sicherheitsnummer, Warnung bei Wechsel).
- **Trennen:** Trennt das Heim die Verbindung zu einem Server, sind dessen Personen nicht mehr Mitglied (Hinweis im
  Chat); auf dem getrennten Server ist der Chat schreibgeschützt.

**Für Admins: Überblick, Datenschutz, Fehlerbilder**

*In Kurzform:* Föderation einschalten → Einladungscode erzeugen → der andere Admin verbindet sich und vergleicht den
Fingerprint → Bestätigen. Danach unter **„Funktionen je Instanz“** je Server festlegen, was erlaubt ist: **Chat**,
**Anrufe**, **Adressbuch mit dieser Instanz teilen** (optional nur bestimmte Gruppen) und die **Ausnahme von „Teilen nur
innerhalb gemeinsamer Gruppen“**. Jede Änderung wirkt sofort; „Trennen“ beendet alles mit diesem Server.

*Datenschutz – was ein verbundener Server von hier erfährt:*
- Beim Teilen und Kommentieren: öffentlicher Name bzw. eine zufällige, feste Kennung (`~…`) und der Anzeigename der
  handelnden Person, die Gruppen, die er selbst als Ziel einer Freigabe genannt hat, und die Inhalte der Seiten, die mit
  Personen dort geteilt sind. **Nie** Anmeldenamen, E-Mail-Adressen, Passwörter oder andere Gruppen.
- Im Adressbuch (nur wenn der Schalter an ist): Anzeigename, Profilbild-Stand, Kennung und – falls gesetzt – der
  öffentliche Name. Wer unter Einstellungen → Profil → Sichtbarkeit „In Adressbüchern verbundener Server erscheinen“ ausschaltet,
  verschwindet dort sofort; die anderen Server löschen dann auch den gespeicherten Namen, sofern die Person bei ihnen
  nirgends vorkommt (Kommentare und Chat-Verläufe behalten ihn).
- Chats und Anrufe: nur verschlüsselte Daten und die Kennungen der Beteiligten – Inhalte sieht kein Server.
- **Trennen** löscht Freigaben, Adressbuch, Schlüssel-Zwischenspeicher, wartende Ereignisse und Namen von Personen des
  anderen Servers, soweit sie hier nicht mehr vorkommen.
- Weise die Nutzerinnen und Nutzer in eurer Datenschutzerklärung darauf hin, mit welchen Servern ihr verbunden seid und
  dass Anzeigenamen dorthin übertragen werden (Adressbuch).

*Schutz vor einem fehlerhaften oder böswilligen Server:* Jede Anfrage und Antwort ist signiert; Saga prüft Absender,
Reihenfolge und Signaturen selbst, bremst Fluten je Server (Anfragen, Ereignisse, Nachrichten, Namenssuche, Hochladen)
und lässt einen langsamen Server höchstens ein paar Hintergrund-Aufträge belegen – die anderen Server merken davon
nichts. Was abgewiesen wurde, steht im **Prüfprotokoll** (ohne Inhalte).

*Fehlerbilder:*

| Meldung / Eintrag im Prüfprotokoll | Bedeutung und was zu tun ist |
|---|---|
| „Adresse nicht erlaubt (interne Adresse …)“ | Der andere Server hat eine interne Adresse: unter Allgemein → „Freigegebene interne Hosts“ eintragen |
| „keine Saga-Instanz mit Föderation“ / „nicht erreichbar“ | Föderation dort aus, Adresse falsch, Zertifikat/Proxy-Problem – Adresse im Browser prüfen, dann „Status prüfen“ |
| „Fingerprint geändert“ beim Verbinden | Der Server meldet einen anderen Schlüssel als erwartet – **nicht** verbinden, mit dem anderen Admin klären |
| „Keine Zusatzfähigkeiten“ / Protokoll 1 | Der andere Server hat 2.1/2.2: Teilen und Kommentare gehen, Chats, Adressbuch & Co. erst nach seinem Update |
| „Rückfall auf Protokoll 1“ | Ein Server mit Protokoll 2 meldet plötzlich Protokoll 1 (ältere Version zurückgespielt – oder ein Angriff). Chats mit ihm ruhen, wartende Ereignisse bleiben im Ausgangskorb, bis er wieder Protokoll 2 meldet |
| „Gegenseite bremst (zu viele Anfragen)“ | Der andere Server bremst uns (zu viele Anfragen): Saga wartet die genannte Zeit und stellt dann alles zu |
| `event.stuck` / `event.dropped` | Ein Ereignis wird wiederholt abgewiesen bzw. nach 3 Tagen verworfen – meist Versionsunterschied oder Fehler beim anderen Server |
| `sig.rejected` / `sig.replay` | Anfrage mit falscher Signatur bzw. wiederholt (Uhrzeit beider Server prüfen – mehr als 5 Minuten Abweichung genügt) |
| `chat.forged`, `chat.badsig`, `chat.replay`, `chat.reorder`, `chat.keymismatch` | Der andere Server hat gefälschte, falsch signierte, wiederholte oder umsortierte Chat-Daten geschickt – abgewiesen. Häufen sie sich, Verbindung prüfen bzw. trennen |
| `chat.gap` | Es fehlten Nachrichten – sie wurden beim Heim nachgeholt (bei einem gesunden Server selten) |
| `chat.rate` | Flut von einem Server gebremst (Nachrichten, Anfragen, Mitgliederlisten, Namensauflösung) – nichts geht verloren, es kommt später |
| `chat.cache` | Zwischenkopien fremder Anhänge über der Grenze (`FED_CHAT_CACHE_MB`) – die am längsten unbenutzten wurden entfernt und werden bei Bedarf neu geholt |

### Benachrichtigungen und Live-Aktualisierung

Saga hält das Dashboard und offene Seiten auf dem neuesten Stand – ohne Neuladen.

- **Glocke** oben rechts (Dashboard und Seiten): Die Zahl nennt ungelesene Benachrichtigungen, ein Klick öffnet die
  Liste (auf dem Handy von unten). Eine Benachrichtigung bekommst du, wenn jemand eine Seite mit dir teilt oder deine
  Rolle ändert, wenn jemand deine Seite kommentiert, wenn jemand in einer Unterhaltung antwortet, an der du beteiligt
  bist, und wenn ein Admin eine Veröffentlichung von dir zurückzieht – nie für deine eigenen Aktionen. Mehrere
  Kommentare derselben Unterhaltung innerhalb von 10 Minuten fasst Saga zusammen („3 neue Antworten in einer
  Unterhaltung“). Ein Klick öffnet die Seite (bei Kommentaren gleich die Unterhaltung) und markiert den Eintrag als
  gelesen; **„Alle gelesen“** markiert alles. Titel und Kommentar-Auszug stehen nur da, solange du Zugriff hast – nach
  einem Entzug zeigt der Eintrag „Kein Zugriff mehr“. Benachrichtigungen bleiben 90 Tage gespeichert.
- **Einstellungen → Mitteilungen → Worüber?:** jede Art einzeln an- oder abschalten.
- **Wer gerade hier ist:** Haben andere die Seite offen, stehen ihre Anfangsbuchstaben im Seitenkopf („Bert ist auch
  hier“); ein Ring bedeutet „Bert bearbeitet gerade“.
- **Die Seite ändert sich, während du sie offen hast:** Ohne ungespeicherte Änderungen lädt Saga die neue Fassung still
  nach (Scroll-Position und Schreibmarke bleiben, so gut es geht). Schreibst du gerade selbst, erscheint stattdessen
  „Anna hat diese Seite geändert“ mit **Neu laden**; speicherst du trotzdem, greift der bekannte Konflikt-Hinweis.
- Kommentare, die Punkte für Ungelesenes, „Mit mir geteilt“ und „💬 n“ am Knopf „Seiten“ aktualisieren sich ebenfalls
  sofort.
- Ohne Live-Verbindung (Proxy puffert, mehr als 5 offene Tabs desselben Kontos) fragt Saga alle 60 Sekunden nach.
  Für den Reverse Proxy siehe Abschnitt 3; der Admin-Bereich zeigt unter Allgemein die Zahl aktiver Live-Verbindungen.

### Chats (Ende-zu-Ende-verschlüsselt)

Knopf **„Chats“** im Kopf von Dashboard und Seiten (mit Zahl ungelesener Nachrichten) öffnet die Chats in einem eigenen
Tab. Alle Nachrichten, Anhänge und die Namen freier Gruppen werden **auf deinen Geräten** verschlüsselt – der Server
speichert nur verschlüsselte Daten. Auch der Admin kann keine Inhalte lesen.

- **Einrichten (einmal je Konto):** Beim ersten Öffnen erzeugt Saga deine Schlüssel und zeigt einen
  **Wiederherstellungsschlüssel** (32 Zeichen, z. B. `ABCD-EFGH-…`). Schreibe ihn ab oder speichere ihn im
  Passwort-Manager („Kopieren“, „Als Datei speichern“) und bestätige die letzten vier Zeichen. Ohne ihn und ohne ein
  anderes eingerichtetes Gerät sind deine Nachrichten verloren – auch der Admin kann sie nicht wiederherstellen.
- **Neues Gerät oder neuer Browser:** entweder **„Mit anderem Gerät bestätigen“** – auf einem Gerät, auf dem die Chats
  schon laufen, erscheint die Anfrage mit einem 20-stelligen Code (vier Fünfergruppen); stimmt er vollständig mit dem Code auf dem neuen Gerät
  überein, bestätigen – oder den **Wiederherstellungsschlüssel eingeben**. Danach liest das neue Gerät auch den bisherigen Verlauf.
  Wer beides nicht mehr hat, kann **neu beginnen** (neue Schlüssel; alte Nachrichten sind dann nicht mehr lesbar).
  Dafür fragt Saga nach deinem Passwort; bei SSO-Konten meldest du dich kurz neu an (danach 5 Minuten Zeit).
- **Unterhaltungen:** Im Web steht die Liste auf breiten Bildschirmen als Abschnitt **„Chats“** in der Seitenleiste (links), die
  Unterhaltung hat die ganze Breite; auf dem Handy bleibt sie eine eigene Liste. **„+ Neu“** → Person suchen (kurze Namen wie „hd“ genau, sonst ab 3 Zeichen auch Teile) für einen **Direkt-Chat**, eine eigene Gruppe für einen
  **Gruppen-Chat** (Mitglieder folgen der Gruppe, auch aus LDAP/SSO) oder „Gruppe mit mehreren Personen“ für eine
  **freie Gruppe** (der Ersteller lädt ein und entfernt; der Name ist verschlüsselt). Auf geteilten Seiten öffnet
  **„💬 Chat“** im Seitenkopf den **Seiten-Chat** mit allen, die die Seite sehen dürfen – ändern sich die Freigaben,
  ändern sich die Mitglieder. Wer neu dazukommt, sieht nur Nachrichten ab dem Beitritt; wer geht, bekommt nichts Neues.
- **Schreiben:** Enter sendet, Umschalt+Enter macht eine neue Zeile. 📎 hängt Bilder oder Dateien an (verschlüsselt,
  höchstens so groß wie Datei-Anhänge sonst); **@** verlinkt eine Seite – andere sehen den Titel nur, wenn sie die Seite
  selbst sehen dürfen. Bilder erscheinen im Verlauf als kleines Vorschaubild (beim Senden erzeugt, ebenfalls verschlüsselt);
  das Original lädt erst beim Antippen. Geladene Bilder hält der Browser verschlüsselt vor (bis 200 MB, beim Abmelden
  geleert). Über „⋯“ an einer Nachricht: **Antworten**, Text kopieren, eigene Nachricht **für alle löschen**.
  „tippt …“ und neue Nachrichten erscheinen sofort (Live-Kanal).
- **Chat-Menü (⋯ oben):** **Sicherheitsnummer** (60 Ziffern, auf beiden Seiten gleich – persönlich oder per Anruf
  vergleichen und „Als überprüft markieren“; ändert sie sich, warnt der Chat), Mitglieder, **Stummschalten**
  (keine Benachrichtigung, zählt nicht als ungelesen), **Nachrichten automatisch löschen nach** 1 Stunde … 1 Jahr
  (gilt für neue Nachrichten), freie Gruppe umbenennen oder verlassen. Die Lupe sucht in den geladenen Nachrichten – nur auf
  diesem Gerät.
- **Archivieren und löschen:** im Chat-Menü (⋯) oder per Rechtsklick bzw. langem Antippen in der Chatliste.
  **Archivieren** schiebt den Chat in den Bereich **„Archiviert“** unten in der Liste – er zählt nicht mehr als
  ungelesen und kommt mit der nächsten Nachricht von selbst zurück (stummgeschaltete bleiben im Archiv). **Chat
  löschen …** fragt: **Nur für mich** – der Verlauf verschwindet nur bei dir, auf allen deinen Geräten (die Schlüssel
  dafür löscht der Server); ein Direkt-Chat verschwindet aus der Liste, bis eine neue Nachricht kommt, andere Chats
  werden archiviert; eine freie Gruppe kannst du dabei auch verlassen. **Für alle** – Direkt-Chat (beide Personen) und
  freie Gruppe (ihre Admins): der Chat ist samt Nachrichten, Anhängen und Anrufen für alle weg, die anderen sehen
  „Name hat den Chat gelöscht“. Gruppen-Chat (Saga-Admins) und Seiten-Chat (wem die Seite gehört): nur der Verlauf wird
  gelöscht, der Chat bleibt. Beides lässt sich nicht rückgängig machen; wer Nachrichten schon gesehen hat, kann Kopien
  haben. Schnittstelle für Apps: `docs/APP-API-CHAT.md`.
- **⚙ Chats & Geräte:** Liste der Geräte mit Zugriff, Geräte entfernen (bekommen sofort nichts mehr), neuen
  Wiederherstellungsschlüssel erzeugen (der alte gilt dann nicht mehr).
- **Gelesen und online (ab 2.4):** Eigene Nachrichten zeigen **✓** (beim Server angekommen) und **✓✓**, sobald das
  Gegenüber sie gelesen hat; in Gruppen zählt der Haken mit, ein Klick zeigt **„Gelesen von“** mit Zeit. Im Kopf eines
  Direkt-Chats steht **„online“** bzw. **„zuletzt online vor …“** (auf 5 Minuten gerundet), in der Liste ein grüner Ring.
  Beides ist standardmäßig an und unter **„⚙ Chats & Geräte“ → Datenschutz** getrennt abschaltbar – gegenseitig: Wer
  Gelesen-Bestätigungen bzw. den Online-Status abschaltet, sieht sie bei anderen auch nicht. Die Bestätigung ist
  Ende-zu-Ende-verschlüsselt (der Server sieht nur, dass es eine gibt), der Online-Status gilt nur für Personen, mit
  denen du einen Chat hast. Über Servergrenzen geht beides, wenn beide Server 2.4 haben.
- Benachrichtigung „Neue Nachricht von Name“ – ohne Inhalt; abschaltbar unter Einstellungen → Mitteilungen → Worüber?.

**Admin:** Allgemein → „Chats“: **Chats erlauben** (Standard an) und **Nachrichten höchstens aufbewahren (Tage)** – ältere
Nachrichten und Anhänge löscht der Server stündlich, auch wenn ein Chat eine längere Frist hat. Beim Benutzer stehen nur
Anzahlen (Chats, Geräte). Konto löschen entfernt Schlüssel, Geräte, Mitgliedschaften, gesendete Nachrichten und Anhänge;
Direkt-Chats mit dem Konto verschwinden ganz. Grenzen: 64 KB je Nachricht, 60 Nachrichten je Minute, 10 Geräte je Konto,
50 Mitglieder je Chat, **Speicher für Chat-Anhänge je Konto** (Standard 4096 MB, `CHAT_QUOTA_MB`) und **Größte Datei
im Chat** (Standard 500 MB, `VIDEO_MAX_MB`) – beides im Admin unter „Chats“ änderbar. Kein zusätzlicher Port.

**Anhanggrößen:** Zwei Grenzen wirken zusammen. Bis `ATTACH_MAX_MB` (Standard 10 MB, nur per Umgebungsvariable, wirkt
nach einem Neustart; der Admin zeigt den aktuellen Wert unter „Chats“ nur an) gehen Anhänge im alten Format, das alle
Apps können – in Chats mit anderen Saga-Servern höchstens 10 MB. Größere Dateien und Videos gehen bis **Größte Datei im
Chat** im Blockformat `saga-file/v2` (Videos ab 2.4, andere Dateien ab 2.5) mit fortsetzbarem Upload und werden beim
Empfänger als Strom gespeichert. `ATTACH_MAX_MB` hoch zu setzen ist dafür nicht nötig.

**Moderne Chats (Stufe 3, ab 2.5 Standard an):** Admin → Allgemein → „Chats“ → **Moderne Chats (Stufe 3) – Standard an**.
Damit gibt es in allen Chats Reaktionen, Bearbeiten, Sprachnachrichten und Systemzeilen; Chats laufen über Handles
statt Anmeldenamen, und lokale Gruppen nehmen Personen anderer Saga-Server auf. Beim Update auf 2.5 passiert:
- Installationen, die die Einstellung nie gespeichert haben (also auch alle frischen), haben sie **an**. Wer sie
  ausdrücklich ausgeschaltet und gespeichert hat, behält „aus“.
- **Neue Chats** entstehen gleich in Stufe 3. **Bestehende Chats** stellt der Server stündlich um (je Chat einzeln,
  nichts wird neu verschlüsselt, der Verlauf bleibt lesbar), sobald alle aktiven App-Geräte (letzte 30 Tage) der
  Mitglieder Saga 2.5 haben. Browser halten nie auf, Konten ohne eingerichteten Chat auch nicht.
- Spätestens nach **„Bestehende Chats spätestens umstellen nach (Tagen)“** (Standard 90, gezählt ab dem ersten Lauf mit
  eingeschalteter Stufe 3) stellt der Server trotzdem um: Apps 2.3/2.4 lesen weiter und zeigen „Sicherheitsnummer bitte
  neu prüfen“, noch ältere Apps zeigen „Bitte die App aktualisieren“ – nach dem Update ist alles da. Nur Konten, deren
  Geräte alle älter als 2.3 sind (kein Handle-Zertifikat), halten einen Chat weiter auf.
- Wo es hängt, zeigt Admin → Benutzer → Chats („Chat-Stufe 3“). Ausschalten stellt umgestellte Chats nicht zurück.

**Videos (2.4):** Videos zeigen im Verlauf ein Poster mit Dauer und spielen per Streaming (Spulen ohne Komplett-Download).
Poster, Dauer und Abmessungen erzeugt das sendende Gerät; der Server sieht davon nichts und wandelt nie um (bei
Ende-zu-Ende-Verschlüsselung ginge das ohnehin nicht). Vom Handy gehen Videos standardmäßig „optimiert 720p“, „Original“
ist wählbar. Videos über `ATTACH_MAX_MB` gehen im Blockformat `saga-file/v2` mit fortsetzbarem Upload (Teile bis 8 MB –
die Proxy-Grenze aus Abschnitt 3 reicht); ältere Apps zeigen sie als Anhang mit dem Hinweis „Mit Saga 2.4 öffnen“.
Laufende Uploads zählen beim Speicher mit und verfallen nach 24 Stunden. Über Servergrenzen holt der eigene Server große
Videos nur bereichsweise beim Server des Absenders (Zwischenkopie, `FED_CHAT_CACHE_MB`); mit Servern auf Saga 2.3 gehen
nur Anhänge bis `ATTACH_MAX_MB`.

**Technik (Format v1):** nur libsodium (Browser: libsodium.js, mitgeliefert unter `static/vendor/libsodium`). Je Konto
ein Identitätsschlüssel (Ed25519) und ein Backup-Schlüssel (X25519), je Gerät X25519 + Ed25519, vom Identitätsschlüssel
signiert. Jede Nachricht: zufälliger Schlüssel, XChaCha20-Poly1305 (`crypto_aead_xchacha20poly1305_ietf`), der Schlüssel
mit `crypto_box_seal` für jedes Gerät und den Backup-Schlüssel jedes Mitglieds versiegelt, vom Gerät signiert
(`crypto_sign_detached`). Das Schlüssel-Bündel auf dem Server ist mit einem per `crypto_pwhash` (Argon2id) aus dem
Wiederherstellungsschlüssel abgeleiteten Schlüssel verschlüsselt. Genaues Format: Kopf von `saga/chat.py`; Testvektoren
für eigene Clients: `tests/chat_vectors.json` (prüfen mit `python3 tools/chat_vectors.py check` bzw.
`node tools/chat_vectors.mjs`). Die privaten Schlüssel liegen im Browser in IndexedDB; im privaten Fenster gehen Chats nicht.

### Kontakte (Adressbuch)

Ab Saga 2.6 hat jede Person ihr eigenes **Adressbuch**: die Menschen, mit denen du zu tun hast, mit Telefonnummern,
E-Mail-Adressen und deinen eigenen Notizen zur Anrede. Nicht zu verwechseln mit dem Schalter „Adressbuch mit dieser
Instanz teilen“ bei der Föderation – der regelt nur, ob Personen anderer Server euch über den Namen finden.

- **Wo:** im Web unter Einstellungen › Arbeitsbereich › **Kontakte** (direkt per Adresse mit `?settings=contacts`),
  in der App für iPhone und iPad unter Einstellungen › **Kontakte** (die Mac-App zeigt die Web-Oberfläche), unter Android unter Einstellungen › Daten &
  Dienste › **Kontakte**, in der Linux-App unter Einstellungen › **Kontakte**. Die Apps zeigen den Eintrag nur, wenn
  der Server das Adressbuch schon kennt.
- **Was von selbst entsteht:** Jede Person, mit der du einen gemeinsamen Chat hast (Direkt-Chat oder freie Gruppe,
  auch auf einem anderen Saga-Server), steht automatisch in deinem Adressbuch – bei einer Nachrichtenanfrage erst, wenn
  sie angenommen ist. Die **Saga-Adresse** (die feste Kennung der Person im Chat, z. B. `~k3m5…`) stammt aus diesem
  Chat und lässt sich weder ändern noch einzeln entfernen. Mit **Nachricht** schreibst du der Person direkt.
- **Eigene Kontakte:** **Neuer Kontakt** legt einen Eintrag für jemanden ohne Saga an, etwa die Hausarztpraxis – mit
  Namen und mindestens einer Telefonnummer oder E-Mail-Adresse. Jede Nummer und jede Adresse bekommt eine Art (Mobil,
  Privat, Arbeit, Sonstige). Saga-Adressen kannst du nicht selbst eintragen; sie entstehen nur aus einem gemeinsamen
  Chat. Je Kontakt gehen bis zu 10 Nummern und 10 Adressen, je Konto bis zu 2000 selbst angelegte Kontakte. Ein Klick
  auf eine Nummer öffnet die Telefon-App, ein Klick auf eine Adresse das Mailprogramm.
- **Telefonnummern und Landesvorwahl:** Saga speichert Nummern im internationalen Format **E.164**: Pluszeichen,
  Landesvorwahl und Nummer ohne die führende Null, z. B. `+49 170 1234567`. Leerzeichen, Striche und Klammern darfst du
  mittippen. Für Nummern mit einer Null vorn (z. B. `0170 1234567`) braucht Saga die **Landesvorwahl** (49 für Deutschland, 43 für
  Österreich, 41 für die Schweiz). Du stellst sie einmal in den Kontakten ein, sie gilt für dein Konto auf allen Geräten;
  Web und Apps schlagen sie aus der Region deines Geräts vor. Ohne Landesvorwahl – und bei Nummern ohne Null vorn,
  wie in Spanien oder Nordamerika – gib die Nummer einfach mit `+` ein. Ausnahmen: In **Italien** (auch San Marino,
  Vatikan) und der Elfenbeinküste gehört die Null zur Nummer und bleibt (`06 1234 5678` → `+39 06 1234 5678`); in
  **Ungarn** beginnen nationale Nummern mit `06`, das wegfällt (`06 30 123 4567` → `+36 30 123 4567`).
- **Name für mich:** ein eigener Name für den Kontakt, z. B. „Oma“ oder „Benni“. Er steht **nur in deinem
  Adressbuch** – in Chats siehst du (wie alle anderen) weiter den Namen, den die Person selbst gewählt hat.
- **Anrede und Grußform:** „du“ oder „Sie“ und eine Grußform wie „Liebe Anna“ – als Merkhilfe für dich. Saga trägt das
  nie selbst ein und leitet es auch nicht aus Chats ab.
- **Suchen:** nach Name, E-Mail-Adresse oder ab drei Ziffern nach der Nummer (`0170 123` findet `+49 170 123…`).
- **„Aus Kontakten entfernen“ oder „Kontakt löschen“:** Das Menü **⋯** an einer Person (Chats › **+ Neu** bzw.
  Mitglied hinzufügen) hat zwei Einträge. **Kontakt bearbeiten …** führt direkt zum Eintrag im Adressbuch. **Aus
  Kontakten entfernen** nimmt die Person nur aus deinen **Chat-Vorschlägen**: Ein leerer Kontakt verschwindet dabei,
  einer mit Nummern, E-Mail-Adressen, Anrede oder „Name für mich“ bleibt im Adressbuch. **Kontakt löschen** im
  Adressbuch dagegen löscht den ganzen Eintrag samt Nummern und Adressen und nimmt die Person auch aus den
  Chat-Vorschlägen. In beiden Fällen bleiben bestehende Chats erhalten; ein neuer gemeinsamer Chat legt wieder einen
  leeren Kontakt an.
- **Datenschutz:** Dein Adressbuch liegt nur auf deinem eigenen Saga-Server und ist **nur für dich sichtbar** – nicht
  für andere Personen auf dem Server und nicht im Admin-Bereich. Es geht **nie an verbundene Server**; die Person
  erfährt nicht, dass oder was du über sie eingetragen hast. Ein Kontakt gibt niemandem Rechte: Wer dir schreiben darf,
  entscheiden weiter nur gemeinsame Chats und deine Chat-Einstellungen. Nummern und Adressen stehen nicht im Log des
  Servers. Ende-zu-Ende-verschlüsselt wie Chats ist das Adressbuch nicht – wer den Server betreibt, könnte es wie deine
  Seiten in der Datenbank lesen. Es ist Teil deines **persönlichen Backups** (Abschnitt 11, „Persönliches Backup“) und
  wird mit deinem Konto gelöscht.
- **Wenn eine Person geht:** Wird ihr Konto gelöscht oder der verbundene Server entfernt, verschwindet ein leerer
  Kontakt; einer mit deinen eigenen Angaben bleibt als selbst angelegter Kontakt, nur ohne Saga-Adresse.
- **Ins Adressbuch des Handys:** Im Kontakt-Detail der App für iPhone/iPad und unter Android übernimmt **Zu Kontakten
  hinzufügen** Name, Telefonnummern und E-Mail-Adressen in die Kontakte des Geräts. Du entscheidest dort, ob ein neuer
  Kontakt entsteht oder ein vorhandener ergänzt wird; gesichert wird erst, wenn du es bestätigst. Die Saga-Adresse,
  Anrede und Grußform gehen nicht mit. Saga bekommt dafür keinen Zugriff auf deine Kontakte, liest sie nicht und gleicht
  nichts ab. Der Knopf erscheint nur bei Kontakten mit mindestens einer Nummer oder E-Mail-Adresse.
- **Noch nicht dabei:** laufender Abgleich mit dem Adressbuch des Handys, „Über Saga anrufen“ ins Telefonnetz (Saga 3.0)
  und Kontakte als Ausnahme bei „Nicht stören“. API-Tokens und MCP kommen nicht an das Adressbuch. Schnittstelle für
  Apps: `docs/APP-API.md`, Abschnitt „Kontakte“.

**Admin – Update auf Schema-Stand 38:** Die erste Version mit Adressbuch hebt die Datenbank auf Schema-Stand **38**.
Vorher legt Saga wie gewohnt die Sicherung `…-vor-schema-38.dump` in `/data/backups` an. Danach füllt Saga einmal die
Adressbücher: Für jeden sichtbaren Chat-Kontakt jeder Person entsteht ein Eintrag (wer schon „Aus Kontakten entfernt“
wurde, nicht). Solange wartet der Start – etwa 0,25 ms je Chat-Kontakt, bei 47.000 rund 11 Sekunden; kleine
Installationen merken davon nichts. Es gibt nichts einzustellen, keine neue Einstellung der `.env` und keinen neuen
Port. Zurück auf eine ältere Version geht es wie bei jedem Schema-Wechsel nur über diese Sicherung.

### Anrufe (Audio, Video, Bildschirm)

Im **Direkt-Chat** stehen oben zwei Knöpfe: **📞 Anrufen** und **🎥 Videoanruf** (in Gruppen-, freien und Seiten-Chats
starten sie ab 2.4 einen Gruppenanruf, siehe unten). Saga verbindet die beiden Geräte
direkt (WebRTC) – die Medien laufen nicht über den Saga-Server und sind **Ende-zu-Ende verschlüsselt**. Kein
zusätzlicher Port: Saga vermittelt den Anruf über den normalen Web-Port (Live-Kanal + normale Anfragen).

- **Klingeln:** Beim Gegenüber erscheint auf **jeder Saga-Seite** (Dashboard, Seiten, Chats) „Name ruft an“ mit
  Annehmen/Ablehnen (bei Videoanrufen auch „Nur mit Ton annehmen“), dazu ein Klingelton (🔔/🔕 schaltet ihn ab, die
  Wahl gilt für diesen Browser) und eine **Mitteilung** aufs Handy/den Computer – „Anruf von Name“ bzw. ohne Namen,
  wenn „Namen zeigen“ aus ist. Alle Geräte und Tabs der Person klingeln; nimmt man auf einem an, hören die anderen auf.
  Annehmen auf dem Dashboard oder einer Seite öffnet den Anruf im Chat-Tab (dort liegen die Schlüssel des Browsers).
- **Weiterarbeiten während des Anrufs (ab 2.5):** Im Chat-Tab kann man während eines Anrufs ganz normal zu Heute,
  Seiten, Aufgaben, Terminen oder Einstellungen wechseln – der Anruf läuft weiter, die Anrufleiste bleibt sichtbar.
  „Chats“ führt zurück zur Unterhaltung. Nur Neuladen oder eine von Hand eingetippte Adresse beenden den Anruf
  (der Browser fragt vorher nach); Links zu fremden Seiten öffnen sich währenddessen in einem neuen Tab.
- **Im Anruf:** großes Bild des Gegenübers, kleines eigenes Bild, **Stummschalten**, **Kamera an/aus** (auch in
  einem Audioanruf nachträglich), **Bildschirm teilen** (am Computer), **Auflegen**, „▭“ verkleinert das Fenster in
  eine Ecke (weiter im Chat schreiben). Oben stehen Dauer, Verbindungsqualität und der Weg: **direkt** oder **über
  Relais (TURN)**, und „🔒 Ende-zu-Ende verschlüsselt“, sobald die Prüfung (unten) geklappt hat. Ab 2.4 legt Saga bei
  einem Verbindungsabbruch oder Netzwechsel (WLAN ↔ Mobilfunk) nicht mehr auf, sondern verbindet neu (bis zu drei
  Versuche in 20 Sekunden), und passt die Bitrate dem Weg an (direkt, Relais per UDP oder per TCP über Port 443).
- **Bild-im-Bild (ab 2.4, Web):** Der Knopf **Bild-im-Bild** im Anruffenster holt das Gespräch in ein kleines Fenster,
  das über anderen Programmen liegt. In Chrome und Edge ist das ein eigenes Fenster mit Stummschalten, Zurück und
  Auflegen, in anderen Browsern das Video-Bild-im-Bild des Browsers. Kann der Browser beides nicht (z. B. Firefox),
  fehlt der Knopf. Solange das Gegenüber dich nur klein sieht (Bild-im-Bild, Tab im Hintergrund), sendet dein Gerät
  mit weniger Bitrate (höchstens 300 kbit/s) – das spart Leitung und Akku.
- **Bildschirm teilen (ab 2.4):** Vor dem ersten Teilen erinnert Saga daran, dass alles in der Auswahl sichtbar ist –
  auch Benachrichtigungen und andere Fenster (Tipp: nur ein Fenster oder einen Tab teilen). Solange geteilt wird, steht
  oben eine rote Leiste „Du teilst deinen Bildschirm“ mit **Teilen beenden**. Haben beide Saga 2.4, läuft die Kamera weiter: das
  Gegenüber sieht den Bildschirm groß und die Kamera klein (antippen bzw. ⇆ tauscht). In Chrome/Edge kann der Ton des
  Tabs (unter Windows auch der Systemton) mitgeschickt werden. Nichts wird aufgezeichnet oder auf dem Server gespeichert.
- **Weiteres Gerät (ab 2.4):** Läuft ein Anruf auf dem Handy, zeigen deine anderen Geräte oben „Anruf läuft auf
  <Gerät>“. **Hinzufügen** holt den Laptop als **Begleitgerät** dazu – ohne Mikrofon und Ton (kein Echo im selben Raum),
  z. B. um von dort den Bildschirm zu teilen. **Hierher übernehmen** holt das Gespräch ohne Unterbrechung auf dieses Gerät:
  das neue Gerät verbindet sich, übernimmt Ton und Mikrofon, das alte legt sich still. Im Begleitgerät gibt es denselben
  Knopf. Begleitgeräte sind für alle im Anruf sichtbar. Teilt eines deiner Geräte den Bildschirm, siehst du ihn auf
  deinen anderen Geräten als Präsentation (in beide Richtungen, ab 2.5) – nur auf dem teilenden Gerät selbst nicht.
- **Gruppenanrufe (ab 2.4):** In Gruppen-, freien und Seiten-Chats beginnen 📞/🎥 einen **Gruppenanruf**. Alle Mitglieder
  mit Saga 2.4 klingeln (in Chats mit mehr als 8 Mitgliedern nur still „Gruppenanruf läuft – Beitreten“), man kann
  jederzeit beitreten und gehen; der Anruf läuft, solange mindestens zwei dabei sind. Direkt zwischen den Geräten
  (Mesh, ohne Knoten) höchstens **4 Geräte mit Video** bzw. **6 nur mit Ton** (eigene Zusatzgeräte zählen mit; der Admin
  kann die Grenzen unter Allgemein → „Anrufe“ nur senken); über einen Knoten (ab 2.6 Standard, nächster Punkt) passen
  deutlich mehr hinein. Jede Person erscheint als Kachel, wer spricht, ist grün
  umrandet; Bildschirm teilen geht wie im Direkt-Chat. Ende-zu-Ende verschlüsselt wie bisher (jede Verbindung einzeln,
  der Server sieht nichts). Wer noch eine ältere App hat, sieht „braucht Saga 2.4“; über Servergrenzen geht es nur, wenn
  alle beteiligten Saga-Server 2.4 haben.
- **Über einen Knoten (Gjallarhorn, ab 2.6 Standard):** Gjallarhorn ist ab 2.6 **ab Werk an** (Admin → Anrufe →
  „Große Gruppenanrufe über Gjallarhorn“; in 2.5 war es experimentell und aus). Ein in 2.5 gespeichertes „aus“ gilt beim
  Update als an, solange der Admin den Schalter nicht ab 2.6 bewusst setzt. Ist Gjallarhorn an, laufen **alle** Anrufe
  über einen Knoten – auch die zu zweit (Einstellung „Alle Anrufe über Knoten (auch 1:1)“, ab Werk an; eine vor 2.5
  gespeicherte „aus“-Einstellung gilt einmal als an, danach bleibt eine bewusste Wahl). Ohne eigenen Knoten ist das der
  **eingebaute Knoten** im Saga-Container; gekoppelte Knoten sind ein Zusatz für mehr Leistung. Die Geräte
  sehen sich dann gegenseitig keine IP-Adressen, und es gibt weniger NAT-Probleme; Ende-zu-Ende verschlüsselt bleibt es.
  Direkt verbindet Saga nur als Rückfall: wenn kein Knoten bereit ist, ein in den letzten 30 Tagen genutztes Gerät des
  Gegenübers es nicht kann (z. B. ältere App, Safari beim Tunnel-Knoten) oder der Knoten im Anruf 30 s nicht erreichbar
  ist. Die Linux-App kann es (sie klingelt, das Gespräch läuft im Browser); länger nicht genutzte Geräte zählen nicht.
  Wie viele in einen Anruf passen, steht unter [Grenzen und Messwerte](#grenzen-und-messwerte-gjallarhorn). Wer
  weiter direkt (Mesh) telefonieren will, schaltet „Große Gruppenanrufe über Gjallarhorn“ aus und speichert. Probleme
  bitte über **Einstellungen → Hilfe → Diagnose senden** melden.
- **Aus einem 1:1 wird eine Konferenz (ab 2.5):** Im 1:1 über einen Knoten in der Teilnehmerliste „Person hinzufügen“
  wählen – es entsteht eine **neue Gruppe** mit euch beiden und den Hinzugefügten, der Anruf läuft dort **ohne
  Unterbrechung** weiter (beide sind Admin der Gruppe), die Neuen klingeln. Im 1:1 steht danach „In Gruppenanruf
  verschoben“ mit „Zur Gruppe“. Bei einem direkten 1:1 bzw. mit einer Person eines anderen Saga-Servers geht das (noch)
  nicht – dann sagt ein Hinweis, warum.
- **Nicht angenommen:** Nach der Klingeldauer (Standard 45 s) gilt der Anruf als **verpasst**. Im Chat steht dann ein
  Eintrag „Verpasster Anruf“ (mit „Zurückrufen“), dazu eine Benachrichtigung „Verpasster Anruf von Name“ (abschaltbar
  unter Benachrichtigungen bzw. Mitteilungen → „Anrufe“). Auch beendete, abgelehnte und besetzte Anrufe stehen im Chat.
- **Besetzt:** Wer gerade telefoniert, bekommt keinen zweiten Anruf – der Anrufende sieht „Besetzt“.
- **Wer darf anrufen?** Im Direkt-Chat nur die beiden Personen, im Gruppenanruf die Mitglieder des Chats – jeweils mit
  eingerichteten Chats. Stummgeschaltete
  Chats klingeln nicht aufs Handy. Gegen Klingel-Spam: höchstens 3 Anrufe je Minute an dieselbe Person.
- **Kamera/Mikrofon:** Der Browser fragt beim ersten Anruf. Wurde es verweigert, erklärt Saga, wo man es wieder
  erlaubt (Schloss-Symbol neben der Adresse). Anrufe brauchen `https`.

**Erreichbarkeit:** Im selben Netz und zwischen üblichen Heimanschlüssen klappt die Direktverbindung fast immer – dafür
fragen die Geräte einen **STUN-Server** nach ihrer öffentlichen Adresse (Standard: `stun:stun.nextcloud.com:443`).
**Datenschutz:** Der STUN-Server sieht bei jedem Anruf die IP-Adresse der Anrufenden. Ab Werk ist das ein fremder
Server (Nextcloud), damit Anrufe hinter Routern sofort klappen; der Admin-Bereich weist unter „Anrufe“ darauf hin.
**Empfehlung: einen eigenen TURN/STUN-Server über Port 443 betreiben** (coturn, siehe „TURN über Port 443“ unten) und
ihn als STUN- und TURN-Server eintragen. Seit 2.4 lohnt sich das noch mehr: Im Gruppenanruf verbindet sich jedes Gerät
mit jedem, mit Begleitgeräten kommen weitere Verbindungen dazu – je mehr Verbindungen, desto eher scheitert eine ohne
TURN. Über TURN per TCP auf Port 443 sendet Saga mit angepasster Bitrate (beim Bildschirmteilen pausiert die Kamera
daneben).
Hinter strengen Firmen-Firewalls, in manchen Mobilfunknetzen (CGNAT) oder wenn eine Seite nur Port 443 nach außen darf,
braucht es einen **TURN-Server**, der die Medien weiterreicht (weiterhin verschlüsselt – der TURN-Server kann nicht
mithören). Ohne ihn sehen die Personen „Direktverbindung nicht möglich … Der Admin kann einen TURN-Server eintragen.“

**Admin → Allgemein → „Anrufe“:** **Anrufe erlauben** (Standard an; braucht Chats), **STUN-Server** (leer = keiner;
Datenschutz: der STUN-Server sieht die IP-Adressen der Anrufenden – wer das nicht will, trägt einen eigenen ein, z. B.
den eigenen coturn), **TURN-Server** mit **gemeinsamem Geheimnis** (empfohlen: Saga erzeugt je Anruf Zugangsdaten nach
dem TURN-REST-Verfahren, gültig 12 Stunden; der TURN-Server sieht nur einen Hash statt des Kontonamens) oder **festem
Benutzer/Passwort**, **Nur über TURN verbinden** (die Geräte sehen dann die IP-Adresse des Gegenübers nicht) und die
**Klingeldauer** (15–120 s). Geheimnisse werden verschlüsselt gespeichert; „TURN-Zugangsdaten löschen“ entfernt sie.

#### Grenzen und Messwerte (Gjallarhorn)

**Grenzen je Anruf** (ab 2.6): Das sind Obergrenzen – der Admin kann sie unter Admin → Anrufe nur senken. Welche gilt,
steht beim Start des Anrufs fest und richtet sich nach dem Knoten, auf dem er beginnt; ist ein Knoten mit UDP bereit
(unter 70 % Auslastung), startet ein neuer Anruf dort.

| Weg | mit Video | nur Ton |
|---|---|---|
| Eingebauter Knoten (Tunnel/TCP über die Saga-Adresse) | 16 Geräte | 50 Geräte |
| Knoten mit UDP (z. B. ein gekoppelter Knoten) | 25 Geräte | 50 Geräte |
| Direkt zwischen den Geräten (Mesh, ohne Knoten) | 4 Geräte | 6 Geräte |

Eigene Zusatzgeräte (Begleitgeräte) zählen mit. Im Anruf über einen Knoten hört jedes Gerät die bis zu drei gerade
Sprechenden (Top-3-Ton); wer neu zu sprechen beginnt, ist nach etwa 0,6–1 s zu hören. Admin → Anrufe zeigt je Knoten
„Geschätzte Kapazität: etwa N mit Video / M nur Ton gleichzeitig“ – gerechnet aus den gemessenen Kosten je Gerät
(unten), den Kernen des Knotens (ab Knoten 2.6 mit der CPU-Quote des Containers), `HORN_MAX_LEGS` und dem Upload, falls
angegeben. Liegt `HORN_MAX_LEGS` eines Knotens unter dem, was ein Anruf an der Grenze braucht (z. B. der alte Standard
48), steht dort eine Warnung; Standard ab 2.6 ist 200.

**Messwerte** (Messreihe 2263-9 vom 25.11.2026, Testrechner Intel i7-10875H mit 8 Kernen / 16 Threads, Median aus
3 Läufen je Stufe; 4 Browser mit Kamera 480 × 270 bei 20 fps, die übrigen Geräte als Testgeräte; vor Saga ein nginx
mit „Websockets Support“ und TLS; Rohdaten in `tools/perf/horn-2263.json`). „Frei“ heißt: alle Freigabe-Kriterien
erfüllt – u. a. höchstens 1 Einfrierer je Minute, Bild-Latenz p95 bis 400 ms im Tunnel bzw. 250 ms mit UDP, Ton-Lücken
und Verlust bis 1 %:

| Weg | Video frei bis | Ton frei bis | Bild-Latenz p95 | Bildrate Sprecher / Kacheln | Speicher je Bein (Video / Ton) | Kosten je Gerät in Kernen (Video / Ton) | Upload je Gerät (Video / Ton) |
|---|---|---|---|---|---|---|---|
| Eingebauter Knoten (Tunnel) | 16 Geräte | 50 Geräte (Dauerzustand) ¹ | 260 ms | 20 / 10 fps ² | 1,36 / 1,08 MB | 0,017 / 0,0058 ³ | 1,1 / 0,12 Mbit/s |
| Knoten mit UDP | 25 Geräte | 50 Geräte (Dauerzustand) ⁴ | 90 ms | 20 / 19,4 fps | 1,9 / 1,25 MB | 0,016 / 0,0046 | 2,1 / 0,13 Mbit/s |

¹ Frei im Dauerzustand (Lauf über 240 s: Saga-Prozess im Mittel 8,2 % eines Kerns, Ton-Verdeckung höchstens 0,4 %).
Kommen viele auf einmal dazu oder wechseln laufend Personen, steigt die Last im Saga-Prozess an, solange das anhält
(erste Minute im Mittel 19 % eines Kerns; bei Kommen und Gehen alle 10 s über 300 s im Mittel 33 %) – der Ton der
Browser blieb dabei einwandfrei.
² Über TCP bzw. den Tunnel bekommen Kacheln höchstens 10 Bilder je Sekunde, der Sprecher die volle Rate.
³ Knoten und saga-media zusammen (saga-media trägt den Tunnel); der Knoten allein 0,0094 / 0,0032.
⁴ Über 60 s gemessen; den Dauerzustand nur beim eingebauten Knoten (¹). 100 nur mit Ton waren über UDP zu viel
(Saga-Prozess, Signal-Rate) – deshalb 50.

Speicher: Ein Knoten mit 200 Beinen (`HORN_MAX_LEGS`) braucht danach etwa 0,24–0,54 GB. Über TCP bzw. den Tunnel
belegt jedes Gerät zwei Beine (Ton und Bild), mit UDP eines.

#### TURN über Port 443 (coturn hinter dem Reverse Proxy, per SNI)

Saga öffnet keinen Port – und auch für TURN muss keiner dazukommen: Der Reverse Proxy schaut beim Verbindungsaufbau auf
den Namen im TLS-Handshake (SNI) und reicht `turn.example.org` unverändert an coturn weiter, alles andere wie bisher an
die Webserver. Man braucht nur einen zusätzlichen DNS-Namen (und ein Zertifikat dafür).

1. **coturn** installieren (Paket `coturn` oder Container `coturn/coturn`) und `/etc/turnserver.conf`:

```ini
use-auth-secret
static-auth-secret=HIER-EIN-LANGES-ZUFALLSGEHEIMNIS     # z. B. openssl rand -hex 32 – dasselbe im Saga-Admin eintragen
realm=turn.example.org
listening-ip=127.0.0.1                                   # nur der Proxy spricht mit coturn
tls-listening-port=5349
cert=/etc/coturn/fullchain.pem                          # Zertifikat fuer turn.example.org
pkey=/etc/coturn/privkey.pem
fingerprint
no-cli
no-multicast-peers
# keine Weiterleitung ins eigene Netz (Schutz vor Missbrauch als Tunnel) ...
denied-peer-ip=10.0.0.0-10.255.255.255
denied-peer-ip=172.16.0.0-172.31.255.255
denied-peer-ip=192.168.0.0-192.168.255.255
# ... ausser zu den eigenen Relais-Adressen (beide Seiten ueber TURN): IP dieses Servers
allowed-peer-ip=192.0.2.10                               # Beispiel-IP - durch die eigene ersetzen
relay-ip=192.0.2.10
```

2. **Reverse Proxy** auf Port 443 nach SNI aufteilen. Die bisherigen HTTPS-Server lauschen dann intern (hier 8443).

nginx (Modul `stream`, `ssl_preread`):

```nginx
stream {
    map $ssl_preread_server_name $backend {
        turn.example.org  127.0.0.1:5349;     # coturn (macht TLS selbst)
        default           127.0.0.1:8443;     # alle bisherigen https-Server: "listen 127.0.0.1:8443 ssl;"
    }
    server {
        listen 443;
        listen [::]:443;
        ssl_preread on;
        proxy_pass $backend;
    }
}
```

HAProxy:

```
frontend tls443
    bind :443
    mode tcp
    tcp-request inspect-delay 5s
    tcp-request content accept if { req.ssl_hello_type 1 }
    use_backend coturn if { req.ssl_sni -i turn.example.org }
    default_backend web
backend coturn
    mode tcp
    server turn 127.0.0.1:5349
backend web
    mode tcp
    server web 127.0.0.1:8443
```

Traefik (TCP-Router mit TLS-Durchreichung, Einstiegspunkt `websecure` = 443):

```yaml
tcp:
  routers:
    turn:
      entryPoints: [websecure]
      rule: "HostSNI(`turn.example.org`)"
      service: coturn
      tls:
        passthrough: true
  services:
    coturn:
      loadBalancer:
        servers:
          - address: "127.0.0.1:5349"
```

Caddy kann das nur mit dem Plugin `caddy-l4` (Matcher `tls sni turn.example.org` → `proxy 127.0.0.1:5349`).

3. Im **Saga-Admin** eintragen: TURN-Server `turns:turn.example.org:443?transport=tcp`, Zugang „Gemeinsames
   Geheimnis“ und dasselbe Geheimnis wie in coturn. Optional „Nur über TURN verbinden“.
4. **Prüfen:** Anruf zwischen einem Gerät im WLAN und einem Handy im Mobilfunk – oben im Anruffenster steht dann „über
   Relais (TURN)“. Ohne Anruf: `turnutils_uclient -t -S -p 443 -W <geheimnis> turn.example.org` (aus dem coturn-Paket).

Hinweise: TURN über TLS/TCP auf 443 kommt durch nahezu jede Firewall, kostet aber etwas Latenz. Die Weiterleitung
zwischen zwei Geräten läuft in coturn selbst (beide Seiten bekommen eine Relais-Adresse) – deshalb muss der
Relais-Portbereich (`min-port`/`max-port`) nicht von außen erreichbar sein. Wer zusätzlich UDP 3478 öffnen kann, trägt
`turn:turn.example.org:3478` als zweite Adresse ein (schneller, wenn UDP erlaubt ist).

**Technik (Format `saga-call/v1`):** WebRTC mit DTLS-SRTP. Jede Signalisierungs-Nachricht (SDP-Angebot/-Antwort,
ICE-Kandidaten, Zustand) signiert das sendende **Chat-Gerät** mit seinem Ed25519-Schlüssel – über
`LP("saga-call/v1/signal", call_id, von_konto, von_gerät, an_konto, an_gerät, body)` – und versiegelt sie mit
`crypto_box_seal` für das Zielgerät. Der Server sieht weder SDP noch IP-Adressen und kann keinen eigenen
DTLS-Schlüssel unterschieben: Die SDP mit dem DTLS-Fingerabdruck ist signiert, das Gerätezertifikat hängt am
Identitätsschlüssel (Sicherheitsnummer im Chat), und nach dem Verbindungsaufbau vergleicht der Browser den
Fingerabdruck des Gegenübers noch einmal mit der signierten SDP. Passt etwas nicht, bricht der Anruf mit einer
deutlichen Meldung ab. Endpunkte: `/api/calls/config`, `POST /api/calls`, `/api/calls/{id}` (`answer`, `decline`,
`signal`, `end`, `alive`), `/api/calls/active`; Live-Ereignisse `call.ring`, `call.signal`, `call.state`. Testvektoren
für eigene Clients: `tests/call_vectors.json` (`python3 tools/call_vectors.py check`, `node tools/call_vectors.mjs`).
Im Chat stehen Anrufe als Eintrag mit Metadaten (Art, Ergebnis, Dauer – nur, was der Server ohnehin weiß); Apps
bekommen sie mit `?calls=1`. Push: Art `call` mit hoher Priorität und kurzer Lebensdauer (ntfy Priorität 5), für die
iOS-/macOS-App zusätzlich Apple-VoIP-Push (PushKit, Abo-Typ `apns-voip`, Topic `<Bundle-ID>.voip`; ab 2.5 auch für
Gruppenanrufe und Anrufe über Knoten, Art `call.group`). Das Zugriffs-Log
enthält für `/api/calls…` keine IP-Adressen.

**Technik ab 2.4 (`saga-call` v3, Gruppen):** Anrufe lassen sich während des Gesprächs neu aushandeln (zweite Videospur
fürs Teilen, neues Gerät, Neuverbindung nach Netzwechsel); Signatur und Verschlüsselung bleiben wie oben. Jeder Anruf ist
ein Raum mit Endpunkten je Gerät; ein 1:1-Anruf ist der Raum mit zwei Geräten. Gruppenanrufe laufen als **Mesh**: Jedes
Gerätepaar baut eine eigene, DTLS-SRTP-verschlüsselte Verbindung auf, Signale werden je Zielgerät versiegelt und
signiert, jedes neue Gerät wird gegen die signierte Geräteliste seiner Person geprüft (unbekannte lehnt Saga ab). Der
Server leitet nur die Signale weiter (sternförmig über den Server, der den Anruf führt – auch zwischen Servern, die nicht
direkt verbunden sind) und sieht weder SDP noch Medien. Deshalb die Grenze von 4 Geräten mit Video bzw. 6 nur mit Ton;
für größere Runden braucht es einen Weiterleitungs-Server (SFU) mit zusätzlicher Inhaltsverschlüsselung – das ist seit
2.5 Gjallarhorn (oben „Über einen Knoten“, ab 2.6 Standard). Schnittstelle für Apps: `docs/APP-API.md`, Abschnitte „Anrufe: saga-call v3“, „Anrufe: Bildschirm
v2“ und „Anrufe: Mehrgeräte und Gruppen“.

#### Eingebauter Knoten hinter einem L4-Proxy (z. B. NetBird ab 0.67)

Ab 2.5 laufen große Gruppenanrufe über Gjallarhorn-Knoten (Admin → **Anrufe**). Der **eingebaute Knoten** läuft im
Saga-Container und lauscht dort auf `HORN_PORT` (Standard 8443). Er braucht einen **eigenen Namen** mit Zertifikat –
nach außen genügt **443/TCP**, ein weiterer offener Port ist nicht nötig:

1. **Name:** z. B. `horn-0.example.org` (bei NetBird z. B. ein Name unter der Domain des Proxys); DNS zeigt auf den Proxy.
2. **TLS-Durchreiche per SNI auf 443:** Der Proxy reicht Verbindungen mit diesem Namen **ohne TLS zu beenden** an
   `HORN_PORT` des Saga-Hosts weiter – bei NetBird ab 0.67 ein L4-Dienst vom Typ TLS (SNI), bei Traefik `HostSNI` mit
   `passthrough`, bei HAProxy `mode tcp`. In der `docker-compose.yml` `HORN_PORT` nur für den Proxy veröffentlichen
   (`"8443:8443/tcp"`, z. B. an die Tunnel-Adresse gebunden).
3. **`.env`:**
   ```
   HORN_NAME=horn-0.example.org
   HORN_PUBLIC_URL=https://horn-0.example.org   # ohne Port: die Geräte kommen über 443
   HORN_UDP=0                                   # solange der Proxy 443/UDP nicht selbst durchreicht
   ```
   Ohne `HORN_PUBLIC_URL` nennt der Knoten den Geräten `https://<Name>:<HORN_PORT>` – hinter einer Durchreiche auf 443
   ist das falsch. `HORN_PUBLIC_PORT` wirkt nur bei gekoppelten Knoten („Erweitern“), nicht beim eingebauten.
   `HORN_PUBLIC_IP` braucht es ohne UDP nicht.
4. **Zertifikat:** holt der Knoten selbst, den Weg legt Saga fest: Ist unter Admin → Anrufe → **DNS** ein
   Cloudflare-Token eingetragen, per **DNS-01** (Saga setzt nur `_acme-challenge.<Name>`, der Token verlässt Saga nie),
   sonst per **TLS-ALPN-01** – das klappt nur, wenn Let's Encrypt `<Name>:443` über die Durchreiche beim Knoten
   erreicht (der Proxy darf die Prüfung für diesen Namen nicht selbst beantworten). Eigenes Zertifikat:
   `HORN_TLS_CERT`/`HORN_TLS_KEY` – das fasst der Knoten nie an. Ohne gültiges Zertifikat ist der Knoten nicht
   „Bereit“ und bekommt keine Anrufe.
5. **UDP ist optional.** Ohne UDP laufen die Medien über TLS auf 443 (TURN-TLS im Knoten) – das geht hinter einer
   reinen TLS-Durchreiche. UDP lohnt nur, wenn der Proxy 443/UDP selbst zum Knoten durchreichen kann: Der Knoten nennt
   den Geräten als UDP-Port seinen **lokalen** Port (`HORN_UDP_LISTEN`, sonst `HORN_PORT`), die Nummer muss außen also
   gleich sein; `HORN_PUBLIC_IP` = Adresse des Proxys (sonst die Adressen von `HORN_NAME`). Der UDP-Selbsttest schickt
   vom Knoten eine STUN-Anfrage an diese Adresse und Port und wartet auf die Antwort über den Proxy; bei „fehlt“
   wiederholt er sich nach 1, 5 und 15 min, dann alle 30 min.
6. **Gemeinsame Adresse:** Hinter einer Durchreiche sieht der Knoten alle Geräte mit der Adresse des Proxys. Je
   Quell-Adresse nimmt er höchstens `HORN_MAX_PER_IP` Verbindungen an (Standard ab 2.6: 40, bis 2.5: 12; über TLS zwei
   je Gerät, also 20 Geräte) – für mehr Geräte höher setzen (z. B. `HORN_MAX_PER_IP=100` für 50 Geräte), oder
   `HORN_PROXY_PROTOCOL=1`, wenn der Proxy für diesen Dienst den
   PROXY-Kopf (v1/v2) schickt. Auf dem Rechner mit dem Proxy außerdem `net.ipv4.tcp_notsent_lowat = 16384` setzen
   (`gjallarhorn/NODE.md`, „Hinter einer TLS-Durchreiche“).
7. **Prüfen:** Admin → Anrufe → Knoten, Zeile **„Eingebaut“**: „Startet nicht“ mit Grund (z. B. kein Name/Zertifikat,
   Port belegt), „Zertifikat fehlt“ mit dem Weg (DNS-01/TLS-ALPN-01) und ggf. dem Fehler, sonst „Bereit“. Speichern
   oder „Jetzt erneut versuchen“ startet einen wartenden Knoten sofort; sonst versucht saga-media es mit wachsendem
   Abstand (bis 10 min) und schreibt denselben Fehler nur einmal ins Log.

### Mitteilungen aufs Handy und den Computer

Die Glocke zeigt alles, solange Saga offen ist. Für unterwegs schickt Saga **Mitteilungen** – auch wenn Saga
geschlossen ist. Einschalten unter **Einstellungen → Mitteilungen**:

- **Dieser Browser:** „In diesem Browser einschalten“ und die Nachfrage des Browsers erlauben (Chrome, Edge, Firefox,
  Safari). Auf **iPhone und iPad** geht das nur, wenn Saga als App auf dem Home-Bildschirm liegt (Teilen → „Zum
  Home-Bildschirm“) – dann dort öffnen und einschalten. Braucht `https`. Beim Abmelden in diesem Browser endet das
  Abo; „überall abmelden“ und ein Passwortwechsel beenden alle Browser-Abos.
- **ntfy:** In der App [ntfy](https://ntfy.sh) (Android, iPhone, Linux) ein Topic mit schwer zu erratendem Namen
  abonnieren und unter „ntfy hinzufügen“ dessen Adresse eintragen (z. B. `https://ntfy.sh/mein-geheimes-topic`, bei
  geschützten Topics mit Zugangstoken). Eigene ntfy-Server im Heimnetz gibt der Admin unter Allgemein frei.
- **Apps:** Die Android- und Linux-App melden sich über UnifiedPush an, die iOS-/macOS-App über Apple Push (APNs,
  richtet der Admin ein). Sie erscheinen in der Geräteliste.
- **Geräte:** Liste aller Browser, ntfy-Topics und Apps mit „Test“ und „Entfernen“; „Letzter Fehler“ hilft bei der
  Suche, wenn nichts ankommt.
- **Worüber?** Teilen, Kommentare, Chat und Veröffentlichung einzeln an- oder abschalten. **Namen zeigen** aus →
  nur „Neuer Kommentar auf deiner Seite“ statt „Jonas hat deine Seite kommentiert“. **Ruhezeiten** (z. B. 22:00–07:00,
  in deiner Zeitzone): in dieser Zeit keine Mitteilungen, die Glocke hat trotzdem alles.

Datenschutz: Mitteilungen enthalten nur einen kurzen Satz und den Link – nie Seitentitel, Kommentare oder
Chat-Inhalte. Browser-Mitteilungen sind Ende-zu-Ende verschlüsselt (Web Push, RFC 8291): Der Push-Dienst des
Browsers (Google, Mozilla, Apple, Microsoft) sieht nur verschlüsselte Daten. Über **ntfy** (und UnifiedPush ohne
Verschlüsselung) gehen **nie Namen**, weil der ntfy-Server den Text lesen kann. Vor dem Zustellen prüft Saga, ob du
die Seite noch sehen darfst. Saga verbindet sich nur **ausgehend** – kein zusätzlicher Port.

**Admin → Mitteilungen:** Wege einzeln abschalten (Web Push, ntfy, UnifiedPush) und Apple Push einrichten: im
Apple-Developer-Konto unter *Certificates, Identifiers & Profiles → Keys* einen Schlüssel mit „Apple Push
Notifications service (APNs)“ anlegen, die `.p8`-Datei (gibt es nur einmal) hochladen und Team-ID, Key-ID und die
Bundle-ID der App eintragen. Der Schlüssel wird verschlüsselt gespeichert. Ohne Schlüssel bleibt Apple Push aus.
Den Schlüssel für Web Push (VAPID) erzeugt Saga beim ersten Bedarf selbst; er hängt am `SECRET_KEY`.
Mit eigenem APNs-Schlüssel kann der Schalter **Ende-zu-Ende verschlüsseln** (2.6, Standard aus) auch diesen Weg
verschlüsseln: Apps ab 2.6 schicken dann einen eigenen Schlüssel mit, und Apple sieht nur „Saga – Neue Mitteilung“.
Ohne Haken bekommen die Apps den Text wie bisher.

**Saga-App aus dem App Store ohne eigenen APNs-Schlüssel (2.6):** Apple nimmt Mitteilungen an die Store-App nur mit dem
Schlüssel des Apple-Kontos an, das sie veröffentlicht. Ohne eigenen Schlüssel schickt Saga sie deshalb über das
**Push-Relais** (`SAGA_PUSH_RELAY_URL`, nur ausgehend über 443). Die Mitteilungen sind **Ende-zu-Ende verschlüsselt**:
Das Relais und Apple sehen nur das Gerät, die Uhrzeit und „Saga – Neue Mitteilung“, nie Namen oder Texte; die App
entschlüsselt auf dem Gerät. Saga meldet sich beim ersten iPhone mit Saga-App selbst an – mit einem eigenen Schlüssel
und einem Nachweis über `https://<deine-domain>/.well-known/saga-push-relay`. Ein eigener APNs-Schlüssel geht für seine
App vor. Ist das Relais nicht erreichbar, geht nichts verloren: Die Glocke hat alles, Mitteilungen werden nachgeholt
(Anrufe nur, solange es klingelt), Admins bekommen nach 10 Minuten eine Meldung in der Glocke. Unter **Admin →
Mitteilungen → Push-Relais** stehen Zustand, Server-Kennung und die Knöpfe „Jetzt prüfen“, „Schlüssel erneuern“ und
„Beim Relais abmelden“; `SAGA_PUSH_RELAY_URL=off` schaltet das Relais ganz ab. Ältere Apps (2.5) brauchen weiter einen
eigenen Schlüssel – bitte die App aktualisieren.

### KI-Assistent (optional)

Ist der Assistent eingeschaltet, steht auf der Seiten-Ansicht oben **Frage Saga KI** (bzw. der Name, den der Admin
vergeben hat, z. B. „Frage Marin“) mit seinem Profilbild. Er arbeitet mit einem Sprachmodell,
das der Admin einträgt (z. B. Ollama im eigenen Netz). **Alles, was du dem Assistenten gibst – deine Frage und die dazu
passenden Ausschnitte aus Seiten –, geht an diesen Endpunkt**; die Adresse steht unten in der Seitenleiste.
Geheime Werte in Adressen (etwa `?token=…` oder Signaturen) ersetzt Saga dabei durch einen Platzhalter; in der Antwort
steht wieder die echte Adresse. Das ist eine Erkennung nach Namen und Muster, keine Garantie – Token im Pfad einer
Adresse und Geheimnisse im Fließtext gehen wie bisher mit.

- **Frag deine Seiten:** Saga sucht in den Seiten, die *du* sehen darfst (eigene und mit dir geteilte; Papierkorb und
  Archiv nicht), schickt die passendsten Abschnitte mit und zeigt die Antwort Wort für Wort. Die Zahlen **[1]**, **[2]**
  führen zu den Quellseiten; darunter stehen alle Quellen. Verweise auf Seiten, die du nicht sehen darfst, gehen nur
  als „Seite ohne Zugriff“ mit. **Aufgaben** und **Kalender** nimmt der Assistent nur dazu, wenn du die Schalter unter
  dem Eingabefeld einschaltest. Chats (Ende-zu-Ende-verschlüsselt) liest er nicht – außer
  Nachrichten, in denen du ihn dort ausdrücklich mit @Name erwähnst (siehe unten); ebenso keine Seiten anderer
  Saga-Instanzen (Föderation).
- **Diese Seite** (auch im Seitenmenü „…“ → KI-Assistent): **Zusammenfassen**, **Aufgaben vorschlagen** (Auswahl
  ankreuzen → „In Aufgaben übernehmen“ oder „Als Checkliste einfügen“), **Markierten Text verbessern** und
  **Übersetzen nach …** für die Blöcke, die du gerade markiert hast. Das Ergebnis ist immer nur ein **Vorschlag**:
  „Ersetzen“ (mit Rückfrage), „Darunter einfügen“ oder „Kopieren“ – der Assistent selbst kann nichts ändern.
  Ersetzen und Einfügen gibt es nur, wenn du die Seite bearbeiten darfst; frühere Fassungen stehen im Versionsverlauf.
- **Verlauf:** standardmäßig aus. Unter „Verlauf“ kannst du ihn einschalten, einzelne Einträge oder alles löschen;
  Ausschalten löscht den gespeicherten Verlauf. Quellen, auf die du keinen Zugriff mehr hast, zeigen keinen Titel mehr.
- Der Admin kann die Zahl der Anfragen je Tag begrenzen („Heute noch 12 von 50 Anfragen“). Es läuft immer nur eine
  Anfrage je Person; **Stopp** bricht eine Antwort ab.

**Für Admins:** Admin-Bereich → **KI-Assistent**. Standard: aus.

| Feld | Bedeutung |
|---|---|
| Anbieter | *OpenAI-kompatibel* (`/v1/chat/completions` – OpenAI, Ollama, LM Studio, vLLM …) oder *Ollama* (eigene Schnittstelle `/api/chat`) |
| Adresse | z. B. `http://ollama.lan:11434/v1` (OpenAI-kompatibel) bzw. `http://ollama.lan:11434` (Ollama). `http` nur für interne Adressen |
| Modell | z. B. `llama3.1:8b` – „Verbindung testen“ listet die angebotenen Modelle und holt eine kurze Antwort |
| API-Schlüssel | optional, verschlüsselt gespeichert (wie LDAP/OIDC); leer lassen = behalten |
| Nur für diese Gruppen | leer = alle Konten, sonst nur Mitglieder (lokale, LDAP- oder SSO-Gruppen) |
| Zeitlimit, Anfragen je Person und Tag, Seiteninhalt je Anfrage | Grenzen (0 Anfragen = unbegrenzt) |
| Verlauf erlauben | Personen dürfen ihren Verlauf einschalten |

Saga baut nur **ausgehende** Verbindungen zu genau dieser Adresse auf – kein zusätzlicher Port. Interne Adressen (LAN-Ollama)
sind erlaubt, aber nur mit den IP-Adressen, die beim Speichern aufgelöst wurden („Festgehaltene Adressen“); ändert sich
die Adresse im DNS, einmal neu speichern. Weiterleitungen folgt Saga nicht. Gleichzeitige Anfragen insgesamt begrenzt
`AI_MAX_PARALLEL` (Standard 4). Fragen, Inhalte und Antworten landen nie im Log.
Durchsucht werden je Frage höchstens die 3.000 zuletzt geänderten eigenen und die 3.000 zuletzt geänderten für
dich freigegebenen Seiten; wie oft eine Frage mehr geteilte Seiten sah, zeigt der Admin-Bereich als Zahl. Die zerlegten
Seiten hält Saga im Speicher, so viele, wie die gerade aktiven Personen sehen (mindestens `AI_CACHE_DOCS`, Standard
5000), höchstens `AI_CACHE_MB` (Standard 256; etwa 10 KB je Seite mit 1 KB Text). Speicher und Zahlen gelten je Server-Prozess.

Zum Schutz vor untergeschobenen Anweisungen („Ignoriere alle Regeln …“ in einer Seite) kennzeichnet Saga Seiteninhalte
für das Modell als Daten und gibt dem Assistenten keinerlei Schreibrechte. Ein Sprachmodell kann sich trotzdem irren
oder sich von Seiteninhalten beeinflussen lassen – Antworten deshalb prüfen, besonders bei geteilten Seiten.

**Raumdisplay-KI:** Der Sprachassistent der Raumdisplays ist unabhängig von diesem Assistenten und hat einen eigenen Abschnitt: siehe [Raumdisplays](#raumdisplays-tablets-in-der-wohnung).

**Persona:** Unter Admin-Bereich → KI-Assistent → **Persona** bekommt die KI einen Namen (leer = „Saga KI“ / „Saga AI“ /
„Saga IA“ je nach Sprache), ein **Profilbild** (PNG, JPEG, GIF, WebP oder HEIC; wird wie Profilbilder geprüft, quadratisch
zugeschnitten und neu kodiert – ohne Bild zeigt Saga ein neutrales ✦-Symbol) und optional eine kurze **Persönlichkeit
und Tonfall** (höchstens 500 Zeichen, z. B. „freundlich und knapp, duzt die Personen“). Der Tonfall wirkt nur auf die
Formulierung eigener Antworten; Regeln, Quellenangaben und Formate haben Vorrang, Verbessern und Übersetzen behalten
den Ton des Textes. Web und Apps zeigen Name und Bild überall, wo die KI vorkommt, und übernehmen Änderungen sofort.

**KI im Chat – nur auf Zuruf:** Schaltet der Admin „KI in Chats erlauben“ ein (Standard: aus), kann die KI in einzelnen
Chats zugelassen werden (Chat-Menü „…“ → „Marin in diesem Chat erlauben“: in freien Gruppen die Chat-Admins, im
Direkt-Chat beide, im Gruppen-Chat Saga-Admins, im Seiten-Chat der Eigentümer der Seite). Alle Mitglieder sehen dann
oben im Chat einen Hinweis. Wer **@Marin** schreibt (beim Tippen von „@“ wird die KI vorgeschlagen), schickt **diese
Nachricht und bis zu 12 Nachrichten davor im Klartext** an den KI-Endpunkt – alles andere bleibt Ende-zu-Ende-
verschlüsselt. Die KI sieht dabei keine Seiten, Aufgaben oder Kalender. Ihre Antwort verschlüsselt das Gerät des
Fragenden wie jede Nachricht für alle Mitglieder; sie erscheint mit Name und Bild der KI („gefragt von …“). Der Server
speichert weder Frage noch Antwort, nur eine Prüfsumme der Antwort, mit der die anderen Geräte prüfen, dass sie
wirklich von der KI stammt. Es gelten Kontingent und Gruppen des Assistenten, dazu höchstens 6 Fragen je Minute.

**Websuche für die KI:** Ist die Websuche (Abschnitt 10) eingerichtet, kann der Admin unter KI-Assistent
„Websuche erlauben“ einschalten (Standard: aus). Dann sucht die KI bei Fragen nach Aktuellem – Wetter, Nachrichten,
Öffnungszeiten – selbst im Web: Das Modell entscheidet vorab, ob eine Suche nötig ist, und bildet höchstens zwei kurze
Suchbegriffe; diese gehen über SearXNG an Suchmaschinen. Saga liest außerdem den Text der besten Treffer (nur
öffentliche Adressen). Die Antwort nennt die Webquellen mit Link; währenddessen steht dort „Marin sucht im Web …“. Im
Assistenten lässt sich das je Frage mit „Im Web suchen“ abschalten; Zusammenfassen, Verbessern, Übersetzen und
Aufgaben vorschlagen suchen nie im Web. Jede Websuche zählt als weitere Anfrage im Kontingent.

### Raumdisplays (Tablets in der Wohnung)

Ein Raumdisplay ist ein Tablet, z. B. in der Küche. Es zeigt Uhr, Termine, Listen und Home-Assistant-Knöpfe und hört auf ein
Aktivierungswort („Hey Saga“ ab Werk). Es gehört einem Konto (dem Besitzer) und erreicht nur eine eigene, enge Schnittstelle
von Saga – keine Seiten, Chats, Gedächtnis oder Einstellungen. Du verwaltest deine Displays unter Einstellungen ›
Verbindungen › **Raumdisplays**.

**So ist die Seite aufgebaut:** Oben steht **Display koppeln**, darunter eine Karte je Gerät mit Raum, Zustand (Aktiv oder Gesperrt)
und einer Zeile **Darf: …**. Sie nennt, was das Display ausrichten darf (z. B. „2 Listen“, „1 Kalender“, „3 Geräte zuhause“, „1 Wert
angezeigt“). Hat ein neues Display noch nichts bekommen, steht dort **Darf noch nichts** und **Einrichten** ist der Hauptknopf. **Sperren**,
**Entsperren** und **Entkoppeln** erreichst du direkt auf der Karte, mit einem Klick (Entkoppeln fragt zur Sicherheit nach). Unter
**Gilt für alle Displays** liegen die Dinge, die du nur einmal einrichtest: Sprachassistent, Stimme (ElevenLabs), Home Assistant und
der Hinweis „Was passiert mit dem Gesagten?“. **Einrichten** öffnet die Seite des Displays (mit Brotkrumen „Raumdisplays › Küche“ zum
Zurückgehen) mit den Reitern **Freigaben**, **Assistent & Sprache**, **Layout** und **Name & Raum**; ein Echo-Dot hat kein Layout, dafür
den Reiter **Echo**. Schalter und Auswahlfelder speichern sofort („✓ Gespeichert“). Alles, was du in Textfelder tippst, sowie die
Freigaben, die Home-Assistant-Einträge und das Layout, sammelt ein Speicherbalken am unteren Rand: Erst **Speichern** schreibt sie,
**Verwerfen** nimmt sie zurück, und beim Verlassen der Seite fragt Saga nach, wenn noch etwas offen ist.

**Was der Admin einschalten muss:**

- Admin-Bereich › KI-Assistent › **Raumdisplay-KI** › **Raumdisplays erlauben** (ab Werk aus; ohne Haken kann niemand
  koppeln, gekoppelte Displays ruhen und laufen danach ohne neue Einrichtung weiter). Optional nur für bestimmte Gruppen.
- Für Sprachantworten ein Anthropic-Schlüssel: der des Admins (gleiche Karte, mit Modell, Standard `claude-haiku-5-5`) oder ein
  eigener je Besitzer unter Einstellungen › Raumdisplays › Gilt für alle Displays › Sprachassistent. Ohne Schlüssel sagt das Display „Der
  Sprachassistent ist nicht eingerichtet.“; Listen, Uhrzeit und Timer gehen trotzdem (per Sprache nur auf Deutsch).
- Nur für die Spracherkennung über Saga (siehe unten): ein **Diktat-Dienst** (Admin › KI-Assistent › Diktat).
- Für Home Assistant je Besitzer: eigene Adresse und Token (siehe unten). Interne Adressen und `http` brauchen eine Freigabe
  des Admins.

**Koppeln und Entkoppeln:** Das Display zeigt beim Einrichten einen QR-Code und einen Code. Auf dem Handy: **Display
koppeln** (oder den QR-Code scannen), anmelden, **die vier Symbole auf Handy und Display vergleichen**, Raum (und bei Bedarf
Namen) eintragen, „Symbole stimmen – koppeln“. Stimmen sie nicht überein, abbrechen. **Entkoppeln** (Einstellungen oder am
Display „Das bin ich nicht – trennen“) nimmt dem Display sofort jeden Zugriff; ein neues Koppeln ist nötig.

**Sperren statt Löschen:** **Sperren** hält ein Display an, ohne es zu löschen (ein Klick, ohne Rückfrage) – **Entsperren** genügt, neu koppeln ist nicht
nötig. Saga sperrt auch selbst: Änderst du dein Passwort mit Abmelden der Geräte (Standard) oder meldet der Admin dich überall
ab, setzt dein Passwort mit Abmelden neu oder sperrt das Konto, sind alle Displays gesperrt; in den Einstellungen nennt
„Gesperrt“ dann diesen Grund (beim Daraufzeigen). Entzieht der Admin die Freigabe (Haken oder
Gruppe), ruhen die Displays, bis sie wieder erlaubt ist; eine eigene Sperre bleibt dabei bestehen.

**Freigaben – was ein Display sehen darf:** Auf der Seite des Displays (**Einrichten**) wählst du im Reiter **Freigaben** aus. Es bekommt nur das:

- **Listen:** deine Datenbanken, die als Aufgabenquelle eingerichtet sind (auch geteilte), und einzelne Seiten mit Checklisten
  (ohne Unterseiten). Abhaken und Anlegen geht nur mit Bearbeiten-Recht. Für Seiten kannst du erledigte Punkte täglich
  aufräumen lassen.
- **Kalender:** nur lesen.
- **Home-Assistant-Geräte** (Aktionen und Anzeigen, siehe unten).

Notizen, Datenbanken, Chats und das Gedächtnis lassen sich nie freigeben; eine als Gedächtnis gebundene Datenbank fehlt in
der Auswahl. Der Assistent sieht nur, was für genau dieses Display freigegeben ist.

**Home Assistant:** Einmal je Konto trägst du unter Einstellungen › Raumdisplays › Gilt für alle Displays › **Home Assistant** Adresse und einen
Zugriffstoken ein und prüfst die Verbindung. Nimm dafür einen **eigenen HA-Benutzer ohne Admin-Rechte**: Saga schließt Tore,
Türen, Schlösser und Alarmanlagen aus, erkennt aber nicht jeden harmlos benannten Schalter. Je Display gibst du dann im Reiter Freigaben (Karte **Zuhause**) einzelne Geräte frei (höchstens 20 Aktionen und 12 Anzeigen): Lampen, Schalter, Ventilatoren, Heizung/Klima, Mediaplayer,
Rollläden, Staubsauger und Szenen; Gruppen und Szenen nur, wenn jedes Mitglied selbst freigebbar ist. Ein Display bekommt nur Geräte, die du hier freigibst; neue Geräte in Home Assistant sieht es nicht von selbst. Beim Freigeben bekommt ein gewöhnliches Gerät alle seine Aktionen, ein sensibles (z. B. Fenster, Tore und Türen) zuerst keine; unter **Bearbeiten** › „Erweitert“ schränkst du die Aktionen ein oder hakst sie bewusst an. Aktionen erscheinen als
Knöpfe und per Sprache („Mach das Licht in der Küche an“), Anzeigen als Werte (z. B. Temperatur). Ohne Freigaben oder ohne
Anbindung zeigt das Display nichts davon.

**Jetzt läuft (Mediaplayer):** Ist ein Mediaplayer für ein Display freigegeben (als Anzeige oder Aktion), zeigt die Kachel „Zuhause“
ihn als Karte **Jetzt läuft** mit Titel, Künstler bzw. Serie und Folge, App, Cover und Fortschrittsbalken. Es gibt nur die Knöpfe, die
der Player laut Home Assistant kann: Abspielen/Pause, Vor, Zurück, Lauter, Leiser. Spielt gerade etwas (oder hat Saga es fürs Leiserstellen pausiert), nimmt die Kachel
dem gleich breiten Nachbarn darüber ein Feld ab, wenn sie selbst nur ein Feld hoch ist, und gibt es 10 Sekunden nach dem Ende wieder zurück; in einer zu kleinen Kachel zeigt sie nur Titel und Abspielen/Pause. Aus, bereit und nicht
verfügbar erscheinen ruhig bzw. ausgegraut, ohne Knöpfe. Das Cover holt Saga von Home Assistant (nur ein Bild vom eigenen Home
Assistant, höchstens 1 MB) – das Display erreicht Home Assistant nie selbst. Wer einen Player für ein Display freigibt, erlaubt damit
auch die Steuerung; Ein/Aus und eine Titelauswahl am Display gibt es nicht (Musik startest du per Sprache, siehe unten). Per Sprache: „Pause“, „weiter“, „lauter“, „leiser“, „nächstes
Lied“, „vorheriges Lied“ (auch auf Englisch und Spanisch) steuern den Player, der gerade spielt, wenn er im Raum des
Displays steht (Home-Assistant-Bereich gleich dem Raumnamen). Steht der einzige passende Player woanders, fragt das Display „Meinst du den X im Y?“
und handelt erst auf „ja“; bei mehreren fragt es, welchen du meinst. Läuft nichts, sagt es das. Mitten im Gespräch (Folgemodus) gilt ein
nacktes „weiter“ oder „Pause“ nur mit passendem Player im Raum, sonst beantwortet es die KI.

**Musik starten per Sprache („Spiel …“):** Ist Music Assistant (z. B. mit Navidrome) an Home Assistant angebunden, startet das Display
Musik auf einem Music-Assistant-Player, der für dieses Display freigegeben ist: „Spiel Queen“, „Spiel das Album Abbey Road“, „Spiel die
Playlist Abendmusik“, „Spiel das Lied Mondlied von Die Band“, „Spiel eine Folge von Fünf Freunde“ – auch „…im Wohnzimmer“ oder „…auf
Bad Radio“ (Englisch und Spanisch gehen ebenfalls). Ohne Ortsangabe nimmt Saga den Player im Home-Assistant-Bereich des Displays
(Raumname = Bereichsname); ist der unbekannt oder gibt es mehrere, fragt das Display kurz „Wo soll ich spielen: A oder B?“. Ein
ausdrücklich genannter Player geht auch ohne Bereich, ein nicht freigegebener nie. Gibt es den Namen nicht, sagt das Display es und
spielt nichts. **Hörspiele:** Hat ein Künstler überwiegend nummerierte Alben („Folge 1“, „Folge 2“ …), gilt jedes Album als Folge:
„Spiel eine Folge von X“ wählt eine zufällige Folge, spielt sie von vorn in Albumreihenfolge und hängt danach bis zu zehn weitere
Folgen in Zahlenfolge an; nach der letzten geht es mit Folge 1 weiter. Dafür braucht Saga einen Admin-Token für Home Assistant (wie bei den Bereichen). Wer einen Player für ein
Display freigibt, erlaubt damit auch, dort Musik zu starten. Betreiber können vorab mit `tools/musik_trockenlauf.py` prüfen, was
gespielt würde, ohne dass etwas erklingt.

**Musik beim Zuhören leiser:** Hört das Display zu oder antwortet es, stellt Saga **spielende Player im selben Home-Assistant-Bereich
wie das Display** auf 30 % ihrer Lautstärke und danach wieder zurück – nur, wenn niemand inzwischen selbst gedreht hat. Player ohne
Lautstärke-Angabe (z. B. Apple TV) pausiert Saga stattdessen und setzt sie danach fort, wenn sie vorher spielten und niemand
eingegriffen hat. Meldet das Display nichts mehr, geht es nach spätestens 45 Sekunden zurück; ist Home Assistant dann nicht erreichbar, versucht Saga es bis zu einer Stunde lang weiter. Eine pausierte Wiedergabe setzt Saga nur bis 5 Minuten danach fort. Der Raumname des Displays (Einstellungen › Raumdisplays)
muss genau dem Namen des Home-Assistant-Bereichs entsprechen (Groß-/Kleinschreibung und Umlaute egal); ist der Bereich eines Players
oder der Raum unbekannt, fasst Saga ihn nicht an. Zwei Schalter je Display (Einstellungen › Assistent, ab Werk an): „Musik beim
Zuhören leiser stellen“ und „Player ohne Lautstärkeregelung pausieren“. Nennst du einen Player ausdrücklich („Pause im Wohnzimmer“,
„lauter auf dem Apple TV“), nimmt Saga ihn, wenn er für dieses Display freigegeben ist – auch ohne Bereich. Sagst du „lauter“ oder „Pause“, während Saga gerade leiser gestellt oder pausiert hat, gilt das für die Musik von vorher: „lauter“ rechnet vom alten Wert und die Musik bleibt dann so, „Pause“ lässt sie pausiert, „weiter“ setzt fort. Zwei Displays im selben Bereich fassen einen Player nur einmal an; zurück geht es, wenn das letzte fertig ist.

**Darstellung:** Je Display (Einstellungen › Assistent): Assistentenname, Tonfall, Aktivierungswort, Sprache,
**Erscheinungsbild** (Theme: Hell, Dunkel, Saga, Sayuri, Pergament; auch per Sprache mit „Theme Pergament“), Bewegung reduzieren, automatische Helligkeit
und wie lange erledigte Punkte sichtbar bleiben.

**Stimme (ElevenLabs):** Ab Werk spricht das Display mit der lokalen Stimme (Piper auf dem Display). Im Reiter **Assistent & Sprache** (Karte **Stimme**) kannst du je Display auf **ElevenLabs** umstellen (Modell `eleven_v4_turbo`). Dann gehen die Antworttexte satzweise über Saga an
ElevenLabs, einen Cloud-Dienst in den USA – der Hinweis steht an der Auswahl. Den API-Schlüssel trägst du selbst ein, einmal unter Gilt für alle Displays › **Stimme (ElevenLabs)**; er gilt für dein ganzes
Konto, wird verschlüsselt gespeichert und nie wieder angezeigt (nur „gespeichert“). Ohne eigene Voice-ID spricht eine allgemeine Stimme
aus der ElevenLabs-Bibliothek; eine eigene Stimme trägst du als Voice-ID ein (leer = wieder die allgemeine). Du kannst eine
Obergrenze für Zeichen pro Tag und pro Monat setzen; darunter siehst du, wie viele Zeichen heute und in diesem Monat verbraucht sind. Ist
ElevenLabs nicht erreichbar, zu langsam (der erste Ton kommt nicht innerhalb von etwa 1,5 Sekunden), der Schlüssel falsch oder das Kontingent
bzw. deine Grenze erreicht, spricht das Display mit der lokalen Stimme weiter – es bleibt nie stumm. Eigene Sätze des Displays – Timer,
Fehlermeldungen und „nicht verstanden“ – kommen immer von der lokalen Stimme, ohne Netz und ohne Wartezeit; nur Antworten von Saga gehen an
ElevenLabs. Unter dem Zähler steht, wann die Cloud-Stimme zuletzt geklappt hat und – falls es einen gab – der letzte Fehler mit Uhrzeit und
Grund (z. B. „Stimme bei ElevenLabs nicht gefunden – in ElevenLabs unter „Meine Stimmen“ hinzufügen oder die Voice-ID prüfen“). **Stimme
testen** holt einen kurzen Satz mit deinem Schlüssel und deiner Stimme und zeigt Erfolg oder Grund an, ohne dass etwas abgespielt wird
(zählt wie sonst ein paar Zeichen). Saga schreibt weder Texte noch den
Schlüssel ins Log; die Logzeile `stimme: display=… zeichen=… erstes_byte_ms=… gesamt_ms=… status=…` enthält nur Zahlen und Fehlercodes.

**Eigene Stimme (Server im LAN):** Statt ElevenLabs kann ein eigener Sprachdienst (TTS-Server) im Heimnetz die Antworten sprechen –
die Texte verlassen das Heimnetz dann nicht. Die Adresse trägt der Admin einmal für den ganzen Server ein: Admin-Bereich › KI-Assistent ›
**Eigene Stimme (Server im LAN)**, z. B. `http://stimme.lan:8003` (leer = aus). Saga hängt `/tts-strom` an und erwartet rohen Ton
(PCM, 16 Bit, mono, 24 kHz) als Strom. Erlaubt sind nur Adressen im eigenen Netz (privat: 10.x, 172.16–31.x, 192.168.x, IPv6 fc00::/7);
beim Speichern löst Saga den Namen auf, merkt sich die Adressen und verbindet sich später nur mit genau diesen – ohne Weiterleitungen.
**Verbindung testen** schickt einen kurzen Satz und zeigt, nach wie vielen Millisekunden der erste Ton kam (ohne zu speichern).
Danach wählt jede Person in der Karte **Stimme** je Gerät **Eigene Stimme (Server)**: Echo-Dots wahlweise ElevenLabs (Standard) oder
die eigene Stimme; Displays wie bei ElevenLabs mit Rückfall auf die lokale Stimme, ohne Zeichenkontingent (Saga rechnet den Ton
dafür auf die 22,05 kHz der Display-Stimme um). Das Display holt jeden Satz einzeln; kommt bei einem Satz der erste Ton
nicht innerhalb von 1,5 s (oder stockt er 1,5 s), spricht das Display diesen Satz und alle weiteren Sätze dieser Antwort lokal –
erst die nächste Antwort versucht es wieder mit der eigenen Stimme. Ein Wechsel der Stimme mitten in einer Antwort ist dort
also möglich, etwa wenn der Stimm-Server gerade eine andere Anfrage erzeugt. Beim Echo spricht bei einem
Ausfall Piper (falls eingeschaltet), sonst kommt der Fehlerton. Ein Echo schickt den ersten Satz sofort und den Rest der Antwort in
einem Stück, weil der Dienst nur eine Anfrage gleichzeitig erzeugt. Fehlt die Adresse, steht an der Auswahl ein Hinweis.

**Layout-Editor:** Unter **Layout** legst du fest, was der Ruhebildschirm zeigt: ein Raster aus **4 × 3 Feldern**, in das
Kacheln einrasten (Uhr und Datum, Termine, Listen, Zuhause, Timer, „Zuletzt gesagt“; je Typ höchstens eine). Standard: links
oben Uhr, darunter Termine, rechts oben Liste, darunter Zuhause. Bedienen:

- **Ziehen:** Kachel mit Maus oder Stift ziehen; am Handy erst lange drücken (sonst scrollt die Seite).
- **Tastatur:** Kachel wählen (Tab), dann mit den Pfeiltasten oder Pfeil-Knöpfen verschieben; Größe und Entfernen über die
  Knöpfe. Stößt eine Kachel an eine gleich große Nachbarin, tauschen beide den Platz.
- **Standard wiederherstellen** setzt zurück; **Speichern** schreibt das Layout. Das Display übernimmt es **in spätestens
  30 Sekunden**. Ältere Display-Versionen kennen das Layout nicht und zeigen weiter ihre feste Ansicht.

Das Layout enthält nur die Anordnung; Inhalte kommen weiterhin nur aus den Freigaben. Hat ein Display keine
Home-Assistant-Freigaben, übernimmt eine Nachbarkachel die Fläche von „Zuhause“.

**Sprache, Kontingent und Grenzen:**

- **Spracherkennung** läuft ab Werk auf dem Display selbst. Der Schalter **Spracherkennung über Saga** (je Display, ab Werk
  aus) schickt die Aufnahme stattdessen an Saga und den Diktat-Dienst des Admins. Er braucht diesen Dienst, die KI-Gruppe des
  Admins für dein Konto und ausgeschaltetes „Diktat nur auf dem Gerät“ (Einstellungen › Assistent); ändert der Admin den Dienst, musst
  du neu bestätigen.
- **Diktat-Kontingent:** Aufnahmen über Saga zählen für **dich als Besitzer**, nicht je Display: 30 pro Stunde und 120 pro Tag
  gemeinsam für Web-Diktat und alle deine Displays. Gleichzeitig darf jedes Display **eine** Aufnahme senden, du insgesamt
  höchstens drei Displays zusätzlich zum Web-Diktat; sonst kommt „beschäftigt“. Serverweit laufen höchstens zwei Aufnahmen
  gleichzeitig (sonst „zu viele gleichzeitig“). Eine Aufnahme dauert höchstens 60 s (2 MB).
- **KI-Kontingent:** Mit Sagas Schlüssel gilt eine Grenze **je Person und Tag** (Admin, Standard 200 Anfragen, alle Displays
  zusammen) und optional eine Monats-Notbremse in Tokens für den ganzen Server. Ist sie leer, sagt das Display das; einfache deutsche Sätze (Liste,
  Uhrzeit, Timer, Licht, Theme) gehen weiter, weil Saga sie ohne KI erledigt. Mit eigenem Anthropic-Schlüssel entfallen beide
  Grenzen (das Limit je Display von 10 Anfragen pro Minute und 120 pro Stunde bleibt); ein kaputter eigener Schlüssel fällt nie auf Sagas
  Schlüssel zurück. Rat: einen eigenen Workspace mit Ausgabenlimit bei Anthropic nutzen.

**Was passiert mit dem Gesagten?** (steht auch aufklappbar in den Einstellungen) Die Sprache wird auf dem Display erkannt; nur
mit dem Schalter „Spracherkennung über Saga“ geht die Aufnahme an Saga und den Diktat-Dienst und wird nur im Speicher
verarbeitet. Der erkannte Text geht an Saga und, wenn die Raumdisplay-KI aktiv ist, an Anthropic (Claude), zusammen mit dem
laufenden Gespräch (es endet nach 90 Sekunden Pause), dem Raum, den Namen der Freigaben und, soweit nötig, deren Inhalten.
Einfache deutsche Sätze erledigt Saga ohne Anthropic. Gespeichert werden nur die Listeneinträge und Aktionen, die du verlangt
hast (auch ein Wechsel des Erscheinungsbilds); der Text steht weder in Datenbank noch Log (Saga zählt nur Anfragen und Tokens,
bei der Spracherkennung über Saga auch die Länge der Aufnahmen).

### Konto, Kalender, Immich, Apps

Im Benutzermenü oben rechts unter **Einstellungen** (je ein Reiter):

- **Konto:** Name, E-Mail, Passwort ändern (bei LDAP/SSO-Konten beim Anbieter). Nach einem Passwortwechsel
  werden andere Browser-Sitzungen **und alle angemeldeten Apps** abgemeldet – außer dieser Sitzung und der App,
  in der du gerade bist. Die Apps melden sich dann einmal neu an. Hier lässt sich auch der **öffentliche Name**
  ändern (siehe „Seiten veröffentlichen“).
- **Kalender:** CalDAV-Konten verbinden (Nextcloud: `https://cloud.example.org/remote.php/dav/`).
  Am besten ein eigenes App-Passwort nur für Kalender anlegen.
- **Verbundene Dienste:** Immich, BookOrbit und Nextcloud stehen als Karten nebeneinander; das Etikett („Verbunden“, „Nicht verbunden“, „Anmeldung abgelaufen“) zeigt den Zustand, „Verbinden“ klappt das Formular auf. Unten führt „Zugriff von außen“ zu API-Tokens und Verbundenen Apps.
- **Immich:** Adresse und einen API-Schlüssel mit den Rechten `album.read`, `asset.read`, `asset.view`,
  `asset.download`, `user.read` eintragen. Dann gibt es Fotos als Bilder und Titelbilder.
- **Nextcloud:** deine eigene Nextcloud verknüpfen (Login Flow, eigenes App-Passwort; „Trennen“ widerruft es) – für
  Nextcloud-Dateien in Seiten (siehe „Seiten und Datenbanken“).
- **Mein Backup:** deinen eigenen Workspace verschlüsselt in **dein eigenes** Ziel sichern (drei Schritte: Ziel, Schlüssel, Zeitplan; alle Einstellungen dort speichern sofort) (siehe „Persönliches
  Backup“ in Abschnitt 11).
- **Apps & Geräte:** eine Liste aller angemeldeten Apps. Zu jeder gehört ein kleiner Schlüssel für Widget,
  Teilen-Erweiterung und Kurzbefehle; **Abmelden** entfernt beides. Von Hand erzeugte Schlüssel (z. B. für
  Skripte) stehen in der Karte „Weitere Schlüssel“. Geräte, die lange nicht benutzt wurden, tragen das Etikett „Lange nicht benutzt“.
- **App per QR-Code anmelden:** unter „Apps & Geräte“ zeigt **QR-Code zeigen** einen QR-Code, der zwei Minuten gilt
  und nur einmal benutzt werden kann. Mit der Handy-Kamera scannen – die App übernimmt Serveradresse
  und Anmeldung, ganz ohne Passwort-Eingabe am Gerät. Nach dem Scan zeigt der Browser Gerätename, Plattform
  und Adresse; erst mit **Zulassen** (binnen 90 Sekunden) wird die App angemeldet. Scannen zwei Geräte denselben
  Code, bricht Saga ab. Ältere Apps müssen dafür aktualisiert werden oder melden sich über den Browser an. Für die Mac- und Linux-App gibt es darunter
  **„Link kopieren“**: den Kopplungslink in der App bei der Anmeldung einfügen.
- **Anmeldung in der App über den Browser:** Die App öffnet die Anmeldeseite von Saga. Bist du dort schon
  angemeldet, fragt Saga nach („App anmelden?“) – nur bestätigen, wenn du die Anmeldung gerade selbst in der
  App gestartet hast. Meldest du dich in diesem Fenster gerade erst an (Passwort oder SSO), entfällt die
  Rückfrage. **Abbrechen** führt zurück in die App.

Öffentliche Kalender- und Immich-Server (https) gehen immer. **Server im Heimnetz** (z. B.
`192.168.1.20` oder `nextcloud.lan`) muss der Admin unter Allgemein freigeben – das schützt das interne Netz
davor, über Saga abgefragt zu werden. Saga verbindet sich dabei direkt mit der geprüften Adresse; ein
Ausgangs-Proxy (`HTTPS_PROXY`/`HTTP_PROXY`) wird für Kalender und Immich **nicht** benutzt.

![Einstellungen](screenshots/einstellungen.png)

### API, Webhooks und KI-Werkzeuge (MCP)

Unter **Einstellungen → API & Zugriffe** legst du **API-Tokens** für Skripte, Automationen und KI-Werkzeuge an: Name, Bereiche
(je Bereich „Kein Zugriff“, „Lesen“ oder „Lesen & Schreiben“), Laufzeit und optional **nur bestimmte Seitenbäume** (Seiten-IDs; die ID steht in der Adresse
hinter `#`). Vorher fragt Saga noch einmal nach dem Passwort. Der Token erscheint **nur einmal** – gleich sicher ablegen.
Ein Token kann nie mehr als dein Konto; „Widerrufen“ sperrt ihn sofort.

- **REST-API** unter `/api/v1/…` – z. B. eine Seite als Markdown lesen:
  `curl -H "Authorization: Bearer sga_…" "https://saga.example.org/api/v1/pages/12?format=markdown"`
- **Webhooks:** Saga meldet Änderungen (neue Seiten, geänderte Datenbank-Einträge, Kommentare, Aufgaben …) per HTTP-POST
  an eine Adresse, signiert mit HMAC-SHA256. Die Meldung enthält keine Inhalte, nur IDs, Titel und wer es war.
- **MCP-Server** für KI-Werkzeuge wie Claude: Adresse `https://saga.example.org/mcp`, Token mit Bereich „MCP-Server“.
  Beispiel für Claude Code:
  `claude mcp add --transport http saga https://saga.example.org/mcp --header "Authorization: Bearer sga_…"`
  oder in einer Konfigurationsdatei:

  ```json
  {"mcpServers": {"saga": {"type": "http", "url": "https://saga.example.org/mcp",
                           "headers": {"Authorization": "Bearer sga_…"}}}}
  ```

  **Claude (claude.ai, Desktop, Handy) als eigener Connector:** Unter Einstellungen → Connectors einen eigenen Connector
  mit der Adresse `https://saga.example.org/mcp` anlegen, **Authentifizierung „Keine Anmeldung“** wählen und einen
  **Header** `x-api-key` (aus der Auswahlliste) mit dem Token als Wert (ohne „Bearer“) hinzufügen. Eigene Header-Namen
  erlaubt Claude dort nur nach Freigabe; Saga nimmt das Token deshalb auch über `X-API-Key` an. Die Adresse muss aus dem Internet erreichbar sein,
  weil Claude den Server von Anthropics Servern aus aufruft.

  Bilder in Seiten (etwa Screenshots in einer Fehlermeldung) kann die KI mit dem Werkzeug `get_image` ansehen – verkleinert,
  ohne Standortdaten und nur, wenn der Token die Seite mit dem Bild sehen darf. Mit dem Bereich „Dateien hochladen“
  (`write:files`) kann sie auch Bilder einfügen: `upload_image` lädt ein Bild (PNG, JPEG, WebP, GIF) hoch, danach steht
  es als `![Alt](/files/<id>)` im Markdown der Seite. Eingebettete `data:`-Bilder übernimmt Saga ebenso; Bilder von
  fremden Adressen lädt Saga nicht nach, sie bleiben Links.

  Seiten, die andere geschrieben haben, können Anweisungen an die KI enthalten (Prompt-Injection). Gib KI-Tokens deshalb
  nur die nötigen Seitenbäume und möglichst nur Lese-Bereiche.

Alle Endpunkte, Ereignisse und Beispiele: [docs/API.md](API.md). Der Admin schaltet API, Webhooks und MCP unter
**Allgemein → API, Webhooks und MCP** an oder ab (auch nur für eine Gruppe), legt Höchstzahl, Laufzeit und
Ratenbegrenzung fest und kann alle Tokens eines Kontos widerrufen. Webhook-Ziele im Heimnetz gehen nur über
„Freigegebene interne Hosts“.

### Passkeys und Zwei-Faktor-Anmeldung

Unter **Einstellungen → Sicherheit** schützt du ein lokales oder LDAP-Konto zusätzlich zum
Passwort (SSO-Konten machen das beim Anmeldedienst, siehe unten):

- **Passkeys:** Der Browser bzw. das Handy legt einen Schlüssel an, der im Passwort-Manager des Geräts liegt
  (iCloud-Schlüsselbund, Google Passwortmanager, 1Password, Bitwarden …) oder auf einem Sicherheitsschlüssel
  (YubiKey). Damit meldest du dich **ganz ohne Passwort** an – auf der Anmeldeseite „Mit Passkey anmelden“ oder
  direkt aus der Vorschlagsliste beim Benutzernamen – und Fingerabdruck, Gesicht oder Geräte-PIN bestätigen.
  Meldest du dich mit Passwort an, dient der Passkey als zweiter Faktor. Mehrere Passkeys je Konto sind möglich
  (z. B. Handy und Laptop); jeder hat einen Namen, „angelegt“ und „zuletzt benutzt“.
- **Authenticator-App** (TOTP: Aegis, 2FAS, Google/Microsoft Authenticator …): QR-Code scannen oder den
  Schlüssel abtippen, dann einen Code eingeben. Saga fragt den 6-stelligen Code nach dem Passwort ab; jeder Code
  gilt nur einmal.
- **Wiederherstellungscodes:** Mit dem ersten Faktor bekommst du 10 Einmal-Codes – ausdrucken oder im
  Passwort-Manager speichern, Saga zeigt sie nur einmal. Damit kommst du hinein, wenn Handy oder Passkey fehlen.
  „Neue Codes erzeugen“ macht die alten ungültig.

**Anmeldung:** Passwort richtig → Saga fragt nach dem zweiten Faktor (Passkey, Code oder Wiederherstellungscode).
Dieser Zwischenschritt gilt 5 Minuten und nur in diesem Browser; nach 5 falschen Codes ist für 15 Minuten Pause.
Einen „Diesem Browser vertrauen“-Haken gibt es bewusst nicht.

**Bestätigen vor Änderungen (ab 2.4 strenger):** Einen zweiten Faktor **entfernen** (Passkey, Authenticator-App)
verlangt immer eine ausdrückliche Bestätigung mit Passwort, Code oder Passkey, die höchstens 5 Minuten alt ist – eine
frische Anmeldung allein reicht nicht. Dieselbe Bestätigung braucht es, um **einen weiteren Faktor hinzuzufügen** oder
**neue Wiederherstellungscodes** zu erzeugen, sobald das Konto schon einen Passkey oder eine Authenticator-App hat; nur
die Ersteinrichtung geht weiter innerhalb von 5 Minuten nach der Anmeldung. Ein Faktor, der erst nach der Anmeldung
dieser Sitzung dazukam, zählt dabei nicht und wird im Dialog nicht angeboten. So kann jemand, der eine fremde Sitzung
übernommen hat, keinen eigenen Passkey anlegen und damit die echten Faktoren entfernen. Saga fragt im Web von selbst
nach und macht danach weiter. „Chats neu beginnen“ lässt sich ebenso mit Passwort, Passkey oder Code bestätigen.

**Apps:** Die Anmeldung in den Apps läuft über die Anmeldeseite von Saga im System-Browserfenster – dort erscheint
der zweite Schritt genauso, Passkeys funktionieren darin auf iPhone, iPad, Mac und Android. Bereits angemeldete
Apps bleiben angemeldet, auch wenn du 2FA einschaltest oder der Admin sie verlangt. Die QR-Code-Kopplung braucht
keinen zweiten Schritt (sie startet in einer schon angemeldeten Sitzung). Verlangt der Admin 2FA für alle und dein
Konto hat noch keinen Faktor, führt eine **neue** App-Anmeldung zuerst zur Einrichtung („Weiter“ geht danach zurück
zur App); einen QR-Code zum Koppeln gibt es erst danach.

**Voraussetzung für Passkeys:** `BASE_URL` mit Rechnernamen und `https://` (z. B. `https://saga.example.org`;
nur `http://localhost` geht ohne https). Ruft man Saga über eine andere Adresse auf als `BASE_URL`, erklärt Saga
das, statt still zu scheitern. Passkeys gehören zur Domain: Wird `BASE_URL` später auf eine andere Domain
umgestellt, funktionieren bestehende Passkeys nicht mehr (Anmeldung mit Passwort + Code/Wiederherstellungscode
geht weiter). Soll ein Passkey für mehrere Subdomains gelten, `PASSKEY_RP_ID` auf die gemeinsame Domain setzen.
Im **Admin-Bereich** gehen Passkeys nur, wenn `ADMIN_URL` unter derselben Domain läuft – sonst dort Code oder
Wiederherstellungscode verwenden. Verlangt die Richtlinie einen Faktor, richtet ein Admin ohne Faktor dort deshalb
eine Authenticator-App ein (Passkeys auf der Hauptseite unter „Anmeldung & Sicherheit“).

**SSO (OIDC):** Saga bietet SSO-Konten keine eigene 2FA an – der Anmeldedienst (z. B. Keycloak) fragt den
zweiten Faktor ab. Mit dem Admin-Schalter „Bei SSO einen zweiten Faktor verlangen“ lässt Saga SSO-Anmeldungen
nur zu, wenn der Anbieter einen meldet (`amr` mit `mfa`, `otp`, `hwk` …) oder einen der eingetragenen `acr`-Werte
(die Saga beim Anbieter auch anfragt).

**Handy verloren:** mit einem Wiederherstellungscode anmelden und den Faktor neu einrichten. Ohne Codes setzt der
Admin den zweiten Faktor zurück (Abschnitt 5) – oder, wenn der Admin selbst nicht mehr hineinkommt, auf dem Server
`docker compose exec saga python run.py 2fa-zuruecksetzen <name>` (Abschnitt 2).

### Profilbilder

Statt der farbigen Initialen zeigt Saga ein **Profilbild** – in der Kopfzeile, bei Kommentaren, in der Anwesenheit
auf einer Seite, in Benachrichtigungen, im Teilen-Dialog und in der Personensuche, im Chat (Liste, Unterhaltung,
Mitglieder) und beim Versionsverlauf („von …“). Ohne Bild bleiben die Initialen.

- **Eigenes Bild:** Einstellungen → Profil → Profilbild → „Bild hochladen …“. Im Browser wählst du einen
  quadratischen Ausschnitt (verschieben, zoomen). Erlaubt sind PNG, JPEG, GIF, WebP und HEIC bis `AVATAR_MAX_MB`
  (Standard 5 MB). Der Server kodiert jedes Bild neu (64/128/256 Pixel, WebP und PNG/JPEG) und entfernt dabei alle
  Metadaten (EXIF mit Kamera, Ort, Datum). „Eigenes Bild entfernen“ löscht es wieder.
- **Gravatar nur mit Einwilligung (ab 2.4):** Wer kein eigenes Bild hat und es in den Einstellungen einschaltet
  („Gravatar verwenden, wenn ich kein eigenes Bild habe“, ab Werk **aus**), bekommt – wenn das Konto eine
  E-Mail-Adresse hat – sein [Gravatar](https://gravatar.com). Datenschutz: Dabei geht ein Hash der E-Mail-Adresse
  (SHA-256) an Gravatar; **nur der Server** fragt dort und speichert das Ergebnis einen Tag – auch „kein Bild“.
  Browser und Apps fragen nie selbst bei Gravatar; Gravatar erfährt also nicht, wer sich ein Bild ansieht. Der Admin
  kann Gravatar für alle verbieten (Allgemein → Profilbilder). Auch Konten, die vor 2.4 schon bestanden, starten nach
  dem Update mit „aus“ (der alte Standard „an“ war keine Einwilligung); wer Gravatar will, schaltet es einmal neu ein.
- **Bild vom Anmeldedienst (optional, Admin):** „Bild aus dem SSO übernehmen“ nimmt die Adresse aus dem
  OIDC-Claim `picture` (abgeholt vom Server, nicht vom Browser), „Bild aus LDAP übernehmen“ liest `jpegPhoto`
  bzw. `thumbnailPhoto` bei der Anmeldung. Interne Adressen holt Saga nur, wenn sie unter „Freigegebene interne
  Hosts“ stehen (Schutz vor SSRF); abgeholte Bilder sind auf 2 MB und wenige Sekunden begrenzt.
- **Reihenfolge:** eigenes Bild → Bild vom Anmeldedienst → Gravatar → Initialen.
- **Wer sieht das Bild?** Die Bildadressen enthalten einen nicht erratbaren Schlüssel (`/api/avatar/<schlüssel>`);
  abrufen können sie nur angemeldete Personen (bzw. Apps). Konten lassen sich darüber nicht durchzählen. Auf
  **veröffentlichten Seiten** erscheint dein Bild neben „@name“ nur, wenn du „Auch auf meinen veröffentlichten
  Seiten zeigen“ einschaltest (Standard: aus).
- **Föderation:** Personen anderer Saga-Instanzen zeigen ihr Bild ebenfalls. Dein Server holt es signiert bei
  deren Instanz ab (höchstens 512 KB), kodiert es neu und speichert es einen Tag; beim Trennen der Verbindung
  wird der Zwischenspeicher gelöscht.
- **Konto löschen** entfernt Bild, Einstellungen und alle zwischengespeicherten Bilder dieses Kontos.

### Sprache

Saga spricht Deutsch, Englisch, Spanisch, Russisch (Русский) und Thai (ไทย); diese Anleitung gibt es auf Deutsch, Englisch
und Spanisch. Welche Sprache du siehst, entscheidet sich in dieser Reihenfolge:

1. deine eigene Wahl unter **Einstellungen** → **Konto** → **Sprache** (oder im Benutzermenü → **Sprache**) – gilt
   sofort und in jedem Browser, weil sie in deinem Konto gespeichert wird,
2. der **Umschalter 🌐 auf der Anmeldeseite** – für den fremden Rechner, der nicht deine Sprache spricht. Er gilt
   auch für den 2FA-Schritt, die Registrierung und die Fehlerseiten; der Browser merkt sich nur die Sprache (Cookie
   `saga_lang`, kein Tracking), „Automatisch (Browser)“ löscht sie wieder,
3. die Sprache der App, wenn eine App die Anmeldung im Browser öffnet,
4. die **Standardsprache**, die der Admin unter Allgemein festlegt,
5. die Sprache deines Browsers,
6. sonst Englisch (auch bei allen anderen Browsersprachen).

„Automatisch“ heißt jeweils: Die nächste Stufe entscheidet. Datum und Zahlen richten sich nach der gewählten
Sprache. Auch der Admin-Bereich hat einen Umschalter (Kopfzeile und Anmeldung). In den Apps wählst du die Sprache
unter Einstellungen → Sprache (Automatisch, Deutsch, English, Español, Русский, ไทย). Russisch und Thai sind
maschinell übersetzt – Verbesserungen von Muttersprachlern sind willkommen.

### Auf dem Handy

Saga passt sich kleinen Bildschirmen an und lässt sich als App zum Home-Bildschirm hinzufügen
(„Zum Home-Bildschirm“ im Browser-Menü). Bei den Seiten steht der Inhalt sofort oben; der Seitenbaum öffnet sich
als Schublade über den Knopf oben links. Das Block-Menü öffnet sich mit `/` als Leiste von unten – antippen oder
weitertippen (filtert) und `Enter`. Reiterleisten (Einstellungen, Admin-Bereich) lassen sich seitlich wischen.

<img src="screenshots/handy.png" width="320" alt="Saga auf dem Handy">

### Als App auf dem Computer installieren

In Chrome, Chromium, Brave und Edge lässt sich Saga wie eine App installieren: eigenes Fenster ohne Adressleiste, eigenes
Symbol in der App-Übersicht. Im **Benutzermenü** (Name oben rechts) steht dafür **„Als App installieren“** – der Eintrag
erscheint nur, wenn der Browser das Installieren anbietet, und verschwindet danach. Alternativ bietet der Browser es in der
Adressleiste oder im Browser-Menü an. Die installierte App ist dieselbe Web-Oberfläche (Anrufe, Teilen-Ziel und
Mitteilungen wie im Browser). Der Name unter dem Symbol ist „Saga“, bei einem eigenen Titel der Instanz dieser Titel
(höchstens 12 Zeichen). Firefox und Safari zeigen den Eintrag nicht; Safari am Mac legt Saga über **Ablage → Zum Dock
hinzufügen** als App ab, auf dem Handy: „Zum Home-Bildschirm“.

## 10. Websuche (optional)

Das Suchfeld kann zusätzlich im Web suchen – über eine eigene SearXNG-Instanz, die nur Saga erreicht:

```sh
# in der .env
COMPOSE_PROFILES=search
SEARXNG_URL=http://searxng:8080
SEARXNG_SECRET=<openssl rand -hex 32>
```

Danach `docker compose up -d`. Die Suchanfragen gehen nur an deinen Server, nicht direkt an Suchmaschinen.
Dieselbe Anbindung kann auch die KI nutzen („Websuche erlauben“ unter KI-Assistent, siehe oben).

## 11. Sicherung, Wiederherstellung, Updates

**Was gesichert werden muss:**

1. die Datenbank,
2. das Volume `saga-data` (Bilder und Dateien der Seiten),
3. die Datei `.env` (vor allem `SECRET_KEY`).

Am einfachsten erledigt das Saga selbst: **verschlüsselte Backups nach S3, in einen Ordner oder auf Nextcloud/WebDAV**
(Admin-Bereich → Backups, siehe unten). Von Hand geht es so:

```sh
# Datenbank sichern
docker compose exec -T db pg_dump -U saga -d saga -Fc > saga-$(date +%F).dump
# Dateien sichern
docker run --rm -v saga_saga-data:/data -v "$PWD":/backup alpine tar czf /backup/saga-data-$(date +%F).tgz -C /data .
```

```sh
# Wiederherstellen (leere Installation, gleicher SECRET_KEY)
docker compose up -d db
docker compose exec -T db pg_restore -U saga -d saga --clean --if-exists < saga-2026-10-13.dump
docker run --rm -v saga_saga-data:/data -v "$PWD":/backup alpine tar xzf /backup/saga-data-2026-10-13.tgz -C /data
docker compose up -d
```

(Der Volume-Name beginnt mit dem Ordnernamen des Projekts – `docker volume ls` zeigt ihn.)

Die Backups, die Saga selbst anlegt (`/data/backups`, siehe Updates), spielst du mit
`python run.py restore` zurück (Abschnitt „Zurück zur vorigen Version“), nicht mit dem `pg_restore` im
Datenbank-Container: Sie stammen von `pg_dump` 17 aus dem Saga-Image, und `pg_restore` 16 aus `postgres:16`
meldet dafür „unsupported version (1.16) in file header“.

### Verschlüsselte Backups (S3, Ordner, Nextcloud/WebDAV)

Admin-Bereich → **Backups**: Saga sichert jeden Tag (Uhrzeit wählbar) die Datenbank, die Dateien (`/data/files` ohne
Vorschaubilder, `/data/chat`, `/data/svc-icons`) und auf Wunsch die Schlüssel aus der `.env` (`SECRET_KEY`,
`CAL_SECRET_KEY`) – verschlüsselt – in ein Ziel: **S3** (MinIO, Garage, Backblaze B2, Hetzner Object Storage, Wasabi,
AWS …), einen **Ordner im Container** (z. B. ein eingebundenes Laufwerk oder eine NAS-Freigabe) oder **WebDAV**
(Nextcloud, ownCloud, Storage-Box …). Die lokalen Backups vor Updates (`/data/backups`, `run.py backup`/`restore`)
bleiben unverändert. Das Server-Backup enthält die Daten **aller** Personen – das Ziel sollte dafür gedacht sein (eigener
Bucket bzw. eigenes Konto), nicht der private Cloud-Speicher von jemandem.

1. **Ziel verbinden** – Art wählen:

   **S3.** Endpunkt (`https://host[:port]`, ohne Bucket), Region (leer = `us-east-1`; Garage: `garage`, Hetzner z. B.
   `fsn1`, Backblaze z. B. `eu-central-003`), Bucket (muss existieren – Saga legt keinen an), Präfix (Ordner im
   Bucket, Standard `saga-backups`), Access-Key und Secret-Key (beide verschlüsselt gespeichert wie die anderen
   Admin-Geheimnisse). Adressierung „automatisch“ nimmt bei AWS virtual-hosted (`https://bucket.host/…`), sonst
   path-style (`https://host/bucket/…`, MinIO/Garage) – bei Bedarf fest einstellen. Saga signiert jede Anfrage selbst
   (AWS-Signatur v4, keine Zusatzbibliothek) samt SHA-256 des Inhalts, große Dateien gehen als Multipart-Upload (Teile
   `BACKUP_CHUNK_MB`, Standard 32 MB; abgebrochene Uploads verwirft Saga). Empfehlung: ein Schlüssel nur für diesen
   Bucket mit Lesen/Schreiben/Löschen/Auflisten; Versionierung oder Object Lock schützen zusätzlich davor, dass ein
   übernommener Server die Backups löscht – alte Versionen dann per Lebenszyklus-Regel des Buckets aufräumen (Saga löscht
   nach der Aufbewahrungsregel unten). S3 meldet keinen freien Platz; die Prüfung davor entfällt.

   **Ordner im Container.** Nur unterhalb der Wurzeln in `SAGA_BACKUP_DIRS` (Standard `/backup`, mehrere mit Komma);
   Pfade mit `..` oder Symlinks nach draußen lehnt Saga ab. Den Ordner als zusätzliches Volume einbinden und dem
   Saga-Benutzer (UID 10001) Schreibrechte geben:

   ```yaml
   # docker-compose.yml, Dienst saga
       volumes:
         - saga-data:/data
         - ./certs:/certs:ro
         - /srv/saga-backups:/backup        # zusätzliches Volume für Backups (Host-Ordner oder NAS-Mount)
   ```

   ```sh
   sudo mkdir -p /srv/saga-backups && sudo chown 10001 /srv/saga-backups
   docker compose up -d
   ```

   Im Admin-Bereich dann `/backup` (oder `/backup/saga`) eintragen. Liegt der Ordner auf demselben Server, schützt er nur
   vor Fehlern in Saga oder der Datenbank, nicht vor dem Verlust des Servers – den Ordner zusätzlich woandershin kopieren
   (restic, rsync …); die Dateien sind schon verschlüsselt.

   **WebDAV/Nextcloud.** Bei Nextcloud reicht die Adresse (`https://cloud.example.org`): Saga erkennt Nextcloud, zeigt
   einen Anmelde-Link, du meldest dich in Nextcloud an und erlaubst den Zugriff (Login Flow v2). Saga speichert nur den
   Anmeldenamen und ein eigenes **App-Passwort** (verschlüsselt); „Trennen“ widerruft es in Nextcloud. Anderes WebDAV:
   Adresse des Ordners plus Benutzer und Passwort. Empfehlung: ein **eigenes Nextcloud-Konto** nur für die Backups (ein
   App-Passwort darf alles, was das Konto darf) mit kurzem Papierkorb und wenigen Versionen – gelöschte alte Backups
   zählen sonst im Papierkorb weiter zum Speicherplatz. Interne Adressen (Homelab) gehen ohne weitere Freigabe.
2. **Schlüssel.** Verschlüsselt wird mit [age](https://age-encryption.org) und einem **öffentlichen** Schlüssel. Entweder
   „Schlüsselpaar erzeugen“: Saga zeigt den privaten Schlüssel genau einmal (Text und Download
   `saga-backup-<server>.key`) und speichert ihn **nicht** – zur Bestätigung die letzten 6 Zeichen eintippen. Oder einen
   eigenen öffentlichen Schlüssel eintragen (`age-keygen -o saga-backup.key` auf deinem Rechner, die Zeile
   `# public key: age1…` übernehmen; auch `ssh-ed25519 …` geht). Mehrere Empfänger sind möglich (z. B. ein Zweitschlüssel
   im Tresor). Ohne privaten Schlüssel lässt sich kein Backup wiederherstellen – auch nicht von uns.
3. **Zeitplan und Aufbewahrung.** „Täglich automatisch sichern“, Uhrzeit (Zeitzone `TIMEZONE`), Aufbewahrung
   „Großvater-Vater-Sohn“: Standard 7 tägliche, 4 wöchentliche, 6 monatliche (je Tag/Woche/Monat der neueste Lauf; Läufe
   der letzten 24 Stunden bleiben immer). Vor dem Hochladen prüft Saga den freien Platz, danach Größe und Prüfsumme (bis
   `BACKUP_VERIFY_MB` sofort, größere Dateien sonntags). Große Dateien gehen bei Nextcloud in Stücken (Chunking v2), bei
   S3 als Multipart-Upload.
   Der Lauf hat niedrige Priorität (`nice`/`ionice`); laufen mehrere Saga-Prozesse an derselben Datenbank, sichert nur
   einer.
4. **Fehler.** Status im Admin-Bereich (letzter Erfolg, nächster Lauf, Verlauf). Schlägt ein Lauf fehl oder gab es seit
   48 Stunden keinen Erfolg, bekommen alle Admins eine Benachrichtigung (Glocke und, wenn eingerichtet, aufs Handy);
   optional zusätzlich ein Webhook (ntfy-Topic, Gotify `…/message?token=…` oder beliebige Adresse).

**Was im Ziel liegt** – je Lauf ein Ordner (bei S3: Präfix) `saga-JJJJMMTT-hhmmss/`:

| Datei | Inhalt |
|---|---|
| `db.dump.age` | Datenbank (`pg_dump --format=custom`, vor dem Verschlüsseln mit `pg_restore --list` geprüft) |
| `dateien.tar.age` | `files/` (ohne `thumbs`), `chat/`, `svc-icons/` |
| `geheimnisse.env.age` | `SECRET_KEY`, `CAL_SECRET_KEY` (abschaltbar) |
| `manifest.json.age` | Prüfsummen der unverschlüsselten Inhalte |
| `manifest.json` | unverschlüsselt, ohne Namen/Hostnamen: Saga-Version, Schema-Stand, Größen und SHA-256 der `.age`-Dateien, Fingerabdrücke der Schlüssel. Wird zuletzt hochgeladen – ein Ordner ohne `manifest.json` ist unvollständig. |

**Wiederherstellen mit Saga** (neuer Server, Stack wie in Abschnitt 2 aufgesetzt):

```sh
# 1. Geheimnisse lesen und SECRET_KEY / CAL_SECRET_KEY in die .env übernehmen (Datei aus dem Ziel, z. B. per Nextcloud-Client)
age -d -i saga-backup.key geheimnisse.env.age
# 2. Saga stoppen, Lauf holen, prüfen, entschlüsseln, Datenbank + Dateien zurückspielen
docker compose stop saga
docker compose run --rm -v "$PWD/saga-backup.key:/key:ro" \
  -e SAGA_BACKUP_S3_ENDPOINT=https://s3.example.org -e SAGA_BACKUP_S3_BUCKET=saga-backups \
  -e SAGA_BACKUP_S3_ACCESS_KEY='…' -e SAGA_BACKUP_S3_SECRET_KEY='…' -e SAGA_BACKUP_S3_PREFIX=saga-backups \
  saga python run.py restore --schluessel /key saga-20261019-032000
docker compose up -d
```

Das Ziel für einen frischen Stack kommt aus der Umgebung:

| Ziel | Angaben |
|---|---|
| S3 | `SAGA_BACKUP_S3_ENDPOINT`, `SAGA_BACKUP_S3_BUCKET`, `SAGA_BACKUP_S3_ACCESS_KEY`, `SAGA_BACKUP_S3_SECRET_KEY`, optional `SAGA_BACKUP_S3_REGION`, `SAGA_BACKUP_S3_PREFIX`, `SAGA_BACKUP_S3_STYLE` (`auto`/`path`/`virtual`) |
| Ordner | `SAGA_BACKUP_PATH=/backup` (Volume wie oben eingebunden) – oder gleich den Lauf-Ordner statt eines Namens angeben |
| WebDAV/Nextcloud | `SAGA_BACKUP_URL` (WebDAV-Adresse des Backup-Ordners, z. B. `https://cloud.example.org/remote.php/dav/files/saga-backup/Saga-Backups`), `SAGA_BACKUP_USER`, `SAGA_BACKUP_PASSWORD` |

Ohne Lauf-Namen nimmt Saga den neuesten vollständigen; `run.py backup-holen --liste` zeigt alle. Ist das Ziel im
Admin-Bereich schon eingerichtet (gleiche Datenbank), entfallen die `SAGA_BACKUP_*`-Angaben. Statt eines Namens geht auch
ein lokaler Ordner mit dem heruntergeladenen Lauf (unter `/data/…` ablegen). Die Prüfsummen aus `manifest.json`
vergleicht Saga vor dem Entschlüsseln. Die Datenbank kommt über dasselbe `db.restore` zurück wie `run.py restore` (alles
oder nichts); die Geheimnisse landen zusätzlich in `/data/backups/<lauf>-geheimnisse.env` (nur für Saga lesbar), und Saga
warnt, wenn sie von der `.env` abweichen. Die entschlüsselte Datenbank liegt nur während des Einspielens in einem
eigenen Arbeitsordner unter `/data/backups/extern-tmp/` (nur für Saga lesbar) und wird danach gelöscht – auch bei einem
Fehler, Strg+C oder `docker stop`. Nur nach einem harten Abbruch (`kill -9`, Stromausfall) bleibt sie liegen, bis Saga sie
beim Start oder in der täglichen Runde löscht (sobald älter als 12 Stunden). Versionen bis 2.5 ließen sie als
`/data/backups/<lauf>-extern.dump` liegen; solche Reste löscht Saga beim nächsten Start.

**Wiederherstellen ohne Saga** (nur `age` und die PostgreSQL-Werkzeuge; `age` gibt es für Linux, macOS und Windows):

```sh
cd saga-20261019-032000
sha256sum db.dump.age dateien.tar.age      # mit manifest.json vergleichen
age -d -i saga-backup.key db.dump.age > db.dump
age -d -i saga-backup.key dateien.tar.age | tar -x -C /pfad/zu/data
age -d -i saga-backup.key geheimnisse.env.age
pg_restore --list db.dump | head           # Inhalt ansehen; einspielen z. B. mit pg_restore -d ... --clean --if-exists
```

**Testwiederherstellung.** Einmal im Monat empfohlen (der Admin-Bereich erinnert daran):

```sh
docker compose run --rm -v "$PWD/saga-backup.key:/key:ro" saga python run.py backup-pruefen --schluessel /key
```

holt den neuesten Lauf, vergleicht die Prüfsummen, entschlüsselt alles, spielt die Datenbank in eine
**Wegwerf-Datenbank** ein (danach gelöscht) und prüft das Datei-Archiv – die echte Datenbank bleibt unberührt.

**Achtung, Identität:** Ein zurückgespieltes Backup *ist* die Instanz – samt Föderations-Schlüssel. Wer ein Backup auf
einem zweiten Server ausprobiert, setzt dort `SAGA_RESTORE_TEST=1` in der `.env`: Dann baut Saga keine ausgehenden
Verbindungen zu den Diensten der echten Instanz auf – keine Föderation, keine Mitteilungen, keine Backups (auch kein
Aufräumen im Ziel, kein Widerruf des Nextcloud-App-Passworts), kein Versionshinweis, kein Kalender-Abgleich, keine KI,
kein Immich, keine Websuche, keine Avatare von außen. Saga selbst, Anmeldung (auch LDAP/OIDC) und die Statusanzeige
der Dienste auf der Startseite laufen weiter. Erlaubt bleibt nur das *Lesen* vom eingetragenen Backup-Ziel auf der
Kommandozeile (`backup-holen`, `restore --schluessel`, `backup-pruefen`): ausschließlich zu dessen Adresse und nur
lesend (WebDAV GET/PROPFIND, S3 GET/Auflisten) – Hochladen, Löschen und Aufräumen im Ziel bleiben gesperrt.

**Sandbox-Modus (`SAGA_SANDBOX=1`).** Strenger als `SAGA_RESTORE_TEST`: Für Tests mit einer Kopie echter Daten (Klon,
Health-Check, Testmaschine) sperrt Saga **jeden** ausgehenden Verkehr technisch, nicht je Funktion. Die Sperre sitzt im
Saga-Prozess auf Socket-Ebene und greift beim Start vor allem anderen – für Server, Admin-Bereich, Hintergrundarbeiten und
`run.py` auf der Kommandozeile, auch für Bibliotheken wie LDAP, OIDC, KI, CalDAV, Immich, Avatare, Wetter und Websuche.

- **Erlaubt** sind nur Loopback (`127.0.0.0/8`, `::1`), Unix-Sockets, die Datenbank (siehe unten) und die Liste
  `SAGA_SANDBOX_ALLOW=host:port,…` (Name oder IP, IPv6 in `[]`, Port als Zahl oder `*`), etwa für einen Ollama mit bge-m3 im
  eigenen Netz. Namen werden nur aufgelöst, wenn sie in dieser Liste oder in `/etc/hosts` stehen; sonst geht nicht einmal
  eine DNS-Anfrage hinaus.
- **Datenbank nur aus einer Erlaubnisliste:** Unix-Sockets (`host=/…` oder ohne Host), Loopback (`localhost`, `127.0.0.0/8`,
  `::1`), der Compose-Name `db` und die eigene Liste `SAGA_SANDBOX_DB_ALLOW=host[:port],…` (ohne Port: jeder). Eine Freigabe
  in `SAGA_SANDBOX_ALLOW` gibt **keine** Datenbank frei. Steht die Adresse aus `DATABASE_URL` bzw. `POSTGRES_HOST` nicht auf
  der Liste, bricht Saga den Start mit einer Meldung ab, bevor es irgendetwas verbindet oder auflöst. Geprüft wird jeder
  Weg: alle Hosts bei `host=a,b`, `hostaddr=`, `PGHOST`/`PGHOSTADDR` aus der Umgebung (auch wenn die Adresse selbst einen
  Host nennt); `service=`/`PGSERVICE` (Dienstdatei) lehnt Saga im Sandbox-Modus ab – dort die Adresse direkt angeben.
  Dieselbe Prüfung läuft vor jeder späteren Verbindung (auch der Werkzeuge) und vor `pg_dump`/`psql`.
- **Produktiv-Marke:** Die Erlaubnisliste allein schützt nicht vor einer Sandbox im Compose-Netz der Produktion (dort heißt
  die Datenbank auch `db`) und nicht vor einer Kopie der Produktivdaten. Deshalb trägt die Produktivdatenbank eine Marke, die
  in der Datenbank selbst steht und mit jedem Dump, jedem Backup und jedem Klon mitwandert. Gesetzt wird sie nur von Hand,
  einmal auf der Produktion: `docker compose exec saga python run.py sandbox markieren` (ein zweiter Aufruf meldet „schon
  markiert“). Mit `SAGA_SANDBOX=1` startet der **Server** auf einer markierten Datenbank nicht; Migrationen ohne Server
  (`db.init_schema()`) bleiben erlaubt, ebenso `sandbox status`, `sandbox entschaerfen` und `backup` (liest nur). Befehle,
  die schreiben (`einstellen`, `benutzer-anlegen`, `admin-passwort`, `2fa-…`, `horn-koppeln`, `restore`, `backup-extern`,
  `gedaechtnis`, `sandbox verwerfen`), verweigern dort die Arbeit. **Ohne Sandbox** startet alles wie bisher, mit oder ohne
  Marke. Fehlt die Marke, warnt Saga ohne Sandbox bei jedem Start im Log und im Admin-Bereich („Produktiv-Marke fehlt“, mit
  dem Befehl) – bis die Marke gesetzt ist. Nach dem Zurückspielen eines Backups von vor der Marke die Marke neu setzen.
- **Kopie entschärfen:** Wer eine Kopie der Produktivdaten in der Sandbox braucht, entschärft sie zuerst – nur mit
  `SAGA_SANDBOX=1` und mit dem Namen der Datenbank als Bestätigung:
  `python run.py sandbox entschaerfen --ja <dbname>` (ohne `--ja` fragt Saga im Terminal nach). Vorher zeigt Saga, was es
  löscht (nur Anzahlen), und auf welchem Datenbank-Server (Host und Port) es arbeitet. Prüfe das: Produktion und Kopie
  heißen oft gleich (`saga`), nur der Server unterscheidet sie. Gelöscht wird alles, was im Verzeichnis `saga/geheimnisse.py` als geheim steht: Föderations-Schlüssel
  der Instanz (privat; öffentliche Schlüssel und Partner bleiben), alle Tokens (API/`sga_`, OAuth/MCP, App-Anmeldungen,
  Kopplungen), Push-Abos und der VAPID-/Relay-Schlüssel, Kalender-, Nextcloud-, Immich- und BookOrbit-Zugänge, TOTP-Geheimnisse,
  Webhook-Geheimnisse, Home-Assistant- und Backup-Zugänge der Konten, Tokens von Raumdisplays, die Geheimnisse in den
  Einstellungen (LDAP-Bind-Passwort, OIDC-Client-Geheimnis, KI-/Wetter-/Diktat-Schlüssel, Backup-Ziel, TURN, APNs,
  Cloudflare, Echo) und in den Konten (eigene KI- und Stimm-Schlüssel, ID-Token des Anmeldeanbieters); die Ausgangskörbe
  (Föderation, Push, Webhooks) werden geleert, alle Sitzungen enden. Seiten, Konten (mit Passwort-Hash), Chats und alle
  übrigen Daten bleiben. Alles läuft in **einer** Transaktion, die Marke wird zuletzt entfernt; scheitert ein Schritt,
  bleibt alles samt Marke stehen. Danach startet die Kopie als Sandbox-Server. Dateien in `STATE_DIR` betrifft das nicht,
  auch nicht das Backup, das Saga vor einer Migration dort anlegt (es enthält die Geheimnisse noch; bei Bedarf löschen).
- **Statt zu senden** schreibt Saga eine Zeile ins Log (höchstens eine je Minute und Ziel), z. B.
  `sandbox: gesperrt federation partner.example:443 (saga.federation:_send)` – mit Art, Ziel und aufrufendem Modul, nie mit
  Inhalten oder Zugangsdaten.
- **Ausgangskörbe** stellen an gesperrte Ziele nicht zu, sondern halten zurück: Föderations-Ereignisse und Webhook-Zustellungen
  bleiben mit der Marke `sandbox` liegen (kein Fehlversuch, Webhooks werden nicht abgeschaltet, Partner bleiben verbunden).
  Mitteilungen aufs Handy verfallen (eine Mitteilung Stunden später wäre falsch; Glocke und Chat behalten alles), die Abos
  bleiben unberührt. **Auch nach einem späteren Start ohne Sandbox geht Zurückgehaltenes nicht von selbst hinaus.** Der
  Admin-Bereich zeigt dann einen Hinweis; `python run.py sandbox freigeben` stellt es doch noch zu, `python run.py sandbox
  verwerfen` verwirft es (`python run.py sandbox` zeigt den Stand). Föderations-Ereignisse verfallen sonst wie unzustellbare nach
  drei Tagen.
- **Sichtbar:** Banner auf jeder Seite des Admin-Bereichs, `"sandbox": true` in `/api/version`, Kopf `X-Saga-Sandbox: 1` bei
  `/healthz`, laute Zeilen im Log beim Start. Steht ein eingerichteter Embedding-Dienst (Gedächtnis) nicht in der Liste,
  warnt Saga ausdrücklich: `recall` nutzt dann nur Trigramme, Messungen sind nicht vergleichbar.
- **Go-Teile:** `saga-media` liest `SAGA_SANDBOX` selbst und lädt Föderations-Anhänge nur von erlaubten Zielen. Den eingebauten
  Gjallarhorn-Knoten startet es im Sandbox-Modus nicht, denn er baut eigene Verbindungen auf (ACME, Kaskade, TURN, Update), die
  die Sperre nicht erfasst. Nur in Netzen ohne Weg nach außen (z. B. Test-Namensräume) startet er mit `SAGA_SANDBOX_HORN=1`
  trotzdem. `SAGA_TLS=1` braucht den Knoten und bricht im Sandbox-Modus ohne diese Variable den Start ab.
- **Nicht erfasst:** der Browser der Nutzer (lädt selbst, z. B. eingebettete Bilder) und eigenständige Dienste außerhalb des
  Containers (Push-Relais, externe Knoten). Andere Kindprozesse von Saga (`pg_dump`, `psql`, `age`, `tar`, Bildverarbeitung)
  haben kein eigenes Netz außer der Datenbank (deren Adresse geprüft ist). Die Go-Teile öffnen keine Datenbank-Verbindung.
- `SAGA_SANDBOX`: leer oder `0` = aus (Standard), `1` = an. Jeder andere Wert (auch `true` oder `yes`) bricht den Start mit
  einer Meldung ab, ebenso ein ungültiger Eintrag in `SAGA_SANDBOX_ALLOW`. So lähmt ein Tippfehler nie still einen Server
  und schaltet die Sperre nie still ab.

Arbeitsordner: Während eines Laufs liegen die Teile (vor dem Verschlüsseln kurz auch `db.dump` im Klartext) unter
`/data/backups/extern-tmp/` – Lauf und `backup-pruefen` je in einem eigenen Unterordner; Reste eines abgebrochenen
Laufs löscht Saga beim nächsten Start.

### Persönliches Backup (je Person)

Unter **Einstellungen → Mein Backup** sichert jede Person **ihren eigenen** Workspace – unabhängig vom Server-Backup des
Admins, in ihr **eigenes** Ziel und mit ihrem **eigenen** Schlüssel.

1. **Ziel:** eigene Nextcloud (nur die Adresse eingeben, dann in Nextcloud anmelden und den Zugriff erlauben – Saga
   bekommt ein eigenes App-Passwort, „Trennen“ widerruft es) oder ein anderes WebDAV-Ziel (Adresse des Ordners, Benutzer,
   Passwort). Erlaubt sind nur **https-Adressen im Internet**; Server im internen Netz nur, wenn der Admin sie unter
   Backups → Persönliche Backups freigibt (Schutz des internen Netzes).
2. **Schlüssel:** wie beim Admin – „Schlüsselpaar erzeugen“ (der private Schlüssel wird genau einmal angezeigt und nicht
   gespeichert, Bestätigung mit den letzten 6 Zeichen) oder eigenen öffentlichen Schlüssel (`age1…`, `ssh-ed25519 …`)
   eintragen; bis zu 5 Empfänger.
3. **Was gesichert wird:** nur, was dir gehört – eigene Seiten und Unterseiten, Datenbanken samt Einträgen, eigene
   Dateien und Bilder, Vorlagen, Archiv, Papierkorb, Versionen, eigene Kommentare auf eigenen Seiten, Aufgaben,
   Lesezeichen, Profil und Einstellungen (dazu gehört ab 2.6 dein Adressbuch, siehe „Kontakte (Adressbuch)“). Jede
   Kategorie lässt sich abschalten; einzelne **Seitenbäume** (mit allen
   Unterseiten und Dateien, die nur dort vorkommen) lassen sich ausschließen. **Nie** enthalten: Seiten und Dateien
   anderer Personen (auch nicht „Mit mir geteilt“), Freigabe-Listen und Chats (Ende-zu-Ende-verschlüsselt, gehören allen
   Beteiligten und lassen sich ohne die Geräteschlüssel nicht wiederherstellen). **Kommentare anderer** auf deinen Seiten
   sind standardmäßig **aus** (sie gehören den Kommentierenden) und lassen sich einschalten. Namen anderer Personen
   (z. B. wer eine Version geschrieben hat) werden weggelassen.
4. **Zeitplan:** aus, wöchentlich oder täglich (Uhrzeit, Wochentag), „Backups behalten“ = so viele neueste bleiben im
   Ziel. „Jetzt sichern“ startet sofort. Schlägt ein Backup fehl, erscheint eine Benachrichtigung in der Glocke.

**Format** (offen, ohne Saga lesbar): `saga-JJJJMMTT-hhmmss.zip.age` – ein mit age verschlüsseltes ZIP – und daneben
`….zip.age.sha256` (Prüfsumme, `sha256sum -c` geht). Im ZIP: `manifest.json` (SHA-256 jeder Datei), `daten.json`
(alles vollständig, zum Einspielen), `seiten/`, `vorlagen/`, `archiv/`, `papierkorb/` (Markdown wie beim Export, mit
relativen Verweisen), `dateien/`, `profil/` und `LIESMICH.txt`. Entschlüsseln ohne Saga:

```bash
age -d -i saga-backup.key -o backup.zip saga-20261019-024000.zip.age
```

**Backup einspielen** (gleicher Reiter): Datei hochladen (`.zip.age` oder schon entschlüsseltes `.zip`) oder ein Backup
aus dem eigenen Ziel wählen, privaten Schlüssel einfügen (geht nur für diesen Vorgang an den Server, wird nicht
gespeichert). Saga spielt **nur ins eigene Konto** ein, als **neue Seiten** – Verweise zwischen den Seiten,
Datenbank-Relationen, eingebettete Datenbanken, Schaltflächen und Bilder zeigen danach auf die neuen Seiten und Dateien;
bestehende Seiten bleiben unverändert. Standard: in eine neue Seite „Wiederhergestellt <Datum>“; Papierkorb, Aufgaben,
Lesezeichen und Chat-Kontakte auf Wunsch („Chat-Kontakte übernehmen“ spielt auch das Adressbuch ein – ohne Dubletten;
Saga-Adressen nur für Personen, mit denen du hier schon einen Chat hast). Kommentare und Einstellungen stehen zum Nachlesen im Backup, werden aber nicht eingespielt. Ein
Markdown-Export (Seite → Exportieren) enthält kein `daten.json` und lässt sich daher nicht einspielen. Grenzen beim
Einspielen: `daten.json` höchstens 64 MB (`USER_BACKUP_DATA_MB`), höchstens 20 000 Dateien (`USER_BACKUP_FILES_MAX`), je
Seite die neuesten 50 Versionen. Die hochgeladene Datei wird nach dem Einspielen sofort gelöscht – auch nach einem Fehler;
nur nach einem falschen Schlüssel bleibt ein verschlüsseltes Backup für einen neuen Versuch liegen (höchstens 30 Minuten).

**Für Admins – Datenschutz:** Das **Server-Backup** (oben) sichert alles, was für den Betrieb nötig ist, in *dein* Ziel.
**Persönliche Backups** landen nur im Ziel der jeweiligen Person, verschlüsselt mit deren Schlüssel – du musst keine
privaten Daten deiner Nutzer in deine Cloud packen, und Saga sieht nie einen privaten Schlüssel. Im Admin-Bereich unter
**Backups → Persönliche Backups**: ein-/ausschalten (Standard an; aus = keine Läufe, kein Verbinden, kein Einspielen),
**Größe je Backup** (Standard 1024 MB, obere Grenze `USER_BACKUP_MAX_MB`, Standard 4096), **Mindestabstand** für „Jetzt
sichern“, **häufigster Zeitplan** (täglich/wöchentlich) und **freigegebene interne Hosts** (sonst nur öffentliche
https-Adressen). Mit `SAGA_RESTORE_TEST=1` verbindet sich Saga auch für persönliche Backups nirgendwohin.

### Updates

Saga hat Versionsnummern nach [Semantic Versioning](https://semver.org/lang/de/): **1.2.3** = Major.Minor.Patch.
Was sich geändert hat, steht im [Changelog](../CHANGELOG.md) und bei den
[Releases](https://github.com/yggdrasil-sh/saga/releases). Die installierte Version siehst du unten im
Admin-Bereich; dort erscheint auch ein Hinweis, wenn es eine neue gibt (abschaltbar unter Allgemein).

Welche Version läuft, bestimmt `SAGA_VERSION` in der `.env`:

| Wert | Bedeutung |
|---|---|
| `2` (Standard) | **jeder neue Stand von `main`** – Testversionen (z. B. `2.5.1-rc.3`) und Releases (z. B. `2.5.0`); bis 3.0 ist jeder Stand eine Beta (siehe unten) |
| `2.5` | nur Releases 2.5.x – bewegt sich nur, wenn ein Release erscheint |
| `2.5.0` | genau dieses Release |
| `testing-<commit>` | genau ein Stand von `main`, z. B. `testing-40dd64f` |
| `testing`, `rc`, `latest` | derzeit gleich wie `2`; sobald auf `main` 3.0 entsteht, bekommen sie dessen Testversionen – besser `2` setzen |
| `1` | bleibt bei der neuesten 1.x (1.2) – ältere Installationen haben diesen Wert noch in der `.env` |

**Aktualisieren:**

```sh
git pull                                  # docker-compose.yml und Anleitung auf neuen Stand
docker compose pull                       # neues Image
docker compose up -d                      # neu starten
docker compose logs saga | grep saga:     # Backup und Datenbank-Migration im Log
```

Ändert ein Update die Datenbank, legt Saga **vorher automatisch ein Backup** unter `/data/backups` an
(im Volume `saga-data`, die letzten 10 bleiben, `BACKUP_KEEP` in der `.env`). Ein Backup von Hand:

```sh
docker compose exec saga python run.py backup              # nur die Datenbank
docker compose exec saga python run.py backup --dateien    # dazu Bilder/Dateien der Seiten als tar.gz
docker compose exec saga ls -l /data/backups
```

Die Bilder und Dateien der Seiten (`/data/files`) stecken **nicht** im Datenbank-Backup. `--dateien` legt
zusätzlich `saga-dateien-<zeit>.tar.gz` an (ohne Vorschaubilder, die entstehen neu); zurückholen mit
`docker compose exec saga tar -xzf /data/backups/<datei> -C /data`. Wer das Volume `saga-data` ohnehin
sichert (siehe oben), braucht den Schalter nicht.

**Ein Kanal bis 3.0 (seit 24.11.2026):** Bis Saga 3.0 gibt es nur eine Entwicklungslinie, den Branch `main`.
Jeder Push dorthin baut ein neues Image und schiebt `2`, `latest`, `testing` und `rc` weiter – mit `SAGA_VERSION=2`
bekommst du neue Funktionen also, sobald sie fertig sind. Jeder Stand dazwischen ist eine Testversion der nächsten
Version, z. B. `2.5.1-rc.3` (3 Änderungen seit dem letzten Release; unten im Admin-Bereich als „2.5.1-rc.3 (40dd64f)“
mit 🧪 Release Candidate, dahinter der Commit). Ein Release (z. B. 2.5.1) ist ein Stand von `main` mit Versions-Tag und
Release-Notizen. Eine Testversion ist immer neuer als das Release davor (2.5.0 < 2.5.1-rc.3 < 2.5.1). Der Hinweis auf
neue Versionen im Admin-Bereich meldet nur Releases; Testversionen dazwischen kommen ohne Hinweis beim nächsten Update.
**Bis 3.0 ist jeder Stand eine Beta** ohne Stabilitätsversprechen – mach regelmäßig Backups. Nach 3.0 gibt es eine
stabile Linie. Der frühere Branch `testing` ist eingefroren und bekommt nichts mehr; Server mit
`SAGA_VERSION=testing` laufen vorerst weiter, sollten aber bei Gelegenheit auf `2` wechseln (vor 3.0 nötig). Ältere Testversionen hießen `x.y.z-testing.<commit>`.

**Festnageln:** Wer nicht jedem Stand folgen will, setzt `SAGA_VERSION=2.5.0` (genau ein Release), `2.5` (nur
Releases 2.5.x) oder `testing-<commit>` und dann `docker compose pull && docker compose up -d`. **Achtung:** Das geht
nur auf eine Version, die den Schema-Stand der Datenbank kennt. Hat eine neuere Version die Datenbank schon umgebaut,
startet die ältere nicht („Die Datenbank hat Schema-Stand …, diese Saga-Version kennt nur …“ im Log, intern
`SchemaTooNew`) – dann bleibt nur, auf der neueren zu bleiben oder das Backup von vor dem Umbau zurückzuspielen
(siehe „Zurück zur vorigen Version“ unten). Am besten also festnageln, bevor du das nächste Update ziehst.

Eine neue **Major-Version** kann Handarbeit brauchen – sie steht dann im Changelog und kommt nur, wenn du
`SAGA_VERSION` auf die neue Hauptversion setzt (mit `latest` käme sie sofort – deshalb ist `2` der Standard).

**Von 1.x auf 2.0:** Wer noch `SAGA_VERSION=1` in der `.env` hat, bleibt auf 1.2. Für Saga 2.0 `SAGA_VERSION=2`
setzen und wie oben aktualisieren – die Datenbank wird automatisch umgebaut (vorher Backup). Danach im
Admin-Bereich nach Wunsch KI-Assistent, Föderation und Apple-Mitteilungen (APNs) einrichten (sie sind aus) und den
Reverse Proxy für den Live-Kanal prüfen (Abschnitt 3). Alles Weitere steht im [Changelog](../CHANGELOG.md).

**Von 2.0 auf 2.1:** Mit `SAGA_VERSION=2` kommt 2.1 beim normalen Update. Die Datenbank geht auf Schema-Stand 6
(vorher Backup, danach kein Rückweg auf 2.0.x außer über dieses Backup). Neu und gleich aktiv: Profilbilder mit
**Gravatar** (abschaltbar unter Allgemein → Profilbilder) und **Anrufe** mit dem STUN-Server
`stun:stun.nextcloud.com:443` (Allgemein → Anrufe; TURN optional, Abschnitt „Anrufe“). Passkeys brauchen in
`BASE_URL` einen Hostnamen, keine IP-Adresse; die 2FA-Richtlinie steht auf „niemanden“. **KI im Chat** und die
**Websuche der KI** sind aus, bis du sie unter KI-Assistent einschaltest (Websuche nur mit SearXNG, Abschnitt 10).

**Von 2.1 auf 2.3:** Eine Version 2.2 gibt es nicht – mit `SAGA_VERSION=2` kommt 2.3 beim normalen Update direkt von
2.1. Was dabei passiert und worauf du achten solltest:

1. **Vorher sichern (empfohlen):** Saga legt vor dem Umbau selbst ein Backup an, ein zusätzliches mit Dateien schadet
   nicht: `docker compose exec saga python run.py backup --dateien`. Wer schon ein Ziel für verschlüsselte Backups hat,
   startet dort „Jetzt sichern“.
2. **Aktualisieren** wie oben (`git pull`, `docker compose pull`, `docker compose up -d`). Die Datenbank geht von
   Schema-Stand 6 auf **9** (Migrationen 7–9 für die Föderation; vorher Backup `…-vor-schema-9.dump` in
   `/data/backups`). Im Log steht `saga:` mit Backup und Migration. Beim ersten Start gleicht Saga einmal alle Seiten
   für Suche, Rückverweise und Freigaben ab (etwa 1–2 s je 1.000 Seiten, im Hintergrund – Saga ist dabei schon
   benutzbar, Ergebnisse stimmen von Anfang an).
3. **Föderation prüfen:** Verbundene Server mit 2.3 bekommen je Server **Chat, Anrufe und Adressbuch** – standardmäßig
   an. Damit gehen Anzeigenamen und Profilbilder eurer Personen an diese Server. Wenn du das nicht willst, unter
   Admin → Föderation → „Funktionen je Instanz“ abschalten (oder nur bestimmte Gruppen teilen) und die Personen auf den
   Widerspruch unter Einstellungen → Profil hinweisen. Server mit 2.1 bleiben verbunden wie bisher.
4. **Neue Funktionen einrichten (optional):** verschlüsselte Backups unter Admin → **Backups** (aus, bis ein Ziel
   eingerichtet ist; für ein Ordner-Ziel ein zusätzliches Volume, siehe „Verschlüsselte Backups“). **Persönliche
   Backups** und **Nextcloud-Dateien in Seiten** sind erlaubt, gehen aber nur zu öffentlichen https-Adressen, bis du
   interne Hosts freigibst (Backups → Persönliche Backups bzw. Allgemein → „Verbindungen der Benutzer“; dort auch ganz
   abschaltbar).
5. **Neue Einstellungen der `.env`** – alle optional, die Standardwerte passen meist (Abschnitt 13): `FED_*`
   (Föderation: Upload-Grenze, Zustellung, Raten, Zwischenspeicher für Chat-Anhänge), `SAGA_BACKUP_DIRS` (Wurzeln für
   das Ordner-Ziel) und `SAGA_BACKUP_*` (nur zum Wiederherstellen auf einem frischen Server), `BACKUP_VERIFY_MB`,
   `BACKUP_CHUNK_MB`, `USER_BACKUP_*` (persönliche Backups), `NC_*` (Nextcloud-Dateien), `SAGA_RESTORE_TEST`
   (Testwiederherstellung), `SAGA_SANDBOX*` (Sandbox-Modus), `GZIP_LEVEL`/`GZIP_MIN_BYTES`, `NOTE_ROW_MAX_COUNT`, `SAGA_ORJSON`.
6. **Apps:** Apps 2.3 empfohlen ([Saga-Apps](https://github.com/yggdrasil-sh/saga-apps/releases)) – mit
   Föderations-Chats und -Anrufen, Teilen über Servergrenzen und „Mein Backup“. Apps 2.1 laufen weiter, nur ohne diese
   Funktionen; Chats mit Personen anderer Server zeigen sie mit „bitte App aktualisieren“.

**Von 2.3 auf 2.4:** Mit `SAGA_VERSION=2` kommt 2.4 beim normalen Update. Was dabei passiert und worauf du achten
solltest:

1. **Vorher sichern (empfohlen):** Saga legt vor dem Umbau selbst ein Backup an; ein zusätzliches mit Dateien schadet
   nicht: `docker compose exec saga python run.py backup --dateien` (oder „Jetzt sichern“ bei den verschlüsselten
   Backups).
2. **Aktualisieren** wie oben (`git pull`, `docker compose pull`, `docker compose up -d`). Die Datenbank geht von
   Schema-Stand 9 auf **14** (Migrationen 10–14: Anrufe, Videos, Anruf als Raum, Gelesen/Online, Nachbesserungen; vorher
   Backup `…-vor-schema-14.dump` in `/data/backups`). Backups von 2.3 lassen sich mit 2.4 weiter einspielen.
3. **Gravatar ist danach für alle Konten aus.** Bis 2.3 war „Gravatar verwenden“ ab Werk an, das war keine
   Einwilligung. Das Update schaltet es deshalb für alle ab und löscht zwischengespeicherte Gravatar-Bilder; wer Gravatar
   möchte, schaltet es unter Einstellungen → Profil → Profilbild neu ein. Eigene Bilder und Bilder vom Anmeldedienst bleiben.
   Am besten die Personen kurz informieren.
4. **Neu im Container: saga-media.** Chat-Anhänge und Videos liefert ab jetzt der kleine Dienst saga-media aus
   (Abschnitt 3, „Medienpfad“) – kein neuer Port, nichts am Reverse Proxy zu ändern; nur `TRUSTED_PROXIES` muss wie
   bisher stimmen. Zurück zum alten Weg mit `SAGA_MEDIA=off`. **Ohne Container** (Saga direkt mit Python) gibt es zwei
   Ersatzwege: saga-media selbst bauen und davor starten oder den Reverse Proxy ausliefern lassen (`MEDIA_ACCEL=nginx`
   bzw. `caddy`); sonst liefert Python wie bisher, aber höchstens `MEDIA_PY_STREAMS` Dateien gleichzeitig.
5. **Admin-Bereich durchsehen:** unter Allgemein → „Chats“ die neuen Grenzen **Größtes Video im Chat** (Standard
   500 MB) und **Speicher für Chat-Anhänge je Konto** (jetzt 4096 statt 1024 MB – genug Platz auf dem Volume?); unter
   „Teilen“ den neuen Schalter **Suche nach Anmeldename** (Standard an, siehe „Teilen und Kommentieren“); unter
   „Anrufe“ die Geräte je Gruppenanruf (4 mit Video, 6 nur mit Ton, nur zu senken) und den **Hinweis zum STUN-Server**:
   Der ab Werk eingetragene fremde STUN-Server sieht die IP-Adressen der Anrufenden. Für Gruppenanrufe und Begleitgeräte
   empfiehlt sich ein eigener TURN-Server über Port 443 (Abschnitt 9, „TURN über Port 443“).
6. **Anmeldung:** Falsche Passwörter bremsen jetzt nur die Adresse, von der sie kommen; eine harte Sperre gibt es erst
   bei sehr vielen Versuchen von vielen Adressen, und du hebst sie beim Konto mit „Sperre aufheben“ auf (Abschnitt 12).
   Einen zweiten Faktor entfernen oder hinzufügen und neue Wiederherstellungscodes brauchen eine frische Bestätigung
   (Abschnitt 9, „Passkeys und Zwei-Faktor-Anmeldung“).
7. **Neue Einstellungen der `.env`** – alle optional (Abschnitt 13): `SAGA_MEDIA`, `MEDIA_*` (u. a.
   `MEDIA_MAX_CONNS_IP`, `MEDIA_IDLE_UNAUTH`, `MEDIA_STALL_TIMEOUT`, `MEDIA_AUTHZ_TTL`, `MEDIA_ACCEL`,
   `MEDIA_PY_STREAMS`), `VIDEO_MAX_MB`, `CHAT_QUOTA_MB` (neuer Standard 4096), `CHAT_OFFLINE_GRACE`.
8. **Apps:** Apps 2.4 empfohlen ([Saga-Apps](https://github.com/yggdrasil-sh/saga-apps/releases)) – mit Videos,
   Gruppenanrufen, weiterem Gerät im Anruf und Gelesen-Haken. Apps 2.3 und 2.1 laufen weiter, nur ohne diese
   Funktionen; Gruppenanrufe zeigen dort „braucht Saga 2.4“, große Videos erscheinen als Anhang „Mit Saga 2.4 öffnen“.
   Verbundene Server mit 2.3 bleiben verbunden; Gruppenanrufe, Gelesen/Online und große Videos gehen nur zwischen
   Servern mit 2.4.

**Von 2.5 auf 2.6:** eigene, kurze Anleitung [UPGRADE-2.6.md](UPGRADE-2.6.md) – Backup, Migrationen bis Schema-Stand
40, Gjallarhorn ab Werk an (auch 1:1 über den eingebauten Knoten; abschalten unter Admin → Anrufe), Proxy unverändert,
föderierte große Anrufe erst, wenn alle beteiligten Server 2.6 haben, Rückweg nur über das Backup.

**Von 2.3/2.4 auf 2.5:** eigene Anleitung [UPGRADE-2.5.md](UPGRADE-2.5.md) – Backup und kein Rückweg nach den
Migrationen (Schema-Stand 35), Reverse Proxy (eine Domain, Port 443, „Websockets Support“ in Nginx Proxy Manager),
was danach im Admin-Bereich zu prüfen ist (Gjallarhorn, „Alle Anrufe über Knoten“, Chat-Stufe 3, Tiptap, Diagnose),
Apps 2.5 und Fehlersuche (426, 401 bei der Föderation, Anrufe).

**Rückweg 2.4 → 2.3:** nur über das Backup von vor dem Update (`…-vor-schema-14.dump`), zurückgespielt **mit 2.4**,
danach `SAGA_VERSION=2.3` – siehe unten. 2.3 startet auf Schema-Stand 14 nicht.

**Rückweg 2.3 → 2.1:** nur über das Backup von vor dem Update (`…-vor-schema-9.dump`) – siehe unten. 2.1 meldet auf
der umgebauten Datenbank „Die Datenbank hat Schema-Stand 9, diese Saga-Version kennt nur 6“ und startet nicht.

**Zurück zur vorigen Version:** Eine ältere Saga startet nicht auf einer Datenbank, die schon eine neuere
Version umgebaut hat (sie meldet das im Log, statt Daten zu beschädigen). So auch bei **2.4 → 2.3** (Backup `…-vor-schema-14.dump`), bei **2.3 → 2.1** (Backup
`…-vor-schema-9.dump`) und bei **2.1 → 2.0.x**: 2.1
hebt den Schema-Stand auf 6 (Backup `…-vor-schema-6.dump`), 2.0.x bricht dann mit „Die Datenbank hat Schema-Stand 6,
diese Saga-Version kennt nur 5“ ab – sonst liefe 2.0 weiter und ließe Konten mit zweitem Faktor nur mit dem
Passwort hinein. Dann das Backup von vor dem Update zurückspielen:

```sh
docker compose stop saga
docker compose run --rm saga ls /data/backups                     # z. B. saga-20261013-183000-vor-schema-3.dump
docker compose run --rm saga python run.py restore /data/backups/saga-20261013-183000-vor-schema-3.dump
# SAGA_VERSION in der .env auf die alte Version setzen (z. B. 1.2.3), dann:
docker compose pull && docker compose up -d
```

Alles, was nach dem Backup geändert wurde, ist dann weg – also nur kurz nach einem missglückten Update.

Zurückspielen also **vor** dem Wechsel der `SAGA_VERSION`, mit der neueren Version (wie oben): Sie spielt das
Backup in einer Transaktion ein (bei einem Fehler bleibt alles, wie es war), funktioniert mit `postgres:16` und `:17`
und entfernt vorher die Tabellen, die eine ältere Version nicht kennt. Ältere Saga-Versionen scheitern beim
Zurückspielen mit `postgres:16` an „unrecognized configuration parameter transaction_timeout“ und – auf einer
Datenbank, die schon 2.3 (oder eine Testversion 2.2.0-rc) benutzt hat – an den neuen Tabellen `note_derived`,
`note_link` und `note_stale` („cannot drop table note because other objects depend on it“). Hast du schon gewechselt,
die neuere Version nur zum Zurückspielen nehmen, z. B. `docker compose run --rm saga …` mit `SAGA_VERSION=2` in der
`.env`. Die drei Tabellen kannst du auch von Hand entfernen (sie entstehen beim nächsten Start von
2.3 neu):
`docker compose exec -T db psql -U saga -d saga -c "DROP TABLE IF EXISTS note_link, note_stale, note_derived"`.

Vor dem Einspielen prüft `run.py restore` (auch `restore --schluessel` und `backup-pruefen`), ob die Datei ein
Saga-Backup ist (Tabellen `schema_version`, `users`, `setting`, `note`); eine andere Datei – etwa das Backup einer
anderen Datenbank – lehnt es ab, ohne etwas zu ändern. **Älteres Backup:** Seit 2.6 entfernt das Zurückspielen vorher
**alle** Tabellen, die die laufende Version kennt; was das Backup nicht enthält, ist danach leer, alles andere steht auf
dem Stand des Backups. Bei Gjallarhorn (`horn_*`) heißt das: Nach einem Backup von vor 2.5 (z. B. 2.4) sind keine
gekoppelten Knoten mehr eingetragen und die Sperrliste entfernter Knoten-Schlüssel ist leer – früher entfernte Knoten
nicht wieder koppeln. Ein Knoten, der erst nach dem Backup entfernt wurde, ist wieder eingetragen und sein Schlüssel
nicht mehr gesperrt. Nach dem Zurückspielen daher unter Admin → Anrufe die Knoten prüfen und solche Knoten erneut
entfernen – das sperrt ihren Schlüssel wieder.

**Apps:** Die Apps prüfen beim Start die Version des Servers. Ist eine App zu alt für den Server, zeigt sie
„Bitte App aktualisieren“. In den Einstellungen der App stehen App- und Server-Version.

## 12. Fehlerbehebung

**Jemand meldet ein Problem – wo finde ich Fehlerberichte und Diagnosen?** (ab 2.5)
Browser und Apps melden Programmfehler automatisch, und unter **Einstellungen → Hilfe → Diagnose senden** schickt eine
Person die letzten Ereignisse ihres Fensters (Fehler, Antwortcodes je Endpunkt, Ansichtswechsel, Live-Kanal, Speichern)
mit einem optionalen Satz dazu. Sie bekommt eine Kennung wie `D-7K3FM`, die sie dem Admin nennt. Je Bericht steht genau
eine Zeile im Server-Log, und seit 2.5 derselbe Inhalt auch im Admin-Bereich unter **Diagnose** (siehe unten). Die automatisch erfassten Angaben enthalten
keine Inhalte, Titel, Namen und IP-Adressen; den optionalen Freitext (`user_note`) loggt Saga so, wie die Person ihn
geschrieben hat – nur Internet- und E-Mail-Adressen sowie Schlüssel werden unkenntlich gemacht (die Person sieht dazu
einen Hinweis am Textfeld). Das Konto erscheint nur als kurzer Hash (`acct`, stabil je Server, gleich in beiden
Zeilenarten):

```bash
docker compose logs --no-log-prefix saga | grep 'clientdiag {"id":"D-7K3FM"'  # eine bestimmte Diagnose
docker compose logs --no-log-prefix saga | grep '^clientlog ' | tail -50  # die letzten automatischen Fehlerberichte
```

Bequemer: Admin-Bereich → **Diagnose**. Dort stehen alle Meldungen – Fehlerberichte (`clientlog`), „Diagnose senden“
(`clientdiag`), Editor-Diagnose (`pmdiag`) und Anruf-Diagnose (`calldiag`) – mit Zeit, Art, Kennung, Client (App und
Version) und Kurzfassung, neueste zuerst, 100 je Seite. Ins Suchfeld die Kennung eintippen (`D-7K3FM`, auch klein
geschrieben; exakte Treffer stehen oben) – oder den Anfang einer Anruf-ID bzw. einen Konto-Hash. Filter nach Art und
Zeitraum; ein Klick auf die Zeit zeigt die ganze Meldung als formatiertes JSON. **Als Datei herunterladen** liefert die
aktuelle Auswahl als JSONL (eine Meldung je Zeile), **Alle löschen** leert die Liste. Gespeichert wird genau der Inhalt der
Log-Zeile (schon bereinigt, Konto nur als Hash, keine IP-Adressen); sehen können das nur Admins. Aufbewahrung: Standard
14 Tage (einstellbar 1–90) und höchstens 50 000 Meldungen – ältere löscht Saga stündlich, beides auf derselben Seite
einstellbar. Die Anruf-Diagnose schickt alle 30 Sekunden je Person im Anruf eine Meldung; bei vielen Anrufen greift dann
eher die Obergrenze.

Ein- und ausschalten: Admin-Bereich → **Allgemein → Diagnose → „Fehlerberichte und ‚Diagnose senden‘“** (Standard an),
Editor-Diagnose unter **Allgemein → Seiten**, Anruf-Diagnose unter **Anrufe**. Aus: Browser und Apps senden nichts mehr
(es wird auch nichts gespeichert), der Knopf zeigt „abgeschaltet“. Wie lange die Log-Zeilen bleiben, bestimmt die
Log-Aufbewahrung von Docker bzw. des Log-Sammlers.

**Nach dem Login lande ich wieder auf der Anmeldeseite.**
`BASE_URL` muss genau die Adresse sein, die im Browser steht (inklusive `https://`). Bei `https` setzt Saga
Cookies nur über HTTPS.

**„Zu viele Fehlversuche“.**
Saga bremst falsche Passwörter, statt Konten zu sperren (ab 2.4): Nach 8 Fehlversuchen für ein Konto von derselben
Adresse muss *diese Adresse* 2, 4, 8 … Sekunden warten (höchstens 15 Minuten); nach 30 Fehlversuchen einer Adresse
(gleich welche Konten) ebenso. Von anderen Adressen meldet sich die Person ganz normal an – ein Fremder kann ein Konto
also nicht mehr mit ein paar falschen Passwörtern aussperren. Nur bei sehr vielen Versuchen (100 in einer Stunde) von
vielen Adressen (mindestens 10) sperrt Saga die Anmeldung mit Passwort für eine Stunde: Die Person bekommt eine
Benachrichtigung, der Admin sieht die Sperre auf der Übersicht und in der Benutzerliste („Anmeldung gesperrt“) und hebt
sie beim Konto mit **Sperre aufheben** auf; **Passwort setzen** hebt sie ebenfalls auf. Passkeys und bestehende
Sitzungen gehen auch während der Sperre. LDAP-Konten werden genauso gebremst (weniger Binds, die Sperre im Verzeichnis
greift eher seltener), SSO ist nicht betroffen. Hinter einem Reverse Proxy `TRUSTED_PROXIES` setzen, sonst teilen sich
alle Besucher die Adresse des Proxys und werden gemeinsam gebremst.

**Passkey: „Der Browser meldet die Adresse …, Saga ist aber für … eingerichtet“.**
Saga wurde über eine andere Adresse aufgerufen als `BASE_URL` (z. B. per IP-Adresse oder altem Namen). Passkeys
sind an die Adresse gebunden – Saga über `BASE_URL` öffnen oder `BASE_URL` korrigieren. „Passkeys brauchen eine
Adresse mit Rechnernamen“: `BASE_URL` enthält eine IP-Adresse oder kein `https://`.

**Dienst-Symbole fehlen.**
Saga lädt sie einmal von `cdn.jsdelivr.net` (selfh.st) und speichert sie. Ohne Internet erscheint der
Anfangsbuchstabe. Mit `ICON_CDN=` (leer) holt Saga gar nichts aus dem Internet.

**Favicons der Seiten (nur Lesezeichen ohne Symbol).** Dienste aus dem Admin-Bereich bekommen kein automatisches
Symbol – dort das Symbol setzen, sonst erscheint der Anfangsbuchstabe. Passt bei einem Lesezeichen kein
selfh.st-Symbol zum Domainnamen, holt Saga das Favicon der Seite (`<link rel="icon">`/`apple-touch-icon` aus dem
HTML-Kopf, sonst `/favicon.ico`), rechnet es in ein PNG um (höchstens 256 px) und legt es unter `/data/site-icons` ab;
nicht Gefundenes wird einen Tag lang nicht erneut gesucht, nach `5xx`/`403`/`429` (Bot-Schutz) nur eine Stunde.
Klappt es über den Server nicht, laden Browser und Apps das Favicon direkt von der Seite (ohne Cookies und Referer);
die Content-Security-Policy erlaubt dafür Bilder von genau den Adressen der eigenen Lesezeichen. Saga ruft dabei nur **öffentliche** Adressen auf (keine internen wie 192.168.x, 10.x, localhost, auch nicht
über Weiterleitungen), nur http/https auf den Standardports, mit Zeit- und Größenlimit, nur Rasterbilder (kein SVG)
und höchstens `FAVICON_RATE` Seiten je Konto in 10 Minuten. Interne Dienste behalten so den Anfangsbuchstaben –
dort das Symbol von Hand setzen. Abschalten: Admin-Bereich → Allgemein → Dienste → **Favicons laden** (dann nur
selfh.st, auch kein direktes Laden auf den Geräten) oder `FAVICONS=0` (der Server lädt nie Favicons; die Geräte
weiter, solange „Favicons laden“ an ist).

Beim **Raten** fragt Saga das Symbol-CDN nach Namensteilen des Hosts – auch bei internen Diensten: Für
`nextcloud.intern.example` geht z. B. `nextcloud.png` (und `intern.png`) als Dateiname an `cdn.jsdelivr.net`. Der
volle Hostname, die Adresse und die IP gehen nicht mit. Wer auch das nicht möchte, setzt `ICON_CDN=` (leer): dann
holt Saga keine Symbole aus dem Internet und rät nicht (Favicons öffentlicher Seiten weiter, solange „Favicons laden“
an ist). Ist das CDN oder eine Seite gerade nicht erreichbar, zeigt die Kachel den Anfangsbuchstaben; Saga versucht es
nach einigen Minuten erneut. Alte Fehl-Merker und Favicons (nach 30 Tagen neu geholt) räumt Saga stündlich weg.

**LDAP: „Dienstkonto-Anmeldung fehlgeschlagen“ oder Zertifikatsfehler.**
Mit „Verbindung testen“ prüfen. Bei eigener CA die Datei nach `certs/` legen (Abschnitt 7).

**SSO: „SSO-Anmeldung fehlgeschlagen“.**
Redirect-URI beim Anbieter prüfen (`BASE_URL/auth/callback`) und mit „Verbindung testen“ das
Discovery-Dokument kontrollieren. Details stehen in `docker compose logs saga`.

**Kalender: „Server ist nicht erreichbar oder nicht freigegeben“.**
Interne Server müssen unter Admin → Allgemein freigegeben sein. Kalender und Immich gehen nicht über
`HTTPS_PROXY`/`HTTP_PROXY` (Schutz davor, dass die Prüfung über den Proxy umgangen wird) – Saga braucht eine
direkte Verbindung zu diesen Servern.

**„Gerade sehr viele Anmeldungen – bitte gleich noch einmal versuchen.“**
Saga prüft höchstens `KDF_PARALLEL` Passwörter gleichzeitig (Standard 4, je Prüfung ca. 32 MB Speicher) und
wartet höchstens 2 Sekunden auf einen freien Platz. Kommt das im Alltag vor (viele Benutzer, kräftiger Server),
`KDF_PARALLEL` in der `.env` erhöhen.

**Anruf: „Direktverbindung nicht möglich“ oder es klingelt, verbindet aber nicht.**
Eine Seite sitzt hinter einer strengen Firewall oder im Mobilfunk-CGNAT. Einen TURN-Server eintragen (Abschnitt
„Anrufe“ → „TURN über Port 443“). Steht im Anruffenster „über Relais (TURN)“, klappt TURN. „Kamera/Mikrofon nicht
erlaubt“: im Browser beim Schloss-Symbol neben der Adresse erlauben; Anrufe brauchen `https`. Klingelt es nicht auf
anderen Seiten, prüfen, ob der Live-Kanal durch den Proxy kommt (Abschnitt 3).

**Hochladen oder Speichern scheitert mit „zu groß“ (413).**
Dateien: `ATTACH_MAX_MB` (Standard 10). Alles andere, z. B. sehr lange Seiten: `REQUEST_MAX_MB` (Standard 2).
Importe: `IMPORT_MAX_MB` (Standard 512). Kommt die Meldung vom Reverse Proxy, dort die Grenze anheben (Abschnitt 3) –
für Importe am besten nur für den Pfad `/api/import/upload`.

**Nach dem Passwortwechsel muss ich mich in den Apps neu anmelden.**
Gewollt: Ein neues Passwort meldet alle anderen Browser-Sitzungen und Apps ab (z. B. falls ein Gerät verloren
ging). Nur die Sitzung und die App, in der du das Passwort geändert hast, bleiben angemeldet.

**Die Glocke zählt erst nach einer Minute, offene Seiten aktualisieren sich nicht sofort.**
Dann kommt der Live-Kanal nicht durch und Saga fragt ersatzweise alle 60 Sekunden ab. Meist puffert der Reverse Proxy
die Antwort von `/api/events` oder schließt sie nach kurzer Zeit – Einstellungen in Abschnitt 3. Auch mehr als fünf
offene Tabs mit demselben Konto schalten die ältesten auf Abfrage um.

## 13. Alle Einstellungen der .env

| Variable | Standard | Bedeutung |
|---|---|---|
| `BASE_URL` | – (Pflicht) | Öffentliche Adresse von Saga |
| `SECRET_KEY` | – (Pflicht) | Mindestens 32 Zeichen, nie ändern |
| `POSTGRES_PASSWORD` | – (Pflicht) | Datenbank-Passwort |
| `POSTGRES_USER` / `POSTGRES_DB` | `saga` | Datenbank-Benutzer und -Name |
| `ADMIN_URL` | – | Link „Admin-Bereich“ im Benutzermenü der Admins |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | `admin` / erzeugt | Erstes Admin-Konto |
| `HOST_BIND` / `HOST_PORT` | `0.0.0.0` / `8080` | Wo Saga auf dem Server lauscht |
| `ADMIN_BIND` / `ADMIN_HOST_PORT` | `127.0.0.1` / `8081` | Wo der Admin-Bereich lauscht |
| `SAGA_TLS` / `TLS_LISTEN` | aus / `:443` | „Ein Name, ein Port“: Saga nimmt HTTPS selbst an, Anrufe über denselben Port (Abschnitt 3) |
| `TLS_PROXY_PROTOCOL` | `0` | `1` = PROXY-Kopf (v2/v1) vor jeder Verbindung verlangen (TLS-Durchreiche am Proxy) |
| `SAGA_TLS_CERT` / `SAGA_TLS_KEY` | – | eigene Zertifikatsdateien statt DNS-01/TLS-ALPN-01 über den eingebauten Knoten |
| `SAGA_TLS_RELOAD_S` | `30` | so oft prüft Saga die Zertifikatsdateien (neu laden ohne Neustart) |
| `TRUSTED_PROXIES` | `127.0.0.1` | IPs des Reverse Proxys (`*` = alle) |
| `CANONICAL_REDIRECT` | `true` | Andere Hostnamen auf `BASE_URL` umleiten |
| `HSTS` | `true` | Bei `https://` in `BASE_URL`: `Strict-Transport-Security: max-age=31536000` (ohne `includeSubDomains`/`preload`); `false` schaltet es ab |
| `PUBLIC_HOSTS` | – | Eigene Domains nur für öffentliche Seiten (Komma-getrennt, Abschnitt 9 „Seiten veröffentlichen“) |
| `PUBLIC_RATE` | `120` | Aufrufe öffentlicher Seiten je IP-Adresse und Minute (Bilder: das Fünffache) |
| `SESSION_HOURS` | `12` | Gültigkeit einer Browser-Sitzung (Apps bleiben angemeldet) |
| `PASSKEY_RP_ID` | Rechnername aus `BASE_URL` | Domain der Passkeys; nur setzen, wenn sie für eine übergeordnete Domain gelten sollen (z. B. `example.org`) |
| `SAGA_VERSION` | `2` | Welche Version `docker compose pull` holt: `2` (jeder Stand von `main`), `2.5`, `2.5.0` oder `testing-<commit>` (Abschnitt 11) |
| `BACKUP_KEEP` | `10` | So viele automatische/manuelle Backups bleiben in `/data/backups` |
| `BACKUP_VERIFY_MB` | `512` | Verschlüsselte Backups (Abschnitt 11): Dateien bis zu dieser Größe nach dem Hochladen ganz erneut herunterladen und vergleichen (größere sonntags) |
| `USER_BACKUP_MAX_MB` | `4096` | Persönliche Backups (Abschnitt 11): obere Grenze für die Größe je Backup und für Uploads beim Einspielen (die Grenze im Admin-Bereich kann nur kleiner sein) |
| `USER_BACKUP_DATA_MB` / `USER_BACKUP_FILES_MAX` | `64` / `20000` | Persönliche Backups einspielen: Größe von `daten.json` und Anzahl Dateien je Backup |
| `IMPORT_MAX_MB` / `IMPORT_UNPACKED_MAX_MB` | `512` / `2048` | Importe (Abschnitt 9 „Importieren“): Upload je Import (alle Dateien zusammen) und Summe entpackt bei ZIP-Dateien. Den Reverse Proxy für `/api/import/upload` entsprechend großzügig einstellen |
| `IMPORT_CSV_MAX_MB` / `IMPORT_CSV_ROWS_MAX` | `50` / `5000` | CSV-Import: Größe je Datei und Zeilen je Import |
| `IMPORT_PARALLEL` | `2` | Importe, die auf dem Server gleichzeitig laufen (weitere warten) |
| `BACKUP_CHUNK_MB` / `BACKUP_CHUNK_MIN_MB` | `32` / `10` | Nextcloud: Teilgröße beim Hochladen in Stücken (Chunking v2) und ab welcher Dateigröße |
| `SAGA_BACKUP_DIRS` | `/backup` | Verschlüsselte Backups, Ziel „Ordner im Container“: nur unterhalb dieser Wurzeln (Komma-Liste) |
| `SAGA_BACKUP_URL` / `SAGA_BACKUP_USER` / `SAGA_BACKUP_PASSWORD` | – | Nur für `run.py backup-holen`/`restore --schluessel` auf einem frischen Server: WebDAV-Adresse des Backup-Ordners und Zugang |
| `SAGA_BACKUP_S3_ENDPOINT` / `_BUCKET` / `_ACCESS_KEY` / `_SECRET_KEY` / `_REGION` / `_PREFIX` / `_STYLE` | – | Ebenso für ein S3-Ziel (Abschnitt 11, „Wiederherstellen mit Saga“) |
| `SAGA_BACKUP_PATH` | – | Ebenso für ein Ordner-Ziel (z. B. `/backup`) |
| `SAGA_RESTORE_TEST` | – | `1` = Testwiederherstellung: keine ausgehenden Verbindungen (Föderation, Mitteilungen, Backups, Versionshinweis, Kalender, KI, Immich, Websuche, Avatare); nur Lesen vom Backup-Ziel per Kommandozeile erlaubt |
| `SAGA_SANDBOX` | aus | `1` = Sandbox-Modus: jeder ausgehende Verkehr gesperrt, Ausgangskörbe halten zurück (Abschnitt 11, „Sandbox-Modus“); nur `1`/`0`/leer, sonst Startabbruch |
| `SAGA_SANDBOX_ALLOW` | – | Im Sandbox-Modus erlaubte Ziele `host:port,…` (IPv6 in `[]`, Port `*` = jeder), z. B. `ollama.lan:11434` |
| `SAGA_SANDBOX_DB_ALLOW` | – | Im Sandbox-Modus zusätzlich erlaubte Datenbank-Hosts `host[:port],…` (ohne Port = jeder); ab Werk erlaubt: Unix-Socket, Loopback, `db` |
| `SAGA_SANDBOX_HORN` | aus | `1` = eingebauten Gjallarhorn-Knoten trotz Sandbox starten (nur in Netzen ohne Weg nach außen) |
| `SAGA_UPDATE_CHECK` | `1` | `0` = nie bei GitHub nach neuen Versionen fragen (auch im Admin-Bereich abschaltbar) |
| `ADMIN_SESSION_HOURS` | `4` | Gültigkeit einer Sitzung im Admin-Bereich |
| `TIMEZONE` | `Europe/Berlin` | Zeitzone für Exporte |
| `ATTACH_MAX_MB` / `ATTACH_QUOTA_MB` | `10` / `500` | Größe je Datei / Speicher je Benutzer |
| `AVATAR_MAX_MB` | `5` | Größte Datei beim Hochladen eines Profilbilds |
| `CHAT_QUOTA_MB` | `4096` | Speicher für Chat-Anhänge je Benutzer (verschlüsselt, unter `STATE_DIR/chat`; laufende Uploads zählen mit). Im Admin änderbar |
| `VIDEO_MAX_MB` | `500` | Größte Datei im Chat – Videos und große Dateien (Format `saga-file/v2`, fortsetzbarer Upload). Im Admin änderbar |
| `SAGA_MEDIA` | `on` | `off` = Container ohne saga-media starten (Saga direkt auf Port 8080, wie bis 2.3; Abschnitt 3 „Medienpfad“) |
| `MEDIA_INTERNAL_PORT` | `8079` | Mit saga-media: interner Port von Saga (nur `127.0.0.1`) |
| `MEDIA_AUTHZ_TTL` | `60` | saga-media: so viele Sekunden höchstens gilt eine Leseerlaubnis für einen Anhang (0–60) |
| `MEDIA_MAX_CONNS` / `MEDIA_MAX_STREAMS` / `MEDIA_MAX_STREAMS_IP` | `4096` / `1024` / `128` | saga-media: offene Verbindungen / gleichzeitige Datei-Downloads insgesamt / je Client-Adresse |
| `MEDIA_MAX_CONNS_IP` / `MEDIA_IDLE_UNAUTH` | `256` / `10` | saga-media (ab 2.4): offene Verbindungen je Client-Adresse (vertraute Proxys aus `TRUSTED_PROXIES` ausgenommen; darüber wird zuerst die am längsten ruhende Verbindung dieser Adresse geschlossen) / Sekunden Leerlauf einer Keep-Alive-Verbindung ohne Anmeldedaten. Ist `MEDIA_MAX_CONNS` erreicht, schließt saga-media ruhende Verbindungen, statt neue warten zu lassen |
| `MEDIA_STALL_TIMEOUT` | `60` | saga-media: Sekunden ohne Fortschritt beim Hoch- oder Herunterladen, bis die Verbindung schließt |
| `MEDIA_ACCEL` / `MEDIA_ACCEL_PREFIX` | `off` / `/_saga_media/` (Caddy `/`) | Ohne saga-media: `nginx` oder `caddy` = der Reverse Proxy liefert Chat-Anhänge per `X-Accel-Redirect` |
| `MEDIA_PY_STREAMS` | `4` | Ohne saga-media und `MEDIA_ACCEL`: höchstens so viele Anhänge liefert Python gleichzeitig aus |
| `CHAT_OFFLINE_GRACE` | `30` | Sekunden ohne Live-Verbindung, bis eine Person als offline gilt (Online-Status in Chats, 2.4) |
| `REQUEST_MAX_MB` | `2` | Größte Anfrage außer Datei-Uploads (z. B. sehr lange Seiten); größere bekommen 413 |
| `KDF_PARALLEL` | `4` | So viele Passwortprüfungen gleichzeitig (je ca. 32 MB Speicher); weitere warten bis 2 s |
| `NOTE_MAX_COUNT` | `5000` | Seiten je Benutzer (ohne Datenbank-Einträge und Papierkorb) |
| `NOTE_ROW_MAX_COUNT` | `50000` (mind. 10 × `NOTE_MAX_COUNT`) | Datenbank-Einträge je Benutzer (ohne Papierkorb). Sicherheitsnetz: alles zusammen inkl. Papierkorb höchstens 2 × (beide Grenzen) |
| `GZIP_LEVEL` / `GZIP_MIN_BYTES` | `5` / `1024` | Kompression (gzip) für JSON, Text, JS, CSS ab dieser Größe; `0` = aus. Nie für den Live-Kanal, Bilder und Dateien |
| `SAGA_ORJSON` | `1` | `0` = JSON-Antworten mit der Standardbibliothek statt `orjson` (gleiche Ausgabe, nur langsamer) |
| `IMMICH_URL` | – | Vorschlag im Immich-Dialog (wird automatisch freigegeben) |
| `NEXTCLOUD_URL` | – | Vorschlag im Reiter „Nextcloud“ der Einstellungen (Host wird automatisch freigegeben) |
| `NC_CACHE_MB` | `300` | Nextcloud-Dateien in Seiten: Obergrenze für zwischengespeicherte Vorschaubilder (`/data/nc-cache`, älteste zuerst weg) |
| `NC_DOWNLOAD_MAX_MB` | `2048` | Nextcloud-Dateien in Seiten: größter Download über Saga (gestreamt) |
| `NC_FED_MAX_MB` | `50` | Nextcloud-Dateien in Seiten: größter Download für Personen anderer Saga-Instanzen |
| `ICON_CDN` | selfh.st über jsDelivr | Quelle der Dienst-Symbole; leer = keine |
| `FAVICONS` | `1` | `0` = der Server lädt nie Favicons von Seiten (Lesezeichen ohne Symbol), unabhängig von „Favicons laden“; die Geräte laden sie dann direkt, solange „Favicons laden“ an ist |
| `FAVICON_RATE` | `30` | Favicon-Abrufe je Konto in 10 Minuten |
| `STATUS_INTERVAL` | `60` | Sekunden zwischen Status-Prüfungen |
| `CACHE_TTL` | `60` | Sekunden, die Konto- und Dienstdaten zwischengespeichert werden |
| `LIVE_PING` | `25` | Sekunden bis zur Heartbeat-Zeile im Live-Kanal (hält Proxys offen) |
| `LIVE_MAX_PER_USER` / `LIVE_MAX_TOTAL` | `5` / `2000` | Live-Verbindungen je Konto (die älteste wird geschlossen) / insgesamt |
| `COLLAB_MAX_TOTAL` / `COLLAB_MAT_DELAY` / `COLLAB_CHECK` | `2000` / `2` / `25` | Gleichzeitig bearbeiten live (2.5, Admin-Schalter): WebSocket-Verbindungen insgesamt / Sekunden bis zum Speichern als Seite / Sekunden bis zur erneuten Rechteprüfung |
| `LIVE_MAX_AGE` | `3600` | Nach so vielen Sekunden baut der Browser die Live-Verbindung neu auf (Sitzung wird dabei frisch geprüft) |
| `FED_ALLOW_HTTP` | – | `1` = Föderation auch über http (nur für Tests; sonst nur https) |
| `FED_RATE` / `FED_TIMEOUT` | `600` / `10` | Anfragen je Minute und verbundener Instanz / Sekunden bis zur Zeitüberschreitung |
| `FED_UPLOAD_QUOTA_MB` | `200` | Speicher je Person eines anderen Servers für Uploads in Seiten hier (zählt zusätzlich beim Eigentümer) |
| `FED_WATCH_TTL` | `90` | Sekunden, die ein Abo (Live/Anwesenheit) einer fremden Seite ohne Erneuerung gilt |
| `FED_EXPRESS_TIMEOUT` / `FED_EXPRESS_WORKERS` | `5` / `8` | Sekunden für die sofortige Zustellung (danach Ausgangskorb) / Threads dafür |
| `FED_PEER_SLOTS` / `FED_OUT_WORKERS` | `3` / `4` | Hintergrund-Aufträge je verbundenem Server gleichzeitig (ein langsamer Server belegt nicht mehr) / Threads für den Ausgangskorb |
| `FED_CHAT_IN_RATE` | `1200` | Chat-Nachrichten je Minute, die ein Server als Heim hierher zustellen darf (darüber: später erneut) |
| `FED_CHAT_CACHE_MB` / `FED_CHAT_CACHE_DAYS` | `1024` / `30` | Zwischenkopien von Chat-Anhängen anderer Server: Speicher je Server / Tage ohne Abruf, bis sie verfallen (werden bei Bedarf neu geholt; von getrennten Servern bleiben sie) |
| `SEARXNG_URL` / `SEARXNG_SECRET` | – | Websuche (Abschnitt 10) |
| `AI_WEB_FETCH` / `AI_WEB_RATE` | `2` / `10` | Websuche der KI: Trefferseiten, deren Text gelesen wird (0 = nur Ausschnitte); Websuchen je Person in 10 Minuten |
| `SEARCH_LANGUAGE` / `SEARCH_SAFESEARCH` | `de-DE` / `0` | Sprache und Filter der Websuche |
| `LOG_LEVEL` | `info` | Ausführlichkeit des Logs |
| `DATABASE_URL` | aus `POSTGRES_*` | Eigene Datenbank-Verbindung (statt des `db`-Containers) |
