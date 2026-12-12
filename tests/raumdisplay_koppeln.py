"""Raumdisplay: Kopplung per QR mit Vergleichssymbolen (Bugs-DB 2957, saga/raum_koppeln.py).

- Spezifikation: Symbol-Testvektor (RFC-8032-Schluessel, Code K7Q4MX), feste Motiv-Reihenfolge, Code-Alphabet ohne
  verwechselbare Zeichen, Normalisierung der Eingabe.
- Start (ohne Anmeldung): Pflichtfelder, ungueltige Schluessel, Antwort-Form, QR-Link ohne Geheimnis/pid/Herausforderung,
  in der Datenbank nur Hashes, keine Symbole in der Antwort (das Display berechnet sie selbst); Grenze je Adresse (IPv4
  und IPv6-/64) und je IPv6-/48 (50, verteilt auf viele /64) ueber X-Forwarded-For vom vertrauten Test-Proxy, andere
  Adressen/Netze unberuehrt, IPv4 ohne Netzgrenze; Admin-Schalter aus -> 403 raum_nicht_erlaubt.
- Status: wartet; Herausforderung gilt einmal; falsche Signatur, fremder Schluessel, Signatur ohne Domaenen-Praefix,
  falsches Geheimnis, unbekannte pid -> dieselbe Ablehnung (Status, Code, Meldung, Felder); falsches Geheimnis dreht die
  Herausforderung nicht weiter; Token genau einmal (auch bei zwei gleichzeitigen Abholungen), danach "abgeholt";
  Token nie in raum_pair; Geraet entsteht erst beim Abholen.
- Web-Seite /raum/koppeln: ohne Sitzung zur Anmeldung und zurueck (web_auth._next), Symbole aus dem gespeicherten pubkey,
  Codefeld ohne c, ungueltig/unbekannt/benutzt/abgelaufen mit klarer Meldung; strenge 2FA-Sperre -> /security mit
  mfa_next zurueck hierher; Einloesen ohne X-Saga 401, doppelt 409, abgelaufen 410, unbekannt 404; Grenze raum_pair
  (je Konto+Adresse; ein gueltiger Code wird dabei nicht verbraucht, andere Adresse weiter); gesperrtes Konto (frisch
  geprueft, obwohl der Server es noch zwischengespeichert hat); ohne Koppel-Recht (Gruppe, Admin-Schalter aus); Gruppe
  zwischen Einloesen und Abholen entzogen -> "abgelehnt", ohne Geraet; zweiter Faktor verlangt -> 403.
- Selbst-Entkoppeln POST /api/raum/v1/entkoppeln (auch gesperrt), Hooks im Prozess; jeder Fehlercode-Zustand liefert
  genau seinen Code; Konto sperren/entsperren ohne neue Kopplung (direkt und ueber den Admin-Bereich).
- Routen: nur koppeln/start und koppeln/status antworten ohne Anmeldung; jede andere Raum-Route lehnt ab.
- Migration 50 (Wegwerf-Datenbanken, init_schema in eigenem Prozess): frisch, Stand 49 ohne Tabelle, doppelt ausfuehrbar,
  eine Version mit Stand 49 startet nicht (SchemaTooNew).
Wegwerf-Konten rk-*, raeumt auf. Umgebung: HK_TEST_BASE, HK_TEST_ADMIN, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, hashlib, http.client, json, os, secrets, subprocess, sys, threading, time, urllib.parse
from itsdangerous import TimestampSigner
import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import auth
import db
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
AD = urllib.parse.urlparse(os.environ.get("HK_TEST_ADMIN", "http://127.0.0.1:8098"))
BASE = os.environ["BASE_URL"].rstrip("/")
SECRET = os.environ["SESSION_SECRET"]
S = TimestampSigner(SECRET)
SA = TimestampSigner(hashlib.sha256(("hk-admin|" + SECRET).encode()).hexdigest())
PW = "Raum-Koppel-123"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REJ = "raum_koppeln_abgelehnt"
NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document", "Sec-Fetch-Site": "none", "Accept": "text/html"}
# Symbol-Testvektor (Spezifikation in saga/raum_koppeln.py): RFC 8032, Test 1 (oeffentlicher Schluessel)
VEC_PUB = "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a"
VEC_CODE = "K7Q4MX"
VEC_D = "3a10f372b4339e316525957dfae626c969aded5942337198108d685723515d75"
VEC_SYM = ["terminal", "krone", "welle", "schild"]
MOTIVE = ("yggdrasil", "rabe", "drachenboot", "horn", "rune", "buch", "feder", "schriftrolle", "kerze", "laterne", "mond",
          "sonne", "nordlicht", "berg", "wald", "welle", "kompass", "karte", "schluessel", "schild", "hammer", "axt", "krone",
          "kristall", "trank", "feuer", "stern", "herz", "brief", "sanduhr", "zahnrad", "truhe", "server", "terminal", "katze",
          "teetasse")
res = []
PIDS = []
_ipn = [0]


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:300]}"))


def ck(u, **extra):
    d = dict({"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}, **extra)
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def ses_of(setcookie):
    """Inhalt der Sitzung aus Set-Cookie saga=... (signiert, Base64-JSON) oder {}."""
    for part in (setcookie or "").split(","):
        part = part.strip()
        if part.startswith("saga="):
            v = part[5:].split(";")[0]
            try:
                return json.loads(base64.b64decode(S.unsign(v)))
            except Exception:  # noqa: BLE001
                return {}
    return {}


def req(m, p, headers=None, body=None, base=B, timeout=30):
    c = http.client.HTTPConnection(base.hostname, base.port, timeout=timeout)
    h = {"Host": base.netloc, "Accept-Language": "de"}
    h.update(headers or {})
    c.request(m, p, body=body, headers=h)
    r = c.getresponse()
    raw = r.read().decode("utf-8", "replace")
    hd = {k.lower(): v for k, v in r.getheaders()}
    c.close()
    return r.status, hd, raw


def jget(raw):
    try:
        return json.loads(raw)
    except ValueError:
        return {}


def api(m, p, who=None, body=None, base=B, saga=True):
    h = {"X-Saga": "1"} if saga else {}
    h.update(who or {})
    if body is not None or m in ("POST", "PUT", "PATCH", "DELETE"):
        h["Content-Type"] = "application/json"
        body = json.dumps({} if body is None else body)
    s, hd, raw = req(m, p, h, body, base=base)
    return s, jget(raw), raw, hd


def who(uid, ip=None):
    h = {"Cookie": "saga=" + ck(uid)}
    if ip:
        h["X-Forwarded-For"] = ip
    return h


def next_ip():
    _ipn[0] += 1
    return f"203.0.113.{_ipn[0]}" if _ipn[0] < 250 else f"198.51.100.{_ipn[0] - 249}"


def b64(raw):
    return base64.b64encode(raw).decode()


def keypair():
    k = Ed25519PrivateKey.generate()
    return k, k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def settings_wait():
    time.sleep(5.5)          # Einstellungen werden im Server 5 s zwischengespeichert


def raum_cfg(**kw):
    cur = dict(auth.settings(fresh=True).get("raum") or auth.DEFAULTS["raum"])
    cur["api_key"] = ""                        # leer = gespeicherten Schluessel behalten
    auth.save_setting("raum", dict(cur, **kw))
    auth.settings(fresh=True)
    settings_wait()


def admin_form(path, fields):
    csrf = secrets.token_hex(8)
    acook = "hk_admin=" + SA.sign(base64.b64encode(json.dumps({"aid": "rk-adm", "ep": time.time() + 5, "csrf": csrf}).encode())).decode()
    body = urllib.parse.urlencode(dict(fields, csrf=csrf), doseq=True)
    s, _, _ = req("POST", path, {"Cookie": acook, "Content-Type": "application/x-www-form-urlencoded"}, body, base=AD)
    return s


def hallo(tok):
    s, d, _, _ = api("POST", "/api/raum/v1/hallo", {"Authorization": "Bearer " + tok}, {})
    return s, d


class Disp:
    """Ein Display: Schluesselpaar, Start, Abfragen mit Signatur."""

    def __init__(self, ip=None, pub_text=None):
        self.k, self.pub = keypair()
        self.ip = ip or next_ip()
        body = {"pubkey": pub_text if pub_text is not None else b64(self.pub), "app_version": "0.1-rk"}
        self.s, self.d, self.raw, self.hd = api("POST", "/api/raum/v1/koppeln/start", {"X-Forwarded-For": self.ip}, body)
        if self.s == 200:
            PIDS.append(self.d["pid"])
            self.pid, self.code, self.geheim, self.ch = self.d["pid"], self.d["code"], self.d["abhol_geheimnis"], self.d["challenge"]

    def status(self, ch=None, key=None, geheim=None, pid=None, text=None, sig=None, adopt=True):
        ch = self.ch if ch is None else ch
        pid = self.pid if pid is None else pid
        msg = f"saga-raum-koppeln|v1|{pid}|{ch}" if text is None else text
        sg = b64((key or self.k).sign(msg.encode())) if sig is None else sig
        s, d, _, _ = api("POST", "/api/raum/v1/koppeln/status", {"X-Forwarded-For": self.ip},
                         {"pid": pid, "abhol_geheimnis": self.geheim if geheim is None else geheim, "challenge": ch, "signatur": sg})
        if adopt and d.get("challenge"):
            self.ch = d["challenge"]
        return s, d


def einloesen(uid, code, name="Kueche", raum="EG", ip=None):
    s, d, _, hd = api("POST", "/api/settings/raum/koppeln", who(uid, ip), {"code": code, "name": name, "raum": raum})
    return s, d


def page(uid, c=None, ip=None, extra=None):
    q = "" if c is None else "?c=" + urllib.parse.quote(c)
    h = dict(who(uid, ip) if uid else {}, **(extra or {}))
    return req("GET", "/raum/koppeln" + q, h)


def cleanup():
    with connect() as c, c:
        for q in ("DELETE FROM raum_device WHERE uid LIKE 'rk-%'", "DELETE FROM raum_pair WHERE uid LIKE 'rk-%'",
                  "DELETE FROM login_fail WHERE key LIKE 'rp:%rk-%'", "DELETE FROM user_kv WHERE uid LIKE 'rk-%'",
                  "DELETE FROM mfa_totp WHERE uid LIKE 'rk-%'"):
            try:
                c.execute(q)
            except Exception as ex:  # noqa: BLE001 - Tabelle fehlt (aeltere DB)
                print("cleanup", type(ex).__name__)
        for pid in PIDS:
            c.execute("DELETE FROM raum_pair WHERE pid=?", (pid,))
        c.execute("DELETE FROM users WHERE username LIKE 'rk-%'")
        c.execute("DELETE FROM groups WHERE name LIKE 'rk-%'")


def pair_row(pid):
    with connect() as c:
        r = c.execute("SELECT * FROM raum_pair WHERE pid=?", (pid,)).fetchone()
    return list(r) if r else None


# --- Spezifikation ---------------------------------------------------------------------------------------------------
def spec():
    from saga import raum_koppeln as rk, siegel
    pub = bytes.fromhex(VEC_PUB)
    d = hashlib.sha256(b"saga-raum-siegel|v1|" + pub + VEC_CODE.encode()).hexdigest()
    ok(f"Testvektor: Hash wie spezifiziert ({d[:16]}...)", d == VEC_D, d)
    ok(f"Testvektor: Symbole {rk.symbole(pub, VEC_CODE)}", rk.symbole(pub, VEC_CODE) == VEC_SYM, rk.symbole(pub, VEC_CODE))
    ok("Motive: 36 in fester Reihenfolge (Teil der Spezifikation)", tuple(siegel.MOTIV_IDS) == MOTIVE)
    many = [rk.symbole(secrets.token_bytes(32), "ABCDEF") for _ in range(300)]
    ok("Symbole: immer 4 verschiedene Motive", all(len(set(x)) == 4 and set(x) <= set(MOTIVE) for x in many))
    ok("Symbole haengen am Code (anderer Code, anderer Satz)", rk.symbole(pub, "K7Q4MY") != VEC_SYM)
    ok("Alphabet ohne 0/O/1/I/L, 31 Zeichen", rk.ALPHABET == "23456789ABCDEFGHJKMNPQRSTUVWXYZ" and not set("01OIL") & set(rk.ALPHABET))
    cases = {"k7q-4mx": "K7Q4MX", " K7Q 4MX ": "K7Q4MX", "K7Q4M0": "", "K7Q4MXX": "", "K7Q4M": "", "": "", None: "", "K7Q4MÄ": ""}
    bad = {k: rk.norm_code(k) for k, v in cases.items() if rk.norm_code(k) != v}
    ok(f"Code-Eingabe normalisiert ({len(cases)} Faelle)", not bad, bad)
    ok("Signatur-Text mit Domaenen-Praefix", rk.sig_text("P", "C") == "saga-raum-koppeln|v1|P|C")


# --- Start -----------------------------------------------------------------------------------------------------------
def start():
    s, d, _, _ = api("POST", "/api/raum/v1/koppeln/start", {"X-Forwarded-For": next_ip()}, {})
    ok(f"Start ohne pubkey -> 400 raum_anfrage_ungueltig ({s})", s == 400 and d.get("code") == "raum_anfrage_ungueltig", d)
    for name, v in (("kein Base64", "!!!"), ("31 Byte", b64(b"x" * 31)), ("33 Byte", b64(b"x" * 33)), ("Zahl", 5), ("zu lang", "A" * 500)):
        s, d, _, _ = api("POST", "/api/raum/v1/koppeln/start", {"X-Forwarded-For": next_ip()}, {"pubkey": v})
        ok(f"Start mit pubkey {name} -> 400 ({s})", s == 400 and d.get("code") == "raum_anfrage_ungueltig", d)
    x = Disp()
    d = x.d
    ok(f"Start -> 200 mit pid, code, abhol_geheimnis, challenge ({x.s})", x.s == 200 and all(
        d.get(k) for k in ("pid", "code", "code_anzeige", "link", "abhol_geheimnis", "challenge", "signatur")), x.raw[:200])
    from saga import raum_koppeln as rk
    ok(f"Code: 6 Zeichen aus dem Alphabet, Anzeige mit Bindestrich ({d.get('code')}, {d.get('code_anzeige')})",
       len(d["code"]) == 6 and set(d["code"]) <= set(rk.ALPHABET) and d["code_anzeige"] == d["code"][:3] + "-" + d["code"][3:])
    ok(f"QR-Link {d['link']}: genau BASE_URL/raum/koppeln?c=<Code>, ohne Geheimnis, pid, Herausforderung",
       d["link"] == f"{BASE}/raum/koppeln?c={d['code']}" and x.geheim not in d["link"] and x.pid not in d["link"] and x.ch not in d["link"])
    ok(f"Gueltig 10 Minuten ({d.get('expires_in')}), Signaturvorlage", d.get("expires_in") == 600 and abs(d["expires_at"] - time.time() - 600) < 30
       and d["signatur"] == {"alg": "ed25519", "text": "saga-raum-koppeln|v1|{pid}|{challenge}"}, d)
    ok("Start liefert keine Symbole (das Display berechnet sie selbst aus seinem Schluessel)",
       "symbole" not in d and "/siegel/" not in x.raw, d)
    ok("Keine Zwischenspeicherung (no-store)", "no-store" in (x.hd.get("cache-control") or ""))
    row = pair_row(x.pid)
    flat = " ".join(str(v) for v in (row or []))
    ok("DB: Code, Geheimnis und Adresse nicht im Klartext, pubkey kanonisch", row is not None and x.code not in flat and x.geheim not in flat
       and x.ip not in flat and b64(x.pub) in flat, row)
    y = Disp(pub_text=base64.urlsafe_b64encode(keypair()[1]).decode().rstrip("="))
    ok(f"pubkey URL-sicher ohne '=' angenommen ({y.s})", y.s == 200, y.raw[:200])
    return x


def start_limit():
    ip = "203.0.113.250"
    got = [Disp(ip=ip).s for _ in range(10)]
    x = Disp(ip=ip)
    ok(f"Grenze je Adresse: 10 Starts gehen, der 11. -> 429 raum_zu_viele mit Retry-After ({got.count(200)}, {x.s})",
       got == [200] * 10 and x.s == 429 and x.d.get("code") == "raum_zu_viele" and int(x.hd.get("retry-after") or 0) > 0, (got, x.d))
    ok(f"... andere Adresse unberuehrt ({Disp().s})", Disp().s == 200)
    got = [Disp(ip=f"2001:db8:0:7::{i + 1:x}").s for i in range(10)]
    x = Disp(ip="2001:db8:0:7::ffff")
    ok(f"IPv6: Adressen im selben /64 zaehlen zusammen ({got.count(200)}, {x.s})", got == [200] * 10 and x.s == 429, (got, x.d))
    ok(f"... anderes /64 unberuehrt ({Disp(ip='2001:db8:0:8::1').s})", Disp(ip="2001:db8:0:8::2").s == 200)
    # IPv6-/48: hoechstens 50 Starts im Fenster, auch verteilt auf viele /64 (je /64 unter der Grenze von 10)
    from saga import raum_koppeln as rk
    ok("net48: IPv6 -> /48, IPv4 und IPv4-mapped -> '' (nur je Adresse)", rk.net48("2001:db8:5:1::1") == "2001:db8:5::/48"
       and rk.net48("2001:db8:5:ffff:1:2:3:4") == "2001:db8:5::/48" and rk.net48("203.0.113.5") == ""
       and rk.net48("::ffff:203.0.113.5") == "" and rk.net48("kaputt") == "" and rk.net48(None) == "")
    got = [Disp(ip=f"2001:db8:5:{n + 1:x}::{i + 1:x}").s for n in range(5) for i in range(10)]
    x = Disp(ip="2001:db8:5:99::1")
    ok(f"IPv6-/48: 50 Starts aus 5 /64 gehen, der 51. aus einem neuen /64 im selben /48 -> 429 ({got.count(200)}, {x.s})",
       got == [200] * 50 and x.s == 429 and x.d.get("code") == "raum_zu_viele" and int(x.hd.get("retry-after") or 0) > 0, (got[-3:], x.d))
    ok(f"... anderes /48 unberuehrt ({Disp(ip='2001:db8:6:1::1').s})", Disp(ip="2001:db8:6:1::2").s == 200)
    got = [Disp(ip=f"198.51.100.{200 + i}").s for i in range(12)]
    ok(f"IPv4: keine Netzgrenze, 12 Adressen nebeneinander gehen ({got.count(200)})", got == [200] * 12, got)


# --- Status, Einloesen, Abholen --------------------------------------------------------------------------------------
def same_rejection(a, b):
    return a[0] == b[0] == 401 and a[1].get("code") == b[1].get("code") == REJ and a[1].get("error") == b[1].get("error") \
        and set(a[1]) == set(b[1]) == {"error", "code", "challenge"}


def status_flow(x):
    ch0 = x.ch
    s, d = x.status()
    ok(f"Status vor dem Einloesen -> 200 wartet, neue Herausforderung ({s}, {d.get('status')})", s == 200 and d.get("status") == "wartet"
       and d.get("challenge") and d["challenge"] != ch0 and "token" not in d, d)
    s, d = x.status(ch=ch0, adopt=False)
    ok(f"Alte Herausforderung nochmal -> 401 {REJ} ({s})", s == 401 and d.get("code") == REJ and d.get("challenge"), d)
    x.ch = d["challenge"]                       # die Ablehnung bringt die naechste mit
    s, d = x.status()
    ok(f"... mit der neuen aus der Ablehnung wieder 200 wartet ({s})", s == 200 and d.get("status") == "wartet", d)
    unknown = Disp.status(x, pid="p" + secrets.token_urlsafe(16), adopt=False)
    other_key = x.status(key=keypair()[0], adopt=False)
    x.ch = other_key[1]["challenge"]
    no_prefix = x.status(text=f"{x.pid}|{x.ch}", adopt=False)
    x.ch = no_prefix[1]["challenge"]
    garbage = x.status(sig="AAAA", adopt=False)
    x.ch = garbage[1]["challenge"]
    cur = x.ch
    wrong_secret = x.status(geheim=secrets.token_urlsafe(32), adopt=False)
    ok(f"Ablehnung ohne Orakel: unbekannte pid, fremder Schluessel, ohne Praefix, kaputte Signatur, falsches Geheimnis gleich "
       f"({unknown[0]}, {other_key[0]}, {no_prefix[0]}, {garbage[0]}, {wrong_secret[0]})",
       all(same_rejection(unknown, o) for o in (other_key, no_prefix, garbage, wrong_secret)), (unknown, other_key, wrong_secret))
    s, d = x.status(ch=cur)
    ok(f"Falsches Geheimnis dreht die Herausforderung nicht weiter ({s})", s == 200 and d.get("status") == "wartet", d)
    s, d, _, _ = api("POST", "/api/raum/v1/koppeln/status", {}, {"pid": x.pid})
    ok(f"Status mit fehlenden Feldern -> dieselbe Ablehnung ({s})", s == 401 and d.get("code") == REJ, d)
    # Seite am Handy
    s, hd, html = page(None, x.code)
    loc = hd.get("location") or ""
    ok(f"Seite ohne Sitzung -> 303 zur Anmeldung mit Ruecksprung ({s}, {loc})", s == 303 and loc.startswith("/login?next=")
       and urllib.parse.unquote(loc.split("next=", 1)[1]) == f"/raum/koppeln?c={x.code}", loc)
    from saga import web_auth
    ok("Ruecksprungziel nach der Anmeldung erlaubt (web_auth._next), fremde Ziele nicht",
       web_auth._next(f"/raum/koppeln?c={x.code}") == f"/raum/koppeln?c={x.code}" and web_auth._next("//raum/koppeln?c=X") == "/"
       and web_auth._next("/raum/koppeln/../x") == "/")
    s, hd, html = page("rk-a", x.d["code_anzeige"].lower())
    from saga import raum_koppeln as rk
    want = [f'/siegel/smaragd/{m}.svg' for m in rk.symbole(x.pub, x.code)]     # wie das Display sie selbst berechnet
    pos = [html.find(w) for w in want]
    ok(f"Seite angemeldet -> 200, vier Symbole in Reihenfolge, Code, Knopf ({s})", s == 200 and all(p > 0 for p in pos) and pos == sorted(pos)
       and x.d["code_anzeige"] in html and "Symbole stimmen – koppeln" in html and "/static/raum_koppeln.js" in html, html[:300])
    ok("... ohne Geheimnis, pid und Herausforderung, CSP und no-store", x.geheim not in html and x.pid not in html and x.ch not in html
       and "frame-ancestors 'none'" in (hd.get("content-security-policy") or "") and "no-store" in (hd.get("cache-control") or ""))
    s, _, html = page("rk-a")
    ok(f"Seite ohne Code -> Eingabefeld ({s})", s == 200 and 'name="c"' in html)
    s, _, html = page("rk-a", "K7Q-4M0")
    ok(f"Seite mit ungueltigem Code -> 400 mit Hinweis ({s})", s == 400 and "Dieser Code ist ungültig." in html and 'name="c"' in html)
    s, _, html = page("rk-a", "ZZZ-ZZZ" if x.code != "ZZZZZZ" else "YYY-YYY")
    ok(f"Seite mit unbekanntem Code -> 404 klare Meldung ({s})", s == 404 and "Diesen Code kennt Saga nicht." in html)
    # Einloesen
    s, d, _, _ = api("POST", "/api/settings/raum/koppeln", who("rk-a"), {"code": x.code}, saga=False)
    ok(f"Einloesen ohne X-Saga (CSRF-Schutz) -> 401 ({s})", s == 401, d)
    s, d = einloesen("rk-a", x.d["code_anzeige"], name="  Kueche\n Nord ", raum="EG")
    ok(f"Einloesen -> 200 mit Name, Raum, Kontoname ({s}, {d})", s == 200 and d == {"ok": True, "name": "Kueche Nord", "raum": "EG",
                                                                                 "besitzer_name": "Raum Koppel A"}, d)
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM raum_device WHERE uid='rk-a'").fetchone()[0]
    ok(f"... noch kein Geraet angelegt (erst beim Abholen) ({n})", n == 0)
    s, d = einloesen("rk-a", x.code)
    ok(f"Doppelt eingeloest (selbes Konto) -> 409 raum_code_benutzt ({s})", s == 409 and d.get("code") == "raum_code_benutzt"
       and "schon benutzt" in d.get("error", ""), d)
    s, d = einloesen("rk-b", x.code)
    ok(f"Doppelt eingeloest (anderes Konto) -> 409 ({s})", s == 409 and d.get("code") == "raum_code_benutzt", d)
    s, _, html = page("rk-b", x.code)
    ok(f"Seite mit benutztem Code -> 409 'schon benutzt' ({s})", s == 409 and "Dieser Code wurde schon benutzt." in html)
    # Abholen: genau einmal
    s, d = x.status(key=keypair()[0], adopt=False)
    x.ch = d["challenge"]
    ok(f"Nach dem Einloesen: fremder Schluessel bekommt kein Token ({s})", s == 401 and "token" not in d, d)
    s, d = x.status()
    tok = d.get("token") or ""
    ok(f"Abholen -> 200 gekoppelt, sgr_-Token, Kontoname, Name, Raum ({s}, {d.get('status')})", s == 200 and d.get("status") == "gekoppelt"
       and tok.startswith("sgr_") and len(tok) == 47 and d.get("besitzer_name") == "Raum Koppel A" and d.get("name") == "Kueche Nord"
       and d.get("raum") == "EG", d)
    s, d = hallo(tok)                            # erst nach dem ersten Aufruf mit Token gilt "abgeholt" (2965: sonst Rotation)
    s, d = x.status()
    ok(f"Zweiter Abruf (nach dem ersten hallo) -> 200 abgeholt, ohne Token ({s}, {d})", s == 200 and d.get("status") == "abgeholt" and "token" not in d, d)
    row = pair_row(x.pid)
    flat = " ".join(str(v) for v in row)
    with connect() as c:
        dv = c.execute("SELECT id, uid, name, raum, pubkey, token_hash, app_version FROM raum_device WHERE uid='rk-a'").fetchall()
    ok(f"Geraet: Besitzer, Name, Raum, pubkey, nur Token-Hash; Token nie in raum_pair ({len(dv)})", len(dv) == 1 and dv[0][1:5] ==
       ("rk-a", "Kueche Nord", "EG", b64(x.pub)) and dv[0][5] == hashlib.sha256(tok.encode()).hexdigest() and dv[0][6] == "0.1-rk"
       and tok not in flat and tok[4:] not in flat and str(dv[0][0]) in flat, (dv, row))
    s, d = hallo(tok)
    ok(f"Token geht: hallo -> 200 ({s}, {d})", s == 200 and d == {"name": "Kueche Nord", "raum": "EG", "besitzer_name": "Raum Koppel A", "uid": "rk-a"}, d)
    return tok, dv[0][0]


def name_raum():
    """3056: Raum ist Pflicht-Angabe, der Name folgt dem Raum; Name = Raum (ohne Gross-/Kleinschreibung, Raender) -> das
    Display bekommt keinen Namen mehr (die Kopfzeile zeigt den Raum nur einmal)."""
    for nm, rm, erw_db, erw_zeigen in (("", "Kueche", "Kueche", ""), ("  kueche ", "Kueche", "kueche", ""), ("Zweit", "Kueche", "Zweit", "Zweit"),
                                       ("", "", "Raumdisplay", "Raumdisplay")):
        x = Disp()
        s, d = einloesen("rk-a", x.code, name=nm, raum=rm)
        ok(f"3056 Einloesen name={nm!r} raum={rm!r} -> Anzeigename {erw_zeigen!r} ({s}, {d.get('name')})", s == 200 and d.get("name") == erw_zeigen and d.get("raum") == rm, d)
        s, d = x.status()
        tok = d.get("token") or ""
        ok(f"... Abholen: name {erw_zeigen!r}, raum {rm!r} ({s}, {d.get('name')})", s == 200 and d.get("name") == erw_zeigen and d.get("raum") == rm, d)
        with connect() as c:
            r = c.execute("SELECT name, raum FROM raum_device WHERE token_hash=?", (hashlib.sha256(tok.encode()).hexdigest(),)).fetchone()
        ok(f"... gespeichert wird {erw_db!r} (kein leerer Name) ({r})", r and r[0] == erw_db and r[1] == rm, r)
        s, d = hallo(tok)
        ok(f"... hallo: gleiche Anzeige ({d})", s == 200 and d == {"name": erw_zeigen, "raum": rm, "besitzer_name": "Raum Koppel A", "uid": "rk-a"}, d)


def parallel():
    """Zwei gleichzeitige Abholungen mit derselben Herausforderung: genau eine bekommt das Token."""
    x = Disp()
    einloesen("rk-a", x.code, name="Parallel")
    out = []
    ch = x.ch

    def go():
        out.append(x.status(ch=ch, adopt=False))
    th = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in th]
    [t.join() for t in th]
    toks = [d.get("token") for s, d in out if d.get("token")]
    ok(f"4 gleichzeitige Abholungen: genau ein Token ({[s for s, _ in out]})", len(toks) == 1, out)
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM raum_device WHERE uid='rk-a' AND name='Parallel'").fetchone()[0]
    ok(f"... genau ein Geraet ({n})", n == 1)


def wettlauf():
    """Pruefung 2957: zwei Konten loesen denselben Code gleichzeitig ein - genau eins gewinnt, das Display landet bei diesem;
    der Anzeigename des Kontos erscheint auf der Seite nur maskiert."""
    x = Disp()
    out = {}

    def go(u):
        out[u] = einloesen(u, x.code, name="Wettlauf")
    th = [threading.Thread(target=go, args=(u,)) for u in ("rk-a", "rk-b")]
    [t.start() for t in th]
    [t.join() for t in th]
    win = [u for u, (s, _) in out.items() if s == 200]
    lose = [d.get("code") for s, d in out.values() if s != 200]
    ok(f"Zwei Konten gleichzeitig: genau eins 200, das andere 409 raum_code_benutzt ({ {u: s for u, (s, _) in out.items()} })",
       len(win) == 1 and lose == ["raum_code_benutzt"], out)
    s, d = x.status()
    with connect() as c:
        owners = [r[0] for r in c.execute("SELECT uid FROM raum_device WHERE uid LIKE 'rk-%' AND name='Wettlauf'").fetchall()]
    names = {"rk-a": "Raum Koppel A", "rk-b": "Raum Koppel B"}
    ok(f"... Display beim Gewinner, Kontoname passt ({owners}, {d.get('besitzer_name')})", d.get("status") == "gekoppelt"
       and win and owners == win and d.get("besitzer_name") == names[win[0]], d)
    auth.create_user("rk-xss", PW, '<img src=x onerror="alert(1)">')
    y = Disp()
    s, _, html = page("rk-xss", y.code)
    ok(f"Anzeigename auf der Seite maskiert ({s})", s == 200 and "<img src=x" not in html and "&lt;img src=x" in html)


def abgelaufen():
    x = Disp()
    with connect() as c, c:
        c.execute("UPDATE raum_pair SET expires=? WHERE pid=?", (time.time() - 1, x.pid))
    s, _, html = page("rk-a", x.code)
    ok(f"Abgelaufen: Seite -> 410 klare Meldung ({s})", s == 410 and "Dieser Code ist abgelaufen." in html)
    s, d = einloesen("rk-a", x.code)
    ok(f"Abgelaufen: Einloesen -> 410 raum_code_abgelaufen ({s})", s == 410 and d.get("code") == "raum_code_abgelaufen", d)
    s, d = x.status()
    ok(f"Abgelaufen: Status (gueltig signiert) -> 200 abgelaufen ({s}, {d.get('status')})", s == 200 and d.get("status") == "abgelaufen"
       and "token" not in d, d)
    y = Disp()
    einloesen("rk-a", y.code, name="Spaet")
    with connect() as c, c:
        c.execute("UPDATE raum_pair SET eingeloest=eingeloest-400 WHERE pid=?", (y.pid,))
    s, d = y.status()
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM raum_device WHERE uid='rk-a' AND name='Spaet'").fetchone()[0]
    ok(f"Eingeloest, aber nicht binnen 5 Minuten abgeholt -> abgelaufen, kein Geraet ({d.get('status')}, {n})",
       s == 200 and d.get("status") == "abgelaufen" and "token" not in d and n == 0, d)
    s, d, _, _ = api("POST", "/api/raum/v1/koppeln/status", {}, {"pid": "x" * 300, "abhol_geheimnis": "a", "challenge": "b", "signatur": "c"})
    ok(f"Ueberlange Felder -> Ablehnung ({s})", s == 401 and d.get("code") == REJ, d)


def pair_limit():
    """auth.too_many Bereich raum_pair: je Konto+Adresse 10 Fehlversuche, dann 429 - ein gueltiger Code bleibt unverbraucht."""
    ip = next_ip()
    x = Disp()
    from saga import raum_koppeln as rk
    codes = set()
    while len(codes) < 10:
        cd = "".join(secrets.choice(rk.ALPHABET) for _ in range(6))
        if cd != x.code:
            codes.add(cd)
    st = [einloesen("rk-r", cd, ip=ip)[0] for cd in codes]
    s, d = einloesen("rk-r", x.code, ip=ip)
    ok(f"10 unbekannte Codes -> 404, danach 429 raum_zu_viele, auch fuer einen gueltigen ({st.count(404)}, {s})",
       st == [404] * 10 and s == 429 and d.get("code") == "raum_zu_viele", (st, d))
    s2, _, html = page("rk-r", x.code, ip=ip)
    ok(f"... Seite ebenso gebremst ({s2})", s2 == 429 and "Fehlversuche" in html)
    ok("... gueltiger Code nicht verbraucht", pair_row(x.pid)[pair_cols().index("eingeloest")] is None)
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM login_fail WHERE key LIKE 'rp:%rk-r%'").fetchone()[0]
    ok(f"... Zaehler im eigenen Bereich rp: ({n})", n >= 10)
    s, d = einloesen("rk-r", x.code, ip=next_ip())
    ok(f"Andere Adresse: dasselbe Konto koppelt weiter ({s})", s == 200, d)
    s, d = einloesen("rk-a", Disp().code, ip=ip)
    ok(f"Anderes Konto an derselben Adresse unberuehrt ({s})", s == 200, d)


def pair_cols():
    with connect() as c:
        return [r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_name='raum_pair' "
                                        "ORDER BY ordinal_position")]


def konto_gesperrt():
    """Konto gesperrt, der Server hat es aber noch zwischengespeichert: Einloesen prueft frisch."""
    x = Disp()
    s, _, _ = page("rk-sp")
    ok(f"Vorher: Seite fuer rk-sp 200 (Server merkt sich das Konto) ({s})", s == 200)
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=1 WHERE username='rk-sp'")
    s, d = einloesen("rk-sp", x.code)
    ok(f"Gesperrtes Konto -> 403 raum_konto_gesperrt (frisch geprueft), Code nicht verbraucht ({s}, {d.get('code')})", s == 403
       and d.get("code") == "raum_konto_gesperrt" and pair_row(x.pid)[pair_cols().index("eingeloest")] is None, d)
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=0 WHERE username='rk-sp'")
    s, d = einloesen("rk-a", x.code, name="Nach Sperre")
    ok(f"... derselbe Code bleibt fuer andere einloesbar ({s})", s == 200, d)


def recht():
    """Benutzer ohne Koppel-Recht: Gruppe, Admin-Schalter aus; Gruppe zwischen Einloesen und Abholen entzogen."""
    raum_cfg(groups=["rk-gruppe"])
    x = Disp()
    s, _, html = page("rk-x", x.code)
    ok(f"Ohne Gruppe: Seite -> 403 'nicht freigegeben' ({s})", s == 403 and "nicht freigegeben" in html)
    s, d = einloesen("rk-x", x.code)
    ok(f"Ohne Gruppe: Einloesen -> 403 raum_nicht_erlaubt, Code nicht verbraucht ({s})", s == 403 and d.get("code") == "raum_nicht_erlaubt"
       and pair_row(x.pid)[pair_cols().index("eingeloest")] is None, d)
    s, _, html = page("rk-g", x.code)
    ok(f"Mit Gruppe: Seite 200 ({s})", s == 200 and "rk-siegel" in html)
    s, d = einloesen("rk-g", x.code, name="Gruppe")
    ok(f"Mit Gruppe: Einloesen 200 ({s})", s == 200, d)
    raum_cfg(groups=["rk-andere"])
    s, d = x.status()
    ok(f"Gruppe vor dem Abholen entzogen -> abgelehnt, kein Token ({s}, {d.get('status')})", s == 200 and d.get("status") == "abgelehnt"
       and "token" not in d, d)
    raum_cfg(groups=["rk-gruppe"])
    s, d = x.status()
    ok(f"... wieder erlaubt (binnen 5 Minuten) -> gekoppelt ({d.get('status')})", s == 200 and d.get("status") == "gekoppelt", d)
    raum_cfg(enabled=False, groups=[])
    y = Disp()
    ok(f"Admin-Schalter aus: Start -> 403 raum_nicht_erlaubt ({y.s})", y.s == 403 and y.d.get("code") == "raum_nicht_erlaubt", y.d)
    s, _, html = page("rk-a", "K7Q-4MX")
    s2, d2 = einloesen("rk-a", "K7Q-4MX")
    ok(f"Admin-Schalter aus: Seite 403, Einloesen 403 raum_nicht_erlaubt ({s}, {s2})", s == 403 and s2 == 403
       and d2.get("code") == "raum_nicht_erlaubt", d2)
    raum_cfg(enabled=True, groups=[])


def mfa_noetig():
    snap_strict = auth.settings(fresh=True).get("mfa_strict") is True
    snap_mfa = dict(auth.settings(fresh=True).get("mfa") or {})
    x = Disp()
    try:
        auth.save_setting("mfa", {"require": "all", "oidc_mfa": False, "oidc_acr": ""})
        settings_wait()
        s, d = einloesen("rk-a", x.code)
        ok(f"Zweiter Faktor verlangt (Schalter aus): Einloesen -> 403 mfa_setup_required, nicht verbraucht ({s})", s == 403
           and d.get("code") == "mfa_setup_required" and pair_row(x.pid)[pair_cols().index("eingeloest")] is None, d)
        auth.save_setting("mfa_strict", True)
        settings_wait()
        s, hd, _ = page("rk-a", x.code, extra=NAV)
        ses = ses_of(hd.get("set-cookie"))
        ok(f"Strenge Sperre: Seite -> 303 /security, mfa_next zurueck hierher ({s}, {hd.get('location')}, {ses.get('mfa_next')})",
           s == 303 and hd.get("location") == "/security" and ses.get("mfa_next") == f"/raum/koppeln?c={x.code}", (hd, ses))
        s, d = einloesen("rk-a", x.code)
        ok(f"Strenge Sperre: Einloesen -> 403 mfa_setup_required ({s})", s == 403 and d.get("code") == "mfa_setup_required", d)
    finally:
        auth.save_setting("mfa", snap_mfa or {"require": "none", "oidc_mfa": False, "oidc_acr": ""})
        auth.save_setting("mfa_strict", snap_strict)
        settings_wait()
    s, d = einloesen("rk-a", x.code, name="Nach 2FA")
    ok(f"Richtlinie wieder aus: derselbe Code geht ({s})", s == 200, d)


# --- Selbst-Entkoppeln und Fehlercodes ---------------------------------------------------------------------------------
def selbst(tok, did):
    s, d, _, _ = api("POST", "/api/raum/v1/entkoppeln", {}, {})
    ok(f"Selbst entkoppeln ohne Token -> 401 raum_anmeldung_fehlt ({s})", s == 401 and d.get("code") == "raum_anmeldung_fehlt", d)
    s, d, _, _ = api("POST", "/api/raum/v1/entkoppeln", {"Authorization": "Bearer " + tok}, {})
    ok(f"Das bin ich nicht - trennen: POST /api/raum/v1/entkoppeln -> 200 ({s})", s == 200 and d == {"ok": True}, d)
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM raum_device WHERE id=?", (did,)).fetchone()[0]
    s2, d2 = hallo(tok)
    ok(f"... Eintrag weg, hallo -> 401 raum_entkoppelt ({n}, {s2})", n == 0 and s2 == 401 and d2.get("code") == "raum_entkoppelt", d2)
    s, d, _, _ = api("POST", "/api/raum/v1/entkoppeln", {"Authorization": "Bearer " + tok}, {})
    ok(f"... nochmal -> 401 raum_entkoppelt ({s})", s == 401 and d.get("code") == "raum_entkoppelt", d)
    from saga import raum
    did2, tok2 = raum.anlegen("rk-a", "Gesperrt")
    raum.sperren("rk-a", did2, True)
    s, d, _, _ = api("POST", "/api/raum/v1/entkoppeln", {"Authorization": "Bearer " + tok2}, {})
    ok(f"Gesperrtes Display kann sich selbst entkoppeln ({s})", s == 200, d)
    # Hooks (im Prozess, eigene kleine App mit dem Raum-Router)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    seen = []
    raum.on_forget(lambda u, i, g: seen.append((u, i, g)))
    mini = FastAPI()
    mini.include_router(raum.router)
    mini.add_exception_handler(raum.Abgelehnt, raum.handler)
    did3, tok3 = raum.anlegen("rk-a", "Hook")
    with TestClient(mini) as tc:
        r = tc.post("/api/raum/v1/entkoppeln", headers={"Authorization": "Bearer " + tok3})
    ok(f"... Hook 'entkoppelt' feuert ({r.status_code}, {seen})", r.status_code == 200 and seen[-1:] == [("rk-a", did3, "entkoppelt")], seen)


def abholen_neu(x=None, name="Rot"):
    """Display koppeln und abholen -> (Display, Token)."""
    x = x or Disp()
    einloesen("rk-a", x.code, name=name)
    s, d = x.status()
    return x, d.get("token") or ""


def dev_row(tok):
    with connect() as c:
        r = c.execute("SELECT id, token_hash, prefix, last_seen FROM raum_device WHERE token_hash=?", (hashlib.sha256(tok.encode()).hexdigest(),)).fetchone()
    return r


def rotation():
    """Bugs-DB 2965: verlorene Abhol-Antwort -> neues Token, solange sich das Display noch nie gemeldet hat."""
    from saga import raum
    x, tok1 = abholen_neu(name="Rot1")
    ok("Rotation: erstes Abholen bringt ein Token", tok1.startswith("sgr_"))
    # falsche Nachweise: keine Rotation, kein Orakel
    a = x.status(key=keypair()[0], adopt=False)
    x.ch = a[1]["challenge"]
    b = x.status(geheim=secrets.token_urlsafe(32), adopt=False)
    ok(f"Rotation: falsche Signatur/falsches Geheimnis -> Ablehnung ohne Token ({a[0]}, {b[0]})", same_rejection(a, b)
       and "token" not in a[1] and "token" not in b[1], (a, b))
    s, d = x.status(ch=x.ch, adopt=False)
    x.ch = d.get("challenge") or x.ch
    ok(f"Rotation: Herausforderung nach falscher Abfrage weiter gueltig, bringt das neue Token ({s}, {d.get('status')})", s == 200
       and d.get("status") == "gekoppelt" and d.get("token", "").startswith("sgr_") and d["token"] != tok1, d)
    tok2 = d.get("token", "")
    ok("... gleiche Antwortform wie beim ersten Abholen", set(d) == {"status", "token", "besitzer_name", "name", "raum", "challenge"}
       and d["besitzer_name"] == "Raum Koppel A" and d["name"] == "Rot1" and d["raum"] == "EG", d)
    s1, d1 = hallo(tok1)
    ok(f"... altes Token -> 401 raum_entkoppelt ({s1})", s1 == 401 and d1.get("code") == "raum_entkoppelt", d1)
    r2 = dev_row(tok2)
    ok("... in der Datenbank nur das neue (Hash, Praefix), eine Zeile", r2 is not None and r2[2] == tok2[:10] and dev_row(tok1) is None, r2)
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM raum_device WHERE uid='rk-a' AND name='Rot1'").fetchone()[0]
    ok(f"... genau ein Geraet ({n})", n == 1)
    s, d = x.status()
    ok(f"Zweite Rotation vor dem ersten hallo geht (nur das letzte Token gilt) ({s}, {d.get('status')})", s == 200 and d.get("status") == "gekoppelt"
       and hallo(tok2)[0] == 401, d)
    tok3 = d.get("token", "")
    s, d = hallo(tok3)
    ok(f"Neuestes Token geht ({s})", s == 200, d)
    s, d = x.status()
    ok(f"Nach dem ersten hallo keine Rotation mehr -> abgeholt ohne Token ({s}, {d})", s == 200 and d.get("status") == "abgeholt" and "token" not in d, d)
    ok("... und das Token bleibt gueltig", hallo(tok3)[0] == 200)
    # nach ABHOL_TTL
    y, tok = abholen_neu(name="Rot2")
    with connect() as c, c:
        c.execute("UPDATE raum_pair SET abgeholt=abgeholt-400, eingeloest=eingeloest-400 WHERE pid=?", (y.pid,))
    s, d = y.status()
    ok(f"Nach ABHOL_TTL keine Rotation ({s}, {d.get('status')})", s == 200 and d.get("status") in ("abgeholt", "abgelaufen") and "token" not in d, d)
    ok("... Token unveraendert gueltig", hallo(tok)[0] == 200)
    # gesperrt / entkoppelt
    z, tok = abholen_neu(name="Rot3")
    did = dev_row(tok)[0]
    raum.sperren("rk-a", did, True)
    s, d = z.status()
    ok(f"Gesperrtes Display: keine Rotation ({s}, {d.get('status')})", d.get("status") == "abgeholt" and "token" not in d, d)
    raum.sperren("rk-a", did, False)
    ok("... Token unveraendert", dev_row(tok) is not None)
    raum.entkoppeln("rk-a", did)
    s, d = z.status()
    with connect() as c:
        n = c.execute("SELECT COUNT(*) FROM raum_device WHERE uid='rk-a' AND name='Rot3'").fetchone()[0]
    ok(f"Entkoppeltes Display: keine Rotation, kein neues Geraet ({s}, {d.get('status')}, {n})", d.get("status") == "abgeholt" and "token" not in d and n == 0, d)
    # gleichzeitige Abholungen: genau ein gueltiges Token
    w, tok1 = abholen_neu(name="Rot4")
    ch = w.ch
    out = []
    th = [threading.Thread(target=lambda: out.append(w.status(ch=ch, adopt=False))) for _ in range(6)]
    [t.start() for t in th]
    [t.join() for t in th]
    toks = [d["token"] for s, d in out if d.get("token")]
    live = [t for t in [tok1] + toks if hallo(t)[0] == 200]
    ok(f"6 gleichzeitige Abholungen nach Verlust: genau ein neues Token, genau eins gueltig ({len(toks)}, {len(live)})", len(toks) == 1 and live == toks, out)
    # Wettlauf Rotation gegen erstes hallo des alten Tokens: danach gilt genau eins
    bad = []
    for i in range(6):
        v, t1 = abholen_neu(name=f"Wett{i}")
        bar = threading.Barrier(2)
        res_ = {}

        def rot():
            bar.wait()
            res_["r"] = v.status()

        def hal():
            bar.wait()
            res_["h"] = hallo(t1)
        th = [threading.Thread(target=rot), threading.Thread(target=hal)]
        [t.start() for t in th]
        [t.join() for t in th]
        t2 = res_["r"][1].get("token")
        alive = [t for t in (t1, t2) if t and dev_row(t)]
        if len(alive) != 1:
            bad.append((i, res_))
    ok(f"Rotation gegen gleichzeitiges hallo: nie zwei oder kein gueltiges Token ({len(bad)} von 6)", not bad, bad)


def codes():
    """Jeder Zustand liefert genau seinen Code; Konto sperren/entsperren ohne neue Kopplung."""
    from saga import raum
    s, d = hallo("")
    ok(f"Ohne Token -> 401 raum_anmeldung_fehlt ({s}, {d.get('code')})", s == 401 and d.get("code") == "raum_anmeldung_fehlt", d)
    s, d = hallo("hkd_" + secrets.token_urlsafe(32))
    ok(f"Fremdes Token (hkd_) -> 401 raum_anmeldung_fehlt ({s})", s == 401 and d.get("code") == "raum_anmeldung_fehlt", d)
    s, d = hallo("sgr_" + secrets.token_urlsafe(32))
    ok(f"Unbekanntes sgr_ -> 401 raum_entkoppelt ({s})", s == 401 and d.get("code") == "raum_entkoppelt", d)
    auth.create_user("rk-k1", PW, "Raum K1")
    did, tok = raum.anlegen("rk-k1", "K1")
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=1 WHERE username='rk-k1'")
    s, d = hallo(tok)
    ok(f"Besitzerkonto gesperrt -> 403 raum_konto_gesperrt ({s}, {d.get('code')})", s == 403 and d.get("code") == "raum_konto_gesperrt"
       and d.get("error") == "Das Konto dieses Raumdisplays ist gesperrt.", d)
    with connect() as c, c:
        c.execute("UPDATE users SET disabled=0 WHERE username='rk-k1'")
    s, d = hallo(tok)
    ok(f"... entsperrt -> 200 mit demselben Token, ohne neue Kopplung ({s})", s == 200, d)
    raum.sperren("rk-k1", did, True)
    s, d = hallo(tok)
    ok(f"Display gesperrt -> 403 raum_gesperrt ({s})", s == 403 and d.get("code") == "raum_gesperrt", d)
    raum.sperren("rk-k1", did, False)
    # Ueber den Admin-Bereich (widerruft alle Zugaenge): gesperrt -> raum_konto_gesperrt, entsperrt -> raum_gesperrt
    # (abgemeldet), Entsperren per Tipp -> 200 mit demselben Token
    uid_id = auth.get_user("rk-k1")["id"]
    s0 = admin_form(f"/users/{uid_id}", {"action": "save", "name": "Raum K1", "disabled": "1"})
    s, d = hallo(tok)
    ok(f"Admin sperrt das Konto -> 403 raum_konto_gesperrt ({s0}, {s}, {d.get('code')})", s0 == 303 and s == 403
       and d.get("code") == "raum_konto_gesperrt", d)
    s0 = admin_form(f"/users/{uid_id}", {"action": "save", "name": "Raum K1"})
    s, d = hallo(tok)
    ok(f"Admin entsperrt -> 403 raum_gesperrt (Grund abgemeldet) ({s0}, {s}, {d.get('code')})", s0 == 303 and s == 403
       and d.get("code") == "raum_gesperrt", d)
    s1, _, _, _ = api("POST", f"/api/settings/raum/{did}/entsperren", who("rk-k1"))
    s, d = hallo(tok)
    ok(f"... Entsperren per Tipp -> 200 mit demselben Token ({s1}, {s})", s1 == 200 and s == 200, d)
    raum_cfg(enabled=False)
    s, d = hallo(tok)
    ok(f"Admin-Schalter aus -> 403 raum_nicht_erlaubt ({s})", s == 403 and d.get("code") == "raum_nicht_erlaubt", d)
    raum_cfg(enabled=True)


def routen():
    """Nur koppeln/start und koppeln/status antworten ohne Anmeldung; alle anderen Raum-Routen lehnen ab."""
    import app
    from fastapi.routing import APIRoute, _IncludedRouter
    rs = []
    for r in app.app.router.routes:
        if isinstance(r, _IncludedRouter):
            rs += [cx.original_route for cx in r.effective_route_contexts()]
        else:
            rs.append(r)
    mine = [r for r in rs if isinstance(r, APIRoute) and (r.endpoint.__module__ or "").startswith("saga.raum")]
    anon = {"/api/raum/v1/koppeln/start", "/api/raum/v1/koppeln/status"}
    paths = {r.path for r in mine}
    ok(f"Neue Routen registriert ({len(mine)} Raum-Routen)", {"/raum/koppeln", "/api/settings/raum/koppeln", "/api/raum/v1/entkoppeln"} | anon <= paths, paths)
    leak = []
    for r in mine:
        if r.path in anon:
            continue
        for m in sorted(r.methods - {"HEAD"}):
            p = r.path.replace("{did}", "1")
            for hdr in ({}, {"X-Saga": "1"}):
                s, hd, raw = req(m, p, dict(hdr, **({"Content-Type": "application/json"} if m != "GET" else {})), "{}" if m != "GET" else None)
                good = s in (401, 403) or (s == 303 and (hd.get("location") or "").startswith("/login"))
                if not good:
                    leak.append(f"{m} {p} {s}")
    ok(f"Ohne Anmeldung: keine andere Raum-Route offen ({len(leak)})", not leak, leak)
    s, d, _, _ = api("POST", "/api/raum/v1/koppeln/start", {"X-Forwarded-For": next_ip()}, {"pubkey": b64(keypair()[1])}, saga=False)
    if s == 200:
        PIDS.append(d["pid"])
    ok(f"koppeln/start geht ohne Anmeldung ({s})", s == 200, d)
    from saga import raum
    _, tok = raum.anlegen("rk-a", "Bereich")
    s, d, _, _ = api("POST", "/api/raum/v1/entkoppeln", {"Authorization": "Bearer " + tok}, {})
    s2, d2, _, _ = api("POST", "/api/settings/raum/koppeln", {"Authorization": "Bearer " + tok}, {"code": "K7Q4MX"})
    s3, _, _ = req("GET", "/raum/koppeln?c=K7Q4MX", {"Authorization": "Bearer " + tok})
    ok(f"sgr_: entkoppeln erreichbar ({s}), Einloesen und Seite -> 403 raum_scope ({s2}, {s3})", s == 200 and s2 == 403
       and d2.get("code") == "raum_scope" and s3 == 403)


# --- Migration 50 ----------------------------------------------------------------------------------------------------
PAIR_COLS = ["pid", "code_hash", "geheimnis_hash", "pubkey", "app_version", "ip_key", "net_key", "challenge", "created", "expires",
             "uid", "name", "raum", "eingeloest", "abgeholt", "device_id"]
PAIR_IDX = ["raum_pair_code_hash_key", "raum_pair_expires", "raum_pair_ip", "raum_pair_net", "raum_pair_pkey"]
_MIG_CODE = """import json, sys, db
if len(sys.argv) > 1:
    db.SCHEMA_VERSION = int(sys.argv[1])
try:
    db.init_schema()
except db.SchemaTooNew:
    print(json.dumps("SchemaTooNew")); sys.exit(0)
c = db.psycopg.connect(db.DATABASE_URL)
cols = [r[0] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' "
                                "AND table_name='raum_pair' ORDER BY ordinal_position")]
idx = sorted(r[0] for r in c.execute("SELECT indexname FROM pg_indexes WHERE schemaname='public' AND tablename='raum_pair'"))
print(json.dumps([db.schema_version(c), cols, idx]))
"""


def _mig_run(url, *args):
    env = dict(os.environ, DATABASE_URL=url, SAGA_SKIP_BACKUP="1", SAGA_SANDBOX="1", PYTHONPATH=HERE)
    r = subprocess.run([sys.executable, "-c", _MIG_CODE, *args], cwd=HERE, env=env, capture_output=True, text=True, timeout=300)
    try:
        return json.loads((r.stdout.strip().splitlines() or ["null"])[-1]), r.stderr[-400:]
    except ValueError:
        return None, (r.stdout[-200:] + r.stderr[-400:])


def migration():
    ok(f"Migration 50 legt raum_pair an, nicht in SCHEMA (Stand {db.SCHEMA_VERSION})", db.SCHEMA_VERSION >= 50
       and "CREATE TABLE IF NOT EXISTS raum_pair" in db.MIGRATIONS[50] and "raum_pair" not in db.SCHEMA)
    ok("raum_pair in der Liste fuer das Zurueckspielen und beim Konto-Loeschen", "raum_pair" in db._restore_tables()
       and "raum_pair" in __import__("saga.userdata", fromlist=["USER_TABLES"]).USER_TABLES)
    real = db.DATABASE_URL
    base = conninfo_to_dict(real).get("dbname") or "saga"
    rid = secrets.token_hex(3)
    names = {k: f"{base}_rk50{k}_{rid}" for k in ("neu", "ohne")}
    url = {k: make_conninfo(real, dbname=n) for k, n in names.items()}
    want = [db.SCHEMA_VERSION, PAIR_COLS, PAIR_IDX]
    try:
        with psycopg.connect(real, autocommit=True) as c:
            for n in names.values():
                c.execute(f'DROP DATABASE IF EXISTS "{n}"')
                c.execute(f'CREATE DATABASE "{n}"')
        out, err = _mig_run(url["neu"])
        ok(f"Frische Datenbank -> Stand {db.SCHEMA_VERSION}, raum_pair mit Spalten und Indizes ({out} {err if not out else ''})",
           out == want, (out, err))
        _mig_run(url["ohne"])
        with psycopg.connect(url["ohne"], autocommit=True) as c:
            c.execute("DROP TABLE raum_pair")
            c.execute("DELETE FROM schema_version WHERE v >= 50")
            v = c.execute("SELECT max(v) FROM schema_version").fetchone()[0]
        ok(f"Stand 49 ohne Tabelle nachgebaut ({v})", v == 49)
        out, err = _mig_run(url["ohne"])
        ok(f"Stand 49 -> {db.SCHEMA_VERSION} ohne Fehler ({out} {err if not out else ''})", out == want, (out, err))
        with psycopg.connect(url["ohne"], autocommit=True) as c:
            c.execute("INSERT INTO raum_pair (pid, code_hash, geheimnis_hash, pubkey, challenge, created, expires) "
                      "VALUES ('rk-mig', 'h', 'g', 'p', 'c', 1, 2)")
            for _ in range(2):
                c.execute(db.MIGRATIONS[50])
            n = c.execute("SELECT count(*) FROM schema_version WHERE v = 50").fetchone()[0]
            rows = c.execute("SELECT count(*) FROM raum_pair").fetchone()[0]
        ok(f"Migration 50 doppelt ausfuehrbar, einmal eingetragen, Zeilen bleiben ({n}, {rows})", n == 1 and rows == 1)
        out, err = _mig_run(url["ohne"])
        ok(f"Zweiter Start: nichts mehr zu tun ({out})", out == want, (out, err))
        out, err = _mig_run(url["neu"], "49")
        ok(f"Version mit Stand 49 startet auf der neuen Datenbank nicht (SchemaTooNew) ({out})", out == "SchemaTooNew", (out, err))
    finally:
        with psycopg.connect(real, autocommit=True) as c:
            for n in names.values():
                c.execute(f'DROP DATABASE IF EXISTS "{n}"')


def main():
    cleanup()
    snap = dict(auth.settings(fresh=True).get("raum") or {})
    raum_cfg(enabled=True, groups=[])
    for u, n, g in (("rk-a", "Raum Koppel A", []), ("rk-b", "Raum Koppel B", []), ("rk-r", "Raum Koppel R", []),
                    ("rk-sp", "Raum Koppel Sp", []), ("rk-x", "Raum Koppel X", []), ("rk-g", "Raum Koppel G", ["rk-gruppe"]),
                    ("rk-adm", "Raum Koppel Admin", [])):
        auth.create_user(u, PW, n, groups=g, is_admin=(u == "rk-adm"))
    try:
        spec()
        x = start()
        tok, did = status_flow(x)
        parallel()
        wettlauf()
        abgelaufen()
        pair_limit()
        konto_gesperrt()
        recht()
        mfa_noetig()
        selbst(tok, did)
        rotation()
        name_raum()
        codes()
        routen()
        start_limit()
        migration()
    finally:
        cleanup()
        auth.save_setting("raum", snap or dict(auth.DEFAULTS["raum"]), clear=() if snap.get("api_key") else ("api_key",))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY_KOPPELN {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
