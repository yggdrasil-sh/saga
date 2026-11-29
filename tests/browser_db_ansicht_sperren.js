// Bugs-DB 2374: eingebettete Datenbank springt nach dem Sperren der Seite auf die erste Ansicht (Board) zurueck.
// Datenbank mit Board "Tabelle" (zuerst) und Tabelle "List" - wie im Feld. Tiptap, je einmal ohne und mit Live-Bindung
// (Admin-Schalter notes.live, ueber DATABASE_URL fuer die Dauer der Reihe an und danach zurueck; ohne DATABASE_URL nur
// ohne Live). Der Fehler zeigte sich live gebunden: Sperren bindet den Editor neu, der Block kam aus dem Dokument.
// A) Block ohne eigene Ansichten (views fehlt, wie embed_database ueber MCP): Reiter "Tabelle" -> Darstellung Tabelle,
//    Seite sperren (Seitenmenue) -> Tabelle bleibt; Neuladen, Entsperren, Neuladen -> Tabelle; im Server gespeichert.
// B) Block mit eigenen Ansichten: Reiter "List" waehlen, sperren, neu laden, entsperren -> "List" bleibt.
// Bilder nach SHOTS (Standard /tmp/db-ansicht-sperren).
// Lokal: HK_TEST_BASE=http://127.0.0.1:8099 CK=<Cookie hk-test-a> [DATABASE_URL=...] [SHOTS=<ordner>]
//        node tests/browser_db_ansicht_sperren.js
'use strict';
const PW = require(process.env.PLAYWRIGHT || 'playwright');
const fs = require('fs'), path = require('path');
const { execFileSync } = require('child_process');
const BASE = process.env.HK_TEST_BASE, CK = process.env.CK, DBURL = process.env.DATABASE_URL;
if (!BASE || !CK) { console.error('HK_TEST_BASE, CK setzen'); process.exit(2); }
const SHOTS = process.env.SHOTS || '/tmp/db-ansicht-sperren';
const res = []; function ok(n, c, i) { res.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' -> ' + JSON.stringify(i))); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const RUN = Date.now().toString(36).slice(-5);

(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  const br = await PW.chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
  const ctx = await br.newContext({ viewport: { width: 1280, height: 900 }, locale: 'de-DE' });
  await ctx.addCookies([{ name: 'saga', value: CK, domain: new URL(BASE).hostname, path: '/' }]);
  const p = await ctx.newPage(); const errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + '/notes'); await sleep(400);
  const api = (m, u, b) => p.evaluate(([m, u, b]) => HK.api(m, u, b), [m, u, b]);
  const ed = await api('GET', '/api/account/editor');
  if (ed.choice && !ed.tiptap) await api('PUT', '/api/account/editor', { tiptap: true });
  async function until(fn, ms = 8000) {
    const t0 = Date.now(); let v;
    while (Date.now() - t0 < ms) { v = await fn(); if (v) return v; await sleep(200); }
    return v;
  }

  // Datenbank wie im Feld: erste Ansicht ein Board namens "Tabelle", die echte Tabelle heisst "List"
  const db = (await api('POST', '/api/notes', { kind: 'database', title: 'Zaehler ' + RUN })).id;
  const s = (await api('GET', '/api/notes/' + db)).schema;
  const opts = [{ id: 'o1', name: 'Offen', color: 'gray' }, { id: 'o2', name: 'Fertig', color: 'green' }];
  s.props.push({ id: 'st', name: 'Status', type: 'select', options: opts });
  s.views = [{ id: 'brd', name: 'Tabelle', type: 'board', group_by: 'st' }, { id: 'lst', name: 'List', type: 'table' }];
  await api('PATCH', '/api/notes/' + db, { schema: s });
  await api('POST', '/api/notes', { title: 'Ablesung 1', parent_id: db, props: { st: 'o1' } });
  await api('POST', '/api/notes', { title: 'Ablesung 2', parent_id: db, props: { st: 'o2' } });

  const kind = (bid) => p.evaluate((bid) => {
    const b = document.querySelector('#pg-editor [data-block-id="' + bid + '"] .embed-db'); if (!b) return null;
    const on = b.querySelector('.db-tab.on .db-tab-t');
    return { table: !!b.querySelector('table.db-table'), board: !!b.querySelector('.board'), tab: on ? on.textContent : null };
  }, bid);
  const locked = () => p.evaluate(() => {
    const c = HKPages.k.cur(), b = document.getElementById('pg-lock'); return !!(c && c.locked) && !!b && !b.hidden;
  });
  let LIVE = false;
  async function openPage(pg, bid) {
    await p.goto(BASE + '/notes?t=' + Date.now() + '#' + pg);
    await until(() => p.evaluate((id) => !!(HKPages.k.cur() && HKPages.k.cur().id === id
      && document.querySelector('#pg-editor .pm-doc')), pg));
    await until(async () => { const k = await kind(bid); return k && (k.table || k.board); }, 15000);
    if (LIVE) await until(() => p.evaluate(() => !!(HKPages.k.liveBound && HKPages.k.liveBound())), 10000);
    await sleep(600);
  }
  async function setLock(on) {
    await p.click('#pg-more'); await sleep(200);
    await p.locator('.menu .menu-item:has(.mi-t:text-is("Darstellung"))').click(); await sleep(250);
    const it = on ? 'Seite sperren' : 'Seite entsperren';
    await p.locator('.menu-sub .menu-item:has(.mi-t:text-is("' + it + '"))').click();
    await until(async () => (await locked()) === on);
    await sleep(1500);                                   // Live-Kanal: Sperre kommt zurueck, Editor wird neu gebunden
  }
  const blockData = async (pg, bid) => {
    const bl = JSON.parse((await api('GET', '/api/notes/' + pg)).body || '{"blocks":[]}').blocks;
    return (bl.find((b) => b.id === bid) || {}).data;
  };
  const shot = (n) => p.screenshot({ path: path.join(SHOTS, n + '.png') }).catch(() => {});

  // live: Admin-Schalter notes.live (5 s zwischengespeichert im Server)
  function setLive(on) {
    execFileSync('psql', [DBURL, '-qc', "INSERT INTO setting (k, v) VALUES ('notes', '{\"live\": " + (on ? 'true' : 'false')
      + "}') ON CONFLICT (k) DO UPDATE SET v = EXCLUDED.v"]);
  }
  const liveWas = DBURL ? (await api('GET', '/api/version')).features.includes('live1') : false;
  const pages = [];
  async function scenario(tag, live) {
    LIVE = live;
    // --- A) Block ohne eigene Ansichten (Einbettung ueber MCP/Markdown) -----------------------------------------------
    const pgA = (await api('POST', '/api/notes', { title: 'Dashboard A ' + tag + RUN })).id; pages.push(pgA);
    await api('PATCH', '/api/notes/' + pgA, { format: 'blocks', body: JSON.stringify({ blocks: [
      { id: 'a0', type: 'paragraph', data: { text: 'Oben' } }, { id: 'a1', type: 'database', data: { db } }] }) });
    await openPage(pgA, 'a1');
    const mode = await p.evaluate(() => ({ ed: document.body.dataset.editor, live: !!HKPages.k.liveBound() }));
    ok(tag + ': Tiptap, live gebunden ' + live, mode.ed === 'tiptap' && mode.live === live, mode);
    ok(tag + ' A: Ausgang Board (erste Ansicht der Datenbank)', (await kind('a1')).board, await kind('a1'));
    await p.click('#pg-editor [data-block-id="a1"] .db-tab.on'); await sleep(250);   // aktiver Reiter -> Ansicht bearbeiten
    await p.locator('.menu .menu-item:has(.mi-t:text-is("Tabelle"))').first().click();
    ok(tag + ' A: Darstellung Tabelle gewaehlt', await until(async () => (await kind('a1')).table), await kind('a1'));
    await sleep(300); await shot(tag + '-a-gewaehlt');
    const savedA = await until(async () => {
      const d = await blockData(pgA, 'a1'); return d && Array.isArray(d.views) && d.views[0] && d.views[0].type === 'table' ? d : null;
    });
    ok(tag + ' A: Ansicht im Block gespeichert (views[0].type table)', !!savedA, await blockData(pgA, 'a1'));
    await setLock(true);
    await shot(tag + '-a-gesperrt');
    ok(tag + ' A: nach dem Sperren weiter Tabelle', (await kind('a1')).table && !(await kind('a1')).board, await kind('a1'));
    await openPage(pgA, 'a1');
    ok(tag + ' A: gesperrt und neu geladen: Tabelle', (await locked()) && (await kind('a1')).table, await kind('a1'));
    await setLock(false);
    ok(tag + ' A: nach dem Entsperren: Tabelle', (await kind('a1')).table, await kind('a1'));
    await openPage(pgA, 'a1');
    await shot(tag + '-a-entsperrt-neu');
    ok(tag + ' A: entsperrt und neu geladen: Tabelle', (await kind('a1')).table, await kind('a1'));

    // --- B) Block mit eigenen Ansichten: Reiter wechseln ---------------------------------------------------------------
    const pgB = (await api('POST', '/api/notes', { title: 'Dashboard B ' + tag + RUN })).id; pages.push(pgB);
    await api('PATCH', '/api/notes/' + pgB, { format: 'blocks', body: JSON.stringify({ blocks: [
      { id: 'b1', type: 'database', data: { db, view: 'brd', views: s.views } }] }) });
    await openPage(pgB, 'b1');
    ok(tag + ' B: Ausgang Board "Tabelle"', (await kind('b1')).board && (await kind('b1')).tab === 'Tabelle', await kind('b1'));
    await p.locator('#pg-editor [data-block-id="b1"] .db-tab:has(.db-tab-t:text-is("List"))').click();
    ok(tag + ' B: Reiter "List" zeigt Tabelle', await until(async () => { const k = await kind('b1'); return k.table && k.tab === 'List'; }),
      await kind('b1'));
    ok(tag + ' B: Wahl gespeichert (view lst)', await until(async () => ((await blockData(pgB, 'b1')) || {}).view === 'lst'),
      await blockData(pgB, 'b1'));
    await setLock(true);
    await shot(tag + '-b-gesperrt');
    ok(tag + ' B: nach dem Sperren weiter "List"', (await kind('b1')).tab === 'List' && (await kind('b1')).table, await kind('b1'));
    await openPage(pgB, 'b1');
    ok(tag + ' B: gesperrt und neu geladen: "List"', (await kind('b1')).tab === 'List', await kind('b1'));
    await setLock(false);
    await openPage(pgB, 'b1');
    ok(tag + ' B: entsperrt und neu geladen: "List"', (await kind('b1')).tab === 'List', await kind('b1'));
  }
  if (DBURL) { setLive(false); await sleep(5300); }
  await scenario('ohne-live', false);
  if (DBURL) {
    setLive(true); await sleep(5300);
    await scenario('live', true);
    setLive(liveWas); await sleep(200);
  } else console.log('     Hinweis: ohne DATABASE_URL nur ohne Live-Bindung');

  ok('Keine Seitenfehler', !errs.length, errs);
  for (const id of pages.concat([db])) await api('DELETE', '/api/notes/' + id).catch(() => {});
  if (ed.choice && !ed.tiptap) await api('PUT', '/api/account/editor', { tiptap: false });
  await br.close();
  const bad = res.filter((x) => !x).length;
  console.log('Bilder: ' + SHOTS);
  console.log(bad ? `${bad} FEHLER` : 'ALLES GRUEN');
  process.exit(bad ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
