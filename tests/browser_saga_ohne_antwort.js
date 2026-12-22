// Bugs-DB 2540 - Ort "Saga": scheitert das Modell ohne ein Stueck Antwort, bleibt der Text der Person erhalten:
// Blase + Fehler im Verlauf, Text wieder im Eingabefeld (erneut senden), nach dem Neuladen "Ohne Antwort" an der Frage.
// Nach einer Teilantwort bleibt das Feld leer und die Frage unmarkiert.
// 4289: in einem anderen Reiter geleert - die offene Auftragskarte bleibt.
// Richtet sich selbst ein: tests/kollegin_einwilligung.py --browser-setup/--browser-teardown, Fake-Modell tests/fakeai.py
// ("fake-500" = Fehler ohne Antwort, "fake-hang" mit Zeitlimit 5 s = Fehler nach Teilantwort).
// Env: SAGA_BASE, BASE_URL (Saga-Domain), HK_FAKEAI_PORT (Standard 8955), PY (python).
const PWL = require(process.env.PLAYWRIGHT || 'playwright');
const FF = process.env.BR === 'firefox', chromium = FF ? PWL.firefox : PWL.chromium;
const { execFileSync, spawn } = require('child_process');
const path = require('path');
const E = Object.assign({}, process.env, { HK_FAKEAI_PORT: process.env.HK_FAKEAI_PORT || '8955' });
const BASE = E.SAGA_BASE || 'http://127.0.0.1:8950';
const PORT = E.HK_FAKEAI_PORT; const PY = E.PY || 'python';
const HERE = __dirname;
const R = []; const ok = (n, c, x) => { R.push([n, !!c]); console.log((c ? 'OK  ' : 'FAIL') + ' ' + n + (c ? '' : ' ' + JSON.stringify(x === undefined ? '' : x).slice(0, 700))); };
const errs = [];
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const until = async (fn, ms) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { const v = await fn(); if (v) return v; await sleep(150); } return null; };
const py = (...a) => JSON.parse(execFileSync(PY, [path.join(HERE, 'kollegin_einwilligung.py'), ...a], { env: E, encoding: 'utf8' }).trim().split('\n').pop());
const setai = (kw) => execFileSync(PY, ['-c', 'import sys; sys.path.insert(0, sys.argv[1]); import kollegin_einwilligung as k; k.setai(wait=True, ' + kw + ')', HERE],
  { env: E, encoding: 'utf8' });
const api = (p, m, u, b) => p.evaluate(([m, u, b]) => fetch(u, { method: m, credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-Saga': '1' },
  body: b ? JSON.stringify(b) : undefined }).then(r => r.text().then(t => { let d = null; try { d = JSON.parse(t); } catch (e) { d = t; } return { s: r.status, d }; })), [m, u, b]);
const STATE = () => {                                  // nur was wirklich zu sehen ist (nicht bloss im DOM steht)
  const da = (x) => x.getClientRects().length > 0;
  const mes = [].slice.call(document.querySelectorAll('#sg-feed .sg-me')).filter(da);
  return { val: document.getElementById('sg-ta').value, busy: !document.getElementById('sg-stop').hidden,
    errs: [].slice.call(document.querySelectorAll('#sg-feed .sg-err')).filter(da).length,
    folge: [].slice.call(document.querySelectorAll('#sg-feed > *')).filter(da).map(x => x.classList.contains('sg-me') ? 'F:' + x.querySelector('.sg-me-t').textContent
      : x.id === 'sg-empty' ? 'leer' : x.querySelector('.sg-err') ? 'Fehler' : x.classList.contains('sg-live') ? 'läuft' : 'A').join(' | '),
    mine: mes.map(m => ({ t: (m.querySelector('.sg-me-t') || {}).textContent, mark: (m.querySelector('.sg-me-shared') || {}).textContent || '' })) };
};

(async () => {
  const fk = spawn(PY, [path.join(HERE, 'fakeai.py'), PORT], { stdio: 'ignore' });
  let br = null;
  try {                                                // 4255: auch Einrichtung und Browserstart - sonst bleiben Attrappe und Konten stehen
    await sleep(800);
    const cfg = py('--browser-setup');
    setai("model='fake-500'");
    br = await chromium.launch(!FF && E.PW_CHANNEL ? { channel: E.PW_CHANNEL } : {});
    const ctx = await br.newContext({ viewport: { width: 1280, height: 900 }, locale: 'de-DE' });
    const p = await ctx.newPage(); p.on('pageerror', e => { errs.push(e.message); console.log('[err]', e.message); });
    await p.goto(BASE + '/login'); await p.fill('input[name=username]', cfg.a); await p.fill('input[name=password]', cfg.pw);
    await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
    await api(p, 'PUT', '/api/account/lang', { lang: 'de' });
    await api(p, 'POST', '/api/first-steps', { answer: 'no' });
    const st = await api(p, 'GET', '/api/ai/status');
    if (st.d && st.d.intro && (!st.d.consent || st.d.consent.state !== 'granted'))
      await api(p, 'POST', '/api/ai/consent', { answer: 'no_ideas', version: st.d.intro.version, host: st.d.intro.host });
    const open = async () => { await p.goto(BASE + '/saga');
      await until(() => p.evaluate(() => !document.getElementById('sg-ask').hidden && document.getElementById('sg-keep').textContent !== ''), 10000); };
    const ask = async (q) => { await p.fill('#sg-ta', q); await p.press('#sg-ta', 'Enter');
      await until(() => p.evaluate(() => document.getElementById('sg-stop').hidden && document.querySelectorAll('#sg-feed .sg-err').length > 0), 20000); };
    await open();
    await ask('Wann ist der Elternabend?');
    let s = await p.evaluate(STATE);
    ok('2540: Fehler ohne Antwort - Frage bleibt im Verlauf, Fehler sichtbar', s.errs === 1 && s.mine.length === 1 && s.mine[0].t === 'Wann ist der Elternabend?', s);
    ok('2540: Text steht wieder im Eingabefeld', s.val === 'Wann ist der Elternabend?', s);
    await open();
    s = await p.evaluate(STATE);
    ok('2540: nach dem Neuladen „Ohne Antwort“ an der Frage', s.mine.length === 1 && s.mine[0].mark === 'Ohne Antwort', s);
    const FS = () => ['.sg-me-t', '.sg-me-shared'].map(q => parseFloat(getComputedStyle(document.querySelector('#sg-feed ' + q)).fontSize));
    const f1 = await p.evaluate(FS);
    await p.evaluate(() => { document.documentElement.style.fontSize = '200%'; });
    const f2 = await p.evaluate(FS);
    ok('4255: große Schrift - die Frage wächst mit und bleibt größer als „Ohne Antwort“', f1[0] === 15 && f2[0] === 30 && f2[0] > f2[1], [f1, f2]);
    await p.setViewportSize({ width: 390, height: 844 }); await sleep(500);
    const breit = await p.evaluate(() => { const w = document.documentElement.clientWidth;
      return { over: document.documentElement.scrollWidth - w, wer: [...document.querySelectorAll('main.sg *')].filter(x => x.getClientRects().length && x.getBoundingClientRect().right > w + 1)
        .map(x => x.tagName + '#' + x.id + '.' + String(x.className)).slice(0, 12) }; });
    ok('4255: 390 px mit 200 % Schrift - nichts ragt rechts hinaus', breit.over <= 0 && !breit.wer.length, breit);
    await p.setViewportSize({ width: 1280, height: 900 });
    setai("model='fake-hang', timeout=5");
    await ask('Und das Fest?');
    s = await p.evaluate(STATE);
    ok('2540: Fehler nach Teilantwort - Eingabefeld bleibt leer', s.errs === 1 && s.val === '', s);
    await open();
    s = await p.evaluate(STATE);
    ok('2540: Frage mit Teilantwort ist nicht markiert', s.mine.length === 2 && s.mine[1].t === 'Und das Fest?' && s.mine[1].mark === '', s);
    // Codex: der Verlauf laedt langsam und zeichnet nach dem Absenden neu - der Text kommt trotzdem zurueck
    let los1, los2; const w1 = new Promise(r => { los1 = r; }), w2 = new Promise(r => { los2 = r; });
    const lahm = (rt) => rt.request().method() === 'POST' ? w2.then(() => rt.abort()) : w1.then(() => rt.continue());
    await p.route('**/api/ai/thread', lahm);
    await p.goto(BASE + '/saga');
    if (await until(() => p.evaluate(() => { const t = document.getElementById('sg-ta'); return !!t && t.offsetParent !== null && !document.getElementById('sg-ask').hidden; }), 8000)) {
      await p.fill('#sg-ta', 'Sehr früh gefragt'); await p.press('#sg-ta', 'Enter');
      await until(() => p.evaluate(() => !document.getElementById('sg-stop').hidden), 5000);
      await p.evaluate(() => { document.querySelector('#sg-feed .sg-live').id = 'alt-karte'; });
      s = await p.evaluate(STATE);
      ok('4255: … Frage und „denkt nach“ sind schon vor dem Verlauf zu sehen', s.folge === 'F:Sehr früh gefragt | läuft', s);
      los1(); const neu = await until(() => p.evaluate(() => document.getElementById('sg-keep').textContent !== ''), 8000);
      los2(); await until(() => p.evaluate(() => document.getElementById('sg-stop').hidden), 8000);
      s = await p.evaluate(STATE);
      ok('2540: Verlauf kommt nach dem Absenden - Text steht nach dem Fehler wieder im Feld', neu && s.val === 'Sehr früh gefragt', [neu, s]);
      ok('4255: … die Karte mit dem Fehler bleibt unter dem Verlauf stehen', s.errs === 1 && s.mine.length === 3 && s.mine[2].t === 'Sehr früh gefragt'
        && await p.evaluate(() => { const l = document.getElementById('alt-karte'); return !!l && l === document.getElementById('sg-feed').lastElementChild && l.getClientRects().length > 0 && !!l.querySelector('.sg-err'); }), s);
    } else ok('2540: Eingabe vor dem Laden des Verlaufs benutzbar', false);
    await p.unroute('**/api/ai/thread', lahm);
    // 4255: gefragt, waehrend der Verlauf noch laedt. "vorher": der Server las den Verlauf VOR der Frage (nur die Antwort
    // haengt), "nachher": erst danach (Frage und Antwort sind schon drin). Geprueft wird die sichtbare Reihenfolge.
    const zu = () => { let auf; const tor = new Promise(r => { auf = r; }); return [tor, auf]; };
    const bereit = () => until(() => p.evaluate(() => { const t = document.getElementById('sg-ta'); return !!t && t.offsetParent !== null && !document.getElementById('sg-ask').hidden; }), 8000);
    const fertig = () => until(() => p.evaluate(() => document.getElementById('sg-stop').hidden), 15000);
    const verlaufDa = () => until(() => p.evaluate(() => !document.getElementById('sg-keep').hidden && document.getElementById('sg-keep').textContent !== ''), 8000);
    const frag = async (q) => { await p.fill('#sg-ta', q); await p.press('#sg-ta', 'Enter'); await until(() => p.evaluate(() => !document.getElementById('sg-stop').hidden), 3000); };
    const leeren = () => api(p, 'DELETE', '/api/ai/thread');
    const extern = (q) => p.evaluate((q) => fetch('/api/ai/thread', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-Saga': '1' }, body: JSON.stringify({ q }) }).then(r => r.text()), q);
    const frueh = async (art, tun, start) => {           // -> [Folge vor dem Verlauf, Folge danach]
      const [tor, auf] = zu(); let gelesen; const da = new Promise(r => { gelesen = r; });
      const halt = async (rt) => { if (rt.request().method() !== 'GET') return rt.fallback();
        if (art === 'vorher') { const a = await rt.fetch(); gelesen(); await tor; return rt.fulfill({ response: a }); }
        gelesen(); await tor; return rt.continue(); };
      await p.route('**/api/ai/thread', halt);
      if (start) await start(); else { await p.goto(BASE + '/saga'); await bereit(); }
      await da; await tun();
      const v = (await p.evaluate(STATE)).folge;
      auf(); await verlaufDa(); await sleep(200);
      const n = (await p.evaluate(STATE)).folge;
      await p.unroute('**/api/ai/thread', halt);
      return [v, n];
    };
    const soll = (name, ist, vor, nach) => ok('4255: ' + name, ist[0] === vor && ist[1] === nach, ist);
    setai("model='fake-nichts', timeout=10");
    for (const art of ['vorher', 'nachher']) {
      await leeren(); await extern('Alt?');
      soll(`Verlauf ${art} gelesen - Antwort sofort sichtbar, Verlauf davor, nichts doppelt`,
        await frueh(art, async () => { await frag('Wer bringt Salat?'); await fertig(); }), 'F:Wer bringt Salat? | A', 'F:Alt? | A | F:Wer bringt Salat? | A');
      await leeren(); await extern('Alt?');
      soll(`Verlauf ${art} gelesen - dieselbe Frage wie zuletzt: beide Paare stehen da`,
        await frueh(art, async () => { await frag('Alt?'); await fertig(); }), 'F:Alt? | A', 'F:Alt? | A | F:Alt? | A');
      await leeren();
      soll(`Verlauf ${art} gelesen - zweimal dieselbe Frage vor dem Laden: genau zwei Paare`,
        await frueh(art, async () => { await frag('Doppelt?'); await fertig(); await frag('Doppelt?'); await fertig(); }), 'F:Doppelt? | A | F:Doppelt? | A', 'F:Doppelt? | A | F:Doppelt? | A');
    }
    await leeren(); await extern('Alt?');
    soll('ein zweiter Reiter fragt dazwischen - eigene Frage einmal, die andere dahinter',
      await frueh('nachher', async () => { await frag('Meine?'); await fertig(); await extern('Andere?'); }), 'F:Meine? | A', 'F:Alt? | A | F:Meine? | A | F:Andere? | A');
    {                                                  // Server hat die Antwort gespeichert, sie ist aber noch unterwegs
      await leeren();
      const [tor, auf] = zu(); let fertigDort; const dort = new Promise(r => { fertigDort = r; });
      const post = async (rt) => { if (rt.request().method() !== 'POST') return rt.fallback(); const a = await rt.fetch(); fertigDort(); await tor; return rt.fulfill({ response: a }); };
      await p.route('**/api/ai/thread', post);
      const ist = await frueh('nachher', async () => { await frag('Unterwegs?'); await dort; });
      auf(); await fertig(); ist[1] = (await p.evaluate(STATE)).folge;
      soll('Verlauf überholt die Antwort - danach steht sie genau einmal da', ist, 'F:Unterwegs? | läuft', 'F:Unterwegs? | A');
      await p.unroute('**/api/ai/thread', post);
    }
    await leeren(); await extern('Alt?');
    setai("model='fake-500'");
    for (const art of ['vorher', 'nachher']) {
      const alt = art === 'vorher' ? 'F:Alt? | A' : 'F:Alt? | A | F:Alt?';   // nachher: samt der ersten gescheiterten
      soll(`Verlauf ${art} gelesen - gescheiterte Frage, vorher schon beantwortet: Antwort bleibt, Fehler darunter`,
        await frueh(art, async () => { await frag('Alt?'); await fertig(); }), 'F:Alt? | Fehler', alt + ' | F:Alt? | Fehler');
    }
    setai("model='fake-nichts', timeout=10");
    for (const art of ['vorher', 'nachher']) {           // allererste Frage gleich nach der Kennenlernen-Karte
      await leeren(); await api(p, 'DELETE', '/api/ai/consent');
      soll(`erste Frage nach der Kennenlernen-Karte (Verlauf ${art} gelesen) - Antwort sichtbar`,
        await frueh(art, async () => { await frag('Hallo?'); await fertig(); }, async () => { await p.goto(BASE + '/saga');
          await p.getByRole('button', { name: 'Ja, ohne Ideen', exact: true }).click(); await bereit(); }), 'F:Hallo? | A', 'F:Hallo? | A');
    }
    // --- 4289: in einem anderen Reiter geleert ---------------------------------------------------------------------------
    const auftrag = async () => { if (await p.getAttribute('#sg-mode', 'aria-pressed') !== 'true') await p.click('#sg-mode');
      await p.fill('#sg-ta', 'Erinnere mich Freitag an den Pavillon'); await p.press('#sg-ta', 'Enter');
      return until(() => p.evaluate(() => !!document.querySelector('#sg-feed .sg-job .kj-plan .kj-go') && document.getElementById('sg-stop').hidden), 15000); };
    setai("model='fake-plan'");
    await leeren(); await open();
    const plan = await auftrag(); await leeren(); await p.click('#sg-mode'); await frag('Wer bringt Salat?'); await fertig();
    s = await p.evaluate(STATE);
    ok('4289: anderswo geleert, nächste Frage bekommt dieselbe Nummer - die Auftragskarte bleibt', plan && s.folge === 'F:Erinnere mich Freitag an den Pavillon | A | F:Wer bringt Salat? | A'
      && await p.evaluate(() => !!document.querySelector('#sg-feed .sg-job .kj-plan .kj-go')), [plan, s]);
    await open();
    // Codex: waehrend der Wartezeit geleert - die geloeschte Frage kommt nicht ins Eingabefeld zurueck
    let los; const warte = new Promise(r => { los = r; });
    const spaet = (rt) => rt.request().method() === 'POST' ? warte.then(() => rt.abort()) : rt.continue();
    await p.route('**/api/ai/thread', spaet);
    await p.fill('#sg-ta', 'Bitte vergessen'); await p.press('#sg-ta', 'Enter');
    await until(() => p.evaluate(() => !document.getElementById('sg-stop').hidden), 5000);
    await p.click('#sg-more'); await p.getByText('Gespräch leeren', { exact: true }).first().click();
    await p.getByRole('button', { name: 'Leeren', exact: true }).click();
    await until(() => p.evaluate(() => !document.querySelectorAll('#sg-feed .sg-me').length), 8000);
    los();
    await until(() => p.evaluate(() => document.getElementById('sg-stop').hidden), 8000);
    s = await p.evaluate(STATE);
    ok('2540: geleertes Gespräch - die Frage kommt nach dem Fehler nicht zurück', s.val === '' && !s.mine.length && !s.busy, s);
    await p.unroute('**/api/ai/thread', spaet);
    ok('keine Skriptfehler', errs.length === 0, errs);
  } catch (e) {
    ok('Ausnahme', false, String(e && e.stack || e));
  } finally {
    if (br) await br.close().catch(() => {});
    try { py('--browser-teardown'); } catch (e) { console.log('[teardown]', String(e).slice(0, 300)); }
    fk.kill();
  }
  const bad = R.filter(r => !r[1]).length;
  console.log(`== ${R.length - bad}/${R.length} OK`);
  process.exit(bad ? 1 : 0);
})();
