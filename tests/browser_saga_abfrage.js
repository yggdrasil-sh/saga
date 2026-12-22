// Bugs-DB 2528 - Ort "Saga" im Abfrage-Modus (keine Ereignis-Quelle, z. B. puffernder Proxy): offene Auftraege meldet das Web
// von selbst zurueck. Geprueft: wachsende Abstaende (10 s, 20 s, ...), eine Listen-Anfrage je Abgleich, neuer Auftrag beginnt
// wieder vorn, unsichtbarer Tab und "nichts offen" fragen nicht, Reiter "Auftraege" ebenso (Fokus bleibt), mit
// Ereignis-Quelle keine einzige zusaetzliche Anfrage; nach einer Unterbrechung (resync) steht ein anderswo zurueckgenommener
// Auftrag nicht mehr als "Erledigt" da.
// Richtet sich selbst ein: tests/kollegin_wartet_web_rig.py "setup leer" (frisches Konto kf-web, Fake-Modell fake-plan auf
// HK_FAKEAI_PORT), am Ende "clean". Dauer etwa 4 min (echte Zeit).
//   SAGA_BASE=http://127.0.0.1:9041 [HK_FAKEAI_PORT=19066] [BR=firefox] node tests/browser_saga_abfrage.js
const PW = require(process.env.PLAYWRIGHT || 'playwright');
const path = require('path');
const { execFileSync, spawn } = require('child_process');
const E = process.env, BASE = E.SAGA_BASE || 'http://127.0.0.1:8099', FF = E.BR === 'firefox';
const PORT = E.HK_FAKEAI_PORT || '19066', PY = E.PY || 'python', USER = 'kf-web', PASS = E.KW_PASS || 'Kw-Pass-12345-test';
const RIG = path.join(__dirname, 'kollegin_wartet_web_rig.py');
const RENV = Object.assign({}, E, { KW_USER: USER, KW_PASS: PASS, HK_FAKEAI_PORT: PORT });
const rig = (...a) => execFileSync(PY, [RIG, ...a], { env: RENV, encoding: 'utf8' }).trim();
const R = []; const ok = (n, c, x) => { R.push([n, !!c]); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' ' + JSON.stringify(x === undefined ? '' : x))); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms) { const t0 = Date.now(); for (;;) { const v = await fn(); if (v || Date.now() - t0 > (ms || 8000)) return v; await sleep(150); } }

async function reihe(br) {
  const ctx = await br.newContext({ viewport: { width: 1280, height: 900 }, locale: 'de-DE' });
  const p = await ctx.newPage(); const errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  // "anderes Geraet": eigene Seite desselben Kontos, damit deren Anfragen nicht mitgezaehlt werden
  const q = await ctx.newPage(); await q.goto(BASE + '/login');
  const api = (m, url, b) => q.evaluate(async ([m, url, b]) => {
    const r = await fetch(url, { method: m, headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    const d = await r.json().catch(() => ({})); return { s: r.status, d: d };
  }, [m, url, b]);
  await api('PUT', '/api/account/lang', { lang: 'de' });
  await api('POST', '/api/first-steps', { answer: 'no' });
  await api('DELETE', '/api/ai/thread');
  const log = [];                                        // Auftrags-Anfragen der Seite p: [Zeit, 'liste' | Kennung]
  p.on('request', (r) => { const m = /\/api\/ai\/jobs(?:\/(\d+))?$/.exec(r.url()); if (m && r.method() === 'GET') log.push([Date.now(), m[1] ? +m[1] : 'liste']); });
  const lists = (t0) => log.filter((x) => x[0] >= t0 && x[1] === 'liste').map((x) => Math.round((x[0] - t0) / 100) / 10);
  const open = async () => { await p.goto(BASE + '/saga');
    return until(() => p.evaluate(() => !document.getElementById('sg-ask').hidden && !!document.querySelector('#sg-feed > *'))); };
  const give = async (text) => {
    const n0 = await p.evaluate(() => document.querySelectorAll('#sg-feed .sg-job[data-job]').length);
    if (await p.getAttribute('#sg-mode', 'aria-pressed') !== 'true') await p.click('#sg-mode');
    await p.fill('#sg-ta', text); await p.press('#sg-ta', 'Enter');
    return until(() => p.evaluate((n0) => { const l = document.querySelectorAll('#sg-feed .sg-job[data-job]'); return l.length > n0 && +l[l.length - 1].dataset.job; }, n0), 15000);
  };
  const approve = async (id) => { const pl = (await api('GET', '/api/ai/jobs/' + id)).d.plan;
    await api('POST', '/api/ai/jobs/' + id + '/approve', { plan_v: pl.plan_v, plan_hash: pl.plan_hash });
    return until(async () => (await api('GET', '/api/ai/jobs/' + id)).d.state === 'erledigt', 15000); };
  const state = (id) => p.evaluate((id) => (document.querySelector('#sg-feed .sg-job[data-job="' + id + '"]') || { dataset: {} }).dataset.state, id);
  const live = () => p.evaluate(() => HKLive.state());

  // --- mit Ereignis-Quelle: offener Auftrag, keine zusaetzliche Anfrage ----------------------------------------------------
  ok('Ort „Saga“ öffnet', await open());
  const j0 = await give('Erinnere mich Freitag an den Pavillon');
  const sse = await until(async () => (await live()).sse, 10000); await sleep(1500);
  let t0 = Date.now(); await sleep(14000);
  ok('mit Ereignis-Quelle: offener Auftrag, 14 s lang keine Auftrags-Anfrage', j0 && sse && !log.some((x) => x[0] >= t0), { j0, sse, log });
  await api('POST', '/api/ai/jobs/' + j0 + '/cancel', {}); await until(async () => await state(j0) === 'abgebrochen');

  // --- Abfrage-Modus ----------------------------------------------------------------------------------------------------------
  await p.route('**/api/events**', (r) => r.fulfill({ status: 503, body: '' }));
  await open();
  ok('ohne Ereignis-Quelle: Abfrage-Modus', await until(async () => (await live()).poll, 20000), await live());
  t0 = Date.now(); await sleep(13000);
  ok('nichts offen: keine Auftrags-Anfrage', !lists(t0).length, lists(t0));
  const j1 = await give('Erinnere mich Freitag an die Grillkohle');
  t0 = Date.now(); await sleep(37000);
  const g = lists(t0), det = log.filter((x) => x[0] >= t0 && x[1] !== 'liste');
  ok('offener Auftrag: Abfragen nach etwa 10 s und 30 s (wachsender Abstand), je eine Liste, ohne Einzelabruf', g.length === 2 && g[0] >= 9 && g[0] <= 15
    && g[1] - g[0] >= 19 && g[1] - g[0] <= 25 && !det.length, { g, det });
  ok('… Plan-Karte steht unverändert da', await state(j1) === 'wartet_ok');
  const j2 = await give('Erinnere mich Samstag an die Lampions');
  t0 = Date.now();
  ok('Auftrag anderswo freigegeben und erledigt', await approve(j2));
  ok('Rückmeldung erscheint von selbst (neuer Auftrag beginnt wieder bei 10 s)', await until(() => p.evaluate((id) => !!document.querySelector('#sg-feed .sg-job[data-job="' + id + '"] .kj-report'), j2), 16000),
    [await state(j2), lists(t0)]);
  ok('… der andere bleibt offen', await state(j1) === 'wartet_ok');

  // unsichtbarer Tab: keine Abfrage, danach wieder
  await p.evaluate(() => { window.__weg = true; Object.defineProperty(document, 'hidden', { configurable: true, get: () => window.__weg }); });
  t0 = Date.now(); await sleep(16000);
  const weg = lists(t0);
  await p.evaluate(() => { window.__weg = false; }); t0 = Date.now();
  const da = await until(async () => lists(t0).length > 0, 14000);
  ok('unsichtbarer Tab: keine Abfrage, sichtbar geht es weiter', !weg.length && da, { weg, da });

  // Reiter "Auftraege": Liste gleicht sich ab, ohne den Fokus zu verlieren
  await p.click('#sg-tab-jobs');
  await until(() => p.evaluate((id) => !!document.querySelector('#sg-jobs .kj-item[data-job="' + id + '"]'), j1));
  await sleep(500);
  await p.focus('#sg-jobs .kj-item[data-job="' + j1 + '"]'); t0 = Date.now();
  await until(async () => lists(t0).length > 0, 45000); await sleep(800);   // derselbe offene Auftrag wie im Gespraech: der Abstand waechst weiter
  const fo = await p.evaluate(() => document.activeElement.dataset.job);
  ok('Reiter „Aufträge“: Abfrage ohne Änderung lässt Liste und Fokus stehen', lists(t0).length >= 1 && fo === String(j1), { l: lists(t0), fo });
  await approve(j1);
  ok('Reiter „Aufträge“: Eintrag wechselt von selbst nach „Fertig“', await until(() => p.evaluate((id) => !!document.querySelector('#sg-jobs .kj-g-fertig .kj-item[data-job="' + id + '"]'), j1), 60000));
  t0 = Date.now(); await sleep(14000);
  ok('… danach nichts mehr offen: keine Abfrage', !lists(t0).length, lists(t0));

  // --- Nachtrag: Erledigter Auftrag waehrend der Unterbrechung anderswo zurueckgenommen -----------------------------------------
  await p.click('#sg-tab-talk');
  await until(async () => await state(j1) === 'erledigt', 16000);
  const before = [await state(j1), await state(j2)];
  await api('POST', '/api/ai/jobs/' + j2 + '/undo', {});
  await until(async () => (await api('GET', '/api/ai/jobs/' + j2)).d.state === 'zurueckgenommen', 10000);
  t0 = Date.now();
  await p.evaluate(() => document.dispatchEvent(new CustomEvent('hk-live', { detail: { type: 'resync', data: {} } })));
  const zr = await until(async () => await state(j2) === 'zurueckgenommen', 8000), einzeln = log.filter((x) => x[0] >= t0 && x[1] !== 'liste').map((x) => x[1]);
  ok('nach dem Wiederverbinden: anderswo Zurückgenommenes steht nicht mehr als „Erledigt“ da, nur dieser wird geholt',
    before.join() === 'erledigt,erledigt' && zr && einzeln.join() === String(j2) && lists(t0).length <= 2, { before, zr, einzeln, l: lists(t0) });
  ok('keine Skriptfehler', !errs.length, errs);
}

(async () => {
  const fake = spawn(PY, [path.join(__dirname, 'fakeai.py'), PORT], { stdio: 'ignore' });
  process.on('exit', () => { try { fake.kill(); } catch (e) { /* schon weg */ } });
  for (const sig of ['SIGTERM', 'SIGINT']) process.on(sig, () => process.exit(1));
  let br = null;
  try {
    console.log('INFO rig ' + rig('setup', 'leer'));
    await sleep(6000);                                     // Einstellungen 5 s zwischengespeichert
    br = await (FF ? PW.firefox : PW.chromium).launch(!FF && E.PW_CHANNEL ? { channel: E.PW_CHANNEL } : {});
    await reihe(br);
  } catch (e) {
    ok('Abbruch', false, e && e.stack);
  } finally {
    if (br) await br.close();
    try { console.log('INFO ' + rig('clean')); } catch (e) { console.log('INFO rig clean: ' + e.message); }
    fake.kill();
  }
  const bad = R.filter((x) => !x[1]).length;
  console.log(`\nOrt Saga im Abfrage-Modus (Browser) ${R.length - bad}/${R.length}` + (bad ? ' - FEHLER' : ' - ALLES GRUEN'));
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
