// Bugs-DB 3771 (docs/MEMORY.md 16): Gedaechtnis als Raum - Seite /gedaechtnis mit eigenem WebGL. Prueft: Menuepunkt nur mit
// Bindung (zweites Konto: keiner, Seite zeigt den Hinweis), Seite laedt, die Zeichenflaeche zeichnet (Pixel aus WebGL gelesen),
// Umschalter "Nach Projekt / Nach Aehnlichkeit" wirkt und bleibt nach dem Neuladen (je Konto gespeichert), Klick waehlt einen
// Stern (Seitenleiste mit Details, "Seite oeffnen"), Klick auf den Kern, Esc setzt zurueck, Legende filtert, Schnappschuesse
// erst auf Knopfdruck, sensible nur mit Schalter (nicht gemerkt), Suche hebt nur hervor (kein Live-Ereignis), Live-Puls bei
// echtem recall (Treffer steigen zum Kern, Zaehler +1, sinken naeher zurueck), Schleife schlaeft ohne Bewegung,
// prefers-reduced-motion (kein Drehen, kein Aufsteigen, ruhiger Ring), Handy-Breite (Legende aus, Seitenleiste als Blatt
// <= 42 %, Tab-Leiste erreichbar, Zwei-Finger-Zoom), grobe Bildrate mit 1 000 Sternen. Ohne Seitenfehler.
// Testdaten: tests/gedaechtnis_3d_rig.py (erfunden), Fake-Embeddings: tests/fakeai.py (startet diese Reihe selbst).
//   SAGA_BASE=... SAGA_USER=... SAGA_PASS=... SAGA_USER2=... SAGA_PASS2=... [SHOTS=/ordner] [G3_N=1000] node tests/browser_gedaechtnis_3d.js
'use strict';
const PW = require(process.env.PLAYWRIGHT || 'playwright-core');
const { execFileSync, spawn } = require('child_process');
const E = process.env, BASE = E.SAGA_BASE || E.BASE_URL, NROWS = +(E.G3_N || 1000), FPORT = +(E.G3_FAKE_PORT || 8908);
if (!BASE || !E.SAGA_USER || !E.SAGA_PASS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS setzen'); process.exit(2); }
const res = []; function ok(n, c, i) { res.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c || i === undefined ? '' : ' -> ' + JSON.stringify(i).slice(0, 700))); }
const info = []; const INFO = (s) => { info.push(s); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms) { const t0 = Date.now(); let v; while (Date.now() - t0 < (ms || 5000)) { v = await fn(); if (v) return v; await sleep(80); } return v; }
function rig(...a) {
  const out = execFileSync('python', ['tests/gedaechtnis_3d_rig.py', ...a], { encoding: 'utf8', env: Object.assign({}, process.env, { PYTHONPATH: 'tests/pgshim:.' }) });
  const last = out.trim().split('\n').pop();
  try { return JSON.parse(last); } catch (e) { return last; }
}
async function session(br, user, pass, opts) {
  const ctx = await br.newContext(Object.assign({ viewport: { width: 1440, height: 900 }, locale: 'de-DE' }, opts || {}));
  await ctx.addInitScript(() => { window.__live = []; document.addEventListener('hk-live', (e) => { window.__live.push(e.detail && e.detail.type); }); });
  const p = await ctx.newPage(); p.errs = [];
  p.on('pageerror', (e) => p.errs.push(e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/favicon|401|Failed to load resource/.test(m.text())) p.errs.push('console: ' + m.text()); });
  await p.goto(BASE + '/login');
  await p.fill('input[name=username]', user); await p.fill('input[type=password]', pass);
  await Promise.all([p.waitForLoadState('networkidle').catch(() => {}), p.press('input[type=password]', 'Enter')]);
  await p.waitForTimeout(800);
  return p;
}
async function shot(p, n) { if (E.SHOTS) await p.screenshot({ path: E.SHOTS + '/raum-' + n + '.png' }); }
const st = (p) => p.evaluate(() => window.HKMem3D && window.HKMem3D.state ? window.HKMem3D.state() : null);
const node = (p, id) => p.evaluate((id) => window.HKMem3D.node(id), id);
async function openRaum(p) {
  await p.goto(BASE + '/gedaechtnis?t=' + Date.now());
  await until(async () => { const s = await st(p); return s && s.loaded && s.n > 0; }, 20000);
  await until(() => p.evaluate(() => (window.__live || []).indexOf('live.hello') >= 0), 10000);
}
async function still(p) {                                  // Drehen aus, warten bis die Schleife schlaeft
  const s = await st(p);
  if (s.spin) await p.click('#m3-spin');
  return until(async () => !(await st(p)).running, 15000);
}
async function recall(tok, text) {
  const r = await fetch(BASE + '/api/v1/memory/recall', { method: 'POST', headers: { Authorization: 'Bearer ' + tok, 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
  return r.json();
}
// sichtbarer Stern mit vielen Abrufen, moeglichst mittig (fuer Klick)
const target = (p) => p.evaluate(() => {
  const H = window.HKMem3D, s = H.state(), cv = document.getElementById('m3-cv').getBoundingClientRect();
  let best = null;
  for (const id of H.ids()) {
    const n = H.node(id); if (!n || !n.show || n.x == null) continue;
    if (n.x < cv.left + 340 || n.x > cv.right - 380 || n.y < cv.top + 140 || n.y > cv.bottom - 120) continue;
    const c = document.elementFromPoint(n.x, n.y); if (!c || c.id !== 'm3-cv') continue;
    if (H.pickAt(n.x, n.y) !== id) continue;
    if (!best || n.abr > best.abr) best = n;
  }
  return best && s ? best : null;
});

(async () => {
  const fake = spawn('python', ['tests/fakeai.py', String(FPORT)], { stdio: 'ignore' });
  const br = await PW.chromium.launch();
  let R = null;
  try {
    await sleep(600);
    const t0 = Date.now();
    R = rig('setup', E.SAGA_USER, String(NROWS), String(FPORT));
    INFO(`Testdaten: ${NROWS} erfundene Erinnerungen in ${((Date.now() - t0) / 1000).toFixed(1)} s angelegt`);
    await sleep(5600);                                     // Einstellungen (Embeddings) sind im Server 5 s zwischengespeichert

    // --- zweites Konto ohne Gedaechtnis -------------------------------------------------------------------------------
    if (E.SAGA_USER2) {
      const b = await session(br, E.SAGA_USER2, E.SAGA_PASS2);
      await b.goto(BASE + '/dashboard'); await sleep(500);
      ok('Konto ohne Gedaechtnis: kein Menuepunkt (Seitenleiste)', !(await b.$('a[href="/gedaechtnis"]')));
      await b.goto(BASE + '/notes'); await sleep(800);
      ok('Konto ohne Gedaechtnis: kein Menuepunkt (Seiten)', !(await b.$('#pg-mem-btn')));
      await b.goto(BASE + '/gedaechtnis'); await sleep(1500);
      ok('Konto ohne Gedaechtnis: Seite zeigt Hinweis mit Einstellungen-Knopf', await b.evaluate(() => {
        const e = document.getElementById('m3-empty'); return !e.hidden && !!e.querySelector('button') && /Gedächtnis/.test(e.textContent);
      }));
      ok('Konto ohne Gedaechtnis: keine Seitenfehler', !b.errs.length, b.errs);
      await b.context().close();
    }

    // --- Desktop -----------------------------------------------------------------------------------------------------------
    const p = await session(br, E.SAGA_USER, E.SAGA_PASS);
    await p.goto(BASE + '/notes'); await p.waitForSelector('#pg-mem-btn', { timeout: 8000 }).catch(() => {});
    ok('Menuepunkt "Gedächtnis" in den Seiten', !!(await p.$('#pg-mem-btn')));
    // Befehlspalette der Seiten (am Handy der Tab "Suchen" -> /notes?qs=1) kennt "Gedächtnis"
    await p.keyboard.press('Control+k'); await sleep(400);
    await p.keyboard.type('>Gedächtnis'); await sleep(300);
    const qsCmds = await p.$$eval('#pg-qs-list .picker-item', l => l.map(x => x.textContent));
    ok('Befehlspalette der Seiten: Befehl "Gedächtnis"', qsCmds.some(t => /Gedächtnis/.test(t)), qsCmds);
    await p.keyboard.press('Escape'); await sleep(200);
    await p.goto(BASE + '/dashboard'); await sleep(500);
    ok('Menuepunkt in der Seitenleiste (Heute)', !!(await p.$('#sh-mem-btn')));
    await Promise.all([p.waitForURL(/\/gedaechtnis/), p.click('#sh-mem-btn')]);
    await until(async () => { const s = await st(p); return s && s.loaded; }, 20000);
    await until(() => p.evaluate(() => (window.__live || []).indexOf('live.hello') >= 0), 10000);
    let s = await st(p);
    ok('Seite geladen: WebGL an, Sterne geladen (Schnappschuesse/sensible nicht gezeigt)', s && s.n >= NROWS - 12 && s.shown < s.n && s.links > 1000, s);
    ok('Menuepunkt als aktuelle Seite markiert', await p.evaluate(() => document.getElementById('sh-mem-btn').getAttribute('aria-current') === 'page'));
    const px = await p.evaluate(() => window.HKMem3D.pixels());
    ok('Zeichenflaeche zeichnet (leuchtende Pixel, gruener Kern/Faeden)', px.lit > 2000 && px.green > 50, px);
    INFO(`WebGL: ${await p.evaluate(() => window.HKMem3D.renderer())}; Pixel ${JSON.stringify(px)}`);
    // 3895: volle Breite auch ueber 1200 px (die globale Regel main{max-width:1200px} galt frueher auch fuer #m3)
    const brt = () => p.evaluate(() => { const r = document.getElementById('m3').getBoundingClientRect(), sd = document.querySelector('.pages-side');
      return { l: Math.round(r.left), r: Math.round(r.right), vw: innerWidth, hid: document.body.classList.contains('side-hidden'),
               sw: sd ? Math.round(sd.getBoundingClientRect().right) : 0 }; });
    const voll = (b) => b.r === b.vw && (b.hid ? b.l === 0 : b.l >= b.sw - 1);
    await p.setViewportSize({ width: 1920, height: 900 }); await sleep(400);
    const b0 = await brt();
    ok('Breites Fenster (1920): Ansicht bis zum rechten Rand, links neben der Seitenleiste (3895)', voll(b0), b0);
    await p.click('#pg-side-btn'); await sleep(500);
    const b1 = await brt();
    ok('Breites Fenster, Seitenleiste umgeschaltet: weiter volle Breite (3895)', b1.hid !== b0.hid && voll(b1), b1);
    await p.click('#pg-side-btn'); await sleep(500);
    // 3895 Nachtrag (zweiter Pruefer): ein offenes Chat-Panel darf die Ansicht samt Detailfeld nicht ueberdecken
    if (await p.$('.cd-btn')) {
      await p.click('.cd-btn'); await sleep(600);
      const geo = () => p.evaluate(() => { const m = document.getElementById('m3').getBoundingClientRect(), cp = document.querySelector('.cd-panel'),
        t = document.getElementById('m3-tools').getBoundingClientRect(), sd = document.getElementById('m3-side');   // Lage ohne Ausblend-Verschiebung (.off)
        const r = cp && !cp.hidden ? cp.getBoundingClientRect() : null;
        return { open: document.body.classList.contains('cd-open'), mr: Math.round(m.right), vw: innerWidth, pl: r ? Math.round(r.left) : null,
                 tr: Math.round(t.right), sr: Math.round(m.left + sd.offsetLeft + sd.offsetWidth) }; });
      const c = await geo();
      ok('Chat-Panel offen (1920): Ansicht endet am Panel, Werkzeuge und Detailfeld davor (3895)', c.open && c.pl !== null
         && Math.abs(c.mr - c.pl) <= 1 && c.tr <= c.pl && c.sr <= c.pl, c);
      await p.click('.cd-close'); await sleep(600);
      const c2 = await geo();
      ok('Chat-Panel geschlossen: wieder volle Breite (3895)', !c2.open && c2.mr === c2.vw, c2);
    } else ok('Chat-Knopf vorhanden (Chat an)', false);
    await p.setViewportSize({ width: 1440, height: 900 }); await sleep(400);
    ok('Startanordnung "Nach Projekt" (aria-pressed)', s.layout === 'projekt' && await p.evaluate(() => document.querySelector('#m3-lay [data-l=projekt]').getAttribute('aria-pressed') === 'true'), s.layout);
    const legend = await p.evaluate(() => [...document.querySelectorAll('#m3-legend button')].map((b) => b.textContent));
    ok('Legende mit Arten und Anzahl', legend.length >= 5 && legend.some((t) => /^.*Fakt\d+$/.test(t)), legend);
    ok('Projekt-Beschriftungen und Ringe sichtbar', await p.evaluate(() => [...document.querySelectorAll('#m3-labels .m3-lb')].filter((e) => e.style.display !== 'none').length >= 9));
    ok('Faeden-Zahl und Untertitel', /Erinnerungen · \d+ Fäden/.test(await p.textContent('#m3-sub')), await p.textContent('#m3-sub'));
    // Bildrate grob (Software-WebGL auf der Testmaschine: Untergrenze)
    const fps = await p.evaluate(async () => { const a = window.HKMem3D.state().frames; await new Promise((r) => setTimeout(r, 3000)); return (window.HKMem3D.state().frames - a) / 3; });
    INFO(`Bildrate beim Drehen (${s.shown} Sterne, ${s.links} Faeden, 1440x900, SwiftShader ohne GPU): ${fps.toFixed(1)} Bilder/s`);
    ok('Drehen: Schleife laeuft (Bilder pro Sekunde > 3 auch ohne GPU)', fps > 3, fps);
    await sleep(1200);
    await shot(p, 'desktop-projekt');

    // Anordnung umschalten, nach dem Neuladen noch da
    await p.click('#m3-lay [data-l=aehnlich]');
    await until(async () => (await st(p)).layout === 'aehnlich', 3000);
    await sleep(2500);
    ok('Umschalter: "Nach Ähnlichkeit" aktiv, Wolken beschriftet', (await st(p)).layout === 'aehnlich'
      && await p.evaluate(() => document.querySelector('#m3-lay [data-l=aehnlich]').getAttribute('aria-pressed') === 'true'
        && document.querySelectorAll('#m3-labels .m3-lb.sec').length >= 4));
    await shot(p, 'desktop-aehnlich');
    await sleep(500);
    await openRaum(p);
    ok('Anordnung bleibt nach dem Neuladen (je Konto gespeichert)', (await st(p)).layout === 'aehnlich', await st(p));
    await p.click('#m3-lay [data-l=projekt]');
    await sleep(600);

    // Klick waehlt, Kern, Esc
    ok('ohne Bewegung schlaeft die Schleife', await still(p));
    const f0 = (await st(p)).frames; await sleep(1200);
    ok('schlafende Schleife zeichnet nicht weiter', (await st(p)).frames === f0, [(await st(p)).frames, f0]);
    const tg = await target(p);
    ok('ein Stern liegt frei zum Anklicken', !!tg, tg);
    if (tg) {
      await p.mouse.move(tg.x, tg.y); await sleep(300);
      ok('Hover zeigt den Tooltip mit Titel', await p.evaluate((t) => { const e = document.getElementById('m3-tip'); return e.classList.contains('on') && e.textContent.indexOf(t) >= 0; }, tg.t));
      await p.mouse.click(tg.x, tg.y);
      await until(async () => (await st(p)).sel === tg.id, 3000);
      s = await st(p);
      const side = await p.evaluate(() => { const e = document.getElementById('m3-side'); const a = e.querySelector('a.m3-open'); return { off: e.classList.contains('off'), t: e.textContent, href: a && a.getAttribute('href'), live: e.getAttribute('aria-live') }; });
      ok('Klick waehlt den Stern: Seitenleiste mit Titel, Abrufen, Bewusstheit, "Verknüpft mit"', s.sel === tg.id && !side.off && side.t.indexOf(tg.t) >= 0
        && /Abrufe/.test(side.t) && /Bewusstheit/.test(side.t) && /Verknüpft mit/.test(side.t) && side.live === 'polite', [s.sel, side]);
      ok('"Seite öffnen" verweist auf die Zeile', side.href === '/notes#' + tg.id, side.href);
      await until(async () => !(await st(p)).running, 6000);
      await shot(p, 'auswahl');
      // Pruefer 3771: Stern-Namen liegen nie auf anderen Beschriftungen (Projekt-Namen sind mittig verschoben, nicht nach oben)
      const lap = await p.evaluate(() => {
        const L = [...document.querySelectorAll('#m3-labels .m3-lb')].filter((e) => e.style.display !== 'none' && e.offsetWidth)
          .map((e) => ({ t: e.textContent, star: e.className === 'm3-lb', r: e.getBoundingClientRect() }));
        const out = [];
        L.forEach((a) => { if (a.star) L.forEach((b) => { if (a !== b && Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left) > 4 && Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top) > 4) out.push([a.t, b.t]); }); });
        return out;
      });
      ok('Stern-Beschriftungen ueberdecken keine anderen Beschriftungen', !lap.length, lap);
      const lk = await p.$('#m3-side .m3-lk');
      if (lk) {
        const lid = +(await lk.getAttribute('data-id'));
        await lk.click();
        ok('"Verknüpft mit" springt zum verknüpften Stern', await until(async () => (await st(p)).sel === lid, 3000), lid);
      }
      await p.keyboard.press('Escape');
      ok('Esc setzt zurueck (keine Auswahl, Seitenleiste zu)', await until(async () => { const x = await st(p); return x.sel === null && !x.side; }, 3000), await st(p));
    }
    await until(async () => !(await st(p)).running, 8000);
    const core = await p.evaluate(() => window.HKMem3D.core());
    await p.mouse.click(core.x, core.y);
    await until(async () => (await st(p)).sel === 'core', 3000);
    ok('Klick auf den Ich-Kern: Titel und Text der gebundenen Seite', (await st(p)).sel === 'core'
      && /Ich-Kern der Sternwarte/.test(await p.textContent('#m3-side')) && /erfundene Archivarin/.test(await p.textContent('#m3-side')), await p.textContent('#m3-side'));
    await p.keyboard.press('Escape'); await sleep(300);

    // Legende filtert, Schnappschuesse, sensible
    const sh0 = (await st(p)).shown;
    await p.click('#m3-legend button >> nth=0'); await sleep(200);
    const sh1 = (await st(p)).shown;
    ok('Legende: Klick blendet eine Art aus (aria-pressed false)', sh1 < sh0 && await p.evaluate(() => document.querySelector('#m3-legend button').getAttribute('aria-pressed') === 'false'), [sh0, sh1]);
    await p.click('#m3-legend button >> nth=0'); await sleep(200);
    ok('Legende: zweiter Klick zeigt sie wieder', (await st(p)).shown === sh0);
    await p.click('#m3-snap'); await sleep(200);
    ok('Schnappschüsse erst auf Knopfdruck (3 mehr)', (await st(p)).shown === sh0 + 3 && await p.evaluate(() => document.getElementById('m3-snap').getAttribute('aria-pressed') === 'true'), [(await st(p)).shown, sh0]);
    await p.click('#m3-snap'); await sleep(200);
    const n0 = (await st(p)).n;
    ok('Schalter "Sensible" sichtbar (es gibt sensible Zeilen), aus', await p.isVisible('#m3-sens') && !(await st(p)).sens);
    await p.click('#m3-sens');
    await until(async () => (await st(p)).n > n0, 6000);
    ok('Sensible nur mit Schalter: mehr Sterne', (await st(p)).sens && (await st(p)).n > n0, [(await st(p)).n, n0]);
    await openRaum(p);
    ok('Sensibel-Schalter wird nicht gemerkt (nach Neuladen aus)', !(await st(p)).sens && (await st(p)).n === n0, await st(p));

    // Suche: nur hervorheben
    await still(p);
    const nl = await p.evaluate(() => window.__live.filter((x) => x === 'memory.recalled').length);
    const anyT = 'Kometenstaub im Messingfernrohr', anyQ = 'Kometenstaub im Messingfernrohr ausfegen';
    await p.fill('#m3-q', anyQ); await p.click('#m3-go');
    await until(async () => (await st(p)).find, 6000);
    const sideF = await p.textContent('#m3-side');
    ok('Suche: Treffer in der Seitenleiste, Hinweis "zählt nicht als Abruf"', (await st(p)).find && /zählt nicht als Abruf/.test(sideF) && sideF.indexOf(anyT) >= 0, sideF.slice(0, 300));
    await sleep(1500);
    ok('Suche: kein Live-Ereignis memory.recalled', await p.evaluate(() => window.__live.filter((x) => x === 'memory.recalled').length) === nl);
    ok('Suche: Abrufe der Zeile unveraendert', rig('hits', E.SAGA_USER, String(R.uniq[anyT])).hits === (await node(p, R.uniq[anyT])).abr);
    await p.keyboard.press('Escape');

    // Live-Puls bei echtem recall
    await until(async () => !(await st(p)).running, 10000);
    const rid = R.uniq[anyT], before = await node(p, rid);
    const rr = await recall(R.token, anyQ);
    ok('recall ueber REST findet die Zeile', (rr.treffer || []).some((x) => x.id === rid), rr);
    const up = await until(async () => { const n = await node(p, rid); return n.rise && n.abr === before.abr + 1 ? n : null; }, 6000);
    ok('Live: Treffer steigt auf, Abrufe +1 ohne Neuladen', !!up, [before, await node(p, rid)]);
    const sP = await st(p);
    ok('Live: Puls-Ringe und Strahlen vom Kern, Schleife laeuft, Seitenleiste "Gerade erinnert"', sP.pulses > 0 && sP.beams > 0 && sP.running
      && /Gerade erinnert/.test(await p.textContent('#m3-side')), sP);
    await sleep(2500);
    const mid = await node(p, rid);
    ok('Live: der Stern ist zum Kern aufgestiegen (Abstand < 3,3)', mid.r < 3.3, mid);
    await sleep(4200);
    const after = await node(p, rid);
    ok('Live: nach ~6 s sinkt er zurueck - naeher als vorher (Bewusstheit gestiegen)', !after.rise && after.home < before.home && after.b > before.b, [before.home, after.home, before.b, after.b]);
    ok('Desktop: keine Seitenfehler', !p.errs.length, p.errs);
    await p.context().close();

    // --- prefers-reduced-motion -----------------------------------------------------------------------------------------
    const m = await session(br, E.SAGA_USER, E.SAGA_PASS, { reducedMotion: 'reduce' });
    await openRaum(m);
    s = await st(m);
    ok('weniger Bewegung: kein Drehen, Schleife schlaeft', s.rm && !s.spin && await until(async () => !(await st(m)).running, 4000), s);
    const rid2 = R.uniq['Glockenblumen-Orakel am Brunnen'], b2 = await node(m, rid2);
    await recall(R.token, 'Glockenblumen-Orakel bei Vollmond mit Tauperlen');
    await until(async () => (await node(m, rid2)).abr === b2.abr + 1, 6000);
    await sleep(150);
    const s2 = await st(m), n2 = await node(m, rid2);
    ok('weniger Bewegung: kein Aufsteigen, ruhiger Ring statt Puls, Stern sofort an neuer Stelle', s2.rising === 0 && s2.pulses > 0 && !n2.rise
      && Math.abs(n2.r - n2.home) < 1e-6, [s2, n2]);
    await sleep(500);
    const s3 = await st(m);
    ok('weniger Bewegung: Ring steht ohne Animationsschleife', s3.pulses > 0 && !s3.running, s3);
    ok('weniger Bewegung: Ring nach ~4 s weg, Schleife schlaeft wieder', await until(async () => { const x = await st(m); return !x.pulses && !x.running; }, 7000), await st(m));
    ok('weniger Bewegung: keine Seitenfehler', !m.errs.length, m.errs);
    await m.context().close();

    // --- Handy -----------------------------------------------------------------------------------------------------------
    const h = await session(br, E.SAGA_USER, E.SAGA_PASS, { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
    // Pruefer 3771: Erreichbarkeit am Handy - die Tab-Leiste hat keinen Eintrag, der Weg fuehrt ueber die Seitenleiste
    await h.goto(BASE + '/notes'); await sleep(800);
    await h.tap('.mob-tab[data-act=pages]'); await sleep(700);
    const mbN = await h.isVisible('#pg-mem-btn');
    ok('Handy: Seiten -> Seitenleiste -> Menuepunkt "Gedächtnis" sichtbar', mbN);
    if (mbN) await Promise.all([h.waitForURL(/\/gedaechtnis/, { timeout: 8000 }).catch(() => {}), h.tap('#pg-mem-btn')]);
    ok('Handy: Antippen in den Seiten fuehrt zu /gedaechtnis', /\/gedaechtnis/.test(h.url()), h.url());
    await openRaum(h);
    s = await st(h);
    ok('Handy: Legende aus, Kamera weiter weg (>= 36)', !(await h.isVisible('#m3-legend')) && s.goalR >= 36, s);
    const tabs = await h.evaluate(() => { const t = document.getElementById('mob-tabs'); if (!t) return null; const r = t.getBoundingClientRect(); return { vis: getComputedStyle(t).display !== 'none', top: r.top }; });
    const box = await h.evaluate(() => { const r = document.getElementById('m3').getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; });
    ok('Handy: Tab-Leiste bleibt erreichbar (Raum endet darueber)', tabs && tabs.vis && box.bottom <= tabs.top + 1, [tabs, box]);
    ok('Handy: Knoepfe mindestens 44 px hoch', await h.evaluate(() => [...document.querySelectorAll('#m3-tools button:not([hidden]), #m3-go')].every((b) => b.getBoundingClientRect().height >= 43.5)));
    await still(h);
    await h.evaluate(() => { document.getElementById('m3-tools').scrollLeft = 0; });
    await shot(h, 'mobil');
    await h.evaluate(() => { const H = window.HKMem3D; const id = H.ids().find((i) => H.node(i).show); H.select(id); });
    await until(async () => !(await st(h)).running, 6000);
    const sheet = await h.evaluate(() => { const r = document.getElementById('m3-side').getBoundingClientRect(); return { h: r.height, top: r.top, vh: innerHeight }; });
    ok('Handy: Seitenleiste als Blatt unten, hoechstens 42 % hoch', sheet.h <= sheet.vh * 0.42 + 2 && sheet.top > sheet.vh * 0.45, sheet);
    const selp = await h.evaluate(() => { const H = window.HKMem3D, id = H.state().sel; return H.node(id); });
    ok('Handy: ausgewaehlter Stern steht ueber dem Blatt (nicht verdeckt)', selp && selp.y != null && selp.y < sheet.top - 10, [selp && selp.y, sheet.top]);
    await shot(h, 'mobil-auswahl');
    const xb = await h.$('#m3-side .m3-x');
    const xr = xb && await xb.boundingBox();
    ok('Handy: Schliessen-Knopf mindestens 44 px', xr && xr.width >= 43.5 && xr.height >= 43.5, xr);
    await xb.tap();
    ok('Handy: Antippen von x schliesst', await until(async () => !(await st(h)).side, 3000));
    const R0 = (await st(h)).goalR;
    const cdp = await h.context().newCDPSession(h);
    const c0 = await h.evaluate(() => { const r = document.getElementById('m3-cv').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; });
    const tp = (d) => [{ x: c0.x - d, y: c0.y, id: 1 }, { x: c0.x + d, y: c0.y, id: 2 }];
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: tp(30) });
    for (let d = 40; d <= 120; d += 20) await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: tp(d) });
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await sleep(300);
    ok('Handy: zwei Finger auseinander zoomen hinein', (await st(h)).goalR < R0 * 0.6, [R0, (await st(h)).goalR]);
    ok('Handy: keine Seitenfehler', !h.errs.length, h.errs);
    await h.context().close();

    // --- Graph bleibt wie er ist (nur Bild und kurze Pruefung) ------------------------------------------------------------
    const g = await session(br, E.SAGA_USER, E.SAGA_PASS);
    await g.goto(BASE + '/notes?graph=1&t=' + Date.now());
    const gOk = await until(() => g.evaluate(() => window.HKGraph && HKGraph.current() && HKGraph.current().view.nodes.length > 5), 15000);
    ok('bestehender Graph oeffnet weiter (/notes?graph=1)', !!gOk);
    await sleep(4000);
    await shot(g, 'graph-nachher');
    ok('Graph: keine Seitenfehler', !g.errs.length, g.errs);
    await g.context().close();
  } catch (e) {
    console.error(e);
    ok('Ablauf ohne Ausnahme', false, String(e && e.stack || e));
  } finally {
    try { rig('clean', E.SAGA_USER); } catch (e) { /* egal */ }
    await br.close();
    fake.kill();
  }
  info.forEach((s) => console.log('INFO ' + s));
  const n = res.filter(Boolean).length;
  console.log(`\nBROWSER-GEDAECHTNIS-3D ${n}/${res.length} - ` + (n === res.length && n ? 'ALLES GRUEN' : 'FEHLER'));
  process.exit(n === res.length && n ? 0 : 1);
})();
