// Bugs-DB 2360: Wiederaufbau bzw. Beitritt im Knoten-Anruf (static/calls.js hornAttempt/hornRetry/hornStart/hornTry) ohne
// Browser - gescheiterte Knoten bleiben fuer die naechsten Versuche in avoid (H.bad, HORN_BAD_MS), statt bei jedem
// Versuch geleert zu werden. Nachgebildet ist das foederierte 1:1, das wir fuehren (saga/calls.py _fed_dmh,
// horn_web.candidates no_tunnel): der Server nennt den eingebauten Tunnel-Knoten nur, wenn das Geraet den geteilten
// Knoten (horn-1) meidet. Faelle:
//   1. horn-1 scheitert (Netz laesst nur die Saga-Adresse zu) -> zweiter Versuch nennt horn-1 in avoid -> Tunnel-Knoten
//   2. alle Kandidaten gescheitert -> avoid einmal leer, neuer Durchgang mit allen (niemand bleibt ausgesperrt)
//   3. lokaler Anruf mit nur einem Knoten, der einmal scheitert -> naechster Versuch nimmt ihn wieder (ohne 60 s Warten)
// Die echten Funktionen laufen im vm; Server, Knoten-Verbindung und Zeitgeber sind Attrappen.
//   node tests/horn_avoid_2360.js        (CALLS_JS=<pfad> fuer eine Gegenprobe mit einem anderen Stand)
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm');
const SagaHorn = require('../static/horn.js');
const res = [];
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info))); }

const src = fs.readFileSync(process.env.CALLS_JS || path.join(__dirname, '..', 'static', 'calls.js'), 'utf8');
function cut(from, to) {
  const a = src.indexOf(from), b = src.indexOf(to, a + 1);
  if (a < 0 || b < 0) throw new Error('nicht gefunden: ' + from);
  return src.slice(a, b);
}
let code = '';
try {
  code = [cut('function hornBad(H, node)', '// --- Anruf-Diagnose'), cut('function hornLog(H, conn, what)', '// --- Verbindung zu einem Knoten'),
          cut('function hornStart(R, cands, why)', '// Weg waehlen'), cut('function hornLost(R)', 'function hornAttempt(R, why)'), cut('function hornAttempt(R, why)', '// Horn-Fix: 30 s ohne Knoten')].join('\n');
} catch (e) { ok('Ausschnitte aus calls.js', false, e.message); }

// nodes: [{name, tunnel}] - bereite Knoten des Servers; fed: foederiertes 1:1, das wir fuehren (Tunnel-Knoten nur ohne andere)
function world(nodes, fed, reach) {
  const log = { req: [], adopted: [], failed: [], timers: [] };
  const R = { id: 'c1', gone: false, done: false };
  const cand = n => ({ node: n.name, url: 'https://' + n.name + '.example', udp: true, tcp: true, tokens: { audio: 'a', video: 'v', both: 'b' },
                       exp: Math.floor(Date.now() / 1000) + 60 });
  function server(body) {
    const avoid = body.avoid || [];
    let ns = nodes.filter(n => avoid.indexOf(n.name) < 0);
    if (fed) ns = ns.filter(n => !n.tunnel).length ? ns.filter(n => !n.tunnel) : ns;
    // wie saga/calls.py (may_use): der angefragte Knoten selbst in avoid -> 409
    if (body.node && avoid.indexOf(body.node) >= 0) { log.req.push({ node: body.node, avoid: avoid.slice(), got: [], t: Date.now(), r409: true }); return null; }
    log.req.push({ node: body.node || null, avoid: avoid.slice(), got: ns.map(n => n.name), t: Date.now() });
    return { ok: true, horn: { candidates: ns.map(cand) } };
  }
  const box = {
    window: { SagaHorn }, HK: { mfaBlocked: false, toast: () => {} },   // 2777: hornRetry fragt HK.mfaBlocked
    T: (s, o) => String(s).replace(/\{(\w+)\}/g, (m, k) => (o && k in o ? o[k] : m)),
    live: x => !!x && !x.gone, myDev: () => ({ id: 'd1' }), mobile: false, HORN_BAD_MS: 60000, HORN_FRESH_MS: 30000,
    api: (m, url, body) => /\/horn$/.test(url) ? (r => r ? Promise.resolve(r) : Promise.reject({ status: 409, data: { error: 'ungueltig' } }))(server(body)) : Promise.reject({ status: 409, data: { horn_block: 'node_ready' } }),
    hornMeasure: (R_, cs) => Promise.resolve(Object.fromEntries(cs.map(c => [c.node, { ok: true, rtts: [20, 20, 20], udp: 10 }]))),
    hornFramesDev: () => false, diagEv: () => {}, hornNote: () => {}, feat: () => false, hornDirect: () => {},
    hornOpen: (R_, c) => reach[c.node] ? Promise.resolve({ node: c.node, cand: c }) : Promise.reject(new Error('Zeitlimit')),
    hornAdopt: (R_, conn) => { R_.horn.cur = conn; log.adopted.push(conn.node); },
    fail: (R_, msg) => { log.failed.push(msg); R_.gone = true; }, remoteEnded: () => { R.gone = true; },
    setTimeout: (fn, ms) => { fn.ms = ms; log.timers.push(fn); return log.timers.length; }, clearTimeout: () => {},
    Date,                                               // dieselbe (fuer Fall 5 verstellbare) Uhr wie horn.js
  };
  vm.runInNewContext(code + '\n;this.hornStart = hornStart; this.hornRetry = hornRetry; this.hornLost = hornLost;', box);
  R.horn = { blk: { candidates: [] }, bad: {}, meas: {}, L: SagaHorn, rcKeep: null, cur: null, log: [], switching: false, rcT: null, rc: null };
  // Beitritt wie hornGo: Kandidaten aus /join, kein Knoten -> hornRetry('join')
  function join(first) {
    R.horn.blk.candidates = first.map(n => cand(nodes.find(x => x.name === n)));
    return box.hornStart(R, R.horn.blk.candidates, 'join').catch(e => { if (e && e.noNode) box.hornRetry(R, 'join', e); });
  }
  // Zeitgeber der Reihe nach ausloesen, bis verbunden, aufgegeben oder max Versuche
  async function run(max, until) {
    for (let i = 0; i < 40; i++) await new Promise(r => setImmediate(r));
    for (let n = 0; n < max && !R.gone && !(until ? until() : R.horn.cur); n++) {
      const fn = log.timers.shift();
      if (!fn) break;
      fn();
      for (let i = 0; i < 40; i++) await new Promise(r => setImmediate(r));
    }
  }
  return { R, log, join, run, reach, hornLost: box.hornLost, hornStart: box.hornStart, cand };
}

(async () => {
  if (!code) return;
  const FED = [{ name: 'horn-1', tunnel: false }, { name: 'saga.proxy', tunnel: true }];
  // 1. horn-1 scheitert, Tunnel-Knoten erreichbar
  {
    const w = world(FED, true, { 'horn-1': false, 'saga.proxy': true });
    await w.join(['horn-1']);
    await w.run(8);
    const first = w.log.req[0] || {};
    ok('1: Versuch nach dem gescheiterten Beitritt nennt horn-1 in avoid', first.avoid && first.avoid.indexOf('horn-1') >= 0, w.log.req);
    ok('1: Server nennt dann den Tunnel-Knoten (Rueckweg 59ac8cd)', first.got && first.got.join() === 'saga.proxy', w.log.req);
    ok('1: Geraet verbindet ueber den Tunnel-Knoten, kein Aufgeben', w.log.adopted.join() === 'saga.proxy' && !w.log.failed.length,
       { adopted: w.log.adopted, failed: w.log.failed, req: w.log.req });
    ok('1: frische Token fuer den Tunnel-Knoten ebenfalls mit horn-1 in avoid (sonst fehlt er in den Kandidaten)',
       w.log.req.filter(r => r.node === 'saga.proxy').every(r => r.avoid.indexOf('horn-1') >= 0) && w.log.req.some(r => r.node === 'saga.proxy'), w.log.req);
  }
  // 2. beide scheitern -> avoid einmal leer, neuer Durchgang; danach ist horn-1 wieder erreichbar
  {
    const w = world(FED, true, { 'horn-1': false, 'saga.proxy': false });
    await w.join(['horn-1']);
    await w.run(2, () => w.log.req.some(r => r.got.length === 0));
    const empty = w.log.req.findIndex(r => r.got.length === 0), next = w.log.req[empty + 1] || {};
    ok('2: nach horn-1 und dem Tunnel-Knoten meidet der Versuch beide (Server: keiner)',
       empty >= 0 && w.log.req[empty].avoid.slice().sort().join() === 'horn-1,saga.proxy', w.log.req);
    ok('2: gleich danach neuer Durchgang mit leerem avoid', empty >= 0 && next.node === null && next.avoid && next.avoid.length === 0 && next.got.join() === 'horn-1', w.log.req);
    ok('2: Diagnose-Log nennt den neuen Durchgang', w.R.horn.log.some(x => /neuer Durchgang/.test(x[2])), w.R.horn.log);
    const w2 = world(FED, true, { 'horn-1': false, 'saga.proxy': false });
    await w2.join(['horn-1']);
    let n = 0;
    while (!w2.R.horn.cur && !w2.R.gone && n++ < 12) {         // im dritten Durchgang ist horn-1 wieder da
      if (w2.log.req.filter(r => r.got.length === 0).length >= 1) w2.reach['horn-1'] = true;
      await w2.run(1, () => false);
    }
    ok('2: horn-1 wieder erreichbar -> verbunden (niemand bleibt ausgesperrt)', w2.log.adopted.join() === 'horn-1' && !w2.log.failed.length,
       { adopted: w2.log.adopted, req: w2.log.req });
  }
  // 3. lokaler Anruf, nur ein Knoten, einmal gescheitert -> naechster Versuch nimmt ihn wieder
  {
    const reach = { 'horn-1': false };
    const w = world([{ name: 'horn-1', tunnel: false }], false, reach);
    await w.join(['horn-1']);
    reach['horn-1'] = true;
    await w.run(1);
    ok('3: einziger Knoten nach einem Fehlschlag gleich im naechsten Versuch wieder dabei', w.log.adopted.join() === 'horn-1',
       { adopted: w.log.adopted, req: w.log.req });
    ok('3: dabei hoechstens eine zusaetzliche Kandidaten-Abfrage (avoid [horn-1] -> leer -> ohne avoid)',
       w.log.req.filter(r => r.node === null).length <= 2, w.log.req);
  }
  // 4. Tunnel-Knoten-Fall ohne Fehler: horn-1 erreichbar -> kein Tunnel-Knoten, keine zusaetzliche Abfrage
  {
    const w = world(FED, true, { 'horn-1': true, 'saga.proxy': true });
    await w.join(['horn-1']);
    await w.run(3);
    ok('4: horn-1 erreichbar: Beitritt direkt dort, keine Kandidaten-Abfrage', w.log.adopted.join() === 'horn-1' && w.log.req.length === 0, w.log);
  }
  // 5. (Pruefer) alle Knoten dauerhaft unerreichbar: kein Sturm gegen /horn, Backoff und 2-min-Grenze greifen weiter,
  //    am Ende die bisherige Meldung. Uhr verstellt: jeder geplante Versuch laeuft nach seiner Wartezeit.
  {
    const now0 = Date.now, t0 = now0.call(Date);
    let clock = t0;
    Date.now = () => clock;
    try {
      const w = world(FED, true, { 'horn-1': false, 'saga.proxy': false });
      await w.join(['horn-1']);
      for (let i = 0; i < 40; i++) await new Promise(r => setImmediate(r));
      let fired = 0;
      while (!w.R.gone && fired < 200) {
        const fn = w.log.timers.shift();
        if (!fn) break;
        clock += fn.ms || 0; fired++;
        fn();
        for (let i = 0; i < 40; i++) await new Promise(r => setImmediate(r));
      }
      const msg = 'Die Verbindung zum Anruf-Knoten ließ sich nicht wiederherstellen.';
      ok('5: alle Knoten tot: am Ende die bisherige Meldung', w.log.failed.length === 1 && w.log.failed[0] === msg, { failed: w.log.failed, fired });
      ok('5: Aufgeben nach ~2 min (Backoff-Grenze), nicht frueher', clock - t0 >= 110000 && clock - t0 <= 125000, { s: (clock - t0) / 1000 });
      ok('5: begrenzte Zahl geplanter Versuche (Backoff, keine Schleife)', fired > 3 && fired <= 20, { fired });
      const maxMin = Math.max(...w.log.req.map(r => w.log.req.filter(x => x.t >= r.t && x.t < r.t + 60000).length));
      ok('5: hoechstens 30 /horn-Abrufe je Minute (Server-Grenze HORN_RATE)', maxMin <= 30, { maxMin, total: w.log.req.length });
      ok('5: nach dem Aufgeben kein weiterer Versuch geplant', !w.log.timers.length, w.log.timers.length);
    } finally { Date.now = now0; }
  }
  // 6. (Bugs-DB 2759) Verbindung zu horn-1 verloren (hornLost, rcKeep = horn-1), Netz erreicht nur die Saga-Adresse:
  //    horn-1 scheitert im Wiederaufbau -> danach steht er in avoid, der Server nennt den Tunnel-Knoten, Geraet verbindet
  {
    const w = world(FED, true, { 'horn-1': false, 'saga.proxy': true });
    const H = w.R.horn;
    H.cur = { node: 'horn-1', cand: { node: 'horn-1', url: 'https://horn-1.example', tokens: {}, exp: 0 } };
    H.bad['horn-1'] = Date.now() + 30000;              // Altlast von vor dem Verlust: zaehlt nicht
    w.hornLost(w.R);
    H.cur = null;                                       // Verbindung ist weg
    await w.run(8);
    ok('6: erster Wiederaufbau-Abruf meidet horn-1 noch nicht (rcKeep)', w.log.req[0] && w.log.req[0].avoid.indexOf('horn-1') < 0, w.log.req);
    const later = w.log.req.filter(r => r.node === null).slice(1);
    ok('6: nach dem Scheitern von horn-1 steht er in avoid, der Server nennt den Tunnel-Knoten',
       later.length && later[0].avoid.indexOf('horn-1') >= 0 && later[0].got.join() === 'saga.proxy', w.log.req);
    ok('6: Geraet verbindet ueber den Tunnel-Knoten, kein Aufgeben', w.log.adopted.join() === 'saga.proxy' && !w.log.failed.length,
       { adopted: w.log.adopted, failed: w.log.failed, req: w.log.req });
  }
  // 6b. (Pruefer) wie Fall 6, aber H.cur bleibt auf der toten Verbindung stehen (hornLost leert es nicht; hornAdopt ersetzt es)
  {
    const w = world(FED, true, { 'horn-1': false, 'saga.proxy': true });
    const H = w.R.horn;
    H.cur = { node: 'horn-1', cand: { node: 'horn-1', url: 'https://horn-1.example', tokens: {}, exp: 0 } };
    H.bad['horn-1'] = Date.now() + 30000;
    w.hornLost(w.R);
    await w.run(20, () => w.log.adopted.length);
    ok('6b: cur bleibt gesetzt -> Tunnel-Knoten uebernommen, kein Aufgeben', w.log.adopted.join() === 'saga.proxy' && !w.log.failed.length,
       { adopted: w.log.adopted, failed: w.log.failed, req: w.log.req });
  }
  // 7. (Bugs-DB 2759, Nachtrag) angefragter Knoten steht selbst in avoid -> Server antwortet 409 (may_use); der Client nimmt ihn heraus
  {
    // 7a: einziger Knoten, in H.bad (spaeter Kandidat / rcKeep nach eigenem Scheitern)
    const w = world([{ name: 'horn-1', tunnel: false }], false, { 'horn-1': true });
    w.R.horn.bad['horn-1'] = Date.now() + 30000;
    await w.hornStart(w.R, [w.cand({ name: 'horn-1' })], 'retry').catch(() => {});
    ok('7a: einziger Knoten in H.bad: kein 409, Verbindung klappt', w.log.adopted.join() === 'horn-1' && !w.log.req.some(r => r.r409), w.log.req);
    // 7b: Draining-Rueckfall auf den aktuellen (einzigen) Knoten: steht in H.leaving und damit in avoid
    const w2 = world([{ name: 'horn-1', tunnel: false }], false, { 'horn-1': true });
    w2.R.horn.leaving = { node: 'horn-1', until: Date.now() + 60000 };
    await w2.hornStart(w2.R, [w2.cand({ name: 'horn-1' })], 'draining').catch(() => {});
    ok('7b: Draining-Rueckfall auf den einzigen Knoten: kein 409, Verbindung klappt', w2.log.adopted.join() === 'horn-1' && !w2.log.req.some(r => r.r409), w2.log.req);
  }
})().catch(e => ok('Ablauf', false, e && e.stack)).then(() => {
  console.log(`\nHORN-AVOID-2360 ${res.filter(Boolean).length}/${res.length}` + (res.length && res.every(Boolean) ? ' - ALLES GRUEN' : ' - FEHLER'));
  process.exit(res.length && res.every(Boolean) ? 0 : 1);
});
