// Saga 2.6 (Bugs-DB 2581, Feature memory1): Einstellungen > Konto > Gedaechtnis - eine eigene Datenbank als Gedaechtnis
// und eine eigene Seite als Ich-Kern binden. Vertrag: docs/MEMORY.md 1.2 (GET/PUT /api/account/memory,
// POST /api/account/memory/embed). static/settings.js ruft HKMemory.section(body, drop) auf; drop(k) nimmt den Eintrag
// aus der Navigation, wenn der Server das Gedaechtnis nicht kennt (404).
// Eigener Bereich statt Teil von "Saga": der verschwindet, wenn die KI fuer die Person aus ist - das Gedaechtnis wirkt
// aber unabhaengig davon (eigener Assistent ueber MCP bzw. Hooks). Fachwoerter (Embedding, Vektor) nur hinter ⓘ (M3).
// Stufe 3 (Bugs-DB 2601/2603, docs/MEMORY.md 1.2/2/11/12): Spalte "Sensibel", Block "Nickerchen" (Schnappschuesse),
// Block "Schattenmodus (Probelauf)" (Schalter, Stand Verknuepfungen/Spuren, Aufbau, "Spuren loeschen").
// Alle Texte per textContent.
(function () {
  'use strict';
  var HK = window.HK; if (!HK || !document.getElementById('hk-user')) return;
  var el = HK.el, api = HK.api, T = window.T;
  var POLL_MS = 3000, POLL_MAX = 100;                 // Fortschritt beim Einbetten: hoechstens ~5 min nachfragen

  // Spalten (docs/MEMORY.md 2): Feld -> erklaerender Satz (ⓘ)
  var COLS = [
    ['inhalt', T('Der eigentliche Text der Erinnerung. Ohne diese Spalte kann dein Assistent keine neuen Erinnerungen anlegen.')],
    ['schlagworte', T('Stichwörter, die beim Finden helfen.')],
    ['projekt', T('Erinnerungen zum Projekt, an dem du gerade arbeitest, kommen eher dran.')],
    ['art', T('Was für eine Erinnerung es ist, z. B. Erkenntnis oder Vorliebe.')],
    ['wichtigkeit', T('0 bis 10 – Wichtiges kommt eher dran. Ohne Spalte zählt alles gleich.')],
    ['valenz', T('−1 bis 1 – wie sich die Erinnerung anfühlt. Wird gespeichert, zählt aber noch nicht.')],
    ['erregung', T('0 bis 1 – wie aufregend sie war. Wird gespeichert, zählt aber noch nicht.')],
    ['datum', T('Wann es war. Frisches kommt eher dran.')],
    ['letzter_abruf', T('Saga trägt ein, wann die Erinnerung zuletzt gebraucht wurde – gesammelt, höchstens alle 10 Minuten.')],
    ['abrufe', T('Saga zählt, wie oft die Erinnerung gebraucht wurde.')],
    ['sensibel', T('Kontrollkästchen: Angehakte Erinnerungen kommen nur, wenn direkt danach gefragt wird – nie über Verknüpfungen.')]
  ];
  var TYPE = { text: T('Text'), multi_select: T('Mehrfachauswahl'), select: T('Auswahl'), number: T('Zahl'), date: T('Datum'), checkbox: T('Kontrollkästchen') };
  var WANT = { inhalt: 'text', schlagworte: 'multi_select', projekt: 'select', art: 'select', wichtigkeit: 'number', valenz: 'number',
               erregung: 'number', datum: 'date', letzter_abruf: 'date', abrufe: 'number', sensibel: 'checkbox' };
  function when(iso) {                                // "2026-11-28T09:12+01:00" -> Datum/Uhrzeit in der Sprache der Person
    var t = Date.parse(iso || '');
    if (!isFinite(t)) return String(iso || '');
    try { return new Date(t).toLocaleString(window.SAGA_LOCALE || undefined, { dateStyle: 'medium', timeStyle: 'short' }); }
    catch (e) { return new Date(t).toLocaleString(); }
  }

  var seq = 0;
  // "Mehr dazu" mit aufklappbarem Text (3681: wie der Baustein HK.sp.more); icon = kleines ⓘ wie frueher (3681 B-2: je
  // Spalte, sonst stuende elfmal "Mehr dazu" untereinander). Das aria-label nennt die Frage.
  function info(lines, label, icon) {
    var b = el('button', icon ? 'hk-mem-ib' : 'hk-mem-ib es-link', icon ? 'ⓘ' : T('Mehr dazu')); b.type = 'button';
    b.setAttribute('aria-label', label || T('Mehr dazu')); b.setAttribute('aria-expanded', 'false');
    var box = el('div', 'hk-mem-ibox es-row-x'); box.hidden = true; box.id = 'hk-mem-i' + (++seq); b.setAttribute('aria-controls', box.id);
    lines.forEach(function (l) { box.appendChild(el('p', null, l)); });
    b.addEventListener('click', function () { box.hidden = !box.hidden; b.setAttribute('aria-expanded', box.hidden ? 'false' : 'true'); });
    return { btn: b, box: box };
  }
  function errText(e) {
    var c = e && e.data && e.data.code;
    if (c === 'not_found') return T('Nicht gefunden – liegt sie vielleicht im Papierkorb?');
    if (c === 'not_bound') return T('Wähle zuerst eine Datenbank.');
    if (c === 'already_bound') return T('Es ist schon ein Gedächtnis eingerichtet.');
    return (e && e.message) || T('Fehler');
  }
  function status(box, txt, cls) { box.textContent = txt; box.className = 'hk-status' + (cls ? ' ' + cls : '') + (box.dataset.m ? ' es-card-m' : ''); }
  // Eigene Seiten fuer den Ich-Kern: GET /api/notes?rows=0 (schlank, ohne Zeilen von Datenbanken, saga/treesync.py) - keine
  // Datenbanken, keine Vorlagen, nichts Archiviertes; neueste zuerst. Gezeigt werden hoechstens SHOW, das Suchfeld filtert
  // ueber alle (auch aeltere Seiten bleiben waehlbar).
  var SHOW = 300;
  function ownPages(list) {
    return list.filter(function (n) { return n.kind !== 'database' && !n.template && !n.archived; })
      .sort(function (a, b) { return (b.updated || 0) - (a.updated || 0); });
  }
  function norm(x) { return String(x || '').toLocaleLowerCase(); }
  function option(v, txt) { var o = el('option', null, txt); o.value = String(v); return o; }

  function section(body, drop) {
    var sec = el('section', 'hk-set hk-set-memory'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Gedächtnis')));
    var intro = el('p', 'hk-hint es-lead hk-mem-intro');
    intro.appendChild(document.createTextNode(T('Dein eigener Assistent (z. B. in Claude Code) erinnert sich über Chats hinweg an das, was in einer deiner Datenbanken steht. Zu jeder Frage sucht Saga die passendsten Einträge heraus – nach Bedeutung, nicht nur nach Stichwort.') + ' '));
    var ii = info([
      T('Fachlich: Saga berechnet für jeden Eintrag ein Embedding – einen Zahlenvektor, der den Sinn des Textes abbildet. Ähnliche Bedeutung ergibt ähnliche Vektoren. Ohne eingerichteten Embedding-Dienst vergleicht Saga ähnliche Wörter (Trigramme).'),
      T('Abrufen kann dein Assistent über die MCP-Werkzeuge recall und remember oder über /api/v1/memory – mit einem API-Token mit dem Bereich „Gedächtnis“ (memory) (Einstellungen › API & Zugriffe). Die Datenbank bleibt die Quelle: Saga legt Spalten nur an, wenn du „Gedächtnis einrichten“ wählst, und ändert sonst nur die Zähler „Abrufe“ und „Letzter Abruf“.')
    ], T('Mehr zum Gedächtnis'));
    intro.appendChild(ii.btn); sec.appendChild(intro); sec.appendChild(ii.box);
    var box = el('div', 'hk-mem'); sec.appendChild(box);
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    var d = null, pages = null, open = false, poll = null, polls = 0, grace = 0, coreQ = '', reqOpen = false, embedWait = false, ui = {}, us = {}, shGrace = 0, fresh = false, settingUp = false;

    function load() {
      return api('GET', '/api/account/memory').then(function (x) { d = x; render(); }, function (e) {
        if (e.status === 404 || e.status === 405) { sec.hidden = true; sec.classList.add('hk-set-off'); if (drop) drop('memory'); return; }
        box.textContent = T('Nicht geladen: {err}', { err: e.message });
      });
    }
    function loadPages() {
      if (pages) return Promise.resolve(pages);
      return api('GET', '/api/notes?rows=0&fields=id,title,kind,template,archived,updated').then(function (l) {
        pages = ownPages(Array.isArray(l) ? l : []); return pages; }, function () { pages = []; return pages; });
    }
    // fid: Feld, das danach den Fokus zurueckbekommt (das gesperrte Auswahlfeld verliert ihn, render() baut es neu)
    function put(b, what, fid) {
      return api('PUT', '/api/account/memory', b).then(function (x) {
        d = x; render(); refocus(fid); status(msg, what || T('✓ Gespeichert'), 'ok'); polls = 0; grace = 5;
        if (b.shadow === true) shGrace = 4;            // Aufbau startet im Hintergrund, evtl. erst nach der Antwort
        schedulePoll();
      }, function (e) { render(); refocus(fid); status(msg, errText(e), 'err'); });
    }
    function bound() { return !!(d && (d.db || d.core)); }

    // 3722: Karte "Gedaechtnis einrichten" (solange nichts gebunden ist). Ein Klick legt Datenbank und Ich-Kern an und bindet
    // beide (POST /api/account/memory/setup); der Knopf ist waehrend der Anfrage gesperrt (Doppelklick).
    function setupCard() {
      var card = el('div', 'es-card hk-mem-setup'), row = el('div', 'es-row'), l = el('div', 'es-row-l');
      l.appendChild(el('div', 'es-row-n', T('Gedächtnis einrichten')));
      l.appendChild(el('div', 'es-row-d', T('Saga legt dir eine Datenbank „Gedächtnis“ und eine Seite „Ich-Kern“ an und verbindet beide. Danach kann sich dein Assistent Dinge merken. Vorhandene Seiten und Datenbanken bleiben unberührt.')));
      var go = el('button', 'btn btn-primary', T('Gedächtnis einrichten')); go.type = 'button'; go.id = 'hk-mem-setup'; go.disabled = settingUp;
      go.addEventListener('click', function () {
        if (settingUp) return;
        settingUp = true; go.disabled = true;
        status(msg, T('Wird eingerichtet …'));
        api('POST', '/api/account/memory/setup').then(function (x) {
          settingUp = false; d = x; fresh = true; render(); refocus('hk-mem-fresh'); status(msg, T('✓ Gedächtnis eingerichtet'), 'ok'); polls = 0; grace = 5; schedulePoll();
        }, function (e) {
          settingUp = false;
          if (e.status === 409 && e.data && e.data.code === 'already_bound') { load(); return; }   // inzwischen gebunden (anderer Tab): neu zeigen
          go.disabled = false; status(msg, errText(e), 'err');
        });
      });
      row.appendChild(l); row.appendChild(go); card.appendChild(row); box.appendChild(card);
    }
    // 3722: nach dem Einrichten - zwei Schritte bis zum ersten Merken (Zugang anlegen, Assistent verbinden)
    function freshCard() {
      var card = el('div', 'es-card hk-mem-fresh'); card.id = 'hk-mem-fresh'; card.tabIndex = -1;
      function row(n, name, desc, act) {
        var r = el('div', 'es-row'), l = el('div', 'es-row-l');
        l.appendChild(el('div', 'es-row-n', n + '. ' + name)); l.appendChild(el('div', 'es-row-d', desc));
        r.appendChild(l); if (act) r.appendChild(act); card.appendChild(r);
      }
      var h = el('div', 'es-row'), hl = el('div', 'es-row-l');
      hl.appendChild(el('div', 'es-row-n', T('Dein Gedächtnis ist eingerichtet.')));
      hl.appendChild(el('div', 'es-row-d', T('Zwei Schritte noch, dann erinnert sich dein Assistent:')));
      h.appendChild(hl); h.appendChild(el('span', 'es-tag es-tag-ok', T('Eingerichtet'))); card.appendChild(h);
      var api_ = null;
      if (window.HKSettings && HKSettings.open) {
        api_ = el('button', 'btn', T('API & Zugriffe öffnen')); api_.type = 'button'; api_.id = 'hk-mem-open-api';
        api_.addEventListener('click', function () { HKSettings.open('api'); });
      }
      row(1, T('Zugang anlegen'), T('Lege unter Einstellungen › API & Zugriffe einen Zugang mit dem Bereich „Gedächtnis“ an.'), api_);
      row(2, T('Assistenten verbinden'), T('Trage den Zugang in deinem Assistenten ein, zum Beispiel als MCP-Verbindung in Claude. Wie das geht, steht im Handbuch unter „Gedächtnis einrichten“.'));
      if (((d && d.status) || {}).source === 'trigramm') {
        var f = el('div', 'es-card-f');
        f.appendChild(el('span', 'es-card-fh', T('Saga findet Erinnerungen im Moment über ähnliche Wörter. Richtet die Verwaltung eine Bedeutungssuche ein, findet sie auch Umschreibungen.')));
        card.appendChild(f);
      }
      box.appendChild(card);
    }

    // 3681 (Scheibe 3): Karte "Gedaechtnis nutzen" (Schalter, Datenbank, Ich-Kern als Zeilen; Meldung darunter), dann je eine
    // Gruppe Spalten, Pflichtfelder, Stand, Nickerchen, Schattenmodus. Alles speichert sofort wie bisher.
    function grp(title, sub) {
      var g = HK.sp.group(title); if (sub) g.box.insertBefore(sub, g.card); box.appendChild(g.box); return g.card;
    }
    function lrow(name, desc, ctl, id, cls) {         // Zeile als <label for=id> (Klick auf die Zeile = Bedienelement)
      var r = HK.sp.row(name, desc, ctl, { label: true, cls: cls }); if (id) r.htmlFor = id; return r;
    }
    function render() {
      var keep = document.activeElement && box.contains(document.activeElement) ? document.activeElement.id : '';
      box.textContent = '';
      if (!bound()) { fresh = false; setupCard(); } else if (fresh) freshCard();
      var on = open || bound();
      var card = grp(null);
      var sw = HK.sp.sw(on); sw.id = 'hk-mem-on';
      card.appendChild(lrow(T('Gedächtnis nutzen'), on ? null : T('Aus: Dein Assistent bekommt keine Erinnerungen und keinen Ich-Kern von Saga.'), sw, sw.id, 'hk-mem-onrow'));
      sw.addEventListener('change', function () {
        if (sw.checked) { open = true; render(); var s = document.getElementById('hk-mem-db'); if (s) s.focus(); return; }
        open = false;
        if (!bound()) { render(); return; }
        sw.disabled = true;
        put({ db: null, core: null }, T('✓ Ausgeschaltet – deine Datenbank bleibt, wie sie ist.')).then(function () {
          var s2 = document.getElementById('hk-mem-on'); if (s2) s2.focus();
        });
      });
      if (!on) {
        card.appendChild(msg); msg.dataset.m = '1'; msg.classList.add('es-card-m');
        refocus(keep);
        return;
      }
      // Datenbank
      var dbs = d.databases || [];
      var sel = el('select', 'hk-in'); sel.id = 'hk-mem-db';
      if (!d.db) sel.appendChild(option('', T('– wählen –')));
      dbs.forEach(function (x) { sel.appendChild(option(x.id, x.title || T('Unbenannt'))); });
      if (d.db && !dbs.some(function (x) { return x.id === d.db.id; })) sel.appendChild(option(d.db.id, d.db.title || T('Unbenannt')));
      sel.value = d.db ? String(d.db.id) : '';
      card.appendChild(lrow(T('Datenbank fürs Gedächtnis'), !dbs.length && !d.db ? T('Du hast noch keine eigene Datenbank. Lege eine an – am besten mit einer Text-Spalte „Inhalt“ – und wähle sie dann hier.')
        : T('Nur eigene Datenbanken – geteilte gehen nicht.'), sel, sel.id, 'es-fieldrow hk-mem-dbrow'));
      sel.addEventListener('change', function () {
        if (!sel.value) return;
        var to = +sel.value;
        if (!d.db || d.db.id === to) { sel.disabled = true; put({ db: to }, null, sel.id); return; }    // erstes Binden: ohne Rueckfrage
        // Wechsel einer gebundenen Datenbank (change feuert schon per Pfeiltaste): erst nachfragen
        var name = (dbs.filter(function (x) { return x.id === to; })[0] || {}).title || T('Unbenannt');
        HK.ask({ title: T('Gedächtnis umstellen?'), text: T('Gedächtnis auf „{db}“ umstellen? Die Erinnerungen werden dafür neu vorbereitet.', { db: name }),
                 ok: T('Umstellen') }).then(function (yes) {
          if (!sel.isConnected) return;
          if (!yes) { sel.value = String(d.db.id); refocus(sel.id); return; }
          sel.disabled = true; put({ db: to }, null, sel.id);
        });
      });
      // Ich-Kern: Suchfeld und Auswahl untereinander rechts in der Zeile
      var cs = el('select', 'hk-in'); cs.id = 'hk-mem-core';
      var cq = el('input', 'hk-in hk-mem-coreq'); cq.type = 'search'; cq.id = 'hk-mem-core-q'; cq.value = coreQ;
      cq.placeholder = T('Seite suchen …'); cq.setAttribute('aria-label', T('Ich-Kern-Seite suchen')); cq.setAttribute('aria-controls', cs.id);
      cq.autocomplete = 'off';
      var cn = el('p', 'hk-hint hk-mem-coren'); cn.setAttribute('aria-live', 'polite');
      var cc = el('div', 'hk-mem-corec'); cc.appendChild(cq); cc.appendChild(cs); cc.appendChild(cn);
      var crow = HK.sp.row(T('Ich-Kern-Seite'), T('Diese Seite liest dein Assistent zu Beginn jeder Sitzung – wer er ist und was ihm wichtig ist. Nur eigene Seiten.'), cc, { cls: 'es-fieldrow hk-mem-corerow' });
      var cnm = crow.querySelector('.es-row-n'), cl = el('label', 'es-row-n'); cl.htmlFor = cs.id; cl.id = cnm.id; cl.textContent = cnm.textContent; cnm.parentNode.replaceChild(cl, cnm);
      cs.setAttribute('aria-describedby', crow.querySelector('.es-row-d').id);
      card.appendChild(crow);
      var fillCore = function () {
        var q = norm(cq.value.trim()), all = pages || [], hit = 0;
        cs.textContent = '';
        cs.appendChild(option('', T('– keine –')));
        if (d.core) {
          cs.appendChild(option(d.core.id, d.core.title || T('Unbenannt')));
          if (q && norm(d.core.title).indexOf(q) >= 0) hit++;   // 2588: der gebundene Ich-Kern zaehlt als Treffer
        }
        all.forEach(function (p) {
          if ((d.core && p.id === d.core.id) || (q && norm(p.title).indexOf(q) < 0)) return;
          if (++hit <= SHOW) cs.appendChild(option(p.id, (p.title || T('Unbenannt'))));
        });
        cs.value = d.core ? String(d.core.id) : '';
        cn.textContent = !pages ? '' : (q && !hit ? T('Keine Seite passt zur Suche.') : hit > SHOW ? T('{n} von {m} Seiten – Suche grenzt ein.', { n: SHOW, m: hit }) : '');
      };
      var qt = null;
      cq.addEventListener('input', function () { coreQ = cq.value; clearTimeout(qt); qt = setTimeout(fillCore, 120); });
      fillCore();
      loadPages().then(function () { if (cs.isConnected) fillCore(); });
      cs.addEventListener('change', function () { cs.disabled = true; put({ core: cs.value ? +cs.value : null }, null, cs.id); });
      card.appendChild(msg); msg.dataset.m = '1'; msg.classList.add('es-card-m');
      if (d.db) { columns(); required(); state(); nap(); shadow(); }
      refocus(keep);
    }
    function refocus(id) { if (!id) return; var x = document.getElementById(id); if (x && !x.disabled) try { x.focus({ preventScroll: true }); } catch (e) { x.focus(); } }

    // Gefundene/fehlende Spalten (columns[x].ok = gefunden und Typ passt) - je Spalte eine Zeile mit Etikett in Worten
    function columns() {
      var ul = el('ul', 'hk-mem-cols es-card'); ul.setAttribute('aria-label', T('Erkannte Spalten'));
      var g = HK.sp.group(T('Spalten in „{db}“', { db: d.db.title || T('Unbenannt') })); g.box.replaceChild(ul, g.card); box.appendChild(g.box);
      var cols = d.columns || {};
      COLS.forEach(function (c) {
        var ci = cols[c[0]] || { name: c[0], found: false, ok: false };
        var li = el('li', 'es-row hk-mem-col ' + (ci.ok ? 'ok' : ci.found ? 'miss wrong' : 'miss')); li.dataset.f = c[0];
        var l = el('div', 'es-row-l'), n = el('div', 'es-row-n'); n.appendChild(el('span', 'hk-mem-cn', ci.name)); l.appendChild(n);
        var ib = info([c[1]], T('Wozu „{name}“?', { name: ci.name }), true);
        n.appendChild(document.createTextNode(' ')); n.appendChild(ib.btn); li.appendChild(l);
        var st = ci.ok ? T('gefunden') : ci.found ? T('falscher Typ – erwartet: {type}', { type: TYPE[WANT[c[0]]] || WANT[c[0]] }) : T('fehlt');
        var rc = el('div', 'es-row-c'); rc.appendChild(el('span', 'es-tag hk-mem-cs es-tag-' + (ci.ok ? 'ok' : ci.found ? 'warn' : 'off'), st)); li.appendChild(rc);
        li.appendChild(ib.box);
        ul.appendChild(li);
      });
      var f = el('li', 'es-card-f');
      if ((d.missing_required || []).length) {
        var w = el('p', 'hk-hint hk-mem-warn es-card-fh', T('Ohne Text-Spalte „{name}“ kann dein Assistent keine neuen Erinnerungen anlegen. Finden geht trotzdem – dann nur über den Titel.', { name: (cols.inhalt && cols.inhalt.name) || 'Inhalt' }));
        w.setAttribute('role', 'note'); f.appendChild(w);
      } else {
        f.appendChild(el('p', 'hk-hint es-card-fh', T('Fehlende Spalten sind kein Fehler – sie zählen dann einfach nicht mit. Saga ergänzt sie in einer vorhandenen Datenbank nicht.')));
      }
      ul.appendChild(f);
    }

    // 2626: Pflichtfelder fuer remember (ab Werk keine). Ohne passende Spalte nicht waehlbar - ein schon gesetztes bleibt
    // abwaehlbar (es wird dann nicht verlangt).
    function required() {
      var all = d.requirable || ['projekt', 'art', 'schlagworte', 'wichtigkeit', 'valenz', 'erregung'];
      var cur = d.required || [], cols = d.columns || {};
      var p = el('p', 'hk-hint es-sub hk-mem-req-intro');
      p.appendChild(document.createTextNode(T('Fehlt eines der gewählten Felder, legt dein Assistent die Erinnerung nicht an, sondern bekommt die fehlenden Felder und die gültigen Werte genannt – und kann es gleich richtig machen. Ab Werk ist nichts Pflicht.') + ' '));
      var ri = info([T('Gilt für das Werkzeug remember (MCP und /api/v1/memory). Ein Feld ohne passende Spalte in der Datenbank wird nicht verlangt.')], T('Wann gilt das?'));
      p.appendChild(ri.btn);
      var g = HK.sp.group(T('Pflichtfelder')); g.box.insertBefore(p, g.card); g.box.insertBefore(ri.box, g.card); box.appendChild(g.box);
      // 3681 B-2: zugeklappt wie die Glocken bei Mitteilungen (HK.sp.fold) - Kurzfassung "Pflicht beim Anlegen: …", die
      // Schalter darunter speichern sofort; offen/zu bleibt ueber das Neuzeichnen nach dem Speichern erhalten (reqOpen)
      var fs = el('fieldset', 'hk-mem-req'); fs.id = 'hk-mem-req';
      fs.appendChild(el('legend', 'sr-only', T('Pflicht beim Anlegen')));
      var sum = el('span', 'hk-mem-req-sum');
      var fold = HK.sp.fold(sum, null, { cls: 'hk-mem-req-head', list: fs, open: reqOpen, onToggle: function (o) { reqOpen = o; } });
      var card = el('div', 'es-card hk-mem-reqc'); card.appendChild(fold.row); card.appendChild(fs); g.box.replaceChild(card, g.card);
      var sws = [];
      function summary() {
        var on = sws.filter(function (x) { return x.cb.checked; }).map(function (x) { return x.name; });
        sum.textContent = on.length ? T('Pflicht beim Anlegen: {felder}', { felder: on.join(', ') }) : T('Pflicht beim Anlegen: keine');
      }
      all.forEach(function (f) {
        var ci = cols[f] || { name: f, ok: false }, on = cur.indexOf(f) >= 0;
        var cb = HK.sp.sw(on); cb.id = 'hk-mem-req-' + f; cb.value = f; cb.disabled = !ci.ok && !on;
        var tag = !ci.ok ? el('span', 'es-tag es-tag-off hk-mem-cs', on ? T('Spalte fehlt – wird nicht verlangt') : T('Spalte fehlt')) : null;
        var l = lrow(ci.name || f, null, [tag, cb], cb.id, 'hk-check hk-mem-req-f'); l.dataset.f = f;
        sws.push({ cb: cb, f: f, name: ci.name || f });
        cb.addEventListener('change', function () {
          // aus allen Schaltern (nicht aus dem Stand beim Zeichnen): zwei schnelle Klicks vor der Antwort gehen beide mit
          var next = sws.filter(function (x) { return x.cb.checked; }).map(function (x) { return x.f; });
          cb.disabled = true; summary();
          put({ required: next }, next.length ? T('✓ Pflichtfelder gespeichert') : T('✓ Nichts mehr Pflicht'), cb.id);
        });
        fs.appendChild(l);
      });
      summary();
    }

    // Stand: "n von m Erinnerungen vorbereitet" bzw. Rueckfall ohne Embeddings. Die Teile, die sich beim Nachfragen
    // aendern (Zahl, "wird vorbereitet", Warnung, Knopf), haelt ui fest - updateState() aendert nur sie (offene ⓘ und
    // Auswahllisten bleiben offen).
    function state() {
      var s = d.status || {};
      ui = { source: s.source };
      var card = grp(T('Stand'));
      var p = el('p', 'hk-mem-state'); p.id = 'hk-mem-state';
      ui.text = document.createTextNode('');
      p.appendChild(ui.text);
      var row = el('div', 'es-row hk-mem-staterow'), l = el('div', 'es-row-l'), nm = el('div', 'es-row-n'); nm.appendChild(p); l.appendChild(nm); row.appendChild(l); card.appendChild(row);
      if (s.source === 'trigramm') {
        var fb = el('p', 'hk-hint hk-mem-fallback es-row-d');
        fb.appendChild(document.createTextNode(T('Auf diesem Server ist die Suche nach Bedeutung nicht eingerichtet. Saga sucht deshalb nach ähnlichen Wörtern – das findet weniger, funktioniert aber.') + ' '));
        var fi = info([T('Der Admin kann unter Admin › KI-Assistent › Embeddings einen Embedding-Dienst eintragen (z. B. Ollama im eigenen Netz). Danach bereitet Saga deine Erinnerungen von selbst vor.')], T('Was fehlt?'));
        fb.appendChild(fi.btn); l.appendChild(fb); row.appendChild(fi.box);
        updateState();
        return;
      }
      var si = info([T('Vorbereitet heißt: Saga hat für die Erinnerung ein Embedding berechnet (Modell: {model}) und findet sie nach Bedeutung. Neue und geänderte Erinnerungen bereitet Saga nach ein paar Sekunden von selbst vor.', { model: s.model || '?' })], T('Was heißt vorbereitet?'));
      p.appendChild(si.btn);
      ui.run = el('p', 'hk-hint hk-mem-run es-row-d', T('Wird gerade vorbereitet …'));
      ui.warn = el('p', 'hk-hint hk-mem-warn es-row-d', T('Der Dienst für die Suche nach Bedeutung ist gerade nicht erreichbar. Saga sucht solange nach ähnlichen Wörtern.'));
      ui.pend = el('p', 'hk-hint hk-mem-pend es-row-d', T('Noch nicht alle Erinnerungen sind vorbereitet. Ist der Dienst gerade nicht erreichbar, sucht Saga solange nach ähnlichen Wörtern.'));
      l.appendChild(ui.run); l.appendChild(ui.warn); l.appendChild(ui.pend);
      var act = el('div', 'es-row-c hk-actions'), go = el('button', 'btn', T('Jetzt vorbereiten')); go.type = 'button'; go.id = 'hk-mem-embed';
      ui.go = go;
      act.appendChild(go); row.appendChild(act); row.appendChild(si.box);
      go.addEventListener('click', function () {
        go.disabled = true; embedWait = true;
        status(msg, T('Wird vorbereitet …'));
        api('POST', '/api/account/memory/embed').then(function (x) {
          if (x && x.status) d.status = x.status;
          updateState();
          status(msg, T('✓ Wird vorbereitet – das kann ein paar Minuten dauern.'), 'ok'); polls = 0; grace = 5; schedulePoll();
        }, function (e) {
          embedWait = false;
          if (e.data && e.data.status) d.status = e.data.status;
          updateState();
          status(msg, e.data && e.data.code === 'embed_unreachable' ? T('Der Dienst für die Suche nach Bedeutung ist gerade nicht erreichbar – bitte später noch einmal.') : errText(e), 'err');
        });
      });
      updateState();
    }
    // 2601: Nickerchen - Schnappschuesse (Option in der Spalte "Art"), die der Assistent vor einer Pause ablegt
    function nap() {
      var sn = d.snapshot; if (!sn) return;
      var p = el('p', 'hk-hint es-sub hk-mem-nap-intro');
      p.appendChild(document.createTextNode(T('Vor einer Pause kann dein Assistent einen Schnappschuss ablegen – Stimmung, offene Fäden, letzter Gedanke – und beim nächsten Start daran anknüpfen.') + ' '));
      var ni = info([T('Dein Assistent ruft dafür das Werkzeug nap auf; beim Aufwachen (wake) bekommt er den neuesten Schnappschuss und was sich seitdem geändert hat. Schnappschüsse bleiben alle erhalten, tauchen aber nie als Erinnerung auf.')], T('Wie funktioniert das Nickerchen?'));
      p.appendChild(ni.btn);
      var g = HK.sp.group(T('Nickerchen')); g.box.insertBefore(p, g.card); g.box.insertBefore(ni.box, g.card); box.appendChild(g.box);
      var st = el('p', 'hk-mem-state hk-mem-nap'); st.id = 'hk-mem-nap';
      var cols = d.columns || {}, art = cols.art || {};
      if (!sn.found) {
        st.className = 'hk-hint hk-mem-napwarn hk-mem-nap'; st.setAttribute('role', 'note');
        st.textContent = art.ok ? T('Lege in der Spalte „{col}“ die Option „{opt}“ an, damit dein Assistent Schnappschüsse ablegen kann.', { col: art.name || 'Art', opt: sn.option })
          : T('Für Schnappschüsse braucht die Datenbank eine Auswahl-Spalte „{col}“ mit der Option „{opt}“.', { col: art.name || 'Art', opt: sn.option });
      } else if (!sn.count) {
        st.textContent = T('Noch kein Schnappschuss (Option „{opt}“).', { opt: sn.option });
      } else {
        st.textContent = T('{n} {n:Schnappschuss|Schnappschüsse}', { n: sn.count }) + (sn.latest ? ' · ' + T('zuletzt {when}', { when: when(sn.latest) }) : '');
      }
      g.card.appendChild(HK.sp.row(st, null, null, { cls: 'hk-mem-naprow' }));
    }
    // 2603: Schattenmodus (Probelauf) - misst nur, aendert keine Antwort. Stand/Aufbau aendert updateShadow() (ohne Neuaufbau).
    function shadow() {
      var sh = d.shadow; us = {}; if (!sh) return;
      var p = el('p', 'hk-hint es-sub hk-mem-shadow-txt');
      p.appendChild(document.createTextNode(T('Saga probiert im Hintergrund aus, ob verknüpfte Erinnerungen deinem Assistenten helfen würden. Antworten ändern sich nicht; gespeichert werden 30 Tage lang nur Zahlen und Stichworte, nie die Fragen.') + ' '));
      var si = info([T('Saga verknüpft ähnliche und oft gemeinsam gebrauchte Erinnerungen und merkt sich bei jedem Abruf, was zusätzlich aufgetaucht wäre. Meldet dein Assistent mit recall_used, was geholfen hat, werden diese Verknüpfungen stärker. Die Auswertung holt er mit shadow_report.'),
                     T('Erinnerungen mit „{name}“ werden nie verknüpft. Ausschalten behält Verknüpfungen und Spuren; Spuren verfallen nach 30 Tagen.', { name: ((d.columns || {}).sensibel || {}).name || 'Sensibel' })], T('Was misst der Schattenmodus?'));
      p.appendChild(si.btn);
      var g = HK.sp.group(T('Schattenmodus (Probelauf)')); g.box.insertBefore(p, g.card); g.box.insertBefore(si.box, g.card); box.appendChild(g.box);
      var sw = HK.sp.sw(!!sh.on); sw.id = 'hk-mem-shadow';
      us.state = el('span', 'hk-mem-state hk-mem-shadow-state'); us.state.id = 'hk-mem-shadow-state';
      us.run = el('span', 'hk-mem-shadow-run', T('Wird aufgebaut …'));
      var dd = el('span'); dd.appendChild(us.state); dd.appendChild(us.run);
      g.card.appendChild(lrow(T('Schattenmodus'), dd, sw, sw.id, 'hk-mem-shadowrow'));
      var fg = el('button', 'btn btn-danger', T('Spuren löschen')); fg.type = 'button'; fg.id = 'hk-mem-forget';
      var act = HK.sp.row(T('Spuren löschen'), null, fg, { cls: 'hk-actions hk-mem-forgetrow' });
      g.card.appendChild(act); us.act = act; us.go = fg;
      sw.addEventListener('change', function () {
        var on = sw.checked; sw.disabled = true;
        put({ shadow: on }, on ? T('✓ Schattenmodus an – Saga baut die Verknüpfungen auf.') : T('✓ Schattenmodus aus – Verknüpfungen und Spuren bleiben.'), sw.id);
      });
      fg.addEventListener('click', function () {
        var n = (d.shadow || {}).traces || 0;
        HK.ask({ title: T('Spuren löschen?'), text: T('{n} {n:Spur|Spuren} des Schattenmodus jetzt löschen? Die Verknüpfungen bleiben.', { n: n }),
                 ok: T('Löschen'), danger: true }).then(function (yes) {
          if (!yes || !fg.isConnected) { refocus(fg.id); return; }
          fg.disabled = true; put({ forget_traces: true }, T('✓ Spuren gelöscht'), fg.id);
        });
      });
      updateShadow();
    }
    function updateShadow() {
      var sh = (d && d.shadow) || {};
      if (!us.state) return;
      us.state.textContent = T('{n} {n:Verknüpfung|Verknüpfungen}', { n: sh.links || 0 }) + ' · ' + T('{n} {n:Spur|Spuren} (30 Tage)', { n: sh.traces || 0 });
      us.state.hidden = !sh.on && !sh.links && !sh.traces;
      us.run.hidden = !sh.running;
      us.act.hidden = !sh.traces;
      us.go.disabled = !sh.traces;
    }
    function updateState() {
      var s = (d && d.status) || {};
      if (!ui.text) return;
      if (s.source === 'trigramm') { ui.text.textContent = T('{n} {n:Erinnerung|Erinnerungen}', { n: s.rows || 0 }) + ' '; return; }
      ui.text.textContent = T('{n} von {m} Erinnerungen vorbereitet', { n: s.embedded || 0, m: s.rows || 0 }) + ' ';
      ui.run.hidden = !s.running;
      ui.warn.hidden = !s.error;
      ui.pend.hidden = !!(s.error || s.running || !s.rows || s.embedded >= s.rows);
      if (!s.running && embedWait && (s.error || s.embedded >= s.rows)) {
        embedWait = false;
        if (s.error) status(msg, T('Der Dienst für die Suche nach Bedeutung ist gerade nicht erreichbar – bitte später noch einmal.'), 'err');
      }
      ui.go.disabled = !!s.running || (embedWait && !s.error);
    }
    // Nachfragen, solange Saga vorbereitet; nach einer Aenderung kurz auch ohne "running" (der Auftrag startet entprellt).
    // Nur der Stand wird aktualisiert - neu gebaut wird nur, wenn sich mehr geaendert hat (andere Datenbank, Quelle, Spalten).
    function schedulePoll() {
      clearTimeout(poll);
      var s = d && d.status, sr = !!(d && d.shadow && d.shadow.running);
      if (!sec.isConnected || !d || !d.db || !s) return;
      var emb = s.source === 'embeddings' && (s.running || embedWait || (grace > 0 && s.embedded < s.rows));
      if (!emb && !sr && shGrace <= 0) return;       // 2603: auch solange die Verknuepfungen aufgebaut werden
      if (!s.running && !sr) grace--;
      if (!sr && shGrace > 0) shGrace--;
      // 2621: laeuft es laut Server noch, nach POLL_MAX seltener weiterfragen (sonst bleibt „Wird aufgebaut …“ stehen)
      var slow = ++polls > POLL_MAX;
      if (slow) { embedWait = false; updateState(); if (!sr && !s.running) return; }
      poll = setTimeout(function () {
        if (!sec.isConnected) return;
        api('GET', '/api/account/memory').then(function (x) {
          var same = x.db && d.db && x.db.id === d.db.id && (x.status || {}).source === ui.source
            && JSON.stringify(x.columns) === JSON.stringify(d.columns) && ((x.core || {}).id === (d.core || {}).id)
            && JSON.stringify(x.snapshot) === JSON.stringify(d.snapshot) && !!(x.shadow || {}).on === !!(d.shadow || {}).on;
          d = x;
          if (same) { updateState(); updateShadow(); } else render();
          schedulePoll();
        }, function () {});
      }, slow ? POLL_MS * 10 : POLL_MS);
    }
    load().then(function () { schedulePoll(); });
  }

  window.HKMemory = { section: section };
})();
