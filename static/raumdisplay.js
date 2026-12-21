// Saga 2.6 (Bugs-DB 2958), neu geordnet in 3682 (UI-Rework 3/5): Einstellungen > Raumdisplays - die Displays des Kontos
// (Tablets und Echo-Dots in der Wohnung).
// Aufbau: Uebersicht (ein Eintrag je Geraet mit Status, "Darf: ...", Einrichten/Sperren/Entkoppeln; darunter "Gilt fuer alle
// Displays": Sprachassistent, Stimme (ElevenLabs), Home Assistant, Datenschutz) und je Display eine Unteransicht mit Brotkrumen
// und vier Reitern: Freigaben, Assistent & Sprache, Layout, Name & Raum (Echo-Dot: ohne Layout, dafuer "Echo").
// Speichern: Schalter und Auswahlen mit eigener Schnittstelle (je ein Wert) wirken sofort; Textfelder, Freigaben (Listen,
// Kalender, Home-Assistant-Geraete), Helligkeit und das Layout sammeln sich im Speicherbalken (ein PUT/PATCH je Teil).
// Der Verlauf des Browsers bleibt unberuehrt (kein Eintrag je Display): zurueck zur Uebersicht fuehrt die Brotkrume.
// APIs: GET /api/settings/raum, PATCH/DELETE /api/settings/raum/{id}, POST .../{id}/sperren|entsperren,
// GET/PUT .../{id}/freigaben|assistent|sprache|hoeren|stimme (3172, saga/raum_stimme.py; Konto: /api/settings/raum/stimme)|layout (saga/raum*.py; layout 3027: Editor layoutEditor, saga/raum_layout.py), GET /api/settings/raum/ki und PUT/DELETE
// /api/settings/raum/ki/schluessel (2963: Verbrauch, eigener Schluessel - nur schreibbar, saga/raum_konto.py; 3076: POST
// /api/settings/raum/ki/hinweis fuer den einmaligen Praxis-Hinweis), /api/settings/ha
// und /api/settings/raum/{id}/ha (2960: Home Assistant, saga/raum_ha.py). Koppeln: der vorhandene Weg /raum/koppeln
// (saga/raum_koppeln.py, static/raum_koppeln.js) - das Display zeigt den QR-Code, hier steht nur der Link.
// static/settings.js ruft HKRaum.section(body, drop) auf; drop(k) nimmt den Eintrag aus der Navigation, wenn es hier nichts
// zu tun gibt (Raumdisplays fuers Konto aus und keins gekoppelt). Alle Texte per textContent. Bausteine: static/settings-page.css
// (.es-card, .es-row, .es-tag, .es-savebar), eigene Ergaenzungen mit Praefix rds- in static/raumdisplay-settings.css.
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
  function actions() { return el('div', 'hk-actions hk-rd-act'); }
  function saveBtn(label) { var b = el('button', 'btn btn-primary', label || T('Speichern')); b.type = 'button'; return b; }
  function btn(label, cls) { var b = el('button', 'btn' + (cls ? ' ' + cls : ''), label); b.type = 'button'; return b; }
  function num(n) { try { return Number(n || 0).toLocaleString(loc()); } catch (e) { return String(Number(n || 0)); } }

  // --- Bausteine: Karte, Zeile, Schalter, Etikett (Klassen aus settings-page.css, Ergaenzungen rds-) ---------------------
  function tag(kind, txt) { return el('span', 'es-tag es-tag-' + kind, txt); }
  function icon(name, px, cls) { return HK.iconBox ? HK.iconBox('i:' + name, cls || 'rds-ic', px || 18) : el('span', cls || 'rds-ic'); }
  function mkSwitch(id, on) {
    var s = el('input', 'hk-switch'); s.type = 'checkbox'; s.setAttribute('role', 'switch'); s.id = id; s.checked = !!on; return s;
  }
  function card(title, desc) {                      // Karte mit Titel (h4 ohne Klasse: erscheint in "Auf dieser Seite")
    var c = el('div', 'es-card rds-card'), h = el('div', 'es-card-h rds-ch');
    h.appendChild(el('h4', null, title)); c.appendChild(h);
    if (desc) c.appendChild(el('p', 'rds-cd', desc));
    return { el: c, head: h };
  }
  // Zeile: links Name und ein Satz, rechts das Bedienelement; Eingabefelder machen die Zeile zum label (Klick fokussiert)
  function row(name, desc, ctl) {
    var inl = ctl && /^(INPUT|SELECT|TEXTAREA)$/.test(ctl.tagName);
    var r = el(inl ? 'label' : 'div', 'es-row'), l = el('div', 'es-row-l'), n = el('div', 'es-row-n'); n.id = 'rds-n' + (++seq);
    if (name && name.nodeType) n.appendChild(name); else n.textContent = name;
    l.appendChild(n);
    if (desc) { var d = el('div', 'es-row-d', desc); d.id = 'rds-d' + (++seq); l.appendChild(d); if (ctl) ctl.setAttribute('aria-describedby', d.id); }
    r.appendChild(l);
    if (ctl) { ctl.setAttribute('aria-labelledby', n.id); r.appendChild(ctl); }
    return r;
  }
  function selectOf(id, opts, val) {
    var s = el('select', 'hk-in rds-ctl'); s.id = id;
    opts.forEach(function (x) { var o = el('option', null, x[1]); o.value = x[0]; s.appendChild(o); });
    s.value = val; return s;
  }
  // Sofort speichern: put(wert) liefert ein Promise; bei Fehler springt das Bedienelement zurueck und der Grund steht in der Meldung
  function sofort(ctl, get, set, put) {
    var last = get();
    ctl.addEventListener('change', function () {
      var v = get(); ctl.disabled = true;
      put(v).then(function () { last = v; ctl.disabled = false; HK.toast(T('✓ Gespeichert')); },
        function (e) { set(last); ctl.disabled = false; HK.toast(errText(e)); });
    });
  }
  function sofortSchalter(ctl, put) {
    sofort(ctl, function () { return ctl.checked; }, function (v) { ctl.checked = v; }, put);
  }

  // --- Freigaben: Listen, Checklisten-Seiten, Kalender (je Schalter) und Home Assistant (je Geraet ein Eintrag) -----------
  // Home Assistant je Display (2960): benannte Aktionen und Anzeigen aus der Anbindung des Kontos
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
  function tabFreigaben(p, V) {
    var did = V.dev.id, istEcho = V.istEcho;
    var d = null, ha = null, work = null, ents = null, entErr = '', haBase = '';
    var frei = el('div', 'rds-stack'), zu = el('div', 'rds-stack');
    function byId(id) { return (ents || []).filter(function (x) { return x.entity_id === id; })[0]; }

    // ---- Listen, Checklisten-Seiten, Kalender
    function auswahl(w) {                              // gewaehlte Kennungen der Schalter (data-kind) in Reihenfolge
      return Array.prototype.map.call(w.querySelectorAll('input[data-kind="' + w.dataset.kind + '"]:checked'), function (c) { return c.value; });
    }
    function freiSigs() {
      var l = frei.querySelectorAll('input[data-kind="listen"]:checked'), s = frei.querySelectorAll('input[data-kind="seiten"]:checked'),
          a = frei.querySelectorAll('input[data-kind="aufraeumen"]:checked'), k = frei.querySelectorAll('input[data-kind="kalender"]:checked');
      function v(n) { return Array.prototype.map.call(n, function (c) { return c.value; }).join(','); }
      return { listen: v(l) + '|' + v(s) + '|' + v(a), kalender: v(k) };
    }
    var base = { listen: '', kalender: '' };
    function freiCheck() {
      var now = freiSigs();
      if (now.listen !== base.listen) V.mark('listen', T('Listen'), saveListen); else V.clean('listen');
      if (now.kalender !== base.kalender) V.mark('kalender', T('Kalender'), saveKalender); else V.clean('kalender');
    }
    function ids(kind, numeric) {
      return Array.prototype.map.call(frei.querySelectorAll('input[data-kind="' + kind + '"]:checked'), function (c) { return numeric ? +c.value : c.value; });
    }
    function danach() { if (!V.has('listen') && !V.has('kalender')) renderFrei(); }
    function saveListen() {
      return api('PUT', '/api/settings/raum/' + did + '/freigaben', { listen: ids('listen', true), seiten: ids('seiten', true), aufraeumen: ids('aufraeumen', true) }).then(function (x) {
        d = x; base.listen = freiSigs().listen; V.clean('listen'); danach();
      });
    }
    function saveKalender() {
      return api('PUT', '/api/settings/raum/' + did + '/freigaben', { kalender: ids('kalender', false) }).then(function (x) {
        d = x; base.kalender = freiSigs().kalender; V.clean('kalender'); danach();
      });
    }
    function optRow(kind, id, name, sub, on, color) {
      var c = mkSwitch('rds-f-' + did + '-' + kind + '-' + id, on); c.value = id; c.dataset.kind = kind;
      var nm = name;
      if (color) { nm = el('span', 'rds-nm'); var dot = el('span', 'rds-dot'); dot.style.background = color; dot.setAttribute('aria-hidden', 'true'); nm.appendChild(dot); nm.appendChild(document.createTextNode(name)); }
      var r = row(nm, sub, c);
      c.addEventListener('change', freiCheck);
      return { row: r, input: c };
    }
    function renderFrei() {
      frei.textContent = '';
      var ls = d.auswahl.listen, ss = d.auswahl.seiten || [], ks = d.auswahl.kalender;
      var cl = card(T('Listen'), istEcho ? T('Der Echo nutzt die offenen Einträge und kann neue anlegen und abhaken. Zur Auswahl stehen deine Datenbanken, die als Aufgabenquelle eingerichtet sind (in der Datenbank: „Als Aufgabenquelle verwenden …“), auch geteilte.') : T('Das Display zeigt die offenen Einträge und kann neue anlegen und abhaken. Zur Auswahl stehen deine Datenbanken, die als Aufgabenquelle eingerichtet sind (in der Datenbank: „Als Aufgabenquelle verwenden …“), auch geteilte.'));
      if (!ls.length) cl.el.appendChild(el('p', 'rds-cd', T('Noch keine Datenbank als Aufgabenquelle eingerichtet.')));
      ls.forEach(function (x) {
        var sub = [];
        if (!x.eigene) sub.push(T('geteilt'));
        if (!x.bearbeiten) sub.push(T('nur lesen – Abhaken und Anlegen geht hier nicht'));
        cl.el.appendChild(optRow('listen', x.id, x.titel, sub.join(' · '), d.listen.indexOf(x.id) >= 0).row);
      });
      frei.appendChild(cl.el);
      // 3044: Seiten mit Checklisten (nur die Seite selbst, ohne Unterseiten)
      var cs = card(T('Checklisten-Seiten'), istEcho ? T('Der Echo nutzt die offenen Punkte nach Überschriften, hakt sie ab und legt neue unter „Sonstiges“ an. Zur Auswahl stehen Seiten mit Checklisten, die du bearbeiten darfst – nur die Seite selbst, keine Unterseiten.') : T('Das Display zeigt die offenen Punkte nach Überschriften, hakt sie ab und legt neue unter „Sonstiges“ an. Zur Auswahl stehen Seiten mit Checklisten, die du bearbeiten darfst – nur die Seite selbst, keine Unterseiten.'));
      if (!ss.length) cs.el.appendChild(el('p', 'rds-cd', T('Keine Seite mit Checkliste gefunden.')));
      var regel = d.aufraeumen_regel || { uhr: 5, frist_h: 8 };
      ss.forEach(function (x) {
        var sub = [];
        if (!x.eigene) sub.push(T('geteilt'));
        if (!x.bearbeiten) sub.push(T('gesperrt – Abhaken und Anlegen geht hier nicht'));
        var an = (d.seiten || []).indexOf(x.id) >= 0, o = optRow('seiten', x.id, x.titel, sub.join(' · '), an);
        cs.el.appendChild(o.row);
        if (!x.aufraeumen) return;                      // 3060: nur eigene Seiten (Schalter je Seite, Standard aus)
        var cb = mkSwitch('hk-rd-auf-' + did + '-' + x.id, an && (d.aufraeumen || []).indexOf(x.id) >= 0);
        cb.value = x.id; cb.dataset.kind = 'aufraeumen'; cb.disabled = !an;
        var ar = row(T('Abgehakte Punkte morgens aufräumen'), T('Abgehakte Punkte werden morgens um {uhr} Uhr nach „{ablage}“ verschoben (eine Unterseite), wenn sie seit mindestens {h} Stunden abgehakt sind. Offene Punkte und Überschriften bleiben stehen.',
          { uhr: regel.uhr, h: regel.frist_h, ablage: T('Aus {titel} entfernt', { titel: x.titel }) }), cb);
        ar.classList.add('rds-sub'); cs.el.appendChild(ar);
        cb.addEventListener('change', freiCheck);
        o.input.addEventListener('change', function () { cb.disabled = !o.input.checked; if (!o.input.checked) cb.checked = false; });
      });
      frei.appendChild(cs.el);
      var ck = card(T('Kalender'), istEcho ? T('Der Echo nennt die Termine der nächsten Tage – er kann nichts ändern. Alle, die in Hörweite sind, hören sie.') : T('Das Display zeigt die Termine der nächsten Tage – es kann nichts ändern. Alle, die vor dem Display stehen, sehen sie.'));
      if (!ks.length) ck.el.appendChild(el('p', 'rds-cd', T('Kein Kalender verbunden (Einstellungen › Kalender).')));
      ks.forEach(function (x) { ck.el.appendChild(optRow('kalender', x.id, x.name || T('Unbenannt'), x.zugang, d.kalender.indexOf(x.id) >= 0, x.farbe).row); });
      frei.appendChild(ck.el);
      var gone = d.nicht_verfuegbar.listen.length + (d.nicht_verfuegbar.seiten || []).length + d.nicht_verfuegbar.kalender.length;
      if (gone) frei.appendChild(el('p', 'hk-hint hk-rd-warn', T('{n} gespeicherte {n:Freigabe|Freigaben} gerade nicht verfügbar (Zugriff entzogen oder Kalender entfernt). Das Display sieht sie nicht; beim Speichern werden sie entfernt.', { n: gone })));
      var s0 = freiSigs(); base.listen = s0.listen; base.kalender = s0.kalender;
    }

    // ---- Home Assistant: je Geraet ein Eintrag; Bearbeiten klappt Name und erlaubte Aktionen auf
    function strip(a, mitDienst) { return a.map(function (x) { var o = { name: x.name, entity_id: x.entity_id }; if (x.id) o.id = x.id; if (mitDienst) { o.dienste = x.dienste || []; if (x.tor_ok && o.dienste.length) o.tor_ok = true; } return o; }); }
    function haSig() { return JSON.stringify([strip(work.aktionen, true), istEcho ? '' : strip(work.anzeigen, false)]); }
    function haCheck() { if (haSig() !== haBase) V.mark('ha', T('Zuhause'), saveHa); else V.clean('ha'); }
    function haKopie(x) { work = { aktionen: JSON.parse(JSON.stringify(x.ha_aktionen)), anzeigen: JSON.parse(JSON.stringify(x.ha_anzeigen)) }; haBase = haSig(); }
    function saveHa() {
      // Echo: Anzeigen sind ausgeblendet -> nicht mitschicken (der Server behaelt sie per ||; ein in HA geloeschter,
      // unsichtbarer Eintrag sperrt so auch nicht das Speichern der Aktionen)
      var hb = { ha_modus: 'saga', ha_aktionen: strip(work.aktionen, true) };
      if (!istEcho) hb.ha_anzeigen = strip(work.anzeigen, false);
      return api('PUT', '/api/settings/raum/' + did + '/ha', hb).then(function (x) {
        ha = x; haKopie(x); V.clean('ha'); renderHa();
      }, function (e) { throw e.data && e.data.entity_id ? new Error(errText(e) + ' (' + e.data.entity_id + ')') : e; });
    }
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
    // sensible Geraete (Fenster und Abdeckungen ohne Klasse, Schloesser, Alarm) ohne Vollzugriff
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
      det.appendChild(sum); det.open = true;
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
          haCheck();
        });
        l.appendChild(c); var t = el('span', 'hk-rd-opt-t'); t.appendChild(el('span', null, dienstName(a))); l.appendChild(t); g.appendChild(l);
      });
      if (!alle.length) g.appendChild(el('p', 'hk-hint', T('Geräteliste nicht geladen: {err}', { err: entErr || '–' })));
      det.appendChild(g);
      return det;
    }
    function haItems(c, items, mitDienst, max) {
      items.forEach(function (x, i) {
        var r = el('div', 'es-row rds-ha'), l = el('div', 'es-row-l'), n = el('div', 'es-row-n', x.name);
        var sub = el('div', 'es-row-d' + (mitDienst && !(x.dienste || []).length ? ' hk-rd-warn' : ''), x.entity_id + (mitDienst ? ' · ' + erlaubtText(x) : ''));
        l.appendChild(n); l.appendChild(sub); r.appendChild(l);
        var bt = el('div', 'rds-btns'), ed = btn(T('Bearbeiten')), rm = btn(T('Entfernen'), 'btn-danger');
        ed.setAttribute('aria-expanded', 'false'); bt.appendChild(ed); bt.appendChild(rm); r.appendChild(bt);
        var pn = el('div', 'rds-ha-edit'); pn.hidden = true; pn.id = 'rds-ha-e-' + did + '-' + (mitDienst ? 'a' : 'z') + i; ed.setAttribute('aria-controls', pn.id);
        var nI = text('hk-rd-ha-' + did + '-' + (mitDienst ? 'a' : 'z') + i, x.name, 60);
        var nl = el('label', 'hk-rd-ha-l', istEcho ? T('Name') : T('Name auf dem Display')); nl.htmlFor = nI.id;   // 3081: sichtbares Label statt nur aria-label
        nI.addEventListener('input', function () { x.name = nI.value; n.textContent = nI.value; haCheck(); });
        var nw = el('div', 'rds-ha-name'); nw.appendChild(nl); nw.appendChild(nI); pn.appendChild(nw);
        if (mitDienst) pn.appendChild(erweitert(x, i, sub));
        ed.addEventListener('click', function () {
          pn.hidden = !pn.hidden; ed.setAttribute('aria-expanded', pn.hidden ? 'false' : 'true');
          if (!pn.hidden) nI.focus();
        });
        rm.addEventListener('click', function () { items.splice(i, 1); haCheck(); renderHa(); });
        c.appendChild(r); c.appendChild(pn);
      });
      void max;
    }
    function haAdd(c, items, mitDienst, max) {
      if (!ents || items.length >= max) return null;
      var schon = items.map(function (x) { return x.entity_id; });
      var add = el('div', 'rds-ha-add'); add.hidden = true;
      var sel = entSelect(function (x) { return mitDienst ? x.aktionen.length && schon.indexOf(x.entity_id) < 0 : x.anzeige; });
      sel.setAttribute('aria-label', T('Gerät'));
      var nm = text('hk-rd-ha-' + did + (mitDienst ? '-na' : '-nz'), '', 60, istEcho ? T('Name') : T('Name auf dem Display'));
      nm.setAttribute('aria-label', istEcho ? T('Name') : T('Name auf dem Display'));
      var b = btn(T('Hinzufügen')), ab = btn(T('Abbrechen')), msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
      sel.addEventListener('change', function () {
        var e = byId(sel.value);
        if (e && !nm.value.trim()) nm.value = e.name.slice(0, 60);
      });
      b.addEventListener('click', function () {
        var e = byId(sel.value);
        if (!e) { status(msg, T('Bitte ein Gerät wählen.'), 'err'); sel.focus(); return; }
        if (!nm.value.trim()) { status(msg, T('Bitte einen Namen angeben.'), 'err'); nm.focus(); return; }
        var it = { name: nm.value.trim(), entity_id: e.entity_id };
        if (mitDienst) it.dienste = (e.standard || (e.sensibel ? [] : e.aktionen)).slice();
        items.push(it); haCheck(); renderHa();
      });
      ab.addEventListener('click', function () { add.hidden = true; });
      add.appendChild(sel); add.appendChild(nm); add.appendChild(b); add.appendChild(ab); add.appendChild(msg);
      return add;
    }
    function renderHa() {
      zu.textContent = '';
      var c = card(T('Zuhause'), istEcho ? T('Der Echo kann genau diese Aktionen per Sprache auslösen; fest gesperrt sind Schlösser, Alarmanlagen, Kameras, Skripte und Automationen, auch in Szenen und Gruppen; Tore, Türen und Fenster nur, wenn du sie unter „Erweitert“ bewusst anhakst. Einen harmlos benannten Schalter am Tor erkennt Saga nicht – die eigentliche Grenze ist ein eigener HA-Benutzer ohne Admin-Rechte.') : T('Das Display kann genau diese Aktionen auslösen – per Knopf oder Sprache; fest gesperrt sind Schlösser, Alarmanlagen, Kameras, Skripte und Automationen, auch in Szenen und Gruppen; Tore, Türen und Fenster nur, wenn du sie unter „Erweitert“ bewusst anhakst. Einen harmlos benannten Schalter am Tor erkennt Saga nicht – die eigentliche Grenze ist ein eigener HA-Benutzer ohne Admin-Rechte.'));
      c.head.appendChild(ha.eingerichtet && !entErr ? tag('ok', T('Verbunden')) : tag('warn', T('Nicht verbunden')));
      var el0 = c.el;
      if (!ha.eingerichtet) el0.appendChild(el('p', 'rds-cd hk-rd-warn', T('Richte zuerst die Verbindung zu Home Assistant ein (unten bei „Home Assistant“). Bis dahin wirken diese Freigaben nicht.')));
      else if (entErr) el0.appendChild(el('p', 'rds-cd hk-rd-warn', T('Geräteliste nicht geladen: {err}', { err: entErr })));
      // 3369: findet "Licht an" ohne Raumangabe hier Lichter? (Server: raum_ha.licht_hinweis, Text schon uebersetzt)
      if (ha.licht && ha.licht.text) {
        var lh = el('p', 'rds-cd hk-rd-licht' + (ha.licht.lage === 'ok' || ha.licht.lage === 'name' ? '' : ' hk-rd-warn'), ha.licht.text);
        lh.dataset.lage = ha.licht.lage; el0.appendChild(lh);
      }
      if (!work.aktionen.length) el0.appendChild(el('p', 'rds-cd', T('Noch nichts freigegeben.')));
      haItems(el0, work.aktionen, true, ha.grenzen.aktionen);
      var anz = null;
      if (!istEcho) {                                  // ein Echo hat keinen Bildschirm; gespeicherte Anzeigen bleiben beim Speichern erhalten
        el0.appendChild(el('h5', 'rds-sh', T('Anzeigen')));
        el0.appendChild(el('p', 'rds-cd', T('Werte, die das Display nur anzeigt, z. B. Temperatur oder Wetter. Alle, die vor dem Display stehen, sehen sie.')));
        if (!work.anzeigen.length) el0.appendChild(el('p', 'rds-cd', T('Noch nichts freigegeben.')));
        haItems(el0, work.anzeigen, false, ha.grenzen.anzeigen);
      }
      var f = el('div', 'es-card-f'), fh = el('span', 'es-card-fh', istEcho   // 3788: Echo-Wortlaut wie in den anderen Karten
        ? T('Der Echo kennt nur Geräte, die du hier freigibst. Fenster, Tore und Türen kann er erst steuern, wenn du es ausdrücklich erlaubst.')
        : T('Ein Display sieht nur Geräte, die du hier freigibst. Fenster, Tore und Türen dürfen zuerst nichts.'));
      f.appendChild(fh);
      var addA = haAdd(el0, work.aktionen, true, ha.grenzen.aktionen);
      if (!istEcho) anz = haAdd(el0, work.anzeigen, false, ha.grenzen.anzeigen);
      function zeig(a, b2) { return function () { [addA, anz].forEach(function (x) { if (x) x.hidden = true; }); a.hidden = false; var s = a.querySelector('select'); if (s) s.focus(); void b2; }; }
      if (addA) { var bf = btn(T('Gerät freigeben')); bf.addEventListener('click', zeig(addA)); f.appendChild(bf); el0.appendChild(addA); }
      if (anz) { var bw = btn(T('Wert anzeigen')); bw.addEventListener('click', zeig(anz)); f.appendChild(bw); el0.appendChild(anz); }
      el0.appendChild(f);
      zu.appendChild(el0);
    }

    p.textContent = T('Lädt …');
    Promise.all([api('GET', '/api/settings/raum/' + did + '/freigaben'), api('GET', '/api/settings/raum/' + did + '/ha')]).then(function (r) {
      d = r[0]; ha = r[1]; haKopie(ha);
      function fertig() { p.textContent = ''; p.appendChild(frei); p.appendChild(zu); renderFrei(); renderHa(); }
      if (!ha.eingerichtet) { fertig(); return; }
      api('GET', '/api/settings/ha/entitaeten').then(function (y) { ents = y.entitaeten; fertig(); },
        function (e) { entErr = errText(e); fertig(); });
    }, function (e) { p.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // --- Reiter Assistent & Sprache ---------------------------------------------------------------------------------------
  function tabAssistent(p, V) {
    var did = V.dev.id, istEcho = V.istEcho, pre = 'hk-rd-' + did + '-';
    p.textContent = T('Lädt …');
    var gets = [api('GET', '/api/settings/raum/' + did + '/assistent'), api('GET', '/api/settings/raum/' + did + '/sprache')];
    if (!istEcho) gets.push(api('GET', '/api/settings/raum/' + did + '/theme'), api('GET', '/api/settings/raum/' + did + '/folgemodus'), api('GET', '/api/settings/raum/' + did + '/erledigt'),
      api('GET', '/api/settings/raum/' + did + '/ruhig'), api('GET', '/api/settings/raum/' + did + '/helligkeit'));
    gets.push(api('GET', '/api/settings/raum/' + did + '/ducking'), api('GET', '/api/settings/raum/' + did + '/ducking_pause'),
      api('GET', '/api/settings/raum/' + did + '/stimme'), api('GET', '/api/settings/raum/stimme'));
    Promise.all(gets).then(function (r) {
      var a = r[0], s = r[1], th = null, fm = null, er = null, ru = null, he = null, i = 2;
      if (!istEcho) { th = r[i++]; fm = r[i++]; er = r[i++]; ru = r[i++]; he = r[i++]; }
      var du = r[i++], dp = r[i++], st = r[i++], ko = r[i++];
      p.textContent = '';
      var stack = el('div', 'rds-stack'); p.appendChild(stack);

      // ---- Assistent: Name, Tonfall, Aktivierungswort, Sprache
      var ca = card(T('Assistent'), istEcho ? T('Name und Tonfall bestimmen, wie der Assistent antwortet. Das Aktivierungswort stellst du unter „Echo“ ein.')
        : T('Name und Tonfall bestimmen, wie der Assistent antwortet; das Aktivierungswort erkennt das Display selbst.'));
      var name = text(pre + 'an', a.name === a.standard_name ? '' : a.name, a.grenzen.name, a.standard_name); name.classList.add('rds-ctl');
      var ton = el('textarea', 'hk-in'); ton.id = pre + 'ton'; ton.rows = 5; ton.maxLength = a.grenzen.tonfall; ton.value = a.tonfall || '';   // 3187: mehrzeilig, Grenze vom Server
      ton.placeholder = T('Freundlich, warm, leicht verspielt und nerdig. Kurze, natürliche Antworten, gern mit einem Augenzwinkern. Duzt die Personen.');
      var tonZahl = el('p', 'hk-hint hk-rd-zaehler'); tonZahl.id = pre + 'ton-zahl';
      var zaehlen = function () { tonZahl.textContent = T('{n} / {max}', { n: ton.value.length, max: a.grenzen.tonfall }); };
      ton.addEventListener('input', zaehlen); zaehlen();
      ton.setAttribute('aria-describedby', tonZahl.id);
      var baseA = JSON.stringify([name.value, ton.value]);
      function checkA() { if (JSON.stringify([name.value, ton.value]) !== baseA) V.mark('assistent', T('Assistent'), saveA); else V.clean('assistent'); }
      function saveA() {
        return api('PUT', '/api/settings/raum/' + did + '/assistent', { name: name.value, tonfall: ton.value }).then(function () { baseA = JSON.stringify([name.value, ton.value]); V.clean('assistent'); });
      }
      name.addEventListener('input', checkA); ton.addEventListener('input', checkA);
      ca.el.appendChild(row(T('Name'), '', name));
      var tr = el('div', 'es-row rds-stack-row'), tl = el('div', 'es-row-l'), tn = el('label', 'es-row-n', T('Tonfall')); tn.htmlFor = ton.id;
      tl.appendChild(tn); tr.appendChild(tl); tr.appendChild(ton); tr.appendChild(tonZahl);
      tr.appendChild(el('p', 'hk-hint', T('Ein langer Tonfall macht jede Anfrage etwas teurer.')));
      ca.el.appendChild(tr);
      // 3188: Auswahl der Modelle, die das Display gemeldet hat (hallo); ohne Meldung (aeltere App) Freitext ohne Platzhalter.
      // Ein gespeichertes Wort ohne Modell bleibt waehlbar, steht aber als Warnung da. Echo: unsichtbar, Wert unveraendert.
      if (!istEcho) {
        var modelle = s.wachwoerter || [], wake, wakeWarn = el('p', 'hk-hint hk-rd-warn');
        wakeWarn.setAttribute('role', 'status'); wakeWarn.hidden = true;
        if (modelle.length) {
          wake = el('select', 'hk-in rds-ctl'); wake.id = pre + 'wake';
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
          warnen();
          sofort(wake, function () { return wake.value; }, function (v) { wake.value = v; warnen(); }, function (v) { warnen(); return api('PUT', '/api/settings/raum/' + did + '/sprache', { wake_word: v }); });
        } else {
          wake = text(pre + 'wake', s.wake_word, s.grenzen.wake_word); wake.classList.add('rds-ctl');
          var baseW = wake.value;
          var saveW = function () { return api('PUT', '/api/settings/raum/' + did + '/sprache', { wake_word: wake.value }).then(function () { baseW = wake.value; V.clean('wake'); }); };
          wake.addEventListener('input', function () { if (wake.value !== baseW) V.mark('wake', T('Aktivierungswort'), saveW); else V.clean('wake'); });
        }
        var wr = row(T('Aktivierungswort'), T('Eigene Aktivierungswörter brauchen ein trainiertes Modell.'), wake);
        ca.el.appendChild(wr); ca.el.appendChild(wakeWarn);
        if (!modelle.length) ca.el.appendChild(el('p', 'rds-cd', T('Dieses Display meldet keine Aktivierungswörter (App aktualisieren). Es hört auf sein Standardwort.')));
      }
      var spOpts = [['', T('Automatisch (Sprache deines Kontos)')]];
      s.sprachen.forEach(function (c) { if (c === 'de' || c === 'th' || c === s.sprache) spOpts.push([c, LANG_NAME[c] || c]); });
      var sel = selectOf(pre + 'sp', spOpts, s.sprache || '');
      sofort(sel, function () { return sel.value; }, function (v) { sel.value = v; }, function (v) { return api('PUT', '/api/settings/raum/' + did + '/sprache', { sprache: v }); });
      ca.el.appendChild(row(T('Sprache'), '', sel));
      stack.appendChild(ca.el);

      // ---- Zuhoeren
      var cz = card(T('Zuhören'), istEcho ? T('Wie der Echo auf dich hört.') : T('Wie das Display auf dich hört.'));
      if (!istEcho) {
        var fsw = mkSwitch(pre + 'folge', fm.folgemodus);
        cz.el.appendChild(row(T('Nach einer Antwort weiter zuhören'), T('Nach jeder Antwort der KI hört das Display etwa 5 Sekunden ohne Aktivierungswort weiter zu. Ein Ring zeigt die Zeit an. Nach Listen, Uhrzeit, Timern und Fehlern nicht.'), fsw));
        sofortSchalter(fsw, function (v) { return api('PUT', '/api/settings/raum/' + did + '/folgemodus', { folgemodus: v }); });
      }
      var dsw = mkSwitch(pre + 'ducking', du.ducking);   // 3051
      cz.el.appendChild(row(T('Musik beim Zuhören leiser stellen'), istEcho ? T('Hört der Echo zu oder antwortet er, stellt Saga spielende Player im selben Home-Assistant-Bereich wie der Echo (Raumname = Bereichsname) leiser und danach wieder auf die alte Lautstärke. Hat jemand inzwischen selbst gedreht, bleibt es dabei. Pausierte Player setzt Saga nur bis 5 Minuten danach wieder fort. Die Musik auf dem Echo selbst stellst du unter „Echo“ ein.') : T('Hört das Display zu oder antwortet es, stellt Saga spielende Player im selben Home-Assistant-Bereich wie das Display (Raumname = Bereichsname) leiser und danach wieder auf die alte Lautstärke. Hat jemand inzwischen selbst gedreht, bleibt es dabei. Meldet das Display nichts mehr, geht es nach spätestens 45 Sekunden zurück; ist Home Assistant dann nicht erreichbar, versucht Saga es bis zu einer Stunde lang weiter. Pausierte Player setzt Saga nur bis 5 Minuten danach wieder fort.'), dsw));
      sofortSchalter(dsw, function (v) { return api('PUT', '/api/settings/raum/' + did + '/ducking', { ducking: v }); });
      var psw = mkSwitch(pre + 'ducking-pause', dp.ducking_pause);   // 3051
      cz.el.appendChild(row(T('Player ohne Lautstärkeregelung pausieren'), T('Meldet ein Player seine Lautstärke nicht (z. B. Apple TV), pausiert Saga ihn beim Zuhören und setzt ihn danach fort – nur, wenn er vorher spielte und niemand inzwischen selbst eingegriffen hat.'), psw));
      sofortSchalter(psw, function (v) { return api('PUT', '/api/settings/raum/' + did + '/ducking_pause', { ducking_pause: v }); });
      var hoeHost = el('div'); cz.el.appendChild(hoeHost);
      hoeren(hoeHost, did, istEcho, V.echoHinweis);
      stack.appendChild(cz.el);

      // ---- Stimme
      var cst = card(T('Stimme'), T('Womit dieses Display antwortet.'));
      // 4151: dritte Quelle "Eigene Stimme (Server)" (Admin-Einstellung, serverweit); beim Echo ElevenLabs (Standard) oder Server
      var sopts = istEcho ? [['elevenlabs', T('ElevenLabs (Standard)')], ['server', T('Eigene Stimme (Server)')]]
        : [['lokal', T('Lokal (Standard)')], ['elevenlabs', 'ElevenLabs'], ['server', T('Eigene Stimme (Server)')]];
      var ssel = selectOf(pre + 'st-an', sopts, istEcho && st.stimme !== 'server' ? 'elevenlabs' : st.stimme);
      var shd = istEcho ? T('ElevenLabs nutzt Schlüssel und Stimme deines Kontos, die eigene Stimme den Sprachdienst im Heimnetz. Klappt beides nicht, kommt nur ein kurzer Hinweiston.') : T('Lokal: wird auf dem Display selbst erzeugt.');
      sofort(ssel, function () { return ssel.value; }, function (v) { ssel.value = v; }, function (v) { return api('PUT', '/api/settings/raum/' + did + '/stimme', { stimme: v }).then(function (x) { st = x; sthinweis(); }); });
      cst.el.appendChild(row(istEcho ? T('Stimme dieses Echos') : T('Stimme dieses Displays'), shd, ssel));
      var sto = el('p', 'rds-cd'); cst.el.appendChild(sto);
      var stw = el('p', 'rds-cd hk-rd-warn'); cst.el.appendChild(stw);
      function sthinweis() {
        var srv = st.stimme === 'server';
        if (istEcho) sto.textContent = srv ? T('Antworten von Saga gehen als Text an den eigenen Sprachdienst im Heimnetz, nicht ins Internet.')
          : T('Antworten von Saga gehen als Text an ElevenLabs (Cloud-Dienst in den USA).');
        else sto.textContent = srv ? T('Antworten von Saga gehen dann als Text an den eigenen Sprachdienst im Heimnetz, nicht ins Internet. Timer, Fehlersätze und „nicht verstanden“ spricht weiter die lokale Stimme. Sie springt auch ein, wenn der Dienst nicht erreichbar oder zu langsam ist.')
          : T('Antworten von Saga gehen dann als Text an ElevenLabs (Cloud-Dienst in den USA). Timer, Fehlersätze und „nicht verstanden“ spricht weiter die lokale Stimme. Sie springt auch ein, wenn ElevenLabs nicht erreichbar, zu langsam oder das Kontingent aufgebraucht ist.');
        var weg = !st.bereit && (istEcho || st.stimme !== 'lokal');
        stw.hidden = !weg;
        if (srv) stw.textContent = istEcho ? T('Die eigene Stimme ist noch nicht eingerichtet – im Admin-Bereich unter KI-Assistent › „Eigene Stimme (Server im LAN)“ eintragen. Bis dahin hört der Echo nur einen kurzen Hinweiston.')
          : T('Die eigene Stimme ist noch nicht eingerichtet – im Admin-Bereich unter KI-Assistent › „Eigene Stimme (Server im LAN)“ eintragen. Bis dahin spricht die lokale Stimme.');
        else stw.textContent = istEcho ? T('ElevenLabs ist noch nicht bereit: Es fehlt ein Schlüssel oder die Grenze ist erreicht. Bis dahin hört der Echo nur einen kurzen Hinweiston.')
          : T('ElevenLabs ist noch nicht bereit: Es fehlt ein Schlüssel oder die Grenze ist erreicht. Bis dahin spricht die lokale Stimme.');
      }
      sthinweis();
      // R3: Verweis auf die Stelle, an der Schluessel und Grenzen gepflegt werden (nur dort, einmal fuers Konto)
      var lk = el('button', 'es-row rds-disc'); lk.type = 'button';
      var ll = el('div', 'es-row-l');
      ll.appendChild(el('div', 'es-row-n', ko.elevenlabs.has_key ? T('ElevenLabs ist eingerichtet') : T('ElevenLabs ist noch nicht eingerichtet')));
      ll.appendChild(el('div', 'es-row-d', T('Schlüssel und Grenzen gelten für alle Displays und stehen unter „Gilt für alle Displays“.')));
      lk.classList.add('rds-top'); lk.appendChild(ll); lk.appendChild(icon('chevron-right', 15, 'rds-chev'));
      lk.addEventListener('click', function () { V.zuStimme(); });
      cst.el.appendChild(lk);
      stack.appendChild(cst.el);

      // ---- Anzeige (nur Displays mit Bildschirm)
      if (!istEcho) {
        var cn = card(T('Anzeige'), T('Wie das Display aussieht.'));
        var TN = { hell: T('Hell'), dunkel: T('Dunkel'), saga: 'Saga', sayuri: 'Sayuri', pergament: T('Pergament') };
        var tsel = selectOf(pre + 'theme', th.themes.map(function (c) { return [c, TN[c] || c]; }), th.theme);
        sofort(tsel, function () { return tsel.value; }, function (v) { tsel.value = v; }, function (v) { return api('PUT', '/api/settings/raum/' + did + '/theme', { theme: v }); });
        cn.el.appendChild(row(T('Erscheinungsbild'), '', tsel));
        var EO = [[0, T('Sofort ausblenden')], [15, T('15 Minuten')], [30, T('30 Minuten')], [60, T('1 Stunde')], [120, T('2 Stunden')],
          [240, T('4 Stunden')], [720, T('12 Stunden')], [1440, T('24 Stunden')]];
        if (!EO.some(function (x) { return x[0] === er.erledigt_min; })) EO.push([er.erledigt_min, er.erledigt_min + ' min']);
        var esel = selectOf(pre + 'erledigt', EO, String(er.erledigt_min));   // 3044: wie lange abgehakte Punkte sichtbar bleiben
        sofort(esel, function () { return esel.value; }, function (v) { esel.value = v; }, function (v) { return api('PUT', '/api/settings/raum/' + did + '/erledigt', { erledigt_min: +v }); });
        cn.el.appendChild(row(T('Erledigte Punkte zeigen für'), T('Abgehakte Punkte von Checklisten-Seiten bleiben so lange durchgestrichen sichtbar und verblassen dann. Die Seite selbst ändert sich dadurch nicht – nur „Abgehakte Punkte morgens aufräumen“ unter Freigaben verschiebt sie.'), esel));
        var rsw = mkSwitch(pre + 'ruhig', ru.ruhig);   // 3039
        cn.el.appendChild(row(T('Bewegung reduzieren'), T('Schaltet die Animationen des Erscheinungsbilds ab (Schimmer, Leuchten, Blütenblätter). Spart Strom und Rechenleistung auf schwachen Displays.'), rsw));
        sofortSchalter(rsw, function (v) { return api('PUT', '/api/settings/raum/' + did + '/ruhig', { ruhig: v }); });
        helligkeit(cn.el, pre, he, did, V);            // 3054
        stack.appendChild(cn.el);
      }
    }, function (e) { p.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // --- 3054: Helligkeit automatisch (Schalter, Min/Max in Prozent, Nachtzeit); eine Anweisung fuers ganze Objekt -> Speicherbalken
  function helligkeit(box, pre, he, did, V) {
    var sw = mkSwitch(pre + 'hell', he.an);
    box.appendChild(row(T('Helligkeit automatisch anpassen'), T('Das Display richtet sich nach dem Umgebungslicht, ohne Lichtsensor nach der Uhrzeit. Nachts ist es fast dunkel; bei Aktivierung oder Berührung wird es kurz heller.'), sw));
    var w = el('div', 'rds-sub-box'); w.hidden = !he.an; box.appendChild(w);
    function zahl(id, v) { var i = el('input', 'hk-in rds-ctl'); i.type = 'number'; i.min = '1'; i.max = '100'; i.step = '1'; i.id = pre + id; i.value = v; return i; }
    function zeit(id, v) { var i = el('input', 'hk-in rds-ctl'); i.type = 'time'; i.id = pre + id; i.value = v; return i; }
    var mi = zahl('hell-min', he.min), ma = zahl('hell-max', he.max), von = zeit('hell-von', he.nacht_von), bis = zeit('hell-bis', he.nacht_bis);
    w.appendChild(row(T('Mindesthelligkeit (%)'), '', mi)); w.appendChild(row(T('Höchsthelligkeit (%)'), '', ma));
    w.appendChild(row(T('Nachtzeit von'), '', von)); w.appendChild(row(T('Nachtzeit bis'), '', bis));
    function get() {
      function n(i, alt) { var v = parseInt(i.value, 10); return isNaN(v) ? alt : v; }     // ausserhalb 1-100: Server meldet den Fehler
      return { an: sw.checked, min: n(mi, he.min), max: n(ma, he.max), nacht_von: von.value || he.nacht_von, nacht_bis: bis.value || he.nacht_bis };
    }
    var base = JSON.stringify(get());
    function save() {
      return api('PUT', '/api/settings/raum/' + did + '/helligkeit', get()).then(function () { base = JSON.stringify(get()); V.clean('hell'); });
    }
    function check() { w.hidden = !sw.checked; if (JSON.stringify(get()) !== base) V.mark('hell', T('Helligkeit'), save); else V.clean('hell'); }
    [sw, mi, ma, von, bis].forEach(function (c) { c.addEventListener('input', check); c.addEventListener('change', check); });
  }

  // --- Spracherkennung ueber Saga (Rueckfall, Standard aus): Schalter wirkt sofort, einschalten nach Rueckfrage ---------------
  function hoeren(box, did, istEcho, echoHinweis) {
    var d = null;
    function put(an) {
      var b = { an: an };
      if (an && d.ziel) b.ziel = d.ziel;
      return api('PUT', '/api/settings/raum/' + did + '/hoeren', b).then(function (x) { d = x; render(); HK.toast(T('✓ Gespeichert')); },
        function (e) {
          if (e.status === 409 && e.data && e.data.hinweis) { d = e.data; render(); HK.toast(e.message); return; }
          render(); HK.toast(errText(e));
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
      var sw = mkSwitch('hk-rd-' + did + '-hoeren', d.an);
      if (istEcho && d.an) sw.disabled = true;         // Echo: immer an (sonst scheitert jede Runde)
      var r = row(T('Spracherkennung über Saga'), istEcho ? T('Ein Echo erkennt keine Sprache selbst: Nach dem Aktivierungswort geht jede Aufnahme an Saga, nur dort wird sie zu Text. Ohne diese Spracherkennung versteht ein Echo nichts, deshalb lässt sich der Schalter nicht ausschalten.')
        : T('Ab Werk aus: Das Display erkennt Sprache allein, nichts verlässt das Tablet. Ist das Tablet dafür zu langsam, kann es kurze Aufnahmen an Saga schicken.'), sw);
      box.appendChild(r);
      sw.addEventListener('change', function () {
        sw.disabled = true;
        if (sw.checked) bestaetigen(true); else put(false);
      });
      var extra = el('div', 'rds-extra'); box.appendChild(extra);
      if (istEcho && d.an) { var gp = el('p', 'hk-hint', T('Immer an für einen Echo.')); gp.id = sw.id + '-g'; sw.setAttribute('aria-describedby', gp.id); extra.appendChild(gp); }
      if (d.an) extra.appendChild(el('p', 'hk-hint', (istEcho && echoHinweis) || d.hinweis));   // Echo: Text ohne Tablet (echo_geraete._hinweis)
      if (d.an && d.ziel_neu) {
        var w = el('div', 'hk-rd-note hk-rd-warn'); w.appendChild(el('p', null, T('Der Diktat-Dienst hat sich geändert. Bitte den Hinweis lesen und erneut bestätigen – bis dahin geht keine Aufnahme an Saga.')));
        var rb = btn(T('Erneut bestätigen')); w.appendChild(rb); extra.appendChild(w);
        rb.addEventListener('click', function () { rb.disabled = true; bestaetigen(true); });
      }
      if (d.grund_hinweis) {
        var g = el('div', 'hk-rd-note hk-rd-warn'); g.appendChild(el('p', null, d.grund_hinweis));
        g.appendChild(el('p', 'hk-hint', T('Der Schalter wird trotzdem gespeichert und wirkt, sobald das nicht mehr im Weg steht.')));
        if (d.grund_einstellung === 'ai_dictation') {
          var gb = btn(T('Einstellungen › Assistent öffnen')); g.appendChild(gb);
          gb.addEventListener('click', function () {      // baut die Einstellungen neu auf (dieser Bereich geht zu), dann zum Schalter
            if (!window.HKSettings) return;
            window.HKSettings.open('saga');
            var n = 0, tm = setInterval(function () {
              var t = document.getElementById('hk-saga-dict');
              if (t || ++n > 30) { clearInterval(tm); if (t) { t.scrollIntoView({ block: 'center' }); try { t.focus(); } catch (e) { /* egal */ } } }
            }, 100);
          });
        }
        extra.appendChild(g);
      } else if (!d.verfuegbar && !d.ziel) {
        extra.appendChild(el('p', 'hk-hint', T('Auf diesem Server ist keine Spracherkennung eingerichtet – der Schalter wirkt erst, wenn der Admin sie einrichtet.')));
      }
    }
    box.textContent = T('Lädt …');
    api('GET', '/api/settings/raum/' + did + '/hoeren').then(function (x) { d = x; render(); },
      function (e) { box.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // --- Reiter Name & Raum ---------------------------------------------------------------------------------------------------
  function tabName(p, V) {
    var dev = V.dev, istEcho = V.istEcho;
    function eigen(d) { return d.raum && d.name.trim().toLowerCase() === d.raum.trim().toLowerCase() ? '' : d.name; }   // 3056: Name = Raum zeigt sich als leer
    var nmI = text('hk-rd-' + dev.id + '-name', eigen(dev), 60, dev.raum || ''), rmI = text('hk-rd-' + dev.id + '-raum', dev.raum, 60, T('z. B. Küche'));
    nmI.classList.add('rds-ctl'); rmI.classList.add('rds-ctl');
    var c = card(T('Name und Raum'), istEcho ? T('Nur nötig bei mehreren Geräten im selben Raum.') : T('Nur nötig bei mehreren Displays im selben Raum.'));
    c.el.appendChild(row(T('Raum'), '', rmI)); c.el.appendChild(row(T('Eigener Name (optional)'), '', nmI));
    rmI.addEventListener('input', function () { nmI.placeholder = rmI.value.trim(); });
    var base = JSON.stringify([nmI.value, rmI.value]);
    function save() {
      if (!rmI.value.trim() && !nmI.value.trim()) { rmI.focus(); return Promise.reject(new Error(T('Bitte einen Raum angeben.'))); }
      return api('PATCH', (istEcho ? '/api/settings/echo/' : '/api/settings/raum/') + dev.id, { name: nmI.value, raum: rmI.value }).then(function (x) {
        V.setDev(istEcho ? Object.assign(dev, { name: x.name, raum: x.raum }) : x);
        nmI.value = eigen(x); rmI.value = x.raum; nmI.placeholder = x.raum || ''; base = JSON.stringify([nmI.value, rmI.value]); V.clean('name');
      });
    }
    function check() { if (JSON.stringify([nmI.value, rmI.value]) !== base) V.mark('name', T('Name und Raum'), save); else V.clean('name'); }
    nmI.addEventListener('input', check); rmI.addEventListener('input', check);
    p.appendChild(c.el);
    if (dev.anruf) {                                   // 3490: nur Displays mit Anruf-Schluesseln (aeltere melden keine)
      var an = card(T('Anrufe'));
      an.el.appendChild(row(T('Anrufe'), '', anrufTag(dev)));
      p.appendChild(an.el);
    }
  }
  function anrufText(dev) {
    return dev.anruf === 'bestaetigt' ? T('Für Anrufe bestätigt')
      : dev.anruf === 'neu' ? T('Konto-Schlüssel geändert – neu bestätigen') : T('Bestätigung offen – QR-Code am Display scannen');
  }
  function anrufTag(dev) { return tag(dev.anruf === 'bestaetigt' ? 'ok' : 'warn', anrufText(dev)); }

  // --- Reiter Echo (nur Echo-Dot) ---------------------------------------------------------------------------------------------
  function tabEcho(p, V) {
    var c = card('Echo'), body = el('div', 'rds-pad hk-rd-blk-body');
    c.el.appendChild(body); p.appendChild(c.el);
    window.HKEcho.karte(body, V.dev.id, V.echoInfo, V.echoD, V.reload);
  }

  // --- Konto: Stimme (ElevenLabs; Schluessel, Voice-ID und Grenzen gelten fuers ganze Konto, 3172) ------------------------------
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
  function stimmeKonto(panel, sum) {
    var box = el('div', 'rds-pad-in'), msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    panel.appendChild(box); panel.appendChild(msg);
    function render(ko) {
      var e = ko.elevenlabs, z = e.zaehler, pre = 'hk-rd-st-';
      sum(e.has_key);
      box.textContent = '';
      box.appendChild(el('p', 'hk-hint', T('Antworten von Saga gehen dann als Text an ElevenLabs (Cloud-Dienst in den USA). Timer, Fehlersätze und „nicht verstanden“ spricht weiter die lokale Stimme. Sie springt auch ein, wenn ElevenLabs nicht erreichbar, zu langsam oder das Kontingent aufgebraucht ist.')));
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
      var del = btn(T('Schlüssel löschen')); del.disabled = !e.has_key; act.appendChild(del);
      var tst = btn(T('Stimme testen')); tst.disabled = !e.has_key; act.appendChild(tst);
      box.appendChild(act);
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
        return api('GET', '/api/settings/raum/stimme').then(function (k) { render(k); if (sagen) status(msg, T('✓ Gespeichert'), 'ok'); });
      }
      sv.addEventListener('click', function () {
        var b = { voice_id: voice.value.trim(), limit_tag: lim(lt), limit_monat: lim(lm) };
        if (key.value.trim()) b.api_key = key.value.trim();
        sv.disabled = true; status(msg, '');
        api('PUT', '/api/settings/raum/stimme', b).then(function () { return laden(true); }, function (er) { sv.disabled = false; status(msg, errText(er), 'err'); });
      });
      del.addEventListener('click', function () {
        del.disabled = true; status(msg, '');
        api('PUT', '/api/settings/raum/stimme', { api_key: '' }).then(function () { return laden(true); },
          function (er) { del.disabled = false; status(msg, errText(er), 'err'); });
      });
    }
    box.textContent = T('Lädt …');
    api('GET', '/api/settings/raum/stimme').then(render, function (e) { box.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // --- Konto: Sprachassistent (2963): Verbrauch diesen Monat und eigener Anthropic-Schluessel (nur schreibbar) ------------------
  function konto(panel, sum, gone) {
    var box = el('div', 'rds-pad-in'), msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    panel.appendChild(box); panel.appendChild(msg);
    function hinweis(art, txt) {                      // einmaliger Hinweis mit "Verstanden" (3076, wie haKonto)
      var w = el('div', 'hk-rd-note'); w.appendChild(el('p', null, txt));
      var b = btn(T('Verstanden')); w.appendChild(b);
      b.addEventListener('click', function () {
        b.disabled = true;
        api('POST', '/api/settings/raum/ki/hinweis', { art: art }).then(render, function (e) { b.disabled = false; status(msg, errText(e), 'err'); });
      });
      return w;
    }
    function render(d) {
      box.textContent = '';
      var v = d.verbrauch, k = d.schluessel;
      sum(d);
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
      var act = actions(), sv = saveBtn(), del = btn(T('Schlüssel löschen'), 'btn-danger');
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
      if (e.status === 404 || e.status === 405) { gone(); return; }
      box.textContent = T('Nicht geladen: {err}', { err: errText(e) });
    });
  }

  // --- Konto: Home Assistant (2960): Adresse, Token (nur schreibbar), Verbindung testen, einmalige Hinweise ---------------------
  function haKonto(panel, sum, gone) {
    var box = el('div', 'rds-pad-in'), msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    panel.appendChild(box); panel.appendChild(msg);
    function hinweis(art, txt) {
      var w = el('div', 'hk-rd-note hk-rd-warn'); w.appendChild(el('p', null, txt));
      var b = btn(T('Verstanden')); w.appendChild(b);
      b.addEventListener('click', function () {
        b.disabled = true;
        api('POST', '/api/settings/ha/hinweis', { art: art }).then(render, function (e) { b.disabled = false; status(msg, errText(e), 'err'); });
      });
      return w;
    }
    function render(d) {
      box.textContent = '';
      sum(d);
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
      var act = actions(), sv = saveBtn(), te = btn(T('Verbindung testen')), dt = btn(T('Token löschen'), 'btn-danger'),
          dl = btn(T('Verbindung entfernen'), 'btn-danger');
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
      if (e.status === 404 || e.status === 405) { gone(); return; }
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
  function layoutEditor(box, did, V) {
    var SP = 4, ZE = 3, typen = {}, std = [], k = [], sel = -1, drag = null, pre = 'hk-rl-' + did + '-';
    var grid, palette, steuer, msg, ansage;
    function kopie(a) { return a.map(function (x) { return { typ: x.typ, x: x.x, y: x.y, w: x.w, h: x.h }; }); }
    function groesse(x) { return x.w + ' × ' + x.h; }
    function frei(x, y, w, h, ohne) {
      if (x < 0 || y < 0 || x + w > SP || y + h > ZE) return false;
      return !k.some(function (o, i) { return i !== ohne && x < o.x + o.w && o.x < x + w && y < o.y + o.h && o.y < y + h; });
    }
    function sag(t) { ansage.textContent = ''; setTimeout(function () { ansage.textContent = t; }, 30); }
    function ort(x) { return T('{name}: Spalte {x}, Zeile {y}, {w} × {h} Felder', { name: layoutName(x.typ), x: x.x + 1, y: x.y + 1, w: x.w, h: x.h }); }
    function geaendert() { status(msg, T('Noch nicht gespeichert.')); V.mark('layout', T('Layout'), speichern); }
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

    // Speicherbalken: PUT des ganzen Rasters; Fehler gehen als Ablehnung an den Balken (Meldung dort)
    function speichern() {
      if (!k.length) { status(msg, T('Bitte mindestens eine Kachel ins Raster setzen.'), 'err'); return Promise.reject(new Error(T('Bitte mindestens eine Kachel ins Raster setzen.'))); }
      status(msg, '');
      return api('PUT', '/api/settings/raum/' + did + '/layout', { kacheln: kopie(k) }).then(function (x) {
        k = kopie(x.layout.kacheln); sel = -1; render(); V.clean('layout');
        status(msg, T('✓ Gespeichert. Das Display übernimmt es in spätestens 30 Sekunden.'), 'ok');
      }, function (e) { status(msg, errText(e), 'err'); throw e; });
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
      var act = actions(); var rs = el('button', 'btn', T('Standard wiederherstellen')); rs.type = 'button';
      act.appendChild(rs); box.appendChild(act);
      msg = el('div', 'hk-status'); msg.setAttribute('role', 'status'); box.appendChild(msg);
      rs.addEventListener('click', function () { k = kopie(std); sel = -1; render(); status(msg, T('Standard eingesetzt. Noch nicht gespeichert.')); V.mark('layout', T('Layout'), speichern); sag(T('Standard eingesetzt.')); });
      if (d.layout.standard) status(msg, T('Das Display nutzt das Standard-Layout.'));
      render();
    }, function (e) { box.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }
  // --- Unteransicht: ein Display (Brotkrumen, Kopf, vier Reiter, Speicherbalken) ----------------------------------------------
  // Alles, was nicht sofort gespeichert wird, meldet sich beim Balken an: V.mark(schluessel, name, speichern) mit einer
  // Funktion, die ein Promise liefert, V.clean(schluessel) nimmt es wieder heraus (gespeichert oder zurueckgenommen).
  function anzeigeView(host, dev0, o) {
    var dev = dev0, istEcho = dev.art === 'echo' && !!window.HKEcho;                 // 3255: Echo-Dot am EchoMuse-Controller (static/echo.js)
    var echoInfo = istEcho && o.echoD ? (o.echoD.geraete || []).filter(function (x) { return x.id === dev.id; })[0] : null;
    var parts = {}, built = {}, cur = '';
    var V = { dev: dev, istEcho: istEcho, echoD: o.echoD, echoInfo: echoInfo, echoHinweis: o.echoD && o.echoD.hinweis, reload: o.zurueck };
    V.has = function (k) { return !!parts[k]; };
    V.n = function () { return Object.keys(parts).length; };
    V.mark = function (k, label, save) { parts[k] = { label: label, save: save }; upd(); };
    V.clean = function (k) { if (parts[k]) { delete parts[k]; upd(); } };
    V.zuStimme = o.zuStimme;
    V.setDev = function (d) { dev = V.dev = d; o.geaendert(d); paint(); };

    var head = el('div', 'rds-head'), st = el('div', 'rds-head-l'), meta = el('p', 'rds-meta');
    var act = el('div', 'rds-btns'), lock = btn(''), un = btn(istEcho ? T('Entfernen') : T('Entkoppeln'), 'btn-danger');
    var pillBox = el('span', 'rds-pill');
    st.appendChild(pillBox); st.appendChild(meta); head.appendChild(st); act.appendChild(lock); act.appendChild(un); head.appendChild(act);
    host.appendChild(head);
    var lockHint = istEcho ? el('p', 'hk-hint rds-lock-hint') : null;
    if (lockHint) host.appendChild(lockHint);
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status'); host.appendChild(msg);
    function metaText() {
      var a = [];
      if (dev.raum) a.push(T('Raum') + ': ' + dev.raum);
      a.push(istEcho ? 'Echo-Dot' : T('App-Version') + ' ' + (dev.app_version || '–'));
      if (!istEcho) a.push(T('Zuletzt gesehen') + ': ' + when(dev.last_seen));
      return a.join(' · ');
    }
    function paint() {
      meta.textContent = metaText();
      pillBox.textContent = ''; var t = tag(dev.gesperrt ? 'bad' : 'ok', dev.gesperrt ? T('Gesperrt') : T('Aktiv')); t.classList.add('rds-state');
      t.title = dev.gesperrt && dev.sperrgrund === 'abgemeldet' ? T('Gesperrt, weil alle Anmeldungen deines Kontos widerrufen wurden.') : '';
      pillBox.appendChild(t);
      lock.textContent = dev.gesperrt ? T('Entsperren') : T('Sperren');
      if (lockHint) lockHint.textContent = dev.gesperrt ? T('Gesperrt: Der Echo beantwortet keine Fragen mehr (nur ein kurzer Hinweiston), bis du ihn entsperrst.') : T('Sperren: Der Echo beantwortet dann keine Fragen mehr, bis du ihn entsperrst.');
      o.titel(dev.name);
    }
    paint();
    lock.addEventListener('click', function () {
      lock.disabled = true; status(msg, '');
      api('POST', '/api/settings/raum/' + dev.id + (dev.gesperrt ? '/entsperren' : '/sperren')).then(function () {
        dev.gesperrt = !dev.gesperrt; lock.disabled = false; o.geaendert(dev); paint();
      }, function (e) { lock.disabled = false; status(msg, errText(e), 'err'); });
    });
    un.addEventListener('click', function () { o.entkoppeln(dev, un, msg); });

    // ---- Reiter
    var tabsDef = [['frei', T('Freigaben'), tabFreigaben], ['ass', T('Assistent & Sprache'), tabAssistent]];
    if (istEcho) tabsDef.push(['echo', 'Echo', tabEcho]);
    else tabsDef.push(['layout', T('Layout'), function (p2, V2) {
      var c = card(T('Layout')), b = el('div', 'rds-pad hk-rd-blk-body'); c.el.appendChild(b); p2.appendChild(c.el); layoutEditor(b, V2.dev.id, V2);
    }]);
    tabsDef.push(['name', T('Name & Raum'), tabName]);
    var tl = el('div', 'rds-tabs'); tl.setAttribute('role', 'tablist'); tl.setAttribute('aria-label', T('Bereiche dieses Displays'));
    var panels = el('div', 'rds-panels'), tb = {}, pn = {};
    tabsDef.forEach(function (t) {
      var b = el('button', 'rds-tab', t[1]); b.type = 'button'; b.id = 'rds-tab-' + dev.id + '-' + t[0]; b.setAttribute('role', 'tab'); b.dataset.tab = t[0];
      var p = el('div', 'rds-panel-tab'); p.id = 'rds-pane-' + dev.id + '-' + t[0]; p.setAttribute('role', 'tabpanel'); p.setAttribute('aria-labelledby', b.id); p.hidden = true;
      b.setAttribute('aria-controls', p.id);
      b.addEventListener('click', function () { show(t[0]); });
      b.addEventListener('keydown', function (e) {
        var i = tabsDef.map(function (x) { return x[0]; }).indexOf(t[0]), n = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : e.key === 'Home' ? 0 : e.key === 'End' ? tabsDef.length - 1 : null;
        if (n === null) return;
        e.preventDefault(); var k = tabsDef[(n + tabsDef.length) % tabsDef.length][0]; show(k); tb[k].focus();
      });
      tl.appendChild(b); panels.appendChild(p); tb[t[0]] = b; pn[t[0]] = p;
    });
    host.appendChild(tl); host.appendChild(panels);
    function show(k) {
      cur = k; o.tab(k);
      tabsDef.forEach(function (t) {
        var on = t[0] === k; tb[t[0]].setAttribute('aria-selected', on ? 'true' : 'false'); tb[t[0]].tabIndex = on ? 0 : -1; pn[t[0]].hidden = !on;
      });
      if (!built[k]) { built[k] = true; tabsDef.filter(function (t) { return t[0] === k; })[0][2](pn[k], V); }
      else panels.appendChild(pn[k]);                  // Umhaengen: "Auf dieser Seite" (settings.js) baut sich bei Aenderungen im Baum neu
    }

    // ---- Speicherbalken
    var bar = el('div', 'es-savebar rds-bar'), bt = el('span', 'es-savebar-t'), be = el('span', 'rds-bar-err'), bv = btn(T('Verwerfen')), bs = saveBtn();
    bar.hidden = true; bt.setAttribute('role', 'status'); be.setAttribute('role', 'alert');
    var bl = el('span', 'rds-bar-l'); bl.appendChild(bt); bl.appendChild(be);
    bar.appendChild(bl); bar.appendChild(bv); bar.appendChild(bs); host.appendChild(bar);
    function upd() {
      var ks = Object.keys(parts), n = ks.length;
      bar.hidden = !n;
      if (n) bt.textContent = T('{n} ungespeicherte {n:Änderung|Änderungen}', { n: n }) + ' · ' + ks.map(function (k) { return parts[k].label; }).join(', ');
      else be.textContent = '';
    }
    bs.addEventListener('click', function () {
      var ks = Object.keys(parts); bs.disabled = bv.disabled = true; be.textContent = '';
      ks.reduce(function (pr, k) { return pr.then(function () { return parts[k] ? parts[k].save() : null; }); }, Promise.resolve()).then(function () {
        HK.toast(T('✓ Gespeichert'));
      }, function (e) { be.textContent = errText(e); }).then(function () { bs.disabled = bv.disabled = false; });
    });
    bv.addEventListener('click', function () { o.verwerfen(cur); });
    V.show = show;
    show(o.tab0 || 'frei');
    return V;
  }

  // --- Uebersicht und Abschnitt -----------------------------------------------------------------------------------------------
  function section(body, drop) {
    var sec = el('section', 'hk-set hk-set-raumdisplay'); body.appendChild(sec);
    var h3 = el('h3', null, T('Raumdisplays')); sec.appendChild(h3);
    var lead = el('p', 'hk-hint', T('Raumdisplays sind Tablets in der Wohnung, z. B. in der Küche: Sie zeigen Listen und Termine und hören auf ein Aktivierungswort. Hier legst du fest, was jedes Display sehen und tun darf.'));
    sec.appendChild(lead);
    var kop = el('div', 'rds-kop'); sec.appendChild(kop);                      // "Display koppeln" oben rechts
    var over = el('div', 'hk-rd rds-over'), dvBox = el('div', 'hk-rd rds-dev'); dvBox.hidden = true;
    sec.appendChild(over); sec.appendChild(dvBox);
    var gen = 0, view = null, crumb = null, scroller = function () { return sec.closest('.hk-dlg-body'); };
    // ungespeicherte Eingaben der Unteransicht: Schliessen, Wechseln und Zurueck fragen erst (HKSettings.guard, static/settings.js)
    if (window.HKSettings && HKSettings.guard) HKSettings.guard('raumdisplay', function () { return !!(view && view.n()); });

    function nachOben() { var s = scroller(); if (s) s.scrollTop = 0; }
    function zurueck(opt) {                            // Brotkrume "Raumdisplays": zur Uebersicht (mit Rueckfrage bei Ungespeichertem)
      if (view && view.n()) { HK.askDiscard().then(function (yes) { if (yes) zurueck0(opt); }); return; }
      zurueck0(opt);
    }
    function zurueck0(opt) {
      view = null; dvBox.textContent = ''; dvBox.hidden = true; over.hidden = false; lead.hidden = false;
      if (crumb) { crumb.remove(); crumb = null; }
      sec.classList.remove('rds-in-dev'); h3.textContent = T('Raumdisplays');
      load(opt).then(function () { nachOben(); h3.focus({ preventScroll: true }); });
    }
    function entkoppeln(dev, un, msg) {
      var istEcho = dev.art === 'echo' && !!window.HKEcho, fertig = function () { zurueck0(); };
      if (istEcho) {
        window.HKEcho.entfernen(dev).then(function (weg) { if (weg) fertig(); }, function (e) { status(msg, errText(e), 'err'); });
        return;
      }
      HK.ask({ title: T('Raumdisplay entkoppeln?'), danger: true, ok: T('Entkoppeln'),
               text: T('„{name}“ verliert sofort jeden Zugriff und muss neu gekoppelt werden, um es wieder zu benutzen.', { name: dev.name }) }).then(function (yes) {
        if (!yes) return;
        un.disabled = true;
        api('DELETE', '/api/settings/raum/' + dev.id).then(fertig, function (e) { un.disabled = false; status(msg, errText(e), 'err'); });
      });
    }
    function oeffne(dev, echoD, tab) {                 // Unteransicht eines Displays
      over.hidden = true; lead.hidden = true; dvBox.hidden = false; dvBox.textContent = '';
      sec.classList.add('rds-in-dev');
      if (crumb) crumb.remove();
      crumb = el('nav', 'rds-crumb'); crumb.setAttribute('aria-label', T('Raumdisplays'));
      var ol = el('ol'), l1 = el('li'), back = el('button', 'rds-crumb-b', T('Raumdisplays')); back.type = 'button';
      l1.appendChild(back); ol.appendChild(l1);
      var l2 = el('li'), cn = el('span', null, dev.name); cn.setAttribute('aria-current', 'page'); l2.appendChild(icon('chevron-right', 14, 'rds-crumb-s')); l2.appendChild(cn); ol.appendChild(l2);
      crumb.appendChild(ol); sec.insertBefore(crumb, h3);
      back.addEventListener('click', function () { zurueck(); });
      var geraet = dev;
      view = anzeigeView(dvBox, dev, {
        echoD: echoD, tab0: tab,
        titel: function (n) { h3.textContent = n; cn.textContent = n; },
        geaendert: function (d) { geraet = d; },
        tab: function (k) { tab = k; },
        zurueck: function () { zurueck0(); },
        zuStimme: function () { zurueck({ oeffne: 'stimme' }); },
        verwerfen: function (k) { var v = view; view = null; v.n = function () { return 0; }; oeffne(geraet, echoD, k); },
        entkoppeln: entkoppeln
      });
      nachOben(); h3.focus({ preventScroll: true });
    }

    function gilt(box, opt) {                          // "Gilt fuer alle Displays": Sprachassistent, Stimme, Home Assistant, Datenschutz
      var h = el('h4', null, T('Gilt für alle Displays')); box.appendChild(h);
      box.appendChild(el('p', 'hk-hint', T('Einmal einrichten, alle Displays nutzen es.')));
      var c = el('div', 'es-card rds-card'); box.appendChild(c);
      var items = {};
      function item(id, name, desc) {
        var it = el('div', 'rds-item'), r = el('button', 'es-row rds-disc'); r.type = 'button'; r.id = 'rds-disc-' + id;
        var l = el('div', 'es-row-l'), n = el('div', 'es-row-n', name), d = el('div', 'es-row-d', desc || ''); l.appendChild(n); l.appendChild(d);
        var stat = el('span', 'rds-stat'); r.appendChild(l); r.appendChild(stat); r.appendChild(icon('chevron-right', 15, 'rds-chev'));
        var pnl = el('div', 'rds-acc hk-rd-blk-body'); pnl.id = 'rds-acc-' + id; pnl.hidden = true;
        r.setAttribute('aria-expanded', 'false'); r.setAttribute('aria-controls', pnl.id);
        function open(on) { pnl.hidden = !on; r.setAttribute('aria-expanded', on ? 'true' : 'false'); }
        r.addEventListener('click', function () { open(pnl.hidden); });
        it.appendChild(r); it.appendChild(pnl); c.appendChild(it);
        items[id] = { el: it, desc: d, stat: stat, panel: pnl, open: open, row: r };
        return items[id];
      }
      function setStat(it, node) { it.stat.textContent = ''; if (node) it.stat.appendChild(node); }
      var ki = item('ki', T('Sprachassistent'), '');
      konto(ki.panel, function (d) {
        var v = d.verbrauch;
        setStat(ki, d.schluessel.gesetzt ? tag('ok', T('Eigener Schlüssel')) : el('span', 'rds-stat-t', T('Über Saga')));
        ki.desc.textContent = v.grenze_tag ? T('Heute') + ': ' + T('{n} von {max} Anfragen', { n: v.heute, max: v.grenze_tag })
          : T('Verbrauch diesen Monat') + ': ' + T('{n} {n:Anfrage|Anfragen}', { n: v.saga.anfragen + v.eigen.anfragen });
      }, function () { ki.el.hidden = true; });
      var sti = item('stimme', T('Stimme (ElevenLabs)'), T('Schlüssel, Stimme und Grenzen für alle Displays.'));
      stimmeKonto(sti.panel, function (hat) { setStat(sti, hat ? tag('ok', T('Eingerichtet')) : tag('off', T('Nicht eingerichtet'))); });
      var ha = item('ha', 'Home Assistant', '');
      haKonto(ha.panel, function (d) {
        setStat(ha, d.url && d.token.gesetzt ? tag('ok', T('Eingerichtet')) : tag('off', T('Nicht eingerichtet')));
        ha.desc.textContent = d.url ? d.url + (d.geprueft_am ? ' · ' + T('Zuletzt geprüft') + ': ' + when(d.geprueft_am) : '') : '';
      }, function () { ha.el.hidden = true; });
      // 2969: Datenschutz-Hinweis; jede Aussage ist am Code geprueft (raum_hoeren, raum_ki, raum_schnell)
      var dp = item('privat', T('Was passiert mit dem Gesagten?'), '');
      dp.desc.hidden = true;
      [T('Ton: Die Sprache wird auf dem Display erkannt, die Aufnahme bleibt dort. Nur wenn du „Spracherkennung über Saga“ einschaltest, geht sie an Saga und von dort an den Diktat-Dienst des Admins. Saga verarbeitet sie nur im Speicher.'),
       T('Text: Der erkannte Text geht an Saga. Ist die Raumdisplay-KI aktiv, geht er an Anthropic (Claude), zusammen mit dem laufenden Gespräch (es endet nach 90 Sekunden Pause), dem Raum, den Namen der Freigaben dieses Displays und, soweit zur Antwort nötig, Inhalten der freigegebenen Listen und Kalender sowie Werten aus Home Assistant. Einfache deutsche Sätze wie „Setz Milch auf die Einkaufsliste“ beantwortet Saga selbst.'),
       T('Gespeichert wird nur, was du verlangst: Listeneinträge, Abhaken, Home-Assistant-Aktionen und ein Wechsel des Erscheinungsbilds. Der Text selbst steht weder in der Datenbank noch im Log; Saga zählt nur Anfragen und Tokens (bei der Spracherkennung über Saga auch die Länge der Aufnahmen).'),
       T('Wie lange Anthropic Eingaben aufbewahrt, regeln dessen Bedingungen und dein Konto dort.')
      ].forEach(function (x) { dp.panel.appendChild(el('p', null, x)); });
      box.appendChild(el('p', 'hk-hint rds-nie', T('Notizen, Datenbanken, Chats und Gedächtnis sind für Displays grundsätzlich nicht freigebbar. Ausnahmen sind nur Listen: Datenbanken, die als Aufgabenquelle eingerichtet sind, und einzelne Seiten mit Checklisten (ohne ihre Unterseiten). Gedächtnis und Ich-Kern bleiben immer gesperrt.')));
      if (opt && opt.oeffne && items[opt.oeffne]) {
        items[opt.oeffne].open(true);
        setTimeout(function () { var r = items[opt.oeffne].row; r.scrollIntoView({ block: 'start' }); try { r.focus({ preventScroll: true }); } catch (e) { /* egal */ } }, 150);
      }
    }

    // Eintrag je Geraet: Status, "Darf: ...", Aktionen. Die Zeile "Darf" holt Freigaben und Home Assistant des Displays
    // (die Schnittstellen der Unteransicht, keine neuen Daten); ohne alles steht dort "Darf noch nichts".
    function eintrag(dev, echoD) {
      var istEcho = dev.art === 'echo' && !!window.HKEcho;
      var c = el('article', 'es-card rds-dev-card'); c.setAttribute('aria-label', dev.name);
      var h = el('div', 'rds-dev-h'); h.appendChild(icon(istEcho ? 'mic' : 'smartphone', 22, 'rds-dev-ic'));
      var tt = el('div', 'rds-dev-t'), hr = el('div', 'rds-dev-n'); hr.appendChild(el('h5', null, dev.name));
      var t = tag(dev.gesperrt ? 'bad' : 'ok', dev.gesperrt ? T('Gesperrt') : T('Aktiv')); t.classList.add('rds-state');
      t.title = dev.gesperrt && dev.sperrgrund === 'abgemeldet' ? T('Gesperrt, weil alle Anmeldungen deines Kontos widerrufen wurden.') : '';
      hr.appendChild(t); tt.appendChild(hr);
      var m = [];
      if (dev.raum) m.push(T('Raum') + ': ' + dev.raum);
      m.push(istEcho ? 'Echo-Dot' : T('App-Version') + ' ' + (dev.app_version || '–'));
      if (!istEcho) m.push(T('Zuletzt gesehen') + ': ' + when(dev.last_seen));
      tt.appendChild(el('p', 'rds-meta', m.join(' · ')));
      if (dev.anruf) { var ar = el('p', 'rds-anruf'); ar.appendChild(anrufTag(dev)); tt.appendChild(ar); }          // 3490
      h.appendChild(tt); c.appendChild(h);
      var dar = el('div', 'rds-dar'); dar.appendChild(el('span', 'rds-dar-l', T('Darf') + ':')); var chips = el('span', 'rds-chips'); dar.appendChild(chips); chips.appendChild(el('span', 'rds-chip', T('Lädt …')));
      c.appendChild(dar);
      var ac = el('div', 'rds-act'), setup = btn(T('Einrichten')), lk = btn(dev.gesperrt ? T('Entsperren') : T('Sperren')), un = btn(istEcho ? T('Entfernen') : T('Entkoppeln'), 'btn-danger');
      ac.appendChild(setup); ac.appendChild(lk); ac.appendChild(un); c.appendChild(ac);
      var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status'); c.appendChild(msg);
      setup.addEventListener('click', function () { oeffne(dev, echoD, 'frei'); });
      lk.addEventListener('click', function () {          // ein Klick, ohne Rueckfrage (rueckgaengig mit einem Klick)
        lk.disabled = true; status(msg, '');
        api('POST', '/api/settings/raum/' + dev.id + (dev.gesperrt ? '/entsperren' : '/sperren')).then(function () { load(); },
          function (e) { lk.disabled = false; status(msg, errText(e), 'err'); });
      });
      un.addEventListener('click', function () { entkoppeln(dev, un, msg); });
      var gets = [api('GET', '/api/settings/raum/' + dev.id + '/freigaben'), api('GET', '/api/settings/raum/' + dev.id + '/ha')];
      Promise.all(gets).then(function (r) {
        var d = r[0], ha = r[1], l = (d.listen || []).length + (d.seiten || []).length, k = (d.kalender || []).length,
            a = (ha.ha_aktionen || []).length, z = istEcho ? 0 : (ha.ha_anzeigen || []).length;
        chips.textContent = '';
        function chip(txt) { chips.appendChild(el('span', 'rds-chip', txt)); }
        if (l) chip(T('{n} {n:Liste|Listen}', { n: l }));
        if (k) chip(T('{n} {n:Kalender|Kalender}', { n: k }));
        if (a) chip(T('{n} {n:Gerät|Geräte} zuhause', { n: a }));
        if (z) chip(T('{n} {n:Wert|Werte} angezeigt', { n: z }));
        var nichts = !(l || k || a || z);
        if (nichts) chips.appendChild(tag('off', T('Darf noch nichts')));
        dar.querySelector('.rds-dar-l').hidden = nichts;      // "Darf noch nichts" steht schon fuer sich
        dar.dataset.state = nichts ? 'nichts' : 'etwas';
        setup.classList.toggle('btn-primary', nichts);        // nichts freigegeben: "Einrichten" ist die Hauptaktion
      }, function (e) { chips.textContent = ''; chips.appendChild(el('span', 'rds-chip', T('Nicht geladen: {err}', { err: errText(e) }))); });
      return c;
    }

    function load(opt) {
      var my = ++gen;
      return Promise.all([api('GET', '/api/settings/raum'), window.HKEcho ? window.HKEcho.laden() : null]).then(function (r) {
        var d = r[0], echoD = r[1];
        if (my !== gen) return;
        if (!d.displays.length && !d.darf_koppeln) { sec.hidden = true; sec.classList.add('hk-set-off'); if (drop) drop('raumdisplay'); return; }
        over.textContent = '';
        if (!d.darf_koppeln) over.appendChild(el('p', 'hk-hint hk-rd-warn', T('Raumdisplays sind für dein Konto gerade nicht freigegeben (Admin). Die gekoppelten Displays arbeiten erst wieder, wenn er sie freigibt.')));
        else { var a = el('a', 'btn btn-primary', T('Display koppeln')); a.href = '/raum/koppeln'; kop.textContent = ''; kop.appendChild(a); }
        if (!d.darf_koppeln) kop.textContent = '';
        if (window.HKEcho) window.HKEcho.banner(over, echoD);                  // Controller nicht erreichbar: einmal oben statt je Eintrag
        over.appendChild(el('h4', null, T('Deine Geräte')));
        var list = el('div', 'rds-list'); over.appendChild(list);
        d.displays.forEach(function (x) { list.appendChild(eintrag(x, echoD)); });
        if (!d.displays.length) list.appendChild(el('p', 'hk-hint', T('Noch kein Raumdisplay gekoppelt.')));
        if (d.darf_koppeln) over.appendChild(el('p', 'hk-hint', T('Das Display zeigt beim Einrichten einen QR-Code und einen Code. Scanne den QR-Code mit dem Handy oder gib den Code auf der nächsten Seite ein; dort vergleichst du die Symbole auf beiden Bildschirmen.')));
        if (window.HKEcho) window.HKEcho.wartend(over, echoD, load);          // 3255: wartende Echo-Dots
        gilt(over, opt);
      }, function (e) {
        if (e.status === 404 || e.status === 405) { sec.hidden = true; sec.classList.add('hk-set-off'); if (drop) drop('raumdisplay'); return; }
        over.textContent = T('Nicht geladen: {err}', { err: errText(e) });
      });
    }
    load();
  }

  window.HKRaum = { section: section };
})();
