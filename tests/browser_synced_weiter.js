// 4311: In der Kopie eines synchronisierten Blocks tippen, weitertippen, waehrend sich das Original anderswo aendert:
// Fremdes bleibt, eigenes Weitertippen erzeugt keine Konfliktbloecke am laufenden Band.
// SAGA_EDITOR=editorjs | tiptap; braucht Admin editor.engine = choice.
// Lokal: HK_TEST_BASE=http://127.0.0.1:8099 CK=<Cookie hk-test-a> node tests/browser_synced_weiter.js
'use strict';
const PW = require(process.env.PLAYWRIGHT || 'playwright');
const D = require('./lib/editor_dom');
const BASE = process.env.HK_TEST_BASE, CK = process.env.CK;
const res = []; function ok(n, c, i) { res.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' -> ' + JSON.stringify(i))); }
const J = JSON.stringify;
const P = (id, text) => ({ id, type: 'paragraph', data: { text } });
(async () => {
  const br = await PW.chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
  const ctx = await br.newContext({ viewport: { width: 1400, height: 1000 }, locale: 'de-DE' });
  await ctx.addCookies([{ name: 'saga', value: CK, domain: new URL(BASE).hostname, path: '/' }]);
  const p = await ctx.newPage(), errs = [], bad = [];
  p.on('pageerror', (e) => errs.push(e.message));
  p.on('response', (r) => { if (r.url().includes('/api/') && r.status() >= 400) bad.push([r.status(), r.request().method(), r.url().replace(BASE, '')]); });
  await p.goto(BASE + '/notes'); await p.waitForFunction(() => window.HK && HK.api);
  await D.useEditor(p);
  const api = (m, u, b) => p.evaluate(([m, u, b]) => HK.api(m, u, b), [m, u, b]);
  const made = [];
  const mk = async (title, blocks) => { const id = (await api('POST', '/api/notes', { title })).id; made.push(id); if (blocks) await api('PATCH', '/api/notes/' + id, { body: J({ blocks }), format: 'blocks' }); return id; };
  const get = async (id) => JSON.parse((await api('GET', '/api/notes/' + id)).body || '{}').blocks || [];
  const find = (l, id) => { for (const b of l || []) { if (b.id === id) return b; const x = find((b.data || {}).blocks, id); if (x) return x; } return null; };
  try {
  async function open(id) {
    await p.goto(BASE + '/notes#' + id); await p.reload();
    await p.waitForSelector(D.block('oben'), { timeout: 15000 });
    await p.waitForSelector(D.block('innen'), { timeout: 15000 }); await p.waitForLoadState('networkidle');
  }

  // Die Meldung ueber fremde Aenderungen kommt nicht (bzw. noch nicht) an: der Editor zeigt weiter seinen Stand
  await ctx.route('**/api/events*', (r) => r.abort());

  const na = await mk('TS4311 Original', [{ id: 'o', type: 'synced', data: { blocks: [P('innen', 'eins'), P('dazu', 'zwei')] } }]);
  const sid = (await get(na))[0].data.sid;
  const nb = await mk('TS4311 Kopie', [P('oben', 'Seite'), { id: 'k', type: 'synced', data: { sid } }]);
  const stand = async () => ((await get(na))[0].data.blocks || []).map((x) => x.data.text);
  const konflikte = async () => ((await get(na))[0].data.blocks || []).filter((x) => x.tunes && x.tunes.hkconflict).length;
  const fremd = async (id, text) => {               // jemand anderes aendert das Original
    const d = await api('GET', '/api/notes/' + na), bl = JSON.parse(d.body).blocks;
    bl[0].data.blocks.find((x) => x.id === id).data.text = text;
    await api('PATCH', '/api/notes/' + na, { body: J({ blocks: bl }), format: 'blocks', rev: d.rev });
  };
  const weiter = async (s) => {                     // tippen und auf das Speichern der Kopie-Seite warten
    const antwort = p.waitForResponse((r) => r.request().method() === 'PATCH' && r.url().endsWith('/api/notes/' + nb), { timeout: 15000 });
    await D.typeEnd(p, 'innen', s);
    await (await antwort).finished(); await p.waitForLoadState('networkidle'); await p.evaluate(() => new Promise((r) => setTimeout(r, 0)));
  };
  await open(nb);
  await fremd('dazu', 'fremd 1');
  await weiter(' a');
  ok('1. Speichern: eigenes und fremdes da', J(await stand()) === J(['eins a', 'fremd 1']), await stand());
  await weiter('b');
  ok('2. Speichern: fremdes bleibt', J(await stand()) === J(['eins ab', 'fremd 1']), await stand());
  await fremd('dazu', 'fremd 2');
  await weiter('c');
  await weiter('d');
  ok('erneut fremd geaendert, zweimal weitergetippt: bleibt', J(await stand()) === J(['eins abcd', 'fremd 2']), await stand());
  ok('keine Konfliktbloecke', (await konflikte()) === 0, await stand());

  await fremd('innen', 'eins abcd von B');             // derselbe Absatz, an derselben Stelle
  await weiter('e');
  await weiter('f');
  await weiter('g');
  const t = await stand();
  ok('selber Absatz: fremde Fassung und eigener letzter Stand, genau ein Konfliktblock',
    t.includes('eins abcd von B') && t.includes('eins abcdefg') && t.includes('fremd 2') && t.length === 3 && (await konflikte()) === 1, t);
  await open(nb);
  ok('nach dem Neuladen: beide Fassungen sichtbar', (await p.innerText('#pg-editor')).includes('eins abcd von B') && (await p.innerText('#pg-editor')).includes('eins abcdefg'), t);

  ok('keine Seitenfehler', errs.length === 0, errs);
  ok('keine HTTP-Fehler', bad.length === 0, bad);
  } catch (e) { ok('Abbruch', false, e.stack || e.message); }
  for (const id of made) { await api('DELETE', '/api/notes/' + id).catch(() => null); }
  await br.close();
  const good = res.filter(Boolean).length;
  console.log(`SYNCED_WEITER_WEB ${good}/${res.length} (${process.env.SAGA_EDITOR || '?'}) - ${res.length && good === res.length ? 'ALLES GRUEN' : 'FEHLER'}`);
  process.exit(res.length && good === res.length ? 0 : 1);
})().catch(async (e) => { console.log('FAIL Abbruch ' + e.message); process.exit(1); });
