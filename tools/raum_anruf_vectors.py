#!/usr/bin/env python3
"""Testvektoren fuer die Anruf-Identitaet des Raumdisplays (Ticket 3490, saga/raum_anruf.py) -> tests/vectors/raum_anruf.json.

  python3 tools/raum_anruf_vectors.py gen      Datei neu schreiben (feste Seeds; Ed25519 ist deterministisch -> gleiche Ausgabe)
  python3 tools/raum_anruf_vectors.py check    Datei gegen saga/raum_anruf.py und `cryptography` pruefen (Exit 1 bei Abweichung)

Gegenprobe mit libsodium.js und static/chat-crypto.js (lp): node tools/raum_anruf_vectors.mjs
Inhalt: Zertifikat (Ed25519 ueber lp("saga-raum/v1/anruf-geraet", uid, id, enc_pub, sign_pub)), Tag des Displays und MAC des
Besitzers (HMAC-SHA256 mit dem 16-Byte-Geheimnis s), dazu die Pruefsumme der Display-Schluessel (BLAKE2b-8, 3490). Nur `cryptography` und die Standardbibliothek."""
import base64
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PATH = os.path.join(ROOT, "tests", "vectors", "raum_anruf.json")

from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey  # noqa: E402

RAW = dict(encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)


def seed(tag):
    return hashlib.sha256(("saga-raum-anruf-vector-seed:" + tag).encode()).digest()


def b64(x):
    return base64.b64encode(x).decode()


def lp(*fields):                              # wie saga/chat.py (nicht importiert: das braucht die ganze App)
    import struct
    out = b""
    for f in fields:
        b = f.encode("utf-8") if isinstance(f, str) else bytes(f)
        out += struct.pack(">I", len(b)) + b
    return out


def gruppen(h):                               # Anzeige wie static/raum_anruf.js und am Display: Vierergruppen
    return " ".join(h[i:i + 4] for i in range(0, len(h), 4))


def build():
    import hmac
    uid, anruf_id = "anna", "0123456789abcdef0123456789abcdef"
    ik = Ed25519PrivateKey.from_private_bytes(seed("ident"))
    sk = Ed25519PrivateKey.from_private_bytes(seed("sign"))
    ek = X25519PrivateKey.from_private_bytes(seed("enc"))
    ident_pub, sign_pub, enc_pub = (k.public_key().public_bytes(**RAW) for k in (ik, sk, ek))
    s = seed("s")[:16]
    cmsg = lp("saga-raum/v1/anruf-geraet", uid, anruf_id, enc_pub, sign_pub)
    cert = ik.sign(cmsg)
    tmsg = lp("disp", uid, anruf_id, sign_pub, enc_pub)
    tag = hmac.new(s, tmsg, hashlib.sha256).digest()
    mmsg = lp("owner", ident_pub, cert)
    mac = hmac.new(s, mmsg, hashlib.sha256).digest()
    psmsg = lp("saga-raum/v1/anruf-pruefsumme", sign_pub, enc_pub)
    ps = hashlib.blake2b(psmsg, digest_size=8).digest()
    return {"v": 1, "uid": uid, "id": anruf_id, "ident_seed_hex": seed("ident").hex(), "sign_seed_hex": seed("sign").hex(),
            "enc_seed_hex": seed("enc").hex(), "s_hex": s.hex(), "ident_pub": b64(ident_pub), "sign_pub": b64(sign_pub),
            "enc_pub": b64(enc_pub), "cert_msg_hex": cmsg.hex(), "cert": b64(cert), "tag_msg_hex": tmsg.hex(), "tag": b64(tag),
            "mac_msg_hex": mmsg.hex(), "mac": b64(mac),
            "pruefsumme_msg_hex": psmsg.hex(), "pruefsumme_hex": ps.hex(), "pruefsumme": gruppen(ps.hex())}


def check():
    from saga import raum_anruf as R
    v = json.load(open(PATH))
    want = build()
    bad = [k for k in want if v.get(k) != want[k]]
    d = lambda k: base64.b64decode(v[k])  # noqa: E731
    mod = [R.cert_msg(v["uid"], v["id"], v["enc_pub"], v["sign_pub"]).hex() == v["cert_msg_hex"],
           R.tag_msg(v["uid"], v["id"], v["sign_pub"], v["enc_pub"]).hex() == v["tag_msg_hex"],
           R.mac_msg(v["ident_pub"], v["cert"]).hex() == v["mac_msg_hex"],
           R.hmac_sha256(bytes.fromhex(v["s_hex"]), R.tag_msg(v["uid"], v["id"], v["sign_pub"], v["enc_pub"])) == d("tag"),
           R.hmac_sha256(bytes.fromhex(v["s_hex"]), R.mac_msg(v["ident_pub"], v["cert"])) == d("mac")]
    mod.append(hashlib.blake2b(bytes.fromhex(v["pruefsumme_msg_hex"]), digest_size=8).hexdigest() == v["pruefsumme_hex"]
               and gruppen(v["pruefsumme_hex"]) == v["pruefsumme"])
    from saga.chat import verify
    mod.append(verify(v["ident_pub"], v["cert"], bytes.fromhex(v["cert_msg_hex"])))
    mod.append(not verify(v["ident_pub"], v["cert"], bytes.fromhex(v["cert_msg_hex"]) + b"x"))
    print("Abweichungen gegen cryptography:", bad or "keine", "| gegen saga.raum_anruf:", "ok" if all(mod) else mod)
    return not bad and all(mod)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "gen":
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        with open(PATH, "w") as f:
            json.dump(build(), f, indent=1)
            f.write("\n")
        print("geschrieben:", PATH)
    elif len(sys.argv) > 1 and sys.argv[1] == "check":
        sys.exit(0 if check() else 1)
    else:
        print(__doc__)
