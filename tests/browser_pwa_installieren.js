const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
// PWA installierbar (Bugs-DB 3496): (1) Jede Seite fuer angemeldete Personen verlinkt das Manifest - /notes, /chats und
// /security taten es nicht, dort meldete Chromium per DevTools-Protokoll "no-manifest" und bot kein Installieren an;
// (2) Menue "Als App installieren" im Benutzermenue nur nach dem Ereignis beforeinstallprompt, weg nach appinstalled,
// in der installierten App (display-mode standalone) und in der Einbettung (body.embed); das Ereignis wird abgefangen
// (Standardbanner unterdrueckt) und prompt() genau einmal aufgerufen; (3) mit echtem Chromium (Kanal "chromium", neuer
// Headless-Modus, eigenes Profil): Page.getInstallabilityErrors ohne Fehler und das echte Ereignis kommt auf allen Seiten.
//   SAGA_BASE=http://127.0.0.1:8099 SAGA_USER=konto SAGA_PASS=… [PLAYWRIGHT=…] node tests/browser_pwa_installieren.js
const BASE = process.env.SAGA_BASE || process.env.HK_TEST_BASE, USER = process.env.SAGA_USER, PASS = process.env.SAGA_PASS;
if (!BASE || !USER || !PASS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS setzen'); process.exit(2); }
const fs = require('fs'), os = require('os'), path = require('path');
const bad = []; let n = 0;
const ok = (c, m) => { n++; if (!c) { bad.push(m); console.log('  FEHLT: ' + m); } else console.log('  ok: ' + m); };
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const ITEM = 'Als App installieren';
async function login(p) {
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
}
async function menuHas(p) {
  await p.evaluate(() => document.getElementById('hk-user').click()); await wait(300);
  const has = await p.evaluate((t) => [...document.querySelectorAll('.menu .menu-item')].some((x) => (x.textContent || '').indexOf(t) >= 0), ITEM);
  await p.keyboard.press('Escape'); await wait(150);
  return has;
}
async function fire(p) {
  return p.evaluate(() => { window.__prompted = 0; const e = new Event('beforeinstallprompt', { cancelable: true }); e.prompt = () => { window.__prompted++; return Promise.resolve(); };
    window.dispatchEvent(e); return e.defaultPrevented; });
}
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1400, height: 900 }, locale: 'de-DE' });
  const p = await ctx.newPage(); const errs = []; p.on('pageerror', (e) => errs.push(String(e)));
  await login(p);

  console.log('Manifest auf allen Seiten');
  for (const u of ['/', '/notes', '/chats', '/security', '/dashboard']) {
    await p.goto(BASE + u);
    ok(await p.evaluate(() => { const l = document.querySelector('link[rel=manifest]'); return !!l && l.getAttribute('href') === '/manifest.webmanifest'; }), u + ' verlinkt /manifest.webmanifest');
  }
  const mf = await p.evaluate(async () => (await fetch('/manifest.webmanifest')).json());
  ok(mf.short_name && mf.short_name.length <= 12 && mf.start_url === '/' && mf.scope === '/' && !('id' in mf), 'Manifest: Kurzname <= 12 Zeichen, start_url/scope "/", kein id (' + mf.short_name + ')');

  console.log('Menue');
  await p.goto(BASE + '/notes'); await wait(800);
  ok(!(await menuHas(p)), 'ohne Ereignis kein Eintrag');
  ok(await fire(p), 'Ereignis wird abgefangen (preventDefault)');
  ok(await menuHas(p), 'nach beforeinstallprompt: Eintrag "' + ITEM + '"');
  await p.evaluate(() => document.getElementById('hk-user').click()); await wait(300);
  await p.locator('.menu .menu-item', { hasText: ITEM }).first().click(); await wait(300);
  ok((await p.evaluate(() => window.__prompted)) === 1, 'Klick ruft prompt() genau einmal auf');
  ok(!(await menuHas(p)), 'Ereignis verbraucht: Eintrag weg');
  await fire(p); ok(await menuHas(p), 'neues Ereignis: Eintrag wieder da');
  await p.evaluate(() => window.dispatchEvent(new Event('appinstalled')));
  ok(!(await menuHas(p)), 'nach appinstalled: Eintrag weg');

  console.log('Installierte App und Einbettung');
  const ctx2 = await b.newContext({ viewport: { width: 1400, height: 900 }, locale: 'de-DE' });
  await ctx2.addInitScript(() => {
    const mm = window.matchMedia.bind(window), nop = () => {};
    window.matchMedia = (q) => /display-mode:\s*standalone/.test(q)
      ? { matches: true, media: q, onchange: null, addListener: nop, removeListener: nop, addEventListener: nop, removeEventListener: nop, dispatchEvent: () => false } : mm(q);
  });
  const p2 = await ctx2.newPage(); await login(p2); await p2.goto(BASE + '/notes'); await wait(800);
  await fire(p2); ok(!(await menuHas(p2)), 'display-mode standalone: kein Eintrag');
  await p.goto(BASE + '/notes'); await wait(800);
  await p.evaluate(() => document.body.classList.add('embed')); await fire(p); ok(!(await menuHas(p)), 'Einbettung (body.embed): kein Eintrag');
  // Huelle (HK.host.kind), auch wenn sie sich erst NACH dem Ereignis meldet: geprueft wird beim Oeffnen des Menues
  await p.goto(BASE + '/notes'); await wait(800);
  await fire(p); ok(await menuHas(p), 'Huelle: vor der Meldung der Huelle Eintrag da');
  await p.evaluate(() => { HK.host.kind = 'tauri'; }); ok(!(await menuHas(p)), 'Huelle meldet sich nach dem Ereignis (HK.host.kind): kein Eintrag');
  ok(!errs.length, 'keine Seitenfehler' + (errs.length ? ': ' + errs[0] : ''));
  await b.close();

  console.log('Echtes Chromium (Installierbarkeit)');
  let ctx3 = null, dir = null;
  try {
    dir = fs.mkdtempSync(path.join(os.tmpdir(), 'saga-pwa-'));
    ctx3 = await chromium.launchPersistentContext(dir, { channel: 'chromium' });
  } catch (e) { console.log('  uebersprungen: Kanal "chromium" nicht startbar (' + String(e.message).split('\n')[0] + ')'); }
  if (ctx3) {
    await ctx3.addInitScript(() => { window.__bip = 0; window.addEventListener('beforeinstallprompt', () => { window.__bip++; }); });
    const p3 = await ctx3.newPage(); await login(p3);
    for (const u of ['/', '/notes', '/chats', '/security']) {
      await p3.goto(BASE + u); await wait(2500);
      const c = await ctx3.newCDPSession(p3); const r = await c.send('Page.getInstallabilityErrors'); await c.detach();
      const ids = r.installabilityErrors.map((x) => x.errorId);
      ok(!ids.length, u + ': keine Installierbarkeits-Fehler ' + JSON.stringify(ids));
      ok((await p3.evaluate(() => window.__bip)) >= 1, u + ': Chromium sendet beforeinstallprompt');
    }
    await ctx3.close(); fs.rmSync(dir, { recursive: true, force: true });
  } else if (dir) fs.rmSync(dir, { recursive: true, force: true });
  console.log(bad.length ? '\nFEHLER ' + bad.length + '/' + n : '\nPWA-INSTALLIEREN ' + n + '/' + n + ' - ALLES GRUEN');
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
