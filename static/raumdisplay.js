// Saga 2.6 (Bugs-DB 2958): Einstellungen > Verbindungen > Raumdisplays - die Displays des Kontos (Tablets in der Wohnung),
// ihr Status, Name/Raum, Sperren/Entkoppeln, Freigaben (Listen = Datenbanken als Aufgabenquelle, Checklisten-Seiten (3044),
// Kalender nur lesen),
// Assistent (Name, Tonfall, Aktivierungswort, Sprache) und der Schalter "Spracherkennung ueber Saga".
// APIs: GET /api/settings/raum, PATCH/DELETE /api/settings/raum/{id}, POST .../{id}/sperren|entsperren,
// GET/PUT .../{id}/freigaben|assistent|sprache|hoeren (saga/raum*.py), GET /api/settings/raum/ki und PUT/DELETE
// /api/settings/raum/ki/schluessel (2963: Verbrauch, eigener Schluessel - nur schreibbar, saga/raum_konto.py). Koppeln: der vorhandene Weg /raum/koppeln
// (saga/raum_koppeln.py, static/raum_koppeln.js) - das Display zeigt den QR-Code, hier steht nur der Link.
// static/settings.js ruft HKRaum.section(body, drop) auf; drop(k) nimmt den Eintrag aus der Navigation, wenn es hier nichts
// zu tun gibt (Raumdisplays fuers Konto aus und keins gekoppelt). Alle Texte per textContent.
(function () {
  'use strict';
  var HK = window.HK; if (!HK || !document.getElementById('hk-user')) return;
  var el = HK.el, api = HK.api, T = window.T;
  var seq = 0;
  var LANG_NAME = { de: 'Deutsch', th: 'ภาษาไทย', en: 'English', es: 'Español', ru: 'Русский' };

  function status(box, txt, cls) { box.textContent = txt || ''; box.className = 'hk-status' + (cls ? ' ' + cls : ''); }
  function errText(e) { return (e && e.message) || T('Fehler'); }
  function field(label, input) {
    var l = el('label', 'hk-field'); input.id = input.id || 'hk-rd-f' + (++seq); l.htmlFor = input.id;
    l.appendChild(el('span', null, label)); l.appendChild(input); return l;
  }
  function text(id, val, max, ph) {
    var i = el('input', 'hk-in'); i.type = 'text'; i.id = id; i.value = val || ''; i.maxLength = max; i.autocomplete = 'off';
    if (ph) i.placeholder = ph; return i;
  }
  function when(sec) {                                // letzte Meldung: "vor 3 Minuten" (Sekunden seit 1970)
    if (!sec) return T('noch nie');
    return HK.relTime ? HK.relTime(sec - Date.now() / 1000) : new Date(sec * 1000).toLocaleString();
  }
  // aufklappbarer Block (details/summary: mit Tastatur und Screenreader bedienbar); onOpen laedt beim ersten Aufklappen
  function block(title, open, onOpen) {
    var d = el('details', 'hk-rd-blk'), s = el('summary', null, title), body = el('div', 'hk-rd-blk-body');
    d.appendChild(s); d.appendChild(body);
    var loaded = false;
    function go() { if (d.open && !loaded) { loaded = true; onOpen(body); } }
    d.addEventListener('toggle', go);
    if (open) { d.open = true; setTimeout(go, 0); }
    return { el: d, body: body };
  }
  function actions() { return el('div', 'hk-actions hk-rd-act'); }
  function saveBtn(label) { var b = el('button', 'btn btn-primary', label || T('Speichern')); b.type = 'button'; return b; }

  // --- Freigaben: Listen (Aufgabenquellen) und Kalender (nur lesen) --------------------------------------------------
  function freigaben(box, did) {
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    var d = null;
    function opt(id, name, sub, on, color) {
      var l = el('label', 'hk-rd-opt'), c = el('input'); c.type = 'checkbox'; c.checked = on; c.value = id;
      l.appendChild(c);
      if (color) { var dot = el('span', 'hk-rd-dot'); dot.style.background = color; dot.setAttribute('aria-hidden', 'true'); l.appendChild(dot); }
      var t = el('span', 'hk-rd-opt-t'); t.appendChild(el('span', null, name));
      if (sub) t.appendChild(el('small', null, sub));
      l.appendChild(t); return l;
    }
    function render() {
      box.textContent = '';
      var ls = d.auswahl.listen, ss = d.auswahl.seiten || [], ks = d.auswahl.kalender;
      box.appendChild(el('h5', null, T('Listen')));
      box.appendChild(el('p', 'hk-hint', T('Das Display zeigt die offenen Einträge und kann neue anlegen und abhaken. Zur Auswahl stehen deine Datenbanken, die als Aufgabenquelle eingerichtet sind (in der Datenbank: „Als Aufgabenquelle verwenden …“), auch geteilte.')));
      var lw = el('div', 'hk-rd-opts'); lw.setAttribute('role', 'group'); lw.setAttribute('aria-label', T('Listen'));
      box.appendChild(lw);
      if (!ls.length) lw.appendChild(el('p', 'hk-hint', T('Noch keine Datenbank als Aufgabenquelle eingerichtet.')));
      ls.forEach(function (x) {
        var sub = [];
        if (!x.eigene) sub.push(T('geteilt'));
        if (!x.bearbeiten) sub.push(T('nur lesen – Abhaken und Anlegen geht hier nicht'));
        lw.appendChild(opt(x.id, x.titel, sub.join(' · '), d.listen.indexOf(x.id) >= 0));
      });
      // 3044: Seiten mit Checklisten (nur die Seite selbst, ohne Unterseiten)
      box.appendChild(el('h5', null, T('Checklisten-Seiten')));
      box.appendChild(el('p', 'hk-hint', T('Das Display zeigt die offenen Punkte nach Überschriften, hakt sie ab und legt neue unter „Sonstiges“ an. Zur Auswahl stehen Seiten mit Checklisten, die du bearbeiten darfst – nur die Seite selbst, keine Unterseiten.')));
      var sw = el('div', 'hk-rd-opts'); sw.setAttribute('role', 'group'); sw.setAttribute('aria-label', T('Checklisten-Seiten'));
      box.appendChild(sw);
      if (!ss.length) sw.appendChild(el('p', 'hk-hint', T('Keine Seite mit Checkliste gefunden.')));
      var regel = d.aufraeumen_regel || { uhr: 5, frist_h: 8 };
      ss.forEach(function (x) {
        var sub = [];
        if (!x.eigene) sub.push(T('geteilt'));
        if (!x.bearbeiten) sub.push(T('gesperrt – Abhaken und Anlegen geht hier nicht'));
        var an = (d.seiten || []).indexOf(x.id) >= 0, o = opt(x.id, x.titel, sub.join(' · '), an);
        sw.appendChild(o);
        if (!x.aufraeumen) return;                      // 3060: nur eigene Seiten (Schalter je Seite, Standard aus)
        var row = el('label', 'hk-avset-row hk-rd-auf'), cb = el('input', 'hk-switch hk-rd-auf-sw');
        cb.type = 'checkbox'; cb.setAttribute('role', 'switch'); cb.id = 'hk-rd-auf-' + did + '-' + x.id; row.htmlFor = cb.id;
        cb.dataset.seite = x.id; cb.checked = an && (d.aufraeumen || []).indexOf(x.id) >= 0; cb.disabled = !an;
        var tx = el('span', 'hk-rd-opt-t');
        tx.appendChild(el('span', null, T('Abgehakte Punkte morgens aufräumen')));
        tx.appendChild(el('small', null, T('Abgehakte Punkte werden morgens um {uhr} Uhr nach „{ablage}“ verschoben (eine Unterseite), wenn sie seit mindestens {h} Stunden abgehakt sind. Offene Punkte und Überschriften bleiben stehen.',
          { uhr: regel.uhr, h: regel.frist_h, ablage: T('Aus {titel} entfernt', { titel: x.titel }) })));
        row.appendChild(tx); row.appendChild(cb); sw.appendChild(row);
        o.querySelector('input').addEventListener('change', function () { cb.disabled = !this.checked; if (!this.checked) cb.checked = false; });
      });
      box.appendChild(el('h5', null, T('Kalender')));
      box.appendChild(el('p', 'hk-hint', T('Das Display zeigt die Termine der nächsten Tage – es kann nichts ändern. Alle, die vor dem Display stehen, sehen sie.')));
      var kw = el('div', 'hk-rd-opts'); kw.setAttribute('role', 'group'); kw.setAttribute('aria-label', T('Kalender'));
      box.appendChild(kw);
      if (!ks.length) kw.appendChild(el('p', 'hk-hint', T('Kein Kalender verbunden (Einstellungen › Kalender).')));
      ks.forEach(function (x) { kw.appendChild(opt(x.id, x.name || T('Unbenannt'), x.zugang, d.kalender.indexOf(x.id) >= 0, x.farbe)); });
      var gone = d.nicht_verfuegbar.listen.length + (d.nicht_verfuegbar.seiten || []).length + d.nicht_verfuegbar.kalender.length;
      if (gone) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('{n} gespeicherte {n:Freigabe|Freigaben} gerade nicht verfügbar (Zugriff entzogen oder Kalender entfernt). Das Display sieht sie nicht; beim Speichern werden sie entfernt.', { n: gone })));
      var act = actions(), sv = saveBtn(); act.appendChild(sv); box.appendChild(act); box.appendChild(msg);
      sv.addEventListener('click', function () {
        function ids(w, num) { return Array.prototype.map.call(w.querySelectorAll('.hk-rd-opt > input:checked'), function (c) { return num ? +c.value : c.value; }); }
        var auf = Array.prototype.map.call(sw.querySelectorAll('input.hk-rd-auf-sw:checked'), function (c) { return +c.dataset.seite; });
        sv.disabled = true; status(msg, '');
        api('PUT', '/api/settings/raum/' + did + '/freigaben', { listen: ids(lw, true), seiten: ids(sw, true), kalender: ids(kw, false), aufraeumen: auf }).then(function (x) {
          d = x; render(); status(msg, T('✓ Gespeichert'), 'ok');
        }, function (e) { sv.disabled = false; status(msg, errText(e), 'err'); });
      });
    }
    box.textContent = T('Lädt …');
    api('GET', '/api/settings/raum/' + did + '/freigaben').then(function (x) { d = x; render(); },
      function (e) { box.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // --- 3054: Helligkeit automatisch (Schalter, Min/Max in Prozent, Nachtzeit) -> Funktion liefert den Wert fuers PUT ---
  function helligkeit(box, pre, he) {
    var l = el('label', 'hk-avset-row'), sw = el('input', 'hk-switch'); sw.type = 'checkbox'; sw.setAttribute('role', 'switch');
    sw.id = pre + 'hell'; sw.checked = !!he.an; l.htmlFor = sw.id;
    l.appendChild(el('span', null, T('Helligkeit automatisch anpassen'))); l.appendChild(sw); box.appendChild(l);
    box.appendChild(el('p', 'hk-hint', T('Das Display richtet sich nach dem Umgebungslicht, ohne Lichtsensor nach der Uhrzeit. Nachts ist es fast dunkel; bei Aktivierung oder Berührung wird es kurz heller.')));
    var w = el('div', 'hk-rd-hell'); w.hidden = !he.an; box.appendChild(w);
    function zahl(id, v) { var i = el('input', 'hk-in'); i.type = 'number'; i.min = '1'; i.max = '100'; i.step = '1'; i.id = pre + id; i.value = v; return i; }
    function zeit(id, v) { var i = el('input', 'hk-in'); i.type = 'time'; i.id = pre + id; i.value = v; return i; }
    var mi = zahl('hell-min', he.min), ma = zahl('hell-max', he.max), von = zeit('hell-von', he.nacht_von), bis = zeit('hell-bis', he.nacht_bis);
    w.appendChild(field(T('Mindesthelligkeit (%)'), mi)); w.appendChild(field(T('Höchsthelligkeit (%)'), ma));
    w.appendChild(field(T('Nachtzeit von'), von)); w.appendChild(field(T('Nachtzeit bis'), bis));
    sw.addEventListener('change', function () { w.hidden = !sw.checked; });
    return function () {
      function n(i, alt) { var v = parseInt(i.value, 10); return isNaN(v) ? alt : v; }     // ausserhalb 1-100: Server meldet den Fehler
      return { an: sw.checked, min: n(mi, he.min), max: n(ma, he.max),
        nacht_von: von.value || he.nacht_von, nacht_bis: bis.value || he.nacht_bis };
    };
  }

  // --- Assistent: Name, Tonfall, Aktivierungswort, Sprache ------------------------------------------------------------
  function assistent(box, did) {
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    box.textContent = T('Lädt …');
    Promise.all([api('GET', '/api/settings/raum/' + did + '/assistent'), api('GET', '/api/settings/raum/' + did + '/sprache'),
      api('GET', '/api/settings/raum/' + did + '/theme'), api('GET', '/api/settings/raum/' + did + '/folgemodus'), api('GET', '/api/settings/raum/' + did + '/erledigt'),
      api('GET', '/api/settings/raum/' + did + '/ruhig'), api('GET', '/api/settings/raum/' + did + '/helligkeit')]).then(function (r) {
      var a = r[0], s = r[1], th = r[2], fm = r[3], er = r[4], ru = r[5], he = r[6];
      box.textContent = '';
      box.appendChild(el('p', 'hk-hint', T('Name und Tonfall bestimmen, wie der Assistent antwortet; das Aktivierungswort erkennt das Display selbst.')));
      var pre = 'hk-rd-' + did + '-';
      var name = text(pre + 'an', a.name === a.standard_name ? '' : a.name, a.grenzen.name, a.standard_name);
      var ton = el('textarea', 'hk-in'); ton.id = pre + 'ton'; ton.rows = 2; ton.maxLength = a.grenzen.tonfall; ton.value = a.tonfall || '';
      ton.placeholder = T('z. B. freundlich und kurz');
      var wake = text(pre + 'wake', s.wake_word, s.grenzen.wake_word, s.wake_word_standard);
      var sel = el('select', 'hk-in'); sel.id = pre + 'sp';
      function o(v, tx) { var op = el('option', null, tx); op.value = v; sel.appendChild(op); }
      o('', T('Automatisch (Sprache deines Kontos)'));
      s.sprachen.forEach(function (c) { if (c === 'de' || c === 'th' || c === s.sprache) o(c, LANG_NAME[c] || c); });
      sel.value = s.sprache || '';
      var tsel = el('select', 'hk-in'); tsel.id = pre + 'theme';
      var TN = { hell: T('Hell'), dunkel: T('Dunkel'), saga: 'Saga', sayuri: 'Sayuri', pergament: T('Pergament') };
      th.themes.forEach(function (c) { var op = el('option', null, TN[c] || c); op.value = c; tsel.appendChild(op); });
      tsel.value = th.theme;
      name.addEventListener('input', function () { wake.placeholder = 'Hey ' + (name.value.trim() || a.standard_name); });
      box.appendChild(field(T('Name'), name));
      box.appendChild(field(T('Tonfall'), ton));
      box.appendChild(field(T('Aktivierungswort'), wake));
      box.appendChild(el('p', 'hk-hint', T('Das Display erkennt nur Aktivierungswörter, für die es ein trainiertes Modell hat (vorgesehen sind „Hey Saga“ und „Hey Marin“). Jedes andere Wort wird gespeichert, aber nicht erkannt.')));
      box.appendChild(field(T('Sprache'), sel));
      box.appendChild(field(T('Erscheinungsbild'), tsel));
      var rl = el('label', 'hk-avset-row'), rsw = el('input', 'hk-switch'); rsw.type = 'checkbox'; rsw.setAttribute('role', 'switch');   // 3039
      rsw.id = pre + 'ruhig'; rsw.checked = !!ru.ruhig; rl.htmlFor = rsw.id;
      rl.appendChild(el('span', null, T('Bewegung reduzieren'))); rl.appendChild(rsw); box.appendChild(rl);
      box.appendChild(el('p', 'hk-hint', T('Schaltet die Animationen des Erscheinungsbilds ab (Schimmer, Leuchten, Blütenblätter). Spart Strom und Rechenleistung auf schwachen Displays.')));
      var hell = helligkeit(box, pre, he);                                   // 3054
      var esel = el('select', 'hk-in'); esel.id = pre + 'erledigt';       // 3044: wie lange abgehakte Punkte sichtbar bleiben
      var EO = [[0, T('Sofort ausblenden')], [15, T('15 Minuten')], [30, T('30 Minuten')], [60, T('1 Stunde')], [120, T('2 Stunden')],
        [240, T('4 Stunden')], [720, T('12 Stunden')], [1440, T('24 Stunden')]];
      if (!EO.some(function (x) { return x[0] === er.erledigt_min; })) EO.push([er.erledigt_min, er.erledigt_min + ' min']);
      EO.forEach(function (x) { var op = el('option', null, x[1]); op.value = x[0]; esel.appendChild(op); });
      esel.value = er.erledigt_min;
      box.appendChild(field(T('Erledigte Punkte zeigen für'), esel));
      box.appendChild(el('p', 'hk-hint', T('Abgehakte Punkte von Checklisten-Seiten bleiben so lange durchgestrichen sichtbar und verblassen dann. Die Seite selbst ändert sich dadurch nicht – nur „Abgehakte Punkte morgens aufräumen“ unter Freigaben verschiebt sie.')));
      var fl = el('label', 'hk-avset-row'), fsw = el('input', 'hk-switch'); fsw.type = 'checkbox'; fsw.setAttribute('role', 'switch');
      fsw.id = pre + 'folge'; fsw.checked = !!fm.folgemodus; fl.htmlFor = fsw.id;
      fl.appendChild(el('span', null, T('Nach einer Antwort weiter zuhören'))); fl.appendChild(fsw); box.appendChild(fl);
      box.appendChild(el('p', 'hk-hint', T('Nach jeder Antwort der KI hört das Display etwa 5 Sekunden ohne Aktivierungswort weiter zu. Ein Ring zeigt die Zeit an. Nach Listen, Uhrzeit, Timern und Fehlern nicht.')));
      var act = actions(), sv = saveBtn(); act.appendChild(sv); box.appendChild(act); box.appendChild(msg);
      sv.addEventListener('click', function () {
        sv.disabled = true; status(msg, '');
        Promise.all([
          api('PUT', '/api/settings/raum/' + did + '/assistent', { name: name.value, tonfall: ton.value }),
          api('PUT', '/api/settings/raum/' + did + '/sprache', { sprache: sel.value, wake_word: wake.value }),
          api('PUT', '/api/settings/raum/' + did + '/theme', { theme: tsel.value }),
          api('PUT', '/api/settings/raum/' + did + '/erledigt', { erledigt_min: +esel.value }),
          api('PUT', '/api/settings/raum/' + did + '/folgemodus', { folgemodus: fsw.checked }),
          api('PUT', '/api/settings/raum/' + did + '/ruhig', { ruhig: rsw.checked }),
          api('PUT', '/api/settings/raum/' + did + '/helligkeit', hell())
        ]).then(function () { sv.disabled = false; status(msg, T('✓ Gespeichert'), 'ok'); },
          function (e) { sv.disabled = false; status(msg, errText(e), 'err'); });
      });
    }, function (e) { box.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // --- Spracherkennung ueber Saga (Rueckfall, Standard aus) ------------------------------------------------------------
  function hoeren(box, did) {
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    var d = null;
    function put(an) {
      var b = { an: an };
      if (an && d.ziel) b.ziel = d.ziel;
      return api('PUT', '/api/settings/raum/' + did + '/hoeren', b).then(function (x) { d = x; render(); status(msg, T('✓ Gespeichert'), 'ok'); },
        function (e) {
          if (e.status === 409 && e.data && e.data.hinweis) { d = e.data; render(); status(msg, e.message, 'err'); return; }
          render(); status(msg, errText(e), 'err');
        });
    }
    function bestaetigen(an) {
      return HK.ask({ title: T('Spracherkennung über Saga einschalten?'), text: d.hinweis, ok: T('Einschalten') }).then(function (yes) {
        if (yes) return put(an);
        render();
      });
    }
    function render() {
      box.textContent = '';
      box.appendChild(el('p', 'hk-hint', T('Ab Werk aus: Das Display erkennt Sprache allein, nichts verlässt das Tablet. Ist das Tablet dafür zu langsam, kann es kurze Aufnahmen an Saga schicken.')));
      var l = el('label', 'hk-avset-row'), sw = el('input', 'hk-switch'); sw.type = 'checkbox'; sw.setAttribute('role', 'switch');
      sw.id = 'hk-rd-' + did + '-hoeren'; sw.checked = !!d.an; l.htmlFor = sw.id;
      l.appendChild(el('span', null, T('Spracherkennung über Saga'))); l.appendChild(sw); box.appendChild(l);
      sw.addEventListener('change', function () {
        sw.disabled = true; status(msg, '');
        if (sw.checked) bestaetigen(true); else put(false);
      });
      if (d.an) box.appendChild(el('p', 'hk-hint', d.hinweis));
      if (d.an && d.ziel_neu) {
        var w = el('div', 'hk-rd-note hk-rd-warn'); w.appendChild(el('p', null, T('Der Diktat-Dienst hat sich geändert. Bitte den Hinweis lesen und erneut bestätigen – bis dahin geht keine Aufnahme an Saga.')));
        var rb = el('button', 'btn', T('Erneut bestätigen')); rb.type = 'button'; w.appendChild(rb); box.appendChild(w);
        rb.addEventListener('click', function () { rb.disabled = true; bestaetigen(true); });
      }
      if (d.grund_hinweis) {
        var g = el('div', 'hk-rd-note hk-rd-warn'); g.appendChild(el('p', null, d.grund_hinweis));
        g.appendChild(el('p', 'hk-hint', T('Der Schalter wird trotzdem gespeichert und wirkt, sobald das nicht mehr im Weg steht.')));
        if (d.grund_einstellung === 'ai_dictation') {
          var gb = el('button', 'btn', T('Einstellungen › Saga öffnen')); gb.type = 'button'; g.appendChild(gb);
          gb.addEventListener('click', function () {      // baut die Einstellungen neu auf (dieser Bereich geht zu), dann zum Schalter
            if (!window.HKSettings) return;
            window.HKSettings.open('saga');
            var n = 0, tm = setInterval(function () {
              var t = document.getElementById('hk-saga-dict');
              if (t || ++n > 30) { clearInterval(tm); if (t) { t.scrollIntoView({ block: 'center' }); try { t.focus(); } catch (e) { /* egal */ } } }
            }, 100);
          });
        }
        box.appendChild(g);
      } else if (!d.verfuegbar && !d.ziel) {
        box.appendChild(el('p', 'hk-hint', T('Auf diesem Server ist keine Spracherkennung eingerichtet – der Schalter wirkt erst, wenn der Admin sie einrichtet.')));
      }
      box.appendChild(msg);
    }
    box.textContent = T('Lädt …');
    api('GET', '/api/settings/raum/' + did + '/hoeren').then(function (x) { d = x; render(); },
      function (e) { box.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // --- Sprachassistent fuers Konto (2963): Verbrauch diesen Monat und eigener Anthropic-Schluessel (nur schreibbar) ----
  function num(n) { return Number(n || 0).toLocaleString(); }
  function konto(card) {
    var box = el('div', 'hk-rd-blk-body'), msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    card.appendChild(el('h4', null, T('Sprachassistent'))); card.appendChild(box); card.appendChild(msg);
    function render(d) {
      box.textContent = '';
      var v = d.verbrauch, k = d.schluessel;
      box.appendChild(el('h5', null, T('Verbrauch diesen Monat')));
      var meta = el('dl', 'hk-rd-meta');
      function row(key, val) { var w = el('div'); w.appendChild(el('dt', null, key)); w.appendChild(el('dd', null, val)); meta.appendChild(w); }
      row(T('Über Saga'), T('{n} {n:Anfrage|Anfragen}', { n: v.saga.anfragen }) + ' · ' + T('{t} Tokens', { t: num(v.saga.tokens_ein + v.saga.tokens_aus) }));
      if (v.grenze_tag) row(T('Heute'), T('{n} von {max} Anfragen', { n: v.heute, max: v.grenze_tag }));
      if (k.gesetzt || v.eigen.anfragen) row(T('Mit eigenem Schlüssel'), T('{n} {n:Anfrage|Anfragen}', { n: v.eigen.anfragen }) + ' · ' + T('{t} Tokens', { t: num(v.eigen.tokens_ein + v.eigen.tokens_aus) }));
      box.appendChild(meta);
      if (v.monat_voll && !k.gesetzt) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Die Monatsgrenze des Servers ist erreicht. Bis zum Monatsende gehen nur noch einfache Listen-Sätze, Uhrzeit und Timer – oder du hinterlegst einen eigenen Schlüssel.')));
      box.appendChild(el('h5', null, T('Eigener Anthropic-Schlüssel')));
      box.appendChild(el('p', 'hk-hint', T('Optional. Mit eigenem Schlüssel bezahlt dein Anthropic-Konto die Anfragen deiner Displays, und Sagas Kontingent gilt für dich nicht mehr. Saga speichert ihn verschlüsselt und zeigt ihn nie wieder an.')));
      box.appendChild(el('p', null, k.gesetzt ? T('Hinterlegt am {datum}', { datum: k.am ? new Date(k.am * 1000).toLocaleDateString() : '–' }) : T('Kein eigener Schlüssel hinterlegt – es gilt Sagas Kontingent.')));
      var warn = { anmeldung: T('Anthropic hat den Schlüssel zuletzt abgelehnt. Bitte prüfe ihn oder trage einen neuen ein – bis dahin antwortet der Sprachassistent nicht (Sagas Schlüssel springt nicht ein).'),
                   schluessel: T('Der Schlüssel gehört zu keinem Workspace. Lege in der Anthropic-Konsole einen Schlüssel in einem Workspace an und trage ihn hier ein.'),
                   abrechnung: T('Anthropic meldet für diesen Schlüssel kein Guthaben oder eine erreichte Ausgabengrenze. Bitte prüfe Abrechnung und Grenzen in der Anthropic-Konsole – bis dahin antwortet der Sprachassistent nicht.'),
                   unlesbar: T('Der gespeicherte Schlüssel lässt sich nicht mehr entschlüsseln (Server-Schlüssel geändert). Bitte trage ihn neu ein.') }[k.fehler];
      if (warn) { var w = el('div', 'hk-rd-note hk-rd-warn'); w.appendChild(el('p', null, warn)); box.appendChild(w); }
      var inp = el('input', 'hk-in'); inp.type = 'password'; inp.id = 'hk-rd-ki-key'; inp.autocomplete = 'new-password'; inp.maxLength = 300;
      inp.spellcheck = false; inp.placeholder = k.gesetzt ? T('Neuen Schlüssel eintragen') : 'sk-ant-…';
      if (d.darf) box.appendChild(field(T('API-Schlüssel'), inp));
      var act = actions(), sv = saveBtn(), del = el('button', 'btn btn-danger', T('Schlüssel löschen')); del.type = 'button';
      if (d.darf) act.appendChild(sv);
      if (k.gesetzt) act.appendChild(del);
      if (act.firstChild) box.appendChild(act);
      sv.addEventListener('click', function () {
        if (!inp.value.trim()) { status(msg, T('Bitte einen Schlüssel eintragen.'), 'err'); inp.focus(); return; }
        sv.disabled = true; status(msg, '');
        api('PUT', '/api/settings/raum/ki/schluessel', { api_key: inp.value }).then(function (x) {
          inp.value = ''; render(x); status(msg, T('✓ Gespeichert'), 'ok');
        }, function (e) { sv.disabled = false; status(msg, errText(e), 'err'); });
      });
      del.addEventListener('click', function () {
        HK.ask({ title: T('Eigenen Schlüssel löschen?'), danger: true, ok: T('Löschen'),
                 text: T('Danach gilt wieder Sagas Kontingent für deine Displays.') }).then(function (yes) {
          if (!yes) return;
          del.disabled = true; status(msg, '');
          api('DELETE', '/api/settings/raum/ki/schluessel').then(function (x) { render(x); status(msg, T('✓ Gelöscht'), 'ok'); },
            function (e) { del.disabled = false; status(msg, errText(e), 'err'); });
        });
      });
    }
    box.textContent = T('Lädt …');
    api('GET', '/api/settings/raum/ki').then(render, function (e) {
      if (e.status === 404 || e.status === 405) { card.hidden = true; return; }
      box.textContent = T('Nicht geladen: {err}', { err: errText(e) });
    });
  }

  // --- ein Display -----------------------------------------------------------------------------------------------------
  function card(dev, reload, first) {
    var c = el('article', 'hk-rd-card'); c.setAttribute('aria-label', dev.name);
    var head = el('div', 'hk-rd-head'), tt = el('div', 'hk-rd-title'), h = el('h4', null, dev.name), pill = el('span', 'hk-rd-pill');
    tt.appendChild(h); head.appendChild(tt); head.appendChild(pill); c.appendChild(head);
    var meta = el('dl', 'hk-rd-meta');
    function row(k) { var w = el('div'); w.appendChild(el('dt', null, k)); var dd = el('dd'); w.appendChild(dd); meta.appendChild(w); return dd; }
    var ddRoom = row(T('Raum')), ddSeen = row(T('Zuletzt gesehen')), ddVer = row(T('App-Version'));
    c.appendChild(meta);
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    var act = actions(), lock = el('button', 'btn'), un = el('button', 'btn btn-danger', T('Entkoppeln'));
    lock.type = 'button'; un.type = 'button'; act.appendChild(lock); act.appendChild(un); c.appendChild(act); c.appendChild(msg);
    function paint() {
      h.textContent = dev.name; c.setAttribute('aria-label', dev.name);
      ddRoom.textContent = dev.raum || '–'; ddSeen.textContent = when(dev.last_seen); ddVer.textContent = dev.app_version || '–';
      pill.textContent = dev.gesperrt ? T('Gesperrt') : T('Aktiv'); pill.className = 'hk-rd-pill ' + (dev.gesperrt ? 'off' : 'on');
      lock.textContent = dev.gesperrt ? T('Entsperren') : T('Sperren');
      pill.title = dev.gesperrt && dev.sperrgrund === 'abgemeldet' ? T('Gesperrt, weil alle Anmeldungen deines Kontos widerrufen wurden.') : '';
    }
    paint();
    lock.addEventListener('click', function () {
      lock.disabled = true; status(msg, '');
      api('POST', '/api/settings/raum/' + dev.id + (dev.gesperrt ? '/entsperren' : '/sperren')).then(function () { reload(); },
        function (e) { lock.disabled = false; status(msg, errText(e), 'err'); });
    });
    un.addEventListener('click', function () {
      HK.ask({ title: T('Raumdisplay entkoppeln?'), danger: true, ok: T('Entkoppeln'),
               text: T('„{name}“ verliert sofort jeden Zugriff und muss neu gekoppelt werden, um es wieder zu benutzen.', { name: dev.name }) }).then(function (yes) {
        if (!yes) return;
        un.disabled = true;
        api('DELETE', '/api/settings/raum/' + dev.id).then(function () { reload(); },
          function (e) { un.disabled = false; status(msg, errText(e), 'err'); });
      });
    });
    // Name und Raum
    var nm = block(T('Name und Raum'), false, function (b) {
      function eigen(d) { return d.raum && d.name.trim().toLowerCase() === d.raum.trim().toLowerCase() ? '' : d.name; }   // 3056: Name = Raum zeigt sich als leer
      var nmI = text('hk-rd-' + dev.id + '-name', eigen(dev), 60, dev.raum || ''), rmI = text('hk-rd-' + dev.id + '-raum', dev.raum, 60, T('z. B. Küche'));
      var m2 = el('div', 'hk-status'); m2.setAttribute('role', 'status');
      b.appendChild(field(T('Raum'), rmI)); b.appendChild(field(T('Eigener Name (optional)'), nmI));
      b.appendChild(el('p', 'hk-hint', T('Nur nötig bei mehreren Displays im selben Raum.')));
      rmI.addEventListener('input', function () { nmI.placeholder = rmI.value.trim(); });
      var a2 = actions(), sv = saveBtn(); a2.appendChild(sv); b.appendChild(a2); b.appendChild(m2);
      sv.addEventListener('click', function () {
        if (!rmI.value.trim() && !nmI.value.trim()) { status(m2, T('Bitte einen Raum angeben.'), 'err'); rmI.focus(); return; }
        sv.disabled = true; status(m2, '');
        api('PATCH', '/api/settings/raum/' + dev.id, { name: nmI.value, raum: rmI.value }).then(function (x) {
          dev = x; paint(); nmI.value = eigen(x); rmI.value = x.raum; nmI.placeholder = x.raum || ''; sv.disabled = false; status(m2, T('✓ Gespeichert'), 'ok');
        }, function (e) { sv.disabled = false; status(m2, errText(e), 'err'); });
      });
    });
    var fr = block(T('Freigaben'), first, function (b) { freigaben(b, dev.id); });
    var as = block(T('Assistent'), false, function (b) { assistent(b, dev.id); });
    var ho = block(T('Spracherkennung'), false, function (b) { hoeren(b, dev.id); });
    [fr, as, ho, nm].forEach(function (x) { c.appendChild(x.el); });
    return c;
  }

  function section(body, drop) {
    var sec = el('section', 'hk-set hk-set-raumdisplay'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Raumdisplays')));
    sec.appendChild(el('p', 'hk-hint', T('Raumdisplays sind Tablets in der Wohnung, z. B. in der Küche: Sie zeigen Listen und Termine und hören auf ein Aktivierungswort. Hier legst du fest, was jedes Display sehen und tun darf.')));
    var note = el('p', 'hk-rd-note', T('Notizen, Datenbanken, Chats und Gedächtnis sind für Displays grundsätzlich nicht freigebbar. Ausnahmen sind nur Listen: Datenbanken, die als Aufgabenquelle eingerichtet sind, und einzelne Seiten mit Checklisten (ohne ihre Unterseiten). Gedächtnis und Ich-Kern bleiben immer gesperrt.'));
    sec.appendChild(note);
    var box = el('div', 'hk-rd'); sec.appendChild(box);
    var gen = 0;
    function load() {
      var my = ++gen;
      return api('GET', '/api/settings/raum').then(function (d) {
        if (my !== gen) return;
        if (!d.displays.length && !d.darf_koppeln) { sec.hidden = true; sec.classList.add('hk-set-off'); if (drop) drop('raumdisplay'); return; }
        box.textContent = '';
        if (!d.darf_koppeln) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Raumdisplays sind für dein Konto gerade nicht freigegeben (Admin). Die gekoppelten Displays arbeiten erst wieder, wenn er sie freigibt.')));
        d.displays.forEach(function (x, i) { box.appendChild(card(x, load, i === 0)); });
        var kc = el('section', 'hk-rd-ki'); kc.setAttribute('aria-label', T('Sprachassistent')); box.appendChild(kc); konto(kc);
        if (!d.displays.length) box.appendChild(el('p', 'hk-hint', T('Noch kein Raumdisplay gekoppelt.')));
        if (d.darf_koppeln) {
          var act = actions(), a = el('a', 'btn btn-primary', T('Display koppeln')); a.href = '/raum/koppeln';
          act.appendChild(a); box.appendChild(act);
          box.appendChild(el('p', 'hk-hint', T('Das Display zeigt beim Einrichten einen QR-Code und einen Code. Scanne den QR-Code mit dem Handy oder gib den Code auf der nächsten Seite ein; dort vergleichst du die Symbole auf beiden Bildschirmen.')));
        }
      }, function (e) {
        if (e.status === 404 || e.status === 405) { sec.hidden = true; sec.classList.add('hk-set-off'); if (drop) drop('raumdisplay'); return; }
        box.textContent = T('Nicht geladen: {err}', { err: errText(e) });
      });
    }
    load();
  }

  window.HKRaum = { section: section };
})();
