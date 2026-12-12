"""Raumdisplay: Anruf-Identitaet des Displays (Ticket 3490, Stufe 1 Paket 1, saga/raum_anruf.py, Migration 58).

Prueft (HTTP gegen HK_TEST_BASE, dazu im Prozess gegen DATABASE_URL):
- Testvektoren tests/vectors/raum_anruf.json (Zertifikat, Tag, MAC) gegen saga.raum_anruf und die Ed25519-Pruefung aus saga/chat.py.
- Erreichbarkeit: Display-Routen nur mit sgr_ (ohne Token 401 raum_anmeldung_fehlt, Sitzung des Besitzers allein 401, unbekanntes
  Token 401 raum_entkoppelt, gesperrtes Display 403 raum_gesperrt); Besitzer-Routen nur mit Sitzung + X-Saga, sgr_ -> 403 raum_scope.
- Anmelden der Schluessel (Pruefung der Felder, Antwort {bestaetigt, bid}, gleiche Schluessel bestaetigt -> bid null und nur caps
  neu, andere Schluessel -> neue Bestaetigung und Zertifikat weg, Kennung eines anderen Displays -> 409, Grenze je Display -> 429).
- Konten: fremdes Display bzw. fremde bid -> 404 (Besitzer ansehen/bestaetigen, anderes Display abholen), gleiches Konto anderes
  Display -> 404; Identitaet eines anderen Kontos oder falsche Signatur -> abgelehnt; Fehlversuche zaehlen (429).
- Bestaetigung: einmalig (zweites Mal 409), Ablauf nach 10 min (410), Zertifikat/MAC genau einmal abholbar und danach aus der
  Tabelle weg, MAC stimmt mit s ueberein; bestaetigte(uid) nur gegen die aktuelle Chat-Identitaet ("Neu beginnen" -> leer,
  Anmeldung meldet bestaetigt=false mit neuer bid).
- Aufraeumen: Entkoppeln (Besitzer und selbst) loescht Zeilen, Hook on_geraet_weg; Sperren laesst sie stehen; Konto loeschen
  loescht sie; verwaiste Zeilen (Display fehlt) raeumt die naechste Anmeldung weg; USER_TABLES und Liste fuers Zurueckspielen.
- Migration 58 nur additiv (nur CREATE TABLE/INDEX IF NOT EXISTS), alte Displays ohne Anruf-Zeilen laufen unveraendert (hallo).
- Keine Schluessel, Zertifikate oder Geheimnisse in der Ausgabe von anmelden/bestaetigen.
Wegwerf-Konten rar-*, raeumt auf. Umgebung: HK_TEST_BASE, BASE_URL, SESSION_SECRET, Postgres ueber db.py."""
import base64, contextlib, hashlib, hmac, http.client, io, json, os, re, secrets, sys, time, urllib.parse
from itsdangerous import TimestampSigner
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
import auth
from db import connect

B = urllib.parse.urlparse(os.environ.get("HK_TEST_BASE", "http://127.0.0.1:8099"))
S = TimestampSigner(os.environ["SESSION_SECRET"])
PW = "Raum-Anruf-123"
A, BB, C = "rar-a", "rar-b", "rar-c"
RAW = dict(encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
HERE = os.path.dirname(os.path.abspath(__file__))
res = []


def ok(n, c, info=None):
    res.append(bool(c)); print(("OK  " if c else "FAIL"), n + ("" if c or info is None else f" -> {str(info)[:400]}"), flush=True)


def ck(u):
    d = {"uid": u, "name": u, "pwc": time.time() + 5, "lo": secrets.token_hex(6)}
    return S.sign(base64.b64encode(json.dumps(d).encode())).decode()


def call(m, p, who=None, body=None, xsaga=True, ip=None):
    c = http.client.HTTPConnection(B.hostname, B.port, timeout=60)
    h = {"Host": urllib.parse.urlparse(os.environ["BASE_URL"]).netloc, "Accept-Language": "de"}
    if xsaga:
        h["X-Saga"] = "1"
    if ip:
        h["X-Forwarded-For"] = ip
    if isinstance(who, str) and who.startswith("sgr_"):
        h["Authorization"] = "Bearer " + who
    elif who:
        h["Cookie"] = "saga=" + ck(who)
    data = None
    if body is not None or m in ("POST", "PUT", "PATCH"):
        data, h["Content-Type"] = json.dumps({} if body is None else body).encode(), "application/json"
    c.request(m, p, body=data, headers=h)
    r = c.getresponse()
    raw = r.read().decode("utf-8", "replace")
    c.close()
    try:
        d = json.loads(raw)
    except ValueError:
        d = {}
    return r.status, d if isinstance(d, dict) else {"_": d}, raw


def code(d):
    return d.get("code") if isinstance(d, dict) else None


def b64(x):
    return base64.b64encode(x).decode()


def lp(*fields):
    import struct
    out = b""
    for f in fields:
        x = f.encode() if isinstance(f, str) else bytes(f)
        out += struct.pack(">I", len(x)) + x
    return out


class Geraet:
    """Das Anruf-Geraet eines Displays: Schluessel, Kennung, Geheimnis s."""

    def __init__(self, uid):
        self.uid, self.id, self.s = uid, secrets.token_hex(16), secrets.token_bytes(16)
        self.sk, self.ek = Ed25519PrivateKey.generate(), X25519PrivateKey.generate()
        self.sign_pub, self.enc_pub = self.sk.public_key().public_bytes(**RAW), self.ek.public_key().public_bytes(**RAW)

    def tag(self):
        return hmac.new(self.s, lp("disp", self.uid, self.id, self.sign_pub, self.enc_pub), hashlib.sha256).digest()

    def body(self, **kw):
        d = {"id": self.id, "sign_pub": b64(self.sign_pub), "enc_pub": b64(self.enc_pub), "tag": b64(self.tag())}
        d.update(kw)
        return d


class Ident:
    """Chat-Identitaet eines Kontos (nur der oeffentliche Teil steht in der Datenbank)."""

    def __init__(self, uid):
        self.uid, self.k = uid, Ed25519PrivateKey.generate()
        self.pub = self.k.public_key().public_bytes(**RAW)
        self.setzen()

    def setzen(self):
        with connect() as c, c:
            c.execute("DELETE FROM chat_identity WHERE uid=?", (self.uid,))
            c.execute("INSERT INTO chat_identity (uid, ident_pub, backup_pub, backup_sig, bundle, created, updated) VALUES (?,?,?,?,?,?,?)",
                      (self.uid, b64(self.pub), b64(b"\x01" * 32), b64(b"\x02" * 64), "{}", time.time(), time.time()))

    def neu(self):
        """"Neu beginnen": neue Identitaet."""
        self.k = Ed25519PrivateKey.generate()
        self.pub = self.k.public_key().public_bytes(**RAW)
        self.setzen()

    def cert(self, g, uid=None):
        return self.k.sign(lp("saga-raum/v1/anruf-geraet", uid or g.uid, g.id, g.enc_pub, g.sign_pub))

    def post(self, g, cert=None, s=None):
        cert = cert if cert is not None else self.cert(g)
        mac = hmac.new(s or g.s, lp("owner", self.pub, cert), hashlib.sha256).digest()
        return {"cert": b64(cert), "ident_pub": b64(self.pub), "mac": b64(mac)}


def db1(sql, args=()):
    with connect() as c:
        r = c.execute(sql, args).fetchone()
    return r


def cleanup():
    from saga.userdata import delete_user_data
    with connect() as c:
        us = [r[0] for r in c.execute("SELECT username FROM users WHERE username LIKE 'rar-%'").fetchall()]
    for u in us:
        delete_user_data(u, drop_user=True)
    with connect() as c, c:
        for tb in ("raum_anruf_bestaetigung", "raum_anruf_geraet", "raum_device", "chat_identity", "user_kv"):
            c.execute(f"DELETE FROM {tb} WHERE uid LIKE 'rar-%'")
        c.execute("DELETE FROM raum_anruf_geraet WHERE uid LIKE 'rar-%' OR device LIKE 'f0f0%'")
        c.execute("DELETE FROM login_fail WHERE key LIKE 'ra:%rar-%'")


def vektoren():
    from saga import raum_anruf as R
    from saga.chat import verify
    v = json.load(open(os.path.join(HERE, "vectors", "raum_anruf.json")))
    ok("Vektor: cert_msg", R.cert_msg(v["uid"], v["id"], v["enc_pub"], v["sign_pub"]).hex() == v["cert_msg_hex"])
    ok("Vektor: cert (Ed25519) gueltig, andere Nachricht ungueltig",
       verify(v["ident_pub"], v["cert"], bytes.fromhex(v["cert_msg_hex"])) and not verify(v["ident_pub"], v["cert"], b"x"))
    s = bytes.fromhex(v["s_hex"])
    ok("Vektor: tag", R.hmac_sha256(s, R.tag_msg(v["uid"], v["id"], v["sign_pub"], v["enc_pub"])) == base64.b64decode(v["tag"])
       and R.tag_msg(v["uid"], v["id"], v["sign_pub"], v["enc_pub"]).hex() == v["tag_msg_hex"])
    ok("Vektor: mac", R.hmac_sha256(s, R.mac_msg(v["ident_pub"], v["cert"])) == base64.b64decode(v["mac"])
       and R.mac_msg(v["ident_pub"], v["cert"]).hex() == v["mac_msg_hex"])
    sk = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(v["ident_seed_hex"]))
    ok("Vektor: Signatur deterministisch aus dem Seed", sk.sign(bytes.fromhex(v["cert_msg_hex"])) == base64.b64decode(v["cert"]))


def bestaetigen_ganz(ident, g, tok, uid):
    """Display meldet an, Besitzer bestaetigt -> (bid, antwort_des_besitzers)."""
    s, d, _ = call("POST", "/api/raum/v1/anruf/schluessel", tok, g.body())
    bid = d.get("bid")
    s2, d2, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid}", uid, ident.post(g))
    return bid, (s, d), (s2, d2)


def run():
    from saga import raum, raum_anruf as R
    ia, ib = Ident(A), Ident(BB)
    da1, ta1 = raum.anlegen(A, "Kueche", "Raum K")
    da2, ta2 = raum.anlegen(A, "Flur")
    db_, tb = raum.anlegen(BB, "Fremdes Display")
    dc, tc = raum.anlegen(C, "Ohne Identitaet")
    g1, g2, gb = Geraet(A), Geraet(A), Geraet(BB)

    # --- Erreichbarkeit ----------------------------------------------------------------------------------------------
    p = "/api/raum/v1/anruf/schluessel"
    s, d, _ = call("POST", p, None, g1.body())
    ok(f"Schluessel ohne Token -> 401 raum_anmeldung_fehlt ({s}, {code(d)})", s == 401 and code(d) == "raum_anmeldung_fehlt", d)
    s, d, _ = call("POST", p, A, g1.body())
    ok(f"Schluessel mit Sitzung des Besitzers (kein sgr_) -> 401 ({s}, {code(d)})", s == 401 and code(d) == "raum_anmeldung_fehlt", d)
    s, d, _ = call("POST", p, "sgr_" + "x" * 40, g1.body())
    ok(f"Schluessel mit unbekanntem sgr_ -> 401 raum_entkoppelt ({s}, {code(d)})", s == 401 and code(d) == "raum_entkoppelt", d)
    s, d, _ = call("GET", "/api/raum/v1/anruf/bestaetigung/" + "0" * 32, None)
    ok(f"Abholen ohne Token -> 401 ({s})", s == 401, d)
    s, d, _ = call("GET", "/api/settings/raum/anruf/bestaetigung/" + "0" * 32, ta1)
    ok(f"Besitzer-Route mit sgr_ -> 403 raum_scope ({s}, {code(d)})", s == 403 and code(d) == "raum_scope", d)
    s, d, _ = call("POST", "/api/settings/raum/anruf/bestaetigung/" + "0" * 32, ta1, {"cert": "", "ident_pub": "", "mac": ""})
    ok(f"Besitzer-POST mit sgr_ -> 403 raum_scope ({s}, {code(d)})", s == 403 and code(d) == "raum_scope", d)
    s, d, _ = call("GET", "/api/settings/raum/anruf/bestaetigung/" + "0" * 32, None)
    ok(f"Besitzer-Route ohne Sitzung -> 401 ({s})", s == 401, d)
    s, d, _ = call("GET", "/api/settings/raum/anruf/bestaetigung/" + "0" * 32, A, xsaga=False)
    ok(f"Besitzer-Route ohne X-Saga -> 401 ({s})", s == 401, d)
    s, d, _ = call("POST", "/api/settings/raum/anruf/bestaetigung/" + "0" * 32, A, {}, xsaga=False)
    ok(f"Besitzer-POST ohne X-Saga (CSRF) -> 401 ({s})", s == 401, d)
    s, d, _ = call("POST", "/api/raum/v1/hallo", ta1, {"app_version": "0.1"})
    ok(f"altes Display ohne Anruf-Zeilen: hallo unveraendert 200 ({s})", s == 200 and "name" in d, d)
    ok("... und keine Anruf-Zeile entstanden", db1("SELECT count(*) FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))[0] == 0)

    # --- Anmelden: Pruefung der Felder -------------------------------------------------------------------------------
    for name, body in (("Kennung zu kurz", g1.body(id="abcd")), ("Kennung in Grossbuchstaben", g1.body(id=g1.id.upper())),
                       ("Kennung kein Text", g1.body(id=7)), ("sign_pub falsche Laenge", g1.body(sign_pub=b64(b"x" * 31))),
                       ("enc_pub kein Base64", g1.body(enc_pub="!!!")), ("tag fehlt", {k: v for k, v in g1.body().items() if k != "tag"}),
                       ("tag falsche Laenge", g1.body(tag=b64(b"t" * 16))), ("caps kein Objekt", g1.body(caps=[1]))):
        s, d, _ = call("POST", p, ta1, body)
        ok(f"Anmelden: {name} -> 400 ({s}, {code(d)})", s == 400 and code(d) == "raum_anfrage_ungueltig", d)
    ok("... nichts gespeichert", db1("SELECT count(*) FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))[0] == 0)

    # --- Anmelden und Bestaetigen (Normalfall) -----------------------------------------------------------------------
    s, d, _ = call("POST", p, ta1, g1.body(caps={"mikro_aus": False, "ton": True, "unbekannt": 1}))
    bid = d.get("bid")
    ok(f"Anmelden -> 200 {{bestaetigt: false, bid}} ({s})", s == 200 and d.get("bestaetigt") is False and re.fullmatch(r"[0-9a-f]{32}", bid or ""), d)
    row = db1("SELECT uid, device, cert, ident_pub, caps FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))
    caps = row[4] if isinstance(row[4], dict) else json.loads(row[4])
    ok(f"Zeile gespeichert (Konto, Kennung, kein Zertifikat, caps nur bekannte Schalter) ({row})",
       row[0] == A and row[1] == g1.id and row[2] is None and row[3] is None and caps == {"mikro_aus": False, "ton": True}, row)
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid}", ta1)
    ok(f"Abholen vor der Bestaetigung -> wartet ({s})", s == 200 and d == {"status": "wartet"}, d)
    # Konten-Bindung
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid}", ta2)
    ok(f"anderes Display desselben Kontos holt fremde bid -> 404 ({s}, {code(d)})", s == 404, d)
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid}", tb)
    ok(f"Display eines anderen Kontos holt fremde bid -> 404 ({s})", s == 404, d)
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{'f' * 32}", ta1)
    ok(f"unbekannte bid -> 404 ({s})", s == 404, d)
    s, d, _ = call("GET", "/api/raum/v1/anruf/bestaetigung/zu-kurz", ta1)
    ok(f"ungueltige bid -> 404 ({s})", s == 404, d)
    s, d, _ = call("GET", f"/api/settings/raum/anruf/bestaetigung/{bid}", BB)
    ok(f"fremdes Konto sieht die Bestaetigung nicht -> 404 ({s})", s == 404, d)
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid}", BB, ib.post(g1))
    ok(f"fremdes Konto bestaetigt nicht -> 404 ({s})", s == 404, d)
    ok("... Zeile unveraendert (kein Zertifikat)", db1("SELECT cert FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))[0] is None)
    s, d, _ = call("GET", f"/api/settings/raum/anruf/bestaetigung/{bid}", A)
    ok(f"Besitzer sieht Schluessel, Tag und Namen ({s})", s == 200 and d.get("sign_pub") == b64(g1.sign_pub) and d.get("enc_pub") == b64(g1.enc_pub)
       and d.get("tag") == b64(g1.tag()) and d.get("id") == g1.id and d.get("ident_pub") == b64(ia.pub) and d["display"]["name"] == "Kueche"
       and d["display"]["raum"] == "Raum K", d)
    s, d, _ = call("GET", f"/api/settings/raum/anruf/bestaetigung/{bid}", C)
    ok(f"anderes Konto (ohne Identitaet) sieht die Bestaetigung nicht -> 404 ({s})", s == 404, d)

    # --- Bestaetigen: Fehlerfaelle ----------------------------------------------------------------------------------
    pb = f"/api/settings/raum/anruf/bestaetigung/{bid}"
    s, d, _ = call("POST", pb, A, {"cert": "x", "ident_pub": "y", "mac": "z"})
    ok(f"Form kaputt -> 400 ({s})", s == 400 and code(d) == "raum_anfrage_ungueltig", d)
    s, d, _ = call("POST", pb, A, ib.post(g1))
    ok(f"Identitaet eines anderen Kontos -> 409 raum_identitaet ({s}, {code(d)})", s == 409 and code(d) == "raum_identitaet", d)
    fremd = Ed25519PrivateKey.generate()
    bad = ia.post(g1, cert=fremd.sign(lp("saga-raum/v1/anruf-geraet", A, g1.id, g1.enc_pub, g1.sign_pub)))
    s, d, _ = call("POST", pb, A, bad)
    ok(f"Zertifikat mit falschem Schluessel signiert -> 400 raum_signatur ({s}, {code(d)})", s == 400 and code(d) == "raum_signatur", d)
    s, d, _ = call("POST", pb, A, ia.post(g1, cert=ia.cert(g1, uid=BB)))
    ok(f"Zertifikat fuer ein anderes Konto (uid) -> 400 ({s}, {code(d)})", s == 400 and code(d) == "raum_signatur", d)
    s, d, _ = call("POST", pb, A, ia.post(g1, cert=ia.cert(g2)))
    ok(f"Zertifikat fuer ein anderes Geraet (Kennung/Schluessel) -> 400 ({s}, {code(d)})", s == 400 and code(d) == "raum_signatur", d)
    ok("... nichts bestaetigt", db1("SELECT state FROM raum_anruf_bestaetigung WHERE id=?", (bid,))[0] == "offen"
       and db1("SELECT cert FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))[0] is None)

    # --- Bestaetigen: Erfolg, einmalig -------------------------------------------------------------------------------
    s, d, raw = call("POST", pb, A, ia.post(g1))
    ok(f"Bestaetigen -> 200 ({s})", s == 200 and d.get("ok") is True and d["display"]["name"] == "Kueche", d)
    s, d, _ = call("POST", pb, A, ia.post(g1))
    ok(f"zweites Bestaetigen (Wiederholung) -> 409 raum_bestaetigung_benutzt ({s}, {code(d)})", s == 409 and code(d) == "raum_bestaetigung_benutzt", d)
    s, d, _ = call("GET", pb, A)
    ok(f"Ansehen nach dem Bestaetigen -> 409 ({s})", s == 409, d)
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid}", ta1)
    mac_ok = s == 200 and d.get("status") == "bestaetigt" and d.get("id") == g1.id and d.get("ident_pub") == b64(ia.pub)
    ok(f"Abholen -> bestaetigt mit cert, ident_pub, mac ({s})", mac_ok and "cert" in d and "mac" in d, d)
    if mac_ok:
        ok("... MAC stimmt mit dem Geheimnis s ueberein", hmac.compare_digest(base64.b64decode(d["mac"]),
           hmac.new(g1.s, lp("owner", ia.pub, base64.b64decode(d["cert"])), hashlib.sha256).digest()))
        ia.k.public_key().verify(base64.b64decode(d["cert"]), lp("saga-raum/v1/anruf-geraet", A, g1.id, g1.enc_pub, g1.sign_pub))
        ok("... Zertifikat gilt fuer uid, Kennung und Schluessel des Displays", True)
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid}", ta1)
    ok(f"zweites Abholen -> abgeholt, ohne Zertifikat ({s})", s == 200 and d == {"status": "abgeholt"}, d)
    r = db1("SELECT state, cert, mac FROM raum_anruf_bestaetigung WHERE id=?", (bid,))
    ok(f"Zertifikat und MAC nach dem Abholen aus der Bestaetigungs-Tabelle weg ({r[0]})", r == ("abgeholt", None, None), r)
    ok("Zertifikat steht in der Anruf-Geraete-Zeile", db1("SELECT cert, ident_pub, confirmed FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))[0] is not None)
    bs = R.bestaetigte(A)
    ok(f"bestaetigte(A): das Display, mit Schluesseln, caps und Name ({[x['name'] for x in bs]})", len(bs) == 1 and bs[0]["raum_device_id"] == da1
       and bs[0]["device"] == g1.id and bs[0]["sign_pub"] == b64(g1.sign_pub) and bs[0]["caps"] == {"mikro_aus": False, "ton": True}
       and bs[0]["name"] == "Kueche" and bs[0]["gesperrt"] is False, bs)
    ok("bestaetigte(B) leer, bestaetigte(C) leer", R.bestaetigte(BB) == [] and R.bestaetigte(C) == [])

    # --- Erneuern ----------------------------------------------------------------------------------------------------
    s, d, _ = call("POST", p, ta1, g1.body(caps={"mikro_aus": True}))
    ok(f"gleiche Schluessel, schon bestaetigt: bestaetigt=true ohne bid ({s})", s == 200 and d == {"bestaetigt": True, "bid": None}, d)
    c2 = db1("SELECT caps FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))[0]
    ok(f"... nur caps neu (mikro_aus), Zertifikat bleibt ({c2})", c2 == {"mikro_aus": True} and len(R.bestaetigte(A)) == 1, c2)
    s, d, _ = call("POST", p, ta1, g1.body(caps={"mikro_aus": True}, tag=None))
    ok(f"... auch ohne tag ({s})", s == 200 and d.get("bestaetigt") is True, d)
    # Identitaet gewechselt: Zertifikat gilt nicht mehr
    ia.neu()
    ok("nach \"Neu beginnen\": bestaetigte(A) leer (Zeile bleibt)", R.bestaetigte(A) == []
       and db1("SELECT count(*) FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))[0] == 1)
    s, d, _ = call("POST", p, ta1, g1.body())
    bid2 = d.get("bid")
    ok(f"... Anmeldung meldet bestaetigt=false mit neuer bid ({s})", s == 200 and d.get("bestaetigt") is False and bid2 and bid2 != bid, d)
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid}", ta1)
    ok(f"... die alte bid ist weg -> 404 ({s})", s == 404, d)
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid2}", A, {"cert": b64(b"x" * 64), "ident_pub": b64(b"y" * 32), "mac": b64(b"z" * 32)})
    ok(f"... alte Identitaet ist nicht mehr gueltig -> 409 raum_identitaet ({s}, {code(d)})", s == 409 and code(d) == "raum_identitaet", d)
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid2}", A, ia.post(g1))
    ok(f"... mit der neuen Identitaet wieder bestaetigen ({s})", s == 200, d)
    # Bestaetigt, aber die Identitaet wechselt vor dem Abholen: nichts wird ausgeliefert
    ia2 = ia.pub
    ia.neu()
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid2}", ta1)
    ok(f"Identitaet wechselt vor dem Abholen -> 410 abgelaufen, kein Zertifikat ({s})", s == 410 and d == {"status": "abgelaufen"}, d)
    ok("... ident_pub war eine andere", ia2 != ia.pub)
    # Hook und andere Schluessel
    hooks = []
    R.on_geraet_weg(lambda uid, did, grund: hooks.append((uid, did, grund)))
    s, d, _ = call("POST", p, ta1, g1.body())
    bid3 = d["bid"]
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid3}", A, ia.post(g1))
    ok(f"wieder bestaetigt ({s})", s == 200, d)
    dev1 = raum._zeile(ta1)
    st, d = R.anmelden(dev1, Geraet(A).body())               # im Prozess: Hook feuert nur hier
    ok(f"andere Schluessel (gleiches Display, alte bestaetigt) -> neue Bestaetigung, Zertifikat weg, Hook 'erneuert' ({st}, {hooks})",
       st == 200 and d["bestaetigt"] is False and R.bestaetigte(A) == [] and hooks == [(A, da1, "erneuert")], (d, hooks))
    # Kennung eines anderen Displays
    st, d = R.anmelden(raum._zeile(tb), gb.body(id=db1("SELECT device FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))[0]))
    ok(f"Kennung eines anderen Displays -> 409 raum_anruf_kennung_belegt ({st})", st == 409 and d["code"] == "raum_anruf_kennung_belegt", d)
    s, d, _ = call("POST", p, ta2, g2.body())
    ok(f"zweites Display desselben Kontos eigene Kennung ({s})", s == 200 and d.get("bestaetigt") is False, d)

    # --- Ablauf ------------------------------------------------------------------------------------------------------
    s, d, _ = call("POST", p, ta2, g2.body())
    bid4 = d["bid"]
    with connect() as c, c:
        c.execute("UPDATE raum_anruf_bestaetigung SET expires=? WHERE id=?", (time.time() - 5, bid4))
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid4}", ta2)
    ok(f"abgelaufen: Display -> 410 abgelaufen ({s})", s == 410 and d == {"status": "abgelaufen"}, d)
    s, d, _ = call("GET", f"/api/settings/raum/anruf/bestaetigung/{bid4}", A)
    ok(f"abgelaufen: Besitzer sieht -> 410 ({s}, {code(d)})", s == 410 and code(d) == "raum_bestaetigung_abgelaufen", d)
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid4}", A, ia.post(g2))
    ok(f"abgelaufen: Besitzer bestaetigt -> 410 ({s})", s == 410, d)
    ok("... nichts bestaetigt", db1("SELECT cert FROM raum_anruf_geraet WHERE raum_device_id=?", (da2,))[0] is None)
    ok("TTL der Bestaetigung 10 Minuten", R.TTL == 600)
    s, d, _ = call("POST", p, ta2, g2.body())
    s2, d2, _ = call("GET", f"/api/settings/raum/anruf/bestaetigung/{d['bid']}", A)
    ok(f"neue Anmeldung ersetzt die offene Bestaetigung (nur eine je Display) ({s2})", s2 == 200
       and db1("SELECT count(*) FROM raum_anruf_bestaetigung WHERE raum_device_id=?", (da2,))[0] == 1, d2)
    bid5 = d["bid"]

    # --- Grenzen -----------------------------------------------------------------------------------------------------
    didl, tl = raum.anlegen(A, "Grenze")
    gl = Geraet(A)
    sts = [call("POST", p, tl, gl.body())[0] for _ in range(R.ANMELDE_MAX + 2)]
    ok(f"Anmelden: Grenze je Display ({sts.count(200)} x 200, danach 429)", sts[:R.ANMELDE_MAX] == [200] * R.ANMELDE_MAX and sts[-1] == 429, sts)
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{'a' * 32}", tl)
    ok(f"... Abfragen bleiben moeglich ({s})", s == 404, d)
    ip = "203.0.113.77"
    sts = [call("GET", "/api/settings/raum/anruf/bestaetigung/" + secrets.token_hex(16), C, ip=ip)[0] for _ in range(14)]
    ok(f"Besitzer: Fehlversuche (unbekannte bid) werden gezaehlt -> 429 ({sts})", sts[0] == 404 and 429 in sts, sts)
    with connect() as c, c:
        c.execute("DELETE FROM login_fail WHERE key LIKE 'ra:%'")

    # --- Entkoppeln, Sperren, Konto ----------------------------------------------------------------------------------
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid5}", A, ia.post(g2))
    ok(f"zweites Display bestaetigt ({s})", s == 200, d)
    hooks.clear()
    s, d, _ = call("POST", f"/api/settings/raum/{da2}/sperren", A, {})
    ok(f"Sperren ({s})", s == 200, d)
    ok("Sperren laesst die Schluessel und das Zertifikat stehen", db1("SELECT cert FROM raum_anruf_geraet WHERE raum_device_id=?", (da2,))[0] is not None)
    s, d, _ = call("POST", p, ta2, g2.body())
    ok(f"gesperrtes Display: Anmelden -> 403 raum_gesperrt ({s}, {code(d)})", s == 403 and code(d) == "raum_gesperrt", d)
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid5}", ta2)
    ok(f"gesperrtes Display: Abholen -> 403 ({s})", s == 403, d)
    bs = [x for x in R.bestaetigte(A) if x["raum_device_id"] == da2]
    ok("bestaetigte() kennzeichnet gesperrte Displays", bs and bs[0]["gesperrt"] is True, bs)
    s, d, _ = call("POST", f"/api/settings/raum/{da2}/entsperren", A, {})
    s, d, _ = call("DELETE", f"/api/settings/raum/{da2}", A)
    ok(f"Entkoppeln durch den Besitzer ({s})", s == 200, d)
    ok("... Anruf-Zeilen und Bestaetigungen weg", db1("SELECT count(*) FROM raum_anruf_geraet WHERE raum_device_id=?", (da2,))[0] == 0
       and db1("SELECT count(*) FROM raum_anruf_bestaetigung WHERE raum_device_id=?", (da2,))[0] == 0)
    # Hook im Prozess: Entkoppeln ruft on_geraet_weg
    st, d = R.anmelden(raum._zeile(ta1), g1.body())
    ok("im Prozess: Anmelden vor dem Hook-Test", st == 200)
    with connect() as c, c:
        c.execute("UPDATE raum_anruf_geraet SET cert=?, ident_pub=? WHERE raum_device_id=?", ("c", b64(ia.pub), da1))
    hooks.clear()
    raum.entkoppeln(A, da1)
    ok(f"Entkoppeln ruft den Hook on_geraet_weg ({hooks})", hooks == [(A, da1, "entkoppelt")] and db1("SELECT count(*) FROM raum_anruf_geraet WHERE raum_device_id=?", (da1,))[0] == 0, hooks)
    # sich selbst entkoppeln
    dsel, tsel = raum.anlegen(A, "Selbst")
    gs = Geraet(A)
    call("POST", p, tsel, gs.body())
    s, d, _ = call("POST", "/api/raum/v1/entkoppeln", tsel, {})
    ok(f"Display entkoppelt sich selbst ({s}) -> Anruf-Zeilen weg", s == 200 and db1("SELECT count(*) FROM raum_anruf_geraet WHERE raum_device_id=?", (dsel,))[0] == 0
       and db1("SELECT count(*) FROM raum_anruf_bestaetigung WHERE raum_device_id=?", (dsel,))[0] == 0, d)
    s, d, _ = call("POST", p, tsel, gs.body())
    ok(f"danach Token ungueltig -> 401 raum_entkoppelt ({s})", s == 401 and code(d) == "raum_entkoppelt", d)
    # verwaiste Zeilen
    with connect() as c, c:
        c.execute("INSERT INTO raum_anruf_geraet (raum_device_id, uid, device, sign_pub, enc_pub, disp_tag, created) VALUES (?,?,?,?,?,?,?)",
                  (987654321, A, "f0f0" + secrets.token_hex(14), "s", "e", "t", time.time()))
        c.execute("INSERT INTO raum_anruf_bestaetigung (id, raum_device_id, uid, expires, state) VALUES (?,?,?,?,?)",
                  ("f0" * 16, 987654321, A, time.time() + 100, "offen"))
    didv, tv = raum.anlegen(A, "Aufraeumen")
    s, d, _ = call("POST", p, tv, Geraet(A).body())
    ok(f"Zeilen ohne Display (z. B. altes Backup) raeumt die naechste Anmeldung weg ({s})", s == 200
       and db1("SELECT count(*) FROM raum_anruf_geraet WHERE raum_device_id=987654321")[0] == 0
       and db1("SELECT count(*) FROM raum_anruf_bestaetigung WHERE raum_device_id=987654321")[0] == 0, d)

    # Konto loeschen
    gc = Geraet(C)
    s, d, _ = call("POST", p, tc, gc.body())
    s0, d0, _ = call("GET", f"/api/settings/raum/anruf/bestaetigung/{d['bid']}", C)
    ok(f"Konto ohne Chat-Identitaet: Ansehen -> 409 raum_keine_identitaet ({s0}, {code(d0)})", s0 == 409 and code(d0) == "raum_keine_identitaet", d0)
    ic = Ident(C)
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{d['bid']}", C, ic.post(gc))
    ok(f"Konto ohne weiteres: bestaetigt ({s})", s == 200, d)
    from saga.userdata import USER_TABLES, delete_user_data
    ok("beide Tabellen in USER_TABLES", "raum_anruf_geraet" in USER_TABLES and "raum_anruf_bestaetigung" in USER_TABLES)
    hooks.clear()
    delete_user_data(C, drop_user=True)
    R._hook(C, None, "konto")                           # saga.raum.konto_weg laeuft in userdata nach dem Commit; hier wie dort
    ok("Konto loeschen: Anruf-Zeilen und Bestaetigungen weg", db1("SELECT count(*) FROM raum_anruf_geraet WHERE uid=?", (C,))[0] == 0
       and db1("SELECT count(*) FROM raum_anruf_bestaetigung WHERE uid=?", (C,))[0] == 0)
    ok(f"... Hook mit grund konto ({hooks})", (C, None, "konto") in hooks, hooks)
    s, d, _ = call("POST", p, tc, gc.body())
    ok(f"... Token des Displays danach ungueltig -> 401 ({s})", s == 401, d)

    # --- Log: keine Schluessel oder Geheimnisse ----------------------------------------------------------------------
    didg, tg_ = raum.anlegen(A, "Log")
    gg = Geraet(A)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        st, d = R.anmelden(raum._zeile(tg_), gg.body())
        ia.neu()
        R.bestaetigen(A, d["bid"], ia.post(gg), "127.0.0.1")
    out = buf.getvalue()
    geheim = [b64(gg.sign_pub), b64(gg.enc_pub), b64(gg.tag()), b64(gg.s), gg.s.hex(), gg.id, d["bid"], b64(ia.pub), b64(ia.cert(gg))]
    ok(f"Ausgabe von anmelden/bestaetigen ohne Schluessel, Kennung, bid, Zertifikat oder Geheimnis ({out.strip()[:120]!r})",
       out.strip() and not [x for x in geheim if x in out], out)

    # --- Migration und Liste fuers Zurueckspielen -----------------------------------------------------------------------
    import db
    mig = db.MIGRATIONS[58]
    stmts = [x.strip() for x in mig.split(";") if x.strip()]
    only = all(re.match(r"(CREATE TABLE IF NOT EXISTS|CREATE INDEX IF NOT EXISTS|SELECT 1 FROM)", x) for x in stmts)
    ok(f"Migration 58 nur additiv (nur CREATE ... IF NOT EXISTS, {len(stmts)} Anweisungen)", only, [x[:50] for x in stmts if not re.match(r"(CREATE|SELECT)", x)])
    ok(f"SCHEMA_VERSION >= 58 ({db.SCHEMA_VERSION}), Tabellen in der Liste fuers Zurueckspielen",
       db.SCHEMA_VERSION >= 58 and {"raum_anruf_geraet", "raum_anruf_bestaetigung"} <= set(db._restore_tables()))
    ok("kein chat_call/chat_device in Migration 58 (Paket 4)", "chat_call" not in mig and "chat_device" not in mig)


def a1_und_status():
    """A1: bestaetigt, aber noch nicht abgeholt -> Anmeldung nennt dieselbe bid mit abholen=true; Status je Display in /api/settings/raum."""
    from saga import raum
    ia = Ident(A)
    d1, t1 = raum.anlegen(A, "A1 Kueche", "Raum A1")
    d2, t2 = raum.anlegen(A, "A1 Alt")
    g = Geraet(A)
    p = "/api/raum/v1/anruf/schluessel"
    s, st, _ = call("GET", "/api/settings/raum", A)
    row = {x["id"]: x for x in st.get("displays", [])}
    ok(f"Liste: Displays ohne Anruf-Schluessel haben kein Feld anruf ({s})", s == 200 and d1 in row and "anruf" not in row[d1] and "anruf" not in row[d2], st)
    s, d, _ = call("POST", p, t1, g.body())
    bid = d["bid"]
    s, st, _ = call("GET", "/api/settings/raum", A)
    row = {x["id"]: x for x in st["displays"]}
    ok("Liste: angemeldet, nicht bestaetigt -> anruf=offen, altes Display ohne Feld", row[d1].get("anruf") == "offen" and "anruf" not in row[d2], row)
    ok("Liste: keine Schluessel, Zertifikate oder Geheimnisse im Feld", not any(k in json.dumps(st) for k in ("sign_pub", "enc_pub", "cert", "ident_pub", "disp_tag")), st)
    s, d, _ = call("GET", "/api/settings/raum", BB)
    ok("Liste eines anderen Kontos enthaelt das Display nicht", all(x["id"] != d1 for x in d.get("displays", [])), d)
    s, d, _ = call("POST", p, t1, g.body())
    ok(f"A1: noch nicht bestaetigt, erneute Anmeldung -> neue bid, ohne abholen ({s})", d.get("bestaetigt") is False and d.get("bid") != bid and "abholen" not in d, d)
    bid = d["bid"]
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid}", A, ia.post(g))
    ok(f"A1: Besitzer bestaetigt ({s})", s == 200, d)
    s, st, _ = call("GET", "/api/settings/raum", A)
    ok("Liste: bestaetigt -> anruf=bestaetigt", {x["id"]: x for x in st["displays"]}[d1].get("anruf") == "bestaetigt", st)
    s, d, _ = call("POST", p, t1, g.body(caps={"ton": True}))
    ok(f"A1: Display startet neu, meldet dieselben Schluessel -> dieselbe bid, bestaetigt=false, abholen=true ({s})",
       s == 200 and d == {"bestaetigt": False, "bid": bid, "abholen": True}, d)
    ok("A1: Faehigkeiten wurden dabei aktualisiert", db1("SELECT caps FROM raum_anruf_geraet WHERE raum_device_id=?", (d1,))[0] == {"ton": True})
    s, d, _ = call("POST", p, t1, g.body())
    ok(f"A1: nochmal vor dem Abholen -> weiter dieselbe bid ({s})", d.get("bid") == bid and d.get("abholen") is True, d)
    s, d, _ = call("GET", f"/api/raum/v1/anruf/bestaetigung/{bid}", t1)
    ok(f"A1: Abholen klappt danach ({s})", s == 200 and d.get("status") == "bestaetigt" and d.get("cert") and d.get("mac"), d)
    s, d, _ = call("POST", p, t1, g.body())
    ok(f"A1: nach dem Abholen wie bisher bestaetigt=true, bid null ({s})", d == {"bestaetigt": True, "bid": None}, d)
    # Identitaet wechselt zwischen Bestaetigen und neuem Start: nichts wird mehr angeboten, neue Bestaetigung
    g3 = Geraet(A)
    s, d, _ = call("POST", p, t2, g3.body())
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{d['bid']}", A, ia.post(g3))
    ia.neu()
    s, d, _ = call("POST", p, t2, g3.body())
    ok(f"A1: Identitaet gewechselt vor dem Abholen -> neue Bestaetigung ohne abholen ({s})", d.get("bestaetigt") is False and "abholen" not in d and d.get("bid"), d)
    s, st, _ = call("GET", "/api/settings/raum", A)
    row = {x["id"]: x for x in st["displays"]}
    ok("Liste: Konto-Schluessel geaendert -> anruf=neu bei dem Display, das noch das alte Zertifikat hat; offen beim neu angemeldeten",
       row[d1].get("anruf") == "neu" and row[d2].get("anruf") == "offen", row)
    # fremdes Display kann die bid nicht ueber die Anmeldung erfahren
    s, d, _ = call("POST", p, t2, Geraet(A).body())
    ok("A1: andere Schluessel liefern nie eine fremde bid (abholen fehlt)", "abholen" not in d, d)


def mfa_noetig():
    """Richtlinie verlangt einen zweiten Faktor, strenge Sperre aus: Ansehen (GET) bleibt offen wie jede GET-Route
    (zweifaktor_sperre.py), Bestaetigen (POST) -> 403 mfa_setup_required wie POST /api/settings/raum/koppeln, nichts verbraucht."""
    from saga import raum
    snap_mfa = dict(auth.settings(fresh=True).get("mfa") or {})
    ia = Ident(A)
    dm, tm = raum.anlegen(A, "Zweiter Faktor")
    gm = Geraet(A)
    s, d, _ = call("POST", "/api/raum/v1/anruf/schluessel", tm, gm.body())
    bid = d.get("bid")
    try:
        auth.save_setting("mfa", {"require": "all", "oidc_mfa": False, "oidc_acr": ""})
        time.sleep(5.6)
        s, d, _ = call("GET", f"/api/settings/raum/anruf/bestaetigung/{bid}", A)
        ok(f"2FA verlangt (Schalter aus): Ansehen bleibt offen ({s})", s == 200 and d.get("bid") == bid, d)
        s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid}", A, ia.post(gm))
        ok(f"2FA verlangt (Schalter aus): Bestaetigen -> 403 mfa_setup_required ({s}, {code(d)})", s == 403
           and code(d) == "mfa_setup_required" and db1("SELECT state FROM raum_anruf_bestaetigung WHERE id=?", (bid,))[0] == "offen", d)
    finally:
        auth.save_setting("mfa", snap_mfa or {"require": "none", "oidc_mfa": False, "oidc_acr": ""})
        time.sleep(5.6)
    s, d, _ = call("POST", f"/api/settings/raum/anruf/bestaetigung/{bid}", A, ia.post(gm))
    ok(f"Richtlinie wieder aus: dieselbe Bestaetigung geht ({s})", s == 200, d)


def main():
    cleanup()
    snap_raum = dict(auth.settings(fresh=True).get("raum") or {})
    cur = dict(snap_raum or auth.DEFAULTS["raum"])
    cur["api_key"] = ""
    auth.save_setting("raum", dict(cur, enabled=True, groups=[]))
    for u, n in ((A, "Raum Anruf A"), (BB, "Raum Anruf B"), (C, "Raum Anruf C")):
        auth.create_user(u, PW, n)
    time.sleep(5.6)                              # Einstellungen sind 5 s zwischengespeichert
    try:
        vektoren()
        run()
        a1_und_status()
        mfa_noetig()
    finally:
        cleanup()
        auth.save_setting("raum", snap_raum or dict(auth.DEFAULTS["raum"]), clear=() if snap_raum.get("api_key") else ("api_key",))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback
        traceback.print_exc()
        res.append(False)
    print(f"\nRAUMDISPLAY-ANRUF {sum(res)}/{len(res)}", "- ALLES GRUEN" if res and all(res) else "- FEHLER")
    sys.exit(0 if res and all(res) else 1)
