"""Echo-Dots ueber den EchoMuse-Controller (Bugs-DB 3254, E1; Konzept "Saga als EchoMuse-Controller" Abschnitt 13.5).

Saga bindet einen EchoMuse-Controller ein wie Home Assistant: HTTP-API fuer die Verwaltung (dieses Modul), ESPHome-Ports
fuer die Sprache (saga/echo_sprache.py). Der Controller bleibt ein eigenes System; Saga oeffnet keine Ports.

Admin-Einstellung "echo" (auth.DEFAULTS, Admin > Raumgeraete > EchoMuse-Controller):
  url       Basisadresse http(s)://host[:port] ohne Pfad (Standard des Controllers: http://<host>:8768)
  konto     Benutzername eines eigenen Controller-Kontos mit Rolle admin (Freigabe, Kopplung, Config verlangen admin)
  passwort  verschluesselt (auth.SECRET_FIELDS), nie in Antworten, Formularen oder Logs; leeres Feld = behalten - aber
            nie an eine geaenderte Adresse (auth.secret_moved, Bugs-DB 2649)
  pinned    beim Speichern/Testen aufgeloeste Adressen; jede Verbindung geht nur dorthin (netguard, gegen DNS-Rebinding)
  ton_basis Adresse, unter der der Controller die Antworten bei Saga holt (leer = BASE_URL), saga/echo_ton.py
Netz-Regeln (dieselben wie die HA-Anbindung, saga/raum_ha.py _ziel_ok/admin_frei - beim Speichern, beim Test und bei
JEDER Verbindung: HTTP ueber ip_ok des netguard-Clients, Ereignis-WebSocket und ESPHome-Sprachports vor dem Verbinden):
nie Multicast/unspezifiziert; interne Adressen (alles ausser oeffentlich) nur mit Admin-Freigabe wie Kalender/Immich/HA:
allow_private_hosts oder der Host bzw. "host:port" der Controller-Adresse in allowed_hosts (Admin > Allgemein >
Freigegebene interne Hosts) - einheitliche Regel, Schutz auch bei gekaperter Admin-Sitzung; http nur, wenn ALLE Adressen
privat sind (der Controller spricht nur http - Risiko im Konzept 13.9/2); keine Weiterleitungen, keine Proxys aus der
Umgebung, Groessen- und Zeitlimits.
ESPHome-Ports (saga/echo_sprache.py, je Dot ein eigener Port ab 16001, vom Controller vergeben): es gilt die Freigabe der
Controller-Adresse (Host oder host:port der Adresse oben) fuer dieselbe gepinnte IP. Bewusst KEIN nackter Host als Pflicht:
allowed_hosts gilt auch fuer die Verbindungen aller Benutzer (Kalender, Immich, HA), ein nackter Host gaebe ihnen jeden Port
des Controllers frei; die Sprachports kommen aus der angemeldeten Controller-API und gehen nur an die gepinnte IP.
Entzogene Freigabe: HTTP und Ereignisse sofort, Sprachverbindungen beim naechsten Abgleich (echo_sprache._planen).
Uebergang (uebernahme, einmal beim Start): eine vor dieser Regel gespeicherte interne Controller-Adresse ohne Freigabe kommt
als "host:port" in allowed_hosts (Logzeile), damit ein Update den Dot nicht abschaltet; Merker echo_hosts_geprueft
(auth.DEFAULTS) - danach nie wieder, auch nicht nach Entfernen des Eintrags.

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
def _ziel_ok(scheme, host, port, ip):
    """Wie die HA-Anbindung -> None (erlaubt) | "ziel" | "intern" (Admin-Freigabe fehlt) | "http_oeffentlich"."""
    return raum_ha._ziel_ok(scheme, host, port, ip)


def ziel_pruefen(url):
    """-> (url, scheme, host, port, ips) normalisiert und geprueft; EchoFehler sonst (Regeln von raum_ha.ziel_pruefen)."""
    try:
        url, _, host, port = raum_ha.url_zerlegen(url)
        scheme, host, port, ips = raum_ha.ziel_pruefen(url)
    except raum_ha.HaFehler as ex:
        g = ex.grund
        if g == "intern":                                   # host/port stehen fest: url_zerlegen ging durch
            raise EchoFehler("intern", meldung=f"{host}:{port}") from None
        g = "http_oeffentlich" if g == "http_gemischt" else g
        raise EchoFehler(g if g in ("dns", "ziel", "http_oeffentlich") else "url") from None
    return url, scheme, host, port, ips[:8]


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

    return netguard.guarded_client(ip_ok, follow_redirects=False, trust_env=False,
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
MERKER = "echo_hosts_geprueft"          # auth.DEFAULTS: Uebergang (uebernahme) schon gelaufen


def _mit_freigabe_ok(scheme, ip):
    """Waere diese gepinnte Adresse mit Admin-Freigabe erlaubt (nur die Freigabe fehlt)?"""
    k = raum_ha.klasse(ip)
    return k not in ("nie", "oeffentlich") and not (scheme == "http" and k != "privat")


def uebernahme():
    """Uebergang auf die einheitliche Regel (einmal je Installation, aus start()): steht schon eine interne Controller-Adresse
    ohne Freigabe in der Einstellung (gespeichert, als der Admin-Eintrag noch genuegte), kommt "host:port" der Adresse in
    allowed_hosts - sonst waeren Verwaltung, Ereignisse und Sprache nach dem Update sofort gesperrt. Danach (und bei jeder
    neuen Installation) nie wieder: der Merker bleibt, auch wenn der Admin den Eintrag spaeter entfernt.
    -> eingetragenes "host:port" oder None."""
    s = auth.settings(fresh=True)
    if s.get(MERKER):
        return None
    c = s.get(KEY) or {}
    neu = None
    if c.get("url") and c.get("pinned"):
        try:
            scheme, host, port = _teile(c)
        except EchoFehler:
            scheme = None
        if scheme and not frei(c) and any(_mit_freigabe_ok(scheme, ip) for ip in _pins(c)):
            neu = f"{host}:{port}"
            alt = (s.get("allowed_hosts") or "").strip().rstrip(",").strip()
            auth.save_setting("allowed_hosts", f"{alt}, {neu}" if alt else neu)
            print(f"echo: Controller-Adresse {neu} einmalig unter Freigegebene interne Hosts (allowed_hosts) eingetragen - "
                  "interne Adressen brauchen jetzt dieselbe Freigabe wie Kalender/Immich/HA", flush=True)
    auth.save_setting(MERKER, True)
    return neu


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
            "eingerichtet": eingerichtet(c), "stand": st}


def admin_speichern(url, konto, passwort, loeschen=False, ton_basis=""):
    """Formular speichern -> None oder EchoFehler. Neue Adresse ohne neues Passwort: das alte geht nicht mit (2649)."""
    cur = auth.settings(fresh=True).get(KEY) or {}
    url = (url or "").strip()
    pins = []
    if url:
        url, _, _, _, pins = ziel_pruefen(url)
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
    auth.save_setting(KEY, v, clear=clear)
    reset()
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
    if g == "intern" and isinstance(ex, EchoFehler) and ex.meldung:
        return t("Der Controller liegt im internen Netz. Gib ihn zuerst frei: Admin › Allgemein › Freigegebene interne Hosts („{ziel}“ oder nur der Host).",
                 ziel=ex.meldung)
    if g in ("intern", "netz_gesperrt"):
        return t("Der Controller liegt im internen Netz und ist nicht freigegeben. Freigeben unter Admin › Allgemein › Freigegebene interne Hosts.")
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
