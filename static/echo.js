// Saga (Bugs-DB 3255, E2): Echo-Dots am EchoMuse-Controller in Einstellungen > Raumdisplays. static/raumdisplay.js ruft
// HKEcho auf: laden() einmal je Aufbau, wartend(...) unter den Karten, karte(...) fuer Raumgeraete mit art "echo".
// APIs (saga/echo_geraete.py): GET /api/settings/echo, POST /api/settings/echo/freigeben, PATCH/DELETE /api/settings/echo/{id},
// GET/PUT .../{id}/config, POST .../{id}/koppeln, POST .../{id}/sendspin/token. Alle Texte per textContent.
(function () {
  'use strict';
  var HK = window.HK; if (!HK || !document.getElementById('hk-user')) return;
  var el = HK.el, api = HK.api, T = window.T;
  var seq = 0;

  function status(box, txt, cls) { box.textContent = txt || ''; box.className = 'hk-status' + (cls ? ' ' + cls : ''); }
  function errText(e) { return (e && e.message) || T('Fehler'); }
  function actions() { return el('div', 'hk-actions hk-rd-act'); }
  function btn(label, cls) { var b = el('button', 'btn' + (cls ? ' ' + cls : ''), label); b.type = 'button'; return b; }
  function field(label, input, hint) {
    var l = el('label', 'hk-field'); input.id = input.id || 'hk-echo-f' + (++seq); l.htmlFor = input.id;
    l.appendChild(el('span', null, label)); l.appendChild(input);
    if (hint) l.appendChild(el('small', null, hint));
    return l;
  }
  function text(val, max, ph) {
    var i = el('input', 'hk-in'); i.type = 'text'; i.value = val || ''; i.maxLength = max; i.autocomplete = 'off';
    if (ph) i.placeholder = ph; return i;
  }
  function schalter(label, an) {
    var l = el('label', 'hk-avset-row'), s = el('input', 'hk-switch'); s.type = 'checkbox'; s.setAttribute('role', 'switch');
    s.id = 'hk-echo-s' + (++seq); s.checked = !!an; l.htmlFor = s.id;
    l.appendChild(el('span', null, label)); l.appendChild(s); return { el: l, input: s };
  }
  function zustandText(z) {
    return ({ verbunden: T('Sprachassistent verbunden'), verbindet: T('Verbindet …'),
      belegt: T('Belegt: Ein anderer Sprachassistent (z. B. Home Assistant) ist mit diesem Echo verbunden.'),
      getrennt: T('Getrennt – Saga versucht es weiter.'), kann_nicht: T('Die Firmware dieses Echos kann keine Sprachrunden über Saga.'),
      aus: T('Keine Verbindung – der Echo ist beim Controller offline.') })[z] || z;
  }

  function laden() { return api('GET', '/api/settings/echo').catch(function () { return null; }); }

  // Kurzform der Seriennummer fuer Saetze und Titel: "G0…1234"
  function kurz(id) { id = String(id || ''); return id.length > 8 ? id.slice(0, 2) + '…' + id.slice(-4) : id; }
  function seit(sec) { return HK.relTime ? HK.relTime(sec - Date.now() / 1000) : new Date(sec * 1000).toLocaleString(window.SAGA_LOCALE || undefined); }

  // Hinweis ueber den Karten (Controller nicht erreichbar bzw. Konto ohne Admin-Rechte) - einmal, nicht je Karte doppelt
  function banner(box, d) {
    if (!d || !d.eingerichtet) return;
    var txt = '';
    if (d.fehler) txt = d.fehler.meldung + ' ' + T('Der Stand der Echos ist deshalb gerade nicht aktuell; Freigeben und Einstellungen gehen wieder, sobald er erreichbar ist.');
    else if (!d.rolle_ok) txt = T('Das Controller-Konto hat keine Admin-Rechte – Freigeben und Einstellungen gehen erst, wenn der Admin das ändert.');
    if (!txt || !(d.darf || (d.geraete || []).length)) return;
    var w = el('div', 'hk-rd-note hk-rd-warn hk-rd-echo-banner'); w.setAttribute('role', 'status'); w.appendChild(el('p', null, txt)); box.appendChild(w);
  }

  // --- Wartende Echos (freigeben bzw. uebernehmen) -----------------------------------------------------------------------
  function wartend(box, d, reload) {
    if (!d || !d.eingerichtet) return;
    var sec = el('section', 'hk-rd-echo'); sec.setAttribute('aria-label', T('Echo-Dots'));
    sec.appendChild(el('h4', null, T('Echo-Dots')));
    if (!d.darf) { box.appendChild(sec); sec.appendChild(el('p', 'hk-hint', T('Echo-Dots freigeben dürfen nur Konten, die Raumdisplays koppeln dürfen.'))); return; }
    var an = el('ol', 'hk-hint hk-rd-echo-steps');
    [T('Echo im EchoMuse-Controller einrichten (USB-Assistent).'), T('Hier den Raum eintragen und den Echo freigeben.'), T('Das Aktivierungswort sagen – fertig.')]
      .forEach(function (x) { an.appendChild(el('li', null, x)); });
    sec.appendChild(an);
    if (!d.wartend.length) {
      sec.appendChild(el('p', 'hk-hint', d.controller_ok ? T('Kein Echo wartet. Ein neuer Echo-Dot mit EchoMuse-Firmware erscheint hier, sobald er sich beim Controller meldet.')
        : T('Ob ein Echo wartet, lässt sich gerade nicht sagen (der Controller antwortet nicht).')));
      box.appendChild(sec); return;
    }
    d.wartend.forEach(function (w) {
      var c = el('article', 'hk-rd-card'); c.setAttribute('aria-label', w.label || w.controller_id);
      var head = el('div', 'hk-rd-head'), tt = el('div', 'hk-rd-title');
      tt.appendChild(el('h4', null, w.label || T('Neuer Echo {id}', { id: kurz(w.controller_id) }))); head.appendChild(tt);
      var pill = el('span', 'hk-rd-pill ' + (w.online ? 'on' : 'off'), w.online ? T('Online') : T('Offline')); head.appendChild(pill);
      c.appendChild(head);
      var meta = el('dl', 'hk-rd-meta');
      function row(k, v) { var x = el('div'); x.appendChild(el('dt', null, k)); x.appendChild(el('dd', null, v)); meta.appendChild(x); }
      row(T('Seriennummer'), w.controller_id); row(T('Firmware'), w.firmware || '–'); row(T('Adresse'), w.ip || '–');
      if (w.seit) row(T('Wartet seit'), seit(w.seit));
      row(T('Beim Controller'), w.freigegeben ? T('schon freigegeben – noch keinem Saga-Konto zugeordnet') : T('wartet auf Freigabe'));
      c.appendChild(meta);
      var rm = text(w.label, 60, T('z. B. Küche')), nm = text('', 60, '');
      c.appendChild(field(T('Raum'), rm)); c.appendChild(field(T('Eigener Name (optional)'), nm, T('Nur nötig bei mehreren Geräten im selben Raum.')));
      var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
      var act = actions(), ok = btn(w.freigegeben ? T('Übernehmen') : T('Freigeben'), 'btn-primary'); act.appendChild(ok);
      c.appendChild(act); c.appendChild(msg);
      ok.addEventListener('click', function () {
        if (!rm.value.trim() && !nm.value.trim()) { status(msg, T('Bitte einen Raum angeben.'), 'err'); rm.focus(); return; }
        var wohin = T('Echo {id} wird deinem Konto „{konto}“ zugeordnet, Raum „{raum}“.', { id: kurz(w.controller_id), konto: d.konto_name || '', raum: rm.value.trim() || nm.value.trim() });
        HK.ask({ title: w.freigegeben ? T('Echo übernehmen?') : T('Echo freigeben?'), ok: w.freigegeben ? T('Übernehmen') : T('Freigeben'),
                 text: wohin + ' ' + d.hinweis + ' ' + T('Der Echo gehört dann zu deinem Konto und nutzt deine Freigaben, deinen Assistenten und dein Kontingent.') }).then(function (yes) {
          if (!yes) return;
          ok.disabled = true; status(msg, '');
          api('POST', '/api/settings/echo/freigeben', { controller_id: w.controller_id, raum: rm.value, name: nm.value }).then(function () { reload(); },
            function (e) { ok.disabled = false; status(msg, errText(e), 'err'); });
        });
      });
      sec.appendChild(c);
    });
    box.appendChild(sec);
  }

  // --- Block "Echo" in der Karte eines Echo-Raumgeraets --------------------------------------------------------------------
  function karte(box, did, info, d, reload) {
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    box.textContent = '';
    if (!info) { box.appendChild(el('p', 'hk-hint', T('Der EchoMuse-Controller ist nicht eingerichtet oder nicht erreichbar.'))); return; }
    // Zustand beim Controller: nicht erreichbar (Stand unbekannt) | dort ganz unbekannt | wartet wieder auf Freigabe | in Ordnung
    var weg = info.controller_ok === false, unbekannt = !weg && !info.bekannt, zurueck = !weg && info.bekannt && info.approved === false;
    var meta = el('dl', 'hk-rd-meta');
    function row(k, v) { var x = el('div'); x.appendChild(el('dt', null, k)); x.appendChild(el('dd', null, v)); meta.appendChild(x); }
    row(T('Seriennummer'), info.controller_id);
    if (weg) row(T('Beim Controller'), T('nicht erreichbar – Stand unbekannt'));
    else if (unbekannt) row(T('Beim Controller'), T('dort nicht mehr bekannt (gelöscht)'));
    else if (zurueck) { row(T('Beim Controller'), T('wartet auf Freigabe (dort gelöscht oder zurückgesetzt)')); row(T('Firmware'), info.firmware || '–'); }
    else {
      row(T('Beim Controller'), info.online ? T('online') : T('offline'));
      row(T('Firmware'), info.firmware || '–');
    }
    if (zurueck) row(T('Sprache über Saga'), T('erst nach erneuter Freigabe'));
    else row(T('Sprache über Saga'), weg ? (info.sprache && info.sprache.zustand && info.sprache.zustand !== 'aus' ? T('Letzter Stand: {x}', { x: zustandText(info.sprache.zustand) }) : T('nicht erreichbar – Stand unbekannt')) : zustandText(info.sprache && info.sprache.zustand));
    box.appendChild(meta);
    if (weg) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Der Controller antwortet nicht. Einstellungen gehen erst wieder, wenn er erreichbar ist; deine Zuordnung in Saga bleibt.')));
    else if (unbekannt) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Der Controller kennt diesen Echo nicht mehr. Sobald er sich dort wieder meldet, kannst du ihn hier erneut freigeben; Raum und Einstellungen in Saga bleiben.')));
    else if (zurueck) box.appendChild(el('p', 'hk-hint hk-rd-warn', T('Dieser Echo wurde beim Controller gelöscht oder zurückgesetzt und wartet dort wieder auf Freigabe. „Erneut freigeben“ gibt ihn mit dem bisherigen Namen frei; Raum und Einstellungen in Saga bleiben.')));
    else box.appendChild(el('p', 'hk-hint', T('Die Antworten spricht ElevenLabs mit dem Schlüssel unter „Stimme“. Ohne Schlüssel oder bei einem Fehler hörst du nur einen kurzen Hinweiston.')));
    var act = actions();
    if (zurueck) {
      var er = btn(T('Erneut freigeben'), 'btn-primary'); act.appendChild(er);
      er.addEventListener('click', function () {
        er.disabled = true; status(msg, '');
        api('POST', '/api/settings/echo/' + did + '/freigeben').then(function () {
          return laden().then(function (nd) {
            var neu = nd && (nd.geraete || []).filter(function (x) { return x.id === did; })[0];
            if (neu) karte(box, did, neu, nd, reload); else if (reload) reload();
          });
        }, function (e) { er.disabled = false; status(msg, errText(e), 'err'); });
      });
    }
    if (info.kopplung_angefragt && !weg) {
      var kp = btn(T('Kopplung bestätigen'), 'btn-primary'); act.appendChild(kp);
      kp.addEventListener('click', function () {
        kp.disabled = true; status(msg, '');
        api('POST', '/api/settings/echo/' + did + '/koppeln').then(function () { kp.remove(); status(msg, T('✓ Gekoppelt'), 'ok'); },
          function (e) { kp.disabled = false; status(msg, errText(e), 'err'); });
      });
    }
    var wo = btn(T('Wo bist du?')); wo.disabled = true; var woGrund = T('Kommt mit EchoMuse 2.28 (der Controller 2.27 kann den Echo noch nicht aufleuchten lassen).');
    wo.title = woGrund; act.appendChild(wo);
    box.appendChild(act);
    box.appendChild(el('p', 'hk-hint', woGrund));     // sichtbar statt nur als Tooltip (Touch)
    box.appendChild(msg);
    if (info.bekannt && !weg && !zurueck) einstellungen(box, did, d);
  }

  function einstellungen(box, did, d) {
    var wrap = el('div', 'hk-rd-echo-cfg'); box.appendChild(wrap);
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    wrap.textContent = T('Lädt …');
    api('GET', '/api/settings/echo/' + did + '/config').then(function (x) {
      var w = x.werte; wrap.textContent = '';
      wrap.appendChild(el('h5', null, T('Echo-Einstellungen')));
      var vol = el('input', 'hk-in'); vol.type = 'range'; vol.min = '0'; vol.max = '100'; vol.step = '5'; vol.value = w.lautstaerke != null ? w.lautstaerke : 85;
      var volOut = el('output', null, vol.value + ' %'); vol.addEventListener('input', function () { volOut.textContent = vol.value + ' %'; });
      var fv = field(T('Lautstärke beim Start'), vol); fv.appendChild(volOut); wrap.appendChild(fv);
      var ww = el('select', 'hk-in');
      (d && d.wakewords || []).forEach(function (k) { var o = el('option', null, k.name); o.value = k.id; ww.appendChild(o); });
      if (w.wakeword && !Array.prototype.some.call(ww.options, function (o) { return o.value === w.wakeword; })) {
        var o2 = el('option', null, w.wakeword); o2.value = w.wakeword; ww.appendChild(o2);
      }
      ww.value = w.wakeword || 'hey_jarvis_v0.1';
      wrap.appendChild(field(T('Aktivierungswort'), ww, T('Der Echo erkennt das Wort selbst bzw. der Controller – „Hey Saga“ gibt es dort noch nicht.')));
      var em = el('input', 'hk-in'); em.type = 'range'; em.min = '0.3'; em.max = '0.9'; em.step = '0.05'; em.value = w.empfindlichkeit != null ? w.empfindlichkeit : 0.5;
      var emOut = el('output', null, em.value); em.addEventListener('input', function () { emOut.textContent = em.value; });
      var fe = field(T('Schwelle für das Aktivierungswort'), em, T('Wert von 0,3 bis 0,9 (ohne Einheit): Wie sicher sich der Echo sein muss, bevor er auf das Wort reagiert. Höher = seltener versehentlich, aber auch seltener erkannt.')); fe.appendChild(emOut); wrap.appendChild(fe);
      var wt = schalter(T('Ton beim Aktivierungswort'), w.weckton); wrap.appendChild(wt.el);
      var du = el('input', 'hk-in'); du.type = 'number'; du.min = '-40'; du.max = '0'; du.step = '1'; du.value = w.ducking != null ? Math.round(w.ducking) : -18;
      wrap.appendChild(field(T('Eigene Musik beim Zuhören leiser (dB)'), du, T('Nur Wiedergabe auf dem Echo selbst. 0 = nicht leiser.')));
      var sp = null, ssBox = null;
      if (x.kann.sendspin) {
        // 3274: Token-Knopf direkt beim Schalter und nach dem gespeicherten Stand (nicht nach dem Stand beim Seitenaufbau)
        sp = schalter(T('Sendspin-Player (Music Assistant)'), w.sendspin); wrap.appendChild(sp.el);
        wrap.appendChild(el('p', 'hk-hint', T('Mit Sendspin erscheint der Echo in Music Assistant als Lautsprecher, auf dem du Musik abspielen kannst. Gilt nach dem Speichern.')));
        ssBox = el('div', 'hk-rd-echo-ss'); wrap.appendChild(ssBox);
        sendspinBereich(ssBox, did, !!w.sendspin, sp.input.checked);
        sp.input.addEventListener('change', function () { sendspinBereich(ssBox, did, !!w.sendspin, sp.input.checked); });
      }
      else wrap.appendChild(el('p', 'hk-hint', x.grund.sendspin || ''));
      var act = actions(), sv = btn(T('Speichern'), 'btn-primary'); act.appendChild(sv); wrap.appendChild(act); wrap.appendChild(msg);
      sv.addEventListener('click', function () {
        var b = {};
        function neu(k, v) { if (w[k] !== v) b[k] = v; }
        neu('lautstaerke', parseInt(vol.value, 10)); neu('wakeword', ww.value); neu('empfindlichkeit', parseFloat(em.value));
        neu('weckton', wt.input.checked); neu('ducking', parseInt(du.value, 10));
        if (sp) neu('sendspin', sp.input.checked);
        if (!Object.keys(b).length) { status(msg, T('Nichts geändert.')); return; }
        sv.disabled = true; status(msg, '');
        api('PUT', '/api/settings/echo/' + did + '/config', b).then(function (y) {
            w = y.werte; sv.disabled = false; status(msg, T('✓ Gespeichert'), 'ok');
            if (ssBox) sendspinBereich(ssBox, did, !!w.sendspin, sp.input.checked);
          },
          function (e) { sv.disabled = false; status(msg, errText(e), 'err'); });
      });
    }, function (e) { wrap.textContent = T('Nicht geladen: {err}', { err: errText(e) }); });
  }

  // 3274: Sendspin-Token unter dem Schalter - nur wenn Sendspin beim Controller gespeichert an ist (sonst antwortet er 409)
  function sendspinBereich(box, did, gespeichert, schalterAn) {
    box.textContent = '';
    if (!gespeichert) {
      if (schalterAn) box.appendChild(el('p', 'hk-hint', T('Speichern, dann kannst du hier das Token für Music Assistant abrufen.')));
      return;
    }
    if (!schalterAn) return;
    var msg = el('div', 'hk-status'); msg.setAttribute('role', 'status');
    var act = actions(), ss = btn(T('Sendspin-Token anzeigen')); act.appendChild(ss);
    box.appendChild(el('p', 'hk-hint', T('Music Assistant findet den Echo als Sendspin-Player. Zum Koppeln dort das Token eintragen.')));
    box.appendChild(act); box.appendChild(msg);
    ss.addEventListener('click', function () {
      ss.disabled = true; status(msg, '');
      api('POST', '/api/settings/echo/' + did + '/sendspin/token').then(function (x) {
        ss.disabled = false;
        var alt = box.querySelector('.hk-rd-echo-token'); if (alt) alt.remove();
        var p = el('p', 'hk-hint hk-rd-echo-token'), code = el('code', null, x.token);
        p.appendChild(el('span', null, T('Token für Music Assistant (Sendspin):') + ' ')); p.appendChild(code);
        var kp = btn(T('Kopieren')); p.appendChild(document.createTextNode(' ')); p.appendChild(kp);
        kp.addEventListener('click', function () {
          (navigator.clipboard ? navigator.clipboard.writeText(x.token) : Promise.reject()).then(function () { HK.toast(T('Kopiert.')); },
            function () { HK.toast(T('Kopieren nicht möglich – bitte abschreiben.')); });
        });
        box.insertBefore(p, msg); status(msg, T('Nur jetzt sichtbar – Saga speichert es nicht.'), 'ok');
      }, function (e) { ss.disabled = false; status(msg, errText(e), 'err'); });
    });
  }

  function entfernen(dev) {
    return HK.ask({ title: T('Echo entfernen?'), danger: true, ok: T('Entfernen'),
                    text: T('„{name}“ wird auch beim Controller gelöscht und meldet sich danach als neuer, wartender Echo.', { name: dev.name }) }).then(function (yes) {
      return yes ? api('DELETE', '/api/settings/echo/' + dev.id).then(function () { return true; }) : false;
    });
  }

  window.HKEcho = { laden: laden, banner: banner, wartend: wartend, karte: karte, entfernen: entfernen };
})();
