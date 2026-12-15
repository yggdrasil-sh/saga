/* Benutzermenue (Name oben rechts) + Einstellungen: Konto, Lesezeichen, externe Kalender (CalDAV), Immich, Apps.
   Das App-Passwort geht nur beim Testen/Speichern an den Server und wird dort verschluesselt abgelegt. */
(function () {
  'use strict';
  var el = HK.el, api = HK.api;
  var btn = document.getElementById('hk-user');
  if (!btn) return;
  // In der Saga-App bzw. Desktop-Huelle: Nachrichten an die App ueber die Bruecke (static/host.js; die App nimmt sie nur
  // von diesem Server an). App-Einstellungen: Faehigkeit 'settings', Schluessel uebergeben: 'token'.
  var H = HK.host || { has: function () { return false; }, post: function () { return false; } };
  function toApp(msg) { H.post(msg); }
  // UX-40: Sprache als Untermenue (Liste aus /api/account, beim ersten Oeffnen geholt), Tastenkuerzel, Admin-Bereich (nur
  // Admins: data-admin = ADMIN_URL). Darstellung (Hell/Dunkel) siehe themeItem.
  var acct = null;
  // 3496: "Als App installieren" (Chromium/Brave/Edge: beforeinstallprompt). Das Ereignis kommt nur, wenn der Browser die
  // Seite fuer installierbar haelt - nur dann gibt es den Eintrag; nach der Installation, in der installierten App und in
  // Huellen/Einbettungen nicht. Firefox/Safari kennen das Ereignis nicht: dort bewusst kein Eintrag (kein Hinweistext, der
  // je nach Version und System falsch waere).
  var installEv = null;
  window.addEventListener('beforeinstallprompt', function (e) { e.preventDefault(); installEv = e; });
  window.addEventListener('appinstalled', function () { installEv = null; });
  function canInstall() {
    if (!installEv || document.body.classList.contains('embed') || (HK.host && HK.host.kind)) return false;
    try { if (window.matchMedia && matchMedia('(display-mode: standalone)').matches) return false; } catch (e) { /* egal */ }
    return !(window.navigator && window.navigator.standalone);
  }
  function installApp() {
    var ev = installEv; installEv = null;                // prompt() geht nur einmal je Ereignis
    if (!ev) return;
    try { ev.prompt(); } catch (e) { /* Ereignis verbraucht */ }
  }
  function langSub(m) {
    function fill(a) {
      m.textContent = '';
      (a.langs || []).forEach(function (l) {
        var on = (a.lang || '') === l.code;
        var it = HK.menuItem(l.code ? l.name : T('Automatisch'), function () {
          if (on) return;
          api('PUT', '/api/account/lang', { lang: l.code }).then(function () { location.reload(); })
            .catch(function (err) { HK.toast(err.message); });
        }, { on: on });
        if (l.code) it.lang = l.code;
        it.setAttribute('role', 'menuitemradio'); it.setAttribute('aria-checked', on ? 'true' : 'false');
        m.appendChild(it);
      });
      m.appendChild(el('div', 'menu-sep'));
      m.appendChild(HK.menuItem(T('Mehr zur Sprache …'), function () { openSettings('lang'); }, { ic: 'settings' }));
    }
    if (acct) { fill(acct); return; }
    m.appendChild(el('div', 'menu-hint', T('Lädt …')));
    api('GET', '/api/account').then(function (a) { acct = a; if (m.isConnected && !m.hidden) { fill(a); var f = m.querySelector('.menu-item'); if (f && m.contains(document.activeElement)) f.focus(); } })
      .catch(function () { m.textContent = ''; m.appendChild(HK.menuItem(T('Sprache'), function () { openSettings('lang'); }, { ic: 'globe' })); });
  }
  btn.addEventListener('click', function () {
    if (!acct) api('GET', '/api/account').then(function (a) { acct = a; }).catch(function () {});
    HK.openMenu(btn, function (m) {
      m.appendChild(HK.menuLabel(btn.dataset.name || ''));
      var usi = HK.userStatus && HK.userStatus.menuItem();   // 2.6 (2029-5): eigener Status (static/userstatus.js)
      if (usi) { m.appendChild(usi); m.appendChild(el('div', 'menu-sep')); }
      m.appendChild(HK.menuItem(T('Einstellungen'), function () { openSettings(); }, { ic: 'settings' }));
      m.appendChild(HK.menuItem(T('Sprache'), null, { ic: 'globe', sub: langSub }));
      m.appendChild(themeItem());                     // Hell/Dunkel (Design-Runde 3)
      if (window.HKShortcuts) m.appendChild(HK.menuItem(T('Tastenkürzel'), function () { HKShortcuts.open({ back: btn }); },
        { ic: 'keyboard', hint: (/Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent) ? '⌘' : T('Strg') + '+') + '/' }));
      if (canInstall()) m.appendChild(HK.menuItem(T('Als App installieren'), installApp, { ic: 'download' }));
      if (btn.dataset.admin) m.appendChild(HK.menuItem(T('Admin-Bereich') + ' ↗', function () { window.open(btn.dataset.admin, '_blank', 'noopener'); }, { ic: 'shield' }));
      if (H.has('settings')) m.appendChild(HK.menuItem(T('App-Einstellungen'), function () { toApp({ action: 'settings' }); }, { ic: 'smartphone' }));
      m.appendChild(el('div', 'menu-sep'));
      m.appendChild(HK.menuItem(T('Abmelden'), function () {
        // Chat-Bild-Cache dieses Kontos (nur Ciphertext, static/chat.js) beim Abmelden leeren; Chat-Schluessel bleiben
        // 2.5 (Sicherheit): Abmelden nur per POST (GET /logout zeigt nur eine Rueckfrage)
        var go = function () {
          fetch('/logout', { method: 'POST', credentials: 'same-origin', headers: { 'X-Saga': '1' } })
            .then(function (r) { return r.json(); })
            .then(function (d) { HK.go((d && typeof d.next === 'string' && /^(\/(?!\/)|https?:\/\/)/.test(d.next)) ? d.next : '/login?bye=1'); },
                  function () { HK.go('/logout'); });
        };
        try {                                          // Videos (2.4): Schluessel laufender Wiedergaben im Service Worker vergessen
          if (navigator.serviceWorker && navigator.serviceWorker.controller) navigator.serviceWorker.controller.postMessage({ op: 'clear' });
        } catch (e) { /* egal */ }
        try {                                          // 2.5: Chat-Entwuerfe (nur in diesem Browser, static/chat.js) mit abmelden
          for (var i = localStorage.length - 1; i >= 0; i--) { var k = localStorage.key(i); if (k && k.indexOf('saga-chat-draft:') === 0) localStorage.removeItem(k); }
        } catch (e) { /* ohne Speicher: nichts zu loeschen */ }
        try {
          if (document.body.dataset.uid) indexedDB.deleteDatabase('saga-chat-blobs-' + document.body.dataset.uid);
          if (!indexedDB.databases) return go();
          indexedDB.databases().then(function (l) {
            l.forEach(function (d) { if (/^saga-chat-blobs-/.test(d.name || '')) indexedDB.deleteDatabase(d.name); });
          }).catch(function () {}).then(go);
        } catch (e) { go(); }
      }, { ic: 'logout' }));
    });
  });

  // Darstellung: Automatisch (System) / Hell / Dunkel - je Browser (static/theme-boot.js, localStorage 'hk-theme')
  var THEMES = [['auto', 'Automatisch', 'monitor'], ['light', 'Hell', 'sun'], ['dark', 'Dunkel', 'moon']];
  function themeName(m) { for (var i = 0; i < THEMES.length; i++) if (THEMES[i][0] === m) return T(THEMES[i][1]); return ''; }
  function themeItem() {
    var cur = HK.theme.get();
    return HK.menuItem(T('Darstellung##Farbe'), null, { ic: HK.isDark() ? 'moon' : 'sun', hint: themeName(cur), sub: function (sm) {
      THEMES.forEach(function (t) { sm.appendChild(HK.menuItem(T(t[1]), function () { HK.theme.set(t[0]); }, { ic: t[2], on: HK.theme.get() === t[0] })); });
    } });
  }
  // 3681 (W2): Farbschema als drei Vorschaubilder (Radiogruppe; die Bilder sind CSS-Zeichnungen aus den Tokens --thm-*)
  function themeField(box) {                       // Einstellungen -> Darstellung & Sprache, unter der Sprache
    var key = /Mac|iP(hone|ad)/.test(navigator.platform) ? '⌘⇧L' : T('Strg+Umschalt+L');
    var g = HK.sp.group(T('Farbschema'), T('Gilt nur für diesen Browser. „Automatisch“ folgt der Einstellung des Systems. Kürzel: {k}', { k: key }));
    g.box.classList.add('hk-set-theme'); g.card.remove();
    var grp = el('div', 'es-themes'); grp.id = 'hk-theme'; grp.setAttribute('role', 'radiogroup'); grp.setAttribute('aria-label', T('Farbschema'));
    var tiles = [];
    THEMES.forEach(function (t) {
      var b = el('button', 'es-theme'); b.type = 'button'; b.setAttribute('role', 'radio'); b.id = 'hk-theme-' + t[0]; b.dataset.mode = t[0];
      var pv = el('span', 'es-theme-pv es-theme-pv-' + t[0]); pv.setAttribute('aria-hidden', 'true');
      ['d', 'l'].forEach(function (x) {
        var h = el('span', 'es-theme-' + x); for (var i = 1; i <= 3; i++) h.appendChild(el('i', 'es-theme-b' + i)); pv.appendChild(h);
      });
      var nm = el('span', 'es-theme-n'); nm.appendChild(el('span', null, T(t[1])));
      if (HK.iconBox) nm.appendChild(HK.iconBox('i:check', 'es-theme-ck', 15));
      b.appendChild(pv); b.appendChild(nm);
      b.addEventListener('click', function () { HK.theme.set(t[0]); sync(); });
      grp.appendChild(b); tiles.push(b);
    });
    function sync() {
      var cur = HK.theme.get();
      tiles.forEach(function (b) { var on = b.dataset.mode === cur; b.setAttribute('aria-checked', on ? 'true' : 'false'); b.tabIndex = on ? 0 : -1; });
    }
    grp.addEventListener('keydown', function (e) {
      var d = /^Arrow(Right|Down)$/.test(e.key) ? 1 : /^Arrow(Left|Up)$/.test(e.key) ? -1 : 0; if (!d) return;
      e.preventDefault();
      var i = tiles.indexOf(document.activeElement); if (i < 0) i = 0;
      var n = tiles[(i + d + tiles.length) % tiles.length]; n.focus(); n.click();
    });
    var hs = function () { if (grp.isConnected) sync(); else window.removeEventListener('hk-theme', hs); };
    window.addEventListener('hk-theme', hs);
    sync(); g.box.appendChild(grp); box.appendChild(g.box);
  }

  // --- 3680 (UI-Rework 1/5): Einstellungen als eigene Seite ueber der App -----------------------------------------------
  // Ganzseitig statt als Dialog: oben "Zurueck zu Saga", Titel und Suche (Kuerzel "/"), links die Navigation, in der Mitte
  // der Bereich (bis 740 px), rechts "Auf dieser Seite" aus den Abschnitten des Bereichs (static/settings-page.css).
  // Keine eigene Route (/einstellungen): Die Bereiche kommen aus vielen Skripten der jeweiligen App-Seite und arbeiten mit
  // ihr zusammen (Kontakte und Erste Schritte oeffnen danach eine Seite, Lesezeichen laden "Heute" neu, die Apps oeffnen
  // ?settings= ohne Neuladen, ungespeicherte Eingaben fragen vor dem Verlassen). Die Adresse traegt ?settings=<k> in einem
  // eigenen Verlaufseintrag: Neuladen und Lesezeichen oeffnen denselben Bereich, "Zurueck" im Browser schliesst die Seite,
  // "Vor" oeffnet sie wieder. Alle alten Schluessel gelten weiter (HKSettings.open('<k>'), ?settings=<k>, #hk-tab-<k>,
  // #hk-pane-<k>); Schluessel, die in einer Sammelseite aufgehen, oeffnen diese und springen zum Abschnitt.
  // Eintrag: [Schluessel, Name, Symbol, Abschnitte der Sammelseite, Satz darunter]
  function navGroups() {
    return [
      [T('Konto'), [['account', T('Profil'), 'user'], ['appearance', T('Darstellung & Sprache'), 'sun'], ['security', T('Sicherheit'), 'shield'], ['push', T('Mitteilungen'), 'bell']]],
      ['Saga', [['saga', T('Assistent'), 'sparkles'], ['memory', T('Gedächtnis'), 'history']]],
      [T('Arbeitsbereich'), [['pages', T('Seiten'), 'file'], ['calendar', T('Kalender'), 'calendar'], ['bookmarks', T('Lesezeichen'), 'star'], ['contacts', T('Kontakte'), 'users']]],
      [T('Geräte & Verbindungen'), [['apps', T('Apps & Geräte'), 'smartphone'], ['raumdisplay', T('Raumdisplays'), 'monitor'],
        ['services', T('Verbundene Dienste'), 'link', ['immich', 'bookorbit', 'nextcloud'], T('Dienste, aus denen Saga Inhalte holt.')],
        ['access', T('API & Zugriffe'), 'code', ['api', 'oauth'], T('Zugriff für Skripte, Automationen und andere Apps.')]]],
      [T('Daten & Hilfe'), [['backup', T('Mein Backup'), 'download'], ['help', T('Hilfe'), 'help']]]
    ];
  }
  var ALIAS = { lang: 'appearance', theme: 'appearance', notify: 'push', reach: 'push' };
  // Symbol und Palettenfarbe der Dienst-Karten (Verbundene Dienste)
  var SVC = { immich: ['image', 'blue'], bookorbit: ['book', 'purple'], nextcloud: ['paperclip', 'orange'] };

  // Verlauf: ein eigener Eintrag je geoeffneter Einstellungsseite, erkennbar an state.hkSet.id (andere Teile des state,
  // z. B. die Anruf-Huelle in static/shell.js, bleiben erhalten). Bereichswechsel ersetzen den Eintrag nur.
  var hid = 0, backPending = false, afterBack = null, backWait = [];
  function urlWith(k) {
    var s = location.search.replace(/([?&])settings=[a-z]+&?/, '$1').replace(/[?&]$/, '');
    return location.pathname + (k ? s + (s ? '&' : '?') + 'settings=' + k : s) + location.hash;
  }
  function stateWith(k) {
    var o = history.state, st = {};
    if (o && typeof o === 'object') for (var x in o) if (x !== 'hkSet' && Object.prototype.hasOwnProperty.call(o, x)) st[x] = o[x];
    if (k) st.hkSet = { k: k, id: hid };
    return st;
  }
  function ours() { var s = history.state && history.state.hkSet; return !!(hid && s && s.id === hid); }
  function histEnter(k, reuse) {
    try {
      if (reuse && ours()) { history.replaceState(stateWith(k), '', urlWith(k)); return; }
      var my = hid = Date.now() + Math.random();
      var push = function () { if (dlg && hid === my) history.pushState(stateWith(k), '', urlWith(k)); };
      if (backPending) afterBack = push; else push();          // erst das Zurueck vom letzten Schliessen abwarten
    } catch (e) { /* ohne Verlauf (sandboxed) geht es auch */ }
  }
  function histPage(k) { try { if (ours()) history.replaceState(stateWith(k), '', urlWith(k)); } catch (e) { /* egal */ } }
  // Schliessen: der eigene Eintrag wird durch ein Zurueck verlassen (so bleibt kein zusaetzlicher Eintrag zurueck, auch beim
  // Schliessen aus Programmteilen: HKSettings.close() / closeThen). Antwort: Promise, das nach dem Zurueck (oder nach 800 ms)
  // erfuellt wird - wer danach navigiert (Seite oeffnen, Hash setzen), wartet darauf.
  function histLeave() {
    try {
      if (!ours()) {                                          // Eintrag schon weg (Zurueck) oder von der App ersetzt
        if (/[?&]settings=/.test(location.search)) history.replaceState(history.state, '', urlWith(''));
        hid = 0; return Promise.resolve();
      }
      history.replaceState(stateWith(''), '', urlWith(''));   // Adresse sofort sauber (kein Springen nach dem Schliessen)
      hid = 0;
      backPending = true; history.back();                     // eigenen Eintrag verlassen: "Zurueck" fuehrt wieder vor die Einstellungen
      return new Promise(function (res) {
        backWait.push(res);
        setTimeout(function () { if (backPending) { backPending = false; runAfter(); } }, 800);
      });
    } catch (e) { hid = 0; return Promise.resolve(); }
  }
  function runAfter() {
    var f = afterBack; afterBack = null; var w = backWait; backWait = [];
    if (f) f();
    w.forEach(function (r) { r(); });
  }
  window.addEventListener('popstate', function (e) {
    if (backPending) { backPending = false; runAfter(); return; }
    var s = e.state && e.state.hkSet;
    if (dlg) {
      if (s && s.id === hid) return;
      if (blocked()) {                                        // ungespeichert: Eintrag wiederherstellen, dann fragen
        try { history.pushState(stateWith(curKey), '', urlWith(curKey)); } catch (x) { /* egal */ }
        closeByUser(); return;
      }
      hid = 0; closeSettings(); return;
    }
    if (s && s.k && typeof s.k === 'string') openSettings(s.k, { pop: s.id });   // "Vor": Einstellungen wieder oeffnen
  });

  // Adresse ?settings=<k> (z. B. Benachrichtigung "Mein Backup fehlgeschlagen"): Einstellungen auf diesem Bereich oeffnen
  window.addEventListener('load', function () {
    var m = /[?&]settings=([a-z]+)/.exec(location.search);
    if (!m) return;
    // Neuladen auf dem eigenen Eintrag (der Stand traegt noch hkSet): den Eintrag behalten und neu besetzen, nichts anhaengen -
    // sonst fuehrt ein weiteres Zurueck einmal auf dieselbe Seite (3681). Aufruf von aussen (Benachrichtigung, Lesezeichen,
    // kein hkSet): wie bisher Adresse bereinigen und einen eigenen Eintrag anlegen (der Eintrag davor darf die Seite bei einem
    // spaeteren Zurueck nicht wieder oeffnen).
    var mine = history.state && history.state.hkSet && history.state.hkSet.k;
    if (mine) { openSettings(m[1], { adopt: true }); return; }
    try { history.replaceState(stateWith(''), '', urlWith('')); } catch (e) { /* egal */ }
    openSettings(m[1]);
  });

  // Letzte Eingabe: Tastatur oder Zeiger. Der Rahmen der Einstellungen traegt sie als data-input; der Fokusrahmen um Titel und
  // Abschnitte (programmatisch fokussiert) erscheint nur bei der Tastatur (static/settings-page.css, 3681)
  var kbIn = false;
  function inputIs(kb) {
    if (kbIn === kb) return; kbIn = kb;
    var c = dlg && dlg.querySelector('.es-page'); if (c) c.dataset.input = kb ? 'keyboard' : 'pointer';
  }
  document.addEventListener('keydown', function (e) { if (e.key && e.key !== 'Shift' && e.key !== 'Control' && e.key !== 'Alt' && e.key !== 'Meta') inputIs(true); }, true);
  ['pointerdown', 'mousedown', 'touchstart'].forEach(function (ev) { document.addEventListener(ev, function () { inputIs(false); }, true); });
  var dlg = null, gearAt = 0, navDrop = null, guards = [], showPane = null, curKey = '', pageOff = null;
  // Kompatibel mit dem Zahnrad im Mitteilungs-Fenster (static/live.js oeffnet die Einstellungen mit 'account')
  document.addEventListener('click', function (e) { if (e.target && e.target.closest && e.target.closest('.lv-gear')) gearAt = Date.now(); }, true);
  function teardown() {
    if (!dlg) return;
    if (pageOff) pageOff();
    dlg.remove(); dlg = null; guards = []; showPane = null; pageOff = null;
    document.removeEventListener('keydown', onKey);
  }
  function closeSettings() { if (!dlg) return Promise.resolve(); teardown(); var r = histLeave(); btn.focus(); return r; }
  // Ungespeicherte Eingaben (Bugs-DB 2398): Bereiche melden sich mit HKSettings.guard('<k>', fn) an, fn() = true solange
  // beim Schliessen etwas verloren ginge. Schliessen durch die Person ("Zurueck zu Saga", Escape, Zurueck im Browser,
  // erneutes Oeffnen) zeigt dann diesen Bereich und fragt erst (HK.askDiscard). HKSettings.close() von Programmteilen
  // schliesst ohne Frage (und gibt ein Promise zurueck; HKSettings.closeThen(fn) navigiert erst danach).
  function blocked() {
    for (var i = 0; i < guards.length; i++) { try { if (guards[i].fn()) return guards[i].k; } catch (e) { /* egal */ } }
    return null;
  }
  function leave(then) {
    var k = dlg && blocked();
    if (!k) { then(); return; }
    if (showPane) showPane(k);
    HK.askDiscard().then(function (yes) { if (yes) { guards = []; then(); } });
  }
  function closeByUser() { leave(function () { closeSettings(); }); }
  function onKey(e) { if (e.key === 'Escape' && !HK.menuOpen()) { e.preventDefault(); closeByUser(); } }
  function typingIn(t) { return !!t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable); }
  // Text ohne fuehrende Zeichen wie Emoji/Pfeile (Ueberschriften, Bezeichnungen) fuer Suche und Sprungmarken
  function plain(s) { return String(s || '').replace(/\s+/g, ' ').trim().replace(/^[^\p{L}\p{N}„"(]+/u, '').slice(0, 80); }
  function fold(s) { return plain(s).toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/ß/g, 'ss'); }

  function openSettings(focus, opt) {
    opt = opt || {};
    if (dlg && blocked()) { leave(function () { openSettings(focus, opt); }); return false; }
    var reuse = !!dlg;
    teardown();
    dlg = el('div', 'hk-modal es-modal'); dlg.setAttribute('role', 'dialog'); dlg.setAttribute('aria-modal', 'true'); dlg.setAttribute('aria-label', T('Einstellungen'));
    var card = el('div', 'hk-dialog hk-dialog-set es-page'), head = el('div', 'hk-dlg-head es-top');
    card.dataset.input = kbIn ? 'keyboard' : 'pointer';
    // Handy (<= 760 px): erst die Liste, ein Eintrag oeffnet den Bereich mit "‹ Einstellungen" zurueck zur Liste
    var backB = el('button', 'hk-set-back'); backB.type = 'button'; backB.setAttribute('aria-label', T('Zurück zur Übersicht'));
    if (HK.iconBox) backB.appendChild(HK.iconBox('i:chevron-left', 'mi-ic', 18)); backB.appendChild(el('span', null, T('Einstellungen')));
    var home = el('button', 'es-home'); home.type = 'button';
    if (HK.iconBox) { home.appendChild(HK.iconBox('i:arrow-left', 'es-home-ic', 17)); home.appendChild(HK.iconBox('i:x', 'es-home-x', 20)); }
    home.appendChild(el('span', 'es-home-t', T('Zurück zu Saga')));
    home.addEventListener('click', closeByUser);
    var title = el('h2', 'es-title', T('Einstellungen'));
    var srch = searchBox();
    head.appendChild(backB); head.appendChild(home); head.appendChild(title); head.appendChild(srch.box);
    card.appendChild(head);
    var main = el('div', 'hk-set-main'), nav = el('nav', 'hk-setnav'), body = el('div', 'hk-dlg-body navved');
    nav.setAttribute('aria-label', T('Bereiche der Einstellungen'));
    var toc = el('nav', 'es-toc'); toc.setAttribute('aria-label', T('Auf dieser Seite')); toc.hidden = true;
    toc.appendChild(el('div', 'es-toc-h', T('Auf dieser Seite'))); var tocUl = el('ul'); toc.appendChild(tocUl);
    body.appendChild(toc);
    main.appendChild(nav); main.appendChild(body); card.appendChild(main); dlg.appendChild(card);
    document.addEventListener('keydown', onKey);
    document.body.appendChild(dlg);
    accountSection(body);
    appearanceSection(body);                                 // 3680: Darstellung & Sprache (Inhalt aus accountSection)
    securitySection(body);                                   // Passwort, Passkeys, Authenticator (fuellt accountSection)
    bookmarkSection(body);
    if (window.HKContacts) HKContacts.section(body);         // 2.6 (2027a): Adressbuch (static/contacts.js)
    calendarSection(body);
    immichSection(body);
    bookorbitSection(body);                                  // 2.5: BookOrbit (Leseliste, nur lesen)
    tokenSection(body);
    pagesSection(body);                                      // 2.5 (Tiptap T2): Seiten-Editor
    sagaSection(body);                                       // 2.6 K-H (2268): Anrede und Lebhaftigkeit der KI (/api/ai/prefs)
    if (window.HKSaga && HKSaga.settingsSection) HKSaga.settingsSection(body);   // 2.6 (K-I 2269): Einwilligung, Ideen, Quellen, Meine Daten - in denselben Abschnitt (static/saga.js)
    sagaNotifySection(body);                                 // 2.6 (K-C 2270): Mitteilungen von {Persona} - Inhalt, an/aus, "Gerade nicht"
    if (window.HKMemory) HKMemory.section(body, function (k) { if (navDrop) navDrop(k); });   // 2.6 (2581): Gedaechtnis binden (static/gedaechtnis.js)
    if (window.HKPush) HKPush.section(body);                 // Mitteilungen aufs Handy/Desktop (static/push.js)
    if (window.HKBackup) HKBackup.section(body);             // Mein Backup (static/backup.js, 2.3)
    if (window.HKNextcloud) HKNextcloud.section(body);       // Nextcloud-Dateien in Seiten (static/nextcloud.js, 2.3)
    if (window.HKRaum) HKRaum.section(body, function (k) { if (navDrop) navDrop(k); });   // 2.6 (2958): Raumdisplays (static/raumdisplay.js)
    if (window.HKApi) HKApi.section(body);                   // 2.5: API-Tokens, Webhooks, MCP (static/apitokens.js)
    if (window.HKApi && HKApi.oauthSection) HKApi.oauthSection(body);   // 2.6 (2264): Verbundene Apps (OAuth)
    helpSection(body);                                       // 2.5: Hilfe - "Diagnose senden" (static/clientlog.js)
    // Benachrichtigungen je Art (static/live.js) gehoeren zu "Mitteilungen" (frueher unter "Konto")
    if (window.HKLive) {
      var push = body.querySelector('.hk-set-push');
      if (!push) { push = el('section', 'hk-set hk-set-push'); push.appendChild(el('h3', null, T('Mitteilungen'))); body.appendChild(push); }
      HKLive.settingsSection(push);
    }
    // Seiten der Navigation: einzelne Bereiche bzw. Sammelseiten (mehrere Abschnitte untereinander, mit eigenem Kopf).
    // Die Abschnitte bleiben direkte Kinder von body (manche Bereiche suchen einander dort), nur ihre Reihenfolge folgt der
    // Navigation. Abschnitte ohne Seite bleiben verborgen.
    var PAGES = {}, MEMBER = {}, KEYS = [], btns = {}, cur = null;
    function sec$(k) { return body.querySelector('.hk-set-' + k); }
    function avail(k) { var s = sec$(k); return !!s && !s.classList.contains('hk-set-off'); }
    function region(pane, k, member) {
      pane.id = 'hk-pane-' + k; pane.setAttribute('role', 'region');
      var h3 = pane.querySelector('h3'); if (h3) { h3.id = 'hk-pane-h-' + k; h3.tabIndex = -1; pane.setAttribute('aria-labelledby', h3.id); }
      if (member) pane.classList.add('es-member');
    }
    navGroups().forEach(function (g, gi) {
      var items = g[1].filter(function (t) { return t[3] ? t[3].some(avail) : avail(t[0]); });
      if (!items.length) return;
      var grp = el('div', 'hk-setnav-g'), ul = el('ul');
      var gh = el('div', 'hk-setnav-h', g[0]); gh.id = 'hk-setnav-h' + gi; grp.appendChild(gh); ul.setAttribute('aria-labelledby', gh.id);
      items.forEach(function (t) {
        var k = t[0], li = el('li'), b = el('button', 'hk-setnav-i'); b.type = 'button'; b.id = 'hk-tab-' + k; b.dataset.k = k;
        b.setAttribute('aria-controls', 'hk-pane-' + k);
        if (HK.iconBox) b.appendChild(HK.iconBox('i:' + t[2], 'hk-setnav-ic', 17));
        b.appendChild(el('span', 'hk-setnav-t', t[1]));
        if (HK.iconBox) b.appendChild(HK.iconBox('i:chevron-right', 'hk-setnav-go', 15));
        var P = PAGES[k] = { k: k, label: t[1], group: g[0], members: t[3] || null, head: null };
        if (P.members) {                                      // Sammelseite: Kopf mit Ueberschrift, dann die Abschnitte
          var hd = el('div', 'es-coll'), h3 = el('h3', null, t[1]); hd.dataset.spPage = k;
          hd.appendChild(h3); if (t[4]) hd.appendChild(el('p', 'hk-hint es-lead', t[4]));
          region(hd, k); P.head = hd; body.appendChild(hd);
          var host = body;
          if (k === 'services') { P.grid = host = el('div', 'es-svcgrid'); P.grid.dataset.spPage = k; body.appendChild(P.grid); }   // Dienste im Zweier-Raster (B2)
          P.members.forEach(function (m) {
            var s = sec$(m); if (!s) return;
            MEMBER[m] = k; s.dataset.spPage = k; region(s, m, true);
            if (SVC[m]) svcCard(s, m);
            host.appendChild(s);
          });
          if (k === 'services') svcExtra(P, hd);
        } else { var pane = sec$(k); pane.dataset.spPage = k; region(pane, k); body.appendChild(pane); }
        b.addEventListener('click', function () { show(k, true); histPage(k); });
        li.appendChild(b); ul.appendChild(li); KEYS.push(k); btns[k] = b;
      });
      grp.appendChild(ul); nav.appendChild(grp);
    });
    // Verbundene Dienste (B2): "braucht dich" (Dienste mit Etikett Anmeldung abgelaufen/laeuft) unter dem Seitentitel und
    // "Zugriff von aussen" (Sprung zu API-Tokens, Verbundene Apps, Webhooks) unter den Karten
    function svcExtra(P, hd) {
      var need = el('div', 'es-need'); need.hidden = true; need.setAttribute('role', 'status'); hd.appendChild(need);
      P.grid.spNeed = function () {
        var bad = [].filter.call(P.grid.querySelectorAll('.es-svc'), function (c) { var t = c.querySelector('.es-tag-warn,.es-tag-bad'); return !!t; });
        need.hidden = !bad.length; need.textContent = '';
        if (!bad.length) return;
        need.appendChild(el('strong', null, T('{n} {n:Dienst braucht|Dienste brauchen} dich', { n: bad.length })));
        bad.forEach(function (c) { need.appendChild(el('span', 'es-need-i', c.querySelector('h3').textContent + ': ' + c.querySelector('.es-tag').textContent)); });
      };
      var ext = P.ext = el('div', 'es-group es-ext'); ext.dataset.spPage = 'services';
      var h4 = el('h4', null, T('Zugriff von außen')); h4.tabIndex = -1; h4.id = 'es-a-services-ext'; ext.appendChild(h4);
      var card = el('div', 'es-card'); ext.appendChild(card);
      [['api', T('API-Tokens'), T('Für Skripte, Automationen und KI-Werkzeuge.')], ['oauth', T('Verbundene Apps'), T('Apps, denen du per Anmeldung Zugriff gegeben hast.')]].forEach(function (r) {
        var b = el('button', 'es-go'); b.type = 'button';
        var l = el('span', 'es-go-l'); l.appendChild(el('span', 'es-row-n', r[1])); l.appendChild(el('span', 'es-row-d', r[2])); b.appendChild(l);
        if (HK.iconBox) b.appendChild(HK.iconBox('i:chevron-right', 'es-go-i', 16));
        b.addEventListener('click', function () { showPane(r[0]); histPage('access'); });
        card.appendChild(b);
      });
      body.appendChild(ext);
    }
    function pageOf(k) { k = ALIAS[k] || k; return MEMBER[k] || k; }
    // Bereich nachtraeglich entfernen (Saga ohne KI, Bugs-DB 2502): Eintrag ganz weg statt eines versteckten 0-px-Eintrags,
    // auch aus der Pfeil-Reihenfolge; war er offen, zurueck auf "Profil". Abschnitt einer Sammelseite: nur er verschwindet,
    // die Seite erst mit dem letzten.
    navDrop = function (k) {
      var pk = MEMBER[k];
      if (pk) {
        if (PAGES[pk] && PAGES[pk].members.some(avail)) { if (cur === pk) { show(pk, false); } return; }
        k = pk;
      }
      var i = KEYS.indexOf(k); if (i >= 0) KEYS.splice(i, 1);
      var b = btns[k]; delete btns[k];
      if (b) { var li = b.parentNode, ul = li && li.parentNode; if (li) li.remove(); if (ul && !ul.children.length && ul.parentNode) ul.parentNode.remove(); }
      if (PAGES[k] && PAGES[k].head) PAGES[k].head.remove();
      if (PAGES[k] && PAGES[k].grid) PAGES[k].grid.remove();
      if (PAGES[k] && PAGES[k].ext) PAGES[k].ext.remove();
      if (cur === k) show('account', false);
    };
    // Pfeil hoch/runter (Pos1/Ende) zwischen den Eintraegen der Navigation
    nav.addEventListener('keydown', function (e) {
      var i = KEYS.indexOf(e.target && e.target.dataset ? e.target.dataset.k : ''); if (i < 0) return;
      var n = e.key === 'ArrowDown' ? i + 1 : e.key === 'ArrowUp' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? KEYS.length - 1 : null;
      if (n === null) return;
      e.preventDefault(); btns[KEYS[(n + KEYS.length) % KEYS.length]].focus();
    });
    var narrow = window.matchMedia('(max-width: 760px)');
    head.insertBefore(backB, head.firstChild);
    backB.addEventListener('click', function () { card.classList.add('nav-list'); var b = btns[cur]; if (b) b.focus(); });
    function heading(k) { return document.getElementById('hk-pane-h-' + k); }
    function focusEl(h) { if (h) try { h.focus({ preventScroll: true }); } catch (e) { h.focus(); } }
    function show(k, focusHead) {
      cur = curKey = k;
      KEYS.forEach(function (key) { if (key === k) btns[key].setAttribute('aria-current', 'page'); else btns[key].removeAttribute('aria-current'); });
      [].forEach.call(body.children, function (c) {
        if (c === toc) return;
        c.hidden = c.classList.contains('hk-set-off') || c.dataset.spPage !== k;
      });
      card.classList.remove('nav-list');
      body.scrollTop = 0; anchorTok++;
      tocBuild();
      if (focusHead) focusEl(heading(k));
    }
    // Sprung zu einem Abschnitt bzw. einer Einstellung: hinscrollen und - solange die Bereiche darueber noch laden und die
    // Person nicht selbst scrollt - dort bleiben
    var anchorTok = 0, pinned = null;
    function jump(t, f) {
      if (!t) return;
      var my = ++anchorTok; pinned = t;
      var go = function () { if (my === anchorTok && t.isConnected) try { t.scrollIntoView({ block: 'start' }); } catch (e) { t.scrollIntoView(); } };
      go(); if (f) focusEl(f);
      [250, 700, 1500].forEach(function (ms) { setTimeout(go, ms); });
    }
    ['wheel', 'touchmove', 'pointerdown', 'keydown'].forEach(function (ev) { body.addEventListener(ev, function () { anchorTok++; pinned = null; }, { passive: true }); });

    // "Auf dieser Seite": Abschnitte des Bereichs (Sammelseite: ihre Abschnitte, sonst die Zwischenueberschriften); ohne
    // Abschnitte ausgeblendet. Baut sich neu, wenn ein Bereich nachlaedt.
    var tocSig = '', tocLinks = [];
    function tocItems() {
      var P = PAGES[cur]; if (!P) return [];
      if (P.members) return P.members.filter(avail).reduce(function (out, m) {
        var s = sec$(m), h = s && s.querySelector('h3');
        if (h && !s.hidden) {
          out.push({ t: s, f: h, text: plain(h.textContent), id: 'hk-tab-' + m });
          // API-Tokens: Webhooks und MCP-Server sind eigene Abschnitte der Seite, in Seitenreihenfolge
          if (m === 'api') [].forEach.call(s.querySelectorAll('.api-g-hooks > h4, .api-mcp > h4'), function (x, i) {
            if (!x.id) x.id = 'es-a-api-x' + i; x.tabIndex = -1; out.push({ t: x, f: x, text: plain(x.textContent) });
          });
        }
        return out;
      }, []).concat(P.ext && P.ext.isConnected ? [{ t: P.ext, f: P.ext.querySelector('h4'), text: plain(P.ext.querySelector('h4').textContent) }] : []);
      var s = sec$(cur); if (!s || s.hidden) return [];
      var seen = {};
      return [].filter.call(s.querySelectorAll('h4:not([class])'), function (h) {
        var x = plain(h.textContent); if (!x || seen[x] || !h.getClientRects().length) return false; seen[x] = 1; return true;
      }).slice(0, 12).map(function (h, i) { if (!h.id) h.id = 'es-a-' + cur + '-' + i; h.tabIndex = -1; return { t: h, f: h, text: plain(h.textContent) }; });
    }
    function tocBuild() {
      var items = tocItems(), sig = cur + '|' + items.map(function (x) { return x.text; }).join('|');
      if (sig === tocSig) return;
      tocSig = sig; tocUl.textContent = ''; tocLinks = [];
      toc.classList.toggle('es-toc-coll', !!(PAGES[cur] && PAGES[cur].members));
      items.forEach(function (x) {
        var li = el('li'), a = el('a', 'es-toc-a', x.text); a.href = '#' + (x.t.id || x.f.id);
        if (x.id) a.id = x.id;
        a.addEventListener('click', function (e) { e.preventDefault(); jump(x.t, x.f); spy(); });
        a._t = x.t; li.appendChild(a); tocUl.appendChild(li); tocLinks.push(a);
      });
      toc.hidden = !items.length;
      spy();
    }
    // aktive Marke: zuletzt angesprungener Abschnitt, sonst der oberste sichtbare; ganz unten der letzte
    function spy() {
      if (!tocLinks.length) return;
      var on = -1;
      if (pinned) tocLinks.forEach(function (a, i) { if (a._t === pinned) on = i; });
      if (on < 0) {
        on = 0;
        var top = body.getBoundingClientRect().top + 40;
        tocLinks.forEach(function (a, i) { if (a._t.getBoundingClientRect().top <= top) on = i; });
        if (body.scrollTop > 0 && body.scrollTop + body.clientHeight >= body.scrollHeight - 4) on = tocLinks.length - 1;
      }
      tocLinks.forEach(function (a, i) { if (i === on) a.setAttribute('aria-current', 'location'); else a.removeAttribute('aria-current'); });
    }
    body.addEventListener('scroll', function () { spy(); }, { passive: true });
    var tocT = 0, mo = new MutationObserver(function () { clearTimeout(tocT); tocT = setTimeout(function () { if (dlg) tocBuild(); }, 120); });
    mo.observe(body, { childList: true, subtree: true });

    // Kuerzel "/" fuer die Suche (nicht in Eingabefeldern, nicht unter Menues oder Rueckfragen), und Buchstaben-Kuerzel der
    // App darunter (1-9, N, E, ... in static/app.js, static/notes.js) wirken nicht in die Einstellungen hinein
    function onWinKey(e) {
      if (!dlg || e.defaultPrevented || e.isComposing || e.ctrlKey || e.metaKey || e.altKey || !e.key || e.key.length !== 1) return;
      var t = e.target, top = document.querySelectorAll('.hk-modal'), mine = top[top.length - 1] === dlg;
      if (typingIn(t) || (HK.menuOpen && HK.menuOpen()) || !mine) return;
      var bare = !t || t === document.body || t === document.documentElement;
      if (!bare && !dlg.contains(t)) return;
      if (e.key === '/') { e.preventDefault(); e.stopPropagation(); srch.focus(); return; }
      if (bare) e.stopPropagation();
    }
    window.addEventListener('keydown', onWinKey, true);
    dlg.addEventListener('keydown', function (e) {           // aus der Seite: erst die eigenen Handler, dann nicht weiter
      if (e.key && e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) e.stopPropagation();
    });
    pageOff = function () { window.removeEventListener('keydown', onWinKey, true); mo.disconnect(); clearTimeout(tocT); navDrop = null; };

    // Suche ueber Bereichsnamen und die Namen der einzelnen Einstellungen (Ueberschriften, Bezeichnungen der Felder und
    // Schalter, aufklappbare Bloecke) - aus dem, was die Bereiche gerade zeigen
    // fruehere Namen eines Bereichs, damit die Suche weiter trifft (3681 Teil B-1: "Assistentin"/"Saga" -> "Assistent")
    var FINDALSO = { saga: 'Assistentin Saga' };
    srch.find = function (q) {
      var words = fold(q).split(' ').filter(Boolean); if (!words.length) return [];
      var out = [], seen = {};
      function score(text) {
        var f = fold(text); if (!words.every(function (w) { return f.indexOf(w) >= 0; })) return -1;
        return f.indexOf(words[0]) === 0 ? 0 : (' ' + f).indexOf(' ' + words[0]) >= 0 ? 1 : 2;
      }
      // hay: wird statt text durchsucht (Zeilen: Name und ihr Satz), angezeigt wird text
      function add(text, k, t, f, crumb, rank, hay) {
        var sc = score(hay || text), key = fold(text) + '|' + k; if (sc < 0 || seen[key]) return; seen[key] = 1;
        out.push({ text: plain(text), k: k, t: t, f: f, crumb: crumb, s: sc * 10 + rank, o: out.length });
      }
      KEYS.forEach(function (k) {
        var P = PAGES[k];
        add(P.label, k, null, null, P.group, 0, FINDALSO[k] ? P.label + ' ' + FINDALSO[k] : null);
        (P.members || [k]).filter(avail).forEach(function (m) {
          var s = sec$(m); if (!s) return;
          var h3 = s.querySelector('h3'), crumb = P.members && h3 ? P.label + ' › ' + plain(h3.textContent) : P.label;
          if (P.members && h3) add(h3.textContent, k, s, h3, P.label, 1);
          [].forEach.call(s.querySelectorAll('h4:not([class]),h5,summary,.hk-avset-row>span:first-child,.es-row-n,label.hk-field>span:first-child,legend'), function (n) {
            for (var p = n.parentNode; p && p !== s; p = p.parentNode) {
              if (p.hidden || (p.tagName === 'DETAILS' && !p.open && n.parentNode !== p)) return;
            }
            var sr = n.classList.contains('es-row-n') && n.closest('.es-row');      // 3681: Zeile der Bausteine
            if (sr) {
              var sc = sr.querySelector('input,select,textarea,button'), sd = sr.querySelector('.es-row-d');
              add(n.textContent, k, sr, sc, crumb, 2);
              if (sd && sd.textContent.trim()) add(n.textContent, k, sr, sc, crumb, 3, n.textContent + ' ' + sd.textContent);   // auch ueber ihren Satz (z. B. "QR")
              return;
            }
            var lab = n.closest('label'), ctl = lab && (lab.control || lab.querySelector('input,select,textarea'));
            add(n.textContent, k, n.tagName === 'SPAN' ? lab : n, ctl || (/^(H4|H5|SUMMARY)$/.test(n.tagName) ? n : null), crumb, 2);
          });
        });
        // Abschnitte der Sammelseite ausserhalb der Bereiche (Verbundene Dienste: "Zugriff von aussen" mit seinen Zeilen)
        if (P.ext && P.ext.isConnected) {
          var eh = P.ext.querySelector('h4'); if (eh) add(eh.textContent, k, P.ext, eh, P.label, 1);
          [].forEach.call(P.ext.querySelectorAll('.es-go'), function (b) {
            var gn = b.querySelector('.es-row-n'), gd = b.querySelector('.es-row-d'); if (!gn) return;
            add(gn.textContent, k, b, b, P.label + ' › ' + plain(eh ? eh.textContent : ''), 2, gn.textContent + ' ' + (gd ? gd.textContent : ''));
          });
        }
      });
      out.sort(function (a, b) { return a.s - b.s || a.o - b.o; });
      return out.slice(0, 10);
    };
    srch.go = function (x) {
      if (!btns[x.k]) return;
      if (cur !== x.k) { show(x.k, false); histPage(x.k); } else card.classList.remove('nav-list');
      if (!x.t) { focusEl(heading(x.k)); return; }
      var f = x.f;
      if (f && !/^(INPUT|SELECT|TEXTAREA|BUTTON|SUMMARY|A)$/.test(f.tagName)) f.tabIndex = -1;
      jump(x.t, f || heading(x.k));
      x.t.classList.add('es-flash'); setTimeout(function () { x.t.classList.remove('es-flash'); }, 1600);
    };

    showPane = function (k) {
      var pk = pageOf(k);
      if (btns[pk] && cur !== pk) show(pk, false); else card.classList.remove('nav-list');
      if (MEMBER[k]) jump(sec$(k), heading(k));
    };
    if (focus === 'lang') focusLang = true;                   // Benutzermenue -> Sprache: Darstellung & Sprache, Auswahl fokussiert
    // Glocke -> Zahnrad (static/live.js oeffnet 'account' und sucht #hk-notify-set): Mitteilungen zeigen
    if (focus === 'account' && Date.now() - gearAt < 800) focus = 'notify';
    var want = typeof focus === 'string' ? focus : '';
    var start = btns[pageOf(want)] ? pageOf(want) : 'account';
    var wk = ALIAS[want] || want, member = MEMBER[wk] && start === MEMBER[wk] ? wk : '';
    show(start, false);
    if (opt.pop) hid = opt.pop;
    else if (opt.adopt) { hid = Date.now() + Math.random(); try { history.replaceState(stateWith(btns[pageOf(want)] ? want : start), '', urlWith(btns[pageOf(want)] ? want : start)); } catch (e) { /* egal */ } }
    else histEnter(btns[pageOf(want)] ? want : start, reuse);
    if (narrow.matches && !want) card.classList.add('nav-list');    // ohne Ziel: am Handy die Liste
    if (member) jump(sec$(member), null);
    setTimeout(function () {
      if (!dlg || card.contains(document.activeElement) && document.activeElement !== card) return;
      var t = card.classList.contains('nav-list') ? btns[start] : heading(member || start);
      focusEl(t);
    }, 0);
    if (focus === 'notify' || focus === 'reach') {            // Benachrichtigungen je Art bzw. Erreichbarkeit erscheinen nach dem Laden
      var n = 0, tm = setInterval(function () {
        var sct = document.getElementById(focus === 'reach' ? 'us-reach' : 'hk-notify-set');
        if (sct || ++n > 30 || !dlg) {
          clearInterval(tm); if (!sct || !dlg) return;
          sct.scrollIntoView({ block: 'start' });
          var sh = focus === 'reach' && sct.querySelector('h4'); if (sh) { sh.tabIndex = -1; try { sh.focus({ preventScroll: true }); } catch (e) { sh.focus(); } }
          if (focus === 'notify') {                                  // 3681: die Glocken-Schalter sind zugeklappt - aufklappen, ersten Schalter fokussieren
            var tgb = sct.querySelector('.hk-bell-head button'), bl = document.getElementById('hk-bell-list');
            if (tgb && bl && bl.hidden) tgb.click();
            var f1 = bl && bl.querySelector('input'); if (f1) { try { f1.focus({ preventScroll: true }); } catch (e) { f1.focus(); } } else if (tgb) tgb.focus();
          }
        }
      }, 100);
    }
  }

  // Suchfeld in der Kopfleiste: Kombinationsfeld mit Trefferliste (Pfeile, Enter, Esc). find/go setzt openSettings.
  function searchBox() {
    var box = el('div', 'es-search'); box.setAttribute('role', 'search');
    if (HK.iconBox) box.appendChild(HK.iconBox('i:search', 'es-search-ic', 16));
    var q = el('input', 'es-q'); q.type = 'search'; q.id = 'es-q'; q.autocomplete = 'off'; q.spellcheck = false;
    q.placeholder = T('Einstellung suchen, z. B. „Passkey“'); q.setAttribute('aria-label', T('Einstellungen durchsuchen'));
    q.setAttribute('role', 'combobox'); q.setAttribute('aria-autocomplete', 'list'); q.setAttribute('aria-expanded', 'false'); q.setAttribute('aria-controls', 'es-hits');
    var kb = el('kbd', 'es-kbd', '/'); kb.setAttribute('aria-hidden', 'true');
    var list = el('ul', 'es-hits'); list.id = 'es-hits'; list.setAttribute('role', 'listbox'); list.setAttribute('aria-label', T('Treffer')); list.hidden = true;
    var live = el('div', 'sr-only'); live.setAttribute('role', 'status');
    box.appendChild(q); box.appendChild(kb); box.appendChild(list); box.appendChild(live);
    var S = { box: box, focus: function () { q.focus(); q.select(); }, find: null, go: null }, hits = [], act = -1;
    function mark(i) {
      act = i;
      [].forEach.call(list.children, function (li, j) { li.setAttribute('aria-selected', j === i ? 'true' : 'false'); });
      var li = list.children[i];
      if (li && li.id) { q.setAttribute('aria-activedescendant', li.id); li.scrollIntoView({ block: 'nearest' }); } else q.removeAttribute('aria-activedescendant');
    }
    function hide() { list.hidden = true; q.setAttribute('aria-expanded', 'false'); q.removeAttribute('aria-activedescendant'); act = -1; }
    function render() {
      var v = q.value.trim();
      list.textContent = '';
      if (!v || !S.find) { hits = []; hide(); live.textContent = ''; return; }
      hits = S.find(v);
      if (!hits.length) {
        var none = el('li', 'es-hit-none', T('Nichts gefunden')); none.setAttribute('role', 'option'); none.setAttribute('aria-disabled', 'true');
        list.appendChild(none);
      }
      hits.forEach(function (x, i) {
        var li = el('li', 'es-hit'); li.id = 'es-hit-' + i; li.setAttribute('role', 'option');
        li.appendChild(el('span', 'es-hit-t', x.text)); li.appendChild(el('span', 'es-hit-c', x.crumb));
        li.addEventListener('mousedown', function (e) { e.preventDefault(); });
        li.addEventListener('click', function () { pick(i); });
        list.appendChild(li);
      });
      list.hidden = false; q.setAttribute('aria-expanded', 'true');
      live.textContent = hits.length ? T('{n} Treffer', { n: hits.length }) : T('Nichts gefunden');
      mark(hits.length ? 0 : -1);
    }
    function pick(i) { var x = hits[i]; if (!x) return; hide(); if (S.go) S.go(x); }
    q.addEventListener('input', render);
    q.addEventListener('focus', function () { if (q.value.trim()) render(); });
    q.addEventListener('blur', function () { setTimeout(function () { if (document.activeElement !== q) hide(); }, 0); });
    q.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (list.hidden) { render(); return; }
        if (!hits.length) return;
        mark(e.key === 'ArrowDown' ? (act + 1) % hits.length : (act - 1 + hits.length) % hits.length);
      } else if (e.key === 'Enter') {
        if (!list.hidden && hits.length) { e.preventDefault(); pick(act < 0 ? 0 : act); }
      } else if (e.key === 'Escape') {
        if (!list.hidden) { e.preventDefault(); e.stopPropagation(); hide(); }
        else if (q.value) { e.preventDefault(); e.stopPropagation(); q.value = ''; render(); }
      }
    });
    return S;
  }

  // Bausteine (static/settings-page.css): Etikett = Status in Wort und Farbe (ok | warn | bad | off), nie Farbe allein
  function badge(sec, kind, text) {
    if (!sec) return;
    var h = sec.querySelector('.es-card-h') || sec, b = h.querySelector('.es-tag');
    if (!kind) { if (b) b.remove(); var g0 = sec.closest && sec.closest('.es-svcgrid'); if (g0 && g0.spNeed) g0.spNeed(); return; }
    if (!b) { b = el('span', 'es-tag'); h.appendChild(b); }
    b.className = 'es-tag es-tag-' + kind; b.textContent = text;
    var g = sec.closest && sec.closest('.es-svcgrid'); if (g && g.spNeed) g.spNeed();
  }
  // Dienst als Karte: Kopf mit Symbol, Name und Etikett; der Inhalt des Bereichs bleibt darunter, wie er ist
  function svcCard(sec, k) {
    var h3 = sec.querySelector('h3'); if (!h3 || sec.querySelector('.es-card-h')) return;
    sec.classList.add('es-card', 'es-svc');
    var hd = el('div', 'es-card-h');
    if (HK.iconBox) { var ic = HK.iconBox('i:' + SVC[k][0], 'es-svc-ic es-c-' + SVC[k][1], 20); ic.setAttribute('aria-hidden', 'true'); hd.appendChild(ic); }
    sec.insertBefore(hd, h3); hd.appendChild(h3);
  }

  // --- Abschnitt "Hilfe" (2.5, clientlog1): Version, "Diagnose senden" - schickt die letzten Ereignisse dieses Tabs
  //     (Fehler, Status je Endpunkt-Muster, Ansichtswechsel, Live-Kanal, Speichern; ohne Inhalte) und einen optionalen
  //     Freitext an den Server; der antwortet mit einer Kennung D-XXXXX fuer den Admin (Server-Log "clientdiag")
  //     3681 (Scheibe 3): Version als Satz unter dem Titel, "Erste Schritte" und "Diagnose senden" je als Karte. Der Freitext
  //     ist keine Einstellung (kein Speicherbalken): er geht nur mit "Diagnose senden" an den Server.
  function helpSection(body) {
    var sec = el('section', 'hk-set hk-set-help'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Hilfe')));
    var verP = el('p', 'hk-hint es-lead'); sec.appendChild(verP);
    api('GET', '/api/version').then(function (v) { verP.textContent = T('Saga {version}', { version: v.version || '?' }); }).catch(function () { verP.remove(); });
    if (window.HKFirstSteps) HKFirstSteps.section(sec);       // 2.6 (2031): Erste Schritte wieder abrufen
    var box = el('div', 'hk-diag es-group'); sec.appendChild(box);
    if (!window.HKLog) return;
    HKLog.enabled().then(function (on) {
      if (!on) { var off = el('div', 'es-card'); off.appendChild(HK.sp.row(T('Diagnose ist auf diesem Server abgeschaltet.'), null, null)); box.appendChild(off); return; }
      box.appendChild(el('h4', null, T('Diagnose senden')));
      // Testlabor 2.11.: "ohne Inhalte, Titel, Namen" gilt nur fuer die automatisch erfassten Ereignisse - der Freitext
      // geht so an den Admin, wie er geschrieben ist (nur Adressen, E-Mail und Schluessel unkenntlich, saga/clientlog.py)
      box.appendChild(el('p', 'hk-hint es-sub', T('Hilft dem Admin, ein Problem zu finden: Saga schickt die letzten Ereignisse dieses Fensters – Fehlermeldungen, Antwortcodes des Servers, Ansichtswechsel, Verbindungsstatus. Diese automatischen Angaben enthalten keine Inhalte, Titel, Namen oder Adressen. Gespeichert wird nur eine Zeile im Server-Log.')));
      var card = el('div', 'es-card'); box.appendChild(card);
      var pad = el('div', 'es-pad'); card.appendChild(pad);
      var note = el('textarea', 'hk-in hk-diag-note'); note.maxLength = 1000; note.rows = 3;
      note.placeholder = T('Was ist passiert? (optional, nur für den Admin)');
      note.setAttribute('aria-label', T('Was ist passiert? (optional, nur für den Admin)'));
      pad.appendChild(note);
      var nh = el('p', 'hk-hint hk-diag-notehint', T('Deinen Text sieht der Admin so, wie du ihn schreibst – nur Internet-Adressen, E-Mail-Adressen und Schlüssel werden unkenntlich gemacht. Schreib nichts hinein, was der Admin nicht lesen soll.'));
      nh.id = 'hk-diag-notehint'; note.setAttribute('aria-describedby', nh.id);
      pad.appendChild(nh);
      var go = el('button', 'btn btn-primary', T('Diagnose senden')); go.type = 'button';
      var st = el('p', 'hk-status es-card-m'); st.setAttribute('role', 'status'); st.dataset.m = '1';
      var ft = el('div', 'es-card-f'); ft.appendChild(el('span', 'es-card-fh')); ft.appendChild(go);
      card.appendChild(st); card.appendChild(ft);
      go.addEventListener('click', function () {
        go.disabled = true; status(st, T('Wird gesendet …'));
        HKLog.diag(note.value).then(function (d) {
          note.value = '';
          st.textContent = ''; st.className = 'hk-status ok es-card-m';
          st.appendChild(document.createTextNode(T('Gesendet. Nenne dem Admin diese Kennung:') + ' '));
          var code = el('code', 'hk-diag-id', d.id || '?'); st.appendChild(code);
        }).catch(function (e) {
          status(st, e.status === 429 ? T('Zu viele Anfragen – bitte kurz warten.') : T('Nicht gesendet: {err}', { err: e.message }), 'err');
        }).then(function () { go.disabled = false; });
      });
    }).catch(function () {});
  }

  // --- Abschnitt "Saga" (2.6 K-H, Bugs-DB 2268): wie die KI diese Person anspricht - Anrede du/Sie und eine ruhigere
  //     Lebhaftigkeit (hoechstens die des Admins). Nur wenn die KI fuer die Person an ist; sonst verschwindet der Eintrag.
  //     Die Anrede gilt fuer Saetze der KI an dich, nie fuer Entwuerfe an andere (die richten sich nach dem Kontakt).
  // 3681 (Scheibe 3): Karte "Ansprache" (Anrede, Lebhaftigkeit; Hinweis zu Entwuerfen in der Fusszeile), darunter eine Karte
  // mit den Schaltern "Tageszeile auf Heute" und "Diktat nur auf dem Geraet". Auswahl und Schalter speichern sofort.
  function sagaSection(body) {
    var sec = el('section', 'hk-set hk-set-saga'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Assistent')));               // 3681 (Teil B-1): Bereich heisst "Assistent"
    var lead = el('p', 'hk-hint es-lead', T('So spricht die KI in ihren Sätzen mit dir – in Rückmeldungen, Plänen und Rückfragen.')); lead.hidden = true; sec.appendChild(lead);
    var box = el('div', 'sg-set-prefs'); sec.appendChild(box);
    var day = HK.sp.group(null); day.box.classList.add('sg-set-day'); sec.appendChild(day.box);
    var dmsg = el('div', 'hk-status es-card-m'); dmsg.setAttribute('role', 'status'); dmsg.dataset.m = '1';
    var dk = { card: day.card, msg: dmsg };
    api('GET', '/api/ai/prefs').then(function (d) {
      if (!d || d.enabled === false) { hideSaga(sec); return; }
      lead.hidden = false;
      var LV = { sachlich: T('sachlich'), warm: T('warm'), verspielt: T('verspielt') };
      var AD = { du: T('du'), sie: T('Sie##Anrede') };
      var g = HK.sp.group(null); box.appendChild(g.box);
      var st = el('div', 'hk-status es-card-m'); st.setAttribute('role', 'status'); st.dataset.m = '1';
      function row(label, id, key, opts, names, def) {
        var sel = el('select', 'hk-in'); sel.id = id;
        var o0 = el('option', null, T('Standard ({v})', { v: names[def] || def })); o0.value = ''; sel.appendChild(o0);
        opts.forEach(function (v) { var o = el('option', null, names[v] || v); o.value = v; sel.appendChild(o); });
        sel.value = d[key] || '';
        sel.addEventListener('change', function () {
          var b = {}; b[key] = sel.value || null; sel.disabled = true;
          api('PUT', '/api/ai/prefs', b).then(function (r) { d = r; sel.value = r[key] || ''; status(st, T('✓ Gespeichert'), 'ok'); })
            .catch(function (err) { sel.value = d[key] || ''; status(st, err.message, 'err'); }).then(function () { sel.disabled = false; });
        });
        g.card.appendChild(HK.sp.row(label, null, sel, { label: true }));
      }
      row(T('Anrede'), 'hk-saga-sal', 'salutation', d.choices.salutation, AD, d['default'].salutation);
      if (d.choices.lively.length > 1) row(T('Lebhaftigkeit'), 'hk-saga-lively', 'lively', d.choices.lively, LV, d['default'].lively);
      g.card.appendChild(st);
      var f = el('div', 'es-card-f'); f.appendChild(el('span', 'es-card-fh', T('Entwürfe in deinem Namen richten sich nach der Anrede im Kontakt, nicht nach dieser Einstellung.')));
      g.card.appendChild(f);
    }).catch(function () { hideSaga(sec); });
    todayLine(dk);
    dictLine(dk);
    day.card.appendChild(dmsg);
  }
  // 2.6 (K-F, Bugs-DB 2274, APP-API-KI 15.7): "Diktat nur auf dem Geraet" (an = ai_prefs.dictation "device": keine Aufnahme
  //     geht an den Server; ohne Geraete-Weg dann kein Knopf). Nur mit aistt1 - ohne Server-Weg aendert der Schalter nichts.
  //     3681: eine Zeile der Karte unter "Ansprache" (dk = {card, msg}); die Zeile traegt die Klasse hk-saga-dict.
  function dictLine(dk) {
    var card = dk.card, kd = el('div', 'hk-saga-dict'); kd.hidden = true; card.appendChild(kd);
    var feat = fetch('/api/version', { credentials: 'same-origin' }).then(function (r) { return r.json(); })
      .then(function (v) { return (v.features || []).indexOf('aistt1') >= 0; }).catch(function () { return false; });
    Promise.all([feat, api('GET', '/api/ai/prefs')]).then(function (r) {
      var d = r[1];
      if (!r[0] || !d || d.enabled === false || !('dictation' in d)) { kd.remove(); return; }
      var i = HK.sp.sw(d.dictation === 'device'); i.id = 'hk-saga-dict';
      var row = HK.sp.row(T('Diktat nur auf dem Gerät'), T('Dann geht keine Aufnahme an den Server. Kann dein Gerät nicht selbst diktieren, gibt es dort keinen Knopf „Diktieren“.'), i, { label: true, cls: 'hk-saga-dict' });
      var h = row.querySelector('.es-row-d'); h.id = 'hk-saga-dict-h'; i.setAttribute('aria-describedby', h.id);
      card.replaceChild(row, kd);
      // fester Platz: direkt unter "Tageszeile auf Heute" (bzw. deren Platzhalter), egal welcher Block zuerst fertig wird
      var td = card.querySelector('.hk-saga-today');
      if (td && td.nextSibling !== row) card.insertBefore(row, td.nextSibling);
      i.addEventListener('change', function () {
        i.disabled = true;
        api('PUT', '/api/ai/prefs', { dictation: i.checked ? 'device' : 'server' }).then(function (x) {
          i.checked = !!x && x.dictation === 'device'; status(dk.msg, T('✓ Gespeichert'), 'ok');
          document.dispatchEvent(new CustomEvent('saga:prefs', { detail: { prefs: x } }));   // Ort "Saga" entscheidet neu
        }).catch(function (err) { i.checked = !i.checked; status(dk.msg, err.message, 'err'); }).then(function () { i.disabled = false; });
      });
    }).catch(function () { kd.remove(); });
  }
  // 2.6 (K-D, Bugs-DB 2271): Tageszeile "Kurz gesagt" auf "Heute" an/aus (PUT /api/ai/today {on}). Erklaerung = info des
  //     Servers (ohne KI berechnet). Alter Server (404) oder Konto ohne ai: kein Schalter. 3681: Zeile mit Klasse hk-saga-today.
  function todayLine(dk) {
    var card = dk.card, kd = el('div', 'hk-saga-today'); kd.hidden = true; card.appendChild(kd);
    api('GET', '/api/ai/today').then(function (d) {
      if (!d || d.enabled === false || typeof d.on !== 'boolean') { kd.remove(); return; }
      var i = HK.sp.sw(d.on); i.id = 'hk-saga-today';
      var row = HK.sp.row(T('Tageszeile auf „Heute“'), d.info || null, i, { label: true, cls: 'hk-saga-today' });
      var h = row.querySelector('.es-row-d'); if (h) { h.id = 'hk-saga-today-h'; i.setAttribute('aria-describedby', h.id); }
      card.replaceChild(row, kd);
      i.addEventListener('change', function () {
        i.disabled = true;
        api('PUT', '/api/ai/today', { on: i.checked }).then(function (r) {
          i.checked = !!r.on; status(dk.msg, T('✓ Gespeichert'), 'ok');
          if (window.HKKurz) HKKurz.reload();                 // "Heute" dahinter gleich auf den neuen Stand (Zone des Geraets)
        }).catch(function (err) { i.checked = !i.checked; status(dk.msg, err.message, 'err'); }).then(function () { i.disabled = false; });
      });
    }).catch(function () { kd.remove(); });
  }
  function hideSaga(sec) {
    sec.hidden = true; sec.classList.add('hk-set-off');
    var ld = sec.querySelector('.es-lead[hidden]'); if (ld) ld.remove();
    if (!sec.querySelector('.hk-hint')) sec.appendChild(el('p', 'hk-hint', T('Der KI-Assistent ist für dich nicht eingeschaltet.')));
    if (navDrop && document.getElementById('hk-tab-saga')) navDrop('saga');
  }

  // --- Mitteilungen › "Von Saga?" (2.6 K-C, Bugs-DB 2270; 3681 nach W1 von "Assistent" nach "Mitteilungen" gezogen): "Inhalt in
  //     Mitteilungen" (wenn entsperrt / nie, PUT /api/ai/prefs notify_content), "Mitteilungen von {Persona}" (Bereich jobs der
  //     Mitteilungen, PUT /api/push/settings) und - solange "Gerade nicht" aus einer Mitteilung gilt - "Ruhe bis 7:00 · Wieder
  //     an" (notify_quiet_until: null). Nur mit Auftraegen (status.jobs). Ohne Bereich "Mitteilungen" (kein static/push.js)
  //     haengt sich der Block wie frueher an "Assistent" an.
  function sagaNotifySection(body) {
    var sec = body.querySelector('.hk-set-saga'); if (!sec) return;
    var H = window.HKSaga;
    var stP = H && H.st ? Promise.resolve(H.st) : H && H.load ? H.load() : api('GET', '/api/ai/status');
    Promise.all([stP.catch(function () { return null; }), api('GET', '/api/ai/prefs'), api('GET', '/api/push').catch(function () { return null; })]).then(function (r) {
      var st = r[0], d = r[1], ps = r[2];
      if (!st || st.enabled === false || !st.jobs || !d || d.enabled === false || !('notify_content' in d)) return;
      if (!dlg) return;
      var host = body.querySelector('.hk-set-push .ps-g-saga') || sec;
      var nm = (st.persona && st.persona.name) || T('Saga KI');
      var g = HK.sp.group(T('Von {name}?', { name: nm }));
      var box = g.box; box.id = 'hk-saga-notify'; box.classList.add('sg-notify'); host.appendChild(box); host.hidden = false;
      var ptr = HK.sp.group(null), go = el('button', 'btn', T('Zu Mitteilungen')); go.type = 'button'; ptr.box.classList.add('sg-notify-ptr');
      go.addEventListener('click', function () { if (window.HKSettings) HKSettings.open('push'); });
      ptr.card.appendChild(HK.sp.row(T('Mitteilungen von {name}', { name: nm }), T('Mitteilungen von Saga stellst du jetzt unter Mitteilungen ein.'), go));
      sec.appendChild(ptr.box);                                // Hinweis an der alten Stelle (3681)
      var card = g.card, msg = el('div', 'hk-status es-card-m'); msg.setAttribute('role', 'status'); msg.dataset.m = '1';
      function changed() { document.dispatchEvent(new CustomEvent('saga:notify')); }
      if (ps && ps.server && ps.server.enabled && (ps.categories || []).indexOf('jobs') >= 0) {
        var js = HK.sp.sw(!ps.settings || !ps.settings.cats || ps.settings.cats.jobs !== false); js.id = 'hk-saga-njobs';
        card.appendChild(HK.sp.row(T('Mitteilungen von {name}', { name: nm }), T('Erinnerungen und Hinweise des Assistenten.'), js, { label: true }));
        var dup = document.getElementById('ps-cat-jobs'); if (dup) { var dr = dup.closest('.es-row'); if (dr) dr.remove(); }   // derselbe Schalter steht nur einmal
        js.addEventListener('change', function () {
          js.disabled = true;
          api('PUT', '/api/push/settings', { cats: { jobs: js.checked } }).then(function () { status(msg, T('✓ Gespeichert'), 'ok'); changed(); })
            .catch(function (err) { js.checked = !js.checked; status(msg, err.message, 'err'); }).then(function () { js.disabled = false; });
        });
      }
      var cs = el('select', 'hk-in'); cs.id = 'hk-saga-ncontent';
      [['unlocked', T('Wenn entsperrt')], ['never', T('Nie')]].forEach(function (o) { var x = el('option', null, o[1]); x.value = o[0]; cs.appendChild(x); });
      cs.value = d.notify_content === 'never' ? 'never' : 'unlocked';
      var more = HK.sp.more(T('Mehr dazu'), T('Bei „Nie“ steht in Mitteilungen von {name} nur „In Saga ansehen“ – ohne Titel und ohne die Knöpfe „Passt, los“ und „Rückgängig“.', { name: nm }));
      more.text.classList.add('hk-hint');
      var cd = el('span'); cd.appendChild(document.createTextNode(T('Ob der Text schon auf dem Sperrbildschirm steht.') + ' ')); cd.appendChild(more.link);
      var crow = HK.sp.row(T('Inhalt in Mitteilungen'), cd, cs, { label: true }); crow.appendChild(more.text); card.appendChild(crow);
      cs.addEventListener('change', function () {
        var was = cs.value === 'never' ? 'unlocked' : 'never'; cs.disabled = true;
        api('PUT', '/api/ai/prefs', { notify_content: cs.value }).then(function (x) { d = x || d; status(msg, T('✓ Gespeichert'), 'ok'); changed(); })
          .catch(function (err) { cs.value = was; status(msg, err.message, 'err'); }).then(function () { cs.disabled = false; });
      });
      var until = +d.notify_quiet_until || 0;
      if (until * 1000 > Date.now()) {
        var tz = ps && ps.settings && ps.settings.quiet && ps.settings.quiet.tz, tm;
        try { tm = new Intl.DateTimeFormat(HK.locale || undefined, { hour: '2-digit', minute: '2-digit', timeZone: tz || undefined }).format(new Date(until * 1000)); }
        catch (e) { tm = new Date(until * 1000).toLocaleTimeString(HK.locale || undefined, { hour: '2-digit', minute: '2-digit' }); }
        var on = el('button', 'btn', T('Wieder an')); on.type = 'button';
        var qr = HK.sp.row(T('Ruhe bis {time}', { time: tm }), null, on, { cls: 'sg-nquiet' }); qr.id = 'hk-saga-nquiet'; card.appendChild(qr);
        on.addEventListener('click', function () {
          on.disabled = true;
          api('PUT', '/api/ai/prefs', { notify_quiet_until: null }).then(function () {
            qr.remove(); status(msg, T('✓ Gespeichert'), 'ok'); changed(); try { cs.focus(); } catch (e) { /* egal */ }
          }).catch(function (err) { on.disabled = false; status(msg, err.message, 'err'); });
        });
      }
      card.appendChild(msg);
      box.hidden = false;
    }).catch(function () { /* KI aus: der Abschnitt ist ohnehin verborgen */ });
  }

  // --- Abschnitt "Seiten" (2.5, Tiptap-Umbau T2): neuer Seiten-Editor an/aus, nur wenn der Admin die Wahl freigibt
  //     (editor.engine = choice). Gilt ab dem naechsten Laden der Seiten.
  //     3681 (Scheibe 3): beide Schalter als Zeilen einer Karte, die Erklaerungen hinter "Mehr dazu"; speichern sofort.
  // Zeile mit Schalter (sofort speichern) und "Mehr dazu" fuer den Erklaertext; slot = Platzhalter in der Karte (feste Reihenfolge)
  function swRow(slot, name, more, on, id, cls) {
    var i = HK.sp.sw(on); i.id = id;
    var m = more ? HK.sp.more(T('Mehr dazu'), more) : null;
    var row = HK.sp.row(name, m ? m.link : null, i, { label: true, cls: cls });
    row.htmlFor = id;                                        // sonst gehoerte das Etikett dem ersten Knopf darin ("Mehr dazu")
    if (m) row.appendChild(m.text);
    slot.parentNode.replaceChild(row, slot);
    return i;
  }
  function pagesSection(body) {
    var sec = el('section', 'hk-set hk-set-pages'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Seiten')));
    var g = HK.sp.group(null); sec.appendChild(g.box);
    var cv = el('div', 'hk-pg-cover'), box = el('div', 'hk-pg-editor'); cv.hidden = box.hidden = true;
    var st = el('div', 'hk-status es-card-m'); st.setAttribute('role', 'status'); st.dataset.m = '1';
    g.card.appendChild(cv); g.card.appendChild(box); g.card.appendChild(st);
    // 2.5: neue Seiten mit zufaelligem Bild aus der Titelbild-Galerie (Standard an)
    api('GET', '/api/account/pages').then(function (d) {
      var i = swRow(cv, T('Neue Seiten mit zufälligem Titelbild'), T('Neue Seiten bekommen ein Bild aus der Titelbild-Galerie, außer die Vorlage bringt eines mit. Datenbank-Einträge, Importe und Kopien bleiben ohne.'),
        !!d.random_cover, 'hk-random-cover', 'hk-pg-cover');
      i.addEventListener('change', function () {
        i.disabled = true;
        api('PUT', '/api/account/pages', { random_cover: i.checked }).then(function (r) {
          i.checked = !!r.random_cover; status(st, T('✓ Gespeichert'), 'ok');
        }).catch(function (err) { i.checked = !i.checked; status(st, err.message, 'err'); }).then(function () { i.disabled = false; });
      });
    }).catch(function () { cv.remove(); });
    api('GET', '/api/account/editor').then(function (d) {
      var NAMES = { editorjs: T('Klassisch (Editor.js)'), tiptap: T('Standard (Tiptap)') };
      if (!d.choice) {
        var fx = HK.sp.row(T('Seiten-Editor'), T('{name} – festgelegt vom Admin.', { name: NAMES[d.engine] || d.engine }), null, { cls: 'hk-pg-editor' });
        box.parentNode.replaceChild(fx, box); return;
      }
      var i = swRow(box, T('Neuen Seiten-Editor verwenden (Tiptap)'), T('Tiptap ist der Standard. Aus: klassischer Editor.js (wird in einer späteren Version entfernt). Blöcke, die Tiptap noch nicht kann, zeigt er als Karte und lässt sie unverändert. Gespeichert wird in beiden Fällen dasselbe. Gilt ab dem nächsten Laden der Seite.'),
        !!d.tiptap, 'hk-editor-tiptap', 'hk-pg-editor');
      i.addEventListener('change', function () {
        i.disabled = true;
        api('PUT', '/api/account/editor', { tiptap: i.checked }).then(function (r) {
          i.checked = !!r.tiptap; status(st, T('✓ Gespeichert – Seite neu laden, um zu wechseln'), 'ok');
        }).catch(function (err) { i.checked = !i.checked; status(st, err.message, 'err'); }).then(function () { i.disabled = false; });
      });
    }).catch(function () { box.remove(); });
  }

  // --- Abschnitt "Immich" (eigener API-Schluessel; der Schluessel verlaesst den Server nie wieder) ------------------
  // 3681 (B2): Karte mit Satz, Adresse/Konto und Knoepfen; "Verbinden" klappt das Formular auf; Status als Etikett im Kopf
  function bareHost(u) { return String(u || '').replace(/^https?:\/\//, '').replace(/\/+$/, ''); }
  function immichSection(body) {
    var sec = el('section', 'hk-set hk-set-immich'); body.appendChild(sec);
    sec.appendChild(el('h3', null, 'Immich'));
    var box = el('div', 'es-svc-b'); sec.appendChild(box);
    function load() {
      api('GET', '/api/settings/immich').then(function (s) {
        box.textContent = '';
        badge(sec, s.connected ? 'ok' : 'off', s.connected ? T('Verbunden') : T('Nicht verbunden'));
        if (s.connected) {
          HK.sp.svc(box, T('Fotos und Alben in Seiten einbetten.'), [bareHost(s.url), s.name ? T('Konto: {name}', { name: s.name }) : ''].filter(Boolean).join(' · '),
            T('Bilder aus Immich gibt es beim Titelbild, beim Icon und im „/“-Menü („Bild aus Immich“).'));
          var off = el('button', 'btn btn-danger', T('Trennen')); off.type = 'button'; off.id = 'hk-im-off';
          off.addEventListener('click', function () { api('DELETE', '/api/settings/immich').then(load); });
          HK.sp.actions(box, off); return;
        }
        HK.sp.svc(box, T('Fotos und Alben in Seiten einbetten.'), '', T('Adresse deines Immich (z. B. https://immich.example.org). In Immich unter Kontoeinstellungen → API-Schlüssel einen neuen Schlüssel anlegen mit den Rechten album.read, asset.read, asset.view, asset.download und user.read, und hier einfügen. Saga sieht dann nur deine eigenen Fotos.'));
        var form = el('div', 'es-svc-form'); form.hidden = true;
        var url = el('input', 'hk-in'); url.type = 'url'; url.id = 'hk-im-url'; url.placeholder = 'https://immich.example.org'; url.value = s.suggest || '';
        form.appendChild(field(T('Immich-Adresse'), url));
        var inp = el('input', 'hk-in'); inp.type = 'password'; inp.id = 'hk-im-key'; inp.autocomplete = 'off'; inp.placeholder = T('API-Schlüssel');
        form.appendChild(field(T('API-Schlüssel'), inp));
        var go = el('button', 'btn btn-primary', T('Verbinden')); go.type = 'button'; go.id = 'hk-im-go';
        var goBar = el('div', 'hk-actions'); goBar.appendChild(go); form.appendChild(goBar);
        var msg = el('p', 'hk-hint'); msg.setAttribute('aria-live', 'polite'); form.appendChild(msg);
        go.addEventListener('click', function () {
          msg.textContent = T('Prüfe …'); go.disabled = true;
          api('POST', '/api/settings/immich', { url: url.value.trim(), apikey: inp.value.trim() }).then(function () { inp.value = ''; load(); })
            .catch(function (e) { msg.textContent = e.message; go.disabled = false; });
        });
        var open = el('button', 'btn btn-primary', T('Verbinden')); open.type = 'button'; open.id = 'hk-im-open';
        open.addEventListener('click', function () { form.hidden = false; open.hidden = true; url.focus(); });
        HK.sp.actions(box, open); box.appendChild(form);
      }).catch(function (e) { badge(sec, null); box.textContent = T('Nicht geladen: {err}', { err: e.message }); });
    }
    load();
  }

  // --- Abschnitt "BookOrbit" (2.5): einmal anmelden, Saga behaelt nur das Refresh-Token (nie das Passwort) ------------
  function bookorbitSection(body) {
    var sec = el('section', 'hk-set hk-set-bookorbit'); body.appendChild(sec);
    sec.appendChild(el('h3', null, 'BookOrbit'));
    var box = el('div', 'es-svc-b'); sec.appendChild(box);
    function load() {
      api('GET', '/api/bookorbit/status').then(function (s) {
        box.textContent = '';
        var host = bareHost(s.url), ok = s.connected && s.state === 'ok';
        sec.classList.toggle('es-svc-wide', ok);                 // Markierungen als Seite: die Karte nimmt beide Spalten
        badge(sec, !s.connected ? 'off' : s.state === 'ok' ? 'ok' : 'warn', !s.connected ? T('Nicht verbunden') : s.state === 'ok' ? T('Verbunden') : T('Anmeldung abgelaufen'));
        var desc = ok ? T('Leseliste unter „Heute“ und als Widget „Lesen“ auf Seiten. Nur lesen: Saga ändert nichts in BookOrbit.')
          : s.connected ? T('Die Anmeldung ist abgelaufen – bitte neu anmelden.') : T('Leseliste und Markierungen als Seiten übernehmen.');
        HK.sp.svc(box, desc, [host, s.connected && s.name ? T('Konto: {name}', { name: s.name }) : ''].filter(Boolean).join(' · '),
          ok ? '' : T('Adresse deines BookOrbit (z. B. https://bookorbit.example.org) und dein BookOrbit-Konto. Saga meldet sich einmal an und speichert nur ein Sitzungs-Token (verschlüsselt), nie das Passwort. Saga liest nur: was du gerade liest, dein Leseziel und deine Lesesträhne.'));
        if (ok && HK.bookorbit && HK.bookorbit.notesList) {        // 2.5 (bookorbit2): Markierungen eines Buchs als Seite
          var nl = el('div', 'hk-bo-notes'); nl.id = 'hk-bo-notes';
          nl.appendChild(el('h4', null, T('Markierungen als Seite übernehmen')));
          nl.appendChild(el('p', 'hk-hint', T('Je Buch eine Seite unter „Bücher“ – mit einer Unterseite je Kapitel, deinen Markierungen als Zitate und den Lesezeichen. „Aktualisieren“ fügt nur Neues an, deine eigenen Texte bleiben. Saga schreibt nichts zu BookOrbit zurück.')));
          var nbox = el('div'); nl.appendChild(nbox); box.appendChild(nl);
          HK.bookorbit.notesList(nbox);
        }
        var off = null;
        if (s.connected) {
          off = el('button', 'btn btn-danger', T('Trennen')); off.type = 'button'; off.id = 'hk-bo-off';
          off.addEventListener('click', function () { off.disabled = true; api('POST', '/api/bookorbit/disconnect').then(load, load); });
          if (ok) { HK.sp.actions(box, off); return; }
        }
        var form = el('div', 'es-svc-form'); form.hidden = true;
        var url = el('input', 'hk-in'); url.type = 'url'; url.id = 'hk-bo-url'; url.placeholder = 'https://bookorbit.example.org'; url.value = s.url || s.suggest || '';
        form.appendChild(field(T('BookOrbit-Adresse'), url));
        var user = el('input', 'hk-in'); user.type = 'text'; user.id = 'hk-bo-user'; user.autocomplete = 'off'; user.maxLength = 100;
        form.appendChild(field(T('Benutzername'), user));
        var pw = el('input', 'hk-in'); pw.type = 'password'; pw.id = 'hk-bo-pw'; pw.autocomplete = 'off'; pw.maxLength = 1024;
        form.appendChild(field(T('Passwort'), pw));
        var go = el('button', 'btn btn-primary', T('Anmelden')); go.type = 'button'; go.id = 'hk-bo-go';
        var goBar = el('div', 'hk-actions'); goBar.appendChild(go); form.appendChild(goBar);
        var msg = el('p', 'hk-hint'); msg.setAttribute('aria-live', 'polite'); form.appendChild(msg);
        go.addEventListener('click', function () {
          msg.textContent = T('Prüfe …'); go.disabled = true;
          api('POST', '/api/bookorbit/connect', { url: url.value.trim(), username: user.value.trim(), password: pw.value })
            .then(function () { pw.value = ''; load(); })
            .catch(function (e) { pw.value = ''; msg.textContent = e.message; go.disabled = false; });
        });
        var open = el('button', 'btn btn-primary', s.connected ? T('Neu anmelden') : T('Verbinden')); open.type = 'button'; open.id = 'hk-bo-open';
        open.addEventListener('click', function () { form.hidden = false; open.hidden = true; (s.url ? user : url).focus(); });
        HK.sp.actions(box, [open, off]); box.appendChild(form);
      }).catch(function (e) { badge(sec, null); box.textContent = T('Nicht geladen: {err}', { err: e.message }); });
    }
    load();
  }

  // --- Abschnitt "Kalender" ----------------------------------------------------------
  // 3681 (Scheibe 3): je Kalenderkonto eine Karte (Kopf mit Name, Adresse und Etikett, je Kalender eine Zeile, Knoepfe in der
  // Fusszeile). Anzeigen, Farbe und Name eines Kontos gehoeren zusammen (ein PATCH, der Server prueft dabei den Zugang) und
  // sammeln sich im Speicherbalken; "Neu einlesen" stellt neue Kalender dazu, gespeichert wird erst dort.
  function calendarSection(body) {
    var sec = el('section', 'hk-set hk-set-calendar'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Kalender')));
    sec.appendChild(el('p', 'hk-hint es-lead', T('Externe Kalender (CalDAV) wie Nextcloud, mailcow, Radicale oder iCloud verbinden. Saga zeigt deren Termine an und kann Termine anlegen und ändern. Tipp: Ein eigenes App-Passwort nur für Kalender/DAV anlegen.')));
    var list = el('div', 'hk-cal-list'); sec.appendChild(list);
    var acts = el('div', 'es-svc-a hk-cal-acts'); sec.appendChild(acts);
    var addBtn = el('button', 'btn btn-primary', T('+ Kalender verbinden')); addBtn.type = 'button'; acts.appendChild(addBtn);
    var form = el('div', 'hk-cal-form es-card es-pad'); form.hidden = true; sec.appendChild(form);
    var sb = HK.sp.savebar(sec);
    guards.push({ k: 'calendar', fn: function () { return sb.dirty(); } });
    var allowed = { hosts: [], private: false };
    function load() {
      api('GET', '/api/settings/calendars').then(function (d) {
        allowed = { hosts: d.allowed || [], private: !!d.private }; list.textContent = '';
        sb.items.length = 0; sb.refresh();
        if (!d.accounts.length) { var e = el('div', 'es-card'); e.appendChild(HK.sp.row(T('Noch kein Kalender verbunden.'), null, null)); list.appendChild(e); }
        d.accounts.forEach(function (a) { list.appendChild(accountCard(a, load, sb)); });
      }).catch(function (err) { list.textContent = T('Nicht geladen: {err}', { err: err.message }); });
    }
    addBtn.addEventListener('click', function () { form.hidden = false; acts.hidden = true; newForm(form, allowed, function () { form.hidden = true; acts.hidden = false; addBtn.focus(); load(); }); });
    load();
  }

  function field(label, input) { var l = el('label', 'hk-field'); l.appendChild(el('span', null, label)); l.appendChild(input); return l; }
  function input(type, value, ph) { var i = el('input', 'hk-in'); i.type = type; i.value = value || ''; if (ph) i.placeholder = ph; return i; }
  function status(box, txt, cls) { box.textContent = txt; box.className = 'hk-status' + (cls ? ' ' + cls : '') + (box.dataset.m ? ' es-card-m' : ''); }

  // Kalenderliste: je Kalender eine Zeile mit Farbe, Name und Schalter "anzeigen" (3681: Zeilen der Karte statt loser Reihen)
  function calPicker(cals, onChange) {
    var wrap = el('div', 'hk-cals');
    cals.forEach(function (c) {
      // 3681 B-2: sichtbare Beschriftung "Im Kalender anzeigen" am Schalter; der zugaengliche Name beginnt mit ihr und nennt den Kalender
      var row = el('div', 'es-row hk-cal-row'), cb = HK.sp.sw(c.show !== false);
      var showName = function (n) { cb.setAttribute('aria-label', T('Im Kalender anzeigen: {name}', { name: n || c.name })); };
      showName(c.name);
      var sl = el('label', 'hk-cal-show'); sl.appendChild(el('span', 'hk-cal-show-t', T('Im Kalender anzeigen'))); sl.appendChild(cb);
      var col = el('input', 'hk-cal-col'); col.type = 'color'; col.value = /^#[0-9a-f]{6}$/i.test(c.color || '') ? c.color : '#4184e4'; col.setAttribute('aria-label', T('Farbe für {name}', { name: c.name }));
      var nm = input('text', c.name); nm.maxLength = 80; nm.setAttribute('aria-label', T('Anzeigename'));
      var l = el('div', 'es-row-l hk-cal-l'); l.appendChild(col); l.appendChild(nm); row.appendChild(l);
      var ctl = el('div', 'es-row-c');
      if (c.writable === false) ctl.appendChild(el('span', 'es-tag es-tag-off', T('nur lesen')));
      ctl.appendChild(sl); row.appendChild(ctl);
      nm.addEventListener('input', function () { showName(nm.value.trim()); });
      row._get = function () { return { href: c.href, name: nm.value.trim(), color: col.value, show: cb.checked }; };
      if (onChange) [cb, col, nm].forEach(function (x) { x.addEventListener(x === nm ? 'input' : 'change', onChange); });
      wrap.appendChild(row);
    });
    wrap.value = function () { return [].map.call(wrap.children, function (r) { return r._get(); }); };
    return wrap;
  }

  var PRESETS = [['nextcloud', 'Nextcloud', 'https://HOST/remote.php/dav/'], ['mailcow', 'mailcow (SOGo)', 'https://HOST/SOGo/dav/'],
    ['other', T('Andere CalDAV-Adresse'), 'https://']];
  function newForm(form, allowed, done) {
    form.textContent = '';
    var kind = el('select', 'hk-in'); PRESETS.forEach(function (p) { var o = el('option', null, p[1]); o.value = p[0]; kind.appendChild(o); });
    var url = input('url', PRESETS[0][2]), user = input('text', '', T('Benutzername oder E-Mail')), pw = input('password', '', T('App-Passwort'));
    user.autocomplete = 'username'; pw.autocomplete = 'new-password';
    kind.addEventListener('change', function () {
      var p = PRESETS.find(function (x) { return x[0] === kind.value; });
      url.value = p[2];
    });
    var label = input('text', '', T('optional, z. B. „Privat“')); label.maxLength = 60;
    [field(T('Anbieter'), kind), field(T('CalDAV-Adresse'), url), field(T('Benutzername'), user), field(T('App-Passwort'), pw), field(T('Bezeichnung'), label)].forEach(function (f) { form.appendChild(f); });
    form.appendChild(el('p', 'hk-hint', T('Öffentliche Kalender-Server (https) gehen immer. Interne Server: {what}', {
      what: allowed.private ? T('erlaubt.') : (allowed.hosts.length ? T('nur {hosts}', { hosts: allowed.hosts.join(', ') }) : T('nur nach Freigabe im Admin-Bereich')) + '.' })));
    var st = el('div', 'hk-status'), bar = el('div', 'hk-actions'), test = el('button', 'btn', T('Verbindung testen')), cancel = el('button', 'btn', T('Abbrechen'));
    test.type = cancel.type = 'button'; bar.appendChild(test); bar.appendChild(cancel); form.appendChild(bar); form.appendChild(st);
    var picker = null, save = null;
    cancel.addEventListener('click', function () { form.textContent = ''; done(); });
    test.addEventListener('click', function () {
      status(st, T('Verbinde …')); test.disabled = true;
      api('POST', '/api/settings/calendars/test', { base_url: url.value.trim(), username: user.value.trim(), password: pw.value })
        .then(function (d) {
          status(st, T('✓ Verbunden – {n} Kalender gefunden. Auswählen und speichern:', { n: d.calendars.length }), 'ok');
          if (picker) picker.remove(); if (save) save.remove();
          picker = calPicker(d.calendars); form.appendChild(picker);
          save = el('button', 'btn btn-primary', T('Verbinden & speichern')); save.type = 'button'; form.appendChild(save);
          save.addEventListener('click', function () {
            save.disabled = true;
            api('POST', '/api/settings/calendars', { base_url: url.value.trim(), username: user.value.trim(), password: pw.value, label: label.value.trim(), calendars: picker.value() })
              .then(function () { pw.value = ''; HK.toast(T('Kalender verbunden')); form.textContent = ''; done(); })
              .catch(function (err) { save.disabled = false; status(st, err.message, 'err'); });
          });
        })
        .catch(function (err) { status(st, err.message, 'err'); })
        .then(function () { test.disabled = false; });
    });
  }

  function accountCard(a, reload, sb) {
    var card = el('div', 'es-card hk-acc'), name = a.label || a.username;
    var head = HK.sp.row(name, a.username + ' · ' + a.base_url.replace(/^https?:\/\//, '').split('/')[0], el('span', 'es-tag es-tag-ok', T('Passwort gespeichert')), { icon: 'calendar', cls: 'hk-acc-head' });
    card.appendChild(head);
    card.appendChild(el('div', 'es-card-sh', T('Kalender')));
    var saved = a.calendars, picker = null;
    function norm(l) { return JSON.stringify(l.map(function (c) { return { href: c.href, name: (c.name || '').trim(), color: (/^#[0-9a-f]{6}$/i.test(c.color || '') ? c.color : '#4184e4').toLowerCase(), show: c.show !== false }; })); }
    function same() { return norm(picker.value()) === norm(saved); }
    function setPicker(cals) { var np = calPicker(cals, function () { sb.refresh(); }); if (picker) card.replaceChild(np, picker); else card.insertBefore(np, st); picker = np; }
    var st = el('div', 'hk-status es-card-m'); st.setAttribute('role', 'status'); st.dataset.m = '1'; card.appendChild(st);
    setPicker(saved);
    var ft = el('div', 'es-card-f'), more = el('button', 'btn', T('Neu einlesen')), pwb = el('button', 'btn', T('Passwort ändern')), del = el('button', 'btn btn-danger', T('Entfernen'));
    ft.appendChild(el('span', 'es-card-fh'));
    [more, pwb, del].forEach(function (b) { b.type = 'button'; ft.appendChild(b); });
    card.appendChild(ft);
    sb.add({ label: T('Kalender „{name}“', { name: name }), dirty: function () { return !!picker && !same(); },
             reset: function () { setPicker(saved); status(st, ''); },
             save: function () {
               status(st, T('Speichere …'));
               var v = picker.value();
               return api('PATCH', '/api/settings/calendars/' + a.id, { calendars: v }).then(function (r) {
                 saved = (r && r.calendars) || v; setPicker(saved); status(st, T('✓ Gespeichert'), 'ok');
               }).catch(function (err) { status(st, err.message, 'err'); throw err; });
             } });
    more.addEventListener('click', function () {          // neu angelegte Kalender des Kontos holen
      status(st, T('Lese Kalender …'));
      api('POST', '/api/settings/calendars/test', { id: a.id }).then(function (d) {
        var cur = picker.value(), by = {}; cur.forEach(function (c) { by[c.href] = c; });
        var merged = d.calendars.map(function (c) { return by[c.href] ? Object.assign({}, c, by[c.href]) : Object.assign({}, c, { show: false }); });
        setPicker(merged); sb.refresh();
        status(st, T('{n} Kalender eingelesen.', { n: d.calendars.length }), 'ok');
      }).catch(function (err) { status(st, err.message, 'err'); });
    });
    pwb.addEventListener('click', function () {
      if (card.querySelector('.hk-cal-pw')) { card.querySelector('.hk-cal-pw input').focus(); return; }
      var pw = input('password', '', T('Neues App-Passwort')); pw.autocomplete = 'new-password'; pw.setAttribute('aria-label', T('Neues App-Passwort'));
      var ok = el('button', 'btn btn-primary', T('Prüfen & speichern')); ok.type = 'button';
      var row = el('div', 'es-setup hk-cal-pw'), bar = el('div', 'hk-actions'); bar.appendChild(pw); bar.appendChild(ok); row.appendChild(bar);
      card.insertBefore(row, st); pw.focus();
      ok.addEventListener('click', function () {
        status(st, T('Prüfe …'));
        api('PATCH', '/api/settings/calendars/' + a.id, { password: pw.value }).then(function () { pw.value = ''; row.remove(); status(st, T('✓ Neues Passwort gespeichert'), 'ok'); })
          .catch(function (err) { status(st, err.message, 'err'); });
      });
    });
    del.addEventListener('click', function () {
      if (!confirm(T('Kalender-Zugang „{name}“ entfernen? (Die Termine im Kalender selbst bleiben erhalten.)', { name: name }))) return;
      api('DELETE', '/api/settings/calendars/' + a.id).then(reload).catch(function (err) { status(st, err.message, 'err'); });
    });
    return card;
  }
  // --- Abschnitt "Apps & Geraete": Zugangsschluessel fuer die iOS-App (Teilen, Widget) ---------
  var fDate = new Intl.DateTimeFormat(window.SAGA_LOCALE, { day: '2-digit', month: '2-digit', year: 'numeric' });
  function tokenSection(body) {
    var sec = el('section', 'hk-set hk-set-apps'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Apps & Geräte')));
    var lead = el('p', 'hk-hint es-lead', T('Wo du angemeldet bist und wie neue Apps dazukommen.') + ' '), lm = HK.sp.more(T('Mehr dazu'),
      T('Angemeldete Apps bleiben angemeldet. Zu jeder App gehört ein kleiner Schlüssel für Widget, Teilen und Kurzbefehle (darf nur ablegen und „Heute“ lesen). Verlorenes Gerät → abmelden, dann ist beides weg.'));
    lead.appendChild(lm.link); sec.appendChild(lead); sec.appendChild(lm.text);
    // App per QR-Code anmelden: Code gilt 2 Minuten und einmal; die App uebernimmt daraus auch die Server-Adresse.
    // 3660: nach dem Scan wartet die App, bis hier "Zulassen" geklickt wird (90 s) - erst dann bekommt sie ihr Token.
    var qrBtn = el('button', 'btn btn-primary', T('QR-Code zeigen')); qrBtn.type = 'button'; qrBtn.id = 'hk-qr-go';
    var gq = HK.sp.group(); gq.box.classList.add('ap-g-qr'); sec.appendChild(gq.box);
    gq.card.appendChild(HK.sp.row(T('Neue App anmelden'), T('QR-Code in der Saga-App scannen. Danach bestätigst du das Gerät hier, erst dann ist es angemeldet.'), qrBtn, { icon: 'qr', cls: 'ap-qr-row' }));
    var qrBox = el('div', 'hk-qr es-setup'); qrBox.hidden = true; gq.card.appendChild(qrBox);
    var qrTimer = null, qrRun = 0;
    function qrStop() { qrRun++; if (qrTimer) { clearTimeout(qrTimer); qrTimer = null; } }
    var PLAT = { ios: 'iOS', macos: 'macOS', android: 'Android', linux: 'Linux' };
    qrBtn.addEventListener('click', function () {
      qrStop(); qrBtn.disabled = true;
      api('POST', '/api/settings/pair').then(function (d) {
        var run = ++qrRun;
        qrBox.textContent = ''; qrBox.hidden = false;
        var img = el('img'); img.src = d.qr; img.alt = T('QR-Code zum Anmelden der App'); img.width = 220; img.height = 220;
        var txt = el('div'), st = el('p', 'hk-status'), intro = el('p', null, T('In der App (iPhone, iPad, Android) auf „Mit QR-Code anmelden“ tippen und diesen Code scannen – oder mit der Kamera-App scannen.'));
        txt.appendChild(intro);
        // Kopplungslink fuer Desktop-Apps (Mac, Linux): gleicher Code, gleiche Regeln (2 Minuten, einmal)
        var lnk = null;
        if (d.link) {
          lnk = el('div', 'hk-qr-link');
          lnk.appendChild(el('p', 'hk-hint', T('Mac- oder Linux-App: Link kopieren und in der App bei der Anmeldung als Kopplungslink einfügen.')));
          var row = el('div', 'hk-actions'), li = el('input', 'hk-in hk-tokval'); li.type = 'text'; li.readOnly = true; li.value = d.link;
          li.setAttribute('aria-label', T('Kopplungslink'));
          var cp = el('button', 'btn', T('Link kopieren')); cp.type = 'button';
          cp.addEventListener('click', function () {
            li.select();
            (navigator.clipboard ? navigator.clipboard.writeText(d.link) : Promise.reject()).then(function () { HK.toast(T('Kopiert')); },
              function () { try { document.execCommand('copy'); HK.toast(T('Kopiert')); } catch (e) { /* markiert - selbst kopieren */ } });
          });
          row.appendChild(li); row.appendChild(cp); lnk.appendChild(row); txt.appendChild(lnk);
        }
        var warn = el('p', 'hk-hint', T('Der Code gilt 2 Minuten und nur einmal. Zeig ihn niemandem. Nach dem Scan musst du die Anmeldung hier bestätigen.'));
        txt.appendChild(warn);
        var ask = el('div', 'hk-pair-ask'); ask.hidden = true; ask.setAttribute('role', 'alert');
        txt.appendChild(ask); txt.appendChild(st); qrBox.appendChild(img); qrBox.appendChild(txt);
        var end = Date.now() + d.expires_in * 1000, shown = false, busy = false;
        function hideCode() { img.remove(); intro.remove(); warn.remove(); if (lnk) { lnk.remove(); lnk = null; } }
        function finish(msg, cls) { qrStop(); hideCode(); ask.hidden = true; status(st, msg, cls); }
        function showAsk(s) {
          if (shown) return;
          shown = true; hideCode(); ask.textContent = ''; ask.hidden = false;
          var rq = s.request || {}, plat = PLAT[rq.platform] || T('unbekannte Plattform');
          ask.appendChild(el('p', 'hk-pair-q', T('Gerät „{name}“ ({platform}) von {ip} ({where}) möchte sich als {user} anmelden.', {
            name: rq.device || 'App', platform: plat, ip: rq.ip || '?',
            where: rq.same_ip ? T('gleiche Adresse wie dieser Browser') : T('andere Adresse'), user: s.user || '' })));
          ask.appendChild(el('p', 'hk-hint', T('Nur zulassen, wenn deine App gerade „Bitte im Browser bestätigen“ zeigt. Sonst – oder wenn du das Gerät nicht kennst – ablehnen.')));
          var bar = el('div', 'hk-actions'), yes = el('button', 'btn btn-primary hk-pair-allow', T('Zulassen')),
              no = el('button', 'btn btn-danger hk-pair-deny', T('Ablehnen'));
          yes.type = no.type = 'button';
          function decide(allow) {
            if (busy) return;
            busy = true; yes.disabled = no.disabled = true;
            api('POST', '/api/settings/pair/' + encodeURIComponent(d.id) + '/decide', { allow: allow }).then(function () {
              if (!allow) finish(T('Abgelehnt – das Gerät wurde nicht angemeldet.'), 'err');
              else { ask.hidden = true; status(st, T('Zugelassen – die App meldet sich gerade an …'), 'ok'); }
            }).catch(function (err) { busy = false; yes.disabled = no.disabled = false; HK.toast(err.message); });
          }
          yes.addEventListener('click', function () { decide(true); });
          no.addEventListener('click', function () { decide(false); });
          bar.appendChild(yes); bar.appendChild(no); ask.appendChild(bar);
        }
        function tick() {
          if (run !== qrRun) return;
          api('GET', '/api/settings/pair/' + encodeURIComponent(d.id)).then(function (s) {
            if (run !== qrRun) return;
            var state = s.state || (s.used_by ? 'done' : s.expired ? 'expired' : 'open');
            if (state === 'done') { finish(T('✓ „{name}“ ist angemeldet.', { name: s.used_by || (s.request && s.request.device) || 'App' }), 'ok'); load(); return; }
            if (state === 'expired') { finish(T('Abgelaufen – bei Bedarf einen neuen Code erzeugen.'), 'err'); return; }
            if (state === 'denied') { finish(T('Abgelehnt – das Gerät wurde nicht angemeldet.'), 'err'); return; }
            if (state === 'conflict') { finish(T('Zwei Geräte haben diesen Code gescannt – aus Sicherheitsgründen abgebrochen. Bitte neuen Code erzeugen.'), 'err'); return; }
            if (state === 'waiting') { showAsk(s); status(st, T('Noch {n} s für die Entscheidung …', { n: s.expires_in })); }
            else if (state === 'approved') { ask.hidden = true; status(st, T('Zugelassen – die App meldet sich gerade an …'), 'ok'); }
            else status(st, T('Noch {n} s gültig …', { n: Math.max(0, Math.round((end - Date.now()) / 1000)) }));
            qrTimer = setTimeout(tick, state === 'open' ? 2000 : 1000);      // ab dem Scan jede Sekunde
          }).catch(function () { if (run === qrRun) qrTimer = setTimeout(tick, 2000); });
        }
        tick();
      }).catch(function (err) { HK.toast(err.message); }).then(function () { qrBtn.disabled = false; });
    });
    // 3681 (A2): angemeldete Geraete - ein Eintrag je Geraet mit allen Aktionen; darunter die von Hand erzeugten Schluessel
    var gd = HK.sp.group(T('Angemeldete Geräte')); gd.box.classList.add('ap-g-dev'); sec.appendChild(gd.box);
    var devs = gd.card, cnt = el('span', 'es-count'); cnt.setAttribute('aria-hidden', 'true'); gd.box.firstChild.appendChild(document.createTextNode(' ')); gd.box.firstChild.appendChild(cnt);
    var gk = HK.sp.group(T('Weitere Schlüssel'), T('Von Hand erzeugte Schlüssel, z. B. für Kurzbefehle oder Skripte. Sie gehören zu keinem angemeldeten Gerät.'));
    gk.box.classList.add('ap-g-key'); sec.appendChild(gk.box);
    var list = gk.card;
    var out = el('div'); out.id = 'hk-newkey'; gk.box.appendChild(out);
    var nm = el('input', 'hk-in'); nm.type = 'text'; nm.maxLength = 60; nm.placeholder = T('Name, z. B. „Kurzbefehle“'); nm.setAttribute('aria-label', T('Name'));
    var add = el('button', 'btn', T('Schlüssel erzeugen')); add.type = 'button';
    var addRow = HK.sp.row(T('Neuer Schlüssel'), null, [nm, add], { cls: 'es-fieldrow ap-addkey' });
    function when(t) { return fDate.format(new Date(t * 1000)); }
    var LONG = 90 * 86400;                                    // "Lange nicht benutzt": letzte Nutzung (sonst Anmeldung) ueber 90 Tage her
    function load() {
      api('GET', '/api/settings/apps').then(function (d) {
        devs.textContent = ''; list.textContent = ''; if (d.devices.length) cnt.dataset.n = String(d.devices.length); else delete cnt.dataset.n;
        if (!d.devices.length) devs.appendChild(el('p', 'hk-hint es-pad', T('Keine App angemeldet.')));
        d.devices.forEach(function (k) {
          var nmN = el('span'); nmN.appendChild(el('span', 'ap-name', k.name));                    // Name immer als Text (kein HTML)
          if (k.current) { nmN.appendChild(document.createTextNode(' ')); nmN.appendChild(HK.sp.tag('ok', T('Dieses Gerät'))); }   // BUG-046
          if (!k.current && (k.last_used || k.created) < Date.now() / 1000 - LONG) { nmN.appendChild(document.createTextNode(' ')); nmN.appendChild(HK.sp.tag('warn', T('Lange nicht benutzt'))); }
          if (k.prefix) { nmN.appendChild(document.createTextNode(' ')); nmN.appendChild(el('code', 'ap-prefix', k.prefix + '…')); }   // unterscheidet gleich benannte
          var info = T('angemeldet {date}', { date: when(k.created) }) + (k.last_used ? ' · ' + T('zuletzt aktiv {date}', { date: when(k.last_used) }) : '') +
            (k.key ? ' · ' + T('mit Widget-Schlüssel') : '');
          var rv = el('button', 'btn btn-danger', T('Abmelden')); rv.type = 'button';
          rv.addEventListener('click', function () {
            if (!confirm(k.current ? T('Das ist dieses Gerät. „{name}“ abmelden? Du wirst hier sofort abgemeldet und musst dich neu anmelden.', { name: k.name })
                                   : T('„{name}“ abmelden? Die App muss sich neu anmelden; Widget und Teilen auf diesem Gerät verlieren den Zugang.', { name: k.name }))) return;
            api('DELETE', '/api/settings/devices/' + k.id).then(function () { if (k.current) location.reload(); else load(); })
              .catch(function (err) { HK.toast(err.message); });
          });
          devs.appendChild(HK.sp.row(nmN, info, rv, { icon: k.current ? 'monitor' : 'smartphone', cls: 'ap-dev' }));
        });
        if (d.devices.length) devs.appendChild(el('div', 'es-card-f')).appendChild(el('span', 'es-card-fh', T('Ein Gerät verloren? Abmelden trennt es sofort.')));
        if (!d.keys.length) list.appendChild(el('p', 'hk-hint es-pad', T('Keine.')));
        d.keys.forEach(function (k) {
          var nmN = el('span'); nmN.appendChild(el('span', 'ap-name', k.name)); nmN.appendChild(document.createTextNode(' ')); nmN.appendChild(el('code', 'ap-prefix', k.prefix + '…'));
          var rv = el('button', 'btn btn-danger', T('Widerrufen')); rv.type = 'button';
          rv.addEventListener('click', function () {
            if (!confirm(T('Schlüssel „{name}“ widerrufen?', { name: k.name }))) return;
            api('DELETE', '/api/settings/tokens/' + k.id).then(load).catch(function (err) { HK.toast(err.message); });
          });
          list.appendChild(HK.sp.row(nmN, T('erstellt {date}', { date: when(k.created) }) + ' · ' + (k.last_used ? T('zuletzt benutzt {date}', { date: when(k.last_used) }) : T('noch nie benutzt')), rv, { icon: 'key', cls: 'ap-key' }));
        });
        list.appendChild(addRow);
      }).catch(function (err) { devs.textContent = T('Nicht geladen: {err}', { err: err.message }); });
    }
    add.addEventListener('click', function () {
      add.disabled = true;
      api('POST', '/api/settings/tokens', { name: nm.value.trim() }).then(function (d) {
        nm.value = ''; out.textContent = '';
        var box = el('div', 'hk-newtok');
        box.appendChild(el('p', null, T('Neuer Schlüssel für „{name}“ – nur jetzt sichtbar!', { name: d.name })));
        var code = el('input', 'hk-in hk-tokval'); code.type = 'text'; code.readOnly = true; code.value = d.token; code.setAttribute('aria-label', T('Schlüssel')); box.appendChild(code);
        var cp = el('button', 'btn', T('Kopieren')); cp.type = 'button'; box.appendChild(cp);
        cp.addEventListener('click', function () {
          code.select();
          (navigator.clipboard ? navigator.clipboard.writeText(d.token) : Promise.reject()).then(function () { HK.toast(T('Kopiert')); }, function () { document.execCommand('copy'); HK.toast(T('Kopiert')); });
        });
        if (H.has('token')) {
          var use = el('button', 'btn', T('In dieser App verwenden')); use.type = 'button';
          use.addEventListener('click', function () { toApp({ action: 'token', token: d.token }); use.textContent = T('✓ Übergeben'); use.disabled = true; });
          box.appendChild(use);
        }
        out.appendChild(box); code.focus(); code.select(); load();
      }).catch(function (err) { HK.toast(err.message); }).then(function () { add.disabled = false; });
    });
    load();
  }

  // Sprache der Web-Oberflaeche (Konto-Einstellung; "Automatisch" = Wahl auf der Anmeldeseite, Standard des Servers
  // bzw. Browsersprache). Erreichbar auch ueber Benutzermenue -> "Sprache" (openSettings('lang')). Auswahl speichert sofort
  // (die Seite laedt danach neu, damit alles in der neuen Sprache steht).
  var focusLang = false;
  function langField(box, a) {
    var g = HK.sp.group(T('Sprache')); box.appendChild(g.box);
    var sel = el('select', 'hk-in'); sel.id = 'hk-lang'; sel.setAttribute('aria-label', T('Sprache'));
    var names = {};
    (a.langs || []).forEach(function (l) { names[l.code] = l.name; });
    (a.langs || []).forEach(function (l) {
      // "Automatisch (Deutsch)": was "automatisch" gerade ergibt (nur ohne feste Konto-Sprache bekannt)
      var lbl = l.code ? l.name : (a.lang ? T('Automatisch') : T('Automatisch ({lang})', { lang: names[a.lang_active] || a.lang_active }));
      var o = el('option', null, lbl); o.value = l.code;
      if (l.code) o.lang = l.code;
      sel.appendChild(o);
    });
    sel.value = a.lang || '';
    var st = el('div', 'hk-status es-card-m'); st.setAttribute('role', 'status'); st.dataset.m = '1';
    sel.addEventListener('change', function () {
      sel.disabled = true;
      api('PUT', '/api/account/lang', { lang: sel.value }).then(function () { location.reload(); })
        .catch(function (err) { sel.disabled = false; status(st, err.message, 'err'); });
    });
    var more = HK.sp.more(T('Mehr dazu'), T('Gilt für dieses Konto auf allen Geräten. „Automatisch“ nimmt die Sprache, die auf der Anmeldeseite gewählt wurde, sonst die des Browsers.'));
    var d = el('span'); d.appendChild(document.createTextNode(T('Gilt für dieses Konto auf allen Geräten.') + ' ')); d.appendChild(more.link);
    var row = HK.sp.row(T('Sprache der Oberfläche'), d, sel, { label: true }); row.appendChild(more.text);
    g.card.appendChild(row); g.card.appendChild(st);
    if (focusLang) { focusLang = false; setTimeout(function () { g.box.scrollIntoView({ block: 'nearest' }); sel.focus(); }, 0); }
  }

  // Oeffentlicher Name (Veroeffentlichen): Zeile in "Name & Kontakt" - steht in jeder oeffentliche Adresse /@name/..., nie der
  // Anmeldename. Pruefung (gueltig + frei) schon beim Tippen, Ergebnis direkt unter dem Feld, dazu live "Neue Adresse: ... (bisher
  // ...)"; Rueckfrage nur beim Aendern eines Namens mit oeffentlichen Seiten. Speichert ueber den Speicherbalken (PUT mit dem
  // ganzen Namen, eigene Rueckfragen), "Aendern ..." klappt das Feld auf.
  function publicNameField(card, sb) {
    var host = el('div', 'hk-pubname'); card.appendChild(host);
    api('GET', '/api/account/public-name').then(function (p) {
      var inp = input('text', p.name || '', p.suggested || ''); inp.maxLength = 32; inp.spellcheck = false; inp.setAttribute('autocapitalize', 'off');
      inp.setAttribute('aria-label', T('Öffentlicher Name'));
      var col = el('div', 'pub-fcol'), fm = el('p', 'hk-fieldmsg'), st = el('div', 'hk-status'), live = el('p', 'pub-newurl');
      st.setAttribute('role', 'status');
      col.appendChild(inp); col.appendChild(fm); col.appendChild(st); col.appendChild(live);
      var setErr = HK.fieldMsg(inp, fm, '');
      var hint = el('span'), warn = el('p', 'pub-warn es-row-x'); warn.hidden = true;
      var cur = el('span', 'es-row-v'), chg = el('button', 'btn', p.name ? T('Ändern …') : T('Festlegen …')); chg.type = 'button'; chg.setAttribute('aria-expanded', 'false');
      var row = HK.sp.row(T('Öffentlicher Name'), hint, [cur, chg], { cls: 'es-pubname' }); host.appendChild(row); row.appendChild(warn);
      var ed = el('div', 'es-setup es-pubedit'); ed.appendChild(col); host.appendChild(ed);
      var cnc = el('button', 'btn', T('Abbrechen')); cnc.type = 'button'; ed.appendChild(cnc);
      var editing = false, valid = false;
      function openEd(on, f) { editing = on; ed.hidden = !on; chg.hidden = on; chg.setAttribute('aria-expanded', on ? 'true' : 'false'); if (on && f) inp.focus(); else if (!on && f) chg.focus(); }
      function urlFor(n) { return (p.url ? p.url.replace(/\/@[^\/]*$/, '') : location.origin) + '/@' + n; }
      function showHint() {
        hint.textContent = ''; cur.textContent = p.name ? '@' + p.name : T('Noch nicht festgelegt');
        warn.hidden = true; warn.textContent = '';
        if (p.name && p.is_login && p.name === inp.value.trim().toLowerCase()) {   // 2.4: frueher gewaehlter Name = Anmeldename
          warn.textContent = T('Dein öffentlicher Name ist dein Anmeldename – er steht in öffentlichen Adressen und ist für andere Saga-Server sichtbar. Wähle besser einen anderen; alte Links auf veröffentlichte Seiten funktionieren danach nicht mehr.');
          warn.hidden = false;
        }
        var more = HK.sp.more(T('Mehr dazu'), '');
        more.text.textContent = '';
        if (p.name) more.text.appendChild(HK.fmtNodes(T('Steht in den Adressen deiner öffentlichen Seiten ({url}). Beim Ändern funktionieren alte Links nicht mehr.'), { url: HK.urlNode(p.url) }));
        else more.text.textContent = T('Steht in den Adressen deiner öffentlichen Seiten (…/@name/…) und ist für alle sichtbar – nicht dein Anmeldename. Wird beim ersten Veröffentlichen festgelegt.');
        hint.appendChild(document.createTextNode(T('Erscheint in den Adressen deiner öffentlichen Seiten.') + ' ')); hint.appendChild(more.link);
        if (more.text.parentNode !== row) { if (row.querySelector('.es-pub-x')) row.querySelector('.es-pub-x').remove(); more.text.classList.add('es-pub-x'); row.appendChild(more.text); }
      }
      function showLive(v) {
        live.textContent = ''; live.hidden = !(v && p.name && v !== p.name);
        if (!live.hidden) live.appendChild(HK.fmtNodes(T('Neue Adresse: {url} (bisher {old})'), { url: HK.urlNode(urlFor(v)), old: HK.urlNode(p.url) }));
      }
      showHint(); showLive(''); openEd(editing);
      var tmr = null;
      function dirty() { var v = inp.value.trim().toLowerCase(); return editing && v !== '' && v !== (p.name || ''); }
      function check() {
        var v = inp.value.trim().toLowerCase();
        clearTimeout(tmr); valid = false; status(st, ''); setErr('');      // alte Meldung verschwindet beim Weitertippen
        showLive(v); sb.refresh();
        if (!v || v === p.name) return;
        tmr = setTimeout(function () {
          api('PUT', '/api/account/public-name', { name: v, check: true }).then(function (r) {
            if (inp.value.trim().toLowerCase() !== v) return;
            if (r.ok) status(st, T('✓ Frei'), 'ok'); else setErr(r.error);
            valid = !!r.ok;
          }).catch(function (err) { setErr(err.message); });
        }, 250);
      }
      inp.addEventListener('input', check);
      inp.addEventListener('keydown', function (e) { if (e.key === 'Enter' && dirty()) { e.preventDefault(); sb.submit(); } });
      chg.addEventListener('click', function () { openEd(true, true); sb.refresh(); });
      cnc.addEventListener('click', function () { clearTimeout(tmr); inp.value = p.name || ''; valid = false; status(st, ''); setErr(''); showLive(''); openEd(false, true); sb.refresh(); });
      function put(v) {
        return api('PUT', '/api/account/public-name', { name: v }).then(function (d) {
          p.name = d.name; p.url = d.url; p.fed_loss = null; inp.value = d.name; showHint(); showLive(''); status(st, T('✓ Gespeichert'), 'ok'); openEd(false); sb.refresh();
        }).catch(function (err) { status(st, ''); setErr(err.message); throw err; });
      }
      sb.add({ label: T('Öffentlicher Name'), dirty: dirty,
        reset: function () { clearTimeout(tmr); inp.value = p.name || ''; valid = false; status(st, ''); setErr(''); showLive(''); openEd(false); },
        save: function () {
          var v = inp.value.trim().toLowerCase();
          if (!valid) { inp.focus(); return Promise.reject(new Error('')); }
          // 2.5 (W03): Server mit aelterer Saga-Version kennen kein Umbenennen - Freigaben von dort enden mit dem alten Namen
          var loss = (p.fed_loss && p.fed_loss.n && v !== p.name) ? p.fed_loss : null;
          var links = p.name && v !== p.name && p.published;
          if (!links && !loss) return put(v);
          var txt = [];
          if (links) txt.push(T('Links auf deine veröffentlichten Seiten ändern sich. Alte Links funktionieren nicht mehr.'));
          if (loss) txt.push(T('{n} {n:mit dir geteilte Seite|mit dir geteilte Seiten} von anderen Saga-Servern ({hosts}) {n:ist|sind} danach nicht mehr für dich freigegeben, weil diese Server eine ältere Saga-Version haben. Die Eigentümer müssen neu teilen.',
                               { n: loss.n, hosts: loss.hosts.join(', ') }));
          return HK.ask({ title: p.name ? T('Öffentlichen Namen ändern?') : T('Öffentlichen Namen festlegen?'), ok: p.name ? T('Ändern') : T('Festlegen'),
                   text: txt.join(' ') })
            .then(function (yes) { if (yes) return put(v); inp.focus(); return Promise.reject(new Error('')); });
        } });
    }).catch(function () { host.remove(); });
  }

  // --- Foederation 2.3 (saga/fed_dir.py): "In Adressbuechern verbundener Server erscheinen" (Standard an) ----------------
  // Nur sichtbar, wenn der Server mit anderen Saga-Servern verbunden ist. Gezeigt werden dort Anzeigename, Profilbild und
  // eine zufaellige Kennung - nie Anmeldename, E-Mail oder Gruppen. Schalter: speichert sofort (PUT {directory}).
  function fedField(box) {
    api('GET', '/api/account/federation').then(function (f) {
      if (!f.federation) return;
      var g = HK.sp.group(T('Sichtbarkeit')); g.box.classList.add('hk-fedsec'); box.appendChild(g.box);
      var i = HK.sp.sw(f.directory); i.id = 'hk-fed-dir';
      var st = el('div', 'hk-status es-card-m'); st.setAttribute('role', 'status'); st.dataset.m = '1';
      var more = HK.sp.more(T('Mehr dazu'), T('Personen auf verbundenen Saga-Servern finden dich dann über deinen Anzeigenamen (für Chats und zum Teilen). Sichtbar sind nur Anzeigename, Profilbild und eine zufällige Kennung – nie dein Anmeldename, deine E-Mail-Adresse oder deine Gruppen.'));
      var d = el('span'); d.appendChild(document.createTextNode(T('Andere Saga-Server können dich per Namen finden und anschreiben.') + ' ')); d.appendChild(more.link);
      var row = HK.sp.row(T('In Adressbüchern verbundener Server erscheinen'), d, i, { label: true }); row.appendChild(more.text);
      g.card.appendChild(row);
      if (f.handle) g.card.appendChild(HK.sp.row(T('Deine Kennung für andere Server: {h}', { h: f.handle }), null, null));
      g.card.appendChild(st);
      i.addEventListener('change', function () {
        i.disabled = true;
        api('PUT', '/api/account/federation', { directory: i.checked }).then(function (d) {
          i.checked = !!d.directory; status(st, T('✓ Gespeichert'), 'ok');
        }).catch(function (err) { i.checked = !i.checked; status(st, err.message, 'err'); }).then(function () { i.disabled = false; });
      });
    }).catch(function () {});
  }

  // --- Profilbild (saga/avatars.py): im Benutzer-Knopf oben und unter Einstellungen -> Konto ------------------------
  function hueOf(s) { var h = 0; s = String(s || ''); for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360; return h; }
  function headAvatar(url) {
    var av = btn.querySelector('.hk-user-av');
    if (!av) {                                            // "👤 Name ▾": das Symbol wird zum Platz fuer das Profilbild
      var first = btn.firstChild;
      av = el('span', 'hk-user-av', '👤'); av.setAttribute('aria-hidden', 'true');
      if (first && first.nodeType === 3 && first.nodeValue.indexOf('👤') >= 0) first.nodeValue = first.nodeValue.replace('👤', '');
      btn.insertBefore(av, btn.firstChild);
    }
    var old = av.querySelector('.hk-av-img'); if (old) old.remove();
    av.classList.remove('hk-av-on');
    HK.avatarImg(av, url, 24);
  }
  if (btn.dataset.avatar) headAvatar(btn.dataset.avatar);
  else (function () {                                   // Design-Runde (VD-16): ohne Profilbild die Initiale statt Emoji 👤
    var first = btn.firstChild, nm = (btn.dataset.name || '').trim();
    if (!nm || !first || first.nodeType !== 3 || first.nodeValue.indexOf('👤') < 0) return;
    first.nodeValue = first.nodeValue.replace('👤', '');
    var av = el('span', 'hk-user-av hk-user-ini', nm.charAt(0).toUpperCase()); av.setAttribute('aria-hidden', 'true');
    av.style.background = 'hsl(' + hueOf(btn.dataset.user || nm) + ' 45% 36%)';
    btn.insertBefore(av, btn.firstChild);
  })();

  // Zuschneiden im Browser: quadratischer Ausschnitt (verschieben + zoomen), heraus kommt ein 512er-PNG. Der Server
  // kodiert es noch einmal neu (Groessen, ohne Metadaten).
  function cropDialog(file) {
    return new Promise(function (resolve) {
      var url = URL.createObjectURL(file), img = new Image();
      img.onerror = function () {
        URL.revokeObjectURL(url);
        // HEIC (iPhone) zeigen nur manche Browser an: dann ungeschnitten hochladen, der Server schneidet mittig zu
        if (/^image\/hei[cf]$/i.test(file.type) || /\.hei[cf]$/i.test(file.name || '')) { resolve(file); return; }
        HK.toast(T('Das Bild ließ sich nicht lesen.')); resolve(null);
      };
      img.onload = function () {
        var ov = el('div', 'hk-modal'); ov.setAttribute('role', 'dialog'); ov.setAttribute('aria-modal', 'true'); ov.setAttribute('aria-label', T('Profilbild zuschneiden'));
        var card = el('div', 'hk-dialog'), head = el('div', 'hk-dlg-head'); head.appendChild(el('h2', null, T('Profilbild zuschneiden')));
        var bd = el('div', 'hk-dlg-body hk-crop'), stage = el('div', 'hk-crop-stage'), cv = el('canvas'), ring = el('div', 'hk-crop-ring');
        cv.width = cv.height = 560; stage.appendChild(cv); stage.appendChild(ring);
        var zoom = el('input', 'hk-range'); zoom.type = 'range'; zoom.min = '1'; zoom.max = '4'; zoom.step = '0.01'; zoom.value = '1'; zoom.setAttribute('aria-label', T('Zoom'));
        bd.appendChild(stage); bd.appendChild(zoom); bd.appendChild(el('p', 'hk-hint', T('Ziehen zum Verschieben, Regler zum Vergrößern.')));
        var bar = el('div', 'hk-actions'), ok = el('button', 'btn btn-primary', T('Übernehmen')), no = el('button', 'btn', T('Abbrechen'));
        ok.type = no.type = 'button'; bar.appendChild(no); bar.appendChild(ok); bd.appendChild(bar);
        card.appendChild(head); card.appendChild(bd); ov.appendChild(card); document.body.appendChild(ov);
        var W = img.naturalWidth, H = img.naturalHeight, base = Math.min(W, H), z = 1, cx = W / 2, cy = H / 2;
        function clamp() { var half = base / z / 2; cx = Math.min(Math.max(cx, half), W - half); cy = Math.min(Math.max(cy, half), H - half); }
        function draw(target, n) {
          var g = target.getContext('2d'), side = base / z; clamp();
          g.clearRect(0, 0, n, n); g.imageSmoothingQuality = 'high';
          g.drawImage(img, cx - side / 2, cy - side / 2, side, side, 0, 0, n, n);
        }
        draw(cv, 560);
        zoom.addEventListener('input', function () { z = parseFloat(zoom.value) || 1; draw(cv, 560); });
        var drag = null;
        stage.addEventListener('pointerdown', function (e) { drag = { x: e.clientX, y: e.clientY, cx: cx, cy: cy }; stage.setPointerCapture(e.pointerId); });
        stage.addEventListener('pointermove', function (e) {
          if (!drag) return;
          var k = (base / z) / stage.clientWidth;          // Bildpunkte je Bildschirmpunkt
          cx = drag.cx - (e.clientX - drag.x) * k; cy = drag.cy - (e.clientY - drag.y) * k; draw(cv, 560);
        });
        stage.addEventListener('pointerup', function () { drag = null; });
        stage.addEventListener('wheel', function (e) { e.preventDefault(); zoom.value = String(Math.min(4, Math.max(1, z * (e.deltaY < 0 ? 1.1 : 0.9)))); zoom.dispatchEvent(new Event('input')); }, { passive: false });
        function done(v) { ov.remove(); URL.revokeObjectURL(url); document.removeEventListener('keydown', key, true); resolve(v); }
        function key(e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(null); } }
        document.addEventListener('keydown', key, true);
        no.addEventListener('click', function () { done(null); });
        ok.addEventListener('click', function () {
          var out = document.createElement('canvas'); out.width = out.height = 512; draw(out, 512);
          out.toBlob(function (b) { done(b); }, 'image/png');
        });
        ok.focus();
      };
      img.src = url;
    });
  }

  function avatarField(box, a) {
    var g = HK.sp.group(T('Profilbild')); g.box.classList.add('hk-avsec'); box.appendChild(g.box); var wrap = g.card;
    var pic = el('span', 'hk-avset-pic', String(a.name || a.username || '?').trim().charAt(0).toUpperCase());
    pic.setAttribute('aria-hidden', 'true'); pic.style.setProperty('--cm-h', String(hueOf(a.username)));   // Laufzeitwert (Farbton je Konto), wie bisher
    var up = el('button', 'btn', T('Bild hochladen …')), rm = el('button', 'btn btn-danger', T('Eigenes Bild entfernen'));
    up.type = rm.type = 'button';
    var file = el('input'); file.type = 'file'; file.accept = 'image/png,image/jpeg,image/gif,image/webp,image/heic,image/heif,.heic,.heif'; file.hidden = true;
    var info = el('span'), top = HK.sp.row(info, T('Erscheint in Chats, Kommentaren und beim Teilen.'), [up, rm, file], { cls: 'es-avrow' });
    top.insertBefore(pic, top.firstChild); wrap.appendChild(top);
    var st = el('div', 'hk-status es-card-m'); st.setAttribute('role', 'status'); st.dataset.m = '1';
    var GHINT = T('Ab Werk aus. Eingeschaltet schickt der Server einen Hash (SHA-256) deiner E-Mail-Adresse an Gravatar (Automattic, USA), um dort nach einem Bild zu fragen. Er speichert das Ergebnis zwischen – dein Browser und die Apps fragen nie direkt bei Gravatar.');
    function sw(name, desc, more) {
      var i = HK.sp.sw(false), d = el('span'); d.appendChild(document.createTextNode(desc + ' '));
      var m = more ? HK.sp.more(T('Was wird dabei gesendet?'), more) : null; if (m) d.appendChild(m.link);
      var r = HK.sp.row(name, d, i, { label: true }); if (m) r.appendChild(m.text);
      wrap.appendChild(r); return i;
    }
    var gsw = sw(T('Gravatar verwenden, wenn ich kein eigenes Bild habe'), T('Nur wenn du kein eigenes Bild hast.'), GHINT);
    var psw = sw(T('Auch auf meinen veröffentlichten Seiten zeigen'), T('Besucher deiner öffentlichen Seiten sehen dein Bild.'));
    wrap.appendChild(st);
    var SRC = { upload: T('Eigenes Bild'), sso: T('Bild vom Anmeldedienst'), gravatar: 'Gravatar' };
    function draw(s) {
      var old = pic.querySelector('.hk-av-img'); if (old) old.remove(); pic.classList.remove('hk-av-on');
      HK.avatarImg(pic, s.url, 72);
      headAvatar(s.url);
      info.textContent = s.source ? T('Angezeigt wird: {src}', { src: SRC[s.source] || s.source }) : T('Kein Bild – es werden deine Initialen angezeigt.');
      rm.hidden = !s.upload;
      gsw.checked = s.gravatar; gsw.disabled = !s.gravatar_enabled;
      gsw.closest('.es-row').hidden = !s.gravatar_enabled;
      psw.checked = s.public;
      up.title = T('PNG, JPEG, GIF, WebP oder HEIC, höchstens {n} MB', { n: s.max_mb });
    }
    function fail(err) { status(st, err.message || String(err), 'err'); }
    api('GET', '/api/account/avatar').then(draw).catch(function () { g.box.remove(); });
    up.addEventListener('click', function () { file.value = ''; file.click(); });
    file.addEventListener('change', function () {
      var f = file.files && file.files[0]; if (!f) return;
      status(st, '');                                  // altes "✓ Gespeichert" nicht neben einer neuen Fehlermeldung stehen lassen
      cropDialog(f).then(function (blob) {
        if (!blob) return;
        status(st, T('Wird hochgeladen …'));
        return fetch('/api/account/avatar', { method: 'PUT', credentials: 'same-origin', headers: { 'X-Saga': '1', 'Content-Type': /^image\//.test(blob.type) ? blob.type : 'image/heic' }, body: blob })
          .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status)); return d; }); })
          .then(function (d) { draw(d); status(st, T('✓ Gespeichert'), 'ok'); });
      }).catch(fail);
    });
    rm.addEventListener('click', function () {
      api('DELETE', '/api/account/avatar').then(function (d) { draw(d); status(st, T('✓ Entfernt'), 'ok'); }).catch(fail);
    });
    // Schalter speichern sofort und einzeln (PATCH mit nur dem einen Feld)
    [[gsw, 'gravatar'], [psw, 'public']].forEach(function (p) {
      p[0].addEventListener('change', function () {
        var b = {}; b[p[1]] = p[0].checked;
        if (p[1] === 'gravatar' && p[0].checked) {          // 2.4: Einwilligung - E-Mail-Hash geht an Gravatar
          p[0].checked = false;
          HK.ask({ title: T('Gravatar einschalten?'), text: GHINT, ok: T('Einschalten') }).then(function (yes) {
            if (!yes) return;
            p[0].checked = true; p[0].disabled = true;
            api('PATCH', '/api/account/avatar', b).then(function (d) { draw(d); status(st, T('✓ Gespeichert'), 'ok'); })
              .catch(function (err) { p[0].checked = false; fail(err); }).then(function () { p[0].disabled = false; });
          });
          return;
        }
        p[0].disabled = true;
        api('PATCH', '/api/account/avatar', b).then(function (d) { draw(d); status(st, T('✓ Gespeichert'), 'ok'); })
          .catch(function (err) { p[0].checked = !p[0].checked; fail(err); }).then(function () { p[0].disabled = false; });
      });
    });
  }

  // --- Abschnitt "Sicherheit" (UX-39, 3681 nach C2): Statuskarte, Anmelden (Passwort, Passkeys), Zweiter Faktor - den Inhalt
  //     legt accountSection hinein (Passwort braucht /api/account), den Rest static/security.js
  function securitySection(body) {
    var sec = el('section', 'hk-set hk-set-security'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Sicherheit')));
    sec.appendChild(el('p', 'hk-hint es-lead', T('Wie du dich anmeldest und wie dein Konto geschützt ist.')));
    var box = el('div', 'hk-sec-box'); sec.appendChild(box);
    box.appendChild(el('p', 'hk-hint', T('Lädt …')));
  }

  // --- Abschnitt "Darstellung & Sprache" (3680, frueher oben in "Profil & Sprache", 3681 nach W2): Sprache der Oberflaeche
  //     (braucht /api/account, fuellt accountSection) und Farbschema Hell/Dunkel/Automatisch (nur dieser Browser)
  function appearanceSection(body) {
    var sec = el('section', 'hk-set hk-set-appearance'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Darstellung & Sprache')));
    sec.appendChild(el('p', 'hk-hint es-lead', T('Wie Saga für dich aussieht.')));
    var lb = el('div', 'hk-look-lang'); lb.appendChild(el('p', 'hk-hint', T('Lädt …'))); sec.appendChild(lb);
    themeField(sec);
  }
  function lookBox(sec) { return sec.parentNode && sec.parentNode.querySelector('.hk-set-appearance > .hk-look-lang'); }

  // Passwort-Zeile (Karte "Anmelden"): "Aendern ..." klappt die drei Felder auf; das Passwort geht nur an den Server, wenn
  // die Person auf "Passwort aendern" drueckt (kein Speicherbalken: eigener Vorgang mit Pruefung des bisherigen Passworts)
  function passwordRow(card) {
    var tg = el('button', 'btn', T('Ändern …')); tg.type = 'button'; tg.setAttribute('aria-expanded', 'false');
    var more = HK.sp.more(T('Mehr dazu'), T('Andere Browser-Sitzungen und angemeldete Apps werden danach abgemeldet – außer dieser Sitzung und der App, in der du gerade bist.'));
    var d = el('span'); d.appendChild(document.createTextNode(T('Mindestens 10 Zeichen.') + ' ')); d.appendChild(more.link);
    var row = HK.sp.row(T('Passwort'), d, tg, { cls: 'es-pwrow' }); row.appendChild(more.text); card.appendChild(row);
    var area = el('div', 'es-setup'); area.hidden = true; card.appendChild(area);
    var o = input('password', '', T('Bisheriges Passwort')), n1 = input('password', '', T('mind. 10 Zeichen')), n2 = input('password', '', T('wiederholen'));
    o.autocomplete = 'current-password'; n1.autocomplete = n2.autocomplete = 'new-password';
    area.appendChild(field(T('Bisheriges'), o)); area.appendChild(field(T('Neues Passwort'), n1)); area.appendChild(field(T('Wiederholen'), n2));
    var st2 = el('div', 'hk-status'), bar2 = el('div', 'hk-actions'), pwb = el('button', 'btn btn-primary', T('Passwort ändern')), cn = el('button', 'btn', T('Abbrechen'));
    pwb.type = cn.type = 'button'; st2.setAttribute('role', 'status');
    bar2.appendChild(pwb); bar2.appendChild(cn); area.appendChild(bar2); area.appendChild(st2);
    function toggle(on) { area.hidden = !on; tg.setAttribute('aria-expanded', on ? 'true' : 'false'); if (on) o.focus(); else { o.value = n1.value = n2.value = ''; status(st2, ''); tg.focus(); } }
    tg.addEventListener('click', function () { toggle(area.hidden); });
    cn.addEventListener('click', function () { toggle(false); });
    pwb.addEventListener('click', function () {
      if (n1.value !== n2.value) { status(st2, T('Die neuen Passwörter stimmen nicht überein.'), 'err'); return; }
      pwb.disabled = true;
      api('POST', '/api/account/password', { old: o.value, new: n1.value }).then(function () {
        o.value = n1.value = n2.value = ''; status(st2, T('✓ Passwort geändert'), 'ok');
      }).catch(function (err) { status(st2, err.message, 'err'); }).then(function () { pwb.disabled = false; });
    });
  }

  // --- Abschnitt "Profil" (frueher "Konto", 3681 nach B1): Karten Profilbild, Name & Kontakt, Sichtbarkeit; Name, E-Mail und
  //     oeffentlicher Name sammeln sich im Speicherbalken (Rueckfrage beim Verlassen), Schalter und Bild speichern sofort
  function accountSection(body) {
    var sec = el('section', 'hk-set hk-set-account'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Profil')));
    var box = el('div'); sec.appendChild(box);
    api('GET', '/api/account').then(function (a) {
      box.appendChild(el('p', 'hk-hint es-lead', a.username + ' · ' + a.source_label + (a.groups.length ? ' · ' + T('Gruppen: {list}', { list: a.groups.join(', ') }) : '')));
      // 3680: Sprache und Hell/Dunkel stehen unter "Darstellung & Sprache" (appearanceSection; auch Benutzermenue -> Sprache)
      var lb = lookBox(sec);
      if (lb) { lb.textContent = ''; langField(lb, a); } else { langField(box, a); themeField(box); }
      var hAv = el('div'), hName = el('div'), hFed = el('div');
      box.appendChild(hAv); box.appendChild(hName); box.appendChild(hFed);
      var sb = HK.sp.savebar(box);
      guards.push({ k: 'account', fn: function () { return sb.dirty(); } });
      avatarField(hAv, a);
      // UX-39: Passwort und Anmeldung stehen im Bereich "Sicherheit" (securitySection), Benachrichtigungen unter "Mitteilungen"
      var secBox = sec.parentNode && sec.parentNode.querySelector('.hk-set-security > .hk-sec-box');
      if (secBox) secBox.textContent = '';
      var g = HK.sp.group(T('Name & Kontakt')); hName.appendChild(g.box); var c = g.card;
      if (!a.can_edit) {
        c.appendChild(HK.sp.row(T('Name, E-Mail und Passwort verwaltet dein Anmeldedienst.'), null, null));
        if (secBox) { secBox.appendChild(el('p', 'hk-hint', T('Name, E-Mail und Passwort verwaltet dein Anmeldedienst.'))); if (window.HKSecurity) HKSecurity.section(secBox); }   // Passkeys/2FA (LDAP-Konten; bei SSO nur ein Hinweis)
        publicNameField(c, sb);
        fedField(hFed);
        return;
      }
      var nm = input('text', a.name === a.username ? '' : a.name, T('Anzeigename')); nm.maxLength = 120;
      var em = input('email', a.email, 'name@example.org'); em.maxLength = 200;
      var st = el('div', 'hk-status es-card-m'); st.setAttribute('role', 'status'); st.dataset.m = '1';
      var orig = { name: nm.value, email: em.value };
      c.appendChild(HK.sp.row(T('Anzeigename'), T('Optional – sehen alle, mit denen du chattest.'), nm, { label: true, cls: 'es-fieldrow' }));
      c.appendChild(HK.sp.row(T('E-Mail'), null, em, { label: true, cls: 'es-fieldrow' }));
      c.appendChild(st);
      // PATCH /api/account laesst fehlende Felder unveraendert (D01): jedes Feld speichert einzeln, ohne das andere anzufassen
      function patch(key, val) {
        var b = {}; b[key] = val.trim(); status(st, '');
        return api('PATCH', '/api/account', b).then(function (d) {
          orig[key] = val; status(st, T('✓ Gespeichert'), 'ok');
          if (key === 'name') {
            btn.dataset.name = d.name;
            var nmEl = btn.querySelector('.hk-user-n'); if (nmEl) nmEl.textContent = d.name; else btn.textContent = '👤 ' + d.name + ' ▾';
            btn.setAttribute('aria-label', btn.dataset.usAria = T('Benutzermenü') + ': ' + d.name);   // usAria: Grundname fuer userstatus.js
            if (HK.userStatus && HK.userStatus.redraw) HK.userStatus.redraw();                          // Status wieder anhaengen
          }
        }).catch(function (err) { status(st, err.message, 'err'); throw err; });
      }
      [[nm, 'name', T('Anzeigename')], [em, 'email', T('E-Mail')]].forEach(function (f) {
        sb.add({ label: f[2], dirty: function () { return f[0].value.trim() !== orig[f[1]].trim(); },
                 reset: function () { f[0].value = orig[f[1]]; status(st, ''); }, save: function () { return patch(f[1], f[0].value); } });
        f[0].addEventListener('input', function () { status(st, ''); sb.refresh(); });
        f[0].addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); if (sb.dirty()) sb.submit(); } });
      });
      publicNameField(c, sb);
      fedField(hFed);
      if (secBox && window.HKSecurity) HKSecurity.section(secBox, { login: passwordRow });   // Passkeys, Authenticator-App (static/security.js)
    }).catch(function (err) {
      box.textContent = T('Nicht geladen: {err}', { err: err.message });
      var lb = lookBox(sec); if (lb) lb.textContent = box.textContent;
      var sb2 = sec.parentNode && sec.parentNode.querySelector('.hk-set-security > .hk-sec-box'); if (sb2) sb2.textContent = box.textContent;
    });
  }

  // --- Abschnitt "Lesezeichen": eigene Kacheln auf dem Dashboard (auch in den Apps) -----------------------------
  function bmIcon(b) {
    // icon_url: gesetztes Symbol bzw. automatisch ueber den Server; klappt das nicht, der Reihe nach icon_direct (Favicon
    // direkt von der Seite, CSP img-src erlaubt die Origins der eigenen Lesezeichen), sonst der Anfangsbuchstabe
    var rest = (b.icon_direct || []).slice();
    var src = b.icon_url || (b.icon ? '/api/services/icon/' + encodeURIComponent(b.icon) : '') || rest.shift() || '';
    var ic = el('span', 'ic' + (src ? ' has-img' : ''));
    if (src) {
      var img = el('img'); img.alt = ''; img.loading = 'lazy'; img.referrerPolicy = 'no-referrer';
      rest = rest.filter(function (u) { return u !== src; });
      img.addEventListener('error', function () {
        if (rest.length) { img.src = rest.shift(); return; }
        ic.classList.remove('has-img'); ic.textContent = (b.name || '?').charAt(0).toUpperCase();
      });
      img.src = src;
      ic.appendChild(img);
    } else ic.textContent = (b.name || '?').charAt(0).toUpperCase();
    return ic;
  }
  // 3681 (Scheibe 3): ein Eintrag je Lesezeichen (Symbol, Name, Kategorie und Adresse, Bearbeiten, Loeschen) in einer Karte;
  // "+ Lesezeichen" darunter, das Formular als eigene Karte (eigener Vorgang mit Speichern/Abbrechen wie bisher).
  function bookmarkSection(body) {
    var sec = el('section', 'hk-set hk-set-bookmarks'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Lesezeichen')));
    sec.appendChild(el('p', 'hk-hint es-lead', T('Eigene Kacheln auf „Heute“ – nur für dich sichtbar, auch in den Apps. Symbol: Name von selfh.st/icons (z. B. „jellyfin“), leer = automatisch (passendes Symbol oder Favicon der Seite). Oder ein eigenes Bild als Logo hochladen.')));
    var list = el('div', 'es-card hk-bm-list'); sec.appendChild(list);
    var acts = el('div', 'es-svc-a hk-bm-acts'); sec.appendChild(acts);
    var add = el('button', 'btn btn-primary', T('+ Lesezeichen')); add.type = 'button'; acts.appendChild(add);
    var formBox = el('div', 'hk-bm-formbox'); sec.appendChild(formBox);
    function load() {
      api('GET', '/api/bookmarks').then(function (d) {
        list.textContent = '';
        if (!d.length) list.appendChild(HK.sp.row(T('Noch keine Lesezeichen.'), null, null));
        d.forEach(function (b) {
          var ed = el('button', 'btn', T('Bearbeiten')), del = el('button', 'btn btn-danger', T('Löschen')); ed.type = del.type = 'button';
          ed.addEventListener('click', function () { bmForm(formBox, b, function () { load(); changed = true; }); });
          del.addEventListener('click', function () {
            if (!confirm(T('Lesezeichen „{name}“ löschen?', { name: b.name }))) return;
            api('DELETE', '/api/bookmarks/' + b.id).then(function () { load(); changed = true; }).catch(function (err) { HK.toast(err.message); });
          });
          var row = HK.sp.row(b.name, b.category + ' · ' + b.url, [ed, del], { cls: 'hk-bm-row' });
          row.insertBefore(bmIcon(b), row.firstChild);
          list.appendChild(row);
        });
      }).catch(function (err) { list.textContent = ''; list.appendChild(HK.sp.row(T('Nicht geladen: {err}', { err: err.message }), null, null)); });
    }
    add.addEventListener('click', function () { bmForm(formBox, null, function () { load(); changed = true; }); });
    load();
  }
  var changed = false;              // Lesezeichen geaendert -> Dashboard beim Schliessen neu laden
  function bmForm(box, b, done) {
    box.textContent = '';
    var f = el('div', 'hk-cal-form hk-bm-form es-card es-pad');
    var nm = input('text', b ? b.name : '', T('z. B. Router')), url = input('url', b ? b.url : '', 'https://…');
    // 2.6 (Bugs-DB 1530): eigenes Logo = hochgeladenes Bild (/files/<id>, Feld icon wie bei Seiten-Symbolen); ersetzt das Symbol
    var logo = b && /^\/files\/[0-9a-f]{24}$/.test(b.icon || '') ? b.icon : '';
    var ic = input('text', b && !logo ? b.icon : '', T('optional, z. B. openwrt')), cat = input('text', b ? b.category : T('Lesezeichen'));
    nm.maxLength = 80; url.maxLength = 500; ic.maxLength = 64; cat.maxLength = 40;
    var lg = bmLogo(logo, ic);
    // Adresse zuerst (Pflichtfeld, Cursor steht dort): ohne Namen nimmt der Server den Rechnernamen der Adresse -
    // den zeigt das Namensfeld schon beim Tippen als Vorschlag.
    [field(T('Adresse'), url), field(T('Name'), nm), field(T('Symbol'), ic), lg.row, field(T('Kategorie'), cat)].forEach(function (x) { f.appendChild(x); });
    var nmHint = nm.placeholder;
    url.addEventListener('input', function () {
      var v = url.value.trim(), h = '';
      try { if (v) h = new URL(/:\/\//.test(v) ? v : 'https://' + v).host; } catch (e) { h = ''; }
      nm.placeholder = h || nmHint;
    });
    if (b) url.dispatchEvent(new Event('input'));
    var bar = el('div', 'hk-actions'), sv = el('button', 'btn btn-primary', b ? T('Speichern') : T('Hinzufügen')), cc = el('button', 'btn', T('Abbrechen')), st = el('div', 'hk-status');
    sv.type = cc.type = 'button'; bar.appendChild(sv); bar.appendChild(cc); f.appendChild(bar); f.appendChild(st);
    box.appendChild(f);
    // Abschnitte darueber laden nach -> erst danach zum Formular scrollen
    setTimeout(function () { f.scrollIntoView({ block: 'center' }); (b ? nm : url).focus({ preventScroll: true }); }, 350);   // neu: erstes Feld (Adresse), bearbeiten: Name
    if (bmForm.dispose) bmForm.dispose();                     // vorheriges Formular (Vorschau-Adresse freigeben)
    bmForm.dispose = lg.dispose;
    cc.addEventListener('click', function () { lg.dispose(); box.textContent = ''; });
    var saving = false;
    // 3402: Das Logo geht erst hier hoch (nicht schon beim Auswaehlen): sonst bleibt bei Abbrechen/Ersetzen/Entfernen
    // jede Datei unbenutzt im Konto. Hochladen scheitert -> nichts gespeichert, Formular bleibt; Hochladen ok, Speichern
    // scheitert -> lg.commit() merkt sich die Adresse und laedt beim naechsten Mal nicht erneut hoch.
    function save() {
      if (saving) return;
      saving = true; sv.disabled = true;
      if (lg.pending()) status(st, T('Lade Bild hoch …'), '');
      lg.commit().then(function (logoUrl) {
        var data = { name: nm.value.trim(), url: url.value.trim(), icon: logoUrl || ic.value.trim(), category: cat.value.trim() };
        return (b ? api('PATCH', '/api/bookmarks/' + b.id, data) : api('POST', '/api/bookmarks', data))
          .then(function () { lg.dispose(); box.textContent = ''; HK.toast(b ? T('Lesezeichen gespeichert') : T('Lesezeichen hinzugefügt')); done(); });
      }).catch(function (err) { status(st, err.message, 'err'); })
        .then(function () { saving = false; sv.disabled = false; });
    }
    sv.addEventListener('click', save);
    f.addEventListener('keydown', function (e) { if (e.key === 'Enter' && e.target.tagName !== 'BUTTON') { e.preventDefault(); save(); } });   // Enter auf Knoepfen: deren Aktion
  }
  // 2.6 (Bugs-DB 1530): Zeile "Logo" im Formular - Bild waehlen (nur PNG/JPEG/GIF/WebP wie ueberall in Saga), Vorschau,
  // Ersetzen, Entfernen. Gesetztes Logo sperrt das Feld Symbol (das Logo gewinnt).
  // 3402: Die gewaehlte Datei bleibt bis zum Speichern im Browser (Vorschau ueber URL.createObjectURL); hochgeladen wird
  // erst in commit() beim Speichern des Formulars.
  var LOGO_MAX = 2 * 1024 * 1024, LOGO_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp'];
  function bmLogo(cur, sym) {
    var row = el('div', 'hk-field hk-bm-logo'), lab = el('span', null, T('Logo')), box = el('div', 'hk-bm-logo-box');
    lab.id = 'hk-bm-logo-l' + (++bmLogo.n); row.setAttribute('role', 'group'); row.setAttribute('aria-labelledby', lab.id);
    var pv = el('span', 'ic has-img'), up = el('button', 'btn'), rm = el('button', 'btn', T('Entfernen')), hint = el('span', 'hk-hint hk-bm-logo-hint');
    var file = el('input'); file.type = 'file'; file.accept = LOGO_TYPES.join(','); file.hidden = true;
    up.type = rm.type = 'button'; rm.setAttribute('aria-label', T('Logo entfernen'));
    var symPh = sym.placeholder;
    var pend = null, pendUrl = '', sent = '';          // gewaehlte Datei, ihre Vorschau-Adresse, Adresse nach erfolgreichem Upload
    function drop() { if (pendUrl) URL.revokeObjectURL(pendUrl); pend = null; pendUrl = ''; sent = ''; }
    function has() { return !!(pend || cur); }
    function show() {
      pv.textContent = '';
      if (has()) { var img = el('img'); img.alt = T('Logo'); img.src = pend ? pendUrl : cur + '?w=160'; pv.appendChild(img); }
      pv.hidden = rm.hidden = !has();
      up.textContent = has() ? T('Ersetzen …') : T('Bild hochladen …');
      up.setAttribute('aria-label', has() ? T('Logo ersetzen') : T('Logo hochladen'));
      hint.textContent = T('PNG, JPEG, GIF oder WebP, höchstens {n} MB', { n: LOGO_MAX / 1048576 });
      sym.disabled = has(); sym.placeholder = has() ? T('eigenes Logo gesetzt') : symPh;
      if (has()) sym.value = '';
    }
    up.addEventListener('click', function () { file.value = ''; file.click(); });
    rm.addEventListener('click', function () { drop(); cur = ''; show(); up.focus(); });
    file.addEventListener('change', function () {
      var fl = file.files && file.files[0]; if (!fl) return;
      if (LOGO_TYPES.indexOf(fl.type) < 0) { HK.toast(T('Logo: nur ein eigenes hochgeladenes Bild (PNG, JPEG, GIF oder WebP).')); return; }
      if (fl.size > LOGO_MAX) { HK.toast(T('Logo zu groß (max. {n} MB).', { n: LOGO_MAX / 1048576 })); return; }
      drop(); pend = fl; pendUrl = URL.createObjectURL(fl); show();
    });
    // Adresse des Logos fuer das Speichern: gewaehlte Datei erst jetzt hochladen (einmal, Adresse merken), sonst das bestehende
    function commit() {
      if (!pend) return Promise.resolve(cur);
      if (sent) return Promise.resolve(sent);
      var fd = new FormData(), fl = pend; fd.append('image', fl);
      return fetch('/api/files', { method: 'POST', credentials: 'same-origin', headers: { 'X-Saga': '1' }, body: fd })
        .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok || !d.success) throw new Error(d.error || ('HTTP ' + r.status)); return d.file.url; }); })
        .then(function (u) { if (pend === fl) sent = u; return u; })   // waehrend des Uploads anderes Bild gewaehlt/entfernt: Adresse nicht diesem zuordnen
        .catch(function (err) { throw new Error(T('Bild nicht gespeichert: {err}', { err: err.message })); });
    }
    [pv, up, rm, file].forEach(function (x) { box.appendChild(x); });
    box.appendChild(hint); row.appendChild(lab); row.appendChild(box); show();
    return { row: row, commit: commit, pending: function () { return !!pend && !sent; }, dispose: drop };
  }
  bmLogo.n = 0;
  // Einzelnes Lesezeichen direkt vom Dashboard aus bearbeiten/anlegen (✎ an der Kachel, "+ Lesezeichen")
  function editBookmark(id) {
    if (openSettings('bookmarks') === false) return;              // erst Rueckfrage wegen ungespeicherter Eingaben (2398)
    var box = dlg && dlg.querySelector('.hk-set-bookmarks > .hk-bm-formbox');
    if (!box) return;
    if (!id) { bmForm(box, null, function () { changed = true; closeSettings(); }); return; }
    api('GET', '/api/bookmarks').then(function (d) {
      var b = d.find(function (x) { return String(x.id) === String(id); });
      if (b) bmForm(box, b, function () { changed = true; closeSettings(); });
    });
  }
  var _close = closeSettings;
  closeSettings = function () {
    var r = _close();
    if (changed && document.getElementById('bm-add')) { changed = false; location.reload(); }
    return r;
  };
  window.HKSettings = { open: openSettings, close: closeSettings, closeThen: function (fn) { closeSettings().then(fn); }, editBookmark: editBookmark, badge: badge,
                        guard: function (k, fn) { if (dlg) guards.push({ k: k, fn: fn }); } };
})();
