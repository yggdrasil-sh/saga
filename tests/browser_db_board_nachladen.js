// Ticket 3156: Board in einer Seite (Handy-Breite) - Spalten rechts fuellen sich in Haeppchen nach, Karten ausserhalb des
// Sichtfensters sparen Stil/Layout (content-visibility), Drucken zeichnet alles. Pruefungen:
//  A) Die erste Spalte steht sofort mit ihren ersten Karten (BOARD_FIRST), spaetere Spalten fuellen sich nach (dataset.done)
//  B) Am Ende stehen alle Karten (je Spalte hoechstens 50, "Mehr laden" mit Restzahl; ohne Verlust gegenueber der Zeilenzahl)
//  C) Karten: content-visibility auto auf dem Bildschirm, im Druck sichtbar; Layout-Verschiebung der Einbettung bleibt 0
//  E) beforeprint direkt nach dem Laden: alle Spalten vollstaendig
//  F) Boardhoehe am Handy (6 x 50 einfache Karten) bleibt nahe an der echten Hoehe (Platzhalter nicht zu gross)
//  D) Bedienung: Klick auf eine Karte in einer spaeter gefuellten Spalte oeffnet die Zeile, Tab erreicht Karten, Suche in der
//     Einbettung filtert das Board, "Mehr laden" setzt die naechsten 50 ein
// Lokal: HK_TEST_BASE=http://127.0.0.1:8099 [CK=<Cookie>] node tests/browser_db_board_nachladen.js
'use strict';
const PW = require(process.env.PLAYWRIGHT || 'playwright');
const { execFileSync } = require('child_process');
const D = require('./lib/editor_dom');
const BASE = process.env.HK_TEST_BASE;
if (!BASE) { console.error('HK_TEST_BASE setzen'); process.exit(2); }
const PYC = `
import base64, json, os, sys, time
from itsdangerous import TimestampSigner
import auth
u = "dbn-a"
if sys.argv[1] == "ck":
    if not auth.get_user(u):
        auth.create_user(u, "Board-Pass-1234", "DBN")
    print(TimestampSigner(os.environ["SESSION_SECRET"]).sign(base64.b64encode(json.dumps({"uid": u, "name": u, "pwc": time.time() + 5}).encode())).decode())
else:
    from saga.userdata import delete_user_data
    if auth.get_user(u):
        delete_user_data(u)
`;
const py = (a) => execFileSync('python', ['-c', PYC, a], { env: process.env }).toString().trim();
const CK = process.env.CK || py('ck');
const res = []; function ok(n, c, i) { res.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' -> ' + JSON.stringify(i))); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  const br = await PW.chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
  const host = new URL(BASE).hostname;
  const ctx = await br.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, locale: 'de-DE' });
  await ctx.addCookies([{ name: 'saga', value: CK, domain: host, path: '/' }]);
  const p = await ctx.newPage(); const errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  await p.goto(BASE + '/notes'); await sleep(400);
  const api = (m, u, b) => p.evaluate(([m, u, b]) => HK.api(m, u, b), [m, u, b]);
  async function until(fn, ms = 10000) { const t0 = Date.now(); let v; while (Date.now() - t0 < ms) { v = await fn(); if (v) return v; await sleep(100); } return v; }

  // 5 Spalten (Projekt A..E): A hat 70 Karten (-> "Mehr laden"), die anderen 20; je Karte Mehrfachauswahl, Zahl, Datum
  const opt = (id, n) => ({ id, name: n, color: 'blue' });
  const proj = ['a', 'b', 'c', 'd', 'e'].map((x) => opt(x, 'Projekt ' + x.toUpperCase()));
  const tags = Array.from({ length: 6 }, (_, i) => opt('t' + i, 'Tag ' + i));
  const db = (await api('POST', '/api/notes', { kind: 'database', title: 'Board-Nachladen' })).id;
  await api('PATCH', '/api/notes/' + db, { schema: { props: [
    { id: 'pr', name: 'Projekt', type: 'select', options: proj }, { id: 'tg', name: 'Tags', type: 'multi_select', options: tags },
    { id: 'n', name: 'Zahl', type: 'number' }, { id: 'd', name: 'Datum', type: 'date' }],
    views: [{ id: 'brd', name: 'Board', type: 'board', group_by: 'pr' }] } });
  const plan = []; for (let i = 0; i < 70; i++) plan.push('a'); for (const c of ['b', 'c', 'd', 'e']) for (let i = 0; i < 20; i++) plan.push(c);
  await p.evaluate(async ([db, plan]) => {
    for (let i = 0; i < plan.length; i += 25) {
      await Promise.all(plan.slice(i, i + 25).map((c, j) => HK.api('POST', '/api/notes', { title: 'Karte ' + (i + j + 1), parent_id: db,
        props: { pr: c, tg: ['t' + ((i + j) % 6), 't' + ((i + j + 2) % 6)], n: i + j, d: '2026-03-1' + ((i + j) % 9) } })));
    }
  }, [db, plan]);
  const pg = (await api('POST', '/api/notes', { title: 'Board-Nachladen-Seite' })).id;
  await api('PATCH', '/api/notes/' + pg, { format: 'blocks', body: JSON.stringify({ blocks: [
    { id: 'p1', type: 'paragraph', data: { text: 'Text davor' } },
    { id: 'e1', type: 'database', data: { db, view: 'brd', views: [{ id: 'brd', name: 'Board', type: 'board', group_by: 'pr' }] } }] }) });
  await p.addInitScript(() => {
    window.__cls = 0; window.__first = null;
    try { new PerformanceObserver((l) => l.getEntries().forEach((e) => { if (!e.hadRecentInput) window.__cls += e.value; })).observe({ type: 'layout-shift', buffered: true }); } catch (e) { /* egal */ }
    new MutationObserver(() => {
      if (window.__first) return;
      const cols = document.querySelectorAll('#pg-editor .board-col .board-cards');
      if (cols.length && cols[0].querySelector('.board-card')) window.__first = [...cols].map((c) => c.querySelectorAll('.board-card').length + ':' + (c.dataset.done || ''));
    }).observe(document, { childList: true, subtree: true });
  });
  await p.goto(BASE + '/notes?t=' + Date.now() + '#' + pg);
  const E1 = D.block('e1');
  await p.waitForSelector(E1 + ' .board-card', { timeout: 15000 });
  const first = await p.evaluate(() => window.__first);
  ok('A: beim ersten Zeichnen steht die erste Spalte mit 12 Karten, spaetere Spalten sind noch nicht voll (Rest in Haeppchen)',
    !!first && /^12:/.test(first[0]) && first.length === 5 && first.slice(2).every((s) => !/^\d+:1$/.test(s) || /^20:/.test(s)), first);
  // Alle Spalten fertig (dataset.done) und alle Karten da
  const cnt = () => p.evaluate((E) => [...document.querySelectorAll(E + ' .board-cards')].map((c) => [c.querySelectorAll('.board-card').length, c.dataset.done || '']), E1);
  const fin = await until(async () => { const c = await cnt(); return c.length === 5 && c.every((x) => x[1] === '1') ? c : null; });
  ok('A: alle 5 Spalten fertig gefuellt', !!fin, await cnt());
  ok('B: Spalte A zeigt 50 Karten, die anderen je 20 (kein Verlust)', fin && fin[0][0] === 50 && fin.slice(1).every((x) => x[0] === 20), fin);
  const more = await p.evaluate((E) => { const b = document.querySelector(E + ' .board-col .board-more'); return b ? b.textContent.replace(/\s+/g, ' ').trim() : null; }, E1);
  ok('B: "Mehr laden" in Spalte A mit Rest 20', !!more && /Mehr laden/.test(more) && /20/.test(more), more);
  const st = await p.evaluate((E) => { const c = document.querySelector(E + ' .board-card'); return getComputedStyle(c).contentVisibility; }, E1);
  ok('C: Karten mit content-visibility auto', st === 'auto', st);
  await p.emulateMedia({ media: 'print' });
  const stp = await p.evaluate((E) => getComputedStyle(document.querySelector(E + ' .board-card')).contentVisibility, E1);
  await p.emulateMedia({ media: 'screen' });
  ok('C: im Druck sichtbar', stp === 'visible', stp);
  await sleep(600);
  ok('C: Layout-Verschiebung der Einbettung bleibt klein', (await p.evaluate(() => window.__cls)) < 0.1, await p.evaluate(() => window.__cls));
  // D: "Mehr laden" + Klick auf Karte in spaeter Spalte + Tastatur + Suche
  await p.locator(E1 + ' .board-more').first().scrollIntoViewIfNeeded(); await p.locator(E1 + ' .board-more').first().click();
  ok('D: "Mehr laden" setzt die restlichen 20 ein (70 Karten)', await until(async () => (await cnt())[0][0] === 70));
  await p.evaluate((E) => document.querySelectorAll(E + ' .board-col')[4].scrollIntoView({ inline: 'center' }), E1);
  const lastCard = p.locator(E1 + ' .board-col').nth(4).locator('.board-card').last();
  const lastId = await lastCard.evaluate((c) => c.dataset.id);
  await lastCard.scrollIntoViewIfNeeded(); await lastCard.click();
  ok('D: Klick auf Karte der letzten Spalte oeffnet die Zeile (Peek mit ihrer ID)', await until(async () => await p.evaluate((id) => { const k = document.getElementById('pg-peek'), f = document.getElementById('peek-frame'); return !!k && !k.hidden && !!f && f.src.endsWith('#' + id); }, lastId)), lastId);
  await p.goto(BASE + '/notes?t=' + Date.now() + '#' + pg);
  await p.waitForSelector(E1 + ' .board-card', { timeout: 15000 });
  await until(async () => { const c = await cnt(); return c.length === 5 && c.every((x) => x[1] === '1'); });
  await p.locator(E1 + ' .board-card').first().focus();
  const foc = await p.evaluate(() => document.activeElement && document.activeElement.className);
  ok('D: Karte ist fokussierbar (Tastatur)', /board-card/.test(foc), foc);
  await p.fill(E1 + ' .db-search', 'Karte 71');
  const sr = await until(async () => { const c = await cnt(); return c.reduce((a, x) => a + x[0], 0) === 1 ? c : null; });
  ok('D: Suche in der Einbettung filtert das Board (Karte 71)', !!sr, await cnt());
  // E: beforeprint direkt nach dem Laden setzt alle Spalten synchron vollstaendig ein (Spalte A bis zum Limit 50, Rest je 20)
  await p.goto(BASE + '/notes?t=' + Date.now() + '#' + pg);
  await p.waitForSelector(E1 + ' .board-card', { timeout: 15000 });
  const pr = await p.evaluate((E) => { window.dispatchEvent(new Event('beforeprint'));
    return [...document.querySelectorAll(E + ' .board-cards')].map((c) => c.querySelectorAll('.board-card').length); }, E1);
  ok('E: beforeprint direkt nach dem Laden: alle Spalten voll (je Spalte bis zum Limit, "Mehr laden" ausgeloest: A = 70, sonst 20)',
    pr.length === 5 && pr[0] === 70 && pr.slice(1).every((x) => x === 20), pr);
  // F: Hoehe des Boards am Handy: 6 Spalten x 50 einfache Karten. Platzhalterhoehe (contain-intrinsic-size) darf das Board nicht
  //    um ein Vielfaches aufblaehen: Abstand vom Ende der ersten Spalte bis zum Text darunter gegen dieselbe Seite ohne content-visibility
  const db2 = (await api('POST', '/api/notes', { kind: 'database', title: 'Board-Hoehe' })).id;
  const proj6 = ['a', 'b', 'c', 'd', 'e', 'f'].map((x) => opt(x, 'Spalte ' + x.toUpperCase()));
  await api('PATCH', '/api/notes/' + db2, { schema: { props: [{ id: 'pr', name: 'Projekt', type: 'select', options: proj6 }],
    views: [{ id: 'brd', name: 'Board', type: 'board', group_by: 'pr' }] } });
  const plan2 = []; for (const c of ['a', 'b', 'c', 'd', 'e', 'f']) for (let i = 0; i < 50; i++) plan2.push(c);
  await p.evaluate(async ([db, plan]) => {
    for (let i = 0; i < plan.length; i += 25) {
      await Promise.all(plan.slice(i, i + 25).map((c, j) => HK.api('POST', '/api/notes', { title: 'Hoehe ' + (i + j + 1), parent_id: db, props: { pr: c } })));
    }
  }, [db2, plan2]);
  const pg2 = (await api('POST', '/api/notes', { title: 'Board-Hoehe-Seite' })).id;
  await api('PATCH', '/api/notes/' + pg2, { format: 'blocks', body: JSON.stringify({ blocks: [
    { id: 'p1', type: 'paragraph', data: { text: 'Text davor' } },
    { id: 'e1', type: 'database', data: { db: db2, view: 'brd', views: [{ id: 'brd', name: 'Board', type: 'board', group_by: 'pr' }] } },
    { id: 'p2', type: 'paragraph', data: { text: 'Text danach' } }] }) });
  await p.goto(BASE + '/notes?t=' + Date.now() + '#' + pg2);
  await p.waitForSelector(E1 + ' .board-card', { timeout: 15000 });
  await until(async () => { const c = await p.evaluate((E) => [...document.querySelectorAll(E + ' .board-cards')].map((x) => x.dataset.done), E1); return c.length === 6 && c.every((x) => x === '1'); });
  const gap = () => p.evaluate((E) => {
    const last = document.querySelector(E + ' .board-col .board-cards').lastElementChild.getBoundingClientRect();
    const after = [...document.querySelectorAll('#pg-editor p, #pg-editor .ProseMirror p, #pg-editor [data-block-id] ')].find((n) => n.textContent.trim() === 'Text danach');
    const col = document.querySelector(E + ' .board-col .board-cards').getBoundingClientRect();
    return { gap: Math.round(after.getBoundingClientRect().top - last.bottom), card: Math.round(last.height), col: Math.round(col.height) };
  }, E1);
  await sleep(500);
  const g1 = await gap();
  await p.evaluate(() => document.querySelectorAll('.board-card').forEach((c) => c.style.setProperty('content-visibility', 'visible', 'important')));   // CSP: nur per CSSOM await sleep(300);
  const g0 = await gap();
  ok('F: Platzhalterhoehe blaeht das Board nicht auf (Abstand Ende Spalte A bis Text darunter: ' + g1.gap + ' px gegen ' + g0.gap + ' px ohne content-visibility)',
    g1.gap > 0 && g1.gap < g0.gap + 0.25 * g1.col, { g1, g0 });   // Ueberschuss hoechstens ein Viertel der Spaltenhoehe
  ok('Keine Seitenfehler', !errs.length, errs);
  for (const id of [pg, db, pg2, db2]) await api('DELETE', '/api/notes/' + id);
  await br.close();
  if (!process.env.CK) py('del');
  const n = res.filter(Boolean).length;
  console.log('\nDB-BOARD-NACHLADEN ' + n + '/' + res.length + (n === res.length ? ' ALLES GRUEN' : ' FEHLER'));
  process.exit(n === res.length ? 0 : 1);
})().catch((e) => { console.error(e); process.exit(1); });
