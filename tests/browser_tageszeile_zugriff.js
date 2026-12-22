// Tageszeile (4252): eine offene "Heute"-Seite verliert die Zeile einer fremden Aufgabenquelle ohne Neuladen, wenn der
// Zugriff anders als ueber "Freigabe entfernen" endet (aus dem geteilten Ordner verschoben, Papierkorb). Die Seite des
// Eigentuemers bleibt, wie sie ist, und kommt der Zugriff zurueck, steht die Zeile wieder da.
// Richtet sich selbst ein: tests/tageszeile_zugriff.py (--setup/--teardown). Env: SAGA_BASE, PY (python), BR=firefox.
const PWL = require(process.env.PLAYWRIGHT || 'playwright');
const engine = process.env.BR === 'firefox' ? PWL.firefox : PWL.chromium;
const { execFileSync } = require('child_process');
const path = require('path');
const E = process.env, BASE = E.SAGA_BASE || 'http://127.0.0.1:8940', PY = E.PY || 'python';
const R = [], errs = [];
const ok = (n, c, x) => { R.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' ' + JSON.stringify(x === undefined ? '' : x).slice(0, 700))); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms) => { const t0 = Date.now(); for (;;) { const v = await fn(); if (v || Date.now() - t0 > (ms || 6000)) return v; await sleep(120); } };
const py = (a) => JSON.parse(execFileSync(PY, [path.join(__dirname, 'tageszeile_zugriff.py'), a], { env: E, encoding: 'utf8' }).trim().split('\n').pop());

async function login(br, u, pw) {
  const ctx = await br.newContext({ viewport: { width: 1440, height: 900 }, locale: 'de-DE', timezoneId: 'Europe/Berlin' });
  const p = await ctx.newPage(); p.on('pageerror', (e) => { errs.push(e.message); console.log('[err]', e.message); });
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', u); await p.fill('input[name=password]', pw);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  return p;
}
const api = async (p, m, u, b) => {
  const r = await p.evaluate(([m, u, b]) => fetch(u, { method: m, credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-Saga': '1' },
    body: b ? JSON.stringify(b) : undefined }).then((x) => x.text().then((t) => { let d = null; try { d = JSON.parse(t); } catch (e) { d = t; } return { s: x.status, d }; })), [m, u, b]);
  if (r.s !== 200) throw new Error(`${m} ${u}: ${r.s} ${JSON.stringify(r.d)}`);
  return r.d;
};
// "Heute" oeffnen und warten, bis der Live-Kanal steht
async function heute(p) {
  const live = p.waitForResponse((r) => /\/api\/events/.test(r.url()), { timeout: 15000 }).catch(() => null);
  await p.goto(BASE + '/dashboard'); await p.waitForLoadState('load'); await live; await sleep(800);
}
const kurz = (p) => p.evaluate(() => { const b = document.getElementById('hz-kurz'); return b ? b.textContent : ''; });

(async () => {
  const cfg = py('--setup');
  const br = await engine.launch();
  try {
    const ben = await login(br, cfg.ben, cfg.pw), anna = await login(br, cfg.an, cfg.pw);
    const folder = (await api(ben, 'POST', '/api/notes', { title: 'Ordner Browser' })).id;
    const db = (await api(ben, 'POST', '/api/notes', { title: 'Liste Browser', kind: 'database', parent_id: folder })).id;
    await api(ben, 'PATCH', `/api/notes/${db}`, { schema: { props: [{ id: 'ok', name: 'Erledigt', type: 'checkbox' }, { id: 'd', name: 'Datum', type: 'date' }],
      views: [{ id: 'a', name: 'A', type: 'table' }], tasks: { done: 'ok', due: 'd' } } });
    await api(ben, 'POST', '/api/notes', { title: 'Geteilter Kuchen', parent_id: db, props: { d: cfg.heute } });
    await api(ben, 'PUT', `/api/notes/${folder}/shares`, { type: 'user', target: cfg.ziel, role: 'view' });
    await api(anna, 'PUT', `/api/notes/${db}/tasksource`, { scope: 'all' });
    await api(ben, 'POST', '/api/tasks', { text: 'Bens eigene Aufgabe', due: cfg.heute });

    await heute(anna); await heute(ben);
    ok('Anna sieht die geteilte Zeile auf "Heute"', await until(async () => /Geteilter Kuchen/.test(await kurz(anna))), await kurz(anna));
    const benVorher = await kurz(ben);
    let annaGets = 0, benGets = 0;
    const zaehlt = (q) => /\/api\/ai\/today(\?|$)/.test(q.url()) && q.method() === 'GET';
    anna.on('request', (q) => { if (zaehlt(q)) annaGets++; });
    ben.on('request', (q) => { if (zaehlt(q)) benGets++; });

    await api(ben, 'POST', `/api/notes/${db}/move`, { parent_id: null, index: 0 });
    ok('Verschoben: die Zeile verschwindet ohne Neuladen', await until(async () => !/Geteilter Kuchen/.test(await kurz(anna)), 8000), await kurz(anna));
    await sleep(1500);
    ok('Verschoben: genau eine neue Anfrage der Tageszeile', annaGets === 1, annaGets);
    ok('Eigentuemer: Zeile unveraendert, keine neue Anfrage', (await kurz(ben)) === benVorher && benGets === 0, { benGets, vorher: benVorher, jetzt: await kurz(ben) });

    await api(ben, 'POST', `/api/notes/${db}/move`, { parent_id: folder, index: 0 });
    await heute(anna);
    ok('Zurueck im geteilten Ordner: die Zeile steht wieder da', await until(async () => /Geteilter Kuchen/.test(await kurz(anna))), await kurz(anna));

    await api(ben, 'DELETE', `/api/notes/${db}`);
    ok('Papierkorb: die Zeile verschwindet ohne Neuladen', await until(async () => !/Geteilter Kuchen/.test(await kurz(anna)), 8000), await kurz(anna));
    // dieselbe Gruppe gibt Zugriff und KI: nach dem Austritt muss die Zeile trotzdem weg
    const gruppe = py('--gruppe').gruppe;
    const db2 = (await api(ben, 'POST', '/api/notes', { title: 'Liste Gruppe', kind: 'database' })).id;
    await api(ben, 'PATCH', `/api/notes/${db2}`, { schema: { props: [{ id: 'ok', name: 'Erledigt', type: 'checkbox' }, { id: 'd', name: 'Datum', type: 'date' }],
      views: [{ id: 'a', name: 'A', type: 'table' }], tasks: { done: 'ok', due: 'd' } } });
    await api(ben, 'POST', '/api/notes', { title: 'Gruppen-Torte', parent_id: db2, props: { d: cfg.heute } });
    await api(ben, 'PUT', `/api/notes/${db2}/shares`, { type: 'group', target: gruppe, role: 'view' });
    await api(anna, 'PUT', `/api/notes/${db2}/tasksource`, { scope: 'all' });
    await heute(anna);
    ok('Anna sieht die Zeile ueber die Gruppe', await until(async () => /Gruppen-Torte/.test(await kurz(anna))), await kurz(anna));
    py('--austritt');
    ok('Gruppe (Zugriff und KI) verlassen: die Zeile verschwindet ohne Neuladen', await until(async () => !/Gruppen-Torte/.test(await kurz(anna)), 8000), await kurz(anna));
    ok('keine Skriptfehler', !errs.length, errs);
  } finally {
    await br.close();
    py('--teardown');
  }
})().then(() => {
  const bad = R.filter((x) => !x).length;
  console.log(`\n${R.length - bad}/${R.length} ${bad ? 'FEHLER' : 'ALLES GRUEN'}`);
  process.exit(bad ? 1 : 0);
}).catch((e) => { console.error(e); process.exit(1); });
