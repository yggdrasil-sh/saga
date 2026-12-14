// Saga 3683 - "Heute" als Regal (static/regal.js, static/regal.css, Wahl je Konto GET/PUT /api/account/today):
// - Klassisch ist Voreinstellung und bleibt unveraendert (Regal-Teile unsichtbar); Umschalten ohne Neuladen; Wahl bleibt nach
//   neuer Anmeldung (Klasse schon im ersten HTML); ungueltige Wahl -> 400.
// - Regal: Reihenfolge wie die Kacheln (Favoriten, dann Kategorien), Gruppen mit Etikett, Favoriten mit Lesebaendchen, gestoerter
//   Dienst kippt mit Schild und aria-label "antwortet nicht", Lesezeichen mit leerem Ring, Farbe aus den neun Toenen stabil,
//   jedes Buch ein echter Link; Satz zum Tag (Wetter, gestoerte Dienste, Aufgaben); Fenster (Tageszeit + Wetter der
//   Open-Meteo-Attrappe, Ort wie der Wetter-Baustein); Tisch: Blaetter, Zettel "Heute faellig" (Abhaken wie Klassisch), Foto
//   "Heute vor einem Jahr" aus der Immich-Attrappe; "+" und "Regal einraeumen" fuehren zu den Lesezeichen.
// - Tastatur: Tab erreicht die Buecher, Fokus hebt das Buch; 1-9 oeffnen in beiden Ansichten dieselben Dienste.
// - "Bewegung reduzieren": nichts hebt sich. Schmal (390 px): mehrere Boeden, kein waagrechter Ueberlauf, keine Lampe.
// - Leere Zustaende (Konto rg-leer): keine Dienste, keine Aufgaben, kein Immich, kein Wetter. Kontraste hell und dunkel.
// Richtet sich selbst ein: tests/regal_setup.py (--setup/--teardown). Status echt: Server mit STATUS_INTERVAL=3 CACHE_TTL=2
// (tools/testumgebung/innen.sh). Env: SAGA_BASE, PY (python), SHOTS=/ordner (Bilder), IMMICH_PORT (Standard 18283 = IMMICH_URL).
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const { execFileSync } = require('child_process');
const http = require('http'), zlib = require('zlib'), path = require('path'), fs = require('fs');
const I18N = path.join(__dirname, '..', 'saga', 'i18n');
const KICK = ['de', 'en', 'es', 'ru', 'th'].map((l) => JSON.parse(fs.readFileSync(path.join(I18N, l + '.json'), 'utf8'))['Zuletzt geöffnet'] || 'Zuletzt geöffnet');
const E = process.env, BASE = E.SAGA_BASE || 'http://127.0.0.1:8099', PY = E.PY || 'python', HERE = __dirname;
const IMMICH_PORT = +(E.IMMICH_PORT || 18283), KEY = 'TestKey_rg3683';
const R = [];
const ok = (n, c, x) => { R.push([n, !!c]); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' ' + JSON.stringify(x === undefined ? '' : x).slice(0, 700))); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn, ms) => { const t0 = Date.now(); for (;;) { const v = await fn(); if (v || Date.now() - t0 > (ms || 8000)) return v; await sleep(150); } };
const py = (...a) => JSON.parse(execFileSync(PY, [path.join(HERE, 'regal_setup.py'), ...a], { env: E, encoding: 'utf8' }).trim().split('\n').pop());
const errs = [];
const CONTRAST = `(() => { const rgb = (c) => { const m = String(c).match(/[\\d.]+/g).map(Number); return /^color\\(/.test(c) ? m.slice(0, 3).map((v) => v * 255) : m.slice(0, 3); };
  const lum = (c) => { const v = rgb(c).map((x) => { x /= 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); }); return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]; };
  return (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); }; })()`;

// --- Attrappen: Open-Meteo (Regen, 4,2 Grad) und Immich (ein Foto von heute vor einem Jahr) --------------------------------
const WX = { hits: 0 };
const wxSrv = http.createServer((q, s) => {
  const u = new URL(q.url, 'http://x');
  if (u.pathname !== '/v1/forecast') { s.writeHead(404); s.end('{}'); return; }
  WX.hits++;
  const d = new Date(), days = [...Array(8)].map((_, i) => new Date(d.getTime() + i * 86400000).toISOString().slice(0, 10));
  s.writeHead(200, { 'Content-Type': 'application/json' });
  s.end(JSON.stringify({ current: { temperature_2m: 4.2, weather_code: 61, wind_speed_10m: 12 },
    daily: { time: days, weather_code: days.map(() => 61), temperature_2m_max: days.map(() => 6), temperature_2m_min: days.map(() => 1),
      precipitation_probability_max: days.map(() => 80) } }));
});
function crc32(b) { let c, crc = 0xffffffff; for (let n = 0; n < b.length; n++) { c = (crc ^ b[n]) & 0xff; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; crc = (crc >>> 8) ^ c; } return (crc ^ 0xffffffff) >>> 0; }
function png(w, h) {             // kleines Bild (Himmel, Meer, Sand) ohne Abhaengigkeiten
  const raw = Buffer.alloc((w * 3 + 1) * h);
  for (let y = 0; y < h; y++) { raw[y * (w * 3 + 1)] = 0; for (let x = 0; x < w; x++) { const o = y * (w * 3 + 1) + 1 + x * 3;
    const c = y < h * 0.5 ? [169, 203, 220] : y < h * 0.75 ? [63, 126, 163] : [220, 200, 145]; raw[o] = c[0]; raw[o + 1] = c[1]; raw[o + 2] = c[2]; } }
  const chunk = (t, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const td = Buffer.concat([Buffer.from(t), d]); const cr = Buffer.alloc(4); cr.writeUInt32BE(crc32(td)); return Buffer.concat([l, td, cr]); };
  const ih = Buffer.alloc(13); ih.writeUInt32BE(w, 0); ih.writeUInt32BE(h, 4); ih[8] = 8; ih[9] = 2;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ih), chunk('IDAT', zlib.deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
const IM = { seen: [] }, PHOTO = '44444444-4444-4444-4444-444444444444', PNG = png(160, 112);
const imSrv = http.createServer((q, s) => {
  let b = ''; q.on('data', (x) => { b += x; }); q.on('end', () => {
    if (q.headers['x-api-key'] !== KEY) { s.writeHead(401, { 'Content-Type': 'application/json' }); s.end('{"message":"Invalid API key"}'); return; }
    const u = new URL(q.url, 'http://x');
    if (u.pathname === '/api/users/me') { s.writeHead(200, { 'Content-Type': 'application/json' }); s.end('{"name":"Test","email":"test@example.org"}'); return; }
    if (u.pathname === '/api/search/metadata') {
      const body = JSON.parse(b || '{}'); IM.seen.push(body);
      const items = body.takenAfter ? [{ id: PHOTO, originalFileName: 'strand.png', originalMimeType: 'image/png' }] : [];
      s.writeHead(200, { 'Content-Type': 'application/json' }); s.end(JSON.stringify({ albums: {}, assets: { items, nextPage: null } })); return;
    }
    if (u.pathname === `/api/assets/${PHOTO}/thumbnail`) { s.writeHead(200, { 'Content-Type': 'image/png' }); s.end(PNG); return; }
    s.writeHead(404); s.end('{}');
  });
});

async function login(br, u, pw, opts) {
  opts = opts || {};
  const ctx = await br.newContext({ viewport: opts.viewport || { width: 1440, height: 900 }, locale: 'de-DE', timezoneId: 'Europe/Berlin',
    reducedMotion: opts.reduced ? 'reduce' : 'no-preference', isMobile: !!opts.mobile, hasTouch: !!opts.mobile });
  await ctx.addInitScript(() => {      // Lage von "Auf dem Tisch" ab DOMContentLoaded mitschreiben (Sprung beim Laden); #h=NN stellt die Stunde
    const m = /[#&]h=(\d+)/.exec(location.hash); if (m) { const h = +m[1]; Date.prototype.getHours = function () { return h; }; }
    document.addEventListener('DOMContentLoaded', () => { const t0 = performance.now(), v = window.__jump = [];
      (function tick() { const e = document.getElementById('rg-tisch'); if (e && e.getClientRects().length) v.push(Math.round(e.getBoundingClientRect().top + scrollY));
        if (performance.now() - t0 < 4000) requestAnimationFrame(tick); })(); });
  });
  if (opts.theme) await ctx.addInitScript((t) => { try { localStorage.setItem('hk-theme', t); } catch (e) { /* egal */ } }, opts.theme);
  if (opts.recent) await ctx.addInitScript((ids) => { try { if (!localStorage.getItem('hk-pg-recent')) localStorage.setItem('hk-pg-recent', JSON.stringify(ids)); } catch (e) { /* egal */ } }, opts.recent);
  await ctx.route(/https:\/\/[a-z]+\.example\.org\//, (r) => r.fulfill({ contentType: 'text/html', body: '<title>extern</title>ok' }));
  const p = await ctx.newPage(); p.on('pageerror', (e) => { errs.push(e.message); console.log('[err]', e.message); });
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', u); await p.fill('input[name=password]', pw);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  return { ctx, p };
}
const api = (p, m, u, b) => p.evaluate(([m, u, b]) => fetch(u, { method: m, credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-Saga': '1' },
  body: b ? JSON.stringify(b) : undefined }).then((r) => r.text().then((t) => { let d = null; try { d = JSON.parse(t); } catch (e) { d = t; } return { s: r.status, d }; })), [m, u, b]);
async function shot(p, name) {
  if (!E.SHOTS) return;
  await p.evaluate(() => { const a = document.activeElement; if (a && a.blur) a.blur(); window.scrollTo(0, 0); });
  await p.mouse.move(1, 1); await p.waitForTimeout(400);
  await p.screenshot({ path: path.join(E.SHOTS, name + '.png'), fullPage: true });
}
const books = (p) => p.evaluate(() => [...document.querySelectorAll('#rg-shelf a.rg-book')].map((a) => ({
  name: a.querySelector('.rg-t').textContent, aria: a.getAttribute('aria-label'), href: a.getAttribute('href'), target: a.target,
  cls: a.className, gem: a.querySelector('.rg-gem').className, rib: !!a.querySelector('.rg-rib'), keys: a.getAttribute('aria-keyshortcuts'),
  sign: (() => { const s = a.querySelector('.rg-sign'); return s && getComputedStyle(s).display !== 'none' ? s.textContent : null; })(),
  tf: getComputedStyle(a).transform })));
const vis = (p, sel) => p.evaluate((s) => { const e = document.querySelector(s); return !!e && e.getClientRects().length > 0 && getComputedStyle(e).display !== 'none'; }, sel);

(async () => {
  await new Promise((r) => wxSrv.listen(0, '127.0.0.1', r));
  await new Promise((r) => imSrv.listen(IMMICH_PORT, '127.0.0.1', r));
  const S = py('--setup', String(wxSrv.address().port));
  await sleep(5600);                                   // Einstellungen sind im Server 5 s zwischengespeichert
  const br = await chromium.launch(E.PW_CHANNEL ? { channel: E.PW_CHANNEL } : {});
  try {
    const { ctx, p } = await login(br, S.anna, S.pw, { theme: 'dark' });
    // Testdaten im Browser: zwei Seiten (zuletzt geoeffnet), eine Seite mit Wetter-Baustein, Immich verbinden
    const pg1 = (await api(p, 'POST', '/api/notes', { title: 'Sommerfest planen' })).d.id;
    const pg2 = (await api(p, 'POST', '/api/notes', { title: 'Einkaufsliste' })).d.id;
    const wxp = (await api(p, 'POST', '/api/notes', { title: 'Wetter' })).d.id;
    const wsave = await api(p, 'PATCH', '/api/notes/' + wxp, { format: 'blocks', body: JSON.stringify({ blocks: [{ type: 'widget',
      data: { v: 1, kind: 'weather', cfg: { place: 'Teststadt', lat: 53.55, lon: 9.99, units: 'metric', days: 3 } } }] }) });
    ok('Wetter-Baustein gespeichert', wsave.s === 200, wsave);
    const im = await api(p, 'POST', '/api/settings/immich', { url: 'http://127.0.0.1:' + IMMICH_PORT, apikey: KEY });
    ok('Immich-Attrappe verbunden', im.s === 200, im);
    await p.evaluate((ids) => localStorage.setItem('hk-pg-recent', JSON.stringify(ids)), [pg2, pg1]);
    // Status der Dienste abwarten (Pruefung alle 3 s)
    const st = await until(async () => { const r = await api(p, 'GET', '/api/status'); const v = Object.values(r.d || {}).map((x) => x.state);
      return v.includes('down') && v.filter((x) => x === 'up').length >= 2 ? r.d : null; }, 30000);
    ok('Status: zwei erreichbar, einer gestoert', !!st, st);

    // --- Voreinstellung Klassisch, unveraendert ---------------------------------------------------------------------------
    await p.goto(BASE + '/dashboard'); await p.waitForTimeout(1500);
    const c0 = await p.evaluate(() => ({ regal: document.body.classList.contains('hz-regal'),
      pressed: [...document.querySelectorAll('#hz-view .hz-view-b')].map((b) => b.dataset.view + '=' + b.getAttribute('aria-pressed')),
      rgVisible: [...document.querySelectorAll('.rg-only')].filter((e) => e.getClientRects().length).length,
      tiles: [...document.querySelectorAll('.cats .tw .nm')].map((x) => x.textContent), recent: !!document.querySelector('#hz-recent').getClientRects().length }));
    ok('Voreinstellung Klassisch (Knopf gedrueckt, keine Regal-Teile sichtbar)', !c0.regal && c0.pressed.join() === 'classic=true,regal=false' && c0.rgVisible === 0, c0);
    ok('Klassisch: Kacheln und "Weitermachen" wie bisher', c0.tiles.length === 6 && c0.recent, c0);
    ok('GET /api/account/today = classic', (await api(p, 'GET', '/api/account/today')).d.view === 'classic');
    ok('PUT /api/account/today mit Unsinn -> 400', (await api(p, 'PUT', '/api/account/today', { view: 'chronik' })).s === 400);
    // Ziffer 5 in Klassisch (zum Vergleich mit dem Regal)
    await p.evaluate(() => document.activeElement && document.activeElement.blur());
    const [pc5] = await Promise.all([ctx.waitForEvent('page'), p.keyboard.press('5')]);
    await pc5.waitForLoadState('domcontentloaded').catch(() => {}); const url5c = pc5.url(); await pc5.close();

    // --- Umschalten ohne Neuladen -----------------------------------------------------------------------------------------
    await p.evaluate(() => { window.__still = 1; });
    await p.click('#hz-view .hz-view-b[data-view="regal"]');
    await until(() => p.evaluate(() => document.querySelectorAll('#rg-shelf a.rg-book').length > 0), 4000);
    await p.waitForTimeout(1200);
    const sw = await p.evaluate(() => ({ still: window.__still === 1, regal: document.body.classList.contains('hz-regal'),
      pressed: document.querySelector('#hz-view [data-view="regal"]').getAttribute('aria-pressed'),
      cats: getComputedStyle(document.querySelector('.cats')).display, recent: getComputedStyle(document.getElementById('hz-recent')).display }));
    ok('Umschalten auf Regal ohne Neuladen', sw.still && sw.regal && sw.pressed === 'true', sw);
    ok('Regal: klassische Kacheln und "Weitermachen" ausgeblendet', sw.cats === 'none' && sw.recent === 'none', sw);
    ok('Wahl gespeichert (GET = regal)', await until(async () => (await api(p, 'GET', '/api/account/today')).d.view === 'regal', 3000));

    // --- Buecher -----------------------------------------------------------------------------------------------------------
    const B = await books(p);
    const names = B.map((b) => b.name);
    ok('Reihenfolge: Favoriten, dann Kategorien (wie die Kacheln)', names.join() === 'Fotos,Archiv,Elternportal,Wetterkarte,Drucker,Router' && names.join() === c0.tiles.join(), { names, tiles: c0.tiles });
    const groups = await p.evaluate(() => [...document.querySelectorAll('#rg-shelf .rg-group:not(.rg-end)')].map((g) => ({
      label: g.querySelector('.rg-label').textContent, aria: g.querySelector('ul').getAttribute('aria-label'), n: g.querySelectorAll('a.rg-book').length })));
    ok('Gruppen mit Etikett: Favoriten, Familie, Freizeit, Haus', groups.map((g) => g.label + ':' + g.n).join() === 'Favoriten:2,Familie:1,Freizeit:1,Haus:2'
      && groups.every((g) => g.aria === g.label), groups);
    ok('Favoriten tragen ein Lesebaendchen (und "Favorit" im aria-label)', B[0].rib && B[1].rib && !B.slice(2).some((b) => b.rib)
      && /, Favorit$/.test(B[0].aria) && !/Favorit/.test(B[2].aria), B.map((b) => [b.name, b.rib, b.aria]));
    const by = Object.fromEntries(B.map((b) => [b.name, b]));
    ok('Gestoert: Archiv kippt (Klasse, Drehung) und traegt das Schild', /\bis-down\b/.test(by.Archiv.cls) && by.Archiv.sign === 'antwortet nicht'
      && by.Archiv.tf !== 'none', by.Archiv);
    ok('Gestoert: aria-label "Archiv, antwortet nicht, Favorit"', by.Archiv.aria === 'Archiv, antwortet nicht, Favorit', by.Archiv.aria);
    ok('Erreichbar: gruener Punkt, aria-label in Worten', /is-up/.test(by.Fotos.gem) && by.Fotos.aria === 'Fotos, erreichbar, Favorit' && /is-up/.test(by.Router.gem), [by.Fotos, by.Router]);
    ok('Lesezeichen: leerer Ring, "Lesezeichen ohne Prüfung"', /is-own/.test(by.Elternportal.gem) && by.Elternportal.aria === 'Elternportal, Lesezeichen ohne Prüfung', by.Elternportal);
    ok('Dienst ohne Pruefung: Ring, "ohne Prüfung"', /is-none/.test(by.Drucker.gem) && by.Drucker.aria === 'Drucker, ohne Prüfung', by.Drucker);
    ok('Nur der gestoerte Dienst zeigt ein Schild', B.filter((b) => b.sign).length === 1);
    const rows = await p.evaluate(() => { const t = (e) => Math.round(e.getBoundingClientRect().top); const s = [...document.querySelectorAll('#rg-shelf .rg-slot')];
      const r = (q) => document.querySelector(q).getBoundingClientRect(), add = r('#rg-shelf .rg-add'), lp = r('.rg-lamp');
      return { books: new Set(s.map(t)).size, end: t(document.querySelector('#rg-shelf .rg-end')), first: s.length ? t(s[0]) : null, endW: Math.round(r('#rg-shelf .rg-end').width),
        lamp: getComputedStyle(document.querySelector('.rg-lamp')).display, overlap: lp.width > 0 && lp.left < add.right,
        glow: (() => { const g = getComputedStyle(document.querySelector('.rg-lamp'), '::before'), sh = r('#rg-shelf'), w = parseFloat(g.width), c = lp.left + lp.width / 2;
          return { inside: c - w / 2 >= sh.left - 0.5 && c + w / 2 <= sh.right + 0.5, w }; })(), shadow: getComputedStyle(document.getElementById('rg-shelf')).boxShadow }; });
    ok('Breit: ein Boden, "+" und Lampe stehen mit darauf (ohne Ueberlappung)', rows.books === 1 && rows.end === rows.first && rows.lamp !== 'none' && !rows.overlap, rows);
    ok('Lampenschein bleibt im Regal (keine harte Kante am Spaltenrand), kein Kasten um das Regal', rows.glow.inside && rows.shadow === 'none', rows);
    ok('Jedes Buch ein echter Link (neuer Tab) mit Ziffer 1-9', B.every((b, i) => /^https?:\/\//.test(b.href) && b.target === '_blank' && b.keys === String(i + 1)), B);
    const PAL = /\brg-c-(gray|brown|orange|yellow|green|blue|purple|pink|red)\b/;
    ok('Farbe aus den neun Palettenfarben', B.every((b) => PAL.test(b.cls)), B.map((b) => b.cls));
    const inline = await p.evaluate(() => [...document.querySelectorAll('#heute [style]')].map((e) => e.className));
    ok('keine Inline-Styles im Regal', !inline.length, inline);

    // --- Satz, Fenster, Tisch ----------------------------------------------------------------------------------------------
    const top = await p.evaluate(() => ({ say: document.getElementById('rg-say').textContent,
      greetFont: getComputedStyle(document.getElementById('hz-greet')).fontFamily,
      pane: document.getElementById('rg-win-pane').className, imgs: [...document.querySelectorAll('#rg-win-pane img')].map((i) => i.getAttribute('src').replace(/^.*\//, '')),
      cap: document.getElementById('rg-win-cap').classList.contains('is-off') ? null : document.getElementById('rg-win-cap').textContent, hour: new Date().getHours(),
      cat: (() => { const c = document.querySelector('#rg-win-pane img.rg-win-cat'), pn = document.getElementById('rg-win-pane'); if (!c) return null;
        const r = c.getBoundingClientRect(), q = pn.getBoundingClientRect(), b = parseFloat(getComputedStyle(pn).borderBottomWidth);
        return { w: c.naturalWidth, onSill: Math.abs(r.bottom - (q.bottom - b)) <= 1, right: r.left > q.left + q.width / 2, z: getComputedStyle(c).zIndex }; })(),
      view: Math.round(document.getElementById('hz-view').getBoundingClientRect().bottom), win: Math.round(document.getElementById('rg-win-pane').getBoundingClientRect().top) }));
    const tod = top.hour >= 7 && top.hour < 17 ? 'tag' : (top.hour >= 17 && top.hour < 21) || (top.hour >= 5 && top.hour < 7) ? 'abend' : 'nacht';
    ok('Begruessung in Serifenschrift (Fraunces)', /Fraunces/.test(top.greetFont), top.greetFont);
    ok('Satz: Wetter, gestoerter Dienst, Aufgaben', top.say.indexOf('Draußen: Regen bei 4 °C.') >= 0 && top.say.indexOf('Nur Archiv antwortet gerade nicht.') >= 0
      && top.say.indexOf('2 Aufgaben warten heute auf dich.') >= 0, top.say);
    ok('Fenster: Tageszeit nach der Uhr (' + tod + ') und Regen', top.pane === 'rg-win-pane is-' + tod && top.imgs[0] === 'fenster-' + tod + '.svg'
      && top.imgs.includes('wetter-regen.svg') && top.imgs.includes('wetter-wolken.svg') && !top.imgs.includes('wetter-sonne.svg'), top);
    ok('Fenster: Katze sitzt rechts auf dem Sims (eigene Zeichnung)', !!top.cat && top.cat.w > 0 && top.cat.onSill && top.cat.right && top.imgs.includes('katze.svg'), top.cat);
    ok('Umschalter beruehrt das Fenster nicht (Abstand >= 8 px)', top.win - top.view >= 8, { view: top.view, win: top.win });
    ok('Fenster: Ort, Temperatur, Wetter und Quelle', !!top.cap && top.cap.indexOf('Teststadt · 4 °C · Regen') === 0 && /Open-Meteo/.test(top.cap), top.cap);
    ok('Wetter vom Server geholt (Attrappe)', WX.hits >= 1, WX);
    await until(() => p.evaluate(() => { const i = document.querySelector('.rg-photo img'); return !!i && i.complete && i.naturalWidth > 0; }), 6000);
    const tisch = await p.evaluate(() => ({ sheets: [...document.querySelectorAll('#rg-table a.rg-sheet')].map((a) => [a.querySelector('.rg-sheet-t').textContent, a.getAttribute('href')]),
      note: [...document.querySelectorAll('.rg-note li')].map((l) => l.textContent), head: (document.querySelector('.rg-note h3') || {}).textContent,
      photo: (() => { const f = document.querySelector('.rg-photo'); return f ? { cap: f.querySelector('figcaption').textContent, alt: f.querySelector('img').alt, w: f.querySelector('img').naturalWidth } : null; })() }));
    ok('Tisch: zuletzt geoeffnete Seiten als Blaetter (Reihenfolge)', tisch.sheets.length === 2 && tisch.sheets[0][0] === 'Einkaufsliste' && tisch.sheets[1][1] === '/notes#' + pg1, tisch.sheets);
    ok('Zettel "Heute fällig": ueberfaellig + heute, nicht spaeter', tisch.head === 'Heute fällig' && tisch.note.length === 2 && tisch.note.some((t) => t === 'Überfällig: Blumen giessen')
      && tisch.note.some((t) => t === 'Paket abholen') && !tisch.note.some((t) => /Fenster/.test(t)), tisch.note);
    const flow = await p.evaluate(() => { const o = document.querySelector('.rg-note .rg-over'); if (!o) return null; const t = o.parentNode.querySelector('.rg-note-t');
      const a = o.getBoundingClientRect(), b = t.getClientRects()[0]; return { same: Math.abs(a.bottom - b.bottom) <= 3 && b.left > a.right - 1, disp: getComputedStyle(o.parentNode).display }; });
    ok('Zettel: "Überfällig:" und Text als ein Fliesstext (eine Zeile beginnt mit beidem)', !!flow && flow.same && flow.disp !== 'flex', flow);
    const kick = await p.evaluate((K) => { const e = document.querySelector('.rg-sheet .rg-sheet-k'), old = e.textContent;
      e.textContent = 'X'; const h1 = e.getBoundingClientRect().height;                 // Hoehe einer Zeile
      const r = K.map((k) => { e.textContent = k; const h = e.getBoundingClientRect().height; return [k, h <= h1 + 1 && e.scrollWidth <= e.clientWidth + 0.5, h, h1, e.scrollWidth, e.clientWidth]; });
      e.textContent = old; return r; }, KICK);
    ok('Blatt: "Zuletzt geöffnet" einzeilig in de, en, es, ru, th', kick.every((k) => k[1]), kick);
    // dasselbe bei der Mindestbreite des Blatts (schmalste Lage), mit 6 px Reserve (andere Systeme setzen breiter)
    const kmin = await p.evaluate((K) => { const sh = document.querySelector('.rg-sheet'), e = sh.querySelector('.rg-sheet-k'), old = e.textContent;
      sh.style.flex = '0 0 auto'; sh.style.width = getComputedStyle(sh).minWidth;      // nur im Test: Blatt auf die Mindestbreite zwingen
      e.textContent = 'X'; const h1 = e.getBoundingClientRect().height;
      const r = K.map((k) => { e.textContent = k; const h = e.getBoundingClientRect().height, rg = document.createRange(); rg.selectNodeContents(e);
        const tw = rg.getBoundingClientRect().width;                                     // Breite des Textes selbst (scrollWidth ist hier nie kleiner als die Box)
        return [k, h <= h1 + 1 && e.scrollWidth <= e.clientWidth + 0.5 && tw <= e.clientWidth - 6, Math.round(tw), e.clientWidth]; });
      const w = Math.round(sh.offsetWidth); e.textContent = old; sh.removeAttribute('style'); return { w, r }; }, KICK);
    ok('Blatt bei Mindestbreite (' + kmin.w + ' px): "Zuletzt geöffnet" passt in allen 5 Sprachen mit Reserve', kmin.r.every((k) => k[1]), kmin);
    await p.keyboard.press('Shift'); await p.focus('.rg-note input');
    const ring = await p.evaluate((CS) => { const C = eval(CS), i = document.querySelector('.rg-note input'), n = i.closest('.rg-note');   // eslint-disable-line no-eval
      return { fv: i.matches(':focus-visible'), style: getComputedStyle(i).outlineStyle, c: C(getComputedStyle(i).outlineColor, getComputedStyle(n).backgroundColor) }; }, CONTRAST);
    ok('Zettel: Fokusring sichtbar, Kontrast zum Papier >= 3:1 (dunkel)', ring.fv && ring.style !== 'none' && ring.c >= 3, ring);
    await p.evaluate(() => document.activeElement.blur());
    ok('Foto "Heute vor einem Jahr" aus Immich', !!tisch.photo && tisch.photo.cap === 'Heute vor einem Jahr' && tisch.photo.w > 0 && !!tisch.photo.alt, tisch.photo);
    const y = new Date(); y.setFullYear(y.getFullYear() - 1);
    const ys = y.getFullYear() + '-' + String(y.getMonth() + 1).padStart(2, '0') + '-' + String(y.getDate()).padStart(2, '0');
    const mid = await p.evaluate(() => { const t = new Date(); return new Date(t.getFullYear() - 1, t.getMonth(), t.getDate()).toISOString(); });
    ok('Immich: Suche nach genau dem Tag vor einem Jahr (' + ys + ', Tagesgrenzen in der Zeit des Browsers)', IM.seen.some((b) => b.takenAfter === mid && b.type === 'IMAGE'
      && Date.parse(b.takenBefore) - Date.parse(b.takenAfter) === 86400000), { mid, seen: IM.seen });
    ok('Immich: Zeitverschiebung ausserhalb des Bereichs -> 400', (await api(p, 'GET', '/api/immich/year-ago?day=2026-12-14&tzo=5000')).s === 400);
    ok('Immich: Tag am Kalenderanfang mit Zeitverschiebung -> 400 (kein 500)', (await api(p, 'GET', '/api/immich/year-ago?day=0002-01-01&tzo=-60')).s === 400);
    await shot(p, '3683-dunkel');

    // Abhaken auf dem Zettel wie in der Aufgabenliste
    await p.click('.rg-note li:has-text("Paket abholen") input');
    const doneOk = await until(async () => { const r = await api(p, 'GET', '/api/tasks'); const t = (r.d.done || []).find((x) => x.id === S.ids.due); return !!t; }, 5000);
    ok('Zettel: Haken erledigt die Aufgabe (Server)', doneOk);
    ok('Zettel und Satz aktualisiert', await until(() => p.evaluate(() => document.querySelectorAll('.rg-note li').length === 1
      && document.getElementById('rg-say').textContent.indexOf('1 Aufgabe wartet heute auf dich.') >= 0), 5000));
    await p.waitForTimeout(500);
    // Fokus auf einem Blatt bleibt, wenn der Tisch neu aufgebaut wird (Statusabfrage alle 60 s, Aufgaben, Termine)
    await p.focus('#rg-table a.rg-sheet >> nth=1'); const fh = await p.evaluate(() => document.activeElement.getAttribute('href'));
    await p.evaluate(() => document.dispatchEvent(new CustomEvent('hk-heute'))); await p.waitForTimeout(150);
    const fa = await p.evaluate(() => ({ cls: document.activeElement.className, href: document.activeElement.getAttribute('href') }));
    ok('Tisch neu aufgebaut: Fokus bleibt auf dem Blatt', /rg-sheet/.test(fa.cls) && fa.href === fh, { fh, fa });
    await p.evaluate(() => document.activeElement.blur());

    // --- Tastatur: Tab und Fokus, Ziffern ----------------------------------------------------------------------------------
    await p.focus('.rg-edit'); await p.keyboard.press('Tab'); await p.waitForTimeout(400);
    const f1 = await p.evaluate(() => { const a = document.activeElement; return { cls: a.className, name: a.querySelector && a.querySelector('.rg-t') && a.querySelector('.rg-t').textContent, tf: getComputedStyle(a).transform }; });
    ok('Tab: erstes Buch hat den Fokus', /rg-book/.test(f1.cls) && f1.name === 'Fotos', f1);
    ok('Fokus hebt das Buch', /matrix\(1, 0, 0, 1, 0, -12\)/.test(f1.tf), f1.tf);
    await p.keyboard.press('Tab'); await p.waitForTimeout(100);
    ok('Tab: zweites Buch', await p.evaluate(() => document.activeElement.getAttribute('aria-label')) === 'Archiv, antwortet nicht, Favorit');
    await p.evaluate(() => document.activeElement.blur());
    const [pr1] = await Promise.all([ctx.waitForEvent('page'), p.keyboard.press('1')]);
    await pr1.waitForLoadState('domcontentloaded').catch(() => {}); const url1 = pr1.url(); await pr1.close();
    ok('Ziffer 1 oeffnet das erste Buch (Fotos)', url1 === by.Fotos.href, { url1, want: by.Fotos.href });
    const [pr5] = await Promise.all([ctx.waitForEvent('page'), p.keyboard.press('5')]);
    await pr5.waitForLoadState('domcontentloaded').catch(() => {}); const url5 = pr5.url(); await pr5.close();
    ok('Ziffer 5 oeffnet in beiden Ansichten denselben Dienst (Drucker)', url5 === by.Drucker.href && url5 === url5c, { url5, url5c });
    // Schnellaktionen in der Ansicht Regal
    await p.keyboard.press('t'); await p.waitForTimeout(250);
    ok('Kuerzel T: Aufgaben-Eingabe', ['rail-text', 'task-text'].includes(await p.evaluate(() => document.activeElement.id)));
    await p.evaluate(() => document.activeElement.blur());
    await p.keyboard.press('/'); await p.waitForTimeout(200);
    ok('Kuerzel /: Suche der Seitenleiste', await p.evaluate(() => document.activeElement.id) === 'sh-search');
    await p.evaluate(() => document.activeElement.blur());
    ok('Schnellaktionen sichtbar', await vis(p, '#hz-new') && await vis(p, '#hz-task') && await vis(p, '#hz-event') && await vis(p, '#hz-tpl'));
    // "+" und "Regal einraeumen" -> Lesezeichen (HKSettings, Weg der klassischen Ansicht)
    await p.evaluate(() => { window.__bm = []; const S0 = window.HKSettings; window.HKSettings = Object.assign({}, S0, {
      editBookmark: (id) => window.__bm.push('edit:' + id), open: (k) => window.__bm.push('open:' + k) }); });
    await p.click('#rg-shelf .rg-add'); await p.click('#rg-regal .rg-edit');
    ok('"+" stellt ein Lesezeichen dazu, "Regal einräumen" oeffnet die Lesezeichen', (await p.evaluate(() => window.__bm.join())) === 'edit:null,open:bookmarks',
      await p.evaluate(() => window.__bm));
    ok('"+" mit Namen fuer Bildschirmleser', await p.getAttribute('#rg-shelf .rg-add', 'aria-label') === 'Lesezeichen dazustellen');

    // --- Persistenz: neue Anmeldung --------------------------------------------------------------------------------------
    const n2 = await login(br, S.anna, S.pw);
    // Wetter, Aufgaben und Status kommen absichtlich spaet: so zeigt sich, ob Satz und Bildunterschrift Regal und Tisch verschieben
    for (const u of ['**/api/today/weather', '**/api/tasks*', '**/api/status*']) await n2.ctx.route(u, async (r) => { await sleep(900); r.continue(); });
    await n2.p.goto(BASE + '/dashboard'); await n2.p.waitForTimeout(1500);
    const pers = await n2.p.evaluate(() => ({ regal: document.body.classList.contains('hz-regal'), pressed: document.querySelector('#hz-view [data-view="regal"]').getAttribute('aria-pressed'),
      books: document.querySelectorAll('#rg-shelf a.rg-book').length, cls: [...document.querySelectorAll('#rg-shelf a.rg-book')].map((a) => (a.className.match(/rg-c-\w+/) || [''])[0]) }));
    ok('Wahl bleibt nach neuer Anmeldung (Regal)', pers.regal && pers.pressed === 'true' && pers.books === 6, pers);
    await n2.p.waitForTimeout(3000);
    const jump = await n2.p.evaluate(() => { const v = window.__jump || []; return { n: v.length, min: Math.min(...v), max: Math.max(...v), say: document.getElementById('rg-say').textContent }; });
    ok('Kein Sprung beim Laden: "Auf dem Tisch" bleibt stehen, bis Satz und Wetter da sind', jump.n > 10 && jump.max - jump.min <= 2 && /Draußen/.test(jump.say), jump);
    for (const h of [19, 2]) {
      await n2.p.goto(BASE + '/dashboard#h=' + h); await n2.p.reload(); await n2.p.waitForTimeout(900);
      const w = await n2.p.evaluate(() => ({ pane: document.getElementById('rg-win-pane').className, cat: !!document.querySelector('#rg-win-pane img.rg-win-cat') }));
      ok('Katze auch ' + (h === 2 ? 'nachts' : 'abends'), w.cat && w.pane === 'rg-win-pane is-' + (h === 2 ? 'nacht' : 'abend'), w);
    }
    ok('Farben stabil je Dienst', pers.cls.join() === B.map((b) => (b.cls.match(/rg-c-\w+/) || [''])[0]).join(), { pers: pers.cls });
    const html = await n2.p.evaluate(async () => (await fetch('/dashboard')).text());
    ok('Klasse hz-regal schon im ersten HTML (kein Umspringen)', /<body class="[^"]*\bhz-regal\b/.test(html));
    await n2.ctx.close();

    // --- Themen: Kontraste (hell, dunkel) ------------------------------------------------------------------------------------
    for (const theme of ['dark', 'light']) {
      const t = await login(br, S.anna, S.pw, { theme, recent: [pg2, pg1] });
      await t.p.goto(BASE + '/dashboard'); await t.p.waitForTimeout(2200);
      const cr = await t.p.evaluate((CS) => { const C = eval(CS); const g = (e, k) => getComputedStyle(e)[k];   // eslint-disable-line no-eval
        const bk = [...document.querySelectorAll('#rg-shelf a.rg-book')].map((a) => C(g(a, 'color'), g(a, 'backgroundColor')));
        const pr = document.createElement('div'); pr.style.backgroundColor = 'var(--rg-wood)'; document.body.appendChild(pr); const wood = g(pr, 'backgroundColor'); pr.remove();
        const lab = [...document.querySelectorAll('.rg-label')].map((l) => C(g(l, 'color'), wood));
        const s = document.querySelector('.rg-book.is-down .rg-sign'); const sign = s ? C(g(s, 'color'), g(s, 'backgroundColor')) : 0;
        const sh = [...document.querySelectorAll('.rg-sheet .rg-sheet-s, .rg-sheet .rg-sheet-k')].map((e) => C(g(e, 'color'), g(e.closest('.rg-sheet'), 'backgroundColor')));
        const say = C(g(document.getElementById('rg-say'), 'color'), g(document.body, 'backgroundColor'));
        return { book: Math.min(...bk), label: Math.min(...lab), sign, sheet: Math.min(...sh), say }; }, CONTRAST);
      ok(`Kontrast ${theme}: Buchruecken, Etiketten, Schild, Blaetter, Satz >= 4,5:1`, cr.book >= 4.5 && cr.label >= 4.5 && cr.sign >= 4.5 && cr.sheet >= 4.5 && cr.say >= 4.5, cr);
      if (theme === 'light') await shot(t.p, '3683-hell');
      await t.ctx.close();
    }

    // --- Bewegung reduzieren ---------------------------------------------------------------------------------------------
    const rm = await login(br, S.anna, S.pw, { reduced: true });
    await rm.p.goto(BASE + '/dashboard'); await rm.p.waitForTimeout(1500);
    await rm.p.hover('#rg-shelf a.rg-book >> nth=0'); await rm.p.waitForTimeout(300);
    const rmh = await rm.p.evaluate(() => getComputedStyle(document.querySelector('#rg-shelf a.rg-book')).transform);
    await rm.p.focus('#rg-shelf a.rg-book.is-down'); await rm.p.waitForTimeout(300);
    const rmd = await rm.p.evaluate(() => getComputedStyle(document.querySelector('#rg-shelf a.rg-book.is-down')).transform);
    ok('Bewegung reduzieren: Buch hebt sich nicht', rmh === 'none', rmh);
    ok('Bewegung reduzieren: gekipptes Buch bleibt nur gekippt (keine Hebung)', /^matrix\(/.test(rmd) && / 0, 0\)$/.test(rmd), rmd);
    await rm.ctx.close();
    // ohne Reduzieren hebt das Ueberfahren das Buch
    await p.hover('#rg-shelf a.rg-book >> nth=2'); await p.waitForTimeout(400);
    ok('Maus hebt das Buch', /matrix\(1, 0, 0, 1, 0, -12\)/.test(await p.evaluate(() => getComputedStyle(document.querySelectorAll('#rg-shelf a.rg-book')[2]).transform)));

    // --- Schmal: mehrere Boeden ------------------------------------------------------------------------------------------------
    const m = await login(br, S.anna, S.pw, { viewport: { width: 390, height: 844 }, mobile: true, recent: [pg2, pg1] });
    await m.p.goto(BASE + '/dashboard'); await m.p.waitForTimeout(1800);
    const nar = await m.p.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth,
      rows: new Set([...document.querySelectorAll('#rg-shelf .rg-slot, #rg-shelf .rg-end')].map((s) => Math.round(s.getBoundingClientRect().top))).size,
      lamp: getComputedStyle(document.querySelector('.rg-lamp')).display, view: document.getElementById('hz-view').getBoundingClientRect().height,
      lastBook: Math.round([...document.querySelectorAll('#rg-shelf .rg-slot')].pop().getBoundingClientRect().top), end: Math.round(document.querySelector('#rg-shelf .rg-end').getBoundingClientRect().top),
      g: [...document.querySelectorAll('#rg-shelf .rg-group')].map((e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width)]; }),
      shelf: Math.round(document.getElementById('rg-shelf').getBoundingClientRect().width) }));
    ok('Schmal: mehrere Boeden', nar.rows >= 2, nar);
    ok('Schmal: kein waagrechter Ueberlauf, keine Lampe', nar.sw <= nar.cw && nar.lamp === 'none', nar);
    ok('Schmal: "+" steht mit auf dem letzten Boden (kein leerer Boden nur fuer das Plus)', nar.end === nar.lastBook, nar);
    await shot(m.p, '3683-schmal');
    await m.ctx.close();
    // Mittlere Breite (ohne Leiste rechts): kein waagrechter Ueberlauf (Lampenschein)
    const md = await login(br, S.anna, S.pw, { viewport: { width: 900, height: 900 }, recent: [pg2, pg1] });
    await md.p.goto(BASE + '/dashboard'); await md.p.waitForTimeout(1500);
    for (const w of [900, 1100]) {             // Fenster unter dem Text: Luft wie zwischen den Zeilen, nicht zusaetzlich Platz fuer den Umschalter
      await md.p.setViewportSize({ width: w, height: 900 }); await md.p.waitForTimeout(400);
      const g = await md.p.evaluate(() => { const t = document.querySelector('.hz-top-text').getBoundingClientRect(), f = document.getElementById('rg-win').getBoundingClientRect(),
        v = document.getElementById('hz-view').getBoundingClientRect(); return { below: f.top >= t.bottom - 1, gap: Math.round(f.top - t.bottom), toView: Math.round(f.top - v.bottom) }; });
      ok('Mittel (' + w + ' px): ' + (g.below ? 'Fenster unter dem Text, Luft darueber <= 32 px' : 'Fenster neben dem Text, Abstand zum Umschalter >= 8 px'),
        g.below ? g.gap >= 0 && g.gap <= 32 : g.toView >= 8, g);
    }
    await md.p.setViewportSize({ width: 900, height: 900 }); await md.p.waitForTimeout(300);
    await shot(md.p, '3683-mittel');
    const mdw = await md.p.evaluate(() => ({ sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, lamp: getComputedStyle(document.querySelector('.rg-lamp')).display }));
    ok('Mittel (900 px): kein waagrechter Ueberlauf, Lampe steht', mdw.sw <= mdw.cw && mdw.lamp !== 'none', mdw);
    await md.ctx.close();

    // --- Zurueck auf Klassisch ---------------------------------------------------------------------------------------------
    await p.click('#hz-view .hz-view-b[data-view="classic"]'); await p.waitForTimeout(600);
    const back = await p.evaluate(() => ({ regal: document.body.classList.contains('hz-regal'), cats: getComputedStyle(document.querySelector('.cats')).display,
      rg: [...document.querySelectorAll('.rg-only')].filter((e) => e.getClientRects().length).length }));
    ok('Zurueck auf Klassisch ohne Neuladen', !back.regal && back.cats !== 'none' && back.rg === 0, back);
    ok('Wahl Klassisch gespeichert', await until(async () => (await api(p, 'GET', '/api/account/today')).d.view === 'classic', 3000));
    await ctx.close();

    // --- Leere Zustaende (rg-leer: keine Dienste, keine Aufgaben, kein Immich, kein Wetter-Baustein) -------------------------
    const L = await login(br, S.leer, S.pw);
    ok('Wetter ohne Baustein: state none', (await api(L.p, 'GET', '/api/today/weather')).d.state === 'none');
    ok('Immich nicht verbunden: state none', (await api(L.p, 'GET', '/api/immich/year-ago?day=2026-12-14')).d.state === 'none');
    ok('Immich: ungueltiges Datum -> 400', (await api(L.p, 'GET', '/api/immich/year-ago?day=gestern')).s === 400);
    await api(L.p, 'PUT', '/api/account/today', { view: 'regal' });
    await L.p.goto(BASE + '/dashboard'); await L.p.waitForTimeout(2200);
    const em = await L.p.evaluate(() => ({ books: document.querySelectorAll('#rg-shelf a.rg-book').length, empty: (document.querySelector('#rg-regal .rg-empty') || {}).textContent, emptyIn: !!document.querySelector('#rg-shelf .rg-empty'),
      add: !!document.querySelector('#rg-shelf .rg-add'), cap: document.getElementById('rg-win-cap').classList.contains('is-off'), imgs: document.querySelectorAll('#rg-win-pane img').length,
      note: (document.querySelector('.rg-note') || {}).textContent, sheet: !!document.querySelector('.rg-sheet.is-empty'), photo: !!document.querySelector('.rg-photo'),
      say: document.getElementById('rg-say').textContent }));
    ok('Leer: keine Buecher, Hinweis (vor dem Regal) und Platz "Lesezeichen dazustellen"', em.books === 0 && /Lesezeichen/.test(em.empty || '') && !em.emptyIn && em.add, em);
    ok('Leer: Fenster nur mit Tageszeit und Katze (kein Wetter)', em.cap && em.imgs === 2, em);
    ok('Leer: Zettel "Nichts Dringendes heute", leeres Blatt, kein Foto', /Nichts Dringendes heute/.test(em.note || '') && em.sheet && !em.photo, em);
    ok('Leer: Satz ohne Wetter und ohne Dienste', em.say === 'Heute wartet keine Aufgabe auf dich.', em.say);
    await shot(L.p, '3683-leer');
    await L.ctx.close();
  } finally {
    await br.close();
    try { py('--teardown'); } catch (e) { console.log('teardown', e.message); }
    wxSrv.close(); imSrv.close();
  }
  ok('keine Skriptfehler (pageerror)', !errs.length, errs);
  const bad = R.filter((x) => !x[1]); console.log(`\n${R.length - bad.length}/${R.length} ok`); console.log(bad.length ? 'FEHLER' : 'ALLES GRUEN');
  process.exit(bad.length ? 1 : 0);
})().catch((e) => { console.error(e); try { py('--teardown'); } catch (x) { /* egal */ } process.exit(2); });
