// Ticket 2686: Datenbank-Ansichten blaettern ("Eintraege pro Seite", Leiste "Zurueck - Seite 2 von 4 - Weiter").
// 37 Zeilen mit Zahl-Spalte und Summe in der Rechenzeile. Pruefungen:
//  A) frisch eingebetteter Block (fresh): 10 pro Seite, Leiste, Blaettern, letzte Seite, Rechenzeile bleibt bei ALLEN Zeilen (703)
//  B) bestehender Block ohne Marke und ohne eigene Ansichten: unveraendert, alle Zeilen, keine Leiste
//  C) Suche aendert -> Seite 1; Vollansicht: Einstellung im Ansichts-Menue (25), im Server gespeichert, Leiste "Seite 1 von 2"
//  D) neue Zeile (+ Neu) bei Seitengroesse: springt auf die Seite der neuen Zeile
// Bilder nach SHOTS (Standard /tmp/db-seiten). Locale de-DE.
// Lokal: HK_TEST_BASE=http://127.0.0.1:8099 CK=<Cookie hk-test-a> [SHOTS=<ordner>] node tests/browser_db_seiten.js
'use strict';
const PW = require(process.env.PLAYWRIGHT || 'playwright');
const fs = require('fs');
const D = require('./lib/editor_dom');
const { execFileSync } = require('child_process');
const BASE = process.env.HK_TEST_BASE;
if (!BASE) { console.error('HK_TEST_BASE setzen'); process.exit(2); }
// Cookie: CK aus der Umgebung, sonst Wegwerf-Konto dbs-a anlegen und Sitzungs-Cookie bauen (Umgebung wie die Python-Reihen; PYTHONPATH=.)
const PYC = `
import base64, json, os, sys, time
from itsdangerous import TimestampSigner
import auth
u = "dbs-a"
if sys.argv[1] == "ck":
    if not auth.get_user(u):
        auth.create_user(u, "Seiten-Pass-1234", "DBS")
    print(TimestampSigner(os.environ["SESSION_SECRET"]).sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5}).encode())).decode())
else:
    from saga.userdata import delete_user_data
    if auth.get_user(u):
        delete_user_data(u)
`;
const py = (a) => execFileSync('python', ['-c', PYC, a], { env: process.env }).toString().trim();
const CK = process.env.CK || py('ck');
const SHOTS = process.env.SHOTS || '/tmp/db-seiten';
const res = []; function ok(n, c, i) { res.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' -> ' + JSON.stringify(i))); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const N = 37;

(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  const br = await PW.chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
  const ctx = await br.newContext({ viewport: { width: 1280, height: 1000 }, locale: 'de-DE' });
  await ctx.addCookies([{ name: 'saga', value: CK, domain: new URL(BASE).hostname, path: '/' }]);
  const p = await ctx.newPage(); const errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + '/notes'); await sleep(400);
  const api = (m, u, b) => p.evaluate(([m, u, b]) => HK.api(m, u, b), [m, u, b]);
  async function until(fn, ms = 8000) { const t0 = Date.now(); let v; while (Date.now() - t0 < ms) { v = await fn(); if (v) return v; await sleep(150); } return v; }

  const db = (await api('POST', '/api/notes', { kind: 'database', title: 'Seiten-Test' })).id;
  await api('PATCH', '/api/notes/' + db, { schema: { props: [{ id: 'w', name: 'Wert', type: 'number' }],
    views: [{ id: 't', name: 'Tabelle', type: 'table', calcs: { w: 'sum' } }] } });
  for (let i = 1; i <= N; i++) await api('POST', '/api/notes', { title: 'Z' + String(i).padStart(2, '0'), parent_id: db, props: { w: i } });
  const pg = (await api('POST', '/api/notes', { title: 'Seiten-Seite' })).id;
  await api('PATCH', '/api/notes/' + pg, { format: 'blocks', body: JSON.stringify({ blocks: [
    { id: 'e1', type: 'database', data: { db, view: null, views: null, fresh: true } },
    { id: 'p1', type: 'paragraph', data: { text: 'Zwischen' } },
    { id: 'e2', type: 'database', data: { db, view: null, views: null } }] }) });
  await p.goto(BASE + '/notes?t=' + Date.now() + '#' + pg);
  const E1 = D.block('e1'), E2 = D.block('e2');
  await p.waitForSelector(E1 + ' .db-row', { timeout: 15000 }).catch(() => null);
  await p.waitForSelector(E2 + ' .db-row', { timeout: 15000 }).catch(() => null);
  const rows = (s) => p.evaluate((s) => document.querySelectorAll(s + ' .db-row').length, s);
  const txt = (s) => p.evaluate((s) => { const n = document.querySelector(s); return n ? n.textContent.replace(/\s+/g, ' ').trim() : null; }, s);
  const titles = (s) => p.evaluate((s) => [...document.querySelectorAll(s + ' .db-row .db-title-in')].map((x) => x.value), s);

  ok('A: frisch eingebettet: 10 Zeilen', (await rows(E1)) === 10, await rows(E1));
  ok('A: Leiste "Seite 1 von 4" und "1–10 von 37"', /Seite 1 von 4/.test(await txt(E1 + ' .db-pager')) && /1–10 von 37/.test(await txt(E1 + ' .db-pager')), await txt(E1 + ' .db-pager'));
  ok('A: Zurueck gesperrt auf Seite 1', await p.evaluate((s) => document.querySelector(s + ' .db-pg-btn').disabled, E1));
  ok('A: Rechenzeile = Summe ALLER 37 Zeilen (703)', /703/.test(await txt(E1 + ' .db-calc-row')), await txt(E1 + ' .db-calc-row'));
  await sleep(300); await p.locator(E1).screenshot({ path: SHOTS + '/nachher-eingebettet.png' }).catch(() => null);
  await p.click(E1 + ' .db-pg-btn >> nth=1');
  await until(async () => /Seite 2 von 4/.test(await txt(E1 + ' .db-pager') || ''));
  const t2 = await titles(E1);
  ok('A: Weiter -> Seite 2: Z11..Z20, "11–20 von 37"', t2[0] === 'Z11' && t2[9] === 'Z20' && /11–20 von 37/.test(await txt(E1 + ' .db-pager')), [t2, await txt(E1 + ' .db-pager')]);
  ok('A: Summe bleibt 703 auf Seite 2', /703/.test(await txt(E1 + ' .db-calc-row')));
  for (let i = 0; i < 2; i++) { await p.click(E1 + ' .db-pg-btn >> nth=1'); await sleep(250); }
  const t4 = await titles(E1);
  ok('A: letzte Seite: 7 Zeilen Z31..Z37, "31–37 von 37", Weiter gesperrt', t4.length === 7 && t4[0] === 'Z31' && t4[6] === 'Z37' && /31–37 von 37/.test(await txt(E1 + ' .db-pager'))
    && await p.evaluate((s) => document.querySelectorAll(s + ' .db-pg-btn')[1].disabled, E1), [t4, await txt(E1 + ' .db-pager')]);
  // Suche -> Seite 1
  await p.fill(E1 + ' .db-search', 'Z3');
  await until(async () => !(await p.$(E1 + ' .db-pager')));
  const ts = await titles(E1);
  ok('C: Suche "Z3" (Z30..Z37 = 8 Treffer): alle 8 sichtbar, keine Leiste mehr', ts.length === 8 && ts[0] === 'Z30', ts);
  await p.fill(E1 + ' .db-search', '');
  await until(async () => (await rows(E1)) === 10);
  ok('C: Suche leer -> wieder Seite 1 von 4 (Seite zurueckgesetzt)', /Seite 1 von 4/.test(await txt(E1 + ' .db-pager')), await txt(E1 + ' .db-pager'));

  await p.locator(E2).screenshot({ path: SHOTS + '/vorher-eingebettet.png' }).catch(() => null);
  ok('B: bestehender Block ohne Marke: alle 37 Zeilen, keine Leiste', (await rows(E2)) === N && !(await p.$(E2 + ' .db-pager')), await rows(E2));

  // D: neue Zeile springt auf ihre Seite (Block e1, + Neu)
  await p.click(E1 + ' .db-new-row');
  await until(async () => (await titles(E1)).includes(''));
  ok('D: + Neu: neue (leere) Zeile ist sichtbar, Leiste "Seite 4 von 4" (38 Zeilen)', (await titles(E1)).includes('') && /Seite 4 von 4/.test(await txt(E1 + ' .db-pager')) && /von 38/.test(await txt(E1 + ' .db-pager')), await txt(E1 + ' .db-pager'));

  // E: Marke fresh wird verbraucht - nach der naechsten echten Block-Aenderung (Titel ausblenden) stehen im Block die Ansicht
  // mit page_size 10 und KEIN fresh mehr (beide Editoren; Tiptap: Regel 0 haelt unbekannte Felder, fresh muss "known" sein)
  await p.click(E1 + ' .db-gear');
  const hcb = p.locator('.vs-row.vs-check', { hasText: 'Datenbanktitel anzeigen' }).locator('input');
  await hcb.waitFor({ timeout: 5000 }); await hcb.uncheck(); await p.keyboard.press('Escape');
  const e1d = await until(async () => {
    const b = JSON.parse((await api('GET', '/api/notes/' + pg)).body || '{}').blocks || [];
    const d = (b.find((x) => x.id === 'e1') || {}).data || {}; return d.hide_title ? d : null;
  }, 10000);
  ok('E: Marke verbraucht: Block hat Ansicht mit page_size 10, kein fresh', !!e1d && Array.isArray(e1d.views) && e1d.views[0] && e1d.views[0].page_size === 10 && !('fresh' in e1d), e1d);

  // Vollansicht: Einstellung im Menue
  await p.goto(BASE + '/notes?t=' + Date.now() + '#' + db);
  await p.waitForSelector('.db-row', { timeout: 15000 });
  await sleep(500);
  ok('Vollansicht unveraendert: alle Zeilen, keine Leiste', (await p.$$('.db-row')).length >= N && !(await p.$('.db-pager')), (await p.$$('.db-row')).length);
  await p.screenshot({ path: SHOTS + '/vollansicht-vorher.png' }).catch(() => null);
  await p.click('.db-gear');
  const sel = p.locator('.vs-row', { hasText: 'Einträge pro Seite' }).locator('select');
  await sel.waitFor({ timeout: 5000 });
  await sel.selectOption('25');
  await until(async () => await p.$('.db-pager'));
  ok('Vollansicht: Menue "Einträge pro Seite" = 25 -> Leiste "Seite 1 von 2" (38 Zeilen), 25 Zeilen', /Seite 1 von 2/.test(await p.evaluate(() => document.querySelector('.db-pager').textContent)) && (await p.$$('.db-row')).length === 25,
    await p.evaluate(() => document.querySelector('.db-pager') && document.querySelector('.db-pager').textContent));
  await sleep(1500);
  const sv = (await api('GET', '/api/notes/' + db)).schema.views[0];
  ok('Einstellung im Server gespeichert (page_size 25)', sv.page_size === 25, sv);
  await p.keyboard.press('Escape');
  await p.screenshot({ path: SHOTS + '/vollansicht-nachher.png' }).catch(() => null);
  // zurueck auf "Alle"
  await p.click('.db-gear');
  await p.locator('.vs-row', { hasText: 'Einträge pro Seite' }).locator('select').selectOption('');
  await sleep(500);
  ok('Alle: Leiste weg, wieder alle Zeilen', !(await p.$('.db-pager')) && (await p.$$('.db-row')).length === N + 1, (await p.$$('.db-row')).length);
  ok('Keine Seitenfehler', !errs.length, errs);
  for (const id of [pg, db]) await api('DELETE', '/api/notes/' + id);
  await br.close();
  if (!process.env.CK) py('del');
  const n = res.filter(Boolean).length;
  console.log('\nDB-SEITEN-BROWSER ' + n + '/' + res.length + (n === res.length ? ' ALLES GRUEN' : ' FEHLER'));
  process.exit(n === res.length ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(1); });
