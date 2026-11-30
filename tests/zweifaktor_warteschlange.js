// 2777/2787 (Server-Schalter mfa_strict): die 429-Warteschlange fuer POST /signal (Bugs-DB 2437, static/horn.js RateQueue,
// static/calls.js rateRetry) wiederholt 403 mfa_setup_required nie und laeuft nicht in eine Schleife - auch nicht mit
// Bodies, die schon vor der Sperre wegen 429 warteten. Ohne Browser, ohne Server (wie tests/horn_logik.js).
//   node tests/zweifaktor_warteschlange.js
'use strict';
const H = require('../static/horn.js');
const res = [];
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info))); }

const MFA = { status: 403, data: { error: 'x', code: 'mfa_setup_required', mfa_setup: true, url: '/security' } };
const R429 = { status: 429, data: { retry_after: 1 } };
const fk = JSON.stringify({ t: 'fkey', n: 1, key: 'k' }), st = JSON.stringify({ t: 'state', mic: true });

// --- Erkennung und Entscheidung ------------------------------------------------------------------------------------
{
  ok('Code wie der Server', H.MFA_CODE === 'mfa_setup_required');
  ok('mfaBlocked: 403 mit Code (e.data.code bzw. e.code)', H.mfaBlocked(MFA) && H.mfaBlocked({ status: 403, code: 'mfa_setup_required' }));
  ok('mfaBlocked: andere Fehler nicht', !H.mfaBlocked({ status: 403, data: { error: 'x' } }) && !H.mfaBlocked(R429)
     && !H.mfaBlocked({ status: 401, data: { code: 'mfa_setup_required' } }) && !H.mfaBlocked(null) && !H.mfaBlocked(undefined));
  ok('rateStep: 403 mfa_setup_required -> nie wiederholen (auch beim ersten Versuch)', [0, 1, 2].every(n => H.rateStep(MFA, n, 0) === null));
  ok('rateStep: 429 wie bisher (retry_after, hoechstens RATE.MAX)', H.rateStep(R429, 0, 0) === 1000 && H.rateStep(R429, H.RATE.MAX, 0) === null);
  ok('rateStep: alles ausser 429 nie', [400, 401, 403, 409, 500, 502].every(s => H.rateStep({ status: s, data: {} }, 0, 0) === null)
     && H.rateStep(null, 0, 0) === null);
}

// --- Halt ----------------------------------------------------------------------------------------------------------
{
  const q = new H.RateQueue(), live = ['a', 'b'];
  const b = { a: fk, b: st }, t1 = q.park(b, q.supersede(b));
  q.halt();
  ok('halt: schon wartende Bodies werden nicht mehr faellig', Object.keys(q.due(t1, live, 'me', true)).length === 0);
  const t2 = q.park(b, q.supersede(b));
  ok('halt: nichts Neues wird zurueckgestellt', Object.keys(q.due(t2, live, 'me', true)).length === 0 && Object.keys(q.m).length === 0);
}

// --- Ablauf wie static/calls.js (hornSend + rateRetry) mit gespielter Uhr: 429, danach nur noch 403 mfa -------------
// Der Server antwortet zuerst 429 (Ratenbegrenzung), danach - Schalter eben an, Richtlinie verschaerft - immer 403 mfa.
function run(answers, opts) {
  opts = opts || {};
  const q = new H.RateQueue(), timers = [];
  let sends = 0, now = 0, blocked = false;
  function respond() { const a = answers[Math.min(sends, answers.length - 1)]; sends++; return a; }
  function send(bodies, tried, since) {
    if (blocked && opts.flag) return;                                   // HK.mfaBlocked: keine neue Sendung
    if (!tried) since = q.supersede(bodies);
    const e = respond();
    if (!e) return;                                                      // angekommen
    if (H.mfaBlocked(e)) { q.halt(); blocked = true; return; }           // calls.js: nie wiederholen, Seite geht zur Einrichtung
    const x = H.resendable(bodies); if (!Object.keys(x).length) return;
    const ms = H.rateStep(e, tried, 0); if (ms == null) return;
    const tok = q.park(x, since);
    timers.push({ at: now + ms, fn: function () {
      if (blocked && opts.flag) { q.halt(); return; }
      const d = q.due(tok, ['a', 'b'], 'me', true);
      if (Object.keys(d).length) send(d, tried + 1, since);
    } });
  }
  send({ a: fk, b: st }, 0, 0);
  if (opts.second) send({ a: JSON.stringify({ t: 'fkey', n: 2, key: 'k2' }) }, 0, 0);
  let steps = 0;
  while (timers.length && steps < 1000) {
    timers.sort((x, y) => x.at - y.at);
    const t = timers.shift(); now = t.at; t.fn(); steps++;
  }
  return { sends, steps, left: timers.length, parked: Object.keys(q.m).length, off: !!q.off };
}
{
  const r = run([R429, MFA]);
  ok(`429 -> Wiederholung -> 403 mfa: genau 2 Sendungen, danach still (${JSON.stringify(r)})`,
     r.sends === 2 && r.left === 0 && r.parked === 0 && r.off && r.steps === 1, r);
  const r2 = run([MFA]);
  ok(`sofort 403 mfa: 1 Sendung, kein Zeitgeber (${JSON.stringify(r2)})`, r2.sends === 1 && r2.steps === 0 && r2.off, r2);
  const r3 = run([R429, R429, R429, R429]);
  ok(`Gegenprobe 429 ohne mfa: endet nach RATE.MAX Wiederholungen (${r3.sends} Sendungen)`, r3.sends === 1 + H.RATE.MAX && r3.left === 0, r3);
  const r4 = run([R429, R429, MFA], { second: true, flag: true });
  ok(`zwei wartende Sendungen, dann 403 mfa: keine weitere Sendung nach der Sperre (${JSON.stringify(r4)})`,
     r4.sends <= 3 && r4.left === 0 && r4.parked === 0 && r4.off, r4);
}

console.log(`\nZWEIFAKTOR-WARTESCHLANGE ${res.filter(Boolean).length}/${res.length}` + (res.every(Boolean) ? ' - ALLES GRUEN' : ' - FEHLER'));
process.exit(res.every(Boolean) ? 0 : 1);
