// 2.6 (Bugs-DB 2441, Entscheidung 30.11.): gedrosselte Nachforderung im Knoten-Anruf ohne Browser.
// Empfaenger (static/frame-e2e.js needDue, Horn.decrypt): nokey UND auth (kid-Ueberlauf) fordern nach - seit NEED_MS plus
// Streuung nur Unlesbares, je Sender hoechstens eine Anforderung je Fenster, Fenster verdoppelt sich ohne Erfolg bis NEED_MAX,
// ein lesbarer Rahmen setzt zurueck; auch ein Sender ganz ohne fkey (n = -1, Sitzung 0000...). 100 Empfaenger streuen.
// Sender (static/horn.js ResendQueue): Anfragende sammeln (RESEND.MS + Streuung), in einer Anfrage beantworten, je Empfaenger
// hoechstens einmal je RESEND.EVERY.
//   node tests/horn_nachfordern.js
'use strict';
const F = require('../static/frame-e2e.js');
const H = require('../static/horn.js');
const res = [];
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info))); }
function rng(seed) { let x = seed >>> 0 || 1; return function () { x ^= x << 13; x >>>= 0; x ^= x >>> 17; x ^= x << 5; x >>>= 0; return x / 4294967296; }; }

(async function () {
  const C = F.C;
  // --- needDue: Frist, Fenster, Verdoppeln, Deckel ---------------------------------------------------------------------
  {
    const p = { ok: 0, bad: 0, needAt: 0, needN: 0 }, z = () => 0, at = [];
    for (let t = 1000; t <= 200000; t += 50) if (F.needDue(p, t, z)) at.push(t);
    const gaps = at.slice(1).map((x, i) => x - at[i]);
    ok('erste Anforderung nach NEED_MS (2 s ab dem ersten Fehler)', at[0] === 1000 + C.NEED_MS, at.slice(0, 3));
    ok('Fenster verdoppelt sich ohne Erfolg: 5, 10, 20, dann 30 s (Deckel)', gaps.slice(0, 5).join() === '5000,10000,20000,30000,30000', gaps.slice(0, 6));
    ok('in 200 s hoechstens ' + at.length + ' Anforderungen je Sender (vorher alle 5 s: ~40)', at.length <= 9);
    const q = { ok: 0, bad: 0, needAt: 0, needN: 0 };
    F.needDue(q, 1000, () => 0.5);
    ok('Streuung: 0,5 -> erste Anforderung 2,5 s nach dem ersten Fehler', !F.needDue(q, 3499, () => 0.5) && F.needDue(q, 3500, () => 0.5));
    ok('NEED_JIT 1 s, NEED_MAX 30 s', C.NEED_JIT === 1000 && C.NEED_MAX === 30000 && C.NEED_EVERY === 5000 && C.NEED_MS === 2000);
  }
  // --- 100 Empfaenger verlieren denselben Sender gleichzeitig: gestreut ------------------------------------------------
  {
    const r = rng(7), first = [];
    for (let i = 0; i < 100; i++) {
      const p = { ok: 0, bad: 0, needAt: 0, needN: 0 };
      for (let t = 0; t <= 4000; t += 10) if (F.needDue(p, t, r)) { first.push(t); break; }
    }
    first.sort((a, b) => a - b);
    const span = first[first.length - 1] - first[0], maxIn100 = Math.max(...first.map(x => first.filter(y => y >= x && y < x + 100).length));
    ok(`100 Empfaenger: Anforderungen ueber ${span} ms gestreut, hoechstens ${maxIn100} je 100 ms`, first.length === 100 && span >= 800 && maxIn100 <= 25,
       { span, maxIn100 });
  }
  // --- Horn: nokey ohne fkey, auth (kid-Ueberlauf), Rueckstellung -----------------------------------------------------
  {
    const needs = [], Hn = new F.Horn({ onNeed: (from, n, s) => needs.push({ from, n, s }), rnd: () => 0 });
    const K1 = new Uint8Array(32).fill(1), K2 = new Uint8Array(32).fill(2);
    const fk2 = await F.frameKey(K2), audio = new Uint8Array(60).fill(7);
    const fr = async (key, n, ts) => F.encryptFrame(key.ck, audio, 1, n % C.RING, 1234, ts, ts);
    // Sender ganz ohne fkey: frueher keine Nachforderung (kein Zustand) - jetzt n = -1, Sitzung 0000...
    for (let t = 0; t <= 2100; t += 20) await Hn.decrypt('aa', await fr(fk2, 16, t + 1), 'audio', undefined, t);
    ok('Sender ohne jeden fkey: Nachforderung mit n = -1 und Sitzung 0000000000000000',
       needs.length === 1 && needs[0].from === 'aa' && needs[0].n === -1 && needs[0].s === '0000000000000000', needs);
    // kid-Ueberlauf: Empfaenger haelt n = 0 (kid 0), Sender ist bei n = 16 (kid 0, anderer Schluessel) -> auth
    needs.length = 0;
    const s = 'abcdef0123456789';
    await Hn.peerKey('bb', 0, K1, s, 0);
    let why = null;
    for (let t = 0; t <= 2100; t += 20) why = await Hn.decrypt('bb', await fr(fk2, 16, t + 1), 'audio', undefined, t);
    ok('kid-Ueberlauf liefert auth und fordert nach 2 s nach (n = 0, Sitzung des Senders)',
       why === 'auth' && needs.length === 1 && needs[0].n === 0 && needs[0].s === s, { why, needs });
    for (let t = 2120; t <= 6900; t += 20) await Hn.decrypt('bb', await fr(fk2, 16, t + 1), 'audio', undefined, t);
    ok('... im Fenster (5 s) keine zweite Anforderung', needs.length === 1, needs.length);
    await Hn.peerKey('bb', 16, K2, s, 7000);
    const out = await Hn.decrypt('bb', await fr(fk2, 16, 7001), 'audio', undefined, 7000);
    ok('nachgeschickter fkey n = 16 ersetzt den alten Platz, Rahmen lesbar', out instanceof Uint8Array);
    ok('... lesbarer Rahmen setzt das Fenster zurueck', Hn.peers.get('bb').needN === 0 && Hn.peers.get('bb').bad === 0);
    // boeser Sender: Schluessel wirklich falsch -> Anforderungen werden seltener (Verdoppeln), kein Sturm
    needs.length = 0;
    const Hb = new F.Horn({ onNeed: () => needs.push(1), rnd: () => 0 });
    await Hb.peerKey('cc', 0, K1, s, 0);
    for (let t = 0; t <= 120000; t += 100) await Hb.decrypt('cc', await fr(fk2, 0, t + 1), 'audio', undefined, t);
    ok(`falscher Schluessel 2 min lang: ${needs.length} Anforderungen (nach 2, 7, 17, 37, 67, 97 s; vorher alle 5 s: 24)`, needs.length === 6, needs.length);
  }
  // --- Sender: ResendQueue ---------------------------------------------------------------------------------------------
  {
    const Q = new H.ResendQueue();
    const d0 = Q.add('a', 1000, () => 0), d1 = Q.add('b', 1010, () => 0.9), d2 = Q.add('a', 1020, () => 0);
    ok('erste Anfrage plant einen Termin (RESEND.MS + Streuung), weitere sammeln sich', d0 === H.RESEND.MS && d1 === 0 && d2 === 0, [d0, d1, d2]);
    ok('... ein Termin beantwortet alle Anfragenden in einer Liste', Q.take(1250).sort().join() === 'a,b');
    ok('je Empfaenger hoechstens einmal je RESEND.EVERY', Q.add('a', 1250 + H.RESEND.EVERY - 1, () => 0) === null
       && Q.add('a', 1250 + H.RESEND.EVERY, () => 0.5) === H.RESEND.MS + Math.floor(0.5 * H.RESEND.JIT));
    ok('Streuung bleibt in [MS, MS + JIT)', new H.ResendQueue().add('x', 0, () => 0.9999) < H.RESEND.MS + H.RESEND.JIT
       && new H.ResendQueue().add('x', 0, () => -3) === H.RESEND.MS && new H.ResendQueue().add('', 0) === null);
    // 100 Empfaenger fragen binnen 1 s: wenige Anfragen statt 100
    const R = new H.ResendQueue(), r = rng(3);
    let due = null, sends = 0, served = 0;
    for (let t = 0; t <= 1500; t += 10) {
      if (due !== null && t >= due) { served += R.take(t).length; sends++; due = null; }
      for (let i = 0; i < 100; i++) if (Math.floor(i * 10) === t) { const ms = R.add('d' + i, t, r); if (ms) due = t + ms; }
    }
    if (due !== null) { served += R.take(due).length; sends++; }
    ok(`100 Nachforderungen in 1 s -> ${sends} Anfragen, ${served} beantwortet`, served === 100 && sends <= 5, { sends, served });
  }
  console.log(`\nHORN-NACHFORDERN ${res.filter(Boolean).length}/${res.length}` + (res.every(Boolean) ? ' - ALLES GRUEN' : ' - FEHLER'));
  process.exit(res.every(Boolean) ? 0 : 1);
})().catch(function (e) { console.log('FAIL Ausnahme ' + (e && e.stack || e)); process.exit(1); });
