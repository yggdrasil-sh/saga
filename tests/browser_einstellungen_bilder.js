// Saga 3681 (UI-Rework 2/5, Scheibe 1) - Bilder der Konto-Bereiche (Profil, Darstellung & Sprache, Sicherheit, Mitteilungen)
// in Hell und Dunkel (1440 px) und schmal (390 px). Mit erfundenen, neutralen Daten: Name, E-Mail, Passkey, Geraete und
// Verbunden-Schalter kommen aus Attrappen der Antworten (page.route), nichts davon wird gespeichert.
//   SAGA_BASE=... SAGA_USER=... SAGA_PASS=... SHOTS=<ordner> node tests/browser_einstellungen_bilder.js
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const E = process.env, BASE = E.SAGA_BASE, USER = E.SAGA_USER, PASS = E.SAGA_PASS, SHOTS = E.SHOTS;
if (!BASE || !USER || !PASS || !SHOTS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS, SHOTS setzen'); process.exit(2); }
const NOW = Math.floor(Date.now() / 1000);
const MOCK = {
  '/api/account/security': { supported: true, enabled: true, required: false, methods: ['password', 'passkey', 'totp'], user: 'anna',
    passkeys: [{ id: 1, name: 'Annas MacBook', created: NOW - 20 * 86400, last_used: null, synced: false }], totp: true, totp_since: NOW - 20 * 86400,
    recovery_left: 10, recovery_total: 10, passkey_problem: '' },
  '/api/account/federation': { federation: true, directory: true, handle: '~abcdefghijklmnop' },
  '/api/push': { server: { enabled: true, webpush: true, ntfy: true, apns: false, vapid_public: 'AAAA' },
    devices: [{ id: 2, type: 'apns', name: 'Annas iPhone', where: 'APNs', encrypted: true, last_ok: NOW - 3600, last_error: '', this_device: false },
      { id: 3, type: 'unifiedpush', name: 'Pixel 8', where: 'ntfy', encrypted: true, last_ok: NOW - 7200, last_error: '', this_device: false }],
    categories: ['share', 'comment', 'assign', 'chat', 'publish', 'jobs'], settings: { cats: { share: true, comment: true, assign: true, chat: true, publish: true, jobs: true }, names: true,
      quiet: { on: true, from: '22:00', to: '07:00', tz: '' } } },
  // Assistentin und Raumdisplays kommen nur mit KI bzw. gekoppelten Displays in die Navigation (Attrappen, KI=aus laesst sie weg)
  '/api/ai/status': { enabled: true, jobs: true, persona: { name: 'Marin' }, consent: { state: 'granted' } },
  '/api/ai/prefs': { enabled: true, notify_content: 'unlocked', notify_quiet_until: null, salutation: '', lively: '', choices: { salutation: ['du', 'sie'], lively: ['sachlich', 'warm', 'verspielt'] }, default: { salutation: 'du', lively: 'warm' } },
  '/api/settings/raum': { displays: [], darf_koppeln: true },
};
if (E.KI === 'aus') for (const k of ['/api/ai/status', '/api/ai/prefs', '/api/settings/raum']) delete MOCK[k];
const SHOT = [
  ['profil', 'account', 960], ['darstellung', 'appearance', 780], ['sicherheit', 'security', 1000], ['mitteilungen', 'push', 2400], ['assistentin', 'saga', 900],
];
(async () => {
  const b = await chromium.launch({ channel: E.PW_CHANNEL || undefined }), errs = [];
  for (const theme of ['dark', 'light']) {
    for (const [w, h, suffix, only] of [[1440, 0, '1440', null], [390, 844, '390', ['profil', 'sicherheit']]]) {
      const ctx = await b.newContext({ viewport: { width: w, height: h || 900 }, locale: 'de-DE', colorScheme: theme });
      await ctx.addInitScript(t => { try { localStorage.setItem('hk-theme', t); } catch (e) { /* egal */ } }, theme);
      const p = await ctx.newPage(); p.on('pageerror', e => errs.push(String(e)));
      await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
      await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
      for (const path of Object.keys(MOCK)) await p.route('**' + path, r => r.request().method() === 'GET' ? r.fulfill({ json: MOCK[path] }) : r.continue());
      for (const [name, key, hh] of SHOT) {
        if (only && only.indexOf(name) < 0) continue;
        if (E.NUR && E.NUR.split(',').indexOf(name) < 0) continue;
        if (!h) await p.setViewportSize({ width: w, height: hh });
        await p.goto(BASE + '/dashboard?settings=' + key); await p.waitForTimeout(1800);
        if (key === 'account') {                       // erfundene Werte in die Felder (ungespeichert), damit der Speicherbalken mit zu sehen ist
          const nm = p.locator('.hk-set-account input[type=text]').first();
          if (await nm.count()) { await nm.fill('Anna S.'); await p.fill('.hk-set-account input[type=email]', 'anna@sommer.example'); await p.waitForTimeout(200); }
        }
        await p.screenshot({ path: SHOTS + '/' + name + '-' + theme + '-' + suffix + '.png' });
      }
      await ctx.close();
    }
  }
  await b.close();
  console.log(errs.length ? 'FEHLER ' + errs.join(' | ') : 'ALLES GRUEN (Bilder)');
  process.exit(errs.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
