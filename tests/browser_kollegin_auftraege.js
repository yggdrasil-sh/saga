// Saga 2.6 (Bugs-DB 2267 K-B) - Ort „Aufträge“ im Web (static/ai-jobs.js): Liste in 4 Gruppen (Wartet auf dich · Läuft ·
// Fertig · Hat nicht geklappt), Detail mit genauem Zustandswort, Plan, „Was ich gelesen habe“ und Protokoll aus job_event,
// Rückgängig dauerhaft im Detail, bei Konflikt „Das wurde seitdem geändert.“ + „Alte Fassung ansehen“, Zustandswörter als
// Systemtext in allen 5 Sprachen, leerer Zustand, Tastatur (Liste per Tab erreichbar), hell/dunkel, keine Skriptfehler.
// W2 (web-saga): der Ort „Aufträge“ ist der Reiter „Aufträge“ im Ort „Saga“ (/saga?tab=jobs) - ohne eigene Eingabe (Aufträge
// gibt man im Gespräch, der Beispiel-Chip wechselt dorthin); ✓ nur bei „Erledigt“ (2504), Protokoll „Freigegeben“ vor
// „Läuft“ (2504), Titel beim Eintragen per Knopf = erste Zeile (2504), en „Jobs“ statt „Tasks“ (2505), schmal.
// Bilder (SHOTS=<ordner>): saga-auftraege-hell/dunkel/schmal, saga-detail-dunkel, saga-konflikt-dunkel, saga-auftraege-leer-dunkel.
// Richtet sich selbst ein (2720): tests/kollegin_wartet_web_rig.py "setup sommerfest" (frisches Konto kj-web mit Seite
// „Sommerfest“, Einwilligung, Fake-Modell fake-plan auf HK_FAKEAI_PORT, Stufe „Pläne“), am Ende „clean“.
//   SAGA_BASE=http://127.0.0.1:9041 [HK_FAKEAI_PORT=19067] [BR=firefox] [SHOTS=/tmp/x] \
//     node tests/browser_kollegin_auftraege.js
const PW = require(process.env.PLAYWRIGHT || 'playwright');   // BR=firefox: Firefox statt Chromium (Chat 18)
const path = require('path');
const { execFileSync, spawn } = require('child_process');
const E = process.env, BASE = E.SAGA_BASE || 'http://127.0.0.1:8099', SHOTS = E.SHOTS || '';
const PORT = E.HK_FAKEAI_PORT || '19067', PY = E.PY || 'python', FF = E.BR === 'firefox';
const USER = 'kj-web', PASS = E.KW_PASS || 'Kw-Pass-12345-test';
const R = []; const ok = (n, c, x) => { R.push([n, !!c]); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' ' + JSON.stringify(x === undefined ? '' : x))); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms) { const t0 = Date.now(); for (;;) { const v = await fn(); if (v || Date.now() - t0 > (ms || 8000)) return v; await sleep(150); } }
const RIG = path.join(__dirname, 'kollegin_wartet_web_rig.py');
const RENV = Object.assign({}, E, { KW_USER: USER, KW_PASS: PASS, HK_FAKEAI_PORT: PORT });
const rig = (...a) => execFileSync(PY, [RIG, ...a], { env: RENV, encoding: 'utf8' }).trim();
const WORDS = {
  de: ['Wartet auf dich', 'Läuft', 'Fertig', 'Hat nicht geklappt'], en: ['Needs you', 'In progress', 'Finished', "Didn't work"],
  es: ['Te necesita', 'En curso', 'Terminados', 'No ha funcionado'], ru: ['Нужен ты', 'Выполняется', 'Завершено', 'Не получилось'],
  th: ['ต้องการคุณ', 'กำลังทำ', 'เสร็จสิ้น', 'ไม่สำเร็จ'] };

async function reihe(br) {
  const ctx = await br.newContext({ viewport: { width: 1440, height: 900 }, locale: 'de-DE', colorScheme: 'dark' });
  const p = await ctx.newPage(); const errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  const api = (m, url, b) => p.evaluate(async ([m, url, b]) => {
    const r = await fetch(url, { method: m, headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    const d = await r.json().catch(() => ({})); return { s: r.status, d: d };
  }, [m, url, b]);
  { const st = await api('GET', '/api/ai/status');            // K-I (2269): Kollegin erst nach der Einwilligung (Kennenlernen)
    if (st.d && st.d.intro && (!st.d.consent || st.d.consent.state !== 'granted')) await api('POST', '/api/ai/consent', { answer: 'no_ideas', version: st.d.intro.version, host: st.d.intro.host }); }
  const sse = (b) => p.evaluate(async (b) => {               // POST /api/ai/jobs -> letztes Ereignis {typ, data}
    const r = await fetch('/api/ai/jobs', { method: 'POST', headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(b) });
    const t = await r.text(); let last = null;
    t.split('\n\n').forEach((ch) => { const ev = /event: (\w+)/.exec(ch), da = /data: (.*)/.exec(ch); if (ev) last = { typ: ev[1], data: da ? JSON.parse(da[1]) : null }; });
    return last;
  }, b);
  await api('PUT', '/api/account/lang', { lang: 'de' });
  await api('POST', '/api/first-steps', { answer: 'no' });
  async function openJobs() {                     // W2: Reiter „Aufträge“ im Ort „Saga“
    await p.goto(BASE + '/saga?tab=jobs');
    return until(() => p.evaluate(() => !document.getElementById('sg-jobs').hidden && !!document.querySelector('#sg-jobs .kj-root .kj-list') && !document.querySelector('#sg-jobs .kj-list:empty')));
  }
  async function shot(name) { if (SHOTS) { await sleep(300); await p.screenshot({ path: SHOTS + '/' + name + (E.BR === 'firefox' ? '-firefox' : '') + '.png' }); } }

  // leerer Zustand
  ok('Ort „Aufträge“ öffnet', await openJobs());
  const empty = await p.evaluate(() => (document.querySelector('.kj-empty') || {}).textContent || '');
  ok('leer: „Noch keine Aufträge. Gib mir einen, z. B. …“ + Beispiel-Chip', /^Noch keine Aufträge\. Gib mir einen/.test(empty) && /Pavillon/.test(empty), empty);
  ok('Reiter „Aufträge“ ohne eigene Eingabe (Aufträge gibt man im Gespräch)', await p.evaluate(() => { const f = document.querySelector('#sg-jobs .kj-form'); return !!f && f.hidden && !f.getClientRects().length; }));
  await shot('saga-auftraege-leer-dunkel');
  await p.click('#sg-jobs .kj-empty .kj-chip');
  const chipPlan = await until(() => p.evaluate(() => !document.getElementById('sg-talk').hidden && document.getElementById('sg-tab-talk').getAttribute('aria-selected') === 'true'
    && document.getElementById('sg-mode').getAttribute('aria-pressed') === 'true' && !!document.querySelector('#sg-feed .kj-plan') && +document.querySelector('#sg-feed .kj-plan').dataset.job), 15000);
  ok('Beispiel-Chip: wechselt ins Gespräch, „Als Auftrag“ an, Plan-Karte im Verlauf', !!chipPlan, chipPlan);
  if (chipPlan) await api('POST', '/api/ai/jobs/' + chipPlan + '/cancel', {});
  // Daten: wartet, erledigt, abgebrochen, erledigt mit spaeterer Aenderung (Konflikt)
  const wait = (await sse({ recipe: 'aufgabe', fields: { text: 'Pavillon abholen' } })).data;
  const done = (await sse({ recipe: 'aufgabe', fields: { text: 'Grillkohle kaufen' } })).data;
  await api('POST', '/api/ai/jobs/' + done.job + '/approve', { plan_v: done.plan_v, plan_hash: done.plan_hash });
  const stop = (await sse({ recipe: 'aufgabe', fields: { text: 'Servietten' } })).data;
  await api('POST', '/api/ai/jobs/' + stop.job + '/cancel', {});
  const notes = (await api('GET', '/api/notes')).d;
  const fest = (Array.isArray(notes) ? notes : notes.notes || []).find((n) => n.title === 'Sommerfest');
  const conf = (await sse({ text: 'Trag auf der Seite Sommerfest ein, dass Ben die Grillkohle mitbringt.' })).data;
  ok('Testdaten angelegt', wait && done && stop && conf && conf.job && fest, { wait, conf, fest: !!fest });
  const knopf = (await sse({ recipe: 'eintragen', fields: { page: fest.id, text: 'Clara bringt den Salat mit.\nUnd Brot.' } })).data;
  ok('2504: eintragen per Knopf heißt nach der ersten Zeile, nicht „Auftrag“', knopf && knopf.title === 'Clara bringt den Salat mit.', knopf && knopf.title);
  if (knopf && knopf.job) await api('POST', '/api/ai/jobs/' + knopf.job + '/cancel', {});
  await api('POST', '/api/ai/jobs/' + conf.job + '/approve', { plan_v: conf.plan_v, plan_hash: conf.plan_hash });
  await until(async () => (await api('GET', '/api/ai/jobs/' + done.job)).d.state === 'erledigt' && (await api('GET', '/api/ai/jobs/' + conf.job)).d.state === 'erledigt', 15000);
  const pg = (await api('GET', '/api/notes/' + fest.id)).d;
  await api('PATCH', '/api/notes/' + fest.id, { title: 'Sommerfest', rev: pg.rev, format: 'blocks',
    body: JSON.stringify({ blocks: [{ id: 'h1', type: 'paragraph', data: { text: 'Von Hand umgeschrieben.' } }] }) });

  await openJobs();
  const L = await until(() => p.evaluate(() => {
    const gs = [...document.querySelectorAll('.kj-group')].map((g) => ({ h: g.querySelector('.kj-gh').firstChild.textContent.trim(),
      items: [...g.querySelectorAll('.kj-item')].map((i) => ({ t: i.querySelector('.kj-ititle').textContent, l: i.querySelector('.kj-iline').textContent })) }));
    return gs.length >= 2 && gs;
  }));
  ok('Liste: Gruppen „Wartet auf dich“ und „Fertig“ (leere Gruppen fehlen)', L && L.map((g) => g.h).join('|') === 'Wartet auf dich|Fertig', L);
  const fertig = (L && L.find((g) => g.h === 'Fertig')) || { items: [] };
  ok('Fertig: genaues Wort je Zeile (Erledigt / Abgebrochen)', fertig.items.some((i) => /^Erledigt/.test(i.l)) && fertig.items.some((i) => /^Abgebrochen/.test(i.l)), fertig);
  const wz = (L && L[0].items[0]) || {};
  ok('Wartet auf dich: „Wartet auf dein OK“', /Wartet auf dein OK/.test(wz.l || ''), wz);
  const syms = await p.evaluate(() => [...document.querySelectorAll('#sg-jobs .kj-g-fertig .kj-item')].map((i) => [i.querySelector('.kj-iline').textContent.split(' ')[0], i.querySelector('.kj-isym').textContent]));
  ok('2504: ✓ nur bei „Erledigt“ - „Abgebrochen“ –, „Zurückgenommen“ ↶', syms.length >= 2 && syms.every(([w, y]) => (w === 'Erledigt') === (y === '✓'))
    && syms.some(([w, y]) => w === 'Abgebrochen' && y === '–'), syms);
  await shot('saga-auftraege-dunkel');
  await p.emulateMedia({ colorScheme: 'light' }); await sleep(300); await shot('saga-auftraege-hell'); await p.emulateMedia({ colorScheme: 'dark' });
  // Tastatur: vom Reiter „Aufträge“ ist der erste Eintrag per Tab erreichbar, Enter oeffnet das Detail
  await p.focus('#sg-tab-jobs');
  let reached = false;
  for (let i = 0; i < 12 && !reached; i++) { await p.keyboard.press('Tab'); reached = await p.evaluate(() => document.activeElement && document.activeElement.classList.contains('kj-item')); }
  ok('Tastatur: Auftrags-Zeile per Tab erreichbar', reached);
  // Detail eines erledigten Auftrags
  await p.evaluate((t) => [...document.querySelectorAll('.kj-item')].find((i) => i.textContent.indexOf(t) >= 0).click(), 'Grillkohle kaufen');
  const D = await until(() => p.evaluate(() => { const d = document.querySelector('.kj-detail:not([hidden])'); return d && d.querySelector('.kj-log li') && {
    title: d.querySelector('.kj-dtitle').textContent, state: d.querySelector('.kj-dstate strong').textContent,
    log: [...d.querySelectorAll('.kj-log li')].map((l) => l.textContent), undo: !!d.querySelector('.kj-undo'),
    secs: [...d.querySelectorAll('.kj-sec h4')].map((h) => h.textContent) }; }));
  ok('Detail: Titel und genaues Zustandswort „Erledigt“', D && D.title === 'Grillkohle kaufen' && D.state === 'Erledigt', D);
  ok('Detail: Plan, Protokoll aus job_event', D && D.secs.includes('Plan') && D.secs.includes('Protokoll') && D.log.some((x) => /Freigegeben/.test(x)) && D.log.some((x) => /Erledigt/.test(x)), D);
  const iF = D ? D.log.findIndex((x) => /Freigegeben/.test(x)) : -1, iL = D ? D.log.findIndex((x) => / Läuft$/.test(x)) : -1;
  ok('2504: Protokoll „Freigegeben“ vor „Läuft“', iF >= 0 && iL > iF, D && D.log);
  ok('Detail: Rückgängig dauerhaft möglich', D && D.undo);
  await shot('saga-detail-dunkel');
  await p.click('.kj-detail .kj-undo');
  if (await until(() => p.evaluate(() => !!document.querySelector('.hk-ask-box')), 2000)) await p.click('.hk-ask-box .btn-destr');
  ok('Rückgängig im Detail -> „Zurückgenommen“', await until(async () => (await api('GET', '/api/ai/jobs/' + done.job)).d.state === 'zurueckgenommen'));
  ok('Detail zeigt danach „Zurückgenommen“', await until(() => p.evaluate(() => /Zurückgenommen/.test((document.querySelector('.kj-detail .kj-dstate') || {}).textContent || ''))));
  await p.click('.kj-back');
  // Konflikt: Detail des Eintrags in "Sommerfest"
  await until(() => p.evaluate(() => !!document.querySelector('.kj-item')));
  await p.evaluate((id) => document.querySelectorAll('.kj-item').length && [...document.querySelectorAll('.kj-item')].find((i) => /Ben/.test(i.textContent)).click(), conf.job);
  const K = await until(() => p.evaluate(() => { const d = document.querySelector('.kj-detail:not([hidden]) .kj-changed'); return d && d.textContent; }));
  ok('Konflikt: „Das wurde seitdem geändert.“ statt Rückgängig', K && /Das wurde seitdem geändert\./.test(K), K);
  // 2723 (gefunden bei 2530, Firefox): ein Live-Ereignis zeichnet das Detail zwischen Klick auf „Alte Fassung ansehen“
  // und Antwort neu - gezielt erzeugt: Antwort per route zurueckgehalten, Auftrag mit geaendertem Stand („updated“)
  // ausgeliefert und „ai.job.changed“ geschickt. Der Text muss trotzdem beim ersten Klick erscheinen (am neuen Knopf).
  const vurl = new URL((((await api('GET', '/api/ai/jobs/' + conf.job)).d.changes || []).map((c) => c.version_url)
    .find(Boolean)) || '/-', BASE).href;
  const jobPath = '/api/ai/jobs/' + conf.job, isVer = (u) => u.href === vurl, isJob = (u) => u.pathname === jobPath;
  let held = false, release = null; const gate = new Promise((r) => { release = r; });
  const onVer = async (route) => { held = true; await gate; await route.continue(); };
  const bump = async (route) => { const r = await route.fetch(); const j = await r.json(); j.updated = (j.updated || 0) + 1;
    await route.fulfill({ response: r, json: j }); };
  const changed = () => p.evaluate((id) => document.dispatchEvent(new CustomEvent('hk-live',
    { detail: { type: 'ai.job.changed', data: { id: id, state: 'erledigt' } } })), conf.job);
  await p.route(isVer, onVer);
  await p.evaluate(() => { window.__kjBtn = document.querySelector('.kj-detail .kj-old'); });
  await p.click('.kj-detail .kj-old');
  const asked = await until(() => held, 5000);
  await p.route(isJob, bump); await changed();
  const redrawn = await until(() => p.evaluate(() => !!window.__kjBtn && !window.__kjBtn.isConnected
    && !!document.querySelector('.kj-detail .kj-old')), 5000);
  await p.unroute(isJob, bump); release();
  const old = await until(() => p.evaluate(() => { const o = document.querySelector('.kj-detail .kj-oldtext pre');
    return o && /Pavillon/.test(o.textContent) && o.closest('.kj-oldtext').textContent; }), 5000);
  await p.unroute(isVer, onVer);
  ok('2723: Detail zwischen Klick und Antwort neu gezeichnet – „Alte Fassung“ zeigt beim 1. Klick den Stand vor Marin',
    asked && redrawn && old && /Pavillon/.test(old) && !/umgeschrieben/.test(old), { asked, redrawn, old });
  { // zurueck auf den echten Stand: zeichnet noch einmal neu, die offene „Alte Fassung“ bleibt dabei erhalten
    await p.evaluate(() => { window.__kjH = document.querySelector('.kj-detail .kj-dtitle');
      window.__kjOld = document.querySelector('.kj-detail .kj-oldtext'); });
    await changed();
    const back = await until(() => p.evaluate(() => !window.__kjH.isConnected
      && !!document.querySelector('.kj-detail .kj-dtitle')), 5000);
    const still = await p.evaluate(() => { const o = document.querySelector('.kj-detail .kj-oldtext');
      return !!o && o === window.__kjOld; });
    ok('2723: Neuzeichnen bei neuem Stand behält die offene „Alte Fassung“', back && still, { back, still });
  }
  await shot('saga-konflikt-dunkel');
  { // 2515 Pruefer prr2: Abgleich (erstes hello, hello, resync) zeichnet das Detail nicht neu - „Alte Fassung“ bleibt offen
    const gets = []; const onReq = (r) => { if (r.method() === 'GET' && /\/api\/ai\/jobs\/\d+$/.test(r.url())) gets.push(r.url()); };
    p.on('request', onReq);
    await p.evaluate(() => { window.__kjOld = document.querySelector('.kj-detail .kj-oldtext'); document.dispatchEvent(new CustomEvent('hk-live', { detail: { type: 'live.hello', data: { first: true } } })); });
    await sleep(800); const g1 = gets.length;
    for (const ev of [{ type: 'live.hello', data: { first: false } }, { type: 'resync', data: {} }]) {
      await p.evaluate((ev) => document.dispatchEvent(new CustomEvent('hk-live', { detail: ev })), ev); await sleep(900);
    }
    const kept = await p.evaluate(() => { const o = document.querySelector('.kj-detail .kj-oldtext'); return { same: !!o && o === window.__kjOld, txt: o && o.textContent }; });
    p.off('request', onReq);
    ok('2515: hello (auch das erste)/resync ohne neuen Stand zeichnen das Detail nicht neu – „Alte Fassung“ bleibt offen (' + JSON.stringify({ g1, n: gets.length }) + ')',
      // je Ereignis mindestens ein Abgleich; ein Live-Ereignis dazwischen darf einen weiteren GET ausloesen (Firefox, prr2)
      g1 >= 1 && gets.length >= 3 && kept.same && /Pavillon/.test(kept.txt || ''), { g1, gets, kept });
  }
  const pg2 = (await api('GET', '/api/notes/' + fest.id)).d;
  ok('Konflikt: nichts überschrieben', /umgeschrieben/.test(pg2.body || ''));
  await p.click('.kj-back');
  // Zustandswoerter in 5 Sprachen (Systemtext vom Server)
  for (const lg of ['de', 'en', 'es', 'ru', 'th']) {
    await api('PUT', '/api/account/lang', { lang: lg });
    const d = (await api('GET', '/api/ai/jobs')).d;
    ok(`Gruppen in ${lg}: ${WORDS[lg].join(' · ')}`, JSON.stringify(d.groups.map((g) => g.label)) === JSON.stringify(WORDS[lg]), d.groups.map((g) => g.label));
  }
  await api('PUT', '/api/account/lang', { lang: 'en' });
  await openJobs();
  const en = await p.evaluate(() => ({ tab: document.getElementById('sg-tab-jobs').textContent, talk: document.getElementById('sg-tab-talk').textContent }));
  await p.click('#sg-tab-talk');
  const enMode = await p.evaluate(() => document.getElementById('sg-mode').textContent);
  ok('2505 en: Reiter „Jobs“ (nicht „Tasks“), Umschalter „As a job“', en.tab === 'Jobs' && en.talk === 'Conversation' && enMode === 'As a job', { en, enMode });
  await api('PUT', '/api/account/lang', { lang: 'es' });
  await openJobs();
  const es = await p.evaluate(() => document.getElementById('sg-tab-jobs').textContent);
  ok('2505 es: Reiter „Encargos“ (nicht „Tareas“)', es === 'Encargos', es);
  await api('PUT', '/api/account/lang', { lang: 'de' });
  // schmal: Liste ohne waagrechten Ueberlauf, Eintraege >= 44 px
  await p.setViewportSize({ width: 390, height: 844 }); await openJobs();
  const mob = await p.evaluate(() => ({ h: Math.min(...[...document.querySelectorAll('#sg-jobs .kj-item')].map((i) => i.getBoundingClientRect().height)),
    over: document.documentElement.scrollWidth > innerWidth + 1 }));
  ok('schmal: Einträge ≥ 44 px, kein waagrechter Überlauf', mob.h >= 44 && !mob.over, mob);
  await shot('saga-auftraege-schmal-dunkel');
  await p.emulateMedia({ colorScheme: 'light' }); await sleep(300); await shot('saga-auftraege-schmal-hell'); await p.emulateMedia({ colorScheme: 'dark' });
  // pweb 1: nach dem Widerruf bleiben die Auftraege erreichbar (Liste, Detail, Abbrechen, Rueckgaengig), Gespraech gesperrt
  await p.setViewportSize({ width: 1440, height: 900 });
  const sv = (await sse({ recipe: 'aufgabe', fields: { text: 'Servietten kaufen' } })).data;
  await api('POST', '/api/ai/jobs/' + sv.job + '/approve', { plan_v: sv.plan_v, plan_hash: sv.plan_hash });
  await until(async () => (await api('GET', '/api/ai/jobs/' + sv.job)).d.state === 'erledigt', 15000);
  const wd = await api('DELETE', '/api/ai/consent');
  ok('Widerruf (Testvorbereitung)', wd.s === 200 && wd.d.consent.state === 'withdrawn', wd);
  await p.goto(BASE + '/saga'); await sleep(1500);
  const W1 = await until(() => p.evaluate(() => !document.getElementById('sg-tabs').hidden && ({ intro: !!document.querySelector('#sg-intro .sg-intro'),
    form: !document.getElementById('sg-ask').hidden, feed: !document.getElementById('sg-feed').hidden,
    tabs: [...document.querySelectorAll('#sg-tabs [role=tab]')].map((b) => b.textContent) })), 8000);
  ok('pweb 1: nach Widerruf - Kennenlernen-Karte, Gespräch/„Als Auftrag“ gesperrt, Reiter „Aufträge“ sichtbar', W1 && W1.intro && !W1.form && !W1.feed && W1.tabs.join('|') === 'Gespräch|Aufträge', W1);
  await p.click('#sg-tab-jobs');
  const W2 = await until(() => p.evaluate(() => { const n = document.getElementById('sg-jobs-note'); return n && !n.hidden && document.querySelector('#sg-jobs .kj-item') && {
    note: n.textContent, items: [...document.querySelectorAll('#sg-jobs .kj-ititle')].map((x) => x.textContent) }; }), 8000);
  ok('pweb 1: Hinweis „angehalten, weil du die Einwilligung widerrufen hast“ + Liste', W2 && /angehalten, weil du die Einwilligung widerrufen hast/.test(W2.note)
    && W2.items.indexOf('Servietten kaufen') >= 0 && W2.items.indexOf('Pavillon abholen') >= 0, W2);
  await shot('saga-widerruf-auftraege-dunkel');
  await p.emulateMedia({ colorScheme: 'light' }); await sleep(300); await shot('saga-widerruf-auftraege-hell'); await p.emulateMedia({ colorScheme: 'dark' });
  await p.evaluate(() => [...document.querySelectorAll('#sg-jobs .kj-item')].find((i) => /Servietten kaufen/.test(i.textContent)).click());
  await until(() => p.evaluate(() => !!document.querySelector('#sg-jobs .kj-detail:not([hidden]) .kj-undo')));
  await p.click('#sg-jobs .kj-detail .kj-undo');
  if (await until(() => p.evaluate(() => !!document.querySelector('.hk-ask-box')), 2000)) await p.click('.hk-ask-box .btn-destr');
  ok('pweb 1: Rückgängig ohne Einwilligung', await until(async () => (await api('GET', '/api/ai/jobs/' + sv.job)).d.state === 'zurueckgenommen'));
  await p.click('#sg-jobs .kj-back');
  await until(() => p.evaluate(() => !!document.querySelector('#sg-jobs .kj-item')));
  await p.evaluate(() => [...document.querySelectorAll('#sg-jobs .kj-item')].find((i) => /Pavillon abholen/.test(i.textContent)).click());
  await until(() => p.evaluate(() => !!document.querySelector('#sg-jobs .kj-detail:not([hidden]) .kj-no, #sg-jobs .kj-detail:not([hidden]) .kj-cancel')));
  await p.click('#sg-jobs .kj-detail .kj-no, #sg-jobs .kj-detail .kj-cancel');
  ok('pweb 1: Abbrechen ohne Einwilligung', await until(async () => (await api('GET', '/api/ai/jobs/' + wait.job)).d.state === 'abgebrochen'));
  await shot('saga-widerruf-detail-dunkel');
  await p.click('#sg-tab-talk');
  ok('pweb 1: Gespräch zeigt nur die Kennenlernen-Karte (keine Eingabe)', await p.evaluate(() => !document.getElementById('sg-talk').hidden && !!document.querySelector('#sg-intro .sg-intro') && document.getElementById('sg-ask').hidden));
  { const st = await api('GET', '/api/ai/status');               // wieder einwilligen (Aufraeumen)
    await api('POST', '/api/ai/consent', { answer: 'no_ideas', version: st.d.intro.version, host: st.d.intro.host }); }
  await api('POST', '/api/ai/jobs/' + wait.job + '/cancel', {});
  ok('keine Skriptfehler', !errs.length, errs);
}

(async () => {
  const fake = spawn(PY, [path.join(__dirname, 'fakeai.py'), PORT], { stdio: 'ignore' });
  process.on('exit', () => { try { fake.kill(); } catch (e) { /* schon weg */ } });   // auch bei Abbruch (2530)
  for (const sig of ['SIGTERM', 'SIGINT']) process.on(sig, () => process.exit(1));
  let br = null;
  try {
    console.log('INFO rig ' + rig('setup', 'sommerfest'));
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
  console.log(`\nKollegin Aufträge (Browser) ${R.length - bad}/${R.length}` + (bad ? ' - FEHLER' : ' - ALLES GRUEN'));
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
