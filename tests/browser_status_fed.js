// Browser-Reihe 2.6 (Bugs-DB 2390/2391): Ausnahme-Suche unter "Erreichbarkeit" (static/push.js excCard) mit einer Person
// eines verbundenen Servers - Treffer aus dessen Adressbuch waehlbar (Kennung '~x@host'), Eintrag und GET /api/account/status
// mit Namen samt Herkunft, nach Neuladen gleich; dazu HKPush.remoteRef gegen die Formen von GET /api/share/targets.
// 2393: Host nur in der Unterzeile (HKPush.remoteTitle), Kennungen mit IPv6-Host in [] (HKPush.handleOk, direkte Eingabe).
// 2405: direkte Eingabe wie Treffer (Zeile ohne Host, Host in der Unterzeile), nichts abgeschnitten, Tooltip.
// Startet keine Server: tests/browser_status_fed.py baut die zwei Instanzen und ruft das hier auf.
//   BASE_A=http://host:port CK_A=<Cookie-Wert> HB=<host von B> FIND=bert FIND_NAME="Bert Gast" [SHOTS=/ordner]
//   [NUR_BILDER=1 (Vorher-Stand: nur Bilder, keine Pruefungen)] [BR=firefox] [PLAYWRIGHT=..] node tests/browser_status_fed.js
// Bilder: hell, schmal 390x844 und breit 1440x900 - <tag>-1-suche (Trefferliste), <tag>-2-liste (Eintrag nach Neuladen),
// <tag>-3-ipv6 (direkte Eingabe mit IPv6-Host), <tag>-4-ipv6-liste (deren Eintrag).
'use strict';
const pw = require(process.env.PLAYWRIGHT || 'playwright-core');
const fs = require('fs'), path = require('path');
const E = process.env, BASE = E.BASE_A, HB = E.HB, FIND = E.FIND || 'bert', NAME = E.FIND_NAME || 'Bert Gast';
const NUR = E.NUR_BILDER === '1', FF = E.BR === 'firefox', SHOTS = E.SHOTS || '', BRN = FF ? 'firefox' : 'chromium';
if (!BASE || !E.CK_A || !HB) { console.error('BASE_A, CK_A, HB setzen'); process.exit(2); }
const res = [], errs = [];
function ok(name, cond, info) { if (NUR) return; res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' [' + BRN + '] ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info))); }
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function until(fn, ms = 10000, step = 100) { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn().catch(() => null); if (v) return v; await sleep(step); } return v; }
async function shot(p, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await p.waitForTimeout(300);
  await p.screenshot({ path: path.join(SHOTS, name + '.png') }).catch(e => console.log('--   Bild ' + name + ': ' + e.message));
}
const papi = (p, m, u, b) => p.evaluate(([m, u, b]) => fetch(u, { method: m, credentials: 'same-origin',
  headers: Object.assign({ 'X-Saga': '1' }, b !== undefined ? { 'Content-Type': 'application/json' } : {}), body: b !== undefined ? JSON.stringify(b) : undefined })
  .then(async r => ({ status: r.status, d: await r.json().catch(() => ({})) })), [m, u, b === undefined ? undefined : b]);
const esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

async function reach(p) {
  await p.goto(BASE + '/dashboard?settings=reach'); await p.waitForSelector('#us-reach', { timeout: 15000 }); await p.waitForTimeout(500);
  await p.evaluate(() => { const q = document.getElementById('us-exc-q'); if (q) q.scrollIntoView({ block: 'center' }); });
}
const items = p => p.evaluate(() => [...document.querySelectorAll('#us-reach .us-exc-i .us-exc-t')].map(x => x.textContent));

async function runView(browser, tag, vp) {
  const ctx = await browser.newContext({ viewport: vp, locale: 'de-DE', colorScheme: 'light', timezoneId: 'Europe/Berlin' });
  await ctx.addCookies([{ name: 'saga', value: E.CK_A, domain: new URL(BASE).hostname, path: '/' }]);
  const p = await ctx.newPage();
  p.on('pageerror', e => { errs.push(e.message); console.log('  [pageerror] ' + e.message); });
  await reach(p);
  await papi(p, 'PUT', '/api/account/status/prefs', { exceptions: [] });
  await reach(p);
  // Suche: Treffer aus dem Adressbuch von B
  await p.fill('#us-exc-q', FIND);
  await until(() => p.evaluate(() => { const r = document.getElementById('us-exc-res'); return r && !r.hidden && r.children.length > 0; }), 8000);
  const opts = await p.evaluate(() => [...document.querySelectorAll('#us-exc-res [role=option]')].map(o => o.textContent));
  const parts = await p.evaluate(() => [...document.querySelectorAll('#us-exc-res [role=option]')].map(o => [(o.querySelector('.us-exc-t') || {}).textContent || '', (o.querySelector('.us-exc-k') || {}).textContent || '']));
  await shot(p, tag + '-1-suche');
  const hit = opts.findIndex(t => t.indexOf(NAME) >= 0);
  ok(tag + ': Person von B in der Trefferliste (' + JSON.stringify(opts) + ')', hit >= 0, opts);
  ok(tag + ': Host nicht doppelt (Name · Host ohne zweite Unterzeile)', hit >= 0 && opts[hit].split(HB).length === 2, opts[hit]);
  // Bugs-DB 2393: Host nur in der Unterzeile, die Zeile traegt den Namen
  if (!NUR) ok(tag + ': Zeile "' + NAME + '", Unterzeile Host (' + JSON.stringify(parts[hit]) + ')', hit >= 0 && parts[hit][0] === NAME && parts[hit][1] === HB, parts[hit]);
  const want = NAME + ' (' + HB + ')';
  if (hit >= 0 && !NUR) {
    const w = p.waitForResponse(r => r.url().indexOf('/api/account/status/prefs') >= 0, { timeout: 8000 });
    for (let i = 0; i <= hit; i++) await p.press('#us-exc-q', 'ArrowDown');
    await p.press('#us-exc-q', 'Enter');
    const r = await w.catch(() => null);
    ok(tag + ': Speichern 200', r && r.status() === 200, r && r.status());
    await p.waitForTimeout(300);
    const li = await items(p);
    ok(tag + ': Eintrag mit Namen und Herkunft (' + JSON.stringify(li) + ')', li.length === 1 && li[0] === want, li);
  } else {
    // Vorher-Stand: Ausnahme direkt per API (Server nimmt '~x@host' schon an), damit die Liste zu sehen ist
    const t = await papi(p, 'GET', '/api/share/targets?q=' + encodeURIComponent(FIND));
    const h = ((t.d.remote || []).find(x => (x.name || '') === NAME) || {}).handle;
    if (h) await papi(p, 'PUT', '/api/account/status/prefs', { exceptions: [{ type: 'user', ref: h }] });
  }
  const g = await papi(p, 'GET', '/api/account/status');
  const ex = (g.d.exceptions || [])[0] || {};
  ok(tag + ': GET /api/account/status - Kennung ~x@host', new RegExp('^~[a-z2-7]{16}@' + esc(HB) + '$').test(ex.ref || ''), ex);
  ok(tag + ': GET /api/account/status - Name mit Herkunft (' + JSON.stringify(ex.name) + ')', ex.name === want, ex);
  ok(tag + ': kein Anmeldename in der Antwort', JSON.stringify(g.d).indexOf('fb-bert') < 0);
  await reach(p);
  const li2 = await items(p);
  ok(tag + ': nach Neuladen gleich', li2.length === 1 && li2[0] === want, li2);
  await shot(p, tag + '-2-liste');
  if (tag === 'breit') {
    // Formen von GET /api/share/targets (wie Reach2387Test der Android-App)
    const h16 = 'abcdefghijklmnop', R = await p.evaluate(h => {
      const f = window.HKPush && window.HKPush.remoteRef; if (!f) return null;
      return [f({ type: 'remote', target: '@~' + h + '@b.example', handle: '~' + h + '@b.example' }),
              f({ type: 'remote', target: '@anna@b.example', handle: '~' + h + '@b.example' }),
              f({ type: 'remote', target: '@~' + h + '@b.example' }),
              f({ type: 'remote', target: '@anna@b.example' }),
              f({ type: 'remote_group', target: 'team@b.example', handle: '~' + h + '@b.example' }),
              f({ target: '~' + h + '@b.example' }),
              f({ type: 'remote', handle: '~' + h }),
              f({ type: 'remote', handle: ' ~' + h + '@b.example ' }),
              f({ type: 'remote', handle: '~' + h + '@B.example' })];
    }, h16);
    const H = '~' + h16 + '@b.example';
    ok('remoteRef: Formen des Servers (' + JSON.stringify(R) + ')',
       JSON.stringify(R) === JSON.stringify([H, H, H, null, null, H, null, H, null]), R);
    if (!NUR) {
      // Bugs-DB 2393: Zeile/Unterzeile (wie UserStatusLogic.remoteTitle) und IPv6-Hosts wie der Server (contacts._RREF)
      const T2 = await p.evaluate(([H, h16]) => {
        const f = window.HKPush && window.HKPush.remoteTitle; if (!f) return null;
        return [f('Anna Berg · b.example', 'b.example'), f('Anna Berg · b.example · anna', 'b.example'),
                f('Anna Berg · [2001:db8::1]:8443', '[2001:db8::1]:8443'), f('Anna Berg', 'b.example'),
                f('Person auf b.example (spqz)', 'b.example'), f('Anna Berg', ''),
                // 2405: mit Kennung - Ersatzname des Servers bzw. "Name (host)" (remote_label): Host in die Unterzeile
                f('Person auf b.example (mnop)', 'b.example', H), f('Bert Gast (b.example)', 'b.example', H),
                f('Person auf [2001:db8::1]:8443 (mnop)', '[2001:db8::1]:8443', '~' + h16 + '@[2001:db8::1]:8443'),
                f('Person auf c.example (mnop)', 'b.example', H)];
      }, [H, h16]);
      ok('remoteTitle: Host nur in der Unterzeile (' + JSON.stringify(T2) + ')', JSON.stringify(T2) === JSON.stringify([
         ['Anna Berg', 'b.example'], ['Anna Berg · anna', 'b.example'], ['Anna Berg', '[2001:db8::1]:8443'], ['Anna Berg', 'b.example'],
         ['Person auf b.example (spqz)', ''], ['Anna Berg', ''], ['Unbekannte Person (mnop)', 'b.example'], ['Bert Gast', 'b.example'],
         ['Unbekannte Person (mnop)', '[2001:db8::1]:8443'], ['Person auf c.example (mnop)', 'b.example']]), T2);
      const V6 = await p.evaluate(h => {
        const f = window.HKPush && window.HKPush.handleOk; if (!f) return null;
        return ['@[2001:db8::1]', '@[2001:db8::1]:8443', '@[::1]', '@b.example', '', '@[2001:DB8::1]', '@[2001:db8:: 1]', '@[::1]/x', '@a@[::1]', '@']
          .map(x => f('~' + h + x));
      }, h16);
      ok('Kennung: IPv6-Host in [] gueltig wie am Server (' + JSON.stringify(V6) + ')',
         JSON.stringify(V6) === JSON.stringify([true, true, true, true, true, false, false, false, false, false]), V6);
    }
  }
  {
    // direkte Eingabe mit IPv6-Host: waehlbar, der Server nimmt sie an. 2405: Zeile ohne Host ("Unbekannte Person (mnop)"),
    // Host nur in der Unterzeile wie bei Treffern, nichts abgeschnitten (Umbruch), die ganze Kennung im Tooltip
    const h16 = 'abcdefghijklmnop';
    await papi(p, 'PUT', '/api/account/status/prefs', { exceptions: [] });
    await reach(p);
    const ref6 = '~' + h16 + '@[2001:db8::1]';
    await p.fill('#us-exc-q', ref6);
    const o6 = await until(() => p.evaluate(() => {
      const r = document.getElementById('us-exc-res'), o = [...document.querySelectorAll('#us-exc-res [role=option]')];
      const cut = x => x.scrollWidth > x.clientWidth + 1;
      const txt = (x, s) => (x.querySelector(s) || {}).textContent || '';
      return o.length ? o.map(x => ({ t: txt(x, '.us-exc-t'), k: txt(x, '.us-exc-k'), tip: x.title || '',
        cut: cut(r) || cut(x) || [...x.children].some(cut) })) : null;
    }), NUR ? 4000 : 8000);
    ok(tag + ': IPv6-Kennung direkt waehlbar (' + JSON.stringify(o6) + ')', o6 && o6.length === 1, o6);
    ok(tag + ': direkte Eingabe - Zeile ohne Host, Unterzeile Host',
       o6 && o6[0].t === 'Unbekannte Person (mnop)' && o6[0].k === '[2001:db8::1]', o6);
    ok(tag + ': direkte Eingabe - nichts abgeschnitten', o6 && !o6[0].cut, o6);
    ok(tag + ': direkte Eingabe - Kennung im Tooltip', o6 && o6[0].tip.indexOf(ref6) >= 0, o6);
    await shot(p, tag + '-3-ipv6');
    if (o6 && !NUR) {
      const w = p.waitForResponse(r => r.url().indexOf('/api/account/status/prefs') >= 0, { timeout: 8000 });
      await p.press('#us-exc-q', 'ArrowDown'); await p.press('#us-exc-q', 'Enter');
      const r = await w.catch(() => null);
      ok(tag + ': IPv6-Kennung: Speichern 200', r && r.status() === 200, r && r.status());
      const g6 = await papi(p, 'GET', '/api/account/status');
      ok(tag + ': IPv6-Kennung: GET /api/account/status', ((g6.d.exceptions || [])[0] || {}).ref === ref6, g6.d.exceptions);
      await p.waitForTimeout(300);
      const tip = await p.evaluate(() => [...document.querySelectorAll('#us-reach .us-exc-i .us-exc-t')].map(x => x.title));
      ok(tag + ': Eintrag mit Tooltip (' + JSON.stringify(tip) + ')', tip.length === 1 && tip[0].length > 0, tip);
      await shot(p, tag + '-4-ipv6-liste');
    } else if (NUR) {
      await papi(p, 'PUT', '/api/account/status/prefs', { exceptions: [{ type: 'user', ref: ref6 }] });
      await reach(p);
      await shot(p, tag + '-4-ipv6-liste');
    }
  }
  await papi(p, 'PUT', '/api/account/status/prefs', { exceptions: [] });
  await ctx.close();
}

(async () => {
  const browser = await (FF ? pw.firefox : pw.chromium).launch({ headless: true });
  try {
    await runView(browser, 'schmal', { width: 390, height: 844 });
    await runView(browser, 'breit', { width: 1440, height: 900 });
  } catch (e) {
    console.log('FEHLER ' + (e && e.stack || e)); res.push(false);
  } finally {
    await browser.close();
  }
  ok('keine Seitenfehler (' + errs.length + ')', errs.length === 0, errs.slice(0, 3));
  const good = NUR || (res.length > 0 && res.every(Boolean));
  console.log('\nBROWSER-STATUS-FED ' + res.filter(Boolean).length + '/' + res.length + ' OK – ' + (NUR ? 'NUR BILDER' : good ? 'ALLES GRUEN' : 'FEHLER'));
  process.exit(good ? 0 : 1);
})();
