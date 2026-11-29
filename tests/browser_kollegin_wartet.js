// Saga 2.6 (Bugs-DB 2504, UX R6 „Rechte weg“) - Auftrag in „Wartet auf dich“ im Reiter „Aufträge“ des Orts „Saga“
// (static/ai-jobs.js): unter dem Grund drei Knöpfe „Nochmal · Als Aufgabe anlegen · Auftrag abbrechen“ (≥ 44 px).
// „Nochmal“ ohne Rechte -> Hinweis im Detail (role=alert), der Auftrag wartet weiter; mit Rechten -> derselbe Plan läuft
// zu Ende, Protokoll „Nochmal gestartet · Web“. „Als Aufgabe anlegen“ -> Gespräch mit Plan-Karte (wie die Absage),
// „Passt, los“ ersetzt den wartenden Auftrag („Stattdessen als Aufgabe angelegt.“). Hell/dunkel, schmal, keine Skriptfehler.
// Bilder (SHOTS=<ordner>): saga-wartet-dunkel/hell/schmal, saga-wartet-nochmal-dunkel.
// Richtet sich selbst ein: tests/kollegin_wartet_web_rig.py (Konto kw-web, Fake-Modell fake-plan auf HK_FAKEAI_PORT).
//   SAGA_BASE=http://127.0.0.1:9041 [HK_FAKEAI_PORT=19068] [BR=firefox] [SHOTS=/tmp/x] node tests/browser_kollegin_wartet.js
const PW = require(process.env.PLAYWRIGHT || 'playwright');
const path = require('path');
const { execFileSync, spawn } = require('child_process');
const E = process.env, BASE = E.SAGA_BASE || 'http://127.0.0.1:8099', SHOTS = E.SHOTS || '';
const PORT = E.HK_FAKEAI_PORT || '19068', PY = E.PY || 'python', FF = E.BR === 'firefox', SFX = FF ? '-firefox' : '';
const USER = 'kw-web', PASS = E.KW_PASS || 'Kw-Pass-12345-test';
const R = []; const ok = (n, c, x) => { R.push([n, !!c]); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' ' + JSON.stringify(x === undefined ? '' : x).slice(0, 700))); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms) { const t0 = Date.now(); for (;;) { let v = null; try { v = await fn(); } catch (e) { v = null; } if (v || Date.now() - t0 > (ms || 8000)) return v; await sleep(150); } }
const RIG = path.join(__dirname, 'kollegin_wartet_web_rig.py');
const rig = (...a) => execFileSync(PY, [RIG, ...a], { env: Object.assign({}, E, { KW_PASS: PASS, HK_FAKEAI_PORT: PORT }), encoding: 'utf8' }).trim();

(async () => {
  const fake = spawn(PY, [path.join(__dirname, 'fakeai.py'), PORT], { stdio: 'ignore' });
  let br = null;
  try {
    const setup = rig('setup'); console.log('INFO rig ' + setup);
    const nid = +(/rig ok \S+ (\d+)/.exec(setup) || [])[1];
    await sleep(6000);                                     // Einstellungen 5 s zwischengespeichert
    br = await (FF ? PW.firefox : PW.chromium).launch(!FF && E.PW_CHANNEL ? { channel: E.PW_CHANNEL } : {});
    const ctx = await br.newContext({ viewport: { width: 1440, height: 900 }, locale: 'de-DE', colorScheme: 'dark' });
    const p = await ctx.newPage(); const errs = [];
    p.on('pageerror', (e) => errs.push(e.message));
    await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
    await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
    const api = (m, url, b) => p.evaluate(async ([m, url, b]) => {
      const r = await fetch(url, { method: m, headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
      const d = await r.json().catch(() => ({})); return { s: r.status, d: d };
    }, [m, url, b]);
    const sse = (b) => p.evaluate(async (b) => {             // POST /api/ai/jobs -> letztes Ereignis {typ, data}
      const r = await fetch('/api/ai/jobs', { method: 'POST', headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(b) });
      const t = await r.text(); let last = null;
      t.split('\n\n').forEach((ch) => { const ev = /event: (\w+)/.exec(ch), da = /data: (.*)/.exec(ch); if (ev) last = { typ: ev[1], data: da ? JSON.parse(da[1]) : null }; });
      return last;
    }, b);
    const shot = async (name) => { if (SHOTS) { await sleep(300); await p.screenshot({ path: SHOTS + '/' + name + SFX + '.png' }); } };
    await api('PUT', '/api/account/lang', { lang: 'de' });
    await api('POST', '/api/first-steps', { answer: 'no' });
    await api('DELETE', '/api/ai/thread');
    // Daten: eintragen auf einer geteilten Seite (Freigabe danach weg = Ziel ohne Zugriff), dazu eine wartende Aufgabe
    const j1 = ((await sse({ recipe: 'eintragen', fields: { page: nid, text: 'R6 aus dem Browser' } })) || {}).data || {};
    const j2 = ((await sse({ recipe: 'aufgabe', fields: { text: 'Pavillon abholen' }, text: 'Erinnere mich, den Pavillon abzuholen' })) || {}).data || {};
    ok('Testdaten: zwei Pläne (eintragen auf geteilter Seite, Aufgabe)', nid && j1.job && j2.job, { nid, j1, j2 });
    console.log('INFO ' + rig('wait', String(j1.job)) + ' / ' + rig('wait', String(j2.job)) + ' / ' + rig('unshare'));

    const openJob = async (title) => {
      await p.goto(BASE + '/saga?tab=jobs');
      await until(() => p.evaluate(() => !!document.querySelector('#sg-jobs .kj-item')));
      await p.evaluate((t) => [...document.querySelectorAll('#sg-jobs .kj-item')].find((i) => i.textContent.indexOf(t) >= 0).click(), title);
      return until(() => p.evaluate(() => !!document.querySelector('#sg-jobs .kj-detail:not([hidden]) .kj-waitbar')));
    };
    ok('Detail eines wartenden Auftrags öffnet', await openJob('R6 aus dem Browser'));
    const D = await p.evaluate(() => {
      const d = document.querySelector('#sg-jobs .kj-detail:not([hidden])'), st = d.querySelector('.kj-dstate'), bar = d.querySelector('.kj-waitbar');
      return { state: st.textContent, btns: [...bar.querySelectorAll('button')].map((b) => b.textContent),
        h: Math.min(...[...bar.querySelectorAll('button')].map((b) => b.getBoundingClientRect().height)),
        under: !!(st.nextElementSibling && st.nextElementSibling.contains(bar)), cancels: d.querySelectorAll('.kj-cancel').length };
    });
    ok('Grund in Klartext: „Wartet auf dich – Darauf darf ich nicht mehr zugreifen …“', /^Wartet auf dich – Darauf darf ich nicht mehr zugreifen/.test(D.state), D.state);
    ok('drei Knöpfe gleich unter dem Grund: Nochmal · Als Aufgabe anlegen · Auftrag abbrechen (je ≥ 44 px, nur ein Abbrechen)',
      JSON.stringify(D.btns) === JSON.stringify(['Nochmal', 'Als Aufgabe anlegen', 'Auftrag abbrechen']) && D.h >= 44 && D.under && D.cancels === 1, D);
    await shot('saga-wartet-dunkel');
    await p.emulateMedia({ colorScheme: 'light' }); await shot('saga-wartet-hell'); await p.emulateMedia({ colorScheme: 'dark' });
    // Nochmal ohne Rechte: Hinweis, Auftrag wartet weiter
    await p.click('#sg-jobs .kj-detail .kj-retry');
    const err = await until(() => p.evaluate(() => { const e = document.querySelector('#sg-jobs .kj-detail .kj-waitbox .kj-err'); return e && !e.hidden && e.getAttribute('role') === 'alert' && e.textContent; }));
    ok('Nochmal ohne Zugriff: „Darauf darf ich immer noch nicht zugreifen …“ im Detail (role=alert)', /immer noch nicht zugreifen/.test(err || ''), err);
    ok('… der Auftrag wartet weiter', (await api('GET', '/api/ai/jobs/' + j1.job)).d.state === 'wartet_dich');
    await shot('saga-wartet-nochmal-dunkel');
    // Rechte wieder da: Nochmal -> derselbe Plan laeuft zu Ende
    console.log('INFO ' + rig('share'));
    await p.click('#sg-jobs .kj-detail .kj-retry');
    const done = await until(() => p.evaluate(() => { const s = document.querySelector('#sg-jobs .kj-detail:not([hidden]) .kj-dstate strong'); return s && s.textContent === 'Erledigt'; }), 15000);
    ok('Nochmal mit Zugriff: Detail zeigt „Erledigt“', done);
    const dj = (await api('GET', '/api/ai/jobs/' + j1.job)).d;
    ok('Protokoll: „Nochmal gestartet · Web“', (dj.events || []).some((e) => e.text === 'Nochmal gestartet · Web'), dj.events);
    const pg = (await api('GET', '/api/notes/' + nid)).d;
    ok('Seite einmal beschrieben', ((pg.body || '').match(/R6 aus dem Browser/g) || []).length === 1, pg.body);
    // Als Aufgabe anlegen -> Gespraech mit Plan-Karte, Freigabe ersetzt den wartenden Auftrag
    await p.setViewportSize({ width: 390, height: 844 });
    ok('schmal: Detail öffnet', await openJob('Pavillon abholen'));
    const mob = await p.evaluate(() => ({ over: document.documentElement.scrollWidth > innerWidth + 1,
      btns: [...document.querySelectorAll('#sg-jobs .kj-waitbar button')].map((b) => b.textContent) }));
    ok('schmal: kein waagrechter Überlauf, drei Knöpfe', !mob.over && mob.btns.length === 3, mob);
    await shot('saga-wartet-schmal-dunkel');
    await p.setViewportSize({ width: 1440, height: 900 });
    await p.click('#sg-jobs .kj-detail .kj-astask');
    const card = await until(() => p.evaluate(() => !document.getElementById('sg-talk').hidden && (() => {
      const k = [...document.querySelectorAll('#sg-feed .kj-plan')].pop(); const me = [...document.querySelectorAll('#sg-feed .sg-me-job')].pop();
      return k && { job: +k.closest('.sg-job').dataset.job, btns: [...k.querySelectorAll('.kj-actions button')].map((b) => b.textContent), me: me && me.textContent }; })()), 15000);
    ok('Als Aufgabe anlegen: Gespräch mit Plan-Karte „Passt, los · Ändern · Lieber nicht“, Zug „Als Aufgabe anlegen“',
      card && card.btns[0] === 'Passt, los' && /Als Aufgabe anlegen$/.test(card.me || ''), card);
    ok('… der Auftrag wartet bis zur Freigabe weiter', (await api('GET', '/api/ai/jobs/' + j2.job)).d.state === 'wartet_dich');
    if (card) await p.evaluate((id) => document.querySelector(`#sg-feed .sg-job[data-job="${id}"] .kj-go`).click(), card.job);
    const rep = await until(async () => { const d = (await api('GET', '/api/ai/jobs/' + j2.job)).d; return d.state === 'abgebrochen' && d; }, 10000);
    ok('Passt, los: der wartende Auftrag ist ersetzt („Stattdessen als Aufgabe angelegt.“)', rep && rep.reason_text === 'Stattdessen als Aufgabe angelegt.', rep);
    const tk = await until(async () => { const t = (await api('GET', '/api/tasks')).d; const xs = Array.isArray(t) ? t : (t.open || []).concat(t.done || []);
      return xs.find((x) => /Pavillon abzuholen|Pavillon abholen/.test(x.text || '')); }, 15000);
    ok('Aufgabe angelegt', !!tk, tk);
    ok('keine Skriptfehler', !errs.length, errs);
  } finally {
    if (br) await br.close();
    try { console.log('INFO ' + rig('clean')); } catch (e) { console.log('INFO rig clean: ' + e.message); }
    fake.kill();
  }
  const bad = R.filter((x) => !x[1]).length;
  console.log(`\nKollegin Wartet auf dich (Browser) ${R.length - bad}/${R.length}` + (bad ? ' - FEHLER' : ' - ALLES GRUEN'));
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
