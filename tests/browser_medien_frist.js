// Bugs-DB 3403: haengt getUserMedia (Stub antwortet nie), hat die Medienanfrage im Web-Anruf eine Frist (static/calls.js,
// mediaHint): Meldung statt ewigem "Bitte erlauben", Anruf frei (C leer), zweiter Anruf geht, Gegenueber klingelte nie;
// ein spaeter Stream wird gestoppt. Die Fristen sind per window.HKCalls.mediaFrist verkuerzt.
//   F1  Anrufen: Stub haengt, Berechtigung 'granted' -> Meldung nach der Frist, kein Klingeln bei B, Stand frei
//   F2  zweiter Anruf danach (Stub echt) klingelt bei B (kein "Du telefonierst gerade schon")
//   F3  Stream kommt nach der Frist doch noch -> alle Spuren beendet (Mikrofon nicht offen)
//   F4  Berechtigung 'prompt' (Rueckfrage offen) -> nach ms noch kein Abbruch, erst nach prompt
//   F5  Absage im Browser-Dialog (NotAllowedError) -> sofort die bisherige Meldung "nicht erlaubt"
//   F6  Annehmen: Stub haengt bei B -> Meldung, B frei, A sieht ein Ende
//   SAGA_BASE=... SAGA_USER/PASS SAGA_USER2/PASS2 [PLAYWRIGHT=...] node tests/browser_medien_frist.js
'use strict';
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright-core');
const fs = require('fs'), path = require('path'), os = require('os');
const { MEDIEN_ARGS } = require('./lib/medien');
const E = process.env, BASE = E.SAGA_BASE;
if (!BASE || !E.SAGA_USER || !E.SAGA_PASS || !E.SAGA_USER2 || !E.SAGA_PASS2) { console.error('SAGA_BASE, SAGA_USER/PASS, SAGA_USER2/PASS2 setzen'); process.exit(2); }
const res = [];
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info).slice(0, 1200))); }
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function until(fn, ms = 20000, step = 100) { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn(); if (v) return v; await sleep(step); } return v; }

async function session(browser, user, pass) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: 'de-DE' });
  await ctx.grantPermissions(['camera', 'microphone'], { origin: BASE });
  // getUserMedia-Stub: mode 'real' (Original), 'hang' (Antwort nie, Aufloeser in held), 'deny' (NotAllowedError);
  // perm: Antwort von permissions.query ('granted' | 'prompt'); gelieferte Streams in streams (Spuren pruefen)
  await ctx.addInitScript(() => {
    const md = navigator.mediaDevices; if (!md) return;
    const orig = md.getUserMedia.bind(md);
    const G = window.__gum = { mode: 'real', held: [], streams: [], perm: 'granted', calls: 0 };
    md.getUserMedia = function (c) {
      G.calls++;
      if (G.mode === 'deny') return Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));
      if (G.mode === 'hang') return new Promise(res => G.held.push(() => orig(c).then(s => { G.streams.push(s); res(s); })));
      return orig(c).then(s => { G.streams.push(s); return s; });
    };
    if (navigator.permissions) navigator.permissions.query = () => Promise.resolve({ get state() { return G.perm; } });
  });
  const p = await ctx.newPage();
  p.on('pageerror', e => console.log('  [pageerror ' + user + '] ' + e.message));
  if (E.DEBUG) p.on('console', m => console.log('  [console ' + user + '] ' + m.text()));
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
const gum = (p, o) => p.evaluate(o => Object.assign(window.__gum, o), o);
const frist = (p, ms, prompt) => p.evaluate(([ms, prompt]) => { window.HKCalls.mediaFrist = { ms, prompt }; }, [ms, prompt]);
const winText = p => p.evaluate(() => { const w = document.querySelector('.cl-win'); return w ? w.textContent : ''; }).catch(() => '');
const frei = p => p.evaluate(() => !window.HKCalls.state() && !window.HKCalls.busy());
const MELDUNG = /nicht rechtzeitig geantwortet/;

(async () => {
  const origin = new URL(BASE).origin;
  const browser = await chromium.launch({ channel: E.PW_CHANNEL || 'chrome', headless: true,
    args: [...MEDIEN_ARGS, '--unsafely-treat-insecure-origin-as-secure=' + origin, '--autoplay-policy=no-user-gesture-required'] });
  try {
    const a = await session(browser, E.SAGA_USER, E.SAGA_PASS), b = await session(browser, E.SAGA_USER2, E.SAGA_PASS2);
    await chatKeys(a, E.SAGA_USER); await chatKeys(b, E.SAGA_USER2);
    await a.goto(BASE + '/chats#u' + encodeURIComponent(E.SAGA_USER2)); await a.waitForSelector('#ct-chat:not([hidden])'); await a.waitForTimeout(1200);
    await b.goto(BASE + '/chats'); await b.waitForTimeout(1500);
    await frist(a, 1500, 4000); await frist(b, 1500, 4000);

    // F1: Anrufen, getUserMedia haengt
    await gum(a, { mode: 'hang' });
    const t0 = Date.now();
    await a.click('#ct-call-a');
    const msg = await until(async () => MELDUNG.test(await winText(a)), 8000);
    const dt = Date.now() - t0;
    ok('F1 Anrufen: nach der Frist die Meldung statt ewigem "Bitte erlauben"', msg && dt >= 1300 && dt < 6000, { msg, dt, text: (await winText(a)).slice(0, 200) });
    ok('F1 Anruf ist frei (kein Zustand, nicht beschaeftigt)', await until(() => frei(a), 3000));
    ok('F1 Gegenueber klingelte nie', !(await b.isVisible('.cl-ring')));
    ok('F1 getUserMedia wurde genau einmal gefragt', (await a.evaluate(() => window.__gum.calls)) === 1);

    // F3: der haengende Aufruf kommt nach der Frist doch noch -> Spuren sofort gestoppt
    await a.evaluate(() => window.__gum.held.splice(0).forEach(f => f()));
    const ended = await until(() => a.evaluate(() => { const S = window.__gum.streams; return S.length > 0 && S.every(s => s.getTracks().length > 0 && s.getTracks().every(t => t.readyState === 'ended')); }), 5000);
    ok('F3 spaeter Stream: alle Spuren beendet, Mikrofon nicht offen', ended, await a.evaluate(() => window.__gum.streams.map(s => s.getTracks().map(t => t.kind + ':' + t.readyState))));
    ok('F3 nach dem spaeten Stream weiter frei, kein Anruf entstanden', await frei(a));

    // F2: zweiter Anruf (Stub echt) geht, B klingelt
    await a.click('.cl-ctl .cl-red, .cl-pill').catch(() => {});
    await a.evaluate(() => { const w = document.querySelector('.cl-win'); if (w) w.remove(); });
    await gum(a, { mode: 'real' });
    await a.click('#ct-call-a');
    const rang = await until(() => b.isVisible('.cl-ring'), 15000);
    const spaet = await winText(a);
    ok('F2 zweiter Anruf: B klingelt, keine Meldung "telefonierst gerade schon"', rang && !/telefonierst/.test(spaet), spaet.slice(0, 200));
    await a.click('.cl-ctl .cl-red').catch(() => {});
    await until(() => frei(a), 10000); await until(async () => !(await b.isVisible('.cl-ring')), 10000);
    await a.evaluate(() => { const w = document.querySelector('.cl-win'); if (w) w.remove(); });

    // F4: Rueckfrage offen (prompt): nach ms noch kein Abbruch, erst nach prompt
    await gum(a, { mode: 'hang', perm: 'prompt', calls: 0 });
    const t1 = Date.now();
    await a.click('#ct-call-a');
    await sleep(2800);
    ok('F4 Rueckfrage offen: nach ms (1,5 s) noch kein Abbruch', !MELDUNG.test(await winText(a)) && !(await frei(a)), (await winText(a)).slice(0, 200));
    const msg4 = await until(async () => MELDUNG.test(await winText(a)), 6000);
    const dt4 = Date.now() - t1;
    ok('F4 danach Abbruch nach prompt (4 s)', msg4 && dt4 >= 3800 && dt4 < 9000, { dt4 });
    ok('F4 Anruf frei', await until(() => frei(a), 3000));
    await a.evaluate(() => { window.__gum.held.splice(0).forEach(f => f()); const w = document.querySelector('.cl-win'); if (w) w.remove(); });

    // F5: Absage im Browser-Dialog: bisheriger Weg, sofort
    await gum(a, { mode: 'deny', perm: 'granted' });
    const t5 = Date.now();
    await a.click('#ct-call-a');
    const msg5 = await until(async () => /nicht erlaubt/.test(await winText(a)), 4000);
    ok('F5 Absage: sofort "nicht erlaubt", nicht die Fristmeldung', msg5 && Date.now() - t5 < 1400 && !MELDUNG.test(await winText(a)), (await winText(a)).slice(0, 200));
    await sleep(1800);
    ok('F5 Fristmeldung kommt danach nicht nachtraeglich', !MELDUNG.test(await winText(a)));
    await a.evaluate(() => { const w = document.querySelector('.cl-win'); if (w) w.remove(); });
    await gum(a, { mode: 'real' });

    // F6: Annehmen, B's getUserMedia haengt
    await sleep(21000);                                   // Bremse: hoechstens 3 Anrufe/min je Person
    await gum(b, { mode: 'hang' });
    await a.click('#ct-call-a');
    ok('F6 B klingelt', await until(() => b.isVisible('.cl-ring'), 15000));
    await b.click('.cl-ring .cl-big');
    const msg6 = await until(async () => MELDUNG.test(await winText(b)), 8000);
    ok('F6 Annehmen: nach der Frist die Meldung bei B', msg6, (await winText(b)).slice(0, 200));
    ok('F6 B ist frei', await until(() => frei(b), 3000));
    const endA = await until(() => a.evaluate(() => !window.HKCalls.state()), 10000);
    ok('F6 A sieht ein Ende (Anruf nicht mehr aktiv)', endA, await winText(a));
    await b.evaluate(() => window.__gum.held.splice(0).forEach(f => f()));
    ok('F6 spaeter Stream bei B: Spuren beendet', await until(() => b.evaluate(() => { const S = window.__gum.streams; return S.length > 0 && S.every(s => s.getTracks().every(t => t.readyState === 'ended')); }), 5000));
  } catch (e) { ok('Ablauf ohne Ausnahme', false, String(e && e.stack || e).slice(0, 600)); }
  finally { await browser.close(); }
  const n = res.filter(Boolean).length;
  console.log(`\nBROWSER-MEDIEN-FRIST ${n}/${res.length} - ` + (n === res.length ? 'ALLES GRUEN' : 'FEHLER'));
  process.exit(n === res.length ? 0 : 1);
})();
