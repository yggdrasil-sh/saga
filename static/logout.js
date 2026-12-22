/* Abmelden ueber ein Formular (templates/logout.html, security.html): wie das Menue (static/settings.js) vorher das nicht
   abgeholte Geteilte (Cache "saga-share", static/sw.js) loeschen und laufende Wiedergaben vergessen (Bugs-DB 2605).
   Ohne JavaScript schickt das Formular wie bisher ab; haengt das Loeschen, geht es nach 1 s trotzdem weiter. */
(function () {
  'use strict';
  var forms = document.querySelectorAll('form[action="/logout"]');
  for (var i = 0; i < forms.length; i++) {
    forms[i].addEventListener('submit', function (e) {
      var f = e.currentTarget, sent = false;
      var go = function () { if (!sent) { sent = true; f.submit(); } };     // submit() loest das Ereignis nicht erneut aus
      try {
        if (navigator.serviceWorker && navigator.serviceWorker.controller) navigator.serviceWorker.controller.postMessage({ op: 'clear' });
      } catch (x) { /* egal */ }
      if (!window.caches) return;
      e.preventDefault();
      setTimeout(go, 1000);
      try { window.caches.delete('saga-share').then(go, go); } catch (x) { go(); }
    });
  }
})();
