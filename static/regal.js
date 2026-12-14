// Saga 3683 - "Heute" als Regal (Ansicht neben "Klassisch", Wahl je Konto: GET/PUT /api/account/today).
// - Ansicht umschalten ohne Neuladen: Klasse hz-regal am body (der Server setzt sie schon beim ersten Bild).
// - Buecher = die Kacheln der klassischen Ansicht (gleiche Reihenfolge: Favoriten, dann Kategorien), daher oeffnen die
//   Ziffern 1-9 in beiden Ansichten dieselben Dienste (static/app.js). Farbe und Groesse stabil je Schluessel (Hash).
// - Status aus /api/status (static/app.js teilt ihn ueber window.HKHeute + Ereignis "hk-heute"): erreichbar = Punkt,
//   langsam = Raute, gestoert = Buch kippt mit Schild "antwortet nicht" (eine Uhrzeit der Stoerung kennt Saga nicht),
//   ohne Pruefung (Lesezeichen) = leerer Ring. Status immer auch in Worten (aria-label, title).
// - Satz unter der Begruessung aus festen Bausteinen (Wetter, Termine, faellige Aufgaben, gestoerte Dienste), keine KI.
// - Fenster: Tageszeit nach der Uhr des Browsers, Wetter ueber /api/today/weather (derselbe Ort wie der Wetter-Baustein);
//   Zeichnungen unter static/regal/*.svg. Tisch: zuletzt geoeffnete Seiten (static/app.js), "Heute faellig" (static/notes.js,
//   Abhaken wie in der Aufgabenliste), "Heute vor einem Jahr" (/api/immich/year-ago, nur mit Immich und wenn es ein Foto gibt).
// Alles per textContent; keine Inline-Styles (CSP style-src 'self').
(function () {
  'use strict';
  var HK = window.HK, body = document.body, shelf = document.getElementById('rg-shelf');
  if (!HK || !shelf) return;
  var $ = HK.$, el = HK.el, H = window.HKHeute = window.HKHeute || {};
  var PAL = ['gray', 'brown', 'orange', 'yellow', 'green', 'blue', 'purple', 'pink', 'red'];
  var WMO = [[0, T('Klar')], [1, T('Überwiegend klar')], [2, T('Teils bewölkt')], [3, T('Bedeckt')], [45, T('Nebel')], [51, T('Nieselregen')],
    [61, T('Regen')], [66, T('Gefrierender Regen')], [71, T('Schnee')], [77, T('Schneegriesel')], [80, T('Regenschauer')],
    [85, T('Schneeschauer')], [95, T('Gewitter')]];
  var built = false, books = [], wx = null, wxAt = 0, photo = null, photoDay = '';

  function on() { return body.classList.contains('hz-regal'); }
  function hash(s) { var h = 2166136261; for (var i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; }
  function isoDay(d) { return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }

  // --- Ansicht waehlen -------------------------------------------------------------------------------------------------
  var btns = [].slice.call(document.querySelectorAll('#hz-view .hz-view-b'));
  function show(view) {
    body.classList.toggle('hz-regal', view === 'regal');
    btns.forEach(function (b) { b.setAttribute('aria-pressed', b.dataset.view === view ? 'true' : 'false'); });
    if (view === 'regal') start();
  }
  btns.forEach(function (b) {
    b.addEventListener('click', function () {
      var view = b.dataset.view, before = on() ? 'regal' : 'classic';
      if (view === before) return;
      show(view);
      HK.api('PUT', '/api/account/today', { view: view }).catch(function (err) {
        show(before); HK.toast(T('Nicht gespeichert: {err}', { err: err.message }));
      });
    });
  });

  // --- Buecher aus den Kacheln -----------------------------------------------------------------------------------------
  function collect() {
    var out = [];
    document.querySelectorAll('.cats > section.cat').forEach(function (sec) {
      var fav = sec.classList.contains('fav'), h = sec.querySelector('h2'), group = { name: h ? h.textContent : '', fav: fav, items: [] };
      sec.querySelectorAll('.tw').forEach(function (w) {
        var a = w.querySelector('a.tile'), nm = w.querySelector('.nm');
        if (!a) return;
        group.items.push({ key: w.dataset.g || '', href: a.getAttribute('href'), name: nm ? nm.textContent : '', own: w.classList.contains('own'),
          check: !!w.querySelector('.dot'), fav: fav });
      });
      if (group.items.length) out.push(group);
    });
    return out;
  }
  function stateOf(b) {
    if (!b.check) return b.own ? 'own' : 'none';
    var s = H.status && H.status[b.key];
    return s ? s.state : 'unk';
  }
  var WORDS = { up: T('erreichbar'), warn: T('langsam'), down: T('antwortet nicht'), unk: T('Status wird geprüft'),
    own: T('Lesezeichen ohne Prüfung'), none: T('ohne Prüfung') };
  function label(b, st) { return b.name + ', ' + WORDS[st] + (b.fav ? ', ' + T('Favorit') : ''); }
  function paint(b) {
    var st = stateOf(b), a = b.el;
    a.classList.toggle('is-down', st === 'down');
    b.gem.className = 'rg-gem is-' + st;
    a.setAttribute('aria-label', label(b, st));
    a.title = b.name + ' · ' + WORDS[st];
    b.st = st;
  }
  function book(b, i) {
    var h = hash(b.key || b.name), li = el('li', 'rg-slot');
    var a = el('a', 'rg-book rg-c-' + PAL[h % 9] + ' rg-w' + (Math.floor(h / 9) % 3) + ' rg-h' + (Math.floor(h / 27) % 4) + (b.fav ? ' is-fav' : ''));
    a.href = b.href; a.target = '_blank'; a.rel = 'noopener';
    if (i < 9) a.setAttribute('aria-keyshortcuts', String(i + 1));
    var em = el('span', 'rg-em', (b.name.trim()[0] || '·').toUpperCase()); em.setAttribute('aria-hidden', 'true');
    var tt = el('span', 'rg-t', b.name); tt.setAttribute('aria-hidden', 'true');
    b.gem = el('span', 'rg-gem'); b.gem.setAttribute('aria-hidden', 'true');
    a.appendChild(em); a.appendChild(tt); a.appendChild(b.gem);
    if (b.fav) { var r = el('span', 'rg-rib'); r.setAttribute('aria-hidden', 'true'); a.appendChild(r); }
    var sign = el('span', 'rg-sign', T('antwortet nicht')); sign.setAttribute('aria-hidden', 'true'); a.appendChild(sign);
    li.appendChild(a);
    b.el = a;
    paint(b);
    return li;
  }
  function addBookmark() { if (window.HKSettings) window.HKSettings.editBookmark(null); }
  function buildShelf() {
    shelf.textContent = ''; books = [];
    var groups = collect(), n = 0, old = document.querySelector('#rg-regal .rg-empty');
    if (old) old.remove();
    if (!groups.length) {                               // vor dem Regal (im Regal wuerde der Satz die Boeden verschieben)
      shelf.parentNode.insertBefore(el('p', 'rg-empty', T('Für dich sind noch keine Dienste freigeschaltet – lege dir eigene Lesezeichen an.')), shelf);
    }
    groups.forEach(function (g) {
      var box = el('div', 'rg-group'), ul = el('ul', 'rg-books');
      ul.setAttribute('aria-label', g.fav ? T('Favoriten') : g.name);
      g.items.forEach(function (b) { books.push(b); ul.appendChild(book(b, n++)); });
      var lab = el('span', 'rg-label', g.fav ? T('Favoriten') : g.name); lab.setAttribute('aria-hidden', 'true'); lab.title = lab.textContent;
      box.appendChild(ul); box.appendChild(lab);
      shelf.appendChild(box);
    });
    var end = el('div', 'rg-group rg-end'), add = el('button', 'rg-add');
    add.type = 'button'; add.setAttribute('aria-label', T('Lesezeichen dazustellen')); add.title = T('Lesezeichen dazustellen');
    var plus = el('span', 'rg-add-p', '+'); plus.setAttribute('aria-hidden', 'true'); add.appendChild(plus);
    add.addEventListener('click', addBookmark);
    var lamp = el('span', 'rg-lamp'); lamp.setAttribute('aria-hidden', 'true');
    var img = el('img'); img.src = '/static/regal/lampe.svg'; img.alt = ''; img.decoding = 'async'; lamp.appendChild(img);
    end.appendChild(add); end.appendChild(lamp);
    shelf.appendChild(end);
  }

  // --- Satz zum Tag (feste Bausteine, keine KI) ------------------------------------------------------------------------
  function wmo(code) { var r = ''; WMO.forEach(function (x) { if (typeof code === 'number' && code >= x[0]) r = x[1]; }); return r; }
  function temp(w) { return typeof w.t === 'number' ? Math.round(w.t) + ' ' + (w.units === 'imperial' ? '°F' : '°C') : ''; }
  function sentence() {
    var box = $('rg-say'); if (!box) return;
    var parts = [];
    if (wx && wx.state === 'ok' && wmo(wx.code)) {
      parts.push(temp(wx) ? T('Draußen: {wetter} bei {temp}.', { wetter: wmo(wx.code), temp: temp(wx) }) : T('Draußen: {wetter}.', { wetter: wmo(wx.code) }));
    }
    var checked = books.filter(function (b) { return b.check; });
    if (H.status && checked.length) {
      var down = checked.filter(function (b) { return b.st === 'down'; });
      parts.push(!down.length ? T('Drinnen steht alles an seinem Platz.')
        : down.length === 1 ? T('Nur {name} antwortet gerade nicht.', { name: down[0].name })
          : T('{n} {n:Dienst antwortet|Dienste antworten} gerade nicht.', { n: down.length }));
    }
    if (H.events) parts.push(T('{n} {n:Termin steht|Termine stehen} heute an.', { n: H.events }));
    if (H.items) {
      var due = dueTasks().length;
      parts.push(due ? T('{n} {n:Aufgabe wartet|Aufgaben warten} heute auf dich.', { n: due }) : T('Heute wartet keine Aufgabe auf dich.'));
    }
    box.textContent = parts.join(' ');
  }

  // --- Fenster -----------------------------------------------------------------------------------------------------------
  function daytime(h) { return h >= 7 && h < 17 ? 'tag' : (h >= 17 && h < 21) || (h >= 5 && h < 7) ? 'abend' : 'nacht'; }
  function layers(code, time) {
    if (typeof code !== 'number') return [];
    var out = [];
    if (code <= 2 && time === 'tag') out.push('sonne');
    if (code >= 1) out.push('wolken');
    if ((code >= 51 && code <= 67) || (code >= 80 && code <= 82) || code >= 95) out.push('regen');
    if ((code >= 71 && code <= 77) || (code >= 85 && code <= 86)) out.push('schnee');
    return out;
  }
  function img(cls, name) { var i = el('img', cls); i.src = '/static/regal/' + name + '.svg'; i.alt = ''; i.decoding = 'async'; return i; }
  function windowPaint() {
    var pane = $('rg-win-pane'), cap = $('rg-win-cap'); if (!pane) return;
    var time = daytime(new Date().getHours()), ok = wx && wx.state === 'ok', ls = ok ? layers(wx.code, time) : [];
    var key = time + '|' + ls.join(',');
    if (pane.dataset.k !== key) {
      pane.dataset.k = key; pane.textContent = '';
      pane.className = 'rg-win-pane is-' + time;
      pane.appendChild(img('rg-win-sky', 'fenster-' + time));
      ls.forEach(function (l) { pane.appendChild(img('rg-win-wx rg-wx-' + l, 'wetter-' + l)); });
      pane.appendChild(img('rg-win-cat', 'katze'));                  // die Katze sitzt zu jeder Tageszeit auf dem Sims
    }
    cap.textContent = '';
    if (ok) {
      cap.appendChild(el('span', 'rg-win-now', [wx.place, temp(wx), wmo(wx.code)].filter(Boolean).join(' · ')));
      cap.appendChild(el('span', 'rg-win-src', T('Wetterdaten: Open-Meteo.com') + (wx.stale ? ' · ' + T('Stand von vorhin') : '')));
    }
    cap.classList.toggle('is-off', !ok); cap.setAttribute('aria-hidden', ok ? 'false' : 'true');   // Platz bleibt (kein Springen)
  }
  function weather() {
    if (Date.now() - wxAt < 30 * 60000) return;
    wxAt = Date.now();
    HK.api('GET', '/api/today/weather').then(function (d) { wx = d || null; windowPaint(); sentence(); })
      .catch(function () { wx = null; windowPaint(); });
  }

  // --- Tisch -------------------------------------------------------------------------------------------------------------
  function dueTasks() {
    var td = isoDay(new Date());
    return (H.items || []).filter(function (x) { return !x.done && (x.overdue || x.due === td); });
  }
  function sheets(box) {
    var list = (H.recent || []).slice(0, 3);
    if (H.recent && !list.length) {
      var e = el('div', 'rg-sheet is-empty');
      e.appendChild(el('span', 'rg-sheet-k', T('Zuletzt geöffnet')));
      e.appendChild(el('span', 'rg-sheet-s', T('Hier erscheinen die Seiten, die du zuletzt geöffnet hast.')));
      var go = el('a', 'rg-sheet-go', T('Neue Seite')); go.href = '/notes?new=1'; e.appendChild(go);
      box.appendChild(e);
    }
    list.forEach(function (p) {
      var a = el('a', 'rg-sheet'); a.href = '/notes#' + p.id;
      a.appendChild(el('span', 'rg-sheet-k', T('Zuletzt geöffnet')));
      a.appendChild(el('span', 'rg-sheet-t', p.title || T('Unbenannt')));
      if (p.updated) a.appendChild(el('span', 'rg-sheet-s', HK.relTime(p.updated - Date.now() / 1000)));
      box.appendChild(a);
    });
  }
  function photoBox(box) {
    if (!photo || photo.state !== 'ok' || !photo.url) return;
    var f = el('figure', 'rg-photo'), i = el('img'); i.src = photo.url; i.alt = T('Foto von heute vor einem Jahr');
    f.appendChild(i); f.appendChild(el('figcaption', '', T('Heute vor einem Jahr')));
    box.appendChild(f);
  }
  function note(box) {
    var n = el('div', 'rg-note'); n.setAttribute('role', 'group'); n.setAttribute('aria-labelledby', 'rg-note-h');
    var pin = el('span', 'rg-pin'); pin.setAttribute('aria-hidden', 'true'); n.appendChild(pin);
    var h = el('h3', 'rg-note-h', T('Heute fällig')); h.id = 'rg-note-h'; h.tabIndex = -1; n.appendChild(h);
    if (H.items) {
      var due = dueTasks();
      if (!due.length) n.appendChild(el('p', 'rg-note-e', T('Nichts Dringendes heute')));
      var ul = el('ul', 'rg-note-l');
      due.slice(0, 6).forEach(function (task) {
        var li = el('li'), lab = el('label'), cb = el('input');
        cb.type = 'checkbox';
        cb.addEventListener('change', function () {
          if (!cb.checked || typeof H.complete !== 'function') return;
          cb.disabled = true; H.complete(task);
        });
        lab.appendChild(cb);
        var x = el('span', 'rg-note-x');
        if (task.overdue) { x.appendChild(el('span', 'rg-over', T('Überfällig') + ':')); x.appendChild(document.createTextNode(' ')); }
        x.appendChild(el('span', 'rg-note-t', task.text || ''));
        lab.appendChild(x);
        li.appendChild(lab); ul.appendChild(li);
      });
      if (due.length) n.appendChild(ul);
      if (due.length > 6) n.appendChild(el('p', 'rg-note-m', T('+ {n} weitere', { n: due.length - 6 })));
    }
    box.appendChild(n);
  }
  function table() {
    var box = $('rg-table'); if (!box) return;
    var a = document.activeElement, inNote = !!(a && a.closest && a.closest('.rg-note'));
    var href = !inNote && a && box.contains(a) && a.getAttribute('href');      // Fokus auf einem Blatt: nach dem Neuaufbau wieder dort
    box.textContent = '';
    sheets(box); photoBox(box); note(box);
    requestAnimationFrame(function () {                  // gekuerzter Titel (line-clamp): ganzer Titel als Hinweis
      [].forEach.call(box.querySelectorAll('.rg-sheet-t'), function (t) { if (t.scrollHeight > t.clientHeight + 1) t.closest('.rg-sheet').title = t.textContent; });
    });
    if (inNote) { var c = box.querySelector('.rg-note input:not([disabled])') || $('rg-note-h'); if (c) c.focus(); }
    else if (href) { var s = [].filter.call(box.querySelectorAll('a[href]'), function (x) { return x.getAttribute('href') === href; })[0]; if (s) s.focus(); }
  }
  function yearAgo() {
    var day = isoDay(new Date());
    if (photoDay === day) return;
    photoDay = day;
    var t = new Date(), tzo = new Date(t.getFullYear() - 1, t.getMonth(), t.getDate()).getTimezoneOffset();   // Tagesgrenzen in der Zeit des Browsers
    HK.api('GET', '/api/immich/year-ago?day=' + day + '&tzo=' + tzo).then(function (d) {
      if (!d || d.state !== 'ok') { photo = d; return; }
      return fetch('/api/immich/thumb/' + encodeURIComponent(d.id), { credentials: 'same-origin', headers: { 'X-Saga': '1' } })
        .then(function (r) { return r.ok ? r.blob() : null; })
        .then(function (b) { if (b) { photo = { state: 'ok', url: URL.createObjectURL(b) }; if (on()) table(); } });
    }).catch(function () { photo = null; });
  }

  // --- Ablauf -----------------------------------------------------------------------------------------------------------
  function refresh() {
    if (!built) return;
    books.forEach(paint);
    sentence(); table();
  }
  function start() {
    if (!built) { built = true; buildShelf(); }
    refresh(); windowPaint(); weather(); yearAgo();
  }
  document.addEventListener('hk-heute', function () { if (on()) refresh(); });
  setInterval(function () { if (on()) { windowPaint(); weather(); yearAgo(); } }, 10 * 60000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden && on()) { windowPaint(); weather(); yearAgo(); } });
  window.HKRegal = { show: show };
  if (on()) start();
})();
