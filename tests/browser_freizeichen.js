// Bugs-DB 3141: Freizeichen beim Anrufer und Klingeln beim Angerufenen bei einem 1:1 ueber einen Knoten (calls.horn +
// horn_all, ab Werk an). Vorher verstummte das Freizeichen, sobald das Geraet der anrufenden Person mit dem Knoten
// verbunden war (hornAdopt: stopTone) - also nach einem Ton, lange bevor jemand abnahm.
// Laeuft aus tests/anrufe_freizeichen.py (eigene Instanz mit saga-media und eingebautem Knoten, HX_TLS_SELF=1).
// Geprueft (Ton ueber OscillatorNode.start mitgeschnitten, Frequenz 425 Hz = Freizeichen, 659/554 Hz = Klingeln):
//  - A ruft B an (nur Ton), B nimmt 30 s nicht ab: A ist mit dem Knoten verbunden, das Freizeichen laeuft im Takt weiter
//    (mindestens 6 Toene in 30 s, auch nach dem Verbinden mit dem Knoten), Puls am Avatar bleibt; B klingelt durchgehend
//  - B nimmt an: das Freizeichen bei A endet (kein neuer Ton ab 2,5 s nach dem Annehmen), Puls weg
//  - zwei weitere Anrufe: B lehnt ab bzw. A bricht ab, waehrend es klingelt - auch dann kein Dauerton bei A
//  - Ereignisfolge beider Seiten (call.*) mit Zeit ab Anrufbeginn - fuer den Bericht im Log
//  - Ticket 3314: Teilnehmerliste mit nur eigenen Geraeten waehrend des Klingelns (FZ_V3=0: ohne me, wie bei chat_v3 aus)
//   SAGA_BASE SAGA_USER/PASS SAGA_USER2/PASS2 [HX_TLS_SELF=1] [FZ_WARTE=30] [FZ_V3=0]
'use strict';
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright-core');
const fs = require('fs'), path = require('path'), os = require('os');
const { ohneEinfuehrung } = require('./lib/erste_schritte');
const E = process.env, BASE = E.SAGA_BASE, WARTE = Number(E.FZ_WARTE || 30) * 1000;
if (!BASE || !E.SAGA_USER || !E.SAGA_USER2) { console.error('SAGA_BASE, SAGA_USER/2 setzen'); process.exit(2); }
const res = [];
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info).slice(0, 1500))); }
async function until(fn, ms = 20000, step = 150) { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn(); if (v) return v; await new Promise(r => setTimeout(r, step)); } return v; }
const TLS_SELF = E.HX_TLS_SELF === '1';
let br;
// Mitschnitt vor jedem Seitenskript: gestartete Toene (Frequenz, Zeit) und Live-Ereignisse der Anrufe
const SPION = () => {
  window.__tones = []; window.__ev = [];
  const st = OscillatorNode.prototype.start;
  OscillatorNode.prototype.start = function () {
    try { window.__tones.push({ f: Math.round(this.frequency.value), t: Date.now() }); } catch (e) { /* egal */ }
    return st.apply(this, arguments);
  };
  document.addEventListener('hk-live', function (e) {
    const d = (e && e.detail) || {}, x = d.data || {};
    if (/^call\./.test(d.type || '')) window.__ev.push({ t: Date.now(), type: d.type, state: x.state, kind: x.kind, dm: !!x.dm, waiting: x.waiting, n: Array.isArray(x.legs) ? x.legs.length : undefined });
  });
};
async function session(user, pass, name) {
  const ctx = await br.newContext(Object.assign({ viewport: { width: 1280, height: 800 }, locale: 'de-DE' }, TLS_SELF ? { ignoreHTTPSErrors: true } : {}));
  await ctx.grantPermissions(['camera', 'microphone'], { origin: BASE });
  await ctx.addInitScript(SPION);
  const p = await ctx.newPage(); p.__errs = [];
  p.on('pageerror', e => { p.__errs.push(e.message); console.log('  [pageerror ' + name + '] ' + e.message); });
  await p.goto(BASE + '/login');
  await p.fill('input[name=username], input#username, input[type=text]', user);
  await p.fill('input[type=password]', pass);
  await Promise.all([p.waitForLoadState('networkidle').catch(() => {}), p.press('input[type=password]', 'Enter')]);
  await p.waitForTimeout(800);
  await ohneEinfuehrung(p);
  return p;
}
const RKF = u => path.join(os.tmpdir(), 'saga-browser-rk-' + BASE.replace(/\W+/g, '_') + '-' + u + '.txt');
async function chatKeys(q, user) {
  await q.goto(BASE + '/chats'); await q.waitForTimeout(2500);
  if (await q.$('.ct-setup-go')) {
    await q.click('.ct-setup-go'); await q.waitForSelector('#ct-rk');
    const rk = (await q.textContent('#ct-rk')).trim(); fs.writeFileSync(RKF(user), rk, { mode: 0o600 });
    await q.click('.hk-actions .btn-primary'); await q.fill('.ct-rk-last', rk.slice(-4));
    await q.click('.ct-setup-done'); await q.waitForSelector('.ct-setup-done', { state: 'detached', timeout: 60000 });
  } else if (await q.$('.ct-rk-go') && fs.existsSync(RKF(user))) {
    await q.click('.ct-rk-go'); await q.fill('.ct-rk-in', fs.readFileSync(RKF(user), 'utf8').trim());
    await q.click('.ct-rk-ok'); await q.waitForSelector('.ct-rk-ok', { state: 'detached', timeout: 60000 });
  }
  await q.waitForTimeout(800);
}
const horn = p => p.evaluate(() => window.HKCalls && window.HKCalls.horn && window.HKCalls.horn());
const tones = (p, f, from) => p.evaluate(([f, from]) => window.__tones.filter(x => x.f === f && x.t >= from).map(x => x.t), [f, from]);
const pulse = p => p.evaluate(() => !!document.querySelector('.cl-win.ringing'));
function folge(name, ev, t0) {
  console.log('  Ereignisse ' + name + ':');
  ev.forEach(x => console.log('    +' + ((x.t - t0) / 1000).toFixed(1) + ' s ' + x.type + (x.state ? ' ' + x.state : '') + (x.kind ? ' ' + x.kind : '')
    + (x.dm ? ' dm' : '') + (x.n !== undefined ? ' legs=' + x.n : '') + (x.waiting !== undefined ? ' waiting=' + x.waiting : '')));
}

(async () => {
  br = await chromium.launch({ channel: E.PW_CHANNEL || 'chromium', headless: true,
    args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'].concat(TLS_SELF ? ['--ignore-certificate-errors'] : []) });
  try {
    const U1 = E.SAGA_USER, U2 = E.SAGA_USER2;
    const a = await session(U1, E.SAGA_PASS, 'A'), b = await session(U2, E.SAGA_PASS2, 'B');
    await chatKeys(a, U1); await chatKeys(b, U2);
    await a.goto(BASE + '/chats#u' + encodeURIComponent(U2)); await a.waitForSelector('#ct-chat:not([hidden])'); await a.waitForTimeout(1000);
    await b.goto(BASE + '/chats'); await b.waitForTimeout(1000);
    const t0 = Date.now();
    await a.click('#ct-call-a');
    const rang = await b.waitForSelector('.cl-ring', { timeout: 20000 }).then(() => Date.now(), () => 0);
    ok('B: eingehender Anruf erscheint (Dialog)', rang > 0);
    const up = await until(async () => { const x = await horn(a); return x && x.up ? Date.now() : 0; }, 20000);
    const h0 = await horn(a);
    ok('A: Anruf laeuft ueber den Knoten und ist mit ihm verbunden, waehrend es klingelt', up && h0 && h0.node, h0 && { node: h0.node, up: h0.up, since: h0.since });
    console.log('  A mit dem Knoten verbunden nach ' + ((up - t0) / 1000).toFixed(1) + ' s, Dialog bei B nach ' + ((rang - t0) / 1000).toFixed(1) + ' s');
    // B nimmt WARTE ms (ab Anrufbeginn) nicht ab
    await a.waitForTimeout(Math.max(0, t0 + WARTE - Date.now()));
    const back = await tones(a, 425, t0), backNach = back.filter(t => t > up + 500);
    console.log('  Freizeichen-Toene bei A (s ab Beginn): ' + back.map(t => ((t - t0) / 1000).toFixed(1)).join(' '));
    const soll = Math.floor(WARTE / 4000) - 1;
    ok(`A: Freizeichen im Takt 4 s ueber ${WARTE / 1000} s ohne Annahme (mindestens ${soll} Toene, ${back.length})`, back.length >= soll, back.length);
    ok(`A: Freizeichen laeuft nach dem Verbinden mit dem Knoten weiter (${backNach.length} Toene danach)`, backNach.length >= soll - 1, backNach.length);
    ok('A: Puls am Avatar (klingelt) bleibt bis zur Annahme', await pulse(a));
    const ring = await tones(b, 659, t0);
    ok(`B: klingelt durchgehend (${ring.length} Klingeltoene in ${WARTE / 1000} s, Dialog noch da)`, ring.length >= Math.floor(WARTE / 2600) - 2 && !!(await b.$('.cl-ring')), ring.length);
    // Ticket 3314: eine Teilnehmerliste kommt waehrend des Klingelns an (z. B. weil ein zweites eigenes Geraet beitritt): nur eigene
    // Endpunkte. Mit chat_v3 aus traegt die Liste kein "me" (roster ohne Konto) - eigene Geraete erkennt der Client dann an der
    // Kennung. Das Freizeichen darf davon nicht enden.
    const meFlag = E.FZ_V3 !== '0';
    const inj = await a.evaluate(async ([user, meFlag]) => {
      const h = window.HKCalls.horn(); if (!h) return null;
      const dv = ((window.HKCalls.room() || {}).legs || [])[0];
      const legs = dv ? [{ device: dv, who: user, name: '', dev_name: 'Web', role: 'member', state: 'active', me: meFlag }] : [];
      if (!legs.length) return { n: 0 };
      legs.push(Object.assign({}, legs[0], { device: 'zweites-eigenes-geraet', role: 'companion', dev_name: 'Handy' }));   // beide eigen
      document.dispatchEvent(new CustomEvent('hk-live', { detail: { type: 'call.roster', data: { call_id: h.id, state: 'ringing', kind: 'group', dm: true, legs } } }));
      return { n: legs.length, me: legs.map(x => x.me), who: legs.map(x => x.who === user) };
    }, [U1, meFlag]);
    const tInj = Date.now();
    await a.waitForTimeout(9000);
    const nachInj = await tones(a, 425, tInj + 500);
    ok(`A: Teilnehmerliste nur mit eigenen Geraeten (me ${meFlag}) beendet das Freizeichen nicht (${nachInj.length} Toene danach)`,
      inj && inj.n >= 2 && nachInj.length >= 1 && await pulse(a), { inj, n: nachInj.length });
    // Ticket 3314: waehrend des Klingelns aendert sich "waiting" (Gegenueber beginnt/beendet ein anderes Gespraech) - die
    // Statuszeile folgt, obwohl A ueber den Knoten schon verbunden ist (since gesetzt); der Ton laeuft weiter
    const stat = () => a.evaluate(() => { const x = document.querySelector('.cl-win .cl-status'); return x && !x.hidden ? x.textContent : ''; });
    const wsend = w => a.evaluate(([id, w]) => document.dispatchEvent(new CustomEvent('hk-live', { detail: { type: 'call.state', data: { call_id: id, state: 'ringing', waiting: w } } })), [h0.id, w]);
    await wsend(true); await a.waitForTimeout(400);
    const s1 = await stat();
    await wsend(false); await a.waitForTimeout(400);
    const s2 = await stat();
    ok('A: waiting aendert sich beim Klingeln - "Klopft an …", danach wieder "Klingelt bei den anderen …"', /Klopft an/.test(s1) && /Klingelt bei den anderen/.test(s2), { s1, s2 });
    ok('A: Puls am Avatar laeuft danach weiter', await pulse(a));
    // B nimmt an
    await b.click('.cl-ring .cl-big');
    const tAcc = Date.now();
    const beide = await until(async () => { const y = await horn(b); return y && y.up; }, 30000);
    ok('B: angenommen, mit dem Knoten verbunden', beide);
    await a.waitForTimeout(Math.max(0, tAcc + 8000 - Date.now()));
    const spaet = (await tones(a, 425, tAcc + 2500));
    ok('A: Freizeichen endet mit der Annahme (kein Ton ab 2,5 s danach)', spaet.length === 0, spaet.map(t => ((t - tAcc) / 1000).toFixed(1)));
    ok('A: Puls am Avatar endet mit der Annahme', !(await pulse(a)));
    const ringNach = await tones(b, 659, tAcc + 1000);
    ok('B: Klingeln endet mit der Annahme', ringNach.length === 0, ringNach.length);
    folge('A (Anrufer)', await a.evaluate(() => window.__ev), t0);
    folge('B (Angerufener)', await b.evaluate(() => window.__ev), t0);
    console.log('  B nahm an nach ' + ((tAcc - t0) / 1000).toFixed(1) + ' s');
    const hang = await a.$('.cl-ctl .cl-red, .cl-win .cl-red');
    if (hang) { await hang.click().catch(() => {}); await a.waitForTimeout(1500); }
    // Pruefung 3141: auch bei Ablehnen (B) und Abbrechen (A) waehrend des Klingelns kein Dauerton bei A
    for (const fall of ['B lehnt ab', 'A bricht ab']) {
      await a.waitForTimeout(4500);                    // Fenster des vorigen Anrufs schliesst nach 3,5 s
      await until(() => a.evaluate(() => { const v = document.getElementById('ct-call-a'); return v && !v.hidden; }), 15000);
      await b.goto(BASE + '/chats'); await b.waitForTimeout(1000);
      const s0 = Date.now();
      await a.click('#ct-call-a');
      const r2 = await b.waitForSelector('.cl-ring', { timeout: 20000 }).then(() => true, () => false);
      const u2 = await until(async () => { const x = await horn(a); return x && x.up; }, 20000);
      await a.waitForTimeout(Math.max(0, s0 + 6000 - Date.now()));
      const vor = await tones(a, 425, s0);
      ok(`${fall}: vorher klingelt es ueber den Knoten mit Freizeichen (${vor.length} Toene)`, r2 && u2 && vor.length >= 2, { r2, u2, n: vor.length });
      const tX = Date.now();
      if (fall === 'B lehnt ab') await b.click('.cl-ring .cl-red');
      else await a.click('.cl-win .cl-red');
      await a.waitForTimeout(9000);
      const nach = await tones(a, 425, tX + 2500);
      ok(`${fall}: Freizeichen bei A endet (kein Ton ab 2,5 s danach)`, nach.length === 0, nach.map(t => ((t - tX) / 1000).toFixed(1)));
      ok(`${fall}: Puls am Avatar bei A endet`, !(await pulse(a)));
      ok(`${fall}: Klingeln bei B endet`, (await tones(b, 659, tX + 2500)).length === 0 && !(await b.$('.cl-ring')));
    }
    ok('Web: keine Seitenfehler', !a.__errs.length && !b.__errs.length, [a.__errs, b.__errs]);
  } catch (e) {
    ok('Ablauf', false, String(e && e.stack || e));
  } finally {
    await br.close();
    const n = res.filter(Boolean).length;
    console.log(`\nFREIZEICHEN Browser ${n}/${res.length} - ${n === res.length ? 'ALLES GRUEN' : 'FEHLER'}`);
    process.exit(n === res.length ? 0 : 1);
  }
})();
