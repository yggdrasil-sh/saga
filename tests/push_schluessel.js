// Mitteilungen im Browser einschalten: static/push.js (keyBytes) macht aus dem oeffentlichen VAPID-Schluessel des Servers (base64url ohne
// Auffuellung, 87 Zeichen) die 65 Bytes fuer pushManager.subscribe. Aufruf: node tests/push_schluessel.js (keine Abhaengigkeiten, kein Server)
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm'), crypto = require('crypto');
const SRC = fs.readFileSync(path.join(__dirname, '../static/push.js'), 'utf8');
const R = []; const ok = (n, c, x) => { R.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' ' + JSON.stringify(x === undefined ? '' : x))); };
const quelle = name => { const m = new RegExp('\\n  function ' + name + '\\([^]*?\\n  }\\n').exec(SRC); if (!m) throw new Error(name + ' nicht gefunden'); return m[0]; };
// atob streng wie im Browser (WHATWG "forgiving-base64"): Laenge nach dem Entfernen von hoechstens zwei '=' nie 1 mod 4, sonst kein '='
const atobStreng = s => {
  let d = s.replace(/[\t\n\f\r ]/g, ''); if (d.length % 4 === 0) d = d.replace(/={1,2}$/, '');
  if (d.length % 4 === 1 || /[^A-Za-z0-9+/]/.test(d)) throw new Error('InvalidCharacterError');
  return Buffer.from(d, 'base64').toString('latin1');
};
const f = vm.runInNewContext('(function(){' + quelle('keyBytes') + quelle('sameKey') + 'return { keyBytes: keyBytes, sameKey: sameKey }; })()', { atob: atobStreng, Uint8Array });
const versuch = s => { try { return Buffer.from(f.keyBytes(s)); } catch (e) { return String(e.message); } };
let gut = 0; const N = 50; let letzter = null;
for (let i = 0; i < N; i++) {
  const e = crypto.createECDH('prime256v1'), pub = e.generateKeys(), s = pub.toString('base64url'), r = versuch(s);
  if (s.length === 87 && Buffer.isBuffer(r) && r.equals(pub)) gut++; else letzter = [s.length, r];
}
ok(`VAPID-Schluessel (87 Zeichen) werden zu ihren 65 Bytes (${gut} von ${N})`, gut === N, letzter);
for (const n of [64, 65, 66, 67]) {
  const b = crypto.randomBytes(n), r = versuch(b.toString('base64url'));
  ok(`${n} Bytes (Rest ${b.toString('base64url').length % 4}) hin und zurueck`, Buffer.isBuffer(r) && r.equals(b), r);
}
const k = crypto.randomBytes(65), kopie = new Uint8Array(k).buffer, anders = new Uint8Array(k); anders[64] ^= 1;
let gleich = null; try { gleich = [f.sameKey(kopie, k.toString('base64url')), f.sameKey(anders.buffer, k.toString('base64url')), f.sameKey(null, 'x')]; } catch (e) { gleich = String(e.message); }
ok('Vorhandenes Abo: gleicher Schluessel erkannt, anderer nicht', JSON.stringify(gleich) === '[true,false,false]', gleich);
console.log(`PUSH-SCHLUESSEL ${R.filter(Boolean).length}/${R.length}`);
process.exit(R.every(Boolean) ? 0 : 1);
