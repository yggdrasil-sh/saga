// Saga 3681 (UI-Rework 2/5, Scheibe 3) - Bilder von Assistent, Gedaechtnis, Seiten, Kalender, Lesezeichen, Kontakte und Hilfe:
// 1440 px Dunkel und Hell, 390 px schmal (Dunkel). KI ist an (tests/einstellungen_arbeit_setup.py: Konto eaw-web mit Einwilligung),
// Raumdisplays als Attrappe (Eintrag in der Navigation). Erfundene, neutrale Daten: Lesezeichen, Kontakte, Kalender (Radicale des
// Laufs), Gedaechtnis ("Gedaechtnis einrichten"). Laeuft auch auf aelteren Staenden (Vorher-Bilder: NUR_DUNKEL=1 PREFIX=vorher-).
//   SAGA_BASE=... SHOTS=<ordner> [NUR=assistentin,kalender] [NUR_DUNKEL=1] [PREFIX=vorher-] node tests/browser_einstellungen_arbeit_bilder.js
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const { execFileSync } = require('child_process');
const path = require('path');
const E = process.env, BASE = E.SAGA_BASE, SHOTS = E.SHOTS, PY = E.PY || 'python', PRE = E.PREFIX || '';
if (!BASE || !SHOTS) { console.error('SAGA_BASE, SHOTS setzen'); process.exit(2); }
const py = (a) => JSON.parse(execFileSync(PY, [path.join(__dirname, 'einstellungen_arbeit_setup.py'), a], { env: E, encoding: 'utf8' }).trim().split('\n').pop());
const MOCK = { '/api/settings/raum': { displays: [], darf_koppeln: true } };
const SHOT = [['assistent', 'saga'], ['gedaechtnis', 'memory'], ['seiten', 'pages'], ['kalender', 'calendar'], ['lesezeichen', 'bookmarks'],
  ['kontakte', 'contacts'], ['hilfe', 'help'], ['profil', 'account', 1], ['dienste', 'services', 1]];   // 1 = nur mit NUR (Vergleich vor/nach)
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const S = py('--setup'); await sleep(6000);              // Einstellungen im Server 5 s zwischengespeichert
  const b = await chromium.launch({ channel: E.PW_CHANNEL || undefined }), errs = [];
  async function login(theme, w, h) {
    const ctx = await b.newContext({ viewport: { width: w, height: h }, locale: 'de-DE', colorScheme: theme, timezoneId: 'Europe/Berlin' });
    await ctx.addInitScript(t => { try { localStorage.setItem('hk-theme', t); } catch (e) { /* egal */ } }, theme);
    const p = await ctx.newPage(); p.on('pageerror', e => errs.push(String(e)));
    await p.route(u => !!MOCK[new URL(u).pathname], r => r.request().method() === 'GET' ? r.fulfill({ json: MOCK[new URL(r.request().url()).pathname] }) : r.continue());
    await p.goto(BASE + '/login'); await p.fill('input[name=username]', S.user); await p.fill('input[name=password]', S.pw);
    await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
    return { ctx, p };
  }
  const api = (p, m, u, body) => p.evaluate(async ([m, u, b]) => {
    const r = await fetch(u, { method: m, credentials: 'same-origin', headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    return { s: r.status, d: await r.json().catch(() => ({})) };
  }, [m, u, body]);
  // Testdaten einmal anlegen
  {
    const { ctx, p } = await login('dark', 1440, 900);
    for (const x of [['Router', 'https://router.example', 'Netz'], ['Fotoalbum', 'https://fotos.example', 'Medien'], ['Wiki', 'https://wiki.example', 'Netz']])
      await api(p, 'POST', '/api/bookmarks', { name: x[0], url: x[1], category: x[2], icon: '' });
    await api(p, 'POST', '/api/contacts', { own_name: 'Anna Beispiel', addrs: [{ kind: 'e164', value: '+49 170 1234567', type: 'mobile' }] });
    await api(p, 'POST', '/api/contacts', { own_name: 'Ben Muster', addrs: [{ kind: 'email', value: 'ben@beispiel.example', type: 'work' }] });
    await api(p, 'PUT', '/api/contacts/settings', { cc: '49' });
    await api(p, 'POST', '/api/account/memory/setup');
    await api(p, 'PUT', '/api/account/memory', { required: ['projekt', 'art'] });       // Pflichtfelder: zwei gewaehlt (Kurzfassung)
    if (S.caldav) {
      const t = await api(p, 'POST', '/api/settings/calendars/test', { base_url: S.caldav, username: S.radUser, password: S.radPw });
      const cals = ((t.d || {}).calendars || []).map((c, i) => Object.assign({}, c, { show: true, color: ['#3b82f6', '#16a34a'][i % 2] }));
      const a = await api(p, 'POST', '/api/settings/calendars', { base_url: S.caldav, username: S.radUser, password: S.radPw, label: 'Familie', calendars: cals });
      console.log('Kalender:', t.s, cals.length, a.s);
    } else console.log('Kalender: keine Radicale-Attrappe');
    await ctx.close();
  }
  const themes = E.NUR_DUNKEL ? ['dark'] : ['dark', 'light'];
  for (const [w, narrow] of [[1440, false], [390, true]]) {
    for (const theme of themes) {
      if (narrow && theme !== 'dark') continue;
      const { ctx, p } = await login(theme, w, narrow ? 844 : 900);
      for (const [name, key, extra] of SHOT) {
        if ((E.NUR || extra) && (E.NUR || '').split(',').indexOf(name) < 0) continue;
        await p.setViewportSize({ width: w, height: narrow ? 844 : 900 });
        await p.goto(BASE + '/dashboard?settings=' + key); await p.waitForSelector('.hk-dialog-set'); await sleep(2200);
        if (narrow && await p.isVisible('.hk-setnav-i[data-k="' + key + '"]')) { await p.click('.hk-setnav-i[data-k="' + key + '"]'); await sleep(500); }
        // ganze Seite: der Bereich ist der Scroll-Container -> Fenster so hoch wie sein Inhalt
        const h = await p.evaluate(() => { const bd = document.querySelector('.hk-dialog-set .hk-dlg-body'), top = bd.getBoundingClientRect().top; return Math.ceil(top + bd.scrollHeight + 2); });
        await p.setViewportSize({ width: w, height: Math.max(narrow ? 844 : 900, Math.min(h, 6000)) }); await sleep(400);
        await p.evaluate(() => { const a = document.activeElement; if (a && a.blur) a.blur(); });
        const file = SHOTS + '/' + PRE + name + '-' + (narrow ? 'schmal' : theme === 'dark' ? 'dunkel' : 'hell') + '.png';
        await p.screenshot({ path: file }); console.log('Bild', file);
        if (!narrow && theme === 'dark' && key === 'memory' && await p.$('#hk-mem-req')) {   // Pflichtfelder zu und auf (3681 B-2)
          const g = p.locator('.es-group:has(#hk-mem-req)');
          await g.screenshot({ path: SHOTS + '/' + PRE + 'pflichtfelder-zu.png' }); console.log('Bild pflichtfelder-zu');
          if (await p.$('.hk-mem-req-head button')) { await p.click('.hk-mem-req-head button'); await sleep(300); await p.mouse.move(0, 0); }
          await g.screenshot({ path: SHOTS + '/' + PRE + 'pflichtfelder-auf.png' }); console.log('Bild pflichtfelder-auf');
        }
        if (narrow && key === 'saga' && await p.isVisible('.hk-set-back')) {      // schmal: Liste der Bereiche (Navigation)
          await p.setViewportSize({ width: w, height: 1100 }); await p.click('.hk-set-back'); await sleep(600);
          const nf = SHOTS + '/' + PRE + 'navigation-schmal.png'; await p.screenshot({ path: nf }); console.log('Bild', nf);
        }
      }
      await ctx.close();
    }
  }
  await b.close();
  if (!E.KEEP) py('--teardown');
  console.log(errs.length ? 'FEHLER ' + errs.join(' | ') : 'ALLES GRUEN (Bilder)');
  process.exit(errs.length ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
