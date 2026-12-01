/* Raumdisplay koppeln (2.6, Bugs-DB 2957, templates/raum_koppeln.html, saga/raum_koppeln.py): "Symbole stimmen - koppeln"
   loest den Code per API ein (Sitzung + X-Saga wie alle Einstellungen). Texte aus data-t-* der Seite. */
(function () {
  'use strict';
  var f = document.getElementById('rk-form');
  if (!f) return;
  var err = document.getElementById('rk-err'), done = document.getElementById('rk-done');
  var btn = f.querySelector('button[type=submit]');
  var FINAL = { raum_code_benutzt: 1, raum_code_abgelaufen: 1, raum_code_unbekannt: 1, raum_nicht_erlaubt: 1 };
  function show(el, txt) { el.textContent = txt || ''; el.hidden = !txt; }
  f.addEventListener('submit', function (ev) {
    ev.preventDefault();
    btn.disabled = true;
    show(err, '');
    fetch('/api/settings/raum/koppeln', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-Saga': '1' },
      body: JSON.stringify({ code: f.dataset.code, name: document.getElementById('rk-name').value,
                             raum: document.getElementById('rk-raum').value })
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) { return { ok: r.ok, d: d || {} }; });
    }).then(function (x) {
      if (x.ok && x.d.ok) {
        f.hidden = true;
        show(done, f.dataset.tDone);
        return;
      }
      show(err, x.d.error || f.dataset.tFail);
      btn.disabled = !!FINAL[x.d.code];
    }).catch(function () {
      btn.disabled = false;
      show(err, f.dataset.tFail);
    });
  });
})();
