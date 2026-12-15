// Saga - persoenliches Backup (2.3): Einstellungen -> Reiter "Mein Backup" (static/settings.js ruft HKBackup.section(body)
// auf). Eigenes Ziel (Nextcloud per Login Flow v2 oder WebDAV), eigener age-Schluessel, Auswahl, Zeitplan, "Jetzt sichern",
// Backups im Ziel, Einspielen ins eigene Konto. Der private Schluessel wird nur einmal angezeigt (Erzeugen) bzw. nur fuer
// den Einspiel-Vorgang mitgeschickt. Alle Texte per textContent. Braucht static/common.js.
(function () {
  'use strict';
  var HK = window.HK; if (!HK || !document.getElementById('hk-user')) return;
  var el = HK.el, api = HK.api;
  var CATS = [['pages', T('Seiten und Unterseiten (inkl. Datenbanken mit Einträgen)')], ['templates', T('Vorlagen')], ['archive', T('Archiv')],
              ['trash', T('Papierkorb')], ['versions', T('Versionen')], ['files', T('Eigene Dateien und Bilder')],
              ['comments', T('Eigene Kommentare auf eigenen Seiten')],
              ['comments_others', T('Kommentare anderer Personen auf meinen Seiten')], ['tasks', T('Aufgaben')], ['bookmarks', T('Lesezeichen')],
              ['settings', T('Profil und Einstellungen')]];
  var WD = [T('Montag'), T('Dienstag'), T('Mittwoch'), T('Donnerstag'), T('Freitag'), T('Samstag'), T('Sonntag')];
  // 3681 (Scheibe 3): Ausstehendes des Zeitplans (Uhrzeit, Backups behalten; entprellt 600 ms) beim Verlassen der Seite sofort
  // schicken - Neuladen oder Schliessen binnen 0,6 s verliert sonst den Wert. common.js schaltet dann keepalive an (leave()).
  var PEND = [];
  window.addEventListener('pagehide', function () { PEND.forEach(function (f) { f(); }); });

  function size(n) {
    if (n == null) return '?';
    var u = ['B', 'KB', 'MB', 'GB', 'TB'], i = 0; n = +n;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i ? n.toFixed(1) : String(n)) + ' ' + u[i];
  }
  function when(ts) { return ts ? new Date(ts * 1000).toLocaleString() : '–'; }
  function field(label, input) { var l = el('label', 'hk-field'); l.appendChild(el('span', null, label)); l.appendChild(input); return l; }
  function input(type, ph, v) { var i = el('input', 'hk-in'); i.type = type; if (ph) i.placeholder = ph; if (v != null) i.value = v; return i; }
  function button(txt, primary) { var b = el('button', primary ? 'btn btn-primary' : 'btn', txt); b.type = 'button'; return b; }
  function bar() { var b = el('div', 'hk-actions'); for (var i = 0; i < arguments.length; i++) b.appendChild(arguments[i]); return b; }
  function msgBox() { return el('p', 'hk-status'); }
  function say(m, text, ok) { m.textContent = text || ''; m.className = 'hk-status' + (text ? (ok ? ' ok' : ' err') : '') + (m.dataset.m ? ' sp-card-m' : ''); }

  function section(body) {
    var sec = el('section', 'hk-set hk-set-backup'); body.appendChild(sec);
    sec.appendChild(el('h3', null, T('Mein Backup')));
    var lead = el('p', 'hk-hint sp-lead', T('Sichert deinen eigenen Arbeitsbereich verschlüsselt in deine Nextcloud oder ein anderes WebDAV-Ziel.') + ' '),
        lm = HK.sp.more(T('Mehr dazu'), T('Sichere deinen eigenen Workspace verschlüsselt in deine eigene Nextcloud oder ein anderes WebDAV-Ziel. Enthalten ist nur, was dir gehört – was andere mit dir geteilt haben, bleibt außen vor. Lesbar nur mit deinem privaten Schlüssel, auch ohne Saga.'));
    lead.appendChild(lm.link); sec.appendChild(lead); sec.appendChild(lm.text);
    var box = el('div', 'ub'); sec.appendChild(box);
    var timer = null, S = null;
    function poll(ms) { clearTimeout(timer); timer = setTimeout(function () { if (document.contains(sec)) load(); }, ms); }
    function load() {
      return api('GET', '/api/account/backup?pages=1').then(function (s) { S = s; draw(); })
        .catch(function (e) { box.textContent = T('Nicht geladen: {err}', { err: e.message }); });
    }

    function draw() {
      var s = S; box.textContent = '';
      if (!s.allowed) { box.appendChild(el('p', 'hk-status err', T('Persönliche Backups sind auf diesem Server abgeschaltet.'))); return; }
      var done = [!!(s.target && s.target.allowed !== false), s.keys.length > 0, s.schedule !== 'off'];
      box.appendChild(statusCard(s, done));
      var g1 = HK.sp.group(T('Einrichten')); g1.box.classList.add('ub-g-setup'); box.appendChild(g1.box);
      g1.card.appendChild(step(1, T('Ziel verbinden'), T('Nextcloud: nur die Adresse eingeben, die Anmeldung läuft dann dort.'), done[0], targetPart(s)));
      g1.card.appendChild(step(2, T('Schlüssel hinterlegen'), T('Dein öffentlicher Schlüssel verschlüsselt das Backup. Den privaten behältst nur du.'), done[1], keyPart(s)));
      g1.card.appendChild(step(3, T('Zeitplan wählen'), T('Wie oft Saga von selbst sichert.'), done[2], planPart(s)));
      var g2 = HK.sp.group(T('Status')); g2.box.classList.add('ub-g-status'); box.appendChild(g2.box); statusPart(s, g2.card);
      var g3 = HK.sp.group(T('Was gesichert wird')); g3.box.classList.add('ub-g-content'); box.appendChild(g3.box); contentPart(s, g3.card);
      var g4 = HK.sp.group(T('Backup einspielen'), T('Spielt ein persönliches Backup in DEIN Konto ein – als neue Seiten (Verweise, Datenbanken und Bilder werden angepasst). Bestehende Seiten bleiben unverändert.'));
      g4.box.classList.add('ub-g-restore'); box.appendChild(g4.box); restorePart(s, g4.card);
      if (s.running || s.flow.state === 'wait') poll(3000);
    }

    // Schritt (W4): Nummer bzw. Haken, Titel, ein Satz und der Inhalt des Schritts
    function step(n, title, desc, ok, content) {
      var r = el('div', 'sp-step' + (ok ? ' sp-step-ok' : '')), num = el('span', 'sp-step-n');
      if (ok && HK.iconBox) { num.appendChild(HK.iconBox('i:check', 'sp-step-ck', 16)); num.setAttribute('role', 'img'); num.setAttribute('aria-label', T('Erledigt##Schritt')); }
      else num.textContent = String(n);
      var b = el('div', 'sp-step-b'), h = el('div', 'sp-row-n'); h.appendChild(el('span', null, title));
      if (ok) { h.appendChild(document.createTextNode(' ')); h.appendChild(HK.sp.tag('ok', T('Erledigt##Schritt'))); }
      b.appendChild(h); b.appendChild(el('div', 'sp-row-d', desc)); b.appendChild(content);
      r.appendChild(num); r.appendChild(b); return r;
    }

    // --- Statuskarte oben: Etikett in Worten ---
    function statusCard(s, done) {
      var n = done.filter(Boolean).length, last = s.runs[0], failed = !s.running && last && last.finished && !last.ok;
      var kind = s.running ? 'off' : failed ? 'bad' : !s.ready ? 'warn' : 'ok';
      var title = s.running ? T('Backup läuft') : failed ? T('Das letzte Backup ist fehlgeschlagen') : !s.ready ? T('Noch nicht eingerichtet') : T('Backup ist eingerichtet');
      var desc = s.running ? ((last && last.step) || '…') : failed ? last.error : !s.ready ? T('Es fehlen noch Ziel und Schlüssel. Danach kann Saga sichern.')
        : (s.last_ok ? T('Letztes erfolgreiches Backup: {date}', { date: when(s.last_ok) }) : T('Noch kein Backup gemacht.'));
      var c = el('div', 'sp-status ub-state sp-status-' + (kind === 'bad' ? 'warn' : kind)); c.setAttribute('role', 'status');
      if (HK.iconBox) { var ic = HK.iconBox('i:' + (s.ready && !failed ? 'download' : 'shield'), 'sp-status-ic', 20); ic.setAttribute('aria-hidden', 'true'); c.appendChild(ic); }
      var tx = el('div', 'sp-status-l'), h = el('div', 'sp-status-t');
      h.appendChild(el('span', null, title)); h.appendChild(HK.sp.tag(kind, failed ? T('Fehler') : T('{n} von 3 Schritten', { n: n })));
      tx.appendChild(h); tx.appendChild(el('div', 'sp-row-d', desc)); c.appendChild(tx); return c;
    }

    // --- Status + Jetzt sichern ---
    function statusPart(s, card) {
      card.appendChild(HK.sp.row(T('Letztes erfolgreiches Backup'), null, el('span', 'sp-row-v', s.last_ok ? when(s.last_ok) : T('noch keines'))));
      card.appendChild(HK.sp.row(T('Nächster Lauf'), null, el('span', 'sp-row-v', s.next ? when(s.next) : T('Zeitplan aus'))));
      var last = s.runs[0];
      if (s.running && last) card.appendChild(el('p', 'hk-status sp-card-m', '⏳ ' + T('Backup läuft:') + ' ' + (last.step || '…')));
      else if (last && last.finished && !last.ok) card.appendChild(el('p', 'hk-status err sp-card-m', '✗ ' + last.error));
      var m = msgBox(), go = button(T('Jetzt sichern'), true);
      m.classList.add('sp-card-m'); m.dataset.m = '1';
      go.disabled = !s.ready || s.running; go.id = 'ub-run';
      go.addEventListener('click', function () {
        go.disabled = true; say(m, T('Gestartet …'), true);
        api('POST', '/api/account/backup/run').then(function () { poll(1500); }).catch(function (e) { say(m, e.message); go.disabled = false; });
      });
      var show = button(T('Backups im Ziel anzeigen'));
      show.disabled = !s.target;
      var list = el('div', 'ub-remote sp-pad');
      show.addEventListener('click', function () { remoteList(list, m); });
      // Letzte Laeufe: eine Zeile je Lauf mit Etikett in Worten; ohne Laeufe eine ruhige Zeile
      var rr = HK.sp.row(T('Letzte Läufe'), null, el('span', 'sp-row-v', s.runs.length ? '' : T('noch keine')));
      rr.classList.add('ub-runs-row');
      if (s.runs.length) {
        var ul = el('ul', 'ub-runs-l');
        s.runs.slice(0, 5).forEach(function (r) {
          var li = el('li'), tg = r.ok ? HK.sp.tag('ok', T('ok')) : r.finished ? HK.sp.tag('bad', T('fehlgeschlagen')) : HK.sp.tag('warn', T('läuft'));
          li.appendChild(el('span', 'ub-run-t', when(r.started))); li.appendChild(tg);
          li.appendChild(el('span', 'ub-run-d', r.ok ? size(r.size) : r.finished ? (r.error || '') : (r.step || '')));
          ul.appendChild(li);
        });
        rr.querySelector('.sp-row-v').replaceWith(ul);
      }
      card.appendChild(rr);
      card.appendChild(m); card.appendChild(list);
      var ft = el('div', 'sp-card-f');
      ft.appendChild(el('span', 'sp-card-fh', s.ready ? T('Sichert sofort, unabhängig vom Zeitplan.') : T('„Jetzt sichern“ geht, sobald Schritt 1 und 2 erledigt sind.')));
      ft.appendChild(show); ft.appendChild(go); card.appendChild(ft);
    }

    function remoteList(list, m) {
      list.textContent = T('Lade …');
      api('GET', '/api/account/backup/remote').then(function (d) {
        list.textContent = '';
        if (!d.items.length) { list.appendChild(el('p', 'hk-hint', T('Noch keine Backups im Ziel.'))); return; }
        var ul = el('ul', 'ub-runs');
        d.items.forEach(function (x) {
          var li = el('li');
          li.appendChild(el('code', null, x.name));
          li.appendChild(document.createTextNode(' · ' + size(x.size) + (x.complete ? '' : ' · ' + T('unvollständig'))));
          if (x.complete) {
            var a = el('a', 'ub-link', T('Herunterladen')); a.href = '#';
            a.addEventListener('click', function (e) {          // mit X-Saga (API), dann als Datei speichern
              e.preventDefault(); say(m, T('Lade …'), true);
              fetch('/api/account/backup/remote/' + encodeURIComponent(x.name), { credentials: 'same-origin', headers: { 'X-Saga': '1' } })
                .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.blob(); })
                .then(function (b) {
                  var u = URL.createObjectURL(b), d = el('a'); d.href = u; d.download = x.name; document.body.appendChild(d); d.click(); d.remove();
                  setTimeout(function () { URL.revokeObjectURL(u); }, 60000); say(m, '');
                }).catch(function (err) { say(m, err.message); });
            });
            li.appendChild(document.createTextNode(' · ')); li.appendChild(a);
          }
          ul.appendChild(li);
        });
        list.appendChild(ul);
      }).catch(function (e) { list.textContent = ''; say(m, e.message); });
    }

    // --- Schritt 1: Ziel ---
    function targetPart(s) {
      var w = el('div', 'ub-part ub-target');
      var m = msgBox();
      if (s.flow.state === 'wait' && s.flow.login) {
        w.appendChild(el('p', null, T('Nextcloud gefunden. Melde dich dort an und erlaube den Zugriff – Saga bekommt ein eigenes App-Passwort (dein Passwort sieht Saga nie).')));
        var a = el('a', 'btn btn-primary', T('In Nextcloud anmelden') + ' ↗'); a.href = s.flow.login; a.target = '_blank'; a.rel = 'noopener noreferrer';
        var cancel = button(T('Abbrechen'));
        cancel.addEventListener('click', function () { api('POST', '/api/account/backup/flow/cancel').then(load); });
        w.appendChild(bar(a, cancel));
        return w;
      }
      if (s.flow.message) say(m, s.flow.message);
      else if (s.flow.state === 'ok') say(m, T('Nextcloud verbunden.'), true);
      if (s.target) {
        var t = s.target;
        w.appendChild(el('p', 'ub-target-i', (t.kind === 'nextcloud' ? 'Nextcloud' : 'WebDAV') + ' · ' + t.address + (t.user ? ' · ' + t.user : '') +
          ' · ' + T('Ordner') + ' „' + t.folder + '“' + (t.flow ? ' · ' + T('App-Passwort (Login Flow)') : '')));
        if (!t.allowed) w.appendChild(el('p', 'hk-status err', T('Das Ziel ist nicht (mehr) erlaubt – bitte neu verbinden.')));
        var test = button(T('Verbindung prüfen')), off = button(T('Trennen'), false); off.classList.add('btn-danger');
        test.addEventListener('click', function () {
          say(m, T('Prüfe …'), true);
          api('POST', '/api/account/backup/test').then(function (d) {
            say(m, T('Verbindung in Ordnung. Frei im Ziel: {free}.', { free: d.free == null ? T('unbekannt') : size(d.free) }), true);
          }).catch(function (e) { say(m, e.message); });
        });
        off.addEventListener('click', function () {
          HK.ask({ title: T('Ziel trennen?'), text: T('Vorhandene Backups im Ziel bleiben erhalten. Ein App-Passwort aus dem Nextcloud-Login wird widerrufen.'), ok: T('Trennen'), danger: true })
            .then(function (yes) { if (yes) api('DELETE', '/api/account/backup/target').then(load).catch(function (e) { say(m, e.message); }); });
        });
        w.appendChild(bar(test, off)); w.appendChild(m);
        return w;
      }
      var url = input('url', 'https://cloud.example.org'), user = input('text', ''), pw = input('password', ''), folder = input('text', '', 'Saga-Backup');
      user.autocomplete = 'off'; pw.autocomplete = 'new-password'; url.setAttribute('aria-label', T('Adresse'));
      var go = button(T('Verbinden'), true), row = el('div', 'ub-urlrow'); row.appendChild(url); row.appendChild(go); w.appendChild(row);
      var ex = HK.sp.more(T('Anderes WebDAV-Ziel mit Benutzer und Passwort'), T('Anderes WebDAV: Adresse des Ordners plus Benutzer und Passwort. Nur https-Adressen im Internet (interne Server nur, wenn der Admin sie freigibt).'));
      w.appendChild(el('p', 'sp-step-l')).appendChild(ex.link);
      var more = el('div', 'ub-more'); more.hidden = true;
      more.appendChild(field(T('Benutzer'), user)); more.appendChild(field(T('Passwort'), pw)); more.appendChild(field(T('Ordner'), folder));
      ex.link.addEventListener('click', function () { more.hidden = ex.text.hidden; });
      w.appendChild(ex.text); w.appendChild(more);
      go.addEventListener('click', function () {
        say(m, T('Prüfe …'), true); go.disabled = true;
        api('POST', '/api/account/backup/connect', { url: url.value.trim(), user: user.value.trim(), password: pw.value, folder: folder.value.trim() })
          .then(function (d) {
            pw.value = '';
            if (d.flow) window.open(d.flow, '_blank', 'noopener');
            load();
          }).catch(function (e) { say(m, e.message); go.disabled = false; });
      });
      w.appendChild(m);
      return w;
    }

    // --- Schritt 2: Schluessel ---
    function keyPart(s) {
      var w = el('div', 'ub-part ub-keys');
      var m = msgBox();
      if (s.keys.length) {
        var ul = el('ul', 'ub-runs');
        s.keys.forEach(function (k) {
          var li = el('li'); li.appendChild(el('code', null, k.short)); li.appendChild(document.createTextNode(' · ' + k.fp + ' '));
          var rm = el('button', 'btn ub-sm', T('Entfernen')); rm.type = 'button';
          rm.addEventListener('click', function () {
            HK.ask({ title: T('Schlüssel entfernen?'), text: T('Neue Backups sind dann nicht mehr mit ihm lesbar. Ältere Backups bleiben mit ihm lesbar.'), ok: T('Entfernen'), danger: true })
              .then(function (yes) { if (yes) api('DELETE', '/api/account/backup/key/' + encodeURIComponent(k.fp)).then(load); });
          });
          li.appendChild(rm); ul.appendChild(li);
        });
        w.appendChild(ul);
      } else w.appendChild(el('p', 'hk-hint', T('Noch kein Schlüssel – ohne Schlüssel sichert Saga nicht.')));
      var gen = button(T('Schlüsselpaar erzeugen')), area = el('div');
      gen.disabled = !s.age_ok;
      gen.addEventListener('click', function () {
        api('POST', '/api/account/backup/key/generate').then(function (d) { showNewKey(area, d, m); gen.hidden = true; }).catch(function (e) { say(m, e.message); });
      });
      var own = HK.sp.more(T('Eigenen öffentlichen Schlüssel eintragen …'), '');
      own.text.remove();
      var pub = el('textarea', 'hk-in ub-key'); pub.rows = 2; pub.placeholder = 'age1…'; pub.spellcheck = false;
      var add = button(T('Hinzufügen')), ownBox = el('div', 'ub-more'); ownBox.hidden = true;
      ownBox.appendChild(field(T('Eigenen öffentlichen Schlüssel eintragen'), pub)); ownBox.appendChild(bar(add));
      own.link.addEventListener('click', function () { ownBox.hidden = !ownBox.hidden; if (!ownBox.hidden) pub.focus(); });
      add.addEventListener('click', function () {
        api('POST', '/api/account/backup/key', { key: pub.value }).then(function () { pub.value = ''; load(); }).catch(function (e) { say(m, e.message); });
      });
      var acts = bar(gen); acts.appendChild(own.link); w.appendChild(acts); w.appendChild(area); w.appendChild(ownBox); w.appendChild(m);
      return w;
    }

    function showNewKey(area, d, m) {
      area.textContent = '';
      area.appendChild(el('p', null, T('Neuer privater Schlüssel – wird nur jetzt angezeigt und von Saga nicht gespeichert:')));
      var ta = el('textarea', 'hk-in ub-key'); ta.readOnly = true; ta.rows = 4; ta.value = d.private; ta.spellcheck = false;
      area.appendChild(ta);
      var dl = el('a', 'btn', T('Als Datei herunterladen'));
      dl.href = URL.createObjectURL(new Blob([d.private], { type: 'text/plain' })); dl.download = d.filename;
      area.appendChild(bar(dl));
      area.appendChild(el('p', 'hk-hint', T('Lege ihn an einem sicheren Ort ab (Passwort-Manager, Ausdruck) – nicht auf diesem Server. Ohne ihn lassen sich deine Backups nicht wiederherstellen.')));
      var last = input('text', ''); last.maxLength = 6; last.autocomplete = 'off';
      area.appendChild(field(T('Zur Bestätigung: die letzten 6 Zeichen des privaten Schlüssels'), last));
      var ok = button(T('Schlüssel ist sicher abgelegt – eintragen'), true), drop = button(T('Verwerfen'));
      ok.addEventListener('click', function () {
        api('POST', '/api/account/backup/key/confirm', { last6: last.value.trim() }).then(function () { ta.value = ''; URL.revokeObjectURL(dl.href); load(); })
          .catch(function (e) { say(m, e.message); });
      });
      drop.addEventListener('click', function () { api('POST', '/api/account/backup/key/confirm', { drop: true }).then(load); });
      area.appendChild(bar(ok, drop));
    }

    // --- Inhalt: Kategorien (Schalter, jeder schickt nur sich selbst: PUT fuehrt cats zusammen) + ausgeschlossene Seitenbaeume ---
    function contentPart(s, card) {
      var m = msgBox(); m.classList.add('sp-card-m'); m.dataset.m = '1'; m.setAttribute('role', 'status');
      CATS.forEach(function (c) {
        var hint = c[0] === 'comments_others' ? T('Standard aus – die Kommentare gehören den Personen, die sie geschrieben haben.') : null;
        var cb = HK.sp.sw(s.cats[c[0]]); cb.dataset.cat = c[0];
        cb.addEventListener('change', function () {
          var body = { cats: {} }; body.cats[c[0]] = cb.checked; cb.disabled = true; say(m, '');
          api('PUT', '/api/account/backup/settings', body).then(function (d) { S = Object.assign(S, d); say(m, T('✓ Gespeichert'), true); })
            .catch(function (e) { cb.checked = !cb.checked; say(m, e.message); }).then(function () { cb.disabled = false; });
        });
        card.appendChild(HK.sp.row(c[1], hint, cb, { label: true, cls: 'ub-cat' }));
      });
      card.appendChild(m);
      card.appendChild(el('p', 'hk-hint sp-pad', T('Nie enthalten: Seiten und Dateien anderer Personen (auch „Mit mir geteilt“) und Chats – sie sind Ende-zu-Ende-verschlüsselt und gehören allen Beteiligten.')));
      var g = HK.sp.group(T('Seiten nicht sichern')); g.box.classList.add('ub-g-exclude'); box.appendChild(g.box);
      var ex = (s.exclude || []).slice(), byId = {};
      (s.pages || []).forEach(function (p) { byId[p.id] = p; });
      var list = el('ul', 'ub-runs sp-pad');
      function saveEx() {
        api('PUT', '/api/account/backup/settings', { exclude: ex }).then(function (d) { S = Object.assign(S, d); say(m, T('✓ Gespeichert'), true); }).catch(function (e) { say(m, e.message); });
      }
      function drawEx() {
        list.textContent = '';
        if (!ex.length) list.appendChild(el('li', 'hk-hint', T('Keine – alle eigenen Seiten werden gesichert.')));
        ex.forEach(function (id, i) {
          var p = byId[id], li = el('li', null, (p ? (p.icon ? p.icon + ' ' : '') + (p.title || T('Unbenannt')) : '#' + id) + ' ' + T('(mit Unterseiten)') + ' ');
          var rm = el('button', 'btn ub-sm', '✕'); rm.type = 'button'; rm.setAttribute('aria-label', T('Entfernen'));
          rm.addEventListener('click', function () { ex.splice(i, 1); drawEx(); saveEx(); });
          li.appendChild(rm); list.appendChild(li);
        });
      }
      drawEx(); g.card.appendChild(list);
      var sel = el('select', 'hk-in'), o0 = el('option', null, T('– Seite wählen –')); o0.value = ''; sel.appendChild(o0);
      var kids = {};
      (s.pages || []).forEach(function (p) { var k = byId[p.parent] ? p.parent : 0; (kids[k] = kids[k] || []).push(p); });
      (function walk(k, d) {
        (kids[k] || []).forEach(function (p) {
          var o = el('option', null, '  '.repeat(d) + (p.icon ? p.icon + ' ' : '') + (p.title || T('Unbenannt'))); o.value = String(p.id); sel.appendChild(o);
          if (d < 12) walk(p.id, d + 1);
        });
      })(0, 0);
      sel.addEventListener('change', function () { var v = +sel.value; if (v && ex.indexOf(v) < 0) { ex.push(v); drawEx(); saveEx(); } sel.value = ''; });
      g.card.appendChild(HK.sp.row(T('Ausschließen'), null, sel, { label: true }));
    }

    // --- Schritt 3: Zeitplan (Auswahlen und Felder speichern sofort, jedes nur sich selbst) ---
    function planPart(s) {
      var w = el('div', 'ub-part ub-plan');
      var sel = el('select', 'hk-in');
      [['off', T('aus')], ['weekly', T('wöchentlich')], ['daily', T('täglich')]].forEach(function (o) {
        var x = el('option', null, o[1]); x.value = o[0]; x.disabled = o[0] === 'daily' && s.limits.max_schedule === 'weekly'; sel.appendChild(x);
      });
      sel.value = s.schedule;
      var tm = input('time', '', s.time), wd = el('select', 'hk-in');
      WD.forEach(function (n, i) { var x = el('option', null, n); x.value = String(i); wd.appendChild(x); });
      wd.value = String(s.weekday);
      var keep = input('number', '', s.keep); keep.min = 1; keep.max = 60;
      var m = msgBox(); m.setAttribute('role', 'status');
      var wdf = field(T('Wochentag'), wd), tmf = field(T('Uhrzeit'), tm);
      function vis() { wdf.hidden = sel.value !== 'weekly'; tmf.hidden = sel.value === 'off'; }
      sel.addEventListener('change', vis); vis();
      function put(b, ctl) {
        say(m, ''); if (ctl) ctl.disabled = true;
        api('PUT', '/api/account/backup/settings', b).then(function (d) { S = Object.assign(S, d); say(m, T('✓ Gespeichert'), true); if (b.schedule !== undefined) { HK.toast(T('✓ Gespeichert')); load(); } })
          .catch(function (e) { say(m, e.message); }).then(function () { if (ctl) ctl.disabled = false; });
      }
      // Uhrzeit und Zahl: entprellt speichern und das Feld nicht sperren. Chromium meldet "change" schon nach jedem Teil der
      // Uhrzeit (Stunde, Minute) und bei jedem Pfeil im Zahlenfeld; gesperrt verlor das Feld den Fokus, und statt 07:30 blieb 00:40.
      // Ausstehendes sofort schicken: beim Verlassen des Felds und vor einem Zeitplanwechsel (der laedt neu und baut die Felder
      // neu auf - sonst zeigten sie den alten Wert, waehrend der neue erst danach gespeichert wird)
      var pend = PEND = [];
      function later(ctl, body) {
        var tmr = null;
        function now() { if (!tmr) return; clearTimeout(tmr); tmr = null; var b = body(); if (b) put(b, null); }
        ctl.addEventListener('change', function () { clearTimeout(tmr); tmr = setTimeout(now, 600); });
        ctl.addEventListener('blur', now); pend.push(now);
      }
      sel.addEventListener('change', function () { pend.forEach(function (f) { f(); }); put({ schedule: sel.value }, sel); });
      later(tm, function () { return /^\d\d:\d\d$/.test(tm.value) ? { time: tm.value } : null; });
      wd.addEventListener('change', function () { put({ weekday: +wd.value }, wd); });
      later(keep, function () { return keep.value !== '' ? { keep: +keep.value } : null; });
      var f = el('div', 'ub-planf');
      f.appendChild(field(T('Automatisch sichern'), sel)); f.appendChild(wdf); f.appendChild(tmf); f.appendChild(field(T('Backups behalten'), keep));
      w.appendChild(f);
      w.appendChild(el('p', 'hk-hint', T('Die neuesten Backups bleiben im Ziel, ältere löscht Saga. Höchstens {mb} MB je Backup.', { mb: s.limits.max_mb })));
      w.appendChild(m);
      return w;
    }

    // --- Einspielen ---
    function restorePart(s, card) {
      var w = el('div', 'sp-pad ub-part');
      var file = el('input', 'hk-in'); file.type = 'file'; file.accept = '.age,.zip';
      w.appendChild(field(T('Backup-Datei'), file));
      var remote = el('select', 'hk-in'), r0 = el('option', null, T('– oder aus dem eigenen Ziel –')); r0.value = ''; remote.appendChild(r0);
      if (s.target) {
        api('GET', '/api/account/backup/remote').then(function (d) {
          d.items.filter(function (x) { return x.complete; }).forEach(function (x) { var o = el('option', null, x.name); o.value = x.name; remote.appendChild(o); });
        }).catch(function () {});
        w.appendChild(field(T('Aus dem Ziel'), remote));
      }
      var key = el('textarea', 'hk-in ub-key'); key.rows = 3; key.placeholder = 'AGE-SECRET-KEY-1…'; key.spellcheck = false; key.autocomplete = 'off';
      w.appendChild(field(T('Privater Schlüssel'), key));
      w.appendChild(el('p', 'hk-hint', T('Der private Schlüssel geht nur für diesen Vorgang an den Server und wird nicht gespeichert. Für ein schon entschlüsseltes .zip nicht nötig.')));
      card.appendChild(w);
      var fo = HK.sp.sw(true), tr = HK.sp.sw(false), ta = HK.sp.sw(false), bm = HK.sp.sw(false), ko = HK.sp.sw(false);
      [[T('In eine neue Seite „Wiederhergestellt <Datum>“'), fo], [T('Papierkorb mit einspielen'), tr], [T('Aufgaben übernehmen'), ta], [T('Lesezeichen übernehmen'), bm], [T('Chat-Kontakte übernehmen'), ko]]
        .forEach(function (x) { card.appendChild(HK.sp.row(x[0], null, x[1], { label: true })); });
      var m = msgBox(), go = button(T('Einspielen'), true);
      m.classList.add('sp-card-m'); m.dataset.m = '1'; m.setAttribute('role', 'status');
      go.addEventListener('click', function () {
        var f = file.files && file.files[0];
        if (!f && !remote.value) { say(m, T('Bitte eine Backup-Datei wählen.')); return; }
        var opts = { key: key.value, folder: fo.checked, trash: tr.checked, tasks: ta.checked, bookmarks: bm.checked, contacts: ko.checked };
        go.disabled = true; say(m, f ? T('Lade hoch …') : T('Hole aus dem Ziel …'), true);
        var first = f ? fetch('/api/account/backup/restore/upload', { method: 'POST', credentials: 'same-origin', headers: { 'X-Saga': '1', 'Content-Type': 'application/octet-stream' }, body: f })
          .then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok) throw new Error(d.error || ('HTTP ' + r.status)); return d; }); })
          .then(function (d) { opts.token = d.token; }) : Promise.resolve((opts.remote = remote.value));
        first.then(function () { say(m, T('Spiele ein …'), true); return api('POST', '/api/account/backup/restore', opts); })
          .then(function (d) {
            key.value = ''; go.disabled = false;
            say(m, T('Eingespielt: {pages} Seiten, {files} Dateien.', { pages: d.pages, files: d.files }), true);
            if (window.HKNotes && HKNotes.reloadTree) HKNotes.reloadTree();
          }).catch(function (e) { say(m, e.message); go.disabled = false; });
      });
      card.appendChild(m);
      var ft = el('div', 'sp-card-f'); ft.appendChild(el('span', 'sp-card-fh', T('Bestehende Seiten bleiben unverändert.'))); ft.appendChild(go); card.appendChild(ft);
    }

    load();
  }

  window.HKBackup = { section: section };
})();
