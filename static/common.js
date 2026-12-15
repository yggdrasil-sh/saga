// Saga - gemeinsame Bausteine fuer Dashboard (notes.js) und Notizen-Seite (pages.js)
// Stellt window.HK bereit. Inhalte werden ausschliesslich per textContent eingefuegt.

// Mehrsprachigkeit: T(deutscherText, {platzhalter: wert}) - Woerterbuch aus /i18n/<lang>.js (window.SAGA_I18N,
// nur abweichende Texte; fehlt ein Eintrag, bleibt der deutsche Schluessel). Sprache = <html lang>.
(function () {
  'use strict';
  var dict = window.SAGA_I18N || {}, lang = (document.documentElement.lang || 'de').toLowerCase();
  window.T = function (key, params) {
    var s = Object.prototype.hasOwnProperty.call(dict, key) ? dict[key] : key;
    if (s === key && key.indexOf('##') > 0) s = key.slice(0, key.indexOf('##'));     // 'Lesen##Rolle': Kontext nur im Schluessel
    if (params) {
      // Pluralformen {n:eins|wenige|viele} (Reihenfolge wie PLURAL_FORMS in saga/i18n) vor den Platzhaltern
      s = s.replace(/\{(\w+):([^{}]*)\}/g, function (m, k, forms) {
        if (!Object.prototype.hasOwnProperty.call(params, k)) return m;
        var f = forms.split('|'), i = PLURAL_ORDER.indexOf(pluralCat(params[k]));
        return f[Math.min(i < 0 ? f.length - 1 : i, f.length - 1)];
      });
      s = s.replace(/\{(\w+)\}/g, function (m, k) { return Object.prototype.hasOwnProperty.call(params, k) ? String(params[k]) : m; });
    }
    return s;
  };
  // CLDR-Kardinalregeln: de/en/es eins|mehrere, ru eins|wenige|viele, th keine Formen
  var PLURAL_ORDER = { ru: ['one', 'few', 'many'], th: ['other'] }[lang] || ['one', 'other'];
  function pluralCat(n) {
    var f = Number(n);
    if (lang === 'th' || !isFinite(f) || f !== Math.floor(f)) return 'other';
    var i = Math.abs(f);
    if (lang === 'ru') {
      if (i % 10 === 1 && i % 100 !== 11) return 'one';
      if (i % 10 >= 2 && i % 10 <= 4 && !(i % 100 >= 12 && i % 100 <= 14)) return 'few';
      return 'many';
    }
    return i === 1 ? 'one' : 'other';
  }
  // Datums-/Zahlenformat: Browser-Region, wenn sie zur Sprache passt (en-GB, es-MX …), sonst Standard der Sprache
  var prefs = navigator.languages || [navigator.language || ''];
  window.SAGA_LANG = lang;
  window.SAGA_LOCALE = prefs.filter(function (l) { return String(l).toLowerCase().split('-')[0] === lang; })[0] ||
    ({ de: 'de-DE', en: 'en-US', es: 'es-ES', ru: 'ru-RU', th: 'th-TH' }[lang] || lang);
  // Thai: gregorianischer Kalender statt buddhistischer Jahreszaehlung (th-TH -> th-TH-u-ca-gregory)
  if (lang === 'th' && !/-u-.*ca-/.test(window.SAGA_LOCALE)) window.SAGA_LOCALE += '-u-ca-gregory';
})();

(function () {
  'use strict';
  var LOC = window.SAGA_LOCALE;
  // Wochentage kurz, Montag zuerst (Kalender-Raster)
  function weekdaysShort() {
    var f = new Intl.DateTimeFormat(LOC, { weekday: 'short' }), out = [];
    for (var i = 0; i < 7; i++) out.push(f.format(new Date(2024, 0, 1 + i)).replace(/\.$/, ''));    // 1.1.2024 = Montag
    return out;
  }
  // relative Angabe ("vor 5 Minuten", "in 2 days") - n Sekunden (negativ = Vergangenheit)
  var rtf = window.Intl && Intl.RelativeTimeFormat ? new Intl.RelativeTimeFormat(LOC, { numeric: 'auto' }) : null;
  function relTime(sec) {
    // erst auf die Einheit runden, dann pruefen, ob die naechste passt: 59,6 s = "vor 1 Minute", nicht "vor 60 Sekunden" (BUG-099)
    var U = [['second', 1, 60], ['minute', 60, 60], ['hour', 3600, 24], ['day', 86400, 7], ['week', 86400 * 7, 30 / 7], ['month', 86400 * 30, Infinity]];
    var u = 'second', v = Math.round(sec);
    for (var i = 0; i < U.length; i++) {
      u = U[i][0]; v = Math.round(sec / U[i][1]);
      if (U[i][0] === 'week' ? Math.abs(sec) < 86400 * 30 : Math.abs(v) < U[i][2]) break;
    }
    return rtf ? rtf.format(v, u) : String(v) + ' ' + u;
  }
  // Kennung dieses Tabs (nur im Speicher, je Laden neu): der Live-Kanal schickt eigene Aenderungen an alle anderen
  // Tabs, nur nicht an den ausloesenden zurueck (X-Saga-Tab bei Anfragen, ?tab= beim Live-Kanal)
  var TAB = (function () {
    var a = new Uint8Array(12);
    try { crypto.getRandomValues(a); } catch (e) { for (var i = 0; i < a.length; i++) a[i] = Math.floor(Math.random() * 256); }
    return Array.prototype.map.call(a, function (x) { return ('0' + x.toString(16)).slice(-2); }).join('');
  })();
  var H = { 'X-Saga': '1', 'X-Saga-Tab': TAB, 'X-Saga-Chat': '3' };       // X-Saga-Chat: 2 = saga-chat/v2 (2.3), 3 = Stufe 3 (Krypto ueber Handles, 2.5)
  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }

  // API: Session-Cookie + eigener Header (erzwingt CORS-Preflight -> keine Cross-Site-Requests)
  // Beim Verlassen/Neuladen der Seite (leaving) mit keepalive: so ueberlebt das letzte Speichern das Entladen (BUG-012).
  // keepalive erlaubt hoechstens 64 KB je Anfrage - groessere Inhalte gehen normal (dann warnt beforeunload, s. pages.js).
  var leaving = false, leaveT = null;
  // Grenze gilt in Bytes: Umlaute/Emoji/CJK sind in UTF-8 2-4 Bytes - sonst lehnt fetch die keepalive-Anfrage ab
  function utf8Len(s) { return s.length < 15000 ? s.length * 3 : (window.TextEncoder ? new TextEncoder().encode(s).length : s.length * 3); }
  // 2777 (Server-Schalter mfa_strict): Admin verlangt einen zweiten Faktor, das Konto hat keinen - der Server lehnt alles
  // ausser der Einrichtung ab (403 code mfa_setup_required, Live-Kanal bye mfa, WebSocket 4430). Einmal: HK.mfaBlocked an
  // (Live-Kanal, Abfragen, Wiederholungen und Wiederverbinden halten an), Ereignis 'hk-mfa-setup', weiter zur Einrichtung.
  var MFA_CODE = 'mfa_setup_required';
  function mfaSetup() {
    var hk = window.HK; if (!hk || hk.mfaBlocked) return;
    hk.mfaBlocked = true;
    try { document.dispatchEvent(new CustomEvent('hk-mfa-setup')); } catch (e) { /* alter Browser */ }
    if (location.pathname !== '/security') location.assign('/security');
  }
  function api(method, url, body) {
    var h = Object.assign({}, H), data = body !== undefined ? JSON.stringify(body) : undefined;
    if (body !== undefined) h['Content-Type'] = 'application/json';
    return fetch(url, { method: method, credentials: 'same-origin', headers: h, body: data,
                        keepalive: leaving && method !== 'GET' && (!data || utf8Len(data) < 60000) })
      .then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (d) {
          if (!r.ok) {
            var e = new Error(d.error || ('HTTP ' + r.status)); e.status = r.status; e.data = d;   // Konflikt: e.data.by
            if (r.status === 403 && d && d.code === MFA_CODE) { e.code = MFA_CODE; mfaSetup(); }    // 2777
            throw e;
          }
          if (method !== 'GET' && window.HK && window.HK.host) try { window.HK.host._changed(method, url); } catch (x) { /* Bruecke (static/host.js) */ }
          return d;
        });
      });
  }

  // Seite wird verlassen (beforeunload/pagehide): offenes Eingabefeld einer Datenbank-Zelle abschliessen (sein blur
  // speichert), danach laufen Speicher-Anfragen kurz mit keepalive. Wird das Verlassen abgebrochen, endet der Modus wieder.
  function leave() {
    leaving = true; clearTimeout(leaveT); leaveT = setTimeout(function () { leaving = false; }, 3000);
    var a = document.activeElement;
    if (a && a.matches && a.matches('.val-in, .db-title-in')) a.blur();
  }
  window.addEventListener('beforeunload', leave, true);
  window.addEventListener('pagehide', leave, true);

  // Zahl aus einer Eingabe in der Sprache der Oberflaeche lesen: de/es "1.200,5", en "1,200.5" (BUG-013). Ein einzelnes
  // Trennzeichen gilt als Tausenderpunkt nur bei 3er-Gruppen ("1.200" de = 1200), sonst als Komma ("1.5" = 1,5).
  // Ergebnis: Zahl oder NaN.
  var DEC = (function () {
    try { var p = new Intl.NumberFormat(LOC).formatToParts(1.5).filter(function (x) { return x.type === 'decimal'; })[0]; return p ? p.value : '.'; }
    catch (e) { return '.'; }
  })();
  function parseNum(s) {
    s = String(s == null ? '' : s).replace(/[\s'’]/g, '').replace(/^−/, '-');
    if (!s) return NaN;
    if (/^[+-]?\d+$/.test(s)) return Number(s);
    var hasDot = s.indexOf('.') >= 0, hasComma = s.indexOf(',') >= 0;
    if (hasDot && hasComma) {                                  // beide: das hintere ist das Dezimalzeichen
      var d = s.lastIndexOf('.') > s.lastIndexOf(',') ? '.' : ',', g = d === '.' ? ',' : '.';
      var re = new RegExp('^[+-]?\\d{1,3}(\\' + g + '\\d{3})+\\' + d + '\\d*$');
      return re.test(s) ? Number(s.split(g).join('').replace(d, '.')) : NaN;
    }
    if (!hasDot && !hasComma) return /^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(s) ? Number(s) : NaN;
    var c = hasDot ? '.' : ',', n = s.split(c).length - 1;
    var grouped = new RegExp('^[+-]?\\d{1,3}(\\' + c + '\\d{3})+$').test(s);
    if (grouped && (c !== DEC || n > 1)) return Number(s.split(c).join(''));        // Tausender-Trennung
    if (n === 1 && /^[+-]?(\d+[.,]\d*|[.,]\d+)$/.test(s)) return Number(s.replace(c, '.'));     // Dezimalzeichen
    return NaN;
  }
  // Zahl zum Bearbeiten in der Sprache der Oberflaeche (ohne Tausendertrennung): de 1234,5 / en 1234.5
  function editNum(v) {
    if (v == null || v === '' || isNaN(Number(v))) return v == null ? '' : String(v);
    var s = String(Number(v));
    return /e/i.test(s) ? s : s.replace('.', DEC);
  }

  // Einstellungen pro Browser (offen/zu, zuletzt geoeffnete Seite …)
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }

  var fUpd = new Intl.DateTimeFormat(LOC, { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  function escapeHtml(s) { var d = document.createElement('div'); d.textContent = s; return d.innerHTML; }

  // Kurze Rueckmeldung unten in der Mitte, optional mit Aktion (z.B. "Rueckgaengig"); ms: Anzeigedauer (sonst 3,5 bzw. 7 s)
  var toastEl = el('div', 'toast'); toastEl.hidden = true;
  // A11Y-06: Ansage ueber eine Region, die immer im Baum steht (sie wurde sonst im selben Takt sichtbar und gefuellt und
  // oft verpasst); die Aktion verfaellt nicht, solange Maus oder Fokus auf der Meldung sind
  var toastSr = el('div', 'sr-only'); toastSr.setAttribute('role', 'status'); toastSr.setAttribute('aria-live', 'polite');
  document.body.appendChild(toastSr);
  var toastHold = false, toastWait = 0;
  toastEl.addEventListener('mouseenter', function () { toastHold = true; });
  toastEl.addEventListener('mouseleave', function () { toastHold = false; });
  toastEl.addEventListener('focusin', function () { toastHold = true; });
  toastEl.addEventListener('focusout', function () { toastHold = false; });
  function toastHide() { if (toastHold) { toastT = setTimeout(toastHide, 1000); return; } toastEl.hidden = true; }
  document.body.appendChild(toastEl);
  var toastT = null;
  function toast(msg, actionLabel, onAction, ms) {
    toastEl.textContent = msg; toastEl.hidden = false;
    clearTimeout(toastWait); toastSr.textContent = '';
    toastWait = setTimeout(function () { toastSr.textContent = msg + (actionLabel ? ' – ' + actionLabel : ''); }, 60);
    if (actionLabel) {
      var b = el('button', 'toast-action', actionLabel); b.type = 'button';
      b.addEventListener('click', function () { toastEl.hidden = true; onAction(); });
      toastEl.appendChild(b);
    }
    clearTimeout(toastT); toastHold = false; toastT = setTimeout(toastHide, ms || (actionLabel ? 7000 : 3500));
  }

  // Popup-Menues im Notion-Stil: Symbol + Text + Zusatzinfo, seitliche Untermenues, optionales Suchfeld,
  // Tastatur (Pfeile, Enter, Esc). Ein Hauptmenue + ein Untermenue, beide am <body>.
  var menuEl = el('div', 'menu'); menuEl.setAttribute('role', 'menu'); menuEl.hidden = true;
  var subEl = el('div', 'menu menu-sub'); subEl.setAttribute('role', 'menu'); subEl.hidden = true;
  document.body.appendChild(menuEl); document.body.appendChild(subEl);
  var menuOwner = null, subOwner = null, menuAt = null, menuCtx = false;   // menuAt: Lage des Ausloesers beim Oeffnen (Bugs-DB 2255)
  function closeSub() { subEl.hidden = true; subEl.textContent = ''; menuEl.classList.remove('menu-covered'); if (subOwner) { subOwner.classList.remove('sub-open'); subOwner.setAttribute('aria-expanded', 'false'); } subOwner = null; }
  var lastOwner = null, lastAt = 0;     // zuletzt geschlossenes Menue: Ausloeser (Dialoge geben den Fokus dorthin zurueck)
  function closeMenu() { closeSub(); menuEl.hidden = true; menuEl.textContent = ''; if (menuOwner) { menuOwner.setAttribute('aria-expanded', 'false'); lastOwner = menuOwner; lastAt = Date.now(); } menuOwner = null; }
  function place(m, r, side) {
    var mw = m.offsetWidth, mh = m.offsetHeight, W = window.innerWidth, H = window.innerHeight, left, top;
    if (side) {                                  // Untermenue: rechts neben dem Eintrag, sonst links
      if (r.right + 4 + mw <= W - 8) left = r.right + 4;
      else if (r.left - mw - 4 >= 8) left = r.left - mw - 4;
      else return false;                         // passt nirgends daneben (schmales Fenster, Peek-Rahmen) -> openSub
      top = Math.min(r.top - 6, H - mh - 8);
    } else {                                     // Hauptmenue: unter dem Knopf, sonst darueber
      left = r.left < W / 2 ? r.left : r.right - mw;
      top = r.bottom + 6 + mh > H ? r.top - mh - 6 : r.bottom + 6;
    }
    // linker/oberer Rand hat Vorrang: lieber rechts/unten scrollen als links abgeschnitten (max-width/-height im CSS)
    m.style.left = Math.max(8, Math.min(left, W - mw - 8)) + 'px'; m.style.top = Math.max(8, Math.min(top, H - mh - 8)) + 'px';
    return true;
  }
  function addSearch(m, placeholder) {
    var s = el('input', 'menu-search'); s.type = 'text'; s.placeholder = placeholder; s.setAttribute('aria-label', placeholder);
    s.addEventListener('input', function () {
      var q = s.value.trim().toLowerCase();
      [].forEach.call(m.querySelectorAll('.menu-item'), function (b) { b.hidden = !!q && b.textContent.toLowerCase().indexOf(q) < 0; });
      [].forEach.call(m.querySelectorAll('.menu-label, .menu-sep, .menu-hint'), function (x) { x.hidden = !!q; });
      m.classList.toggle('menu-q', !!q);            // Eintraege .mi-q (z. B. Ziele aus Untermenues) nur bei einer Suche
    });
    s.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); var f = visibleItems(m)[0]; if (f) f.click(); }
    });
    m.insertBefore(s, m.firstChild); return s;
  }
  // A11Y-35: Menue schliessen, wenn der Fokus per Tastatur hinauslaeuft (Klick daneben schliesst es schon)
  [menuEl, subEl].forEach(function (m) {
    m.addEventListener('focusout', function (e) {
      var to = e.relatedTarget; if (!to || menuEl.hidden) return;
      if (menuEl.contains(to) || subEl.contains(to) || to === menuOwner) return;
      closeMenu();
    });
  });
  function openMenu(anchor, build, opts) {
    if (menuOwner === anchor) { closeMenu(); return; }
    closeMenu(); menuEl.classList.remove('menu-q'); build(menuEl);
    menuEl.classList.toggle('menu-top', !!(anchor.closest && anchor.closest('.modal, .hk-modal')));   // aus einem Dialog: darueber
    menuEl.classList.toggle('menu-call', !!(anchor.closest && anchor.closest('.cl-win')));           // aus dem Anruffenster (z 200)
    var search = opts && opts.search ? addSearch(menuEl, opts.search) : null;
    menuEl.hidden = false; menuOwner = anchor; anchor.setAttribute('aria-expanded', 'true');
    menuAt = anchor.getBoundingClientRect();
    menuCtx = !!(anchor.classList && anchor.classList.contains('ctx-anchor'));   // Kontextmenue: fester Punkt, Text laeuft weg
    place(menuEl, menuAt, false);
    var first = search || menuEl.querySelector('button'); if (first) first.focus();
  }
  function openSub(item, build, opts) {
    if (subOwner === item) return;
    closeSub(); build(subEl);
    if (opts && opts.search) addSearch(subEl, opts.search);
    subEl.hidden = false; subOwner = item; item.classList.add('sub-open'); item.setAttribute('aria-expanded', 'true');
    if (place(subEl, item.getBoundingClientRect(), true)) return;
    if (opts && opts.hover) { closeSub(); return; }             // nur beim Ueberfahren: Menue nicht ungefragt austauschen
    // Kein Platz neben dem Menue: Untermenue tritt an die Stelle des Hauptmenues (das wird ausgeblendet, statt
    // darueber offen zu liegen); oben "‹ <Eintrag>" fuehrt zurueck (wie Esc / Pfeil links).
    var back = el('button', 'menu-back'); back.type = 'button';
    back.appendChild(window.HK && window.HK.iconBox ? window.HK.iconBox('i:chevron-left', 'mi-ic', 16) : el('span', 'mi-ic', '‹')); back.appendChild(el('span', 'mi-t', (item.querySelector('.mi-t') || item).textContent));
    back.addEventListener('click', function () { var so = subOwner; closeSub(); if (so) so.focus(); });
    subEl.insertBefore(back, subEl.firstChild);
    var mr = menuEl.getBoundingClientRect();
    menuEl.classList.add('menu-covered');
    place(subEl, { left: mr.left, right: mr.right, top: mr.top - 6, bottom: mr.top - 6 }, false);
    subEl.style.top = Math.max(8, Math.min(mr.top, window.innerHeight - subEl.offsetHeight - 8)) + 'px';
  }
  // menuItem(text, aktion, {icon, ic, hint, hintBelow, kbd (Anzeige), keys (aria-keyshortcuts), on, danger, sub: function(menu){...}, subSearch: 'Platzhalter'})
  // ic: 'trash' bzw. icon: 'i:trash' = Linien-Symbol aus static/icons.js (VD-17); sonst icon als Zeichen wie bisher
  function menuItem(label, onClick, opts) {
    opts = opts || {};
    var b = el('button', 'menu-item' + (opts.on ? ' on' : '') + (opts.danger ? ' danger' : '') + (opts.sub ? ' has-sub' : ''));
    b.type = 'button'; b.setAttribute('role', 'menuitem');
    var ic = opts.ic ? 'i:' + opts.ic : opts.icon;
    if (ic && typeof ic === 'string' && ic.indexOf('i:') === 0) {
      if (window.HK && window.HK.iconBox) b.appendChild(window.HK.iconBox(ic, 'mi-ic', 16));
      else b.appendChild(el('span', 'mi-ic'));
    } else if (ic) b.appendChild(el('span', 'mi-ic', ic));
    if (opts.hint && opts.hintBelow) {                 // Bughunt D13: langer Hinweis als zweite Zeile (sonst abgeschnitten)
      var tx = el('span', 'mi-tx'); tx.appendChild(el('span', 'mi-t', label)); tx.appendChild(el('span', 'mi-hint', opts.hint)); b.appendChild(tx);
    } else {
      b.appendChild(el('span', 'mi-t', label));
      if (opts.hint) b.appendChild(el('span', 'mi-hint', opts.hint));
    }
    if (opts.kbd) { b.appendChild(el('kbd', 'mi-kbd', opts.kbd)); if (opts.keys) b.setAttribute('aria-keyshortcuts', opts.keys); }   // UX-19: Kuerzel rechts wie im /-Menue
    if (opts.sub) {
      b.appendChild(window.HK && window.HK.iconBox ? window.HK.iconBox('i:chevron-right', 'mi-arrow', 14) : el('span', 'mi-arrow', '›')); b.setAttribute('aria-haspopup', 'menu'); b.setAttribute('aria-expanded', 'false');
      var openIt = function () { openSub(b, opts.sub, { search: opts.subSearch }); };
      b.addEventListener('mouseenter', function () { openSub(b, opts.sub, { search: opts.subSearch, hover: true }); });
      b.addEventListener('click', function () { openIt(); var f = subEl.querySelector('input.menu-search, .menu-item'); if (f) f.focus(); });
    } else {
      b.addEventListener('mouseenter', function () { if (menuEl.contains(b)) closeSub(); });   // anderes Hauptmenue-Element -> Untermenue zu
      b.addEventListener('click', function () { closeMenu(); if (onClick) onClick(); });
    }
    return b;
  }
  function menuLabel(text) { return el('div', 'menu-label', text); }
  function visibleItems(m) { var q = m.classList.contains('menu-q'); return [].filter.call(m.querySelectorAll('.menu-item'), function (b) { return !b.hidden && !b.disabled && (q || !b.classList.contains('mi-q')); }); }
  // Bughunt D21: Sprunglink "Zum Inhalt" - Fokus direkt auf das erste sichtbare Ziel (ohne #-Adresse: die Seiten nutzen
  // den Hash fuer die geoeffnete Seite)
  document.addEventListener('click', function (e) {
    var a = e.target && e.target.closest && e.target.closest('.skip-link[data-skip]'); if (!a) return;
    e.preventDefault();
    var t = a.dataset.skip.split(' ').map(function (id) { return document.getElementById(id); })
      .filter(function (x) { return x && x.getClientRects().length && !x.closest('[hidden]'); })[0];
    if (!t) return;
    if (!t.hasAttribute('tabindex') && !/^(INPUT|BUTTON|A|TEXTAREA|SELECT)$/.test(t.tagName)) t.setAttribute('tabindex', '-1');
    t.focus(); if (t.scrollIntoView) t.scrollIntoView({ block: 'start' });
  });
  document.addEventListener('mousedown', function (e) {
    if (menuOwner && !menuEl.contains(e.target) && !subEl.contains(e.target) && !menuOwner.contains(e.target)) closeMenu();
  });
  document.addEventListener('keydown', function (e) {
    if (!menuOwner) return;
    var inSub = subEl.contains(document.activeElement), m = inSub ? subEl : menuEl;
    var a = document.activeElement, onItem = a && a.classList && a.classList.contains('menu-item'), onSearch = a && a.classList && a.classList.contains('menu-search');
    if (e.key === 'Escape') {
      e.preventDefault();
      if (!subEl.hidden && subOwner) { var so = subOwner; closeSub(); so.focus(); }
      else { var o = menuOwner; closeMenu(); o.focus(); }
      return;
    }
    if (!onItem && !onSearch) return;                       // Eingabefelder/Auswahllisten im Menue nicht stoeren
    var items = visibleItems(m), i = items.indexOf(a);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault(); if (!items.length) return;
      var n = e.key === 'ArrowDown' ? (i + 1) % items.length : (i <= 0 ? items.length - 1 : i - 1);
      items[n].focus();
    } else if (e.key === 'ArrowRight' && onItem && a.classList.contains('has-sub')) {
      e.preventDefault(); a.click();
    } else if (e.key === 'ArrowLeft' && inSub && subOwner) {
      e.preventDefault(); var so2 = subOwner; closeSub(); so2.focus();
    }
  });
  window.addEventListener('resize', closeMenu);
  window.addEventListener('hashchange', closeMenu);         // Seitenwechsel bei offenem Menue (2255: frueher schloss das Scrollen)
  window.addEventListener('popstate', closeMenu);
  // Scrollen schliesst Menues nur, wenn sich dabei der Ausloeser bewegt (Bugs-DB 2255) - sonst wuerde jeder fremde Container
  // (z. B. #pg-modal-body, der sein Zuruecksetzen erst im naechsten Frame meldet) ein gerade geoeffnetes Menue schliessen.
  // Scrollen INNERHALB eines Menues (lange Listen) schliesst nie.
  window.addEventListener('scroll', function (e) {
    if (!menuOwner) return;
    var tg = e.target;                         // kann auch das Fenster/Dokument selbst sein (kein Element)
    if (tg instanceof Element && (menuEl.contains(tg) || subEl.contains(tg))) return;
    var r = menuOwner.getBoundingClientRect();
    if (menuCtx || !menuAt || !menuOwner.isConnected || Math.abs(r.left - menuAt.left) > 2 || Math.abs(r.top - menuAt.top) > 2) closeMenu();
  }, true);

  // Waagrecht scrollende Leisten (Reiter auf dem Handy): Verlauf am Rand, solange dort noch etwas steht,
  // und den aktiven Eintrag sichtbar machen. Rueckgabe: Funktion zum Nachziehen (z. B. nach Reiterwechsel).
  function scrollFade(bar, active) {
    if (!bar) return function () {};
    function upd() {
      var max = bar.scrollWidth - bar.clientWidth;
      bar.classList.toggle('fade-l', bar.scrollLeft > 2);
      bar.classList.toggle('fade-r', max > 2 && bar.scrollLeft < max - 2);
    }
    function reveal(a) {
      a = a || (active && bar.querySelector(active));
      if (a && bar.scrollWidth > bar.clientWidth) {
        var l = a.getBoundingClientRect().left - bar.getBoundingClientRect().left + bar.scrollLeft, r = l + a.offsetWidth;
        if (l < bar.scrollLeft + 24) bar.scrollLeft = Math.max(0, l - 24);
        else if (r > bar.scrollLeft + bar.clientWidth - 24) bar.scrollLeft = r - bar.clientWidth + 24;
      }
      upd();
    }
    bar.addEventListener('scroll', upd, { passive: true });
    if (window.ResizeObserver) new ResizeObserver(function () { upd(); }).observe(bar);     // faellt mit der Leiste weg
    else window.addEventListener('resize', upd);
    reveal();
    return reveal;
  }

  // Adresse zur Anzeige: Umbruch nur nach "/" (je Abschnitt ein Stueck, dazwischen <wbr> = U+200B nur in der
  // Darstellung - beim Kopieren bleibt die Adresse unveraendert). Zu lange Abschnitte duerfen notfalls umbrechen.
  function urlNode(url, tag, cls) {
    var s = String(url || ''), o = /^[a-z][a-z0-9+.-]*:\/\/[^\/]*\/?/i.exec(s), head = o ? o[0] : '';   // "https://host/" bleibt ganz
    var n = el(tag || 'span', cls), parts = (head ? [head] : []).concat(s.slice(head.length).replace(/\//g, '/\n').split('\n'))
      .filter(function (p) { return p; });
    n.classList.add('hk-url');
    parts.forEach(function (p, i) { n.appendChild(el('span', 'hk-url-seg', p)); if (i < parts.length - 1) n.appendChild(document.createElement('wbr')); });
    return n;
  }
  // Uebersetzten Text mit Platzhaltern als Knoten: fmtNodes(T('Neue Adresse: {url} (bisher {old})'), {url: node|text, ...})
  function fmtNodes(s, params) {
    var f = document.createDocumentFragment(), re = /\{(\w+)\}/g, last = 0, m;
    while ((m = re.exec(s))) {
      if (m.index > last) f.appendChild(document.createTextNode(s.slice(last, m.index)));
      var v = Object.prototype.hasOwnProperty.call(params, m[1]) ? params[m[1]] : m[0];
      f.appendChild(v instanceof Node ? v : document.createTextNode(String(v)));
      last = re.lastIndex;
    }
    if (last < s.length) f.appendChild(document.createTextNode(s.slice(last)));
    return f;
  }

  // Fehler direkt am Feld: Feld markiert (aria-invalid), Text darunter. Ohne Fehler steht dort der Hilfetext (oder
  // nichts). -> set(fehler); set.hint(text) tauscht den Hilfetext.
  var fmSeq = 0;
  function fieldMsg(inp, box, hint) {
    box.id = box.id || 'hk-fm-' + (++fmSeq);
    inp.setAttribute('aria-describedby', box.id);
    var cur = '';
    function draw() {
      inp.classList.toggle('is-err', !!cur);
      if (cur) inp.setAttribute('aria-invalid', 'true'); else inp.removeAttribute('aria-invalid');
      box.textContent = cur || hint || ''; box.className = 'hk-fieldmsg' + (cur ? ' err' : ''); box.hidden = !cur && !hint;
    }
    function set(err) { cur = err || ''; draw(); }
    set.hint = function (h) { hint = h || ''; draw(); };
    draw();
    return set;
  }

  // Einheitliche Rueckfrage statt confirm(): Titel, Text, [Abbrechen] [Bestaetigen]. -> Promise<true|false>.
  // opts: {title, text (Text oder Knoten), ok, cancel, danger}. Esc/Klick daneben = Abbrechen; Fokus bleibt im Dialog,
  // bei destruktiven Aktionen startet er auf "Abbrechen". Liegt ueber allen anderen Dialogen.
  var askOpen = null;
  // Melden-Bauteil (2.6, Bugs-DB 2258 Teil a): ein Dialog fuer Chat-Nachrichten und KI-Antworten - Grund, mitgeschickter
  // Text (vorbelegt, abwaehlbar, aenderbar). opts: {title, hint, text, include (Beschriftung), cls (zusaetzliches Praefix fuer
  // Klassen, z. B. 'ct-rep'), send (r -> Promise: Senden im Dialog - bei Fehler bleibt er mit dem Text offen)}.
  // -> Promise {reason, text} (gesendet) bzw. null (abgebrochen).
  function report(opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      var prev = document.activeElement, back = lastOwner && Date.now() - lastAt < 2500 ? lastOwner : null, px = opts.cls ? ' ' + opts.cls : '', sending = false;
      var cl = function (k) { return 'hk-rep-' + k + (opts.cls ? ' ' + opts.cls + '-' + k : ''); };
      var ov = el('div', 'hk-ask hk-rep' + px), box = el('div', 'hk-ask-box hk-rep-box'), uid = 'hk-rep-' + Date.now();
      box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-labelledby', uid + '-t');
      var h = el('h2', 'hk-ask-t', opts.title || window.T('Melden')); h.id = uid + '-t'; box.appendChild(h);
      if (opts.hint) box.appendChild(el('p', 'hk-hint', opts.hint));
      var lab = el('label', cl('l'), window.T('Grund')), sel = el('select', 'hk-in ' + cl('reason')); sel.id = uid + '-r'; lab.htmlFor = sel.id;
      [['spam', window.T('Spam')], ['abuse', window.T('Belästigung oder Beleidigung')], ['illegal', window.T('Rechtswidrige Inhalte')], ['other', window.T('Sonstiges')]].forEach(function (o) {
        var op = el('option', null, o[1]); op.value = o[0]; sel.appendChild(op);
      });
      box.appendChild(lab); box.appendChild(sel);
      var inc = el('label', 'hk-check ' + cl('inc')), cb = el('input'); cb.type = 'checkbox'; cb.checked = true;
      inc.appendChild(cb); inc.appendChild(document.createTextNode(' ' + (opts.include || window.T('Text der gemeldeten Nachrichten mitschicken'))));
      var ta = el('textarea', 'hk-in ' + cl('text')); ta.rows = 4; ta.maxLength = 2000; ta.value = String(opts.text || '').slice(0, 2000);
      ta.setAttribute('aria-label', window.T('Mitgeschickter Text'));
      cb.addEventListener('change', function () { ta.hidden = !cb.checked; });
      box.appendChild(inc); box.appendChild(ta);
      box.appendChild(el('p', 'hk-hint', window.T('Du kannst den Text vor dem Senden ändern oder kürzen.')));
      var err = el('p', 'hk-status err hk-rep-err'); err.setAttribute('role', 'alert'); err.hidden = true; box.appendChild(err);
      var bar = el('div', 'hk-ask-bar');
      var no = el('button', 'btn', window.T('Abbrechen')); no.type = 'button';
      var yes = el('button', 'btn btn-danger ' + cl('send'), window.T('Melden')); yes.type = 'button';
      bar.appendChild(no); bar.appendChild(yes); box.appendChild(bar); ov.appendChild(box);
      function done(v) {
        window.removeEventListener('keydown', key, true); ov.remove();
        // Menueeintrag ist meist schon weg: dann zurueck zum Element, das das Menue geoeffnet hat
        var to = prev && document.contains(prev) ? prev : (back && document.contains(back) ? back : null);
        if (to && to.focus) { try { to.focus(); } catch (e) { /* egal */ } }
        resolve(v);
      }
      function key(e) {
        if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); if (!sending) done(null); return; }
        if (e.key !== 'Tab') return;
        var f = [sel, cb].concat(ta.hidden ? [] : [ta]).concat([no, yes]), i = f.indexOf(document.activeElement);
        e.preventDefault(); e.stopImmediatePropagation();
        f[(i + (e.shiftKey ? f.length - 1 : 1)) % f.length].focus();   // Fokus bleibt im Dialog
      }
      no.addEventListener('click', function () { if (!sending) done(null); });
      yes.addEventListener('click', function () {
        if (sending) return;
        var r = { reason: sel.value, text: cb.checked ? ta.value.trim() : '' };
        if (!opts.send) { done(r); return; }
        sending = true; yes.disabled = true; no.disabled = true; box.setAttribute('aria-busy', 'true'); err.hidden = true;
        var slow = new Promise(function (_, rej) { setTimeout(function () { rej(new Error('timeout')); }, 30000); });   // haengt nie fest
        Promise.race([Promise.resolve().then(function () { return opts.send(r); }), slow]).then(function () { done(r); }, function (e) {
          sending = false; yes.disabled = false; no.disabled = false; box.setAttribute('aria-busy', 'false');
          var m = e && e.message;                          // Netzfehler ("Failed to fetch") und Zeitueberschreitung: eigener Satz
          err.textContent = !m || m === 'timeout' || e instanceof TypeError ? window.T('Senden fehlgeschlagen – bitte erneut versuchen.') : m;
          err.hidden = false;
          yes.focus();                                     // Dialog bleibt offen, der Text bleibt
        });
      });
      // Doppelklick auf "Melden ...": der zweite Druck trifft den Hintergrund - das ist kein Abbrechen
      ov.addEventListener('mousedown', function (e) { if (e.target === ov && e.detail < 2 && !sending) done(null); });
      window.addEventListener('keydown', key, true);
      document.body.appendChild(ov); sel.focus();
    });
  }
  // Leerer Zustand (2.6, Bugs-DB 2031): ein Bauteil fuer alle Orte - kurzer Satz, was hier erscheint, und ein klarer Knopf
  // zum naechsten Schritt. Fehlt eine Voraussetzung (need), stehen deren Hinweis und Knopf an seiner Stelle.
  // opts: {text, hint?, icon? (Zeichen), action?: {label, href? | run?}, need?: {text, label, href? | run?}, cls?, small?}
  // -> Element .hk-empty. Spaeter setzt die Kennenlernen-Karte der KI (K-I) hier an - leere Zustaende bleiben ohne KI vollstaendig.
  function emptyState(opts) {
    opts = opts || {};
    var box = el('div', 'hk-empty' + (opts.small ? ' hk-empty-sm' : '') + (opts.cls ? ' ' + opts.cls : ''));
    if (opts.icon) { var ic = el('div', 'hk-empty-ic', opts.icon); ic.setAttribute('aria-hidden', 'true'); box.appendChild(ic); }
    var need = opts.need, act = need || opts.action;
    box.appendChild(el('p', 'hk-empty-t', need ? need.text : opts.text));
    if (!need && opts.hint) box.appendChild(el('p', 'hk-empty-x', opts.hint));
    if (act && act.label) {
      var b;
      if (act.href) { b = el('a', 'btn btn-primary hk-empty-go', act.label); b.href = act.href; }
      else { b = el('button', 'btn btn-primary hk-empty-go', act.label); b.type = 'button'; }
      if (act.run) b.addEventListener('click', function (e) { if (!act.href) e.preventDefault(); act.run(e); });
      if (need) b.classList.add('hk-empty-need');
      box.appendChild(b);
    }
    return box;
  }
  var ASK_GONE = {};                                   // Weggeklickt/Escape/ersetzt: opts.dismiss (Standard false)
  function ask(opts) {
    if (askOpen) askOpen(ASK_GONE);
    var dis = Object.prototype.hasOwnProperty.call(opts, 'dismiss') ? opts.dismiss : false;
    return new Promise(function (resolve) {
      var prev = document.activeElement;
      var ov = el('div', 'hk-ask'), box = el('div', 'hk-ask-box');
      var uid = 'hk-ask-' + Date.now();
      box.setAttribute('role', 'alertdialog'); box.setAttribute('aria-modal', 'true');
      box.setAttribute('aria-labelledby', uid + '-t'); box.setAttribute('aria-describedby', uid + '-d');
      var h = el('h2', 'hk-ask-t', opts.title); h.id = uid + '-t';
      var p = el('p', 'hk-ask-d'); p.id = uid + '-d';
      if (opts.text instanceof Node) p.appendChild(opts.text); else p.textContent = opts.text || '';
      var bar = el('div', 'hk-ask-bar');
      var no = el('button', 'btn', opts.cancel || window.T('Abbrechen')); no.type = 'button';
      var yes = el('button', 'btn ' + (opts.danger ? 'btn-destr' : 'btn-primary'), opts.ok); yes.type = 'button';
      bar.appendChild(no); bar.appendChild(yes);
      box.appendChild(h); box.appendChild(p); box.appendChild(bar); ov.appendChild(box);
      function done(v) {
        if (askOpen !== done) return;
        askOpen = null; window.removeEventListener('keydown', key, true); ov.remove();
        if (prev && prev.focus && document.contains(prev)) { try { prev.focus(); } catch (e) { /* egal */ } }
        resolve(v === ASK_GONE ? dis : v);
      }
      function key(e) {
        if (e.key === 'Escape') { e.preventDefault(); e.stopImmediatePropagation(); done(ASK_GONE); }
        else if (e.key === 'Tab') { e.preventDefault(); (document.activeElement === no ? yes : no).focus(); }
      }
      no.addEventListener('click', function () { done(false); });
      yes.addEventListener('click', function () { done(true); });
      ov.addEventListener('mousedown', function (e) { if (e.target === ov) done(ASK_GONE); });
      window.addEventListener('keydown', key, true);
      askOpen = done; document.body.appendChild(ov);
      (opts.danger ? no : yes).focus();
    });
  }

  // Ungespeicherte Eingaben (Bugs-DB 2398): gemeinsame Rueckfrage vor dem Verlassen eines Formulars. true = verwerfen,
  // false = weiter bearbeiten (auch Escape/Klick daneben). Fokus auf "Weiter bearbeiten" - Enter verliert nichts.
  function askDiscard(text) {
    return ask({ title: window.T('Änderungen verwerfen?'), text: text || window.T('Deine Änderungen sind noch nicht gespeichert.'),
                 ok: window.T('Verwerfen'), cancel: window.T('Weiter bearbeiten'), danger: true });
  }

  // Profilbild der KI (2.1, Persona aus /api/ai/status bzw. /api/ai/persona): neutrales Symbol, darueber das Bild,
  // sobald es geladen ist (404/Fehler = Symbol bleibt). px = Anzeigegroesse.
  function aiAvatar(persona, px, cls) {
    var box = document.createElement('span'); box.className = 'ai-av' + (cls ? ' ' + cls : '');
    box.setAttribute('aria-hidden', 'true'); box.textContent = '✦';
    if (px) box.style.setProperty('--ai-av', px + 'px');
    var url = persona && persona.avatar;
    if (typeof url === 'string' && url.indexOf('/api/ai/avatar') === 0) {
      var img = document.createElement('img'); img.alt = ''; img.decoding = 'async'; img.draggable = false;
      img.addEventListener('load', function () { box.classList.add('ai-av-on'); });
      img.addEventListener('error', function () { img.remove(); box.classList.remove('ai-av-on'); });
      img.src = url + '&s=' + Math.min(256, Math.round((px || 24) * Math.min(2, window.devicePixelRatio || 1)));
      box.appendChild(img);
    }
    return box;
  }
  window.HKAIAvatar = aiAvatar;

  // Profilbild (saga/avatars.py) ueber die Initialen legen: box = vorhandenes Initialen-Element, url = person.avatar (oder
  // leer = Initialen bleiben). Das Bild erscheint erst nach dem Laden; 404/Fehler = Initialen bleiben. px = Anzeigegroesse.
  function avatarImg(box, url, px) {
    if (!box || !url || typeof url !== 'string' || url.indexOf('/api/avatar/') !== 0) return box;
    var img = document.createElement('img'); img.className = 'hk-av-img'; img.alt = ''; img.decoding = 'async';
    img.setAttribute('aria-hidden', 'true'); img.draggable = false;
    box.classList.add('hk-av-box');
    img.addEventListener('load', function () { box.classList.add('hk-av-on'); });
    // q=1: "kein Bild" kommt als 204 statt 404 (keine Fehler in der Konsole, Fix27 #15)
    var src = url + (url.indexOf('?') < 0 ? '?' : '&') + 's=' + Math.min(256, Math.round((px || 32) * Math.min(2, window.devicePixelRatio || 1))) + '&q=1';
    var tries = 0;
    // Einmal nachfassen: beim Seitenwechsel oder kurz nach dem Start scheitert ein Bild manchmal nur voruebergehend
    // (viele gleichzeitige Anfragen, Sitzung wird gerade erneuert) - sonst blieben bis zum naechsten Neuzeichnen Initialen
    img.addEventListener('error', function () {
      if (tries++ === 0 && img.isConnected) { setTimeout(function () { if (img.isConnected) img.src = src + '&r=1'; }, 1500); return; }
      img.remove(); box.classList.remove('hk-av-on');
    });
    img.src = src;
    box.appendChild(img);
    return box;
  }

  // D01: rohe Kennung ('~' + 16 Zeichen, ggf. '@host') nie zeigen - lesbarer Ersatz wie auf dem Server (saga/core.unnamed).
  // Der Server liefert Namen schon so; das hier faengt Kennungen ab, die als Name in Systemzeilen u. Ae. stehen.
  function personName(n, host) {
    var m = /^~([a-z2-7]{16})(?:@([^@\s]+))?$/.exec(String(n || '').trim());
    if (!m) return n;
    var tag = m[1].slice(-4), h = m[2] || host || '';
    return h ? T('Person auf {host} ({tag})', { host: h, tag: tag }) : T('Unbekannte Person ({tag})', { tag: tag });
  }


  // --- Aufgabenquellen (2.5, Paket 7): gemeinsam fuer Dashboard (notes.js), Block "Aufgaben" und Mein Tag (pages.js) ---
  // GET /api/tasks?with_sources=1 liefert items (Inbox + offene Zeilen abonnierter Datenbanken, fertig sortiert), sources
  // und people. Quell-Zeilen hakt PATCH /api/tasks/src/{zeile} ab (Rechte wie das Bearbeiten der Zeile).
  function tzName() { try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { return ''; } }
  function todayIso() { var d = new Date(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); }
  var TS = {
    load: function () {
      var tz = tzName();
      return api('GET', '/api/tasks?with_sources=1&today=' + todayIso() + (tz ? '&tz=' + encodeURIComponent(tz) : ''));
    },
    // Abhaken/Wieder-Oeffnen eines Eintrags der zusammengefuehrten Liste (Inbox: wie bisher inkl. Wiederholung)
    // prev (nur Zeilen): Wert vor dem Abhaken aus der Antwort ('prev') - Rueckgaengig stellt ihn wieder her (z. B. "Laeuft")
    done: function (it, on, prev) {
      if (it.kind !== 'row') return api('PATCH', '/api/tasks/' + it.id, { done: on, today: todayIso() });
      var b = { done: on, today: todayIso() };
      if (!on && prev !== undefined) b.value = prev;
      return api('PATCH', '/api/tasks/src/' + it.id, b);
    },
    patch: function (it, body) {
      body.today = todayIso();
      return api('PATCH', (it.kind === 'row' ? '/api/tasks/src/' : '/api/tasks/') + it.id, body);
    },
    // Badge "Symbol + Datenbank" einer Quell-Zeile; Klick oeffnet die Zeile
    badge: function (it, d) {
      var s = (d.sources || []).find(function (x) { return x.db === it.src; }) || {};
      var b = el('a', 'tsrc-badge'); b.href = '/notes#' + it.id;
      b.textContent = (s.icon && !/^\//.test(s.icon) ? s.icon + ' ' : '🗃️ ') + (s.title || T('Datenbank'));
      b.title = T('Eintrag öffnen');
      return b;
    },
    // Ziele fuer "+ Neue Aufgabe": Inbox und Quellen mit Bearbeiten-Recht
    targets: function (d) {
      return [{ id: '', label: '📥 ' + T('Aufgaben (Inbox)') }].concat((d.sources || []).filter(function (s) {
        return s.map && !s.inactive && (s.role === 'owner' || s.role === 'edit');
      }).map(function (s) { return { id: String(s.db), label: (s.icon && !/^\//.test(s.icon) ? s.icon : '🗃️') + ' ' + (s.title || T('Unbenannt')) }; }));
    },
    targetSelect: function (d, key) {
      var opts = TS.targets(d), s = el('select', 'tsrc-target'); s.setAttribute('aria-label', T('Ziel der neuen Aufgabe'));
      opts.forEach(function (o) { var x = el('option', null, o.label); x.value = o.id; s.appendChild(x); });
      var last = store('hk-task-target-' + key) || '';
      if (opts.some(function (o) { return o.id === last; })) s.value = last;
      s.addEventListener('change', function () { store('hk-task-target-' + key, s.value); });
      s.hidden = opts.length < 2;
      return s;
    },
    add: function (text, target, extra) {
      var b = Object.assign({ text: text, today: todayIso() }, extra || {});
      if (target) b.src = +target;
      return api('POST', '/api/tasks', b);
    },
    today: todayIso
  };

  // Design-Runde (A11Y-21/25/28/32/34): gemeinsamer Fokus-Helfer fuer Panels und Dialoge (Vorbild: Teilen-Dialog).
  // panelFocus(panel, {trap, initial, back}) legt den Fokus hinein (initial: Element/Selektor, sonst das erste
  // bedienbare Element), haelt ihn bei trap (aria-modal) per Tab im Panel und gibt ihn mit release() an den Ausloeser
  // zurueck - nur, wenn er noch im Panel bzw. auf BODY steht (wer woanders hingeklickt hat, behaelt seinen Fokus).
  function focusables(root) {
    return Array.prototype.filter.call(root.querySelectorAll('button,[href],input,select,textarea,iframe,[tabindex]:not([tabindex="-1"])'),
      function (x) { return !x.disabled && x.getClientRects().length && getComputedStyle(x).visibility !== 'hidden'; });
  }
  function panelFocus(panel, o) {
    o = o || {};
    var back = o.back || document.activeElement;
    // Aus einem Menue geoeffnet (Eintrag ist mit dem Menue verschwunden): an dessen Knopf - aber nur, wenn das Menue eben erst
    // zuging; sonst (z. B. Strg/⌘+K ohne Fokus) bliebe ein laengst geschlossener, fremder Menueknopf das Ziel (UX-10)
    if (!o.back && (!back || back === document.body || (back.closest && back.closest('.menu'))) && lastOwner && Date.now() - lastAt < 2500) back = lastOwner;
    function key(e) {
      if (e.key !== 'Tab' || panel.hidden) return;
      var f = focusables(panel); if (!f.length) return;
      var a = f[0], z = f[f.length - 1], ae = document.activeElement;
      if (e.shiftKey && (ae === a || !panel.contains(ae))) { e.preventDefault(); z.focus(); }
      else if (!e.shiftKey && (ae === z || !panel.contains(ae))) { e.preventDefault(); a.focus(); }
    }
    if (o.trap) document.addEventListener('keydown', key, true);
    if (o.initial !== false) setTimeout(function () {
      if (panel.hidden || panel.contains(document.activeElement)) return;
      var t = typeof o.initial === 'string' ? panel.querySelector(o.initial) : o.initial;
      if (!t || !t.getClientRects().length) t = focusables(panel)[0];
      if (t) try { t.focus(); } catch (e) { /* egal */ }
    }, 0);
    var done = false;
    return { back: back, release: function (restore) {
      if (done) return; done = true; document.removeEventListener('keydown', key, true);
      var ae = document.activeElement;
      if (restore === false || !back || !back.isConnected || typeof back.focus !== 'function') return;
      if (!ae || ae === document.body || panel.contains(ae)) try { back.focus(); } catch (e) { /* egal */ }
    } };
  }
  // --- Bausteine der Einstellungen (3681, UI-Rework 2/5; Aussehen: static/settings-page.css) ---------------------------
  // Gruppe = Ueberschrift (h4 ohne Klasse: "Auf dieser Seite" nimmt sie auf) + ein Satz + Karte; Zeile = links Name und
  // hoechstens ein Satz, rechts ein Bedienelement; Etikett = Status in Worten und Farbe; Speicherbalken = Textfelder,
  // die zusammengehoeren (Schalter und Auswahlen speichern sofort und zeigen "Gespeichert").
  var spN = 0;
  function spText(node, v) { if (v == null) return; if (typeof v === 'string') node.textContent = v; else node.appendChild(v); }
  function spTag(kind, text) { return el('span', 'es-tag es-tag-' + kind, text); }
  function spGroup(title, sub) {
    var g = el('div', 'es-group'); if (title) g.appendChild(el('h4', null, title));
    if (sub) g.appendChild(el('p', 'es-sub', sub));
    var c = el('div', 'es-card'); g.appendChild(c);
    return { box: g, card: c };
  }
  // name/desc: Text oder Knoten; ctl: Knoten oder Liste von Knoepfen; o.label: ganze Zeile ist ein Etikett (Schalter, Auswahl)
  function spRow(name, desc, ctl, o) {
    o = o || {};
    var r = el(o.label ? 'label' : 'div', 'es-row' + (o.cls ? ' ' + o.cls : '')), l = el('div', 'es-row-l'), n = el('div', 'es-row-n');
    if (o.icon && window.HK && HK.iconBox) { var ic = HK.iconBox('i:' + o.icon, 'es-row-ic', 18); ic.setAttribute('aria-hidden', 'true'); r.appendChild(ic); }   // Symbol-Kachel links (3681)
    n.id = 'es-n' + (++spN); spText(n, name); l.appendChild(n); r.appendChild(l);
    var d = null; if (desc != null && desc !== false) { d = el('div', 'es-row-d'); d.id = 'es-d' + spN; spText(d, desc); l.appendChild(d); }
    if (ctl) {
      var c = el('div', 'es-row-c');
      [].concat(ctl).forEach(function (x) { if (x) c.appendChild(x); });
      r.appendChild(c);
      if (o.label) [].concat(ctl).forEach(function (x) {
        if (x && /^(INPUT|SELECT)$/.test(x.tagName)) { x.setAttribute('aria-labelledby', n.id); if (d) x.setAttribute('aria-describedby', d.id); }
      });
    }
    return r;
  }
  // Zugeklappte Zeile mit Kurzfassung und Knopf "Anpassen"/"Zuklappen", darunter die Liste (3681: Glocken-Schalter bei
  // Mitteilungen, Pflichtfelder im Gedaechtnis). o.list = vorhandenes Element als Liste, o.id = dessen id, o.open = offen
  // starten, o.onToggle(offen) meldet das Umschalten (z. B. um den Zustand ueber ein Neuzeichnen zu behalten).
  function spFold(name, desc, o) {
    o = o || {};
    var tg = el('button', 'btn', T('Anpassen')); tg.type = 'button';
    var list = o.list || el('div'); list.id = o.id || list.id || 'es-fold' + (++spN); tg.setAttribute('aria-controls', list.id);
    function set(open) { list.hidden = !open; tg.setAttribute('aria-expanded', open ? 'true' : 'false'); tg.textContent = open ? T('Zuklappen') : T('Anpassen'); }
    tg.addEventListener('click', function () { set(list.hidden); if (o.onToggle) o.onToggle(!list.hidden); });
    set(!!o.open);
    return { row: spRow(name, desc, tg, { cls: o.cls }), btn: tg, list: list, set: set };
  }
  function spSwitch(on) { var i = el('input', 'hk-switch'); i.type = 'checkbox'; i.setAttribute('role', 'switch'); i.checked = !!on; return i; }
  // Langer Erklaertext hinter "Mehr dazu": Knopf (sieht aus wie ein Link) und ein Absatz, der darunter auf-/zuklappt
  function spMore(label, text) {
    var b = el('button', 'es-link', label); b.type = 'button'; b.setAttribute('aria-expanded', 'false');
    var x = el('div', 'es-row-x'); spText(x, text); x.hidden = true; x.id = 'es-x' + (++spN); b.setAttribute('aria-controls', x.id);
    b.addEventListener('click', function (e) {
      e.preventDefault(); e.stopPropagation(); x.hidden = !x.hidden; b.setAttribute('aria-expanded', x.hidden ? 'false' : 'true');
    });
    return { link: b, text: x };
  }
  // Dienst-Karte (Verbundene Dienste, 3681 B2): ein Satz (mit "Mehr dazu" fuer den langen Text), Angaben (Adresse, Konto) und eine
  // Knopfleiste. Zeichnet in `box` (ein Dienst je Karte); der Status steht als Etikett im Kopf der Karte, nicht noch einmal im Text.
  function spSvc(box, desc, detail, more) {
    var p = el('p', 'es-svc-d'); spText(p, desc); box.appendChild(p);
    if (detail) box.appendChild(el('p', 'es-svc-m', detail));
    if (more) { var m = spMore(T('Mehr dazu'), more); p.appendChild(document.createTextNode(' ')); p.appendChild(m.link); box.appendChild(m.text); }
  }
  function spActions(box, btns) {
    var a = el('div', 'es-svc-a'); [].concat(btns).forEach(function (b) { if (b) a.appendChild(b); }); box.appendChild(a); return a;
  }
  // Speicherbalken: Eintraege {label, dirty(), save() -> Promise, reset()}; erscheint, solange etwas ungespeichert ist.
  // Speichern geht der Reihe nach, ein Fehler haelt an (der Eintrag zeigt ihn selbst); Verwerfen setzt alle zurueck.
  function spSavebar(host) {
    var items = [], busy = false;
    var bar = el('div', 'es-savebar'); bar.hidden = true; bar.setAttribute('role', 'group'); bar.setAttribute('aria-label', T('Ungespeicherte Änderungen'));
    var t = el('span', 'es-savebar-t'), h = el('span', 'es-savebar-h');
    t.appendChild(el('span', 'es-savebar-n')); t.appendChild(h); t.setAttribute('role', 'status');
    var no = el('button', 'btn', T('Verwerfen')), ok = el('button', 'btn btn-primary', T('Speichern')); no.type = ok.type = 'button';
    bar.appendChild(t); bar.appendChild(no); bar.appendChild(ok); host.appendChild(bar);
    function dirty() { return items.filter(function (i) { return i.dirty(); }); }
    function refresh() {
      var d = dirty(); bar.hidden = !d.length;
      t.firstChild.textContent = d.length === 1 ? T('Ungespeicherte Änderung') : T('{n} ungespeicherte Änderungen', { n: d.length });
      h.textContent = d.length ? ' · ' + d.map(function (i) { return i.label; }).join(', ') : '';
    }
    no.addEventListener('click', function () { dirty().forEach(function (i) { i.reset(); }); refresh(); });
    ok.addEventListener('click', function () {
      if (busy) return; busy = true; ok.disabled = no.disabled = true;
      var seq = dirty().reduce(function (p, i) { return p.then(function () { return i.save(); }); }, Promise.resolve());
      seq.catch(function () { /* der Eintrag zeigt den Fehler */ }).then(function () { busy = false; ok.disabled = no.disabled = false; refresh(); });
    });
    return { bar: bar, items: items, refresh: refresh, dirty: function () { return dirty().length > 0; }, submit: function () { ok.click(); },
             add: function (i) { items.push(i); return i; } };
  }
  window.HK = { sp: { group: spGroup, row: spRow, tag: spTag, sw: spSwitch, fold: spFold, more: spMore, savebar: spSavebar, svc: spSvc, actions: spActions }, personName: personName, tab: TAB, avatarImg: avatarImg, parseNum: parseNum, editNum: editNum, scrollFade: scrollFade, $: $, el: el, t: window.T, lang: window.SAGA_LANG, locale: LOC, weekdaysShort: weekdaysShort, relTime: relTime, api: api, store: store, fUpd: fUpd, escapeHtml: escapeHtml, toast: toast,
                openMenu: openMenu, closeMenu: closeMenu, lastMenuOwner: function () { return lastOwner; }, menuItem: menuItem, menuLabel: menuLabel,
                menuOpen: function () { return !!menuOwner; }, report: report, empty: emptyState, closeSub: closeSub, ask: ask, askDiscard: askDiscard, urlNode: urlNode, fmtNodes: fmtNodes, fieldMsg: fieldMsg,
                tasks: TS, panelFocus: panelFocus, focusables: focusables, mfaSetup: mfaSetup, MFA_CODE: MFA_CODE, mfaBlocked: false,
                smooth: function () { return window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'; } };   // A11Y-07
  // Hell/Dunkel (static/theme-boot.js): wirksamer Modus statt matchMedia; Aenderungen per Ereignis 'hk-theme' auf window
  window.HK.theme = window.SagaTheme || { get: function () { return 'auto'; }, set: function () {}, toggle: function () {},
    dark: function () { return !!(window.matchMedia && matchMedia('(prefers-color-scheme: dark)').matches); } };
  window.HK.isDark = function () { return window.HK.theme.dark(); };
  // Ist gerade ein Menue offen, das aus `box` heraus geoeffnet wurde? (Schwebende Seitenleiste bleibt dann offen)
  window.HK.menuFrom = function (box) { return !!(box && !menuEl.hidden && menuOwner && box.contains(menuOwner)); };

  // --- 2.5 Anruf-Huelle (static/shell.js) -------------------------------------------------------------------------
  // Ein Anruf lebt im Dokument der Chat-Seite. Solange er laeuft, oeffnet die Chat-Seite andere Saga-Seiten in einem
  // bildschirmfuellenden Rahmen (#hk-shell-frame), statt das Dokument zu verlassen. HK.go(url) ist der gemeinsame
  // Navigationshelfer: in der Huelle -> Rahmen, im Rahmen -> normal im Rahmen (Chats zeigt die Huelle selbst; nach dem
  // Anruf geht der naechste Wechsel wieder im obersten Fenster), sonst wie location.href.
  // shellTarget: nur Seiten dieser Saga, die im Rahmen laufen duerfen (gleiche Herkunft, feste Pfade) -> relativer Pfad
  function shellTarget(href) {
    var u; try { u = new URL(String(href || ''), location.href); } catch (e) { return null; }
    if (u.origin !== location.origin || !/^\/(dashboard|notes|chats)?$/.test(u.pathname)) return null;
    if (u.pathname === '/chats' && /(^|&)panel=/.test(u.search.slice(1))) return null;
    return u.pathname + u.search + u.hash;
  }
  // Huelle, wenn dieses Fenster ihr Rahmen ist (sonst null) - gleiche Herkunft, sonst wirft frameElement/parent
  function shellOf() {
    try { var f = window.frameElement; return f && f.id === 'hk-shell-frame' && window.parent.HKShell || null; } catch (e) { return null; }
  }
  var LEAVE = /^\/(login|logout|register|security|pair)(\/|$)/;   // Anmeldung & Co.: immer im obersten Fenster
  window.HK.shell = shellOf;
  window.HK.shellTarget = shellTarget;
  window.HK.go = function (url) {
    url = String(url || '');
    var S = shellOf(), t = shellTarget(url), p = '', own = true;
    try { var pu = new URL(url, location.href); p = pu.pathname; own = pu.origin === location.origin; } catch (e) { /* egal */ }
    if (S) {
      if (t && S.chats(t)) return;                              // Chats: die Huelle zeigt sich selbst
      // Anruf vorbei, Anmeldung bzw. fremde Adresse (z. B. Abmelden beim Identitaetsanbieter): oberstes Fenster
      if (!S.busy() || LEAVE.test(p) || !own) { S.leave(url); return; }
      location.href = url; return;
    }
    if (t && window.HKShell && window.HKShell.take(t)) return;
    location.href = url;
  };
  // Mitteilung angetippt (static/sw.js fragt das Fenster zuerst): waehrend eines Anrufs oeffnet die Huelle das Ziel selbst
  if (navigator.serviceWorker && !shellOf()) navigator.serviceWorker.addEventListener('message', function (e) {
    var d = e.data; if (!d || d.op !== 'nav' || !e.ports || !e.ports[0]) return;
    var S = window.HKShell, t = shellTarget(d.url), done = false;
    try { done = !!(S && t && (S.busy() || S.on()) && S.take(t)); } catch (x) { done = false; }
    e.ports[0].postMessage({ ok: done });
  });
  (function () {
    var S = shellOf(); if (!S) return;
    document.documentElement.classList.add('hk-in-shell');                  // Kennzeichen (Tests, Gestaltung)
    // Chat-Seite im Rahmen: die Huelle ist selbst die Chat-Seite - sie zeigt sich und wirft diesen Rahmen weg
    if (location.pathname === '/chats' && !/(^|&)panel=/.test(location.search.slice(1))) {
      window.HK.shellGone = true; S.chats(location.pathname + location.search + location.hash, true); return;
    }
    // Links im Rahmen: Saga-Seiten bleiben waehrend des Anrufs im Rahmen (Browser-Standard), _top/_parent auch;
    // fremde Seiten in neuem Tab (sonst Anruf weg); nach dem Anruf wieder im obersten Fenster
    window.addEventListener('click', function (e) {
      var S2 = shellOf();
      if (!S2 || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      var a = e.target && e.target.closest && e.target.closest('a[href]'); if (!a || a.hasAttribute('download')) return;
      var tg = (a.getAttribute('target') || '').toLowerCase();
      var tn = ''; try { tn = String(window.top.name || '').toLowerCase(); } catch (x) { /* egal */ }
      if (tn && tg === tn) tg = '_top';                         // z. B. target="hk-chats", wenn die Huelle so heisst
      if (tg && tg !== '_self' && tg !== '_top' && tg !== '_parent') return;
      var u; try { u = new URL(a.getAttribute('href'), location.href); } catch (x) { return; }
      if (!/^https?:$/.test(u.protocol)) return;
      var t = shellTarget(u.href), here = location.pathname + location.search;
      if (t && S2.chats(t)) { e.preventDefault(); return; }
      if (u.origin === location.origin && u.pathname + u.search === here && u.hash && !tg) return;   // Sprung innerhalb der Seite
      if (!S2.busy()) { e.preventDefault(); S2.leave(u.href); return; }
      if (t) { if (tg) { e.preventDefault(); location.href = t; } return; }
      if (u.origin !== location.origin) { e.preventDefault(); window.open(u.href, '_blank', 'noopener'); return; }
      if (LEAVE.test(u.pathname)) { e.preventDefault(); S2.leave(u.href); return; }
      // andere Saga-Adressen (Dateien, veroeffentlichte Seiten ...) duerfen nicht in den Rahmen: neuer Tab, Anruf bleibt
      e.preventDefault(); window.open(u.href, '_blank', 'noopener');
    });
  })();
  // Seite geloescht und nach "Heute" gewechselt (pages.js): "Rueckgaengig" hier anbieten (hoechstens 30 s alt)
  (function () {
    var d = null; try { d = JSON.parse(sessionStorage.getItem('hk-del-undo') || 'null'); sessionStorage.removeItem('hk-del-undo'); } catch (e) { return; }
    if (!d || !d.id || Date.now() - (d.t || 0) > 30000 || document.body.classList.contains('embed')) return;
    var show = function () {
      toast(T('„{name}“ in den Papierkorb verschoben', { name: d.name || '' }), T('Rückgängig'), function () {
        api('POST', '/api/trash/' + d.id + '/restore').then(function () { window.HK.go('/notes#' + d.id); })
          .catch(function (err) { toast(T('Nicht wiederhergestellt: {err}', { err: err.message })); });
      });
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', show); else show();
  })();
  // 2.6 (Bugs-DB 2275 K-G): als PWA installiert (display-mode standalone) gibt es das Teilen-Ziel (Manifest share_target,
  // POST /share) - dafuer muss der Service Worker schon laufen, bevor das erste Mal geteilt wird. Im Browser-Tab und in der
  // Desktop-Huelle bleibt es wie bisher (Service Worker nur fuer Mitteilungen/Videos).
  try {
    if ('serviceWorker' in navigator && window.matchMedia && matchMedia('(display-mode: standalone)').matches
        && !navigator.serviceWorker.controller && !document.body.classList.contains('embed')) {
      navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () { /* kein Teilen-Ziel, Server-Rueckfall */ });
    }
  } catch (e) { /* aeltere Browser */ }
})();
