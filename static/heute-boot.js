// Saga - "Heute" ohne Layout-Spruenge (Bugs-DB 2548, 2724). Laedt synchron als Erstes im <body> (kein Inline-Skript wegen
// CSP script-src 'self'), also vor dem ersten Bild:
// - Leisten: der je Browser gemerkte Zustand (hk-pg-side, hk-rail) steht sofort am <body> - side.js und notes.js kommen
//   erst nach dem ersten Bild und setzen denselben Zustand nur noch einmal.
// - Platz fuer spaet geladene Teile: die zuletzt gemessene Groesse ("Weitermachen", Termine in der Aufgabenleiste, Knopf
//   "Frage ...") wird vorab freigehalten (gemerkt nur Zahlen, je Fensterbreite). Wer den Teil fuellt, gibt ihn frei:
//   HKPlatz.fertig(name, element) - entfernt die Reservierung und merkt die neue Groesse. HKPlatz.frei(name) entfernt
//   sie nur (Anfrage fehlgeschlagen - die gemerkte Groesse bleibt fuer das naechste Mal).
(function () {
  'use strict';
  var root = document.documentElement, KEY = 'hk-heute-platz';
  function read(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function load() { try { var m = JSON.parse(read(KEY) || 'null'); return m && m.w === window.innerWidth && m.p ? m.p : {}; } catch (e) { return {}; } }
  if (read('hk-pg-side') === '0') document.body.classList.add('side-hidden');
  if (read('hk-rail') === '0') document.body.classList.remove('rail-on');
  function frei(name) { root.classList.remove('hz-platz-' + name); root.style.removeProperty('--hz-platz-' + name); }
  var saved = load();
  ['recent', 'cal', 'ai'].forEach(function (n) {
    var v = saved[n];
    if (!(v > 0 && v < 2000)) return;
    root.style.setProperty('--hz-platz-' + n, v + 'px'); root.classList.add('hz-platz-' + n);
  });
  window.HKPlatz = {
    frei: frei,
    // el: fertig gefuelltes Element; wide: Breite statt Hoehe merken. Nicht sichtbar -> nichts merken.
    fertig: function (name, el, wide) {
      frei(name);
      try {
        var p = load(), r = el && el.getClientRects().length ? el.getBoundingClientRect() : null;
        if (r) p[name] = Math.round(wide ? r.width : r.height); else delete p[name];
        localStorage.setItem(KEY, JSON.stringify({ w: window.innerWidth, p: p }));
      } catch (e) { /* ohne Speicher */ }
    }
  };
})();
