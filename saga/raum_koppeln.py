"""Raumdisplay: Kopplung per QR mit Vergleichssymbolen (Bugs-DB 2957, Plan "Raumdisplay Stufe 1" Abschnitt 1.2).

Ablauf
  1. Das Display erzeugt ein Ed25519-Schluesselpaar (der private Schluessel bleibt auf dem Geraet) und ruft ohne Anmeldung
     POST /api/raum/v1/koppeln/start {pubkey, app_version} auf (Grenzen: START_PER_IP je Adresse - IPv6 je /64 - und
     START_PER_NET je IPv6-/48, beide in START_WINDOW s). Antwort: pid, code (6 Zeichen, TTL s gueltig, einmal
     einloesbar), abhol_geheimnis, challenge, link - bewusst OHNE Symbole (siehe 2.).
     Der QR-Code zeigt nur link = <BASE_URL>/raum/koppeln?c=<code> - kein Geheimnis.
  2. Display und Server berechnen die 4 Vergleichssymbole UNABHAENGIG voneinander aus pubkey und code (Spezifikation
     unten). PFLICHT fuer den Display-Client: die Symbole selbst aus dem EIGENEN Schluessel (dem, dessen privaten Teil es
     haelt) und dem Code aus der Antwort berechnen - nie vom Server uebernehmen. Nur so faellt am Handy auf, wenn auf dem
     Weg ein anderer pubkey eingesetzt wurde.
  3. Das Handy (Web, angemeldet, ggf. mit zweitem Faktor) oeffnet den Link: GET /raum/koppeln zeigt die Symbole aus dem
     GESPEICHERTEN pubkey sowie Name und Raum. Erst "Symbole stimmen - koppeln" loest den Code ein:
     POST /api/settings/raum/koppeln {code, name, raum} (Sitzung + X-Saga, Grenze auth.too_many Bereich raum_pair).
  4. Das Display fragt POST /api/raum/v1/koppeln/status {pid, abhol_geheimnis, challenge, signatur} ab. Nach dem
     Einloesen bekommt es EINMAL das sgr_-Token und den Namen des Kontos. Das Geraet (raum_device) und sein Token
     entstehen erst in diesem Moment (raum._anlegen, eine Transaktion mit dem Abholen) - der Klartext steht nie in der
     Datenbank, gespeichert ist nur sein Hash in raum_device.
  5. Das Display zeigt "Gekoppelt mit <Name>" und "Das bin ich nicht - trennen" (POST /api/raum/v1/entkoppeln, saga.raum).
     Hat jemand den Code abfotografiert und schneller in SEIN Konto eingeloest, sieht der echte Besitzer am Handy "Code
     schon benutzt".

Gespeichert (Tabelle raum_pair, Migration 50): code nur als HMAC (code_hash, Schluessel aus SECRET_KEY), abhol_geheimnis
nur als SHA-256, die Adresse nur als HMAC (ip_key bzw. net_key fuer das IPv6-/48, nur fuer die Grenzen). Zeilen verfallen KEEP s nach Ablauf.

Spezifikation fuer den Display-Client (saga-apps/raum, Ticket 10) - Version v1
  pubkey     Ed25519, die rohen 32 Byte des oeffentlichen Schluessels (RFC 8032), im JSON als Base64 (Standard oder URL-sicher,
             "=" optional).
  code       6 Zeichen aus ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ" (ohne 0, 1, I, L, O). Anzeige "K7Q-4MX" (Bindestrich
             nach dem dritten Zeichen, nur Anzeige); in Link, Hash und API immer ohne Bindestrich, Grossbuchstaben.
  Symbole    d = SHA-256( b"saga-raum-siegel|v1|" || pubkey (32 Byte) || code (6 Byte ASCII) )
             n = d als vorzeichenlose Ganzzahl, Big-Endian (256 Bit)
             rest = die 36 Motive in der festen Reihenfolge von saga.siegel.MOTIV_IDS:
               yggdrasil rabe drachenboot horn rune buch feder schriftrolle kerze laterne mond sonne nordlicht berg wald
               welle kompass karte schluessel schild hammer axt krone kristall trank feuer stern herz brief sanduhr zahnrad
               truhe server terminal katze teetasse
             4 Mal: i = n mod len(rest); n = n div len(rest); Symbol = rest[i]; rest[i] entfernen
             -> 4 verschiedene Motive in dieser Reihenfolge (36*35*34*33 = 1 413 720 Moeglichkeiten). Die Farbe hat keine
             Bedeutung; Web und Display zeigen FARBE (/siegel/<FARBE>/<motiv>.svg).
             Testvektor (tests/raumdisplay_koppeln.py): pubkey = d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a
             (RFC 8032, Test 1), code "K7Q4MX" -> d = 3a10f372b4339e316525957dfae626c969aded5942337198108d685723515d75,
             Symbole terminal, krone, welle, schild.
             Der Server waehlt den Code erst NACH dem pubkey: ein Angreifer, der den Start abfaengt und seinen Schluessel
             einsetzt, kann keinen Schluessel mit denselben Symbolen suchen.
             PFLICHT: Das Display berechnet die Symbole selbst aus seinem eigenen pubkey und dem Code; start liefert keine
             Symbole mit (Bugs-DB 2957, Pruefer). Uebernaehme der Client Symbole vom Server bzw. aus einer abgefangenen
             Antwort, zeigten Display und Handy auch bei vertauschtem pubkey dieselben.
  Signatur   Ed25519 ueber die UTF-8-Bytes von  "saga-raum-koppeln|v1|" + pid + "|" + challenge  (SIG_PREFIX), im JSON als
             Base64 (64 Byte). challenge kommt aus der letzten Antwort von start bzw. status (jede Antwort von status, auch
             die Ablehnung, bringt eine neue mit; eine Herausforderung gilt einmal).
  status     200 {status: "wartet" | "gekoppelt" | "abgeholt" | "abgelaufen" | "abgelehnt", challenge, ...} nur mit
             richtigem Geheimnis, gueltiger Herausforderung und Signatur. "gekoppelt" (einmal) bringt token (sgr_...),
             besitzer_name, name, raum; danach "abgeholt" ohne Token.
             Verlorene Antwort (2965): Hat sich das Display seit dem Abholen NOCH NIE gemeldet (kein einziger
             Aufruf unter /api/raum/v1/ mit dem Token, der last_seen setzt: hallo und jede Anfrage mit raum_device),
             bringt die naechste gueltige Abfrage (gleiche Nachweise) innerhalb von ABHOL_TTL (300 s) nach dem
             Abholen wieder {status: "gekoppelt", token, besitzer_name, name, raum, challenge} - mit einem NEUEN Token;
             das erste ist damit ungueltig (401 raum_entkoppelt). Das Display ersetzt sein gespeichertes Token durch
             das neue. Nach dem ersten Aufruf mit Token, nach Ablauf der Frist, bei gesperrtem, entkoppeltem oder nicht
             mehr freigegebenem Display gilt wieder "abgeholt" ohne Token. "abgelehnt": das einloesende Konto darf gerade kein
             Display koppeln (gesperrt, Admin-Schalter, Gruppe) - neu starten. Sonst 401 {code: "raum_koppeln_abgelehnt",
             challenge} - gleich fuer unbekannte pid, falsches Geheimnis, alte Herausforderung und falsche Signatur (kein
             Orakel). Ablauf am Display: einmal mit der neuen challenge wiederholen; erneut abgelehnt -> neu starten.
"""
import base64
import binascii
import hashlib
import hmac
import ipaddress
import secrets
import time
from urllib.parse import quote

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool

import auth
from db import connect as _db
from saga import mfa, mfa_gate, raum, siegel
from saga.core import BASE_URL, SECRET, _api_guard, _body, _session_user, _tok_hash, t, user_info

router = APIRouter()

ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"   # ohne 0/O, 1/I/L - am Display gut ablesbar
CODE_LEN = 6
TTL = 600                    # Code gilt 10 Minuten
ABHOL_TTL = 300              # nach dem Einloesen so lange abholbar
KEEP = 3600                  # Zeilen so lange nach Ablauf behalten ("abgelaufen" / "schon benutzt" statt "unbekannt")
START_PER_IP, START_WINDOW = 10, 600     # Starts je Adresse (IPv6: /64) und Zeitfenster
START_PER_NET = 50           # Starts je IPv6-/48 im selben Zeitfenster (ein Anschluss hat oft ein /48 mit vielen /64);
                             # IPv4 nur je Adresse
START_MAX_OPEN = 2000        # offene Kopplungen insgesamt (Schutz der Tabelle)
POLL_S = 3                   # empfohlener Abstand der Abfragen
FARBE = "smaragd"            # Farbe der Vergleichssymbole (ohne Bedeutung)
SYM_PREFIX = b"saga-raum-siegel|v1|"
SIG_PREFIX = "saga-raum-koppeln|v1|"
AREA = "raum_pair"           # auth.too_many: Fehlversuche beim Ansehen/Einloesen (je Konto und Adresse)
CODE_ABGELEHNT = "raum_koppeln_abgelehnt"    # status: unbekannt/falsch (401, ohne Orakel)
CODE_ZU_VIELE = "raum_zu_viele"              # 429
CODE_ANFRAGE = "raum_anfrage_ungueltig"      # 400
CODE_UNBEKANNT = "raum_code_unbekannt"       # Einloesen: 404
CODE_BENUTZT = "raum_code_benutzt"           # Einloesen: 409
CODE_ABGELAUFEN = "raum_code_abgelaufen"     # Einloesen: 410
_KEY = hashlib.sha256(b"saga-raum-koppeln/v1\0" + SECRET.encode()).digest()
_NOSTORE = {"Cache-Control": "no-store"}


# --- Bausteine -----------------------------------------------------------------------------------------------------
def norm_code(v):
    """Eingabe ('k7q-4mx', 'K7Q 4MX') -> 'K7Q4MX' oder '' (ungueltig)."""
    if not isinstance(v, str) or len(v) > 40:
        return ""
    s = "".join(v.split()).replace("-", "").upper()
    return s if len(s) == CODE_LEN and all(ch in ALPHABET for ch in s) else ""


def anzeige(code):
    return code[:3] + "-" + code[3:]


def link(code):
    return f"{BASE_URL}/raum/koppeln?c={code}"


def _hm(kind, v):
    return hmac.new(_KEY, f"{kind}|{v}".encode(), hashlib.sha256).hexdigest()


def _code_hash(code):
    return _hm("code", code)


def _ip_key(ip):
    return _hm("ip", auth.ip_bucket(ip))[:32]


def net48(ip):
    """IPv6 -> das /48-Netz als Text ('2001:db8:5::/48'); IPv4 (auch IPv4-mapped) und Unlesbares -> ''."""
    try:
        a = ipaddress.ip_address(str(ip or "").split("%")[0])
    except ValueError:
        return ""
    if a.version != 6 or a.ipv4_mapped:
        return ""
    return str(ipaddress.ip_network(f"{a}/48", strict=False))


def _net_key(ip):
    n = net48(ip)
    return _hm("net", n)[:32] if n else ""


def b64_bytes(v, n):
    """Base64 (Standard oder URL-sicher, '=' optional) mit genau n Byte -> bytes oder None."""
    if not isinstance(v, str) or not v or len(v) > 4 * n:
        return None
    s = v.strip().replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    try:
        raw = base64.b64decode(s, validate=True)
    except (binascii.Error, ValueError):
        return None
    return raw if len(raw) == n else None


def symbole(pub_raw, code):
    """Vergleichssymbole (Spezifikation im Modul-Docstring) -> 4 Motiv-IDs."""
    d = hashlib.sha256(SYM_PREFIX + pub_raw + code.encode("ascii")).digest()
    n = int.from_bytes(d, "big")
    rest = list(siegel.MOTIV_IDS)
    out = []
    for _ in range(4):
        n, i = divmod(n, len(rest))
        out.append(rest.pop(i))
    return out


def symbole_view(pub_raw, code):
    return [{"id": m, "name": siegel.motiv_label(m), "pfad": siegel.path_of(FARBE, m)} for m in symbole(pub_raw, code)]


def sig_text(pid, challenge):
    return SIG_PREFIX + pid + "|" + challenge


def _verify(pub_b64, sig_raw, msg):
    pub = b64_bytes(pub_b64, 32)
    if pub is None or sig_raw is None:
        return False
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(sig_raw, msg.encode("utf-8"))
        return True
    except (InvalidSignature, ValueError):
        return False


def _json(d, status=200, extra=None):
    return JSONResponse(d, status_code=status, headers=dict(_NOSTORE, **(extra or {})))


def _err(status, code, msg, **kw):
    return _json(dict({"error": msg, "code": code}, **kw), status, {"Retry-After": str(kw["retry_s"])} if "retry_s" in kw else None)


# --- 1. Start (Display, ohne Anmeldung) -----------------------------------------------------------------------------
def starten(b, ip):
    """-> (status, json). Legt eine offene Kopplung an (Grenze je Adresse und insgesamt)."""
    if raum.cfg().get("enabled") is not True:
        return 403, {"error": t("Raumdisplays sind auf diesem Server nicht eingeschaltet."), "code": raum.CODE_NICHT_ERLAUBT}
    pub = b64_bytes(b.get("pubkey"), 32)
    try:
        if pub is not None:
            Ed25519PublicKey.from_public_bytes(pub)
    except ValueError:
        pub = None
    if pub is None:
        return 400, {"error": t("ungültige Anfrage"), "code": CODE_ANFRAGE}
    ver = raum._line(b.get("app_version"), raum.VER_MAX)
    now, ipk, netk = time.time(), _ip_key(ip), _net_key(ip)
    with _db() as c, c:
        c.execute("DELETE FROM raum_pair WHERE expires < ?", (now - KEEP,))
        # die START_PER_IP-juengste Zeile der Adresse bzw. die START_PER_NET-juengste des /48 im Fenster: gibt es sie,
        # ist die Grenze erreicht (Wartezeit bis sie aus dem Fenster faellt)
        hit = [r[0] for r in (
            c.execute("SELECT created FROM raum_pair WHERE ip_key=? AND created>? ORDER BY created DESC LIMIT 1 OFFSET ?",
                      (ipk, now - START_WINDOW, START_PER_IP - 1)).fetchone(),
            c.execute("SELECT created FROM raum_pair WHERE net_key=? AND created>? ORDER BY created DESC LIMIT 1 OFFSET ?",
                      (netk, now - START_WINDOW, START_PER_NET - 1)).fetchone() if netk else None) if r]
        busy = c.execute("SELECT COUNT(*) FROM raum_pair WHERE eingeloest IS NULL AND expires>?", (now,)).fetchone()[0]
        if hit or busy >= START_MAX_OPEN:
            wait = max(1, int(max(hit) + START_WINDOW - now) + 1) if hit else 60
            return 429, {"error": t("Zu viele Anfragen – bitte kurz warten."), "code": CODE_ZU_VIELE, "retry_s": wait}
        pid, geheim, ch = secrets.token_urlsafe(18), secrets.token_urlsafe(32), secrets.token_urlsafe(24)
        for _ in range(8):                  # Code-Kollision (auch mit noch aufbewahrten Zeilen): neu wuerfeln
            code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))
            n = c.execute("INSERT INTO raum_pair (pid, code_hash, geheimnis_hash, pubkey, app_version, ip_key, net_key, challenge, "
                          "created, expires) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
                          (pid, _code_hash(code), _tok_hash(geheim), base64.b64encode(pub).decode(), ver, ipk, netk, ch, now,
                           now + TTL)).rowcount
            if n:
                break
        else:
            return 503, {"error": t("Gerade nicht möglich – bitte gleich noch einmal versuchen."), "code": CODE_ZU_VIELE, "retry_s": 5}
    return 200, {"pid": pid, "code": code, "code_anzeige": anzeige(code), "link": link(code), "abhol_geheimnis": geheim,
                 "challenge": ch, "expires_in": TTL, "expires_at": now + TTL, "poll_s": POLL_S,
                 "signatur": {"alg": "ed25519", "text": SIG_PREFIX + "{pid}|{challenge}"}}


@router.post("/api/raum/v1/koppeln/start")
async def api_start(request: Request):
    """Display startet eine Kopplung {pubkey, app_version} - ohne Anmeldung (siehe Modul-Docstring)."""
    b = await _body(request)
    if b is None:
        return _err(400, CODE_ANFRAGE, t("ungültige Anfrage"))
    st, d = await run_in_threadpool(starten, b, mfa.ip_of(request))
    return _json(d, st, {"Retry-After": str(d["retry_s"])} if "retry_s" in d else None)


# --- 4. Status und Abholen (Display, ohne Anmeldung, mit Geheimnis und Signatur) -----------------------------------
def _abgelehnt(ch=None):
    return 401, {"error": t("Kopplung unbekannt oder Anfrage ungültig – bitte am Display neu starten."), "code": CODE_ABGELEHNT,
                 "challenge": ch or secrets.token_urlsafe(24)}


def abholen(b):
    """-> (status, json). Prueft pid, Geheimnis, Herausforderung und Signatur; jede gepruefte Antwort bringt eine neue
    Herausforderung. Nach dem Einloesen: Geraet anlegen und das Token EINMAL ausliefern."""
    vals = [b.get(k) for k in ("pid", "abhol_geheimnis", "challenge", "signatur")]
    if not all(isinstance(x, str) and 0 < len(x) <= 200 for x in vals):
        return _abgelehnt()
    pid, geheim, ch, sig = vals
    with _db() as c:
        r = c.execute("SELECT geheimnis_hash, pubkey, challenge, expires, uid, name, raum, eingeloest, abgeholt, app_version, "
                      "device_id FROM raum_pair WHERE pid=?", (pid,)).fetchone()
    if not r or not hmac.compare_digest(r[0], _tok_hash(geheim)):
        return _abgelehnt()                     # zufaellige, nicht gespeicherte Herausforderung
    good = hmac.compare_digest(r[2].encode(), ch.encode()) and _verify(r[1], b64_bytes(sig, 64), sig_text(pid, ch))
    neu = secrets.token_urlsafe(24)
    with _db() as c, c:
        # Herausforderung einmal: nur wer die gespeicherte (r[2]) gesehen hat, ersetzt sie - gleichzeitige Abfragen
        # mit derselben gewinnt genau eine
        if not c.execute("UPDATE raum_pair SET challenge=? WHERE pid=? AND challenge=?", (neu, pid, r[2])).rowcount:
            cur = c.execute("SELECT challenge FROM raum_pair WHERE pid=?", (pid,)).fetchone()
            return _abgelehnt(cur[0] if cur else None)
    if not good:
        return _abgelehnt(neu)
    now = time.time()
    if r[8] is not None:
        return _nochmal(r, now, neu)
    if r[7] is None:
        if r[3] <= now:
            return 200, {"status": "abgelaufen", "challenge": neu}
        return 200, {"status": "wartet", "challenge": neu, "expires_in": max(0, int(r[3] - now)), "poll_s": POLL_S}
    if now > r[7] + ABHOL_TTL:
        return 200, {"status": "abgelaufen", "challenge": neu}
    uid = r[4]
    info = user_info(uid)
    if info is None or not raum.darf_koppeln(uid):
        return 200, {"status": "abgelehnt", "challenge": neu}
    with _db() as c, c:
        if not c.execute("UPDATE raum_pair SET abgeholt=? WHERE pid=? AND abgeholt IS NULL", (now, pid)).rowcount:
            return 200, {"status": "abgeholt", "challenge": neu}
        did, tok = raum._anlegen(c, uid, r[5], r[6], r[1], r[9])
        c.execute("UPDATE raum_pair SET device_id=? WHERE pid=?", (did, pid))
    print(f"raum: Display {did} gekoppelt", flush=True)
    return 200, {"status": "gekoppelt", "token": tok, "besitzer_name": info.get("name") or uid, "name": raum.anzeigename(raum._line(r[5], raum.NAME_MAX) or raum.STANDARD_NAME, r[6]),
                 "raum": r[6], "challenge": neu}


def _nochmal(r, now, neu):
    """Schon abgeholt (2965): Ging die Antwort mit dem Token verloren, bekommt das Display, das sich NOCH NIE gemeldet hat
    (raum_device.last_seen leer), innerhalb von ABHOL_TTL nach dem Abholen ein NEUES Token (Rotation, dieselbe Antwortform
    wie beim ersten Mal); das erste wird ungueltig. Die Nachweise (Geheimnis, Herausforderung, Signatur) hat abholen()
    schon geprueft. Gesperrte, entkoppelte oder nicht mehr freigegebene Displays: nie - dann wie bisher "abgeholt"."""
    ende = {"status": "abgeholt", "challenge": neu}
    if r[10] is None or now > r[8] + ABHOL_TTL:
        return 200, ende
    uid = r[4]
    info = user_info(uid)
    if info is None or not raum.darf_koppeln(uid):
        return 200, ende
    with _db() as c, c:
        tok = raum._rotieren(c, r[10], uid)
        if tok is None:
            return 200, ende
        d = c.execute("SELECT name, raum FROM raum_device WHERE id=?", (r[10],)).fetchone()
    print(f"raum: Display {r[10]} erneut abgeholt (Token erneuert)", flush=True)
    return 200, {"status": "gekoppelt", "token": tok, "besitzer_name": info.get("name") or uid, "name": raum.anzeigename(d[0] or raum.STANDARD_NAME, d[1]),
                 "raum": d[1], "challenge": neu}


@router.post("/api/raum/v1/koppeln/status")
async def api_status(request: Request):
    """Display fragt den Stand ab {pid, abhol_geheimnis, challenge, signatur} - ohne Anmeldung (siehe Modul-Docstring)."""
    b = await _body(request)
    st, d = await run_in_threadpool(abholen, b if isinstance(b, dict) else {})
    return _json(d, st)


# --- 3. Einloesen (Web, angemeldet) ---------------------------------------------------------------------------------
def _lookup(code):
    """-> (zeile|None, fehlercode|None): offene Kopplung zum Code oder warum nicht."""
    with _db() as c:
        r = c.execute("SELECT pid, pubkey, expires, eingeloest FROM raum_pair WHERE code_hash=?", (_code_hash(code),)).fetchone()
    if not r:
        return None, CODE_UNBEKANNT
    if r[3] is not None:
        return None, CODE_BENUTZT
    if r[2] <= time.time():
        return None, CODE_ABGELAUFEN
    return r, None


def _code_msg(code):
    if code == CODE_BENUTZT:
        return t("Dieser Code wurde schon benutzt. Wenn du das nicht warst, hat jemand anderes das Display gekoppelt – das Display zeigt dann einen fremden Namen. Dort „Das bin ich nicht – trennen“ tippen und neu koppeln.")
    if code == CODE_ABGELAUFEN:
        return t("Dieser Code ist abgelaufen. Am Display eine neue Kopplung starten.")
    return t("Diesen Code kennt Saga nicht. Bitte den Code am Display prüfen oder dort eine neue Kopplung starten.")


def _status_of(code):
    return {CODE_UNBEKANNT: 404, CODE_BENUTZT: 409, CODE_ABGELAUFEN: 410}[code]


def _wait_msg(wait):
    return auth.fail_text(wait)


def einloesen(uid, b, ip):
    """-> (status, json). Reihenfolge: Grenze, Konto (frisch), Freigabe, Code einmalig einloesen."""
    code = norm_code(b.get("code"))
    if not code:
        return 400, {"error": t("ungültige Anfrage"), "code": CODE_ANFRAGE}
    wait = auth.too_many(uid, ip, AREA)
    if wait:
        return 429, {"error": _wait_msg(wait), "code": CODE_ZU_VIELE, "retry_s": int(wait)}
    info = user_info(uid, fresh=True)          # selten: Sperre/Gruppen frisch (auch LDAP), danach gilt der Zwischenspeicher
    if info is None:
        return 403, {"error": t("Kein Zugriff"), "code": raum.CODE_KONTO_GESPERRT}
    if not raum.darf_koppeln(uid):
        return 403, {"error": t("Raumdisplays sind für dein Konto nicht freigegeben. Frag deinen Admin."), "code": raum.CODE_NICHT_ERLAUBT}
    rm = raum._line(b.get("raum"), raum.RAUM_MAX)
    name = raum._line(b.get("name"), raum.NAME_MAX) or rm or raum.STANDARD_NAME      # 3056: ohne eigenen Namen der Raum
    now = time.time()
    with _db() as c, c:
        n = c.execute("UPDATE raum_pair SET uid=?, name=?, raum=?, eingeloest=? WHERE code_hash=? AND eingeloest IS NULL "
                      "AND expires>?", (uid, name, rm, now, _code_hash(code), now)).rowcount   # einmalig, auch gleichzeitig
    if not n:
        _, why = _lookup(code)
        why = why or CODE_BENUTZT
        auth.note_fail(uid, ip, AREA)
        return _status_of(why), {"error": _code_msg(why), "code": why}
    print(f"raum: Kopplung eingeloest von {uid}", flush=True)
    return 200, {"ok": True, "name": raum.anzeigename(name, rm), "raum": rm, "besitzer_name": info.get("name") or uid}


@router.post("/api/settings/raum/koppeln")
async def api_einloesen(request: Request):
    """"Symbole stimmen - koppeln" {code, name, raum} (Sitzung + X-Saga wie alle Einstellungen)."""
    uid = _api_guard(request)
    if not uid:
        return _err(401, "unauthorized", "unauthorized")
    if mfa.setup_needed(uid):                  # neuer Geraetezugang erst nach der Einrichtung (wie /api/settings/pair)
        return mfa_gate.block_json()
    b = await _body(request)
    if b is None:
        return _err(400, CODE_ANFRAGE, t("ungültige Anfrage"))
    st, d = await run_in_threadpool(einloesen, uid, b, mfa.ip_of(request))
    return _json(d, st, {"Retry-After": str(d["retry_s"])} if "retry_s" in d else None)


# --- 3. Seite am Handy (Web, angemeldet) ----------------------------------------------------------------------------
def _page(request, status=200, **kw):
    from saga.web_auth import _auth_page        # spaet: web_auth haengt an dashboard/mfa (keine Schleife, aber schwer)
    return _auth_page(request, "raum_koppeln.html", status=status, **kw)


@router.get("/raum/koppeln", response_class=HTMLResponse)
def koppeln_page(request: Request, c: str = ""):
    """QR-Code des Displays: Symbole aus dem gespeicherten pubkey, Name und Raum, "Symbole stimmen - koppeln". Ohne c ein
    Feld fuer den Code. Der Code wird hier nicht verbraucht."""
    code = norm_code(c)
    uid = _session_user(request)
    if not uid:
        nxt = "/raum/koppeln" + (f"?c={code}" if code else "")
        return RedirectResponse("/login?next=" + quote(nxt, safe="/"), status_code=303, headers=_NOSTORE)
    if (go := mfa.setup_redirect(request, uid)) is not None:
        return go
    if not raum.darf_koppeln(uid):
        return _page(request, 403, mode="error", msg=t("Raumdisplays sind für dein Konto nicht freigegeben. Frag deinen Admin."))
    if not c:
        return _page(request, mode="code")
    if not code:
        return _page(request, 400, mode="code", err=t("Dieser Code ist ungültig. Er hat sechs Zeichen, z. B. K7Q-4MX."), value=c[:20])
    ip = mfa.ip_of(request)
    wait = auth.too_many(uid, ip, AREA)
    if wait:
        return _page(request, 429, mode="error", msg=_wait_msg(wait))
    r, why = _lookup(code)
    if r is None:
        auth.note_fail(uid, ip, AREA)
        return _page(request, _status_of(why), mode="error", msg=_code_msg(why), why=why)
    info = user_info(uid) or {}
    pub = b64_bytes(r[1], 32)
    return _page(request, mode="pair", code=code, code_anzeige=anzeige(code), symbole=symbole_view(pub, code),
                 user=info.get("name") or uid, minutes=max(1, int((r[2] - time.time()) // 60)))
