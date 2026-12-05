// Messung (Ticket 3156): Seite mit ~17000 Zeichen Text und eingebetteter Datenbank (300 Zeilen, 14 Spalten) am Handy.
// Alles synthetisch. Misst unter CPU-Drosselung (CDP Emulation.setCPUThrottlingRate): Zeit bis erster Text, Zeit bis
// Tabelle/Board steht, Long Tasks (Summe/Blockierzeit), DOM-Knoten der Einbettung, Layout-Verschiebungen (CLS), dazu
// Bilder kurz nach dem Laden. Keine Pruefreihe (kein ALLES GRUEN), nur Zahlen als JSON-Zeilen.
// Lokal: HK_TEST_BASE=http://127.0.0.1:8099 [CK=<Cookie>] [ROWS=300] [THROTTLE=4] [REPS=3] [SHOTS=<ordner>] node tools/perf-db-einbettung.js
'use strict';
const PW = require(process.env.PLAYWRIGHT || 'playwright');
const fs = require('fs');
const { execFileSync } = require('child_process');
const BASE = process.env.HK_TEST_BASE;
if (!BASE) { console.error('HK_TEST_BASE setzen'); process.exit(2); }
const PYC = `
import base64, json, os, sys, time
from itsdangerous import TimestampSigner
import auth
u = "perf-a"
if not auth.get_user(u):
    auth.create_user(u, "Perf-Pass-1234", "PERF")
print(TimestampSigner(os.environ["SESSION_SECRET"]).sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5}).encode())).decode())
`;
const CK = process.env.CK || execFileSync('python', ['-c', PYC], { env: process.env }).toString().trim();
const SHOTS = process.env.SHOTS || '/tmp/perf-3156';
const ROWS = +(process.env.ROWS || 300), THROTTLE = +(process.env.THROTTLE || 4), REPS = +(process.env.REPS || 3);
const TAG = process.env.BENCH_TAG || 'lauf';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function rnd(seed) { let s = seed; return () => (s = (s * 1664525 + 1013904223) % 4294967296) / 4294967296; }

(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  const br = await PW.chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
  const host = new URL(BASE).hostname;
  // Aufbau mit Desktop-Kontext
  const sctx = await br.newContext({ viewport: { width: 1280, height: 900 }, locale: 'de-DE' });
  await sctx.addCookies([{ name: 'saga', value: CK, domain: host, path: '/' }]);
  const sp = await sctx.newPage();
  await sp.goto(BASE + '/notes'); await sleep(500);
  const api = (m, u, b) => sp.evaluate(([m, u, b]) => HK.api(m, u, b), [m, u, b]);
  const R = rnd(7), pick = (a) => a[Math.floor(R() * a.length)];
  const opts = (pfx, n, colors) => Array.from({ length: n }, (_, i) => ({ id: pfx + i, name: pfx.toUpperCase() + ' ' + (i + 1), color: colors[i % colors.length] }));
  const COL = ['blue', 'green', 'red', 'yellow', 'purple', 'orange', 'pink', 'gray'];
  const props = [
    { id: 'proj', name: 'Projekt', type: 'select', options: opts('p', 8, COL) },
    { id: 'stat', name: 'Status', type: 'select', options: opts('s', 4, COL) },
    { id: 'kan', name: 'Kanal', type: 'select', options: opts('k', 5, COL) },
    { id: 'm1', name: 'Themen', type: 'multi_select', options: opts('t', 12, COL) },
    { id: 'm2', name: 'Werte', type: 'multi_select', options: opts('w', 12, COL) },
    { id: 'm3', name: 'Ziele', type: 'multi_select', options: opts('z', 12, COL) },
    { id: 'm4', name: 'Quellen', type: 'multi_select', options: opts('q', 12, COL) },
    { id: 'm5', name: 'Rollen', type: 'multi_select', options: opts('r', 12, COL) },
    { id: 'n1', name: 'Gewicht', type: 'number' }, { id: 'n2', name: 'Menge', type: 'number' }, { id: 'n3', name: 'Rang', type: 'number' },
    { id: 'd1', name: 'Angelegt', type: 'date' }, { id: 'd2', name: 'Faellig', type: 'date' },
    { id: 'tx', name: 'Notiz', type: 'text' }];
  const mk = (id) => Array.from({ length: 2 + Math.floor(R() * 4) }, () => id + Math.floor(R() * 12)).filter((v, i, a) => a.indexOf(v) === i);
  const db = (await api('POST', '/api/notes', { kind: 'database', title: 'Perf-Kern ' + Date.now() })).id;
  await api('PATCH', '/api/notes/' + db, { schema: { props,
    views: [{ id: 'tab', name: 'Tabelle', type: 'table' }, { id: 'brd', name: 'Board', type: 'board', group_by: 'proj' }] } });
  for (let i = 0; i < ROWS; i += 25) {
    await sp.evaluate(async ([from, to, db, props, rr]) => {
      const out = [];
      for (let i = from; i < Math.min(to, 1e9); i++) {
        const r = rr[i];
        out.push(HK.api('POST', '/api/notes', { title: 'Eintrag ' + (i + 1) + ' zu einem laengeren Namen', parent_id: db, props: r }));
      }
      await Promise.all(out);
    }, [i, Math.min(i + 25, ROWS), db, props, Array.from({ length: ROWS }, () => ({
      proj: pick(props[0].options).id, stat: pick(props[1].options).id, kan: pick(props[2].options).id,
      m1: mk('t'), m2: mk('w'), m3: mk('z'), m4: mk('q'), m5: mk('r'),
      n1: Math.floor(R() * 1000), n2: Math.floor(R() * 100), n3: Math.floor(R() * 10),
      d1: '2026-0' + (1 + Math.floor(R() * 9)) + '-1' + Math.floor(R() * 9), d2: '2026-1' + Math.floor(R() * 3) + '-1' + Math.floor(R() * 9),
      tx: 'Kurze Notiz ' + Math.floor(R() * 1e4) }))]);
  }
  // Seiten: ~17000 Zeichen Text, Datenbank in der Mitte (view = erste Ansicht je Szenario)
  const para = (i) => ({ id: 'p' + i, type: 'paragraph', data: { text: ('Absatz ' + i + ' ' + 'Lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor. '.repeat(5)).slice(0, 420) } });
  const mkPage = async (name, view) => {
    const blocks = []; for (let i = 0; i < 40; i++) blocks.push(para(i));
    blocks.splice(4, 0, { id: 'e1', type: 'database', data: { db, view, views: [
      view === 'brd' ? { id: 'brd', name: 'Board', type: 'board', group_by: 'proj' } : { id: 'tab', name: 'Tabelle', type: 'table' },
      view === 'brd' ? { id: 'tab', name: 'Tabelle', type: 'table' } : { id: 'brd', name: 'Board', type: 'board', group_by: 'proj' }] } });
    const pg = (await api('POST', '/api/notes', { title: name })).id;
    await api('PATCH', '/api/notes/' + pg, { format: 'blocks', body: JSON.stringify({ blocks }) });
    return pg;
  };
  const chars = 40 * 420;
  const pages = { tabelle: await mkPage('Perf Tabelle', 'tab'), board: await mkPage('Perf Board', 'brd') };
  const plain = (await api('POST', '/api/notes', { title: 'Perf ohne' })).id;
  await api('PATCH', '/api/notes/' + plain, { format: 'blocks', body: JSON.stringify({ blocks: Array.from({ length: 60 }, (_, i) => para(i)) }) });
  pages.ohne = plain;
  console.log(JSON.stringify({ aufbau: { rows: ROWS, cols: props.length + 1, chars, throttle: THROTTLE } }));

  for (const sc of ['ohne', 'tabelle', 'board']) {
    for (let rep = 0; rep < REPS; rep++) {
      const ctx = await br.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true, locale: 'de-DE' });
      await ctx.addCookies([{ name: 'saga', value: CK, domain: host, path: '/' }]);
      const p = await ctx.newPage();
      let rowsReq = 0; p.on('request', (q) => { if (/\/api\/notes\/\d+\/rows/.test(q.url())) rowsReq++; });
      if (process.env.EXTRA_CSS) await p.addInitScript((css) => { document.addEventListener('DOMContentLoaded', () => { const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st); }); }, process.env.EXTRA_CSS);
      await p.addInitScript(() => {
        const M = window.__M = { lt: [], cls: 0, shifts: [], tText: null, tTable: null };
        try { new PerformanceObserver((l) => l.getEntries().forEach((e) => M.lt.push([Math.round(e.startTime), Math.round(e.duration)]))).observe({ type: 'longtask', buffered: true }); } catch (e) { /* egal */ }
        try { new PerformanceObserver((l) => l.getEntries().forEach((e) => { if (!e.hadRecentInput) { M.cls += e.value; M.shifts.push([Math.round(e.startTime), +e.value.toFixed(4)]); } })).observe({ type: 'layout-shift', buffered: true }); } catch (e) { /* egal */ }
        const chk = () => {
          if (M.tText == null) { const t = document.querySelector('#pg-editor [data-block-id="p0"], #pg-editor [data-block-id="p1"]'); if (t && (t.textContent || '').length > 20) M.tText = Math.round(performance.now()); }
          if (M.tTable == null && document.querySelector('#pg-editor .db-row, #pg-editor .board-card')) M.tTable = Math.round(performance.now());
        };
        new MutationObserver(chk).observe(document, { childList: true, subtree: true, characterData: true });
      });
      const cdp = await ctx.newCDPSession(p);
      await cdp.send('Emulation.setCPUThrottlingRate', { rate: THROTTLE });
      if (process.env.PROFILE && sc === 'board' && rep === 0) { await cdp.send('Profiler.enable'); await cdp.send('Profiler.setSamplingInterval', { interval: 200 }); await cdp.send('Profiler.start'); }
      const trace = process.env.TRACE && sc === 'board' && rep === 0;
      if (trace) await br.startTracing(p, { categories: ['devtools.timeline', 'disabled-by-default-devtools.timeline', 'v8.execute'] });
      const t0 = Date.now();
      await p.goto(BASE + '/notes#' + pages[sc], { waitUntil: 'commit' });
      const marks = [300, 1000, 2000];
      for (const m of marks) {
        const w = m - (Date.now() - t0); if (w > 0) await sleep(w);
        if (rep === 0) await p.screenshot({ path: SHOTS + '/' + TAG + '-' + sc + '-' + m + 'ms.png' }).catch(() => null);
      }
      // warten bis Tabelle/Text da (max 40 s, gedrosselt)
      for (let i = 0; i < 80; i++) { const m = await p.evaluate(() => window.__M && (window.__M.tText != null && (window.__M.tTable != null || !document.querySelector('[data-block-type="database"]')))).catch(() => false); if (m) break; await sleep(500); }
      await sleep(2500);
      if (trace) {
        const buf = await br.stopTracing(); const ev = JSON.parse(buf.toString()).traceEvents || [];
        const top = ev.filter((e) => e.ph === 'X' && e.dur > 40000 && /RunTask|FunctionCall|Layout|UpdateLayoutTree|Paint|EvaluateScript|TimerFire|FireAnimationFrame|EventDispatch|ParseHTML|RunMicrotasks|MinorGC|MajorGC/.test(e.name)).map((e) => e.name + ' ' + Math.round(e.dur / 1000) + 'ms @' + Math.round(e.ts / 1000) % 100000 + (e.args && e.args.data && e.args.data.url ? ' ' + e.args.data.url.split('/').pop().split('?')[0] + ':' + e.args.data.lineNumber : ''));
        console.log('PROFIL TRACE ' + JSON.stringify(top.slice(0, 40)));
      }
      if (process.env.PROFILE && sc === 'board' && rep === 0) {
        const prof = (await cdp.send('Profiler.stop')).profile, self = {}, byId = {};
        prof.nodes.forEach((n) => { byId[n.id] = n; });
        const dt = prof.timeDeltas; prof.samples.forEach((id, i) => { const n = byId[id], k = n.callFrame.functionName + ' ' + n.callFrame.url.split('/').pop() + ':' + n.callFrame.lineNumber; self[k] = (self[k] || 0) + (dt[i] || 0) / 1000; });
        console.log('PROFIL ' + JSON.stringify(Object.entries(self).sort((a, b) => b[1] - a[1]).slice(0, 25).map(([k, v]) => k + ' ' + Math.round(v) + 'ms')));
      }
      const r = await p.evaluate(() => {
        const M = window.__M, e = document.querySelector('#pg-editor [data-block-type="database"]');
        const lt = M.lt, tbt = lt.reduce((a, x) => a + Math.max(0, x[1] - 50), 0);
        return { tText: M.tText, tTable: M.tTable, longtasks: lt.length, longSumMs: lt.reduce((a, x) => a + x[1], 0), tbtMs: Math.round(tbt), longMaxMs: lt.reduce((a, x) => Math.max(a, x[1]), 0),
          cls: +M.cls.toFixed(4), shifts: M.shifts.length, domEmbed: e ? e.querySelectorAll('*').length : 0, domAll: document.querySelectorAll('*').length,
          rows: e ? e.querySelectorAll('.db-row').length : 0, cards: e ? e.querySelectorAll('.board-card').length : 0,
          cv: (() => { const c = e && e.querySelector('.board-card'); return c ? getComputedStyle(c).contentVisibility : null; })() };
      });
      console.log(JSON.stringify(Object.assign({ tag: TAG, sc, rep, rowsReq }, r)));
      if (rep === 0) {
        await p.screenshot({ path: SHOTS + '/' + TAG + '-' + sc + '-spaeter.png' }).catch(() => null);
        if (sc !== 'ohne') { await p.evaluate(() => { const e = document.querySelector('#pg-editor [data-block-type="database"]'); if (e) e.scrollIntoView(); }); await sleep(800); await p.screenshot({ path: SHOTS + '/' + TAG + '-' + sc + '-embed.png' }).catch(() => null); }
      }
      await ctx.close();
    }
  }
  // Aufraeumen: nur die eigenen Seiten/Datenbank (ins Archiv/Papierkorb des Test-Kontos)
  for (const id of [pages.tabelle, pages.board, pages.ohne, db]) await api('DELETE', '/api/notes/' + id).catch(() => null);
  await br.close();
})().catch((e) => { console.error(e); process.exit(1); });
