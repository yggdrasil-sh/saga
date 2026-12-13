// 2785: Beitritt (POST /api/calls/<id>/join) mit 429 (Ratenbegrenzung je Konto) im Web - einmal nach retry_after wiederholen.
// Zwei Browser, freie Gruppe aus A und B; A startet einen Videoanruf, B tritt ueber HKCalls.join bei. Das 429 liefert
// page.route (die Anfrage erreicht den Server nicht, zaehlt dort also nicht gegen CALL_RATE).
//   F1: erstes /join 429 (retry_after 2) -> Hinweis im Fenster, genau ein zweites /join, B ist verbunden
//   F2: jedes /join 429 -> genau zwei /join, danach Fehlermeldung, Anruf fuer B beendet (kein dritter Versuch)
//   F4: 429 mit retry_after 60 (> 15 s) -> genau ein /join, kein Hinweis, sofort Fehlermeldung
//   F3: erstes /join 429 (retry_after 8), B legt waehrend des Wartens auf -> kein zweites /join
//   SAGA_BASE=... SAGA_USER/PASS SAGA_USER2/PASS2 [PLAYWRIGHT=...] node tests/browser_beitritt_429.js
'use strict';
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright-core');
const fs = require('fs'), path = require('path'), os = require('os');
const { MEDIEN_ARGS } = require('./lib/medien');
const E = process.env, BASE = E.SAGA_BASE;
if (!BASE || !E.SAGA_USER || !E.SAGA_PASS || !E.SAGA_USER2 || !E.SAGA_PASS2) { console.error('SAGA_BASE, SAGA_USER/PASS, SAGA_USER2/PASS2 setzen'); process.exit(2); }
const res = [];
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info).slice(0, 800))); }
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function until(fn, ms = 20000, step = 200) { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn(); if (v) return v; await sleep(step); } return v; }
async function session(browser, user, pass) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: 'de-DE' });
  await ctx.grantPermissions(['camera', 'microphone'], { origin: BASE });
  const p = await ctx.newPage();
  p.on('pageerror', e => console.log('  [pageerror ' + user + '] ' + e.message));
  await p.goto(BASE + '/login');
  await p.fill('input[name=username], input#username, input[type=text]', user);
  await p.fill('input[type=password]', pass);
  await Promise.all([p.waitForLoadState('networkidle').catch(() => {}), p.press('input[type=password]', 'Enter')]);
  await p.waitForTimeout(800);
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
const st = p => p.evaluate(() => window.HKCalls && window.HKCalls.state());
const winText = p => p.evaluate(() => { const w = document.querySelector('.cl-win'); return w ? w.textContent : ''; }).catch(() => '');
const inRoom = p => p.evaluate(() => !!(window.HKCalls && window.HKCalls.room()));

// route: Antworten fuer die ersten n /join mit 429 (retry_after), danach durchlassen; n = Infinity: immer 429. Zaehlt alle /join.
async function sperre(p, n, ra) {
  const z = { gesamt: 0, t: [] };
  await p.unroute('**/api/calls/*/join').catch(() => {});
  await p.route('**/api/calls/*/join', r => {
    if (r.request().method() !== 'POST') return r.continue();
    z.gesamt++; z.t.push(Date.now());
    if (z.gesamt <= n) return r.fulfill({ status: 429, contentType: 'application/json', headers: { 'Retry-After': String(ra) },
      body: JSON.stringify({ error: 'Zu viele Anrufe in kurzer Zeit.', retry_after: ra }) });
    return r.continue();
  });
  return z;
}

(async () => {
  const origin = new URL(BASE).origin;
  const browser = await chromium.launch({ channel: E.PW_CHANNEL || 'chrome', headless: true,
    args: [...MEDIEN_ARGS, '--unsafely-treat-insecure-origin-as-secure=' + origin, '--autoplay-policy=no-user-gesture-required'] });
  const U1 = E.SAGA_USER, U2 = E.SAGA_USER2;
  try {
    const a = await session(browser, U1, E.SAGA_PASS), b = await session(browser, U2, E.SAGA_PASS2);
    await chatKeys(a, U1); await chatKeys(b, U2);
    const d0 = await a.evaluate(() => window.HKChat.state().device);
    const mk = await a.evaluate(([m, d]) => window.HK.api('POST', '/api/chats', { kind: 'free', members: m, device: d }).then(r => r, e => ({ err: e.message })), [[U2], d0]);
    ok('freie Gruppe angelegt', mk && mk.chat, mk);
    const gid = mk.chat.id;
    await a.goto(BASE + '/chats#c' + gid); await b.goto(BASE + '/chats#c' + gid);
    await a.waitForSelector('#ct-chat:not([hidden])');
    for (const p of [a, b]) await until(() => p.evaluate(() => !!(window.HKLive && window.HKLive.state().sse)), 15000);
    await until(() => a.evaluate(() => { const v = document.getElementById('ct-call-v'); return v && !v.hidden; }), 10000);
    // A startet einen neuen Anruf (ein 2-Personen-Anruf endet, wenn B ihn verlaesst: je Fall ein frischer)
    const neu = async () => {
      await a.goto(BASE + '/chats#c' + gid); await a.waitForSelector('#ct-chat:not([hidden])'); await sleep(800);
      await a.click('#ct-call-v'); await sleep(1500);
      const go = await a.$('.cl-hint .cl-hint-go'); if (go) await go.click();
      return until(() => a.evaluate(() => { const r = window.HKCalls.room(); return r && r.id; }), 20000);
    };
    const verbunden = p => p.evaluate(() => { const r = window.HKCalls.room(), h = window.HKCalls.horn && window.HKCalls.horn();
      return !!r && ((h && h.up) || r.links.some(l => l.connected)); }).catch(() => false);
    let cid = await neu();
    ok('Anruf von A laeuft', cid, cid);
    if (!cid) throw new Error('kein Anruf');

    // --- F1: ein 429, dann klappt es -----------------------------------------------------------------------------------
    let z = await sperre(b, 1, 2);
    await b.evaluate(id => { window.HKCalls.join(id, 'member', true); }, cid);
    ok('F1: Hinweis "wird gleich wiederholt" im Anruffenster', await until(async () => /gleich wiederholt/.test(await winText(b)), 8000), await winText(b));
    ok('F1: nur ein /join im Warten (kein Sofort-Neuversuch)', z.gesamt === 1, z.gesamt);
    ok('F1: B verbunden', await until(() => verbunden(b), 30000));
    ok('F1: genau zwei /join, zweites frueh genug nach retry_after (>= 1,8 s)', z.gesamt === 2 && z.t[1] - z.t[0] >= 1800 && z.t[1] - z.t[0] < 6000, z);
    ok('F1: Hinweis nach Erfolg weg', !/gleich wiederholt/.test(await winText(b)), await winText(b));
    await b.click('.cl-win .cl-red'); await until(async () => !(await inRoom(b)), 8000);
    await sleep(1500); cid = await neu(); await b.goto(BASE + '/chats#c' + gid); await until(() => b.evaluate(() => !!(window.HKLive && window.HKLive.state().sse)), 15000);

    // --- F2: immer 429 -> nur ein Wiederholungsversuch, dann Fehler ----------------------------------------------------
    z = await sperre(b, Infinity, 1);
    await b.evaluate(id => { window.HKCalls.join(id, 'member', true); }, cid);
    ok('F2: Fehlermeldung nach dem zweiten 429, Anruf fuer B beendet', await until(async () => !(await inRoom(b)) && /zu viele/i.test(await winText(b)), 12000), await winText(b));
    await sleep(2500);
    ok('F2: genau zwei /join (kein dritter Versuch)', z.gesamt === 2, z.gesamt);
    ok('F2: B nicht im Anruf', !(await inRoom(b)));

    // --- F3: Auflegen waehrend des Wartens ------------------------------------------------------------------------------
    await b.reload(); await until(() => b.evaluate(() => !!(window.HKLive && window.HKLive.state().sse)), 15000);   // altes Fenster (F2) weg
    z = await sperre(b, 1, 6);
    await b.evaluate(id => { window.HKCalls.join(id, 'member', true); }, cid);
    ok('F3: Hinweis im Fenster', await until(async () => /gleich wiederholt/.test(await winText(b)), 8000), await winText(b));
    await b.click('.cl-win .cl-red');
    await sleep(8500);
    ok('F3: nach Auflegen kein zweites /join', z.gesamt === 1, z.gesamt);
    ok('F3: B nicht im Anruf', !(await inRoom(b)));

    // --- F4: retry_after 60 (> 15 s) -> kein Wiederholversuch, sofort Fehler -----------------------------------------------
    await b.reload(); await until(() => b.evaluate(() => !!(window.HKLive && window.HKLive.state().sse)), 15000);
    z = await sperre(b, Infinity, 60);
    await b.evaluate(id => { window.HKCalls.join(id, 'member', true); }, cid);
    ok('F4: sofort Fehlermeldung des Servers', await until(async () => !(await inRoom(b)) && /zu viele/i.test(await winText(b)), 4000), await winText(b));
    ok('F4: kein Hinweis "wird gleich wiederholt"', !/gleich wiederholt/.test(await winText(b)));
    await sleep(2500);
    ok('F4: genau ein /join', z.gesamt === 1, z.gesamt);
  } catch (e) { ok('Lauf ohne Ausnahme', false, String(e && e.stack || e)); }
  finally { await browser.close().catch(() => {}); }
  const bad = res.filter(x => !x).length;
  console.log(bad ? 'FEHLER: ' + bad + ' von ' + res.length : 'ALLES GRUEN (' + res.length + ' Pruefungen)');
  process.exit(bad ? 1 : 0);
})();
