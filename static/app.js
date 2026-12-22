// Saga - "Heute" (/dashboard, Design-Runde 05): Begruessung, Lagezeile, Schnellaktionen, "Weitermachen" (zuletzt
// geoeffnete Seiten), kompakte Lesezeichen. Aufgaben/Termine rechts fuellen static/notes.js und static/calendar.js;
// beide melden ihre Zahlen fuer die Lagezeile per Ereignis "hk-heute". Alles per textContent.
(function () {
  'use strict';
  var HK = window.HK, H = { 'X-Saga': '1' };
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function store(k) { try { return HK ? HK.store(k) : localStorage.getItem(k); } catch (e) { return null; } }
  function wraps() { return [].slice.call(document.querySelectorAll('.tw')).filter(function (w) { return !w.hidden && !w.closest('section').hidden; }); }
  function open(w) { if (w) window.open(w.querySelector('a.tile').href, '_blank', 'noopener'); }
  function renumber() {
    document.querySelectorAll('.num').forEach(function (n) { n.textContent = ''; });
    wraps().slice(0, 9).forEach(function (w, i) { w.querySelector('.num').textContent = i + 1; });
  }
  function typing(t) { return t && (/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName) || t.isContentEditable); }

  // --- Begruessung (Uhr des Browsers) und Datum -------------------------------------------------------------------
  var greet = $('hz-greet'), fD = new Intl.DateTimeFormat(window.SAGA_LOCALE, { weekday: 'long', day: 'numeric', month: 'long' });
  function tick() {
    var d = new Date(), h = d.getHours(), n = greet ? greet.dataset.first : '';
    if (greet) greet.textContent = h >= 5 && h < 11 ? T('Guten Morgen, {name}', { name: n })
      : h >= 11 && h < 18 ? T('Guten Tag, {name}', { name: n }) : T('Guten Abend, {name}', { name: n });
    if ($('hz-date')) $('hz-date').textContent = fD.format(d);
  }
  tick();
  setInterval(tick, 60000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) tick(); });

  // --- Lagezeile: "2 Termine heute · 6 Aufgaben überfällig" (nur Teile > 0) ---------------------------------------
  var lage = window.HKHeute = window.HKHeute || {};
  function drawLage() {
    var box = $('hz-parts'); if (!box) return;
    var parts = [];
    if (lage.events) parts.push([T('{n} {n:Termin|Termine} heute', { n: lage.events }), '']);
    if (lage.over) parts.push([T('{n} {n:Aufgabe|Aufgaben} überfällig', { n: lage.over }), ' alert']);
    if (lage.today) parts.push([T('{n} heute fällig', { n: lage.today }), '']);
    box.textContent = '';
    if (lage.tasks == null && lage.events == null) return;          // noch nichts geladen: nur das Datum
    if (!parts.length) parts.push([T('Nichts Dringendes heute'), ' calm']);
    parts.forEach(function (p) {
      box.appendChild(el('span', 'hz-sep', ' · '));
      box.appendChild(el('span', 'hz-part' + p[1], p[0]));
    });
  }
  document.addEventListener('hk-heute', drawLage);
  drawLage();

  // --- Schnellaktionen ----------------------------------------------------------------------------------------------
  function railVisible() { var r = $('rail'); return !!r && getComputedStyle(r).display !== 'none'; }
  function newTask() {
    if (railVisible()) { $('rail-text').focus(); return; }
    var nt = $('nt'); if (nt) { nt.open = true; nt.scrollIntoView({ block: 'nearest' }); $('task-text').focus(); }
  }
  function newEvent() {
    var box = $('rail-cal'), add = $('rail-cal-add');
    if (box && !box.hidden && add && !add.hidden) add.click();                     // Kalender verbunden: Dialog wie "+" bei den Terminen
    else HK.go('/notes?v=events');
  }
  function askAI() { if (window.HKAI && HKAI.state()) HKAI.open('ask'); }
  if ($('hz-task')) $('hz-task').addEventListener('click', newTask);
  if ($('hz-event')) $('hz-event').addEventListener('click', newEvent);
  if ($('hz-ai')) $('hz-ai').addEventListener('click', askAI);
  // KI-Assistent (static/ai.js) an/aus: Knopf "Frage Marin" nur, wenn er an ist
  function aiBtn(known) {
    var b = $('hz-ai'); if (!b) return;
    var st = window.HKAI && HKAI.state && HKAI.state();
    b.hidden = !st;
    if (st) $('hz-ai-t').textContent = T('Frage {name}', { name: (st.persona && st.persona.name) || T('Saga KI') });
    if (known && window.HKPlatz) HKPlatz.fertig('ai', b, true);      // 2724: Status da - Platz freigeben, Breite merken
  }
  document.addEventListener('hk-ai', function () { aiBtn(true); });
  aiBtn(!!(window.HKAI && HKAI.state && HKAI.state()));

  // --- Weitermachen: zuletzt geoeffnete Seiten (wie bisher "Zuletzt" in der Seitenleiste: localStorage hk-pg-recent,
  //     gepflegt von static/pages.js, abgeglichen mit /api/notes) ---------------------------------------------------
  function isImg(i) { return typeof i === 'string' && (i.indexOf('/files/') === 0 || i.indexOf('/api/fed/files/') === 0 || /^\/siegel\/(weinrot|smaragd|elfenbein)\/[a-z]{2,20}\.svg$/.test(i)); }   // 2.5: Saga-Siegel
  function recent() {
    var box = $('hz-cards'); if (!box || !HK) return;
    var ids = [];
    try { ids = (JSON.parse(store('hk-pg-recent') || '[]') || []).filter(function (x) { return typeof x === 'number'; }); } catch (e) { ids = []; }
    function empty(on) {
      var e = $('hz-recent-empty');
      if (on && !e.firstChild) e.appendChild(HK.empty({ small: true, text: T('Hier erscheinen die Seiten, die du zuletzt geöffnet hast.'),
        action: { label: T('Neue Seite'), href: '/notes?new=1' } }));   // 2031: leerer Zustand mit naechstem Schritt
      e.hidden = !on; box.hidden = on;
      if (window.HKPlatz) HKPlatz.fertig('recent', $('hz-recent'));   // 2548: Platz freigeben, Hoehe merken
    }
    if (!ids.length) { empty(true); share([]); return; }
    HK.api('GET', '/api/notes').then(function (d) {
      var pages = Array.isArray(d) ? d : ((d && d.notes) || []), by = {};
      pages.forEach(function (p) { by[p.id] = p; });
      var list = ids.map(function (id) { return by[id]; }).filter(function (p) { return p && !p.archived; }).slice(0, 6);
      box.textContent = '';
      list.forEach(function (p) {
        var a = el('a', 'hz-card'); a.href = '/notes#' + p.id;
        var ic = el('span', 'hz-card-ic');
        if (isImg(p.icon)) { var im = el('img'); im.alt = ''; im.decoding = 'async'; im.src = /^\/files\/[0-9a-f]{24}$/.test(p.icon) ? p.icon + '?w=160' : p.icon; ic.appendChild(im); }
        else ic.textContent = p.icon || (p.kind === 'database' ? '▦' : '📄');
        ic.setAttribute('aria-hidden', 'true');
        a.appendChild(ic);
        a.appendChild(el('span', 'hz-card-t', p.title || T('Unbenannt')));
        if (p.updated) a.appendChild(el('span', 'hz-card-s', HK.relTime(p.updated - Date.now() / 1000)));
        box.appendChild(a);
      });
      empty(!list.length);
      share(list);
    }).catch(function () { empty(true); share([]); });
  }
  // 3683: dieselbe Liste fuer das Regal (static/regal.js: Blaetter auf dem Tisch)
  function share(list) { lage.recent = list; document.dispatchEvent(new CustomEvent('hk-heute')); }
  recent();
  var rt = 0; document.addEventListener('hk-live', function (e) {
    var t = e && e.detail && e.detail.type; if (t && /^notes?\./.test(t)) { clearTimeout(rt); rt = setTimeout(recent, 400); }
  });
  window.addEventListener('pageshow', function (e) { if (e.persisted) recent(); });      // zurueck aus /notes (bfcache)

  // --- Lesen (2.5, BookOrbit): "Gerade am Lesen" kompakt - nur sichtbar, wenn ein BookOrbit verbunden ist ----------
  //     (abgelaufene Anmeldung: kurzer Hinweis mit Weg zu den Einstellungen). Daten und Cover nur ueber den Saga-Server.
  function reading() {
    var sec = $('hz-reading'), box = $('hz-read'); if (!sec || !box || !HK || !HK.bookorbit) return;
    HK.api('GET', '/api/bookorbit/reading').then(function (d) {
      if (!d || d.state === 'none') { sec.hidden = true; return; }
      box.textContent = '';
      if (d.state !== 'ok') box.appendChild(HK.bookorbit.hint(d.state));
      else if (!(d.books || []).length) box.appendChild(el('p', 'hz-empty', T('Gerade kein Buch')));
      else (d.books || []).slice(0, 3).forEach(function (b) { box.appendChild(HK.bookorbit.book(b, { compact: true, menu: true })); });
      if (d.state === 'ok' && d.streak && d.streak.current) box.appendChild(el('p', 'hz-read-s', T('{n} {n:Tag|Tage} in Folge gelesen', { n: d.streak.current })));
      sec.hidden = false;
    }).catch(function () { sec.hidden = true; });
  }
  reading();

  // --- Icon-Fallback: Lesezeichen erst ueber den Server (icon_url), dann direkt von der Seite (data-d = icon_direct,
  //     CSP img-src erlaubt genau diese Origins), zuletzt die Initiale -----------------------------------------------
  document.querySelectorAll('.ic img').forEach(function (img) {
    var rest = (img.dataset.d || '').split(' ').filter(function (u) { return u && u !== img.getAttribute('src'); });
    function fail() {
      if (rest.length) { img.src = rest.shift(); return; }
      var p = img.parentNode; p.classList.remove('has-img'); p.textContent = img.dataset.l;
    }
    img.addEventListener('error', fail);
    if (img.complete && !img.naturalWidth && img.getAttribute('src')) fail();     // Fehler schon vor diesem Skript
  });

  // --- Tastenkuerzel ------------------------------------------------------------------------------------------------
  // Strg/⌘+K: Schnellsuche als Overlay (static/side.js + static/qs.js, UX-10); "/": Suche der Seitenleiste (schmal:
  // Schnellsuche). 1-9 oeffnet Lesezeichen, N neue Seite, V Vorlage, E Termin, M KI-Assistent (T = Aufgabe: static/notes.js).
  function sideSearch() {
    var s = $('sh-search');
    if (s && s.getClientRects().length) { s.focus(); s.select(); }
    else if (HK.openQuickSearch) HK.openQuickSearch({ key: true });
    else HK.go('/notes?qs=1');
  }
  document.addEventListener('keydown', function (e) {
    var t = e.target;
    if (e.metaKey || e.ctrlKey || e.altKey || typing(t)) return;
    if (HK && HK.menuOpen && HK.menuOpen()) return;
    var k = e.key;
    if (k === '/') { e.preventDefault(); sideSearch(); return; }
    if (/^[1-9]$/.test(k)) {
      e.preventDefault();
      var bk = document.body.classList.contains('hz-regal') && document.querySelectorAll('#rg-shelf a.rg-book')[+k - 1];   // 3683: Regal
      if (bk) window.open(bk.href, '_blank', 'noopener'); else open(wraps()[+k - 1]);
      return;
    }
    if (k === 'n' || k === 'N') { e.preventDefault(); HK.go('/notes?new=1'); return; }
    if (k === 'v' || k === 'V') { e.preventDefault(); HK.go('/notes?gallery=1'); return; }
    if (k === 'e' || k === 'E') { e.preventDefault(); newEvent(); return; }
    if ((k === 'm' || k === 'M') && !$('hz-ai').hidden) { e.preventDefault(); askAI(); }
  });
  // Tastatur in den Lesezeichen: Ziffern sichtbar, solange der Fokus dort ist (sonst nur beim Ueberfahren)
  var cats = document.querySelector('.cats');
  if (cats) {
    cats.addEventListener('focusin', function () { cats.classList.add('kbd'); });
    cats.addEventListener('focusout', function (e) { if (!cats.contains(e.relatedTarget)) cats.classList.remove('kbd'); });
  }

  // --- Favoriten ------------------------------------------------------------
  document.querySelectorAll('button.star').forEach(function (b) {
    b.addEventListener('click', function () {
      b.disabled = true;
      fetch('/api/fav', { method: 'POST', credentials: 'same-origin',
        headers: Object.assign({ 'Content-Type': 'application/json' }, H),
        body: JSON.stringify({ group: b.dataset.g }) })
        .then(function (r) { if (r.ok) location.reload(); else b.disabled = false; })
        .catch(function () { b.disabled = false; });
    });
  });

  // --- Eigene Lesezeichen (Dialog aus settings.js) ---------------------------
  function settings(fn) { if (window.HKSettings) fn(window.HKSettings); }
  document.querySelectorAll('[data-settings]').forEach(function (b) {
    b.addEventListener('click', function () { settings(function (S) { S.open(b.dataset.settings); }); });
  });
  var bmAdd = $('bm-add');
  if (bmAdd) bmAdd.addEventListener('click', function () { settings(function (S) { S.editBookmark(null); }); });
  document.querySelectorAll('button.bm-edit').forEach(function (b) {
    b.addEventListener('click', function () { settings(function (S) { S.editBookmark(b.dataset.bm); }); });
  });

  // --- Status-Punkte --------------------------------------------------------
  var LABEL = { up: T('online'), warn: T('langsam'), down: T('nicht erreichbar') };
  function status() {
    fetch('/api/status', { credentials: 'same-origin', headers: H })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        lage.status = d; document.dispatchEvent(new CustomEvent('hk-heute'));      // 3683: Regal (gekippte Buecher, Satz)
        document.querySelectorAll('.tw').forEach(function (w) {
          var s = d[w.dataset.g], dot = w.querySelector('.dot');
          if (!dot) return;                       // eigene Lesezeichen: keine Statuspruefung
          dot.className = 'dot ' + (s ? s.state : 'unknown');
          dot.title = s ? LABEL[s.state] + (s.ms != null ? ' · ' + s.ms + ' ms' : '') + (s.code ? ' · HTTP ' + s.code : '') : T('Status wird geprüft');
        });
      }).catch(function () {});
  }
  if (document.querySelector('.dot')) { status(); setInterval(status, 60000); }
  renumber();
})();
