// Saga 3681 (UI-Rework 2/5, Scheibe 2) - Bilder von Apps & Geraete, Verbundene Dienste, API & Zugriffe und Mein Backup in Hell und
// Dunkel (1440 px), API & Zugriffe und Apps & Geraete zusaetzlich schmal (390 px). Erfundene, neutrale Daten aus Attrappen der
// Antworten (page.route); nichts davon wird gespeichert.
//   SAGA_BASE=... SAGA_USER=... SAGA_PASS=... SHOTS=<ordner> [VAR=leer] node tests/browser_einstellungen_dienste_bilder.js
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const E = process.env, BASE = E.SAGA_BASE, USER = E.SAGA_USER, PASS = E.SAGA_PASS, SHOTS = E.SHOTS;
if (!BASE || !USER || !PASS || !SHOTS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS, SHOTS setzen'); process.exit(2); }
const NOW = Math.floor(Date.now() / 1000), D = 86400;
const SCOPES = ['read:pages', 'write:pages', 'read:db', 'write:db', 'read:tasks', 'write:tasks', 'read:files', 'write:files', 'read:comments', 'write:comments', 'read:calendar', 'write:calendar', 'webhooks', 'mcp', 'memory'];
const BK_BASE = { allowed: true, age_ok: true, limits: { max_mb: 2048, min_h: 1, max_schedule: 'daily' }, flow: { state: '', login: null, message: '' }, pending_key: null, keep: 7, cats: { pages: true, templates: true, archive: true, trash: false, versions: true, files: true, comments: true, comments_others: false, tasks: true, bookmarks: true, settings: true }, exclude: [], pages: [], running: false, runs: [] };
const BK_NEU = Object.assign({}, BK_BASE, { target: null, keys: [], schedule: 'off', time: '03:00', weekday: 0, last_ok: null, next: null, ready: false });
const BK_OK = Object.assign({}, BK_BASE, { target: { kind: 'nextcloud', address: 'cloud.sommer.example', user: 'anna', folder: 'Saga-Backup', flow: true, allowed: true }, keys: [{ short: 'age1x7k…q9f2', fp: 'SHA256:ab12cd34' }],
  schedule: 'weekly', time: '03:00', weekday: 6, last_ok: NOW - 2 * D, next: NOW + 5 * D, ready: true, runs: [{ started: NOW - 2 * D, finished: NOW - 2 * D + 40, ok: true, size: 48234496, step: '', error: '' }] });
const MOCK = {
  '/api/settings/apps': { devices: [
    { id: 1, name: 'Firefox auf Linux', created: NOW - 40 * D, last_used: NOW - 60, key: null, current: true, prefix: 'hkd_a1b2' },
    { id: 2, name: 'Annas iPhone', created: NOW - 90 * D, last_used: NOW - 720, key: { id: 5, prefix: 'hk_c3d4', created: NOW - 90 * D, last_used: NOW - 3000 }, current: false, prefix: 'hkd_e5f6' },
    { id: 3, name: 'Pixel 8', created: NOW - 120 * D, last_used: NOW - D, key: null, current: false, prefix: 'hkd_0a9b' },
    { id: 4, name: 'Laptop im Arbeitszimmer', created: NOW - 300 * D, last_used: NOW - 200 * D, key: null, current: false, prefix: 'hkd_7c8d' }],
    keys: [{ id: 9, name: 'Kurzbefehle', prefix: 'hk_9z8y', created: NOW - 20 * D, last_used: null }] },
  '/api/settings/immich': { connected: true, name: 'Anna Sommer', url: 'https://fotos.sommer.example' },
  '/api/bookorbit/status': { connected: true, state: 'expired', url: 'https://buecher.sommer.example', name: 'anna' },
  '/api/settings/nextcloud': { enabled: true, connected: true, server: 'https://cloud.sommer.example', user: 'anna', since: NOW - 30 * D, used: NOW - 3600, flow: {} },
  '/api/account/api-tokens': { enabled: true, tokens: [
    { id: 1, name: 'Home Assistant', prefix: 'sga_ab12', scopes: ['read:tasks', 'write:tasks', 'read:calendar'], created: NOW - 30 * D, expires: NOW + 60 * D, expired: false, revoked: false, last_used: NOW - 180, roots: null },
    { id: 2, name: 'Kurzbefehle', prefix: 'sga_cd34', scopes: ['read:pages'], created: NOW - 85 * D, expires: NOW + 5 * D, expired: false, revoked: false, last_used: NOW - D, roots: null }],
    scopes: SCOPES, max: 10, max_days: 0, unlimited: true, default_days: 90, webhooks: true, mcp: true, oauth: true, sso: false },
  '/api/account/webhooks': { hooks: [{ id: 1, name: 'Einkaufsliste', url: 'https://hooks.sommer.example/saga', active: true, events: ['page.created', 'page.updated'], deliveries: [{ status: 'ok', code: 200 }], last_error: '' }], events: ['page.created', 'page.updated', 'task.done'] },
  '/api/account/oauth-apps': { enabled: true, mcp_url: BASE + '/mcp', apps: [{ id: 1, name: 'Claude', host: 'claude.ai', scopes: ['read:pages', 'write:pages'], created: NOW - 12 * D, last_used: NOW - 7200 }] },
  '/api/account/backup': BK_OK,
  '/api/account/backup/remote': { items: [] },
};
const SHOT = [['apps', 'apps', 1100, true], ['dienste', 'services', 1000, false], ['api', 'access', 2300, true], ['backup', 'backup', 1750, false]];
(async () => {
  const b = await chromium.launch({ channel: E.PW_CHANNEL || undefined }), errs = [];
  for (const theme of ['dark', 'light']) {
    for (const [w, h, suffix, narrow] of [[1440, 0, '1440', false], [390, 844, '390', true]]) {
      const ctx = await b.newContext({ viewport: { width: w, height: h || 900 }, locale: 'de-DE', colorScheme: theme });
      await ctx.addInitScript(t => { try { localStorage.setItem('hk-theme', t); } catch (e) { /* egal */ } }, theme);
      const p = await ctx.newPage(); p.on('pageerror', e => errs.push(String(e)));
      await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
      await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
      let bk = E.VAR === 'leer' ? BK_NEU : BK_OK;
      await p.route(u => /^\/api\//.test(new URL(u).pathname) && !!MOCK[new URL(u).pathname], r => r.request().method() === 'GET' ? r.fulfill({ json: new URL(r.request().url()).pathname === '/api/account/backup' ? bk : MOCK[new URL(r.request().url()).pathname] }) : r.continue());
      for (const [name, key, hh, both] of SHOT) {
        if (w === 390 && !(narrow && both)) continue;
        if (E.NUR && E.NUR.split(',').indexOf(name) < 0) continue;
        if (!h) await p.setViewportSize({ width: w, height: hh });
        await p.goto(BASE + '/dashboard?settings=' + key); await p.waitForTimeout(2000);
        if (w === 390) await p.click('.hk-setnav-i[data-k="' + (key === 'services' ? 'services' : key === 'api' ? 'access' : key) + '"]').catch(() => {});
        await p.waitForTimeout(300);
        await p.screenshot({ path: SHOTS + '/' + name + '-' + theme + '-' + suffix + '.png' });
        if (name === 'backup' && w === 1440 && E.VAR !== 'leer') {              // Vorher-Zustand: nicht eingerichtet
          bk = BK_NEU; await p.goto(BASE + '/dashboard?settings=backup'); await p.waitForTimeout(1800);
          await p.screenshot({ path: SHOTS + '/backup-leer-' + theme + '-' + suffix + '.png' }); bk = BK_OK;
        }
      }
      await ctx.close();
    }
  }
  await b.close();
  console.log(errs.length ? 'FEHLER ' + errs.join(' | ') : 'ALLES GRUEN (Bilder)');
  process.exit(errs.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
