// Saga 3681 (UI-Rework 2/5, Scheibe 2) - die vier Bereiche Apps & Geraete (A2), Verbundene Dienste (B2), API & Zugriffe (W3) und
// Mein Backup (W4) im neuen Muster. Je Bereich: alles, was er vorher konnte, geht weiter (Anfragen, Rueckfragen, Anzeige nur einmal),
// Aufbau (Karten, Zeilen, Etiketten in Worten, Schritte), und Namen von Nutzern erscheinen nur als Text (Schutz gegen XSS).
// Was der Test-Server nicht kann (andere Dienste, Webhooks, Backup-Ziel) kommt als Attrappe der Antwort (page.route); geprueft wird
// dort, welche Anfrage der Knopf bzw. Schalter abschickt - jede Einstellung schickt nur sich selbst.
//   SAGA_BASE=http://127.0.0.1:8099 SAGA_USER=konto SAGA_PASS=... [PLAYWRIGHT=...] node tests/browser_einstellungen_dienste.js
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const E = process.env, BASE = E.SAGA_BASE, USER = E.SAGA_USER, PASS = E.SAGA_PASS;
if (!BASE || !USER || !PASS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS setzen'); process.exit(2); }
let fails = 0, n = 0;
const ok = (c, m, x) => { n++; if (c) console.log('OK  ', m); else { fails++; console.log('FEHL', m, x === undefined ? '' : JSON.stringify(x)); } };
const NOW = Math.floor(Date.now() / 1000), D = 86400;
const XSS = '<img src=x onerror="window.__xss=1">';

(async () => {
  const b = await chromium.launch({ channel: E.PW_CHANNEL || undefined }), errs = [];
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, locale: 'de-DE', colorScheme: 'dark' });
  const p = await ctx.newPage(); p.on('pageerror', e => errs.push(String(e)));
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  const api = (m, u, body) => p.evaluate(async ([m, u, b]) => {
    const r = await fetch(u, { method: m, credentials: 'same-origin', headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    return { s: r.status, d: await r.json().catch(() => ({})) };
  }, [m, u, body]);
  const until = async (fn, ms) => { const t = Date.now() + (ms || 5000); for (;;) { const v = await fn(); if (v || Date.now() > t) return v; await p.waitForTimeout(100); } };
  // Attrappen: "METHODE /pfad" -> Antwort (Objekt oder Funktion(body) -> Objekt | {status, json}); alle Anfragen an /api/ werden mitgeschrieben
  const M = {}, calls = [];
  await p.route(u => /^\/api\//.test(new URL(u).pathname), async r => {
    const q = r.request(), path = new URL(q.url()).pathname, key = q.method() + ' ' + path;
    let body = null; try { body = q.postData() ? JSON.parse(q.postData()) : null; } catch (e) { body = q.postData(); }
    if (q.method() !== 'GET') calls.push({ m: q.method(), path, body });
    if (!(key in M)) return r.continue();
    let v = typeof M[key] === 'function' ? M[key](body) : M[key];
    if (v && v.status) return r.fulfill({ status: v.status, json: v.json });
    return r.fulfill({ json: v });
  });
  const sent = (m, path) => calls.filter(c => c.m === m && (path instanceof RegExp ? path.test(c.path) : c.path === path));
  const open = async k => { calls.length = 0; await p.goto(BASE + '/dashboard?settings=' + k); await p.waitForSelector('.hk-dialog-set'); await p.waitForTimeout(1500); };
  const noInline = pane => p.evaluate(pane => [...document.querySelectorAll('#hk-pane-' + pane + ' [style], #hk-pane-' + pane + ' ~ [style]')].map(x => x.className + ':' + x.getAttribute('style')), pane);
  const noXss = async (sel, label) => ok(await p.evaluate(s => !document.querySelector(s + ' img') && !window.__xss, sel), label + ': Name als Text (kein HTML, kein Skript)');
  const dlg = (accept) => new Promise(res => p.once('dialog', async d => { const t = d.message(); accept ? await d.accept() : await d.dismiss(); res(t); }));
  const text = sel => p.evaluate(s => (document.querySelector(s) || {}).textContent || '', sel);

  // ============================================================================================ Apps & Geraete (A2)
  M['GET /api/settings/apps'] = { devices: [
    { id: 11, name: 'Firefox auf Linux', created: NOW - 40 * D, last_used: NOW - 60, key: null, current: true, prefix: 'hkd_a1b2' },
    { id: 12, name: XSS, created: NOW - 90 * D, last_used: NOW - 720, key: { id: 5, prefix: 'hk_c3d4', created: NOW - 90 * D, last_used: NOW - 3000 }, current: false, prefix: 'hkd_e5f6' },
    { id: 13, name: 'Laptop im Arbeitszimmer', created: NOW - 300 * D, last_used: NOW - 200 * D, key: null, current: false, prefix: 'hkd_7c8d' }],
    keys: [{ id: 21, name: 'Kurzbefehle', prefix: 'hk_9z8y', created: NOW - 20 * D, last_used: null }, { id: 22, name: XSS, prefix: 'hk_1x2y', created: NOW - 5 * D, last_used: NOW - D }] };
  await open('apps');
  const g = await p.evaluate(() => [...document.querySelectorAll('#hk-pane-apps .sp-group')].map(x => ({ h: (x.querySelector('h4') || {}).textContent, card: !!x.querySelector('.sp-card'), rows: x.querySelectorAll('.sp-row').length })));
  ok(g.length === 3 && g[0].h == null && g[0].rows === 1 && /Angemeldete Geräte/.test(g[1].h) && g[1].rows === 3 && /Weitere Schlüssel/.test(g[2].h) && g[2].rows === 3, 'Apps: Karten „Neue App anmelden“, „Angemeldete Geräte“ (3 Einträge), „Weitere Schlüssel“ (2 Schlüssel + Zeile Neuer Schlüssel)', g);
  ok(/Neue App anmelden/.test(await text('#hk-pane-apps .ap-qr-row')) && await p.locator('#hk-qr-go').isVisible() && await p.locator('#hk-qr-go').textContent() === 'QR-Code zeigen', 'Apps: Zeile „Neue App anmelden“ mit Knopf „QR-Code zeigen“');
  ok((await noInline('apps')).length === 0, 'Apps: keine Inline-Styles', await noInline('apps'));
  const devs = await p.evaluate(() => [...document.querySelectorAll('#hk-pane-apps .ap-dev')].map(r => ({ n: r.querySelector('.ap-name').textContent, tags: [...r.querySelectorAll('.sp-tag')].map(t => t.textContent), btn: r.querySelector('.btn').textContent, ic: !!r.querySelector('.sp-row-ic svg') })));
  ok(devs[0].tags.join() === 'Dieses Gerät' && devs[2].tags.join() === 'Lange nicht benutzt' && devs[1].tags.length === 0 && devs.every(d => d.btn === 'Abmelden' && d.ic), 'Apps: Etiketten in Worten („Dieses Gerät“, „Lange nicht benutzt“), je Gerät Symbol und „Abmelden“', devs);
  ok(/mit Widget-Schlüssel/.test(await text('.ap-dev:nth-of-type(2)')) && /Ein Gerät verloren/.test(await text('#hk-pane-apps .ap-g-dev .sp-card-f')), 'Apps: Widget-Schlüssel und Fußzeile „Ein Gerät verloren?“');
  ok(await p.evaluate(() => document.querySelector('#hk-pane-apps .ap-g-dev h4').textContent.replace(/\s+/g, '') === 'AngemeldeteGeräte' && getComputedStyle(document.querySelector('#hk-pane-apps .sp-count'), '::after').content === '"3"'), 'Apps: Zähler 3 an der Überschrift (nicht im Text der Sprungmarke)');
  await noXss('#hk-pane-apps', 'Apps (Gerät und Schlüssel)');
  ok(await p.evaluate(() => [...document.querySelectorAll('#hk-pane-apps .ap-name')].some(x => x.textContent === '<img src=x onerror="window.__xss=1">')), 'Apps: der Name steht wörtlich da');
  // Rueckfrage bleibt: Abbrechen -> keine Anfrage; Zulassen -> DELETE; das eigene Geraet warnt vor dem Abmelden hier
  let t = dlg(false); await p.locator('.ap-dev').nth(1).locator('.btn-danger').click(); let msg = await t;
  ok(/abmelden\?/.test(msg) && sent('DELETE', /devices/).length === 0, 'Apps: „Abmelden“ fragt nach; Abbrechen sendet nichts', msg);
  t = dlg(true); await p.locator('.ap-dev').nth(1).locator('.btn-danger').click(); await t; await p.waitForTimeout(400);
  ok(sent('DELETE', '/api/settings/devices/12').length === 1, 'Apps: nach Bestätigen DELETE /api/settings/devices/12');
  t = dlg(false); await p.locator('.ap-dev').nth(0).locator('.btn-danger').click(); msg = await t;
  ok(/dieses Gerät/.test(msg) && /sofort abgemeldet/.test(msg), 'Apps: eigenes Gerät: Warnung „Du wirst hier sofort abgemeldet“', msg);
  t = dlg(false); await p.locator('.ap-key').nth(0).locator('.btn-danger').click(); msg = await t;
  ok(/widerrufen\?/.test(msg) && sent('DELETE', /tokens/).length === 0, 'Apps: Schlüssel widerrufen fragt nach', msg);
  t = dlg(true); await p.locator('.ap-key').nth(0).locator('.btn-danger').click(); await t; await p.waitForTimeout(300);
  ok(sent('DELETE', '/api/settings/tokens/21').length === 1, 'Apps: nach Bestätigen DELETE /api/settings/tokens/21');
  // neuer Schluessel (echter Server): Name als Text, Klartext nur einmal
  delete M['GET /api/settings/apps'];
  await open('apps');
  const nmIn = p.locator('.ap-addkey input'); await nmIn.fill('Test <b>Schlüssel</b>'); await p.click('.ap-addkey .btn');
  const code = await until(async () => p.evaluate(() => { const i = document.querySelector('#hk-newkey .hk-tokval'); return i ? i.value : ''; }), 6000);
  ok(/^hk_/.test(code) && /nur jetzt sichtbar/.test(await text('#hk-newkey')) && await p.evaluate(() => !document.querySelector('#hk-newkey b, .ap-key b')), 'Apps: neuer Schlüssel einmal sichtbar, Name als Text', code && code.slice(0, 4));
  ok(await until(() => p.evaluate(() => [...document.querySelectorAll('.ap-key .ap-name')].some(x => x.textContent === 'Test <b>Schlüssel</b>')), 5000), 'Apps: Schlüssel steht in der Liste');
  await open('apps');
  ok(!(await text('#hk-pane-apps')).includes(code), 'Apps: nach dem Neuladen steht der Klartext nirgends mehr');
  const l = (await api('GET', '/api/settings/apps')).d.keys.filter(k => k.name === 'Test <b>Schlüssel</b>');
  t = dlg(true); await p.locator('.ap-key', { hasText: 'Test <b>' }).locator('.btn-danger').click(); await t;
  ok(l.length === 1 && await until(async () => (await api('GET', '/api/settings/apps')).d.keys.every(k => k.name !== 'Test <b>Schlüssel</b>'), 5000), 'Apps: Widerrufen entfernt den Schlüssel auf dem Server');
  // QR-Code: Karte klappt den Code in der Karte auf (der Ablauf selbst: browser_qr_kopplung.js)
  await p.click('#hk-qr-go');
  ok(await until(() => p.evaluate(() => !!document.querySelector('.ap-g-qr .hk-qr:not([hidden]) img')), 8000), 'Apps: „QR-Code zeigen“ zeigt den Code in der Karte');

  // ============================================================================================ Verbundene Dienste (B2)
  let im = { connected: true, name: XSS, url: 'https://fotos.' + XSS + '.example' };
  M['GET /api/settings/immich'] = () => im;
  M['DELETE /api/settings/immich'] = () => { im = { connected: false, suggest: 'https://immich.example.org' }; return { ok: true }; };
  let bo = { connected: true, state: 'expired', url: 'https://buecher.sommer.example', name: 'anna' };
  M['GET /api/bookorbit/status'] = () => bo;
  M['POST /api/bookorbit/connect'] = () => { bo = { connected: true, state: 'ok', url: 'https://buecher.sommer.example', name: 'anna' }; return { ok: true }; };
  M['POST /api/bookorbit/disconnect'] = () => { bo = { connected: false, suggest: 'https://bookorbit.example.org' }; return { ok: true }; };
  let nc = { enabled: true, connected: true, server: 'https://cloud.sommer.example', user: 'anna', since: NOW - 30 * D, used: NOW - 3600, flow: {} };
  M['GET /api/settings/nextcloud'] = () => nc;
  M['DELETE /api/settings/nextcloud'] = () => { nc = { enabled: true, connected: false, suggest: 'https://cloud.example.org', flow: {} }; return { ok: true }; };
  M['POST /api/settings/nextcloud'] = () => { nc = { enabled: true, connected: false, flow: { state: 'wait', login: 'https://cloud.sommer.example/login/v2/flow/abc' } }; return { flow: 'https://cloud.sommer.example/login/v2/flow/abc' }; };
  await open('services');
  const grid = await p.evaluate(() => { const g = document.querySelector('.sp-svcgrid'); return g && { cols: getComputedStyle(g).gridTemplateColumns.split(' ').length, cards: [...g.querySelectorAll(':scope > .sp-card')].map(c => ({ h: c.querySelector('h3').textContent, tag: (c.querySelector('.sp-tag') || {}).textContent, kind: (c.querySelector('.sp-tag') || {}).className })) }; });
  ok(grid && grid.cols === 2 && grid.cards.map(c => c.h).join() === 'Immich,BookOrbit,Nextcloud', 'Dienste: Zweier-Raster mit drei Karten (Immich, BookOrbit, Nextcloud)', grid);
  ok(grid.cards[0].tag === 'Verbunden' && /ok/.test(grid.cards[0].kind) && grid.cards[1].tag === 'Anmeldung abgelaufen' && /warn/.test(grid.cards[1].kind) && grid.cards[2].tag === 'Verbunden', 'Dienste: Status je Karte als Etikett in Worten', grid.cards);
  const card0 = await text('.hk-set-immich');
  ok(await p.evaluate(() => { const c = document.querySelector('.hk-set-nextcloud'), x = c.querySelector('.sp-row-x'); return !!x && x.hidden && /sehen auch die Nextcloud-Dateien/.test(x.textContent) && ![...c.querySelectorAll('p')].some(q => /sehen auch die Nextcloud-Dateien/.test(q.textContent) && !x.contains(q)); }), 'Dienste: Sichtbarkeits-Hinweis der Nextcloud steht hinter „Mehr dazu“ (nicht mehr als Absatz)');
  ok(!/✅|Verbunden als/.test(card0) && /Konto: /.test(card0) && (card0.match(/Verbunden/g) || []).length === 1, 'Dienste: „Verbunden“ steht nur einmal (Etikett), kein „✅ Verbunden als …“', card0);
  await noXss('#hk-pane-immich', 'Dienste (Immich: Konto und Adresse)');
  ok(/braucht dich/.test(await text('.sp-need')) && /BookOrbit: Anmeldung abgelaufen/.test(await text('.sp-need')) && /^1 Dienst braucht dich/.test(await text('.sp-need')), 'Dienste: „1 Dienst braucht dich“ mit BookOrbit: Anmeldung abgelaufen', await text('.sp-need'));
  ok((await p.evaluate(() => [...document.querySelectorAll('.sp-toc-a')].map(a => a.textContent))).join() === 'Immich,BookOrbit,Nextcloud,Zugriff von außen', 'Dienste: Sprungmarken Immich, BookOrbit, Nextcloud, Zugriff von außen');
  ok((await noInline('services')).length === 0 && await p.evaluate(() => !document.querySelector('.sp-svcgrid [style], .sp-ext [style]')), 'Dienste: keine Inline-Styles');
  // Immich trennen, dann verbinden (Formular klappt auf; die Felder gehen unveraendert an die Schnittstelle)
  await p.click('#hk-im-off'); await until(() => p.locator('#hk-im-open').count());
  ok(sent('DELETE', '/api/settings/immich').length === 1 && /Nicht verbunden/.test(await text('.hk-set-immich .sp-tag')) && await p.locator('#hk-im-url').isHidden(), 'Dienste: Immich trennen -> Etikett „Nicht verbunden“, Formular erst nach „Verbinden“');
  await p.click('#hk-im-open');
  ok(await p.locator('#hk-im-url').isVisible() && await p.locator('#hk-im-url').inputValue() === 'https://immich.example.org' && await p.locator('#hk-im-open').isHidden(), 'Dienste: „Verbinden“ klappt Adresse und Schlüssel auf (Adresse vorgeschlagen)');
  M['POST /api/settings/immich'] = { status: 400, json: { error: 'Schlüssel abgelehnt' } };
  await p.fill('#hk-im-key', 'k-123'); await p.click('#hk-im-go');
  await until(() => sent('POST', '/api/settings/immich').length);
  ok(JSON.stringify(sent('POST', '/api/settings/immich')[0].body) === JSON.stringify({ url: 'https://immich.example.org', apikey: 'k-123' }) && await until(async () => /abgelehnt/.test(await text('.hk-set-immich')), 3000), 'Dienste: Immich verbinden schickt {url, apikey}, der Fehler steht da');
  // BookOrbit: neu anmelden / trennen
  await p.click('#hk-bo-open');
  ok(await p.locator('#hk-bo-user').isVisible() && await p.locator('#hk-bo-url').inputValue() === 'https://buecher.sommer.example', 'Dienste: „Neu anmelden“ klappt das Formular auf, Adresse gesetzt');
  await p.fill('#hk-bo-user', 'anna'); await p.fill('#hk-bo-pw', 'geheim'); await p.click('#hk-bo-go');
  await until(() => sent('POST', '/api/bookorbit/connect').length);
  ok(JSON.stringify(sent('POST', '/api/bookorbit/connect')[0].body) === JSON.stringify({ url: 'https://buecher.sommer.example', username: 'anna', password: 'geheim' }), 'Dienste: BookOrbit anmelden schickt {url, username, password}');
  ok(await until(async () => /Verbunden/.test(await text('.hk-set-bookorbit .sp-tag')) && await p.locator('.sp-need').isHidden(), 4000), 'Dienste: danach Etikett „Verbunden“, „braucht dich“ verschwindet');
  await p.click('#hk-bo-off'); await until(() => sent('POST', '/api/bookorbit/disconnect').length);
  ok(sent('POST', '/api/bookorbit/disconnect').length === 1 && await until(() => p.locator('#hk-bo-open').count()), 'Dienste: BookOrbit trennen -> POST /api/bookorbit/disconnect');
  // Nextcloud: Rueckfrage beim Trennen; Verbinden oeffnet den Login-Link
  t = dlg(false); await p.locator('.hk-set-nextcloud .sp-svc-a .btn-danger').click(); msg = await t;
  ok(/Nextcloud trennen\?/.test(msg) && sent('DELETE', '/api/settings/nextcloud').length === 0, 'Dienste: Nextcloud trennen fragt nach; Abbrechen sendet nichts', msg);
  t = dlg(true); await p.locator('.hk-set-nextcloud .sp-svc-a .btn-danger').click(); await t; await until(() => p.locator('#hk-nc-open').count());
  ok(sent('DELETE', '/api/settings/nextcloud').length === 1 && /Nicht verbunden/.test(await text('.hk-set-nextcloud .sp-tag')), 'Dienste: nach Bestätigen DELETE, Etikett „Nicht verbunden“');
  await p.click('#hk-nc-open');
  const pop = ctx.waitForEvent('page', { timeout: 5000 }).catch(() => null);
  await p.click('#hk-nc-go'); const pg = await pop; if (pg) await pg.close().catch(() => {});
  await until(() => sent('POST', '/api/settings/nextcloud').length);
  ok(JSON.stringify(sent('POST', '/api/settings/nextcloud')[0].body) === JSON.stringify({ url: 'https://cloud.example.org' }), 'Dienste: Nextcloud verbinden schickt {url}');
  ok(await until(async () => /Anmeldung läuft/.test(await text('.hk-set-nextcloud .sp-tag')) && /warn/.test(await p.getAttribute('.hk-set-nextcloud .sp-tag', 'class')), 4000) && await p.evaluate(() => { const a = document.querySelector('.hk-set-nextcloud .sp-svc-a a'); return a && a.rel.includes('noopener') && a.target === '_blank'; }), 'Dienste: Anmeldung läuft: Etikett (gelb) und Link mit noopener');
  // Login in Nextcloud gescheitert/abgelaufen: der Server meldet den Grund nur einmal - er muss sichtbar sein, auch bei zugeklapptem Formular
  nc = { enabled: true, connected: false, suggest: 'https://cloud.example.org', flow: { state: '', login: null, message: 'Anmeldung abgelaufen – bitte neu verbinden.' } };
  ok(await until(async () => /Nicht verbunden/.test(await text('.hk-set-nextcloud .sp-tag')) && await p.locator('.hk-set-nextcloud .hk-status.err').isVisible() && /Anmeldung abgelaufen/.test(await text('.hk-set-nextcloud .hk-status.err')), 6000),
    'Dienste: Nextcloud-Login abgelaufen: Meldung sichtbar (nicht im zugeklappten Formular versteckt)', await text('.hk-set-nextcloud'));
  // Zugriff von aussen: springt zu den Abschnitten von API & Zugriffe
  await p.click('.sp-ext .sp-go >> nth=1'); await p.waitForTimeout(500);
  ok(await p.evaluate(() => document.getElementById('hk-tab-access').getAttribute('aria-current') === 'page' && /settings=access/.test(location.search)) && await p.locator('#hk-pane-oauth').isVisible(), 'Dienste: „Zugriff von außen“ → Verbundene Apps öffnet API & Zugriffe beim Abschnitt');
  for (const k of ['GET /api/settings/immich', 'DELETE /api/settings/immich', 'GET /api/bookorbit/status', 'POST /api/bookorbit/connect', 'POST /api/bookorbit/disconnect', 'GET /api/settings/nextcloud', 'DELETE /api/settings/nextcloud', 'POST /api/settings/nextcloud', 'POST /api/settings/immich']) delete M[k];

  // ============================================================================================ API & Zugriffe (W3)
  const API = { enabled: true, tokens: [
    { id: 1, name: XSS, prefix: 'sga_ab12', scopes: ['read:tasks', 'write:tasks'], created: NOW - 30 * D, expires: NOW + 60 * D, expired: false, revoked: false, last_used: NOW - 180, roots: null },
    { id: 2, name: 'Kurzbefehle', prefix: 'sga_cd34', scopes: ['read:pages'], created: NOW - 85 * D, expires: NOW + 3 * D, expired: false, revoked: false, last_used: null, roots: [{ id: 5, title: XSS }] }],
    scopes: ['read:pages', 'write:pages', 'read:db', 'write:db', 'read:tasks', 'write:tasks', 'read:files', 'write:files', 'read:comments', 'write:comments', 'read:calendar', 'write:calendar', 'webhooks', 'mcp', 'memory', 'raum_medien'],
    max: 10, max_days: 0, unlimited: true, default_days: 90, webhooks: true, mcp: true, oauth: true, sso: false };
  M['GET /api/account/api-tokens'] = () => API;
  M['GET /api/account/webhooks'] = { hooks: [{ id: 7, name: XSS, url: 'https://hooks.example.org/a', active: true, events: ['page.created'], deliveries: [{ status: 'ok', code: 200 }], last_error: '' }], events: ['page.created', 'page.updated', 'task.done'] };
  M['GET /api/account/oauth-apps'] = { enabled: true, mcp_url: BASE + '/mcp', apps: [{ id: 3, name: XSS, host: 'claude.ai', scopes: ['read:pages'], created: NOW - 5 * D, last_used: null }] };
  M['POST /api/account/api-tokens'] = b => ({ token: 'sga_TESTTOKEN', name: b.name });
  await open('access');
  ok(await p.evaluate(() => document.querySelector('#hk-pane-api h3').textContent === 'API-Tokens' && !!document.querySelector('#hk-pane-oauth')), 'API: Seite API & Zugriffe mit Abschnitten API-Tokens und Verbundene Apps');
  ok(await until(async () => (await p.evaluate(() => [...document.querySelectorAll('.sp-toc-a')].map(x => x.textContent))).join() === 'API-Tokens,Webhooks,MCP-Server für KI-Werkzeuge,Verbundene Apps', 3000), 'API: Sprungmarken in Seitenreihenfolge: API-Tokens, Webhooks, MCP-Server, Verbundene Apps', await p.evaluate(() => [...document.querySelectorAll('.sp-toc-a')].map(x => x.textContent)));
  const gh = await p.evaluate(() => [...document.querySelectorAll('#hk-pane-api h4')].map(x => x.textContent));
  ok(['Deine Tokens', 'Neuer Token', 'Webhooks', 'MCP-Server für KI-Werkzeuge'].every((x, i) => gh[i] === x), 'API: Gruppen Deine Tokens, Neuer Token, Webhooks, MCP-Server', gh);
  ok((await noInline('api')).length === 0 && (await noInline('oauth')).length === 0, 'API: keine Inline-Styles');
  await noXss('#hk-pane-api', 'API (Token, Seitenbaum, Webhook)'); await noXss('#hk-pane-oauth', 'Verbundene Apps');
  const toks = await p.evaluate(() => [...document.querySelectorAll('.api-tok')].map(r => ({ tags: [...r.querySelectorAll('.sp-tag')].map(t => t.textContent), d: r.querySelector('.sp-row-d').textContent, btn: r.querySelector('.btn').textContent })));
  ok(toks.length === 2 && toks[0].tags.length === 0 && toks[0].d.includes('Aufgaben lesen, Aufgaben schreiben') && toks[1].tags.join() === 'Läuft bald ab' && /nur: <img/.test(toks[1].d) && toks.every(x => x.btn === 'Widerrufen'), 'API: Tokens mit Rechten, Etikett „Läuft bald ab“, Seitenbaum, „Widerrufen“', toks);
  // je Bereich Kein Zugriff | Lesen | Lesen & Schreiben
  const areas = await p.evaluate(() => [...document.querySelectorAll('.api-area')].map(r => ({ n: r.querySelector('.sp-row-n').textContent, o: [...r.querySelectorAll('.sp-seg-o')].map(o => o.textContent), c: r.querySelector('input:checked').dataset.level })));
  ok(areas.map(a => a.n).join() === 'Seiten,Datenbanken,Aufgaben,Dateien,Kommentare,Kalender' && areas.every(a => a.c === '') && areas.every(a => a.o.length === 3 && a.o[0] === 'Kein Zugriff' && a.o[1] === 'Lesen') &&
     areas[3].o[2] === 'Lesen & Hochladen' && areas[0].o[2] === 'Lesen & Schreiben', 'API: je Bereich „Kein Zugriff | Lesen | Lesen & Schreiben“ (Dateien: „… & Hochladen“), zu Anfang überall Kein Zugriff', areas);
  const sw = await p.evaluate(() => [...document.querySelectorAll('.api-sw')].map(r => r.querySelector('.sp-row-n').textContent + ':' + r.querySelector('input').checked));
  ok(sw.join() === 'Webhooks verwalten:false,MCP-Server (KI-Werkzeuge):false,Gedächtnis:false,Raumdisplays als Lautsprecher (Home Assistant):false', 'API: Webhooks, MCP, Gedächtnis und Raumdisplay-Lautsprecher bleiben Schalter (aus)', sw);
  // Tastatur: Pfeil rechts in der Gruppe waehlt „Lesen“
  await p.locator('.api-area').first().locator('input[data-level=""]').focus(); await p.keyboard.press('ArrowRight');
  ok(await p.evaluate(() => document.querySelector('.api-area input:checked').dataset.level === 'read' && document.activeElement.value === 'read:pages'), 'API: Pfeil rechts wählt „Lesen“ (Radiogruppe, mit Tastatur bedienbar)');
  await p.locator('.api-area').first().locator('.sp-seg-o').nth(0).click();
  // Zuordnung zu den Bereichen (unveraendert technisch): Attrappe fuer POST
  await p.fill('.api-name', 'Mit <b>Zeichen</b>');
  await p.locator('.api-area').nth(0).locator('.sp-seg-o').nth(1).click();     // Seiten: Lesen
  await p.locator('.api-area').nth(2).locator('.sp-seg-o').nth(2).click();     // Aufgaben: Lesen & Schreiben
  await p.locator('.api-area').nth(3).locator('.sp-seg-o').nth(2).click();     // Dateien: Lesen & Hochladen
  await p.locator('.api-sw').nth(1).locator('.sp-row-n').click();              // MCP (Klick auf den Namen der Zeile)
  await p.locator('.api-sw').nth(2).click();                                   // Gedaechtnis
  await p.selectOption('.api-days', '30'); await p.fill('.api-roots', '12, 40');
  await p.click('.api-create'); await until(() => sent('POST', '/api/account/api-tokens').length);
  const pb = (sent('POST', '/api/account/api-tokens')[0] || {}).body;
  ok(pb && JSON.stringify(pb) === JSON.stringify({ name: 'Mit <b>Zeichen</b>', scopes: ['read:pages', 'read:tasks', 'write:tasks', 'read:files', 'write:files', 'mcp', 'memory'], days: 30, roots: [12, 40] }), 'API: Token erzeugen schickt Name, Bereiche (read:/write: wie bisher), Laufzeit und Seitenbäume', pb);
  ok(await until(async () => await p.locator('.api-newtok input').count() === 1 && await p.locator('.api-newtok input').inputValue() === 'sga_TESTTOKEN', 4000) && /nur jetzt sichtbar/.test(await text('.api-newtok')) && /Authorization: Bearer/.test(await text('.api-newtok')) && await p.evaluate(() => !document.querySelector('.api-newtok b')), 'API: der Token wird einmal angezeigt (Name als Text)');
  ok(/Der Token wird nur einmal angezeigt/.test(await text('.api-g-new .sp-card-f')), 'API: Fußzeile „Der Token wird nur einmal angezeigt.“');
  // nach dem Erzeugen ist das Formular wieder leer (alles „Kein Zugriff“, Schalter aus); Kalender Lesen + Raumdisplays
  ok(await p.evaluate(() => [...document.querySelectorAll('.api-area input:checked')].every(i => i.dataset.level === '') && [...document.querySelectorAll('.api-sw input')].every(i => !i.checked) && document.querySelector('.api-name').value === ''), 'API: nach dem Erzeugen ist das Formular wieder leer');
  calls.length = 0; await p.fill('.api-name', 'leer');
  await p.locator('.api-area').nth(5).locator('.sp-seg-o').nth(1).click(); await p.locator('.api-sw').nth(3).click(); await p.click('.api-create'); await until(() => sent('POST', '/api/account/api-tokens').length);
  ok(JSON.stringify(sent('POST', '/api/account/api-tokens')[0].body.scopes) === JSON.stringify(['read:calendar', 'raum_medien']), 'API: Kalender Lesen + Raumdisplays -> [read:calendar, raum_medien]', sent('POST', '/api/account/api-tokens')[0].body);
  // Widerrufen / Webhooks / Verbundene Apps: Rueckfrage, danach die Anfrage
  t = dlg(false); await p.locator('.api-tok').nth(0).locator('.btn-danger').click(); msg = await t;
  ok(/widerrufen\?/.test(msg) && sent('DELETE', /api-tokens/).length === 0, 'API: Widerrufen fragt nach; Abbrechen sendet nichts', msg);
  t = dlg(true); await p.locator('.api-tok').nth(0).locator('.btn-danger').click(); await t;
  ok(sent('DELETE', '/api/account/api-tokens/1').length === 1, 'API: nach Bestätigen DELETE /api/account/api-tokens/1');
  const hk = await p.evaluate(() => { const r = document.querySelector('.api-hook'); return r && { tags: [...r.querySelectorAll('.sp-tag')].map(x => x.textContent), btns: [...r.querySelectorAll('.btn')].map(x => x.textContent) }; });
  ok(hk && hk.tags.join() === 'aktiv' && hk.btns.join() === 'Testen,Ausschalten,Löschen', 'API: Webhook mit Etikett „aktiv“ und Testen/Ausschalten/Löschen', hk);
  await p.locator('.api-hook .btn', { hasText: 'Ausschalten' }).click(); await until(() => sent('PATCH', '/api/account/webhooks/7').length);
  ok(JSON.stringify(sent('PATCH', '/api/account/webhooks/7')[0].body) === JSON.stringify({ active: false }), 'API: Ausschalten schickt {active: false}');
  t = dlg(false); await p.locator('.api-hook .btn-danger').click(); msg = await t;
  ok(/löschen\?/.test(msg) && sent('DELETE', /webhooks/).length === 0, 'API: Webhook löschen fragt nach', msg);
  M['POST /api/account/webhooks'] = { secret: 'whsec_TEST' };
  await p.fill('.api-hook-url', 'https://hooks.example.org/neu'); await p.locator('.api-events input').nth(2).uncheck(); await p.locator('.api-g-hooks .btn-primary').click(); await until(() => sent('POST', '/api/account/webhooks').length);
  ok(JSON.stringify(sent('POST', '/api/account/webhooks')[0].body) === JSON.stringify({ url: 'https://hooks.example.org/neu', events: ['page.created', 'page.updated'] }), 'API: Webhook anlegen schickt Adresse und Ereignisse');
  ok(await until(async () => /nur jetzt sichtbar/.test(await text('.hk-newtok')), 3000), 'API: Webhook-Geheimnis einmal sichtbar');
  t = dlg(false); await p.locator('.oa-app .btn-danger').click(); msg = await t;
  ok(/trennen\?/.test(msg) && sent('DELETE', /oauth-apps/).length === 0, 'Verbundene Apps: Trennen fragt nach; Abbrechen sendet nichts', msg);
  t = dlg(true); await p.locator('.oa-app .btn-danger').click(); await t;
  ok(sent('DELETE', '/api/account/oauth-apps/3').length === 1, 'Verbundene Apps: nach Bestätigen DELETE /api/account/oauth-apps/3');
  ok(await p.evaluate(() => !!document.querySelector('.oa-how .hk-tokval') && document.querySelector('.oa-how .hk-tokval').value.endsWith('/mcp')), 'Verbundene Apps: Adresse für Claude bleibt');
  // erneute Bestaetigung bleibt: 403 reauth -> Passwortfeld -> Bestaetigen -> zweiter Versuch
  let first = true;
  M['POST /api/account/api-tokens'] = b => { if (first) { first = false; return { status: 403, json: { error: 'reauth', reauth: true } }; } return { token: 'sga_ZWEI', name: b.name }; };
  M['POST /api/account/security/confirm'] = { ok: true };
  calls.length = 0; await p.fill('.api-name', 'Zweiter'); await p.locator('.api-area').nth(1).locator('.sp-seg-o').nth(1).click(); await p.click('.api-create');
  ok(await until(() => p.locator('#hk-api-tokens .mfa-confirm:not([hidden]) input[type=password]').count(), 4000) && sent('POST', '/api/account/api-tokens').length === 1, 'API: ohne frische Bestätigung kommt die Passwortabfrage, es wird noch nichts erzeugt');
  await p.fill('#hk-api-tokens .mfa-confirm input[type=password]', 'x'); await p.click('#hk-api-tokens .mfa-confirm .btn-primary');
  ok(await until(async () => sent('POST', '/api/account/security/confirm').length === 1 && sent('POST', '/api/account/api-tokens').length === 2 && await p.locator('.api-newtok input').inputValue() === 'sga_ZWEI', 5000), 'API: nach „Bestätigen“ wird der Token erzeugt (zweiter Versuch)');
  // echter Server: ein Token von Anfang bis Ende
  for (const k of Object.keys(M)) delete M[k];
  await open('access');
  await p.fill('.api-name', XSS); await p.locator('.api-area').nth(0).locator('.sp-seg-o').nth(1).click(); await p.locator('.api-area').nth(2).locator('.sp-seg-o').nth(2).click(); await p.click('.api-create');
  await p.waitForSelector('#hk-api-tokens .mfa-confirm input[type=password], #hk-api-tokens .api-newtok', { timeout: 8000 });
  if (await p.$('#hk-api-tokens .mfa-confirm:not([hidden]) input[type=password]')) { await p.fill('#hk-api-tokens .mfa-confirm input[type=password]', PASS); await p.click('#hk-api-tokens .mfa-confirm .btn-primary'); }
  await p.waitForSelector('#hk-api-tokens .api-newtok input', { timeout: 8000 });
  const real = await p.inputValue('#hk-api-tokens .api-newtok input');
  const srv = (await api('GET', '/api/account/api-tokens')).d.tokens.filter(k => k.name === XSS && !k.revoked);
  ok(/^sga_/.test(real) && srv.length === 1 && srv[0].scopes.join() === 'read:pages,read:tasks,write:tasks', 'API: echter Server: Token mit Bereichen read:pages, read:tasks, write:tasks angelegt', srv.map(k => k.scopes));
  await noXss('#hk-pane-api', 'API (echter Token mit Namen als HTML)');
  await open('access');
  ok(!(await text('#hk-pane-api')).includes(real) && (await text('.api-list')).includes('Aufgaben schreiben'), 'API: nach dem Neuladen steht der Klartext nirgends, der Token in der Liste');
  t = dlg(true); await p.locator('.api-tok', { hasText: '<img' }).locator('.btn-danger').click(); await t;
  ok(await until(async () => (await api('GET', '/api/account/api-tokens')).d.tokens.filter(k => k.name === XSS && !k.revoked).length === 0, 5000), 'API: Widerrufen auf dem Server wirkt');

  // ============================================================================================ Mein Backup (W4)
  const BK = (o) => Object.assign({ allowed: true, age_ok: true, limits: { max_mb: 2048, min_h: 1, max_schedule: 'daily' }, flow: { state: '', login: null, message: '' }, pending_key: null, keep: 7, time: '03:00', weekday: 0,
    cats: { pages: true, templates: true, archive: true, trash: false, versions: true, files: true, comments: true, comments_others: false, tasks: true, bookmarks: true, settings: true },
    exclude: [], pages: [{ id: 5, title: 'Reisen', icon: '', parent: 0 }, { id: 6, title: XSS, icon: '', parent: 5 }], running: false, runs: [], target: null, keys: [], schedule: 'off', last_ok: null, next: null, ready: false }, o || {});
  let bk = BK();
  M['GET /api/account/backup'] = () => bk;
  M['GET /api/account/backup/remote'] = { items: [{ name: 'saga-' + XSS + '.age', size: 1024, complete: true }] };
  M['PUT /api/account/backup/settings'] = {};
  await open('backup');
  let st = await p.evaluate(() => ({ card: document.querySelector('.ub-state').textContent, tag: document.querySelector('.ub-state .sp-tag').textContent, steps: [...document.querySelectorAll('.sp-step')].map(s => s.querySelector('.sp-step-n').textContent + ':' + s.querySelector('.sp-row-n span').textContent), groups: [...document.querySelectorAll('#hk-pane-backup h4')].map(h => h.textContent), run: document.getElementById('ub-run').disabled, why: document.querySelector('.ub-g-status .sp-card-f').textContent }));
  ok(/Noch nicht eingerichtet/.test(st.card) && st.tag === '0 von 3 Schritten' && st.steps.join() === '1:Ziel verbinden,2:Schlüssel hinterlegen,3:Zeitplan wählen', 'Backup: Statuskarte „Noch nicht eingerichtet · 0 von 3 Schritten“, drei nummerierte Schritte', st);
  ok(['Einrichten', 'Status', 'Was gesichert wird', 'Seiten nicht sichern', 'Backup einspielen'].every(x => st.groups.includes(x)) && st.run && /Schritt 1 und 2 erledigt/.test(st.why), 'Backup: Gruppen Einrichten, Status, Was gesichert wird, Seiten nicht sichern, Backup einspielen; „Jetzt sichern“ aus, der Grund steht daneben', st);
  ok((await noInline('backup')).length === 0, 'Backup: keine Inline-Styles');
  ok(await p.evaluate(() => { const r = [...document.querySelectorAll('.ub-g-status .sp-row')].find(x => /Letzte Läufe/.test(x.textContent)); return !!r && /noch keine/.test(r.textContent); }), 'Backup: Status: Zeile „Letzte Läufe“ („noch keine“, solange nichts lief)');
  // Schritt 1: Nextcloud-Adresse, oder anderes WebDAV mit Benutzer und Passwort, Ordner
  ok(await p.locator('.ub-target input[type=url]').isVisible() && await p.locator('.ub-target input[type=password]').isHidden(), 'Backup: Schritt 1 zeigt nur die Adresse, Benutzer/Passwort/Ordner erst nach „Anderes WebDAV-Ziel …“');
  await p.click('.ub-target .sp-link');
  ok(await p.locator('.ub-target input[type=password]').isVisible() && await p.locator('.ub-target input[type=text]').count() === 2, 'Backup: „Anderes WebDAV-Ziel“ klappt Benutzer, Passwort und Ordner auf');
  M['POST /api/account/backup/connect'] = {};
  await p.fill('.ub-target input[type=url]', 'https://dav.example.org/f'); await p.locator('.ub-target input[type=text]').nth(0).fill('anna'); await p.fill('.ub-target input[type=password]', 'pw'); await p.locator('.ub-target .btn-primary').click();
  await until(() => sent('POST', '/api/account/backup/connect').length);
  ok(JSON.stringify(sent('POST', '/api/account/backup/connect')[0].body) === JSON.stringify({ url: 'https://dav.example.org/f', user: 'anna', password: 'pw', folder: 'Saga-Backup' }), 'Backup: Verbinden schickt Adresse, Benutzer, Passwort, Ordner');
  // Schritt 2: Schluesselpaar erzeugen -> einmal anzeigen -> bestaetigen; eigener Schluessel
  M['POST /api/account/backup/key/generate'] = { private: 'AGE-SECRET-KEY-1ABCDEF', filename: 'k.txt' }; M['POST /api/account/backup/key/confirm'] = {}; M['POST /api/account/backup/key'] = {};
  await p.locator('.ub-keys .btn', { hasText: 'Schlüsselpaar erzeugen' }).click();
  ok(await until(() => p.evaluate(() => { const a = document.querySelector('.ub-keys textarea[readonly]'); return a && a.value === 'AGE-SECRET-KEY-1ABCDEF'; })), 'Backup: Schlüsselpaar erzeugen zeigt den privaten Schlüssel (nur jetzt)');
  await p.locator('.ub-keys input[maxlength="6"]').fill('ABCDEF'); await p.locator('.ub-keys .btn-primary').click(); await until(() => sent('POST', '/api/account/backup/key/confirm').length);
  ok(JSON.stringify(sent('POST', '/api/account/backup/key/confirm')[0].body) === JSON.stringify({ last6: 'ABCDEF' }), 'Backup: Bestätigung mit den letzten 6 Zeichen {last6}');
  await open('backup');
  ok(await p.locator('.ub-keys textarea').isHidden(), 'Backup: eigener öffentlicher Schlüssel erst nach dem Link „Eigenen öffentlichen Schlüssel eintragen …“');
  await p.locator('.ub-keys .sp-link').click(); await p.locator('.ub-keys textarea').fill('age1abc'); await p.locator('.ub-keys .ub-more .btn').click(); await until(() => sent('POST', '/api/account/backup/key').length);
  ok(JSON.stringify(sent('POST', '/api/account/backup/key')[0].body) === JSON.stringify({ key: 'age1abc' }), 'Backup: Hinzufügen schickt {key}');
  // eingerichtet: Status, Zeitplan, Rueckfragen
  bk = BK({ target: { kind: 'nextcloud', address: 'cloud.example.org', user: XSS, folder: XSS, flow: true, allowed: true }, keys: [{ short: 'age1x…q9', fp: XSS }], schedule: 'weekly', weekday: 6, last_ok: NOW - 2 * D, next: NOW + 5 * D, ready: true, runs: [{ started: NOW - 2 * D, finished: NOW - 2 * D + 5, ok: true, size: 2048, step: '', error: '' }] });
  await open('backup');
  st = await p.evaluate(() => ({ card: document.querySelector('.ub-state').textContent, tag: document.querySelector('.ub-state .sp-tag').textContent, done: document.querySelectorAll('.sp-step-ok').length, run: document.getElementById('ub-run').disabled }));
  ok(/Backup ist eingerichtet/.test(st.card) && st.tag === '3 von 3 Schritten' && st.done === 3 && !st.run, 'Backup: eingerichtet: „3 von 3 Schritten“, drei erledigte Schritte, „Jetzt sichern“ aktiv', st);
  const runs = await p.evaluate(() => { const r = [...document.querySelectorAll('.ub-g-status .sp-row')].find(x => /Letzte Läufe/.test(x.textContent)); return r && [...r.querySelectorAll('li')].map(l => [...l.querySelectorAll('.sp-tag')].map(t => t.textContent).join() + '|' + l.textContent); });
  ok(runs && runs.length === 1 && /^ok\|/.test(runs[0]) && !/✓/.test(runs[0]), 'Backup: letzter Lauf als Zeile mit Etikett „ok“ (kein ✓)', runs);
  ok(await p.evaluate(() => { const li = document.querySelector('.ub-keys ul.ub-runs li'), p = document.querySelector('.ub-keys'); return !!li && Math.abs(li.getBoundingClientRect().left - p.getBoundingClientRect().left) < 2; }), 'Backup: Schlüsselzeile steht bündig mit dem Text der Karte');
  await noXss('#hk-pane-backup', 'Backup (Ziel, Schlüssel, Seiten)');
  M['POST /api/account/backup/run'] = {}; await p.click('#ub-run'); await until(() => sent('POST', '/api/account/backup/run').length);
  ok(sent('POST', '/api/account/backup/run').length === 1, 'Backup: „Jetzt sichern“ schickt POST /api/account/backup/run');
  await p.click('.ub-g-status .sp-card-f .btn:not(.btn-primary)'); await p.waitForTimeout(500);
  ok(await p.evaluate(() => !!document.querySelector('.ub-remote code') && !document.querySelector('.ub-remote img')), 'Backup: „Backups im Ziel anzeigen“ listet die Backups als Text');
  // Zeitplan: jede Einstellung schickt nur sich selbst
  calls.length = 0;
  await p.locator('.ub-plan select').nth(0).selectOption('daily'); await until(() => sent('PUT', '/api/account/backup/settings').length >= 1);
  await open('backup'); calls.length = 0;
  await p.locator('.ub-plan select').nth(1).selectOption('2'); await p.locator('.ub-plan input[type=time]').fill('04:30'); await p.locator('.ub-plan input[type=number]').fill('14'); await p.locator('.ub-plan input[type=number]').blur();
  await until(() => sent('PUT', '/api/account/backup/settings').length >= 3);
  ok(JSON.stringify(sent('PUT', '/api/account/backup/settings').map(c => c.body)) === JSON.stringify([{ weekday: 2 }, { time: '04:30' }, { keep: 14 }]), 'Backup: Zeitplan: Wochentag, Uhrzeit und Aufbewahrung speichern sofort, jedes nur sich selbst', sent('PUT', '/api/account/backup/settings').map(c => c.body));
  // Uhrzeit per Tastatur wie ein Mensch (nicht fill): Chromium meldet "change" schon nach der Stunde - das Feld bleibt bedienbar,
  // gespeichert wird einmal der fertige Wert (vorher: Feld gesperrt nach der ersten Ziffer, gespeichert 00:30 statt 07:30)
  calls.length = 0;
  await p.click('.ub-plan input[type=time]', { position: { x: 12, y: 10 } });
  for (const ch of '0730') { await p.keyboard.type(ch); await p.waitForTimeout(120); }
  const tmSt = await p.evaluate(() => { const i = document.querySelector('.ub-plan input[type=time]'); return { v: i.value, dis: i.disabled, foc: document.activeElement === i }; });
  await until(() => sent('PUT', '/api/account/backup/settings').length >= 1); await p.waitForTimeout(1000);
  ok(tmSt.v === '07:30' && !tmSt.dis && tmSt.foc && JSON.stringify(sent('PUT', '/api/account/backup/settings').map(c => c.body)) === JSON.stringify([{ time: '07:30' }]),
    'Backup: Uhrzeit per Tastatur „0730“: Feld bleibt bedienbar, gespeichert wird einmal {time: "07:30"}', { tmSt, puts: sent('PUT', '/api/account/backup/settings').map(c => c.body) });
  calls.length = 0; await p.focus('.ub-plan input[type=number]');
  for (let i = 0; i < 3; i++) { await p.keyboard.press('ArrowUp'); await p.waitForTimeout(100); }
  await until(() => sent('PUT', '/api/account/backup/settings').length >= 1); await p.waitForTimeout(1000);
  ok(await p.inputValue('.ub-plan input[type=number]') === '17' && JSON.stringify(sent('PUT', '/api/account/backup/settings').map(c => c.body)) === JSON.stringify([{ keep: 17 }]),
    'Backup: „Backups behalten“ dreimal Pfeil hoch (14 -> 17): einmal {keep: 17}', { v: await p.inputValue('.ub-plan input[type=number]'), puts: sent('PUT', '/api/account/backup/settings').map(c => c.body) });
  // Ausstehendes geht nicht verloren: Feld verlassen schickt sofort; ein Zeitplanwechsel direkt nach der Eingabe schickt erst die
  // Uhrzeit, und der neu aufgebaute Bereich zeigt sie (Attrappe mit Zustand: PUT setzt, GET liefert)
  M['PUT /api/account/backup/settings'] = body => Object.assign(bk, body);
  calls.length = 0;
  await p.click('.ub-plan input[type=time]', { position: { x: 12, y: 10 } });
  for (const ch of '1045') { await p.keyboard.type(ch); await p.waitForTimeout(60); }
  await p.focus('.ub-plan input[type=number]'); await p.waitForTimeout(250);          // Feld verlassen (Tab wechselt erst zwischen Stunde und Minute)
  ok(JSON.stringify(sent('PUT', '/api/account/backup/settings').map(c => c.body)) === JSON.stringify([{ time: '10:45' }]), 'Backup: Uhrzeit verlassen speichert sofort, nicht erst nach der Wartezeit', sent('PUT', '/api/account/backup/settings').map(c => c.body));
  calls.length = 0;
  await p.click('.ub-plan input[type=time]', { position: { x: 12, y: 10 } });
  for (const ch of '1130') { await p.keyboard.type(ch); await p.waitForTimeout(60); }
  await p.evaluate(() => { const s = document.querySelector('.ub-plan select'); s.value = 'daily'; s.dispatchEvent(new Event('change')); });   // ohne Fokuswechsel
  await until(() => sent('PUT', '/api/account/backup/settings').length >= 2); await p.waitForTimeout(1200);
  ok(JSON.stringify(sent('PUT', '/api/account/backup/settings').map(c => c.body)) === JSON.stringify([{ time: '11:30' }, { schedule: 'daily' }]) && await p.inputValue('.ub-plan input[type=time]') === '11:30',
    'Backup: Zeitplanwechsel direkt nach der Uhrzeit: erst {time}, dann {schedule}; neu aufgebaut steht die neue Uhrzeit da', { puts: sent('PUT', '/api/account/backup/settings').map(c => c.body), v: await p.inputValue('.ub-plan input[type=time]') });
  M['PUT /api/account/backup/settings'] = {}; Object.assign(bk, { schedule: 'weekly', time: '03:00' }); await open('backup');
  // Schalter
  calls.length = 0; await p.locator('.ub-cat').nth(3).click(); await until(() => sent('PUT', '/api/account/backup/settings').length);
  const sv = await until(async () => /Gespeichert/.test(await text('.ub-g-content .sp-card-m')), 3000);
  ok(JSON.stringify(sent('PUT', '/api/account/backup/settings')[0].body) === JSON.stringify({ cats: { trash: true } }) && sv, 'Backup: Schalter „Papierkorb“ speichert sofort {cats: {trash: true}}, „Gespeichert“', { b: sent('PUT', '/api/account/backup/settings')[0].body, t: await text('.ub-g-content') });
  calls.length = 0; await p.locator('.ub-g-exclude select').selectOption('5'); await until(() => sent('PUT', '/api/account/backup/settings').length);
  ok(JSON.stringify(sent('PUT', '/api/account/backup/settings')[0].body) === JSON.stringify({ exclude: [5] }) && /Reisen/.test(await text('.ub-g-exclude')), 'Backup: Seite ausschließen speichert sofort {exclude: [5]}');
  // Rueckfragen (HK.ask): Ziel trennen, Schluessel entfernen
  M['DELETE /api/account/backup/target'] = {}; calls.length = 0;
  await p.locator('.ub-target .btn-danger').click(); ok(await p.locator('.hk-ask').isVisible() && /Ziel trennen\?/.test(await text('.hk-ask-t')), 'Backup: „Trennen“ fragt nach (Ziel trennen?)');
  await p.locator('.hk-ask .btn', { hasText: 'Abbrechen' }).click(); await p.waitForTimeout(300);
  ok(sent('DELETE', /backup\/target/).length === 0, 'Backup: Abbrechen sendet nichts');
  await p.locator('.ub-target .btn-danger').click(); await p.locator('.hk-ask .btn-destr').click(); await until(() => sent('DELETE', /backup\/target/).length);
  ok(sent('DELETE', '/api/account/backup/target').length === 1, 'Backup: nach Bestätigen DELETE /api/account/backup/target');
  M['DELETE /api/account/backup/key/' + encodeURIComponent(XSS)] = {};
  await p.locator('.ub-keys li .ub-sm').click(); ok(/Schlüssel entfernen\?/.test(await text('.hk-ask-t')), 'Backup: Schlüssel entfernen fragt nach');
  await p.locator('.hk-ask .btn', { hasText: 'Abbrechen' }).click();
  // Einspielen
  M['POST /api/account/backup/restore/upload'] = { token: 'up1' }; M['POST /api/account/backup/restore'] = { pages: 3, files: 1 };
  await p.locator('.ub-g-restore input[type=file]').setInputFiles({ name: 'b.age', mimeType: 'application/octet-stream', buffer: Buffer.from('x') });
  await p.locator('.ub-g-restore textarea').fill('AGE-SECRET-KEY-1XYZ'); await p.locator('.ub-g-restore label.sp-row').nth(1).click();   // Papierkorb mit einspielen
  await p.locator('.ub-g-restore .sp-card-f .btn-primary').click(); await until(() => sent('POST', '/api/account/backup/restore').length);
  ok(JSON.stringify(sent('POST', '/api/account/backup/restore')[0].body) === JSON.stringify({ key: 'AGE-SECRET-KEY-1XYZ', folder: true, trash: true, tasks: false, bookmarks: false, contacts: false, token: 'up1' }), 'Backup: Einspielen schickt Schlüssel, Auswahl und Upload-Kennung', sent('POST', '/api/account/backup/restore')[0].body);
  ok(await until(async () => /Eingespielt: 3 Seiten, 1 Dateien/.test(await text('.ub-g-restore .sp-card-m')), 3000), 'Backup: Rückmeldung „Eingespielt: 3 Seiten, 1 Dateien.“');
  // laufendes Backup / Fehler: Statuskarte
  bk = BK({ target: { kind: 'webdav', address: 'https://dav.example.org', user: '', folder: 'x', flow: false, allowed: true }, keys: [{ short: 'a', fp: 'f' }], ready: true, runs: [{ started: NOW - 60, finished: NOW - 30, ok: false, size: 0, step: '', error: 'Ziel nicht erreichbar' }] });
  await open('backup');
  ok(await p.evaluate(() => [...document.querySelectorAll('.ub-g-status li .sp-tag')].map(t => t.textContent).join() === 'fehlgeschlagen'), 'Backup: fehlgeschlagener Lauf trägt das Etikett „fehlgeschlagen“');
  ok(/Das letzte Backup ist fehlgeschlagen/.test(await text('.ub-state')) && /Fehler/.test(await text('.ub-state .sp-tag')) && /Ziel nicht erreichbar/.test(await text('.ub-state')), 'Backup: Fehlerfall: Statuskarte „Das letzte Backup ist fehlgeschlagen · Fehler“ mit dem Grund');
  bk = BK({ allowed: false }); await open('backup');
  ok(/abgeschaltet/.test(await text('#hk-pane-backup .ub')), 'Backup: vom Admin abgeschaltet: Hinweis statt Bereich');
  for (const k of Object.keys(M)) delete M[k];
  await open('backup'); ok(await p.locator('#hk-pane-backup h3').isVisible(), 'Backup: mit dem echten Server lädt der Bereich');

  // ============================================================================================ schmal
  await p.setViewportSize({ width: 390, height: 844 }); await open('access'); await p.waitForTimeout(300);
  ok(await p.evaluate(() => { const b = document.querySelector('.hk-dlg-body.navved'); return b.scrollWidth - b.clientWidth <= 1; }), 'Handy (390 px): API & Zugriffe ohne waagrechtes Scrollen');
  await open('apps'); ok(await p.evaluate(() => { const b = document.querySelector('.hk-dlg-body.navved'); return b.scrollWidth - b.clientWidth <= 1; }), 'Handy (390 px): Apps & Geräte ohne waagrechtes Scrollen');
  await open('backup'); ok(await p.evaluate(() => { const b = document.querySelector('.hk-dlg-body.navved'); return b.scrollWidth - b.clientWidth <= 1; }), 'Handy (390 px): Mein Backup ohne waagrechtes Scrollen');
  await open('services'); ok(await p.evaluate(() => { const b = document.querySelector('.hk-dlg-body.navved'); return b.scrollWidth - b.clientWidth <= 1 && getComputedStyle(document.querySelector('.sp-svcgrid')).gridTemplateColumns.split(' ').length === 1; }), 'Handy (390 px): Verbundene Dienste einspaltig ohne waagrechtes Scrollen');

  await b.close();
  ok(errs.length === 0, 'keine Skriptfehler auf der Seite', errs);
  console.log(fails ? 'FEHLER: ' + fails + ' von ' + n : 'ALLES GRUEN (' + n + ')');
  process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
