/* Erste Schritte (2.6, Bugs-DB 2031): beim ersten Anmelden die Frage nach einer kurzen Einfuehrung (Ja -> Seite mit
   Haekchenliste, Nein -> nichts), spaeter unter Einstellungen > Hilfe wieder abrufbar. Abgehakt wird auf dem Server
   (saga/firststeps.py) - jeder Abruf von GET /api/first-steps hakt neu Erledigtes ab. Ganz ohne KI. */
(function () {
  'use strict';
  if (!window.HK || !HK.api) return;
  var api = HK.api, el = HK.el, asked = false;
  var F = window.HKFirstSteps = { st: null };

  function open(page) {                                // neue Seite: Liste neu laden, dann oeffnen
    if (location.pathname === '/notes') { location.hash = '#' + page; location.reload(); }
    else HK.go('/notes#' + page);
  }
  function answer(yes) {
    return api('POST', '/api/first-steps', { answer: yes ? 'yes' : 'no' }).then(function (r) {
      F.st = Object.assign({}, F.st || {}, { ask: false, state: F.st && F.st.state === 'yes' ? 'yes' : (yes ? 'yes' : 'no'), page: r.page || null });
      return r;
    });
  }
  // nicht ueber anderen Dialogen oder offenen Menues (Bugs-DB 2406), nicht in eingebetteten Ansichten und nie waehrend
  // eines Anrufs (auch klingelnd oder mit der Leiste "Hierher uebernehmen") - wie die Apps; dann alle 2 s erneut,
  // hoechstens 2 min, sonst beim naechsten Laden
  function blocked() {
    var C = window.HKCalls;
    return !!(document.querySelector('.hk-ask, .hk-modal, .cl-win, .cl-run') || document.body.classList.contains('embed')
      || (HK.menuOpen && HK.menuOpen())
      || (C && ((C.busy && C.busy()) || (C.ringing && C.ringing().length) || (C.held && C.held().length))));   // 2.6: Anklopf-/stille Leiste
  }
  // 2406: weggeklickt/Escape = "spaeter" fuer diesen Tab (sessionStorage) - sonst kaeme die Frage nach jedem Laden wieder
  var LATER = 'hk-fs-later';
  function laterSet() { try { sessionStorage.setItem(LATER, '1'); } catch (e) { /* ohne Speicher: naechstes Laden fragt */ } }
  function laterGet() { try { return sessionStorage.getItem(LATER) === '1'; } catch (e) { return false; } }
  // 2406: war die Oberflaeche belegt (Dialog, Menue), erst nach zwei freien Pruefungen fragen - nicht sofort beim
  // Schliessen, wenn der Fokus gerade zum Ausloeser zurueckkehrt oder gleich der naechste Dialog folgt
  var busy = false;
  function later(n) {
    if (asked || !F.st || !F.st.ask || laterGet() || document.body.classList.contains('embed')) return;
    if (blocked()) busy = true;
    else if (!busy) { ask(); return; }
    else busy = false;
    if (n < 60) setTimeout(function () { later(n + 1); }, 2000);
  }
  function ask() {
    if (asked) return;
    asked = true;
    HK.ask({ title: T('Möchtest du eine kurze Einführung?'),
      text: T('Saga legt dir eine Seite „Erste Schritte“ mit ein paar Häkchen an: Profilbild, Chats, App, erste Seite und Aufgabe. Was du erledigt hast, hakt Saga selbst ab – und die Seite kannst du jederzeit löschen.'),
      ok: T('Ja, gern'), cancel: T('Nein, danke'), dismiss: null }).then(function (yes) {
      if (yes === null) { laterSet(); return null; }   // weggeklickt/Escape: nichts speichern, in einem neuen Tab wieder
      return answer(!!yes).then(function (r) { if (yes && r.page) open(r.page); });
    }).catch(function (e) { HK.toast(e.message); });
  }
  F.check = function () {
    return api('GET', '/api/first-steps').then(function (d) {
      F.st = d;
      document.dispatchEvent(new CustomEvent('hk-first-steps', { detail: d }));
      if (d.ask) setTimeout(function () { later(0); }, 1500);   // erst den Anrufstatus abwarten (Klingeln, Leiste)
      return d;
    }).catch(function () { return null; });
  };
  // Einstellungen > Hilfe: "Erste Schritte öffnen" (legt die Seite neu an, wenn sie fehlt)
  // 3681 (Scheibe 3): Gruppe "Erste Schritte" mit einer Zeile (Stand bzw. Satz, rechts der Knopf) - Bausteine HK.sp
  F.section = function (sec) {
    var box = el('div', 'hk-fs sp-group'); box.hidden = true; sec.appendChild(box);
    (F.st ? Promise.resolve(F.st) : api('GET', '/api/first-steps')).then(function (d) {
      F.st = d;
      if (!d || !d.enabled) return;
      box.hidden = false;
      box.appendChild(el('h4', null, T('Erste Schritte')));
      var n = (d.items || []).filter(function (x) { return x.done; }).length, all = (d.items || []).length;
      var b = el('button', 'btn hk-fs-open', d.page ? T('Erste Schritte öffnen') : T('Erste Schritte anlegen')); b.type = 'button';
      var card = el('div', 'sp-card'); box.appendChild(card);
      card.appendChild(HK.sp.row(d.page ? T('Deine Seite „Erste Schritte“: {n} von {all} erledigt.', { n: n, all: all })
        : T('Eine Seite mit ein paar Häkchen für den Anfang – Saga hakt Erledigtes selbst ab.'), null, b));
      b.addEventListener('click', function () {
        b.disabled = true;
        answer(true).then(function (r) { var go = function () { if (r.page) open(r.page); }; if (window.HKSettings && HKSettings.closeThen) HKSettings.closeThen(go); else go(); })
          .catch(function (e) { b.disabled = false; HK.toast(e.message); });
      });
    }).catch(function () { box.remove(); });
  };
  function start() { setTimeout(F.check, 600); }      // nach dem Aufbau der Seite (Fokus, andere Dialoge)
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
