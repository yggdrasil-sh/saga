// 2.6 (Bugs-DB 2433): Web-Mesh (static/calls.js sigRoute/incoming) ohne Browser - ein Signal eines bekannten Geraets ohne
// Verbindung legt erst bei einem Angebot eine Verbindung an. Eingeschleuste dtmf/svc-join (und unbekannte Typen) vor dem
// Angebot erzeugen keine Verbindung und verfallen still; fruehe Mesh-Signale (ice, state) warten und gehen nach dem
// Angebot in Reihenfolge an die neue Verbindung; Signale, die waehrend der Pruefung eintreffen, gehen nicht verloren;
// ein nicht pruefbares Signal fuehrt wie bisher zur Sicherheitsmeldung, ohne Verbindung.
// Die echten Funktionen (newLink, linkOf, live, sigRoute, incoming, sigList, MESH_SIG) laufen im vm; Netz, Schluessel und
// Entschluesselung sind Attrappen.
//   node tests/anruf_vorangebot_logik.js        (CALLS_JS=<pfad> fuer eine Gegenprobe mit einem anderen Stand)
'use strict';
const fs = require('fs'), path = require('path'), vm = require('vm');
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
  code = [cut('var SHARED = [', 'function each('), cut('var MESH_SIG = [', 'function handle('), cut('function sigRoute(R, d) {', '// --- Anrufen'),
          cut('function incoming(R, dev) {', 'function acceptOffer(')].join('\n');
} catch (e) { ok('Ausschnitte aus calls.js', false, e.message); }

// Attrappen. Ein Signal d traegt seinen Klartext in d.body (null = Signatur/Schluessel passt nicht)
function world() {
  const log = { handled: [], sec: 0, drops: 0, toasts: [] };
  const box = {
    C: null, log,
    HK: { toast: m => log.toasts.push(m) }, T: s => s, q: s => s,
    myDev: () => ({ id: 'A1' }), myCaps: () => ['multi'],
    newCall: o => Object.assign({ peerDevs: {}, gone: false, pc: null, established: false }, o),
    legOf: (R, dev) => (R.legs || []).find(x => x.device === dev) || null,
    personOf: x => ({ name: x.name }),
    rosterIn: () => {}, api: () => Promise.reject(new Error('kein Netz im Test')),
    peerKeys: L => Promise.resolve().then(() => { L.peerDevs = { B1: { sign_pk: 'x' } }; }),
    openSig: (L, d) => new Promise(r => setTimeout(() => r(d.body ? Object.assign({ _from: d.from_device }, d.body) : null), 5)),
    handle: (L, b) => log.handled.push({ L, t: b && b.t }),
    dropLink: L => { L.gone = true; log.drops++; },
    securityFail: L => { log.sec++; box.dropLink(L); },
    hornSig: () => { throw new Error('kein Knoten-Anruf'); },
  };
  vm.runInNewContext(code + '\n;this.sigRoute = sigRoute; this.linkOf = linkOf;', box);
  const R = { id: 'c1', ready: true, done: false, gone: false, links: {}, pend: {}, legs: [{ device: 'B1', name: 'B' }], kind: 'group' };
  box.C = R;
  let seq = 0;
  const sig = body => box.sigRoute(R, { seq: ++seq, from_device: 'B1', to_device: 'A1', sealed: 'x', body });
  return { box, R, log, sig };
}
const settle = () => new Promise(r => setTimeout(r, 60));

(async () => {
  if (!code) return;
  // 1. eingeschleustes svc-join vor dem Angebot
  {
    const { R, log, sig } = world();
    sig({ t: 'svc-join', pc: 'A1:B1', ready: true, replaces: 'A1', mic: true });
    await settle();
    ok('svc-join vor dem Angebot: keine Verbindung, nichts ausgewertet, nichts gemerkt',
       !R.links.B1 && log.handled.length === 0 && !(R.pre && R.pre.B1) && !(R.pend.B1 && R.pend.B1.length) && !log.toasts.length && !log.sec,
       { links: Object.keys(R.links), handled: log.handled.map(h => h.t), pre: R.pre });
    sig({ t: 'dtmf', d: '5' }); sig({ t: 'Offer' }); sig({ t: ['offer'] }); sig({ x: 1 });
    await settle(); await settle();
    ok('dtmf, falsch geschriebene/fehlende Typen: weiterhin keine Verbindung', !R.links.B1 && log.handled.length === 0,
       { links: Object.keys(R.links), handled: log.handled.map(h => h.t) });
    sig({ t: 'offer', sdp: 'v=0', fp: [] });
    await settle();
    const L = R.links.B1;
    ok('danach das Angebot: Verbindung angelegt (Rolle callee), nur das Angebot ausgewertet',
       !!L && L.role === 'callee' && L.peerDevice === 'B1' && log.handled.map(h => h.t).join() === 'offer' && log.handled[0].L === L,
       log.handled.map(h => h.t));
  }
  // 2. fruehe ice/state vor dem Angebot gehen nicht verloren (Reihenfolge bleibt), svc-join dazwischen verfaellt
  {
    const { R, log, sig } = world();
    sig({ t: 'ice', c: [{ candidate: 'candidate:1' }] });
    await settle();
    ok('ice vor dem Angebot: keine Verbindung, wartet in R.pre', !R.links.B1 && (R.pre || {}).B1 && R.pre.B1.length === 1 && !log.handled.length);
    sig({ t: 'svc-join' }); sig({ t: 'state', mic: false });
    await settle(); await settle();
    ok('state dazu, svc-join verfaellt: weiter ohne Verbindung', !R.links.B1 && ((R.pre || {}).B1 || []).map(b => b.t).join() === 'ice,state', R.pre);
    sig({ t: 'offer', sdp: 'v=0', fp: [] }); sig({ t: 'ice', c: [{ candidate: 'candidate:2' }] });
    await settle(); await settle();
    ok('Angebot: Verbindung, ice/state/offer in Reihenfolge, spaeteres ice direkt an die Verbindung, R.pre leer',
       !!R.links.B1 && log.handled.map(h => h.t).join() === 'ice,state,offer,ice' && log.handled.every(h => h.L === R.links.B1) && !(R.pre || {}).B1,
       log.handled.map(h => h.t));
  }
  // 3. Angebot trifft ein, waehrend die erste Pruefung (svc-join) noch laeuft - darf nicht im Puffer haengen bleiben
  {
    const { R, log, sig } = world();
    sig({ t: 'svc-join' });
    await new Promise(r => setTimeout(r, 1));            // Schluessel geholt, Oeffnen laeuft (pend schon geleert)
    sig({ t: 'offer', sdp: 'v=0', fp: [] });
    await settle(); await settle();
    ok('Angebot waehrend der Pruefung: zweiter Lauf legt die Verbindung an', !!R.links.B1 && log.handled.map(h => h.t).join() === 'offer'
       && !(R.pend.B1 && R.pend.B1.length), { links: Object.keys(R.links), handled: log.handled.map(h => h.t) });
  }
  // 4. svc-join und Angebot im selben Schub
  {
    const { R, log, sig } = world();
    sig({ t: 'svc-join' }); sig({ t: 'dtmf', d: '1' }); sig({ t: 'offer', sdp: 'v=0', fp: [] });
    await settle(); await settle();
    ok('svc-join + dtmf + Angebot zusammen: eine Verbindung, nur das Angebot ausgewertet', !!R.links.B1 && log.handled.map(h => h.t).join() === 'offer',
       log.handled.map(h => h.t));
  }
  // 5. nicht pruefbares Signal vor dem Angebot: Sicherheitsmeldung wie bisher, aber keine Verbindung im Raum
  {
    const { R, log, sig } = world();
    sig(null);
    await settle();
    ok('nicht pruefbares Signal: securityFail, keine Verbindung im Raum, nichts ausgewertet', log.sec === 1 && !R.links.B1 && !log.handled.length,
       { sec: log.sec, links: Object.keys(R.links) });
  }
  // 6. Geraet nicht in der Liste des Anrufs: nichts
  {
    const { R, log, box } = world();
    box.sigRoute(R, { seq: 1, from_device: 'Z9', to_device: 'A1', sealed: 'x', body: { t: 'offer' } });
    await settle();
    ok('fremdes Geraet (nicht in der Liste): keine Verbindung', !R.links.Z9 && !log.handled.length);
  }
})().catch(e => ok('Ablauf', false, e && e.stack)).then(() => {
  console.log(`\nANRUF-VORANGEBOT ${res.filter(Boolean).length}/${res.length}` + (res.length && res.every(Boolean) ? ' - ALLES GRUEN' : ' - FEHLER'));
  process.exit(res.length && res.every(Boolean) ? 0 : 1);
});
