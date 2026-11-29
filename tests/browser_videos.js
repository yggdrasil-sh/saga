// Browser-Ende-zu-Ende fuer Videos im Chat (2.4, Etappe E2) - zwei Playwright-Kontexte im headless Chromium:
//   SAGA_BASE=http://host:port SAGA_USER=konto-a SAGA_PASS=... SAGA_USER2=konto-b SAGA_PASS2=... VIDEO_BIG=/pfad/gross.webm
//   VIDEO_SMALL=/pfad/klein.webm [SAGA_LOG=/pfad/server.log] [SHOTS=/pfad] [PLAYWRIGHT=...] node tests/browser_videos.js
// Der Server sollte mit kleiner ATTACH_MAX_MB laufen (z. B. 2), damit VIDEO_BIG im Format saga-file/v2 geht.
// Geprueft: A haengt ein grosses Video an (Poster, Dauer, Abmessungen aus dem Browser), Upload in Teilen (saga-file/v2) ->
// Nachricht; B sieht nur Poster und Dauer (kein <video> in der Liste), Abspielen ueber den Service Worker (/_m/...,
// Range, blockweise entschluesselt), Spulen ans Ende, Bytes vom Server nur bereichsweise (kein Komplett-Download),
// Herunterladen als entschluesselte Datei (Download-Strom ueber den Service Worker, gleiche Bytes wie das Original);
// kleines Video (bis ATTACH_MAX_MB, v1) wie bisher; "optimiert 720p" nur angeboten, wenn der Browser MP4 aufnehmen kann;
// 2.5: grosse Datei (PDF) und grosses Bild ueber ATTACH_MAX_MB gehen ebenfalls als saga-file/v2 (Speichern als Strom,
// Bild mit Vorschaubild und Ansicht in voller Groesse).
'use strict';
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright-core');
const fs = require('fs'), path = require('path'), os = require('os'), crypto = require('crypto');
const E = process.env, BASE = E.SAGA_BASE;
if (!BASE || !E.SAGA_USER || !E.SAGA_PASS || !E.SAGA_USER2 || !E.SAGA_PASS2 || !E.VIDEO_BIG || !E.VIDEO_SMALL) {
  console.error('SAGA_BASE, SAGA_USER/PASS, SAGA_USER2/PASS2, VIDEO_BIG, VIDEO_SMALL setzen'); process.exit(2);
}
const SHOTS = E.SHOTS || '';
const res = [], PERF = {};
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info))); }
async function shot(p, name) { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await p.screenshot({ path: path.join(SHOTS, 'video-' + name + '.png') }); } }
const sha = b => crypto.createHash('sha256').update(b).digest('hex');
async function until(fn, ms = 20000, step = 150) { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn(); if (v) return v; await new Promise(r => setTimeout(r, step)); } return v; }

async function session(browser, user, pass) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 }, locale: 'de-DE', colorScheme: 'dark', acceptDownloads: true });
  const p = await ctx.newPage();
  p.on('pageerror', e => console.log('  [pageerror ' + user + '] ' + e.message));
  if (E.DEBUG) p.on('console', m => console.log('  [console ' + user + '] ' + m.text()));
  await p.goto(BASE + '/login');
  await p.fill('input[name=username], input#username, input[type=text]', user);
  await p.fill('input[type=password]', pass);
  await Promise.all([p.waitForLoadState('networkidle').catch(() => {}), p.press('input[type=password]', 'Enter')]);
  await p.waitForTimeout(800);
  return p;
}
const RKF = u => path.join(os.tmpdir(), 'saga-browser-rk-' + BASE.replace(/\W+/g, '_') + '-' + u + '.txt');
async function chatKeys(q, user) {
  await q.goto(BASE + '/chats'); await q.waitForTimeout(2500);
  if (await q.$('.ct-setup-go')) {
    await q.click('.ct-setup-go'); await q.waitForSelector('#ct-rk');
    const rk = (await q.textContent('#ct-rk')).trim(); fs.writeFileSync(RKF(user), rk, { mode: 0o600 });
    await q.click('.hk-actions .btn-primary'); await q.fill('.ct-rk-last', rk.slice(-4));
    await q.click('.ct-setup-done'); await q.waitForSelector('.ct-setup-done', { state: 'detached', timeout: 60000 });
  } else if (await q.$('.ct-rk-go') && fs.existsSync(RKF(user))) {
    await q.click('.ct-rk-go'); await q.fill('.ct-rk-in', fs.readFileSync(RKF(user), 'utf8').trim());
    await q.click('.ct-rk-ok'); await q.waitForSelector('.ct-rk-ok', { state: 'detached', timeout: 60000 });
  }
  await q.waitForTimeout(800);
}
// Bytes, die saga-media fuer eine Datei ausgeliefert hat (Zugriffszeilen "[saga-media N B ...]")
function servedBytes(fid) {
  if (!E.SAGA_LOG || !fid) return null;
  let n = 0;
  for (const l of fs.readFileSync(E.SAGA_LOG, 'utf8').split('\n')) {
    if (l.indexOf('/api/chat/files/' + fid + ' ') < 0) continue;
    const m = /\[saga-media (\d+) B/.exec(l); if (m) n += +m[1];
  }
  return n;
}

(async () => {
  const origin = new URL(BASE).origin;
  const browser = await chromium.launch({ channel: E.PW_CHANNEL || 'chromium', headless: true,
    args: ['--unsafely-treat-insecure-origin-as-secure=' + origin, '--autoplay-policy=no-user-gesture-required'] });
  const U1 = E.SAGA_USER, U2 = E.SAGA_USER2;
  const big = fs.readFileSync(E.VIDEO_BIG), small = fs.readFileSync(E.VIDEO_SMALL);
  try {
    const a = await session(browser, U1, E.SAGA_PASS), b = await session(browser, U2, E.SAGA_PASS2);
    await chatKeys(a, U1); await chatKeys(b, U2);
    await a.goto(BASE + '/chats#u' + encodeURIComponent(U2)); await a.waitForSelector('#ct-chat:not([hidden])'); await a.waitForTimeout(1200);
    const lim = await a.evaluate(() => fetch('/api/chat/me', { headers: { 'X-Saga': '1' } }).then(r => r.json()).then(d => d.limits));
    ok('limits: file2, video_max, upload_part', lim.file2 === true && lim.video_max >= big.length && lim.upload_part === 8 << 20, lim);
    const opt = await a.evaluate(() => window.SagaChatVideo.canOptimize());
    console.log('     optimiert 720p moeglich: ' + (opt || 'nein (kein MP4-Aufnehmen in diesem Browser)'));

    // --- 1. grosses Video senden (ein Teil bricht unterwegs ab -> HEAD, fortsetzen) -----------------------------------
    let puts = 0, aborted = 0, heads = 0; const from = [];   // Startbyte je PUT (Content-Range)
    await a.route('**/api/chat/uploads/*', async (route) => {
      const m = route.request().method();
      if (m === 'HEAD') heads++;
      if (m === 'PUT') from.push(+((route.request().headers()['content-range'] || '').match(/bytes (\d+)-/) || [0, -1])[1]);
      if (m === 'PUT' && ++puts === 2 && !aborted) { aborted++; return route.abort('connectionreset'); }
      return route.continue();
    });
    let t0 = Date.now();
    await a.setInputFiles('#ct-file', E.VIDEO_BIG);
    const chip = await a.textContent('#ct-files');
    ok('Anhang-Chip als Video (🎬)', chip.indexOf('🎬') >= 0, chip);
    // 2.4 (Testrunde W8): erst nach der Probe (Video in diesem Browser dekodierbar?) "Original" bzw. der Schalter
    const probed = await until(() => a.evaluate(() => { const c = document.querySelector('#ct-files'); return c && c.querySelector('.ct-chip-opt, .ct-chip-hint') ? c.textContent : null; }), 15000);
    if (opt) {
      ok('Schalter "auf 720p verkleinern" vorhanden (Desktop: aus = Original)', await a.$eval('.ct-chip-opt input', i => !i.checked).catch(() => false) && /Original/.test(probed || ''), probed);
      await a.uncheck('.ct-chip-opt input').catch(() => {});
    } else ok('Ohne MP4-Aufnahme: ehrlich "Original", kein Schalter', /Original/.test(probed || '') && !(await a.$('.ct-chip-opt')), probed);
    await a.fill('#ct-input', 'Mein Film');
    await a.click('#ct-send');
    const sentFid = await until(() => a.evaluate(() => {
      const m = [...document.querySelectorAll('#ct-msgs .ct-vid')]; return m.length ? true : false;
    }), 120000);
    PERF.senden_gross_ms = Date.now() - t0;
    ok(`A: grosses Video gesendet (${PERF.senden_gross_ms} ms fuer ${(big.length / 1048576).toFixed(1)} MB)`, !!sentFid);
    // 2604: je Teil (upload_part, 8 MiB) ein PUT plus die Wiederholung des abgebrochenen - nicht fest 5 (das Testvideo
    // aus ffmpeg ist mal knapp unter, mal ueber 24 MiB, also 3 oder 4 Teile)
    const parts = Math.ceil(big.length / (lim.upload_part || 8 << 20));
    // Fortsetzen statt Neustart: nur der abgebrochene Teil (2. PUT) kommt doppelt, Byte 0 genau einmal
    const again = from.filter((o, i) => from.indexOf(o) !== i);
    ok(`A: Upload nach Abbruch fortgesetzt (${puts} PUT fuer ${parts} Teile, ${heads} HEAD)`,
      aborted === 1 && heads >= 1 && puts >= Math.max(3, parts + 1) && again.length === 1 && again[0] === from[1] && from[1] > 0,
      { puts, heads, parts, from });
    await a.unroute('**/api/chat/uploads/*');
    await shot(a, 'a-gesendet');

    // --- 2. B: Poster, Dauer, kein <video> ------------------------------------------------------------------------------
    await b.goto(BASE + '/chats#u' + encodeURIComponent(U1)); await b.waitForSelector('#ct-chat:not([hidden])');
    const poster = await until(() => b.evaluate(() => {
      const v = document.querySelector('#ct-msgs .ct-vid'); if (!v) return null;
      const im = v.querySelector('img'); const d = v.querySelector('.ct-vid-dur');
      return im && im.complete && im.naturalWidth > 0 ? { w: im.naturalWidth, h: im.naturalHeight, dur: d && d.textContent, box: v.style.aspectRatio } : null;
    }), 30000);
    ok('B: Poster (Canvas-JPEG, <= 320 px) und Dauer 0:20 im Verlauf', poster && Math.max(poster.w, poster.h) <= 320 && poster.dur === '0:20', poster);
    ok('B: Abmessungen aus dem Video (16:9-Kasten)', poster && (() => { const [w, h] = poster.box.split('/').map(Number); return Math.abs(w / h - 16 / 9) < 0.03; })(), poster);
    ok('B: kein <video>-Element in der Chatliste', await b.evaluate(() => document.querySelectorAll('#ct-msgs video').length === 0));
    await shot(b, 'b-liste');

    // --- 3. Abspielen per Service Worker, Spulen ------------------------------------------------------------------------
    t0 = Date.now();
    await b.click('#ct-msgs .ct-vid');
    const playing = await until(() => b.evaluate(() => {
      const v = document.querySelector('.ct-video-player'); return v && v.readyState >= 3 && v.currentTime > 0.3 ? { src: v.getAttribute('src'), t: v.currentTime, d: v.duration } : null;
    }), 30000);
    PERF.start_erstes_bild_ms = Date.now() - t0;
    const vfid0 = await b.evaluate(() => { const x = [...document.querySelectorAll('#ct-msgs .ct-vid')]; return x.length ? x[0].dataset.fid : null; });
    const atStart = servedBytes(vfid0);
    if (atStart === 0) console.log('     (ohne saga-media: Bytes-Pruefung am Zugriffsprotokoll entfaellt)');
    if (atStart) {
      PERF.ausgeliefert_bei_start_mb = +(atStart / 1048576).toFixed(2);
      ok(`Server: Wiedergabe startet, bevor alles geladen ist (${PERF.ausgeliefert_bei_start_mb} MB von ${(big.length / 1048576).toFixed(1)} MB)`, atStart < big.length, atStart);
      const lines = fs.readFileSync(E.SAGA_LOG, 'utf8').split('\n').filter(l => l.indexOf('/api/chat/files/' + vfid0 + ' ') >= 0 && l.indexOf('[saga-media') >= 0);
      ok('Server: der Service Worker holt nur Bereiche (206, je hoechstens 1 MiB + Tags)', lines.length > 3 && lines.every(l => / 206 /.test(l)
        && +(/\[saga-media (\d+) B/.exec(l) || [0, 1e12])[1] <= 4 * (262144 + 16)), lines.slice(0, 3));
    }
    ok(`B: spielt ueber den Service Worker (/_m/..., ${PERF.start_erstes_bild_ms} ms bis zur Wiedergabe)`, playing && /^\/_m\/[0-9a-f]{32}$/.test(playing.src), playing);
    ok('B: Dauer im Player stimmt (20 s)', playing && Math.abs(playing.d - 20) < 0.6, playing);
    await shot(b, 'b-player');
    t0 = Date.now();
    await b.evaluate(() => { const v = document.querySelector('.ct-video-player'); v.currentTime = 17; });
    const seeked = await until(() => b.evaluate(() => { const v = document.querySelector('.ct-video-player'); return v.currentTime > 17.3 && v.readyState >= 3 ? v.currentTime : null; }), 20000);
    PERF.spulen_ans_ende_ms = Date.now() - t0;
    ok(`B: Spulen ans Ende (17 s) spielt weiter (${PERF.spulen_ans_ende_ms} ms)`, !!seeked, seeked);
    await b.evaluate(() => { const v = document.querySelector('.ct-video-player'); v.currentTime = 2; });
    const back = await until(() => b.evaluate(() => { const v = document.querySelector('.ct-video-player'); return v.currentTime > 2.2 && v.currentTime < 8 && v.readyState >= 3 ? v.currentTime : null; }), 20000);
    ok('B: zurueckspulen (2 s) spielt weiter', !!back, back);
    // Server-Seite: wie viel hat saga-media fuer das Video ausgeliefert? (nur Bereiche: nicht die ganze Datei)
    const vfid = await a.evaluate(() => {
      const x = [...document.querySelectorAll('#ct-msgs .ct-vid')]; return x.length ? x[x.length - 1].dataset.fid || null : null;
    });
    const served = servedBytes(vfid);
    if (served !== null) PERF.ausgeliefert_bis_spulen_mb = +(served / 1048576).toFixed(2);   // Vorpuffer bestimmt der Browser
    // --- 4. Herunterladen als entschluesselte Datei (Strom ueber den Service Worker) -----------------------------------
    await b.evaluate(() => { delete window.showSaveFilePicker; window.showSaveFilePicker = undefined; });
    t0 = Date.now();
    const [dl] = await Promise.all([b.waitForEvent('download', { timeout: 60000 }), b.click('.ct-view-save')]);
    const out = path.join(os.tmpdir(), 'saga-video-dl-' + Date.now());
    await dl.saveAs(out);
    const got = fs.readFileSync(out); fs.unlinkSync(out);
    PERF.herunterladen_ms = Date.now() - t0;
    ok(`B: Herunterladen = Original (gleiche Bytes, ${PERF.herunterladen_ms} ms)`, got.length === big.length && sha(got) === sha(big), { len: got.length, want: big.length });
    ok('B: Dateiname aus der Nachricht', dl.suggestedFilename() === path.basename(E.VIDEO_BIG), dl.suggestedFilename());
    await b.keyboard.press('Escape');
    ok('B: Player geschlossen, kein <video> mehr', await until(() => b.evaluate(() => document.querySelectorAll('video').length === 0), 5000));

    // --- 5. kleines Video (v1, wie bisher) ------------------------------------------------------------------------------
    await a.setInputFiles('#ct-file', E.VIDEO_SMALL);
    await a.fill('#ct-input', 'Kurz');
    await a.click('#ct-send');
    const two = await until(() => b.evaluate(() => document.querySelectorAll('#ct-msgs .ct-vid').length >= 2), 40000);
    ok('B: kleines Video angekommen (Poster)', !!two);
    await b.locator('#ct-msgs .ct-vid').last().click();
    const p2 = await until(() => b.evaluate(() => { const v = document.querySelector('.ct-video-player'); return v && v.readyState >= 3 && v.currentTime > 0.2 ? v.getAttribute('src') : null; }), 30000);
    ok('B: kleines Video (v1) spielt als Blob', p2 && p2.indexOf('blob:') === 0, p2);
    await b.keyboard.press('Escape');

    // --- 5b. nicht abspielbares Video (2.4, Testrunde W8): Platzhalter statt leerer Flaeche, Meldung statt stummem Player
    await a.setInputFiles('#ct-file', { name: 'kaputt.mp4', mimeType: 'video/mp4', buffer: Buffer.concat([Buffer.from('000000186674797069736f6d', 'hex'), crypto.randomBytes(40000)]) });
    const hint = await until(() => a.evaluate(() => { const h = document.querySelector('#ct-files .ct-chip-hint'); return h && h.textContent; }), 15000);
    ok('A: nicht dekodierbares Video -> "Original – … nicht abspielen", kein Verkleinern angeboten', hint && /Original/.test(hint) && !(await a.$('.ct-chip-opt')), hint);
    await a.fill('#ct-input', 'Kaputt');
    await a.click('#ct-send');
    const three = await until(() => b.evaluate(() => document.querySelectorAll('#ct-msgs .ct-vid').length >= 3), 40000);
    const ph = await until(() => b.evaluate(() => { const v = [...document.querySelectorAll('#ct-msgs .ct-vid')].pop(); const p = v && v.querySelector('.ct-vid-ph'); return p && p.textContent; }), 15000);
    ok('B: Video ohne Poster zeigt Platzhalter mit Dateiname', three && ph && /kaputt\.mp4/.test(ph), ph);
    await b.locator('#ct-msgs .ct-vid').last().click();
    const cannot = await until(() => b.evaluate(() => { const m = document.querySelector('.ct-vid-cannot'); return m && m.textContent; }), 15000);
    ok('B: Player meldet "Kann im Browser nicht abgespielt werden – herunterladen" mit Knopf', cannot && /nicht abgespielt/.test(cannot) && /Herunterladen/.test(cannot), cannot);
    await shot(b, 'b-nicht-abspielbar');
    await b.keyboard.press('Escape');

    // --- 5c. grosse Datei, die kein Video ist (2.5): ueber file_max als saga-file/v2 (wie Videos), Speichern als Strom ------
    const bigDoc = Buffer.concat([Buffer.from('%PDF-1.7\n'), crypto.randomBytes(lim.file_max + 300000)]);
    let docPuts = 0, docFiles = 0;
    await a.route('**/api/chat/uploads/*', r => { if (r.request().method() === 'PUT') docPuts++; return r.continue(); });
    await a.route('**/api/chats/*/files', r => { docFiles++; return r.continue(); });
    await a.setInputFiles('#ct-file', { name: 'Bericht.pdf', mimeType: 'application/pdf', buffer: bigDoc });
    const docChip = await a.textContent('#ct-files');
    ok('A: grosse Datei angenommen (Chip 📎, kein Video)', docChip.indexOf('Bericht.pdf') >= 0 && docChip.indexOf('🎬') < 0, docChip);
    await a.fill('#ct-input', 'Grosse Datei');
    await a.click('#ct-send');
    const docSent = await until(() => a.evaluate(() => [...document.querySelectorAll('#ct-msgs .ct-file-n')].some(x => x.textContent === 'Bericht.pdf')), 60000);
    ok(`A: grosse Datei gesendet - saga-file/v2 (${docPuts} PUT, ${docFiles} v1-Uploads)`, docSent && docPuts >= 1 && docFiles === 0, { docPuts, docFiles });
    await a.unroute('**/api/chat/uploads/*'); await a.unroute('**/api/chats/*/files');
    const docBtn = await until(() => b.evaluate(() => {
      const x = [...document.querySelectorAll('#ct-msgs .ct-file')].find(e => e.querySelector('.ct-file-n') && e.querySelector('.ct-file-n').textContent === 'Bericht.pdf');
      return x ? { dis: x.disabled, t: x.textContent } : null;
    }), 30000);
    ok('B: grosse Datei als Anhang mit Namen (nicht gesperrt)', docBtn && !docBtn.dis && !/neueren Saga/.test(docBtn.t), docBtn);
    const [dl2] = await Promise.all([b.waitForEvent('download', { timeout: 60000 }),
      b.locator('#ct-msgs .ct-file', { hasText: 'Bericht.pdf' }).last().click()]);
    const out2 = path.join(os.tmpdir(), 'saga-doc-dl-' + Date.now());
    await dl2.saveAs(out2);
    const got2 = fs.readFileSync(out2); fs.unlinkSync(out2);
    ok('B: grosse Datei gespeichert = Original (Strom ueber den Service Worker, gleiche Bytes, Dateiname)',
      got2.length === bigDoc.length && sha(got2) === sha(bigDoc) && dl2.suggestedFilename() === 'Bericht.pdf', { len: got2.length, want: bigDoc.length, n: dl2.suggestedFilename() });

    // --- 5d. grosses Bild (2.5): v2 mit Vorschaubild (v1), Ansicht im Browser ------------------------------------------
    const png = Buffer.from(await a.evaluate((min) => new Promise(res => {
      let w = 1200, cv, g;
      for (;;) { cv = document.createElement('canvas'); cv.width = w; cv.height = w; g = cv.getContext('2d');
        const d = g.createImageData(w, w);
        for (let i = 0; i < d.data.length; i += 65536) crypto.getRandomValues(d.data.subarray(i, Math.min(d.data.length, i + 65536)));
        for (let i = 3; i < d.data.length; i += 4) d.data[i] = 255;
        g.putImageData(d, 0, 0); if (w * w * 3 > min * 1.2) break; w += 400; }
      cv.toBlob(bl => { const fr = new FileReader(); fr.onload = () => res(String(fr.result).split(',')[1]); fr.readAsDataURL(bl); }, 'image/png');
    }), lim.file_max), 'base64');
    ok(`Testbild groesser als file_max (${(png.length / 1048576).toFixed(1)} MB)`, png.length > lim.file_max, png.length);
    await a.setInputFiles('#ct-file', { name: 'Gross.png', mimeType: 'image/png', buffer: png });
    await a.fill('#ct-input', 'Grosses Bild');
    await a.click('#ct-send');
    const imgB = await until(() => b.evaluate(() => {
      const f = [...document.querySelectorAll('#ct-msgs .ct-img:not(.ct-vid)')].pop(); const im = f && f.querySelector('img');
      return im && im.complete && im.naturalWidth > 0 && im.alt === 'Gross.png' ? im.naturalWidth : null;
    }), 60000);
    ok('B: grosses Bild zeigt Vorschaubild (<= 320 px) im Verlauf', imgB && imgB <= 320, imgB);
    await b.locator('#ct-msgs .ct-img:not(.ct-vid)').last().click();
    const full = await until(() => b.evaluate(() => { const im = document.querySelector('.ct-view img'); return im && im.complete && im.naturalWidth > 320 ? im.naturalWidth : null; }), 30000);
    ok('B: Ansicht laedt das Original (saga-file/v2) in voller Groesse', full && full >= 1200, full);
    const [dl3] = await Promise.all([b.waitForEvent('download', { timeout: 60000 }), b.click('.ct-view-save')]);
    const out3 = path.join(os.tmpdir(), 'saga-img-dl-' + Date.now());
    await dl3.saveAs(out3);
    const got3 = fs.readFileSync(out3); fs.unlinkSync(out3);
    ok('B: grosses Bild speichern = Original', sha(got3) === sha(png), { len: got3.length, want: png.length });
    await b.keyboard.press('Escape');

    // --- 6. Abmelden leert die Schluessel im Service Worker ------------------------------------------------------------
    const cleared = await b.evaluate(() => new Promise(res => {
      const c = navigator.serviceWorker.controller; if (!c) return res(false);
      const ch = new MessageChannel(); ch.port1.onmessage = () => res(true); c.postMessage({ op: 'clear' }, [ch.port2]);
      setTimeout(() => res(false), 3000);
    }));
    ok('Service Worker: clear bestaetigt', cleared);
    const after = await b.evaluate(() => fetch('/_m/' + '0'.repeat(32), { headers: { Range: 'bytes=0-9' } }).then(r => r.status));
    ok('Service Worker: unbekannte Wiedergabe -> 404', after === 404, after);
  } catch (e) {
    console.log('Abbruch: ' + (e && e.stack || e)); res.push(false);
  } finally {
    await browser.close();
  }
  for (const [k, v] of Object.entries(PERF)) console.log('PERF ' + JSON.stringify({ messung: 'browser_videos', punkt: k, wert: v }));
  console.log(`\nBROWSER-VIDEOS ${res.filter(Boolean).length}/${res.length} - ` + (res.every(Boolean) ? 'ALLES GRUEN' : 'FEHLER'));
  process.exit(res.every(Boolean) ? 0 : 1);
})();
