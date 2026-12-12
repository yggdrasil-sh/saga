// Gegenprobe der Anruf-Testvektoren (tests/vectors/raum_anruf.json, erzeugt mit `cryptography`) mit libsodium.js aus
// static/vendor/libsodium und static/chat-crypto.js (lp) - dem Code, den der Browser benutzt.   Aufruf: node tools/raum_anruf_vectors.mjs
import { createRequire } from 'module';
import Module from 'module';
import { readFileSync } from 'fs';
import { dirname, join } from 'path';
import { fileURLToPath } from 'url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);
const SUMO = join(ROOT, 'static/vendor/libsodium/libsodium-sumo.js');
const orig = Module._resolveFilename;
Module._resolveFilename = function (req, ...a) { return req === 'libsodium-sumo' ? SUMO : orig.call(this, req, ...a); };
const sodium = require(join(ROOT, 'static/vendor/libsodium/libsodium-wrappers.js'));
await sodium.ready;
const C = require(join(ROOT, 'static/chat-crypto.js'))(sodium);
const v = JSON.parse(readFileSync(join(ROOT, 'tests/vectors/raum_anruf.json'), 'utf8'));
const res = [];
const ok = (n, c) => { res.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n); };
const hx = (h) => sodium.from_hex(h), b = C.b64, u = C.unb64, hex = (x) => sodium.to_hex(x);

// HMAC-SHA256 mit beliebig langem Schluessel (s hat 16 Byte): Init/Update/Final von libsodium
function hmac(key, msg) {
  const st = sodium.crypto_auth_hmacsha256_init(key);
  sodium.crypto_auth_hmacsha256_update(st, msg);
  return sodium.crypto_auth_hmacsha256_final(st);
}

const ik = sodium.crypto_sign_seed_keypair(hx(v.ident_seed_hex)), sk = sodium.crypto_sign_seed_keypair(hx(v.sign_seed_hex));
const ekPub = sodium.crypto_scalarmult_base(hx(v.enc_seed_hex));
ok('Schluessel', b(ik.publicKey) === v.ident_pub && b(sk.publicKey) === v.sign_pub && b(ekPub) === v.enc_pub);
const cmsg = C.lp('saga-raum/v1/anruf-geraet', v.uid, v.id, u(v.enc_pub, 32), u(v.sign_pub, 32));
ok('cert_msg', hex(cmsg) === v.cert_msg_hex);
const cert = sodium.crypto_sign_detached(cmsg, ik.privateKey);
ok('cert (Ed25519, deterministisch)', b(cert) === v.cert);
ok('cert pruefen', sodium.crypto_sign_verify_detached(u(v.cert, 64), cmsg, u(v.ident_pub, 32)));
ok('cert mit anderer Nachricht ungueltig', !sodium.crypto_sign_verify_detached(u(v.cert, 64), C.lp('x'), u(v.ident_pub, 32)));
const s = hx(v.s_hex);
const tmsg = C.lp('disp', v.uid, v.id, u(v.sign_pub, 32), u(v.enc_pub, 32));
ok('tag_msg', hex(tmsg) === v.tag_msg_hex);
ok('tag', b(hmac(s, tmsg)) === v.tag);
const mmsg = C.lp('owner', u(v.ident_pub, 32), u(v.cert, 64));
ok('mac_msg', hex(mmsg) === v.mac_msg_hex);
ok('mac', b(hmac(s, mmsg)) === v.mac);
// Pruefsumme der Display-Schluessel (Anzeige neben dem QR-Code und auf der Bestaetigungsseite): BLAKE2b-8, Vierergruppen
const pmsg = C.lp('saga-raum/v1/anruf-pruefsumme', u(v.sign_pub, 32), u(v.enc_pub, 32));
ok('pruefsumme_msg', hex(pmsg) === v.pruefsumme_msg_hex);
const ph = hex(sodium.crypto_generichash(8, pmsg));
ok('pruefsumme (BLAKE2b-8)', ph === v.pruefsumme_hex);
ok('pruefsumme Vierergruppen (wie static/raum_anruf.js)', ph.replace(/(.{4})(?=.)/g, '$1 ') === v.pruefsumme);
const bad = res.filter((x) => !x).length;
console.log(bad ? `FEHLER: ${bad}` : 'ALLES GRUEN');
process.exit(bad ? 1 : 0);
