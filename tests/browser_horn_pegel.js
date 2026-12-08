// treiber: anrufe_horn_knoten.py
// Gjallarhorn 2.5 (Befund klein-web P6): Sprechring fuer ein Geraet ohne Bild. Drei Personen ueber den Knoten (calls.horn_from
// 3), C hat keine Kamera (getUserMedia mit Bild -> NotFoundError, Anruf nur mit Ton). Der Knoten reicht den Pegel der Quelle
// (ssrc-audio-level) an jeden Empfaenger weiter; der Browser liest ihn per getSynchronizationSources (H.lvSeen) und zeigt
// den Sprechring am Platz der Person, die spricht - auch ohne Bild (frueher nur der Sprecher-BILD-Platz des Knotens).
// 2125: zu dritt mit Sprechring; legt C auf, sind A und B zu zweit - Sprecher erkannt, aber kein Ring (nur ab 3 Personen).
// 2459: stumm = Ring sofort aus (eigene Kachel im selben Takt wie der Klick, bei den anderen ohne 600-ms-Nachlauf).
// PEGEL_MESH=1 (2459): dieselbe Gruppe DIREKT (Mesh; Server ohne "Alle Anrufe ueber Knoten", Gruppe unter der Mesh-Grenze):
// A und B zu zweit - B spricht, kein Ring; C kommt dazu - Ring erscheint (Wechsel 2 -> 3); B stumm - Ring an B sofort aus.
// 2472 (eigener Ring ueberall gleich): im Mesh zu dritt zeigt Bs EIGENE Kachel den Ring, Messtakt des eigenen Pegels
// (>= 4 Messungen in 2 s, Mesh und Knoten), stumm -> eigene Kachel sofort aus; zu zweit ueber den Knoten kein eigener Pegel.
// Laeuft aus tests/anrufe_horn_knoten.py (beide Durchgaenge, eigene Konten je Durchgang), geht aber auch allein:
//   SAGA_BASE=http://host:port SAGA_USERS=u1,u2,u3 SAGA_PASS=... [SHOTS=dir] [PEGEL_MESH=1] node tests/browser_horn_pegel.js
'use strict';
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright-core');
const fs = require('fs'), path = require('path'), os = require('os');
const E = process.env, BASE = E.SAGA_BASE;
const USERS = (E.SAGA_USERS || '').split(',').filter(Boolean);
if (!BASE || USERS.length < 3 || !E.SAGA_PASS) { console.error('SAGA_BASE, SAGA_USERS (3), SAGA_PASS setzen'); process.exit(2); }
const res = [];
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info).slice(0, 1500))); }
const HUES = [0, 120, 240], FREQ = [300, 540, 780], L = 'ABC';
async function until(fn, ms = 20000, step = 250) { const end = Date.now() + ms; let v; while (Date.now() < end) { v = await fn(); if (v) return v; await new Promise(r => setTimeout(r, step)); } return v; }

// Kamera/Mikrofon-Attrappe wie browser_horn_knoten.js; cam false: keine Kamera (NotFoundError wie ein Geraet ohne)
const FAKE = ([hue, freq, cam]) => {
  const md = navigator.mediaDevices;
  let ac = null, gain = null, aStream = null, vTrack = null;
  const video = () => {
    if (vTrack && vTrack.readyState === 'live') return vTrack.clone();
    const cv = document.createElement('canvas'); cv.width = 320; cv.height = 180;
    const g = cv.getContext('2d'); let f = 0;
    setInterval(() => { f++; g.fillStyle = `hsl(${hue} 85% 50%)`; g.fillRect(0, 0, 320, 180); g.fillStyle = '#fff'; g.fillRect((f * 7) % 160, 20, 16, 16); }, 1000 / 15);
    vTrack = cv.captureStream(15).getVideoTracks()[0];
    return vTrack;
  };
  const audio = () => {
    if (!ac) {
      ac = new AudioContext(); const o = ac.createOscillator(); o.frequency.value = freq; gain = ac.createGain(); gain.gain.value = 0.004;
      const d = ac.createMediaStreamDestination(); o.connect(gain).connect(d); o.start(); aStream = d.stream;
    }
    return aStream.getAudioTracks()[0].clone();
  };
  window.__hornGain = v => { if (gain) gain.gain.value = v; };
  md.getUserMedia = async c => {
    if (c && c.video && !cam) throw new DOMException('Requested device not found', 'NotFoundError');
    const s = new MediaStream(); if (c && c.audio) s.addTrack(audio()); if (c && c.video) s.addTrack(video()); return s;
  };
};

const RKF = u => path.join(os.tmpdir(), 'saga-browser-rk-' + BASE.replace(/\W+/g, '_') + '-' + u + '.txt');
async function chatKeys(q) {
  await q.goto(BASE + '/chats'); await q.waitForTimeout(2500);
  if (await q.$('.ct-setup-go')) {
    await q.click('.ct-setup-go'); await q.waitForSelector('#ct-rk');
    const rk = (await q.textContent('#ct-rk')).trim(); fs.writeFileSync(RKF(q.__user), rk, { mode: 0o600 });
    await q.click('.hk-actions .btn-primary'); await q.fill('.ct-rk-last', rk.slice(-4));
    await q.click('.ct-setup-done'); await q.waitForSelector('.ct-setup-done', { state: 'detached', timeout: 90000 });
  }
  await q.waitForTimeout(800);
}
const BROWSERS = [];
async function session(i) {
  const origin = new URL(BASE).origin;
  const br = await chromium.launch({ channel: E.PW_CHANNEL || 'chromium', headless: true,
    args: ['--use-fake-ui-for-media-stream', '--unsafely-treat-insecure-origin-as-secure=' + origin, '--ignore-certificate-errors',
           '--autoplay-policy=no-user-gesture-required', '--no-proxy-server', '--disable-features=WebRtcHideLocalIpsWithMdns'] });
  BROWSERS.push(br);
  const ctx = await br.newContext({ viewport: { width: 1100, height: 720 }, locale: 'de-DE', ignoreHTTPSErrors: true, colorScheme: 'dark' });
  await ctx.grantPermissions(['camera', 'microphone'], { origin: BASE });
  const p = await ctx.newPage();
  p.__user = USERS[i];
  p.on('pageerror', e => console.log('  [pageerror ' + USERS[i] + '] ' + e.message));
  await p.addInitScript(FAKE, [HUES[i], FREQ[i], i !== 2]);
  await p.goto(BASE + '/login');
  await p.fill('input[name=username], input#username, input[type=text]', USERS[i]);
  await p.fill('input[type=password]', E.SAGA_PASS);
  await Promise.all([p.waitForLoadState('networkidle').catch(() => {}), p.press('input[type=password]', 'Enter')]);
  await p.waitForTimeout(500);
  return p;
}
const horn = p => p.evaluate(() => window.HKCalls && window.HKCalls.horn());
const dev = p => p.evaluate(() => window.HKChat.state().device);
async function api(p, m, url, body) { return p.evaluate(([m, url, body]) => window.HK.api(m, url, body).then(r => ({ ok: true, r }), e => ({ ok: false, status: e.status, data: e.data, msg: e.message })), [m, url, body]); }
async function liveOk(ps) { for (const p of ps) await until(() => p.evaluate(() => !!(window.HKLive && window.HKLive.state().sse)), 15000, 200); }
// 2125: Sprechring sichtbar? Fensterklasse cl-spkring und Schatten der sprechenden Kachel (calls.css)
const ringLook = p => p.evaluate(() => {
  const w = document.querySelector('.cl-win'), t = document.querySelector('.cl-win .cl-tile.speaking:not(.cl-me)');
  return { ring: !!(w && w.classList.contains('cl-spkring')), tile: !!t, shadow: t ? getComputedStyle(t).boxShadow : 'none' };
});
const PFX = E.SHOT_PREFIX || '';
// 2458: eigene Kachel ("Du") - spricht?
const selfLook = p => p.evaluate(() => {
  const t = document.querySelector('.cl-win .cl-tile.cl-me');
  return t ? { tile: true, speaking: t.classList.contains('speaking'), shadow: getComputedStyle(t).boxShadow } : { tile: false };
});
const room = p => p.evaluate(() => window.HKCalls && window.HKCalls.room());
// 2459: Mikrofon ueber den Knopf der Anrufleiste; Rueckgabe: eigene Kachel direkt nach dem Klick (gleicher Takt) noch "spricht"?
const micClick = (p, off) => p.evaluate(off => {
  const b = document.querySelector('.cl-win [aria-label="' + (off ? 'Stummschalten' : 'Mikrofon einschalten') + '"]');
  if (!b) return { btn: false };
  b.click();
  const t = document.querySelector('.cl-win .cl-tile.cl-me');
  return { btn: true, selfSpeaking: !!(t && t.classList.contains('speaking')) };
}, off);
async function shot(p, name) { if (!E.SHOTS) return; fs.mkdirSync(E.SHOTS, { recursive: true }); await p.screenshot({ path: path.join(E.SHOTS, name + '.png') }); }

// --- 2459: Mesh (direkt) - zu zweit kein Ring, die dritte Person kommt -> Ring; stumm -> Ring sofort aus ----------------
async function meshRun(ps, devs) {
  for (const p of ps) await p.evaluate(() => window.__hornGain(0.004));
  await ps[0].click('#ct-call-v');
  const ra = await until(async () => { const r = await room(ps[0]); return r && r.topo && r; }, 20000);
  ok('Mesh: A startet die Gruppe direkt (topo mesh, ohne Knoten)', ra && ra.topo === 'mesh' && !ra.horn, ra && { topo: ra.topo, horn: ra.horn });
  if (!ra || ra.topo !== 'mesh') return;
  const joinAs = async i => {
    const rang = await ps[i].waitForSelector('.cl-ring', { timeout: 20000 }).then(() => true, () => false);
    if (rang) await ps[i].click('.cl-ring .cl-big');
    else await ps[i].evaluate(id => window.HKCalls.join(id, 'member', true), ra.id);
  };
  const conn = (r, d) => !!(r && r.links.some(l => l.device === d && l.connected));
  await joinAs(1);
  const two = await until(async () => { const a = await room(ps[0]), b = await room(ps[1]); return conn(a, devs[1]) && conn(b, devs[0]) && a.legs.length === 2 && [a, b]; }, 25000, 250);
  ok('Mesh: B beigetreten - A und B verbunden (2 Personen)', !!two, (await Promise.all([room(ps[0]), room(ps[1])])).map(r => r && { legs: r.legs.length, links: r.links.map(l => [devs.indexOf(l.device), l.connected]) }));
  // B spricht: A erkennt den Sprecher (Kachel "spricht"), aber zu zweit kein Ring
  await ps[1].evaluate(() => window.__hornGain(0.6));
  const sp2 = await until(async () => { const r = await ringLook(ps[0]); return r.tile && r; }, 12000, 250);
  const r2 = await ringLook(ps[0]);
  ok('2459: Mesh zu zweit - B spricht, A erkennt den Sprecher, aber kein Ring (keine Fensterklasse, kein Schatten)', !!sp2 && !r2.ring && r2.shadow === 'none', r2);
  await ps[0].waitForTimeout(300); await shot(ps[0], PFX + 'mesh-zu-zweit-b-spricht-bei-a');
  // 2472: zu zweit auch an der eigenen Kachel kein Ring (2125); gemessen wird nur mit eigener Kachel (nicht schwebend)
  const sb2 = await selfLook(ps[1]), rb2 = await room(ps[1]);
  ok('2472: Mesh zu zweit - B spricht, an Bs eigenem Bild kein Ring', !sb2.tile || sb2.shadow === 'none', { self: sb2, meshSelf: rb2 && rb2.meshSelf });
  // C kommt dazu (Wechsel 2 -> 3): Ring erscheint bei A; die Liste zaehlt (Verbindung zu C muss dafuer noch nicht stehen)
  const t0 = Date.now();
  let legAt = 0, ringAt = 0, cConnAtRing = null;
  await joinAs(2);
  const r3 = await until(async () => {
    const r = await room(ps[0]), lk = await ringLook(ps[0]);
    if (!legAt && r && r.legs.indexOf(devs[2]) >= 0) legAt = Date.now();
    if (!ringAt && lk.ring) { ringAt = Date.now(); cConnAtRing = conn(r, devs[2]); }
    return lk.ring && lk.tile && lk.shadow !== 'none' && lk;
  }, 25000, 100);
  ok(`2459: Mesh - C kommt dazu (2 -> 3): Ring bei A erscheint (B spricht; Liste nach ${legAt ? legAt - t0 : '?'} ms, Ring nach ${ringAt ? ringAt - t0 : '?'} ms, Verbindung zu C da: ${cConnAtRing})`,
     !!r3, await ringLook(ps[0]));
  const c3 = await until(async () => { const r = await room(ps[0]); return conn(r, devs[2]) && r; }, 25000, 250);
  ok('Mesh: A mit C verbunden', !!c3, (await room(ps[0])).links.map(l => [devs.indexOf(l.device), l.connected]));
  const rc3 = await until(async () => { const r = await ringLook(ps[2]); return r.ring && r.tile && r.shadow !== 'none' && r; }, 12000, 250);
  ok('2459: Mesh zu dritt - auch bei C (ohne Kamera) Ring an B', !!rc3, await ringLook(ps[2]));
  await ps[0].waitForTimeout(300); await shot(ps[0], PFX + 'mesh-zu-dritt-b-spricht-bei-a');
  // --- 2472: eigener Ring im Mesh - B spricht, Bs eigene Kachel zeigt den Ring (wie ueber den Knoten und in den Apps) ---
  const sb3 = await until(async () => { const x = await selfLook(ps[1]); return x.tile && x.speaking && x.shadow !== 'none' && x; }, 8000, 150);
  ok('2472: Mesh zu dritt - B spricht: eigene Kachel bei B mit Ring', !!sb3, { self: await selfLook(ps[1]), meshSelf: (await room(ps[1])).meshSelf });
  await ps[1].waitForTimeout(300); await shot(ps[1], PFX + 'mesh-zu-dritt-b-spricht-eigene-kachel-bei-b');
  // Messtakt: eigener Pegel im Takt der Pegel-Schleife (330 ms) - ueber 2 s mindestens 4 Messungen, nie aelter als 800 ms
  {
    const m0 = (await room(ps[1])).meshSelf, ages = [];
    for (let k = 0; k < 8; k++) { await ps[1].waitForTimeout(250); const m = (await room(ps[1])).meshSelf; ages.push(m.age); }
    const m1 = (await room(ps[1])).meshSelf, n = m1.n - m0.n;
    ok(`2472: Messtakt Mesh - eigener Pegel ${n}x in ~2 s, Alter hoechstens ${Math.max(...ages)} ms`, m0.tile && n >= 4 && Math.max(...ages) <= 800, { m0, m1, ages });
  }
  // A sieht an der eigenen Kachel keinen Ring (A ist leise)
  const sa3 = await selfLook(ps[0]);
  ok('2472: Mesh zu dritt - A leise: eigene Kachel bei A ohne Ring', sa3.tile && !sa3.speaking && sa3.shadow === 'none', sa3);
  // B schaltet stumm: Kachel bei A sofort ohne "spricht" (kein Nachlauf), der Ring bleibt erlaubt (3 Personen)
  const mc = await micClick(ps[1], true), tm = Date.now();
  const off = await until(async () => { const r = await ringLook(ps[0]); return !r.tile && r; }, 4000, 40);
  const msOff = Date.now() - tm;
  ok(`2459: Mesh - B stumm: bei A sofort ohne Ring (${msOff} ms nach dem Klick), Fensterklasse bleibt`, mc.btn && !!off && off.ring && msOff < 1500, { mc, ms: msOff, look: await ringLook(ps[0]) });
  ok('2472: Mesh - B stumm: eigene Kachel bei B im selben Takt wie der Klick ohne Ring', mc.btn && !mc.selfSpeaking && !(await selfLook(ps[1])).speaking, { mc, self: await selfLook(ps[1]) });
  await micClick(ps[1], false);
  await ps[1].evaluate(() => window.__hornGain(0.004));
  for (const p of ps) await p.click('.cl-ctl .cl-red').catch(() => {});
  await ps[0].waitForTimeout(1000);
}

(async () => {
  let rc = 1;
  try {
    const ps = [];
    for (let i = 0; i < 3; i++) ps.push(await session(i));
    for (const p of ps) await chatKeys(p);
    const devs = [];
    for (const p of ps) devs.push(await dev(p));
    ok('3 Personen mit eigenen Chat-Geraeten', devs.every(Boolean) && new Set(devs).size === 3, devs);
    const mk = await api(ps[0], 'POST', '/api/chats', { kind: 'free', members: USERS.slice(1), device: devs[0] });
    ok('freie Gruppe mit 3 Mitgliedern', mk.ok, mk);
    const gid = mk.r.chat.id;
    for (const p of ps) await p.goto(BASE + '/chats#c' + gid);
    await ps[0].waitForSelector('#ct-chat:not([hidden])'); await liveOk(ps);
    for (let i = 0; i < 3; i++) await api(ps[i], 'PUT', '/api/calls/caps', { device: devs[i], caps: await ps[i].evaluate(() => window.HKCalls.caps()) });
    await until(async () => ps[0].evaluate(() => { const v = document.getElementById('ct-call-v'); return v && !v.hidden; }), 10000);
    hornRun: {                                         // 2459: PEGEL_MESH=1 - nur der Mesh-Durchgang
    if (E.PEGEL_MESH === '1') { await meshRun(ps, devs); break hornRun; }

    // --- Anruf: A startet, B und C (ohne Kamera) treten bei ------------------------------------------------------------
    await ps[0].click('#ct-call-v');
    const ha = await until(async () => { const h = await horn(ps[0]); return h && h.up && h; }, 20000);
    ok('A: Gruppe 3 ueber den Knoten (calls.horn_from 3)', ha && ha.node, ha || await horn(ps[0]));
    for (let i = 1; i < 3; i++) {
      const rang = await ps[i].waitForSelector('.cl-ring', { timeout: 20000 }).then(() => true, () => false);
      if (rang) await ps[i].click('.cl-ring .cl-big');
      else await ps[i].evaluate(id => window.HKCalls.join(id, 'member', true), ha.id);
      const h = await until(async () => { const x = await horn(ps[i]); return x && x.up && x; }, 25000);
      ok(`${L[i]}: beigetreten${i === 2 ? ' (ohne Kamera, nur Ton)' : ''}`, !!h, h || await horn(ps[i]));
    }
    const all = await until(async () => {
      const hs = await Promise.all(ps.map(horn));
      return hs.every(h => h && h.up && h.known.length === 2 && h.tiles.length === 2) && hs;
    }, 20000);
    ok('alle 3: verbunden, je 2 Kacheln', all, (await Promise.all(ps.map(horn))).map(h => h && { up: h.up, known: h.known.length, tiles: h.tiles.length }));
    const cTile = await until(async () => { const h = await horn(ps[0]); const t = h.tiles.find(x => x.dev === devs[2]); return t && !t.video && t; }, 10000);
    ok('C hat bei A eine Kachel ohne Bild', !!cTile, (await horn(ps[0])).tiles);

    // --- Sprechen: erst C (ohne Bild), dann A -------------------------------------------------------------------------
    for (const s of [2, 0]) {
      for (let i = 0; i < 3; i++) await ps[i].evaluate(v => window.__hornGain(v), i === s ? 0.6 : 0.004);
      const t0 = Date.now();
      const got = await until(async () => {
        const hs = await Promise.all(ps.map(horn));
        return hs.every((h, i) => i === s || (h.lvSeen && h.speaking.length === 1 && h.speaking[0] === devs[s]
          && h.tiles.some(t => t.dev === devs[s] && t.speaking))) && hs;
      }, 12000, 300);
      const hs = await Promise.all(ps.map(horn));
      ok(`${L[s]} spricht${s === 2 ? ' (ohne Bild)' : ''}: Sprechring nur an ${L[s]} bei den anderen, Pegel vom Knoten (lvSeen; ${Date.now() - t0} ms)`, !!got,
         hs.map((h, i) => i === s ? '-' : { lvSeen: h.lvSeen, spk: h.spk && h.spk.slice(0, 6), speaking: h.speaking.map(x => devs.indexOf(x)),
           levels: Object.fromEntries(Object.entries(h.levels).map(([d, v]) => [devs.indexOf(d), Math.round(v * 1000) / 1000])) }));
      if (s === 2) { await ps[0].waitForTimeout(400); await shot(ps[0], 'sprechring-ohne-bild-a'); await shot(ps[1], 'sprechring-ohne-bild-b'); }
      // 2125: zu dritt ist der Ring sichtbar (Fensterklasse cl-spkring, Rand/Schatten der sprechenden Kachel)
      const rg = await until(async () => { const r = await ringLook(ps[(s + 1) % 3]); return r.ring && r.shadow !== 'none' && r; }, 5000, 250);
      ok(`2125: zu dritt Sprechring sichtbar bei ${L[(s + 1) % 3]} (${L[s]} spricht)`, !!rg, await ringLook(ps[(s + 1) % 3]));
      if (s === 0) { await ps[1].waitForTimeout(400); await shot(ps[1], PFX + 'zu-dritt-a-spricht-bei-b'); }
    }
    // --- 2458: eigene Kachel (ab 3 Personen eine normale Kachel) - "spricht" aus dem eigenen Pegel; nach einem
    // Knotenwechsel waehrend A spricht darf sie nicht dauerhaft "spricht" bleiben (frueher: Pegel nur beim Wechsel gemessen)
    for (let i = 0; i < 3; i++) await ps[i].evaluate(v => window.__hornGain(v), i === 0 ? 0.6 : 0.004);
    const selfOn = await until(async () => { const x = await selfLook(ps[0]); return x.speaking && x; }, 6000, 250);
    ok('2458: A spricht - eigene Kachel bei A zeigt "spricht"', !!selfOn, await selfLook(ps[0]));
    {                                                  // 2472: Messtakt ueber den Knoten (330 ms) - wie im Mesh
      const n0 = (await horn(ps[0])).selfN; await ps[0].waitForTimeout(2000); const n1 = (await horn(ps[0])).selfN;
      ok(`2472: Messtakt Knoten - eigener Pegel ${n1 - n0}x in 2 s (eigene Kachel)`, n1 - n0 >= 4, { n0, n1 });
    }
    const nSw = (await horn(ps[0])).switches.length;
    await ps[0].evaluate(() => window.HKCalls.hornSwitch('draining'));
    const swd = await until(async () => { const h = await horn(ps[0]); return h.switches.length > nSw && !h.switching && h.up && h; }, 30000, 300);
    ok('2458: Knotenwechsel bei A waehrend A spricht (make-before-break)', !!swd, (await horn(ps[0])).switches);
    await ps[0].waitForTimeout(16000);                  // alte Verbindung ist zu (hoechstens 15 s)
    await ps[0].evaluate(() => window.__hornGain(0.004));
    const selfOff = await until(async () => { const x = await selfLook(ps[0]); return x.tile && !x.speaking && x; }, 6000, 250);
    ok('2458: A wieder leise - eigene Kachel zeigt nach dem Wechsel nicht mehr "spricht"', !!selfOff, await selfLook(ps[0]));
    await ps[0].waitForTimeout(300); await shot(ps[0], PFX + '2458-nach-wechsel-a-leise-bei-a');
    // --- 2459: A spricht und schaltet stumm - eigene Kachel im selben Takt aus, bei B ohne Nachlauf ----------------------
    await ps[0].evaluate(() => window.__hornGain(0.6));
    const both = await until(async () => { const x = await selfLook(ps[0]), h = await horn(ps[1]); return x.speaking && h.tiles.some(t => t.dev === devs[0] && t.speaking) && x; }, 8000, 200);
    ok('2459: A spricht - eigene Kachel und Kachel bei B "spricht"', !!both, { self: await selfLook(ps[0]), b: (await horn(ps[1])).speaking.map(x => devs.indexOf(x)) });
    const mc = await micClick(ps[0], true), tm = Date.now();
    ok('2459: A stumm - eigene Kachel sofort ohne "spricht" (gleicher Takt wie der Klick, kein 600-ms-Nachlauf)', mc.btn && !mc.selfSpeaking, mc);
    let stAt = 0;
    const bOff = await until(async () => {
      const h = await horn(ps[1]); if (!stAt && h.st[devs[0]] && h.st[devs[0]].mic === false) stAt = Date.now();
      return !h.tiles.some(t => t.dev === devs[0] && t.speaking) && h.speaking.indexOf(devs[0]) < 0 && h;
    }, 4000, 40);
    const msOff = Date.now() - tm;
    ok(`2459: A stumm - bei B ist A sofort ohne Ring (${msOff} ms nach dem Klick, Zustand bei B nach ${stAt ? stAt - tm : '?'} ms)`, !!bOff && msOff < 1500,
       { ms: msOff, st: stAt ? stAt - tm : null });
    await micClick(ps[0], false);
    await ps[0].evaluate(() => window.__hornGain(0.004));
    // Ruhe: niemand laut -> kein Sprechring
    for (const p of ps) await p.evaluate(() => window.__hornGain(0.004));
    const quiet = await until(async () => { const hs = await Promise.all(ps.map(horn)); return hs.every(h => h.speaking.length === 0) && hs; }, 8000, 300);
    ok('alle leise: kein Sprechring', !!quiet, (await Promise.all(ps.map(horn))).map(h => h.speaking.map(x => devs.indexOf(x))));
    // --- 2125: C legt auf -> A und B zu zweit ueber den Knoten: kein Sprechring mehr, Sprecher-Erkennung bleibt ---------
    await ps[2].click('.cl-ctl .cl-red').catch(() => {});
    const two = await until(async () => { const hs = await Promise.all([horn(ps[0]), horn(ps[1])]); return hs.every(h => h && h.up && h.tiles.length === 1) && hs; }, 20000, 300);
    ok('2125: C weg - A und B zu zweit (je 1 Kachel)', !!two, (await Promise.all([horn(ps[0]), horn(ps[1])])).map(h => h && { up: h.up, tiles: h.tiles.length }));
    await ps[0].evaluate(() => window.__hornGain(0.6));
    const sp2 = await until(async () => { const h = await horn(ps[1]); return h && h.speaking.indexOf(devs[0]) >= 0 && h.tiles.some(t => t.dev === devs[0] && t.speaking) && h; }, 12000, 300);
    const r2 = await ringLook(ps[1]);
    ok('2125: zu zweit - A spricht, B erkennt den Sprecher (speaking), aber kein Ring (keine Fensterklasse, kein Schatten)',
       !!sp2 && !r2.ring && r2.shadow === 'none' && r2.tile, { speaking: !!sp2, look: r2 });
    await ps[1].waitForTimeout(400); await shot(ps[1], PFX + 'zu-zweit-a-spricht-bei-b');
    {                                                  // 2459/2472: zu zweit keine eigene Kachel -> kein eigener Pegel je Takt
      const h0 = await horn(ps[0]); await ps[0].waitForTimeout(2000); const h1 = await horn(ps[0]);
      ok(`2472: zu zweit ueber den Knoten - ohne eigene Kachel kein eigener Pegel (${h1.selfN - h0.selfN} Messungen in 2 s)`, !h1.self && h1.selfN - h0.selfN <= 1, { n0: h0.selfN, n1: h1.selfN, self: h1.self });
    }
    await ps[0].evaluate(() => window.__hornGain(0.004));
    for (const p of ps) await p.click('.cl-ctl .cl-red').catch(() => {});
    await ps[0].waitForTimeout(1000);
    }
    rc = res.every(Boolean) ? 0 : 1;
  } catch (e) {
    console.log('FAIL Ausnahme: ' + (e && e.stack || e));
    rc = 1;
  } finally {
    for (const b of BROWSERS) await b.close().catch(() => {});
  }
  console.log(`\nBROWSER-HORN-PEGEL ${res.filter(Boolean).length}/${res.length}` + (rc === 0 ? ' - ALLES GRUEN' : ' - FEHLER'));
  process.exit(rc);
})();
