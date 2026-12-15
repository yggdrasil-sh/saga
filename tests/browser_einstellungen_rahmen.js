// Saga 3681 (UI-Rework 2/5, Scheibe 1) - Korrekturen am Rahmen der Einstellungsseite (aus 3680):
//  1. Fokusring um den Seitentitel nur bei Tastaturbedienung (Maus: outline none; Tastatur: Ring; Fokusreihenfolge bleibt).
//  2. HKSettings.close() aus dem Programm und der Neuladen-Fall legen keinen zusaetzlichen Verlaufseintrag hinterlassen;
//     Zurueck im Browser schliesst weiter; Bereichswechsel nutzt replaceState.
//  3. Unter 1100 px stehen die Sprungmarken-Chips („Auf dieser Seite“) unter dem Seitentitel, nicht darueber.
//   SAGA_BASE=… SAGA_USER=… SAGA_PASS=… node tests/browser_einstellungen_rahmen.js
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const E = process.env, BASE = E.SAGA_BASE, USER = E.SAGA_USER, PASS = E.SAGA_PASS;
if (!BASE || !USER || !PASS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS setzen'); process.exit(2); }
let fails = 0, n = 0;
const ok = (c, m, x) => { n++; if (c) console.log('OK  ', m); else { fails++; console.log('FEHL', m, x === undefined ? '' : JSON.stringify(x)); } };
(async () => {
  const b = await chromium.launch({ channel: E.PW_CHANNEL || undefined }), errs = [];
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 }, locale: 'de-DE' });
  const p = await ctx.newPage(); p.on('pageerror', e => errs.push(String(e)));
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  const gone = async () => { for (let i = 0; i < 30; i++) { if (!(await p.$('.hk-dialog-set'))) return true; await p.waitForTimeout(100); } return false; };
  const isOpen = async () => !!(await p.$('.hk-dialog-set'));
  const ring = () => p.evaluate(() => { const a = document.activeElement, c = getComputedStyle(a); return { id: a.id, st: c.outlineStyle, w: c.outlineWidth, di: (document.querySelector('.es-page') || {}).dataset && document.querySelector('.es-page').dataset.input }; });

  // ---- 1. Fokusring
  await p.goto(BASE + '/dashboard'); await p.waitForTimeout(800);
  await p.mouse.click(5, 300);                                         // Mausklick auf die Seite
  await p.evaluate(() => HKSettings.open('security')); await p.waitForTimeout(2600);   // nach dem Aufblitzen (es-flash) des Abschnitts
  let r = await ring();
  ok(r.id === 'hk-pane-h-security' && r.st === 'none', 'Fokus: Titel hat den Fokus, per Maus/Programm geöffnet -> kein Ring', r.st === 'none' ? r : { r, cls: await p.evaluate(() => { const e = document.activeElement, o = [e.className]; for (const sh of document.styleSheets) { let rs; try { rs = sh.cssRules; } catch (x) { continue; } for (const ru of rs) { if (ru.selectorText && /outline/.test(ru.cssText) && (() => { try { return e.matches(ru.selectorText.replace(/:focus(-visible)?/g, '')) } catch (x) { return false } })()) o.push(ru.cssText.slice(0, 160)); } } return o; }) });
  await p.click('#hk-tab-push'); await p.waitForTimeout(500);
  r = await ring();
  ok(r.id === 'hk-pane-h-push' && r.st === 'none', 'Fokus: Bereichswechsel per Mausklick -> Fokus auf dem Titel, kein Ring', r);
  await p.focus('#hk-tab-push'); await p.keyboard.press('ArrowDown'); await p.waitForTimeout(400);
  await p.keyboard.press('Enter'); await p.waitForTimeout(500);
  r = await ring();
  ok(r.id.indexOf('hk-pane-h-') === 0 && r.st === 'solid' && parseFloat(r.w) >= 2, 'Fokus: Bereichswechsel per Tastatur -> Titel mit sichtbarem Ring', r);
  await p.click('#hk-tab-push'); await p.waitForTimeout(500);
  r = await ring();
  ok(r.st === 'none', 'Fokus: danach wieder Maus -> Ring wieder weg', r);
  ok(await p.evaluate(() => document.querySelector('.hk-set:not([hidden]) h3, .hk-set:not([hidden]) [tabindex="-1"]').getAttribute('tabindex') === '-1'), 'Fokus: Titel bleibt programmatisch fokussierbar (tabindex -1, Ansage bleibt)');
  await p.keyboard.press('Escape'); await gone();

  // ---- 2. Verlauf
  await p.goto(BASE + '/dashboard'); await p.waitForTimeout(800);
  await p.evaluate(() => { location.hash = 'vorher'; }); await p.waitForTimeout(200);
  const len0 = await p.evaluate(() => history.length);
  await p.evaluate(() => HKSettings.open('push')); await p.waitForTimeout(500);
  ok(await p.evaluate(() => history.length) === len0 + 1, 'Verlauf: Öffnen legt genau einen Eintrag an');
  await p.click('#hk-tab-security'); await p.waitForTimeout(400); await p.click('#hk-tab-account'); await p.waitForTimeout(400);
  ok(await p.evaluate(() => history.length) === len0 + 1 && /settings=account/.test(p.url()), 'Verlauf: Bereichswechsel per replaceState (kein weiterer Eintrag)', { len: await p.evaluate(() => history.length), u: p.url() });
  await p.evaluate(() => HKSettings.close()); await gone(); await p.waitForTimeout(600);
  ok(!(await isOpen()) && !/settings=/.test(p.url()) && /#vorher$/.test(p.url()), 'Verlauf: close() aus dem Programm führt zum Eintrag davor (Adresse ohne ?settings=)', p.url());
  await p.goBack(); await p.waitForTimeout(700);
  ok(!(await isOpen()) && !/#vorher/.test(p.url()), 'Verlauf: ein einziges Zurück verlässt danach die Seite davor - kein Zwischeneintrag der Einstellungen', p.url());
  await p.goForward(); await p.waitForTimeout(500);
  ok(!(await isOpen()), 'Verlauf: Vor öffnet nach close() nicht erneut die Einstellungen', p.url());
  // Neuladen mit offener Seite: ein Zurueck schliesst; kein Doppeleintrag
  await p.goto(BASE + '/dashboard'); await p.waitForTimeout(600);
  await p.evaluate(() => HKSettings.open('calendar')); await p.waitForTimeout(500);
  const lenR = await p.evaluate(() => history.length);
  await p.reload(); await p.waitForTimeout(2200);
  ok(await isOpen() && await p.evaluate(() => history.length) === lenR, 'Verlauf: Neuladen übernimmt den vorhandenen Eintrag (kein zusätzlicher)', { l: await p.evaluate(() => history.length), lenR });
  await p.evaluate(() => HKSettings.close()); await gone(); await p.waitForTimeout(600);
  ok(!(await isOpen()) && await p.evaluate(() => history.length) === lenR && !/settings=/.test(p.url()), 'Verlauf: nach Neuladen + close() steht man auf dem Eintrag davor', p.url());
  await p.goBack(); await p.waitForTimeout(700);
  ok(!/dashboard$/.test(p.url()) || !(await isOpen()), 'Verlauf: ein Zurück geht weiter zurück, öffnet die Einstellungen nicht', p.url());
  // Zurueck im Browser schliesst
  await p.goto(BASE + '/dashboard'); await p.waitForTimeout(600);
  await p.evaluate(() => HKSettings.open('help')); await p.waitForTimeout(500);
  await p.goBack(); await p.waitForTimeout(600);
  ok(!(await isOpen()), 'Verlauf: Zurück im Browser schließt die Einstellungen');

  // ---- 3. Sprungmarken unter dem Titel
  const pos = () => p.evaluate(() => {
    const h = document.querySelector('.hk-dialog-set .es-coll'), c = document.querySelector('.hk-dialog-set .es-toc-coll');
    return h && c && { h: Math.round(h.getBoundingClientRect().top), c: Math.round(c.getBoundingClientRect().top), vis: c.getClientRects().length > 0, toc: getComputedStyle(c).display };
  });
  await p.setViewportSize({ width: 1000, height: 900 });
  await p.evaluate(() => HKSettings.open('services')); await p.waitForTimeout(900);
  let q = await pos();
  ok(q && q.vis && q.c > q.h, 'Sprungmarken: unter 1100 px stehen die Chips unter dem Seitentitel', q);
  await p.keyboard.press('Escape'); await gone();
  await p.evaluate(() => HKSettings.open('access')); await p.waitForTimeout(900);
  q = await pos();
  ok(q && q.vis && q.c > q.h, 'Sprungmarken: ebenso auf „API & Zugriffe“', q);
  await p.keyboard.press('Escape'); await gone();
  await p.setViewportSize({ width: 1440, height: 900 });
  await p.evaluate(() => HKSettings.open('services')); await p.waitForTimeout(900);
  q = await pos();
  ok(q && q.toc !== 'none', 'Sprungmarken: ab 1100 px rechts als Liste „Auf dieser Seite“', q);
  ok(errs.length === 0, 'keine Skriptfehler', errs);
  console.log(fails ? `FEHLER: ${fails} von ${n}` : `ALLES GRUEN (${n} Pruefungen)`);
  await b.close(); process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
