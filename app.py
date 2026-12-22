"""Saga - Dashboard, Seiten/Notizen, Aufgaben, Kalender, Lesezeichen.

Benutzer: lokale Konten, optional LDAP/Active Directory und OIDC (SSO) - eingerichtet im Admin-Bereich
(eigener Port, admin.py). Dienste legt der Admin an; ein Benutzer sieht einen Dienst, wenn er in der
Gruppe <Gruppen-Kennung><slug> ist (Standard: s_<slug>), in einer der Zusatzgruppen, oder wenn der Dienst
"fuer alle" freigegeben ist. Optional werden Dienste aus LDAP-Gruppenbeschreibungen uebernommen
(FreeIPA-Stil "Text || Name|URL|icon|Kategorie"). Dazu kommen die eigenen Lesezeichen jedes Benutzers.

Jeder Benutzer verwaltet seinen Bereich selbst: Seiten, Aufgaben, Lesezeichen, Kalender (CalDAV),
Immich, App-Schluessel. Daten: PostgreSQL (db.py), Dateien in STATE_DIR.
"""
from saga import sandbox  # 2915: Sandbox-Modus (SAGA_SANDBOX=1) - Sperre vor allen anderen Importen
import asyncio
import json
import os
import re
import time
from contextlib import asynccontextmanager
from urllib.parse import urlparse
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
import auth
import db
from version import API_LEVEL, BUILD, FEATURES, LIVE_FEATURE, MFA_STRICT_MIN_APP, MIN_APP, VERSION, channel

from saga import app_api, app_login, bookorbit, bookorbit_pages, calendars, comments, csv_export, dashboard, databases, files, immich, links, page_tools, page_widgets, pages, publish, sharing, tasks, web_auth
from saga import ai, ai_chat, avatars, calls, chat, chat_files, federation, horn, horn_ops, i18n, live, mfa, notify, push, push_stream
from saga import mfa_gate                   # 2777: strenge 2FA-Sperre (Erlaubnisliste) als Abhaengigkeit jeder Route
from saga import raum                       # 2956: Raumdisplay (sgr_) - zentrale Sperre ausserhalb /api/raum/v1/
from saga import raum_anruf                # 3490: Anruf-Identitaet des Displays (Schluessel, Bestaetigung)
from saga import raum_koppeln               # 2957: Raumdisplay koppeln (QR mit Vergleichssymbolen)
from saga import raum_daten                # 2959: Raumdisplay - Zustand, Listen, Kalender, Rueckgaengig, Freigaben
from saga import raum_hoeren                # 2972: Raumdisplay - Spracherkennung ueber Saga (Rueckfall, Standard aus)
from saga import raum_ki                    # 2961: Raumdisplay - Sprach-Endpunkt (Anthropic, Werkzeug-Schleife)
from saga import raum_einst                 # 2958: Raumdisplay - Sprache und Aktivierungswort je Display
from saga import raum_konto                 # 2963: Raumdisplay - KI-Verbrauch und eigener Anthropic-Schluessel je Konto
from saga import raum_ha                    # 2960: Raumdisplay - Home-Assistant-Anbindung je Konto, HA-Freigaben je Display
from saga import raum_ha_display            # 2962: Raumdisplay - haengt SagaHa in raum_ki ein, HA im /zustand, Knoepfe
from saga import raum_medien                # 3051: Raumdisplay - "Jetzt laeuft" (Medien ueber HA), Sprache, Ducking
from saga import raum_bibliothek            # 3192: Raumdisplay - Bibliothek (Playlists, Alben, Kuenstler, Titel, Suche) in der Player-Vollansicht
from saga import raum_stimme                # 3172: Raumdisplay - ElevenLabs-Stimme (Schluessel, Zaehler, Synthese-Endpunkt)
from saga import echo, echo_geraete, echo_sprache, echo_ton, echo_timer  # noqa: F401  3254-3258: Echo-Dots (EchoMuse-Controller)
from saga import raum_bruecke               # 3128: Raumdisplay als eigener Lautsprecher (Bruecke fuer die HA-Integration, Stream-Proxy)
from saga import raum_musik                 # 3051 (Schritt 2): Raumdisplay - "Spiel ..." ueber Music Assistant (Navidrome), Hoerspiel-Folgen
from saga import raum_aufraeumen            # 3060: Raumdisplay - abgehakte Punkte markierter Seiten morgens in die Ablage
from saga import collab                     # 2.5 (P3 Stufe 2): WebSocket /api/collab, Admin-Schalter notes.live
from saga import fed_calls, fed_chat, fed_dir, fed_keys, fed_pages      # Foederation 2.3: Adressbuch, Schluessel, Chats, Anrufe, Seiten
from saga import fed_collab                 # 2.5 (P3-E7): live mitschreiben ueber Servergrenzen (collab1)
from saga import chat_status                     # 2.4: Gelesen-Bestaetigungen und Online-Status (haengt sich in chat, live, fed_chat ein)
from saga import chat_x3                         # 2.5: Reaktionen, Bearbeiten, Sprachnachrichten (haengt sich in chat, fed_chat ein)
from saga import chat_grp                        # 2.5: Gruppenbild/-rechte, Admin-Loeschen, Anheften, Blockieren, Melden (Chat-Standard B)
from saga import chat_unfurl                     # 2.5 (Chat-Alltag): Linkvorschau fuer den Absender (netguard)
from saga import calldiag                      # 2.5: Anruf-Diagnose POST /api/calls/diag (nur Server-Log)
from saga import ai_say                        # 2.6 K-H (2268): Bausteine der Kollegin, /api/ai/prefs
from saga import call_add                      # 2.5 (L8): Personen zum laufenden Gruppenanruf holen
from saga import pmdiag                        # 2.5 (T6): Editor-Diagnose POST /api/diag (Round-Trip-Abweichungen, nur Server-Log)
from saga import clientlog                     # 2.5: Fehlerberichte/Diagnose POST /api/client/log|diag (Server-Log + diag_event)
from saga import diagstore                     # 2.5: Diagnose-Meldungen in der DB (Admin -> Diagnose), Puffer + Aufraeumen
from saga import contacts                        # 2.5: Kontakte im Chat (Tabelle chat_contact, Endpunkte in saga.chat)
from saga import contact_book                    # 2.6 (Bugs-DB 2027a): Adressbuch /api/contacts (Tabellen contact, contact_addr)
from saga import firststeps                      # 2.6 (Bugs-DB 2031): Erste Schritte /api/first-steps
from saga import testclock                       # 2.6 (K-T 2265): Testuhr /_test/... nur mit SAGA_TEST_HOOKS=1 und von 127.0.0.1
from saga.core import BASE_URL, E, HERE, PUBLIC_HOSTS, REQUEST_MAX, SECRET, SESSION_HOURS, BodyLimit, Compress, LangMiddleware, MEDIA_FRONT, MediaAuthHint, SecHeaders, title
from saga.dashboard import _status_loop
from saga.files import files_gc, files_init, tmp_cleanup
from saga.notes import FILE_MAX
from saga import backups, graph, nextcloud, pageindex, siteicons, userbackup
from saga import gallery                       # 2.5: Vorlagengalerie (/api/gallery...)
from saga import covers                        # 2.5: Titelbild-Galerie (/covers/<id>.jpg, /api/covers, /api/account/pages)
from saga import siegel                        # 2.5: Saga-Siegel als Seitensymbole (/siegel/<farbe>/<motiv>.svg, /api/siegel)
from saga import page_blocks                   # 2.5 (P6-4): Bloecke auf eine andere Seite verschieben
from saga import import_common, importer      # 2.5 (Paket 2): Importe (/api/import/...)
from saga import people                        # 2.5 (Paket 1): Personen-Auswahl (/api/notes/{nid}/people)
from saga import tasksrc                       # 2.5 (Paket 7): Aufgabenquellen (/api/tasks/src/..., /api/notes/{db}/tasksource)
from saga import api_v1, apitok, mcp, webhooks  # 2.5 (Paket 1 E5-E7): API-Tokens, /api/v1, Webhooks, MCP-Server
from saga import oauth                        # 2.6 (Bugs-DB 2264): MCP mit OAuth (/.well-known/oauth-*, /oauth/*)
from saga import mentions                     # 2.5 (P6-5): @Erwaehnungen (entprellte Mitteilungen)
from saga import jobs                         # 2.6 (K-A2 2266): Auftrags-Maschine der Kollegin (Worker, Stempel in bus.fire)
from saga import user_status                  # 2.6 (Bugs-DB 2029): eigener Status /api/account/status, reachability()
from saga import ai_task                      # 2.6 (K-A6 2266): Runner ai.task (Geruest, Planer mit K-B)
from saga import ai_jobs                      # 2.6 (K-B 2267): Planer + Auftraege-API (saga/ai_plan.py, saga/ai_undo.py)
from saga import ai_saga                      # 2.6 (K-I 2269): Ort "Saga", Einwilligung, Meine Daten
from saga import ai_notify  # noqa: F401 - 2.6 (K-C 2270): Glocke/Push zu Auftraegen, Knoepfe (saga/ai_act.py)
from saga import ai_today                     # 2.6 (K-D 2271): Tageszeile /api/ai/today, /api/ai/today/quiet
from saga import ai_stt                       # 2.6 (K-F 2274): Diktat POST /api/ai/transcribe (Durchreiche, Ton nie gespeichert)
from saga import widget_push                  # 2.6 (Bugs-DB 2188): stiller Widget-Push, /api/app/widgets
from saga import memory                       # 2.6 (Bugs-DB 2581): Gedaechtnis /api/v1/memory/..., /api/account/memory
from saga import memory_archiv               # 2675: Gedaechtnis-Archiv /api/v1/memory/archiv...
from saga import memory_space                # 3771: Gedaechtnis als Raum (3D-Ansicht) /gedaechtnis, /api/memory/space
from saga import memory_doppel               # 3916: Doppel-Kandidaten /api/v1/memory/doppel...

# Re-Exporte fuer admin.py ("import app as hk"), run.py, Tests (app.files_gc, app.delete_user_data)
# und tools/migrate_hlidskjalf.py (app._cal_fernet)
from saga.calendars import _cal_fernet  # noqa: F401
from saga.core import ADMIN_URL, ASSET_V, CA_FILE  # noqa: F401
from saga.dashboard import all_services, services_changed, visible_services  # noqa: F401
from saga.siteicons import svc_icon_path  # noqa: F401
from saga.userdata import delete_user_data, revoke_user_logins, user_usage  # noqa: F401
from saga.web_auth import EMAIL_RE, GW_WARN, PROXY_WARN, _ip  # noqa: F401
__all__ = ["app", "files_gc", "ADMIN_URL", "ASSET_V", "BASE_URL", "CA_FILE", "EMAIL_RE", "HERE", "GW_WARN", "PROXY_WARN", "SECRET", "_cal_fernet", "_ip",
           "all_services", "delete_user_data", "revoke_user_logins", "services_changed", "svc_icon_path", "title", "user_usage",
           "visible_services"]


# --- App --------------------------------------------------------------------
@asynccontextmanager
async def lifespan(_app):
    await asyncio.to_thread(db.wait_ready)
    await asyncio.to_thread(sandbox.server_guard)            # 2928: SAGA_SANDBOX=1 nie auf einer markierten (Produktiv-)DB
    await asyncio.to_thread(db.init_schema)
    await asyncio.to_thread(auth.bootstrap_admin)
    await asyncio.to_thread(sandbox.start_report)            # 2915: Sandbox-Modus bzw. Zurueckgehaltenes laut melden
    files_init()
    gallery.load()                                           # 2.5: Vorlagengalerie (gallery/ bzw. SAGA_GALLERY_DIR)
    task = asyncio.create_task(_status_loop())
    live.start()                                             # Live-Kanal (/api/events) und Anwesenheit
    collab.start()                                           # 2.5 (P3 Stufe 2): gleichzeitig bearbeiten (CRDT-Hub)
    fed_collab.start()                                       # 2.5 (P3-E7): Abos fremder Personen (collab1) aufraeumen
    push.start()                                             # Mitteilungen aufs Handy/Desktop (Warteschlange)
    push_stream.start()                                      # 2.5: eigene Push-Verbindung der Apps (/api/push/stream)
    federation.start()                                       # Foederation: Ausgangskorb (Ereignisse an andere Instanzen)
    calls.start()                                            # Anrufe: Klingeldauer, verlorene Verbindungen (2.1)
    mfa_gate.start()                                         # 2777: offene Verbindungen gesperrter Konten schliessen (Schalter)
    pageindex.start()                                        # Suchtext/Verweise/Vorschaubilder abgleichen (2.2)
    backups.start()                                          # verschluesselte Backups auf WebDAV/Nextcloud (2.3, Zeitplan)
    userbackup.start()                                       # persoenliche Backups je Konto (2.3, Zeitplan)
    tasksrc.start()                                          # 2.5 (Paket 7): taegliche Zusammenfassung task.due
    ai_today.start()                                         # 4252: sichtbare Aufgabenquellen merken (Zugriffsende melden)
    raum_medien.start()                                      # 3051: gedaempfte Player nach einem Neustart zurueckstellen
    echo_sprache.start()                                     # 3256: Sprachverbindungen der Echo-Dots, Timer-Takt (3258)
    echo.start()                                             # 3254: Abgleich mit dem EchoMuse-Controller (leer ohne Einrichtung)
    raum_aufraeumen.register()                               # 3060: am selben Takt - Raumdisplay-Listen morgens aufraeumen
    webhooks.start()                                         # 2.5: Webhook-Zustellung (Ausgangskorb webhook_delivery)
    mentions.start()                                         # 2.5 (P6-5): Erwaehnungen entprellt mitteilen
    ai_task.register()                                       # 2.6 (K-A6): Runner ai.task (schon beim Import, hier ausdruecklich)
    ai_notify.register()                                     # 2.6 (K-C 2270): Haken fuer job.* in saga.push
    jobs.start()                                             # 2.6 (K-A2): Auftraege der Kollegin (nicht bei SAGA_RESTORE_TEST)
    user_status.start()                                      # 2.6 (Bugs-DB 2029): abgelaufene Status zuruecksetzen (2407)
    memory.start()                                           # 2.6 (Bugs-DB 2581): Gedaechtnis einbetten (entprellt), Zaehler spiegeln
    bookorbit.start()                                        # 2.5: BookOrbit-Tokens etwa taeglich erneuern
    await asyncio.to_thread(import_common.on_start)          # 2.5: abgebrochene Importe markieren, alte Uploads weg
    await asyncio.to_thread(contacts.backfill_once)          # 2.5: Kontakte rueckwirkend aus vorhandenen Chats (einmalig)
    await asyncio.to_thread(contacts.book_fill_once)         # 2.6 (2027a): Adressbuch aus den Kontakten fuellen (einmalig, Migration 38)

    async def _gc_loop():
        purged = 0.0
        while True:
            try:
                if time.time() - purged >= 86400:             # Benachrichtigungen aelter als 90 Tage: beim Start und taeglich
                    purged = time.time()
                    n = await asyncio.to_thread(notify.purge)
                    if n:
                        print(f"notify: {n} alte Benachrichtigung(en) entfernt", flush=True)
            except Exception as ex:
                print(f"notify-purge: {type(ex).__name__}: {ex}", flush=True)
            try:
                n = await asyncio.to_thread(chat.purge)        # abgelaufene Chat-Nachrichten, Anhaenge ohne Nachricht: stuendlich
                if n:
                    print(f"chat: {n} abgelaufene Nachricht(en) entfernt", flush=True)
                await asyncio.to_thread(chat.convert_v3)       # 2.5: bestehende Chats auf Stufe 3 umstellen (wenn bereit)
            except Exception as ex:
                print(f"chat-purge: {type(ex).__name__}: {ex}", flush=True)
            await asyncio.sleep(3600)
            try:
                n = await asyncio.to_thread(files_gc)
                if n:
                    print(f"files-gc: {n} verwaiste Datei(en) entfernt", flush=True)
                await asyncio.to_thread(tmp_cleanup)          # liegengebliebene Zwischendateien (> 1 h)
                await asyncio.to_thread(import_common.cleanup)  # abgelaufene Import-Uploads (> 30 min ohne Lauf)
                await asyncio.to_thread(siteicons.cleanup)    # Kachel-Symbole: alte .missing/.tmp, Favicons nach 30 Tagen
            except Exception as ex:
                print(f"files-gc: {type(ex).__name__}: {ex}", flush=True)
            try:
                n = await asyncio.to_thread(diagstore.purge)  # 2.5: Diagnose-Meldungen nach Aufbewahrung/Obergrenze
                if n:
                    print(f"diag: {n} alte Meldung(en) entfernt", flush=True)
            except Exception as ex:
                print(f"diag-purge: {type(ex).__name__}: {ex}", flush=True)
    gc_task = asyncio.create_task(_gc_loop())
    yield
    await collab.shutdown()                                  # offene Live-Seiten materialisieren und verdichten
    echo.stop()
    echo_sprache.stop()
    jobs.stop()
    user_status.stop()
    await asyncio.to_thread(memory.stop)                     # 2.6 (Bugs-DB 2581): faellige Spiegelungen noch schreiben
    mentions.stop()
    bookorbit.stop()
    await asyncio.to_thread(diagstore.stop)                  # 2.5: gepufferte Diagnose-Meldungen noch schreiben
    webhooks.stop()
    backups.stop()
    tasksrc.stop()
    userbackup.stop()
    pageindex.stop()
    calls.stop()
    mfa_gate.stop()
    push_stream.stop()
    push.stop()
    live.stop()
    federation.stop()
    task.cancel()
    gc_task.cancel()


# 2777: Konto mit offener Pflicht-Einrichtung des zweiten Faktors erreicht nur die Erlaubnisliste (saga/mfa_gate.py) -
# als Abhaengigkeit JEDER Route (auch kuenftiger), geprueft nach dem Routing (Route statt Adress-Praefix).
# 2956: davor raum.gate - ein Raumdisplay-Token (sgr_) erreicht nur Raum-Routen unter /api/raum/v1/ (zweite Linie hinter
# der Middleware raum.Sperre ganz aussen, s. u.)
app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
              dependencies=[Depends(raum.gate), Depends(mfa_gate.gate)])
app.add_exception_handler(mfa_gate.SetupRequired, mfa_gate.handler)
app.add_exception_handler(raum.Abgelehnt, raum.handler)
# 2.5 (P3 Stufe 2): WebSocket /api/collab - innerhalb der SessionMiddleware (Cookie-Anmeldung), ohne FastAPI-Routing
app.add_middleware(collab.Front)
app.add_middleware(api_v1.SchrankenNeu)          # 4219/4220: Token-Schranken gelten nur fuer ihre eigene Anfrage
app.add_middleware(LangMiddleware, session_key="uid")      # vor SessionMiddleware registriert = laeuft danach (kennt die Sitzung)
app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET,
    session_cookie="saga",
    https_only=BASE_URL.startswith("https://"),
    same_site="lax",
    max_age=SESSION_HOURS * 3600,
)
# gzip fuer JSON/Text/JS/CSS ab 1 KB (saga.core.Compress) - nicht fuer den Live-Kanal/KI-Stream (text/event-stream),
# Bilder, Dateien, Zip, Teilantworten. Hier registriert = laeuft innerhalb von canonical_host/BodyLimit.
app.add_middleware(Compress)
if MEDIA_FRONT:                                            # 2.4: saga-media davor - angemeldete Anfragen kennzeichnen (S1b)
    app.add_middleware(MediaAuthHint)
class _Static(StaticFiles):
    """Bughunt P05: /static/...?v=<aktueller Fingerabdruck> unbegrenzt zwischenspeichern (der Fingerabdruck aendert sich
    mit jeder Datei in static/), sonst bei jeder Nutzung nachfragen (304) - vorher galt die heuristische Cache-Zeit."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        r = super().file_response(full_path, stat_result, scope, status_code)
        qs = scope.get("query_string") or b""
        if r.status_code == 200 and (b"v=" + ASSET_V.encode()) in qs.split(b"&"):
            r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            r.headers.setdefault("Cache-Control", "no-cache")
        if r.status_code == 200 and str(full_path).endswith("mermaid-frame.html"):
            # 2.5 (P6-1): nur Saga selbst darf den Mermaid-Rahmen einbetten (frame-ancestors geht nicht per <meta>)
            r.headers["Content-Security-Policy"] = ("default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src data:; "
                                                    "font-src 'none'; connect-src 'none'; form-action 'none'; base-uri 'none'; "
                                                    "frame-ancestors 'self'")
        return r


app.mount("/static", _Static(directory=os.path.join(HERE, "static")), name="static")

# Aufrufe ueber andere Hostnamen (interne IP/DNS, alter Name) auf BASE_URL umleiten.
# Verhindert Login-Fehler (mismatching_state), weil Cookies an genau einen Host gebunden sind.
CANONICAL = E.get("CANONICAL_REDIRECT", "true").lower() in ("1", "true", "yes", "on")
_BASE_HOST = urlparse(BASE_URL).netloc.lower()
# Eigene Domains nur fuer oeffentliche Seiten (z. B. blog.example.org -> Startseite fuer Besucher und /@name/...):
# dort werden "/", "/@..." und /static/ ausgeliefert, alles andere (Anmeldung, API) geht weiter auf BASE_URL.


def _public_path(path):
    # /api/avatar/: Profilbilder auf veroeffentlichten Seiten (nur, wenn die Person es erlaubt hat - prueft saga.avatars)
    # /lang: Sprachumschalter der oeffentlichen 404-Seite (setzt nur das Sprach-Cookie dieser Domain)
    # /covers/: Titelbild-Galerie (2.5, gemeinfreie bzw. vom Admin freigegebene Bilder - Titelbilder veroeffentlichter Seiten)
    # /siegel/: Saga-Siegel (2.5, mitgelieferte Seitensymbole - auch auf veroeffentlichten Seiten)
    return (path in ("/", "/lang") or path.startswith("/@") or path.startswith("/static/")
            or path.startswith("/api/avatar/") or path.startswith("/covers/") or path.startswith("/siegel/"))


@app.middleware("http")
async def canonical_host(request: Request, call_next):
    # /internal/...: nur saga-media ueber 127.0.0.1 (mit internem Schluessel) - nie umleiten, sonst bekommt z. B. die
    # Abfrage /internal/horn/conf nur 308 und der eingebaute Knoten startet nie
    if CANONICAL and request.url.path != "/healthz" and not request.url.path.startswith("/internal/"):
        # Reverse Proxys, die den Host umschreiben, liefern den oeffentlichen Namen in X-Forwarded-Host.
        # Unkritisch: der Header entscheidet nur OB umgeleitet wird - das Ziel ist immer die feste BASE_URL.
        fwd = (request.headers.get("x-forwarded-host") or "").split(",")[0].strip().lower()
        host = fwd or (request.headers.get("host") or "").lower()
        if host and host != _BASE_HOST and not (host in PUBLIC_HOSTS and _public_path(request.url.path)):
            q = ("?" + request.url.query) if request.url.query else ""
            return RedirectResponse(BASE_URL + request.url.path + q, status_code=308)
    try:
        return await call_next(request)
    except RuntimeError as ex:
        # Browser bricht die Anfrage ab, bevor die Antwort beginnt (z. B. Streaming/Ereignisse beim Seitenwechsel):
        # Starlette meldet dann "No response returned." - leise, ohne Stacktrace (die Antwort erreicht ohnehin niemanden).
        # Ist die Verbindung noch offen, bleibt es beim Fehler wie bisher.
        if str(ex) != "No response returned." or not await request.is_disconnected():
            raise
        return Response(status_code=204)


# 2.5 Gjallarhorn: connect-src der HTML-Seiten um die Adressen der Knoten ergaenzen (nur mit Feature-Flag calls.horn)
app.add_middleware(horn.NodeCsp)
app.add_middleware(SecHeaders)          # Bughunt Sicherheit V2/V3: HSTS, Permissions-Policy, X-Frame-Options


# Groesse von Anfragen begrenzen - als letzte registriert = laeuft zuerst (vor Sitzung, Umleitung, Endpunkten).
# Uploads: ATTACH_MAX_MB + Formular-Rahmen (etwas mehr als die Pruefung in files.py, die mit Text antwortet).
app.add_middleware(BodyLimit, default=REQUEST_MAX,
                   rules=[("POST", re.compile(r"/api/files"), max(REQUEST_MAX, FILE_MAX + 256 * 1024)),
                          ("POST", re.compile(r"/api/v1/files"), max(REQUEST_MAX, FILE_MAX + 256 * 1024)),     # 2.5: API-Upload
                          ("POST", re.compile(r"/api/chats/[0-9]+/files"), max(REQUEST_MAX, FILE_MAX + 1024)),
                          ("PUT", re.compile(r"/api/chat/uploads/[A-Za-z0-9_-]+"), chat.UPLOAD_PART + 1024),     # 2.4 ohne saga-media
                          ("POST", re.compile(r"/fed/v2/notes/[0-9]+/files"), max(REQUEST_MAX, FILE_MAX + 64 * 1024)),
                          ("PUT", re.compile(r"/api/account/avatar"), max(REQUEST_MAX, avatars.UPLOAD_MAX + 64 * 1024)),
                          ("POST", re.compile(r"/api/account/backup/restore/upload"), userbackup.HARD_MAX_MB * 1024 * 1024 + 1024 * 1024),
                          ("POST", re.compile(r"/api/import/upload"), import_common.IMPORT_MAX + 1024 * 1024),
                          ("POST", re.compile(r"/api/ai/transcribe"), ai_stt.BODY_LIMIT),         # 2.6 (K-F 2274): Diktat 2 MiB
                          ("POST", re.compile(r"/api/raum/v1/hoeren"), ai_stt.BODY_LIMIT)])       # 2972: Raumdisplay, wie Diktat
# 2.5: eigene Push-Verbindung der Apps (WebSocket /api/push/stream) - als letzte registriert = ganz aussen, ohne die
# Middlewares und das Routing darunter (spart Speicher je ruhender Verbindung, saga.push_stream.Front)
app.add_middleware(push_stream.Front)
# 2956: Raumdisplay-Token (sgr_, in jedem Kopf ausser Cookie oder in der Abfrage) ausserhalb /api/raum/v1/ -> 403
# raum_scope, WebSocket 4403 - ganz aussen (nach push_stream.Front registriert): vor allen eigenen ASGI-Wegen
# (/api/push/stream, /api/collab), /static und jeder kuenftigen Route, ohne Datenbank (saga/raum.py)
app.add_middleware(raum.Sperre)


# Bughunt D11: unbekannte Adressen im Browser bekommen die gestaltete 404 statt rohem JSON (API und Apps unveraendert)
from starlette.exceptions import HTTPException as _StarletteHTTPException  # noqa: E402
from fastapi.exception_handlers import http_exception_handler as _http_exc  # noqa: E402

_JSON_404 = ("/api/", "/fed/", "/internal/", "/static/", "/.well-known/", "/i18n/")


@app.exception_handler(_StarletteHTTPException)
async def _html_404(request: Request, exc):
    if (exc.status_code == 404 and request.method in ("GET", "HEAD") and not request.url.path.startswith(_JSON_404)
            and "text/html" in (request.headers.get("accept") or "")):
        try:
            return publish.not_found()
        except Exception:  # noqa: BLE001 - lieber die schlichte Antwort als ein 500
            pass
    return await _http_exc(request, exc)


# --- Routes -----------------------------------------------------------------
@app.get("/healthz", response_class=PlainTextResponse)
def healthz():
    # 2915: Sandbox-Modus sichtbar fuer Monitoring (Text bleibt "ok" fuer bestehende Pruefungen)
    return PlainTextResponse("ok", headers={"X-Saga-Sandbox": "1"}) if sandbox.ON else "ok"


@app.get("/api/version")
def api_version():
    """Fuer Apps und Monitoring: Server-Version, Schnittstellen-Stand und die aelteste App-Version, die alles kann.
    version = SemVer ohne Build-Kennung (z. B. "2.2.0" oder "2.2.0-rc.7"), build = Kurz-SHA bei Testing-Builds,
    channel = stable | rc | testing."""
    return JSONResponse({"name": "Saga", "version": VERSION, "build": BUILD, "channel": channel(), "api": API_LEVEL,
                         "min_app": MIN_APP, "min_app_strict": MFA_STRICT_MIN_APP, "schema": db.SCHEMA_VERSION,
                         "features": list(FEATURES) + ([LIVE_FEATURE] if collab.enabled() else [])
                                     + (["unfurl1"] if chat_unfurl.enabled() else []) + calldiag.features() + pmdiag.features() + clientlog.features()
                                     + mfa_gate.features(),
                         "sandbox": sandbox.ON},          # 2915: SAGA_SANDBOX=1 - dieser Server sendet nichts nach aussen
                        headers={"Cache-Control": "no-store"})


@app.get("/i18n/{lang}.js")
def i18n_js(lang: str, v: str = ""):
    """Woerterbuch fuer das Front-End (window.SAGA_I18N). Mit passendem ?v= unbegrenzt zwischenspeicherbar."""
    if lang not in i18n.LANGS:
        return PlainTextResponse("not found", status_code=404)
    body = "window.SAGA_I18N=" + json.dumps(i18n.js_catalog(lang), ensure_ascii=False, separators=(",", ":")) + ";\n"
    cache = "public, max-age=31536000, immutable" if v == i18n.VERSION else "no-cache"
    return Response(body, media_type="text/javascript; charset=utf-8", headers={"Cache-Control": cache, "X-Content-Type-Options": "nosniff"})


@app.get("/manifest.webmanifest")
def manifest():
    t = title()
    # 3496: Kurzname unter dem Symbol: "Saga", solange der Titel nur eine Saga-Bezeichnung ist (Standard oder
    # "Saga - Notes"); bei einem eigenen Titel (z. B. "Notizen") der Titel, auf 12 Zeichen gekuerzt
    t = t.strip()
    k = t[:12]
    if len(t) > 12 and t[12] != " " and " " in k:
        k = k[:k.rindex(" ")]                    # lieber am Wortende kuerzen
    short = "Saga" if "saga" in t.lower() else (k.rstrip() or "Saga")
    return JSONResponse({
        "name": t or "Saga", "short_name": short, "start_url": "/", "scope": "/",
        "display": "standalone", "background_color": "#0f141c", "theme_color": "#0f141c",
        "icons": [
            {"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"},
            {"src": "/static/icon-512.png", "sizes": "512x512", "type": "image/png"},
            {"src": "/static/icon.svg", "sizes": "any", "type": "image/svg+xml"},
        ],
        # 2.6 (Bugs-DB 2275 K-G): Teilen-Ziel der installierten PWA - immer POST (ein GET schriebe den geteilten Text in
        # Adresse und Zugriffs-Log). static/sw.js faengt POST /share ab; ohne Service Worker antwortet saga/ai_saga.py mit
        # 303 /saga?share_failed=1 (docs/APP-API-KI.md 14.5).
        "share_target": {"action": "/share", "method": "POST", "enctype": "multipart/form-data",
                         "params": {"title": "title", "text": "text", "url": "url"}},
    }, media_type="application/manifest+json")

# --- Bereiche (Reihenfolge wie bisher: zuerst registrierte Pfade gewinnen) ---
app.include_router(firststeps.router)
app.include_router(testclock.router)           # 2.6 (K-T 2265): sonst 404
app.include_router(web_auth.router)
app.include_router(mfa.router)              # Zweiter Faktor: /security, /api/account/security|passkeys|totp|recovery
app.include_router(app_login.router)
app.include_router(dashboard.router)
app.include_router(links.router)
app.include_router(graph.router)                 # 2.5: Graph der Seiten (wie Obsidian)
app.include_router(tasks.router)
app.include_router(tasksrc.router)             # 2.5 (Paket 7): /api/tasks/src/{row}, /api/tasks/sources, /api/tasks/digest, /api/notes/{db}/tasksource
# Foederation zuerst: faengt nur NEGATIVE Seiten-/Kommentar-IDs (Seiten anderer Instanzen, Konverter "fedid") ab, dazu
# /.well-known/saga, /fed/v1/... und /api/fed/... - alle positiven IDs laufen unveraendert zu pages/comments
app.include_router(federation.router)
app.include_router(fed_collab.router)        # 2.5 (P3-E7): POST /fed/v2/notes/{id}/collab - vor fed_pages (dort /fed/v2/notes/{id}/{rest})
app.include_router(fed_pages.router)         # Teilen vollstaendig (2.3): /fed/v2/notes/..., /fed/v2/live, /api/notes/{-id}/rows|versions|export|move
app.include_router(pages.router)
app.include_router(siteicons.router)          # automatische Kachel-Symbole: /api/services/favicon/{key}
app.include_router(page_tools.router)
app.include_router(page_blocks.router)         # 2.5 (P6-4): POST /api/notes/{nid}/blocks/move
app.include_router(csv_export.router)         # 2.5 (Paket 2): GET /api/notes/{nid}/export.csv
app.include_router(files.router)
app.include_router(databases.router)
app.include_router(immich.router)
app.include_router(bookorbit.router)                     # 2.5: BookOrbit (Leseliste, nur lesen)
app.include_router(bookorbit_pages.router)               # 2.5: BookOrbit-Markierungen als Seite (nur lesen)
app.include_router(calendars.router)
app.include_router(app_api.router)
app.include_router(widget_push.router)        # 2.6 (Bugs-DB 2188): GET/PUT /api/app/widgets (Widgets dieses Geraets)
app.include_router(page_widgets.router)       # 2.5: Widgets in Seiten - /api/notes/{nid}/widgets, .../widgets/preview
app.include_router(publish.router)          # /@name/... (oeffentlich) und /api/notes/{nid}/publish, /api/account/public-name
app.include_router(sharing.router)          # Teilen: /api/shared, /api/notes/{nid}/shares, /api/share/targets
app.include_router(comments.router)         # Kommentare: /api/notes/{nid}/comments, /api/comments/{cid}...
app.include_router(notify.router)           # Benachrichtigungen: /api/notifications, .../read, .../settings
app.include_router(live.router)             # Live-Kanal: /api/events (SSE), /api/presence
app.include_router(chat.router)             # Chat (E2E): /chats, /api/chat/..., /api/chats/...
app.include_router(chat_files.router)       # Videos im Chat (2.4): /api/chats/{cid}/uploads, /api/chat/uploads/{id}, Medien-Token
app.include_router(push.router)             # Mitteilungen: /api/push..., /sw.js
app.include_router(ai.router)               # KI-Assistent: /api/ai/status, /api/ai/ask, /api/ai/page/{nid}, /api/ai/history
app.include_router(ai_say.router)           # 2.6 K-H (2268): GET/PUT /api/ai/prefs - Anrede und Lebhaftigkeit der Person
app.include_router(ai_chat.router)          # KI im Chat (nur auf Zuruf): /api/chats/{cid}/ai
app.include_router(ai_jobs.router)          # 2.6 (K-B 2267): Auftraege der Kollegin /api/ai/jobs/...
app.include_router(ai_saga.router)          # 2.6 (K-I 2269): /saga, /api/ai/consent|prefs|thread|mydata
app.include_router(ai_today.router)         # 2.6 (K-D 2271): GET/PUT /api/ai/today, POST|DELETE /api/ai/today/quiet
app.include_router(ai_stt.router)           # 2.6 (K-F 2274): POST /api/ai/transcribe
app.include_router(avatars.router)          # Profilbilder: /api/avatar/{schluessel}, /api/account/avatar
app.include_router(clientlog.router)        # 2.5: Fehlerberichte und "Diagnose senden" (Feature clientlog1)
app.include_router(calldiag.router)         # vor calls.router: /api/calls/diag ist kein Anruf {cid}
app.include_router(pmdiag.router)           # Editor-Diagnose (T6): POST /api/diag
app.include_router(calls.router)            # Anrufe (WebRTC, Signalisierung ueber den Live-Kanal): /api/calls...
app.include_router(call_add.router)         # 2.5 (L8): POST /api/calls/{id}/add - Personen zum Gruppenanruf holen
app.include_router(horn.router)             # Gjallarhorn (2.5): Steuerkanal /api/horn/ctl, /internal/horn/conf (saga-media)
app.include_router(horn_ops.router)         # Gjallarhorn (2.5 P6): Kopplung /api/horn/whoami, /api/horn/pair
app.include_router(fed_dir.router)          # Adressbuch (2.3): /fed/v2/directory, /api/fed/people, /api/account/federation
app.include_router(fed_keys.router)         # Schluesselverzeichnis + Krypto v2 (2.3): /fed/v2/keys, /api/chat/v2/...
app.include_router(fed_chat.router)         # Chats + Anrufe ueber Servergrenzen (2.3): /fed/v2/chat..., /fed/v2/call, /api/chat/blocks
app.include_router(chat_status.router)      # Gelesen/Online (2.4): /api/chat/privacy, /api/chat/presence, /api/chats/{cid}/receipts
app.include_router(chat_x3.router)          # 2.5: PUT /api/chats/{cid}/messages/{mid}/reaction, GET /api/chats/{cid}/reactions
app.include_router(chat_grp.router)         # 2.5 (Chat-Standard B): /api/chats/{cid}/pins/{mid}, POST /api/chat/blocks, POST /api/chat/report
app.include_router(chat_unfurl.router)      # 2.5 (Chat-Alltag): GET /api/chat/unfurl
assert fed_calls.router is fed_chat.router
app.include_router(nextcloud.router)         # Nextcloud-Dateien in Seiten (2.3): /api/settings/nextcloud, /api/nextcloud/..., /api/notes/{nid}/nc
app.include_router(userbackup.router)        # Persoenliche Backups (2.3): /api/account/backup...
app.include_router(importer.router)          # Importe (2.5, Paket 2): /api/import/...
app.include_router(gallery.router)           # Vorlagengalerie (2.5): /api/gallery, /api/gallery/{id}, /api/gallery/{id}/use
app.include_router(covers.router)            # Titelbild-Galerie (2.5): /covers/<id>.jpg (oeffentlich), /api/covers, /api/account/pages
app.include_router(siegel.router)            # Saga-Siegel (2.5): /siegel/<farbe>/<motiv>.svg|.png (oeffentlich), /api/siegel
app.include_router(user_status.router)       # 2.6 (Bugs-DB 2029): /api/account/status, /api/account/status/prefs
app.include_router(contact_book.router)      # 2.6 (Bugs-DB 2027a): Adressbuch /api/contacts..., Feature contacts2
app.include_router(people.router)            # Personen (2.5, Paket 1): GET /api/notes/{nid}/people (Auswahl erwaehnbar/zuweisbar)
app.include_router(apitok.router)            # 2.5 (Paket 1 E5): /api/account/api-tokens (Sitzung, Bestaetigung)
app.include_router(api_v1.router)            # 2.5 (Paket 1 E5): oeffentliche API /api/v1/... (nur Bearer-Token sga_)
app.include_router(webhooks.router)          # 2.5 (Paket 1 E6): /api/v1/webhooks, /api/account/webhooks
app.include_router(mcp.router)               # 2.5 (Paket 1 E7): MCP-Server POST /mcp (Streamable HTTP, Bearer-Token)
app.include_router(memory.router)            # 2.6 (Bugs-DB 2581): /api/v1/memory/{core,recall,remember}, /api/account/memory
app.include_router(memory_archiv.router)     # 2675: /api/v1/memory/archiv (Ablegen, Sitzungen, Loeschen, Lesen)
app.include_router(memory_space.router)      # 3771: /gedaechtnis (3D-Ansicht), /api/memory/space
app.include_router(memory_doppel.router)     # 3916: /api/v1/memory/doppel, .../urteil, .../erledigt
app.include_router(oauth.router)             # 2.6 (Bugs-DB 2264): OAuth fuer MCP-Clients, /api/account/oauth-apps
app.include_router(raum_koppeln.router)      # 2.6 (Bugs-DB 2957): Kopplung /api/raum/v1/koppeln/*, /raum/koppeln, /api/settings/raum/koppeln
app.include_router(raum.router)              # 2.6 (Bugs-DB 2956): Raumdisplay /api/raum/v1/... (nur sgr_), /api/settings/raum...
app.include_router(raum_daten.router)        # 2.6 (Bugs-DB 2959): /api/raum/v1/{zustand,liste/...,rueckgaengig}, /api/settings/raum/{id}/freigaben
app.include_router(raum_hoeren.router)       # 2.6 (Bugs-DB 2972): /api/raum/v1/hoeren, /api/settings/raum/{id}/hoeren
app.include_router(raum_ki.router)           # 2.6 (Bugs-DB 2961): /api/raum/v1/sprache, /api/settings/raum/{id}/assistent
app.include_router(raum_einst.router)        # 2.6 (Bugs-DB 2958): /api/raum/v1/einstellungen, /api/settings/raum/{id}/sprache
app.include_router(raum_konto.router)        # 2.6 (Bugs-DB 2963): /api/settings/raum/ki[/schluessel]
app.include_router(raum_ha.router)           # 2.6 (Bugs-DB 2960): /api/settings/ha[/...], /api/settings/raum/{id}/ha
app.include_router(raum_ha_display.router)   # 2.6 (Bugs-DB 2962): /api/raum/v1/ha/aktion (Knopf einer HA-Aktion)
raum_musik.einhaengen()                      # 3051 (Schritt 2): "Spiel ..." (Schnellweg, Werkzeug spielen), Hoerspiel-Folgen
app.include_router(raum_medien.router)       # 3051: /api/raum/v1/medien/{id}/befehl|cover, /api/raum/v1/ducking
app.include_router(raum_bibliothek.router)   # 3192: /api/raum/v1/medien/{id}/bibliothek[/suche|/spielen|/bild]
app.include_router(raum_bruecke.router)      # 3128: /api/v1/raum/displays[/{id}/befehl], /api/raum/v1/medien/befehle|meldung|strom/{id}
app.include_router(echo_geraete.router)      # 3255: /api/settings/echo[/freigeben|/{id}[/koppeln|/config|/sendspin/token]]
app.include_router(echo_ton.router)          # 3257: /api/echo/v1/ton/<einmal>.wav (Antwort-Ton fuer den Controller)
app.include_router(raum_anruf.router)        # 3490: /api/raum/v1/anruf/{schluessel,bestaetigung/<bid>}, /api/settings/raum/anruf/bestaetigung/<bid>
app.include_router(raum_stimme.router)       # 3172: /api/raum/v1/stimme, /api/settings/raum/stimme, /api/settings/raum/{id}/stimme
