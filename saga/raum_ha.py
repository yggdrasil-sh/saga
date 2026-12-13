"""Raumdisplay: Home-Assistant-Anbindung im Benutzerkonto und HA-Freigaben je Display (Bugs-DB 2960, Plan "Raumdisplay
Stufe 1" Abschnitte 1.4 und 3). Stufe 1 = Modus "saga": Saga spricht mit HA, das Display nur mit Saga.

Anbindung (einmal je Konto, Tabelle user_ha, Migration 51):
  url         Basisadresse "http(s)://host[:port]" ohne Pfad - beliebiger Port (HA OS antwortet z. B. auf 80 oder 8123)
  token_enc   Fernet (eigene Ableitung FERNET_SALT + SECRET_KEY, wie Kalender und eigener KI-Schluessel); nur schreibbar:
              keine Antwort, kein Log, keine Admin-Ansicht gibt ihn zurueck. Loeschen: DELETE /api/settings/ha/token
  pinned_ips  beim Speichern bzw. "Verbindung testen" aufgeloeste und gepruefte Adressen (JSON-Liste). Jede Verbindung geht
              nur an diese Adressen (netguard, Pruefung beim Verbinden): DNS-Rebinding nach der Pruefung trifft nichts.
              Neue Adresse des Hosts -> "Verbindung testen" pinnt neu (bewusste Handlung des Besitzers).
  ha_version, ist_admin, geprueft_am   aus dem letzten Test (ist_admin: null = unbekannt)
  hinweise    {"http": ts, "admin": ts} - "verstanden" fuer die einmaligen Hinweise (unverschluesselt; Admin-Token)
Netz-Regeln (beim Speichern, beim Test und bei jeder Verbindung):
  - oeffentliche Adressen nur https
  - interne Adressen (alles ausser oeffentlich) nur mit Admin-Freigabe wie Kalender/Immich: allow_private_hosts oder der
    Host bzw. "host:port" in allowed_hosts (Admin > Allgemein > Verbindungen der Benutzer > Freigegebene interne Hosts)
  - http nur, wenn ALLE Adressen privat sind (RFC 1918, Loopback, Link-local, IPv6 ULA fc00::/7); die Oberflaeche zeigt
    dann einmal den Hinweis "unverschluesselt"
  - nie zum EchoMuse-Controller (API-Port und Sprachports, netguard.reserviert, saga/echo.py) - auch nicht mit Freigabe;
    beim Speichern/Test grund "reserviert", beim Verbinden (netguard) wie netz_gesperrt
  - Multicast/unspezifiziert nie; keine Weiterleitungen (3xx = Fehler), Groessen- und Zeitlimit, keine Proxys aus der Umgebung
HA-Pfade (fest, sonst keine): GET /api/ (Test), GET /api/config (Version), POST /api/template mit festem Inhalt "ok"
(Admin-Pruefung: HA rendert Templates nur fuer Admins - APITemplateView ist @require_admin, sonst 401), GET /api/states
(Auswahl beim Einrichten, gefiltert), GET /api/states/<entity_id>, POST /api/services/<domain>/<dienst> mit genau
{"entity_id": <entity_id>}. entity_id und Dienst streng geprueft (_ENT_RX, AKTIONEN).

Freigaben je Display bzw. Echo (raum_device.einstellungen, jsonb ||, Format fuer raum_ki.ha_freigaben / Ticket 7):
  ha_modus     "saga" (einziger Wert in Stufe 1; Modus B ist nur vorgesehen)
  ha_aktionen  [{id, name, entity_id, dienste, device_class}]  3289: EINE Freigabe je Entitaet mit der Liste erlaubter
               Dienste "<domain>.<dienst>" (domain = Domaene der Entitaet). Neu angelegt ohne dienste = Standard: alle
               Dienste der Domaene, die HA fuer die Entitaet freigibt; sensible Geraete (raum_ki.sensibel: lock,
               alarm_control_panel, cover ausser device_class awning/blind/curtain/damper/shade/shutter - also window und
               ohne Klasse) ohne Vollzugriff - dort zaehlt nur, was angehakt ist. Migration 56 hat bestehende Freigaben
               nachgezogen (Lampen alle Aktionen, Rollos ohne Aktion den Standard). Bis 3289 je Aktion ein
               Eintrag {.., dienst} - Migration 55 fasst sie je Entitaet zusammen (Name des ersten, Dienste vereinigt);
               Leser verstehen beide Formen, PUT nimmt das alte Format weiter an (zusammengefasst). device_class aus HA
               (beim Freigeben gelesen, nie vom Client), hoechstens AKTIONEN_MAX Freigaben
  (Eintrag Tor/Tuer: dazu tor_ok: true = bewusst freigeschaltet)
  ha_anzeigen  [{id, name, entity_id, device_class}]  nur lesen, hoechstens ANZEIGEN_MAX
Freigebbar sind NUR die Domaenen/Dienste in AKTIONEN (Positivliste). Fest gesperrt (beim Freigeben UND beim Ausfuehren,
egal was gespeichert ist): alles ausserhalb der Liste, ausdruecklich lock, alarm_control_panel, camera, homeassistant,
hassio, update, script, automation, button, input_button, group (koennen beliebige Dienste ausloesen bzw. alles
enthalten), Neustart-/Stopp-Dienste (nicht in der Liste), cover mit Schloss/Alarm/Oeffner im Namen. cover mit device_class
garage/gate/door - und cover OHNE device_class, dessen Name nach Tor/Tuer klingt (raum_ki.tor_art; "tor" nur als Wortende oder
eigenes Wort, nicht Motor/Monitor/Torte/Sensor) - sind "sensibel, aber anhakbar" (3289 Nachtrag): nie Standard, nur mit tor_ok am
Eintrag (setzt die Person mit dem Haken; Server prueft es beim Speichern UND bei jeder Aktion, auch Sprache/KI/Knopf/
Rueckgaengig), nie als Szenen-/Gruppenmitglied. Der ZUSTAND eines Tors (offen/zu) ist als reine Anzeige (ha_anzeigen) ab Werk
freigebbar, ohne Haken (nicht als Mitglied einer Anzeige-Gruppe). Szenen und Gruppen jeder
Art (alles mit einer Liste in attributes.entity_id, z. B. Licht-, Cover-, Schalter-Gruppen) nur, wenn jedes Mitglied selbst
freigebbar ist - rekursiv bis Tiefe 2 (Szene -> Gruppe -> Mitglied), tiefer, unbekannt oder ohne Liste = gesperrt.
Ebenso Anzeigen von Gruppen (jedes Mitglied muss als Anzeige taugen), beim Freigeben und live beim Lesen.
Zusaetzliches Sicherheitsnetz, keine Grenze: Namensfilter (_tor_name) fuer Schalter, Abdeckungen, input_boolean und bei
Anzeigen auch fuer Sensoren. Ehrliche Grenze: nicht erkennbar sind harmlos benannte Schalter am Tor, ein cover ohne
device_class ohne Tor-Namen, Schalter/Helfer, die eine HA-Automation ausloesen, und switch_as_x - die eigentliche Grenze ist ein eigener
HA-Benutzer ohne Admin-Rechte (Ticket 15).

Besitzer (Sitzung + X-Saga; Aendern nur mit raum.darf_koppeln, Loeschen immer):
  GET    /api/settings/ha                -> ansicht (ohne Token)
  PUT    /api/settings/ha {url?, token?}  -> ansicht
  POST   /api/settings/ha/test           -> {ok, fehler?, ...ansicht}
  POST   /api/settings/ha/hinweis {art: "http"|"admin"} -> ansicht
  DELETE /api/settings/ha/token          -> ansicht (Adresse bleibt)
  DELETE /api/settings/ha                -> ansicht (alles weg; Freigaben der Displays bleiben, sind aber wirkungslos)
  GET    /api/settings/ha/entitaeten     -> {entitaeten: [{entity_id, name, domain, device_class, aktionen, anzeige,
                                              standard, sensibel, tor}], gesperrt}
  GET/PUT /api/settings/raum/{id}/ha     -> {ha_modus, ha_aktionen, ha_anzeigen, eingerichtet, grenzen}
Schnittstelle fuer den Sprach-Endpunkt (Ticket 7 haengt sie ein: raum_ki.HA = raum_ha.SagaHa()): SagaHa."""
import base64
import contextlib
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import auth
from db import clean_line, connect as _db
from saga import netguard, raum, raum_ki
from saga.core import SECRET, _api_guard, _body, _json_load, t

router = APIRouter()

FERNET_SALT = "hk-ha|"
AKTIONEN_MAX = raum_ki.HA_MAX              # 20 - so viele liest der Sprach-Endpunkt
ANZEIGEN_MAX = 12
NAME_MAX = 60
URL_MAX = 300
ENT_LISTE_MAX = 3000
GROESSE = 256 * 1024                       # Antwort je Anfrage (Bytes) ...
GROESSE_STATES = 8 * 1024 * 1024           # ... und fuer /api/states (grosse Installationen)
ZEIT_VERBINDEN, ZEIT_LESEN, ZEIT_GESAMT = 5.0, 10.0, 20.0
# 3080 Punkt 2: so viel Frist muss vor dem Dienstaufruf (POST) noch bleiben - sonst wird nichts gesendet (zeit_knapp). Bei
# weniger Rest schaltete HA oft noch, die Antwort kam aber zu spaet ("antwortet nicht"), und ein zweiter Versuch schaltete
# ein toggle wieder zurueck
POST_REST_MIN = 5.0
ZEIT_MITGLIEDER = 8.0                     # Gesamtbudget der Live-Pruefung von Gruppen-/Szenen-Mitgliedern (sonst gesperrt)
SZENE_MAX = 40                             # Mitglieder einer Szene bzw. Gruppe (je Ebene)
TIEFE_MAX = 2                              # Szene -> Gruppe -> Mitglied; tiefer verschachtelt = gesperrt
MITGLIEDER_MAX = 60                        # einzeln abgefragte Mitglieder je Ausfuehrung (sonst gesperrt)
RATE_N, RATE_S = 30, 60.0                  # Aufrufe an HA aus den Einstellungen je Konto und Minute
_NO_STORE = {"Cache-Control": "no-store"}

# Positivliste: Domaene -> Dienste ohne Zusatzdaten (Saga schickt immer nur {"entity_id": ...})
_AN_AUS = ("turn_on", "turn_off", "toggle")
AKTIONEN = {
    "light": _AN_AUS, "switch": _AN_AUS, "fan": _AN_AUS, "input_boolean": _AN_AUS, "humidifier": _AN_AUS,
    "climate": ("turn_on", "turn_off"),
    "media_player": ("turn_on", "turn_off", "media_play", "media_pause", "media_play_pause", "media_stop",
                     "media_next_track", "media_previous_track", "volume_up", "volume_down"),
    "cover": ("open_cover", "close_cover", "stop_cover", "toggle"),
    "vacuum": ("start", "pause", "stop", "return_to_base"),
    "scene": ("turn_on",),
}
# nur zur Begruendung in Antworten (gesperrt ist ohnehin alles ausserhalb von AKTIONEN)
GESPERRT_DOMAENEN = frozenset({"lock", "alarm_control_panel", "camera", "homeassistant", "hassio", "update", "script",
                               "automation", "button", "input_button", "group"}) | raum_ki.GESPERRT_DOMAENEN
COVER_GESPERRT = frozenset({"garage", "gate", "door"})
# Medien (3051): Bits von MediaPlayerEntityFeature (HA, Bitmaske in attributes.supported_features) und die Befehle der
# "Jetzt laeuft"-Kachel. Nur diese Dienste, nur ohne Zusatzdaten - ausser volume_set (Ducking, Pegel von Saga berechnet).
MF_PAUSE, MF_VOLUME_SET, MF_PREVIOUS, MF_NEXT, MF_VOLUME_STEP, MF_PLAY = 1, 4, 16, 32, 1024, 16384
MEDIEN_BEFEHLE = {"abspielen": ("media_play", MF_PLAY), "pausieren": ("media_pause", MF_PAUSE),
                  "naechste": ("media_next_track", MF_NEXT), "vorherige": ("media_previous_track", MF_PREVIOUS),
                  "lauter": ("volume_up", MF_VOLUME_SET | MF_VOLUME_STEP), "leiser": ("volume_down", MF_VOLUME_SET | MF_VOLUME_STEP)}
# Musik (3051 Schritt 2): weitere Bits und die EINZIGEN Music-Assistant-Dienste, die Saga ruft: search/get_library (nur lesen)
# und play_media (abspielen, nur mit einer URI aus der Suche); dazu media_player.shuffle_set (nur "aus", vor einer Hoerspiel-Folge)
MF_PLAY_MEDIA, MF_SHUFFLE_SET, MF_ENQUEUE = 512, 32768, 2097152
# Vollwertiger Player (3128): Spulen, Zufall, Wiederholen und Lautstaerke setzen. Nur diese Dienste, Werte werden hier geprueft.
MF_SEEK, MF_REPEAT_SET = 2, 262144
MEDIEN_STELL = {"spulen": ("media_seek", MF_SEEK), "zufall": ("shuffle_set", MF_SHUFFLE_SET),
                "wiederholen": ("repeat_set", MF_REPEAT_SET), "lautstaerke": ("volume_set", MF_VOLUME_SET)}
_WIEDERHOLEN = {"aus": "off", "alle": "all", "titel": "one"}
_WIEDERHOLEN_ZURUECK = {v: k for k, v in _WIEDERHOLEN.items()}
QUEUE_MAX = 8                              # Titel in "Als Naechstes"
_kein_limit = {}                           # uid -> monotonic: bis dahin kein get_queue mit limit versuchen (HA vor 2026.12)
MA_LESEN = ("search", "get_library")
MA_ARTEN = ("artist", "album", "playlist", "track")
MA_SUCH_ARTEN = MA_ARTEN + ("radio",)       # 3417: Suche und Abspielen auch fuer Radiosender (play_media media_type radio; kein Genre-Filter in MA)
MA_ENQUEUE = ("play", "replace", "next", "replace_next", "add")
MA_ANTWORT_MAX = 1536 * 1024               # Bytes einer Antwort von search/get_library
_MA_URI = re.compile(r"[!-~]{1,400}")
_MEDIA_ID = re.compile(r"[^\x00-\x1f\x7f]{1,600}")               # 3192: id eines Bibliothekseintrags (von Saga aus einer Antwort von HA)
_MEDIA_TYP = re.compile(r"[A-Za-z0-9_./:+-]{1,60}")
BIB_ENQUEUE = ("play", "next")
_CE_RX = re.compile(r"[A-Za-z0-9_\-]{1,64}")
COVER_MAX = 1024 * 1024                    # Bytes eines Covers
COVER_PFADE = ("/api/media_player_proxy/", "/api/image_proxy/", "/api/image/serve/", "/local/", "/media/")
TEXT_MEDIEN = 120
NAMENSPRUEFUNG = frozenset({"switch", "cover", "input_boolean"})      # koennen Tor-/Tueroeffner sein
ANZEIGEN = frozenset({"sensor", "binary_sensor", "weather", "climate", "light", "switch", "fan", "input_boolean",
                      "media_player", "humidifier", "vacuum", "sun", "input_number", "cover"})
BINAER_PRIVAT = frozenset({"lock", "garage_door", "door", "opening", "tamper", "safety", "occupancy", "presence", "motion"})

# Pruefmuster nur mit fullmatch (ein "$" liesse ein abschliessendes "\n" durch)
_ENT_RX = re.compile(r"([a-z0-9_]{1,64})\.([a-z0-9_]{1,200})")
_DIENST_RX = re.compile(r"([a-z0-9_]{1,64})\.([a-z0-9_]{1,64})")
_HOST_RX = re.compile(r"[a-z0-9.-]{1,253}")
_TOKEN_RX = re.compile(r"[\x21-\x7e]{20,4000}")
_VERSION_RX = re.compile(r"[0-9A-Za-z.+_-]{1,40}")
_PRIVAT = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
                                                    "169.254.0.0/16", "::1/128", "fe80::/10", "fc00::/7"))
# Tests: diese Adressen gelten als oeffentlich (wie SAGA_FAVICON_TEST_PUBLIC) - nur Loopback wird angenommen
_TEST_OEFFENTLICH = frozenset(a.strip() for a in os.environ.get("SAGA_HA_TEST_PUBLIC", "").split(",")
                              if a.strip().startswith("127."))
if os.environ.get("SAGA_HA_TEST_PUBLIC", "").strip():
    print("raum_ha: WARNUNG - Testhaken SAGA_HA_TEST_PUBLIC ist gesetzt: "
          f"{', '.join(sorted(_TEST_OEFFENTLICH)) or 'keine gueltige Adresse (nur 127.x zaehlt)'} gilt fuer die Home-Assistant-"
          "Anbindung als oeffentlich. Nur fuer Tests - im Betrieb entfernen.", file=sys.stderr, flush=True)


class HaFehler(Exception):
    """grund: url | http_oeffentlich | intern | ziel | dns | kein_token | unlesbar | netz | zeit | weiterleitung |
    zu_gross | anmeldung | nicht_gefunden | antwort | gesperrt | nicht_freigegeben | nicht_eingerichtet |
    netz_gesperrt (Admin-Freigabe des Hosts fehlt) | netz_adresse (Name loest auf eine andere als die gepinnte Adresse auf) |
    netz_adresse_https (wie netz_adresse, aber https: "Verbindung testen" pinnt neu, kein neuer Token noetig, 3080) |
    ip_neu (http: Name loest beim Testen/Speichern anders auf als gepinnt, info = (alt, neu)) | url_geaendert |
    zeit_knapp (Dienstaufruf nicht gesendet: Frist zu knapp, 3080) | unbestaetigt (Dienstaufruf gesendet, aber keine
    Antwort - HA hat vielleicht geschaltet; nicht wiederholen, 3080).
    info "gesendet" (aus _anfrage): die Anfrage ging schon raus, erst danach kam Zeitablauf oder Abbruch."""

    def __init__(self, grund, status=None, info=None):
        super().__init__(grund)
        self.grund = grund
        self.status = status
        self.info = info
        self.text = b""


# --- Netz-Regeln -----------------------------------------------------------------------------------------------------
def _ip(s):
    try:
        a = ipaddress.ip_address(str(s).split("%")[0])
    except ValueError:
        return None
    return a.ipv4_mapped if getattr(a, "ipv4_mapped", None) else a


def klasse(ip):
    """-> "oeffentlich" | "privat" | "intern" (sonst nicht oeffentlich, z. B. CGNAT) | "nie" (Multicast, unspezifiziert)."""
    a = _ip(ip)
    if a is None or a.is_multicast or a.is_unspecified:
        return "nie"
    if str(a) in _TEST_OEFFENTLICH or netguard.is_public(a):
        return "oeffentlich"
    if any(a.version == n.version and a in n for n in _PRIVAT):
        return "privat"
    return "intern"


def _admin_hosts():
    return {h.strip().lower() for h in re.split(r"[,\s]+", auth.settings().get("allowed_hosts") or "") if h.strip()}


def admin_frei(host, port):
    """Interne Ziele: wie Kalender/Immich - alle (allow_private_hosts) oder Host bzw. host:port in allowed_hosts."""
    if auth.settings().get("allow_private_hosts"):
        return True
    hs = _admin_hosts()
    return host in hs or f"{host}:{port}" in hs


def url_zerlegen(raw):
    """-> (url, scheme, host, port) normalisiert; HaFehler("url") bei allem ausser http(s)://host[:port][/]."""
    s = (raw if isinstance(raw, str) else "").strip()
    if not s or len(s) > URL_MAX or any(ord(ch) < 33 for ch in s):
        raise HaFehler("url")
    try:
        u = urlsplit(s)
        port = u.port
    except ValueError:
        raise HaFehler("url") from None
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or not host or u.username is not None or u.password is not None or \
            u.path not in ("", "/") or u.query or u.fragment or "@" in u.netloc:
        raise HaFehler("url")
    a = _ip(host)
    if a is None and not _HOST_RX.fullmatch(host):
        raise HaFehler("url")
    if port is not None and not 0 < port < 65536:
        raise HaFehler("url")
    std = 443 if u.scheme == "https" else 80
    port = port or std
    hp = f"[{host}]" if a is not None and a.version == 6 else host
    url = f"{u.scheme}://{hp}" + ("" if port == std else f":{port}")
    return url, u.scheme, host, port


def _ziel_ok(scheme, host, port, ip):
    k = klasse(ip)
    if k == "nie":
        return "ziel"
    if netguard.reserviert(ip, port):        # EchoMuse-Controller (saga/echo.py): fuer Benutzer nie, auch nicht mit Freigabe
        return "reserviert"
    if k != "oeffentlich" and not admin_frei(host, port):
        return "intern"
    if scheme == "http" and k != "privat":
        return "http_oeffentlich"
    return None


def ziel_pruefen(url, ok=None):
    """Adresse aufloesen und pruefen -> (scheme, host, port, ips). Gibt die Adressen zurueck, die gepinnt werden.
    ok: Pruefer (scheme, host, port, ip) statt _ziel_ok (saga/echo.py: eigene Freigabe-Liste des Controllers)."""
    ok = ok or _ziel_ok
    _, scheme, host, port = url_zerlegen(url)
    if _ip(host) is not None:
        ips = [str(_ip(host))]
    else:
        try:
            infos = netguard.lookup(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError):
            raise HaFehler("dns") from None
        ips = []
        for i in infos:
            a = _ip(i[4][0])
            if a is None:
                raise HaFehler("ziel")
            if str(a) not in ips:
                ips.append(str(a))
    if not ips:
        raise HaFehler("dns")
    gruende = [ok(scheme, host, port, ip) for ip in ips]
    if "ziel" in gruende:
        raise HaFehler("ziel")
    if "reserviert" in gruende:
        raise HaFehler("reserviert")
    if "http_oeffentlich" in gruende:        # privat und oeffentlich gemischt (z. B. private IPv4 und globale IPv6)?
        raise HaFehler("http_gemischt" if any(klasse(ip) == "privat" for ip in ips) else "http_oeffentlich")
    if "intern" in gruende:
        raise HaFehler("intern")
    return scheme, host, port, ips[:8]


# --- Speicher --------------------------------------------------------------------------------------------------------
def _fernet():
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256((FERNET_SALT + SECRET).encode()).digest()))


_SPALTEN = "url, token_enc, token_am, pinned_ips, ha_version, ist_admin, geprueft_am, hinweise, ma_url"


def _zeile(uid):
    with _db() as c:
        r = c.execute(f"SELECT {_SPALTEN} FROM user_ha WHERE uid=?", (uid,)).fetchone()
    if not r:
        return None
    h = r[7] if isinstance(r[7], dict) else _json_load(r[7], {})
    return {"url": r[0] or "", "token_enc": r[1] or "", "token_am": r[2], "pinned": _json_load(r[3], []),
            "ha_version": r[4] or "", "ist_admin": r[5], "geprueft_am": r[6], "hinweise": h if isinstance(h, dict) else {},
            "ma_url": r[8] or ""}


def _token(z):
    if not z or not z["token_enc"]:
        raise HaFehler("kein_token")
    try:
        return _fernet().decrypt(z["token_enc"].encode()).decode()
    except Exception:  # noqa: BLE001 - SECRET_KEY gewechselt / beschaedigt; nie den Wert ausgeben
        raise HaFehler("unlesbar") from None


def eingerichtet(uid):
    """Adresse und lesbarer Token vorhanden (ohne Netz)."""
    z = _zeile(uid)
    if not z or not z["url"] or not z["pinned"]:
        return False
    try:
        _token(z)
    except HaFehler:
        return False
    return True


def ansicht(uid):
    z = _zeile(uid) or {"url": "", "token_enc": "", "token_am": None, "pinned": [], "ha_version": "", "ist_admin": None,
                        "geprueft_am": None, "hinweise": {}, "ma_url": ""}
    http = z["url"].startswith("http://")
    lesbar = True
    if z["token_enc"]:
        try:
            _token(z)
        except HaFehler:
            lesbar = False
    return {"url": z["url"], "ma_url": z["ma_url"], "unverschluesselt": http,
            "token": {"gesetzt": bool(z["token_enc"]), "am": z["token_am"], "unlesbar": not lesbar},
            "ha_version": z["ha_version"], "ist_admin": z["ist_admin"], "geprueft_am": z["geprueft_am"],
            "hinweise": {"http": http and not z["hinweise"].get("http"),
                         "admin": z["ist_admin"] is True and not z["hinweise"].get("admin")},
            "eingerichtet": bool(z["url"] and z["token_enc"] and lesbar and z["pinned"]),
            "darf": raum.darf_koppeln(uid)}


def endpunkt(url):
    """-> (scheme, host, port) oder None; "http://h" und "http://h:80" sind derselbe Endpunkt."""
    try:
        return url_zerlegen(url)[1:] if url else None
    except HaFehler:
        return None


def token_folgt(alt_url, neu_url):
    """Bugs-DB 2649/2960: Der gespeicherte Token geht nie an einen anderen Endpunkt (Schema, Host, Port) als den, fuer den
    er eingetragen wurde. True = gleicher Endpunkt (oder noch keine Adresse)."""
    return not alt_url or endpunkt(alt_url) == endpunkt(neu_url)


def ip_wechsel(scheme, pinned, ips):
    """Pruefung 3 (2960): bei http ist die gepinnte IP die einzige Bindung des Tokens - loest der Name jetzt anders auf
    (anderes Geraet hat den DNS-Namen uebernommen?), geht der Token nicht automatisch an die neue Adresse. -> HaFehler
    ip_neu (alt, neu); bei https schuetzt das Zertifikat (neu pinnen wie bisher)."""
    if scheme == "http" and pinned and set(map(str, pinned)) != set(map(str, ips)):
        raise HaFehler("ip_neu", info=(list(pinned), list(ips)))


def _pins_setzen(uid, url, ips):
    """Nur die gepinnten Adressen der Anbindung mit genau dieser Adresse (ein zweiter Tab kann sie inzwischen geaendert
    haben - dann nichts ueberschreiben). -> True, wenn geschrieben."""
    with _db() as c, c:
        return c.execute("UPDATE user_ha SET pinned_ips=?, geaendert=? WHERE uid=? AND url=?",
                         (json.dumps(ips or []), time.time(), uid, url)).rowcount > 0


def _speichern(uid, url=None, pinned=None, token=None):
    now = time.time()
    with _db() as c, c:
        c.execute("INSERT INTO user_ha (uid, geaendert) VALUES (?, ?) ON CONFLICT (uid) DO NOTHING", (uid, now))
        if url is not None:
            alt = c.execute("SELECT url FROM user_ha WHERE uid=? FOR UPDATE", (uid,)).fetchone()
            if not alt or alt[0] != url:     # neue Adresse: Testergebnis und Quittung "unverschluesselt" gelten nicht mehr
                c.execute("UPDATE user_ha SET url=?, ha_version='', ist_admin=NULL, geprueft_am=NULL, "
                          "hinweise = hinweise - 'http' WHERE uid=?", (url, uid))
            if token is None and alt and not token_folgt(alt[0], url):
                # Rueckhalt zu api_put (ha_token_neu): anderer Endpunkt ohne neuen Token -> alter Token verfaellt
                c.execute("UPDATE user_ha SET token_enc='', token_am=NULL, ist_admin=NULL, hinweise = hinweise - 'admin' "
                          "WHERE uid=?", (uid,))
            c.execute("UPDATE user_ha SET pinned_ips=?, geaendert=? WHERE uid=?", (json.dumps(pinned or []), now, uid))
        if token is not None:                # neuer Token: Admin-Pruefung und ihre Quittung gelten nicht mehr
            c.execute("UPDATE user_ha SET token_enc=?, token_am=?, ist_admin=NULL, hinweise = hinweise - 'admin', geaendert=? "
                      "WHERE uid=?", (_fernet().encrypt(token.encode()).decode(), now, now, uid))


def ma_url_pruefen(raw):
    """3128: Adresse des Music-Assistant-Stream-Servers -> normalisierte Adresse ("" = entfernen). Dieselben Regeln wie die
    HA-Adresse (nur http(s)://host[:port], kein Pfad/Zugang, aufloesbar, Zielklasse und Admin-Freigabe interner Adressen)."""
    if not isinstance(raw, str) or not raw.strip():
        return ""
    url = url_zerlegen(raw)[0]
    ziel_pruefen(url)
    return url


def _ma_speichern(uid, ma):
    with _db() as c, c:
        c.execute("INSERT INTO user_ha (uid, geaendert) VALUES (?, ?) ON CONFLICT (uid) DO NOTHING", (uid, time.time()))
        c.execute("UPDATE user_ha SET ma_url=?, geaendert=? WHERE uid=?", (ma, time.time(), uid))


# --- HA-Client (feste Pfade) -----------------------------------------------------------------------------------------
def _client(scheme, host, port, pinned):
    pins = {str(_ip(p)) for p in pinned if _ip(p) is not None}

    def ip_ok(ip, h, p):
        a = _ip(ip)
        return a is not None and str(a) in pins and str(h).lower().strip("[]") == host and int(p) == port and \
            _ziel_ok(scheme, host, port, str(a)) is None

    def nur_ziel(req):                       # jede Anfrage nur an Host und Port der Anbindung (auch kein anderes Schema)
        u = req.url
        if u.scheme != scheme or (u.host or "").lower() != host or (u.port or (443 if u.scheme == "https" else 80)) != port \
                or u.userinfo:
            raise httpx.UnsupportedProtocol("nicht erlaubt")

    return netguard.guarded_client(ip_ok, follow_redirects=False, trust_env=False,
                                   timeout=httpx.Timeout(ZEIT_LESEN, connect=ZEIT_VERBINDEN),
                                   event_hooks={"request": [nur_ziel]})


def _anfrage(z, methode, pfad, json_body=None, grenze=GROESSE, cl=None, ende=None):
    """Eine Anfrage an HA -> (status, bytes). Nur Pfade aus diesem Modul; Token nur im Kopf; nichts davon ins Log.
    cl: gemeinsamer Client (_client) mehrerer Anfragen; ende: spaetester Zeitpunkt (monotonic) fuer diese Anfrage."""
    tok = _token(z)
    if not z["url"] or not z["pinned"]:
        raise HaFehler("nicht_eingerichtet")
    _, scheme, host, port = url_zerlegen(z["url"])
    h = {"Authorization": "Bearer " + tok, "Accept": "application/json", "User-Agent": "Saga-Raumdisplay"}
    jetzt = time.monotonic()
    ende = min(ende, jetzt + ZEIT_GESAMT) if ende is not None else jetzt + ZEIT_GESAMT
    rest = ende - jetzt
    if rest <= 0:
        raise HaFehler("zeit")
    zeit = httpx.Timeout(min(ZEIT_LESEN, rest), connect=min(ZEIT_VERBINDEN, rest))
    try:
        with contextlib.ExitStack() as stapel:
            if cl is None:
                cl = stapel.enter_context(_client(scheme, host, port, z["pinned"]))
            with cl.stream(methode, z["url"] + pfad, headers=h, json=json_body, timeout=zeit) as r:
                if 300 <= r.status_code < 400:
                    raise HaFehler("weiterleitung", r.status_code)
                buf = bytearray()
                for teil in r.iter_bytes():
                    buf += teil
                    if len(buf) > grenze:
                        raise HaFehler("zu_gross", r.status_code)
                    if time.monotonic() > ende:
                        raise HaFehler("zeit", r.status_code, info="gesendet")
                return r.status_code, bytes(buf)
    except HaFehler:
        raise
    except netguard.Blocked:
        raise HaFehler(_netz_sperre(z, scheme, host, port)) from None
    except httpx.TimeoutException as ex:
        # 3080: Lese-/Schreib-Timeout heisst, die Anfrage war (ganz oder teilweise) schon unterwegs - nur Verbindungs- und
        # Pool-Timeout sicher nicht
        raise HaFehler("zeit", info="gesendet" if isinstance(ex, _UNTERWEGS) else None) from None
    except httpx.HTTPError as ex:
        if isinstance(ex.__cause__, netguard.Blocked) or isinstance(ex.__context__, netguard.Blocked) or "nicht freigegeben" in str(ex):
            raise HaFehler(_netz_sperre(z, scheme, host, port)) from None
        raise HaFehler("netz", info="gesendet" if isinstance(ex, _UNTERWEGS) else None) from None


# Fehler nach dem Absenden (HA kann die Anfrage bekommen haben): Lesen/Schreiben abgelaufen oder abgebrochen, Verbindung ohne
# Antwort geschlossen. Nicht darunter: ConnectTimeout/ConnectError/PoolTimeout (nichts gesendet)
_UNTERWEGS = (httpx.ReadTimeout, httpx.WriteTimeout, httpx.ReadError, httpx.WriteError, httpx.RemoteProtocolError)


def _netz_sperre(z, scheme, host, port):
    """netguard hat die Verbindung gesperrt (Pruefung 2962: nicht "gesperrt" - das heisst Sperrliste/Freigaben): gilt eine
    gepinnte Adresse nicht mehr (Admin-Freigabe entzogen bzw. nie erteilt) -> netz_gesperrt, sonst hat sich die
    Aufloesung des Namens geaendert -> netz_adresse (http: erst ein neuer Token pinnt neu) bzw. netz_adresse_https (3080
    Punkt 4.1: bei https schuetzt das Zertifikat, "Verbindung testen" pinnt neu)."""
    try:
        if any(_ziel_ok(scheme, host, port, str(p)) for p in z["pinned"]):
            return "netz_gesperrt"
    except Exception:  # noqa: BLE001 - Einstellungen nicht lesbar: im Zweifel der Hinweis auf die Freigabe
        return "netz_gesperrt"
    return "netz_adresse_https" if scheme == "https" else "netz_adresse"


def _json(z, methode, pfad, json_body=None, grenze=GROESSE, roh=False, cl=None, ende=None):
    st, b = _anfrage(z, methode, pfad, json_body, grenze, cl, ende)
    if st in (401, 403):
        raise HaFehler("anmeldung", st)
    if st == 404:
        raise HaFehler("nicht_gefunden", st)
    if st in (502, 503, 504):
        # 3417: Reverse Proxy vor HA (HA startet neu/ist aus/zu langsam) - wie Netzfehler/Zeitablauf: "antwortet nicht", nie wiederholen.
        # 504 nach einem POST: der Aufruf kann in HA schon laufen -> "gesendet" (Aktion meldet dann unbestaetigt)
        raise HaFehler("netz", st, info="gesendet" if st == 504 and methode == "POST" else None)
    if st != 200:
        ex = HaFehler("antwort", st)
        ex.text = b[:400] if isinstance(b, (bytes, bytearray)) else b""      # 3417: nur zum Erkennen bekannter Faelle, nie ausgeben/loggen
        raise ex
    if roh:
        return b
    try:
        return json.loads(b)
    except ValueError:
        raise HaFehler("antwort", st) from None


def _pfad_state(eid):
    if not isinstance(eid, str) or not _ENT_RX.fullmatch(eid):
        raise HaFehler("nicht_freigegeben")
    return "/api/states/" + eid


def _pfad_dienst(dienst):
    m = _DIENST_RX.fullmatch(dienst) if isinstance(dienst, str) else None
    if not m or m.group(2) not in AKTIONEN.get(m.group(1), ()):
        raise HaFehler("nicht_freigegeben")
    return f"/api/services/{m.group(1)}/{m.group(2)}"


def testen(uid):
    """Verbindung testen: neu aufloesen und pinnen, /api/, Version, Admin-Pruefung. -> ansicht + {ok, fehler}."""
    z = _zeile(uid)
    if not z or not z["url"]:
        raise HaFehler("nicht_eingerichtet")
    _token(z)
    scheme, _, _, ips = ziel_pruefen(z["url"])
    ip_wechsel(scheme, z["pinned"], ips)           # http: neue IP -> kein Token dorthin, erst nach neuem Token
    if not _pins_setzen(uid, z["url"], ips):       # Pruefung 3: nur Pins, nur wenn die Adresse noch dieselbe ist
        raise HaFehler("url_geaendert")
    z["pinned"] = ips
    d = _json(z, "GET", "/api/")
    if not isinstance(d, dict) or "message" not in d:
        raise HaFehler("antwort")
    cfg = _json(z, "GET", "/api/config")
    ver = cfg.get("version") if isinstance(cfg, dict) else None
    ver = ver if isinstance(ver, str) and _VERSION_RX.fullmatch(ver) else ""
    # Admin? HA rendert Templates nur fuer Admins (api.APITemplateView: @require_admin -> 401); fester Inhalt
    ist_admin = None
    try:
        _json(z, "POST", "/api/template", {"template": "ok"}, roh=True)
        ist_admin = True
    except HaFehler as ex:
        if ex.grund == "anmeldung":
            ist_admin = False
    with _db() as c, c:
        adm = {True: "TRUE", False: "FALSE"}.get(ist_admin, "NULL")   # die DB-Schicht reicht bool als Zahl weiter
        c.execute(f"UPDATE user_ha SET ha_version=?, ist_admin={adm}, geprueft_am=? WHERE uid=? AND url=?",
                  (ver, time.time(), uid, z["url"]))


def _attr(st):
    a = st.get("attributes") if isinstance(st, dict) else None
    return a if isinstance(a, dict) else {}


def _normtext(*texte):
    s = " ".join(str(x or "") for x in texte).lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return s


def _tor_name(eid, name):
    """Zusaetzliches Sicherheitsnetz (die feste Sperre sind Domaene und device_class): Name oder Kennung deutet auf Tor,
    Tuer, Schloss, Alarm oder Oeffner (raum_ki.tor_art). Nicht erkennbar: harmlos benannte Schalter am Tor, Automationen
    in HA."""
    return raum_ki.tor_art(eid, name) is not None


def tor_klasse(eid, st, name=None):
    """Ist die Entitaet nach dem aktuellen Zustand in HA ein Tor oder eine Tuer - cover mit garage/gate/door, oder cover
    OHNE device_class (Template-Cover), dessen Name nach Tor/Tuer klingt (3289 Nachtrag, ohne Schloss/Alarm/Oeffner)? Solche
    Aktionen brauchen die bewusste Freischaltung (tor_ok des Eintrags). name: zusaetzlich der Name der Freigabe."""
    if eid.split(".", 1)[0] != "cover":
        return False
    a = _attr(st)
    dc = str(a.get("device_class") or "").lower()
    if dc:
        return dc in COVER_GESPERRT
    return raum_ki.tor_art(eid, f"{a.get('friendly_name') or ''} {name or ''}") == "tor"


def _entitaet_grund(eid, st, tor_ok=False):
    """Grund, warum eine Entitaet fuer sich (ohne Mitglieder) gesperrt ist, sonst None. tor_ok (3289 Nachtrag): bewusst
    freigeschaltetes Tor/Tuer (cover mit garage/gate/door) - dann zaehlt weder die Klasse noch der Name als Sperre; nur fuer
    die Entitaet selbst, Mitglieder von Szenen/Gruppen bleiben immer gesperrt."""
    m = _ENT_RX.fullmatch(eid or "")
    if not m:
        return "format"
    dom = m.group(1)
    if dom in GESPERRT_DOMAENEN or dom not in AKTIONEN:
        return "domaene"
    a = _attr(st)
    if tor_klasse(eid, st):
        return None if tor_ok else "tor_haken"      # anhakbar, aber nicht angehakt
    if dom in NAMENSPRUEFUNG and _tor_name(eid, a.get("friendly_name")):
        return "tor"
    return None


def _ziel_grund(eid, st, mitglied, tiefe=0, tor_ok=False):
    """Entitaet samt Mitgliedern: Szenen und Gruppen jeder Art (light/cover/switch/fan/media_player-Gruppen, alles mit
    einer Liste in attributes.entity_id) werden wie eine Szene behandelt - jedes Mitglied muss selbst freigebbar sein,
    rekursiv bis TIEFE_MAX. Mitglied unbekannt, tiefer verschachtelt, Liste leer/zu lang -> gesperrt."""
    g = _entitaet_grund(eid, st, tor_ok)
    if g:
        return g
    dom = eid.split(".", 1)[0]
    ids = _attr(st).get("entity_id")
    if ids is None and dom != "scene":
        return None                              # keine Gruppe
    art = "szene" if dom == "scene" else "gruppe"
    if not isinstance(ids, list) or not ids or len(ids) > SZENE_MAX or tiefe >= TIEFE_MAX:
        return art                               # ohne Mitgliederliste (z. B. Szenen einer Integration) nicht pruefbar
    for x in ids:
        if not isinstance(x, str) or x == eid or x.split(".", 1)[0] == "scene":
            return art
        sx = mitglied(x)
        if not isinstance(sx, dict) or sx.get("entity_id") != x or _ziel_grund(x, sx, mitglied, tiefe + 1):
            return art
    return None


def aktion_grund(eid, dienst, st, mitglied, tor_ok=False):
    """Freigabe-Pruefung einer Aktion mit dem aktuellen Zustand st aus HA. mitglied(eid) -> Zustand eines Mitglieds
    (Szene, Gruppe) oder None, wenn unbekannt. -> None (freigebbar) oder Grund."""
    m, d = _ENT_RX.fullmatch(eid or ""), _DIENST_RX.fullmatch(dienst or "")
    if not m or not d:
        return "format"
    dom = m.group(1)
    if d.group(1) != dom or d.group(2) not in AKTIONEN.get(dom, ()):
        return "dienst" if dom in AKTIONEN else "domaene"
    if not isinstance(st, dict) or st.get("entity_id") != eid:
        return "unbekannt"
    g = _ziel_grund(eid, st, mitglied, 0, tor_ok)
    if g is None and raum_ki.gesperrt({"entity_id": eid, "dienst": dienst, "tor_ok": bool(tor_ok),
                                                          "name": str(_attr(st).get("friendly_name") or ""),
                                                          "device_class": str(_attr(st).get("device_class") or "")}):
        return "tor" if dom in NAMENSPRUEFUNG else "domaene"      # wie der Sprach-Endpunkt (dort zaehlt auch der Name)
    return g


def anzeige_grund(eid, st, mitglied=None, tiefe=0):
    """Freigabe-Pruefung einer Anzeige. Gruppen (Liste in attributes.entity_id) nur, wenn jedes Mitglied selbst als
    Anzeige taugt - sonst verraete der Gruppenzustand den eines Tors oder Schlosses. mitglied wie bei aktion_grund
    (None = Mitglieder unbekannt -> gesperrt), rekursiv bis TIEFE_MAX."""
    m = _ENT_RX.fullmatch(eid or "")
    if not m:
        return "format"
    dom = m.group(1)
    if dom not in ANZEIGEN or dom in GESPERRT_DOMAENEN:
        return "domaene"
    if not isinstance(st, dict) or st.get("entity_id") != eid:
        return "unbekannt"
    dc = str(_attr(st).get("device_class") or "").lower()
    if dom == "binary_sensor" and dc in BINAER_PRIVAT:
        return "privat"
    nm = _attr(st).get("friendly_name")
    if dom == "cover":
        # 3289 Nachtrag: der Zustand eines Tors/einer Tuer (offen/zu) ist als reine Anzeige ab Werk freigebbar, ohne Haken
        # (nur die Aktion braucht tor_ok); gesperrt bleibt, was nach Schloss, Alarm oder Oeffner heisst. Als Mitglied einer
        # Gruppe (tiefe > 0) bleibt ein Tor gesperrt - sonst verraete der Gruppenzustand den eines Tors.
        if tiefe and (dc in COVER_GESPERRT or _tor_name(eid, nm)):
            return "tor"
        if dc not in COVER_GESPERRT and raum_ki.tor_art(eid, nm) == "hart":
            return "tor"
    elif (dom in NAMENSPRUEFUNG or dom in ("sensor", "binary_sensor")) and _tor_name(eid, nm):
        return "tor"                             # z. B. "Alarmanlage Status", Schloss-Zustand als Sensor
    ids = _attr(st).get("entity_id")
    if ids is None:
        return None                              # keine Gruppe
    if not isinstance(ids, list) or not ids or len(ids) > SZENE_MAX or tiefe >= TIEFE_MAX or mitglied is None:
        return "gruppe"
    for x in ids:
        if not isinstance(x, str) or x == eid:
            return "gruppe"
        sx = mitglied(x)
        if not isinstance(sx, dict) or anzeige_grund(x, sx, mitglied, tiefe + 1):
            return "gruppe"
    return None


def _states(z):
    d = _json(z, "GET", "/api/states", grenze=GROESSE_STATES)
    if not isinstance(d, list):
        raise HaFehler("antwort")
    return {s["entity_id"]: s for s in d if isinstance(s, dict) and isinstance(s.get("entity_id"), str)
            and _ENT_RX.fullmatch(s["entity_id"])}


def _name(eid, st):
    n = _attr(st).get("friendly_name")
    return clean_line(n)[:80].strip() if isinstance(n, str) and n.strip() else eid


def entitaeten(uid):
    """Auswahl fuer die Einstellungen: nur freigebbare Entitaeten, je mit erlaubten Diensten bzw. "anzeige"."""
    z = _zeile(uid)
    if not z:
        raise HaFehler("nicht_eingerichtet")
    alle = _states(z)
    out, gesperrt = [], 0
    for eid in sorted(alle):
        st = alle[eid]
        dom = eid.split(".", 1)[0]
        tor = tor_klasse(eid, st)
        dienste = [f"{dom}.{s}" for s in AKTIONEN.get(dom, ()) if aktion_grund(eid, f"{dom}.{s}", st, alle.get, tor) is None]
        anz = anzeige_grund(eid, st, alle.get) is None
        if not dienste and not anz:
            gesperrt += 1
            continue
        sens = raum_ki.sensibel(eid, _attr(st).get("device_class"))
        out.append({"entity_id": eid, "name": _name(eid, st), "domain": dom,
                    "device_class": str(_attr(st).get("device_class") or "")[:40], "aktionen": dienste, "anzeige": anz,
                    "standard": [] if sens else dienste,         # 3289: Vorauswahl einer neuen Freigabe
                    "sensibel": sens, "tor": tor})   # tor: nur mit bewusster Freischaltung (3289 Nachtrag)
        if len(out) >= ENT_LISTE_MAX:
            break
    return {"entitaeten": out, "gesperrt": gesperrt}


# --- Medien (3051): Lesen, Befehle, Cover, Bereich ---------------------------------------------------------------------
def medien_funktionen(bits):
    """supported_features -> Namen der Knoepfe, die die Kachel zeigen darf (nie die Bitmaske ans Display)."""
    if not isinstance(bits, int) or isinstance(bits, bool) or bits < 0:
        return []
    out = []
    for name, (_, need) in MEDIEN_BEFEHLE.items():
        if bits & need:
            out.append(name)
    return out


def _zahl(v, lo, hi):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and lo <= v <= hi else None


def _medien_text(v, n=TEXT_MEDIEN):
    return clean_line(v)[:n].strip() if isinstance(v, str) else ""


def _stand(v):
    """position_updated_at (ISO-Text aus HA) -> Unix-Zeit oder None."""
    from datetime import datetime, timezone
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00")) if isinstance(v, str) else None
    except ValueError:
        return None
    return d.replace(tzinfo=d.tzinfo or timezone.utc).timestamp() if d else None


def cover_pfad(a):
    """entity_picture -> relativer HA-Pfad oder None. Nur Pfade auf dem eigenen HA (nie eine fremde Adresse, kein Schema,
    kein Host, keine Pfadtricks) und nur die bekannten Bild-Pfade.
    3128: HA setzt entity_picture_local nur, wenn entity_picture die (absolute, nie geholte) Adresse des Anbieters ist - so beim
    Music-Assistant-Spiegel. Dann gilt der relative Proxy-Pfad aus entity_picture_local."""
    if not isinstance(a, dict):
        return None
    return _cover_pfad(a.get("entity_picture")) or _cover_pfad(a.get("entity_picture_local"))


def _cover_pfad(p):
    if not isinstance(p, str) or not 2 <= len(p) <= 600 or not p.isascii() or not p.isprintable():
        return None
    if not p.startswith("/") or p.startswith("//") or "\\" in p or " " in p or "#" in p:
        return None
    pf = p.split("?", 1)[0]
    if ".." in pf or "%" in pf or not any(pf.startswith(x) for x in COVER_PFADE):
        return None
    return p


def bild_typ(b):
    """Bildart nach den ersten Bytes (nie nach dem Content-Type von HA): jpeg | png | webp | gif, sonst None (z. B. SVG, HTML)."""
    if b[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return None


def medien_ansicht(st):
    """Zustand einer media_player-Entitaet -> nur die Felder der Kachel (Texte bereinigt und gekuerzt, nie die Rohdaten)."""
    a = _attr(st)
    pos, dau = _zahl(a.get("media_position"), 0, 1e7), _zahl(a.get("media_duration"), 1, 1e7)
    stand = _stand(a.get("media_position_updated_at"))
    bits = a.get("supported_features")
    zustand = str(st.get("state") or "")[:30]
    d = {"zustand": zustand, "titel": _medien_text(a.get("media_title")),
         "kuenstler": _medien_text(a.get("media_artist") or a.get("media_album_artist")),
         "album": _medien_text(a.get("media_album_name")), "serie": _medien_text(a.get("media_series_title")),
         "staffel": int(a["media_season"]) if isinstance(a.get("media_season"), (int, str)) and str(a["media_season"]).isdigit() and len(str(a["media_season"])) <= 3 else None,
         "folge": int(a["media_episode"]) if isinstance(a.get("media_episode"), (int, str)) and str(a["media_episode"]).isdigit() and len(str(a["media_episode"])) <= 4 else None,
         "app": _medien_text(a.get("app_name"), 60),
         "funktionen": medien_funktionen(bits), "lautstaerke": _zahl(a.get("volume_level"), 0, 1),
         "stumm": a.get("is_volume_muted") is True, "bits": bits if isinstance(bits, int) and not isinstance(bits, bool) else 0}
    b = d["bits"]
    d["zufall"] = a["shuffle"] if isinstance(a.get("shuffle"), bool) else None
    d["wiederholen"] = _WIEDERHOLEN_ZURUECK.get(a.get("repeat"))
    # was dieser Player ueber die Kachel zusaetzlich kann (3128), nur aus supported_features; Spulen auch nur mit bekannter Position
    d["kann"] = [n for n, ok in (("zurueck", b & MF_PREVIOUS), ("weiter", b & MF_NEXT),
                                 ("spulen", b & MF_SEEK and pos is not None and dau is not None and stand is not None),
                                 ("zufall", b & MF_SHUFFLE_SET), ("wiederholen", b & MF_REPEAT_SET),
                                 ("lautstaerke", b & MF_VOLUME_SET)) if ok]
    if pos is not None and dau is not None and stand is not None:
        d.update(position=min(pos, dau), dauer=dau, stand=stand)
    pf = cover_pfad(a)
    d["cover"] = hashlib.sha256(pf.encode()).hexdigest()[:12] if pf else ""
    return d


def ist_medien(uid, eid):
    """Ist der Player bei einem Display dieses Kontos als Anzeige oder als (beliebige) Aktion freigegeben? (Abwehr in der
    Tiefe fuer SagaHa; welches Display, prueft raum_medien)"""
    if not eid.startswith("media_player."):
        return False
    with _db() as c:
        rows = c.execute("SELECT einstellungen FROM raum_device WHERE uid=? AND NOT gesperrt", (uid,)).fetchall()
    for (e,) in rows:
        e = e if isinstance(e, dict) else _json_load(e, {})
        if any(x.get("entity_id") == eid for k in ("ha_anzeigen", "ha_aktionen") for x in _liste(e, k)):
            return True
    return eigen_bekannt(uid, eid)


# --- Eigener Lautsprecher eines Displays (3128) -----------------------------------------------------------------------
# Die HA-Integration "saga" setzt an jedem media_player das Attribut saga_display = Display-ID. Saga liest (nur lesend, mit
# der vorhandenen Anbindung des Kontos) die media_player-Zustaende und gibt eine Entitaet, deren saga_display die ID eines
# Displays DIESES Kontos ist, fuer genau dieses Display frei - ohne Handgriff. Die Sperrregeln der Anzeige gelten weiter.
# Music Assistant spiegelt unseren Player als eigene Entitaet zurueck nach HA (Plattform music_assistant, Attribute mass_player_type und
# active_queue = entity_id unseres Players). Display-Player und Spiegel sind fuer Saga EIN Geraet: der Spiegel wird mit freigegeben
# (die Sperrregeln gelten auch fuer ihn) und nimmt die Befehle an (Warteschlange, Pause, Lautstaerke - MA reicht sie an unseren Player
# weiter). Erkannt wird er ueber das Attribut saga_ma_spiegel unserer Entitaet (Integration ab 0.1.1, aus den HA-Registries) oder,
# ohne das Attribut (Integration 0.1.0), ueber GENAU EINE Entitaet mit mass_player_type und active_queue gleich unserer entity_id.
# Er gilt nur ohne saga_display, mit mass_player_type und ohne Verweis auf ein anderes Display; bei zwei Kandidaten gibt es keinen.
EIGEN_S = float(os.environ.get("SAGA_RAUM_EIGEN_S") or 45.0)    # Karte so lange wiederverwenden (Testhaken, im Betrieb nicht setzen)
EIGEN_ALT_S = 600.0                        # bei Fehlern die letzte gute Karte so lange weiterverwenden
EIGEN_MAX = 3                              # Entitaeten je Display (eigene), dazu je eine Zwillings-Entitaet
_eigen, _eigen_lock = {}, threading.Lock()   # uid -> (monotonic, gut_seit, {did: [player]})


def _spiegel_von(eid, a, alle):
    """Music-Assistant-Spiegel des eigenen Players eid (Attribute a) -> entity_id oder "" (keiner oder nicht eindeutig)."""
    def tauglich(z):
        za = _attr(alle[z])
        return z != eid and z.startswith("media_player.") and "mass_player_type" in za and "saga_display" not in za
    gesagt = a.get("saga_ma_spiegel")
    if isinstance(gesagt, str) and gesagt:                  # Weg 1: die Integration nennt ihn (Registries)
        if gesagt not in alle or not tauglich(gesagt):
            return ""
        aq = _attr(alle[gesagt]).get("active_queue")        # zeigt er auf ein anderes Display: nicht unserer
        if isinstance(aq, str) and aq != eid and aq in alle and "saga_display" in _attr(alle[aq]):
            return ""
        kand = [gesagt]
    else:                                                   # Rueckfall: genau einer verweist mit active_queue auf uns
        kand = [z for z in alle if tauglich(z) and _attr(alle[z]).get("active_queue") == eid]
    if len(kand) != 1 or anzeige_grund(kand[0], alle[kand[0]], alle.get) is not None:
        return ""
    return kand[0]


def _eigene_karte(alle):
    """Zustaende (entity_id -> state) -> {display-id (Text): [{id, name, entity_id, eigen: True, zwilling: bool, spiegel}]}.
    Je eigenem Player folgt (wenn es einen gibt) sein Music-Assistant-Spiegel als Eintrag mit zwilling=True; spiegel am eigenen
    Eintrag = entity_id des Spiegels oder ""."""
    karte, eigene = {}, []
    for eid, st in alle.items():
        if not eid.startswith("media_player."):
            continue
        a = _attr(st)
        sd = a.get("saga_display")
        if isinstance(sd, bool) or not isinstance(sd, (int, str)) or not str(sd).isdigit() or len(str(sd)) > 18 or "mass_player_type" in a:
            continue
        if anzeige_grund(eid, st, alle.get) is not None:
            continue
        eigene.append((eid, st, a, str(int(sd))))
    sp = {eid: _spiegel_von(eid, a, alle) for eid, _, a, _ in eigene}
    belegt = {}
    for z in sp.values():
        belegt[z] = belegt.get(z, 0) + 1
    for eid, st, a, did in eigene:
        lst = karte.setdefault(did, [])
        n = sum(1 for x in lst if not x["zwilling"]) + 1
        if n > EIGEN_MAX:
            continue
        z = sp[eid] if sp[eid] and belegt[sp[eid]] == 1 else ""      # derselbe Spiegel bei zwei Displays: keiner von beiden
        lst.append({"id": "saga-eigen" + ("" if n == 1 else str(n)), "name": _name(eid, st), "entity_id": eid,
                    "eigen": True, "zwilling": False, "spiegel": z})
        if z:
            lst.append({"id": f"saga-eigen-ma{'' if n == 1 else n}", "name": _name(z, alle[z]), "entity_id": z,
                        "eigen": True, "zwilling": True, "spiegel": ""})
    return karte


def eigene_player(uid, did):
    """Eigene Lautsprecher des Displays did (siehe oben) -> [{id, name, entity_id, eigen, zwilling}]. Aus dem Zwischenspeicher
    (EIGEN_S), sonst ein lesender Abruf; Fehler (HA nicht erreichbar) -> die letzte gute Karte (EIGEN_ALT_S), sonst nichts."""
    now = time.monotonic()
    with _eigen_lock:
        hit = _eigen.get(uid)
    if hit is None or now - hit[0] >= EIGEN_S:
        karte = None
        try:
            z = _zeile(uid)
            if z and z["url"] and z["pinned"] and z["token_enc"]:
                d = _json(z, "GET", "/api/states", grenze=GROESSE_STATES, ende=now + 6.0)
                if isinstance(d, list):
                    karte = _eigene_karte({s["entity_id"]: s for s in d if isinstance(s, dict) and isinstance(s.get("entity_id"), str)
                                           and _ENT_RX.fullmatch(s["entity_id"])})
                    with _db() as c:                  # nur Displays DIESES Kontos (eine fremde Kennung in HA gibt nichts frei)
                        eigene = {str(r[0]) for r in c.execute("SELECT id FROM raum_device WHERE uid=? AND NOT gesperrt", (uid,)).fetchall()}
                    karte = {k: v for k, v in karte.items() if k in eigene}
        except HaFehler:
            karte = None
        except Exception as ex:  # noqa: BLE001 - Lesen darf nie die Anfrage kippen
            print(f"raum_ha: {uid} eigene Player: {type(ex).__name__}", flush=True)
            karte = None
        with _eigen_lock:
            alt = _eigen.get(uid)
            if karte is None:
                gut = alt[1] if alt else 0.0
                karte = alt[2] if alt and now - gut < EIGEN_ALT_S else {}
            else:
                gut = now
            _eigen[uid] = hit = (now, gut, karte)
            if len(_eigen) > 500:
                for k in sorted(_eigen, key=lambda k: _eigen[k][0])[:250]:
                    _eigen.pop(k, None)
    return [dict(x) for x in hit[2].get(str(did), ())]


def eigen_bekannt(uid, eid):
    """Steht eid in der (gemerkten) Karte der eigenen Lautsprecher dieses Kontos? Nur der Zwischenspeicher, kein Netz."""
    with _eigen_lock:
        hit = _eigen.get(uid)
    return bool(hit and time.monotonic() - hit[1] < EIGEN_ALT_S + EIGEN_S and any(x["entity_id"] == eid for l in hit[2].values() for x in l))


def eigen_vergessen(uid=None):
    with _eigen_lock:
        _eigen.pop(uid, None) if uid is not None else _eigen.clear()


raum_ki.EIGENE = eigene_player


# --- Rate-Limit fuer Einstellungs-Aufrufe an HA ----------------------------------------------------------------------
_rate, _rate_lock = {}, threading.Lock()


def _bremse(uid):
    now = time.monotonic()
    with _rate_lock:
        q = [x for x in _rate.get(uid, []) if now - x < RATE_S]
        if len(q) >= RATE_N:
            _rate[uid] = q
            return False
        q.append(now)
        _rate[uid] = q
        if len(_rate) > 5000:
            for k in [k for k, v in list(_rate.items()) if not v or now - v[-1] > RATE_S][:2500]:
                _rate.pop(k, None)
        return True


# --- Freigaben je Display --------------------------------------------------------------------------------------------
def _einst(uid, did):
    with _db() as c:
        r = c.execute("SELECT einstellungen FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    if not r:
        return None
    return r[0] if isinstance(r[0], dict) else (_json_load(r[0], {}) or {})


def _liste(e, k):
    v = e.get(k) if isinstance(e, dict) else None
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def zusammenfassen(liste):
    """3289 (wie Migration 55): gespeicherte Aktionen -> eine Freigabe je Entitaet [{id, name, entity_id, dienste,
    device_class}]. Eintraege derselben Entitaet werden eins: id, Name und device_class des ersten, Dienste vereinigt in
    der Reihenfolge des Auftretens (nie mehr als vorher). -> (liste, uneinheitlich) mit uneinheitlich = Anzahl der
    Entitaeten, deren Eintraege verschiedene Namen hatten (nur der erste bleibt)."""
    out, je, namen = [], {}, {}
    for x in liste:
        if not isinstance(x, dict):
            continue
        eid = str(x.get("entity_id") or "")
        if eid not in je:
            je[eid] = {"id": str(x.get("id") or "")[:40], "name": str(x.get("name") or "")[:NAME_MAX], "entity_id": eid,
                       "dienste": [], "device_class": str(x.get("device_class") or "")[:40]}
            out.append(je[eid])
        if x.get("tor_ok") is True:
            je[eid]["tor_ok"] = True
        namen.setdefault(eid, set()).add(_norm(str(x.get("name") or "")))
        for d in raum_ki.ha_dienste(x):
            if d not in je[eid]["dienste"]:
                je[eid]["dienste"].append(d)
    return out, sum(1 for v in namen.values() if len(v) > 1)


def freigaben_ansicht(uid, did, e):
    akt, _ = zusammenfassen(_liste(e, "ha_aktionen"))
    anz = [{"id": str(x.get("id") or "")[:40], "name": str(x.get("name") or "")[:NAME_MAX],
            "entity_id": str(x.get("entity_id") or ""), "device_class": str(x.get("device_class") or "")[:40]}
           for x in _liste(e, "ha_anzeigen")]
    return {"ha_modus": "saga", "ha_aktionen": akt, "ha_anzeigen": anz, "eingerichtet": eingerichtet(uid),
            "grenzen": {"aktionen": AKTIONEN_MAX, "anzeigen": ANZEIGEN_MAX, "name": NAME_MAX}}


def _norm(s):
    return re.sub(r"\s+", " ", s).strip().lower()


def _eingabe(v, maxn, mit_dienst):
    """Eingabeliste pruefen -> [{id, name, entity_id[, dienste]}] (ohne HA). ValueError bei allem Unerwarteten.
    Aktionen (3289): je Entitaet ein Eintrag mit "dienste" (Liste; fehlt sie = Standard der Domaene, dienste None).
    Das alte Format (je Aktion ein Eintrag mit "dienst", aeltere Clients) wird wie Migration 55 je Entitaet zusammengefasst
    (Name des ersten). Zweimal dieselbe Entitaet im neuen Format, beide Felder oder doppelte Namen -> ValueError."""
    if not isinstance(v, list) or len(v) > (maxn * raum_ki.HA_DIENSTE_MAX if mit_dienst else maxn):
        raise ValueError("liste")
    out, namen, je = [], set(), {}
    for x in v:
        if not isinstance(x, dict) or not set(x) <= {"id", "name", "entity_id", "device_class"} | \
                ({"dienst", "dienste", "tor_ok"} if mit_dienst else set()) or ("dienst" in x and "dienste" in x):
            raise ValueError("eintrag")
        name = re.sub(r"\s+", " ", clean_line(x.get("name") if isinstance(x.get("name"), str) else "")).strip()
        eid = x.get("entity_id")
        if not name or len(name) > NAME_MAX or not isinstance(eid, str) or not _ENT_RX.fullmatch(eid):
            raise ValueError("eintrag")
        dienste = None
        if mit_dienst and "dienst" in x:
            dienste = [x["dienst"]]
        elif mit_dienst and "dienste" in x:
            dienste = x["dienste"]
            if not isinstance(dienste, list) or len(dienste) > raum_ki.HA_DIENSTE_MAX:
                raise ValueError("eintrag")
        if dienste is not None and any(not isinstance(d, str) or not _DIENST_RX.fullmatch(d) for d in dienste):
            raise ValueError("eintrag")
        if "tor_ok" in x and not isinstance(x["tor_ok"], bool):
            raise ValueError("eintrag")
        xid = x.get("id") if isinstance(x.get("id"), str) and re.fullmatch(r"[a-z0-9]{1,40}", x.get("id")) else ""
        if mit_dienst and eid in je:
            vorher = je[eid]
            if "dienst" not in x or not vorher["alt"]:
                raise ValueError("eintrag")             # neues Format: eine Freigabe je Entitaet
            vorher["dienste"] += [d for d in dienste if d not in vorher["dienste"]]
            continue
        if _norm(name) in namen:
            raise ValueError("eintrag")
        namen.add(_norm(name))
        y = {"id": xid, "name": name, "entity_id": eid}
        if mit_dienst:
            y["dienste"] = list(dict.fromkeys(dienste)) if dienste is not None else None
            if x.get("tor_ok") is True:
                y["tor_ok"] = True                      # Wunsch der Person; gilt erst nach der Pruefung in freigaben_pruefen
            je[eid] = dict(y, alt="dienst" in x)
            y = je[eid]
        out.append(y)
    if len(out) > maxn:
        raise ValueError("liste")
    return [{k: w for k, w in y.items() if k != "alt"} for y in out]


def standard_dienste(eid, st, mitglied, tor_ok=False):
    """3289: Standard einer neuen Freigabe -> (dienste, grund). Alle Aktionen der Domaene, die HA fuer diese Entitaet
    freigibt; sensible Geraete (raum_ki.sensibel: Schloss, Alarm, cover ohne normale device_class) bekommen keinen
    Vollzugriff: []. Ist gar keine Aktion freigebbar, ist die Entitaet gesperrt: ([], Grund der ersten Aktion)."""
    dom = eid.split(".", 1)[0]
    ok, grund = [], None
    for svc in AKTIONEN.get(dom, ()) or ("turn_on",):
        g = aktion_grund(eid, f"{dom}.{svc}", st, mitglied, tor_ok)
        if g is None:
            ok.append(f"{dom}.{svc}")
        grund = grund or g
    if not ok:
        return [], grund or "domaene"
    return ([] if raum_ki.sensibel(eid, _attr(st).get("device_class")) else ok), None


def freigaben_pruefen(uid, alt, b):
    """Eingabe pruefen und gegen den aktuellen Stand in HA pruefen -> Teil fuer jsonb ||. Neue Eintraege und neue Aktionen
    brauchen eine erreichbare Anbindung; schon (gleich) freigegebene bleiben auch ohne (beim Ausfuehren wird ohnehin neu
    geprueft), Aktionen abwaehlen geht immer. HaFehler bzw. ValueError("liste"|"eintrag"|"gesperrt:<grund>:<entity_id>").
    3289: ha_aktionen = [{id, name, entity_id, dienste, device_class}], eine Freigabe je Entitaet; ohne dienste der Standard
    (standard_dienste). Eine Freigabe ohne Aktion (sensible Domaene, nichts angehakt) wird gespeichert, wirkt aber nicht."""
    teil = {"ha_modus": "saga"}
    alle = None                                  # None = noch nicht geladen, False = HA nicht erreichbar
    fehler = None

    def laden():
        nonlocal alle, fehler
        if alle is None:
            try:
                z = _zeile(uid)
                if not z:
                    raise HaFehler("nicht_eingerichtet")
                alle = _states(z)
            except HaFehler as ex:
                alle, fehler = False, ex
        return alle

    for k, maxn, mit_dienst in (("ha_aktionen", AKTIONEN_MAX, True), ("ha_anzeigen", ANZEIGEN_MAX, False)):
        if k not in b:
            continue
        if mit_dienst:
            bekannt = {x["entity_id"]: x for x in zusammenfassen(_liste(alt, k))[0]}
        else:
            bekannt = {x.get("entity_id"): x for x in _liste(alt, k)}
        out = []
        for x in _eingabe(b[k], maxn, mit_dienst):
            vorher = bekannt.get(x["entity_id"])
            if laden() is False:
                # ohne Verbindung: nur, was schon (genau so) freigegeben war - weniger Aktionen gehen, neue nicht
                if vorher is None or (mit_dienst and x["dienste"] is not None and not set(x["dienste"]) <= set(vorher["dienste"])):
                    raise fehler
                if mit_dienst and x["dienste"] is None:
                    x["dienste"] = list(vorher["dienste"])
                if mit_dienst:
                    x.pop("tor_ok", None)                  # ohne HA nie neu freischalten: nur behalten, was schon so war
                    if vorher.get("tor_ok") is True and x["dienste"]:
                        x["tor_ok"] = True
                dc = str(vorher.get("device_class") or "")[:40]
            else:
                st = alle.get(x["entity_id"])
                if mit_dienst:
                    std, g = standard_dienste(x["entity_id"], st, alle.get, True)    # Auflistung: Tore sind anhakbar
                    if g:
                        raise ValueError(f"gesperrt:{g}:{x['entity_id']}")
                    if x["dienste"] is None:
                        # Standard nur fuer NEUE Freigaben; eine bestehende ohne dienste (z. B. offener Tab mit dem alten
                        # Skript, das dienst weglaesst) behaelt ihre Aktionen - nie mehr Rechte, keine weg (wie ohne HA)
                        x["dienste"] = list(vorher["dienste"]) if vorher else std
                    # 3289 Nachtrag: Tor/Tuer (cover garage/gate/door nach dem Stand in HA) nur mit bewusster Freischaltung:
                    # die Person hat im Request tor_ok gesetzt (Haken im Dialog), oder die Aktionen waren schon so
                    # freigeschaltet (alter Tab, Teilspeichern: nie mehr Rechte als vorher). Ohne Aktion ist nichts zu sperren.
                    tor = tor_klasse(x["entity_id"], st, x["name"])
                    frei = bool(x["dienste"]) and tor and (x.get("tor_ok") is True or (
                        vorher is not None and vorher.get("tor_ok") is True and set(x["dienste"]) <= set(vorher["dienste"])))
                    if tor and x["dienste"] and not frei:
                        raise ValueError(f"gesperrt:tor_haken:{x['entity_id']}")
                    if frei:
                        x["tor_ok"] = True
                    else:
                        x.pop("tor_ok", None)
                    for d in x["dienste"]:
                        g = aktion_grund(x["entity_id"], d, st, alle.get, frei)
                        if g:
                            raise ValueError(f"gesperrt:{g}:{x['entity_id']}")
                else:
                    g = anzeige_grund(x["entity_id"], st, alle.get)
                    if g:
                        raise ValueError(f"gesperrt:{g}:{x['entity_id']}")
                dc = str(_attr(st).get("device_class") or "")[:40]
            if mit_dienst and any(raum_ki.gesperrt({"name": x["name"], "entity_id": x["entity_id"], "dienst": d, "device_class": dc,
                                                "tor_ok": x.get("tor_ok") is True}) for d in x["dienste"]):
                raise ValueError(f"gesperrt:domaene:{x['entity_id']}")     # wie der Sprach-Endpunkt (Name mitgeprueft)
            xid = x["id"] or (str(vorher.get("id") or "") if vorher else "") or secrets.token_hex(4)
            out.append(dict(x, id=xid[:40], device_class=dc))
        if len({y["id"] for y in out}) != len(out):
            raise ValueError("eintrag")
        teil[k] = out
    return teil


def ist_freigegeben(uid, eid, dienst):
    """Steht genau diese Aktion bei einem Display dieses Kontos in den Freigaben (Abwehr in der Tiefe fuer SagaHa)?"""
    with _db() as c:
        rows = c.execute("SELECT einstellungen FROM raum_device WHERE uid=? AND NOT gesperrt", (uid,)).fetchall()
    for (e,) in rows:
        e = e if isinstance(e, dict) else _json_load(e, {})
        if any(x.get("entity_id") == eid and dienst in raum_ki.ha_dienste(x) for x in _liste(e, "ha_aktionen")):
            return True
    return False


def ist_tor_frei(uid, eid, dienst):
    """3289 Nachtrag: Ist diese Aktion an einem Tor/einer Tuer bei einem Display dieses Kontos bewusst freigeschaltet
    (tor_ok am Eintrag)? Ohne dieses Flag schaltet SagaHa ein Tor nie, auch wenn die Aktion sonst freigegeben ist (z. B.
    Standard aus einer Zeit, in der HA die Klasse noch anders meldete)."""
    with _db() as c:
        rows = c.execute("SELECT einstellungen FROM raum_device WHERE uid=? AND NOT gesperrt", (uid,)).fetchall()
    for (e,) in rows:
        e = e if isinstance(e, dict) else _json_load(e, {})
        if any(x.get("entity_id") == eid and x.get("tor_ok") is True and dienst in raum_ki.ha_dienste(x)
               for x in _liste(e, "ha_aktionen")):
            return True
    return False


def ist_anzeige(uid, eid):
    with _db() as c:
        rows = c.execute("SELECT einstellungen FROM raum_device WHERE uid=? AND NOT gesperrt", (uid,)).fetchall()
    for (e,) in rows:
        e = e if isinstance(e, dict) else _json_load(e, {})
        if any(x.get("entity_id") == eid for x in _liste(e, "ha_anzeigen")):
            return True
    return False


class _Live:
    """Ein Ausfuehren/Lesen: EIN Client (gepinnt) fuer Zustand, Mitglieder und Dienst. mitglied(eid) liefert den
    aktuellen Zustand eines Gruppen-/Szenen-Mitglieds (zwischengespeichert); nach MITGLIEDER_MAX Abfragen, nach
    ZEIT_MITGLIEDER Sekunden fuer alle Mitglieder zusammen oder bei Fehlern None (= im Zweifel gesperrt), Grund in .grund."""

    def __init__(self, z, frist=None, uid=None):
        self.z, self.cache, self.ende, self.grund, self.cl, self.frist = z, {}, None, "", None, frist
        self.uid = uid

    def __enter__(self):
        if self.z.get("url") and self.z.get("pinned"):      # sonst meldet _anfrage "nicht_eingerichtet"
            self.cl = _client(*url_zerlegen(self.z["url"])[1:], self.z["pinned"])
        return self

    def __exit__(self, *_):
        if self.cl is not None:
            self.cl.close()

    def json(self, methode, pfad, json_body=None, roh=False):
        return _json(self.z, methode, pfad, json_body, roh=roh, cl=self.cl, ende=self.frist)

    def mitglied(self, x):
        if x in self.cache:
            return self.cache[x]
        if len(self.cache) >= MITGLIEDER_MAX:
            self.grund = self.grund or "zu_viele"
            return None
        if self.ende is None:
            self.ende = time.monotonic() + ZEIT_MITGLIEDER
            if self.frist is not None:
                self.ende = min(self.ende, self.frist)
        try:
            self.cache[x] = _json(self.z, "GET", _pfad_state(x), cl=self.cl, ende=self.ende)
        except HaFehler as ex:
            self.cache[x] = None
            self.grund = self.grund or ex.grund
        return self.cache[x]


# --- Schnittstelle fuer den Sprach-Endpunkt (Ticket 7: raum_ki.HA = SagaHa()) ----------------------------------------
_GRUND_LIVE = ("zeit", "netz_gesperrt", "netz_adresse", "netz_adresse_https")      # Mitglied nicht lesbar: diese Gruende statt "gesperrt" melden
def _ausfall(st, cache):
    """3381: Wie viele Ziele einer Aktion reagieren nicht? -> (gesamt, nicht_verfuegbar). Ziele = die Entitaet selbst bzw. bei
    Szene/Gruppe alle Blaetter (rekursiv, aus dem Mitglieder-Zwischenspeicher der Pruefung); eine Gruppe mit Zustand unavailable
    zaehlt als ein Blatt. HA ueberspringt unavailable-Ziele beim Dienstaufruf still und antwortet trotzdem 200 (helpers/service.py,
    Schleife "if not entity.available: continue"; Szene: reproduce_state je Mitglied ebenso). "unknown" ist verfuegbar und zaehlt nicht."""
    if str(st.get("state") or "") == "unavailable":
        return 1, 1
    ids = _attr(st).get("entity_id")
    if not isinstance(ids, list):
        return 1, 0
    gesamt = zu = 0
    stapel, gesehen = list(ids), set()
    while stapel:
        x = stapel.pop()
        if not isinstance(x, str) or x in gesehen:
            continue
        gesehen.add(x)
        m = cache.get(x)
        if not isinstance(m, dict):
            continue
        sub = _attr(m).get("entity_id")
        if isinstance(sub, list) and str(m.get("state") or "") != "unavailable":
            stapel.extend(sub)
            continue
        gesamt += 1
        zu += str(m.get("state") or "") == "unavailable"
    return gesamt, zu


class SagaHa(raum_ki.HaBackend):
    """Stufe 1: Saga ruft HA mit dem Token des Besitzers. Prueft JEDE Aktion erneut gegen Positivliste, Sperren, die
    Freigaben des Kontos und den aktuellen Zustand in HA (device_class, Szenen-Mitglieder) - egal was gespeichert ist.
    Synchron (Threadpool). Gibt nie den Token oder Rohantworten von HA zurueck."""

    def eingerichtet(self, uid):
        return eingerichtet(uid)

    @staticmethod
    def _tor_ok(uid, eintrag, eid, dienst, st):
        """Bewusste Freischaltung eines Tors/einer Tuer (nach dem aktuellen Stand in HA): der Eintrag des aufrufenden
        Displays UND die gespeicherte Freigabe des Kontos muessen tor_ok tragen. Kein Tor: ohne Belang (False)."""
        return tor_klasse(eid, st, eintrag.get("name")) and eintrag.get("tor_ok") is True and ist_tor_frei(uid, eid, dienst)

    def aktion(self, uid, eintrag, ende=None):
        """eintrag = {name, entity_id, dienst, ...} aus raum_ki.ha_freigaben -> {"ok": bool, "grund"?}; ende: Frist
        (time.monotonic) fuer alle Anfragen zusammen (Sprach-Endpunkt, Pruefung 2962)"""
        try:
            eid, dienst = str(eintrag.get("entity_id") or ""), str(eintrag.get("dienst") or "")
            if raum_ki.gesperrt(eintrag) or not ist_freigegeben(uid, eid, dienst):
                return {"ok": False, "grund": "nicht_freigegeben"}
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            pfad = _pfad_dienst(dienst)
            with _Live(z, ende) as live:
                st = live.json("GET", _pfad_state(eid))
                g = aktion_grund(eid, dienst, st, live.mitglied, self._tor_ok(uid, eintrag, eid, dienst, st))
                if g:
                    print(f"raum_ha: {uid} Aktion gesperrt ({g}" + (f", Mitglieder: {live.grund}" if live.grund else "") + ")", flush=True)
                    return {"ok": False, "grund": live.grund if live.grund in _GRUND_LIVE else "gesperrt"}
                gesamt, zu = _ausfall(st, live.cache)
                if gesamt and zu >= gesamt:
                    # 3381: alle Ziele nicht verfuegbar: HA wuerde still ueberspringen und 200 melden - gar nicht erst senden
                    print(f"raum_ha: {uid} Aktion nicht_verfuegbar (nicht gesendet)", flush=True)
                    return {"ok": False, "grund": "nicht_verfuegbar"}
                if ende is not None and ende - time.monotonic() < POST_REST_MIN:
                    # 3080 Punkt 2: nicht mehr senden - sonst schaltet HA womoeglich, und die Antwort kommt zu spaet
                    print(f"raum_ha: {uid} Aktion zeit_knapp (nicht gesendet)", flush=True)
                    return {"ok": False, "grund": "zeit_knapp"}
                try:
                    live.json("POST", pfad, {"entity_id": eid}, roh=True)
                except HaFehler as ex:
                    if ex.info == "gesendet":       # 3080: unterwegs abgelaufen/abgebrochen - HA hat vielleicht geschaltet
                        raise HaFehler("unbestaetigt", ex.status) from None
                    raise
            return {"ok": True, **({"teilweise": zu} if zu else {})}      # 3381: einzelne Mitglieder von HA uebersprungen
        except HaFehler as ex:
            print(f"raum_ha: {uid} Aktion {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def zustand_aktion(self, uid, eintrag, ende=None):
        """Nur lesend: roher Zustand der Entitaet einer FREIGEGEBENEN AKTION (eintrag wie bei aktion) -> {ok, zustand}.
        Gleiche Pruefungen wie aktion (Freigabe genau dieser Entitaet+Dienst, aktion_grund mit Live-Zustand: keine
        Tore/Schloesser/gesperrten Domaenen), aber kein Dienstaufruf; nur der Zustand wird zurueckgegeben, keine Attribute."""
        try:
            eid, dienst = str(eintrag.get("entity_id") or ""), str(eintrag.get("dienst") or "")
            if raum_ki.gesperrt(eintrag) or not ist_freigegeben(uid, eid, dienst):
                return {"ok": False, "grund": "nicht_freigegeben"}
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            with _Live(z, ende) as live:
                st = live.json("GET", _pfad_state(eid))
                g = aktion_grund(eid, dienst, st, live.mitglied, self._tor_ok(uid, eintrag, eid, dienst, st))
            if g:
                return {"ok": False, "grund": live.grund if live.grund in _GRUND_LIVE else "gesperrt"}
            return {"ok": True, "zustand": str(st.get("state") or "")[:60]}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Aktionszustand {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def zustaende_aktion(self, uid, eintraege, ende=None):
        """3368: Nur lesend, wie zustand_aktion, aber fuer mehrere freigegebene Aktionen in einem Aufruf (ein Client, eine Frist)
        -> {"ok": True, "zustaende": {entity_id: {"zustand"} | {"grund"}}}. Je Entitaet (raum_ki.GRUND_EINZELN): nicht_gefunden (HA
        kennt sie nicht), nicht_freigegeben, gesperrt. Kann HA gar nicht gelesen werden (netz, zeit, anmeldung, ...): {"ok": False,
        "grund"} - nie als "nicht verfuegbar" verdreht."""
        try:
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            out = {}
            with _Live(z, ende) as live:
                for eintrag in list(eintraege)[:MITGLIEDER_MAX]:
                    eid, dienst = str(eintrag.get("entity_id") or ""), str(eintrag.get("dienst") or "")
                    if raum_ki.gesperrt(eintrag) or not ist_freigegeben(uid, eid, dienst):
                        out[eid] = {"grund": "nicht_freigegeben"}
                        continue
                    try:
                        st = live.json("GET", _pfad_state(eid))
                    except HaFehler as ex:
                        if ex.grund not in ("nicht_gefunden", "nicht_freigegeben"):
                            raise
                        out[eid] = {"grund": ex.grund}
                        continue
                    live.grund = ""                 # Grund der Mitglieder-Pruefung je Entitaet
                    g = aktion_grund(eid, dienst, st, live.mitglied, self._tor_ok(uid, eintrag, eid, dienst, st))
                    if g and live.grund in _GRUND_LIVE:
                        raise HaFehler(live.grund)  # Mitglied nicht lesbar (Zeit, Netz): HA insgesamt nicht lesbar
                    out[eid] = {"grund": "gesperrt"} if g else {"zustand": str(st.get("state") or "")[:60]}
            return {"ok": True, "zustaende": out}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Aktionszustaende {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def anzeige(self, uid, eintrag, ende=None):
        """eintrag = {name, entity_id} aus einstellungen.ha_anzeigen -> {ok, name, zustand, einheit, werte}"""
        try:
            eid = str(eintrag.get("entity_id") or "")
            if not ist_anzeige(uid, eid):
                return {"ok": False, "grund": "nicht_freigegeben"}
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            with _Live(z, ende) as live:
                st = live.json("GET", _pfad_state(eid))
                g = anzeige_grund(eid, st, live.mitglied)
            if g:
                print(f"raum_ha: {uid} Anzeige gesperrt ({g}" + (f", Mitglieder: {live.grund}" if live.grund else "") + ")", flush=True)
                return {"ok": False, "grund": live.grund if live.grund in _GRUND_LIVE else "gesperrt"}
            a = _attr(st)
            werte = {k: a[k] for k in ("temperature", "current_temperature", "humidity", "temperature_unit", "hvac_action",
                                       "brightness", "media_title") if isinstance(a.get(k), (int, float, str)) and not isinstance(a.get(k), bool)}
            werte = {k: (v[:80] if isinstance(v, str) else v) for k, v in werte.items()}
            return {"ok": True, "name": str(eintrag.get("name") or _name(eid, st))[:NAME_MAX],
                    "zustand": str(st.get("state") or "")[:60], "einheit": str(a.get("unit_of_measurement") or "")[:20],
                    "device_class": str(a.get("device_class") or "")[:40], "werte": werte}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Anzeige {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    # --- Medien (3051) ------------------------------------------------------------------------------------------------
    def _medien_lesen(self, live, eid, wiederher=False):
        """Zustand eines freigegebenen Players (frisch aus HA). wiederher: nur beim Zurueckstellen einer von Saga gesetzten
        Lautstaerke (Ducking) - der Player muss dann nicht mehr freigegeben sein (Display entkoppelt), bleibt aber ein media_player."""
        if not eid.startswith("media_player.") or not (wiederher or ist_medien(live.uid, eid)):
            raise HaFehler("nicht_freigegeben")
        st = live.json("GET", _pfad_state(eid))
        g = None if wiederher else anzeige_grund(eid, st, live.mitglied)
        if g:
            raise HaFehler(live.grund if live.grund in _GRUND_LIVE else "gesperrt")
        return st

    def medien(self, uid, eintrag, ende=None, wiederher=False):
        """Nur lesend: Zustand eines freigegebenen media_player -> {ok, ...medien_ansicht} (ohne entity_id, Token, Adresse)."""
        try:
            eid = str(eintrag.get("entity_id") or "")
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            with _Live(z, ende, uid) as live:
                st = self._medien_lesen(live, eid, wiederher)
            return dict(medien_ansicht(st), ok=True)
        except HaFehler as ex:
            print(f"raum_ha: {uid} Medien {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def medien_befehl(self, uid, eintrag, befehl, ende=None, pegel=None, wiederher=False, wert=None):
        """Ein Befehl der Kachel (MEDIEN_BEFEHLE, MEDIEN_STELL mit wert) oder - nur fuers Ducking - volume_set mit pegel (0..1) an einen
        freigegebenen media_player; nur, wenn supported_features ihn erlaubt. -> {ok, grund?}"""
        try:
            eid = str(eintrag.get("entity_id") or "")
            if befehl in MEDIEN_STELL:                   # 3128: Spulen, Zufall, Wiederholen, Lautstaerke (Wert wird hier geprueft)
                dienst, need = MEDIEN_STELL[befehl]
                if befehl == "spulen" and _zahl(wert, 0, 1e7) is not None:
                    body = {"entity_id": eid, "seek_position": round(float(wert), 1)}
                elif befehl == "zufall" and isinstance(wert, bool):
                    body = {"entity_id": eid, "shuffle": wert}
                elif befehl == "wiederholen" and wert in _WIEDERHOLEN:
                    body = {"entity_id": eid, "repeat": _WIEDERHOLEN[wert]}
                elif befehl == "lautstaerke" and _zahl(wert, 0, 1) is not None:
                    body = {"entity_id": eid, "volume_level": round(float(wert), 2)}
                else:
                    return {"ok": False, "grund": "nicht_freigegeben"}
            elif befehl == "pegel":
                dienst, need, body = "volume_set", MF_VOLUME_SET, {"entity_id": eid, "volume_level": round(float(pegel), 2)}
                if _zahl(pegel, 0, 1) is None:
                    return {"ok": False, "grund": "nicht_freigegeben"}
            elif befehl in MEDIEN_BEFEHLE:
                dienst, need = MEDIEN_BEFEHLE[befehl]
                body = {"entity_id": eid}
            else:
                return {"ok": False, "grund": "nicht_freigegeben"}
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            with _Live(z, ende, uid) as live:
                st = self._medien_lesen(live, eid, wiederher)
                if str(st.get("state") or "") in ("unavailable", "unknown"):
                    return {"ok": False, "grund": "nicht_verfuegbar"}
                ans = medien_ansicht(st)
                if not ans["bits"] & need or (befehl == "spulen" and "spulen" not in ans["kann"]):
                    return {"ok": False, "grund": "nicht_unterstuetzt"}
                live.json("POST", f"/api/services/media_player/{dienst}", body, roh=True)
            return {"ok": True}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Medienbefehl {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def medien_warteschlange(self, uid, eintrag, n=QUEUE_MAX, ende=None):
        """Nur lesend (3128): die naechsten Titel der Music-Assistant-Warteschlange des (Spiegel-)Players -> {ok, titel: [{titel,
        kuenstler}], liste} (hoechstens n). music_assistant.get_queue mit return_response: HA 2026.11 liefert darin nur current_item und
        next_item (also hoechstens einen Titel, liste False); ab 2026.12 gibt es limit/offset (die ganze Liste, liste True). Kennt HA
        limit nicht, kommt ein Fehler 400: dann der Aufruf ohne. Nur dieser eine Dienst, nur lesend, nur bekannte Felder."""
        try:
            eid = str(eintrag.get("entity_id") or "")
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}

            def holen(live, body):
                st, b = _anfrage(z, "POST", "/api/services/music_assistant/get_queue?return_response", body,
                                 grenze=MA_ANTWORT_MAX, cl=live.cl, ende=live.frist)
                if st in (401, 403):
                    raise HaFehler("anmeldung")
                if st == 400:
                    return None
                if st != 200:
                    raise HaFehler("antwort")
                try:
                    d = json.loads(b)
                except ValueError:
                    raise HaFehler("antwort") from None
                a = d.get("service_response") if isinstance(d, dict) else None
                a = a.get(eid) if isinstance(a, dict) else None
                return a if isinstance(a, dict) else {}

            def eintrag_von(x):
                if not isinstance(x, dict) or not isinstance(x.get("name"), str):
                    return None
                mi = x.get("media_item") if isinstance(x.get("media_item"), dict) else {}
                kue = ", ".join(_medien_text(k.get("name"), 80) for k in (mi.get("artists") if isinstance(mi.get("artists"), list) else [])[:3]
                                if isinstance(k, dict) and _medien_text(k.get("name"), 80))
                # Music Assistant nennt einen Titel der Warteschlange "Kuenstler - Titel" (QueueItem.from_media_item): der Titel
                # kommt darum aus media_item.name, der Name des Eintrags nur ohne media_item (z. B. Radio)
                return {"titel": _medien_text(mi.get("name")) or _medien_text(x["name"]), "kuenstler": kue[:TEXT_MEDIEN]}

            with _Live(z, ende, uid) as live:
                self._medien_lesen(live, eid)
                a = holen(live, {"entity_id": eid})
                if a is None:
                    return {"ok": False, "grund": "antwort"}
                liste = False
                out = []
                idx = a.get("current_index")
                gesamt = a.get("items")
                if (isinstance(idx, int) and not isinstance(idx, bool) and idx >= 0 and isinstance(gesamt, int) and gesamt > idx + 1
                        and not _kein_limit.get(uid, 0) > time.monotonic()):
                    b = holen(live, {"entity_id": eid, "limit": n, "offset": idx + 1})
                    if b is None:
                        _kein_limit[uid] = time.monotonic() + 3600.0       # dieses HA kennt limit nicht: eine Stunde nicht mehr versuchen
                    else:
                        items = b.get("queue_items")
                        if isinstance(items, list):
                            liste = True
                            out = [e for e in (eintrag_von(x) for x in items[:n]) if e]
                if not liste:
                    e = eintrag_von(a.get("next_item"))
                    out = [e] if e else []
            return {"ok": True, "titel": out, "liste": liste}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Warteschlange {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def medien_cover(self, uid, eintrag, ende=None):
        """Cover (entity_picture) eines freigegebenen media_player ueber die gepinnte Verbindung holen -> {ok, bytes, typ} mit
        typ aus den ersten Bytes (jpeg|png|webp|gif). Nur relative Pfade auf diesem HA (cover_pfad), keine Weiterleitung,
        hoechstens COVER_MAX Bytes. Nie ein Bild, das keines ist."""
        try:
            eid = str(eintrag.get("entity_id") or "")
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            with _Live(z, ende, uid) as live:
                st = self._medien_lesen(live, eid)
                pf = cover_pfad(_attr(st))
                if pf is None:
                    return {"ok": False, "grund": "kein_cover"}
                code, b = _anfrage(z, "GET", pf, grenze=COVER_MAX, cl=live.cl, ende=live.frist)
            typ = bild_typ(b) if code == 200 else None
            if typ is None:
                return {"ok": False, "grund": "kein_bild"}
            return {"ok": True, "bytes": b, "typ": typ, "hash": hashlib.sha256(pf.encode()).hexdigest()[:12]}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Cover {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    # --- Musik (3051 Schritt 2): Music Assistant ueber HA --------------------------------------------------------------
    def musik_info(self, uid, eintraege, ende=None):
        """Nur lesend: je freigegebenem Player (Eintraege wie bei medien) ob er zu Music Assistant gehoert, seine
        config_entry_id (POST /api/template, braucht einen Admin-Token), Zustand und Bits aus supported_features.
        -> {ok, ma_bekannt, spieler: {entity_id: {ma, ce, zustand, bits}}} (nicht lesbare Player fehlen); nie Token/Adresse."""
        try:
            eids = [str(x.get("entity_id") or "") for x in eintraege][:40]
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            out, gut = {}, []
            with _Live(z, ende, uid) as live:
                for eid in eids:
                    try:
                        st = self._medien_lesen(live, eid)
                    except HaFehler as ex:
                        if ex.grund in ("zeit", "netz", "netz_gesperrt", "netz_adresse", "netz_adresse_https", "anmeldung",
                                        "nicht_eingerichtet"):
                            raise
                        continue
                    a = medien_ansicht(st)
                    out[eid] = {"ma": False, "ce": "", "zustand": a["zustand"], "bits": a["bits"]}
                    gut.append(eid)
                bekannt = False
                if gut and all(_ENT_RX.fullmatch(e) for e in gut):
                    tpl = "{{ {" + ", ".join(f"'{e}': {{'ma': '{e}' in integration_entities('music_assistant'), "
                                              f"'ce': config_entry_id('{e}') or ''}}" for e in gut) + "} | tojson }}"
                    try:
                        d = json.loads(live.json("POST", "/api/template", {"template": tpl}, roh=True))
                    except (HaFehler, ValueError):
                        d = None
                    if isinstance(d, dict):
                        bekannt = True
                        for e in gut:
                            x = d.get(e) if isinstance(d.get(e), dict) else {}
                            ce = x.get("ce") if isinstance(x.get("ce"), str) and _CE_RX.fullmatch(x.get("ce")) else ""
                            out[e]["ma"], out[e]["ce"] = x.get("ma") is True and bool(ce), ce
            return {"ok": True, "ma_bekannt": bekannt, "spieler": out}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Musik-Info {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def musik_lesen(self, uid, eintrag, ce, dienst, daten, ende=None):
        """Nur lesend: music_assistant.search oder .get_library (mit return_response) fuer einen freigegebenen Player -> {ok, antwort}
        (antwort = service_response von HA). Nur diese zwei Dienste, nur bekannte Felder; nie ein schreibender Dienst."""
        try:
            eid = str(eintrag.get("entity_id") or "")
            if dienst not in MA_LESEN or not isinstance(ce, str) or not _CE_RX.fullmatch(ce) or not isinstance(daten, dict):
                return {"ok": False, "grund": "nicht_freigegeben"}
            body = {"config_entry_id": ce}
            for k, v in daten.items():
                if k in ("name", "artist", "album", "search", "order_by") and isinstance(v, str) and 0 < len(v) <= 200:
                    body[k] = v
                elif k in ("limit", "offset") and isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 1000:
                    body[k] = v
                elif k == "library_only" and isinstance(v, bool):
                    body[k] = v
                elif k == "media_type" and ((isinstance(v, str) and v in MA_SUCH_ARTEN)
                                            or (isinstance(v, list) and v and all(x in MA_SUCH_ARTEN for x in v))):
                    body[k] = v
                else:
                    return {"ok": False, "grund": "nicht_freigegeben"}
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            with _Live(z, ende, uid) as live:
                self._medien_lesen(live, eid)
                st, b = _anfrage(z, "POST", f"/api/services/music_assistant/{dienst}?return_response", body,
                                 grenze=MA_ANTWORT_MAX, cl=live.cl, ende=live.frist)
            if st in (401, 403):
                return {"ok": False, "grund": "anmeldung"}
            if st != 200:
                return {"ok": False, "grund": "antwort"}
            try:
                d = json.loads(b)
            except ValueError:
                return {"ok": False, "grund": "antwort"}
            a = d.get("service_response") if isinstance(d, dict) else None
            return {"ok": True, "antwort": a if isinstance(a, dict) else {}}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Musik lesen {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def musik_spielen(self, uid, eintrag, schritte, ende=None):
        """Schritte nacheinander ausfuehren: {"was": "play", uri, art, enqueue} = music_assistant.play_media (URI aus der Suche,
        nie ein frei gesagter Text) bzw. {"was": "shuffle", "an": False} = media_player.shuffle_set (nur "aus"). Nur fuer einen
        freigegebenen, verfuegbaren Player; PLAY_MEDIA (play), MEDIA_ENQUEUE (add/next) bzw. SHUFFLE_SET werden gegen supported_features
        geprueft. Beim ersten Fehler Schluss -> {ok, erledigt, grund?}."""
        erledigt = 0
        try:
            eid = str(eintrag.get("entity_id") or "")
            if not isinstance(schritte, list) or not 0 < len(schritte) <= 16:
                return {"ok": False, "grund": "nicht_freigegeben", "erledigt": 0}
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet", "erledigt": 0}
            with _Live(z, ende, uid) as live:
                st = self._medien_lesen(live, eid)
                if str(st.get("state") or "") in ("unavailable", "unknown"):
                    return {"ok": False, "grund": "nicht_verfuegbar", "erledigt": 0}
                bits = medien_ansicht(st)["bits"]
                for x in schritte:
                    if not isinstance(x, dict):
                        return {"ok": False, "grund": "nicht_freigegeben", "erledigt": erledigt}
                    if x.get("was") == "shuffle" and x.get("an") is False:
                        if not bits & MF_SHUFFLE_SET:
                            return {"ok": False, "grund": "nicht_unterstuetzt", "erledigt": erledigt}
                        pfad, body = "/api/services/media_player/shuffle_set", {"entity_id": eid, "shuffle": False}
                    elif (x.get("was") == "play" and isinstance(x.get("uri"), str) and _MA_URI.fullmatch(x["uri"]) and "://" in x["uri"]
                          and x.get("art") in MA_SUCH_ARTEN and x.get("enqueue") in MA_ENQUEUE):
                        brauch = MF_PLAY_MEDIA | (MF_ENQUEUE if x["enqueue"] in ("add", "next", "replace_next") else 0)
                        if bits & brauch != brauch:
                            return {"ok": False, "grund": "nicht_unterstuetzt", "erledigt": erledigt}
                        pfad = "/api/services/music_assistant/play_media"
                        body = {"entity_id": eid, "media_id": x["uri"], "media_type": x["art"], "enqueue": x["enqueue"]}
                    else:
                        return {"ok": False, "grund": "nicht_freigegeben", "erledigt": erledigt}
                    live.json("POST", pfad, body, roh=True)
                    erledigt += 1
            return {"ok": True, "erledigt": erledigt}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Musik spielen {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            r = {"ok": False, "grund": ex.grund, "erledigt": erledigt}
            if ex.grund == "antwort" and ex.status:        # 3417: HA hat geantwortet, aber mit einem Fehler (HTTP) - nicht "antwortet nicht"
                r["http"] = ex.status
                if any(x in (ex.text or b"").lower() for x in (b"nothing to play", b"nichts abzuspielen")):        # Music Assistant: Container ohne Titel
                    r["grund"] = "nichts_abspielbar"
            return r

    # --- Bibliothek in der Vollansicht (3192) -------------------------------------------------------------------------
    def bibliothek_lesen(self, uid, eintrag, aktion, daten, ende=None):
        """Nur lesend: media_player.browse_media bzw. .search_media (mit return_response) fuer einen freigegebenen Player ->
        {ok, antwort} (antwort = service_response[entity_id] von HA, ein dict). Nur diese zwei Aktionen, nur bekannte Felder mit
        Grenzen (ids und Typen kommen von Saga selbst aus einer frueheren Antwort, nie vom Display); nie ein schreibender Dienst."""
        try:
            eid = str(eintrag.get("entity_id") or "")
            if aktion not in ("browse_media", "search_media") or not isinstance(daten, dict):
                return {"ok": False, "grund": "nicht_freigegeben"}
            body = {"entity_id": eid}
            for k, v in daten.items():
                if k == "media_content_id" and aktion == "browse_media" and isinstance(v, str) and _MEDIA_ID.fullmatch(v):
                    body[k] = v
                elif k == "media_content_type" and aktion == "browse_media" and isinstance(v, str) and _MEDIA_TYP.fullmatch(v):
                    body[k] = v
                elif k == "search_query" and aktion == "search_media" and isinstance(v, str) and 0 < len(v) <= 120 and v.isprintable():
                    body[k] = v
                elif k == "media_filter_classes" and aktion == "search_media" and isinstance(v, list) and v \
                        and all(x in MA_ARTEN for x in v):
                    body[k] = list(v)
                else:
                    return {"ok": False, "grund": "nicht_freigegeben"}
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            with _Live(z, ende, uid) as live:
                st = self._medien_lesen(live, eid)
                if str(st.get("state") or "") in ("unavailable", "unknown"):
                    return {"ok": False, "grund": "nicht_verfuegbar"}
                stt, b = _anfrage(z, "POST", f"/api/services/media_player/{aktion}?return_response", body,
                                  grenze=MA_ANTWORT_MAX, cl=live.cl, ende=live.frist)
            if stt in (401, 403):
                return {"ok": False, "grund": "anmeldung"}
            if stt != 200:
                return {"ok": False, "grund": "antwort"}
            try:
                d = json.loads(b)
            except ValueError:
                return {"ok": False, "grund": "antwort"}
            a = d.get("service_response") if isinstance(d, dict) else None
            a = a.get(eid) if isinstance(a, dict) else None
            return {"ok": True, "antwort": a if isinstance(a, dict) else {}}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Bibliothek {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def bibliothek_spielen(self, uid, eintrag, media_id, media_typ, enqueue, ende=None):
        """media_player.play_media mit EINEM Eintrag (id und Typ stammen von Saga selbst aus einer frueheren browse/search-Antwort
        dieses Displays) an einen freigegebenen, verfuegbaren Player; enqueue nur play oder next. PLAY_MEDIA (bei next dazu ENQUEUE)
        wird gegen supported_features geprueft. -> {ok, grund?}"""
        try:
            eid = str(eintrag.get("entity_id") or "")
            if not (isinstance(media_id, str) and _MEDIA_ID.fullmatch(media_id) and isinstance(media_typ, str)
                    and _MEDIA_TYP.fullmatch(media_typ) and enqueue in BIB_ENQUEUE):
                return {"ok": False, "grund": "nicht_freigegeben"}
            z = _zeile(uid)
            if not z:
                return {"ok": False, "grund": "nicht_eingerichtet"}
            with _Live(z, ende, uid) as live:
                st = self._medien_lesen(live, eid)
                if str(st.get("state") or "") in ("unavailable", "unknown"):
                    return {"ok": False, "grund": "nicht_verfuegbar"}
                brauch = MF_PLAY_MEDIA | (MF_ENQUEUE if enqueue == "next" else 0)
                if medien_ansicht(st)["bits"] & brauch != brauch:
                    return {"ok": False, "grund": "nicht_unterstuetzt"}
                live.json("POST", "/api/services/media_player/play_media",
                          {"entity_id": eid, "media": {"media_content_id": media_id, "media_content_type": media_typ},
                           "enqueue": enqueue}, roh=True)
            return {"ok": True}
        except HaFehler as ex:
            print(f"raum_ha: {uid} Bibliothek spielen {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
            return {"ok": False, "grund": ex.grund}

    def bereiche(self, uid, eids, ende=None):
        """Bereich (HA-Area) je Entitaet ueber POST /api/template mit area_name(...) -> {entity_id: Name oder ""} oder None,
        wenn HA das nicht kann (Template nur fuer Admin-Token). Die Entitaeten stehen streng geprueft im Template."""
        eids = [e for e in eids if isinstance(e, str) and _ENT_RX.fullmatch(e)][:40]
        if not eids:
            return {}
        try:
            z = _zeile(uid)
            if not z:
                return None
            tpl = "{{ {" + ", ".join(f"'{e}': area_name('{e}') or ''" for e in eids) + "} | tojson }}"
            with _Live(z, ende, uid) as live:
                b = live.json("POST", "/api/template", {"template": tpl}, roh=True)
            d = json.loads(b)
            return {e: _medien_text(d.get(e), 60) for e in eids if isinstance(d, dict)} if isinstance(d, dict) else None
        except (HaFehler, ValueError):
            return None


# --- Antworten -------------------------------------------------------------------------------------------------------
def _meldung(grund):
    return {
        "url": t("Bitte eine Adresse wie http://192.0.2.10 oder https://ha.example.org eintragen (ohne Pfad)."),
        "http_oeffentlich": t("Öffentliche Adressen gehen nur mit https. Unverschlüsseltes http ist nur im Heimnetz erlaubt."),
        "http_gemischt": t("Der Name löst auch auf eine öffentliche Adresse auf – bitte die IPv4-Adresse eintragen oder https verwenden."),
        "intern": t("Diese Adresse liegt im internen Netz. Der Admin muss den Host erst freigeben (Admin › Allgemein › Freigegebene interne Hosts)."),
        "ziel": t("Diese Adresse ist nicht erlaubt."),
        "reserviert": t("Diese Adresse ist für einen Dienst von Saga reserviert und kann hier nicht verwendet werden."),
        "dns": t("Der Name lässt sich nicht auflösen."),
        "kein_token": t("Bitte zuerst einen Token eintragen."),
        "unlesbar": t("Der gespeicherte Token lässt sich nicht mehr entschlüsseln (Server-Schlüssel geändert). Bitte trage ihn neu ein."),
        "netz": t("Home Assistant ist nicht erreichbar."),
        "zeit": t("Home Assistant antwortet nicht rechtzeitig."),
        "weiterleitung": t("Home Assistant leitet weiter. Weiterleitungen folgt Saga nicht – bitte die Zieladresse direkt eintragen."),
        "zu_gross": t("Die Antwort von Home Assistant ist zu groß."),
        "anmeldung": t("Home Assistant lehnt den Token ab."),
        "nicht_gefunden": t("Unter dieser Adresse antwortet kein Home Assistant."),
        "antwort": t("Unerwartete Antwort von Home Assistant."),
        "gesperrt": t("Die Verbindung wurde gesperrt (Adresse hat sich geändert oder ist nicht mehr freigegeben). Bitte „Verbindung testen“."),
        "netz_gesperrt": t("Diese Adresse liegt im internen Netz. Der Admin muss den Host erst freigeben (Admin › Allgemein › Freigegebene interne Hosts)."),
        "netz_adresse": t("Die Adresse von Home Assistant hat sich geändert – bitte in den Einstellungen den Token neu eintragen."),
        "netz_adresse_https": t("Die Adresse von Home Assistant hat sich geändert – bitte in den Einstellungen die Verbindung testen."),
        "url_geaendert": t("Die Anbindung wurde gerade geändert. Bitte noch einmal testen."),
        "nicht_eingerichtet": t("Home Assistant ist noch nicht eingerichtet."),
    }.get(grund) or t("Fehler")


_STATUS = {"url": 400, "http_oeffentlich": 400, "http_gemischt": 400, "intern": 403, "netz_gesperrt": 403, "reserviert": 403, "ziel": 400, "dns": 400, "kein_token": 409, "unlesbar": 409,
           "nicht_eingerichtet": 409, "ip_neu": 409, "url_geaendert": 409}


def _fehler(ex):
    if ex.grund == "ip_neu" and ex.info:
        msg = t("Die Adresse von Home Assistant hat sich geändert ({alt} → {neu}). Bitte den Token neu eintragen.",
                alt=", ".join(ex.info[0]), neu=", ".join(ex.info[1]))
        return JSONResponse({"error": msg, "code": "ha_ip_neu"}, status_code=409, headers=_NO_STORE)
    return JSONResponse({"error": _meldung(ex.grund), "code": "ha_" + ex.grund}, status_code=_STATUS.get(ex.grund, 502),
                        headers=_NO_STORE)


def _code(code, msg, status):
    return JSONResponse({"error": msg, "code": code}, status_code=status, headers=_NO_STORE)


def _nicht_angemeldet():
    return _code("unauthorized", "unauthorized", 401)


# --- Routen: Anbindung des Kontos ------------------------------------------------------------------------------------
@router.get("/api/settings/ha")
def api_get(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _nicht_angemeldet()
    return JSONResponse(ansicht(uid), headers=_NO_STORE)


@router.put("/api/settings/ha")
async def api_put(request: Request):
    """{url?, token?} - Adresse wird sofort aufgeloest und geprueft (nicht verbunden), Token verschluesselt gespeichert."""
    uid = _api_guard(request)
    if not uid:
        return _nicht_angemeldet()
    b = await _body(request)
    if not b or not set(b) <= {"url", "token", "ma_url"} or any(not isinstance(v, str) for v in b.values()):
        return _code("ha_ungueltig", t("ungültige Anfrage"), 400)
    if not await run_in_threadpool(raum.darf_koppeln, uid):
        return _code("raum_nicht_erlaubt", t("Raumdisplays sind für dein Konto nicht freigegeben."), 403)
    ma = None                                # 3128: Adresse des Music-Assistant-Stream-Servers ("" = entfernen)
    if "ma_url" in b:
        try:
            ma = await run_in_threadpool(ma_url_pruefen, b.pop("ma_url"))
        except HaFehler as ex:
            return _fehler(ex)
        if not b:
            await run_in_threadpool(_ma_speichern, uid, ma)
            print(f"raum_ha: {uid} speichert Music-Assistant-Adresse" if ma else f"raum_ha: {uid} entfernt Music-Assistant-Adresse", flush=True)
            return JSONResponse(await run_in_threadpool(ansicht, uid), headers=_NO_STORE)
    tok = b["token"].strip() if "token" in b else None
    if tok is not None and not _TOKEN_RX.fullmatch(tok):
        return _code("ha_token_ungueltig", t("Das sieht nicht nach einem Home-Assistant-Token aus."), 400)
    url = pinned = None
    try:
        alt = await run_in_threadpool(_zeile, uid) or {}
        if "url" in b:
            url = url_zerlegen(b["url"])[0]
            if tok is None and alt.get("token_enc") and not token_folgt(alt.get("url"), url):
                # Bugs-DB 2649: ein Token folgt keiner Adressaenderung - nichts speichern, nicht aufloesen, nicht verbinden
                return _code("ha_token_neu", t("Adresse geändert – bitte den Token neu eintragen."), 400)
            scheme, _, _, pinned = await run_in_threadpool(ziel_pruefen, url)
            if tok is None and alt.get("token_enc") and alt.get("url") == url:
                ip_wechsel(scheme, alt.get("pinned"), pinned)     # Pruefung 3: gleiche Adresse, http, neue IP -> 409
        elif alt.get("url", "") == "":
            raise HaFehler("url")
        elif tok is not None:
            # neuer Token fuer die gespeicherte Adresse: neu aufloesen und pinnen (so loest man ha_ip_neu auf);
            # geht das gerade nicht (z. B. Freigabe fehlt), nur den Token speichern wie bisher
            try:
                pinned = (await run_in_threadpool(ziel_pruefen, alt["url"]))[3]
                url = alt["url"]
            except HaFehler:
                pass
    except HaFehler as ex:
        return _fehler(ex)
    await run_in_threadpool(_speichern, uid, url, pinned, tok)
    if ma is not None:
        await run_in_threadpool(_ma_speichern, uid, ma)
    print(f"raum_ha: {uid} speichert Anbindung" + (" (Adresse)" if url else "") + (" (Token)" if tok else ""), flush=True)
    return JSONResponse(await run_in_threadpool(ansicht, uid), headers=_NO_STORE)


@router.post("/api/settings/ha/test")
async def api_test(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _nicht_angemeldet()
    if not _bremse(uid):
        return _code("ha_zu_viele", t("Zu viele Versuche – bitte kurz warten."), 429)
    try:
        await run_in_threadpool(testen, uid)
    except HaFehler as ex:
        print(f"raum_ha: {uid} Test {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
        r = _fehler(ex)
        d = json.loads(r.body)
        d.update(await run_in_threadpool(ansicht, uid), ok=False)
        return JSONResponse(d, status_code=r.status_code, headers=_NO_STORE)
    return JSONResponse(dict(await run_in_threadpool(ansicht, uid), ok=True), headers=_NO_STORE)


@router.post("/api/settings/ha/hinweis")
async def api_hinweis(request: Request):
    """{art: "http"|"admin"} - Hinweis verstanden (einmal je Adresse bzw. Token)."""
    uid = _api_guard(request)
    if not uid:
        return _nicht_angemeldet()
    b = await _body(request)
    if not b or set(b) != {"art"} or b["art"] not in ("http", "admin"):
        return _code("ha_ungueltig", t("ungültige Anfrage"), 400)

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE user_ha SET hinweise = hinweise || ?::jsonb WHERE uid=?",
                             (json.dumps({b["art"]: time.time()}), uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _code("ha_nicht_eingerichtet", _meldung("nicht_eingerichtet"), 409)
    return JSONResponse(await run_in_threadpool(ansicht, uid), headers=_NO_STORE)


@router.delete("/api/settings/ha/token")
async def api_token_weg(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _nicht_angemeldet()

    def weg():
        with _db() as c, c:
            return c.execute("UPDATE user_ha SET token_enc='', token_am=NULL, ist_admin=NULL, hinweise = hinweise - 'admin' "
                             "WHERE uid=? AND token_enc<>''", (uid,)).rowcount
    if await run_in_threadpool(weg):
        print(f"raum_ha: {uid} loescht Token", flush=True)
    return JSONResponse(await run_in_threadpool(ansicht, uid), headers=_NO_STORE)


@router.delete("/api/settings/ha")
async def api_weg(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _nicht_angemeldet()

    def weg():
        with _db() as c, c:
            return c.execute("DELETE FROM user_ha WHERE uid=?", (uid,)).rowcount
    if await run_in_threadpool(weg):
        print(f"raum_ha: {uid} entfernt Anbindung", flush=True)
    return JSONResponse(await run_in_threadpool(ansicht, uid), headers=_NO_STORE)


@router.get("/api/settings/ha/entitaeten")
async def api_entitaeten(request: Request):
    uid = _api_guard(request)
    if not uid:
        return _nicht_angemeldet()
    if not _bremse(uid):
        return _code("ha_zu_viele", t("Zu viele Versuche – bitte kurz warten."), 429)
    try:
        d = await run_in_threadpool(entitaeten, uid)
    except HaFehler as ex:
        print(f"raum_ha: {uid} Entitaeten {ex.grund}" + (f" {ex.status}" if ex.status else ""), flush=True)
        return _fehler(ex)
    return JSONResponse(d, headers=_NO_STORE)


# --- Routen: Freigaben je Display ------------------------------------------------------------------------------------
LICHT_HINWEIS_S = 4.0                       # 3369: hoechstens so lange wartet die Verwaltung auf die Bereiche (sonst "unbekannt")


def licht_hinweis(uid, did):
    """3369: Hinweis in der Verwaltung, ob "Licht an" ohne Raumangabe an diesem Geraet etwas findet -> {lage, text} oder None
    (HA nicht eingerichtet: dafuer gibt es schon den Hinweis oben). Dieselbe Pruefung wie die Sprache (raum_ki.licht_raum),
    Bereiche aus dem Zwischenspeicher von raum_medien (AREA_S) - ein Template-Aufruf hoechstens alle paar Minuten."""
    if not eingerichtet(uid):
        return None
    with _db() as c:
        r = c.execute(f"SELECT {raum._COLS} FROM raum_device WHERE id=? AND uid=?", (did, uid)).fetchone()
    if not r:
        return None
    dev = raum._row(r)
    akt = raum_ki.ha_freigaben(dev)
    ende = time.monotonic() + LICHT_HINWEIS_S
    lage, raum_name, im = raum_ki.licht_raum(dev, akt, ende)
    if lage == "ohne_raum":
        text = t("Kein Raum eingetragen: „Licht an“ ohne Raumangabe weiß nicht, welcher Raum gemeint ist. Trag oben einen Raum ein, der wie der Bereich in Home Assistant heißt.")
    elif lage == "keine":
        text = t("Kein freigegebenes Licht liegt in Home Assistant im Bereich „{raum}“, „Licht an“ ohne Raumangabe findet hier also kein Licht. Ordne die Lichter in Home Assistant einem Bereich mit diesem Namen zu und gib sie hier frei.", raum=raum_name)
    elif lage == "ok":                          # Pruefung 3369: der getroffene HA-Bereich, nicht der Saga-Raum
        b = getattr(raum_ki.MEDIEN, "bereiche", None)
        b = (b(dev, [im[0]["entity_id"]], ende) or {}) if b else {}
        text = t("„Licht an“ ohne Raumangabe schaltet hier {n} {n:Licht|Lichter} im Bereich „{raum}“.", n=len(im),
                 raum=b.get(im[0]["entity_id"]) or raum_name)
    elif lage == "name":
        name = (raum_ki.ha_finden(akt, "Licht", True)[0] or {}).get("name", "")     # wie die Sprache (licht_raum)
        text = t("„Licht an“ ohne Raumangabe schaltet hier die Freigabe „{name}“.", name=name)
    elif lage == "unklar":
        text = t("„Licht an“ ohne Raumangabe geht hier an die KI: Saga kann nicht sicher sagen, ob ein Licht dieses Geräts im Bereich „{raum}“ steht (ein Licht ohne Bereich in Home Assistant, ein Gerät mit Licht im Namen in diesem Bereich oder ein mehrdeutiger Name). Als Licht im Raum zählen nur Lichter (light.*) mit dem Bereich „{raum}“.", raum=raum_name)
    elif (_zeile(uid) or {}).get("ist_admin") is False:
        text = t("Saga kann die Bereiche aus Home Assistant nicht lesen: Dafür braucht der Token Admin-Rechte. „Licht an“ ohne Raumangabe weiß deshalb nicht, welche Lichter in diesem Raum sind.")
    else:
        text = t("Saga konnte die Bereiche aus Home Assistant gerade nicht lesen (nicht erreichbar oder kein Admin-Token). „Licht an“ ohne Raumangabe weiß deshalb nicht, welche Lichter in diesem Raum sind.")
    return {"lage": lage, "text": text}


def _mit_hinweis(uid, did, ansicht_):
    try:
        ansicht_["licht"] = licht_hinweis(uid, did)
    except Exception as ex:  # noqa: BLE001 - der Hinweis darf die Verwaltung nie kaputt machen
        print(f"raum_ha: {uid} Licht-Hinweis {type(ex).__name__}", flush=True)
        ansicht_["licht"] = None
    return ansicht_


@router.get("/api/settings/raum/{did}/ha")
def api_display_get(did: int, request: Request):
    uid = _api_guard(request)
    if not uid:
        return _nicht_angemeldet()
    e = _einst(uid, did)
    if e is None:
        return _code("not_found", "not found", 404)
    return JSONResponse(_mit_hinweis(uid, did, freigaben_ansicht(uid, did, e)), headers=_NO_STORE)


def _grund_text(g):
    return {"domaene": t("Diese Art von Gerät ist für Displays fest gesperrt."),
            "tor": t("Schlösser, Alarmanlagen und Szenen mit Toren sind für Displays gesperrt."),
            "tor_haken": t("Tore und Türen schalten nur mit bewusst angehakter Aktion."),
            "szene": t("Diese Szene enthält gesperrte Geräte oder lässt sich nicht prüfen."),
            "gruppe": t("Diese Gruppe enthält gesperrte Geräte oder lässt sich nicht prüfen."),
            "dienst": t("Dieser Dienst ist nicht freigebbar."),
            "unbekannt": t("Diese Entität gibt es in Home Assistant nicht."),
            "privat": t("Dieser Sensor ist für Displays gesperrt.")}.get(g) or t("ungültige Anfrage")


@router.put("/api/settings/raum/{did}/ha")
async def api_display_put(did: int, request: Request):
    """{ha_aktionen?: [{id?, name, entity_id, dienste?}], ha_anzeigen?: [{id?, name, entity_id}], ha_modus?: "saga"}
    -> wie GET. Neue Eintraege werden gegen HA geprueft (device_class kommt aus HA). Altes Format {.., dienst} je Aktion
    geht weiter (wird je Entitaet zusammengefasst, 3289)."""
    uid = _api_guard(request)
    if not uid:
        return _nicht_angemeldet()
    b = await _body(request)
    if not b or not set(b) <= {"ha_aktionen", "ha_anzeigen", "ha_modus"} or b.get("ha_modus", "saga") != "saga":
        return _code("raum_freigabe_ungueltig", t("ungültige Anfrage"), 400)
    e = await run_in_threadpool(_einst, uid, did)
    if e is None:
        return _code("not_found", "not found", 404)
    neu = any(isinstance(b.get(k), list) and b[k] for k in ("ha_aktionen", "ha_anzeigen"))
    if neu and not await run_in_threadpool(raum.darf_koppeln, uid):
        return _code("raum_nicht_erlaubt", t("Raumdisplays sind für dein Konto nicht freigegeben."), 403)
    try:
        teil = await run_in_threadpool(freigaben_pruefen, uid, e, b)
    except HaFehler as ex:
        return _fehler(ex)
    except ValueError as ex:
        s = str(ex)
        if s.startswith("gesperrt:"):
            _, g, eid = s.split(":", 2)
            return JSONResponse({"error": _grund_text(g), "code": "ha_gesperrt", "grund": g,
                                 "entity_id": eid}, status_code=400, headers=_NO_STORE)
        return _code("raum_freigabe_ungueltig", t("ungültige Anfrage"), 400)

    def schreiben():
        with _db() as c, c:
            return c.execute("UPDATE raum_device SET einstellungen = COALESCE(einstellungen, '{}'::jsonb) || ?::jsonb "
                             "WHERE id=? AND uid=?", (json.dumps(teil), did, uid)).rowcount
    if not await run_in_threadpool(schreiben):
        return _code("not_found", "not found", 404)
    await run_in_threadpool(raum.freigaben_geaendert, uid, did)
    ans = freigaben_ansicht(uid, did, await run_in_threadpool(_einst, uid, did) or {})
    return JSONResponse(await run_in_threadpool(_mit_hinweis, uid, did, ans), headers=_NO_STORE)
