// Saga 2.6 (Bugs-DB 2958): Einstellungen > Verbindungen > Raumdisplays - die Displays des Kontos (Tablets in der Wohnung),
// ihr Status, Name/Raum, Sperren/Entkoppeln, Freigaben (Listen = Datenbanken als Aufgabenquelle, Checklisten-Seiten (3044),
// Kalender nur lesen),
// Assistent (Name, Tonfall, Aktivierungswort, Sprache) und der Schalter "Spracherkennung ueber Saga".
// APIs: GET /api/settings/raum, PATCH/DELETE /api/settings/raum/{id}, POST .../{id}/sperren|entsperren,
// GET/PUT .../{id}/freigaben|assistent|sprache|hoeren|stimme (3172, saga/raum_stimme.py; Konto: /api/settings/raum/stimme)|layout (saga/raum*.py; layout 3027: Editor layoutEditor, saga/raum_layout.py), GET /api/settings/raum/ki und PUT/DELETE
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
  function freigaben(box, did, istEcho) {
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
      box.appendChild(el('p', 'hk-hint', istEcho ? T('Der Echo nutzt die offenen Einträge und kann neue anlegen und abhaken. Zur Auswahl stehen deine Datenbanken, die als Aufgabenquelle eingerichtet sind (in der Datenbank: „Als Aufgabenquelle verwenden …“), auch geteilte.') : T('Das Display zeigt die offenen Einträge und kann neue anlegen und abhaken. Zur Auswahl stehen deine Datenbanken, die als Aufgabenquelle eingerichtet sind (in der Datenbank: „Als Aufgabenquelle verwenden …“), auch geteilte.')));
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
      box.appendChild(el('p', 'hk-hint', istEcho ? T('Der Echo nutzt die offenen Punkte nach Überschriften, hakt sie ab und legt neue unter „Sonstiges“ an. Zur Auswahl stehen Seiten mit Checklisten, die du bearbeiten darfst – nur die Seite selbst, keine Unterseiten.') : T('Das Display zeigt die offenen Punkte nach Überschriften, hakt sie ab und legt neue unter „Sonstiges“ an. Zur Auswahl stehen Seiten mit Checklisten, die du bearbeiten darfst – nur die Seite selbst, keine Unterseiten.')));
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
      box.appendChild(el('p', 'hk-hint', istEcho ? T('Der Echo nennt die Termine der nächsten Tage – er kann nichts ändern. Alle, die in Hörweite sind, hören sie.') : T('Das Display zeigt die Termine der nächsten Tage – es kann nichts ändern. Alle, die vor dem Display stehen, sehen sie.')));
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
  function haDisplay(box, did, istEcho) {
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
    // 3289: eine Freigabe je Geraet (Name einmal), erlaubte Aktionen als Liste; Standard = alle der Domaene (Server: standard),
    // sensible Geraete (Fenster und Abdeckungen ohne Klasse, Schloesser, Alarm) ohne Vollzugriff. Einschraenken unter "Erweitert".
    function dienstListe(x) {
      var e = byId(x.entity_id), alle = (e ? e.aktionen : []).slice();
      (x.dienste || []).forEach(function (a) { if (alle.indexOf(a) < 0) alle.push(a); });
      return alle;
    }
    // ohne Geraeteliste (HA nicht erreichbar): wie raum_ki.sensibel - Rollos, Markisen, Vorhaenge, Klappen sind nicht sensibel
    function sensibel(x) {
      var e = byId(x.entity_id);
      if (e) return !!e.sensibel;
      if (/^cover\./.test(x.entity_id)) return ['awning', 'blind', 'curtain', 'damper', 'shade', 'shutter'].indexOf(String(x.device_class || '').toLowerCase()) < 0;
      return /^(lock|alarm_control_panel)\./.test(x.entity_id);
    }
    // 3289 Nachtrag: Tore und Tueren (garage/gate/door, auch cover ohne Klasse mit Tor-Namen: e.tor vom Server) sind sensibel UND brauchen die bewusste Freischaltung (tor_ok,
    // gesetzt erst durch einen Haken der Person); Fenster sind nur sensibel. Beide bekommen den Hinweis auf echte Bewegung.
    function torKlasse(x) {
      var e = byId(x.entity_id);
      if (e) return !!e.tor;
      return /^cover\./.test(x.entity_id) && ['garage', 'gate', 'door'].indexOf(String(x.device_class || '').toLowerCase()) >= 0;
    }
    function bewegtEchtes(x) {
      var e = byId(x.entity_id), dc = String((e ? e.device_class : x.device_class) || '').toLowerCase();
      return /^cover\./.test(x.entity_id) && (torKlasse(x) || dc === 'window');
    }
    function erlaubtText(x) {
      var ds = x.dienste || [], e = byId(x.entity_id);
      if (!ds.length) return T('Keine Aktion erlaubt – unter „Erweitert“ anhaken.');
      if (e && e.aktionen.length > 1 && e.aktionen.every(function (a) { return ds.indexOf(a) >= 0; })) return T('Alle Aktionen erlaubt');
      return ds.map(dienstName).join(', ');
    }
    function erweitert(x, i, sub) {
      var det = el('details', 'hk-more hk-rd-ha-erw'), sum = el('summary', null, T('Erweitert'));
      det.appendChild(sum); det.open = !!x._offen || !(x.dienste || []).length;
      det.addEventListener('toggle', function () { x._offen = det.open; });
      if (sensibel(x)) det.appendChild(el('p', 'hk-hint', T('Sensibles Gerät: Saga erlaubt hier keine Aktion von selbst. Hake bewusst an, was erlaubt sein soll.')));
      if (bewegtEchtes(x)) det.appendChild(el('p', 'hk-hint hk-rd-warn', T('Achtung: Damit lassen sich echte Türen, Tore und Fenster per Sprache oder Display bewegen. Hake nur an, was wirklich so gewollt ist.')));
      // Player: Kachel, Musik und medien pruefen nur, ob der Player freigegeben ist (raum_ki.medien_spieler) - ehrlich sagen
      if (/^media_player\./.test(x.entity_id)) det.appendChild(el('p', 'hk-hint', T('Player-Kachel, Musik und Wiedergabe per Sprache (Pause, lauter, nächster Titel …) gehen bei jedem freigegebenen Player, unabhängig von dieser Auswahl.')));
      var g = el('div', 'hk-rd-ha-dienste'); g.setAttribute('role', 'group'); g.setAttribute('aria-label', T('Erlaubte Aktionen'));
      var alle = dienstListe(x);
      alle.forEach(function (a, j) {
        var l = el('label', 'hk-rd-opt'), c = el('input'); c.type = 'checkbox'; c.value = a; c.id = 'hk-rd-ha-' + did + '-d' + i + '-' + j;
        c.checked = (x.dienste || []).indexOf(a) >= 0; l.htmlFor = c.id;
        c.addEventListener('change', function () {
          x.dienste = alle.filter(function (b) { var k = g.querySelector('input[value="' + b + '"]'); return k && k.checked; });
          // nur der Haken der Person schaltet ein Tor frei; bei Abdeckungen immer mitsenden (der Server entscheidet nach HA-Stand und
          // Freigabe-Namen, ob es ein Tor ist, und verwirft das Flag sonst)
          x.tor_ok = (torKlasse(x) || /^cover\./.test(x.entity_id)) && x.dienste.length > 0;
          sub.textContent = x.entity_id + ' · ' + erlaubtText(x);
          sub.classList.toggle('hk-rd-warn', !x.dienste.length);
        });
        l.appendChild(c); var t = el('span', 'hk-rd-opt-t'); t.appendChild(el('span', null, dienstName(a))); l.appendChild(t); g.appendChild(l);
      });
      if (!alle.length) g.appendChild(el('p', 'hk-hint', T('Geräteliste nicht geladen: {err}', { err: entErr || '–' })));
      det.appendChild(g);
      return det;
    }
    function liste(title, hint, items, mitDienst, max) {
      box.appendChild(el('h5', null, title));
      box.appendChild(el('p', 'hk-hint', hint));
      var w = el('div', 'hk-rd-opts'); box.appendChild(w);
      if (!items.length) w.appendChild(el('p', 'hk-hint', T('Noch nichts freigegeben.')));
      items.forEach(function (x, i) {
        var row = el('div', 'hk-rd-opt hk-rd-ha'), tx = el('span', 'hk-rd-opt-t');
        var n = text('hk-rd-ha-' + did + '-' + (mitDienst ? 'a' : 'z') + i, x.name, 60);
        var nl = el('label', 'hk-rd-ha-l', istEcho ? T('Name') : T('Name auf dem Display')); nl.htmlFor = n.id;   // 3081: sichtbares Label statt nur aria-label
        n.addEventListener('input', function () { x.name = n.value; });
        tx.appendChild(nl); tx.appendChild(n);
        var sub = el('small', mitDienst && !(x.dienste || []).length ? 'hk-rd-warn' : null, x.entity_id + (mitDienst ? ' · ' + erlaubtText(x) : ''));
        tx.appendChild(sub);
        var rm = el('button', 'btn', T('Entfernen')); rm.type = 'button';
        rm.addEventListener('click', function () { items.splice(i, 1); render(); });
        row.appendChild(tx); row.appendChild(rm);
        if (mitDienst) row.appendChild(erweitert(x, i, sub));
        w.appendChild(row);
      });
      if (!ents || items.length >= max) return;
      var schon = items.map(function (x) { return x.entity_id; });
      var add = el('div', 'hk-rd-ha-add'), sel = entSelect(function (x) { return mitDienst ? x.aktionen.length && schon.indexOf(x.entity_id) < 0 : x.anzeige; });
      sel.setAttribute('aria-label', T('Gerät'));
      var nm = text('hk-rd-ha-' + did + (mitDienst ? '-na' : '-nz'), '', 60, istEcho ? T('Name') : T('Name auf dem Display'));
      nm.setAttribute('aria-label', istEcho ? T('Name') : T('Name auf dem Display'));
      var b = el('button', 'btn', T('Hinzufügen')); b.type = 'button';
      sel.addEventListener('change', function () {
        var e = byId(sel.value);
        if (e && !nm.value.trim()) nm.value = e.name.slice(0, 60);
      });
      b.addEventListener('click', function () {
        var e = byId(sel.value);
        if (!e) { status(msg, T('Bitte ein Gerät wählen.'), 'err'); sel.focus(); return; }
        if (!nm.value.trim()) { status(msg, T('Bitte einen Namen angeben.'), 'err'); nm.focus(); return; }
        var it = { name: nm.value.trim(), entity_id: e.entity_id };
        if (mitDienst) { it.dienste = (e.standard || (e.sensibel ? [] : e.aktionen)).slice(); it._offen = !it.dienste.length; }
        items.push(it); status(msg, ''); render();
      });
      add.appendChild(sel); add.appendChild(nm); add.appendChild(b); box.appendChild(add);
    }
    function render() {
      box.textContent = '';
      if (!d.eingerichtet) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Richte zuerst die Verbindung zu Home Assistant ein (unten bei „Home Assistant“). Bis dahin wirken diese Freigaben nicht.')));
      else if (entErr) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Geräteliste nicht geladen: {err}', { err: entErr })));
      // 3369: findet "Licht an" ohne Raumangabe hier Lichter? (Server: raum_ha.licht_hinweis, Text schon uebersetzt)
      if (d.licht && d.licht.text) {
        var lh = el('p', 'hk-hint hk-rd-licht' + (d.licht.lage === 'ok' || d.licht.lage === 'name' ? '' : ' hk-rd-warn'), d.licht.text);
        lh.dataset.lage = d.licht.lage; box.appendChild(lh);
      }
      liste(T('Aktionen'), istEcho ? T('Der Echo kann genau diese Aktionen per Sprache auslösen; fest gesperrt sind Schlösser, Alarmanlagen, Kameras, Skripte und Automationen, auch in Szenen und Gruppen; Tore, Türen und Fenster nur, wenn du sie unter „Erweitert“ bewusst anhakst. Einen harmlos benannten Schalter am Tor erkennt Saga nicht – die eigentliche Grenze ist ein eigener HA-Benutzer ohne Admin-Rechte.') : T('Das Display kann genau diese Aktionen auslösen – per Knopf oder Sprache; fest gesperrt sind Schlösser, Alarmanlagen, Kameras, Skripte und Automationen, auch in Szenen und Gruppen; Tore, Türen und Fenster nur, wenn du sie unter „Erweitert“ bewusst anhakst. Einen harmlos benannten Schalter am Tor erkennt Saga nicht – die eigentliche Grenze ist ein eigener HA-Benutzer ohne Admin-Rechte.'),
        d.ha_aktionen, true, d.grenzen.aktionen);
      if (!istEcho) liste(T('Anzeigen'), T('Werte, die das Display nur anzeigt, z. B. Temperatur oder Wetter. Alle, die vor dem Display stehen, sehen sie.'),    // ein Echo hat keinen Bildschirm; gespeicherte Anzeigen bleiben beim Speichern erhalten
        d.ha_anzeigen, false, d.grenzen.anzeigen);
      var act = actions(), sv = saveBtn(); act.appendChild(sv); box.appendChild(act); box.appendChild(msg);
      sv.addEventListener('click', function () {
        function strip(a, mitDienst) { return a.map(function (x) { var o = { name: x.name, entity_id: x.entity_id }; if (x.id) o.id = x.id; if (mitDienst) { o.dienste = x.dienste || []; if (x.tor_ok && o.dienste.length) o.tor_ok = true; } return o; }); }
        sv.disabled = true; status(msg, '');
        // Echo: Anzeigen sind ausgeblendet -> nicht mitschicken (der Server behaelt sie per ||; ein in HA geloeschter,
        // unsichtbarer Eintrag sperrt so auch nicht das Speichern der Aktionen)
        var hb = { ha_modus: 'saga', ha_aktionen: strip(d.ha_aktionen, true) };
        if (!istEcho) hb.ha_anzeigen = strip(d.ha_anzeigen, false);
        api('PUT', '/api/settings/raum/' + did + '/ha', hb).then(function (x) {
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
  function assistent(box, did, istEcho) {
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    box.textContent = T('Lädt …');
    Promise.all([api('GET', '/api/settings/raum/' + did + '/assistent'), api('GET', '/api/settings/raum/' + did + '/sprache'),
      api('GET', '/api/settings/raum/' + did + '/theme'), api('GET', '/api/settings/raum/' + did + '/folgemodus'), api('GET', '/api/settings/raum/' + did + '/erledigt'),
      api('GET', '/api/settings/raum/' + did + '/ruhig'), api('GET', '/api/settings/raum/' + did + '/helligkeit'),
      api('GET', '/api/settings/raum/' + did + '/ducking'), api('GET', '/api/settings/raum/' + did + '/ducking_pause')]).then(function (r) {
      var a = r[0], s = r[1], th = r[2], fm = r[3], er = r[4], ru = r[5], he = r[6], du = r[7], dp = r[8];
      box.textContent = '';
      box.appendChild(el('p', 'hk-hint', istEcho ? T('Name und Tonfall bestimmen, wie der Assistent antwortet. Das Aktivierungswort stellst du unter „Echo“ ein.')
        : T('Name und Tonfall bestimmen, wie der Assistent antwortet; das Aktivierungswort erkennt das Display selbst.')));
      var aus = istEcho ? el('div') : box;          // 3255: Echo-Dot (kein Bildschirm) - diese Felder bleiben unsichtbar, Werte unveraendert
      var pre = 'hk-rd-' + did + '-';
      var name = text(pre + 'an', a.name === a.standard_name ? '' : a.name, a.grenzen.name, a.standard_name);
      var ton = el('textarea', 'hk-in'); ton.id = pre + 'ton'; ton.rows = 6; ton.maxLength = a.grenzen.tonfall; ton.value = a.tonfall || '';   // 3187: mehrzeilig, Grenze vom Server
      ton.placeholder = T('Freundlich, warm, leicht verspielt und nerdig. Kurze, natürliche Antworten, gern mit einem Augenzwinkern. Duzt die Personen.');
      var tonZahl = el('p', 'hk-hint hk-rd-zaehler'); tonZahl.id = pre + 'ton-zahl';
      var zaehlen = function () { tonZahl.textContent = T('{n} / {max}', { n: ton.value.length, max: a.grenzen.tonfall }); };
      ton.addEventListener('input', zaehlen); zaehlen();
      ton.setAttribute('aria-describedby', tonZahl.id);
      // 3188: Auswahl der Modelle, die das Display gemeldet hat (hallo); ohne Meldung (aeltere App) Freitext ohne Platzhalter.
      // Ein gespeichertes Wort ohne Modell bleibt waehlbar, steht aber als Warnung da. Echo: unsichtbar, Wert unveraendert.
      var modelle = istEcho ? [] : (s.wachwoerter || []), wake, wakeWarn = el('p', 'hk-hint hk-rd-warn');
      wakeWarn.setAttribute('role', 'status'); wakeWarn.hidden = true;
      if (modelle.length) {
        wake = el('select', 'hk-in'); wake.id = pre + 'wake';
        var wo = function (v, tx) { var op = el('option', null, tx); op.value = v; wake.appendChild(op); };
        var aktiv = modelle.filter(function (m) { return m.id === s.wachwort_aktiv; })[0];
        var ohne = s.wake_word && !s.wake_word_modell ? s.wake_word : '';
        wo('', T('Standard des Displays'));
        modelle.forEach(function (m) { wo(m.id, m.name); });
        if (ohne) wo(ohne, T('{wort} (kein Modell)', { wort: ohne }));
        wake.value = s.wake_word_modell || ohne;
        var warnen = function () {
          wakeWarn.hidden = !ohne || wake.value !== ohne;
          wakeWarn.textContent = aktiv ? T('„{wort}“ gibt es auf diesem Display nicht – es hört auf „{aktiv}“.', { wort: ohne, aktiv: aktiv.name })
            : T('„{wort}“ gibt es auf diesem Display nicht – es hört auf sein Standardwort.', { wort: ohne });
        };
        wake.addEventListener('change', warnen); warnen();
      } else {
        wake = text(pre + 'wake', s.wake_word, s.grenzen.wake_word);
      }
      var sel = el('select', 'hk-in'); sel.id = pre + 'sp';
      function o(v, tx) { var op = el('option', null, tx); op.value = v; sel.appendChild(op); }
      o('', T('Automatisch (Sprache deines Kontos)'));
      s.sprachen.forEach(function (c) { if (c === 'de' || c === 'th' || c === s.sprache) o(c, LANG_NAME[c] || c); });
      sel.value = s.sprache || '';
      var tsel = el('select', 'hk-in'); tsel.id = pre + 'theme';
      var TN = { hell: T('Hell'), dunkel: T('Dunkel'), saga: 'Saga', sayuri: 'Sayuri', pergament: T('Pergament') };
      th.themes.forEach(function (c) { var op = el('option', null, TN[c] || c); op.value = c; tsel.appendChild(op); });
      tsel.value = th.theme;
      box.appendChild(field(T('Name'), name));
      box.appendChild(field(T('Tonfall'), ton));
      box.appendChild(tonZahl);
      box.appendChild(el('p', 'hk-hint', T('Ein langer Tonfall macht jede Anfrage etwas teurer.')));
      aus.appendChild(field(T('Aktivierungswort'), wake));
      aus.appendChild(wakeWarn);
      if (!modelle.length) aus.appendChild(el('p', 'hk-hint', T('Dieses Display meldet keine Aktivierungswörter (App aktualisieren). Es hört auf sein Standardwort.')));
      aus.appendChild(el('p', 'hk-hint', T('Eigene Aktivierungswörter brauchen ein trainiertes Modell.')));
      box.appendChild(field(T('Sprache'), sel));
      aus.appendChild(field(T('Erscheinungsbild'), tsel));
      var rl = el('label', 'hk-avset-row'), rsw = el('input', 'hk-switch'); rsw.type = 'checkbox'; rsw.setAttribute('role', 'switch');   // 3039
      rsw.id = pre + 'ruhig'; rsw.checked = !!ru.ruhig; rl.htmlFor = rsw.id;
      rl.appendChild(el('span', null, T('Bewegung reduzieren'))); rl.appendChild(rsw); aus.appendChild(rl);
      aus.appendChild(el('p', 'hk-hint', T('Schaltet die Animationen des Erscheinungsbilds ab (Schimmer, Leuchten, Blütenblätter). Spart Strom und Rechenleistung auf schwachen Displays.')));
      var hell = helligkeit(aus, pre, he);                                   // 3054
      var esel = el('select', 'hk-in'); esel.id = pre + 'erledigt';       // 3044: wie lange abgehakte Punkte sichtbar bleiben
      var EO = [[0, T('Sofort ausblenden')], [15, T('15 Minuten')], [30, T('30 Minuten')], [60, T('1 Stunde')], [120, T('2 Stunden')],
        [240, T('4 Stunden')], [720, T('12 Stunden')], [1440, T('24 Stunden')]];
      if (!EO.some(function (x) { return x[0] === er.erledigt_min; })) EO.push([er.erledigt_min, er.erledigt_min + ' min']);
      EO.forEach(function (x) { var op = el('option', null, x[1]); op.value = x[0]; esel.appendChild(op); });
      esel.value = er.erledigt_min;
      aus.appendChild(field(T('Erledigte Punkte zeigen für'), esel));
      aus.appendChild(el('p', 'hk-hint', T('Abgehakte Punkte von Checklisten-Seiten bleiben so lange durchgestrichen sichtbar und verblassen dann. Die Seite selbst ändert sich dadurch nicht – nur „Abgehakte Punkte morgens aufräumen“ unter Freigaben verschiebt sie.')));
      var fl = el('label', 'hk-avset-row'), fsw = el('input', 'hk-switch'); fsw.type = 'checkbox'; fsw.setAttribute('role', 'switch');
      fsw.id = pre + 'folge'; fsw.checked = !!fm.folgemodus; fl.htmlFor = fsw.id;
      fl.appendChild(el('span', null, T('Nach einer Antwort weiter zuhören'))); fl.appendChild(fsw); aus.appendChild(fl);
      aus.appendChild(el('p', 'hk-hint', T('Nach jeder Antwort der KI hört das Display etwa 5 Sekunden ohne Aktivierungswort weiter zu. Ein Ring zeigt die Zeit an. Nach Listen, Uhrzeit, Timern und Fehlern nicht.')));
      var dl = el('label', 'hk-avset-row'), dsw = el('input', 'hk-switch'); dsw.type = 'checkbox'; dsw.setAttribute('role', 'switch');   // 3051
      dsw.id = pre + 'ducking'; dsw.checked = !!du.ducking; dl.htmlFor = dsw.id;
      dl.appendChild(el('span', null, T('Musik beim Zuhören leiser stellen'))); dl.appendChild(dsw); box.appendChild(dl);
      box.appendChild(el('p', 'hk-hint', istEcho ? T('Hört der Echo zu oder antwortet er, stellt Saga spielende Player im selben Home-Assistant-Bereich wie der Echo (Raumname = Bereichsname) leiser und danach wieder auf die alte Lautstärke. Hat jemand inzwischen selbst gedreht, bleibt es dabei. Pausierte Player setzt Saga nur bis 5 Minuten danach wieder fort. Die Musik auf dem Echo selbst stellst du unter „Echo“ ein.') : T('Hört das Display zu oder antwortet es, stellt Saga spielende Player im selben Home-Assistant-Bereich wie das Display (Raumname = Bereichsname) leiser und danach wieder auf die alte Lautstärke. Hat jemand inzwischen selbst gedreht, bleibt es dabei. Meldet das Display nichts mehr, geht es nach spätestens 45 Sekunden zurück; ist Home Assistant dann nicht erreichbar, versucht Saga es bis zu einer Stunde lang weiter. Pausierte Player setzt Saga nur bis 5 Minuten danach wieder fort.')));
      var pl = el('label', 'hk-avset-row'), psw = el('input', 'hk-switch'); psw.type = 'checkbox'; psw.setAttribute('role', 'switch');   // 3051
      psw.id = pre + 'ducking-pause'; psw.checked = !!dp.ducking_pause; pl.htmlFor = psw.id;
      pl.appendChild(el('span', null, T('Player ohne Lautstärkeregelung pausieren'))); pl.appendChild(psw); box.appendChild(pl);
      box.appendChild(el('p', 'hk-hint', T('Meldet ein Player seine Lautstärke nicht (z. B. Apple TV), pausiert Saga ihn beim Zuhören und setzt ihn danach fort – nur, wenn er vorher spielte und niemand inzwischen selbst eingegriffen hat.')));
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
          api('PUT', '/api/settings/raum/' + did + '/ducking', { ducking: dsw.checked }),
          api('PUT', '/api/settings/raum/' + did + '/ducking_pause', { ducking_pause: psw.checked }),
          api('PUT', '/api/settings/raum/' + did + '/helligkeit', hell())
        ]).then(function () { sv.disabled = false; status(msg, T('✓ Gespeichert'), 'ok'); },
          function (e) { sv.disabled = false; status(msg, errText(e), 'err'); });
      });
    }, function (e) { box.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // --- Spracherkennung ueber Saga (Rueckfall, Standard aus) ------------------------------------------------------------
  function hoeren(box, did, istEcho, echoHinweis) {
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
      return HK.ask({ title: T('Spracherkennung über Saga einschalten?'), text: (istEcho && echoHinweis) || d.hinweis, ok: T('Einschalten') }).then(function (yes) {
        if (yes) return put(an);
        render();
      });
    }
    function render() {
      box.textContent = '';
      box.appendChild(el('p', 'hk-hint', istEcho ? T('Ein Echo erkennt keine Sprache selbst: Nach dem Aktivierungswort geht jede Aufnahme an Saga, nur dort wird sie zu Text. Ohne diese Spracherkennung versteht ein Echo nichts, deshalb lässt sich der Schalter nicht ausschalten.')
        : T('Ab Werk aus: Das Display erkennt Sprache allein, nichts verlässt das Tablet. Ist das Tablet dafür zu langsam, kann es kurze Aufnahmen an Saga schicken.')));
      var l = el('label', 'hk-avset-row'), sw = el('input', 'hk-switch'); sw.type = 'checkbox'; sw.setAttribute('role', 'switch');
      sw.id = 'hk-rd-' + did + '-hoeren'; sw.checked = !!d.an; l.htmlFor = sw.id;
      if (istEcho && d.an) { sw.disabled = true; sw.setAttribute('aria-describedby', sw.id + '-g'); }   // Echo: immer an (sonst scheitert jede Runde)
      l.appendChild(el('span', null, T('Spracherkennung über Saga'))); l.appendChild(sw); box.appendChild(l);
      sw.addEventListener('change', function () {
        sw.disabled = true; status(msg, '');
        if (sw.checked) bestaetigen(true); else put(false);
      });
      if (istEcho && d.an) { var gp = el('p', 'hk-hint', T('Immer an für einen Echo.')); gp.id = sw.id + '-g'; box.appendChild(gp); }
      if (d.an) box.appendChild(el('p', 'hk-hint', (istEcho && echoHinweis) || d.hinweis));   // Echo: Text ohne Tablet (echo_geraete._hinweis)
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

  // --- Stimme: lokal (Standard) oder ElevenLabs (3172; Schluessel, Voice-ID und Grenzen gelten fuers ganze Konto) ----------
  function grundText(code) {                          // Fehlercodes von saga/raum_stimme.py -> Satz fuer Menschen
    var t = {
      stimme_unbekannt: T('Stimme bei ElevenLabs nicht gefunden – in ElevenLabs unter „Meine Stimmen“ hinzufügen oder die Voice-ID prüfen.'),
      schluessel: T('ElevenLabs lehnt den Schlüssel ab – Schlüssel und seine Berechtigung für Sprachausgabe prüfen.'),
      kontingent: T('Das Kontingent bei ElevenLabs ist aufgebraucht.'),
      grenze: T('Deine Grenze pro Tag oder Monat ist erreicht.'),
      zeit: T('ElevenLabs hat nicht rechtzeitig geantwortet.'),
      anbieter: T('ElevenLabs hat einen Fehler gemeldet oder war nicht erreichbar.'),
      kein_schluessel: T('Es ist noch kein Schlüssel gespeichert.'),
      zu_viele: T('Zu viele Versuche – bitte kurz warten.')
    }[code];
    return t || T('Unbekannter Fehler ({code})', { code: String(code || '–') });
  }
  function stimme(box, did, istEcho) {
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    function render(dp, ko) {
      var e = ko.elevenlabs, z = e.zaehler, pre = 'hk-rd-' + did + '-st-';
      box.textContent = '';
      var sel = el('select', 'hk-in'); sel.id = pre + 'an';
      [['lokal', T('Lokal (Standard)')], ['elevenlabs', 'ElevenLabs']].forEach(function (x) { var op = el('option', null, x[1]); op.value = x[0]; sel.appendChild(op); });
      sel.value = istEcho ? 'elevenlabs' : dp.stimme;
      if (istEcho) { sel.disabled = true; sel.setAttribute('aria-describedby', pre + 'echo'); }   // wirkt beim Echo nicht (echo_ton liest nur das Konto)
      box.appendChild(field(T('Stimme'), sel));
      if (istEcho) {
        var eh = el('p', 'hk-hint', T('Ein Echo spricht immer mit der ElevenLabs-Stimme deines Kontos. Ohne Schlüssel kommt nur ein kurzer Hinweiston.')); eh.id = pre + 'echo'; box.appendChild(eh);
        box.appendChild(el('p', 'hk-hint', T('Antworten von Saga gehen als Text an ElevenLabs (Cloud-Dienst in den USA).')));
      } else box.appendChild(el('p', 'hk-hint', T('Antworten von Saga gehen dann als Text an ElevenLabs (Cloud-Dienst in den USA). Timer, Fehlersätze und „nicht verstanden“ spricht weiter die lokale Stimme. Sie springt auch ein, wenn ElevenLabs nicht erreichbar, zu langsam oder das Kontingent aufgebraucht ist.')));
      if (istEcho && !dp.bereit) box.appendChild(el('p', 'hk-rd-note hk-rd-warn', T('ElevenLabs ist noch nicht bereit: Es fehlt ein Schlüssel oder die Grenze ist erreicht. Bis dahin hört der Echo nur einen kurzen Hinweiston.')));
      else if (!istEcho && dp.stimme === 'elevenlabs' && !dp.bereit) box.appendChild(el('p', 'hk-rd-note hk-rd-warn', T('ElevenLabs ist noch nicht bereit: Es fehlt ein Schlüssel oder die Grenze ist erreicht. Bis dahin spricht die lokale Stimme.')));
      var key = el('input', 'hk-in'); key.type = 'password'; key.id = pre + 'key'; key.autocomplete = 'new-password'; key.maxLength = 200;
      key.placeholder = e.has_key ? T('gespeichert') : '';
      var voice = text(pre + 'voice', e.voice_standard ? '' : e.voice_id, 40);
      if (e.voice_standard) voice.placeholder = e.voice_id;
      var lt = el('input', 'hk-in'); lt.type = 'number'; lt.min = 0; lt.id = pre + 'lt'; lt.value = e.limit_tag || '';
      var lm = el('input', 'hk-in'); lm.type = 'number'; lm.min = 0; lm.id = pre + 'lm'; lm.value = e.limit_monat || '';
      box.appendChild(field(T('ElevenLabs-Schlüssel (gilt für dein ganzes Konto)'), key));
      box.appendChild(field(T('Voice-ID (leer = allgemeine Standardstimme)'), voice));
      box.appendChild(field(T('Grenze pro Tag (Zeichen, leer = keine)'), lt));
      box.appendChild(field(T('Grenze pro Monat (Zeichen, leer = keine)'), lm));
      box.appendChild(el('p', 'hk-hint', T('Heute {tag} Zeichen · Monat {monat} Zeichen', { tag: num(z.tag), monat: num(z.monat) })));
      // letzter Erfolg / letzter Fehler der Cloud-Stimme (Server: raum.stimme_status), mit Uhrzeit und verstaendlichem Grund
      function zeit(sec) { return new Date(sec * 1000).toLocaleString(loc()); }
      if (e.letzter_erfolg) box.appendChild(el('p', 'hk-hint', T('Zuletzt erfolgreich: {zeit}', { zeit: zeit(e.letzter_erfolg) })));
      if (e.letzter_fehler) {
        var neuer = !e.letzter_erfolg || e.letzter_fehler.zeit >= e.letzter_erfolg;
        box.appendChild(el('p', neuer ? 'hk-rd-note hk-rd-warn' : 'hk-hint',
          T('Letzter Fehler ({zeit}): {text}', { zeit: zeit(e.letzter_fehler.zeit), text: grundText(e.letzter_fehler.code) })));
      }
      var act = actions(), sv = saveBtn(); act.appendChild(sv);
      var del = el('button', 'btn', T('Schlüssel löschen')); del.type = 'button'; del.disabled = !e.has_key; act.appendChild(del);
      var tst = el('button', 'btn', T('Stimme testen')); tst.type = 'button'; tst.disabled = !e.has_key; act.appendChild(tst);
      box.appendChild(act); box.appendChild(msg);
      // Stimme testen: holt einen kurzen Satz ueber Saga (nichts wird abgespielt) und zeigt Erfolg oder Grund
      tst.addEventListener('click', function () {
        tst.disabled = true; status(msg, T('Teste die Stimme …'));
        api('POST', '/api/settings/raum/stimme/test', {}).then(function (r) {
          var txt = r.ok ? T('Die Stimme funktioniert – erster Ton nach {ms} ms.', { ms: num(r.ms) }) : grundText(r.fehler);
          return laden(false).then(function () { status(msg, txt, r.ok ? 'ok' : 'err'); });
        }, function (er) { tst.disabled = false; status(msg, er && er.data && er.data.fehler ? grundText(er.data.fehler) : errText(er), 'err'); });
      });
      function lim(i) { var v = i.value.trim(); return v === '' ? null : parseInt(v, 10); }
      function laden(sagen) {
        return Promise.all([api('GET', '/api/settings/raum/' + did + '/stimme'), api('GET', '/api/settings/raum/stimme')]).then(function (r) {
          render(r[0], r[1]); if (sagen) status(msg, T('✓ Gespeichert'), 'ok');
        });
      }
      sv.addEventListener('click', function () {
        var b = { voice_id: voice.value.trim(), limit_tag: lim(lt), limit_monat: lim(lm) };
        if (key.value.trim()) b.api_key = key.value.trim();
        sv.disabled = true; status(msg, '');
        api('PUT', '/api/settings/raum/stimme', b).then(function () {
          return istEcho ? null : api('PUT', '/api/settings/raum/' + did + '/stimme', { stimme: sel.value });
        }).then(function () { return laden(true); }, function (er) { sv.disabled = false; status(msg, errText(er), 'err'); });
      });
      del.addEventListener('click', function () {
        del.disabled = true; status(msg, '');
        api('PUT', '/api/settings/raum/stimme', { api_key: '' }).then(function () { return laden(true); },
          function (er) { del.disabled = false; status(msg, errText(er), 'err'); });
      });
    }
    box.textContent = T('Lädt …');
    Promise.all([api('GET', '/api/settings/raum/' + did + '/stimme'), api('GET', '/api/settings/raum/stimme')]).then(function (r) { render(r[0], r[1]); },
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
      // 3128: optionale Adresse des Music-Assistant-Stream-Servers (fuer Displays als eigener Lautsprecher)
      var ma = text('hk-rd-ha-ma', d.ma_url || '', 300, 'http://192.0.2.10:8097');
      ma.spellcheck = false; ma.inputMode = 'url';
      if (d.darf) {
        box.appendChild(field(T('Adresse'), url));
        box.appendChild(field(T('Token'), tok));
        box.appendChild(pflicht);
        box.appendChild(el('p', 'hk-hint', T('Token anlegen: in Home Assistant unten links auf deinen Namen › Sicherheit › Langlebige Zugriffstokens. Interne Adressen muss der Admin einmal freigeben.')));
        box.appendChild(field(T('Music-Assistant-Adresse (optional)'), ma));
        box.appendChild(el('p', 'hk-hint', T('Nur für Displays, die als eigener Lautsprecher in Music Assistant erscheinen: Adresse des Stream-Servers von Music Assistant, meist http://<Home-Assistant-Rechner>:8097. Saga holt Musik nur von dieser Adresse und von Home Assistant.')));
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
        if (ma.value.trim() !== (d.ma_url || '')) b.ma_url = ma.value.trim();
        if (!d.url && !b.url && b.ma_url === undefined) { status(msg, T('Bitte eine Adresse eintragen.'), 'err'); url.focus(); return; }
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

  // --- Layout (3027): Raster 4 x 3 des Ruhezustands -------------------------------------------------------------------
  // Vorschau im Seitenverhaeltnis 3:2, Kacheln rasten ein. Bedienung: Ziehen mit Maus/Stift sofort, am Handy nach langem
  // Druck (sonst scrollt die Seite); ohne Ziehen: Kachel waehlen (Klick/Tab), dann Pfeil-Knoepfe oder Pfeiltasten, Groesse,
  // Entfernen. Stoesst eine Kachel beim Schieben an genau eine gleich breite (bzw. gleich hohe) Nachbarin, tauschen beide
  // die Reihenfolge - sonst liesse sich das volle Standard-Raster ohne Maus nicht umordnen. Pruefung und Standard: Server
  // (saga/raum_layout.py, GET liefert typen und standard_kacheln); hier nur dieselben Regeln fuer die Anzeige.
  function layoutName(typ) {
    return { uhr: T('Uhr und Datum'), termine: T('Termine'), liste: T('Listen'), zuhause: T('Zuhause'), timer: T('Timer'),
             zuletzt: T('Zuletzt gesagt') }[typ] || typ;
  }
  var LANG_DRUCK_MS = 450;
  function layoutEditor(box, did) {
    var SP = 4, ZE = 3, typen = {}, std = [], k = [], sel = -1, drag = null, pre = 'hk-rl-' + did + '-';
    var grid, palette, steuer, msg, ansage, sv;
    function kopie(a) { return a.map(function (x) { return { typ: x.typ, x: x.x, y: x.y, w: x.w, h: x.h }; }); }
    function groesse(x) { return x.w + ' × ' + x.h; }
    function frei(x, y, w, h, ohne) {
      if (x < 0 || y < 0 || x + w > SP || y + h > ZE) return false;
      return !k.some(function (o, i) { return i !== ohne && x < o.x + o.w && o.x < x + w && y < o.y + o.h && o.y < y + h; });
    }
    function sag(t) { ansage.textContent = ''; setTimeout(function () { ansage.textContent = t; }, 30); }
    function ort(x) { return T('{name}: Spalte {x}, Zeile {y}, {w} × {h} Felder', { name: layoutName(x.typ), x: x.x + 1, y: x.y + 1, w: x.w, h: x.h }); }
    function geaendert() { status(msg, T('Noch nicht gespeichert.')); }
    function platz(typ) {                       // erste freie Stelle (Zeile fuer Zeile) fuer die Standardgroesse, sonst kleiner
      var s = std.filter(function (x) { return x.typ === typ; })[0];
      var gs = (typen[typ] || []).slice().sort(function (a, b) { return a[0] * a[1] - b[0] * b[1]; });
      if (s) gs.unshift([s.w, s.h]);
      for (var g = 0; g < gs.length; g++)
        for (var y = 0; y < ZE; y++) for (var x = 0; x < SP; x++) if (frei(x, y, gs[g][0], gs[g][1], -1)) return { typ: typ, x: x, y: y, w: gs[g][0], h: gs[g][1] };
      return null;
    }
    function hinzu(typ, fokus) {
      var n = platz(typ);
      if (!n) { status(msg, T('Kein freier Platz. Verkleinere oder entferne erst eine Kachel.'), 'err'); return; }
      k.push(n); sel = k.length - 1; geaendert(); render(fokus); sag(T('Hinzugefügt.') + ' ' + ort(n));
    }
    function bewegen(i, dx, dy) {
      var a = k[i], nx = a.x + dx, ny = a.y + dy;
      if (nx < 0 || ny < 0 || nx + a.w > SP || ny + a.h > ZE) { sag(T('Rand erreicht.')); return; }
      if (frei(nx, ny, a.w, a.h, i)) { a.x = nx; a.y = ny; }
      else {
        var hit = k.filter(function (o, j) { return j !== i && nx < o.x + o.w && o.x < nx + a.w && ny < o.y + o.h && o.y < ny + a.h; }), b = hit[0];
        var ok = false;
        if (hit.length === 1 && dy && b.x === a.x && b.w === a.w) {
          if (dy > 0 && b.y === a.y + a.h) { b.y = a.y; a.y = a.y + b.h; ok = true; }
          else if (dy < 0 && b.y + b.h === a.y) { a.y = b.y; b.y = a.y + a.h; ok = true; }
        }
        if (hit.length === 1 && dx && b.y === a.y && b.h === a.h) {
          if (dx > 0 && b.x === a.x + a.w) { b.x = a.x; a.x = a.x + b.w; ok = true; }
          else if (dx < 0 && b.x + b.w === a.x) { a.x = b.x; b.x = a.x + a.w; ok = true; }
        }
        if (!ok) { sag(T('Dort ist kein Platz.')); return; }
      }
      geaendert(); render(true); sag(ort(a));
    }
    function neueGroesse(i, w, h) {
      var a = k[i];
      for (var y = Math.min(a.y, ZE - h); y >= 0; y--)
        for (var x = Math.min(a.x, SP - w); x >= 0; x--)
          if (frei(x, y, w, h, i)) { a.x = x; a.y = y; a.w = w; a.h = h; geaendert(); render(); sag(ort(a)); return true; }
      render(); status(msg, T('Kein Platz für diese Größe.'), 'err'); return false;
    }
    function entfernen(i) {
      var a = k.splice(i, 1)[0]; sel = -1; geaendert(); render(); sag(T('{name} entfernt.', { name: layoutName(a.typ) }));
      var b = palette.querySelector('[data-typ="' + a.typ + '"]'); if (b) b.focus();
    }

    // Ziehen: Pointer-Ereignisse fuer Maus, Stift und Finger; Ziel = Feld unter dem Zeiger minus Griffversatz in der Kachel
    function zelle(ev) {
      var r = grid.getBoundingClientRect();
      return { x: Math.floor((ev.clientX - r.left) / r.width * SP), y: Math.floor((ev.clientY - r.top) / r.height * ZE),
               drin: ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom };
    }
    function ziel(ev) {
      var z = zelle(ev), d = drag;
      var x = Math.max(0, Math.min(SP - d.w, z.x - d.gx)), y = Math.max(0, Math.min(ZE - d.h, z.y - d.gy));
      return { x: x, y: y, drin: z.drin, ok: z.drin && frei(x, y, d.w, d.h, d.i) };
    }
    // Nach dem langen Druck darf der Finger nicht mehr die Seite scrollen. Der Abfang muss schon beim Aufsetzen am Ziel
    // haengen (nicht passiv), sonst sind die touchmove-Ereignisse nicht mehr abbrechbar - deshalb fest an Raster und Bausteinen.
    function blockTouch(e) { if (drag && drag.aktiv && e.cancelable) e.preventDefault(); }
    function ziehStart(ev, i, typ, w, h, quelle) {
      if (drag || (ev.button !== undefined && ev.button !== 0)) return;
      var gx = 0, gy = 0;
      if (i >= 0) { var z = zelle(ev); gx = Math.max(0, Math.min(w - 1, z.x - k[i].x)); gy = Math.max(0, Math.min(h - 1, z.y - k[i].y)); }
      drag = { i: i, typ: typ, w: w, h: h, gx: gx, gy: gy, x0: ev.clientX, y0: ev.clientY, aktiv: false, quelle: quelle, id: ev.pointerId,
               touch: ev.pointerType === 'touch', timer: 0 };
      if (drag.touch) drag.timer = setTimeout(function () { if (drag && !drag.aktiv) aktivieren(ev); }, LANG_DRUCK_MS);
      document.addEventListener('pointermove', ziehen); document.addEventListener('pointerup', ziehEnde);
      document.addEventListener('pointercancel', ziehAbbruch);
    }
    function aktivieren(ev) {
      var d = drag; d.aktiv = true;
      try { d.quelle.setPointerCapture(d.id); } catch (e) { /* egal */ }
      d.quelle.classList.add('hk-rl-zieht'); grid.classList.add('hk-rl-ziel-an');
      d.geist = el('div', 'hk-rl-geist', layoutName(d.typ)); d.geist.setAttribute('aria-hidden', 'true'); document.body.appendChild(d.geist);
      d.mark = el('div', 'hk-rl-mark'); grid.appendChild(d.mark);
      if (navigator.vibrate && d.touch) try { navigator.vibrate(15); } catch (e) { /* egal */ }
      folgen(ev);
    }
    function folgen(ev) {
      var d = drag, t = ziel(ev);
      d.geist.style.left = ev.clientX + 'px'; d.geist.style.top = ev.clientY + 'px';
      d.mark.style.gridColumn = (t.x + 1) + ' / span ' + d.w; d.mark.style.gridRow = (t.y + 1) + ' / span ' + d.h;
      d.mark.hidden = !t.drin; d.mark.classList.toggle('bad', !t.ok);
    }
    function ziehen(ev) {
      var d = drag; if (!d || ev.pointerId !== d.id) return;
      var weit = Math.abs(ev.clientX - d.x0) + Math.abs(ev.clientY - d.y0);
      if (!d.aktiv) {
        if (d.touch) { if (weit > 10) aufraeumen(); return; }     // Finger bewegt sich vor dem langen Druck: Seite scrollt
        if (weit < 5) return;
        aktivieren(ev); return;
      }
      ev.preventDefault(); folgen(ev);
    }
    function aufraeumen() {
      var d = drag; drag = null; if (!d) return null;
      clearTimeout(d.timer);
      document.removeEventListener('pointermove', ziehen); document.removeEventListener('pointerup', ziehEnde);
      document.removeEventListener('pointercancel', ziehAbbruch);
      if (d.geist) d.geist.remove();
      if (d.mark) d.mark.remove();
      d.quelle.classList.remove('hk-rl-zieht'); grid.classList.remove('hk-rl-ziel-an');
      return d;
    }
    function ziehAbbruch() { aufraeumen(); }
    function ziehEnde(ev) {
      var d = drag; if (!d || ev.pointerId !== d.id) return;
      if (!d.aktiv) { aufraeumen(); return; }                    // nur angetippt: der click waehlt aus bzw. fuegt hinzu
      var t = ziel(ev); aufraeumen();
      d.quelle.dataset.gezogen = '1'; setTimeout(function () { delete d.quelle.dataset.gezogen; }, 0);
      if (!t.drin) { if (d.i >= 0) sag(T('Nicht verschoben.')); return; }
      if (!t.ok) { status(msg, T('Dort ist kein Platz.'), 'err'); sag(T('Dort ist kein Platz.')); return; }
      if (d.i >= 0) { k[d.i].x = t.x; k[d.i].y = t.y; sel = d.i; }
      else { k.push({ typ: d.typ, x: t.x, y: t.y, w: d.w, h: d.h }); sel = k.length - 1; }
      geaendert(); render(true); sag(ort(k[sel]));
    }

    function render(fokus) {
      grid.querySelectorAll('.hk-rl-tile').forEach(function (x) { x.remove(); });
      k.forEach(function (x, i) {
        var b = el('button', 'hk-rl-tile hk-rl-' + x.typ); b.type = 'button'; b.id = pre + x.typ; b.dataset.typ = x.typ;
        b.style.gridColumn = (x.x + 1) + ' / span ' + x.w; b.style.gridRow = (x.y + 1) + ' / span ' + x.h;
        b.appendChild(el('span', 'hk-rl-name', layoutName(x.typ))); b.appendChild(el('span', 'hk-rl-gr', groesse(x)));
        b.setAttribute('aria-pressed', i === sel ? 'true' : 'false');
        b.setAttribute('aria-label', ort(x));
        b.addEventListener('pointerdown', function (ev) { ziehStart(ev, i, x.typ, x.w, x.h, b); });
        b.addEventListener('click', function () { if (b.dataset.gezogen) return; sel = i === sel ? -1 : i; render(true); });
        b.addEventListener('keydown', function (ev) {
          var m = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key];
          if (m) { ev.preventDefault(); sel = i; bewegen(i, m[0], m[1]); }
          else if (ev.key === 'Delete' || ev.key === 'Backspace') { ev.preventDefault(); entfernen(i); }
        });
        b.addEventListener('contextmenu', function (ev) { if (drag) ev.preventDefault(); });   // langer Druck: kein Menue
        grid.appendChild(b);
      });
      // Bausteine: was noch nicht im Raster ist
      palette.textContent = '';
      Object.keys(typen).forEach(function (typ) {
        if (k.some(function (x) { return x.typ === typ; })) return;
        var b = el('button', 'btn hk-rl-baustein', '+ ' + layoutName(typ)); b.type = 'button'; b.dataset.typ = typ;
        b.setAttribute('aria-label', T('{name} hinzufügen', { name: layoutName(typ) }));
        var g = std.filter(function (x) { return x.typ === typ; })[0] || { w: typen[typ][0][0], h: typen[typ][0][1] };
        b.addEventListener('pointerdown', function (ev) { ziehStart(ev, -1, typ, g.w, g.h, b); });
        b.addEventListener('click', function () { if (b.dataset.gezogen) return; hinzu(typ, true); });
        b.addEventListener('contextmenu', function (ev) { if (drag) ev.preventDefault(); });
        palette.appendChild(b);
      });
      if (!palette.childNodes.length) palette.appendChild(el('span', 'hk-hint', T('Alle Bausteine sind im Raster.')));
      // Steuerung der gewaehlten Kachel
      steuer.textContent = '';
      var a = k[sel];
      if (!a) { steuer.appendChild(el('p', 'hk-hint', T('Wähle eine Kachel, um sie zu verschieben, ihre Größe zu ändern oder sie zu entfernen.'))); }
      else {
        steuer.appendChild(el('p', 'hk-rl-sel', T('Ausgewählt: {name}', { name: layoutName(a.typ) })));
        var pf = el('div', 'hk-rl-pfeile'); pf.setAttribute('role', 'group'); pf.setAttribute('aria-label', T('Verschieben'));
        [['←', T('Nach links'), -1, 0, 'l'], ['→', T('Nach rechts'), 1, 0, 'r'], ['↑', T('Nach oben'), 0, -1, 'o'], ['↓', T('Nach unten'), 0, 1, 'u']].forEach(function (p) {
          var b = el('button', 'btn hk-rl-pfeil', p[0]); b.type = 'button'; b.setAttribute('aria-label', p[1]); b.title = p[1]; b.id = pre + 'pfeil-' + p[4];
          b.addEventListener('click', function () { bewegen(sel, p[2], p[3]); var q = document.getElementById(pre + 'pfeil-' + p[4]); if (q) q.focus(); });
          pf.appendChild(b);
        });
        steuer.appendChild(pf);
        var gs = el('select', 'hk-in hk-rl-gs'); gs.id = pre + 'groesse';
        typen[a.typ].forEach(function (g) { var o = el('option', null, g[0] + ' × ' + g[1]); o.value = g[0] + 'x' + g[1]; gs.appendChild(o); });
        gs.value = a.w + 'x' + a.h;
        gs.addEventListener('change', function () { var v = gs.value.split('x'); neueGroesse(sel, +v[0], +v[1]); var n = document.getElementById(pre + 'groesse'); if (n) n.focus(); });
        steuer.appendChild(field(T('Größe (Breite × Höhe in Feldern)'), gs));
        var rm = el('button', 'btn btn-danger', T('Entfernen')); rm.type = 'button';
        rm.addEventListener('click', function () { entfernen(sel); });
        var ra = actions(); ra.appendChild(rm); steuer.appendChild(ra);
      }
      if (fokus && a && !steuer.contains(document.activeElement)) { var t = document.getElementById(pre + a.typ); if (t) t.focus(); }
    }

    box.textContent = T('Lädt …');
    api('GET', '/api/settings/raum/' + did + '/layout').then(function (d) {
      box.textContent = '';
      SP = d.layout.spalten; ZE = d.layout.zeilen; typen = d.typen; std = d.standard_kacheln; k = kopie(d.layout.kacheln);
      box.appendChild(el('p', 'hk-hint', T('So ordnet das Display seinen Ruhezustand an. Ziehe Kacheln und Bausteine ins Raster (am Handy lange drücken) oder wähle eine Kachel und verschiebe sie mit den Pfeilen. Kacheln zeigen nur, was du diesem Display freigegeben hast.')));
      grid = el('div', 'hk-rl-grid'); grid.setAttribute('role', 'group');
      grid.setAttribute('aria-label', T('Vorschau des Displays, {x} × {y} Felder', { x: SP, y: ZE }));
      grid.style.gridTemplateColumns = 'repeat(' + SP + ', minmax(0, 1fr))'; grid.style.gridTemplateRows = 'repeat(' + ZE + ', minmax(0, 1fr))';
      for (var y = 0; y < ZE; y++) for (var x = 0; x < SP; x++) {
        var c = el('div', 'hk-rl-feld'); c.style.gridColumn = String(x + 1); c.style.gridRow = String(y + 1); c.setAttribute('aria-hidden', 'true'); grid.appendChild(c);
      }
      box.appendChild(grid);
      grid.addEventListener('touchmove', blockTouch, { passive: false });
      ansage = el('p', 'sr-only hk-rl-sr'); ansage.setAttribute('role', 'status'); ansage.setAttribute('aria-live', 'polite'); box.appendChild(ansage);
      steuer = el('div', 'hk-rl-steuer'); box.appendChild(steuer);
      box.appendChild(el('h5', null, T('Bausteine')));
      palette = el('div', 'hk-rl-palette'); box.appendChild(palette);
      palette.addEventListener('touchmove', blockTouch, { passive: false });
      box.appendChild(el('p', 'hk-hint', T('Hat das Display keine Home-Assistant-Freigaben, übernimmt eine Nachbarkachel die Fläche von „Zuhause“.')));
      var act = actions(); sv = saveBtn(); var rs = el('button', 'btn', T('Standard wiederherstellen')); rs.type = 'button';
      act.appendChild(sv); act.appendChild(rs); box.appendChild(act);
      msg = el('div', 'hk-status'); msg.setAttribute('role', 'status'); box.appendChild(msg);
      rs.addEventListener('click', function () { k = kopie(std); sel = -1; render(); status(msg, T('Standard eingesetzt. Noch nicht gespeichert.')); sag(T('Standard eingesetzt.')); });
      sv.addEventListener('click', function () {
        if (!k.length) { status(msg, T('Bitte mindestens eine Kachel ins Raster setzen.'), 'err'); return; }
        sv.disabled = true; status(msg, '');
        api('PUT', '/api/settings/raum/' + did + '/layout', { kacheln: kopie(k) }).then(function (x) {
          k = kopie(x.layout.kacheln); sel = -1; render(); sv.disabled = false;
          status(msg, T('✓ Gespeichert. Das Display übernimmt es in spätestens 30 Sekunden.'), 'ok');
        }, function (e) { sv.disabled = false; status(msg, errText(e), 'err'); });
      });
      if (d.layout.standard) status(msg, T('Das Display nutzt das Standard-Layout.'));
      render();
    }, function (e) { box.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // --- ein Display -----------------------------------------------------------------------------------------------------
  function card(dev, reload, first, echoD) {
    var istEcho = dev.art === 'echo' && !!window.HKEcho;                 // 3255: Echo-Dot am EchoMuse-Controller (static/echo.js)
    var echoInfo = istEcho && echoD ? (echoD.geraete || []).filter(function (x) { return x.id === dev.id; })[0] : null;
    var c = el('article', 'hk-rd-card'); c.setAttribute('aria-label', dev.name);
    var head = el('div', 'hk-rd-head'), tt = el('div', 'hk-rd-title'), h = el('h4', null, dev.name), pill = el('span', 'hk-rd-pill');
    tt.appendChild(h); head.appendChild(tt); head.appendChild(pill); c.appendChild(head);
    var meta = el('dl', 'hk-rd-meta');
    function row(k) { var w = el('div'); w.appendChild(el('dt', null, k)); var dd = el('dd'); w.appendChild(dd); meta.appendChild(w); return dd; }
    var ddRoom = row(T('Raum')), ddSeen = istEcho ? null : row(T('Zuletzt gesehen')), ddVer = row(istEcho ? T('Gerät') : T('App-Version'));
    var ddAnruf = dev.anruf ? row(T('Anrufe')) : null;                   // 3490: nur Displays mit Anruf-Schluesseln (aeltere melden keine)
    c.appendChild(meta);
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    var act = actions(), lock = el('button', 'btn'), un = el('button', 'btn btn-danger', istEcho ? T('Entfernen') : T('Entkoppeln'));
    lock.type = 'button'; un.type = 'button'; act.appendChild(lock); act.appendChild(un); c.appendChild(act);
    var lockHint = istEcho ? el('p', 'hk-hint') : null;
    if (lockHint) c.appendChild(lockHint);
    c.appendChild(msg);
    function paint() {
      h.textContent = dev.name; c.setAttribute('aria-label', dev.name);
      ddRoom.textContent = dev.raum || '–'; if (ddSeen) ddSeen.textContent = when(dev.last_seen);
      ddVer.textContent = istEcho ? 'Echo-Dot' : (dev.app_version || '–');
      pill.textContent = dev.gesperrt ? T('Gesperrt') : T('Aktiv'); pill.className = 'hk-rd-pill ' + (dev.gesperrt ? 'off' : 'on');
      lock.textContent = dev.gesperrt ? T('Entsperren') : T('Sperren');
      if (lockHint) lockHint.textContent = dev.gesperrt ? T('Gesperrt: Der Echo beantwortet keine Fragen mehr (nur ein kurzer Hinweiston), bis du ihn entsperrst.') : T('Sperren: Der Echo beantwortet dann keine Fragen mehr, bis du ihn entsperrst.');
      if (ddAnruf) {
        ddAnruf.textContent = dev.anruf === 'bestaetigt' ? T('Für Anrufe bestätigt')
          : dev.anruf === 'neu' ? T('Konto-Schlüssel geändert – neu bestätigen') : T('Bestätigung offen – QR-Code am Display scannen');
        ddAnruf.className = 'hk-rd-anruf ' + (dev.anruf === 'bestaetigt' ? 'ok' : 'warn');
      }
      pill.title = dev.gesperrt && dev.sperrgrund === 'abgemeldet' ? T('Gesperrt, weil alle Anmeldungen deines Kontos widerrufen wurden.') : '';
    }
    paint();
    lock.addEventListener('click', function () {
      lock.disabled = true; status(msg, '');
      api('POST', '/api/settings/raum/' + dev.id + (dev.gesperrt ? '/entsperren' : '/sperren')).then(function () { reload(); },
        function (e) { lock.disabled = false; status(msg, errText(e), 'err'); });
    });
    un.addEventListener('click', function () {
      if (istEcho) {
        window.HKEcho.entfernen(dev).then(function (weg) { if (weg) reload(); }, function (e) { status(msg, errText(e), 'err'); });
        return;
      }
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
      b.appendChild(el('p', 'hk-hint', istEcho ? T('Nur nötig bei mehreren Geräten im selben Raum.') : T('Nur nötig bei mehreren Displays im selben Raum.')));
      rmI.addEventListener('input', function () { nmI.placeholder = rmI.value.trim(); });
      var a2 = actions(), sv = saveBtn(); a2.appendChild(sv); b.appendChild(a2); b.appendChild(m2);
      sv.addEventListener('click', function () {
        if (!rmI.value.trim() && !nmI.value.trim()) { status(m2, T('Bitte einen Raum angeben.'), 'err'); rmI.focus(); return; }
        sv.disabled = true; status(m2, '');
        api('PATCH', (istEcho ? '/api/settings/echo/' : '/api/settings/raum/') + dev.id, { name: nmI.value, raum: rmI.value }).then(function (x) {
          dev = istEcho ? Object.assign(dev, { name: x.name, raum: x.raum }) : x; paint(); nmI.value = eigen(x); rmI.value = x.raum; nmI.placeholder = x.raum || ''; sv.disabled = false; status(m2, T('✓ Gespeichert'), 'ok');
        }, function (e) { sv.disabled = false; status(m2, errText(e), 'err'); });
      });
    });
    var fr = block(T('Freigaben'), first, function (b) { freigaben(b, dev.id, istEcho); });
    var as = block(T('Assistent'), false, function (b) { assistent(b, dev.id, istEcho); });
    var ho = block(T('Spracherkennung'), false, function (b) { hoeren(b, dev.id, istEcho, echoD && echoD.hinweis); });
    var sti = block(T('Stimme'), false, function (b) { stimme(b, dev.id, istEcho); });
    var ha = block('Home Assistant', false, function (b) { haDisplay(b, dev.id, istEcho); });
    var ly = block(T('Layout'), false, function (b) { layoutEditor(b, dev.id); });
    var ec = istEcho ? block('Echo', false, function (b) { window.HKEcho.karte(b, dev.id, echoInfo, echoD, reload); }) : null;
    (istEcho ? [ec, fr, as, ho, nm, sti, ha] : [fr, as, ho, nm, sti, ha, ly]).forEach(function (x) { c.appendChild(x.el); });
    return c;
  }

  function section(body, drop) {
    var sec = el('section', 'hk-set hk-set-raumdisplay'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Raumdisplays')));
    sec.appendChild(el('p', 'hk-hint', T('Raumdisplays sind Tablets in der Wohnung, z. B. in der Küche: Sie zeigen Listen und Termine und hören auf ein Aktivierungswort. Hier legst du fest, was jedes Display sehen und tun darf.')));
    var note = el('p', 'hk-rd-note', T('Notizen, Datenbanken, Chats und Gedächtnis sind für Displays grundsätzlich nicht freigebbar. Ausnahmen sind nur Listen: Datenbanken, die als Aufgabenquelle eingerichtet sind, und einzelne Seiten mit Checklisten (ohne ihre Unterseiten). Gedächtnis und Ich-Kern bleiben immer gesperrt.'));
    sec.appendChild(note);
    // 2969: Datenschutz-Hinweis, aufklappbar; jede Aussage ist am Code geprueft (raum_hoeren, raum_ki, raum_schnell)
    var dp = el('details', 'hk-rd-note hk-rd-privat'), dps = el('summary', null, T('Was passiert mit dem Gesagten?'));
    dp.appendChild(dps);
    [T('Ton: Die Sprache wird auf dem Display erkannt, die Aufnahme bleibt dort. Nur wenn du „Spracherkennung über Saga“ einschaltest, geht sie an Saga und von dort an den Diktat-Dienst des Admins. Saga verarbeitet sie nur im Speicher.'),
     T('Text: Der erkannte Text geht an Saga. Ist die Raumdisplay-KI aktiv, geht er an Anthropic (Claude), zusammen mit dem laufenden Gespräch (es endet nach 90 Sekunden Pause), dem Raum, den Namen der Freigaben dieses Displays und, soweit zur Antwort nötig, Inhalten der freigegebenen Listen und Kalender sowie Werten aus Home Assistant. Einfache deutsche Sätze wie „Setz Milch auf die Einkaufsliste“ beantwortet Saga selbst.'),
     T('Gespeichert wird nur, was du verlangst: Listeneinträge, Abhaken, Home-Assistant-Aktionen und ein Wechsel des Erscheinungsbilds. Der Text selbst steht weder in der Datenbank noch im Log; Saga zählt nur Anfragen und Tokens (bei der Spracherkennung über Saga auch die Länge der Aufnahmen).'),
     T('Wie lange Anthropic Eingaben aufbewahrt, regeln dessen Bedingungen und dein Konto dort.')
    ].forEach(function (x) { dp.appendChild(el('p', null, x)); });
    sec.appendChild(dp);
    var box = el('div', 'hk-rd'); sec.appendChild(box);
    var gen = 0;
    function load() {
      var my = ++gen;
      return Promise.all([api('GET', '/api/settings/raum'), window.HKEcho ? window.HKEcho.laden() : null]).then(function (r) {
        var d = r[0], echoD = r[1];
        if (my !== gen) return;
        if (!d.displays.length && !d.darf_koppeln) { sec.hidden = true; sec.classList.add('hk-set-off'); if (drop) drop('raumdisplay'); return; }
        box.textContent = '';
        if (!d.darf_koppeln) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Raumdisplays sind für dein Konto gerade nicht freigegeben (Admin). Die gekoppelten Displays arbeiten erst wieder, wenn er sie freigibt.')));
        if (window.HKEcho) window.HKEcho.banner(box, echoD);                  // Controller nicht erreichbar: einmal oben statt je Karte
        d.displays.forEach(function (x, i) { box.appendChild(card(x, load, i === 0, echoD)); });
        if (window.HKEcho) window.HKEcho.wartend(box, echoD, load);          // 3255: wartende Echo-Dots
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
