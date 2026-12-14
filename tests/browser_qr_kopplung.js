// QR-Kopplung mit Bestaetigung im Web (Ticket 3660): Einstellungen -> Apps & Geraete -> "App per QR-Code anmelden".
// Die "App" ist hier die Reihe selbst (fetch auf /app/pair und /app/pair/poll mit dem Code aus dem Kopplungslink).
// Geprueft: nach dem Scan verschwindet der QR-Code, der Wartekasten zeigt Geraet, Plattform, Adresse (gleiche Adresse) und
// Benutzer; der Geraetename erscheint als Text (kein HTML); "Zulassen" -> die App holt ihr Token ab, das Web meldet
// "ist angemeldet" und listet das Geraet; "Ablehnen" -> die App bekommt 403; zweiter Scan -> Hinweis auf den Konflikt.
//   SAGA_BASE=… SAGA_USER=… SAGA_PASS=… node tests/browser_qr_kopplung.js
'use strict';
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const E = process.env, BASE = E.SAGA_BASE, USER = E.SAGA_USER, PASS = E.SAGA_PASS;
if (!BASE || !USER || !PASS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS setzen'); process.exit(2); }
const res = [];
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK   ' : 'FAIL ') + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info).slice(0, 800))); }
async function app(path, body) {
  const r = await fetch(BASE + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  let d = null; try { d = await r.json(); } catch (e) { /* leer */ }
  return { s: r.status, d };
}
async function until(fn, ms = 10000, step = 150) { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn(); if (v) return v; await new Promise(r => setTimeout(r, step)); } return v; }

(async () => {
  const b = await chromium.launch({ channel: E.PW_CHANNEL || undefined }), errs = [];
  try {
    const ctx = await b.newContext({ viewport: { width: 1300, height: 900 }, locale: 'de-DE' });
    const p = await ctx.newPage(); p.on('pageerror', e => errs.push(String(e)));
    await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
    await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
    await p.goto(BASE + '/dashboard?settings=apps');
    await p.waitForSelector('.hk-set-apps', { timeout: 15000 });
    const qrBtn = '.hk-set-apps button:has-text("App per QR-Code anmelden")';

    async function newCode() {
      await p.click(qrBtn);
      await p.waitForSelector('.hk-qr:not([hidden]) img', { timeout: 10000 });
      const link = await p.inputValue('.hk-qr-link input');
      return new URL(link).searchParams.get('c');
    }
    const ask = () => p.evaluate(() => { const a = document.querySelector('.hk-pair-ask'); return a && !a.hidden ? a.textContent : ''; });
    const st = () => p.evaluate(() => { const s = document.querySelector('.hk-qr .hk-status'); return s ? s.textContent : ''; });

    // --- 1. Zulassen ----------------------------------------------------------------------------------------------------
    let code = await newCode();
    ok('QR-Code und Hinweis "hier bestätigen" sichtbar', await p.evaluate(() => /hier bestätigen/.test(document.querySelector('.hk-qr').textContent)));
    const dev = 'pq-<b>Pixel</b> 8';
    let r = await app('/app/pair', { code, device: dev, platform: 'android', confirm: true });
    ok('App: Scan -> 202 mit poll', r.s === 202 && r.d && r.d.poll, r);
    const poll = r.d && r.d.poll;
    const txt = await until(ask, 8000);
    ok('Wartekasten erscheint mit Geraet, Plattform, Adresse, gleicher Adresse und Benutzer',
       txt && txt.includes(dev) && /Android/.test(txt) && /127\.0\.0\.1/.test(txt) && /gleiche Adresse wie dieser Browser/.test(txt)
       && /möchte sich als .+ anmelden/.test(txt) && /Nur zulassen, wenn deine App gerade „Bitte im Browser bestätigen“ zeigt\./.test(txt), txt);
    ok('Geraetename als Text, nicht als HTML', await p.evaluate(() => !document.querySelector('.hk-pair-ask b')));
    ok('QR-Code und Kopplungslink ab dem Scan ausgeblendet', await p.evaluate(() => !document.querySelector('.hk-qr img') && !document.querySelector('.hk-qr-link')));
    r = await app('/app/pair/poll', { poll });
    ok('App: vor dem Zulassen kein Token (202)', r.s === 202 && !(r.d || {}).device_token, r);
    await p.click('.hk-pair-allow');
    r = await until(async () => { const x = await app('/app/pair/poll', { poll }); return x.s === 200 && x; }, 8000, 1100);
    ok('Zulassen -> App holt Token ab', r && r.d.device_token && r.d.device_token.startsWith('hkd_'), r);
    const done = await until(async () => /ist angemeldet/.test(await st()) && await st(), 8000);
    ok('Web meldet "ist angemeldet"', done, await st());
    ok('Geraet steht in der Liste', await until(() => p.evaluate(n => [...document.querySelectorAll('.hk-set-apps .hk-tok strong')].some(x => x.textContent === n), dev), 6000));
    ok('Wartekasten weg', !(await ask()));

    // --- 2. Ablehnen ----------------------------------------------------------------------------------------------------
    code = await newCode();
    r = await app('/app/pair', { code, device: 'pq-Fremd', platform: 'ios', confirm: true });
    const poll2 = r.d && r.d.poll;
    ok('zweiter Code: Wartekasten (iOS)', /pq-Fremd/.test(await until(ask, 8000)) && /iOS/.test(await ask()), await ask());
    await p.click('.hk-pair-deny');
    ok('Ablehnen -> Web meldet "Abgelehnt"', await until(async () => /Abgelehnt/.test(await st()), 6000), await st());
    r = await app('/app/pair/poll', { poll: poll2 });
    ok('Ablehnen -> App bekommt 403 denied, kein Token', r.s === 403 && r.d.denied === true && !r.d.device_token, r);

    // --- 3. zweiter Scan -> Konflikt ------------------------------------------------------------------------------------
    code = await newCode();
    await app('/app/pair', { code, device: 'pq-Erster', platform: 'linux', confirm: true });
    r = await app('/app/pair', { code, device: 'pq-Zweiter', platform: 'linux', confirm: true });
    ok('zweiter Scan -> 409', r.s === 409 && r.d.conflict === true, r);
    ok('Web zeigt den Konflikt-Hinweis', await until(async () => /Zwei Geräte haben diesen Code gescannt/.test(await st()), 8000), await st());
    ok('... ohne Zulassen-Knopf', !(await ask()));

    // --- 4. alte App (ohne confirm): Web bleibt beim QR-Code ---------------------------------------------------------------
    code = await newCode();
    r = await app('/app/pair', { code, device: 'pq-Alt' });
    ok('alte App -> 426 upgrade', r.s === 426 && r.d.upgrade === true, r);
    await p.waitForTimeout(2500);
    ok('... Web zeigt weiter den QR-Code, kein Wartekasten', await p.evaluate(() => !!document.querySelector('.hk-qr img')) && !(await ask()));
    ok('keine Skriptfehler', !errs.length, errs);
  } catch (e) {
    ok('Ablauf ohne Ausnahme', false, String(e && e.stack || e));
  } finally {
    await b.close().catch(() => {});
  }
  console.log(`\nBROWSER-QR-KOPPLUNG ${res.filter(Boolean).length}/${res.length}` + (res.every(Boolean) ? ' - ALLES GRUEN' : ' - FEHLER'));
  process.exit(res.length && res.every(Boolean) ? 0 : 1);
})();
