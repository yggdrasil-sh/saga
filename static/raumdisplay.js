// Saga 2.6 (Bugs-DB 2958): Einstellungen > Verbindungen > Raumdisplays - die Displays des Kontos (Tablets in der Wohnung),
// ihr Status, Name/Raum, Sperren/Entkoppeln, Freigaben (Listen = Datenbanken als Aufgabenquelle, Checklisten-Seiten (3044),
// Kalender nur lesen),
// Assistent (Name, Tonfall, Aktivierungswort, Sprache) und der Schalter "Spracherkennung ueber Saga".
// APIs: GET /api/settings/raum, PATCH/DELETE /api/settings/raum/{id}, POST .../{id}/sperren|entsperren,
// GET/PUT .../{id}/freigaben|assistent|sprache|hoeren (saga/raum*.py), GET /api/settings/raum/ki und PUT/DELETE
// /api/settings/raum/ki/schluessel (2963: Verbrauch, eigener Schluessel - nur schreibbar, saga/raum_konto.py; 3076: POST
// /api/settings/raum/ki/hinweis fuer den einmaligen Praxis-Hinweis), /api/settings/ha
// und /api/settings/raum/{id}/ha (2960: Home Assistant, saga/raum_ha.py). Koppeln: der vorhandene Weg /raum/koppeln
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
  function loc() { return window.SAGA_LOCALE || undefined; }     // Saga-Sprache (nicht die des Browsers), s. common.js
  function when(sec) {                                // letzte Meldung: "vor 3 Minuten" (Sekunden seit 1970)
    if (!sec) return T('noch nie');
    return HK.relTime ? HK.relTime(sec - Date.now() / 1000) : new Date(sec * 1000).toLocaleString(loc());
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

  // --- Home Assistant je Display (2960): benannte Aktionen und Anzeigen aus der Anbindung des Kontos ------------------
  var DIENST = { turn_on: 'Einschalten', turn_off: 'Ausschalten', toggle: 'Umschalten', open_cover: 'Öffnen', close_cover: 'Schließen',
                 stop_cover: 'Anhalten', media_play: 'Abspielen', media_pause: 'Pause', media_play_pause: 'Abspielen/Pause',
                 media_stop: 'Stopp', media_next_track: 'Nächster Titel', media_previous_track: 'Vorheriger Titel',
                 volume_up: 'Lauter', volume_down: 'Leiser', start: 'Starten', pause: 'Pause', stop: 'Stopp',
                 return_to_base: 'Zur Ladestation' };
  function dienstName(d) {
    var p = String(d || '').split('.'), s = p[1] || p[0];
    if (p[0] === 'scene' && s === 'turn_on') return T('Aktivieren');
    return DIENST[s] ? T(DIENST[s]) : s;
  }
  // nur fuer i18n.py (Schluessel der Tabelle DIENST): T('Einschalten') T('Ausschalten') T('Umschalten') T('Öffnen') T('Schließen')
  // T('Anhalten') T('Abspielen') T('Pause') T('Abspielen/Pause') T('Stopp') T('Nächster Titel') T('Vorheriger Titel') T('Lauter')
  // T('Leiser') T('Starten') T('Zur Ladestation')
  function haDisplay(box, did) {
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    var d = null, ents = null, entErr = '';
    function byId(id) { return (ents || []).filter(function (x) { return x.entity_id === id; })[0]; }
    function entSelect(filter) {
      var sel = el('select', 'hk-in'), groups = {};
      var o0 = el('option', null, T('Gerät wählen …')); o0.value = ''; sel.appendChild(o0);
      (ents || []).filter(filter).forEach(function (x) {
        var g = groups[x.domain];
        if (!g) { g = groups[x.domain] = el('optgroup'); g.label = x.domain; sel.appendChild(g); }
        var o = el('option', null, x.name + (x.name !== x.entity_id ? ' (' + x.entity_id + ')' : '')); o.value = x.entity_id; g.appendChild(o);
      });
      return sel;
    }
    function liste(title, hint, items, mitDienst, max) {
      box.appendChild(el('h5', null, title));
      box.appendChild(el('p', 'hk-hint', hint));
      var w = el('div', 'hk-rd-opts'); box.appendChild(w);
      if (!items.length) w.appendChild(el('p', 'hk-hint', T('Noch nichts freigegeben.')));
      items.forEach(function (x, i) {
        var row = el('div', 'hk-rd-opt hk-rd-ha'), tx = el('span', 'hk-rd-opt-t');
        var n = text('hk-rd-ha-' + did + '-' + (mitDienst ? 'a' : 'z') + i, x.name, 60);
        var nl = el('label', 'hk-rd-ha-l', T('Name auf dem Display')); nl.htmlFor = n.id;   // 3081: sichtbares Label statt nur aria-label
        n.addEventListener('input', function () { x.name = n.value; });
        tx.appendChild(nl); tx.appendChild(n);
        tx.appendChild(el('small', null, x.entity_id + (mitDienst ? ' · ' + dienstName(x.dienst) : '')));
        var rm = el('button', 'btn', T('Entfernen')); rm.type = 'button';
        rm.addEventListener('click', function () { items.splice(i, 1); render(); });
        row.appendChild(tx); row.appendChild(rm); w.appendChild(row);
      });
      if (!ents || items.length >= max) return;
      var add = el('div', 'hk-rd-ha-add'), sel = entSelect(function (x) { return mitDienst ? x.aktionen.length : x.anzeige; });
      sel.setAttribute('aria-label', T('Gerät'));
      var ds = el('select', 'hk-in'); ds.setAttribute('aria-label', T('Aktion')); ds.hidden = !mitDienst;
      var nm = text('hk-rd-ha-' + did + (mitDienst ? '-na' : '-nz'), '', 60, T('Name auf dem Display'));
      nm.setAttribute('aria-label', T('Name auf dem Display'));
      var b = el('button', 'btn', T('Hinzufügen')); b.type = 'button';
      sel.addEventListener('change', function () {
        var e = byId(sel.value); ds.textContent = '';
        if (e && mitDienst) e.aktionen.forEach(function (a) { var o = el('option', null, dienstName(a)); o.value = a; ds.appendChild(o); });
        if (e && !nm.value.trim()) nm.value = e.name.slice(0, 60);
      });
      b.addEventListener('click', function () {
        var e = byId(sel.value);
        if (!e) { status(msg, T('Bitte ein Gerät wählen.'), 'err'); sel.focus(); return; }
        if (!nm.value.trim()) { status(msg, T('Bitte einen Namen angeben.'), 'err'); nm.focus(); return; }
        var it = { name: nm.value.trim(), entity_id: e.entity_id };
        if (mitDienst) it.dienst = ds.value;
        items.push(it); status(msg, ''); render();
      });
      add.appendChild(sel); add.appendChild(ds); add.appendChild(nm); add.appendChild(b); box.appendChild(add);
    }
    function render() {
      box.textContent = '';
      if (!d.eingerichtet) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Richte zuerst die Verbindung zu Home Assistant ein (unten bei „Home Assistant“). Bis dahin wirken diese Freigaben nicht.')));
      else if (entErr) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Geräteliste nicht geladen: {err}', { err: entErr })));
      liste(T('Aktionen'), T('Das Display kann genau diese Aktionen auslösen – per Knopf oder Sprache; fest gesperrt sind Schlösser, Alarmanlagen, Kameras, Tore, Türen, Skripte und Automationen, auch in Szenen und Gruppen. Einen harmlos benannten Schalter am Tor erkennt Saga nicht – die eigentliche Grenze ist ein eigener HA-Benutzer ohne Admin-Rechte.'),
        d.ha_aktionen, true, d.grenzen.aktionen);
      liste(T('Anzeigen'), T('Werte, die das Display nur anzeigt, z. B. Temperatur oder Wetter. Alle, die vor dem Display stehen, sehen sie.'),
        d.ha_anzeigen, false, d.grenzen.anzeigen);
      var act = actions(), sv = saveBtn(); act.appendChild(sv); box.appendChild(act); box.appendChild(msg);
      sv.addEventListener('click', function () {
        function strip(a, mitDienst) { return a.map(function (x) { var o = { name: x.name, entity_id: x.entity_id }; if (x.id) o.id = x.id; if (mitDienst) o.dienst = x.dienst; return o; }); }
        sv.disabled = true; status(msg, '');
        api('PUT', '/api/settings/raum/' + did + '/ha', { ha_modus: 'saga', ha_aktionen: strip(d.ha_aktionen, true), ha_anzeigen: strip(d.ha_anzeigen, false) }).then(function (x) {
          d = x; render(); status(msg, T('✓ Gespeichert'), 'ok');
        }, function (e) { sv.disabled = false; status(msg, errText(e) + (e.data && e.data.entity_id ? ' (' + e.data.entity_id + ')' : ''), 'err'); });
      });
    }
    box.textContent = T('Lädt …');
    api('GET', '/api/settings/raum/' + did + '/ha').then(function (x) {
      d = x;
      if (!d.eingerichtet) { render(); return; }
      api('GET', '/api/settings/ha/entitaeten').then(function (y) { ents = y.entitaeten; render(); },
        function (e) { entErr = errText(e); render(); });
    }, function (e) { box.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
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
  function num(n) { try { return Number(n || 0).toLocaleString(loc()); } catch (e) { return String(Number(n || 0)); } }
  function konto(card) {
    var box = el('div', 'hk-rd-blk-body'), msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    card.appendChild(el('h4', null, T('Sprachassistent'))); card.appendChild(box); card.appendChild(msg);
    function hinweis(art, txt) {                      // einmaliger Hinweis mit "Verstanden" (3076, wie haKonto)
      var w = el('div', 'hk-rd-note'); w.appendChild(el('p', null, txt));
      var b = el('button', 'btn', T('Verstanden')); b.type = 'button'; w.appendChild(b);
      b.addEventListener('click', function () {
        b.disabled = true;
        api('POST', '/api/settings/raum/ki/hinweis', { art: art }).then(render, function (e) { b.disabled = false; status(msg, errText(e), 'err'); });
      });
      return w;
    }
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
      // 3076: gute Praxis, einmal je Konto (Quittung im Konto wie die HA-Hinweise); kein Verbot, nur ein Rat
      if (d.hinweise && d.hinweise.praxis) box.appendChild(hinweis('praxis', T('Tipp: Lege in der Anthropic-Konsole einen eigenen Workspace nur für die Raumdisplays an, mit monatlichem Ausgabelimit, und nutze den Schlüssel nirgends sonst. Zum Testen besser einen eigenen Test-Schlüssel anlegen, statt den produktiven zu kopieren.')));
      box.appendChild(el('p', null, k.gesetzt ? T('Hinterlegt am {datum}', { datum: k.am ? new Date(k.am * 1000).toLocaleDateString(loc()) : '–' }) : T('Kein eigener Schlüssel hinterlegt – es gilt Sagas Kontingent.')));
      // 3076: unbekanntes Praefix - gespeichert, Warnung nur in der Antwort auf das Speichern
      if (d.warnung_hinweis) { var wu = el('div', 'hk-rd-note hk-rd-warn'); wu.appendChild(el('p', null, d.warnung_hinweis)); box.appendChild(wu); }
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

  // --- Home Assistant fuers Konto (2960): Adresse, Token (nur schreibbar), Verbindung testen, einmalige Hinweise ------
  function haKonto(card) {
    var box = el('div', 'hk-rd-blk-body'), msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    card.appendChild(el('h4', null, 'Home Assistant')); card.appendChild(box); card.appendChild(msg);
    function hinweis(art, txt) {
      var w = el('div', 'hk-rd-note hk-rd-warn'); w.appendChild(el('p', null, txt));
      var b = el('button', 'btn', T('Verstanden')); b.type = 'button'; w.appendChild(b);
      b.addEventListener('click', function () {
        b.disabled = true;
        api('POST', '/api/settings/ha/hinweis', { art: art }).then(render, function (e) { b.disabled = false; status(msg, errText(e), 'err'); });
      });
      return w;
    }
    function render(d) {
      box.textContent = '';
      box.appendChild(el('p', 'hk-hint', T('Deine Displays schalten über Saga Geräte in deinem Home Assistant – nur die Aktionen, die du je Display freigibst. Der Token wird verschlüsselt gespeichert und nie wieder angezeigt.')));
      var meta = el('dl', 'hk-rd-meta');
      function row(key, val) { var w = el('div'); w.appendChild(el('dt', null, key)); w.appendChild(el('dd', null, val)); meta.appendChild(w); }
      row(T('Token'), d.token.gesetzt ? T('Hinterlegt am {datum}', { datum: d.token.am ? new Date(d.token.am * 1000).toLocaleDateString() : '–' }) : T('Kein Token hinterlegt'));
      if (d.ha_version) row(T('Version'), 'Home Assistant ' + d.ha_version);
      if (d.geprueft_am) row(T('Zuletzt geprüft'), when(d.geprueft_am));
      if (d.url && d.unverschluesselt) row(T('Verbindung'), T('unverschlüsselt (http)'));
      box.appendChild(meta);
      if (d.token.unlesbar) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Der gespeicherte Token lässt sich nicht mehr entschlüsseln (Server-Schlüssel geändert). Bitte trage ihn neu ein.')));
      if (d.hinweise.http) box.appendChild(hinweis('http', T('Die Verbindung ist unverschlüsselt (http): Der Token geht im Klartext durchs Heimnetz. Das ist nur im eigenen Netz vertretbar; besser ist https.')));
      if (d.hinweise.admin) box.appendChild(hinweis('admin', T('Dieser Token gehört zu einem Home-Assistant-Administrator. Für den Dauerbetrieb einen eigenen HA-Benutzer ohne Admin-Rechte anlegen und dessen Token hier eintragen.')));
      var url = text('hk-rd-ha-url', d.url, 300, 'http://192.0.2.10');
      url.spellcheck = false; url.inputMode = 'url';
      var tok = el('input', 'hk-in'); tok.type = 'password'; tok.id = 'hk-rd-ha-token'; tok.autocomplete = 'new-password'; tok.maxLength = 4000;
      tok.spellcheck = false; tok.placeholder = d.token.gesetzt ? T('Neuen Token eintragen') : T('Langlebiges Zugriffstoken');
      // 2960: Der Token folgt keiner Adressaenderung (anderes Schema, anderer Host oder Port) - dann ist er Pflicht
      var pflicht = el('p', 'hk-hint hk-rd-warn', T('Adresse geändert – bitte den Token neu eintragen.'));
      pflicht.id = 'hk-rd-ha-token-pflicht'; pflicht.hidden = true;
      function endpunkt(v) {
        try { var u = new URL(v); return u.protocol + '//' + u.hostname.toLowerCase() + ':' + (u.port || (u.protocol === 'https:' ? '443' : '80')); }
        catch (e) { return v; }
      }
      function neuerEndpunkt() { return !!(d.url && d.token.gesetzt && url.value.trim() && endpunkt(url.value.trim()) !== endpunkt(d.url)); }
      function markiere() {
        var p = neuerEndpunkt();
        tok.required = p; tok.setAttribute('aria-required', p ? 'true' : 'false'); pflicht.hidden = !p;
        if (p) tok.setAttribute('aria-describedby', pflicht.id); else tok.removeAttribute('aria-describedby');
      }
      url.addEventListener('input', markiere);
      if (d.darf) {
        box.appendChild(field(T('Adresse'), url));
        box.appendChild(field(T('Token'), tok));
        box.appendChild(pflicht);
        box.appendChild(el('p', 'hk-hint', T('Token anlegen: in Home Assistant unten links auf deinen Namen › Sicherheit › Langlebige Zugriffstokens. Interne Adressen muss der Admin einmal freigeben.')));
      }
      var act = actions(), sv = saveBtn(), te = el('button', 'btn', T('Verbindung testen')), dt = el('button', 'btn btn-danger', T('Token löschen')),
          dl = el('button', 'btn btn-danger', T('Verbindung entfernen'));
      te.type = dt.type = dl.type = 'button';
      if (d.darf) act.appendChild(sv);
      if (d.url && d.token.gesetzt) act.appendChild(te);
      if (d.token.gesetzt) act.appendChild(dt);
      if (d.url) act.appendChild(dl);
      if (act.firstChild) box.appendChild(act);
      function test() {
        te.disabled = true; status(msg, T('Prüfe …'));
        return api('POST', '/api/settings/ha/test').then(function (x) { render(x); status(msg, T('✓ Verbunden'), 'ok'); },
          function (e) { te.disabled = false; if (e.data && e.data.url !== undefined) render(e.data); status(msg, errText(e), 'err'); });
      }
      te.addEventListener('click', test);
      sv.addEventListener('click', function () {
        var b = {};
        if (url.value.trim() !== d.url) b.url = url.value.trim();
        if (tok.value.trim()) b.token = tok.value.trim();
        if (!d.url && !b.url) { status(msg, T('Bitte eine Adresse eintragen.'), 'err'); url.focus(); return; }
        if (b.url && !b.token && neuerEndpunkt()) { markiere(); status(msg, T('Adresse geändert – bitte den Token neu eintragen.'), 'err'); tok.focus(); return; }
        if (!Object.keys(b).length) { status(msg, T('Nichts geändert.')); return; }
        sv.disabled = true; status(msg, '');
        api('PUT', '/api/settings/ha', b).then(function (x) {
          tok.value = ''; render(x);
          if (x.url && x.token.gesetzt) test(); else status(msg, T('✓ Gespeichert'), 'ok');
        }, function (e) { sv.disabled = false; status(msg, errText(e), 'err'); });
      });
      dt.addEventListener('click', function () {
        HK.ask({ title: T('Token löschen?'), danger: true, ok: T('Löschen'), text: T('Deine Displays können danach nichts mehr in Home Assistant schalten. Die Freigaben bleiben erhalten.') }).then(function (yes) {
          if (!yes) return;
          dt.disabled = true;
          api('DELETE', '/api/settings/ha/token').then(function (x) { render(x); status(msg, T('✓ Gelöscht'), 'ok'); },
            function (e) { dt.disabled = false; status(msg, errText(e), 'err'); });
        });
      });
      dl.addEventListener('click', function () {
        HK.ask({ title: T('Verbindung entfernen?'), danger: true, ok: T('Entfernen'), text: T('Adresse und Token werden gelöscht. Die Freigaben der Displays bleiben erhalten, wirken aber nicht mehr.') }).then(function (yes) {
          if (!yes) return;
          dl.disabled = true;
          api('DELETE', '/api/settings/ha').then(function (x) { render(x); status(msg, T('✓ Gelöscht'), 'ok'); },
            function (e) { dl.disabled = false; status(msg, errText(e), 'err'); });
        });
      });
    }
    box.textContent = T('Lädt …');
    api('GET', '/api/settings/ha').then(render, function (e) {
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
    var ha = block('Home Assistant', false, function (b) { haDisplay(b, dev.id); });
    [fr, as, ho, nm, ha].forEach(function (x) { c.appendChild(x.el); });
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
        var hc = el('section', 'hk-rd-hak'); hc.setAttribute('aria-label', 'Home Assistant'); box.appendChild(hc); haKonto(hc);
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
