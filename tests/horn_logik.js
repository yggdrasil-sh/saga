// Gjallarhorn P5: Entscheidungen des Web-Clients (static/horn.js) ohne Browser - Punktzahl der Kandidaten (§2.6),
// Umschalter mit Hysterese (sofort bei Abbruch und Leeren, "besser" nur >= 25 % und >= 30 ms fuer 20 s, Verweildauer 60 s,
// hoechstens 3 Wechsel je 10 min), UDP -> TCP bei Verlust, Rueckkehr auf UDP, Rueckweg vom Tunnel-Knoten (Bugs-DB 2201), Schliessen des alten Beins
// (make-before-break), Kachelansicht (Spalten, Last-N, Sprecheransicht, hoechstens 25), Qualitaetspunkt (30-s-Fenster, Hysterese) und Wegnamen.
// 2.6 (Bugs-DB 2263): sigKind gegen tests/call_signal_reserved.json - dtmf/svc-join still verworfen, Kontrollfaelle ausgewertet.
// 2.6 (Bugs-DB 2429): calls.js hornSig() - Warteschlange vor geladenem H.X wie fuer unbekannte Absender auf 200 begrenzt.
//   node tests/horn_logik.js
'use strict';
const H = require('../static/horn.js');
const res = [];
function ok(name, cond, info) { res.push(!!cond); console.log((cond ? 'OK  ' : 'FAIL') + ' ' + name + (cond || info === undefined ? '' : ' -> ' + JSON.stringify(info))); }

// --- Bugs-DB 2202: Flattern unter CPU-Last ----------------------------------------------------------------------------
{
  const fresh = { ok: true, rtts: [20, 21, 20, 22, 20] }, own = [20, 90, 25, 140, 30, 95, 20, 130, 22, 100];
  ok('2202: aktueller Knoten mit derselben frischen Probe wie die anderen', H.curRtts(fresh, own) === fresh.rtts);
  ok('2202: ohne frische Probe die eigenen Pings (Rueckfall)', H.curRtts(null, own) === own && H.curRtts({ ok: false, rtts: [] }, own) === own);
  ok('2202: ohne beides leer', Array.isArray(H.curRtts(null, null)) && H.curRtts(null, null).length === 0);
  // Gleiches Mass: aufgeblaehte eigene Pings haetten einen Wechsel ausgeloest, die frische Probe nicht
  const other = H.score({ ok: true, rtts: [24, 25, 24, 26, 24] }, { udp: false, here: false, load: 0 });
  const curOwn = H.score({ ok: true, rtts: own }, { udp: true, here: true, load: 0 }), curFresh = H.score({ ok: true, rtts: H.curRtts(fresh, own) }, { udp: true, here: true, load: 0 });
  ok('2202: mit eigenen WS-Pings saehe der andere Knoten besser aus', H.better(curOwn, other), [curOwn, other]);
  ok('2202: mit frischer Probe nicht', !H.better(curFresh, other), [curFresh, other]);
  ok('2202: CPU-Grenze haelt "besser"-Wechsel an (bis CPU_HOLD danach)', H.cpuHold(1000, 1000 + H.K.CPU_HOLD - 1) && !H.cpuHold(1000, 1000 + H.K.CPU_HOLD)
     && !H.cpuHold(0, 5000) && !H.cpuHold(undefined, 5000));
}

// --- Punktzahl -----------------------------------------------------------------------------------------------------
// --- Bugs-DB 2345: Mindestzahl gueltiger Pings fuer einen 'besser'-Kandidaten -------------------------------------------
{
  const c = { udp: false, here: false, load: 0 }, thin = { ok: true, rtts: [10, 10] }, full = { ok: true, rtts: [10, 10, 10, 10, 10] };
  ok('2345: MIN_PINGS gesetzt', H.K.MIN_PINGS >= 2 && H.K.MIN_PINGS <= H.K.PINGS);
  ok('2345: 2 Pings = keine sichere Punktzahl', H.scoreSure(thin, c) === Infinity && H.scoreSure(full, c) === H.score(full, c));
  const cur = H.score({ ok: true, rtts: [100, 100, 100] }, { udp: true, here: true, load: 0 });
  ok('2345: duenne Probe zaehlt nicht als besser, volle schon', !H.better(cur, H.scoreSure(thin, c)) && H.better(cur, H.scoreSure(full, c)));
  const r = H.rank([{ node: 'a' }, { node: 'b' }], { a: thin, b: { ok: true, rtts: [30, 30, 30] } }, true, false);
  ok('2345: Beitritt: Knoten mit duenner Probe hinten', r[0].cand.node === 'b' && r[1].cand.node === 'a', r.map(x => x.cand.node));
  const S = new H.Switcher({ node: 'cur', now: 0 });
  ok('2345: Switcher wechselt nicht auf duenne Probe', S.observe(100000, cur, [{ node: 'a', score: H.scoreSure(thin, c) }]) === null && S.observe(130000, cur, [{ node: 'a', score: H.scoreSure(thin, c) }]) === null);
  ok('2345: curRtts: duenne frische Probe -> eigene Pings', H.curRtts(thin, [20, 21, 20, 22]).length === 4);
  // Pruefer: alle duenn (hohe Last) -> nach roher Punktzahl, unerreichbare trotzdem zuletzt (sonst kostet hornTry erst eine Frist)
  const r2 = H.rank([{ node: 'x' }, { node: 'a' }, { node: 'b' }], { x: { ok: false, rtts: [] }, a: { ok: true, rtts: [40] }, b: { ok: true, rtts: [20, 20] } }, true, false);
  ok('2345: alle duenn: b (20) vor a (40) vor unerreichbarem x', r2.map(x => x.cand.node).join() === 'b,a,x', r2.map(x => x.cand.node));
  // Pruefer: der Rueckweg auf UDP (2201, back) bleibt bei duenner Probe moeglich (calls.js hornMon: back -> score statt scoreSure)
  const src = require('fs').readFileSync(require('path').join(__dirname, '..', 'static', 'calls.js'), 'utf8');
  ok('2345: calls.js: Rueckweg-Kandidat mit score, sonst scoreSure', /score: bk \? H\.L\.score\(m\[c\.node\], c, true, fd\) : H\.L\.scoreSure\(/.test(src));
}

const m = (rtts, udp) => ({ ok: true, rtts, udp: udp === undefined ? null : udp });
ok('Median und Jitter', H.median([5, 1, 3]) === 3 && H.median([1, 2, 3, 4]) === 2.5 && H.jitter([10, 20, 10]) === 10 && H.jitter([7]) === 0);
const sTcp = H.score(m([20, 20, 20, 20, 20]), { udp: false, here: false, load: 0 });
ok('TCP-Kandidat: rtt 20 + UDP fehlt 15 = 35', sTcp === 35, sTcp);
ok('Bonus "Anruf schon hier": 35 - 25 = 10', H.score(m([20, 20, 20]), { udp: false, here: true, load: 0 }) === 10);
ok('UDP-Kandidat mit UDP-Probe: kein Abzug (20)', H.score(m([20, 20, 20], 18), { udp: true, here: false }) === 20);
ok('UDP-Kandidat ohne UDP-Probe am Geraet: Abzug (35)', H.score(m([20, 20, 20], null), { udp: true }) === 35);
ok('Jitter zaehlt doppelt: [20,40,20] -> 20 + 2*20 + 15 = 75', H.score(m([20, 40, 20]), { udp: false }) === 75);
ok('Last: 50 % kein Abzug, 80 % +20 ms, 95 % voll (+1000)', H.loadMs(0.5) === 0 && Math.abs(H.loadMs(0.8) - 20) < 1e-9 && H.loadMs(0.95) === 1000);
ok('nicht erreichbar = unendlich', H.score({ ok: false }, {}) === Infinity && H.score(null, {}) === Infinity);
const r = H.rank([{ node: 'a', here: true }, { node: 'b' }, { node: 'c' }], { a: m([60, 60, 60]), b: m([20, 20, 20]), c: { ok: false } });
ok('Rangfolge: b (35) vor a (60+15-25=50) vor c (unerreichbar)', r.map(x => x.cand.node).join() === 'b,a,c', r.map(x => [x.cand.node, x.score]));
const r2 = H.rank([{ node: 'a', here: true }, { node: 'b' }], { a: m([40, 40]), b: m([20, 20]) });
ok('Bonus haelt den Anruf auf einem Knoten: a (40+15-25=30) vor b (35)', r2[0].cand.node === 'a', r2.map(x => [x.cand.node, x.score]));
// 2.5 B2 (Pruefer F1b): Kandidat nur ueber den Rahmen-Weg erreichbar (Tunnel-Knoten: kein UDP/ICE-TCP/TURN-TLS, ws + frames)
{
  const tun = { node: 'saga', here: true, udp: false, tcp: false, tls: false, ws: true, frames: true, load: 0 };
  const h1 = { node: 'horn-1', here: false, udp: true, tcp: true, tls: true, ws: true, frames: true, load: 0 };
  const mm = { saga: m([20, 20, 20]), 'horn-1': m([20, 20, 20], 18) };
  const sT = H.score(mm.saga, tun, true, true), sT0 = H.score(mm.saga, tun, true, false);
  ok('Rahmen-Weg allein: 20 + 15 - 25 + 30 = 40 (ohne Rahmen-Geraet 10 wie bisher)', sT === 40 && sT0 === 10 && H.K.FRAMES_ONLY_MS === 30, [sT, sT0]);
  const rf = H.rank([tun, h1], mm, true, true), r0 = H.rank([tun, h1], mm, true, false);
  ok('Browser mit Rahmen-Weg tritt bei (Anruf schon auf dem Tunnel-Knoten): horn-1 mit UDP (20) vor dem Tunnel-Knoten (40)',
     rf[0].cand.node === 'horn-1', rf.map(x => [x.cand.node, x.score]));
  ok('Gegenprobe ohne Abzug (altes Verhalten, F1b): der Bonus zieht auf den Tunnel-Knoten (10 vor 20)', r0[0].cand.node === 'saga', r0.map(x => [x.cand.node, x.score]));
  const far = H.rank([tun, h1], { saga: m([20, 20, 20]), 'horn-1': m([45, 45, 45], 40) }, true, true);
  ok('horn-1 ueber 20 ms weiter weg: der nahe Tunnel-Knoten bleibt vorn (40 vor 45)', far[0].cand.node === 'saga', far.map(x => [x.cand.node, x.score]));
  const only = H.rank([tun, Object.assign({}, tun, { node: 'saga-2', here: false })], { saga: m([20, 20, 20]), 'saga-2': m([15, 15, 15]) }, true, true);
  ok('nur Tunnel-Knoten (Kollege hinter NPM): Abzug trifft alle gleich, Reihenfolge wie ohne Abzug, erreichbar',
     only[0].cand.node === 'saga' && only.every(x => isFinite(x.score)), only.map(x => [x.cand.node, x.score]));
  ok('kein Abzug: Tunnel-Knoten mit UDP, mit ICE-TCP oder ohne frames; Geraet ohne Rahmen-Weg (Huelle mit ws)',
     H.score(m([20, 20, 20], 18), Object.assign({}, tun, { udp: true }), true, true) === -5
     && H.score(mm.saga, Object.assign({}, tun, { tcp: true }), true, true) === 10
     && H.score(mm.saga, Object.assign({}, tun, { frames: false }), true, true) === 10
     && H.score(mm.saga, tun, true, false) === 10);
}
ok('besser: 100 -> 70 ja (30 ms, 30 %), 100 -> 80 nein, 40 -> 9 ja, 40 -> 15 nein (< 30 ms)',
   H.better(100, 70) && !H.better(100, 80) && H.better(40, 9) && !H.better(40, 15) && H.better(Infinity, 50) && !H.better(50, Infinity));

// --- Umschalter ------------------------------------------------------------------------------------------------------
let S = new H.Switcher({ node: 'a', path: 'tcp', now: 0 });
ok('Verbindung weg (failed): sofort', (S.conn(1000, 'failed') || {}).why === 'lost');
ok('disconnected <= 2 s: noch nicht; > 2 s: wechseln', S.conn(1000, 'disconnected') === null && S.conn(2900, 'disconnected') === null
   && (S.conn(3100, 'disconnected') || {}).why === 'lost');
ok('disconnected kurz, dann connected: zurueckgesetzt', (S.conn(4000, 'connected'), S.conn(5000, 'disconnected')) === null && S.conn(6500, 'disconnected') === null);
ok('Leeren: sofort', S.draining().act === 'switch');
S = new H.Switcher({ node: 'a', path: 'tcp', now: 0 });
const t0 = 100000;     // schon laenger als 60 s auf a
let got = null, at = 0;
for (let t = t0; t <= t0 + 25000 && !got; t += 1000) { got = S.observe(t, 100, [{ node: 'b', score: 60 }]); at = t; }
ok(`besser fuer 20 s am Stueck: Wechsel nach ${(at - t0) / 1000} s`, got && got.to === 'b' && at - t0 === 20000, got);
S = new H.Switcher({ node: 'a', path: 'tcp', now: 0 });
let flap = null;
for (let t = t0; t <= t0 + 40000; t += 1000) { const x = S.observe(t, 100, [{ node: 'b', score: (t / 1000) % 15 === 0 ? 95 : 60 }]); if (x) flap = flap || t; }
ok('Unterbrechung setzt die 20 s zurueck (alle 15 s kurz nicht besser): kein Wechsel', flap === null, flap);
S = new H.Switcher({ node: 'a', path: 'tcp', now: 0 });
ok('nur wenig besser (100 -> 80): nie', [...Array(40).keys()].every(i => S.observe(t0 + i * 1000, 100, [{ node: 'b', score: 80 }]) === null));
S = new H.Switcher({ node: 'a', path: 'tcp', now: t0 });
let first = null;
for (let t = t0; t <= t0 + 90000 && !first; t += 1000) if (S.observe(t, 100, [{ node: 'b', score: 50 }])) first = t;
ok(`Mindestverweildauer 60 s nach dem Beitritt (Wechsel erst nach ${(first - t0) / 1000} s)`, first - t0 === 60000, first && first - t0);
// hoechstens 3 Wechsel je 10 min
S = new H.Switcher({ node: 'a', path: 'tcp', now: 0 });
const moves = []; let node = 'a', t = 0;
for (; t < 1200000; t += 1000) {
  const other = node === 'a' ? 'b' : 'a';
  const x = S.observe(t, 100, [{ node: other, score: 40 }]);
  if (x) { moves.push(t); node = x.to; S.moved(t, node, 'tcp', 'better'); }
}
const in10 = moves.filter(x => x < 600000 + moves[0]).length;
ok(`Hin und her: hoechstens 3 Wechsel je 10 min (${moves.length} in 20 min, ${in10} in den ersten 10 min ab dem ersten)`,
   in10 <= 3 && moves.every((x, i) => i < 3 || x - moves[i - 3] >= 600000) && moves.every((x, i) => i === 0 || x - moves[i - 1] >= 60000), moves);
ok('Abbruch zaehlt nicht gegen die Grenze (sofort, auch nach 3 Wechseln)', (S.conn(t, 'failed') || {}).why === 'lost');
// UDP
S = new H.Switcher({ node: 'a', path: 'udp', now: 0 });
ok('UDP-Verlust 25 % fuer < 3 s: bleiben, ab 3 s: TCP am selben Knoten',
   S.udp(1000, 0.25) === null && S.udp(3500, 0.25) === null && (S.udp(4000, 0.25) || {}).path === 'tcp');
S = new H.Switcher({ node: 'a', path: 'udp', now: 0 });
ok('UDP-Verlust springt (25 %, 5 %, 25 %): zurueckgesetzt', S.udp(0, 0.25) === null && S.udp(2000, 0.05) === null && S.udp(4000, 0.25) === null && S.udp(6500, 0.25) === null);
S.moved(10000, 'a', 'tcp', 'udp-loss');
let back = null;
for (let x = 10000; x < 60000 && !back; x += 1000) if (S.udp(x, 0, true)) back = x;
ok(`UDP wieder ok fuer 30 s: zurueck (nach ${(back - 10000) / 1000} s)`, back - 10000 === 30000, back);
S.moved(back, 'a', 'udp', 'udp'); S.moved(back + 5000, 'a', 'tcp', 'udp-loss');
let back2 = null;
for (let x = back + 5000; x < back + 600000 && !back2; x += 1000) if (S.udp(x, 0, true)) back2 = x;
ok(`Rueckkehr auf UDP hoechstens 1x je 5 min (naechste nach ${Math.round((back2 - back) / 1000)} s)`, back2 - back >= 300000, back2 && back2 - back);
ok('UDP-Probe scheitert: keine Rueckkehr', (() => { const s = new H.Switcher({ node: 'a', path: 'tcp' }); for (let x = 0; x < 400000; x += 1000) if (s.udp(x, 0, false)) return false; return true; })());

// --- make-before-break ---------------------------------------------------------------------------------------------
ok('altes Bein: nicht vor den ersten Rahmen, nach 2 s ohne Wartende, sonst spaetestens nach 15 s',
   !H.closeOld(5000, 0, 0) && !H.closeOld(1900, 0 + 1, 0) && H.closeOld(2001, 1, 0) && !H.closeOld(14000, 1, 2) && H.closeOld(15001, 1, 2));

// --- Kachelansicht -------------------------------------------------------------------------------------------------
ok('Spalten Desktop: 1/2/3/4/5 fuer 1/4/9/16/25, Handy 2', [1, 4, 9, 16, 25, 5, 10, 17].map(n => H.cols(n, 1280)).join() === '1,2,3,4,5,3,4,5'
   && H.cols(1, 390) === 1 && H.cols(12, 390) === 2);
ok('Last-N: Desktop 9, Handy 4', H.lastN(false) === 9 && H.lastN(true) === 4);
const devs = Array.from({ length: 30 }, (_, i) => 'd' + i), mv = {}; devs.slice(0, 9).forEach(d => { mv[d] = true; });
const tl = H.tiles(devs, mv, 'd12', 'grid');
ok('bis 25 Kacheln, Rest als "+5", 9 bewegt, 16 Standbild', tl.list.length === 25 && tl.more === 5 && tl.list.filter(x => x.moving).length === 9
   && tl.list.filter(x => !x.moving).length === 16 && tl.list[0].dev === 'd0');
const sp = H.tiles(devs.slice(0, 6), mv, 'd4', 'speaker');
ok('Sprecheransicht: Sprecher zuerst und gross', sp.list[0].dev === 'd4' && sp.list[0].big && sp.list.slice(1).every(x => !x.big) && sp.list.length === 6);
ok('Sprecheransicht ohne bekannten Sprecher: der erste', H.tiles(['x', 'y'], {}, null, 'speaker').list[0].dev === 'x');

// --- Qualitaet, Weg ------------------------------------------------------------------------------------------------
ok('Qualitaet: gut / mittel / schwach', H.quality({ rtt: 40, loss: 0 }) === 'good' && H.quality({ rtt: 250 }) === 'mid' && H.quality({ rtt: 40, loss: 0.03 }) === 'mid'
   && H.quality({ rtt: 40, freezes: 4 }) === 'bad' && H.quality({ rtt: 500 }) === 'bad' && H.quality(null) === '');
// --- Empfangsqualitaet ueber 30 s mit Hysterese (Analyse 1.11.) ------------------------------------------------------
{
  const good = { rtt: 40, lost: 0, recv: 300, fz: 0, dt: 3000 };
  let W = new H.QualityWin(30000), t = 0, q;
  for (let i = 0; i < 12; i++) { t += 3000; q = W.add(t, good); }
  ok('Fenster: 36 s gut -> good, Fenster 30 s', q === 'good' && W.net.win === 30, W.net);
  t += 3000; q = W.add(t, Object.assign({}, good, { fz: 1 }));
  ok(`ein Freeze in 30 s (2/min): Messung mid, aber erst eine -> bleibt good (${q}, ${W.net.freezes}/min)`, q === 'good' && W.net.freezes === 2, W.net);
  t += 3000; q = W.add(t, good);
  ok(`zweite Messung mit dem Freeze im Fenster: gelb (${q})`, q === 'mid', W.net);
  t += 3000; q = W.add(t, Object.assign({}, good, { fz: 1 }));
  ok(`zwei Freezes in 30 s (4/min): erste schlechte Messung -> noch gelb (${q})`, q === 'mid' && W.net.freezes === 4, W.net);
  t += 3000; q = W.add(t, good);
  ok(`zweite schlechte Messung in Folge -> rot (${q})`, q === 'bad', W.net);
  for (let i = 0; i < 4; i++) { t += 3000; q = W.add(t, good); }
  ok(`Freezes noch im Fenster (12 s spaeter): rot bleibt (${q}, ${W.net.freezes}/min)`, q === 'bad', W.net);
  const seq = [];
  for (let i = 0; i < 6; i++) { t += 3000; seq.push(W.add(t, good)); }
  ok(`Freezes fallen aus dem Fenster: ueber Gelb zurueck zu Gruen (${seq.join(',')})`, seq.indexOf('mid') >= 0 && seq[seq.length - 1] === 'good'
     && seq.indexOf('mid') < seq.lastIndexOf('good'), seq);
  // altes Verhalten: ein Freeze im 3-s-Fenster = 20/min -> sofort rot; jetzt nicht
  W = new H.QualityWin(30000); t = 0;
  q = W.add(3000, Object.assign({}, good, { fz: 1 }));
  ok(`Anrufbeginn: Freeze in den ersten 3 s -> keine Sofort-Roete (${q}; vorher quality() = ${H.quality({ rtt: 40, freezes: 20 })})`, q === 'good', W.net);
  q = W.add(6000, good);
  ok(`min(30 s, Dauer): 1 Freeze in 6 s = 10/min -> nach zwei Messungen rot (${q}, ${W.net.freezes})`, q === 'bad' && W.net.freezes === 10 && W.net.win === 6, W.net);
  // Verlust und RTT ueber das Fenster
  W = new H.QualityWin(30000); t = 0;
  for (let i = 0; i < 10; i++) { t += 3000; q = W.add(t, good); }
  t += 3000; W.add(t, { rtt: 900, lost: 60, recv: 240, fz: 0, dt: 3000 });
  t += 3000; q = W.add(t, good);
  ok(`ein kurzer Einbruch (20 % Verlust, RTT 900 ms in 3 s): ueber 30 s 2 % Verlust, RTT-Median 40 -> good (${q})`, q === 'good' && W.net.rtt === 40 && W.net.loss === 0.02, W.net);
  W = new H.QualityWin(30000); t = 0;
  for (let i = 0; i < 10; i++) { t += 3000; q = W.add(t, { rtt: 450, lost: 0, recv: 300, fz: 0, dt: 3000 }); }
  ok(`dauerhaft RTT 450 ms -> rot (${q})`, q === 'bad', W.net);
  ok('Hysterese: good + (mid, bad) -> mid; bad + (good, mid) -> mid; good + (bad, good) -> good',
     H.hyst('good', 'mid', 'bad') === 'mid' && H.hyst('bad', 'good', 'mid') === 'mid' && H.hyst('good', 'bad', 'good') === 'good');
}
ok('Weg: udp -> UDP, tcp -> TCP, turn -> TLS', H.pathName('udp') === 'UDP' && H.pathName('tcp') === 'TCP' && H.pathName('turn') === 'TLS');

// --- A1: Senderate auf TCP/TLS (Deckel je Weg, Stufe aus der RTT mit Hysterese) -----------------------------------------
{
  // Deckel je Weg
  let P = H.txPlan('tcp', 0, { others: 1, h: 720, sh: 1080 });
  ok('TCP zu zweit: l bleibt an (Ausweichschicht), m 600 kbit/s, Bildschirm 900 kbit/s 8 fps 1080p',
     P.cam.l.active && P.cam.m.active && P.cam.m.maxBitrate === 600000 && P.cam.l.maxBitrate === 150000 && P.cam.m.scaleResolutionDownBy === 1
     && P.screen.maxBitrate === 900000 && P.screen.maxFramerate === 8 && P.screen.scaleResolutionDownBy === 1, P);
  P = H.txPlan('turn', 0, { others: 1, h: 1080, sh: 1440 });
  ok('TLS niedriger: m 450 kbit/s bis 540p (1080/540 = 2), Bildschirm 600 kbit/s 5 fps bis 720p (1440/720 = 2)',
     P.cam.m.maxBitrate === 450000 && P.cam.m.scaleResolutionDownBy === 2 && P.cam.l.maxBitrate === 120000
     && P.screen.maxBitrate === 600000 && P.screen.maxFramerate === 5 && P.screen.scaleResolutionDownBy === 2, P);
  P = H.txPlan('udp', 0, { others: 1, rids: ['l', 'm', 'h'] });
  ok('UDP unveraendert (P03): zu zweit ohne l, keine Deckel, kein Bildschirm-Plan',
     !P.cam.l.active && P.cam.m.active && P.cam.h.active && P.cam.m.maxBitrate === undefined && P.screen === null, P);
  P = H.txPlan('udp', 0, { others: 3, rids: ['l', 'm', 'h'] });
  ok('UDP in der Gruppe: alle Schichten an', P.cam.l.active && P.cam.m.active && P.cam.h.active, P);
  P = H.txPlan('tcp', 0, { others: 0 });
  ok('allein: keine Kamera-Schicht (auch TCP)', !P.cam.l.active && !P.cam.m.active, P);
  P = H.txPlan('turn', 0, { others: 1, share: true });
  ok('Bildschirm teilen auf TLS: Kamera nur l, m aus', P.cam.l.active && !P.cam.m.active, P);
  P = H.txPlan('tcp', 2, { others: 4 });
  ok('Stufe 2: m aus (nur l), Bildschirm 0,4 x 900 = 360 kbit/s bei 3 fps', !P.cam.m.active && P.cam.l.active && P.screen.maxBitrate === 360000 && P.screen.maxFramerate === 3, P);
  P = H.txPlan('turn', 3, { others: 1, sh: 720 });
  ok('Stufe 3 (TLS): l 84 kbit/s, Bildschirm 150 kbit/s, 2 fps, 1,5-fach kleiner',
     P.cam.l.maxBitrate === 84000 && P.screen.maxBitrate === 150000 && P.screen.maxFramerate === 2 && P.screen.scaleResolutionDownBy === 1.5, P);
  P = H.txPlan('tcp', 1, { others: 1 });
  ok('Stufe 1: m 360 kbit/s, Bildschirm 5 fps', P.cam.m.active && P.cam.m.maxBitrate === 360000 && P.screen.maxFramerate === 5, P);
  // Hochkant: die Deckel gelten fuer die kurze Seite (wie die Apps)
  P = H.txPlan('tcp', 0, { others: 1, h: 1280, w: 720, sh: 2340, sw: 1080 });
  ok('Hochkant TCP: Kamera 720x1280 nicht verkleinert, Bildschirm 1080x2340 nicht verkleinert (kurze Seite)',
     P.cam.m.scaleResolutionDownBy === 1 && P.screen.scaleResolutionDownBy === 1, P);
  P = H.txPlan('turn', 0, { others: 1, h: 1920, w: 1080, sh: 2560, sw: 1440 });
  ok('Hochkant TLS: Kamera 1080x1920 -> 1080/540 = 2, Bildschirm 1440x2560 -> 1440/720 = 2',
     P.cam.m.scaleResolutionDownBy === 2 && P.screen.scaleResolutionDownBy === 2, P);
  P = H.txPlan('turn', 0, { others: 1, h: 1080, w: 1920 });
  ok('Quer mit Breite: kurze Seite ist die Hoehe (1080/540 = 2)', P.cam.m.scaleResolutionDownBy === 2, P);

  // Regler: Grundwert = kleinste RTT, Stau erst nach 2 Messungen
  let G = new H.TxGov('turn'), t = 0, ch = null;
  const feed = (rtt, n, step) => { let last = null; for (let i = 0; i < n; i++) { t += step || 3000; const x = G.add(t, rtt); if (x) last = x; } return last; };
  feed(160, 5);
  ok('ruhig bei 160 ms: Stufe 0, Grundwert 160', G.level === 0 && G.base === 160, G);
  ch = feed(330, 1);
  ok('eine Messung 330 ms (170 ueber): noch keine Stufe (eine Messung reicht nicht)', ch === null && G.level === 0, G);
  ch = feed(330, 1);
  ok('zweite Messung in Folge: Stufe 1 (Ereignis L0>L1 mit rtt/base)', ch && ch.from === 0 && ch.to === 1 && ch.rtt === 330 && ch.base === 160 && G.level === 1, ch);
  ch = feed(330, 1);
  ok('weiter Stau, aber < 6 s seit dem Schritt: bleibt Stufe 1', G.level === 1, G);
  ch = feed(330, 1);
  ok('nach 6 s weiter Stau: Stufe 2', G.level === 2, G);
  feed(330, 10);
  ok('hoechstens Stufe 3', G.level === 3, G);
  // Jitter um den Grundwert ist kein Stau: 160 -> 260 (100 ms ueber, < 120)
  let G2 = new H.TxGov('tcp'); t = 0; G = G2;
  feed(160, 2); feed(260, 6);
  ok('100 ms ueber dem Grundwert (unter 120 ms): kein Stau', G2.level === 0, G2);
  // kleine Grundwerte: 20 -> 150 ist 130 ms ueber und > 50 % -> Stau
  G = new H.TxGov('tcp'); t = 0; feed(20, 2); feed(150, 2);
  ok('kleiner Grundwert 20 ms, RTT 150 ms: Stau (130 ms und > 50 %)', G.level === 1, G);
  // Riesen-Stau (Bildschirm ueber TLS, RTT 5 s): sofort
  G = new H.TxGov('turn'); t = 0; feed(200, 2);
  ch = feed(5400, 1);
  ok('RTT 5,4 s: sofort eine Stufe (ohne zweite Messung)', ch && ch.to === 1, ch);
  // Erholung: erst nach 15 s frei, eine Stufe je 15 s
  G = new H.TxGov('tcp'); t = 0; feed(100, 2); feed(400, 2);   // Stufe 1
  ok('Erholung Ausgang: Stufe 1', G.level === 1, G);
  feed(100, 4);   // 12 s frei
  ok('12 s frei: noch Stufe 1', G.level === 1, G);
  feed(100, 2);   // 18 s frei
  ok('15 s frei: zurueck auf Stufe 0', G.level === 0, G);
  // Fehlversuch: Stau kurz nach dem Schritt nach oben -> Wartezeit verdoppelt
  feed(400, 2);
  ok('Stau 6 s nach dem Schritt nach oben: wieder Stufe 1, Wartezeit 30 s', G.level === 1 && G.upWait === 30000, G);
  feed(100, 6);   // 18 s
  ok('nach 18 s frei noch Stufe 1 (Wartezeit 30 s)', G.level === 1, G);
  feed(100, 5);   // 33 s
  ok('nach 30 s frei: Stufe 0', G.level === 0, G);
  // dazwischen (60..120 ms ueber): weder Stau noch frei -> Erholung beginnt neu
  G = new H.TxGov('tcp'); t = 0; feed(100, 2); feed(400, 2); feed(100, 4); feed(190, 1); feed(100, 4);
  ok('Zwischenwert setzt die Erholungszeit zurueck (12 s + Zwischenwert + 12 s: noch Stufe 1)', G.level === 1, G);
  // Grundwert-Fenster (Pruefung A1, wie die Apps): kleinste RTT der letzten 2 min in Eimern zu 10 s
  ok('Fenster 120 s, Eimer 10 s', H.K.TX_BASE_WIN === 120000 && H.K.TX_BASE_BUCKET === 10000);
  G = new H.TxGov('tcp'); t = 0; feed(20, 4); feed(180, 3);
  ok('Routenwechsel 20 -> 180 ms sieht zuerst wie Stau aus', G.level >= 1, G);
  let back = null;
  for (let i = 0; i < 100; i++) { t += 3000; G.add(t, 180); if (back === null && G.base === 180) back = t - 12000; }
  ok(`Grundwert folgt der neuen Route nach ${back / 1000} s (<= 130 s)`, back !== null && back <= 130000, G);
  ok('nach 5 min auf der neuen Route: Grundwert 180, Stufe 0 (bisher: bliebe auf 3)', G.base === 180 && G.level === 0, G);
  G = new H.TxGov('tcp'); t = 0; feed(100, 2); feed(400, 2);
  ok('Zwischenband Ausgang: Stufe 1', G.level === 1, G);
  feed(190, 30);   // 90 s im Band 60..120 ueber dem alten Grundwert
  ok('Zwischenband innerhalb des Fensters: Stufe bleibt 1', G.level === 1 && G.base === 100, G);
  feed(190, 30);   // nach > 2 min: Grundwert 190, frei
  ok('Zwischenband haengt nicht fuer immer: Grundwert 190, Stufe 0', G.level === 0 && G.base === 190, G);
  G = new H.TxGov('turn'); t = 0; feed(150, 2); feed(200, 1); feed(150, 1); feed(170, 20);
  ok('60 s spaeter: das Minimum 150 liegt noch im Fenster', G.base === 150, G);
  feed(170, 30);
  ok('nach > 2 min ohne 150: Grundwert 170', G.base === 170, G);
  // Eimergrenze: ein Eimer zaehlt, solange ein Teil von ihm im Fenster liegt
  G = new H.TxGov('tcp');
  G.add(5000, 50); G.add(129000, 80);
  ok('Eimer 0..10 s zaehlt bei t = 129 s noch (Teil im Fenster)', G.base === 50, G);
  G.add(130000, 80);
  ok('bei t = 130 s ganz aelter als 120 s: faellt weg', G.base === 80, G);
  // UDP und fehlende Messungen
  G = new H.TxGov('udp'); t = 0; feed(100, 2); feed(5000, 4);
  ok('UDP: Regler aus (GCC regelt), Stufe bleibt 0', G.level === 0, G);
  G = new H.TxGov('tcp'); t = 0;
  ok('keine RTT (null, 0, NaN): nichts', G.add(1000, null) === null && G.add(2000, 0) === null && G.add(3000, NaN) === null && G.level === 0);
}

// --- Horn-Fix: Wiederaufbau nach Knotenverlust (Backoff, Retry-After, 2-min-Frist, nie den einzigen Knoten meiden) -------
{
  const W = new H.Reconnect();
  ok('erster Verlust einer stabilen Verbindung: sofort versuchen', W.lost(0) === true && W.active());
  const waits = [];
  for (let i = 0; i < 6; i++) waits.push(W.fail(1000 * i, 0, 0.5).wait);
  ok(`Backoff 1/2/4/8/15/15 s ohne Zufall (${waits})`, waits.join() === '1000,2000,4000,8000,15000,15000');
  const W2 = new H.Reconnect(); W2.lost(0);
  const lo = W2.fail(0, 0, 0).wait, W3 = new H.Reconnect(); W3.lost(0);
  const hi = W3.fail(0, 0, 0.999999).wait;
  ok(`Zufall +-20 %: 1 s -> ${lo}..${hi} ms`, lo === 800 && hi === 1200);
  const W4 = new H.Reconnect(); W4.lost(0);
  ok('Retry-After (429) hat Vorrang vor kurzem Backoff', W4.fail(0, 7000, 0.5).wait === 7000);
  ok('Fehler-Objekt -> Retry-After in ms (Body retry_after), ohne Angabe 5 s, andere Status 0',
     H.retryAfterMs({ status: 429, data: { retry_after: 12 } }) === 12000 && H.retryAfterMs({ status: 429 }) === 5000
     && H.retryAfterMs({ status: 409, data: { retry_after: 3 } }) === 0 && H.retryAfterMs(null) === 0);
  const W5 = new H.Reconnect(); W5.lost(0);
  let t = 0, d, n = 0, dir = [];
  while (!(d = W5.fail(t, 0, 0.5)).giveUp && n < 100) {
    if (d.direct) { dir.push(t); if (dir.length === 1) W5.directRefused('node_ready'); else W5.directRefused('limit'); continue; }
    t += d.wait; n++;
  }
  ok(`nach 30 s direkt anfragen, abgelehnt (node_ready) erneut nach >= 15 s, nach limit nie mehr (${dir})`,
     dir.length === 2 && dir[0] >= 30000 && dir[0] < 46000 && dir[1] - dir[0] >= 15000);
  ok(`ohne Direkt-Weg: Aufgabe nach 120 s (${n} Versuche, letzter bei ${t / 1000} s)`, d.giveUp && t === 120000 && n >= 8 && n <= 14);
  const W8 = new H.Reconnect(); W8.lost(0); let t8 = 0, d8;
  while (!(d8 = W8.fail(t8, 0, 0.5)).direct && !d8.giveUp) t8 += d8.wait;
  ok(`erste Direkt-Anfrage nach ${t8 / 1000} s (>= 30 s, Backoff-Raster)`, d8.direct && t8 >= 30000 && t8 <= 45000);
  const W6 = new H.Reconnect(); W6.lost(0); W6.fail(0, 0, 0.5); W6.fail(1000, 0, 0.5);
  W6.adopted(4000);
  ok('nach dem Uebernehmen ohne Daten noch aktiv (Monitor bleibt stumm, Hinweis bleibt)', W6.active());
  W6.rx(4500);
  ok('Daten empfangen: nicht mehr aktiv', !W6.active());
  ok('Verlust < 10 s nach dem Uebernehmen: Fehlversuch (kein Sofort-Versuch)', W6.lost(9000) === false);
  ok('... und der Backoff laeuft weiter (3. Stufe 4 s)', W6.fail(9000, 0, 0.5).wait === 4000);
  W6.adopted(20000); W6.rx(20500);
  ok('Verlust >= 10 s nach dem Uebernehmen mit Daten: neue Folge, sofort', W6.lost(31000) === true && W6.fail(31000, 0, 0.5).wait === 1000);
  // 2157: Versuch scheitert schon am Netz des Geraets (Netzwechsel) - hoechstens 1 s bis zum naechsten
  const W9 = new H.Reconnect(); W9.lost(0);
  const nw = [0, 1, 2, 3].map(i => W9.fail(1000 * i, 0, 0.5, true).wait);
  ok(`Netz fehlt: hoechstens 1 s zwischen den Versuchen (${nw})`, nw.join() === '1000,1000,1000,1000');
  ok('... danach antwortet der Server mit Fehler: Backoff beginnt bei 1 s (Netzfehler zaehlen keine Stufe)', W9.fail(4000, 0, 0.5).wait === 1000
     && W9.fail(5000, 0, 0.5).wait === 2000);
  const W10 = new H.Reconnect(); W10.lost(0);
  ok('Netz fehlt, aber Retry-After vom Server: Retry-After gilt', W10.fail(0, 7000, 0.5, true).wait === 7000);
  const W11 = new H.Reconnect(); W11.lost(0); let t11 = 0, d11, n11 = 0;
  while (!(d11 = W11.fail(t11, 0, 0.5, true)).giveUp && n11 < 500) { if (d11.direct) { W11.directRefused('limit'); continue; } t11 += d11.wait; n11++; }
  ok(`Netz fehlt dauerhaft: Aufgabe weiter nach 120 s (${n11} Versuche)`, d11.giveUp && t11 === 120000);
  const W7 = new H.Reconnect(); W7.lost(0); W7.adopted(1000);
  ok('uebernommen, aber nie Daten: Verlust nach 30 s ist Fehlversuch', W7.lost(31000) === false);
  const L = [{ node: 'a' }, { node: 'b' }];
  ok('Kandidaten: andere Knoten zuerst, der verlorene als letzter', H.reconnectList(L, 'a').map(c => c.node).join() === 'b,a');
  ok('Kandidaten: nur der verlorene Knoten -> wieder dorthin (nicht meiden)', H.reconnectList([{ node: 'a' }], 'a').map(c => c.node).join() === 'a'
     && H.reconnectList([], 'a').length === 0);
}

// --- 2.5 A3: Weg ws (Tunnel der Mac-Huelle) - dieselben Faelle wie HornTunnelTests.swift / HornTunnelTest.kt -------------
{
  ok('Weg ws -> WS', H.pathName('ws') === 'WS');
  ok('TX-Werte ws = TCP (Vertrag 11)', H.K.TX.ws === H.K.TX.tcp);
  const pw = H.txPlan('ws', 0, { others: 2, h: 720, w: 1280 }), pt = H.txPlan('tcp', 0, { others: 2, h: 720, w: 1280 });
  ok('txPlan ws wie tcp (Deckel, l bleibt an)', JSON.stringify(pw) === JSON.stringify(pt) && pw.screen && pw.cam.l.active, pw);
  ok('TxGov regelt auf ws (nicht wie UDP)', new H.TxGov('ws').add(1000, 50) === null && new H.TxGov('ws').path === 'ws');
  const c = (o) => Object.assign({ node: 'n', url: 'https://x.example' }, o);
  const W = (x) => JSON.stringify(x);
  ok('ohne ws: UDP -> TCP -> TLS', W(H.ways(c({}), true)) === W({ race: ['udp'], then: ['tcp', 'turn'] }));
  ok('Tunnel-Betrieb mit UDP: UDP | Tunnel parallel', W(H.ways(c({ ws: true, tcp: false, tls: false }), true)) === W({ race: ['udp', 'ws'], then: [] }));
  ok('Tunnel-Betrieb ohne UDP: nur Tunnel', W(H.ways(c({ ws: true, tcp: false, tls: false }), false)) === W({ race: ['ws'], then: [] }));
  ok('ws neben TCP/TLS: Tunnel zuletzt', W(H.ways(c({ ws: true }), true)) === W({ race: ['udp'], then: ['tcp', 'turn', 'ws'] }));
  ok('ws neben TLS bzw. TCP', W(H.ways(c({ ws: true, tcp: false }), false)) === W({ race: [], then: ['turn', 'ws'] })
     && W(H.ways(c({ ws: true, tls: false }), false)) === W({ race: [], then: ['tcp', 'ws'] }));
  ok('ws nur als Wahrheitswert', W(H.ways(c({ ws: 'ja', tcp: false, tls: false }), false)) === W({ race: [], then: ['turn'] }));
  ok('UDP-Vorsprung kleiner als die UDP-Wartezeit', H.K.WS_HEAD_UDP > H.K.WS_HEAD_UDP_MAYBE && H.K.WS_HEAD_UDP < 2000);
  ok('UDP-Verlust: tcp, wenn angeboten, sonst ws (nur mit Huelle), sonst TLS',
     H.streamPath(c({ ws: true }), true) === 'tcp' && H.streamPath(c({ ws: true, tcp: false }), true) === 'ws'
     && H.streamPath(c({ ws: true, tcp: false }), false) === 'turn' && H.streamPath(c({ tcp: false }), true) === 'turn');
  const sdp = ['v=0', 'a=candidate:1 1 udp 2130706431 192.0.2.7 50000 typ host',
    'a=candidate:2 1 tcp 1671430143 192.0.2.7 8443 typ host tcptype passive generation 0',
    'a=candidate:3 1 tcp 1671430143 2001:db8::7 8443 typ host tcptype passive', 'a=candidate:4 1 tcp 1 192.0.2.7 9 typ host tcptype active', 'a=end'].join('\r\n');
  const b = H.bend(sdp, 50123).split('\r\n');
  ok('bend: erster passiver TCP-Kandidat -> 127.0.0.1:Port, weitere passive weg, Rest unveraendert',
     b.length === 5 && b[2] === 'a=candidate:2 1 tcp 1671430143 127.0.0.1 50123 typ host tcptype passive generation 0'
     && b[1] === sdp.split('\r\n')[1] && b[3].indexOf('tcptype active') > 0 && b[4] === 'a=end', b);
  ok('bendable: mit/ohne passiven TCP-Kandidaten', H.bendable(sdp) && !H.bendable('v=0\r\na=candidate:1 1 udp 1 192.0.2.7 5 typ host') && !H.bendable(''));
}

// --- 2.5 Y (Pruefer pruef-yg F2): Probe des schnellen UDP-Beitritts je Knoten -------------------------------------
{
  const pA = Promise.resolve({ a: { udp: 3 } }), f = { node: 'a', p: pA };
  ok('fastProbe: Probe des Beitritts gilt fuer ihren Knoten', H.fastProbe(f, 'a') === pA);
  ok('fastProbe: Wiederaufbau zu einem anderen Knoten binnen der Probezeit nimmt sie nicht (sonst UDP-Frist 0)',
     H.fastProbe(f, 'b') === null);
  ok('fastProbe: ohne laufende Probe nichts', H.fastProbe(null, 'a') === null && H.fastProbe(undefined, 'a') === null);
}

// --- Bugs-DB 2201: Rueckweg vom Tunnel-Knoten (Rahmen-Weg, kein UDP) zum Knoten mit UDP ------------------------------
// Wie calls.js hornMon: Punktzahl der laufenden Verbindung mit here:true und Weg ws, andere aus der frischen Probe; Beobachtung
// alle 30 s (HORN_CANDS_EVERY), Switcher.moved wie hornAdopt. back = H.back(Weg, Kandidat der Verbindung, anderer, Messung, true).
{
  const tun = { node: 'saga', udp: false, tcp: false, tls: false, ws: true, frames: true, load: 0 };
  const h1 = { node: 'horn-1', here: false, udp: true, tcp: true, tls: true, ws: true, frames: true, load: 0 };
  const curS = (rtts, frames) => H.score({ ok: true, rtts, udp: null }, Object.assign({}, tun, { here: true }), true, frames);
  const sT = curS([20, 20, 20], true), sH = H.score(m([20, 20, 20], 18), h1, true, true);
  ok('2201: auf dem Tunnel-Knoten (Rahmen-Weg) 20 + 15 + 30 - 25 = 40, horn-1 gleich weit mit UDP 20', sT === 40 && sH === 20, [sT, sH]);
  ok('2201: 25 %/30 ms verlangen mehr als die 20 ms Unterschied (Ursache: nie zurueck)', !H.better(sT, sH));
  const bk = typeof H.back === 'function' && H.back('ws', tun, h1, m([20, 20, 20], 18), true);
  ok('2201: Rueckweg erkannt (laufend ohne UDP, horn-1 mit UDP-Antwort)', bk === true, bk);
  ok('2201: kein Rueckweg, wenn die UDP-Probe nicht antwortet, das Geraet kein UDP kann, der Kandidat kein UDP hat oder schon UDP laeuft',
     typeof H.back === 'function' && !H.back('ws', tun, h1, m([20, 20, 20], null), true) && !H.back('ws', tun, h1, m([20, 20, 20], 18), false)
     && !H.back('ws', tun, Object.assign({}, h1, { udp: false }), m([20, 20, 20], 18), true) && !H.back('udp', h1, tun, m([20, 20, 20], 18), true)
     && !H.back('tcp', h1, Object.assign({}, h1, { node: 'horn-2' }), m([20, 20, 20], 18), true) && !H.back('ws', tun, h1, { ok: false }, true));
  // Ablauf: Rueckfall auf den Tunnel-Knoten (lost) bei T0, UDP zu horn-1 bis T0+15 s gesperrt, dann frei
  const run = (useBack, freeAt, frames, rttT, rttH) => {
    const S = new H.Switcher({ node: 'horn-1', path: 'udp', now: 0 }), T0 = 100000, moves = [];
    S.moved(T0, 'saga', 'ws', 'lost');
    let node = 'saga';
    for (let t = T0 + 30000; t <= T0 + 600000; t += 30000) {
      const udpOk = t >= T0 + freeAt, onT = node === 'saga';
      const mH = m([rttH, rttH, rttH], udpOk ? 3 : null), mT = m([rttT, rttT, rttT]);
      const cur = onT ? curS([rttT, rttT, rttT], frames) : H.score({ ok: true, rtts: [rttH, rttH, rttH], udp: 1 }, Object.assign({}, h1, { here: true }), true, frames);
      const oc = onT ? h1 : Object.assign({}, tun, { here: false }), om = onT ? mH : mT;
      const x = S.observe(t, cur, [{ node: oc.node, score: H.score(om, oc, true, frames),
                                     back: useBack && typeof H.back === 'function' && H.back(onT ? 'ws' : 'udp', onT ? tun : h1, oc, om, true) }]);
      if (x) { moves.push({ t: t - T0, to: x.to }); node = x.to; S.moved(t, node, x.to === 'saga' ? 'ws' : 'udp', 'better'); }
    }
    return moves;
  };
  const mv = run(true, 15000, true, 20, 20);
  ok(`2201: UDP frei nach 15 s -> zurueck auf horn-1 binnen 90 s (nach ${mv.length ? (mv[0].t - 15000) / 1000 : '-'} s; danach kein Flattern in 10 min)`,
     mv.length === 1 && mv[0].to === 'horn-1' && mv[0].t - 15000 <= 90000, mv);
  const mv0 = run(false, 15000, true, 20, 20);
  ok('2201 Gegenprobe (Regel wie vor dem Fix): bleibt 10 min auf dem Tunnel-Knoten', mv0.length === 0, mv0);
  ok('2201: UDP bleibt gesperrt -> bleibt auf dem Tunnel-Knoten (35 gegen 40)', run(true, 1e9, true, 20, 20).length === 0);
  const far = run(true, 15000, true, 20, 45);
  ok('2201: horn-1 deutlich weiter weg (45 gegen 20 ms) -> bleibt (wie beim Beitritt)', far.length === 0, far);
  const hul = run(true, 15000, false, 20, 20);
  ok('2201: Huelle mit Tunnel (kein Rahmen-Weg, 10 gegen 20) -> bleibt wie bisher', hul.length === 0, hul);
  const fld = run(true, 15000, true, 83, 25);
  ok('2201: Feldwerte (ws 83 ms, horn-1 25 ms) -> zurueck, einmal', fld.length === 1 && fld[0].to === 'horn-1', fld);
  // Gegenrichtung: auf horn-1 mit UDP nie per Rueckweg-Regel weg (Tunnel-Kandidat bekommt kein back)
  const S2 = new H.Switcher({ node: 'horn-1', path: 'udp', now: 0 });
  let away = null;
  for (let t2 = 0; t2 < 600000 && !away; t2 += 30000) {
    const b2 = typeof H.back === 'function' && H.back('udp', h1, tun, m([5, 5, 5]), true);
    away = S2.observe(t2, H.score({ ok: true, rtts: [20, 20, 20], udp: 1 }, Object.assign({}, h1, { here: true }), true, true),
                      [{ node: 'saga', score: H.score(m([5, 5, 5]), tun, true, true), back: b2 }]);
  }
  ok('2201: auf horn-1 (UDP) zieht ein naeherer Tunnel-Knoten (5 ms) nicht weg', away === null, away);
}

// --- 2.6 (Bugs-DB 2263): reservierte Signal-Typen dtmf/svc-join still ignorieren (tests/call_signal_reserved.json) --
{
  const fs = require('fs'), path = require('path');
  const V = JSON.parse(fs.readFileSync(path.join(__dirname, 'call_signal_reserved.json'), 'utf8'));
  ok('2263: Vektoren saga-call-reserved/v1 mit Mesh- und Knoten-Faellen, dtmf und svc-join, Kontrollfaellen',
     V.format === 'saga-call-reserved/v1' && ['mesh', 'horn'].every(c => V.cases.some(x => x.ctx === c && x.expect === 'ignore') && V.cases.some(x => x.ctx === c && x.expect === 'handle'))
     && ['dtmf', 'svc-join'].every(t => V.cases.filter(x => x.body.t === t).length >= 4), V.cases.map(x => x.name));
  for (const c of V.cases) {
    const k = H.sigKind(c.body, c.ctx), k0 = H.sigKind(c.body);
    const evaluated = k !== 'unknown';
    ok(`2263 ${c.name}: sigKind(${c.ctx}) = ${c.kind}, ${c.expect === 'ignore' ? 'still verworfen' : 'ausgewertet'} (auch ohne ctx)`,
       k === c.kind && k0 === c.kind && evaluated === (c.expect === 'handle'), { k, k0, kind: c.kind, expect: c.expect });
  }
  // Mesh-Fall: pc stimmt mit mesh_pc ueberein (der Typ entscheidet, nicht die Zuordnung)
  ok('2263: Mesh-Vektoren tragen pc = mesh_pc', V.cases.filter(x => x.ctx === 'mesh').every(x => x.body.pc === V.mesh_pc));
  // Typ ohne Text, fehlend, Array, Prototyp-Namen, bye im Knoten-Anruf (wertet hornSig nicht aus), Gross-/Kleinschreibung
  const odd = [null, undefined, 5, 'dtmf', [], [{ t: 'state' }], {}, { t: 5 }, { t: ['state'] }, { t: { t: 'state' } }, { t: 'constructor' }, { t: '__proto__' },
               { t: 'toString' }, { t: 'State' }, { t: 'dtmf ' }, { t: '' }];
  ok('2263: kaputte/fremde Bodys -> unknown (Mesh, Knoten, ohne ctx)', odd.every(b => H.sigKind(b, 'mesh') === 'unknown' && H.sigKind(b, 'horn') === 'unknown' && H.sigKind(b) === 'unknown'),
     odd.map(b => [b, H.sigKind(b, 'mesh'), H.sigKind(b, 'horn'), H.sigKind(b)]));
  ok('2263: bye nur im Mesh bekannt, fkey/fkey-ack nur im Knoten-Anruf, offer/answer/ice in beiden (Rueckfall direkt)',
     H.sigKind({ t: 'bye' }, 'mesh') === 'bye' && H.sigKind({ t: 'bye' }, 'horn') === 'unknown' && H.sigKind({ t: 'fkey' }, 'mesh') === 'unknown'
     && H.sigKind({ t: 'fkey-ack' }, 'horn') === 'fkey-ack' && ['offer', 'answer', 'ice'].every(t => H.sigKind({ t }, 'mesh') === t && H.sigKind({ t }, 'horn') === t));
  // calls.js handle() fuehrt die Mesh-Liste selbst (horn.js laedt nur im Knoten-Anruf): beide muessen gleich sein, und der
  // Waechter steht vor der ersten Auswertung (auch vor "Hierher uebernehmen" ueber state.ready/replaces)
  const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'calls.js'), 'utf8');
  const mm = src.match(/var MESH_SIG = \[([^\]]*)\];/), list = mm ? mm[1].split(',').map(x => x.trim().replace(/^'|'$/g, '')) : null;
  ok('2263: calls.js MESH_SIG = SagaHorn.SIG.mesh', list && JSON.stringify(list) === JSON.stringify(H.SIG.mesh), list);
  const hb = src.slice(src.indexOf('function handle(c, b) {'), src.indexOf('function peerTracksIn('));
  const guard = hb.indexOf("MESH_SIG.indexOf(b.t) < 0) return;");
  ok('2263: Mesh handle(): Waechter vor der ersten Auswertung von b.t', guard > 0 && guard < hb.indexOf("b.t === 'state'") && guard < hb.indexOf('b.pc'), guard);
  const hs = src.slice(src.indexOf('function hornSig(R, d) {'), src.indexOf('function hornAck('));
  const g2 = hs.indexOf("H.L.sigKind(b, 'horn')"), rest = hs.slice(g2);
  ok('2263: Knoten hornSig(): sigKind vor der Auswertung, danach nur noch kind (kein b.t)', g2 > 0 && hs.indexOf("if (kind === 'unknown') return;") > g2
     && !/b\.t\b/.test(rest) && g2 < hs.indexOf('parseFkey'), { g2, bt: (rest.match(/b\.t\b/g) || []).length });
}

// --- Bugs-DB 2429: Warteschlange in hornSig() vor geladenem H.X begrenzt (wie fuer unbekannte Absender) -------------------
{
  const vm = require('vm'), fs = require('fs'), path = require('path');
  const src = fs.readFileSync(path.join(__dirname, '..', 'static', 'calls.js'), 'utf8');
  const a = src.indexOf('var HORN_Q = '), b = src.indexOf('function hornAck(');
  const box = { legOf: () => null, openSig: () => { throw new Error('openSig ohne Absender'); } };
  let err = null;
  try { vm.runInNewContext(src.slice(a, b) + '\n;this.hornSig = hornSig; this.HORN_Q = HORN_Q;', box); } catch (e) { err = e.message; }
  ok('2429: hornQ/hornSig aus calls.js ausfuehrbar', a > 0 && b > a && !err && typeof box.hornSig === 'function', err);
  if (!err && box.hornSig) {
    const R = { horn: { X: null, q: [] } }, n = 1000;
    for (let i = 0; i < n; i++) box.hornSig(R, { seq: i, from_device: 'd' + (i % 7) });
    const q = R.horn.q;
    ok('2429: ohne H.X hoechstens 200 Signale, die neuesten bleiben (aeltere fallen heraus)',
       box.HORN_Q === 200 && q.length === 200 && q[0].seq === n - 200 && q[199].seq === n - 1, { len: q.length, first: q[0] && q[0].seq });
    const R2 = { horn: { X: {}, q: [] } };
    for (let i = 0; i < 450; i++) box.hornSig(R2, { seq: i, from_device: 'fremd' });
    ok('2429: unbekannter Absender (H.X geladen) - gleiche Grenze', R2.horn.q.length === 200 && R2.horn.q[199].seq === 449, R2.horn.q.length);
  }
}

// --- Bugs-DB 2437: 429 auf /signal - fkey/state erneut senden (gleiche Regeln wie die Apps) ----------------------------------
{
  const e429 = (d) => ({ status: 429, data: d });
  ok('2437: retry_after aus dem Body', H.rateRetryAfter(e429({ retry_after: 3 })) === 3 && H.rateRetryAfter(e429({ retry_after: 1.5 })) === 1.5);
  ok('2437: retry_after fehlt/ungueltig/kein 429 -> null', H.rateRetryAfter(e429({ error: 'x' })) === null && H.rateRetryAfter(e429({ retry_after: 'abc' })) === null
     && H.rateRetryAfter(e429({ retry_after: 0 })) === null && H.rateRetryAfter(e429(null)) === null && H.rateRetryAfter({ status: 400, data: { retry_after: 3 } }) === null
     && H.rateRetryAfter(null) === null);
  ok('2437: Wartezeit aus retry_after, 0,5-10 s geklammert', H.rateDelay(2, 0, 0) === 2000 && H.rateDelay(0.1, 0, 0) === 500 && H.rateDelay(60, 0, 0) === 10000);
  ok('2437: ohne retry_after 1/2/4 s', H.rateDelay(null, 0, 0) === 1000 && H.rateDelay(null, 1, 0) === 2000 && H.rateDelay(null, 2, 0) === 4000);
  ok('2437: Streuung bis +25 %', H.rateDelay(2, 0, 1) === 2500 && H.rateDelay(2, 0, -5) === 2000 && H.rateDelay(2, 0, 9) === 2500);
  ok('2437: hoechstens 3 Wiederholungen', H.RATE.MAX === 3 && H.rateDelay(1, 2, 0) !== null && H.rateDelay(1, 3, 0) === null && H.rateDelay(null, 3, 0) === null && H.rateDelay(1, -1, 0) === null);
  const fk = JSON.stringify({ t: 'fkey', n: 1 }), st = JSON.stringify({ t: 'state', mic: true });
  const rs = H.resendable({ a: fk, b: JSON.stringify({ t: 'offer' }), c: JSON.stringify({ t: 'ice' }), d: st, e: 'kein json', f: 'null' });
  ok('2437: nur fkey und state sind wiederholbar', Object.keys(rs).sort().join() === 'a,d', rs);
  const q = new H.RateQueue(), b1 = { a: fk, b: st }, t1 = q.park(b1, q.supersede(b1));
  const k2 = { a: JSON.stringify({ t: 'fkey', n: 2 }) }, t2 = q.park(k2, q.supersede(k2));
  const live = ['a', 'b'];
  ok('2437: neuerer Body derselben Art fuer dasselbe Ziel ersetzt den wartenden', JSON.stringify(Object.keys(q.due(t1, live, 'me', true))) === '["b"]'
     && JSON.parse(q.due(t2, live, 'me', true).a).n === 2);
  ok('2437: nur einmal', Object.keys(q.due(t2, live, 'me', true)).length === 0);
  const b3 = { a: st, b: st }, t3 = q.park(b3, q.supersede(b3));
  q.supersede({ a: JSON.stringify({ t: 'state', mic: false }) });
  ok('2437: frische Sendung derselben Art verdraengt wartende aeltere', Object.keys(q.due(t3, live, 'me', true)).join() === 'b');
  const k5 = { a: JSON.stringify({ t: 'fkey', n: 3 }) }, t5a = q.park(k5, q.supersede(k5));
  q.supersede({ a: JSON.stringify({ t: 'fkey-ack', n: 1, s: 'x', ok: true }) });
  q.supersede({ a: st });
  ok('2437: fkey-ack/state an dasselbe Ziel verdraengen das wartende fkey nicht', JSON.parse(q.due(t5a, live, 'me', true).a || 'null').n === 3);
  const old = { a: fk, b: fk }, s1 = q.supersede(old);
  q.supersede({ a: JSON.stringify({ t: 'fkey', n: 2 }) });                         // neuere Sendung an a, kommt an
  const t7 = q.park(old, s1);                                                      // erst jetzt 429 fuer die alte
  ok('2437: spaete 429 stellt den alten Schluessel nicht ueber den neueren', Object.keys(q.due(t7, live, 'me', true)).join() === 'b');
  const k4 = { a: fk, gone: fk, me: fk }, t4 = q.park(k4, q.supersede(k4));
  ok('2437: Ziel nicht mehr in der Liste und eigenes Geraet fallen weg', Object.keys(q.due(t4, ['a', 'me'], 'me', true)).join() === 'a');
  const t5 = q.park({ a: fk }, q.supersede({ a: fk }));
  ok('2437: Anruf beendet -> nichts', Object.keys(q.due(t5, live, 'me', false)).length === 0);
  const t6 = q.park({ a: fk }, q.supersede({ a: fk })); q.clear();
  ok('2437: clear', Object.keys(q.due(t6, live, 'me', true)).length === 0);
  const t8 = q.park({ a: JSON.stringify({ t: 'offer' }) }, 0);
  ok('2437: nur fkey/state werden zurueckgestellt', Object.keys(q.due(t8, live, 'me', true)).length === 0);
}

console.log(`\nHORN-LOGIK ${res.filter(Boolean).length}/${res.length}` + (res.every(Boolean) ? ' - ALLES GRUEN' : ' - FEHLER'));
process.exit(res.every(Boolean) ? 0 : 1);
