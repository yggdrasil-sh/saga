// Saga - "Heute" ohne Layout-Spruenge beim Laden (Bugs-DB 2548, 2724). Gemessen wird der Cumulative Layout Shift
// (Chromium) beim Neuladen; alle /api-Antworten kommen 300 ms spaeter, damit die spaet geladenen Teile ("Weitermachen",
// Aufgabenleiste, Knopf "Frage ...") sicher nach dem ersten Bild da sind. Faelle: Seitenleiste/Aufgabenleiste offen und
// eingeklappt (je Browser gemerkt: hk-pg-side, hk-rail) bei 1440 und 1920 px sowie 390 px. Dazu: der gemerkte Zustand
// steht schon ohne side.js/notes.js am <body>.
// Richtet sich selbst ein: tests/kollegin_heute_setup.py (--setup/--teardown, Konto mit KI). Env: SAGA_BASE, PY.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const { execFileSync } = require('child_process');
const path = require('path');
const E = process.env, BASE = E.SAGA_BASE || 'http://127.0.0.1:8940', PY = E.PY || 'python';
const R = [];
const ok = (n, c, x) => { R.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' ' + JSON.stringify(x === undefined ? '' : x).slice(0, 900))); };
const py = (...a) => JSON.parse(execFileSync(PY, [path.join(__dirname, 'kollegin_heute_setup.py'), ...a], { env: E, encoding: 'utf8' }).trim().split('\n').pop());
const errs = [];

async function login(br, cfg, vp, store) {
  const ctx = await br.newContext({ viewport: vp, locale: 'de-DE', timezoneId: 'Europe/Berlin' });
  await ctx.addInitScript((s) => {
    try { for (const k in s) if (localStorage.getItem('t-init') !== '1') localStorage.setItem(k, s[k]); localStorage.setItem('t-init', '1'); } catch (e) { /* egal */ }
    window.__cls = 0; window.__ls = [];
    new PerformanceObserver((l) => {
      for (const e of l.getEntries()) if (!e.hadRecentInput) {
        window.__cls += e.value;
        window.__ls.push([+e.value.toFixed(4), Math.round(e.startTime), (e.sources || []).map((x) => x.node ? (x.node.id || x.node.className || x.node.nodeName) + ':' + Math.round(x.previousRect.x) + ',' + Math.round(x.previousRect.y) + '>' + Math.round(x.currentRect.x) + ',' + Math.round(x.currentRect.y) : '?').join(' ').slice(0, 160)]);
      }
    }).observe({ type: 'layout-shift', buffered: true });
  }, store);
  const p = await ctx.newPage(); p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', cfg.an); await p.fill('input[name=password]', cfg.pw);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  return { ctx, p };
}
const slow = (p) => p.route('**/api/**', async (r) => {
  if (/\/api\/live/.test(r.request().url())) return r.continue();
  await new Promise((res) => setTimeout(res, 300)); await r.continue().catch(() => {});
});
async function laden(p) {
  await p.goto(BASE + '/dashboard'); await p.waitForLoadState('load'); await p.waitForTimeout(1800);
  return p.evaluate(() => ({ cls: +window.__cls.toFixed(4), ls: window.__ls }));
}

(async () => {
  const cfg = py('--setup');
  await new Promise((r) => setTimeout(r, 5600));                 // Einstellungen im Server 5 s zwischengespeichert
  const br = await chromium.launch(E.PW_CHANNEL ? { channel: E.PW_CHANNEL } : {});
  try {
    // Testdaten: vier zuletzt geoeffnete Seiten
    const s = await login(br, cfg, { width: 1440, height: 900 }, {});
    const ids = [];
    for (let i = 1; i <= 4; i++) {
      ids.push(await s.p.evaluate((t) => fetch('/api/notes', { method: 'POST', headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ title: t }) }).then((r) => r.json()).then((d) => d.id), 'Sprung ' + i));
    }
    // Kennenlernen-Karte (einmalig, saga.js) beantworten - sonst verschiebt sie beim ersten Besuch alles darunter
    const ct = await s.p.evaluate(async () => {
      const st = await fetch('/api/ai/status').then((r) => r.json()), it = st.intro || {};
      return (await fetch('/api/ai/consent', { method: 'POST', headers: { 'X-Saga': '1', 'Content-Type': 'application/json' },
        body: JSON.stringify({ answer: 'later', version: it.version, host: it.host }) })).status;
    });
    ok('Kennenlernen-Karte mit "Jetzt nicht" beantwortet', ct === 200, ct);
    await s.ctx.close();
    const recent = { 'hk-pg-recent': JSON.stringify(ids) };
    const faelle = [
      ['1440 px, alles offen', { width: 1440, height: 900 }, {}],
      ['1920 px, alles offen', { width: 1920, height: 1000 }, {}],
      ['1920 px, Seitenleiste eingeklappt', { width: 1920, height: 1000 }, { 'hk-pg-side': '0' }],
      ['1440 px, Aufgabenleiste eingeklappt', { width: 1440, height: 900 }, { 'hk-rail': '0' }],
      ['1920 px, beide eingeklappt', { width: 1920, height: 1000 }, { 'hk-pg-side': '0', 'hk-rail': '0' }],
      ['390 px', { width: 390, height: 844 }, {}],
    ];
    for (const [name, vp, st] of faelle) {
      const { ctx, p } = await login(br, cfg, vp, Object.assign({}, recent, st));
      await slow(p);
      await laden(p);                                            // einmal warm (gemerkte Hoehen)
      const m = await laden(p);
      console.log('     ' + name + ': CLS ' + m.cls + ' ' + JSON.stringify(m.ls));
      ok(name + ': CLS beim Neuladen < 0,05', m.cls < 0.05, m);
      // 2724: Termine-Block und Knopf "Frage ..." halten ihren Platz - nichts verschiebt die Aufgabenleiste, Gesamtwert < 0,02
      ok(name + ': Aufgabenleiste springt nicht, CLS gesamt < 0,02', m.cls < 0.02 && !/rail-(head|add|list)/.test(JSON.stringify(m.ls)), m);
      const z = await p.evaluate(() => ({ cards: document.querySelectorAll('#hz-cards .hz-card').length, ai: !document.getElementById('hz-ai').hidden,
        side: document.body.classList.contains('side-hidden'), rail: document.body.classList.contains('rail-on') }));
      ok(name + ': Inhalt da (4 Karten, Frage-Knopf), Leisten wie gemerkt', z.cards === 4 && z.ai && z.side === (st['hk-pg-side'] === '0') && z.rail === (st['hk-rail'] !== '0'), z);
      // ohne side.js/notes.js: Zustand kommt schon vor dem ersten Bild
      await p.route('**/static/side.js*', (r) => r.fulfill({ contentType: 'application/javascript', body: '' }));
      await p.route('**/static/notes.js*', (r) => r.fulfill({ contentType: 'application/javascript', body: '' }));
      const n = errs.length;
      await p.goto(BASE + '/dashboard'); await p.waitForLoadState('load');
      const y = await p.evaluate(() => ({ side: document.body.classList.contains('side-hidden'), rail: document.body.classList.contains('rail-on') }));
      errs.length = n;
      ok(name + ': eingeklappte Leisten stehen vor side.js/notes.js fest', y.side === (st['hk-pg-side'] === '0') && y.rail === (st['hk-rail'] !== '0'), y);
      await ctx.close();
    }

    // Fehlerwege: schlaegt eine Anfrage fehl (HTTP 500 oder Netz weg), bleibt keine Reservierung stehen (keine Leerzeile)
    const VP = { width: 390, height: 844 };
    for (const [teil, muster] of [['ai', '**/api/ai/status*'], ['cal', '**/api/settings/calendars*'], ['recent', '**/api/notes']]) {
      for (const art of ['HTTP 500', 'Netz weg']) {
        const { ctx, p } = await login(br, cfg, teil === 'cal' ? { width: 1440, height: 900 } : VP, recent);
        await laden(p);
        const vorher = await p.evaluate((n) => ((JSON.parse(localStorage.getItem('hk-heute-platz') || '{}').p) || {})[n], teil);
        await p.route(muster, (r) => (art === 'Netz weg' ? r.abort() : r.fulfill({ status: 500, contentType: 'application/json', body: '{"error":"x"}' })));
        await laden(p);
        const z = await p.evaluate((n) => {
          const e = document.getElementById({ ai: 'hz-ai', cal: 'rail-cal', recent: 'hz-recent' }[n]);
          return { res: document.documentElement.classList.contains('hz-platz-' + n), hoch: e.getClientRects().length ? Math.round(e.getBoundingClientRect().height) : 0,
            min: getComputedStyle(e).minHeight, leer: n === 'ai' && getComputedStyle(e).display !== 'none' };
        }, teil);
        ok(teil + ', ' + art + ': Reservierung losgelassen, keine Leerflaeche', vorher > 0 && !z.res && !z.leer && (z.min === '0px' || z.min === 'auto'), { vorher, z });
        await ctx.close();
      }
    }

    // Gemerkte Werte streng pruefen: nur endliche Zahlen in Grenzen, Unfug im Speicher wirft nichts
    {
      const { ctx, p } = await login(br, cfg, VP, recent);
      for (const u of ['**/static/app.js*', '**/static/calendar.js*', '**/static/ai.js*']) await p.route(u, (r) => r.fulfill({ contentType: 'application/javascript', body: '' }));
      await p.goto(BASE + '/dashboard');
      const lies = async (roh) => {
        await p.evaluate((s) => localStorage.setItem('hk-heute-platz', s), roh);
        const n = errs.length;
        await p.goto(BASE + '/dashboard'); await p.waitForLoadState('load');
        const k = await p.evaluate(() => ['recent', 'cal', 'ai'].filter((x) => document.documentElement.classList.contains('hz-platz-' + x)));
        return { k: k.join(), neu: errs.slice(n) };
      };
      const w = VP.width;
      for (const [name, roh, soll] of [
        ['Objekt mit toString', '{"w":' + w + ',"p":{"recent":{"toString":0},"cal":{"valueOf":0,"toString":0},"ai":120}}', 'ai'],
        ['Text, Liste, Wahrheitswert', '{"w":' + w + ',"p":{"recent":"50","cal":[50],"ai":true}}', ''],
        ['unendlich, negativ, zu gross', '{"w":' + w + ',"p":{"recent":1e999,"cal":-5,"ai":100000}}', ''],
        ['p ist keine Sammlung', '{"w":' + w + ',"p":"recent"}', ''],
        ['kaputtes JSON', '{', ''],
        ['gute Zahlen', '{"w":' + w + ',"p":{"recent":200,"cal":300,"ai":120}}', 'recent,cal,ai'],
      ]) {
        const r = await lies(roh);
        ok('Speicher ' + name + ': nur gute Zahlen reserviert, kein Fehler', r.k === soll && !r.neu.length, r);
      }
      await ctx.close();
    }
  } finally {
    await br.close();
    if (!E.KEEP) py('--teardown');
  }
  if (errs.length) ok('keine Skriptfehler', false, errs.slice(0, 5));
  const bad = R.filter((x) => !x).length;
  console.log(`\n${R.length - bad}/${R.length} OK` + (bad ? '' : ' - ALLES GRUEN'));
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); try { if (!E.KEEP) py('--teardown'); } catch (x) { /* egal */ } process.exit(1); });
