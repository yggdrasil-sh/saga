// Saga 2.5 (Design-Runde, UX-39) - Einstellungen mit Seitennavigation; 3680 (UI-Rework 1/5): Einstellungen als eigene
// Seite ueber der App - oben "Zurueck zu Saga", Titel und Suche (Kuerzel "/"), links die Navigation mit den Gruppen
// Konto (Profil, Darstellung & Sprache, Sicherheit, Mitteilungen) · Saga (Assistent, Gedaechtnis) · Arbeitsbereich ·
// Geraete & Verbindungen (Apps & Geraete, Raumdisplays, Verbundene Dienste = immich/bookorbit/nextcloud, API & Zugriffe =
// api/oauth) · Daten & Hilfe, Bereich bis 740 px, rechts "Auf dieser Seite".
// Geprueft: alle Bereiche erreichbar, aria-current, Fokus auf die Ueberschrift, Pfeiltasten; jeder alte Einstieg
// (HKSettings.open fuer alle Schluessel, ?settings=, #hk-tab-*, #hk-pane-*, Glocke -> Mitteilungen, Benutzermenue ->
// Sprache), Sammelseite mit Sprung zum Abschnitt, Suche (Pfeile, Enter, Esc), Sprungmarken, Kuerzel "/" (nicht in
// Eingabefeldern, App-Kuerzel wirken nicht hinein), Zurueck/Vor/Neuladen im Browser, Bausteine (Karte, Etikett, Zeile,
// Fusszeile, Speicherbalken) mit Farben aus den Tokens, keine Inline-Styles; am Handy Liste -> Bereich mit Zurueck, 44 px.
// W2 (web-saga, Bugs-DB 2502): mit KI=an steht „Assistent“ (saga) in der Gruppe Saga und ist erreichbar; mit KI=aus fehlt
// der Eintrag ganz (kein versteckter 0-px-Eintrag, nicht in der Pfeil-Reihenfolge).
//   SAGA_BASE=… SAGA_USER=… SAGA_PASS=… [KI=an|aus] [SHOTS=<ordner>] node tests/browser_einstellungen_nav.js
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const E = process.env, BASE = E.SAGA_BASE, USER = E.SAGA_USER, PASS = E.SAGA_PASS, SHOTS = E.SHOTS || '';
if (!BASE || !USER || !PASS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS setzen'); process.exit(2); }
// Seiten der Navigation (ohne saga/raumdisplay: haengen von KI bzw. Displays ab)
const PAGES = ['account', 'appearance', 'security', 'push', 'memory', 'pages', 'calendar', 'bookmarks', 'contacts', 'apps', 'services', 'access', 'backup', 'help'];
const MEMBERS = { services: ['immich', 'bookorbit', 'nextcloud'], access: ['api', 'oauth'] };
// alter Schluessel -> [Seite, Abschnitt, auf den gesprungen wird]
const OLD = { account: ['account'], security: ['security'], push: ['push'], notify: ['push'], reach: ['push'], memory: ['memory'],
  pages: ['pages'], calendar: ['calendar'], bookmarks: ['bookmarks'], contacts: ['contacts'], apps: ['apps'], backup: ['backup'], help: ['help'],
  lang: ['appearance'], immich: ['services', 'immich'], bookorbit: ['services', 'bookorbit'], nextcloud: ['services', 'nextcloud'],
  api: ['access', 'api'], oauth: ['access', 'oauth'], appearance: ['appearance'], services: ['services'], access: ['access'] };
const KI = E.KI || '';
(async () => {
  const b = await chromium.launch({ channel: E.PW_CHANNEL || undefined }), res = [], errs = [];
  const ok = (c, m, x) => { res.push([!!c, m]); console.log((c ? 'OK   ' : 'FAIL ') + m + (c || x === undefined ? '' : ' ' + JSON.stringify(x))); };
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, locale: 'de-DE' });
  const p = await ctx.newPage(); p.on('pageerror', e => errs.push(String(e)));
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  const state = () => p.evaluate(() => {
    const d = document.querySelector('.hk-dialog-set'); if (!d) return null;
    const cur = [...d.querySelectorAll('.hk-setnav [aria-current="page"]')].map(x => x.dataset.k);
    const vis = [...d.querySelectorAll('.hk-set')].filter(s => !s.closest('[hidden]')).map(s => (s.id || '').replace('hk-pane-', ''));
    const a = document.activeElement;
    return { cur, vis, focus: a ? a.id : null, list: d.classList.contains('nav-list'), url: location.search };
  });
  const until = async (fn, ms) => { const t = Date.now() + (ms || 4000); for (;;) { const v = await fn(); if (v || Date.now() > t) return v; await p.waitForTimeout(100); } };
  const closed = () => until(async () => !(await p.$('.hk-dialog-set')), 3000);
  // Ueberschrift ganz im sichtbaren Teil des Scroll-Containers
  const inView = id => p.evaluate(id => {
    const h = document.getElementById(id), bd = document.querySelector('.hk-set-main > .hk-dlg-body'); if (!h || !bd) return null;
    const r = h.getBoundingClientRect(), br = bd.getBoundingClientRect(); return r.top >= br.top - 2 && r.bottom <= br.bottom + 2;
  }, id);
  const shot = async name => { if (SHOTS) { await p.waitForTimeout(400); await p.screenshot({ path: SHOTS + '/' + name + '.png' }); } };

  // --- Breit: Aufbau ----------------------------------------------------------------------------------------------------
  await p.goto(BASE + '/dashboard'); await p.waitForTimeout(1200);
  const len0 = await p.evaluate(() => history.length);
  await p.click('#hk-user'); await p.click('.menu-item:has-text("Einstellungen")'); await p.waitForTimeout(900);
  const nav = await p.evaluate(() => {
    const n = document.querySelector('.hk-dialog-set nav.hk-setnav');
    return n && { label: n.getAttribute('aria-label'), groups: [...n.querySelectorAll('.hk-setnav-h')].map(h => h.textContent),
      keys: [...n.querySelectorAll('.hk-setnav-i')].map(x => x.dataset.k), labels: [...n.querySelectorAll('.hk-setnav-i')].map(x => x.textContent),
      tabs: !!document.querySelector('.hk-dialog-set .hk-tabs, .hk-dialog-set [role="tab"]') };
  });
  ok(nav && nav.label, 'Navigation als <nav> mit Namen', nav);
  ok(nav && ['Konto', 'Saga', 'Arbeitsbereich', 'Geräte & Verbindungen', 'Daten & Hilfe'].every((g, i) => nav.groups[i] === g), '3680: Gruppen Konto · Saga · Arbeitsbereich · Geräte & Verbindungen · Daten & Hilfe', nav && nav.groups);
  ok(nav && PAGES.every(k => nav.keys.indexOf(k) >= 0) && nav.keys[nav.keys.length - 1] === 'help', 'alle Seiten, Hilfe zuletzt', nav && nav.keys);
  ok(nav && ['immich', 'bookorbit', 'nextcloud', 'api', 'oauth'].every(k => nav.keys.indexOf(k) < 0), '3680: Dienste und API/OAuth ohne eigene Einträge (Sammelseiten)', nav && nav.keys);
  ok(nav && ['Profil', 'Darstellung & Sprache', 'Sicherheit', 'Mitteilungen'].every((l, i) => nav.labels[i] === l), '3680: Konto: Profil, Darstellung & Sprache, Sicherheit, Mitteilungen', nav && nav.labels);
  ok(nav && nav.labels.indexOf('Verbundene Dienste') >= 0 && nav.labels.indexOf('API & Zugriffe') >= 0, '3680: Einträge Verbundene Dienste, API & Zugriffe', nav && nav.labels);
  ok(nav && !nav.tabs, 'keine Reiterleiste');
  const zero = await p.evaluate(() => [...document.querySelectorAll('.hk-dialog-set .hk-setnav-i')].filter(x => !x.getClientRects().length || x.getBoundingClientRect().height < 1).map(x => x.dataset.k));
  ok(!zero.length, '2502: kein Eintrag der Navigation mit 0 px (versteckt)', zero);
  const frame = await p.evaluate(() => {
    const d = document.querySelector('.hk-dialog-set'), r = d.getBoundingClientRect(), top = d.querySelector('.es-top');
    const sec = document.getElementById('hk-pane-account').getBoundingClientRect(), toc = document.querySelector('.es-toc');
    const tr = toc && !toc.hidden ? toc.getBoundingClientRect() : null;
    return { full: Math.abs(r.width - innerWidth) < 2 && Math.abs(r.height - innerHeight) < 2, home: (top.querySelector('.es-home') || {}).textContent,
      title: (top.querySelector('h2') || {}).textContent, search: !!top.querySelector('input#es-q[role="combobox"]'), w: Math.round(sec.width),
      toc: tr && tr.left >= sec.right, tocH: toc && (toc.querySelector('.es-toc-h') || {}).textContent,
      role: document.querySelector('.hk-modal.es-modal').getAttribute('role'), url: location.search };
  });
  ok(frame.full && frame.role === 'dialog', '3680: ganze Seite über der App (Fenstergröße)', frame);
  ok(frame.home === 'Zurück zu Saga' && frame.title === 'Einstellungen' && frame.search, '3680: obere Leiste mit „Zurück zu Saga“, Titel und Suchfeld', frame);
  ok(frame.w <= 741 && frame.w > 500, '3680: Bereich höchstens 740 px breit', frame);
  ok(frame.url === '?settings=account', '3680: Adresse ?settings=account', frame.url);
  if (KI) {
    const has = nav && nav.keys.indexOf('saga') >= 0;
    ok(KI === 'an' ? has && nav.keys.indexOf('memory') === nav.keys.indexOf('saga') + 1 : !has && !(await p.$('#hk-tab-saga')),
      KI === 'an' ? 'KI an: „Assistent“ in der Gruppe Saga vor Gedächtnis' : 'KI aus: kein Eintrag „Assistent“ (auch nicht versteckt)', nav && nav.keys);
    if (KI === 'an') {
      await p.click('#hk-tab-saga'); await p.waitForTimeout(150);
      const ss = await state();
      ok(ss.cur.join() === 'saga' && ss.vis.join() === 'saga' && ss.focus === 'hk-pane-h-saga', 'KI an: Bereich Assistent erreichbar', ss);
      await p.click('#hk-tab-account'); await p.waitForTimeout(150);
    } else {
      await p.focus('#hk-tab-push'); await p.keyboard.press('ArrowDown');
      ok(await p.evaluate(() => document.activeElement.id) === 'hk-tab-memory', 'KI aus: Pfeil runter springt von Mitteilungen direkt zu Gedächtnis');
    }
  }
  let s = await state();
  ok(s && s.cur.join() === 'account' && s.vis.join() === 'account', 'Start: Profil', s);
  if (SHOTS) { await p.evaluate(() => HK.theme.set('dark')); await p.mouse.move(700, 880); }
  await p.waitForTimeout(800); await shot('3680-dunkel');
  // jede Seite anklicken: aria-current, sichtbar (Sammelseiten: alle ihre Abschnitte), Fokus auf der Ueberschrift
  for (const k of PAGES) {
    await p.click('#hk-tab-' + k); await p.waitForTimeout(120);
    s = await state();
    const want = MEMBERS[k] ? MEMBERS[k].join() : k;
    const visible = await p.evaluate(k => { const h = document.getElementById('hk-pane-h-' + k); return !!h && h.getClientRects().length > 0 && h.textContent.length > 0; }, k);
    ok(s.cur.join() === k && s.vis.join() === want && s.focus === 'hk-pane-h-' + k && visible && s.url === '?settings=' + k, 'Seite ' + k + ': aria-current, sichtbar, Fokus auf der Überschrift, Adresse', s);
  }
  ok(await p.evaluate(() => history.length) === len0 + 1, '3680: Bereichswechsel legen keine weiteren Verlaufseinträge an');
  // Inhalte richtig zugeordnet
  await p.waitForTimeout(800);
  const where = await p.evaluate(() => {
    const t = id => (document.getElementById(id) || {}).textContent || '';
    return { accPw: /Passwort ändern/.test(t('hk-pane-account')), secPw: /Passwort ändern/.test(t('hk-pane-security')),
      notifyIn: (document.getElementById('hk-notify-set') || {}).closest ? document.getElementById('hk-notify-set').closest('.hk-set').id : null,
      lang: !!document.querySelector('#hk-pane-appearance #hk-lang'), theme: !!document.querySelector('#hk-pane-appearance #hk-theme'),
      accLang: !!document.querySelector('#hk-pane-account #hk-lang, #hk-pane-account #hk-theme') };
  });
  ok(where.secPw && !where.accPw, 'Passwort ändern steht unter Sicherheit, nicht unter Profil', where);
  ok(where.notifyIn === 'hk-pane-push', 'Benachrichtigungen je Art unter Mitteilungen', where);
  ok(where.lang && where.theme && !where.accLang, '3680: Sprache und Hell/Dunkel unter Darstellung & Sprache, nicht mehr unter Profil', where);
  // Tastatur: Pfeile in der Navigation
  await p.focus('#hk-tab-account'); await p.keyboard.press('ArrowDown');
  ok(await p.evaluate(() => document.activeElement.id) === 'hk-tab-appearance', 'Pfeil runter: nächster Eintrag');
  await p.keyboard.press('End'); ok(await p.evaluate(() => document.activeElement.id) === 'hk-tab-help', 'Ende: letzter Eintrag');
  await p.keyboard.press('Enter'); await p.waitForTimeout(150);
  s = await state(); ok(s.cur.join() === 'help' && s.focus === 'hk-pane-h-help', 'Enter wählt, Fokus auf Überschrift', s);
  // App-Kuerzel wirken nicht in die Einstellungen hinein (N = neue Seite auf "Heute")
  await p.keyboard.press('n'); await p.waitForTimeout(500);
  ok(/\/dashboard/.test(p.url()) && await p.$('.hk-dialog-set'), '3680: Kürzel der App (N) wirken nicht unter den Einstellungen', p.url());
  await p.keyboard.press('Escape');
  ok(await closed(), 'Esc schließt');
  ok(!/settings=/.test(p.url()) && await p.evaluate(() => history.length) <= len0 + 1, '3680: nach dem Schließen Adresse ohne ?settings=', p.url());

  // --- Alte Einstiege: HKSettings.open fuer alle Schluessel -------------------------------------------------------------
  for (const [k, [pg, mem]] of Object.entries(OLD)) {
    await p.evaluate(k => window.HKSettings.open(k), k); await p.waitForTimeout(k === 'lang' ? 900 : 350);
    s = await state();
    const want = MEMBERS[pg] ? MEMBERS[pg].join() : pg;
    let jumpOk = true;
    if (mem) { await p.waitForTimeout(400); jumpOk = await inView('hk-pane-h-' + mem) && s.focus === 'hk-pane-h-' + mem; }
    const f = k === 'lang' ? s.focus === 'hk-lang' : mem || k === 'notify' || k === 'reach' ? true : s.focus === 'hk-pane-h-' + pg;
    ok(s && s.cur.join() === pg && s.vis.join() === want && jumpOk && f && s.url === '?settings=' + k,
      "HKSettings.open('" + k + "') -> " + pg + (mem ? ' (Sprung zu ' + mem + ')' : ''), s);
    await p.keyboard.press('Escape'); await closed();
  }
  ok(!(await p.$('.hk-dialog-set')), 'nach Esc wieder zu');
  // ?settings=<k>
  for (const [k, pg, mem] of [['backup', 'backup'], ['api', 'access', 'api'], ['nextcloud', 'services', 'nextcloud'], ['lang', 'appearance']]) {
    await p.goto(BASE + (k === 'api' ? '/notes' : '/') + '?settings=' + k); await p.waitForTimeout(2000);
    s = await state();
    const j = mem ? await inView('hk-pane-h-' + mem) : true;
    ok(s && s.cur.join() === pg && j && s.url === '?settings=' + k, '?settings=' + k + ' öffnet ' + pg + (mem ? ' und springt zu ' + mem : ''), s);
    await p.keyboard.press('Escape'); await closed();
    ok(!/settings=/.test(p.url()), '?settings=' + k + ': nach dem Schließen ist der Parameter weg', p.url());
  }
  // #hk-tab-<k> und #hk-pane-<k>
  await p.goto(BASE + '/notes?settings=api'); await p.waitForTimeout(2000);
  await p.click('#hk-tab-help'); await p.waitForTimeout(200);
  ok(await p.locator('#hk-pane-help').isVisible(), '#hk-tab-help / #hk-pane-help wie bisher');
  await p.click('#hk-tab-services'); await p.waitForTimeout(300);
  if (SHOTS) { await p.evaluate(() => HK.theme.set('dark')); await p.mouse.move(700, 880); await p.waitForTimeout(600); await shot('3680-dienste-dunkel'); }
  for (const m of MEMBERS.services) ok(await p.locator('#hk-pane-' + m).isVisible(), '#hk-pane-' + m + ' sichtbar auf Verbundene Dienste');
  // Sprungmarken: Sammelseite -> Abschnitte, #hk-tab-<abschnitt> springt
  const toc = await p.evaluate(() => { const t = document.querySelector('.es-toc'); return t && { hidden: t.hidden, ids: [...t.querySelectorAll('a')].map(a => a.id), txt: [...t.querySelectorAll('a')].map(a => a.textContent), label: t.getAttribute('aria-label') }; });
  ok(toc && !toc.hidden && toc.ids.slice(0, 3).join() === 'hk-tab-immich,hk-tab-bookorbit,hk-tab-nextcloud' && toc.txt.join() === 'Immich,BookOrbit,Nextcloud,Zugriff von außen' && toc.label === 'Auf dieser Seite', '3680: „Auf dieser Seite“ der Sammelseite: Immich, BookOrbit, Nextcloud, Zugriff von außen', toc);
  await p.click('#hk-tab-nextcloud'); await p.waitForTimeout(500);
  const tj = await p.evaluate(() => ({ cur: (document.querySelector('.es-toc [aria-current]') || {}).id, f: document.activeElement && document.activeElement.id }));
  ok(await inView('hk-pane-h-nextcloud') && tj.cur === 'hk-tab-nextcloud', '3680: #hk-tab-nextcloud springt zum Abschnitt, Marke aktiv', tj);
  // Bausteine auf "Verbundene Dienste": Karte mit Symbol, Name und Etikett (Wort + Farbe)
  const svc = await p.evaluate(() => ['immich', 'bookorbit', 'nextcloud'].map(k => {
    const s = document.getElementById('hk-pane-' + k), t = s && s.querySelector('.es-card-h .es-tag');
    return { k, card: !!s && s.classList.contains('es-card'), ic: !!(s && s.querySelector('.es-card-h .es-svc-ic svg')), tag: t && t.textContent, cls: t && t.className };
  }));
  ok(svc.every(x => x.card && x.ic && x.tag && /es-tag-(ok|warn|off|bad)/.test(x.cls)), '3680: Dienste als Karte mit Symbol und Etikett', svc);
  ok(svc.filter(x => x.k !== 'nextcloud').every(x => x.tag === 'Nicht verbunden' && /es-tag-off/.test(x.cls)), '3680: ohne Verbindung Etikett „Nicht verbunden“ (grau)', svc);
  // Einzelseite: Sprungmarken aus den Zwischenueberschriften; ohne Abschnitte ausgeblendet
  await p.click('#hk-tab-account'); await p.waitForTimeout(800);
  const tocA = await p.evaluate(() => { const t = document.querySelector('.es-toc'); return { hidden: t.hidden, txt: [...t.querySelectorAll('a')].map(a => a.textContent) }; });
  ok(!tocA.hidden && tocA.txt.indexOf('Profilbild') >= 0 && tocA.txt.indexOf('Name & Kontakt') >= 0, '3680/3681: Profil: Sprungmarken Profilbild, Name & Kontakt', tocA);
  await p.click('#hk-tab-pages'); await p.waitForTimeout(600);
  ok(await p.evaluate(() => document.querySelector('.es-toc').hidden), '3680: Seite ohne Abschnitte: „Auf dieser Seite“ ausgeblendet');
  await p.keyboard.press('Escape'); await closed();

  // --- Zurueck/Vor/Neuladen im Browser --------------------------------------------------------------------------------
  await p.goto(BASE + '/dashboard'); await p.waitForTimeout(1200);
  await p.evaluate(() => window.HKSettings.open('calendar')); await p.waitForTimeout(400);
  await p.reload(); await p.waitForTimeout(2200);
  s = await state(); ok(s && s.cur.join() === 'calendar', '3680: Neuladen öffnet denselben Bereich', s);
  await p.goBack(); await p.waitForTimeout(500);
  ok(!(await p.$('.hk-dialog-set')) && /\/dashboard$/.test(p.url()), '3680: Zurück im Browser schließt die Einstellungen', p.url());
  await p.goForward(); await p.waitForTimeout(600);
  s = await state(); ok(s && s.cur.join() === 'calendar', '3680: Vor im Browser öffnet sie wieder', s);
  await p.click('.es-home'); await closed();
  ok(!(await p.$('.hk-dialog-set')) && /\/dashboard$/.test(p.url()), '3680: „Zurück zu Saga“ schließt', p.url());
  // Pruefer: der Eintrag vor der Seite traegt nach dem Neuladen keinen alten Stand - ein spaeteres Zurueck oeffnet sie nicht
  await p.evaluate(() => { location.hash = 'nach-neuladen'; }); await p.waitForTimeout(300);
  await p.goBack(); await p.waitForTimeout(900);
  const reopened = await p.$('.hk-dialog-set');
  ok(!reopened, '3680: nach Neuladen und Schließen öffnet ein späteres Zurück die Einstellungen nicht wieder', await p.evaluate(() => JSON.stringify(history.state)));
  if (reopened) { await p.keyboard.press('Escape'); await closed(); }

  // --- Glocke -> Zahnrad: Mitteilungen mit den Schaltern ------------------------------------------------------------------
  if (await p.$('#hk-bell')) {
    await p.click('#hk-bell'); await p.waitForTimeout(500);
    const gear = await p.$('.lv-gear');
    if (gear) {
      await gear.click(); await p.waitForTimeout(1500);
      s = await state();
      const f = await p.evaluate(() => { const n = document.getElementById('hk-notify-set'), a = document.activeElement; return !!n && n.contains(a) && n.getClientRects().length > 0; });
      ok(s && s.vis.join() === 'push' && f, 'Glocke -> Zahnrad: Mitteilungen, Schalter fokussiert', s);
      await p.keyboard.press('Escape'); await closed();
    } else ok(false, 'Zahnrad in der Glocke nicht gefunden');
  }
  // Benutzermenue -> Sprache -> "Mehr zur Sprache …"
  await p.click('#hk-user'); await p.click('.menu-item:has-text("Sprache")'); await p.waitForTimeout(800);
  await p.click('.menu-item:has-text("Mehr zur Sprache")'); await p.waitForTimeout(1200);
  s = await state();
  ok(s && s.cur.join() === 'appearance' && s.focus === 'hk-lang', 'Benutzermenü -> Sprache -> „Mehr zur Sprache …“: Darstellung & Sprache, Auswahl fokussiert', s);

  // --- Suche und Kuerzel "/" --------------------------------------------------------------------------------------------
  await p.focus('#hk-tab-account'); await p.keyboard.press('/'); await p.waitForTimeout(100);
  ok(await p.evaluate(() => document.activeElement && document.activeElement.id) === 'es-q', '3680: „/“ springt ins Suchfeld');
  await p.keyboard.type('immich'); await p.waitForTimeout(150);
  let hits = await p.evaluate(() => ({ exp: document.getElementById('es-q').getAttribute('aria-expanded'), list: [...document.querySelectorAll('#es-hits [role=option]')].map(o => [o.querySelector('.es-hit-t') && o.querySelector('.es-hit-t').textContent, o.getAttribute('aria-selected')]), ad: document.getElementById('es-q').getAttribute('aria-activedescendant') }));
  ok(hits.exp === 'true' && hits.list.length && hits.list[0][0] === 'Immich' && hits.list[0][1] === 'true' && hits.ad === 'es-hit-0', '3680: Suche „immich“: Treffer Immich zuerst, markiert', hits);
  await p.keyboard.press('Enter'); await p.waitForTimeout(700);
  s = await state();
  ok(s.cur.join() === 'services' && await inView('hk-pane-h-immich') && s.focus === 'hk-pane-h-immich', '3680: Enter öffnet Verbundene Dienste bei Immich', s);
  await p.keyboard.press('/'); await p.keyboard.press('Control+a'); await p.keyboard.type('sprache'); await p.waitForTimeout(150);
  hits = await p.evaluate(() => [...document.querySelectorAll('#es-hits .es-hit')].map(o => [o.querySelector('.es-hit-t').textContent, o.querySelector('.es-hit-c').textContent, o.getAttribute('aria-selected')]));
  ok(hits.length >= 2 && hits.some(h => h[0] === 'Darstellung & Sprache') && hits.some(h => h[0] === 'Sprache' && /Darstellung & Sprache/.test(h[1])), '3680: Suche „sprache“: Bereich und Einstellung mit Ort', hits);
  await p.keyboard.press('ArrowDown');
  const sel1 = await p.evaluate(() => [...document.querySelectorAll('#es-hits .es-hit')].findIndex(o => o.getAttribute('aria-selected') === 'true'));
  await p.keyboard.press('ArrowUp');
  const sel0 = await p.evaluate(() => [...document.querySelectorAll('#es-hits .es-hit')].findIndex(o => o.getAttribute('aria-selected') === 'true'));
  ok(sel1 === 1 && sel0 === 0, '3680: Pfeile wählen den Treffer', { sel1, sel0 });
  const iSp = hits.findIndex(h => h[0] === 'Sprache');
  for (let i = 0; i < iSp; i++) await p.keyboard.press('ArrowDown');
  await p.keyboard.press('Enter'); await p.waitForTimeout(600);
  s = await state();
  const fa = await p.evaluate(() => { const a = document.activeElement; return a && a.tagName + ':' + a.textContent; });
  ok(s.cur.join() === 'appearance' && fa === 'H4:Sprache', '3680: Treffer „Sprache“ öffnet Darstellung & Sprache, Fokus auf dem Abschnitt', { s, fa });
  await p.keyboard.press('/'); await p.keyboard.press('Control+a'); await p.keyboard.type('xyzzy'); await p.waitForTimeout(150);
  ok(await p.evaluate(() => (document.querySelector('#es-hits .es-hit-none') || {}).textContent) === 'Nichts gefunden', '3680: ohne Treffer „Nichts gefunden“');
  await p.keyboard.press('Escape');
  const e1 = await p.evaluate(() => ({ open: !!document.querySelector('.hk-dialog-set'), list: document.getElementById('es-hits').hidden, v: document.getElementById('es-q').value }));
  await p.keyboard.press('Escape');
  const e2 = await p.evaluate(() => ({ open: !!document.querySelector('.hk-dialog-set'), v: document.getElementById('es-q').value }));
  ok(e1.open && e1.list && e1.v === 'xyzzy' && e2.open && e2.v === '', '3680: Esc schließt erst die Liste, dann leert es das Feld', { e1, e2 });
  // "/" in einem Eingabefeld bleibt ein Zeichen
  await p.click('#hk-tab-account'); await p.waitForTimeout(400);
  const fld = await p.$('#hk-pane-account input[type=text]');
  if (fld) {
    await fld.click(); await p.keyboard.press('End'); await p.keyboard.type('/');
    const v = await fld.inputValue();
    ok(/\/$/.test(v) && await p.evaluate(() => document.activeElement.id) !== 'es-q', '3680: „/“ im Eingabefeld bleibt ein Zeichen', v);
    await fld.press('Backspace');
  }
  await p.keyboard.press('Escape'); await closed();
  // ohne Einstellungen: "/" wie bisher (Suche der Seitenleiste), nicht die Einstellungen
  await p.evaluate(() => document.activeElement && document.activeElement.blur()); await p.keyboard.press('/'); await p.waitForTimeout(300);
  ok(!(await p.$('.hk-dialog-set')) && await p.evaluate(() => (document.activeElement || {}).id) !== 'es-q', '3680: außerhalb der Einstellungen bleibt „/“ die Seitensuche');
  await p.keyboard.press('Escape');

  // --- Bausteine: Farben nur aus den Tokens, keine Inline-Styles ------------------------------------------------------------
  await p.evaluate(() => window.HKSettings.open('services')); await p.waitForTimeout(600);
  const kit = await p.evaluate(() => {
    const host = document.querySelector('.hk-set-main > .hk-dlg-body'), d = document.createElement('div'); d.className = 'es-kit';
    d.innerHTML = '<div class="es-card"><div class="es-row"><div class="es-row-l"><div class="es-row-n">N</div><div class="es-row-d">D</div></div><button class="btn">x</button></div>'
      + '<div class="es-row"><div class="es-row-l"><div class="es-row-n">N2</div></div></div><div class="es-card-f"><span class="es-card-fh">H</span><button class="btn">y</button></div></div>'
      + '<span class="es-tag es-tag-ok">a</span><span class="es-tag es-tag-warn">b</span><span class="es-tag es-tag-bad">c</span><span class="es-tag es-tag-off">d</span>'
      + '<div class="es-savebar"><span class="es-savebar-t">U</span><button class="btn">V</button></div>';
    host.appendChild(d);
    const tok = n => { const x = document.createElement('i'); x.style.color = 'var(' + n + ')'; d.appendChild(x); const c = getComputedStyle(x).color; x.remove(); return c; };
    const cs = s => getComputedStyle(d.querySelector(s));
    const r = { card: cs('.es-card').backgroundColor === tok('--card'), border: cs('.es-card').borderTopColor === tok('--border'),
      row: cs('.es-row').display === 'flex' && cs('.es-row + .es-row').borderTopStyle === 'solid', d: cs('.es-row-d').color === tok('--muted'),
      foot: cs('.es-card-f').display === 'flex' && cs('.es-card-f').borderTopStyle === 'solid', ok: cs('.es-tag-ok').color === tok('--ok'),
      warn: cs('.es-tag-warn').color === tok('--warn'), bad: cs('.es-tag-bad').color === tok('--tc-red'), off: cs('.es-tag-off').color === tok('--muted'),
      bar: cs('.es-savebar').position === 'sticky' && cs('.es-savebar').borderTopColor === tok('--accent') };
    d.remove();
    r.inline = [...document.querySelectorAll('.es-top [style], .hk-setnav [style], .es-toc [style], .es-coll [style], .es-card-h [style]')].length;
    return r;
  });
  ok(Object.keys(kit).every(k => k === 'inline' ? kit[k] === 0 : kit[k]), '3680: Bausteine Karte, Zeile, Etikett, Fußzeile, Speicherbalken mit Token-Farben, keine Inline-Styles', kit);
  // Pruefer: Das Unterseiten-Widget (static/pages.js) hat eigene .sp-row/.sp-it/.sp-t - der Baustein (seit 3681 B-3 Praefix es-)
  // darf sie nicht veraendern
  const spw = await p.evaluate(() => {
    const w = document.createElement('div');
    w.innerHTML = '<ul class="sp-list"><li><a class="sp-it" href="#"><span class="sp-row"><span class="sp-t">T</span></span></a></li></ul>';
    document.body.appendChild(w); const c = getComputedStyle(w.querySelector('.sp-row')), r = { pad: c.paddingLeft, wrap: c.flexWrap }; w.remove(); return r;
  });
  ok(spw.pad === '0px' && spw.wrap === 'nowrap', '3680: Baustein „Zeile“ verändert die Zeilen des Unterseiten-Widgets nicht', spw);
  // Hell: dieselben Seiten
  if (SHOTS) {
    await p.evaluate(() => HK.theme.set('light')); await p.click('#hk-tab-services'); await p.mouse.move(700, 880); await shot('3680-dienste-hell');
    await p.click('#hk-tab-account'); await p.mouse.move(700, 880); await shot('3680-hell');
    await p.evaluate(() => HK.theme.set('dark'));
  }
  await p.keyboard.press('Escape'); await closed();

  // --- Handy ------------------------------------------------------------------------------------------------------------
  await p.setViewportSize({ width: 390, height: 800 }); await p.waitForTimeout(300);
  await p.evaluate(() => window.HKSettings.open()); await p.waitForTimeout(700);
  s = await state(); ok(s && s.list, 'Handy: erst die Liste', s);
  const m1 = await p.evaluate(() => {
    const d = document.querySelector('.hk-dialog-set'), r = d.getBoundingClientRect();
    const items = [...d.querySelectorAll('.hk-setnav-i')].map(x => x.getBoundingClientRect().height);
    const q = document.getElementById('es-q').getBoundingClientRect(), h = d.querySelector('.es-home').getBoundingClientRect();
    return { min: Math.min.apply(null, items), body: d.querySelector('.hk-set-main > .hk-dlg-body').getClientRects().length, w: r.width, vw: innerWidth,
      over: document.documentElement.scrollWidth > innerWidth, q: q.width > 300, home: h.height >= 44 };
  });
  ok(m1.min >= 44 && m1.body === 0 && !m1.over && m1.q && m1.home, 'Handy: Einträge mind. 44 px, Inhalt verborgen, kein Überlauf, Suche ganze Breite', m1);
  ok(await p.evaluate(() => document.activeElement && document.activeElement.id) === 'hk-tab-account', 'Handy: Fokus auf dem ersten Eintrag');
  await shot('3680-schmal-liste');
  await p.click('#hk-tab-calendar'); await p.waitForTimeout(300);
  s = await state();
  const m2 = await p.evaluate(() => { const bk = document.querySelector('.hk-set-back'), n = document.querySelector('.hk-setnav'), h = document.querySelector('.es-home');
    return { back: bk.getClientRects().length ? bk.getBoundingClientRect().height : 0, nav: n.getClientRects().length, home: h.getBoundingClientRect().height, over: document.documentElement.scrollWidth > innerWidth }; });
  ok(!s.list && s.vis.join() === 'calendar' && s.focus === 'hk-pane-h-calendar' && m2.back >= 44 && m2.nav === 0 && m2.home >= 44 && !m2.over, 'Handy: Bereich mit Zurück (44 px), Liste weg, Schließen 44 px', { s, m2 });
  await p.click('.hk-set-back'); await p.waitForTimeout(200);
  s = await state(); ok(s.list && s.focus === 'hk-tab-calendar', 'Handy: Zurück zur Liste, Fokus auf dem Eintrag', s);
  await p.keyboard.press('Escape'); await closed();
  await p.evaluate(() => window.HKSettings.open('immich')); await p.waitForTimeout(800);
  s = await state(); ok(s && !s.list && s.cur.join() === 'services' && s.vis.indexOf('immich') >= 0 && await inView('hk-pane-h-immich'), 'Handy: alter Schlüssel öffnet die Sammelseite direkt beim Abschnitt', s);
  const tocN = await p.evaluate(() => { const t = document.querySelector('.es-toc'); return t && !t.hidden && t.getClientRects().length > 0; });
  ok(tocN, '3680: Handy: Sprungmarken der Sammelseite über dem Inhalt');
  await shot('3680-schmal');
  await p.click('.es-home'); await closed();
  ok(!(await p.$('.hk-dialog-set')), 'Handy: Schließen-Knopf schließt');

  ok(!errs.length, 'keine Skriptfehler ' + errs.join(' | '));
  await b.close();
  const bad = res.filter(r => !r[0]).length; console.log('\n' + (res.length - bad) + '/' + res.length + ' ok'); console.log(bad ? 'FEHLER' : 'ALLES GRUEN'); process.exit(bad ? 1 : 0);
})();
