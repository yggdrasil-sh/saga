// Bugs-DB 3771 (docs/MEMORY.md 16): Gedaechtnis als Raum - Seite /gedaechtnis mit eigenem WebGL. Prueft: Menuepunkt nur mit
// Bindung (zweites Konto: keiner, Seite zeigt den Hinweis), Seite laedt, die Zeichenflaeche zeichnet (Pixel aus WebGL gelesen),
// Umschalter "Nach Projekt / Nach Aehnlichkeit" wirkt und bleibt nach dem Neuladen (je Konto gespeichert), Klick waehlt einen
// Stern (Seitenleiste mit Details, "Seite oeffnen"), Klick auf den Kern, Esc setzt zurueck, Legende filtert, Schnappschuesse
// erst auf Knopfdruck, sensible nur mit Schalter (nicht gemerkt), Suche hebt nur hervor (kein Live-Ereignis), Live-Puls bei
// echtem recall (Treffer steigen zum Kern, Zaehler +1, sinken naeher zurueck), Schleife schlaeft ohne Bewegung,
// prefers-reduced-motion (kein Drehen, kein Aufsteigen, ruhiger Ring), Handy-Breite (Legende aus, Seitenleiste als Blatt
// <= 42 %, Tab-Leiste erreichbar, Zwei-Finger-Zoom), grobe Bildrate mit 1 000 Sternen. Ohne Seitenfehler.
// Wenig Platz (3888, 3900, 3906; allein mit G3_NUR=platz): Fenster 1180/1280/1440 mit Seitenleiste und Chat, 1100 ohne Chat,
// Hoehen 700-800 mit Faerbung "Projekt" (hohe Legende), niedrige Ansichten (200 % Zoom, Handy quer), Handy - Knoepfe per
// elementFromPoint, Beschriftungen gemessen (im Bild, ohne Ueberdeckung), Name am Auswahlring.
// Kleine Reste (4275; allein mit G3_NUR=reste): 16 Projekte, langer Projektname, Tastatur in der Werkzeugleiste, kleinste Ansichten.
// Firefox: BR=firefox, nur mit G3_NUR=platz oder reste (ohne isMobile, das kann Playwright nur in Chromium; ohne GPU-Treiber mit
// WebGL-Attrappe: Layout und Beschriftungen echt, Sterne unsichtbar).
// Testdaten: tests/gedaechtnis_3d_rig.py (erfunden), Fake-Embeddings: tests/fakeai.py (startet diese Reihe selbst).
//   SAGA_BASE=... SAGA_USER=... SAGA_PASS=... SAGA_USER2=... SAGA_PASS2=... [SHOTS=/ordner] [G3_N=1000] node tests/browser_gedaechtnis_3d.js
'use strict';
const PW = require(process.env.PLAYWRIGHT || 'playwright-core');
const { execFileSync, spawn } = require('child_process');
const E = process.env, FF = E.BR === 'firefox', BASE = E.SAGA_BASE || E.BASE_URL, NROWS = +(E.G3_N || 1000), FPORT = +(E.G3_FAKE_PORT || 8908);
if (!BASE || !E.SAGA_USER || !E.SAGA_PASS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS setzen'); process.exit(2); }
if (FF && !['platz', 'reste'].includes(E.G3_NUR)) { console.error('BR=firefox nur mit G3_NUR=platz oder G3_NUR=reste'); process.exit(2); }
const res = []; function ok(n, c, i) { res.push(!!c); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c || i === undefined ? '' : ' -> ' + JSON.stringify(i).slice(0, 700))); }
const info = []; const INFO = (s) => { info.push(s); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function until(fn, ms) { const t0 = Date.now(); let v; while (Date.now() - t0 < (ms || 5000)) { v = await fn(); if (v) return v; await sleep(80); } return v; }
function rig(...a) {
  const out = execFileSync('python', ['tests/gedaechtnis_3d_rig.py', ...a], { encoding: 'utf8', env: Object.assign({}, process.env, { PYTHONPATH: 'tests/pgshim:.' }) });
  const last = out.trim().split('\n').pop();
  try { return JSON.parse(last); } catch (e) { return last; }
}
async function session(br, user, pass, opts) {
  const o = Object.assign({ viewport: { width: 1440, height: 900 }, locale: 'de-DE' }, opts || {}); if (FF) delete o.isMobile;
  const ctx = await br.newContext(o);
  await ctx.addInitScript(() => { window.__live = []; document.addEventListener('hk-live', (e) => { window.__live.push(e.detail && e.detail.type); }); });
  if (FF) await ctx.addInitScript(() => {                  // Firefox ohne GPU-Treiber hat kein WebGL: Attrappe, damit Layout und Beschriftungen laufen
    const alt = HTMLCanvasElement.prototype.getContext;
    HTMLCanvasElement.prototype.getContext = function (art, o) {
      const g = alt.call(this, art, o); if (g || !/webgl/.test(art)) return g;
      window.__glAttrappe = true;
      const eigen = { getShaderParameter: () => true, getProgramParameter: () => 1, getActiveUniform: () => ({ name: 'u' }), getParameter: () => null, getExtension: () => null };
      return new Proxy({}, { get: (_z, k) => eigen[k] || (/^[A-Z]/.test(String(k)) ? 1 : () => ({})) });
    };
  });
  const p = await ctx.newPage(); p.errs = [];
  p.on('pageerror', (e) => p.errs.push(e.message));
  p.on('console', (m) => { if (m.type() === 'error' && !/favicon|401|Failed to load resource/.test(m.text())) p.errs.push('console: ' + m.text()); });
  await p.goto(BASE + '/login');
  await p.fill('input[name=username]', user); await p.fill('input[type=password]', pass);
  await Promise.all([p.waitForLoadState('networkidle').catch(() => {}), p.press('input[type=password]', 'Enter')]);
  await p.waitForTimeout(800);
  return p;
}
async function shot(p, n) { if (E.SHOTS) await p.screenshot({ path: E.SHOTS + '/raum-' + n + (FF ? '-firefox' : '') + '.png' }); }
const st = (p) => p.evaluate(() => window.HKMem3D && window.HKMem3D.state ? window.HKMem3D.state() : null);
const node = (p, id) => p.evaluate((id) => window.HKMem3D.node(id), id);
async function openRaum(p) {
  await p.goto(BASE + '/gedaechtnis?t=' + Date.now());
  await until(async () => { const s = await st(p); return s && s.loaded && s.n > 0; }, 20000);
  await until(() => p.evaluate(() => (window.__live || []).indexOf('live.hello') >= 0), 10000);
}
async function still(p) {                                  // Drehen aus, warten bis die Schleife schlaeft
  const s = await st(p);
  if (s.spin) await p.click('#m3-spin');
  return until(async () => !(await st(p)).running, 15000);
}
async function recall(tok, text) {
  const r = await fetch(BASE + '/api/v1/memory/recall', { method: 'POST', headers: { Authorization: 'Bearer ' + tok, 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
  return r.json();
}
// sichtbarer Stern mit vielen Abrufen, moeglichst mittig (fuer Klick)
const target = (p) => p.evaluate(() => {
  const H = window.HKMem3D, s = H.state(), cv = document.getElementById('m3-cv').getBoundingClientRect();
  let best = null;
  for (const id of H.ids()) {
    const n = H.node(id); if (!n || !n.show || n.x == null) continue;
    if (n.x < cv.left + 340 || n.x > cv.right - 380 || n.y < cv.top + 140 || n.y > cv.bottom - 120) continue;
    const c = document.elementFromPoint(n.x, n.y); if (!c || c.id !== 'm3-cv') continue;
    if (H.pickAt(n.x, n.y) !== id) continue;
    if (!best || n.abr > best.abr) best = n;
  }
  return best && s ? best : null;
});

// --- wenig Platz (3888, 3900, 3906) --------------------------------------------------------------------------------------
// Knoepfe: Mitte und beide Enden muessen den Knopf treffen. rollen: vorher in den sichtbaren Teil der Leiste schieben (Handy: wischen)
const knoepfe = (p, sel, rollen) => p.evaluate(([sel, rollen]) => {
  const out = { n: 0, zu: [] };
  document.querySelectorAll(sel).forEach((e) => {
    if (!e.offsetWidth || getComputedStyle(e).visibility === 'hidden') return;
    out.n++;
    if (rollen) e.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    const r = e.getBoundingClientRect(), y = r.top + r.height / 2;
    const frei = [r.left + 4, r.left + r.width / 2, r.right - 4].every((x) => { const c = document.elementFromPoint(x, y); return c && (c === e || e.contains(c)); });
    if (!frei) out.zu.push(e.textContent);
  });
  return out;
}, [sel, !!rollen]);
// Beschriftungen in einem Bild: ausserhalb, uebereinander, auf Kopf/Legende/Detailfeld/Suche; dazu Name und Abstand am Auswahlring
const schrift = (p) => p.evaluate(() => {
  const H = window.HKMem3D, m = document.getElementById('m3').getBoundingClientRect(), out = { raus: [], lap: [], zu: [], sec: 0, kern: false, kernFehlt: false };
  const box = (e) => { const r = e.getBoundingClientRect(); return { t: e.textContent.slice(0, 40), c: e.className, l: r.left, r: r.right, o: r.top, u: r.bottom }; };
  const auf = (a, b) => Math.min(a.r, b.r) - Math.max(a.l, b.l) > 1 && Math.min(a.u, b.u) - Math.max(a.o, b.o) > 1;
  const L = [...document.querySelectorAll('#m3-labels .m3-lb')].filter((e) => e.offsetWidth && getComputedStyle(e).visibility !== 'hidden').map(box);
  const F = [...document.querySelectorAll('.m3-brand, #m3-tools, #m3-legend, #m3-side:not(.off), #m3-findbox, #m3-hint, .cd-btn')].filter((e) => e.offsetWidth && getComputedStyle(e).visibility !== 'hidden').map(box);
  L.forEach((a, i) => {
    if (a.l < m.left - 0.6 || a.r > m.right + 0.6 || a.o < m.top - 0.6 || a.u > m.bottom + 0.6) out.raus.push(a.t);
    L.slice(i + 1).forEach((b) => { if (auf(a, b)) out.lap.push([a.t, b.t]); });
    F.forEach((b) => { if (auf(a, b)) out.zu.push([a.t, b.c]); });
    if (/ sec/.test(a.c)) out.sec++;
    if (/ core/.test(a.c)) out.kern = true;
  });
  const id = H.state().sel, n = id && id !== 'core' ? H.node(id) : null, k = H.core();
  if (k && !out.kern) {                                    // Platz ueber oder unter dem Kern frei (nur der gewaehlte Stern geht vor)? Dann muss er beschriftet sein
    const wahl = n && L.find((a) => !/ (sec|ring|core)/.test(a.c) && a.t === n.t.slice(0, 40));
    out.kernFehlt = [-34, 4].some((d) => { const b = { l: k.x - 40, r: k.x + 40, o: k.y + d, u: k.y + d + 30 };
      return b.l > m.left && b.r < m.right && b.o > m.top && b.u < m.bottom && !F.some((f) => auf(b, f)) && !(wahl && auf(b, wahl)); });
  }
  if (n) {
    const weg = (a) => Math.hypot(Math.max(a.l - n.x, 0, n.x - a.r), Math.max(a.o - n.y, 0, n.y - a.u));
    const st = L.filter((a) => !/ (sec|ring|core)/.test(a.c)).map((a) => ({ t: a.t, d: Math.round(weg(a)) })).sort((a, b) => a.d - b.d);
    const c = document.elementFromPoint(n.x, n.y);          // frei: der Stern selbst liegt nicht unter einem Bedienfeld
    out.wahl = { id, frei: !!c && c.id === 'm3-cv', soll: n.t.slice(0, 40), nah: st[0] || null, fremd: st.filter((x) => x.t !== n.t.slice(0, 40) && x.d < 24) };
  }
  return out;
});
// einmal ringsum: je Blickwinkel messen
async function rundum(p, name, wahl, bilder) {
  const soll = (await st(p)).sel;
  await p.evaluate(() => document.getElementById('m3-cv').focus());
  const S = { raus: [], lap: [], zu: [], sec: 0, kern: 0, n: 0, wahl: [], fremd: [] };       // kern: Bilder mit Platz, aber ohne Ich-Kern
  for (let i = 0; i < (bilder || 13); i++) {
    for (let k = 0; k < (bilder ? 10 : 4); k++) await p.keyboard.press('ArrowLeft');
    await until(async () => !(await st(p)).running, 6000);
    const x = await schrift(p); S.n++; S.sec += x.sec; S.kern += x.kernFehlt ? 1 : 0;
    ['raus', 'lap', 'zu'].forEach((k) => x[k].forEach((v) => S[k].push(v)));
    if (wahl && (!soll || !x.wahl || x.wahl.id !== soll)) S.wahl.push(['Auswahl verloren', soll, x.wahl]);      // sonst waere die Pruefung leer und gruen
    else if (wahl) { if (!x.wahl.frei || !x.wahl.nah || x.wahl.nah.t !== x.wahl.soll || x.wahl.nah.d > 90) S.wahl.push(x.wahl); x.wahl.fremd.forEach((v) => S.fremd.push(v)); }
  }
  ok(name + ': keine Beschriftung ragt aus dem Bild (3888)', !S.raus.length, S.raus);
  ok(name + ': Beschriftungen ueberdecken sich nicht (3906)', !S.lap.length, S.lap);
  ok(name + ': Beschriftungen nicht auf Kopf, Legende, Detailfeld, Suche (3906)', !S.zu.length, S.zu);
  ok(name + ': Ich-Kern immer beschriftet, wo Platz ist (3906)', !S.kern, [S.kern, S.n]);
  if (wahl) ok(name + ': am Auswahlring steht der Name des gewaehlten Sterns, kein fremder (3906)', !S.wahl.length && !S.fremd.length, [S.wahl, S.fremd]);
  else ok(name + ': im Schnitt mindestens 4 Projekte bzw. Wolken beschriftet', S.sec >= 4 * S.n, [S.sec, S.n]);
}
// ein Stern ohne Abrufe (gehoert nicht zu den vier immer beschrifteten) direkt neben dem meistgenutzten: dessen Name stand sonst am Ring
const leise = (p) => p.evaluate(() => {
  const H = window.HKMem3D, N = H.ids().map(H.node).filter((n) => n.show), top = N.reduce((a, b) => (b.abr > a.abr ? b : a));
  const d = (n) => Math.hypot(n.pos[0] - top.pos[0], n.pos[1] - top.pos[1], n.pos[2] - top.pos[2]);
  const n = N.filter((x) => x.abr === 0).reduce((a, b) => (d(b) < d(a) ? b : a));
  H.select(n.id); return n.id;
});
const felder = (p) => p.evaluate(() => {                   // Bedienfelder, die sich ueberdecken; Hoehe des Detailfelds und der Werkzeuge
  const F = [...document.querySelectorAll('.m3-brand, #m3-tools, #m3-legend, #m3-side:not(.off), #m3-findbox, #m3-hint, .cd-btn')].filter((e) => e.offsetWidth && getComputedStyle(e).visibility !== 'hidden').map((e) => [e.id || e.className, e.getBoundingClientRect()]);
  const paar = [];
  F.forEach(([a, x], i) => F.slice(i + 1).forEach(([b, y]) => { if (Math.min(x.right, y.right) - Math.max(x.left, y.left) > 1 && Math.min(x.bottom, y.bottom) - Math.max(x.top, y.top) > 1) paar.push([a, b]); }));
  const g = (i) => Math.round(document.getElementById(i).getBoundingClientRect().height);
  return { paar, blatt: g('m3-side'), werkzeuge: g('m3-tools'), ansicht: g('m3') };
});
async function niedrig(p, w, hh, chatAuf) {
  const name = `Niedrig ${w}x${hh}`;
  if (chatAuf) { await chatAuf(false); await p.setViewportSize({ width: w, height: hh }); await sleep(400); }
  await leise(p); await sleep(300); await until(async () => !(await st(p)).running, 8000);
  await shot(p, `platz-${w}x${hh}`);
  const f = await felder(p);
  ok(name + ': Werkzeuge einzeilig, Detailfeld nutzbar hoch, kein Feld auf einem anderen', f.werkzeuge < 80 && f.blatt >= 100 && !f.paar.length, f);
  const k = await knoepfe(p, '#m3-tools button, #m3-side button, #m3-side .m3-open, #m3-q, #m3-go', true);
  ok(name + ': alle Knoepfe nach Rollen erreichbar', k.n >= 12 && !k.zu.length, k);
  const o = await p.evaluate(() => getComputedStyle(document.querySelector('#m3-side .m3-open')).position);
  ok(name + ': "Seite öffnen" klebt nur, wo Platz ist', (o === 'sticky') === (f.ansicht > 540), [o, f.ansicht]);
  await p.evaluate(() => { document.getElementById('m3-side').scrollTop = 0; });
  await rundum(p, name, true, 5);
  const marke = await p.evaluate(() => { const H = window.HKMem3D, zu = [];     // vierzig Sterne: keine Marke (Art, Projekt) unter dem Kreuz
    H.ids().slice(0, 40).forEach((id) => { H.select(id); const x = document.querySelector('#m3-side .m3-x').getBoundingClientRect();
      document.querySelectorAll('#m3-side > .m3-chip').forEach((c) => { const r = c.getBoundingClientRect(); if (r.right > x.left && r.left < x.right && r.top < x.bottom && r.bottom > x.top) zu.push(c.textContent); }); });
    return { n: document.querySelectorAll('#m3-side > .m3-chip').length, zu }; });
  ok(name + ': keine Marke unter dem Schließen-Kreuz', marke.n >= 1 && !marke.zu.length, marke);
}
// Reste neben dem klebenden Knopf: Ecken und Streifen bis zum Blattrand duerfen beim Rollen keine kraeftige Farbe zeigen (Gefuehlsbalken)
async function reste(p) {
  let schlimm = 0;
  const max = await p.evaluate(() => { const s = document.getElementById('m3-side'); return s.scrollHeight - s.clientHeight; });
  for (let y = 0; y <= max; y += 6) {
    const r = await p.evaluate((y) => { const s = document.getElementById('m3-side'); s.scrollTop = y; const o = s.querySelector('.m3-open').getBoundingClientRect(), q = s.getBoundingClientRect();
      return { x: o.left, y: o.top, width: o.width, height: q.bottom - o.top - 2, knopf: o.height }; }, y);
    const png = (await p.screenshot({ clip: { x: r.x, y: r.y, width: r.width, height: r.height } })).toString('base64');
    schlimm = Math.max(schlimm, await p.evaluate(async ([png, w, kh]) => {
      const bm = await createImageBitmap(new Blob([Uint8Array.from(atob(png), (c) => c.charCodeAt(0))])), c = document.createElement('canvas'), f = bm.width / w;
      c.width = bm.width; c.height = bm.height; const g = c.getContext('2d'); g.drawImage(bm, 0, 0);
      const bunt = (x, y, b, h) => { const d = g.getImageData(Math.round(x * f), Math.round(y * f), Math.max(1, Math.round(b * f)), Math.max(1, Math.round(h * f))).data; let m = 0;
        for (let i = 0; i < d.length; i += 4) m = Math.max(m, Math.max(d[i], d[i + 1], d[i + 2]) - Math.min(d[i], d[i + 1], d[i + 2])); return m; };
      return Math.max(bunt(0, 0, 1.5, 1.5), bunt(w - 1.5, 0, 1.5, 1.5), bunt(0, kh - 1.5, 1.5, 1.5), bunt(w - 1.5, kh - 1.5, 1.5, 1.5), bunt(0, kh + 1, w, bm.height / f - kh - 2));
    }, [png, r.width, r.knopf]));
  }
  return { max, schlimm };
}
async function platz(br) {
  const p = await session(br, E.SAGA_USER, E.SAGA_PASS, { viewport: { width: 1100, height: 800 } });
  await openRaum(p); await still(p);
  const chatAuf = async (an) => {
    if (an === await p.evaluate(() => document.body.classList.contains('cd-open'))) return;
    await p.evaluate((an) => document.querySelector(an ? '.cd-btn' : '.cd-close').click(), an); await sleep(700);
  };
  if ((await st(p)).layout !== 'projekt') { await p.click('#m3-lay [data-l=projekt]'); await sleep(600); }
  for (const [w, chat] of [[900, false], [1100, false], [1180, true], [1280, true], [1440, true]]) {
    const name = `Fenster ${w}${chat ? ' mit Chat' : ''}`;
    await p.setViewportSize({ width: w, height: 800 }); await sleep(300);
    await chatAuf(chat);
    await p.evaluate(() => window.HKMem3D.select(null));
    await until(async () => !(await st(p)).running, 8000);
    const leg = await knoepfe(p, '#m3-legend button', true);
    ok(name + ': ohne Auswahl ist die Legende (Filter) da und bedienbar (3900)', leg.n >= 5 && !leg.zu.length, leg);
    await leise(p); await sleep(300);
    await until(async () => !(await st(p)).running, 8000);
    const g = await p.evaluate(() => { const m = document.getElementById('m3').getBoundingClientRect(), sd = document.querySelector('.pages-side').getBoundingClientRect();
      const cs = getComputedStyle(document.getElementById('m3'));
      return { w: Math.round(m.width), innen: parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight), eng: getComputedStyle(document.getElementById('m3-sub')).display === 'none', side: sd.width > 200 && sd.left >= 0, chat: document.body.classList.contains('cd-open') }; });
    ok(name + ': Aufbau wie im Ticket (Seitenleiste offen, Stern gewaehlt)', g.side && g.chat === chat && (await st(p)).side, g);
    ok(name + `: kompaktes Layout genau bis 760 px Ansicht (${g.w}), kein geerbter Innenabstand (3900)`, g.innen === 0 && g.eng === (g.w <= 760), g);
    const t = await knoepfe(p, '#m3-tools button');
    ok(name + ` (Ansicht ${g.w}): alle Werkzeugknoepfe erreichbar, ohne zu rollen (3900)`, t.n >= 7 && !t.zu.length, t);
    const l2 = await knoepfe(p, '#m3-legend button, #m3-go, #m3-q, #m3-side .m3-x, .cd-btn', true);
    ok(name + ': Detailfeld verdeckt nichts Bedienbares (3900)', l2.n >= 3 && !l2.zu.length, l2);
    if (!chat) {                                           // mit KI rueckt der Chat-Knopf weiter nach links
      const ki = (an) => p.evaluate((an) => document.body.classList.toggle('cd-with-ai', an), an), war = await p.evaluate(() => document.body.classList.contains('cd-with-ai'));
      await ki(true); const mk = await knoepfe(p, '#m3-go, #m3-q, .cd-btn'); await ki(war);
      ok(name + ': Suche und Chat-Knopf auch neben dem KI-Knopf frei (3900)', mk.n === 3 && !mk.zu.length, mk);
    }
    const h1 = await p.evaluate(() => { const h = document.getElementById('m3-title'), r = document.createRange(); r.selectNodeContents(h);
      return { text: r.getBoundingClientRect().right, box: h.closest('.m3-brand').getBoundingClientRect().right }; });
    ok(name + ': Titel nicht abgeschnitten (3900)', h1.text <= h1.box, h1);
    await shot(p, 'platz-' + w);
    await rundum(p, name, true);
  }
  // hohe Legende (Faerbung Projekt, acht Eintraege) bei wenig Hoehe: der gewaehlte Stern behaelt seinen Namen
  await p.click('#m3-col [data-c=proj]');
  for (const [w, hh, chat] of [[1100, 700, false], [1180, 700, false], [1280, 720, false], [1280, 800, false], [1440, 700, true], [1440, 800, true], [1536, 730, true]]) {
    const name = `Fenster ${w}x${hh}${chat ? ' mit Chat' : ''}, Färbung Projekt`;
    await p.setViewportSize({ width: w, height: hh }); await sleep(300); await chatAuf(chat);
    const eintr = await p.evaluate(() => [...document.querySelectorAll('#m3-legend button')].filter((b) => b.offsetWidth).length);
    ok(name + ': Legende mit mindestens acht Eintraegen', eintr >= 8, eintr);
    for (const wer of ['leise', 'top']) {
      if (wer === 'leise') await leise(p);
      else await p.evaluate(() => { const H = window.HKMem3D; H.select(H.ids().map(H.node).filter((n) => n.show).reduce((a, b) => (b.abr > a.abr ? b : a)).id); });
      await sleep(300); await until(async () => !(await st(p)).running, 8000);
      if (wer === 'leise') await shot(p, `platz-${w}x${hh}-projekt`);
      await rundum(p, `${name}, ${wer === 'top' ? 'meistgenutzter' : 'leiser'} Stern`, true, 5);
    }
  }
  await p.click('#m3-col [data-c=art]');
  // niedrige Ansichten (200 % Zoom): Werkzeuge einzeilig, Detailfeld nutzbar, alles nach Rollen erreichbar
  for (const [w, hh] of [[960, 540], [800, 450], [800, 400], [720, 450], [640, 400], [400, 300]]) await niedrig(p, w, hh, chatAuf);
  await p.setViewportSize({ width: 1440, height: 800 }); await chatAuf(true);
  await p.evaluate(() => window.HKMem3D.select(null)); await until(async () => !(await st(p)).running, 8000);
  await rundum(p, 'Ohne Auswahl');
  await shot(p, 'platz-ohne-auswahl');
  await p.click('#m3-lay [data-l=aehnlich]'); await until(async () => (await st(p)).layout === 'aehnlich', 3000); await sleep(500);
  await until(async () => !(await st(p)).running, 12000);
  await rundum(p, 'Nach Ähnlichkeit');
  await shot(p, 'platz-aehnlich');
  await p.click('#m3-lay [data-l=projekt]'); await leise(p); await sleep(500);
  const stil = await p.evaluate(() => { const f = (s) => { const c = getComputedStyle(document.querySelector('#m3-labels ' + s)); return { o: +c.opacity, bg: c.backgroundColor }; }; return { sec: f('.sec'), ring: f('.ring') }; });
  ok('Kontrast: Projektnamen 0,8, Ringe voll, beide dunkel hinterlegt (3906)', stil.sec.o >= 0.8 && stil.ring.o === 1
    && stil.sec.bg === 'rgba(5, 8, 13, 0.5)' && stil.ring.bg === 'rgba(5, 8, 13, 0.5)', stil);
  // Kosten: beim Drehen mit offenem Detailfeld liest die Schleife keine Layout-Masse je Bild
  await p.evaluate(() => document.getElementById('m3-spin').click()); await sleep(2500);
  const mass = await p.evaluate(async () => {
    let n = 0; const alt = [];
    [[HTMLElement.prototype, ['offsetWidth', 'offsetHeight', 'offsetLeft', 'offsetTop']], [Element.prototype, ['clientWidth', 'clientHeight', 'scrollWidth']]].forEach(([o, ks]) => ks.forEach((k) => {
      const d = Object.getOwnPropertyDescriptor(o, k); alt.push([o, k, d]); Object.defineProperty(o, k, Object.assign({}, d, { get() { n++; return d.get.call(this); } })); }));
    const g = Element.prototype.getBoundingClientRect; Element.prototype.getBoundingClientRect = function () { n++; return g.call(this); };
    const f0 = window.HKMem3D.state().frames; await new Promise((r) => setTimeout(r, 2500));
    const f = window.HKMem3D.state().frames - f0;
    alt.forEach(([o, k, d]) => Object.defineProperty(o, k, d)); Element.prototype.getBoundingClientRect = g;
    return { bilder: f, messungen: n };
  });
  ok('Drehen mit Detailfeld: keine Layout-Messung je Bild', mass.bilder > 5 && mass.messungen < mass.bilder / 2, mass);
  ok('wenig Platz: keine Seitenfehler', !p.errs.length, p.errs);
  await p.context().close();

  const h = await session(br, E.SAGA_USER, E.SAGA_PASS, { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
  await openRaum(h); await still(h);
  await rundum(h, 'Handy');
  await shot(h, 'platz-handy');
  await leise(h); await sleep(300);
  await until(async () => !(await st(h)).running, 8000);
  const maske = () => h.evaluate(() => { const c = getComputedStyle(document.getElementById('m3-tools')); return c.maskImage || c.webkitMaskImage || 'none'; });
  await h.evaluate(() => { document.getElementById('m3-tools').scrollLeft = 0; }); await sleep(200);
  const m0 = await maske();
  const op = await knoepfe(h, '#m3-side .m3-open, #m3-side .m3-x, #m3-go');
  ok('Handy: "Seite öffnen", Schliessen und Suchen erreichbar, ohne zu rollen (3900)', op.n === 3 && !op.zu.length, op);
  await shot(h, 'platz-handy-auswahl');
  const rs = await reste(h);
  ok('Handy: neben und unter dem klebenden "Seite öffnen" schaut kein Inhalt hervor', rs.max > 60 && rs.schlimm < 50, rs);
  await h.evaluate(() => { document.getElementById('m3-side').scrollTop = 9999; }); await sleep(200);
  const rest = await h.evaluate(() => { const l = [...document.querySelectorAll('#m3-side .m3-lk, #m3-side .m3-chip')].pop().getBoundingClientRect(), o = document.querySelector('#m3-side .m3-open').getBoundingClientRect();
    return { unten: Math.round(l.bottom), knopf: Math.round(o.top) }; });
  ok('Handy: ganz gerollt liegt "Seite öffnen" nicht auf dem Inhalt (3900)', rest.unten <= rest.knopf + 1, rest);
  await shot(h, 'platz-handy-auswahl-unten');
  await h.evaluate(() => window.HKMem3D.select('core')); await sleep(300);
  await until(async () => !(await st(h)).running, 8000);
  const ok1 = await knoepfe(h, '#m3-side .m3-open');
  ok('Handy: Ich-Kern, "Seite öffnen" erreichbar (3900)', ok1.n === 1 && !ok1.zu.length, ok1);
  await shot(h, 'platz-handy-kern');
  await leise(h); await sleep(300);
  await until(async () => !(await st(h)).running, 8000);
  const ht = await knoepfe(h, '#m3-tools button', true);
  ok('Handy: alle Werkzeugknoepfe durch Wischen erreichbar (3900)', ht.n >= 7 && !ht.zu.length, ht);
  await h.evaluate(() => { document.getElementById('m3-tools').scrollLeft = 9999; }); await sleep(200);
  ok('Handy: Verlauf am Rand zeigt weitere Werkzeuge an, am Ende der Leiste nicht mehr (3900)', m0 !== 'none' && (await maske()) === 'none', [m0, await maske()]);
  await rundum(h, 'Handy mit Auswahl', true);
  ok('Handy, wenig Platz: keine Seitenfehler', !h.errs.length, h.errs);
  await h.context().close();
  for (const [w, hh] of [[667, 375], [844, 390], [320, 568]]) {
    const q = await session(br, E.SAGA_USER, E.SAGA_PASS, { viewport: { width: w, height: hh }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
    await openRaum(q); await still(q); await niedrig(q, w, hh);
    ok(`Handy ${w}x${hh}: keine Seitenfehler`, !q.errs.length, q.errs);
    await q.context().close();
  }
}

// --- kleine Reste (4275) ---------------------------------------------------------------------------------------------------
const P16 = ['Sternwarte', 'Drachenpost', 'Nebelgarten', 'Kristallbahn', 'Mondbäckerei', 'Wolkenwerft', 'Leuchtturm-Archiv', 'Uhrenhof', 'Funkenmühle',
  'Silberhafen', 'Moosbibliothek', 'Kometenbahnhof', 'Glaswald', 'Windkontor', 'Tintenfabrik', 'Laternenamt'];
// Seite mit anderen Projekten: nur die Antwort an den Browser wird umgeschrieben, die Testdaten bleiben
async function mitProjekten(br, opts, projekte) {
  const p = await session(br, E.SAGA_USER, E.SAGA_PASS, opts);
  if (projekte) await p.route('**/api/memory/space*', async (r) => {
    if (r.request().method() !== 'GET') return r.continue();
    const a = await r.fetch(), d = await a.json(), k = d.felder.indexOf('projekt');
    d.projekte = projekte; d.nodes.forEach((n, i) => { n[k] = i % projekte.length; });
    return r.fulfill({ response: a, json: d });
  });
  await openRaum(p); await still(p);
  if (await p.evaluate(() => window.__glAttrappe)) p.attrappe = true;
  if ((await st(p)).layout !== 'projekt') { await p.evaluate(() => document.querySelector('#m3-lay [data-l=projekt]').click()); await sleep(600); }
  return p;
}
const ruhe = async (p) => { await sleep(250); await until(async () => !(await st(p)).running, 8000); };
// sichtbaren Stern waehlen: breit = mit dem breitesten Namen, sonst mit dem schmalsten
const nachBreite = (p, breit) => p.evaluate((breit) => {
  const H = window.HKMem3D, g = document.createElement('canvas').getContext('2d'); g.font = '12px ' + getComputedStyle(document.getElementById('m3')).fontFamily;
  const N = H.ids().map(H.node).filter((n) => n.show).map((n) => [g.measureText(n.t).width, n.id]).sort((a, b) => a[0] - b[0]);
  H.select(N[breit ? N.length - 1 : 0][1]);
}, breit);
// Name des gewaehlten Sterns: Abstand zum Stern, sichtbare und volle Breite
const wahlName = (p) => p.evaluate(() => {
  const H = window.HKMem3D, n = H.node(H.state().sel), e = [...document.querySelectorAll('#m3-labels .m3-lb')].find((x) => x.className === 'm3-lb' && x.offsetWidth && x.textContent === n.t);
  if (!e) return null;
  const r = e.getBoundingClientRect();
  return { t: n.t, d: Math.round(Math.hypot(Math.max(r.left - n.x, 0, n.x - r.right), Math.max(r.top - n.y, 0, n.y - r.bottom))), breit: Math.round(r.width), mitte: Math.round((r.left + r.right) / 2 - n.x), voll: e.scrollWidth, punkte: getComputedStyle(e).textOverflow };
});
// Waehlt Sterne nacheinander und liest in jedem Bild maxWidth des Namens: gesetzt nur, wenn der Name wirklich schmaler werden muss.
// ruhig: nur der Stand nach zwei Bildern (fuer "weniger Bewegung", dort springt die Kamera sofort ans Ziel); sonst das ganze Gleiten
const ohneKuerzen = (p, anzahl, ruhig) => p.evaluate(async ([anzahl, ruhig]) => {
  const H = window.HKMem3D, bild = () => new Promise((r) => requestAnimationFrame(r)), out = { sterne: 0, bilder: 0, gesetzt: 0, unnoetig: [] };
  const N = H.ids().map(H.node).filter((n) => n.show), schritt = Math.max(1, Math.floor(N.length / anzahl));
  for (let i = 0; i < N.length && out.sterne < anzahl; i += schritt) {
    H.select(N[i].id); out.sterne++;
    const e = [...document.querySelectorAll('#m3-labels .m3-lb')].find((x) => x.className === 'm3-lb' && x.textContent === N[i].t), t0 = performance.now();
    if (ruhig) { await bild(); await bild(); }
    do {
      await bild(); out.bilder++;
      const m = e.style.maxWidth; if (!m) continue;
      out.gesetzt++;
      e.style.maxWidth = ''; const voll = e.offsetWidth; e.style.maxWidth = m;
      if (parseFloat(m) > voll - 0.5) out.unnoetig.push([N[i].t, m, voll]);
    } while (!ruhig && H.state().running && performance.now() - t0 < 2500);
  }
  return out;
}, [anzahl, ruhig]);
async function resteGanz(br) {
  const r = await mitProjekten(br, { viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
  const a = await ohneKuerzen(r, 150, true); INFO('1440x900, Ruhelage: ' + JSON.stringify(a).slice(0, 200));
  ok('Fenster 1440x900: wo Platz ist, wird kein Name gekuerzt (150 Sterne, 4275)', a.sterne === 150 && a.gesetzt === 0, a);
  await r.context().close();
  const p = await mitProjekten(br, { viewport: { width: 1440, height: 900 } });
  for (const [w, hh] of [[1440, 900], [1280, 720], [400, 300]]) {
    await p.setViewportSize({ width: w, height: hh }); await sleep(300);
    const b = await ohneKuerzen(p, 6, false); INFO(`${w}x${hh}, Gleiten: ` + JSON.stringify(b).slice(0, 200));
    ok(`Fenster ${w}x${hh}: in keinem Bild des Gleitens unnoetig gekuerzt (4275)`, b.sterne === 6 && b.bilder > 30 && !b.unnoetig.length, b);
  }
  ok('Namen ganz: keine Seitenfehler', !r.errs.length && !p.errs.length, [r.errs, p.errs]);
  await p.context().close();
}
async function resteName(br) {
  const p = await mitProjekten(br, { viewport: { width: 1031, height: 600 } }, P16);
  if (p.attrappe) INFO('kein WebGL in diesem Browser: Attrappe, Sterne unsichtbar');
  await p.click('#m3-col [data-c=proj]');
  for (const [w, hh] of [[1031, 600], [1031, 800], [1045, 700], [1100, 600], [1280, 720]]) {
    await p.setViewportSize({ width: w, height: hh });
    for (const breit of [true, false]) {
      await nachBreite(p, breit); await ruhe(p);
      const x = await wahlName(p), a = (await st(p)).W, name = `16 Projekte, Fenster ${w}x${hh} (Ansicht ${a}), ${breit ? 'langer' : 'kurzer'} Name`;
      INFO(name + ': ' + JSON.stringify(x));
      ok(name + ': steht am gewaehlten Stern (4275)', x && x.d <= 48, x);
      ok(name + ': ' + (breit ? 'unter 220 px nur, wenn die Luecke schmaler ist, mit "…"' : 'ungekuerzt') + ' (4275)', x && x.breit >= (breit && a < 800 ? 150 : Math.min(x.voll, 220) - 1) && x.punkte === 'ellipsis', x);
      if (breit) await shot(p, `reste-name-${w}x${hh}`);
      const S = [];                                         // drei Blickwinkel (nicht rundum(): der Kern zieht bei manchen Sternen dicht an der Kamera vorbei)
      await p.evaluate(() => document.getElementById('m3-cv').focus());
      for (let i = 0; i < 3; i++) {
        for (let k = 0; k < 10; k++) await p.keyboard.press('ArrowLeft');
        await until(async () => !(await st(p)).running, 6000);
        const y = await schrift(p), z = await wahlName(p);
        if (y.raus.length || y.lap.length || y.zu.length || y.wahl.fremd.length || !z || z.d > 48) S.push([y, z]);
      }
      ok(name + ': beim Drehen im Bild, ohne Ueberdeckung, kein fremder Name am Ring (4275)', !S.length, S);
    }
  }
  await p.setViewportSize({ width: 1031, height: 600 }); await nachBreite(p, true); await ruhe(p);
  const y = await wahlName(p), wer = (await st(p)).sel;      // nur das Fenster wird breiter, keine neue Auswahl: dieselbe Beschriftung
  await p.setViewportSize({ width: 1440, height: 800 }); await ruhe(p);
  const z = await wahlName(p);
  ok('16 Projekte: Fenster verbreitern ohne neue Auswahl bringt die volle Breite zurueck (hoechstens 220 px), mittig ueber dem Stern (4275)', y && y.breit < 200 && z && (await st(p)).sel === wer
    && z.breit >= Math.min(z.voll, 220) - 1 && Math.abs(z.mitte) <= 2, [y, z]);
  await p.click('#m3-col [data-c=art]');
  ok('16 Projekte: keine Seitenfehler', !p.errs.length, p.errs);
  await p.context().close();
}
// Werkzeugleiste nur mit Tab und Umschalt+Tab: jeder Knopf ganz im Bild und nicht unter dem Verlauf am Rand (sein Text, 10 px Innenabstand)
async function resteTasten(br) {
  for (const [w, hh, handy] of [[800, 400], [960, 540], [640, 400], [400, 300], [390, 844, true]]) {
    const p = await mitProjekten(br, { viewport: { width: w, height: hh }, hasTouch: !!handy, isMobile: !!handy }), schlecht = [];
    let n = 0;
    for (const taste of ['Tab', 'Shift+Tab']) {
      await p.evaluate((vor) => { const b = [...document.querySelectorAll('#m3-tools button')].filter((e) => e.offsetWidth); b[vor ? 0 : b.length - 1].focus(); }, taste === 'Tab');
      for (let i = 0; i < 12; i++) {
        await sleep(100);
        const x = await p.evaluate(() => { const t = document.getElementById('m3-tools'), a = document.activeElement; if (!t.contains(a)) return null; if (a === t) return 'leiste';      // Firefox: die rollbare Leiste ist selbst ein Tab-Halt
          const r = a.getBoundingClientRect(), q = t.getBoundingClientRect(), c = getComputedStyle(t), m = c.maskImage || c.webkitMaskImage || 'none';
          return { b: a.textContent, links: Math.round(r.left - q.left), rechts: Math.round(q.right - r.right), breit: Math.round(r.width), platz: Math.round(q.width), verlauf: m !== 'none' }; });
        if (!x) break;
        if (x === 'leiste') { await p.keyboard.press(taste); continue; }
        n++;
        if (x.links < 0 || x.rechts < 0 || (x.verlauf && x.rechts < 44 - 10)) schlecht.push([taste, x]);
        if (taste === 'Tab' && x.b === 'Drehen') await shot(p, `reste-tab-${w}x${hh}`);
        await p.keyboard.press(taste);
      }
    }
    ok(`Tastatur ${w}x${hh}: jeder Werkzeugknopf nach Tab ganz sichtbar (4275)`, n >= 14 && !schlecht.length, [n, schlecht]);
    ok(`Tastatur ${w}x${hh}: keine Seitenfehler`, !p.errs.length, p.errs);
    if (w === 800) {                                       // Maus: ein Klick auf einen halb sichtbaren Knopf rollt ihn nicht unter dem Zeiger weg
      const r = await p.evaluate(() => { const t = document.getElementById('m3-tools'); document.activeElement.blur(); t.scrollLeft = 0;
        const q = t.getBoundingClientRect(), b = [...t.querySelectorAll('button')].find((e) => e.offsetWidth && e.getBoundingClientRect().right > q.right), k = b.getBoundingClientRect(); return { b: b.textContent, x: k.left + 8, y: k.top + k.height / 2 }; });
      await sleep(100); await p.mouse.click(r.x, r.y); await sleep(200);
      const s = await p.evaluate(() => [document.getElementById('m3-tools').scrollLeft, window.HKMem3D.state().mode]);
      ok('Maus: Klick auf den halb sichtbaren Knopf wirkt, Leiste bleibt stehen (4275)', r.b === 'Gefühl' && s[0] === 0 && s[1] === 'gef', [r, s]);
      await p.evaluate(() => document.querySelector('#m3-col [data-c=art]').click());
    }
    await p.context().close();
  }
}
// kleinste Ansichten (Fenster 320 breit, starker Zoom): Suchfeld brauchbar breit, auch der laengste Name steht am Stern
async function resteKlein(br) {
  const p = await mitProjekten(br, { viewport: { width: 320, height: 360 }, hasTouch: true, isMobile: true });
  for (const [w, hh] of [[320, 360], [320, 410], [360, 360], [440, 400], [320, 480]]) {
    await p.setViewportSize({ width: w, height: hh }); await sleep(300);
    await niedrig(p, w, hh);
    await nachBreite(p, true); await ruhe(p);
    const x = await wahlName(p), f = await p.evaluate(() => { const g = (i) => Math.round(document.getElementById(i).getBoundingClientRect().width), s = window.HKMem3D.state(); return { ansicht: [s.W, s.H], feld: g('m3-q'), knopf: g('m3-go') }; });
    INFO(`Klein ${w}x${hh}: ${JSON.stringify([f, x])}`);
    ok(`Klein ${w}x${hh}: Suchfeld neben offenem Detailfeld mindestens 150 px breit (4275)`, f.feld >= 150 && f.knopf >= 80, f);
    ok(`Klein ${w}x${hh}: der laengste Name steht am Stern (4275)`, x && x.d <= 48 && x.breit >= 72, x);
    await shot(p, `reste-klein-${w}x${hh}`);
  }
  ok('Klein: keine Seitenfehler', !p.errs.length, p.errs);
  await p.context().close();
}
// ein Wort ohne Leerzeichen als Projekt, Titel, Text und Schlagwort bleibt in Marke und Detailfeld; normale Marken bleiben einzeilig
async function resteLang(br) {
  const lang = 'Donaudampfschifffahrtsgesellschaftskapitänsmützenabzeichenverleihungsurkunde2026';
  for (const [w, hh, handy] of [[1440, 900], [390, 844, true], [320, 360, true]]) {
    const p = await mitProjekten(br, { viewport: { width: w, height: hh }, hasTouch: !!handy, isMobile: !!handy }, [lang, 'Sternwarte']);
    const mess = () => p.evaluate(() => { const s = document.getElementById('m3-side'), q = s.getBoundingClientRect(), rand = q.right - parseFloat(getComputedStyle(s).paddingRight), r = document.createRange();
      return { zuBreit: s.scrollWidth - s.clientWidth, marken: [...s.querySelectorAll('.m3-chip')].map((c) => { const k = c.getBoundingClientRect(); r.selectNodeContents(c); const t = r.getBoundingClientRect();
        return { t: c.textContent.slice(0, 12), raus: Math.round(Math.max(k.right - rand, t.right - k.right, t.bottom - k.bottom)), hoch: Math.round(k.height) }; }),
        dt: Math.max(...[...s.querySelectorAll('dt')].map((e) => { r.selectNodeContents(e); return Math.round(r.getBoundingClientRect().height); })) }; });
    const waehle = (i) => p.evaluate((i) => { const H = window.HKMem3D, s = H.ids().filter((id) => { if (!H.node(id).show) return false; H.select(id); return document.querySelectorAll('#m3-side > .m3-chip')[1].textContent.length > 40 === (i === 0); }); H.select(s[0]); }, i);
    await waehle(0); await ruhe(p); await shot(p, `reste-lang-${w}`);
    const a = await mess(), langeMarke = a.marken.find((m) => m.t === lang.slice(0, 12));
    ok(`Langer Projektname ${w}x${hh}: bricht in der Marke um, nichts laeuft aus dem Detailfeld (4275)`, langeMarke && langeMarke.hoch > 30 && a.zuBreit <= 0 && a.marken.every((m) => m.raus <= 1), a);
    await p.evaluate((lang) => { const s = document.getElementById('m3-side'); ['h2', 'p', 'div .m3-chip'].forEach((q) => { const e = s.querySelector(q); if (e) e.textContent = lang; }); }, lang);
    const b = await mess();
    ok(`Langes Wort ${w}x${hh}: auch Titel, Text und Schlagwort bleiben im Detailfeld (4275)`, b.zuBreit <= 0 && b.marken.every((m) => m.raus <= 1), b);
    await waehle(1); await ruhe(p);
    const c = await mess();
    ok(`Normale Namen ${w}x${hh}: Marken und Bezeichnungen weiter einzeilig (4275)`, c.marken.length >= 2 && c.marken.every((m) => m.hoch <= 26) && c.dt <= 22, c);
    // Woerter, die ins Feld passen, brechen nicht (vierzig Sterne; am breiten Feld auch ein 26 Buchstaben langes Titelwort)
    const bruch = await p.evaluate((breit) => { const H = window.HKMem3D, s = document.getElementById('m3-side'), kaputt = [], r = document.createRange(), g = document.createElement('canvas').getContext('2d');
      const pruefe = (wo) => { const tw = document.createTreeWalker(s, NodeFilter.SHOW_TEXT); let k; while ((k = tw.nextNode())) { const e = k.parentNode, c = getComputedStyle(e); if (e.closest('.m3-lk, .m3-x')) continue;
        const platz = e.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight) - (e.closest('.m3-chip') ? 14 : 0); g.font = `${c.fontWeight} ${c.fontSize} ${c.fontFamily}`;
        for (const m of k.data.matchAll(/[^\s-]+/g)) { if (!e.closest('.m3-meta') && g.measureText(m[0]).width > platz - 1) continue; r.setStart(k, m.index); r.setEnd(k, m.index + m[0].length); if (new Set([...r.getClientRects()].map((q) => Math.round(q.top))).size > 1) kaputt.push([wo, m[0]]); } } };
      H.ids().filter((id) => H.node(id).show).slice(0, 40).forEach((id) => { H.select(id); pruefe(id); });
      if (breit) { s.querySelector('h2').textContent = 'Neue Geschwindigkeitsbegrenzung im Turm'; pruefe('Titelwort'); }
      s.querySelectorAll(':scope > .m3-chip').forEach((e) => e.remove());      // ohne Art und Projekt steht der Titel ganz oben: nicht unter dem Kreuz
      const h = s.querySelector('h2'); h.textContent = 'Stille Laterne am alten Kai hinter dem Wasserfall'; r.selectNodeContents(h); const x = s.querySelector('.m3-x').getBoundingClientRect();
      return { kaputt, kreuz: [...r.getClientRects()].some((q) => q.right > x.left && q.top < x.bottom && q.bottom > x.top) }; }, w > 760);
    ok(`Normale Namen ${w}x${hh}: kein passendes Wort bricht, Titel ohne Marken nicht unter dem Kreuz (4275)`, !bruch.kaputt.length && !bruch.kreuz, bruch);
    ok(`Langer Projektname ${w}x${hh}: keine Seitenfehler`, !p.errs.length, p.errs);
    await p.context().close();
  }
}
// gerolltes Detailfeld: andere Auswahl beginnt oben, dieselbe Auswahl neu gezeichnet bleibt stehen
async function resteRollen(br) {
  for (const [w, hh, handy] of [[1440, 700], [390, 844, true]]) {
    const p = await mitProjekten(br, { viewport: { width: w, height: hh }, hasTouch: !!handy, isMobile: !!handy });
    const oben = () => p.evaluate(() => Math.round(document.getElementById('m3-side').scrollTop));
    const rollen = async () => { await sleep(150); await p.evaluate(() => { document.getElementById('m3-side').scrollTop = 150; }); await sleep(100); return oben(); };
    const name = `Detailfeld ${w}x${hh}`;
    await p.evaluate(() => { const H = window.HKMem3D, N = H.ids().map(H.node).filter((n) => n.show).sort((a, b) => b.abr - a.abr || a.id - b.id); H.select(N[0].id); });
    const v1 = await rollen(), s1 = (await st(p)).sel;
    await p.evaluate(() => document.querySelector('#m3-side .m3-lk').click()); await ruhe(p);
    ok(name + ': "Verknüpft mit" zeigt den naechsten Stern von oben (4275)', v1 > 60 && (await st(p)).sel !== s1 && await oben() === 0, [v1, await oben()]);
    const v2 = await rollen(); await p.evaluate(() => document.querySelector('#m3-col [data-c=gef]').click()); await sleep(200);
    ok(name + ': Faerbung umschalten laesst die Stelle stehen (4275)', v2 > 60 && await oben() === v2, [v2, await oben()]);
    const s2 = (await st(p)).sel; await p.evaluate(() => window.HKMem3D.reload()); await sleep(800);
    ok(name + ': Neuladen der Daten laesst Auswahl und Stelle stehen (4275)', (await st(p)).sel === s2 && await oben() === v2, [v2, await oben()]);
    await p.evaluate(() => document.querySelector('#m3-col [data-c=art]').click());
    await rollen(); await p.evaluate(() => window.HKMem3D.select('core')); await sleep(200);
    ok(name + ': Ich-Kern beginnt oben (4275)', await oben() === 0, await oben());
    await p.evaluate((id) => window.HKMem3D.select(id), s1); await rollen();
    await p.fill('#m3-q', 'Laterne im Turm'); await p.evaluate(() => document.getElementById('m3-go').click());
    await until(async () => (await st(p)).find, 6000); await sleep(200);
    ok(name + ': Suche beginnt oben (4275)', (await st(p)).find && await oben() === 0, await oben());
    ok(name + ': keine Seitenfehler', !p.errs.length, p.errs);
    await p.context().close();
  }
}
async function reste4275(br) {
  await resteName(br);
  await resteGanz(br);
  await resteTasten(br);
  await resteKlein(br);
  await resteLang(br);
  await resteRollen(br);
}

(async () => {
  const fake = spawn('python', ['tests/fakeai.py', String(FPORT)], { stdio: 'ignore' });
  const br = await PW[FF ? 'firefox' : 'chromium'].launch();
  let R = null;
  ablauf: try {
    await sleep(600);
    const t0 = Date.now();
    R = rig('setup', E.SAGA_USER, String(NROWS), String(FPORT));
    INFO(`Testdaten: ${NROWS} erfundene Erinnerungen in ${((Date.now() - t0) / 1000).toFixed(1)} s angelegt`);
    await sleep(5600);                                     // Einstellungen (Embeddings) sind im Server 5 s zwischengespeichert

    if (E.G3_NUR === 'platz') { await platz(br); break ablauf; }
    if (E.G3_NUR === 'reste') { await reste4275(br); break ablauf; }

    // --- zweites Konto ohne Gedaechtnis -------------------------------------------------------------------------------
    if (E.SAGA_USER2) {
      const b = await session(br, E.SAGA_USER2, E.SAGA_PASS2);
      await b.goto(BASE + '/dashboard'); await sleep(500);
      ok('Konto ohne Gedaechtnis: kein Menuepunkt (Seitenleiste)', !(await b.$('a[href="/gedaechtnis"]')));
      await b.goto(BASE + '/notes'); await sleep(800);
      ok('Konto ohne Gedaechtnis: kein Menuepunkt (Seiten)', !(await b.$('#pg-mem-btn')));
      await b.goto(BASE + '/gedaechtnis'); await sleep(1500);
      ok('Konto ohne Gedaechtnis: Seite zeigt Hinweis mit Einstellungen-Knopf', await b.evaluate(() => {
        const e = document.getElementById('m3-empty'); return !e.hidden && !!e.querySelector('button') && /Gedächtnis/.test(e.textContent);
      }));
      ok('Konto ohne Gedaechtnis: keine Seitenfehler', !b.errs.length, b.errs);
      await b.context().close();
    }

    // --- Desktop -----------------------------------------------------------------------------------------------------------
    const p = await session(br, E.SAGA_USER, E.SAGA_PASS);
    await p.goto(BASE + '/notes'); await p.waitForSelector('#pg-mem-btn', { timeout: 8000 }).catch(() => {});
    ok('Menuepunkt "Gedächtnis" in den Seiten', !!(await p.$('#pg-mem-btn')));
    // Befehlspalette der Seiten (am Handy der Tab "Suchen" -> /notes?qs=1) kennt "Gedächtnis"
    await p.keyboard.press('Control+k'); await sleep(400);
    await p.keyboard.type('>Gedächtnis'); await sleep(300);
    const qsCmds = await p.$$eval('#pg-qs-list .picker-item', l => l.map(x => x.textContent));
    ok('Befehlspalette der Seiten: Befehl "Gedächtnis"', qsCmds.some(t => /Gedächtnis/.test(t)), qsCmds);
    await p.keyboard.press('Escape'); await sleep(200);
    await p.goto(BASE + '/dashboard'); await sleep(500);
    ok('Menuepunkt in der Seitenleiste (Heute)', !!(await p.$('#sh-mem-btn')));
    await Promise.all([p.waitForURL(/\/gedaechtnis/), p.click('#sh-mem-btn')]);
    await until(async () => { const s = await st(p); return s && s.loaded; }, 20000);
    await until(() => p.evaluate(() => (window.__live || []).indexOf('live.hello') >= 0), 10000);
    let s = await st(p);
    ok('Seite geladen: WebGL an, Sterne geladen (Schnappschuesse/sensible nicht gezeigt)', s && s.n >= NROWS - 12 && s.shown < s.n && s.links > 1000, s);
    ok('Menuepunkt als aktuelle Seite markiert', await p.evaluate(() => document.getElementById('sh-mem-btn').getAttribute('aria-current') === 'page'));
    const px = await p.evaluate(() => window.HKMem3D.pixels());
    ok('Zeichenflaeche zeichnet (leuchtende Pixel, gruener Kern/Faeden)', px.lit > 2000 && px.green > 50, px);
    INFO(`WebGL: ${await p.evaluate(() => window.HKMem3D.renderer())}; Pixel ${JSON.stringify(px)}`);
    // 3895: volle Breite auch ueber 1200 px (die globale Regel main{max-width:1200px} galt frueher auch fuer #m3)
    const brt = () => p.evaluate(() => { const r = document.getElementById('m3').getBoundingClientRect(), sd = document.querySelector('.pages-side');
      return { l: Math.round(r.left), r: Math.round(r.right), vw: innerWidth, hid: document.body.classList.contains('side-hidden'),
               sw: sd ? Math.round(sd.getBoundingClientRect().right) : 0 }; });
    const voll = (b) => b.r === b.vw && (b.hid ? b.l === 0 : b.l >= b.sw - 1);
    await p.setViewportSize({ width: 1920, height: 900 }); await sleep(400);
    const b0 = await brt();
    ok('Breites Fenster (1920): Ansicht bis zum rechten Rand, links neben der Seitenleiste (3895)', voll(b0), b0);
    await p.click('#pg-side-btn'); await sleep(500);
    const b1 = await brt();
    ok('Breites Fenster, Seitenleiste umgeschaltet: weiter volle Breite (3895)', b1.hid !== b0.hid && voll(b1), b1);
    await p.click('#pg-side-btn'); await sleep(500);
    // 3895 Nachtrag (zweiter Pruefer): ein offenes Chat-Panel darf die Ansicht samt Detailfeld nicht ueberdecken
    if (await p.$('.cd-btn')) {
      await p.click('.cd-btn'); await sleep(600);
      const geo = () => p.evaluate(() => { const m = document.getElementById('m3').getBoundingClientRect(), cp = document.querySelector('.cd-panel'),
        t = document.getElementById('m3-tools').getBoundingClientRect(), sd = document.getElementById('m3-side');   // Lage ohne Ausblend-Verschiebung (.off)
        const r = cp && !cp.hidden ? cp.getBoundingClientRect() : null;
        return { open: document.body.classList.contains('cd-open'), mr: Math.round(m.right), vw: innerWidth, pl: r ? Math.round(r.left) : null,
                 tr: Math.round(t.right), sr: Math.round(m.left + sd.offsetLeft + sd.offsetWidth) }; });
      const c = await geo();
      ok('Chat-Panel offen (1920): Ansicht endet am Panel, Werkzeuge und Detailfeld davor (3895)', c.open && c.pl !== null
         && Math.abs(c.mr - c.pl) <= 1 && c.tr <= c.pl && c.sr <= c.pl, c);
      await p.click('.cd-close'); await sleep(600);
      const c2 = await geo();
      ok('Chat-Panel geschlossen: wieder volle Breite (3895)', !c2.open && c2.mr === c2.vw, c2);
    } else ok('Chat-Knopf vorhanden (Chat an)', false);
    await p.setViewportSize({ width: 1440, height: 900 }); await sleep(400);
    ok('Startanordnung "Nach Projekt" (aria-pressed)', s.layout === 'projekt' && await p.evaluate(() => document.querySelector('#m3-lay [data-l=projekt]').getAttribute('aria-pressed') === 'true'), s.layout);
    const legend = await p.evaluate(() => [...document.querySelectorAll('#m3-legend button')].map((b) => b.textContent));
    ok('Legende mit Arten und Anzahl', legend.length >= 5 && legend.some((t) => /^.*Fakt\d+$/.test(t)), legend);
    ok('Projekt-Beschriftungen und Ringe sichtbar', await p.evaluate(() => [...document.querySelectorAll('#m3-labels .m3-lb')].filter((e) => e.style.display !== 'none').length >= 9));
    ok('Faeden-Zahl und Untertitel', /Erinnerungen · \d+ Fäden/.test(await p.textContent('#m3-sub')), await p.textContent('#m3-sub'));
    // Bildrate grob (Software-WebGL auf der Testmaschine: Untergrenze)
    const fps = await p.evaluate(async () => { const a = window.HKMem3D.state().frames; await new Promise((r) => setTimeout(r, 3000)); return (window.HKMem3D.state().frames - a) / 3; });
    INFO(`Bildrate beim Drehen (${s.shown} Sterne, ${s.links} Faeden, 1440x900, SwiftShader ohne GPU): ${fps.toFixed(1)} Bilder/s`);
    ok('Drehen: Schleife laeuft (Bilder pro Sekunde > 3 auch ohne GPU)', fps > 3, fps);
    await sleep(1200);
    await shot(p, 'desktop-projekt');

    // Anordnung umschalten, nach dem Neuladen noch da
    await p.click('#m3-lay [data-l=aehnlich]');
    await until(async () => (await st(p)).layout === 'aehnlich', 3000);
    await sleep(2500);
    ok('Umschalter: "Nach Ähnlichkeit" aktiv, Wolken beschriftet', (await st(p)).layout === 'aehnlich'
      && await p.evaluate(() => document.querySelector('#m3-lay [data-l=aehnlich]').getAttribute('aria-pressed') === 'true'
        && document.querySelectorAll('#m3-labels .m3-lb.sec').length >= 4));
    await shot(p, 'desktop-aehnlich');
    await sleep(500);
    await openRaum(p);
    ok('Anordnung bleibt nach dem Neuladen (je Konto gespeichert)', (await st(p)).layout === 'aehnlich', await st(p));
    await p.click('#m3-lay [data-l=projekt]');
    await sleep(600);

    // Klick waehlt, Kern, Esc
    ok('ohne Bewegung schlaeft die Schleife', await still(p));
    const f0 = (await st(p)).frames; await sleep(1200);
    ok('schlafende Schleife zeichnet nicht weiter', (await st(p)).frames === f0, [(await st(p)).frames, f0]);
    const tg = await target(p);
    ok('ein Stern liegt frei zum Anklicken', !!tg, tg);
    if (tg) {
      await p.mouse.move(tg.x, tg.y); await sleep(300);
      ok('Hover zeigt den Tooltip mit Titel', await p.evaluate((t) => { const e = document.getElementById('m3-tip'); return e.classList.contains('on') && e.textContent.indexOf(t) >= 0; }, tg.t));
      await p.mouse.click(tg.x, tg.y);
      await until(async () => (await st(p)).sel === tg.id, 3000);
      s = await st(p);
      const side = await p.evaluate(() => { const e = document.getElementById('m3-side'); const a = e.querySelector('a.m3-open'); return { off: e.classList.contains('off'), t: e.textContent, href: a && a.getAttribute('href'), live: e.getAttribute('aria-live') }; });
      ok('Klick waehlt den Stern: Seitenleiste mit Titel, Abrufen, Bewusstheit, "Verknüpft mit"', s.sel === tg.id && !side.off && side.t.indexOf(tg.t) >= 0
        && /Abrufe/.test(side.t) && /Bewusstheit/.test(side.t) && /Verknüpft mit/.test(side.t) && side.live === 'polite', [s.sel, side]);
      ok('"Seite öffnen" verweist auf die Zeile', side.href === '/notes#' + tg.id, side.href);
      await until(async () => !(await st(p)).running, 6000);
      await shot(p, 'auswahl');
      // Pruefer 3771: Stern-Namen liegen nie auf anderen Beschriftungen (Projekt-Namen sind mittig verschoben, nicht nach oben)
      const lap = await p.evaluate(() => {
        const L = [...document.querySelectorAll('#m3-labels .m3-lb')].filter((e) => e.style.display !== 'none' && e.offsetWidth)
          .map((e) => ({ t: e.textContent, star: e.className === 'm3-lb', r: e.getBoundingClientRect() }));
        const out = [];
        L.forEach((a) => { if (a.star) L.forEach((b) => { if (a !== b && Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left) > 4 && Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top) > 4) out.push([a.t, b.t]); }); });
        return out;
      });
      ok('Stern-Beschriftungen ueberdecken keine anderen Beschriftungen', !lap.length, lap);
      const lk = await p.$('#m3-side .m3-lk');
      if (lk) {
        const lid = +(await lk.getAttribute('data-id'));
        await lk.click();
        ok('"Verknüpft mit" springt zum verknüpften Stern', await until(async () => (await st(p)).sel === lid, 3000), lid);
      }
      await p.keyboard.press('Escape');
      ok('Esc setzt zurueck (keine Auswahl, Seitenleiste zu)', await until(async () => { const x = await st(p); return x.sel === null && !x.side; }, 3000), await st(p));
    }
    await until(async () => !(await st(p)).running, 8000);
    const core = await p.evaluate(() => window.HKMem3D.core());
    await p.mouse.click(core.x, core.y);
    await until(async () => (await st(p)).sel === 'core', 3000);
    ok('Klick auf den Ich-Kern: Titel und Text der gebundenen Seite', (await st(p)).sel === 'core'
      && /Ich-Kern der Sternwarte/.test(await p.textContent('#m3-side')) && /erfundene Archivarin/.test(await p.textContent('#m3-side')), await p.textContent('#m3-side'));
    await p.keyboard.press('Escape'); await sleep(300);

    // Legende filtert, Schnappschuesse, sensible
    const sh0 = (await st(p)).shown;
    await p.click('#m3-legend button >> nth=0'); await sleep(200);
    const sh1 = (await st(p)).shown;
    ok('Legende: Klick blendet eine Art aus (aria-pressed false)', sh1 < sh0 && await p.evaluate(() => document.querySelector('#m3-legend button').getAttribute('aria-pressed') === 'false'), [sh0, sh1]);
    await p.click('#m3-legend button >> nth=0'); await sleep(200);
    ok('Legende: zweiter Klick zeigt sie wieder', (await st(p)).shown === sh0);
    await p.click('#m3-snap'); await sleep(200);
    ok('Schnappschüsse erst auf Knopfdruck (3 mehr)', (await st(p)).shown === sh0 + 3 && await p.evaluate(() => document.getElementById('m3-snap').getAttribute('aria-pressed') === 'true'), [(await st(p)).shown, sh0]);
    await p.click('#m3-snap'); await sleep(200);
    const n0 = (await st(p)).n;
    ok('Schalter "Sensible" sichtbar (es gibt sensible Zeilen), aus', await p.isVisible('#m3-sens') && !(await st(p)).sens);
    await p.click('#m3-sens');
    await until(async () => (await st(p)).n > n0, 6000);
    ok('Sensible nur mit Schalter: mehr Sterne', (await st(p)).sens && (await st(p)).n > n0, [(await st(p)).n, n0]);
    await openRaum(p);
    ok('Sensibel-Schalter wird nicht gemerkt (nach Neuladen aus)', !(await st(p)).sens && (await st(p)).n === n0, await st(p));

    // Suche: nur hervorheben
    await still(p);
    const nl = await p.evaluate(() => window.__live.filter((x) => x === 'memory.recalled').length);
    const anyT = 'Kometenstaub im Messingfernrohr', anyQ = 'Kometenstaub im Messingfernrohr ausfegen';
    await p.fill('#m3-q', anyQ); await p.click('#m3-go');
    await until(async () => (await st(p)).find, 6000);
    const sideF = await p.textContent('#m3-side');
    ok('Suche: Treffer in der Seitenleiste, Hinweis "zählt nicht als Abruf"', (await st(p)).find && /zählt nicht als Abruf/.test(sideF) && sideF.indexOf(anyT) >= 0, sideF.slice(0, 300));
    await sleep(1500);
    ok('Suche: kein Live-Ereignis memory.recalled', await p.evaluate(() => window.__live.filter((x) => x === 'memory.recalled').length) === nl);
    ok('Suche: Abrufe der Zeile unveraendert', rig('hits', E.SAGA_USER, String(R.uniq[anyT])).hits === (await node(p, R.uniq[anyT])).abr);
    await p.keyboard.press('Escape');

    // Live-Puls bei echtem recall
    await until(async () => !(await st(p)).running, 10000);
    const rid = R.uniq[anyT], before = await node(p, rid);
    const rr = await recall(R.token, anyQ);
    ok('recall ueber REST findet die Zeile', (rr.treffer || []).some((x) => x.id === rid), rr);
    const up = await until(async () => { const n = await node(p, rid); return n.rise && n.abr === before.abr + 1 ? n : null; }, 6000);
    ok('Live: Treffer steigt auf, Abrufe +1 ohne Neuladen', !!up, [before, await node(p, rid)]);
    const sP = await st(p);
    ok('Live: Puls-Ringe und Strahlen vom Kern, Schleife laeuft, Seitenleiste "Gerade erinnert"', sP.pulses > 0 && sP.beams > 0 && sP.running
      && /Gerade erinnert/.test(await p.textContent('#m3-side')), sP);
    await sleep(2500);
    const mid = await node(p, rid);
    ok('Live: der Stern ist zum Kern aufgestiegen (Abstand < 3,3)', mid.r < 3.3, mid);
    await sleep(4200);
    const after = await node(p, rid);
    ok('Live: nach ~6 s sinkt er zurueck - naeher als vorher (Bewusstheit gestiegen)', !after.rise && after.home < before.home && after.b > before.b, [before.home, after.home, before.b, after.b]);
    ok('Desktop: keine Seitenfehler', !p.errs.length, p.errs);
    await p.context().close();

    // --- prefers-reduced-motion -----------------------------------------------------------------------------------------
    const m = await session(br, E.SAGA_USER, E.SAGA_PASS, { reducedMotion: 'reduce' });
    await openRaum(m);
    s = await st(m);
    ok('weniger Bewegung: kein Drehen, Schleife schlaeft', s.rm && !s.spin && await until(async () => !(await st(m)).running, 4000), s);
    const rid2 = R.uniq['Glockenblumen-Orakel am Brunnen'], b2 = await node(m, rid2);
    await recall(R.token, 'Glockenblumen-Orakel bei Vollmond mit Tauperlen');
    await until(async () => (await node(m, rid2)).abr === b2.abr + 1, 6000);
    await sleep(150);
    const s2 = await st(m), n2 = await node(m, rid2);
    ok('weniger Bewegung: kein Aufsteigen, ruhiger Ring statt Puls, Stern sofort an neuer Stelle', s2.rising === 0 && s2.pulses > 0 && !n2.rise
      && Math.abs(n2.r - n2.home) < 1e-6, [s2, n2]);
    await sleep(500);
    const s3 = await st(m);
    ok('weniger Bewegung: Ring steht ohne Animationsschleife', s3.pulses > 0 && !s3.running, s3);
    ok('weniger Bewegung: Ring nach ~4 s weg, Schleife schlaeft wieder', await until(async () => { const x = await st(m); return !x.pulses && !x.running; }, 7000), await st(m));
    ok('weniger Bewegung: keine Seitenfehler', !m.errs.length, m.errs);
    await m.context().close();

    // --- Handy -----------------------------------------------------------------------------------------------------------
    const h = await session(br, E.SAGA_USER, E.SAGA_PASS, { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
    // Pruefer 3771: Erreichbarkeit am Handy - die Tab-Leiste hat keinen Eintrag, der Weg fuehrt ueber die Seitenleiste
    await h.goto(BASE + '/notes'); await sleep(800);
    await h.tap('.mob-tab[data-act=pages]'); await sleep(700);
    const mbN = await h.isVisible('#pg-mem-btn');
    ok('Handy: Seiten -> Seitenleiste -> Menuepunkt "Gedächtnis" sichtbar', mbN);
    if (mbN) await Promise.all([h.waitForURL(/\/gedaechtnis/, { timeout: 8000 }).catch(() => {}), h.tap('#pg-mem-btn')]);
    ok('Handy: Antippen in den Seiten fuehrt zu /gedaechtnis', /\/gedaechtnis/.test(h.url()), h.url());
    await openRaum(h);
    s = await st(h);
    ok('Handy: Legende aus, Kamera weiter weg (>= 36)', !(await h.isVisible('#m3-legend')) && s.goalR >= 36, s);
    const tabs = await h.evaluate(() => { const t = document.getElementById('mob-tabs'); if (!t) return null; const r = t.getBoundingClientRect(); return { vis: getComputedStyle(t).display !== 'none', top: r.top }; });
    const box = await h.evaluate(() => { const r = document.getElementById('m3').getBoundingClientRect(); return { top: r.top, bottom: r.bottom }; });
    ok('Handy: Tab-Leiste bleibt erreichbar (Raum endet darueber)', tabs && tabs.vis && box.bottom <= tabs.top + 1, [tabs, box]);
    ok('Handy: Knoepfe mindestens 44 px hoch', await h.evaluate(() => [...document.querySelectorAll('#m3-tools button:not([hidden]), #m3-go')].every((b) => b.getBoundingClientRect().height >= 43.5)));
    await still(h);
    await h.evaluate(() => { document.getElementById('m3-tools').scrollLeft = 0; });
    await shot(h, 'mobil');
    await h.evaluate(() => { const H = window.HKMem3D; const id = H.ids().find((i) => H.node(i).show); H.select(id); });
    await until(async () => !(await st(h)).running, 6000);
    const sheet = await h.evaluate(() => { const r = document.getElementById('m3-side').getBoundingClientRect(); return { h: r.height, top: r.top, vh: innerHeight }; });
    ok('Handy: Seitenleiste als Blatt unten, hoechstens 42 % hoch', sheet.h <= sheet.vh * 0.42 + 2 && sheet.top > sheet.vh * 0.45, sheet);
    const selp = await h.evaluate(() => { const H = window.HKMem3D, id = H.state().sel; return H.node(id); });
    ok('Handy: ausgewaehlter Stern steht ueber dem Blatt (nicht verdeckt)', selp && selp.y != null && selp.y < sheet.top - 10, [selp && selp.y, sheet.top]);
    await shot(h, 'mobil-auswahl');
    const xb = await h.$('#m3-side .m3-x');
    const xr = xb && await xb.boundingBox();
    ok('Handy: Schliessen-Knopf mindestens 44 px', xr && xr.width >= 43.5 && xr.height >= 43.5, xr);
    await xb.tap();
    ok('Handy: Antippen von x schliesst', await until(async () => !(await st(h)).side, 3000));
    const R0 = (await st(h)).goalR;
    const cdp = await h.context().newCDPSession(h);
    const c0 = await h.evaluate(() => { const r = document.getElementById('m3-cv').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; });
    const tp = (d) => [{ x: c0.x - d, y: c0.y, id: 1 }, { x: c0.x + d, y: c0.y, id: 2 }];
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: tp(30) });
    for (let d = 40; d <= 120; d += 20) await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: tp(d) });
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await sleep(300);
    ok('Handy: zwei Finger auseinander zoomen hinein', (await st(h)).goalR < R0 * 0.6, [R0, (await st(h)).goalR]);
    ok('Handy: keine Seitenfehler', !h.errs.length, h.errs);
    await h.context().close();

    // --- Graph bleibt wie er ist (nur Bild und kurze Pruefung) ------------------------------------------------------------
    const g = await session(br, E.SAGA_USER, E.SAGA_PASS);
    await g.goto(BASE + '/notes?graph=1&t=' + Date.now());
    const gOk = await until(() => g.evaluate(() => window.HKGraph && HKGraph.current() && HKGraph.current().view.nodes.length > 5), 15000);
    ok('bestehender Graph oeffnet weiter (/notes?graph=1)', !!gOk);
    await sleep(4000);
    await shot(g, 'graph-nachher');
    ok('Graph: keine Seitenfehler', !g.errs.length, g.errs);
    await g.context().close();
    await platz(br);                                       // zuletzt: stellt Anordnung und Faerbung um
    await reste4275(br);
  } catch (e) {
    console.error(e);
    ok('Ablauf ohne Ausnahme', false, String(e && e.stack || e));
  } finally {
    try { rig('clean', E.SAGA_USER); } catch (e) { /* egal */ }
    await br.close();
    fake.kill();
  }
  info.forEach((s) => console.log('INFO ' + s));
  const n = res.filter(Boolean).length;
  console.log(`\nBROWSER-GEDAECHTNIS-3D ${n}/${res.length} - ` + (n === res.length && n ? 'ALLES GRUEN' : 'FEHLER'));
  process.exit(n === res.length && n ? 0 : 1);
})();
