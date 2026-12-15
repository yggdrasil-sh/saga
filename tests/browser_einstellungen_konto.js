// Saga 3681 (UI-Rework 2/5, Scheibe 1) - die vier Konto-Bereiche der Einstellungen im neuen Muster: Profil (B1), Darstellung &
// Sprache (W2), Sicherheit (C2), Mitteilungen (W1). Je Bereich: alles, was er vorher konnte, geht weiter - Felder speichern und
// sind nach dem Neuladen wieder da, Schalter und Auswahlen wirken sofort (ohne Speicherbalken), Verwerfen, Rueckfrage bei
// Ungespeichertem; Aufbau (Karten, Zeilen, Etiketten in Worten, ein Speicherbalken fuer Textfelder).
// Was der Test-Server nicht kann (Verbindung zu anderen Saga-Servern, Gravatar, Passkeys mit einem Authenticator) kommt als
// Attrappe der Antwort (page.route): geprueft wird dort, welche Anfrage der Schalter bzw. Knopf abschickt.
//   SAGA_BASE=http://127.0.0.1:8099 SAGA_USER=konto SAGA_PASS=... [PLAYWRIGHT=...] node tests/browser_einstellungen_konto.js
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const crypto = require('crypto');
const E = process.env, BASE = E.SAGA_BASE, USER = E.SAGA_USER, PASS = E.SAGA_PASS;
if (!BASE || !USER || !PASS) { console.error('SAGA_BASE, SAGA_USER, SAGA_PASS setzen'); process.exit(2); }
let fails = 0, n = 0;
const ok = (c, m, x) => { n++; if (c) console.log('OK  ', m); else { fails++; console.log('FEHL', m, x === undefined ? '' : JSON.stringify(x)); } };
function b32(s) { const A = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567'; let bits = ''; for (const c of s.replace(/[=\s]/g, '').toUpperCase()) bits += A.indexOf(c).toString(2).padStart(5, '0'); const o = []; for (let i = 0; i + 8 <= bits.length; i += 8) o.push(parseInt(bits.slice(i, i + 8), 2)); return Buffer.from(o); }
function totp(secret) { const c = Buffer.alloc(8); c.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000))); const h = crypto.createHmac('sha1', b32(secret)).update(c).digest(); const o = h[h.length - 1] & 15; return String((h.readUInt32BE(o) & 0x7fffffff) % 1000000).padStart(6, '0'); }

(async () => {
  const b = await chromium.launch({ channel: E.PW_CHANNEL || undefined }), errs = [];
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, locale: 'de-DE', colorScheme: 'dark' });
  const p = await ctx.newPage(); p.on('pageerror', e => errs.push(String(e)));
  await p.goto(BASE + '/login'); await p.fill('input[name=username]', USER); await p.fill('input[name=password]', PASS);
  await Promise.all([p.waitForNavigation(), p.press('input[name=password]', 'Enter')]);
  const api = (m, u, body) => p.evaluate(async ([m, u, b]) => {
    const r = await fetch(u, { method: m, credentials: 'same-origin', headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: b ? JSON.stringify(b) : undefined });
    return { s: r.status, d: await r.json().catch(() => ({})) };
  }, [m, u, body]);
  const reauth = async () => { await p.waitForTimeout(500); const i = p.locator('#hk-security .mfa-confirm:not([hidden]) input'); if (await i.count()) { await i.fill(PASS); await p.click('#hk-security .mfa-confirm:not([hidden]) button:has-text("Bestätigen")'); } };
  const until = async (fn, ms) => { const t = Date.now() + (ms || 5000); for (;;) { const v = await fn(); if (v || Date.now() > t) return v; await p.waitForTimeout(100); } };
  const open = async k => { await p.goto(BASE + '/dashboard?settings=' + k); await p.waitForSelector('.hk-dialog-set'); await p.waitForTimeout(1500); };
  const bar = () => p.evaluate(() => { const s = document.querySelector('.es-savebar'); return s && !s.hidden ? s.textContent.replace(/\s+/g, ' ').trim() : ''; });
  const cardsOf = pane => p.evaluate(pane => [...document.querySelectorAll('#hk-pane-' + pane + ' .es-group')].map(g => ({ h: (g.querySelector('h4') || {}).textContent, card: !!g.querySelector('.es-card'), rows: g.querySelectorAll('.es-row').length })), pane);
  const noInline = pane => p.evaluate(pane => [...document.querySelectorAll('#hk-pane-' + pane + ' [style]')].map(x => x.className + ':' + x.getAttribute('style')).filter(s => !/--cm-h/.test(s)), pane);

  // ======================================================================================================== Profil (B1)
  const A0 = (await api('GET', '/api/account')).d;
  await open('account');
  let g = await cardsOf('account');
  ok(g.some(x => x.h === 'Profilbild' && x.card) && g.some(x => x.h === 'Name & Kontakt' && x.card && x.rows >= 3), 'Profil: Karten „Profilbild“ und „Name & Kontakt“ mit Zeilen', g);
  ok(await p.evaluate(() => /Anzeigename/.test(document.getElementById('hk-pane-account').textContent) && !!document.querySelector('#hk-pane-account input[type=email]')), 'Profil: Anzeigename und E-Mail da');
  ok((await noInline('account')).length === 0, 'Profil: keine Inline-Styles (außer dem Farbton des Platzhalter-Bilds)', await noInline('account'));
  ok(await bar() === '', 'Profil: Speicherbalken zunächst nicht da');
  const nm = p.locator('#hk-pane-account .es-fieldrow input[type=text]'), em = p.locator('#hk-pane-account .es-fieldrow input[type=email]');
  await nm.fill('Anna S.');
  ok(/Ungespeicherte Änderung/.test(await bar()) && /Anzeigename/.test(await bar()), 'Profil: Tippen zeigt den Speicherbalken („Ungespeicherte Änderung · Anzeigename“)', await bar());
  ok((await api('GET', '/api/account')).d.name === A0.name, 'Profil: nichts gespeichert, solange der Balken nicht bedient wird');
  // 3681 (Pruefung): der Balken deckt die Luecke darunter ab, fokussierte Felder scrollen ueber ihn
  const under = () => p.evaluate(() => { const b = document.querySelector('.es-savebar'), r = b.getBoundingClientRect(), e = document.elementFromPoint(r.left + r.width / 2, r.bottom + 8); const bd = document.querySelector('.hk-dlg-body.navved'), atEnd = bd.scrollHeight - bd.scrollTop - bd.clientHeight <= 1;   // am Seitenende steht der Balken im Fluss, sonst klebt er bündig unten
    return { in: window.innerHeight - r.bottom <= 1 || atEnd, gap: window.innerHeight - r.bottom, sp: parseFloat(getComputedStyle(document.querySelector('.hk-dlg-body.navved')).scrollPaddingBottom) || 0, h: r.height }; });
  let u = await under();
  ok(u.in && u.sp >= u.h, 'Profil: Balken sitzt bündig unten (keine Lücke, durch die Inhalt scheint), Seitenfuß lässt Platz für den Balken (scroll-padding)', u);
  await p.setViewportSize({ width: 390, height: 844 }); await p.waitForTimeout(300); u = await under();
  ok(u.in && u.sp >= u.h, 'Profil schmal (390 px): ebenso', u);
  await p.setViewportSize({ width: 1440, height: 1000 });
  await p.click('.es-savebar button:has-text("Verwerfen")');
  ok(await nm.inputValue() === (A0.name === A0.username ? '' : A0.name) && await bar() === '', 'Profil: Verwerfen stellt das Feld zurück, Balken weg', await nm.inputValue());
  // Pruefer 3681: jedes Feld schickt nur sich selbst (PATCH laesst Fehlendes unveraendert - kein Ueberschreiben aus einem anderen Tab)
  await nm.fill('Anna S.');
  const patches = [], onPatch = r => { if (r.method() === 'PATCH' && /\/api\/account$/.test(r.url())) patches.push(JSON.parse(r.postData() || '{}')); };
  p.on('request', onPatch);
  await p.click('.es-savebar button:has-text("Speichern")');
  ok(await until(async () => await bar() === '') && patches.length === 1 && JSON.stringify(patches[0]) === JSON.stringify({ name: 'Anna S.' }), 'Profil: Speicherbalken schickt nur das geänderte Feld (PATCH {name})', patches);
  p.off('request', onPatch);
  await em.fill('anna@sommer.example'); await nm.fill('Anna S.!');
  ok(/2 ungespeicherte Änderungen/.test(await bar()), 'Profil: zwei Felder -> „2 ungespeicherte Änderungen“', await bar());
  await nm.fill('Anna S.');
  await p.click('.es-savebar button:has-text("Speichern")');
  ok(await until(async () => await bar() === ''), 'Profil: Speichern -> Balken weg');
  ok(/Gespeichert/.test(await p.textContent('#hk-pane-account .es-card-m').catch(() => '') || await p.evaluate(() => document.getElementById('hk-pane-account').textContent)), 'Profil: „Gespeichert“ steht da');
  let A1 = (await api('GET', '/api/account')).d;
  ok(A1.name === 'Anna S.' && A1.email === 'anna@sommer.example', 'Profil: Name und E-Mail auf dem Server', { n: A1.name, e: A1.email });
  ok(await p.evaluate(() => /Anna S\./.test(document.getElementById('hk-user').textContent)), 'Profil: Name im Benutzerknopf nachgezogen');
  await open('account');
  ok(await nm.inputValue() === 'Anna S.' && await em.inputValue() === 'anna@sommer.example', 'Profil: nach dem Neuladen sind die Felder wieder da');
  // Rueckfrage bei Ungespeichertem
  await nm.fill('Anna Z.');
  await p.click('.es-home');
  ok(await until(async () => !!(await p.$('.hk-ask'))) && /verwerfen/i.test(await p.textContent('.hk-ask-t')), 'Profil: „Zurück zu Saga“ mit Ungespeichertem fragt zuerst');
  await p.click('.hk-ask button:has-text("Weiter bearbeiten")');
  ok(!(await p.$('.hk-ask')) && !!(await p.$('.hk-dialog-set')) && await nm.inputValue() === 'Anna Z.', 'Profil: „Weiter bearbeiten“ bleibt, Eingabe bleibt');
  await p.keyboard.press('Escape'); await p.waitForTimeout(300);
  ok(!!(await p.$('.hk-ask')), 'Profil: Esc fragt ebenso');
  await p.click('.hk-ask .btn-destr'); await p.waitForTimeout(600);
  ok(!(await p.$('.hk-dialog-set')), 'Profil: „Verwerfen“ schließt die Einstellungen');
  ok((await api('GET', '/api/account')).d.name === 'Anna S.', 'Profil: verworfene Eingabe wurde nicht gespeichert');
  // Oeffentlicher Name: Feld, Pruefung beim Tippen, ueber den Balken gespeichert
  await open('account');
  const pn0 = (await api('GET', '/api/account/public-name')).d;
  const pin = p.locator('#hk-pane-account .es-pubedit input'), pbtn = p.locator('#hk-pane-account .es-pubname button.btn');
  ok(await pin.isHidden() && /^@/.test(await p.textContent('#hk-pane-account .es-pubname .es-row-v')) === !!pn0.name, 'Profil: öffentlicher Name als eine Zeile (@name oder „Noch nicht festgelegt“), Feld zunächst zu');
  ok((await pbtn.textContent()).trim() === (pn0.name ? 'Ändern …' : 'Festlegen …'), 'Profil: Knopf „Festlegen …“ ohne Namen, „Ändern …“ mit Namen', await pbtn.textContent());
  ok(await p.isHidden('#hk-pane-account .es-pubname .es-row-x') && /Mehr dazu/.test(await p.textContent('#hk-pane-account .es-pubname')), 'Profil: langer Erklärtext hinter „Mehr dazu“');
  await pbtn.click();
  ok(await pin.isVisible() && await pbtn.isHidden(), 'Profil: Klick öffnet das Feld mit Live-Prüfung');
  await p.click('#hk-pane-account .es-pubedit button:has-text("Abbrechen")');
  ok(await pin.isHidden() && await pbtn.isVisible() && await bar() === '', 'Profil: Abbrechen schließt das Feld wieder');
  await pbtn.click();
  await pin.fill('anna-sommer');
  ok(await until(async () => /Frei/.test(await p.textContent('#hk-pane-account .es-pubedit').catch(() => ''))), 'Profil: öffentlicher Name wird beim Tippen geprüft („✓ Frei“)');
  ok(/Öffentlicher Name/.test(await bar()), 'Profil: öffentlicher Name sammelt sich im Speicherbalken', await bar());
  await p.click('.es-savebar button:has-text("Speichern")');
  ok(await until(async () => (await api('GET', '/api/account/public-name')).d.name === 'anna-sommer'), 'Profil: öffentlicher Name gespeichert');
  await open('account');
  ok(/@anna-sommer/.test(await p.textContent('#hk-pane-account .es-pubname')), 'Profil: nach dem Neuladen steht „@anna-sommer“');
  // Profilbild: Schalter speichern sofort (PATCH mit nur dem einen Feld), hochladen und entfernen
  const pub = p.locator('#hk-pane-account .hk-avsec .es-row:has-text("veröffentlichten") input');
  const av0 = (await api('GET', '/api/account/avatar')).d;
  await pub.click(); await p.waitForTimeout(500);
  ok((await api('GET', '/api/account/avatar')).d.public === !av0.public && await bar() === '', 'Profilbild: „auf veröffentlichten Seiten“ speichert sofort, ohne Balken');
  await open('account');
  ok(await p.locator('#hk-pane-account .hk-avsec .es-row:has-text("veröffentlichten") input').isChecked() === !av0.public, 'Profilbild: Schalter nach dem Neuladen wie gespeichert');
  await p.locator('#hk-pane-account .hk-avsec .es-row:has-text("veröffentlichten") input').click(); await p.waitForTimeout(400);
  const png = require('path').join(require('os').tmpdir(), 'saga-konto-avatar.png');
  require('fs').writeFileSync(png, Buffer.from(await p.evaluate(() => { const c = document.createElement('canvas'); c.width = 600; c.height = 400; const g = c.getContext('2d'); g.fillStyle = '#2a7'; g.fillRect(0, 0, 600, 400); return c.toDataURL('image/png').split(',')[1]; }), 'base64'));
  await p.setInputFiles('.hk-avsec input[type=file]', png);
  await p.waitForSelector('.hk-crop-stage'); await p.click('.hk-crop .btn-primary');
  ok(await until(async () => (await api('GET', '/api/account/avatar')).d.upload === true, 8000), 'Profilbild: hochladen (zuschneiden, übernehmen) speichert');
  await p.click('#hk-pane-account .hk-avsec button:has-text("Eigenes Bild entfernen")');
  ok(await until(async () => (await api('GET', '/api/account/avatar')).d.upload === false), 'Profilbild: „Eigenes Bild entfernen“ geht');
  // Attrappen: Gravatar (Einwilligung, dann PATCH {gravatar:true}) und Sichtbarkeit (PUT {directory:false}), je ohne Balken
  const sent = [];
  await p.route('**/api/account/avatar', r => {
    const m = r.request().method();
    if (m === 'GET') return r.fulfill({ json: { url: '', source: null, upload: false, gravatar: false, gravatar_enabled: true, public: false, max_mb: 5 } });
    if (m === 'PATCH') { const b = JSON.parse(r.request().postData() || '{}'); sent.push(['avatar', b]); return r.fulfill({ json: { url: '', source: null, upload: false, gravatar: !!b.gravatar, gravatar_enabled: true, public: !!b.public, max_mb: 5 } }); }
    return r.continue();
  });
  await p.route('**/api/account/federation', r => {
    if (r.request().method() === 'GET') return r.fulfill({ json: { federation: true, directory: true, handle: '~abcdefghijklmnop' } });
    const b = JSON.parse(r.request().postData() || '{}'); sent.push(['fed', b]); return r.fulfill({ json: { directory: !!b.directory } });
  });
  await open('account');
  g = await cardsOf('account');
  ok(g.some(x => x.h === 'Sichtbarkeit' && x.card), 'Profil: mit Verbindung zu anderen Servern die Karte „Sichtbarkeit“', g.map(x => x.h));
  await p.click('#hk-pane-account .hk-avsec .es-row:has-text("Gravatar") input');
  await p.waitForSelector('.hk-ask'); await p.click('.hk-ask .btn-primary'); await p.waitForTimeout(500);
  ok(JSON.stringify(sent[0]) === JSON.stringify(['avatar', { gravatar: true }]), 'Profilbild: Gravatar fragt erst (Einwilligung), dann PATCH nur mit {gravatar:true}', sent);
  await p.click('#hk-fed-dir'); await p.waitForTimeout(500);
  ok(JSON.stringify(sent[1]) === JSON.stringify(['fed', { directory: false }]) && await bar() === '', 'Sichtbarkeit: Schalter schickt sofort {directory:false}, ohne Balken', sent);
  ok(/Mehr dazu/.test(await p.textContent('#hk-pane-account .hk-fedsec')), 'Sichtbarkeit: langer Text hinter „Mehr dazu“');
  await p.unroute('**/api/account/avatar'); await p.unroute('**/api/account/federation');
  // zurueck auf den Ausgangsstand des Kontos
  await api('PATCH', '/api/account', { name: A0.name === A0.username ? '' : A0.name, email: A0.email || '' });

  // ================================================================================================ Darstellung & Sprache (W2)
  await p.evaluate(() => SagaTheme.set('auto'));
  await open('appearance');
  g = await cardsOf('appearance');
  ok(g.map(x => x.h).join() === 'Sprache,Farbschema', 'Darstellung: Gruppen Sprache, Farbschema', g.map(x => x.h));
  const tiles = () => p.evaluate(() => [...document.querySelectorAll('#hk-theme [role=radio]')].map(b => ({ t: b.textContent.trim(), on: b.getAttribute('aria-checked'), tab: b.tabIndex })));
  let T3 = await tiles();
  ok(T3.map(x => x.t).join() === 'Automatisch,Hell,Dunkel' && T3[0].on === 'true' && T3[1].on === 'false', 'Darstellung: drei Vorschaubilder Automatisch, Hell, Dunkel; Automatisch gewählt', T3);
  ok(await p.evaluate(() => document.getElementById('hk-theme').getAttribute('role') === 'radiogroup' && !!document.getElementById('hk-theme').getAttribute('aria-label')), 'Darstellung: Radiogruppe mit Namen');
  const pv = () => p.evaluate(() => {
    const c = s => getComputedStyle(document.querySelector(s)).backgroundColor;
    const r = getComputedStyle(document.documentElement);
    return { d: c('.es-theme-pv-dark .es-theme-d'), l: c('.es-theme-pv-light .es-theme-l'), ad: c('.es-theme-pv-auto .es-theme-d'), al: c('.es-theme-pv-auto .es-theme-l'), bg: r.getPropertyValue('--bg').trim(), dbg: r.getPropertyValue('--thm-d-bg').trim(), lbg: r.getPropertyValue('--thm-l-bg').trim() };
  });
  let v = await pv();
  ok(v.d === 'rgb(15, 20, 28)' && v.l === 'rgb(253, 252, 250)' && v.ad === v.d && v.al === v.l, 'Darstellung: Vorschaubilder zeigen Dunkel/Hell/je eine Hälfte (CSS aus Tokens)', v);
  await p.click('#hk-theme-light'); await p.waitForTimeout(250);
  v = await pv(); T3 = await tiles();
  ok(await p.evaluate(() => SagaTheme.get()) === 'light' && T3[1].on === 'true' && T3[0].on === 'false' && v.bg === '#fdfcfa', 'Darstellung: Klick auf Hell wirkt sofort (ohne Balken), Auswahl markiert', { T3, bg: v.bg });
  ok(v.d === 'rgb(15, 20, 28)' && v.l === 'rgb(253, 252, 250)' && v.dbg === '#0f141c' && v.lbg === '#fdfcfa', 'Darstellung: Vorschaubilder bleiben im hellen Thema gleich (Dunkel dunkel, Hell hell)', v);
  ok(await bar() === '', 'Darstellung: kein Speicherbalken');
  await p.focus('#hk-theme-light'); await p.keyboard.press('ArrowRight'); await p.waitForTimeout(200);
  v = await pv();
  ok(await p.evaluate(() => SagaTheme.get()) === 'dark' && v.bg === '#0f141c' && await p.evaluate(() => document.activeElement.id) === 'hk-theme-dark', 'Darstellung: Pfeil rechts wählt Dunkel und bewegt den Fokus', v);
  ok(await p.evaluate(() => localStorage.getItem('hk-theme')) === 'dark', 'Darstellung: Wahl gilt für diesen Browser (localStorage hk-theme)');
  await open('appearance');
  ok((await tiles())[2].on === 'true', 'Darstellung: nach dem Neuladen ist Dunkel noch gewählt');
  await p.evaluate(() => SagaTheme.set('auto'));
  // Strg+Umschalt+L aendert die Auswahl mit
  await p.keyboard.press('Escape'); await p.waitForTimeout(300);
  // Sprache: Auswahl speichert sofort und laedt neu
  await open('appearance');
  const langOpts = await p.$$eval('#hk-lang option', o => o.map(x => x.value));
  ok(langOpts.indexOf('en') > 0 && langOpts[0] === '', 'Sprache: Auswahl mit „Automatisch“ und den Sprachen', langOpts);
  await Promise.all([p.waitForNavigation({ timeout: 15000 }).catch(() => {}), p.selectOption('#hk-lang', 'en')]);
  await p.waitForSelector('#hk-lang', { timeout: 15000 }); await p.waitForTimeout(800);
  ok((await api('GET', '/api/account')).d.lang === 'en' && await p.evaluate(() => document.documentElement.lang) === 'en' && await p.inputValue('#hk-lang') === 'en', 'Sprache: Englisch gewählt, gespeichert und nach dem Neuladen in der Seite', await p.evaluate(() => document.documentElement.lang));
  ok(/Appearance|Colou?r/i.test(await p.textContent('#hk-pane-appearance')), 'Sprache: Bereich erscheint auf Englisch');
  await Promise.all([p.waitForNavigation({ timeout: 15000 }).catch(() => {}), p.selectOption('#hk-lang', '')]);
  await p.waitForSelector('#hk-lang', { timeout: 15000 }); await p.waitForTimeout(500);
  ok((await api('GET', '/api/account')).d.lang === '' && await p.inputValue('#hk-lang') === '', 'Sprache: zurück auf Automatisch');

  // ======================================================================================================== Sicherheit (C2)
  await open('security');
  g = await cardsOf('security');
  ok(g.map(x => x.h).join() === 'Anmelden,Zweiter Faktor', 'Sicherheit: Karten Anmelden, Zweiter Faktor (Statuskarte darüber)', g.map(x => x.h));
  const settle = () => p.waitForSelector('#hk-pane-security .mfa-totp', { timeout: 10000 }).then(() => p.waitForTimeout(300)).catch(() => {});
  const stat = () => p.evaluate(() => { const s = document.querySelector('#hk-pane-security .es-status'); return s && { cls: s.className, t: s.querySelector('.es-status-t').textContent.replace(/\s+/g, ' ').trim(), tag: s.querySelector('.es-tag').className, d: s.querySelector('.mfa-state').textContent }; });
  let S0 = await stat();
  ok(S0 && /es-status-off/.test(S0.cls) && /es-tag-off/.test(S0.tag) && /Zweiter Faktor aus/.test(S0.t), 'Sicherheit: Statuskarte ohne zweiten Faktor mit Etikett „Zweiter Faktor aus“', S0);
  ok(await p.evaluate(() => { const s = document.querySelector('#hk-pane-security .es-status'), h = document.querySelector('#hk-pane-security .es-group'); return !!s && !!(s.compareDocumentPosition(h) & Node.DOCUMENT_POSITION_FOLLOWING); }), 'Sicherheit: Statuskarte steht oben');
  // Passwort: Zeile mit "Aendern ...", Felder klappen auf
  ok(await p.isHidden('#hk-pane-security .es-pwrow + .es-setup'), 'Sicherheit: Passwortfelder zunächst zu');
  await p.click('#hk-pane-security .es-pwrow button:has-text("Ändern")');
  ok(await p.isVisible('#hk-pane-security .es-setup input[autocomplete=current-password]'), 'Sicherheit: „Ändern …“ klappt die Passwortfelder auf');
  const pw = p.locator('#hk-pane-security .es-setup input[type=password]');
  // Antwort des Servers abwarten: die Meldung „✓ Passwort geändert“ steht vom vorigen Wechsel noch da - ohne Warten lief der naechste
  // Schritt (Authenticator) gleichzeitig mit dem Wechsel, und die aeltere Sitzung im Cookie der spaeteren Antwort meldete ab (401)
  const pwPost = () => p.waitForResponse(r => new URL(r.url()).pathname === '/api/account/password' && r.request().method() === 'POST', { timeout: 15000 });
  await pw.nth(0).fill(PASS); await pw.nth(1).fill('Ein-neues-Passwort-77'); await pw.nth(2).fill('Ein-anderes-Passwort-77');
  await p.click('#hk-pane-security .es-setup button:has-text("Passwort ändern")');
  ok(/stimmen nicht überein/.test(await p.textContent('#hk-pane-security .es-setup')), 'Sicherheit: ungleiche Wiederholung -> Hinweis, nichts geändert');
  await pw.nth(0).fill('falsches-Passwort-1'); await pw.nth(2).fill('Ein-neues-Passwort-77');
  await Promise.all([pwPost(), p.click('#hk-pane-security .es-setup button:has-text("Passwort ändern")')]); await p.waitForTimeout(700);
  ok(await p.evaluate(() => !!document.querySelector('#hk-pane-security .es-setup .hk-status.err') && document.querySelector('#hk-pane-security .es-setup .hk-status.err').textContent.length > 3), 'Sicherheit: falsches bisheriges Passwort -> Fehlermeldung');
  await pw.nth(0).fill(PASS);
  let pwR = (await Promise.all([pwPost(), p.click('#hk-pane-security .es-setup button:has-text("Passwort ändern")')]))[0];
  ok(pwR.status() === 200 && await until(async () => /Passwort geändert/.test(await p.textContent('#hk-pane-security .es-setup'))), 'Sicherheit: Passwort ändern geht („✓ Passwort geändert“)');
  await pw.nth(0).fill('Ein-neues-Passwort-77'); await pw.nth(1).fill(PASS); await pw.nth(2).fill(PASS);       // zurueck
  pwR = (await Promise.all([pwPost(), p.click('#hk-pane-security .es-setup button:has-text("Passwort ändern")')]))[0];
  ok(pwR.status() === 200 && await until(async () => /Passwort geändert/.test(await p.textContent('#hk-pane-security .es-setup'))), 'Sicherheit: Passwort wieder zurückgesetzt');
  await p.click('#hk-pane-security .es-setup button:has-text("Abbrechen")');
  ok(await p.isHidden('#hk-pane-security .es-setup'), 'Sicherheit: „Abbrechen“ klappt zu');
  // Passkey-Zeile ohne Passkey (nur wenn der Browser/Server Passkeys anbietet: sicherer Kontext)
  if (await p.$('#hk-pane-security .mfa-add')) {
  ok(/Passkey hinzufügen/.test(await p.textContent('#hk-pane-security .mfa-add')) && !(await p.isVisible('#hk-pane-security input[aria-label="Name des Passkeys"]')), 'Sicherheit: Zeile „Passkey hinzufügen“ ohne Namensfeld (Name erst nach dem Klick)');
  await p.click('#hk-pane-security .mfa-add button:has-text("Passkey hinzufügen")');
  ok(await p.isVisible('#hk-pane-security input[aria-label="Name des Passkeys"]') && await p.isVisible('#hk-pane-security .mfa-addbox button:has-text("Passkey anlegen")'), 'Sicherheit: Klick klappt Namensfeld (optional) und „Passkey anlegen“ auf');
  await p.click('#hk-pane-security .mfa-addbox button:has-text("Abbrechen")');
  ok(!(await p.isVisible('#hk-pane-security .mfa-addbox')), 'Sicherheit: „Abbrechen“ klappt zu');
  ok(/Was ist ein Passkey/.test(await p.textContent('#hk-pane-security .mfa-add')) && await p.isHidden('#hk-pane-security .mfa-add .es-row-x'), 'Sicherheit: Erklärung hinter „Was ist ein Passkey?“');
  await p.click('#hk-pane-security .mfa-add .es-link');
  ok(await p.isVisible('#hk-pane-security .mfa-add .es-row-x') && /Phishing/.test(await p.textContent('#hk-pane-security .mfa-add .es-row-x')), 'Sicherheit: „Was ist ein Passkey?“ zeigt den vollen Text');
  } else console.log('--   Passkey-Zeile: ohne sicheren Kontext nicht angeboten - uebersprungen');
  // Zweiter Faktor: Authenticator-App einrichten (Code aus dem Schluessel berechnet), Wiederherstellungscodes, entfernen
  ok(/Nicht eingerichtet/.test(await p.textContent('#hk-pane-security .mfa-totp')) && !(await p.$('#hk-pane-security .mfa-rec')), 'Zweiter Faktor: Authenticator „Nicht eingerichtet“, noch keine Codes-Zeile');
  await p.click('#hk-pane-security .mfa-totp button:has-text("Einrichten")');
  await p.waitForSelector('#hk-security .mfa-qr img', { timeout: 8000 });
  const secret = (await p.textContent('#hk-security .mfa-key')).trim();
  await p.fill('#hk-security .mfa-code', totp(secret));
  await p.click('#hk-security .mfa-qr ~ .hk-actions button:has-text("Bestätigen")');
  ok(await until(async () => (await p.$$('.mfa-codes li')).length === 10, 8000), 'Zweiter Faktor: Code bestätigt -> 10 Wiederherstellungscodes angezeigt');
  await p.click('.mfa-codes-box button:has-text("Ich habe sie gespeichert")');
  await settle(); S0 = await until(async () => { const v = await stat(); return v && v.cls !== (S0 || {}).cls ? v : null; }, 6000) || await stat();
  ok(S0 && /es-status-ok/.test(S0.cls) && /es-tag-ok/.test(S0.tag) && /gut geschützt/.test(S0.t) && /Authenticator-App/.test(S0.d), 'Sicherheit: Statuskarte jetzt grün „Geschützt“ mit den eingerichteten Faktoren', S0);
  await settle();
  ok(/Eingerichtet/.test(await p.textContent('#hk-pane-security .mfa-totp')) && /Noch 10 von 10 Codes übrig/.test(await p.textContent('#hk-pane-security .mfa-rec')), 'Zweiter Faktor: Etikett „Eingerichtet“, Zeile Wiederherstellungscodes (10 von 10)');
  await p.click('#hk-pane-security .mfa-rec button:has-text("Neue Codes erzeugen")');
  await p.waitForSelector('.hk-ask'); await p.click('.hk-ask .btn-primary'); await reauth();
  ok(await until(async () => (await p.$$('.mfa-codes li')).length === 10, 8000), 'Zweiter Faktor: neue Codes erzeugen (mit Rückfrage) zeigt wieder 10');
  await p.click('.mfa-codes-box button:has-text("Ich habe sie gespeichert")');
  await p.click('#hk-pane-security .mfa-totp button:has-text("Entfernen")');
  await p.waitForSelector('.hk-ask');
  ok(/letzter zweiter Faktor/.test(await p.textContent('.hk-ask')) && !!(await p.$('.hk-ask .btn-destr')), 'Zweiter Faktor: Entfernen fragt (rot) und warnt vor dem letzten Faktor');
  await p.click('.hk-ask .btn-destr'); await reauth();
  ok(await until(async () => (await api('GET', '/api/account/security')).d.totp === false), 'Zweiter Faktor: Authenticator entfernt');
  await settle(); S0 = await until(async () => { const v = await stat(); return v && v.cls !== (S0 || {}).cls ? v : null; }, 6000) || await stat();
  ok(S0 && /es-status-off/.test(S0.cls), 'Sicherheit: Statuskarte wieder „Zweiter Faktor aus“', S0);
  // Passkeys in der Liste (Attrappe): Zeile mit Name, Umbenennen, Loeschen; Anfragen
  const reqs = [], SEC = { supported: true, enabled: true, required: false, methods: ['password', 'passkey'], user: 'anna', passkeys: [{ id: 7, name: 'Annas MacBook', created: Math.floor(Date.now() / 1000) - 86400 * 20, last_used: null, synced: true }],
    totp: false, recovery_left: 2, recovery_total: 10, passkey_problem: '' };
  await p.route('**/api/account/security', r => r.fulfill({ json: SEC }));
  await p.route('**/api/account/passkeys/7', r => { reqs.push([r.request().method(), r.request().postData()]); return r.fulfill({ json: { ok: true } }); });
  await open('security');
  const pk = '#hk-pane-security .mfa-pk';
  ok(/Annas MacBook/.test(await p.textContent(pk)) && /noch nie benutzt/.test(await p.textContent(pk)) && /synchronisiert/.test(await p.textContent(pk)), 'Passkeys: Zeile mit Name, „angelegt …· noch nie benutzt“ und Etikett „synchronisiert“');
  ok(/Weiteren Passkey hinzufügen/.test(await p.textContent('#hk-pane-security .mfa-add')), 'Passkeys: mit Passkey heißt die Zeile „Weiteren Passkey hinzufügen“');
  await settle(); S0 = await until(async () => { const v = await stat(); return v && v.cls !== (S0 || {}).cls ? v : null; }, 6000) || await stat();
  ok(/es-status-warn/.test(S0.cls) && /Wenige Codes übrig/.test(S0.t), 'Sicherheit: Statuskarte gelb mit Etikett „Wenige Codes übrig“ bei nur 2 von 10 Codes', S0);
  p.once('dialog', d => d.accept('Annas Laptop'));
  await p.click(pk + ' button:has-text("Umbenennen")'); await p.waitForTimeout(500);
  ok(reqs[0] && reqs[0][0] === 'PATCH' && /Annas Laptop/.test(reqs[0][1]), 'Passkeys: Umbenennen schickt PATCH mit dem neuen Namen', reqs);
  await p.click(pk + ' button:has-text("Löschen")'); await p.waitForSelector('.hk-ask');
  ok(/letzter zweiter Faktor/.test(await p.textContent('.hk-ask')), 'Passkeys: Löschen warnt vor dem letzten Faktor');
  await p.click('.hk-ask .btn-destr'); await p.waitForTimeout(500);
  ok(reqs[1] && reqs[1][0] === 'DELETE', 'Passkeys: Löschen schickt DELETE', reqs);
  await p.unroute('**/api/account/security'); await p.unroute('**/api/account/passkeys/7');

  // ====================================================================================================== Mitteilungen (W1)
  await open('push');
  g = await cardsOf('push');
  ok(['Wohin?', 'Worüber?', 'Wann?', 'Erreichbarkeit'].every(h => g.some(x => x.h === h)), 'Mitteilungen: Gruppen Wohin? Worüber? Wann? (Erreichbarkeit)', g.map(x => x.h));
  ok(/Dieser Browser/.test(await p.textContent('#hk-pane-push .ps-browser')) && await p.isVisible('#hk-pane-push .ps-browser .es-tag'), 'Wohin?: Zeile „Dieser Browser“ mit Etikett in Worten', await p.textContent('#hk-pane-push .ps-browser'));
  const sw = (pane, label) => p.locator('#hk-pane-' + pane + ' .es-row:has-text("' + label + '") input[type=checkbox]').first();
  const pj = async () => (await api('GET', '/api/push')).d;
  const c0 = (await pj()).settings.cats.share;
  await sw('push', 'Teilen').click(); await p.waitForTimeout(500);
  ok((await pj()).settings.cats.share === !c0 && await bar() === '', 'Worüber?: Schalter „Teilen“ speichert sofort, ohne Balken');
  await open('push');
  ok(await sw('push', 'Teilen').isChecked() === !c0, 'Worüber?: nach dem Neuladen wie gespeichert');
  await sw('push', 'Teilen').click(); await p.waitForTimeout(400);
  const nm0 = (await pj()).settings.names;
  await sw('push', 'Namen zeigen').click(); await p.waitForTimeout(500);
  ok((await pj()).settings.names === !nm0, 'Worüber?: „Namen zeigen“ speichert sofort');
  await sw('push', 'Namen zeigen').click(); await p.waitForTimeout(400);
  ok(/Auch in Saga unter der Glocke/.test(await p.textContent('#hk-notify-set')) && await p.isHidden('#hk-bell-list') && /alle an|\d+ aus/.test(await p.textContent('#hk-notify-set .hk-bell-head')), 'Worüber?: Glocke als zugeklappte Zeile mit Kurzfassung („alle an“ / „N aus“)', await p.textContent('#hk-notify-set .hk-bell-head'));
  await p.click('#hk-notify-set .hk-bell-head button');
  ok(await p.isVisible('#hk-bell-list') && await p.locator('#hk-bell-list input[type=checkbox]').count() >= 5, 'Worüber?: „Anpassen“ klappt die Schalter je Art auf');
  const bell0 = (await api('GET', '/api/notifications/settings')).d.kinds[0];
  await p.locator('#hk-bell-list input[type=checkbox]').first().click(); await p.waitForTimeout(500);
  ok((await api('GET', '/api/notifications/settings')).d.kinds[0].on === !bell0.on && /\d+ aus|alle an/.test(await p.textContent('#hk-notify-set .hk-bell-head')), 'Worüber?: Glocke je Art speichert sofort, Kurzfassung zieht nach');
  await p.locator('#hk-bell-list input[type=checkbox]').first().click(); await p.waitForTimeout(400);
  // Geraete mit Symbol-Kachel statt Emoji (Attrappe der Antwort)
  const real = await pj(), NOWS = Math.floor(Date.now() / 1000);
  await p.route('**/api/push', r => r.request().method() === 'GET' ? r.fulfill({ json: Object.assign({}, real, { devices: [{ id: 91, type: 'apns', name: 'Annas iPhone', where: 'APNs', encrypted: true, last_ok: NOWS - 3600, last_error: '', this_device: false }, { id: 92, type: 'unifiedpush', name: 'Pixel 8', where: 'ntfy', encrypted: true, last_ok: NOWS - 7200, last_error: '', this_device: false }] }) }) : r.continue());
  await open('push');
  ok(await p.locator('#hk-pane-push .ps-devrow .es-row-ic svg').count() === 2 && await p.locator('#hk-pane-push .ps-browser .es-row-ic svg').count() === 1, 'Wohin?: Geräte und „Dieser Browser“ mit Symbol-Kachel links', await p.locator('#hk-pane-push .es-row-ic').count());
  ok(!/[\u{1F300}-\u{1FAFF}\u{1F5A5}]/u.test(await p.textContent('#hk-pane-push .ps-g-wohin')), 'Wohin?: kein Emoji in den Geräte-Zeilen');
  await p.unroute('**/api/push');
  await open('push');
  // Ruhezeiten
  await sw('push', 'Ruhezeiten').first().click(); await p.waitForTimeout(500);
  ok(await p.isVisible('#hk-pane-push .ps-quiet') && (await pj()).settings.quiet.on === true, 'Wann?: Ruhezeiten einschalten zeigt die Uhrzeiten und speichert sofort');
  await p.fill('#hk-pane-push .ps-quiet input[aria-label="Ruhezeit von"]', '21:15'); await p.press('#hk-pane-push .ps-quiet input[aria-label="Ruhezeit von"]', 'Tab');
  await p.fill('#hk-pane-push .ps-quiet input[aria-label="Ruhezeit bis"]', '06:45'); await p.press('#hk-pane-push .ps-quiet input[aria-label="Ruhezeit bis"]', 'Tab'); await p.waitForTimeout(500);
  let q = (await pj()).settings.quiet;
  ok(q.from === '21:15' && q.to === '06:45' && await bar() === '', 'Wann?: Uhrzeiten speichern beim Verlassen des Feldes (Server führt Teilobjekt zusammen)', q);
  await open('push');
  ok(await p.inputValue('#hk-pane-push .ps-quiet input[aria-label="Ruhezeit von"]') === '21:15', 'Wann?: nach dem Neuladen stehen die Uhrzeiten da');
  ok(await p.isVisible('#hk-digest-on', { timeout: 3000 }).catch(() => false) || !!(await p.$('#hk-digest-on')), 'Wann?: Karte „Tägliche Zusammenfassung“');
  await p.locator('#hk-digest-on').click(); await p.waitForTimeout(400);
  await p.fill('#hk-digest-time', '08:15'); await p.press('#hk-digest-time', 'Tab'); await p.waitForTimeout(500);
  const dg = (await api('GET', '/api/tasks/digest')).d;
  ok(dg.on === true && dg.time === '08:15', 'Wann?: Zusammenfassung an, Uhrzeit gespeichert', dg);
  await p.locator('#hk-digest-on').click(); await p.waitForTimeout(300);
  // Erreichbarkeit
  await p.selectOption('#us-reach select[data-k=busy]', 'silent'); await p.waitForTimeout(600);
  ok((await api('GET', '/api/account/status')).d.prefs.busy === 'silent', 'Erreichbarkeit: Auswahl „Bei Beschäftigt“ speichert sofort');
  await p.selectOption('#us-reach select[data-k=busy]', 'show');
  // ntfy hinzufuegen (nur wenn der Server es anbietet)
  if (await p.$('#hk-pane-push .ps-ntfy')) {
    ok(await p.isHidden('#hk-pane-push .ps-ntfy'), 'Wohin?: ntfy-Formular zunächst zu');
    await p.click('#hk-pane-push button:has-text("ntfy hinzufügen")');
    ok(await p.isVisible('#hk-pane-push .ps-ntfy input[type=url]'), 'Wohin?: „ntfy hinzufügen“ klappt das Formular auf');
  } else console.log('--   ntfy: auf diesem Server nicht angeboten - uebersprungen');
  await p.focus('#hk-tab-push'); await p.keyboard.press('/'); await p.keyboard.type('Ruhezeiten'); await p.waitForTimeout(400);
  ok(await p.evaluate(() => [...document.querySelectorAll('#es-hits .es-hit-t')].some(x => /Ruhezeiten/.test(x.textContent))), 'Suche: findet „Ruhezeiten“ unter Mitteilungen');
  await p.keyboard.press('Escape');
  ok((await noInline('push')).length === 0, 'Mitteilungen: keine Inline-Styles', await noInline('push'));
  ok(errs.length === 0, 'keine Skriptfehler', errs);
  console.log(fails ? `FEHLER: ${fails} von ${n}` : `ALLES GRUEN (${n} Pruefungen)`);
  await b.close(); process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
