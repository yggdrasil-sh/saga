// 4330: Ausklappblock mit synchronisiertem Block darin wird selbst synchronisiert (Blockmenue); auf einer anderen Seite
// neben und in der Kopie tippen - der innere Text bleibt im Original. Nur Tiptap. Umgebung wie browser_synced_tief.js.
'use strict';
const PW = require(process.env.PLAYWRIGHT || 'playwright');
process.env.SAGA_EDITOR = 'tiptap';    // nur Tiptap, muss vor editor_dom gesetzt sein
const D = require(process.cwd() + '/tests/lib/editor_dom');
const BASE = process.env.HK_TEST_BASE, CK = process.env.CK;
const J = JSON.stringify, sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const P = (id, text) => ({ id, type: 'paragraph', data: { text } });
let n = 0, gut = 0;
const ok = (name, c, info) => { n++; if (c) gut++; console.log((c ? 'OK  ' : 'FAIL') + ' ' + name + (c ? '' : ' -> ' + J(info))); };
(async () => {
  const br = await PW.chromium.launch({});
  const ctx = await br.newContext({ viewport: { width: 1400, height: 1000 }, locale: 'de-DE' });
  await ctx.addCookies([{ name: 'saga', value: CK, domain: new URL(BASE).hostname, path: '/' }]);
  const p = await ctx.newPage(), errs = [], made = [];
  p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + '/notes'); await sleep(800);
  await D.useEditor(p);
  const o = async (m, u, b) => { const r = await ctx.request.fetch(BASE + u, { method: m, headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, data: b === undefined ? undefined : J(b) }); return r.json().catch(() => ({})); };
  const mk = async (title, blocks) => { const id = (await o('POST', '/api/notes', { title })).id; made.push(id); await o('PATCH', '/api/notes/' + id, { body: J({ blocks }), format: 'blocks' }); return id; };
  const get = async (id) => JSON.parse((await o('GET', '/api/notes/' + id)).body || '{}').blocks || [];
  const sy = (bl) => bl.find((b) => b.type === 'synced');
  // Vergleich Block fuer Block: nur Art, ID und Daten (ohne die beim Lesen eingesetzten src-Angaben)
  const rein = (bl) => bl.map((b) => [b.id, b.type, b.data.text || b.data.title || '', b.data.sid || '', rein(b.data.blocks || [])]);
  async function open(id, warte) { await p.goto(BASE + '/notes#' + id); await p.reload(); await p.waitForSelector(D.block(warte), { timeout: 15000 }); await sleep(1500); }
  const gespeichert = (id) => p.waitForResponse((r) => r.request().method() === 'PATCH' && r.url().includes('/api/notes/' + id), { timeout: 9000 }).then((r) => r.status()).catch((e) => e.message);
  try {
    const na = await mk('BI O', [P('vor', 'Vorspann'), { id: 't1', type: 'toggle', data: { title: 'Klappe', open: true, blocks: [{ id: 'o2', type: 'synced', data: { blocks: [P('x1', 'INNERER TEXT')] } }, P('t1b', 'daneben')] } }, P('nach', 'Nachspann')]);
    await open(na, 'vor');
    await p.hover('[data-block-id="t1"] [data-pm-part="ttitle"]'); await sleep(300);
    await p.click('.pm-handle-menu'); await sleep(300);
    await p.click('.menu .menu-item:has-text("ynchronisiert")'); await sleep(2500);
    const aussen = sy(await get(na));
    ok('Ausklappblock ueber das Menue synchronisiert, innerer Block bleibt darin', !!aussen && J(rein(aussen.data.blocks)).includes('INNERER TEXT') && J(rein(aussen.data.blocks)).includes('"o2"'), aussen);
    const nb = await mk('BI K', [P('s', 'Seite'), { id: 'k', type: 'synced', data: { sid: aussen.data.sid } }]);
    const vorher = J(rein(await get(na)));

    await open(nb, 's');
    let antw = gespeichert(nb);
    await D.typeEnd(p, 's', ' getippt'); let st = await antw; await sleep(1500);
    ok('neben der Kopie getippt: gespeichert', st === 200, st);
    ok('neben der Kopie getippt: Original Block fuer Block unveraendert', J(rein(await get(na))) === vorher, await get(na));

    await open(nb, 's');
    antw = gespeichert(nb);
    await D.typeEnd(p, 't1b', ' in der Kopie'); st = await antw; await sleep(1500);
    const soll = vorher.replace('"daneben"', '"daneben in der Kopie"');
    ok('in der Kopie getippt: nur dieser Block neu', st === 200 && J(rein(await get(na))) === soll, [st, await get(na)]);

    await open(nb, 's');
    antw = gespeichert(nb);
    await D.typeEnd(p, 'x1', ' und weiter'); st = await antw; await sleep(1500);
    ok('im inneren Block der Kopie getippt: Original hat es', st === 200 && J(rein(await get(na))) === soll.replace('"INNERER TEXT"', '"INNERER TEXT und weiter"'), [st, await get(na)]);
    ok('keine Seitenfehler', !errs.length, errs.slice(0, 5));
  } catch (e) { ok('Abbruch', false, e.stack || e.message); }
  for (const id of made.reverse()) await o('DELETE', '/api/notes/' + id).catch(() => {});
  await br.close();
  console.log(`\nBROWSER_SYNCED_INNEN ${gut}/${n} (tiptap)` + (gut === n ? ' - ALLES GRUEN' : ' - FEHLER'));
  process.exit(gut === n ? 0 : 1);
})().catch((e) => { console.log('FAIL Abbruch', e.stack || e.message); process.exit(1); });
