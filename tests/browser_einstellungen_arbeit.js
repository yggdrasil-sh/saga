// Saga 3681 (UI-Rework 2/5, Scheibe 3) - Assistent, Gedaechtnis, Seiten, Kalender, Lesezeichen, Kontakte und Hilfe im neuen
// Muster der Einstellungen. Je Bereich: alles, was er vorher konnte, geht weiter (dieselben Anfragen, jede Einstellung schickt nur
// sich selbst), Aufbau aus den Bausteinen (Gruppen, Karten, Zeilen, Schalter, Etiketten in Worten, "Mehr dazu"); Schalter und
// Auswahlen speichern sofort, was zusammengehoert (Kalender eines Kontos, Landesvorwahl) geht ueber den Speicherbalken.
// Dazu die offenen Punkte aus Scheibe 2: Mein Backup schickt Ausstehendes beim Verlassen der Seite, die Suche findet "QR" und
// "Zugriff von aussen", es: Schritt "Erledigt" = "Hecho".
// Inline-Styles: ausgenommen die Avatare der Kontakte (.kb-av, Farbe und Groesse per CSSOM wie vorher).
// Konto: eaw-web aus tests/einstellungen_arbeit_setup.py (KI an, Einwilligung erteilt; Kalender der Radicale-Attrappe des Laufs).
//   SAGA_BASE=http://127.0.0.1:8099 [PLAYWRIGHT=...] node tests/browser_einstellungen_arbeit.js   (cwd = Worktree, PYTHONPATH wie im Lauf)
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const { execFileSync } = require('child_process');
const fs = require('fs'), path = require('path');
const E = process.env, BASE = E.SAGA_BASE, PY = E.PY || 'python';
if (!BASE) { console.error('SAGA_BASE setzen'); process.exit(2); }
let fails = 0, n = 0;
const ok = (c, m, x) => { n++; if (c) console.log('OK  ', m); else { fails++; console.log('FEHL', m, x === undefined ? '' : JSON.stringify(x)); } };
const py = (a) => JSON.parse(execFileSync(PY, [path.join(__dirname, 'einstellungen_arbeit_setup.py'), a], { env: E, encoding: 'utf8' }).trim().split('\n').pop());
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const XSS = '<img src=x onerror="window.__xss=1">';

(async () => {
  const S = py('--setup'); await sleep(6000);                 // Einstellungen im Server 5 s zwischengespeichert
  const b = await chromium.launch({ channel: E.PW_CHANNEL || undefined }), errs = [];
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, locale: 'de-DE', colorScheme: 'dark' });
  const p = await ctx.newPage(); p.on('pageerror', e => errs.push(String(e)));
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', S.user); await p.fill('input[name=password]', S.pw);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  const api = (m, u, body) => p.evaluate(async ([m, u, b]) => {
    const r = await fetch(u, { method: m, credentials: 'same-origin', headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    return { s: r.status, d: await r.json().catch(() => ({})) };
  }, [m, u, body]);
  const until = async (fn, ms) => { const t = Date.now() + (ms || 5000); for (;;) { const v = await fn(); if (v || Date.now() > t) return v; await p.waitForTimeout(100); } };
  // alle Anfragen an /api/ mitschreiben; Attrappen: "METHODE /pfad" -> Antwort
  const M = {}, calls = [], DELAY = {};               // DELAY["METHODE /pfad"] = ms: echte Anfrage verzoegert weiterreichen
  await p.route(u => /^\/api\//.test(new URL(u).pathname), async r => {
    const q = r.request(), pth = new URL(q.url()).pathname, key = q.method() + ' ' + pth;
    let body = null; try { body = q.postData() ? JSON.parse(q.postData()) : null; } catch (e) { body = q.postData(); }
    if (q.method() !== 'GET') calls.push({ m: q.method(), path: pth, body });
    if (DELAY[key]) await sleep(DELAY[key]);
    if (!(key in M)) return r.continue();
    const v = typeof M[key] === 'function' ? M[key](body) : M[key];
    if (v && v.status) return r.fulfill({ status: v.status, json: v.json });
    return r.fulfill({ json: v });
  });
  // jeder Bereich fuer sich: bricht einer ab (z. B. auf einem aelteren Stand), laufen die anderen weiter
  const area = async (name, fn) => { try { await fn(); } catch (e) { ok(false, name + ': Abbruch – ' + String(e.message || e).split('\n')[0]); } };
  p.setDefaultTimeout(8000); let r = null;
  const sent = (m, pth) => calls.filter(c => c.m === m && (pth instanceof RegExp ? pth.test(c.path) : c.path === pth));
  const open = async k => { calls.length = 0; await p.goto(BASE + '/dashboard?settings=' + k); await p.waitForSelector('.hk-dialog-set'); await p.waitForTimeout(1500); };
  const noInline = pane => p.evaluate(pane => [...document.querySelectorAll('#hk-pane-' + pane + ' [style]:not(.kb-av)')].map(x => x.className + ':' + x.getAttribute('style')), pane);
  const text = sel => p.evaluate(s => (document.querySelector(s) || {}).textContent || '', sel);
  const bar = pane => p.evaluate(pn => { const s = document.querySelector('#hk-pane-' + pn + ' .sp-savebar'); return s && !s.hidden ? s.textContent.replace(/\s+/g, ' ').trim() : ''; }, pane);
  // Zeile der Bausteine, in der ein Steuerelement steht: Schalter (role=switch) bzw. Auswahl in .sp-row mit Name
  const rowOf = sel => p.evaluate(s => { const i = document.querySelector(s); const r = i && i.closest('.sp-row'); return r ? { n: (r.querySelector('.sp-row-n') || {}).textContent || '', sw: i.classList.contains('hk-switch') && i.getAttribute('role') === 'switch', card: !!r.closest('.sp-card') } : null; }, sel);

  // ============================================================================================ Assistent
  await area('Assistent', async () => {
    await open('saga');
    // 3681 Teil B-1: der Bereich heisst "Assistent" (Navigation und Ueberschrift), die Gruppe links bleibt "Saga"
    const nm = await p.evaluate(() => { const b = document.getElementById('hk-tab-saga'), g = b && b.closest('.hk-setnav-g'); return { nav: b && b.querySelector('.hk-setnav-t').textContent, grp: g && g.querySelector('.hk-setnav-h').textContent, h: (document.getElementById('hk-pane-h-saga') || {}).textContent }; });
    ok(nm.nav === 'Assistent' && nm.h === 'Assistent' && nm.grp === 'Saga', 'Assistent: Navigation und Überschrift „Assistent“, Gruppe links bleibt „Saga“', nm);
    await until(() => p.$('#hk-pane-saga .sg-set-consent'), 6000);
    r = await rowOf('#hk-saga-sal');
    ok(r && r.n === 'Anrede' && r.card, 'Assistent: Anrede als Zeile einer Karte', r);
    await p.selectOption('#hk-saga-sal', 'sie');
    ok(await until(() => sent('PUT', '/api/ai/prefs').some(c => c.body.salutation === 'sie')) && await until(async () => /Gespeichert/.test(await text('#hk-pane-saga .sg-set-prefs .hk-status'))), 'Assistent: Anrede speichert sofort (PUT /api/ai/prefs {salutation}) und meldet „Gespeichert“ in der Karte');
    ok(await until(async () => (await api('GET', '/api/ai/prefs')).d.salutation === 'sie'), 'Assistent: Anrede ist gespeichert');
    await p.selectOption('#hk-saga-sal', '');
    r = await rowOf('#hk-saga-today');
    ok(r && r.sw && /Tageszeile/.test(r.n), 'Assistent: „Tageszeile auf Heute“ ist ein Schalter in einer Zeile', r);
    ok(await p.evaluate(() => { const i = document.getElementById('hk-saga-today'), h = document.getElementById('hk-saga-today-h'); return !!h && i.getAttribute('aria-describedby') === h.id && /Ohne KI/.test(h.textContent); }), 'Assistent: Erklärung der Tageszeile hängt am Schalter (aria-describedby)');
    const t0 = await p.isChecked('#hk-saga-today');
    calls.length = 0; await p.click('#hk-pane-saga .hk-saga-today .sp-row-n');
    ok(await until(() => sent('PUT', '/api/ai/today').length === 1 && sent('PUT', '/api/ai/today')[0].body.on === !t0), 'Assistent: Klick auf den Namen schaltet die Tageszeile (PUT /api/ai/today)', sent('PUT', '/api/ai/today'));
    await until(async () => !(await p.isDisabled('#hk-saga-today'))); await p.click('#hk-saga-today'); await p.waitForTimeout(500);
    const cs = await p.evaluate(() => { const r = document.querySelector('#hk-pane-saga .sg-set-consent'); return r && { tag: (r.querySelector('.sp-tag') || {}).className + ':' + (r.querySelector('.sp-tag') || {}).textContent, st: (r.querySelector('.sg-set-state') || {}).textContent }; });
    ok(cs && cs.tag === 'sp-tag sp-tag-ok:Erteilt' && /Du nutzt .* seit/.test(cs.st), 'Assistent: Einwilligung als Zeile mit Etikett „Erteilt“ und dem Satz „Du nutzt … seit …“', cs);
    const hist = await p.evaluate(() => { const r = [...document.querySelectorAll('#hk-pane-saga .sg-set-row')].find(x => /Verlauf speichern/.test(x.textContent)); const i = r && r.querySelector('input[type=checkbox]'); return r && i ? { sw: i.getAttribute('role'), on: i.checked, d: (r.querySelector('.sp-row-d') || {}).textContent } : null; });
    ok(hist && hist.sw === 'switch' && /24 Stunden/.test(hist.d), 'Assistent: „Verlauf speichern“ als Schalterzeile mit Satz', hist);
    calls.length = 0;
    await p.locator('#hk-pane-saga .sg-set-row', { hasText: 'Verlauf speichern' }).locator('input').click();
    ok(await until(() => sent('PUT', '/api/ai/prefs').some(c => c.body.history === !hist.on)), 'Assistent: Verlauf speichern sofort (PUT /api/ai/prefs {history})');
    await p.locator('#hk-pane-saga .sg-set-row', { hasText: 'Verlauf speichern' }).locator('input').click(); await p.waitForTimeout(400);
    const src = await p.evaluate(() => { const g = [...document.querySelectorAll('#hk-pane-saga .sp-group')].find(x => /lesen darf/.test((x.querySelector('h4') || {}).textContent || '')); return g ? [...g.querySelectorAll('.sp-row')].map(r => r.querySelector('.sp-row-n').textContent + ':' + (r.querySelector('.hk-switch') || {}).checked) : null; });
    ok(src && src.length === 4 && src.every(x => /:true$/.test(x)) && /^Aufgaben/.test(src[1]), 'Assistent: Gruppe „Was … lesen darf“ mit vier Schaltern (Seiten, Aufgaben, Termine, Chat)', src);
    calls.length = 0;
    await p.locator('#hk-pane-saga .sg-set-row', { hasText: 'Aufgaben' }).locator('.hk-switch').click();
    ok(await until(() => sent('PUT', '/api/ai/prefs').some(c => c.body.sources && c.body.sources.tasks === false && Object.keys(c.body.sources).length === 1)), 'Assistent: eine Quelle aus schickt nur sie (sources {tasks:false})', calls);
    ok(await until(async () => (await api('GET', '/api/ai/prefs')).d.sources.tasks === false), 'Assistent: Quelle ist gespeichert', (await api('GET', '/api/ai/prefs')).d.sources);
    await p.locator('#hk-pane-saga .sg-set-row', { hasText: 'Aufgaben' }).locator('.hk-switch').click(); await p.waitForTimeout(400);
    const md = await p.evaluate(() => { const m = document.getElementById('sg-mydata'); return m && { grp: m.classList.contains('sp-group'), h: m.querySelector('h4').textContent, card: !!m.querySelector('.sp-card'), btns: [...m.querySelectorAll('.btn')].map(b => b.textContent), destr: !!m.querySelector('.sp-card-f .btn-destr'), adm: (m.querySelector('.sp-card .sg-admin summary') || {}).textContent }; });
    ok(md && md.grp && md.h === 'Meine Daten' && md.card && md.destr && md.adm === 'Was mein Admin sehen kann'
      && ['Einwilligung widerrufen', 'Verlauf und Aufträge exportieren (JSON)', 'Alles löschen'].every(x => md.btns.indexOf(x) >= 0), 'Assistent: „Meine Daten“ als Gruppe mit Karte: Export, Widerrufen, Alles löschen (Fußzeile), „Was mein Admin sehen kann“', md);
    await p.click('#sg-mydata .btn-destr'); await until(() => p.$('.hk-ask'), 3000);
    ok(/Alles löschen\?/.test(await text('.hk-ask-t')), 'Assistent: „Alles löschen“ fragt nach');
    await p.locator('.hk-ask .btn', { hasText: 'Abbrechen' }).click(); await p.waitForTimeout(300);
    ok(sent('DELETE', /\/api\/ai\//).length === 0, 'Assistent: Abbrechen löscht nichts');
    ok((await noInline('saga')).length === 0, 'Assistent: keine Inline-Styles', await noInline('saga'));

  });
  // ============================================================================================ Gedaechtnis
  await area('Gedaechtnis', async () => {
    await api('POST', '/api/account/memory/setup');
    await open('memory'); await until(() => p.$('#hk-mem-on'), 6000);
    r = await rowOf('#hk-mem-on');
    ok(r && r.sw && r.n === 'Gedächtnis nutzen' && r.card, 'Gedächtnis: „Gedächtnis nutzen“ als Schalterzeile einer Karte', r);
    ok(await p.evaluate(() => !!document.querySelector('label[for=hk-mem-on]') && !!document.querySelector('label[for=hk-mem-db]') && !!document.querySelector('.hk-mem-corec #hk-mem-core')), 'Gedächtnis: Datenbank und Ich-Kern-Seite als Zeilen mit Etikett');
    const cols = await p.evaluate(() => [...document.querySelectorAll('#hk-pane-memory .hk-mem-cols li.sp-row')].map(li => ({ f: li.dataset.f, n: li.querySelector('.sp-row-n').textContent, tag: (li.querySelector('.sp-tag') || {}).textContent, ib: (li.querySelector('.sp-row-n .hk-mem-ib') || {}).textContent, lab: (li.querySelector('.hk-mem-ib') || { getAttribute: () => '' }).getAttribute('aria-label') })));
    ok(cols.length >= 10 && cols.every(c => c.tag === 'gefunden'), 'Gedächtnis: Spalten als Zeilen mit Etikett „gefunden“', cols.slice(0, 3));
    // 3681 B-2: je Spalte das kleine ⓘ (wie auf main) statt elfmal „Mehr dazu“; aria-label nennt die Frage
    ok(cols.every(c => c.ib === 'ⓘ' && /^Wozu „.+“\?$/.test(c.lab)) && !/Mehr dazu/.test(await text('#hk-pane-memory .hk-mem-cols')), 'Gedächtnis: je Spalte ein ⓘ neben dem Namen (aria-label „Wozu …?“), kein „Mehr dazu“', cols.slice(0, 2));
    const ib = p.locator('#hk-pane-memory .hk-mem-cols .hk-mem-ib').first();
    await ib.click();
    ok(await p.evaluate(() => { const b = document.querySelector('#hk-pane-memory .hk-mem-cols .hk-mem-ib'), x = document.getElementById(b.getAttribute('aria-controls')); return b.tagName === 'BUTTON' && b.getAttribute('aria-expanded') === 'true' && x && !x.hidden && x.textContent.length > 20; }), 'Gedächtnis: ⓘ klappt die Erklärung auf (Knopf, aria-expanded, aria-controls)');
    await ib.focus(); await p.keyboard.press('Enter');
    ok(await p.evaluate(() => { const b = document.querySelector('#hk-pane-memory .hk-mem-cols .hk-mem-ib'); return document.activeElement === b && b.getAttribute('aria-expanded') === 'false' && document.getElementById(b.getAttribute('aria-controls')).hidden; }), 'Gedächtnis: ⓘ per Tastatur (Enter) wieder zu');
    // Pflichtfelder zugeklappt wie die Glocken (HK.sp.fold): Kurzfassung, „Anpassen“, Schalter speichern sofort
    const reqOf = () => p.evaluate(() => { const f = document.getElementById('hk-mem-req'), c = f && f.closest('.sp-card'), h = c && c.querySelector('.hk-mem-req-head'), b = h && h.querySelector('button');
      return f && { card: !!c, sum: h && h.querySelector('.sp-row-n').textContent, hid: f.hidden, btn: b && b.textContent, exp: b && b.getAttribute('aria-expanded'), ctl: b && b.getAttribute('aria-controls'), lg: f.querySelector('legend').textContent,
        rows: [...f.querySelectorAll('.sp-row')].map(r => r.dataset.f + ':' + (r.querySelector('.hk-switch') || {}).checked) }; });
    let req = await reqOf();
    ok(req && req.card && req.sum === 'Pflicht beim Anlegen: keine' && req.hid && req.btn === 'Anpassen' && req.exp === 'false' && req.ctl === 'hk-mem-req', 'Gedächtnis: Pflichtfelder zugeklappt mit „Pflicht beim Anlegen: keine“ und „Anpassen“', req);
    await p.click('#hk-pane-memory .hk-mem-req-head button');
    req = await reqOf();
    ok(req && !req.hid && req.exp === 'true' && req.btn === 'Zuklappen' && req.lg === 'Pflicht beim Anlegen' && req.rows.length === 6 && req.rows.every(x => /:false$/.test(x)), 'Gedächtnis: „Anpassen“ zeigt sechs Schalter (ab Werk aus)', req);
    DELAY['PUT /api/account/memory'] = 1500; calls.length = 0;
    await p.click('label[data-f=projekt]');
    ok((await reqOf()).sum === 'Pflicht beim Anlegen: Projekt', 'Gedächtnis: Kurzfassung ändert sich sofort beim Schalten (vor der Antwort)', await reqOf());
    ok(await until(() => sent('PUT', '/api/account/memory').some(c => JSON.stringify(c.body.required) === '["projekt"]')), 'Gedächtnis: Pflichtfeld „Projekt“ speichert sofort (PUT required)', calls);
    await until(() => p.evaluate(() => { const x = document.getElementById('hk-mem-req-art'); return x && !x.disabled; }), 4000);
    await p.click('label[data-f=art]');
    ok((await reqOf()).sum === 'Pflicht beim Anlegen: Projekt, Art', 'Gedächtnis: zwei Felder – „Pflicht beim Anlegen: Projekt, Art“', await reqOf());
    delete DELAY['PUT /api/account/memory'];
    ok(await until(async () => ((await api('GET', '/api/account/memory')).d.required || []).join() === 'projekt,art', 6000), 'Gedächtnis: Server hat Projekt und Art als Pflicht');
    await until(() => p.evaluate(() => { const x = document.getElementById('hk-mem-req-art'); return x && !x.disabled; }), 4000);
    req = await reqOf();
    ok(req && !req.hid && req.sum === 'Pflicht beim Anlegen: Projekt, Art', 'Gedächtnis: nach dem Speichern bleibt die Liste offen, Kurzfassung stimmt', req);
    await open('memory'); await until(() => p.$('#hk-mem-req'), 6000);
    req = await reqOf();
    ok(req && req.hid && req.sum === 'Pflicht beim Anlegen: Projekt, Art' && req.rows.join() === 'projekt:true,art:true,schlagworte:false,wichtigkeit:false,valenz:false,erregung:false', 'Gedächtnis: nach dem Neuladen zugeklappt, Kurzfassung und Schalter wie gespeichert', req);
    await api('PUT', '/api/account/memory', { required: [] });
    await open('memory'); await until(() => p.$('#hk-mem-req'), 6000);
    const hs = await p.evaluate(() => [...document.querySelectorAll('#hk-pane-memory .sp-group > h4')].map(h => h.textContent));
    ok(['Pflichtfelder', 'Stand', 'Nickerchen', 'Schattenmodus (Probelauf)'].every(x => hs.indexOf(x) >= 0) && hs.some(h => /^Spalten in/.test(h)), 'Gedächtnis: Gruppen Spalten, Pflichtfelder, Stand, Nickerchen, Schattenmodus', hs);
    r = await rowOf('#hk-mem-shadow');
    ok(r && r.sw && r.n === 'Schattenmodus', 'Gedächtnis: Schattenmodus als Schalterzeile', r);
    ok(await p.evaluate(() => document.getElementById('hk-mem-forget').classList.contains('btn-danger')), 'Gedächtnis: „Spuren löschen“ rot (gefährlich)');
    calls.length = 0; await p.click('#hk-mem-on');
    ok(await until(() => sent('PUT', '/api/account/memory').some(c => c.body.db === null && c.body.core === null)), 'Gedächtnis: Schalter „nutzen“ aus speichert sofort (Datenbank lösen, sie bleibt)', calls);
    await until(async () => !(await p.isDisabled('#hk-mem-on'))); await p.click('#hk-mem-on'); await p.waitForTimeout(300);
    ok(await p.isVisible('#hk-mem-db') && await p.isChecked('#hk-mem-on'), 'Gedächtnis: wieder an zeigt die Auswahl der Datenbank');
    ok((await noInline('memory')).length === 0, 'Gedächtnis: keine Inline-Styles', await noInline('memory'));

  });
  // ============================================================================================ Seiten
  await area('Seiten', async () => {
    await open('pages'); await until(() => p.$('#hk-random-cover'), 6000);
    r = await rowOf('#hk-random-cover');
    ok(r && r.sw && /zufälligem Titelbild/.test(r.n) && r.card, 'Seiten: „Neue Seiten mit zufälligem Titelbild“ als Schalterzeile', r);
    ok(await p.evaluate(() => { const x = document.querySelector('#hk-pane-pages .hk-pg-cover .sp-row-x'); return !!x && x.hidden && /Titelbild-Galerie/.test(x.textContent); }), 'Seiten: Erklärung vollständig hinter „Mehr dazu“');
    const rc = await p.isChecked('#hk-random-cover');
    await p.click('#hk-pane-pages .hk-pg-cover .sp-link');
    ok(await p.isChecked('#hk-random-cover') === rc && await p.isVisible('#hk-pane-pages .hk-pg-cover .sp-row-x'), 'Seiten: „Mehr dazu“ klappt auf, ohne den Schalter umzulegen');
    calls.length = 0; await p.click('#hk-pane-pages .hk-pg-cover .sp-row-n');
    ok(await until(() => sent('PUT', '/api/account/pages').some(c => c.body.random_cover === !rc)) && (await api('GET', '/api/account/pages')).d.random_cover === !rc, 'Seiten: Klick auf den Namen schaltet und speichert sofort (PUT /api/account/pages)');
    await until(async () => !(await p.isDisabled('#hk-random-cover'))); await p.click('#hk-random-cover'); await p.waitForTimeout(400);
    ok(/Gespeichert/.test(await text('#hk-pane-pages .hk-status')), 'Seiten: Meldung „Gespeichert“ in der Karte');
    const ed = await p.evaluate(() => { const r = document.querySelector('#hk-pane-pages .hk-pg-editor'); return r ? { n: (r.querySelector('.sp-row-n') || {}).textContent, d: (r.querySelector('.sp-row-d') || {}).textContent || '', sw: !!r.querySelector('#hk-editor-tiptap') } : null; });
    ok(ed && (ed.sw ? /Tiptap/.test(ed.n) : ed.n === 'Seiten-Editor' && /^Standard \(Tiptap\) – festgelegt vom Admin\.$|^Klassisch \(Editor\.js\) – festgelegt vom Admin\.$/.test(ed.d)), 'Seiten: Seiten-Editor als Zeile mit Titel und Beschreibung (Schalter oder „… – festgelegt vom Admin.“)', ed);
    ok((await noInline('pages')).length === 0, 'Seiten: keine Inline-Styles', await noInline('pages'));

  });
  // ============================================================================================ Kalender
  await area('Kalender', async () => {
    if (S.caldav) {
      const t = await api('POST', '/api/settings/calendars/test', { base_url: S.caldav, username: S.radUser, password: S.radPw });
      const cals = (t.d.calendars || []).map(c => Object.assign({}, c, { show: true }));
      const a = await api('POST', '/api/settings/calendars', { base_url: S.caldav, username: S.radUser, password: S.radPw, label: 'Familie ' + XSS, calendars: cals });
      ok(a.s === 200 && cals.length >= 2, 'Kalender: Konto mit zwei Kalendern angelegt (Radicale)', { s: a.s, n: cals.length });
      await open('calendar'); await until(() => p.$('#hk-pane-calendar .hk-acc'), 6000);
      const acc = await p.evaluate(() => { const c = document.querySelector('#hk-pane-calendar .hk-acc'); return c && { card: c.classList.contains('sp-card'), n: c.querySelector('.hk-acc-head .sp-row-n').textContent, tag: (c.querySelector('.hk-acc-head .sp-tag') || {}).textContent, rows: c.querySelectorAll('.hk-cal-row').length, sw: [...c.querySelectorAll('.hk-cal-row .hk-switch')].map(i => i.checked), btns: [...c.querySelectorAll('.sp-card-f .btn')].map(b => b.textContent), img: !!c.querySelector('img'), xss: !!window.__xss }; });
      ok(acc && acc.card && acc.n === 'Familie ' + XSS && !acc.img && !acc.xss, 'Kalender: Konto als Karte, Name als Text', acc);
      ok(acc && acc.tag === 'Passwort gespeichert' && acc.rows >= 2 && acc.sw.every(Boolean), 'Kalender: Etikett „Passwort gespeichert“, je Kalender eine Zeile mit Schalter', acc);
      ok(acc && ['Neu einlesen', 'Passwort ändern', 'Entfernen'].every(x => acc.btns.indexOf(x) >= 0) && acc.btns.indexOf('Auswahl speichern') < 0, 'Kalender: Knöpfe Neu einlesen, Passwort ändern, Entfernen; „Auswahl speichern“ übernimmt der Speicherbalken', acc && acc.btns);
      ok(await bar('calendar') === '', 'Kalender: ohne Änderung kein Speicherbalken');
      // 3681 B-2: sichtbare Beschriftung am Schalter, zugaenglicher Name mit dem Kalendernamen (auch bei 390 px)
      const calLab = () => p.evaluate(() => [...document.querySelectorAll('#hk-pane-calendar .hk-acc .hk-cal-row')].map(r => { const sw = r.querySelector('.hk-switch'), t = r.querySelector('.hk-cal-show-t'), b = t && t.getBoundingClientRect();
        return { t: t && t.textContent, vis: !!b && b.width > 0 && b.right <= innerWidth && b.left >= 0, inLabel: !!(sw && t && sw.closest('label') === t.closest('label')), al: sw && sw.getAttribute('aria-label'), nm: r.querySelector('.hk-in').value }; }));
      let cl = await calLab();
      ok(cl.length >= 2 && cl.every(c => c.t === 'Im Kalender anzeigen' && c.vis && c.inLabel && c.al === 'Im Kalender anzeigen: ' + c.nm), 'Kalender: Schalter mit sichtbarer Beschriftung „Im Kalender anzeigen“, Name nennt den Kalender', cl);
      await p.setViewportSize({ width: 390, height: 900 }); await p.waitForTimeout(400);
      cl = await calLab();
      ok(cl.length >= 2 && cl.every(c => c.t === 'Im Kalender anzeigen' && c.vis), 'Kalender: Beschriftung auch bei 390 px sichtbar und im Bild', cl);
      await p.setViewportSize({ width: 1440, height: 1000 }); await p.waitForTimeout(300);
      calls.length = 0;
      await p.locator('#hk-pane-calendar .hk-cal-row .hk-switch').nth(1).click();
      await p.locator('#hk-pane-calendar .hk-cal-row .hk-in').first().fill('Zuhause');
      ok((await calLab())[0].al === 'Im Kalender anzeigen: Zuhause', 'Kalender: neuer Name geht in den zugänglichen Namen des Schalters ein', (await calLab())[0]);
      ok(/Ungespeicherte Änderung/.test(await bar('calendar')) && /Kalender „Familie/.test(await bar('calendar')) && sent('PATCH', /calendars/).length === 0, 'Kalender: Schalter und Name sammeln sich im Speicherbalken, noch keine Anfrage', await bar('calendar'));
      // Schliessen mit Ungespeichertem fragt
      await p.keyboard.press('Escape');
      ok(await until(() => p.$('.hk-ask'), 3000) && /verwerfen/i.test(await text('.hk-ask-t')), 'Kalender: Schließen mit Ungespeichertem fragt zuerst');
      await p.click('.hk-ask button:has-text("Weiter bearbeiten")'); await p.waitForTimeout(300);
      await p.click('#hk-pane-calendar .sp-savebar button:has-text("Speichern")');
      ok(await until(() => sent('PATCH', /\/api\/settings\/calendars\/\d+$/).length === 1, 6000), 'Kalender: „Speichern“ schickt einen PATCH für das Konto');
      const pb = (sent('PATCH', /calendars/)[0] || {}).body || {};
      ok(pb.calendars && pb.calendars.length >= 2 && pb.calendars[0].name === 'Zuhause' && pb.calendars[1].show === false && Object.keys(pb).join() === 'calendars', 'Kalender: PATCH enthält nur die Auswahl (Name, Anzeigen)', pb);
      ok(await until(async () => await bar('calendar') === '', 6000), 'Kalender: danach kein Speicherbalken mehr');
      const sv = (await api('GET', '/api/settings/calendars')).d.accounts[0];
      ok(sv && sv.calendars[0].name === 'Zuhause' && sv.calendars[1].show === false, 'Kalender: Auswahl ist gespeichert', sv && sv.calendars);
      // Verwerfen
      await p.locator('#hk-pane-calendar .hk-cal-row .hk-in').first().fill('Anders');
      await p.click('#hk-pane-calendar .sp-savebar button:has-text("Verwerfen")'); await p.waitForTimeout(300);
      ok(await p.locator('#hk-pane-calendar .hk-cal-row .hk-in').first().inputValue() === 'Zuhause' && await bar('calendar') === '', 'Kalender: „Verwerfen“ stellt den gespeicherten Stand her');
      calls.length = 0; await p.click('#hk-pane-calendar .hk-acc .btn:has-text("Neu einlesen")');
      ok(await until(() => sent('POST', '/api/settings/calendars/test').length === 1) && await until(async () => /Kalender eingelesen/.test(await text('#hk-pane-calendar .hk-acc .hk-status'))), 'Kalender: „Neu einlesen“ fragt den Server und meldet das Ergebnis', await text('#hk-pane-calendar .hk-acc .hk-status'));
      await p.click('#hk-pane-calendar .hk-acc .btn:has-text("Passwort ändern")'); await p.click('#hk-pane-calendar .hk-acc .btn:has-text("Passwort ändern")');
      ok(await p.locator('#hk-pane-calendar .hk-cal-pw').count() === 1 && await p.isVisible('#hk-pane-calendar .hk-cal-pw input[type=password]'), 'Kalender: „Passwort ändern“ öffnet das Feld (einmal)');
      let dmsg = null; p.once('dialog', async d => { dmsg = d.message(); await d.dismiss(); });
      await p.click('#hk-pane-calendar .hk-acc .btn-danger'); await p.waitForTimeout(400);
      ok(dmsg && sent('DELETE', /calendars/).length === 0, 'Kalender: „Entfernen“ fragt nach; Abbrechen löscht nichts', dmsg);
      await p.click('#hk-pane-calendar .hk-cal-acts .btn-primary');
      ok(await p.isVisible('#hk-pane-calendar .hk-cal-form') && await p.isHidden('#hk-pane-calendar .hk-cal-acts'), 'Kalender: „+ Kalender verbinden“ öffnet das Formular');
      ok((await noInline('calendar')).length === 0, 'Kalender: keine Inline-Styles', await noInline('calendar'));
    } else console.log('--   Kalender: keine Radicale-Attrappe in diesem Lauf - uebersprungen');

  });
  // ============================================================================================ Lesezeichen
  await area('Lesezeichen', async () => {
    for (const x of [['Router', 'https://router.example', 'Netz'], [XSS, 'https://fotos.example', 'Medien']])
      await api('POST', '/api/bookmarks', { name: x[0], url: x[1], category: x[2], icon: '' });
    await open('bookmarks'); await until(() => p.$('#hk-pane-bookmarks .hk-bm-row'), 6000);
    const bm = await p.evaluate(() => [...document.querySelectorAll('#hk-pane-bookmarks .sp-card.hk-bm-list > .hk-bm-row')].map(r => ({ n: r.querySelector('.sp-row-n').textContent, d: r.querySelector('.sp-row-d').textContent, btns: r.querySelectorAll('.sp-row-c .btn, .sp-row-c button').length })));
    ok(bm.length === 2 && bm.some(x => x.n === 'Router' && /Netz · https:\/\/router\.example/.test(x.d)) && bm.every(x => x.btns >= 2), 'Lesezeichen: Liste als Karte, je Eintrag eine Zeile (Name, Kategorie · Adresse, Bearbeiten/Löschen)', bm);
    ok(await p.evaluate(() => !document.querySelector('#hk-pane-bookmarks .hk-bm-row .sp-row-n img') && !window.__xss) && bm.some(x => x.n === XSS), 'Lesezeichen: Name als Text');
    await p.click('#hk-pane-bookmarks .hk-bm-acts .btn-primary');
    ok(await p.isVisible('#hk-pane-bookmarks .hk-bm-formbox .hk-cal-form'), 'Lesezeichen: „+ Lesezeichen“ öffnet das Formular');
    const fm = p.locator('#hk-pane-bookmarks .hk-bm-formbox .hk-cal-form');
    await fm.locator('input[type=url]').fill('https://wiki.example'); await fm.locator('input[type=text]').first().fill('Wiki');
    calls.length = 0; await fm.locator('.btn-primary').click();
    ok(await until(() => sent('POST', '/api/bookmarks').length === 1) && await until(() => p.evaluate(() => [...document.querySelectorAll('#hk-pane-bookmarks .hk-bm-row .sp-row-n')].some(x => x.textContent === 'Wiki'))), 'Lesezeichen: Anlegen schickt POST und zeigt den Eintrag', sent('POST', '/api/bookmarks'));
    let bmsg = null; p.once('dialog', async d => { bmsg = d.message(); await d.dismiss(); });
    await p.locator('#hk-pane-bookmarks .hk-bm-row').first().locator('.btn-danger, button[aria-label*="öschen"]').first().click(); await p.waitForTimeout(400);
    ok(sent('DELETE', /bookmarks/).length === 0, 'Lesezeichen: Löschen fragt nach; Abbrechen löscht nichts', bmsg);
    ok((await noInline('bookmarks')).length === 0, 'Lesezeichen: keine Inline-Styles', await noInline('bookmarks'));

  });
  // ============================================================================================ Kontakte
  await area('Kontakte', async () => {
    await api('POST', '/api/contacts', { own_name: 'Anna Beispiel', addrs: [{ kind: 'e164', value: '+49 170 1234567', type: 'mobile' }] });
    await api('PUT', '/api/contacts/settings', { cc: '49' });
    await open('contacts'); await until(() => p.$('#hk-pane-contacts .kb-cc-in'), 6000);
    const cc = await p.evaluate(() => { const g = document.querySelector('#hk-pane-contacts .kb-cc'); return g && { grp: g.classList.contains('sp-group'), h: g.querySelector('h4').textContent, row: !!g.querySelector('.sp-card .sp-row .kb-cc-in'), save: !!document.querySelector('.kb-cc-save'), list: !!document.querySelector('#hk-pane-contacts ul.kb-list.sp-card') }; });
    ok(cc && cc.grp && cc.h === 'Landesvorwahl' && cc.row && !cc.save && cc.list, 'Kontakte: Liste als Karte, Landesvorwahl als Gruppe mit Zeile (ohne eigenen Speichern-Knopf)', cc);
    ok(await p.inputValue('#hk-pane-contacts .kb-cc-in') === '49' && await bar('contacts') === '', 'Kontakte: gespeicherte Vorwahl steht da, kein Speicherbalken');
    calls.length = 0; await p.fill('#hk-pane-contacts .kb-cc-in', '43');
    ok(/Landesvorwahl/.test(await bar('contacts')) && sent('PUT', '/api/contacts/settings').length === 0, 'Kontakte: Änderung erscheint im Speicherbalken, noch keine Anfrage', await bar('contacts'));
    await p.click('#hk-pane-contacts .sp-savebar button:has-text("Speichern")');
    ok(await until(() => sent('PUT', '/api/contacts/settings').some(c => c.body.cc === '43')) && await until(async () => /Gespeichert: \+43/.test(await text('#hk-pane-contacts .kb-cc .hk-status'))), 'Kontakte: „Speichern“ schickt PUT {cc:"43"} und meldet „Gespeichert: +43“');
    ok((await api('GET', '/api/contacts/settings')).d.cc === '43' && await bar('contacts') === '', 'Kontakte: Vorwahl gespeichert, Balken weg');
    await p.fill('#hk-pane-contacts .kb-cc-in', '41'); calls.length = 0; await p.press('#hk-pane-contacts .kb-cc-in', 'Enter');
    ok(await until(() => sent('PUT', '/api/contacts/settings').some(c => c.body.cc === '41')) && await until(async () => /Gespeichert: \+41/.test(await text('#hk-pane-contacts .kb-cc .hk-status'))), 'Kontakte: Enter im Feld speichert wie bisher');   // Antwort abwarten: sie setzt das Feld neu
    await p.fill('#hk-pane-contacts .kb-cc-in', '33'); await p.keyboard.press('Escape');
    ok(await until(() => p.$('.hk-ask'), 3000), 'Kontakte: Schließen mit ungespeicherter Vorwahl fragt zuerst');
    await p.click('.hk-ask .btn-destr'); await p.waitForTimeout(600);
    ok((await api('GET', '/api/contacts/settings')).d.cc === '41', 'Kontakte: Verwerfen speichert nichts');
    await open('contacts'); await until(() => p.$('#hk-pane-contacts .kb-item'), 6000);
    await p.click('#hk-pane-contacts .kb-item'); await until(() => p.$('#hk-pane-contacts .kb-lines'), 4000);
    ok(await p.evaluate(() => !!document.querySelector('#hk-pane-contacts ul.kb-lines.sp-card')), 'Kontakte: Detail mit Karte der Rufnummern/Adressen');
    ok((await noInline('contacts')).length === 0, 'Kontakte: keine Inline-Styles', await noInline('contacts'));

  });
  // ============================================================================================ Hilfe
  await area('Hilfe', async () => {
    await open('help'); await until(() => p.$('#hk-pane-help .hk-diag'), 6000);
    const fs = await until(() => p.evaluate(() => { const r = document.querySelector('#hk-pane-help .hk-fs-row'); return r && { n: r.querySelector('.sp-row-n').textContent, d: (r.querySelector('.sp-row-d') || {}).textContent, b: !!r.querySelector('.hk-fs-open') }; }), 5000);
    ok(fs && fs.n === 'Erste Schritte' && /Häkchen für den Anfang|von \d+ erledigt/.test(fs.d) && fs.b, 'Hilfe: „Erste Schritte“ als Zeile mit Titel, Beschreibung und Knopf', fs);
    const hp = await p.evaluate(() => { const d = document.querySelector('#hk-pane-help .hk-diag'); return d && { grp: d.classList.contains('sp-group'), h: (d.querySelector('h4') || {}).textContent, card: !!d.querySelector('.sp-card textarea.hk-diag-note'), btn: (d.querySelector('.sp-card-f .btn-primary') || {}).textContent, hint: (d.querySelector('.hk-hint') || {}).textContent }; });
    ok(hp && hp.grp && hp.h === 'Diagnose senden' && hp.card && hp.btn === 'Diagnose senden' && /keine Inhalte/.test(hp.hint), 'Hilfe: „Diagnose senden“ als Gruppe mit Karte (Notiz, Knopf in der Fußzeile)', hp);
    calls.length = 0; await p.fill('#hk-pane-help .hk-diag-note', 'Testnotiz'); await p.click('#hk-pane-help .hk-diag .btn-primary');
    ok(await until(() => sent('POST', '/api/client/diag').length === 1, 6000) && await until(() => p.$('#hk-pane-help .hk-diag-id'), 6000), 'Hilfe: Senden schickt POST /api/client/diag und zeigt die Kennung');
    ok((await noInline('help')).length === 0, 'Hilfe: keine Inline-Styles', await noInline('help'));

  });
  // ============================================================================================ offene Punkte aus Scheibe 2
  await area('offene Punkte aus Scheibe 2', async () => {
    // Suche: "QR" (Satz der Zeile "Neue App anmelden") und "Zugriff von aussen" (Abschnitt der Sammelseite Verbundene Dienste)
    await open('account');
    for (const [q, want] of [['QR', /Neue App anmelden/], ['Zugriff von außen', /Zugriff von außen/], ['API-Tokens', /API-Tokens/], ['Assistentin', /^Assistent$/], ['Saga', /^Assistent$/]]) {
      await p.focus('#hk-tab-account'); await p.keyboard.press('/'); await p.keyboard.type(q); await p.waitForTimeout(400);
      const hits = await p.evaluate(() => [...document.querySelectorAll('#sp-hits .sp-hit-t')].map(x => x.textContent));
      ok(hits.some(h => want.test(h)), 'Suche: „' + q + '“ findet ' + want.source, hits);
      await p.keyboard.press('Escape'); await p.waitForTimeout(200);
    }
    // Mein Backup: Ausstehendes (Uhrzeit entprellt) geht beim Verlassen der Seite (pagehide) sofort raus
    const NOW = Math.floor(Date.now() / 1000);
    const BK = { allowed: true, age_ok: true, limits: { max_mb: 2048, min_h: 1, max_schedule: 'daily' }, flow: { state: '', login: null, message: '' }, pending_key: null, keep: 7, time: '03:00', weekday: 0,
      cats: { pages: true, templates: true, archive: true, trash: false, versions: true, files: true, comments: true, comments_others: false, tasks: true, bookmarks: true, settings: true },
      exclude: [], pages: [], running: false, runs: [], target: { kind: 'nextcloud', address: 'cloud.example.org', user: 'eaw', folder: 'Backup', flow: true, allowed: true },
      keys: [{ short: 'age1x…q9', fp: 'age1xq9' }], schedule: 'daily', last_ok: NOW - 86400, next: NOW + 3600, ready: true };
    M['GET /api/account/backup'] = BK;
    M['GET /api/account/backup/remote'] = { items: [] };
    M['PUT /api/account/backup/settings'] = {};
    await open('backup');
    if (await until(() => p.$('#hk-pane-backup .ub-plan input[type=time]'), 5000)) {
      calls.length = 0;
      await p.evaluate(() => { const i = document.querySelector('#hk-pane-backup .ub-plan input[type=time]'); i.value = '07:30'; i.dispatchEvent(new Event('change', { bubbles: true })); window.dispatchEvent(new Event('pagehide')); });
      await p.waitForTimeout(300);
      ok(sent('PUT', '/api/account/backup/settings').some(c => c.body.time === '07:30'), 'Mein Backup: ausstehende Uhrzeit geht beim Verlassen der Seite sofort raus (nicht erst nach 0,6 s)', calls);
    } else ok(false, 'Mein Backup: Zeitplan nicht gefunden (Attrappe passt nicht)', await text('#hk-pane-backup'));
    delete M['GET /api/account/backup']; delete M['GET /api/account/backup/remote']; delete M['PUT /api/account/backup/settings'];
    // es: Schritt "Erledigt" maennlich/neutral ("Hecho"), "Erledigt" sonst bleibt "Hecha" (Aufgabe)
    const es = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'saga', 'i18n', 'es.json'), 'utf8'));
    ok(es['Erledigt##Schritt'] === 'Hecho' && es['Erledigt'] === 'Hecha' && /T\('Erledigt##Schritt'\)/.test(fs.readFileSync(path.join(__dirname, '..', 'static', 'backup.js'), 'utf8')), 'es: Schritt im Backup „Hecho“, sonst unverändert „Hecha“');

  });
  ok(errs.length === 0, 'keine Skriptfehler', errs);
  await b.close();
  if (!E.KEEP) py('--teardown');
  console.log(fails ? `FEHLER: ${fails} von ${n}` : `ALLES GRUEN (${n} Pruefungen)`);
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); try { py('--teardown'); } catch (x) { /* egal */ } process.exit(1); });
