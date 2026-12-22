// 4288: Seite mit tief sitzender Kopie eines synchronisierten Blocks: tippen, speichern, neu laden, Text wiederfinden -
// in der Seite und in der Kopie (Durchschreiben ins Original). Dazu 5: Widget in einer Kopie zeigt nie den Wert eines
// Seiten-Widgets mit derselben Block-ID. SAGA_EDITOR=editorjs | tiptap; braucht Admin editor.engine = choice.
// Lokal: HK_TEST_BASE=http://127.0.0.1:8099 CK=<Cookie hk-test-a> node tests/browser_synced_tief.js
'use strict';
const PW = require(process.env.PLAYWRIGHT || 'playwright');
const D = require('./lib/editor_dom');
const BASE = process.env.HK_TEST_BASE, CK = process.env.CK;
const res = []; function ok(n, c, i) { res.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' -> ' + JSON.stringify(i))); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const J = JSON.stringify;
const P = (id, text) => ({ id, type: 'paragraph', data: { text } });
function tog(n, inner, pre) {
  for (let i = 0; i < n; i++) inner = [{ id: pre + i, type: 'toggle', data: { title: 'T' + i, open: true, blocks: inner } }];
  return inner;
}

(async () => {
  const br = await PW.chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
  const ctx = await br.newContext({ viewport: { width: 1400, height: 1000 }, locale: 'de-DE' });
  await ctx.addCookies([{ name: 'saga', value: CK, domain: new URL(BASE).hostname, path: '/' }]);
  const p = await ctx.newPage(), errs = [], bad = [];
  p.on('pageerror', (e) => errs.push(e.message));
  const alle = [];
  p.on('response', (r) => { if (r.request().method() === 'PATCH' && /\/api\/notes\/\d+$/.test(r.url())) { alle.push(r.status()); if (r.status() >= 400) bad.push(r.status()); } });
  await p.goto(BASE + '/notes'); await sleep(800);
  await D.useEditor(p);
  const api = (m, u, b) => p.evaluate(([m, u, b]) => HK.api(m, u, b), [m, u, b]);
  const made = [];
  const mk = async (title, blocks) => { const id = (await api('POST', '/api/notes', { title })).id; made.push(id); if (blocks) await api('PATCH', '/api/notes/' + id, { body: J({ blocks }), format: 'blocks' }); return id; };
  const get = async (id) => JSON.parse((await api('GET', '/api/notes/' + id)).body || '{}').blocks || [];
  const find = (l, id) => { for (const b of l || []) { if (b.id === id) return b; const x = find((b.data || {}).blocks, id); if (x) return x; } return null; };
  // Ans Ende eines Blocks tippen. Hat das Textfeld keine Breite (Einrueckung in Editor.js), geht der Klick nicht: dann
  // setzt die Fassade die Schreibmarke
  async function tippen(id, s) {
    const w = await p.evaluate((s) => { const e = document.querySelector(s); return e ? e.getBoundingClientRect().width : -1; }, D.text(id));
    if (w >= 8) return D.typeEnd(p, id, s);
    console.log(`INFO Block ${id}: Textfeld ${w}px breit, Schreibmarke ueber die Fassade`);
    await D.focus(p, id, 'end'); await p.keyboard.type(s, { delay: 20 });
  }
  async function open(id) {
    await p.goto(BASE + '/notes#' + id); await p.reload();
    await p.waitForSelector(D.block('oben'), { timeout: 15000 }); await sleep(1200);
  }

  for (const [n, m] of [[1, 1], [4, 4], [5, 4], [7, 1]].filter((x) => !process.env.NUR || process.env.NUR === x.join('+'))) {
    const name = `${n}+${m}`;
    const na = await mk(`TS4288 Original ${name}`, [{ id: 'o', type: 'synced', data: { blocks: tog(m, [P('innen', 'Original')], 'i') } }]);
    const sid = (await get(na))[0].data.sid;
    const nb = await mk(`TS4288 Kopie ${name}`, [P('oben', 'Seite'), ...tog(n, [{ id: 'k', type: 'synced', data: { sid } }], 'a')]);
    await open(nb);
    ok(`${name}: Kopie wird mit Inhalt angezeigt`, !!(await p.$(D.block('innen'))), await D.blocks(p));
    await D.typeEnd(p, 'oben', ' getippt');
    await sleep(2500);
    let b = await get(nb);
    ok(`${name}: Tippen in der Seite gespeichert`, find(b, 'oben') && find(b, 'oben').data.text === 'Seite getippt', find(b, 'oben'));
    await tippen('innen', ' in der Kopie');
    await sleep(2500);
    let a = await get(na);
    ok(`${name}: Tippen in der Kopie steht im Original`, find(a, 'innen') && find(a, 'innen').data.text === 'Original in der Kopie', find(a, 'innen'));
    await tippen('innen', ' zweimal');                          // zweite Runde: neuer Stand des Originals uebernommen
    await sleep(2500);
    await open(nb);
    const seen = [await D.textOfBlock(p, 'oben'), await D.textOfBlock(p, 'innen')];
    ok(`${name}: nach dem Neuladen beide Texte da`, seen[0] === 'Seite getippt' && seen[1] === 'Original in der Kopie zweimal', seen);
    ok(`${name}: Tiefe in Seite und Original unveraendert, kein Speichern abgelehnt`, bad.length === 0, bad.splice(0));
  }

  // Original tief: zu viel in der Kopie darunter -> Meldung, nichts gespeichert (ueber die Fassade eingefuegt)
  const ga = await mk('TS4288 Original tief', tog(5, [{ id: 'o', type: 'synced', data: { blocks: [P('innen', 'Original')] } }], 'g'));
  const gsid = find(await get(ga), 'o').data.sid;
  const gb = await mk('TS4288 Kopie davon', [P('oben', 'Seite'), { id: 'k', type: 'synced', data: { sid: gsid } }]);
  await open(gb);
  alle.splice(0);
  await p.evaluate((bl) => HKPages.k.doc.insertAfter('innen', bl).then(() => HKPages.k.dirty()), tog(3, [P('neu', 'zu tief')], 'z'));
  let toast = '';                       // das Speichern kommt verzoegert: auf die Meldung warten
  for (let i = 0; i < 100 && !/zu tief verschachtelt/.test(toast); i++) { await sleep(200); toast = await p.evaluate(() => document.body.innerText); }
  await sleep(500);
  ok('Zu tief fuer das Original: Meldung sichtbar, Eingabe bleibt im Editor', /zu tief verschachtelt/.test(toast) && !!(await p.$(D.block('neu'))), { alle, neu: !!(await p.$(D.block('neu'))), blocks: await D.blocks(p) });
  ok('Zu tief fuer das Original: dort nichts gespeichert', !find(await get(ga), 'neu'));
  bad.splice(0);
  p.on('dialog', (d) => d.accept());

  // 5: gleiche Block-ID beim Widget der Seite und im Original (Kennzahl: der Wert kommt vom Server, je Block-ID)
  const db = async (title, n) => { const id = (await api('POST', '/api/notes', { title, kind: 'database' })).id; made.push(id); for (let i = 0; i < n; i++) made.push((await api('POST', '/api/notes', { title: 'z' + i, parent_id: id })).id); return id; };
  const d7 = await db('TS4288 sieben', 7), d2 = await db('TS4288 zwei', 2);
  const kz = (dbid, title) => ({ id: 'wg', type: 'widget', data: { kind: 'metric', title, cfg: { db: dbid, agg: 'count' } } });
  const wa = await mk('TS4288 Widget Original', [{ id: 'o', type: 'synced', data: { blocks: [kz(d2, 'Im Original')] } }]);
  const wsid = (await get(wa))[0].data.sid;
  const wb = await mk('TS4288 Widget Kopie', [P('oben', 'Seite'), kz(d7, 'Der Seite'), { id: 'k', type: 'synced', data: { sid: wsid } }]);
  // auch nicht kurz: jeden Stand der Kopie mitschreiben (beim Aufbau wird ein Widget vor dem Einhaengen gezeichnet)
  await ctx.addInitScript(() => { window.__falsch = []; new MutationObserver(() => { document.querySelectorAll('.hk-sync.copy .wg-blk').forEach((w) => { if (/(^|\D)7(\D|$)/.test(w.textContent)) window.__falsch.push(w.textContent); }); }).observe(document, { subtree: true, childList: true, characterData: true }); });
  await open(wb); await sleep(2500);
  const lesen = () => p.evaluate(() => Array.from(document.querySelectorAll('#pg-editor .wg-blk')).map((w) => ({ copy: !!w.closest('.hk-sync.copy'), text: w.innerText.replace(/\s+/g, ' ') })));
  const wv = await lesen();
  const seite = wv.find((x) => !x.copy), kopie = wv.find((x) => x.copy);
  ok('Widget der Seite zeigt seinen Wert', !!seite && /7/.test(seite.text), wv);
  ok('Widget in der Kopie zeigt nicht den Wert des Seiten-Widgets', !!kopie && !/7/.test(kopie.text), wv);
  const kurz = await p.evaluate(() => window.__falsch.slice(0, 2));
  ok('auch nicht kurz waehrend des Aufbaus', kurz.length === 0, kurz);

  // dasselbe beim Aufklappen: in Editor.js entsteht der Inhalt eines Ausklappblocks erst dann, die Werte sind da schon geladen
  const za = await mk('TS4288 Widget Original zu', [{ id: 'o', type: 'synced', data: { blocks: [{ id: 'zu', type: 'toggle', data: { title: 'Zu', open: false, blocks: [kz(d2, 'Aufgeklappt')] } }] } }]);
  const zsid = (await get(za))[0].data.sid;
  const zb = await mk('TS4288 Widget Kopie zu', [P('oben', 'Seite'), kz(d7, 'Der Seite'), { id: 'k', type: 'synced', data: { sid: zsid } }]);
  await open(zb); await sleep(2500);
  await p.evaluate(() => { window.__falsch.length = 0; });
  await p.click('#pg-editor .hk-sync.copy .tgl-btn, #pg-editor .hk-sync.copy [aria-label="Auf- oder zuklappen"]');
  await sleep(2500);
  const auf = await p.evaluate(() => ({ falsch: window.__falsch.slice(0, 2), da: document.querySelectorAll('#pg-editor .hk-sync.copy .wg-blk').length }));
  ok('beim Aufklappen: Widget da, nie mit dem Wert der Seite', auf.da > 0 && auf.falsch.length === 0, auf);

  ok('keine Seitenfehler', errs.length === 0, errs.slice(0, 5));
  for (const id of made.reverse()) await api('DELETE', '/api/notes/' + id).catch(() => {});
  await br.close();
  console.log(`\nSYNCED_TIEF_WEB ${res.filter(Boolean).length}/${res.length} (${D.EDITOR}) ${res.every(Boolean) ? '- ALLES GRUEN' : '- FEHLER'}`);
  process.exit(res.every(Boolean) ? 0 : 1);
})().catch((e) => { console.log('FAIL Abbruch', e.stack || e.message); process.exit(1); });
