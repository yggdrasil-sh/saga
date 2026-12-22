// 2.5 (Testrunde Web, Nr. 173): 1:1-Anruf klingelt beim Gegenueber zuverlaessig - auch wenn die Person die Chat-Seite
// gerade (neu) laedt und der Anruf kommt, bevor ihr Live-Kanal steht, und bei mehreren Anrufen kurz hintereinander
// (Abstand 3-8 s, abwechselnd abgelehnt, aufgelegt, nicht angenommen und angenommen).
//   SAGA_BASE=... SAGA_USER/PASS SAGA_USER2/PASS2 [PLAYWRIGHT=...] [RUNDEN=6] node tests/browser_klingeln.js
'use strict';
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright-core');
const fs = require('fs'), path = require('path'), os = require('os');
const { MEDIEN_ARGS, haengerDump } = require('./lib/medien');
const E = process.env, BASE = E.SAGA_BASE;
if (!BASE || !E.SAGA_USER || !E.SAGA_PASS || !E.SAGA_USER2 || !E.SAGA_PASS2) { console.error('SAGA_BASE, SAGA_USER/PASS, SAGA_USER2/PASS2 setzen'); process.exit(2); }
const SHOTS = E.SHOTS || '';
const res = [], PAGES = {};
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info))); }
async function shot(p, name) { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await p.screenshot({ path: path.join(SHOTS, name + '.png') }); } }
const sleep = ms => new Promise(r => setTimeout(r, ms));
async function until(fn, ms = 20000, step = 200) { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn(); if (v) return v; await sleep(step); } return v; }

async function session(browser, user, pass) {
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: 'de-DE' });
  await ctx.grantPermissions(['camera', 'microphone'], { origin: BASE });
  // 3384: fetch-Verlauf in der Seite (Anfrage, Antwort, Fehler mit Zeit) - zeigt, wo ein Anruf-Start haengen bleibt
  await ctx.addInitScript(() => {
    const t0 = Date.now(), L = window.__fl = [], add = x => { L.push(((Date.now() - t0) / 1000).toFixed(2) + ' ' + x); if (L.length > 400) L.shift(); };
    const of = window.fetch; if (!of) return;
    window.fetch = function (u, o) {
      const url = String(u && u.url || u).replace(location.origin, ''), m = (o && o.method) || 'GET', k = m + ' ' + url.slice(0, 90);
      if (/^\/(static|i18n)/.test(url) || /events/.test(url)) return of.apply(this, arguments);
      add('> ' + k);
      return of.apply(this, arguments).then(r => { add('< ' + r.status + ' ' + k); return r; }, e => { add('! ' + String(e).slice(0, 60) + ' ' + k); throw e; });
    };
  });
  const p = await ctx.newPage();
  // 3384: Verlauf der Seite (Konsole, Fehler, fehlgeschlagene/langsame Anfragen) mit Zeit - wird bei Rot ausgegeben
  const T0 = Date.now(), lg = p.hkLog = [], add = x => { lg.push(((Date.now() - T0) / 1000).toFixed(1) + ' ' + x); if (lg.length > 300) lg.shift(); };
  p.on('pageerror', e => { add('pageerror ' + e.message); console.log('  [pageerror ' + user + '] ' + e.message); });
  p.on('console', m => { add('console ' + m.type() + ' ' + m.text().slice(0, 200)); if (E.DEBUG) console.log('  [console ' + user + '] ' + m.text()); });
  p.on('requestfailed', r => add('requestfailed ' + r.method() + ' ' + r.url().replace(BASE, '') + ' ' + (r.failure() || {}).errorText));
  p.on('response', r => { if (r.status() >= 400 && !/static/.test(r.url())) add('HTTP ' + r.status() + ' ' + r.request().method() + ' ' + r.url().replace(BASE, '')); });
  p.on('request', r => { r._t = Date.now(); });
  p.on('requestfinished', r => { if (Date.now() - (r._t || Date.now()) > 3000) add('langsam ' + (Date.now() - r._t) + ' ms ' + r.method() + ' ' + r.url().replace(BASE, '')); });
  await p.goto(BASE + '/login');
  await p.fill('input[name=username], input#username, input[type=text]', user);
  await p.fill('input[type=password]', pass);
  await Promise.all([p.waitForLoadState('networkidle').catch(() => {}), p.press('input[type=password]', 'Enter')]);
  await p.waitForTimeout(800);
  return p;
}
const RKF = u => path.join(os.tmpdir(), 'saga-browser-rk-' + BASE.replace(/\W+/g, '_') + '-' + u + '.txt');
// 3372: nicht nach fester Zeit (frueher 2,5 s) nachsehen, ob "Chats einrichten" da ist - unter Last kam der Dialog spaeter,
// die Einrichtung fiel still aus, B hatte kein Chat-Geraet und kein Anruf klingelte (0/6). Auf einen der drei Zustaende
// warten (Einrichten, Wiederherstellen, bereit) und am Ende "bereit" verlangen.
async function chatKeys(q, user) {
  const t0 = Date.now();
  await q.goto(BASE + '/chats');
  const what = () => q.evaluate(() => {
    if (document.querySelector('.ct-setup-go:not([disabled])')) return 'setup';
    if (document.querySelector('.ct-rk-go')) return 'rk';
    return window.HKChat && window.HKChat.state().ready ? 'ready' : '';
  }).catch(() => '');
  const tl = []; let last = null;
  const st = await until(async () => { const v = await what(); if (v !== last) { tl.push(((Date.now() - t0) / 1000).toFixed(1) + 's:' + (v || '-')); last = v; } return v; }, 30000);
  if (Date.now() - t0 > 5000) console.log('  Chats ' + user + ' langsam, Zustaende: ' + tl.join(' ') + '\n    ' + (q.hkLog || []).slice(-40).join('\n    '));
  if (st === 'setup') {
    await q.click('.ct-setup-go'); await q.waitForSelector('#ct-rk');
    const rk = (await q.textContent('#ct-rk')).trim(); fs.writeFileSync(RKF(user), rk, { mode: 0o600 });
    await q.click('.hk-actions .btn-primary'); await q.fill('.ct-rk-last', rk.slice(-4));
    // 3384: haengt die Einrichtung (in roten Laeufen ~21 s statt ~1 s), waehrenddessen den Zustand der Browser-Prozesse sichern
    const wd = setTimeout(() => haengerDump(E.HANG_DIR || SHOTS, 'chats-' + user).then(f => console.log('  Haenger-Abzug Chats ' + user + ': ' + f)), 6000);
    await q.click('.ct-setup-done'); await q.waitForSelector('.ct-setup-done', { state: 'detached', timeout: 60000 }).finally(() => clearTimeout(wd));
  } else if (st === 'rk' && fs.existsSync(RKF(user))) {
    await q.click('.ct-rk-go'); await q.fill('.ct-rk-in', fs.readFileSync(RKF(user), 'utf8').trim());
    await q.click('.ct-rk-ok'); await q.waitForSelector('.ct-rk-ok', { state: 'detached', timeout: 60000 });
  }
  const ready = await until(() => q.evaluate(() => !!(window.HKChat && window.HKChat.state().ready)).catch(() => false), 30000);
  console.log(`  Chats ${user}: ${st || 'kein Zustand'} -> ${ready ? 'bereit' : 'NICHT bereit'} nach ${Date.now() - t0} ms`);
  if (!ready) throw new Error('Chats von ' + user + ' nicht bereit (' + (st || 'kein Zustand') + ')');
}

// 3372: Zustand von B, wenn es nicht klingelt (Leiste "klopft an"/stumm statt Klingeln, Chat bereit, Live-Kanal, was der
// Server B als laufend meldet) - damit ein roter Lauf die Ursache zeigt statt nur "-1"
const diagB = q => q.evaluate(async () => {
  let act = null; try { act = await (await fetch('/api/calls/active', { credentials: 'same-origin', headers: { 'X-Saga': '1' } })).json(); } catch (e) { act = String(e); }
  const hold = [...document.querySelectorAll('.cl-hold-page, .cl-wait, .cl-quiet')].map(x => x.getAttribute('aria-label'));
  // 3384: Anruffenster im Wortlaut, ob getUserMedia hier antwortet (5 s), wie schnell libsodium rechnet (WASM ca. 50 ms, asm.js viel langsamer)
  const win = (document.querySelector('.cl-win') || {}).innerText || '';
  const gum = await Promise.race([navigator.mediaDevices.getUserMedia({ audio: true }).then(s => { s.getTracks().forEach(t => t.stop()); return 'ok'; }, e => 'fehler ' + e.name),
                                  new Promise(r => setTimeout(() => r('HAENGT'), 5000))]);
  let sod = null; try { const t = performance.now(); window.sodium.crypto_pwhash(32, 'x', new Uint8Array(16), 2, 16 * 1024 * 1024, window.sodium.crypto_pwhash_ALG_ARGON2ID13); sod = Math.round(performance.now() - t); } catch (e) { sod = String(e).slice(0, 60); }
  return { fl: (window.__fl || []).slice(-45), url: location.pathname, win: win.replace(/\s+/g, ' ').slice(0, 300), gum, sodium_ms: sod, wasm: typeof WebAssembly,
           chat: window.HKChat ? window.HKChat.state() : null, live: window.HKLive ? window.HKLive.state() : null,
           call: window.HKCalls ? window.HKCalls.state() : null, hold, active: act };
}).catch(e => 'diag: ' + e);

// 3694: was liegt am Klickpunkt eines Knopfs (Mitte)? Zeigt, wer den Zeiger abfaengt, wenn ein Klick nicht ankommt: Element,
// Anruffenster mit Meldung und Knoepfen, offene Dialoge, pointer-events, laufende Animationen
const klickziel = (q, sel) => q.evaluate(sel => {
  const nm = x => x ? x.tagName.toLowerCase() + (x.id ? '#' + x.id : '') + [...x.classList].map(c => '.' + c).join('') : null;
  const k = document.querySelector(sel); if (!k) return { fehlt: sel };
  const r = k.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2, oben = document.elementFromPoint(x, y), w = document.querySelector('.cl-win');
  return { punkt: [Math.round(x), Math.round(y)], oben: nm(oben), kette: (() => { const l = []; for (let e = oben; e && l.length < 6; e = e.parentElement) l.push(nm(e)); return l; })(),
           trifft: !!(oben && k.contains(oben)), zeiger: getComputedStyle(k).pointerEvents,
           fenster: w && { cls: nm(w), z: getComputedStyle(w).zIndex, meldung: (w.querySelector('.cl-status') || {}).textContent, knoepfe: [...w.querySelectorAll('.cl-ctl button')].map(b => b.textContent.trim() || b.getAttribute('aria-label')) },
           dialoge: [...document.querySelectorAll('dialog[open], [role=dialog], .hk-modal')].filter(d => d.offsetParent || getComputedStyle(d).position === 'fixed').map(nm),
           animationen: document.getAnimations().filter(n => n.playState === 'running').map(n => nm(n.effect && n.effect.target)).slice(0, 10) };
}, sel).catch(e => 'klickziel: ' + e);

(async () => {
  const origin = new URL(BASE).origin;
  const browser = await chromium.launch({ channel: E.PW_CHANNEL || 'chrome', headless: true,
    args: [...(E.CHROME_LOG ? ['--enable-logging=stderr', '--v=0'] : []), ...MEDIEN_ARGS, '--unsafely-treat-insecure-origin-as-secure=' + origin,
           '--autoplay-policy=no-user-gesture-required'] });
  const U1 = E.SAGA_USER, U2 = E.SAGA_USER2, N = +(E.RUNDEN || 6), miss = [], ende = [];
  try {
    const a = await session(browser, U1, E.SAGA_PASS), b = await session(browser, U2, E.SAGA_PASS2);
    PAGES.A = a; PAGES.B = b;
    await chatKeys(a, U1); await chatKeys(b, U2);
    await a.goto(BASE + '/chats#u' + encodeURIComponent(U2)); await a.waitForSelector('#ct-chat:not([hidden])'); await a.waitForTimeout(1200);
    // Live-Kanal von B beim Aufbau kuenstlich verzoegern: so kommt der Anruf sicher in der Luecke zwischen dem Laden der
    // Seite und dem ersten hello an (Testrunde: Jonas laedt /chats, Lena ruft gleich danach an)
    await b.route('**/api/events*', async r => { await sleep(2500); r.continue().catch(() => {}); });
    const times = [], gap = [], durs = [];
    // Ablauf je Runde: B laedt /chats (jede zweite Runde unmittelbar vor dem Anruf - der Anruf kommt, bevor der Live-Kanal
    // steht), A ruft an, B muss klingeln; dann abwechselnd: B lehnt ab / A legt auf / B nimmt an und A legt auf
    for (let i = 0; i < N; i++) {
      const reload = i % 2 === 0;
      if (reload) {
        // nach der ersten Abfrage laufender Anrufe (calls.js fragt kurz nach dem Laden einmal), aber vor dem Live-Kanal
        const first = b.waitForResponse(r => /\/api\/calls\/active/.test(r.url()), { timeout: 15000 }).catch(() => null);
        await b.goto(BASE + '/chats'); await first; await b.waitForTimeout(200);
        gap.push(await b.evaluate(() => !window.HKLive.state().sse));
      }
      const t0 = Date.now();
      await a.click('#ct-call-v');
      const rang = await until(() => b.isVisible('.cl-ring'), 15000);
      const st = await a.evaluate(() => { const s = document.querySelector('.cl-win .cl-status') || document.querySelector('.cl-win'); return s ? s.textContent.slice(0, 80) : ''; });
      times.push(rang ? Date.now() - t0 : -1);
      if (!rang) {
        const m = { runde: i + 1, reload, anrufer: st, b: await diagB(b), a: await diagB(a) }; miss.push(m); await shot(b, 'klingeln-' + (i + 1) + '-fehlt');
        // 3384: haengt getUserMedia, einmal den Zustand der Browser-Prozesse sichern (HANG_DIR, sonst SHOTS)
        if (miss.length === 1 && [m.a, m.b].some(x => x && x.gum === 'HAENGT')) console.log('  Haenger-Abzug: ' + await haengerDump(E.HANG_DIR || SHOTS, 'klingeln'));
      }
      const how = i % 3;
      if (rang && how === 0) await b.click('.cl-ring .cl-red');
      else if (rang && how === 2) {
        await b.click('.cl-ring .cl-big');
        await until(() => b.evaluate(() => { const s = window.HKCalls && window.HKCalls.state(); return s && s.connected; }), 20000);
        // 2.5 (Nr. 075): Dauer laeuft im Sekundentakt aus Zeitstempeln, bei beiden gleich
        const dsec = p => p.evaluate(() => { const x = [...document.querySelectorAll('.cl-win .cl-info span')].map(e => e.textContent).find(t => /^\d+:\d\d$/.test(t));
          return x ? +x.split(':')[0] * 60 + +x.split(':')[1] : -1; });
        await sleep(1500); const d1 = [await dsec(a), await dsec(b)]; await sleep(3000); const d2 = [await dsec(a), await dsec(b)];
        durs.push({ d1, d2 });
        await a.click('.cl-ctl .cl-red').catch(() => {});
      } else if (!rang && await a.isVisible('.cl-win.cl-done .cl-ctl .cl-pill')) {
        // 3694: gescheiterter Anruf (z. B. Bremse des Servers) - das Fenster mit der Meldung bleibt ueber der ganzen Seite, bis die
        // Person es schliesst; ohne das traf der naechste Klick auf #ct-call-v das Fenster. Als Fehler zaehlt die Runde trotzdem (miss).
        await a.click('.cl-win.cl-done .cl-ctl .cl-pill', { timeout: 4000 }).catch(() => {});   // "Schliessen"
      } else await a.click('.cl-ctl .cl-red').catch(() => {});
      await until(() => a.evaluate(() => !window.HKCalls.state()), 10000);
      await until(async () => !(await b.isVisible('.cl-ring')) && await b.evaluate(() => !window.HKCalls.state()), 10000);
      // Bremse des Servers: hoechstens 3 Anrufe je Minute an dieselbe Person - Abstand so, dass sie nicht greift
      await sleep(Math.max(3000 + Math.floor(Math.random() * 5000), 21000 - (Date.now() - t0)));
    }
    console.log('  Klingeln nach ms: ' + JSON.stringify(times));
    ok('Anrufe kamen in der Luecke vor dem Live-Kanal an (Testaufbau)', gap.length && gap.every(Boolean), gap);
    ok('Anrufdauer laeuft im Sekundentakt (3 s -> +2..4 s) und ist bei beiden gleich (Nr. 075)', durs.length && durs.every(x =>
      x.d1[0] >= 0 && x.d2[0] - x.d1[0] >= 2 && x.d2[0] - x.d1[0] <= 4 && Math.abs(x.d2[0] - x.d2[1]) <= 1), durs);
    ok(`Jeder 1:1-Anruf klingelt beim Gegenueber (${N - miss.length}/${N}, auch direkt nach dem Laden der Seite)`, !miss.length, miss);
    // Seite geladen, waehrend es schon klingelt: sofort sichtbar
    await a.click('#ct-call-a'); await until(() => b.isVisible('.cl-ring'), 15000);
    await b.goto(BASE + '/'); const t1 = Date.now();
    const now1 = await until(() => b.isVisible('.cl-ring'), 4000), ms1 = Date.now() - t1;
    console.log('  Klingeln nach Neuladen: ' + ms1 + ' ms');
    ok('Neu geladene Seite zeigt den klingelnden Anruf sofort (< 4 s)', now1, now1 ? ms1 : { ms: ms1, b: await diagB(b) });
    await a.click('.cl-ctl .cl-red').catch(e => console.log('  Auflegen: ' + e));
    if (E.DEBUG) console.log('  A nach Auflegen: ' + JSON.stringify(await a.evaluate(() => window.HKCalls.state())));
    ok('Nach dem Auflegen klingelt nichts mehr', await until(async () => !(await b.isVisible('.cl-ring')), 8000));
    // Bughunt W04: B laedt neu, waehrend es klingelt, A legt gleich danach auf (Live-Kanal von B steht noch nicht) -
    // vorher klingelte es ~45 s weiter
    await until(() => a.evaluate(() => !window.HKCalls.state()), 10000); await sleep(21000);   // Bremse: 3 Anrufe/min
    await a.click('#ct-call-a'); await until(() => b.isVisible('.cl-ring'), 15000);
    await b.goto(BASE + '/chats'); await until(() => b.isVisible('.cl-ring'), 6000);
    await a.click('.cl-ctl .cl-red').catch(e => console.log('  Auflegen: ' + e));
    const t2 = Date.now();
    ok('W04: Neu geladen + aufgelegt -> Klingeln endet bald (< 10 s)', await until(async () => !(await b.isVisible('.cl-ring')), 10000), Date.now() - t2);
  } catch (e) {
    // am Ende ausgeben (browser_v3.py zeigt nur die letzten 4000 Zeichen)
    if (PAGES.A) { ende.push('  Klickziel #ct-call-v bei A: ' + JSON.stringify(await klickziel(PAGES.A, '#ct-call-v'))); await shot(PAGES.A, 'ausnahme-A').catch(() => {}); }
    if (miss.length) console.log('  Zustand dabei: ' + JSON.stringify(miss));
    ok('Ablauf ohne Ausnahme', false, String(e && e.stack || e).slice(0, 600));
  }
  finally { await browser.close(); }
  // 3372: bei Rot die Anruf-Zeilen des Server-Logs (SAGA_SERVER_LOG setzt die Testumgebung)
  if (res.some(x => !x) && E.SAGA_SERVER_LOG && fs.existsSync(E.SAGA_SERVER_LOG)) {
    const ls = fs.readFileSync(E.SAGA_SERVER_LOG, 'utf8').split('\n').filter(l => /\/api\/calls(?!\/(config|caps))|call|Anruf/i.test(l) && !/static\//.test(l));
    console.log('  Server-Log (Anrufe, letzte 80):\n    ' + ls.slice(-80).join('\n    '));
  }
  if (res.some(x => !x)) for (const [nm, pg] of Object.entries(PAGES)) if (pg && pg.hkLog) console.log('  Seitenverlauf ' + nm + ' (letzte 60):\n    ' + pg.hkLog.slice(-60).join('\n    '));
  if (miss.length) ende.push('  Ohne Klingeln, Meldung beim Anrufer: ' + JSON.stringify(miss.map(m => ({ runde: m.runde, anrufer: m.anrufer }))));
  if (ende.length) console.log(ende.join('\n'));
  const n = res.filter(Boolean).length;
  console.log(`\nBROWSER-KLINGELN ${n}/${res.length} - ` + (n === res.length ? 'ALLES GRUEN' : 'FEHLER'));
  process.exit(n === res.length ? 0 : 1);
})();
