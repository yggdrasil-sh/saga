// Saga - Live-Kanal (1.4): Glocke mit Benachrichtigungen, Live-Aktualisierung (Kommentare, "Mit mir geteilt",
// ungelesen-Punkte), Anwesenheit im Seitenkopf, stilles Neuladen bzw. Hinweis bei Aenderungen anderer.
// Server-Sent Events ueber /api/events (kein eigener Port); fehlt EventSource oder bricht der Kanal ab (Proxy puffert,
// Verbindungsgrenze), fragt die Seite alle 60 s ab. Laeuft auf Dashboard und Seiten, nicht im Peek-Iframe.
// Alle Inhalte per textContent. Braucht static/common.js; auf der Seiten-Ansicht static/pages.js + comments.js.
(function () {
  'use strict';
  var HK = window.HK; if (!HK) return;
  var $ = HK.$, el = HK.el, api = HK.api;
  var userBtn = $('hk-user');
  if (!userBtn || document.body.classList.contains('embed')) return;
  var NOTES = document.body.classList.contains('notes-page');
  function K() { return NOTES && window.HKPages ? window.HKPages.k : null; }
  var POLL = 60000, PING = 20000, EDIT_MS = 30000;
  var ROLE = { view: T('Lesen##Rolle'), comment: T('Kommentieren##Rolle'), edit: T('Bearbeiten##Rolle') };
  var LABEL = {
    'share.added': T('Jemand teilt eine Seite mit mir'),
    'share.role': T('Meine Rolle auf einer geteilten Seite ändert sich'),
    'comment.new': T('Neue Kommentare auf meinen Seiten'),
    'comment.reply': T('Antworten in Unterhaltungen, an denen ich beteiligt bin'),
    'publish.withdrawn': T('Ein Admin zieht eine Veröffentlichung von mir zurück'),
    'chat.message': T('Neue Chat-Nachrichten (ohne Inhalt; stummgeschaltete Chats nie)'),
    'chat.mention': T('Jemand erwähnt mich in einem Chat'),
    'call.missed': T('Verpasste Anrufe'),
    'db.assigned': T('Jemand trägt mich in einer Datenbank ein (Person)'),
    'page.mention': T('Jemand erwähnt mich in einer Seite'),
    'comment.mention': T('Jemand erwähnt mich in einem Kommentar')
  };   // task.due (Zusammenfassung) hat einen eigenen Abschnitt mit Uhrzeit (digestSection) und steht nicht in der Liste
  var narrow = window.matchMedia('(max-width: 760px)');
  var NS = 'http://www.w3.org/2000/svg';
  function svg(paths, cls) {
    var s = document.createElementNS(NS, 'svg'); s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true');
    s.setAttribute('class', cls || ''); s.setAttribute('fill', 'none'); s.setAttribute('stroke', 'currentColor');
    s.setAttribute('stroke-width', '1.8'); s.setAttribute('stroke-linecap', 'round'); s.setAttribute('stroke-linejoin', 'round');
    paths.forEach(function (d) { var p = document.createElementNS(NS, 'path'); p.setAttribute('d', d); s.appendChild(p); });
    return s;
  }
  // Farbe je Person (Anfangsbuchstabe auf farbigem Kreis) - gleiche Person, gleiche Farbe
  function hue(s) { var h = 0; s = String(s || ''); for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360; return h; }
  function avatar(name, key, cls, url) {
    var a = el('span', 'lv-av' + (cls ? ' ' + cls : ''), String(name || '?').trim().charAt(0).toUpperCase() || '?');
    a.style.setProperty('--lv-h', String(hue(key || name))); a.setAttribute('aria-hidden', 'true');
    return HK.avatarImg(a, url, 30);                  // Profilbild ueber den Initialen (falls vorhanden)
  }

  // =========================================================================================================
  // Glocke + Liste (Desktop: Popover unter der Glocke, Handy: Bottom-Sheet)
  // =========================================================================================================
  var N = { items: [], unread: 0, more: false, next: null, loaded: false, open: false, busy: false };
  var bell = el('button', 'btn hk-bell'); bell.type = 'button'; bell.id = 'hk-bell';
  bell.setAttribute('aria-haspopup', 'dialog'); bell.setAttribute('aria-expanded', 'false'); bell.setAttribute('aria-controls', 'lv-panel');
  bell.appendChild(svg(['M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9', 'M10.3 21a1.94 1.94 0 0 0 3.4 0'], 'hk-bell-ic'));
  var badge = el('span', 'hk-bell-n'); badge.hidden = true; bell.appendChild(badge);
  userBtn.parentNode.insertBefore(bell, userBtn);

  var panel = el('div', 'lv-panel'); panel.id = 'lv-panel'; panel.hidden = true;
  panel.setAttribute('role', 'dialog'); panel.setAttribute('aria-label', T('Benachrichtigungen'));
  var phead = el('div', 'lv-head'), grip = el('span', 'lv-grip'); grip.setAttribute('aria-hidden', 'true');
  var ptitle = el('h2', 'lv-title-h', T('Benachrichtigungen'));
  var allRead = el('button', 'linkbtn lv-allread', T('Alle gelesen')); allRead.type = 'button';
  var gear = el('button', 'icon-btn lv-gear'); gear.type = 'button'; gear.title = T('Einstellungen'); gear.setAttribute('aria-label', T('Benachrichtigungen einstellen'));
  gear.appendChild(svg(['M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z', 'M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z'], 'lv-gear-ic'));
  var pclose = el('button', 'icon-btn lv-close', '×'); pclose.type = 'button'; pclose.setAttribute('aria-label', T('Schließen'));
  phead.appendChild(grip); phead.appendChild(ptitle); phead.appendChild(allRead); phead.appendChild(gear); phead.appendChild(pclose);
  var plist = el('ul', 'lv-list'), pfoot = el('div', 'lv-foot'), pstate = el('p', 'lv-state');
  pstate.setAttribute('role', 'status');
  var more = el('button', 'btn lv-more', T('Ältere laden')); more.type = 'button'; pfoot.appendChild(more);
  panel.appendChild(phead); panel.appendChild(pstate); panel.appendChild(plist); panel.appendChild(pfoot);
  var scrim = el('div', 'lv-scrim'); scrim.hidden = true;
  document.body.appendChild(scrim); document.body.appendChild(panel);

  function badgeDraw() {
    var n = N.unread || 0;
    badge.hidden = !n; badge.textContent = n > 99 ? '99+' : String(n);
    var lbl = T('Benachrichtigungen') + (n ? ' – ' + (n === 1 ? T('1 ungelesen') : T('{n} ungelesen', { n: n })) : '');
    bell.setAttribute('aria-label', lbl); bell.title = lbl;
    bell.classList.toggle('has-unread', !!n);
    allRead.disabled = !n;
    if (HK.host && N.counted) HK.host.badge(n);         // Desktop-Huelle: Zahl am Dock-/Tray-Symbol (static/host.js)
  }
  function ring() {
    bell.classList.remove('ring'); void bell.offsetWidth; bell.classList.add('ring');
    setTimeout(function () { bell.classList.remove('ring'); }, 1200);
  }

  // Design-Runde (UX-29/30): eine Zeile je Gespraechseinheit. Der Server buendelt (?group=1: ids, counts, group_key);
  // was live dazukommt oder beim Blaettern nachkommt, fuegt absorb()/regroup() hier mit denselben Regeln hinzu.
  function isGroup(it) { return !isJob(it) && !!(it.ids && it.ids.length > 1); }
  // 2.6 (Bugs-DB 2270 K-C): Rueckmeldungen der Kollegin zu Auftraegen (job.needs_you/done/failed). Der Satz kommt fertig vom
  // Server (text = "Erledigt: …"), Bild = Persona-Symbol, Ziel = Auftrags-Detail im Ort "Saga" (/saga?tab=jobs&job=<id>)
  function isJob(it) { return !!it && typeof it.kind === 'string' && /^job\.(needs_you|done|failed)$/.test(it.kind); }
  function jobOf(it) { var j = it && it.job != null ? String(it.job) : ''; return /^\d{1,18}$/.test(j) ? +j : null; }
  function jobUrl(it) {
    var u = String(it.url || '');
    if (/^\/saga\?tab=jobs(&job=\d{1,18})?$/.test(u)) return u;
    return jobOf(it) != null ? '/saga?tab=jobs&job=' + jobOf(it) : '/saga?tab=jobs';
  }
  var aiAsk = null;
  function aiPersona() {
    var st = window.HKAI && HKAI.state ? HKAI.state() : null;
    if (!st && window.HKSaga) st = HKSaga.st;
    if (!st && !aiAsk && window.HKSaga && HKSaga.load) {   // einmal nachladen (Seiten ohne Ort "Saga"), dann neu zeichnen
      aiAsk = HKSaga.load().then(function () { if (N.open) draw(); }).catch(function () {});
    }
    return st && st.persona ? st.persona : null;
  }
  function aiLabel() {
    if (window.HKSaga && HKSaga.kiName && HKSaga.st) return HKSaga.kiName();
    var p = aiPersona(), nm = p && p.name ? String(p.name) : T('Saga KI');
    return /(^|\s)(KI|AI|IA|ИИ)$/.test(nm) ? nm : T('{name} · KI', { name: nm });
  }
  function whoList(it) { return it.actors && it.actors.length ? it.actors : it.actor && it.actor.name ? [it.actor.name] : []; }
  function uniq(a) { var o = []; a.forEach(function (x) { if (o.indexOf(x) < 0) o.push(x); }); return o; }
  function absorb(g, it) {                            // it in g aufnehmen (die neuere Zeile wird Kopf)
    var gi = g.ids || [g.id], gc = g.counts || [g.count || 1], ii = it.ids || [it.id], ic = it.counts || [it.count || 1];
    var newer = ii[0] > gi[0], head = newer ? it : g, out = {}, k;
    for (k in head) if (Object.prototype.hasOwnProperty.call(head, k)) out[k] = head[k];
    var ids = newer ? ii.concat(gi) : gi.concat(ii), cts = newer ? ic.concat(gc) : gc.concat(ic), seen = {};
    out.ids = []; out.counts = [];
    ids.forEach(function (id, i) { if (!seen[id]) { seen[id] = 1; out.ids.push(id); out.counts.push(cts[i]); } });
    out.count = out.counts.reduce(function (a, b) { return a + b; }, 0);
    var nm = uniq(newer ? whoList(it).concat(whoList(g)) : whoList(g).concat(whoList(it)));
    if (nm.length > 1) out.actors = nm; else delete out.actors;
    out.mention = !!(g.mention || it.mention || g.kind === 'comment.mention' || it.kind === 'comment.mention');
    out.media = g.media === it.media ? g.media : (g.media || it.media ? 'audio' : null);
    out.first = Math.min(g.first || g.created, it.first || it.created);
    return out;
  }
  function regroup(list) {                            // gleiche Einheit und gleicher Lesestand -> eine Zeile
    var out = [], at = {};
    list.forEach(function (it) {
      if (!it.group_key || isJob(it)) { out.push(it); return; }   // 2270: Auftraege nie buendeln (neuer Eintrag ersetzt den alten)
      var key = it.group_key + (it.read ? '|r' : '|u');
      if (at[key] == null) { at[key] = out.length; out.push(it); return; }
      out[at[key]] = absorb(out[at[key]], it);
    });
    out.sort(function (a, b) { return (b.ids ? b.ids[0] : b.id) - (a.ids ? a.ids[0] : a.id); });
    return out;
  }
  function dropIds(list, gone) {                      // ersetzte/geloeschte Benachrichtigungen aus den Zeilen nehmen
    return list.map(function (it) {
      var ids = it.ids || [it.id];
      if (!ids.some(function (x) { return gone.indexOf(x) >= 0; })) return it;
      var cts = it.counts || [it.count || 1], keep = [], kc = [];
      ids.forEach(function (x, i) { if (gone.indexOf(x) < 0) { keep.push(x); kc.push(cts[i]); } });
      if (!keep.length) return null;
      var o = {}, k; for (k in it) if (Object.prototype.hasOwnProperty.call(it, k)) o[k] = it[k];
      o.ids = keep; o.counts = kc; o.count = kc.reduce(function (a, b) { return a + b; }, 0);
      return o;
    }).filter(Boolean);
  }
  var fTime = new Intl.DateTimeFormat(HK.locale, { hour: '2-digit', minute: '2-digit' });
  function groupSentence(it) {
    var n = it.count, unit = String(it.group_key).split(':')[0], s, who = whoList(it);
    if (unit === 'chat') s = it.chat && it.chat.kind !== 'dm' && who.length ? T('{n} neue Nachrichten (von {names})') : T('{n} neue Nachrichten');
    else if (unit === 'call') s = it.media === 'video' ? T('{n} verpasste Videoanrufe') : T('{n} verpasste Anrufe');
    else s = it.mention ? T('{n} neue Kommentare (mit Erwähnung)') : T('{n} neue Kommentare');
    var f = document.createDocumentFragment();
    f.appendChild(el('b', null, it.title || (it.note && it.note.title) || T('Unbenannt')));
    f.appendChild(document.createTextNode(' · '));
    f.appendChild(HK.fmtNodes(s, { n: n, names: who.slice(0, 3).join(', ') + (who.length > 3 ? ' …' : '') }));
    if (unit === 'call') f.appendChild(document.createTextNode(' · ' + T('zuletzt {time}', { time: fTime.format(new Date(it.created * 1000)) })));
    return f;
  }
  function sentence(it) {
    if (isJob(it)) return document.createTextNode(it.text || '');   // 2270: Systemtext vom Server, nie hier gebaut
    if (isGroup(it)) return groupSentence(it);
    // dieselben Schluessel wie saga/notify.py (_text) - hier mit fettem Namen
    var name = el('b', null, it.actor ? it.actor.name : T('Gelöschtes Konto')), n = it.count || 1, s;
    if (it.kind === 'share.added') s = T('{name} hat eine Seite mit dir geteilt ({role})');
    else if (it.kind === 'share.role') s = T('{name} hat deine Rolle geändert: {role}');
    else if (it.kind === 'comment.new') s = n > 1 ? T('{n} neue Kommentare auf deiner Seite') : T('{name} hat deine Seite kommentiert');
    else if (it.kind === 'comment.reply') s = n > 1 ? T('{n} neue Antworten in einer Unterhaltung') : T('{name} hat in einer Unterhaltung geantwortet');
    else if (it.kind === 'comment.mention') s = T('{name} hat dich in einem Kommentar erwähnt');
    else if (it.kind === 'page.mention') s = T('{name} hat dich erwähnt');
    else if (it.kind === 'publish.withdrawn') s = T('Ein Admin hat deine Veröffentlichung zurückgezogen');
    else if (it.kind === 'chat.message') s = n > 1 ? T('{n} neue Nachrichten') : T('Neue Nachricht von {name}');
    else if (it.kind === 'chat.mention') s = T('{name} hat dich in einem Chat erwähnt');
    else if (it.kind === 'call.missed') s = T('Verpasster Anruf von {name}');
    else if (it.kind === 'db.assigned') s = n > 1 ? T('{name} hat dich {n}-mal eingetragen') : T('{name} hat dich eingetragen');
    else if (it.kind === 'backup.failed') return document.createTextNode(it.text || T('Backup fehlgeschlagen'));   // Text vom Server (Admins)
    else if (it.kind === 'task.due') return document.createTextNode(it.text || T('Aufgaben'));       // 2.5: Zusammenfassung (Zahlen vom Server)
    else return document.createTextNode(it.text || it.kind);
    return HK.fmtNodes(s, { name: name, role: ROLE[it.role] || '', n: n });
  }
  var fFull = new Intl.DateTimeFormat(HK.locale, { dateStyle: 'medium', timeStyle: 'short' });
  function itemNode(it) {
    var li = el('li', 'lv-li'), b = el('button', 'lv-item' + (it.read ? '' : ' unread')); b.type = 'button';
    if (isJob(it)) {                                    // 2270: Persona-Symbol (Bild, sonst ✦) statt Initialen
      var ja = window.HKAIAvatar ? HKAIAvatar(aiPersona(), 30, 'lv-av-ai') : el('span', 'ai-av lv-av-ai', '✦');
      ja.style.removeProperty('--ai-av'); ja.setAttribute('aria-hidden', 'true'); b.appendChild(ja);   // Groesse aus live.css (waechst mit der Schrift)
    }
    else if (it.kind === 'publish.withdrawn' || it.kind === 'backup.failed' || it.system) { var sh = el('span', 'lv-av lv-av-sys', '🛡'); sh.setAttribute('aria-hidden', 'true'); b.appendChild(sh); }
    else b.appendChild(avatar(it.actor ? it.actor.name : '?', it.actor ? it.actor.username : '', it.actor ? '' : 'lv-av-gone', it.actor && it.actor.avatar));
    var body = el('span', 'lv-body'), grp = isGroup(it), pl = null;
    var tx = el('span', 'lv-text'); tx.appendChild(sentence(it)); body.appendChild(tx);
    var ic = it.note && it.note.icon && it.note.icon.charAt(0) !== '/' ? it.note.icon : '📄';
    if (isJob(it)) body.appendChild(el('span', 'lv-page lv-page-ai', it.title || aiLabel()));   // 2270: wer schreibt ("Marin · KI", vom Server)
    else if (grp) { /* Titel steht vorn im Satz ("Jonas Brandt · 3 neue Nachrichten") */ }
    else if (it.kind === 'backup.failed') body.appendChild(el('span', 'lv-page', '🗄 ' + (it.title || T('Backups'))));
    else if (it.system || !it.note && it.access && !it.chat) body.appendChild(el('span', 'lv-page', (it.kind === 'login.locked' ? '🔒 ' : '🗄 ') + (it.title || '')));   // Systemhinweise ohne Seite (Mein Backup, Kontosperre)
    else if (it.chat) body.appendChild(el('span', 'lv-page' + (it.access ? '' : ' gone'), it.access ? '💬 ' + (it.title || T('Chat')) : '🔒 ' + T('Kein Zugriff mehr')));
    else body.appendChild(el('span', 'lv-page' + (it.access ? '' : ' gone'), it.access ? ic + ' ' + (it.note.title || T('Unbenannt')) : '🔒 ' + T('Kein Zugriff mehr')));
    pl = body.querySelector('.lv-page');
    if (it.excerpt) body.appendChild(el('span', 'lv-ex', it.excerpt));
    var tm = el('span', 'lv-time', HK.relTime(it.created - Date.now() / 1000)); tm.title = fFull.format(new Date(it.created * 1000));
    body.appendChild(tm);
    b.appendChild(body);
    if (!it.read) { var d = el('span', 'lv-dot'); d.setAttribute('aria-hidden', 'true'); b.appendChild(d); }
    // zugaenglicher Name: Satz, Ort (ohne Symbol), Auszug, Zeit, Lesestand - in dieser Reihenfolge, ohne Emoji-Ansagen
    b.setAttribute('aria-label', [tx.textContent, pl ? (isJob(it) ? pl.textContent : pl.textContent.replace(/^\S+\s/, '')) : '', it.excerpt || '',
      tm.textContent, it.read ? '' : T('Ungelesen')].filter(Boolean).join(', '));
    if (isJob(it) && jobOf(it) != null) b.dataset.job = String(jobOf(it));
    b.addEventListener('click', function () { activate(it); });
    li.appendChild(b);
    // Aktionen erscheinen beim Ueberfahren/Fokus der Zeile (Design-Runde UX-29); Tab erreicht sie weiter
    if (isChatIt(it) && dockOk()) {                     // 2.5: direkt antworten (Chat im Seitenpanel, Eingabe bereit)
      var rp = el('button', 'lv-act lv-reply', T('Antworten')); rp.type = 'button';
      rp.setAttribute('aria-label', T('Antworten') + ': ' + (it.title || T('Chat')));
      rp.addEventListener('click', function (e) { e.stopPropagation(); readIt(it); closePanel(false); HKChatDock.open(it.url.split('#')[1] || '', { focus: true }); });
      li.classList.add('lv-has-act'); li.appendChild(rp);
    }
    if (it.kind === 'call.missed' && it.access && it.chat && it.chat.kind === 'dm' && window.HKCalls) {   // UX-30: wie im Chat
      var cb = el('button', 'lv-act lv-callback', T('Zurückrufen')); cb.type = 'button';
      cb.setAttribute('aria-label', T('Zurückrufen') + ': ' + (it.title || ''));
      cb.addEventListener('click', function (e) {
        e.stopPropagation(); readIt(it); closePanel(false);
        api('GET', '/api/chats/' + it.chat.id).then(function (r) { if (r && r.chat) window.HKCalls.start(r.chat, it.media === 'video'); })
          .catch(function (err) { HK.toast(T('Nicht geladen: {err}', { err: err.message })); });
      });
      li.classList.add('lv-has-act'); li.appendChild(cb);
    }
    return li;
  }
  function draw() {
    if (!N.open) return;
    var focusId = document.activeElement && document.activeElement.closest ? (document.activeElement.closest('.lv-item') || {}).dataset : null;
    plist.textContent = '';
    N.items.forEach(function (it) {
      var li = itemNode(it); li.firstChild.dataset.id = String(it.id);
      if (it.group_key) li.firstChild.dataset.g = it.group_key;
      if (isGroup(it)) li.firstChild.dataset.n = String(it.ids.length);
      plist.appendChild(li);
    });
    pstate.hidden = !!N.items.length || !N.loaded;
    pstate.textContent = '';
    if (N.loaded && !N.items.length) {
      pstate.appendChild(el('b', null, T('Keine Benachrichtigungen')));
      pstate.appendChild(el('span', null, T('Hier erscheint, wenn jemand etwas mit dir teilt oder auf deinen Seiten kommentiert.')));
    }
    pfoot.hidden = !N.more;
    if (focusId && focusId.id) {                       // Fokus halten - auch wenn die Zeile live einen neuen Kopf bekam
      var f = plist.querySelector('.lv-item[data-id="' + focusId.id + '"]') ||
        (focusId.g ? [].filter.call(plist.querySelectorAll('.lv-item'), function (x) { return x.dataset.g === focusId.g; })[0] : null);
      if (f) f.focus();
    }
  }
  function load(older) {
    if (N.busy) return Promise.resolve();
    N.busy = true;
    var url = '/api/notifications?limit=30&group=1' + (older && N.next ? '&before=' + N.next : '');
    return api('GET', url).then(function (d) {
      N.items = older ? regroup(N.items.concat(d.items)) : d.items;
      N.more = !!d.more; N.next = d.next; N.unread = unreadOf(d); N.loaded = true; N.counted = true;
      badgeDraw(); draw();
    }).catch(function (err) {
      if (N.open && !N.items.length) { pstate.hidden = false; pstate.textContent = T('Nicht geladen: {err}', { err: err.message }); }
    }).then(function () { N.busy = false; });
  }
  function count() {
    return api('GET', '/api/notifications?limit=0&group=1' + (NOTES ? '' : '&counts=1')).then(function (d) {
      var grew = unreadOf(d) > N.unread;
      N.unread = unreadOf(d); N.counted = true; badgeDraw();
      if (!NOTES && d.comments_unread != null) pagesBadge(d.comments_unread);
      return grew;
    });
  }
  // Zaehler an der Glocke = ungelesene ZEILEN (Gespraechseinheiten, wie Slack/Notion), nicht einzelne Mitteilungen
  function unreadOf(d) { return d.unread_groups != null ? d.unread_groups : d.unread; }
  function markRead(ids, groups) {
    var body = ids === 'all' ? { all: true } : { ids: ids };
    if (groups && groups.length) body.groups = groups;
    N.items.forEach(function (it) {
      if (ids === 'all' || (it.ids || [it.id]).every(function (x) { return ids.indexOf(x) >= 0; }) ||
          (groups && it.group_key && groups.indexOf(it.group_key) >= 0)) it.read = true;
    });
    N.items = regroup(N.items);
    draw();
    return api('POST', '/api/notifications/read', body).then(function (d) { N.unread = unreadOf(d); N.counted = true; badgeDraw(); }).catch(function () {});
  }
  function readIt(it) { if (!it.read) markRead(it.ids || [it.id], it.group_key ? [it.group_key] : null); }
  function place() {
    if (narrow.matches) { panel.style.top = panel.style.right = panel.style.left = ''; return; }
    var r = bell.getBoundingClientRect(), w = panel.offsetWidth || 380;
    panel.style.top = Math.round(r.bottom + 8) + 'px';
    if (r.right - w < 8) {                             // 2.5: Glocke links in der Seitenleiste -> Liste nach rechts aufklappen
      panel.style.right = ''; panel.style.left = Math.max(8, Math.round(r.left)) + 'px'; return;
    }
    panel.style.left = '';
    panel.style.right = Math.max(8, Math.round(window.innerWidth - r.right)) + 'px';
  }
  function openPanel() {
    N.open = true; panel.hidden = false; bell.setAttribute('aria-expanded', 'true'); scrim.hidden = !narrow.matches;
    document.body.classList.add('lv-open');
    place(); draw(); load();
    setTimeout(function () { var f = plist.querySelector('.lv-item') || pclose; if (!narrow.matches || f !== pclose) f.focus(); }, 30);
  }
  function closePanel(back) {
    if (!N.open) return;
    N.open = false; panel.hidden = true; scrim.hidden = true; bell.setAttribute('aria-expanded', 'false');
    document.body.classList.remove('lv-open');
    if (back) bell.focus();
  }
  bell.addEventListener('click', function () { if (N.open) closePanel(true); else openPanel(); });
  // A11Y-35: per Tab aus der Liste hinaus -> zu (sonst stand sie offen, der Fokus dahinter)
  panel.addEventListener('focusout', function (e) { var to = e.relatedTarget; if (N.open && to && !panel.contains(to) && to !== bell && !(to.closest && to.closest('.menu'))) closePanel(false); });
  pclose.addEventListener('click', function () { closePanel(true); });
  scrim.addEventListener('click', function () { closePanel(true); });
  allRead.addEventListener('click', function () { markRead('all'); });
  more.addEventListener('click', function () { load(true); });
  gear.addEventListener('click', function () {
    closePanel(false);
    if (!window.HKSettings) return;
    HKSettings.open('account');
    var n = 0, t = setInterval(function () {             // Abschnitt kommt nach dem Laden des Kontos
      var s = $('hk-notify-set');
      if (s || ++n > 30) { clearInterval(t); if (s) { s.scrollIntoView({ block: 'start' }); var f = s.querySelector('input'); if (f) f.focus(); } }
    }, 100);
  });
  document.addEventListener('mousedown', function (e) {
    if (N.open && !narrow.matches && !panel.contains(e.target) && !bell.contains(e.target)) closePanel(false);
  });
  document.addEventListener('keydown', function (e) {
    if (!N.open) return;
    if (e.key === 'Escape' && !document.querySelector('.hk-ask')) { e.preventDefault(); e.stopPropagation(); closePanel(true); return; }
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {                 // Pfeiltasten durch die Liste
      var items = [].slice.call(plist.querySelectorAll('.lv-item')), i = items.indexOf(document.activeElement);
      if (i < 0 && !panel.contains(document.activeElement)) return;
      e.preventDefault();
      var n = e.key === 'ArrowDown' ? Math.min(items.length - 1, i + 1) : Math.max(0, i - 1);
      if (items[n]) items[n].focus();
    }
  }, true);
  window.addEventListener('resize', function () { if (N.open) { scrim.hidden = !narrow.matches; place(); } });

  // Eintrag oeffnen: als gelesen merken, Seite (und ggf. die Unterhaltung) zeigen
  function activate(it) {
    readIt(it);                                         // gebuendelt: alle Mitteilungen der Zeile (und der Einheit)
    closePanel(false);
    if (isJob(it)) {                                     // 2270: Auftrags-Detail im Ort "Saga" - dort ohne Neuladen
      var ju = jobUrl(it), jid = jobOf(it);
      if (location.pathname === '/saga' && window.HKSaga && HKSaga.openJob) { HKSaga.openJob(jid); return; }
      if (HK.go) HK.go(ju); else location.assign(ju);
      return;
    }
    if (it.kind === 'backup.failed') {                   // Admin-Bereich (eigener Port) in einem neuen Tab
      if (it.url) { var aw = window.open(it.url, '_blank', 'noopener'); if (aw) aw.focus(); }
      return;
    }
    if ((it.kind === 'chat.message' || it.kind === 'chat.mention' || it.kind === 'call.missed') && it.access && it.url) {           // Chat (1.5): im Chat-Tab oeffnen
      if (location.pathname === '/chats') { location.hash = it.url.split('#')[1] || ''; return; }
      if (dockOk()) { HKChatDock.open(it.url.split('#')[1] || '', { focus: true }); return; }   // 2.5: im Seitenpanel
      var cw = window.open(it.url, 'hk-chats'); if (cw) cw.focus(); return;
    }
    if (!it.access || !it.note) { HK.toast(T('Kein Zugriff mehr')); return; }
    var k = K();
    if (!k) { var w = window.open(it.url || '/notes#' + it.note.id, 'hk-notes'); if (w) w.focus(); return; }
    var show = function () {
      if (it.block_id) k.showBlock(it.block_id);
      if (it.comment_id && window.HKComments) HKComments.openBlock(it.block_id || null);
    };
    if (k.cur() && k.cur().id === it.note.id) show();
    else k.open(it.note.id).then(function () { setTimeout(show, 350); });
  }

  // Dashboard: Zahl am Knopf "Seiten" (Seiten mit neuen Kommentaren)
  function pagesBadge(n) {
    var a = document.querySelector('.btn-notes'); if (!a) return;
    var b = a.querySelector('.btn-badge');
    if (!n) { if (b) b.remove(); return; }
    if (!b) { b = el('span', 'btn-badge'); a.appendChild(b); }
    b.textContent = '💬 ' + n; b.title = T('Neue Kommentare ({n})', { n: n });
  }
  var pbT = null;
  function pagesBadgeSoon() { if (NOTES) return; clearTimeout(pbT); pbT = setTimeout(function () { count().catch(function () {}); }, 1500); }

  // =========================================================================================================
  // Live-Kanal (SSE) mit Rueckfall auf Abfrage
  // =========================================================================================================
  var L = { es: null, hello: false, down: false, fails: 0, pollT: null, retryT: null, polls: 0, stopped: false };
  // 2777: irgendeine Anfrage meldete mfa_setup_required (static/common.js) - Kanal zu, keine Abfragen, kein Neuaufbau
  document.addEventListener('hk-mfa-setup', function () {
    L.stopped = true; stopPoll(); clearTimeout(L.retryT);
    if (L.es) { L.es.close(); L.es = null; }
  });
  function parse(e) { try { return JSON.parse(e.data || '{}'); } catch (x) { return {}; } }
  function on(es, name, fn) {
    es.addEventListener(name, function (e) {
      if (e.lastEventId) L.lastId = e.lastEventId;                       // fuer den Neuaufbau (?last=, Nachholen)
      try { fn(parse(e)); } catch (x) { if (window.console) console.warn('live', name, x); }
    });
  }
  function connect() {
    clearTimeout(L.retryT);
    if (L.stopped || HK.mfaBlocked) return;
    if (!window.EventSource) { startPoll(); return; }
    if (L.es) { L.es.close(); L.es = null; }
    var qs = (HK.tab ? '&tab=' + encodeURIComponent(HK.tab) : '') + (L.lastId ? '&last=' + encodeURIComponent(L.lastId) : '');
    var es = new EventSource('/api/events' + (qs ? '?' + qs.slice(1) : '')); L.es = es; L.hello = false;
    var helloT = setTimeout(function () { if (!L.hello && L.es === es) fallback('timeout'); }, 15000);   // Proxy puffert?
    on(es, 'hello', function () {
      clearTimeout(helloT); L.hello = true; L.fails = 0; stopPoll();
      if (window.HKLog) HKLog.ev('conn', { ch: 'sse', st: 'open' });            // 2.5: Ringpuffer fuer "Diagnose senden"
      var first = !!L.first;
      if (L.first) { L.first = false; L.down = false; count().catch(function () {}); }
      else if (L.down) { L.down = false; resync(); }
      // 2.5 (Nr. 173): Kanal steht - was zwischen dem Laden der Seite und jetzt geschah, kam nicht live (z. B. ein Anruf,
      // der klingelt, oder sein Ende); Anrufe gleichen deshalb bei jedem hello ab
      document.dispatchEvent(new CustomEvent('hk-live', { detail: { type: 'live.hello', data: { first: first } } }));
      // Anwesenheit neu melden: wer kam, waehrend der Kanal noch aufgebaut wurde, erscheint sonst erst beim naechsten Ping
      if (NOTES && P.id) ping();
    });
    on(es, 'reset', resync);
    on(es, 'notification', onNotification);
    on(es, 'notification.changed', onNotificationChanged);   // 2.5: Eintrag kleiner/entfernt (geloeschte Chat-Nachricht)
    on(es, 'note.changed', function (d) {
      var k = K(); if (k) k.remote(d);
      try { document.dispatchEvent(new CustomEvent('hk-note-changed', { detail: d })); } catch (e) { /* alter Browser */ }
    });
    // db.rows (3.11.): Eintraege einer Datenbank geaendert - pages.js laedt eingebettete Bloecke/Widgets nach (Bug 2122)
    on(es, 'db.rows', function (d) { try { document.dispatchEvent(new CustomEvent('hk-db-rows', { detail: d })); } catch (e) { /* alter Browser */ } });
    on(es, 'comments.changed', onComments);
    on(es, 'shared.changed', onShared);
    // (2.2) Seitenbaum anderswo geaendert (anderer Tab/Geraet, Freigabe durch andere): Baum nachladen (entprellt)
    on(es, 'notes.tree', function (d) { var k = K(); if (k && k.treeChanged) k.treeChanged(d); });
    on(es, 'presence', function (d) { if (d.note_id === P.id) drawPresence(d.users || []); });
    // Chat (1.5): an die Chat-Seite weiterreichen (Ereignis 'hk-live'), Zahl am Knopf "Chats" aktualisieren
    // Anrufe (2.1, static/calls.js): call.ring / call.signal / call.state ebenso ueber 'hk-live'
    // 2.4 (E4/E5): call.roster (Teilnehmerliste) und call.invite (Gruppenanruf klingelt)
    ['chat.message', 'chat.deleted', 'chat.read', 'chat.typing', 'chat.changed', 'chat.link', 'chat.device', 'call.ring', 'call.signal',
     'call.state', 'call.roster', 'call.invite', 'avatar.changed', 'ai.persona.changed', 'chat.cleared', 'chat.removed',   // (2.1) Loeschen
     'chat.receipt', 'chat.presence', 'chat.privacy',                                     // (2.4) Gelesen, Online-Status
     'chat.react', 'chat.edited',                                                         // (2.5) Reaktionen, Bearbeiten
     'call.mod', 'call.invites',                                                          // (2.5) Gastgeber: stumm/entfernt; L7 Nicht dabei
     'call.topo',                                                                         // (2.5) Horn-Fix/A3: Anruf laeuft jetzt direkt
     'call.quiet',                                                                        // (2.6, 2029-5 B) zurueckgehaltener Anruf (Nicht stoeren)
     'ai.job.changed',                                                                    // (2.6, K-B 2267) Auftraege der Kollegin
     'ai.today.changed',                                                                  // (2.6, K-D 2271) Tageszeile auf "Heute" ({v})
     'call.move'].forEach(function (n) {                                                  // (2.5) L9: 1:1 ist in eine neue Gruppe umgezogen
      on(es, n, function (d) { chatEvent(n, d); });
    });
    // 2.6 (Bugs-DB 2029-5): eigener Status (static/userstatus.js) und Status von Chat-Partnern (static/chat.js)
    // 2.6 (Bugs-DB 2027a): Adressbuch geaendert (static/contacts.js, ohne Inhalt: {id, deleted?})
    // 2.6 (Bugs-DB 2595): Erinnerungen abgerufen (static/graph.js pulst, nur IDs: {ids})
    ['status.changed', 'status.digest', 'chat.status', 'contacts.changed', 'memory.recalled'].forEach(function (n) {
      on(es, n, function (d) { document.dispatchEvent(new CustomEvent('hk-live', { detail: { type: n, data: d } })); });
    });
    on(es, 'avatar.changed', swapAvatar);
    on(es, 'bye', function (d) {
      es.close(); if (L.es === es) L.es = null;
      if (d.reason === 'account') { L.stopped = true; stopPoll(); return; }
      // 2777: zweiter Faktor verlangt (Server-Schalter mfa_strict) - nicht neu verbinden, nicht abfragen, zur Einrichtung
      if (d.reason === 'mfa') { L.stopped = true; stopPoll(); HK.mfaSetup(); return; }
      // refresh: Verbindung ist eine Stunde alt (Sitzung wird beim Neuaufbau frisch geprueft) - gleich wieder verbinden.
      // auth (z. B. Passwort in diesem Tab geaendert, neue Sitzung): neu versuchen; ist die Sitzung wirklich weg, endet
      // es mit 401 -> Abfrage -> 401 -> Schluss.
      if (d.reason === 'refresh') { L.down = true; L.retryT = setTimeout(connect, 300); return; }
      fallback(d.reason === 'limit' ? 'limit' : 'closed');
    });
    es.onerror = function () {
      if (L.es !== es) return;
      L.down = true; L.fails++;
      if (window.HKLog) HKLog.ev('conn', { ch: 'sse', st: es.readyState === 2 ? 'closed' : 'retry' });
      // CLOSED: Server hat abgelehnt (401/503) - kein automatischer Neuaufbau. Sonst baut der Browser selbst neu auf.
      if (es.readyState === 2 || (!L.hello && L.fails >= 3)) fallback('error');
    };
  }
  function fallback(why) {
    if (L.es) { L.es.close(); L.es = null; }
    if (window.HKLog) HKLog.ev('conn', { ch: 'poll', st: 'poll' });
    L.down = true;
    startPoll();
    clearTimeout(L.retryT);
    L.retryT = setTimeout(connect, why === 'limit' ? 10 * 60000 : why === 'closed' ? 5000 : 5 * 60000);   // spaeter wieder mit SSE versuchen
  }
  function startPoll() {
    if (L.pollT || L.stopped || HK.mfaBlocked) return;
    L.pollT = setInterval(pollOnce, POLL);
    pollOnce();
  }
  function stopPoll() { if (L.pollT) { clearInterval(L.pollT); L.pollT = null; } }
  function pollOnce() {
    if (document.hidden) return;
    L.polls++;
    chatsBadgeSoon();
    count().then(function (grew) {
      if (grew && N.open) load();
      var k = K();
      if (k && (grew || L.polls % 3 === 0)) { k.reloadList(); if (window.HKComments && k.cur()) HKComments.live(); }
    }).catch(function (err) { if (err.status === 401 || err.code === HK.MFA_CODE) { L.stopped = true; stopPoll(); } });   // 2777: mfa
  }
  // Neues/entferntes Profilbild einer Person (2.1, Bughunt 2): alle ihre Bilder auf der Seite austauschen - die Adresse
  // ohne Version (path) ist je Person fest, die Groesse (s=) bleibt
  function swapAvatar(d) {
    if (!d || !d.path) return;
    [].forEach.call(document.querySelectorAll('img.hk-av-img'), function (img) {
      var src = img.getAttribute('src') || '', i = src.indexOf('?');
      if ((i < 0 ? src : src.slice(0, i)) !== d.path) return;
      var box = img.parentNode, s = /[?&]s=(\d+)/.exec(src);
      if (!d.avatar) { img.remove(); if (box) box.classList.remove('hk-av-on'); return; }
      img.src = d.avatar + (d.avatar.indexOf('?') < 0 ? '?' : '&') + 's=' + (s ? s[1] : 64);
    });
  }
  function chatEvent(n, d) {
    document.dispatchEvent(new CustomEvent('hk-live', { detail: { type: n, data: d } }));
    if (n === 'chat.message' || n === 'chat.read' || n === 'chat.deleted' || n === 'chat.changed' || n === 'chat.cleared' || n === 'chat.removed') chatsBadgeSoon();
  }
  var cbT = null;
  function chatsBadgeSoon() {
    var a = document.getElementById('hk-chats'); if (!a) return;
    clearTimeout(cbT);
    cbT = setTimeout(function () {
      api('GET', '/api/chats/unread').then(function (d) {
        var b = a.querySelector('.btn-badge');
        if (!d.unread) { if (b) b.remove(); return; }
        if (!b) { b = el('span', 'btn-badge'); a.appendChild(b); }
        b.textContent = String(d.unread); b.title = T('{n} ungelesene Nachrichten', { n: d.unread });
      }).catch(function () {});
    }, 800);
  }
  // Nach Unterbrechung/Neustart des Servers: alles abgleichen
  function resync() {
    document.dispatchEvent(new CustomEvent('hk-live', { detail: { type: 'resync', data: {} } }));
    chatsBadgeSoon();
    count().then(function () { if (N.open) load(); }).catch(function () {});
    var k = K();
    if (k) { k.reloadList(); if (window.HKComments && k.cur()) HKComments.live(); ping(); }
  }

  // 2.5: Chat-Benachrichtigung -> Antworten im Seitenpanel (static/chatdock.js; nicht auf /chats, nicht im Panel selbst)
  function dockOk() { return !!(window.HKChatDock && HKChatDock.ok()); }
  function isChatIt(it) { return (it.kind === 'chat.message' || it.kind === 'chat.mention') && it.access && it.url && it.url.indexOf('#') > 0; }
  function chatToast(it) {
    var h = it.url.split('#')[1];
    if (document.hidden || HKChatDock.showing(h)) return;
    var who = it.actor ? it.actor.name : T('Gelöschtes Konto');
    var s = it.kind === 'chat.mention' ? T('{name} hat dich in einem Chat erwähnt', { name: who })
      : (it.count || 1) > 1 ? T('{n} neue Nachrichten', { n: it.count }) : T('Neue Nachricht von {name}', { name: who });
    if (it.title && it.title !== who) s += ' · 💬 ' + it.title;          // Direkt-Chat: Titel ist der Name
    HK.toast(s, T('Antworten'), function () { readIt(it); HKChatDock.open(h, { focus: true }); }, 8000);
  }
  function onNotification(d) {
    if (d.item) {
      var it = d.item;
      // 2.6 (2029-5): bei eigenem "Nicht stoeren" keine Einblendung und keine Mitteilung der Huelle (Glocke bleibt) - Ausnahmen
      // kennt der Browser nicht, der Server haelt die Mitteilungen ohnehin zurueck
      var quiet = !!(HK.userStatus && HK.userStatus.dnd());
      if (!it.read && !quiet && isChatIt(it) && dockOk()) chatToast(it);
      N.items = dropIds(N.items, [it.id, d.replaces].filter(function (x) { return x != null; }));
      if (isJob(it) && jobOf(it) != null) N.items = dropJob(N.items, jobOf(it));   // 2270: neuer Eintrag ersetzt den alten
      if (N.loaded) N.items = regroup([it].concat(N.items));   // in die Zeile seiner Unterhaltung (neuer Kopf)
      if (!it.read) { ring(); if (!quiet) hostNotify(it); }
      if (it.kind && it.kind.indexOf('comment.') === 0) pagesBadgeSoon();
    } else if (d.read) {
      var part = false;
      N.items.forEach(function (x) {
        if (d.read === 'all') { x.read = true; return; }
        if (!d.read.indexOf) return;
        var ids = x.ids || [x.id], hit = ids.filter(function (y) { return d.read.indexOf(y) >= 0; }).length;
        if (hit === ids.length) x.read = true; else if (hit && !x.read) part = true;
      });
      N.items = regroup(N.items);
      if (part && N.open) setTimeout(function () { load(); }, 0);   // nur ein Teil einer Zeile gelesen: frisch buendeln
    }
    if (d.unread != null) { N.unread = unreadOf(d); N.counted = true; }
    badgeDraw(); draw();
  }
  // 2.5: ein Eintrag hat sich geaendert (Zaehler kleiner) oder ist weg (removed) - ohne Ton, nur Liste und Zahl anpassen
  function onNotificationChanged(d) {
    N.items = dropIds(N.items, [d.id].concat(Array.isArray(d.ids) ? d.ids : []).filter(function (x) { return x != null; }));
    if (d.removed && d.job != null && !d.item) N.items = dropJob(N.items, +d.job);    // 2270: Auftrag abgebrochen/zurueckgenommen
    if (d.item && N.loaded) N.items = regroup(N.items.concat([d.item]));
    if (d.unread != null) { N.unread = unreadOf(d); N.counted = true; }
    badgeDraw(); draw();
  }
  function dropJob(list, job) { return list.filter(function (x) { return !(isJob(x) && jobOf(x) === job); }); }
  // 2270: Auftrag endet ohne Rueckmeldung (abgebrochen, zurueckgenommen) - Eintraege dazu sofort weg (der Server meldet es
  // zusaetzlich als notification.changed removed; der Zaehler kommt danach frisch)
  document.addEventListener('hk-live', function (e) {
    var t = e.detail && e.detail.type, d = t === 'ai.job.changed' ? (e.detail.data || {}) : null;
    if (!d || d.id == null || (d.state !== 'abgebrochen' && d.state !== 'zurueckgenommen')) return;
    var before = N.items.length;
    N.items = dropJob(N.items, +d.id);
    if (N.items.length !== before) { draw(); count().catch(function () {}); }
  });
  // Desktop-Huelle mit Faehigkeit 'notify' (ohne eigenen Push-Kanal): System-Mitteilung ueber die Huelle. Es gelten die
  // Mitteilungs-Einstellungen wie beim Push (Bereiche, Ruhezeiten, Namen zeigen; GET /api/push, 5 min gemerkt).
  // Ohne Huelle bleibt es bei Web-Push (Service Worker) - in der Huelle gibt es kein Browser-Abo (static/push.js).
  var PCAT = { 'share.added': 'share', 'share.role': 'share', 'comment.new': 'comment', 'comment.reply': 'comment', 'comment.mention': 'comment',
               'page.mention': 'comment', 'db.assigned': 'assign', 'chat.message': 'chat', 'chat.mention': 'chat', 'publish.withdrawn': 'publish',
               'call.missed': 'call', 'task.due': 'tasks', 'backup.failed': 'admin', 'chat.report': 'admin',
               'job.needs_you': 'jobs', 'job.done': 'jobs', 'job.failed': 'jobs' };                    // 2.6 (2270 K-C)
  var PS = { at: 0, p: null };
  function pushPrefs() {
    if (PS.p && Date.now() - PS.at < 300000) return PS.p;
    PS.at = Date.now();
    PS.p = api('GET', '/api/push').catch(function () { PS.at = 0; return null; });   // Fehler nicht 5 min merken
    return PS.p;
  }
  function quietNow(q) {
    if (!q || !q.on || !/^\d\d:\d\d$/.test(q.from || '') || !/^\d\d:\d\d$/.test(q.to || '')) return false;
    var hm;
    try { hm = new Intl.DateTimeFormat('en-GB', { timeZone: q.tz || undefined, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(new Date()); }
    catch (e) { var d0 = new Date(); hm = ('0' + d0.getHours()).slice(-2) + ':' + ('0' + d0.getMinutes()).slice(-2); }
    var mm = function (s) { return +s.slice(0, 2) * 60 + +s.slice(3, 5); }, m = mm(hm), f = mm(q.from), t = mm(q.to);
    if (f === t) return false;
    return f < t ? (f <= m && m < t) : (m >= f || m < t);
  }
  // 2270: "Inhalt in Mitteilungen" und "Gerade nicht" (GET /api/ai/prefs, 5 min gemerkt; Einstellungen › Assistent setzt neu)
  var AP = { at: 0, p: null };
  function aiPrefs() {
    if (AP.p && Date.now() - AP.at < 300000) return AP.p;
    AP.at = Date.now();
    AP.p = api('GET', '/api/ai/prefs').catch(function () { AP.at = 0; return null; });
    return AP.p;
  }
  ['saga:prefs', 'saga:notify'].forEach(function (n) { document.addEventListener(n, function () { AP.at = 0; PS.at = 0; }); });
  // Auftrag: neutraler Titel ("Marin · KI – Rückmeldung"), Text = Satz des Servers nur bei "Inhalt: wenn entsperrt"
  // (sonst "In Saga ansehen"); nichts bei "Gerade nicht" und wenn das Fenster den Ort "Saga" gerade zeigt
  function hostJob(it, p) {
    if (document.hasFocus && document.hasFocus() && location.pathname === '/saga') return;
    aiPrefs().then(function (ap) {
      if (!ap || ap.enabled === false) return;
      if (ap.notify_quiet_until && ap.notify_quiet_until * 1000 > Date.now()) return;
      var pa = aiPersona(), nm = pa && pa.name ? pa.name : T('Saga KI');
      var title = it.kind === 'job.needs_you' ? T('{name} · KI – braucht dich', { name: nm }) : T('{name} · KI – Rückmeldung', { name: nm });
      var body = ap.notify_content === 'unlocked' && it.text ? it.text : T('In Saga ansehen');
      HK.host.notify(title, body, jobUrl(it), { id: it.id, kind: it.kind, tag: jobOf(it) != null ? 'job-' + jobOf(it) : 'saga-job' });
    });
  }
  function hostNotify(it) {
    if (!HK.host || !HK.host.has('notify')) return;
    pushPrefs().then(function (st) {
      var p = st && st.settings, cat = PCAT[it.kind];
      if (!st || !st.server || !st.server.enabled || !p) return;
      if (!cat) return;                                    // wie der Server: nur Arten mit Push-Bereich (saga/push.py KIND_CAT)
      if (p.cats && p.cats[cat] === false) return;
      if (quietNow(p.quiet)) return;
      if (isJob(it)) { hostJob(it, p); return; }
      var url = it.url || (it.note ? '/notes#' + it.note.id : '/');
      var o = { id: it.id, kind: it.kind, tag: it.group_key || (it.kind + ':' + it.id) };
      if (p.names === false) { HK.host.notify('Saga', T('Neue Benachrichtigung'), url, o); return; }
      HK.host.notify(it.title || (it.note && it.note.title) || (it.actor && it.actor.name) || 'Saga', sentence(it).textContent, url, o);
    });
  }
  function onComments(d) {
    var k = K();
    if (!k) { pagesBadgeSoon(); return; }
    var n = d.counts || {};
    k.setUnread(d.note_id, (n.unread || 0) > 0);
    if (k.cur() && k.cur().id === d.note_id && window.HKComments) HKComments.live();
  }
  function onShared() {
    var k = K(); if (!k) return;
    var c = k.cur(), id = c && c.id, role = c && c.role;
    k.reloadList().then(function () {
      // offene fremde Seite: Rolle geaendert oder Zugriff weg -> neu oeffnen (mit ungespeicherten Aenderungen greift
      // beim Speichern der vorhandene Weg "Kein Zugriff mehr" / "Nur noch lesen")
      if (!id || !k.foreign() || !k.cur() || k.cur().id !== id) return;
      var now = k.byId(id);
      if (k.busy()) { if (!now && k.lost) k.lost(id); return; }     // Zugriff weg mitten im Tippen: gleich sagen (2.11.)
      if (!now || (now.role && now.role !== role)) k.open(id);
    });
  }

  // =========================================================================================================
  // Anwesenheit (nur Seiten-Ansicht): alle 20 s melden, Avatare im Seitenkopf
  // =========================================================================================================
  var P = { id: null, timer: null, lastInput: 0, sent: null, hiddenAt: 0, users: [] };
  function editingNow() {
    var k = K(), c = k && k.cur(); if (!c) return false;
    var r = c.role || 'owner'; if (r !== 'owner' && r !== 'edit') return false;
    return (k.busy() && Date.now() - P.lastInput < EDIT_MS * 2) || Date.now() - P.lastInput < EDIT_MS;
  }
  function focusId(k) { var c = k && k.doc ? k.doc.current() : null; return c ? c.id : null; }   // Editor-Fassade
  function ping() {
    var id = P.id, k = K(); if (!id || !k) return;
    if (document.hidden && Date.now() - P.hiddenAt > 60000) return;          // lange im Hintergrund: Anwesenheit laeuft aus
    var since = Date.now() - (P.at || 0);
    if (P.atId === id && since < 1500) {                                    // gerade erst gemeldet: kurz danach noch einmal
      if (!P.pend) P.pend = setTimeout(function () { P.pend = null; ping(); }, 1600 - since);
      return;
    }
    P.at = Date.now(); P.atId = id;
    var ed = editingNow(); P.sent = ed;
    var blk = ed ? focusId(k) : null; P.blk = blk;                             // 2.5 (P3): fokussierter Block
    api('POST', '/api/presence', { note_id: id, editing: ed, block: blk }).then(function (d) {
      if (P.id !== id || d.skipped) return;
      drawPresence(d.users || []);
      var c = k.cur();                     // ohne Live-Kanal erkennt die Seite fremde Aenderungen hierueber
      if (c && c.id === id && d.rev != null && c.rev != null && d.rev > c.rev) k.remote({ id: id, rev: d.rev, updated: d.updated, by: d.by });
    }).catch(function (err) { if (err.status === 404 && P.id === id) drawPresence([]); });
  }
  function leave(id) {
    if (!id) return;
    try {
      fetch('/api/presence', { method: 'POST', keepalive: true, credentials: 'same-origin',
                               headers: { 'X-Saga': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ note_id: id, leave: true }) })
        .catch(function () {});
    } catch (e) { /* Seite wird geschlossen */ }
  }
  // 2.5 (P3): Bloecke, die andere gerade bearbeiten, farbig markieren (nur Hinweis, keine Sperre)
  function markBlocks(users) {
    [].forEach.call(document.querySelectorAll('#pg-editor [data-block-id][data-hk-by]'), function (b) {
      b.removeAttribute('data-hk-by'); b.className = b.className.replace(/\s*hk-by-[a-z]+/g, '');
    });
    if (window.HKPmLive && HKPmLive.state().live) return;     // T5: live zeigen die Cursor der anderen (static/pm-live.js)
    users.forEach(function (u) {
      if (u.me || !u.editing || !u.block) return;
      var k = K(), x = k && k.doc ? k.doc.byId(u.block) : null, b = x && x.el;     // Editor-Fassade
      if (!b) return;
      b.setAttribute('data-hk-by', T('{name} bearbeitet', { name: u.name || '?' }));
      if (/^[a-z]+$/.test(u.color || '')) b.classList.add('hk-by-' + u.color);
    });
  }
  function drawPresence(users) {
    P.users = users;
    markBlocks(users);
    var bar = document.querySelector('#page .page-bar'); if (!bar) return;
    var box = $('pg-presence');
    var others = users.filter(function (u) { return !u.me; });
    if (!others.length) { if (box) box.remove(); return; }
    // unveraendert: nicht neu zeichnen (sonst flackern die Profilbilder bei jeder Meldung kurz zu Initialen)
    var sig = JSON.stringify(others.map(function (u) { return [u.username, u.name, !!u.editing, u.avatar || '']; }));
    if (box && box.dataset.sig === sig) return;
    if (!box) {
      box = el('div', 'lv-pres'); box.id = 'pg-presence'; box.setAttribute('role', 'group');
      var anchor = $('pg-cm-btn') || $('pg-share'); bar.insertBefore(box, anchor);
    }
    box.textContent = ''; box.dataset.sig = sig;
    box.setAttribute('aria-label', T('Gerade auf dieser Seite'));
    others.slice(0, 4).forEach(function (u) {
      var a = avatar(u.name, u.username, u.editing ? 'editing' : '', u.avatar);
      a.removeAttribute('aria-hidden'); a.setAttribute('role', 'img');
      var t = u.editing ? T('{name} bearbeitet gerade', { name: u.name }) : T('{name} ist auch hier', { name: u.name });
      a.title = t; a.setAttribute('aria-label', t);
      box.appendChild(a);
    });
    if (others.length > 4) {
      var rest = others.slice(4).map(function (u) { return u.name; }).join(', ');
      var m = el('span', 'lv-av lv-av-more', '+' + (others.length - 4)); m.title = rest; m.setAttribute('aria-label', rest); box.appendChild(m);
    }
    // auf breiten Bildschirmen: kurzer Text neben den Avataren
    var ed = others.filter(function (u) { return u.editing; });
    var txt = others.length === 1 ? (ed.length ? T('{name} bearbeitet gerade', { name: others[0].name }) : T('{name} ist auch hier', { name: others[0].name }))
      : (ed.length ? T('{n} Personen hier, {m} bearbeiten', { n: others.length, m: ed.length }) : T('{n} Personen sind auch hier', { n: others.length }));
    box.appendChild(el('span', 'lv-pres-t', txt));
  }
  function restart() { clearInterval(P.timer); P.timer = setInterval(ping, PING); }
  if (NOTES) {
    document.addEventListener('hk-page-open', function (e) {
      var id = e.detail && e.detail.id;
      if (P.id && P.id !== id) { leave(P.id); drawPresence([]); }
      P.id = id || null; ping(); restart();          // auch Seiten anderer Saga-Server (negative ID, 2.3: Abo beim Eigentuemer)
    });
    document.addEventListener('input', function (e) {
      var pg = $('page'); if (!pg || !e.target || !pg.contains(e.target)) return;
      var was = P.sent; P.lastInput = Date.now();
      if (!was && editingNow() && !P.soon) { P.soon = setTimeout(function () { P.soon = null; ping(); }, 1500); }   // "bearbeitet gerade" bald zeigen
      blockMoved();
    }, true);
    // 2.5 (P3): anderer Block fokussiert -> bald melden (hoechstens etwa einmal je Sekunde, ping drosselt)
    function blockMoved() {
      var k = K(); if (!k || !k.doc || !P.id || !P.sent) return;
      var b = focusId(k);
      if (b && b !== P.blk && !P.soonB) P.soonB = setTimeout(function () { P.soonB = null; ping(); }, 400);
    }
    document.addEventListener('focusin', blockMoved, true);
    document.addEventListener('hk-page-ready', function () { if (P.users.length) markBlocks(P.users); });
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) P.hiddenAt = Date.now(); else { ping(); restart(); if (L.down && !L.es && !L.stopped) connect(); }
    });
    window.addEventListener('pagehide', function () { leave(P.id); });
    // Box nach dem Neuzeichnen des Seitenkopfs (Seite gewechselt/neu geladen) wieder anbringen
    document.addEventListener('hk-page-ready', function () { if (P.users.length) drawPresence(P.users); });
  }

  // =========================================================================================================
  // Einstellungen -> Mitteilungen: "Benachrichtigungen" je Art (unter der Glocke) und die taegliche Zusammenfassung
  // (3681: Karten in "Worueber?" bzw. "Wann?", Schalter und Auswahlen speichern sofort; static/settings.js ruft das auf)
  // =========================================================================================================
  function cardHead(card, title, sub) {
    var h = el('div', 'sp-card-hd'); h.appendChild(el('h5', 'sp-card-t', title)); if (sub) h.appendChild(el('p', 'sp-sub', sub)); card.appendChild(h);
  }
  function settingsSection(box) {
    var host = box.querySelector('.ps-g-bell') || box, dh = box.querySelector('.ps-g-digest') || box;
    var wrap = el('div', 'sp-card hk-notify-set'); wrap.id = 'hk-notify-set'; host.appendChild(wrap);
    // 3681: zugeklappte Zeile mit Kurzfassung; die Schalter je Art stehen darunter (Standard zu)
    var sum = el('span'), tg = el('button', 'btn', T('Anpassen')); tg.type = 'button'; tg.setAttribute('aria-expanded', 'false');
    var list = el('div', 'hk-bell-list'); list.hidden = true; list.id = 'hk-bell-list'; tg.setAttribute('aria-controls', list.id);
    var hd = HK.sp.row(T('Auch in Saga unter der Glocke'), sum, tg, { cls: 'hk-bell-head' });
    sum.textContent = T('Erscheinen in Saga unter der Glocke – sofort, solange Saga offen ist.');
    wrap.appendChild(hd); wrap.appendChild(list);
    tg.addEventListener('click', function () { list.hidden = !list.hidden; tg.setAttribute('aria-expanded', list.hidden ? 'false' : 'true'); tg.textContent = list.hidden ? T('Anpassen') : T('Zuklappen'); });
    var st = el('div', 'hk-status sp-card-m'); st.dataset.m = '1'; st.setAttribute('role', 'status');
    var sws = [];
    function summary() {
      var off = sws.filter(function (x) { return !x.checked; }).length;
      sum.textContent = (off ? T('{n} aus', { n: off }) : T('alle an')) + ' · ' + T('Erscheinen in Saga unter der Glocke – sofort, solange Saga offen ist.');
    }
    api('GET', '/api/notifications/settings').then(function (s) {
      (s.kinds || []).forEach(function (k) {
        var sw = HK.sp.sw(k.on); sws.push(sw); list.appendChild(HK.sp.row(LABEL[k.kind] || k.kind, null, sw, { label: true }));
        sw.addEventListener('change', function () {
          var b = {}; b[k.kind] = sw.checked; sw.disabled = true; st.textContent = ''; st.className = 'hk-status sp-card-m'; summary();
          api('PUT', '/api/notifications/settings', b).then(function () { st.textContent = T('✓ Gespeichert'); st.className = 'hk-status ok sp-card-m'; })
            .catch(function (err) { sw.checked = !sw.checked; summary(); st.textContent = err.message; st.className = 'hk-status err sp-card-m'; })
            .then(function () { sw.disabled = false; });
        });
      });
      summary();
    }).catch(function () { wrap.remove(); });
    wrap.appendChild(st);
    digestSection(dh);
  }

  // 2.5 (Paket 7): taegliche Zusammenfassung "heute faellig / ueberfaellig" (Standard aus, Uhrzeit und Zeitzone je Konto)
  function digestSection(host) {
    var box = el('div', 'sp-card hk-digest'); host.appendChild(box);
    cardHead(box, T('Tägliche Zusammenfassung der Aufgaben'), T('Einmal am Tag: wie viele Aufgaben heute fällig oder überfällig sind – aus „Aufgaben“ und deinen Aufgabenquellen. Nur Zahlen, keine Texte.'));
    var st = el('div', 'hk-status sp-card-m'); st.dataset.m = '1'; st.setAttribute('role', 'status');
    api('GET', '/api/tasks/digest').then(function (cfg) {
      var sw = HK.sp.sw(cfg.on); sw.id = 'hk-digest-on';
      box.appendChild(HK.sp.row(T('Zusammenfassung schicken'), null, sw, { label: true }));
      var tm = el('input', 'hk-in hk-digest-time'); tm.type = 'time'; tm.value = cfg.time || '07:30'; tm.id = 'hk-digest-time';
      box.appendChild(HK.sp.row(T('Uhrzeit'), null, tm, { label: true }));
      var zs = el('select', 'hk-in'), here = '';
      try { here = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { here = ''; }
      var zo = [['', T('Zeitzone der Mitteilungen (Ruhezeiten) bzw. des Servers')]];
      if (here) zo.push([here, here]);
      if (cfg.tz && cfg.tz !== here) zo.push([cfg.tz, cfg.tz]);
      zo.forEach(function (z) { var o = el('option', null, z[1]); o.value = z[0]; zs.appendChild(o); });
      zs.value = cfg.tz || '';
      box.appendChild(HK.sp.row(T('Zeitzone'), null, zs, { label: true }));
      box.appendChild(st);
      function save(b) {
        st.textContent = ''; st.className = 'hk-status sp-card-m';
        return api('PUT', '/api/tasks/digest', b).then(function () { st.textContent = T('✓ Gespeichert'); st.className = 'hk-status ok sp-card-m'; })
          .catch(function (err) { st.textContent = err.message; st.className = 'hk-status err sp-card-m'; });
      }
      sw.addEventListener('change', function () { save({ on: sw.checked }); });
      tm.addEventListener('change', function () { if (/^\d\d:\d\d$/.test(tm.value)) save({ time: tm.value }); });
      zs.addEventListener('change', function () { save({ tz: zs.value }); });
    }).catch(function () { box.remove(); });
  }

  // Desktop-Huelle kommt nach vorn (Timer liefen im Hintergrund gedrosselt): Zaehler frisch holen
  if (HK.host) HK.host.on('active', function (d) { if (d && d.active) count().catch(function () {}); });
  window.HKLive = { settingsSection: settingsSection, open: openPanel, state: function () { return { sse: !!(L.es && L.hello), poll: !!L.pollT, unread: N.unread }; } };
  badgeDraw();
  count().catch(function () {});
  // Live-Kanal erst kurz nach dem Laden: die Seite holt zuerst ihre eigenen Daten (und Werkzeuge, die auf "kein Netzverkehr
  // mehr" warten, kommen zur Ruhe); die Zahl an der Glocke gleicht das erste hello noch einmal ab
  L.first = true;
  function later() { setTimeout(connect, 2000); }
  if (document.readyState === 'complete') later(); else window.addEventListener('load', later);
})();
