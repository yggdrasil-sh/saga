"""Echo-Dots ueber den EchoMuse-Controller (Bugs-DB 3254, E1; Konzept "Saga als EchoMuse-Controller" Abschnitt 13.5).

Saga bindet einen EchoMuse-Controller ein wie Home Assistant: HTTP-API fuer die Verwaltung (dieses Modul), ESPHome-Ports
fuer die Sprache (saga/echo_sprache.py). Der Controller bleibt ein eigenes System; Saga oeffnet keine Ports.

Admin-Einstellung "echo" (auth.DEFAULTS, Admin > KI-Assistent > Echo-Dots (EchoMuse-Controller)):
  url       Basisadresse http(s)://host[:port] ohne Pfad (Standard des Controllers: http://<host>:8768)
  konto     Benutzername eines eigenen Controller-Kontos mit Rolle admin (Freigabe, Kopplung, Config verlangen admin)
  passwort  verschluesselt (auth.SECRET_FIELDS), nie in Antworten, Formularen oder Logs; leeres Feld = behalten - aber
            nie an eine geaenderte Adresse (auth.secret_moved, Bugs-DB 2649)
  pinned    beim Speichern/Testen aufgeloeste Adressen; jede Verbindung geht nur dorthin (netguard, gegen DNS-Rebinding)
  ton_basis Adresse, unter der der Controller die Antworten bei Saga holt (leer = BASE_URL), saga/echo_ton.py
Netz-Regeln (beim Speichern, beim Test und bei JEDER Verbindung: HTTP ueber ip_ok des netguard-Clients, Ereignis-WebSocket
und ESPHome-Sprachports vor dem Verbinden): nie Multicast/unspezifiziert; oeffentliche Adressen ohne Freigabe (nur https);
interne Adressen (alles ausser oeffentlich) nur mit der EIGENEN Freigabe-Liste des Controllers "echo_hosts" (auth.DEFAULTS,
Admin > KI-Assistent > Echo-Dots > Freigegebene Controller-Adressen): Host bzw. "host:port" der Controller-Adresse (IPv6 als
"[v6]" bzw. "[v6]:port"). allow_private_hosts und allowed_hosts (Verbindungen der Benutzer) geben den Controller NICHT frei -
umgekehrt gibt echo_hosts keiner Benutzer-Verbindung etwas frei. http nur, wenn ALLE Adressen privat sind (der Controller
spricht nur http - Risiko im Konzept 13.9/2); keine Weiterleitungen, keine Proxys aus der Umgebung, Groessen- und Zeitlimits.
ESPHome-Ports (saga/echo_sprache.py, je Dot ein eigener Port ab 16001, vom Controller vergeben): es gilt die Freigabe der
Controller-Adresse (Host oder host:port der Adresse oben) fuer dieselbe gepinnte IP; die Sprachports kommen aus der
angemeldeten Controller-API und gehen nur an die gepinnte IP.
Sperre fuer alle anderen Verbindungen (reserviert, ueber netguard.reserviert_setzen): API-Port der Adresse und alle
bekannten Sprachports (Stand des Abgleichs + echo_geraet) auf den gepinnten Adressen und den IP-Eintraegen von echo_hosts
sind fuer jede andere Verbindung ueber netguard gesperrt (Kalender, Immich, HA, Nextcloud, Webhooks ...), auch mit
allow_private_hosts oder allowed_hosts. Bewusst nicht der ganze Host: auf demselben Host (Docker) laufen oft HA & Co.
Alle Adressen eines Hosts (Nachtrag): Eintraege in Normalform (Kleinschreibung, v6 kurz in [], Zonen-Index weg, IPv4-in-IPv6 =
dieselbe v4-Adresse); die Sperre gilt fuer jede Schreibweise. Ein NAME (Eintrag oder Host der Controller-Adresse) sperrt alle
seine A- und AAAA-Adressen (Hintergrund-Aufloesung, Cache 5 min, Fehler -> letzter Stand); eine IP-Adresse deckt nur sich
selbst ab, die andere Adresse desselben Geraets traegt man zusaetzlich ein. Keine Netzbereiche (CIDR): ein /64 sperrt den
Controller-Port im ganzen Netz und gaebe als Freigabe zu viel her.
Entzogene Freigabe: HTTP und Ereignisse sofort, Sprachverbindungen beim naechsten Abgleich (echo_sprache._planen).
Uebergang (uebernahme, einmal beim Start, Merker echo_hosts_eigen): eine gespeicherte interne Controller-Adresse kommt als
"host:port" nach echo_hosts (damit das Update den Dot nicht abschaltet); genau dieser Eintrag "host:port" verschwindet aus
allowed_hosts (dorthin hatte ihn die erste Uebernahme mit Merker echo_hosts_geprueft geschrieben) - sonst nichts. Logzeile
"echo: Uebernahme Controller-Freigabe ...".

Controller-API (Formen aus EchoMuse 2.27.2, Attrappe tests/fakeechomuse.py): POST /api/auth/login -> Sitzungs-Token
(nur im Speicher, bei 401 einmal neu anmelden), GET /api/devices, WS /api/events?token= (Ereignisse loesen nur einen
Abgleich aus - eine Quelle der Wahrheit: GET /api/devices), dazu Abgleich alle ABGLEICH_S Sekunden. Fehler des Controllers
kommen ehrlich weiter: EchoFehler(grund, status, code) mit grund nicht_eingerichtet | url | dns | ziel | http_oeffentlich |
intern (Freigabe fehlt beim Speichern/Testen) | netz_gesperrt (Freigabe fehlt beim Verbinden) | netz | netz_adresse |
zeit | weiterleitung | zu_gross | anmeldung (Konto/Passwort falsch) | rechte (Konto ohne admin) | controller
(Antwort mit {code} des Controllers, z. B. device_offline, already_approved, no_pair_request).

Nichts aus der Controller-API landet im Log ausser Pfad-Art, Status und Code; nie das Token, nie das Passwort."""
import asyncio
import contextlib
import hashlib
import ipaddress
import json
import re
import socket
import threading
import time

import httpx

import auth
from db import connect as _db
from saga import netguard, raum_ha

KEY = "echo"
GERAET_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{3,63}")      # Seriennummer des Dots (G0...), nur so in Pfaden
ZEIT_VERBINDEN, ZEIT_LESEN, ZEIT_GESAMT = 5.0, 15.0, 25.0
GROESSE = 4_000_000
ABGLEICH_S = 60.0
FRISCH_S = 5.0                     # liste(): aelter als das -> neu holen (Einstellungsseite offen)
EREIGNIS_PAUSE_MAX = 30.0

_lock = threading.Lock()
_sitzung = {"tok": None, "fuer": None, "rolle": None}
_stand = {"geraete": {}, "zeit": 0.0, "fehler": None, "rolle": None, "ereignisse": False, "version": 0}
_hooks = []                         # fn(geraete: dict) nach jedem Abgleich (echo_sprache: Verbindungen)
_wecker = None                      # asyncio.Event des Hintergrund-Laufs
_loop = None


class EchoFehler(Exception):
    def __init__(self, grund, status=None, code="", meldung=""):
        super().__init__(grund)
        self.grund, self.status, self.code, self.meldung = grund, status, code, meldung


def cfg():
    return auth.settings().get(KEY) or {}


def eingerichtet(c=None):
    c = cfg() if c is None else c
    return bool(c.get("url") and c.get("konto") and c.get("passwort") and c.get("pinned"))


# --- Netz --------------------------------------------------------------------------------------------------------------
FREIGABE = "echo_hosts"             # auth.DEFAULTS: eigene Freigabe-Liste des Controllers (Komma-Liste wie allowed_hosts)
_V6_RX = re.compile(r"\[([0-9a-f:.]+)(?:%[a-z0-9_.-]+)?\](?::([0-9]{1,5}))?")


def _eintrag(e):
    """Ein Eintrag der Freigabe-Liste in Normalform oder None (ungueltig). Erlaubt: host, host:port, v4, v6 mit oder ohne [],
    mit oder ohne :port, Gross-/Kleinschreibung, Kurz-/Langform von v6, Zonen-Index (%eth0, wird verworfen), IPv4-in-IPv6
    (::ffff:192.0.2.5 -> 192.0.2.5: dieselbe Adresse, derselbe Eintrag)."""
    e = e.strip().lower()
    h, port = e, ""
    m = _V6_RX.fullmatch(e)
    if m:
        h, port = m.group(1), m.group(2) or ""
    elif e.count(":") > 1:                                  # v6 ohne []: nie mit Port
        pass
    elif e.count(":") == 1:
        h, port = e.split(":")
        if not re.fullmatch(r"[0-9]{1,5}", port):          # isdigit() liesse auch "²" oder arabische Ziffern durch
            return None
    if ":" in h:
        try:
            a = ipaddress.IPv6Address(h.split("%")[0])
        except ValueError:
            return None
        h = str(a.ipv4_mapped) if a.ipv4_mapped else f"[{a}]"
    elif not re.fullmatch(r"[a-z0-9.-]{1,253}", h):
        return None
    return h + (f":{port}" if port else "")


def freigaben_text(roh):
    """Eingabe des Admin-Felds -> (normalisierte Komma-Liste, ungueltige Eintraege)."""
    gut, schlecht = [], []
    for e in re.split(r"[,\s]+", (roh or "").lower()):
        if not e:
            continue
        n = _eintrag(e)
        if n is None:
            schlecht.append(e)
        elif n not in gut:
            gut.append(n)
    return ", ".join(gut), schlecht


def freigaben(text=None):
    """Eintraege von echo_hosts (oder des uebergebenen Texts) als Menge (Normalform; auch aeltere Eintraege in
    anderer Schreibweise, z. B. ein gemapptes v6, gelten als dieselbe Adresse)."""
    t = auth.settings().get(FREIGABE) if text is None else text
    out = set()
    for e in re.split(r"[,\s]+", (t or "").lower()):
        if e.strip():
            out.add(_eintrag(e) or e.strip())
    return out


def _schluessel(host, port):
    """Formen von Host und host:port, wie sie in echo_hosts stehen koennen."""
    h = _eintrag(f"[{host}]" if ":" in str(host) else str(host)) or str(host)
    return h, f"{h}:{port}"


def admin_frei(host, port, liste=None):
    """Interne Controller-Adresse freigegeben? NUR echo_hosts (nicht allow_private_hosts/allowed_hosts)."""
    hs = freigaben() if liste is None else liste
    return any(k in hs for k in _schluessel(host, port))


def _ziel_ok(scheme, host, port, ip, liste=None):
    """Regeln wie die HA-Anbindung, aber mit der eigenen Liste -> None (erlaubt) | "ziel" | "intern" (Freigabe in
    echo_hosts fehlt) | "http_oeffentlich"."""
    k = raum_ha.klasse(ip)
    if k == "nie":
        return "ziel"
    if k != "oeffentlich" and not admin_frei(host, port, liste):
        return "intern"
    if scheme == "http" and k != "privat":
        return "http_oeffentlich"
    return None


def ziel_pruefen(url, liste=None):
    """-> (url, scheme, host, port, ips) normalisiert und geprueft; EchoFehler sonst (Aufloesen wie raum_ha.ziel_pruefen,
    aber mit _ziel_ok dieses Moduls - die Sperre reservierter Ziele gilt fuer den Controller selbst nicht).
    liste: Freigaben statt echo_hosts (Formular: neue Liste und neue Adresse zusammen pruefen)."""
    try:
        url, _, host, port = raum_ha.url_zerlegen(url)
        scheme, host, port, ips = raum_ha.ziel_pruefen(url, ok=lambda sch, h, p, ip: _ziel_ok(sch, h, p, ip, liste))
    except raum_ha.HaFehler as ex:
        g = ex.grund
        if g == "intern":                                   # host/port stehen fest: url_zerlegen ging durch
            raise EchoFehler("intern", meldung=_schluessel(host, port)[1]) from None
        g = "http_oeffentlich" if g == "http_gemischt" else g
        raise EchoFehler(g if g in ("dns", "ziel", "http_oeffentlich") else "url") from None
    return url, scheme, host, port, ips[:8]


# --- Sperre fuer alle anderen Verbindungen (netguard.reserviert) -------------------------------------------------------
_esp_db = {"t": -1e9, "ports": frozenset()}
_esp_lock = threading.Lock()
ESP_DB_S = 30.0


def _sprachports():
    """Bekannte ESPHome-Ports: aus dem letzten Abgleich (alle Dots, auch wartende) und aus echo_geraet (gilt schon vor dem
    ersten Abgleich nach einem Neustart; hoechstens alle ESP_DB_S neu gelesen, Fehler -> letzter Stand)."""
    with _lock:
        ports = {g.get("esphome_port") for g in _stand["geraete"].values() if isinstance(g, dict)}
    jetzt = time.monotonic()
    if jetzt - _esp_db["t"] > ESP_DB_S and _esp_lock.acquire(blocking=False):
        try:
            _esp_db["t"] = jetzt
            with _db() as c:
                rows = c.execute("SELECT DISTINCT esphome_port FROM echo_geraet WHERE esphome_port IS NOT NULL").fetchall()
            _esp_db["ports"] = frozenset(int(r[0]) for r in rows if r and r[0])
        except Exception as ex:  # noqa: BLE001 - letzter Stand bleibt
            print(f"echo: Sprachports aus der Datenbank {type(ex).__name__}", flush=True)
        finally:
            _esp_lock.release()
    return {p for p in ports if isinstance(p, int)} | _esp_db["ports"]


def _eintrag_host(e):
    """Host-Teil eines (normalisierten) Eintrags ohne [] und Port."""
    m = _V6_RX.fullmatch(e)
    return m.group(1) if m else e.rsplit(":", 1)[0] if e.count(":") == 1 else e


def _ip_eintraege(liste):
    """IP-Literale aus echo_hosts (host bzw. [v6] mit oder ohne Port) - weitere Adressen desselben Controllers."""
    return [h for h in (_eintrag_host(e) for e in liste) if netguard.ip_formen(h)]


# Namen (Eintraege von echo_hosts und Host der Controller-Adresse): ALLE A- und AAAA-Adressen sind fuer die Sperre
# mit reserviert, damit ein Controller mit v4 und v6 mit einem Namen abgedeckt ist. Aufgeloest wird nie im Pfad einer
# Verbindung, sondern im Hintergrund (DNS_TTL_S, bei Fehler nach DNS_FEHLER_S neu); Fehler -> letzter Stand bleibt (nie
# weniger gesperrt als vorher). Das gilt nur fuer die Sperre - verbinden darf der Controller-Client weiter nur an die
# beim Speichern gepinnten Adressen (DNS-Rebinding).
DNS_TTL_S, DNS_FEHLER_S = 300.0, 60.0
_dns = {"ips": {}, "neu": {}, "lauf": set()}               # Name -> Menge IPs | Name -> naechster Versuch | in Arbeit
_dns_lock = threading.Lock()


def _aufloesen(name):
    """Alle Adressen eines Namens (v4 und v6) als Menge; OSError bei Fehler (ueberschreibbar im Test)."""
    return {i[4][0] for i in netguard.resolve(name, None, 3.0)}


def namen_auffrischen(namen):
    """Namen jetzt aufloesen (Hintergrund-Thread oder Test). Fehler: letzter Stand bleibt, Neuversuch spaeter."""
    for n in namen:
        try:
            ips = set(_aufloesen(n))
            dauer = DNS_TTL_S
        except Exception:  # noqa: BLE001 - OSError, Zeitlimit, Sandbox
            ips, dauer = None, DNS_FEHLER_S
        with _dns_lock:
            if ips:
                _dns["ips"][n] = ips
            _dns["neu"][n] = time.monotonic() + dauer
            _dns["lauf"].discard(n)


def _namen_ips(namen):
    """Bekannte Adressen der Namen (nur Stand, ohne DNS im Aufrufer); veraltete werden im Hintergrund erneuert."""
    jetzt = time.monotonic()
    faellig = []
    with _dns_lock:
        for n in namen:
            if _dns["neu"].get(n, 0) <= jetzt and n not in _dns["lauf"]:
                _dns["lauf"].add(n)
                faellig.append(n)
        out = set().union(*(_dns["ips"].get(n, ()) for n in namen)) if namen else set()
    if faellig:
        threading.Thread(target=namen_auffrischen, args=(faellig,), daemon=True, name="echo-dns").start()
    return out


def namen_von(liste, c=None):
    """Namen (keine IP-Literale) aus der Freigabe-Liste und dem Host der Controller-Adresse."""
    hs = [_eintrag_host(e) for e in liste]
    if c and c.get("url"):
        try:
            hs.append(raum_ha.url_zerlegen(c["url"])[2])
        except raum_ha.HaFehler:
            pass
    return sorted({h for h in hs if h and not netguard.ip_formen(h)})


def namen_stand(c=None):
    """Fuer die Admin-Anzeige: [(Name, [Adressen])] der Namen aus Liste und Controller-Adresse - nur der bekannte Stand
    (kein DNS beim Anzeigen); noch nicht aufgeloest = leere Liste."""
    c = cfg() if c is None else c
    try:
        namen = namen_von(freigaben(), c)
    except Exception:  # noqa: BLE001 - Anzeige bleibt benutzbar
        return []
    _namen_ips(namen)
    with _dns_lock:
        return [(n, sorted(_dns["ips"].get(n, ()))) for n in namen]


def adressen_von(name):
    """Fuer die Admin-Anzeige: Adressen, die ein Name ergibt (v4 und v6), sortiert; leer bei Fehler."""
    try:
        return sorted(_aufloesen(name))
    except Exception:  # noqa: BLE001
        return []


def reserviert(ip, port):
    """Fuer netguard: ist (ip, port) der Controller (API-Port der Adresse oder ein Sprachport) auf einer gepinnten Adresse
    bzw. einer IP aus echo_hosts? Ohne eingerichtete Adresse nichts. Einstellungen nicht lesbar (Datenbank weg) -> nichts
    reserviert: die Benutzer-Pruefungen (ip_ok) lesen dieselben Einstellungen und sperren dann selbst; so haengt z. B. ein
    Backup-Abruf mit fester Freigabe nicht an der Datenbank."""
    try:
        c = cfg()
        hs = freigaben()
    except Exception:  # noqa: BLE001
        return False
    if not c.get("url"):
        return False
    ips = set()
    for p in list(c.get("pinned") or ()) + _ip_eintraege(hs) + sorted(_namen_ips(namen_von(hs, c))):
        ips |= netguard.ip_formen(p)
    if not ips or not (netguard.ip_formen(ip) & ips):
        return False
    try:
        api_port = raum_ha.url_zerlegen(c["url"])[3]
    except raum_ha.HaFehler:
        api_port = None
    return port == api_port or port in _sprachports()


netguard.reserviert_setzen(reserviert)


def _teile(c):
    if not c.get("url") or not c.get("pinned"):
        raise EchoFehler("nicht_eingerichtet")
    try:
        _, scheme, host, port = raum_ha.url_zerlegen(c["url"])
    except raum_ha.HaFehler:
        raise EchoFehler("url") from None
    return scheme, host, port


def _pins(c):
    return {str(raum_ha._ip(p)) for p in c.get("pinned") or () if raum_ha._ip(p) is not None}


def _client(c):
    scheme, host, port = _teile(c)
    pins = _pins(c)

    def ip_ok(ip, h, p):
        a = raum_ha._ip(ip)
        return a is not None and str(a) in pins and str(h).lower().strip("[]") == host and int(p) == port and \
            _ziel_ok(scheme, host, port, str(a)) is None

    def nur_ziel(req):
        u = req.url
        if u.scheme != scheme or (u.host or "").lower() != host or (u.port or (443 if u.scheme == "https" else 80)) != port \
                or u.userinfo:
            raise httpx.UnsupportedProtocol("nicht erlaubt")

    return netguard.guarded_client(ip_ok, follow_redirects=False, trust_env=False, reserviert_ok=True,
                                   timeout=httpx.Timeout(ZEIT_LESEN, connect=ZEIT_VERBINDEN),
                                   event_hooks={"request": [nur_ziel]})


def _roh(cl, c, methode, pfad, body=None, tok=None):
    """Eine Anfrage -> (status, bytes). Nur Pfade dieses Moduls; Token nur im Kopf."""
    h = {"Accept": "application/json", "User-Agent": "Saga-Echo"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    ende = time.monotonic() + ZEIT_GESAMT
    try:
        with cl.stream(methode, c["url"] + pfad, headers=h, json=body) as r:
            if 300 <= r.status_code < 400:
                raise EchoFehler("weiterleitung", r.status_code)
            buf = bytearray()
            for teil in r.iter_bytes():
                buf += teil
                if len(buf) > GROESSE:
                    raise EchoFehler("zu_gross", r.status_code)
                if time.monotonic() > ende:
                    raise EchoFehler("zeit")
            return r.status_code, bytes(buf)
    except EchoFehler:
        raise
    except netguard.Blocked:
        raise EchoFehler(_sperre(c)) from None
    except httpx.TimeoutException:
        raise EchoFehler("zeit") from None
    except httpx.HTTPError as ex:
        if isinstance(ex.__cause__, netguard.Blocked) or isinstance(ex.__context__, netguard.Blocked):
            raise EchoFehler(_sperre(c)) from None
        raise EchoFehler("netz") from None


def frei(c=None):
    """Darf Saga jetzt zum Controller (mindestens eine gepinnte Adresse besteht die Netz-Regeln, mit Admin-Freigabe)?"""
    c = cfg() if c is None else c
    try:
        scheme, host, port = _teile(c)
    except EchoFehler:
        return False
    return any(_ziel_ok(scheme, host, port, ip) is None for ip in _pins(c))


def _sperre(c):
    """netguard hat gesperrt (wie raum_ha._netz_sperre): Freigabe fehlt/entzogen -> netz_gesperrt, sonst hat sich die
    Aufloesung geaendert -> netz_adresse."""
    try:
        return "netz_adresse" if frei(c) else "netz_gesperrt"
    except Exception:  # noqa: BLE001 - Einstellungen nicht lesbar: im Zweifel der Hinweis auf die Freigabe
        return "netz_gesperrt"


def _json(b):
    try:
        return json.loads(b) if b else None
    except ValueError:
        return None


def _fuer(c):
    """Schluessel der Sitzung: neue Adresse, neues Konto oder Passwort -> neu anmelden."""
    return hashlib.sha256(json.dumps([c.get("url"), c.get("konto"), c.get("passwort"), sorted(c.get("pinned") or [])])
                          .encode()).hexdigest()


def _login(cl, c):
    st, b = _roh(cl, c, "POST", "/api/auth/login", {"username": c.get("konto") or "", "password": c.get("passwort") or ""})
    d = _json(b) or {}
    if st == 401 or st == 400:
        raise EchoFehler("anmeldung", st, str(d.get("code") or ""))
    if st != 200 or not isinstance(d.get("token"), str) or not d["token"]:
        raise EchoFehler("controller", st, str(d.get("code") or ""))
    return d["token"], str(d.get("role") or "")


def anfrage(methode, pfad, body=None, c=None):
    """Synchron (Threadpool): eine Anfrage mit Sitzung -> (status, json|None). Bei 401 einmal neu anmelden."""
    c = cfg() if c is None else c
    if not eingerichtet(c):
        raise EchoFehler("nicht_eingerichtet")
    fuer = _fuer(c)
    with _client(c) as cl:
        for versuch in (0, 1):
            with _lock:
                tok = _sitzung["tok"] if _sitzung["fuer"] == fuer else None
            if tok is None:
                tok, rolle = _login(cl, c)
                with _lock:
                    _sitzung.update(tok=tok, fuer=fuer, rolle=rolle)
                    _stand["rolle"] = rolle
            st, b = _roh(cl, c, methode, pfad, body, tok)
            if st == 401 and versuch == 0:
                with _lock:
                    if _sitzung["tok"] == tok:
                        _sitzung.update(tok=None)
                continue
            d = _json(b)
            if st == 403 and isinstance(d, dict) and d.get("code") == "forbidden":
                raise EchoFehler("rechte", st, "forbidden")
            return st, d
    raise EchoFehler("anmeldung", 401)


def pruefen(st, d, ok=(200,)):
    """Antwort -> Daten; sonst EchoFehler("controller", status, code des Controllers)."""
    if st in ok:
        return d
    code = str(d.get("code") or "") if isinstance(d, dict) else ""
    raise EchoFehler("controller", st, code[:60])


def geraete_pfad(device_id, rest=""):
    if not isinstance(device_id, str) or not GERAET_RX.fullmatch(device_id):
        raise EchoFehler("controller", 404, "device_not_found")
    return f"/api/devices/{device_id}{rest}"


def token_fuer_ereignisse():
    """Sitzungs-Token fuer WS /api/events (synchron; meldet sich bei Bedarf an)."""
    anfrage("GET", "/api/auth/me")
    with _lock:
        return _sitzung["tok"]


def abmelden():
    with _lock:
        _sitzung.update(tok=None, fuer=None, rolle=None)


# --- Stand (Zwischenspeicher der Geraeteliste) -------------------------------------------------------------------------
def _kurz(d):
    """Was Saga aus merge_device braucht (alles andere bleibt beim Controller)."""
    if not isinstance(d, dict) or not isinstance(d.get("device_id"), str) or not GERAET_RX.fullmatch(d["device_id"]):
        return None
    vs = d.get("voiceSatellite") if isinstance(d.get("voiceSatellite"), dict) else None
    cfgv = d.get("config") if isinstance(d.get("config"), dict) else {}
    port = d.get("esphome_port")
    return {"device_id": d["device_id"], "label": d.get("label") if isinstance(d.get("label"), str) else "",
            "approved": bool(d.get("approved")), "connected": bool(d.get("connected")),
            "ip": d.get("ip") if isinstance(d.get("ip"), str) else "",
            "firmware": d.get("firmware_ver") if isinstance(d.get("firmware_ver"), str) else "",
            "esphome_port": port if isinstance(port, int) and 0 < port < 65536 else None,
            "last_seen": d.get("last_seen") if isinstance(d.get("last_seen"), (int, float)) else None,
            "first_seen": d.get("first_seen") if isinstance(d.get("first_seen"), (int, float)) else None,
            "tls": bool(d.get("linkTls")), "kopplung_angefragt": bool(d.get("pairRequest")),
            "sprachclient": bool(vs and vs.get("haConnected")),
            "kann": {"sendspin": bool(d.get("sendspinCapable")), "koppeln": bool(d.get("pairingCapable")),
                     "identify": bool(d.get("identifyCapable")), "lokal_hoeren": bool(d.get("owwLocalCapable"))},
            "sendspin": bool(cfgv.get("sendspinEnabled")), "lautstaerke": d.get("volume")
            if isinstance(d.get("volume"), (int, float)) else None}


def abgleichen():
    """GET /api/devices -> Stand; danach die Hooks (synchron, Threadpool). Fehler stehen in _stand["fehler"]."""
    try:
        st, d = anfrage("GET", "/api/devices")
        liste = pruefen(st, d)
        if not isinstance(liste, list):
            raise EchoFehler("controller", st, "antwort")
        geraete = {}
        for x in liste[:500]:
            k = _kurz(x)
            if k:
                geraete[k["device_id"]] = k
        with _lock:
            _stand.update(geraete=geraete, zeit=time.time(), fehler=None, version=_stand["version"] + 1)
    except EchoFehler as ex:
        with _lock:
            _stand.update(fehler={"grund": ex.grund, "status": ex.status, "code": ex.code}, zeit=time.time())
            geraete = None
        print(f"echo: Abgleich {ex.grund} {ex.status or ''} {ex.code}".rstrip(), flush=True)
    for fn in list(_hooks):
        try:
            fn(geraete)
        except Exception as ex:  # noqa: BLE001 - ein Hook haelt die anderen nicht auf
            print(f"echo: Hook {getattr(fn, '__name__', '?')}: {type(ex).__name__}", flush=True)
    return geraete


def stand(frisch=False):
    """-> (geraete dict|None, fehler|None, rolle). frisch: neu holen, wenn aelter als FRISCH_S."""
    with _lock:
        alt = time.time() - _stand["zeit"]
    if frisch and alt > FRISCH_S and eingerichtet():
        abgleichen()
    with _lock:
        g = dict(_stand["geraete"]) if _stand["fehler"] is None else None
        return g, _stand["fehler"], _stand["rolle"]


def geraet(device_id):
    with _lock:
        return dict(_stand["geraete"].get(device_id) or {}) or None


def bei_abgleich(fn):
    if fn not in _hooks:
        _hooks.append(fn)


def wecken():
    """Bald neu abgleichen (aus jedem Thread)."""
    if _loop is not None and _wecker is not None:
        with contextlib.suppress(RuntimeError):
            _loop.call_soon_threadsafe(_wecker.set)


def reset():
    """Tests/Admin: Sitzung und Stand vergessen (neue Einstellung)."""
    abmelden()
    with _lock:
        _stand.update(geraete={}, zeit=0.0, fehler=None, rolle=None)
    wecken()


# --- Hintergrund: Abgleich + Ereignisse ----------------------------------------------------------------------------------
async def _ereignisse(c):
    """WS /api/events (Token in der Abfrage, wie der Controller es fuer API-Clients vorsieht). Verbindung nur an eine
    gepinnte Adresse (eigener Socket). Jedes Ereignis weckt den Abgleich (entprellt)."""
    from websockets.asyncio.client import connect
    scheme, host, port = _teile(c)
    tok = await asyncio.to_thread(token_fuer_ereignisse)
    if not tok:
        raise EchoFehler("anmeldung")
    pins = [ip for ip in sorted(_pins(c)) if _ziel_ok(scheme, host, port, ip) is None]
    if not pins:
        raise EchoFehler("netz_gesperrt")
    sock = None
    for ip in pins:
        try:
            fam = socket.AF_INET6 if ipaddress.ip_address(ip).version == 6 else socket.AF_INET
            s = socket.socket(fam, socket.SOCK_STREAM)
            s.setblocking(False)
            await asyncio.wait_for(asyncio.get_running_loop().sock_connect(s, (ip, port)), ZEIT_VERBINDEN)
            sock = s
            break
        except (OSError, asyncio.TimeoutError):
            with contextlib.suppress(Exception):
                s.close()
    if sock is None:
        raise EchoFehler("netz")
    ws_url = ("wss" if scheme == "https" else "ws") + f"://{host}:{port}/api/events?token={tok}"
    kw = {"sock": sock, "max_size": GROESSE, "open_timeout": ZEIT_VERBINDEN, "ping_interval": 20, "ping_timeout": 20,
          "user_agent_header": "Saga-Echo", "proxy": None}
    if scheme == "https":
        kw["server_hostname"] = host
    async with connect(ws_url, **kw) as ws:
        with _lock:
            _stand["ereignisse"] = True
        try:
            naechste = 0.0
            async for msg in ws:
                if time.monotonic() > naechste:         # Freigabe entzogen? (hoechstens alle 5 s; Einstellung zwischengespeichert)
                    naechste = time.monotonic() + 5.0
                    if not frei():
                        raise EchoFehler("netz_gesperrt")
                try:
                    ev = json.loads(msg)
                except (ValueError, TypeError):
                    continue
                if isinstance(ev, dict) and isinstance(ev.get("type"), str) and \
                        ev["type"] in ("snapshot", "device_pending", "device_pair_request", "device_approved",
                                       "device_update", "device_deleted", "device_connected", "device_disconnected"):
                    if ev["type"] != "device_update" or _wichtig(ev):
                        _wecker.set()
        finally:
            with _lock:
                _stand["ereignisse"] = False


def _wichtig(ev):
    """device_update kommt oft (Pegel, Status); abgleichen nur bei Feldern, die Saga zeigt oder braucht."""
    s = ev.get("state") if isinstance(ev.get("state"), dict) else {}
    return bool({"label", "config", "connected", "firmware_ver", "approved", "esphome_port"} & set(s))


async def _ereignis_lauf():
    pause = 1.0
    while True:
        c = cfg()
        if not eingerichtet(c):
            await asyncio.sleep(5)
            continue
        t0 = time.monotonic()
        try:
            await _ereignisse(c)
        except asyncio.CancelledError:
            raise
        except EchoFehler as ex:
            print(f"echo: Ereignisse {ex.grund}", flush=True)
        except Exception as ex:  # noqa: BLE001 - nie die URL (Token) ausgeben
            print(f"echo: Ereignisse {type(ex).__name__}", flush=True)
        pause = 1.0 if time.monotonic() - t0 > 60 else min(EREIGNIS_PAUSE_MAX, pause * 2)
        await asyncio.sleep(pause)


async def _abgleich_lauf():
    while True:
        if eingerichtet():
            try:
                await asyncio.to_thread(abgleichen)
            except Exception as ex:  # noqa: BLE001
                print(f"echo: Abgleich {type(ex).__name__}", flush=True)
        try:
            await asyncio.wait_for(_wecker.wait(), ABGLEICH_S)
            await asyncio.sleep(0.3)                    # Ereignisse buendeln
        except asyncio.TimeoutError:
            pass
        _wecker.clear()


_tasks = []
MERKER = "echo_hosts_eigen"             # auth.DEFAULTS: Uebergang auf die eigene Liste (uebernahme) schon gelaufen
MERKER_ALT = "echo_hosts_geprueft"      # erste Uebernahme (Controller-Adresse nach allowed_hosts) - gesetzt = lief schon


def _ohne_eintrag(text, eintrag):
    """Komma-Liste ohne genau diesen Eintrag (Gross/klein egal) -> (neuer Text, entfernt?). Andere Eintraege bleiben, auch
    solche mit demselben Host oder einem laengeren Port."""
    teile = [e for e in re.split(r"[,\s]+", text or "") if e]
    rest = [e for e in teile if e.lower() != eintrag.lower()]
    return ", ".join(rest), len(rest) != len(teile)


def uebernahme():
    """Uebergang auf die eigene Freigabe-Liste (einmal je Installation, aus start()):
    1. steht eine Controller-Adresse mit internen gepinnten Adressen in der Einstellung, kommt "host:port" nach echo_hosts
       (falls Host bzw. host:port dort noch fehlen) - sonst waeren Verwaltung, Ereignisse und Sprache nach dem Update
       gesperrt, denn allowed_hosts/allow_private_hosts gelten fuer den Controller nicht mehr;
    2. genau "host:port" der Adresse verschwindet aus allowed_hosts (die erste Uebernahme hatte ihn dort eingetragen; auch
       von Hand eingetragen gab er nur Benutzer-Verbindungen den Controller frei, und die sind jetzt gesperrt). Ein nackter
       Host und alle anderen Eintraege bleiben.
    Gilt fuer Server, auf denen die erste Uebernahme schon lief, und fuer Spruenge von davor. Danach (und bei jeder neuen
    Installation) nie wieder: der Merker bleibt, auch wenn der Admin die Eintraege spaeter aendert.
    -> {"echo_hosts": eingetragen|None, "allowed_hosts": entfernt|None} oder None (Merker stand schon)."""
    s = auth.settings(fresh=True)
    if s.get(MERKER):
        return None
    c = s.get(KEY) or {}
    out = {"echo_hosts": None, "allowed_hosts": None}
    if c.get("url"):
        try:
            _, scheme, host, port = raum_ha.url_zerlegen(c["url"])
        except raum_ha.HaFehler:
            scheme = None
        if scheme:
            liste = freigaben(s.get(FREIGABE) or "")
            if any(raum_ha.klasse(ip) not in ("nie", "oeffentlich") for ip in _pins(c)) and not admin_frei(host, port, liste):
                neu = _schluessel(host, port)[1]
                alt = (s.get(FREIGABE) or "").strip().rstrip(",").strip()
                auth.save_setting(FREIGABE, f"{alt}, {neu}" if alt else neu)
                out["echo_hosts"] = neu
            weg = f"{host}:{port}"                      # Form der ersten Uebernahme (auch bei IPv6 ohne Klammern)
            rest, entfernt = _ohne_eintrag(s.get("allowed_hosts") or "", weg)
            if entfernt:
                auth.save_setting("allowed_hosts", rest)
                out["allowed_hosts"] = weg
    if out["echo_hosts"] or out["allowed_hosts"]:
        print(f"echo: Uebernahme Controller-Freigabe - eingetragen unter Freigegebene Controller-Adressen (echo_hosts): "
              f"{out['echo_hosts'] or '-'}; entfernt aus Freigegebene interne Hosts (allowed_hosts): {out['allowed_hosts'] or '-'} "
              "- allowed_hosts/allow_private_hosts geben den Controller nicht mehr frei, Benutzer-Verbindungen zum Controller "
              "sind gesperrt", flush=True)
    auth.save_setting(MERKER, True)
    if not s.get(MERKER_ALT):
        auth.save_setting(MERKER_ALT, True)
    return out


def start():
    """Aus dem lifespan von app.py: Abgleich und Ereignisse im Hintergrund (laufen leer, solange nichts eingerichtet ist)."""
    global _wecker, _loop
    try:
        uebernahme()
    except Exception as ex:  # noqa: BLE001 - der Start darf daran nicht scheitern (naechster Start versucht es wieder)
        print(f"echo: Uebernahme der Freigabe {type(ex).__name__}", flush=True)
    _loop = asyncio.get_running_loop()
    _wecker = asyncio.Event()
    _tasks.append(asyncio.create_task(_abgleich_lauf()))
    _tasks.append(asyncio.create_task(_ereignis_lauf()))


def stop():
    for t in _tasks:
        t.cancel()
    _tasks.clear()


# --- Admin (admin.py) ----------------------------------------------------------------------------------------------------
def basis_ton(c=None):
    """Adresse, unter der der Controller die Antworten holt (ohne Schraegstrich am Ende)."""
    from saga.core import BASE_URL
    c = cfg() if c is None else c
    return (c.get("ton_basis") or "").strip().rstrip("/") or BASE_URL


def admin_ansicht():
    c = cfg()
    with _lock:
        st = {"fehler": _stand["fehler"], "rolle": _stand["rolle"], "ereignisse": _stand["ereignisse"],
              "anzahl": len(_stand["geraete"]), "zeit": _stand["zeit"]}
    f = st["fehler"]
    st["meldung"] = meldung(EchoFehler(f["grund"], f.get("status"), f.get("code") or "")) if f else ""
    return {"url": c.get("url") or "", "konto": c.get("konto") or "", "hat_passwort": bool(c.get("passwort")),
            "pinned": list(c.get("pinned") or []), "ton_basis": c.get("ton_basis") or "", "ton_basis_std": basis_ton({}),
            "hosts": auth.settings().get(FREIGABE) or "", "namen": namen_stand(c),
            "eingerichtet": eingerichtet(c), "stand": st}


def admin_speichern(url, konto, passwort, loeschen=False, ton_basis="", hosts=None):
    """Formular speichern -> verschoben (bool) oder EchoFehler. Neue Adresse ohne neues Passwort: das alte geht nicht mit
    (2649). hosts: Text des Felds "Freigegebene Controller-Adressen" (None = echo_hosts bleibt); die Adresse wird gegen
    die NEUE Liste geprueft, gespeichert wird beides nur, wenn alles passt (nichts halb)."""
    cur = auth.settings(fresh=True).get(KEY) or {}
    url = (url or "").strip()
    liste = None
    if hosts is not None:
        hosts, schlecht = freigaben_text(hosts)
        if schlecht:
            raise EchoFehler("freigaben", meldung=", ".join(schlecht[:5]))
        liste = freigaben(hosts)
    pins = []
    if url:
        url, _, _, _, pins = ziel_pruefen(url, liste)
    tb = (ton_basis or "").strip().rstrip("/")
    if tb:
        try:
            _, sch, _, _ = raum_ha.url_zerlegen(tb)
        except raum_ha.HaFehler:
            raise EchoFehler("ton_basis") from None
        if sch != "https":
            raise EchoFehler("ton_basis")
    verschoben = auth.secret_moved(passwort, [url], cur.get("passwort") or "", [cur.get("url") or ""], loeschen)
    v = {"url": url, "konto": (konto or "").strip()[:100], "passwort": "" if (loeschen or verschoben) else (passwort or ""),
         "pinned": pins, "ton_basis": tb}
    clear = ("passwort",) if (loeschen or verschoben) else ()
    if hosts is not None:
        auth.save_setting(FREIGABE, hosts)
    auth.save_setting(KEY, v, clear=clear)
    reset()
    with contextlib.suppress(Exception):                    # Anzeige und Sperre kennen die Adressen der Namen sofort
        namen_auffrischen(namen_von(freigaben(), v))
    return verschoben


def admin_testen():
    """Neu aufloesen und pinnen, anmelden, Geraete zaehlen -> {ok, rolle, anzahl, ...} oder EchoFehler."""
    c = dict(auth.settings(fresh=True).get(KEY) or {})
    if not c.get("url"):
        raise EchoFehler("nicht_eingerichtet")
    url, _, _, _, pins = ziel_pruefen(c["url"])
    if sorted(pins) != sorted(c.get("pinned") or []):
        auth.save_setting(KEY, dict(c, url=url, pinned=pins, passwort=""))     # leer = Passwort behalten (gleiche Adresse)
        c = dict(auth.settings(fresh=True).get(KEY) or {})
    abmelden()
    st, d = anfrage("GET", "/api/devices", c=c)
    liste = pruefen(st, d)
    with _lock:
        rolle = _stand["rolle"]
    abgleichen()
    return {"ok": True, "rolle": rolle, "anzahl": len(liste) if isinstance(liste, list) else 0,
            "wartend": sum(1 for x in liste if isinstance(x, dict) and not x.get("approved")) if isinstance(liste, list) else 0,
            "pinned": pins}


def meldung(ex):
    """Kurzer Satz zu einem EchoFehler (Sprache der Anfrage)."""
    from saga.core import t
    g = ex.grund if isinstance(ex, EchoFehler) else "netz"
    if g == "nicht_eingerichtet":
        return t("Der EchoMuse-Controller ist nicht eingerichtet.")
    if g == "url":
        return t("Die Adresse ist ungültig. Erwartet: http(s)://host[:port] ohne Pfad.")
    if g == "ton_basis":
        return t("Die Adresse für den Antwort-Ton muss mit https:// beginnen und darf keinen Pfad haben.")
    if g == "dns":
        return t("Der Name des Controllers lässt sich nicht auflösen.")
    if g == "ziel":
        return t("Diese Adresse ist als Ziel nicht erlaubt.")
    if g == "http_oeffentlich":
        return t("Unverschlüsseltes http geht nur zu Adressen im eigenen Netz.")
    if g == "freigaben":
        return t("Ungültige Einträge unter „Freigegebene Controller-Adressen“: {liste}", liste=ex.meldung if isinstance(ex, EchoFehler) else "")
    if g == "intern" and isinstance(ex, EchoFehler) and ex.meldung:
        return t("Der Controller liegt im internen Netz. Trag „{ziel}“ unter „Freigegebene Controller-Adressen“ ein (hier im Formular) und speichere noch einmal.",
                 ziel=ex.meldung)
    if g in ("intern", "netz_gesperrt"):
        return t("Der Controller liegt im internen Netz und ist nicht freigegeben. Freigeben unter Admin › KI-Assistent › Echo-Dots › Freigegebene Controller-Adressen.")
    if g in ("netz", "netz_adresse"):
        return t("Der Controller ist nicht erreichbar.")
    if g == "zeit":
        return t("Der Controller antwortet nicht rechtzeitig.")
    if g == "weiterleitung":
        return t("Der Controller leitet um – Weiterleitungen sind nicht erlaubt.")
    if g == "zu_gross":
        return t("Die Antwort des Controllers ist zu groß.")
    if g == "anmeldung":
        return t("Anmeldung am Controller fehlgeschlagen: Konto oder Passwort stimmt nicht.")
    if g == "rechte":
        return t("Das Controller-Konto hat keine Admin-Rechte.")
    code = ex.code if isinstance(ex, EchoFehler) else ""
    texte = {"device_offline": t("Der Echo ist gerade nicht verbunden."),
             "device_not_found": t("Der Controller kennt dieses Gerät nicht (mehr)."),
             "already_approved": t("Dieses Gerät ist schon freigegeben."),
             "no_pair_request": t("Der Echo hat nicht um Kopplung gebeten. Aktionstaste 5 Sekunden halten, dann hier bestätigen."),
             "duplicate_label": t("Ein anderer Echo heißt schon so."),
             "invalid_label": t("Dieser Name geht beim Controller nicht (höchstens 32 Zeichen, mindestens ein Buchstabe oder eine Ziffer)."),
             "unsupported": t("Die Firmware dieses Echos kann das nicht."),
             "sendspin_off": t("Sendspin ist für diesen Echo aus."),
             "timeout": t("Der Echo hat nicht rechtzeitig geantwortet."),
             "tls_unavailable": t("Beim Controller ist TLS für Geräte nicht aktiv."),
             "would_drop_keys": t("Der Controller hat die Änderung abgelehnt (sie hätte andere Einstellungen gelöscht)."),
             "bad_config_value": t("Der Controller hat einen Wert abgelehnt.")}
    if code in texte:
        return texte[code]
    st = ex.status if isinstance(ex, EchoFehler) else None
    return t("Der Controller hat die Anfrage abgelehnt ({code}).", code=code or st or "?")
